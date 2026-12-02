"""The Liquid Glass login (owner, 2026-12-02): every active user as a glass circle; tap one, type the password, enter.
Wrong or empty password: the capsule shakes and nothing opens. Arrow keys move between users. Fits a 1366x768 laptop and a
small 1100x650 screen with no scrolling; works in light and dark."""
import asyncio, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

async def page(p, api, vw=1366, vh=768, dark=False):
    b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
    pg = await b.new_page(viewport={'width': vw, 'height': vh}); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    async def py(m, args):
        fn = getattr(api, m, None)
        return json.dumps(fn(*json.loads(args)), ensure_ascii=False, default=str) if fn else json.dumps({'ok': False, 'error': 'no ' + m})
    await pg.expose_function('__py', py); await pg.add_init_script(H.STUB)
    if dark: await pg.add_init_script("localStorage.setItem('theme','dark')")
    await pg.goto('file://' + os.path.join(H.ROOT, 'ui', 'index.html')); await pg.wait_for_timeout(300)
    await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(900)
    return b, pg, errs

async def main():
    app, api = H.make_app()
    names = [u['name'] for u in app.store.login_users()]
    async with async_playwright() as p:
        b, pg, errs = await page(p, api)
        n = await pg.locator('#uPick .ua').count()
        check(f'1 every active user is a glass circle ({n} of {len(names)})', n == len(names) and n >= 3, n)
        txt = await pg.inner_text('#uPick')
        check('1b each shows the name and the role', all(nm in txt for nm in names) and 'بائع' in txt and 'المالك' in txt, txt[:120])
        first = await pg.evaluate("document.querySelector('#uPick .ua.on')?.dataset.u")
        check('2 the first user is chosen at the start, the password capsule is there', first and await pg.locator('#lgCap #lp').is_visible())
        await pg.locator('#uPick .ua[data-u="seller"]').click(); await pg.wait_for_timeout(400)
        on = await pg.evaluate("[...document.querySelectorAll('#uPick .ua.on')].map(b=>b.dataset.u)")
        focused = await pg.evaluate("document.activeElement.id")
        who = await pg.inner_text('#lgWho')
        check('3 tapping a user selects only that one, greets them and puts the cursor in the password', on == ['seller'] and focused == 'lp' and 'بائع' in who, (on, focused, who))
        sc = await pg.evaluate("[...document.querySelectorAll('#uPick .ua')].map(b=>[b.dataset.u, getComputedStyle(b).opacity])")
        check('3b the others fade back (liquid focus on the chosen one)', all((float(o) > .9) == (u == 'seller') for u, o in sc), sc)
        await pg.locator('#lgCap .go').click(); await pg.wait_for_timeout(250)
        check('4 empty password: the capsule shakes, nothing opens', await pg.evaluate("document.querySelector('#lgCap').classList.contains('shake')")
              and await pg.evaluate("getComputedStyle(document.querySelector('#appv')).display") == 'none')
        await pg.fill('#lp', 'wrong-one'); await pg.press('#lp', 'Enter'); await pg.wait_for_timeout(600)
        check('5 wrong password: shakes, field emptied, still on the login', await pg.evaluate("document.querySelector('#lgCap').classList.contains('shake')")
              and await pg.input_value('#lp') == '' and await pg.evaluate("getComputedStyle(document.querySelector('#appv')).display") == 'none')
        await pg.locator('#uPick .ua.on').focus(); await pg.keyboard.press('ArrowLeft'); await pg.wait_for_timeout(300)
        moved = await pg.evaluate("document.querySelector('#uPick .ua.on').dataset.u")
        check('6 arrow keys move between users', moved != 'seller', moved)
        await pg.locator('#uPick .ua[data-u="owner"]').click(); await pg.fill('#lp', '123456'); await pg.press('#lp', 'Enter'); await pg.wait_for_timeout(1500)
        check('7 the right password opens the program as that user', await pg.evaluate("getComputedStyle(document.querySelector('#appv')).display") != 'none'
              and await pg.evaluate("getComputedStyle(document.querySelector('#login')).display") == 'none')
        check('7b no script errors', not errs, errs[:3])
        await b.close()
        for vw, vh, dark in ((1366, 768, False), (1100, 650, False), (1920, 1080, True)):
            b, pg, errs = await page(p, api, vw, vh, dark)
            g = await pg.evaluate("""(()=>{const c=document.querySelector('#login .box.lg').getBoundingClientRect(); const cap=document.querySelector('#lgCap').getBoundingClientRect();
                const av=[...document.querySelectorAll('#uPick .ua')].map(b=>b.offsetTop);
                return {top:c.top, bottom:c.bottom, left:c.left, right:c.right, capIn: cap.bottom<=c.bottom && cap.top>=c.top, rows:new Set(av.map(Math.round)).size,
                        sw:document.documentElement.scrollWidth, sh:document.documentElement.scrollHeight, bf:getComputedStyle(document.querySelector('#login .box.lg')).backdropFilter}})()""")
            ok = g['top'] >= 0 and g['bottom'] <= vh and g['left'] >= 0 and g['right'] <= vw and g['capIn'] and g['sw'] <= vw and g['rows'] == 1
            check(f'8 {vw}x{vh}{" dark" if dark else ""}: the card fits the screen, users in one row, no scrolling', ok, g)
            check(f'8b {vw}x{vh}: real glass (blur behind the card)', 'blur' in (g['bf'] or ''), g['bf'])
            await b.close()
asyncio.run(main())
print(f'{sum(res)}/{len(res)} passed')
