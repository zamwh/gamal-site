"""Login by picking a name (no typing of 'owner'); drawer cash hidden; closing a shift needs a manager password."""
import asyncio, sys
from playwright.async_api import async_playwright
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
import pos_harness as H
res = []
def check(n, ok, extra=''):
    res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else extra)
async def m():
    app, api = H.make_app(shift=False)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 1366, "height": 768}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        async def py(mm, args):
            import json
            fn = getattr(api, mm, None)
            return json.dumps(fn(*json.loads(args)), ensure_ascii=False, default=str) if fn else json.dumps({"ok": False, "error": "no " + mm})
        await pg.expose_function("__py", py); await pg.add_init_script(H.STUB)
        import os; await pg.goto("file://" + os.path.join(H.ROOT, "ui", "index.html")); await pg.wait_for_timeout(300)
        await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(800)
        n = await pg.locator("#uPick button").count()
        check('1 names are shown to pick from', n >= 4, n)
        await pg.locator("#uPick button", has_text="بائع").first.click()
        check('2 picking a name fills the user', await pg.input_value('#lu') == 'seller', await pg.input_value('#lu'))
        await pg.fill('#lp', '123456'); await pg.press('#lp', 'Enter'); await pg.wait_for_timeout(1200)
        txt = await pg.inner_text('#kpis')
        check('3 no drawer cash on the sale screen', 'الدرج' not in txt, txt)
        await pg.evaluate("go && go('shifts')") if False else None
        await pg.evaluate("api('shift_open',100)"); await pg.wait_for_timeout(300)
        await pg.evaluate("go('shifts')"); await pg.wait_for_timeout(900)
        body = await pg.inner_text('#shiftBox')
        check('4 shift box shows no expected cash', 'الدرج' not in body and 'المتوقع' not in body, body)
        await pg.fill('#shP', 'wrong'); await pg.evaluate("closeShift().catch(()=>0)"); await pg.wait_for_timeout(400)
        check('5 wrong password keeps the shift open', api.shift_current()['data'] is not None)
        await pg.fill('#shP', '123456'); await pg.evaluate("closeShift().catch(()=>0)"); await pg.wait_for_timeout(500)
        check('6 right manager password closes it', api.shift_current()['data'] is None)
        check('7 no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(m()); print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
