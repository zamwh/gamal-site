"""The sale invoice on the approved A5 design (Dec 2026): drawn here, printed straight to the printer (two A5 pages: customer's
copy and shop's copy, the paper, orientation and colour set in the printer's own settings), found by number or date in the
program and on Telegram (month, then day, with buttons), shared on WhatsApp as a link that opens the same picture on the site."""
import asyncio, ctypes, json, os, re, shutil, subprocess, sys, tempfile, threading, time, types, urllib.request, urllib.parse, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import numpy as np
import app as appmod
import core, invoice_render as R, invoice_link as IL, label_print as LP
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 12")]
inv = s.invoice(s.create_sale(own, [{"code": c} for c in codes[:3]], "محمد أحمد", "777123456")["number"])

# ---- the picture
k = 300 / 72
pages = R.render(inv)
check('1 one print = two A5 pages (customer, shop), 300 dpi, on its side', len(pages) == 2 and pages[0].size == (2481, 1754))
a = np.asarray(pages[0].convert('L')); bg = np.asarray(R._Page('customer', 300).img.convert('L'))
def inked(x0, x1, y0, y1):
    sl = (slice(int((y0 + R.TOP) * k), int((y1 + R.TOP) * k)), slice(int(x0 * k), int(x1 * k)))
    return int(((a[sl] < 110) & (bg[sl] > 200)).sum())
check('2 the number, date, customer, three lines, total and words are written in their places',
      all(inked(*b) > 40 for b in [(40, 146, 96, 110), (470, 545, 95, 108), (125, 530, 121, 136), (69, 322, 167, 183), (69, 322, 200, 216),
                                    (461, 548, 298, 318), (168, 408, 299, 317)]) and inked(69, 322, 216, 232) == 0)
check('3 nothing written outside the boxes (the frame, logo and QR stay clean)', inked(0, 595, -6, 90) == 0 and inked(415, 585, 323, 384) == 0)
check('4 the shop copy has the same writing on the shop design', np.asarray(pages[1].convert('L'))[int((121 + R.TOP) * k):int((136 + R.TOP) * k), int(125 * k):int(530 * k)].min() < 110)
big = dict(inv, number="DS000900", items=[dict(inv["items"][0], code="D%06d" % i) for i in range(9)])
check('5 nine pieces: two pairs of pages (8 lines a page)', len(R.render(big)) == 4)
check('6 weights split into grams and ملي (thousandths)', [R._weight_parts(w) for w in (12.35, 4, 0.999, 1.9996)] == [('12', '350'), ('4', '000'), ('0', '999'), ('2', '000')])
pdf = R.pdf(inv)
check('7 the PDF has the two A5 pages', pdf[:4] == b'%PDF' and len(re.findall(rb'/Type\s*/Page[^s]', pdf)) == 2, len(re.findall(rb'/Type\s*/Page[^s]', pdf)))

# ---- Windows printing (the calls Windows gets, recorded)
from ctypes import wintypes
calls = []
class FakeWS:
    def __getattr__(self, n):
        def f(*a):
            calls.append((n, a))
            if n == 'DocumentPropertiesW':
                if a[3] is None: return 220
                if a[5] == 10: calls.append(('dm', bytes(a[3].raw[:100])))
                return 1
            if n == 'GetDeviceCaps': return {88: 600, 90: 600, 112: 50, 113: 40}.get(a[1], 0)
            if n == 'CreateDCW': calls.append(('dc_dm', a[3] is not None)); return 5
            if n in ('StartDocW', 'StartPage'): return 1
            if n == 'StretchDIBits': calls.append(('page', a[3], a[4], a[7], a[8]))
            return 1
        return f
fake = types.SimpleNamespace(**{n: getattr(ctypes, n) for n in dir(ctypes) if not n.startswith('__')})
fake.windll = types.SimpleNamespace()   # like Windows: there is no winspool.dll, so a windll.winspool shortcut must fail
loaded = []
def _windll(name, **k):
    if name not in ('winspool.drv', 'gdi32'):
        raise OSError('no such library: ' + name)
    loaded.append(name); return FakeWS()
