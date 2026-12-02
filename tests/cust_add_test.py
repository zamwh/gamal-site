"""F3 in the invoice (owner, 2026-12-02): the customer window has «+ إضافة عميل جديد»: saves the customer and puts them on the invoice."""
import asyncio, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
async def main():
    app, api = H.make_app()
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
        pg = await b.new_page(viewport={'width': 1366, 'height': 768}); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        async def py(m, args):
            fn = getattr(api, m, None)
            return json.dumps(fn(*json.loads(args)), ensure_ascii=False, default=str) if fn else json.dumps({'ok': False, 'error': 'no ' + m})
        await pg.expose_function('__py', py); await pg.add_init_script(H.STUB)
        await pg.goto('file://' + os.path.join(H.ROOT, 'ui', 'index.html')); await pg.wait_for_timeout(300)
        await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(900)
        await pg.locator('#uPick .ua[data-u="owner"]').click(); await pg.fill('#lp', '123456'); await pg.press('#lp', 'Enter'); await pg.wait_for_timeout(1500)
        await pg.evaluate("go('sale')"); await pg.keyboard.press('F3'); await pg.wait_for_timeout(500)
        check('1 F3 shows the add-customer button', await pg.locator('#pcAdd').is_visible())
        await pg.click('#pcAdd'); await pg.wait_for_timeout(300)
        check('2 empty name: refused, window stays', await pg.locator('#pcAdd').is_visible() and await pg.input_value('#cn') == '')
        await pg.fill('#pcN', 'سالم العولقي'); await pg.fill('#pcP', '12'); await pg.click('#pcAdd'); await pg.wait_for_timeout(300)
        check('3 short phone: refused', await pg.locator('#pcAdd').is_visible() and await pg.input_value('#cp') == '')
        await pg.fill('#pcP', '0777123456'); await pg.click('#pcAdd'); await pg.wait_for_timeout(600)
        check('4 added: window closed, customer on the invoice', not await pg.locator('#pcAdd').is_visible() and await pg.input_value('#cn') == 'سالم العولقي' and '777123456' in await pg.input_value('#cp'))
        rows = await pg.evaluate("window.pywebview.api.customers('777123456').then(r=>r.data)")
        check('5 saved in the customers list', any(r['name'] == 'سالم العولقي' for r in rows), rows)
        await pg.keyboard.press('F3'); await pg.wait_for_timeout(500)
        check('6 next F3 lists him', 'سالم العولقي' in await pg.inner_text('#pcList'))
        check('7 no page errors', not errs, errs)
        await b.close()
    print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
asyncio.run(main())
