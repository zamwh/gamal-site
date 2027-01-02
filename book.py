"""The shop's money book and weight book (1 Jan 2027), one place for both.

One press = one operation (`bk`) with its lines (`bl`): an account, a unit (YER, SAR, USD, g21, g24, n) and how much came in (+) or went out (-).
Nothing is ever changed or removed: a balance is the sum of its lines, a mistake is put right by an operation that turns the first one round.
Currencies and karats are never added together. Operations travel between the site and the laptops as they are, each known by its own name, so the
same press arriving twice changes nothing and every book ends with the same sums (round_body / round_ / apply).

Accounts: d:<shift> a drawer · safe · kur الكريمي · srf الصراف · scrap الكسر · cuts القصات · links الوصلات · stock pieces' weight as it moves ·
deb:<invoice> what is left of a credit sale · cust:<phone> money a customer left with us · sup:<id>:v / :m / :g a supplier's gold in money, making, gold in
grams (below zero: we owe him) · ei:<operation>:g / :m one item with an outside shop (below zero: we owe) · adv:<person> an advance from the safe ·
oth:<id> somebody outside who lends us or borrows from us, money or gold (above zero: he owes us, below: we owe him) · plg gold held as a pledge · amn customers' gold kept with us in trust (each one's grams are in cust:<phone> as g21; never ours, never in the scrap) · diff:<where> what a count found short (+) or over (-).

It is asleep until «golive»: the opening balances are written once by the owner and the shop works by this book from then on."""
import datetime as dt
import json
import math
import re

import core
from core import GoldError, BOSS

CUR = ("YER", "SAR", "USD")
CURN = {"YER": "ريال يمني", "SAR": "ريال سعودي", "USD": "دولار"}
ACC = {"safe": "الخزنة", "kur": "الكريمي", "srf": "الصراف", "scrap": "الكسر", "cuts": "القصات", "links": "الوصلات", "stock": "القطع", "scale": "فرق الميزان", "plg": "الرهونات", "amn": "أمانات العملاء"}
GOLD = ("scrap", "cuts", "links")
ORG = ("دبي أصلي", "خليجي", "بدون تدخل")
OWN = "من رصيده"      # the mark of an old-gold line that comes out of the gold he left with us
SCHEMA = """
CREATE TABLE IF NOT EXISTS bk (id TEXT PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL, uid TEXT, who TEXT, party TEXT, ref TEXT, rev TEXT, d TEXT NOT NULL,
  far INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bl (op TEXT NOT NULL, n INTEGER NOT NULL, acct TEXT NOT NULL, unit TEXT NOT NULL, amt REAL NOT NULL, PRIMARY KEY (op, n));
CREATE INDEX IF NOT EXISTS ix_bl_acct ON bl(acct, unit);
CREATE INDEX IF NOT EXISTS ix_bk_kind ON bk(kind, ts);
CREATE INDEX IF NOT EXISTS ix_bk_party ON bk(party);
CREATE INDEX IF NOT EXISTS ix_bk_ref ON bk(ref);
CREATE INDEX IF NOT EXISTS ix_bk_rev ON bk(rev);
"""
KIND = {"golive": "بداية النظام", "deb0": "دين سابق", "sale": "بيع", "buy": "شراء ذهب", "open": "فتح درج", "acc": "استلام درج", "mv": "تسليم بين الأدراج", "cfg": "الأسعار والصرف",
        "ask": "طلب", "ans": "رد على طلب", "short": "تقصير", "long": "تطويل", "ext_in": "أخذنا من محل", "ext_out": "أخذ منا محل", "ext_set": "تسوية مع محل", "sup_in": "استلام من مورد",
        "sup_pay": "دفع لمورد", "sup_scrap": "كسر لمورد", "sup_adj": "تعديل حساب مورد", "exp": "مصروف", "cust_in": "إيداع عميل", "cust_out": "سحب عميل", "debt_pay": "سداد دين",
        "deb_back": "من فاتورة ملغاة للرصيد", "pledge": "رهن", "pledge_out": "تسليم رهن", "adv": "سلفة", "match": "مطابقة", "move": "نقل مبلغ", "rev": "تصحيح", "void": "إلغاء فاتورة",
        "paper": "حركة على الورق", "paper_ok": "كُتبت الورقة", "party": "محل أو مورد", "card": "بطاقة هدية",
        "cust_new": "عميل جديد", "oth_in": "استلام من حساب خارجي", "oth_out": "دفع لحساب خارجي", "oth0": "رصيد سابق لحساب خارجي",
        "am_in": "أمانة قطعة", "am_sold": "بيعت أمانة", "am_sub": "بدل أمانة", "am_out": "تسليم أمانة", "am_pay": "دفع بدل أمانة", "ext_note": "متابعة معلقة", "emp_back": "موظف أرجع سلفة", "open_g": "ذهب المحل بالوزن",
        "open_ok": "اعتماد الرصيد الافتتاحي"}


def ensure(s):
    s.db.executescript(SCHEMA)
    have = {r[1] for r in s.db.execute("PRAGMA table_info(pieces)")}
    for c in ("lent TEXT", "old_making REAL", "am TEXT", "am_who TEXT"):      # lent: the outside shop that has it now. am: a customer's own piece kept with us (holdings.py)
        if c.split()[0] not in have:
            s.db.execute("ALTER TABLE pieces ADD COLUMN " + c)
    if "origin" not in {r[1] for r in s.db.execute("PRAGMA table_info(invoice_items)")}:
        s.db.execute("ALTER TABLE invoice_items ADD COLUMN origin TEXT")
    if "cur" not in {r[1] for r in s.db.execute("PRAGMA table_info(shifts)")}:
        s.db.execute("ALTER TABLE shifts ADD COLUMN cur TEXT")       # {"counted": {…}, "expected": {…}, "got": {…}, "why": …} each currency apart
    if "cur" not in {r[1] for r in s.db.execute("PRAGMA table_info(desk_moves)")}:
        s.db.execute("ALTER TABLE desk_moves ADD COLUMN cur TEXT")
    s.db.execute("UPDATE pieces SET origin='خليجي' WHERE origin='خليجي مستورد'")
    s.db.execute("UPDATE pieces SET origin='بدون تدخل' WHERE origin='وطني محلي'")
    if s.mode == "live":                                             # no one removes or rewrites a paper or a movement, the owner too
        for t, what in (("bk", "DELETE"), ("bk", "UPDATE"), ("bl", "DELETE"), ("bl", "UPDATE"), ("invoice_items", "DELETE"), ("vouchers", "DELETE"), ("supplier_tx", "DELETE"),
                        ("shifts", "DELETE"), ("stocktakes", "DELETE"), ("desk_moves", "DELETE"), ("trade_ins", "DELETE"), ("exchanges", "DELETE"), ("card_tx", "DELETE")):
            s.db.execute("CREATE TRIGGER IF NOT EXISTS keep_%s_%s BEFORE %s ON %s BEGIN SELECT RAISE(ABORT, 'السجل لا يُمسح ولا يُعدَّل'); END" % (t, what.lower(), what, t))
        s.db.execute("CREATE TRIGGER IF NOT EXISTS keep_debts_delete BEFORE DELETE ON debts WHEN OLD.kind<>'opening' BEGIN SELECT RAISE(ABORT, 'السجل لا يُمسح ولا يُعدَّل'); END")
        # the real shop works by this book from its first minute (2 Jan 2027): nobody has to switch it on. A real book that already worked the old way is left as it is
        if s.setting("book_on") is None and not any(s.one("SELECT 1 FROM %s LIMIT 1" % t) for t in ("pieces", "invoices", "debts", "shifts", "suppliers")):
            s.set_setting("book_on", {"ts": core.now(), "by": ""}, False)
    s.db.commit()


def on(s):
    return bool(s.setting("book_on"))


def unopened(s):
    """The real shop's book works, and nobody has written yet what the safe and the other places opened with."""
    return on(s) and s.mode == "live" and not s.one("SELECT 1 FROM bk WHERE kind='golive' LIMIT 1")


def clock(s):
    """The shop's time in every book: the site's server may live in another country's clock."""
    if core.past().get("ts") or not site(s):
        return core.now()
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)).replace(tzinfo=None, microsecond=0).isoformat(sep=" ")


def site(s):
    """The website's own book (the shop's laptops hold no such keys)."""
    return bool(s.setting("pos_keys"))


# ================================================================ small things
def num(v, name="المبلغ", low=0.0, high=1e12):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise GoldError(name + " غير صحيح")
    if not math.isfinite(x) or not low <= x <= high:
        raise GoldError(name + " غير صحيح")
    return round(x, 3)


def txt(v, n=80):
    return " ".join(str(v or "").split())[:n]


def need(v, name, n=80):
    t = txt(v, n)
    if len(t) < 2:
        raise GoldError("اكتب " + name)
    return t


def money(x, cur="YER"):
    x = round(float(x), 2)
    return ("{:,.0f}" if x == round(x) else "{:,.2f}").format(x) + {"YER": " ر.ي", "SAR": " ر.س", "USD": " $"}.get(cur, "")


def gr(x):
    return ("%.3f" % x).rstrip("0").rstrip(".") + " جم"


def g(k):
    return "g%d" % int(k or 21)


def late():
    return bool(core.past().get("late"))


def person(s, uid):
    """{id, name, role}: the same person in every book."""
    i = str(uid or "")
    if i.startswith("desk-"):
        r = s.one("SELECT id, name, role FROM desk_users WHERE id=?", (i[5:],))
        if r:
            return dict(r)
    u = s.user(uid) or {}
    return {"id": i, "name": u.get("name") or "", "role": u.get("role") or "seller"}


def boss(me):
    return me["role"] in BOSS


def phone_of(d, must=True):
    import ops
    p = ops._norm_phone(d.get("phone"))
    if must and len(p) < 7:
        raise GoldError("اكتب جوال العميل")
    return p


# ================================================================ the book itself
def bal(s, acct, unit="YER"):
    return round(float(s.one("SELECT COALESCE(SUM(amt),0) a FROM bl WHERE acct=? AND unit=?", (acct, unit))["a"]), 3) + 0.0


def units(s, acct):
    return {r["unit"]: round(r["a"], 3) + 0.0 for r in s.q("SELECT unit, SUM(amt) a FROM bl WHERE acct=? GROUP BY unit", (acct,))}


def curs(s, acct):
    u = units(s, acct)
    return {c: u.get(c, 0.0) for c in CUR}


def op(s, oid):
    r = s.one("SELECT * FROM bk WHERE id=?", (str(oid or ""),))
    return dict(r, d=json.loads(r["d"])) if r else None


def lines(s, oid):
    return [[r["acct"], r["unit"], r["amt"]] for r in s.q("SELECT acct, unit, amt FROM bl WHERE op=? ORDER BY n", (oid,))]


def undone(s, oid):
    return bool(s.one("SELECT 1 FROM bk WHERE rev=?", (oid,)))


def post(s, oid, kind, me, d, ls, party="", ref="", rev=""):
    """One operation with its lines, saved with whatever the caller is saving (no commit). False: it is already in the book."""
    made = (core.past().get("ops") or {}).get(oid)                    # written down after it happened on the other laptop: exactly as it was there
    if made:
        return take(s, made, 0)
    ls = [[a, u, round(float(x), 3)] for a, u, x in ls if abs(float(x)) > .0004]
    r = {"id": oid, "ts": clock(s), "kind": kind, "uid": me.get("id") or "", "who": me.get("name") or "", "party": party or "", "ref": ref or "", "rev": rev or "", "d": d, "l": ls}
    if not take(s, r, 0):
        return False
    core.past().setdefault("made", []).append(oid) if core.past() else None
    return True


def take(s, r, far):
    """Write an operation made here (far=0) or heard from another book (far=1), once, with what follows from it in the other tables."""
    if s.one("SELECT 1 FROM bk WHERE id=?", (r["id"],)):
        return False
    s.db.execute("INSERT INTO bk (id,ts,kind,uid,who,party,ref,rev,d,far) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (r["id"], r["ts"], r["kind"], r["uid"], r["who"], r["party"], r["ref"], r["rev"], json.dumps(r["d"], ensure_ascii=False, default=str), far))
    s.db.executemany("INSERT INTO bl (op,n,acct,unit,amt) VALUES (?,?,?,?,?)", [(r["id"], i, a, u, float(x)) for i, (a, u, x) in enumerate(r["l"])])
    _follow(s, r)
    return True


def dump(s, ids):
    out = []
    for i in ids:
        r = s.one("SELECT id,ts,kind,uid,who,party,ref,rev,d FROM bk WHERE id=?", (i,))
        if r:
            out.append(dict(r, d=json.loads(r["d"]), l=lines(s, i)))
    return out


def _weigh(s, w, ts, back=False):
    """{code: [before, after]}: the difference is added, so two books that heard things in another order still agree."""
    for code, (a, b) in (w or {}).items():
        s.db.execute("UPDATE pieces SET weight=ROUND(weight+?,3), updated_at=? WHERE code=?", ((a - b) if back else (b - a), ts, code))


def _people(s, d):
    if d.get("phone") and d.get("name"):
        import ops
        ops.upsert_customer(s, d["name"], d["phone"], False)


def _voucher(s, r):
    d = r["d"]
    if d.get("vno") and not s.one("SELECT 1 FROM vouchers WHERE number=?", (d["vno"],)):
        k = {"RC": "receipt", "PY": "out", "RH": "pledge"}.get(d["vno"][:2], "receipt")
        uid = r["uid"] if s.one("SELECT 1 FROM users WHERE id=?", (r["uid"],)) else "desk-" + r["uid"]
        s.db.execute("INSERT INTO vouchers (number,kind,phone,name,amount,balance_after,ts,invoice,note,user_id,method) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (d["vno"], k, d.get("phone") or "", d.get("name") or d.get("to") or "", float(d.get("total") or 0), float(d.get("left") or 0), r["ts"], r["ref"] or None, txt(d.get("vnote"), 200),
                      uid, "cash" if any(p["m"] == "cash" for p in d.get("pays") or []) or not d.get("pays") else "transfer"))


def _follow(s, r):
    """What an operation changes outside the book. The same in every book, whoever made it."""
    k, d = r["kind"], r["d"]
    if k == "golive":
        s.set_setting("book_on", {"ts": r["ts"], "by": r["who"]}, False)
        s.db.execute("UPDATE pieces SET old_making=making_value, making_value=0 WHERE making_value<>0 AND status IN ('available','reserved','inactive')")
    elif k in ("am_in", "am_sub", "am_out"):
        holdings.follow(s, k, r, d)
    elif k in ("short", "long"):
        _weigh(s, d.get("w"), r["ts"])
    elif k == "ext_out" and d.get("code"):
        s.db.execute("UPDATE pieces SET lent=?, updated_at=? WHERE code=?", (d["shop"], r["ts"], d["code"]))
    elif k == "ext_set" and d.get("code"):
        if d["how"] == "back":
            s.db.execute("UPDATE pieces SET lent=NULL, updated_at=? WHERE code=?", (r["ts"], d["code"]))
        elif d.get("gone"):                                            # he keeps it: paid for in scrap or in money
            s.db.execute("UPDATE pieces SET lent=NULL, status='inactive', notes=?, updated_at=? WHERE code=?", ("راحت لمحل " + d["shop"], r["ts"], d["code"]))
    elif k == "debt_pay":
        _people(s, d)
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,voucher,note,user_id,method,seq) VALUES (?,?,?,'payment',?,?,?,?,?,?,0)",
                     (d["phone"], d["name"], r["ts"], -float(d["total"]), r["ref"], d.get("vno"), "سداد الفاتورة " + r["ref"], r["uid"],
                      "cash" if any(p["m"] == "cash" for p in d["pays"]) else "transfer"))
    elif k == "deb_back":
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,seq) VALUES (?,?,?,'adjust',?,?,?,0)", (d["phone"], d["name"], r["ts"], float(d["total"]), r["ref"], "انتقل لرصيد العميل"))
    elif k in ("cust_in", "pledge", "cust_new"):
        _people(s, d)
    elif k == "deb0" and d.get("old"):                                 # a debt from before, written by hand after the first day
        _people(s, d)
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,due,seq) VALUES (?,?,?,'sale',?,?,?,?,0)", (d["phone"], d["name"], r["ts"], d["debt"], r["ref"], "دين سابق", d.get("due") or None))
    elif k == "sale" and d.get("debt") and site(s) and not d.get("desk") and not s.one("SELECT 1 FROM debts WHERE invoice=? AND kind='sale'", (r["ref"],)):
        _people(s, d)
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,due,seq) VALUES (?,?,?,'sale',?,?,?,?,0)",
                     (d["phone"], d["name"], r["ts"], d["debt"], r["ref"], "فاتورة " + r["ref"], d.get("due")))
    elif k == "void" and d.get("debt") and site(s) and not s.one("SELECT 1 FROM debts WHERE invoice=? AND kind='adjust'", (r["ref"],)):
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,seq) VALUES (?,?,?,'adjust',?,?,?,0)", (d["phone"], d["name"], r["ts"], -d["debt"], r["ref"], "إلغاء الفاتورة " + r["ref"]))
    elif k == "rev":
        w = d.get("of") or {}
        _weigh(s, w.get("w"), r["ts"], True)
        holdings.unfollow(s, d["kind"], r, w)
        if d["kind"] == "ext_out" and w.get("code"):
            s.db.execute("UPDATE pieces SET lent=NULL WHERE code=?", (w["code"],))
        if d["kind"] == "ext_set" and w.get("code"):
            s.db.execute("UPDATE pieces SET lent=?, status=CASE WHEN status='inactive' THEN 'available' ELSE status END WHERE code=?", (w["shop"], w["code"]))
        if d["kind"] == "deb0":
            s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,seq) VALUES (?,?,?,'adjust',?,?,?,0)", (w["phone"], w["name"], r["ts"], -float(w["debt"]), r["ref"], "تصحيح دين سابق"))
        if d["kind"] == "debt_pay":
            s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,invoice,note,seq) VALUES (?,?,?,'adjust',?,?,?,0)",
                         (w["phone"], w["name"], r["ts"], float(w["total"]), r["ref"], "تصحيح السداد " + (w.get("vno") or "")))
    elif k == "party" and d.get("t") == "sup" and not s.one("SELECT 1 FROM suppliers WHERE id=?", (r["party"],)):
        s.db.execute("INSERT INTO suppliers (id,name,phone,notes,created_at) VALUES (?,?,?,?,?)", (r["party"], d["name"], d.get("phone") or "", d.get("note") or "", r["ts"]))
    if k in ("debt_pay", "cust_in", "cust_out", "sup_pay", "exp", "pledge", "ext_set", "am_pay", "emp_back", "oth_in", "oth_out"):
        _voucher(s, r)


