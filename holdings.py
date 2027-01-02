"""What is inside the shop and whose it is (2 Jan 2027), on top of the money and weight book (book.py, which loads this file at its end):
- the safe opens with a password, for the owner and the accountant only;
- what the shop owns: money, gold, and what people and shops owe it, less what it owes; the customers' things apart, never added to it;
- a customer's own piece kept with us under his name: it is counted with the rest, and if it is sold its place stays open until he gets another;
- the one employee who follows what is hanging with other shops;
- the general list of movements and each side's own, and the reports on all of it."""
import datetime as dt
import hmac
import json
import time

import core
from core import GoldError
import book as B

VAULT = ("owner", "accountant")
IDLE, TRIES = 300, 5                      # seconds it waits after so many wrong passwords. Once open the safe stays open until somebody shuts it or signs out (his word, 2 Jan 2027)
_OPEN, _BAD = {}, {}


# ================================================================ the door of the safe
def keeper(me):
    return me["role"] in VAULT


def _users(s):
    return "desk_users" if B.site(s) else "users"


def is_open(s, uid, touch=False):
    k = (s.path, str(uid))
    return k in _OPEN


def shut(s, uid):
    _OPEN.pop((s.path, str(uid)), None)


def door(s, uid, d):
    """{pw} opens it, {lock: 1} closes it, {on: 1} somebody is working in it, nothing only asks."""
    me, k = B.person(s, uid), (s.path, str(uid))
    if d.get("lock"):
        _OPEN.pop(k, None)
    elif d.get("pw") and keeper(me):
        n, t = _BAD.get(k, (0, 0))
        if n >= TRIES and t > time.time():
            raise GoldError("كلمة السر خطأ أكثر من مرة. حاول بعد %d دقائق" % max(1, round((t - time.time()) / 60)))
        u = s.one("SELECT salt, pw_hash FROM %s WHERE id=? AND active=1" % _users(s), (me["id"],)) or {}
        if not u.get("salt") or not hmac.compare_digest(u["pw_hash"], core._hash_pw(str(d["pw"])[:200], u["salt"])):
            _BAD[k] = ((n if t > time.time() else 0) + 1, time.time() + IDLE)
            raise GoldError("كلمة السر غير صحيحة")
        _BAD.pop(k, None)
        _OPEN[k] = 1
    return {"may": keeper(me), "open": keeper(me) and is_open(s, uid, bool(d.get("on"))), "name": me["name"]}


def guard(s, uid, me):
    if B.late():
        return
    if not keeper(me):
        raise GoldError("الخزنة للمالك والمحاسب فقط")
    if not is_open(s, uid, True):
        raise GoldError("الخزنة مغلقة. اكتب كلمة السر")


# ================================================================ what the shop owns, and what is only kept in it
def fine(g, k):
    return float(g or 0) * (24 / 21 if int(k or 21) == 24 else 1)


def _ext_sides(s):
    """Outside shops: (they owe us, we owe them, their pieces still lying here unsold)."""
    he, we, here = {"g": 0.0, "m": 0.0, "n": 0}, {"g": 0.0, "m": 0.0, "n": 0}, {"g": 0.0, "n": 0}
    for o in s.q("""SELECT b.id, b.kind, json_extract(b.d,'$.what') what, COALESCE(SUM(CASE WHEN l.unit='g21' THEN l.amt END),0) g, COALESCE(SUM(CASE WHEN l.unit='YER' THEN l.amt END),0) m,
                    COALESCE(SUM(CASE WHEN l.unit='n' THEN l.amt END),0) sold FROM bk b JOIN bl l ON l.acct IN ('ei:'||b.id||':g','ei:'||b.id||':m','ei:'||b.id||':sold') WHERE b.kind IN ('ext_in','ext_out') GROUP BY b.id"""):
        if abs(o["g"]) < .005 and abs(o["m"]) < .5:
            continue
        if o["kind"] == "ext_in" and o["what"] == "piece" and not o["sold"]:
            here["g"] += abs(o["g"]); here["n"] += 1
            continue
        x = he if o["kind"] == "ext_out" else we
        x["g"] += abs(o["g"]); x["m"] += abs(o["m"]); x["n"] += 1
    return [{k: round(v, 3) for k, v in x.items()} for x in (he, we, here)]


def stock(s):
    """Our own labelled pieces in the shop: not a customer's, not one that is with another shop (that one is owed to us by weight)."""
    n, g = 0, 0.0
    for r in s.q("SELECT karat, COUNT(*) n, SUM(weight) g FROM pieces WHERE status IN ('available','reserved') AND am IS NULL AND lent IS NULL GROUP BY karat"):
        n += r["n"]; g += fine(r["g"], r["karat"])
    return {"n": n, "g": round(g, 3)}


def unlabelled(s):
    """The gold written by weight on the first day, less every piece of it that got its label since."""
    r = s.one("SELECT ts, d FROM bk WHERE kind='open_g' ORDER BY ts DESC, rowid DESC LIMIT 1")
    d = json.loads(r["d"]) if r else {}
    if not r or d.get("done"):
        return {"g": 0.0, "all": d.get("g") or 0, "done": bool(d.get("done"))}
    got = sum(fine(x["g"], x["karat"]) for x in s.q("SELECT karat, SUM(weight) g FROM pieces WHERE am IS NULL AND category<>'weighed' AND created_at>? GROUP BY karat", (r["ts"],)))
    return {"g": round(max(0.0, d["g"] - d["had"] - got), 3), "all": d["g"], "done": False}


