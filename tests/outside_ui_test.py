"""Dec 2026: «من محل آخر» in the cashier (gold brought from another shop: name, weight, the whole amount; a normal invoice,
money kept out of this shop's figures), and statements/vouchers printed on the invoice printer, never the label printer."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
SHOTS = os.environ.get("SHOTS", "")


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("localStorage.setItem('theme','light');applyTheme&&applyTheme()")
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(900)
        check('1 the cashier has «من محل آخر» beside «بيع بالوزن»', await pg.is_visible('#oChip') and 'من محل آخر' in await pg.inner_text('#oChip'))
        await pg.click('#oChip'); await pg.wait_for_timeout(300)
        t = await pg.inner_text('#modal')
        check('2 its window asks the name, the weight and the whole amount', all(x in t for x in ('اسم القطعة', 'الوزن', 'المبلغ كامل')), t)
        H.CALLS.clear()
        await pg.click('#oMic'); await pg.wait_for_timeout(400)
        vs = [a for m_, a in H.CALLS if m_ == 'voice_start']
        check('2b the piece name has a microphone (the same dictation as the piece and customer names)', await pg.is_visible('#oMic') and vs and vs[-1] == [False, 'piece'], vs)
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(200)
        check('3 nothing is added without a name', await pg.evaluate("CART.length") == 0)
        if SHOTS:
            await pg.fill('#oN', 'خاتم'); await pg.fill('#oW', '4.25'); await pg.fill('#oA', '310000')
            await pg.screenshot(path=os.path.join(SHOTS, "outside_modal_day.png"))
        await pg.fill('#oN', 'خاتم'); await pg.fill('#oW', '4.25'); await pg.fill('#oA', '310000')
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(300)
        check('4 added to the invoice at exactly the typed amount', await pg.evaluate("CART.length") == 1 and await pg.evaluate("lineParts(CART[0]).total") == 310000,
              await pg.evaluate("CART.map(c=>lineParts(c))"))
        txt = await pg.inner_text('#cart')
        check('5 the line shows the name and that its money is not the shop\'s', 'خاتم' in txt and 'من محل آخر' in txt, txt)
        await pg.click('#cart .ln .t'); await pg.wait_for_timeout(200)
        check('6 its line has no making box to change (the amount is as typed)', await pg.evaluate("!document.querySelector('#cart .ln .mk')"))
        code = await pg.evaluate("PIECES[0].code")
        await pg.evaluate(f"addCode('{code}')"); await pg.wait_for_timeout(500)
        check('7 the summary says how much of it is for the other shop', 'منها لمحل آخر' in await pg.inner_text('#csum') and '310,000' in await pg.inner_text('#csum'))
        if SHOTS:
            await pg.screenshot(path=os.path.join(SHOTS, "outside_cart_day.png"))
            await pg.evaluate("localStorage.setItem('theme','dark');applyTheme()"); await pg.wait_for_timeout(300)
            await pg.screenshot(path=os.path.join(SHOTS, "outside_cart_dark.png"))
            await pg.evaluate("localStorage.setItem('theme','light');applyTheme()")
        await pg.evaluate("setCust('سالم محمد','',true)"); await pg.evaluate("PAY='cash'")
        await pg.evaluate("window.print=()=>{}")
        await pg.evaluate("checkout()"); await pg.wait_for_timeout(1500)
        inv = s.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC, rowid DESC LIMIT 1")
        items = s.q("SELECT description, outside, line_total FROM invoice_items WHERE invoice_id=?", (inv["id"],))
        check('8 the sale goes through: one invoice with our piece and «خاتم» at 310,000', inv and round(inv["outside"]) == 310000
              and any(i["description"] == 'خاتم' and i["outside"] == 1 and round(i["line_total"]) == 310000 for i in items), (inv and dict(inv), items))
        # statements and vouchers: the invoice printer from the settings
        await pg.evaluate("localStorage.setItem('gm_label',JSON.stringify(Object.assign(lbGet(),{doc:'EPSON L1250 Series'})));PRINT_SIZE='a5'")
        await pg.evaluate("window._lastInv=null;$('print').innerHTML=stmtHTML({name:'سالم',phone:'777123456',lines:[],owed:0,shop:{}})")
        H.CALLS.clear()
        await pg.evaluate("doPrint()"); await pg.wait_for_timeout(400)
        ps = [a for m_, a in H.CALLS if m_ == 'print_silent']
        check('9 a statement/voucher page goes to the invoice printer from the settings', ps and ps[-1][3] == 'EPSON L1250 Series', ps)
        await pg.evaluate("closeModal();setMode('weight')"); await pg.wait_for_timeout(300)
        H.CALLS.clear()
        await pg.click('#wMic'); await pg.wait_for_timeout(400)
        vs = [a for m_, a in H.CALLS if m_ == 'voice_start']
        check('9b «بيع بالوزن» has a microphone for the short description too', vs and vs[-1] == [False, 'piece'], vs)
        if SHOTS:
            await pg.screenshot(path=os.path.join(SHOTS, "weight_mic_day.png"))
        check('10 no page errors', not errs, errs)
        await b.close()

asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
