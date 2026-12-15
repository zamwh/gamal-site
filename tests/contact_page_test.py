"""«تواصل معنا» (Dec 2026): the page the invoice's QR opens (almshrqigold.com/C). Only the shop's contact buttons, in order —
WhatsApp, the WhatsApp channel, Facebook, TikTok, Instagram — no way back to the site, no menu, hidden from search engines.
A link the owner has not filled is simply not shown; the channel link is set from the admin panel."""
import asyncio, os, shutil, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
PORT, DATA = 8791, '/tmp/tst/contact'
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
p = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'],
                     cwd=ROOT, stdout=open('/tmp/tst/contact.log', 'w'), stderr=subprocess.STDOUT)
for _ in range(40):
    try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
    except Exception: time.sleep(.5)
U = f'http://127.0.0.1:{PORT}'

async def m():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path='/usr/bin/google-chrome')
        pg = await b.new_page(viewport={'width': 375, 'height': 760}, is_mobile=True, has_touch=True)
        errs, bad = [], []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.on('response', lambda r: bad.append((r.status, r.url)) if r.status >= 400 else None)
        r = await pg.goto(U + '/C')
        check('1 the QR address (capital /C) opens the page', r.status == 200 and 'تواصل معنا' in await pg.inner_text('body'), r.status)
        check('2 hidden from search engines (header and page)', 'noindex' in (r.headers.get('x-robots-tag') or '') and await pg.locator('meta[name=robots][content*=noindex]').count() == 1)
        names = await pg.eval_on_selector_all('#links a .t b', 'e=>e.map(x=>x.textContent)')
        check('3 the shop shows WhatsApp, its channel, Facebook, TikTok, Instagram in that order', names == ['واتساب', 'قناة الواتساب', 'فيسبوك', 'تيك توك', 'إنستغرام'], names)
        hrefs = await pg.eval_on_selector_all('a', 'e=>e.map(x=>x.href)')
        check('4 WhatsApp opens a chat with the shop number; the channel button opens the shop channel', hrefs and hrefs[0].startswith('https://wa.me/967') and 'whatsapp.com/channel/0029VaU5e8tDJ6GwKXTWsl1O' in hrefs[1], hrefs[:2])
        check('5 nothing leads back to the site (no link to the shop\'s own pages, no menu)', not [h for h in hrefs if '127.0.0.1' in h or 'almshrqigold' in h], hrefs)
        check('6 every button opens outside', await pg.eval_on_selector_all('a', 'e=>e.every(x=>x.target==="_blank"&&x.rel.includes("noopener"))'))
        await pg.wait_for_timeout(400)
        check('7 the logo and fonts load, no errors', not bad and not errs, (bad, errs))
        sw = await pg.evaluate('document.documentElement.scrollWidth')
        check('8 fits a phone, no sideways scroll', sw <= 375, sw)
        await pg.screenshot(path='/tmp/contact_phone.png', full_page=True)
        # the owner adds the channel in the admin panel
        ap = await b.new_page()
        await ap.goto(U + '/admin'); await ap.wait_for_timeout(600)
        st = await ap.evaluate("""async()=>{let r=await fetch('/api/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'owner',password:'Test-12345'})});
          r=await fetch('/api/admin/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({links:{whatsapp:'+967770088801',wa_channel:'https://whatsapp.com/channel/TEST123',facebook:'https://www.facebook.com/x',tiktok:'',instagram:'https://www.instagram.com/y'}})});return r.status}""")
        await pg.goto(U + '/c')
        names = await pg.eval_on_selector_all('#links a .t b', 'e=>e.map(x=>x.textContent)')
        check('9 after the owner saves the channel link it appears second; an empty TikTok is left out', st == 200 and names == ['واتساب', 'قناة الواتساب', 'فيسبوك', 'إنستغرام'], (st, names))
        await pg.wait_for_timeout(2500); await pg.screenshot(path='/tmp/contact_phone2.png')
        await b.close()
try:
    asyncio.run(m())
finally:
    p.terminate()
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
