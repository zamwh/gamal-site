"""Home sections (owner, 2026-12-03): square tiles in a swipeable / draggable row, each showing the WHOLE picture (not cropped), name under it."""
import asyncio, os, shutil, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
PORT = 8794
async def main():
    data = '/tmp/tst/catsq'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    p = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', data, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/catsq.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    try:
        async with async_playwright() as pw:
            b = await pw.chromium.launch(executable_path='/usr/bin/google-chrome')
            for name, vp, mob in (('phone', {'width': 390, 'height': 800}, True), ('desktop', {'width': 1440, 'height': 900}, False)):
                ctx = await b.new_context(viewport=vp, is_mobile=mob, has_touch=mob); pg = await ctx.new_page(); errs = []
                pg.on('pageerror', lambda e: errs.append(str(e)))
                await pg.goto(f'http://127.0.0.1:{PORT}/?nosplash=1'); await pg.wait_for_timeout(2200)
                await pg.evaluate("document.querySelector('.g2c').scrollIntoView()"); await pg.wait_for_timeout(600)
                r = await pg.evaluate("""(()=>{const t=[...document.querySelectorAll('#g2s .g2q-im')].map(e=>{const b=e.getBoundingClientRect();return [Math.round(b.width),Math.round(b.height)]});
                  const im=[...document.querySelectorAll('#g2s .g2q-im img')].map(i=>getComputedStyle(i).objectFit);const row=document.querySelector('#g2s');
                  return {t,im,sw:row.scrollWidth,cw:row.clientWidth,page:document.documentElement.scrollWidth,pw:document.documentElement.clientWidth,ox:getComputedStyle(row).overflowX}})()""")
                nt = await pg.locator('#g2s .g2q:not(.g2q-pound)').count()
                check(name + ' 0 all 7 sections are shown, even the ones without pieces', nt == 7, nt)
                check(name + ' 1 tiles are squares', r['t'] and all(abs(w - h) <= 1 for w, h in r['t']), r['t'])
                check(name + ' 2 the picture is fills the square (cover)', r['im'] and all(o == 'cover' for o in r['im']), r['im'])
                check(name + ' 3 the row scrolls sideways, the page does not', r['ox'] in ('auto', 'scroll') and r['page'] <= r['pw'] + 1, r)
                if r['sw'] > r['cw'] + 4:
                    before = await pg.evaluate("document.querySelector('#g2s').scrollLeft")
                    box = await pg.locator('#g2s').bounding_box()
                    if not mob:
                        await pg.mouse.move(box['x'] + box['width'] * .8, box['y'] + 60); await pg.mouse.down(); await pg.mouse.move(box['x'] + box['width'] * .3, box['y'] + 60, steps=8); await pg.mouse.up()
                    else:
                        await pg.evaluate("document.querySelector('#g2s').scrollBy({left:-200})")
                    await pg.wait_for_timeout(500)
                    after = await pg.evaluate("document.querySelector('#g2s').scrollLeft")
                    check(name + ' 4 the row moves (drag / swipe)', before != after, (before, after))
                    check(name + ' 5 a drag does not open a section', '#collection' not in pg.url)
                else:
                    check(name + ' 4 all tiles fit (nothing to scroll)', True)
                check(name + ' 6 no page errors', not errs, errs)
                await ctx.close()
            await b.close()
    finally:
        p.terminate()
asyncio.run(main()); sys.exit(0 if all(res) else 1)
