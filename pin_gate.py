"""The 6-digit number before the admin panel's user name and password (Dec 2026).

Without it, twenty wrong passwords from anywhere kept the owner himself out for 15 minutes. Now nobody reaches the password without the
number, and a wrong number never locks an account: it only makes that address wait (1 minute after five, growing to 5). The owner sets
the number in Telegram; it is kept hashed like a password. A right number gives a pass of 10 minutes, kept on the server."""
import hmac
import re
import secrets
import threading
import time

import core
from core import GoldError

PASS_TTL, TRIES, ALERT = 600, 5, 15          # seconds a pass lives; wrong numbers before waiting; wrong numbers in an hour for one alert
WAITS = (60, 120, 180, 300)
_L = threading.Lock()
_PASS = {}                                   # pass -> until
_BAD = {}                                    # address -> [wrong numbers, wait until, last]
_HOUR = []                                   # times of every wrong number, from everywhere
_TOLD = [0.0]


def is_set(store):
    return bool((store.setting("admin_pin", {}) or {}).get("h"))


def set_pin(store, pin):
    pin = core.to_digits(pin) if hasattr(core, "to_digits") else _digits(pin)
    if not re.fullmatch(r"\d{6}", pin):
        raise GoldError("لازم 6 أرقام بالضبط")
    if len(set(pin)) < 3 or pin in "01234567890" or pin in "09876543210":
        raise GoldError("الرقم سهل التخمين. اختر أرقام مو متسلسلة ولا مكررة")
    salt = secrets.token_hex(16)
    store.set_setting("admin_pin", {"h": core._hash_pw(pin, salt), "s": salt, "ts": core.now()})
    store.db.commit()
    with _L:                                 # the old number's passes end with it
        _PASS.clear()
        _BAD.clear()


def _digits(x):
    return re.sub(r"\s", "", str(x or "").translate({**{0x660 + i: str(i) for i in range(10)}, **{0x6F0 + i: str(i) for i in range(10)}}))


def wait_left(ip):
    b = _BAD.get(ip)
    return max(0, int(b[1] - time.time()) + 1) if b and b[1] > time.time() else 0


def enter(app, ip, pin):
    """The number typed on the panel's first screen. Returns a pass, or raises what to show."""
    now = time.time()
    with _L:
        for k in [k for k, v in _BAD.items() if now - v[2] > 3600]:
            _BAD.pop(k)
        left = wait_left(ip)
        if left:
            raise GoldError("انتظر %s ثم جرّب" % (("%d ثانية" % left) if left < 60 else ("%d دقيقة" % ((left + 59) // 60))))
        # counted before the check, so many tries sent at the same moment can't pass together; a right one gives it back
        b = _BAD.setdefault(ip, [0, 0.0, now])
        b[0] += 1
        b[2] = now
        if b[0] >= TRIES:
            b[1] = now + WAITS[min(b[0] - TRIES, len(WAITS) - 1)]
    with app.lock:
        c = app.store.setting("admin_pin", {}) or {}
    if c.get("h") and hmac.compare_digest(c["h"], core._hash_pw(_digits(pin), c["s"])):
        tok = secrets.token_urlsafe(32)
        with _L:
            _BAD.pop(ip, None)
            for k in [k for k, v in _PASS.items() if v < now]:
                _PASS.pop(k)
            _PASS[tok] = now + PASS_TTL
        return tok
    with _L:
        _HOUR[:] = [t for t in _HOUR if now - t < 3600] + [now]
        tell = len(_HOUR) >= ALERT and now - _TOLD[0] > 3600
        if tell:
            _TOLD[0] = now
        left = wait_left(ip)
    if tell:
        try:
            import guard
            guard.owner_card("🛡️ أحد يجرب أرقام غلط على لوحة الإدارة (%d مرة خلال ساعة). ما دخل، وحسابك ما انقفل.\n"
                             "لو تبغى تغيّر الرقم: ⚙️ التحكم ← 🩺 ← 🔑" % len(_HOUR), None, app)
        except Exception as e:
            print("pin alert:", type(e).__name__, flush=True)
    raise GoldError("الرقم غير صحيح" + (". انتظر دقيقة ثم جرّب" if 0 < left <= 61 else ". انتظر %d دقائق ثم جرّب" % ((left + 59) // 60) if left else ""))


def passed(cookie_header):
    m = re.search(r"gm_pin=([A-Za-z0-9_-]{20,80})", cookie_header or "")
    return bool(m) and _PASS.get(m.group(1), 0) > time.time()
