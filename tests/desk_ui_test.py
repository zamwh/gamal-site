"""The sellers' page in real Chrome against a real site, and «الأدراج» in the shop program beside it (desk.py)."""
import asyncio, os, sys, tempfile, time, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import core, desk, ops, pos_sync, sync_client
from pos_harness import make_app, open_ui
from till_ui_help import free, gold
from web import Server, LIMITS
from playwright.async_api import async_playwright
SHOT = os.environ.get("SHOTS")
OK = N = 0
def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:700],)), flush=True)
for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]; URL = "http://127.0.0.1:%d" % PORT
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]
s.create_user("sami", "سامي", "seller", "123456", br); s.create_user("walid", "وليد", "seller", "123456", br); s.create_user("acc", "المحاسب", "accountant", "12345678", br)
C = gold(app, 12); s.db.execute("UPDATE pieces SET title='خاتم وردة ناعم' WHERE code=?", (C[0],))
s.db.execute("INSERT INTO customers (id,name,phone,created_at) VALUES ('c1','أحمد صالح العمري','771234567',?)", (core.now(),)); s.db.commit()
for _ in range(5): sync_client.run_once(s, lock=app.lock)


async def shot(pg, n):
    if SHOT: await pg.screenshot(path=os.path.join(SHOT, n + ".png"), full_page=False)


