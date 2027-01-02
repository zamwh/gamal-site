"""The money and weight book (book.py), 1 Jan 2027: a real site, the main laptop, sellers on phones. Every figure is worked out here by hand beside it."""
import json, os, sys, tempfile, threading, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import book, core, desk, ledger, ops, pos_sync, sync_client, app as A_
from core import GoldError
import holdings; holdings.is_open = lambda *a: True      # the safe's password is holdings_test.py's work
from pos_harness import make_app
from till_ui_help import free
from web import Server, LIMITS
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:700],)), flush=True)


for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % PORT
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
for q in (s, S): q.db.execute("UPDATE pieces SET status='inactive'"); q.db.commit()
s._quiet = True; api.login("owner", "123456")
s.create_user("sami", "سامي", "seller", "123456", br); s.create_user("ali", "علي", "seller", "123456", br); s.create_user("acc", "المحاسب", "accountant", "12345678", br)
U = {r["username"]: r["id"] for r in s.q("SELECT id, username FROM users")}
REF = 300000
s.set_prices(o, REF, 290000); sync_client.mark_price_changed(s)
P = [s.add_piece(o, "خاتم", 21, 5 + i, "gram", 3000, br, title="خاتم %d" % i, origin=core.ORIGINS[i % 3])["code"] for i in range(24)]
S._quiet = True


def go(n=4):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


def ph(u, m, d=None, k=None):
    """A press on a phone: ("ok", answer) or ("no", why)."""
    try: return "ok", desk.act(site, U[u], m, d or {}, k or uuid.uuid4().hex)
    except GoldError as e: return "no", str(e)


def lk(u, m, d=None):
    with site.lock: return desk.look(S, {"id": U[u], "name": u, "role": S.one("SELECT role FROM desk_users WHERE id=?", (U[u],))["role"]}, m, d or {})


def bk(m, d=None): return api.book_do(m, d)
def same():
    go(3); a = {(r["acct"], r["unit"]): round(r["a"], 2) for r in s.q("SELECT acct, unit, SUM(amt) a FROM bl GROUP BY acct, unit") if abs(r["a"]) > .004}
    b = {(r["acct"], r["unit"]): round(r["a"], 2) for r in S.q("SELECT acct, unit, SUM(amt) a FROM bl GROUP BY acct, unit") if abs(r["a"]) > .004}
    w = {r["code"]: r["weight"] for r in s.q("SELECT code, weight FROM pieces WHERE status='available'")}; v = {r["code"]: r["weight"] for r in S.q("SELECT code, weight FROM pieces WHERE status='available'")}
    d1 = {r["phone"]: round(r["a"], 2) for r in s.q("SELECT phone, SUM(amount) a FROM debts GROUP BY phone") if abs(r["a"]) > .4}; d2 = {r["phone"]: round(r["a"], 2) for r in S.q("SELECT phone, SUM(amount) a FROM debts GROUP BY phone") if abs(r["a"]) > .4}
    return a == b and w == v and d1 == d2 or {"book": {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if a.get(k) != b.get(k)}, "w": {k: (w.get(k), v.get(k)) for k in set(w) | set(v) if w.get(k) != v.get(k)}, "debts": (d1, d2) if d1 != d2 else ""}


# ---- before: an old life with debts and a supplier, then the first day

r_ = api.create_sale({"items": [{"code": P[0]}], "customer_name": "قديم أول", "customer_phone": "770000001", "credit": True, "paid_now": 100000, "due_days": 5}); assert r_["ok"], r_
api.create_sale({"items": [{"code": P[1]}], "customer_name": "قديم أول", "customer_phone": "770000001", "credit": True, "paid_now": 0})
ledger.receive(s, o, "770000001", 1500000)                                # 1,415,000 left on the first (5 g): all of it, and 85,000 off the second (1,818,000)
sid = ops.save_supplier(s, o, {"name": "مصنع عدن"}); ops.supplier_tx(s, o, {"supplier_id": sid, "kind": "buy", "grams": 100, "amount": 900000})
assert api.desk_do("on")["ok"]; go(6)
check("1 not yet: the book sleeps, everything as before", not book.on(s) and not api.book_do("exp", {})["ok"] and lk("sami", "state")["book"] is None)
OPEN = {"safe:YER": 20e6, "safe:SAR": 5000, "safe:USD": 2000, "kur:YER": 3e6, "srf:YER": 1e6, "scrap:g21": 200, "cuts:g21": 30, "links:g21": 4}
r = api.book_do("golive", {"price": REF, "buy": 290000, "usd": 1600, "sar": 420, "open": OPEN})
check("2 refused while a drawer is open", not r["ok"] and "إغلاق كل الأدراج" in r["error"], r)
assert api.shift_close(s.one("SELECT 1")["1"] and ops.current_shift(s, o)["expected_now"], "", "123456")["ok"]; go()
r = api.book_do("golive", {"price": REF, "buy": 290000, "usd": 1600, "sar": 420, "open": OPEN}); check("3 the first day", r["ok"] and book.on(s), r); go()
check("4 the site heard it, and the phones work by it", book.on(S) and lk("sami", "state")["book"]["ref"] == REF and same() is True, same())
d = book.customer(s, "770000001"); check("5 old debts stand invoice by invoice, what he paid off the oldest first", [x["left"] for x in d["debts"]] == [1733000] and d["owed"] == 1733000, d["debts"])
check("6 the supplier's old balance came along", book.sup_bal(s, sid) == {"v": 900000, "m": 0, "g": 0}, book.sup_bal(s, sid))
check("7 a piece's price is its weight × the reference, no making", s.piece_price(s.piece(P[2]))["total"] == 7 * REF and S.piece_price(S.piece(P[2]))["total"] == 7 * REF)

# ---- a day: drawers
assert api.shift_open({"YER": 500000})["ok"]; go()
a = ph("sami", "open", {"cash": {"YER": 200000, "SAR": 100}}); b = ph("ali", "open", {"cash": {"YER": 0}}); go()
DS = "d:" + S.one("SELECT id FROM shifts WHERE desk=? AND closed_at IS NULL", (U["sami"],))["id"]
check("8 the opening cash comes out of the safe, each currency by itself", a[0] == b[0] == "ok" and book.curs(s, "safe") == {"YER": 19300000, "SAR": 4900, "USD": 2000} and book.curs(s, DS) == {"YER": 200000, "SAR": 100, "USD": 0}, (a, b, book.curs(s, "safe")))

