"""Entering the real (live) mode from a shop computer (Dec 2026): a 6-digit code to the owner's Telegram, and one live computer only.

The computer asks (ask) → the owner gets a code, good once and for 10 minutes, for that computer only → it is typed in the program
(enter) → the server moves to the real book if it is still on the trial (golive.py), and the computer is written down as THE live
computer with a key of its own. From then on every other computer is refused, no code is sent, and the owner is told; he can let one
more computer in («💻 الجهاز الحقيقي» in Telegram), or remove one. Other computers stay on the trial and still get the updates.

The list of live computers is kept in the real book (live.db), so it is in every backup and is respected also while the server is
back on the trial. Codes are never kept in plain text."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import json
import threading
import time

import core
from core import GoldError

CODE_TTL = 600            # a code is good for 10 minutes
WINDOW = 1800             # «السماح بجهاز حقيقي جديد»: 30 minutes
TRIES, LOCK = 5, 1800     # five wrong codes: 30 minutes without trying
SKIP = {"live_codes", "live_fail", "live_asks", "live_notes"}     # working state, never carried to another book (golive.py)
LOCKED = "الوضع الحقيقي مغلق على جهاز المحل، هذا الجهاز للتجربة"


# ---------------------------------------------------------------- the real book, wherever the server is now
class _Book:
    """Settings of the real book: through the open store when the server is live, straight from live.db while it is on the trial."""
    def __init__(self, store):
        self.s = store
        self.path = os.path.join(store.base_dir, "live.db")
        self.there = store.mode == "live" or os.path.exists(self.path)

    def _do(self, fn):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            r = fn(db)
            db.commit()
            return r
        finally:
            db.close()

    def get(self, key, default):
        if self.s.mode == "live":
            return self.s.setting(key, default) or default
        if not self.there:
            return default
        r = self._do(lambda db: db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone())
        return (json.loads(r[0]) if r else None) or default

    def put(self, key, value):
        if self.s.mode == "live":
            self.s.set_setting(key, value)
            self.s.db.commit()
        else:
            self._do(lambda db: db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value))))

    def branch(self):
        if self.s.mode == "live":
            return str(self.s.branches()[0]["id"])
        return str(self._do(lambda db: db.execute("SELECT id FROM branches ORDER BY rowid LIMIT 1").fetchone())[0])


def computers(store):
    """Every computer ever let into the real book: {id: {name, ts, on, key, ...}}."""
    return dict(_Book(store).get("live_pcs", {}))


def window(store):
    w = _Book(store).get("live_open", {})
    return w if float(w.get("until") or 0) > time.time() else {}


def branch_of(store, key):
    """The branch of a live computer's key, or None. On the real book no other key opens anything."""
    for r in (store.setting("live_pcs", {}) or {}).values():
        if r.get("on") and key and hmac.compare_digest(str(r["key"]), str(key)):
            return r["branch"]
    return None


def link_keys(store):
    """Keys that may have signed a customer's invoice link: a removed computer's invoices still open."""
    out = [k for k in (store.setting("pos_keys", {}) or {}).values() if k]
    for r in (store.setting("live_pcs", {}) or {}).values():
        out += [r["key"]] + list(r.get("old") or [])
    out += [r["k"] for r in (store.setting("till_keys", {}) or {}).values() if r.get("k")]      # links sent from a second laptop (till_off.py)
    return out


# ---------------------------------------------------------------- the computer's side of the talk
def _sha(x):
    return hashlib.sha256(str(x or "").encode()).hexdigest()


def _name(n):
    return re.sub(r"[\x00-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]", " ", str(n or "")).strip()[:40] or "بدون اسم"


def _who(store, data):
    """(id, its record in the real book or None). Someone else's id without its secret gets nothing."""
    pid = str(data.get("pid") or "")
    if not re.fullmatch(r"[0-9a-f]{12}", pid) or len(str(data.get("secret") or "")) < 20:
        raise GoldError("طلب غير صالح")
    rec = computers(store).get(pid)
    if rec and not hmac.compare_digest(rec["h"], _sha(data.get("secret"))):
        raise GoldError("طلب غير صالح")
    return pid, rec


def _shut(store, pid):
    """True when this computer may not get in: the real book has (or had) its computer and the owner opened no window."""
    pcs = computers(store)
    return bool(pcs) and not window(store)


