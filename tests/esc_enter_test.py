"""Esc closes / Enter confirms (owner, 2026-12-02), in the POS and on the website."""
import asyncio, json, os, shutil, subprocess, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
PORT = 8792

async def pos():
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
        await pg.evaluate("go('sale')")
        shown = lambda: pg.evaluate("document.getElementById('mbg').style.display==='flex'")
        await pg.keyboard.press('F3'); await pg.wait_for_timeout(400)
        check('POS 1 F3 opens the customer window', await shown())
        await pg.keyboard.press('Escape'); await pg.wait_for_timeout(200)
        check('POS 2 Esc closes it', not await shown())
        await pg.keyboard.press('F3'); await pg.wait_for_timeout(400)
        await pg.fill('#pcN', 'عبدالله'); await pg.fill('#pcP', '0777000111'); await pg.press('#pcP', 'Enter'); await pg.wait_for_timeout(400)
        check('POS 3 Enter in the window confirms (customer on the invoice, window closed)', not await shown() and await pg.input_value('#cn') == 'عبدالله')
        await pg.keyboard.press('F2'); await pg.wait_for_timeout(300); await pg.keyboard.press('Escape'); await pg.wait_for_timeout(200)
        check('POS 4 Esc closes any other window too (F2)', not await shown())
        await pg.fill('#scan', 'abc'); await pg.focus('#scan'); await pg.keyboard.press('Escape'); await pg.wait_for_timeout(200)
        check('POS 5 Esc with no window clears the search box', await pg.input_value('#scan') == '')
        check('POS 6 no page errors', not errs, errs)
        await b.close()

async def site():
    data = '/tmp/tst/escent'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    pr = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', data, '--admin-password', 'Test-12345'], cwd=H.ROOT, stdout=open('/tmp/tst/escent.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
            pg = await b.new_page(viewport={'width': 1440, 'height': 900}); errs = []
            pg.on('pageerror', lambda e: errs.append(str(e)))
            await pg.goto(f'http://127.0.0.1:{PORT}/#collections'); await pg.wait_for_timeout(1800)
            cls = lambda sel: pg.evaluate(f"document.querySelector('{sel}').classList.contains('open')")
            await pg.evaluate("openChat()"); await pg.wait_for_timeout(500)
            check('SITE 1 chat opens', await cls('#chat'))
            await pg.keyboard.press('Escape'); await pg.wait_for_timeout(300)
            check('SITE 2 Esc closes the chat', not await cls('#chat'))
            await pg.evaluate("document.getElementById('modal').innerHTML='<h3>x</h3><button class=\"btn g\" id=\"tOk\" onclick=\"window.__ok=1\">تأكيد</button>';document.getElementById('modal').classList.add('open');document.getElementById('ov').classList.add('open')")
            await pg.evaluate('document.activeElement&&document.activeElement.blur()'); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(200)
            check('SITE 3 Enter presses the main button of the window', await pg.evaluate("window.__ok===1"))
            await pg.keyboard.press('Escape'); await pg.wait_for_timeout(300)
            check('SITE 4 Esc closes the window', not await cls('#modal'))
            await pg.evaluate("document.querySelector('[data-cats]').click()"); await pg.wait_for_timeout(500)
            opened = await cls('#catp'); await pg.keyboard.press('Escape'); await pg.wait_for_timeout(300)
            check('SITE 5 categories panel opens and Esc closes it', opened and not await cls('#catp'))
            code = await pg.evaluate("(document.querySelector('a[href^=\"#p-\"]')||{}).getAttribute&&document.querySelector('a[href^=\"#p-\"]').getAttribute('href')")
            if code:
                await pg.evaluate(f"location.hash='{code}'"); await pg.wait_for_timeout(1200)
                await pg.keyboard.press('Escape'); await pg.wait_for_timeout(1000)
                check('SITE 6 Esc on a piece page goes back', not (await pg.evaluate("location.hash")).startswith('#p-'), await pg.evaluate("location.hash"))
            check('SITE 7 no page errors', not errs, errs)
            await b.close()
    finally: pr.terminate()

async def main():
    await pos(); await site()
    print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
asyncio.run(main())
