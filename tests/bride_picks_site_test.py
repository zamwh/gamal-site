"""Website: buy all picks with one transfer; held pieces show «محجوزة»; bride builder steps, budget, complete-it, share, buy."""
import asyncio, json, os, subprocess, sys, time, shutil, base64
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = '/tmp/tst/data20'; PORT = 8091; shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/s20.log', 'w'), stderr=subprocess.STDOUT); time.sleep(3)
B = f'http://127.0.0.1:{PORT}'
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
PNG = 'data:image/png;base64,' + base64.b64encode(open(os.path.join(ROOT, 'assets', 'icon.ico'), 'rb').read()[:0] or b'').decode()
async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome'); pg = await b.new_page(viewport={'width': 1300, 'height': 850}); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto(B + '/?nosplash=1'); await pg.wait_for_timeout(2500)
        codes = await pg.evaluate("GM_SITE.pieces.map(p=>p.code)")
        # picks: two pieces, buy all
        await pg.evaluate("localStorage.setItem('gm_list', JSON.stringify(%s)); location.reload()" % json.dumps(codes[:2])); await pg.wait_for_timeout(2500)
        await pg.click('#listBtn'); await pg.wait_for_timeout(500)
        check('1 picks show buy-all and reserve-all', await pg.locator('#buyAll').count() == 1 and await pg.locator('#resAll').count() == 1)
        await pg.click('#resAll'); await pg.wait_for_timeout(400)
        t = await pg.inner_text('#modal')
        check('2 one order for both pieces', 'قطع' in t and 'طلب واحد' in t, t[:200])
        await pg.click('#modal [data-k="deposit"]') if await pg.locator('#modal [data-k="deposit"]').count() else None
        await pg.wait_for_timeout(300); await pg.check('#agree'); await pg.click('#toAcc'); await pg.wait_for_timeout(800)
        t3 = await pg.inner_text('#modal'); check('3 terms accepted, accounts and the deposit for both shown', 'مبلغ العربون' in t3, t3[:200])
        await pg.click('#toForm'); await pg.wait_for_timeout(300)
        await pg.fill('#fName', 'سالم'); await pg.fill('#fPhone', '777123456'); await pg.fill('#fPayer', 'سالم')
        await pg.set_input_files('#fRec', '/tmp/tst/r.png'); await pg.wait_for_timeout(800)
        await pg.click('#submit'); await pg.wait_for_timeout(1500)
        t = await pg.inner_text('#modal'); check('4 order sent with one number', 'وصل طلبك' in t, t[:200])
        await pg.goto(B + '/?nosplash=1'); await pg.wait_for_timeout(2500)
        st = await pg.evaluate("GM_SITE.pieces.filter(p=>%s.includes(p.code)).map(p=>p.status)" % json.dumps(codes[:2]))
        check('5 after reload both pieces stay on the site as «محجوزة»', st == ['reserved', 'reserved'], st)
        # bride builder
        await pg.evaluate("location.hash='bride'"); await pg.wait_for_timeout(800)
        steps = await pg.evaluate("[...document.querySelectorAll('#bSteps button')].map(b=>b.innerText)")
        check('6 steps in order (set/necklace first)', steps and ('طقم' in steps[0] or 'عقد' in steps[0]), steps)
        await pg.fill('#bBud', '9000000'); await pg.dispatch_event('#bBud', 'change'); await pg.wait_for_timeout(300)
        check('7 budget bar shows', await pg.locator('#bSum .bbar').count() == 1)
        await pg.click('#bAuto'); await pg.wait_for_timeout(300)
        bc = await pg.evaluate("GM_bride.codes"); n = len(bc); pr = await pg.evaluate("Object.fromEntries(GM_SITE.pieces.map(p=>[p.code,p.price]))"); tot = sum(pr[c] for c in bc)
        check('8 «complete it» adds pieces within the budget, never held ones', n >= 1 and tot <= 9000000 and all(c not in codes[:2] for c in bc), (n, tot))
        check('9 the set is laid out together', await pg.locator('#bSum .bset img').count() == n)
        url = await pg.evaluate("GM_bride.share")
        await pg.goto(url.replace('#', '?nosplash=1#')); await pg.wait_for_timeout(2500)
        check('10 the shared link opens the same set', await pg.evaluate("GM_bride.codes") == bc, await pg.evaluate("GM_bride.codes"))
        await pg.click('#bBuy'); await pg.wait_for_timeout(300)
        t11 = await pg.inner_text('#modal'); check('11 buy the whole set with one transfer', (n == 1) or ('طلب واحد' in t11), t11[:200])
        check('12 no script errors', not errs, errs[:3]); await b.close()
try: asyncio.run(m())
finally: srv.terminate()
print('%d/%d' % (sum(res), len(res)))
