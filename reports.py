"""Reports (Dec 2026): one day, a month, a year, or any range — grams, amounts, invoices, how they were paid, scrap bought,
the kinds sold, the comparison with the period before, and the log day by day (or month by month)."""
import datetime as dt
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
