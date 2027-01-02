# -*- coding: utf-8 -*-
"""«الكاشير عبر الإنترنت» (30 Dec 2026): five sellers, each at his own device and his own cash drawer.

The sellers work in the browser at <the shop's address>/cashier, straight on the site's book: one place where a piece is sold once, whoever
is quicker. The shop's laptops may be off. Everything a seller does is kept as one line of a list (desk_ev); the laptops take the lines
they don't have yet with their ordinary round to the site, and carry them out in the shop's book as they happened: the same time, prices,
numbers and ids (core.past, like till_off.py). So the site is the only writer of the sellers' drawers, and the shop's book has them all.

  the site       login / wait for the owner's word (first time on a device) / act (one press) / pos (what the laptops ask for) / round_
  the laptops    round_body / apply (the lines that came down) / day_check, day_lines (closing the day)

A seller never sees what should be in his drawer, how it came out, or anybody else's. Off until the owner turns it on (setting desks_on)."""
import datetime as dt
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import time

import core
from core import GoldError

MOST = 7                    # drawers open at the same time: five sellers, the owner, the accountant
SAY = 400                   # names said into the microphone in a day, the whole shop (each costs a little)
SESSION, IDLE = 16 * 3600, 3 * 3600
CODE_TTL = 1800             # the 4 digits on a new device
TZ = 3                      # the shop's clock (Aden): the site's server may be on another
BATCH, BYTES = 60, 160_000  # lines in one answer: the shop's line cuts long ones
CFG = ("min_making_gram", "credit_limit", "buy_price_range", "min_scrap_margin")      # the shop's rules a sale here must follow
OFF = "الكاشير عبر الإنترنت غير مفعّل. تواصل مع المالك"
STOPPED = "بدأ الجرد. البيع والشراء موقوفين، سلّم درجك"
NET = "هذا يحتاج الإنترنت، لأن أدراج البائعين على الموقع. تأكد من الإنترنت وحاول مرة أخرى"

SCHEMA = """
CREATE TABLE IF NOT EXISTS desk_moves (id TEXT PRIMARY KEY, ts TEXT NOT NULL, src TEXT, dst TEXT, amount REAL NOT NULL, note TEXT,
  by_name TEXT, state TEXT NOT NULL, done_ts TEXT, done_by TEXT);
CREATE TABLE IF NOT EXISTS desk_ev (seq INTEGER PRIMARY KEY AUTOINCREMENT, u TEXT UNIQUE NOT NULL, uid TEXT, st TEXT NOT NULL, kind TEXT NOT NULL,
  ts TEXT NOT NULL, d TEXT, res TEXT);
CREATE TABLE IF NOT EXISTS desk_users (id TEXT PRIMARY KEY, username TEXT NOT NULL, name TEXT NOT NULL, salt TEXT, pw_hash TEXT, active INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS desk_dev (id TEXT PRIMARY KEY, h TEXT NOT NULL, name TEXT, code TEXT, uid TEXT, st TEXT NOT NULL, asked REAL, by_name TEXT, at TEXT, seen REAL);
CREATE TABLE IF NOT EXISTS desk_cnt (n INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT NOT NULL, code TEXT NOT NULL, ts TEXT, who TEXT, phone INTEGER NOT NULL, UNIQUE (cid, code));
CREATE TABLE IF NOT EXISTS desk_tal (n INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT NOT NULL, id TEXT NOT NULL, d TEXT NOT NULL, phone INTEGER NOT NULL, UNIQUE (cid, id));
CREATE TABLE IF NOT EXISTS desk_sess (uid TEXT PRIMARY KEY, h TEXT NOT NULL, dev TEXT, at REAL, seen REAL);
"""


class Out(GoldError):
    """Not signed in any more (the page goes back to the sign-in form)."""


def ensure(s):
    s.db.executescript(SCHEMA)
    have = {r[1] for r in s.db.execute("PRAGMA table_info(shifts)")}
    for c in ("desk", "ok_at", "ok_by"):                  # desk: the seller whose own drawer this is (None: the shop's); ok_at: the owner approved it
        if c not in have:
            s.db.execute("ALTER TABLE shifts ADD COLUMN %s TEXT" % c)
    if "role" not in {r[1] for r in s.db.execute("PRAGMA table_info(desk_users)")}:
        s.db.execute("ALTER TABLE desk_users ADD COLUMN role TEXT NOT NULL DEFAULT 'seller'")
    s.db.execute(__import__("desk_print").SCHEMA)
    if not any(c["name"] == "who" for c in s.q("PRAGMA table_info(desk_job)")):
        s.db.execute("ALTER TABLE desk_job ADD COLUMN who TEXT")
    if "seq" not in {r[1] for r in s.db.execute("PRAGMA table_info(debts)")}:
        s.db.execute("ALTER TABLE debts ADD COLUMN seq INTEGER")
    s.db.execute("CREATE INDEX IF NOT EXISTS ix_inv_desk ON invoices(desk)")
    s.db.execute("CREATE INDEX IF NOT EXISTS ix_desk_st ON desk_ev(st)")
    s.db.commit()


def on(s):
    return bool(s.setting("desks_on", False))


def _h(x):
    return hashlib.sha256(str(x).encode()).hexdigest()


def _num(v, name="المبلغ", low=0.0, high=1e11):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise GoldError(name + " غير صحيح")
    if not math.isfinite(x) or not low <= x <= high:
        raise GoldError(name + " غير صحيح")
    return round(x, 2)


def _txt(v, n):
    return " ".join(str(v or "").split())[:n]


def _money(x):
    return "{:,.0f}".format(x)


# ================================================================ on the site
def _now(s, strict=False):
    """The shop's clock, never backwards. strict: later than everything before it (a drawer closed or a sale voided has a clear before and after)."""
    t = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=TZ)).replace(tzinfo=None, microsecond=0)
    last = s.setting("desk_last")
    if last:
        last = dt.datetime.fromisoformat(last)
        t = max(t, last + dt.timedelta(seconds=1 if strict else 0))
    t = t.isoformat(sep=" ")
    s.set_setting("desk_last", t, False)
    return t


def _ep(s):
    e = s.setting("desk_ep_site")
    if not e:
        e = secrets.token_hex(6)
        s.set_setting("desk_ep_site", e)
    return e


def _uid(uid):
    return "desk-" + str(uid)


def _tell(s, title, body=""):
    import ops
    ops.notify(s, "shift", title, body)


def _next(s, kind):
    """The sellers' own series of numbers: K never appears on the laptops' papers."""
    c = dict(s.setting("desk_no", {}) or {})
    c[kind] = int(c.get(kind) or 0) + 1
    s.set_setting("desk_no", c, False)
    if kind in ("S", "P"):
        return "%sK%s%06d" % ("D" if s.mode == "demo" else "", kind, c[kind])
    return "%s-8%06d" % (kind, c[kind])


# ---------------------------------------------------------------- who is at the device
def _ua(ua):
    ua = str(ua or "")
    for k, n in (("iPhone", "آيفون"), ("iPad", "آيباد"), ("Android", "جهاز أندرويد"), ("Windows", "كمبيوتر ويندوز"), ("Macintosh", "ماك"), ("Linux", "كمبيوتر")):
        if k in ua:
            return n
    return "جهاز"


def _cookie(head, name):
    m = re.search(r"(?:^|;\s*)%s=([A-Za-z0-9_-]{20,80})" % name, head or "")
    return m.group(1) if m else ""


def _device(s, cookie):
    t = _cookie(cookie, "gm_desk")
    return s.one("SELECT * FROM desk_dev WHERE h=?", (_h(t),)) if t else None


def _open_session(s, uid, dev):
    tok, now = secrets.token_urlsafe(32), time.time()
    s.db.execute("INSERT OR REPLACE INTO desk_sess VALUES (?,?,?,?,?)", (uid, _h(tok), dev, now, now))       # one device at a time: the older one is out
    s.db.execute("UPDATE desk_dev SET seen=?, uid=? WHERE id=?", (now, uid, dev))
    s.db.commit()
    return tok


def login(app, data, cookie, ip="", ua=""):
    """(answer, cookies to set). A right password on a device the owner knows opens the seller's page; on a new device it shows 4 digits and waits."""
    name, pw = _txt(data.get("username"), 60), str(data.get("password") or "")[:200]
    card = lock = None
    with app.lock:
        s = app.store
        if not on(s):
            raise GoldError(OFF)
        user = name.lower()
        per_user, per_ip = s._fail_count(("d", user)), s._fail_count(("di", user, ip))
        if len(per_user) >= s.LOCK_PER_USER or len(per_ip) >= s.LOCK_PER_IP:
            raise GoldError("محاولات خاطئة كثيرة. انتظر 15 دقيقة ثم حاول")
        u = s.one("SELECT * FROM desk_users WHERE username=? COLLATE NOCASE AND active=1", (name,))
        h = core._hash_pw(pw, u["salt"] if u else "00" * 16)
        if not u or not hmac.compare_digest(u["pw_hash"], h):
            per_user.append(time.time())
            per_ip.append(time.time())
            s.log(None, "login_failed", "desk", None, {"username": name, "ip": ip})
            s.db.commit()
            if len(per_ip) == s.LOCK_PER_IP or len(per_user) == s.LOCK_PER_USER:
                lock = name
            err = "اسم المستخدم أو كلمة السر غير صحيحة"
        else:
            err = ""
            s._login_fails.pop(("di", user, ip), None)
            d, sets, now = _device(s, cookie), {}, time.time()
            if d and d["st"] == "no":                              # stopped by the owner: this device asks again as a new one
                d = None
            if d and d["st"] == "ok":
                sets["gm_dsess"] = _open_session(s, u["id"], d["id"])
                s.log(None, "desk_login", "desk", u["id"], {"dev": d["id"], "ip": ip})
                s.db.commit()
                return {"ok": True}, sets
            s.db.execute("DELETE FROM desk_dev WHERE st='wait' AND asked<?", (now - CODE_TTL,))
            if d and now - float(d["asked"] or 0) >= CODE_TTL:
                d = None
            if not d:
                if s.one("SELECT COUNT(*) n FROM desk_dev WHERE st='wait'")["n"] >= 10:
                    raise GoldError("طلبات كثيرة تنتظر الموافقة. تواصل مع المالك أو المحاسب")
                used = {r["code"] for r in s.q("SELECT code FROM desk_dev WHERE st='wait'")}
                code = next(c for c in iter(lambda: "%04d" % secrets.randbelow(10000), None) if c not in used)
                tok = secrets.token_urlsafe(32)
                d = {"id": secrets.token_hex(6), "code": code}
                s.db.execute("INSERT INTO desk_dev (id,h,name,code,uid,st,asked,seen) VALUES (?,?,?,?,?,'wait',?,?)", (d["id"], _h(tok), _ua(ua), code, u["id"], now, now))
                sets["gm_desk"] = tok
                card = (d["id"], u["name"], code, _ua(ua))
            elif d["uid"] != u["id"]:
                s.db.execute("UPDATE desk_dev SET uid=? WHERE id=?", (u["id"], d["id"]))
                card = (d["id"], u["name"], d["code"], d["name"])
            elif now - _ASKED.get(d["id"], 0) > 60:                # he signs in again while it waits: the card may have been missed
                card = (d["id"], u["name"], d["code"], d["name"])
            s.db.commit()
    if lock:
        hook = getattr(getattr(app, "bot", None), "notify", None)
        if hook:
            hook("🛡️ محاولات كلمة سر خاطئة لحساب البائع «%s» من المتصفح. القفل 15 دقيقة." % lock)
    if err:
        raise GoldError(err)
    if card:
        _ask(app, *card)
    return {"wait": True, "code": d["code"], "name": u["name"]}, sets


_ASKED = {}                                        # when each waiting device was last sent to Telegram


def _ask(app, did, name, code, what):
    """A new device: the owner and the accountant see it on the laptop, and here on Telegram."""
    for k in [k for k, t in _ASKED.items() if time.time() - t > CODE_TTL]:
        _ASKED.pop(k, None)
    _ASKED[did] = time.time()
    bot = getattr(app, "bot", None)
    if bot and hasattr(bot, "notify_card"):
        bot.notify_card("🧾 جهاز جديد يطلب الدخول للكاشير\nالبائع: %s\nالجهاز: %s\nالرقم على شاشته: %s\n\nوافق فقط إذا الرقم الذي عند البائع نفس هذا الرقم." % (name, what, code),
                        [{"text": "✅ الرقم مطابق، موافق", "callback_data": "c:dk1:" + did}, {"text": "❌ ارفض", "callback_data": "c:dk0:" + did}])


