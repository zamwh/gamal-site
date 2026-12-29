"""The shop program updates itself from the server: releases, only changed files, small resumable pieces, fingerprints,
the launcher picks the newest good copy and undoes a crashing one, the owner can hold everybody on an older release."""
import json, os, subprocess, sys, time, shutil, tempfile, threading, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
DATA = '/tmp/tst/data_upd'; PORT = 8097
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
import pos_release, pos_update, launcher, core
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
# a small fake program
FB = tempfile.mkdtemp()
def w(rel, text):
    p = os.path.join(FB, *rel.split('/')); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(text if isinstance(text, bytes) else text.encode())
w('app.py', 'def main():\n    print("v1")\n'); w('core_x.py', 'X = 1\n'); w('ui/index.html', '<p>v1</p>')
w('site/big.bin', os.urandom(600 * 1024)); w('server.py', 'server only'); w('tests/t_test.py', 'nope')
check('1 server-only files and tests are not part of the program', set(pos_release.code_files(FB)) == {'app.py', 'core_x.py', 'ui/index.html', 'site/big.bin'}, pos_release.code_files(FB))
check('2 first release frozen', pos_release.refresh(DATA, FB) == 1 and pos_release.refresh(DATA, FB) == 0)
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'],
                       cwd=ROOT, stdout=open('/tmp/tst/srv_upd.log', 'w'), stderr=subprocess.STDOUT); time.sleep(3)
