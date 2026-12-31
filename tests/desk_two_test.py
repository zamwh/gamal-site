"""Two laptops and the sellers' browsers together (desk.py + till_off.py): the main laptop is off, the accountant counts, approves the drawers and closes the day
from the second one while the sellers sold on the site. Then the main one comes back, and the three books must agree."""
import base64, io, json, os, random, re, sqlite3, sys, tempfile, threading, time, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import core, ops, pos_sync, sync_client, till_link as T, till_off as F, till_relay as RL, live_lock, invoice_link
from pos_harness import make_app
from till_ui_help import free, gold
from web import Server
from PIL import Image
OK = N = 0
HOLE = {"lan": ""}


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:1500],)), flush=True)


def until(f, sec=20):
    end = time.time() + sec
    while time.time() < end:
        if f(): return True
        time.sleep(.05)
    return False


# ---- the site
site, _ = make_app(False); site.server = Server(site, free(), "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % site.server.port
S.set_setting("storefront", {"only": False}); S.db.commit()
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
# ---- the main laptop
app, api = make_app(True); s = app.store; port = free(); app._sync = None
sync_client.configure(s, URL, KEY, "A")
app._hub = T.Hub(app, (port,), free()); api.login("owner", "123456")
o = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
s.create_user("sami", "سامي", "seller", "123456", br)
C = gold(app, 40)
for _ in range(14): sync_client.run_once(s)
check("1 the main laptop's pieces are on the site", all(S.one("SELECT 1 FROM pieces WHERE code=?", (c,)) for c in C))
# ---- the second
code = api.till_pair()["data"]["code"]; home = tempfile.mkdtemp(); keep, core.BASE_DIR = core.BASE_DIR, home
hid = app._hub.id
def card(ip, p, timeout=.6): return None if HOLE["lan"] else {"id": hid, "ip": "127.0.0.1", "port": port, "till": 1}
T._card = card; T.find = lambda want=None, *a, **k: [c for c in [card(0, 0)] if c]
T.join(code, (port,)); L = T.Link((port,), free(), .25); L.off = F.Off(home); L.off.every = 1.5
near = T.Link._near
def _near(self, hd, box, t):
    if HOLE["lan"]: raise T.Down("away")
    return near(self, hd, box, t)
T.Link._near = _near
L.start(); B = T.SecondApi(T.SecondApp(), L); core.BASE_DIR = keep; off = L.off
st = lambda: B.tl_state()["data"]
def do(m, *a): return B.tl_call(m, list(a))
def fresh(): time.sleep(1); until(lambda: off.ready() and off.head.get("v") == L.v and time.time() - off.got < 1.2 and st()["st"] == "up", 25); time.sleep(.3)
def tills(): sync_client.run_once(s)
until(lambda: off.ready()); tills(); do("login", "owner", "123456"); fresh()
SK = app._hub.devices[0]["skey"]

import desk
class Bot:
    def notify_card(self, *a): pass
    def notify(self, *a): pass
site.bot = Bot(); S.notify_cb = site.bot.notify
class Off_:
    """The main laptop's program, off and on again."""
    def __enter__(self):
        HOLE["lan"] = "off"; app._hub._listen_on = False; app._hub._site = lambda: None; ln = RL._line(KEY); ln.seen = 0; self.t = time.time()
        assert until(lambda: st()["st"] == "off", 20), st()
    def __exit__(self, *a):
        del app._hub._site; HOLE["lan"] = ""
        self.ok = until(lambda: st()["st"] == "up" and not off.owes(), 60)


def dump(st_, skip=()):
    out = {}
    for t in sorted(F.TABLES | {"presses"}):
        if t in ("settings", "users", "notifications") or t in skip: continue
        cols = [c["name"] for c in st_.q("PRAGMA table_info(%s)" % t) if c["name"] != "signature" and not (c["name"] == "id" and "INT" in (c["type"] or "").upper())]
        out[t] = sorted(json.dumps([r[c] for c in cols], ensure_ascii=False, default=str) for r in st_.q("SELECT * FROM %s" % t))
    return out


def diff(a, b): return {t: ([x for x in a[t] if x not in b[t]][:3], [x for x in b[t] if x not in a[t]][:3]) for t in a if a[t] != b[t]}


def must(r, what=""):
    if not r.get("ok"): print("   refused:", what, r); FAILS.append((what, r))
    return r.get("data")


FAILS = []
s.create_user("walid", "وليد", "seller", "123456", br); s.create_user("acc", "المحاسب", "accountant", "12345678", br)
check("1 turned on from the main laptop", api.desk_do("on")["ok"], api.desk_do("on"))
desk.pull(app); fresh()
uid = {n: s.one("SELECT id FROM users WHERE username=?", (n,))["id"] for n in ("sami", "walid")}
import uuid
def act(n, m, **d): return desk.act(site, uid[n], m, d, uuid.uuid4().hex)
def books(a, b, what, skip=()):
    x = diff(dump(a, skip), dump(b, skip)); check(what, not x, json.dumps(x, ensure_ascii=False)[:1400])
act("sami", "open", cash=900000); act("walid", "open", cash=2000)
x1 = act("sami", "sale", items=[{"code": C[0]}], pay="cash", name="علي أحمد", phone="770111222")
desk.pull(app); fresh()
check("2 the second laptop has it in its copy, with where the list stopped", (do("login", "acc", "12345678"), do("desk_state")["data"]["desks"])[1][0]["sales_n"] + do("desk_state")["data"]["desks"][1]["sales_n"] == 1)
check("3 the accountant approves a device from the second laptop, through the main one", do("desk_do", "go")["ok"])
with Off_():
    copy = off.app.store
    x2 = act("walid", "sale", items=[{"code": C[1]}], pay="cash", credit=True, paid=3000, name="آجل عبر البائع", phone="773000999")
    x3 = act("sami", "buy", items=[{"weight": 2}], name="بائع كسر")
    act("sami", "pay", phone="773000999", amount=1000)
    check("4 the main laptop is off: what they sell comes down to the second one", until(lambda: copy.one("SELECT COUNT(*) n FROM debts WHERE desk IS NOT NULL")["n"] == 1, 15))
    do("logout"); do("login", "owner", "123456")
    r = do("void_invoice", x1["number"], "رجع")
    check("5 the owner cancels a seller's invoice from there", r["ok"] and r["data"]["from"] == "سامي" and copy.one("SELECT status FROM invoices WHERE number=?", (x1["number"],))["status"] == "void", r)
    do("logout"); do("login", "acc", "12345678")
    m = do("create_sale", {"items": [{"code": C[2]}], "customer_name": "من الثاني", "pay_method": "cash"}); check("6 the second laptop sells into the shop's own drawer", m["ok"], m)
    must(do("debt_pay", "773000999", 500), "pay")
    r = do("stocktake_start"); check("7 the accountant starts the count from there: the sellers stop", r["ok"] and bool(S.setting("desk_stop")), r); tid = r["data"]["id"]
    must(do("stocktake_add", tid, [{"code": p["code"], "ts": core.now()} for p in copy.q("SELECT code FROM pieces WHERE status IN ('available','reserved')")]), "add"); must(do("stocktake_close", tid), "count")
    e = {n: ops.shift_numbers(S, desk._mine(S, uid[n]))["expected_now"] for n in uid}
    act("sami", "hand", cash=e["sami"]); act("walid", "hand", cash=e["walid"] - 100)
    sh = do("shift_current")["data"]; must(do("shift_close", sh["expected_now"], "", "12345678"), "shift")
    r = do("close_day"); check("8 not before he approves the drawers", not r["ok"] and "موافقتك" in r["error"], r)
    for x in do("desk_state")["data"]["desks"]: must(do("desk_do", "approve", {"id": x["id"]}), "approve")
    r = do("close_day"); check("9 he closes the day alone from the second laptop", r["ok"] and any("وليد" in l and "عجز" in l for l in r["data"]["lines"]), r)
    books(S and copy, copy, "10 (the copy reads whole)")
    q = "SELECT number,total,status,cash_in,cash_out,desk FROM invoices WHERE desk IS NOT NULL ORDER BY number"
    check("11 its copy and the site agree on the sellers' papers", copy.q(q) == S.q(q), (copy.q(q), S.q(q)))
    keep = dump(copy)
desk.pull(app); fresh()
now_ = dump(s)
bad_ = {t: ([x for x in keep[t] if x not in now_[t]][:2], [x for x in now_[t] if x not in keep[t]][:2]) for t in keep if keep[t] != now_[t] and t != "presses"}
check("12 the main laptop is back: its book is the second one's, row by row", not bad_, json.dumps(bad_, ensure_ascii=False)[:1500])
check("13 the day is closed there too", s.setting("closed_day") == core.today().isoformat() and not s.one("SELECT 1 FROM shifts WHERE closed_at IS NULL"))
check("14 the debt after three payments from three places", __import__("ledger").owed(s, "773000999") == x2["total"] - 3000 - 1000 - 500, __import__("ledger").owed(s, "773000999"))
desk.pull(app); desk.pull(app)
check("15 and at the sellers'", __import__("ledger").owed(S, "773000999") == __import__("ledger").owed(s, "773000999"), __import__("ledger").owed(S, "773000999"))
check("16 nothing was refused, no message of a lost line", not FAILS and not s.q("SELECT title FROM notifications WHERE title LIKE '%ما انحفظت%' OR title LIKE 'راجع%'"), (FAILS, s.q("SELECT title,body FROM notifications WHERE kind='till'")))
assert api.shift_open(0)["ok"]; desk.pull(app)
check("17 the site heard that the day is closed", not S.setting("desk_stop") and act("sami", "open", cash=5).get("id"))
check("18 the sellers' sign-in codes never reach the second laptop beyond the names it already had", "desk_users" not in F.TABLES and "desk_ev" not in F.TABLES)
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
