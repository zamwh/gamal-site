"""«القصات» (31 Dec 2026): the gold kept for making a chain longer, and what is cut off when one is made shorter. Weight only, no pieces.
A sale moves it by itself (core.create_sale writes the line together with the invoice, a voided invoice takes it back); the owner writes what
was there on the first day, what goes in or out by hand, or what the scale says. Lines are only added; the balance is their sum."""
import core
from core import GoldError

SCHEMA = """CREATE TABLE IF NOT EXISTS cuts (id TEXT PRIMARY KEY, ts TEXT NOT NULL, karat INTEGER NOT NULL, grams REAL NOT NULL, kind TEXT NOT NULL,
  invoice_id TEXT, user_id TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS ix_cuts_inv ON cuts(invoice_id);"""
KINDS = {"long": "تطويل", "short": "تقصير", "in": "إضافة", "out": "سحب", "weigh": "وزن فعلي", "back": "إلغاء فاتورة"}


def balance(s, karat=21):
    if __import__("book").on(s):
        return __import__("book").bal(s, "cuts", "g%d" % int(karat))
    return round(float(s.one("SELECT COALESCE(SUM(grams),0) g FROM cuts WHERE karat=?", (int(karat),))["g"]), 3)


def sale_line(s, uid, inv_id, karat, rz, note, ts):
    """rz > 0: the piece was made longer (the gold came out of the cuttings); rz < 0: shortened (it goes in). No commit: part of the sale."""
    s.db.execute("INSERT INTO cuts VALUES (?,?,?,?,?,?,?,?)", (core.new_id(), ts, int(karat), round(-rz, 3), "long" if rz > 0 else "short", inv_id, uid, note))


def board(s):
    rows = s.q("""SELECT c.*, u.name who, i.number FROM cuts c LEFT JOIN users u ON u.id=c.user_id LEFT JOIN invoices i ON i.id=c.invoice_id
                  ORDER BY c.ts DESC, c.rowid DESC LIMIT 200""")
    have = {r["karat"]: round(r["g"], 3) for r in s.q("SELECT karat, SUM(grams) g FROM cuts GROUP BY karat")}
    return {"have": [{"karat": k, "g": have.get(k, 0)} for k in sorted({21} | {k for k, g in have.items() if abs(g) > .0005})],
            "rows": [{"ts": r["ts"], "karat": r["karat"], "g": r["grams"], "kind": KINDS.get(r["kind"], ""), "who": r["who"] or "", "note": r["note"] or "", "number": r["number"] or ""} for r in rows]}


def move(s, uid, kind, grams, note="", karat=21):
    """By hand: in | out | weigh (the scale's word: the difference is written as a line of its own)."""
    s.require(uid, "owner", "manager", "accountant")
    if __import__("book").on(s):
        raise GoldError("مخزون القصات يُعدَّل من «الخزنة» ← «المطابقة»")
    try:
        g, k = round(float(grams), 3), int(karat or 21)
    except (TypeError, ValueError):
        raise GoldError("اكتب الوزن")
    if kind not in ("in", "out", "weigh") or k not in core.KARATS:
        raise GoldError("أمر غير معروف")
    if not (0 <= g < 100000) or (kind != "weigh" and g <= 0):
        raise GoldError("اكتب الوزن")
    have = balance(s, k)
    if kind == "out" and g > have + .0005:
        raise GoldError("مخزون القصات فيه %.2f جم فقط" % have)
    d = g if kind == "in" else -g if kind == "out" else round(g - have, 3)
    if d:
        s.db.execute("INSERT INTO cuts VALUES (?,?,?,?,?,?,?,?)", (core.new_id(), core.now(), k, d, kind, None, uid, str(note or "").strip()[:120]))
        s.log(uid, "cuts", "cuts", None, {"kind": kind, "grams": d, "karat": k})
    s.db.commit()
    return board(s)
