"""Hard test (Dec 2026): 1,500 random invoices mixing the shop's own pieces (with making discounts), gold from another shop,
customers' old gold taken off, discounts, every way of paying, refused invoices and voids. After every step the books must
hold: each other-shop line is exactly the typed amount, its money is never in the shop's sales, grams, reports or drawer,
and a refused invoice leaves nothing behind."""
import os, random, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, ops, reports
random.seed(20261221)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
s = core.Store("demo", tempfile.mkdtemp())
own = s.login("owner", "123456")["id"]
s.set_prices(own, 52000, 50000)
br = s.branches()[0]["id"]
for k in range(700):
    s.add_piece(own, random.choice(["خاتم", "سلسلة", "أسورة", "حلق", "عقد"]), 21, round(random.uniform(0.8, 70), 2),
                random.choice(["gram", "fixed"]), random.choice([2500, 3500, 6000, 25000, 90000]), br, "new", None, "", True, "", [])
opening = 500000
ops.open_shift(s, own, opening)
day = core.now()[:10]
typed, refused, made, voided, bad_exact = [], 0, 0, 0, []
for n in range(1500):
    avail = s.q("SELECT code, making_mode, making_value FROM pieces WHERE status='available' AND category NOT IN ('outside','weighed') ORDER BY RANDOM() LIMIT 3")
    items, outs = [], []
    for p in avail[:random.choice([0, 1, 1, 2, 3])]:
        mk = None
        if random.random() < .3:
            mk = round(p["making_value"] * random.uniform(.5, 1), 2)
        items.append({"code": p["code"], "making": mk})
    for _ in range(random.choice([0, 0, 1, 1, 2])):
        w = round(random.uniform(0.3, 80), 3)
        a = random.choice([random.randint(1, 50_000_000), round(w * 52000 * random.uniform(.6, 1.6))])
        items.append({"weighed": {"outside": True, "type": random.choice(["خاتم", "حلق خليجي", "سلسلة"]), "weight": w, "amount": a}})
        outs.append(a)
    if random.random() < .05:
        items.append({"weighed": {"outside": True, "type": "", "weight": 2, "amount": 1000}})          # no name: must be refused
    trade = [{"karat": 21, "weight": round(random.uniform(.5, 30), 2), "gram_price": None}] if random.random() < .2 else None
    adj = -random.randint(1, 20000) if random.random() < .15 else 0
    before = (s.one("SELECT COUNT(*) n FROM pieces")["n"], s.one("SELECT COUNT(*) n FROM invoices")["n"])
    try:
        inv = s.create_sale(own, items, "عميل %d" % n, "", adj, "خصم" if adj else "", 0,
                            random.choice(["cash", "cash", "transfer", "mixed", None]), trade_in=trade)
        made += 1
        lines = [i for i in inv["items"] if s.one("SELECT outside FROM invoice_items WHERE id=?", (i["id"],))["outside"]]
        got = sorted(round(i["line_total"]) for i in lines)
        if got != sorted(round(x) for x in outs):
            bad_exact.append((inv["number"], got, outs))
        typed.append(sum(outs))
        if random.random() < .07:
            s.void_invoice(own, inv["number"], "تجربة إلغاء"); voided += 1
    except core.GoldError:
        refused += 1
        after = (s.one("SELECT COUNT(*) n FROM pieces")["n"], s.one("SELECT COUNT(*) n FROM invoices")["n"])
        if after != before:
            check("refused invoice left something behind (#%d)" % n, False, (before, after)); break
check("1 %d invoices made, %d refused, %d voided" % (made, refused, voided), made > 1000 and refused > 10 and voided > 20)
check("2 every other-shop line is exactly the typed amount", not bad_exact, bad_exact[:3])
q = lambda sql, *a: s.one(sql, a)
inv_out = q("SELECT COALESCE(SUM(outside),0) t FROM invoices WHERE kind='sale'")["t"]
line_out = q("SELECT COALESCE(SUM(ii.line_total),0) t FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE i.kind='sale' AND ii.outside=1")["t"]
check("3 each invoice's other-shop total = its other-shop lines", abs(inv_out - line_out) < 1, (inv_out, line_out))
check("4 refused invoices left no other-shop piece behind (pieces = lines)",
      q("SELECT COUNT(*) n FROM pieces WHERE category='outside'")["n"] == q("SELECT COUNT(*) n FROM invoice_items WHERE outside=1")["n"])
ok_sales = "kind='sale' AND status='ok' AND substr(created_at,1,10)=?"
want_amount = q(f"SELECT COALESCE(SUM(total-outside),0) t FROM invoices WHERE {ok_sales}", day)["t"]
want_cash = q(f"SELECT COALESCE(SUM(total-outside),0) t FROM invoices WHERE {ok_sales} AND (pay_method IS NULL OR pay_method='cash')", day)["t"]
want_g = q("""SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
              WHERE i.kind='sale' AND i.status='ok' AND ii.outside=0 AND substr(i.created_at,1,10)=?""", day)["g"]
f = reports.figures(s, day, day)
check("5 report amount = sales minus the other shop's money (voids out)", abs(f["amount"] - want_amount) < 1, (f["amount"], want_amount))
check("6 report cash and grams likewise", abs(f["cash"] - want_cash) < 1 and abs(f["grams"] - want_g) < .01, (f["cash"], want_cash, f["grams"], want_g))
only_out = q(f"""SELECT COUNT(*) n FROM invoices i WHERE {ok_sales.replace('kind', 'i.kind').replace('status', 'i.status').replace('created_at', 'i.created_at')}
                 AND NOT EXISTS (SELECT 1 FROM invoice_items x WHERE x.invoice_id=i.id AND x.outside=0) AND i.total=i.outside""", day)["n"]
check("7 invoices that are only another shop's gold are not counted", f["invoices"] == q(f"SELECT COUNT(*) n FROM invoices WHERE {ok_sales}", day)["n"] - only_out,
      (f["invoices"], only_out))
sh = ops.shift_numbers(s, ops.current_shift(s, own))
t0 = ops.current_shift(s, own)["opened_at"]
want_cash = q("SELECT COALESCE(SUM(total-outside),0) t FROM invoices WHERE kind='sale' AND status='ok' AND created_at>=? AND (pay_method IS NULL OR pay_method='cash')", t0)["t"]
buys = q("SELECT COALESCE(SUM(total),0) t FROM invoices WHERE kind='purchase' AND status='ok' AND created_at>=?", t0)["t"]
check("8 the drawer = opening + the shop's own cash − buys", abs(sh["expected_now"] - (opening + want_cash - buys)) < 1, (sh["expected_now"], opening + want_cash - buys))
check("9 withdrawn for other shops = their money on invoices still standing",
      abs(sh["outside"] - q("SELECT COALESCE(SUM(outside),0) t FROM invoices WHERE kind='sale' AND status='ok' AND created_at>=?", t0)["t"]) < 1)
check("10 no other-shop piece ever back on the shelf (voids included)",
      not q("SELECT 1 x FROM pieces WHERE category='outside' AND status='available' AND id IN (SELECT piece_id FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE i.status='ok')")
      and not q("SELECT 1 x FROM pieces WHERE category='outside' AND show_online=1"))
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
