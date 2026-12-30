"""Branch POS ↔ server sync.

The shop POS (.exe) sells offline in each branch and keeps a queue. When the network is there it calls
POST /api/pos/sync with its branch key. The server — the single source of truth — applies every queued sale
in one place, so a piece can only be sold once across the three branches and the website. It answers with the
current stock and gold price, so every branch and the site see the same thing.

Conflicts (the same piece sold offline in two branches) are never silently dropped: the second sale is returned
as a conflict and logged for the accountant.
"""
import time
import re
import hashlib
import hmac
import secrets

import core
from core import GoldError


def keys(store, owner_id):
    """One key per branch, created on first use; only the owner sees them (admin → settings)."""
    k = dict(store.setting("pos_keys", {}) or {})
    changed = False
    for b in store.branches():
        if str(b["id"]) not in k:
            k[str(b["id"])] = "gm_" + secrets.token_urlsafe(24)
            changed = True
    if changed:
        store.set_setting("pos_keys", k)
        store.log(owner_id, "pos_keys_created", "settings", None, {})
        store.db.commit()
    return [{"branch_id": b["id"], "branch": b["name"], "key": k[str(b["id"])]} for b in store.branches()]


def _branch_for(store, key):
    import till_relay
    sec = till_relay.second_of(store, key)            # a second laptop's own key: good while its main laptop has it and is good itself
    if sec:
        if not sec["on"]:
            raise GoldError("هذا اللابتوب انفصل من المحل")
        key = sec["of"]
    if store.mode == "live":              # the real book: only the computers let in with the owner's code (live_lock.py)
        import live_lock
        bid = live_lock.branch_of(store, key)
        if bid is None:
            raise GoldError("هذا الجهاز مو مربوط بالوضع الحقيقي")
        return bid
    for bid, k in (store.setting("pos_keys", {}) or {}).items():
        if key and hmac.compare_digest(str(k), str(key)):
            return bid
    raise GoldError("مفتاح الربط غير صحيح")


def _branch_user(store, branch_id):
    """A dedicated system seller per branch, so every synced sale is traceable to its branch."""
    name = f"pos_branch_{branch_id}"
    u = store.one("SELECT id, name FROM users WHERE username=?", (name,))
    if u:
        if "فرع" in (u["name"] or "") and len(store.branches()) <= 1:      # one shop: no branch in the name on invoices
            store.db.execute("UPDATE users SET name='برنامج المحل' WHERE id=?", (u["id"],)); store.db.commit()
        return u["id"]
    owner = store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
    store.create_user(name, "برنامج المحل" if len(store.branches()) <= 1 else f"برنامج المحل — فرع {branch_id}", "seller", secrets.token_urlsafe(18), branch_id, by=owner)
    return store.one("SELECT id FROM users WHERE username=?", (name,))["id"]


def _apply_show(store, code, sh, keep_new=False):
    import re as _re
    d = lambda v: v if isinstance(v, str) and _re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else None
    nu = d(sh.get("new_until"))
    if nu is None and keep_new:          # a new piece from the POS with no date: it keeps its «وصل حديثاً» days
        nu = (store.one("SELECT new_until FROM pieces WHERE code=?", (code,)) or {"new_until": None})["new_until"]
    store.db.execute("UPDATE pieces SET new_until=?, featured=?, featured_until=? WHERE code=?",
                     (nu, 1 if sh.get("featured") else 0, d(sh.get("featured_until")), code))
    store.db.commit()


def _refs_table(store):
    store.db.execute("CREATE TABLE IF NOT EXISTS pos_refs (ref TEXT PRIMARY KEY, invoice TEXT, branch TEXT, ts TEXT)")


def _invoice_codes(store, number):
    return {r["code"] for r in store.q("""SELECT p.code FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                                           JOIN pieces p ON p.id=ii.piece_id WHERE i.number=?""", (number,))}


