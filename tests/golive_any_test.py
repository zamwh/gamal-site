"""1 Jan 2027: the new accounts are switched on from ANY laptop, by the owner, the manager or the accountant: the second one beside the main, the second one alone, and never twice."""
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
C = gold(app, 40); import book, desk
assert api.shift_close(ops.current_shift(s, o)['expected_now'], '', '123456')['ok']; assert api.desk_do('on')['ok']
sync_client.run_once(s)
s.create_user("moh", "المحاسب", "accountant", "12345678", br)
import ledger
assert api.shift_open(500000)["ok"]; r_ = api.create_sale({"items": [{"code": C[20]}], "customer_name": "مدين قديم", "customer_phone": "777000999", "credit": True, "paid_now": 0, "pay_method": "credit"}); assert r_["ok"], r_
OWE = ledger.owed(s, "777000999"); assert OWE > 0; assert api.shift_close(ops.current_shift(s, o)["expected_now"], "", "123456")["ok"]
GO = {"price": 300000, "buy": 290000, "usd": 1600, "sar": 420, "open": {"safe:YER": 20e6, "safe:USD": 1000, "kur:YER": 3e6, "scrap:g21": 200, "cuts:g21": 30}}
MODE = sys.argv[1] if len(sys.argv) > 1 else ""
if not MODE:                                                         # three little shops, each in a process of its own
    import subprocess
    R_ = [subprocess.run([sys.executable, __file__, m], capture_output=True, text=True, timeout=300) for m in ("near", "alone", "nonet", "screen")]
    for r in R_: print(r.stdout[-3000:] + (r.stderr[-1500:] if r.returncode else ""))
    print("SUMMARY %d / 4" % sum(r.returncode == 0 for r in R_)); os._exit(0 if all(r.returncode == 0 for r in R_) else 1)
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
pic = io.BytesIO(); Image.new("RGB", (300, 300), "#c9a227").save(pic, "JPEG"); PIC = "data:image/jpeg;base64," + base64.b64encode(pic.getvalue()).decode()

# ================================================================ the main laptop is switched off: the whole program stops (both ways)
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
bk = lambda m, d=None, w="": must(do("book_do", m, d or {}), w or m)
U = S.one("SELECT id FROM desk_users WHERE username='sami'")["id"]
def ph(m, d=None): return desk.act(site, U, m, d or {}, __import__("uuid").uuid4().hex)
import uuid
tills(); tills()
W = lambda c: s.piece(c)["weight"]
sale = lambda c, **k: dict({"items": [{"code": c}], "price": round(s.piece(c)["weight"] * 300000), "pays": [{"m": "cash", "cur": "YER", "amt": round(s.piece(c)["weight"] * 300000)}], "customer_name": "عميل", "customer_phone": ""}, **k)
fresh()
B_ = lambda q: {(r["acct"], r["unit"]): round(r["a"], 2) for r in q.q("SELECT acct, unit, SUM(amt) a FROM bl GROUP BY acct, unit") if abs(r["a"]) > .004}
same = lambda *q: all(B_(x) == B_(q[0]) for x in q)
ids = lambda q: sorted(r["id"] for r in q.q("SELECT id FROM bk"))
do("logout"); do("login", "sami", "123456"); r = do("book_do", "golive", GO); check("a seller can't", not r["ok"] and not book.on(s), r)
do("logout"); assert do("login", "moh", "12345678")["ok"]
if MODE == "near":
    r = do("book_do", "golive", GO); check("1 the accountant, from the second laptop, the main one beside it", r["ok"] and book.on(s), r)
    for _ in range(3): tills()
    check("2 written once, by his name, the old debt with it", book.op(s, s.one("SELECT id FROM bk WHERE kind='golive'")["id"])["who"] == "المحاسب" and s.one("SELECT COUNT(*) n FROM bk WHERE kind='golive'")["n"] == 1 and book.customer(s, "777000999")["owed"] == OWE and book.bal(s, "safe") == 20e6)
    check("3 the site has it too", book.on(S) and same(s, S)); r = api.book_do("golive", GO); check("4 and not again from the main one", not r["ok"] and "من قبل" in r["error"], r)
elif MODE == "screen":
    import asyncio, pos_harness
    from playwright.async_api import async_playwright
    async def main():
        async with async_playwright() as p:
            b, P, errs = await pos_harness.open_ui(p, api, "moh", "12345678", viewport=(1366, 860)); await P.wait_for_timeout(900)
            check("1 the accountant has the button on the first page", await P.locator("#bkTip .btn.gold").count() == 1)
            await P.click("#bkTip .btn.gold"); await P.wait_for_selector("#iG"); check("2 and it opens the page itself", "اللابتوب الرئيسي" not in await P.inner_text("#bkFirst"))
            r = await asyncio.to_thread(do, "book_do", "golive", GO); check("3 pressed on the other laptop meanwhile", r["ok"], r)
            await P.wait_for_function("window._bkRe===1", timeout=15000); check("4 this one is told, and starts again by itself", "بدأ العمل بنظام الحسابات" in await P.inner_text("#modal"))
            await P.wait_for_function("window._bkRe===undefined", timeout=9000); check("5 back at the sign-in", await P.evaluate("USER==null")); check("6 no errors", not errs, errs)
    asyncio.run(main())
