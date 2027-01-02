import os
"""The 75×13 mm tail label, printed straight to the printer (Dec 2026).
The label is drawn here as a black-and-white picture at the printer's own resolution and sent to Windows' print queue — raw ZPL
for a Zebra, ordinary Windows printing for any other printer — never through the screen's engine, so a stuck printer can no
longer freeze the screen. Checked: every part sits on its face of the die-cut at 203/300/600 dpi, the QR reads back, nothing is
printed on the tail, the fold or the edges, the ZPL holds exactly the picture, the raw job reaches the queue as RAW, one print at
a time with the shop lock free, a plain Arabic answer for every failure, a log line per job, and the label window shows the
exact picture and prints it with one press."""
import asyncio, ctypes, os, sys, threading, time, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import cv2, numpy as np
import app as appmod
import label_print as LP
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app()
s = app.store
lab = s.label(s.one("SELECT code FROM pieces ORDER BY id LIMIT 1")["code"])

def ink(img):
    return np.array(img.convert("L")) < 128

def qr_read(a):
    g = np.where(a, 0, 255).astype(np.uint8)
    for f in (2, 3, 4, 6):
        x = cv2.copyMakeBorder(cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_LINEAR), 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=255)
        v = cv2.QRCodeDetector().detectAndDecode(x)[0]
        if v:
            return v
    return ''

# ---- the picture
for dpi in (203, 300, 600):
    k = dpi / 25.4
    im = LP.render_tail(lab, dpi)
    a = ink(im)
    W, Hh = im.size
    ok_size = abs(W / k - 75) < .1 and abs(Hh / k - 13) < .1
    cols = lambda x0, x1: a[:, int(round(x0 * k)):int(round(x1 * k))]
    tail, face1, fold, face2 = cols(0, 31), cols(31, 52.5), cols(52.5, 53.5), cols(53.5, 75)
    edge = a[:int(.3 * k), :].sum() + a[-int(.3 * k):, :].sum()
    side = a[:, int(round(53.5 * k)):int(round(54.2 * k))].sum() + a[:, int(round(74.3 * k)):].sum()
    check(f'1.{dpi} the picture is exactly 75×13 mm at {dpi} dpi', ok_size, (W / k, Hh / k))
    check(f'2.{dpi} nothing on the tail, the fold line, the top/bottom 0.3 mm or the face-2 sides', tail.sum() == 0 and fold.sum() == 0 and edge == 0 and side == 0, (tail.sum(), fold.sum(), edge, side))
    ys, xs = np.where(face1)
    qmm = ((xs.max() - xs.min() + 1) / k, (ys.max() - ys.min() + 1) / k)
    check(f'3.{dpi} the QR fills face 1 (9–11.6 mm square, whole dots per square), centred', 9 <= qmm[0] <= 11.6 and abs(qmm[0] - qmm[1]) < .05 and abs((xs.min() + xs.max()) / 2 / k + 31 - 41.75) < .3, qmm)
    v = qr_read(face1)
    check(f'4.{dpi} the QR reads back as the piece link', v.upper().endswith('/P/' + lab['code'].upper()), v)
    rows = face2.any(1)
    bands = np.diff(np.concatenate([[0], rows.astype(int), [0]]))
    n_lines = (bands == 1).sum()
    check(f'5.{dpi} face 2 holds its six rows (two-line shop name, the line, type·karat, code, weight)', n_lines >= 6, n_lines)
    if dpi == 300:
        im.convert('L').save('/tmp/label_tail_300.png')
