"""2 Jan 2027, his second list: each piece with its own amount, a pledge in the same press as a credit sale, customers written down by themselves, outside accounts that lend and borrow money and gold,
the two accounts below zero, kept pieces of anybody, no salaries, a safe that doesn't shut by itself. On the laptop, from a phone, and the same sums in both books."""
import os, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import book, core, desk, holdings as H, pos_sync, sync_client, uuid
from pos_harness import make_app
from till_ui_help import free
from web import Server, LIMITS
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:700],)), flush=True)


for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(False); s = app.store; app._sync = None; sync_client.configure(s, "http://127.0.0.1:%d" % PORT, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
s._quiet = S._quiet = True; api.login("owner", "123456"); s.create_user("sami", "سامي", "seller", "123456", br); sami = s.one("SELECT id FROM users WHERE username='sami'")["id"]
P = [s.add_piece(o, "خاتم", 21, w, "gram", 0, br, title="خاتم %d" % i, origin="خليجي")["code"] for i, w in enumerate((5, 10, 4, 6, 8, 3, 7))]


def go(n=4):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


assert api.desk_do("on")["ok"]; go(6)
assert api.book_do("golive", {"price": 300000, "buy": 290000, "usd": 1600, "sar": 420, "open": {"safe:YER": 1000000, "scrap:g21": 40}})["ok"]; assert api.shift_open({"YER": 0})["ok"]; go()
act = lambda m, **d: api.book_do(m, d)
look = lambda m, **d: api.list_book(m, d)
cash = lambda v, src="": [{"m": "cash", "cur": "YER", "amt": v, **({"src": src} if src else {})}]


def sell(items, pays, **d):
    return api.create_sale(dict({"items": items, "price": None, "pays": pays, "change": [], "bal": [], "customer_name": "أحمد", "customer_phone": "771000001", "phone": "771000001"}, **d))


# ---- each piece by its own amount
r = sell([{"code": P[0], "price": 1600000}, {"code": P[1], "price": 2900000}], cash(4500000))
L = {x["code"]: x["line_total"] for x in s.q("SELECT p.code, ii.line_total FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id")}
check("1 every piece keeps the amount written for it, never shared out", r["ok"] and L[P[0]] == 1600000 and L[P[1]] == 2900000 and r["data"]["total"] == 4500000, (r, L))
r = sell([{"code": P[2], "price": 12000000}, {"code": P[3]}], cash(12000000)); check("2 one without an amount: refused", not r["ok"] and "قيمة كل قطعة" in r["error"], r)
r = sell([{"code": P[2], "price": 12000000}, {"code": P[3], "price": 1800000}], cash(13800000)); check("3 an extra zero on one piece is seen, even beside a right one", not r["ok"] and "راجع" in r["error"], r)
# ---- a pledge with the credit sale
r = sell([{"code": P[2], "price": 1200000}], cash(200000), credit=True, days=10, pledge={"what": "أسورة", "g": 9, "days": 0}); pl = book.pledges(s)
check("4 credit with a pledge in one press", r["ok"] and r["data"]["pledge"].startswith("RH") and len(pl) == 1 and pl[0]["left"] == 1000000 and pl[0]["g"] == 9, (r, pl))
r = sell([{"code": P[3], "price": 1800000}], cash(1800000), pledge={"what": "أسورة", "g": 9}); check("5 no pledge where there is no debt, and nothing is saved", not r["ok"] and s.piece(P[3])["status"] == "available", r)
r = sell([{"code": P[3], "price": 1800000}], cash(800000), credit=True, pledge={"what": "", "g": 0}); check("6 a pledge with no words or weight: refused whole", not r["ok"] and s.piece(P[3])["status"] == "available" and len(book.pledges(s)) == 1, r)
r = sell([{"code": P[3], "price": 1800000}], cash(800000), credit=True); check("7 and it is never asked for", r["ok"] and not r["data"]["pledge"], r); go()
check("8 the site has the same pledge", [x["g"] for x in book.pledges(S)] == [9.0])
# ---- a customer by himself
r = act("cust_new", name="علي ناصر", phone="772000002"); go(); check("9 a customer is written down, and shows with nothing on him, in both books", r["ok"] and any(x["phone"] == "772000002" for x in book.customers(s)) and any(x["phone"] == "772000002" for x in book.customers(S)), r)
r = act("cust_new", name="غيره", phone="772000002"); check("10 the same phone again: whose it is", not r["ok"] and "علي ناصر" in r["error"], r)
check("11 he is in the accounts' book too", any(x["name"] == "علي ناصر" for x in H.accounts(s, "cust")))
# ---- outside accounts
mo = act("party", t="oth", name="محمد الصلوي")["data"]["id"]; A = "oth:" + mo
H._OPEN.clear(); safe = book.bal(s, "safe"); d = "d:" + s.one("SELECT id FROM shifts WHERE desk IS NULL AND closed_at IS NULL")["id"]
r = act("oth", id=mo, way="in", pays=cash(3000000, "safe"), g=50, note="سلفة"); check("12 he lends us money and gold: the safe and the scrap have it, and it is his", r["ok"] and r["data"]["number"].startswith("RC") and book.bal(s, "safe") == safe + 3000000 and book.bal(s, "scrap", "g21") == 90 and book.units(s, A) == {"YER": -3000000, "g21": -50}, (r, book.units(s, A)))
r = act("oth", id=mo, way="out", pays=cash(1000000, "safe"), g=20); check("13 part of it paid back", r["ok"] and r["data"]["number"].startswith("PY") and book.units(s, A) == {"YER": -2000000, "g21": -30}, r)
r = act("oth", id=mo, way="out", pays=[], g=500); check("14 gold we haven't got doesn't leave", not r["ok"] and "الكسر" in r["error"], r)
k2 = act("party", t="oth", name="صالح")["data"]["id"]; r = act("oth", id=k2, way="old", money={"YER": 700000}, g=0, on="him"); check("15 what was on somebody from before, with no place moving", r["ok"] and book.units(s, "oth:" + k2) == {"YER": 700000} and book.bal(s, "safe") == safe + 2000000, r)
r = act("exp", cat="إيجار", pays=cash(9000000, "safe"), note=""); check("16 cash that isn't there: refused, and he is told what else he can choose", not r["ok"] and "حساب خارجي" in r["error"], r)
src = {x[0]: x[1] for x in look("start")["data"]["srcs"]}; check("17 the lender is among the places money can come from", src.get(A) == "سلفة من محمد الصلوي", src)
r = act("exp", cat="إيجار", pays=cash(9000000, A), note=""); check("18 he pays it for us: owed to him at once, the safe as it was", r["ok"] and book.bal(s, A) == -11000000 and book.bal(s, "safe") == safe + 2000000, r)
x = H.account(s, "oth", mo); check("19 his statement has that one too, and ends at his balance", len(x["rows"]) == 3 and x["bal"] == {"YER": -11000000, "g21": -30} and x["rows"][-1]["run"]["YER"] == -11000000, x)
rv = next(q["id"] for q in x["rows"] if q["say"] == "مصروف"); r = act("rev", id=rv, why="خطأ"); check("20 put right: both go back", r["ok"] and book.bal(s, A) == -2000000, r)
r = act("oth", id=mo, way="in", pays=cash(5, A)); check("21 nobody is paid out of himself", not r["ok"], r)
# ---- the two accounts below zero
r = act("exp", cat="نقل", pays=[{"m": "kur", "cur": "YER", "amt": 400000}], note=""); check("22 a transfer with nothing in the account goes through", r["ok"] and book.bal(s, "kur") == -400000, r)
r = act("move", a="srf", b="safe", cur="SAR", amt=2000) if not H.door(s, o, {"pw": "123456"}) else api.book_do("move", {"a": "srf", "b": "safe", "cur": "SAR", "amt": 2000}); check("23 and from the other one, in riyals", r["ok"] and book.bal(s, "srf", "SAR") == -2000, r)
z = H.summary(s)["sum"]; sd = H.sides(s); tot = lambda L: {u: round(sum(float(q.get(u) or 0) for g in L for q in g["rows"]), 2) for u in ("g",) + book.CUR}
check("24 what is below zero there is on us", z["owe"]["SAR"] == 2000 and any(g["k"] == "low" and g["rows"] for g in sd["owe"]), z)
check("25 the lists add up to the totals", all(abs(tot(sd[k])[u] - z[k][u]) < .01 for k in ("ours", "owe", "kept") for u in z["net"]), (tot(sd["ours"]), tot(sd["owe"]), z))
check("26 here + ours − on us − kept = the shop's", all(abs(z["have"][u] + z["ours"][u] - z["owe"][u] - z["kept"][u] - z["net"][u]) < .01 for u in z["net"]), z)
# ---- kept pieces of anybody
sp = act("party", t="sup", name="مورد صنعاء")["data"]["id"]; r = act("am_in", t="sup", pid=sp, title="عقد", g=20); c = r["data"]["label"]; go()
check("27 a supplier's piece in trust, in both books, under his name", r["ok"] and s.piece(c)["am_who"] == S.piece(c)["am_who"] == "مورد صنعاء" and not any(x["name"] == "مورد صنعاء" for x in book.customers(s)), r)
r = act("am_in", t="oth", pid="nobody", title="عقد", g=20); check("28 nobody's: refused", not r["ok"], r)
r = sell([{"code": c, "price": 6000000}], cash(6000000), am_ok=[c]); check("29 sold by mistake or not: a replacement is owed to him, on his account", r["ok"] and H.account(s, "sup", sp)["bal"] == {"g21": -20} and next(x for x in H.accounts(s, "sup") if x["id"] == sp)["bal"] == {"g21": -20} and not any(x["id"] == sp for x in H.accounts(s, "cust")), (r, H.account(s, "sup", sp)["bal"]))
r = act("am_sub", id=H.ams(s)[0]["id"], code=P[4]); check("30 the replacement is his", r["ok"] and s.piece(P[4])["am_who"] == "مورد صنعاء", r); r = act("am_out", id=H.ams(s)[0]["id"]); check("31 and he takes it", r["ok"] and H.ams(s)[0]["st"] == "out", r)
# ---- what the employees take, no salaries
r = act("exp", cat="راتب موظف", emp=sami, pays=cash(1000, "safe")); check("32 no salaries here", not r["ok"] and "راتب موظف" not in look("start")["data"]["cats"], r)
r = act("exp", cat="سحب موظف", emp=sami, pays=cash(50000, "safe")); check("33 what he takes is written on him", r["ok"] and book.bal(s, "emp:" + sami) == 50000 and look("emps")["data"]["tot"] == 400000, (r, look("emps")["data"]["tot"]))
# ---- the safe doesn't shut by itself
real = time.time; time.time = lambda: real() + 8 * 3600
try: check("34 hours later it is still open", H.is_open(s, o) and look("safe")["ok"])
finally: time.time = real
api.logout(); api.login("owner", "123456"); check("35 signing out shuts it", not look("safe")["ok"]); H._OPEN[(s.path, o)] = 1
# ---- a phone: prices, pledge, an account
go()
def press(m, **d): return desk.act(site, sami, m, d, uuid.uuid4().hex)
try:
    press("open", cash={"YER": 0}); r = press("sale", items=[{"code": P[5], "price": 950000}, {"code": P[6], "price": 2000000}], pays=cash(950000), credit=True, name="سعيد", phone="773000003", pledge={"what": "سلسلة", "g": 7, "days": 5}, change=[], bal=[], trade=[])
except Exception as e: r = {"err": repr(e)}
go(6); ln = {x["code"]: x["line_total"] for x in s.q("SELECT p.code, ii.line_total FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id")}
check("36 from a phone: two amounts and the pledge", str(r.get("pledge") or "").startswith("RH") and len(book.pledges(S)) == 2, r)
check("37 and the laptop wrote the same", ln.get(P[5]) == 950000 and ln.get(P[6]) == 2000000 and sorted((x["vno"], x["g"]) for x in book.pledges(s)) == sorted((x["vno"], x["g"]) for x in book.pledges(S)), (ln, book.pledges(s)))
B = lambda q: {(x["acct"], x["unit"]): round(x["a"], 2) for x in q.q("SELECT acct, unit, SUM(amt) a FROM bl GROUP BY acct, unit HAVING ABS(SUM(amt))>.004")}
check("38 every balance is the same in both books", B(s) == B(S), set(B(s).items()) ^ set(B(S).items()))
import io, sheet
for k, q in (("bk_acct", {"t": "oth", "id": mo}), ("bk_sides", {}), ("bk_emprep", {}), ("bk_outs", {})):
    r = api.sheet_view(k, q); check("39 on paper: " + k, r["ok"] and r["data"]["n"] >= 1, r if not r["ok"] else "")
for v in [x["d"] for x in s.q("SELECT d FROM bk WHERE kind IN ('oth_in','oth_out')")]:
    import json; check("40 its paper", book.paper_of(s, json.loads(v)["vno"]), v)
print("%d/%d passed" % (OK, N)); site.server.stop() if hasattr(site.server, "stop") else None; os._exit(0 if OK == N else 1)
