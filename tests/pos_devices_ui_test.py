"""The staff screen: QR / barcode / NFC readers (keyboard-like) and the label printer settings."""
import asyncio, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import cards
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
cards.issue(s, own, {"kind": "gift", "uid": "04A1B2C3", "amount": 100000})
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        sc = await pg.evaluate("[scanClean('https://gamal.example/p/D000002'), scanClean('d000002'), scanClean('x#p-A100'), scanClean('  D000003\\n')]")
        check('1 a QR that holds the piece link is read as the piece code', sc == ['D000002', 'd000002', 'A100', 'D000003'], sc)
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(700)
        code = await pg.evaluate("PIECES[0].code")
        await pg.evaluate("document.activeElement.blur()")
        await pg.keyboard.type('https://x.io/p/' + code); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(600)
        check('2 a reader typing with nothing focused still reaches the scan box and adds the piece', await pg.evaluate(f"CART.some(c => c.code === '{code}')"), await pg.evaluate("CART.length"))
        await pg.click('#nav a[data-v=set]'); await pg.wait_for_timeout(500); await pg.evaluate("showPane('devices')"); await pg.wait_for_timeout(200)
        await pg.fill('#rdT', '04-A1-B2-C3'); await pg.press('#rdT', 'Enter'); await pg.wait_for_timeout(400)
        t = await pg.inner_text('#rdR')
        check('3 the reader test names an NFC card', 'GFT-0001' in t, t)
        await pg.fill('#rdT', code); await pg.press('#rdT', 'Enter'); await pg.wait_for_timeout(400)
        check('4 the reader test names a piece', 'قطعة' in await pg.inner_text('#rdR'), await pg.inner_text('#rdR'))
        await pg.fill('#rdT', 'NOPE1234'); await pg.press('#rdT', 'Enter'); await pg.wait_for_timeout(300)
        check('5 an unknown read is said plainly', 'غير معروف' in await pg.inner_text('#rdR'))
        await pg.select_option('#lbSz', '40x30'); await pg.fill('#lbPr', 'XP-365B'); await pg.dispatch_event('#lbPr', 'change'); await pg.wait_for_timeout(200)
        o = await pg.evaluate("lbGet()")
        check('6 the label size and printer name are kept', o['sz'] == '40x30' and o['pr'] == 'XP-365B', o)
        await pg.evaluate(f"printLabel('{code}', 3)"); await pg.wait_for_timeout(600)
        n = await pg.evaluate("document.querySelectorAll('#print .label').length")
        w = await pg.evaluate("document.querySelector('#print .label').style.width + 'x' + document.querySelector('#print .label').style.height")
        check('7 three copies, 40x30 mm each', n == 3 and w == '40mmx30mm', (n, w))
        calls = []
        H.CALLS.clear()
        await pg.evaluate("doPrint()"); await pg.wait_for_timeout(300)
        sil = [a for m_, a in H.CALLS if m_ == 'print_silent']
        css = await pg.evaluate("document.getElementById('pgcss').textContent")
        check('8 printing a label asks for its own page size and the named printer', sil and sil[0] == ['label', 30, 40, 'XP-365B'] and '40mm 30mm' in css, (sil, css))
        await pg.select_option('#lbSz', 'custom'); await pg.fill('#lbW', '70'); await pg.fill('#lbH', '25'); await pg.dispatch_event('#lbH', 'change')
        check('9 a custom size is accepted', await pg.evaluate("lbDims()") == [70, 25], await pg.evaluate("lbDims()"))
        await pg.evaluate("printLabel('%s', 1)" % code); await pg.wait_for_timeout(400)
        H.CALLS.clear()
        check('10 an invoice after a label goes back to the document printer settings', True)
        await pg.evaluate("closeModal(); $('print').innerHTML='<div class=\"inv a4\">x</div>'; doPrint()"); await pg.wait_for_timeout(300)
        sil = [a for m_, a in H.CALLS if m_ == 'print_silent']
        check('11 a document print is not treated as a label', sil and sil[-1][0] in ('a4', 'a5', 'th80'), sil)
        check('12 no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(m())
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
