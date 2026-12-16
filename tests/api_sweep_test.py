"""Server sweep from zero: a LIVE (empty) database and a demo one. Every route is called without login, with login,
with empty / wrong / hostile input. Nothing may answer 500, hang, or leak a stack trace; admin routes refuse strangers;
the POS door refuses a wrong key; static files can't be escaped; the server is still alive at the end."""
import http.cookiejar, json, os, shutil, subprocess, sys, time, urllib.error, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.makedirs('/tmp/tst', exist_ok=True)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

ADMIN_GET = ['agent', 'ai_test', 'analytics', 'branches', 'chats', 'demand', 'me', 'phone_calls', 'pos_keys', 'prices', 'requests',
             'settings', 'stock', 'trace', 'close', 'confirm', 'path']
ADMIN_POST = ['agent', 'ai_test', 'branches', 'close', 'confirm', 'demand_resolve', 'handoff_done', 'phone_call', 'photo', 'piece_add',
              'piece_photos', 'piece_status', 'pos_keys', 'prices', 'sell', 'settings', 'login', 'logout']
PUBLIC_GET = ['/', '/api/site', '/api/avail', '/api/terms', '/api/voice/status', '/robots.txt', '/sitemap.xml', '/nope', '/p/D000001', '/p/ZZZ']
PUBLIC_POST = ['/api/chat', '/api/request', '/api/terms', '/api/ev', '/api/voice/open', '/api/voice/turn', '/api/voice/beat',
               '/api/voice/close', '/api/voice/delegate', '/api/pos/sync', '/api/pos/ai', '/api/pos/voice_live', '/api/pos/voice_name', '/api/phone/webhook', '/api/wa/webhook']
HOSTILE = [{}, {'x': None}, {'codes': 'D000001'}, {'codes': [None, 1, {}]}, {'code': "' OR 1=1 --"}, {'code': '../../etc/passwd'},
           {'message': 'A' * 20000}, {'message': '<script>alert(1)</script>'}, {'phone': '١٢٣', 'name': '\u0000\ud83d'},
           {'codes': ['D000001'] * 500}, {'budget': 'abc', 'weight': -5}, {'sales': 'x', 'key': 5}, [], 'str', 12345]


