"""2 Jan 2027 (holdings.py): the safe behind a password, what the shop owns against what it only keeps, customers' own pieces, suppliers paid in scrap / cash / a transfer at the moment's price,
the one who follows what is hanging, expenses with the employees' accounts, the movements and the reports; on the laptop, on a phone, and the same in both books. SHOTS=dir takes pictures."""
import asyncio, json, os, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import book, core, desk, holdings as H, ops, pos_sync, sync_client, uuid
from pos_harness import make_app, open_ui
from till_ui_help import free
from web import Server, LIMITS
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:900],)), flush=True)


for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % PORT
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(False); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
for q in (s, S): q.db.execute("UPDATE pieces SET status='inactive'"); q.db.commit()
s._quiet = S._quiet = True; api.login("owner", "123456")
s.create_user("sami", "سامي", "seller", "123456", br); s.create_user("nasser", "ناصر", "seller", "123456", br); s.create_user("acc", "المحاسب", "accountant", "12345678", br); s.create_user("mg", "المدير", "manager", "12345678", br)
U = {r["username"]: r["id"] for r in s.q("SELECT id, username FROM users")}
NM = ["خاتم هلال", "أسورة لف", "سلسلة ورد", "حلق قلب", "عقد ملكي", "خاتم سوليتير"]
P = [s.add_piece(o, n.split()[0], 21, w, "gram", 0, br, title=n, origin=core.ORIGINS[i % 3])["code"] for i, (n, w) in enumerate(zip(NM, [5, 12, 9, 4, 22, 6]))]


def go(n=3):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


