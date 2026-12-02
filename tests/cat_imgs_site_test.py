"""The home page shows a section picture set from Telegram (catImgs): in the large tiles, the small rows and the sections panel preview."""
import asyncio, json, os, shutil, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
PORT = 8793
async def main():
    data = '/tmp/tst/catimg'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data); os.makedirs('/tmp/tst', exist_ok=True)
    p = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', data, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/catimg.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    try:
        async with async_playwright() as pw:
            b = await pw.chromium.launch(executable_path='/usr/bin/google-chrome')
            pg = await (await b.new_context(viewport={'width': 400, 'height': 800})).new_page()
            async def route(r):
                resp = await r.fetch(); d = await resp.json()
                d['catImgs'] = {k: '/media/ct_' + k + '.jpg' for k in ('sets', 'necklaces', 'rings', 'bracelets', 'chains', 'earrings', 'belts')}
                await r.fulfill(response=resp, body=json.dumps(d))
            await pg.route('**/api/site', route)
            await pg.goto(f'http://127.0.0.1:{PORT}/?nosplash=1'); await pg.wait_for_timeout(2000)
            srcs = await pg.evaluate("[...document.querySelectorAll('#g2cBig img,#g2cSm img')].map(i=>i.getAttribute('src'))")
            check('1 tiles use the Telegram pictures', srcs and all('/media/ct_' in s for s in srcs), srcs)
            prev = await pg.evaluate("[...document.querySelectorAll('#catRow a')].map(a=>a.dataset.img)")
            check('2 the sections panel previews use them', prev and all('/media/ct_' in s for s in prev), prev)
            await b.close()
    finally:
        p.terminate()
asyncio.run(main()); sys.exit(0 if all(res) else 1)