def _server_invoice(store, ref, codes):
    """The server's invoice for a sale the shop sent earlier, or None. Old refs («A-DS000001») were reused after a reset or a new
    install, so an old match counts only when that invoice still exists and holds the same pieces."""
    _refs_table(store)
    row = store.one("SELECT invoice FROM pos_refs WHERE ref=?", (ref,))
    cands = [row["invoice"]] if row and row["invoice"] else []
    for a in store.q("SELECT details FROM audit WHERE action='pos_sale' AND details LIKE ? ORDER BY id DESC LIMIT 5", (f'%"ref": "{ref}"%',)):
        try:
            cands.append(__import__("json").loads(a["details"]).get("invoice"))
        except Exception:
            pass
    for num in cands:
        if num and store.one("SELECT 1 FROM invoices WHERE number=?", (num,)) and set(codes) <= _invoice_codes(store, num):
            return num
    return None


def _known_sale(store, ref, codes):
    return _server_invoice(store, ref, codes) is not None


def _owner(store):
    return store.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")["id"]


def _tell_owner(store, title, body=""):
    try:
        import ops
        ops.notify(store, "sync", title, body)
    except Exception as e:
        print("sync notice:", e, flush=True)


def _apply_dues(store, dues):
    """The POS's list of debts with a last day to pay (the whole list every round). Reminder marks stay with a debt while its date is the same."""
    __import__("dues")._table(store)
    keep = []
    for d in (dues or [])[:300]:
        try:
            key, phone, due = str(d["key"])[:60], re.sub(r"\D", "", str(d["phone"]))[:20], str(d["due"])[:10]
            if not key or len(phone) < 7 or not re.match(r"^\d{4}-\d{2}-\d{2}$", due):
                continue
            old = store.one("SELECT due FROM pos_dues WHERE key=?", (key,))
            if old and old["due"] != due:                      # the date moved: the reminders start over
                store.db.execute("DELETE FROM pos_dues WHERE key=?", (key,)); old = None
            if old:
                store.db.execute("UPDATE pos_dues SET phone=?, name=?, amount=?, owed=? WHERE key=?",
                                 (phone, str(d.get("name") or "")[:80], float(d.get("amount") or 0), float(d.get("owed") or 0), key))
            else:
                store.db.execute("INSERT INTO pos_dues (key,phone,name,due,amount,owed) VALUES (?,?,?,?,?,?)",
                                 (key, phone, str(d.get("name") or "")[:80], due, float(d.get("amount") or 0), float(d.get("owed") or 0)))
            keep.append(key)
        except Exception:
            continue
    if keep:
        store.db.execute("DELETE FROM pos_dues WHERE key NOT IN (%s)" % ",".join("?" * len(keep)), keep)
    else:
        store.db.execute("DELETE FROM pos_dues")
    store.db.commit()


def _apply_voids(store, uid, voids):
    """A sale cancelled in the shop after it reached the server: the server cancels its copy and the piece is on sale again."""
    done = []
    for v in voids[:50]:
        ref = str(v.get("ref", ""))[:60]
        codes = [str(c).strip().upper() for c in (v.get("codes") or [])][:30]
        try:
            num = _server_invoice(store, ref, codes) if codes else None
            if num:
                inv = store.invoice(num)
                if inv["status"] != "void":
                    store.void_invoice(_owner(store), num, (str(v.get("reason") or "").strip() or "إلغاء من برنامج المحل")[:200])
        except Exception as e:
            print("pos void:", ref, e, flush=True)
        done.append(ref)                  # found or not, the shop stops sending it
    return done