def worth(s):
    p, rt = s.current_prices() or {}, {c: B.rate(s, c) for c in B.CUR}
    buy = float(p.get("k21_buy") or 0)
    drawers = {c: 0.0 for c in B.CUR}
    for r in s.q("SELECT unit, SUM(amt) a FROM bl WHERE acct LIKE 'd:%' GROUP BY unit"):
        drawers[r["unit"]] = round(r["a"], 2) + 0.0
    mon = [{"k": k, "say": n, **v} for k, n, v in [(a, B.ACC[a], B.curs(s, a)) for a in ("safe", "kur", "srf")] + [("drawers", "الأدراج", drawers)]]
    sums = lambda like, unit: round(float(s.one("SELECT COALESCE(SUM(amt),0) a FROM bl WHERE acct LIKE ? AND unit=?", (like, unit))["a"]), 3) + 0.0
    gold = lambda a: round(sum(fine(v, k[1:]) for k, v in B.units(s, a).items() if k[0] == "g"), 3)
    st, un = stock(s), unlabelled(s)
    he, we, here = _ext_sides(s)
    have = [{"k": "stock", "say": "القطع المعروضة", "g": st["g"], "n": st["n"]}] + ([{"k": "unl", "say": "ذهب ليس عليه ملصق حتى الآن", "g": un["g"]}] if un["g"] else []) + \
        [{"k": a, "say": B.ACC[a], "g": gold(a)} for a in B.GOLD]
    deb = round(sum(x["a"] for x in s.q("SELECT SUM(amt) a FROM bl WHERE acct LIKE 'deb:%' AND unit='YER' GROUP BY acct HAVING SUM(amt)>.4")), 2)
    back = round(sum(-x["a"] for x in s.q("SELECT SUM(amt) a FROM bl WHERE acct LIKE 'deb:%' AND unit='YER' GROUP BY acct HAVING SUM(amt)<-.4")), 2)
    owed = [{"k": "deb", "say": "ديون على العملاء", "YER": deb}, {"k": "he", "say": "معلقات عند المحلات", "g": he["g"], "YER": he["m"], "n": he["n"]}, {"k": "emp", "say": "مسحوبات الموظفين", "YER": sums("emp:%", "YER")}]
    O = [x["bal"] for x in B.oths(s)]                                  # each of them by himself: one who lent us never covers one who owes us
    osum = lambda k: {n: round(sum(max(0, k * x.get(u, 0)) for x in O), 3) + 0.0 for n, u in [("g", "g21")] + [(c, c) for c in B.CUR]}
    owed.append(dict({"k": "oth", "say": "حسابات خارجية: لنا"}, **osum(1)))
    sup = {u: round(-sum(x["a"] for x in s.q("SELECT SUM(amt) a FROM bl WHERE acct LIKE 'sup:%' AND unit=?", (u,)) if x["a"]), 3) + 0.0 for u in ("g21", "YER")}
    due = sums("amd:%", "g21")
    owe = [{"k": "sup", "say": "الموردون", "g": sup["g21"], "YER": sup["YER"]}, {"k": "we", "say": "معلقات للمحلات علينا", "g": we["g"], "YER": we["m"], "n": we["n"]},
           {"k": "cust", "say": "نقد العملاء عندنا", "YER": round(sums("cust:%", "YER") + back, 2), "SAR": sums("cust:%", "SAR"), "USD": sums("cust:%", "USD")},
           {"k": "amd", "say": "بدل أمانات بيعت", "g": due}, dict({"k": "oth", "say": "حسابات خارجية: علينا"}, **osum(-1))]
    net = {"g": 0.0, **{c: 0.0 for c in B.CUR}}
    for sign, L in ((1, mon + have + owed), (-1, owe)):
        for x in L:
            for u in net:
                net[u] += sign * float(x.get(u) or 0)
    net = {u: round(v, 3 if u == "g" else 2) + 0.0 for u, v in net.items()}
    am = [x for x in ams(s) if x["st"] == "here"]
    kept = [{"k": "am", "say": "قطع العملاء الأمانة", "g": round(sum(x["g"] for x in am), 3), "n": len(am)}, {"k": "amn", "say": "ذهب العملاء بالوزن", "g": B.bal(s, "amn", "g21")},
            {"k": "plg", "say": "الرهونات", "g": B.bal(s, "plg", "g21")}, {"k": "here", "say": "قطع محلات لم تُبَع", "g": here["g"], "n": here["n"]}]
    val = lambda x: round(sum(x[c] * rt[c] for c in B.CUR) + x["g"] * buy)
    o = s.one("SELECT ts, who, d FROM bk WHERE kind='open_ok' ORDER BY ts DESC, rowid DESC LIMIT 1")
    return {"money": mon, "gold": have, "owed": owed, "owe": owe, "kept": kept, "keptg": round(sum(x["g"] for x in kept), 3), "net": net, "val": val(net), "buy": buy, "rates": rt, "unl": un,
            "first": dict(json.loads(o["d"]), ts=o["ts"], who=o["who"]) if o else None}


def _names(s):
    n = {r["phone"]: r["name"] for r in s.q("SELECT phone, name FROM customers")}
    for r in s.q("SELECT party, json_extract(d,'$.name') n FROM bk WHERE party<>'' AND kind IN ('deb0','cust_in','sale','am_in') AND COALESCE(json_extract(d,'$.t'),'')=''"):
        n.setdefault(r["party"], r["n"] or "")
    return n


