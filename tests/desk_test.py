"""«الكاشير عبر الإنترنت» (desk.py): five sellers in the browser, each with his own drawer, the shop's laptops off or on. A real site (web.Server) over real
sockets, a real shop program with its ordinary rounds. At the end the two books are compared to the riyal, line by line."""
import base64, http.client, json, os, random, re, sys, tempfile, threading, time, urllib.request, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import core, desk, ledger, ops, pos_sync, sync_client
from pos_harness import make_app
from till_ui_help import free, gold
from web import Server, LIMITS
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:1500],)), flush=True)


for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store
S.set_setting("storefront", {"only": False}); S.db.commit()
CARDS, TOLD = [], []
class Bot:
    def notify_card(self, t, b): CARDS.append((t, b))
    def notify(self, t): TOLD.append(t)
site.bot = Bot(); S.notify_cb = site.bot.notify
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None
sync_client.configure(s, "http://127.0.0.1:%d" % PORT, KEY, "A")
api.login("owner", "123456"); o = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
s.db.execute("UPDATE users SET active=0 WHERE role='seller'")
s.create_user("muhasib", "المحاسب", "accountant", "12345678", br); ACC = type(api)(app); ACC.login("muhasib", "12345678")
NAMES = ["سامي", "وليد", "ماجد", "هاني", "فؤاد"]
for i, n in enumerate(NAMES): s.create_user("s%d" % i, n, "seller", "pass%d00" % i, br)
C = gold(app, 220)
ledger.ensure(s); s.create_user("old", "قديم", "seller", "123456", br)
def rounds(n=1):
    r = None
    for _ in range(n): r = sync_client.run_once(s, lock=app.lock)
    return r
while S.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"] < s.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"]: rounds()


class Dev:
    """One browser."""
    def __init__(self, ua="Mozilla/5.0 (Linux; Android 11)"): self.ck, self.ua, self.cut = {}, ua, 0
    def raw(self, m, path, body=None, head=None):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
        h = {"User-Agent": self.ua, "Cookie": "; ".join("%s=%s" % x for x in self.ck.items()), "Content-Type": "application/json", **(head or {})}
        c.request(m, path, json.dumps(body).encode() if body is not None else None, h)
        r = c.getresponse(); b = r.read()
        for k, v in r.getheaders():
            if k.lower() == "set-cookie":
                a, z = v.split(";")[0].split("=", 1); self.ck[a] = z; self.flags = v
        c.close(); self.st = r.status; self.h = dict(r.getheaders())
        return b
    def ask(self, what, body=None):
        d = json.loads(self.raw("POST", "/api/cashier/" + what, body or {}))
        return d.get("r") if self.st == 200 else {"error": d.get("error"), "st": self.st}
    def login(self, u, p): return self.ask("login", {"username": u, "password": p})
    def look(self, m, **d): return self.ask("look", {"m": m, "d": d})
    def act(self, m, _u=None, **d):
        u = _u or uuid.uuid4().hex; self.u = u
        return self.ask("act", {"m": m, "d": d, "u": u})


def approve(d, name):
    w = [x for x in api.desk_state()["data"]["live"]["wait"] if x["who"] == name][-1]
    r = api.desk_do("dev_ok", {"id": w["id"]}); assert r["ok"], r
    return d.ask("poll")

# ---------------------------------------------------------------- off until the owner turns it on
D = Dev()
check("1 off: the page opens but no one gets in", b"<html" in D.raw("GET", "/cashier") and "غير مفعّل" in D.login("s0", "pass000")["error"])
check("2 off: the laptop goes on exactly as before", not api.features()["data"]["desks"] and api.shift_current()["data"]["drawer"].get("moves") is None)
SEL0 = type(api)(app); SEL0.login("s0", "pass000")
check("3 a seller can't turn it on, the accountant can", not SEL0.desk_do("on")["ok"] and ACC.desk_do("on")["ok"])
rounds(2)
check("4 the switch reached the shop's book", s.setting("desks_on") is True and desk.on(S))
# ---------------------------------------------------------------- signing in
def asks(u, p):                      # 31 Dec 2026: they sell from a phone too; a new device waits for its number to be approved, like anyone's
    r = Dev().login(u, p); w = api.desk_state()["data"]["live"]["wait"][-1]; api.desk_do("dev_no", {"id": w["id"]}); return bool(r.get("wait")) and r["code"] == w["code"]
