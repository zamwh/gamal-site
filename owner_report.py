"""The owner's nightly report on Telegram: today's sales, the pieces people wanted most, and the pieces sitting too long.
Facts only — no offer suggestions (the owner decides). One shop: no branch split unless the shop has more than one."""
import datetime as dt

STALE_DAYS = 60


def _views_today(analytics, day):
    if not analytics:
        return {}
    who = "COALESCE(NULLIF(s.visitor,''), e.session)"
    out = {}
    for r in analytics._q(f"""SELECT e.code, COUNT(DISTINCT {who}) n FROM events e LEFT JOIN sessions s ON s.session=e.session
                              WHERE e.type='piece_view' AND e.day=? AND e.code IS NOT NULL GROUP BY e.code""", (day,)):
        out.setdefault(r["code"], [0, 0, 0])[0] = r["n"] or 0
    for r in analytics._q("""SELECT code, COUNT(DISTINCT session) n FROM events
                             WHERE type='shortlist_add' AND day=? AND code IS NOT NULL GROUP BY code""", (day,)):
        out.setdefault(r["code"], [0, 0, 0])[1] = r["n"] or 0
    return out


def build(store, analytics, day):
    """The report text for one local day (YYYY-MM-DD)."""
    nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    from core import OWN_TOTAL, OWN_N, OWN_ITEM          # gold from another shop is that shop's money: not in the report
    sales = store.q(f"""SELECT i.branch_id, {OWN_N} n, COALESCE(SUM({OWN_TOTAL}),0) amount FROM invoices i
                       WHERE i.kind='sale' AND i.status='ok' AND i.created_at>=? AND i.created_at<? GROUP BY i.branch_id""", (day, nxt))
    grams = store.one(f"""SELECT COALESCE(SUM(ii.weight),0) g, COUNT(ii.piece_id) pieces FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                         WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND i.created_at>=? AND i.created_at<?""", (day, nxt))
    n = sum(r["n"] for r in sales)
    amount = sum(float(r["amount"]) for r in sales)
    lines = [f"📊 تقرير اليوم · {day}", "",
             "💰 المبيعات: " + (f"{n} فاتورة · {amount:,.0f} ر.ي · {float(grams['g']):.2f} جم ({grams['pieces']} قطعة)" if n else "ما فيه مبيعات اليوم")]
    branches = store.branches()
    if n and len(branches) > 1:
        names = {b["id"]: b["name"] for b in branches}
        for r in sorted(sales, key=lambda r: -float(r["amount"])):
            lines.append(f"   • {names.get(r['branch_id'], '؟')}: {r['n']} · {float(r['amount']):,.0f} ر.ي")
    # the pieces people wanted most today: site views and saves, and «أبغى مثلها» in the channel
    want = _views_today(analytics, day)
    try:
        for r in store.q("SELECT code, COUNT(*) n FROM channel_likes WHERE ts>=? AND ts<? GROUP BY code", (day, nxt)):
            want.setdefault(r["code"], [0, 0, 0])[2] = r["n"]
    except Exception:
        pass
    top = sorted(want.items(), key=lambda kv: -(kv[1][0] + 3 * kv[1][1] + 3 * kv[1][2]))[:5]
    if top:
        info = {p["code"]: p for p in store.q("SELECT code,type,weight,status FROM pieces WHERE code IN (%s)" % ",".join("?" * len(top)), [c for c, _ in top])}
        lines += ["", "🔥 أكثر القطع طلباً اليوم:"]
        for code, (v, s, l) in top:
            p = info.get(code) or {}
            bits = [f"{v} شاف"] + ([f"{s} حفظ"] if s else []) + ([f"{l} أبغى مثلها"] if l else [])
            sold = " (مباعة)" if p.get("status") == "sold" else ""
            lines.append(f"   • {p.get('type', '')} {float(p.get('weight') or 0):.2f} جم · {code}{sold} — " + "، ".join(bits))
    # pieces sitting too long
    cut = (dt.date.fromisoformat(day) - dt.timedelta(days=STALE_DAYS)).isoformat()
    stale = store.q("""SELECT code,type,weight,created_at FROM pieces WHERE status='available' AND created_at<?
                       ORDER BY created_at LIMIT 200""", (cut,))
    if stale:
        lines += ["", f"🕰 قطع لها أكثر من شهرين بدون بيع: {len(stale)}" + (" (وأكثر)" if len(stale) >= 200 else "")]
        for p in stale[:5]:
            lines.append(f"   • {p['type']} {float(p['weight']):.2f} جم · {p['code']} — من {str(p['created_at'])[:10]}")
    else:
        lines += ["", "🕰 ما فيه قطع راكدة أكثر من شهرين ✅"]
    return "\n".join(lines)