def poll(app, cookie):
    """The new device asks while it waits: ({"st": wait | ok | no}, cookies). ok signs the seller in, his password was right a moment ago."""
    with app.lock:
        s = app.store
        d = _device(s, cookie)
        if not on(s) or not d or d["st"] == "no" or (d["st"] == "wait" and time.time() - float(d["asked"] or 0) >= CODE_TTL):
            return {"st": "no"}, {}
        if d["st"] == "wait":
            return {"st": "wait", "code": d["code"]}, {}
        if not d["code"] or time.time() - float(d["asked"] or 0) > CODE_TTL or not s.one("SELECT 1 FROM desk_users WHERE id=? AND active=1", (d["uid"],)):
            return {"st": "no"}, {}
        s.db.execute("UPDATE desk_dev SET code=NULL WHERE id=?", (d["id"],))
        return {"st": "ok"}, {"gm_dsess": _open_session(s, d["uid"], d["id"])}


def decide(s, did, ok, by):
    d = s.one("SELECT v.*, u.name who FROM desk_dev v LEFT JOIN desk_users u ON u.id=v.uid WHERE v.id=?", (str(did),))
    if not d or d["st"] == "wait" and time.time() - float(d["asked"] or 0) >= CODE_TTL:
        raise GoldError("الطلب انتهى. اطلب من البائع أن يدخل مرة أخرى")
    if ok and d["st"] != "wait":
        raise GoldError("الطلب حُسم من قبل" if d["st"] == "ok" else "الجهاز موقوف. اطلب من البائع أن يدخل مرة أخرى ويظهر رقم جديد")
    s.db.execute("UPDATE desk_dev SET st=?, by_name=?, at=? WHERE id=?", ("ok" if ok else "no", _txt(by, 60), _now(s), d["id"]))
    if not ok:
        s.db.execute("DELETE FROM desk_sess WHERE dev=?", (d["id"],))
    s.log(None, "desk_device", "desk", d["id"], {"ok": bool(ok), "by": by, "who": d["who"]})
    s.db.commit()
    return d


def who(s, cookie):
    """The seller signed in on this device, or Out."""
    if not on(s):
        raise Out(OFF)
    t, d, now = _cookie(cookie, "gm_dsess"), _device(s, cookie), time.time()
    if not t or not d or d["st"] != "ok":
        raise Out("سجّل الدخول")
    x = s.one("SELECT * FROM desk_sess WHERE h=?", (_h(t),))
    if not x or x["dev"] != d["id"]:
        raise Out("فُتح حسابك من جهاز آخر، أو انتهى الدخول. سجّل الدخول")
    if now - x["at"] > SESSION or now - x["seen"] > IDLE:
        s.db.execute("DELETE FROM desk_sess WHERE uid=?", (x["uid"],))
        s.db.commit()
        raise Out("انتهى الدخول. سجّل الدخول")
    u = s.one("SELECT id, name, role FROM desk_users WHERE id=? AND active=1", (x["uid"],))
    if not u:
        raise Out("الحساب موقوف. تواصل مع المالك")
    if now - x["seen"] > 60:
        s.db.execute("UPDATE desk_sess SET seen=? WHERE uid=?", (now, x["uid"]))
        s.db.execute("UPDATE desk_dev SET seen=? WHERE id=?", (now, d["id"]))
        s.db.commit()
    return u


def logout(s, cookie):
    t = _cookie(cookie, "gm_dsess")
    if t:
        r = s.one("SELECT uid FROM desk_sess WHERE h=?", (_h(t),))
        if r:
            import holdings
            holdings.shut(s, _uid(r["uid"]))
        s.db.execute("DELETE FROM desk_sess WHERE h=?", (_h(t),))
        s.db.commit()


# ---------------------------------------------------------------- what the seller sees
def _mine(s, uid):
    return s.one("SELECT * FROM shifts WHERE desk=? AND closed_at IS NULL", (str(uid),))


def _old(s, sh):
    """A drawer left open from another day: handed over before anything else (a sale after midnight still belongs to its evening)."""
    n = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=TZ)).replace(tzinfo=None)
    return bool(sh) and sh["opened_at"][:10] < n.date().isoformat() and n.hour >= 5


def _wait_day(s):
    """A day before today that the owner or the accountant has not closed yet, or ""."""
    f = core.features(s)
    today = _today()
    if f.get("shifts") is False or f.get("count") is False or s.setting("desk_pass") == today:
        return ""
    r = s.one("SELECT MAX(substr(opened_at,1,10)) d FROM shifts WHERE desk IS NOT NULL AND substr(opened_at,1,10)<?", (today,))
    d = (r or {}).get("d") or ""
    return d if d and d > str((s.setting("desk_closed") or {}).get("day") or "") else ""


def _counting(s):
    """The shelf is being counted right now: nothing opens and nothing is sold, whoever says so."""
    x = s.setting("desk_shop") or {}
    return bool(x.get("count")) and time.time() - x.get("at", 0) < COUNT_TTL          # a laptop that died in the middle doesn't stop the shop for ever


def _lock(s):
    """Why a seller's drawer can't be opened now, or "". (31 Dec 2026: never during a count, and only with the shop's shift open.)"""
    if s.setting("desk_stop") or _counting(s):
        return "بدأ الجرد. لا تُفتح أدراج جديدة حتى يُغلق اليوم"
    day = _wait_day(s)
    if day:
        return "يوم %s لم يُغلق. تواصل مع المالك أو المحاسب يغلقه" % day
    if (s.setting("desk_shop") or {}).get("shift") is False:
        return "وردية المحل مغلقة. المالك أو المحاسب يفتحها من اللابتوب أولاً"
    return ""


def go_on(s):
    """«افتح البيع لهم»: never while a count is open."""
    if _counting(s):
        raise GoldError("الجرد جارٍ. أنهِ الجرد أولاً، بعدها افتح البيع لهم")
    s.set_setting("desk_stop", None, False)
    s.set_setting("desk_count", None, False)


def _today():
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=TZ)).date().isoformat()


def _desks(s):
    return s.q("SELECT h.id, h.desk uid, d.name FROM shifts h JOIN desk_users d ON d.id=h.desk WHERE h.closed_at IS NULL AND h.desk IS NOT NULL ORDER BY h.opened_at")


def _adders(s):
    on_, ask = _open_adders(s), _asks(s)
    return [{"id": r["id"], "name": r["name"], "on": r["id"] in on_, "by": on_.get(r["id"]) or "", "ask": r["id"] in ask}
            for r in s.q("SELECT id, name FROM desk_users WHERE active=1 AND role='seller' ORDER BY name")]


def state(s, u):
    sh, pr, f = _mine(s, u["id"]), s.current_prices() or {}, core.features(s)
    c = s.setting("desk_count")
    import book
    out = {"book": dict(book.look(s, _uid(u["id"]), "start", {}), role=u["role"]) if book.on(s) else None, "add": _adds(s, u["id"]), "asked": u["id"] in _asks(s), "adders": _adders(s) if _boss_(s, u["id"]) else None, "counting": _counting(s), "count": count_state(s, c, u["name"]) if c else None, "name": u["name"], "stop": bool(s.setting("desk_stop")) or _counting(s), "lock": "" if sh else _lock(s), "debts": f.get("debts") is not False, "buy": f.get("buy") is not False, "demo": s.mode == "demo",
           "price": {k: pr.get(k) for k in ("k21_sell", "k21_buy", "k24_sell", "k24_buy")}, "shift": None, "in": [], "out": [], "to": [], "day": "" if sh else _wait_day(s)}
    if sh:
        n = s.one("SELECT COUNT(*) n FROM invoices WHERE desk=? AND kind='sale' AND status='ok'", (sh["id"],))["n"]
        b = s.one("SELECT COUNT(*) n FROM invoices WHERE desk=? AND kind='purchase' AND status='ok'", (sh["id"],))["n"]
        out["shift"] = {"id": sh["id"], "at": sh["opened_at"], "n": n, "b": b, "old": _old(s, sh)}
        q = "SELECT m.id, m.amount, m.cur, m.note, m.by_name, x.name FROM desk_moves m LEFT JOIN shifts h ON h.id=m.%s LEFT JOIN desk_users x ON x.id=h.desk WHERE m.state='wait' AND m.%s=? ORDER BY m.ts"
        out["in"] = s.q(q % ("src", "dst"), (sh["id"],))
        out["out"] = s.q(q % ("dst", "src"), (sh["id"],))
        out["to"] = [{"id": x["id"], "name": x["name"]} for x in _desks(s) if x["id"] != sh["id"]]
    return out


_SHEETS = {}      # {name: (made at, who, file name, bytes)}: kept a few minutes while the phone takes it


def _sheet_piece(s, u, d):
    import base64
    import time
    import book_sheet
    for k in [k for k, v in _SHEETS.items() if time.time() - v[0] > 300]:
        del _SHEETS[k]
    i = str(d.get("i") or "")
    if not i:
        kind, ext = str(d.get("kind") or ""), "xlsx" if d.get("ext") == "xlsx" else "pdf"
        if kind[:3] != "bk_" or not _boss_(s, u["id"]) and kind != "bk_cust":
            raise GoldError("التقارير للمالك أو المحاسب")
        nm, raw = book_sheet.file(s, _uid(u["id"]), kind, d.get("o") if isinstance(d.get("o"), dict) else {}, ext)
        if len(_SHEETS) > 20:
            _SHEETS.clear()
        i = core.new_id()
        _SHEETS[i] = (time.time(), u["id"], nm, raw)
    x = _SHEETS.get(i)
    if not x or x[1] != u["id"]:
        raise GoldError("انتهت مهلة الملف. اطلبه مرة أخرى")
    at = max(0, int(d.get("at") or 0))
    return {"i": i, "name": x[2], "n": len(x[3]), "data": base64.b64encode(x[3][at:at + 24000]).decode()}


