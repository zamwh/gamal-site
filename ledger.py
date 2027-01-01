# -*- coding: utf-8 -*-
"""Customer debts (credit sales) and the printed vouchers: a debt voucher when a sale is left partly unpaid,
a receipt voucher when the customer pays some of it. The balance of a customer is always the sum of his lines."""
from core import GoldError, new_id, now
import core
import ops

SCHEMA = """
CREATE TABLE IF NOT EXISTS debts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT NOT NULL, name TEXT, ts TEXT NOT NULL, kind TEXT NOT NULL,
  amount REAL NOT NULL, invoice TEXT, voucher TEXT, note TEXT, user_id TEXT);
CREATE INDEX IF NOT EXISTS debts_phone ON debts(phone);
CREATE TABLE IF NOT EXISTS vouchers (
  number TEXT PRIMARY KEY, kind TEXT NOT NULL, phone TEXT NOT NULL, name TEXT, amount REAL NOT NULL, balance_after REAL NOT NULL,
  ts TEXT NOT NULL, invoice TEXT, note TEXT, user_id TEXT);
"""
KINDS = {"debt": "سند دين", "receipt": "سند قبض"}


def ensure(s):
    s.db.executescript(SCHEMA)
    if "due" not in [r[1] for r in s.db.execute("PRAGMA table_info(debts)").fetchall()]:
        s.db.execute("ALTER TABLE debts ADD COLUMN due TEXT")          # the last day to pay this debt (reminders go out on it)
        s.db.commit()
    if "desk" not in [r[1] for r in s.db.execute("PRAGMA table_info(debts)").fetchall()]:
        s.db.execute("ALTER TABLE debts ADD COLUMN desk TEXT")         # paid into a seller's own drawer (desk.py): that shift's id
        s.db.commit()
    for t in ("debts", "vouchers"):                                    # how it was paid: cash goes into the drawer, a transfer does not
        if "method" not in [r[1] for r in s.db.execute(f"PRAGMA table_info({t})").fetchall()]:
            s.db.execute(f"ALTER TABLE {t} ADD COLUMN method TEXT")
            s.db.commit()


def _due_date(days):
    import datetime
    try:
        n = int(float(days))
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    if n > 3650:
        raise GoldError("مهلة السداد طويلة جداً")
    return (core.today() + datetime.timedelta(days=n)).isoformat()


def owed(s, phone):
    r = s.one("SELECT COALESCE(SUM(amount),0) a FROM debts WHERE phone=?", (ops._norm_phone(phone),))
    return round(r["a"], 2)


def _number(s, kind):
    if core.past().get("vno"):
        if core.past()["vno"].get(kind):
            return core.past()["vno"][kind]
    pre = "DB" if kind == "debt" else "RC"
    n = (s.one("SELECT COUNT(*) c FROM vouchers WHERE kind=?", (kind,)) or {"c": 0})["c"] + 1
    while s.one("SELECT 1 FROM vouchers WHERE number=?", (f"{pre}-{n:05d}",)):
        n += 1
    return f"{pre}-{n:05d}"


