"""Website price bar (owner, 2026-12-02): a fixed strip at the very top with the 21K gram and the gold pound, each with a light curved arrow
(up / down / flat) against the previous price. Stays on screen while scrolling, header sits under it, no sideways scroll, works on phone."""
import asyncio, json, os, shutil, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
PORT = 8791

async def main():
    data = '/tmp/tst/pbar'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    p = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', data, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/pbar.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    base = f'http://127.0.0.1:{PORT}'
    try:
        async with async_playwright() as pw:
            b = await pw.chromium.launch(executable_path='/usr/bin/google-chrome')
            for name, vp in (('desktop', dict(viewport={'width': 1440, 'height': 900})), ('phone', dict(viewport={'width': 360, 'height': 740}, is_mobile=True, has_touch=True))):
                ctx = await b.new_context(**vp); pg = await ctx.new_page(); errs = []
                pg.on('pageerror', lambda e: errs.append(str(e)))
                state = {'k': 500, 'p': -4000}
                async def route(r):
                    resp = await r.fetch(); d = await resp.json()
                    d['prices']['k21']['chg'] = state['k']; d['prices']['pound']['chg'] = state['p']
                    await r.fulfill(response=resp, body=json.dumps(d))
                await pg.route('**/api/site', route)
                await pg.goto(base + '/'); await pg.wait_for_timeout(1800)
                vis = await pg.locator('#pbar').is_visible()
                check(f'{name} 1 price bar is visible', vis)
                txt = await pg.inner_text('#pbar')
                check(f'{name} 2 shows both prices with numbers', sum(c.isdigit() for c in txt) >= 8 and 'ر.ي' in txt, txt)
                check(f'{name} 3 one arrow up (green) and one down (red)', await pg.locator('#pbar .dl.up').count() == 1 and await pg.locator('#pbar .dl.dn').count() == 1)
                await pg.mouse.wheel(0, 2500); await pg.wait_for_timeout(1200)
                r = await pg.evaluate("(()=>{const b=document.querySelector('#pbar').getBoundingClientRect(),h=document.querySelector('#hdr').getBoundingClientRect();return {bt:b.top,bh:b.height,ht:h.top,sw:document.documentElement.scrollWidth,cw:document.documentElement.clientWidth}})()")
                check(f'{name} 4 stays fixed at the top after scrolling, no sideways scroll', abs(r['bt']) < 1 and r['bh'] >= 28 and r['sw'] <= r['cw'] + 1, r)
                await pg.evaluate("window.scrollTo(0,0)"); await pg.wait_for_timeout(900)
                h = await pg.evaluate("(()=>{const b=document.querySelector('#pbar').getBoundingClientRect(),h=document.querySelector('#hdr').getBoundingClientRect();return [b.bottom,h.top]})()")
                check(f'{name} 5 header sits under the bar', abs(h[1] - h[0]) < 1.5, h)
                check(f'{name} 6 no page errors', not errs, errs)
                await ctx.close()
            # flat arrow when nothing changed
            ctx = await b.new_context(viewport={'width': 1440, 'height': 900}); pg = await ctx.new_page()
            async def flat(r):
                resp = await r.fetch(); d = await resp.json(); d['prices']['k21']['chg'] = 0; d['prices']['pound']['chg'] = 0
                await r.fulfill(response=resp, body=json.dumps(d))
            await pg.route('**/api/site', flat); await pg.goto(base + '/'); await pg.wait_for_timeout(1800)
            check('7 unchanged price: flat line, no up/down colour', await pg.locator('#pbar .dl').count() == 2 and await pg.locator('#pbar .dl.up,#pbar .dl.dn').count() == 0)
            await b.close()
    finally:
        p.terminate()
    print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
asyncio.run(main())
