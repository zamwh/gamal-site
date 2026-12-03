"""Telegram «📦 تحديثات البرنامج»: shows releases and branches; owner switches auto / pilot / hold / back; others cannot."""
import os, sys, tempfile, threading, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, telegram_bot, pos_release
from agent import SalesAgent
from analytics import Analytics
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); s.login('owner', '123456')
FB = tempfile.mkdtemp(); open(os.path.join(FB, 'app.py'), 'w').write('a=1\n'); pos_release.refresh(d, FB)
open(os.path.join(FB, 'app.py'), 'w').write('a=2\n'); pos_release.refresh(d, FB)
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = ''
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب', '222': 'موظف'}, 'link_code': '1'})
s.set_setting('pos_branches', {'1': {'r': 1, 'status': 'updated', 'seen': 0}})
bot = telegram_bot.Bot(app); calls = []
bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {}}
cbq = lambda who, data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': who}, 'data': data, 'message': {'chat': {'id': who}, 'message_id': 9}}}
def press(who, data): calls.clear(); bot.handle('T', cbq(who, data)); return ' '.join((x.get('text') or '') for m, x in calls)
check('1 the updates button is in the system group', 'c:up' in press(111, 'c:g:sys') or any('c:up' in json.dumps(x) for _, x in calls))
t = press(111, 'c:up'); check('2 shows newest release and each branch', 'أحدث إصدار على السيرفر: 2' in t and 'الإصدار 1' in t, t)
check('3 a non-owner cannot change it', 'للمالك فقط' in press(222, 'c:uph'))
bid = str(s.branches()[0]['id'])
press(111, 'c:upp:' + bid); check('4 pilot on one branch', pos_release.target(s, d, bid) == 2 and pos_release.target(s, d, '999') == 1)
press(111, 'c:upby'); check('5 everybody back to the previous release', pos_release.target(s, d, bid) == 1)
press(111, 'c:upa'); check('6 back to automatic', pos_release.target(s, d, bid) == 2)
sys.exit(0 if all(res) else 1)