fake.WinDLL = _windll
LP._WS = LP._GDI = None
real_win = LP._win; LP._win = lambda: (fake, wintypes)
LP.gdi_pages('HP Color', pages, 210.0, 148.5, paper=11, landscape=True, color=True)
dm = [c[1] for c in calls if c[0] == 'dm'][0]
fields = int.from_bytes(dm[72:76], 'little')
check('8 the printer\'s own settings get A5, on its side, in colour, one-sided (checked by its driver)',
      int.from_bytes(dm[76:78], 'little') == 2 and int.from_bytes(dm[78:80], 'little') == 11 and int.from_bytes(dm[92:94], 'little') == 2
      and fields & 0x1 and fields & 0x2 and fields & 0x800 and fields & 0x1000 and not fields & 0x4 and ('dc_dm', True) in calls, (fields, dm[76:80]))
pg = [c for c in calls if c[0] == 'page']
check('9 two pages, each stretched to the whole A5 at the printer\'s resolution (600 dpi)', len(pg) == 2 and pg[0][1:3] == (4961, 3508) and pg[0][3:5] == (2481, 1754), pg)
names = [c[0] for c in calls]
check('10 the job is opened and closed properly', names.count('StartPage') == 2 and names.count('EndPage') == 2 and 'EndDoc' in names and names[-1] == 'DeleteDC')
calls.clear(); LP.gdi_pages('HP Color', pages[:1], 210.0, 148.5, paper=11, landscape=True, color=False)
dm = [c[1] for c in calls if c[0] == 'dm'][0]
check('11 «black and white» sets the printer to monochrome', int.from_bytes(dm[92:94], 'little') == 1)
LP._win = real_win; LP._WS = LP._GDI = None

# ---- the program: print, one at a time, lock free, answers, log
api._uid = own
real_plat = appmod.sys.platform; appmod.sys.platform = 'win32'
got = {}
def fake_pages(name, pgs, w, h, paper=0, landscape=False, color=None, title=''):
    got.update(name=name, n=len(pgs), size=pgs[0].size, paper=paper, land=landscape, color=color); time.sleep(.5)
LP.gdi_pages = fake_pages
LP.default_printer = lambda: 'Default Printer'
seen = {}
t = threading.Thread(target=lambda: seen.setdefault('r', api.print_invoice(inv['number'], {'pr': 'HP Color', 'copies': 'both', 'color': '1'}))); t.start(); time.sleep(.15)
other = app.lock.acquire(timeout=.2)
if other: app.lock.release()
busy = api.print_invoice(inv['number'], {})
t.join()
check('12 print: the customer\'s copy alone, even where «both» was saved before, on A5 (paper 11) on its side, in colour, on the chosen printer', seen['r'] == {'ok': True, 'data': True}
      and got == {'name': 'HP Color', 'n': 1, 'size': (2481, 1754), 'paper': 11, 'land': True, 'color': True}, (seen, got))
check('13 a second print meanwhile answers «busy», and sales keep the lock', busy == {'ok': True, 'data': 'busy'} and other)
api.print_invoice(inv['number'], {'copies': 'customer', 'color': '0'})
check('14 «customer copy only» and «black and white», default printer', got['n'] == 1 and got['color'] is False and got['name'] == 'Default Printer', got)
api.print_invoice(inv['number'], {'dx': 3})
real_data = api._invoice_data; api._invoice_data = lambda n: big
check('15 a big invoice prints all its pages', api.print_invoice(big['number'], {})['data'] is True and got['n'] == 2)
check('15b the shop\'s copy only when asked for by name', api.print_invoice(big['number'], {'copies': 'shop'})['data'] is True and got['n'] == 2)
api._invoice_data = real_data
LP.gdi_pages = lambda *a, **k: (_ for _ in ()).throw(OSError('printer_unavailable'))
r1 = api.print_invoice(inv['number'], {})
LP.default_printer = lambda: ''
r2 = api.print_invoice(inv['number'], {})
check('16 a stopped printer / no printer are plain answers', r1['data'] == 'printer_unavailable' and r2['data'] == 'no_printer', (r1, r2))
log = open(os.path.join(s.base_dir, 'print.log'), encoding='utf-8').read()
check('17 every invoice print leaves a line in print.log', ('invoice %s (customer)' % inv['number']) in log and '(shop)' in log and 'printer_unavailable' in log)
appmod.sys.platform = real_plat
check('18 off Windows the program says so', api.print_invoice(inv['number'], {})['data'] == 'not_windows')
check('19 the invoice window gets the picture', api.invoice_png(inv['number'])['data'].startswith('data:image/png;base64,'))