# ================================================================ between the site and the laptops
def round_body(s):
    """From a laptop: the operations the site may not have, oldest first."""
    a = int(s.setting("book_up") or 0)
    rows = s.q("SELECT rowid r, id FROM bk WHERE rowid>? AND far=0 ORDER BY rowid LIMIT 150", (a,))
    top = rows[-1]["r"] if rows else (s.one("SELECT MAX(rowid) r FROM bk") or {}).get("r") or a
    return {"dn": int(s.setting("book_dn") or 0), "ops": dump(s, [r["id"] for r in rows]), "top": top}


def round_(s, d):
    """On the site: take theirs, give back what came after the last one they saw."""
    n = 0
    for r in (d.get("ops") or [])[:150]:
        if _sound(r):
            n += bool(take(s, r, 1))
    dn = int(d.get("dn") or 0)
    top = (s.one("SELECT MAX(rowid) r FROM bk") or {}).get("r") or 0
    if dn > top:                                                       # another book here (restored): from the first line
        dn = 0
    mine = {r["id"] for r in d.get("ops") or []}
    rows, size, out = s.q("SELECT rowid r, id FROM bk WHERE rowid>? ORDER BY rowid LIMIT 120", (dn,)), 0, []
    last = dn
    for r in rows:
        last = r["r"]
        if r["id"] in mine:
            continue
        x = dump(s, [r["id"]])[0]
        size += len(json.dumps(x, ensure_ascii=False))
        if out and size > 120_000:
            last = r["r"] - 1
            break
        out.append(x)
    s.db.commit()
    return {"ops": out, "dn": last, "more": last < top, "on": on(s)}


def _sound(r):
    try:
        return bool(re.fullmatch(r"[0-9a-z]{8,64}", r["id"]) and r["kind"] in KIND and isinstance(r["d"], dict) and len(r["l"]) < 400 and
                    all(isinstance(a, str) and isinstance(u, str) and math.isfinite(float(x)) for a, u, x in r["l"]))
    except (KeyError, TypeError, ValueError):
        return False


def apply(s, r, sent):
    """On a laptop: the site's answer (the book is held). True when there is more to fetch."""
    for x in r.get("ops") or []:
        if _sound(x):
            take(s, x, 1)
    s.set_setting("book_dn", int(r.get("dn") or 0), False)
    if sent:
        s.set_setting("book_up", int(sent.get("top") or 0), False)
    s.db.commit()
    return bool(r.get("more")) or len((sent or {}).get("ops") or []) >= 150


def again(s):
    """The site's book is another one now: everything is sent and asked for again (what is already there is known by its name)."""
    s.set_setting("book_up", 0, False)
    s.set_setting("book_dn", 0, False)


# ================================================================ prices and currencies
def cfg(s):
    out = {"usd": 0, "sar": 0}
    for r in s.q("SELECT d FROM bk WHERE kind IN ('golive','cfg') AND ts<=? ORDER BY ts, rowid", (core.past().get("ts") or "9",)):
        out.update({k: v for k, v in (json.loads(r["d"]).get("cfg") or {}).items() if v not in (None, "")})
    return out


def rate(s, cur):
    for r in (core.past().get("ops") or {}).values() if cur != "YER" else ():      # written down after it happened: the rate it was done with
        for p in list(r["d"].get("pays") or []) + list(r["d"].get("change") or []) + list(r["d"].get("bal") or []):
            if p.get("cur") == cur and p.get("rate"):
                return float(p["rate"])
    return 1.0 if cur == "YER" else float(cfg(s)["usd" if cur == "USD" else "sar"] or 0)


def price_why(s, gp, ref):
    """The seller sells at the price he agrees on, no range and nobody's word (1 Jan 2027). "zero": so far that a figure is missing or extra, he is asked once."""
    return "zero" if gp > ref * 1.6 or gp < ref * .6 else ""


def shop_drawer(s, me):
    """The drawer this person's cash goes in: his own on the phones, the shop's on the laptops; the safe for the management when none is open."""
    import ops
    if core.past().get("desk"):
        return "d:" + core.past()["desk"]
    if site(s):
        sh = s.one("SELECT id FROM shifts WHERE desk=? AND closed_at IS NULL", (me["id"],))
    else:
        sh = s.one("SELECT id FROM shifts WHERE closed_at IS NULL AND desk IS NULL ORDER BY opened_at DESC LIMIT 1")
    return "d:" + sh["id"] if sh else ""


def _cash(s, me):
    a = shop_drawer(s, me)
    if a:
        return a
    if holdings.keeper(me) or late():
        return "safe"
    raise GoldError("افتح درجك أولاً")


def pays_of(s, me, rows, out=False, gift=False):
    """[{m: cash|kur|srf|bal, cur, amt, src}] checked → (rows, lines, value in Yemeni rials). out: the money leaves us (src: from which drawer or the safe)."""
    res, ls, val, sign = [], [], 0.0, -1 if out else 1
    for p in (rows or [])[:12]:
        m, cur, amt = str((p or {}).get("m") or ""), str((p or {}).get("cur") or "YER"), num((p or {}).get("amt") or 0)
        if not amt:
            continue
        if m not in ("cash", "kur", "srf") + (("gift",) if gift else ()) or cur not in CUR:
            raise GoldError("طريقة الدفع غير صحيحة")
        r = rate(s, cur)
        if not r:
            r = float(p.get("rate") or 0) if late() else 0
        acct = m if m != "cash" else str(p.get("src") or "") or _cash(s, me)
        if m == "cash" and p.get("src"):
            if acct.startswith("oth:"):                               # somebody lends it: he pays it himself, and it is owed to him
                if acct[4:] not in parties(s, "oth") or not out:
                    raise GoldError("الحساب الخارجي غير موجود")
            elif acct != "safe" and not s.one("SELECT 1 FROM shifts WHERE id=? AND closed_at IS NULL", (acct[2:],)) and not late():
                raise GoldError("الدرج الذي اخترته مغلق")
            if acct != shop_drawer(s, me) and not (holdings.keeper(me) if acct == "safe" else boss(me)) and not late():
                raise GoldError("الدفع من درج آخر أو من الخزنة للمالك أو المحاسب")
        row = {"m": m, "cur": cur, "amt": amt, "rate": r, "src": acct}
        res.append(row)
        if m != "gift":
            ls.append([acct, cur, sign * amt])
        val += amt * r
    return res, ls, round(val, 2)


def rates_ok(s, rows):
    for p in rows:
        if not p["rate"]:
            raise GoldError("سعر صرف %s لم يُكتب. يكتبه المالك أو المحاسب من «الخزنة»" % CURN[p["cur"]])


def where(s, acct):
    if acct.startswith("d:"):
        r = s.one("SELECT u.name, h.desk FROM shifts h LEFT JOIN users u ON u.id=h.user_id WHERE h.id=?", (acct[2:],)) or {}
        return "درج " + (r.get("name") or "") if r.get("desk") else "درج المحل"
    if acct.startswith("oth:"):
        return "سلفة من " + (parties(s, "oth").get(acct[4:]) or {"name": "حساب خارجي"})["name"]
    return ACC.get(acct, acct)


def enough(s, ls):
    """No cash and no gold leaves a place that hasn't got it (not asked again when it is being written down after it happened).
    The two accounts may go below zero (his rule, 2 Jan 2027): that is money we owe them, settled later; cash that isn't there is lent by somebody (oth:)."""
    if late():
        return
    out = {}
    for a, u, x in ls:
        if a in ("safe",) + GOLD or a.startswith("d:"):
            out[(a, u)] = out.get((a, u), 0) + x
    for (a, u), x in out.items():
        if x < 0:
            have = bal(s, a, u)
            if have + x < -.004:
                h = money(max(0, have), u) if u in CUR else gr(max(0, have))
                if site(s) and a.startswith("d:"):                       # a seller counts his drawer before he is told what is in it
                    raise GoldError("الدرج لا يكفي. اطلب سلفة من الخزنة")
                raise GoldError("%s فيه %s فقط%s" % (where(s, a), h, ". اطلب سلفة من الخزنة" if a.startswith("d:") else ". اختر من خانة «من أين» الكريمي أو الصراف أو سلفة من حساب خارجي" if u in CUR else ". سجّل سلفة ذهب من «حسابات خارجية» أولاً"))


def vno(s, pre):
    k = {"RC": "receipt", "PY": "out", "RH": "pledge"}[pre]
    if (core.past().get("vno") or {}).get(k):
        return core.past()["vno"][k]
    if site(s):
        import desk
        return desk._next(s, pre)
    n = (s.one("SELECT COUNT(*) c FROM vouchers WHERE number LIKE ?", (pre + "-0%",)) or {"c": 0})["c"] + 1
    while s.one("SELECT 1 FROM vouchers WHERE number=?", ("%s-%05d" % (pre, n),)):
        n += 1
    return "%s-%05d" % (pre, n)


def tell(s, title, body=""):
    if not late() and not getattr(s, "_quiet", False):
        import ops
        ops.notify(s, "shift", title, body)


# ================================================================ a sale
def sale_items(s, me, d):
    """What the screen sends → what the program's own sale takes: every line with its whole amount (`sum`), the pieces' one total shared by weight and karat."""
    items, whole = [], []
    for it in d.get("items") or []:
        it = dict(it or {})
        if it.get("scrap"):
            x = it["scrap"]
            w = num(x.get("weight"), "وزن الكسر", .01, 5000)
            it = {"weighed": {"type": txt(x.get("name"), 60) or "كسر ذهب", "weight": w, "karat": 21, "amount": num(x.get("amount"), "مبلغ الكسر", 1), "origin": x.get("origin") if x.get("origin") in ORG else ORG[2]},
                  "kind": "scrap"}
        elif it.get("ext"):
            o = op(s, it["ext"]) or {}
            if o.get("kind") != "ext_in" or o["d"].get("what") != "piece":
                raise GoldError("القطعة الخارجية غير موجودة")
            if not late() and not ext_state(s, o)["open"]:
                raise GoldError("قطعة «%s» بيعت أو انتهت من قبل" % o["d"]["name"])
            it = {"weighed": {"type": o["d"]["name"], "weight": o["d"]["g"], "karat": 21, "amount": num(it.get("amount"), "مبلغ القطعة", 1), "outside": True}, "kind": "ext", "ext": o["id"]}
        elif it.get("added"):
            x = it["added"]
            it = {"weighed": {"type": "تطويل " + txt(x.get("title"), 50), "weight": num(x.get("g"), "الوزن", .01, 5000), "karat": int(x.get("karat") or 21), "amount": num(x.get("amount"), "المبلغ", 1)},
                  "kind": "added", "added": x}
        elif not (it.get("weighed") and it["weighed"].get("amount")):
            whole.append(it)
            if it.get("price") not in (None, ""):                     # each piece with the amount the employee wrote for it
                it["price"] = num(it["price"], "قيمة القطعة", 1)
        items.append(it)
        if it.get("weighed") and site(s) and not it["weighed"].get("code"):
            it["weighed"]["code"] = "KX" + core.new_id()[:10].upper()              # the phones' own names for gold that has no label
    if whole:
        each = all(it.get("price") for it in whole)
        if not each and any(it.get("price") for it in whole):
            raise GoldError("اكتب قيمة كل قطعة")
        total = sum(it["price"] for it in whole) if each else num(d.get("price"), "إجمالي البيع", 1)
        ws = []
        for it in whole:
            if it.get("weighed"):
                w, k = float(it["weighed"]["weight"]), int(it["weighed"].get("karat") or 21)
            else:
                p = s.piece(str(it.get("code") or "").strip().upper())
                if p.get("lent") and not late():
                    raise GoldError("القطعة %s عند %s" % (p["code"], p["lent"]))
                if p.get("am") and not late() and p["code"] not in (d.get("am_ok") or []):
                    raise GoldError("القطعة %s أمانة للعميل %s. امسحها من جديد ووافق على بيعها" % (p["code"], p["am_who"]))
                w, k = round(p["weight"] + float(it.get("resize") or 0), 3), p["karat"]
            ws.append((w, s.gram_price(k, "sell")))
        base = sum(w * r for w, r in ws)
        if not base > 0:
            raise GoldError("وزن القطع غير صحيح")
        left = round(total)
        for i, (it, (w, r)) in enumerate(zip(whole, ws)):
            it["sum"] = round(it.pop("price")) if each else left if i == len(ws) - 1 else round(total * w * r / base)
            left -= it["sum"]
            it["making"] = None
        if not late():
            for it, x in zip(whole, ws) if each else ():
                _price_ok(s, me, d, it["sum"], [x])
            if not each:
                _price_ok(s, me, d, total, ws)
    return items


def _price_ok(s, me, d, total, ws):
    k = total / sum(w * r for w, r in ws)
    worst = max(ws, key=lambda x: abs(x[1] * k - x[1]))
    gp, ref = worst[1] * k, worst[1]
    if price_why(s, gp, ref) and not d.get("sure"):
        raise GoldError("راجع المبلغ: سعر الجرام الناتج %s. يمكن فيه صفر زائد أو ناقص" % "{:,.0f}".format(gp))


def sale_pays(s, me, d, total):
    """How the customer pays `total` (below zero: we pay him) → everything the book needs. Raises when the money doesn't add up."""
    rows, ls, val = pays_of(s, me, d.get("pays"), gift=True)
    back, bls, bval = pays_of(s, me, [dict(x, m=x.get("m") or "cash") for x in d.get("change") or []], out=True)
    phone = phone_of(d, False)
    credit = bool(d.get("credit"))
    none = [p for p in rows + back if not p["rate"]]
    from_bal = []
    for b in (d.get("bal") or [])[:3]:                                # money he left with us before
        cur, amt = b.get("cur"), num(b.get("amt") or 0)
        if amt:
            if cur not in CUR or len(phone) < 7:
                raise GoldError("الرصيد المسبق يحتاج جوال العميل")
            if not late() and bal(s, "cust:" + phone, cur) + .004 < amt:
                raise GoldError("رصيد العميل %s فقط" % money(bal(s, "cust:" + phone, cur), cur))
            from_bal.append({"cur": cur, "amt": amt, "rate": rate(s, cur)})
            none += [] if rate(s, cur) else [from_bal[-1]]
            val += amt * rate(s, cur)
    if none and not late():                                            # no rate written yet: one foreign amount that covers the bill says its own
        if len(none) == 1 and none[0] in rows and not credit and not back and total - val > 0:
            none[0]["rate"] = round((total - val) / none[0]["amt"], 4)
            val = total
        else:
            rates_ok(s, none)
    rest = round(total - val + bval, 2)
    tol = max([100.0] + [p["rate"] for p in rows + back if p["cur"] != "YER"])      # coins of another currency are not given back
    if credit:
        if total <= 0:
            raise GoldError("لا يوجد مبلغ يُسجَّل دين")
        if rest <= 0:
            raise GoldError("المدفوع يغطي الفاتورة. أزل «آجل»")
        if len(phone) < 7:
            raise GoldError("البيع الآجل يحتاج جوال العميل")
    elif abs(rest) > tol + .5 and not late():
        raise GoldError(("باقي على العميل %s" if rest > 0 else "المدفوع زائد %s. اكتب الباقي الذي رجعته له") % money(abs(rest)))
    enough(s, ls + bls)
    return {"pays": rows, "change": back, "bal": from_bal, "lines": ls + bls + [["cust:" + phone, b["cur"], -b["amt"]] for b in from_bal], "debt": rest if credit else 0,
            "odd": 0 if credit else rest, "phone": phone, "gift": sum(p["amt"] for p in rows if p["m"] == "gift")}


