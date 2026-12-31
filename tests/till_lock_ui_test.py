"""Dec 2026: the cashier opens only with the branch's shift open, closes from the start of a stocktake until the shift is
closed, every invoice needs the customer's name, a barcode scan lands in the invoice wherever the focus is, and the
microphone for the name answers plainly when the program is not linked."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(shift=False); s = app.store
owner = s.one("SELECT id FROM users WHERE username='owner'")["id"]


async def m():
    async with async_playwright() as p:
        old = ops.stocktake_start(s, owner, None)          # a count left open from before any shift
        s.db.execute("UPDATE stocktakes SET started_at='2026-01-05 10:00:00' WHERE id=?", (old['id'],)); s.db.commit()      # forgotten for days
        b, pg, errs = await H.open_ui(p, api)
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(900)
        txt = await pg.inner_text('#tlock-sale')
        check('1 no shift: the cashier is covered with «البيع والشراء مقفولين» and a box to open the shift',
              await pg.evaluate("$('tlock-sale').classList.contains('on')") and 'مقفولين' in txt and await pg.evaluate("!!$('tlC-sale')"), txt)
        code = await pg.evaluate("PIECES[0].code")
        r = api.create_sale({"items": [{"code": code}], "customer_name": "سالم"})
        check('2 and the program itself refuses a sale without a shift (not only the screen)', not r["ok"] and 'الوردية' in r["error"], r)
        r = api.create_purchase({"items": [{"type": "كسر", "karat": 21, "weight": 2, "as_scrap": True}], "customer_name": "سالم"})
        check('3 a purchase too', not r["ok"] and 'الوردية' in r["error"], r)
        await pg.fill('#tlC-sale', '50000'); await pg.click('#tlock-sale .btn.gold'); await pg.wait_for_timeout(900)
        check('3b a count forgotten since another day: named by its date, and only the manager\'s word opens over it',
              await pg.evaluate("!!$('shPw')") and '2026-01-05' in await pg.inner_text('body') and not ops.current_shift(s, owner))
        await pg.fill('#shPw', '123456'); await pg.click('#shPwOk'); await pg.wait_for_timeout(900)
        sh = ops.current_shift(s, owner)
        check('4 opening it from the cashier: the cover goes, the shift has the drawer amount',
              not await pg.evaluate("$('tlock-sale').classList.contains('on')") and sh and sh["opening_cash"] == 50000, sh)
        check('4b an old stocktake left open from before the shift does not lock the cashier', api.till_lock()["data"] == "", api.till_lock())
        ops.stocktake_close(s, owner, old["id"])
        cash = s.one("SELECT id FROM users WHERE role='cashier' LIMIT 1")
        if cash:
            check('5 one shift for the branch: another employee sees the same open shift', (ops.current_shift(s, cash["id"]) or {}).get("id") == sh["id"])
        # the scanner with nothing focused
        await pg.mouse.click(700, 20); await pg.evaluate("document.activeElement.blur()")
        await pg.keyboard.type(code, delay=8); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(600)
        check('6 a scan with the focus outside the scan box still lands in the invoice', await pg.evaluate("CART.length") == 1 and await pg.evaluate("CART[0].code") == code,
              await pg.evaluate("CART.map(c=>c.code)"))
        code2 = await pg.evaluate("PIECES.find(p=>!CART.some(c=>c.code===p.code)).code")
        await pg.evaluate("document.activeElement.blur()")
        await pg.keyboard.type(code2, delay=150); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(500)
        check('7 typing a code by hand with nothing focused goes to the scan box too', await pg.evaluate("CART.length") == 2)
        await pg.evaluate("OPEN=0;renderCart()"); await pg.wait_for_timeout(200)
        mk0 = await pg.evaluate("CART[0].mv")
        await pg.evaluate("document.querySelector('#cart .mk input').focus()")
        code3 = await pg.evaluate("PIECES.find(p=>!CART.some(c=>c.code===p.code)).code")
        await pg.keyboard.type(code3, delay=8); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(700)
        check('8 a scan while typing in another field (the making charge): the piece is added and the field keeps its value',
              await pg.evaluate("CART.length") == 3 and await pg.evaluate("CART[0].mv") == mk0, (await pg.evaluate("CART.map(c=>c.code)"), mk0, await pg.evaluate("CART[0].mv")))
        # the name
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(500)
        t = await pg.inner_text('#modal')
        check('9 paying without a name asks for the name first (with the microphone)', 'مطلوب' in t and await pg.evaluate("!!document.querySelector('#modal .micb')"), t[:120])
        await pg.evaluate("setCust('  ','')"); await pg.wait_for_timeout(200)
        check('10 an empty name is refused', await pg.evaluate("$('mbg').style.display==='flex'") and await pg.evaluate("$('cn').value") == '')
        await pg.fill('#pcN', 'محمد علي'); await pg.press('#pcN', 'Enter'); await pg.wait_for_timeout(300)
        await pg.click("text=متابعة بدون تسجيل"); await pg.wait_for_timeout(500)
        check('11 with the name the payment window follows by itself', (await pg.inner_text('#modal')).startswith('الدفع'))
        await pg.keyboard.press('Enter'); await pg.wait_for_timeout(1200)
        inv = s.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
        check('12 the invoice is made with the name', inv and inv["customer_name"] == 'محمد علي', inv)
        r = api.create_sale({"items": [{"code": await pg.evaluate("PIECES.find(p=>p.status==='available'&&!['%s','%s'].includes(p.code)).code" % (code, code2))}], "customer_name": " "})
        check('13 the program refuses a nameless invoice', not r["ok"] and 'اسم العميل' in r["error"], r)
        # the microphone, not linked
        r = api.voice_start()
        check('14 the microphone says plainly when the program is not linked', not r["ok"] and 'مربوط' in r["error"], r)
        # stocktake
        await pg.evaluate("closeModal()")
        st = ops.stocktake_start(s, owner, None)
        await pg.evaluate("tillCheck()"); await pg.wait_for_timeout(400)
        check('15 a stocktake started: the cashier closes («الجرد شغّال»)', 'الجرد شغّال' in await pg.inner_text('#tlock-sale'))
        ops.stocktake_close(s, owner, st["id"])
        r = api.create_sale({"items": [{"code": code}], "customer_name": "سالم"})
        check('16 the stocktake finished: still closed until the shift is closed', not r["ok"] and 'انتهى الجرد' in r["error"], r)
        r = api.void_invoice(inv["number"], "تجربة")
        check('17 a void is closed too', not r["ok"], r)
        await pg.click('#nav a[data-v=buy]'); await pg.wait_for_timeout(600)
        check('18 the purchase screen is covered too', await pg.evaluate("$('tlock-buy').classList.contains('on')"))
        ops.close_shift(s, owner, 0, "")
        await pg.evaluate("tillCheck()"); await pg.wait_for_timeout(300)
        check('19 the shift closed: a new shift is needed to sell again', 'افتح الوردية' in await pg.inner_text('#tlock-buy'))
        ops.open_shift(s, owner, 0)
        await pg.evaluate("tillCheck()"); await pg.wait_for_timeout(300)
        check('20 a new shift after the stocktake: open again (the old stocktake belongs to the closed shift)',
              not await pg.evaluate("$('tlock-buy').classList.contains('on')") and api.till_lock()["data"] == "")
        check('21 no page errors', not errs, errs)
        await b.close()

asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
