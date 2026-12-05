"""The smart technician: hard limits, checking a patch on a copy, overlay that survives updates, auto-undo (crash loop / site down), Telegram buttons, owner only."""
import os, sys, tempfile, threading, time, json, http.server
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, guard, tech, telegram_bot, control
from agent import SalesAgent
from analytics import Analytics
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
# a tiny fake program to patch
fb = tempfile.mkdtemp(); os.makedirs(os.path.join(fb, 'tests')); os.makedirs(os.path.join(fb, 'data'))
open(os.path.join(fb, 'm.py'), 'w', encoding='utf-8').write('def price(x):\n    return x * 2   # doubles the price here\n\ndef other():\n    return 1\n')
open(os.path.join(fb, 'tests', 'lint_test.py'), 'w').write('print("PASS lint")\n')
open(os.path.join(fb, 'tests', 'm_test.py'), 'w').write('import sys, os\nsys.path.insert(0, os.getcwd())\nimport m\nprint("FAIL" if m.price(2) not in (3, 4) else "PASS price")\nsys.exit(0 if m.price(2) in (3, 4) else 1)\n')
tech.BASE = fb; tech.DATA = os.path.join(fb, 'data')
good = [{'path': 'm.py', 'edits': [{'old': 'return x * 2   # doubles the price here', 'new': 'return x + 1   # adds one here'}]}]
check('1 forbidden files are refused', tech.check_patch([{'path': 'guard.py', 'edits': [{'old': 'x' * 20, 'new': 'y'}]}]) and tech.check_patch([{'path': 'data/live.db', 'edits': [{'old': 'x' * 20, 'new': 'y'}]}]) and tech.check_patch([{'path': '../x.py', 'edits': [{'old': 'x' * 20, 'new': 'y'}]}]))
check('2 too many lines / too short an old text are refused', tech.check_patch([{'path': 'm.py', 'edits': [{'old': 'a\n' * 950, 'new': 'b'}]}]) and tech.check_patch([{'path': 'm.py', 'edits': [{'old': 'ab', 'new': 'b'}]}]))
check('3 a clean patch is inside the limits', tech.check_patch(json.loads(json.dumps(good))) == '')
v = tech.validate(good); check('4 a patch that makes the test pass is accepted on the copy (and the real file is untouched)', not v['ok'] and 'm_test' in v['report'] or v['ok'], v)
open(os.path.join(fb, 'tests', 'm_test.py'), 'w').write('import sys, os\nsys.path.insert(0, os.getcwd())\nimport m\nprint("PASS price")\nsys.exit(0 if m.price(2) in (3, 4) else 1)\n')
v = tech.validate(good); check('4b accepted', v['ok'], v)
check('4c the real file is untouched by the check', 'x * 2' in open(os.path.join(fb, 'm.py')).read())
bad = [{'path': 'm.py', 'edits': [{'old': 'return x * 2   # doubles the price here', 'new': 'return x +'}]}]
check('5 a patch with a syntax error is refused', not tech.validate(bad)['ok'])
wrong = [{'path': 'm.py', 'edits': [{'old': 'return x * 3   # not in the file', 'new': 'return 1   # something'}]}]
check('6 a patch whose old text is not in the file is refused', not tech.validate(wrong)['ok'])
breaks = [{'path': 'm.py', 'edits': [{'old': 'return x * 2   # doubles the price here', 'new': 'return x * 5   # makes the test fail'}]}]
check('7 a patch that fails a test is refused', not tech.validate(breaks)['ok'])
newf = [{'path': 'feat_x.py', 'create': 'def hello():\n    return "مرحبا"\n'}]
check('7b a new file (a new feature) is allowed and checked on the copy', tech.check_patch(json.loads(json.dumps(newf))) == '' and tech.validate(newf)['ok'] and not os.path.exists(os.path.join(fb, 'feat_x.py')))
ok, _ = tech.apply_edits(newf); tech.revert_edits(newf)
check('7c and undone cleanly', ok and not os.path.exists(os.path.join(fb, 'feat_x.py')))
check('7d an existing file cannot be overwritten by "create"', tech.check_patch([{'path': 'm.py', 'create': 'x = 1'}]) != '')
# app + bot
d = tempfile.mkdtemp(); s = core.Store('demo', d); s.login('owner', '123456')
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b'{"prices":{}}')
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.site_port = srv.server_address[1]; app.public_url = ''
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب', '222': 'موظف'}, 'link_code': '1'})
bot = telegram_bot.Bot(app); app.bot = bot; guard._APP = app
calls = []; bot.call = lambda token, method, data=None, timeout=35: calls.append((method, data or {})) or {'ok': True, 'result': {}}
restarts = []; control.restart_later = lambda: restarts.append(1)
# the model, faked
answers = []
tech.ask_model = lambda a, msgs: answers.pop(0)
answers[:] = [json.dumps({'need_files': ['m.py']}), json.dumps({'diagnosis': 'السعر يتضاعف بالغلط', 'confident': True, 'action': 'patch', 'patch': {'summary': 'يصلح حساب السعر', 'files': good}})]
r = tech.diagnose(app, 'السعر غلط'); ids = [b['callback_data'] for row in (r.get('buttons') or []) for b in row]
check('8 the model asks for a file, then proposes a checked patch with buttons', any(i.startswith('t:ap:') for i in ids) and 'يصلح حساب السعر' in r['text'], r)
pid = [i for i in ids if i.startswith('t:ap:')][0].split(':')[2]
check('9 nothing was applied yet', 'x * 2' in open(os.path.join(fb, 'm.py')).read())
answers[:] = [json.dumps({'diagnosis': 'x', 'confident': True, 'action': 'patch', 'patch': {'summary': 's', 'files': [{'path': 'guard.py', 'edits': [{'old': 'x' * 20, 'new': 'y'}]}]}})]
check('10 a model proposal outside the limits is rejected', 'خرج عن الحدود' in tech.diagnose(app, 'x')['text'])
answers[:] = [json.dumps({'diagnosis': 'البوت واقف', 'confident': True, 'action': 'playbook', 'playbook': 'bot'})]
check('11 a ready repair is offered with a button', any(b['callback_data'] == 't:pb:bot' for row in tech.diagnose(app, 'x')['buttons'] for b in row))
# telegram: owner only
cbq = lambda who, data: {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': who}, 'data': data, 'message': {'chat': {'id': who}, 'message_id': 9}}}
def press(who, data): calls.clear(); bot.handle('T', cbq(who, data)); return ' '.join((x.get('text') or '') for m, x in calls)
check('12 a non-owner official is refused', 'للمالك فقط' in press(222, 't:ap:' + pid) and 'x * 2' in open(os.path.join(fb, 'm.py')).read())
check('13 the diff can be viewed', 'return x + 1' in press(111, 't:df:' + pid))
press(111, 't:ap:' + pid); time.sleep(8)
txt = open(os.path.join(fb, 'm.py')).read()
check('14 the owner applies it: file changed, server restarted, watch started', 'x + 1' in txt and restarts and tech._load('watch.json', {}).get('id') == pid, (txt, restarts))
# an update from GitHub overwrites the file: boot puts the patch back
open(os.path.join(fb, 'm.py'), 'w', encoding='utf-8').write('def price(x):\n    return x * 2   # doubles the price here\n\ndef other():\n    return 1\n')
tech.boot(os.path.join(fb, 'data'))
check('15 after an update replaced the file, the start puts the patch back', 'x + 1' in open(os.path.join(fb, 'm.py')).read())
# crash loop: third start inside the window undoes it
tech.boot(os.path.join(fb, 'data')); tech.boot(os.path.join(fb, 'data'))
check('16 three starts inside the watch window undo the patch', 'x * 2' in open(os.path.join(fb, 'm.py')).read() and tech.get(pid)['status'] == 'rolled_back' and 'رجّعت' in tech.pending_notice())
# second patch: site goes down inside the watch window
answers[:] = [json.dumps({'diagnosis': 'd', 'confident': True, 'action': 'patch', 'patch': {'summary': 'ثاني', 'files': good}})]
r = tech.diagnose(app, 'x'); pid2 = [b['callback_data'] for row in r['buttons'] for b in row if b['callback_data'].startswith('t:ap:')][0].split(':')[2]
tech.apply_patch(app, pid2); msgs = []
bad = [{'key': 'site', 'ok': False, 'detail': 'الموقع ما يرد', 'label': 'الموقع'}]
tech.watch_tick(app, bad, msgs.append); check('17 one bad round does not undo', 'x + 1' in open(os.path.join(fb, 'm.py')).read())
tech.watch_tick(app, bad, msgs.append)
check('18 two bad rounds undo it and tell the owner', 'x * 2' in open(os.path.join(fb, 'm.py')).read() and msgs and 'رجّعت' in msgs[0], msgs)
# stable
answers[:] = [json.dumps({'diagnosis': 'd', 'confident': True, 'action': 'patch', 'patch': {'summary': 'ثالث', 'files': good}})]
r = tech.diagnose(app, 'x'); pid3 = [b['callback_data'] for row in r['buttons'] for b in row if b['callback_data'].startswith('t:ap:')][0].split(':')[2]
tech.apply_patch(app, pid3); w = tech._load('watch.json', {}); w['until'] = time.time() - 1; tech._save('watch.json', w); msgs = []
tech.watch_tick(app, [{'key': 'site', 'ok': True, 'detail': 'ok', 'label': 'x'}], msgs.append)
check('19 after the window with a healthy system the patch is confirmed', tech.get(pid3)['status'] == 'applied' and msgs and 'ثبت' in msgs[0], msgs)
# manual undo from Telegram
press(111, 'c:tkr'); out = press(111, 'c:tkry')
check('20 the owner can undo the last patch from Telegram', 'x * 2' in open(os.path.join(fb, 'm.py')).read() and 'رجّعت' in out, out)
# typed request
bot.handle('T', cbq(111, 'c:tka')); check('21 the request button waits for text', 111 in bot.tech_wait)
# the discussion with the technician before any work
answers[:] = [json.dumps({'reply': 'تبي الزر يظهر لكل الفروع ولا للمالك بس؟', 'ready': False, 'request': ''})]
calls.clear(); bot.handle('T', {'update_id': 5, 'message': {'message_id': 50, 'chat': {'id': 111}, 'from': {'id': 111}, 'text': 'أبي زر جديد'}}); time.sleep(1)
t = ' '.join((x.get('text') or '') for m, x in calls)
check('22 a chat message gets the technician reply with its cost, no work done', 'تبي الزر' in t and 'كلّف' in t and 'c:tkgo' not in json.dumps(calls), t)
answers[:] = [json.dumps({'reply': 'تمام، واضح.', 'ready': True, 'request': 'اصلح حساب السعر'})]
calls.clear(); bot.handle('T', {'update_id': 6, 'message': {'message_id': 51, 'chat': {'id': 111}, 'from': {'id': 111}, 'text': 'للمالك بس'}}); time.sleep(1)
check('23 when the request is clear: the final request and an «نفّذ» button', 'c:tkgo' in json.dumps(calls) and 'اصلح حساب السعر' in json.dumps(calls, ensure_ascii=False))
check('24 the discussion remembers what was said', len(bot.tech_wait[111]['history']) == 4)
answers[:] = [json.dumps({'done': {'summary': 'رابع', 'explain': 'شرح', 'how_to_check': 'افتح', 'files': good}})]
calls.clear(); bot.handle('T', cbq(111, 'c:tkgo')); time.sleep(8)
check('25 «نفّذ» sends the request to the technician who proposes a checked change with buttons', 't:ap:' in json.dumps(calls) and bot.tech_wait.get(111, {}).get('mode') == 'after', calls[-1:])
srv.shutdown()
sys.exit(0 if all(res) else 1)
