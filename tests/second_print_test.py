"""31 Dec 2026, from the shop: only the second laptop is on. A phone sells and adds a piece: the paper and the label must come out of THIS laptop's printer, once,
the counters must show it; and when the main laptop is back it prints again, nothing twice."""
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
check("0b turned on from the main laptop", api.desk_do("on")["ok"], api.desk_do("on"))
desk.pull(app); fresh()
uid = {n: s.one("SELECT id FROM users WHERE username=?", (n,))["id"] for n in ("sami", "walid")}
import uuid
def act(n, m, **d): return desk.act(site, uid[n], m, d, uuid.uuid4().hex)
def books(a, b, what, skip=()):
    x = diff(dump(a, skip), dump(b, skip)); check(what, not x, json.dumps(x, ensure_ascii=False)[:1400])

import app as A_, desk_print, devices, asyncio
from pos_harness import open_ui
from playwright.async_api import async_playwright
desk_print.Printer._ready = lambda self: desk.on(self.app.store)                       # not a Windows here
PRN = [{"name": "EPSON L1250 Series", "default": True}, {"name": "ZDesigner ZD230-203dpi ZPL", "default": False}]
devices.printers = lambda *a: PRN
OUT, SLOW = [], [0]
class Nt:                                                                             # the choice of a printer is made as on Windows
    name = "nt"
    def __getattr__(self, k): return getattr(os, k)
import inspect, textwrap
_src = {"os": Nt()}; _g = dict(F.__dict__, **_src); exec(textwrap.dedent(inspect.getsource(F.Off._print)), _g); F.Off._print = _g["_print"]
def where(api): return "2" if api._app is getattr(off, "app", None) else "1"
def inv_(self, no, opts=None): w = where(self); time.sleep(SLOW[0]); OUT.append((w, no, dict(opts or {}))); return {"ok": True, "data": True}
def lab_(self, code, copies=1, opts=None): OUT.append((where(self), "L:" + code, dict(opts or {}))); return {"ok": True, "data": True}
A_.Api.print_invoice, A_.Api.print_label = inv_, lab_
S.set_setting("desk_adders", {"day": desk._today(), "on": {uid["sami"]: "x"}, "ask": []})
api.ui_pref_set("gm_inv", json.dumps({"margin": 5, "dx": 2})); api.ui_pref_set("gm_label", json.dumps({"dx": 1.5, "ls": "hero", "pr": "ZDesigner on the main one"}))
act("sami", "open", cash=0); desk.pull(app); fresh()
PC = dict(type="خاتم", title="خاتم خليجي", karat=21, weight=5, count=3, mode="gram", mv=6000, origin="خليجي مستورد")
sale = lambda c, n="sami": act(n, "sale", items=[{"code": c}], pay="cash", name="علي أحمد")["number"]
st1 = lambda no: desk_print.state(S, no)
with Off_():
    copy = off.app.store
    r = act("sami", "piece", **PC); c = r["codes"]
    check("1 the second laptop alone: the labels of a piece added on a phone come out of its own label printer", until(lambda: len(OUT) == 3, 40) and [x[:2] for x in OUT] == [("2", "L:" + z) for z in c] and OUT[0][2]["pr"].startswith("ZDesigner ZD230"), OUT)
    check("2 with the shop's own label corrections", OUT[0][2]["dx"] == 1.5 and OUT[0][2]["ls"] == "hero", OUT[0])
    OUT.clear(); n1 = sale(c[0]); check("3 and the invoice, with the shop's margins", until(lambda: len(OUT) == 1, 40) and OUT[0][:2] == ("2", n1) and OUT[0][2]["margin"] == 5 and OUT[0][2]["pr"].startswith("EPSON"), OUT)
    check("4 the phone is told it printed", until(lambda: st1(n1)["st"] == "ok", 10) and st1(n1)["live"], st1(n1))
    check("5 the sale is on the second laptop, the piece no longer for sale there", until(lambda: copy.one("SELECT status FROM invoices WHERE number=?", (n1,)), 10) and copy.one("SELECT status FROM pieces WHERE code=?", (c[0],))["status"] == "sold")
    d = do("list_desk_today")["data"]; check("6 its counters show the whole shop: the phone's sale is there", d["sales_n"] == 1 and d["grams"] == 5 and d["sales_amount"] > 0 and do("shift_current")["data"]["sales_n"] == 0, d)
    time.sleep(1); check("7 nothing came out twice", len(OUT) == 1, OUT)
    SLOW[0] = 3; OUT.clear(); n2 = sale(c[1]); until(lambda: st1(n2)["st"] == "sent", 15)          # the main one comes back while this paper is on its way
