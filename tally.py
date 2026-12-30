# -*- coding: utf-8 -*-
"""The count by number (31 Dec 2026), beside the count by label: the owner chooses for each kind in الإعدادات › «طريقة الجرد».

Rings move from tray to tray all day, so a tray is nobody: only the total of the kind is counted. A full tray is one press, another says how many places
are empty. A tray may still carry a label with a number (31 Dec): scanned in the count it is asked «full, or how many places are empty», the same tray is
never counted twice, and the screens say which trays nobody counted yet. A set is one press: how many of its pieces are seen. What the employee writes is a list of entries {id, k, n, who, ts} which only grows
(an entry is taken back by another, {id, x}): the laptops' and the phones' lists are simply put together, in any order, as many times as needed."""
import json
import re

CATS = (("خاتم", "خواتم"), ("سلسل", "سلاسل"), ("أسور", "أساور"), ("طقم", "أطقم"), ("عقد", "عقود"), ("حلق", "حلق"), ("حزام", "أحزمة"), ("سبيك", "سبائك"))      # as CATS in ui/index.html
SETS, OTHER = "أطقم", "أخرى"
KINDS = tuple(c[1] for c in CATS) + (OTHER,)


def _cat(t):
    return next((k for w, k in CATS if w in t), OTHER)


def kinds(rows):
    """{code: kind}. A set's pieces are «أطقم» while two or more of them are left; its last one lies with its own kind."""
    n = {}
    for p in rows:
        if p.get("set_code"):
            n[p["set_code"]] = n.get(p["set_code"], 0) + 1
    return {p["code"]: (SETS if n[p["set_code"]] > 1 else _cat(p.get("set_slot") or p["type"] or "")) if p.get("set_code")
            else _cat((p["type"] or "") + " " + (p.get("title") or "")) for p in rows}


def how(s):
    """{kind: {"num": True, "tray": 42}} for the kinds counted by number; the rest are scanned."""
    h = s.setting("count_how") or {}
    return {k: {"num": True, "tray": int(h[k].get("tray") or 0), "n": int(h[k].get("n") or 0)} for k in KINDS if isinstance(h.get(k), dict) and h[k].get("num")}


def clean_how(d):
    out = {}
    for k in KINDS:
        x = (d or {}).get(k)
        if isinstance(x, dict) and x.get("num"):
            def num(v, top):
                try:
                    v = int(float(v or 0))
                except (TypeError, ValueError, OverflowError):
                    v = 0
                return v if 0 < v <= top and k != SETS else 0
            t = num(x.get("tray"), 500)
            out[k] = {"num": True, "tray": t, "n": num(x.get("n"), TRAYS) if t else 0}
    return out


TRAYS = 200            # trays of one kind at most


def tray_code(k, no):
    """What a tray's label says: TR, the kind's place in the list, the tray's number. Four digits: never a piece's code (six)."""
    return "TR%d%03d" % (KINDS.index(k) + 1, no)


def tray_label(s, k, no):
    h = how(s).get(k) or {}
    if not (h.get("tray") and 1 <= int(no) <= h["n"]):
        raise ValueError("الطبق غير موجود. اكتب عدد الأطباق واحفظ")
    return {"tray": int(no), "kind": k, "cap": h["tray"], "link": tray_code(k, int(no))}


def clean(entries, who="", ts=""):
    """What came from a screen → entries that can be kept. Anything odd is dropped."""
    out = []
    for e in (entries or [])[:500]:
        if not isinstance(e, dict) or not re.fullmatch(r"[0-9a-f]{12,32}", str(e.get("id") or "")):
            continue
        x = {"id": e["id"], "who": str(e.get("who") or who)[:60], "ts": str(e.get("ts") or ts)[:19]}
        if e.get("x"):
            if not re.fullmatch(r"[0-9a-f]{12,32}", str(e["x"])):
                continue
            x["x"] = e["x"]
        elif e.get("k") in KINDS and e.get("scan"):
            x.update(k=e["k"], scan=True)
        else:
            try:
                n = int(e.get("n"))
            except (TypeError, ValueError):
                continue
            if e.get("k") not in KINDS or not 0 <= n <= (12 if e["k"] == SETS else 20000):
                continue
            x.update(k=e["k"], n=n)
            if isinstance(e.get("t"), int) and 1 <= e["t"] <= TRAYS and e["k"] != SETS:       # that tray, by its label
                x["t"] = e["t"]
        out.append(x)
    return out