check("5 the owner's account opens in the browser only after the number on the new device is approved", asks("owner", "123456"))
check("6 the accountant's the same", asks("muhasib", "12345678"))
check("7 nor the site's own system seller, nor «desk:» names", all("غير صحيحة" in Dev().login(u, "")["error"] for u in ("pos_branch_" + str(br), "desk:x")))
r = D.login("s0", "pass000")
check("8 first time: a 4-digit number, and nothing opens", r.get("wait") and re.fullmatch(r"\d{4}", r["code"]) and D.look("state")["st"] == 401, r)
check("9 the owner gets the name and the number on Telegram", CARDS and "سامي" in CARDS[-1][0] and r["code"] in CARDS[-1][0] and "c:dk1:" in str(CARDS[-1][1]))
check("10 the laptop shows the same number", api.desk_state()["data"]["live"]["wait"][0]["code"] == r["code"])
check("11 waiting: still nothing", D.ask("poll")["st"] == "wait" and D.look("state")["st"] == 401)
check("12 approved: he is in without typing again", approve(D, "سامي")["st"] == "ok" and D.look("state")["name"] == "سامي")
check("13 cookies can't be read by a page or sent from another site", "HttpOnly" in D.flags and "SameSite=Strict" in D.flags)
D.ask("logout")
check("14 out, then back with the name and password only", D.look("state")["st"] == 401 and D.login("S0", "pass000").get("ok") and D.look("state")["name"] == "سامي")
X = Dev("iPhone"); X.login("s0", "pass000"); w = api.desk_state()["data"]["live"]["wait"][0]
ACC.desk_do("dev_no", {"id": w["id"]})
check("15 refused by the accountant: the device stays out", X.ask("poll")["st"] == "no" and X.look("state")["st"] == 401)
check("16 a stopped device asks again with a new number", X.login("s0", "pass000").get("wait"))
approve(X, "سامي")
check("17 one account, one device: the first one is out and told why", "جهاز آخر" in D.look("state")["error"] and X.look("state")["name"] == "سامي")
Y = Dev(); Y.ck = {"gm_dsess": X.ck["gm_dsess"]}
check("18 a stolen session without its device is worth nothing", Y.look("state")["st"] == 401)
check("19 another account on an approved device needs no new approval", D.login("s1", "pass100").get("ok") and D.look("state")["name"] == "وليد")
bad = [Dev().login("s4", "x%d" % i)["error"] for i in range(7)]
check("20 guessing stops after five tries, even with the right password then", "كثيرة" in bad[-1] and "كثيرة" in Dev().login("s4", "pass400")["error"])
check("21 the owner is told of the guessing", any("s4" in t for t in TOLD))
S._login_fails.clear()
check("22 a stranger's page can't press for him", (D.raw("POST", "/api/cashier/act", {"m": "open", "d": {"cash": 1}, "u": uuid.uuid4().hex}, {"Origin": "https://evil.example"}), D.st)[1] == 403)
# five devices
DEV = [X, D] + [Dev() for _ in range(3)]
for i in (2, 3, 4):
    DEV[i].login("s%d" % i, "pass%d00" % i); approve(DEV[i], NAMES[i])
