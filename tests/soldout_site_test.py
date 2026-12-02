import asyncio, json, os, subprocess, sys, time, shutil
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = '/tmp/tst/data10'; PORT = 8096; shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/srv10.log', 'w'), stderr=subprocess.STDOUT); time.sleep(3)
import sqlite3; c = sqlite3.connect(DATA + '/demo.db'); c.execute("INSERT OR REPLACE INTO settings VALUES ('storefront', '{\"only\": false}')"); c.commit(); c.close()
import urllib.request
k = None
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, str(i)[:160])
async def m():
    # sell D000002 through the POS channel
    import http.cookiejar
    cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    def call(path, d=None, o=None):
        r = urllib.request.Request(f'http://127.0.0.1:{PORT}' + path, json.dumps(d).encode() if d is not None else None, {'Content-Type': 'application/json'})
        return json.loads((o or urllib.request.build_opener()).open(r).read())
    call('/api/admin/login', {'username': 'owner', 'password': 'Test-12345'}, op)
    k1 = call('/api/admin/pos_keys', o=op)[0]['key']
    call('/api/pos/sync', {'key': k1, 'sales': [{'ref': 'Z1', 'codes': ['D000002'], 'customer': 'z'}]})
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome'); pg = await b.new_page(viewport={'width': 1300, 'height': 800}); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto(f'http://127.0.0.1:{PORT}/'); await pg.wait_for_timeout(3000); await pg.evaluate("location.hash='collections'"); await pg.wait_for_timeout(2000)
        n = await pg.locator('#pg-collections .card.soldout').count()
        check('1 sold card shown in the grid', n == 1, n)
        txt = await pg.locator('#pg-collections .card.soldout').first.inner_text()
        check('2 says out of stock', 'نفذ من المخزون' in txt, txt)
        gs = await pg.evaluate("getComputedStyle(document.querySelector('#pg-collections .card.soldout .ph img')).filter")
        check('3 photo is grey', 'grayscale' in gs, gs)
        first = await pg.evaluate("document.querySelector('#pg-collections .card').classList.contains('soldout')")
        check('4 sold card is last, not first', not first)
        await pg.goto(f'http://127.0.0.1:{PORT}/#p-D000002'); await pg.wait_for_timeout(1500)
        t = await pg.inner_text('#pieceWrap')
        check('4b sold card has no price', await pg.evaluate("!/\\d{3}/.test(document.querySelector('#pg-collections .card.soldout .pr').innerText)"))
        check('5 sold piece page says out of stock, no buy button', 'نفذ من المخزون' in t and 'اشترها' not in t and await pg.locator('#pieceWrap .price').count() == 0, t[:120])
        check('6 no script errors', not errs, errs[:3]); await b.close()
try: asyncio.run(m())
finally: srv.terminate()
print('%d/%d' % (sum(res), len(res)))