SLOW[0] = 0; PR = desk_print.Printer(app); PR.start(); time.sleep(16)
check("8 the main laptop comes back in the middle of a paper: it isn't printed twice", [x[1] for x in OUT].count(n2) == 1 and st1(n2)["st"] == "ok", (OUT, st1(n2)))
OUT.clear(); desk.pull(app); n3 = sale(C[5]); check("9 from then on the main one prints", until(lambda: len(OUT) == 1, 20) and OUT[0][0] == "1", OUT)
SK2 = app._hub.devices[0]["skey"]; OUT.clear()
r2 = desk.pos(site, {"op": "print", "key": SK2, "wait": 0}); n4 = sale(C[6]); r2 = desk.pos(site, {"op": "print", "key": SK2, "wait": 1}); check("10 the main one is there: the second gets no order even if it asks", not r2["jobs"] and until(lambda: len(OUT) == 1, 20) and OUT[0][0] == "1", (r2, OUT))
PR.stop(); PR.join(30); desk_print._SEEN.clear(); n5 = sale(C[7])
ask = lambda key: [x["no"] for x in desk.pos(site, {"op": "print", "key": key, "wait": 0})["jobs"]]
a = ask(KEY); desk_print._SEEN.clear(); S.db.execute("UPDATE desk_job SET sent=sent-20 WHERE st='sent'"); b = ask(SK2); S.db.execute("UPDATE desk_job SET sent=sent-90 WHERE st='sent'"); c_ = ask(SK2)
check("11 an order the main one took and didn't answer isn't handed to the second at once, but isn't lost", n5 in a and n5 not in b and n5 in c_, (n5, a, b, c_))
# ---- the invoice's picture on a line that cuts long answers
own = S.one("SELECT id, name FROM desk_users WHERE id=?", (uid["sami"],)); whole = desk.paper(site, own, n1); got, at = b"", 0
while True:
    b_, size, pages = desk.paper_piece(site, own, n1, 0, at); got += b_; at += len(b_)
    if at >= size: break
check("12 the picture goes in pieces of 24 KB at most, and is whole at the end", len(got) == size and size > desk.PIECE and pages == 1 and Image.open(io.BytesIO(got)).size == Image.open(io.BytesIO(whole[0])).size, (size, len(got)))
try: desk.paper_piece(site, S.one("SELECT id, name FROM desk_users WHERE id=?", (uid["walid"],)), n1, 0, 24576); no = False
except core.GoldError: no = True
check("13 another seller doesn't get it", no)
import web; web.LIMITS["desk"] = web.LIMITS["desk_in"] = (10 ** 6, 60)


async def ui():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome"); cx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); g = await cx.new_page(); errs = []; g.on("pageerror", lambda e: errs.append(str(e)))
        cut = {"n": 0, "hit": 0}
        async def line(route):                                # every second piece is cut on the way
            cut["n"] += 1
            if cut["n"] % 2: cut["hit"] += 1; await route.abort("connectionreset")
            else: await route.continue_()
        await g.route("**/cashier/paper*", line)
        await g.goto(URL + "/cashier"); await g.fill("#u", "sami"); await g.fill("#p", "123456"); await g.click("#f button"); await g.wait_for_selector("#w:not([hidden])")
        w = api.desk_state()["data"]["live"]["wait"][-1]; api.desk_do("dev_ok", {"id": w["id"]}); await g.wait_for_selector("#app:not([hidden])", timeout=9000)
        await g.evaluate("paper(%s,'')" % json.dumps(n1)); await g.wait_for_selector(".ov .pg img", timeout=30000)
        check("14 on the phone the picture arrives whole though the line is cut again and again", cut["hit"] > 2 and await g.evaluate("(async()=>{const i=document.querySelector('.ov .pg img');await i.decode();return i.naturalWidth})()") == 1654, cut)
        await g.unroute("**/cashier/paper*"); await g.route("**/cashier/paper*", lambda r: r.fulfill(status=500, body="{}")); await g.evaluate("document.querySelector('.ov').remove();paper(%s,'')" % json.dumps(n1))
        await g.wait_for_timeout(900); check("15 a fault of the site is said with its number, not blamed on the line", "رمز 500" in await g.inner_text(".ov"), await g.inner_text(".ov"))
        await g.emulate_media(color_scheme="dark"); check("16 the phone's night mode doesn't repaint the page", "light" in await g.evaluate("getComputedStyle(document.documentElement).colorScheme"))
        await cx.close(); await b.close()
        b, L, e2 = await open_ui(p, api, "owner", "123456"); await L.evaluate("go('sale')"); await L.wait_for_timeout(1500); t0 = await L.inner_text("#kpis"); a0 = await L.evaluate("PIECES.length"); await L.evaluate("addCode(%s)" % json.dumps(C[9])); await L.wait_for_timeout(500)
        n6 = await asyncio.to_thread(sale, C[8]); await asyncio.to_thread(desk.pull, app); await L.wait_for_timeout(10500); t1 = await L.inner_text("#kpis")
        check("17 a sale from a phone shows on the cashier by itself: the counters move, the piece leaves, his own invoice stays", "مبيعات المحل كله" in t1 and t0 != t1 and await L.evaluate("PIECES.length") == a0 - 1 and await L.evaluate("CART.length") == 1, (t0, t1, a0, await L.evaluate("PIECES.length")))
        if os.environ.get("SHOTS"): await L.screenshot(path=os.environ["SHOTS"] + "/counters.png")
        check("18 no error", not errs and not e2, (errs, e2)); await b.close()


asyncio.run(ui())
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
