"""Dec 2026: the real mode is entered with a 6-digit code from the owner's Telegram, and by one computer only (live_lock.py).
Real HTTP between the shop programs and the server; only Telegram and the server's restart are replaced."""
import json, os, re, sys, tempfile, time, urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import control, core, golive, invoice_link, live_lock, pos_sync, sync_client, app as APP
k = kit(); web = k.server
restarts = []; control.restart_later = lambda: restarts.append(1)
import web as W
W.LIMITS["live"] = (500, 3600)                       # the wide door is tested apart (28)
k.store.set_setting("telegram", dict(k.store.setting("telegram"), staff={"111": "المالك", "222": "موظف"})); k.store.db.commit()
import socket
web.start(); PORT = web.httpd.server_address[1]; time.sleep(.3)
URL = "http://127.0.0.1:%d" % PORT
IP = {"v": "10.0.0.1"}
_o = urllib.request.urlopen
def uo(r, *a, **kw):
    if isinstance(r, urllib.request.Request): r.add_header("Cf-Connecting-Ip", IP["v"])
    return _o(r, *a, **kw)
urllib.request.urlopen = uo
class PC:
    """One computer with the shop program."""
    def __init__(self, name, ip):
        self.name, self.ip, self.d = name, ip, tempfile.mkdtemp()
        a = self.app = APP.App.__new__(APP.App); import threading
        a.lock = threading.RLock(); a.server = None; a._sync = a._upd = a._dev = object(); a.base_logo = ""; a.analytics = None; a.agent = None
        a.store = core.Store("demo", self.d); c = sync_client._cfg(a.store); c["url"] = URL; sync_client._save(a.store, c)
        def load(mode): a.store.close(); a.store = core.Store(mode, self.d)
        a.load = load; self.api = APP.Api(a)
    def _do(self, f):
        IP["v"] = self.ip; APP.write_mode = lambda m: None
        g = socket.gethostname; socket.gethostname = lambda: self.name
        try: return f()
        finally: socket.gethostname = g
    ask = lambda self: self._do(self.api.live_ask)
    enter = lambda self, c: self._do(lambda: self.api.live_enter(c))
    link = lambda self: self._do(lambda: sync_client.pair_round(self.app.store, self.app.lock))
    sync = lambda self: self._do(lambda: sync_client.run_once(self.app.store, timeout=20, lock=self.app.lock))
    def setup(self): return self.api.setup_live("المالك", "boss", "Strong#2026", [{"name": "المحل", "address": "إب"}])
def tg(): time.sleep(.25); return [x for m, x in k.sent if m == "sendMessage"]
def codes(): return [(re.search(r"الحقيقي: (\d{6})", x["text"]).group(1), x) for x in tg() if "رمز الوضع الحقيقي:" in x["text"]]
def alerts(w): return [x for x in tg() if w in x["text"]]
def again():                                          # the minute between two requests has passed
    with k.app.lock:
        s = k.app.store; s.set_setting("live_asks", []); s.set_setting("live_notes", []); s.db.commit()
def age(sec):
    with k.app.lock:
        s = k.app.store; c = s.setting("live_codes"); [v.update(ts=v["ts"] - sec) for v in c.values()]; s.set_setting("live_codes", c); s.db.commit()
shop, lap = PC("SHOP-PC", "10.0.0.1"), PC("LAPTOP", "10.0.0.2")

r = shop.api.switch_mode("live")
check("1 the program can't switch to the real mode by itself", not r["ok"] and shop.app.store.mode == "demo", r)
r = shop.ask(); cs = codes()
check("2 the code goes to the owner only, with the computer's name and the time", r["data"]["status"] == "code" and len(cs) == 1 and str(cs[0][1]["chat_id"]) == "111"
      and "SHOP-PC" in cs[0][1]["text"] and core.now()[:10] in cs[0][1]["text"], (r, cs))
raw = json.dumps([x["value"] for x in k.store.q("SELECT value FROM settings")]) + json.dumps(r)
check("3 the code is never stored or answered in plain text", cs[0][0] not in raw)
r = shop.ask(); check("4 a second request at once: wait a minute", not r["ok"] and len(codes()) == 1, r)
again(); shop.ask(); cs = codes(); r = shop.enter(cs[0][0]) if cs[0][0] != cs[1][0] else {"ok": False}
check("5 a new request cancels this computer's earlier code", len(cs) == 2 and not r["ok"], r)
lap.ask(); lc = codes()[-1][0]; r = lap.enter(cs[1][0]) if lc != cs[1][0] else {"ok": False}
check("6 a code works only on the computer that asked", not r["ok"] and lap.app.store.mode == "demo", r)
with k.app.lock: k.app.store.set_setting("live_fail", {}); k.app.store.db.commit()
age(601); r = shop.enter(cs[1][0])
check("7 a code older than 10 minutes: refused", not r["ok"] and "انتهى" in r["error"] and golive.read_mode(k.dir) == "demo", r)
r = shop.enter(cs[1][0]); check("8 and it is gone", not r["ok"] and "اطلب رمز" in r["error"], r)