def start(mode, port, data):
    shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
    p = subprocess.Popen([sys.executable, 'server.py', '--mode', mode, '--port', str(port), '--host', '127.0.0.1', '--data', data,
                          '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open(f'/tmp/tst/sweep_{mode}.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    return p


def start_keep(mode, port, data):
    p = subprocess.Popen([sys.executable, 'server.py', '--mode', mode, '--port', str(port), '--host', '127.0.0.1', '--data', data],
                         cwd=ROOT, stdout=open(f'/tmp/tst/sweep_{mode}.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/api/avail', timeout=2); break
        except Exception: time.sleep(.5)
    return p


def mk(port):
    B = f'http://127.0.0.1:{port}'
    cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    def call(path, data=None, auth=False, method=None, raw=None):
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
        r = urllib.request.Request(B + path, body, {'Content-Type': 'application/json'}, method=method)
        try:
            resp = (op if auth else urllib.request.build_opener()).open(r, timeout=20); return resp.status, resp.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
        except Exception as e: return -1, str(e).encode()
    return B, call


def run(mode, port):
    data = f'/tmp/tst/sweep_{mode}'
    if mode == 'live':                 # the first-run steps of the POS (one branch, one owner), then the server starts on it
        import core
        shutil.rmtree(data, ignore_errors=True); os.makedirs(data)
        st = core.Store('live', data)
        check('[live] 0 a brand-new live database has no users yet', not st.q("SELECT id FROM users LIMIT 1"))
        st.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), 'فرع الجرعان', '', '', '')); st.db.commit()
        st.create_user('owner', 'المالك', 'owner', 'Test-12345'); st.db.commit(); st.db.close()
    srv = start(mode, port, data) if mode != 'live' else start_keep(mode, port, data)
    B, call = mk(port)
    try:
        c, _ = call('/api/admin/login', {'username': 'owner', 'password': 'Test-12345'}, auth=True)
        check(f'[{mode}] 1 the owner logs in', c == 200, c)
        # 2 strangers
        bad = [a for a in ADMIN_GET if call('/api/admin/' + a)[0] not in (401, 403)]
        check(f'[{mode}] 2 admin GET routes refuse a stranger', not bad, bad)
        bad = [a for a in ADMIN_POST if a not in ('login', 'logout') and call('/api/admin/' + a, {})[0] not in (401, 403)]
        check(f'[{mode}] 3 admin POST routes refuse a stranger', not bad, bad)
        # 4 with login: never 500
        bad = []
        for a in ADMIN_GET:
            c, b = call('/api/admin/' + a, auth=True)
            if c >= 500 or c == -1 or b'Traceback' in b: bad.append((a, c, b[:80]))
        check(f'[{mode}] 4 admin GET routes with login: no 500, no stack trace', not bad, bad)
        bad = []
        for a in ADMIN_POST:
            if a in ('logout',): continue
            for h in HOSTILE:
                c, b = call('/api/admin/' + a, h, auth=True)
                if c >= 500 or c == -1 or b'Traceback' in b: bad.append((a, str(h)[:30], c, b[:80]))
        check(f'[{mode}] 5 admin POST routes with hostile input: no 500, no stack trace', not bad, bad[:5])
        call('/api/admin/login', {'username': 'owner', 'password': 'Test-12345'}, auth=True)
        # 6 public GET / POST
        bad = []
        for pth in PUBLIC_GET:
            c, b = call(pth)
            if c >= 500 or c == -1 or b'Traceback' in b: bad.append((pth, c))
        check(f'[{mode}] 6 public pages: no 500', not bad, bad)
        bad = []
        for pth in PUBLIC_POST:
            for h in HOSTILE:
                c, b = call(pth, h)
                if c >= 500 or c == -1 or b'Traceback' in b: bad.append((pth, str(h)[:30], c, b[:80]))
        check(f'[{mode}] 7 public POST routes with hostile input: no 500, no stack trace', not bad, bad[:6])
        bad = []
        for pth in PUBLIC_POST:
            c, b = call(pth, raw=b'{not json');
            if c >= 500 or c == -1: bad.append((pth, c))
            c, b = call(pth, raw=b'\xff\xfe\x00')
            if c >= 500 or c == -1: bad.append((pth, 'bytes', c))
        check(f'[{mode}] 8 broken JSON / binary bodies: no 500', not bad, bad)
        # 9 POS door
        c, b = call('/api/pos/sync', {'key': 'wrong', 'sales': []})
        check(f'[{mode}] 9 the POS door refuses a wrong key', c in (401, 403) or (b'ok' not in b[:20].lower() and b'"ok": true' not in b), (c, b[:80]))
        c, b = call('/api/pos/sync', {})
        check(f'[{mode}] 9b ... and no key at all', c in (400, 401, 403) or b'"ok": true' not in b, (c, b[:80]))
        # 10 static files can't be escaped
        leaks = []
        for pth in ['/../server.py', '/..%2fserver.py', '/%2e%2e/server.py', '/media/../../server.py', '/media/..%2f..%2fserver.py',
                    '/drivers/../server.py', '/drivers/..%2fserver.py.zip', '/site/../core.py', '/assets/../core.py', '/%00', '/.git/config',
                    '/demo.db', '/live.db', '/data/demo.db', '/tests/RESULTS.md', '/core.py', '/server.py']:
            c, b = call(pth)
            if c == 200 and (b'import ' in b[:4000] or b'SQLite format' in b[:20] or b'[core]' in b[:200]): leaks.append(pth)
        check(f'[{mode}] 10 no source file or database can be fetched', not leaks, leaks)
        # 11 the public site payload never carries secrets or cost data
        c, b = call('/api/site'); txt = b.decode('utf8', 'ignore')
        secrets = [w for w in ('api_key', 'password', 'pos_keys', 'bot_token', 'telegram_token', 'secret', 'making_value', 'cost') if w in txt.lower()]
        check(f'[{mode}] 11 /api/site carries no key, password, token or cost', not secrets, secrets)
        c, b = call('/api/avail'); check(f'[{mode}] 11b /api/avail is JSON with `available`', c == 200 and 'available' in json.loads(b), b[:100])
        # 12 headers on the page
        r = urllib.request.urlopen(B + '/'); h = {k.lower(): v for k, v in r.headers.items()}
        check(f'[{mode}] 12 the home page is HTML and not cached forever', 'text/html' in h.get('content-type', '') and 'immutable' not in h.get('cache-control', ''), h)
        # 13 a burst does not kill it
        t0 = time.time(); codes = [call('/api/avail')[0] for _ in range(60)]
        check(f'[{mode}] 13 60 quick calls: answered or limited (200/429), never an error', all(x in (200, 429) for x in codes), set(codes))
        time.sleep(1)
        # 14 alive
        c, _ = call('/api/avail'); check(f'[{mode}] 14 the server is still alive after all of it', c in (200, 429) and srv.poll() is None, c)
        # 16 many customers and the owner at the same moment: every page, the dashboard and the shop's sync in parallel
        import threading as _th
        keys = json.loads(call('/api/admin/pos_keys', auth=True)[1] or b'[]')
        k1 = keys[0]['key'] if isinstance(keys, list) and keys else ''
        codes, errs16 = [], []
        def hit(i):
            paths = [('/api/site', None, False), ('/api/avail', None, False), ('/api/admin/stock', None, True), ('/api/admin/analytics', None, True),
                     ('/api/admin/requests', None, True), ('/api/admin/settings', None, True), ('/api/pos/sync', {'key': k1, 'sales': []}, False),
                     ('/api/chat', {'message': 'عندكم أطقم؟', 'session': f's{i}'}, False), ('/api/admin/chats', None, True), ('/', None, False)]
            for pth, d, au in paths[i % 5:] + paths[:i % 5]:
                c, b = call(pth, d, auth=au); codes.append(c)
                if c >= 500 or c == -1: errs16.append((pth, c, b[:80]))
        ths = [_th.Thread(target=hit, args=(i,)) for i in range(24)]
        [x.start() for x in ths]; [x.join(60) for x in ths]
        check(f'[{mode}] 16 24 visitors + the owner + the shop sync at the same moment: no 500, no crash', not errs16 and srv.poll() is None, errs16[:4])
        time.sleep(1)
        log = open(f'/tmp/tst/sweep_{mode}.log', errors='ignore').read()
        check(f'[{mode}] 15 no Python traceback in the server log', 'Traceback' not in log, log[log.find('Traceback'):][:500])
    finally:
        srv.terminate()


run('live', 8310)
run('demo', 8311)
print(f'{sum(res)}/{len(res)} passed')