check("23 five sellers in", [d.look("state").get("name") for d in DEV] == NAMES, [d.look("state") for d in DEV])
# ---------------------------------------------------------------- drawers
r = D.act("sale", items=[{"code": C[0]}], pay="cash", name="علي أحمد")
check("24 no sale before his drawer is open", "افتح درجك" in r["error"], r)
OPEN = [100000, 50000, 0, 20000, 75000]
for i, d in enumerate(DEV): d.act("open", cash=OPEN[i])
check("25 five drawers", len(desk._desks(S)) == 5 and "مفتوح" in D.act("open", cash=5)["error"])
s.create_user("s6", "سادس", "seller", "pass600", br); rounds(2); Z = Dev(); Z.login("s6", "pass600"); approve(Z, "سادس")
desk.MOST = 5; check("26 one drawer more than the most is refused", "الحد الأعلى" in Z.act("open", cash=0)["error"]); desk.MOST = 7
p = X.look("piece", code="https://almshrqigold.com/p/" + C[0])
check("27 a scanned label shows the piece and its price", p["code"] == C[0] and p["total"] == s.piece_price(s.piece(C[0]))["total"], p)
r = X.act("sale", items=[{"code": C[0]}], pay="cash", name="علي أحمد", phone="770111222", total=p["total"], seen=S.gram_price(21))
u0 = X.u; check("28 sold: a number of the sellers' own", re.fullmatch(r"DKS000001", r.get("number", "")) and r["total"] == p["total"], r)
check("29 the same press again (the answer was lost): the same invoice, not a second", X.act("sale", _u=u0, items=[{"code": C[0]}], pay="cash", name="علي أحمد") == r and S.one("SELECT COUNT(*) n FROM invoices WHERE desk IS NOT NULL")["n"] == 1)
check("30 another seller can't use that press's name", "غير صالح" in D.act("sale", _u=u0, items=[{"code": C[1]}], pay="cash", name="محمد علي")["error"])
check("31 the sold piece is refused to the next one", "مباعة" in D.act("sale", items=[{"code": C[0]}], pay="cash", name="محمد علي")["error"] and "مباعة" in D.look("piece", code=C[0])["error"])
st = X.look("state"); txt = json.dumps(st, ensure_ascii=False)
check("32 the seller never sees what should be in his drawer", "expected" not in txt and str(int(OPEN[0] + p["total"])) not in txt and "diff" not in txt, txt)
check("33 a name is required, a wrong amount and a wrong way of paying are refused", all("error" in X.act("sale", **k) for k in (
    dict(items=[{"code": C[1]}], pay="cash", name=""), dict(items=[{"code": C[1]}], pay="gift", name="علي أحمد"), dict(items=[{"code": C[1]}], pay="cash", name="علي أحمد", total=5),
    dict(items=[], pay="cash", name="علي أحمد"), dict(items=[{"code": C[1]}, {"code": C[1]}], pay="cash", name="علي أحمد"), dict(items=[{"code": C[1], "off": 10 ** 8}], pay="cash", name="علي أحمد"),
    dict(items=[{"code": C[1], "off": -5}], pay="cash", name="علي أحمد"), dict(items=[{"code": C[1]}], pay="mixed", cash="nan", name="علي أحمد"), dict(items=[{"code": C[1]}], pay="cash", name="علي أحمد", seen=1))))
