"""Section pictures from Telegram (owner, 2026-12-03): a «🗂️ صور الأقسام» button in the control menu, copy-ready prompts per kind of piece,
and the staff replaces a section's picture by sending a photo (same system as the hero pictures). The site shows the new picture."""
import io, json, os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, telegram_bot, control, cat_prompts as cp
from agent import SalesAgent
from analytics import Analytics
from PIL import Image
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); owner = s.login('owner', '123456')['id']
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = 'https://x.example'
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
bot = telegram_bot.Bot(app); calls = []
bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {}}
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب'}, 'link_code': '1'})
cbq = lambda data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': 111}, 'data': data, 'message': {'chat': {'id': 111}, 'message_id': 9}}}
def press(data):
    calls.clear(); bot.handle('T', cbq(data)); return list(calls)
def btns(c):
    return [b['callback_data'] for m, x in c for r in (x.get('reply_markup') or {}).get('inline_keyboard', []) for b in r if b.get('callback_data')]
check('1 the control menu has the button', 'c:cats' in [b for _, b in control.OPTIONS])
c = press('c:cats'); b = btns(c)
check('2 the page lists the 7 site sections, the prompts and the reset', all(('c:cp:' + k) in b for k in cp.SITE_KEYS) and 'c:cpm' in b and 'c:cp0' in b, b)
c = press('c:cpm'); b = btns(c)
check('3 the prompts menu lists all 8 kinds (with gloves) and «send all»', all(('c:pm:' + k) in b for k, _, _ in cp.KINDS) and 'c:pm:all' in b, b)
for k, n, _ in cp.KINDS:
    c = press('c:pm:' + k); m = [x for me, x in c if me == 'sendMessage']
    t = m[0]['text'] if m else ''
    check('4 ' + k + ' prompt sent as a copyable block', len(m) == 1 and m[0].get('parse_mode') == 'HTML' and t.count('<pre>') == 1 and 'MODEL image' in t and 'NEGATIVE' in t and len(t) < 4000, t[:80])
c = press('c:pm:all'); check('5 «send all» sends 8 messages', len([1 for me, x in c if me == 'sendMessage']) == 8, len(c))
check('6d every prompt forces a square 1:1 output', all('perfectly SQUARE' in cp.prompt(k) and 'Not portrait' in cp.prompt(k) for k, _, _ in cp.KINDS))
check('6c every prompt forbids stretching and joining pieces', all('WORN NATURALLY' in cp.prompt(k) and 'never connect an earring' in cp.prompt(k) for k, _, _ in cp.KINDS))
check('6b every prompt gives the model a pose that presents the piece', all('POSE' in cp.prompt(k) for k, _, _ in cp.KINDS))
check('6 every prompt carries the fidelity rule, the closed-dress framing and the site palette, and no hijab styling', all('SHAPE LOCK' in cp.prompt(k) and 'no visible face' in cp.prompt(k) and 'warm black-brown' in cp.prompt(k) and 'NOTHING COVERS THE PIECE' in cp.prompt(k) and 'no hijab or sleeve over the jewelry' in cp.prompt(k) and 'wrapped' not in cp.prompt(k) and 'beige' not in cp.prompt(k) for k, _, _ in cp.KINDS))
# changing a section's picture
press('c:cp:rings'); check('7 waiting for the ring photo', (bot.hero_wait.get(111) or {}).get('kind') == 'cat' and bot.hero_wait[111]['cat'] == 'rings')
bio = io.BytesIO(); Image.new('RGB', (900, 1200), (190, 150, 110)).save(bio, 'JPEG')
bot._download = lambda token, fid, size: bio.getvalue()
calls.clear()
bot.handle('T', {'update_id': 3, 'message': {'chat': {'id': 111, 'type': 'private'}, 'from': {'id': 111}, 'photo': [{'file_id': 'f', 'file_size': 100}]}})
ci = s.setting('cat_imgs', {}) or {}
mdir = os.path.join(s.base_dir, 'media', s.mode)
check('8 the photo is saved as the ring section picture', ci.get('rings', '').startswith('ct_') and os.path.exists(os.path.join(mdir, ci['rings'])), ci)
check('9 the owner is told', any('رحيل' in '' or 'خواتم' in (x.get('text') or '') for me, x in calls if me == 'sendMessage'), calls[:2])
check('10 the wait is closed', 111 not in bot.hero_wait)
import web
pl = None
try:
    srv = web.Server.__new__(web.Server); srv.app = app
    pl = srv.site_payload()
