"""No drawer opens while the shelf is being counted, and a seller's drawer opens only with the shop's shift open (31 Dec 2026)."""
import os, re, sys, threading, time, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import core, desk, ops, pos_sync, sync_client
from pos_harness import make_app
from till_ui_help import free, gold
from web import Server
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:600],)), flush=True)


site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store
class Bot:
    def notify_card(self, *a): pass
    def notify(self, *a): pass
site.bot = Bot(); S.notify_cb = site.bot.notify
key = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(False); s = app.store
class Poke:
    n = 0
    def poke(self): Poke.n += 1
app._sync = Poke()
sync_client.configure(s, "http://127.0.0.1:%d" % PORT, key, "A")
api.login("owner", "123456"); o = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
C = gold(app, 4); s.create_user("s0", "سامي", "seller", "pass000", br); s.create_user("s1", "وليد", "seller", "pass100", br)
sid, wid = (s.one("SELECT id FROM users WHERE username=?", (u,))["id"] for u in ("s0", "s1"))


def act(m, who=None, **d):
    try: return desk.act(site, who or sid, m, d, uuid.uuid4().hex)
    except core.GoldError as e: return {"error": str(e)}


def rnd(n=2):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


# ---- the laptop's own drawer
t = api.stocktake_start()["data"]["id"]
r = api.shift_open(1000); check("1 a count is running: the shop's shift doesn't open", not r["ok"] and "الجرد شغّال" in r["error"], r)
r = api.shift_open(1000, "123456"); check("2 not even with the manager's password", not r["ok"] and "الجرد شغّال" in r["error"], r)
check("3 the cashier's screen says the count, not «open the shift»", "الجرد شغّال" in api.till_lock()["data"], api.till_lock())
api.stocktake_close(t); time.sleep(1.1)
check("4 the count is over: it opens", api.shift_open(1000)["ok"] and api.till_lock()["data"] == "")
check("5 a count begins with the shift open: the selling is locked, as before", api.stocktake_start()["ok"] and api.till_lock()["data"] != "")
r = api.create_sale({"items": [{"code": C[0]}], "customer_name": "علي أحمد", "pay_method": "cash"}); check("6 and refused by the program itself", not r["ok"], r)
api.stocktake_close(s.one("SELECT id FROM stocktakes WHERE status='open'")["id"])
n = api.shift_current()["data"]["expected_now"]; assert api.shift_close(n, "", "123456")["ok"]
# ---- the sellers' drawers
assert api.desk_do("on")["ok"]; rnd(4)
r = act("open", cash=5); check("7 no shift in the shop: no seller's drawer", "وردية المحل مقفولة" in r.get("error", ""), r)
check("8 his page says why before he presses", "وردية المحل" in desk.state(S, S.one("SELECT id, name, role FROM desk_users WHERE id=?", (sid,)))["lock"])
Poke.n = 0; assert api.shift_open(0)["ok"]; check("9 the site is told at once", Poke.n == 1, Poke.n); rnd(1)
check("10 the shift is open: his drawer opens and he sells", act("open", cash=5).get("id") and act("sale", items=[{"code": C[1]}], pay="cash", name="علي أحمد").get("number"))
assert api.stocktake_start()["ok"]; rnd(1)
r = act("open", wid, cash=5); check("11 a count: no new drawer, though the shift is open", "الجرد" in r.get("error", ""), r)
r = act("sale", items=[{"code": C[2]}], pay="cash", name="علي أحمد"); check("12 and the open one doesn't sell", "الجرد" in r.get("error", ""), r)
r = api.desk_do("go"); check("13 «افتح البيع لهم» is refused while the count is open", not r["ok"] and "الجرد شغّال" in r["error"], r)
try: desk.go_on(S); x = ""
except core.GoldError as e: x = str(e)
check("14 from Telegram too", "الجرد شغّال" in x and S.setting("desk_stop"), x)
S.set_setting("desk_stop", None, False); r = act("open", wid, cash=5); check("15 even if the stop itself were lost", "الجرد" in r.get("error", ""), r); S.set_setting("desk_stop", {"at": "x"}, False)
api.stocktake_close(s.one("SELECT id FROM stocktakes WHERE status='open'")["id"])
r = api.desk_do("go"); check("16 the count is over: «افتح البيع لهم» works at once, without waiting for the next round", r["ok"], r)
check("17 and the second seller opens", act("open", wid, cash=5).get("id"))
# ---- edges
assert api.stocktake_start()["ok"]; rnd(1); x = S.setting("desk_shop"); S.set_setting("desk_shop", dict(x, at=time.time() - 15 * 3600), False)
check("18 a laptop that died in the middle of a count doesn't stop the shop for ever", not desk._counting(S))
api.stocktake_close(s.one("SELECT id FROM stocktakes WHERE status='open'")["id"])
old = S.setting("desk_shop"); S.set_setting("desk_shop", None, False); check("19 a laptop not updated yet: nothing is blocked by silence", desk._lock(S) in ("",) or S.setting("desk_stop")); S.set_setting("desk_shop", old, False)
t = ops.stocktake_start(s, o, None)["id"]; s.db.execute("UPDATE stocktakes SET started_at='2026-01-05 10:00:00' WHERE id=?", (t,)); s.db.commit()
s.db.execute("UPDATE shifts SET closed_at=? WHERE desk IS NULL AND closed_at IS NULL", (core.now(),)); s.db.commit()
r = api.shift_open(0); check("20 a count forgotten since another day: its date is said", not r["ok"] and "2026-01-05" in r["error"], r)
check("21 a wrong password doesn't pass it, the manager's does, and the owner is told", not api.shift_open(0, "xxxxxx")["ok"] and api.shift_open(0, "123456")["ok"] and s.one("SELECT 1 FROM notifications WHERE title LIKE '%جرد ما انتهى%'"))
# ---- two things at once on the second laptop: a round on its way and the closing never wait for each other
import inspect, till_off
check("22 the closing takes the round's turn before the book", "sync_client._ROUND if m in" in inspect.getsource(till_off) and sync_client._ROUND.acquire(timeout=1) and sync_client._ROUND.acquire(timeout=1))
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
