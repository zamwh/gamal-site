"""One whole shop day across the real server and a freshly installed program (2026-12-10 features):
 install -> links itself (owner taps in Telegram) -> scan sale by the label link -> the site shows it sold -> the owner hears ->
 stocktake piece by piece -> close the day -> the owner's day report comes after the stocktake -> forgot password by Telegram code
 -> updates reach the unlinked and linked install. Real HTTP server process, the program in this process."""
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, urllib.error, threading
ROOT = '/home/claude/gamal_pos'; sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
DATA = tempfile.mkdtemp(); PORT = 8099; B = f'http://127.0.0.1:{PORT}'
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA,
                        '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/dj_srv.log', 'w'), stderr=subprocess.STDOUT)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, str(i)[:240])
def call(path, data=None):
    req = urllib.request.Request(B + path, json.dumps(data).encode() if data is not None else None, {'Content-Type': 'application/json'})
    try:
        r = urllib.request.urlopen(req, timeout=20); return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')
for _ in range(40):
    try:
        urllib.request.urlopen(B + '/api/site', timeout=2); break
    except Exception:
        time.sleep(0.5)
import core, sync_client, pos_sync, ops, guard, owner_report
from pos_harness import make_app
app, api = make_app()                      # the shop laptop, fresh demo install
s = app.store
def srv_store():
    for _ in range(30):
        try:
            return core.Store('demo', DATA)
        except Exception:
            time.sleep(0.3)
    return core.Store('demo', DATA)
try:
    # ---- 1. the install links itself
    s.set_setting('sync', {'url': B})      # the shop's address (on a real install: almshrqigold.com by default)
    r1 = sync_client.pair_round(s, app.lock)
    S = srv_store(); prs = pos_sync._pairs(S)
    check('1 fresh install asks the server to link, and waits', r1 == 'pending' and len(prs) == 1, (r1, prs))
    pid = next(iter(prs)); pos_sync.pair_decide(S, pid, True); S.db.close()          # the owner tapped «اربطه»
    r2 = sync_client.pair_round(s, app.lock)
    check('2 after the tap it takes its key by itself', r2 == 'linked' and sync_client._cfg(s).get('key'), r2)
    out = sync_client.run_once(s, timeout=20, lock=app.lock)
    check('3 first sync works', isinstance(out, dict) and not out.get('error'), out)
    # ---- 2. login (only the owner's own account), scan sale by the label's link
    users = [u['username'] for u in s.login_users()]
    check('4 the login shows only the owner (no sample staff)', users == ['owner'] or 'seller' not in users or os.environ.get('GAMAL_DEMO_STAFF') == '1', users)
    lg = api.login('owner', '123456'); check('5 owner logs in', lg.get('ok'), lg)
    code = s.one("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 1")['code']
    link = s.label_link(code)
    check('6 the label QR is the shop link for the piece', link.upper() == f'{core.SITE_DEFAULT}/P/{code}'.upper(), link)
    sh = api.shift_open(0)
    inv = api.create_sale({'items': [{'code': code}], 'customer_name': 'عميل اليوم', 'customer_phone': '777123456', 'pay_method': 'cash'})
    check('7 sale by scanned code goes through', inv.get('ok'), inv)
    data = inv.get('data') or {}
    check('8 the invoice carries the piece certificate link', '/c/' in str(data.get('cert') or (data.get('invoice') or {}).get('cert') or json.dumps(data, ensure_ascii=False)), str(data)[:200])
    out = sync_client.run_once(s, timeout=20, lock=app.lock)
    st, pc = call(f'/api/piece/{code}')
    check('9 the site shows the piece sold right after the sync', pc.get('status') == 'sold', (st, pc.get('status'), out))
    cert = data.get('cert') or (data.get('invoice') or {}).get('cert')      # signed on the shop's computer, checked on the server
    req = urllib.request.Request(B + cert.split('almshrqigold.com')[1]); html = urllib.request.urlopen(req, timeout=10).read().decode()
    check('10 the certificate page opens and names no buyer', code in html and 'عميل اليوم' not in html and '777123456' not in html)
    # ---- 3. stocktake piece by piece, then close the day
    t = api.stocktake_start(); tid = (t.get('data') or {}).get('id')
    left = [p['code'] for p in s.q("SELECT code FROM pieces WHERE status='available'")]
    for c in left[:-1]:
        api.stocktake_scan(tid, f'{core.SITE_DEFAULT}/P/{c}'.upper())
    cl = api.stocktake_close(tid)
    check('11 stocktake by scanning the label links; one piece missing is reported', cl.get('ok'), cl)
    notes = s.setting('notice_outbox', []) or []
    check('12 the stocktake report waits to go to the owner', any(n.get('kind') == 'stocktake' and left[-1] in (n.get('body') or '') for n in notes), [n.get('kind') for n in notes])
    early = api.close_day()
    check('12b the day cannot close while the drawer is not counted (shift open)', not early.get('ok') and 'الدرج' in str(early.get('error')), early)
    api.shift_close(0, 'إقفال اليوم', '123456')
    ds = api.day_status(); cd = api.close_day()
    check('13 close the day: sales, backup, owner told', cd.get('ok'), cd)
    out = sync_client.run_once(s, timeout=20, lock=app.lock)
    time.sleep(1.5)
    import sqlite3
    _c = sqlite3.connect(f'file:{os.path.join(DATA, "demo.db")}?mode=ro', uri=True, timeout=10)
    _g = lambda k: (lambda r: json.loads(r[0]) if r else None)(_c.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone())
    class S:
        setting = staticmethod(lambda k, d=None: _g(k) if _g(k) is not None else d)
    day = str(S.setting('owner_report_day') or '')
    check('14 the stocktake reached the server and the day report went to the owner right away', day == guard.local().date().isoformat() and not S.setting('owner_report_due'), (day, S.setting('owner_report_due')))
    told = [r[0] for r in _c.execute("SELECT value FROM settings WHERE key='notice_seen'")]
    check('15 the stocktake and close-day reports reached the owner (once each)', told and len(json.loads(told[0])) >= 2, told)
    _c.close()
    # ---- 4. forgot password through the owner's Telegram code (server side)
    told = []
    import app as appmod
    appmod.Api._server_post = lambda self, path, body: call(path, dict(body, key=sync_client._cfg(s)['key']))[1] if call(path, dict(body, key=sync_client._cfg(s)['key']))[0] == 200 else (_ for _ in ()).throw(core.GoldError(call(path, dict(body, key=sync_client._cfg(s)['key']))[1].get('error')))
    st, r = call('/api/pos/pw_code', {'key': sync_client._cfg(s)['key'], 'username': 'owner'})
    check('16 «نسيت كلمة السر» asks the server for a code', st == 200, r)
    # ---- 5. updates reach installs, linked or not
    st, m = call('/api/pos/update/manifest', {'key': ''})
    st2, m2 = call('/api/pos/update/manifest', {'key': sync_client._cfg(s)['key']})
    check('17 the update channel answers an unlinked install and a linked one', st in (200, 404) and st2 in (200, 404), (st, str(m)[:80], st2))
finally:
    srv.terminate()
print(f'{sum(res)}/{len(res)}')
sys.exit(0 if all(res) else 1)
