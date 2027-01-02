# -*- coding: utf-8 -*-
"""NFC cards: VIP cards (a making discount) and gift cards (a prepaid balance).

The NFC reader types the card's number like a keyboard and presses Enter, so a card is just a text id here.
Readers differ in how they print the same card (hex, bytes reversed, or a decimal number), so a lookup tries
all of those forms. The balance lives in the database; the card itself only carries its id, so a lost card is
simply blocked, and a copied one can't add money to itself."""
from core import GoldError, new_id, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
  id TEXT PRIMARY KEY, uid TEXT UNIQUE NOT NULL, number TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
  holder_name TEXT, holder_phone TEXT, discount_pct REAL NOT NULL DEFAULT 0, balance REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active', note TEXT, created_at TEXT NOT NULL, created_by TEXT);
CREATE TABLE IF NOT EXISTS card_tx (
  id INTEGER PRIMARY KEY AUTOINCREMENT, card_id TEXT NOT NULL, ts TEXT NOT NULL, kind TEXT NOT NULL,
  amount REAL NOT NULL, balance_after REAL NOT NULL, invoice TEXT, user_id TEXT, note TEXT);
"""
KINDS = {"vip": "VIP", "gift": "هدية"}
MAX_VIP_PCT = 50


def ensure(s):
    s.db.executescript(SCHEMA)
    if "method" not in [r[1] for r in s.db.execute("PRAGMA table_info(card_tx)").fetchall()]:
        s.db.execute("ALTER TABLE card_tx ADD COLUMN method TEXT")     # cash (goes into the drawer) / transfer / free (a present from the shop)
        s.db.commit()


def _method(s, m):
    s.db.execute("UPDATE card_tx SET method=? WHERE id=(SELECT MAX(id) FROM card_tx)", (m if m in ("transfer", "free") else "cash",))


def norm_uid(raw):
    t = str(raw or "").strip().upper()
    if t.startswith("0X"):
        t = t[2:]
    return "".join(ch for ch in t if ch.isalnum())[:40]


def variants(raw):
    """Every way the same card may be typed by a reader: as is, bytes reversed, decimal of either order."""
    t = norm_uid(raw)
    out = [t] if t else []
    if t and all(c in "0123456789ABCDEF" for c in t) and len(t) % 2 == 0:
        rev = "".join(reversed([t[i:i + 2] for i in range(0, len(t), 2)]))
        out.append(rev)
    if t.isdigit():
        for n in (int(t),):
            h = format(n, "X")
            h = h.zfill(len(h) + len(h) % 2)
            out.append(h)
            out.append("".join(reversed([h[i:i + 2] for i in range(0, len(h), 2)])))
    for v in list(out):
        for pad in (8, 10, 14):                      # some readers drop leading zeros
            if v.isalnum() and len(v) < pad and all(c in "0123456789ABCDEF" for c in v):
                out.append(v.zfill(pad))
    seen, res = set(), []
    for v in out:
        if v and v not in seen:
            seen.add(v)
            res.append(v)
    return res


def _next_number(s, kind):
    pre = "VIP" if kind == "vip" else "GFT"
    import core
    if core.past().get("card"):                 # issued on the second laptop while alone
        return "%s-%s" % (pre, core.past()["card"])
    n = (s.one("SELECT COUNT(*) c FROM cards WHERE kind=?", (kind,)) or {"c": 0})["c"] + 1
    while s.one("SELECT 1 FROM cards WHERE number=?", (f"{pre}-{n:04d}",)):
        n += 1
    return f"{pre}-{n:04d}"


def find(s, raw):
    """A card by what the reader typed (any form) or by its printed number. None if unknown."""
    t = str(raw or "").strip().upper()
    if not t:
        return None
    c = s.one("SELECT * FROM cards WHERE number=?", (t,))
    if c:
        return c
    for v in variants(t):
        c = s.one("SELECT * FROM cards WHERE uid=?", (v,))
        if c:
            return c
    return None


def _tx(s, card_id, kind, amount, bal, invoice=None, uid=None, note=""):
    s.db.execute("INSERT INTO card_tx (card_id,ts,kind,amount,balance_after,invoice,user_id,note) VALUES (?,?,?,?,?,?,?,?)",
                 (card_id, now(), kind, amount, bal, invoice, uid, (note or "")[:200]))


def _money(v, what="المبلغ"):
    try:
        x = round(float(v), 2)
    except (TypeError, ValueError):
        raise GoldError(what + " غير صحيح")
    if x <= 0 or x > 1_000_000_000:
        raise GoldError(what + " غير صحيح")
    return x


def issue(s, uid, d):
    s.require(uid, "owner", "manager")
    kind = d.get("kind")
    if kind not in KINDS:
        raise GoldError("اختر نوع البطاقة: VIP أو هدية")
    import book
    if kind == "vip" and book.on(s):
        raise GoldError("بطاقات VIP متوقفة: السعر أصبح بالاتفاق")
    cu = norm_uid(d.get("uid"))
    if len(cu) < 4:
        raise GoldError("قرّب البطاقة من القارئ أو اكتب رقمها")
    if find(s, cu):
        raise GoldError("هذه البطاقة مسجلة من قبل")
    pct, bal = 0.0, 0.0
    if kind == "vip":
        try:
            pct = float(d.get("discount_pct") or 0)
        except (TypeError, ValueError):
            raise GoldError("نسبة الخصم غير صحيحة")
        if not 0 < pct <= MAX_VIP_PCT:
            raise GoldError(f"نسبة خصم VIP بين 1 و {MAX_VIP_PCT}%")
    else:
        bal = _money(d.get("amount"), "مبلغ الهدية")
    import ops
    ph = ops._norm_phone(d.get("holder_phone")) if d.get("holder_phone") else ""
    if kind == "vip" and not (d.get("holder_name") or "").strip():
        raise GoldError("اكتب اسم صاحب بطاقة VIP")
    cid, number = new_id(), _next_number(s, kind)
    s.db.execute("""INSERT INTO cards (id,uid,number,kind,holder_name,holder_phone,discount_pct,balance,status,note,created_at,created_by)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (cid, cu, number, kind, (d.get("holder_name") or "").strip()[:80], ph, pct, bal, "active",
                  (d.get("note") or "")[:200], now(), uid))
    if kind == "gift":
        _tx(s, cid, "issue", bal, bal, None, uid, "إصدار بطاقة هدية")
        _method(s, d.get("method"))
        if book.on(s):
            book.card(s, uid, cid, bal, d.get("method"), number)
    s.log(uid, "card_issue", "card", cid, {"number": number, "kind": kind, "amount": bal, "pct": pct})
    s.db.commit()
    return view(s, find(s, cu))