def look(s, u, m, d):
    """What the page asks without changing anything."""
    import ledger
    import ops
    if m == "state":
        return state(s, u)
    if m == "count":
        return count_put(s, u, d)
    if m == "sheet":                                 # a report or a statement as a file, piece by piece (the shop's line cuts long answers)
        return _sheet_piece(s, u, d)
    if m[:3] == "bk_":                               # the book's own questions
        import book
        return book.look(s, _uid(u["id"]), m[3:], d)
    if m == "known":                                 # the line was cut long ago: did that press arrive?
        r = s.one("SELECT res FROM desk_ev WHERE u=? AND uid=? AND st='ok'", (str(d.get("u") or ""), u["id"]))
        return {"done": bool(r), "r": json.loads(r["res"]) if r else None}
    if m == "piece":
        code = ops.scan_code(d.get("code"))[:20]
        p = s.one("SELECT * FROM pieces WHERE code=?", (code,))
        if not p:
            raise GoldError("لا توجد قطعة بهذا الرقم: " + (code or "—"))
        why = _why_not(s, p)
        if why:
            raise GoldError(why)
        if p.get("lent"):
            raise GoldError("القطعة %s عند %s" % (p["code"], p["lent"]))
        x = s.piece_price(p)
        return {"am": p.get("am_who") or "", "origin": p.get("origin") or "", "code": p["code"], "title": p.get("title") or p["type"], "karat": p["karat"], "weight": p["weight"], "total": x["total"], "making": x["making"],
                "gram": x["gram_price"], "mode": p["making_mode"], "mv": p["making_value"]}
    if m == "job":                                   # is it out of the shop's printer yet?
        import desk_print
        return desk_print.state(s, _own(s, u, d.get("number")))
    if m == "print":
        import desk_print
        no = _own(s, u, d.get("number"))
        desk_print.add(s, no)
        return desk_print.state(s, no)
    if m == "askadd":                                # an employee asks for «إضافة»: it shows on the phones of the three
        if not _adds(s, u["id"]) and u["id"] not in _asks(s):
            s.set_setting("desk_adders", {"day": _today(), "on": _open_adders(s), "ask": (_asks(s) + [u["id"]])[-30:]})
        return {"ok": True}
    if m in ("added", "label", "ljob", "photos") and not _adds(s, u["id"]):
        raise GoldError(SHUT)
    if m == "photos":
        return _photos(s, str(d.get("code") or "")[:20])
    if m == "added":                                 # the last pieces entered, from here or from the laptop: to print a label again
        return s.q("SELECT code, COALESCE(title,type) title, weight, karat, created_at at FROM pieces WHERE status IN ('available','reserved') AND category='new' ORDER BY created_at DESC, code DESC LIMIT 20")
    if m in ("label", "ljob"):
        import desk_print
        code = ops.scan_code(d.get("code"))[:20]
        if not s.one("SELECT 1 FROM pieces WHERE code=?", (code,)):
            raise GoldError("لا توجد قطعة بهذا الرقم")
        if m == "label":
            desk_print.add(s, "L:" + code)
        return desk_print.state(s, "L:" + code)
    if m == "customers":
        q = _txt(d.get("q"), 40)
        if len(q) < 2:
            return []
        ph, like = ops._norm_phone(q), "%" + q.replace("%", "").replace("_", "") + "%"
        rows = s.q("""SELECT c.name, c.phone, (SELECT ROUND(COALESCE(SUM(amount),0),2) FROM debts WHERE phone=c.phone) owed FROM customers c
                      WHERE c.name LIKE ? OR (?<>'' AND c.phone LIKE ?) ORDER BY (c.phone LIKE ?) DESC, c.created_at DESC LIMIT 12""", (like, ph, "%" + ph + "%", "%" + (ph or "x")))
        return rows
    if m == "debtors":
        rows = s.q("SELECT phone, MAX(name) name, ROUND(SUM(amount),2) owed FROM debts GROUP BY phone HAVING SUM(amount)>0.5 ORDER BY owed DESC LIMIT 300")
        q = _txt(d.get("q"), 40)
        return [r for r in rows if not q or q in (r["name"] or "") or q in r["phone"]][:60]
    if m == "invoices":
        import book
        sh = _mine(s, u["id"])
        a = (sh or {}).get("id") or (s.one("SELECT id FROM shifts WHERE desk=? ORDER BY opened_at DESC LIMIT 1", (u["id"],)) or {}).get("id") or ""
        rows = s.q("SELECT number, kind, total, status, created_at at, customer_name name FROM invoices WHERE desk=?", (a,))
        rows += s.q("SELECT number, 'receipt' kind, amount total, 'ok' status, ts at, name FROM vouchers WHERE number IN (SELECT voucher FROM debts WHERE desk=? AND kind='payment')", (a,))
        if book.on(s):
            at = (s.one("SELECT opened_at FROM shifts WHERE id=?", (a,)) or {}).get("opened_at") or "9"
            rows += s.q("SELECT number, kind, amount total, 'ok' status, ts at, name FROM vouchers WHERE user_id=? AND ts>=? AND invoice IS NULL OR user_id=? AND ts>=? AND kind IN ('pledge','out','receipt')", (_uid(u["id"]), at) * 2)
            rows = list({r["number"]: r for r in rows}.values())
        return sorted(rows, key=lambda r: r["at"], reverse=True)[:200]
    if m == "share":
        import invoice_link
        import invoices_tg
        no = _own(s, u, d.get("number"))
        inv = dict(s.invoice(no))
        return invoices_tg.wa_url(inv, invoice_link.customer_url(s, no, no) if inv["kind"] == "sale" else "")
    raise GoldError("أمر غير معروف")


def _why_not(s, p):
    held = p["status"] == "reserved" or p["code"] in core.held_codes(s)
    if p["status"] == "available" and not held:
        return ""
    if p["status"] == "sold":
        return "القطعة %s مباعة" % p["code"]
    if held:
        return "القطعة %s محجوزة. بيعها من لابتوب المحل" % p["code"]
    return "القطعة %s غير متاحة للبيع" % p["code"]


def _own(s, u, number):
    """A paper this seller made himself (any day), or nothing."""
    no = str(number or "").strip().upper()[:30]
    r = s.one("SELECT i.number FROM invoices i JOIN shifts h ON h.id=i.desk WHERE i.number=? AND h.desk=?", (no, u["id"])) or \
        s.one("SELECT v.number FROM vouchers v WHERE v.number=? AND v.user_id=?", (no, _uid(u["id"])))
    if not r:
        raise GoldError("الفاتورة غير موجودة عندك")
    return r["number"]


_PAPERS = {}
PIECE = 24 * 1024            # the shop's line cuts longer answers (29 Dec 2026)


def paper_piece(app, u, number, page, off):
    """(a piece of one page's picture, its whole size, how many pages). Drawn once, when its first piece is asked for."""
    k = (app.store.path, u["id"], str(number)[:40])
    ps = _PAPERS.get(k)
    if not ps or (page == 0 and off == 0) or time.time() - ps[0] > 600:
        try:
            pages = paper(app, u, number)
        except GoldError:
            raise
        except Exception as e:                                # the site can't draw: the picture the shop's laptop sent when it printed it
            import traceback
            traceback.print_exc()
            with app.lock:
                pages = _sent_picture(app.store, _own(app.store, u, number))
            if not pages:
                raise NoPicture(_reason(e))
        ps = (time.time(), pages)
        if len(_PAPERS) >= 20:
            _PAPERS.pop(min(_PAPERS, key=lambda x: _PAPERS[x][0]), None)
        _PAPERS[k] = ps
    b = ps[1][min(page, len(ps[1]) - 1)]
    return b[off:off + PIECE], len(b), len(ps[1])


class NoPicture(Exception):
    """The paper is saved, but nobody could draw it yet. The text says why, short enough to be read from a photo of the screen."""


def _reason(e):
    import traceback
    f = (traceback.extract_tb(e.__traceback__) or [None])[-1]
    return ("%s %s:%s" % (type(e).__name__, os.path.basename(f.filename), f.lineno) if f else type(e).__name__)[:80]


def _sent_picture(s, no):
    """[the picture] a laptop sent of this very paper, or nothing (numbers start again after the trial is reset: an older file isn't it)."""
    import invoice_link
    made = (s.one("SELECT created_at t FROM invoices WHERE number=?", (no,)) or s.one("SELECT ts t FROM vouchers WHERE number=?", (no,)) or {}).get("t")
    b = invoice_link.stored_pic(s, no)
    try:
        age = (dt.datetime.fromisoformat(core.now()[:19]) - dt.datetime.fromisoformat(made[:19])).total_seconds()
        if b and time.time() - os.path.getmtime(invoice_link.pic_path(s, no)) <= age + 60:
            return [b]
    except (OSError, TypeError, ValueError):
        pass
    return None


def _picture_in(s, d):
    """The laptop that printed a seller's paper sends its picture: the page shows it when the site can't draw, and the customer's link opens on it."""
    import base64
    import invoice_link
    no = str(d.get("no") or "").strip().upper()[:30]
    if not (s.one("SELECT 1 FROM invoices WHERE number=? AND desk IS NOT NULL", (no,)) or s.one("SELECT 1 FROM debts WHERE voucher=? AND desk IS NOT NULL", (no,)) or
            s.one("SELECT 1 FROM vouchers v JOIN invoices i ON i.number=v.invoice WHERE v.number=? AND i.desk IS NOT NULL", (no,)) or
            re.match(r"(RC|PY|RH)-8", no) and s.one("SELECT 1 FROM vouchers WHERE number=?", (no,))):
        raise GoldError("الفاتورة غير موجودة")
    for k in ("png", "pdf"):
        if d.get(k):
            try:
                raw = base64.b64decode(str(d[k]), validate=True)
            except ValueError:
                raise GoldError("طلب غير صالح")
            invoice_link.keep_pic(s, no, raw, k)
    return {"ok": True}


def paper(app, u, number):
    """The customer's copy as a picture (drawn outside the lock)."""
    import invoice_render
    import ledger
    with app.lock:
        s = app.store
        no = _own(s, u, number)
        v = ledger.voucher(s, no) if "-" in no else None
        inv = None if v else s.invoice(no)
    img = (invoice_render.render_voucher(v, 300, ("customer",)) if v else invoice_render.render_purchase(inv, 300, ("customer",), None) if inv["kind"] == "purchase"
           else invoice_render.render(inv, 300, ("customer",)))
    return [invoice_render.small(p) for p in img]


# ---------------------------------------------------------------- one press
_API = None


def _api(app, uid):
    """The shop program's own sale and purchase functions, on this book."""
    global _API
    if _API is None:
        from app import Api

        class DeskApi(Api):
            def _archive_invoice(self, number):              # the shop's laptop keeps the files
                return None
        _API = DeskApi
    a = _API(app)
    a._uid = uid
    return a


def _start(s, u, uid, kind, ts, d):
    s.db.execute("INSERT INTO desk_ev (u,uid,st,kind,ts,d) VALUES (?,?,'new',?,?,?)", (u, uid, kind, ts, json.dumps(d, ensure_ascii=False, default=str)))


def _end(s, u, d, res):
    s.db.execute("UPDATE desk_ev SET st='ok', d=?, res=? WHERE u=?", (json.dumps(d, ensure_ascii=False, default=str), json.dumps(res, ensure_ascii=False, default=str), u))
    s.db.commit()
    return res


def _mend(s):
    """The server stopped in the middle of a press: its line was saved together with what it did, so it is finished here."""
    for r in s.q("SELECT * FROM desk_ev WHERE st='new' ORDER BY seq"):
        d = json.loads(r["d"])
        res = {}
        if r["kind"] in ("sale", "buy"):
            inv = s.one("SELECT number, total, adjust_reason, cash_in, cash_out FROM invoices WHERE number=?", (d["no"],))
            if not inv:
                s.db.execute("DELETE FROM desk_ev WHERE u=?", (r["u"],))
                s.db.commit()
                continue
            d["res"] = inv
            _mark(s, r["seq"])
            res = _answer(s, inv["number"])
        elif r["kind"] == "piece":
            _piece_in(s, _uid(r["uid"]), d)
            res = {"codes": d["codes"]}
        elif r["kind"] == "book":                   # saved with its operation, or not at all
            if not s.one("SELECT 1 FROM presses WHERE u=?", (r["u"],)):
                s.db.execute("DELETE FROM desk_ev WHERE u=?", (r["u"],))
                s.db.commit()
                continue
        elif r["kind"] == "pay":
            res = {"number": d["vno"]["receipt"]}
            _mark(s, r["seq"])
        _end(s, r["u"], d, res)


def _mark(s, seq):
    """The debt lines this press just wrote: newer than what the laptops have told so far."""
    s.db.execute("UPDATE debts SET seq=? WHERE seq IS NULL", (seq,))


def _answer(s, no):
    i = s.one("SELECT number, kind, total FROM invoices WHERE number=?", (no,))
    v = s.one("SELECT number FROM vouchers WHERE invoice=? AND kind='debt'", (no,)) or {}
    import book
    g = s.one("SELECT json_extract(d,'$.vno') n FROM bk WHERE kind='pledge' AND ref=? ORDER BY ts LIMIT 1", (no,)) if book.on(s) else None
    return {"number": i["number"], "kind": i["kind"], "total": i["total"], "debt": v.get("number") or "", "pledge": (g or {}).get("n") or ""}


def _sale_in(s, d):
    """The sale as the page sends it → what the program's own sale function takes. Nothing else gets through."""
    items = []
    for it in (d.get("items") or [])[:60]:
        code = str((it or {}).get("code") or "").strip().upper()
        p = s.one("SELECT * FROM pieces WHERE code=?", (code,))
        if not p:
            raise GoldError("لا توجد قطعة بهذا الرقم: " + code)
        why = _why_not(s, p)
        if why:
            raise GoldError(why)
        rz = round(_num(it.get("rz") or 0, "التطويل أو التقصير", -5000, 5000), 3)       # longer or shorter for the customer, in grams
        if rz and (p["weight"] + rz <= 0 or abs(rz) > max(p["weight"], 1) * .6):
            raise GoldError("تعديل المقاس للقطعة %s غير منطقي" % code)
        p = dict(p, weight=round(p["weight"] + rz, 3))
        x, off = s.piece_price(p), _num(it.get("off") or 0, "الخصم")
        if off > x["making"]:
            raise GoldError("الخصم على %s أكبر من المسموح" % code)
        row = {"code": code, "resize": rz} if rz else {"code": code}
        if it.get("mk") not in (None, ""):               # the making itself, as in the shop's program: lower than the piece's own, never higher
            mk = _num(it["mk"], "المصنعية")
            if mk > p["making_value"] + .001:
                raise GoldError("المصنعية لا تزيد عن الأصلية")
            if mk < p["making_value"] - .0001:
                row["making"] = mk
        elif off:
            row["making"] = round(max(0.0, x["making"] - off) / (max(p["weight"], .001) if p["making_mode"] == "gram" else 1), 6)
        items.append(row)
    pm = d.get("pay") if d.get("pay") in ("cash", "transfer", "mixed") else None
    if not pm:
        raise GoldError("اختر طريقة الدفع")
    out = {"items": items, "customer_name": _txt(d.get("name"), 80), "customer_phone": _txt(d.get("phone"), 20), "pay_method": pm}
    tr = []
    for t in (d.get("trade") or [])[:10]:
        k = int(_num((t or {}).get("karat") or 21, "العيار"))
        tr.append({"karat": k, "weight": _num(t.get("weight"), "وزن ذهب العميل", .01, 5000)})
    if tr:
        out["trade_in"] = tr
    if d.get("credit"):
        if core.features(s).get("debts") is False:
            raise GoldError("البيع بالدين موقوف")
        out.update(credit=True, paid_now=_num(d.get("paid") or 0, "المبلغ المدفوع"), paid_by="transfer" if pm == "transfer" else "cash", pay_method="credit",
                   due_days=int(_num(d.get("days") or 0, "المهلة", 0, 3650)) or None)
    elif pm == "mixed":
        out["cash_part"] = _num(d.get("cash"), "المبلغ النقدي")
    if d.get("cur") in ("SAR", "USD"):               # what he handed over, in its own money; the bill stays in Yemeni rials
        out.update(currency=d["cur"], foreign_amount=_num(d.get("fx"), "المبلغ بالعملة", .01, 1e9))
    for a, b in (("seen", "seen"), ("seen24", "seen24")):
        if d.get(a):
            out[b] = _num(d[a], "السعر")
    return out


