"""The shop program must open: the REAL App (not a test copy of it) with its own server gives the screen, the logo and a photo folder.
On 23 Dec 2026 a release answered every page with an error in the shop program only, and no test started the real App."""
import http.client, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core
core.BASE_DIR = tempfile.mkdtemp()
import shop_backup, sync_client
sync_client.Worker.start = shop_backup.Sender.start = lambda self: None          # nothing leaves this computer
import app
app.MODE_FILE = os.path.join(core.BASE_DIR, "mode.json")
from web import Server
ok = n = 0
for mode in ("demo", "live"):
    app.write_mode(mode)
    a = app.App(); a.server = Server(a, 0, "127.0.0.1"); a.server.start(); port = a.server.httpd.server_address[1]
    for path, want in (("/pos/index.html", 200), ("/assets/logo_cut.png", 200), ("/media/none.jpg", 404), ("/", 200)):
        n += 1
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=8); c.request("GET", path); r = c.getresponse(); b = r.read(); good = r.status == want and b
        except Exception as e:
            good, r = False, e
        ok += bool(good)
        print("ok  " if good else "FAIL", mode, path, "" if good else r)
    r = app.Api(a).info(); n += 1; ok += r["ok"]; print("ok  " if r["ok"] else "FAIL", mode, "info")
print("%d/%d passed" % (ok, n)); os._exit(0 if ok == n else 1)