def gold_ok(s, phone, grams):
    """Has he that much gold with us?"""
    if not late() and bal(s, "cust:" + phone, "g21") + .004 < grams:
        raise GoldError("رصيده من الذهب %s فقط" % gr(max(0, bal(s, "cust:" + phone, "g21"))))


def sale_done(s, me, v, d, pay, items):
    """Inside the sale being saved (`v`: id, number, total): its one operation."""
    ls, n = list(pay["lines"]), v["number"]
    if pay["debt"]:
        ls.append(["deb:" + n, "YER", pay["debt"]])
    ext = []
    for it in items:
        w = it.get("weighed") or {}
        if it.get("kind") == "scrap":
            ls.append(["scrap", g(w["karat"]), -float(w["weight"])])
        elif it.get("kind") == "ext":
            ls.append(["ei:%s:sold" % it["ext"], "n", 1])
            ext.append(it["ext"])
    for r in s.q("""SELECT ii.resize, ii.karat, p.code FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id WHERE ii.invoice_id=? AND ii.resize<>0""", (v["id"],)):
        ls += [["cuts", g(r["karat"]), -r["resize"]], ["stock", g(r["karat"]), r["resize"]]]
    own = 0.0
    for t in s.q("SELECT karat, weight, note FROM trade_ins WHERE invoice_id=?", (v["id"],)):
        ls.append(["scrap", g(t["karat"]), t["weight"]])
        if t["note"] == OWN:                                          # his own gold that we kept: from now on it is ours
            own = round(own + t["weight"], 3)
    if own:
        if len(pay["phone"]) < 7:
            raise GoldError("رصيد الذهب يحتاج جوال العميل")
        gold_ok(s, pay["phone"], own)
        ls += [["cust:" + pay["phone"], "g21", -own], ["amn", "g21", -own]]
    due = (s.one("SELECT due FROM debts WHERE invoice=? AND kind='sale'", (n,)) or {}).get("due")
    post(s, "s" + v["id"], "sale", me, {"no": n, "inv": v["id"], "desk": core.past().get("desk") or "", "name": v.get("customer_name") or "", "phone": pay["phone"], "total": v["total"], "pays": pay["pays"],
         "change": pay["change"], "bal": pay["bal"], "debt": pay["debt"], "odd": pay["odd"], "due": due, "ext": ext, "gold": own}, ls, party=pay["phone"], ref=n)
    holdings.ams_sold(s, me, v)
    for it in items:
        if it.get("kind") == "added":
            _long(s, me, dict(it["added"], inv=n), "z" + v["id"])
    pg = "g" + v["id"]
    if (core.past().get("ops") or {}).get(pg):
        take(s, core.past()["ops"][pg], 0)
    elif d.get("pledge") and not late():                               # he leaves gold for what is left on him, in the same press
        if not pay["debt"]:
            raise GoldError("الرهن يرتبط بفاتورة عليها دين")
        return do_pledge(s, me, dict(d["pledge"], no=n), pg)["number"]


def void(s, me, inv):
    """A cancelled sale or purchase turned round. Money goes back to the drawer it was in while that is open, else it is the safe's."""
    o = s.one("SELECT id FROM bk WHERE ref=? AND kind IN ('sale','buy') AND id=?", (inv["number"], ("s" if inv["kind"] == "sale" else "b") + inv["id"]))
    if not o:
        return
    holdings.ams_void(s, me, inv)
    x = op(s, o["id"])
    ls = []
    for a, u, v in lines(s, x["id"]):
        if a.startswith("d:"):
            sh = s.one("SELECT closed_at, desk FROM shifts WHERE id=?", (a[2:],)) or {"closed_at": "?", "desk": ""}
            if sh["closed_at"]:
                a = "safe" if sh["desk"] or site(s) else shop_drawer(s, me) or "safe"
        ls.append([a, u, -v])
    post(s, "v" + inv["id"], "void", me, {"no": inv["number"], "total": x["d"].get("total"), "phone": x["d"].get("phone") or "", "name": x["d"].get("name") or "", "debt": x["d"].get("debt") or 0,
                                          "why": inv.get("void_reason") or ""}, ls, party=x["party"], ref=inv["number"], rev=x["id"])
    z = op(s, "z" + inv["id"])
    if z:
        _turn(s, me, z, "إلغاء الفاتورة " + inv["number"], "y" + inv["id"])


def buy_check(s, me, d):
    """Before anything of a purchase is written: does the money add up, and is it there?"""
    if late():
        return
    total = sum(round(float(i["weight"]) * float(i.get("gram_price") or s.gram_price(int(i["karat"]), "buy"))) for i in d["items"])
    rows, ls, val = pays_of(s, me, d.get("pays") or [{"m": "cash", "cur": "YER", "amt": total}], out=True)
    rates_ok(s, rows)
    tol = max([1.0] + [p["rate"] for p in rows if p["cur"] != "YER"])
    if abs(val - total) > tol + .5:
        raise GoldError("المدفوع %s والمطلوب %s" % (money(val), money(total)))
    enough(s, ls)


def card(s, uid, cid, amount, method, number):
    """A gift card sold or charged."""
    me = person(s, uid)
    post(s, core.new_id(), "card", me, {"name": number, "total": amount}, [[_cash(s, me) if method != "transfer" else "kur", "YER", amount]], ref=number)


def buy_done(s, me, inv, d):
    """Gold bought: from his drawer (or the accounts), never on credit."""
    total = float(inv["total"])
    rows = d.get("pays")
    if not rows:
        rows = [{"m": "cash", "cur": "YER", "amt": total}]
    rows, ls, val = pays_of(s, me, rows, out=True)
    if not late():
        rates_ok(s, rows)
        tol = max([1.0] + [p["rate"] for p in rows if p["cur"] != "YER"])
        if abs(val - total) > tol + .5:
            raise GoldError("المدفوع %s والمطلوب %s" % (money(val), money(total)))
    enough(s, ls)
    for it in inv["items"]:
        if it.get("as_scrap"):
            ls.append(["scrap", g(it["karat"]), it["weight"]])
    post(s, "b" + inv["id"], "buy", me, {"no": inv["number"], "inv": inv["id"], "desk": core.past().get("desk") or "", "name": inv.get("customer_name") or "", "total": total, "pays": rows}, ls, ref=inv["number"])
    return rows


# ================================================================ longer and shorter
TOL = .1      # grams: the scale's own doubt


def _piece(s, code):
    import ops
    p = s.one("SELECT * FROM pieces WHERE code=?", (ops.scan_code(code)[:20],))
    if not p:
        raise GoldError("لا توجد قطعة بهذا الرقم: " + str(code or "—")[:20])
    if p.get("lent") and not late():
        raise GoldError("القطعة عند " + p["lent"])
    if p["status"] not in ("available", "sold", "reserved") and not late():
        raise GoldError("القطعة موقوفة")
    return p


def do_short(s, me, d, oid):
    p = _piece(s, d.get("code"))
    cut, w0 = num(d.get("cut"), "الوزن المزال", .01, 5000), p["weight"]
    w1 = num(d.get("w1"), "الوزن الجديد", .01, 5000) if d.get("w1") not in (None, "") else round(w0 - cut, 3)
    if not late() and abs(w0 - cut - w1) > TOL:
        raise GoldError("الأوزان لا تتطابق: كانت %s وانقص منها %s، فيجب أن يصبح %s" % (gr(w0), gr(cut), gr(w0 - cut)))
    k = g(p["karat"])
    post(s, oid, "short", me, {"code": p["code"], "title": p.get("title") or p["type"], "sold": p["status"] == "sold", "cut": cut, "w": {p["code"]: [w0, w1]}},
         [["stock", k, w1 - w0], ["cuts", k, cut], ["scale", k, round(w0 - w1 - cut, 3)]], ref=p["code"])
    return {"id": oid, "w": w1}


def do_long(s, me, d, oid):
    p = _piece(s, d.get("code"))
    if p["status"] == "sold" and not late():
        raise GoldError("القطعة مباعة: التطويل لها بفاتورة للذهب المضاف")
    _long(s, me, d, oid)
    return {"id": oid, "w": s.one("SELECT weight w FROM pieces WHERE code=?", (p["code"],))["w"]}


def _long(s, me, d, oid):
    p = _piece(s, d.get("code"))
    k, ls, w, src, add = g(p["karat"]), [], {}, [], 0.0
    seen = {p["code"]}
    for i, x in enumerate((d.get("src") or [])[:20]):
        gg = num(x.get("g"), "الوزن", .01, 5000)
        t = x.get("t")
        if t == "cuts":
            ls.append(["cuts", k, -gg])
            src.append({"t": t, "g": gg})
        elif t == "links":
            ls.append(["links", k, -gg])
            src.append({"t": t, "g": gg})
        elif t == "piece":
            q = _piece(s, x.get("code"))
            if q["code"] in seen:
                raise GoldError("القطعة %s مكررة" % q["code"])
            seen.add(q["code"])
            if q["status"] != "available" and not late():
                raise GoldError("القطعة %s غير متاحة في المحل" % q["code"])
            if q["karat"] != p["karat"]:
                raise GoldError("العيار مختلف بين القطعتين")
            w0 = q["weight"]
            w1 = num(x.get("w1"), "الوزن الجديد للقطعة المصدر", .01, 5000)
            if not late() and abs(w0 - gg - w1) > TOL:
                raise GoldError("القطعة %s: كانت %s وانتقل منها %s، فيجب أن يصبح وزنها %s" % (q["code"], gr(w0), gr(gg), gr(w0 - gg)))
            w[q["code"]] = [w0, w1]
            ls += [["stock", k, w1 - w0], ["scale", k, round(w0 - w1 - gg, 3)]]
            src.append({"t": t, "g": gg, "code": q["code"], "title": q.get("title") or q["type"], "w": [w0, w1]})
        elif t == "ext":
            e = _ext_new(s, me, dict(x, what="link", dir="in", name=x.get("name") or "وصلة لقطعة " + p["code"]), core.new_id())
            ls.append(["links", k, -gg])
            src.append({"t": t, "g": gg, "ext": e["id"], "shop": e["shop"]})
        else:
            raise GoldError("مصدر الوزن غير معروف")
        add += gg
    if not add:
        raise GoldError("اختر من أين الوزن")
    enough(s, [x for x in ls if x[0] in GOLD])
    add = round(add, 3)
    w0 = p["weight"]
    w1 = num(d.get("w1"), "الوزن الجديد", .01, 9000) if d.get("w1") not in (None, "") else round(w0 + add, 3)
    if not late() and abs(w0 + add - w1) > TOL:
        raise GoldError("الأوزان لا تتطابق: كانت %s وأُضيف %s، فيجب أن يصبح %s" % (gr(w0), gr(add), gr(w0 + add)))
    w[p["code"]] = [w0, w1]
    ls += [["stock", k, w1 - w0], ["scale", k, round(w0 + add - w1, 3)]]
    first = (s.one("""SELECT i.number FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE ii.piece_id=? AND i.status='ok' ORDER BY i.created_at DESC LIMIT 1""", (p["id"],)) or {}).get("number") \
        if p["status"] == "sold" else ""
    post(s, oid, "long", me, {"code": p["code"], "title": p.get("title") or p["type"], "sold": p["status"] == "sold", "add": add, "src": src, "w": w, "inv": d.get("inv") or "", "first": first or ""}, ls, ref=p["code"])


def piece_log(s, code):
    """Everything that happened to one piece's weight."""
    out = []
    for r in s.q("SELECT id, ts, kind, who, d, rev FROM bk WHERE (kind IN ('short','long') OR kind='rev') AND d LIKE ? ORDER BY ts DESC, rowid DESC LIMIT 60", ('%"' + code + '"%',)):
        d = json.loads(r["d"])
        w = (d.get("of") or d).get("w") or {}
        if code in w:
            a, b = w[code] if r["kind"] != "rev" else w[code][::-1]
            out.append({"id": r["id"], "ts": r["ts"], "kind": KIND[r["kind"]], "who": r["who"], "from": a, "to": b, "undone": undone(s, r["id"]), "other": [c for c in w if c != code]})
    return out


# ================================================================ outside shops
def parties(s, t):
    out = {}
    for r in s.q("SELECT party, d, ts FROM bk WHERE kind='party' ORDER BY ts, rowid"):
        d = json.loads(r["d"])
        if d.get("t") == t:
            out[r["party"]] = {"id": r["party"], "name": d["name"], "phone": d.get("phone") or "", "note": d.get("note") or ""}
    return out


def do_party(s, me, d, oid):
    t = d.get("t")
    if t not in ("ext", "sup", "oth"):
        raise GoldError("النوع غير معروف")
    if t == "sup" and not boss(me):
        raise GoldError("الموردون للمالك أو المحاسب")
    nm = need(d.get("name"), "الاسم", 60)
    have = parties(s, t)
    pid = str(d.get("id") or "")
    if pid and pid not in have:
        raise GoldError("الحساب غير موجود")
    if any(x["name"] == nm and x["id"] != pid for x in have.values()):
        raise GoldError("هذا الاسم مسجل من قبل")
    pid = pid or oid
    post(s, oid, "party", me, {"t": t, "name": nm, "phone": txt(d.get("phone"), 30), "note": txt(d.get("note"), 200)}, [], party=pid)
    return {"id": pid, "name": nm}


def do_cust_new(s, me, d, oid):
    """A customer written down before he buys, owes or leaves anything."""
    ph, nm = phone_of(d), need(d.get("name"), "اسم العميل")
    c = s.one("SELECT name FROM customers WHERE phone=?", (ph,))
    if c and c["name"] and not late():
        raise GoldError("هذا الجوال مسجل باسم " + c["name"])
    post(s, oid, "cust_new", me, {"phone": ph, "name": nm, "note": txt(d.get("note"), 120)}, [], party=ph)
    return {"id": oid, "phone": ph}


# ================================================================ outside accounts: whoever lends us or borrows from us, money or gold
def _oth(s, d):
    x = parties(s, "oth").get(str(d.get("id") or ""))
    if not x:
        raise GoldError("اختر الحساب الخارجي")
    return x


def do_oth(s, me, d, oid):
    """way: in = we took from him (a loan, or he gives back what he had), out = we gave him (paying back, or lending him), old = what stood between us before, no place moves."""
    x, way = _oth(s, d), d.get("way")
    gg, a = num(d.get("g") or 0, "وزن الذهب", 0, 90000), "oth:" + x["id"]
    e = {"name": x["name"], "to": x["name"], "gold": gg, "note": txt(d.get("note"), 160)}
    if way == "old":
        m, k = {c: v for c, v in cash_of(d.get("money") or {}).items() if v}, 1 if d.get("on") == "him" else -1
        if not m and not gg:
            raise GoldError("اكتب المبلغ أو وزن الذهب")
        post(s, oid, "oth0", me, dict(e, money=m, on="him" if k > 0 else "us"), [[a, c, k * v] for c, v in m.items()] + [[a, "g21", k * gg]], party=x["id"])
        return {"id": oid}
    if way not in ("in", "out"):
        raise GoldError("اختر نوع الحركة")
    out = way == "out"
    k = 1 if out else -1
    rows, ls, val = pays_of(s, me, d.get("pays"), out=out)
    if any(p["src"] == a for p in rows):
        raise GoldError("لا يمكن الدفع للحساب من نفس الحساب")
    if not rows and not gg:
        raise GoldError("اكتب المبلغ أو وزن الذهب")
    ls += [["scrap", "g21", -k * gg]]
    enough(s, ls)
    e.update(pays=rows, total=val, vno=vno(s, "PY" if out else "RC"))
    e["vnote"] = ("دفعنا له: " if out else "استلمنا منه: ") + _say("oth_" + way, dict(e, name=""))
    post(s, oid, "oth_" + way, me, e, ls + [[a, p["cur"], k * p["amt"]] for p in rows] + [[a, "g21", k * gg]], party=x["id"])
    return {"id": oid, "number": e["vno"]}


def oths(s):
    """Each of them with what stands between us: + he owes us, - we owe him."""
    return [dict(x, bal={u: v for u, v in units(s, "oth:" + i).items() if abs(v) > (.004 if u[0] == "g" else .4)}) for i, x in parties(s, "oth").items()]