def view(s, c):
    if not c:
        return None
    tx = s.q("SELECT * FROM card_tx WHERE card_id=? ORDER BY id DESC LIMIT 30", (c["id"],))
    return dict(c, kind_label=KINDS.get(c["kind"], c["kind"]), history=tx)


def lookup(s, raw):
    c = find(s, raw)
    if not c:
        raise GoldError("البطاقة غير مسجلة")
    return view(s, c)


def listing(s, search="", kind=""):
    rows = s.q("SELECT * FROM cards ORDER BY created_at DESC LIMIT 500")
    q = (search or "").strip().upper()
    out = []
    for c in rows:
        if kind and c["kind"] != kind:
            continue
        if q and q not in (c["number"] or "") and q not in (c["uid"] or "") and q not in (c["holder_name"] or "").upper() \
                and q not in (c["holder_phone"] or ""):
            continue
        out.append(dict(c, kind_label=KINDS.get(c["kind"], c["kind"])))
    return out


def topup(s, uid, raw, amount, note="", method="cash"):
    s.require(uid, "owner", "manager", "seller", "accountant")
    c = find(s, raw)
    if not c:
        raise GoldError("البطاقة غير مسجلة")
    if c["kind"] != "gift":
        raise GoldError("الشحن لبطاقات الهدية فقط")
    if c["status"] != "active":
        raise GoldError("البطاقة موقوفة")
    amt = _money(amount, "مبلغ الشحن")
    bal = round(c["balance"] + amt, 2)
    s.db.execute("UPDATE cards SET balance=? WHERE id=?", (bal, c["id"]))
    _tx(s, c["id"], "topup", amt, bal, None, uid, note or "شحن رصيد")
    _method(s, method)
    if __import__("book").on(s):
        __import__("book").card(s, uid, c["id"], amt, method, c["number"])
    s.log(uid, "card_topup", "card", c["id"], {"number": c["number"], "amount": amt})
    s.db.commit()
    return view(s, find(s, c["uid"]))