# ---- selling by the whole amount
SALE = lambda **k: dict({"name": "عميل", "phone": "", "items": [{"code": P[2]}], "price": 7 * REF, "pays": [{"m": "cash", "cur": "YER", "amt": 7 * REF}]}, **k)
r = ph("sami", "sale", SALE(price=7 * 314000, pays=[{"m": "cash", "cur": "YER", "amt": 7 * 314000}]))
i = S.invoice(r[1]["number"]) if r[0] == "ok" else {}; go(); j = s.invoice(r[1]["number"])
check("9 only the whole amount is typed: the gram's price comes out of it, no making anywhere", r[0] == "ok" and i["items"][0]["gram_price"] == 314000 and i["items"][0]["making"] == 0 and i["total"] == j["total"] == 2198000 and j["items"][0]["base_gram_price"] == REF, (r, i.get("items")))
check("10 the money is in his drawer, in both books", book.bal(S, DS) == book.bal(s, DS) == 2398000 and same() is True, same())
r = ph("sami", "sale", SALE(items=[{"code": P[4]}], price=9 * 280000, pays=[{"m": "cash", "cur": "YER", "amt": 9 * 280000}])); check("11 far under the reference: sold at once, nobody's word (1 Jan 2027)", r[0] == "ok", r)
check("12 there is no range left to set, nor a price to ask about", "range" not in book.cfg(s) and ph("sami", "bk_ask", {"what": "price", "total": 1, "w": 1, "gp": 1, "ref": 1})[0] == "no" and not book.asks(s))
Z = lambda **k: SALE(items=[{"code": P[3]}], price=8 * 3000000, pays=[{"m": "cash", "cur": "YER", "amt": 8 * 3000000}], **k)
r = ph("sami", "sale", Z()); check("13 an extra zero: he is told to look again", r[0] == "no" and "صفر" in r[1], r)
r = ph("sami", "sale", SALE(items=[{"code": P[3]}], price=8 * 315000, pays=[{"m": "cash", "cur": "YER", "amt": 8 * 315000}])); check("14 above it too", r[0] == "ok", r)
# currencies
b0 = book.curs(S, DS)
r = ph("sami", "sale", SALE(items=[{"code": P[5]}], price=10 * REF, pays=[{"m": "cash", "cur": "USD", "amt": 1900}], change=[{"m": "cash", "cur": "YER", "amt": 40000}]))
x = book.curs(S, DS); check("20 1,900 dollars in, 40,000 rials back: each in its own currency", r[0] == "ok" and x["USD"] - b0["USD"] == 1900 and x["YER"] - b0["YER"] == -40000, (r, b0, x))
r = ph("sami", "sale", SALE(items=[{"code": P[6]}], price=11 * REF, pays=[{"m": "cash", "cur": "YER", "amt": 1000000}, {"m": "kur", "cur": "YER", "amt": 1200000}, {"m": "srf", "cur": "SAR", "amt": 2619}])); go()
check("21 cash, الكريمي and الصراف in one bill, each account by itself", r[0] == "ok" and book.bal(s, "kur") == 4200000 and book.bal(s, "srf", "SAR") == 2619 and book.bal(s, "srf") == 1e6 and same() is True, (r, same()))
r = ph("sami", "sale", SALE(items=[{"code": P[7]}], price=12 * REF, pays=[{"m": "cash", "cur": "YER", "amt": 3000000}])); check("22 what is paid must add up", r[0] == "no" and "600,000" in r[1], r)
# credit
r = ph("sami", "sale", SALE(items=[{"code": P[7]}], price=12 * REF, name="خالد علي", phone="770000002", pays=[{"m": "cash", "cur": "YER", "amt": 600000}], credit=True, days=30)); go(); KH = r[1].get("number")
c = book.customer(s, "770000002"); check("23 on credit: the rest is a debt on that invoice, never cash", r[0] == "ok" and c["debts"][0]["left"] == 3000000 and c["debts"][0]["due"] and ledger.owed(s, "770000002") == ledger.owed(S, "770000002") == 3000000 and same() is True, (r, c["debts"], same()))
# scrap in the same bill, old gold off it, an outside piece
sc = book.bal(s, "scrap", "g21")
r = ph("sami", "sale", SALE(items=[{"code": P[8]}, {"scrap": {"name": "كسر خليجي", "weight": 3, "amount": 850000, "origin": "خليجي"}}, {"scrap": {"name": "كسر ثاني", "weight": 2.5, "amount": 700000}}], price=13 * REF, pays=[{"m": "cash", "cur": "YER", "amt": 13 * REF + 1550000 - 290000}], trade=[{"karat": 21, "weight": 1}])); go()
j = s.invoice(r[1]["number"]) if r[0] == "ok" else {"items": []}
check("24 a new piece and two kinds of scrap in one bill, each on its own line; his old gram off it", r[0] == "ok" and [x["line_total"] for x in j["items"]] == [3900000, 850000, 700000] and j["total"] == 5160000 and book.bal(s, "scrap", "g21") == round(sc - 5.5 + 1, 3) and same() is True, (r, same()))

# ---- buying and the advance
r = ph("ali", "buy", {"name": "بائع ذهب", "items": [{"weight": 10, "gram": 290000, "org": "خليجي"}], "pays": [{"m": "cash", "cur": "YER", "amt": 2900000}]}); check("25 his drawer hasn't got it: he is told to ask for an advance", r[0] == "no" and "سلفة" in r[1], r)
check("25b and nothing was written", not S.one("SELECT 1 FROM invoices WHERE customer_name='بائع ذهب'") and not S.one("SELECT 1 FROM desk_ev WHERE st='new'"))
k = ph("ali", "bk_ask", {"what": "adv", "amt": 3000000})[1]["id"]; r = ph("ali", "bk_ans", {"id": k, "ok": True}); check("26 he can't give it to himself", r[0] == "no", r)
go(); z = book.bal(s, "safe"); T = [threading.Thread(target=lambda: bk("ans", {"id": k, "ok": True})), threading.Thread(target=lambda: ph("acc", "bk_ans", {"id": k, "ok": True}))]; [t.start() for t in T]; [t.join() for t in T]; go()
check("27 the owner on the laptop and the accountant on his phone approve in the same moment: one advance", book.bal(s, "safe") == z - 3000000 and book.bal(s, "adv:" + U["ali"]) == 3000000 and same() is True, (z, book.bal(s, "safe"), same()))
sc = book.bal(s, "scrap", "g21"); r = ph("ali", "buy", {"name": "بائع ذهب", "items": [{"weight": 10, "gram": 290000, "org": "خليجي"}], "pays": [{"m": "cash", "cur": "YER", "amt": 2900000}]}); go()
DA = "d:" + S.one("SELECT id FROM shifts WHERE desk=? AND closed_at IS NULL", (U["ali"],))["id"]
check("28 now he buys: out of his drawer, into the scrap", r[0] == "ok" and book.bal(s, DA) == 100000 and book.bal(s, "scrap", "g21") == sc + 10 and same() is True, (r, book.bal(s, DA), same()))
BUYN = r[1]["number"]

