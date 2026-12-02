"""Website pieces come down to the POS; reset of demo items reaches the site; a sold piece stays on the site as sold out."""
import json, os, subprocess, sys, time, shutil, urllib.request, http.cookiejar, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
DATA = '/tmp/tst/data9'; PORT = 8097
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/srv9.log', 'w'), stderr=subprocess.STDOUT); time.sleep(3)
import sqlite3 as _sq; _c = _sq.connect(os.path.join(DATA, 'demo.db')); _c.commit(); _c.close()
B = f'http://127.0.0.1:{PORT}'; cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
def call(path, d=None, o=None):
    r = urllib.request.Request(B + path, json.dumps(d).encode() if d is not None else None, {'Content-Type': 'application/json'})
    return json.loads((o or urllib.request.build_opener()).open(r).read())
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, str(i)[:200])
try:
    call('/api/admin/login', {'username': 'owner', 'password': 'Test-12345'}, op)
    k1 = call('/api/admin/pos_keys', o=op)[0]['key']
    # a sale makes the piece sold out on the site (still listed, greyed)
    call('/api/pos/sync', {'key': k1, 'sales': [{'ref': 'X1', 'codes': ['D000002'], 'customer': 'z'}]})
    site = call('/api/site')
    check('1 sold piece is not in the available list', all(p['code'] != 'D000002' for p in site['pieces']))
    check('2 it is in the sold-out list with status sold', any(p['code'] == 'D000002' and p['status'] == 'sold' for p in site.get('soldout', [])), site.get('soldout'))
    check('3 /api/avail lists it as sold', 'D000002' in call('/api/avail').get('sold', []))
    # a POS with an empty stock pulls the website's pieces
    import core, sync_client
    d = tempfile.mkdtemp(); core.BASE_DIR = d
    pos = core.Store('demo', d); pos.db.execute('DELETE FROM pieces'); pos.db.commit()
    sync_client.configure(pos, B, k1, 'D')
    st = call('/api/pos/sync', {'key': k1, 'sales': []})
    check('4 server stock carries full piece data', st['stock'] and 'full' in st['stock'][0])
    c = sync_client._cfg(pos)
    got = sync_client._pull_new_pieces(pos, c, st['stock'])
    check('5 the missing pieces come down with their codes and titles', len(got) == len(st['stock']) and pos.one("SELECT title FROM pieces WHERE code='D000001'")['title'], got)
    # reset demo items from the POS reaches the site
    core.reset_demo_items(pos); sync_client.after_demo_reset(pos)
    c = sync_client._cfg(pos); check('6 reset marks the website for reset', c.get('reset_server') is True)
    r = call('/api/pos/sync', {'key': k1, 'sales': [], 'reset_demo': True})
    check('7 website demo pieces are back (D000002 available again)', 'D000002' in call('/api/avail')['available'] and not call('/api/site').get('soldout'))
    check('8 pos has the same 7 shown codes', {p['code'] for p in pos.list_pieces(status='available') if p['category'] != 'clean_scrap'} == {f'D{i:06d}' for i in range(1, 8)})
    check('9 one shop on show: the website shows all 7 demo pieces after the reset', len(call('/api/site')['pieces']) == 7, len(call('/api/site')['pieces']))
    call('/api/pos/sync', {'key': k1, 'sales': [], 'pieces': [{'code': 'A000050', 'type': 'عقد', 'karat': 21, 'weight': 10.5, 'title': 'عقد اختبار'}]})
    check('10 a piece entered at a branch POS shows on the website', 'A000050' in call('/api/avail')['available'])
finally:
    srv.terminate()
print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
