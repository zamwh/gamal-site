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


def pic_path(store, server_number):
    """The electronic invoice picture the shop program made and sent with the sale (the server needs no picture library)."""
    n = re.sub(r"[^A-Za-z0-9-]", "", str(server_number or ""))[:30]
    return os.path.join(store.base_dir, "inv_pics", n + ".png") if n else ""


def stored_pic(store, server_number):
    p = pic_path(store, server_number)
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


def keep_pic(store, server_number, raw):
    if not raw or raw[:8] != b"\x89PNG\r\n\x1a\n" or len(raw) > 1_500_000:
        return False
    p = pic_path(store, server_number)
    if not p:
        return False
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    os.replace(tmp, p)
    return True
