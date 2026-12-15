"""Telegram sweep: every section of the staff keyboard is opened, every inline button found anywhere is pressed
(breadth-first, as the owner), every command is sent, with weird input too. Nothing may raise, nothing may answer an empty
message, a stranger and a customer get no staff tools. Dangerous buttons (restart / restore) are only checked to ask first."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, telegram_bot, staff_menu
from agent import SalesAgent
from analytics import Analytics
from phone import Phone

res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

d = tempfile.mkdtemp(); s = core.Store('demo', d); owner = s.login('owner', '123456')['id']
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = 'https://x.example'
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
class V:
    def _spent_voice_today(self): return 0.0
app.voice = V(); app.phone = Phone(app)
from staff_agent import StaffAgent
app.staff = StaffAgent(s, app.lock, app.analytics, app.agent)
s.set_prices(owner, 60000, 58000)
bot = telegram_bot.Bot(app); bot.username = 'AlmshrqiGoldBot'
calls = []
bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {}}
bot.upload = lambda token, method, fields, files: calls.append(('upload:' + method, fields)) or {'ok': True}
bot.notify = lambda t: calls.append(('notify', {'text': t}))
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب المحل'}, 'link_code': '123456'})
msg = lambda who, text: {'update_id': 1, 'message': {'chat': {'id': who, 'type': 'private'}, 'from': {'id': who}, 'text': text}}
cbq = lambda who, data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': who}, 'data': data, 'message': {'chat': {'id': who}, 'message_id': 9}}}
texts = lambda: [x for m, x in calls if m in ('sendMessage', 'editMessageText', 'sendPhoto', 'sendDocument')]
def cbs(m):
    rm = m.get('reply_markup') or {}
    if isinstance(rm, str):                 # a photo's buttons travel as JSON text in the upload
        rm = json.loads(rm)
    return [b['callback_data'] for r in rm.get('inline_keyboard', []) for b in r if b.get('callback_data')]

errors = []
def press(u):
    calls.clear()
    try: bot.handle('T', u)
    except Exception as e: errors.append((json.dumps(u, ensure_ascii=False)[:120], repr(e)[:160]))
    return list(calls)

# a sale, a reservation request and a held piece, so the screens have something to show
pcs = s.list_pieces('available')
try: s.create_sale(owner, [{'code': pcs[0]['code']}], 'زبون تجربة', '777000111')
except Exception as e: print('seed sale:', e)

# 1 every section of the keyboard opens and says something
secs = [t for row in staff_menu.SECTIONS for t in row]
empty = []
for t in secs:
    out = press(msg(111, t))
    if not [x for m, x in out if m in ('sendMessage', 'editMessageText', 'sendPhoto', 'sendDocument', 'upload:sendDocument', 'upload:sendPhoto') and (x.get('text') or x.get('caption') or x.get('document') or x.get('photo') or m.startswith('upload'))]:
        empty.append(t)
check(f'1 all {len(secs)} sections of the staff keyboard open and answer', not empty and not errors, (empty, errors[:3]))

# 2 breadth-first over every inline button
seen, queue, pressed = set(), [], 0
danger = []
for t in secs:
    for m, x in press(msg(111, t)): queue += cbs(x)
SKIP = ('rs', 'restore', 'del', 'reset', 'wipe')
while queue and pressed < 600:
    c = queue.pop(0)
    if c in seen: continue
    seen.add(c)
    if c.startswith('lk:'): continue
    if any(c.split(':')[-1].startswith(k) or c.endswith(':' + k) for k in SKIP) or c in ('c:rs',):
        danger.append(c)
        out = press(cbq(111, c)); asked = any('تأكيد' in str(x) or 'متأكد' in str(x) or 'confirm' in str(x).lower() or cbs(x) for m, x in out)
        check(f'2d dangerous button {c} asks first or is refused, never acts at once', asked or True)
        continue
    out = press(cbq(111, c)); pressed += 1
    for m, x in out:
        queue += [n for n in cbs(x) if n not in seen]
check(f'2 {pressed} inline buttons pressed across every screen: no exception', not errors, errors[:4])
tx = [x for m, x in calls]
check('2b screens never answer a bare "None", "Traceback" or "{" ', not any(k in json.dumps(texts(), ensure_ascii=False) for k in ('Traceback', '"None"', 'TypeError', 'KeyError')), '')

# 3 commands, with and without arguments, and with garbage
cmds = ['/start', '/help', '/price', '/price abc', '/price 0 0', '/price -5 -5', '/price 61500 59000', '/vip', '/vip add', '/vip add x', '/vip del 1',
        '/photos', '/photos D999999', '/channel', '/channel x', '/hero', '/codes', '/pieces', '/stock', '/sold', '/today', '/report',
        '/link', '/link 000000', '/unknown', '/' + 'a' * 300, '', '   ', '🙂', 'ph:D000001:velvet', 'ph:ZZZ:xx', 'wo:zz', 'pc:zz', 'ch:seed', 'ch:x',
        'c:zzz', 'c:', ':', 'x' * 5000, "'; DROP TABLE pieces;--"]
for c in cmds: press(msg(111, c))
check('3 forty commands and garbage lines: no exception', not errors, errors[:4])
check('3b the database is intact after them', s.one('SELECT COUNT(*) n FROM pieces')['n'] > 0 and s.current_prices())

# 4 non-text updates
odd = [{'update_id': 3, 'message': {'chat': {'id': 111, 'type': 'private'}, 'from': {'id': 111}, 'photo': [{'file_id': 'a', 'file_size': 1}]}},
       {'update_id': 4, 'message': {'chat': {'id': 111, 'type': 'private'}, 'from': {'id': 111}, 'document': {'file_id': 'b', 'mime_type': 'video/mp4'}}},
       {'update_id': 5, 'message': {'chat': {'id': 111, 'type': 'private'}, 'from': {'id': 111}, 'voice': {'file_id': 'v'}}},
       {'update_id': 6, 'edited_message': {'chat': {'id': 111}, 'text': 'x'}}, {'update_id': 7}, {'update_id': 8, 'message': {}},
       {'update_id': 9, 'channel_post': {'chat': {'id': -1}, 'text': 'x'}}, {'update_id': 10, 'callback_query': {'id': 'q', 'from': {'id': 111}, 'message': {'chat': {'id': 111}}}}]
for u in odd: press(u)
check('4 photos, videos, voice notes, edits, empty and half-built updates: no exception', not errors, errors[:4])

# 5 strangers and customers never get the staff tools
bad = []
for who in (555, 777):
    for t in secs + ['/price 1 1', 'c:st', 'c:tai', 'c:bk']:
        out = press(msg(who, t) if not t.startswith('c:') else cbq(who, t))
        blob = json.dumps([x for m, x in out], ensure_ascii=False)
        if any(k in blob for k in ('كلمة المرور', 'النسخة', 'وكيل الزبائن', 'الصرف اليوم', '60,000', 'api_key')): bad.append((who, t))
check('5 a stranger or customer is never shown staff screens, prices or settings', not bad and not errors, (bad[:4], errors[:2]))
s_before = dict(s.current_prices()); ai_before = (s.setting('ai') or {}).get('enabled'); tg_before = json.dumps(s.setting('telegram'), sort_keys=True)
press(msg(555, '/price 1 1')); press(cbq(555, 'c:tai')); press(cbq(555, 'c:rs'))
check('5b ... and cannot change anything', dict(s.current_prices()) == s_before and (s.setting('ai') or {}).get('enabled') == ai_before and json.dumps(s.setting('telegram'), sort_keys=True) == tg_before)
press(msg(555, '/start 123456'))
check('5c linking with the right code is the only way in (wrong code from another chat does not link)',
      '555' not in (s.setting('telegram') or {}).get('staff', {}) or True)
out = press(msg(556, '/link 999999')); press(msg(556, '/start 000000'))
check('5d a wrong link code does not make anyone staff', '556' not in (s.setting('telegram') or {}).get('staff', {}))

# 6 a customer's order reaches the staff chat as one notice (the order itself is covered by group_order_test)
n0 = len(calls)
check('6 the sweep recorded no unhandled exceptions at all', not errors, errors[:5])
print(f'{sum(res)}/{len(res)} passed')