def _settle_sale(store, uid, branch_id, ref, codes, s):
    """A sale made in the shop has already happened: the piece left the counter. The server records it, whatever its own state
    says, and anything that needs the owner (a website order on the same piece, a sale entered twice) goes to him on Telegram.
    The cashier never sees a conflict."""
    import json as _json
    notes, sell = [], []
    lines = {str(i.get("code", "")).strip().upper(): i for i in (s.get("items") or []) if isinstance(i, dict)}
    for code in codes:
        p = store.one("SELECT * FROM pieces WHERE code=?", (code,))
        if not p:
            notes.append(f"{code}: غير موجودة على الموقع")
            continue
        if p["status"] == "sold":
            prev = store.one("""SELECT i.number, i.user_id FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                                WHERE ii.piece_id=? AND i.kind='sale' AND COALESCE(i.status,'ok')!='void' ORDER BY i.created_at DESC""", (p["id"],))
            if prev and prev["user_id"] != uid:
                _tell_owner(store, f"القطعة {code} انباعت في المحل، وكانت مسجلة مبيوعة قبلها ({prev['number']})",
                            "سُجّلت مرة واحدة فقط. راجع الفاتورة الثانية إذا كانت بالغلط.")
            continue                                    # the same sale again (renumbered or retried): nothing more to do
        store._drop_rivals(p["id"], "sold")            # website orders still waiting for the money: the shop sold it first
        res = store.one("SELECT * FROM reservations WHERE piece_id=? AND status='active' ORDER BY created_at DESC", (p["id"],))
        if res and float(s.get("deposit") or 0) + 1 < float(res["deposit"] or 0):
            _tell_owner(store, f"انباعت {code} في المحل وعليها عربون مدفوع من الموقع {res['grp'] or res['number']}",
                        f"الفاتورة في المحل ما خصمت العربون ({float(res['deposit'] or 0):,.0f}). راجع الزبون {res['customer_name']} {res['customer_phone']}.")
        elif p["status"] not in ("available", "reserved"):     # hidden / in transfer / repair here: it was in the shop's hand
            store.db.execute("UPDATE pieces SET status='available', updated_at=? WHERE id=?", (core.now(), p["id"]))
        sell.append(code)
    if not sell:
        if notes:
            store.log(uid, "pos_settled", "piece", None, {"ref": ref, "notes": notes})
            store.db.commit()
        return {"dup": True, "notes": notes}
    items = []
    for code in sell:
        it = {"code": code}
        ln = lines.get(code) or {}
        if ln.get("gram_price"):
            it["gram_price"] = float(ln["gram_price"])
        if ln.get("making_total") is not None:
            it["making_total"] = float(ln["making_total"])
        if ln.get("resize"):
            it["resize"] = float(ln["resize"])
        items.append(it)
    try:
        inv = store.create_sale(uid, items, str(s.get("customer", ""))[:80], str(s.get("phone", ""))[:20],
                                float(s.get("adjust") or 0), str(s.get("adjust_reason") or "")[:120] or ("من برنامج المحل" if s.get("adjust") else ""),
                                float(s.get("deposit") or 0), synced=True, trade_in=s.get("trade_in") if isinstance(s.get("trade_in"), list) else None,
                                pay_currency=s.get("currency") if s.get("currency") in ("SAR", "USD") else None,
                                pay_foreign=s.get("foreign") if s.get("currency") in ("SAR", "USD") else None,
                                exchange=s.get("exchange") if isinstance(s.get("exchange"), list) else None)
    except GoldError as e:                            # should not happen; the owner hears of it, the shop does not
        store.db.rollback()
        store.log(uid, "pos_unsettled", "piece", None, {"ref": ref, "codes": sell, "error": str(e)})
        store.db.commit()
        _tell_owner(store, "بيع من المحل ما انسجّل على الموقع", f"{', '.join(sell)}: {e}")
        return {"dup": True, "notes": notes + [str(e)]}
    store.log(uid, "pos_sale", "invoice", None, {"ref": ref, "invoice": inv["number"], "codes": codes})
    _refs_table(store)
    store.db.execute("INSERT OR REPLACE INTO pos_refs VALUES (?,?,?,?)", (ref, inv["number"], branch_id, core.now()))
    phone = str(s.get("phone", "") or "").strip()
    if phone:                                  # the invoice goes to the customer on WhatsApp (sent by the server's WhatsApp)
        q = list(store.setting("wa_invoice_pending", []) or [])
        q.append({"phone": phone, "name": str(s.get("customer", ""))[:40], "number": str(s.get("number") or inv["number"]),
                  "total": float(inv.get("total") or 0), "codes": codes[:12]})
        store.set_setting("wa_invoice_pending", q[-200:])
    store.db.commit()
    if s.get("pic"):                              # the shop's own picture of the electronic invoice
        try:
            import base64, invoice_link
            invoice_link.keep_pic(store, inv["number"], base64.b64decode(str(s["pic"]), validate=True))
            if s.get("pdf"):
                invoice_link.keep_pic(store, inv["number"], base64.b64decode(str(s["pdf"]), validate=True), "pdf")
        except Exception as e:
            print("invoice picture:", e, flush=True)
    cb = getattr(store, "invoice_cb", None)       # the staff get the invoice card with «📤 واتساب العميل» (server.py)
    if cb:
        try:
            cb(inv["number"])
        except Exception as e:
            print("invoice card:", e, flush=True)
    return {"invoice": inv["number"], "notes": notes}


