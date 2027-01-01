"""1 Jan 2027: a paper or a label comes out of whichever linked laptop has the printer: pressed on the main one, on the second one, or on a phone. Once, never twice."""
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
check("0 the main laptop's pieces are on the site", all(S.one("SELECT 1 FROM pieces WHERE code=?", (c,)) for c in C))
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
check("0b the drawers are on", api.desk_do("on")["ok"]); desk.pull(app); fresh()
uid = {n: s.one("SELECT id FROM users WHERE username=?", (n,))["id"] for n in ("sami", "walid")}
import uuid
def act(n, m, **d): return desk.act(site, uid[n], m, d, uuid.uuid4().hex)
import app as A_, desk_print, prints, label_print
desk_print.Printer._ready = lambda self: desk.on(self.app.store)                       # not a Windows here
HAS = {"1": {"paper": 1, "label": 1}, "2": {"paper": 0, "label": 0}}
where = lambda: "2" if threading.current_thread().name in ("till-heart", "till-print") or getattr(ON2, "on", False) else "1"
ON2 = threading.local()
prints.can = lambda wait=True: {k: bool(v) for k, v in HAS[where()].items()}
prints.pick = lambda kind, wanted="": "%s-%s" % (where(), kind) if HAS[where()][kind] else ""
label_print.default_printer = lambda: "1-paper" if HAS["1"]["paper"] else ""
OUT, FAIL, SLOW = [], {}, [0]
def gdi(pr, pages, *a, **k):
    if pr in FAIL: raise OSError(FAIL[pr])
    time.sleep(SLOW[0]); [p.load() for p in pages]; OUT.append((pr, k["title"].split()[-1], pages[0].size, a, k))
def tail(lab, pr="", *a):
    if pr in FAIL: raise OSError(FAIL[pr])
    OUT.append((pr or "1-label", lab.get("code") or lab["link"], a))
label_print.gdi_pages, label_print.print_tail = gdi, tail
plat = sys.platform; sys.platform = "win32"; A_.Api._print_gate = threading.Lock(); A_.Api._gate = lambda self: A_.Api._print_gate.acquire(timeout=5)
def press2(m, *a):
    """A button on the second laptop."""
    ON2.on = True
    try: return B.tl_call(m, list(a))
    finally: ON2.on = False
def pr(f, *a):
    OUT.clear(); r = f(*a); return r.get("data", r), [x[:2] for x in OUT]