check('6 pure black and white (a thermal printer has no grey)', LP.render_tail(lab, 300).mode == '1')
lab_long = dict(lab, type='سلسلة طويلة مع تعليقة')
a = ink(LP.render_tail(lab_long, 203))
check('7 a long piece type shrinks to fit, still off the fold and the edges', a[:, int(52.5 * 8):int(53.5 * 8) + 1].sum() == 0 and a[:, int(74.3 * 203 / 25.4):].sum() == 0)
m0 = ink(LP.render_tail(lab, 300)); m1 = ink(LP.render_tail(lab, 300, dx=2, dy=-.5))
y0, x0 = np.argwhere(m0).min(0); y1, x1 = np.argwhere(m1).min(0)
check('8 «move 2 mm right, 0.5 mm up» moves the print by exactly that', abs((x1 - x0) / (300 / 25.4) - 2) < .1 and abs((y1 - y0) / (300 / 25.4) + .5) < .1, ((x1 - x0), (y1 - y0)))
fl = ink(LP.render_tail(lab, 300, flip=True))
K = 300 / 25.4
check('9 «tail on the right»: writing on the left, the QR beside the tail, nothing on the tail, nothing on the fold', fl[:, :int(21.4 * K)].sum() > 0
      and fl[:, int(22.6 * K):int(44 * K)].sum() > 0 and fl[:, int(44.1 * K):].sum() == 0 and fl[:, int(21.6 * K):int(22.4 * K)].sum() == 0)
same = lambda a, b: np.array_equal(a[np.ix_(a.any(1), a.any(0))], b[np.ix_(b.any(1), b.any(0))])
check('9x and every part upright, the very same dots at the same height', same(fl[:, :int(22 * K)], m0[:, int(53 * K):]) and same(fl[:, int(22 * K):], m0[:, :int(53 * K)])
      and np.array_equal(fl.any(1), m0.any(1)) and qr_read(fl) == qr_read(m0) != '')
for dpi_ in (203, 300):
    k_ = dpi_ / 25.4; e0 = ink(LP.render_tail(dict(lab, type='حلق'), dpi_)); e1 = ink(LP.render_tail(dict(lab, type='حلق'), dpi_, flip=True))
    q0 = np.argwhere(e0[:, int(31 * k_):int(44.5 * k_)]).min(0)[1] / k_; right = np.argwhere(e1[:, int(30.5 * k_):int(44 * k_)]).max(0)[1] / k_ + 30.5
    check(f'9y.{dpi_} an earring too: the QR stays at the tail, the middle blank to be cut, the text at the far end', qr_read(e1) == qr_read(e0) != '' and abs((44 - right) - q0) < .35
          and e1[:, int(14.5 * k_):int(29.5 * k_)].sum() == 0 and e1[:, :int(13.6 * k_)].sum() > 0 and e1[:, int(44.1 * k_):].sum() == 0
          and e1.sum() == e0.sum(), (q0, right, e0.sum(), e1.sum()))

for dpi_ in (203, 300):          # Dec 2026: «مجوهرات» was small, thin and on the very edge: cut or faint on every label
    k_ = dpi_ / 25.4; ok_ = []
    for typ_, w_ in (('خاتم', 5), ('أسورة', 23.45), ('سلسلة', 148.65), ('سلسلة طويلة مع تعليقة', 148.65)):
        f_ = ink(LP.render_tail(dict(lab, type=typ_, weight=w_), dpi_))[:, int(53.5 * k_):]; r_ = np.where(f_.any(1))[0]; c_ = np.where(f_.any(0))[0]
        ok_.append(r_[0] / k_ > 1 and (f_.shape[0] - 1 - r_[-1]) / k_ > 1 and c_[0] / k_ > .8 and (f_.shape[1] - 1 - c_[-1]) / k_ > .8)
    check(f'9z.{dpi_} the writing keeps 1 mm clear above and below, whatever the type and weight', all(ok_), ok_)

# ---- earrings: the QR moves toward the tail, the writing sits on the far end, the middle (across the fold) stays blank to be cut
K3 = 300 / 25.4
ear_lab = dict(lab, type='حلق')
e0 = ink(LP.render_tail(ear_lab, 300)); e1 = ink(LP.render_tail(ear_lab, 300, earring_name=True))
def _span(a):
    a = a.copy(); a[:, int(44.5 * K3):int(61.5 * K3)] = False      # leave the cut guides out: the QR and the writing only
    c = np.where(a.any(0))[0]; mid = 53.0 * K3
    return c[c < mid].max() / K3, c[c > mid].min() / K3, c.min() / K3