def act(app, uid, m, d, u):
    """One press of a seller. u: its own name, made on his device: the same press sent again gives the same answer and is never done twice."""
    if not re.fullmatch(r"[0-9a-f]{32}", str(u or "")):
        raise GoldError("طلب غير صالح")
    d = d if isinstance(d, dict) else {}
    with app.lock:
        s = app.store
        _mend(s)
        r = s.one("SELECT * FROM desk_ev WHERE u=?", (u,))
        if r:
            if r["uid"] != uid:
                raise GoldError("طلب غير صالح")
            return json.loads(r["res"])
        if not on(s):
            raise Out(OFF)
        fn = {"open": _open, "sale": _sale, "buy": _buy, "pay": _pay, "give": _give, "take": _take, "hand": _hand, "piece": _piece, "adder": _adder}.get(m) or (m[:3] == "bk_" and (lambda a, s_, me, d_, u_: _book(a, s_, me, m[3:], d_, u_)))
        if not fn:
            raise GoldError("أمر غير معروف")
        try:
            return fn(app, s, s.one("SELECT id, name, role FROM desk_users WHERE id=?", (uid,)), d, u)
        except Exception:
            s.db.rollback()
            raise
        finally:
            core._PAST.d = None


def _sh(s, me):
    sh = _mine(s, me["id"])
    if not sh:
        raise GoldError("افتح درجك أولاً")
    if _old(s, sh):
        raise GoldError("درجك من يوم %s لم يُسلَّم. عدّه وسلّمه أولاً" % sh["opened_at"][:10])
    return sh


def _open(app, s, me, d, u):
    if _mine(s, me["id"]):
        raise GoldError("درجك مفتوح من قبل")
    why = _lock(s)
    if why:
        raise GoldError(why)
    if len(_desks(s)) >= MOST:
        raise GoldError("يوجد %d أدراج مفتوحة، وهذا الحد الأعلى. يجب أن يسلّم أحدهم درجه" % MOST)
    import book
    bk = book.cash_of(d.get("cash") or 0) if book.on(s) else None
    q = {"id": hashlib.sha256(("shift|" + u).encode()).hexdigest()[:32], "cash": bk["YER"] if bk else _num(d.get("cash") or 0), "bk": bk}
    ts = _now(s, True)
    _start(s, u, me["id"], "open", ts, q)
    s.db.execute("INSERT INTO shifts (id,user_id,branch_id,opened_at,opening_cash,desk) VALUES (?,?,?,?,?,?)", (q["id"], _uid(me["id"]), s.main_branch_id(), ts, q["cash"], me["id"]))
    if bk:
        core._PAST.d = {"ts": ts}
        book.shift_opened(s, q["id"], dict(me), bk)
    return _end(s, u, q, {"id": q["id"]})


def _paper_out(s, no):
    """Its paper comes out of the shop's printer by itself. Whatever happens to the paper, the sale is saved."""
    try:
        import desk_print
        desk_print.add(s, no)
    except Exception as e:
        s.db.rollback()
        print("desk paper:", repr(e), flush=True)


def said(app, raw):
    """The customer's name, said on the seller's device -> written (voice.py, the shop's key). A day has its limit."""
    v = getattr(app, "voice", None)
    if not v:
        raise GoldError("الصوت غير متاح الآن. اكتب الاسم")
    with app.lock:
        s, t = app.store, _today()
        c = s.setting("desk_said") or {}
        n = int(c.get("n") or 0) if c.get("day") == t else 0
        if n >= SAY:
            raise GoldError("وصلتوا حد الصوت لليوم. اكتب الاسم")
        s.set_setting("desk_said", {"day": t, "n": n + 1})
    text, why = v.name_from_voice(raw)
    if why:
        print("desk voice:", why, flush=True)
        raise GoldError(why if "سمعت" in why else "تعذّرت كتابة الاسم. حاول مرة أخرى أو اكتبه")
    return {"text": text}


def _sale(app, s, me, d, u):
    sh = _sh(s, me)
    if s.setting("desk_stop") or _counting(s):
        raise GoldError(STOPPED)
    import book
    a = _sale_bk(s, me, sh, d, u) if book.on(s) else _sale_in(s, d)
    if d.get("total") is not None and not a.get("book"):                # the amount the seller told the customer
        def sold(i):
            p = s.piece(i["code"])
            return s.piece_price(dict(p, weight=round(p["weight"] + (i.get("resize") or 0), 3)), None, i.get("making"))["total"]
        t = sum(sold(i) for i in a["items"]) - sum(round(x["weight"] * s.gram_price(x["karat"], "buy")) for x in a.get("trade_in") or [])
        if abs(t - float(d["total"])) > len(a["items"]) + len(a.get("trade_in") or []):
            raise GoldError("تغيّر المبلغ. راجع المبلغ الجديد ثم اضغط دفع")
    q = {"shift": sh["id"], "a": [a], "no": _next(s, "S"), "prices": s.current_prices(), "vno": {"debt": _next(s, "DB")} if a.get("credit") else None,
         "pieces": {i["code"]: s.one("SELECT * FROM pieces WHERE code=?", (i["code"],)) for i in a["items"] if i.get("code")}}
    q["scan"] = s.scan_of(s.setting("secret"), q["no"])
    ts = _now(s)
    _start(s, u, me["id"], "sale", ts, q)
    core._PAST.d = {"u": u, "ts": ts, "no": q["no"], "vno": q["vno"], "desk": sh["id"], "scan": q["scan"], "boss": me["role"] in core.BOSS}
    r = _api(app, _uid(me["id"])).create_sale(a)
    core._PAST.d = None
    if not r.get("ok"):
        raise GoldError(r.get("error") or "لم تُحفظ")
    q["res"] = s.one("SELECT number, total, adjust_reason, cash_in, cash_out FROM invoices WHERE number=?", (q["no"],))
    _mark(s, s.one("SELECT seq FROM desk_ev WHERE u=?", (u,))["seq"])
    phone = a["customer_phone"]
    if phone:                                     # like a sale that comes from the shop's program (pos_sync)
        w = list(s.setting("wa_invoice_pending", []) or [])
        w.append({"phone": phone, "name": a["customer_name"][:40], "number": q["no"], "total": float(q["res"]["total"]), "codes": [i["code"] for i in a["items"] if i.get("code")][:12]})
        s.set_setting("wa_invoice_pending", w[-200:], False)
    res = _end(s, u, q, _answer(s, q["no"]))
    _paper_out(s, q["no"])
    if res.get("pledge"):
        _paper_out(s, res["pledge"])
    cb = getattr(s, "invoice_cb", None)
    if cb:
        try:
            cb(q["no"])
        except Exception as e:
            print("desk card:", e, flush=True)
    return res


def _sale_bk(s, me, sh, d, u):
    """The book's sale from a phone: pieces with one whole amount, gold without a label with its own, and how it was paid."""
    import book
    core._PAST.d = {"u": u + "i", "desk": sh["id"]}            # its codes come out of the press's name, the same in every book
    for it in d.get("items") or []:
        code = str((it or {}).get("code") or "").strip().upper()
        if code:
            p = s.one("SELECT * FROM pieces WHERE code=?", (code,))
            why = _why_not(s, p) if p else "لا توجد قطعة بهذا الرقم: " + code
            if why:
                raise GoldError(why)
    clean = []
    for it in (d.get("items") or [])[:60]:
        it = it or {}
        if it.get("code"):
            clean.append({"code": str(it["code"]).strip().upper(), "resize": round(_num(it.get("rz") or 0, "التطويل أو التقصير", -5000, 5000), 3), **({"price": it["price"]} if it.get("price") else {})})
        else:
            clean.append({k: it[k] for k in ("scrap", "ext", "added", "amount") if k in it})
    x = {"items": clean, "price": d.get("price"), "sure": bool(d.get("sure")), "am_ok": [str(c) for c in (d.get("am_ok") or [])[:60]]}
    m = {"id": me["id"], "name": me["name"], "role": me["role"]}
    items = book.sale_items(s, m, x)
    tr = [{"karat": int(_num((t or {}).get("karat") or 21, "العيار")), "weight": _num(t.get("weight"), "وزن ذهب العميل", .01, 5000), "note": book.OWN if t.get("note") == book.OWN else ""} for t in (d.get("trade") or [])[:10]]
    if d.get("credit") and core.features(s).get("debts") is False:
        raise GoldError("البيع بالدين موقوف")
    return {"book": 1, "items": items, "customer_name": _txt(d.get("name"), 80), "customer_phone": _txt(d.get("phone"), 20), "phone": _txt(d.get("phone"), 20), "trade_in": tr or None, "pays": d.get("pays") or [],
            "change": d.get("change") or [], "bal": d.get("bal") or [], "credit": bool(d.get("credit")), "days": int(_num(d.get("days") or 0, "المهلة", 0, 3650)) or None, **({"pledge": {k: d["pledge"].get(k) for k in ("what", "g", "days")}} if isinstance(d.get("pledge"), dict) else {}),
            "seen": d.get("seen"), "seen24": d.get("seen24")}


def _book(app, s, me, m, d, u):
    """A press on the book from a phone: one line, remembered by its name; the laptops hear the operation itself (book.round_)."""
    import book
    if m in ("sup_in", "sup_pay", "sup_scrap", "sup_adj", "move", "match", "cfg", "rev", "ans", "cust_out", "old", "oth") and me["role"] not in core.BOSS:
        raise GoldError("للمالك أو المحاسب")
    ts = _now(s)
    _start(s, u, me["id"], "book", ts, {"m": m})
    core._PAST.d = {"u": u, "ts": ts}
    s.db.execute("INSERT OR IGNORE INTO presses VALUES (?,?)", (u, ts))          # saved with the operation itself (_mend looks for it)
    r = book.do(s, _uid(me["id"]), m, d) or {}
    core._PAST.d = None
    res = _end(s, u, {"m": m}, r)
    if r.get("number"):
        _paper_out(s, r["number"])
    return res


def _buy(app, s, me, d, u):
    sh = _sh(s, me)
    if s.setting("desk_stop") or _counting(s):
        raise GoldError(STOPPED)
    if core.features(s).get("buy") is False:
        raise GoldError("شراء الذهب موقوف")
    items = []
    for it in (d.get("items") or [])[:20]:
        it = it or {}
        x = {"type": _txt(it.get("type"), 40) or "كسر ذهب", "karat": int(_num(it.get("karat") or 21, "العيار")), "weight": _num(it.get("weight"), "الوزن", .01, 5000), "as_scrap": True}
        if it.get("gram"):
            x["gram_price"] = _num(it["gram"], "سعر الجرام", 1)
        if it.get("org") in core.ORIGINS:
            x["origin"] = it["org"]
        items.append(x)
    a = {"items": items, "customer_name": _txt(d.get("name"), 80), "customer_phone": _txt(d.get("phone"), 20), "customer_id_note": _txt(d.get("idno"), 60)}
    import book
    if book.on(s):
        a["pays"] = d.get("pays")
    q = {"shift": sh["id"], "a": [a], "no": _next(s, "P"), "prices": s.current_prices()}
    q["scan"] = s.scan_of(s.setting("secret"), q["no"])
    ts = _now(s)
    _start(s, u, me["id"], "buy", ts, q)
    core._PAST.d = {"u": u, "ts": ts, "no": q["no"], "desk": sh["id"], "scan": q["scan"]}
    r = _api(app, _uid(me["id"])).create_purchase(a)
    core._PAST.d = None
    if not r.get("ok"):
        raise GoldError(r.get("error") or "لم تُحفظ")
    q["res"] = s.one("SELECT number, total, adjust_reason, cash_in, cash_out FROM invoices WHERE number=?", (q["no"],))
    res = _end(s, u, q, _answer(s, q["no"]))
    _paper_out(s, q["no"])
    return res