def check_spend(s, raw, amount):
    """Before a sale: the card must be an active gift card with enough balance. Returns the card."""
    c = find(s, raw)
    if not c:
        raise GoldError("البطاقة غير مسجلة")
    if c["kind"] != "gift":
        raise GoldError("الدفع من الرصيد لبطاقات الهدية فقط")
    if c["status"] != "active":
        raise GoldError("البطاقة موقوفة")
    amt = _money(amount, "المبلغ")
    if c["balance"] + 0.005 < amt:
        raise GoldError(f"رصيد البطاقة {c['balance']:,.0f} فقط")
    return c


def spend(s, uid, raw, amount, invoice=None, commit=True):
    c = check_spend(s, raw, amount)
    amt = round(float(amount), 2)
    bal = round(c["balance"] - amt, 2)
    cur = s.db.execute("UPDATE cards SET balance=? WHERE id=? AND balance>=?", (bal, c["id"], amt - 0.005))
    if cur.rowcount != 1:
        raise GoldError("رصيد البطاقة لا يكفي")
    _tx(s, c["id"], "spend", -amt, bal, invoice, uid, "دفع فاتورة " + (invoice or ""))
    s.log(uid, "card_spend", "card", c["id"], {"number": c["number"], "amount": amt, "invoice": invoice})
    if commit:
        s.db.commit()
    return bal


def refund(s, uid, invoice_no, note=""):
    """A voided invoice paid from a gift card returns the money to that card."""
    s.require(uid, "owner", "manager")
    rows = s.q("SELECT * FROM card_tx WHERE invoice=? AND kind='spend'", (invoice_no,))
    done = {r["invoice"] for r in s.q("SELECT invoice FROM card_tx WHERE kind='refund' AND invoice=?", (invoice_no,))}
    if invoice_no in done:
        return 0
    back = 0.0
    for r in rows:
        c = s.one("SELECT * FROM cards WHERE id=?", (r["card_id"],))
        bal = round(c["balance"] - r["amount"], 2)         # r["amount"] is negative
        s.db.execute("UPDATE cards SET balance=? WHERE id=?", (bal, c["id"]))
        _tx(s, c["id"], "refund", -r["amount"], bal, invoice_no, uid, note or "إلغاء فاتورة")
        back += -r["amount"]
    if back:
        s.db.commit()
    return back


def set_status(s, uid, raw, status):
    s.require(uid, "owner", "manager")
    if status not in ("active", "blocked"):
        raise GoldError("حالة غير صحيحة")
    c = find(s, raw)
    if not c:
        raise GoldError("البطاقة غير مسجلة")
    s.db.execute("UPDATE cards SET status=? WHERE id=?", (status, c["id"]))
    s.log(uid, "card_" + status, "card", c["id"], {"number": c["number"]})
    s.db.commit()
    return view(s, find(s, c["uid"]))


def adjust(s, uid, raw, new_balance, note):
    s.require(uid, "owner")
    c = find(s, raw)
    if not c or c["kind"] != "gift":
        raise GoldError("بطاقة هدية غير موجودة")
    if not (note or "").strip():
        raise GoldError("اكتب سبب التعديل")
    nb = round(float(new_balance), 2)
    if nb < 0:
        raise GoldError("الرصيد لا يكون سالباً")
    s.db.execute("UPDATE cards SET balance=? WHERE id=?", (nb, c["id"]))
    _tx(s, c["id"], "adjust", nb - c["balance"], nb, None, uid, note)
    s.log(uid, "card_adjust", "card", c["id"], {"number": c["number"], "from": c["balance"], "to": nb, "note": note})
    s.db.commit()
    return view(s, find(s, c["uid"]))


def vip_cap(s, raw, items):
    """The most a VIP card may take off this invoice: its percentage of the standard making of the listed pieces."""
    c = find(s, raw)
    if not c or c["kind"] != "vip" or c["status"] != "active":
        raise GoldError("بطاقة VIP غير صالحة")
    mk = 0.0
    for it in items:
        if it.get("weighed"):
            w = it["weighed"]
            if w.get("outside"):          # another shop's gold: no VIP discount out of its money
                continue
            wt = float(w.get("weight") or 0)
            mv = float(w.get("making_value") or 0)
            mk += mv * wt if (w.get("making_mode") or "gram") == "gram" else mv
        else:
            p = s.piece(it["code"])
            pr = s.piece_price(p)
            mk += float(pr.get("making") or 0)
    return c, round(mk * c["discount_pct"] / 100.0, 2)