again(); shop.ask(); good = codes()[-1][0]; bad = "000000" if good != "000000" else "111111"
rs = [shop.enter(bad) for _ in range(5)]
check("9 five wrong codes: closed for 30 minutes", all(not x["ok"] for x in rs) and "30" in rs[4]["error"], rs[4])
check("10 the owner is alerted with the computer's name", len(alerts("5 رموز غلط")) == 1 and "SHOP-PC" in alerts("5 رموز غلط")[0]["text"])
r = shop.enter(good); r2 = (again(), shop.ask())[1]
check("11 even the right code, and a new request, wait now", not r["ok"] and not r2["ok"] and "دقيقة" in r2["error"], (r, r2))
other = PC("OTHER", "10.0.0.1"); r = other.ask()
check("12 another computer on the same internet address waits too", not r["ok"], r)
with k.app.lock:
    f = k.app.store.setting("live_fail"); [v.update(lock=time.time() - 1) for v in f.values()]; k.app.store.set_setting("live_fail", f); k.app.store.db.commit()

# ---- the right code: the server moves to the real book, the computer is THE live one
demo_n = k.store.one("SELECT COUNT(*) n FROM pieces")["n"]; again(); shop.ask(); good = codes()[-1][0]
arabic = good.translate({48 + i: chr(0x660 + i) for i in range(10)}); r = shop.enter(arabic); time.sleep(.5)
check("13 the right code (also typed in Arabic digits): the program opens the real book", r["ok"] and r["data"]["status"] == "on" and shop.app.store.mode == "live", r)
check("14 the server is marked live and restarts, the trial kept", golive.read_mode(k.dir) == "live" and restarts == [1] and k.store.one("SELECT COUNT(*) n FROM pieces")["n"] == demo_n)
ok = alerts("دخل الوضع الحقيقي"); check("15 the owner is told: which computer, when", len(ok) == 1 and "SHOP-PC" in ok[0]["text"] and core.now()[:10] in ok[0]["text"])
check("16 before the server is back the program waits, nothing breaks", (shop.setup(), shop.link())[1] == "soon")
live = core.Store("live", k.dir); k.app.store = k.store = live
check("17 the real book: settings carried, no trial piece, no code left in it", (live.setting("telegram") or {}).get("token") == "T" and not live.q("SELECT 1 FROM pieces")
      and not live.setting("live_codes") and not live.setting("live_fail"))
r = shop.link(); key1 = sync_client._cfg(shop.app.store).get("key")
check("18 the computer links by itself", r == "linked" and key1 and not shop.sync().get("error"), r)
again(); IP["v"] = shop.ip
try: urllib.request.urlopen(urllib.request.Request(URL + "/api/pos/live_enter", json.dumps(dict(sync_client.computer_id(lap.d), code=good)).encode(), {"Content-Type": "application/json"})); used = True
except urllib.error.HTTPError as e: used = False
check("19 the used code opens nothing again", not used)
check("20 on the real book the old shared key and the card open nothing", live_lock.branch_of(live, "x") is None and pos_sync.keys(live, None) and live_lock.branch_of(live, pos_sync.keys(live, None)[0]["key"]) is None
      and k.admin("/api/admin/pos_keys") == [])

# ---- everybody else is refused
n = len(codes()); r = lap.ask()
check("21 a second computer: refused with the message, no code sent, the owner told its name", r["data"] == {"status": "locked", "msg": live_lock.LOCKED} and len(codes()) == n
      and len(alerts("انرفض")) == 1 and "LAPTOP" in alerts("انرفض")[0]["text"], r)
check("22 no pairing card for it either; it stays on the trial", lap.link() == "trial" and lap.app.store.mode == "demo")
IP["v"] = lap.ip; m = json.loads(urllib.request.urlopen(urllib.request.Request(URL + "/api/pos/update/manifest", b'{"key":""}', {"Content-Type": "application/json"})).read())
check("23 the trial computer still gets the program's updates", "r" in m and "error" not in m, m)
r = shop.api.switch_mode("demo"); r2 = shop.ask()
check("24 the live computer goes to the trial and back without a code", r["ok"] and r2["data"]["status"] == "on" and shop.app.store.mode == "live" and len(codes()) == n, r2)
shop.api.switch_mode("demo"); c = sync_client._cfg(shop.app.store); c["url"] = "http://127.0.0.1:1"; sync_client._save(shop.app.store, c)
r = shop.ask(); check("25 also with no internet", r["ok"] and shop.app.store.mode == "live", r)
r = (lap.app.store.set_setting("sync", {"url": "http://127.0.0.1:1"}), lap.ask())[1]; lap.app.store.set_setting("sync", {"url": URL}); lap.app.store.db.commit()
check("26 but not for another computer", not r["ok"] and lap.app.store.mode == "demo", r)

