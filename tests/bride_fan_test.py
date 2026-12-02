"""«طقمك» in the bride builder (owner, 2026-12-02): the fan of cards never gets crowded however many pieces are picked. A strip you swipe;
the card that reaches the middle comes to the front and grows; on a computer the card under the mouse lifts a little."""
import asyncio, os, shutil, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
PORT = 8793
FRONT = """(()=>{const b=document.querySelector('#bset'),cr=b.getBoundingClientRect(),m=cr.left+cr.width/2;let best=null,bd=1e9;
 [...b.querySelectorAll('img')].forEach((im,i)=>{const r=im.getBoundingClientRect(),d=Math.abs(r.left+r.width/2-m);if(d<bd){bd=d;best=i}});
 const z=[...b.querySelectorAll('img')].map(im=>+im.style.zIndex||0),sc=[...b.querySelectorAll('img')].map(im=>parseFloat(im.style.scale)||1);
 return {mid:best,topz:z.indexOf(Math.max(...z)),topsc:sc.indexOf(Math.max(...sc)),n:z.length,sw:b.scrollWidth,cw:b.clientWidth,docw:document.documentElement.scrollWidth,vw:document.documentElement.clientWidth}})()"""

async def run(b, name, vp, touch):
    ctx = await b.new_context(**vp); pg = await ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    await pg.goto(f'http://127.0.0.1:{PORT}/?nosplash=1'); await pg.wait_for_timeout(2200); await pg.evaluate("location.hash='#bride'"); await pg.wait_for_timeout(1800)
    for _ in range(3):
        await pg.evaluate("document.querySelectorAll('#bGrid [data-pick]:not(.sel):not(.rsv)')[0]?.click()"); await pg.wait_for_timeout(700)
    f = await pg.evaluate(FRONT)
    check(f'{name} 1 three cards: the middle one is in front and biggest', f['n'] == 3 and f['topz'] == f['mid'] and f['topsc'] == f['mid'], f)
    for _ in range(30):
        await pg.evaluate("(()=>{const c=[...document.querySelectorAll('#bGrid [data-pick]:not(.sel):not(.rsv)')];if(c.length)c[0].click();else document.getElementById('bNext')?.click()})()"); await pg.wait_for_timeout(500)
    await pg.wait_for_timeout(900)
    f = await pg.evaluate(FRONT)
    check(f'{name} 2 many picks ({f["n"]}): the strip scrolls instead of piling up, no sideways page scroll', f['n'] >= 6 and f['sw'] > f['cw'] and f['docw'] <= f['vw'] + 1, f)
    check(f'{name} 3 the newest card was brought to the middle and is in front', f['mid'] == f['n'] - 1 and f['topz'] == f['mid'], f)
    await pg.evaluate("document.querySelector('#bset').scrollTo({left:0,behavior:'instant'})"); await pg.wait_for_timeout(500)
    f0 = await pg.evaluate(FRONT)
    check(f'{name} 4 swiped to the start: the first card is now the front one', f0['mid'] == 0 and f0['topz'] == 0 and f0['topsc'] == 0, f0)
    await pg.evaluate("(()=>{const b=document.querySelector('#bset');const im=b.querySelectorAll('img')[4];b.scrollTo({left:im.offsetLeft+im.offsetWidth/2-b.clientWidth/2,behavior:'instant'})})()"); await pg.wait_for_timeout(500)
    f4 = await pg.evaluate(FRONT)
    check(f'{name} 5 swiped to the 5th: it comes to the front', f4['mid'] == 4 and f4['topz'] == 4, f4)
    if not touch:
        box = await pg.evaluate("(()=>{const r=[...document.querySelectorAll('#bset img')][4].getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})()")
        await pg.mouse.move(box[0], box[1]); await pg.wait_for_timeout(450)
        t = await pg.evaluate("getComputedStyle([...document.querySelectorAll('#bset img')][4]).translate")
        check(f'{name} 6 the card under the mouse lifts a little', t.split(' ')[-1].startswith('-') , t)
        await pg.mouse.move(5, 5); await pg.wait_for_timeout(450)
        t2 = await pg.evaluate("getComputedStyle([...document.querySelectorAll('#bset img')][4]).translate")
        check(f'{name} 7 …and goes back when the mouse leaves', t2 in ('none', '0px', '0px 0px'), t2)
        await pg.click('.bs-n'); await pg.wait_for_timeout(700)
        f5 = await pg.evaluate(FRONT)
        check(f'{name} 8 the arrow moves one card', f5['mid'] == 5, f5)
    n = await pg.evaluate("document.querySelectorAll('#bSum .li').length")
    check(f'{name} 9 the list under the cards is intact ({n} rows)', n == f['n'])
    check(f'{name} 10 no page errors', not errs, errs)
    await ctx.close()

async def main():
    data = '/tmp/tst/bfan'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    pr = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', data, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/bfan.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
            await run(b, 'desktop', dict(viewport={'width': 1440, 'height': 900}), False)
            await run(b, 'phone', dict(viewport={'width': 390, 'height': 800}, is_mobile=True, has_touch=True), True)
            await b.close()
    finally: pr.terminate()
    print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
asyncio.run(main())