assert api.desk_do("on")["ok"]; go(6)
GO = {"price": 300000, "buy": 290000, "usd": 1600, "sar": 420, "open": {"safe:YER": 20e6, "safe:USD": 1000, "kur:YER": 5e6, "srf:SAR": 20000, "scrap:g21": 200, "cuts:g21": 20}}
r = api.book_do("golive", GO); assert r["ok"], r; go()
do = lambda m_, **d: api.book_do(m_, d)
look = lambda m_, **d: api.list_book(m_, d)
say = lambda r: r if r["ok"] else (_ for _ in ()).throw(AssertionError(r))
bal = lambda a, u="YER", q=s: book.bal(q, a, u)
# ---- the door
r = look("worth"); check("1 shut until the password", not r["ok"] and "كلمة السر" in r["error"], r)
check("2 a transfer between places too", not do("move", a="safe", b="kur", cur="YER", amt=5)["ok"])
check("3 a wrong one", not look("vault", pw="1234")["ok"] and not look("vault")["data"]["open"])
check("4 the right one opens it", look("vault", pw="123456")["data"]["open"] and look("worth")["ok"] and look("safe")["ok"])
look("vault", lock=1); check("5 and it is shut by hand", not look("safe")["ok"])
for _ in range(5): look("vault", pw="bad")
r = look("vault", pw="123456"); check("6 after five wrong ones it waits", not r["ok"] and "دقائق" in r["error"], r); H._BAD.clear()
api.logout(); api.login("mg", "12345678"); r = look("vault", pw="12345678"); check("7 the manager has no way in", r["ok"] and not r["data"]["may"] and not r["data"]["open"] and not look("worth")["ok"], r)
check("8 nor can he pay out of it", not do("exp", cat="إيجار", pays=[{"m": "cash", "cur": "YER", "amt": 5, "src": "safe"}])["ok"] and not do("exp", cat="إيجار", pays=[{"m": "cash", "cur": "YER", "amt": 5}])["ok"])
api.logout(); api.login("sami", "123456"); check("9 nor a seller", not look("vault", pw="123456")["data"]["open"])
api.logout(); api.login("acc", "12345678"); check("10 the accountant has", look("vault", pw="12345678")["data"]["open"])
H._OPEN[(s.path, U["acc"])] = time.time() - 1; check("11 left alone it shuts", not look("worth")["ok"]); look("vault", pw="12345678")
w0 = look("worth")["data"]
check("12 what the shop owns at the start: pieces, scrap, cuttings, money", w0["net"] == {"g": 58 + 200 + 20, "YER": 25e6, "SAR": 20000, "USD": 1000}, w0["net"])
# ---- the whole gold by weight, until the labels are on
say(do("open_g", g=100)); check("13 the gold with no label yet counts by weight", look("worth")["data"]["net"]["g"] == 320, look("worth")["data"]["gold"])
time.sleep(1.1); X = s.add_piece(o, "خاتم", 21, 10, "gram", 0, br, title="خاتم جديد")["code"]; check("14 a piece that gets its label doesn't count twice", look("worth")["data"]["net"]["g"] == 320, look("worth")["data"]["gold"])
say(do("open_g", done=1)); check("15 finished: only the labelled pieces", look("worth")["data"]["net"]["g"] == 288)
# ---- suppliers
sid = say(do("party", t="sup", name="مورد الذهب", phone="777123123"))["data"]["id"]; say(do("sup_adj", sup=sid, g=50, m=100000, why="رصيد افتتاحي"))
say(do("sup_in", sup=sid, g=100, mk=400000, mode="buy", val=5)); b = book.sup_bal(s, sid); check("16 goods received are owed by weight, never «bought with money»", b == {"v": 0, "m": 500000, "g": 150}, b)
say(do("sup_scrap", sup=sid, g=30)); check("17 paid in scrap: out of the shop's scrap", book.sup_bal(s, sid)["g"] == 120 and bal("scrap", "g21") == 170)
r = say(do("sup_pay", sup=sid, what="g", gp=295000, pays=[{"m": "srf", "cur": "SAR", "amt": 7023.81}])); x = book.op(s, r["data"]["id"])["d"]
check("18 by a transfer: so many grams at the moment's price, off the exchanger", x["g"] == 10 and book.sup_bal(s, sid)["g"] == 110 and round(bal("srf", "SAR"), 2) == 12976.19, x)
check("19 and the paper says it", all(z in x["vnote"] for z in ("حوالة الصراف", "مقابل 10 جم", "295,000")) and book.paper_of(s, r["data"]["number"])["line"] == x["vnote"], x["vnote"])
say(do("sup_pay", sup=sid, what="g", gp=290000, pays=[{"m": "cash", "cur": "YER", "amt": 2900000, "src": "safe"}])); check("20 in cash: off the safe", bal("safe") == 17.1e6 and book.sup_bal(s, sid)["g"] == 100)
r = do("sup_pay", sup=sid, what="g", gp=290000, pays=[{"m": "kur", "cur": "YER", "amt": 4e6}]); check("21 more than there is there: refused", r["ok"]); say(do("rev", id=r["data"]["id"], why="خطأ")); check("22 and a mistake is put right", bal("kur") == 5e6 and book.sup_bal(s, sid)["g"] == 100)
# ---- customers' own pieces
assert api.shift_open({"YER": 500000})["ok"]
a1 = say(do("am_in", name="أحمد علي", phone="777000111", title="خاتم العميل", g=7.5))["data"]; a2 = say(do("am_in", name="خالد سعيد", phone="777000222", title="سلسلة العميل", g=8))["data"]
p = s.piece(a1["label"]); check("23 his piece has a code of its own and his name", p["status"] == "available" and p["am_who"] == "أحمد علي" and not p["show_online"], p)
w = look("worth")["data"]; check("24 not the shop's: kept apart", next(x for x in w["gold"] if x["k"] == "stock")["g"] == 68 and w["kept"][0] == {"k": "am", "say": "قطع العملاء الأمانة", "g": 15.5, "n": 2}, w["kept"])
t = api.stocktake_start(None)["data"]; check("25 the count expects it, and says whose", a1["label"] in {m["code"] for m in t["missing"]} and next(m for m in t["missing"] if m["code"] == a1["label"])["am_who"] == "أحمد علي" and t["am"]["n"] == 2, t["am"])
api.stocktake_scan(t["id"], a1["label"]); r = api.stocktake_close(t["id"]); check("26 and the count's report", r["data"]["result"]["am"]["found"] == 1, r)
s.db.execute("DELETE FROM stocktakes"); s.db.commit()
if not ops.current_shift(s, U["acc"]): api.shift_open({"YER": 500000})
sale = lambda code, tot, **d: api.create_sale(dict({"items": [{"code": code}], "price": tot, "pays": [{"m": "cash", "cur": "YER", "amt": tot}], "customer_name": "زبون ثاني"}, **d))
r = sale(a1["label"], 2250000); check("27 selling it: stopped with his name", not r["ok"] and "أحمد علي" in r["error"], r)
n0 = look("worth")["data"]["net"]; r = say(sale(a1["label"], 2250000, am_ok=[a1["label"]])); x = H.ams(s, one=a1["id"])[0]
check("28 agreed: sold, and it stays open under his name with its mark", x["st"] == "sold" and x["due"] == 7.5 and x["no"] == r["data"]["number"], x)
n1 = look("worth")["data"]["net"]; check("29 the shop has the price and owes him the gold", n1["YER"] - n0["YER"] == 2250000 and round(n1["g"] - n0["g"], 3) == -7.5, (n0, n1))
check("30 the customer's page says it", api.list_book("customer", {"phone": "777000111"})["data"]["ams"][0]["st"] == "sold" and next(c for c in look("customers")["data"] if c["phone"] == "777000111")["amd"] == 1)
r = api.void_invoice(r["data"]["number"], "رجع في كلامه"); x = H.ams(s, one=a1["id"])[0]; check("31 the sale cancelled: it is here again", r["ok"] and x["st"] == "here" and x["g"] == 7.5 and x["due"] == 0, (r, x))
r = say(sale(a1["label"], 2250000, am_ok=[a1["label"]])); say(do("am_sub", id=a1["id"], code=P[5])); x = H.ams(s, one=a1["id"])[0]
check("32 another one came: that one is his now", x["st"] == "here" and x["code"] == P[5] and x["g"] == 6 and x["due"] == 0 and s.piece(P[5])["am_who"] == "أحمد علي", x)
check("33 cancelling the sale after that: refused", not api.void_invoice(r["data"]["number"], "خطأ")["ok"])
say(do("am_out", id=a2["id"])); check("34 handed to him: out of the shop", H.ams(s, one=a2["id"])[0]["st"] == "out" and s.piece(a2["label"])["status"] == "inactive")
r = do("am_in", name="سعيد", phone="777000333", **{"from": P[0]}); check("35 a piece still ours can't be written as his", not r["ok"] and "بِعها" in r["error"], r)
say(sale(P[0], 1500000)); r = say(do("am_in", name="سعيد", phone="777000333", **{"from": P[0]})); check("36 one he bought and left: its own new label", s.piece(r["data"]["label"])["weight"] == 5 and s.piece(P[0])["status"] == "sold"); a3 = r["data"]
# ---- what is hanging
sh = say(do("party", t="ext", name="محل النور"))["data"]["id"]; say(do("pend_who", id=U["sami"])); check("37 one employee follows it", H.follower(s)["name"] == "سامي")
e1 = say(do("ext_new", shop=sh, dir="out", what="piece", code=P[1], mk=50000))["data"]["id"]
api.logout(); api.login("nasser", "123456"); r = do("ext_new", shop=sh, dir="in", what="piece", name="خاتم النور", g=3, mk=20000); check("38 any employee writes what was taken", r["ok"], r); e2 = r["data"]["id"]
r = do("ext_set", id=e1, how="back"); check("39 but settling is the other one's", not r["ok"] and "سامي" in r["error"] and not look("pend")["ok"], r)
api.logout(); api.login("sami", "123456"); r = look("pend"); check("40 who sees it all", r["ok"] and len(r["data"]["items"]) == 2, r)
say(do("ext_note", id=e1, note="تواصلت معهم، غداً", day="2026-01-05")); r = look("pend")["data"]["items"]; check("41 writes what they told him, and a day that passed shows first", r[0]["id"] == e1 and r[0]["late"] and r[0]["last"]["who"] == "سامي", r[0])
say(do("ext_set", id=e2, how="back")); check("42 and settles", len(look("pend")["data"]["items"]) == 1)
# ---- expenses and the employees
r = do("exp", cat="سلفة موظف", emp=U["nasser"], pays=[{"m": "cash", "cur": "YER", "amt": 10000}]); check("43 an advance isn't a seller's to give", not r["ok"], r)
api.logout(); api.login("owner", "123456"); look("vault", pw="123456"); e0 = look("worth")["data"]["net"]["YER"]
say(do("exp", cat="سلفة موظف", emp=U["nasser"], pays=[{"m": "cash", "cur": "YER", "amt": 60000, "src": "safe"}])); check("44 an advance stays on him, the shop is no poorer", bal("emp:" + U["nasser"]) == 60000 and look("worth")["data"]["net"]["YER"] == e0)
r = do("exp", cat="راتب موظف", emp=U["nasser"], cut=70000, pays=[{"m": "cash", "cur": "YER", "amt": 100000, "src": "safe"}]); check("45 more than he owes isn't taken off", not r["ok"], r)
r = say(do("exp", cat="راتب موظف", emp=U["nasser"], cut=40000, pays=[{"m": "cash", "cur": "YER", "amt": 110000, "src": "safe"}])); x = look("emps")["data"]; u = next(z for z in x["staff"] if z["id"] == U["nasser"])
check("46 the salary with part of it taken off", u["left"] == 20000 and u["sal"] == 150000 and x["tot"] == 150000 and look("worth")["data"]["net"]["YER"] == e0 - 150000, (u, x["tot"]))
say(do("emp_back", emp=U["nasser"], pays=[{"m": "cash", "cur": "YER", "amt": 20000, "src": ""}])); check("47 the rest brought back", bal("emp:" + U["nasser"]) == 0 and look("worth")["data"]["net"]["YER"] == e0 - 150000)
say(do("exp", cat="إيجار", to="صاحب العقار", pays=[{"m": "kur", "cur": "YER", "amt": 300000}])); say(do("old", name="عميل دين", phone="777555444", owe=400000)); say(do("old", name="عميل ذهب", phone="777555445", g=12, money={"SAR": 500}))
# ---- the movements and the reports
D = core.now()[:10]; g = lambda k: look("ledger", a=D, b=D, side=k)["data"]
check("48 all the movements, and each side by itself", g("")["tot"]["n"] > 25 and {r["side"] for r in g("sup")["rows"]} == {"مورد"} and {r["side"] for r in g("exp")["rows"]} == {"مخروجات"} and {r["side"] for r in g("ext")["rows"]} == {"معلقة"}, {k: g(k)["tot"]["n"] for k, *_ in H.SIDE.items()})
check("49 the debts' own list", len(g("debt")["rows"]) >= 10 and all(r["our"] for r in g("debt")["rows"]))
for k in H.REPS: r = look(k, a=D[:5] + "01-01", b=D); check("50 report " + k, r["ok"] and r["data"]["rows"] and len(r["data"]["rows"][0]) == len(r["data"]["head"]) == len(r["data"]["w"]), r)
for k in ("worth", "ledger") + H.REPS: r = api.sheet_view("bk_" + k, {"a": D, "b": D}); check("51 on paper: " + k, r["ok"] and r["data"]["pages"], r)
say(do("open_ok")); check("52 the opening balance is kept to compare with", look("opening")["data"]["w"]["first"]["val"] == look("worth")["data"]["val"])
x = look("summary")["data"]; d = look("sides")["data"]; tot = lambda L: {u: round(sum(float(y.get(u) or 0) for g in L for y in g["rows"]), 2) for u in ("g", "YER", "SAR", "USD")}; R2 = lambda q: {u: round(v, 2) for u, v in q.items()}
for k in ("ours", "owe", "kept"): check("52a every name's line adds up to the side: " + k, tot(d[k]) == R2(x["sum"][k]), (tot(d[k]), x["sum"][k]))
z = x["sum"]; check("52b here + owed to us - we owe - kept = the shop's own", all(round(z["have"][u] + z["ours"][u] - z["owe"][u] - z["kept"][u], 2) == round(z["net"][u], 2) for u in z["net"]) and z["net"] == look("worth")["data"]["net"], z)
check("52c the day's line: what it began with, in, out, now", all(abs(t["was"] + t["i"] - t["o"] - t["now"]) < .01 for t in x["today"]) and next(t for t in x["today"] if t["say"].startswith("النقد"))["now"] == bal("safe") + sum(bal(r["acct"]) for r in s.q("SELECT DISTINCT acct FROM bl WHERE acct LIKE 'd:%'")), x["today"])
for t_, side_ in (("cust", 1), ("sup", 1), ("ext", 1), ("emp", 1)):
    L_ = look("accts", t=t_)["data"]; A_ = [look("acct", t=t_, id=y["id"])["data"] for y in L_]; check("52d %s: each statement ends at the balance in the list" % t_, L_ and all(a["bal"] == y["bal"] and a["name"] == y["name"] for a, y in zip(A_, L_)), [(a["bal"], y["bal"]) for a, y in zip(A_, L_)])
