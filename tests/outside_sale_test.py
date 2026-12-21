"""Gold brought from another shop (Dec 2026): the seller types the name, weight and the whole amount. The invoice reads
like any other; the money is the other shop's, so it stays out of this shop's sales, grams, drawer and reports."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, ops, reports, cards
d = tempfile.mkdtemp(); s = core.Store("demo", d)
res = []
def check(n, ok, i=''): res.append((n, bool(ok))); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:160])
owner = s.login("owner", "123456")["id"]; seller = s.login("seller", "123456")["id"]
today = s.gram_price(21, "sell")
O = lambda name, w, a: {"weighed": {"outside": True, "type": name, "weight": w, "amount": a}}

sh = ops.open_shift(s, seller, 100000)
base = ops.shift_numbers(s, ops.current_shift(s, seller))
day = core.now()[:10]
f0 = reports.figures(s, day, day)

# 1 the amount as typed, above the gold's value (gold at today's price + the rest)
amt = round(5 * today + 37777)
inv = s.create_sale(seller, [O("خاتم", 5, amt)], "أحمد علي", "", pay_method="cash")
it = inv["items"][0]
check("1 the line is the typed amount exactly", inv["total"] == amt and round(it["line_total"]) == amt, (inv["total"], amt))
check("2 the line reads like any other: the name, 21, the weight, today's gram price", it["description"] == "خاتم" and it["karat"] == 21
      and abs(it["weight"] - 5) < 1e-9 and abs(it["gram_price"] - today) < 1e-6, it)
check("3 nothing on the invoice says another shop", "محل" not in str(it["description"]) and "فرع" not in str(it["description"]))
row = s.one("SELECT outside FROM invoices WHERE number=?", (inv["number"],))
check("4 the invoice keeps the other shop's money apart", abs(row["outside"] - amt) < 1, row)
p = s.one("SELECT * FROM pieces WHERE category='outside'")
check("5 its piece is recorded as another shop's, sold, never on the site", p and p["status"] == "sold" and p["show_online"] == 0, p)
check("6 the line is marked", s.one("SELECT outside FROM invoice_items WHERE piece_id=?", (p["id"],))["outside"] == 1)

# 7 an amount below the gold's value: the gram price follows the amount, no making
low = round(4 * today * 0.8)
inv2 = s.create_sale(seller, [O("سلسلة", 4, low)], "سالم", "", pay_method="cash")
check("7 a low amount still comes out exactly as typed", inv2["total"] == low and round(inv2["items"][0]["making"]) == 0, inv2["total"])

# 8 a mixed invoice: our piece + another shop's
own = next(q for q in s.list_pieces("available") if q["making_mode"] == "gram")
amt3 = round(3 * today + 9000)
inv3 = s.create_sale(seller, [{"code": own["code"]}, O("حلق", 3, amt3)], "خالد", "", pay_method="cash")
own_total = inv3["total"] - amt3
check("8 a mixed invoice: total = our piece + the typed amount", own_total > 0 and round([i for i in inv3["items"] if i["code"] == own["code"]][0]["line_total"]) == own_total)

# 9 the shift: our sales and the drawer leave the other shop's money out
n = ops.shift_numbers(s, ops.current_shift(s, seller))
check("9 sales amount leaves it out", round(n["sales_amount"] - base["sales_amount"]) == own_total, (n["sales_amount"], own_total))
check("10 expected drawer leaves it out", round(n["expected_now"] - base["expected_now"]) == own_total, n)
check("11 grams sold leave it out", abs(n["grams"] - base["grams"] - own["weight"]) < 0.02, n["grams"])
check("12 the withdrawn amount is there for the note", round(n["outside"]) == amt + low + amt3, n["outside"])
check("13 invoices only of another shop's gold are not counted as ours", n["sales_n"] - base["sales_n"] == 1, n["sales_n"])
ds = ops.day_status(s, seller)
check("14 close-day drawer step gets the withdrawn amount", round(ds["outside"]) == amt + low + amt3 and ds["expected_cash"] == n["expected_now"], ds)
closed = ops.close_shift(s, seller, n["expected_now"])
note = s.one("SELECT body FROM notifications WHERE kind='shift' ORDER BY rowid DESC LIMIT 1")["body"]
check("15 the shift report says how much went to another shop", "انسحب لمحل آخر" in note and f"{amt + low + amt3:,.0f}" in note, note)

# 16 reports
f = reports.figures(s, day, day)
check("16 report amount = only our sales", round(f["amount"] - f0["amount"]) == own_total, (f["amount"], own_total))
check("17 report cash = only our sales", round(f["cash"] - f0["cash"]) == own_total)
check("18 report grams = only our pieces", abs(f["grams"] - f0["grams"] - own["weight"]) < 0.02)
r = reports.report(s, "day", day)
check("19 kinds sold leave it out", not any(k["kind"] in ("خاتم", "سلسلة", "حلق") and k["n"] and k["amount"] in (amt, low, amt3) for k in r["kinds"]), r["kinds"])
db = s.dashboard()
own_today = s.one("SELECT COALESCE(SUM(total-outside),0) t FROM invoices WHERE kind='sale' AND status='ok' AND created_at>=?", (day,))["t"]
check("20 the dashboard leaves it out", round(db["sales"]["amount"]) == round(own_today) and abs(db["grams_sold"] - f["grams"]) < 0.02, (db["sales"], own_today))
own_g = s.one("""SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                 WHERE i.kind='sale' AND i.status='ok' AND ii.outside=0""")["g"]
check("21 the restock count leaves it out", abs(ops.grams_since(s, None) - round(own_g, 2)) < 0.01, (ops.grams_since(s, None), own_g))

# 22 refusals
for name, w, a, why in (("", 3, 1000, "name"), ("خاتم", 0, 1000, "weight"), ("خاتم", 3, 0, "amount")):
    try:
        s.create_sale(owner, [O(name, w, a)], "عميل", ""); check(f"22 refused without {why}", False)
    except core.GoldError:
        check(f"22 refused without {why}", True)
try:
    s.exchange_lookup(p["code"]); check("23 another shop's piece can't be exchanged here", False)
except core.GoldError as e:
    check("23 another shop's piece can't be exchanged here", "محل آخر" in str(e), e)

# 24 a VIP card takes nothing off another shop's money
try:
    real_find = cards.find
    cards.find = lambda _s, raw: {"kind": "vip", "status": "active", "discount_pct": 50, "number": "V1"}
    _, cap = cards.vip_cap(s, "x", [O("خاتم", 5, amt)])
    cards.find = real_find
    check("24 a VIP card takes nothing off it", cap == 0, cap)
except Exception as e:
    check("24 a VIP card takes nothing off it", False, e)

# 25 the server's copy (the sale arriving through the sync) keeps it apart too
d2 = tempfile.mkdtemp(); srv = core.Store("demo", d2)
so = srv.login("owner", "123456")["id"]
pc = srv.add_piece(so, "خاتم", 21, 5, "fixed", it["making"], srv.branches()[0]["id"], "outside", None, "من محل آخر", False, "", [], code="OUT1")
si = srv.create_sale(so, [{"code": "OUT1", "gram_price": it["gram_price"], "making_total": it["making"]}], "أحمد علي", "", synced=True)
check("25 the server's invoice has the same total", si["total"] == amt, si["total"])
check("26 the server keeps it out of its figures", abs(srv.one("SELECT outside FROM invoices WHERE number=?", (si["number"],))["outside"] - amt) < 1
      and srv.one("SELECT outside FROM invoice_items WHERE invoice_id=(SELECT id FROM invoices WHERE number=?)", (si["number"],))["outside"] == 1)
check("27 no «photos needed» notice for it on the server", not srv.one("SELECT 1 FROM notifications WHERE kind='piece' AND ref='OUT1'"))

# 27b voiding an invoice: the other shop's gold goes back to that shop, never onto our shelf (stocktake, cashier list)
iv = s.create_sale(owner, [O("خاتم", 2, 120000)], "عميل", "")
pid_ = s.one("SELECT piece_id FROM invoice_items WHERE invoice_id=(SELECT id FROM invoices WHERE number=?)", (iv["number"],))["piece_id"]
s.void_invoice(owner, iv["number"], "غلط")
check("27b a voided other-shop line never comes back as our piece", s.one("SELECT status FROM pieces WHERE id=?", (pid_,))["status"] == "inactive")
# 27c a refused invoice leaves nothing: not a half-made piece, not a used number (two other-shop lines, refused after them)
n_p, seq_p, seq_i = s.one("SELECT COUNT(*) n FROM pieces")["n"], s.setting("piece_seq"), s.setting("invoice_seq")
try:
    s.create_sale(owner, [O("خاتم", 2, 120000), O("حلق", 1, 60000), {"code": "NOPE-0"}], "عميل", ""); check("27c refused", False)
except core.GoldError:
    check("27c a refused invoice leaves nothing behind (pieces, codes, numbers)", s.one("SELECT COUNT(*) n FROM pieces")["n"] == n_p
          and s.setting("piece_seq") == seq_p and s.setting("invoice_seq") == seq_i, (s.one("SELECT COUNT(*) n FROM pieces")["n"], n_p))
n_p = s.one("SELECT COUNT(*) n FROM pieces")["n"]
try:
    s.create_sale(owner, [{"weighed": {"type": "خاتم", "weight": 2, "making_mode": "gram", "making_value": 100}},
                          {"weighed": {"type": "حلق", "weight": 1, "making_mode": "gram", "making_value": 100}}, {"code": "NOPE-0"}], "عميل", "")
except core.GoldError:
    check("27d the same for «بيع بالوزن» (it used to leave the first piece on the shelf)", s.one("SELECT COUNT(*) n FROM pieces")["n"] == n_p)

# 28 an older database gets the new columns
cols = {r[1] for r in s.db.execute("PRAGMA table_info(invoices)")} & {r[1] for r in s.db.execute("PRAGMA table_info(invoice_items)")}
check("28 the new columns are there", "outside" in cols)

# 29 the screen
ui = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "index.html"), encoding="utf-8").read()
check("29 the cashier has «من محل آخر» and sends the typed amount", 'onclick="outsideModal()"' in ui and "outside:true,type:c.title,weight:c.weight,amount:c.amount" in ui)
import guide
check("30 the shop assistant's guide knows it", any(g["key"] == "outside" for g in guide.GUIDE))

ok = sum(1 for _, x in res if x)
print("SUMMARY", ok, "/", len(res)); sys.exit(0 if ok == len(res) else 1)