check("34 nothing of the refused ones is left", S.one("SELECT COUNT(*) n FROM desk_ev WHERE kind='sale'")["n"] == 1 and S.piece(C[1])["status"] == "available" and not S.one("SELECT 1 FROM desk_ev WHERE st='new'"))
check("35 what a seller may not do", all("error" in X.act(m, id="x", number=r["number"], reason="x") for m in ("void", "approve", "close", "on", "off", "stop", "go", "set_prices", "__init__", "_boss")))
n0 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
rounds(2)
i = s.one("SELECT * FROM invoices WHERE number=?", (r["number"],))
check("36 the laptop has it by itself: same number, time, total, seller, drawer", i and i["total"] == r["total"] and s.user(i["user_id"])["name"] == "سامي" and i["created_at"] == S.one("SELECT created_at c FROM invoices WHERE number=?", (r["number"],))["c"] and i["desk"], i)
check("37 once, and the piece is sold there", s.one("SELECT COUNT(*) n FROM invoices")["n"] == n0 + 1 and s.piece(C[0])["status"] == "sold")
rounds(3)
check("38 it is not sent back to the site as another sale", S.one("SELECT COUNT(*) n FROM invoices WHERE kind='sale'")["n"] == S.one("SELECT COUNT(*) n FROM invoices WHERE desk IS NOT NULL AND kind='sale'")["n"])
check("39 the shop's own drawer doesn't move with it", api.shift_current()["data"]["drawer"]["sales"] == 0)
scan = S.invoice_scan_code(r["number"])
check("40 the barcode on his paper is known on the laptop (exchange)", s.parse_invoice_scan(scan) == r["number"] and s.exchange_from_invoice(scan)["pieces"][0]["code"] == C[0])
im = X.raw("GET", "/cashier/paper?n=" + r["number"])
while len(im) < int(X.h["X-Size"]): im += X.raw("GET", "/cashier/paper?n=%s&o=%d" % (r["number"], len(im)))      # it comes in pieces
check("41 the invoice prints from his browser", im[:8] == b"\x89PNG\r\n\x1a\n" and len(im) == int(X.h["X-Size"]), len(im)); print("     paper", len(im) // 1024, "KB")
D.raw("GET", "/cashier/paper?n=" + r["number"])
check("42 another seller can't open his invoice, and nobody can without signing in", D.st == 404 and (Dev().raw("GET", "/cashier/paper?n=" + r["number"]), 1)[1] and Dev().look("invoices")["st"] == 401)
check("43 the WhatsApp message with the invoice's link", "almshrqigold.com%2Fi%2F" in X.look("share", number=r["number"]), X.look("share", number=r["number"]))

# ---------------------------------------------------------------- everything a seller does, on both books
def same(tag):
    """The two books, drawer by drawer and paper by paper."""
    for t in range(12):
        x = rounds()
        if x.get("ok") and not x.get("desk_more") and int(s.setting("desk_seq") or 0) == S.one("SELECT COALESCE(MAX(seq),0) n FROM desk_ev")["n"]: break
    bad = []
    a, b = S.q("SELECT id,opening_cash,opened_at,closed_at,counted_cash,expected_cash,ok_by,desk FROM shifts WHERE desk IS NOT NULL ORDER BY id"), s.q("SELECT id,opening_cash,opened_at,closed_at,counted_cash,expected_cash,ok_by,desk FROM shifts WHERE desk IS NOT NULL ORDER BY id")
    if a != b: bad.append(("shifts", [x for x in zip(a, b) if x[0] != x[1]][:2]))
    for h in a:
        q = "SELECT * FROM shifts WHERE id=?"
        x, y = ops.shift_numbers(S, S.one(q, (h["id"],))), ops.shift_numbers(s, s.one(q, (h["id"],)))
        if x != y: bad.append(("drawer", x, y))
    c = "number,kind,total,subtotal,adjust_amount,pay_method,trade_in,cash_in,cash_out,status,created_at,customer_name,customer_phone,desk,scan"
    a, b = [d_.q("SELECT %s FROM invoices WHERE desk IS NOT NULL ORDER BY number" % c) for d_ in (S, s)]
    if a != b: bad.append(("invoices", len(a), len(b), [x for x in zip(a, b) if x[0] != x[1]][:2]))
    for q in ("SELECT number,kind,phone,amount,ts,invoice FROM vouchers WHERE number LIKE '%-8______' ORDER BY number",
              "SELECT phone,kind,amount,ts,invoice,desk FROM debts WHERE kind<>'opening' AND (desk IS NOT NULL OR invoice LIKE 'DK%') ORDER BY ts,amount", "SELECT * FROM desk_moves ORDER BY id"):
        a, b = S.q(q), s.q(q)
        if a != b: bad.append((q[:30], len(a), len(b), [x for x in zip(a, b) if x[0] != x[1]][:2]))
    a = {r["phone"]: r["a"] for r in S.q("SELECT phone, ROUND(SUM(amount),2) a FROM debts GROUP BY phone") if abs(r["a"]) > .01}
    b = {r["phone"]: r["a"] for r in s.q("SELECT phone, ROUND(SUM(amount),2) a FROM debts GROUP BY phone") if abs(r["a"]) > .01}
    if a != b: bad.append(("owed", {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if a.get(k) != b.get(k)}))
    a, b = [{r["code"]: r["status"] for r in d_.q("SELECT code,status FROM pieces WHERE category<>'weighed'")} for d_ in (S, s)]
    if any(b.get(k) != v for k, v in a.items()): bad.append(("pieces", [(k, v, b.get(k)) for k, v in a.items() if b.get(k) != v][:5]))
    check(tag, not bad, bad)

price = lambda c: S.piece_price(S.piece(c))
q = price(C[1]); r1 = D.act("sale", items=[{"code": C[1], "off": 1500}], pay="mixed", cash=20000, name="خالد حسن", phone="771222333", total=q["total"] - 1500)
check("44 a discount, part cash part transfer", r1["total"] == q["total"] - 1500 and S.one("SELECT cash_in c FROM invoices WHERE number=?", (r1["number"],))["c"] == 20000, r1)
r2 = DEV[2].act("sale", items=[{"code": C[2]}, {"code": C[3]}], pay="transfer", name="فهد سعيد")
r3 = DEV[2].act("sale", items=[{"code": C[4]}], pay="cash", trade=[{"karat": 21, "weight": 2.5}], name="ناصر علي")
check("45 a transfer, and the customer's old gold off the bill", r2.get("number") and r3["total"] == price(C[4])["total"] - round(2.5 * S.gram_price(21, "buy")), (r2, r3))
r4 = DEV[3].act("sale", items=[{"code": C[5]}], pay="cash", credit=True, paid=10000, days=30, name="صالح محمد", phone="773444555")
check("46 on credit: a debt with its own voucher", r4.get("debt", "").startswith("DB-8") and ledger.owed(S, "773444555") == r4["total"] - 10000, r4)
r5 = DEV[4].act("pay", phone="773444555", amount=5000)
check("47 another seller takes part of it: into HIS drawer", r5["number"].startswith("RC-8") and r5["left"] == r4["total"] - 15000 and S.one("SELECT desk FROM debts WHERE voucher=?", (r5["number"],))["desk"] == desk._mine(S, s.one("SELECT id FROM users WHERE username='s4'")["id"])["id"], r5)
check("48 more than he owes is refused", "أكبر من الدين" in DEV[4].act("pay", phone="773444555", amount=10 ** 9)["error"])
check("49 a debt needs a phone", "جوال" in DEV[4].act("sale", items=[{"code": C[6]}], pay="cash", credit=True, paid=0, name="صالح محمد")["error"])
r6 = X.act("buy", items=[{"weight": 3.2}], name="حسن علي", phone="774555666", idno="123")
check("50 gold bought from his drawer", r6["number"] == "DKP000001" and r6["total"] == round(3.2 * S.gram_price(21, "buy")), r6)
r7 = DEV[2].act("buy", items=[{"weight": 40, "type": "سلسلة", "gram": S.gram_price(21, "buy") - 1000}], name="حسن علي")
check("51 a price far from today's is refused", "سعر الجرام" in X.act("buy", items=[{"weight": 1, "gram": 500000}], name="حسن علي")["error"] and r7.get("number"), r7)
for d_, n in ((X, r6), (DEV[4], r5)):
    check("52 its paper prints: " + n["number"], d_.raw("GET", "/cashier/paper?n=" + n["number"])[:4] == b"\x89PNG")
same("53 both books the same, to the riyal")
# the laptop's own debts and customers are known at the sellers' devices
s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,note,user_id) VALUES ('775000111','عميل قديم',?,'sale',80000,'قديم',?)", (core.now(), o)); s.db.execute("INSERT INTO customers (id,name,phone,created_at) VALUES ('cx','عميل قديم','775000111',?)", (core.now(),)); s.db.commit(); rounds(2)
check("54 an old customer and his debt show at the seller's", any(c["phone"] == "775000111" and c["owed"] == 80000 for c in D.look("customers", q="0111")) and any(c["phone"] == "775000111" for c in D.look("debtors")))
D.act("pay", phone="775000111", amount=30000); api.debt_pay("775000111", 20000)
same("55 he pays at the seller's and at the laptop at the same time: the balance is right in both")
check("56 the balance", ledger.owed(s, "775000111") == 30000 == ledger.owed(S, "775000111"), (ledger.owed(s, "775000111"), ledger.owed(S, "775000111")))
# ---------------------------------------------------------------- money between drawers
SH = {n: desk._mine(S, s.one("SELECT id FROM users WHERE name=?", (n,))["id"])["id"] for n in NAMES}
X.act("give", to=SH["وليد"], amount=15000, note="صرف")
m = D.look("state")["in"][0]
check("57 a transfer waits for the one who takes it", m["amount"] == 15000 and m["name"] == "سامي" and ops.shift_numbers(S, S.one("SELECT * FROM shifts WHERE id=?", (SH["وليد"],)))["drawer"]["moves"] == 0)
check("58 the sender can't confirm it himself, a third one can't touch it", "error" in X.act("take", id=m["id"], ok=True) and "error" in DEV[3].act("take", id=m["id"], ok=True))
check("59 a drawer with a waiting transfer can't be handed over", "لم يُحسم" in X.act("hand", cash=1)["error"] and "لم يُحسم" in D.act("hand", cash=1)["error"])
D.act("take", id=m["id"], ok=True)
check("60 taken: out of one, into the other", [ops.shift_numbers(S, S.one("SELECT * FROM shifts WHERE id=?", (SH[n],)))["drawer"]["moves"] for n in ("سامي", "وليد")] == [-15000, 15000] and "انتهت" in D.act("take", id=m["id"], ok=True)["error"])
DEV[2].act("give", to="", amount=7000, note="للمالك"); rounds()
mv = [x for x in ACC.desk_state()["data"]["moves"] if x["state"] == "wait"]
check("61 money given to the owner or the accountant waits for him", len(mv) == 1 and mv[0]["src_name"] == "ماجد" and ACC.desk_do("take", {"id": mv[0]["id"], "ok": True})["ok"], mv)
api.desk_do("give", {"to": SH["هاني"], "amount": 40000, "note": "فكة"}); m = DEV[3].look("state")["in"][0]; DEV[3].act("take", id=m["id"], ok=True)
DEV[4].act("give", to=SH["سامي"], amount=999); m = X.look("state")["in"][0]; X.act("take", id=m["id"], ok=False)
same("62 all of it the same in the shop's book")
# ---------------------------------------------------------------- void
b0 = api.shift_current()["data"]["expected_now"]
r = api.void_invoice(r1["number"], "رجع العميل")
check("63 the owner cancels a seller's invoice: it leaves that seller's drawer", r["ok"] and r["data"]["from"] == "وليد" and S.piece(C[1])["status"] == "available" == s.piece(C[1])["status"], r)
check("64 the shop's drawer didn't pay it", api.shift_current()["data"]["expected_now"] == b0)
SEL_ = type(api)(app); SEL_.login("old", "123456")
check("65 neither a seller nor a second time", not SEL_.void_invoice(r2["number"], "x")["ok"] and not api.void_invoice(r1["number"], "x")["ok"])
same("66 after the cancelling")
# ---------------------------------------------------------------- everyone at once, with the line cut in the middle
class Cut(Exception): pass
def tough(d, u, m, **k):
    """A press whose line is cut now and then after it left: the page sends the same press until it hears."""
    for t in range(8):
        try:
            r = d.act(m, _u=u, **k)
            if random.random() < .35: raise Cut
            return r
        except Cut: time.sleep(random.random() * .02)
    return d.act(m, _u=u, **k)
