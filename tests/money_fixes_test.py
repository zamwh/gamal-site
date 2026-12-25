"""Dec 2026: old gold is bought near today's price, a credit sale is saved whole or not at all, the gift card pays before the debt,
and gold sent back to a supplier who is paid in gold comes off the grams owed to him."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import cards, ledger, ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
sel = s.create_user("sel9", "بائع", "seller", "Seller-12345", s.branches()[0]["id"], by=own); sel = sel if isinstance(sel, str) else sel["id"]
api.login("owner", "123456")
if not ops.current_shift(s, own): ops.open_shift(s, own, 1_000_000)
drawer = lambda: ops.current_shift(s, own)["expected_now"]
count = lambda: tuple(s.one("SELECT COUNT(*) c FROM " + t)["c"] for t in ("invoices", "debts", "vouchers", "card_tx", "scrap_lots", "customers", "audit"))
pcs = iter([p["code"] for p in s.list_pieces("available") if p["weight"] >= 7])
base = s.gram_price(21, "buy")

def buy(gp, w=2, k=21):
    return api.create_purchase({"items": [{"type": "كسر", "karat": k, "weight": w, "gram_price": gp, "as_scrap": True}], "customer_name": "صالح علي"})
for who, uid in (("owner", own), ("seller", sel)):
    api._uid = uid
    for gp in (base * 10, base / 10, -base, base + 5001, base - 5001, float("nan"), float("inf"), "abc"):
        c, d = count(), drawer(); r = buy(gp)
        check(f"1 {who}: {gp} a gram refused, nothing saved, drawer untouched", not r["ok"] and count() == c and drawer() == d, r)
    for gp in (base + 5000, base - 5000, base, None):
        r = buy(gp, .5); check(f"2 {who}: {gp} accepted", r["ok"] and r["data"]["total"] == round(.5 * (gp or base)), r)
check("3 the refusal names the range", f"{base + 5000:,.0f}" in buy(base * 10)["error"], buy(base * 10))
check("4 18K against its own price", buy(s.gram_price(18, "buy") + 4000, .5, 18)["ok"] and not buy(s.gram_price(18, "buy") + 6000, .5, 18)["ok"])
check("5 a weight that is not a number refused", not buy(base, float("nan"))["ok"])
s.set_setting("buy_price_range", 1000); s.db.commit()
check("6 the range can be changed", not buy(base + 2000)["ok"]); s.set_setting("buy_price_range", 5000); s.db.commit()
api._uid = own; c = next(pcs)
r = api.create_sale({"items": [{"code": c}], "customer_name": "عميل", "trade_in": [{"karat": 21, "weight": 1, "gram_price": base / 10}]})
check("7 old gold taken against a sale: the same range", not r["ok"] and s.piece(c)["status"] == "available", r)

def credit(code, phone, **k):
    return api.create_sale(dict({"items": [{"code": code}], "customer_name": "عميل آجل", "customer_phone": phone, "credit": True, "pay_method": "credit", "paid_now": 0}, **k))
for who, uid in (("owner", own), ("seller", sel)):
    api._uid = uid; c = next(pcs); before, d = count(), drawer()
    for label, kw in (("paid more than the bill", {"paid_now": 10 ** 9}), ("paid below zero", {"paid_now": -5}), ("paid is not a number", {"paid_now": "nan"}), ("too long to pay", {"due_days": 99999})):
        r = credit(c, "777100200", **kw)
        check(f"8 {who}: {label}: refused, clear reason, no invoice, no debt, piece still ours", not r["ok"] and "صلاحية" not in r["error"] and count() == before and drawer() == d and s.piece(c)["status"] == "available", r)
    s.set_setting("credit_limit", 1000); s.db.commit(); before = count()
    r = credit(c, "777100200"); check(f"9 {who}: over the limit: the same", not r["ok"] and "سقف" in r["error"] and count() == before and s.piece(c)["status"] == "available", r)
    s.set_setting("credit_limit", 0); s.db.commit(); d = drawer(); had = ledger.owed(s, "777100200")
    r = credit(c, "777100200", paid_now=100000); t = r["data"]["total"]
    check(f"10 {who}: a good one: debt = total - paid, only the paid part in the drawer", r["ok"] and ledger.owed(s, "777100200") - had == t - 100000 and drawer() - d == 100000 and r["data"]["debt_voucher"], r)
real = ledger._voucher; c = next(pcs); before = count()                       # it stops half way (a crash while the debt is written)
def boom(*a, **k): raise RuntimeError("cut")
ledger._voucher = boom; r = credit(c, "777100999"); ledger._voucher = real
check("11 stopped while writing the debt: the sale is not left behind", not r["ok"] and count() == before and s.piece(c)["status"] == "available", r)

cards.issue(s, own, {"kind": "gift", "uid": "04AABBCC", "amount": 300000, "holder_name": "x"})
c = next(pcs); d = drawer(); r = credit(c, "777100300", gift_card="04AABBCC", gift_amount=300000, paid_now=50000); t = r["data"]["total"]
check("12 card, cash and debt add up to the bill exactly", r["ok"] and r["data"]["card_paid"] == 300000 and ledger.owed(s, "777100300") == t - 350000 and drawer() - d == 50000 and cards.find(s, "04AABBCC")["balance"] == 0, r)
full = api.invoice(r["data"]["number"])["data"]; check("13 the invoice prints the same", full["card_paid"] == 300000 and full["debt_rest"] == t - 350000, full.get("debt_rest"))
s.void_invoice(own, r["data"]["number"], "اختبار")
check("14 voided: the debt goes and the card gets its money back", ledger.owed(s, "777100300") == 0 and cards.find(s, "04AABBCC")["balance"] == 300000, cards.find(s, "04AABBCC"))
c = next(pcs); before = count(); r = credit(c, "777100300", gift_card="04AABBCC", gift_amount=300000, paid_now=t * 50)
check("15 refused with a card: the card keeps its balance", not r["ok"] and count() == before and cards.find(s, "04AABBCC")["balance"] == 300000, r)

api._uid = own; sid = ops.save_supplier(s, own, {"name": "مورد الذهب"})
tx = lambda k, g, a=0: api.supplier_tx({"supplier_id": sid, "kind": k, "grams": g, "amount": a})
tx("buyg", 100, 200000); r = tx("returng", 30, 60000); b = ops.supplier_balance(s, sid)
check("16 received 100 g, sent back 30: 70 g owed, wages down", r["ok"] and b["due_g"] == 70 and b["due"] == 140000 and b["grams"] == 70, b)
tx("payg", 70); b = ops.supplier_balance(s, sid); check("17 paid 70 g: nothing owed in gold", b["due_g"] == 0 and b["paid_g"] == 70, b)
tx("buy", 10, 500000); tx("return", 2, 100000); b = ops.supplier_balance(s, sid)
check("18 a return off the money stays as it was", b["due"] == 540000 and b["due_g"] == 0, b)
st = ops.supplier_statement(s, sid); check("19 the statement ends on the same balance", st["rows"][-1]["bal_due"] == 540000 and st["rows"][-1]["bal_grams"] == 0 and ops.supplier_doc(s, sid)["rows"], st["balance"])
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