inv = must(api.create_sale({"items": [{"code": C[0]}], "cash": 10 ** 7, "pay": "cash", "customer_name": "علي أحمد"}), "sale"); no = inv["number"] if inv else ""
seen = lambda k, v: until(lambda: bool(app._hub.prints(k)) == v, 15)
check("1 both printers on the main laptop: as always", pr(api.print_invoice, no) == (True, [("1-paper", no)]) and pr(api.print_label, C[1]) == (True, [("1-label", C[1])]), OUT)
check("2 pressed on the second laptop, which has none: the main one prints", pr(press2, "print_invoice", no, {}) == (True, [("1-paper", no)]), OUT)
HAS["2"].update(paper=1, label=1); assert seen("paper", True)
check("3 the second laptop has its own printers now: what is pressed on it comes out of them", pr(press2, "print_invoice", no, {"margin": 5, "copies": "shop"}) == (True, [("2-paper", no)]) and pr(press2, "print_label", C[1], 2, {"dx": 1.5}) == (True, [("2-label", C[1])]), OUT)
check("4 with the corrections it was asked with", OUT[0][2][:2] == (2, 1.5), OUT)
check("5 and the main one still prints on its own", pr(api.print_invoice, no) == (True, [("1-paper", no)]), OUT)
HAS["1"].update(paper=0); x = pr(api.print_invoice, no); check("6 the invoice printer is moved to the second laptop: pressed on the main one, it comes out there", x == (True, [("2-paper", no)]), x)
a = OUT[0]; HAS["1"].update(paper=1); pr(api.print_invoice, no); check("7 the same page, the same paper", a[2:] == OUT[0][2:], (a, OUT)); HAS["1"].update(paper=0)
check("8 labels stay where their printer is", pr(api.print_label, C[2]) == (True, [("1-label", C[2])]), OUT)
HAS["1"].update(label=0); check("9 the label printer there too", pr(api.print_label, C[2], 1, {"pr": "the old one"}) == (True, [("2-label", C[2])]), OUT)
must(api.save_count_how({"خواتم": {"num": True, "tray": 42, "n": 3}}), "trays"); r = pr(api.print_trays, "خواتم", 1, 3); check("10 the trays' labels there too, and how many came out", r[0] == 3 and [x[0] for x in r[1]] == ["2-label"] * 3, r)
r = pr(api.sheet_print, "sales", {}, {}); check("11 a report", r[0] is True and r[1][0][0] == "2-paper", r)
HAS["1"].update(paper=1); FAIL["1-paper"] = "printer_unavailable"; check("12 Windows says the main one's printer is there, and it refuses: the other laptop prints", pr(api.print_invoice, no) == (True, [("2-paper", no)]), OUT); FAIL.clear()
FAIL["2-paper"] = "printer_unavailable"; check("13 the second's own refuses: the main one prints", pr(press2, "print_invoice", no, {}) == (True, [("1-paper", no)]), OUT); FAIL.clear()
# ---- the phones
P_ = desk_print.Printer(app); P_.start(); sale = lambda c: act("sami", "sale", items=[{"code": c}], pay="cash", name="علي أحمد")["number"]; act("sami", "open", cash=0); desk.pull(app)
HAS["1"].update(paper=0); OUT.clear(); n1 = sale(C[3]); check("14 a phone's sale: out of the laptop that has the printer", until(lambda: OUT, 40) and OUT[0][:2] == ("2-paper", n1) and until(lambda: desk_print.state(S, n1)["st"] == "ok", 10), (OUT, desk_print.state(S, n1)))
S.set_setting("desk_adders", {"day": desk._today(), "on": {uid["sami"]: "x"}, "ask": []}); OUT.clear(); r = act("sami", "piece", type="خاتم", title="خاتم خليجي", karat=21, weight=5, count=2, mode="gram", mv=6000, origin=core.ORIGINS[1])
check("15 and the labels of pieces added on a phone", until(lambda: len(OUT) == 2, 40) and [x[:2] for x in OUT] == [("2-label", c) for c in r["codes"]], OUT); time.sleep(1); check("16 nothing came out twice", len(OUT) == 2, OUT)
# ---- slow, and gone
SLOW[0] = 20; t = time.time(); r = pr(api.print_invoice, no); SLOW[0] = 0; check("17 a slow printer there is waited for, and printed once", r == (True, [("2-paper", no)]) and time.time() - t > 19, r)
HAS["2"].update(paper=0, label=0); seen("paper", False); r = pr(api.print_invoice, no); check("18 no printer anywhere: he is told, nothing hangs", r == ("no_printer", []), r)
HAS["2"].update(paper=1); seen("paper", True); prints.TAKE = 2; HOLE["lan"] = "x"; r = pr(api.print_invoice, no); HOLE["lan"] = ""; time.sleep(4); check("19 the second laptop went away before taking it: told, and it doesn't come out later by surprise", r[0] == "printer_unavailable" and not OUT, (r, OUT))
st_ = api.till_status()["data"]; check("20 the settings say who prints what", until(lambda: (api.till_status()["data"]["devices"][0]["can"] or {}).get("paper") is True, 20) and api.till_status()["data"]["can"] == {"paper": False, "label": False}, api.till_status())
must(B.tl_call("login", ["acc", "12345678"]), "the accountant"); act("sami", "hand", cash=0); desk.pull(app); d_ = [x for x in must(B.tl_call("desk_state"), "state")["desks"] if x["name"] == "سامي"][0]
must(B.tl_call("desk_do", ["approve", {"id": d_["id"]}]), "approve"); check("20b the accountant receives a seller's drawer on his own laptop", S.one("SELECT ok_by k FROM shifts WHERE id=?", (d_["id"],))["k"] == "المحاسب" == s.one("SELECT ok_by k FROM shifts WHERE id=?", (d_["id"],))["k"])
r = B.tl_call("shift_close", [0, "", "12345678"]); check("20c and closes the shop's drawer there, with his own password", r["ok"] and not s.one("SELECT 1 FROM shifts WHERE closed_at IS NULL"), r)
B.tl_call("logout"); x = B._l.call("get_print", ["print_invoice", [no]]); check("21 nobody is signed in there: no paper is given", not x["ok"], x)
check("22 nothing went wrong on the way", not FAILS, FAILS)
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
