# -*- coding: utf-8 -*-
"""Two laptops of one till that can't hear each other on the shop's Wi-Fi talk through the shop's site (Dec 2026). Runs on the server.

The messages are the same ones till_link.py sends on the shop's network: closed and signed with a key only the two laptops have, so the
server passes them on without being able to read them. Nothing is written anywhere: a message lives here a few seconds.

  main laptop    {"op": "wait"}  stays on the line up to 20 s, gets the next questions   {"op": "ans", "id", "code", "box"}  the answer
  second laptop  {"op": "here"}  is the main one listening?                              {"op": "ask", "hd", "box"}          a question"""
import collections
import hashlib
import hmac
import secrets
import threading
import time

from core import GoldError

HOLD, ANSWER, SEEN = 20, 25, 32
MAX_WAITING, MAX_BOX = 40, 11_000_000
_lk = threading.Lock()
_lines = {}


class _Line:
    def __init__(self):
        self.cv, self.q, self.seen, self.open = threading.Condition(), collections.deque(), 0, {}


def _line(key):
    k = hashlib.sha256(str(key).encode()).hexdigest()
    with _lk:
        if len(_lines) > 200:
            for x in [x for x, v in _lines.items() if time.time() - v.seen > 600]:
                del _lines[x]
        return _lines.setdefault(k, _Line())


def second_of(store, key):
    """The record of a second laptop's own key (also after it was unlinked: "on" says so), or None."""
    for dev, r in (store.setting("till_keys", {}) or {}).items():
        if key and hmac.compare_digest(str(r.get("k") or ""), str(key)):
            return dict(r, dev=dev)
    return None


def put_keys(store, main_key, tills):
    """The main laptop says which second laptops it has. One that is no longer in the list is refused from that moment."""
    old = dict(store.setting("till_keys", {}) or {})
    new = {d: dict(r) for d, r in old.items()}
    now = {str(t.get("id"))[:40]: str(t.get("k"))[:80] for t in tills[:20] if isinstance(t, dict) and len(str(t.get("k") or "")) >= 30}
    for d, r in new.items():
        if r.get("of") == main_key:
            r["on"] = d in now
    for d, k in now.items():
        if d not in new or new[d].get("of") == main_key or new[d].get("k") == k or not new[d].get("on"):      # same key, the main laptop got a new one: it follows
            new[d] = {"k": k, "of": main_key, "on": True}
    new = dict(list(new.items())[-200:])
    if new != old:
        store.set_setting("till_keys", new)
        store.db.commit()


def handle(app, d):
    import pos_sync
    op, key = str(d.get("op") or ""), d.get("key")
    with app.lock:
        sec = second_of(app.store, key)
        if sec:
            pos_sync._branch_for(app.store, sec["of"])
        else:
            pos_sync._branch_for(app.store, key)
    if sec:
        ln = _line(sec["of"])
        there = time.time() - ln.seen < SEEN
        if op == "here":
            return {"here": there, "on": bool(sec["on"])}
        if op != "ask":
            raise GoldError("bad")
        if not there or len(str(d.get("box") or "")) > MAX_BOX:
            return {"none": 1}
        hd = d.get("hd") or {}
        i, ev = secrets.token_hex(8), threading.Event()
        w = {"ev": ev, "taken": False}
        with ln.cv:
            if len(ln.open) >= MAX_WAITING:
                return {"none": 1}
            ln.open[i] = w
            ln.q.append({"id": i, "hd": {k: str(hd.get(k) or "")[:200] for k in ("X-D", "X-R", "X-A")}, "box": str(d.get("box") or "")})
            ln.cv.notify()
        ev.wait(ANSWER)
        with ln.cv:
            ln.open.pop(i, None)
            for x in [x for x in ln.q if x["id"] == i]:
                ln.q.remove(x)
        if "box" in w:
            return {"code": w["code"], "box": w["box"]}
        return {"none": 2 if w["taken"] else 1}          # 1: it never reached the main laptop
    ln = _line(key)
    if op == "ans":
        with ln.cv:
            w = ln.open.get(str(d.get("id")))
            if w:
                w["code"], w["box"] = int(d.get("code") or 0), str(d.get("box") or "")
                w["ev"].set()
        return {"ok": True}
    if op == "wait":
        with ln.cv:
            ln.seen = time.time()
            if not ln.q:
                ln.cv.wait(HOLD)
            ln.seen = time.time()
            out = []
            while ln.q and len(out) < 8:
                x = ln.q.popleft()
                if x["id"] in ln.open:
                    ln.open[x["id"]]["taken"] = True
                    out.append(x)
        return {"q": out}
    raise GoldError("bad")
