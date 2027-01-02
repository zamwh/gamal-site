"""Around the sellers' desks: Telegram's buttons, the real (live) mode, a shop with more than 500 pieces, an old program with a new site and the other way."""
import json, os, sys, tempfile, time, uuid, gzip, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import core, control, desk, live_lock, ops, pos_sync, sync_client
from pos_harness import make_app
from till_ui_help import free, gold
from web import Server, LIMITS
from telegram_bot import Bot
OK = N = 0
def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:900],)), flush=True)
LIMITS["api"] = LIMITS["desk"] = (10 ** 6, 60)
site, _ = make_app(False); site.server = Server(site, free(), "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % site.server.port
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]
s.create_user("sami", "سامي", "seller", "123456", br); s.db.commit(); go = lambda: sync_client.run_once(s, lock=app.lock); go()
# ---- Telegram
S.set_setting("telegram", {"token": "t", "enabled": True, "staff": {"1": "المالك", "2": "المحاسب"}}); S.db.commit()
import control
bot = site.bot = Bot.__new__(Bot); bot.app = site; OUT = []; SENT = []
bot._edit = lambda token, chat, mid, t, k=None: OUT.append((t, json.dumps(k, ensure_ascii=False)))
bot.send = lambda token, chat, t, buttons=None, markup=None: SENT.append((chat, t, buttons))
bot.tech_wait, bot.pw_wait, bot.pin_wait = {}, {}, {}
press = lambda c, chat="1": (bot._control("t", chat, chat, c, 5), OUT[-1])[1]
check("1 the switch is among the features", "c:dk" in press("c:ft")[1] and "موقوف" in press("c:ft")[1])
check("2 only the owner turns it on", "لصاحب المحل فقط" in press("c:dkon", "2")[0] and not desk.on(S) and "شغال" in press("c:dkon")[0] and desk.on(S))
check("3 with the address for the sellers", "/cashier" in press("c:dk")[0])
r, ck = desk.login(site, {"username": "sami", "password": "123456"}, "", "1.1.1.1", "Android"); time.sleep(.4)
b = SENT[-1][2]; check("4 the card reaches both, with the number and two buttons", {x[0] for x in SENT[-2:]} == {"1", "2"} and r["code"] in SENT[-1][1] and len(b) == 2, SENT[-2:])
kb_ = json.dumps(control.kb(site), ensure_ascii=False); check("4b the control menu's first button says how many wait", "الأجهزة الجديدة (1 تنتظر)" in kb_ and "c:nd" in kb_.split("c:g:")[0], kb_[:200])
t_, k_ = press("c:nd", "2"); check("4c its page: the name, the number, accept and refuse", "سامي" in t_ and r["code"] in t_ and b[0]["callback_data"] in k_ and "c:dk0:" in k_, (t_, k_))
n_ = len(SENT); desk.login(site, {"username": "sami", "password": "123456"}, "gm_desk=" + ck["gm_desk"], "1.1.1.1", "Android"); time.sleep(.3); a_ = len(SENT); desk._ASKED.update({x: y - 61 for x, y in desk._ASKED.items()}); r2 = desk.login(site, {"username": "sami", "password": "123456"}, "gm_desk=" + ck["gm_desk"], "1.1.1.1", "Android")[0]; time.sleep(.4)
check("4d he tries again after a minute: the card comes again, the same number; not before", a_ == n_ and len(SENT) == n_ + 2 and r2["code"] == r["code"] in SENT[-1][1], (n_, a_, len(SENT)))
c = "gm_desk=" + ck["gm_desk"]
check("5 the accountant approves from his phone", "وافقت" in press(b[0]["callback_data"], "2")[0] and "المحاسب" in S.one("SELECT by_name b FROM desk_dev")["b"] and "ما فيه جهاز ينتظر" in press("c:nd")[0] and desk.poll(site, c)[0]["st"] == "ok")
check("6 pressed again by the owner: said, nothing breaks", "حُسم" in press(b[0]["callback_data"])[0])
d = desk.login(site, {"username": "sami", "password": "123456"}, c)[1]; c2 = c + "; gm_dsess=" + d["gm_dsess"]
check("7 in", desk.who(S, c2)["name"] == "سامي")
press("c:dk0:" + S.one("SELECT id FROM desk_dev")["id"])
try: desk.who(S, c2); x = False
except desk.Out: x = True
check("8 the device stopped from Telegram is out at once", x)
r1 = desk.login(site, {"username": "sami", "password": "123456"}, c)[0]; S.db.execute("UPDATE desk_dev SET asked=asked-4000"); S.db.commit()
try: desk.decide(S, S.one("SELECT id FROM desk_dev WHERE st='wait'")["id"], True, "x"); x = False
except core.GoldError: x = True
check("9 an old request can't be approved hours later", r1.get("wait") and x)
# ---- more than 500 pieces: nothing on the shelf is taken for sold (it was, before 30 Dec 2026)
go(); C = gold(app, 1230); n = lambda q: q.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"]; have = n(s)
for _ in range(400):
    go()
    if n(S) >= have: break