def alive(tal):
    """The entries nobody took back, the oldest first. A tray counted again: only its last count stays."""
    gone = {e["x"] for e in tal.values() if e.get("x")}
    live = sorted((e for e in tal.values() if not e.get("x") and e["id"] not in gone), key=lambda e: (e["ts"], e["id"]))
    last = {(e["k"], e["t"]): e["id"] for e in live if e.get("t")}
    return [e for e in live if not e.get("t") or last[(e["k"], e["t"])] == e["id"]]


def by_number(h, tal):
    """The kinds really counted by number in this count: chosen so, and nobody turned them to scanning since."""
    turned = {e["k"] for e in alive(tal) if e.get("scan")}
    return {k for k in h if k not in turned}


def compare(rows, h, tal):
    """[{k, exp, got (None: not counted yet), diff, sets…}] for each kind counted by number."""
    ks, live = kinds(rows), alive(tal)
    out = []
    for k in KINDS:
        if k not in by_number(h, tal):
            continue
        mine, ent = [p for p in rows if ks[p["code"]] == k], [e for e in live if e.get("k") == k and not e.get("scan")]
        r = {"k": k, "exp": len(mine), "got": sum(e["n"] for e in ent) if ent else None, "g": round(sum(p["weight"] for p in mine), 2)}
        if k == SETS:
            r.update(_sets(mine, ent))
        if r["got"] is None and not mine:                 # none in the shop: nothing to count
            r["got"] = 0
        r["diff"] = None if r["got"] is None else r["got"] - r["exp"]
        r["ok"] = r["diff"] == 0 and not r.get("off")
        out.append(r)
    # a piece laid with the wrong kind: one less here and one more there
    less, more = [r for r in out if (r["diff"] or 0) < 0], [r for r in out if (r["diff"] or 0) > 0]
    for a in less:
        for b in more:
            if a["diff"] == -b["diff"]:
                a["with"], b["with"] = b["k"], a["k"]
    return out


def _sets(mine, ent):
    """Sets by how many pieces each has: a belt that went without a sale leaves one set more among the fours and one less among the fives,
    and only the fives are shown to look at."""
    sets = {}
    for p in mine:
        sets.setdefault(p.get("set_code") or p["code"], []).append(p)
    exp, got = {}, {}
    for v in sets.values():
        exp[len(v)] = exp.get(len(v), 0) + 1
    for e in ent:
        got[e["n"]] = got.get(e["n"], 0) + 1
    off = {} if not ent else {n: got.get(n, 0) - exp.get(n, 0) for n in sorted(set(exp) | set(got)) if got.get(n, 0) != exp.get(n, 0)}
    look = [n for n, d in off.items() if d < 0]
    return {"sets": len(sets), "got_sets": len(ent), "off": off,
            "look": [{"title": v[0].get("set_title") or v[0].get("title") or v[0]["type"], "n": len(v),
                      "pieces": [{"code": p["code"], "type": p.get("set_slot") or p["type"], "title": p.get("title") or p["type"], "weight": p["weight"], "photos": p.get("photos") or "[]"} for p in v]}
                     for v in sets.values() if len(v) in look][:40]}


def words(r):
    """One kind's result for the report."""
    if r["got"] is None:
        return "%s: ما انعدّت (المسجل %d)" % (r["k"], r["exp"])
    d = r["diff"]
    t = "%s بالعدد: %d" % (r["k"], r["got"])
    return t + (" ✅" if r["ok"] else " · ناقص %d" % -d if d < 0 else " · زايد %d" % d if d > 0 else " · عدد القطع مطابق وتوزيعها على الأطقم مختلف")


def load(t):
    return json.loads(t.get("how") or "{}"), {e["id"]: e for e in json.loads(t.get("tally") or "[]")}