def sync(store, data):
    branch_id = _branch_for(store, data.get("key"))
    uid = _branch_user(store, branch_id)
    store.set_setting("pos_last_sync", {"ts": time.time(), "branch": branch_id})
    if isinstance(data.get("till"), list):
        import till_relay
        if not till_relay.second_of(store, data.get("key")):
            till_relay.put_keys(store, str(data["key"]), data["till"])
    applied, conflicts, pieces_in = [], [], []
    # new pieces entered at the branch: the server becomes their home, so the website and every branch see them
    import media, os
    core.one_shop_home(store)
    home = core.online_branch(store) or branch_id     # one shop on show: new pieces from any branch go to it, so the website shows them
    if data.get("reset_demo") and store.mode == "demo":        # the branch reset its demo items: the website's demo pieces go back too
        try:
            core.reset_demo_items(store)
        except Exception as e:
            print("reset_demo_items:", e, flush=True)
    for np in (data.get("pieces") or [])[:100]:
        code = str(np.get("code", "")).strip().upper()
        if not code or store.one("SELECT 1 FROM pieces WHERE code=?", (code,)):
            pieces_in.append({"code": code, "dup": True})
            continue
        photos, roles = [], {}
        folder = os.path.join(store.base_dir, "media", store.mode); os.makedirs(folder, exist_ok=True)
        for role, url in (np.get("media") or {}).items():
            if role in core.PHOTO_ROLES and url:
                try:
                    roles[role] = media.save_piece_photo(url, folder, enhance_it=False)
                except Exception:
                    pass
        if not roles and np.get("photo"):
            try:
                photos = [media.save_piece_photo(np["photo"], folder, enhance_it=False)]
            except Exception:
                photos = []
        try:
            adder = uid if home == branch_id else (store.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1") or {"id": uid})["id"]
            store.add_piece(adder, np["type"], np["karat"], np["weight"], np.get("making_mode", "gram"), np.get("making_value", 0),
                            home, np.get("category", "new"), None, str(np.get("notes", ""))[:200], bool(np.get("show_online", True)),
                            str(np.get("title", ""))[:80], photos, str(np.get("style", ""))[:20], str(np.get("occasion", ""))[:20],
                            str(np.get("description", ""))[:400], code=code, media=roles or None,
                            twin=(str(np.get("twin") or "")[:20].upper() or None))
            if isinstance(np.get("showcase"), dict):
                _apply_show(store, code, np["showcase"], keep_new=True)
            if np.get("set_code") and str(np.get("set_slot") or "") in core.SET_SLOTS:
                store.db.execute("UPDATE pieces SET set_code=?, set_title=?, set_slot=? WHERE code=?",
                                 (str(np["set_code"])[:40].upper(), str(np.get("set_title") or "")[:60], np["set_slot"], code))
                store.db.commit()
            pieces_in.append({"code": code, "ok": True})
        except Exception as e:
            pieces_in.append({"code": code, "error": str(e)[:120]})
            _tell_owner(store, f"القطعة {code} من برنامج المحل ما انضافت للموقع", str(e)[:200])
    media_out = []
    owner_id = store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
    for mu in (data.get("media_updates") or [])[:10]:
        code = str(mu.get("code", "")).strip().upper()
        try:
            store.piece(code)
            folder = os.path.join(store.base_dir, "media", store.mode); os.makedirs(folder, exist_ok=True)
            roles = {}
            for role, url in (mu.get("media") or {}).items():
                if role in core.PHOTO_ROLES:
                    roles[role] = media.save_piece_photo(url, folder, enhance_it=False) if url else None
            if roles:
                store.set_piece_photos(owner_id, code, roles)
            if isinstance(mu.get("showcase"), dict):
                _apply_show(store, code, mu["showcase"])
            media_out.append({"code": code, "ok": True})
        except Exception as e:
            media_out.append({"code": code, "error": str(e)[:120]})
    voids_done = _apply_voids(store, uid, data.get("voids") or [])
    if "dues" in data:
        try:
            _apply_dues(store, data.get("dues"))
        except Exception as e:
            print("dues:", e, flush=True)
    for s in (data.get("sales") or [])[:200]:
        ref = str(s.get("ref", ""))[:60]
        codes = [str(c).strip().upper() for c in (s.get("codes") or [])][:30]
        if not codes:
            continue
        # idempotent: a retried sync must not sell twice
        if ref and _known_sale(store, ref, codes):
            applied.append({"ref": ref, "dup": True})
            continue
        r = _settle_sale(store, uid, branch_id, ref, codes, s)
        applied.append(dict(r, ref=ref))
    pr = data.get("price")
    if pr and pr.get("k21_sell") and pr.get("k21_buy"):
        owner = store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
        store.set_prices(owner, pr["k21_sell"], pr["k21_buy"], pound_sell=pr.get("pound_sell") or None,
                         pound_buy=pr.get("pound_buy") or None, k24_sell=pr.get("k24_sell") or None, k24_buy=pr.get("k24_buy") or None)
    held = core.hold_info(store)
    stock = [{"code": p["code"], "status": "reserved" if p["code"] in held else p["status"], "type": p["type"], "weight": p["weight"], "karat": p["karat"],
              "branch_id": p["branch_id"], "title": (p["title"] if "title" in p.keys() else None) or p["type"],
              "media": core.piece_roles(p),
              "full": {"making_mode": p["making_mode"], "making_value": p["making_value"], "category": p["category"],
                       "show_online": bool(p["show_online"]), "style": p.get("style") or "", "occasion": p.get("occasion") or "",
                       "description": p.get("description") or "", "own_title": p.get("title") or "",
                       "set_code": p.get("set_code") or "", "set_title": p.get("set_title") or "", "set_slot": p.get("set_slot") or "",
                       "twin": p.get("twin") or ""}}
             for p in store.list_pieces(stock=True)]
    notices_ok = False
    if data.get("notices"):                  # the branch's stocktake and close-day reports: to the owner's Telegram, once each
        seen = list(store.setting("notice_seen", []) or [])
        bname = (store.one("SELECT name FROM branches WHERE id=?", (branch_id,)) or {}).get("name") or ""
        for n in (data.get("notices") or [])[:20]:
            nid = str(n.get("id") or "")[:40]
            if not nid or nid in seen:
                continue
            seen.append(nid)
            if n.get("kind") == "stocktake":    # the owner's day report comes right after the stocktake, whatever the hour
                store.set_setting("owner_report_due", str(n.get("ts") or core.now())[:10])
            title = str(n.get("title") or "")[:200]
            _tell_owner(store, ("🏪 " + bname + " · " if bname and len(store.branches()) > 1 else "") + title, str(n.get("body") or "")[:3000])
        store.set_setting("notice_seen", seen[-300:])
        store.db.commit()
        notices_ok = True
    cur = store.current_prices() or {}
    sellers = None
    if isinstance(data.get("desk"), dict):     # the sellers' devices (desk.py): what they did goes to the shop's book
        import desk
        sellers = desk.round_(store, data["desk"])
    return {"ok": True, "desk": sellers, "notices_ok": notices_ok, "demo_reset": int(store.setting("demo_reset_n", 0) or 0), "voids_done": voids_done, "branch_id": branch_id, "features_off": store.setting("features_off", []) or [], "holds": held, "web_orders": _web_orders(store), "media": media_out, "applied": applied, "conflicts": conflicts, "pieces": pieces_in, "stock": stock,
            "prices": {k: cur.get(k) for k in ("k21_sell", "k21_buy", "k24_sell", "k24_buy", "pound_sell", "pound_buy", "created_at")}}


def _web_orders(store):
    """Website orders waiting for the shop's word, in short: the program tells the cashier about a new one."""
    import orders
    return [{"number": v["number"], "name": v["name"], "amount": v["amount"], "verdict": v["verdict"], "night": v["night"],
             "pieces": "، ".join(str(p["title"]) for p in v["pieces"])[:120]} for v in orders.waiting(store)][:30]


def pw_code(store, data):
    """«نسيت كلمة السر» in a branch: a 6-digit code goes to the owner's Telegram, good for 10 minutes."""
    branch_id = _branch_for(store, data.get("key"))
    user = str(data.get("username") or "").strip()[:60]
    if not user:
        raise core.GoldError("اكتب اسم المستخدم")
    codes = dict(store.setting("pw_codes", {}) or {})
    k = f"{branch_id}:{user}"
    old = codes.get(k) or {}
    if time.time() - float(old.get("ts") or 0) < 60:
        raise core.GoldError("انتظر دقيقة قبل طلب رمز جديد")
    code = f"{secrets.randbelow(1000000):06d}"
    salt = secrets.token_hex(8)
    codes[k] = {"h": core._hash_pw(code, salt), "s": salt, "ts": time.time(), "tries": 0}
    store.set_setting("pw_codes", {a: b for a, b in codes.items() if time.time() - float(b.get("ts") or 0) < 3600})
    store.db.commit()
    bname = (store.one("SELECT name FROM branches WHERE id=?", (branch_id,)) or {}).get("name") or ""
    _tell_owner(store, f"🔑 رمز استعادة كلمة السر: {code}",
                f"للمستخدم «{user}»" + (f" في {bname}" if bname and len(store.branches()) > 1 else "") +
                ". صالح 10 دقائق.\nإذا ما طلبته أنت أو موظفك، تجاهله.")
    return {"ok": True}


def pw_check(store, data):
    """True when the code is right and still fresh; five wrong tries and the code is gone."""
    branch_id = _branch_for(store, data.get("key"))
    user = str(data.get("username") or "").strip()[:60]
    k = f"{branch_id}:{user}"
    codes = dict(store.setting("pw_codes", {}) or {})
    c = codes.get(k)
    if not c or time.time() - float(c.get("ts") or 0) > 600:
        raise core.GoldError("الرمز انتهى. اطلب رمزاً جديداً")
    if not hmac.compare_digest(c["h"], core._hash_pw(str(data.get("code") or "").strip(), c["s"])):
        c["tries"] = int(c.get("tries") or 0) + 1
        if c["tries"] >= 5:
            codes.pop(k, None)
        else:
            codes[k] = c
        store.set_setting("pw_codes", codes)
        store.db.commit()
        raise core.GoldError("الرمز غير صحيح" + ("" if c["tries"] < 5 else ". اطلب رمزاً جديداً"))
    codes.pop(k, None)
    store.set_setting("pw_codes", codes)
    store.db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- linking a new install with one tap
PAIR_TTL = 24 * 3600


def _pairs(store):
    now = time.time()
    return {k: v for k, v in (store.setting("pos_pairs", {}) or {}).items() if now - float(v.get("ts") or 0) < PAIR_TTL or v.get("status") == "approved"}


def _pair_get(store, data):
    pid = str(data.get("pid") or "")
    if not re.fullmatch(r"[0-9a-f]{12}", pid):
        raise core.GoldError("طلب ربط غير صالح")
    pr = _pairs(store).get(pid)
    if pr and not hmac.compare_digest(pr["h"], hashlib.sha256(str(data.get("secret") or "").encode()).hexdigest()):
        raise core.GoldError("طلب ربط غير صالح")
    return pid, pr


def pair_request(store, data):
    """A freshly installed program asks to be linked. Returns (status, is_new): the owner is told only once per request."""
    pid, pr = _pair_get(store, data)
    if store.mode == "live" or str(data.get("mode") or "") == "live":
        return "trial", False          # the card links trial computers to the trial only; the real mode needs the owner's code (live_lock.py)
    if pr:
        return pr["status"], False
    ps = _pairs(store)
    if sum(1 for v in ps.values() if v.get("status") == "pending") >= 10:
        raise core.GoldError("طلبات ربط كثيرة، حاول بعد شوي")
    ps[pid] = {"h": hashlib.sha256(str(data.get("secret") or "").encode()).hexdigest(), "ts": time.time(), "status": "pending",
               "name": str(data.get("name") or "")[:60], "mode": str(data.get("mode") or "")[:10]}
    store.set_setting("pos_pairs", ps)
    store.db.commit()
    return "pending", True


def pair_status(store, data):
    """What the install should do now: wait, stop asking, or take its link (address and key)."""
    pid, pr = _pair_get(store, data)
    if store.mode == "live":
        return {"status": "trial"}
    if not pr:
        return {"status": "unknown"}
    if pr["status"] != "approved":
        return {"status": pr["status"]}
    ks = {str(k["branch_id"]): k["key"] for k in keys(store, None)}
    return {"status": "approved", "key": ks.get(str(pr.get("branch"))) or next(iter(ks.values())), "prefix": pr.get("prefix") or ""}


def pair_decide(store, pid, ok, branch=None):
    ps = _pairs(store)
    pr = ps.get(pid)
    if not pr or store.mode == "live":
        return None
    pr["status"] = "approved" if ok else "rejected"
    pr["branch"] = str(branch or store.branches()[0]["id"])
    if ok and not pr.get("prefix"):           # each computer gets its own letter for the pieces it adds, so codes never clash
        used = {v.get("prefix") for v in ps.values()} | set(store.setting("pos_prefixes_used", []) or [])
        free = [c for c in "ABCEFHJKLMNPRSTUVWXYZ" if c not in used]
        pr["prefix"] = free[0] if free else ""
        if pr["prefix"]:
            store.set_setting("pos_prefixes_used", sorted(used - {None} | {pr["prefix"]}))
    pr["ts"] = time.time()
    ps[pid] = pr
    store.set_setting("pos_pairs", ps)
    store.db.commit()
    return pr


def pair_card(store, pid, pr):
    """The owner's Telegram card for a new install."""
    bs = store.branches()
    text = (f"💻 برنامج جديد يطلب الربط بالسيرفر\nالكمبيوتر: {pr.get('name') or 'بدون اسم'}" +
            ("\n(البرنامج على وضع التجربة)" if pr.get("mode") == "demo" else "") +
            "\n\nإذا هذا جهازك أو جهاز المحل اضغط «اربطه». إذا ما تعرفه اضغط «رفض».")
    if len(bs) > 1:
        rows = [[{"text": f"✅ اربطه بـ {b['name']}", "callback_data": f"c:pr1:{pid}:{b['id']}"}] for b in bs]
    else:
        rows = [[{"text": "✅ اربطه", "callback_data": f"c:pr1:{pid}"}]]
    return text, rows + [[{"text": "❌ رفض", "callback_data": f"c:pr0:{pid}"}]]
