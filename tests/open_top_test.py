"""Opening or refreshing the site always lands at the top of the home page, never on the all-pieces page or a restored scroll."""
import asyncio, os, shutil, subprocess, sys, time
sys.path.insert(0, '/home/claude/gamal_pos')
from playwright.async_api import async_playwright
import core
ROOT = '/home/claude/gamal_pos'; DATA = '/tmp/tst/data_top'; PORT = 8101
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA); os.makedirs('/tmp/tst', exist_ok=True)
core.Store('demo', DATA).close()
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/srv_top.log', 'w'), stderr=subprocess.STDOUT)
time.sleep(3)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else i)
async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
        for W, H in ((1440, 900), (390, 844)):
            pg = await (await b.new_context(viewport={'width': W, 'height': H}, is_mobile=W < 500)).new_page()
            base = f'http://127.0.0.1:{PORT}/?nosplash=1'
            await pg.goto(base + '#collections'); await pg.wait_for_timeout(2500)
            st = await pg.evaluate("({y: scrollY, h: location.hash, pg: document.querySelector('.page.on').id})")
            check(f'{W}: opening a link that ends with #collections lands on the home top', st['y'] <= 2 and st['h'] == '' and st['pg'] == 'pg-home', st)
            await pg.evaluate("window.scrollTo({top: 1800, behavior: 'instant'})"); await pg.wait_for_timeout(500)
            check(f'{W}: scrolled down', (await pg.evaluate('scrollY')) > 800)
            await pg.reload(); await pg.wait_for_timeout(2500)
            check(f'{W}: refresh returns to the top, not the old scroll position', (await pg.evaluate('scrollY')) <= 2, await pg.evaluate('scrollY'))
            await pg.goto('about:blank'); await pg.goto(base + '#bride'); await pg.wait_for_timeout(2000)
            st = await pg.evaluate("({y: scrollY, pg: document.querySelector('.page.on').id})")
            check(f'{W}: any other leftover page address also opens the home page', st['pg'] == 'pg-home' and st['y'] <= 2, st)
            code = (await pg.evaluate("fetch('/api/site').then(r => r.json()).then(j => ((j.pieces || [])[0] || {}).code || '').catch(() => '')")) or 'A000001'
            if code:
                await pg.goto('about:blank'); await pg.goto(base + '#p-' + code); await pg.wait_for_timeout(2000)
                check(f'{W}: a link to one piece still opens that piece', (await pg.evaluate("document.querySelector('.page.on').id")) == 'pg-piece')
        await b.close()
try: asyncio.run(m())
finally: srv.terminate()
print('SUMMARY %d / %d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
