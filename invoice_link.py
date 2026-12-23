"""The invoice link a customer gets on WhatsApp (Dec 2026): https://<shop site>/i/<invoice number>/<signature>.

The signature is made from the branch's key (the same key the shop program and the server already share for the sales
sync), so nobody can open another customer's invoice by changing the number, and nothing new has to be stored."""
import hashlib
import hmac
import os
import re


def sig(key, number):
    return hmac.new(str(key).encode(), ("inv:" + str(number)).encode(), hashlib.sha256).hexdigest()[:12]


def url(base, key, number):
    return "%s/i/%s/%s" % (base.rstrip("/"), number, sig(key, number))


def check(keys, number, s):
    """True when `s` is the signature of `number` under one of the branch keys."""
    return any(k and hmac.compare_digest(sig(k, number), str(s or "")) for k in keys)


def cert_sig(key, codes):
    """The signature of a certificate link (/c/<codes>/<signature>), made and checked like the invoice's."""
    return hmac.new(str(key).encode(), ("cert:" + str(codes).strip().upper()).encode(), hashlib.sha256).hexdigest()[:12]


def cert_check(keys, codes, s):
    return any(k and hmac.compare_digest(cert_sig(k, codes), str(s or "").lower()) for k in keys)


def cert_key(store):
    """The key this program signs with: the shop computer's own link key, or one of the server's."""
    import live_lock
    return str((store.setting("sync", {}) or {}).get("key") or next(iter(live_lock.link_keys(store)), "") or "")


def find(store, number):
    """On the server: the invoice behind a number — the shop program's number (its sale came through the sync, «A-DS000012»)
    or the server's own. Returns the invoice with the number the customer has on paper, or None."""
    number = str(number or "").strip().upper()[:30]
    if not number:
        return None
    srv = None
    try:      # the shop's sale is named «<prefix>-DS000012-<id>» (older ones «A-DS000012»)
        row = store.one("SELECT invoice FROM pos_refs WHERE ref LIKE ? OR ref LIKE ? ORDER BY ts DESC LIMIT 1",
                        ("%-" + number, "%-" + number + "-%"))
        srv = row["invoice"] if row else None
    except Exception:
        srv = None
    try:
        inv = store.invoice(srv or number)
    except Exception:
        return None
    inv = dict(inv)
    if srv:
        inv["number"] = number
        inv["server_number"] = srv
    return inv


def shop_number(store, server_number):
    """The number on the customer's paper for a server invoice (the shop program's number when the sale came from it)."""
    try:
        row = store.one("SELECT ref FROM pos_refs WHERE invoice=? ORDER BY ts DESC LIMIT 1", (server_number,))
    except Exception:
        row = None
    m = re.search(r"(?:^|-)([A-Z]{1,6}\d{3,})(?=-|$)", (row["ref"] or "") if row else "")
    return m.group(1) if m else server_number


def branch_key(store, branch_id):
    return str((store.setting("pos_keys", {}) or {}).get(str(branch_id)) or "")


def archive_file(p, inv):
    """The shop's saved PDF of this invoice, or None when it must be made. Numbers start again after a reset or a new
    install, so a file with the same number made BEFORE this invoice belongs to an older invoice: it is kept beside, under
    another name (never deleted), and the caller makes the right one (Dec 2026: the customer's «تحميل» opened an old one)."""
    import datetime
    try:
        made = os.path.getmtime(p)
    except OSError:
        return None
    try:
        born = datetime.datetime.fromisoformat(str(inv.get("created_at") or "")[:19]).timestamp()
    except ValueError:
        born = 0
    if made >= born - 120:                 # made with or after the invoice (two minutes for a slow first save)
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError:
            return None
    old = "%s قديمة %s.pdf" % (p[:-4], datetime.datetime.fromtimestamp(made).strftime("%Y%m%d-%H%M%S"))
    try:
        os.replace(p, old)
    except OSError:
        pass
    return None


KEEP_DAYS = 60         # the server keeps each electronic invoice this long (owner, Dec 2026); the shop computer keeps them all


def pic_path(store, server_number, ext="png"):
    """The electronic invoice file (picture or PDF) the shop program made and sent with the sale."""
    n = re.sub(r"[^A-Za-z0-9-]", "", str(server_number or ""))[:30]
    return os.path.join(store.base_dir, "inv_pics", n + "." + ("pdf" if ext == "pdf" else "png")) if n else ""


def stored_pic(store, server_number, ext="png"):
    p = pic_path(store, server_number, ext)
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


def keep_pic(store, server_number, raw, ext="png"):
    ok = raw and len(raw) <= 3_000_000 and (raw[:8] == b"\x89PNG\r\n\x1a\n" if ext == "png" else raw[:5] == b"%PDF-")
    p = pic_path(store, server_number, ext)
    if not ok or not p:
        return False
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    os.replace(tmp, p)
    return True


MAX_BYTES = 2_000_000_000   # a hard ceiling for the kept files whatever happens (about 2 GB; normal use stays far below)


def prune(store, days=KEEP_DAYS, now=None, max_bytes=MAX_BYTES):
    """Strict clean-up (at start and daily): files older than `days` go, half-written leftovers go, and if the folder is
    ever above `max_bytes` the oldest go until it is under. Returns how many files went."""
    import time
    d = os.path.join(store.base_dir, "inv_pics")
    t = now or time.time()
    cut = t - days * 86400
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    n, live = 0, []
    for f in names:
        p = os.path.join(d, f)
        try:
            if not os.path.isfile(p):
                continue
            m = os.path.getmtime(p)
            if m < cut or (f.endswith(".tmp") and m < t - 3600) or not f.endswith((".png", ".pdf", ".tmp")):
                os.remove(p)
                n += 1
            elif not f.endswith(".tmp"):
                live.append((m, os.path.getsize(p), p))
        except OSError:
            pass
    total = sum(x[1] for x in live)
    for m, size, p in sorted(live):
        if total <= max_bytes:
            break
        try:
            os.remove(p)
            total -= size
            n += 1
        except OSError:
            pass
    return n


def customer_url(store, server_number, number):
    """The link the customer gets: signed with the key of the branch the sale came from (any branch key opens it)."""
    key = ""
    try:
        row = store.one("SELECT branch_id FROM pos_refs WHERE invoice=? LIMIT 1", (server_number,))
        key = branch_key(store, row["branch_id"]) if row else ""
    except Exception:
        key = ""
    if not key:
        import live_lock
        keys = live_lock.link_keys(store)
        key = keys[0] if keys else str(store.setting("secret", "") or "")
    import core
    return url(core.SITE_DEFAULT, key, number)
