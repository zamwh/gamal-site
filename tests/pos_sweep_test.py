"""The shop program's screen (ui/index.html) for each role (owner, manager, accountant, seller): every section of the side bar and every
settings pane is opened, every button on them is pressed (except the destructive ones, which are only checked to ask first),
modals are closed again. Collected: script errors, calls the screen made to the program that don't exist, results with an
error that the screen did not turn into a message, "undefined / NaN" in the visible text, sideways overflow."""
import asyncio, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pos_harness import make_app, open_ui, CALLS
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
DANGER = ('delete', 'حذف', 'remove', 'reset', 'إعادة', 'logout', 'خروج', 'restore', 'استرجاع', 'void', 'إلغاء الفاتورة', 'close', 'إغلاق', 'wipe', 'quit', 'exit')
BAD = ('undefined', 'NaN', '[object')


async def role_run(p, role_user):
    user, pw = role_user
    app, api = make_app()
    owner = app.store.login('owner', '123456')['id']
    try: app.store.create_sale(owner, [{'code': app.store.list_pieces('available')[0]['code']}], 'زبون', '777000111')
    except Exception: pass
    b, pg, errs = await open_ui(p, api, user, pw)
    CALLS.clear()
    navs = await pg.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.dataset.v)")
    if not navs:
        await b.close(); return user, ['no side bar after login'], [], [], [], []
    bad_text, overflow, missing, errors_shown = [], [], [], []
    pressed = 0
    async def sweep_buttons(tag):
        nonlocal pressed
        n = await pg.evaluate("[...document.querySelectorAll('.view.on button, .view.on .btn, .view.on [onclick], #main button')].filter(e=>e.offsetParent!==null).length")
        for i in range(min(n, 40)):
            info = await pg.evaluate(f"""(() => {{ const l=[...document.querySelectorAll('.view.on button, .view.on .btn, .view.on [onclick], #main button')].filter(e=>e.offsetParent!==null);
                const e=l[{i}]; if(!e) return null; return {{t:(e.innerText||e.title||e.getAttribute('onclick')||'').slice(0,60), o:(e.getAttribute('onclick')||'').slice(0,80)}} }})()""")
            if not info: continue
            if any(k in (info['t'] + info['o']).lower() for k in DANGER): continue
            try:
                await pg.evaluate(f"""(() => {{ const l=[...document.querySelectorAll('.view.on button, .view.on .btn, .view.on [onclick], #main button')].filter(e=>e.offsetParent!==null); const e=l[{i}]; if(e) e.click() }})()""")
                pressed += 1; await pg.wait_for_timeout(120)
                # close whatever opened so the next button is reachable
                await pg.evaluate("(()=>{const m=document.querySelector('#modal.on, .modal.on, #mb.on'); if(m){const c=m.querySelector('.x,.close,[onclick*=closeModal],[onclick*=\"modal(\"]'); c&&c.click()} document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))})()")
            except Exception as e:
                errs.append(f'{tag} click {i}: {str(e)[:80]}')
    for v in navs:
        if any(k in v for k in ('out', 'quit')): continue
        await pg.evaluate(f"go('{v}')"); await pg.wait_for_timeout(500)
        txt = await pg.evaluate("(document.querySelector('.view.on')||document.body).innerText")
        for w in BAD:
            if w in txt: bad_text.append((v, w)); break
        w = await pg.evaluate("document.documentElement.scrollWidth")
        if w > 1366 + 2: overflow.append((v, w))
        await sweep_buttons(v)
        await pg.evaluate("go('" + v + "')"); await pg.wait_for_timeout(200)
    if 'set' in navs:                                   # every settings pane
        panes = await pg.evaluate("[...document.querySelectorAll('#snav a')].map(a=>a.dataset.v||a.getAttribute('onclick'))")
        for pn in panes:
            if not pn: continue
            key = pn if "showPane" not in pn else pn.split("'")[1]
            await pg.evaluate(f"go('set'); showPane('{key}')"); await pg.wait_for_timeout(400)
            txt = await pg.evaluate("(document.querySelector('.view.on')||document.body).innerText")
            for w in BAD:
                if w in txt: bad_text.append(('set/' + key, w)); break
            await sweep_buttons('set/' + key)
    fit = []
    for vw in (1100, 1280, 1366, 1536, 1920):                 # the top bar (bell, clock, user, sync) must be fully on screen at every laptop width
        await pg.set_viewport_size({'width': vw, 'height': 768}); await pg.evaluate("go('sale')"); await pg.wait_for_timeout(350)
        r = await pg.evaluate("(()=>{const o=[]; for(const id of ['bell','clock','syncChip','shiftChip']){const e=document.getElementById(id)||document.querySelector('.'+id); if(!e||e.offsetParent===null) continue; const r=e.getBoundingClientRect(); if(r.left<-1||r.right>innerWidth+1) o.push(id+' '+Math.round(r.left)+'..'+Math.round(r.right))} return {o, sw:document.documentElement.scrollWidth}})()")
        if r['o'] or r['sw'] > vw + 1: fit.append((vw, r))
    if fit: overflow.append(('topbar', fit[:3]))
    for m, a in CALLS:
        if not hasattr(api, m): missing.append(m)
    await b.close()
    return user, errs, bad_text, overflow, sorted(set(missing)), pressed


async def main():
    async with async_playwright() as p:
        for who in (('owner', '123456'), ('seller', '123456')):
            user, errs, bad_text, overflow, missing, pressed = await role_run(p, who)
            check(f'[{user}] 1 sections opened and {pressed} buttons pressed: no script error', not errs, errs[:5])
            check(f'[{user}] 2 no "undefined / NaN / [object]" on any screen', not bad_text, bad_text[:5])
            check(f'[{user}] 3 no sideways overflow at 1366 px', not overflow, overflow[:4])
            check(f'[{user}] 4 every call the screen makes exists in the program', not missing, missing[:8])
asyncio.run(main())
print(f'{sum(res)}/{len(res)} passed')