def sides(s):
    """What is owed to us, what we owe, and what we keep for others: group by group, a line for each name. Their sums are worth()'s own."""
    nm = _names(s)
    G = lambda k, say, rows: {"k": k, "say": say, "rows": [{u: (round(v, 3) + 0.0 if u in ("g",) + B.CUR else v) for u, v in r.items()} for r in rows]}
    def place(a, k=1):                                                 # an account below zero is money we owe it
        v = {c: max(0.0, k * x) for c, x in B.curs(s, a).items()}
        return [dict({"t": "", "id": a, "name": B.ACC[a], "sub": ""}, **v)] if any(v.values()) else []

    def oth(k):
        L = [(x, {u: max(0.0, k * v) for u, v in x["bal"].items()}) for x in B.oths(s)]
        return [dict({"t": "oth", "id": x["id"], "name": x["name"], "sub": x["phone"]}, **{"g" if u == "g21" else u: y for u, y in v.items()}) for x, v in L if any(v.values())]
    plus, back, mon, gold = {}, {}, {}, {}
    for r in s.q("""SELECT b.party p, l.acct, SUM(l.amt) a FROM bl l JOIN bk b ON b.id=l.op WHERE l.acct LIKE 'deb:%' AND l.unit='YER' GROUP BY l.acct HAVING ABS(SUM(l.amt))>.4"""):
        t = plus if r["a"] > 0 else back
        t[r["p"]] = t.get(r["p"], 0) + abs(r["a"])
    for r in s.q("SELECT acct, unit, SUM(amt) a FROM bl WHERE acct LIKE 'cust:%' GROUP BY acct, unit HAVING ABS(SUM(amt))>.004"):
        if r["unit"] == "g21":
            gold[r["acct"][5:]] = r["a"]
        else:
            mon.setdefault(r["acct"][5:], {})[r["unit"]] = r["a"]
    for p, v in back.items():
        mon.setdefault(p, {})["YER"] = mon.get(p, {}).get("YER", 0) + v
    cust = lambda p: {"t": "cust", "id": p, "name": nm.get(p) or p, "sub": p}
    late = {x["phone"] for x in B.debts_of(s) if x["late"]}
    he, we, here = {}, {}, {}
    shops = B.parties(s, "ext")
    for x in B.ext_items(s, n=100000):
        l = x["left"]
        if l["g"] < .005 and l["m"] < .5:
            continue
        t = he if x["dir"] == "out" else here if x["what"] == "piece" and not l["sold"] else we
        r = t.setdefault(x["party"], {"t": "ext", "id": x["party"], "name": x["shop"], "n": 0, "g": 0.0, "YER": 0.0})
        r["n"] += 1; r["g"] += l["g"]; r["YER"] += l["m"] if t is not here else 0
    shop = lambda t: [dict(r, name=(shops.get(i) or r)["name"], sub="عدد المعلقات: %d" % r["n"]) for i, r in t.items()]
    E = [u for u in emps(s, "9999", "9999")["staff"] if abs(u["left"]) > .4]
    sup = [(i, x, B.sup_bal(s, i)) for i, x in B.parties(s, "sup").items()]
    A = ams(s)
    ours = [G("srf", "الصراف", place("srf")), G("kur", "الكريمي", place("kur")), G("deb", "ديون العملاء", [dict(cust(p), YER=v, late=p in late) for p, v in sorted(plus.items(), key=lambda x: -x[1])]),
            G("he", "المعلقات لدى المحلات", shop(he)), G("emp", "مسحوبات الموظفين", [{"t": "emp", "id": u["id"], "name": u["name"], "sub": "", "YER": u["left"]} for u in E]), G("oth", "حسابات خارجية", oth(1))]
    owe = [G("sup", "الموردون", [{"t": "sup", "id": i, "name": x["name"], "sub": x["phone"], "g": b["g"], "YER": b["m"] + b["v"]} for i, x, b in sup if abs(b["g"]) > .004 or abs(b["m"] + b["v"]) > .4]),
           G("cust", "أرصدة العملاء النقدية", [dict(cust(p), **v) for p, v in mon.items()]), G("we", "المعلقات المستحقة للمحلات", shop(we)),
           G("amd", "بدل أمانات مباعة", [{"t": "am", "id": x["id"], "name": x["name"], "sub": "%s · فاتورة %s" % (x["title"], x["no"]), "g": x["due"]} for x in A if x["st"] == "sold"]),
           G("oth", "حسابات خارجية", oth(-1)), G("low", "الكريمي والصراف", place("kur", -1) + place("srf", -1))]
    kept = [G("am", "قطع العملاء", [{"t": "am", "id": x["id"], "name": x["name"], "sub": "%s · %s" % (x["title"], x["code"]), "g": x["g"]} for x in A if x["st"] == "here"]),
            G("amn", "ذهب العملاء بالوزن", [dict(cust(p), g=v) for p, v in gold.items()]),
            G("plg", "الرهونات", [dict(cust(x["phone"]), sub="%s · فاتورة %s" % (x["what"], x["no"]), g=x["g"]) for x in B.pledges(s) if x["st"] != "out"]), G("here", "قطع المحلات غير المباعة", shop(here))]
    return {"ours": ours, "owe": owe, "kept": kept}


def _sum(L):
    return {u: round(sum(float(x.get(u) or 0) for x in L), 3 if u == "g" else 2) + 0.0 for u in ("g",) + B.CUR}


def summary(s):
    """One line for the whole safe: what is here + what is owed to us - what we owe - what we keep for others = what the shop owns."""
    w = worth(s)
    far = [x for x in w["money"] if x["k"] in ("kur", "srf")]
    over = {c: round(sum(min(0, x[c]) for x in far), 2) + 0.0 for c in B.CUR}      # below zero there: on us, not ours
    have = _sum([x for x in w["money"] if x["k"] not in ("kur", "srf")] + w["gold"] + w["kept"])
    day, P = B.clock(s)[:10], []
    for a, u, say in (("cash", "YER", "النقد (ر.ي)"), ("cash", "SAR", "النقد (سعودي)"), ("cash", "USD", "النقد (دولار)"), ("kur", "YER", "الكريمي (ر.ي)"), ("kur", "SAR", "الكريمي (سعودي)"), ("kur", "USD", "الكريمي (دولار)"),
                      ("srf", "YER", "الصراف (ر.ي)"), ("srf", "SAR", "الصراف (سعودي)"), ("srf", "USD", "الصراف (دولار)"), ("scrap", "g21", "الكسر (جم)"), ("cuts", "g21", "القصات (جم)")):
        ac = "(l.acct='safe' OR l.acct LIKE 'd:%')" if a == "cash" else "l.acct='%s'" % a
        r = s.one("""SELECT COALESCE(SUM(l.a),0) now, COALESCE(SUM(CASE WHEN l.day<? THEN l.a END),0) was, COALESCE(SUM(CASE WHEN l.day>=? AND l.a>0 THEN l.a END),0) i, COALESCE(SUM(CASE WHEN l.day>=? AND l.a<0 THEN -l.a END),0) o
                     FROM (SELECT substr(b.ts,1,10) day, SUM(l.amt) a FROM bl l JOIN bk b ON b.id=l.op WHERE %s AND l.unit=? GROUP BY b.id) l""" % ac, (day, day, day, u))
        if u == "YER" or a == "scrap" or any(abs(r[x]) > .004 for x in ("now", "was", "i", "o")):
            P.append({"say": say, "u": "g" if u == "g21" else u, **{k: round(r[k], 3) + 0.0 for k in ("was", "i", "o", "now")}})
    late = [x for x in B.debts_of(s, left_only=True) if x["late"]]
    hang = [x for x in pend(s)["items"] if x["late"]]
    sold = [x for x in ams(s) if x["st"] == "sold"]
    notes = [{"go": g, "n": len(L), "say": t} for g, L, t in (("ours", late, "ديون تجاوزت موعد السداد"), ("pend", hang, "معلقات تجاوزت موعدها"), ("ams", sold, "أمانات مباعة بانتظار البدل"), ("pend", B.papers(s), "حركات ورقية لم تُسجَّل")) if L]
    return dict(w, sum={"have": have, "ours": _sum([{c: max(0, x[c]) for c in B.CUR} for x in far] + w["owed"]), "owe": _sum(w["owe"] + [{c: -v for c, v in over.items()}]), "kept": _sum(w["kept"]), "net": w["net"]}, today=P, notes=notes, open=unopened_(s))


def unopened_(s):
    return not s.one("SELECT 1 FROM bk WHERE kind='open_ok' LIMIT 1")


