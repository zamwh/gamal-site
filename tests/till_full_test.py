"""The two laptops are equal (till_off.py, till_relay.py): with the main one off, the second does the shop's whole work, linked to the site itself.
Afterwards the two books are compared row by row, and the site must have everything once. A real site (web.Server), real sockets."""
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
nn = lambda: S.one("SELECT COUNT(*) n FROM invoices WHERE kind='sale'")["n"]
n0 = nn()
with Off_():
    copy = off.app.store
    # selling in every way, buying, cards, debts, suppliers, pieces with photos, sets, customers
    must(do("cuts_move", "in", 30, "أول رصيد"), "cuttings")
    a = must(do("create_sale", {"items": [{"code": C[0], "making": 2500, "resize": -0.5}], "customer_name": "أحمد", "customer_phone": "777111222", "pay_method": "cash"}), "sale")
    must(do("create_sale", {"items": [{"code": C[1]}, {"weighed": {"type": "خاتم", "weight": 2.5, "karat": 21, "making_mode": "gram", "making_value": 1000, "note": "بدون ملصق"}}], "customer_name": "وزن", "pay_method": "transfer"}), "weighed")
    must(do("create_sale", {"items": [{"code": C[2]}], "customer_name": "آجل", "customer_phone": "777333444", "credit": True, "paid_now": 5000, "due_days": 10}), "credit")
    v = must(do("debt_pay", "777333444", 1000), "debt_pay")
    check("6 a debt paid alone gets its own voucher number", v and v["number"].startswith("RC-9"), v)
    g = must(do("card_issue", {"kind": "gift", "uid": "A1B2C3D4", "amount": 300000, "name": "هدية", "holder": "هدية", "method": "cash"}), "card")
    must(do("card_topup", "A1B2C3D4", 5000), "topup")
    must(do("create_sale", {"items": [{"code": C[3]}], "customer_name": "بطاقة", "gift_card": "A1B2C3D4", "gift_amount": 20000, "pay_method": "cash"}), "gift sale")
    ex = do("exchange_from_invoice", a["scan"]) if hasattr(off.api, "exchange_from_invoice") else None
    must(do("create_sale", {"items": [{"code": C[4]}], "customer_name": "أحمد", "exchange": [{"code": C[0], "scan": a["scan"]}], "pay_method": "cash"}), "exchange")
    vi = must(do("create_sale", {"items": [{"code": C[5]}], "customer_name": "يلغى", "pay_method": "cash"}), "to void"); must(do("void_invoice", vi["number"], "غلط"), "void")
    must(do("create_purchase", {"items": [{"type": "كسر", "karat": 21, "weight": 1.2}, {"type": "خاتم", "karat": 21, "weight": 3, "as_scrap": False}], "customer_name": "بائع"}), "buy")
    sid = must(do("save_supplier", {"name": "مورد"}), "supplier"); must(do("supplier_tx", {"supplier_id": sid, "kind": "buy", "grams": 50, "karat": 21, "amount": 900000}), "supplier tx")
    ph = must(do("upload_photo", PIC), "photo")
    p1 = must(do("add_piece", {"type": "سوار", "karat": 21, "weight": 11, "making_mode": "gram", "making_value": 4000, "branch_id": br, "title": "سوار جديد", "photos": [ph]}), "add piece")
    p2 = must(do("add_piece", {"type": "سبيكة", "karat": 24, "weight": 10, "making_mode": "fixed", "making_value": 1000, "branch_id": br, "title": "سبيكة"}), "add bar")
    must(do("create_sale", {"items": [{"code": p2["code"]}], "customer_name": "سبيكة", "pay_method": "cash"}), "sell the new bar")
    must(do("save_customer", {"name": "أحمد علي", "phone": "777111222", "notes": "x"}), "customer")
    must(do("set_piece_status", C[6], "inactive", "صيانة"), "status"); must(do("set_piece_status", C[6], "available"), "status back")
    must(do("set_prices", {"k21_sell": 61000, "k21_buy": 56000}), "price")
    must(do("save_settings", {"shop": {"address": "عنوان جديد"}, "ai": off.api.get_settings()["data"]["ai"]}), "settings")
    must(do("restock_threshold", 250), "restock")
    must(do("create_user", {"username": "nora", "name": "موظف جديد", "role": "seller", "password": "abc12345", "branch_id": br}), "user")
    must(do("ui_pref_set", "gm_paper", "a5"), "pref")
    check("7 every kind of work was accepted while alone", not FAILS, FAILS)
    check("8 the site hears of it meanwhile: the sales, once each", until(lambda: S.piece(C[4])["status"] == "sold" and S.piece(C[3])["status"] == "sold" and S.one("SELECT 1 FROM pieces WHERE code=? AND status='sold'", (p2["code"],)), 40), nn() - n0)
    check("9 the new piece is on the site with its photo", until(lambda: len(json.loads((S.one("SELECT photos FROM pieces WHERE code=?", (p1["code"],)) or {"photos": "[]"})["photos"])) == 1), S.one("SELECT * FROM pieces WHERE code=?", (p1["code"],)))
    check("10 the gold price too", until(lambda: S.current_prices()["k21_sell"] == 61000))
    u = do("invoice_share", a["number"]); m = re.search(r"/i/([A-Z0-9]+)/([A-Za-z0-9_-]+)", __import__("urllib.parse").parse.unquote(u.get("data") or ""))
    check("11 the customer's WhatsApp link from the second laptop opens", u["ok"] and m and invoice_link.check(live_lock.link_keys(S), m[1], m[2]), u)
    # the end of the day
    t = must(do("stocktake_start", None), "count"); left = [r["code"] for r in copy.q("SELECT code FROM pieces WHERE status IN ('available','reserved')")]
    for i in range(0, len(left), 9): must(do("stocktake_add", t["id"], [{"code": c} for c in left[i:i + 9]][1 if i == 0 else 0:]), "scan")
    must(do("stocktake_close", t["id"]), "close count"); exp = off.api.shift_current()["data"]["expected_now"]
    must(do("shift_close", exp, "", "123456"), "close shift"); must(do("close_day"), "close day")
    check("12 the count, the drawer and the day are closed alone", not FAILS, FAILS)
    until(lambda: not (copy.setting("notice_outbox") or []), 20)
    tg = [x["title"] + x["body"] for x in S.q("SELECT title, body FROM notifications")]
    check("13 the owner's Telegram gets the day's report from the second laptop", any("إقفال اليوم" in x for x in tg) and any("الجرد" in x for x in tg), tg[-6:])
    dead = raw = b"".join(open(os.path.join(off.dir, f), "rb").read() for f in os.listdir(off.dir) if f.startswith("wait"))
    check("14 no password was written on the disk", b"abc12345" not in raw and b"123456\"" not in raw)
    tgn, sn = len(tg), nn(); d2 = dump(copy); u2 = copy.q("SELECT username,name,role,pw_hash,salt FROM users ORDER BY username"); set2 = {k: copy.setting(k) for k in ("shop", "closed_day", "restock", "ui_prefs", "features_off")}; nb = [(x["kind"], x["title"], x["body"]) for x in copy.q("SELECT kind,title,body FROM notifications ORDER BY id")]; print("    outbox", [x["title"] for x in copy.setting("notice_outbox") or []])
