"""The owner's nightly report on Telegram: today's sales, the most wanted pieces, pieces older than two months. No offers."""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import guard, owner_report, core
k = kit()
s = k.store
day = guard.local().date().isoformat()
b = s.branches()[0]["id"]
pcs = s.q("SELECT id,code,weight FROM pieces WHERE status='available' ORDER BY code")
for i, p in enumerate(pcs[:2]):
    iid = core.new_id()
    s.db.execute("""INSERT INTO invoices (id,number,kind,branch_id,user_id,subtotal,total,signature,status,created_at)
                    VALUES (?,?,'sale',?,?,?,?,'x','ok',?)""", (iid, f"T{i}", b, k.owner, 100000, 100000, day + " 12:00:00"))
    s.db.execute("""INSERT INTO invoice_items (id,invoice_id,piece_id,description,karat,weight,base_gram_price,gram_price,line_total)
                    VALUES (?,?,?,?,21,?,1,1,100000)""", (core.new_id(), iid, p["id"], "x", p["weight"]))
old = pcs[5]["code"]
s.db.execute("UPDATE pieces SET created_at='2026-01-01 10:00:00' WHERE code=?", (old,))
s.db.commit()
class FakeAnalytics:
    def _q(self, sql, args=()):
        if "piece_view" in sql:
            return [{"code": pcs[3]["code"], "n": 40}, {"code": pcs[4]["code"], "n": 9}]
        return [{"code": pcs[4]["code"], "n": 12}]
t = owner_report.build(s, FakeAnalytics(), day)
check("1 sales: 2 invoices, amount and grams", "2 فاتورة" in t and "200,000" in t and "جم" in t, t)
check("2 most wanted pieces with views and saves (saves weigh more)", t.index(pcs[4]["code"]) < t.index(pcs[3]["code"]) and "40 شاف" in t and "12 حفظ" in t, t)
check("3 pieces older than two months are listed", "أكثر من شهرين" in t and old in t, t)
check("4 one shop: no branch names, no offer suggestions", "فرع" not in t and "عرض" not in t and "خصم" not in t, t)
sent = []
send = lambda x, btn: sent.append(x)
k.app.analytics = FakeAnalytics()
at = lambda h, m: dt.datetime.fromisoformat(f"{day}T{h:02d}:{m:02d}:00+00:00").timestamp() - guard.TZ * 3600
check("5 not before 22:30", not guard.owner_report(k.app, at(21, 0), send))
check("6 at 22:30 the owner gets it", guard.owner_report(k.app, at(22, 35), send) and sent and "تقرير اليوم" in sent[-1])
check("7 once a day", not guard.owner_report(k.app, at(23, 0), send))
s.set_setting("owner_report_day", None); s.set_setting("features_off", ["report"])
check("8 switched off from Telegram: nothing", not guard.owner_report(k.app, at(23, 0), send))
done()