PIECES = ("طقم", "عقد", "سلسلة", "حلق", "خاتم", "أسورة", "كف", "حزام", "جنيه", "سبيكة")


def _boss_(s, uid):
    return (s.one("SELECT role FROM desk_users WHERE id=?", (uid,)) or {}).get("role") in core.BOSS


def _open_adders(s):
    """The employees for whom adding pieces was opened, today only: {id: who opened it}."""
    x = s.setting("desk_adders") or {}
    return x.get("on") or {} if x.get("day") == _today() else {}


def _asks(s):
    x = s.setting("desk_adders") or {}
    return x.get("ask") or [] if x.get("day") == _today() else []


def _adds(s, uid):
    """Who enters pieces from a phone: the owner, the manager, the accountant, and whoever one of them opened it for (31 Dec 2026)."""
    return _boss_(s, uid) or uid in _open_adders(s)


def _adder(app, s, me, d, u):
    """One of the three opens or closes «إضافة» for an employee, from his own phone. It closes by itself at the end of the day."""
    if not _boss_(s, me["id"]):
        raise GoldError("للمالك والمدير والمحاسب")
    x = s.one("SELECT id, name FROM desk_users WHERE id=? AND active=1 AND role='seller'", (str(d.get("id") or ""),))
    if not x:
        raise GoldError("الموظف غير موجود")
    yes, on_ = bool(d.get("on")), dict(_open_adders(s))
    on_.pop(x["id"], None)
    if yes:
        on_[x["id"]] = me["name"]
    q = {"id": x["id"], "name": x["name"], "on": yes}
    _start(s, u, me["id"], "adder", _now(s), q)
    s.set_setting("desk_adders", {"day": _today(), "on": on_, "ask": [i for i in _asks(s) if i != x["id"]]}, False)
    s.log(_uid(me["id"]), "piece_open" if yes else "piece_shut", "user", x["id"], {"name": x["name"]})
    return _end(s, u, q, {"ok": True})


def photo(app, me, data):
    """One photo of a piece from the phone, put in its place (card, macro, orig). Identical pieces share it."""
    import media
    from web import media_dir
    code, role = str(data.get("code") or "").strip().upper()[:20], str(data.get("role") or "")

    def may():
        if not on(app.store):
            raise Out(OFF)
        if not _adds(app.store, me["id"]):
            raise GoldError(SHUT)
        if role not in core.PHOTO_ROLES:
            raise GoldError("نوع الصورة غير معروف")
        app.store.piece(code)
    with app.lock:
        may()
        folder = media_dir(app.store)
    name = media.save_piece_photo(str(data.get("data") or ""), folder, getattr(app, "base_logo", None) or os.path.join(os.path.dirname(os.path.abspath(__file__)), "site", "img", "logo_night.png"), enhance_it=role != "card")      # drawn outside the lock
    with app.lock:
        may()
        s = app.store
        s.set_piece_photos(_uid(me["id"]), code, {role: name}, allowed=True)
        return {"photos": _photos(s, code)}


def _photos(s, code):
    return {k: "/media/" + v if v else "" for k, v in core.piece_roles(s.piece(code)).items()}


SHUT = "إضافة القطع مغلقة عليك. اطلبها من المالك أو المدير أو المحاسب"


def _free_code(s):
    while True:                                       # after a trial reset the series starts over among codes already in use
        c = s._next_code(False)
        if not s.one("SELECT 1 FROM pieces WHERE code=?", (c,)):
            return c


def _piece(app, s, me, d, u):
    """A new piece from the phone: its code is the site's own, the laptops write the same one, its label comes out of the shop's label printer. No drawer needed."""
    if not _adds(s, me["id"]):
        raise GoldError(SHUT)
    if _counting(s):
        raise GoldError("الجرد جارٍ. أضف القطعة بعد أن ينتهي الجرد")
    k = _txt(d.get("type"), 30)
    if not k:
        raise GoldError("اختر النوع")
    karat, n = int(_num(d.get("karat") or 0, "العيار")), int(_num(1 if d.get("count") is None else d["count"], "العدد", 1, 50))
    if karat not in ((24, 21) if "سبيك" in k else (21,)):
        raise GoldError("اختر عيار السبيكة: 24 أو 21" if "سبيك" in k else "القطع عيار 21. عيار 24 للسبائك فقط")
    _num(d.get("weight"), "الوزن", .001, 5000)
    _num(d.get("mv"), "المصنعية")
    org = str(d.get("origin") or "")
    if org and org not in core.ORIGINS:
        raise GoldError("اختر المصدر")
    q = {"codes": [_free_code(s) for _ in range(n)], "type": k, "title": _txt(d.get("title"), 80), "karat": karat, "weight": round(float(d["weight"]), 3),
         "mode": "fixed" if d.get("mode") == "fixed" else "gram", "mv": float(d["mv"]), "origin": org, "online": d.get("online") is not False, "ph": bool(d.get("ph"))}
    if q["weight"] <= 0:
        raise GoldError("الوزن غير صحيح")
    ts = _now(s)
    _start(s, u, me["id"], "piece", ts, q)
    _piece_in(s, _uid(me["id"]), q)
    res = _end(s, u, q, {"codes": q["codes"]})
    for c in q["codes"]:
        _paper_out(s, "L:" + c)
    return res


def _piece_in(s, uid, q, quiet=False):
    """Every code once: safe to go over again (a server that stopped half way, a piece the ordinary round already brought down)."""
    had = getattr(s, "_quiet", False)
    twin = q["codes"][0] if len(q["codes"]) > 1 else None
    try:
        for c in q["codes"]:
            s._quiet = had or quiet or bool(q.get("ph")) or c != q["codes"][0]          # one «photos needed» notice for the lot
            p = s.one("SELECT id, type, weight FROM pieces WHERE code=?", (c,))
            if p and (p["type"] != q["type"] or abs(p["weight"] - q["weight"]) > .0005):
                raise GoldError("الرقم %s لقطعة أخرى في هذا الدفتر" % c)
            if p:
                s.db.execute("UPDATE pieces SET origin=COALESCE(origin,?), twin=COALESCE(twin,?) WHERE id=?", (q["origin"] or None, twin, p["id"]))
            else:
                s.add_piece(uid, q["type"], q["karat"], q["weight"], q["mode"], q["mv"], s.main_branch_id(), title=q["title"], show_online=q["online"], code=c, twin=twin, origin=q["origin"])
    finally:
        s._quiet = had


def _pay(app, s, me, d, u):
    import ledger
    sh = _sh(s, me)
    q = {"shift": sh["id"], "phone": _txt(d.get("phone"), 20), "amount": _num(d.get("amount"), "المبلغ", .01), "how": "transfer" if d.get("how") == "transfer" else "cash",
         "vno": {"receipt": _next(s, "RC")}}
    ts = _now(s)
    _start(s, u, me["id"], "pay", ts, q)
    seq = s.one("SELECT seq FROM desk_ev WHERE u=?", (u,))["seq"]
    core._PAST.d = {"u": u, "ts": ts, "vno": q["vno"], "desk": sh["id"]}
    v = ledger.receive(s, _uid(me["id"]), q["phone"], q["amount"], "", q["how"])
    core._PAST.d = None
    _mark(s, seq)
    q["name"] = v.get("name") or ""
    res = _end(s, u, q, {"number": v["number"], "kind": "receipt", "total": q["amount"], "left": v["balance_after"]})
    _paper_out(s, v["number"])
    return res


def _give(app, s, me, d, u):
    """Cash to another seller's drawer, or to the owner / the accountant (dst None). It counts once the other one says he has it."""
    sh = _sh(s, me)
    dst = str(d.get("to") or "")
    if dst and dst not in {x["id"] for x in _desks(s) if x["id"] != sh["id"]}:
        raise GoldError("الدرج الذي اخترته غير مفتوح")
    return _move(s, me["id"], u, sh["id"], dst or None, d, me["name"])


def _move(s, uid, u, src, dst, d, by):
    import book
    cur = d.get("cur") if d.get("cur") in book.CUR and book.on(s) else "YER"
    q = {"id": hashlib.sha256(("move|" + u).encode()).hexdigest()[:32], "src": src, "dst": dst, "amount": _num(d.get("amount"), "المبلغ", 1), "note": _txt(d.get("note"), 80), "by": by, "cur": cur}
    if book.on(s) and src:
        book.enough(s, [["d:" + src, cur, -q["amount"]]])
    ts = _now(s)
    _start(s, u, uid, "move", ts, q)
    _move_in(s, ts, q)
    return _end(s, u, q, {"id": q["id"]})


def _move_in(s, ts, q):
    s.db.execute("INSERT OR IGNORE INTO desk_moves (id,ts,src,dst,amount,note,by_name,state,cur) VALUES (?,?,?,?,?,?,?,'wait',?)",
                 (q["id"], ts, q["src"], q["dst"], q["amount"], q["note"], q["by"], q.get("cur") or "YER"))


def _take(app, s, me, d, u):
    sh = _mine(s, me["id"])
    m = s.one("SELECT * FROM desk_moves WHERE id=? AND state='wait'", (str(d.get("id") or ""),))
    if not sh or not m or sh["id"] not in (m["src"], m["dst"]):
        raise GoldError("العملية هذه انتهت")
    if d.get("ok") and m["dst"] != sh["id"]:
        raise GoldError("المستلم هو من يؤكد")
    return _moved(s, me["id"], u, m, bool(d.get("ok")), me["name"])


def _moved(s, uid, u, m, ok, by):
    q = {"id": m["id"], "ok": ok, "by": by}
    ts = _now(s, True)
    _start(s, u, uid, "moved", ts, q)
    s.db.execute("UPDATE desk_moves SET state=?, done_ts=?, done_by=? WHERE id=?", ("ok" if ok else "no", ts, by, m["id"]))
    import book
    if ok and book.on(s):
        core._PAST.d = {"ts": ts}
        book.moved(s, m["id"], {"id": uid or "", "name": by}, m["src"], m["dst"], m.get("cur") or "YER", m["amount"])
    return _end(s, u, q, {})


def _hand(app, s, me, d, u):
    sh = _mine(s, me["id"])
    if not sh:
        raise GoldError("ليس لديك درج مفتوح")
    if d.get("cash") in (None, ""):
        raise GoldError("اكتب المبلغ الذي عددته")
    import book
    return _close(s, me["id"], u, sh, book.cash_of(d["cash"]) if book.on(s) else _num(d["cash"]), _txt(d.get("note"), 120), me["name"], None)


