"""The screens of the money and weight book (ui/book.js) in real Chrome: the first day on the laptop, then a day's work from a seller's phone, the accountant's and the laptop. SHOTS=dir takes pictures."""
import asyncio, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import book, core, desk, ops, pos_sync, sync_client
from pos_harness import make_app, open_ui
from till_ui_help import free
from web import Server, LIMITS
from playwright.async_api import async_playwright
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
s.create_user("sami", "سامي", "seller", "123456", br); s.create_user("acc", "المحاسب", "accountant", "12345678", br); U = {r["username"]: r["id"] for r in s.q("SELECT id, username FROM users")}
NM = ["خاتم هلال", "أسورة لف", "سلسلة ورد", "حلق قلب", "عقد ملكي", "خاتم سوليتير", "أسورة مبرومة", "سلسلة حبل"]
P = [s.add_piece(o, n.split()[0], 21, w, "gram", 3000, br, title=n, origin=core.ORIGINS[i % 3])["code"] for i, (n, w) in enumerate(zip(NM, [5.2, 12, 9.5, 4, 22, 3.8, 15, 11]))]
SHOT = os.environ.get("SHOTS")


def go(n=3):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


assert api.desk_do("on")["ok"]; go(6)


async def shot(g, n, full=False):
    if SHOT: await g.screenshot(path=SHOT + "/" + n + ".png", full_page=full)


