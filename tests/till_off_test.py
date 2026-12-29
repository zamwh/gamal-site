"""The second laptop sells alone while the main one is away (till_off.py): real sockets, the line cut at every bad moment, both programs killed
in the middle, the same piece sold on both, another price, a closed shift. What must hold: no sale lost, none written twice, no number used
twice, every total as on the customer's paper, and no key in the copy."""
import json, os, random, socket, sqlite3, subprocess, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import core, ops, till_link as T, till_off as F
from pos_harness import make_app
from till_ui_help import free, gold
OK = N = 0
T.find = lambda want=None, **k: [c for c in [dict(id=HUBID[0], ip="127.0.0.1", port=PORT[0])] if not want or want(c)] if PORT else []
PORT, HUBID = [], [""]


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (note,)), flush=True)


class Wire:
    """The Wi-Fi. how: "" good · "cut" nobody answers · "after" the question arrives, the answer is lost."""
    def __init__(self, to):
        self.to, self.how, self.port, self.n = to, "", free(), 0
        self.srv = socket.create_server(("127.0.0.1", self.port), backlog=100)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            c, _ = self.srv.accept(); threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        try:
            c.settimeout(30); how = self.how() if callable(self.how) else self.how
            if how == "cut": return
            u = socket.create_connection(("127.0.0.1", self.to), timeout=5); u.settimeout(30)
            head = b""
            while b"\r\n\r\n" not in head: 
                b = c.recv(65536)
                if not b: return
                head += b
            h, body = head.split(b"\r\n\r\n", 1); n = int(h.lower().split(b"content-length: ")[1].split(b"\r\n")[0])
            while len(body) < n: body += c.recv(65536)
            u.sendall(h + b"\r\n\r\n" + body); r = b""
            while True:
                b = u.recv(65536)
                if not b: break
                r += b
            if how != "after": c.sendall(r)
        except (OSError, IndexError): pass
        finally: c.close()


def link(api, port, wire=None):
    code = api.till_pair()["data"]["code"]
    keep, core.BASE_DIR = core.BASE_DIR, tempfile.mkdtemp()
    HUBID[0] = api._app._hub.id; PORT[:] = [port]
    # joined straight at the door (the search is tested in till_link_test)
    f = T.find; T.find = lambda *a, **k: [dict(id=HUBID[0], ip="127.0.0.1", port=port)]
    T.join(code, (port,)); T.find = f
    return open_second(core.BASE_DIR, wire or port, keep)


def open_second(home, to, back=None):
    keep, core.BASE_DIR = core.BASE_DIR, home
    p = to.port if isinstance(to, Wire) else to; PORT[:] = [p]
    l = T.Link((p,), free(), .25); l.at = ("127.0.0.1", p); l.home = home; l.off = F.Off(home); l.start()
    a = T.SecondApi(T.SecondApp(), l); core.BASE_DIR = back or keep
    return l, a


def until(f, sec=15):
    end = time.time() + sec
    while time.time() < end:
        if f(): return True
        time.sleep(.05)
    return False


st = lambda a: a.tl_state()["data"]
def sale(code, name="عميل", **k): return dict({"items": [{"code": code}], "customer_name": name, "pay_method": "cash"}, **k)


app, api = make_app(True); port = free(); app._hub = T.Hub(app, (port,), free()); api.login("owner", "123456"); s = app.store
o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
if not s.one("SELECT 1 FROM users WHERE username='sami'"): s.create_user("sami", "سامي", "seller", "123456", s.branches()[0]["id"])
for k in ("ai", "telegram", "whatsapp", "phone", "sync", "pos_keys", "eleven", "admin_pin"): s.set_setting(k, {"api_key": "SECRET-" + k, "token": "SECRET-" + k})
C = gold(app, 80)
W = Wire(port); L, B = link(api, port, W); off = L.off
check("1 the copy comes by itself", until(lambda: off.ready()))
raw = b"".join(open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(off.dir) for f in fs)
check("2 not one key, token or the book's own secret in it", b"SECRET-" not in raw and s.setting("secret").encode() not in raw)
check("3 while the two are connected nothing changes", B.tl_call("login", ["sami", "123456"])["ok"] and st(B)["st"] == "up" and B.tl_call("create_sale", [sale(C[0])])["data"]["number"].startswith("DS0"))
api.set_prices({"k21_sell": 60000, "k21_buy": 55000}); until(lambda: off.head.get("v") == L.v and time.time() - off.got < 1.5, 20); time.sleep(1.2)