except Exception as e:
    print('payload:', repr(e)[:200])
check('11 the site payload carries catImgs', pl is not None and pl.get('catImgs', {}).get('rings') == '/media/' + ci.get('rings', 'x'), (pl or {}).get('catImgs'))
# a second photo replaces the first (the old file is removed)
old = ci['rings']
press('c:cp:rings'); bio2 = io.BytesIO(); Image.new('RGB', (900, 1200), (100, 80, 60)).save(bio2, 'JPEG'); bot._download = lambda token, fid, size: bio2.getvalue()
bot.handle('T', {'update_id': 4, 'message': {'chat': {'id': 111, 'type': 'private'}, 'from': {'id': 111}, 'photo': [{'file_id': 'g', 'file_size': 100}]}})
ci2 = s.setting('cat_imgs', {}) or {}
check('12 replaced: new name, old file deleted', ci2['rings'] != old and not os.path.exists(os.path.join(mdir, old)), (old, ci2))
c = press('c:cp0'); check('13a the reset asks first and nothing changed', 'c:cp0y' in btns(c) and (s.setting('cat_imgs', {}) or {}).get('rings'))
c = press('c:cp0y'); check('13 reset returns the defaults, with an undo button', not (s.setting('cat_imgs', {}) or {}) and 'c:cpu' in btns(c))
check('13b the picture file is still on disk', os.path.exists(os.path.join(mdir, ci2['rings'])))
c = press('c:cpu'); check('13c undo brings the pictures back', (s.setting('cat_imgs', {}) or {}).get('rings') == ci2['rings'])
press('c:cp0y'); ups = []
bot.upload = lambda token, method, fields, files: ups.append((method, fields, files)) or {'ok': True}
c = press('c:cpr'); check('13d «استرجاع صوري» sends the saved picture with the section buttons', len(ups) == 1 and 'c:cpa:%s:belts' % ci2['rings'] in json.dumps(ups[0][1], ensure_ascii=False), ups)
c = press('c:cpa:%s:belts' % ci2['rings']); check('13e choosing a section puts the picture back there', (s.setting('cat_imgs', {}) or {}).get('belts') == ci2['rings'])
c = press('c:cpa:ct_1_aaaaaaaaaa:belts'); check('13f an unknown file is refused', (s.setting('cat_imgs', {}) or {}).get('belts') == ci2['rings'])
press('c:cp0y')
c = press('c:cp:gloves'); check('14 gloves are prompt-only, no picture slot', 111 not in bot.hero_wait)


# pictures saved without Pillow keep their own extension (png / webp): they are found too
import shutil
for ext in ('png', 'webp'):
    nm = 'ct_1700000000_%s.%s' % ('ab12cd34ef' if ext == 'png' else 'ab12cd34e0', ext)
    open(os.path.join(mdir, nm), 'wb').write(b'x')
fl = control.orphan_cat_files(app)
check('15 saved png and webp section pictures are found too', any(f.endswith('.png') for f in fl) and any(f.endswith('.webp') for f in fl), fl)
ups.clear(); press('c:cpr')
nm_png = [f for f in fl if f.endswith('.png')][0]
check('16 and offered with working buttons', any(('c:cpa:%s:rings' % nm_png) in json.dumps(u[1], ensure_ascii=False) for u in ups), len(ups))
press('c:cpa:%s:rings' % nm_png); check('17 choosing puts the png back', (s.setting('cat_imgs', {}) or {}).get('rings') == nm_png)
sys.exit(0 if all(res) else 1)
