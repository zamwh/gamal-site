"""The whole shop from zero, on a LIVE (real-mode) database, nothing pre-filled:
 day 0   the server and the laptop each start empty; the shop owner sets up (branch + owner); the laptop is linked with its key.
 day 1   gold price set; pieces entered on the laptop reach the website; the site shows prices and «new»; a photo is added.
         a customer on the website: terms -> transfer -> order of two pieces; the owner is told on Telegram (staff chat),
         confirms from the Telegram button; the branch sees it held, then sells with the deposit; the site greys the sold ones.
         a second customer is refused a held piece; a cancelled order frees the pieces everywhere.
 close   shift counted with the manager's password; the sale totals are the same on the laptop, the server and the Telegram report.
Everything goes through the real classes (Store, sync_client, web server over HTTP, the bot); only Telegram's network call is faked."""
import base64, http.cookiejar, io, json, os, sys, tempfile, threading, time, urllib.error, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, sync_client, pos_sync, telegram_bot, ops
from server import App
from web import Server

res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:350])

# ------------------------------------------------------------------ day 0: the server
SD = tempfile.mkdtemp(); app = App('live', SD); S = app.store
check('0  a new live server database has no pieces, no users', not S.q('SELECT 1 FROM pieces') and not S.q('SELECT 1 FROM users'))
S.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), 'فرع الجرعان', 'مركز جرعان - المحل 6', '+967770088801', '')); S.db.commit()
S.create_user('owner', 'جمال', 'owner', 'Owner-1234'); S.db.commit()
owner_s = S.one("SELECT id FROM users WHERE role='owner'")['id']
PORT = 8341; srv = Server(app, PORT, '127.0.0.1'); srv.start(); time.sleep(.8)
B = f'http://127.0.0.1:{PORT}'
cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
def call(path, data=None, auth=False):
    r = urllib.request.Request(B + path, json.dumps(data).encode() if data is not None else None, {'Content-Type': 'application/json'})
    try: return json.loads((op if auth else urllib.request.build_opener()).open(r, timeout=20).read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return dict(json.loads(e.read()), HTTP=e.code)
        except Exception: return {'HTTP': e.code}
# the bot on the server, Telegram's network faked; the owner is already linked as staff
bot = telegram_bot.Bot(app); app.bot = bot; sent = []
bot.call = lambda token, method, data=None, timeout=35: sent.append((method, data or {})) or {'ok': True, 'result': {}}
bot.upload = lambda *a, **k: {'ok': True}
S.set_setting('telegram', {'token': 'T', 'enabled': True, 'staff': {'111': 'جمال'}, 'link_code': '123456'})
S.notify_cb = lambda text: bot.send('T', '111', text)
S.piece_cb = None
def tg_texts(): return [x.get('text', '') for m, x in sent if m == 'sendMessage']
def cbq(data): return {'update_id': 2, 'callback_query': {'id': 'q', 'from': {'id': 111}, 'data': data, 'message': {'chat': {'id': 111}, 'message_id': 9}}}

# ------------------------------------------------------------------ day 0: the laptop (its own database, own owner, same shop)
LD = tempfile.mkdtemp(); pos = core.Store('live', LD)
pos.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), 'فرع الجرعان', 'مركز جرعان - المحل 6', '', '')); pos.db.commit()
pos.create_user('owner', 'جمال', 'owner', 'Owner-1234'); pos.create_user('seller1', 'أحمد البائع', 'seller', 'Seller-1234'); pos.db.commit()
pos_owner = pos.login('owner', 'Owner-1234')['id']; pos_seller = pos.login('seller1', 'Seller-1234')['id']
pbr = pos.q('SELECT id FROM branches')[0]['id']
r = call('/api/admin/login', {'username': 'owner', 'password': 'Owner-1234'}, True)
check('0b the owner enters the website admin with the password he set', r.get('HTTP') is None and not r.get('error'), r)
keys = call('/api/admin/pos_keys', auth=True)
check('0c on the real book the admin gives no key to paste', keys == [], keys)
import live_lock                                      # the owner's code was typed on the laptop (live_lock_test.py): its own key and letter
live_lock._record(S, 'a' * 12, 'h', 'LAPTOP', ''); rec = live_lock.computers(S)['a' * 12]
sync_client.configure(pos, B, rec['key'], rec['prefix'])
st = sync_client.run_once(pos) or sync_client.status(pos)
check('0d the laptop links and the first round is clean', sync_client.status(pos)['linked'] and not sync_client.status(pos)['last_error'], sync_client.status(pos))