def _voucher(s, uid, kind, phone, name, amount, invoice=None, note=""):
    bal = owed(s, phone)
    num = _number(s, kind)
    s.db.execute("INSERT INTO vouchers (number,kind,phone,name,amount,balance_after,ts,invoice,note,user_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (num, kind, phone, name, amount, bal, now(), invoice, (note or "")[:200], uid))
    return num


def credit_limit(s):
    return float(s.setting("credit_limit", 0) or 0)           # 0 = no limit


def add_sale_debt(s, uid, inv, paid_now, due_days=None, card=0, commit=True):
    """A sale made on credit: what the customer did not pay now (in money or from a gift card) becomes his debt. Returns the voucher.
    commit=False: part of the sale being saved, kept or undone with it."""
    phone = ops._norm_phone(inv.get("customer_phone"))
    if len(phone) < 7:
        raise GoldError("البيع الآجل يحتاج جوال العميل")
    paid = float(paid_now or 0)
    left = round(inv["total"] - float(card or 0), 2)            # the gift card pays first
    if not 0 <= paid <= max(0.0, left):
        raise GoldError("المبلغ المدفوع غير صحيح")
    rest = round(left - paid, 2)
    if rest <= 0:
        return None
    lim = credit_limit(s)
    if lim and owed(s, phone) + rest > lim and not core.past().get("late"):
        raise GoldError(f"سقف الدين للعميل {lim:,.0f} ر.ي، وبهذه الفاتورة يتجاوزه")
    name = (inv.get("customer_name") or "").strip()
    due = _due_date(due_days)
    ops.upsert_customer(s, name, phone, commit)
    s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,user_id,due) VALUES (?,?,?,?,?,?,?,?,?)",
                 (phone, name, now(), "sale", rest, inv["number"], f"فاتورة {inv['number']} (المدفوع {paid + float(card or 0):,.0f})", uid, due))
    num = _voucher(s, uid, "debt", phone, name, rest, inv["number"], f"المتبقي على الفاتورة {inv['number']}")
    s.db.execute("UPDATE debts SET voucher=? WHERE id=(SELECT MAX(id) FROM debts)", (num,))
    if s.setting("book_on"):                                 # every invoice's debt stands by itself
        s.db.execute("UPDATE vouchers SET balance_after=? WHERE number=?", (rest, num))
    s.log(uid, "debt_add", "invoice", inv["number"], {"phone": phone, "amount": rest})
    if commit:
        s.db.commit()
    return num


def receive(s, uid, phone, amount, note="", method="cash"):
    s.require(uid, "owner", "manager", "seller", "accountant")
    ph = ops._norm_phone(phone)
    have = owed(s, ph)
    try:
        amt = round(float(amount), 2)
    except (TypeError, ValueError):
        raise GoldError("المبلغ غير صحيح")
    if amt <= 0:
        raise GoldError("اكتب مبلغ السداد")
    if amt > have + 0.005 and not (core.past().get("late") and core.past().get("desk")):      # a seller already took it (desk.py): written as it happened
        raise GoldError(f"المبلغ أكبر من الدين الحالي ({have:,.0f} ر.ي)")
    method = "transfer" if method == "transfer" else "cash"
    c = s.one("SELECT name FROM customers WHERE phone=?", (ph,)) or {}
    s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,note,user_id,method,desk) VALUES (?,?,?,?,?,?,?,?,?)",
                 (ph, c.get("name") or "", now(), "payment", -amt, (note or "سداد")[:200], uid, method, core.past().get("desk")))
    num = _voucher(s, uid, "receipt", ph, c.get("name") or "", amt, None, note or "سداد من الدين")
    s.db.execute("UPDATE debts SET voucher=? WHERE id=(SELECT MAX(id) FROM debts)", (num,))
    s.db.execute("UPDATE vouchers SET method=? WHERE number=?", (method, num))
    s.log(uid, "debt_payment", "customer", ph, {"amount": amt, "voucher": num, "method": method})
    s.db.commit()
    return voucher(s, num)


def void_invoice_debt(s, uid, number):
    """A voided credit invoice: its unpaid part leaves the customer's debt."""
    rows = s.q("SELECT * FROM debts WHERE invoice=? AND kind='sale'", (number,))
    done = s.one("SELECT 1 FROM debts WHERE invoice=? AND kind='adjust'", (number,))
    if done:
        return
    for r in rows:
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,user_id) VALUES (?,?,?,?,?,?,?,?)",
                     (r["phone"], r["name"], now(), "adjust", -r["amount"], number, f"إلغاء الفاتورة {number}", uid))
    if rows:
        s.db.commit()


def voucher(s, number):
    v = s.one("SELECT * FROM vouchers WHERE number=?", (str(number).strip().upper(),))
    if not v:
        raise GoldError("السند غير موجود")
    u = s.one("SELECT name FROM users WHERE id=?", (v["user_id"],)) or {}
    dd = s.one("SELECT due FROM debts WHERE voucher=? AND kind='sale'", (v["number"],)) or {}
    import book
    return dict(v, bk=book.paper_of(s, v["number"]) if book.on(s) else None, due=dd.get("due") or "", kind_label=KINDS.get(v["kind"]) or {"out": "سند صرف", "pledge": "سند رهن"}.get(v["kind"], v["kind"]), user_name=u.get("name", ""), shop=s.setting("shop"),
                words=__import__("core").amount_in_words(v["amount"]), demo=s.mode == "demo")


