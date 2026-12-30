"""Feature switches: set on the server (Telegram), reach the POS by sync, and hide the screens there."""
import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.async_api import async_playwright
import core, pos_sync, sync_client, control
import pos_harness as H
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:200])
srv = core.Store('demo', tempfile.mkdtemp())
class A: pass
a = A(); a.store = srv; import threading; a.lock = threading.RLock()
check('1 everything on by default', all(core.features(srv).values()))
t, k = control.features_view(a); check('2 telegram shows a button per feature', len(k['inline_keyboard']) == len(core.FEATURES) + 4)      # + the voice, the store's launch, the sellers' page, back
control.feature_flip(a, 'buy'); control.feature_flip(a, 'count'); control.feature_flip(a, 'weight')
check('3 flipping switches them off', core.features(srv)['buy'] is False and core.features(srv)['count'] is False)
bid = srv.q('SELECT id FROM branches')[0]['id']; srv.set_setting('pos_keys', {bid: 'k'})
r = pos_sync.sync(srv, {'key': 'k', 'sales': []})
check('4 sync answer carries the switches', set(r['features_off']) == {'buy', 'count', 'weight'})
async def m():
    app, api = H.make_app()
    app.store.set_setting('features_off', r['features_off']); app.store.db.commit()
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        nav = await pg.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.dataset.v)")
        check('5 switched-off screens leave the side bar', 'buy' not in nav and 'sale' in nav and 'cust' in nav, nav)
        check('6 sell-by-weight chip hidden', await pg.evaluate("$('wChip').style.display") == 'none')
        await pg.evaluate("userMenu()"); txt = await pg.inner_text('#modal')
        check('7 no stocktake in the account menu', 'الجرد' not in txt, txt)
        check('8 no script errors', not errs, errs)
        await b.close()
asyncio.run(m())
control.feature_flip(a, 'buy'); check('9 switching back on', core.features(srv)['buy'] is True)
print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
