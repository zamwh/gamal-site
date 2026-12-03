"""Owner changes the admin-panel password from Telegram without the old one; message deleted; short refused; others refused;
the --admin-password argument is applied once only, so the Telegram change survives restarts."""
import os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, telegram_bot, admin
from agent import SalesAgent
from analytics import Analytics
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); s.login('owner', '123456')
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = ''
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب', '222': 'موظف'}, 'link_code': '1'})
bot = telegram_bot.Bot(app); calls = []
bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {}}
cbq = lambda who, data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': who}, 'data': data, 'message': {'chat': {'id': who}, 'message_id': 9}}}
msg = lambda who, t: {'update_id': 3, 'message': {'message_id': 77, 'chat': {'id': who}, 'from': {'id': who}, 'text': t}}
txt = lambda: ' '.join((x.get('text') or '') for m, x in calls)
calls.clear(); bot.handle('T', cbq(222, 'c:pw')); check('1 a non-owner cannot', 'للمالك فقط' in txt())
calls.clear(); bot.handle('T', cbq(111, 'c:pw')); bot.handle('T', msg(111, '12345'))
check('2 too short is refused and asked again', '8 خانات' in txt() and 111 in bot.pw_wait)
admin.SESSIONS['x'] = (1, 9e12)
calls.clear(); bot.handle('T', msg(111, 'Gamal2026'))
check('3 changed without the old password', 'تغيّرت' in txt() and admin.login(app, 'owner', 'Gamal2026')[0])
check('4 the message with the password is deleted', any(m == 'deleteMessage' and x.get('message_id') == 77 for m, x in calls))
check('5 old sessions are logged out', 'x' not in admin.SESSIONS)
try:
    admin.login(app, 'owner', '123456'); old = True
except Exception:
    old = False
check('6 the old password no longer works', not old)
sys.exit(0 if all(res) else 1)
