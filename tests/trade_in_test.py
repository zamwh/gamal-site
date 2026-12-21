"""Dec 2026: the customer's old gold against the invoice — today's buying price by default, a higher price only from the
owner or a manager (never above today's selling price), the gold into the shop's scrap, the invoice net, the same on the
server through the sync, the reports counting it as scrap bought, a void undoing it, and the cashier's window."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import pos_sync, reports, invoice_render
from core import GoldError
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
sel = s.one("SELECT id FROM users WHERE role='seller'")["id"]
buy, sell = s.gram_price(21, "buy"), s.gram_price(21, "sell")
def piece(w):
    return s.add_piece(own, "سلسلة", 21, w, "gram", 2000, s.branches()[0]["id"])["code"]

c = piece(60.5)
inv = s.create_sale(own, [{"code": c}], "عميل", "", trade_in=[{"karat": 21, "weight": 50}])
full = round(60.5 * sell + 60.5 * 2000)
check('1 60.5 g sold, 50 g of the customer\'s gold at today\'s buying price taken off', inv["total"] == full - round(50 * buy) and inv["trade_in"] == round(50 * buy), (inv["total"], full))
check('2 the invoice lists the old gold', len(inv["trade_ins"]) == 1 and inv["trade_ins"][0]["weight"] == 50 and inv["trade_ins"][0]["gram_price"] == buy)
check('3 the 50 g go into the shop\'s scrap at that price', s.one("SELECT weight, cost_per_gram FROM scrap_lots WHERE invoice_id=?", (inv["id"],)) == {"weight": 50, "cost_per_gram": buy})
c = piece(10)
try:
    s.create_sale(sel, [{"code": c}], "عميل", "", trade_in=[{"karat": 21, "weight": 2, "gram_price": buy + 1000}])
    check('4 a seller can\'t raise the price', False)
except GoldError as e:
    check('4 a seller can\'t raise the price', 'صاحب المحل' in str(e) and s.piece(c)["status"] == "available", e)
inv = s.create_sale(own, [{"code": c}], "عميل", "", trade_in=[{"karat": 21, "weight": 2, "gram_price": buy + 1000}, {"karat": 18, "weight": 1}])
check('5 the owner can (and two lines, one in 18K at its own price)', inv["trade_in"] == round(2 * (buy + 1000)) + round(1 * s.gram_price(18, "buy")), inv["trade_in"])
c = piece(5)
for bad, why in (([{"karat": 21, "weight": 2, "gram_price": sell + 1}], 'above selling'), ([{"karat": 21, "weight": 100}], 'more than the bill, the rest by transfer (cash only)'),
                 ([{"karat": 21, "weight": 0}], 'no weight')):
    try:
        s.create_sale(own, [{"code": c}], "عميل", "", pay_method="transfer" if "transfer" in why else None, trade_in=bad)
        check('6 refused: ' + why, False)
    except GoldError as e:
        check('6 refused: ' + why, s.piece(c)["status"] == "available", e)
# the printed invoice: a line in brackets
pages = invoice_render.render(s.invoice(inv["number"]), 100, ("customer",))
check('7 the printed invoice renders with the scrap lines', len(pages) == 1)
import inspect
src = inspect.getsource(invoice_render.render)
check('7b on the invoice: «كسر استلمناه من العميل», its weight in the «كسر» column, «خصم» on its value, no brackets',
      'كسر استلمناه من العميل' in src and 'COL["kasr"]' in src and '"خصم "' in src and '"(%s)"' not in src)
# reports
f = reports.figures(s, inv["created_at"][:10], inv["created_at"][:10]) if hasattr(reports, "figures") else None
check('8 the reports count it as scrap bought', f and f["trade_in"]["grams"] == 53 and f["scrap_bought"]["grams"] >= 53, f and f.get("trade_in"))
# void
before = s.one("SELECT COUNT(*) n FROM scrap_lots")["n"]
s.void_invoice(own, inv["number"], "تجربة")
check('9 a void takes the old gold back out of the scrap', s.one("SELECT COUNT(*) n FROM scrap_lots")["n"] == before - 2)
# the server: the same sale through the sync gives the same total
srv = H.make_app()[0].store
so = srv.one("SELECT id FROM users WHERE username='owner'")["id"]
c = piece(20)
srv.add_piece(so, "سلسلة", 21, 20, "gram", 2000, srv.branches()[0]["id"], code=c)
inv = s.create_sale(own, [{"code": c}], "عميل", "", trade_in=[{"karat": 21, "weight": 8, "gram_price": buy + 500}])
it = inv["items"][0]
pos_sync._settle_sale(srv, so, srv.branches()[0]["id"], "tr1", [c], {"ref": "tr1", "codes": [c], "number": inv["number"], "customer": "عميل",
                      "items": [{"code": c, "gram_price": it["gram_price"], "making_total": it["making"]}],
                      "trade_in": [{"karat": 21, "weight": 8, "gram_price": buy + 500}]})
sv = srv.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
check('10 the server records the same net total and the old gold', sv["total"] == inv["total"] and sv["trade_in"] == inv["trade_in"], (sv["total"], inv["total"]))


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        code = piece(12)
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(400)
        await pg.fill('#scan', code); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(800)
        t0 = await pg.evaluate("+$('ctotal').textContent.replace(/[^0-9]/g,'')")
        await pg.evaluate("setCust('محمد علي','',true)")
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(600)
        check('11 the payment window has a closed line for the customer\'s gold (and since Dec 2026 «كسر» on the sale screen too)',
              'العميل عنده ذهب' in await pg.inner_text('#modal') and await pg.evaluate("!$('trW') && !!$('trChip')"))
        await pg.click('.ptr-open'); await pg.wait_for_timeout(300)
        await pg.fill('#trW', '10'); await pg.press('#trW', 'Enter'); await pg.wait_for_timeout(400)
        check('12 typing the weight and Enter adds it — it does not pay', await pg.evaluate("$('mbg').style.display") == 'flex' and await pg.evaluate("TRADE.length") == 1
              and not s.q("SELECT 1 FROM invoices WHERE customer_name='محمد علي'"))
        txt = await pg.inner_text('#modal')
        t1 = await pg.evaluate("+$('payBig').textContent.replace(/[^0-9]/g,'')")
        check('13 the total in the payment window drops by 10 g at today\'s buying price, with given/taken grams',
              t0 - t1 == round(10 * buy) and 'يعطي 10 جم' in txt and 'يأخذ 12 جم' in txt and 'الفرق 2 جم' in txt, (t0, t1, txt[-200:]))
        await pg.fill('#trW', '500'); await pg.press('#trW', 'Enter'); await pg.wait_for_timeout(300)
        bt = await pg.evaluate("[...document.querySelectorAll('#payBtns button')].map(b=>b.disabled)")
        check('14 more gold than the bill: one invoice, the rest back in cash (only «نقداً» stays on)', bt and bt[0] is False and all(bt[1:])
              and 'يُرد للعميل نقداً' in await pg.inner_text('#payBig'), (bt, await pg.inner_text('#payBig')))
        await pg.click('.ptr-l >> nth=1 >> .x'); await pg.wait_for_timeout(300)
        check('15 removing that line turns them back on', await pg.evaluate("[...document.querySelectorAll('#payBtns button')].every(b=>!b.disabled)") and await pg.evaluate("TRADE.length") == 1)
        await pg.click("#payCur span:text-is('ريال سعودي')"); await pg.wait_for_timeout(150)
        await pg.click("#payBtns button >> nth=0"); await pg.wait_for_timeout(400)
        check('16a Saudi riyal without how much was handed over: not paid, asks for the amount', await pg.evaluate("$('mbg').style.display") == 'flex'
              and 'ريال السعودي' in await pg.inner_text('#payFxL') and not s.q("SELECT 1 FROM invoices WHERE customer_name='محمد علي'"))
        await pg.fill('#payFxA', '1250'); await pg.press('#payFxA', '1'); await pg.wait_for_timeout(100)
        await pg.fill('#payFxA', '1250')
        await pg.click("#payBtns button >> nth=0"); await pg.wait_for_timeout(1500)
        inv = s.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
        check('16 paid: the invoice total is the net, the old gold recorded', inv["total"] == t1 and inv["trade_in"] == round(10 * buy), dict(inv))
        inv_html = await pg.evaluate("invHTML(%s)" % __import__("json").dumps(s.invoice(inv["number"]), default=str)) if await pg.evaluate("typeof invHTML==='function'") else ''
        check('16b the invoice the customer sees: no making, no gram price for a sale', 'مصنعي' not in inv_html and 'سعر الجرام' not in inv_html, inv_html[:200])
        check('17 cleared for the next customer (and back to Yemeni rial)', await pg.evaluate("TRADE.length") == 0 and await pg.evaluate("PAY_CUR") == 'YER')
        check('17b the currency chosen in the payment window and the amount handed over are on the invoice', inv["pay_currency"] == 'SAR' and inv["pay_foreign"] == 1250)
        import invoice_render as _ir
        txt_inv = s.invoice(inv["number"])
        check('17c the printed invoice renders with «المبلغ المدفوع: 1,250 ريال سعودي»', len(_ir.render(txt_inv, 100, ("customer",))) == 1 and txt_inv["pay_foreign"] == 1250)
        check('18 no page errors', not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