check("15 the main laptop is on again: all handed over", st()["st"] == "up" and not off.owes(), st())
n_ = lambda z: [(x["kind"], x["title"], x["body"]) for x in z.q("SELECT kind,title,body FROM notifications ORDER BY id")]
m1 = n_(s)
print("    notes only on main:", [x for x in m1 if x not in nb][:3], "only on second:", [x for x in nb if x not in m1][:3])
D = diff(dump(s), d2)
check("16 THE TWO BOOKS ARE THE SAME, row by row", not D, D)
check("17 accounts and settings too", s.q("SELECT username,name,role,pw_hash,salt FROM users ORDER BY username") == u2 and all(s.setting(k) == v for k, v in set2.items()), {k: (s.setting(k), v) for k, v in set2.items() if s.setting(k) != v})
check("18 the new piece's photo is on the main laptop", os.path.isfile(os.path.join(s.base_dir, "media", "demo", json.loads(s.piece(p1["code"])["photos"])[0])))
stuck = [n["title"] + n["body"] for n in s.q("SELECT title, body FROM notifications WHERE kind='till' AND title NOT LIKE '%ارتبط%'")]
check("19 nothing was left out and nobody is troubled about it", not stuck, stuck)
for _ in range(3): sync_client.run_once(s)
time.sleep(1); tg2 = [x["title"] for x in S.q("SELECT title FROM notifications")]
check("20 the main one's next rounds repeat nothing on the site: no sale and no message twice", nn() == sn and len(tg2) == tgn and not sync_client._pending_sales(s, sync_client._cfg(s)), (sn, nn(), tgn, S.q("SELECT title, body, ts FROM notifications ORDER BY id DESC LIMIT 3"), [(t, S.one("SELECT COUNT(*) n FROM notifications WHERE title=?", (t,))["n"]) for t in set(tg2) if tg2.count(t) > 1]))
check("21 signed in with the new account on the main one", do("logout") and do("login", "nora", "abc12345")["ok"] and do("login", "owner", "123456")["ok"])
x = api.void_invoice(a["number"], "x"); 
print("    ", must(api.shift_open(0, "123456"), "open"), flush=True); fresh()