try:
    import sqlite3
    c = sqlite3.connect(os.path.join(DATA, 'demo.db'))
    c.execute("INSERT OR REPLACE INTO settings VALUES ('pos_keys', ?)", (json.dumps({'1': 'KEY1', '2': 'KEY2'}),)); c.commit(); c.close()
    # the client side, in a temp "computer"
    PC = tempfile.mkdtemp(); pos_update.ROOT = PC; pos_update.CODE = os.path.join(PC, 'code'); pos_update.STATE = os.path.join(pos_update.CODE, 'state.json')
    launcher.ROOT, launcher.CODE, launcher.STATE, launcher.LOG = pos_update.ROOT, pos_update.CODE, pos_update.STATE, os.path.join(PC, 'l.log')
    BUNDLED = os.path.join(PC, 'bundled'); pos_release.stage_bundle(BUNDLED, base=FB)      # the installer's own copy (release 0)
    launcher.bundled_dir = lambda: BUNDLED
    class App: pass
    app = App(); app.lock = threading.RLock(); app.store = core.Store('demo', tempfile.mkdtemp())
    app.store.set_setting('sync', {'url': 'http://127.0.0.1:%d' % PORT, 'key': 'KEY1'})
    os.environ.update(GAMAL_LAUNCHER='2', GAMAL_CODE_R='0', GAMAL_CODE_DIR=BUNDLED)
    u = pos_update.Updater(app); calls = []; cut = {'n': 0}
    real = u.post
    def post(path, body, raw=False):
        calls.append((path, body.get('path'), body.get('off')))
        if cut['n'] and path.endswith('/piece') and body.get('off'):
            cut['n'] -= 1; raise IOError('cut')
        return real(path, body, raw)
    u.post = post
    st = u.check_once()
    pieces = [c for c in calls if c[0].endswith('/piece') and c[1] != 'release.json']
    check('4 release 1 built: every file came from the local copy, nothing downloaded', st == 'ready' and not pieces and os.path.isfile(os.path.join(pos_update.CODE, 'r1', 'release.json')), (st, pieces))
    r, d = launcher.choose(); check('5 the launcher picks release 1', r == 1 and d.endswith('r1'), (r, d))
    # release 2: one small file and the big one changed
    w('app.py', 'def main():\n    print("v2")\n'); w('site/big.bin', os.urandom(600 * 1024)); time.sleep(0.01)
    check('6 a change makes release 2', pos_release.refresh(DATA, FB) == 2)
    os.environ.update(GAMAL_CODE_R='1', GAMAL_CODE_DIR=os.path.join(pos_update.CODE, 'r1')); u.ready = None; calls.clear(); cut['n'] = 1
    try:
        u.check_once(); first = 'done'
    except IOError:
        first = 'cut'
    st = u.check_once()
    pieces = [c for c in calls if c[0].endswith('/piece') and c[1] != 'release.json']
    paths = {c[1] for c in pieces}
    check('7 only the changed files are downloaded', paths == {'app.py', 'site/big.bin'}, paths)
    big = [c for c in pieces if c[1] == 'site/big.bin']
    check('8 the big file came in small pieces and resumed after a cut (no piece fetched from zero twice)', first == 'cut' and st == 'ready' and len([c for c in big if c[2] == 0]) == 1 and len(big) == 26, big)
    check('9 the new copy matches the server byte for byte', open(os.path.join(pos_update.CODE, 'r2', 'site', 'big.bin'), 'rb').read() == open(os.path.join(FB, 'site', 'big.bin'), 'rb').read())
    r, d = launcher.choose(); check('10 the launcher moves to release 2 on the next start', r == 2)
    # crash loop: three more starts without "healthy" -> marked bad, back to 1
    launcher.choose(); launcher.choose(); r, d = launcher.choose()
    check('11 a copy that keeps crashing is dropped: back to release 1 by itself', r == 1 and 2 in launcher.load_state().get('bad', []), launcher.load_state())
    os.environ.update(GAMAL_CODE_R='1'); reps = []
    u.report = lambda s, n='': reps.append((s, n)); u.mark_healthy()
    check('12 the rollback is reported to the server once', reps and reps[0][0] == 'rolled_back')
    # a damaged piece is refused
    tmp = os.path.join(PC, 'x.bin')
    try:
        pos_update.Updater._download(lambda off, n: b'z' * n, tmp, 10, 'f' * 64, 4); dmg = False
    except IOError:
        dmg = not os.path.exists(tmp)
    check('13 a file whose fingerprint does not match is thrown away', dmg)
    # the owner holds everybody on release 1, then the healthy path
    w('app.py', 'def main():\n    print("v3")\n'); pos_release.refresh(DATA, FB)
    c = sqlite3.connect(os.path.join(DATA, 'demo.db')); c.execute("INSERT OR REPLACE INTO settings VALUES ('pos_update', ?)", (json.dumps({'mode': 'pilot', 'pilot_branch': '2', 'pilot_r': 3, 'base_r': 1}),)); c.commit(); c.close()
    os.environ.update(GAMAL_CODE_R='1', GAMAL_CODE_DIR=os.path.join(pos_update.CODE, 'r1')); u.ready = None
    check('14 trying a release on another branch first: this branch stays', u.check_once() == 'up_to_date')
    c = sqlite3.connect(os.path.join(DATA, 'demo.db')); c.execute("INSERT OR REPLACE INTO settings VALUES ('pos_update', ?)", (json.dumps({'mode': 'auto'}),)); c.commit(); c.close()
    check('15 then for everybody', u.check_once() == 'ready' and launcher.choose()[0] == 3)
    os.environ.update(GAMAL_CODE_R='3'); reps.clear(); u.mark_healthy()
    check('16 healthy after start: reported as updated, no rollback later', reps and reps[0][0] == 'updated' and launcher.load_state()['trial']['healthy'])
    for _ in range(5): r, d = launcher.choose()
    check('17 a healthy copy is never dropped', r == 3)
    real_rep = pos_update.Updater(app); real_rep.report('updated')
    c = sqlite3.connect(os.path.join(DATA, 'demo.db')); row = json.loads(c.execute("SELECT value FROM settings WHERE key='pos_branches'").fetchone()[0]); c.close()
    check('18 the server knows what each branch runs', row.get('1', {}).get('r') == 3 and row['1']['status'] == 'updated', row)
    app.store.set_setting('sync', {'url': 'http://127.0.0.1:%d' % PORT, 'key': ''})
    anon = pos_update.Updater(app); anon_res = anon.check_once(); anon.report('updated', 'anon')
    c = sqlite3.connect(os.path.join(DATA, 'demo.db')); row2 = json.loads(c.execute("SELECT value FROM settings WHERE key='pos_branches'").fetchone()[0]); c.close()
    check('19 not linked yet (demo, new install): still gets the newest program, and leaves no branch record', anon_res in ('ready', 'up_to_date', 'current') and row2 == row, (anon_res, row2))
    os.environ['GAMAL_LAUNCHER'] = ''
    check('20 started from source code (no launcher): never touches files', pos_update.Updater(app).check_once() in ('not_launcher', 'not_linked'))
finally:
    srv.terminate()
sys.exit(0 if all(res) else 1)