# ---- finding invoices in the program
L = lambda **kw: [r['number'] for r in api.list_invoices(kw.get('kind'), kw.get('q', ''), kw.get('day', ''))['data']]
today = inv['created_at'][:10]
check('20 search by part of the number, by the customer\'s name or phone, by day and by month',
      inv['number'] in L(q=inv['number'][-3:]) and L(q='محمد') == [inv['number']] and L(q='777123') == [inv['number']]
      and inv['number'] in L(day=today) and inv['number'] in L(day=today[:7]) and L(day='2001-01-01') == [] and L(day='junk') != [])

# ---- WhatsApp share
u = api.invoice_share(inv['number'])['data']
check('21 not linked to the server: WhatsApp opens the customer\'s chat with the total', u.startswith('https://api.whatsapp.com/send?phone=967777123456&text=') and 'الإجمالي' in urllib.parse.unquote(u), u[:80])
s.set_setting('sync', dict(s.setting('sync', {}) or {}, url='https://almshrqigold.com', key='BRANCHKEY123'))
import sync_client
c0 = sync_client._cfg(s)
u = urllib.parse.unquote(api.invoice_share(inv['number'])['data'])
m = re.search(r'https://almshrqigold\.com/i/([A-Z0-9-]+)/([0-9a-f]{12})', u)
check('22 linked: the message carries the invoice link, signed with the branch key', bool(m) and m.group(1) == inv['number'] and IL.check([c0.get('key')], m.group(1), m.group(2)), (c0, u[:200]))
check('23 a changed number or a wrong signature is refused', m and not IL.check([c0.get('key')], 'DS999999', m.group(2)) and not IL.check(['OTHER'], m.group(1), m.group(2)))

# ---- Telegram (server side)
import invoices_tg as V, telegram_bot, staff_menu
s.set_setting('pos_keys', {str(inv['branch_id']): 'BRANCHKEY123'})
s.db.execute("CREATE TABLE IF NOT EXISTS pos_refs (ref TEXT PRIMARY KEY, invoice TEXT, branch TEXT, ts TEXT)")
s.db.execute("INSERT OR REPLACE INTO pos_refs VALUES (?,?,?,?)", ('A-PS000777', inv['number'], inv['branch_id'], core.now())); s.db.commit()
t1, kb = V.months(s)
check('24 Telegram: months with their invoice counts', 'الشهر' in t1 and kb['inline_keyboard'][0][0]['callback_data'] == 'v:m:' + today[:7])
t2, kb = V.days(s, today[:7])
check('25 then the days of the month that have invoices', any(b['callback_data'] == 'v:d:' + today for r in kb['inline_keyboard'] for b in r))
t3, kb = V.day_list(s, today)
labels = [b['text'] for r in kb['inline_keyboard'] for b in r]
check('26 then the day\'s invoices, shown with the number on the customer\'s paper', any(l.startswith('PS000777 ·') for l in labels), labels)
s.db.execute("UPDATE pos_refs SET ref='-PS000777-7599b6de71'"); s.db.commit()     # the shop's sales are named «<prefix>-<number>-<id>»
check('26b a sale named «-PS000777-7599b6de71» still shows as PS000777', IL.shop_number(s, inv['number']) == 'PS000777' and IL.find(s, 'PS000777')['server_number'] == inv['number'])
num, msg, _ = V.search(s, 'ps000777')
check('27 typing the paper\'s number finds the invoice', num == inv['number'], (num, msg))
iv, cap, btn = V.card(s, inv['number'])
import urllib.parse as _up
wab = [b for b in btn if b.get('url', '').startswith('https://api.whatsapp.com/send?phone=967777123456&text=')]
msg_txt = _up.unquote(wab[0]['url'].split('text=', 1)[1]) if wab else ''
link = IL.customer_url(s, inv['number'], 'PS000777')
check('28 the card: paper number, customer, total, one «📤 واتساب العميل» button straight to the customer chat with the message and his invoice link',
      iv['number'] == 'PS000777' and 'محمد أحمد' in cap and wab and wab[0]['text'] == '📤 واتساب العميل' and link in msg_txt
      and re.search(r'https://almshrqigold\.com/i/PS000777/[0-9a-f]{12}', msg_txt), (cap, btn))
