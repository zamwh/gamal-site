"""Gold price post in the channel: greeting by time of day (varied), both prices with the note, a photo of a recent piece; button after saving the price."""
import os, sys, tempfile, threading, random
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, telegram_bot, tg_channel, control
from agent import SalesAgent
from analytics import Analytics
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); own = s.login('owner', '123456')['id']
s.set_prices(own, 60500, 57500, pound_sell=468000, pound_buy=462000); s.db.commit()
import datetime as dt
day = dt.datetime.combine(dt.date.today(), dt.time(0), tzinfo=dt.timezone.utc).timestamp()
m = tg_channel.price_caption(s, day + 6 * 3600 - 3 * 3600)      # 06:00 Yemen
e = tg_channel.price_caption(s, day + 20 * 3600 - 3 * 3600)     # 20:00 Yemen
check('1 morning greeting in the morning', m.split('\n')[0] in tg_channel.MORNING, m)
check('2 evening greeting in the evening', e.split('\n')[0] in tg_channel.EVENING, e)
check('3 prices and the note (no word about making)', 'مصنعي' not in m and all(x in m for x in ('نشتري 57,500', 'نبيع 60,500 وأكثر حسب النوعية', 'نشتري 462,000', 'نبيع 468,000', '#جمال_المشرقي')), m)
check('4 the greeting varies', len({tg_channel.price_caption(s, day + 6 * 3600 - 3 * 3600).split('\n')[0] for _ in range(40)}) > 2)
check('4b no greeting or closing line mentions gold', not any('ذهب' in g for g in tg_channel.MORNING + tg_channel.NOON + tg_channel.EVENING + tg_channel.CLOSERS))
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = 'https://x'
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب'}, 'link_code': '1', 'channel': {'id': -100, 'username': 'x'}})
bot = telegram_bot.Bot(app); calls = []
bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {'message_id': 1}}
bot.upload = lambda token, method, f, files: calls.append((method, dict(f, _files=files))) or {'ok': True, 'result': {'message_id': 1}}
cbq = lambda data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': 111}, 'data': data, 'message': {'chat': {'id': 111}, 'message_id': 9}}}
bot.handle('T', cbq('c:g:pr')); check('5 the prices group has the post button', any('c:prp' in str(x) for _, x in calls))
calls.clear(); bot.handle('T', cbq('c:prp'))
post = [x for mth, x in calls if mth in ('sendPhoto', 'sendMessage') and x.get('chat_id') == -100]
check('6 posted to the channel', post and 'نشتري 57,500' in (post[0].get('caption') or post[0].get('text') or ''), calls)
check('7 the owner is told', any('نشرت السعر' in (x.get('text') or '') for _, x in calls))
import time
ch = lambda: [x for mth, x in calls if mth in ('sendPhoto', 'sendMessage') and x.get('chat_id') == -100]
def wait(n):
    end = time.time() + 6
    while len(ch()) < n and time.time() < end: time.sleep(0.1)
    time.sleep(0.3)
s.price_cb = bot.price_posted; calls.clear()
s.set_prices(own, 61000, 58000, pound_sell=470000, pound_buy=464000); wait(1)

check('8 a new price is posted by itself', len(ch()) == 1 and 'نشتري 58,000' in (ch()[0].get('caption') or ch()[0].get('text')), calls)
s.set_prices(own, 61000, 58000, pound_sell=470000, pound_buy=464000); wait(1)
check('9 the same numbers again are not posted twice', len(ch()) == 1)
s.set_prices(own, 61500, 58000, pound_sell=470000, pound_buy=464000); wait(2)
check('10 a changed price is posted again', len(ch()) == 2)
sys.exit(0 if all(res) else 1)
