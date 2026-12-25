"""The backup page of the settings: the send button, what it says, and the warning in the top bar when no copy went for two days."""
import asyncio, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import shop_backup as B, sync_client
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store; c = sync_client._cfg(s); c.update(url="http://127.0.0.1:9", key="k", last_ok="x"); sync_client._save(s, c)
app._bak = W = B.Sender(app, post=lambda u, b: {"sent": True})
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.click('#nav a[data-v=set]'); await pg.wait_for_timeout(600); await pg.evaluate("showPane('backup')"); await pg.wait_for_timeout(300)
        t = await pg.inner_text('#bkSt'); check('1 nothing sent yet', 'ما وصلت' in t, t)
        await pg.click('#bkSend'); await pg.wait_for_timeout(300); check('2 the button asks for a copy', B.status(s)["wait"] and W._ev.is_set())
        W.round(); await pg.evaluate("backupSt()"); await pg.wait_for_timeout(300)
        t = await pg.inner_text('#bkSt'); check('3 then it shows when the last one arrived', 'آخر نسخة' in t and 'جاري' not in t, t)
        await pg.evaluate("syncChip()"); await pg.wait_for_timeout(300); check('4 no warning in the top bar', 'متأخرة' not in await pg.inner_text('#syncChip'))
        real = B.status; B.status = lambda s: dict(real(s), late=True)
        await pg.evaluate("syncChip()"); await pg.wait_for_timeout(300); check('5 late: the top bar says so', 'متأخرة' in await pg.inner_text('#syncChip')); B.status = real
        check('6 no script errors', not errs, errs[:3]); await b.close()
asyncio.run(m())
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
