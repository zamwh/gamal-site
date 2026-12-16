"""Dec 2026 (Epson L1250 on plain A5): margins, size and move for the printed invoice, a preview in the settings, and the
printing path hammered (one after another, at the same time, a failing printer) — the program never hangs, the print gate
always opens again. Labels too. Windows' printing is faked here; the pictures and the calls are the real ones."""
import asyncio, os, sys, threading, time, types, ctypes
from ctypes import wintypes
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import app as appmod
import invoice_render as R, label_print as LP
from PIL import Image
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
api.login("owner", "123456")
code = s.one("SELECT code FROM pieces WHERE status='available' LIMIT 1")["code"]
inv = s.create_sale(own, [{"code": code}], "محمد", "777123456")

# ---- the fitting itself
page = R.render(s.invoice(inv["number"]), 300, ("customer",))[0]
k = 300 / 25.4
def ink_box(img):
    g = img.convert("L").point(lambda v: 255 if v < 235 else 0)
    return g.getbbox()
for mg in (0, 1, 2, 3, 5):
    f = R.fit_page(page, mg, 100, 0, 0)
    b = ink_box(f)
    check('1.%d margin %d mm: same A5 size, all ink at least %d mm from every edge' % (mg, mg, mg),
          f.size == page.size and b[0] >= mg * k - 2 and b[1] >= mg * k - 2 and f.width - b[2] >= mg * k - 2 and f.height - b[3] >= mg * k - 2, (b, f.size))
big = R.fit_page(page, 3, 103, 0, 0); small = R.fit_page(page, 3, 90, 0, 0)
wb = ink_box(big); ws = ink_box(small)
check('2 size + / − makes the invoice bigger / smaller, still centred', (wb[2] - wb[0]) > (ws[2] - ws[0]) and abs((ws[0] + ws[2]) / 2 - page.width / 2) < 6)
m0 = ink_box(R.fit_page(page, 3, 100, 0, 0)); mr = ink_box(R.fit_page(page, 3, 100, 2, -1.5))
check('3 move right 2 mm / up 1.5 mm', abs((mr[0] - m0[0]) - 2 * k) < 3 and abs((mr[1] - m0[1]) + 1.5 * k) < 3, (m0, mr))
check('4 silly values are kept in bounds (no crash, same size)', R.fit_page(page, 99, 999, 999, -999).size == page.size and R.fit_page(page, None, None, None, None).size == page.size)
check('5 nothing asked: the very same picture (no extra work)', R.fit_page(page, 0, 100, 0, 0) is page)
check('6 the program reads the options with sensible defaults (3 mm, 100 %)', api._inv_fit({}) == (3.0, 100.0, 0.0, 0.0) and api._inv_fit({"margin": "2", "scale": "97", "dx": "", "dy": None}) == (2.0, 97.0, 0.0, 0.0))

# ---- the preview for the settings
r = api.invoice_print_preview({"margin": 3, "scale": 100})
check('7 the settings preview is a picture of the page with the printer edge shaded', r["ok"] and r["data"].startswith("data:image/png;base64,"), r.get("error"))

# ---- printing, hammered (the real program code; only Windows' printer is faked)
REAL_PLAT = appmod.sys.platform; appmod.sys.platform = 'win32'
got, calls = [], []
def fake_pages(name, pgs, w, h, paper=0, landscape=False, color=None, title=''):
    got.append((name, len(pgs), pgs[0].size, ink_box(pgs[0])))
    time.sleep(.05)
LP.gdi_pages = fake_pages
LP.default_printer = lambda: 'EPSON L1250 Series'
t0 = time.time()
out = [api.print_invoice(inv["number"], {"margin": 3, "scale": 100})["data"] for _ in range(15)]
dt = time.time() - t0
check('8 fifteen prints one after another: every one goes through, quickly', out == [True] * 15 and dt < 20, (out, dt))
b = got[-1][3]
check('9 what reaches the printer keeps the 3 mm margin', b[0] >= 3 * k - 2 and got[-1][2] == (2481, 1754), b)
seen = []
ths = [threading.Thread(target=lambda: seen.append(api.print_invoice(inv["number"], {})["data"])) for _ in range(6)]
[t.start() for t in ths]; [t.join(10) for t in ths]
check('10 six presses at the same moment: one prints, the others answer «busy», nobody waits forever',
      len(seen) == 6 and seen.count(True) >= 1 and set(seen) <= {True, 'busy'} and not any(t.is_alive() for t in ths), seen)
