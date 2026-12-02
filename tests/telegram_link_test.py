"""Site: the shop's Telegram channel in the social row (owner, 2026-12-03), taken from the linked channel or typed in the admin; the
contact card (hours, address, map and WhatsApp buttons) stays a card, not a sideways strip (class clash fixed)."""
import asyncio, json, os, shutil, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
PORT = 8795
async def main():
    data = '/tmp/tst/tglink'; shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    p = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', data, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/tglink.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    try:
        async with async_playwright() as pw:
            b = await pw.chromium.launch(executable_path='/usr/bin/google-chrome')
            for name, vp, mob in (('phone', {'width': 390, 'height': 800}, True), ('desktop', {'width': 1440, 'height': 900}, False)):
                for with_tg in (False, True):
                    ctx = await b.new_context(viewport=vp, is_mobile=mob, has_touch=mob); pg = await ctx.new_page(); errs = []
                    pg.on('pageerror', lambda e: errs.append(str(e)))
                    async def route(r):
                        resp = await r.fetch(); d = await resp.json(); d['links'] = dict(d.get('links') or {})
                        if with_tg: d['links']['telegram'] = 'https://t.me/gamal_gold'
                        else: d['links'].pop('telegram', None)
                        await r.fulfill(response=resp, body=json.dumps(d))
                    await pg.route('**/api/site', route)
                    await pg.goto(f'http://127.0.0.1:{PORT}/?nosplash=1'); await pg.wait_for_timeout(2000)
                    n = await pg.locator('#social .sc').count()
                    tg = await pg.locator('#social [data-link=telegram]').count()
                    check(f'{name} tg={with_tg} 1 the Telegram tile {"is there" if with_tg else "is absent without a link"}', tg == (1 if with_tg else 0) and n == (5 if with_tg else 4), (n, tg))
                    if with_tg:
                        check(f'{name} 2 it opens the channel', await pg.get_attribute('#social [data-link=telegram]', 'href') == 'https://t.me/gamal_gold')
                    r = await pg.evaluate("""(()=>{const c=document.querySelector('#brs .g2s');const cs=getComputedStyle(c);const m=c.querySelector('.g2s-map'),w=c.querySelector('.g2s-wa');
                      const rr=e=>{const b=e.getBoundingClientRect();return [b.left,b.right,b.top,b.bottom]};
                      return {disp:cs.display,ox:cs.overflowX,cw:c.clientWidth,sw:c.scrollWidth,map:m?rr(m):null,wa:w?rr(w):null,card:rr(c),txt:[...c.querySelectorAll('.g2s-row b')].map(e=>e.getBoundingClientRect().width)}})()""")
                    ok_card = r['disp'] == 'grid' and r['ox'] == 'visible' and r['sw'] <= r['cw'] + 1
                    check(f'{name} tg={with_tg} 3 the contact card is a card again (grid, no sideways scroll)', ok_card, r)
                    if r['map'] and r['wa']:
                        m, w = r['map'], r['wa']
                        overlap = not (m[1] <= w[0] + .5 or w[1] <= m[0] + .5 or m[3] <= w[2] + .5 or w[3] <= m[2] + .5)
                        check(f'{name} tg={with_tg} 4 map and WhatsApp buttons do not overlap and stay inside the card', not overlap and m[0] >= r['card'][0] - 1 and m[1] <= r['card'][1] + 1 and w[1] <= r['card'][1] + 1, r)
                    check(f'{name} tg={with_tg} 5 no page errors / no sideways page scroll', not errs and await pg.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth+1"), errs)
                    await ctx.close()
            await b.close()
    finally:
        p.terminate()
asyncio.run(main()); sys.exit(0 if all(res) else 1)
