"""Owner, 2026-12-02 17:51: "I never want to see «تعارض» again." Every way the shop program and the website could disagree,
against a real server over HTTP. The shop's sale always lands on the server once, the cashier never sees a conflict, and
anything the owner must act on (a website order on the same piece, a sale entered twice) reaches him as a notice."""
import os, shutil, sys, tempfile, time, urllib.request, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, sync_client, pos_sync
from server import App
from web import Server

res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
app = App('demo', tempfile.mkdtemp()); S = app.store
srv = Server(app, 8411, '127.0.0.1'); srv.start(); time.sleep(.5)
B = 'http://127.0.0.1:8411'
S_owner = S.one("SELECT id FROM users WHERE role='owner'")['id']
KEY = pos_sync.keys(S, S_owner)[0]['key']
def new_pos():
    p = core.Store('demo', tempfile.mkdtemp())
    sync_client.configure(p, B, KEY, 'A'); sync_client.run_once(p); sync_client.run_once(p)
    return p, p.login('owner', '123456')['id']
def rounds(p, n=2):
    out = []
    for _ in range(n): out.append(sync_client.run_once(p))
    return out
def conflicts_seen(p, outs=()):
    return sync_client.status(p)['conflicts'] or any(o.get('conflicts') for o in outs if isinstance(o, dict))
srv_status = lambda c: S.one("SELECT status FROM pieces WHERE code=?", (c,))['status']
live_srv = lambda c: S.one("""SELECT COUNT(*) n FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN pieces p ON p.id=ii.piece_id
                              WHERE p.code=? AND i.kind='sale' AND COALESCE(i.status,'ok')!='void'""", (c,))['n']
notices = lambda: [r['title'] for r in S.q("SELECT title FROM notifications WHERE kind='sync' ORDER BY id")]
codes = lambda p: [x['code'] for x in p.list_pieces('available') if x['show_online']]

pos, o = new_pos(); C = codes(pos)
# 1 the reported case: sell, reset the trial items, sell the same pieces again (sale numbers start again from 1)
for c in C[:4]: pos.create_sale(o, [{'code': c}], 'x', '')
outs = rounds(pos)
core.reset_demo_items(pos); sync_client.after_demo_reset(pos); outs += rounds(pos)
check('1a after a reset the website has the pieces back', all(srv_status(c) == 'available' for c in C[:4]), [srv_status(c) for c in C[:4]])
for c in C[:4]: pos.create_sale(o, [{'code': c}], 'y', '')
outs += rounds(pos, 3)
check('1b sales after a reset (same numbers as before) all reach the website', all(srv_status(c) == 'sold' and live_srv(c) == 1 for c in C[:4]),
      [(c, srv_status(c), live_srv(c)) for c in C[:4]])
check('1c no conflict anywhere', not conflicts_seen(pos, outs))

# 2 a retry of the same round (answer lost on the way back) sells nothing twice
snap = sync_client._snapshot(pos, sync_client._cfg(pos))
p5 = C[4]; pos.create_sale(o, [{'code': p5}], 'z', '')
c = sync_client._cfg(pos); snap = sync_client._snapshot(pos, c)
body = {"key": KEY, "sales": [{k: v for k, v in x.items() if k != "_n"} for x in snap["sales"]]}
for _ in range(3):
    r = json.loads(urllib.request.urlopen(urllib.request.Request(B + '/api/pos/sync', json.dumps(body).encode(), {'Content-Type': 'application/json'})).read())
outs = rounds(pos)
check('2 the same sale sent four times is recorded once, no conflict', live_srv(p5) == 1 and not conflicts_seen(pos, outs + [r]), (live_srv(p5), r.get('conflicts')))

# 3 cancel a sale in the shop after it reached the website: the website cancels too, the piece can be sold again
inv = pos.q("SELECT number FROM invoices WHERE kind='sale' AND status!='void' ORDER BY rowid DESC LIMIT 1")[0]['number']
pos.void_invoice(o, inv, 'غلط في البيع'); outs = rounds(pos)
check('3a a sale cancelled in the shop is cancelled on the website, the piece is on sale again there', srv_status(p5) == 'available' and live_srv(p5) == 0, (srv_status(p5), live_srv(p5)))
check('3b ... and stays on sale in the shop (not closed as «sold elsewhere»)', pos.piece(p5)['status'] == 'available', pos.piece(p5)['status'])
pos.create_sale(o, [{'code': p5}], 'ثاني', ''); outs += rounds(pos)
check('3c sold again: one live sale on the website, no conflict', srv_status(p5) == 'sold' and live_srv(p5) == 1 and not conflicts_seen(pos, outs), live_srv(p5))

# 4 offline: cancel and sell again before the website hears of either
p6 = C[5]; pos.create_sale(o, [{'code': p6}], 'a', ''); rounds(pos)
url = sync_client._cfg(pos)['url']; c = sync_client._cfg(pos); c['url'] = 'http://127.0.0.1:9'; sync_client._save(pos, c)
inv = pos.q("SELECT number FROM invoices WHERE kind='sale' AND status!='void' ORDER BY rowid DESC LIMIT 1")[0]['number']
pos.void_invoice(o, inv, 'رجّعها الزبون'); sync_client.run_once(pos)
pos.create_sale(o, [{'code': p6}], 'b', ''); sync_client.run_once(pos)
c = sync_client._cfg(pos); c['url'] = url; sync_client._save(pos, c); outs = rounds(pos)
check('4 cancelled and resold while offline: one live sale on the website, no conflict', live_srv(p6) == 1 and srv_status(p6) == 'sold' and not conflicts_seen(pos, outs), live_srv(p6))