# ---- longer and shorter
go(); w = s.piece(P[9])["weight"]; c0 = book.bal(s, "cuts", "g21")
r = ph("ali", "bk_short", {"code": P[9], "cut": 2, "w1": 12}); go(); check("29 shortened by 2: 14 → 12, and 2 into the cuttings, once", r[0] == "ok" and w == 14 and s.piece(P[9])["weight"] == S.piece(P[9])["weight"] == 12 and book.bal(s, "cuts", "g21") == c0 + 2 and same() is True, (r, w, same()))
r = ph("ali", "bk_short", {"code": P[9], "cut": 2, "w1": 11}); check("30 weights that don't agree are refused", r[0] == "no", r)
r = ph("ali", "bk_long", {"code": P[9], "src": [{"t": "cuts", "g": 1.5}, {"t": "piece", "code": P[10], "g": 3, "w1": 12}, {"t": "piece", "code": P[11], "g": 1, "w1": 15}]}); go()
check("31 longer from the cuttings and from two pieces, in one operation", r[0] == "ok" and s.piece(P[9])["weight"] == 17.5 and s.piece(P[10])["weight"] == 12 and S.piece(P[11])["weight"] == 15 and book.bal(s, "cuts", "g21") == c0 + .5 and same() is True, (r, same()))
LONG = r[1]["id"]; x = book.op(s, LONG); check("32 one name, both pieces' weights before and after, who and when", x["who"] == "علي" and x["d"]["w"][P[10]] == [15, 12] and [h["id"] for h in book.piece_log(s, P[10])] == [LONG] and LONG in [h["id"] for h in book.piece_log(s, P[9])])
def conserved(t): return all(abs(t.one("SELECT COALESCE(SUM(amt),0) a FROM bl WHERE op=? AND unit LIKE 'g%'", (r_["id"],))["a"]) < .002 for r_ in t.q("SELECT id FROM bk WHERE kind IN ('short','long')"))
check("33 no gram appears or disappears", conserved(s))
r = bk("rev", {"id": LONG, "why": "خطأ في القطعة"}); go(); check("34 put right: every weight as it was, the first one still there to see", r["ok"] and s.piece(P[9])["weight"] == S.piece(P[9])["weight"] == 12 and s.piece(P[10])["weight"] == 15 and book.op(s, LONG) and book.undone(s, LONG) and same() is True, (r, same()))
r = bk("rev", {"id": LONG, "why": "مرة أخرى"}); check("35 only once", not r["ok"])
r = ph("ali", "bk_rev", {"id": LONG, "why": "xx"}); check("36 never by a seller", r[0] == "no")

