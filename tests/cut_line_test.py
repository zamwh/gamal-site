"""29 Dec 2026, the shop's line cuts long answers («IncompleteRead»): the real server behind a line that closes after so many bytes, the real updater, and
the updater of the installer the shop already has (1.0.17 = 0cb8b8e)."""
import http.client, importlib.util, json, os, random, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
for k in list(os.environ):
    if k.lower().endswith("_proxy"): os.environ.pop(k)
import atexit
import core, net_trust, pos_release, pos_update
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
DATA = tempfile.mkdtemp(); _f = socket.socket(); _f.bind(("127.0.0.1", 0)); PORT = _f.getsockname()[1]; _f.close()
srv = subprocess.Popen([sys.executable, '-c', "import runpy, sys, web; web.LIMITS['upd'] = (10**9, 60); sys.argv[0] = 'server.py'; runpy.run_path('server.py', run_name='__main__')", '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT); atexit.register(srv.kill)
for _ in range(240):
    time.sleep(0.5)
    try:                                   # until the server itself offers the release
        q = urllib.request.Request("http://127.0.0.1:%d/api/pos/update/manifest" % PORT, b'{"r": 0, "launcher": 2, "key": ""}', {"Content-Type": "application/json"})
        if json.loads(urllib.request.urlopen(q, timeout=5).read()).get("r"): break
    except (OSError, ValueError): pass
cut = [None]; hits = []
def pipe(c):
    try:
        s = socket.create_connection(("127.0.0.1", PORT)); lim = cut[0]() if cut[0] else 1 << 40; n = 0
        q = b""
        while b"\r\n\r\n" not in q: q += c.recv(65536)
        h, b = q.split(b"\r\n\r\n", 1); need = int([x for x in h.split(b"\r\n") if x.lower().startswith(b"content-length")][0].split(b":")[1])
        while len(b) < need: b += c.recv(65536)
        s.sendall(h + b"\r\n\r\n" + b); hits.append(b[:80])
        while n < lim:
            d = s.recv(min(4096, lim - n))
            if not d: break
            c.sendall(d); n += len(d)
    except (OSError, IndexError): pass
    finally: c.close(); s.close()
L = socket.socket(); L.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); L.bind(("127.0.0.1", 0)); L.listen(64)
def accept():
    while True: threading.Thread(target=pipe, args=(L.accept()[0],), daemon=True).start()
threading.Thread(target=accept, daemon=True).start()
URL = "http://127.0.0.1:%d" % L.getsockname()[1]
class App: pass
def computer(mod, crlf=False):
    """A new computer: the program as installed (with Windows' line ends if asked), nothing downloaded yet."""
    pc = tempfile.mkdtemp(); b = os.path.join(pc, "bundled"); pos_release.stage_bundle(b)
    if crlf:
        for d, _, fs in os.walk(b):
            for f in fs:
                if f.endswith((".py", ".html", ".js", ".css", ".md")):
                    p = os.path.join(d, f); t = open(p, "rb").read(); open(p, "wb").write(t.replace(b"\n", b"\r\n"))
    mod.ROOT = pc; mod.CODE = os.path.join(pc, "code"); mod.STATE = os.path.join(mod.CODE, "state.json"); os.makedirs(mod.CODE)
    os.environ.update(GAMAL_LAUNCHER="2", GAMAL_CODE_R="0", GAMAL_CODE_DIR=b)
    a = App(); a.lock = threading.RLock(); a.store = core.Store("demo", tempfile.mkdtemp()); a.store.set_setting("sync", {"url": URL, "key": ""})
    return mod.Updater(a)
def same(mod):
    d = os.path.join(mod.CODE, "r%d" % pos_release.latest(DATA)); m = pos_release.manifest(DATA, pos_release.latest(DATA))
    return os.path.isfile(os.path.join(d, "release.json")) and all(pos_release.sha_file(os.path.join(d, *f["path"].split("/"))) == f["sha"] for f in m["files"])
src = subprocess.run(["git", "show", "0cb8b8e:pos_update.py"], cwd=ROOT, capture_output=True)
if src.returncode == 0:
    p = os.path.join(tempfile.mkdtemp(), "old_update.py"); open(p, "wb").write(src.stdout)
    sp = importlib.util.spec_from_file_location("old_update", p); old = importlib.util.module_from_spec(sp); sp.loader.exec_module(old)
    cut[0] = lambda: 40000
    def tries(u, n):
        for i in range(n):
            r = u.last = u.check_now()
            if r == "ready": return i + 1
        return 0
    real = old.Updater._download                      # what the server used to say: 256 KB at a time
    old.Updater._download = staticmethod(lambda g, p, s, h, c: real(g, p, s, h, 262144)); u = computer(old, True)
    check("1 the fault itself: 1.0.17 on such a line never finishes", tries(u, 6) == 0 and ("CUT" in u.code or "Incomplete" in u.code), (u.last, u.code, u.status, pos_release.latest(DATA)))
    old.Updater._download = staticmethod(real); u = computer(old, True)
    n = tries(u, 1); check("2 with the server's small pieces 1.0.17 finishes at the first press", n == 1 and same(old), (n, u.status))
    cut[0] = lambda: 1 << 40 if random.random() < 0.97 else random.randint(200, 20000); random.seed(4); u = computer(old, True)
    n = tries(u, 25); check("3 1.0.17 on a line that cuts at random: a few presses, and nothing is lost between them", 0 < n and same(old), (n, u.status))
pos_update.Updater.WAITS = (0.01,) * 4
cut[0] = lambda: 3000; u = computer(pos_update, True); r = u.check_now()
check("4 the new updater finishes at one press even when every answer is cut at 3 KB", r == "ready" and same(pos_update), (r, u.code, u.status))
cut[0] = lambda: random.choice((0, 150, 900, 30000, 30000, 30000)); random.seed(7); u = computer(pos_update, True); r = u.check_now()
for _ in range(20):
    if r == "ready": break
    r = u.check_now()
check("5 answers cut anywhere, or none at all", r == "ready" and same(pos_update), (r, u.code))
cut[0] = lambda: 100; u = computer(pos_update); r = u.check_now()
check("6 nothing gets through: said plainly, with a code", r in ("cut", "error", "blocked") and u.code, (r, u.code))
check("7 the reason has its sentence", net_trust.why(http.client.IncompleteRead(b"12345", 9)) == ("cut", "CUT-5") and ",cut:'" in open(os.path.join(ROOT, "ui", "index.html"), encoding="utf-8").read().replace("\n  ", ""))
cut[0] = None; hits.clear(); u = computer(pos_update); r = u.check_now(); time.sleep(0.2)
check("8 a new computer with the files as they are fetches the list only", r == "ready" and same(pos_update) and not [h for h in hits if b'"path"' in h and b"release.json" not in h], hits[:5])
at = open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8").read(); check("9 Windows does not change the files when the installer is built", "* text=auto eol=lf" in at)
q = urllib.request.Request("http://127.0.0.1:%d/api/pos/update/piece" % PORT, json.dumps({"r": 1, "path": "../../live.db", "off": 0, "n": 9, "key": ""}).encode(), {"Content-Type": "application/json"})
try: urllib.request.urlopen(q); bad = 200
except urllib.error.HTTPError as e: bad = e.code
check("10 only the release's own files are given", bad == 404, bad)
srv.kill(); print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
