"""Two laptops at one till: the screens themselves, in two real Chrome windows at once (till_link.py, ui/index.html, ui/second.html)."""
import asyncio, json, os, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from playwright.async_api import async_playwright
import core, till_link as T
from pos_harness import make_app, STUB
from till_ui_help import free, gold
from web import Server
from app import Api
SH = os.environ.get("SHOTS")
OK = N = 0
POOL = ThreadPoolExecutor(40)


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (note,)), flush=True)


async def window(b, api, url, errs):
    ctx = await b.new_context(viewport={"width": 1366, "height": 768}); pg = await ctx.new_page()
    pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: asyncio.ensure_future(d.accept("")))

    async def py(m, args):
        fn = getattr(api, m, None)
        if fn is None: return json.dumps({"ok": False, "error": "no method " + m})
        return await asyncio.get_running_loop().run_in_executor(POOL, lambda: json.dumps(fn(*json.loads(args)), ensure_ascii=False, default=str))
    await pg.expose_function("__py", py)
    await pg.add_init_script(STUB + "window.addEventListener('load',()=>setTimeout(()=>dispatchEvent(new Event('pywebviewready')),50));")
    await pg.goto(url)
    return pg


async def until(pg, js, arg=None, timeout=15000):
    """The page's own safety rules forbid Playwright's wait_for_function, and they stay on here as in the program."""
    end = time.time() + timeout / 1000
    while time.time() < end:
        try:
            if await (pg.evaluate(js, arg) if "=>" in js.split("(")[0] or js.startswith(("c=>", "g=>")) else pg.evaluate(js)): return
        except Exception as e:
            if "navigation" not in str(e): raise
        await pg.wait_for_timeout(100)
    raise TimeoutError(js)


async def shot(pg, n):
    if SH: await pg.evaluate("(()=>{const t=document.getElementById('toast');if(t)t.style.display='none'})()"); await pg.wait_for_timeout(500); await pg.screenshot(path=os.path.join(SH, n + ".png"))


async def login(pg, u="owner", pw="123456"):
    await pg.wait_for_selector("#lp", state="visible"); await pg.wait_for_timeout(500)
    await pg.evaluate("u=>document.querySelector(`#uPick [data-u=\"${u}\"]`)?.click()", u); await pg.fill("#lp", pw); await pg.press("#lp", "Enter")
    await until(pg, "USER&&document.getElementById('appv').style.display==='grid'", timeout=15000); await pg.wait_for_timeout(1200)


async def ring(pg, code):
    await pg.evaluate("go('sale')"); await pg.wait_for_timeout(700)
    await pg.fill("#scan", code); await pg.press("#scan", "Enter"); await pg.wait_for_timeout(700)