# ================================================================ the accounts' book: each one's statement by itself
def accounts(s, t):
    """Everybody of one kind who ever had a movement, with what stands between us: + he owes us, - we owe him."""
    nm = _names(s) if t == "cust" else {i: x["name"] for i, x in B.parties(s, t).items()} if t in ("sup", "ext", "oth") else {u["id"]: u["name"] for u in staff(s)}
    like = {"cust": ("deb:%", "cust:%", "amd:%"), "sup": ("sup:%", "amd:%"), "ext": ("ei:%", "amd:%"), "emp": ("emp:%",), "oth": ("oth:%",)}.get(t)
    if not like:
        raise GoldError("نوع الحساب غير معروف")
    if t == "oth":
        return sorted([{"id": x["id"], "name": x["name"], "ts": "", "bal": x["bal"]} for x in B.oths(s)], key=lambda x: (not x["bal"], x["name"]))
    R, far = {i: {} for i in nm if i}, {i for k in ("sup", "ext", "oth") for i in B.parties(s, k)} if t == "cust" else set()
    for r in s.q("SELECT b.party p, l.acct, l.unit, SUM(l.amt) a, MAX(b.ts) ts FROM bl l JOIN bk b ON b.id=l.op WHERE b.party<>'' AND l.unit<>'n' AND (%s) GROUP BY b.party, l.acct, l.unit" % " OR ".join(["l.acct LIKE ?"] * len(like)), like):
        if r["p"] in far or t in ("sup", "ext") and r["p"] not in nm:
            continue
        x = R.setdefault(r["p"], {})
        x[r["unit"]] = x.get(r["unit"], 0) + OURS[r["acct"].split(":")[0]] * r["a"]
        x["ts"] = max(x.get("ts", ""), r["ts"])
    out = [{"id": i, "name": nm.get(i) or i, "ts": x.pop("ts", ""), "bal": {u: round(v, 3) for u, v in x.items() if abs(v) > (.004 if u[0] == "g" else .4)}} for i, x in R.items()]
    w = lambda x: sum(abs(v) * (290000 if u[0] == "g" else B.rate(s, u) or 1) for u, v in x["bal"].items())
    return sorted(out, key=lambda x: (-w(x), x["name"]))[:600]


def account(s, t, i):
    i = str(i or "")
    rows, run, heads = [], {}, {"cust": ("deb", "cust", "amd"), "sup": ("sup", "amd"), "ext": ("ei", "amd"), "emp": ("emp",), "oth": ("oth", "amd")}.get(t) or ()
    for r in s.q("SELECT * FROM bk WHERE party=?" + (" OR id IN (SELECT op FROM bl WHERE acct=?)" if t == "oth" else "") + " ORDER BY ts, rowid", (i, "oth:" + i) if t == "oth" else (i,)):
        d, ch = json.loads(r["d"]), {}
        for a, u, v in B.lines(s, r["id"]):
            h = a.split(":")[0]
            if h in heads and u != "n" and (h != "oth" or a == "oth:" + i):
                ch[u] = round(ch.get(u, 0) + OURS[h] * v, 3)
        ch = {u: v for u, v in ch.items() if abs(v) > .004}
        if not ch:
            continue
        for u, v in ch.items():
            run[u] = round(run.get(u, 0) + v, 3) + 0.0
        rows.append({"id": r["id"], "ts": (d.get("at") or r["ts"]), "who": r["who"], "say": "رصيد سابق" if r["kind"] == "party" else B.name_of(r["kind"], d), "what": "" if r["kind"] == "party" else B._say(r["kind"], d),
                     "no": d.get("vno") or (r["ref"] if r["kind"] in ("sale", "void") else ""), "ch": ch, "run": dict(run), "undone": B.undone(s, r["id"]), "can": r["kind"] in B.TURN and not (r["kind"] == "deb0" and not d.get("old"))})
    p = B.parties(s, t).get(i, {}) if t in ("sup", "ext", "oth") else {}
    name = p.get("name") or (_names(s).get(i) if t == "cust" else (s.one("SELECT name FROM %s WHERE id=?" % _users(s), (i,)) or {}).get("name") if t == "emp" else "") or i
    return {"t": t, "id": i, "name": name, "phone": i if t == "cust" else p.get("phone") or "", "bal": {u: v for u, v in run.items() if abs(v) > (.004 if u[0] == "g" else .4)}, "rows": rows}


def opening(s):
    """Where the first day's writing has got to, one thing after another."""
    g = s.one("SELECT ts, who FROM bk WHERE kind='golive' LIMIT 1")
    sup = [dict(x, **B.sup_bal(s, i)) for i, x in B.parties(s, "sup").items()]
    O = [x for x in B.olds(s) if not x["undone"]]
    return {"w": worth(s), "money": dict(g) if g else None, "sups": sup, "custs": len({x["phone"] for x in O}), "custg": round(sum(x["gold"] for x in O), 3), "owe": round(sum(x["owe"] for x in O)),
            "ext": len([x for x in B.ext_items(s) if not x["left"]["done"]]), "am": len([x for x in ams(s) if x["st"] == "here"])}


def do_open_g(s, me, d, oid):
    """The whole gold on show, weighed: until every piece has its label the rest is counted by weight."""
    if d.get("done"):
        u = unlabelled(s)
        B.post(s, oid, "open_g", me, {"g": u["all"], "had": 0, "done": True}, [])
    else:
        B.post(s, oid, "open_g", me, {"g": B.num(d.get("g"), "وزن الذهب داخل المحل", .01, 1e6), "had": stock(s)["g"]}, [])
    return {"id": oid}


def do_open_ok(s, me, d, oid):
    w = worth(s)
    B.post(s, oid, "open_ok", me, {"net": w["net"], "val": w["val"], "buy": w["buy"]}, [])
    return {"id": oid}


# ================================================================ a customer's own piece, kept with us
AST = {"here": "عندنا", "sold": "بيعت، نطلب بدلها", "out": "استلمها", "paid": "دُفع بدلها", "off": "ملغاة"}


def ams(s, phone="", one=""):
    out = []
    for r in s.q("SELECT * FROM bk WHERE kind='am_in'" + (" AND party=?" if phone else "") + (" AND id=?" if one else "") + " ORDER BY ts DESC, rowid DESC", tuple(x for x in (phone, one) if x)):
        if B.undone(s, r["id"]):
            continue
        d, code, hist, st, no = json.loads(r["d"]), "", [], "here", ""
        code = d["code"]
        for h in s.q("SELECT id, ts, who, kind, d FROM bk WHERE ref=? AND kind IN ('am_sold','am_sub','am_out','am_pay') ORDER BY ts, rowid", (r["id"],)):
            if B.undone(s, h["id"]):
                continue
            x = json.loads(h["d"])
            code = x.get("code") if h["kind"] == "am_sub" else code
            st = {"am_sold": "sold", "am_sub": "here", "am_out": "out", "am_pay": "paid"}[h["kind"]]
            no = x.get("no") or no
            hist.append({"id": h["id"], "ts": h["ts"], "who": h["who"], "say": B.KIND[h["kind"]], "what": B._say(h["kind"], x)})
        out.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "phone": d["phone"] if d.get("t") else r["party"], "pid": r["party"], "t": d.get("t") or "", "name": d["name"], "title": d["title"], "code": code, "g": B.bal(s, "am:" + r["id"], "g21"), "due": B.bal(s, "amd:" + r["id"], "g21"), "was": d["g"],
                    "from": d.get("from") or "", "note": d.get("note") or "", "st": st, "stn": AST[st], "no": no, "hist": hist})
    return out


