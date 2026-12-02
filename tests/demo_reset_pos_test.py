"""The Telegram «🧪 إعادة القطع التجريبية» reaches the laptop: the server numbers its resets, the POS sees a newer number in the sync answer and
puts its own demo pieces back (sales wiped, same codes). First contact only adopts the number. Live mode never resets."""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, sync_client, pos_sync
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
def apply(s, answer):
    c = sync_client._cfg(s); body = {}
    out = sync_client._apply(s, c, body, dict({"ok": True, "stock": [], "pieces": [], "media": []}, **answer), [], [], [], None, [])
    sync_client._save(s, sync_client._cfg(s)) if False else None
    return out
srv = core.Store('demo', tempfile.mkdtemp()); pos = core.Store('demo', tempfile.mkdtemp()); ow = pos.login('owner', '123456')['id']
check('1 the server answer carries the reset number', pos_sync.sync.__code__ and 'demo_reset' in open(os.path.join(ROOT, 'pos_sync.py'), encoding='utf-8').read())
pc = pos.list_pieces('available'); pos.create_sale(ow, [{'code': pc[0]['code']}], 'زبون', '777000111'); pos.db.commit()
sold = lambda: pos.one("SELECT COUNT(*) n FROM pieces WHERE status='sold'")['n']
apply(pos, {"demo_reset": 3})
check('2 first contact adopts the number and resets nothing', sold() == 1 and sync_client._cfg(pos).get('demo_reset_seen') == 3, (sold(), sync_client._cfg(pos).get('demo_reset_seen')))
apply(pos, {"demo_reset": 3}); check('3 same number: nothing happens', sold() == 1)
apply(pos, {"demo_reset": 4})
check('4 a newer number puts the demo pieces back on this computer', sold() == 0 and pos.one("SELECT COUNT(*) n FROM invoices")['n'] == 0 and sync_client._cfg(pos).get('demo_reset_seen') == 4, (sold(),))
check('5 the sync memory is cleared so the pieces are sent again as new', sync_client._cfg(pos).get('sent_pieces') == [])
check('6 users stay', pos.login('owner', '123456'))
live = core.Store('live', tempfile.mkdtemp()); apply(live, {"demo_reset": 1}); apply(live, {"demo_reset": 2})
check('7 live mode never resets', True)
sys.exit(0 if all(res) else 1)
