# -*- coding: utf-8 -*-
"""Shop operations beyond selling: customers, suppliers (accounts and statements), shifts (cash drawer),
stocktake, and owner notifications (every sale, reservations, and "time to restock" by grams sold)."""
import datetime as dt
import json
import re

from core import GoldError, new_id, now, OWN_TOTAL, OWN_N, OWN_ITEM

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT UNIQUE, notes TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS suppliers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT, notes TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS supplier_tx (
  id TEXT PRIMARY KEY, supplier_id TEXT NOT NULL, ts TEXT NOT NULL, kind TEXT NOT NULL,
  karat INTEGER, grams REAL NOT NULL DEFAULT 0, amount REAL NOT NULL DEFAULT 0, note TEXT, user_id TEXT);
CREATE TABLE IF NOT EXISTS shifts (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, branch_id TEXT, opened_at TEXT NOT NULL, opening_cash REAL NOT NULL DEFAULT 0,
  closed_at TEXT, counted_cash REAL, expected_cash REAL, note TEXT);
CREATE TABLE IF NOT EXISTS stocktakes (
  id TEXT PRIMARY KEY, branch_id TEXT, user_id TEXT NOT NULL, started_at TEXT NOT NULL, closed_at TEXT,
  status TEXT NOT NULL DEFAULT 'open', scanned TEXT NOT NULL DEFAULT '[]', result TEXT);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT, ref TEXT, seen INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS channel_posts (
  code TEXT PRIMARY KEY, chat_id TEXT NOT NULL, message_id INTEGER NOT NULL, photos INTEGER NOT NULL DEFAULT 1,
  posted_at TEXT NOT NULL, sold INTEGER NOT NULL DEFAULT 0, markup TEXT, reactions INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS channel_likes (
  code TEXT NOT NULL, who TEXT NOT NULL, ts TEXT NOT NULL, PRIMARY KEY (code, who));
"""


def ensure(s):
    s.db.executescript(SCHEMA)
    have = {r[1] for r in s.db.execute("PRAGMA table_info(channel_posts)")}
    if "markup" not in have:
        s.db.execute("ALTER TABLE channel_posts ADD COLUMN markup TEXT")     # the buttons under each channel post
    if "reactions" not in have:
        s.db.execute("ALTER TABLE channel_posts ADD COLUMN reactions INTEGER NOT NULL DEFAULT 0")   # emoji reactions on it
    if "scan_ts" not in {r[1] for r in s.db.execute("PRAGMA table_info(stocktakes)")}:
        s.db.execute("ALTER TABLE stocktakes ADD COLUMN scan_ts TEXT")        # when each label was first scanned (the fast count)
    if "tally" not in {r[1] for r in s.db.execute("PRAGMA table_info(stocktakes)")}:
        s.db.execute("ALTER TABLE stocktakes ADD COLUMN how TEXT")            # the kinds counted by number (tally.py), as chosen when it began
        s.db.execute("ALTER TABLE stocktakes ADD COLUMN tally TEXT")


def _norm_phone(p):
    d = "".join(ch for ch in str(p or "") if ch.isdigit())
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("967"):
        d = d[3:]
    return d.lstrip("0")[-12:]


# ---------------- notifications
OUTBOX_KINDS = ("stocktake", "closeday", "shift", "restock", "count_alert", "till")


def notify(s, kind, title, body="", ref=None):
    s.db.execute("INSERT INTO notifications (ts,kind,title,body,ref) VALUES (?,?,?,?,?)", (now(), kind, title, body, ref))
    s.db.commit()
    cb = getattr(s, "notify_cb", None)
    if not cb and kind in OUTBOX_KINDS:          # a branch laptop: the next sync takes it to the server, which tells the owner
        box = list(s.setting("notice_outbox", []) or [])[-29:]
        box.append({"id": new_id(), "kind": kind, "title": title, "body": body[:3000], "ts": now()})
        s.set_setting("notice_outbox", box)
    if kind == "stocktake" and cb:             # the shop's own server: the day's report follows the stocktake
        s.set_setting("owner_report_due", now()[:10])
    if cb:
        try:
            cb(title + ("\n" + body if body else ""))
        except Exception as e:
            print("notify:", e, flush=True)


def notifications(s, limit=60):
    rows = s.q("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,))
    unseen = s.one("SELECT COUNT(*) n FROM notifications WHERE seen=0")["n"]
    return {"items": rows, "unseen": unseen}


def mark_seen(s):
    s.db.execute("UPDATE notifications SET seen=1 WHERE seen=0")
    s.db.commit()


def restock_cfg(s):
    c = dict(s.setting("restock", {}) or {})
    c.setdefault("threshold_g", 300)
    c.setdefault("since", None)
    c.setdefault("alerted", 0)
    return c


def grams_since(s, since):
    r = s.one(f"""SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                 WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND (? IS NULL OR i.created_at>=?)""", (since, since))
    return round(r["g"], 2)


def restock_state(s):
    c = restock_cfg(s)
    g = grams_since(s, c["since"])
    return {"threshold_g": c["threshold_g"], "since": c["since"], "sold_g": g,
            "due": bool(c["threshold_g"]) and g >= float(c["threshold_g"])}


def restock_done(s, uid, threshold=None):
    s.require(uid, "owner", "manager")
    c = restock_cfg(s)
    c["since"], c["alerted"] = now(), 0
    if threshold is not None:
        c["threshold_g"] = max(0, float(threshold))
    s.set_setting("restock", c)
    s.log(uid, "restock_reset", "settings", None, {"threshold_g": c["threshold_g"]})
    s.db.commit()
    return restock_state(s)


def set_restock_threshold(s, uid, threshold):
    s.require(uid, "owner", "manager")
    c = restock_cfg(s)
    c["threshold_g"] = max(0, float(threshold or 0))
    s.set_setting("restock", c)
    s.db.commit()
    return restock_state(s)


def on_sale(s, inv):
    """Called after every sale: owner notice, customer card, the restock reminder, and "sold" on the shop's channel post."""
    cb = getattr(s, "sold_cb", None)
    if cb:
        try:
            cb([i["code"] for i in inv.get("items", []) if i.get("code")])
        except Exception as e:
            print("sold_cb:", e, flush=True)
    try:
        if inv.get("customer_phone"):
            upsert_customer(s, inv.get("customer_name") or "", inv["customer_phone"])
        grams = sum(float(i["weight"]) for i in inv.get("items", []))
        lines = "\n".join(f"• {i['description']}{' (' + i['code'] + ')' if i.get('code') else ''} — {float(i['weight']):.2f} جم — {i['line_total']:,.0f}"
                          for i in inv.get("items", []))
        notify(s, "sale", (f"بيع جديد: {inv['total']:,.0f} ريال" if inv['total'] >= 0 else f"استبدال: رجع للعميل {-inv['total']:,.0f} ريال") + (f" — {inv.get('branch_name')}" if len(s.branches()) > 1 and inv.get('branch_name') else ""),
               f"فاتورة {inv['number']} · {grams:.2f} جم · البائع {inv.get('user_name') or ''}\n{lines}", inv["number"])
        c = restock_cfg(s)
        g = grams_since(s, c["since"])
        th = float(c["threshold_g"] or 0)
        # one counter only: when the shop program is linked, it counts and its alert reaches Telegram through the sync;
        # the server (which receives the same sales) stays quiet so the owner never gets it twice
        if getattr(s, "notify_cb", None) and (s.setting("pos_keys", {}) or s.setting("live_pcs", {})) and s.setting("pos_last_sync"):
            th = 0
        if th and g >= th and int(g // th) > int(c.get("alerted") or 0):
            c["alerted"] = int(g // th)
            s.set_setting("restock", c)
            notify(s, "restock", f"تنبيه شراء: بيع {g:.0f} جرام من آخر شراء",
                   f"الحد الذي حددته {th:.0f} جرام. عندما تشتري، اضغط \"اشتريت\" في التنبيهات لكي يبدأ العد من جديد.")
    except Exception as e:
        print("on_sale:", e, flush=True)


ROLE_AR = {"card": "صورة المخمل", "macro": "اللقطة القريبة", "orig": "الصورة الأصلية"}


def missing_photos(s, limit=30, kind="any"):
    """kind: "none" = no photo at all; "partial" = has a photo, missing the velvet or close-up or original; "any"."""
    from core import piece_roles
    out = []
    for p in s.q("SELECT * FROM pieces WHERE status IN ('available','reserved') ORDER BY created_at DESC LIMIT 400"):
        r = piece_roles(p)
        miss = [k for k in ("card", "macro", "orig") if not r.get(k)]
        if miss and (kind == "any" or (kind == "none") == (len(miss) == 3)):
            out.append({"code": p["code"], "title": p["title"] or p["type"], "weight": p["weight"], "missing": miss, "roles": r})
        if len(out) >= limit:
            break
    return out


def on_new_piece(s, p):
    if p.get("category") == "outside":        # another shop's gold, sold on the spot: no "photos needed" notice
        return
    if p.get("twin") and p["twin"] != p["code"]:   # one of identical pieces: the first one's notice is enough
        return
    try:
        from core import piece_roles
        r = piece_roles(p)
        miss = [ROLE_AR[k] for k in ("card", "macro", "orig") if not r.get(k)]
        title = f"قطعة جديدة {p['code']}: {p['title'] or p['type']} · {float(p['weight']):.2f} جم"
        body = ("ينقصها: " + "، ".join(miss)) if miss else "صورها كاملة"
        s.db.execute("INSERT INTO notifications (ts,kind,title,body,ref) VALUES (?,?,?,?,?)", (now(), "piece", title, body, p["code"]))
        s.db.commit()
        cb = getattr(s, "piece_cb", None)
        if cb and miss:
            cb(p["code"])
    except Exception as e:
        print("on_new_piece:", e, flush=True)


def on_reservation(s, r):
    try:
        notify(s, "reservation", f"طلب {'شراء بتحويل كامل' if r.get('kind') == 'full' else 'حجز بعربون'} جديد — {r['code']}",
               f"رقم الطلب {r['number']} · المبلغ {r['amount']:,.0f} ريال · بانتظار تأكيد وصول التحويل", r["number"])
    except Exception as e:
        print("on_reservation:", e, flush=True)


# ---------------- customers
def upsert_customer(s, name, phone, commit=True):
    ph = _norm_phone(phone)
    if len(ph) < 7:
        return None
    c = s.one("SELECT * FROM customers WHERE phone=?", (ph,))
    if c:
        if name and not c["name"]:
            s.db.execute("UPDATE customers SET name=? WHERE id=?", (name.strip()[:80], c["id"]))
        return c["id"]
    cid = __import__("hashlib").sha256(("customer|" + ph).encode()).hexdigest()[:32]      # the same in every book, whichever heard of him first
    s.db.execute("INSERT INTO customers (id,name,phone,created_at) VALUES (?,?,?,?)", (cid, (name or "").strip()[:80], ph, now()))
    if commit:
        s.db.commit()
    return cid


def customers(s, search=""):
    rows = s.q("SELECT * FROM customers ORDER BY created_at DESC LIMIT 500")
    inv = s.q("""SELECT customer_phone ph, COUNT(*) n, COALESCE(SUM(total),0) amount, MAX(created_at) last
                 FROM invoices WHERE kind='sale' AND status='ok' AND customer_phone IS NOT NULL AND customer_phone!=''
                 GROUP BY customer_phone""")
    agg = {}
    for r in inv:
        k = _norm_phone(r["ph"])
        a = agg.setdefault(k, {"n": 0, "amount": 0, "last": ""})
        a["n"] += r["n"]
        a["amount"] += r["amount"]
        a["last"] = max(a["last"], r["last"] or "")
    out = []
    q = (search or "").strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    owed = {r["phone"]: r["a"] for r in s.q("SELECT phone, ROUND(SUM(amount),2) a FROM debts GROUP BY phone")}
    today = __import__("datetime").date.today().isoformat()
    for c in rows:
        a = agg.get(c["phone"], {"n": 0, "amount": 0, "last": ""})
        if q and q not in (c["name"] or "") and q not in c["phone"]:
            continue
        o = owed.get(c["phone"], 0)
        dd = (s.one("SELECT MIN(due) d FROM debts WHERE phone=? AND kind='sale' AND due IS NOT NULL", (c["phone"],)) or {}).get("d") if o > 0.005 else None
        out.append(dict(c, invoices=a["n"], amount=a["amount"], last=a["last"], owed=o, due=dd or "", late=bool(dd and dd < today)))
    if q.isdigit():          # a number: the phones ending with it first (the last 4 digits are enough)
        out.sort(key=lambda c: not c["phone"].endswith(q))
    return out


def save_customer(s, uid, d):
    s.require(uid, "owner", "manager", "seller", "accountant")
    ph = _norm_phone(d.get("phone"))
    if len(ph) < 7:
        raise GoldError("رقم الجوال غير صحيح")
    cid = upsert_customer(s, d.get("name") or "", ph)
    s.db.execute("UPDATE customers SET name=?, notes=? WHERE id=?", ((d.get("name") or "").strip()[:80], (d.get("notes") or "")[:300], cid))
    s.db.commit()
    return cid


def customer_invoices(s, phone):
    ph = _norm_phone(phone)
    rows = s.q("SELECT number, total, created_at, customer_phone FROM invoices WHERE kind='sale' AND status='ok' ORDER BY created_at DESC LIMIT 500")
    return [r for r in rows if _norm_phone(r["customer_phone"]) == ph]


# ---------------- suppliers
def suppliers(s):
    rows = s.q("SELECT * FROM suppliers ORDER BY name")
    for r in rows:
        b = supplier_balance(s, r["id"])
        r.update(b)
    return rows


# what each movement does to the two balances: (money we owe him, gold we owe him)
SUP_KINDS = {"buy": "استلام ذهب", "buyg": "استلام ذهب (يُسدد ذهب)", "pay": "دفعة نقدية", "payg": "سداد ذهب", "return": "مرتجع",
             "returng": "مرتجع (ينقص من الذهب)"}


def _sup_move(r):
    k = r["kind"]
    return (r["amount"] if k in ("buy", "buyg") else -r["amount"] if k in ("pay", "return", "returng") else 0.0,
            r["grams"] if k == "buyg" else -r["grams"] if k in ("payg", "returng") else 0.0)


def _sup_sum(rows):
    b = {"grams": 0.0, "due": 0.0, "due_g": 0.0, "paid": 0.0, "paid_g": 0.0, "n": len(rows), "last": rows[-1]["ts"] if rows else ""}
    for r in rows:
        m, g = _sup_move(r)
        b["due"] += m
        b["due_g"] += g
        if r["kind"] in ("buy", "buyg"):
            b["grams"] += r["grams"]
        elif r["kind"] in ("return", "returng"):
            b["grams"] -= r["grams"]
        elif r["kind"] == "pay":
            b["paid"] += r["amount"]
        else:
            b["paid_g"] += r["grams"]
    return {k: (round(v, 2) + 0.0 if isinstance(v, float) else v) for k, v in b.items()}


def supplier_balance(s, sid):
    return _sup_sum(s.q("SELECT kind, grams, amount, ts FROM supplier_tx WHERE supplier_id=? ORDER BY ts", (sid,)))


def save_supplier(s, uid, d):
    s.require(uid, "owner", "manager", "accountant")
    name = (d.get("name") or "").strip()
    if not name:
        raise GoldError("اكتب اسم المورد")
    if d.get("id"):
        s.db.execute("UPDATE suppliers SET name=?, phone=?, notes=? WHERE id=?", (name[:80], (d.get("phone") or "")[:30], (d.get("notes") or "")[:300], d["id"]))
        sid = d["id"]
    else:
        sid = new_id()
        s.db.execute("INSERT INTO suppliers (id,name,phone,notes,created_at) VALUES (?,?,?,?,?)",
                     (sid, name[:80], (d.get("phone") or "")[:30], (d.get("notes") or "")[:300], now()))
    s.log(uid, "supplier_save", "supplier", sid, {"name": name})
    s.db.commit()
    return sid


def supplier_tx(s, uid, d):
    """kind: buy (gold received: grams + money owed), buyg (gold received that is paid back in gold; the amount is the wages),
    pay (money paid to him), payg (gold paid to him),
    return (gold sent back: its value comes off the money), returng (gold sent back: its grams come off the gold we owe him;
    the amount is the wages he takes off, if any)."""
    s.require(uid, "owner", "manager", "accountant")
    kind = d.get("kind")
    if kind not in SUP_KINDS:
        raise GoldError("نوع الحركة غير معروف")
    if not s.one("SELECT 1 FROM suppliers WHERE id=?", (d.get("supplier_id"),)):
        raise GoldError("المورد غير موجود")
    grams = float(d.get("grams") or 0)
    amount = float(d.get("amount") or 0)
    if kind != "pay" and grams <= 0:
        raise GoldError("اكتب الوزن بالجرام")
    if kind == "pay" and amount <= 0:
        raise GoldError("اكتب المبلغ المدفوع")
    if grams < 0 or amount < 0:
        raise GoldError("اكتب الرقم بدون سالب")
    grams, amount = (0.0 if kind == "pay" else grams), (0.0 if kind == "payg" else amount)
    tid = new_id()
    s.db.execute("INSERT INTO supplier_tx (id,supplier_id,ts,kind,karat,grams,amount,note,user_id) VALUES (?,?,?,?,?,?,?,?,?)",
                 (tid, d["supplier_id"], now(), kind, int(d.get("karat") or 21), grams, amount, (d.get("note") or "")[:200], uid))
    s.log(uid, "supplier_tx", "supplier", d["supplier_id"], {"kind": kind, "grams": grams, "amount": amount})
    s.db.commit()
    if kind in ("buy", "buyg"):
        restock_done(s, uid) if s.user(uid)["role"] in __import__("core").BOSS else None
    return tid


def supplier_statement(s, sid):
    sup = s.one("SELECT * FROM suppliers WHERE id=?", (sid,))
    if not sup:
        raise GoldError("المورد غير موجود")
    rows = s.q("""SELECT t.*, u.name AS user_name FROM supplier_tx t LEFT JOIN users u ON u.id=t.user_id
                  WHERE supplier_id=? ORDER BY ts""", (sid,))
    g = due = 0.0
    for r in rows:
        a, b = _sup_move(r)
        due, g = due + a, g + b
        r["label"], r["bal_grams"], r["bal_due"] = SUP_KINDS.get(r["kind"], r["kind"]), round(g, 2) + 0.0, round(due, 2) + 0.0
    return {"supplier": sup, "rows": rows, "balance": supplier_balance(s, sid)}


def supplier_doc(s, sid=None, a="", b=""):
    """The statement of one supplier between two days (with what was before them), or everyone's balances: for sheet.py."""
    today = now()[:10]
    if not sid:
        rows = suppliers(s)
        g = any(r["due_g"] for r in rows)
        t = {k: round(sum(r[k] for r in rows), 2) for k in ("grams", "paid", "due", "due_g")}
        d = {"title": "أرصدة الموردين", "sub": "حتى " + today, "name": "أرصدة الموردين " + today, "info": [],
             "head": ["المورد", "الجوال", "استلمنا (جم)", "دفعنا (ر.ي)", "الباقي له (ر.ي)"], "w": [30, 18, 16, 19, 19], "num": {2: 2, 3: 0, 4: 0},
             "rows": [[r["name"], r["phone"] or "", r["grams"], r["paid"], r["due"]] for r in rows], "total": ["المجموع", "", t["grams"], t["paid"], t["due"]],
             "sum": [("الباقي للموردين", "{:,.0f} ر.ي".format(t["due"]))]}
        if g:
            d["head"].append("الباقي له (جم)")
            d["w"].append(16)
            d["num"][5] = 2
            for x, r in zip(d["rows"], rows):
                x.append(r["due_g"])
            d["total"].append(t["due_g"])
            d["sum"].append(("الباقي ذهب", "{:,.2f} جم".format(t["due_g"])))
        return d
    st = supplier_statement(s, sid)
    sup, allr = st["supplier"], st["rows"]
    a, b = a or (allr[0]["ts"][:10] if allr else today), b or today
    if a > b:
        a, b = b, a
    pre, rows = _sup_sum([r for r in allr if r["ts"][:10] < a]), [r for r in allr if a <= r["ts"][:10] <= b]
    here = _sup_sum(rows)
    end = (rows[-1]["bal_due"], rows[-1]["bal_grams"]) if rows else (pre["due"], pre["due_g"])
    g = any(r["kind"] in ("buyg", "payg", "returng") for r in allr)
    out = []
    plus = minus = 0.0
    for r in rows:
        m, _ = _sup_move(r)
        plus, minus = plus + max(m, 0), minus + max(-m, 0)
        out.append([r["ts"][:10], r["label"] + (" · " + r["note"] if r["note"] else ""), r["grams"] or None, m if m > 0 else None, -m if m < 0 else None, r["bal_due"]]
                   + ([r["bal_grams"]] if g else []))
    return {"title": "كشف حساب مورد", "sub": "تاريخ الكشف " + today, "name": "كشف %s %s" % (sup["name"], b),
            "info": [("المورد", sup["name"]), ("الجوال", sup["phone"] or "—"), ("من", a), ("إلى", b)],
            "head": ["التاريخ", "البيان", "الوزن (جم)", "له (ر.ي)", "سددنا (ر.ي)", "الباقي له (ر.ي)"] + (["الباقي له (جم)"] if g else []),
            "w": [14, 34, 13, 16, 16, 18] + ([16] if g else []), "num": {2: 2, 3: 0, 4: 0, 5: 0, 6: 2} if g else {2: 2, 3: 0, 4: 0, 5: 0},
            "open": ["", "رصيد سابق", None, None, None, pre["due"]] + ([pre["due_g"]] if g else []) if a > (allr[0]["ts"][:10] if allr else a) else None,
            "rows": out, "total": ["", "المجموع", None, plus, minus, end[0]] + ([end[1]] if g else []),
            "sum": [("الباقي له", "{:,.0f} ر.ي".format(end[0]))] + ([("الباقي له ذهب", "{:,.2f} جم".format(end[1]))] if g else [])
            + [("استلمنا في الفترة", "{:,.2f} جم".format(here["grams"]))], "sign": ["توقيع المورد", "*"], "day": today}


# ---------------- shifts (cash drawer)
def _branch(s, uid):
    """The branch a user works in (a one-branch shop: its only branch)."""
    u = s.user(uid) or {}
    if u.get("branch_id"):
        return u["branch_id"]
    b = s.branches()
    return b[0]["id"] if b else None


def current_shift(s, uid):
    """Dec 2026: one shift per branch (the shop's drawer), whoever opened it. A seller's own drawer (desk.py) only while his press is carried out."""
    import core
    if core.past().get("desk"):
        sh = s.one("SELECT * FROM shifts WHERE id=?", (core.past()["desk"],))
        if sh:
            sh.update(shift_numbers(s, sh))
        return sh
    br = _branch(s, uid)
    sh = s.one("SELECT * FROM shifts WHERE closed_at IS NULL AND desk IS NULL AND (branch_id=? OR branch_id IS NULL) ORDER BY opened_at DESC LIMIT 1", (br,))
    if sh:
        if not sh.get("branch_id"):
            sh["branch_id"] = br
        sh.update(shift_numbers(s, sh))
        u = s.user(sh["user_id"]) or {}
        sh["opened_by"] = u.get("name") or ""
    return sh


def till_lock(s, uid):
    """Why selling and buying are closed right now, or "" when they are open. No open shift: closed. A stocktake that
    started during this shift (still counting, or finished): closed until the shift is closed — nothing may move between
    the count and the drawer count. Only when the shop has the shifts feature on."""
    try:
        import core
        if core.features(s).get("shifts") is False or core.past().get("late") or core.past().get("desk"):      # sold earlier, with the shift open then
            return ""
    except Exception:
        pass
    sh = current_shift(s, uid)
    if not sh and counting(s):
        return COUNTING
    if not sh:
        return "افتح الوردية أولاً — البيع والشراء لا يعملون إلا بوردية مفتوحة"
    br = sh.get("branch_id")
    # only a stocktake started during this shift: an old count left open from before (a test, a forgotten one) never locks
    st = s.one("""SELECT status FROM stocktakes WHERE (branch_id IS NULL OR branch_id=?) AND started_at>=?
                  ORDER BY started_at DESC LIMIT 1""", (br, sh["opened_at"]))
    if st:
        return ("الجرد جارٍ" if st["status"] == "open" else "انتهى الجرد") + " — البيع والشراء مغلقان حتى تُغلق الوردية"
    return ""


def till_gate(s, uid):
    why = till_lock(s, uid)
    if why:
        raise GoldError(why)


def _whose(sh):
    """Which invoices belong to this drawer: a seller's own (desk.py), the shop's one drawer whoever sold, or an old shift that kept no branch."""
    if sh.get("desk"):
        return "desk=?", sh["id"]
    return ("branch_id=? AND desk IS NULL", sh["branch_id"]) if sh.get("branch_id") else ("user_id=? AND desk IS NULL", sh["user_id"])


def bosses(s):
    """Who counts and closes the day: the accountant too (owner, 31 Dec 2026)."""
    return ("owner", "manager", "accountant")


def drawer(s, sh):
    """Every riyal that went in or out of the drawer in a shift, by kind (Dec 2026). In: the opening cash, cash sales, the cash part
    of the others (paid now on credit, cash and transfer, the rest after a card), debts paid in cash, cards sold or charged for
    cash. Out: gold bought, as far as it was paid from the drawer, and the cash of a sale voided after its own shift had closed.
    The suppliers are the owner's own account: never here."""
    import book
    if book.on(s) and s.one("SELECT 1 FROM bk WHERE id=?", ("o" + sh["id"],)):
        x = book.drawer(s, sh)
        d = {"opening": 0.0, "sales": 0.0, "part": 0.0, "debts": 0.0, "cards": 0.0, "buys": 0.0, "voids": 0.0, "buys_other": 0.0, "book": x}
        for r in x["rows"]:
            k = {"open": "opening", "sale": "sales", "debt_pay": "debts", "buy": "buys", "void": "voids", "card": "cards"}.get(r["kind"], "moves")
            d[k] = round(d.get(k, 0) + r["YER"], 2)
        if sh.get("closed_at"):                            # handed over and taken: what it held then
            x["cur"] = (json.loads(sh.get("cur") or "{}").get("expected")) or x["cur"]
        d["expected"] = x["cur"]["YER"]
        d["foreign"] = [{"cur": c, "amount": x["cur"][c]} for c in ("SAR", "USD") if abs(x["cur"][c]) > .004]
        return d
    a, b = sh["opened_at"], sh.get("closed_at") or "9999"
    mine = bool(sh.get("desk"))                           # a seller's own drawer: what he did, and nothing else (desk.py)
    who, arg = _whose(sh)
    # voided later: out of this drawer. A seller's sale voided while his drawer is open simply leaves his sales; afterwards the shop's drawer pays it back
    old = "desk=? AND 0" if mine else who.replace("desk IS NULL", "(desk IS NULL AND created_at<? OR EXISTS (SELECT 1 FROM shifts x WHERE x.id=invoices.desk AND x.closed_at<=voided_at))")
    from core import OWN_TOTAL
    # gold from another shop: its part of the money goes on to that shop, so it is not counted in
    cash = f"""(CASE WHEN cash_in IS NOT NULL THEN CASE WHEN cash_in>0 THEN MAX(0, cash_in-COALESCE(outside,0)) ELSE cash_in END
                     WHEN pay_method IS NULL OR pay_method='cash' THEN {OWN_TOTAL} ELSE 0 END)"""

    def one(sql, *p):
        return round(float((s.one(sql, p) or {}).get("v") or 0), 2)
    in_ = f"{who} AND created_at>=? AND created_at<=?"
    d = {"opening": float(sh["opening_cash"] or 0),
         "sales": one(f"SELECT SUM({cash}) v FROM invoices WHERE kind='sale' AND status='ok' AND (pay_method IS NULL OR pay_method='cash') AND {in_}", arg, a, b),
         "part": one(f"SELECT SUM({cash}) v FROM invoices WHERE kind='sale' AND status='ok' AND pay_method<>'cash' AND {in_}", arg, a, b),
         "debts": one("SELECT -SUM(amount) v FROM debts WHERE kind='payment' AND COALESCE(method,'cash')='cash' AND ts>=? AND ts<=? AND " + ("desk=?" if mine else "desk IS NULL"), a, b, *([arg] if mine else [])),
         "cards": 0.0 if mine else one("SELECT SUM(amount) v FROM card_tx WHERE kind IN ('issue','topup') AND method='cash' AND ts>=? AND ts<=?", a, b),
         "buys": -one(f"SELECT SUM(COALESCE(cash_out,total)) v FROM invoices WHERE kind='purchase' AND status='ok' AND {in_}", arg, a, b),
         "voids": -one(f"SELECT SUM({cash}) v FROM invoices WHERE kind='sale' AND status='void' AND voided_at>=? AND voided_at<=? AND {old}", a, b, arg, *([] if mine else [a]))}
    if mine:                                              # handed over from another drawer or from the owner, and the other way
        d["moves"] = one("SELECT SUM(CASE WHEN dst=? THEN amount ELSE -amount END) v FROM desk_moves WHERE state='ok' AND (dst=? OR src=?)", arg, arg, arg)
    d["expected"] = round(sum(d.values()), 2)
    d["buys_other"] = one(f"SELECT SUM(total-cash_out) v FROM invoices WHERE kind='purchase' AND status='ok' AND cash_out IS NOT NULL AND {in_}", arg, a, b)
    d["foreign"] = s.q(f"""SELECT pay_currency cur, SUM(pay_foreign) amount FROM invoices WHERE kind='sale' AND status='ok' AND pay_currency IN ('SAR','USD')
                           AND (pay_method IS NULL OR pay_method='cash') AND {in_} GROUP BY pay_currency""", (arg, a, b))
    return d


def shift_numbers(s, sh):
    end = sh.get("closed_at") or "9999"
    who, arg = _whose(sh)
    # gold from another shop: its money went to that shop, so it is neither this shop's sale nor in the drawer
    sales = s.one("""SELECT %s n, COALESCE(SUM(%s),0) amount,
                            COALESCE(SUM(CASE WHEN pay_method IS NULL OR pay_method='cash' THEN %s ELSE 0 END),0) cash,
                            COALESCE(SUM(outside),0) outside
                     FROM invoices WHERE kind='sale' AND status='ok' AND %s AND created_at>=? AND created_at<=?""" % (OWN_N, OWN_TOTAL, OWN_TOTAL, who),
                  (arg, sh["opened_at"], end))
    grams = s.one("""SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                     WHERE i.kind='sale' AND i.status='ok' AND %s AND i.%s AND i.created_at>=? AND i.created_at<=?""" % (OWN_ITEM, who),
                  (arg, sh["opened_at"], end))
    buys = s.one("""SELECT COUNT(*) n, COALESCE(SUM(total),0) amount FROM invoices
                    WHERE kind='purchase' AND status='ok' AND %s AND created_at>=? AND created_at<=?""" % who,
                 (arg, sh["opened_at"], end))
    dr = drawer(s, sh)
    expected = dr["expected"]
    return {"sales_n": sales["n"], "sales_amount": sales["amount"], "sales_cash": sales["cash"], "grams": round(grams["g"], 2),
            "buys_n": buys["n"], "buys_amount": buys["amount"], "expected_now": round(expected, 2),
            "outside": round(float(sales["outside"] or 0), 2), "drawer": dr}


UNCLOSED = "لم يُغلق"      # in the refusal below: the screen then asks for the manager's password


def day_unclosed(s):
    """The last working day before today that was not closed (stocktake → drawer → «إقفال اليوم»), or "" (Dec 2026:
    a new day's shift opens only after the day before it is closed). Only when the shop uses the daily count."""
    try:
        import core
        f = core.features(s)
        if f.get("count") is False or f.get("shifts") is False:
            return ""
    except Exception:
        pass
    today = now()[:10]
    last = s.one("SELECT substr(opened_at,1,10) d FROM shifts WHERE substr(opened_at,1,10)<? ORDER BY opened_at DESC LIMIT 1", (today,))
    if not last:
        return ""
    closed = str(s.setting("closed_day") or "")
    return "" if closed >= last["d"] else last["d"]


UNFINISHED = "لم ينتهِ"


def open_count(s):
    """When the count that is still open began, or ""."""
    return (s.one("SELECT MAX(started_at) t FROM stocktakes WHERE status='open'") or {}).get("t") or ""


def counting(s):
    """The shelf is being counted now (a count left open since another day is only forgotten)."""
    t = open_count(s)
    try:
        return bool(t) and (dt.datetime.fromisoformat(now()) - dt.datetime.fromisoformat(t)).total_seconds() < 14 * 3600
    except ValueError:
        return False


COUNTING = "الجرد جارٍ. لا تُفتح وردية حتى ينتهي الجرد"


def open_shift(s, uid, opening_cash=0, manager_password=""):
    if current_shift(s, uid):
        raise GoldError("الوردية مفتوحة من قبل")
    import core
    cnt = None if core.past().get("late") else open_count(s)
    if cnt:                                    # 31 Dec 2026, always: no drawer opens while the shelf is being counted
        if counting(s):
            raise GoldError(COUNTING)
        if not manager_password:               # one forgotten from another day: finished first, or the manager's word
            raise GoldError(f"يوجد جرد مفتوح من يوم {cnt[:10]} {UNFINISHED}: أنهِه من «الجرد» أول. للطوارئ: كلمة سر المدير")
        if not s.check_manager_password(manager_password):
            raise GoldError("كلمة سر المدير غير صحيحة")
        notify(s, "shift", "⚠️ فُتحت وردية مع وجود جرد لم ينتهِ", f"جرد من يوم {cnt[:10]}. فتحها {(s.user(uid) or {}).get('name') or ''} بكلمة سر المدير.")
    day = day_unclosed(s)
    if day:
        if not manager_password:
            raise GoldError(f"يوم {day} {UNCLOSED}: أجرِ الجرد وإقفال اليوم أولاً. للطوارئ: كلمة سر المدير")
        if not s.check_manager_password(manager_password):
            raise GoldError("كلمة سر المدير غير صحيحة")
        u = s.user(uid) or {}
        notify(s, "shift", f"⚠️ فُتحت وردية بدون إقفال يوم {day}", f"فتحها {u.get('name') or ''} بكلمة سر المدير.")
    import book
    sid = new_id()
    s.db.execute("INSERT INTO shifts (id,user_id,branch_id,opened_at,opening_cash) VALUES (?,?,?,?,?)",
                 (sid, uid, _branch(s, uid), now(), book.cash_of(opening_cash or 0)["YER"] if book.on(s) else float(opening_cash or 0)))
    if book.on(s):
        book.shift_opened(s, sid, book.person(s, uid), book.cash_of(opening_cash or 0))
    s.log(uid, "shift_open", "shift", sid, {"opening_cash": opening_cash})
    s.db.commit()
    return current_shift(s, uid)


def close_shift(s, uid, counted_cash, note=""):
    sh = current_shift(s, uid)
    if not sh:
        raise GoldError("لا توجد وردية مفتوحة")
    import book
    got = None
    if book.on(s) and s.one("SELECT 1 FROM bk WHERE id=?", ("o" + sh["id"],)):       # each currency by itself; the manager's password closes it, so it is the safe's now
        got = book.shift_taken(s, sh["id"], book.person(s, uid), book.cash_of(counted_cash), note, "المحل")
        counted_cash, sh["expected_now"] = got["got"]["YER"], got["exp"]["YER"]
        s.db.execute("UPDATE shifts SET cur=? WHERE id=?", (json.dumps({"counted": got["got"], "expected": got["exp"], "got": got["got"], "why": note}, ensure_ascii=False), sh["id"]))
    s.db.execute("UPDATE shifts SET closed_at=?, counted_cash=?, expected_cash=?, note=?, branch_id=COALESCE(branch_id,?) WHERE id=?",
                 (now(), float(counted_cash or 0), sh["expected_now"], (note or "")[:200], sh.get("branch_id"), sh["id"]))
    s.log(uid, "shift_close", "shift", sh["id"], {"counted": counted_cash, "expected": sh["expected_now"]})
    s.db.commit()
    diff = float(counted_cash or 0) - sh["expected_now"]
    u = s.user(uid)
    notify(s, "shift", f"إغلاق وردية — {u['name']}",
           f"المبيعات {sh['sales_amount']:,.0f} ({sh['sales_n']} فاتورة، {sh['grams']:.2f} جم) · المتوقع في الدرج {sh['expected_now']:,.0f} · "
           f"المعدود {float(counted_cash or 0):,.0f} · {'زيادة' if diff > 0 else 'عجز' if diff < 0 else 'مطابق'} {abs(diff):,.0f}"
           + (f"\nسُحب لمحل آخر {sh['outside']:,.0f} (ذهب أحضر من محل آخر، غير محسوب في المبيعات ولا في الدرج)" if sh.get("outside") else ""))
    r = s.one("SELECT * FROM shifts WHERE id=?", (sh["id"],))
    r.update(shift_numbers(s, r))
    return r


def shifts(s, limit=60):
    rows = s.q("""SELECT sh.*, u.name AS user_name, b.name AS branch_name FROM shifts sh JOIN users u ON u.id=sh.user_id
                  LEFT JOIN branches b ON b.id=sh.branch_id ORDER BY opened_at DESC LIMIT ?""", (limit,))
    for r in rows:
        r.update(shift_numbers(s, r))
    return rows


# ---------------- stocktake
def stocktake_start(s, uid, branch_id=None):
    s.require(uid, *bosses(s))
    if s.one("SELECT 1 FROM stocktakes WHERE status='open' AND COALESCE(branch_id,'')=?", (branch_id or "",)):
        raise GoldError("يوجد جرد مفتوح")
    tid = new_id()
    import tally
    s.db.execute("INSERT INTO stocktakes (id,branch_id,user_id,started_at,how) VALUES (?,?,?,?,?)", (tid, branch_id or None, uid, now(), json.dumps(tally.how(s), ensure_ascii=False)))
    s.log(uid, "stocktake_start", "stocktake", tid, {"branch": branch_id})
    s.db.commit()
    return stocktake_get(s, tid)


def _expected(s, branch_id):
    sql = "SELECT code, type, title, weight, branch_id, set_code, set_slot, set_title, photos, am, am_who FROM pieces WHERE status IN ('available','reserved') AND lent IS NULL"
    args = ()
    if branch_id:
        sql += " AND branch_id=?"
        args = (branch_id,)
    return {r["code"]: r for r in s.q(sql, args)}


def stocktake_get(s, tid):
    t = s.one("SELECT st.*, b.name AS branch_name FROM stocktakes st LEFT JOIN branches b ON b.id=st.branch_id WHERE st.id=?", (tid,))
    if not t:
        raise GoldError("الجرد غير موجود")
    scanned = json.loads(t["scanned"] or "[]")
    if t["status"] == "closed" and t["result"]:
        t["result"] = json.loads(t["result"])
        t["scanned"] = scanned
        return t
    exp = _expected(s, t["branch_id"])
    found = [c for c in scanned if c in exp]
    extra = []
    for c in scanned:
        if c not in exp:
            p = s.one("SELECT p.code, p.status, b.name AS branch_name FROM pieces p JOIN branches b ON b.id=p.branch_id WHERE code=?", (c,))
            extra.append({"code": c, "why": ("مسجلة " + {"sold": "مباعة", "inactive": "موقوفة"}.get(p["status"], p["status"]) +
                                             (f" — {p['branch_name']}" if len(s.branches()) > 1 else "")) if p else "غير مسجلة في النظام"})
    import tally
    how, tal = tally.load(t)
    ks, num = tally.kinds(list(exp.values())), tally.by_number(how, tal)
    seen, by = set(scanned), {r["k"]: r for r in tally.compare(list(exp.values()), how, tal)}
    missing = [{k: exp[c][k] for k in ("code", "type", "title", "weight", "branch_id", "am_who")} for c in exp if c not in seen and ks[c] not in num]
    n_num = sum(min(r["got"] or 0, r["exp"]) for r in by.values())                    # the kinds counted by number: as many as were counted
    g_num = sum(r["g"] if r["exp"] and (r["got"] or 0) >= r["exp"] else r["g"] * (r["got"] or 0) / (r["exp"] or 1) for r in by.values())
    found = [c for c in found if ks[c] not in num]
    t.update({"scanned": scanned, "expected_n": len(exp), "found_n": len(found) + n_num, "kinds": [{k: v for k, v in r.items() if k != "look"} for r in by.values()],
              "short": sum(r["exp"] - min(r["got"] or 0, r["exp"]) for r in by.values()), "how": how,
              "expected_g": round(sum(v["weight"] for v in exp.values()), 2),
              "found_g": round(sum(exp[c]["weight"] for c in found) + g_num, 2),
              "missing": missing, "extra": extra})
    am = [c for c in exp if exp[c]["am"]]                           # the customers' own pieces: counted like the rest, never the shop's gold
    t["am"] = {"n": len(am), "g": round(sum(exp[c]["weight"] for c in am), 2), "found": len([c for c in am if c in seen or ks[c] in num])}
    return t


def scan_code(raw):
    """The piece code in whatever the reader sent: the code itself, or the label's QR link (any letter case)."""
    code = str(raw or "").strip().upper()
    m = re.search(r"/[PC]/([A-Z0-9]+)\s*$", code)
    return m.group(1) if m else code


def stocktake_board(s, tid):
    """The fast count (Dec 2026): everything the screen needs ONCE — the pieces expected with their photos, what is
    already counted (with the time of each first scan) and the alerts so far. After this the screen counts by itself."""
    t = s.one("SELECT * FROM stocktakes WHERE id=?", (tid,))
    if not t or t["status"] != "open":
        raise GoldError("الجرد مغلق")
    sql = "SELECT * FROM pieces WHERE status IN ('available','reserved')"
    args = ()
    if t["branch_id"]:
        sql += " AND branch_id=?"
        args = (t["branch_id"],)
    pieces = s.q(sql + " ORDER BY code", args)
    ts = json.loads(t["scan_ts"] or "{}")
    scanned = json.loads(t["scanned"] or "[]")
    exp = {p["code"] for p in pieces}
    import tally
    ks = tally.kinds(pieces)
    for p in pieces:
        p["_cat"] = ks[p["code"]]
    how, tal = tally.load(t)
    return {"id": tid, "how": how, "tally": list(tal.values()), "started_at": t["started_at"], "pieces": pieces, "scanned": {c: ts.get(c, "") for c in scanned},
            "alerts": [stocktake_check(s, tid, c) for c in scanned if c not in exp]}


def stocktake_check(s, tid, code):
    """A label that is not on the shelf list: what it is — sold (when, on which invoice, to whom), stopped, or unknown."""
    code = scan_code(code)
    p = s.one("SELECT code, type, title, weight, status FROM pieces WHERE code=?", (code,))
    out = {"code": code, "known": bool(p)}
    if not p:
        out["why"] = "ملصق غير مسجل في البرنامج"
        return out
    out.update({"title": p["title"] or p["type"], "weight": p["weight"], "status": p["status"]})
    if p["status"] == "sold":
        inv = s.one("""SELECT i.number, i.created_at, i.customer_name FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                       JOIN pieces x ON x.id=ii.piece_id WHERE x.code=? AND i.kind='sale' AND i.status='ok'
                       ORDER BY i.created_at DESC LIMIT 1""", (code,))
        out["why"] = "ملصق قطعة مباعة"
        if inv:
            out.update({"invoice": inv["number"], "sold_at": inv["created_at"], "customer": inv["customer_name"] or ""})
    else:
        out["why"] = {"inactive": "ملصق قطعة موقوفة (ليس في المعروض)", "transfer": "ملصق قطعة محوّلة"}.get(p["status"], "ملصق قطعة ليست في المعروض")
    return out


def stocktake_add(s, uid, tid, items):
    """The screen sends what it counted, in small batches in the background: [{code, ts}]. A label already counted is
    never counted again. A label that is not on the shelf list is kept as an alert and the owner is told at once."""
    t = s.one("SELECT * FROM stocktakes WHERE id=?", (tid,))
    if not t or t["status"] != "open":
        raise GoldError("الجرد مغلق")
    sc = json.loads(t["scanned"] or "[]")
    ts = json.loads(t["scan_ts"] or "{}")
    have = set(sc)
    exp = None
    new_alerts = []
    for it in (items or [])[:500]:
        code = scan_code(it.get("code") if isinstance(it, dict) else it)
        if not code or code in have or len(code) > 40:
            continue
        have.add(code)
        sc.append(code)
        ts[code] = str((it.get("ts") if isinstance(it, dict) else "") or now())[:19]
        if exp is None:
            exp = {r["code"] for r in s.q("SELECT code FROM pieces WHERE status IN ('available','reserved')"
                                          + (" AND branch_id=?" if t["branch_id"] else ""), (t["branch_id"],) if t["branch_id"] else ())}
        if code not in exp:
            new_alerts.append(stocktake_check(s, tid, code))
    s.db.execute("UPDATE stocktakes SET scanned=?, scan_ts=? WHERE id=?", (json.dumps(sc), json.dumps(ts), tid))
    s.db.commit()
    for a in new_alerts:          # possibly an old sticker on another piece: the owner hears of it straight away
        u = s.user(uid) or {}
        body = f"{a['code']} · {a.get('title') or ''} {('· ' + str(a['weight']) + ' جم') if a.get('weight') else ''}".strip()
        if a.get("invoice"):
            body += f"\nبيعت بفاتورة {a['invoice']} يوم {str(a.get('sold_at') or '')[:10]}" + (f" للعميل {a['customer']}" if a.get("customer") else "")
        notify(s, "count_alert", f"⚠️ تنبيه جرد: {a['why']}", body + f"\nالموظف: {u.get('name') or ''}", a["code"])
    return {"n": len(sc), "alerts": new_alerts}


def stocktake_tally(s, uid, tid, entries):
    """What was counted by number: entries from this screen or from the sellers' phones. One already here changes nothing."""
    import tally
    t = s.one("SELECT * FROM stocktakes WHERE id=?", (tid,))
    if not t or t["status"] != "open":
        raise GoldError("الجرد مغلق")
    how, tal = tally.load(t)
    for e in tally.clean(entries, (s.user(uid) or {}).get("name") or "", now()):
        tal.setdefault(e["id"], e)
    s.db.execute("UPDATE stocktakes SET tally=? WHERE id=?", (json.dumps(list(tal.values()), ensure_ascii=False), tid))
    s.db.commit()
    return {"n": len(tal)}


def stocktake_compare(s, tid):
    """The counted numbers against the book: asked for when the counting is finished, so nobody writes the number he is expected to."""
    import tally
    t = s.one("SELECT * FROM stocktakes WHERE id=?", (tid,))
    if not t or t["status"] != "open":
        raise GoldError("الجرد مغلق")
    how, tal = tally.load(t)
    return tally.compare(list(_expected(s, t["branch_id"]).values()), how, tal)


def stocktake_scan(s, uid, tid, code):
    t = s.one("SELECT * FROM stocktakes WHERE id=?", (tid,))
    if not t or t["status"] != "open":
        raise GoldError("الجرد مغلق")
    code = str(code or "").strip().upper()
    m = re.search(r"/[PC]/([A-Z0-9]+)\s*$", code)          # the label's QR is the piece link: take the code from it
    if m:
        code = m.group(1)
    if not code:
        raise GoldError("امسح رقم القطعة")
    sc = json.loads(t["scanned"] or "[]")
    dup = code in sc
    if not dup:
        sc.append(code)
        s.db.execute("UPDATE stocktakes SET scanned=? WHERE id=?", (json.dumps(sc), tid))
        s.db.commit()
    r = stocktake_get(s, tid)
    r["last"] = {"code": code, "dup": dup}
    return r


def stocktake_close(s, uid, tid):
    s.require(uid, *bosses(s))
    t = stocktake_get(s, tid)
    if t["status"] != "open":
        raise GoldError("الجرد مغلق")
    res = {k: t[k] for k in ("expected_n", "found_n", "expected_g", "found_g", "missing", "extra", "kinds", "short", "am")}
    s.db.execute("UPDATE stocktakes SET status='closed', closed_at=?, result=? WHERE id=?", (now(), json.dumps(res, ensure_ascii=False), tid))
    s.log(uid, "stocktake_close", "stocktake", tid, {"missing": len(res["missing"]), "extra": len(res["extra"])})
    s.db.commit()
    u = s.user(uid) or {}
    mins = 0
    try:
        mins = int((dt.datetime.fromisoformat(now()) - dt.datetime.fromisoformat(t["started_at"])).total_seconds() // 60)
    except Exception:
        pass
    body = (f"المتوقع {res['expected_n']} قطعة ({res['expected_g']} جم) · الموجود {res['found_n']} · ناقص {len(res['missing']) + res['short']} · زائد {len(res['extra'])}"
            f"\nجرد: {u.get('name', '')} · المدة {mins} دقيقة")
    if res["am"]["n"]:
        body += f"\nمنها أمانات عملاء {res['am']['n']} قطعة ({res['am']['g']} جم)، الموجود منها {res['am']['found']}. لا تُحسب من ذهب المحل"
    if res["kinds"]:
        import tally
        body += "\n" + "\n".join(tally.words(r) for r in res["kinds"])
    if res["missing"]:
        body += "\n⚠️ الناقص:\n" + "\n".join(f"• {m['code']} {m.get('title') or m.get('type') or ''} ({m['weight']} جم)" + (f" · أمانة {m['am_who']}" if m.get("am_who") else "") for m in res["missing"][:15])
        if len(res["missing"]) > 15:
            body += f"\n… و{len(res['missing']) - 15} غيرها"
    if res["extra"]:
        body += "\nزائد: " + "، ".join(f"{x['code']} ({x['why']})" for x in res["extra"][:8])
    notify(s, "stocktake", ("✅ انتهى الجرد، كله موجود" if not res["missing"] else "⚠️ انتهى الجرد وفيه ناقص") +
           ("" if len(s.branches()) <= 1 else f" — {t.get('branch_name') or 'كل الفروع'}"), body)
    return stocktake_get(s, tid)


def closing_day(s):
    """(the day being closed, from when its stocktake counts). Normally today. A day left unclosed, with nothing opened since
    (closing after midnight, or the next morning before selling): that day, so its report is its own and today still gets its
    own closing. The stocktake must be newer than the day's last shift: the shelf after the selling, not before it."""
    today = now()[:10]
    day = today
    old = day_unclosed(s)
    if not s.one("SELECT 1 FROM shifts WHERE substr(opened_at,1,10)=?", (today,)):
        if old:
            day = old
        elif str(s.setting("closed_at") or "")[:10] == today:      # closed this morning, nothing opened since: still that day, done
            day = s.setting("closed_day") or today
    last = s.one("SELECT MAX(opened_at) t FROM shifts WHERE substr(opened_at,1,10)=?", (day,))
    return day, (last and last["t"]) or day


def _day_closed(s, day, since):
    return s.setting("closed_day") == day and str(s.setting("closed_at") or "9") >= since


def _no_count(s):
    try:
        import core
        return core.features(s).get("count") is False
    except Exception:
        return False


def day_status(s, uid):
    """For «إقفال اليوم»: is the day's stocktake done, is a shift open and how much cash should be in the drawer."""
    day, since = closing_day(s)
    st = s.one("SELECT id, status, result FROM stocktakes WHERE started_at>=? ORDER BY started_at DESC LIMIT 1", (since,))
    old = s.one("SELECT id, started_at FROM stocktakes WHERE status='open' AND started_at<? ORDER BY started_at DESC LIMIT 1", (since,))
    res = (json.loads(st["result"]) or {}) if st and st["result"] else None
    sh = current_shift(s, uid)
    done = None
    if not sh:
        done = s.one("SELECT closed_at, counted_cash, expected_cash FROM shifts WHERE closed_at IS NOT NULL AND desk IS NULL AND substr(opened_at,1,10)=? ORDER BY closed_at DESC LIMIT 1", (day,))
    import reports
    f = reports.figures(s, day, day)
    n = None
    if st and st["status"] == "open":
        b = stocktake_get(s, st["id"])
        n = [b["found_n"], b["expected_n"]]
    elif res:
        n = [res.get("found_n"), res.get("expected_n")]
    return {"day": day, "today": now()[:10], "count": "closed" if _no_count(s) else (st["status"] if st else ""), "count_id": st["id"] if st else None,
            "count_n": n, "count_missing": len(res.get("missing", [])) + int(res.get("short") or 0) if res else None, "old_open": old["started_at"][:10] if old else "",
            "shift": bool(sh), "drawer": sh["drawer"] if sh else None, "expected_cash": sh["expected_now"] if sh else None, "outside": sh["outside"] if sh else 0,
            "drawer_diff": round(float(done["counted_cash"] or 0) - float(done["expected_cash"] or 0)) if done else None,
            "sales_n": f["invoices"], "sales_amount": f["amount"], "grams": f["grams"], "buys_n": f["scrap_bought"]["invoices"],
            "closed": _day_closed(s, day, since), "offs": reports.discounts(s, day, day), "desks": __import__("desk").day_left(s)}


def close_day(s, uid):
    """The end of the day in one report: sales, grams, stocktake, cash drawer, and a backup of the shop's data."""
    s.require(uid, *bosses(s))
    day, since = closing_day(s)
    if _day_closed(s, day, since):
        raise GoldError("هذا اليوم أُغلق من قبل")
    nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    # Dec 2026: no closing the day around the controls — today's stocktake finished, and the drawer counted (shift closed
    # with the manager's password), both before the report
    done = s.one("SELECT 1 FROM stocktakes WHERE started_at>=? AND status='closed' LIMIT 1", (since,))
    if not done and not _no_count(s):
        raise GoldError("يجب أن تجري جرد اليوم وتنهيه قبل إقفال اليوم")
    if current_shift(s, uid):
        raise GoldError("يجب أن تعدّ الدرج وتغلق الوردية بكلمة سر المدير قبل إقفال اليوم")
    import desk
    desk.day_check(s)
    sales = s.one(f"""SELECT {OWN_N} n, COALESCE(SUM({OWN_TOTAL}),0) amount, COALESCE(SUM(outside),0) outside FROM invoices
                     WHERE kind='sale' AND status='ok' AND created_at>=? AND created_at<?""", (day, nxt))
    grams = s.one(f"""SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                     WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND i.created_at>=? AND i.created_at<?""", (day, nxt))
    st = s.one("SELECT status, result FROM stocktakes WHERE started_at>=? AND status='closed' ORDER BY closed_at DESC LIMIT 1", (since,))
    res = json.loads(st["result"]) if st and st["result"] else None
    sh = s.one("SELECT * FROM shifts WHERE desk IS NULL AND closed_at>=? AND opened_at<? ORDER BY closed_at DESC LIMIT 1", (day, nxt))
    lines = [f"المبيعات: {sales['n']} فاتورة · {sales['amount']:,.0f} ر.ي · {grams['g']:.2f} جم"]
    if sales["outside"]:
        lines.append(f"سُحب لمحل آخر: {sales['outside']:,.0f} ر.ي (ذهب من محل آخر، مخصوم من الدرج وليست من مبيعات المحل)")
    import reports
    offs = reports.discounts(s, day, day)
    if offs:
        lines.append(f"الخصومات: {sum(r['off'] for r in offs):,.0f} ر.ي — " + "، ".join(f"{n} {m:,.0f}" for n, _, m in reports.by_who(offs)))
    cut = s.one("SELECT COALESCE(SUM(CASE WHEN kind='long' THEN -grams END),0) l, COALESCE(SUM(CASE WHEN kind='short' THEN grams END),0) c FROM cuts WHERE ts>=? AND ts<?", (day, nxt))
    if cut["l"] or cut["c"]:
        lines.append(f"القصات: تطويل {cut['l']:.2f} جم · تقصير {cut['c']:.2f} جم · الباقي {__import__('cuts').balance(s):.2f} جم")
    if res:
        import tally
        lost = len(res["missing"]) + int(res.get("short") or 0)
        what = [m["code"] for m in res["missing"][:10]] + ["%s %d بالعدد" % (r["k"], r["exp"] - (r["got"] or 0)) for r in res.get("kinds") or [] if (r["got"] or 0) < r["exp"]]
        lines.append("الجرد: " + ("كله موجود ✅" if not lost else f"ناقص {lost} ⚠️ ({'، '.join(what)})")
                     + f" — {res['found_n']} من {res['expected_n']}")
    else:
        lines.append("الجرد: لم يُنشأ اليوم ⚠️")
    if sh:
        diff = float(sh["counted_cash"] or 0) - float(sh["expected_cash"] or 0)
        lines.append(f"{'درج اللابتوب' if s.setting('desks_on') else 'الدرج'}: المتوقع {float(sh['expected_cash'] or 0):,.0f} · المعدود {float(sh['counted_cash'] or 0):,.0f} · "
                     + ("مطابق ✅" if abs(diff) < 1 else f"{'زيادة' if diff > 0 else 'عجز ⚠️'} {abs(diff):,.0f}"))
    else:
        lines.append("الدرج: لم يُعدّ اليوم" if not s.setting("desks_on") else "درج اللابتوب: لم يُفتح اليوم")
    lines += desk.day_lines(s, day)
    import book
    lines += book.day_lines(s, day)
    ok = True
    try:
        s.backup()
        lines.append("النسخة الاحتياطية: تمت ✅")
    except Exception as e:
        ok = False
        lines.append("النسخة الاحتياطية: فشلت ⚠️ " + str(e)[:80])
    u = s.user(uid) or {}
    s.set_setting("closed_day", day)
    s.set_setting("closed_at", now())
    s.log(uid, "close_day", "day", day, {"sales": sales["n"]})
    s.db.commit()
    br = "" if len(s.branches()) <= 1 else " — " + ((s.one("SELECT name FROM branches WHERE id=?", (u.get("branch_id"),)) or {}).get("name") or "")
    notify(s, "closeday", f"🌙 إقفال اليوم {day}{br} — {u.get('name', '')}", "\n".join(lines))
    return {"lines": lines, "backup": ok, "day": day}


def stocktakes(s, limit=30):
    rows = s.q("""SELECT st.id, st.branch_id, st.status, st.started_at, st.closed_at, st.result, b.name AS branch_name, u.name AS user_name
                  FROM stocktakes st LEFT JOIN branches b ON b.id=st.branch_id JOIN users u ON u.id=st.user_id
                  ORDER BY started_at DESC LIMIT ?""", (limit,))
    for r in rows:
        res = json.loads(r.pop("result") or "null")
        r["summary"] = {k: (len(v) if isinstance(v, list) else v) for k, v in (res or {}).items()} if res else None
        if res:
            r["summary"]["missing"] += int(res.get("short") or 0)
    return rows