WHAT = {"piece": "قطعة", "link": "وصلة", "scrap": "كسر"}


def _ext_new(s, me, d, oid):
    """One item that came from an outside shop (in: we owe it) or went to it (out: it owes us)."""
    shops = parties(s, "ext")
    sid = str(d.get("shop") or "")
    if sid not in shops:
        raise GoldError("اختر المحل")
    what, way = d.get("what"), "in" if d.get("dir") == "in" else "out"
    if what not in WHAT:
        raise GoldError("اختر: قطعة أو وصلة أو كسر")
    gg, mk, amt = num(d.get("g") or 0, "الوزن", 0, 9000), num(d.get("mk") or 0, "المصنعية"), num(d.get("amt") or 0, "المبلغ")
    code, name = "", txt(d.get("name"), 80)
    if way == "out" and what == "piece" and d.get("code"):
        p = _piece(s, d["code"])
        if p["status"] != "available" and not late():
            raise GoldError("القطعة غير متاحة في المحل")
        code, gg, name = p["code"], p["weight"], name or p.get("title") or p["type"]
    if not gg > 0:
        raise GoldError("اكتب الوزن")
    if what == "piece" and len(name) < 2:
        raise GoldError("اكتب اسم القطعة")
    day = str(d.get("day") or clock(s)[:10])[:10]
    try:
        if dt.date.fromisoformat(day) > dt.date.fromisoformat(clock(s)[:10]) + dt.timedelta(days=1):
            raise ValueError
    except ValueError:
        raise GoldError("تاريخ الحركة غير صحيح")
    sign, ls = -1 if way == "in" else 1, []
    ls += [["ei:%s:g" % oid, "g21", sign * gg], ["ei:%s:m" % oid, "YER", sign * mk]]
    old = bool(d.get("old"))                                          # from before this book: its weight is inside what was weighed on the first day
    if what != "piece" and not old:
        ls.append(["links" if what == "link" else "scrap", "g21", -sign * gg])
    enough(s, [x for x in ls if x[0] in GOLD])
    post(s, oid, "ext_" + way, me, {"shop": shops[sid]["name"], "what": what, "name": name or WHAT[what], "g": gg, "mk": mk, "amt": amt, "code": code, "day": day, "paper": bool(d.get("paper")), "old": old,
                                    "note": txt(d.get("note"), 120)}, ls, party=sid)
    return {"id": oid, "shop": shops[sid]["name"]}


def do_ext_new(s, me, d, oid):
    r = _ext_new(s, me, d, oid)
    if d.get("paper_id"):
        do_paper_ok(s, me, {"id": d["paper_id"]}, core.new_id())
    return r


def ext_state(s, o):
    i = o["id"]
    gl, ml, sold = bal(s, "ei:%s:g" % i, "g21"), bal(s, "ei:%s:m" % i), bal(s, "ei:%s:sold" % i, "n") > 0
    off = undone(s, i)
    hist = [dict(r, d=json.loads(r["d"])) for r in s.q("SELECT id, ts, who, d FROM bk WHERE kind='ext_set' AND ref=? ORDER BY ts", (i,)) if not undone(s, r["id"])]
    back = any(h["d"]["how"] == "back" for h in hist)
    done = abs(gl) < .005 and abs(ml) < .5
    st = "ملغاة" if off else "رجعت" if back else "سُوّيت" if done else "بيعت وباقي حسابها" if sold else "تسوية جزئية" if hist else "معلقة"
    return {"g": abs(gl), "m": abs(ml), "sold": sold, "done": done or off, "back": back, "open": not (done or off or sold), "st": st, "hist": [{"id": h["id"], "ts": h["ts"], "who": h["who"], "how": h["d"]["say"]} for h in hist]}


def do_ext_set(s, me, d, oid):
    """Settle one item: back (the thing itself returns) · scrap (its weight in scrap) · gold (its weight in money) · mk (the making, in money only)."""
    o = op(s, d.get("id"))
    if not o or o["kind"] not in ("ext_in", "ext_out"):
        raise GoldError("الحركة غير موجودة")
    if not late() and not holdings.follows(s, me):
        raise GoldError("متابعة المعلقات عند " + (holdings.follower(s)["name"] or "الإدارة"))
    x, st, how, i = o["d"], ext_state(s, o), d.get("how"), o["id"]
    if st["done"] and not late():
        raise GoldError("هذه الحركة منتهية: " + st["st"])
    sign = 1 if o["kind"] == "ext_in" else -1                          # +1 clears what we owe
    ls, rows, val, say, gone = [], [], 0, "", False
    if how == "back":
        if st["sold"] and not late():
            raise GoldError("القطعة بيعت، لا ترجع. سجّلها بالكسر أو بالمبلغ")
        if st["hist"] and not late():
            raise GoldError("بدأت تسويتها. صحح التسوية أولاً")
        ls = [["ei:%s:g" % i, "g21", sign * st["g"]], ["ei:%s:m" % i, "YER", sign * st["m"]]]
        if x["what"] != "piece":
            ls.append(["links" if x["what"] == "link" else "scrap", "g21", -sign * st["g"]])
        say = "رجعت نفسها"
    elif how == "scrap":
        gg = num(d.get("g") or st["g"], "وزن الكسر", .01, 9000)
        if gg > st["g"] + .005 and not late():
            raise GoldError("الباقي %s فقط" % gr(st["g"]))
        ls = [["ei:%s:g" % i, "g21", sign * gg], ["scrap", "g21", -sign * gg]]
        say, gone = "كسر " + gr(gg), gg > st["g"] - .005
    elif how in ("gold", "mk"):
        rows, ls, val = pays_of(s, me, d.get("pays"), out=sign > 0)
        if not rows:
            raise GoldError("اكتب المبلغ")
        rates_ok(s, rows)
        if how == "mk":
            if val > st["m"] + 100 and not late():
                raise GoldError("المصنعية الباقية %s فقط" % money(st["m"]))
            ls.append(["ei:%s:m" % i, "YER", sign * min(val, st["m"])])
            say = "مصنعية " + money(val)
        else:
            gg = num(d.get("g") or st["g"], "الوزن", .01, 9000)
            if gg > st["g"] + .005 and not late():
                raise GoldError("الباقي %s فقط" % gr(st["g"]))
            ls.append(["ei:%s:g" % i, "g21", sign * gg])
            say, gone = "قيمة %s: %s" % (gr(gg), money(val)), gg > st["g"] - .005
    else:
        raise GoldError("اختر طريقة التسوية")
    enough(s, ls)
    e = {"how": how, "shop": x["shop"], "name": x["name"], "code": x.get("code") or "", "gone": gone, "say": say, "pays": rows, "total": val, "out": sign > 0, "to": x["shop"],
         "vnote": "%s · %s" % (x["name"], say)}
    if rows:
        e["vno"] = vno(s, "PY" if sign > 0 else "RC")
    post(s, oid, "ext_set", me, e, ls, party=o["party"], ref=i)
    return {"id": oid, "number": e.get("vno") or ""}


def ext_list(s):
    """Each shop with its two ways: what we have of his, what he has of ours."""
    out = {k: dict(v, we={"g": 0, "m": 0, "n": 0}, he={"g": 0, "m": 0, "n": 0}) for k, v in parties(s, "ext").items()}
    for o in s.q("SELECT id, kind, party FROM bk WHERE kind IN ('ext_in','ext_out')"):
        gl, ml = bal(s, "ei:%s:g" % o["id"], "g21"), bal(s, "ei:%s:m" % o["id"])
        if (abs(gl) > .004 or abs(ml) > .4) and o["party"] in out:
            x = out[o["party"]]["we" if o["kind"] == "ext_in" else "he"]
            x["g"], x["m"], x["n"] = round(x["g"] + abs(gl), 3), round(x["m"] + abs(ml)), x["n"] + 1
    return sorted(out.values(), key=lambda x: -(x["we"]["n"] + x["he"]["n"]))


def ext_items(s, sid="", only_open=False, way="", n=400):
    out = []
    for r in s.q("SELECT id FROM bk WHERE kind IN ('ext_in','ext_out')" + (" AND party=?" if sid else "") + " ORDER BY ts DESC, rowid DESC LIMIT %d" % n, (sid,) if sid else ()):
        o = op(s, r["id"])
        st = ext_state(s, o)
        if only_open and not st["open"] or way and o["kind"] != "ext_" + way:
            continue
        out.append(dict(o["d"], party=o["party"], id=o["id"], ts=o["ts"], who=o["who"], dir=o["kind"][4:], left=st))
    return out


def do_paper(s, me, d, oid):
    post(s, oid, "paper", me, {"note": txt(d.get("note"), 160) or "حركة على الورق"}, [])
    return {"id": oid}


def do_paper_ok(s, me, d, oid):
    o = op(s, d.get("id"))
    if o and o["kind"] == "paper" and not s.one("SELECT 1 FROM bk WHERE kind='paper_ok' AND ref=?", (o["id"],)):
        post(s, oid, "paper_ok", me, {"why": txt(d.get("why"), 120)}, [], ref=o["id"])
    return {}


def papers(s):
    return s.q("SELECT id, ts, who, json_extract(d,'$.note') note FROM bk p WHERE kind='paper' AND NOT EXISTS (SELECT 1 FROM bk x WHERE x.kind='paper_ok' AND x.ref=p.id) ORDER BY ts")


# ================================================================ suppliers
def sup_bal(s, i):
    return {"v": -bal(s, "sup:%s:v" % i) + 0.0, "m": -bal(s, "sup:%s:m" % i) + 0.0, "g": -bal(s, "sup:%s:g" % i, "g21") + 0.0}


def _sup(s, d):
    x = parties(s, "sup").get(str(d.get("sup") or ""))
    if not x:
        raise GoldError("اختر المورد")
    return x


def do_sup_in(s, me, d, oid):
    x = _sup(s, d)
    gg, mk = num(d.get("g"), "الوزن", .01, 1e5), num(d.get("mk") or 0, "المصنعية")
    mode, val = "gold", 0                                             # by weight, whatever it is paid with later (2 Jan 2027)
    ls = [["sup:%s:m" % x["id"], "YER", -mk], ["sup:%s:g" % x["id"], "g21", -gg]]
    post(s, oid, "sup_in", me, {"sup": x["name"], "mode": mode, "g": gg, "val": val, "mk": mk, "note": txt(d.get("note"), 160)}, ls, party=x["id"])
    import ops
    if not late() and not site(s):
        c = ops.restock_cfg(s)                                        # new gold arrived: the 300 g count starts again
        c["since"], c["alerted"] = core.now(), 0
        s.set_setting("restock", c, False)
    return {"id": oid}


def do_sup_pay(s, me, d, oid):
    x, b = _sup(s, d), None
    b, what = sup_bal(s, x["id"]), d.get("what") if d.get("what") in ("m", "g") else "v"
    rows, ls, val = pays_of(s, me, d.get("pays"), out=True)
    if not rows:
        raise GoldError("اكتب المبلغ")
    rates_ok(s, rows)
    if what == "g":                                                    # money for the gold we owe him: so many grams of it, at the price of this moment, written on the paper
        gp = num(d.get("gp") or (s.current_prices() or {}).get("k21_buy"), "سعر الجرام", 1, 1e8)
        gg = round(val / gp, 3)
        gg = b["g"] if abs(gg - b["g"]) < .02 else gg
        if gg > b["g"] and not late():
            raise GoldError("الباقي له %s، والمبلغ يسوى %s" % (gr(max(0, b["g"])), gr(gg)))
        enough(s, ls)
        way = " + ".join("%s %s" % ({"cash": "كاش", "kur": "حوالة الكريمي", "srf": "حوالة الصراف"}[p["m"]], money(p["amt"], p["cur"])) for p in rows)
        nt = "%s مقابل %s بسعر %s للجرام · %s" % (way, gr(gg), money(gp), clock(s)[:16])
        e = {"sup": x["name"], "to": x["name"], "what": "g", "g": gg, "gp": gp, "pays": rows, "total": val, "left": round(b["g"] - gg, 3), "vno": vno(s, "PY"), "vnote": nt, "note": txt(d.get("note"), 160)}
        post(s, oid, "sup_pay", me, e, ls + [["sup:%s:g" % x["id"], "g21", gg]], party=x["id"])
        return {"id": oid, "number": e["vno"]}
    tol = max([1.0] + [p["rate"] for p in rows if p["cur"] != "YER"])
    if val > b[what] + tol and not late():
        raise GoldError("الباقي له من %s %s فقط" % ("المصنعية" if what == "m" else "قيمة الذهب", money(max(0, b[what]))))
    enough(s, ls)
    val = min(val, b[what]) if abs(val - b[what]) <= tol else val
    e = {"sup": x["name"], "to": x["name"], "what": what, "pays": rows, "total": val, "left": round(b[what] - val, 2), "vno": vno(s, "PY"),
         "vnote": "مصنعية" if what == "m" else "قيمة ذهب", "note": txt(d.get("note"), 160)}
    post(s, oid, "sup_pay", me, e, ls + [["sup:%s:%s" % (x["id"], what), "YER", val]], party=x["id"])
    return {"id": oid, "number": e["vno"]}


def do_sup_scrap(s, me, d, oid):
    x = _sup(s, d)
    b, gg = sup_bal(s, x["id"]), num(d.get("g"), "وزن الكسر", .01, 1e5)
    val = num(d.get("val") or 0, "القيمة")
    ls = [["scrap", "g21", -gg]]
    if val:                                                            # he takes scrap for gold that was bought with money: at the price they agreed
        if val > b["v"] + 1 and not late():
            raise GoldError("الباقي له من قيمة الذهب %s فقط" % money(max(0, b["v"])))
        ls.append(["sup:%s:v" % x["id"], "YER", val])
    else:
        if gg > b["g"] + .005 and not late():
            raise GoldError("الباقي له بالوزن %s. إذا الكسر مقابل مبلغ، اكتب قيمته" % gr(max(0, b["g"])))
        ls.append(["sup:%s:g" % x["id"], "g21", gg])
    enough(s, ls)
    post(s, oid, "sup_scrap", me, {"sup": x["name"], "g": gg, "val": val, "note": txt(d.get("note"), 160)}, ls, party=x["id"])
    return {"id": oid}


def do_sup_adj(s, me, d, oid):
    """The three balances as the two sides agree on them, with the reason: what was written before stays."""
    x = _sup(s, d)
    b, ls = sup_bal(s, x["id"]), []
    why = need(d.get("why"), "السبب", 160)
    for k, u in (("v", "YER"), ("m", "YER"), ("g", "g21")):
        if d.get(k) not in (None, ""):
            ls.append(["sup:%s:%s" % (x["id"], k), u, b[k] - num(d[k], "الرصيد", -1e12)])
    post(s, oid, "sup_adj", me, {"sup": x["name"], "was": b, "why": why}, ls, party=x["id"])
    return {"id": oid}


# ================================================================ money that goes out, and between our own places
CATS = ("سحب موظف", "أجور عمال", "إيجار", "كهرباء وماء", "مشتريات", "نقل", "ضيافة", "صيانة", "تحويل لجهة", "أخرى")


def do_exp(s, me, d, oid):
    cat = need(d.get("cat"), "نوع المصروف", 40)
    rows, ls, val = pays_of(s, me, d.get("pays"), out=True)
    emp, cut = holdings.emp_of(s, d, cat), num(d.get("cut") or 0, "المخصوم من السلف")
    if not rows and not cut:
        raise GoldError("اكتب المبلغ")
    to = emp["name"] if emp else txt(d.get("to"), 80)
    if emp:                                                            # what he takes is written on his account
        rates_ok(s, rows)
        ls += holdings.emp_lines(s, emp, cat, val, cut)
    if emp and not boss(me) and not late():
        raise GoldError("حسابات الموظفين للمالك أو المحاسب")
    if cat == "أخرى" and len(txt(d.get("note"), 160)) < 2:
        raise GoldError("اكتب فيمَ صُرف المبلغ")
    enough(s, ls)
    e = {"cat": cat, "to": to, "note": txt(d.get("note"), 160), "pays": rows, "total": round(val + cut, 2), "cut": cut, "emp": emp["id"] if emp else "", "adv": bool(emp and cat == holdings.ADV), "vno": vno(s, "PY"), "vnote": " · ".join(x for x in (cat, "خُصم منه سلف " + money(cut) if cut else "", txt(d.get("note"), 120)) if x)}
    post(s, oid, "exp", me, e, ls, party=e["emp"])
    if not boss(me):
        tell(s, "مصروف من درج " + me["name"], "%s · %s %s" % (" + ".join(money(p["amt"], p["cur"]) for p in rows), cat, e["note"]))
    return {"id": oid, "number": e["vno"]}


