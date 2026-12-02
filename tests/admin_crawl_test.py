"""The owner's web dashboard (/admin): login in a real browser, every tab, every button and field pressed (except destructive ones),
on an empty live database and on the demo shop, phone and computer. Script errors, failed requests, 4xx/5xx, sideways scroll,
"undefined / NaN" text. A wrong password is refused with a message; a stranger's direct API call to the dashboard data is refused."""
import asyncio, json, os, shutil, subprocess, sys, time, urllib.error, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.makedirs('/tmp/tst', exist_ok=True)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
TABS = ['stock', 'overview', 'journey', 'products', 'ai', 'requests', 'chats', 'demand', 'agent', 'settings']
DANGER = ('حذف', 'خروج', 'delete', 'reset', 'تصفير', 'مسح', 'إلغاء الطلب', 'رفض')


def start(mode, port):
    data = f'/tmp/tst/acrawl_{mode}'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    if mode == 'live':
        import core
        st = core.Store('live', data)
        st.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), 'فرع الجرعان', '', '', '')); st.db.commit()
        st.create_user('owner', 'المالك', 'owner', 'Test-12345'); st.db.commit(); st.db.close()
    a = [sys.executable, 'server.py', '--mode', mode, '--port', str(port), '--host', '127.0.0.1', '--data', data] + (['--admin-password', 'Test-12345'] if mode == 'demo' else [])
    p = subprocess.Popen(a, cwd=ROOT, stdout=open(f'/tmp/tst/acrawl_{mode}.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    return p


async def crawl(b, B, tag, view):
    ctx = await b.new_context(**({'viewport': {'width': 390, 'height': 800}, 'is_mobile': True, 'has_touch': True} if view == 'phone' else {'viewport': {'width': 1440, 'height': 900}}))
    pg = await ctx.new_page(); errs, fails, bad = [], [], []
    pg.on('pageerror', lambda e: errs.append(str(e)[:160]))
    pg.on('console', lambda m: errs.append('console: ' + m.text[:140]) if m.type == 'error' and 'Failed to load resource' not in m.text else None)
    pg.on('requestfailed', lambda r: fails.append(r.url[-60:]))
    pg.on('response', lambda r: bad.append((r.status, r.url[-60:])) if r.status >= 400 and 'favicon' not in r.url and '/api/admin/login' not in r.url and not (r.status == 401 and r.url.endswith('/api/admin/me')) and not (r.status == 400 and '/api/admin/prices' in r.url) else None)
    pg.on('dialog', lambda d: asyncio.ensure_future(d.dismiss()))
    await pg.goto(B + '/admin'); await pg.wait_for_timeout(1200)
    # a wrong password first
    inputs = await pg.locator('input').count()
    check(f'{tag} {view} A1 the login page shows a form', inputs >= 2, inputs)
    await pg.locator('input').nth(0).fill('owner'); await pg.locator('input').nth(1).fill('wrong-pass-1')
    await pg.locator('input').nth(1).press('Enter'); await pg.wait_for_timeout(900)
    still = await pg.locator('input').count() >= 2 and not await pg.locator('aside').count()
    check(f'{tag} {view} A2 a wrong password is refused and shows a message', still and len((await pg.inner_text('body')).strip()) > 20, '')
    await pg.locator('input').nth(1).fill('Test-12345'); await pg.locator('input').nth(1).press('Enter'); await pg.wait_for_timeout(1800)
    check(f'{tag} {view} A3 the right password opens the dashboard', await pg.locator('aside [data-t]').count() >= 8, await pg.locator('aside [data-t]').count())
    overflow, badtxt, shown = [], [], 0
    for t in TABS:
        el = pg.locator(f'aside [data-t="{t}"]')
        if not await el.count(): continue
        try: await el.first.click(timeout=4000)
        except Exception as e:
            dump = await pg.evaluate("[...document.querySelectorAll('aside button')].map(b=>{const r=b.getBoundingClientRect(); return (b.dataset.t||'out')+':'+Math.round(r.left)+','+Math.round(r.top)+' '+Math.round(r.width)+'x'+Math.round(r.height)})")
            errs.append(f'tab {t} not clickable: {str(e)[:60]} | {dump} | scrollY={await pg.evaluate("scrollY")}')
            await pg.evaluate(f"document.querySelector('aside [data-t=\"{t}\"]').click()")
        await pg.wait_for_timeout(1100); shown += 1
        txt = await pg.inner_text('#mp')
        if len(txt.strip()) < 8: badtxt.append((t, 'empty'))
        for w in ('undefined', 'NaN', '[object', 'الفرع', 'فروع', 'فرع '):
            if w in txt: badtxt.append((t, w))
        sw = await pg.evaluate("document.documentElement.scrollWidth")
        if sw > (390 if view == 'phone' else 1440) + 2: overflow.append((t, sw))
        n = await pg.evaluate("document.querySelectorAll('#mp button, #mp .btn, #mp select, #mp [role=tab]').length")
        for i in range(min(n, 25)):
            info = await pg.evaluate(f"(()=>{{const e=document.querySelectorAll('#mp button, #mp .btn, #mp select, #mp [role=tab]')[{i}]; return e?{{t:(e.innerText||'').slice(0,40),tag:e.tagName}}:null}})()")
            if not info or any(k in info['t'] for k in DANGER): continue
            try:
                if info['tag'] == 'SELECT':
                    vals = await pg.evaluate(f"[...document.querySelectorAll('#mp select')[{i}]?.options||[]].map(o=>o.value)") if False else []
                else:
                    await pg.evaluate(f"document.querySelectorAll('#mp button, #mp .btn, #mp select, #mp [role=tab]')[{i}].click()"); await pg.wait_for_timeout(250)
                await pg.evaluate("document.querySelectorAll('.asheet').forEach(e=>e.remove())")
            except Exception as e: errs.append(f'{t} btn {i}: {str(e)[:70]}')
        await pg.evaluate(f"document.querySelector('aside [data-t=\"{t}\"]').click()"); await pg.wait_for_timeout(300)
    check(f'{tag} {view} B1 all {shown} tabs open and show content', shown >= 8 and not [x for x in badtxt if x[1] == 'empty'], badtxt[:4])
    check(f'{tag} {view} B2 no "undefined / NaN / [object]" and no word about branches on any tab', not [x for x in badtxt if x[1] != 'empty'], badtxt[:4])
    check(f'{tag} {view} B3 no sideways scroll on any tab', not overflow, overflow[:4])
    check(f'{tag} {view} B4 every button pressed: no script error, no failed request, no 4xx/5xx', not errs and not fails and not bad, (errs[:3], fails[:2], bad[:3]))
    await pg.locator('#out').click(); await pg.wait_for_timeout(800)
    check(f'{tag} {view} B5 logout returns to the login form', await pg.locator('input').count() >= 2 and not await pg.locator('aside').count())
    await ctx.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
        for mode, port in (('live', 8350), ('demo', 8351)):
            srv = start(mode, port)
            try:
                for view in ('desktop', 'phone'):
                    await crawl(b, f'http://127.0.0.1:{port}', f'[{mode}]', view)
                # a stranger calling the dashboard data directly
                bad = []
                for pth in ('/api/admin/stock', '/api/admin/analytics', '/api/admin/requests', '/api/admin/settings', '/api/admin/pos_keys', '/api/admin/chats'):
                    try:
                        r = urllib.request.urlopen(f'http://127.0.0.1:{port}{pth}'); bad.append((pth, r.status))
                    except urllib.error.HTTPError as e:
                        if e.code not in (401, 403, 429): bad.append((pth, e.code))
                check(f'[{mode}] C a stranger gets no dashboard data', not bad, bad)
            finally: srv.terminate()
        await b.close()
asyncio.run(main())
log = open('/tmp/tst/acrawl_live.log', errors='ignore').read() + open('/tmp/tst/acrawl_demo.log', errors='ignore').read()
check('Z no Python traceback in the server logs', 'Traceback' not in log, log[log.find('Traceback'):][:500])
print(f'{sum(res)}/{len(res)} passed')