# ---------------------------------------------------------------- the line is cut
n0 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
W.how = "cut"; t = time.time()
r = B.tl_call("create_sale", [sale(C[1], customer_phone="777123456", adjust_amount=-500, adjust_reason="خصم")]); took = time.time() - t
check("4 cut: the sale goes on, signed in as before, in a few seconds", r["ok"] and took < 9 and st(B)["st"] == "off", (r, took))
a1 = r["data"]; check("5 with a number of its own", a1["number"] == "DZAS000001", a1["number"])
check("6 its barcode is the real one", a1["scan"] == s.invoice_scan_code(a1["number"]))
t = time.time(); r = B.tl_call("create_sale", [sale(C[2])]); check("7 the next ones at once", r["ok"] and time.time() - t < 1 and r["data"]["number"] == "DZAS000002", r)
check("8 the same piece can't be sold twice here", not B.tl_call("create_sale", [sale(C[2])])["ok"] and st(B)["n"] == 2)
r3 = B.tl_call("create_sale", [sale(C[3], "سالم", customer_phone="777000111", credit=True, paid_now=10000, due_days=30)])
check("9 on credit, with its voucher", r3["ok"] and r3["data"]["debt_voucher"].startswith("DB-9"), r3)
r4 = B.tl_call("create_sale", [{"items": [{"weighed": {"type": "خاتم", "weight": 3, "karat": 21, "making_mode": "gram", "making_value": 2000}}], "customer_name": "وزن", "pay_method": "transfer", "trade_in": [{"weight": 1, "karat": 21}]}])
check("10 by weight, and his old gold taken off", r4["ok"], r4)
r5 = B.tl_call("create_purchase", [{"items": [{"type": "كسر", "karat": 21, "weight": 1.5}], "customer_name": "بائع"}])
check("11 buying gold", r5["ok"] and r5["data"]["number"] == "DZAP000001", r5)
no = [B.tl_call(*x) for x in (("stocktake_start", [None]), ("shift_close", [0, "", "123456"]), ("void_invoice", [a1["number"], "x"]), ("debt_pay", ["777000111", 1]), ("add_piece", [{}]), ("suppliers", []),
      ("create_sale", [sale(C[4], exchange=[{"code": C[0]}])]), ("create_sale", [sale(C[4], gift_card="1", gift_amount=5)]), ("create_purchase", [{"items": [{"karat": 21, "weight": 1, "as_scrap": False}], "customer_name": "بائع"}]))]
