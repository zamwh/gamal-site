"""Reports (Dec 2026): one day, a month, a year, or any range — grams, amounts, invoices, how they were paid, scrap bought,
the kinds sold, the comparison with the period before, and the log day by day (or month by month)."""
import datetime as dt
import json
import calendar
from core import OWN_TOTAL, OWN_N, OWN_ITEM     # gold from another shop is that shop's money: never in these figures


def _n(v):
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def figures(s, a, b):
    w = "substr(created_at,1,10) BETWEEN ? AND ?"
    sale = s.one(f"""SELECT {OWN_N} n, COALESCE(SUM({OWN_TOTAL}),0) amount,
                     COALESCE(SUM(CASE WHEN pay_method IS NULL OR pay_method='cash' THEN {OWN_TOTAL} END),0) cash,
                     COALESCE(SUM(CASE WHEN pay_method IN ('transfer','mixed') THEN {OWN_TOTAL} END),0) transfer,
                     COALESCE(SUM(CASE WHEN pay_method='credit' THEN {OWN_TOTAL} END),0) credit,
                     COALESCE(SUM(CASE WHEN pay_method='gift' THEN {OWN_TOTAL} END),0) gift
                     FROM invoices WHERE kind='sale' AND status='ok' AND {w}""", (a, b))
    g = s.one(f"""SELECT COALESCE(SUM(ii.weight),0) grams, COALESCE(SUM(ii.making_discount),0) disc, COUNT(*) pieces FROM invoice_items ii
                 JOIN invoices i ON i.id=ii.invoice_id WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND substr(i.created_at,1,10) BETWEEN ? AND ?""", (a, b))
    buy = s.one(f"""SELECT COUNT(*) n, COALESCE(SUM(total),0) amount,
                    COALESCE((SELECT SUM(ii.weight) FROM invoice_items ii JOIN invoices j ON j.id=ii.invoice_id
                              WHERE j.kind='purchase' AND j.status='ok' AND substr(j.created_at,1,10) BETWEEN ? AND ?),0) grams
                    FROM invoices WHERE kind='purchase' AND status='ok' AND {w}""", (a, b, a, b))
    void = s.one(f"SELECT COUNT(*) n FROM invoices WHERE kind='sale' AND status='void' AND {w}", (a, b))
    try:                                     # Dec 2026: the customers' old gold taken against sales counts as scrap bought too
        tr = s.one("""SELECT COUNT(DISTINCT t.invoice_id) n, COALESCE(SUM(t.line_total),0) amount, COALESCE(SUM(t.weight),0) grams
                      FROM trade_ins t JOIN invoices i ON i.id=t.invoice_id WHERE i.status='ok' AND substr(i.created_at,1,10) BETWEEN ? AND ?""", (a, b))
    except Exception:
        tr = {"n": 0, "amount": 0, "grams": 0}
    return {"invoices": sale["n"], "amount": _n(sale["amount"]), "grams": round(float(g["grams"] or 0), 3), "pieces": g["pieces"],
            "cash": _n(sale["cash"]), "transfer": _n(sale["transfer"]), "credit": _n(sale["credit"]), "gift": _n(sale["gift"]),
            "making_discount": _n(g["disc"]), "voided": void["n"],
            "scrap_bought": {"invoices": buy["n"] + tr["n"], "amount": _n((buy["amount"] or 0) + (tr["amount"] or 0)),
                             "grams": round(float(buy["grams"] or 0) + float(tr["grams"] or 0), 3)},
            "trade_in": {"invoices": tr["n"], "amount": _n(tr["amount"]), "grams": round(float(tr["grams"] or 0), 3)}}