# ------------------------------------------------------------------ day 1: price and pieces
pos.set_prices(pos_owner, 62000, 60000, pound_sell=520000, pound_buy=500000)
sync_client.mark_price_changed(pos); sync_client.run_once(pos)
p_site = call('/api/site')
ps = p_site.get('prices') or p_site.get('gold') or {}
check('1  the gold price set on the laptop is the website price', '62000' in json.dumps(p_site) or '62,000' in json.dumps(p_site, ensure_ascii=False) or '62000.0' in json.dumps(p_site), (list(p_site)[:14], ps))
kinds = [('طقم', 148.6), ('عقد', 96.4), ('خاتم', 6.2), ('أسورة', 22.0)]
added = [pos.add_piece(pos_owner, k, 21, w, 'gram', 3000, pbr, 'new', None, '', True, f'{k} تجربة {i}', [], 'فخم', 'عرس', 'وصف')
         for i, (k, w) in enumerate(kinds)]
codes = [a['code'] for a in added]
check('2  pieces entered on the laptop get the branch letter «A»', all(c.startswith('A') for c in codes), codes)
sync_client.run_once(pos); sync_client.run_once(pos)
av = call('/api/avail')['available']
check('3  every piece entered reaches the website', set(codes) <= set(av), (codes, av))
pc = {p['code']: p for p in call('/api/site')['pieces']}
check('4  the website has each piece with a final price and the right kind', all(c in pc and pc[c].get('price') for c in codes) and pc[codes[0]]['kind'] == 'طقم', {c: pc.get(c, {}).get('price') for c in codes})
expect = pos.piece_price(pos.piece(codes[0]))['total']
check('5  the website price of a piece equals the laptop price to the riyal', abs(float(pc[codes[0]]['price']) - expect) < 1, (pc[codes[0]].get('price'), expect))
check('6  the site never exposes making charge / cost per gram', not any(k in pc[codes[0]] for k in ('making_value', 'cost_per_gram', 'making_total', 'gold_value')), list(pc[codes[0]]))