t = V.wa_text(iv, link)
check('28b the WhatsApp message: thanks, «ملبوس العافية», the invoice number with its link, the follow link',
      'شكراً لزيارتكم' in t and 'ملبوس العافية' in t and 'PS000777' in t and 'almshrqigold.com/c' in t and link in t and IL.check(list((s.setting('pos_keys', {}) or {}).values()), 'PS000777', link.rsplit('/', 1)[1]), t)
class App2: pass
a2 = App2(); a2.lock = threading.RLock(); a2.store = s; a2.public_url = 'https://x'
bot = telegram_bot.Bot.__new__(telegram_bot.Bot); bot.app = a2; bot.inv_wait = {}
out = []
bot.call = lambda token, method, data=None, timeout=35: out.append((method, data or {})) or {'ok': True, 'result': {}}
bot.upload = lambda token, method, fields, files: out.append(('upload:' + method, fields, {k: os.path.getsize(v) for k, v in files.items()})) or {'ok': True}
bot.send = lambda token, chat, text, buttons=None, markup=None: out.append(('send', text, markup))
for cb in ('v:menu', 'v:cal', 'v:m:' + today[:7], 'v:d:' + today, 'v:last', 'v:i:' + inv['number'], 'v:p:' + inv['number'], 'v:m:junk', 'v:d:junk', 'v:i:NOPE'):
    bot._invoices('T', 111, cb, 9)
cards = [o for o in out if o[0] == 'send' and 'api.whatsapp.com' in json.dumps(o[2] or {})]
check('29 pressing the buttons: the invoice comes as a card with the WhatsApp button (no picture in the chat), junk never crashes',
      cards and not [o for o in out if o[0] == 'upload:sendPhoto'] and out[-1][0] == 'send' and 'ما قدرت' in out[-1][1], [o[0] for o in out])
out.clear(); bot.inv_wait[111] = time.time(); bot._invoice_search('T', 111, 'PS000777')
check('30 a typed number opens the invoice card', out and out[0][0] == 'send' and 'api.whatsapp.com' in json.dumps(out[0][2]))
got_cb = []
s.invoice_cb = got_cb.append
import pos_sync
k0 = pos_sync.keys(s, own)[0]['key']
c9 = s.one("SELECT code FROM pieces WHERE status='available' LIMIT 1")['code']
import base64 as _b64
import datetime as dt
_pic = R.png_small(iv)
pos_sync.sync(s, {'key': k0, 'sales': [{'ref': '-PS000888-abcdef1234', 'codes': [c9], 'items': [{'code': c9}], 'customer': 'ج', 'phone': '', 'number': 'PS000888', 'pic': _b64.b64encode(_pic).decode()}]})
check('30b every sale from the shop sends its invoice card to the staff', len(got_cb) == 1 and IL.shop_number(s, got_cb[0]) == 'PS000888', got_cb)
check('30c the shop own picture (with the stamp) is kept on the server for that sale', got_cb and IL.stored_pic(s, got_cb[0]) == _pic and len(_pic) < 400000, len(_pic))
del s.invoice_cb
check('31 the staff keyboard has «🧾 الفواتير» and staff get the new keyboard', any('الفواتير' in t for row in staff_menu.SECTIONS for t in row) and staff_menu.VERSION >= 6
      and staff_menu.section_name('🧾 الفواتير') == 'الفواتير')