def bounds(period, anchor=None, date_to=None):
    """(from, to, previous from, previous to, title) for a day / month / year / range around `anchor` (YYYY-MM-DD)."""
    try:
        d = dt.date.fromisoformat(str(anchor)[:10])
    except (TypeError, ValueError):
        d = dt.date.today()
    if period == "month":
        a = d.replace(day=1)
        b = d.replace(day=calendar.monthrange(d.year, d.month)[1])
        pb = a - dt.timedelta(days=1)
        pa = pb.replace(day=1)
    elif period == "year":
        a, b = d.replace(month=1, day=1), d.replace(month=12, day=31)
        pa, pb = a.replace(year=a.year - 1), b.replace(year=b.year - 1)
    elif period == "range":
        try:
            e = dt.date.fromisoformat(str(date_to)[:10])
        except (TypeError, ValueError):
            e = d
        a, b = min(d, e), max(d, e)
        span = (b - a).days + 1
        pa, pb = a - dt.timedelta(days=span), a - dt.timedelta(days=1)
    else:
        a = b = d
        pa = pb = d - dt.timedelta(days=1)
    return a.isoformat(), b.isoformat(), pa.isoformat(), pb.isoformat()


def report(s, period="day", anchor=None, date_to=None):
    a, b, pa, pb = bounds(period, anchor, date_to)
    span = (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days + 1
    group = "day" if span <= 62 else "month" if span <= 800 else "year"
    n = {"day": 10, "month": 7, "year": 4}[group]
    log = s.q(f"""SELECT substr(i.created_at,1,{n}) k, COUNT(DISTINCT i.id) invoices, ROUND(COALESCE(SUM(ii.line_total),0),2) amount,
                  ROUND(COALESCE(SUM(ii.weight),0),3) grams FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id
                  WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND substr(i.created_at,1,10) BETWEEN ? AND ? GROUP BY k ORDER BY k""", (a, b))
    buys = {r["k"]: r for r in s.q(f"""SELECT substr(i.created_at,1,{n}) k, ROUND(COALESCE(SUM(ii.weight),0),3) grams, ROUND(SUM(i.total),2) amount
                  FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id WHERE i.kind='purchase' AND i.status='ok'
                  AND substr(i.created_at,1,10) BETWEEN ? AND ? GROUP BY k""", (a, b))}
    for r in log:
        r["scrap_grams"] = (buys.get(r["k"]) or {}).get("grams") or 0
    for k, r in buys.items():
        if not any(x["k"] == k for x in log):
            log.append({"k": k, "invoices": 0, "amount": 0, "grams": 0, "scrap_grams": r["grams"]})
    log.sort(key=lambda r: r["k"])
    kinds = s.q(f"""SELECT COALESCE(p.type, ii.description) kind, COUNT(*) n, ROUND(SUM(ii.weight),3) grams, ROUND(SUM(ii.line_total),2) amount
                   FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id LEFT JOIN pieces p ON p.id=ii.piece_id
                   WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND substr(i.created_at,1,10) BETWEEN ? AND ?
                   GROUP BY kind ORDER BY grams DESC LIMIT 10""", (a, b))
    return {"period": period, "from": a, "to": b, "prev_from": pa, "prev_to": pb, "group": group,
            "cur": figures(s, a, b), "prev": figures(s, pa, pb), "log": log, "kinds": kinds}


# ------------------------------------------------------------------ «التقارير» (Dec 2026): pick the day from a list, then the kind
KINDS = ("sales", "buys", "counts", "drawer", "sup", "disc", "cuts")


def discounts(s, a, b):
    """Every discount given between two days, whoever gave it (the owner too): on which piece, how much, on which invoice."""
    rows = s.q("""SELECT i.number, i.created_at, i.customer_name, u.name who, p.code, COALESCE(p.title, p.type, ii.description) title, ii.weight, ii.std_making, ii.making,
                         ii.making_discount off, '' why
                  FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN users u ON u.id=i.user_id LEFT JOIN pieces p ON p.id=ii.piece_id
                  WHERE i.kind='sale' AND i.status='ok' AND ii.making_discount>0 AND substr(i.created_at,1,10) BETWEEN ? AND ?""", (a, b))
    rows += s.q("""SELECT i.number, i.created_at, i.customer_name, u.name who, '' code, 'على الفاتورة كلها' title, NULL weight, NULL std_making, NULL making,
                          -i.adjust_amount off, COALESCE(i.adjust_reason,'') why
                   FROM invoices i JOIN users u ON u.id=i.user_id WHERE i.kind='sale' AND i.status='ok' AND i.adjust_amount<0
                   AND COALESCE(i.adjust_reason,'')<>'فرق بيع بدون اتصال' AND substr(i.created_at,1,10) BETWEEN ? AND ?""", (a, b))
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:500]


