"""Dec 2026: exchange (no refunds) — only with the customer's original invoice (its barcode holds the number and 6 secret
digits; a typed number, a made-up code or the piece's own barcode don't work, except the owner typing an invoice printed
before the barcode); the difference, if any, goes back in cash with no limit: a piece bought here comes back for another — its sold weight at today's selling
price of the gold plus the making he paid comes off the new bill, the piece goes back on show, the new bill can't be less, a
seller needs the manager's password, a void undoes it, the server does the same through the sync, and the cashier's
payment window does it with a scan."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import pos_sync, invoice_render
from core import GoldError
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
sel = s.one("SELECT id FROM users WHERE role='seller'")["id"]
sell = s.gram_price(21, "sell")
def piece(w, mk=3000):
    return s.add_piece(own, "عقد", 21, w, "gram", mk, s.branches()[0]["id"])["code"]

old, new = piece(20), piece(22)
inv0 = s.create_sale(own, [{"code": old}], "عميل", "")
scan0 = s.invoice_scan_code(inv0["number"])
mgr = s.one("SELECT id FROM users WHERE role='manager'")
check('0a the invoice\'s scan code = its number + 6 digits, read back to the number; a changed digit is not ours',
      scan0.startswith(inv0["number"]) and len(scan0) == len(inv0["number"]) + 6 and s.parse_invoice_scan(scan0) == inv0["number"]
      and s.parse_invoice_scan(scan0[:-1] + str((int(scan0[-1]) + 1) % 10)) is None and s.parse_invoice_scan(inv0["number"]) is None)
for who, why in ((mgr["id"] if mgr else sel, 'manager'), (sel, 'seller')):
    for bad in (inv0["number"], inv0["number"] + "123456", old):
        try:
            s.create_sale(who, [{"code": new}], "عميل", "", exchange=[{"code": old, "scan": bad}], exchange_ok=True)
            check('0b %s: no exchange without the original invoice\'s barcode (%s)' % (why, bad), False)
        except GoldError as e:
            check('0b %s: no exchange without the original invoice\'s barcode (%s)' % (why, bad), 'الفاتورة الأصلية' in str(e) and s.piece(new)["status"] == "available", e)
try:
    s.exchange_from_invoice(old)
    check('0c the piece\'s own barcode is not accepted', False)
except GoldError:
    check('0c the piece\'s own barcode is not accepted', True)
try:
    s.create_sale(sel, [{"code": new}], "عميل", "", exchange=[{"code": old, "scan": scan0}])
    check('1 a seller without the manager\'s password can\'t exchange', False)
except GoldError as e:
    check('1 a seller without the manager\'s password can\'t exchange', 'المدير' in str(e) and s.piece(new)["status"] == "available", e)
inv = s.create_sale(sel, [{"code": new}], "عميل", "", exchange=[{"code": old, "scan": scan0}], exchange_ok=True)
full = round(22 * sell + 22 * 3000)
check('2 the 20 g at today\'s price + the making he paid (20 × 3,000) come off', inv["total"] == full - (round(20 * sell) + 60000), (inv["total"], full))
check('3 the piece he brought back is on show again', s.piece(old)["status"] == "available")
d = s.invoice(inv["number"])
check('4 the new invoice lists the exchange with the old invoice', d["exchanges"] and d["exchanges"][0]["code"] == old and d["exchanges"][0]["old_number"] == inv0["number"], d["exchanges"])
check('5 the old invoice says it was exchanged', s.invoice(inv0["number"])["exchanged_by"] == [inv["number"]])
scan1 = s.invoice_scan_code(inv["number"])
big = s.create_sale(own, [{"code": piece(5)}], "عميل", "", exchange=[{"code": new, "scan": scan1}])
check('6 no limit: a much cheaper piece, the difference goes back in cash', big["total"] == round(5 * sell + 5 * 3000) - (round(22 * sell) + 66000), big["total"])
s.void_invoice(own, big["number"], "تجربة")
# a small leftover goes back in cash: 22 g brought back, 21.5 g taken (no making)
small = s.add_piece(own, "عقد", 21, 21.5, "gram", 0, s.branches()[0]["id"])["code"]
back_exp = round(22 * sell) + 66000 - round(21.5 * sell)
try:
    s.create_sale(own, [{"code": small}], "عميل", "", exchange=[{"code": new, "scan": scan1}], pay_method="credit")
    check('6b money back is cash only (not on credit)', False)
except GoldError as e:
    check('6b money back is cash only (not on credit)', 'نقداً' in str(e), e)
inv_b = s.create_sale(own, [{"code": small}], "عميل", "", exchange=[{"code": new, "scan": scan1}])
db_ = s.invoice(inv_b["number"])
check('6c a small leftover goes back: the bill is negative (cash out of the drawer), and the invoice says «يُرد للعميل»',
      0 < back_exp and inv_b["total"] == -back_exp and db_["words"].startswith("يُرد للعميل"), (inv_b["total"], back_exp))
import zxingcpp
pg_ = invoice_render.render(db_, 300, ("customer",))[0]
check('6d the printed invoice\'s barcode reads as its number + the secret digits', db_["scan"] in [r.text for r in zxingcpp.read_barcodes(pg_)]
      and s.parse_invoice_scan(db_["scan"]) == db_["number"])
xi = s.exchange_from_invoice(scan0)
check('6e the old invoice\'s barcode finds its piece (already exchanged: nothing left to exchange)', xi and xi["invoice"] == inv0["number"] and xi["pieces"] == [], xi)
s.void_invoice(own, inv_b["number"], "تجربة")
try:
    s.exchange_lookup(piece(3))
    check('7 a piece that was never sold can\'t be exchanged', False)
except GoldError:
    check('7 a piece that was never sold can\'t be exchanged', True)
import inspect as _insp
check('7b the printed invoice never mentions making (exchange line: piece, old invoice, weight, amount only)', 'مصنعي' not in _insp.getsource(invoice_render))
pages = invoice_render.render(d, 100, ("customer",))
check('8 the printed invoice renders with the exchange line', len(pages) == 1)
s.void_invoice(own, inv["number"], "تجربة")
check('9 voiding the new invoice: the exchanged piece is the customer\'s again', s.piece(old)["status"] == "sold" and s.piece(new)["status"] == "available")
# the server through the sync
srv = H.make_app()[0].store
so = srv.one("SELECT id FROM users WHERE username='owner'")["id"]
a, b = piece(10), piece(12)
for c, w in ((a, 10), (b, 12)):
    srv.add_piece(so, "عقد", 21, w, "gram", 3000, srv.branches()[0]["id"], code=c)
srv.create_sale(so, [{"code": a}], "عميل", "", synced=True)
s.create_sale(own, [{"code": a}], "عميل", "")
inv = s.create_sale(own, [{"code": b}], "عميل", "", exchange=[{"code": a, "scan": s.invoice_scan_code(s.one("SELECT i.number FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id JOIN pieces p ON p.id=ii.piece_id WHERE p.code=? AND i.status='ok' ORDER BY i.created_at DESC LIMIT 1", (a,))["number"])}])
it = inv["items"][0]
pos_sync._settle_sale(srv, so, srv.branches()[0]["id"], "x1", [b], {"ref": "x1", "codes": [b], "number": inv["number"], "customer": "عميل",
                      "items": [{"code": b, "gram_price": it["gram_price"], "making_total": it["making"]}], "exchange": [a]})
sv = srv.one("""SELECT i.total FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id JOIN pieces p ON p.id=ii.piece_id
                 WHERE p.code=? AND i.kind='sale'""", (b,))
check('10 the server: same total, the piece back on show there too (and on the site)', sv["total"] == inv["total"] and srv.piece(a)["status"] == "available", (sv, inv["total"]))


async def m():
    async with async_playwright() as p:
        b2, pg, errs = await H.open_ui(p, api)
        o, n = piece(15), piece(18)
        vo = s.create_sale(own, [{"code": o}], "عميل", "")
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(400)
        await pg.fill('#scan', n); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(800)
        t0 = await pg.evaluate("+$('ctotal').textContent.replace(/[^0-9]/g,'')")
        await pg.evaluate("setCust('أم علي','',true)")
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(500)
        check('11 the payment window has a closed line for an exchange', 'استبدال' in await pg.inner_text('#payExch'))
        await pg.click('#payExch .ptr-open'); await pg.wait_for_timeout(200)
        await pg.fill('#exC', s.invoice_scan_code(vo["number"])); await pg.press('#exC', 'Enter'); await pg.wait_for_timeout(700)
        t1 = await pg.evaluate("+$('payBig').textContent.replace(/[^0-9]/g,'')")
        check('12 scanning the invoice\'s barcode (one piece on it): its 15 g at today\'s price + its making come off, nothing paid yet', t0 - t1 == round(15 * sell) + 45000 and await pg.evaluate("$('mbg').style.display") == 'flex', (t0, t1))
        await pg.click("#payBtns button >> nth=0"); await pg.wait_for_timeout(1500)
        inv = s.one("SELECT * FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
        check('12b no word about making anywhere in the payment window', 'مصنعي' not in await pg.inner_text('#modal'))
        check('13 paid: the net total, the piece he brought back on show', inv["total"] == t1 and s.piece(o)["status"] == "available")
        check('14 cleared for the next customer', await pg.evaluate("EXCH.length") == 0)
        # the invoice's barcode: scanned, its pieces offered to pick
        o1, o2, n2 = piece(6), piece(7), piece(14)
        v = s.create_sale(own, [{"code": o1}, {"code": o2}], "أم سالم", "")
        await pg.evaluate("closeModal()"); await pg.wait_for_timeout(200)
        await pg.fill('#scan', n2); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(800)
        await pg.evaluate("setCust('أم سالم','',true)")
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(500)
        await pg.click('#payExch .ptr-open'); await pg.wait_for_timeout(200)
        await pg.fill('#exC', s.invoice_scan_code(v["number"])); await pg.press('#exC', 'Enter'); await pg.wait_for_timeout(700)
        t = await pg.inner_text('#payExch')
        check('16 scanning the invoice\'s barcode lists its two pieces to pick', 'اختر القطعة' in t and o1 in t and o2 in t, t[:200])
        await pg.click('.expick button >> nth=1'); await pg.wait_for_timeout(400)
        check('17 picking one adds it', await pg.evaluate("EXCH.map(x=>x.code)") == [o2])
        await pg.evaluate("closeModal();EXCH=[];EX_PICK=null;CART=[];renderCart()")
        check('18 no page errors', not errs, errs)
        await b2.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
