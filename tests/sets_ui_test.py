"""Dec 2026, in the real program screen: «+ طقم جديد» (only what has a weight is made, chain and earrings required),
the set's window and the sets list, the cashier offering the rest of a set, the whole set by its number, lengthening /
shortening a piece in the cart, and the ink strength in the printing and label settings."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("go('pieces')"); await pg.wait_for_timeout(500)
        await pg.click("text=+ طقم جديد"); await pg.wait_for_timeout(300)
        await pg.fill('#as_ti', 'طقم الهلال')
        await pg.fill('[data-sw="حلق"]', '5.5'); await pg.fill('[data-sw="خاتم"]', '3')
        t = await pg.inner_text('#asSum')
        check('1 the window shows the total and what the base still lacks', '8.5' in t and 'ناقص: سلسلة' in t, t)
        await pg.click('#asSave'); await pg.wait_for_timeout(400)
        check('2 without the chain it is not saved', not s.q("SELECT 1 FROM pieces WHERE set_title='طقم الهلال'"))
        await pg.fill('[data-sw="سلسلة"]', '14'); await pg.fill('[data-st="سلسلة"]', 'سلسلة الهلال الطويلة')
        await pg.fill('#as_mv', '3000'); await pg.click("#as_or button:has-text('دبي')")
        await pg.click('#asSave'); await pg.wait_for_timeout(1200)
        rows = s.q("SELECT code, set_slot, title, set_code FROM pieces WHERE set_title='طقم الهلال' ORDER BY code")
        check('3 saved: three pieces, each its own code, the chain with its own name',
              len(rows) == 3 and {r["set_slot"] for r in rows} == {"سلسلة", "حلق", "خاتم"} and any(r["title"] == "سلسلة الهلال الطويلة" for r in rows), rows)
        txt = await pg.inner_text('#modal')
        check('4 the set\'s window opens with its pieces and «sell the set»', 'طقم الهلال' in txt and 'بيع الطقم' in txt and txt.count('متاحة') >= 3, txt[:300])
        await pg.evaluate("closeModal()")
        await pg.evaluate("loadPieces()"); await pg.wait_for_timeout(400)
        check('5 the pieces list tags them with the set', 'طقم طقم الهلال' in await pg.inner_text('#piecesT'))
        await pg.click("text=الأطقم"); await pg.wait_for_timeout(500)
        check('6 the sets list', 'طقم الهلال' in await pg.inner_text('#modal') and 'طقم' in await pg.inner_text('#modal'))
        await pg.evaluate("closeModal()")
        # the cashier: one piece of the set, then the rest offered
        chain = [r["code"] for r in rows if r["set_slot"] == "سلسلة"][0]
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(500)
        await pg.fill('#scan', chain); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(900)
        t = await pg.inner_text('#cart')
        check('7 a piece of a set: the cart offers the rest of it', 'أضف باقي الطقم' in t and 'حلق' in t, t[:300])
        await pg.click("text=أضف باقي الطقم"); await pg.wait_for_timeout(900)
        check('8 the rest added: the whole set in the cart', await pg.evaluate("CART.length") == 3)
        # shorten the chain by 2 g
        idx = await pg.evaluate("CART.findIndex(c=>c.code===%r)" % chain)
        await pg.evaluate("OPEN=%d;renderCart()" % idx); await pg.wait_for_timeout(200)
        before = await pg.evaluate("+$('ctotal').textContent.replace(/[^0-9]/g,'')")
        for _ in range(4):
            await pg.click('.ln.op .rz .stp button >> nth=0'); await pg.wait_for_timeout(120)
        c = await pg.evaluate("CART[%d]" % idx)
        after = await pg.evaluate("+$('ctotal').textContent.replace(/[^0-9]/g,'')")
        gp = s.gram_price(21, "sell")
        check('9 «−» four times = shortened 2 g: the line weighs 12 g and the total drops by 2 g of gold and making',
              c["rz"] == -2 and c["weight"] == 12 and before - after == round(2 * gp + 2 * 3000) and 'تقصير 2 جم' in await pg.inner_text('#cart'), (c, before, after))
        await pg.evaluate("setCust('أم سالم','',true)")
        await pg.evaluate("checkout()"); await pg.wait_for_timeout(1500)
        inv = s.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
        line = s.one("SELECT * FROM invoice_items WHERE invoice_id=? AND description LIKE '%تقصير%'", (inv["id"],))
        check('10 sold: the invoice has the chain at 12 g with «تقصير 2 جم», and the cut gold is the shop\'s',
              line and line["weight"] == 12 and line["resize"] == -2 and s.one("SELECT 1 FROM cuts WHERE invoice_id=?", (inv["id"],)), dict(line) if line else None)
        # a set by its number at the cashier
        st = s.create_set(s.one("SELECT id FROM users WHERE username='owner'")["id"], "طقم ثاني", [{"slot": "سلسلة", "weight": 9}, {"slot": "حلق", "weight": 3}])
        await pg.fill('#scan', st["code"]); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(1200)
        check('11 the set\'s number at the cashier adds all its pieces', await pg.evaluate("CART.length") == 2)
        await pg.evaluate("CART=[];renderCart()")
        # ink
        await pg.evaluate("openSettings('invoice')"); await pg.wait_for_timeout(500)
        await pg.click("button[title='أفتح']"); await pg.click("button[title='أفتح']"); await pg.wait_for_timeout(300)
        check('12 the printing ink: «−» twice = 20% lighter, shown and kept', await pg.inner_text('#ivInk') == 'أفتح 20٪' and (await pg.evaluate("invGet()"))['ink'] == -20)
        await pg.evaluate("openSettings('devices')"); await pg.wait_for_timeout(500)
        await pg.evaluate("lbInk(10)"); await pg.wait_for_timeout(200)
        check('13 the labels\' strength: «+» = 10% darker, kept', (await pg.evaluate("lbGet()")).get('ink') == 10 and 'أغمق 10' in await pg.inner_text('#lbInkV'))
        await pg.evaluate("aiRun({do:'adjust_print',params:{ink:10}})"); await pg.wait_for_timeout(200)
        check('14 the assistant\'s change adds to it (−20 + 10 = −10)', (await pg.evaluate("invGet()"))['ink'] == -10)
        check('15 no page errors', not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
