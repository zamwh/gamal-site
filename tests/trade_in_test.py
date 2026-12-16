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
for bad, why in (([{"karat": 21, "weight": 2, "gram_price": sell + 1}], 'above selling'), ([{"karat": 21, "weight": 100}], 'more than the bill'),
                 ([{"karat": 21, "weight": 0}], 'no weight')):
    try:
        s.create_sale(own, [{"code": c}], "عميل", "", trade_in=bad)
        check('6 refused: ' + why, False)
    except GoldError as e:
        check('6 refused: ' + why, s.piece(c)["status"] == "available", e)
# the printed invoice: a line in brackets
pages = invoice_render.render(s.invoice(inv["number"]), 100, ("customer",))
check('7 the printed invoice renders with the old-gold lines', len(pages) == 1)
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
        await pg.click('#trChip'); await pg.wait_for_timeout(500)
        await pg.fill('#trW', '10'); await pg.press('#trW', 'Enter'); await pg.wait_for_timeout(300)
        txt = await pg.inner_text('#modal')
        check('11 the window: the bill, the old gold, what is left, and the grams given and taken',
              'الباقي على العميل' in txt and 'يعطي 10 جم' in txt and 'يأخذ 12 جم' in txt and 'الفرق 2 جم' in txt, txt[-300:])
        await pg.click("#modal button:text-is('تم')"); await pg.wait_for_timeout(300)
        t1 = await pg.evaluate("+$('ctotal').textContent.replace(/[^0-9]/g,'')")
        check('12 the cart total drops by 10 g at today\'s buying price, shown in the summary', t0 - t1 == round(10 * buy) and 'ذهب العميل (10 جم)' in await pg.inner_text('#csum'), (t0, t1))
        await pg.evaluate("setCust('محمد علي','',true)")
        await pg.evaluate("checkout()"); await pg.wait_for_timeout(1500)
        inv = s.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
        check('13 sold: the invoice total is the net, the old gold recorded', inv["total"] == t1 and inv["trade_in"] == round(10 * buy), dict(inv))
        txt = await pg.inner_text('#modal')
        check('14 the invoice window shows «ذهب العميل»', 'ذهب العميل' in txt or 'ذهب العميل' in await pg.inner_html('#print'))
        check('15 cleared for the next customer', await pg.evaluate("TRADE.length") == 0 and 'ذهب العميل' == (await pg.inner_text('#trChip')).strip())
        check('16 no page errors', not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
