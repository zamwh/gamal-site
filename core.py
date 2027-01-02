# -*- coding: utf-8 -*-
"""Core logic for the Gamal Almshrqi Gold & Jewelry branch program.

Everything here works offline on a local SQLite file. Demo and live data
live in two separate database files, so resetting the demo can never touch
real data.
"""
import base64
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import re
import sys
import time
import secrets
import shutil
import sqlite3
import threading
import uuid

APP_NAME = "GamalAlmshrqi"
BASE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_NAME)

KARATS = (18, 21, 24)
STATUSES = ("available", "reserved", "sold", "transfer", "inactive")
ROLES = ("owner", "manager", "accountant", "seller")
BOSS = ("owner", "manager", "accountant")      # the same rights for the three (31 Dec 2026: the owner is mostly away). One exception: an owner's own account is changed only by an owner
ORIGINS = ("دبي أصلي", "خليجي", "بدون تدخل")      # where a piece comes from (the shop's words, 1 Jan 2027); the last one prints nothing on the label

SCHEMA = """
CREATE TABLE IF NOT EXISTS presses (u TEXT PRIMARY KEY, ts TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS branches (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, address TEXT, phone TEXT, map_url TEXT);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL, branch_id TEXT, salt TEXT NOT NULL, pw_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prices (
  id TEXT PRIMARY KEY, k21_sell REAL, k21_buy REAL, k18_sell REAL, k18_buy REAL,
  k24_sell REAL, k24_buy REAL, pound_sell REAL, pound_buy REAL,
  usd_rate REAL, sar_rate REAL, user_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pieces (
  id TEXT PRIMARY KEY, code TEXT UNIQUE NOT NULL, type TEXT NOT NULL,
  karat INTEGER NOT NULL, weight REAL NOT NULL, making_mode TEXT NOT NULL,
  making_value REAL NOT NULL DEFAULT 0, category TEXT NOT NULL DEFAULT 'new',
  cost_per_gram REAL, branch_id TEXT NOT NULL, status TEXT NOT NULL,
  show_online INTEGER NOT NULL DEFAULT 1, notes TEXT, created_by TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY, number TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
  branch_id TEXT NOT NULL, user_id TEXT NOT NULL, customer_name TEXT,
  customer_phone TEXT, customer_id_note TEXT, subtotal REAL NOT NULL,
  adjust_amount REAL NOT NULL DEFAULT 0, adjust_reason TEXT, deposit REAL NOT NULL DEFAULT 0,
  total REAL NOT NULL, signature TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ok',
  void_reason TEXT, voided_by TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoice_items (
  id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL, piece_id TEXT, description TEXT NOT NULL,
  karat INTEGER NOT NULL, weight REAL NOT NULL, base_gram_price REAL NOT NULL,
  gram_price REAL NOT NULL, making REAL NOT NULL DEFAULT 0, line_total REAL NOT NULL,
  as_scrap INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS exchanges (
  id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL, old_invoice_id TEXT, piece_id TEXT NOT NULL, karat INTEGER NOT NULL,
  weight REAL NOT NULL, gram_price REAL NOT NULL, line_total REAL NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trade_ins (
  id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL, karat INTEGER NOT NULL, weight REAL NOT NULL,
  base_gram_price REAL NOT NULL, gram_price REAL NOT NULL, line_total REAL NOT NULL, note TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scrap_lots (
  id TEXT PRIMARY KEY, karat INTEGER NOT NULL, weight REAL NOT NULL,
  cost_per_gram REAL NOT NULL, branch_id TEXT NOT NULL, invoice_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id TEXT, action TEXT NOT NULL,
  entity TEXT, entity_id TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS reservations (
  id TEXT PRIMARY KEY, number TEXT UNIQUE NOT NULL, piece_id TEXT NOT NULL, customer_name TEXT NOT NULL,
  customer_phone TEXT NOT NULL, quoted_price REAL NOT NULL, deposit REAL NOT NULL, status TEXT NOT NULL,
  policy_text TEXT NOT NULL, accepted_at TEXT NOT NULL, created_at TEXT NOT NULL, confirmed_at TEXT,
  confirmed_by TEXT, expires_at TEXT, closed_at TEXT, close_note TEXT);
CREATE INDEX IF NOT EXISTS ix_pieces_status ON pieces(status);
CREATE INDEX IF NOT EXISTS ix_inv_created ON invoices(created_at);
"""


SET_SLOTS = ["سلسلة", "حلق", "خاتم", "كف", "أسورة", "حزام"]      # the parts a set can have; none of them is required except the base
SET_BASE = ("سلسلة", "حلق")                                        # without these in stock it is no longer a set


class GoldError(Exception):
    """Business-rule error with an Arabic message meant for the user."""


# Dec 2026: gold brought from another shop is sold on our invoice but its money is that shop's: this shop's figures leave it out
OWN_TOTAL = "(total - COALESCE(outside,0))"                                  # an invoice's amount that is this shop's
OWN_N = "COUNT(CASE WHEN COALESCE(outside,0)=0 OR total<>outside THEN 1 END)"   # invoices that are not only another shop's gold
OWN_ITEM = "COALESCE(ii.outside,0)=0"                                        # lines that are this shop's pieces


# Dec 2026: the second laptop sells alone while the main one is away (till_off.py). When its sales arrive they are written down as they
# happened: `past()` holds, for this thread only, their time, prices, numbers and total. SKEW: the main laptop's clock, on the second one.
# "u" is the press's own name: every id made in it comes out of it, so the same press gives the same ids on both laptops. "late": it is
# being written down after it happened, so the rules and passwords that were checked then are not asked again.
_PAST = threading.local()
SKEW = 0


def past():
    return getattr(_PAST, "d", None) or {}


def now():
    return past().get("ts") or (dt.datetime.now() + dt.timedelta(seconds=SKEW)).replace(microsecond=0).isoformat(sep=" ")


def today():
    return dt.date.fromisoformat(now()[:10])


def new_id():
    d = past()
    if d.get("u"):
        tag, k = sys._getframe(1).f_code.co_name, d.setdefault("k", {})
        k[tag] = k.get(tag, 0) + 1
        return hashlib.sha256(("%s|%s|%d" % (d["u"], tag, k[tag])).encode()).hexdigest()[:32]
    return uuid.uuid4().hex


def _hash_pw(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()


# ---------------------------------------------------------------- amounts in words
_ONES = ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة",
         "أحد عشر", "اثنا عشر", "ثلاثة عشر", "أربعة عشر", "خمسة عشر", "ستة عشر", "سبعة عشر",
         "ثمانية عشر", "تسعة عشر"]
_TENS = ["", "", "عشرون", "ثلاثون", "أربعون", "خمسون", "ستون", "سبعون", "ثمانون", "تسعون"]
_HUNDREDS = ["", "مائة", "مائتان", "ثلاثمائة", "أربعمائة", "خمسمائة", "ستمائة", "سبعمائة",
             "ثمانمائة", "تسعمائة"]
_SCALES = [(10 ** 9, "مليار", "ملياران", "مليارات", "ملياراً"),
           (10 ** 6, "مليون", "مليونان", "ملايين", "مليوناً"),
           (10 ** 3, "ألف", "ألفان", "آلاف", "ألفاً")]


def _under_1000(n):
    parts = []
    h, r = divmod(n, 100)
    if h:
        parts.append(_HUNDREDS[h])
    if r:
        if r < 20:
            parts.append(_ONES[r])
        else:
            t, o = divmod(r, 10)
            parts.append((_ONES[o] + " و" if o else "") + _TENS[t])
    return " و".join(parts)


def number_to_arabic_words(n):
    n = int(round(n))
    if n == 0:
        return "صفر"
    parts = []
    for value, one, two, plural, tanween in _SCALES:
        count, n = divmod(n, value)
        if not count:
            continue
        last2 = count % 100
        if count == 1:
            parts.append(one)
        elif count == 2:
            parts.append(two)
        elif 3 <= last2 <= 10:
            parts.append(_under_1000(count) + " " + plural)
        elif 11 <= last2 <= 99:
            parts.append(_under_1000(count) + " " + tanween)
        else:
            parts.append(_under_1000(count) + " " + one)
    if n:
        parts.append(_under_1000(n))
    return " و".join(parts)


def amount_in_words(n):
    return "فقط " + number_to_arabic_words(n) + " ريال يمني لا غير"


# ---------------------------------------------------------------- codes
def barcode_svg(code):
    import barcode
    from barcode.writer import SVGWriter
    buf = io.BytesIO()
    barcode.get("code128", code, writer=SVGWriter()).write(
        buf, {"module_height": 8, "module_width": 0.25, "quiet_zone": 1, "write_text": False})
    return buf.getvalue().decode()


try:
    import qrcode as _qrcode
    import qrcode.image.svg  # noqa: F401  (loads the SVG writer)
except ImportError:
    _qrcode = None


SITE_DEFAULT = "https://almshrqigold.com"      # the shop's own domain (bought Dec 2026)
SITE_DOMAINS = ("almshrqigold.com", "www.almshrqigold.com")   # fixed: the site, labels, channel and links always use these

def qr_svg(text, small=False):
    if _qrcode is None:      # the library is missing on this machine: a plain label instead of stopping the sale
        safe = (text or "")[:40].replace("&", "&amp;").replace("<", "&lt;")
        return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" fill="#fff" stroke="#000"/>'
                '<text x="100" y="105" font-size="11" text-anchor="middle">%s</text></svg>' % safe)
    if small:      # labels: fewest squares, so each square prints bigger and a phone reads it through glass
        q = _qrcode.QRCode(error_correction=_qrcode.constants.ERROR_CORRECT_L, box_size=10, border=1)
        q.add_data(text)
        q.make(fit=True)
        img = q.make_image(image_factory=_qrcode.image.svg.SvgPathImage)
    else:
        img = _qrcode.make(text, image_factory=_qrcode.image.svg.SvgPathImage, box_size=10, border=1)
    buf = io.BytesIO()
    img.save(buf)
    out = buf.getvalue().decode()
    if small:      # sharp square edges: a label printer prints each square whole, no grey edges for its driver to guess
        out = out.replace("<svg ", '<svg shape-rendering="crispEdges" ', 1)
    return out


def svg_data_uri(svg):
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


