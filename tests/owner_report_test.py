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
import pos_sync
at = lambda d, h: dt.datetime.fromisoformat(f"{d}T{h:02d}:00:00+00:00").timestamp() - guard.TZ * 3600
yday = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
s.set_setting("owner_report_day", yday)
check("5 no stocktake yet: nothing, even late at night", not guard.owner_report(k.app, at(day, 23), send))
key = pos_sync.keys(k.store, k.owner)[0]["key"]
pos_sync.sync(s, {"key": key, "notices": [{"id": "st1", "kind": "stocktake", "title": "✅ انتهى الجرد", "body": "", "ts": day + " 23:40:00"}]})
check("6 the stocktake comes in: the report goes right after, whatever the hour", guard.owner_report(k.app, at(day, 23), send) and "تقرير اليوم" in sent[-1] and day in sent[-1])
check("7 once only", not guard.owner_report(k.app, at(day, 23), send))
nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
nxt2 = (dt.date.fromisoformat(day) + dt.timedelta(days=2)).isoformat()
check("8 a day with no stocktake: the report still comes at 9 the next morning, saying so",
      not guard.owner_report(k.app, at(nxt2, 8), send) and guard.owner_report(k.app, at(nxt2, 10), send) and nxt in sent[-1] and "الجرد ما انعمل" in sent[-1], sent[-1:])
s.set_setting("features_off", ["report"]); s.set_setting("owner_report_due", nxt2)
check("9 switched off from Telegram: nothing", not guard.owner_report(k.app, at(nxt2, 23), send))
done()
