"""Dec 2026: the customer's old gold worth more than what he buys: ONE invoice does the sale and the buying, and the shop
pays him the rest in cash — no refusal, no separate purchase voucher. Only in cash; the drawer, the server and the
printed invoice all show the money going back to him."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, ops, reports, invoice_render
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
s = core.Store("demo", tempfile.mkdtemp())
own = s.login("owner", "123456")["id"]
s.set_prices(own, 52000, 50000)
br = s.branches()[0]["id"]
p = s.add_piece(own, "خاتم", 21, 3.0, "fixed", 20000, br, "new", None, "", True, "", [])
ops.open_shift(s, own, 1000000)
sh0 = ops.shift_numbers(s, ops.current_shift(s, own))
sale = round(3.0 * 52000 + 20000)                  # 176,000
gold = round(10 * 50000)                           # 500,000 of his old gold
inv = s.create_sale(own, [{"code": p["code"]}], "سالم", "777000111", pay_method="cash", trade_in=[{"karat": 21, "weight": 10}])
check("1 old gold worth more than the piece: the invoice goes through", inv and inv["total"] == sale - gold, inv and inv["total"])
check("2 one invoice holds both: the piece sold and his gold bought", s.piece(p["code"])["status"] == "sold" and inv["trade_in"] == gold
      and s.one("SELECT weight FROM scrap_lots WHERE invoice_id=?", (inv["id"],))["weight"] == 10)
sh = ops.shift_numbers(s, ops.current_shift(s, own))
check("3 the drawer: the difference went out to him in cash", round(sh["expected_now"] - sh0["expected_now"]) == sale - gold, (sh["expected_now"], sh0["expected_now"]))
p2 = s.add_piece(own, "حلق", 21, 2.0, "fixed", 10000, br, "new", None, "", True, "", [])
for pm in ("transfer", "credit"):
    try:
        s.create_sale(own, [{"code": p2["code"]}], "سالم", "777000111", pay_method=pm, trade_in=[{"karat": 21, "weight": 10}])
        check("4 the rest back by %s: refused (cash only)" % pm, False)
    except core.GoldError as e:
        check("4 the rest back by %s: refused (cash only)" % pm, "نقداً" in str(e) and s.piece(p2["code"])["status"] == "available", e)
d = tempfile.mkdtemp(); srv = core.Store("demo", d); so = srv.login("owner", "123456")["id"]
srv.add_piece(so, "خاتم", 21, 3.0, "fixed", 20000, srv.branches()[0]["id"], "new", None, "", True, "", [], code="TB1")
sv = srv.create_sale(so, [{"code": "TB1", "gram_price": 52000, "making_total": 20000}], "سالم", "", synced=True,
                     trade_in=[{"karat": 21, "weight": 10, "gram_price": 50000}])
check("5 the server keeps the same money back to him (not 0)", sv["total"] == sale - gold, sv["total"])
pages = invoice_render.render(s.invoice(inv["number"]), 100, ("customer",))
check("6 the A5 invoice prints", len(pages) == 1)
import re
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "index.html"), encoding="utf-8").read()
check("7 the cashier allows it: «يُرد للعميل نقداً» for old gold too, not only an exchange",
      "back=rest<0&&(EXCH.length||TRADE.length)" in src and "window._refund=t<0&&(xv||tv)?-t:0;" in src)
# the cashier, for real: a piece, 30 g of his old gold, «نقداً» → one invoice, the rest back to him
import asyncio
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
app, api = H.make_app(); s2 = app.store


async def m():
    async with async_playwright() as pw:
        b, pg, errs = await H.open_ui(pw, api)
        code = s2.one("SELECT code FROM pieces WHERE status='available' ORDER BY weight LIMIT 1")["code"]
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(400)
        await pg.fill('#scan', code); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(800)
        await pg.evaluate("setCust('محمد علي','',true)")
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(600)
        await pg.click('.ptr-open'); await pg.wait_for_timeout(300)
        await pg.fill('#trW', '200'); await pg.press('#trW', 'Enter'); await pg.wait_for_timeout(400)
        check("8 the payment window says how much goes back to him", 'يُرد للعميل نقداً' in await pg.inner_text('#payBig'))
        await pg.click('#payBtns button >> nth=0'); await pg.wait_for_timeout(1500)
        iv = s2.one("SELECT * FROM invoices WHERE customer_name='محمد علي'")
        check("9 «نقداً»: one invoice, negative (money back), his 200 g bought on it", iv and iv["total"] < 0 and round(iv["trade_in"]) == round(200 * s2.gram_price(21, "buy"))
              and s2.piece(code)["status"] == "sold", iv and dict(iv))
        # «كسر» on the sale screen, beside «من محل آخر»
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(500)
        code2 = s2.one("SELECT code FROM pieces WHERE status='available' ORDER BY weight LIMIT 1")["code"]
        await pg.fill('#scan', code2); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(800)
        check("10a the sale screen has «كسر» beside «من محل آخر»", await pg.is_visible('#trChip') and await pg.evaluate("$('trChip').previousElementSibling.id") == 'oChip')
        await pg.click('#trChip'); await pg.wait_for_timeout(600)
        check("10b it opens the old-gold entry straight away (weight box ready)", await pg.evaluate("!!$('trW')") and 'كسر العميل' in await pg.inner_text('#modal'))
        await pg.fill('#trW', '3'); await pg.press('#trW', 'Enter'); await pg.wait_for_timeout(400)
        await pg.click("#modal .btn.gold >> text=تم"); await pg.wait_for_timeout(400)
        check("10c back on the sale screen: the old gold is taken off in the cart, the button shows 3 g",
              'خصم كسر من العميل' in await pg.inner_text('#csum') and 'كسر 3 جم' in await pg.inner_text('#trChip'), await pg.inner_text('#csum'))
        await pg.evaluate("setCust('علي حسن','',true)"); await pg.evaluate("payModal()"); await pg.wait_for_timeout(600)
        check("10d the payment window already has it", 'ذهب العميل (كسر)' in await pg.inner_text('#modal'))
        await pg.click('#payBtns button >> nth=0'); await pg.wait_for_timeout(1500)
        iv2 = s2.one("SELECT * FROM invoices WHERE customer_name='علي حسن'")
        check("10e paid: on the invoice, and the button is clear for the next customer", iv2 and round(iv2["trade_in"]) == round(3 * s2.gram_price(21, "buy"))
              and await pg.inner_text('#trChipT') == 'كسر', iv2 and dict(iv2))
        check("10 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