def do_am_in(s, me, d, oid):
    """His piece gets a code and a label of its own, and goes among ours: the count knows it, the shop's gold doesn't."""
    t = d.get("t") if d.get("t") in ("sup", "ext", "oth") else ""
    if t:                                                              # a supplier's, a shop's, or anybody else's: under his account
        who = B.parties(s, t).get(str(d.get("pid") or ""))
        if not who:
            raise GoldError("اختر صاحب الأمانة")
        ph, nm = who["phone"], who["name"]
    else:
        ph, nm = B.phone_of(d), B.need(d.get("name"), "اسم العميل")
    pid = who["id"] if t else ph
    frm = str(d.get("from") or "").strip().upper()
    if frm:
        p = B._piece(s, frm)
        if p["status"] != "sold" and not B.late():
            raise GoldError("القطعة %s في المحل ولم تُبَع. بِعها له أولاً، وبعدها سجلها أمانة" % p["code"])
        d = dict(d, title=p.get("title") or p["type"], type=p["type"], g=d.get("g") or p["weight"])
    gg, title = B.num(d.get("g"), "وزن القطعة", .01, 9000), B.need(d.get("title"), "وصف القطعة")
    if B.site(s):
        import desk
        code = desk._free_code(s)
    else:
        code = s._next_code()
    B.post(s, oid, "am_in", me, {**({"t": t} if t else {}), "phone": ph, "name": nm, "code": code, "title": title, "type": B.txt(d.get("type"), 30) or title.split()[0], "g": gg, "from": frm, "note": B.txt(d.get("note"), 120)},
           [["am:" + oid, "g21", gg]], party=pid, ref=code)
    if B.site(s) and not B.late():
        import desk
        desk._paper_out(s, "L:" + code)
    return {"id": oid, "label": code}


def _am(s, d):
    x = (ams(s, one=str(d.get("id") or "")) or [None])[0]
    if not x:
        raise GoldError("الأمانة غير موجودة")
    return x


def ams_sold(s, me, v):
    """Inside a sale: every piece in it that is a customer's. We have the price, and we owe him a piece."""
    for i, p in enumerate(s.q("SELECT p.code, p.am, p.title, p.type FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id WHERE ii.invoice_id=? AND p.am IS NOT NULL", (v["id"],))):
        x = ams(s, one=p["am"])
        if not x or x[0]["st"] != "here" or x[0]["code"] != p["code"]:
            continue
        x = x[0]
        B.post(s, "q%d%s" % (i, v["id"]), "am_sold", me, {"phone": x["phone"], "name": x["name"], "code": p["code"], "title": x["title"], "g": x["g"], "no": v["number"]},
               [["am:" + x["id"], "g21", -x["g"]], ["amd:" + x["id"], "g21", x["g"]]], party=x["pid"], ref=x["id"])
        B.tell(s, "بيعت قطعة أمانة", "%s · %s · لصاحبها %s %s\nالفاتورة %s. نطلب له بدلها، وتبقى عليها علامة في «الأمانات»." % (x["title"], B.gr(x["g"]), x["name"], x["phone"], v["number"]))


def ams_void(s, me, inv):
    for r in s.q("SELECT id, ref FROM bk WHERE kind='am_sold' AND json_extract(d,'$.no')=?", (inv["number"],)):
        if not B.undone(s, r["id"]):
            o = B.op(s, r["id"])
            if B.bal(s, "amd:" + o["ref"], "g21") + .004 < o["d"]["g"] and not B.late():
                raise GoldError("القطعة أمانة للعميل %s، وأخذ بدلها. صحح البدل أولاً" % o["d"]["name"])
            B._turn(s, me, o, "إلغاء الفاتورة " + inv["number"], "r" + o["id"])


def do_am_sub(s, me, d, oid):
    """The one that came instead: a labelled piece of ours becomes his."""
    x, p = _am(s, d), B._piece(s, d.get("code"))
    if x["st"] != "sold" and not B.late():
        raise GoldError("هذه الأمانة لا تحتاج بدل")
    if (p["status"] != "available" or p.get("am")) and not B.late():
        raise GoldError("القطعة %s غير متاحة في المحل" % p["code"])
    B.post(s, oid, "am_sub", me, {"phone": x["phone"], "name": x["name"], "code": p["code"], "title": p.get("title") or p["type"], "g": p["weight"], "was": x["due"]},
           [["amd:" + x["id"], "g21", -x["due"]], ["am:" + x["id"], "g21", p["weight"]]], party=x["pid"], ref=x["id"])
    return {"id": oid}


def do_am_pay(s, me, d, oid):
    """He takes money for the sold one instead of another piece."""
    x = _am(s, d)
    if x["st"] != "sold" and not B.late():
        raise GoldError("هذه الأمانة لم تُبَع")
    rows, ls, val = B.pays_of(s, me, d.get("pays"), out=True)
    if not rows:
        raise GoldError("اكتب المبلغ")
    B.rates_ok(s, rows)
    B.enough(s, ls)
    e = {"phone": x["phone"], "name": x["name"], "to": x["name"], "title": x["title"], "g": x["due"], "pays": rows, "total": val, "vno": B.vno(s, "PY"), "vnote": "بدل أمانة: %s · %s" % (x["title"], B.gr(x["due"]))}
    B.post(s, oid, "am_pay", me, e, ls + [["amd:" + x["id"], "g21", -x["due"]]], party=x["pid"], ref=x["id"])
    return {"id": oid, "number": e["vno"]}


def do_am_out(s, me, d, oid):
    x = _am(s, d)
    if x["st"] != "here" and not B.late():
        raise GoldError("القطعة ليست عندنا: " + x["stn"])
    B.post(s, oid, "am_out", me, {"phone": x["phone"], "name": x["name"], "code": x["code"], "title": x["title"], "g": x["g"]}, [["am:" + x["id"], "g21", -x["g"]]], party=x["pid"], ref=x["id"])
    return {"id": oid}