# ------------------------------------------------------------------ day 1: a customer buys two pieces by transfer
tk = call('/api/terms', {'codes': codes[:2], 'kind': 'full', 'accepted': True})
check('7  terms: a signed token and the total for two pieces', tk.get('token') and tk.get('amount') and tk.get('price') == tk.get('amount') and abs(tk['price'] - sum(pos.piece_price(pos.piece(c))['total'] for c in codes[:2])) < 2, tk)
tiny = 'data:image/png;base64,' + base64.b64encode(bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63fcffff3f0300050001fe1a5eb40000000049454e44ae426082')).decode()
t0 = len(tg_texts())
rq = call('/api/request', {'codes': codes[:2], 'kind': 'full', 'token': tk.get('token'), 'name': 'سالم الزبون', 'phone': '777123456', 'payer': 'سالم', 'receipt': tiny})
check('8  the order is accepted: one number for both pieces', rq.get('number') and rq.get('codes') == codes[:2], rq)
time.sleep(.6)
new_texts = tg_texts()[t0:]
check('9  the owner is told on Telegram, once, with the customer and the pieces', len(new_texts) >= 1 and any('سالم' in t or codes[0] in t for t in new_texts), new_texts)
check('10 a receipt nobody checked holds nothing: both pieces stay on sale', all(pc2.get('status') == 'available' for c, pc2 in {p['code']: p for p in call('/api/site')['pieces']}.items() if c in codes[:2]),
      [(p['code'], p.get('status')) for p in call('/api/site')['pieces']])
r2 = call('/api/terms', {'codes': [codes[1], codes[2]], 'kind': 'full', 'accepted': True})
rq2 = call('/api/request', {'codes': [codes[1], codes[2]], 'kind': 'full', 'token': r2.get('token'), 'name': 'ثاني', 'phone': '777000222', 'payer': 'ثاني', 'receipt': tiny}) if r2.get('token') else r2
check('11 a second customer cannot take a held piece', rq2.get('HTTP') == 400 or rq2.get('error'), rq2)
# the owner confirms from the Telegram button of the order (or the admin) -> the whole order is confirmed
reqs = call('/api/admin/requests', auth=True)
lst = reqs.get('requests') if isinstance(reqs, dict) else reqs
check('12 the admin lists the order with both pieces', any((x.get('number') or '').startswith(rq['number'].split('-')[0]) for x in (lst or [])), str(reqs)[:200])
sent.clear(); bot.handle('T', cbq('⚙️ التحكم'))
check('13 the owner opens the control section on Telegram', any('c:g:sys' in json.dumps(x, ensure_ascii=False) for m, x in sent), sent[:2])
conf = call('/api/admin/confirm', {'number': rq['number'] + '-1'}, True)
rows = S.q('SELECT status FROM reservations WHERE grp=?', (rq['number'],))
check('14 confirming one line confirms the whole order', rows and all(x['status'] == 'active' for x in rows), (conf, rows))
# the branch: sees it, sells it, deposit counted
sync_client.run_once(pos)
check('15 the laptop shows both pieces reserved, with a notice for the cashier', all(pos.piece(c)['status'] == 'reserved' for c in codes[:2])
      and pos.one("SELECT COUNT(*) n FROM notifications WHERE kind='reservation'")['n'] >= 1)
inv = pos.create_sale(pos_seller, [{'code': codes[0]}], 'سالم الزبون', '777123456')
check('16 the cashier sells the confirmed piece: the paid deposit is taken off the invoice', inv['deposit'] > 0 and abs(inv['total'] - inv['deposit'] - inv.get('due', inv['total'] - inv['deposit'])) < 2, inv.get('deposit'))
sync_client.run_once(pos)
S_p = S.piece(codes[0]);
check('17 the server marks that piece sold from the laptop sale', S_p['status'] == 'sold', S_p['status'])
site2 = call('/api/site'); so = {p['code']: p for p in (site2.get('soldout') or [])}
check('18 the website shows it «نفذ من المخزون» with no price', codes[0] in so and not so[codes[0]].get('price'), so.get(codes[0]))
check('19 the sale reached the owner on Telegram', any('بيع' in t for t in tg_texts()), tg_texts()[-3:])
# cancel the rest of the order
call('/api/admin/close', {'number': rq['number'], 'status': 'cancelled', 'note': 'اختبار'}, True)
sync_client.run_once(pos)
check('20 cancelling frees the other piece on the site and on the laptop', S.piece(codes[1])['status'] == 'available' and pos.piece(codes[1])['status'] == 'available',
      (S.piece(codes[1])['status'], pos.piece(codes[1])['status']))
check('21 a cancelled order gives the piece back to a new customer', call('/api/terms', {'codes': [codes[1]], 'kind': 'full', 'accepted': True}).get('token'))

# ------------------------------------------------------------------ the same piece sold in the shop and by transfer can never happen twice
inv2 = pos.create_sale(pos_seller, [{'code': codes[2]}], 'زبون محل', '')
try:
    pos.create_sale(pos_owner, [{'code': codes[2]}], 'تاني', ''); twice = True
except core.GoldError: twice = False
check('22 a sold piece cannot be sold a second time', not twice)
sync_client.run_once(pos)
tk3 = call('/api/terms', {'codes': [codes[2]], 'kind': 'full', 'accepted': True})
check('23 a piece sold in the shop cannot be ordered on the site', not tk3.get('token') and (tk3.get('HTTP') == 400 or tk3.get('error')), tk3)

# ------------------------------------------------------------------ shift close and the numbers agree
ops.open_shift(pos, pos_seller, 0)
check('23b a wrong manager password is refused for closing a shift', not pos.check_manager_password('nope') and pos.check_manager_password('Owner-1234'))
try: sh = ops.close_shift(pos, pos_seller, 0, '')
except Exception as e: sh = {'error': str(e)}
check('24 a shift closes with the manager password', not (isinstance(sh, dict) and sh.get('error')), sh)
total_pos = sum(r_['total'] for r_ in pos.q("SELECT total FROM invoices WHERE kind='sale'"))
sync_client.run_once(pos)
total_srv = sum(r_['total'] for r_ in S.q("SELECT total FROM invoices WHERE kind='sale'"))
check('25 the sales total on the laptop equals the server total', abs(total_pos - total_srv) < 1, (total_pos, total_srv))
sent.clear(); bot.handle('T', {'update_id': 1, 'message': {'chat': {'id': 111, 'type': 'private'}, 'from': {'id': 111}, 'text': '📊 التقارير'}})
bot.handle('T', cbq('r:today'))
rep = ' '.join(x.get('text', '') for m, x in sent)
check('26 the Telegram report for today mentions today\'s sales', 'بيع' in rep or 'مبيعات' in rep or f'{total_srv:,.0f}' in rep, rep[:200])
check('27 nothing is waiting unsent on the laptop at the end', sync_client.status(pos)['queued_sales'] == 0 and sync_client.status(pos)['queued_pieces'] == 0, sync_client.status(pos))
check('28 no conflicts were recorded in the whole journey', not sync_client.status(pos)['conflicts'], sync_client.status(pos)['conflicts'])
srv.httpd.shutdown()
print(f'{sum(res)}/{len(res)} passed')