# ================================================================ the main one woke up and talked to the site before the second reached it
with Off_():
    r = must(do("create_sale", {"items": [{"code": C[10]}], "customer_name": "سبق", "pay_method": "cash"})); q = must(do("add_piece", {"type": "حلق", "karat": 21, "weight": 4, "making_mode": "gram", "making_value": 1, "branch_id": br, "title": "حلق"}))
    must(do("set_prices", {"k21_sell": 62000, "k21_buy": 57000})); until(lambda: S.piece(C[10])["status"] == "sold" and S.one("SELECT 1 FROM pieces WHERE code=?", (q["code"],)) and S.current_prices()["k21_sell"] == 62000, 30); time.sleep(1.1)
    S.set_prices(S.one("SELECT id FROM users WHERE username='owner'")["id"], 63000, 58000)       # and then a newer price from Telegram
    sync_client.run_once(s); check("22 (the main one heard of the sale from the site first)", s.piece(C[10])["status"] == "sold" and s.one("SELECT 1 FROM pieces WHERE code=?", (q["code"],)))
inv = s.invoice(r["number"])
check("23 the sale is written with its own piece, not as a second sale", inv["items"][0]["code"] == C[10] and inv["total"] == r["total"] and not any("مرتين" in n["title"] for n in s.q("SELECT title FROM notifications")))
check("24 the piece that came from both sides is one", s.one("SELECT COUNT(*) n FROM pieces WHERE code=?", (q["code"],))["n"] == 1)
sync_client.run_once(s); check("25 the newer price from Telegram stays, on both", s.current_prices()["k21_sell"] == 63000 and S.current_prices()["k21_sell"] == 63000, (s.current_prices()["k21_sell"], S.current_prices()["k21_sell"]))