def follow(s, k, r, d):
    """What each of these changes on the piece itself, the same in every book."""
    up = lambda q, a: s.db.execute("UPDATE pieces SET %s, updated_at=? WHERE code=?" % q, tuple(a) + (r["ts"], d["code"]))
    if k == "am_in":
        if not s.one("SELECT 1 FROM pieces WHERE code=?", (d["code"],)):
            uid = r["uid"] if s.one("SELECT 1 FROM users WHERE id=?", (r["uid"],)) else (s.one("SELECT id FROM users WHERE role='owner' ORDER BY rowid LIMIT 1") or {}).get("id")
            s.db.execute("""INSERT INTO pieces (id, code, type, karat, weight, making_mode, making_value, category, branch_id, status, show_online, notes, created_by, created_at, updated_at, title, photos)
                            VALUES (?,?,?,21,?,'gram',0,'new',?,'available',0,?,?,?,?,?,'[]')""", ("am" + r["id"], d["code"], d["type"], d["g"], s.main_branch_id(), "أمانة عميل", uid, r["ts"], r["ts"], d["title"]))
        up("am=?, am_who=?, show_online=0", (r["id"], d["name"]))
    elif k == "am_sub":
        up("am=?, am_who=?, show_online=0", (r["ref"], d["name"]))
    elif k == "am_out":
        up("status='inactive', notes=?", ("استلمها صاحبها " + d["name"],))


def unfollow(s, k, r, d):
    up = lambda q: s.db.execute("UPDATE pieces SET %s, updated_at=? WHERE code=?" % q, (r["ts"], d.get("code")))
    if k == "am_in":
        up("status='inactive', notes='أمانة كُتبت خطأ'")
    elif k == "am_sub":
        up("am=NULL, am_who=NULL")
    elif k == "am_out":
        up("status='available', notes='أمانة عميل'")


# ================================================================ what goes out to the employees: salaries and advances, each on his own account
SAL, ADV, OLD = "راتب موظف", "سحب موظف", "سلفة موظف"      # 2 Jan 2027: no salaries, only what each of them takes; the two older names stay readable


def staff(s):
    return [dict(r) for r in s.q("SELECT id, name, role FROM %s WHERE active=1 ORDER BY name" % _users(s))]


def emp_of(s, d, cat):
    i = str(d.get("emp") or "")
    if not i:
        if cat in (SAL, ADV, OLD) and not B.late():
            raise GoldError("اختر الموظف")
        return None
    r = s.one("SELECT id, name FROM %s WHERE id=?" % _users(s), (i,))
    if not r:
        raise GoldError("اختر الموظف")
    if cat == SAL and not B.late():
        raise GoldError("الرواتب لا تُسجَّل هنا. سجّل ما سحبه الموظف فقط")
    return dict(r)


def emp_lines(s, emp, cat, val, cut):
    a = "emp:" + emp["id"]
    if cut:
        if cat != SAL:
            raise GoldError("الخصم من الراتب فقط")
        if cut > B.bal(s, a) + .5 and not B.late():
            raise GoldError("السلف الباقية على %s %s فقط" % (emp["name"], B.money(B.bal(s, a))))
    return ([[a, "YER", val]] if cat in (ADV, OLD) else []) + ([[a, "YER", -cut]] if cut else [])


def do_emp_back(s, me, d, oid):
    """He brings an advance back in cash or by a transfer."""
    emp = emp_of(s, d, ADV)
    rows, ls, val = B.pays_of(s, me, d.get("pays"))
    if not rows:
        raise GoldError("اكتب المبلغ")
    B.rates_ok(s, rows)
    left = B.bal(s, "emp:" + emp["id"])
    if val > left + 100 and not B.late():
        raise GoldError("المسجل عليه %s فقط" % B.money(left))
    val = min(val, left) if not B.late() else val
    e = {"name": emp["name"], "emp": emp["id"], "pays": rows, "total": val, "left": round(left - val, 2), "vno": B.vno(s, "RC"), "vnote": "أرجع من مسحوباته"}
    B.post(s, oid, "emp_back", me, e, ls + [["emp:" + emp["id"], "YER", -val]], party=emp["id"])
    return {"id": oid, "number": e["vno"]}


def emps(s, a, b):
    """Each employee: what he took in the period, and what is still on him. And the expenses by their kind."""
    R = {u["id"]: dict(u, sal=0.0, adv=0.0, other=0.0, left=B.bal(s, "emp:" + u["id"])) for u in staff(s)}
    for r in s.q("SELECT party, SUM(amt) a FROM bk b JOIN bl l ON l.op=b.id WHERE l.acct LIKE 'emp:%' GROUP BY party"):      # one who left and still owes
        if r["party"] not in R and abs(r["a"]) > .4:
            R[r["party"]] = {"id": r["party"], "name": (s.one("SELECT name FROM %s WHERE id=?" % _users(s), (r["party"],)) or {}).get("name") or "موظف سابق", "role": "", "sal": 0.0, "adv": 0.0, "other": 0.0, "left": B.bal(s, "emp:" + r["party"])}
    cats, tot, rows = {}, 0.0, []
    for r in s.q("SELECT id, ts, who, party, d FROM bk WHERE kind='exp' AND substr(ts,1,10) BETWEEN ? AND ? ORDER BY ts DESC, rowid DESC", (a, b)):
        d, off = json.loads(r["d"]), B.undone(s, r["id"])
        rows.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "say": d["cat"], "no": d.get("vno") or "", "to": d.get("to") or "", "note": d.get("note") or "", "cut": d.get("cut") or 0, "total": d["total"],
                     "pays": [dict(p, srcn=B.where(s, p["src"])) for p in d["pays"]], "undone": off, "can": True})
        if off:
            continue
        if r["party"] in R:
            R[r["party"]]["adv" if d.get("adv") else "sal" if d["cat"] == SAL else "other"] += d["total"]
        if not d.get("adv"):                                           # an advance comes back: it is not spent
            cats[d["cat"]] = round(cats.get(d["cat"], 0) + d["total"], 2)
            tot += d["total"]
    return {"staff": list(R.values()), "cats": sorted(cats.items(), key=lambda x: -x[1]), "tot": round(tot, 2), "adv": round(sum(x["left"] for x in R.values()), 2), "rows": rows[:400]}


# ================================================================ who follows what is hanging
def follower(s):
    i = B.cfg(s).get("pend") or ""
    r = s.one("SELECT id, name FROM %s WHERE id=? AND active=1" % _users(s), (i,)) if i else None
    return dict(r) if r else {"id": "", "name": ""}


def follows(s, me):
    return B.boss(me) or bool(me["id"]) and follower(s)["id"] == me["id"]


def do_pend_who(s, me, d, oid):
    i = str(d.get("id") or "")
    u = s.one("SELECT id, name FROM %s WHERE id=? AND active=1" % _users(s), (i,)) if i else {"id": "", "name": "الإدارة"}
    if not u:
        raise GoldError("اختر الموظف")
    B.post(s, oid, "cfg", me, {"cfg": {"pend": u["id"] or "-"}, "pend": u["name"]}, [])
    return {"id": oid}