go(); check("10 1230 pieces: all on the site, all still on the shelf in the program", n(S) == have == n(s), (n(S), n(s), have))
from web import Server as _S
check("11 and the site offers them all", len([p for p in S.list_pieces(stock=True)]) == have)
t0 = time.time(); go(); check("12 an ordinary round stays quick with them", time.time() - t0 < 3, time.time() - t0)
q = json.dumps({"key": KEY}).encode(); plain = urllib.request.urlopen(urllib.request.Request(URL + "/api/pos/sync", q, {"Content-Type": "application/json"})).read()
z = urllib.request.urlopen(urllib.request.Request(URL + "/api/pos/sync", json.dumps({"key": KEY, "z": 1}).encode(), {"Content-Type": "application/json"})).read()
check("13 an older program still gets the plain answer; the new one a packed one, many times smaller", json.loads(plain)["ok"] and json.loads(gzip.decompress(z))["ok"] and len(z) * 8 < len(plain), (len(plain), len(z))); print("     %d KB → %d KB" % (len(plain) // 1024, len(z) // 1024))
# ---- a new program with an older site (no «desk» in the answer)
o = pos_sync.sync
def old(store, data): r = o(store, {k: v for k, v in data.items() if k != "desk"}); r.pop("desk", None); return r
pos_sync.sync = old; x = go(); pos_sync.sync = o
check("14 a site that doesn't know the drawers yet: the program goes on", x.get("ok") and x.get("desk_more") is False, x)
# ---- the real mode
live = core.Store("live", tempfile.mkdtemp()); live.set_setting("book_on", None); live.db.execute("INSERT INTO branches VALUES ('b','جمال المشرقي','إب','','')"); live.db.commit()
o1 = live.create_user("owner", "المالك", "owner", "12345678"); live.set_prices(o1, 52000, 50000); live._one_branch()
class A: pass
la = A(); import threading; la.lock = threading.RLock(); la.store = live; la.bot = None; la.wa = None; la.analytics = None
key = "k" * 40; keep = live_lock.branch_of; live_lock.branch_of = lambda st, k: "b" if k == key else None
sm = core.Store("live", tempfile.mkdtemp()); sm.set_setting("book_on", None); sm.db.execute("INSERT INTO branches VALUES ('m','جمال المشرقي','إب','','')"); sm.db.commit(); o2 = sm.create_user("nash", "المالك", "owner", "12345678"); sm._one_branch(); sm.set_prices(o2, 52000, 50000)
sid = sm.create_user("s1", "بائع", "seller", "123456", "m")
def rnd():
    d = {"key": key, "desk": desk.round_body(sm)}; r = pos_sync.sync(live, d); sm._x = desk.apply(sm, r["desk"], d["desk"]); return r["desk"]
import ops; ops.open_shift(sm, o2, 0)
desk.switch(live, True); rnd(); rnd()
P = live.add_piece(o1, "خاتم", 21, 3, "gram", 2000, "b"); u = lambda: uuid.uuid4().hex
desk.act(la, sid, "open", {"cash": 0}, u()); r = desk.act(la, sid, "sale", {"items": [{"code": P["code"]}], "pay": "cash", "name": "عميل حقيقي"}, u())
check("15 the real mode: a number without the trial's letter", r["number"] == "KS000001", r)
rnd(); i = sm.one("SELECT i.total, i.user_id, p.code FROM invoices i JOIN invoice_items x ON x.invoice_id=i.id JOIN pieces p ON p.id=x.piece_id WHERE i.number='KS000001'")
check("16 a piece entered on the site and sold before the laptop heard of it: it is written there all the same", i and i["code"] == P["code"] and i["total"] == r["total"] and i["user_id"] == sid, i)
try: desk.pos(la, {"key": "wrong", "op": "live"}); x = False
except core.GoldError: x = True
check("17 a computer that isn't the shop's gets nothing", x)
sm.owner_update_user(o2, sid, active=False); rnd()
check("18 a stopped seller: his account closes on the site, his drawer stays to be closed", live.one("SELECT active a FROM desk_users WHERE id=?", (sid,))["a"] == 0 and desk._mine(live, sid) is not None)
dr = desk._mine(live, sid)["id"]; desk.pos(la, {"key": key, "op": "close", "by": "المالك", "u": u(), "d": {"id": dr, "cash": r["total"]}}); rnd()
check("19 the owner closes it, and it is in his name", sm.one("SELECT u.name, h.ok_by, h.counted_cash c FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.id=?", (dr,)) == {"name": "بائع", "ok_by": "المالك", "c": r["total"]})
# ---- yesterday
desk.switch(live, True); sm.owner_update_user(o2, sid, active=True); rnd(); desk.act(la, sid, "open", {"cash": 5}, u()); h = desk._mine(live, sid)["id"]
import datetime as dt
live.db.execute("UPDATE shifts SET opened_at=? WHERE id=?", ((dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3 - 24)).strftime("%Y-%m-%d 10:00:00"), h)); live.db.commit()
hour = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)).hour
def no(m, d):
    try: desk.act(la, sid, m, d, u()); return ""
    except core.GoldError as e: return str(e)
P2 = live.add_piece(o1, "خاتم", 21, 3, "gram", 2000, "b")
check("20 yesterday's drawer must be handed over first", hour < 5 or "لم يُسلَّم" in no("sale", {"items": [{"code": P2["code"]}], "pay": "cash", "name": "علي أحمد"}))
no("hand", {"cash": 5}); live.set_setting("desk_closed", {"day": "2020-01-01", "at": "x"})
check("21 and a new one waits until the owner closes that day", "لم يُغلق" in no("open", {"cash": 1})); desk._boss(live, "go", {}, "المالك", u()); check("22 or lets them begin", no("open", {"cash": 1}) == "")
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
