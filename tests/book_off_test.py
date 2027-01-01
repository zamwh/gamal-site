"""1 Jan 2027: the money and weight book on the second laptop working alone (the main one off), a seller on his phone meanwhile; afterwards three books say the same."""
import base64, io, json, os, random, re, sqlite3, sys, tempfile, threading, time, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import core, ops, pos_sync, sync_client, till_link as T, till_off as F, till_relay as RL, live_lock, invoice_link
from pos_harness import make_app
import holdings; holdings.is_open = lambda *a: True      # the safe's password is holdings_test.py's work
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
r_ = api.book_do('golive', {'price': 300000, 'buy': 290000, 'usd': 1600, 'sar': 420, 'open': {'safe:YER': 20e6, 'safe:USD': 1000, 'kur:YER': 3e6, 'scrap:g21': 200, 'cuts:g21': 30, 'links:g21': 4}}); assert r_['ok'], r_
assert api.shift_open({'YER': 2000000})['ok']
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
raw = b"".join(open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(off.dir) for f in fs)
check("2 the copy has its own key for the site, never the shop's", SK.encode() in raw and KEY.encode() not in raw and L.net == (URL, SK))
rawm = b"".join(open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(s.base_dir) for f in fs if f.endswith(".db"))
check("3 and that key is not in the main book (its copies go to Telegram)", SK.encode() not in rawm)
check("4 the site knows the second laptop's key", pos_sync._branch_for(S, SK) == pos_sync._branch_for(S, KEY))
def bad(k):
    try: pos_sync._branch_for(S, k); return False
    except core.GoldError: return True
check("5 a made-up key is refused, there and at the relay", bad("gs_" + "x" * 32) and bad(""))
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
tills(); tills(); ph("open", {"cash": {"YER": 0}})
W = lambda c: s.piece(c)["weight"]
sale = lambda c, **k: dict({"items": [{"code": c}], "price": round(s.piece(c)["weight"] * 300000), "pays": [{"m": "cash", "cur": "YER", "amt": round(s.piece(c)["weight"] * 300000)}], "customer_name": "عميل", "customer_phone": ""}, **k)
fresh()
with Off_():
    copy = off.app.store
    check("6 the copy works by the book too", book.on(copy) and do("list_book", "start")["data"]["boss"])
    a = must(do("create_sale", sale(C[0])), "sale"); w = W(C[1])
    must(do("create_sale", sale(C[1], items=[{"code": C[1], "resize": .5}, {"scrap": {"name": "كسر", "weight": 2, "amount": 560000}}], price=round((w + .5) * 300000), pays=[{"m": "cash", "cur": "USD", "amt": 100}], credit=True, days=9, phone="777333444", customer_phone="777333444", customer_name="آجل")), "credit")
    no = copy.one("SELECT number FROM invoices WHERE customer_name='آجل'")["number"]
    v = bk("debt_pay", {"no": no, "pays": [{"m": "kur", "cur": "YER", "amt": 100000}]}); check("7 its own numbers while alone", v["number"].startswith("RC-9"), v)
    bk("pledge", {"no": no, "what": "أسورة", "g": 12, "days": 9}); bk("cust_in", {"phone": "777000111", "name": "سالم", "pays": [{"m": "cash", "cur": "YER", "amt": 400000}]})
    must(do("create_sale", sale(C[2], phone="777000111", customer_phone="777000111", bal=[{"cur": "YER", "amt": 400000}], pays=[{"m": "srf", "cur": "YER", "amt": round(W(C[2]) * 300000) - 400000}])), "from his balance")
    must(do("create_purchase", {"items": [{"type": "كسر ذهب", "karat": 21, "weight": 2, "origin": "خليجي"}], "customer_name": "بائع", "pays": [{"m": "cash", "cur": "YER", "amt": 580000}]}), "buy")
    bk("short", {"code": C[3], "cut": .5}); bk("long", {"code": C[4], "src": [{"t": "cuts", "g": 1}, {"t": "piece", "code": C[3], "g": .5, "w1": round(W(C[3]) - 1, 3)}]})
    e = bk("party", {"t": "ext", "name": "محل النور"})["id"]; i = bk("ext_new", {"shop": e, "dir": "in", "what": "piece", "name": "خاتم", "g": 5, "mk": 9000})["id"]; must(do("create_sale", {"items": [{"ext": i, "amount": 1550000}], "pays": [{"m": "cash", "cur": "YER", "amt": 1550000}], "customer_name": "خارجي"}), "ext sale"); bk("ext_set", {"id": i, "how": "scrap"}); bk("ext_new", {"shop": e, "dir": "out", "what": "piece", "code": C[5], "mk": 5000})
    p = bk("party", {"t": "sup", "name": "مورد"})["id"]; bk("sup_in", {"sup": p, "mode": "gold", "g": 20, "mk": 90000}); bk("sup_scrap", {"sup": p, "g": 8}); bk("sup_pay", {"sup": p, "what": "m", "pays": [{"m": "cash", "cur": "YER", "amt": 50000, "src": "safe"}, {"m": "cash", "cur": "YER", "amt": 40000}]})
    x = bk("exp", {"cat": "إيجار", "pays": [{"m": "cash", "cur": "YER", "amt": 30000, "src": "safe"}]}); bk("rev", {"id": x["id"], "why": "غلط مرتين"}); bk("move", {"a": "safe", "b": "kur", "cur": "YER", "amt": 1000000}); bk("cfg", {"usd": 1650}); bk("match", {"rows": [{"a": "safe", "u": "YER", "got": book.bal(copy, "safe") - 7, "why": "فكة"}]})
    vi = must(do("create_sale", sale(C[6])), "to void"); must(do("void_invoice", vi["number"], "غلط"), "void")
    check("8 every kind of work was accepted while alone", not FAILS, FAILS)
    # meanwhile a seller on his phone, and the site hears the second's work
    until(lambda: S.piece(C[4])["weight"] == copy.piece(C[4])["weight"], 30); check("9 the site hears of it meanwhile", S.piece(C[4])["weight"] == copy.piece(C[4])["weight"] and S.piece(C[0])["status"] == "sold", (S.piece(C[4])["weight"], copy.piece(C[4])["weight"]))
    r = ph("sale", {"name": "من الجوال", "items": [{"code": C[7]}], "price": round(W(C[7]) * 300000), "pays": [{"m": "cash", "cur": "YER", "amt": round(W(C[7]) * 300000)}]}); check("10 a phone's sale reaches the second laptop", until(lambda: copy.piece(C[7])["status"] == "sold", 30))
    t = must(do("stocktake_start", None), "count"); left = ops._expected(copy, None); codes = [c if isinstance(c, str) else c["code"] for c in left]
    for k in range(0, len(codes), 20): must(do("stocktake_add", t["id"], [{"code": c} for c in codes[k:k + 20]]), "scan")
    must(do("stocktake_close", t["id"]), "close count"); q = ops.current_shift(copy, copy.one("SELECT id FROM users WHERE username='owner'")["id"]); c3 = book.curs(copy, "d:" + q["id"]); must(do("shift_close", dict(c3, YER=c3["YER"] - 500), "نقص فكة", "123456"), "close shift")
    exp = book.curs(S, "d:" + S.one("SELECT id FROM shifts WHERE desk=? AND closed_at IS NULL", (U,))["id"]); ph("hand", {"cash": exp}); time.sleep(1)
    must(do("desk_do", "approve", {"id": S.one("SELECT id FROM shifts WHERE desk=? ORDER BY opened_at DESC", (U,))["id"], "got": exp}), "approve"); until(lambda: book.bal(copy, "adv:" + U) == 0 and copy.one("SELECT 1 FROM shifts WHERE desk=? AND ok_at IS NOT NULL", (U,)), 25)
    r = must(do("close_day"), "close day"); check("11 the drawers and the day are closed alone", not FAILS and any("الخزنة" in x for x in r["lines"]), (FAILS, r))
    time.sleep(2); d2 = dump(copy)