def _close(s, uid, u, sh, counted, note, name, boss):
    """The drawer is counted and closed. The seller is told only that it arrived. boss: the owner closed it for someone who forgot."""
    import ops
    if s.one("SELECT 1 FROM desk_moves WHERE state='wait' AND (src=? OR dst=?)", (sh["id"], sh["id"])):
        raise GoldError("يوجد مبلغ محوّل لم يُحسم. أكّد استلامه أو الغه أولاً")
    import book
    ts = _now(s, True)
    n = ops.shift_numbers(s, dict(sh, closed_at=ts))
    bk = None
    if isinstance(counted, dict):                              # each currency by itself; it is the safe's only after the management counts it
        bk = {"counted": counted, "expected": book.curs(s, "d:" + sh["id"]), "why": note}
        counted = counted["YER"]
    q = {"shift": sh["id"], "counted": counted, "expected": bk["expected"]["YER"] if bk else n["expected_now"], "note": note, "boss": None if bk else boss, "bk": bk}
    _start(s, u, uid, "hand", ts, q)
    _hand_in(s, ts, q)
    res = _end(s, u, q, {"ok": True, "bk": bk} if bk else {"ok": True})
    if bk:
        df = {c: round(bk["counted"][c] - bk["expected"][c], 2) for c in book.CUR}
        _tell(s, "🧾 درج %s: %s" % (name, "إغلاقه " + boss if boss else "سلّمه"), "المبيعات %s ر.ي (%d فاتورة، %.2f جم)\n%s\nينتظر العد والاستلام في «إقفال اليوم»" % (
            _money(n["sales_amount"]), n["sales_n"], n["grams"], "\n".join("%s: المتوقع %s · المعدود %s · %s" % (book.CURN[c], _money(bk["expected"][c]), _money(bk["counted"][c]), _diff(df[c]))
                                                                            for c in book.CUR if c == "YER" or bk["expected"][c] or bk["counted"][c])))
        return res
    _tell(s, "🧾 درج %s: %s" % (name, "إغلاقه " + boss if boss else "سلّمه"), "المبيعات %s ر.ي (%d فاتورة، %.2f جم) · المتوقع %s · المعدود %s · %s%s" % (
        _money(n["sales_amount"]), n["sales_n"], n["grams"], _money(n["expected_now"]), _money(counted), _diff(counted - n["expected_now"]), "" if boss else "\nينتظر موافقتك في «الأدراج»"))
    return res


def _hand_in(s, ts, q):
    s.db.execute("UPDATE shifts SET closed_at=?, counted_cash=?, expected_cash=?, note=?, ok_at=?, ok_by=? WHERE id=?",
                 (ts, q["counted"], q["expected"], q["note"], ts if q["boss"] else None, q["boss"], q["shift"]))
    if q.get("bk"):
        s.db.execute("UPDATE shifts SET cur=? WHERE id=?", (json.dumps(q["bk"], ensure_ascii=False), q["shift"]))


def _diff(x):
    return "مطابق ✅" if abs(x) < 1 else "%s %s" % ("زيادة" if x > 0 else "عجز ⚠️", _money(abs(x)))


# ---------------------------------------------------------------- what the shop's laptops ask for (with the shop's own key)
def pos(app, data):
    import pos_sync
    op, by, u = str(data.get("op") or ""), _txt(data.get("by"), 60) or "المحل", str(data.get("u") or "")
    d = data.get("d") if isinstance(data.get("d"), dict) else {}
    if op == "print":                              # held open, so never inside the lock
        import desk_print
        return desk_print.wait(app, data)
    with app.lock:
        s = app.store
        pos_sync._branch_for(s, data.get("key"))
        _mend(s)
        if op == "live":
            return live(s)
        if op == "pic":
            return _picture_in(s, d)
        if not re.fullmatch(r"[0-9a-f]{32}", u):
            raise GoldError("طلب غير صالح")
        r = s.one("SELECT res FROM desk_ev WHERE u=? AND st='ok'", (u,))
        if r:
            return json.loads(r["res"])
        try:
            return _boss(s, op, d, by, u)
        except Exception:
            s.db.rollback()
            raise
        finally:
            core._PAST.d = None


def switch(s, yes, by=""):
    if not yes and _desks(s):
        raise GoldError("توجد أدراج مفتوحة. يجب أن تُسلَّم كلها قبل الإيقاف")
    s.set_setting("desks_on", bool(yes), False)
    if not yes:
        s.db.execute("DELETE FROM desk_sess")
        s.set_setting("desk_stop", None, False)
    s.log(None, "desks_on" if yes else "desks_off", "desk", None, {"by": by})
    s.db.commit()


def _boss(s, op, d, by, u):
    if op in ("on", "off"):
        switch(s, op == "on", by)
        return {"on": on(s)}
    if op in ("dev_ok", "dev_no"):
        decide(s, d.get("id"), op == "dev_ok", by)
        return {}
    if op == "stop":                               # the count begins: nothing is sold on the site until the day is closed
        if not s.setting("desk_stop"):
            s.set_setting("desk_stop", {"by": by, "ts": _now(s), "was": (s.setting("desk_closed") or {}).get("at") or ""})
        return {"open": [x["name"] for x in _desks(s)]}
    if op == "count":
        return count_share(s, d, by)
    if op == "go":
        go_on(s)
        s.set_setting("desk_pass", _today())
        return {}
    if op == "approve":
        sh = s.one("SELECT * FROM shifts WHERE id=? AND desk IS NOT NULL", (str(d.get("id") or ""),))
        if not sh or not sh["closed_at"]:
            raise GoldError("الدرج لم يُسلَّم حتى الآن")
        if sh["ok_at"]:
            return {}
        import book
        q, ts = {"shift": sh["id"], "by": by}, _now(s)
        _start(s, u, None, "ok", ts, q)
        if sh.get("cur"):                          # the management counts what it was handed; what is missing or over is written with its reason
            core._PAST.d = {"ts": ts}
            b = json.loads(sh["cur"])
            r = book.shift_taken(s, sh["id"], {"id": str(d.get("uid") or ""), "name": by}, book.cash_of(d["got"]) if isinstance(d.get("got"), dict) else b["counted"], d.get("why") or b.get("why") or "",
                                 (s.one("SELECT name FROM desk_users WHERE id=?", (sh["desk"],)) or {}).get("name") or "")
            core._PAST.d = None
            q["cur"] = dict(b, got=r["got"], expected=r["exp"], why=_txt(d.get("why") or b.get("why"), 160))
            s.db.execute("UPDATE shifts SET cur=? WHERE id=?", (json.dumps(q["cur"], ensure_ascii=False), sh["id"]))
        s.db.execute("UPDATE shifts SET ok_at=?, ok_by=? WHERE id=?", (ts, by, sh["id"]))
        return _end(s, u, q, {})
    if op == "close":
        sh = s.one("SELECT h.*, d.name FROM shifts h JOIN desk_users d ON d.id=h.desk WHERE h.id=? AND h.closed_at IS NULL", (str(d.get("id") or ""),))
        if not sh:
            raise GoldError("الدرج مغلق من قبل")
        if d.get("cash") in (None, ""):
            raise GoldError("اكتب المبلغ الذي عددته")
        name = sh.pop("name")
        import book
        return _close(s, None, u, sh, book.cash_of(d["cash"]) if book.on(s) else _num(d["cash"]), _txt(d.get("note"), 120), name, by)
    if op == "give":
        dst = str(d.get("to") or "")
        if dst not in {x["id"] for x in _desks(s)}:
            raise GoldError("الدرج غير مفتوح")
        return _move(s, None, u, None, dst, d, by)
    if op == "take":
        m = s.one("SELECT * FROM desk_moves WHERE id=? AND state='wait'", (str(d.get("id") or ""),))
        if not m:
            raise GoldError("العملية هذه انتهت")
        if d.get("ok") and m["dst"]:
            raise GoldError("البائع المستلم هو من يؤكد")
        return _moved(s, None, u, m, bool(d.get("ok")), by)
    if op == "void":
        no = str(d.get("number") or "").strip().upper()
        inv = s.one("SELECT i.number, i.status, h.closed_at, x.name FROM invoices i JOIN shifts h ON h.id=i.desk JOIN desk_users x ON x.id=h.desk WHERE i.number=?", (no,))
        if not inv:
            raise GoldError("الفاتورة غير موجودة")
        q, ts = {"number": no, "reason": _txt(d.get("reason"), 200), "uid": str(d.get("uid") or "")}, _now(s, True)
        _start(s, u, None, "void", ts, q)
        core._PAST.d = {"u": u, "ts": ts}
        owner = s.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")["id"]
        s.void_invoice(owner, no, q["reason"])
        core._PAST.d = None
        _mark(s, s.one("SELECT seq FROM desk_ev WHERE u=?", (u,))["seq"])
        return _end(s, u, q, {"from": "" if inv["closed_at"] else inv["name"]})
    raise GoldError("أمر غير معروف")


def live(s):
    """What only the site knows: devices, who is in, whether selling is stopped."""
    now = time.time()
    return {"on": on(s), "stop": bool(s.setting("desk_stop")), "day": _wait_day(s),
            "wait": s.q("SELECT v.id, v.name, v.code, u.name who FROM desk_dev v LEFT JOIN desk_users u ON u.id=v.uid WHERE v.st='wait' AND v.asked>? ORDER BY v.asked", (now - CODE_TTL,)),
            "devs": [dict(id=r["id"], name=r["name"], who=r["who"] or "", at=r["at"] or "", live=bool(r["ses"] and now - (r["seen"] or 0) < 180))
                     for r in s.q("""SELECT v.*, u.name who, (SELECT 1 FROM desk_sess x WHERE x.dev=v.id) ses FROM desk_dev v LEFT JOIN desk_users u ON u.id=v.uid
                                     WHERE v.st='ok' ORDER BY v.seen DESC LIMIT 30""")],
            "users": s.q("SELECT name, username FROM desk_users WHERE active=1 ORDER BY name")}


# ---------------------------------------------------------------- the count from the sellers' phones
# It opens only while a count is open on a laptop: that screen tells the site (count_share, every few seconds) and takes what the phones read.
# Codes and numbers are only ever added, each once: a phone that sends again, or a laptop that asks again, changes nothing.
COUNT_TTL = 14 * 3600


def count_share(s, d, by):
    """From the laptop: this count is open, here is what it has that the site hasn't; back comes what the phones read since. last: the count is being
    finished, the phones stop now."""
    import tally
    cid = str(d.get("id") or "")
    if not re.fullmatch(r"[0-9a-f-]{8,40}", cid):
        raise GoldError("طلب غير صالح")
    now, c = time.time(), s.setting("desk_count")
    if d.get("last"):
        if c and c["id"] == cid:
            s.set_setting("desk_count", None, False)
    elif not c or c["id"] != cid or now - c.get("seen", 0) > 60:
        if not c or c["id"] != cid:
            s.db.execute("DELETE FROM desk_cnt WHERE cid<>?", (cid,))
            s.db.execute("DELETE FROM desk_tal WHERE cid<>?", (cid,))
        s.set_setting("desk_count", {"id": cid, "by": by, "how": tally.clean_how(d.get("how")), "seen": now, "who": c.get("who", {}) if c and c["id"] == cid else {}}, False)
    for x in (d.get("codes") or [])[:2000]:
        if isinstance(x, list) and len(x) == 2 and re.fullmatch(r"[A-Z0-9]{2,40}", str(x[0])):
            s.db.execute("INSERT OR IGNORE INTO desk_cnt (cid,code,ts,who,phone) VALUES (?,?,?,?,0)", (cid, x[0], str(x[1])[:19], by))
    for e in tally.clean(d.get("tally"), by):
        s.db.execute("INSERT OR IGNORE INTO desk_tal (cid,id,d,phone) VALUES (?,?,?,0)", (cid, e["id"], json.dumps(e, ensure_ascii=False)))
    s.db.commit()
    a, b = int(d.get("a") or 0), int(d.get("b") or 0)
    rows = s.q("SELECT n,code,ts,who FROM desk_cnt WHERE cid=? AND phone=1 AND n>? ORDER BY n LIMIT 1500", (cid, a))
    tl = s.q("SELECT n,d FROM desk_tal WHERE cid=? AND phone=1 AND n>? ORDER BY n LIMIT 500", (cid, b))
    c = s.setting("desk_count") or c or {}
    return {"codes": [[r["code"], r["ts"], r["who"]] for r in rows], "tally": [json.loads(r["d"]) for r in tl], "a": rows[-1]["n"] if rows else a, "b": tl[-1]["n"] if tl else b,
            "who": [{"name": k, "n": s.one("SELECT COUNT(*) n FROM desk_cnt WHERE cid=? AND who=? AND phone=1", (cid, k))["n"], "done": v.get("done"), "left": v.get("left") or 0, "ago": int(now - v["t"])}
                    for k, v in (c.get("who") or {}).items()]}


def count_state(s, c, name):
    """For the phone: never how many should be there."""
    import tally
    if time.time() - c.get("seen", 0) > COUNT_TTL:
        return None
    live_ = tally.alive(_tal(s, c["id"]))
    turned = {e["k"] for e in live_ if e.get("scan")}
    tr = {}
    for e in live_:
        if e.get("t"):
            tr.setdefault(e["k"], {})[str(e["t"])] = [e["n"], e["who"]]
    n = lambda q, *a: s.one("SELECT COUNT(*) n FROM desk_cnt WHERE cid=?" + q, (c["id"],) + a)["n"]
    return {"id": c["id"], "how": {k: v.get("tray") or 0 for k, v in c["how"].items() if k not in turned}, "again": sorted(turned), "trays": {k: v.get("n") or 0 for k, v in c["how"].items() if k not in turned and v.get("n")}, "done": tr, "mine": n(" AND who=? AND phone=1", name), "all": n("")}


