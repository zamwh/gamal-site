"""The shop program must open: the REAL App (not a test copy of it) with its own server gives the screen, the logo and a photo folder.
On 23 Dec 2026 a release answered every page with an error in the shop program only, and no test started the real App."""
import http.client, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()            # before core is read: a clean computer every time
import core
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
# the real App in the real mode, with a second laptop linked to it (till_link.py)
import till_link as T
api = app.Api(a); api.setup_live("نشوان", "boss", "12345678", [{"name": "المحل"}]); api.login("boss", "12345678")
n += 1; good = a._hub is not None and a._hub.httpd is None; ok += good; print("ok  " if good else "FAIL", "live hub quiet until the owner links")
code = api.till_pair()["data"]["code"]; main_dir = core.BASE_DIR; core.BASE_DIR = tempfile.mkdtemp()
T.join(code); l = T.Link(beat=.3).start(); core.BASE_DIR = main_dir
api.set_prices({"k21_sell": 52000, "k21_buy": 50000}); b = a.store.branches()[0]["id"]; o = a.store.one("SELECT id FROM users")["id"]
pc = a.store.add_piece(o, "خاتم", 21, 3, "gram", 3000, b); pc = pc["code"] if isinstance(pc, dict) else pc
TOT = round(a.store.piece(pc)["weight"] * a.store.current_prices()["k21_sell"]); r = l.call("login", ["boss", "12345678"]); l.call("shift_open", [{"YER": 0}]); r = l.call("create_sale", [{"items": [{"code": pc}], "price": TOT, "pays": [{"m": "cash", "cur": "YER", "amt": TOT}], "customer_name": "عميل"}])     # the real mode works by the new book from its first minute
n += 1; good = r["ok"] and r["data"]["number"].startswith("S") and a.store.piece(pc)["status"] == "sold" and l.call("info", [])["data"]["mode"] == "live"; ok += good
print("ok  " if good else "FAIL", "a real-mode sale from the second laptop, same book", "" if good else r)
print("%d/%d passed" % (ok, n)); os._exit(0 if ok == n else 1)