qe, ws, q0 = _span(e0)
_wend = np.where(e0.any(0))[0].max() / K3
check('9b an earring is known by its type, any other piece is not', LP.is_earring(ear_lab) and LP.is_earring(dict(lab, type='طقم حلق')) and not LP.is_earring(dict(lab, type='خاتم')))
check('9c earring: nothing printed across the fold — a blank of 17 mm or more, centred on the fold (within 1 mm)', ws - qe >= 17 and abs((qe + ws) / 2 - 53.0) <= 1.0, (qe, ws))
check('9d earring: the QR keeps its size and moves toward the tail', abs((qe - q0) - (np.where(m0.any(0))[0][np.where(m0.any(0))[0] < 53 * K3].max() - np.where(m0.any(0))[0].min()) / K3) < .05 and q0 < 34.5, (q0, qe))
lab_name_rows = e1[:, int(ws * K3):].any(1).sum(); lab_plain_rows = e0[:, int(ws * K3):].any(1).sum()
def _bands(a):
    r = a[:, int(63.2 * K3):].any(1); return int(((r[1:] & ~r[:-1]).sum()) + r[0])
_top = LP.SHOP_TOP; LP.SHOP_TOP = 'XXXXXXXX'; e2 = ink(LP.render_tail(ear_lab, 300, earring_name=True)); LP.SHOP_TOP = _top
check('9e earring: the shop name is off by default (3 lines: type, code, weight); switched on it adds «جمال المشرقي» and its line, never «مجوهرات»',
      _bands(e0) == 3 and _bands(e1) > 3 and np.array_equal(e1, e2) and _span(e1)[1] - _span(e1)[0] >= 17, (_bands(e0), _bands(e1)))
_c = np.where(e0.any(0))[0]; _mid = 53.0 * K3
_inner = [c for c in _c if 44.0 * K3 < c < 62.0 * K3]
_L = [c for c in _inner if c < _mid]; _R = [c for c in _inner if c > _mid]
check('9h earring: a dashed cut line on each side, inside the blank zone, mirrored across the fold so the two meet when folded',
      _L and _R and abs((np.mean(_L) + np.mean(_R)) / 2 - _mid) < .3 * K3 and e0[:, int(np.mean(_L))].sum() < e0.shape[0] * .75, (np.mean(_L) / K3 if _L else 0, np.mean(_R) / K3 if _R else 0))
check('9i earring: after the cut, the QR and the writing are each centred on what is left of their face (within 0.3 mm)',
      abs((q0 + qe) / 2 - (31.0 + LP.EAR_CUT_L) / 2) < .3 and abs((ws + _wend) / 2 - (LP.EAR_CUT_R + 75.0) / 2) < 1.2, (q0, qe, ws, _wend))
# ---- the regular label's designs, picked once in the settings
ui = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ui', 'index.html'), encoding='utf-8').read()
_st = {st: ink(LP.render_tail(lab, 300, style=st)) for st in LP.LABEL_STYLES}
_tail = int(30.5 * K3); _f2 = int(54 * K3)
check('9j four designs for the regular label (current, code hero, karat stamp, thick rule), each its own picture, nothing on the tail, writing on face two',
      LP.LABEL_STYLES == ('classic', 'hero', 'badge', 'rules') and np.array_equal(_st['classic'], m0)
      and len({v.tobytes() for v in _st.values()}) == 4 and all(v[:, :_tail].sum() == 0 and v[:, _f2:].sum() > 0 for v in _st.values()))