elif MODE == "alone":
    fresh()
    with Off_():
        copy = off.app.store; assert api.shift_open(700000)["ok"]; r_ = api.create_sale({"items": [{"code": C[21]}], "customer_name": "آجل الرئيسي", "customer_phone": "777000888", "credit": True, "paid_now": 100000, "pay_method": "credit"}); assert r_["ok"], r_; OWE2 = ledger.owed(s, "777000888")      # the main one sold in the old way, and nobody knew
        check("1 the page opens there with what moves over", do("list_book", "before")["ok"]); r = do("book_do", "golive", GO); check("2 the main one off: the second switches it on by itself", r["ok"] and book.on(copy) and not book.on(s), r)
        check("3 the site hears", until(lambda: book.on(S), 30)); r = do("shift_open", {"YER": 1000000}); check("4 and it works at once by the new book", r["ok"], r)
        a = do("create_sale", sale(C[0])); check("5 a sale", a["ok"], a); r = do("book_do", "old", {"name": "له ذهب", "phone": "777000555", "g": 20, "money": {"YER": 300000}}); check("6 and a customer's old gold", r["ok"], r)
        time.sleep(3)
    for _ in range(4): tills()
    check("7 the main one on again: switched on there too, all handed over", book.on(s) and st()["st"] == "up" and not off.owes(), st())
    check("8 one money, the same operations; nothing of the second one's is missing", same(s, S) and ids(s) == ids(S) and set(ids(copy)) <= set(ids(s)), (ids(copy), ids(s), ids(S)))
    check("9 once, with today's price and the pieces' making inside it, in both", s.one("SELECT COUNT(*) n FROM bk WHERE kind='golive'")["n"] == 1 and s.current_prices()["k21_sell"] == copy.current_prices()["k21_sell"] == S.current_prices()["k21_sell"] == 300000 and not s.one("SELECT 1 FROM pieces WHERE making_value<>0 AND status='available'"), [x.current_prices()["k21_sell"] for x in (s, copy, S)])
    sh = ops.current_shift(s, o); D_ = book.curs(s, "d:" + sh["id"]); print("     the drawer", sh["expected_now"], D_, [(r["id"], r["closed_at"]) for r in s.q("SELECT id, closed_at FROM shifts")][-3:])
    check("11 what the main one sold in the old way meanwhile is in: the debt once, and its drawer's money", book.customer(s, "777000888")["owed"] == OWE2 and book.customer(S, "777000888")["owed"] == OWE2 and D_["YER"] >= 800000, (book.customer(s, "777000888")["owed"], OWE2, D_))
    r = api.shift_close({"YER": D_["YER"]}, "", "123456"); check("12 and that drawer closes with no difference", r["ok"] and not any(r_["diff"] for r_ in book.shorts(s, "2000", "2999")), r)
    check("10 nobody was told of something stuck", not s.one("SELECT 1 FROM notifications WHERE title LIKE '%لم يُكتب%' OR body LIKE '%لم يُكتب%'") and book.customer(s, "777000999")["owed"] == OWE)
else:
    fresh()
    with Off_():
        copy = off.app.store; real = sync_client.run_once
        def cut(*a, **k): raise OSError("no line")
        sync_client.run_once = cut; r = do("book_do", "golive", GO); check("1 apart and without a line: it waits, so it is never written twice", not r["ok"] and "الإنترنت" in r["error"] and not book.on(copy), r)
        until(lambda: not any(x["live"] for x in app._hub.status()["devices"]), 20); r = api.book_do("golive", GO); check("2 the same from the main one while the other is away", not r["ok"] and "الإنترنت" in r["error"] and not book.on(s), r)
        sync_client.run_once = real; r = api.book_do("golive", GO); check("3 the line is back: the main one switches on", r["ok"] and book.on(s), r); sync_client.run_once(s)
        r = do("book_do", "golive", GO); check("4 and the second, pressing after it, hears that it is on", not r["ok"] and "من قبل" in r["error"] and book.on(copy), r)
    for _ in range(3): tills()
    check("5 once in all of them", all(q.one("SELECT COUNT(*) n FROM bk WHERE kind='golive'")["n"] == 1 for q in (s, S)) and same(s, S))
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
