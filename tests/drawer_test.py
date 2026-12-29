"""The drawer (Dec 2026): every cash riyal is in what the drawer should hold — sales, the part paid now on credit, the cash of a
mixed payment, debts, cards — and never a transfer or a supplier. Gold bought beyond what the drawer holds came from outside it.
Then a month at random, kept separately by hand here. The receipt and the debt vouchers on the invoice's paper."""
import asyncio, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pos_harness import make_app, open_ui
import core, invoice_render, ops
n = ok = 0
def check(name, c, info=""):
    global n, ok
    n += 1; ok += bool(c)
    print(("PASS " if c else "FAIL ") + name + ("" if c else "  " + str(info)[:300]))
app, api = make_app(); s = app.store; api.login("owner", "123456"); uid = api._uid; b = s.branches()[0]["id"]
D = lambda r: r["data"] if r.get("ok") else (_ for _ in ()).throw(AssertionError(r))
def piece(w=5): return D(api.add_piece({"type": "خاتم", "branch_id": b, "karat": 21, "weight": w, "making_mode": "fixed", "making_value": 0, "show_online": False}))["code"]
E = lambda: D(api.day_status())["expected_cash"]
def sale(**k):
    k.setdefault("customer_name", "عميل"); k.setdefault("items", [{"code": piece()}]); k.setdefault("pay_method", "cash"); return D(api.create_sale(k))
def moved(f):
    a = E(); r = f(); return E() - a, r
m, r = moved(lambda: sale()); check("1 a cash sale: all of it", m == r["total"], m)
check("2 a transfer: nothing", moved(lambda: sale(pay_method="transfer"))[0] == 0)
check("3 cash and transfer: only the cash", moved(lambda: sale(pay_method="mixed", cash_part=70000))[0] == 70000)
P = "770000009"
check("4 on credit: what he pays now, in cash", moved(lambda: sale(credit=True, customer_phone=P, paid_now=50000))[0] == 50000)
check("5 on credit, paid now by transfer: nothing", moved(lambda: sale(credit=True, customer_phone=P, paid_now=50000, paid_by="transfer"))[0] == 0)
check("6 a debt paid in cash goes in, by transfer does not", moved(lambda: api.debt_pay(P, 30000))[0] == 30000 and moved(lambda: api.debt_pay(P, 20000, "", "transfer"))[0] == 0)
m1 = moved(lambda: D(api.card_issue({"kind": "gift", "uid": "A1B2C3D4", "amount": 40000})))[0]
m2 = moved(lambda: D(api.card_topup("A1B2C3D4", 10000)))[0]; m3 = moved(lambda: D(api.card_topup("A1B2C3D4", 5000, "", "transfer")))[0]
m4 = moved(lambda: D(api.card_issue({"kind": "gift", "uid": "A1B2C3D5", "amount": 9000, "method": "free"})))[0]
check("7 cards: cash in, a transfer or a present is not", (m1, m2, m3, m4) == (40000, 10000, 0, 0), (m1, m2, m3, m4))
m, r = moved(lambda: sale(gift_card="A1B2C3D4", gift_amount=25000)); check("8 a sale partly from a card: the rest in cash", m == r["total"] - 25000, (m, r["total"]))
sid = D(api.save_supplier({"name": "مورد"}))
check("9 the suppliers never touch the drawer", moved(lambda: [api.supplier_tx({"supplier_id": sid, "kind": k, "grams": 5, "amount": 90000}) for k in ("buy", "pay", "return")])[0] == 0)
buy = lambda w, **k: D(api.create_purchase(dict({"items": [{"type": "كسر", "karat": 21, "weight": w}], "customer_name": "بائع"}, **k)))
m, r = moved(lambda: buy(1)); check("10 gold bought: out of the drawer", m == -r["total"])
check("11 gold bought and paid from outside: the drawer stays", moved(lambda: buy(2, paid_from="other"))[0] == 0)
have = E(); r = buy(200); check("12 more than the drawer holds: down to zero, the rest from outside, and it says how much", E() == 0 and r["cash_out"] == have and D(api.day_status())["drawer"]["buys_other"] >= r["total"] - have, (have, r.get("cash_out"), E()))
m, r = moved(lambda: sale()); check("13 and the next cash sale counts again", m == r["total"])
r = sale(); a = E(); D(api.void_invoice(r["number"], "خطأ")); check("14 a sale voided in its own shift leaves the drawer", E() == a - r["total"])
r = sale(); sh = ops.current_shift(s, uid); s.db.execute("UPDATE shifts SET opened_at='2026-01-01 08:00:00', closed_at='2026-01-01 20:00:00' WHERE id=?", (sh["id"],))
s.db.execute("UPDATE invoices SET created_at='2026-01-01 10:00:00' WHERE number=?", (r["number"],)); s.db.commit(); s.set_setting("closed_day", "2099-01-01")
ops.open_shift(s, uid, 9_000_000); a = E(); D(api.void_invoice(r["number"], "خطأ")); check("15 voided after its shift closed: its cash goes out of today's drawer", E() == a - r["total"], (a, E(), r["total"]))
old = sale(items=[{"code": piece(10)}]); scan = D(api.invoice(old["number"])).get("scan"); oc = old["items"][0]["code"]
m, r = moved(lambda: sale(items=[{"code": piece(4)}], exchange=[{"code": oc, "scan": scan}])); check("15b an exchange for a smaller piece: the difference leaves the drawer", r["total"] < 0 and m == r["total"], (m, r["total"]))
old = sale(items=[{"code": piece(3)}]); scan = D(api.invoice(old["number"])).get("scan"); oc = old["items"][0]["code"]
m, r = moved(lambda: sale(items=[{"code": piece(7)}], exchange=[{"code": oc, "scan": scan}])); check("15c an exchange for a larger one: only the difference comes in", r["total"] > 0 and m == r["total"], (m, r["total"]))
r = sale(credit=True, customer_phone="770000008", paid_now=60000); a = E(); D(api.void_invoice(r["number"], "خطأ"))
import ledger
check("15d a credit sale voided: what he paid goes back, and his debt is gone", E() == a - 60000 and ledger.owed(s, "770000008") == 0, (E() - a, ledger.owed(s, "770000008")))
r = sale(pay_method="mixed", cash_part=45000); a = E(); D(api.void_invoice(r["number"], "خطأ")); check("15e a mixed sale voided: only its cash leaves", E() == a - 45000)
rnd = random.Random(3); hand = E(); wrong = []
for i in range(250):
    k = rnd.randrange(8)
    if k < 3:
        pm = rnd.choice(["cash", "transfer", "mixed"]); code = piece(round(rnd.uniform(1, 9), 2)); c = rnd.randrange(1, 50) * 1000
        r = sale(items=[{"code": code}], pay_method=pm, cash_part=c); hand += r["total"] if pm == "cash" else min(c, r["total"]) if pm == "mixed" else 0
        if rnd.random() < .2: D(api.void_invoice(r["number"], "خطأ")); hand -= r["total"] if pm == "cash" else min(c, r["total"]) if pm == "mixed" else 0
    elif k == 3:
        c = rnd.randrange(0, 40) * 1000; sale(credit=True, customer_phone=P, paid_now=c); hand += c
    elif k == 4:
        c = rnd.randrange(1, 20) * 1000; by = rnd.choice(["cash", "transfer"])
        if api.debt_pay(P, c, "", by)["ok"] and by == "cash": hand += c
    elif k == 5:
        r = buy(round(rnd.uniform(1, 60), 2)); hand -= min(max(0, hand), r["total"])
    elif k == 6:
        c = rnd.randrange(1, 20) * 1000; D(api.card_topup("A1B2C3D4", c)); hand += c
    else:
        w = round(rnd.uniform(1, 3), 2); g = s.gram_price(21, "buy")
        r = sale(items=[{"code": piece(6)}], trade_in=[{"karat": 21, "weight": w, "gram_price": g}]); hand += r["total"]
    if abs(E() - hand) > 1: wrong.append((i, k, E(), hand)); hand = E()