check("12 the main laptop is on again: all handed over", st()["st"] == "up" and not off.owes(), st())
for _ in range(4): sync_client.run_once(s)
B_ = lambda q: {(r["acct"], r["unit"]): round(r["a"], 2) for r in q.q("SELECT acct, unit, SUM(amt) a FROM bl GROUP BY acct, unit") if abs(r["a"]) > .004}
check("13 three books, one money: main, second, site", B_(s) == B_(copy) == B_(S), [{k: (B_(s).get(k), B_(copy).get(k), B_(S).get(k)) for k in set(B_(s)) | set(B_(copy)) | set(B_(S)) if not B_(s).get(k) == B_(copy).get(k) == B_(S).get(k)}])
D = diff(dump(s, ("notifications", "presses")), {k: v for k, v in d2.items() if k != "presses"}); cu = lambda q: sorted((r['id'], r['name'], r['phone']) for r in q.q('SELECT * FROM customers')); cu(s) == cu(copy) and D.pop('customers', 0)
def strip(rows): return sorted(json.dumps({k: v for k, v in r.items() if k not in ("far",)}, ensure_ascii=False, default=str) for r in rows)
check("14 every operation once, the same in both, word for word", strip(s.q("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk")) == strip(copy.q("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk")), [x for x in strip(s.q("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk")) if x not in strip(copy.q("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk"))][:2] + [x for x in strip(copy.q("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk")) if x not in strip(s.q("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk"))][:2])
D.pop("bk", 0); check("15 THE TWO BOOKS ARE THE SAME, row by row", not D, {k: v for k, v in D.items() if k != "pieces"})
n1 = s.one("SELECT COUNT(*) n FROM bk")["n"]
for _ in range(3): sync_client.run_once(s)
check("16 and nothing is added by later rounds", s.one("SELECT COUNT(*) n FROM bk")["n"] == n1 == S.one("SELECT COUNT(*) n FROM bk")["n"], (n1, s.one("SELECT COUNT(*) n FROM bk")["n"], S.one("SELECT COUNT(*) n FROM bk")["n"]))
print("SUMMARY %d / %d" % (OK, N)); os._exit(0 if OK == N else 1)