def _tal(s, cid):
    return {r["id"]: json.loads(r["d"]) for r in s.q("SELECT id, d FROM desk_tal WHERE cid=?", (cid,))}


def count_put(s, u, d):
    """What a phone read: [[code, time]…] → for each: new, dup (by whom), or stop with why (sold, stopped, unknown). The same list again: the same answers."""
    import ops
    import tally
    c = s.setting("desk_count")
    if not c or c["id"] != d.get("id"):
        raise GoldError("انتهى الجرد")
    out, me = [], u["name"]
    for x in (d.get("codes") or [])[:120]:
        code = ops.scan_code(x[0] if isinstance(x, list) and x else "")[:40]
        if not re.fullmatch(r"[A-Z0-9]{2,40}", code):
            out.append({"c": code, "s": "odd"})
            continue
        p = s.one("SELECT code, type, title, weight, status, photos FROM pieces WHERE code=?", (code,))
        had = s.one("SELECT who, phone FROM desk_cnt WHERE cid=? AND code=?", (c["id"], code))
        if not had:
            s.db.execute("INSERT INTO desk_cnt (cid,code,ts,who,phone) VALUES (?,?,?,?,1)", (c["id"], code, str(x[1] if len(x) > 1 else "")[:19] or core.now(), me))
        r = {"c": code, "s": "new" if not had or (had["who"] == me and had["phone"]) else "dup", "who": had["who"] if had else me}
        if p:
            r.update(t=p["title"] or p["type"], w=p["weight"], img=(json.loads(p["photos"] or "[]") or [""])[0])
        if not p or p["status"] not in ("available", "reserved"):
            r.update(s="stop", why=ops.stocktake_check(s, c["id"], code)["why"])
        out.append(r)
    for e in tally.clean([dict(e, who=me) for e in d.get("tally") or [] if isinstance(e, dict)], me, _now(s)):
        s.db.execute("INSERT OR IGNORE INTO desk_tal (cid,id,d,phone) VALUES (?,?,?,1)", (c["id"], e["id"], json.dumps(e, ensure_ascii=False)))
    w = dict(c.get("who") or {})
    w[me] = {"t": time.time(), "done": bool(d.get("done")), "left": int(_num(d.get("left") or 0, "العدد", 0, 1e6))}
    s.set_setting("desk_count", dict(c, who=w), False)
    s.db.commit()
    return {"r": out, "count": count_state(s, c, me)}


def round_(s, d):
    """The laptops' part of the ordinary round (pos_sync.sync): their sellers, customers and rules come in, the sellers' presses go out."""
    ep, cur = _ep(s), int(d.get("seq") or 0)
    if d.get("ep") != ep:                          # another book here (restored, or the real one just began): from the first line, those already there are known by name
        cur = 0
    if isinstance(d.get("users"), list):
        _users_in(s, d["users"][:200])
    for k in CFG:
        if isinstance(d.get("cfg"), dict) and k in d["cfg"] and s.setting(k) != d["cfg"][k]:
            s.set_setting(k, d["cfg"][k], False)
    if isinstance(d.get("shop"), dict):
        new, old = {"shift": d["shop"].get("shift"), "count": bool(d["shop"].get("count"))}, s.setting("desk_shop") or {}
        if any(new[k] != old.get(k) for k in new) or time.time() - old.get("at", 0) > 600:
            s.set_setting("desk_shop", dict(new, at=time.time()), False)
    if isinstance(d.get("closed"), dict) and d["closed"] != s.setting("desk_closed"):
        s.set_setting("desk_closed", {"day": str(d["closed"].get("day") or "")[:10], "at": str(d["closed"].get("at") or "")[:19]}, False)
        st = s.setting("desk_stop")
        if st and d["closed"].get("at") and d["closed"]["at"] != st.get("was"):       # the day was closed since the count began: selling opens again
            s.set_setting("desk_stop", None, False)
            s.set_setting("desk_count", None, False)
    for c in (d.get("cust") or [])[:500]:
        _customer_in(s, c, cur)
    import book
    bk = book.round_(s, d["book"]) if isinstance(d.get("book"), dict) else None
    no = []                                          # not here yet: they say it again next round
    for c, o in list((d.get("org") or {}).items())[:3000]:                # the gold's kind of the pieces entered on the laptops
        if o in core.ORIGINS:
            if not s.db.execute("UPDATE pieces SET origin=? WHERE code=?", (o, str(c)[:20])).rowcount:
                no.append(c)
    s.db.commit()
    _mend(s)
    ev, size, more = [], 0, False
    for r in s.q("SELECT seq,u,uid,kind,ts,d FROM desk_ev WHERE seq>? ORDER BY seq LIMIT ?", (cur, BATCH + 1)):
        size += len(r["d"])
        if len(ev) >= BATCH or ev and size > BYTES:
            more = True
            break
        ev.append(dict(r, d=json.loads(r["d"])))
    return {"on": on(s), "ep": ep, "ev": ev, "more": more or bool(bk and bk["more"]), "book": bk, "org_no": no}


def _users_in(s, rows):
    seen = set()
    for r in rows:
        try:
            i, un, nm = str(r["id"])[:40], _txt(r["username"], 60), _txt(r["name"], 60)
            if not (i and un and re.fullmatch(r"[0-9a-f]{64}", str(r["pw_hash"])) and re.fullmatch(r"[0-9a-f]{32}", str(r["salt"]))):
                continue
        except (KeyError, TypeError):
            continue
        seen.add(i)
        new = {"id": i, "username": un, "name": nm, "salt": r["salt"], "pw_hash": r["pw_hash"], "active": 1 if r.get("active") else 0, "role": r["role"] if r.get("role") in core.ROLES else "seller"}
        old = s.one("SELECT * FROM desk_users WHERE id=?", (i,))
        if old == new:
            continue
        s.db.execute("INSERT OR REPLACE INTO desk_users (id,username,name,salt,pw_hash,active,role) VALUES (?,?,?,?,?,?,?)", tuple(new.values()))
        if old and (old["pw_hash"] != new["pw_hash"] or not new["active"]):           # a new password, or stopped: signed out everywhere
            s.db.execute("DELETE FROM desk_sess WHERE uid=?", (i,))
        if s.one("SELECT 1 FROM users WHERE id=?", (_uid(i),)):
            s.db.execute("UPDATE users SET name=? WHERE id=?", (nm, _uid(i)))
        else:                                       # active 3: a name on the invoices, never a login of the panel
            s.db.execute("INSERT INTO users (id,username,name,role,branch_id,salt,pw_hash,active,created_at) VALUES (?,?,?,'seller',?,'','',3,?)",
                         (_uid(i), "desk:" + i, nm, s.main_branch_id(), core.now()))
    for r in s.q("SELECT id FROM desk_users WHERE active=1"):
        if r["id"] not in seen:
            s.db.execute("UPDATE desk_users SET active=0 WHERE id=?", (r["id"],))
            s.db.execute("DELETE FROM desk_sess WHERE uid=?", (r["id"],))


def _customer_in(s, c, cur):
    """[phone, name, what he owes in the shop's book when it had the lines up to `cur`]. What was done here since stays on top of it."""
    try:
        ph, name, owe = re.sub(r"\D", "", str(c[0]))[:20], _txt(c[1], 80), round(float(c[2]), 2)
    except (TypeError, ValueError, IndexError):
        return
    if len(ph) < 7:
        return
    x = s.one("SELECT id, name FROM customers WHERE phone=?", (ph,))
    if not x:
        s.db.execute("INSERT INTO customers (id,name,phone,created_at) VALUES (?,?,?,?)", (core.new_id(), name, ph, core.now()))
    elif name and x["name"] != name:
        s.db.execute("UPDATE customers SET name=? WHERE id=?", (name, x["id"]))
    if s.setting("book_on"):                       # every invoice's debt comes by its own operation now
        return
    had = s.one("SELECT COALESCE(SUM(amount),0) a FROM debts WHERE phone=? AND kind<>'opening' AND (seq IS NULL OR seq<=?)", (ph, cur))["a"]
    s.db.execute("DELETE FROM debts WHERE phone=? AND kind='opening'", (ph,))
    if abs(owe - had) > .004:
        s.db.execute("INSERT INTO debts (phone,name,ts,kind,amount,note,seq) VALUES (?,?,?,'opening',?,'الرصيد السابق',0)", (ph, name, core.now(), round(owe - had, 2)))


# ================================================================ on the shop's laptops
_ORG = {}         # {book: {code: the gold's kind}} as the site has it
_TOLD = {}        # this program's memory of what the site already has: {book: {"ep":…, "c": {phone: [name, owed]}}}


def round_body(s):
    """What goes up with every round. The customers only as they change."""
    import book
    out = {"seq": int(s.setting("desk_seq") or 0), "ep": s.setting("desk_ep"), "book": book.round_body(s)}
    org = {r["code"]: r["origin"] for r in s.q("SELECT code, origin FROM pieces WHERE origin IS NOT NULL AND status IN ('available','reserved') ORDER BY created_at DESC LIMIT 3000")}
    if _ORG.get(s.path) != org:
        out["org"] = {c: o for c, o in org.items() if (_ORG.get(s.path) or {}).get(c) != o}
    out["users"] = s.q("SELECT id,username,name,salt,pw_hash,active,role FROM users WHERE active IN (0,1) AND username NOT LIKE 'pos_branch_%'" + ("" if on(s) else " AND role='seller'"))      # the owner and the accountant sell there too
    if on(s):
        out["closed"] = {"day": s.setting("closed_day") or "", "at": s.setting("closed_at") or ""}
        import ops
        f = core.features(s)                         # the shop's own drawer and count: the sellers' drawers follow them
        out["shop"] = {"shift": None if f.get("shifts") is False else bool(s.one("SELECT 1 FROM shifts WHERE closed_at IS NULL AND desk IS NULL")),
                       "count": f.get("count") is not False and ops.counting(s)}
        out["cfg"] = {k: s.setting(k) for k in CFG if s.setting(k) is not None}
        t = _TOLD.setdefault(s.path, {"ep": out["ep"], "c": {}})
        if t["ep"] != out["ep"]:
            t.update(ep=out["ep"], c={})
        cu = []
        for r in s.q("""SELECT p.phone, COALESCE((SELECT name FROM customers WHERE phone=p.phone),(SELECT MAX(name) FROM debts WHERE phone=p.phone),'') name,
                        ROUND(COALESCE((SELECT SUM(amount) FROM debts WHERE phone=p.phone),0),2) owed
                        FROM (SELECT phone FROM customers UNION SELECT phone FROM debts) p"""):
            if t["c"].get(r["phone"]) != [r["name"], r["owed"]]:
                cu.append([r["phone"], r["name"], r["owed"]])
                if len(cu) >= 400:
                    break
        out["cust"] = cu
    return out


class _A:
    """The program, as the functions that write a seller's press need it."""
    def __init__(self, s, lock):
        import threading
        self.store, self.lock, self.server, self._hub = s, lock or threading.RLock(), None, None
        self.last_activity, self.base_logo = 0, ""