check("12 what must wait says so in plain words", all(not x["ok"] and "الرئيسي" in x["error"] for x in no), no)
check("13 the screens still read: pieces, invoices, customers, reports", all(B.tl_call(*x)["ok"] for x in (("list_pieces", ["available", "", ""]), ("invoice", [a1["number"]]), ("customers", [""]), ("till_lock", []), ("shift_current", []), ("info", []), ("features", []))))
pr = B.tl_call("print_invoice", [a1["number"], {"pr": "EPSON of the main"}]); check("14 printing is on this laptop", pr["ok"], pr)
check("15 the main one goes on as always", api.create_sale(sale(C[5]))["ok"])
check("16 nobody else's password opens it", not B.tl_call("login", ["owner", "wrong"])["ok"] and B.tl_call("login", ["owner", "123456"])["ok"])
# meanwhile on the main one: the same piece sold, another price, and one taken off the shelf
x = api.create_sale(sale(C[6])); y = B.tl_call("create_sale", [sale(C[6], "ثاني")]); api.set_prices({"k21_sell": 70000, "k21_buy": 65000})
z = B.tl_call("create_sale", [sale(C[7], "سعر قديم")]); s.db.execute("UPDATE pieces SET status='inactive' WHERE code=?", (C[8],)); s.db.commit(); w = B.tl_call("create_sale", [sale(C[8], "موقوفة")])
s.db.execute("UPDATE pieces SET making_value=9000 WHERE code=?", (C[9],)); s.db.commit(); v = B.tl_call("create_sale", [sale(C[9], "مصنعية")])
s.set_setting("credit_limit", 1); s.set_setting("min_making_gram", 99999)
alone = [q["res"] for _, _, q in ((i, u, json.loads(q)) for i, u, q in off.waiting())]
exp = s.one("SELECT 1 x") and ops.current_shift(s, o)["expected_now"]
W.how = ""; ok = until(lambda: st(B)["st"] == "up")
check("17 the line is back: all handed over, nothing waits", ok and st(B)["n"] == 0 and st(B)["sent"] == len(alone), st(B))
got = {i["number"]: i for i in s.q("SELECT * FROM invoices")}
check("18 every one is in the book with its number, total and time", all(got.get(q["number"], {}).get("total") == q["total"] for q in alone) and got[a1["number"]]["created_at"] == a1["created_at"], [(q, got.get(q["number"])) for q in alone if got.get(q["number"], {}).get("total") != q["total"]])
check("19 once each", s.one("SELECT COUNT(*) n FROM invoices")["n"] == n0 + 2 + len(alone))
check("20 the pieces left the shelves", all(s.piece(c)["status"] == "sold" for c in (C[1], C[2], C[3], C[6], C[7], C[9])))
check("21 the voucher number is the printed one, and the debt is right", s.one("SELECT 1 FROM vouchers WHERE number=?", (r3["data"]["debt_voucher"],)) and s.one("SELECT amount FROM debts WHERE phone='777000111'")["amount"] == r3["data"]["total"] - 10000)
notes = [n["title"] + n["body"] for n in s.q("SELECT title, body FROM notifications WHERE kind='till'")]
check("22 sold on both: the owner is told with both invoices", any(C[6] in n and x["data"]["number"] in n and y["data"]["number"] in n for n in notes) and any(C[8] in n for n in notes), notes)
check("23 one summary for the owner", sum("وصل بيع اللابتوب الثاني" in n for n in notes) == 1)
cash = sum(q["total"] for q in alone if q["number"] in (a1["number"], r["data"]["number"], y["data"]["number"], z["data"]["number"], w["data"]["number"], v["data"]["number"])) + 10000 - (r5["data"].get("cash_out") or r5["data"]["total"])
check("24 the drawer is right to the riyal", abs(ops.current_shift(s, o)["expected_now"] - exp - cash) < 1, (ops.current_shift(s, o)["expected_now"] - exp, cash))
check("25 signed in there without typing again", B.tl_call("shift_current", [])["ok"] and app._hub.sessions[app._hub.devices[0]["id"]].api._uid == o)
check("26 the paper's barcode opens the invoice on the main one", s.parse_invoice_scan(a1["scan"]) == a1["number"])
s.set_setting("credit_limit", 0); s.set_setting("min_making_gram", 0)
r = B.tl_call("create_sale", [sale(C[10])]); check("27 and the usual numbers go on", r["ok"] and r["data"]["number"].startswith("DS0"), r)

