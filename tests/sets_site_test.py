"""Dec 2026: a set made in the shop reaches the website through the sync and shows there as one set with its pieces
(each piece also on sale alone, linking back to the set); when its chain sells, the set is gone and its pieces stay."""
import asyncio, json, os, subprocess, sys, shutil, sqlite3, urllib.request
from playwright.async_api import async_playwright
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = '/tmp/tst/data_sets'; PORT = 8097; shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA,
                        '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/sets_srv.log', 'w'), stderr=subprocess.STDOUT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:200])


def call(path, d=None, o=None):
    r = urllib.request.Request(f'http://127.0.0.1:{PORT}' + path, json.dumps(d).encode() if d is not None else None, {'Content-Type': 'application/json'})
    return json.loads((o or urllib.request.build_opener()).open(r, timeout=20).read())


async def m():
    import http.cookiejar, time
    for _ in range(60):
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/site', timeout=2); break
        except Exception:
            time.sleep(.5)
    cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    call('/api/admin/login', {'username': 'owner', 'password': 'Test-12345'}, op)
    key = call('/api/admin/pos_keys', o=op)[0]['key']
    sc = 'SETZ9001'
    parts = [('Z9001', 'سلسلة', 14.0), ('Z9002', 'حلق', 5.5), ('Z9003', 'خاتم', 3.2)]
    r = call('/api/pos/sync', {'key': key, 'pieces': [{'code': c, 'type': k, 'karat': 21, 'weight': w, 'making_mode': 'gram', 'making_value': 2000,
                                                        'category': 'new', 'show_online': True, 'title': k + ' — طقم القمر', 'set_code': sc,
                                                        'set_title': 'طقم القمر', 'set_slot': k} for c, k, w in parts]})
    check('1 the set\'s pieces arrive with the set', all(x.get('ok') for x in r['pieces']), r['pieces'])
    db = sqlite3.connect(DATA + '/demo.db')
    check('2 the server keeps which set each belongs to', db.execute("SELECT COUNT(*) FROM pieces WHERE set_code=? AND set_title='طقم القمر'", (sc,)).fetchone()[0] == 3)
    db.close()
    site = call('/api/site')
    st = [p for p in site['pieces'] if p.get('set')]
    check('3 the site has the set card: title, 3 pieces, total weight', len(st) == 1 and st[0]['title'] == 'طقم القمر' and len(st[0]['items']) == 3 and st[0]['weight'] == 22.7, st)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome'); pg = await b.new_page(viewport={'width': 1300, 'height': 800}); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto(f'http://127.0.0.1:{PORT}/#p-{sc}'); await pg.wait_for_timeout(3000)
        t = await pg.inner_text('#pieceWrap')
        check('4 the set\'s page: its name, its parts, «buy the whole set», and its pieces one by one',
              'طقم القمر' in t and 'يتكون من' in t and 'اشترِ الطقم كامل' in t and await pg.locator('#setGrid .card').count() == 3 and 'ناقص' not in t, t[:300])
        await pg.goto(f'http://127.0.0.1:{PORT}/#p-Z9002'); await pg.wait_for_timeout(1500)
        t = await pg.inner_text('#pieceWrap')
        check('5 a piece of it: on sale alone, with a link to the whole set', 'اشترها' in t and 'من طقم «طقم القمر»' in t, t[:300])
        await pg.click('.setlink'); await pg.wait_for_timeout(1200)
        check('6 the link opens the set', 'اشترِ الطقم كامل' in await pg.inner_text('#pieceWrap'))
        await pg.click('#pieceWrap [data-buy="deposit"]'); await pg.wait_for_timeout(800)
        mt = await pg.inner_text('#modal')
        check('7 reserving the set takes its 3 pieces together', '3 قطع' in mt or 'طقم القمر' in mt, mt[:200])
        # the chain sells in the shop: the set is no more, the earrings and the ring stay
        call('/api/pos/sync', {'key': key, 'sales': [{'ref': 'S1', 'codes': ['Z9001'], 'customer': 'زبون'}]})
        site = call('/api/site')
        check('8 the chain sold: no set on the site; the earrings and ring still there, plain', not [p for p in site['pieces'] if p.get('set')]
              and {'Z9002', 'Z9003'} <= {p['code'] for p in site['pieces']} and not any(p.get('set_code') for p in site['pieces'] if p['code'] in ('Z9002', 'Z9003')))
        check('9 no page errors', not errs, errs[:3])
        await b.close()
try:
    asyncio.run(m())
finally:
    srv.terminate()
print('%d/%d passed' % (sum(res), len(res)))
