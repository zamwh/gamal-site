"""Server safe update: a good new version goes live; a broken one is refused and the live site keeps running the old one; a refused
version is not tried again; the result is written for the guard."""
import json, os, subprocess, sys, time, shutil, tempfile, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
T = tempfile.mkdtemp(); WORK, ORIGIN, LIVE = os.path.join(T, 'work'), os.path.join(T, 'origin.git'), os.path.join(T, 'live')
sh = lambda cmd, cwd=None: subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
shutil.copytree(ROOT, WORK, ignore=shutil.ignore_patterns('.git', 'data', '__pycache__', 'preview', 'drivers_lib', 'installer', '*.zip', 'node_modules'))
g = 'git -c user.email=t@t -c user.name=t '
sh('git init -q -b main && ' + g + 'add -A && ' + g + 'commit -qm v1', WORK); sh('git clone -q --bare %s %s' % (WORK, ORIGIN)); sh('git clone -q %s %s' % (ORIGIN, LIVE))
sh('git remote add origin ' + ORIGIN, WORK)
PORT = 8093
os.makedirs(os.path.join(LIVE, 'data'))
PID = os.path.join(T, 'live.pid')
START = 'cd %s && ([ -f %s ] && kill $(cat %s) 2>/dev/null; sleep 1; nohup %s server.py --smoke --mode demo --port %d --host 127.0.0.1 --data %s/data > %s/live.log 2>&1 & echo $! > %s)' % (LIVE, PID, PID, sys.executable, PORT, LIVE, T, PID)
sh(START); time.sleep(4)
env = dict(os.environ, GAMAL_UPD_RESTART=START + '; sleep 3', GAMAL_UPD_PORT=str(PORT))
run = lambda: subprocess.run([sys.executable, os.path.join(LIVE, 'ops', 'safe_update.py')], env=env, capture_output=True, text=True, timeout=900)
status = lambda: json.load(open(os.path.join(LIVE, 'data', 'update_status.json')))
head = lambda: sh('git rev-parse HEAD', LIVE).stdout.strip()
def site():
    try:
        return urllib.request.urlopen('http://127.0.0.1:%d/api/site' % PORT, timeout=5).status == 200
    except Exception:
        return False
try:
    check('0 the live test site runs', site())
    h0 = head(); run(); check('1 nothing new: nothing done', head() == h0 and not os.path.exists(os.path.join(LIVE, 'data', 'update_status.json')))
    open(os.path.join(WORK, 'note_v2.txt'), 'w').write('v2'); sh(g + 'add -A && ' + g + 'commit -qm "v2 good" && git push -q origin main', WORK)
    run(); st = status()
    check('2 a good version goes live', st['result'] == 'updated' and os.path.exists(os.path.join(LIVE, 'note_v2.txt')) and site(), st)
    h1 = head()
    open(os.path.join(WORK, 'core.py'), 'a').write('\ndef broken(:\n'); sh(g + 'add -A && ' + g + 'commit -qm "v3 broken" && git push -q origin main', WORK)
    run(); st = status()
    check('3 a version with a broken file is refused; live untouched and answering', st['result'] == 'rejected' and head() == h1 and site(), st)
    os.remove(os.path.join(LIVE, 'data', 'update_status.json')); run()
    check('4 the refused version is not tried again', not os.path.exists(os.path.join(LIVE, 'data', 'update_status.json')))
    sh('git checkout -q HEAD~1 -- core.py', WORK); s = open(os.path.join(WORK, 'core.py')).read()
    open(os.path.join(WORK, 'core.py'), 'w').write(s.replace('class Store', 'raise SystemExit("boom")\nclass Store', 1)); sh(g + 'add -A && ' + g + 'commit -qm "v4 starts badly" && git push -q origin main', WORK)
    run(); st = status()
    check('5 a version that compiles but cannot start is caught by the test copy; live untouched', st['result'] == 'rejected' and 'التجربة' in st['msg'] and head() == h1 and site(), st)
finally:
    sh('kill $(cat %s)' % PID)
sys.exit(0 if all(res) else 1)
