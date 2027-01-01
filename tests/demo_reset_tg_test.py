"""Telegram: «🧪 إعادة القطع التجريبية» in the control menu puts the demo pieces back as they were (D000001…), after a confirmation; in live mode it refuses."""
import os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, telegram_bot, control
from agent import SalesAgent
from analytics import Analytics
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); owner = s.login('owner', '123456')['id']
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = 'https://x'
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
bot = telegram_bot.Bot(app); calls = []
bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {}}
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب'}, 'link_code': '1'})
cbq = lambda data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': 111}, 'data': data, 'message': {'chat': {'id': 111}, 'message_id': 9}}}
def press(data):
    calls.clear(); bot.handle('T', cbq(data)); return list(calls)
def txt(c): return ' '.join((x.get('text') or '') for m, x in c)
def btns(c): return [b['callback_data'] for m, x in c for r in (x.get('reply_markup') or {}).get('inline_keyboard', []) for b in r if b.get('callback_data')]
check('1 the trial button is off the menus, and still answers from an older message', 'c:rd' not in [b for _, b in control.OPTIONS] and 'c:rdy' in btns(press('c:rd')))
before = sorted(r['code'] for r in s.q("SELECT code FROM pieces WHERE category!='clean_scrap'"))
pc = s.list_pieces('available')
s.create_sale(owner, [{'code': pc[0]['code']}], 'زبون', '777000111'); s.db.commit()
sold = s.one("SELECT COUNT(*) n FROM pieces WHERE status='sold'")['n']
check('2 a sale was made (setup)', sold >= 1, sold)
c = press('c:rd'); check('3 it asks first and offers «نعم»', 'c:rdy' in btns(c) and 'تنمسح' in txt(c), txt(c))
check('4 nothing changed before the confirmation', s.one("SELECT COUNT(*) n FROM pieces WHERE status='sold'")['n'] == sold)
c = press('c:rdy')
after = sorted(r['code'] for r in s.q("SELECT code FROM pieces WHERE category!='clean_scrap'"))
check('5 the demo pieces are back with the same codes, no sold pieces, no invoices', after == before and s.one("SELECT COUNT(*) n FROM pieces WHERE status='sold'")['n'] == 0 and s.one("SELECT COUNT(*) n FROM invoices")['n'] == 0, (before, after))
check('6 the owner is told', '✅' in txt(c), txt(c))
check('7 the login still works (users stay)', s.login('owner', '123456'))
s2 = core.Store('live', tempfile.mkdtemp()); s2.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب'}, 'link_code': '1'}); app.store = s2; app.agent = SalesAgent(s2, app.lock, app.analytics)
c = press('c:rd'); check('8 live mode refuses', 'c:rdy' not in btns(c) and 'للتجربة فقط' in txt(c), txt(c))
sys.exit(0 if all(res) else 1)
