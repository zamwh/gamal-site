"""«إحضار التحديثات الآن» on the login screen (Dec 2026): asks the server at once, downloads what is new, restarts into it;
otherwise says plainly why not. One check at a time with the minute loop."""
import asyncio, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import pos_update
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app()
r = api.update_now()
check('1 started from the source code: says the button works in the installed program', r == {'ok': True, 'data': {'res': 'not_launcher', 'r': r['data']['r']}}, r)
class FakeUpd:
    def __init__(s, out): s.out, s.applied = out, 0
    def check_now(s): return s.out
    def apply(s): s.applied += 1
app._upd = FakeUpd('up_to_date')
check('2 nothing new: «على آخر نسخة», no restart', api.update_now()['data']['res'] == 'up_to_date')
app._upd = u = FakeUpd('ready')
check('3 a new version downloaded: answers «ready»', api.update_now()['data']['res'] == 'ready')
time.sleep(3)
check('4 ...and switches to it a moment later', u.applied == 1, u.applied)
# the real Updater: the button waits for the minute loop's check instead of running beside it
up = pos_update.Updater(app, post=lambda *a, **k: {})
order = []
def slow():
    order.append('start'); time.sleep(.5); order.append('end'); return 'up_to_date'
up.check_once = slow
t = threading.Thread(target=lambda: (up._lk.acquire(), slow(), up._lk.release())); t.start(); time.sleep(.1)
out = up.check_now(); t.join()
check('5 one check at a time (the button waits for the loop)', order == ['start', 'end', 'start', 'end'] and out == 'up_to_date', order)
up.ready = 'code'
check('6 already downloaded: the button switches straight away', up.check_now() == 'ready')
up.ready = None
up.check_once = lambda: (_ for _ in ()).throw(OSError('no net'))
check('7 no internet: a plain «error», never a crash', up.check_now() == 'error')
import ssl
up.check_once = lambda: (_ for _ in ()).throw(ssl.SSLCertVerificationError('x')); app._upd = up
d = api.update_now()['data']; check('7b the reason and its short code reach the screen', d['res'] == 'cert' and d['code'].startswith('CERT'), d)
STUB = """(()=>{const real=window.pywebview.api;window.__u='up_to_date';window.pywebview={api:new Proxy({},{get:(_,m)=>m==='update_now'?()=>new Promise(r=>setTimeout(()=>r({ok:true,data:{res:window.__u,r:12,code:window.__k||''}}),300)):real[m]})}})()"""
async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome')
        pg = await b.new_page(viewport={'width': 1366, 'height': 768})
        errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        async def py(mm, args):
            import json
            fn = getattr(api, mm, None)
            return json.dumps(fn(*json.loads(args)) if fn else {'ok': False}, ensure_ascii=False, default=str)
        await pg.expose_function('__py', py); await pg.add_init_script(H.STUB)
        await pg.goto('file://' + os.path.join(H.ROOT, 'ui', 'index.html')); await pg.wait_for_timeout(300)
        await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(600)
        check('8 the button is on the login screen', await pg.is_visible('#updBtn'))
        await pg.evaluate(STUB)
        await pg.click('#updBtn'); await pg.wait_for_timeout(80)
        t1 = await pg.inner_text('#updSt')
        await pg.wait_for_timeout(500)
        t2 = await pg.inner_text('#updSt')
        check('9 while asking it says «searching»; then «on the newest version (12)»', 'جاري البحث' in t1 and 'آخر نسخة' in t2 and '12' in t2, (t1, t2))
        await pg.evaluate("window.__u='cert';window.__k='CERT-20'"); await pg.click('#updBtn'); await pg.wait_for_timeout(500); t = await pg.inner_text('#updSt')
        check('9b the reason, with a code to photograph', 'الاتصال الآمن' in t and 'CERT-20' in t, t); await pg.screenshot(path='/tmp/upd_reason.png'); await pg.evaluate("window.__k=''")
        L = "18:00 — <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED]>"
        t = await pg.evaluate("async L=>{INFO=INFO||{mode:'demo'};const a=api;api=async m=>m==='sync_status'?{linked:true,queued_sales:0,queued_pieces:0,last_error:L}:a(m);try{await loadSync()}finally{api=a}return $('syState').textContent}", L)
        check('9c the site-link page shows the whole reason (it was swallowed as a tag)', 'CERTIFICATE_VERIFY_FAILED' in t, t)
        await pg.evaluate("window.__u='ready'"); await pg.click('#updBtn'); await pg.wait_for_timeout(500)
        t3 = await pg.inner_text('#updSt')
        check('10 a new version: «downloaded, restarting now», and the button stays off', 'يعيد التشغيل' in t3 and await pg.evaluate("!!$('updBtn').dataset.busy"), t3)
        check('11 no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(m())
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