def apply(s, r, sent, lock=None):
    """The site's answer (the lock is held). Every line once, in order; one that can't be written is told to the owner and the rest go on."""
    if bool(r.get("on")) != on(s):
        s.set_setting("desks_on", bool(r.get("on")))
    ep = str(r.get("ep") or "")
    if ep and s.setting("desk_ep") != ep:
        s.set_setting("desk_ep", ep)
        s.set_setting("desk_seq", 0)
        if sent and sent.get("ep"):
            import book
            book.again(s)
            sent = dict(sent, book=None)
            r = dict(r, book=None, more=True)
    t = _TOLD.get(s.path)
    if t and sent and t["ep"] == sent.get("ep") == ep:
        t["c"].update({c[0]: [c[1], c[2]] for c in sent.get("cust") or []})
    if sent and sent.get("org"):
        _ORG[s.path] = dict(_ORG.get(s.path) or {}, **{c: o for c, o in sent["org"].items() if c not in (r.get("org_no") or [])})
    if isinstance(r.get("book"), dict):
        import book
        r["_bk"] = book.apply(s, r["book"], (sent or {}).get("book"))
    n = 0
    for e in r.get("ev") or []:
        if int(e["seq"]) <= int(s.setting("desk_seq") or 0):
            continue
        if s.one("SELECT 1 FROM presses WHERE u=?", (e["u"],)):
            s.set_setting("desk_seq", int(e["seq"]))
            continue
        q, err = e["d"], ""
        uid = (s.one("SELECT id FROM users WHERE id=?", (str(e.get("uid") or ""),)) or {}).get("id")
        try:
            core._PAST.d = {"u": e["u"], "late": True, "ts": e["ts"], "prices": q.get("prices"), "vno": q.get("vno"), "desk": q.get("shift"), "scan": q.get("scan")}
            s.db.execute("INSERT OR IGNORE INTO presses VALUES (?,?)", (e["u"], e["ts"]))       # both saved with the first thing it saves
            s.set_setting("desk_seq", int(e["seq"]), False)
            _write_down(s, e, q, uid, lock)
            s.db.commit()
            n += 1
        except Exception as x:
            s.db.rollback()
            err = str(x) or repr(x)
        finally:
            core._PAST.d = None
        if err:
            s.db.execute("INSERT OR IGNORE INTO presses VALUES (?,?)", (e["u"], e["ts"]))
            s.set_setting("desk_seq", int(e["seq"]))
            print("desk line:", e["kind"], err, flush=True)
            _stuck(s, e, q, err)
    return n


KINDS = {"open": "فتح درج", "sale": "فاتورة بيع", "buy": "سند شراء", "pay": "سداد دين", "move": "تحويل بين الأدراج", "moved": "استلام تحويل", "hand": "تسليم درج", "ok": "اعتماد درج",
         "void": "إلغاء فاتورة", "piece": "إضافة قطعة", "adder": "فتح إضافة القطع لموظف"}


def _stuck(s, e, q, why):
    import ops
    nm = (s.one("SELECT name FROM users WHERE id=?", (str(e.get("uid") or ""),)) or {}).get("name") or ""
    ops.notify(s, "till", "عملية من كاشير المتصفح لم تُحفظ في دفتر المحل", "%s %s · %s · %s · %s ر.ي\nالسبب: %s\nراجعها واكتبها يدوي." % (
        KINDS.get(e["kind"], "عملية"), (q.get("res") or {}).get("number") or q.get("number") or "", nm, e["ts"][:16],
        _money(float((q.get("res") or {}).get("total") or q.get("amount") or q.get("counted") or 0)), why))


def _write_down(s, e, q, uid, lock):
    import ledger
    import ops
    import till_off
    k, ts = e["kind"], e["ts"]
    if k == "book":                                # its operation came by itself
        return
    owner = s.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")["id"]
    nm = (s.one("SELECT name FROM users WHERE id=?", (uid,)) or {}).get("name") or "بائع"
    if k in ("sale", "buy"):
        live_ = uid and s.one("SELECT 1 FROM users WHERE id=? AND active=1", (uid,))
        a = _api_here(_A(s, lock), uid if live_ else owner)
        for code, p in (q.get("pieces") or {}).items():
            if p and not s.one("SELECT 1 FROM pieces WHERE code=?", (code,)):         # entered on the site a moment ago, and sold before this laptop heard of it
                s.add_piece(owner, p["type"], p["karat"], p["weight"], p["making_mode"], p["making_value"], s.main_branch_id(), p.get("category") or "new", None, "",
                            bool(p["show_online"]), p.get("title") or "", [], p.get("style") or "", p.get("occasion") or "", p.get("description") or "", code=code)
        x = {"a": q["a"], "res": q["res"], "pieces": q.get("pieces") or {}, "vno": q.get("vno"), "ts": ts, "uid": uid}
        r = (till_off._sale if k == "sale" else till_off._purchase)(None, {"name": "كاشير " + nm}, a, s, x)
        if not r.get("ok"):
            raise GoldError(r.get("error") or "")
        s.db.execute("UPDATE invoices SET cash_in=?, cash_out=?, user_id=? WHERE number=?", (q["res"].get("cash_in"), q["res"].get("cash_out"), uid or owner, q["res"]["number"]))
    elif k == "piece":
        _piece_in(s, uid if uid and s.one("SELECT 1 FROM users WHERE id=? AND active=1", (uid,)) else owner, q, quiet=True)      # the site already asked for its photos
    elif k == "adder":
        s.log(uid, "piece_open" if q["on"] else "piece_shut", "user", q["id"], {"name": q["name"]})
    elif k == "open":
        s.db.execute("INSERT INTO shifts (id,user_id,branch_id,opened_at,opening_cash,desk) VALUES (?,?,?,?,?,?)", (q["id"], uid or owner, s.main_branch_id(), ts, q["cash"], str(e.get("uid") or "")))
        if q.get("bk"):
            import book
            book.shift_opened(s, q["id"], {"id": str(e.get("uid") or ""), "name": nm}, q["bk"])
    elif k == "pay":
        if uid and s.one("SELECT 1 FROM users WHERE id=? AND active=1", (uid,)):
            ledger.receive(s, uid, q["phone"], q["amount"], "", q["how"])
        else:
            ledger.receive(s, owner, q["phone"], q["amount"], "", q["how"])
    elif k == "move":
        _move_in(s, ts, q)
    elif k == "moved":
        s.db.execute("UPDATE desk_moves SET state=?, done_ts=?, done_by=? WHERE id=?", ("ok" if q["ok"] else "no", ts, q["by"], q["id"]))
        import book
        x = s.one("SELECT * FROM desk_moves WHERE id=?", (q["id"],))
        if q["ok"] and x and book.on(s):
            book.moved(s, q["id"], {"id": uid or "", "name": q["by"]}, x["src"], x["dst"], x.get("cur") or "YER", x["amount"])
    elif k == "hand":
        sh = s.one("SELECT * FROM shifts WHERE id=?", (q["shift"],))
        if not sh:
            raise GoldError("الدرج غير موجود")
        here = ops.shift_numbers(s, dict(sh, closed_at=ts))["expected_now"]
        _hand_in(s, ts, q)
        s.log(uid, "shift_close", "shift", q["shift"], {"counted": q["counted"], "expected": q["expected"], "by": q["boss"] or nm})
        if abs(here - q["expected"]) >= 1 and not q.get("bk"):                       # the two books must agree to the riyal: if not, it is said, never hidden
            ops.notify(s, "till", "راجع درج " + nm, "المتوقع في الموقع %s وفي دفتر المحل %s. راجع فواتيره اليوم." % (_money(q["expected"]), _money(here)))
    elif k == "ok":
        s.db.execute("UPDATE shifts SET ok_at=?, ok_by=? WHERE id=?", (ts, q["by"], q["shift"]))
        if q.get("cur"):
            s.db.execute("UPDATE shifts SET cur=? WHERE id=?", (json.dumps(q["cur"], ensure_ascii=False), q["shift"]))
    elif k == "void":
        inv = s.one("SELECT status FROM invoices WHERE number=?", (q["number"],))
        if inv and inv["status"] == "void":
            return
        b = s.one("SELECT id FROM users WHERE id=? AND active=1 AND role IN ('owner','manager','accountant')", (q.get("uid") or "",))
        s.void_invoice(b["id"] if b else owner, q["number"], q["reason"])


_HERE = None


def _api_here(app, uid):
    global _HERE
    if _HERE is None:
        from app import Api
        _HERE = Api
    a = _HERE(app)
    a._uid = uid
    return a


def pull(app, rounds=8, timeout=20):
    """Everything the sellers did reaches this book now. False: the site can't be reached. Call it without the program's lock."""
    import sync_client
    for _ in range(rounds):
        r = sync_client.run_once(app.store, timeout=timeout, lock=app.lock, wait=30) or {}
        if not r.get("ok"):
            return False
        if not r.get("desk_more"):
            return True
    return False


_BEFORE = {"t": 0}


def before(app):
    """Before the second laptop's list is written on the main one (till_off.replay)."""
    if time.time() - _BEFORE["t"] < 5 or not on(app.store):
        return
    try:
        pull(app)
    except Exception as e:
        print("desk before:", repr(e), flush=True)
    _BEFORE["t"] = time.time()


def day_left(s):
    """For «نهاية اليوم»: whose drawers are still open, and whose wait for approval. None while the shop has one drawer."""
    if not on(s):
        return None
    x = s.q("SELECT u.name, h.closed_at FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.desk IS NOT NULL AND h.ok_at IS NULL ORDER BY h.opened_at")
    return {"open": [r["name"] for r in x if not r["closed_at"]], "wait": [r["name"] for r in x if r["closed_at"]]}


def day_check(s):
    if core.past().get("late") or not on(s):
        return
    x = s.q("SELECT u.name, h.closed_at FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.desk IS NOT NULL AND h.ok_at IS NULL ORDER BY h.opened_at")
    op, wt = [r["name"] for r in x if not r["closed_at"]], [r["name"] for r in x if r["closed_at"]]
    if op:
        raise GoldError("يجب تسليم الأدراج أولاً: " + "، ".join(op))
    if wt:
        raise GoldError("أدراج تنتظر موافقتك في «أدراج البائعين»: " + "، ".join(wt))
    if s.one("SELECT 1 FROM desk_moves WHERE state='wait'"):
        raise GoldError("يوجد مبلغ محوّل لم يُحسم. راجعه في «أدراج البائعين»")


def day_lines(s, day):
    """Each seller's day, for the closing report."""
    import ops
    by = {}
    for h in s.q("SELECT h.*, u.name FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.desk IS NOT NULL AND h.closed_at IS NOT NULL AND substr(h.opened_at,1,10)=? ORDER BY h.opened_at", (day,)):
        n, b = ops.shift_numbers(s, h), by.setdefault(h["desk"], {"name": h["name"], "n": 0, "a": 0.0, "g": 0.0, "d": 0.0, "m": 0.0})
        b["n"] += n["sales_n"]; b["a"] += n["sales_amount"]; b["g"] += n["grams"]; b["d"] += float(h["counted_cash"] or 0) - float(h["expected_cash"] or 0)
        b["m"] += (s.one("SELECT SUM(amount) a FROM desk_moves WHERE src=? AND dst IS NULL AND state='ok'", (h["id"],)) or {}).get("a") or 0
    if not by:
        return []
    out = ["أدراج البائعين:"] + ["• %s: %d فاتورة · %s ر.ي · %.2f جم · الدرج %s%s" % (b["name"], b["n"], _money(b["a"]), b["g"], _diff(b["d"]), " · سلّم للإدارة %s" % _money(b["m"]) if b["m"] else "")
                                  for b in by.values()]
    return out


def board(s):
    """«الأدراج»: open now, waiting for the owner's word, and those of today already approved."""
    import ops
    out = []
    for h in s.q("""SELECT h.*, u.name FROM shifts h JOIN users u ON u.id=h.user_id WHERE h.desk IS NOT NULL AND (h.ok_at IS NULL OR substr(h.closed_at,1,10)>=?)
                    ORDER BY (h.ok_at IS NOT NULL), (h.closed_at IS NOT NULL) DESC, h.opened_at""", (core.today().isoformat(),)):
        n = ops.shift_numbers(s, h)
        x = {"id": h["id"], "name": h["name"], "at": h["opened_at"], "closed": h["closed_at"] or "", "ok_by": h["ok_by"] or "", "note": h["note"] or "", "sales_n": n["sales_n"],
             "sales": n["sales_amount"], "grams": n["grams"], "drawer": {k: n["drawer"].get(k) for k in ("opening", "sales", "part", "debts", "buys", "moves")},
             "expected": h["expected_cash"] if h["closed_at"] else n["expected_now"], "counted": h["counted_cash"], "buys_other": n["drawer"]["buys_other"]}
        x["off"] = (s.one("""SELECT SUM(ii.making_discount) d FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE i.desk=? AND i.kind='sale' AND i.status='ok'""", (h["id"],)) or {}).get("d") or 0
        x["diff"] = round(float(h["counted_cash"] or 0) - float(h["expected_cash"] or 0)) if h["closed_at"] else None
        out.append(x)
    mv = s.q("""SELECT m.*, us.name src_name, ud.name dst_name FROM desk_moves m LEFT JOIN shifts a ON a.id=m.src LEFT JOIN users us ON us.id=a.user_id
                LEFT JOIN shifts b ON b.id=m.dst LEFT JOIN users ud ON ud.id=b.user_id WHERE m.state='wait' OR substr(m.ts,1,10)>=? ORDER BY (m.state='wait') DESC, m.ts DESC LIMIT 40""", (core.today().isoformat(),))
    return {"desks": out, "moves": mv}