def boom(*a, **kw): raise OSError('printer_unavailable')
LP.gdi_pages = boom
r1 = api.print_invoice(inv["number"], {})
LP.gdi_pages = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('driver crashed'))
r2 = api.print_invoice(inv["number"], {})
LP.gdi_pages = fake_pages
r3 = api.print_invoice(inv["number"], {})
check('11 a stopped printer and a crashing driver give plain answers, and the next print works', r1["data"] == 'printer_unavailable' and r2["data"] == 'error' and r3["data"] is True, (r1, r2, r3))
lock_free = app.lock.acquire(timeout=.5)
if lock_free: app.lock.release()
check('12 after all that the program is free (no lock left held)', lock_free and appmod.Api._print_gate.acquire(blocking=False))
appmod.Api._print_gate.release()

# ---- the labels (stickers), hammered the same way
lab = []
LP.send_raw = lambda name, data: (lab.append(('zpl', name, len(data))), time.sleep(.03))
LP.gdi_print = lambda name, img, w, h, copies=1: (lab.append(('gdi', name, img.size, copies)), time.sleep(.03))
LP.is_zpl_printer = lambda n: 'zebra' in n.lower() or 'zdesigner' in n.lower()
LP.printer_dpi = lambda n: 203
outs = []
for pr in ('ZDesigner ZD220-203dpi ZPL', 'EPSON L1250 Series') * 5:
    outs.append(api.print_label(code, 2, {"pr": pr, "kind": "auto"}))
ok_lab = [o for o in outs if o and o.get("data") is True]
check('13 ten label prints (Zebra and the Epson) all go through', len(ok_lab) == 10 and len(lab) >= 10, (outs[:3], lab[:3]))
check('14 Zebra gets its own language (ZPL), the Epson gets a picture', any(x[0] == 'zpl' for x in lab) and any(x[0] == 'gdi' for x in lab), lab[:4])
lock_free = app.lock.acquire(timeout=.5)
if lock_free: app.lock.release()
check('15 and the program is still free after the labels', lock_free)
appmod.sys.platform = REAL_PLAT


# ---- the settings screen: arrows, margins, preview
async def ui():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("openSettings('invoice')"); await pg.wait_for_timeout(400)
        await pg.evaluate("showPane('invoice')"); await pg.wait_for_timeout(800)
        check('16 the invoice settings show margins, size and move arrows, and a preview picture',
              await pg.evaluate("!!$('ivMg')&&!!$('ivSc')&&!!$('ivDxV')&&!!$('ivDyV')") and (await pg.evaluate("$('ivPrev').src")).startswith('data:image/png'))
        for _ in range(3): await pg.click("text=−")
        await pg.click("#ivMg span[data-v='2']")
        await pg.click("button[title='يمين']"); await pg.click("button[title='تحت']"); await pg.click("button[title='تحت']")
        await pg.wait_for_timeout(600)
        o = await pg.evaluate("invGet()")
        check('17 the arrows and the margin choice are kept (97 %%, 2 mm, right 0.5, down 1)', o['scale'] == 97 and o['margin'] == 2 and o['dx'] == 0.5 and o['dy'] == 1, o)
        check('18 the numbers on screen say it in words', '97%' in await pg.inner_text('#ivSc') and 'يمين' in await pg.inner_text('#ivDxV') and 'تحت' in await pg.inner_text('#ivDyV'))
        H.CALLS.clear()
        await pg.evaluate("directInvoice(%r)" % inv["number"]); await pg.wait_for_timeout(500)
        sent = [a for m, a in H.CALLS if m == 'print_invoice']
        check('19 printing sends those settings', sent and sent[0][1].get('margin') == 2 and sent[0][1].get('scale') == 97, sent)
        await pg.click("text=رجوع للافتراضي"); await pg.wait_for_timeout(300)
        o = await pg.evaluate("invGet()")
        check('20 «back to default»: 3 mm, 100 %, no move', o['margin'] == 3 and o['scale'] == 100 and o['dx'] == 0 and o['dy'] == 0, o)
        check('21 no page errors', not errs, errs)
        await b.close()
asyncio.run(ui())
print(f"{sum(res)}/{len(res)} passed")