def by_who(rows):
    """[[name, how many, how much]], the most first."""
    out = {}
    for r in rows:
        x = out.setdefault(r["who"], [r["who"], 0, 0])
        x[1] += 1
        x[2] += r["off"]
    return sorted(out.values(), key=lambda x: -x[2])


def day_list(s, period="day", limit=90):
    """The days (or months, or years) with something in them, the newest first, with a word on each; today is always there."""
    n = {"month": 7, "year": 4}.get(period, 10)
    out = {}

    def row(k):
        return out.setdefault(k, {"k": k, "sales": 0, "grams": 0, "amount": 0, "buys": 0, "count": None, "missing": 0, "sup": 0})
    row(dt.date.today().isoformat()[:n])
    for r in s.q(f"""SELECT substr(i.created_at,1,{n}) k, COUNT(DISTINCT i.id) c, ROUND(SUM(ii.weight),2) g, SUM(ii.line_total) a FROM invoices i
                     JOIN invoice_items ii ON ii.invoice_id=i.id WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} GROUP BY k ORDER BY k DESC LIMIT ?""", (limit,)):
        row(r["k"]).update(sales=r["c"], grams=r["g"] or 0, amount=r["a"] or 0)
    for r in s.q(f"SELECT substr(created_at,1,{n}) k, COUNT(*) c FROM invoices WHERE kind='purchase' AND status='ok' GROUP BY k ORDER BY k DESC LIMIT ?", (limit,)):
        row(r["k"])["buys"] = r["c"]
    for r in s.q(f"SELECT substr(ts,1,{n}) k, COUNT(*) c FROM supplier_tx GROUP BY k ORDER BY k DESC LIMIT ?", (limit,)):
        row(r["k"])["sup"] = r["c"]
    for r in s.q("SELECT started_at, status, result FROM stocktakes ORDER BY started_at DESC LIMIT ?", (limit * 3,)):
        x = row(r["started_at"][:n])
        if x["count"] is None:
            x["count"] = r["status"]
            z = (json.loads(r["result"]) or {}) if r["result"] else {}
            x["missing"] = len(z.get("missing") or []) + int(z.get("short") or 0)
    for r in s.q(f"SELECT DISTINCT substr(opened_at,1,{n}) k FROM shifts ORDER BY k DESC LIMIT ?", (limit,)):
        row(r["k"])
    return sorted(out.values(), key=lambda x: x["k"], reverse=True)[:limit]


