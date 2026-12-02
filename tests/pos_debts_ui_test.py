"""The staff screen: a credit sale, the customer's account, paying it down, vouchers, and the paper chosen in Settings (A4 / thermal 80 mm)."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import ledger
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
num = lambda t: int(''.join(ch for ch in t if ch.isdigit()) or 0)
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(700)
        code = await pg.evaluate("PIECES[0].code")
        await pg.fill('#scan', code); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(400)
        await pg.evaluate("setCust('علي','771234567')")
        total = num(await pg.inner_text('#ctotal'))
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(300)
        check('1 the pay window has a credit button', await pg.evaluate("!!document.querySelector('#creditBtn')"))
        await pg.click('#creditBtn'); await pg.wait_for_timeout(300)
        await pg.fill('#crP', '100000'); await pg.wait_for_timeout(200)
        check('2 the remaining debt is shown live', num(await pg.inner_text('#crR')) == total - 100000, (await pg.inner_text('#crR'), total))
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(1200)
        check('3 the debt is recorded for that customer', abs(ledger.owed(s, '771234567') - (total - 100000)) < 1, ledger.owed(s, '771234567'))
        txt = await pg.inner_text('#modal')
        check('4 the invoice window offers the debt voucher button and shows the remaining', 'سند الدين' in txt, txt[:200])
        await pg.evaluate("closeModal()")
        await pg.click('#nav a[data-v=cust]'); await pg.wait_for_timeout(600)
        t = await pg.inner_text('#custT')
        check('5 the customers list shows what he owes', 'عليه' in t and f"{total-100000:,}" in t.replace('٬', ','), t[:300])
        await pg.evaluate("custAcct('771234567')"); await pg.wait_for_timeout(500)
        await pg.fill('#acA', '50000'); await pg.click("text=سداد وطباعة سند القبض"); await pg.wait_for_timeout(900)
        check('6 paying creates a receipt voucher and lowers the debt', abs(ledger.owed(s, '771234567') - (total - 150000)) < 1 and s.one("SELECT 1 FROM vouchers WHERE number='RC-00001'"), ledger.owed(s, '771234567'))
        check('7 the receipt voucher is shown ready to print (A4 layout by default)', 'سند قبض' in await pg.inner_text('#print') and await pg.evaluate("!!document.querySelector('#print .inv.a4')"))
        # thermal 80 mm chosen in settings
        await pg.evaluate("closeModal()")
        await pg.click('#nav a[data-v=set]'); await pg.wait_for_timeout(600)
        await pg.evaluate("showPane('invoice')"); await pg.wait_for_timeout(200)
        await pg.select_option('#stPaper', 'th80'); await pg.wait_for_timeout(200)
        check('8 the paper choice lives in Settings (no paper box at print time)', await pg.evaluate("PRINT_SIZE") == 'th80')
        await pg.evaluate("printVoucher('RC-00001')"); await pg.wait_for_timeout(500)
        w = await pg.evaluate("document.querySelector('#modal .invprev .inv.th').getBoundingClientRect().width")
        check('9 the thermal receipt voucher is 72 mm wide (about 272 px)', 265 <= w <= 280, w)
        inv = s.one("SELECT number FROM invoices ORDER BY created_at DESC LIMIT 1")["number"]
        full = api.invoice(inv)["data"]
        await pg.evaluate("printInvoice(%s)" % __import__('json').dumps(full, default=str)); await pg.wait_for_timeout(500)
        h = await pg.inner_text('#print')
        check('10 the thermal invoice lists the piece, total, and the debt still owed', full['items'][0]['description'] in h and 'المتبقي دين عليه' in h and await pg.evaluate("!document.querySelector('#psz')"), h[:200])
        await pg.evaluate("doPrint()"); await pg.wait_for_timeout(300)
        css = await pg.evaluate("document.getElementById('pgcss').textContent")
        check('11 the printing page size is the 80 mm roll with the content height', 'size:80mm' in css.replace(' ', '') or 'size: 80mm' in css, css)
        await pg.select_option('#stPaper', 'a4'); await pg.evaluate("doPrint()"); await pg.wait_for_timeout(200)
        check('12 back to A4 gives an A4 page', 'A4' in await pg.evaluate("document.getElementById('pgcss').textContent"))
        await pg.evaluate("custAcct('771234567')"); await pg.wait_for_timeout(400)
        await pg.evaluate("$('print').innerHTML=stmtHTML(window._acct)")
        check('13 the account statement prints with its balance', 'كشف حساب' in await pg.inner_text('#print') and f"{total-150000:,}" in (await pg.inner_text('#print')).replace('٬', ','))
        check('14 no script errors in the whole run', not errs, errs[:3])
        await b.close()
asyncio.run(m())
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