random.seed(7); FREE = C[10:120]; SOLD, ERR, LK = {}, [], threading.Lock()
def seller(i):
    rnd, d = random.Random(i), DEV[i]
    for t in range(26):
        c = rnd.choice(FREE); u = uuid.UUID(int=rnd.getrandbits(128)).hex; k = rnd.random()
        try:
            if k < .7:
                r = tough(d, u, "sale", items=[{"code": c, "off": rnd.choice([0, 0, 500])}], pay=rnd.choice(["cash", "cash", "transfer"]), name="عميل رقم %d" % t)
                if "number" in r:
                    with LK:
                        if c in SOLD: ERR.append((c, r, SOLD[c]))
                        SOLD[c] = r["number"]
                elif "مباعة" not in r["error"]: ERR.append(r)
            elif k < .85:
                r = tough(d, u, "buy", items=[{"weight": round(rnd.uniform(.5, 4), 2)}], name="بائع كسر")
                if "number" not in r: ERR.append(r)
            else:
                r = tough(d, u, "pay", phone="773444555", amount=rnd.randint(1, 50))
                if "number" not in r: ERR.append(r)
        except Exception as e: ERR.append(repr(e))
stop = []
def laptop():
    while not stop: rounds(); time.sleep(.05)
def shop():
    for c in C[120:150]:
        r = api.create_sale({"items": [{"code": c}], "customer_name": "عميل المحل", "pay_method": "cash"})
        if not r["ok"]: ERR.append(r)
        time.sleep(.03)
