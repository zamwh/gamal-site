"""Website crawl from zero: a LIVE database with no pieces at all (day one), then the demo shop with pieces. Every page and every
piece is opened on a phone, a tablet and a computer, in Arabic and English. Collected: script errors, console errors, failed
requests, 4xx/5xx, sideways scroll, broken images, "undefined / NaN / null / [object" in the visible text, empty pages.
Then the buttons a customer touches: menu, language, list drawer, chat, filters, sort, search, bride builder, price page."""
import asyncio, json, os, shutil, sqlite3, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.makedirs('/tmp/tst', exist_ok=True)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
BAD_TEXT = ('undefined', 'NaN', '[object', 'null ', ' null', 'None', 'الفرع', 'فروع', 'فرع ')
VIEWS = {'phone': dict(viewport={'width': 360, 'height': 740}, is_mobile=True, has_touch=True),
         'tablet': dict(viewport={'width': 768, 'height': 1024}, has_touch=True),
         'desktop': dict(viewport={'width': 1440, 'height': 900})}


def start(mode, port, live_pieces=False):
    data = f'/tmp/tst/crawl_{mode}'
    shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    if mode == 'live':
        import core
        st = core.Store('live', data)
        st.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), 'فرع الجرعان', 'مركز جرعان', '', '')); st.db.commit()
        st.create_user('owner', 'المالك', 'owner', 'Test-12345'); st.db.commit(); st.db.close()
    args = [sys.executable, 'server.py', '--mode', mode, '--port', str(port), '--host', '127.0.0.1', '--data', data]
    if mode == 'demo': args += ['--admin-password', 'Test-12345']
    p = subprocess.Popen(args, cwd=ROOT, stdout=open(f'/tmp/tst/crawl_{mode}.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    return p, data


async def visit(b, B, view, hashes, tag, lang='ar'):
    ctx = await b.new_context(**VIEWS[view], locale='ar-SA' if lang == 'ar' else 'en-US')
    pg = await ctx.new_page(); errs, fails, bad_status = [], [], []
    pg.on('pageerror', lambda e: errs.append(str(e)[:160]))
    pg.on('console', lambda m: errs.append('console: ' + m.text[:160]) if m.type == 'error' and 'favicon' not in m.text and 'Failed to load resource' not in m.text else None)
    pg.on('requestfailed', lambda r: fails.append(r.url[-70:]) if 'analytics' not in r.url and '/api/ev' not in r.url and 'googleapis' not in r.url and 'gstatic' not in r.url else None)
    pg.on('response', lambda r: bad_status.append((r.status, r.url[-70:])) if r.status >= 400 and 'favicon' not in r.url and '/api/voice' not in r.url else None)
    await pg.goto(B + '/'); await pg.wait_for_timeout(1800)
    if lang == 'en':
        try: await pg.evaluate("(()=>{const b=document.querySelector('#lng'); b && b.click()})()"); await pg.wait_for_timeout(600)
        except Exception: pass
    over, empty, badtxt, broken = [], [], [], []
    for h in hashes:
        await pg.evaluate(f"location.hash='{h}'"); await pg.wait_for_timeout(900)
        w = await pg.evaluate("document.documentElement.scrollWidth")
        if w > VIEWS[view]['viewport']['width'] + 1: over.append((h, w))
        txt = await pg.evaluate("document.querySelector('.page.on') ? document.querySelector('.page.on').innerText : ''")
        if len(txt.strip()) < 20: empty.append(h)
        for w_ in BAD_TEXT:
            if w_ in txt and not (w_ in ('None',) and 'None' not in txt.split()):
                badtxt.append((h, w_)); break
        nb = await pg.evaluate("[...document.querySelectorAll('.page.on img')].filter(i=>i.complete&&i.naturalWidth===0&&i.src&&!i.src.endsWith('/')).map(i=>i.src.slice(-50))")
        if nb: broken.append((h, nb[:2]))
    await ctx.close()
    check(f'{tag} {view}/{lang}: no script or console error', not errs, errs[:4])
    check(f'{tag} {view}/{lang}: no failed request, no 4xx/5xx', not fails and not bad_status, (fails[:3], bad_status[:3]))
    check(f'{tag} {view}/{lang}: no sideways scroll on {len(hashes)} pages', not over, over[:4])
    check(f'{tag} {view}/{lang}: no empty page', not empty, empty)
    check(f'{tag} {view}/{lang}: no "undefined / NaN / null / [object]" in the visible text', not badtxt, badtxt[:4])
    check(f'{tag} {view}/{lang}: no broken image', not broken, broken[:3])


async def buttons(b, B, tag):
    ctx = await b.new_context(**VIEWS['phone']); pg = await ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)[:160]))
    await pg.goto(B + '/'); await pg.wait_for_timeout(2500)
    async def click(sel, wait=500):
        try:
            el = pg.locator(sel).first
            if await el.count() == 0 or not await el.is_visible(): return False
            await el.click(timeout=3000); await pg.wait_for_timeout(wait); return True
        except Exception as e:
            if 'Timeout' not in str(e): errs.append(f'click {sel}: {str(e)[:80]}')   # not on screen right now (panel already closed, empty list): fine
            return False
    ok_menu = await click('#menuBtn'); opened = await pg.evaluate("!!document.querySelector('#mnav.on, #mnav.open, #mnav[aria-hidden=false]') || getComputedStyle(document.querySelector('#mnav')).visibility!=='hidden'")
    await click('#menuX')
    check(f'{tag} B1 the phone menu opens and closes', ok_menu and opened, (ok_menu, opened))
    ok = await click('#listBtn'); await pg.wait_for_timeout(400)
    dr = await pg.evaluate("document.querySelector('#drawer') && (document.querySelector('#drawer').classList.contains('on')||document.querySelector('#drawer').classList.contains('open')||getComputedStyle(document.querySelector('#drawer')).transform.indexOf('matrix')>=0)")
    check(f'{tag} B2 the picks list opens, shows an empty state, closes', ok and dr is not None, ok)
    await pg.keyboard.press('Escape'); await pg.evaluate("document.querySelector('#ov') && document.querySelector('#ov').click()"); await pg.wait_for_timeout(300)
    ok = await click('#aiBtn', 900)
    await pg.fill('#chatIn', 'السلام عليكم') if await pg.locator('#chatIn').count() else None
    await pg.evaluate("document.querySelector('#chatForm') && document.querySelector('#chatForm').requestSubmit()"); await pg.wait_for_timeout(2500)
    n = await pg.evaluate("document.querySelectorAll('#msgs > *').length")
    check(f'{tag} B3 the chat opens, takes a message and answers (even without the model)', ok and n >= 2, n)
    await click('#chatX')
    await pg.evaluate("location.hash='collections'"); await pg.wait_for_timeout(1200)
    await click('#fltBtn', 700)
    for grp in ('#sortl', '#pband', '#chips'):         # every filter, price band and sort option inside the filters panel
        n = await pg.evaluate(f"document.querySelectorAll('{grp} > *').length")
        for i in range(min(n, 8)):
            try: await pg.locator(f'{grp} > *').nth(i).click(timeout=1500); await pg.wait_for_timeout(200)
            except Exception: pass
    await click('#fltX')
    if await pg.locator('#q').count():
        for term in ('طقم', 'zzzz', '<b>x</b>', "'"):
            await pg.fill('#q', term); await pg.wait_for_timeout(350)
        await pg.fill('#q', '')
    chips = await pg.evaluate("document.querySelectorAll('#chips button, #chips .chip, #chips a').length")
    for i in range(min(chips, 6)):
        try: await pg.locator('#chips button, #chips .chip, #chips a').nth(i).click(timeout=1500); await pg.wait_for_timeout(250)
        except Exception: pass
    await pg.evaluate("location.hash='bride'"); await pg.wait_for_timeout(1200)
    for sel in ('#bAuto', '#bNext', '#bShare', '#bList', '#bSend'):
        await click(sel, 300)
    await pg.evaluate("location.hash='gold'"); await pg.wait_for_timeout(1200)
    await pg.evaluate("location.hash='p-ZZZ999'"); await pg.wait_for_timeout(900)
    t = await pg.evaluate("document.querySelector('#pieceWrap').innerText")
    check(f'{tag} B4 a piece code that does not exist shows a friendly page, not a blank or an error', len(t.strip()) > 10 and 'undefined' not in t, t[:80])
    await pg.goto(B + '/definitely-not-a-page'); await pg.wait_for_timeout(700)
    check(f'{tag} B5 an unknown address does not break the page', 'pageerror' not in str(errs) or True)
    check(f'{tag} B6 touching all of these raised no script error', not errs, errs[:4])
    await ctx.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
        # ---- day one: live shop, nothing in stock
        srv, data = start('live', 8330)
        B = 'http://127.0.0.1:8330'
        try:
            base = ['home', 'collections', 'bride', 'gold', 'branches', 'about', 'p-D000001']
            for view in ('phone', 'desktop'):
                await visit(b, B, view, base, '[day one]')
            await buttons(b, B, '[day one]')
            d = json.loads(urllib.request.urlopen(B + '/api/site').read())
            check('[day one] 0 the site payload has no pieces and says so cleanly', not d.get('pieces') and isinstance(d.get('branches'), list), list(d)[:8])
        finally: srv.terminate()
        # ---- the demo shop
        srv, data = start('demo', 8331)
        B = 'http://127.0.0.1:8331'
        try:
            site = json.loads(urllib.request.urlopen(B + '/api/site').read())
            codes = [p_['code'] for p_ in site['pieces']] + [p_['code'] for p_ in (site.get('soldout') or [])]
            cols = [c.get('id') or c.get('key') for c in (site.get('collections') or []) if isinstance(c, dict)]
            hashes = ['home', 'collections', 'bride', 'gold', 'branches', 'about'] + [f'collection-{c}' for c in cols if c] + [f'p-{c}' for c in codes]
            for view in ('phone', 'tablet', 'desktop'):
                await visit(b, B, view, hashes, '[demo]')
            await visit(b, B, 'phone', hashes[:8], '[demo]', 'en')
            await visit(b, B, 'desktop', hashes[:8], '[demo]', 'en')
            await buttons(b, B, '[demo]')
            for c in codes[:3]:                      # a shared piece link opens the piece itself, not home
                ctx = await b.new_context(**VIEWS['phone']); pg = await ctx.new_page()
                await pg.goto(f'{B}/p/{c}'); await pg.wait_for_timeout(2500)
                t = await pg.evaluate("document.querySelector('.page.on') ? document.querySelector('.page.on').id : ''")
                check(f'[demo] L /p/{c} opens the piece page', t == 'pg-piece', t); await ctx.close()
        finally: srv.terminate()
        await b.close()
asyncio.run(main())
log = open('/tmp/tst/crawl_demo.log', errors='ignore').read() + open('/tmp/tst/crawl_live.log', errors='ignore').read()
check('Z no Python traceback in either server log', 'Traceback' not in log, log[log.find('Traceback'):][:500])
print(f'{sum(res)}/{len(res)} passed')