# ---- outside shops
E1 = ph("ali", "bk_party", {"t": "ext", "name": "محل النور"})[1]["id"]; go()
IT = [ph("ali", "bk_ext_new", {"shop": E1, "dir": "in", "what": "piece", "name": "خاتم النور %d" % n, "g": 10, "mk": 20000, "amt": 3000000})[1]["id"] for n in range(5)]; go()
n0 = s.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"]; x = book.ext_list(s)[0]; check("37 five pieces taken: we owe 50 g and 100,000, none on our shelf", x["we"] == {"g": 50, "m": 100000, "n": 5} and same() is True, x)
for n in range(3): r = ph("sami", "sale", SALE(items=[{"ext": IT[n], "amount": 3100000}], price=None, pays=[{"m": "cash", "cur": "YER", "amt": 3100000}])); assert r[0] == "ok", r
go(); r = ph("sami", "sale", SALE(items=[{"ext": IT[0], "amount": 3100000}], price=None, pays=[{"m": "cash", "cur": "YER", "amt": 3100000}])); check("38 one sold can't be sold again", r[0] == "no", r)
bk("pend_who", {"id": s.one("SELECT id FROM users WHERE username='ali'")["id"]}); go(); r = ph("ali", "bk_ext_set", {"id": IT[3], "how": "back"}); go(); L = {x["id"]: x["left"]["st"] for x in book.ext_items(s, E1)}
check("39 three sold, one returned, one waiting: each by itself", r[0] == "ok" and [L[i] for i in IT] == ["بيعت وباقي حسابها"] * 3 + ["رجعت", "معلقة"] and s.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"] == n0, L)
r = ph("ali", "bk_ext_set", {"id": IT[0], "how": "back"}); check("40 a sold one can't be returned", r[0] == "no")
sc = book.bal(s, "scrap", "g21"); r = ph("acc", "bk_ext_set", {"id": IT[0], "how": "scrap"}); go(); st = book.ext_state(s, book.op(s, IT[0]))
check("41 paid back in scrap: 10 g out of the scrap once, the making still owed", r[0] == "ok" and book.bal(s, "scrap", "g21") == sc - 10 and st["g"] == 0 and st["m"] == 20000 and not st["done"] and same() is True, (r, st, same()))
z = book.bal(s, "safe"); r = bk("ext_set", {"id": IT[0], "how": "mk", "pays": [{"m": "cash", "cur": "YER", "amt": 20000, "src": "safe"}]}); go(); check("42 then the making in money from the safe: finished, with a voucher", r["ok"] and r["data"]["number"][:2] == "PY" and book.ext_state(s, book.op(s, IT[0]))["done"] and book.bal(s, "safe") == z - 20000, r)
r = bk("ext_set", {"id": IT[1], "how": "gold", "pays": [{"m": "kur", "cur": "YER", "amt": 3000000}]}); go(); check("43 or the gold's value from الكريمي", r["ok"] and book.bal(s, "kur") == 1200000 and same() is True, (r, same()))
r = ph("ali", "bk_ext_new", {"shop": E1, "dir": "out", "what": "piece", "code": P[12], "mk": 15000}); go(); check("44 one of ours goes to him: on the shelf's list still, marked with whose hand it is in", r[0] == "ok" and s.piece(P[12])["status"] == "available" and s.piece(P[12])["lent"] == S.piece(P[12])["lent"] == "محل النور", r)
OUT = r[1]["id"]; r = ph("sami", "sale", SALE(items=[{"code": P[12]}], price=17 * REF, pays=[{"m": "cash", "cur": "YER", "amt": 17 * REF}])); check("45 it can't be sold meanwhile", r[0] == "no" and "محل النور" in r[1], r)
check("45b and the count doesn't look for it", P[12] not in ops._expected(s, None))
r = bk("ext_set", {"id": OUT, "how": "scrap"}); r2 = bk("ext_set", {"id": OUT, "how": "mk", "pays": [{"m": "cash", "cur": "YER", "amt": 15000, "src": "safe"}]}); go(); check("46 he keeps it, pays in scrap and the making in cash: gone from the shelf", r["ok"] and r2["ok"] and s.piece(P[12])["status"] == S.piece(P[12])["status"] == "inactive" and same() is True, (r, r2, same()))
r = ph("ali", "bk_long", {"code": P[9], "src": [{"t": "ext", "shop": E1, "g": 1, "mk": 5000}]}); go(); x = [y for y in book.ext_items(s, E1) if y["what"] == "link"]; check("47 a joint from him for our piece: owed to him, its making by itself", r[0] == "ok" and s.piece(P[9])["weight"] == 13 and x[0]["left"]["g"] == 1 and x[0]["left"]["m"] == 5000 and book.bal(s, "links", "g21") == 4 and same() is True, (r, x))
k = ph("ali", "bk_paper", {"note": "أخذ منا محل النور خاتم"}); go(); check("48 a movement still on paper is remembered", len(book.papers(s)) == 1); ph("ali", "bk_ext_new", {"shop": E1, "dir": "out", "what": "scrap", "g": 2, "paper_id": k[1]["id"]}); go(); check("49 until it is written", not book.papers(s) and same() is True)

# ---- after the sale: longer for a customer
r = ph("sami", "sale", {"name": "عميل", "phone": "", "items": [{"added": {"code": P[2], "title": "خاتم 2", "g": 1, "amount": 310000, "src": [{"t": "cuts", "g": 1}]}}], "pays": [{"m": "cash", "cur": "YER", "amt": 310000}]}); go()
j = s.invoice(r[1]["number"]) if r[0] == "ok" else {}; L = book.piece_log(s, P[2]); z = book.op(s, L[0]["id"])["d"] if L else {}
check("50 a sold piece made longer: its own paper for the added gold, tied to the first, which stays as it was", r[0] == "ok" and j["total"] == 310000 and z.get("inv") == j["number"] and z["first"] and s.invoice(z["first"])["items"][0]["weight"] == 7 and s.piece(P[2])["weight"] == S.piece(P[2])["weight"] == 8 and same() is True, (r, z, same()))

# ---- customers
r = ph("ali", "bk_debt_pay", {"no": KH, "pays": [{"m": "cash", "cur": "YER", "amt": 1000000}]}); go(); c = book.customer(s, "770000002")
check("51 part of one invoice paid: in the drawer of who took it, with a receipt", r[0] == "ok" and r[1]["left"] == 2000000 and r[1]["number"][:2] == "RC" and c["debts"][0]["left"] == 2000000 and ledger.owed(s, "770000002") == ledger.owed(S, "770000002") == 2000000 and book.bal(s, DA) == 1100000 and same() is True, (r, c["debts"], same()))
v = ledger.voucher(s, r[1]["number"]); check("51b the receipt is the same paper in both books", v["amount"] == 1000000 and v["balance_after"] == 2000000 and ledger.voucher(S, r[1]["number"])["amount"] == 1000000, v)
r = ph("ali", "bk_debt_pay", {"no": KH, "pays": [{"m": "cash", "cur": "YER", "amt": 2500000}]}); check("52 never more than is left", r[0] == "no")
r = ph("ali", "bk_pledge", {"no": KH, "what": "أسورة عيار 21", "g": 12, "days": 20}); go(); p = book.pledges(s)[0]; check("53 gold left as a pledge for that invoice's debt", r[0] == "ok" and p["st"] == "open" and p["debt"] == 2000000 and p["no"] == KH and book.bal(s, "plg", "g21") == 12 and same() is True, (r, p))
r = ph("ali", "bk_pledge_out", {"id": p["id"]}); check("54 not given back before the debt is paid", r[0] == "no")
r = bk("debt_pay", {"no": KH, "pays": [{"m": "kur", "cur": "YER", "amt": 2000000}]}); go(); p = book.pledges(s)[0]; check("55 paid by transfer while he is away: paid, waiting for him", r["ok"] and p["st"] == "paid" and r["data"]["pledge"] == [p["id"]], (r, p))
r = ph("ali", "bk_pledge_out", {"id": p["id"]}); go(); p = book.pledges(s)[0]; check("56 handed over, with who and when", r[0] == "ok" and p["st"] == "out" and p["out"]["who"] == "علي" and book.bal(s, "plg", "g21") == 0 and same() is True, p)
r = ph("ali", "bk_cust_in", {"name": "سالم", "phone": "770000003", "pays": [{"m": "cash", "cur": "YER", "amt": 500000}]}); go()
n = [p_["code"] for p_ in s.q("SELECT code FROM pieces WHERE status='available' AND weight=20")][0]
r = ph("ali", "sale", SALE(items=[{"code": n}], price=20 * REF, name="سالم", phone="770000003", pays=[{"m": "srf", "cur": "YER", "amt": 20 * REF - 300000}], bal=[{"cur": "YER", "amt": 300000}])); go()
check("57 he left 500,000, used 300,000: 200,000 are still his", r[0] == "ok" and book.customer(s, "770000003")["bal"] == {"YER": 200000} and same() is True, (r, same()))
r = ph("ali", "bk_cust_out", {"phone": "770000003", "pays": [{"m": "cash", "cur": "YER", "amt": 100}]}); check("58 taking it back is the management's", r[0] == "no")
r = bk("cust_out", {"phone": "770000003", "pays": [{"m": "cash", "cur": "YER", "amt": 300000, "src": "safe"}]}); check("59 and never more than he has", not r["ok"], r)

# ---- suppliers
r = bk("sup_in", {"sup": sid, "mode": "gold", "g": 50, "mk": 250000}); r = bk("sup_adj", {"sup": sid, "v": 6700000, "m": 350000, "why": "حساب قديم بالنقد"}); check("60 gold to be given back in scrap, gold bought; the making by itself", book.sup_bal(s, sid) == {"v": 6700000, "m": 350000, "g": 50}, book.sup_bal(s, sid))
sc = book.bal(s, "scrap", "g21"); r = bk("sup_scrap", {"sup": sid, "g": 50}); check("61 all the weight returned in scrap: the making is still owed", r["ok"] and book.sup_bal(s, sid) == {"v": 6700000, "m": 350000, "g": 0} and book.bal(s, "scrap", "g21") == sc - 50, r)
da = book.bal(S, DA); z, d0 = book.bal(s, "safe"), book.bal(s, "d:" + ops.current_shift(s, o)["id"])
r = bk("sup_pay", {"sup": sid, "what": "m", "pays": [{"m": "cash", "cur": "YER", "amt": 200000, "src": "safe"}, {"m": "cash", "cur": "YER", "amt": 100000, "src": DA}, {"m": "cash", "cur": "YER", "amt": 50000}]}); go()
check("62 one payment from the safe and two drawers: taken from each once, off the making once, in the expenses once", r["ok"] and book.sup_bal(s, sid)["m"] == 0 and book.bal(s, "safe") == z - 200000 and book.bal(S, DA) == da - 100000 and [x["total"] for x in book.outs(s, *[core.now()[:10]] * 2)["rows"] if x["kind"] == "sup_pay"] == [350000] and same() is True, (r, same()))
r = bk("sup_pay", {"sup": sid, "what": "v", "pays": [{"m": "srf", "cur": "SAR", "amt": 1000}, {"m": "srf", "cur": "YER", "amt": 500000}]}); check("63 from الصراف in two currencies", r["ok"] and book.sup_bal(s, sid)["v"] == 6700000 - 920000 and book.bal(s, "srf", "SAR") == 1619, (r, book.sup_bal(s, sid)))
r = bk("sup_pay", {"sup": sid, "what": "v", "pays": [{"m": "srf", "cur": "USD", "amt": 10}]}); check("64 the two accounts may go below zero, and what is there is on us", r["ok"], r)

# ---- expenses, moves, a mistake
r = bk("exp", {"cat": "أجور عمال", "to": "محمد", "pays": [{"m": "cash", "cur": "YER", "amt": 300000, "src": "safe"}, {"m": "cash", "cur": "YER", "amt": 100000, "src": DS}]}); EXP = r["data"]["id"]; z = book.bal(s, "safe"); ds = book.bal(s, DS)
r = bk("rev", {"id": EXP, "why": "كُتب مرتين"}); go(); check("65 a wrong expense is turned round: the money back where it was, both lines to be seen", r["ok"] and book.bal(s, "safe") == z + 300000 and book.bal(S, DS) == ds + 100000 and [x["undone"] for x in book.outs(s, *[core.now()[:10]] * 2)["rows"] if x["kind"] == "exp"] == [True] and same() is True, (r, same()))
r = bk("move", {"a": "safe", "b": "kur", "cur": "YER", "amt": 1000000}); check("66 cash taken to الكريمي", r["ok"] and book.bal(s, "kur") == 4200000, book.bal(s, "kur"))
r = ph("sami", "give", {"to": "", "amount": 50, "cur": "SAR"}); go(); ds = book.bal(s, DS, "SAR"); z = book.bal(s, "safe", "SAR"); m = lk("acc", "state"); M = S.one("SELECT id FROM desk_moves WHERE state='wait'")["id"]
r2 = api.desk_do("take", {"id": M, "ok": True}); go(); check("67 50 riyals handed to the management: the safe's once they say they have them", r[0] == "ok" and r2["ok"] and book.bal(s, DS, "SAR") == ds - 50 and book.bal(s, "safe", "SAR") == z + 50 and same() is True, (r, r2, same()))

# ---- cancelling
n = [p_["code"] for p_ in s.q("SELECT code FROM pieces WHERE status='available' AND weight=21")][0]; x0 = {k: v for k, v in ((a["acct"], a["a"]) for a in s.q("SELECT acct||unit acct, ROUND(SUM(amt),2) a FROM bl GROUP BY acct, unit")) if v}
r = ph("sami", "sale", SALE(items=[{"code": n, "rz": 1}, {"scrap": {"name": "كسر", "weight": 2, "amount": 500000}}], price=22 * REF, name="خالد علي", phone="770000002", pays=[{"m": "cash", "cur": "USD", "amt": 1000}, {"m": "kur", "cur": "YER", "amt": 500000}], credit=True, days=3)); go(); VN = r[1]["number"]
r = ph("ali", "bk_debt_pay", {"no": VN, "pays": [{"m": "cash", "cur": "YER", "amt": 100000}]}); go(); r = api.void_invoice(VN, "رجع العميل"); go()
x1 = {k: v for k, v in ((a["acct"], a["a"]) for a in s.q("SELECT acct||unit acct, ROUND(SUM(amt),2) a FROM bl GROUP BY acct, unit")) if v}; df = {k: round(x1.get(k, 0) - x0.get(k, 0), 2) for k in set(x0) | set(x1) if abs(x1.get(k, 0) - x0.get(k, 0)) > .01}
check("68 cancelled: dollars, الكريمي, scrap, cuttings and debt all back; what he had paid on it is his", r["ok"] and df == {DA + "YER": 100000, "deb:" + VN + "YER": -100000} and s.piece(n)["status"] == "available" and s.piece(n)["weight"] == S.piece(n)["weight"] == 21 and same() is True, (r, df, same()))
r = bk("deb_back", {"no": VN}); check("69 and moves to his balance", r["ok"] and book.customer(s, "770000002")["bal"] == {"YER": 100000} and ledger.owed(s, "770000002") == 0, (r, ledger.owed(s, "770000002")))
sc, d0 = book.bal(s, "scrap", "g21"), book.bal(s, DA); r = api.void_invoice(BUYN, "خطأ"); go(); check("70 a purchase too", r["ok"] and book.bal(s, "scrap", "g21") == sc - 10 and book.bal(s, DA) == d0 + 2900000 and s.invoice(BUYN)["status"] == S.invoice(BUYN)["status"] == "void" and same() is True, (r, same()))

# ---- the same press twice, two at once
n = [p_["code"] for p_ in s.q("SELECT code FROM pieces WHERE status='available' AND weight=22")][0]; k = uuid.uuid4().hex; R = []; T = [threading.Thread(target=lambda: R.append(ph("sami", "sale", SALE(items=[{"code": n}], price=22 * REF, pays=[{"m": "cash", "cur": "YER", "amt": 22 * REF}]), k))) for _ in range(6)]; d0 = book.bal(S, DS); [t.start() for t in T]; [t.join() for t in T]
check("71 «دفع» pressed six times: one invoice, one amount", len({json.dumps(x, ensure_ascii=False) for x in R}) == 1 and book.bal(S, DS) == d0 + 22 * REF, R)
k = uuid.uuid4().hex; R = []; T = [threading.Thread(target=lambda: R.append(ph("ali", "bk_exp", {"cat": "ضيافة", "pays": [{"m": "cash", "cur": "YER", "amt": 5000}]}, k))) for _ in range(5)]; d0 = book.bal(S, DA); [t.start() for t in T]; [t.join() for t in T]; check("72 an expense sent again by a cut line: once", book.bal(S, DA) == d0 - 5000, R)
n = [p_["code"] for p_ in s.q("SELECT code FROM pieces WHERE status='available' AND weight=23")][0]; R = []; T = [threading.Thread(target=lambda u=u: R.append(ph(u, "sale", SALE(items=[{"code": n}], price=23 * REF, pays=[{"m": "cash", "cur": "YER", "amt": 23 * REF}]))[0])) for u in ("sami", "ali")]; [t.start() for t in T]; [t.join() for t in T]
check("73 the same piece by two sellers in one moment: one of them sells it", sorted(R) == ["no", "ok"], R); go(); check("73b the books agree", same() is True, same())
h = book.bal(s, "safe"); R = []; T = [threading.Thread(target=lambda: R.append(bk("exp", {"cat": "إيجار", "pays": [{"m": "cash", "cur": "YER", "amt": h * .6, "src": "safe"}]})["ok"])) for _ in range(2)]; [t.start() for t in T]; [t.join() for t in T]; check("74 two payments that the safe can't both bear: one passes", sorted(R) == [False, True] and book.bal(s, "safe") >= 0, R)

# ---- the laptop's own drawer
SH = "d:" + ops.current_shift(s, o)["id"]; d0 = book.curs(s, SH); n = [p_["code"] for p_ in s.q("SELECT code FROM pieces WHERE status='available' AND weight=24")][0]
r = api.create_sale({"items": [{"code": n}], "price": 24 * 320000, "pays": [{"m": "cash", "cur": "SAR", "amt": 10000}, {"m": "cash", "cur": "YER", "amt": 3480000}], "customer_name": "من اللابتوب"}); go(); x = book.curs(s, SH); i = S.q("SELECT total FROM invoices WHERE customer_name='من اللابتوب'")
check("76 sold on the laptop: its drawer, and the site has the same total", r["ok"] and x["SAR"] - d0["SAR"] == 10000 and x["YER"] - d0["YER"] == 3480000 and [y["total"] for y in i] == [7680000] and same() is True, (r, i, same()))
check("77 no reference price anywhere: no report compares with it (1 Jan 2027)", "gap" not in dir(book))

# ---- a customer's gold kept with us, and what was there before the book
def gcust(t, p="770000777"): return book.customer(t, p)
r = ph("ali", "bk_cust_in", {"name": "مسعود", "phone": "770000777", "pays": [{"m": "cash", "cur": "YER", "amt": 100000}], "g": 12.5, "what": "أسورة"}); go(); c = gcust(s)
sc = book.bal(s, "scrap", "g21")
check("G1 gold and money left together: each by itself, the gold in trust and not in the scrap", r[0] == "ok" and c["gold"] == 12.5 and c["bal"] == {"YER": 100000} and book.bal(s, "amn", "g21") == 12.5 and same() is True, (r, c, same()))
v = book.paper_of(s, r[1]["number"]); check("G2 its paper says the grams", "12.5 جم" in v["big"] and "100,000" in v["big"] and v["title"] == "سند إيداع", v); import ledger as _l, invoice_render as _ir
r = ph("ali", "bk_cust_in", {"name": "مسعود", "phone": "770000777", "pays": [], "g": 2}); go(); check("G3 gold alone", r[0] == "ok" and gcust(S)["gold"] == 14.5 and same() is True, r)
r = ph("ali", "bk_cust_out", {"phone": "770000777", "pays": [], "g": 1}); check("G4 giving it back is the management's", r[0] == "no")
r = bk("cust_out", {"phone": "770000777", "pays": [], "g": 15}); check("G5 never more than he has", not r["ok"] and "14.5" in r["error"], r)
r = bk("cust_out", {"phone": "770000777", "pays": [], "g": 4.5}); go(); check("G6 4.5 g given back", r["ok"] and gcust(S)["gold"] == 10 and book.bal(s, "amn", "g21") == 10 and same() is True, (r, same())); GO_ = r["data"]["id"]
check("G6b it isn't in the book of payments", not [x for x in book.outs(s, "2000", "2999")["rows"] if x["id"] == GO_])
uid_ = s.one("SELECT id FROM users WHERE role='owner'")["id"]; br_ = s.branches()[0]["id"]; gp_ = [s.add_piece(uid_, "خاتم", 21, 8, "gram", 0, br_, title="خاتم ذهبه %d" % i, origin="خليجي")["code"] for i in range(3)]; go()
bp = s.current_prices()["k21_buy"]; ref_ = s.current_prices()["k21_sell"]
def gsale(w, code, who="مسعود", p="770000777", pay=None): return ph("ali", "sale", {"name": who, "phone": p, "items": [{"code": code}], "price": 8 * ref_, "trade": [{"karat": 21, "weight": w, "note": "من رصيده"}], "pays": [{"m": "cash", "cur": "YER", "amt": pay if pay is not None else 8 * ref_ - round(w * bp)}]})
r = gsale(11, gp_[0], pay=1); check("G7 more than his gold: refused, nothing saved", r[0] == "no" and gcust(S)["gold"] == 10, r)
r = gsale(2, gp_[0], "غيره", "770000778"); check("G8 another customer has none", r[0] == "no", r)
sc = book.bal(s, "scrap", "g21"); r = gsale(8, gp_[0]); go(); j = s.invoice(r[1]["number"]) if r[0] == "ok" else {}
check("G9 8 g of his pay for most of a ring: out of his balance and the trust, into our scrap, the rest in money", r[0] == "ok" and gcust(s)["gold"] == 2 and book.bal(s, "amn", "g21") == 2 and book.bal(s, "scrap", "g21") == sc + 8 and j["total"] == 8 * ref_ - 8 * bp and same() is True, (r, gcust(s)["gold"], same()))
check("G9b his paper calls it his balance, on both books", [t["note"] for t in s.invoice(r[1]["number"])["trade_ins"]] == [t["note"] for t in S.invoice(r[1]["number"])["trade_ins"]] == ["من رصيده"] and len(_ir.render(s.invoice(r[1]["number"]))) >= 1)
r2 = api.void_invoice(r[1]["number"], "رجع العميل"); go(); check("G10 cancelled: his grams are his again", r2["ok"] and gcust(s)["gold"] == 10 and book.bal(s, "amn", "g21") == 10 and book.bal(s, "scrap", "g21") == sc and same() is True, (r2, gcust(s)["gold"], same()))
sf, dr = book.curs(s, "safe"), book.bal(s, "scrap", "g21"); r = ph("ali", "bk_old", {"name": "قديم", "phone": "770000779", "g": 30}); check("G11 what was before the book is the management's to write", r[0] == "no")
r = bk("old", {"name": "قديم", "phone": "770000779", "g": 30, "money": {"YER": 700000, "USD": 200}, "owe": 900000, "days": 10}); go(); c = gcust(s, "770000779")
check("G12 written as it was: gold, money, a debt; no safe, no drawer, no scrap moves", r["ok"] and c["gold"] == 30 and c["bal"] == {"YER": 700000, "USD": 200} and c["owed"] == 900000 and book.curs(s, "safe") == sf and book.bal(s, "scrap", "g21") == dr and same() is True, (r, c, same()))
check("G13 the same debt in the customers' ledger of both books, once", ledger.owed(s, "770000779") == ledger.owed(S, "770000779") == 900000)
NO_ = c["debts"][0]["no"]; r = ph("ali", "bk_debt_pay", {"no": NO_, "pays": [{"m": "cash", "cur": "YER", "amt": 400000}]}); go(); check("G14 paid like any other", r[0] == "ok" and gcust(s, "770000779")["owed"] == 500000 and ledger.owed(s, "770000779") == 500000, r)
r = ph("ali", "bk_pledge", {"no": NO_, "what": "سلسلة", "g": 6}); go(); check("G15 and a pledge can stand on it", r[0] == "ok" and gcust(s, "770000779")["pledges"][0]["g"] == 6, r)
O_ = book.look(s, uid_, "olds", {}); r = bk("rev", {"id": next(x["id"] for x in O_ if x["owe"]), "why": "خطأ"}); check("G16 a debt something was paid on isn't turned round", not r["ok"] and "سداد" in r["error"], r)
r = bk("rev", {"id": next(x["id"] for x in O_ if x["gold"]), "why": "مكتوب مرتين"}); go(); check("G17 a balance written by mistake is", r["ok"] and gcust(s, "770000779")["gold"] == 0 and not gcust(s, "770000779")["bal"] and same() is True, (r, same()))
r = bk("old", {"name": "ثالث", "phone": "770000780", "owe": 50000}); go(); r3 = bk("rev", {"id": r["data"]["id"], "why": "خطأ"}); go(); check("G18 a debt alone, put right, leaves nothing", r["ok"] and r3["ok"] and ledger.owed(s, "770000780") == ledger.owed(S, "770000780") == 0 and not gcust(s, "770000780")["debts"] and same() is True, (r, r3, same()))
sc = book.bal(s, "scrap", "g21"); r = bk("ext_new", {"shop": E1, "dir": "in", "what": "scrap", "g": 9, "old": True}); go(); check("G19 an outside shop's scrap from before: owed, and not added to the scrap again", r["ok"] and book.bal(s, "scrap", "g21") == sc and same() is True, (r, same()))
r = bk("match", {"rows": [{"a": "amn", "u": "g21", "got": book.bal(s, "amn", "g21")}]}); go(); check("G20 the gold in trust is weighed with the rest", r["ok"] and r["data"]["bad"] == 0, r)
import book_sheet as _bs; x = _bs.doc(s, uid_, "bk_cust", {"id": "770000777"}); check("G21 his statement ends with his gold", x["rows"] and any("ذهب" in a[0] for a in x["sum"]), x.get("sum"))

# ---- the closing
T_ = book.types(S, sid=DS[2:]); i = S.q("SELECT ii.origin, ii.weight, ii.line_total, p.origin po FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id LEFT JOIN pieces p ON p.id=ii.piece_id WHERE i.desk=? AND i.status='ok' AND i.kind='sale' AND COALESCE(ii.outside,0)=0", (DS[2:],))
g_ = sum(x["weight"] for x in i); v_ = sum(x["line_total"] for x in i); check("78 his sales by the gold's kind, with the average gram", T_["sale"][-1]["g"] == round(g_, 3) and T_["sale"][-1]["v"] == v_ and T_["sale"][-1]["avg"] == round(v_ / g_) and sum(x["g"] for x in T_["sale"][:-1]) == T_["sale"][-1]["g"] and book.types(s, sid=DS[2:]) == T_, (T_, book.types(s, sid=DS[2:])))
e = book.curs(S, DS); r = ph("sami", "hand", {"cash": {"YER": e["YER"] - 5000, "SAR": e["SAR"], "USD": e["USD"]}, "note": "ناقص"}); go()
check("79 he counts first, then sees what it should have been", r[0] == "ok" and r[1]["bk"]["expected"] == e and r[1]["bk"]["counted"]["YER"] == e["YER"] - 5000, r)
z = book.curs(s, "safe"); check("80 handing over moves nothing into the safe yet", book.curs(s, DS) == e)
r = api.desk_do("approve", {"id": DS[2:], "got": {"YER": e["YER"] - 5000, "SAR": e["SAR"], "USD": e["USD"]}, "why": "فكة ناقصة"}); go(); y = book.curs(s, "safe")
check("81 the management counts and accepts: now it is the safe's, each currency as it is; what is missing stays written by name and reason", r["ok"] and {c: round(y[c] - z[c], 2) for c in book.CUR} == {"YER": e["YER"] - 5000, "SAR": e["SAR"], "USD": e["USD"]} and not any(book.curs(s, DS).values()) and book.bal(s, "diff:" + U["sami"]) == 5000 and [x["why"] for x in book.shorts(s, *[core.now()[:10]] * 2)] == ["فكة ناقصة"] and same() is True, (r, same()))
e = book.curs(S, DA); ph("ali", "hand", {"cash": e}); r = api.desk_do("approve", {"id": DA[2:], "got": e}); go(); check("82 his advance is closed by it", r["ok"] and book.bal(s, "adv:" + U["ali"]) == 0 and same() is True, (r, book.bal(s, "adv:" + U["ali"])))
e = book.curs(s, SH); r = api.shift_close(dict(e, USD=e["USD"] + 10), "", "123456"); check("83 a difference without a reason isn't accepted", not r["ok"] and "السبب" in r["error"], r); r = api.shift_close(e, "", "123456"); check("84 the laptop's drawer", r["ok"] and not any(book.curs(s, SH).values()), r)
r = bk("match", {"rows": [{"a": "safe", "u": "YER", "got": book.bal(s, "safe") - 1000, "why": "مصروف لم يُكتب", "who": "المحاسب"}, {"a": "scrap", "u": "g21", "got": book.bal(s, "scrap", "g21")}, {"a": "kur", "u": "YER", "got": book.bal(s, "kur")}]}); go()
check("85 what is really there against the book: the difference stays to be seen", r["ok"] and r["data"]["bad"] == 1 and len(book.shorts(s, *[core.now()[:10]] * 2)) == 2 and same() is True, (r, same()))

# ---- nothing is ever removed; the copy comes back whole
s.mode = "live"; book.ensure(s); bad = []
for t in ("bk", "bl", "invoices", "invoice_items", "vouchers", "debts", "shifts", "supplier_tx"):
    for sql in ("DELETE FROM %s" % t,) + (("UPDATE %s SET rowid=rowid" % t,) if t in ("bk", "bl") else ()):
        try: s.db.execute(sql); bad.append(sql)
        except Exception: pass
s.db.rollback(); s.mode = "demo"; check("86 the database itself refuses to lose a line, whoever asks", not [x for x in bad if "invoices" != x.split()[-1]], bad)
import sqlite3; f = s.backup(); c = sqlite3.connect(f); a = c.execute("SELECT COUNT(*), ROUND(SUM(amt),2) FROM bl").fetchone(); check("87 the backup holds the book whole", a == tuple(s.one("SELECT COUNT(*) n, ROUND(SUM(amt),2) a FROM bl").values()) and c.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
L = s.q("SELECT b.id, b.kind FROM bk b WHERE kind IN ('move','mv','open','acc','match') AND ABS((SELECT COALESCE(SUM(amt),0) FROM bl WHERE op=b.id AND unit='YER' AND acct NOT LIKE 'adv:%'))>.01"); check("88 what moves between our own places adds up to nothing", not L, L)
# ---- the closing book
L_ = book.closes(s, *[core.now()[:10]] * 2); x = next(y for y in L_ if y["id"] == DS[2:])
check("the closing book: a line for each drawer received, with what it had and who took it", x["name"] == "سامي" and x["got"]["YER"] == x["exp"]["YER"] + x["diff"].get("YER", 0) and x["by"] and x["sale"] == book.types(s, sid=DS[2:])["sale"][-1] and len(L_) == s.one("SELECT COUNT(*) n FROM bk WHERE kind='acc'")["n"], L_)
import book_sheet; d_ = api._doc("bk_closes", {}); check("and on paper", d_["title"] == "دفتر الإغلاق" and len(d_["rows"]) >= len(L_), d_)
import sheet; from PIL import ImageChops
SZ = []; T0 = sheet._Sheet.text
def spy(self, s_, x0, x1, y0, y1, mm, *a, **k):
    if y1 - y0 < 7.5 and y1 - y0 > 7 and y0 > 45: SZ.append((round(mm, 2), sheet._wide(s_, mm) <= x1 - x0, str(s_)))
    return T0(self, s_, x0, x1, y0, y1, mm, *a, **k)
sheet._Sheet.text = spy; big = dict(d_, rows=[["22:20", "أبو سالم (صاحب المحل)", 12, 123456789, "ر.ي", 1000000, 88975000, 88970000, -5000, "عمار (المحاسب العام)", "ناقص على البائع"]] * 8); sheet.pages(big); sheet._Sheet.text = T0
body = [z for z in SZ if z[2].strip() and " من " not in z[2]]; check("long names on paper: one size for the whole table, and every word fits its column", len({z[0] for z in body}) == 1 and all(z[1] for z in body) and body[0][0] >= 2.5, body[:12])
import label_print; neg = label_print._line("\u22125,000", sheet.AR, sheet.LAT, 60); pos = label_print._line("5,000", sheet.AR, sheet.LAT, 60); w_ = neg.width - pos.width
check("the minus stands on the number's left", w_ > 5 and not ImageChops.difference(neg.crop((neg.width - pos.width, neg.height - pos.height, neg.width, neg.height)).convert("L"), pos.convert("L")).point(lambda v: 255 if v > 90 else 0).getbbox(), (neg.size, pos.size))
print("SUMMARY %d / %d" % (OK, N)); os._exit(0 if OK == N else 1)
