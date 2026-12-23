"""Several pieces in one order (picks / bride set): one transfer, pieces shown «محجوزة», the order reaches the branch POS,
confirming confirms all, a confirmed web order sells at the POS with its deposit, cancel frees the pieces."""
import json, os, sys, tempfile, threading, base64
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, pos_sync, sync_client
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
srv = core.Store('demo', tempfile.mkdtemp())
owner = srv.one("SELECT id FROM users WHERE role='owner'")["id"]
r = srv.request_group(['D000001', 'D000003'], 'سالم', '777123456', True, 'deposit', 'سالم', 'x.jpg', meta={'hold': 1, 'hold_until': 9e12, 'night': 1})
check('1 one order number for two pieces', r['number'].startswith('DR') and r['codes'] == ['D000001', 'D000003'], r)
check('2 both pieces are held (shown «محجوزة»)', {'D000001', 'D000003'} <= core.held_codes(srv))
try:
    srv.request_group(['D000003', 'D000004'], 'ب', '777000111', True, 'full', 'ب', 'y.jpg'); ok = False
except core.GoldError as e: ok = 'D000003' in str(e)
check('3 a held piece cannot be ordered again', ok)
# POS
bid = srv.q('SELECT id FROM branches')[0]['id']; srv.set_setting('pos_keys', {bid: 'k'})
pos = core.Store('demo', tempfile.mkdtemp())
out = pos_sync.sync(srv, {'key': 'k', 'sales': []})
check('4 sync carries the holds', set(out['holds']) == {'D000001', 'D000003'} and out['holds']['D000001']['status'] == 'pending')
sync_client._apply_holds(pos, out['holds'], out['stock'])
check('5 the branch shows them reserved', pos.piece('D000001')['status'] == 'reserved' and pos.piece('D000003')['status'] == 'reserved')
check('6 the cashier is told (bell)', pos.one("SELECT COUNT(*) n FROM notifications WHERE kind='reservation'")['n'] >= 2)
seller = pos.one("SELECT id FROM users WHERE role='seller'")["id"]
try:
    pos.create_sale(seller, [{'code': 'D000001'}], 'x', '1'); ok = False
except core.GoldError as e: ok = 'محجوزة للصباح' in str(e)
check('7 not sold at the POS while the transfer is unchecked', ok)
srv.confirm_reservation(owner, r['number'] + '-1')
rows = srv.q("SELECT status FROM reservations WHERE grp=?", (r['number'],))
check('8 confirming one piece confirms the whole order', all(x['status'] == 'active' for x in rows), rows)
out = pos_sync.sync(srv, {'key': 'k', 'sales': []}); sync_client._apply_holds(pos, out['holds'], out['stock'])
inv = pos.create_sale(seller, [{'code': 'D000001'}], 'سالم', '777123456')
dep = out['holds']['D000001']['deposit']
check('9 confirmed web order sells at the POS with the deposit deducted', abs(inv['deposit'] - dep) < 1 and dep > 0, (inv['deposit'], dep))
# server sells it from the POS sale, cancel the rest
pos_sync.sync(srv, {'key': 'k', 'sales': [{'ref': 'Q1', 'codes': ['D000001'], 'customer': 'سالم'}]})
check('10 the server sells it and closes that row', srv.piece('D000001')['status'] == 'sold')
srv.close_reservation(owner, r['number'], 'cancelled', 'test')
out = pos_sync.sync(srv, {'key': 'k', 'sales': []}); sync_client._apply_holds(pos, out['holds'], out['stock'])
check('11 cancelling frees the other piece, here and at the branch', 'D000003' not in core.held_codes(srv) and pos.piece('D000003')['status'] == 'available', pos.piece('D000003')['status'])
print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
