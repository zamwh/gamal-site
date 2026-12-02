"""Liquid Glass lens (owner, 2026-12-02): a glass lens slides to the chosen item in the side nav, tabs, segments and pills."""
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
        info = await pg.evaluate("""()=>{const r=document.querySelector('.rail'),l=r.querySelector(':scope > .lens'),on=r.querySelector('a.on');
          return {has:!!l,show:l&&l.classList.contains('show'),on:on&&on.dataset.v,lt:l&&parseFloat(l.style.top),ot:on&&on.offsetTop,lh:l&&parseFloat(l.style.height),oh:on&&on.offsetHeight}}""")
        check('1 side nav has a lens on the active item', info['has'] and info['show'] and abs(info['lt'] - (info['ot'] - 1)) < 1.5 and info['lh'] > info['oh'], info)
        links = await pg.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.dataset.v)")
        tgt = [v for v in links if v != info['on']][0]
        await pg.evaluate(f"go('{tgt}')"); await pg.wait_for_timeout(800)
        i2 = await pg.evaluate("""()=>{const r=document.querySelector('.rail'),l=r.querySelector(':scope > .lens'),on=r.querySelector('a.on');
          return {on:on.dataset.v,lt:parseFloat(l.style.top),ot:on.offsetTop,n:r.querySelectorAll('.lens').length}}""")
        check('2 lens follows the chosen page, only one lens', i2['on'] == tgt and abs(i2['lt'] - (i2['ot'] - 1)) < 1.5 and i2['n'] == 1, i2)
        sty = await pg.evaluate("(()=>{const l=document.querySelector('.rail .lens');const c=getComputedStyle(l);return [c.backdropFilter||c.webkitBackdropFilter,c.pointerEvents,c.opacity]})()")
        check('3 clear glass (no blur over the item), no pointer capture, visible', (not sty[0] or sty[0] == 'none') and sty[1] == 'none' and sty[2] == '1', sty)
        n = await pg.evaluate("document.querySelectorAll('.seg,.tabs,.pills').length")
        seg = await pg.evaluate("""()=>{document.body.insertAdjacentHTML('beforeend','<div class="seg" id="tseg" style="position:fixed;top:10px;left:10px;width:300px"><span class="on">أ</span><span>ب</span><span>ج</span></div>');
          return new Promise(r=>setTimeout(()=>{const s=document.getElementById('tseg');const a=s.querySelector('.lens');const x0=parseFloat(a.style.left);
            s.children[1].click();s.children[0].classList.remove('on');s.children[1].classList.add('on');
            setTimeout(()=>r({x0,x1:parseFloat(s.querySelector('.lens').style.left),on:s.children[1].offsetLeft}),700)},400))}""")
        check('4 segment lens slides to the new choice', seg['x1'] != seg['x0'] and abs(seg['x1'] - (seg['on'] - 5)) < 1.5, seg)
        check('5 no page errors', not errs, errs)
        await b.close()
    print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
asyncio.run(main())