# ---------------------------------------------------------------- store
class Store:
    def __init__(self, mode="demo", base_dir=BASE_DIR):
        if mode not in ("demo", "live"):
            raise ValueError(mode)
        self.mode = mode
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)
        self.path = os.path.join(base_dir, f"{mode}.db")
        fresh = not os.path.exists(self.path)
        self._io = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self._fresh = fresh
        self._migrate()
        if fresh:
            self._init_settings()
            if mode == "demo":
                seed_demo(self)
        if mode == "demo" and not demo_staff():
            self._hide_demo_staff()
        self._one_branch()
        self.db.commit()                  # never leave the database locked for other programs after opening it

    def _hide_demo_staff(self):
        """Only the accounts the owner made himself show up: the sample manager, seller and accountant are switched off
        (kept, so the old demo sales still name who made them)."""
        r = self.db.execute("""UPDATE users SET active=0 WHERE active=1 AND username IN ('manager','seller','accountant')
                               AND name LIKE '%(تجريبي)%'""")
        if r.rowcount:
            self.db.commit()

    # ---- helpers
    # one reader at a time: two threads running the same query on this one connection take each other's rows (Dec 2026: a visitor's
    # page that came back empty or as an error once in a while)
    def q(self, sql, args=()):
        with self._io:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with self._io:
            r = self.db.execute(sql, args).fetchone()
            return dict(r) if r else None

    def setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(r["value"]) if r else default

    def set_setting(self, key, value, commit=True):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))
        if commit:
            self.db.commit()

    def log(self, user_id, action, entity=None, entity_id=None, details=None):
        self.db.execute("INSERT INTO audit (ts,user_id,action,entity,entity_id,details) VALUES (?,?,?,?,?,?)",
                        (now(), user_id, action, entity, entity_id,
                         json.dumps(details, ensure_ascii=False) if details is not None else None))

    MIGRATIONS = {
        "pieces": [("title", "TEXT"), ("photos", "TEXT NOT NULL DEFAULT '[]'"), ("style", "TEXT"),
                   ("occasion", "TEXT"), ("description", "TEXT"), ("traits", "TEXT"),
                   ("title_en", "TEXT"), ("media", "TEXT"), ("new_until", "TEXT"), ("featured", "INTEGER NOT NULL DEFAULT 0"),
                   ("twin", "TEXT"),
                   ("featured_until", "TEXT"), ("media_at", "TEXT"),
                   ("set_code", "TEXT"), ("set_title", "TEXT"), ("set_slot", "TEXT"), ("origin", "TEXT")],
        "reservations": [("hold", "INTEGER DEFAULT 0"), ("hold_until", "REAL"), ("night", "INTEGER DEFAULT 0"), ("reviewed", "INTEGER DEFAULT 0"), ("verdict", "TEXT"),
                         ("ai", "TEXT"), ("dev", "TEXT"), ("ip", "TEXT"), ("rhash", "TEXT"), ("ref", "TEXT"),
                         ("kind", "TEXT NOT NULL DEFAULT 'deposit'"), ("payer_name", "TEXT"),
                         ("receipt", "TEXT"), ("amount", "REAL"), ("source", "TEXT"), ("session", "TEXT"),
                         ("pickup", "TEXT"), ("grp", "TEXT")],
        "invoice_items": [("std_making", "REAL"), ("making_discount", "REAL NOT NULL DEFAULT 0"), ("resize", "REAL NOT NULL DEFAULT 0"),
                          ("outside", "INTEGER NOT NULL DEFAULT 0")],
        "invoices": [("pay_method", "TEXT"), ("trade_in", "REAL NOT NULL DEFAULT 0"), ("pay_currency", "TEXT"), ("pay_foreign", "REAL"),
                     ("outside", "REAL NOT NULL DEFAULT 0"),
                     ("cash_in", "REAL"), ("cash_out", "REAL"), ("voided_at", "TEXT"),
                     ("desk", "TEXT"), ("scan", "TEXT")],      # what really moved in the drawer (ops.drawer)
    }

    def _migrate(self):
        for table, cols in self.MIGRATIONS.items():
            have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            for name, decl in cols:
                if name not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        # Nov 2026: the One Mall address had an invented floor/shop number, and the branch order differed from the owner's
        if self.one("SELECT 1 FROM branches WHERE address=?", ("خط السبل — مركز وإن مول، الدور الأول، المحل رقم 3",)):
            self.db.execute("UPDATE branches SET name='الفرع الثالث', address='السبل — داخل ون مول' WHERE address=?", ("خط السبل — مركز وإن مول، الدور الأول، المحل رقم 3",))
            self.db.execute("UPDATE branches SET name='الفرع الثاني' WHERE address='بجوار البوابة الرئيسية لمركز جرعان'")
        self._one_shop()
        # the log is only ever added to (owner, 31 Dec 2026): the database itself refuses to change or remove a line, whoever asks. The real shop's papers too: cancelled, never deleted
        for t, what in (("audit", "DELETE"), ("audit", "UPDATE")) + ((("invoices", "DELETE"),) if self.mode == "live" else ()):
            self.db.execute("CREATE TRIGGER IF NOT EXISTS keep_%s_%s BEFORE %s ON %s BEGIN SELECT RAISE(ABORT, 'السجل لا يُمسح ولا يُعدَّل'); END" % (t, what.lower(), what, t))
        import cuts
        self.db.executescript(cuts.SCHEMA)
        import ops
        ops.ensure(self)
        import cards
        cards.ensure(self)
        import ledger
        ledger.ensure(self)
        import desk
        desk.ensure(self)
        import book
        book.ensure(self)
        if self.one("SELECT 1 FROM settings WHERE key='secret'") and self.setting("payments") is None:
            self._init_web_settings()
        lk = self.setting("links")                       # Dec 2026: the shop's WhatsApp channel (the invoice QR page shows it), once
        if isinstance(lk, dict) and "wa_channel" not in lk:
            self.set_setting("links", dict(lk, wa_channel="https://whatsapp.com/channel/0029VaU5e8tDJ6GwKXTWsl1O"))
        lk = self.setting("links")                       # Dec 2026: the shop's Google Maps review link («قيّمنا» on the invoice QR page), once
        if isinstance(lk, dict) and "gmaps" not in lk:
            self.set_setting("links", dict(lk, gmaps="https://g.page/r/CcUpgJJuy5v3EAE/review"))
        lk = self.setting("links")                       # Dec 2026: the shop's Telegram channel (on the invoice QR page), once; the owner can change it after
        if isinstance(lk, dict) and not self.setting("tg_link_v1"):
            if not str(lk.get("telegram") or "").startswith("https://"):
                self.set_setting("links", dict(lk, telegram="https://t.me/almashrqigold"))
            self.set_setting("tg_link_v1", True)
        if self.setting("reservation") is None:          # a brand-new live database has none: the site must still open (it answered 500 before)
            self.set_setting("reservation", {"hours": 24, "deposit_pct": 10, "free_cancel_hours": 2,
                                             "noshow_deduct_pct": 10, "noshow_min": 0, "refund_days": 3})
        self.db.commit()

    def _init_web_settings(self):
        self.set_setting("payments", [])          # [{"name": "بنك ...", "holder": "...", "account": "..."}]
        self.set_setting("links", {"tiktok": "https://www.tiktok.com/@almashraqi.gold8", "facebook": "https://www.facebook.com/share/1JkbaD2t5t/", "instagram": "https://www.instagram.com/almashreqi_gold", "whatsapp": "+967770088801", "wa_channel": "https://whatsapp.com/channel/0029VaU5e8tDJ6GwKXTWsl1O", "gmaps": "https://g.page/r/CcUpgJJuy5v3EAE/review", "telegram": "https://t.me/almashrqigold"})
        self.set_setting("purchase", {"lock_note": "السعر يثبت بسعر الذهب وقت وصول التحويل كاملاً"})

    def _init_settings(self):
        self.set_setting("secret", secrets.token_hex(32))
        self.set_setting("shop", {"name": "جمال المشرقي للذهب والمجوهرات",
                                  "name_en": "Gamal Almshrqi Gold and Jewelry",
                                  "phone": "", "address": "إب - اليمن"})
        self.set_setting("min_scrap_margin", 0)
        self.set_setting("pound_weight", 8)
        self.set_setting("invoice_seq", 0)
        self.set_setting("piece_seq", 0)
        self.set_setting("reservation", {"hours": 24, "deposit_pct": 10, "free_cancel_hours": 2,
                                         "noshow_deduct_pct": 10, "noshow_min": 0, "refund_days": 3})
        self._init_web_settings()

    # ---- users
    def create_user(self, username, name, role, password, branch_id=None, by=None, demo=False):
        if role not in ROLES:
            raise GoldError("رتبة غير معروفة")
        if by and role == "owner" and self.user(by)["role"] != "owner":
            raise GoldError("حساب صاحب محل جديد يضيفه صاحب المحل فقط")
        if len(password) < (8 if role in ("owner", "manager", "accountant") and not demo else 6):
            raise GoldError("كلمة السر يجب أن تكون %d أحرف على الأقل" % (8 if role in ("owner", "manager", "accountant") else 6))
        salt = secrets.token_hex(16)
        uid = new_id()
        try:
            self.db.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,1,?)",
                            (uid, username.strip(), name.strip(), role, branch_id, salt,
                             _hash_pw(password, salt), now()))
        except sqlite3.IntegrityError:
            raise GoldError("اسم المستخدم موجود مسبقاً")
        self.log(by, "user_create", "user", uid, {"username": username, "role": role})
        self.db.commit()
        return uid

    def update_my_account(self, uid, current_password, name=None, username=None, new_password=None):
        """Anyone (the owner too) changes only his own name / username / password, after confirming his current password."""
        u = self.one("SELECT * FROM users WHERE id=? AND active=1", (uid,))
        if not u or not hmac.compare_digest(u["pw_hash"], _hash_pw(current_password or "", u["salt"])):
            raise GoldError("كلمة السر الحالية غير صحيحة")
        sets, args = [], []
        if name is not None and name.strip():
            sets.append("name=?"); args.append(name.strip())
        if username is not None and username.strip() and username.strip() != u["username"]:
            sets.append("username=?"); args.append(username.strip())
        if new_password:
            need = 8 if u["role"] in ("owner", "manager", "accountant") else 6
            if len(new_password) < need:
                raise GoldError("كلمة السر يجب أن تكون %d أحرف على الأقل" % need)
            salt = secrets.token_hex(16)
            sets += ["salt=?", "pw_hash=?"]; args += [salt, _hash_pw(new_password, salt)]
        if not sets:
            raise GoldError("لم أغيّر شيئاً")
        try:
            self.db.execute("UPDATE users SET " + ",".join(sets) + " WHERE id=?", args + [uid])
        except sqlite3.IntegrityError:
            raise GoldError("اسم المستخدم موجود مسبقاً")
        self.log(uid, "account_update", "user", uid, {"password": bool(new_password), "username": username})
        self.db.commit()
        return True

    def owner_update_user(self, by, target_id, name=None, username=None, new_password=None, role=None, branch_id="__keep__", active=None, delete=False):
        """The owner, the manager or the accountant: change, stop (active=0, 1 = resume) or delete (hidden for good, history kept) any other user."""
        self.require(by, "owner")
        t = self.one("SELECT * FROM users WHERE id=? AND active IN (0,1)", (target_id,))
        if not t:
            raise GoldError("المستخدم غير موجود")
        if target_id == by:
            raise GoldError("حسابك أنت تغيّره من «حسابي»")
        if (t["role"] == "owner" or role == "owner") and self.user(by)["role"] != "owner":      # nobody shuts the owner out of his own shop
            raise GoldError("حساب صاحب المحل لا يغيّره إلا صاحب المحل")
        sets, args = [], []
        if delete:
            sets.append("active=2")
        else:
            if name is not None and name.strip():
                sets.append("name=?"); args.append(name.strip())
            if username is not None and username.strip() and username.strip() != t["username"]:
                sets.append("username=?"); args.append(username.strip())
            if new_password:
                need = 8 if (role or t["role"]) in ("owner", "manager", "accountant") else 6
                if len(new_password) < need:
                    raise GoldError("كلمة السر يجب أن تكون %d أحرف على الأقل" % need)
                salt = secrets.token_hex(16)
                sets += ["salt=?", "pw_hash=?"]; args += [salt, _hash_pw(new_password, salt)]
            if role is not None and role != t["role"]:
                if role not in ROLES:
                    raise GoldError("رتبة غير معروفة")
                sets.append("role=?"); args.append(role)
            if branch_id != "__keep__":
                sets.append("branch_id=?"); args.append(branch_id or None)
            if active is not None:
                sets.append("active=?"); args.append(1 if active else 0)
        if not sets:
            raise GoldError("لم أغيّر شيئاً")
        if (delete or active == 0 or (role is not None and role != "owner")) and t["role"] == "owner":
            others = self.one("SELECT COUNT(*) n FROM users WHERE role='owner' AND active=1 AND id!=?", (target_id,))["n"]
            if not others:
                raise GoldError("يجب أن يبقى صاحب محل واحد على الأقل")
        try:
            self.db.execute("UPDATE users SET " + ",".join(sets) + " WHERE id=?", args + [target_id])
        except sqlite3.IntegrityError:
            raise GoldError("اسم المستخدم موجود مسبقاً")
        self.log(by, "user_delete" if delete else "user_update", "user", target_id, {"username": t["username"]})
        self.db.commit()
        return True

    LOCK_WINDOW = 900                 # seconds a failed attempt counts
    LOCK_PER_IP = 5                   # wrong tries for one user from one address
    LOCK_PER_USER = 20                # wrong tries for one user from everywhere (guessing from many addresses)

    def _fail_count(self, key):
        f = getattr(self, "_login_fails", None)
        if f is None:
            f = self._login_fails = {}
        now = time.time()
        ts = [t for t in f.get(key, []) if now - t < self.LOCK_WINDOW]
        f[key] = ts
        if len(f) > 5000:
            for k in [k for k, v in f.items() if not v or now - v[-1] >= self.LOCK_WINDOW]:
                f.pop(k, None)
        return ts

    def login(self, username, password, ip=""):
        """A right password opens; a wrong one is counted. Past the limit the account (for that address, or for everyone) waits 15
        minutes even for the right password, and the owner is told once. A local desktop login (no address) is not locked per address."""
        user = (username or "").strip().lower()[:60]
        per_user, per_ip = self._fail_count(("u", user)), self._fail_count(("ui", user, ip)) if ip else []
        if len(per_user) >= self.LOCK_PER_USER or len(per_ip) >= self.LOCK_PER_IP:
            raise GoldError("محاولات خاطئة كثيرة. انتظر 15 دقيقة ثم حاول")
        u = self.one("SELECT * FROM users WHERE username=? AND active=1", ((username or "").strip(),))
        h = _hash_pw(password or "", u["salt"] if u else "00" * 16)      # the same work whether the user exists or not
        if not u or not hmac.compare_digest(u["pw_hash"], h):
            now = time.time()
            self._login_fails[("u", user)].append(now)
            if ip:
                self._login_fails.setdefault(("ui", user, ip), []).append(now)
            self.log(None, "login_failed", "user", None, {"username": username, "ip": ip})
            self.db.commit()
            if (ip and len(per_ip) + 1 == self.LOCK_PER_IP) or len(per_user) + 1 == self.LOCK_PER_USER:
                hook = getattr(self, "on_lockout", None)
                if hook:
                    try:
                        hook(username, ip or "الجهاز")
                    except Exception:
                        pass
            raise GoldError("اسم المستخدم أو كلمة السر غير صحيحة")
        self._login_fails.pop(("ui", user, ip), None)
        self.log(u["id"], "login", "user", u["id"])
        self.db.commit()
        return {k: u[k] for k in ("id", "username", "name", "role", "branch_id")}

    def reset_password(self, username, new_password):
        """After the owner's Telegram code was checked: a new password for this user, no old one needed."""
        u = self.one("SELECT id, role FROM users WHERE username=? AND active=1", ((username or "").strip(),))
        if not u:
            raise GoldError("اسم المستخدم غير موجود")
        need = 8 if u["role"] in ("owner", "manager", "accountant") else 6
        if len(new_password or "") < need:
            raise GoldError("كلمة السر يجب أن تكون %d أحرف على الأقل" % need)
        salt = secrets.token_hex(16)
        self.db.execute("UPDATE users SET salt=?, pw_hash=? WHERE id=?", (salt, _hash_pw(new_password, salt), u["id"]))
        self.log(u["id"], "password_reset", "user", u["id"], {"via": "telegram code"})
        self.db.commit()
        return True

    def login_users(self):
        """Names to pick from on the login screen (no passwords)."""
        return self.q("SELECT username,name,role FROM users WHERE active=1 ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'manager' THEN 1 WHEN 'accountant' THEN 2 ELSE 3 END, created_at")

    def check_manager_password(self, password):
        """True when the password belongs to an active owner, manager or accountant (needed to close a shift)."""
        if past().get("late"):
            return True
        for u in self.q("SELECT pw_hash,salt FROM users WHERE active=1 AND role IN ('owner','manager','accountant')"):
            if hmac.compare_digest(u["pw_hash"], _hash_pw(password or "", u["salt"])):
                return True
        return False

    def user(self, uid):
        u = self.one("SELECT id,username,name,role,branch_id FROM users WHERE id=? AND active IN (1,3)", (uid,))      # 3: on the site only, a seller of «الكاشير عبر الإنترنت» (desk.py), never a login here
        if not u:
            raise GoldError("المستخدم غير موجود")
        return u

    def require(self, uid, *roles):
        u = self.user(uid)
        if u["role"] not in roles and not (u["role"] in BOSS and ("owner" in roles or "manager" in roles)):      # see BOSS
            raise GoldError("ليس لديك صلاحية لهذه العملية")
        return u

    # ---- prices
    def current_prices(self):
        if past().get("prices"):
            return dict(past()["prices"])
        return self.one("SELECT * FROM prices ORDER BY created_at DESC, rowid DESC LIMIT 1")

    def set_prices(self, uid, k21_sell, k21_buy, k18_sell=None, k18_buy=None, k24_sell=None,
                   k24_buy=None, pound_sell=None, pound_buy=None, usd_rate=None, sar_rate=None):
        self.require(uid, "owner", "manager")
        def num(v):
            try:
                x = float(v)
            except (TypeError, ValueError):
                raise GoldError("أدخل سعر بيع وشراء صحيح لعيار 21")
            if x != x or x in (float("inf"), float("-inf")):
                raise GoldError("أدخل سعر بيع وشراء صحيح لعيار 21")
            return x
        k21_sell, k21_buy = num(k21_sell), num(k21_buy)
        if k21_sell <= 0 or k21_buy <= 0:
            raise GoldError("أدخل سعر بيع وشراء صحيح لعيار 21")
        derive = lambda base, k: round(base * k / 21)
        pw = float(self.setting("pound_weight", 8))
        opt = lambda v: num(v) if v else None
        for k24, k21, w in ((opt(k24_sell), k21_sell, "بيع"), (opt(k24_buy), k21_buy, "شراء")):      # the bars' price typed by hand: a missing or extra zero stops here
            if k24 and not k21 < k24 < k21 * 1.5:
                raise GoldError("راجع سعر %s جرام عيار 24: يجب أن يكون أعلى من عيار 21 وقريب منه (المحسوب %s)" % (w, "{:,.0f}".format(derive(k21, 24))))
        if opt(k24_sell) and opt(k24_buy) and num(k24_buy) > num(k24_sell):
            raise GoldError("سعر شراء عيار 24 أعلى من سعر البيع")
        row = {
            "k21_sell": k21_sell, "k21_buy": k21_buy,
            "k18_sell": opt(k18_sell) or derive(k21_sell, 18),
            "k18_buy": opt(k18_buy) or derive(k21_buy, 18),
            "k24_sell": opt(k24_sell) or derive(k21_sell, 24),
            "k24_buy": opt(k24_buy) or derive(k21_buy, 24),
            "pound_sell": opt(pound_sell) or round(k21_sell * pw),
            "pound_buy": opt(pound_buy) or round(k21_buy * pw),
            "usd_rate": opt(usd_rate),
            "sar_rate": opt(sar_rate),
        }
        pid = new_id()
        self.db.execute("""INSERT INTO prices VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (pid, row["k21_sell"], row["k21_buy"], row["k18_sell"], row["k18_buy"],
                         row["k24_sell"], row["k24_buy"], row["pound_sell"], row["pound_buy"],
                         row["usd_rate"], row["sar_rate"], uid, now()))
        self.log(uid, "prices_set", "prices", pid, row)
        self.db.commit()
        cb = getattr(self, "price_cb", None)            # the server posts every new price in the shop's Telegram channel
        if cb:
            try:
                cb(row)
            except Exception as e:
                print("price_cb:", e, flush=True)
        return self.current_prices()

    def gram_price(self, karat, side="sell"):
        p = self.current_prices()
        if not p:
            raise GoldError("لا يوجد سعر لليوم. أدخل سعر الذهب أولاً")
        if int(karat) not in KARATS:
            raise GoldError("عيار غير مدعوم")
        return float(p[f"k{int(karat)}_{side}"])

    # ---- branches
    SHOP_NAME = "جمال المشرقي للذهب والمجوهرات"

    def _one_shop(self):
        """Nov 2026: the system works as one shop, the location next to the main gate of Jar'an center, under the
        shop's own name: no branch numbers anywhere. The other locations stay in the database, hidden, so adding
        branches later is a setting away (setting "single_branch"). Runs once on an existing database."""
        if self.setting("single_shop_v1") is not None:
            return
        if getattr(self, "_fresh", False) or not self.one("SELECT 1 FROM branches"):
            self.set_setting("single_shop_v1", "skipped")       # a new database keeps what it is created with
            return
        gate = self.one("SELECT * FROM branches WHERE address LIKE '%البوابة%' ORDER BY rowid LIMIT 1")
        if gate:
            moved = self.q("SELECT code, branch_id FROM pieces WHERE branch_id<>? AND status IN ('available','reserved','inactive')", (gate["id"],))
            self.db.execute("UPDATE branches SET name=? WHERE id=?", (self.SHOP_NAME, gate["id"]))
            self.db.execute("UPDATE pieces SET branch_id=? WHERE branch_id<>? AND status IN ('available','reserved','inactive')", (gate["id"], gate["id"]))
            self.db.execute("UPDATE users SET branch_id=? WHERE branch_id IS NOT NULL AND branch_id<>?", (gate["id"], gate["id"]))
            self.set_setting("single_branch", gate["id"])
            self.log(None, "one_shop", "branch", gate["id"], {"moved": [[m["code"], m["branch_id"]] for m in moved]})
        self.set_setting("single_shop_v1", "done")

    def main_branch_id(self):
        """The shop's one branch: the one customers see (next to Jarraan's main gate), else the first."""
        bid = self.setting("single_branch")
        if bid and self.one("SELECT 1 FROM branches WHERE id=?", (bid,)):
            return bid
        try:
            sf = storefront(self).get("branch_id")
        except Exception:
            sf = None
        if sf and self.one("SELECT 1 FROM branches WHERE id=?", (sf,)):
            return sf
        r = self.one("SELECT id FROM branches ORDER BY rowid LIMIT 1")
        return r["id"] if r else None

    def _one_branch(self):
        """Owner, 2026-12-02: one branch everywhere until he says otherwise (setting "multi_branch" brings the others back; they are
        kept in the database, hidden). Every start: the one branch is fixed, and every piece and user belongs to it."""
        if self.setting("multi_branch"):
            return
        main = self.main_branch_id()
        if not main:
            return
        changed = 0
        if self.setting("single_branch") != main:
            self.set_setting("single_branch", main)
            changed += 1
        nm = (self.one("SELECT name FROM branches WHERE id=?", (main,)) or {}).get("name") or ""
        if nm.strip() in ("الفرع الأول", "الفرع الثاني", "الفرع الثالث", "الفرع الرئيسي", ""):       # no branch numbers anywhere
            changed += self.db.execute("UPDATE branches SET name=? WHERE id=?", (self.SHOP_NAME, main)).rowcount
        changed += self.db.execute("UPDATE pieces SET branch_id=? WHERE branch_id<>?", (main, main)).rowcount
        changed += self.db.execute("UPDATE users SET branch_id=? WHERE branch_id IS NOT NULL AND branch_id<>?", (main, main)).rowcount
        try:
            st = dict(self.setting("storefront", {}) or {})
            if st.get("branch_id") and st["branch_id"] != main:
                st["branch_id"] = main; self.set_setting("storefront", st)
        except Exception:
            pass
        changed += self.db.execute("UPDATE users SET name='المدير (تجريبي)' WHERE name='مدير الفرع (تجريبي)'").rowcount
        if changed:
            self.db.commit()

    def one_shop(self):
        """The one shop when the system runs as a single shop, else None."""
        bid = self.setting("single_branch")
        return self.one("SELECT * FROM branches WHERE id=?", (bid,)) if bid else None

    def branches(self):
        rows = self.q("SELECT * FROM branches ORDER BY rowid")
        bid = None if self.setting("multi_branch") else self.setting("single_branch")
        if bid and any(r["id"] == bid for r in rows):
            rows = [r for r in rows if r["id"] == bid]
        order = ["الأول", "الثاني", "الثالث", "الرابع", "الخامس"]
        return sorted(rows, key=lambda r: next((i for i, w in enumerate(order) if w in (r["name"] or "")), 99))

    # ---- pieces
    def _next_code(self, commit=True, own=False):
        c = past().get("code")
        if c and not own:                          # made on the second laptop while alone: its label may already be on the piece
            c["n"] = c.get("n", 0) + 1
            return "%s%06d" % (c["pre"], c["from"] + c["n"] - 1)
        seq = int(self.setting("piece_seq", 0)) + 1
        self.set_setting("piece_seq", seq, commit)
        # each branch POS has its own prefix (set when it is linked to the server), so codes never collide
        prefix = self.setting("code_prefix") or ("D" if self.mode == "demo" else "G")
        return f"{prefix}{seq:06d}"

    def add_piece(self, uid, type_, karat, weight, making_mode, making_value, branch_id,
                  category="new", cost_per_gram=None, notes="", show_online=True,
                  title="", photos=None, style="", occasion="", description="", code=None, media=None, twin=None, origin=""):
        """twin: the code of the first of identical pieces entered together («الحبات», Dec 2026): each has its own code
        and label, the website shows them as one piece, their photos are shared."""
        u = self.user(uid)
        try:
            karat = int(karat)
        except (TypeError, ValueError):
            raise GoldError("عيار غير مدعوم")
        if karat not in KARATS:
            raise GoldError("عيار غير مدعوم")
        try:
            weight = float(weight)
            making_value = float(making_value or 0)
            if self.setting("book_on") and not past().get("late"):       # the reference price holds the making (1 Jan 2027)
                making_value = 0.0
        except (TypeError, ValueError):
            raise GoldError("الوزن أو المصنعية رقم غير صحيح")
        if weight != weight or weight in (float("inf"), float("-inf")) or making_value != making_value or making_value < 0:
            raise GoldError("الوزن أو المصنعية رقم غير صحيح")
        if weight <= 0:
            raise GoldError("الوزن يجب أن يكون أكبر من صفر")
        if making_mode not in ("gram", "fixed"):
            raise GoldError("نوع المصنعية غير صحيح")
        if not self.one("SELECT id FROM branches WHERE id=?", (branch_id,)):
            raise GoldError("الفرع غير موجود")
        if u["role"] == "seller" and u["branch_id"] and u["branch_id"] != branch_id and not past().get("late"):
            raise GoldError("البائع يضيف قطعاً لفرعه فقط")
        if code and self.one("SELECT 1 FROM pieces WHERE code=?", (code,)):
            raise GoldError(f"رقم القطعة {code} موجود")
        pid, code, ts = new_id(), (code or self._next_code()), now()
        self.db.execute("""INSERT INTO pieces (id, code, type, karat, weight, making_mode, making_value, category,
                           cost_per_gram, branch_id, status, show_online, notes, created_by, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (pid, code, type_.strip(), int(karat), round(weight, 3), making_mode,
                         float(making_value or 0), category, cost_per_gram, branch_id, "available",
                         1 if show_online else 0, notes, uid, ts, ts))
        self.db.execute("UPDATE pieces SET title=?, photos=?, style=?, occasion=?, description=? WHERE id=?",
                        ((title or "").strip() or None, json.dumps(list(photos or []), ensure_ascii=False),
                         style or None, occasion or None, (description or "").strip() or None, pid))
        if twin:
            self.db.execute("UPDATE pieces SET twin=? WHERE id=?", (str(twin)[:20].upper(), pid))
        if origin in ORIGINS:                  # one or two words beside the QR on the label: nowhere else
            self.db.execute("UPDATE pieces SET origin=? WHERE id=?", (origin, pid))
        if media:
            self._write_roles(pid, {k: v for k, v in media.items() if k in PHOTO_ROLES}, None)
        # every new piece shows as "new arrival" for a set number of days, then moves to its normal section by itself
        days = int((self.setting("showcase", {}) or {}).get("new_days", 14) or 0)
        if days > 0 and category != "weighed":
            self.db.execute("UPDATE pieces SET new_until=? WHERE id=?",
                            ((today() + dt.timedelta(days=days)).isoformat(), pid))
        self.log(uid, "piece_add", "piece", pid, {"code": code, "weight": weight, "karat": karat})
        self.db.commit()
        p = self.piece(code)
        if not getattr(self, "_quiet", False):
            import ops
            ops.on_new_piece(self, p)       # "new piece, photos needed" with buttons on Telegram
        return p

    # ---- piece photos by role: card (velvet catalog shot), macro (real close-up), orig (untouched real photo)
    def _write_roles(self, pid, roles, old):
        cur = dict(old or {})
        for k, v in roles.items():
            cur[k] = v or None
        ordered = [cur.get(k) for k in PHOTO_ROLES if cur.get(k)]
        # media_at: when a photo last changed (the Telegram channel waits for the photos to settle before posting)
        vals = (json.dumps(cur, ensure_ascii=False), json.dumps(list(dict.fromkeys(ordered)), ensure_ascii=False), now())
        self.db.execute("UPDATE pieces SET media=?, photos=?, media_at=? WHERE id=?", vals + (pid,))
        # identical pieces share their photos: one shoot for all of them
        self.db.execute("""UPDATE pieces SET media=?, photos=?, media_at=? WHERE id<>? AND twin IS NOT NULL
                           AND twin=(SELECT twin FROM pieces WHERE id=?)""", vals + (pid, pid))
        return cur

    def add_twins(self, uid, code, count):
        """«الحبات» (Dec 2026): `count` identical pieces in one entry — the first is `code`, the others copy it (same
        name, weight, making, photos), each with its own code and label. Returns all their codes, the first first."""
        n = max(1, min(50, int(count or 1)))
        p = self.piece(code)
        self.db.execute("UPDATE pieces SET twin=? WHERE id=?", (p["code"], p["id"]))
        self.db.commit()
        codes = [p["code"]]
        media = json.loads(p.get("media") or "null") if p.get("media") else None
        quiet = getattr(self, "_quiet", False)
        self._quiet = True                     # one «photos needed» notice for the lot, not one per piece
        try:
            for _ in range(n - 1):
                q = self.add_piece(uid, p["type"], p["karat"], p["weight"], p["making_mode"], p["making_value"], p["branch_id"],
                                   p["category"], p["cost_per_gram"], p["notes"] or "", bool(p["show_online"]), p["title"] or "",
                                   json.loads(p["photos"] or "[]"), p["style"] or "", p["occasion"] or "", p["description"] or "",
                                   media=media, twin=p["code"], origin=p.get("origin") or "")
                codes.append(q["code"])
        finally:
            self._quiet = quiet
        return codes

    def set_showcase(self, uid, code, new_days=None, featured=None, featured_days=None):
        """new_days: 0 removes "new arrival", N keeps it N more days from today.
        featured: True/False; featured_days: 0 or None = until switched off."""
        self.require(uid, "owner", "manager")
        p = self.piece(code)
        today = dt.date.today()
        if new_days is not None:
            n = int(new_days)
            self.db.execute("UPDATE pieces SET new_until=? WHERE id=?",
                            ((today + dt.timedelta(days=n)).isoformat() if n > 0 else None, p["id"]))
        if featured is not None:
            fd = int(featured_days or 0)
            self.db.execute("UPDATE pieces SET featured=?, featured_until=? WHERE id=?",
                            (1 if featured else 0, (today + dt.timedelta(days=fd)).isoformat() if featured and fd > 0 else None, p["id"]))
        self.db.execute("UPDATE pieces SET updated_at=? WHERE id=?", (now(), p["id"]))
        self.log(uid, "piece_showcase", "piece", p["id"], {"code": p["code"], "new_days": new_days, "featured": featured})
        self.db.commit()
        return self.piece(code)

    def set_piece_photos(self, uid, code, roles, allowed=False):
        """roles: {"card"|"macro"|"orig": filename or None to remove}. Website order: card, macro, orig. allowed: already asked (desk.photo)."""
        if not allowed:
            self.require(uid, "owner", "manager")
        p = self.piece(code)
        roles = {k: v for k, v in (roles or {}).items() if k in PHOTO_ROLES}
        old = piece_roles(p)
        cur = self._write_roles(p["id"], roles, old)
        if cur.get("orig") != old.get("orig"):
            self.db.execute("UPDATE pieces SET traits=NULL WHERE id=? AND (traits IS NULL OR traits NOT LIKE '%\"src\": \"manual\"%')", (p["id"],))
        self.db.execute("UPDATE pieces SET updated_at=? WHERE id=?", (now(), p["id"]))
        self.log(uid, "piece_photos", "piece", p["id"], {"code": p["code"], "roles": {k: bool(v) for k, v in cur.items()}})
        self.db.commit()
        return self.piece(code)

    def set_piece_media(self, uid, code, title=None, photos=None, style=None, occasion=None,
                        description=None, show_online=None):
        self.require(uid, "owner", "manager")
        p = self.piece(code)
        fields = {"title": title, "style": style, "occasion": occasion, "description": description}
        for k, v in fields.items():
            if v is not None:
                self.db.execute(f"UPDATE pieces SET {k}=? WHERE id=?", (v.strip() or None, p["id"]))
        if photos is not None:
            self.db.execute("UPDATE pieces SET photos=? WHERE id=?", (json.dumps(list(photos)), p["id"]))
            if '"src": "vision"' in (p.get("traits") or "") or '"src":"vision"' in (p.get("traits") or ""):
                self.db.execute("UPDATE pieces SET traits=NULL WHERE id=?", (p["id"],))   # new photo: read its look again
        if show_online is not None:
            self.db.execute("UPDATE pieces SET show_online=? WHERE id=?", (1 if show_online else 0, p["id"]))
        self.db.execute("UPDATE pieces SET updated_at=? WHERE id=?", (now(), p["id"]))
        self.log(uid, "piece_media", "piece", p["id"], {"code": p["code"]})
        self.db.commit()
        return self.piece(code)

    def piece(self, code):
        p = self.one("""SELECT p.*, b.name AS branch_name FROM pieces p
                        JOIN branches b ON b.id=p.branch_id WHERE p.code=?""", (code.strip().upper(),))
        if not p:
            raise GoldError("لا توجد قطعة بهذا الرقم")
        return p

    # ---- sets (Dec 2026): a set is its own pieces, each with its own barcode, sold alone or together. It stays a set
    # (on the site too) while its base is still in stock: the chain and the earrings; without them it just separates.
    def create_set(self, uid, title, parts, karat=21, making_mode="gram", making_value=0, branch_id=None, show_online=True,
                   style="", occasion="", description="", origin=""):
        """parts: [{"slot": one of SET_SLOTS, "weight": grams, "title": optional, "making_value": optional}]"""
        title = str(title or "").strip()[:60]
        if not title:
            raise GoldError("اكتب اسم الطقم")
        parts = [dict(x) for x in (parts or []) if x and float(x.get("weight") or 0) > 0]
        if not parts:
            raise GoldError("أضف قطع الطقم")
        for x in parts:
            if x.get("slot") not in SET_SLOTS:
                raise GoldError("نوع قطعة غير معروف في الطقم")
            try:
                w = float(x["weight"])
            except (TypeError, ValueError):
                raise GoldError("وزن غير صحيح")
            if not (0 < w < 2000):
                raise GoldError("وزن غير صحيح")
        have = {x["slot"] for x in parts}
        miss = [b for b in SET_BASE if b not in have]
        if miss:
            raise GoldError("يجب أن يكون في الطقم على الأقل: " + " و".join(SET_BASE) + " (ناقص: " + "، ".join(miss) + ")")
        u = self.user(uid)
        branch_id = branch_id or u["branch_id"] or self.main_branch_id() or self.branches()[0]["id"]
        made, code = [], None
        for x in sorted(parts, key=lambda x: SET_SLOTS.index(x["slot"])):
            mv = x.get("making_value")
            p = self.add_piece(uid, x["slot"], karat, x["weight"], making_mode, making_value if mv in (None, "") else mv, branch_id,
                               show_online=show_online, title=(str(x.get("title") or "").strip() or (x["slot"] + " — " + title))[:80],
                               style=style, occasion=occasion, description=description, origin=origin)
            code = code or ("SET" + p["code"])
            self.db.execute("UPDATE pieces SET set_code=?, set_title=?, set_slot=? WHERE id=?", (code, title, x["slot"], p["id"]))
            made.append(p["code"])
        self.log(uid, "set_add", "set", code, {"title": title, "pieces": made})
        self.db.commit()
        return self.set_info(code)

    def set_info(self, code):
        code = str(code or "").strip().upper()
        rows = self.q("SELECT * FROM pieces WHERE set_code=? ORDER BY created_at, code", (code,))
        if not rows:
            raise GoldError("الطقم غير موجود")
        avail = [r for r in rows if r["status"] in ("available", "reserved")]
        alive = all(any(r["set_slot"] == b for r in avail) for b in SET_BASE)
        return {"code": code, "title": rows[0]["set_title"], "alive": alive,
                "pieces": [dict(r, price=self.piece_price(r)["total"] if r["status"] in ("available", "reserved") else None) for r in rows],
                "available": [r["code"] for r in avail], "weight": round(sum(r["weight"] for r in avail), 3),
                "missing": [r["set_slot"] for r in rows if r["status"] not in ("available", "reserved")]}

    def list_sets(self):
        codes = [r["set_code"] for r in self.q("SELECT set_code, MAX(created_at) t FROM pieces WHERE set_code IS NOT NULL GROUP BY set_code ORDER BY t DESC LIMIT 300")]
        out = []
        for c in codes:
            try:
                out.append(self.set_info(c))
            except GoldError:
                pass
        return out

    def piece_price(self, p, gram_price=None, making_value=None):
        """making_value: optional lower making (per gram, or per piece for fixed) given to the customer as a discount"""
        gp = float(gram_price) if gram_price is not None else self.gram_price(p["karat"], "sell")
        std = p["making_value"] * p["weight"] if p["making_mode"] == "gram" else p["making_value"]
        mv = p["making_value"] if making_value in (None, "") else float(making_value)
        making = mv * p["weight"] if p["making_mode"] == "gram" else mv
        return {"gram_price": gp, "making": round(making), "std_making": round(std),
                "making_value": mv, "making_discount": max(0, round(std - making)),
                "gold": round(p["weight"] * gp), "total": round(p["weight"] * gp + making)}

    @staticmethod
    def one_of_twins(pieces):
        """Identical pieces («الحبات») show as one: the first of each group stays, the rest are left out.
        Returns (kept pieces, {left-out code: kept code})."""
        seen, keep, alias = {}, [], {}
        for p in pieces:
            t = p.get("twin") if hasattr(p, "get") else p["twin"]
            if t and t in seen:
                alias[p["code"]] = seen[t]
                continue
            if t:
                seen[t] = p["code"]
            keep.append(p)
        return keep, alias

    def list_pieces(self, status=None, branch_id=None, search="", stock=False):
        """stock: everything still in the shop, however many (a list for the screen stops at 500)."""
        sql = ("SELECT p.*, b.name AS branch_name FROM pieces p JOIN branches b ON b.id=p.branch_id "
               "WHERE 1=1")
        args = []
        if status:
            sql += " AND p.status=?"
            args.append(status)
        if branch_id:
            sql += " AND p.branch_id=?"
            args.append(branch_id)
        if search:
            sql += " AND (p.code LIKE ? OR p.type LIKE ? OR p.notes LIKE ? OR p.title LIKE ? OR p.set_title LIKE ? OR p.set_code LIKE ?)"
            args += [f"%{search}%"] * 6
        if stock:
            sql += " AND p.status IN ('available','reserved')"
        sql += " ORDER BY p.created_at DESC" + ("" if stock else " LIMIT 500")
        rows = self.q(sql, args)
        has_price = self.current_prices() is not None
        for r in rows:
            r["price"] = self.piece_price(r)["total"] if has_price else None
        return rows

    def set_piece_status(self, uid, code, status, reason=""):
        self.require(uid, "owner", "manager")
        if status not in ("available", "inactive"):
            raise GoldError("يمكن فقط التفعيل أو الإيقاف من هنا")
        p = self.piece(code)
        if p["status"] == "sold":
            raise GoldError("القطعة مباعة ومغلقة")
        self.db.execute("UPDATE pieces SET status=?, updated_at=? WHERE id=?", (status, now(), p["id"]))
        self.log(uid, "piece_status", "piece", p["id"], {"code": p["code"], "from": p["status"], "to": status, "reason": reason})
        self.db.commit()

    def transfer_piece(self, uid, code, to_branch):
        self.require(uid, "owner", "manager")
        p = self.piece(code)
        if p["status"] != "available":
            raise GoldError("لا يمكن نقل قطعة غير متاحة")
        if p["branch_id"] == to_branch:
            raise GoldError("القطعة في نفس الفرع")
        self.db.execute("UPDATE pieces SET branch_id=?, updated_at=? WHERE id=?", (to_branch, now(), p["id"]))
        self.log(uid, "piece_transfer", "piece", p["id"], {"code": p["code"], "from": p["branch_id"], "to": to_branch})
        self.db.commit()

    # ---- invoices
    def _next_invoice_no(self, kind, commit=True):
        if past().get("no"):                       # its paper was already printed with this number
            return past()["no"]
        seq = int(self.setting("invoice_seq", 0)) + 1
        self.set_setting("invoice_seq", seq, commit)
        prefix = {"sale": "S", "purchase": "P"}[kind]
        return f"{'D' if self.mode == 'demo' else ''}{prefix}{seq:06d}"

    def _sign(self, number, total, created_at):
        msg = f"{number}|{int(round(total))}|{created_at}".encode()
        return hmac.new(bytes.fromhex(self.setting("secret")), msg, hashlib.sha256).hexdigest()[:16]

    def invoice_scan_code(self, number):
        """What the invoice's barcode holds: its number and 6 secret digits only the shop can make, so a typed or
        made-up number can't stand in for the customer's original invoice at an exchange."""
        r = self.one("SELECT scan FROM invoices WHERE number=? AND scan IS NOT NULL", (str(number or "").strip().upper(),))
        if r:                                      # made at a seller's device: the site's code is on its paper
            return r["scan"]
        return self.scan_of(self.setting("secret"), str(number or "").strip().upper())

    @staticmethod
    def scan_of(secret, number):
        h = hmac.new(bytes.fromhex(secret), ("scan|" + number).encode(), hashlib.sha256).hexdigest()
        return number + "%06d" % (int(h[:12], 16) % 1000000)

    def parse_invoice_scan(self, payload):
        """The invoice number from a scanned invoice barcode, or None when it isn't one of ours."""
        payload = str(payload or "").strip().upper()
        if len(payload) > 6 and payload[-6:].isdigit() and hmac.compare_digest(self.invoice_scan_code(payload[:-6]), payload):
            return (self.setting("till_alias", {}) or {}).get(payload[:-6], payload[:-6])
        return None

    def verify_signature(self, number, total, created_at, sig):
        return hmac.compare_digest(self._sign(number, total, created_at), sig)

    def create_sale(self, *a, **k):
        try:
            inv = self._create_sale(*a, **k)
        except Exception:
            self.db.rollback()          # nothing half-written: weighed pieces and lines go together or not at all
            raise
        import ops
        ops.on_sale(self, inv)          # owner notice, customer card, restock reminder (never blocks the sale)
        return inv

    def _create_sale(self, uid, items, customer_name="", customer_phone="", adjust_amount=0,
                    adjust_reason="", deposit=0, pay_method=None, synced=False, trade_in=None, pay_currency=None,
                    exchange=None, exchange_ok=False, pay_foreign=None, settle=None):
        """synced: a sale already made in the shop program, sent by its sync. It happened: its own prices, making and deposit are
        recorded as they were (the shop already applied the rules and the manager's approvals)."""
        """items: [{"code": str, "gram_price": optional, "making": optional lower making}]
           or a piece sold by weight that was never registered: {"weighed": {"type","weight","karat","making_mode","making_value","note"}}
           or gold brought from another shop (Dec 2026): {"weighed": {"outside": true, "type": name, "weight", "amount"}} — the
           seller types the whole amount; the invoice reads like any other, but the money is the other shop's: it stays out of
           this shop's sales, grams and drawer (category «outside», invoices.outside)."""
        u = self.user(uid)
        if not items:
            raise GoldError("الفاتورة فارغة")
        items = [dict(i) for i in items]
        if any(i.get("weighed") for i in items):
            known = [self.piece(i["code"])["branch_id"] for i in items if not i.get("weighed")]
            br = (known[0] if known else None) or u["branch_id"] or self.branches()[0]["id"]
            for i in items:
                w = i.get("weighed")
                if not w:
                    continue
                weight = float(w.get("weight") or 0)
                if weight <= 0:
                    raise GoldError("اكتب وزن القطعة")
                if w.get("outside"):              # from another shop: the amount as typed, split as gold at today's price + the rest
                    amount = round(float(w.get("amount") or 0))
                    if amount <= 0:
                        raise GoldError("اكتب مبلغ القطعة")
                    if not (w.get("type") or "").strip():
                        raise GoldError("اكتب اسم القطعة")
                    today = self.gram_price(21, "sell")
                    gp = today if amount >= weight * today else amount / weight
                    w = {"type": w["type"], "weight": weight, "karat": 21, "making_mode": "fixed",
                         "making_value": max(0.0, amount - weight * gp), "note": "", "_outside": True, "amount": amount if i.get("kind") == "ext" else None,
                         "code": w.get("code")}
                    i["gram_price"], i["making"] = gp, None
                if w.get("amount") and not w.get("outside") or i.get("kind") == "ext":      # the book's sale: gold with its own whole amount, no making
                    i["sum"], i["making"] = round(float(w["amount"])), None
                    w = dict(w, making_mode="fixed", making_value=0)
                mode = w.get("making_mode") or "gram"
                if mode not in ("gram", "fixed"):
                    raise GoldError("نوع المصنعية غير صحيح")
                pid, code, ts0 = new_id(), w.get("code") or self._next_code(commit=False, own=i.get("_own")), now()     # no commit mid-sale: a refused invoice leaves nothing
                self.db.execute("""INSERT INTO pieces (id, code, type, karat, weight, making_mode, making_value, category,
                                   cost_per_gram, branch_id, status, show_online, notes, created_by, created_at, updated_at)
                                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (pid, code, (w.get("type") or "قطعة").strip(), int(w.get("karat") or 21), round(weight, 3),
                                 mode, float(w.get("making_value") or 0), "outside" if w.get("_outside") else "weighed", None, br, "available", 0,
                                 "من محل آخر" if w.get("_outside") else "كسر من المخزون" if i.get("kind") == "scrap" else "ذهب تطويل" if i.get("kind") == "added" else ("بيع بالوزن " + (w.get("note") or "")).strip(), uid, ts0, ts0))
                if (w.get("note") or "").strip():
                    self.db.execute("UPDATE pieces SET title=? WHERE id=?", (w["note"].strip(), pid))
                if w.get("origin"):
                    self.db.execute("UPDATE pieces SET origin=? WHERE id=?", (w["origin"], pid))
                i["code"] = code
        codes = [i["code"].strip().upper() for i in items]
        if len(set(codes)) != len(codes):
            raise GoldError("نفس القطعة مكررة في الفاتورة")
        adjust_amount = float(adjust_amount or 0)
        if adjust_amount and not adjust_reason.strip():
            raise GoldError("اكتب سبب الإضافة أو الخصم")
        branch_id, lines, subtotal, reserved_numbers, auto_deposit = None, [], 0, [], 0
        min_margin = float(self.setting("min_scrap_margin", 0))
        for item in items:
            p = self.piece(item["code"])
            if p.get("lent") and not synced and not past().get("late"):
                raise GoldError(f"القطعة {p['code']} عند {p['lent']}")
            res = self.reservation_for_piece(p["id"]) if p["status"] == "reserved" else None
            if p["status"] == "reserved" and not res:
                wh = (self.setting("web_holds", {}) or {}).get(p["code"])
                if wh and wh.get("status") == "pending":
                    raise GoldError(f"القطعة {p['code']} عليها طلب من الموقع ({wh.get('order')}) محجوزة للصباح. راجع الطلب من «الحجوزات»")
                if wh:
                    res = {"number": wh["number"], "deposit": float(wh.get("deposit") or 0), "kind": wh.get("kind"),
                           "quoted_price": float(wh.get("quoted_price") or 0)}
            if p["status"] != "available" and not res:
                raise GoldError(f"القطعة {p['code']} غير متاحة للبيع ({p['status']})")
            if res:
                reserved_numbers.append(res["number"])
                auto_deposit += 0 if synced else res["deposit"]
            # one shop now: pieces entered under another branch's name must not block a sale; the invoice takes the first piece's branch
            branch_id = branch_id or p["branch_id"]
            # Dec 2026: lengthened or shortened for the customer (a chain made longer/shorter): sold at its new weight.
            # The added gold comes out of the shop's cuttings, the cut gold goes into them (cuts.py).
            rz = round(float(item.get("resize") or 0), 3)
            if rz:
                nw = round(p["weight"] + rz, 3)
                if nw <= 0 or abs(rz) > max(p["weight"], 1) * .6:
                    raise GoldError(f"تعديل المقاس للقطعة {p['code']} غير منطقي ({rz:+g} جم)")
                p = dict(p, weight=nw, _resize=rz, _w0=p["weight"])
            override = item.get("gram_price")
            try:
                base = self.gram_price(p["karat"], "sell")
            except GoldError:
                if not (synced and override):
                    raise
                base = float(override)
            gp = float(override) if override not in (None, "") else base
            if synced and item.get("making_total") is not None:     # the shop's making, as charged
                mt = max(0.0, float(item["making_total"]))
                item["making"] = mt / max(p["weight"], 0.001) if p["making_mode"] == "gram" else mt
            if res and res["kind"] == "full" and not (synced and override):   # paid in full by transfer: price locked at transfer time
                making = p["making_value"] * p["weight"] if p["making_mode"] == "gram" else p["making_value"]
                gp = (res["quoted_price"] - making) / p["weight"]
                base = gp
            if item.get("sum") is not None:                      # the seller typed the whole amount: the gram's price comes out of it, nothing else is added
                gp = float(item["sum"]) / max(p["weight"], .001)
            if gp <= 0:
                raise GoldError("سعر الجرام غير صحيح")
            if p["category"] == "clean_scrap" and p["cost_per_gram"] is not None and not (res and res["kind"] == "full") and not synced:
                floor = p["cost_per_gram"] + min_margin
                if gp < floor and u["role"] not in BOSS and not past().get("late") and not past().get("boss"):
                    raise GoldError(f"سعر الجرام للقطعة {p['code']} أقل من الحد الأدنى المسموح")
            mk = item.get("making")
            if mk not in (None, "") and synced:
                mk = max(0.0, float(mk))
            elif mk not in (None, ""):
                mk = float(mk)
                if mk < 0 or mk > p["making_value"]:
                    raise GoldError("المصنعية لا تزيد عن الأصلية ولا تقل عن صفر")
                floor = float(self.setting("min_making_gram", 0) or 0)
                per_g = mk if p["making_mode"] == "gram" else mk / max(p["weight"], 0.001)
                if floor and per_g < floor and u["role"] not in BOSS and not past().get("late") and not past().get("boss"):
                    raise GoldError(f"مصنعية {p['code']} أقل من المسموح ({int(floor):,} للجرام). تحتاج موافقة المدير")
            price = self.piece_price(p, gp, mk)
            if item.get("sum") is not None:
                price.update(gram_price=gp, making=0, std_making=0, making_value=0, making_discount=0, gold=item["sum"], total=item["sum"])
                p = dict(p, _sum=1)
            lines.append((p, base, price))
            subtotal += price["total"]
        deposit = float(deposit or 0) + auto_deposit
        trades = self._trade_lines(u, trade_in, synced)
        trade_total = sum(t["line_total"] for t in trades)
        exch, seen = [], set()
        for e in (exchange or [])[:10]:
            c = str(e.get("code") if isinstance(e, dict) else e).strip().upper()
            if not c or c in seen:
                continue
            seen.add(c)
            x = self.exchange_lookup(c, synced)
            if not x:
                continue
            if not synced:                    # the customer's original invoice must have been scanned (anyone, the owner too): its barcode names this piece's sale
                scan = str(e.get("scan") or "") if isinstance(e, dict) else ""
                num = self.parse_invoice_scan(scan)
                if not num or num != x["old_number"]:
                    raise GoldError("الاستبدال بالفاتورة الأصلية فقط: امسح الباركود الذي تحت رقم الفاتورة")
            exch.append(x)
        if exch and not synced and u["role"] not in BOSS and not exchange_ok:
            raise GoldError("الاستبدال يحتاج كلمة سر المدير")
        if any(x["code"] in [str(i.get("code") or "").upper() for i in items] for x in exch):
            raise GoldError("لا يصح أن تستبدل القطعة بنفسها")
        exch_total = sum(x["line_total"] for x in exch)
        trade_total += exch_total
        total = round(subtotal + adjust_amount - deposit - trade_total)
        if past().get("total") is not None and total != past()["total"]:      # what the customer really paid
            adjust_amount += past()["total"] - total
            adjust_reason = adjust_reason or "فرق بيع بدون اتصال"
            total = past()["total"]
        if total < 0 and synced:
            total = total if (exch or trades) else 0      # money given back at the shop: the same on the server
        elif total < 0 and (exch or trades) and pay_method in (None, "", "cash"):
            pass        # Dec 2026: an exchange, or his old gold worth more than what he buys: one invoice, the rest back in cash
        elif total < 0 and (exch or trades):
            raise GoldError("الفرق للعميل يرجع له نقداً فقط")
        elif total < 0:
            raise GoldError("الإجمالي لا يمكن أن يكون بالسالب")
        inv_id, ts = new_id(), now()
        number = self._next_invoice_no("sale", commit=False)
        sig = self._sign(number, total, ts)
        self.db.execute("""INSERT INTO invoices (id, number, kind, branch_id, user_id, customer_name, customer_phone, customer_id_note, subtotal, adjust_amount, adjust_reason, deposit, total, signature, status, void_reason, voided_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (inv_id, number, "sale", branch_id, uid, customer_name, customer_phone, None,
                         subtotal, adjust_amount, adjust_reason, deposit, total, sig, "ok",
                         None, None, ts))
        if pay_method:
            self.db.execute("UPDATE invoices SET pay_method=? WHERE id=?", (str(pay_method)[:20], inv_id))
        self._desk(inv_id, number)
        outside = sum(pr["total"] for p, _, pr in lines if p.get("category") == "outside")
        if outside:                                   # the other shop's money: kept apart from this shop's figures
            self.db.execute("UPDATE invoices SET outside=? WHERE id=?", (outside, inv_id))
        if pay_currency in ("SAR", "USD"):          # the currency it was paid in (ticked on the invoice); Yemeni rial when none
            try:                                     # how much of it the customer handed over (the owner works out the rate himself)
                fa = round(float(pay_foreign), 2) if pay_foreign not in (None, "") else None
            except (TypeError, ValueError):
                fa = None
            if fa is not None and not (0 < fa < 1e9):
                raise GoldError("المبلغ المدفوع بالعملة غير صحيح")
            self.db.execute("UPDATE invoices SET pay_currency=?, pay_foreign=? WHERE id=?", (pay_currency, fa, inv_id))
        for x in exch:        # exchanged: the piece he brought back is ours again, on show; he got its weight at today's price
            self.db.execute("INSERT INTO exchanges VALUES (?,?,?,?,?,?,?,?,?)", (new_id(), inv_id, x["old_invoice_id"], x["piece_id"], x["karat"],
                                                                         x["weight"], x["gram_price"], x["line_total"], ts))
            self.db.execute("UPDATE pieces SET status='available', weight=?, updated_at=? WHERE id=?", (x["weight"], ts, x["piece_id"]))
            self.log(uid, "exchange", "piece", x["piece_id"], {"invoice": number, "code": x["code"], "old_invoice": x["old_number"], "credit": x["line_total"]})
        if trades or exch:    # the customer's old gold / exchanged piece, taken against this invoice
            self.db.execute("UPDATE invoices SET trade_in=? WHERE id=?", (trade_total, inv_id))
            for t in trades:
                self.db.execute("INSERT INTO trade_ins VALUES (?,?,?,?,?,?,?,?,?)",
                                (new_id(), inv_id, t["karat"], t["weight"], t["base_gram_price"], t["gram_price"], t["line_total"], t["note"], ts))
                self.db.execute("INSERT INTO scrap_lots VALUES (?,?,?,?,?,?,?)", (new_id(), t["karat"], t["weight"], t["gram_price"], branch_id, inv_id, ts))
                if t["gram_price"] != t["base_gram_price"]:
                    self.log(uid, "price_override", "trade_in", inv_id, {"invoice": number, "base": t["base_gram_price"], "used": t["gram_price"]})
        disc = sum(pr["making_discount"] for _, _, pr in lines)
        if disc:
            self.log(uid, "making_discount", "invoice", inv_id, {"invoice": number, "amount": disc})
        for p, base, price in lines:
            rz = p.get("_resize") or 0
            desc = p.get("title") or p["type"]
            if rz:
                desc += " (%s %s جم)" % ("تطويل" if rz > 0 else "تقصير", ("%.2f" % abs(rz)).rstrip("0").rstrip("."))
            self.db.execute("""INSERT INTO invoice_items (id, invoice_id, piece_id, description, karat, weight,
                               base_gram_price, gram_price, making, line_total, as_scrap, std_making, making_discount, resize, outside)
                               VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)""",
                            (new_id(), inv_id, p["id"], desc, p["karat"], p["weight"], base,
                             price["gram_price"], price["making"], price["total"], price["std_making"],
                             price["making_discount"], rz, 1 if p.get("category") == "outside" else 0))
            self.db.execute("UPDATE pieces SET status='sold', updated_at=? WHERE id=?", (ts, p["id"]))
            if rz:
                self.db.execute("UPDATE pieces SET weight=? WHERE id=?", (p["weight"], p["id"]))
                if not p.get("_sum"):                          # the book writes its own line (book.sale_done)
                    __import__("cuts").sale_line(self, uid, inv_id, p["karat"], rz, p["code"], ts)
                self.log(uid, "resize", "piece", p["id"], {"invoice": number, "code": p["code"], "from": p["_w0"], "to": p["weight"], "grams": rz})
            self.db.execute("UPDATE invoice_items SET origin=? WHERE invoice_id=? AND piece_id=?", (p.get("origin"), inv_id, p["id"]))
            if price["gram_price"] != base and p.get("category") != "outside" and not p.get("_sum"):
                self.log(uid, "price_override", "piece", p["id"],
                         {"invoice": number, "base": base, "used": price["gram_price"]})
        for rn in reserved_numbers:
            self.db.execute("UPDATE reservations SET status='completed', closed_at=?, close_note=? WHERE number=?",
                            (ts, number, rn))
        if adjust_amount:
            self.log(uid, "invoice_adjust", "invoice", inv_id,
                     {"amount": adjust_amount, "reason": adjust_reason})
        self.log(uid, "sale", "invoice", inv_id, {"number": number, "total": total})
        if settle:       # how it is paid (drawer, gift card, debt): saved together with the sale, or a refusal here undoes all of it
            settle({"id": inv_id, "number": number, "total": total, "user_id": uid, "customer_name": customer_name, "customer_phone": customer_phone})
        self.db.commit()
        for c in codes:                          # a website order still waiting for this piece: the counter came first
            sold = self.one("SELECT id FROM pieces WHERE code=?", (c,))
            if sold:
                self._drop_rivals(sold["id"], "sold")
        return self.invoice(number)

    def _desk(self, inv_id, number):
        """Made by a seller at his own drawer (desk.py): the invoice keeps the drawer, and the barcode printed on its paper."""
        if past().get("desk"):
            self.db.execute("UPDATE invoices SET desk=?, scan=? WHERE id=?", (past()["desk"], past().get("scan") or self.scan_of(self.setting("secret"), number), inv_id))

    def exchange_from_invoice(self, scan):
        """The original invoice's barcode scanned for an exchange: its pieces that can still come back (sold on it, not since
        exchanged). Only the barcode works — never a typed number, for anyone."""
        number = self.parse_invoice_scan(scan)
        inv = self.one("SELECT id, number, customer_name, status, kind FROM invoices WHERE number=?", (number,)) if number else None
        if not inv or inv["kind"] != "sale":
            raise GoldError("امسح الباركود الذي تحت رقم الفاتورة الأصلية (كتابة الرقم أو باركود القطعة لا تصلح)")
        if inv["status"] != "ok":
            raise GoldError("الفاتورة %s ملغاة" % inv["number"])
        out = []
        for r in self.q("SELECT p.code FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id WHERE ii.invoice_id=? ORDER BY ii.rowid", (inv["id"],)):
            try:
                x = self.exchange_lookup(r["code"])
            except GoldError:
                continue
            if x.get("old_number") == inv["number"]:
                out.append(x)
        return {"invoice": inv["number"], "customer": inv["customer_name"] or "", "pieces": out, "scan": str(scan or "").strip().upper()}

    def exchange_lookup(self, code, synced=False):
        """A piece the customer bought here and brings back for another: its sold weight × today's selling price of
        the gold, plus the making he paid for it, as it was. None on the server's copy when the piece isn't found there as sold."""
        code = str(code or "").strip().upper()
        p = self.one("SELECT * FROM pieces WHERE code=?", (code,))
        if not p:
            if synced:
                return None
            raise GoldError(f"القطعة {code} غير موجودة")
        if p["status"] != "sold":
            if synced:
                return None
            raise GoldError(f"القطعة {code} غير مباعة (حالتها الآن في المحل)")
        if p.get("category") == "outside":
            if synced:
                return None
            raise GoldError(f"القطعة {code} من محل آخر، لا تُستبدل هنا")
        it = self.one("""SELECT ii.weight, ii.karat, ii.making, i.id inv_id, i.number FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                         WHERE ii.piece_id=? AND i.kind='sale' AND i.status='ok' ORDER BY i.created_at DESC LIMIT 1""", (p["id"],))
        w = round(float(it["weight"] if it else p["weight"]), 3)
        k = int(it["karat"] if it else p["karat"])
        try:
            gp = self.gram_price(k, "sell")
        except GoldError:
            if not synced:
                raise
            gp = 0
        mk = round(float(it["making"] or 0)) if it else 0      # the making he paid for it comes back as it was
        if __import__("book").on(self):                        # 1 Jan 2027: its weight as it is now × today's reference price, nothing else
            w, mk = round(float(p["weight"]), 3), 0
        return {"code": code, "piece_id": p["id"], "title": p.get("title") or p["type"], "karat": k, "weight": w, "gram_price": gp,
                "making": mk, "line_total": round(w * gp) + mk, "old_invoice_id": it["inv_id"] if it else None, "old_number": it["number"] if it else ""}

    def _trade_lines(self, u, trade_in, synced=False):
        """The customer's old gold against the sale: [{karat, weight, gram_price?, note?}] -> checked lines. The price is
        today's buying price unless the owner or a manager gives another (up to today's selling price)."""
        out = []
        for t in (trade_in or [])[:20]:
            try:
                k, w = int(t.get("karat") or 21), round(float(t.get("weight") or 0), 3)
            except (TypeError, ValueError):
                raise GoldError("وزن ذهب العميل غير صحيح")
            if k not in KARATS or not (0 < w <= 5000):
                raise GoldError("وزن أو عيار ذهب العميل غير صحيح")
            try:
                base = self.gram_price(k, "buy")
            except GoldError:
                if not synced:
                    raise
                base = float(t.get("gram_price") or 0)
            gp = t.get("gram_price")
            gp = base if gp in (None, "") else float(gp)
            if not synced:
                if gp <= 0:
                    raise GoldError("سعر جرام ذهب العميل غير صحيح")
                if abs(gp - base) > .5 and u["role"] not in BOSS:
                    raise GoldError("تغيير سعر ذهب العميل لصاحب المحل أو المدير")
                if gp > self.gram_price(k, "sell"):
                    raise GoldError("سعر ذهب العميل لا يزيد عن سعر البيع اليوم")
                self._check_buy_price(gp, base)
            out.append({"karat": k, "weight": w, "base_gram_price": base, "gram_price": round(gp, 2), "line_total": round(w * gp),
                        "note": str(t.get("note") or "")[:80]})
        return out

    BUY_RANGE = 5000        # rials a gram, above or below today's buying price (the owner's rule, Dec 2026; setting "buy_price_range")

    def _check_buy_price(self, gp, base):
        """Used gold is bought near today's buying price, whoever is at the till: an extra zero or a minus never goes through."""
        rng = float(self.setting("buy_price_range", self.BUY_RANGE) or self.BUY_RANGE)
        if not (gp > 0 and abs(gp - base) <= rng + .5):
            raise GoldError(f"سعر الجرام يجب أن يكون بين {max(1, base - rng):,.0f} و {base + rng:,.0f} (سعر الشراء اليوم {base:,.0f}). "
                            "إذا السعر تغيّر، حدّث سعر اليوم أولاً")

    def create_purchase(self, uid, items, customer_name, customer_phone="", customer_id_note=""):
        """Buy used gold. items: [{"type","karat","weight","gram_price", "as_scrap": bool}]"""
        u = self.user(uid)
        if not customer_name.strip():
            raise GoldError("اسم البائع مطلوب في سند الشراء")
        if not items:
            raise GoldError("السند فارغ")
        branch_id = u["branch_id"] or self.branches()[0]["id"]
        inv_id, ts = new_id(), now()
        number = self._next_invoice_no("purchase")
        subtotal, rows = 0, []
        for it in items:
            k, w = int(it["karat"]), float(it["weight"])
            if k not in KARATS or not 0 < w <= 5000:
                raise GoldError("بيانات القطعة غير صحيحة")
            base = self.gram_price(k, "buy")
            gp = float(it.get("gram_price") or base)
            self._check_buy_price(gp, base)
            line = round(w * gp)
            subtotal += line
            rows.append((it, k, w, base, gp, line))
        sig = self._sign(number, subtotal, ts)
        self.db.execute("""INSERT INTO invoices (id, number, kind, branch_id, user_id, customer_name, customer_phone, customer_id_note, subtotal, adjust_amount, adjust_reason, deposit, total, signature, status, void_reason, voided_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (inv_id, number, "purchase", branch_id, uid, customer_name, customer_phone,
                         customer_id_note, subtotal, 0, None, 0, subtotal, sig, "ok", None, None, ts))
        self._desk(inv_id, number)
        for it, k, w, base, gp, line in rows:
            as_scrap = bool(it.get("as_scrap", True))
            self.db.execute("""INSERT INTO invoice_items (id, invoice_id, piece_id, description, karat, weight,
                               base_gram_price, gram_price, making, line_total, as_scrap) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                            (new_id(), inv_id, None, it.get("type") or "كسر", k, w, base, gp, 0, line,
                             1 if as_scrap else 0))
            if it.get("origin") in ORIGINS:
                self.db.execute("UPDATE invoice_items SET origin=? WHERE rowid=last_insert_rowid()", (it["origin"],))
            if as_scrap:
                self.db.execute("INSERT INTO scrap_lots VALUES (?,?,?,?,?,?,?)",
                                (new_id(), k, w, gp, branch_id, inv_id, ts))
            else:
                self.add_piece(uid, it.get("type") or "قطعة مستعملة", k, w, "fixed", 0, branch_id,
                               category="clean_scrap", cost_per_gram=gp, notes=f"من سند {number}", origin=it.get("origin") if it.get("origin") in ORIGINS else "")
            if gp != base:
                self.log(uid, "price_override", "purchase", inv_id, {"base": base, "used": gp})
        self.log(uid, "purchase", "invoice", inv_id, {"number": number, "total": subtotal})
        if not getattr(self, "_hold", False):
            self.db.commit()
        return self.invoice(number)

    def invoice(self, number):
        inv = self.one("""SELECT i.*, b.name AS branch_name, b.address AS branch_address,
                          b.phone AS branch_phone, u.name AS user_name FROM invoices i
                          JOIN branches b ON b.id=i.branch_id JOIN users u ON u.id=i.user_id
                          WHERE i.number=?""", (number,))
        if not inv:
            raise GoldError("الفاتورة غير موجودة")
        inv["items"] = self.q("""SELECT ii.*, p.code FROM invoice_items ii
                                 LEFT JOIN pieces p ON p.id=ii.piece_id WHERE invoice_id=?""", (inv["id"],))
        inv["trade_ins"] = self.q("SELECT karat, weight, gram_price, base_gram_price, line_total, note FROM trade_ins WHERE invoice_id=? ORDER BY rowid", (inv["id"],))
        inv["exchanges"] = self.q("""SELECT p.code, e.karat, e.weight, e.gram_price, e.line_total, o.number old_number FROM exchanges e
                                     JOIN pieces p ON p.id=e.piece_id LEFT JOIN invoices o ON o.id=e.old_invoice_id WHERE e.invoice_id=? ORDER BY e.rowid""", (inv["id"],))
        inv["exchanged_by"] = [r["number"] for r in self.q("""SELECT DISTINCT n.number FROM exchanges e JOIN invoices n ON n.id=e.invoice_id
                                                              WHERE e.old_invoice_id=? AND n.status='ok'""", (inv["id"],))]
        inv["scan"] = self.invoice_scan_code(inv["number"])
        inv["words"] = amount_in_words(inv["total"]) if inv["total"] >= 0 else "يُرد للعميل: " + amount_in_words(-inv["total"])
        codes = [it["code"] for it in inv["items"] if it.get("code")]
        import invoice_link
        key = invoice_link.cert_key(self) if inv["kind"] == "sale" and codes else ""
        if key:                                  # the customer's phone opens the pieces' certificate on the shop's site; signed, so no one can guess another
            cs = ".".join(codes[:12])
            inv["cert"] = self.label_link(cs).replace("/p/", "/c/") + "/" + invoice_link.cert_sig(key, cs)
            inv["qr"] = svg_data_uri(qr_svg(inv["cert"], small=True))
        else:
            qr_text = f"GAM|{inv['number']}|{int(round(inv['total']))}|{inv['created_at']}|{inv['signature']}"
            inv["qr"] = svg_data_uri(qr_svg(qr_text))
        inv["shop"] = self.setting("shop")
        inv["storefront"] = storefront(self)          # what the customer sees: one shop name and its address
        inv["demo"] = self.mode == "demo"
        paid = self.one("""SELECT COALESCE(-SUM(t.amount),0) a, MIN(c.number) n FROM card_tx t JOIN cards c ON c.id=t.card_id
                           WHERE t.invoice=? AND t.kind='spend'""", (number,))
        if paid and paid["a"]:
            inv["card_paid"], inv["card_number"] = paid["a"], paid["n"]       # paid (partly) from a gift card
        dr = self.one("SELECT COALESCE(SUM(amount),0) a, MAX(voucher) v, MAX(due) d FROM debts WHERE invoice=? AND kind='sale'", (number,))
        if dr and dr["a"]:
            inv["debt_rest"], inv["debt_voucher"] = dr["a"], dr["v"]           # sold on credit: this part was left as a debt
            try:                                                               # the days he was given to pay it, as said at the sale
                inv["debt_days"] = (dt.date.fromisoformat(dr["d"]) - dt.date.fromisoformat(inv["created_at"][:10])).days
            except (TypeError, ValueError):
                inv["debt_days"] = 0
        return inv

    def list_invoices(self, kind=None, limit=200, q="", day=""):
        """Invoices, newest first; `q` finds a number (or part of it) or a customer's name/phone, `day` (YYYY-MM-DD or YYYY-MM)."""
        sql = ("SELECT i.number,i.kind,i.total,i.status,i.created_at,i.customer_name,i.customer_phone,b.name AS branch_name,"
               "u.name AS user_name FROM invoices i JOIN branches b ON b.id=i.branch_id "
               "JOIN users u ON u.id=i.user_id")
        where, args = [], []
        if kind:
            where.append("i.kind=?")
            args.append(kind)
        q = str(q or "").strip()[:40]
        if q:
            like = "%" + q.replace("%", "").replace("_", "") + "%"
            where.append("(i.number LIKE ? OR i.customer_name LIKE ? OR i.customer_phone LIKE ?)")
            args += [like, like, like]
        day = str(day or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", day):
            where.append("substr(i.created_at,1,%d)=?" % len(day))
            args.append(day)
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self.q(sql + " ORDER BY i.created_at DESC, i.rowid DESC LIMIT ?", args + [limit])

    def void_invoice(self, uid, number, reason):
        self.require(uid, "owner", "manager")
        if not reason.strip():
            raise GoldError("سبب الإلغاء مطلوب")
        inv = self.invoice(number)
        if inv["status"] == "void":
            raise GoldError("الفاتورة ملغاة مسبقاً")
        import book
        if inv["kind"] != "sale":
            if not book.on(self) or not self.one("SELECT 1 FROM bk WHERE id=?", ("b" + inv["id"],)):
                raise GoldError("إلغاء سندات الشراء غير متاح في هذه النسخة")
            for p in self.q("SELECT id, code, status FROM pieces WHERE notes=?", ("من سند " + number,)):      # a clean piece bought with it leaves the shelf too
                if p["status"] == "sold" and not past().get("late"):
                    raise GoldError(f"القطعة {p['code']} من هذا السند بيعت")
                self.db.execute("UPDATE pieces SET status='inactive', updated_at=? WHERE id=?", (now(), p["id"]))
        for it in inv["items"]:
            if it["piece_id"]:              # another shop's gold goes back to that shop, never onto this shop's shelf
                self.db.execute("UPDATE pieces SET status=CASE WHEN category='outside' OR notes IN ('كسر من المخزون','ذهب تطويل') THEN 'inactive' ELSE 'available' END, updated_at=? WHERE id=?",
                                (now(), it["piece_id"]))
                if it.get("resize"):          # lengthened/shortened for this sale: the piece goes back as it was
                    self.db.execute("UPDATE pieces SET weight=ROUND(weight-?,3) WHERE id=?", (it["resize"], it["piece_id"]))
        for l in self.q("SELECT karat, weight, cost_per_gram, branch_id FROM scrap_lots WHERE invoice_id=? AND weight>0", (inv["id"],)):      # turned round, never removed
            self.db.execute("INSERT INTO scrap_lots VALUES (?,?,?,?,?,?,?)", (new_id(), l["karat"], -l["weight"], l["cost_per_gram"], l["branch_id"], inv["id"], now()))
        for l in self.q("SELECT karat, grams, kind, note FROM cuts WHERE invoice_id=?", (inv["id"],)):
            self.db.execute("INSERT INTO cuts VALUES (?,?,?,?,?,?,?,?)", (new_id(), now(), l["karat"], -l["grams"], "back", inv["id"], uid, l["note"]))
        for x in self.q("SELECT piece_id FROM exchanges WHERE invoice_id=?", (inv["id"],)):
            self.db.execute("UPDATE pieces SET status='sold', updated_at=? WHERE id=? AND status='available'", (now(), x["piece_id"]))
        self.db.execute("UPDATE invoices SET status='void', void_reason=?, voided_by=?, voided_at=? WHERE id=?",
                        (reason, uid, now(), inv["id"]))
        self.log(uid, "invoice_void", "invoice", inv["id"], {"number": number, "reason": reason})
        if book.on(self):
            book.void(self, book.person(self, uid), dict(inv, void_reason=reason))
        self.db.commit()
        import cards
        cards.refund(self, uid, number, "إلغاء الفاتورة " + number)
        import ledger
        ledger.void_invoice_debt(self, uid, number)      # paid from a gift card: the money goes back to it

    # ---- reservations
    def policy_text(self, kind="deposit"):
        r = self.setting("reservation")
        place = "المحل" if storefront(self).get("only", True) else "الفرع"      # one shop in everything the customer reads
        if kind == "full":
            return ("شراء بتحويل كامل قيمة القطعة: يثبت السعر بسعر الذهب وقت التحويل، ولا يُعد الشراء رسمياً إلا بعد "
                    "مراجعة المحاسب لوصول المبلغ كاملاً. صورة الإيصال وحدها لا تكفي للتأكيد. بعد التأكيد تُحفظ القطعة باسمك "
                    f"وتستلمها من {place} بفاتورة رسمية موقعة من الطرفين. لا يوجد شحن. رسوم التحويل على العميل.")
        return (f"الحجز بعربون {r['deposit_pct']}% من قيمة القطعة يحفظها {r['hours']} ساعة من تأكيده ولا يثبّت سعر الذهب؛ "
                f"السعر النهائي بسعر الذهب يوم إتمام البيع ويُخصم منه العربون. لا يُعد الحجز مؤكداً إلا بعد مراجعة المحاسب "
                f"لوصول التحويل. الإلغاء خلال {r['free_cancel_hours']} ساعة من التأكيد يُرد فيه العربون كاملاً. "
                f"عند عدم الحضور أو الإلغاء بعد ذلك يُخصم {r['noshow_deduct_pct']}% من العربون (بحد أدنى {r['noshow_min']} ريال) "
                f"ويُرد الباقي خلال {r['refund_days']} أيام عمل، ورسوم التحويل على العميل. يمكن طلب التمديد. "
                f"الاستلام من {place} فقط بفاتورة موقعة من الطرفين.")

    def request_reservation(self, code, customer_name, customer_phone, accepted, kind="deposit",
                            payer_name="", receipt="", source="web", session="", pickup="", meta=None):
        if kind not in ("deposit", "full"):
            raise GoldError("نوع الطلب غير معروف")
        if not accepted:
            raise GoldError("يجب أن توافق على الشروط قبل التحويل")
        if not customer_name.strip() or len(customer_phone.strip()) < 7:
            raise GoldError("الاسم ورقم الجوال مطلوبان")
        if not payer_name.strip() or not receipt:
            raise GoldError("اكتب اسم المحوِّل وأرفق صورة إيصال التحويل")
        self.expire_reservations()
        p = self.piece(code)
        if p["status"] != "available" or not online_ok(self, p):
            raise GoldError("القطعة غير متاحة حالياً")
        if p["code"] in held_codes(self):
            raise GoldError("يوجد طلب آخر على هذه القطعة قيد المراجعة")
        price = self.piece_price(p)["total"]
        pct = float(self.setting("reservation")["deposit_pct"])
        amount = price if kind == "full" else round(price * pct / 100)
        rid, ts = new_id(), now()
        seq = int(self.setting("res_seq", 0)) + 1
        self.set_setting("res_seq", seq)
        number = f"{'D' if self.mode == 'demo' else ''}{'P' if kind == 'full' else 'R'}{seq:05d}"
        self.db.execute("""INSERT INTO reservations (id, number, piece_id, customer_name, customer_phone, quoted_price,
                           deposit, status, policy_text, accepted_at, created_at, kind, payer_name, receipt, amount,
                           source, session, pickup) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (rid, number, p["id"], customer_name.strip()[:80], customer_phone.strip()[:20], price, amount,
                         "pending", self.policy_text(kind), ts, ts, kind, payer_name.strip()[:80], receipt, amount,
                         source[:10], (session or "")[:40], (pickup or "")[:40]))
        self.log(None, "reservation_request", "reservation", rid, {"number": number, "code": p["code"], "kind": kind})
        self._order_meta(number, meta)
        self.db.commit()
        out = {"number": number, "amount": amount, "price": price, "code": p["code"], "kind": kind}
        if meta:                                # its own card goes out with the receipt (orders.py)
            return out
        import ops
        ops.on_reservation(self, out)
        return out

    def _order_meta(self, number, meta):
        """What orders.py knows about a website order: held or not, the AI's reading, the device."""
        for k, v in (meta or {}).items():
            if k in ("hold", "hold_until", "night", "verdict", "ai", "dev", "ip", "rhash", "ref"):
                self.db.execute(f"UPDATE reservations SET {k}=? WHERE number=? OR grp=?", (v, number, number))

    def check_order(self, codes, kind):
        held = held_codes(self)
        for c in codes:
            p = self.piece(c)
            if p["status"] != "available" or not online_ok(self, p) or p["code"] in held:
                raise GoldError(f"القطعة {c} لم تعد متاحة، أزلها من الطلب وأكمل بالباقي" if len(codes) > 1 else "القطعة غير متاحة حالياً")

    def order_amount(self, codes, kind):
        """What this order's transfer must be, at the price now."""
        pct = float(self.setting("reservation")["deposit_pct"])
        return sum((lambda t: t if kind == "full" else round(t * pct / 100))(self.piece_price(self.piece(c))["total"]) for c in codes)

    def _drop_rivals(self, piece_id, why, keep=()):
        """The piece went to somebody: every other order still waiting for it is cancelled, and its money goes back."""
        rows = [r for r in self.q("SELECT * FROM reservations WHERE piece_id=? AND status='pending'", (piece_id,)) if r["id"] not in keep]
        for r in rows:
            self.db.execute("UPDATE reservations SET status='cancelled', hold=0, closed_at=?, close_note=? WHERE id=?",
                            (now(), "راحت: " + ("بيعت في المحل قبل تأكيد التحويل" if why == "sold" else "تأكد طلب آخر قبله"), r["id"]))
        if rows:
            self.db.commit()
            import orders
            for r in rows:
                try:
                    orders.lost(self, r, why)
                except Exception as e:
                    print("order lost:", e, flush=True)

    def request_group(self, codes, customer_name, customer_phone, accepted, kind="deposit",
                      payer_name="", receipt="", source="web", session="", pickup="", meta=None):
        """Several pieces (the customer's picks or a bride set) bought or reserved with ONE transfer and one order number.
        Each piece gets its own row (number-1, number-2…) tied by grp = the order number; confirming one confirms all."""
        codes = list(dict.fromkeys(str(c).strip().upper() for c in codes if str(c).strip()))[:20]
        if not codes:
            raise GoldError("لا توجد قطع في الطلب")
        if len(codes) == 1:
            return self.request_reservation(codes[0], customer_name, customer_phone, accepted, kind, payer_name, receipt,
                                            source, session, pickup, meta)
        if kind not in ("deposit", "full"):
            raise GoldError("نوع الطلب غير معروف")
        if not accepted:
            raise GoldError("يجب أن توافق على الشروط قبل التحويل")
        if not customer_name.strip() or len(customer_phone.strip()) < 7:
            raise GoldError("الاسم ورقم الجوال مطلوبان")
        if not payer_name.strip() or not receipt:
            raise GoldError("اكتب اسم المحوِّل وأرفق صورة إيصال التحويل")
        self.expire_reservations()
        held = held_codes(self)
        ps = []
        for c in codes:
            p = self.piece(c)
            if p["status"] != "available" or not online_ok(self, p) or c in held:
                raise GoldError(f"القطعة {c} لم تعد متاحة، أزلها من الطلب وأكمل بالباقي")
            ps.append(p)
        pct = float(self.setting("reservation")["deposit_pct"])
        seq = int(self.setting("res_seq", 0)) + 1
        self.set_setting("res_seq", seq)
        base = f"{'D' if self.mode == 'demo' else ''}{'P' if kind == 'full' else 'R'}{seq:05d}"
        ts, total, tprice = now(), 0, 0
        for i, p in enumerate(ps, 1):
            price = self.piece_price(p)["total"]
            amount = price if kind == "full" else round(price * pct / 100)
            total += amount; tprice += price
            self.db.execute("""INSERT INTO reservations (id, number, piece_id, customer_name, customer_phone, quoted_price,
                               deposit, status, policy_text, accepted_at, created_at, kind, payer_name, receipt, amount,
                               source, session, pickup, grp) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (new_id(), f"{base}-{i}", p["id"], customer_name.strip()[:80], customer_phone.strip()[:20], price, amount,
                             "pending", self.policy_text(kind), ts, ts, kind, payer_name.strip()[:80], receipt, amount,
                             source[:10], (session or "")[:40], (pickup or "")[:40], base))
        self.log(None, "reservation_request", "reservation", None, {"number": base, "codes": codes, "kind": kind})
        self._order_meta(base, meta)
        self.db.commit()
        out = {"number": base, "amount": total, "price": tprice, "code": "، ".join(codes), "codes": codes, "kind": kind}
        if meta:
            return out
        import ops
        ops.on_reservation(self, out)
        return out

    def _group_rows(self, number):
        """The reservation rows behind an order number: a single row, or every piece of a group order."""
        r = self.one("SELECT * FROM reservations WHERE number=?", (number,))
        g = (r or {}).get("grp") if r else None
        g = g or (number if not r else None)
        if g:
            rows = self.q("SELECT * FROM reservations WHERE grp=? ORDER BY number", (g,))
            if rows:
                return rows
        return [r] if r else []

    def confirm_reservation(self, uid, number):
        rows = self._group_rows(number)
        if len(rows) > 1:                       # one transfer for the whole order: confirm every piece
            for r in rows:
                if r["status"] == "pending":
                    self._confirm_one(uid, r["number"])
            return
        return self._confirm_one(uid, number)

    def _confirm_one(self, uid, number):
        self.require(uid, "owner", "accountant")
        self.expire_reservations()
        r = self.one("SELECT * FROM reservations WHERE number=?", (number,))
        if not r or r["status"] != "pending":
            raise GoldError("الحجز غير موجود أو ليس بانتظار التأكيد")
        p = self.one("SELECT * FROM pieces WHERE id=?", (r["piece_id"],))
        if p["status"] != "available":
            raise GoldError("القطعة لم تعد متاحة؛ يجب رد العربون للعميل")
        ts = dt.datetime.now().replace(microsecond=0)
        exp = ts + dt.timedelta(hours=float(self.setting("reservation")["hours"]))
        if r["kind"] == "full":
            exp = None
        self.db.execute("UPDATE reservations SET status='active', confirmed_at=?, confirmed_by=?, expires_at=? WHERE id=?",
                        (ts.isoformat(sep=" "), uid, exp.isoformat(sep=" ") if exp else None, r["id"]))
        self.db.execute("UPDATE pieces SET status='reserved', updated_at=? WHERE id=?", (now(), p["id"]))
        self.log(uid, "reservation_confirm", "reservation", r["id"], {"number": number, "kind": r["kind"]})
        self.db.commit()
        self._drop_rivals(p["id"], "taken", (r["id"],))

    def close_reservation(self, uid, number, status, note=""):
        rows = self._group_rows(number)
        if len(rows) > 1:
            for r in rows:
                if r["status"] in ("pending", "active"):
                    self._close_one(uid, r["number"], status, note)
            return
        return self._close_one(uid, number, status, note)

    def _close_one(self, uid, number, status, note=""):
        self.require(uid, "owner", "manager", "accountant")
        if status not in ("cancelled", "extended"):
            raise GoldError("إجراء غير معروف")
        r = self.one("SELECT * FROM reservations WHERE number=?", (number,))
        if not r or r["status"] not in ("pending", "active"):
            raise GoldError("الحجز غير قابل للتعديل")
        if status == "extended":
            if r["status"] != "active" or r["kind"] == "full":
                raise GoldError("التمديد لحجوزات العربون المؤكدة فقط")
            exp = dt.datetime.fromisoformat(r["expires_at"]) + dt.timedelta(
                hours=float(self.setting("reservation")["hours"]))
            self.db.execute("UPDATE reservations SET expires_at=? WHERE id=?", (exp.isoformat(sep=" "), r["id"]))
        else:
            self.db.execute("UPDATE reservations SET status='cancelled', closed_at=?, close_note=? WHERE id=?",
                            (now(), note, r["id"]))
            if r["status"] == "active":
                self.db.execute("UPDATE pieces SET status='available', updated_at=? WHERE id=? AND status='reserved'",
                                (now(), r["piece_id"]))
        self.log(uid, "reservation_" + status, "reservation", r["id"], {"number": number, "note": note})
        self.db.commit()

    def expire_reservations(self):
        ts = now()
        for r in self.q("SELECT * FROM reservations WHERE status='active' AND expires_at IS NOT NULL AND expires_at<?", (ts,)):
            self.db.execute("UPDATE reservations SET status='expired', closed_at=? WHERE id=?", (ts, r["id"]))
            self.db.execute("UPDATE pieces SET status='available', updated_at=? WHERE id=? AND status='reserved'",
                            (ts, r["piece_id"]))
            self.log(None, "reservation_expired", "reservation", r["id"], {"number": r["number"]})
        self.db.commit()

    def list_reservations(self):
        self.expire_reservations()
        return self.q("""SELECT r.*, p.code, p.type, p.weight, p.karat, b.name AS branch_name FROM reservations r
                         JOIN pieces p ON p.id=r.piece_id JOIN branches b ON b.id=p.branch_id
                         ORDER BY r.created_at DESC LIMIT 200""")

    def reservation_for_piece(self, piece_id):
        return self.one("SELECT * FROM reservations WHERE piece_id=? AND status='active'", (piece_id,))

    # ---- labels
    def label_link(self, code):
        """What the label's QR holds: the piece's page on the shop's fixed address, short so a phone reads it
        through the display glass. The shop program's reader takes the code out of it."""
        base = (self.setting("label_base", "") or "").strip().rstrip("/")
        if not base:
            pu = (self.setting("public_url", "") or "").strip().rstrip("/")
            base = pu if pu.startswith("https://") and "trycloudflare" not in pu else SITE_DEFAULT
        # small letters: some phones' scanners do not take «HTTPS://...» in capitals as a link (Dec 2026)
        return base.replace("https://www.", "https://").lower() + "/p/" + code.upper()

    def set_origin(self, uid, code, origin):
        """The word beside the QR, chosen wrong the first time (twins and all)."""
        self.user(uid)
        p = self.piece(code)
        if origin and origin not in ORIGINS:
            raise GoldError("المصدر غير معروف")
        self.db.execute("UPDATE pieces SET origin=?, updated_at=? WHERE id=? OR (twin IS NOT NULL AND twin=?)", (origin or None, now(), p["id"], p.get("twin") or "-"))
        self.log(uid, "piece_origin", "piece", p["id"], {"code": p["code"], "origin": origin})
        self.db.commit()
        return self.label(code)

    def label(self, code):
        p = self.piece(code)
        link = self.label_link(p["code"])
        return {"code": p["code"], "type": p["type"], "karat": p["karat"], "weight": p["weight"],
                "making_mode": p["making_mode"], "making_value": p["making_value"], "link": link, "origin": "" if p.get("origin") == ORIGINS[2] else p.get("origin") or "",
                "barcode": svg_data_uri(barcode_svg(p["code"])), "qr": svg_data_uri(qr_svg(link, small=True))}

    # ---- reports
    def dashboard(self):
        today = dt.date.today().isoformat()
        sales = self.one(f"""SELECT {OWN_N} n, COALESCE(SUM({OWN_TOTAL}),0) amount FROM invoices
                            WHERE kind='sale' AND status='ok' AND created_at>=?""", (today,))
        grams = self.one(f"""SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii
                            JOIN invoices i ON i.id=ii.invoice_id
                            WHERE i.kind='sale' AND i.status='ok' AND {OWN_ITEM} AND i.created_at>=?""", (today,))
        bought = self.one("""SELECT COALESCE(SUM(ii.weight),0) g, COALESCE(SUM(ii.line_total),0) amount
                             FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                             WHERE i.kind='purchase' AND i.created_at>=?""", (today,))
        stock = self.q("""SELECT karat, COUNT(*) n, ROUND(SUM(weight),2) g FROM pieces
                          WHERE status='available' AND am IS NULL GROUP BY karat ORDER BY karat""")
        by_branch = self.q("""SELECT b.name, COUNT(i.id) n, COALESCE(SUM(i.total - i.outside),0) amount
                              FROM branches b LEFT JOIN invoices i ON i.branch_id=b.id AND i.kind='sale'
                              AND i.status='ok' AND i.created_at>=? GROUP BY b.id ORDER BY b.rowid""", (today,))
        import book
        scrap = [{"karat": int(k[1:]), "g": round(v, 2)} for k, v in sorted(book.units(self, "scrap").items())] if book.on(self) else \
            self.q("SELECT karat, ROUND(SUM(weight),2) g FROM scrap_lots GROUP BY karat ORDER BY karat")
        return {"sales": sales, "grams_sold": grams["g"], "bought": bought, "stock": stock,
                "by_branch": by_branch, "scrap": scrap}

    WATCH = ("invoice_void", "invoice_adjust", "making_discount", "price_override", "exchange", "piece_status", "piece_transfer", "card_adjust", "card_blocked", "user_create",
             "user_update", "user_delete", "settings_change", "till_removed")

    def audit_log(self, limit=300, only=""):
        """only="watch": what an owner looks for (cancellations, discounts, changed prices...), however long ago the sales pushed it down."""
        w = "WHERE a.action IN (%s)" % ",".join("?" * len(self.WATCH)) if only == "watch" else ""
        return self.q("""SELECT a.*, u.name AS user_name FROM audit a LEFT JOIN users u ON u.id=a.user_id
                         %s ORDER BY a.id DESC LIMIT ?""" % w, (self.WATCH if w else ()) + (limit,))

    # ---- backup
    def backup(self, dest_dir=None):
        dest_dir = dest_dir or os.path.join(self.base_dir, "backups")
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, f"{self.mode}-{dt.datetime.now():%Y%m%d-%H%M%S}.db")
        if past().get("u"):
            self.db.commit()                       # a copy can't be made in the middle of a save
        bk = sqlite3.connect(dest)
        self.db.backup(bk)
        bk.close()
        return dest

    def daily_backup_if_needed(self):
        last = self.setting("last_backup_date")
        today = dt.date.today().isoformat()
        if last != today:
            path = self.backup()
            self.set_setting("last_backup_date", today)
            return path
        return None

    def close(self):
        self.db.close()


def reset_demo(base_dir=BASE_DIR):
    """Delete and re-seed the demo database only. Never touches live.db."""
    path = os.path.join(base_dir, "demo.db")
    live = os.path.join(base_dir, "live.db")
    assert os.path.abspath(path) != os.path.abspath(live)
    if os.path.exists(path):
        os.remove(path)
    return Store("demo", base_dir)


PHOTO_ROLES = ("card", "macro", "orig")


def piece_roles(p):
    """{"card", "macro", "orig"} for a piece row/dict. Older pieces have only a photos list: its first photo is the original."""
    try:
        m = json.loads((p["media"] if "media" in p.keys() else None) or "{}") if hasattr(p, "keys") else {}
    except Exception:
        m = {}
    if not any(m.get(k) for k in PHOTO_ROLES):
        try:
            ph = json.loads(p["photos"] or "[]")
        except Exception:
            ph = []
        m = {"card": None, "macro": None, "orig": ph[0] if ph else None}
    return {k: m.get(k) for k in PHOTO_ROLES}


STOREFRONT_NAME = "جمال المشرقي للذهب والمجوهرات"


def storefront(s):
    """The one shop the customer hears about (agent, channel, invoices): the shop name and the address next to
    Jarraan's main gate. Every shop's stock still shows; the branches stay in the system for later expansion.
    Settings may override: setting "storefront" = {"name", "address"}."""
    st = dict(s.setting("storefront", {}) or {})
    if not st.get("branch_id") or not st.get("address"):
        rows = s.q("SELECT id, address FROM branches")
        gate = next((b for b in rows if "البوابة" in (b["address"] or "")), rows[0] if rows else None)
        st.setdefault("branch_id", gate["id"] if gate else None)
        if not st.get("address"):
            st["address"] = (gate["address"] if gate else "") or ""
            if st["address"] and "إب" not in st["address"]:
                st["address"] += "، إب"
    st.setdefault("name", STOREFRONT_NAME)
    st.setdefault("only", True)          # only this shop's pieces are shown to customers (off = every shop)
    return st


def online_branch(s):
    """The one shop whose pieces customers see, or None when every shop's pieces show."""
    st = storefront(s)
    return st.get("branch_id") if st.get("only", True) else None


# features the shop can switch on/off (from the Telegram «⚙️ التحكم ← 🧩 الميزات»). Everything is on unless switched off.
FEATURES = [("buy", "شراء الذهب (الكسر)"), ("weight", "البيع بالوزن"), ("debts", "البيع بالدين والسندات"),
            ("cards", "بطاقات VIP والهدايا"), ("res", "الحجوزات"), ("cust", "العملاء"), ("sup", "الموردون"),
            ("shifts", "الورديات"), ("count", "الجرد"), ("dash", "التقارير"), ("labels", "طباعة الملصقات"),
            ("ai", "المساعد داخل البرنامج"), ("report", "تقرير آخر اليوم على تليجرام"),
            ("contact_site", "زر الموقع في صفحة التواصل (رمز الفاتورة)")]


def site_open(s):
    """Is the whole store shown to customers? Until its official launch (closed unless the owner opened it from Telegram) they see only the piece they scan."""
    return bool(s.setting("site_open", False))


def features(s):
    off = s.setting("features_off", []) or []
    return {k: k not in off for k, _ in FEATURES}


def set_feature(s, key, on):
    if key not in dict(FEATURES):
        raise GoldError("ميزة غير معروفة")
    off = set(s.setting("features_off", []) or [])
    (off.discard if on else off.add)(key)
    s.set_setting("features_off", sorted(off))
    s.db.commit()
    return features(s)


def held_codes(s):
    """Pieces held by a website order (confirmed, or a night order until the morning): customers see them as «محجوزة»."""
    return {r["code"] for r in s.q("""SELECT p.code FROM reservations r JOIN pieces p ON p.id=r.piece_id
                                       WHERE r.status='active' OR (r.status='pending' AND r.hold=1)""")}


def hold_info(s):
    """{code: order details} for the branch programs, so the cashier sees who it is held for and the deposit is deducted."""
    out = {}
    for r in s.q("""SELECT r.number, r.grp, r.status, r.kind, r.customer_name, r.customer_phone, r.deposit, r.quoted_price, p.code
                    FROM reservations r JOIN pieces p ON p.id=r.piece_id WHERE r.status='active' OR (r.status='pending' AND r.hold=1)"""):
        out[r["code"]] = {"number": r["number"], "order": r["grp"] or r["number"], "status": r["status"], "kind": r["kind"],
                          "name": r["customer_name"], "phone": r["customer_phone"], "deposit": r["deposit"], "quoted_price": r["quoted_price"]}
    return out


def one_shop_home(s):
    """Once: while only one shop is on show, every piece belongs to it (pieces entered under the other branch keys were hidden
    from the website)."""
    b = online_branch(s)
    if not b or s.setting("one_shop_home_v1"):
        return 0
    n = s.db.execute("UPDATE pieces SET branch_id=? WHERE branch_id!=?", (b, b)).rowcount
    s.set_setting("one_shop_home_v1", 1)
    s.db.commit()
    return n


def online_ok(s, p, bid=False):
    """May customers see this piece (website, assistant, channel)? bid: pass online_branch(s) when checking many."""
    b = online_branch(s) if bid is False else bid
    return bool(p["show_online"]) and (not b or p["branch_id"] == b)


def showcase_state(p):
    """{"new": bool, "new_until", "featured": bool, "featured_until"} as of today."""
    today = dt.date.today().isoformat()
    g = lambda k: (p[k] if k in p.keys() else None)
    nu, fu = g("new_until"), g("featured_until")
    return {"new": bool(nu and nu >= today), "new_until": nu,
            "featured": bool(g("featured")) and (not fu or fu >= today), "featured_until": fu}


def card_photo(p):
    r = piece_roles(p)
    return r["card"] or r["orig"] or r["macro"]


def original_photo(p):
    r = piece_roles(p)
    return r["orig"] or r["card"]


def demo_staff():
    """The sample manager/seller/accountant exist only for the automatic tests (they log in as each role).
    A test script turns this on for itself and for the servers it starts."""
    if os.environ.get("GAMAL_DEMO_STAFF") == "1":
        return True
    if "tests" in os.path.normpath(os.path.abspath(sys.argv[0] if sys.argv and sys.argv[0] else "")).split(os.sep):
        os.environ["GAMAL_DEMO_STAFF"] = "1"
        return True
    return False


def seed_demo(s):
    s._quiet = True
    try:
        _seed_demo(s)
    finally:
        s._quiet = False


def _seed_demo_pieces(s, owner, ids, coded=False):
    # demo pieces use the shop's real photos (assets/demo), copied into the demo media folder
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "demo")
    dst = os.path.join(s.base_dir, "media", s.mode)
    os.makedirs(dst, exist_ok=True)
    demo = [  # (photo, title, type, weight, making/gram, style, occasion, branch, description)
        ("set", "طقم عروس متكامل بالورد", "طقم", 148.6, 3000, "فخم", "عرس", 0,
         "طقم كامل: عقد بشراشيب، حلق، كف بخواتم، وحزام مدوّر."),
        ("bib", "عقد صدر شبك", "عقد", 96.4, 3000, "فخم", "عرس", 0, "عقد صدر عريض بتصميم الشبك والمعيّنات."),
        ("crescent", "طقم الهلال بالشراشيب", "طقم", 55.6, 3000, "كلاسيكي", "عرس", 1,
         "عقد بتعليقة هلال مزدوج وشراشيب، مع حلق."),
        ("chains", "طقم سلاسل بالمستطيل", "طقم", 38.5, 3000, "كلاسيكي", "خطوبة", 0,
         "عقد طويل بتعليقة مستطيلة متدرجة، مع حلق."),
        ("velvet", "عقد مجدول بالقطرات", "عقد", 58.2, 3000, "كلاسيكي", "عرس", 1,
         "عقد مجدول بثلاث قطرات مخرّمة، مع حلق."),
        ("collar", "كردان كرات مع أسورة", "عقد", 74.0, 3000, "فخم", "عرس", 2, "كردان عريض من الكرات المنقوشة مع أسورة."),
        ("flower", "طقم الوردة الطويل مع الحزام", "طقم", 120.0, 3000, "فخم", "عرس", 2,
         "عقد طويل بوردة وشراشيب، حزام بطبقات، وحلق."),
    ]
    shop = online_branch(s)                     # one shop on show: every demo piece belongs to it, so the website shows them all
    for n_, (photo, title, typ, w, mk, style, occ, b, desc) in enumerate(demo, 1):
        photos = []
        if os.path.exists(os.path.join(src, photo + ".jpg")):
            shutil.copyfile(os.path.join(src, photo + ".jpg"), os.path.join(dst, "demo_" + photo + ".jpg"))
            photos = ["demo_" + photo + ".jpg"]
        s.add_piece(owner, typ, 21, w, "gram", mk, shop if shop in ids else ids[b], title=title, photos=photos, style=style, occasion=occ,
                    description=desc, code=(f"D{n_:06d}" if coded else None))


def _seed_demo(s):
    branches = [("الفرع الأول", "مركز جرعان — المحل رقم 6", "", ""),
                ("الفرع الثاني", "بجوار البوابة الرئيسية لمركز جرعان", "", ""),
                ("الفرع الثالث", "السبل — داخل ون مول", "", "")]
    ids = []
    for name, addr, phone, mp in branches:
        bid = new_id()
        s.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (bid, name, addr, phone, mp))
        ids.append(bid)
    s.db.commit()
    owner = s.create_user("owner", "صاحب المحل (تجريبي)", "owner", "123456", demo=True)
    if demo_staff():                       # the owner's demo has only his own account; the others are for the tests
        s.create_user("manager", "المدير (تجريبي)", "manager", "123456", ids[0], by=owner, demo=True)
        s.create_user("seller", "بائع (تجريبي)", "seller", "123456", ids[0], by=owner, demo=True)
        s.create_user("accountant", "المحاسب (تجريبي)", "accountant", "123456", None, by=owner, demo=True)
    s.set_prices(owner, 51500, 49500, usd_rate=535, sar_rate=140)
    s.set_prices(owner, 52000, 50000, usd_rate=535, sar_rate=140)
    s.set_setting("links", {"tiktok": "https://www.tiktok.com/@almashraqi.gold8", "facebook": "https://www.facebook.com/share/1JkbaD2t5t/", "instagram": "https://www.instagram.com/almashreqi_gold", "whatsapp": "+967770088801", "wa_channel": "https://whatsapp.com/channel/0029VaU5e8tDJ6GwKXTWsl1O", "gmaps": "https://g.page/r/CcUpgJJuy5v3EAE/review", "telegram": "https://t.me/almashrqigold"})
    s.set_setting("payments", [{"name": "بنك الكريمي", "holder": "جمال المشرقي للذهب والمجوهرات", "account": "0000 0000 0000"}, {"name": "النجم للحوالات", "holder": "جمال المشرقي للذهب والمجوهرات", "account": "000000000"}, {"name": "محفظة جيب", "holder": "جمال المشرقي", "account": "770 000 000"}, {"name": "محفظة ون كاش", "holder": "جمال المشرقي", "account": "770 000 000"}])
    _seed_demo_pieces(s, owner, ids)
    s.add_piece(owner, "أسورة مستعملة نظيفة", 21, 9.6, "fixed", 0, ids[0], category="clean_scrap",
                cost_per_gram=49500, notes="كسر نظيف (تجريبي)", show_online=False)
    s.create_purchase(owner, [{"type": "كسر", "karat": 21, "weight": 6.2, "as_scrap": True}],
                      "بائع تجريبي", "770000098", "بطاقة شخصية")
    s.db.commit()


def reset_demo_items(s):
    """Demo mode only: put the demo pieces back as they were at the start (same codes D000001…), wiping demo sales and
    reservations. Users, prices, settings and the website link stay."""
    if s.mode != "demo":
        raise GoldError("هذا الخيار للأغراض التجريبية في وضع التجربة فقط")
    owner = s.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")
    ids = [b["id"] for b in s.q("SELECT id FROM branches ORDER BY rowid")]
    if not owner or not ids:
        raise GoldError("لا يوجد مالك أو فرع")
    ids = (ids * 3)[:3] if s.setting("multi_branch") else [s.main_branch_id()] * 3
    for t in ("reservations", "invoice_items", "invoices", "scrap_lots", "pieces", "bl", "bk"):      # practice starts over: the new book too, asleep again
        try:
            s.db.execute(f"DELETE FROM {t}")
        except Exception:
            pass
    for k in ("piece_seq", "invoice_seq", "res_seq", "book_up", "book_dn"):
        s.set_setting(k, 0)
    s.set_setting("book_on", None)
    s._quiet = True
    try:
        _seed_demo_pieces(s, owner["id"], ids, coded=True)
        s.add_piece(owner["id"], "أسورة مستعملة نظيفة", 21, 9.6, "fixed", 0, ids[0], category="clean_scrap",
                    cost_per_gram=49500, notes="كسر نظيف (تجريبي)", show_online=False, code="D000008")
    finally:
        s._quiet = False
    s.set_setting("piece_interest", {})
    s.db.commit()
    return True


def clean_old_demo(s):
    """Demo databases made by the very first versions hold invented pieces (men's rings, a gold pound, no photos, no names).
    Once: drop the untitled, never-sold ones and put the current demo pieces (real photos, set/necklace only) in their place."""
    if s.mode != "demo" or s.setting("demo_clean_v1"):
        return 0
    n = 0
    try:
        old = s.q("""SELECT id FROM pieces WHERE COALESCE(title,'')='' AND COALESCE(category,'')!='clean_scrap'
                     AND id NOT IN (SELECT piece_id FROM invoice_items WHERE piece_id IS NOT NULL)
                     AND id NOT IN (SELECT piece_id FROM reservations)""")
        for r in old:
            s.db.execute("DELETE FROM pieces WHERE id=?", (r["id"],))
            n += 1
        have = s.one("SELECT 1 FROM pieces WHERE title='طقم عروس متكامل بالورد'")
        if n and not have:
            owner = s.one("SELECT id FROM users WHERE role='owner' ORDER BY rowid LIMIT 1")
            ids = [b["id"] for b in s.q("SELECT id FROM branches ORDER BY rowid")]
            if owner and ids:
                ids = (ids + ids * 3)[:3] if len(ids) < 3 else ids
                s._quiet = True
                try:
                    _seed_demo_pieces(s, owner["id"], ids)
                finally:
                    s._quiet = False
        s.db.commit()
        s.set_setting("demo_clean_v1", 1)
    except Exception as e:
        print("clean_old_demo:", e, flush=True)
    return n


def refresh_demo_photos(s):
    """Demo mode: when better shop photos ship with an update, swap them in (same file names)."""
    if s.mode != "demo":
        return 0
    clean_old_demo(s)
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "demo")
    dst = os.path.join(s.base_dir, "media", s.mode)
    n = 0
    if not os.path.isdir(src) or not os.path.isdir(dst):
        return 0
    for f in os.listdir(src):
        if not f.endswith(".jpg"):
            continue
        a, b = os.path.join(src, f), os.path.join(dst, "demo_" + f)
        if os.path.exists(b) and os.path.getsize(a) != os.path.getsize(b):
            shutil.copyfile(a, b)
            n += 1
    try:
        from taste import seed_demo_traits
        seed_demo_traits(s)
    except Exception:
        pass
    return n


def mark_sold_elsewhere(s, code, where="الموقع"):
    """Server says this piece is no longer available: close it here too, so this branch can never sell it."""
    p = s.one("SELECT id, status FROM pieces WHERE code=?", (code,))
    if not p or p["status"] not in ("available", "reserved"):
        return False
    s.db.execute("UPDATE pieces SET status='sold', updated_at=? WHERE id=?", (now(), p["id"]))
    s.log(None, "sold_elsewhere", "piece", p["id"], {"code": code, "where": where})
    return True