def do_ext_note(s, me, d, oid):
    """He called them, they promised a day: written on the item itself."""
    o = B.op(s, d.get("id"))
    if not o or o["kind"] not in ("ext_in", "ext_out"):
        raise GoldError("الحركة غير موجودة")
    day = str(d.get("day") or "")[:10]
    try:
        day = dt.date.fromisoformat(day).isoformat() if day else ""
    except ValueError:
        raise GoldError("التاريخ غير صحيح")
    note = B.txt(d.get("note"), 160)
    if len(note) < 2 and not day:
        raise GoldError("اكتب ما حدث")
    B.post(s, oid, "ext_note", me, {"shop": o["d"]["shop"], "name": o["d"]["name"], "note": note, "day": day}, [], party=o["party"], ref=o["id"])
    return {"id": oid}


def pend(s):
    """Everything still hanging, the oldest first, with the last word on each."""
    L, now = [], dt.date.fromisoformat(B.clock(s)[:10])
    notes = {}
    for r in s.q("SELECT ref, ts, who, d FROM bk WHERE kind='ext_note' ORDER BY ts, rowid"):
        notes[r["ref"]] = dict(json.loads(r["d"]), ts=r["ts"], who=r["who"])
    for x in B.ext_items(s):
        if not x["left"]["done"]:
            n = notes.get(x["id"])
            try:
                days = (now - dt.date.fromisoformat(x["day"])).days
            except ValueError:
                days = 0
            L.append(dict(x, days=days, last=n, late=bool(n and n["day"] and n["day"] < now.isoformat())))
    return {"items": sorted(L, key=lambda x: (not x["late"], -x["days"])), "shops": B.ext_list(s), "papers": B.papers(s), "who": follower(s),
            "staff": staff(s)}


# ================================================================ the movements, all together and each side by itself; the reports
SIDE = {"sale": ("sale", "void"), "buy": ("buy",), "cust": ("deb0", "debt_pay", "cust_in", "cust_out", "deb_back", "pledge", "pledge_out"), "am": ("am_in", "am_sold", "am_sub", "am_out", "am_pay"),
        "sup": ("party", "sup_in", "sup_pay", "sup_scrap", "sup_adj"), "ext": ("ext_in", "ext_out", "ext_set", "ext_note"), "oth": ("oth_in", "oth_out", "oth0"), "exp": ("exp", "emp_back")}
SIDEN = {"sale": "بيع", "buy": "شراء", "cust": "عميل", "am": "أمانة", "sup": "مورد", "ext": "معلقة", "oth": "حساب خارجي", "exp": "مخروجات", "": "خزنة"}
OURS = {"deb": 1, "cust": -1, "sup": 1, "ei": 1, "amd": -1, "emp": 1, "oth": 1}         # what a line on somebody's account means for the shop: + he owes us more, or we owe him less
_SK = {k: a for a, L in SIDE.items() for k in L}


def ledger(s, a, b, side="", who="", n=600):
    """side: one of SIDE, "debt" = whatever changed what people owe us or we owe them, "" = everything."""
    q = "SELECT * FROM bk WHERE substr(ts,1,10) BETWEEN ? AND ? AND kind NOT IN ('cust_new','cfg','golive','open_g','open_ok','ask','paper','paper_ok','match')" + (" AND party=?" if who else "") + " ORDER BY ts DESC, rowid DESC LIMIT 4000"
    out, tot, more = [], {"our": {}, "in": {}, "out": {}, "n": 0}, False
    for r in s.q(q, (a, b) + ((who,) if who else ())):
        d = json.loads(r["d"])
        sd = _SK.get(r["kind"]) or (_SK.get(d.get("kind")) if r["kind"] == "rev" else "") or ""
        L = B.lines(s, r["id"])
        our, mon, gold = {}, {}, {}
        for ac, u, v in L:
            h = ac.split(":")[0]
            if u in B.CUR or u[0] == "g":
                if h in OURS:
                    our[u] = round(our.get(u, 0) + OURS[h] * v, 3)
                elif h in ("safe", "kur", "srf", "d"):
                    mon[u] = round(mon.get(u, 0) + v, 2)
                elif h == "scrap":
                    gold[u] = round(gold.get(u, 0) + v, 3)
        our, mon, gold = ({u: v for u, v in x.items() if abs(v) > .004} for x in (our, mon, gold))
        if r["kind"] == "party" and not our or side == "debt" and not our or side not in ("", "debt") and sd != side and not (side == "cust" and sd == "sale" and our):
            continue
        for u, v in our.items():
            tot["our"][u] = round(tot["our"].get(u, 0) + v, 3)
        for u, v in mon.items():
            t = tot["in" if v > 0 else "out"]
            t[u] = round(t.get(u, 0) + abs(v), 2)
        tot["n"] += 1
        if len(out) >= n:
            more = True
            continue
        out.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "side": SIDEN[sd], "say": "رصيد سابق" if r["kind"] == "party" else B.name_of(r["kind"], d), "name": d.get("sup") or d.get("shop") or d.get("name") or d.get("to") or (d.get("of") or {}).get("name") or "",
                    "what": "" if r["kind"] == "party" else B._say(r["kind"], d), "no": d.get("vno") or (r["ref"] if r["kind"] in ("sale", "buy", "void") else ""), "our": our, "mon": mon, "gold": gold, "undone": B.undone(s, r["id"]),
                    "can": r["kind"] in B.TURN and not (r["kind"] == "deb0" and not d.get("old")) and not (r["kind"] == "ans" and not d.get("ok"))})
    return {"rows": out, "tot": tot, "more": more}