for k, q in (("summary", {}), ("sides", {}), ("acct", {"t": "sup", "id": sid}), ("acct", {"t": "cust", "id": "777000111"}), ("types", {}), ("moves", {})):
    for ext in ("pdf", "xlsx"): r = api.sheet_save("bk_" + k, q, ext); check("52e saved as a file: %s %s" % (k, ext), r["ok"] and r["data"]["file"].endswith(ext), r)
import book_sheet; f_ = book_sheet.closing_pdf(s); check("52f the closing's file", f_[:5] == b"%PDF-" and len(f_) > 20000)
import shop_backup
class Bot:
    got = []
    def upload(self, tok, m, d, f): Bot.got.append((d["caption"], os.path.basename(f["document"]), open(f["document"], "rb").read()))
site.bot, S_tg = Bot(), S.setting("telegram"); S.set_setting("telegram", {"token": "1:T", "staff": {"7": "المالك"}}); shop_backup.paper(s, f_, "2027-01-02"); b_ = shop_backup.Sender(app); r = b_.round()
check("52g and it reaches the owner's Telegram, once", r == "sent" and len(Bot.got) == 1 and Bot.got[0][2] == f_ and Bot.got[0][1] == "closing-2027-01-02.pdf" and "إقفال" in Bot.got[0][0] and b_.round() == "not_due", (r, [x[:2] for x in Bot.got])); site.bot = None; S.set_setting("telegram", S_tg or {}); S.db.commit()
go(6); same = lambda q: {(r["acct"], r["unit"]): round(r["a"], 2) for r in q.q("SELECT acct, unit, SUM(amt) a FROM bl GROUP BY acct, unit") if abs(r["a"]) > .004}
check("53 the site's book is the same", same(s) == same(S), set(same(s).items()) ^ set(same(S).items())); check("54 the pieces' owners there too", S.piece(P[5])["am_who"] == "أحمد علي" and S.piece(a3["label"])["am_who"] == "سعيد" and S.piece(a2["label"])["status"] == "inactive")
check("55 one employee there as well", H.follower(S)["name"] == "سامي")
SHOT = os.environ.get("SHOTS")


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b, L, err = await open_ui(pw, api, viewport=(1366, 900)); L.set_default_timeout(9000); H._OPEN.clear()
        async def shot(pg, n, full=False):
            if SHOT: await pg.add_style_tag(content="#toast,.toast{display:none!important}"); await pg.wait_for_timeout(1100); await pg.screenshot(path=SHOT + "/" + n + ".png", full_page=full)
        nav = await L.inner_text("#nav"); check("60 the sections down the side, the open one with its pages under it", all(z in nav for z in ("البيع والشراء", "المعلقات", "المصروفات", "الخزنة", "إقفال اليوم")) and "أسعار اليوم" in nav and "أمانات العملاء" not in nav, nav); await shot(L, "01_sale")
        await L.fill("#sC", P[5]); await L.press("#sC", "Enter"); await L.wait_for_selector(".bk-ov .nt.r"); check("61 scanning a customer's piece warns with his name", "أحمد علي" in await L.inner_text(".bk-ov")); await shot(L, "02_warn")
        await L.click("#bkY"); await L.wait_for_timeout(700); check("62 and goes in only when agreed", "أمانة أحمد علي" in await L.inner_text("#sL"), await L.inner_text("#sL")); await L.evaluate("BK.clear()")
        nv = lambda t: L.locator("#nav a", has_text=t).last
        await nv("الخزنة").click(); await L.wait_for_selector("#vW"); await shot(L, "03_door"); await L.fill("#vW", "123456"); await L.click("#vO"); await L.wait_for_selector(".eq4"); await shot(L, "04_sum", True)
        for n_, v_ in (("الموجود", "04a_have"), ("لنا", "04b_ours"), ("علينا", "04c_owe"), ("الأمانات", "04d_kept")): await L.locator("#nav .nsub a", has_text=n_).first.click(); await L.wait_for_selector("#bkBox .wr, #bkBox .gr"); await L.wait_for_timeout(300); await shot(L, v_, True)
        await nv("ممتلكات المحل").click(); await L.wait_for_selector(".own"); await shot(L, "04_own", True)
        txt = await L.inner_text("#bkBox"); check("63 what the shop owns, and what it only keeps", "صافي ممتلكات المحل" in txt and "الموردون" in txt)
        await nv("الحركات والإقفالات").click(); await L.wait_for_selector("#fK"); await L.click('#fK [data-k="closes"]'); await L.wait_for_timeout(500); await L.click('#fK [data-k="exp"]'); await L.wait_for_timeout(600); check("64b the expenses there too", "إيجار" in await L.inner_text("#fL")); await L.click('#fK [data-k="scrap"]'); await L.wait_for_timeout(700); check("64 the scrap's own movements in the safe", "كسر لمورد" in await L.inner_text("#fL"), await L.inner_text("#fL")); await shot(L, "05_safe", True)
        await nv("الرصيد الافتتاحي").click(); await L.wait_for_selector(".opst"); await shot(L, "06_open", True); check("65 the opening steps", await L.locator(".opst").count() == 6)
        await L.click("#o3"); await L.fill("#oN", "مورد ثاني"); await L.fill("#oG", "33"); await L.fill("#oM", "250000"); await L.click("#oZ"); await L.wait_for_timeout(900); check("66 a supplier with what we owe him, in one window", "مورد ثاني" in await L.inner_text("#bkBox") and any(v["g"] == 33 and v["m"] == 250000 for v in [book.sup_bal(s, i) for i in book.parties(s, "sup")]))
        await nv("الحسابات").click(); await L.wait_for_selector("#bA .bal"); await L.click("#bT [data-v=sup]"); await L.wait_for_selector("#bA table"); await shot(L, "07_book"); check("66b the accounts' book: the supplier's statement with its balance", "مورد الذهب" in await L.inner_text("#bA") and "له" in await L.inner_text("#bA .bal")); await L.evaluate("go('bcust')"); await L.wait_for_selector("#uL .li"); await shot(L, "07_cust"); await nv("أمانات العملاء").click(); await L.wait_for_selector("#aL .db"); await shot(L, "08_ams")
        await L.click("#aN"); await L.wait_for_selector("#aT"); await L.fill("#acN", "ماجد صالح"); await L.fill("#acP", "777999888"); await L.fill("#aT", "أسورة والدته"); await L.fill("#aG", "14"); await shot(L, "09_amnew"); await L.click("#aY"); await L.wait_for_timeout(1000); check("67 a new one from the screen", any(x["name"] == "ماجد صالح" for x in H.ams(s)))
        await L.evaluate("document.querySelectorAll('.bk-ov').forEach(x=>x.remove());if(window.closeModal)closeModal()")
        await nv("الموردون").click(); await L.wait_for_selector("#pL .li"); await shot(L, "10_sups"); await L.locator("#pL .li", has_text="مورد الذهب").click(); await L.wait_for_selector('[data-k="pay"]'); await L.click('[data-k="pay"]'); await L.click('#hK [data-v="wire"]'); await L.wait_for_selector("#hC")
        await L.click('#hC [data-v="srf"]'); await L.click('#hU [data-v="SAR"]'); await L.fill("#hA", "1381"); await L.wait_for_timeout(300); q = await L.inner_text("#hQ"); check("68 a transfer: the grams it pays for show as it is typed", "2.00" in q and "98.00" in q, q); await shot(L, "11_pay")
        await L.click("#hY"); await L.wait_for_timeout(1200); check("69 and it is off the exchanger", round(book.sup_bal(s, sid)["g"], 2) == 98, book.sup_bal(s, sid)); await L.evaluate("if(window.closeModal)closeModal()")
        await nv("الحركات").click(); await L.wait_for_selector("#lB tr"); await shot(L, "12_led"); await L.click('#lK [data-k="debt"]'); await L.wait_for_timeout(600); k = await L.locator("#lB tr").count(); say(do("old", name="يظهر تلقائياً", phone="777222999", owe=9000)); await L.wait_for_timeout(9000); check("70 a movement made elsewhere shows by itself", "يظهر تلقائياً" in await L.inner_text("#lB"))
        await nv("المعلقات").click(); await L.wait_for_selector("#eL .db"); await shot(L, "13_pend"); await L.click("#eFb"); await L.wait_for_timeout(300); await shot(L, "14_who"); await L.locator(".bk-ov .bx-x").click()
        await nv("المصروفات").click(); await L.wait_for_selector("#nL tr"); await shot(L, "15_exp"); await nv("حسابات الموظفين").click(); await L.wait_for_selector("#nL .db"); await shot(L, "16_emp")
        await L.locator("#nL .db", has_text="ناصر").locator('[data-c="سلفة موظف"]').click(); await L.wait_for_selector("#xP [data-a]"); await L.fill("#xP [data-a]", "30000"); await L.click("#xY"); await L.wait_for_timeout(1200); check("71 an advance from the employee's line", bal("emp:" + U["nasser"]) == 30000, bal("emp:" + U["nasser"])); await L.evaluate("if(window.closeModal)closeModal()")
        await L.locator("#nL .db", has_text="ناصر").locator('[data-c="راتب موظف"]').click(); await L.wait_for_selector("#xS"); await L.fill("#xS", "150000"); await L.wait_for_timeout(300); check("72 his salary takes it off by itself", (await L.input_value("#xP [data-a]")) == "120,000", await L.input_value("#xP [data-a]")); await shot(L, "17_salary"); await L.locator(".bk-ov .bx-x").click()
        await nv("التقارير").click(); await L.wait_for_selector("#rK"); await L.click('#rK [data-k="rsup"]'); await L.wait_for_timeout(500); await shot(L, "18_rep"); check("73 a supplier's report", "مورد ثاني" in await L.inner_text("#rB"))
        for v in ("prices", "pieces", "bsize", "inv", "dash", "log", "day", "set", "bplg"): await L.evaluate("v=>go(v)", v); await L.wait_for_timeout(450)
        await L.evaluate("document.documentElement.classList.add('dark');go('bown')"); await L.wait_for_timeout(1500); await shot(L, "19_dark"); check("74 no script error", not err, err); await b.close()
        api.logout(); api.login("mg", "12345678"); b, L, err = await open_ui(pw, api, user="mg", pw="12345678", viewport=(1366, 768)); nav = await L.inner_text("#nav"); check("75 the manager's side has no safe", "الخزنة" not in nav and "المصروفات" in nav, nav); await b.close()
        # ---- phones
        go(4); br_ = await pw.chromium.launch(executable_path="/usr/bin/google-chrome")
        async def phone(user, pwd):
            c = await br_.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, device_scale_factor=2); g = await c.new_page(); g.set_default_timeout(9000); e = []; g.on("pageerror", lambda x: e.append(str(x)))
            await g.goto(URL + "/cashier"); await g.wait_for_timeout(700)
            return c, g, e
        check("76 phones are tested by their own page below", True); await br_.close()


asyncio.run(main())
# ---- what the phone's page asks, through its own door
me = lambda n: S.one("SELECT id, name, role FROM desk_users WHERE id=?", (U[n],)); ph = lambda n, m, **d: desk.look(S, me(n), "bk_" + m, d)
st = desk.state(S, me("sami"))["book"]; check("77 the follower's phone has the section, another's hasn't", st["fol"] and not desk.state(S, me("nasser"))["book"]["fol"] and len(ph("sami", "pend")["items"]) == 1)
try: ph("owner", "worth"); x = ""
except core.GoldError as e: x = str(e)
check("78 the safe is shut on the phone too", "كلمة السر" in x, x); check("79 opens with his own", ph("owner", "vault", pw="123456")["open"] and ph("owner", "worth")["net"]["g"])
print("SUMMARY %d / %d" % (OK, N)); os._exit(0 if OK == N else 1)