async def main():
    async with async_playwright() as p:
        b, P, perr = await open_ui(p, api, viewport=(1366, 800))
        await P.click("#nav a[data-v=shifts]"); await P.wait_for_timeout(300); await P.click("#subn button:has-text('الأدراج')"); await P.wait_for_timeout(700)
        check("1 the owner finds the switch, with what it does", "شغّل الأدراج" in await P.inner_text("#dkBox")); await shot(P, "owner_off")
        await P.click("#dkBox .btn.gold"); await P.wait_for_timeout(1500)
        check("2 on: no drawer yet, and the address to give them", "لا يوجد درج مفتوح" in await P.inner_text("#dkBox") and "/cashier" in await P.inner_text("#dkBox"))
        cb = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        async def dev(w, h, touch):
            c = await cb.new_context(viewport={"width": w, "height": h}, has_touch=touch, is_mobile=touch, locale="ar")
            pg = await c.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e))); pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.add_init_script("window.__pr=0;window.print=function(){window.__pr++}"); await pg.goto(URL + "/cashier"); await pg.wait_for_timeout(400); return pg
        A = await dev(390, 780, True); await shot(A, "login")
        async def signin(pg, u, pw="123456"):
            await pg.fill("#u", u); await pg.fill("#p", pw); await pg.click("#f button"); await pg.wait_for_timeout(700)
        await signin(A, "sami", "nope"); check("3 a wrong password is said plainly", "غير صحيحة" in await A.inner_text("#ie"))
        await signin(A, "sami"); code = await A.inner_text("#wc"); await shot(A, "wait")
        check("4 the number on his screen", len(code) == 4)
        await P.evaluate("loadDesks(true)"); await P.wait_for_timeout(800); t = await P.inner_text("#dkBox"); await shot(P, "owner_ask")
        check("5 the same number on the owner's screen, with his name", code in t and "سامي" in t)
        await P.click("text=الرقم مطابق"); await P.wait_for_timeout(1200); await A.wait_for_timeout(3200)
        check("6 the page opens by itself on «open your drawer»", "افتح درجك" in await A.inner_text("#v")); await shot(A, "open")
        await A.fill("#oc", "٥٠٠٠٠"); await A.click("#v .b.g"); await A.wait_for_timeout(700)
        check("7 the drawer opens (Arabic digits are fine)", S.one("SELECT opening_cash c FROM shifts WHERE desk IS NOT NULL")["c"] == 50000 and "امسح ملصق" in await A.inner_text("#v"))
        await A.fill("#sc", "https://almshrqigold.com/p/" + C[0].lower()); await A.press("#sc", "Enter"); await A.wait_for_timeout(500)
        await A.evaluate("document.activeElement.blur()")
        for ch in C[1]:                                        # the reader, with the keyboard on Arabic and nothing focused
            await A.evaluate("(c)=>dispatchEvent(new KeyboardEvent('keydown',{key:'ش',code:/\\d/.test(c)?'Digit'+c:'Key'+c}))", ch)
        await A.evaluate("dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter'}))"); await A.wait_for_timeout(500)
        check("8 two pieces by the reader, whatever language the keyboard is on", await A.locator("#cart .ln").count() == 2, await A.inner_text("#cart"))
        await A.click("#cart .ln >> nth=0 >> div"); p0 = S.piece(C[0]); await A.fill("#em", str(round(p0["making_value"] - 1000 / p0["weight"], 6))); await shot(A, "edit"); await A.click("#ey"); await A.wait_for_timeout(200)
        x = [S.piece_price(S.piece(c))["total"] for c in C[:2]]
        check("9 the total with the discount", "{:,}".format(sum(x) - 1000) in await A.inner_text("#tt"), await A.inner_text("#tt"))
        await A.click("#ok"); await A.wait_for_timeout(200); check("10 a name first", "اكتب اسم العميل" in await A.inner_text("#toast"))
        await A.fill("#cn", "أحمد"); await A.wait_for_timeout(900); await A.click("#sg button"); await shot(A, "sale")
        check("11 a known customer by a few letters", await A.input_value("#ph") == "771234567")
        # the line is cut as he presses
        await A.context.set_offline(True); await A.click("#ok"); await A.wait_for_timeout(900)
        check("12 the line is cut: he is told it is kept", "العملية محفوظة" in await A.inner_text("#ovs")); await shot(A, "cut")
        await A.context.set_offline(False); await A.wait_for_timeout(9000)
        n = S.q("SELECT number,total FROM invoices WHERE desk IS NOT NULL")
        check("13 back: sold once, and the paper opens", len(n) == 1 and n[0]["total"] == sum(x) - 1000 and "تمت الفاتورة" in await A.inner_text("#ovs"), n); await A.wait_for_timeout(1500); await shot(A, "paper")
        check("14 the picture of the invoice is there, ready to print", await A.evaluate("document.querySelector('.ov img').naturalWidth") > 1000)
        check("15a no laptop is asking for papers: said plainly", "لا يوجد لابتوب" in await A.inner_text("[data-st]"), await A.inner_text(".ov"))
        await A.click("[data-lp]"); await A.wait_for_timeout(500); check("15 this device's own print window is there for that", await A.evaluate("__pr") == 1 and await A.locator("#pp img").count() >= 1)
        await A.click(".ov [data-x]"); check("16 an empty invoice is ready for the next", "الفاتورة فارغة" in await A.inner_text("#v"))
        # closed in the middle: reopened, the press is finished
        await A.route("**/api/cashier/act", lambda r: asyncio.ensure_future(r.abort()))
        await A.fill("#sc", C[2]); await A.press("#sc", "Enter"); await A.wait_for_timeout(400); await A.fill("#cn", "خالد علي"); await A.click("#ok"); await A.wait_for_timeout(700)
        await A.unroute("**/api/cashier/act"); await A.reload(); await A.wait_for_timeout(1800)
        check("17 the page was closed in the middle of it: on opening it is finished, once", S.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='خالد علي'")["n"] == 1 and "قبل الانقطاع" in await A.inner_text("#ovs"))
        await A.click(".ov [data-x]")
        # buying, debt, papers
        await A.click("#n [data-t=buy]"); await A.fill("[data-k=w]", "3.5"); await A.fill("#cn", "حسن قاسم"); await A.wait_for_timeout(150); await shot(A, "buy"); await A.click("#bo"); await A.wait_for_timeout(900)
        check("18 scrap gold bought", S.one("SELECT total t FROM invoices WHERE kind='purchase' AND desk IS NOT NULL")["t"] == round(3.5 * S.gram_price(21, "buy"))); await A.click(".ov [data-x]")
        await A.click("#n [data-t=sale]"); await A.fill("#sc", C[3]); await A.press("#sc", "Enter"); await A.wait_for_timeout(400); await A.fill("#cn", "ناصر سعد"); await A.fill("#ph", "773000222"); await A.check("#cr"); await A.fill("#cp", "20000"); await A.click("#ok"); await A.wait_for_timeout(900)
        check("19 a sale on credit, with its debt paper", await A.locator("[data-db]").count() == 1); await A.click(".ov [data-x]")
        await A.click("#n [data-t=debt]"); await A.wait_for_timeout(700); await A.click("#dl .ln button"); await A.fill("#pa", "5000"); await A.click("#pk"); await A.wait_for_timeout(900)
        check("20 part of it paid", "الباقي عليه" in await A.inner_text("#ovs")); await A.click(".ov [data-x]")
        await A.click("#n [data-t=inv]"); await A.wait_for_timeout(600); check("21 all his papers of the day", await A.locator("#il .ln").count() == 5, await A.inner_text("#il")); await shot(A, "papers")
        # the second seller, on a wide screen
        W = await dev(1280, 800, False); await signin(W, "walid"); await P.evaluate("loadDesks(true)"); await P.wait_for_timeout(900); await P.click("text=الرقم مطابق"); await W.wait_for_timeout(3600)
        await W.fill("#oc", "10000"); await W.click("#v .b.g"); await W.wait_for_timeout(700); await W.keyboard.type(C[4]); await W.keyboard.press("Enter"); await W.wait_for_timeout(500); await shot(W, "wide")
        check("22 on a computer the reader works without touching anything", await W.locator("#cart .ln").count() == 1)
        await A.click("#n [data-t=drawer]"); await A.wait_for_timeout(300); await A.evaluate("refresh()"); await A.wait_for_timeout(500); await A.select_option("#gt", label="وليد"); await A.fill("#ga", "8000"); await A.click("text=سلّم المبلغ"); await A.wait_for_timeout(600)
        await W.evaluate("refresh()"); await W.wait_for_timeout(500); check("23 money passed on asks the other one", "سامي يسلّمك 8,000" in await W.inner_text("#v"), await W.inner_text("#v")); await W.click("text=استلمتها"); await W.wait_for_timeout(800)
        check("24 and his invoice in hand is still there", await W.locator("#cart .ln").count() == 1)
        await A.evaluate("refresh()"); await A.wait_for_timeout(500); t = await A.inner_text("#v"); await shot(A, "drawer")
        exp = ops.shift_numbers(S, S.one("SELECT * FROM shifts WHERE desk IS NOT NULL ORDER BY opened_at LIMIT 1"))["expected_now"]
        check("25 his drawer page never says what should be in it", "{:,.0f}".format(exp) not in t and "المفروض" not in t)
        await P.evaluate("loadDesks(true)"); await P.wait_for_timeout(1500); t = await P.inner_text("#dkBox"); await shot(P, "owner_desks")
        check("26 the owner sees both, with what should be there", "{:,.0f}".format(exp) in t and "وليد" in t, t[:600])
        # the end of the day
        await P.click("#subn button:has-text('إقفال اليوم')"); await P.wait_for_timeout(400); r = api.stocktake_start(); await W.evaluate("refresh()"); await W.wait_for_timeout(500)
        check("27 the count begins: the page tells them and the button closes", "بدأ الجرد" in await W.inner_text("#v") and await W.is_disabled("#ok"))
        await W.click("#n [data-t=drawer]"); await W.fill("#hc", "18000"); await W.click("text=سلّم الدرج"); await W.click("#hy"); await W.wait_for_timeout(900)
        check("28 handed over", "وصل درجك" in await W.inner_text("#ovs")); await W.click(".ov [data-x]"); check("29 no new drawer during the count", "لا تُفتح أدراج جديدة" in await W.inner_text("#v"))
        await A.fill("#hc", str(int(exp) - 1500)); await A.click("text=سلّم الدرج"); await A.click("#hy"); await A.wait_for_timeout(900)
        await P.click("#subn button:has-text('الأدراج')"); await P.wait_for_timeout(1800); t = await P.inner_text("#dkBox"); await shot(P, "owner_handed")
        check("30 the owner sees how each came out", "عجز 1,500" in t and "مطابق" in t, t[:700])
        await P.evaluate("document.documentElement.classList.add('dark')"); await shot(P, "owner_dark"); await P.evaluate("document.documentElement.classList.remove('dark')")
        tid = r["data"]["id"]; api.stocktake_add(tid, [{"code": x["code"], "ts": core.now()} for x in s.q("SELECT code FROM pieces WHERE status='available'")]); api.stocktake_close(tid); api.shift_close(0, "", "123456")
        await P.click("#subn button:has-text('إقفال اليوم')"); await P.wait_for_timeout(500); t = await P.inner_text("#dayBox"); await shot(P, "owner_day")
        check("31 «نهاية اليوم» waits for his approval of the drawers", "تنتظر موافقتك" in t and "سامي" in t, t)
        await P.click("text=افتح الأدراج"); await P.wait_for_timeout(1200)
        for _ in range(2): await P.click("text=موافق على الدرج >> nth=0"); await P.wait_for_timeout(1700)
        await P.click("#subn button:has-text('إقفال اليوم')"); await P.wait_for_timeout(500); await P.click("#cdGo"); await P.wait_for_timeout(2000); t = await P.inner_text("#dayBox"); await shot(P, "owner_closed")
        check("32 the day closes with each seller in the report", "أُغلق اليوم" in t and "سامي" in t and "عجز" in t, t)
        api.logout(); b2, Q, qerr = await open_ui(p, api, "acc", "12345678")
        await Q.click("#nav a[data-v=shifts]"); await Q.wait_for_timeout(500); t = await Q.inner_text("#subn")
        check("33 the accountant has the count, the closing and the drawers", all(x in t for x in ("إقفال اليوم", "الجرد", "الأدراج")), t)
        check("34 no error on any page", not (perr + qerr + A.errs + W.errs), perr + qerr + A.errs + W.errs)
        for pg in (A, W):
            check("35 nothing wider than the screen", await pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