def counts(s, a=None, b=None, limit=60):
    """The stocktakes between two days (none given: the latest one): what was expected, found, missing by name, the strange labels."""
    import ops
    ids = (s.q("SELECT id FROM stocktakes WHERE substr(started_at,1,10) BETWEEN ? AND ? ORDER BY started_at DESC LIMIT ?", (a, b, limit)) if a
           else s.q("SELECT id FROM stocktakes ORDER BY started_at DESC LIMIT 1"))
    rows = []
    for r in ids:
        t = ops.stocktake_get(s, r["id"])
        res = t.get("result") if t["status"] == "closed" and isinstance(t.get("result"), dict) else t
        u = s.one("SELECT name FROM users WHERE id=?", (t.get("user_id"),)) or {}
        mins = None
        try:
            end = t.get("closed_at") or dt.datetime.now().isoformat(sep=" ", timespec="seconds")
            mins = int((dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(t["started_at"])).total_seconds() // 60)
        except Exception:
            pass
        rows.append({"id": t["id"], "open": t["status"] != "closed", "started_at": t["started_at"], "closed_at": t.get("closed_at"),
                     "by": u.get("name") or "", "minutes": mins, "expected_n": res.get("expected_n"), "found_n": res.get("found_n"),
                     "expected_g": res.get("expected_g"), "found_g": res.get("found_g"),
                     "missing": [{"code": m.get("code"), "title": m.get("title") or m.get("type") or "", "weight": m.get("weight")}
                                 for m in (res.get("missing") or [])][:200],
                     "missing_n": len(res.get("missing") or []) + int(res.get("short") or 0),
                     "kinds": [{k: x.get(k) for k in ("k", "exp", "got", "diff", "ok")} for x in res.get("kinds") or []],
                     "extra": [{"code": x.get("code"), "why": x.get("why")} for x in (res.get("extra") or [])][:50]})
    return rows


def detail(s, kind, a, b, owner=False):
    """One kind of report between two days, row by row."""
    if kind == "sales":
        return s.q(f"""SELECT i.number, i.created_at, i.customer_name, i.customer_phone, i.pay_method, i.status, {OWN_TOTAL} AS total, u.name AS user_name,
                       (SELECT ROUND(COALESCE(SUM(ii.weight),0),3) FROM invoice_items ii WHERE ii.invoice_id=i.id AND {OWN_ITEM}) grams,
                       (SELECT GROUP_CONCAT(ii.description, '، ') FROM invoice_items ii WHERE ii.invoice_id=i.id) what
                       FROM invoices i JOIN users u ON u.id=i.user_id WHERE i.kind='sale' AND substr(i.created_at,1,10) BETWEEN ? AND ?
                       ORDER BY i.created_at DESC LIMIT 500""", (a, b))
    if kind == "buys":
        import seller_id
        return seller_id.purchases(s, a, b, 500)
    if kind == "counts":
        return counts(s, a, b)
    if kind == "disc":
        return discounts(s, a, b)
    if kind == "cuts":
        return s.q("""SELECT c.ts, c.kind, c.karat, c.grams, c.note, u.name who, i.number FROM cuts c LEFT JOIN users u ON u.id=c.user_id LEFT JOIN invoices i ON i.id=c.invoice_id
                      WHERE substr(c.ts,1,10) BETWEEN ? AND ? ORDER BY c.ts DESC, c.rowid DESC LIMIT 500""", (a, b))
    if kind == "sup":
        return s.q("""SELECT t.ts, t.kind, t.karat, t.grams, t.amount, t.note, p.name FROM supplier_tx t JOIN suppliers p ON p.id=t.supplier_id
                      WHERE substr(t.ts,1,10) BETWEEN ? AND ? ORDER BY t.ts DESC LIMIT 500""", (a, b))
    if kind == "drawer":
        import ops
        rows = []
        for r in s.q("""SELECT sh.*, u.name AS user_name FROM shifts sh JOIN users u ON u.id=sh.user_id WHERE substr(sh.opened_at,1,10) BETWEEN ? AND ?
                        ORDER BY sh.opened_at DESC LIMIT 200""", (a, b)):
            n = ops.shift_numbers(s, r)
            x = {"user_name": r["user_name"], "opened_at": r["opened_at"], "closed_at": r["closed_at"], "sales_n": n["sales_n"], "sales_amount": n["sales_amount"],
                 "grams": n["grams"], "buys_amount": n["buys_amount"]}
            if owner and r["closed_at"]:             # the drawer's own numbers stay off the screen; the owner sees how it came out
                x["diff"] = round(float(r["counted_cash"] or 0) - float(r["expected_cash"] or 0))
            rows.append(x)
        return rows
    raise ValueError("نوع التقرير غير معروف")


def sheet_doc(s, kind, a, b, owner=False):
    """One report as a printed page, a PDF or an Excel file (sheet.py)."""
    import ops
    rows = detail(s, kind, a, b, owner)
    when = a if a == b else a + " إلى " + b
    d = {"info": [("الفترة", when)], "sub": "تاريخ التقرير " + dt.date.today().isoformat(), "total": None}

    def tot(i):
        return round(sum(float(r[i] or 0) for r in d["rows"]), 2)
    if kind == "sales":
        ok = [r for r in rows if r["status"] == "ok" and r["total"]]
        d.update(title="تقرير البيع", head=["الفاتورة", "الوقت", "العميل", "القطع", "الوزن (جم)", "المبلغ (ر.ي)"], w=[14, 20, 22, 32, 13, 18], num={4: 2, 5: 0},
                 rows=[[r["number"], r["created_at"][:16], r["customer_name"] or "", r["what"] or "", r["grams"], r["total"]] for r in ok])
        d["total"] = ["المجموع", "", "%d فاتورة" % len(ok), "", tot(4), tot(5)]
        d["sum"] = [("المبيعات", "{:,.0f} ر.ي".format(tot(5))), ("الجرامات", "{:,.2f} جم".format(tot(4))), ("الفواتير", str(len(ok)))]
    elif kind == "buys":
        ok = [r for r in rows if r["status"] == "ok"]
        d.update(title="تقرير شراء الذهب", head=["السند", "الوقت", "البائع", "الجوال", "الوزن (جم)", "المبلغ (ر.ي)"], w=[14, 20, 28, 18, 14, 18], num={4: 2, 5: 0},
                 rows=[[r["number"], r["created_at"][:16], r["customer_name"] or "", r["customer_phone"] or "", r["grams"], r["total"]] for r in ok])
        d["total"] = ["المجموع", "", "%d سند" % len(ok), "", tot(4), tot(5)]
        d["sum"] = [("الشراء", "{:,.0f} ر.ي".format(tot(5))), ("الجرامات", "{:,.2f} جم".format(tot(4)))]
    elif kind == "disc":
        d.update(title="تقرير الخصومات", head=["الفاتورة", "الوقت", "من أجراه", "القطعة", "الوزن (جم)", "الخصم (ر.ي)"], w=[14, 19, 22, 38, 14, 18], num={4: 2, 5: 0},      # the making itself is on no paper
                 rows=[[r["number"], r["created_at"][:16], r["who"], ((r["code"] or "") + " " + (r["title"] or "") + (" · " + r["why"] if r["why"] else "")).strip(), r["weight"], r["off"]] for r in rows])
        d["total"] = ["المجموع", "", "%d خصم" % len(rows), "", None, tot(5)]
        d["sum"] = [(n, "{:,.0f} ر.ي".format(m)) for n, _, m in by_who(rows)[:6]]
    elif kind == "cuts":
        import cuts
        d.update(title="حركة القصات", head=["الوقت", "الحركة", "الوزن (جم)", "الفاتورة", "القطعة أو الملاحظة", "الموظف"], w=[19, 14, 13, 14, 28, 22], num={2: 2},
                 rows=[[r["ts"][:16], cuts.KINDS.get(r["kind"], ""), r["grams"], r["number"] or "", r["note"] or "", r["who"] or ""] for r in rows])
    elif kind == "sup":
        d.update(title="حركات الموردين", head=["التاريخ", "المورد", "الحركة", "الوزن (جم)", "المبلغ (ر.ي)", "ملاحظة"], w=[14, 24, 24, 13, 17, 24], num={3: 2, 4: 0},
                 rows=[[r["ts"][:10], r["name"], ops.SUP_KINDS.get(r["kind"], r["kind"]), r["grams"] or None, r["amount"] or None, r["note"] or ""] for r in rows])
    elif kind == "drawer":
        def out(r):
            v = r.get("diff")
            return "" if v is None else "مطابق" if abs(v) < 1 else ("زيادة " if v > 0 else "عجز ") + "{:,.0f}".format(abs(v))
        d.update(title="تقرير الورديات", head=["الموظف", "فتح", "قفل", "الفواتير", "الجرامات", "المبيعات (ر.ي)"] + (["الدرج"] if owner else []),
                 w=[22, 20, 20, 10, 13, 18] + ([18] if owner else []), num={3: 0, 4: 2, 5: 0},
                 rows=[[r["user_name"], r["opened_at"][:16], (r["closed_at"] or "مفتوحة")[:16], r["sales_n"], r["grams"], r["sales_amount"]] + ([out(r)] if owner else []) for r in rows])
    else:
        d.update(title="تقرير الجرد", head=["البداية", "النهاية", "أجراه", "المفروض", "الموجود", "الناقص", "القطع الناقصة"], w=[19, 19, 18, 11, 11, 10, 34], num={3: 0, 4: 0, 5: 0},
                 rows=[[r["started_at"][:16], (r["closed_at"] or "مفتوح")[:16], r["by"], r["expected_n"], r["found_n"], r["missing_n"], "، ".join(m["code"] or "" for m in r["missing"][:12])] for r in rows])
    d["name"] = d["title"] + " " + when
    return d