# ---- the site page behind the link (a real server)
DATA = tempfile.mkdtemp()
st = core.Store('demo', DATA); o2 = st.one("SELECT id FROM users WHERE username='owner'")['id']
cc = [r['code'] for r in st.q("SELECT code FROM pieces WHERE status='available' LIMIT 2")]
iv2 = st.create_sale(o2, [{'code': c} for c in cc], 'زبون الموقع', '777000111')
st.set_setting('pos_keys', {str(st.invoice(iv2['number'])['branch_id']): 'KEY-XYZ'})
st.db.execute("CREATE TABLE IF NOT EXISTS pos_refs (ref TEXT PRIMARY KEY, invoice TEXT, branch TEXT, ts TEXT)")
st.db.execute("INSERT INTO pos_refs VALUES ('B-PS000123', ?, '', ?)", (iv2['number'], core.now())); st.db.commit(); st.db.close()
PORT = 8793
p = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'],
                     cwd=H.ROOT, stdout=open('/tmp/inv_srv.log', 'w'), stderr=subprocess.STDOUT)
for _ in range(40):
    try: urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/avail', timeout=2); break
    except Exception: time.sleep(.5)
def get(path):
    try:
        r = urllib.request.urlopen(f'http://127.0.0.1:{PORT}' + path, timeout=30); return r.status, r.headers.get('Content-Type', ''), r.read()
    except urllib.error.HTTPError as e:
        return e.code, '', b''
try:
    sg = IL.sig('KEY-XYZ', 'PS000123')
    st1 = get('/i/PS000123/' + sg); st2 = get('/i/PS000123/' + sg + '.png'); st3 = get('/i/PS000123/' + sg + '.pdf')
    check('32 the invoice link opens the invoice picture page (hidden from search engines)', st1[0] == 200 and b'.png' in st1[2] and b'noindex' in st1[2], st1[:2])
    check('33 ...the picture and the PDF', st2[0] == 200 and st2[1] == 'image/png' and st2[2][:4] == b'\x89PNG' and st3[0] == 200 and st3[2][:4] == b'%PDF', (st2[:2], st3[:2]))
    check('34 a wrong signature or another number: not found', get('/i/PS000123/000000000000')[0] == 404 and get('/i/PS000124/' + sg)[0] == 404)
    sec = core.Store('demo', DATA).setting('secret')
    wsig = IL.sig(sec, 'w:' + iv2['number'])
    w1 = get('/w/%s/%s' % (iv2['number'], wsig)); w2 = get('/w/%s/%s.png' % (iv2['number'], wsig))
    check('35b the staff page: the picture, «انسخ الفاتورة وافتح واتساب», and the customer\'s chat with the thank-you message',
          w1[0] == 200 and 'انسخ الفاتورة وافتح واتساب'.encode() in w1[2] and b'api.whatsapp.com/send?phone=967777000111' in w1[2] and b'ClipboardItem' in w1[2]
          and w2[0] == 200 and w2[2][:4] == b'\x89PNG', (w1[:2], w2[:2]))
    check('35c a wrong signature: not found', get('/w/%s/000000000000' % iv2['number'])[0] == 404)
    # the shop's own PDF kept 60 days, then the link says it expired (the shop keeps every invoice)
    st2_ = core.Store('demo', DATA)
    pdf_raw = R.pdf_e(dict(st2_.invoice(iv2['number']), number='PS000123'))
    IL.keep_pic(st2_, iv2['number'], pdf_raw, 'pdf')
    got_pdf = get('/i/PS000123/' + sg + '.pdf')
    check('35d the link serves the PDF the shop sent (with the stamp), not one drawn again', got_pdf[0] == 200 and got_pdf[2] == pdf_raw and pdf_raw[:5] == b'%PDF-')
    page = get('/i/PS000123/' + sg)
    check('35e the invoice page shows a preview for WhatsApp (picture and title) and a PDF download', b'og:image' in page[2] and 'تحميل الفاتورة PDF'.encode() in page[2])
    def disp(path):
        return urllib.request.urlopen(f'http://127.0.0.1:{PORT}' + path, timeout=30).headers.get('Content-Disposition', '')
    check('35h «تحميل» saves the PDF file on the phone (attachment), opening the link alone still shows it',
          (sg + '.pdf?dl=1').encode() in page[2] and disp('/i/PS000123/' + sg + '.pdf?dl=1').startswith('attachment;')
          and disp('/i/PS000123/' + sg + '.pdf').startswith('inline;') and get('/i/PS000123/' + sg + '.pdf?dl=1')[2] == pdf_raw)
    old = time.time() - 61 * 86400
    for ext in ('pdf', 'png'):
        fp = IL.pic_path(st2_, iv2['number'], ext)
        if os.path.exists(fp): os.utime(fp, (old, old))
    gone = IL.prune(st2_)
    check('35f files older than 60 days leave the server by themselves', gone >= 1 and not os.path.exists(IL.pic_path(st2_, iv2['number'], 'pdf')), gone)
    dd = os.path.join(st2_.base_dir, 'inv_pics'); os.makedirs(dd, exist_ok=True)
    for i in range(6):
        with open(os.path.join(dd, 'X%d.png' % i), 'wb') as fh: fh.write(b'\x89PNG' + b'0' * 1000)
        os.utime(os.path.join(dd, 'X%d.png' % i), (time.time() - 100 + i, time.time() - 100 + i))
    with open(os.path.join(dd, 'half.png.tmp'), 'wb') as fh: fh.write(b'x')
    os.utime(os.path.join(dd, 'half.png.tmp'), (time.time() - 7200, time.time() - 7200))
    with open(os.path.join(dd, 'junk.exe'), 'wb') as fh: fh.write(b'x')
    IL.prune(st2_, max_bytes=3500)
    left = sorted(os.listdir(dd))
    check('35f2 strict: a size ceiling removes the oldest first, half-written and foreign files go too', left == ['X3.png', 'X4.png', 'X5.png'], left)
    st2_.db.execute("UPDATE invoices SET created_at=? WHERE number=?", ((dt.date.today() - dt.timedelta(days=70)).isoformat() + ' 10:00:00', iv2['number'])); st2_.db.commit(); st2_.db.close()
    exp = get('/i/PS000123/' + sg)
    check('35g after 60 days the link says it expired and to ask the shop for a new copy', exp[0] == 200 and 'انتهت صلاحية'.encode() in exp[2] and get('/i/PS000123/' + sg + '.pdf')[0] == 404, exp[2][:200])
    sg9 = IL.sig('KEY-XYZ', 'PS009999')
    w = get('/i/PS009999/' + sg9)
    check('35 a sale not synced yet: «on its way, seconds», the page refreshes itself every 5 s', w[0] == 200 and 'ثواني'.encode() in w[2] and b'content="5"' in w[2])