def do_move(s, me, d, oid):
    """Between the safe and the two accounts, or into an open drawer."""
    a, b, cur, amt = str(d.get("a") or ""), str(d.get("b") or ""), str(d.get("cur") or "YER"), num(d.get("amt"), "المبلغ", .01)
    for x in (a, b):
        if x not in ("safe", "kur", "srf") and not (x.startswith("d:") and (late() or s.one("SELECT 1 FROM shifts WHERE id=? AND closed_at IS NULL", (x[2:],)))):
            raise GoldError("اختر من أين وإلى أين")
    if a == b or cur not in CUR:
        raise GoldError("اختر من أين وإلى أين")
    ls = [[a, cur, -amt], [b, cur, amt]]
    enough(s, ls)
    post(s, oid, "move", me, {"a": a, "b": b, "an": where(s, a), "bn": where(s, b), "cur": cur, "amt": amt, "note": txt(d.get("note"), 120)}, ls)
    return {"id": oid}


def paper_of(s, number):
    """What a paper of this book says, for invoice_render: its name, the amount, each way it was paid, and what is left."""
    r = s.one("SELECT id, kind, ref, d FROM bk WHERE kind IN ('debt_pay','cust_in','cust_out','sup_pay','exp','pledge','ext_set','am_pay','emp_back','oth_in','oth_out') AND json_extract(d,'$.vno')=?", (number,))
    if not r:
        v = s.one("SELECT amount, invoice, kind FROM vouchers WHERE number=?", (number,))
        x = v and v["kind"] == "debt" and s.one("SELECT d FROM bk WHERE kind='sale' AND ref=?", (v["invoice"],))
        if not x:
            return None
        d = json.loads(x["d"])
        return {"title": "سند دين", "head": "t_debt", "who": "ala", "label": "المبلغ المسجل دين", "big": money(v["amount"]), "small": core.amount_in_words(round(v["amount"])), "line": "",
                "boxes": [("الفاتورة", v["invoice"]), ("إجمالي الفاتورة", money(d["total"])), ("المدفوع منها", money(d["total"] - d["debt"]))] + ([("آخر موعد للسداد", d["due"])] if d.get("due") else [])}
    k, d = r["kind"], json.loads(r["d"])
    if k == "pledge":
        return {"title": "سند رهن", "head": "", "who": "min", "label": "الذهب المرهون عندنا", "big": "%s · %s" % (d["what"], gr(d["g"])), "small": "يرجع لصاحبه بعد سداد الفاتورة كاملة",
                "boxes": [("الفاتورة", r["ref"]), ("الدين عليها", money(d["debt"]))] + ([("موعد السداد", d["due"])] if d.get("due") else []), "line": ""}
    if d.get("gold"):                                                  # gold he left with us, or took back, and the money with it
        o = k in ("cust_out", "oth_out")
        return {"title": "سند سحب" if o else "سند إيداع", "head": "", "who": "min", "label": ("سلّمناه" if o else "استلمنا منه") if k[:3] == "oth" else "سلّمناه من رصيده" if o else "استلمنا منه أمانة",
                "big": " + ".join([gr(d["gold"]) + " ذهب عيار 21"] + [money(p["amt"], p["cur"]) for p in d["pays"]]), "small": d.get("what") or "", "boxes": [], "line": d.get("vnote") or ""}
    out = k in ("cust_out", "sup_pay", "exp", "am_pay", "oth_out") or k == "ext_set" and d.get("out")
    ps = d["pays"]
    big = money(ps[0]["amt"], ps[0]["cur"]) if len({p["cur"] for p in ps}) == 1 and len(ps) == 1 else money(d["total"]) if k != "cust_in" else " + ".join(money(p["amt"], p["cur"]) for p in ps)
    way = {"cash": "نقداً", "kur": "الكريمي", "srf": "الصراف", "bal": "من رصيده"}
    bx = [(way[p["m"]], money(p["amt"], p["cur"])) for p in ps]
    if k == "debt_pay":
        bx = bx[:3] + [("الباقي على الفاتورة", money(d["left"]) if d["left"] > .4 else "تسددت كاملة")]
    return {"title": {"cust_in": "سند إيداع"}.get(k, "سند صرف" if out else "سند قبض"), "head": "" if out or k == "cust_in" else "t_receipt", "who": "=صرفنا لـ:" if out else "min",
            "label": "المبلغ المصروف" if out else "المبلغ المقبوض", "big": big, "small": core.amount_in_words(round(d["total"])) if len({p["cur"] for p in ps}) == 1 and ps[0]["cur"] == "YER" else
            ("يعادل " + money(d["total"]) if k != "cust_in" else ""), "boxes": bx, "line": d.get("vnote") or ""}


# ================================================================ customers
def debts_of(s, phone="", left_only=False):
    """Every credit invoice by itself: what it was, what was paid on it, what is left."""
    out = []
    for r in s.q("SELECT id, ts, party, ref, kind, d FROM bk WHERE ((kind='sale' AND json_extract(d,'$.debt')>0) OR kind='deb0')" + (" AND party=?" if phone else "") + " ORDER BY ts, rowid", (phone,) if phone else ()):
        d = json.loads(r["d"])
        left = bal(s, "deb:" + r["ref"])
        void_ = undone(s, r["id"])
        if left_only and not left > .4:
            continue
        was = float(d["debt"])
        out.append({"no": r["ref"], "ts": d.get("at") or r["ts"], "phone": r["party"], "name": d.get("name") or "", "total": d.get("total") or was, "debt": was, "left": left,
                    "paid": round(float(d.get("total") or was) - max(0, left), 2) if not void_ else round(-left, 2), "due": d.get("due") or "", "void": void_,
                    "late": bool(d.get("due") and d["due"] < clock(s)[:10] and left > .4)})
    return out


def customers(s, q=""):
    """Who owes, who has money with us, who left a pledge; or whoever the search finds."""
    import ops
    m = {}

    def row(p):
        return m.setdefault(p, {"phone": p, "name": "", "owed": 0, "bal": {}, "gold": 0, "late": False, "plg": 0, "am": 0, "amd": 0})
    for x in debts_of(s):
        if x["left"] > .4:
            r = row(x["phone"])
            r["owed"], r["name"], r["late"] = round(r["owed"] + x["left"], 2), x["name"] or r["name"], r["late"] or x["late"]
    for r in s.q("SELECT acct, unit, SUM(amt) a FROM bl WHERE acct LIKE 'cust:%' GROUP BY acct, unit HAVING ABS(SUM(amt))>.004"):
        if r["unit"] == "g21":
            row(r["acct"][5:])["gold"] = round(r["a"], 3)
        else:
            row(r["acct"][5:])["bal"][r["unit"]] = round(r["a"], 2)
    for p in pledges(s):
        if p["st"] != "out":
            row(p["phone"])["plg"] += 1
            row(p["phone"])["name"] = p["name"]
    for x in holdings.ams(s):
        if x["st"] in ("here", "sold") and not x["t"]:
            r = row(x["phone"])
            r["name"], r["am"], r["amd"] = x["name"], r["am"] + 1, r["amd"] + (x["st"] == "sold")
    nm = {r["phone"]: r["name"] for r in s.q("SELECT phone, name FROM customers")}
    for p, r in m.items():
        r["name"] = nm.get(p) or r["name"]
    q = txt(q, 40)
    rows = list(m.values())
    if q:
        ph = ops._norm_phone(q) or "-"
        rows = [r for r in rows if q in r["name"] or ph in r["phone"]]
        have = {r["phone"] for r in rows}
        like = "%" + q.replace("%", "").replace("_", "") + "%"
        for c in s.q("SELECT name, phone FROM customers WHERE name LIKE ? OR phone LIKE ? ORDER BY created_at DESC LIMIT 20", (like, "%" + ph + "%")):
            if c["phone"] not in have and len(c["phone"] or "") > 6:
                rows.append(dict(row(c["phone"]), name=c["name"]))
    else:                                                              # and everyone who was written down, the newest first
        for c in s.q("SELECT name, phone FROM customers ORDER BY created_at DESC LIMIT 300"):
            if c["phone"] not in m and len(c["phone"] or "") > 6:
                rows.append(dict(row(c["phone"]), name=c["name"]))
    return sorted(rows, key=lambda r: (-r["late"], -r["owed"], not (r["bal"] or r["gold"] or r["plg"] or r["am"]), r["name"]))[:300]


def customer(s, phone):
    import ops
    ph = ops._norm_phone(phone)
    c = s.one("SELECT name FROM customers WHERE phone=?", (ph,)) or {}
    ds = debts_of(s, ph)
    mv = []
    for r in s.q("SELECT id, ts, kind, who, ref, d, rev FROM bk WHERE party=? AND kind IN ('sale','deb0','debt_pay','cust_in','cust_out','deb_back','pledge','pledge_out','void','rev','am_in','am_sold','am_sub','am_out','am_pay') ORDER BY ts DESC, rowid DESC LIMIT 200", (ph,)):
        d = json.loads(r["d"])
        mv.append({"id": r["id"], "ts": r["ts"], "kind": r["kind"], "say": name_of(r["kind"], d), "who": r["who"], "no": d.get("vno") or r["ref"], "what": _say(r["kind"], d), "undone": undone(s, r["id"]), "can": r["kind"] in TURN and (r["kind"] != "deb0" or bool(d.get("old")))})
    return {"phone": ph, "name": c.get("name") or (ds[-1]["name"] if ds else ""), "debts": [x for x in ds if abs(x["left"]) > .4][::-1], "done": [x for x in ds if abs(x["left"]) <= .4][::-1][:40],
            "owed": round(sum(max(0, x["left"]) for x in ds), 2), "bal": {k: v for k, v in curs(s, "cust:" + ph).items() if abs(v) > .004}, "gold": bal(s, "cust:" + ph, "g21"), "moves": mv, "pledges": pledges(s, ph), "ams": holdings.ams(s, ph)}


def do_debt_pay(s, me, d, oid):
    """On the one invoice he chose, in part or in full; never spread over others."""
    no = str(d.get("no") or "").strip().upper()
    x = next((x for x in debts_of(s) if x["no"] == no and not x["void"]), None)
    if not x:
        raise GoldError("الفاتورة ليس عليها دين")
    rows, ls, val = pays_of(s, me, d.get("pays"))
    for b in (d.get("bal") or [])[:3]:                                 # from the money he left with us
        cur, amt = b.get("cur"), num(b.get("amt") or 0)
        if amt and cur in CUR:
            if not late() and bal(s, "cust:" + x["phone"], cur) + .004 < amt:
                raise GoldError("رصيد العميل %s فقط" % money(bal(s, "cust:" + x["phone"], cur), cur))
            rows.append({"m": "bal", "cur": cur, "amt": amt, "rate": rate(s, cur), "src": ""})
            ls.append(["cust:" + x["phone"], cur, -amt])
            val += amt * rate(s, cur)
    if not rows:
        raise GoldError("اكتب المبلغ")
    rates_ok(s, rows)
    tol = max([1.0] + [p["rate"] for p in rows if p["cur"] != "YER"])
    if val > x["left"] + tol and not late():
        raise GoldError("الباقي على هذه الفاتورة %s فقط" % money(x["left"]))
    val = x["left"] if abs(val - x["left"]) <= tol and val >= x["left"] - (tol if any(p["cur"] != "YER" for p in rows) else 0) else val
    left = round(x["left"] - val, 2)
    e = {"phone": x["phone"], "name": x["name"], "pays": rows, "total": round(val, 2), "left": left, "vno": vno(s, "RC"), "vnote": "سداد الفاتورة " + no}
    post(s, oid, "debt_pay", me, e, ls + [["deb:" + no, "YER", -val]], party=x["phone"], ref=no)
    return {"id": oid, "number": e["vno"], "left": left, "pledge": [p["id"] for p in pledges(s, x["phone"]) if p["no"] == no and p["st"] == "paid"]}


def do_cust_in(s, me, d, oid):
    ph, nm = phone_of(d), need(d.get("name"), "اسم العميل")
    rows, ls, val = pays_of(s, me, d.get("pays"))
    gg = num(d.get("g") or 0, "وزن الذهب", 0, 90000)
    if not rows and not gg:
        raise GoldError("اكتب المبلغ أو وزن الذهب")
    e = {"phone": ph, "name": nm, "pays": rows, "total": val, "gold": gg, "what": txt(d.get("what"), 80), "note": txt(d.get("note"), 120), "vno": vno(s, "RC")}
    e["vnote"] = "إيداع في رصيد العميل: " + _say("cust_in", e)
    post(s, oid, "cust_in", me, e, ls + [["cust:" + ph, p["cur"], p["amt"]] for p in rows] + [["cust:" + ph, "g21", gg], ["amn", "g21", gg]], party=ph)
    return {"id": oid, "number": e["vno"]}


def do_old(s, me, d, oid):
    """What a customer had with us, or owed us, before this book: written as it is. No drawer and no safe moves: that money was counted on the first day."""
    ph, nm = phone_of(d), need(d.get("name"), "اسم العميل")
    gg, m, owe = num(d.get("g") or 0, "وزن الذهب", 0, 90000), cash_of(d.get("money") or {}), num(d.get("owe") or 0, "الدين")
    m, note = {c: v for c, v in m.items() if v}, txt(d.get("note"), 120)
    if not gg and not m and not owe:
        raise GoldError("اكتب كم له أو كم عليه")
    if gg or m:
        post(s, oid, "cust_in", me, {"old": True, "phone": ph, "name": nm, "pays": [], "money": m, "total": 0, "gold": gg, "what": "", "note": note},
             [["cust:" + ph, c, v] for c, v in m.items()] + [["cust:" + ph, "g21", gg], ["amn", "g21", gg]], party=ph)
    if owe:
        n = s.one("SELECT COUNT(*) c FROM bk WHERE kind='deb0' AND party=?", (ph,))["c"] + 1
        days = int(num(d.get("days") or 0, "المهلة", 0, 3650))
        due = (dt.date.fromisoformat(clock(s)[:10]) + dt.timedelta(days=days)).isoformat() if days else ""
        ref = "OLD-%s-%d" % (ph, n)
        post(s, core.new_id() if gg or m else oid, "deb0", me, {"old": True, "phone": ph, "name": nm, "debt": owe, "total": owe, "due": due, "at": clock(s), "note": note}, [["deb:" + ref, "YER", owe]], party=ph, ref=ref)
    return {"id": oid}


def olds(s):
    """Those already written, the newest first, so none is written twice."""
    out = []
    for r in s.q("SELECT id, ts, kind, who, party, d FROM bk WHERE kind IN ('cust_in','deb0') AND json_extract(d,'$.old') ORDER BY ts DESC, rowid DESC LIMIT 400"):
        d = json.loads(r["d"])
        out.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "kind": r["kind"], "phone": r["party"], "name": d["name"], "gold": d.get("gold") or 0, "money": d.get("money") or {}, "owe": d.get("debt") or 0,
                    "say": name_of(r["kind"], d), "undone": undone(s, r["id"]), "can": True})
    return out


def do_cust_out(s, me, d, oid):
    ph = phone_of(d)
    rows, ls, val = pays_of(s, me, d.get("pays"), out=True)
    gg = num(d.get("g") or 0, "وزن الذهب", 0, 90000)
    if not rows and not gg:
        raise GoldError("اكتب المبلغ أو وزن الذهب")
    gold_ok(s, ph, gg)
    for p in rows:
        if not late() and bal(s, "cust:" + ph, p["cur"]) + .004 < sum(x["amt"] for x in rows if x["cur"] == p["cur"]):
            raise GoldError("رصيده %s فقط" % money(bal(s, "cust:" + ph, p["cur"]), p["cur"]))
    enough(s, ls)
    nm = (s.one("SELECT name FROM customers WHERE phone=?", (ph,)) or {}).get("name") or ""
    e = {"phone": ph, "name": nm, "to": nm, "pays": rows, "total": val, "gold": gg, "note": txt(d.get("note"), 120), "vno": vno(s, "PY")}
    e["vnote"] = "سحب من رصيد العميل: " + _say("cust_out", e)
    post(s, oid, "cust_out", me, e, ls + [["cust:" + ph, p["cur"], -p["amt"]] for p in rows] + [["cust:" + ph, "g21", -gg], ["amn", "g21", -gg]], party=ph)
    return {"id": oid, "number": e["vno"]}


def do_deb_back(s, me, d, oid):
    """He had paid part of an invoice that was cancelled afterwards: that money is his balance now."""
    x = next((x for x in debts_of(s) if x["no"] == str(d.get("no") or "") and x["left"] < -.4), None)
    if not x:
        raise GoldError("ليس له مبلغ على هذه الفاتورة")
    post(s, oid, "deb_back", me, {"phone": x["phone"], "name": x["name"], "total": -x["left"]}, [["deb:" + x["no"], "YER", -x["left"]], ["cust:" + x["phone"], "YER", -x["left"]]], party=x["phone"], ref=x["no"])
    return {"id": oid}