# ---------------------------------------------------------------- the answer is lost
time.sleep(1.5); f0 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
W.how = "after"; r = B.tl_call("create_sale", [sale(C[11], "ضاع الرد")]); W.how = "cut"
check("28 done there but the answer lost: he gets an invoice", r["ok"], r)
W.how = ""; until(lambda: st(B)["st"] == "up" and not st(B)["n"])
check("29 written once, and the printed number leads to it", s.one("SELECT COUNT(*) n FROM invoices")["n"] == f0 + 1 and s.piece(C[11])["status"] == "sold" and s.parse_invoice_scan(r["data"]["scan"]) in [i["number"] for i in s.q("SELECT number FROM invoices WHERE customer_name='ضاع الرد'")], r["data"]["number"])
# the list itself is handed over on a line that keeps failing
until(lambda: time.time() - off.got < 2, 20); W.how = "cut"; q = [B.tl_call("create_sale", [sale(c, "متقطع")]) for c in C[12:24]]; f0 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
rnd = random.Random(4); W.how = lambda: rnd.choice(["", "", "cut", "after"]); time.sleep(7); W.how = ""
ok = until(lambda: st(B)["st"] == "up" and not st(B)["n"], 40)
check("30 a line that keeps failing: twelve sales, twelve invoices", all(x["ok"] for x in q) and ok and s.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='متقطع'")["n"] == 12 and s.one("SELECT COUNT(*) n FROM invoices")["n"] == f0 + 12, (s.one("SELECT COUNT(*) n FROM invoices")["n"] - f0, st(B)))
check("31 no number twice", s.one("SELECT COUNT(*) n, COUNT(DISTINCT number) d FROM invoices") and (lambda z: z["n"] == z["d"])(s.one("SELECT COUNT(*) n, COUNT(DISTINCT number) d FROM invoices")))
# flapping while selling from both at once
stop, done, bad = [], [], []
def shake():
    while not stop: W.how = rnd.choice(["", "", "cut", "after"]); time.sleep(rnd.uniform(.3, 2.5))
def sell(call, cs, who):
    for c in cs:
        x = call(sale(c, who)); (done if x.get("ok") else bad).append((c, x)); time.sleep(.2)
th = [threading.Thread(target=shake), threading.Thread(target=sell, args=(lambda d: B.tl_call("create_sale", [d]), C[24:44], "هز ثاني")), threading.Thread(target=sell, args=(api.create_sale, C[44:64], "هز رئيسي"))]
[x.start() for x in th]; [x.join() for x in th[1:]]; stop.append(1); th[0].join(); W.how = ""
ok = until(lambda: st(B)["st"] == "up" and not st(B)["n"], 60)
k = s.one("SELECT COUNT(*) n, SUM(total) t FROM invoices WHERE customer_name LIKE 'هز%'")
check("32 forty sales on two laptops while the Wi-Fi comes and goes: every one once, money equal", ok and len(done) == 40 and k["n"] == 40 and k["t"] == sum(x["data"]["total"] for _, x in done), (len(done), k, bad[:3]))
check("33 the book is healthy", s.one("PRAGMA integrity_check")["integrity_check"] == "ok" and not s.q("PRAGMA foreign_key_check"))

# ---------------------------------------------------------------- the shift
until(lambda: time.time() - off.got < 2, 20); time.sleep(1.5); W.how = "cut"; r = B.tl_call("create_sale", [sale(C[64], "بعد الإقفال")]); 
sh = ops.current_shift(s, o); api.shift_close(sh["expected_now"], "", "123456"); time.sleep(1.1); r2 = B.tl_call("create_sale", [sale(C[65], "بعد الإقفال")])
W.how = ""; until(lambda: st(B)["st"] == "up" and not st(B)["n"])
notes = [n["body"] for n in s.q("SELECT body FROM notifications WHERE kind='till' ORDER BY rowid DESC LIMIT 1")]
check("34 the shift was closed there meanwhile: the sales are kept and the owner is told", s.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='بعد الإقفال'")["n"] == 2 and "الوردية" in notes[0], notes)
check("35 no shift: neither sells", not B.tl_call("create_sale", [sale(C[66])])["ok"])
until(lambda: time.time() - off.got < 1, 20); time.sleep(1.5); W.how = "cut"; time.sleep(3)
r = B.tl_call("shift_open", [5000, "123456"]); r2 = B.tl_call("create_sale", [sale(C[66], "وردية")]); check("36 the shift opened alone, then a sale", r["ok"] and r2["ok"], (r, r2))
time.sleep(1.2); m = api.shift_open(5000, "123456"); W.how = ""; until(lambda: st(B)["st"] == "up" and not st(B)["n"])
c = s.q("SELECT * FROM shifts WHERE closed_at IS NULL"); check("37 opened on both: one shift, holding both laptops' sales", m["ok"] and len(c) == 1 and abs(ops.current_shift(s, o)["expected_now"] - 5000 - r2["data"]["total"]) < 1, (c, ops.current_shift(s, o)["expected_now"], r2["data"]["total"]))
until(lambda: time.time() - off.got < 1, 20); time.sleep(1.5); W.how = "cut"; time.sleep(3); a = B.tl_call("set_prices", [{"k21_sell": 71000, "k21_buy": 66000}]); time.sleep(1.1); W.how = ""; until(lambda: st(B)["st"] == "up" and not off.waiting())
check("38 the day's price typed alone reaches the main one", a["ok"] and s.current_prices()["k21_sell"] == 71000, (a, s.current_prices()))

# ---------------------------------------------------------------- the second program closed with sales waiting; opened with the main one off
until(lambda: time.time() - off.got < 1, 20); time.sleep(1.5); W.how = "cut"; time.sleep(3); r = B.tl_call("create_sale", [sale(C[67], "قبل الإطفاء")]); L.stopped = True; time.sleep(1); off._close(); off.wdb.close()
u = sqlite3.connect(os.path.join(off.dir, "wait.db")); q = u.execute("SELECT q FROM w").fetchone()[0]
q2 = dict(json.loads(q), no="DZAS009999"); u.execute("INSERT INTO w (u,st,q) VALUES ('never','new',?)", (json.dumps(q2),)); u.execute("UPDATE w SET st='new' WHERE u<>'never'"); u.commit(); u.close()
L, B = open_second(L.home, W); off = L.off
check("39 opened with the main one off: it works", until(lambda: st(B)["st"] == "off", 12) and B.tl_call("login", ["sami", "123456"])["ok"] and st(B)["n"] == 1, st(B))
r2 = B.tl_call("create_sale", [sale(C[68], "قبل الإطفاء")]); W.how = ""; ok = until(lambda: st(B)["st"] == "up" and not st(B)["n"])
check("40 what was sold before it was closed arrives, and what never finished does not", ok and s.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='قبل الإطفاء'")["n"] == 2 and r2["data"]["number"] != r["data"]["number"] and not s.one("SELECT 1 FROM invoices WHERE number='DZAS009999'"))
check("41 and he stays signed in", B.tl_call("shift_current", [])["ok"])

# ---------------------------------------------------------------- unlinked
until(lambda: time.time() - off.got < 1, 20); time.sleep(1.5); W.how = "cut"; time.sleep(3); r = B.tl_call("create_sale", [sale(C[69], "قبل الفصل")]); 
check("42 it can't be unlinked while sales wait", not B.till_unlink()["ok"])
time.sleep(1); api.till_remove(app._hub.devices[0]["id"]); W.how = ""
ok = until(lambda: st(B)["st"] == "removed" and not os.path.exists(off.dir))
check("43 removed by the owner: the sale from before still arrives, then the copy is deleted", ok and s.one("SELECT 1 FROM invoices WHERE customer_name='قبل الفصل'"), (st(B), os.path.exists(off.dir)))
check("44 and nothing more is sold there", not B.tl_call("create_sale", [sale(C[70])])["ok"] and s.piece(C[70])["status"] == "available"); L.stopped = True
L, B = link(api, port); until(lambda: L.off.ready()); check("45 linked again: other letters, never the same numbers", L.off.head["pre"] == "ZB"); L.stopped = True

# ---------------------------------------------------------------- the main program killed in the middle of writing the list (real processes)
home = tempfile.mkdtemp(); port = free()
CHILD = r'''
import sys, os, json, time, threading
sys.path[:0] = [%r, %r]
import core; core.BASE_DIR = %r
import till_link as T, till_off as F
from app import App, Api
from agent import SalesAgent
import ops
app = App.__new__(App); app.lock = threading.RLock(); app.server = None; app._sync = None; app.analytics = None; app.base_logo = ""
app.store = core.Store("demo", core.BASE_DIR); app.agent = SalesAgent(app.store, app.lock, None)
o = app.store.one("SELECT id FROM users WHERE username='owner'")["id"]
if not ops.current_shift(app.store, o): ops.open_shift(app.store, o, 0, "123456")
if sys.argv[1] == "slow":
    f = F._sale
    def g(*a):
        r = f(*a); open(os.path.join(core.BASE_DIR, "wrote"), "w").close(); time.sleep(30); return r
    F._sale = g
app._hub = T.Hub(app, (%d,), %d); api = Api(app); api.login("owner", "123456")
if sys.argv[1] == "first":
    b = app.store.branches()[0]["id"]; [app.store.add_piece(o, "خاتم", 21, 2, "gram", 3000, b, title="خاتم") for _ in range(10)]
print(json.dumps({"id": app._hub.id, "code": api.till_pair()["data"]["code"] if sys.argv[1] == "first" else ""}), flush=True)
time.sleep(600)
''' % (ROOT, os.path.join(ROOT, "tests"), home, port, free())
def boot(how):
    pr = subprocess.Popen([sys.executable, "-c", CHILD, how], stdout=subprocess.PIPE, text=True)
    for line in pr.stdout:
        if line.startswith("{"): return pr, json.loads(line)
pr, d = boot("first"); HUBID[0] = d["id"]; keep, core.BASE_DIR = core.BASE_DIR, tempfile.mkdtemp()
f = T.find; T.find = lambda *a, **k: [dict(id=d["id"], ip="127.0.0.1", port=port)]; T.join(d["code"], (port,)); T.find = f
L, B = open_second(core.BASE_DIR, port, keep); B.tl_call("login", ["owner", "123456"]); until(lambda: L.off.ready()); time.sleep(1)
P = [p["code"] for p in B.tl_call("list_pieces", ["available", "", ""])["data"]]
pr.kill(); pr.wait(); r = [B.tl_call("create_sale", [sale(c, "قتل")]) for c in P[:3]]
check("46 the main program killed: the second sells", all(x["ok"] for x in r), r)
pr, _ = boot("slow"); until(lambda: os.path.exists(os.path.join(home, "wrote")), 30); pr.kill(); pr.wait(); time.sleep(1); pr, _ = boot("again"); ok = until(lambda: st(B)["st"] == "up" and not st(B)["n"], 40)
db = sqlite3.connect(os.path.join(home, "demo.db")); k = db.execute("SELECT COUNT(*), COUNT(DISTINCT number), SUM(total) FROM invoices WHERE customer_name='قتل'").fetchone()
check("47 killed again while writing them: each is there once", ok and k == (3, 3, sum(x["data"]["total"] for x in r)), (k, st(B)))
e = L.epoch; pr.kill(); pr.wait(); time.sleep(3); pr, _ = boot("again"); until(lambda: st(B)["st"] == "up", 20)
check("48 the main program updated or restarted: he is not asked to sign in again", L.epoch == e and B.tl_call("shift_current", [])["ok"])
L.stopped = True; pr.kill()
print("%d/%d passed" % (OK, N), flush=True); os._exit(0 if OK == N else 1)
