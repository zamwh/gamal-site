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
import core                                    # the website button exists only once the store is launched
st0 = core.Store('demo', DATA); st0.set_setting('site_open', True); st0.db.commit(); st0.db.close()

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
        hrefs0 = await pg.eval_on_selector_all('#links a', 'e=>e.map(x=>x.href)')
        check('3 the shop shows WhatsApp, its channel, the Telegram channel, Facebook, TikTok, Instagram, the Google Maps review, the website, in that order', names == ['واتساب', 'قناة الواتساب', 'قناة التليجرام', 'فيسبوك', 'تيك توك', 'إنستغرام', 'قيّمنا على جوجل ماب', 'الموقع الإلكتروني'] and any('g.page/r/CcUpgJJuy5v3EAE/review' in h for h in hrefs0), names)
        hrefs = await pg.eval_on_selector_all('a', 'e=>e.map(x=>x.href)')
        check('4 WhatsApp opens a chat with the shop number; the channel button opens the shop channel', hrefs and hrefs[0].startswith('https://wa.me/967') and 'whatsapp.com/channel/0029VaU5e8tDJ6GwKXTWsl1O' in hrefs[1] and hrefs[2] == 'https://t.me/almashrqigold', hrefs[:2])
        check('5 the only way to the site is its own button (the shop\'s fixed address), no menu', [h for h in hrefs if '127.0.0.1' in h or 'almshrqigold' in h] == ['https://almshrqigold.com/'], hrefs)
        check('6 every button opens outside', await pg.eval_on_selector_all('a', 'e=>e.every(x=>x.target==="_blank"&&x.rel.includes("noopener"))'))
        await pg.wait_for_timeout(400)
        check('7 the logo and fonts load, no errors', not bad and not errs, (bad, errs))
        sw = await pg.evaluate('document.documentElement.scrollWidth')
        check('8 fits a phone, no sideways scroll', sw <= 375, sw)
        await pg.screenshot(path='/tmp/contact_phone.png', full_page=True)
        await pg.set_viewport_size({'width': 375, 'height': 760}); await pg.wait_for_timeout(2500); await pg.screenshot(path='/tmp/contact_all.png')
        fits = []
        for w, h in ((320, 568), (360, 640), (375, 667), (390, 844), (393, 852), (412, 915), (430, 932), (360, 780)):
            await pg.set_viewport_size({'width': w, 'height': h}); await pg.wait_for_timeout(1300)
            g = await pg.evaluate('''(()=>{const a=[...document.querySelectorAll('#links a')],L=a[a.length-1].getBoundingClientRect(),d=document.documentElement;
              return {sw:d.scrollWidth,sh:d.scrollHeight,bottom:L.bottom,trunc:a.some(x=>x.querySelector('.t b').scrollWidth>x.querySelector('.t b').clientWidth+1),
                      icons:a.every(x=>{const r=x.querySelector('.ic svg').getBoundingClientRect();return r.width>=14&&r.height>=14})}})()''')
            fits.append((w, h, g['sw'] <= w, h < 640 or g['bottom'] <= h, not g['trunc'], g['icons']))
            if (w, h) == (320, 568): await pg.screenshot(path='/tmp/contact_320.png')
        check('10 every phone from 320×568 to 430×932: no sideways scroll, every button on the first screen (640 px tall and up), names whole, icons drawn', all(all(f[2:]) for f in fits), [f for f in fits if not all(f[2:])])
        await pg.set_viewport_size({'width': 375, 'height': 760})
        # the owner adds the channel in the admin panel
        ap = await b.new_page()
        await ap.goto(U + '/admin'); await ap.wait_for_timeout(600)
        st = await ap.evaluate("""async()=>{let r=await fetch('/api/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'owner',password:'Test-12345'})});
          r=await fetch('/api/admin/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({links:{whatsapp:'+967770088801',wa_channel:'https://whatsapp.com/channel/TEST123',facebook:'https://www.facebook.com/x',tiktok:'',instagram:'https://www.instagram.com/y'}})});return r.status}""")
        await pg.goto(U + '/c')
        names = await pg.eval_on_selector_all('#links a .t b', 'e=>e.map(x=>x.textContent)')
        check('9 after the owner saves the channel link it appears second; an empty TikTok is left out', st == 200 and names == ['واتساب', 'قناة الواتساب', 'فيسبوك', 'إنستغرام', 'الموقع الإلكتروني'], (st, names))
        await pg.wait_for_timeout(2500); await pg.screenshot(path='/tmp/contact_phone2.png')
        import core
        st_ = core.Store('demo', DATA); core.set_feature(st_, 'contact_site', False); st_.db.close()
        await pg.goto(U + '/C'); await pg.wait_for_timeout(500)
        names = await pg.eval_on_selector_all('#links a .t b', 'e=>e.map(x=>x.textContent)')
        check('10 the owner switches «زر الموقع» off (Telegram features): the website button is gone', 'الموقع الإلكتروني' not in names and 'واتساب' in names, names)
        st_ = core.Store('demo', DATA); core.set_feature(st_, 'contact_site', True); st_.db.close()
        await pg.goto(U + '/C'); await pg.wait_for_timeout(500)
        names = await pg.eval_on_selector_all('#links a .t b', 'e=>e.map(x=>x.textContent)')
        check('11 ...and back on: it is there again', names[-1] == 'الموقع الإلكتروني', names)
        await b.close()
try:
    asyncio.run(m())
finally:
    p.terminate()
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