finally:
    p.terminate()

# ---- the count goes on from page to page (29 Dec 2026)
def _num(img, r):
    X0, X1, Y0, Y1 = (R.COL['n'][0] + 2) * k, (R.COL['n'][1] - 3) * k, (R.ROWS[r] + R.TOP + 2) * k, (R.ROWS[r + 1] + R.TOP - 2) * k
    return np.asarray(img.convert('L').crop((int(X0), int(Y0), int(X1), int(Y1)))) < 170
P3 = R.render(dict(big, items=(big['items'] * 3)[:20]), copies=('customer',))
clean = R._Page('customer', 300).img
check('18b page one keeps the design\'s 1 to 8 untouched', len(P3) == 3 and all((_num(P3[0], r) == _num(clean, r)).all() for r in range(8)))
want = R._Page('customer', 300); want.count_from(9, 8); w3 = R._Page('customer', 300); w3.count_from(17, 8)
check('18c page two counts 9 to 16, page three 17 to 24', all((_num(P3[1], r) == _num(want.img, r)).all() and (_num(P3[2], r) == _num(w3.img, r)).all() and _num(P3[1], r).sum() > 60 for r in range(8))
      and not any((_num(P3[1], r) == _num(clean, r)).all() for r in range(8)))
like = R._Page('customer', 300); like.d.rectangle([0, 0, 1, 1]); font = LP._font(R.DIGITS, int(round(9 * k)))
bw = like.d.textbbox((0, 0), '8', font=font); h8 = np.where(_num(clean, 7).any(1))[0]
check('18d the new numbers are as tall as the design\'s own', abs((bw[3] - bw[1]) - (h8[-1] - h8[0] + 1)) <= 2, (bw, h8[-1] - h8[0] + 1))

# ---- the screen
STUB = """(()=>{const real=window.pywebview.api;window.__c=[];window.__r=true;window.__d=0;
 window.pywebview={api:new Proxy({},{get:(_,m)=>['print_invoice','open_url','print_silent'].includes(m)?(...a)=>{window.__c.push([m,...a]);return new Promise(r=>setTimeout(()=>r({ok:true,data:m==='print_invoice'?window.__r:true}),window.__d))}:real[m]})}})()"""
