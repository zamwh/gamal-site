"""«كيو آر بحروف كبيرة» (Dec 2026): a switch in the label settings, on by default (the owner's call), off if a phone fails. On, the label's QR holds the link in
capitals: a 25×25 grid instead of 29×29, so each square is bigger and the readers catch it faster. The program reads both,
the site opens both, labels already printed stay as they are."""
import asyncio, json, os, sys, threading, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import numpy as np, zxingcpp
import label_print as LP
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
code = s.one("SELECT code FROM pieces ORDER BY id LIMIT 1")["code"]
api._uid = s.one("SELECT id FROM users WHERE username='owner'")["id"]
try:
    api._app.lock  # noqa
except Exception:
    pass

def grid(link):
    return len(LP._qr_matrix(link))

low, up = s.label(code)["link"], s.label(code)["link"].upper()
check("1 small letters: 29×29 squares (as today)", grid(low) == 29, grid(low))
check("2 capitals: 25×25, each square about 16% bigger", grid(up) == 25, grid(up))

def read_png(data_uri):
    import base64, io
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(data_uri.split(",", 1)[1]))).convert("L")
    r = zxingcpp.read_barcodes(np.array(im))
    return [x.text for x in r]

from app import Api
a = Api.__new__(Api); a.__dict__.update(api.__dict__)
off = api.label_png(code, {"uq": 0}); on = api.label_png(code, {"uq": 1})
check("3 the label works with the switch off", off.get("ok"), off)
check("4 the label works with the switch on", on.get("ok"), on)
t_off, t_on = read_png(off["data"]) if off.get("ok") else [], read_png(on["data"]) if on.get("ok") else []
check("5 off: the label's QR reads the small-letter link", t_off == [low], t_off)
check("6 on: the label's QR reads the capital link", t_on == [up], t_on)
for st in ("classic", "hero", "badge", "rules"):
    r = api.label_style_png(st, {"uq": 1})
    check(f"7 design «{st}» with capitals reads back", r.get("ok") and read_png(r["data"]) == ["HTTPS://ALMSHRQIGOLD.COM/P/D000012"])
s.db.execute("UPDATE pieces SET type='حلق' WHERE code=?", (code,)); s.db.commit()
e = api.label_png(code, {"uq": 1})
check("8 the earring label with capitals reads back", e.get("ok") and read_png(e["data"]) == [up])

# printing: the capital link reaches the printer (Windows call faked: the label picture is what matters)
seen = []
real = LP.print_tail
LP.print_tail = lambda lab, *a_, **k: (seen.append(lab["link"]), "zpl")[1]
import sys as _sys; plat = _sys.platform; _sys.platform = "win32"
try:
    api.print_label(code, 1, {"uq": 1}); api.print_label(code, 1, {"uq": 0})
finally:
    _sys.platform = plat; LP.print_tail = real
check("9 the printer gets capitals only with the switch on", seen == [up, low], seen)

# the program and the site read both kinds
import ops
c2 = s.one("SELECT code FROM pieces WHERE status='available' ORDER BY id LIMIT 1 OFFSET 2")["code"]
ops.open_shift(s, api._uid, 0) if not ops.current_shift(s, api._uid) else None
tid = ops.stocktake_start(s, api._uid, s.branches()[0]["id"]); tid = tid["id"] if isinstance(tid, dict) else tid
r = ops.stocktake_scan(s, api._uid, tid, s.label(c2)["link"].upper())
check("10 the stocktake reads a capital label", c2 in json.dumps(r, ensure_ascii=False), r)


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        check("11 the cashier's reader takes both", await pg.evaluate(f"scanClean('{up}')") == code and await pg.evaluate(f"scanClean('{low}')") == code)
        await pg.evaluate("openSettings('devices')"); await pg.wait_for_timeout(1200)
        check("12 the switch is in the label settings", await pg.is_visible('#lbUq'))
        check("13 on by default", await pg.evaluate("lbGet().uq") == 1 and await pg.evaluate("document.querySelector('#lbUq button[data-v=\"1\"]').classList.contains('on')"))
        await pg.click('#lbUq button[data-v="0"]'); await pg.wait_for_timeout(200)
        check("14 turning it off is kept", await pg.evaluate("JSON.parse(localStorage.getItem('gm_label')).uq") == 0
              and await pg.evaluate("document.querySelector('#lbUq button[data-v=\"0\"]').classList.contains('on')"))
        await pg.reload(); await pg.wait_for_timeout(300)
        check("15 still off after a restart", await pg.evaluate("JSON.parse(localStorage.getItem('gm_label')).uq") == 0)
        await pg.evaluate("localStorage.setItem('gm_label',JSON.stringify(Object.assign(JSON.parse(localStorage.getItem('gm_label')),{uq:1})))")
        if os.environ.get("SHOTS"):
            await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(400)
            await pg.fill("#lu", "owner"); await pg.fill("#lp", "123456"); await pg.press("#lp", "Enter"); await pg.wait_for_timeout(1200)
            await pg.evaluate("openSettings('devices')"); await pg.wait_for_timeout(1200)
            await pg.evaluate("document.querySelector('#lbUq').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(300)
            await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "upper_qr_setting.png"))
        check("16 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())

# the website: /P/CODE in capitals opens the piece
import subprocess, time, tempfile, socket
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
d = tempfile.mkdtemp(); port = 8137
srv = subprocess.Popen([sys.executable, "server.py", "--mode", "demo", "--port", str(port), "--host", "127.0.0.1", "--data", d, "--admin-password", "Test-12345"],
                       cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(40):
        try: socket.create_connection(("127.0.0.1", port), 0.3).close(); break
        except OSError: time.sleep(0.25)
    class NoRedir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    try:
        urllib.request.build_opener(NoRedir).open(f"http://127.0.0.1:{port}/P/D000002"); loc = None
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
    check("17 the site turns /P/CODE into the piece page", loc == "/p/D000002", loc)
    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/P/D000002").read().decode()
    check("18 and the page opens", "<html" in body.lower())
finally:
    srv.terminate()
print(f"{sum(res)}/{len(res)} passed")