check("16 250 movements at random: the drawer is right after every one", not wrong, wrong[:3])
v = D(api.debt_pay(P, 1000, "سداد"))
st = ledger.statement_doc(s, P); check("16b the customer's statement ends with what he owes", st["rows"][-1][5] == ledger.owed(s, P) and api.sheet_view("customer", {"phone": P})["ok"], st["rows"][-1])
ims = invoice_render.render_voucher(v)
import label_print
_n, _g, _p = [], label_print.gdi_pages, sys.platform
label_print.gdi_pages = lambda pr, pages, *a, **k: _n.append(len(pages)); sys.platform = "win32"
try: [api.print_invoice(v["number"], dict(pr="E", **o)) for o in ({}, {"copies": "both"}, {"copies": "shop"})]
finally: sys.platform = _p; label_print.gdi_pages = _g
check("17a a debt or receipt voucher prints one copy", _n == [1, 1, 1], _n)
check("17 the vouchers on the invoice's paper, two copies, and in the window", len(ims) == 2 and ims[0].size == invoice_render.render_purchase({"items": []}, copies=("shop",))[0].size and api.invoice_png(v["number"])["ok"] and v["method"] == "cash", v)
async def ui():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        br, pg, errs = await open_ui(p, api); w = pg.wait_for_timeout; code = piece()
        await pg.evaluate("go('sale')"); await w(700); await pg.fill("#scan", code); await pg.press("#scan", "Enter"); await w(500)
        await pg.evaluate("$('cn').value='عميل شاشة';payModal()"); await w(300); a = E()
        await pg.click("#payBtns button >> nth=2"); await w(200); await pg.fill("#mxC", "33000"); await pg.press("#mxC", "Enter"); await w(1200)
        check("18 the pay window asks how much of it is cash", E() - a == 33000, E() - a)
        await pg.evaluate("closeModal();custOpen('%s')" % P); await w(700); a = E(); await pg.fill("#acA", "2000"); await pg.click("#acM button >> nth=1"); await pg.evaluate("payDebt()"); await w(1500)
        check("19 a debt by transfer from the screen; its voucher shows", E() == a and (await pg.evaluate("($('invPv')||{}).src||''")).startswith("data:image"), E() - a)
        t = ops.stocktake_start(s, uid, None)["id"]; ops.stocktake_close(s, uid, t)
        await pg.evaluate("closeModal();go('day')"); await w(800); tx = await pg.inner_text("#dayBox")
        check("20 the end of the day shows what makes up the drawer", "سداد ديون" in tx and "بطاقات" in tx and "المفروض في الدرج" in tx, tx[:300])
        check("21 no errors on the screen", not errs, errs)
        await br.close()
asyncio.run(ui())
print("%d/%d passed" % (ok, n)); sys.exit(ok != n)