async def ui():
    async with async_playwright() as pw:
        b, pg, errs = await H.open_ui(pw, api)
        await pg.evaluate("localStorage.removeItem('gm_a5');localStorage.setItem('gm_paper','a4')")
        await pg.reload(); await pg.wait_for_timeout(300); await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(500)
        await pg.fill('#lu', 'owner'); await pg.fill('#lp', '123456'); await pg.press('#lp', 'Enter'); await pg.wait_for_timeout(1500)
        check('36 a program still on A4 moves to A5 once', await pg.evaluate("PRINT_SIZE") == 'a5')
        await pg.click('#nav a[data-v=set]'); await pg.wait_for_timeout(500)
        await pg.evaluate("showPane('invoice')"); await pg.wait_for_timeout(300)
        check('37 settings: A5 approved invoice selected, its printer, copies, colour and nudge shown',
              await pg.evaluate("$('stPaper').value") == 'a5' and await pg.locator('#ivCp').count() == 0 and await pg.is_visible('#ivCl') and await pg.is_visible('#ivPr'))
        await pg.select_option('#ivCl', '0'); await pg.fill('#ivPr', 'HP Color'); await pg.dispatch_event('#ivPr', 'change')
        check('38 the choices are kept', await pg.evaluate("invGet().color") == '0' and await pg.evaluate("lbGet().doc") == 'HP Color')
        await pg.evaluate("go('inv')"); await pg.wait_for_timeout(700)
        await pg.fill('#iq', inv['number'][-3:]); await pg.wait_for_timeout(700)
        rows = await pg.eval_on_selector_all('#invT tr td:first-child', 'e=>e.map(x=>x.textContent)')
        check('39 invoices screen: searching by number filters the list', inv['number'] in rows and len(rows) <= 3, rows)
        await pg.fill('#iq', 'لا يوجد أبداً'); await pg.wait_for_timeout(700)
        check('40 nothing found says so', 'لا توجد فواتير' in await pg.inner_text('#invT'))
        await pg.fill('#iq', ''); await pg.fill('#imon', inv['created_at'][:7]); await pg.dispatch_event('#imon', 'change'); await pg.wait_for_timeout(700)
        check('41 by month', inv['number'] in await pg.inner_text('#invT'))
        await pg.evaluate(STUB)
        await pg.evaluate(f"api('invoice','{inv['number']}').then(printInvoice)"); await pg.wait_for_timeout(1500)
        src = await pg.evaluate("($('invPv')||{}).src||''")
        check('42 the invoice window shows the approved design picture', src.startswith('data:image/png;base64,'))
        await pg.evaluate("window.__d=600; doPrint(); doPrint()"); await pg.wait_for_timeout(100)
        c = await pg.evaluate("__c")
        check('43 «print» sends this invoice straight to the program with the settings, once', len(c) == 1 and c[0][0] == 'print_invoice' and c[0][1] == inv['number']
              and c[0][2]['copies'] == '' and c[0][2]['color'] == '0' and c[0][2]['pr'] == 'HP Color', c)
        await pg.wait_for_timeout(800)
        await pg.evaluate("window.__c=[]; sendWA()"); await pg.wait_for_timeout(600)
        c = await pg.evaluate("__c")
        check('44 the WhatsApp button opens WhatsApp with the invoice', c and c[0][0] == 'open_url' and c[0][1].startswith('https://api.whatsapp.com/send?'), c)
        await pg.evaluate("window.__c=[];window.__d=0"); await pg.evaluate(f"api('invoice','{inv['number']}').then(printInvoice)"); await pg.wait_for_timeout(900)
        await pg.get_by_role('button', name='اطبع نسخة المحل').click(); await pg.wait_for_timeout(400); c = await pg.evaluate("__c")
        check('44b from the invoices screen «اطبع نسخة المحل» prints the shop copy', len(c) == 1 and c[0][2]['copies'] == 'shop', c)
        await pg.screenshot(path='/tmp/inv_window.png')
        await pg.evaluate("window.__c=[];localStorage.setItem('gm_inv',JSON.stringify({copies:'both',color:'1'}))"); await pg.evaluate(f"api('invoice','{inv['number']}').then(i=>printInvoice(i,true))"); await pg.wait_for_timeout(1200); c = await pg.evaluate("__c")
        check('44c after a sale: one print by itself, no shop copy, no button for it, whatever was saved before', len(c) == 1 and c[0][2]['copies'] == '' and await pg.get_by_role('button', name='اطبع نسخة المحل').count() == 0, c)
        JSV = "const v={kind:'%s',number:'%s',kind_label:'سند',name:'علي',phone:'770000001',amount:5,balance_after:0,total:5,items:[],ts:'2026-12-22 13:00',created_at:'2026-12-22 13:00'};"
        shop_btn = pg.get_by_role('button', name='اطبع نسخة المحل')
        for n, (kind, no, call) in enumerate((('purchase', 'PS-9', 'printInvoice(v%s)'), ('debt', 'DB-9', '{const a=api;api=async m=>m==="voucher"?v:"";printVoucher(v.number%s).finally(()=>api=a)}'))):
            await pg.evaluate("localStorage.setItem('gm_autoprint','0');AUTO_PRINT=false;window.__r=true;window.__c=[]")
            await pg.evaluate('()=>{' + JSV % (kind, no) + call % ',true' + '}'); await pg.wait_for_timeout(500); hidden = await shop_btn.count() == 0
            await pg.evaluate('()=>{' + JSV % (kind, no) + call % '' + '}'); await pg.wait_for_timeout(500); await pg.evaluate("window.__c=[]")
            await shop_btn.click(); await pg.wait_for_timeout(300); c = await pg.evaluate("__c")
            if kind == 'purchase': await pg.screenshot(path='/tmp/voucher_window.png')
            check('44%s %s voucher: the shop copy only by its button, in a window opened by hand' % ('de'[n], kind), hidden and len(c) == 1 and c[0][1] == no and c[0][2]['copies'] == 'shop', (hidden, c))
        await pg.evaluate("window.__r='printer_unavailable'; window.__d=0; doPrint()"); await pg.wait_for_timeout(300)
        check('45 a stopped printer is said plainly', 'مطفأة' in await pg.inner_text('#toast'))
        check('46 no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(ui())
import invoice_render as _R
def _row(img): return img.crop((int(img.width * .345), int(img.height * .302), int(img.width * .43), int(img.height * .335))).convert('L').point(lambda v: 0 if v < 200 else 255).tobytes()
def _sale(name, n, ph='770000001'): return {'number': 'S-000145', 'scan': 'S-000145-4F7A2C', 'created_at': '2026-12-22 13:00:00', 'customer_name': name, 'customer_phone': ph, 'total': 5,
                             'items': [{'description': 'خاتم', 'karat': 21, 'weight': 1, 'line_total': 5}] * n}
_a = [_R.render(_sale(nm, n), 300, ('customer',), e=e)[0] for nm, n, e in (('علي', 1, False), ('عبدالرحمن محمد عبدالله أحمد الصالحي المرادي', 1, False), ('علي', 9, True), ('', 1, False))]
check('47 «المحترم» stays in one place, whatever the length of the name (none too)', len({_row(x) for x in _a}) == 1)
try:
    import zxingcpp
    _v = _R.render_voucher({'kind': 'receipt', 'number': 'RC-00012', 'ts': '2026-12-22 13:00:00', 'name': 'علي', 'phone': '770000001', 'amount': 5, 'balance_after': 0}, copies=('shop',))[0]
    _p = _R.render_purchase(dict(_sale('علي', 1), number='P-000012', customer_id_note='0123456789'), copies=('shop',))[0]
    got = [[r.text for r in zxingcpp.read_barcodes(x.resize((x.width * 200 // 300, x.height * 200 // 300))) if 'Code128' in str(r.format).replace(' ', '')] for x in _a + [_v, _p]]
    check('48 every paper\'s barcode reads whole, with the phone under it', got == [['S-000145-4F7A2C']] * 4 + [['RC-00012'], ['P-000012']], got)
except ImportError:
    pass
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