def _held(store, pid, ip):
    """Minutes left of the pause after five wrong codes (this computer or this internet address), or 0."""
    f, now = store.setting("live_fail", {}) or {}, time.time()
    left = max([float((f.get(k) or {}).get("lock") or 0) - now for k in ("p:" + pid, "i:" + _sha(ip)[:16])])
    return int(left // 60) + 1 if left > 0 else 0


def _wrong(store, pid, ip):
    """One more wrong code. True when it closes the door for 30 minutes."""
    now = time.time()
    f = {k: v for k, v in (store.setting("live_fail", {}) or {}).items() if now - float(v.get("ts") or 0) < 3600 or float(v.get("lock") or 0) > now}
    shut = False
    for k in ("p:" + pid, "i:" + _sha(ip)[:16]):
        v = dict(f.get(k) or {"n": 0})
        v["n"] = int(v.get("n") or 0) + 1
        v["ts"] = now
        if v["n"] >= TRIES:
            v["n"], v["lock"], shut = 0, now + LOCK, True
        f[k] = v
    store.set_setting("live_fail", f)
    return shut


def _count(store, kind, key, every, most, hour=3600):
    """A small meter kept with the book: False when `key` did this less than `every` seconds ago, or everybody together did it
    `most` times this hour (nobody can flood the owner's Telegram)."""
    now = time.time()
    rows = [r for r in (store.setting(kind, []) or []) if now - r[1] < hour]
    if len(rows) >= most or any(r[0] == key and now - r[1] < every for r in rows):
        return False
    store.set_setting(kind, rows + [[key, now]])
    store.db.commit()
    return True


def _owner(app, text):
    """A plain message to the owner's own chat. True when Telegram took it."""
    b = getattr(app, "bot", None)
    with app.lock:
        c = app.store.setting("telegram", {}) or {}
    chats = list((c.get("staff") or {}).keys())[:1]
    if b is None or not c.get("token") or not chats:
        return False
    try:
        r = b.call(c["token"], "sendMessage", {"chat_id": chats[0], "text": text, "disable_web_page_preview": True})
        return not (isinstance(r, dict) and r.get("ok") is False)
    except Exception as e:
        print("live code telegram:", type(e).__name__, flush=True)
        return False


def _later(app, text):
    threading.Thread(target=_owner, args=(app, text), daemon=True).start()


def _refuse(app, pid, name):
    if _count(app.store, "live_notes", pid, 600, 10):
        _later(app, f"⛔ جهاز آخر حاول يدخل الوضع الحقيقي ورُفض.\nالجهاز: {name}\nالوقت: {core.now()[:16]}\n\n"
                    "لم يُرسل له رمز. إذا هذا جهاز جديد للمحل: ⚙️ التحكم ← 🩺 ← 🔧 ← «💻 الجهاز الحقيقي» ← «السماح بجهاز حقيقي جديد».")
    return {"status": "locked", "msg": LOCKED}


def ask(app, data, ip):
    """«الانتقال للوضع الحقيقي» pressed on a computer. {"status": "on"} (already the live computer) | "locked" | "code" (sent)."""
    with app.lock:
        s = app.store
        pid, rec = _who(s, data)
        name = _name(data.get("name"))
        if rec and rec.get("on"):
            return {"status": "on"}
        if _shut(s, pid):
            return _refuse(app, pid, name)
        m = _held(s, pid, ip)
        if m:
            raise GoldError(f"محاولات خطأ كثيرة. حاول بعد {m} دقيقة")
        net = _sha(ip)[:16]
        if sum(1 for r in (s.setting("live_asks", []) or []) if r[0] == net and time.time() - r[1] < 3600) >= 8:
            raise GoldError("طُلبت رموز كثيرة. حاول بعد ساعة")
        if not _count(s, "live_asks", pid, 45, 60) or not _count(s, "live_asks", net, 0, 60):
            raise GoldError("طُلب رمز قبل قليل. انتظر دقيقة وحاول")
        code, salt = f"{secrets.randbelow(1000000):06d}", secrets.token_hex(8)
        codes = {k: v for k, v in (s.setting("live_codes", {}) or {}).items() if time.time() - v["ts"] < CODE_TTL}
        codes[pid] = {"h": core._hash_pw(code, salt), "s": salt, "ts": time.time(), "sec": _sha(data.get("secret")), "name": name,
                      "win": window(s).get("id") or ""}                  # a new request replaces this computer's earlier code
        s.set_setting("live_codes", codes)
        s.db.commit()
        trial = s.mode == "demo"
    ok = _owner(app, f"🔐 رمز الوضع الحقيقي: {code}\n\nالجهاز: {name}\nالوقت: {core.now()[:16]}\nصالح 10 دقائق ولمرة واحدة، ولهذا الجهاز فقط.\n\n"
                + ("بعد كتابته ينتقل الموقع للبيانات الحقيقية وتختفي منه القطع التجريبية.\n" if trial else "")
                + "إذا لم تطلبه أنت أو المحل، لا تعطه أحداً.")
    if not ok:
        with app.lock:
            codes = dict(app.store.setting("live_codes", {}) or {})
            codes.pop(pid, None)
            app.store.set_setting("live_codes", codes)
            app.store.db.commit()
        raise GoldError("تعذّر إرسال الرمز إلى تليجرام المالك. حاول بعد قليل")
    return {"status": "code"}


def _record(store, pid, sec, name, win):
    """Written in the real book: this computer is the live one, with a key and a letter of its own; the owner's window closes."""
    b = _Book(store)
    pcs = dict(b.get("live_pcs", {}))
    old = pcs.get(pid) or {}
    used = {r.get("prefix") for r in pcs.values()} | set(b.get("pos_prefixes_used", []))
    prefix = old.get("prefix") or next((c for c in "ABCEFHJKLMNPRSTUVWXYZ" if c not in used), "")
    pcs[pid] = {"h": sec, "name": name, "ts": core.now(), "on": True, "key": "gm_" + secrets.token_urlsafe(24), "prefix": prefix,
                "branch": b.branch(), "old": (list(old.get("old") or []) + ([old["key"]] if old.get("key") else []))[-5:]}
    b.put("live_pcs", pcs)
    b.put("pos_prefixes_used", sorted((used | {prefix}) - {None, ""}))
    if win:
        b.put("live_open", {})


def enter(app, data, ip):
    """The code typed in the program. {"status": "on"} when it is right; the server restarts by itself if it was on the trial."""
    note = None
    with app.lock:
        s = app.store
        pid, rec = _who(s, data)
        if rec and rec.get("on"):
            return {"status": "on"}
        m = _held(s, pid, ip)
        if m:
            raise GoldError(f"محاولات خطأ كثيرة. حاول بعد {m} دقيقة")
        codes = dict(s.setting("live_codes", {}) or {})
        c = codes.get(pid)
        if not c or not hmac.compare_digest(c["sec"], _sha(data.get("secret"))):
            raise GoldError("لا يوجد رمز يعمل لهذا الجهاز. اطلب رمز جديد")
        if time.time() - c["ts"] > CODE_TTL:
            codes.pop(pid)
            s.set_setting("live_codes", codes)
            s.db.commit()
            raise GoldError("الرمز انتهى. اطلب رمز جديد")
        w = _Book(s).get("live_open", {})
        if computers(s) and not (c["win"] and c["win"] == w.get("id")):     # another computer got in meanwhile
            codes.pop(pid)
            s.set_setting("live_codes", codes)
            s.db.commit()
            return _refuse(app, pid, c["name"])
        typed = str(data.get("code") or "").translate({**{0x660 + i: str(i) for i in range(10)}, **{0x6F0 + i: str(i) for i in range(10)}}).strip()
        if not hmac.compare_digest(c["h"], core._hash_pw(typed, c["s"])):
            shut = _wrong(s, pid, ip)
            if shut:
                codes.pop(pid)
                s.set_setting("live_codes", codes)
            s.db.commit()
            if shut:
                _later(app, f"🚨 5 رموز خطأ للدخول للوضع الحقيقي.\nالجهاز: {c['name']}\nالوقت: {core.now()[:16]}\n\nوقفته نصف ساعة. إذا لم تكونوا أنتم، لا تعطوا الرمز أحد.")
                raise GoldError("خمس محاولات خطأ. حاول بعد 30 دقيقة")
            raise GoldError("الرمز غير صحيح")
        # right: used up, whatever happens next
        codes.pop(pid)
        s.set_setting("live_codes", codes)
        s.set_setting("live_fail", {k: v for k, v in (s.setting("live_fail", {}) or {}).items() if k not in ("p:" + pid, "i:" + _sha(ip)[:16])})
        s.db.commit()
        rec = lambda: _record(s, pid, c["sec"], c["name"], c["win"])
        moved, bk = s.mode == "demo", None
        if moved:
            import golive
            _, bk = golive.go_live(app, ready=rec)       # written in the real book before the server is marked live
        else:
            rec()
        note = (f"✅ دخل الوضع الحقيقي.\nالجهاز الحقيقي: {c['name']}\nالوقت: {core.now()[:16]}\n\nمن الآن أي جهاز آخر لا يستطيع الدخول."
                + ("\n\nالموقع يعيد تشغيل نفسه ويرجع خلال دقيقة على الحقيقي. بعدها: «⚙️ التحكم» ← «🔑 كلمة سر لوحة التحكم» وضع كلمة سر جديدة، "
                   "القديمة لا تعمل في الحقيقي.\nبيانات التجربة محفوظة كما هي." if moved else "")
                + ("\n\n" + app.golive_warn if moved and getattr(app, "golive_warn", "") else ""))

    def after():
        _owner(app, note)
        if moved:
            try:
                with app.lock:
                    c_ = app.store.setting("telegram", {}) or {}
                chat = next(iter(c_.get("staff") or {}), None)
                if bk and chat and c_.get("token") and getattr(app, "bot", None):
                    app.bot.upload(c_["token"], "sendDocument", {"chat_id": str(chat), "caption": "💾 نسخة احتياطية من بيانات التجربة قبل التحويل."}, {"document": bk})
            except Exception as e:
                print("live backup:", type(e).__name__, flush=True)
            import control
            control.restart_later()
    threading.Thread(target=after, daemon=True).start()
    return {"status": "on"}


def state(store, data):
    """A computer in the real mode asks what it is: "on" with its key, "soon" (the server is not on the real book now), "no"."""
    pid, rec = _who(store, data)
    if not rec or not rec.get("on"):
        return {"status": "no"}
    if store.mode != "live":
        return {"status": "soon"}
    return {"status": "on", "key": rec["key"], "prefix": rec.get("prefix") or ""}


# ---------------------------------------------------------------- the owner's page in Telegram
def view(app):
    s = app.store
    with app.lock:
        on = [(k, r) for k, r in computers(s).items() if r.get("on")]
        any_, w, live = bool(computers(s)), window(s), s.mode == "live"
    if not any_:
        return ("💻 الجهاز الحقيقي\n\nلا يوجد جهاز حتى الآن. أول جهاز تكتب فيه الرمز يصبح هو جهاز المحل الحقيقي.\n\n"
                "الطريقة: في جهاز المحل اضغط «الانتقال للوضع الحقيقي»، ويصلك الرمز هنا.", [])
    t = "💻 الجهاز الحقيقي\n\n" + ("\n".join(f"• {r['name']} (من {r['ts'][:16]})" for _, r in on) or "أُزيل الجهاز، ولا يوجد جهاز حقيقي الآن.")
    if not live:
        t += "\n\nالموقع الآن على التجربة."
    if w:
        t += f"\n\n🔓 مسموح لجهاز واحد جديد، باقي {int((w['until'] - time.time()) // 60) + 1} دقيقة. يدخل بالرمز مثل الأول."
        rows = [[{"text": "🔒 إلغاء السماح", "callback_data": "c:lcz"}]]
    else:
        t += "\n\n🔒 مغلق: أي جهاز آخر يُرفض ويصلك تنبيه."
        rows = [[{"text": "السماح بجهاز حقيقي جديد", "callback_data": "c:lca"}]]
    return t, rows + [[{"text": f"❌ إزالة {r['name']}", "callback_data": "c:lcr:" + k}] for k, r in on]


def press(app, text):
    """A button of the page (owner only, checked by the bot). Returns (text, rows)."""
    s = app.store
    if text == "c:lca":
        return ("⚠️ متأكد؟ يُفتح القفل 30 دقيقة لجهاز واحد فقط، ويحتاج الرمز الذي يصلك هنا.\nالجهاز الحقيقي الحالي يبقى يعمل.",
                [[{"text": "نعم، اسمح لجهاز واحد", "callback_data": "c:lcy"}]])
    if text.startswith("c:lcr:"):
        r = computers(s).get(text[6:])
        if r and r.get("on"):
            return (f"⚠️ متأكد من إزالة «{r['name']}»؟ يوقف يرسل ويستقبل من الموقع مباشرة. بياناته تبقى محفوظة عنده، وروابط فواتيره تبقى تفتح للعملاء.",
                    [[{"text": "نعم، أزله", "callback_data": "c:lcx:" + text[6:]}]])
    with app.lock:
        b = _Book(s)
        if text == "c:lcy" and computers(s):
            b.put("live_open", {"id": secrets.token_hex(6), "until": time.time() + WINDOW})
        elif text == "c:lcz" and b.there:
            b.put("live_open", {})
        elif text.startswith("c:lcx:"):
            pcs = computers(s)
            if text[6:] in pcs:
                pcs[text[6:]]["on"] = False
                b.put("live_pcs", pcs)
    return view(app)