async def main():
    async with async_playwright() as p:
        b, L, perr = await open_ui(p, api, viewport=(1366, 900))
        L.set_default_timeout(9000)
        async def sync(): await asyncio.to_thread(go, 3)
        async def over(g, sel=".bk"): return await g.evaluate("(()=>{const w=innerWidth;return [...document.querySelectorAll('.bk *')].filter(e=>{const r=e.getBoundingClientRect();return r.width&&r.height&&!e.closest('.tb')&&!e.closest('[hidden]')&&(r.right>w+1||r.left<-1)}).slice(0,4).map(e=>e.className+'|'+e.textContent.slice(0,30))})()")
        # ---- the first day
        check("0 the first page tells the management what waits, with its button", await L.locator("#v-sale #bkTip .btn.gold").count() == 1 and "المعلقات" in await L.inner_text("#bkTip")); await L.wait_for_timeout(1500); await shot(L, "00_tip")
        await L.click("#bkTip .btn.gold"); await L.wait_for_selector("#iP"); await L.wait_for_timeout(900); await shot(L, "01_first")
        check("1 the first day's page shows what moves over by itself", "ينتقل لحاله" in await L.inner_text("#bkFirst") and await L.evaluate("NAV2.length") == 8)
        await L.type("#iP", "300000"); check("2 thousands show as he types", await L.input_value("#iP") == "300,000", await L.input_value("#iP"))
        await L.fill("#iB", "290000"); await L.fill("#iU", "1600"); await L.fill("#iS", "420")
        for k, v in {"safe:YER": "20000000", "safe:SAR": "5000", "safe:USD": "3000", "kur:YER": "3000000", "srf:YER": "1000000", "scrap:g21": "200", "cuts:g21": "30", "links:g21": "4"}.items(): await L.fill("[data-o='%s']" % k, v)
        await L.click("#iG"); await L.wait_for_timeout(200); await shot(L, "02_sure"); await L.click("#bkY"); await L.wait_for_timeout(1200)
        check("3 it is on", book.on(s) and book.bal(s, "safe") == 20e6); await sync()
        await L.evaluate("dispatchEvent(new Event('pywebviewready'))"); await L.wait_for_timeout(500); await L.fill("#lu", "owner"); await L.fill("#lp", "123456"); await L.press("#lp", "Enter"); await L.wait_for_timeout(1500)
        m = await L.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.innerText.trim())"); check("4 the menu is six sections", m == ["البيع والشراء", "القطع", "الحسابات", "الخزنة", "التقارير", "الإعدادات"], m)
        check("5 the shop's drawer opens from the selling page, each currency", await L.locator("#blOYER").count() == 1, await L.inner_text("#v-bk")); await shot(L, "03_open"); await L.fill("#blOYER", "500000"); await L.click("#blY"); await L.wait_for_selector("#sC"); await shot(L, "04_sale_empty"); await sync()
        # ---- the phone
        async def dev(u, pw, w=390, h=800):
            c = await b.new_context(viewport={"width": w, "height": h}, has_touch=True, is_mobile=True, device_scale_factor=2 if SHOT else 1); g = await c.new_page(); g.set_default_timeout(9000); g.errs = []; g.on("pageerror", lambda e: g.errs.append(str(e))); g.on("dialog", lambda x: asyncio.ensure_future(x.accept()))
            await g.goto(URL + "/cashier"); await g.fill("#u", u); await g.fill("#p", pw); await g.click("#f button"); await g.wait_for_timeout(700)
            w_ = (await asyncio.to_thread(api.desk_state))["data"]["live"]["wait"]; assert (await asyncio.to_thread(api.desk_do, "dev_ok", {"id": w_[-1]["id"]}))["ok"]; await g.wait_for_timeout(3300); return g
        A = await dev("sami", "123456"); await shot(A, "10_open"); await A.fill("#ocYER", "200000"); await A.click("#v .bt.xl"); await A.wait_for_selector("#sC"); await shot(A, "11_sale_empty")
        check("6 his drawer opened out of the safe", book.bal(S, "safe") == 19300000, book.bal(S, "safe"))
        async def put(g, c): await g.fill("#sC", c); await g.press("#sC", "Enter"); await g.wait_for_timeout(450)
        async def done(g):
            await g.wait_for_selector(".ov [data-x]"); await g.wait_for_timeout(300)
            while await g.locator(".ov [data-x]").count(): await g.locator(".ov [data-x]").last.click(); await g.wait_for_timeout(100)
        await put(A, P[0]); check("7 he types the whole amount only: no reference price, no making anywhere", not (await A.inner_text("#sQ")).strip() and "المرجعي" not in await A.inner_text("#v") and "مصنعية" not in await A.inner_text("#v") and await A.is_disabled("#sG"), await A.inner_text("#v"))
        await A.type("#sM", "1580000"); await A.wait_for_timeout(100); t = await A.inner_text("#sQ"); check("8 the gram's price comes out at once", "303,846" in t and "المرجعي" not in t, t); check("9 and the payment follows it", await A.input_value("[data-a]") == "1,580,000", await A.input_value("[data-a]")); await A.fill("#sqN", "أحمد صالح"); await shot(A, "12_sale"); await shot(A, "12_sale_full", True)
        check("10 nothing runs off the phone's side", not await over(A), await over(A)); await A.click("#sG"); await A.wait_for_timeout(900); await shot(A, "13_done"); await done(A)
        check("11 sold", s.one("SELECT 1 FROM sqlite_master") and S.one("SELECT total t FROM invoices WHERE customer_name='أحمد صالح'")["t"] == 1580000)
        await put(A, P[1]); await A.fill("#sM", "36000000"); await A.wait_for_timeout(100); check("12 an extra zero: he is told, and may still say it is right", "صفر زايد" in await A.inner_text("#sW") and not await A.is_disabled("#sG")); await shot(A, "14_zero")
        await A.fill("#sM", "3360000"); await A.wait_for_timeout(100); t = await A.inner_text("#v"); check("13 any price he agrees on: nothing stops him, nobody is asked", "النطاق" not in t and "موافق" not in t and "المرجعي" not in t and not await A.is_disabled("#sG"), t); await shot(A, "14_free")
        # split payment, currencies, change
        await A.click("#sP [data-more]"); await A.fill("#sP [data-i='0'] [data-a]", "1000000"); await A.fill("#sP [data-i='1'] [data-a]", "1200000"); await A.click("#sP [data-more]"); await A.click("#sP [data-i='2'] [data-c=USD]"); await A.wait_for_timeout(100); x = await A.input_value("#sP [data-i='2'] [data-a]"); check("16 the rest in dollars is worked out for him", x == "725", x)
        await A.fill("#sP [data-i='2'] [data-a]", "800"); await A.wait_for_timeout(100); check("17 he paid more: what goes back to him", await A.input_value("#sP [data-h]") == "120,000", await A.inner_text("#sP")); await A.fill("#sqN", "خالد علي"); await A.evaluate("document.querySelector('#sP').scrollIntoView()"); await shot(A, "16_split"); await A.click("#sG"); await A.wait_for_timeout(900); await done(A); await sync()
        d = "d:" + S.one("SELECT id FROM shifts WHERE desk=? AND closed_at IS NULL", (U["sami"],))["id"]; check("18 each way and each currency in its place, in both books", book.bal(s, "kur") == 4200000 and book.curs(s, d) == book.curs(S, d) == {"YER": 200000 + 1580000 + 1000000 - 120000, "SAR": 0, "USD": 800}, (book.bal(s, "kur"), book.curs(s, d)))
        # credit + scrap
        await put(A, P[2]); await A.fill("#sM", "2850000"); await A.wait_for_timeout(100); check("19 the next piece starts with an empty amount, and takes his own", await A.input_value("#sM") == "2,850,000", await A.input_value("#sM"))
        await A.click("[data-t=scrap]"); await A.fill("#aW", "3"); await A.fill("#aA", "840000"); await A.click("#aO [data-v='خليجي']"); await shot(A, "17_scrap"); await A.click("#aY"); await A.fill("#sqN", "سالم عمر"); await A.fill("#sqP", "771000001"); await A.check("#sR"); await A.fill("#sP [data-a]", "690000"); await A.fill("#sY", "20"); await A.wait_for_timeout(100); await shot(A, "18_credit", True)
        check("20 credit: what is paid and what is left, before he presses", "3,000,000" in await A.inner_text("#sP"), await A.inner_text("#sP")); await A.click("#sG"); await A.wait_for_timeout(900); await done(A); await sync(); check("21 the debt is on that invoice; the scrap left the stock", book.customer(s, "771000001")["owed"] == 3000000 and book.bal(s, "scrap", "g21") == 197, (book.customer(s, "771000001"), book.bal(s, "scrap", "g21")))
        # longer, shorter in the bill
        await put(A, P[3]); await A.click("#sL .ln .bd"); await A.wait_for_timeout(100); await shot(A, "19_line"); check("22 two buttons, longer and shorter, never one", await A.locator("#lL").count() == 1 and await A.locator("#lS").count() == 1); await A.click("#lL"); await A.fill("#lG", "1"); await shot(A, "20_longer"); await A.click("#lY"); await A.wait_for_timeout(150); check("23 the new weight in the bill", "5.00" in await A.inner_text("#sL") and "تطويل" in await A.inner_text("#sL")); await A.click("#sH"); await A.wait_for_timeout(200); check("24 put aside and taken again", "المعلّقة 1" in await A.inner_text("#sH")); await A.click("#sH"); await A.click("[data-o]"); await A.wait_for_timeout(200); check("24b as it was", "تطويل" in await A.inner_text("#sL")); await A.click("#sL [data-d]")
        # buying with an advance
        await A.click("#n [data-t=buy]"); await A.wait_for_selector("#bL [data-k=w]"); await A.fill("#bL [data-k=w]", "20"); await A.click("#bL [data-o='خليجي']"); await A.fill("#bcN", "بائع ذهب"); await shot(A, "21_buy", True); await A.click("#bG"); await A.wait_for_timeout(700); check("25 his drawer hasn't got it", "سلفة" in await A.inner_text("#toast"), await A.inner_text("#toast")); await A.click("#bA"); await A.fill("#vA", "4000000"); await shot(A, "22_advance"); await A.click("#vY"); await A.wait_for_timeout(700)
        C = await dev("acc", "12345678"); await C.fill("#ocYER", "0"); await C.click("#v .bt.xl"); await C.wait_for_timeout(900); check("26 the accountant sees it on his phone", "سامي" in await C.inner_text("#bka"), await C.inner_text("#v")); await shot(C, "23_acc_ask"); await C.click("#bka [data-y]"); await shot(C, "24_give"); await C.click("#vvY"); await C.wait_for_timeout(900); check("27 the advance came out of the safe", book.bal(S, "safe") == 15300000 and book.bal(S, "adv:" + U["sami"]) == 4000000, (book.bal(S, "safe"),))
        await A.click("#bG"); await A.wait_for_timeout(900); await done(A); check("28 and he buys", book.bal(S, "scrap", "g21") == 217, book.bal(S, "scrap", "g21"))
        # weights
        await A.click("#n [data-t=more]"); await shot(A, "25_more"); await A.click("[data-m=size]"); await A.wait_for_selector("#zS"); await A.click("#zS"); await A.fill("#wC", P[6]); await A.click("#wY"); await A.wait_for_selector("#kG"); await A.fill("#kG", "2"); check("29 the new weight is proposed, to be read on the scale", await A.input_value("#kW") == "13"); await shot(A, "26_shorter"); await A.click("#kY"); await A.wait_for_timeout(700); await A.click("#zL"); await A.fill("#wC", P[7]); await A.click("#wY"); await A.wait_for_selector("#nS"); await A.click("#nS [data-t=piece]"); await A.fill("#nS [data-k=code]", P[6]); await A.fill("#nS [data-k=g]", "3"); await A.wait_for_timeout(500); await A.fill("#nS [data-k=g]", "3.0"); await A.wait_for_timeout(200)
        x = (await A.input_value("#nS [data-k=w1]"), await A.input_value("#nW")); check("30 from one piece into another: both new weights", x == ("10", "14"), x); await shot(A, "27_longer_from"); await A.click("#nY"); await A.wait_for_timeout(700); check("31 written once, both pieces", S.piece(P[6])["weight"] == 10 and S.piece(P[7])["weight"] == 14, (S.piece(P[6])["weight"], S.piece(P[7])["weight"])); await shot(A, "28_size")
        # outside shops
        await A.click("#n [data-t=acc]"); await A.wait_for_selector("#xK"); await A.click("#xK [data-v=ext]"); await A.wait_for_selector("#eI"); await A.click("#eI"); await A.wait_for_selector("#eZ"); await A.click("#eZ"); await A.fill("#yN", "محل النور"); await A.click("#yY"); await A.wait_for_timeout(600); await A.fill("#eNm", "خاتم فراشة"); await A.fill("#eG", "10"); await A.fill("#eM", "20000"); await A.fill("#eA", "3100000"); await shot(A, "29_ext_new"); await A.click("#eY"); await A.wait_for_timeout(800); await shot(A, "30_ext"); check("32 what he has with us, on his own line", "10.00" in await A.inner_text("#eL") and "محل النور" in await A.inner_text("#eL"), await A.inner_text("#xB"))
        await A.click("#n [data-t=sale]"); await A.wait_for_selector("#sC"); await A.click("[data-t=ext]"); await A.wait_for_selector("#aL [data-i]"); await A.click("#aL [data-i]"); check("33 selling it: the agreed price is there", await A.input_value("#aA") == "3,100,000"); await A.click("#aY"); await A.fill("#sqN", "ناصر"); await A.click("#sG"); await A.wait_for_timeout(900); await done(A); await sync()
        # gold and money a customer had with us before, and gold he leaves today
        await L.evaluate("go('cust')"); await L.wait_for_selector("#uO"); check("33a the notice is gone once it is on", await L.locator("#bkTip").count() == 0); await L.click("#uO"); await L.fill("#ocN", "حسن الوصابي"); await L.fill("#ocP", "771000050"); await L.fill("#oG", "35"); await L.fill("#oMYER", "800000"); await L.fill("#oD", "450000"); z_ = book.curs(s, "safe"); await shot(L, "40_old"); await L.click("#oY"); await L.wait_for_timeout(900); await L.fill("#ocN", "ناصر المقطري"); await L.fill("#ocP", "771000051"); await L.fill("#oG", "12.5"); await L.click("#oY"); await L.wait_for_timeout(900); await shot(L, "40_old_list", True)
        c_ = book.customer(s, "771000050"); check("33b written, the next one's page is empty, and the safe didn't move", c_["gold"] == 35 and c_["bal"] == {"YER": 800000} and c_["owed"] == 450000 and book.curs(s, "safe") == z_ and await L.input_value("#ocN") == "" and "حسن الوصابي" in await L.inner_text("#oL"), c_); await sync()
        await A.click("#n [data-t=acc]"); await A.click("#xK [data-v=cust]"); await A.wait_for_selector("#uN"); check("33c a seller doesn't see it", await A.locator("#uO").count() == 0); await A.click("#uN"); await A.fill("#dcN", "ناصر المقطري"); await A.fill("#dcP", "771000051"); await A.fill("#dG", "7.5"); await A.fill("#dW", "خاتمين"); await shot(A, "40_dep"); await A.click("#dY"); await A.wait_for_timeout(1200); await shot(A, "40_dep_paper"); await done(A); await sync(); check("33d gold left at the counter, no money with it", book.customer(s, "771000051")["gold"] == 20 and "20.00" in await A.inner_text("#uL"), await A.inner_text("#uL"))
        gc_ = s.add_piece(o, "خاتم", 21, 9, "gram", 0, s.branches()[0]["id"], title="خاتم وردة", origin="خليجي")["code"]; await sync(); await A.click("#n [data-t=sale]"); await A.wait_for_selector("#sC"); await A.fill("#sC", gc_); await A.press("#sC", "Enter"); await A.wait_for_timeout(600); await A.fill("#sM", "2700000"); await A.fill("#sqN", "ناصر المقطري"); await A.fill("#sqP", "771000051"); await A.wait_for_selector("#sO:visible"); await A.wait_for_timeout(300); await shot(A, "40_own_btn", True); await A.click("#sO"); check("33e the piece's weight is proposed", await A.input_value("#aW") == "9"); await shot(A, "40_own"); await A.click("#aY"); await A.wait_for_timeout(300); await shot(A, "40_own_sale", True); await A.click("#sG"); await A.wait_for_timeout(1300); await shot(A, "40_own_paper"); await done(A); await sync()
        check("33f the ring for 9 of his grams and the difference in money", book.customer(s, "771000051")["gold"] == 11 and s.one("SELECT total t FROM invoices WHERE customer_phone='771000051'")["t"] == 2700000 - 9 * 290000, (book.customer(s, "771000051"), s.one("SELECT total t FROM invoices WHERE customer_phone='771000051'")))
        await L.evaluate("go('cust')"); await L.wait_for_selector("#uL [data-p='771000050']"); await L.click("#uL [data-p='771000050']"); await L.wait_for_selector("#uD"); await shot(L, "40_goldcust"); check("33g his page: money and gold, each by itself", "35.00" in await L.inner_text("#xB") and "800,000" in await L.inner_text("#xB") and not await over(L), await over(L))
        # the laptop: accounts
        await L.evaluate("go('cust')"); await L.wait_for_selector("#uL [data-p]"); await shot(L, "40_cust"); await L.click("#uL [data-p='771000001']"); await L.wait_for_selector("[data-pay]"); await shot(L, "41_customer"); await L.click("[data-plg]"); await L.fill("#gW", "أسورة عيار 21"); await L.fill("#gG", "12"); await L.fill("#gD", "20"); await shot(L, "42_pledge"); await L.click("#gY"); await L.wait_for_timeout(1500); await shot(L, "43_pledge_paper"); await L.evaluate("closeModal()")
        await L.click("[data-pay]"); await L.fill("#pP [data-a]", "1000000"); await shot(L, "44_pay"); await L.click("#pY"); await L.wait_for_timeout(1500); await shot(L, "45_receipt"); await L.evaluate("closeModal()"); await L.wait_for_timeout(300); check("34 part of the one invoice is paid", book.customer(s, "771000001")["owed"] == 2000000 and "2,000,000" in await L.inner_text("#xB"), await L.inner_text("#xB"))
        await L.click("[data-pay]"); await L.wait_for_timeout(100); check("35 the whole of what is left is written for him", await L.input_value("#pP [data-a]") == "2,000,000"); await L.click("#pP [data-w=kur]"); await L.click("#pY"); await L.wait_for_timeout(1500); t = await L.inner_text("body"); check("36 paid in full: his pledge is remembered there and then", "رهن" in t and await L.locator("#gY").count() == 1); await L.evaluate("closeModal()"); await shot(L, "46_pledge_back"); await L.click("#gY"); await L.wait_for_timeout(700); check("37 handed over", book.pledges(s)[0]["st"] == "out", book.pledges(s))
        await L.evaluate("go('bsup')"); await L.wait_for_selector("#pN"); await L.click("#pN"); await L.fill("#yN", "مصنع عدن"); await L.click("#yY"); await L.wait_for_selector("#pL [data-s]"); await L.click("#pL [data-s]"); await L.wait_for_selector("[data-k=in]"); await L.click("[data-k=in]"); await L.fill("#hG", "50"); await L.fill("#hM", "250000"); await shot(L, "47_sup_in"); await L.click("#hY"); await L.wait_for_timeout(600); await L.click("[data-k=scrap]"); await L.fill("#hG", "30"); await L.click("#hY"); await L.wait_for_timeout(600); await L.click("[data-k=pay]"); await L.wait_for_selector("#hP select"); await shot(L, "48_sup_pay"); await L.select_option("#hP select", "safe"); await L.click("#hP [data-more]"); await L.wait_for_timeout(100); await L.click("#hY"); await L.wait_for_timeout(1500); await shot(L, "49_out_paper"); await L.evaluate("closeModal()"); await shot(L, "50_sup")
        sid = s.one("SELECT id FROM suppliers")["id"]; check("38 gold, value and making each by itself", book.sup_bal(s, sid) == {"v": 0, "m": 0, "g": 20}, book.sup_bal(s, sid))
        await L.evaluate("go('bext')"); await L.wait_for_selector("#eL [data-s]"); await L.click("#eL [data-s]"); await L.wait_for_selector("[data-set]"); await shot(L, "51_ext_of"); await L.click("[data-set]"); await L.wait_for_selector("#qG"); await shot(L, "52_settle"); await L.click("#qY"); await L.wait_for_timeout(700); check("39 its weight paid in scrap, the making still there", "20,000" in await L.inner_text("#xB"), await L.inner_text("#xB"))
        await L.evaluate("go('bsafe')"); await L.wait_for_selector("#fE"); await L.wait_for_timeout(400); await shot(L, "53_safe", True); await L.click("#fE"); await L.click("[data-c='إيجار']"); await L.select_option("#xP select", "safe"); await L.fill("#xP [data-a]", "150000"); await shot(L, "54_expense"); await L.click("#xY"); await L.wait_for_timeout(1400); await L.evaluate("closeModal()"); await L.wait_for_timeout(500)
        await L.click("#fL [data-rev]"); await L.fill("#rW", "انكتب مرتين"); await shot(L, "55_rev"); z = book.bal(s, "safe"); await L.click("#rY"); await L.wait_for_timeout(700); check("40 put right from the same list", book.bal(s, "safe") == z + 150000, (z, book.bal(s, "safe")))
        await L.click("#fT"); await L.fill("#tB [data-i='0'] [data-g]", str(int(book.bal(s, "safe")) - 5000)); await L.fill("#tB [data-i='9'] [data-g]", str(book.bal(s, "scrap", "g21"))); check("41 the book's own number isn't shown before he counts", "في الدفتر" not in await L.inner_text(".bk-ov")); await L.click("#tY"); await L.wait_for_timeout(100); await shot(L, "56_match"); await L.fill("[data-w]", "فكة ناقصة"); await L.click("#tY"); await L.wait_for_timeout(700); check("42 the difference is kept with its reason", [x["why"] for x in book.shorts(s, *[core.now()[:10]] * 2)] == ["فكة ناقصة"])
        # the seller hands over
        e = book.curs(S, d); await A.click("#n [data-t=drawer]"); await A.wait_for_selector("#hcYER"); t = await A.inner_text("#v"); check("43 he isn't told what should be there", "المفروض" not in t and core.__name__ and "{:,.0f}".format(e["YER"]) not in t, t); await shot(A, "60_drawer", True); await A.fill("#hcYER", str(int(e["YER"]) - 3000)); await A.fill("#hcUSD", str(int(e["USD"]))); await A.click("#v .bt.xl"); await A.click("#hy"); await A.wait_for_timeout(1000); t = await A.inner_text(".ov"); check("44 after he counted: the difference, each currency", "3,000" in t and "مطابق" in t, t); await shot(A, "61_handed"); await A.click(".ov [data-x]")
        await sync(); await L.evaluate("go('desks')"); await L.wait_for_selector("#dkBox .dk"); await shot(L, "62_desks"); await L.click("#dkBox button:has-text('عدّه واستلمه')"); await L.wait_for_selector("#oCYER"); await L.fill("#oCYER", str(int(e["YER"]) - 3000)); await L.fill("#oCUSD", str(int(e["USD"]))); await L.click("#oY"); await L.wait_for_timeout(300); await shot(L, "63_approve"); z = book.bal(s, "safe"); await L.fill("#oWy", "ناقص على البائع"); await L.click("#oY"); await L.wait_for_timeout(1200); check("45 counted by the management, then it is the safe's", book.bal(s, "safe") == z + e["YER"] - 3000 and not any(book.curs(s, d).values()), (z, book.bal(s, "safe"), e))
        # reports
        await L.evaluate("go('brep')"); await L.wait_for_selector("#rB table"); await L.wait_for_timeout(700); await shot(L, "70_types")
        for i, k in enumerate(["closes", "outs", "shorts", "moves"]): await L.click("#rK [data-k=%s]" % k); await L.wait_for_timeout(500); await shot(L, "71_" + k); check("46.%d «%s» has lines" % (i, k), await L.locator("#rB .db, #rB .rp td").count() > 0)
        for k, q in (("bk_types", {}), ("bk_closes", {}), ("bk_outs", {}), ("bk_shorts", {}), ("bk_moves", {}), ("bk_plg", {}), ("bk_sup", {"id": sid}), ("bk_cust", {"id": "771000001"}), ("bk_ext", {"id": next(iter(book.parties(s, "ext")))})):
            r = await asyncio.to_thread(api.sheet_view, k, q); import sheet; x = await asyncio.to_thread(lambda: sheet.xlsx(api._doc(k, q))); check("47 on paper and in Excel: " + k, r["ok"] and r["data"]["n"] >= 1 and len(x) > 2000, r if not r["ok"] else "")
            if SHOT and r["ok"]: import base64; open(SHOT + "/80_" + k + ".png", "wb").write(base64.b64decode(r["data"]["pages"][0].split(",")[1]))
        # the laptop sells too; a scan from anywhere
        await L.evaluate("go('sale')"); await L.wait_for_selector("#sC"); await L.focus("#sqN"); await L.keyboard.type("علي"); await L.wait_for_timeout(200); await L.keyboard.type(P[4], delay=5); await L.keyboard.press("Enter"); await L.wait_for_timeout(600); check("48 a reader's scan lands in the bill, wherever the focus is, and leaves the name clean", await L.evaluate("BK.count()") == 1 and await L.input_value("#sqN") == "علي", (await L.evaluate("BK.count()"), await L.input_value("#sqN")))
        await L.fill("#sM", "7000000"); await L.wait_for_timeout(100); await shot(L, "81_pos_sale"); await L.click("#sG"); await L.wait_for_timeout(1500); check("49 the laptop too sells at once, far above the reference", s.one("SELECT total t FROM invoices WHERE kind='sale' ORDER BY rowid DESC LIMIT 1")["t"] == 7000000); await shot(L, "82_invoice"); await L.evaluate("closeModal()")
        await L.click("[data-t=byw]"); await L.fill("#aN", "دبلة"); await L.fill("#aW", "4"); await L.click("#aO [data-v='خليجي']"); await L.click("#aY"); await L.fill("#sM", "1200000"); await L.fill("#sqN", "زبون"); await L.click("#sG"); await L.wait_for_timeout(1500); await L.evaluate("closeModal()"); await sync(); x = [q.one("SELECT total t FROM invoices WHERE customer_name='زبون'") for q in (s, S)]; check("50 a piece without a label, on both books", x[0] and x[1] and x[0]["t"] == x[1]["t"] == 1200000, x)
        # the day's end, dark mode
        await L.evaluate("setTheme('dark')"); await L.evaluate("go('bsafe')"); await L.wait_for_selector("#fE"); await L.wait_for_timeout(300); await shot(L, "90_dark"); await L.evaluate("setTheme('light')"); await L.evaluate("go('shifts')"); await L.wait_for_selector("#dsNow"); await shot(L, "90_day", True); await L.click("#dsNow"); await L.wait_for_selector("#bdCYER"); e = book.curs(s, "d:" + ops.current_shift(s, o)["id"]); await L.fill("#bdCYER", str(int(e["YER"]))); await L.click("#bdY"); await L.wait_for_timeout(300); await shot(L, "91_shift"); await L.fill("#bdP", "123456"); await L.click("#bdY"); await L.wait_for_timeout(900); check("51 the shop's own drawer is counted and closed", not ops.current_shift(s, o), await L.inner_text("body"))
        # everything of the day's end in that one page
        t = await L.inner_text("#dayBox"); check("51b the steps in order, the sellers' drawers among them", 0 <= t.find("الجرد") < t.find("أدراج البائعين") < t.find("درج المحل") < t.find("إقفال اليوم وإرسال التقرير") and await L.locator("#dayBox #dkBox tr.dk").count() > 0, t)
        check("51c the close waits for what is before it", await L.locator("#cdGo").count() == 0)
        await asyncio.to_thread(ops.stocktake_start, s, o, br) if "br" in globals() else await asyncio.to_thread(ops.stocktake_start, s, o, s.branches()[0]["id"])
        cid = s.one("SELECT id FROM stocktakes ORDER BY started_at DESC LIMIT 1")["id"]; await asyncio.to_thread(ops.stocktake_close, s, o, cid); await sync()
        for q in s.q("SELECT id FROM shifts WHERE desk IS NOT NULL AND closed_at IS NULL"): await asyncio.to_thread(api.desk_do, "close", {"id": q["id"], "cash": book.curs(s, "d:" + q["id"])})
        await sync(); await L.evaluate("loadDay()"); await L.wait_for_timeout(1500)
        for _ in range(4):
            if not await L.locator("#dkBox button:has-text('عدّه واستلمه')").count(): break
            await L.click("#dkBox button:has-text('عدّه واستلمه')"); await L.wait_for_selector("#oY"); await L.evaluate("(async()=>{const d=(await api('list_book','shift',{id:DK.desks.find(x=>x.closed&&!x.ok_by).id})).cur;for(const c of ['YER','SAR','USD'])$('oC'+c).value=d[c]})()"); await L.wait_for_timeout(300); await L.click("#oY"); await L.wait_for_timeout(300); await L.click("#oY"); await L.wait_for_timeout(900); await sync(); await L.evaluate("loadDay()"); await L.wait_for_timeout(900)
        await shot(L, "90_day_last", True); check("51d all before it done: the last step opens", await L.locator("#cdGo").count() == 1, await L.inner_text("#dayBox"))
        for p_ in await asyncio.to_thread(lambda: book.papers(s)): await asyncio.to_thread(api.book_do, "paper_ok", {"id": p_["id"], "why": "انكتبت"})
        await L.click("#cdGo"); await L.wait_for_timeout(1800); t = await L.inner_text("#dayBox"); await shot(L, "90_day_closed", True); check("51e closed, with the report in front of him", "انقفل اليوم" in t and "النسخة الاحتياطية" in t, t)
        # the menus
        check("51f six sections", (await L.inner_text("#nav")).split() == "البيع والشراء القطع الحسابات الخزنة التقارير الإعدادات".split(), await L.inner_text("#nav"))
        tabs = {}
        for g in ("sale", "pieces", "cust", "shifts", "dash"): await L.click("#nav a[data-v=%s]" % g); await L.wait_for_timeout(300); tabs[g] = (await L.inner_text("#subn")).split("\n")
        check("51g the customers, the suppliers and the shops each by itself; nothing empty is shown", tabs == {"sale": ["البيع", "الشراء"], "pieces": ["القطع", "الجرد"], "cust": ["العملاء", "الموردين", "المحلات الخارجية"], "shifts": ["الخزنة", "إقفال اليوم"], "dash": ["الفواتير والسندات", "التقارير", "سجل العمليات"]}, tabs)
        for v, p_ in (("bsize", "القطع"), ("prices", "الخزنة"), ("dash", "التقارير")): await L.evaluate("go('%s')" % v); await L.wait_for_timeout(300); check("51h «%s» opens, its parent stays lit" % v, await L.inner_text("#subn .on") == p_)
        await L.evaluate("go('bcust')"); await L.wait_for_selector("#uG"); await L.click("#uG"); await L.wait_for_selector("#gK .kb"); await L.click("#xZ"); await L.wait_for_selector("#uQ"); check("51i the pledges are inside the customers, with a way back", True)
        await L.evaluate("openSettings('shop')"); await L.wait_for_timeout(500); await shot(L, "95_settings"); n_ = await L.locator("#snav a").count(); seen = []
        for i in range(n_):
            await L.locator("#snav a").nth(i).click(); await L.wait_for_timeout(200); m_ = await L.locator("#stabs button:visible").count()
            for j in range(max(m_, 1)):
                if m_: await L.locator("#stabs button").nth(j).click(); await L.wait_for_timeout(250)
                seen.append(await L.evaluate("[...document.querySelectorAll('.sp-p.on')].map(x=>x.dataset.p).join()"))
        check("51j five pages of settings, and everything is in one of them", n_ == 5 and sorted(seen) == sorted("shop invoice counting sale devices users desks site link alerts backup look ai about".split()), seen)
        await L.evaluate("showPane('desks')"); await L.wait_for_timeout(900); await shot(L, "95_devices"); check("51k the sellers' devices are beside the employees", "/cashier" in await L.inner_text("#dkDev"))
        s.db.execute("INSERT INTO cards(id,uid,number,kind,created_at) VALUES('g1','u1','G1','gift','2027-01-01')"); s.db.commit(); await L.evaluate("bkAsks()"); await L.wait_for_timeout(700); await L.evaluate("go('bcust')"); await L.wait_for_timeout(300); check("51l a gift card in somebody's hand: its page comes back", "بطاقات الهدايا" in await L.inner_text("#subn"))
        C2 = C; await C2.click("#n [data-t=more]"); await C2.click("[data-m=safe]"); await C2.wait_for_selector("#fE"); await C2.wait_for_timeout(300); await shot(C2, "92_acc_safe", True); check("52 the safe fits the accountant's phone", not await over(C2), await over(C2)); await C2.click("#n [data-t=more]"); await C2.click("[data-m=rep]"); await C2.wait_for_selector("#rB table"); await shot(C2, "93_acc_rep", True)
        check("53 no error on any screen", not (perr + A.errs + C.errs), perr + A.errs + C.errs)
        print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
