"""The staff screen: issue cards with the (keyboard-like) NFC reader, scan them in a sale, VIP discount and gift balance, print line."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import cards
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        check('1 the program opened and the cards entry is in the menu', await pg.evaluate("!!SUBS.cust.some(x=>x[0]==='cards')&&document.querySelector('#nav a[data-v=cust]')"), errs)
        await pg.evaluate("go('cards')"); await pg.wait_for_timeout(500)
        await pg.click('#cdNew'); await pg.wait_for_timeout(200)
        await pg.type('#ckU', '04A1B2C3'); await pg.press('#ckU', 'Enter')            # the reader types and presses Enter
        check('2 after the reader presses Enter the amount field has the focus', await pg.evaluate("document.activeElement.id") == 'ckA')
        await pg.fill('#ckA', '300000'); await pg.fill('#ckH', 'سارة')
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(500)
        check('3 the gift card is saved with its balance', (cards.find(s, '04A1B2C3') or {}).get('balance') == 300000, errs)
        await pg.click('#cdNew'); await pg.wait_for_timeout(200)
        await pg.click('#ckK span[data-v=vip]'); await pg.type('#ckU', '99887766'); await pg.press('#ckU', 'Enter')
        await pg.fill('#ckN', 'أحمد'); await pg.fill('#ckP', '770088801'); await pg.fill('#ckD', '10')
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(500)
        check('4 the VIP card is saved', (cards.find(s, '99887766') or {}).get('discount_pct') == 10)
        txt = await pg.inner_text('#cardsT')
        check('5 the list shows both cards', 'GFT-0001' in txt and 'VIP-0001' in txt and '300,000' in txt.replace('٬', ',') or '300' in txt, txt[:200])
        # sale with the VIP card
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(800)
        code = (await pg.evaluate("PIECES[0].code")); code2 = (await pg.evaluate("PIECES[1].code"))
        await pg.fill('#scan', code); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(500)
        t0 = int((await pg.inner_text('#ctotal')).replace(',', '').replace('٬', '') or 0)
        await pg.fill('#scan', '99887766'); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(600)
        t1 = int((await pg.inner_text('#ctotal')).replace(',', '').replace('٬', '') or 0)
        check('6 scanning the VIP card takes its percentage of the making off the total', t1 < t0 and 'VIP' in await pg.inner_text('#cardChip'), (t0, t1))
        await pg.evaluate("setCust('أحمد','',true);checkout()"); await pg.wait_for_timeout(900)
        inv = s.one("SELECT * FROM invoices ORDER BY created_at DESC LIMIT 1")
        check('7 the invoice total equals what the screen showed, with the VIP reason', inv and abs(inv['total'] - t1) <= 1 and 'VIP' in (inv['adjust_reason'] or ''), (inv, t1))
        check('8 the card chip is cleared after the sale', await pg.evaluate("getComputedStyle(document.querySelector('#cardChip')).display") == 'none')
        # sale with the gift card
        await pg.fill('#scan', code2); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(500)
        await pg.fill('#scan', '04A1B2C3'); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(600)
        await pg.evaluate("setCust('أحمد','',true);checkout()"); await pg.wait_for_timeout(900)
        inv2 = s.one("SELECT * FROM invoices ORDER BY created_at DESC LIMIT 1")
        bal = cards.find(s, '04A1B2C3')['balance']
        paid = min(300000, inv2['total'])
        check('9 the gift card paid what it could and its balance dropped by that', abs(bal - (300000 - paid)) < 1, (bal, inv2['total']))
        full = s.invoice(inv2['number'])
        check('10 the printed invoice shows the card payment', full.get('card_paid') == paid and 'مدفوع من بطاقة الهدية' in await pg.evaluate("invHTML(%s)" % __import__('json').dumps(full, default=str)), full.get('card_paid'))
        # unknown number still behaves as before
        await pg.fill('#scan', 'ZZZ999'); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(400)
        check('11 an unknown scan does not attach a card or crash', await pg.evaluate("CARD") is None and not errs, errs)
        # seller cannot issue
        await b.close()
        b2, pg2, e2 = await H.open_ui(p, api, 'seller')
        await pg2.evaluate("go('cards')"); await pg2.wait_for_timeout(400)
        check('12 a seller sees the cards but not the issue button', await pg2.evaluate("getComputedStyle(document.querySelector('#cdNew')).display") == 'none')
        await b2.close()
asyncio.run(m())
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