def rep(s, k, a, b):
    """One table for a whole side over a period: {head, num, rows, tot}. The screen and the paper draw the same one."""
    flat = "(b.kind IN ('rev','void') OR EXISTS (SELECT 1 FROM bk v WHERE v.rev=b.id))"      # a mistake and what put it right are not work done in the period
    f = lambda r, *ks: sum(float(r.get(x) or 0) for x in ks)
    if k == "rcust":
        R = {}
        for r in s.q("SELECT b.id, b.party, l.acct, l.unit, l.amt, substr(b.ts,1,10) day, " + flat + " flat FROM bk b JOIN bl l ON l.op=b.id WHERE b.party<>'' AND (l.acct LIKE 'deb:%' OR l.acct LIKE 'cust:%') AND substr(b.ts,1,10)<=?", (b,)):
            x, v, in_ = R.setdefault(r["party"], {"new": 0, "paid": 0, "left": 0, "bal": 0, "g": 0}), r["amt"], r["day"] >= a and not r["flat"]
            if r["acct"][:4] == "deb:":
                x["left"] += v
                x["new" if v > 0 else "paid"] += abs(v) if in_ else 0
            elif r["unit"] == "g21":
                x["g"] += v
            else:
                x["bal"] += v * (B.rate(s, r["unit"]) or 0)
        nm = {r["phone"]: r["name"] for r in s.q("SELECT phone, name FROM customers")}
        rows = [[nm.get(p) or "", p, round(x["new"]), round(x["paid"]), round(x["left"]), round(x["bal"]), round(x["g"], 2)] for p, x in R.items() if any(abs(v) > .4 for v in x.values())]
        rows.sort(key=lambda r: -r[4])
        return _tab("العملاء والديون", ["العميل", "الجوال", "ديون جديدة", "سدد", "الباقي عليه", "له نقد", "له ذهب (جم)"], rows, {2: 0, 3: 0, 4: 0, 5: 0, 6: 2}, [22, 16, 15, 15, 16, 14, 13])
    if k == "rsup":
        rows = []
        for i, x in B.parties(s, "sup").items():
            t = {}
            for r in s.q("SELECT b.kind, l.acct, l.amt, substr(b.ts,1,10) day, " + flat + " flat FROM bk b JOIN bl l ON l.op=b.id WHERE b.party=? AND l.acct LIKE 'sup:%' AND substr(b.ts,1,10)<=?", (i, b)):
                c, v = r["acct"][-1], -r["amt"]
                t["L" + c] = t.get("L" + c, 0) + v
                if r["day"] >= a and not r["flat"]:
                    w = ("+" if v > 0 else "-") + c
                    t[w] = t.get(w, 0) + abs(v)
            if t:
                rows.append([x["name"], round(f(t, "+g"), 2), round(f(t, "-g"), 2), round(f(t, "Lg"), 2), round(f(t, "+m", "+v")), round(f(t, "-m", "-v")), round(f(t, "Lm", "Lv"))])
        return _tab("الموردون", ["المورد", "استلمنا (جم)", "سددنا (جم)", "باقي ذهب (جم)", "مصنعية علينا", "سددنا منها", "باقي نقد"], rows, {1: 2, 2: 2, 3: 2, 4: 0, 5: 0, 6: 0}, [24, 15, 15, 16, 16, 16, 16])
    if k == "rpend":
        rows = [[x["day"], x["shop"], "أخذنا منه" if x["dir"] == "in" else "أخذ منا", x["name"] + (" " + x["code"] if x.get("code") else ""), x["g"], x["mk"] or None, x["left"]["st"], x["who"]] for x in B.ext_items(s) if a <= x["day"] <= b]
        return _tab("المعلقات", ["التاريخ", "المحل", "الحركة", "القطعة", "الوزن", "المصنعية", "الحالة", "الموظف"], rows, {4: 2, 5: 0}, [13, 18, 13, 28, 11, 14, 17, 14])
    if k == "ram":
        rows = [[x["ts"][:10], x["name"], x["phone"], x["title"], x["code"], x["was"], x["stn"]] for x in ams(s) if a <= x["ts"][:10] <= b or x["st"] in ("here", "sold")]
        return _tab("أمانات العملاء", ["التاريخ", "العميل", "الجوال", "القطعة", "رقمها", "الوزن", "الحالة"], rows, {5: 2}, [13, 20, 16, 24, 13, 11, 22])
    if k == "months":
        M = {}
        for r in s.q("SELECT substr(i.created_at,1,7) m, i.kind, COUNT(DISTINCT i.id) n, SUM(ii.weight) g, SUM(ii.line_total) v FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id WHERE i.status='ok' AND i.kind IN ('sale','purchase') AND COALESCE(ii.outside,0)=0 AND substr(i.created_at,1,10) BETWEEN ? AND ? GROUP BY m, i.kind", (a, b)):
            M.setdefault(r["m"], {})[r["kind"]] = r
        for r in s.q("SELECT substr(ts,1,7) m, SUM(json_extract(d,'$.total')) v FROM bk e WHERE kind='exp' AND COALESCE(json_extract(d,'$.adv'),0)=0 AND substr(ts,1,10) BETWEEN ? AND ? AND NOT EXISTS (SELECT 1 FROM bk x WHERE x.rev=e.id) GROUP BY m", (a, b)):
            M.setdefault(r["m"], {})["exp"] = r
        z = {"n": 0, "g": 0, "v": 0}
        rows = [[m, x.get("sale", z)["n"], round(x.get("sale", z)["g"], 2), round(x.get("sale", z)["v"]), round(x.get("purchase", z)["g"], 2), round(x.get("purchase", z)["v"]), round(x.get("exp", z)["v"] or 0)] for m, x in sorted(M.items())]
        return _tab("شهر بشهر", ["الشهر", "فواتير البيع", "باع (جم)", "المبيعات", "اشترى (جم)", "المشتريات", "المصاريف"], rows, {1: 0, 2: 2, 3: 0, 4: 2, 5: 0, 6: 0}, [13, 14, 14, 20, 14, 20, 16])
    if k == "exps":
        x = emps(s, a, b)
        rows = [[r["ts"][:10], r["no"], r["say"], r["to"], r["note"], r["total"], r["who"]] for r in x["rows"] if not r["undone"]]
        return _tab("المصروفات", ["التاريخ", "السند", "النوع", "لمن", "ملاحظة", "المبلغ (ر.ي)", "كتبها"], rows, {5: 0}, [13, 14, 17, 18, 26, 18, 15])
    if k == "emprep":
        rows = [[u["name"], round(u["adv"]), round(u["other"]), round(u["left"])] for u in emps(s, a, b)["staff"]]
        return _tab("حسابات الموظفين", ["الموظف", "سحب في الفترة", "مصاريف له", "مجموع المسجل عليه"], rows, {1: 0, 2: 0, 3: 0}, [26, 20, 20, 22])
    raise GoldError("نوع التقرير غير معروف")


def _tab(title, head, rows, num, w):
    t = [None] * len(head)
    for i in num:
        t[i] = round(sum(float(r[i] or 0) for r in rows), 2)
    t[0] = "المجموع"
    return {"title": title, "head": head, "rows": rows, "num": num, "w": w, "total": t}


REPS = ("rcust", "rsup", "rpend", "ram", "months", "exps", "emprep")
DO = {"am_in": do_am_in, "am_sub": do_am_sub, "am_out": do_am_out, "am_pay": do_am_pay, "open_g": do_open_g, "open_ok": do_open_ok, "pend_who": do_pend_who, "ext_note": do_ext_note, "emp_back": do_emp_back}
SHUT = {"move", "match", "open_g", "open_ok"}                         # what is done inside the safe