def do_pledge(s, me, d, oid):
    no = str(d.get("no") or "").strip().upper()
    x = next((x for x in debts_of(s) if x["no"] == no and x["left"] > .4), None)
    if not x:
        raise GoldError("الرهن يرتبط بفاتورة عليها دين")
    what, gg = need(d.get("what"), "وصف الذهب المرهون", 160), num(d.get("g"), "وزن الذهب المرهون", .01, 9000)
    days = int(num(d.get("days") or 0, "المهلة", 0, 3650))
    due = (dt.date.fromisoformat(clock(s)[:10]) + dt.timedelta(days=days)).isoformat() if days else x["due"]
    e = {"phone": x["phone"], "name": x["name"], "what": what, "g": gg, "debt": x["left"], "due": due, "vno": vno(s, "RH"), "total": x["left"], "vnote": "رهن: %s · %s" % (what, gr(gg))}
    post(s, oid, "pledge", me, e, [["plg", "g21", gg]], party=x["phone"], ref=no)
    return {"id": oid, "number": e["vno"]}


def do_pledge_out(s, me, d, oid):
    p = next((p for p in pledges(s) if p["id"] == str(d.get("id") or "")), None)
    if not p or p["st"] == "out":
        raise GoldError("الرهن مسلّم من قبل")
    if p["st"] != "paid" and not late():
        raise GoldError("باقي على العميل %s. الذهب يبقى حتى يسدد كامل" % money(p["left"]))
    post(s, oid, "pledge_out", me, {"phone": p["phone"], "name": p["name"], "what": p["what"], "g": p["g"]}, [["plg", "g21", -p["g"]]], party=p["phone"], ref=p["id"])
    return {"id": oid}


PST = {"open": "قائم", "paid": "مسدَّد بانتظار الاستلام", "out": "تم التسليم"}


def pledges(s, phone="", a="", b=""):
    out = []
    for r in s.q("SELECT id, ts, who, party, ref, d FROM bk WHERE kind='pledge'" + (" AND party=?" if phone else "") + " ORDER BY ts DESC, rowid DESC", (phone,) if phone else ()):
        if undone(s, r["id"]):
            continue
        d = json.loads(r["d"])
        o = next((x for x in s.q("SELECT id, ts, who FROM bk WHERE kind='pledge_out' AND ref=?", (r["id"],)) if not undone(s, x["id"])), None)
        left = max(0, bal(s, "deb:" + r["ref"]))
        pays = [{"ts": x["ts"], "who": x["who"], "total": json.loads(x["d"])["total"], "no": json.loads(x["d"]).get("vno")} for x in
                s.q("SELECT id, ts, who, d FROM bk WHERE kind='debt_pay' AND ref=? AND ts>=? ORDER BY ts", (r["ref"], r["ts"])) if not undone(s, x["id"])]
        st = "out" if o else "paid" if left <= .4 else "open"
        x = {"id": r["id"], "ts": r["ts"], "who": r["who"], "phone": r["party"], "name": d["name"], "no": r["ref"], "what": d["what"], "g": d["g"], "debt": d["debt"], "due": d.get("due") or "", "left": left,
             "st": st, "stn": PST[st], "late": bool(st == "open" and d.get("due") and d["due"] < clock(s)[:10]), "pays": pays, "paid_at": pays[-1]["ts"] if pays and st != "open" else "",
             "out": dict(o) if o else None, "vno": d.get("vno")}
        out.append(x)
    return out


# ================================================================ asking the management
def do_ask(s, me, d, oid):
    if d.get("what") == "adv":
        a = shop_drawer(s, me)
        if not a:
            raise GoldError("افتح درجك أولاً")
        cur = d.get("cur") if d.get("cur") in CUR else "YER"
        e = {"what": "adv", "amt": num(d.get("amt"), "المبلغ", 1), "cur": cur, "to": a, "note": txt(d.get("note"), 120)}
        say = "يطلب سلفة " + money(e["amt"], cur)
    else:
        raise GoldError("الطلب غير معروف")
    post(s, oid, "ask", me, e, [])
    tell(s, me["name"] + " " + say, (e.get("note") or "") + "\nوافق عليه من «الطلبات» في البرنامج أو صفحة الجوال")
    return {"id": oid}


def answer(s, aid):
    y = s.one("SELECT who, ts FROM bk WHERE id=?", ("a" + aid + "y",))
    if y:
        return {"ok": True, "by": y["who"], "ts": y["ts"]}
    n = s.one("SELECT who, ts FROM bk WHERE id=?", ("a" + aid + "n",))
    return {"ok": False, "by": n["who"], "ts": n["ts"]} if n else None


def do_ans(s, me, d, oid):
    """Yes or no, once: the answer's own name comes from the request, so two people answering can't give an advance twice."""
    o = op(s, d.get("id"))
    if not o or o["kind"] != "ask":
        raise GoldError("الطلب غير موجود")
    if answer(s, o["id"]):
        return {"id": o["id"], "was": True}
    if o["uid"] == me["id"] and not boss(me):
        raise GoldError("الموافقة للمالك أو المحاسب")
    yes, ls = bool(d.get("ok")), []
    if yes and o["d"]["what"] == "adv":
        x = o["d"]
        if not late() and not s.one("SELECT 1 FROM shifts WHERE id=? AND closed_at IS NULL", (x["to"][2:],)):
            raise GoldError("أُغلق درجه منذ وقت الطلب")
        amt = num(d.get("amt") or x["amt"], "المبلغ", 1)
        ls = [["safe", x["cur"], -amt], [x["to"], x["cur"], amt], ["adv:" + o["uid"], x["cur"], amt]]
        enough(s, ls)
    post(s, "a" + o["id"] + ("y" if yes else "n"), "ans", me, dict(o["d"], ok=yes, name=o["who"], amt=ls[1][2] if ls else o["d"].get("amt")), ls, party=o["uid"], ref=o["id"])
    return {"id": o["id"]}


def asks(s):
    day = (dt.date.fromisoformat(clock(s)[:10]) - dt.timedelta(days=1)).isoformat()
    return [dict(json.loads(r["d"]), id=r["id"], who=r["who"], ts=r["ts"]) for r in s.q("SELECT id, who, ts, d FROM bk WHERE kind='ask' AND ts>=? ORDER BY ts", (day,)) if not answer(s, r["id"])]


# ================================================================ drawers, the safe, and what is really there
def shift_opened(s, sid, me, cash):
    """cash: {cur: amount}: it comes out of the safe."""
    ls = []
    for c, v in cash.items():
        ls += [["safe", c, -v], ["d:" + sid, c, v]]
    post(s, "o" + sid, "open", me, {"cash": cash}, ls, ref=sid)


def cash_of(v):
    """A number (rials) or {cur: amount} as it was counted."""
    if not isinstance(v, dict):
        v = {"YER": v}
    return {c: num(v.get(c) or 0, "المبلغ") for c in CUR}


def shift_taken(s, sid, me, got, why="", whose=""):
    """The management counted what the drawer handed over: only now it is the safe's. What is missing or over is written by name."""
    was = op(s, "c" + sid)                                            # heard of already, through the site
    if was:
        return {k: was["d"][k] for k in ("exp", "got", "diff")}
    have, ls, diff = curs(s, "d:" + sid), [], {}
    sh = s.one("SELECT desk, user_id FROM shifts WHERE id=?", (sid,)) or {}
    who = sh.get("desk") or sh.get("user_id") or ""
    for c in CUR:
        x = round(got.get(c, 0) - have[c], 2)
        ls += [["d:" + sid, c, -have[c]], ["safe", c, got.get(c, 0)], ["diff:" + who, c, -x]]
        if abs(x) > .004:
            diff[c] = x
        a = s.one("SELECT COALESCE(SUM(l.amt),0) a FROM bl l JOIN bk b ON b.id=l.op WHERE b.kind='ans' AND l.acct=? AND l.unit=? AND NOT EXISTS (SELECT 1 FROM bk r WHERE r.rev=b.id)", ("d:" + sid, c))["a"]
        if a:
            ls.append(["adv:" + who, c, -a])
    if diff and len(txt(why, 160)) < 2 and not late():
        raise GoldError("يوجد فرق: %s. اكتب السبب" % "، ".join("%s %s" % ("زيادة" if v > 0 else "عجز", money(abs(v), c)) for c, v in diff.items()))
    post(s, "c" + sid, "acc", me, {"exp": have, "got": got, "diff": diff, "why": txt(why, 160), "name": whose}, ls, party=who, ref=sid)
    return {"exp": have, "got": got, "diff": diff}


def moved(s, mid, me, src, dst, cur, amt):
    """Cash handed over between two drawers, or to the management (the safe), once the other side says he has it."""
    post(s, "m" + mid, "mv", me, {"cur": cur, "amt": amt}, [["d:" + src if src else "safe", cur, -amt], ["d:" + dst if dst else "safe", cur, amt]])


def drawer(s, sh):
    """What a drawer holds, each currency apart, and how it came to that."""
    a = "d:" + sh["id"]
    b, rows = curs(s, a), {}
    for r in s.q("SELECT b.kind, l.unit, SUM(l.amt) a, COUNT(DISTINCT b.id) n FROM bl l JOIN bk b ON b.id=l.op WHERE l.acct=? AND b.kind<>'acc' GROUP BY b.kind, l.unit", (a,)):
        x = rows.setdefault(r["kind"], {"kind": r["kind"], "say": "سلف من الخزنة" if r["kind"] == "ans" else KIND[r["kind"]], "n": 0, "YER": 0, "SAR": 0, "USD": 0})
        x[r["unit"]], x["n"] = round(r["a"], 2), max(x["n"], r["n"])
    return {"cur": b, "rows": list(rows.values())}


def types(s, a="", b="", sid="", uid=""):
    """The two tables of a closing: sales and purchases by the gold's kind: weight, value, average of a gram (always in Yemeni rials)."""
    w, arg = ["i.status='ok'", "COALESCE(ii.outside,0)=0"], []
    if sid:
        sh = s.one("SELECT * FROM shifts WHERE id=?", (sid,))
        if sh and sh["desk"]:
            w.append("i.desk=?"); arg.append(sid)
        elif sh:
            w.append("i.desk IS NULL AND i.created_at>=? AND i.created_at<=?"); arg += [sh["opened_at"], sh["closed_at"] or "9999"]
    if a:
        w.append("substr(i.created_at,1,10) BETWEEN ? AND ?"); arg += [a, b or a]
    if uid:
        w.append("i.user_id=?"); arg.append(uid)
    out = {}
    for k in ("sale", "purchase"):
        rows = {o: {"k": o, "n": 0, "g": 0.0, "v": 0.0, "avg": 0} for o in ORG}
        for r in s.q("""SELECT COALESCE(NULLIF(ii.origin,''), p.origin, '') o, COUNT(*) n, SUM(ii.weight) g, SUM(ii.line_total) v FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                        LEFT JOIN pieces p ON p.id=ii.piece_id WHERE i.kind=? AND %s GROUP BY o""" % " AND ".join(w), [k] + arg):
            x = rows[r["o"] if r["o"] in ORG else ORG[2]]
            x["n"] += r["n"]; x["g"] += r["g"] or 0; x["v"] += r["v"] or 0
        L = list(rows.values())
        t = {"k": "المجموع", "n": sum(x["n"] for x in L), "g": sum(x["g"] for x in L), "v": sum(x["v"] for x in L)}
        for x in L + [t]:
            x["g"], x["v"] = round(x["g"], 3), round(x["v"])
            x["avg"] = round(x["v"] / x["g"]) if x["g"] else 0
        out[k] = L + [t]
    return out


MACC = [(a, c) for a in ("safe", "kur", "srf") for c in CUR] + [(a, "g21") for a in GOLD]      # what the first day opens with
COUNT = MACC + [("amn", "g21")]                                         # and what is really counted


def do_match(s, me, d, oid):
    """What is really there against what the book says, place by place. The difference is written with its reason and the person, never hidden."""
    ls, rows = [], []
    for x in (d.get("rows") or [])[:20]:
        a, u = str(x.get("a") or ""), str(x.get("u") or "")
        if (a, u) not in COUNT or x.get("got") in (None, ""):
            continue
        got, exp = num(x["got"], ACC[a]), bal(s, a, u)
        df = round(got - exp, 3)
        if abs(df) > .004:
            if not late() and len(txt(x.get("why"), 160)) < 2:
                raise GoldError("يوجد فرق في %s: اكتب السبب" % ACC[a])
            ls += [[a, u, df], ["diff:" + (txt(x.get("who"), 40) or a), u, -df]]
        rows.append({"a": a, "u": u, "exp": exp, "got": got, "diff": df, "why": txt(x.get("why"), 160) if df else "", "who": txt(x.get("who"), 40) if df else ""})
    if not rows:
        raise GoldError("اكتب الموجود فعلاً")
    post(s, oid, "match", me, {"rows": rows}, ls)
    bad = [r for r in rows if r["diff"]]
    if bad:
        tell(s, "مطابقة الخزنة: فيها فروقات", "\n".join("%s: %s %s · %s%s" % (ACC[r["a"]], "زيادة" if r["diff"] > 0 else "عجز", money(abs(r["diff"]), r["u"]) if r["u"] in CUR else gr(abs(r["diff"])), r["why"],
                                                                                  " · " + r["who"] if r["who"] else "") for r in bad))
    return {"id": oid, "bad": len(bad)}


def last_match(s):
    r = s.one("SELECT id, ts, who, d FROM bk WHERE kind='match' ORDER BY ts DESC, rowid DESC LIMIT 1")
    return {"ts": r["ts"], "who": r["who"], "rows": json.loads(r["d"])["rows"]} if r else None


def do_cfg(s, me, d, oid):
    c = {}
    for k, n, hi in (("usd", "صرف الدولار", 1e5), ("sar", "صرف السعودي", 1e5)):
        if d.get(k) not in (None, ""):
            c[k] = num(d[k], n, 1, hi)
    if not c:
        raise GoldError("لا يوجد شيء يتغير")
    post(s, oid, "cfg", me, {"cfg": c}, [])
    return cfg(s)


# ================================================================ putting a mistake right
TURN = ("oth_in", "oth_out", "oth0", "emp_back", "am_in", "am_sub", "am_out", "am_pay", "exp", "sup_in", "sup_pay", "sup_scrap", "sup_adj", "ext_in", "ext_out", "ext_set", "cust_in", "cust_out", "debt_pay", "short", "long", "pledge", "pledge_out", "move", "match", "ans", "deb0")


def _turn(s, me, o, why, oid):
    ls = []
    for a, u, v in lines(s, o["id"]):
        if a.startswith("d:") and (s.one("SELECT closed_at c FROM shifts WHERE id=?", (a[2:],)) or {"c": "?"})["c"]:
            a = "safe"                                                # that drawer was handed over: it is the safe's money since
        ls.append([a, u, -v])
    post(s, oid, "rev", me, {"kind": o["kind"], "say": KIND[o["kind"]], "why": why, "of": {k: v for k, v in o["d"].items() if k in ("w", "code", "shop", "phone", "name", "total", "vno", "how", "debt")},
                             "was": o["ts"], "by": o["who"]}, ls, party=o["party"], ref=o["ref"] or o["id"], rev=o["id"])


def uid_of(me, s):
    return "desk-" + me["id"] if site(s) and not s.one("SELECT 1 FROM users WHERE id=?", (me["id"],)) else me["id"]