# ---- «السماح بجهاز حقيقي جديد»
t, cb = k.press("c:g:sys"); check("27 the button is in 🩺", "c:lc" in cb)
t, cb = k.press("c:lc"); check("27b it names the live computer", "SHOP-PC" in t and "c:lca" in cb and any(x.startswith("c:lcr:") for x in cb), t)
k._n += 1; k.bot.handle("T", {"update_id": 5000, "callback_query": {"id": "q", "from": {"id": 222}, "data": "c:lcy", "message": {"chat": {"id": 222}, "message_id": 9}}}); time.sleep(.2)
check("28 a staff member who isn't the owner can't open it", not live_lock.window(live))
t, cb = k.press("c:lca"); check("29 it asks first", "متأكد" in t and "c:lcy" in cb and not live_lock.window(live))
k.press("c:lcy"); again(); third = PC("THIRD", "10.0.0.3")
r = lap.ask(); lc = codes()[-1][0]; r3 = third.ask(); tc = codes()[-1][0]
r = lap.enter(lc); check("30 the window lets one computer in, with its code", r["ok"] and r["data"]["status"] == "on" and lap.app.store.mode == "live" and not live_lock.window(live), r)
r = third.enter(tc); check("31 exactly one: a code sent to another in the same window is refused", r["data"]["status"] == "locked" and third.app.store.mode == "demo", r)
again(); n = len(codes()); r = third.ask(); check("32 the lock is closed again", r["data"]["status"] == "locked" and len(codes()) == n)
lap.setup(); lap.link(); key2 = sync_client._cfg(lap.app.store)["key"]
check("33 each has a key and a letter of its own", key2 and key2 != key1 and len({r["prefix"] for r in live_lock.computers(live).values()}) == 2)

# ---- removing one
pid = sync_client.computer_id(lap.d)["pid"]; t, cb = k.press("c:lcr:" + pid); check("34 removing asks first", "LAPTOP" in t and live_lock.computers(live)[pid]["on"])
k.press("c:lcx:" + pid); r = lap.sync()
check("35 the removed computer is cut off at once, the other works", r.get("error") and sync_client.status(lap.app.store)["refused"] and live_lock.branch_of(live, key1) and not live_lock.branch_of(live, key2), r)
check("36 its customers' invoice links still open", invoice_link.check(live_lock.link_keys(live), "DS000001", invoice_link.sig(key2, "DS000001")))
s = lap.app.store; uid = s.one("SELECT id FROM users WHERE role='owner'")["id"]; s.set_prices(uid, 52000, 50000)
import ops; ops.open_shift(s, uid, 0); p = s.add_piece(uid, "خاتم", 21, 5, "gram", 3000, s.branches()[0]["id"], "new", None, "", True, "خاتم", [])
s.create_sale(uid, [{"code": p["code"]}], "سالم", "777111222", pay_method="cash"); q0 = sync_client.status(s)["queued_sales"]
lap.api.switch_mode("demo"); again(); r = lap.ask(); check("37 it can't come back without the owner", r["data"]["status"] == "locked" and lap.app.store.mode == "demo", r)
k.press("c:lcy"); again(); lap.ask(); r = lap.enter(codes()[-1][0]); lap.link(); q1 = sync_client.status(lap.app.store)["queued_sales"]
check("38 let in again: a new key, and the sales it made meanwhile still wait to be sent", r["ok"] and sync_client._cfg(lap.app.store)["key"] not in ("", key2) and q0 == q1 == 1, (q0, q1))
for _ in range(3): lap.sync()
check("39 and they reach the real website", sync_client.status(lap.app.store)["queued_sales"] == 0 and live.one("SELECT COUNT(*) n FROM invoices WHERE kind='sale'")["n"] == 1)

# ---- back on the trial the lock still holds
golive.go_demo(k.app); k.app.store = k.store = core.Store("demo", k.dir); again(); n = len(codes()); r = third.ask()
check("40 the server back on the trial: another computer is still refused", r["data"]["status"] == "locked" and len(codes()) == n, r)
t, cb = k.press("c:lc"); check("41 and the owner's page still shows the computers", "SHOP-PC" in t and "على التجربة" in t, t)

# ---- Telegram out of order, strangers, floods
b = kit(); b.bot.call = lambda *a, **kw: {"ok": False}; d = {"pid": "a" * 12, "secret": "s" * 30, "name": "X"}
try: live_lock.ask(b.app, d, "1"); r = "sent"
except core.GoldError as e: r = str(e)
check("42 Telegram refused the message: it says so and no code stays", "ما قدرت" in r and not b.store.setting("live_codes"), r)
b.bot.call = lambda *a, **kw: {"ok": True}; b.store.set_setting("live_asks", []); live_lock.ask(b.app, d, "1")
try: live_lock.enter(b.app, dict(d, secret="z" * 30, code="1"), "1"); r = True
except core.GoldError: r = False
check("43 someone with the id but not the secret gets nothing", not r)
sent = 0
for i in range(30):
    try: live_lock.ask(b.app, {"pid": "%012x" % i, "secret": "s" * 30, "name": "X"}, "9"); sent += 1
    except core.GoldError: pass
check("44 one internet address can't flood the owner with codes", sent == 8, sent)
done()