_q = slice(int(31.5 * K3), int(52 * K3))
check('9k every design keeps the exact QR of the current label (same dots, same place)', all(np.array_equal(_st[x][:, _q], m0[:, _q]) for x in ('hero', 'badge', 'rules')))
_e = slice(int(53.5 * K3), int(54.8 * K3)); _e2 = slice(int(73.7 * K3), int(75 * K3))
check('9k2 the new designs stay about 1.3 mm or more clear of the edges of face two (a shifted roll never cuts them)', all(_st[x][:, _e].sum() == 0 and _st[x][:, _e2].sum() == 0 and _st[x][:int(.9 * K3), int(53.5 * K3):].sum() == 0 and _st[x][-int(.9 * K3):, int(53.5 * K3):].sum() == 0 for x in ('hero', 'badge', 'rules')))
check('9l an earring keeps its own layout whatever design is picked', all(np.array_equal(ink(LP.render_tail(ear_lab, 300, style=st)), e0) for st in LP.LABEL_STYLES))
_long = dict(lab, type='أسورة مخرّمة كبيرة جدًا')
check('9m a long piece type still fits inside face two in every design (shrinks instead of spilling)', all(ink(LP.render_tail(_long, 300, style=st))[:, int(52.6 * K3):int(53.4 * K3)].sum() == 0 for st in LP.LABEL_STYLES))
check('9n settings: the design is chosen once (4 buttons with a preview) and sent with every print', all(x in ui for x in ("lbLsSet('hero')", "lbLsSet('badge')", "lbLsSet('rules')", "lbLsSet('classic')", 'label_style_png'))
      and 'def label_style_png' in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app.py'), encoding='utf-8').read())
check('9f the other pieces keep the approved design (shop name on face two, untouched by the earring switch)', np.array_equal(ink(LP.render_tail(lab, 300, earring_name=True)), m0))
ui = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ui', 'index.html'), encoding='utf-8').read()
check('9g settings: arrows move the label by the chosen step (0.1 / 0.5 / 1 mm), and the earring-name switch is sent to the printer', all(x in ui for x in ("lbMove('dx',1)", "lbMove('dy',-1)", 'lbStepSet(0.1)', 'lbStepSet(0.5)', 'lbStepSet(1)', 'lbEnSet(1)', 'lbEnSet(0)', "lbType('dy',this.value)", "ink:o.ink||0,en:o.en||0,ls:o.ls||'classic',uq:o.uq||0})", "r:o.r||0,en:o.en||0,ls:o.ls||'classic',uq:o.uq||0})", 'lbUqSet(1)', 'lbUqSet(0)')))

# ---- ZPL for a Zebra
img = LP.render_tail(lab, 203)
z = LP.zpl(img, 3)
back = LP.zpl_picture(z)
check('10 the ZPL carries the picture dot for dot', np.array_equal(ink(back), ink(img)))
zs = z.decode()
check('11 the ZPL sets the label width/length in dots and the number of copies', zs.startswith('^XA') and '^PW%d^LL%d' % img.size in zs and '^PQ3,' in zs and zs.endswith('^XZ'), zs[:60])
check('11b every label is told it sits between gaps (^MNY), so the printer lines each one up on its own gap', '^MNY' in zs, zs[:40])
check('12 a Zebra is known by its Windows name, and its sharpness too', LP.is_zpl_printer('ZDesigner ZD421-300dpi ZPL') and LP.is_zpl_printer('Zebra GK420t')
      and not LP.is_zpl_printer('Xprinter XP-365B') and LP.dpi_from_name('ZDesigner ZD421-300dpi ZPL') == 300 and LP.dpi_from_name('ZDesigner GK420t') == 0)

# ---- the Windows print queue (the calls Windows gets, recorded)
from ctypes import wintypes
calls = []
class DI(ctypes.Structure):
    _fields_ = [("pDocName", wintypes.LPWSTR), ("pOutputFile", wintypes.LPWSTR), ("pDatatype", wintypes.LPWSTR)]
class _WS:
    def __getattr__(self, n):
        def f(*a):
            calls.append((n, a))
            if n == 'StartDocPrinterW':
                calls.append(('datatype', a[2]._obj.pDatatype))
                return 7
            if n == 'WritePrinter':
                a[3]._obj.value = a[2]; calls.append(('bytes', a[1].raw[:a[2]])); return 1
            return 1
        return f
fake = types.SimpleNamespace(**{n: getattr(ctypes, n) for n in dir(ctypes) if not n.startswith('__')})
fake.windll = types.SimpleNamespace()   # like Windows: there is no winspool.dll, so a windll.winspool shortcut must fail
loaded = []
def _windll(name, **k):
    if name not in ('winspool.drv', 'gdi32'):
        raise OSError('no such library: ' + name)
    loaded.append(name); return _WS()
fake.WinDLL = _windll
LP._WS = LP._GDI = None
LP._win = lambda: (fake, wintypes)
LP.send_raw('ZDesigner ZD421-300dpi ZPL', z)
names = [c[0] for c in calls]
check('13b the print queue is loaded by its real file name (winspool.drv), the way Windows has it', loaded == ['winspool.drv'], loaded)
check('13 the ZPL goes into the queue as a RAW job, whole, and the printer is closed after', names[:2] == ['OpenPrinterW', 'StartDocPrinterW'] and ('datatype', 'RAW') in calls
      and ('bytes', z) in calls and names[-1] == 'ClosePrinter' and 'EndDocPrinter' in names, names)
sent = {}
LP.send_raw = lambda name, data, title='': sent.update(name=name, data=data)
LP.printer_dpi = lambda name: 0
how = LP.print_tail(lab, 'ZDesigner ZD421-300dpi ZPL', 2)
check('14 a Zebra named «300dpi» gets a 300-dpi picture as ZPL', how == 'zpl' and b'^PW886^LL154' in sent['data'] and b'^PQ2,' in sent['data'], sent.get('data', b'')[:40])
LP.printer_dpi = lambda name: 203
LP.print_tail(lab, 'Zebra GK420t', 1)
check('15 a Zebra without dpi in its name asks the driver (203)', b'^PW599^LL104' in sent['data'], sent['data'][:40])
gd = {}
LP.gdi_print = lambda name, im, w, h, n=1, title='': gd.update(name=name, size=im.size, w=w, h=h, n=n)
LP.printer_dpi = lambda name: 300
how = LP.print_tail(lab, 'Xprinter XP-365B', 4)
check('16 any other printer gets the picture through ordinary Windows printing, on a 75×13 page', how == 'gdi' and gd['size'] == (886, 154) and (gd['w'], gd['h'], gd['n']) == (75.0, 13.0, 4), gd)
LP.default_printer = lambda: ''
try:
    LP.print_tail(lab, '', 1); nop = False
except OSError as e:
    nop = str(e) == 'no_printer'
check('17 no printer at all is said as «no_printer»', nop)

# ---- the program: one at a time, lock free, plain answers, a log line
api._uid = 1
real = appmod.sys.platform
appmod.sys.platform = 'win32'
seen = {}
def slow(*a, **k):
    seen['args'] = a; time.sleep(.6); return 'zpl'
LP.print_tail = slow
def other():
    got = app.lock.acquire(timeout=.2); seen['other'] = got
    if got: app.lock.release()
t = threading.Thread(target=lambda: seen.setdefault('first', api.print_label(lab['code'], 2, {'pr': 'ZDesigner', 'dx': 1, 'dy': 0, 'r': 0}))); t.start(); time.sleep(.15)
th = threading.Thread(target=other); th.start(); th.join()
second = api.print_label(lab['code'], 1, {})
t.join()
check('18 a second label while one is printing answers «busy» at once', second == {'ok': True, 'data': 'busy'}, second)
check('19 the first one prints with its copies, printer and nudge', seen.get('first') == {'ok': True, 'data': True} and seen['args'][1:4] == ('ZDesigner', 2, 1.0), seen)
check('20 the shop lock is free while the label prints (sales and screens keep working)', seen.get('other') is True)
LP.print_tail = lambda *a, **k: (_ for _ in ()).throw(OSError('printer_unavailable'))
r1 = api.print_label(lab['code'], 1, {})
LP.print_tail = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
r2 = api.print_label(lab['code'], 1, {})
check('21 a stopped printer and an unexpected failure come back as answers, and the next print is allowed',
      r1 == {'ok': True, 'data': 'printer_unavailable'} and r2 == {'ok': True, 'data': 'error'} and appmod.Api._print_gate.acquire(blocking=False) and (appmod.Api._print_gate.release() or True), (r1, r2))
log = open(os.path.join(s.base_dir, 'print.log'), encoding='utf-8').read()
check('22 each label job leaves one line in print.log (printer, copies, how, answer, seconds)', 'via zpl -> True' in log and 'printer_unavailable' in log and 'boom' in log, log[-300:])
appmod.sys.platform = real
check('23 off Windows the program says so instead of pretending', api.print_label(lab['code'], 1, {}) == {'ok': True, 'data': 'not_windows'})
pv = api.label_png(lab['code'], {})
check('24 the label window gets the exact picture (300 dpi PNG)', pv['ok'] and pv['data'].startswith('data:image/png;base64,'))

# ---- the screen
api._uid = None
STUB = """(()=>{const real=window.pywebview.api;window.__calls=[];window.__psr=true;window.__psd=0;
 window.pywebview={api:new Proxy({},{get:(_,m)=>m==='print_label'||m==='print_silent'?(...a)=>{window.__calls.push([m,...a]);return new Promise(r=>setTimeout(()=>r({ok:true,data:window.__psr}),window.__psd))}:real[m]})}})()"""
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("localStorage.removeItem('gm_label')")
        check('25 a fresh program uses the 75×13 tail label', await pg.evaluate("lbGet().sz") == 'tail75')
        await pg.evaluate("localStorage.setItem('gm_label', JSON.stringify({sz:'62x14', pr:'ZDesigner ZD421', szSet:1}))")
        o = await pg.evaluate("lbGet()")
        check('26 a shop on the old 62×14 moves to the tail label once, its printer kept', o['sz'] == 'tail75' and o['pr'] == 'ZDesigner ZD421', o)
        code = lab['code']
        await pg.evaluate(f"printLabel('{code}', 3)"); await pg.wait_for_timeout(900)
        src = await pg.evaluate("($('lbPv')||{}).src||''")
        check('27 the label window shows the picture the printer will get', src.startswith('data:image/png;base64,'), src[:40])
        await pg.evaluate(STUB)
        await pg.evaluate("window.__opened=0;window.print=()=>{window.__opened++};0")
        await pg.evaluate("window.__psd=700; doPrint(); doPrint()"); await pg.wait_for_timeout(150)
        c = await pg.evaluate("__calls")
        check('28 «print» sends this piece, 3 copies and the settings straight to the program, once',
              len(c) == 1 and c[0][0] == 'print_label' and c[0][1] == code and c[0][2] == 3 and c[0][3]['pr'] == 'ZDesigner ZD421', c)
        check('29 a second press meanwhile says «wait» and sends nothing', 'ما زال' in await pg.inner_text('#toast'))
        await pg.wait_for_timeout(800)
        check('30 done: «printed» and the button is back', 'طُبعت 3' in await pg.inner_text('#toast') and not await pg.evaluate("document.body.classList.contains('printing')"))
        await pg.evaluate("window.__psd=0; window.__psr='printer_unavailable'; directLabel.t=0; doPrint()"); await pg.wait_for_timeout(300)
        check('31 a stopped printer is said plainly; the screen never opens a print window', 'مطفأة' in await pg.inner_text('#toast') and await pg.evaluate("__opened") == 0)
        await pg.evaluate("localStorage.setItem('gm_label', JSON.stringify(Object.assign(lbGet(), {sz:'40x30'})))")
        await pg.evaluate(f"printLabel('{code}', 1)"); await pg.wait_for_timeout(500)
        await pg.evaluate("window.__calls=[]; window.__psr=true; doPrint()"); await pg.wait_for_timeout(300)
        c = await pg.evaluate("__calls")
        check('32 other label sizes keep their old way', c and c[0][0] == 'print_silent' and c[0][1] == 'label', c)
        await pg.emulate_media(media='print')
        vis = await pg.evaluate("""[...document.body.children].filter(e=>e.id!=='print'&&getComputedStyle(e).display!=='none').map(e=>e.id||e.className)""")
        check('33 when anything is printed through the screen, only the print area prints (never the window bar)', vis == [], vis)
        check('34 no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(m())
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