async def main():
    app, api = make_app()
    port, udp = free(), free()
    app._hub = T.Hub(app, (port,), udp)
    app.server = Server(app, free(), "127.0.0.1"); app.server.start()
    s = app.store; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
    if not s.one("SELECT 1 FROM users WHERE username='sami'"): s.create_user("sami", "سامي", "seller", "123456", s.branches()[0]["id"])
    C = gold(app, 6)
    home2 = tempfile.mkdtemp()
    # the second laptop before linking: an ordinary trial computer
    app2, api2 = make_app(); app2.server = Server(app2, free(), "127.0.0.1"); app2.server.start(); app2._hub = T.Hub(app2, (free(),), free())
    core.BASE_DIR = home2
    T.restart = lambda: None
    real_join = T.join; T.join = lambda code: real_join(code, (port,), udp)
    errs = []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        A = await window(b, api, f"http://127.0.0.1:{app.server.port}/pos/index.html", errs)
        B = await window(b, api2, f"http://127.0.0.1:{app2.server.port}/pos/index.html", errs)
        await B.wait_for_timeout(900)
        check("1 a new laptop's login screen offers the link", await B.is_visible("#tlJoinP a")); await shot(B, "b1_login")
        await B.evaluate("tlFirst()"); await shot(B, "b0_first")
        check("1a a computer just installed is asked which laptop it is", api2.till_can_join()["data"] == {"may": True, "first": True} and await B.is_visible("#tlSecond"))
        await B.click("#tlSecond"); check("1b «second» goes straight to the code", await B.is_visible("#tjC")); await B.click("#modal button:has-text('رجوع')")
        check("1c back returns to the question", await B.is_visible("#tlMain")); await B.click("#tlMain"); await B.wait_for_timeout(300)
        check("1d «main» is not asked again", not api2.till_can_join()["data"]["first"] and await B.evaluate("$('mbg').style.display") == "none")
        await B.click("#modeLink"); await B.wait_for_timeout(300); await shot(B, "b0b_live")
        check("1e the real mode asks the same question", await B.is_visible("#tlSecond") and await B.is_visible("#tlMain")); await B.evaluate("closeModal()")
        await login(A); await A.evaluate("openSettings('devices')"); await A.wait_for_timeout(1500)
        check("2 the main one has «اربط لابتوب ثاني» at the top of the devices page", await A.is_visible("text=اربط لابتوب ثاني")); await shot(A, "a1_settings")
        await A.click("button:has-text('اربط لابتوب ثاني')"); await A.wait_for_selector("#tlCode"); await A.wait_for_timeout(1300); await shot(A, "a2_code")
        code = await A.inner_text("#tlCode")
        await B.click("#tlJoinP a"); await B.fill("#tjC", "%06d" % ((int(code) + 1) % 10 ** 6)); await B.click("#tjB")
        await until(B, "document.getElementById('tjS').textContent.includes('غلط')", timeout=15000)
        check("3 a wrong code is said in place, ready to type again", await B.is_enabled("#tjB"))
        await B.fill("#tjC", code); await shot(B, "b2_code"); await B.click("#tjB")
        await B.wait_for_selector("text=تم الربط", timeout=15000); await shot(B, "b3_done")
        await A.wait_for_selector("#tlDone", timeout=8000); await shot(A, "a3_done")
        check("4 one code, typed once: both screens say it is linked", T.linked())
        await A.click("#tlDone button"); await B.context.close()
        # it starts again as a second laptop
        link = T.Link((port,), udp, .4); link.off = T.till_off.Off(home2); link.start(); srv = T.second_server(link, free()); sapp = T.SecondApp(); sapi = T.SecondApi(sapp, link)
        B = await window(b, sapi, f"http://127.0.0.1:{srv.server_address[1]}/", errs)
        await B.wait_for_url("**/pos/index.html", timeout=15000); await B.wait_for_timeout(1200)
        check("5 it opens on the main one's login by itself", await B.is_visible("#lp") and not await B.is_visible("#tlJoinP")); await shot(B, "b4_login2")
        await login(B, "sami"); await shot(B, "b5_sale")
        check("6 another employee signs in there, the owner stays here", await B.evaluate("USER.name") == "سامي" and await A.evaluate("USER.role") == "owner")
        pics = await B.evaluate("Promise.all([...document.querySelectorAll('img')].filter(i=>i.offsetParent&&i.src).map(i=>i.complete&&i.naturalWidth>0)).then(x=>x.every(Boolean))")
        check("7 logos and photos arrive", pics)
        await A.evaluate("openSettings('devices')"); await A.wait_for_timeout(1500)
        t = await A.inner_text("#tlBox"); check("8 the main one shows it connected and who is on it", "متصل الآن" in t and "سامي" in t, t); await shot(A, "a4_linked")
        # the same piece in both invoices
        await ring(A, C[0]); await ring(B, C[0]); await ring(B, C[1])
        check("9 both can be preparing an invoice", await A.evaluate("CART.length") == 1 and await B.evaluate("CART.length") == 2, (await A.evaluate("CART.length"), await B.evaluate("CART.length")))
        r = await asyncio.get_running_loop().run_in_executor(None, lambda: api.create_sale({"items": [{"code": C[0]}], "customer_name": "أحمد علي", "pay_method": "cash"}))
        await B.wait_for_selector("text=انباعت قبل شوي", timeout=9000); await shot(B, "b6_gone")
        check("10 sold on one: it leaves the other's invoice, says so, and the rest of the invoice stays", r["ok"] and await B.evaluate("CART.map(c=>c.code)") == [C[1]])
        await B.click("#modal button:has-text('تمام')"); await A.wait_for_timeout(2500); await A.evaluate("closeModal()")
        check("11 and it left the other's shelves", not await B.evaluate("c=>PIECES.some(p=>p.code===c)", C[0]))
        # a sale by hand on the second
        await A.evaluate("CART.length=0;renderCart();go('sale')")
        await B.evaluate("$('cn').value='خالد سعيد';PAY='cash';renderCart()")
        n0 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
        await B.keyboard.press("F2"); await B.wait_for_timeout(700); await shot(B, "b6b_pay"); await B.keyboard.press("1"); await B.wait_for_timeout(2500); await shot(B, "b6c_sold")
        r = s.one("SELECT * FROM invoices ORDER BY rowid DESC LIMIT 1"); check("11b sold with the real buttons, in the name of the employee on it", r["customer_name"] == "خالد سعيد" and r["user_id"] == s.one("SELECT id FROM users WHERE username='sami'")["id"], dict(r))
        await B.evaluate("closeModal()")
        await until(A, "c=>!PIECES.some(p=>p.code===c)", arg=C[1], timeout=9000)
        check("12 a sale on the second leaves the main one's shelves by itself", s.one("SELECT COUNT(*) n FROM invoices")["n"] == n0 + 1)
        # typing is never disturbed
        await A.evaluate("go('cust')"); await A.wait_for_timeout(600); await A.evaluate("go('sale')"); await A.wait_for_timeout(500); await A.fill("#scan", "D0"); await A.focus("#scan")
        api.create_sale({"items": [{"code": C[2]}], "customer_name": "سالم", "pay_method": "cash"}); await A.wait_for_timeout(3500)
        check("13 a refresh never takes what is being typed", await A.input_value("#scan") == "D0" and await A.evaluate("document.activeElement.id") == "scan")
        # the price
        await ring(B, C[3]); g0 = await B.evaluate("CART[0].gp"); pr = s.current_prices()
        api.set_prices({"k21_sell": pr["k21_sell"] + 1000, "k21_buy": pr["k21_buy"] + 1000})
        await until(B, "g=>CART[0].gp===g+1000", arg=g0, timeout=9000)
        check("14 a new gold price reaches the open invoice on the other", str(int(pr["k21_sell"] + 1000))[:2] in await B.inner_text("#ticker")); await shot(B, "b7_price")
        # the count
        await A.evaluate("go('count')"); await A.wait_for_timeout(700); await A.evaluate("startCount()"); await A.wait_for_timeout(1500)
        await B.evaluate("api('logout')"); await B.reload(); await login(B)
        await B.evaluate("go('count')"); await B.wait_for_timeout(1500)
        check("15 the count is open on one: the other says where", await B.is_visible("#cntElse")); await shot(B, "b8_count")
        await A.evaluate("c=>{fcScan('https://almshrqigold.com/p/'+c)}", C[4]); await A.wait_for_timeout(200)
        await B.click("#cntElse button"); await B.wait_for_timeout(1200)
        await A.wait_for_selector("#cntElse", timeout=9000)
        await B.evaluate("go('sale')"); await B.wait_for_timeout(300); await B.evaluate("go('count')"); await B.wait_for_timeout(1200)
        check("16 taken over: the other steps back and nothing it read is lost", await B.evaluate("!!FC") and C[4] in json.dumps(api.stocktake_board(s.one("SELECT id FROM stocktakes WHERE status='open'")["id"])["data"]["scanned"]))
        s.db.execute("UPDATE stocktakes SET status='closed', result='{}', started_at='2020-01-01 10:00:00'"); s.db.commit()
        # its own look
        await B.evaluate("setTheme('dark')"); await B.wait_for_timeout(600)
        check("17 night look on one does not darken the other", (api.ui_prefs()["data"].get("theme") or "light") != "dark" and sapi.ui_prefs()["data"]["theme"] == "dark")
        await B.evaluate("setTheme('light')")
        await B.evaluate("openSettings('devices')"); await B.wait_for_timeout(1200)
        check("18 linking is only on the main one", not await B.is_visible("text=اربط لابتوب ثاني"))
        # the line is cut: it goes on alone
        for _ in range(100):
            if link.off.ready() and link.off.head.get("v") == link.v and time.time() - link.off.got > .5: break
            await B.wait_for_timeout(200)
        await B.evaluate("go('sale')"); C2 = [q["code"] for q in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY rowid DESC LIMIT 4")]
        at = link.at; link.at = ("127.0.0.1", 9); find = T.find; T.find = lambda *a, **k: []
        await until(B, "$('tlAlone').offsetParent!==null", timeout=15000)
        check("19 the line is cut: a quiet word at the top, nothing is locked", "بدون اللابتوب الرئيسي" in await B.inner_text("#tlAlone") and await B.evaluate("$('tlOff').style.display") != "flex" and await B.evaluate("USER.role") == "owner")
        n1 = s.one("SELECT COUNT(*) n FROM invoices")["n"]
        for k in range(2):
            await B.evaluate("CART.length=0;renderCart()"); await ring(B, C2[k]); await B.evaluate("$('cn').value='بيع منقطع';PAY='cash';renderCart()")
            await B.keyboard.press("F2"); await B.wait_for_timeout(700); await B.keyboard.press("1"); await B.wait_for_timeout(2000)
            if not k: await shot(B, "b9_sold_alone")
            await B.evaluate("closeModal()")
        await B.wait_for_timeout(1300); t = await B.inner_text("#tlAlone"); await shot(B, "b9_cut")
        check("19a two sales with the real buttons while alone", "فاتورتين" in t and s.one("SELECT COUNT(*) n FROM invoices")["n"] == n1, t)
        w = await B.evaluate("[document.documentElement.scrollWidth,innerWidth,$('tlAlone').getBoundingClientRect().left,$('bell').getBoundingClientRect().left]")
        check("19b the top bar still fits", w[0] <= w[1] and w[3] >= 0 and w[2] >= 0, w)
        await B.reload(); await login(B); check("19c the screen opened again while alone: signs in and works", await B.evaluate("PIECES.length") > 0)
        check("20 the main one goes on selling", api.piece(C[5])["ok"])
        link.at = at; T.find = find
        await until(B, "$('tlAlone').style.display==='none'", timeout=15000); await shot(B, "b9_back")
        await until(B, "$('toast').textContent.includes('رجع الاتصال')", timeout=5000)
        check("21 back by itself, still signed in, both sales in the book", await B.evaluate("USER.role") == "owner" and s.one("SELECT COUNT(*) n FROM invoices WHERE customer_name='بيع منقطع'")["n"] == 2)
        # the main program restarted
        app._hub.sessions.clear(); await B.wait_for_timeout(2500)
        check("22 the main program opened again: nobody is asked anything", await B.evaluate("$('tlOff').style.display") != "flex" and (await B.evaluate("PYA.shift_current()"))["ok"])
        # unlinked
        await A.evaluate("openSettings('devices')"); await A.wait_for_timeout(1200); print("     modal:", await A.evaluate("$('mbg').style.display+' '+$('modal').innerText.slice(0,120)")); 
        try: await A.click("#tlBox button:has-text('فصل')", timeout=4000)
        except Exception: print("     in the way:", await A.evaluate("$('modal').innerText.slice(0,300)")); raise
        await shot(A, "a5_remove"); await A.click("#tlRm"); await A.wait_for_timeout(800)
        await until(B, "document.getElementById('tlOffB').textContent.includes('انفصل')&&document.getElementById('tlOff').style.display==='flex'", timeout=15000)
        check("23 unlinked: it knows, and the main one's list is empty", not (await A.inner_text("#tlBox")).strip())
        await B.click("#tlOffB button"); await B.wait_for_timeout(2500); await shot(B, "b11_removed")
        check("24 and offers to be prepared again", "انفصل" in await B.inner_text("#b"))
        await B.click("#f button"); await B.wait_for_timeout(500); check("25 after that it is an ordinary computer", not T.linked())
        check("26 no error on any screen", not errs, errs[:4])
        await b.close()
    print("%d/%d passed" % (OK, N), flush=True); os._exit(0 if OK == N else 1)

asyncio.run(main())