T0 = time.time(); TH = [threading.Thread(target=seller, args=(i,)) for i in range(5)] + [threading.Thread(target=shop)]; L = threading.Thread(target=laptop); L.start()
[t.start() for t in TH]; [t.join() for t in TH]; stop.append(1); L.join()
check("67 five sellers and the laptop at the same time, lines cut a third of the time: nothing refused wrongly, no piece twice", not ERR, ERR[:3])
x = S.q("SELECT p.code, COUNT(*) n FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN pieces p ON p.id=ii.piece_id WHERE i.status='ok' AND i.kind='sale' GROUP BY p.code HAVING n>1")
check("68 in the site's book each piece is on one invoice", not x and len(SOLD) > 40, (x, len(SOLD))); print("     %d sales, %.1fs" % (len(SOLD), time.time() - T0))
same("69 the two books the same after the rush")
check("70 the numbers run without a gap or a repeat", [int(r["number"][3:]) for r in S.q("SELECT number FROM invoices WHERE desk IS NOT NULL AND kind='sale' ORDER BY number")] == list(range(1, S.one("SELECT COUNT(*) n FROM invoices WHERE desk IS NOT NULL AND kind='sale'")["n"] + 1)))
# ---------------------------------------------------------------- the laptop is off, and both sell the same piece
n1 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
c = C[150]; a = api.create_sale({"items": [{"code": c}], "customer_name": "عميل اللابتوب", "pay_method": "cash"})["data"]
b = X.act("sale", items=[{"code": c}], pay="cash", name="عميل المتصفح")
more = [DEV[k % 5].act("sale", items=[{"code": C[151 + k]}], pay="cash", name="وهو مغلق") for k in range(40)]
check("71 laptops off: the sellers go on", all("number" in r for r in more) and s.one("SELECT COUNT(*) n FROM invoices")["n"] == n1 + 1)
for _ in range(6): rounds()
check("72 the same piece sold on both while apart: both invoices are kept", s.one("SELECT status FROM invoices WHERE number=?", (b["number"],))["status"] == "ok" and s.one("SELECT total FROM invoices WHERE number=?", (b["number"],))["total"] == b["total"] and s.one("SELECT 1 FROM invoices WHERE number=? AND status='ok'", (a["number"],)))
check("73 and the owner is told which piece", any(c in (r["body"] or "") + r["title"] for r in s.q("SELECT * FROM notifications WHERE kind='till'")) and any(c in t for t in TOLD))
same("74 the books agree after the laptop is back")
# ---------------------------------------------------------------- the device changes in the middle of the day
Q = Dev("Windows"); Q.login("s2", "pass200"); approve(Q, "ماجد")
check("75 another device in the middle of the day: the same drawer goes on", Q.look("state")["shift"]["id"] == SH["ماجد"] and DEV[2].look("state")["st"] == 401 and "number" in Q.act("sale", items=[{"code": C[195]}], pay="cash", name="جهاز جديد")); DEV[2] = Q
dv = [x for x in api.desk_state()["data"]["live"]["devs"] if x["who"] == "هاني"][0]; api.desk_do("dev_no", {"id": dv["id"]})
check("76 a lost device is stopped by one press", DEV[3].look("state")["st"] == 401 and DEV[3].act("sale", items=[{"code": C[196]}], pay="cash", name="سارق")["st"] == 401)
DEV[3] = Dev(); DEV[3].login("s3", "pass300"); approve(DEV[3], "هاني"); check("77 and his drawer waits for him on another", DEV[3].look("state")["shift"]["id"] == SH["هاني"])
api._run(lambda: s.owner_update_user(o, s.one("SELECT id FROM users WHERE username='s1'")["id"], new_password="newpass1")); rounds()
check("78 a new password from the owner: he is out until he types it", D.look("state")["st"] == 401 and "error" in D.login("s1", "pass100") and D.login("s1", "newpass1").get("ok"))
# ---------------------------------------------------------------- the server stops half way
u = uuid.uuid4().hex; end = desk._end
def die(*a): raise KeyboardInterrupt
desk._end = die
try: desk.act(site, s.one("SELECT id FROM users WHERE username='s0'")["id"], "sale", {"items": [{"code": C[197]}], "pay": "cash", "name": "وقت الانقطاع"}, u)
except KeyboardInterrupt: pass
desk._end = end; S.db.rollback()
r = X.act("sale", _u=u, items=[{"code": C[197]}], pay="cash", name="وقت الانقطاع")
check("79 the server stopped in the middle of a sale: the same press finds its one invoice", r.get("number") and S.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='وقت الانقطاع'")["n"] == 1, r)
same("80 and the shop's book gets it once")
# ---------------------------------------------------------------- the price changes under him
pr = S.gram_price(21); api.set_prices({"k21_sell": pr + 500, "k21_buy": S.gram_price(21, "buy")}); rounds(2)
check("81 the price changed while he was selling: he is told, nothing is saved", "تغيّر" in X.act("sale", items=[{"code": C[198]}], pay="cash", name="علي أحمد", seen=pr, total=1)["error"] and X.look("state")["price"]["k21_sell"] == pr + 500)
# ---------------------------------------------------------------- the end of the day
check("82 the accountant begins the count: the sellers stop", ACC.stocktake_start()["ok"] and all("بدأ الجرد" in d.act("sale", items=[{"code": C[198]}], pay="cash", name="علي أحمد")["error"] for d in DEV) and "بدأ الجرد" in X.act("buy", items=[{"weight": 1}], name="علي أحمد")["error"])
tid = s.one("SELECT id FROM stocktakes WHERE status='open'")["id"]
ACC.stocktake_add(tid, [{"code": r["code"], "ts": core.now()} for r in s.q("SELECT code FROM pieces WHERE status IN ('available','reserved')")])
check("83 he finishes it", ACC.stocktake_close(tid)["ok"] and not s.one("SELECT 1 FROM stocktakes WHERE status='open'"))
check("84 the shop's drawer closes with his password", ACC.shift_close(api.shift_current()["data"]["expected_now"], "", "12345678")["ok"])
r = ACC.close_day(); check("85 the day can't close with drawers open", "الأدراج" in r["error"] and "سامي" in r["error"], r)
EXP = {n: ops.shift_numbers(S, S.one("SELECT * FROM shifts WHERE id=?", (SH[n],)))["expected_now"] for n in NAMES}
r = X.act("hand", cash=EXP["سامي"], note="تمام"); u = X.u
check("86 handed over: he hears only that it arrived", r == {"ok": True} and X.look("state")["shift"] is None and X.act("hand", _u=u, cash=5) == r)
D.act("hand", cash=EXP["وليد"] - 3000); DEV[2].act("hand", cash=EXP["ماجد"] + 250); DEV[3].act("hand", cash=EXP["هاني"])
r = api.desk_do("close", {"id": SH["فؤاد"], "cash": EXP["فؤاد"]}); check("87 the owner closes for the one who forgot", r["ok"], r)
B = {x["name"]: x for x in ACC.desk_state()["data"]["desks"]}
check("88 the accountant sees each drawer and how it came out", [B[n]["diff"] for n in NAMES] == [0, -3000, 250, 0, 0] and all(B[n]["expected"] == EXP[n] for n in NAMES), B)
r = ACC.close_day(); check("89 nor before each is approved", "موافقتك" in r["error"] and "وليد" in r["error"] and "فؤاد" not in r["error"], r)
for n in NAMES[:4]: assert ACC.desk_do("approve", {"id": SH[n]})["ok"]
same("90 the drawers the same in both books")
r = ACC.close_day(); print("\n".join("       " + x for x in r["data"]["lines"]) if r["ok"] else r)
check("91 the accountant closes the day alone, each seller in the report", r["ok"] and any("وليد" in x and "عجز" in x and "3,000" in x for x in r["data"]["lines"]) and any("سامي" in x and "مطابق" in x for x in r["data"]["lines"]))
tot = s.one("SELECT SUM(total) t FROM invoices WHERE kind='sale' AND status='ok' AND created_at>=?", (core.today().isoformat(),))["t"]
check("92 the shop's total is every drawer together", "{:,.0f}".format(tot) in r["data"]["lines"][0], (tot, r["data"]["lines"][0]))
rounds(2)
check("93 the day is closed; no drawer opens before the shop's own shift", not S.setting("desk_stop") and "وردية المحل" in X.act("open", cash=1000).get("error", ""))
time.sleep(1.1); assert api.shift_open(0)["ok"]; rounds(1)
check("93b the shift is open: the sellers may open again",  X.act("open", cash=1000).get("id"))
# ---------------------------------------------------------------- no internet at the laptop
keep = sync_client._cfg(s)["url"]; c_ = sync_client._cfg(s); c_["url"] = "http://127.0.0.1:9"; sync_client._save(s, c_)
import desk as _d; _sl = time.sleep; time.sleep = lambda x: _sl(min(x, .01))
r1_, r2_ = api.stocktake_start(), api.close_day(); time.sleep = _sl
r1_, r2_ = r1_, r2_
_sl(1.1); api.shift_open(0); r = api.create_sale({"items": [{"code": C[199]}], "customer_name": "بدون إنترنت", "pay_method": "cash"})
check("94 without internet the laptop sells as always; only the count and the closing wait, and say why", r["ok"] and "الإنترنت" in r1_["error"] and "الإنترنت" in r2_["error"], (r, r1_, r2_))
check("95 the drawers page says so instead of breaking", api.desk_state()["ok"] and api.desk_state()["data"]["net"] is False)
c_["url"] = keep; sync_client._save(s, c_)
check("96 it can't be switched off with a drawer open", "أدراج مفتوحة" in api.desk_do("off")["error"])
X.act("hand", cash=1000); api.desk_do("approve", {"id": s.one("SELECT id FROM shifts WHERE desk IS NOT NULL ORDER BY opened_at DESC LIMIT 1")["id"]}); same("97 the last line")
check("98 off: every device is out, the laptop is back to one drawer", api.desk_do("off")["ok"] and X.look("state")["st"] == 401 and s.setting("desks_on") is False)
# a restored server: another beginning
S.set_setting("desk_ep_site", "zzz"); n = s.one("SELECT COUNT(*) n FROM invoices")["n"]; [rounds() for _ in range(12)]
check("99 a restored site sends everything again: nothing is written twice", s.one("SELECT COUNT(*) n FROM invoices")["n"] == n and s.setting("desk_ep") == "zzz")
check("100 no line was ever refused by the shop's book", not s.q("SELECT * FROM notifications WHERE title LIKE '%لم تُحفظ%' OR title LIKE 'راجع درج%'"), s.q("SELECT title, body FROM notifications WHERE title LIKE '%لم تُحفظ%' OR title LIKE 'راجع درج%'"))
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