def do_rev(s, me, d, oid):
    o = op(s, d.get("id"))
    if not o or o["kind"] not in TURN:
        raise GoldError("هذه العملية لا تُصحَّح من هنا")
    if undone(s, o["id"]):
        raise GoldError("صُحّحت من قبل")
    why = need(d.get("why"), "سبب التصحيح", 160)
    k, x = o["kind"], o["d"]
    if k in ("move", "match", "ans") and not late():
        holdings.guard(s, uid_of(me, s), me)
    if not late() and k[:3] == "am_":
        q = (holdings.ams(s, one=o["id"] if k == "am_in" else o["ref"]) or [{"hist": []}])[0]
        if q["hist"] and (k == "am_in" or q["hist"][-1]["id"] != o["id"]):
            raise GoldError("أصبحت على هذه الأمانة حركة بعدها. صحح الأحدث أولاً")
        if k == "am_out" and s.one("SELECT 1 FROM pieces WHERE code=? AND status<>'inactive'", (x["code"],)):
            raise GoldError("القطعة تغيّرت بعدها")
    if not late():
        if k in ("ext_in", "ext_out"):
            st = ext_state(s, o)
            if st["hist"] or st["sold"]:
                raise GoldError("عليها تسوية أو بيع. صححها أولاً")
        if k == "deb0":
            if not x.get("old"):
                raise GoldError("هذا الدين انتقل من الفواتير القديمة")
            if abs(bal(s, "deb:" + o["ref"]) - x["debt"]) > .4:
                raise GoldError("عليه سداد. صحح السداد أولاً")
            if any(p["no"] == o["ref"] and p["st"] != "out" for p in pledges(s, o["party"])):
                raise GoldError("عليه رهن. صحح الرهن أولاً")
        if k == "cust_in":
            for a, u, v in lines(s, o["id"]):
                if a.startswith("cust:") and bal(s, a, u) + .004 < v:
                    raise GoldError("العميل استخدم من هذا الرصيد")
        if k == "pledge" and any(not undone(s, r["id"]) for r in s.q("SELECT id FROM bk WHERE kind='pledge_out' AND ref=?", (o["id"],))):
            raise GoldError("الرهن مسلّم. صحح التسليم أولاً")
        if k == "long" and x.get("inv"):
            raise GoldError("هذا التطويل بفاتورة %s. ألغِ الفاتورة ويُلغى معها" % x["inv"])
        if k in ("short", "long"):
            for c, (a, b) in x["w"].items():
                p = s.one("SELECT weight, status FROM pieces WHERE code=?", (c,))
                if p and abs(p["weight"] - b) > .002:
                    raise GoldError("وزن القطعة %s تغيّر بعدها. صحح الأحدث أولاً" % c)
                if p and p["status"] == "sold" and not x.get("sold"):
                    raise GoldError("القطعة %s بيعت بعدها" % c)
        enough(s, [[("safe" if a.startswith("d:") and (s.one("SELECT closed_at c FROM shifts WHERE id=?", (a[2:],)) or {"c": "?"})["c"] else a), u, -v] for a, u, v in lines(s, o["id"])])
    _turn(s, me, o, why, oid)
    for y in x.get("src") or []:                                      # the joint an outside shop gave for it goes back to being owed or not, by itself
        if y.get("ext") and not undone(s, y["ext"]):
            _turn(s, me, op(s, y["ext"]), why, core.new_id())
    tell(s, "تصحيح عملية: " + KIND[k], "%s · كانت من %s (%s)\nالسبب: %s" % (me["name"], o["who"], o["ts"][:16], why))
    return {"id": oid}


# ================================================================ the first day
def old_debts(s):
    """What is left of every credit invoice made before, what was paid taken off the oldest first."""
    out, rest = [], {}
    for p in s.q("SELECT phone, MAX(name) name, ROUND(SUM(amount),2) owed FROM debts GROUP BY phone"):
        if p["owed"] < -.4:
            rest[p["phone"]] = -p["owed"]
        if p["owed"] <= .4:
            continue
        rows = [dict(r) for r in s.q("SELECT * FROM debts WHERE phone=? AND kind<>'payment' ORDER BY id", (p["phone"],))]
        inv = {}
        for r in rows:
            k = r["invoice"] or "OLD-" + p["phone"]
            x = inv.setdefault(k, {"no": k, "phone": p["phone"], "name": r["name"] or p["name"] or "", "debt": 0.0, "at": r["ts"], "due": ""})
            x["debt"] = round(x["debt"] + r["amount"], 2)
            x["due"] = r["due"] or x["due"]
        paid = round(sum(x["debt"] for x in inv.values()) - p["owed"], 2)
        for x in inv.values():
            if x["debt"] <= 0:
                continue
            t = min(paid, x["debt"]) if paid > 0 else 0
            paid = round(paid - t, 2)
            left = round(x["debt"] - t, 2)
            if left > .4:
                i = s.one("SELECT total FROM invoices WHERE number=?", (x["no"],)) or {}
                out.append(dict(x, left=left, total=i.get("total") or x["debt"]))
    return out, rest


def before_live(s):
    """What the opening screen shows: what this book already knows."""
    if unopened(s):
        pr = s.current_prices() or {}
        return {"auto": True, "price": pr.get("k21_sell"), "buy": pr.get("k21_buy"), "cfg": cfg(s), "debts": [0, 0], "sups": [], "shift": [], "scrap": 0, "cuts": 0}
    if on(s):
        raise GoldError("النظام الجديد يعمل من قبل")
    import cuts
    import ops
    d, rest = old_debts(s)
    pr = s.current_prices() or {}
    return {"debts": [len(d), round(sum(x["left"] for x in d))], "sups": [{"name": x["name"], **{k: v for k, v in ops.supplier_balance(s, x["id"]).items() if k in ("due", "due_g")}} for x in s.q("SELECT id, name FROM suppliers ORDER BY name")],
            "cuts": cuts.balance(s), "scrap": round(sum(r["g"] for r in s.q("SELECT SUM(weight) g FROM scrap_lots WHERE karat=21") if r["g"]), 2), "price": pr.get("k21_sell"), "buy": pr.get("k21_buy"),
            "shift": [r["name"] for r in s.q("SELECT u.name FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.closed_at IS NULL OR (h.desk IS NOT NULL AND h.ok_at IS NULL)")]}


def ask_first(app, alone=False):
    """Before the switch: has anyone else pressed it? The main laptop and a second one that can't see each other ask the site, so it is never written twice."""
    import sync_client
    c = sync_client._cfg(app.store)
    if not (c.get("url") and c.get("key")):
        return
    hub = getattr(app, "_hub", None)
    away = alone or bool(hub and any(not x["live"] for x in hub.status()["devices"]))
    for _ in range(2):
        try:
            r = sync_client.run_once(app.store, timeout=10, lock=app.lock, wait=10)
            bad = isinstance(r, dict) and r.get("skipped")
        except Exception as e:
            print("golive ask:", repr(e), flush=True)
            bad = True
        if bad and away:
            raise GoldError("التشغيل الآن يحتاج الإنترنت، لأن اللابتوب الثاني غير متصل. شغّل اللابتوبين معاً، أو تأكد من الإنترنت")


def _golive_price(s, uid, ref, buy):
    p = s.current_prices() or {}
    if p.get("k21_sell") != ref or p.get("k21_buy") != buy:
        s.set_prices(uid, ref, buy, k24_sell=None, k24_buy=None)
        import sync_client
        sync_client.mark_price_changed(s)


def _joined(s, me):
    """The switch was pressed on the other laptop while this one was off or apart: what this one did meanwhile in the old way comes in too."""
    for x in old_debts(s)[0]:
        if not s.one("SELECT 1 FROM bl WHERE acct=?", ("deb:" + x["no"],)):
            post(s, core.new_id(), "deb0", me, {"name": x["name"], "phone": x["phone"], "debt": x["debt"], "total": x["total"], "due": x["due"], "at": x["at"]},
                 [["deb:" + x["no"], "YER", x["left"]]], party=x["phone"], ref=x["no"])
    import ops
    for h in s.q("SELECT id, user_id FROM shifts WHERE closed_at IS NULL AND desk IS NULL"):
        if not op(s, "o" + h["id"]):
            n = (ops.current_shift(s, h["user_id"]) or {}).get("expected_now") or 0
            post(s, "o" + h["id"], "open", me, {"cash": {"YER": n}}, [["d:" + h["id"], "YER", n]], ref=h["id"])


def golive(s, uid, d):
    """Once, from any laptop, by the owner, the manager or the accountant, with every drawer closed: the opening balances, and the shop works by this book from here on."""
    me = person(s, uid)
    oid = core.new_id()
    made = core.past().get("ops") or {}
    if made:                                                          # it was pressed on the other laptop alone: written here exactly as it was there
        s.backup()
        _golive_price(s, uid, float(d["price"]), float(d.get("buy") or 0) or (s.current_prices() or {}).get("k21_buy"))
        for r in made.values():
            take(s, r, 0)
        core.past().pop("ops")
        _joined(s, me)
        s.log(uid, "book_on", "settings", None, {"price": float(d["price"])})
        s.db.commit()
        return {"on": True}
    if op(s, oid):
        return {"on": True}
    auto = unopened(s)                                                 # already working: only what each place opens with is written
    if on(s) and not auto:
        raise GoldError("أرصدة البداية مكتوبة من قبل" if s.mode == "live" else "النظام الجديد يعمل من قبل")
    if not boss(me):
        raise GoldError("التشغيل للمالك أو المدير أو المحاسب")
    if site(s):
        raise GoldError("التشغيل من برنامج المحل على أي لابتوب")
    b = before_live(s)
    if b["shift"]:
        raise GoldError("يجب إغلاق كل الأدراج واعتمادها أولاً: " + "، ".join(b["shift"]))
    ref = num(d.get("price"), "سعر البيع", 1, 1e8)
    buy = num(d.get("buy") or b["buy"], "سعر الشراء", 1, 1e8)
    if buy > ref:
        raise GoldError("سعر الشراء أعلى من سعر البيع")
    c = {"usd": num(d.get("usd"), "صرف الدولار", 1, 1e5), "sar": num(d.get("sar"), "صرف السعودي", 1, 1e5)}
    ls = []
    for k, v in (d.get("open") or {}).items():
        a, _, u = k.partition(":")
        if (a, u) not in MACC:
            raise GoldError("رصيد غير معروف")
        ls.append([a, u, round(num(v or 0, ACC[a]) - (bal(s, a, u) if auto else 0), 3)])      # what is there now, whatever moved before he wrote it
    s.backup()
    _golive_price(s, uid, ref, buy)
    if auto:
        post(s, oid, "golive", me, {"cfg": c, "price": ref}, ls)
        s.log(uid, "book_first", "settings", None, {"price": ref})
        s.db.commit()
        return {"on": True}
    ds, rest = old_debts(s)
    for x in ds:
        post(s, core.new_id(), "deb0", me, {"name": x["name"], "phone": x["phone"], "debt": x["debt"], "total": x["total"], "due": x["due"], "at": x["at"]}, [["deb:" + x["no"], "YER", x["left"]]], party=x["phone"], ref=x["no"])
    import ops
    for x in s.q("SELECT * FROM suppliers ORDER BY created_at"):
        z = ops.supplier_balance(s, x["id"])
        post(s, core.new_id(), "party", me, {"t": "sup", "name": x["name"], "phone": x["phone"] or "", "note": x["notes"] or ""},
             [["sup:%s:v" % x["id"], "YER", -z["due"]], ["sup:%s:g" % x["id"], "g21", -z["due_g"]]], party=x["id"])
    post(s, oid, "golive", me, {"cfg": c, "price": ref}, ls + [["cust:" + ph, "YER", v] for ph, v in rest.items()])
    s.log(uid, "book_on", "settings", None, {"price": ref})
    s.db.commit()
    return {"on": True}


# ================================================================ what the screens ask
def name_of(k, d):
    return "رصيد سابق" if k == "cust_in" and d.get("old") else KIND[k]


def _say(k, d):
    """One line of words on an operation."""
    p = " + ".join(money(x["amt"], x["cur"]) for x in d.get("pays") or [])
    if k == "sale":
        return "%s%s%s" % (money(d["total"]), " · آجل " + money(d["debt"]) if d.get("debt") else "", " · من ذهبه " + gr(d["gold"]) if d.get("gold") else "")
    if k == "buy":
        return money(d["total"])
    if k == "deb0":
        return money(d["debt"])
    if k in ("short", "long"):
        return "%s %s · %s" % (d["title"], d["code"], gr(d.get("cut") or d.get("add") or 0))
    if k in ("ext_in", "ext_out"):
        return "%s · %s %s · مصنعية %s" % (d["shop"], d["name"], gr(d["g"]), money(d["mk"]))
    if k == "ext_set":
        return "%s · %s · %s" % (d["shop"], d["name"], d["say"])
    if k == "sup_in":
        return "%s · %s · %s · مصنعية %s" % (d["sup"], gr(d["g"]), "يرجع كسر" if d["mode"] == "gold" else money(d["val"]), money(d["mk"]))
    if k == "sup_pay":
        return "%s · %s" % (d["sup"], d["vnote"]) if d["what"] == "g" else "%s · %s %s" % (d["sup"], "مصنعية" if d["what"] == "m" else "قيمة ذهب", p)
    if k == "sup_scrap":
        return "%s · %s%s" % (d["sup"], gr(d["g"]), " مقابل " + money(d["val"]) if d.get("val") else "")
    if k == "sup_adj":
        return "%s · %s" % (d["sup"], d["why"])
    if k == "exp":
        return " · ".join(x for x in (d["cat"], d.get("to"), d.get("note"), p, "خُصم سلف " + money(d["cut"]) if d.get("cut") else "") if x)
    if k[:3] == "oth":
        return " · ".join(x for x in (" + ".join(y for y in ([gr(d["gold"]) + " ذهب"] if d.get("gold") else []) + [money(v, c) for c, v in (d.get("money") or {}).items()] + [p] if y), ("عليه" if d["on"] == "him" else "له") if k == "oth0" else "", d.get("note")) if x)
    if k == "emp_back":
        return "%s · %s" % (d["name"], p)
    if k in ("cust_in", "cust_out", "debt_pay"):
        return " + ".join(x for x in ([gr(d["gold"]) + " ذهب"] if d.get("gold") else []) + [money(v, c) for c, v in (d.get("money") or {}).items()] + [p] if x) + "".join(" · " + d[x] for x in ("what", "note") if d.get(x))
    if k == "deb_back":
        return money(d["total"])
    if k in ("pledge", "pledge_out"):
        return "%s · %s" % (d["what"], gr(d["g"]))
    if k == "move":
        return "%s ← %s · %s" % (d["bn"], d["an"], money(d["amt"], d["cur"]))
    if k in ("ask", "ans"):
        t = "سلفة " + money(d["amt"], d["cur"]) if d["what"] == "adv" else "سعر البيع"
        return t if k == "ask" else "%s · %s%s" % (d["name"], t, "" if d["ok"] else " · رُفضت")
    if k == "rev":
        return "%s · %s" % (d["say"], d["why"])
    if k == "void":
        return "%s · %s" % (d["no"], d.get("why") or "")
    if k == "acc":
        return "%s%s" % (d.get("name") or "", "".join(" · %s %s" % ("زيادة" if v > 0 else "عجز", money(abs(v), c)) for c, v in d["diff"].items()) or " · مطابق")
    if k == "match":
        n = len([r for r in d["rows"] if r["diff"]])
        return "فيها %d فروقات" % n if n else "مطابقة"
    if k == "mv":
        return money(d["amt"], d["cur"])
    if k == "open":
        return " + ".join(money(v, c) for c, v in d["cash"].items() if v) or "0"
    if k == "cfg":
        c = d["cfg"]
        return "متابع المعلقات " + d["pend"] if d.get("pend") else " · ".join("%s %s" % (n, "{:,.0f}".format(c[x])) for x, n in (("usd", "الدولار"), ("sar", "السعودي")) if x in c)
    if k == "paper":
        return d["note"]
    if k[:3] == "am_":
        return "%s %s · %s%s" % (d["title"], d.get("code") or "", gr(d["g"]), " · فاتورة " + d["no"] if d.get("no") else " · " + p if p else "")
    if k == "ext_note":
        return " · ".join(x for x in (d["name"], d["note"], "موعدهم " + d["day"] if d["day"] else "") if x)
    return d.get("name") or ""


OUTS = ("exp", "sup_pay", "cust_out", "ext_set", "am_pay", "oth_out")


def outs(s, a, b):
    """«دفتر الخارج»: every payment that left us, wherever it also shows."""
    rows, tot = [], {c: 0.0 for c in CUR}
    for r in s.q("SELECT id, ts, who, kind, d, party, ref FROM bk WHERE kind IN ('exp','sup_pay','cust_out','ext_set','am_pay','oth_out') AND substr(ts,1,10) BETWEEN ? AND ? ORDER BY ts DESC, rowid DESC LIMIT 800", (a, b)):
        d = json.loads(r["d"])
        if r["kind"] in ("cust_out", "oth_out") and not d["pays"] or r["kind"] == "ext_set" and not (d.get("out") and d.get("pays")):
            continue
        x = undone(s, r["id"])
        for p in d["pays"]:
            tot[p["cur"]] += 0 if x else p["amt"]
        rows.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "kind": r["kind"], "say": {"exp": d.get("cat"), "sup_pay": "مورد · " + ("مصنعية" if d.get("what") == "m" else "ذهب " + gr(d["g"]) if d.get("what") == "g" else "قيمة ذهب"),
                     "cust_out": "سحب عميل", "ext_set": "محل خارجي", "am_pay": "بدل أمانة", "oth_out": "حساب خارجي"}.get(r["kind"]), "to": d.get("to") or d.get("sup") or "", "note": d.get("note") or (d.get("say") if r["kind"] == "ext_set" else "") or "",
                     "pays": [dict(p, srcn=where(s, p["src"])) for p in d["pays"]], "total": d.get("total"), "no": d.get("vno") or "", "undone": x})
    return {"rows": rows, "tot": {k: round(v, 2) for k, v in tot.items()}}