# ================================================================ both on, but the Wi-Fi doesn't join them: through the site
fresh(); n1 = s.one("SELECT COUNT(*) n FROM invoices")["n"]; HOLE["lan"] = "cut"
check("26 the Wi-Fi between them cut, both on: joined through the site", until(lambda: st()["st"] == "up" and st().get("far"), 40), st())
t0 = time.time(); r = do("create_sale", {"items": [{"code": C[11]}], "customer_name": "عن طريق الموقع", "pay_method": "cash"}); took = time.time() - t0
check("27 a sale goes to the main laptop at once, with the usual number", r["ok"] and r["data"]["number"].startswith("DS0") and s.piece(C[11])["status"] == "sold" and took < 5, (r, took))
check("28 the same piece can't be sold on the other", not api.create_sale({"items": [{"code": C[11]}], "customer_name": "x", "pay_method": "cash"})["ok"])
rs = []; th = [threading.Thread(target=lambda c=c: rs.append(do("create_sale", {"items": [{"code": c}], "customer_name": "موقع", "pay_method": "cash"}))) for c in C[12:20]]; [x.start() for x in th]; [x.join() for x in th]
check("29 eight at once through the site: eight, once each", sum(x["ok"] for x in rs) == 8 and s.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='موقع'")["n"] == 8, rs[:2])
seen = []; orig = RL.handle
def spy(a, d): seen.append(json.dumps(d)); return orig(a, d)
RL.handle = spy; do("customers", ""); do("create_sale", {"items": [{"code": C[20]}], "customer_name": "سرّي جداً", "pay_method": "cash"}); RL.handle = orig
check("30 the site passes the messages on and can't read them", seen and not any("سرّي" in base64.b64decode(json.loads(x).get("box") or "").decode("utf-8", "ignore") or "777111222" in base64.b64decode(json.loads(x).get("box") or "").decode("latin1") for x in seen))
def ask(k, **d):
    try: return T.relay((URL, k), d, 10)
    except T.Down as e: return str(e)
check("31 a stranger gets nothing there; the second one can't play the main one", ask("nokey", op="wait") == "refused" and ask(SK, op="wait") == "refused" and ask(SK, op="ans", id="x") == "refused")
HOLE["lan"] = ""; check("32 the Wi-Fi is back: straight again", until(lambda: st()["st"] == "up" and not st().get("far"), 30))

# ================================================================ no Wi-Fi and no internet: each works alone, then they meet
fresh(); site_net, L.net = L.net, None
with Off_():
    if off.site: off.site.off = True
    a1 = do("stocktake_start", None); must(do("stocktake_close", a1["data"]["id"])) if a1["ok"] else None; must(do("debt_pay", "777333444", 2000)); must(do("save_customer", {"name": "من الثاني", "phone": "777999888"})); must(do("card_topup", "A1B2C3D4", 700))
    api.debt_pay("777333444", 3000); api.card_topup("A1B2C3D4", 300); api.create_sale({"items": [{"code": C[21]}], "customer_name": "من الرئيسي", "pay_method": "cash"})
    owe = s.one("SELECT SUM(amount) a FROM debts WHERE phone='777333444'")["a"]; card0 = s.one("SELECT balance FROM cards")["balance"]
check("33 both had worked apart: the debt and the card hold both sides", abs(s.one("SELECT SUM(amount) a FROM debts WHERE phone='777333444'")["a"] - (owe - 2000)) < 1 and s.one("SELECT balance FROM cards")["balance"] == card0 + 700 and s.one("SELECT 1 FROM customers WHERE phone='777999888'"))
L.net = site_net; api.shift_close(0, "", "123456"); api.shift_open(0, "123456"); fresh()
L.net = None
with Off_():
    if off.site: off.site.off = True
    must(do("shift_close", 100, "", "123456")); api.shift_close(200, "", "123456")
    big = s.one("SELECT SUM(amount) a FROM debts WHERE phone='777333444'")["a"]; must(do("debt_pay", "777333444", big)); api.debt_pay("777333444", big)
notes = [x["title"] + " " + x["body"] for x in s.q("SELECT title, body FROM notifications WHERE kind='till' ORDER BY rowid DESC LIMIT 3")]
check("34 what can't be true twice (the shift closed on both, a debt paid twice) is not hidden: the owner is told exactly what", sum("إقفال الوردية" in x or "سداد دين" in x for x in notes) == 2 and any("777333444" in x for x in notes), notes)
L.net = site_net; api.shift_open(0, "123456"); fresh()

# ================================================================ cut again and again while everything is used, on both
rnd = random.Random(9); stop = []; res = []
def shake():
    while not stop: HOLE["lan"] = rnd.choice(["", "", "cut"]); time.sleep(rnd.uniform(.3, 2.2))
    HOLE["lan"] = ""
def work(call, who, cs):
    for i, c in enumerate(cs):
        x = call("create_sale", {"items": [{"code": c}], "customer_name": "خلط " + who, "pay_method": "cash"}); res.append(x)
        call("save_customer", {"name": who + str(i), "phone": "7780%s%04d" % ("1" if who == "ثاني" else "2", i)}); time.sleep(.15)
th = [threading.Thread(target=shake), threading.Thread(target=work, args=(do, "ثاني", C[22:31])), threading.Thread(target=work, args=(lambda m, d: getattr(api, m)(d), "رئيسي", C[31:39]))]
[x.start() for x in th]; [x.join() for x in th[1:]]; stop.append(1); th[0].join(); until(lambda: st()["st"] == "up" and not off.owes(), 60)
k = s.one("SELECT COUNT(*) n, SUM(total) t FROM invoices WHERE customer_name LIKE 'خلط%'")
check("35 both working while the line shakes: every sale once, money equal", len([x for x in res if x["ok"]]) == 17 == k["n"] and k["t"] == sum(x["data"]["total"] for x in res if x["ok"]), (k, [x for x in res if not x["ok"]][:2]))
for _ in range(3): sync_client.run_once(s)
check("36 and once on the site", all(S.piece(c)["status"] == "sold" for c in C[22:39]) and S.one("SELECT COUNT(*) n FROM (SELECT piece_id FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE i.kind='sale' AND i.status='ok' GROUP BY piece_id HAVING COUNT(*)>1)")["n"] == 0)
check("37 both books are healthy", s.one("PRAGMA integrity_check")["integrity_check"] == "ok" and not s.q("PRAGMA foreign_key_check"))

# ================================================================ a program closed in the middle of taking the list
q = {"m": "debt_pay", "a": ["777333444", 10], "uid": o, "book": F.book_id(s), "pre": "ZA", "ts": core.now(), "u": "press-1", "vno": {"receipt": "RC-900099999"}, "code": None}
api.create_sale({"items": [{"code": C[39]}], "customer_name": "آجل", "customer_phone": "777333444", "credit": True, "paid_now": 0, "pay_method": "cash"})
b0 = s.one("SELECT SUM(amount) a FROM debts WHERE phone='777333444'")["a"]; dv = app._hub.devices[0]
r1 = F.replay(app._hub, dv, dict(q)); app._hub._j("UPDATE j SET r=NULL WHERE u='press-1'"); r2 = F.replay(app._hub, dv, dict(q)); app._hub._j("DELETE FROM j"); r3 = F.replay(app._hub, dv, dict(q))
check("37a a payment handed over, then the main program closed before answering, twice: counted once", r1 == r2 == r3 == {"st": "done"} and s.one("SELECT SUM(amount) a FROM debts WHERE phone='777333444'")["a"] == b0 - 10, (r1, r2, r3))
# a count half way when the main one goes off
api.shift_close(0, "", "123456"); api.shift_open(0, "123456"); fresh(); t = do("stocktake_start", None)["data"]; do("stocktake_add", t["id"], [{"code": "D000002"}, {"code": "D000003"}]); do("save_customer", {"name": "آخر لحظة", "phone": "770000001"}); time.sleep(3)
with Off_():
    cur = off.api.stocktake_board(t["id"])["data"]["scanned"]
    check("37b the count goes on where it was, and the last customer is there", set(cur) == {"D000002", "D000003"} and off.app.store.one("SELECT 1 FROM customers WHERE phone='770000001'"), cur)
    do("stocktake_add", t["id"], [{"code": "D000004"}]); must(do("stocktake_close", t["id"]))
check("37c and is closed once, with all of it", json.loads(s.one("SELECT result FROM stocktakes WHERE id=?", (t["id"],))["result"])["found_n"] == 3)

# ================================================================ unlinked by the owner while it is out of reach
fresh(); did = app._hub.devices[0]["id"]; HOLE["lan"] = "cut"; until(lambda: st().get("far"), 40); api.till_remove(did); tills()
check("38 unlinked: the site refuses its key at once, and it stops by itself even away from the shop's Wi-Fi", bad(SK) and until(lambda: st()["st"] == "removed", 30), st())
check("39 its copy of the book is deleted", until(lambda: not os.path.exists(off.dir), 20))
check("40 the links its customers got still open", invoice_link.check(live_lock.link_keys(S), m[1], m[2]))
L.stopped = True
print("%d/%d passed" % (OK, N), flush=True); os._exit(0 if OK == N else 1)
