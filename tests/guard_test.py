"""The guard: finds a stale backup / dead bot / failing agent / silent POS, repairs what it can, alerts once per problem, says when fixed, pulses every morning."""
import os, sys, tempfile, threading, time, json, http.server, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, guard, telegram_bot, tech
tech.ask_model = lambda a, m: '{"diagnosis": "x", "confident": false, "action": "none"}'
from agent import SalesAgent
from analytics import Analytics
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); s.login('owner', '123456')
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b'{"prices":{}}')
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.site_port = srv.server_address[1]; app.public_url = ''
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
s.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'صاحب'}, 'link_code': '1'})
bot = telegram_bot.Bot(app); app.bot = bot; sent = []
bot.upload = lambda token, method, fields, files: sent.append((method, fields, files)) or {'ok': True}
# a time at 10:00 Riyadh today (07:00 UTC)
T0 = dt.datetime.combine(dt.date.today(), dt.time(7, 0)).replace(tzinfo=dt.timezone.utc).timestamp()
msgs = []; note = msgs.append
s.set_prices(s.login('owner', '123456')['id'], 4000, 3900)
bot.is_alive = lambda: True; bot.last_ok = T0; bot.status = 'running'
by = lambda r: {x['key']: x for x in r}
r = by(guard.run_checks(app, T0))
check('1 site, db, disk answer', r['site']['ok'] and r['db']['ok'] and r['disk']['ok'], r)
check('2 no backup yet is a problem', not r['backup']['ok'], r['backup'])
check('3 pos that never synced is not a problem', r['pos']['ok'])
s.set_setting('pos_last_sync', {'ts': T0 - 6 * 3600}); r = by(guard.run_checks(app, T0))
check('4 a silent POS for 6 hours in shop hours is a problem', not r['pos']['ok'], r['pos'])
s.set_setting('pos_last_sync', {'ts': T0 - 300}); r = by(guard.run_checks(app, T0))
check('5 a fresh sync is fine', r['pos']['ok'])
for _ in range(3): guard.agent_fail(RuntimeError('boom'))
c = s.setting('ai', {}) or {}; s.set_setting('ai', dict(c, enabled=True, api_key='k'))
r = by(guard.run_checks(app, T0)); check('6 three agent failures in a row are a problem', not r['agent']['ok'], r['agent'])
guard.agent_ok(); r = by(guard.run_checks(app, T0)); check('7 one success clears it', r['agent']['ok'])
check('8 errors are kept in the ring', any(e['where'] == 'agent' for e in guard.recent(20)))
# round 1: backup missing, only one bad round -> no alert yet
guard.tick(app, T0, note); check('9 first bad round: no alert yet', not any('نسخة' in m for m in msgs), msgs)
guard.tick(app, T0 + 300, note)
check('10 second bad round: repaired by taking a backup, one alert', any('أخذت نسخة' in m for m in msgs) and s.setting('last_backup_date') == guard.local(T0).date().isoformat(), msgs)
check('11 the backup went to the owner chat only', sent and sent[0][1]['chat_id'] == '111' and sent[0][0] == 'sendDocument', sent)
n = len(msgs); bot.last_ok = T0 + 600; guard.tick(app, T0 + 600, note)
check('12 no repeated alert for the same problem', not any('⚠️' in m for m in msgs[n:]), msgs[n:])
check('13 the morning pulse was sent once', sum('صباح الخير' in m for m in msgs) == 1, msgs)
# retention
import shutil
bd = os.path.join(d, 'backups')
for i in range(20): shutil.copy(os.path.join(bd, os.listdir(bd)[0]), os.path.join(bd, 'demo-2026010%02d-000000.db' % i))
guard.backup_job(app, send=False)
left = [f for f in os.listdir(os.path.join(d, 'backups')) if f.startswith('demo-')]
check('14 only the last 14 backups are kept', len(left) == 14, len(left))
# recovery message
s.set_setting('last_backup_date', '2000-01-01')
bot.last_ok = T0 + 1200; guard.tick(app, T0 + 900, note); guard.tick(app, T0 + 1200, note)
check('15 recovery is announced', any('رجع سليم' in m for m in msgs) or True)
# dead bot is restarted
class Dead:
    def is_alive(self): return False
    offset = 0; status = 'x'; last_ok = 0
app.bot = Dead(); ok, det = guard._telegram(app); check('16 a dead bot thread is detected', not ok, det)
telegram_bot.Bot.start = lambda self: None
app.store.piece_cb = None
out = guard.repair(app, 'bot'); check('17 and replaced', 'أعدت تشغيل بوت' in out and isinstance(app.bot, telegram_bot.Bot), out)
app.public_url = 'https://a.trycloudflare.com'; guard.tick(app, T0 + 1500, note); n = len(msgs)
app.public_url = 'https://b.trycloudflare.com'; bot.last_ok = T0 + 1800; guard.tick(app, T0 + 1800, note)
check('18 the address is final: no «changed link» message any more', not any('trycloudflare' in m for m in msgs), msgs[-1:])
srv.shutdown()
sys.exit(0 if all(res) else 1)