def moves(s, a="", b="", acct="", kind="", who="", n=300):
    w, arg = ["1=1"], []
    if a:
        w.append("substr(b.ts,1,10) BETWEEN ? AND ?"); arg += [a, b or a]
    if kind:
        w.append("b.kind=?"); arg.append(kind)
    if acct:
        w.append("EXISTS (SELECT 1 FROM bl l WHERE l.op=b.id AND l.acct=?)"); arg.append(acct)
    out = []
    for r in s.q("SELECT b.* FROM bk b WHERE %s AND b.kind NOT IN ('deb0','party','cust_new','oth0') ORDER BY b.ts DESC, b.rowid DESC LIMIT %d" % (" AND ".join(w), n), arg):
        d = json.loads(r["d"])
        x = {"id": r["id"], "ts": r["ts"], "who": r["who"], "kind": r["kind"], "say": name_of(r["kind"], d), "what": _say(r["kind"], d), "no": d.get("vno") or (r["ref"] if r["kind"] in ("sale", "buy", "void") else ""),
             "undone": undone(s, r["id"]), "can": r["kind"] in TURN and not (r["kind"] == "ans" and not d.get("ok"))}
        if acct:
            x["l"] = [[u, v] for c, u, v in lines(s, r["id"]) if c == acct]
        out.append(x)
    return out


def day_lines(s, day):
    """The closing report's words on the money and the gold."""
    if not on(s):
        return []
    t, out, f = types(s, day, day), [], lambda x: "{:,.0f}".format(x)
    for k, n in (("sale", "البيع بالنوع"), ("purchase", "الشراء بالنوع")):
        L = [x for x in t[k][:-1] if x["n"]]
        if L:
            out += [n + ":"] + ["• %s: %.2f جم · %s ر.ي · متوسط الجرام %s" % (x["k"], x["g"], f(x["v"]), f(x["avg"])) for x in L]
    o = outs(s, day, day)["tot"]
    if any(o.values()):
        out.append("دفتر الخارج: " + " + ".join(money(o[c], c) for c in CUR if o[c]))
    b = curs(s, "safe")
    out.append("الخزنة: " + " + ".join(money(b[c], c) for c in CUR if b[c] or c == "YER") + " · الكسر %.2f جم" % bal(s, "scrap", "g21"))
    bad = shorts(s, day, day)
    if bad:
        out.append("الفروقات: " + "، ".join("%s %s %s" % (x["where"], "زيادة" if x["diff"] > 0 else "نقص", money(abs(x["diff"]), x["u"]) if x["u"] in CUR else gr(abs(x["diff"]))) for x in bad[:6]) + " ⚠️")
    m, w = last_match(s), papers(s)
    if not m or m["ts"][:10] != day:
        out.append("مطابقة الخزنة والذهب: لم تُنشأ اليوم")
    if w:
        out.append("حركات على الورق لم تُكتب: %d ⚠️" % len(w))
    return out


def safe_view(s):
    open_ = s.q("SELECT h.id, h.desk, h.user_id, u.name FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.closed_at IS NULL OR (h.desk IS NOT NULL AND h.ok_at IS NULL) ORDER BY h.opened_at")
    adv = {}
    for r in s.q("SELECT acct, unit, SUM(amt) a FROM bl WHERE acct LIKE 'adv:%' GROUP BY acct, unit HAVING ABS(SUM(amt))>.4"):
        nm = (s.one("SELECT name FROM desk_users WHERE id=?", (r["acct"][4:],)) or s.one("SELECT name FROM users WHERE id=?", (r["acct"][4:],)) or {}).get("name") or ""
        adv.setdefault(nm, {})[r["unit"]] = round(r["a"], 2)
    return {"acc": {a: curs(s, a) for a in ("safe", "kur", "srf")}, "gold": {a: units(s, a) for a in GOLD}, "plg": bal(s, "plg", "g21"), "amn": bal(s, "amn", "g21"),
            "drawers": [{"id": "d:" + r["id"], "name": r["name"] if r["desk"] else "درج المحل", "cur": curs(s, "d:" + r["id"])} for r in open_], "adv": adv,
            "cfg": cfg(s), "match": last_match(s), "papers": papers(s), "asks": asks(s)}


def srcs(s, me):
    """From where money may be paid: his own drawer first; the other drawers and the safe for the management."""
    a = shop_drawer(s, me)
    out = [[a, "درجي" if site(s) else "درج المحل", curs(s, a) if boss(me) or not site(s) else {}]] if a else []      # a seller counts before he knows
    if boss(me):
        if holdings.keeper(me):
            out.append(["safe", "الخزنة", curs(s, "safe") if holdings.is_open(s, uid_of(me, s)) else {}])
        for r in s.q("SELECT h.id, h.desk, u.name FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.closed_at IS NULL ORDER BY h.opened_at"):
            if "d:" + r["id"] != a:
                out.append(["d:" + r["id"], "درج " + r["name"] if r["desk"] else "درج المحل", curs(s, "d:" + r["id"])])
        out += [["oth:" + i, "سلفة من " + x["name"], {}] for i, x in parties(s, "oth").items()]
    return out


def closes(s, a, b):
    """The closing book: every drawer that was counted and received, a line each: what it opened with, sold and bought, what should have been in it, what was, and who received it."""
    out = []
    for r in s.q("SELECT ts, who, ref, d FROM bk WHERE kind='acc' AND substr(ts,1,10) BETWEEN ? AND ? ORDER BY ts DESC, rowid DESC LIMIT 400", (a, b)):
        d, sh, o = json.loads(r["d"]), s.one("SELECT desk, opened_at, closed_at FROM shifts WHERE id=?", (r["ref"],)) or {}, op(s, "o" + r["ref"])
        t = types(s, sid=r["ref"])
        out.append({"id": r["ref"], "ts": r["ts"], "by": r["who"], "name": (d.get("name") or "") if sh.get("desk") else "درج المحل", "opened": sh.get("opened_at") or "", "closed": sh.get("closed_at") or "",
                    "cash": (o or {"d": {"cash": {}}})["d"]["cash"], "exp": d["exp"], "got": d["got"], "diff": d["diff"], "why": d.get("why") or "", "sale": t["sale"][-1], "buy": t["purchase"][-1]})
    return out


def shorts(s, a, b):
    """Every difference found in a drawer or in the safe, with its reason and the person."""
    out = []
    for r in s.q("SELECT ts, who, kind, d FROM bk WHERE kind IN ('acc','match') AND substr(ts,1,10) BETWEEN ? AND ? ORDER BY ts DESC", (a, b)):
        d = json.loads(r["d"])
        if r["kind"] == "acc":
            out += [{"ts": r["ts"], "by": r["who"], "where": "درج " + (d.get("name") or ""), "u": c, "exp": d["exp"][c], "got": d["got"][c], "diff": v, "why": d["why"], "who": d.get("name") or ""} for c, v in d["diff"].items()]
        else:
            out += [{"ts": r["ts"], "by": r["who"], "where": ACC[x["a"]], "u": x["u"], "exp": x["exp"], "got": x["got"], "diff": x["diff"], "why": x["why"], "who": x["who"]} for x in d["rows"] if x["diff"]]
    return out


def _pages(s):
    """The pages the program shows only while there is something in them: reservations, gift cards."""
    from core import site_open
    return {"first": unopened(s), "res": bool(site_open(s) or s.one("SELECT 1 FROM reservations WHERE status IN ('pending','active') LIMIT 1")),
            "gift": bool(s.one("SELECT 1 FROM cards WHERE kind='gift' AND status='active' LIMIT 1"))}


def look(s, uid, m, d):
    """What a screen asks, changing nothing."""
    d = d if isinstance(d, dict) else {}
    me = person(s, uid)
    if m == "on":
        return dict(_pages(s), on=on(s))
    if m == "before":
        if not boss(me):
            raise GoldError("للمالك أو المحاسب")
        return before_live(s)
    if not on(s):
        raise GoldError("النظام الجديد لم يعمل حتى الآن")
    day = clock(s)[:10]
    a, b = str(d.get("a") or day)[:10], str(d.get("b") or d.get("a") or day)[:10]
    if m == "start":
        p = s.current_prices() or {}
        return {"cfg": cfg(s), "srcs": srcs(s, me), "boss": boss(me), "ref": p.get("k21_sell"), "ref24": p.get("k24_sell"), "buy": p.get("k21_buy"), "asks": asks(s) if boss(me) else [], "cats": CATS, "org": ORG, "today": day,
                "papers": papers(s), "keeper": holdings.keeper(me), "fol": holdings.follows(s, me), "pend": holdings.follower(s)["name"], **_pages(s)}
    if m == "vault":
        return holdings.door(s, uid, d)
    if m == "ask":
        return {"ans": answer(s, str(d.get("id") or ""))}
    if m == "piece":
        import ops
        p = _piece(s, d.get("code"))
        i = s.one("SELECT i.number, i.created_at, i.customer_name, i.customer_phone FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE ii.piece_id=? AND i.status='ok' AND i.kind='sale' ORDER BY i.created_at DESC LIMIT 1", (p["id"],))
        return {"code": p["code"], "title": p.get("title") or p["type"], "type": p["type"], "karat": p["karat"], "weight": p["weight"], "origin": p.get("origin") or "", "status": p["status"], "am": p.get("am_who") or "",
                "inv": dict(i) if i and p["status"] == "sold" else None, "log": piece_log(s, p["code"]), "ref": s.gram_price(p["karat"], "sell")}
    if m == "gold":
        return {k: units(s, k) for k in GOLD}
    if m == "pend":
        if not holdings.follows(s, me):
            raise GoldError("متابعة المعلقات عند " + (holdings.follower(s)["name"] or "الإدارة"))
        return holdings.pend(s)
    if m == "ams":
        return holdings.ams(s)
    if m == "whos":                                                    # everyone a piece may belong to
        return {t: [{"id": x["id"], "name": x["name"], "phone": x["phone"]} for x in parties(s, t).values()] for t in ("sup", "ext", "oth")}
    if m == "ext":
        return {"shops": ext_list(s) if holdings.follows(s, me) else [{"id": x["id"], "name": x["name"]} for x in parties(s, "ext").values()], "papers": papers(s)}
    if m == "ext_items":
        return ext_items(s, str(d.get("shop") or ""), bool(d.get("open")), d.get("dir") or "")
    if m == "customers":
        return customers(s, d.get("q"))
    if m == "customer":
        return customer(s, d.get("phone"))
    if m == "pledges":
        return pledges(s)
    if m == "resizes":
        return [x for k in ("short", "long") for x in moves(s, a, b, kind=k)]
    if not boss(me):
        raise GoldError("للمالك أو المحاسب")
    if m in ("safe", "worth", "opening", "summary", "sides") or m == "moves" and str(d.get("acct") or ""):
        holdings.guard(s, uid, me)
    if m == "worth":
        return holdings.worth(s)
    if m == "summary":
        return holdings.summary(s)
    if m == "sides":
        return dict(holdings.sides(s), sum=holdings.summary(s)["sum"])
    if m == "accts":
        return holdings.accounts(s, str(d.get("t") or "cust"))
    if m == "acct":
        return holdings.account(s, str(d.get("t") or ""), d.get("id"))
    if m == "opening":
        return holdings.opening(s)
    if m == "ledger":
        return holdings.ledger(s, a, b, str(d.get("side") or ""), str(d.get("who") or ""))
    if m == "emps":
        return holdings.emps(s, a, b)
    if m == "emp":
        return holdings.ledger(s, "2000-01-01", day, "", str(d.get("id") or "-"))["rows"]
    if m in holdings.REPS:
        return holdings.rep(s, m, a, b)
    if m == "safe":
        return safe_view(s)
    if m == "olds":
        return olds(s)
    if m == "oths":
        return sorted(oths(s), key=lambda x: x["name"])
    if m == "sups":
        return sorted([dict(x, **sup_bal(s, i)) for i, x in parties(s, "sup").items()], key=lambda x: -(x["v"] + x["m"] + x["g"] * 1000))
    if m == "sup":
        x = _sup(s, {"sup": d.get("id")})
        run, rows = {"v": 0.0, "m": 0.0, "g": 0.0}, []
        for r in s.q("SELECT * FROM bk WHERE party=? AND kind IN ('party','sup_in','sup_pay','sup_scrap','sup_adj','rev') ORDER BY ts, rowid", (x["id"],)):
            dd = json.loads(r["d"])
            ch = {"v": 0.0, "m": 0.0, "g": 0.0}
            for c, _, v in lines(s, r["id"]):
                if c.startswith("sup:"):
                    ch[c[-1]] -= v
            if r["kind"] == "party" and not any(ch.values()):
                continue
            for k in run:
                run[k] = round(run[k] + ch[k], 3)
            rows.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "kind": r["kind"], "say": "رصيد سابق" if r["kind"] == "party" else KIND[r["kind"]], "what": "" if r["kind"] == "party" else _say(r["kind"], dd),
                         "ch": ch, "run": dict(run), "undone": undone(s, r["id"]), "can": r["kind"] in TURN, "no": dd.get("vno") or ""})
        return dict(x, bal=sup_bal(s, x["id"]), rows=rows[::-1])
    if m == "outs":
        return outs(s, a, b)
    if m == "moves":
        return moves(s, a, b, str(d.get("acct") or ""), str(d.get("kind") or ""))
    if m == "types":
        cr = s.one("SELECT COALESCE(SUM(json_extract(d,'$.debt')),0) a FROM bk WHERE kind='sale' AND substr(ts,1,10) BETWEEN ? AND ? AND NOT EXISTS (SELECT 1 FROM bk v WHERE v.rev=bk.id)", (a, b))["a"]
        return {"credit": cr, "all": types(s, a, b), "by": [dict(types(s, a, b, uid=u["user_id"]), name=u["name"]) for u in
                s.q("SELECT DISTINCT i.user_id, u.name FROM invoices i JOIN users u ON u.id=i.user_id WHERE i.status='ok' AND substr(i.created_at,1,10) BETWEEN ? AND ? ORDER BY u.name", (a, b))]}
    if m == "closes":
        return closes(s, a, b)
    if m == "shorts":
        return shorts(s, a, b)
    if m == "shift":
        sh = s.one("SELECT h.*, u.name FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.id=?", (str(d.get("id") or ""),))
        if not sh:
            raise GoldError("الدرج غير موجود")
        return dict(drawer(s, sh), types=types(s, sid=sh["id"]), name=sh["name"], counted=json.loads(sh["cur"] or "{}"), at=sh["opened_at"])
    raise GoldError("أمر غير معروف")


DO = {"party": do_party, "cust_new": do_cust_new, "oth": do_oth, "ext_new": do_ext_new, "ext_set": do_ext_set, "paper": do_paper, "paper_ok": do_paper_ok, "short": do_short, "long": do_long, "sup_in": do_sup_in, "sup_pay": do_sup_pay,
      "sup_scrap": do_sup_scrap, "sup_adj": do_sup_adj, "exp": do_exp, "move": do_move, "debt_pay": do_debt_pay, "cust_in": do_cust_in, "old": do_old, "cust_out": do_cust_out, "deb_back": do_deb_back, "pledge": do_pledge,
      "pledge_out": do_pledge_out, "ask": do_ask, "ans": do_ans, "match": do_match, "cfg": do_cfg, "rev": do_rev}
import holdings      # noqa: E402  (it needs the names above)
MINE = {"oth", "old", "sup_in", "sup_pay", "sup_scrap", "sup_adj", "move", "match", "cfg", "rev", "ans", "cust_out", "open_g", "open_ok", "pend_who", "am_pay", "emp_back"}      # the owner, the manager and the accountant


def do(s, uid, m, d):
    """One press. The same press again (its name comes from the press itself) gives the same answer and changes nothing."""
    d = d if isinstance(d, dict) else {}
    if m == "golive":
        return golive(s, uid, d)
    if m not in DO and m not in holdings.DO:
        raise GoldError("أمر غير معروف")
    if not on(s):
        raise GoldError("النظام الجديد لم يعمل حتى الآن")
    me = person(s, uid)
    if m in MINE and not boss(me) and not late():
        raise GoldError("للمالك أو المحاسب")
    if m in holdings.SHUT:
        holdings.guard(s, uid, me)
    if m in ("ans", "cfg") and not holdings.keeper(me) and not late():
        raise GoldError("الخزنة للمالك والمحاسب فقط")
    oid = core.new_id()
    made = (core.past().get("ops") or {})
    if made:                                                          # it happened on the other laptop: written exactly as it was there
        for r in made.values():
            take(s, r, 0)
        s.db.commit()
        return {"id": oid}
    if op(s, oid):
        x = op(s, oid)["d"]
        return {"id": oid, "number": x.get("vno") or "", "left": x.get("left")}
    r = (DO.get(m) or holdings.DO[m])(s, me, d, oid)
    s.log(uid, "book_" + m, "book", oid, {"what": (_say(m, op(s, oid)["d"]) if op(s, oid) else "")[:200]})
    s.db.commit()
    return r