# 5 a website order waiting for its transfer check, and the shop (offline, not knowing) sells the piece
core.reset_demo_items(pos); sync_client.after_demo_reset(pos); rounds(pos); C = codes(pos)
c = sync_client._cfg(pos); c['url'] = 'http://127.0.0.1:9'; sync_client._save(pos, c)
w = C[0]; pos.create_sale(o, [{'code': w}], 'زبون المحل', '')
S.request_group([w], 'زبون الموقع', '777111222', True, 'full', 'زبون', 'x.jpg')
c = sync_client._cfg(pos); c['url'] = url; sync_client._save(pos, c); n0 = len(notices()); outs = rounds(pos)
held = S.one("SELECT r.status FROM reservations r JOIN pieces p ON p.id=r.piece_id WHERE p.code=? ORDER BY r.created_at DESC", (w,))
check('5a the shop sale is recorded on the website, no conflict', srv_status(w) == 'sold' and live_srv(w) == 1 and not conflicts_seen(pos, outs), srv_status(w))
check('5b the website order is cancelled and the owner is told who to call', held['status'] == 'cancelled' and any('طلب من الموقع' in t for t in notices()[n0:]), (held, notices()[n0:]))

# 6 a confirmed website order (deposit paid); the shop sold it without deducting the deposit
d = C[1]; r = S.request_group([d], 'سعيد', '777333444', True, 'deposit', 'سعيد', 'y.jpg'); S.confirm_reservation(S_owner, r['number'])
c = sync_client._cfg(pos); c['url'] = 'http://127.0.0.1:9'; sync_client._save(pos, c)
pos.create_sale(o, [{'code': d}], 'سعيد', '')
c = sync_client._cfg(pos); c['url'] = url; sync_client._save(pos, c); n0 = len(notices()); outs = rounds(pos)
check('6 confirmed order sold in the shop without its deposit: recorded, owner told about the deposit, no conflict',
      srv_status(d) == 'sold' and any('عربون' in t for t in notices()[n0:]) and not conflicts_seen(pos, outs), notices()[n0:])

# 7 the manager's making discount below the floor, and an adjustment: the website keeps the shop's exact total
S.set_setting('min_making_gram', 2500); pos.set_setting('min_making_gram', 2500)
m = next(x for x in pos.list_pieces('available') if x['making_mode'] == 'gram' and x['code'] in C)
inv = pos.create_sale(o, [{'code': m['code'], 'making': 500}], 'خصم', '', -3000, 'خصم مدير'); outs = rounds(pos)
srv_inv = S.one("""SELECT i.total FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id JOIN pieces p ON p.id=ii.piece_id
                   WHERE p.code=? AND COALESCE(i.status,'ok')!='void'""", (m['code'],))
check('7 a discounted sale (approved in the shop) is recorded with the same total, no conflict', srv_inv and abs(srv_inv['total'] - inv['total']) < 2 and not conflicts_seen(pos, outs), (srv_inv, inv['total']))

# 8 the owner pressed «تسجيل بيع» on the website while the shop sold the same piece
x8 = next(x for x in C[3:] if srv_status(x) == 'available')
S.create_sale(S_owner, [{'code': x8}], 'من اللوحة', '')
c = sync_client._cfg(pos); c['url'] = 'http://127.0.0.1:9'; sync_client._save(pos, c)
pos.create_sale(o, [{'code': x8}], 'في المحل', '')
c = sync_client._cfg(pos); c['url'] = url; sync_client._save(pos, c); n0 = len(notices()); outs = rounds(pos)
check('8 sold on the website panel and in the shop: one sale kept, the owner told, the shop sees nothing',
      live_srv(x8) == 1 and any('انباعت في المحل' in t for t in notices()[n0:]) and not conflicts_seen(pos, outs), (live_srv(x8), notices()[n0:]))

# 9 a new computer (reinstall) with the same key: its sale numbers start from 1 again
pos2, o2 = new_pos(); C2 = [x for x in codes(pos2) if srv_status(x) == 'available']
pos2.create_sale(o2, [{'code': C2[0]}], 'جهاز جديد', ''); outs = rounds(pos2)
check('9 a reinstalled program (numbers from 1 again) still reaches the website, no conflict', srv_status(C2[0]) == 'sold' and not conflicts_seen(pos2, outs), srv_status(C2[0]))

# 10 the books agree
tot = lambda st, who=None: sum(r['total'] for r in st.q("SELECT total FROM invoices WHERE kind='sale' AND COALESCE(status,'ok')!='void'"))
check('10 nothing waiting, and not a single conflict was ever shown on either computer',
      sync_client.status(pos)['queued_sales'] == 0 and not sync_client._cfg(pos).get('conflicts') and not sync_client._cfg(pos2).get('conflicts'))
# 11 a computer that still holds old conflicts from before this update shows none
c = sync_client._cfg(pos); c['conflicts'] = [{'ref': 'old', 'codes': ['D000002'], 'error': 'القطعة D000002 غير متاحة للبيع (sold)'}]; sync_client._save(pos, c)
check('11 old conflicts saved before this update are not shown', not sync_client.status(pos)['conflicts'])
sync_client.run_once(pos)
check('11b ... and are cleared on the next round', not sync_client._cfg(pos).get('conflicts'))
srv.httpd.shutdown()
print(f'{sum(res)}/{len(res)} passed')
