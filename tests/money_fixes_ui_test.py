"""The screens of the Dec 2026 money fixes: the credit window takes the gift card off first; a supplier's return comes off the gold."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import cards, ledger, ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
cards.issue(s, own, {"kind": "gift", "uid": "04AABBCC", "amount": 300000, "holder_name": "x"})
sid = ops.save_supplier(s, own, {"name": "مورد الذهب"}); ops.supplier_tx(s, own, {"supplier_id": sid, "kind": "buyg", "grams": 100, "amount": 0})
code = next(p["code"] for p in s.list_pieces("available") if p["weight"] >= 7)
num = lambda t: int(''.join(ch for ch in t if ch.isdigit()) or 0)
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(700)
        for v in (code, '04AABBCC'):
            await pg.fill('#scan', v); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(600)
        await pg.evaluate("setCust('علي','771234567')"); total = num(await pg.inner_text('#ctotal'))
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(300); await pg.click('#creditBtn'); await pg.wait_for_timeout(300)
        check('1 the window shows the card, and the debt without it', '300' in await pg.inner_text('#modal') and num(await pg.inner_text('#crR')) == total - 300000, (total, await pg.inner_text('#modal')))
        await pg.fill('#crP', '50000'); await pg.wait_for_timeout(150); left = num(await pg.inner_text('#crR'))
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(1200)
        check('2 what was shown is what was written', left == total - 350000 == ledger.owed(s, '771234567'), (left, total, ledger.owed(s, '771234567')))
        await pg.evaluate("closeModal();loadSuppliers()"); await pg.wait_for_timeout(500)
        await pg.evaluate("supTx('return')"); await pg.wait_for_timeout(200)
        check('3 a supplier we owe gold: the return is off the gold by itself', await pg.evaluate("_stx") == 'returng' and 'من الذهب' in await pg.inner_text('#stS button.on'))
        await pg.fill('#stG', '30'); await pg.evaluate("supTxSave()"); await pg.wait_for_timeout(700)
        check('4 100 - 30 = 70 g', ops.supplier_balance(s, sid)["due_g"] == 70, ops.supplier_balance(s, sid))
        await pg.evaluate("supTx('buy')"); check('5 the other movements open as before', await pg.evaluate("_stx") == 'buy')
        check('6 no script errors', not errs, errs[:3]); await b.close()
asyncio.run(m())
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
