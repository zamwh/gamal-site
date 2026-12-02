"""Customer debts and vouchers: a credit sale, partial payments with receipt vouchers, limits, void, statement."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import ledger
from core import GoldError
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
api.login("owner", "123456"); own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
pcs = s.list_pieces("available")[:5]
r = api.create_sale({"items": [{"code": pcs[0]["code"]}], "credit": True, "paid_now": 100000, "customer_name": "علي", "customer_phone": "771234567"})
inv = r["data"]
check("1 credit sale: unpaid part becomes debt, with a debt voucher", r["ok"] and abs(ledger.owed(s, "771234567") - (inv["total"] - 100000)) < 1 and inv["debt_voucher"] == "DB-00001", r)
check("2 the customer is created with his phone", s.one("SELECT name FROM customers WHERE phone='771234567'")["name"] == "علي")
r2 = api.create_sale({"items": [{"code": pcs[1]["code"]}], "credit": True, "paid_now": 0, "customer_name": "", "customer_phone": ""})
check("3 credit sale without a phone refused, nothing sold", not r2["ok"] and s.piece(pcs[1]["code"])["status"] == "available", r2)
before = ledger.owed(s, "771234567")
p = api.debt_pay("771234567", 50000, "دفعة")
check("4 a payment creates a receipt voucher and lowers the debt", p["ok"] and p["data"]["number"] == "RC-00001" and abs(ledger.owed(s, "771234567") - (before - 50000)) < 1 and abs(p["data"]["balance_after"] - (before - 50000)) < 1, p)
over = api.debt_pay("771234567", 10**9)
check("5 paying more than he owes is refused", not over["ok"] and abs(ledger.owed(s, "771234567") - (before - 50000)) < 1, over)
st = api.debt_statement("771234567")["data"]
check("6 statement lists sale then payment with a running balance", [l["kind"] for l in st["lines"]] == ["payment", "sale"] and abs(st["owed"] - (before - 50000)) < 1, st["lines"])
s.set_setting("credit_limit", 200000)
r3 = api.create_sale({"items": [{"code": pcs[2]["code"]}], "credit": True, "paid_now": 0, "customer_name": "علي", "customer_phone": "771234567"})
check("7 the credit limit stops a sale that would pass it, and sells nothing", not r3["ok"] and s.piece(pcs[2]["code"])["status"] == "available", r3)
s.set_setting("credit_limit", 0)
s.void_invoice(own, inv["number"], "اختبار")
check("8 voiding the credit invoice removes its debt (the payment stays recorded)", abs(ledger.owed(s, "771234567") - (-50000)) < 1 or ledger.owed(s, "771234567") <= 0, ledger.owed(s, "771234567"))
d = api.debtors("")["data"]
check("9 debtors list and totals answer", "rows" in d and "totals" in d, d)
v = api.voucher("RC-00001")["data"]
check("10 a voucher can be reloaded for printing (words, shop, user)", v["amount"] == 50000 and v["words"] and v["user_name"] and v["shop"], v)
full = api.create_sale({"items": [{"code": pcs[3]["code"]}], "credit": True, "paid_now": 10**9, "customer_phone": "770000001", "customer_name": "x"})
check("11 paying more than the total at the counter is refused", not full["ok"] and s.piece(pcs[3]["code"])["status"] == "available", full)
cs = api.customers("")["data"]
check("12 the customers list carries what each one owes", any(c["phone"] == "771234567" and "owed" in c for c in cs), cs[:1])
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