def debtors(s, search=""):
    rows = s.q("""SELECT phone, MAX(name) name, ROUND(SUM(amount),2) owed, MAX(ts) last FROM debts GROUP BY phone HAVING ABS(SUM(amount))>0.005
                  ORDER BY owed DESC""")
    q = (search or "").strip()
    today = __import__("datetime").date.today().isoformat()
    for r in rows:
        d = s.one("SELECT MIN(due) d FROM debts WHERE phone=? AND kind='sale' AND due IS NOT NULL", (r["phone"],)) or {}
        r["due"] = d.get("d") or ""
        r["late"] = bool(r["due"] and r["due"] < today and r["owed"] > 0.005)
    return [r for r in rows if not q or q in (r["name"] or "") or q in r["phone"]]


def open_dues(s):
    """Every credit sale with a last day to pay whose customer still owes: what the site's server needs to send the reminders."""
    out = []
    for r in s.q("SELECT * FROM debts WHERE kind='sale' AND due IS NOT NULL ORDER BY due, id"):
        o = owed(s, r["phone"])
        if o > 0.005:
            out.append({"key": r["invoice"] or ("d%s" % r["id"]), "phone": r["phone"], "name": r["name"] or "", "due": r["due"],
                        "amount": round(r["amount"], 2), "owed": o})
    return out[:300]


def statement(s, phone):
    ph = ops._norm_phone(phone)
    rows = s.q("SELECT * FROM debts WHERE phone=? ORDER BY id", (ph,))
    run = 0.0
    for r in rows:
        run = round(run + r["amount"], 2)
        r["running"] = run
    c = s.one("SELECT name FROM customers WHERE phone=?", (ph,)) or {}
    return {"phone": ph, "name": c.get("name") or (rows[0]["name"] if rows else ""), "owed": run, "lines": rows[::-1], "shop": s.setting("shop")}


def statement_doc(s, phone):
    """The customer's account as a paper, a PDF or an Excel file (sheet.py), like the suppliers' one."""
    d = statement(s, phone)
    rows, day = d["lines"][::-1], now()[:10]
    plus = round(sum(r["amount"] for r in rows if r["amount"] > 0), 2)
    minus = round(-sum(r["amount"] for r in rows if r["amount"] < 0), 2)
    way = {"cash": " · نقداً", "transfer": " · تحويل"}
    return {"title": "كشف حساب عميل", "sub": "تاريخ الكشف " + day, "name": "كشف %s %s" % (d["name"] or d["phone"], day),
            "info": [("العميل", d["name"] or "—"), ("الجوال", d["phone"]), ("من", rows[0]["ts"][:10] if rows else day), ("إلى", day)],
            "head": ["التاريخ", "البيان", "السند", "عليه (ر.ي)", "سدد (ر.ي)", "الباقي عليه (ر.ي)"], "w": [15, 40, 16, 17, 17, 19], "num": {3: 0, 4: 0, 5: 0},
            "rows": [[r["ts"][:10], (r["note"] or "").replace("(", "· ").replace(")", "") + (way.get(r.get("method") or "", "") if r["kind"] == "payment" else "") + (" · موعد " + r["due"] if r.get("due") else ""),
                      r["voucher"] or "", r["amount"] if r["amount"] > 0 else None, -r["amount"] if r["amount"] < 0 else None, r["running"]] for r in rows],
            "total": ["", "المجموع", "", plus, minus, d["owed"]], "sum": [("الباقي عليه", "{:,.0f} ر.ي".format(d["owed"]))],
            "sign": ["توقيع العميل", "*"], "day": day}


def totals(s):
    r = s.one("SELECT COALESCE(SUM(amount),0) a FROM debts") or {"a": 0}
    return {"owed_total": round(r["a"], 2), "debtors": len(debtors(s))}
