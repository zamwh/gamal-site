"""Branch side of the sync: the shop POS keeps selling with no internet; when the network is there it sends
what happened (new pieces, sales, a new gold price) and takes back the shop-wide stock and price."""
import base64
import gzip
import secrets
import io
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import core


TILLS = []                 # till_link.py: the second laptops of this one, with their own keys for the site (never kept in the book)


def _cfg(s):
    return dict(s.setting("sync", {}) or {})


SECOND = "Z[A-Z]*"          # the codes of pieces entered on a second laptop while it worked alone (till_off.py)


def _save(s, c):
    s.set_setting("sync", c)
    s.db.commit()


def configure(s, url, key, prefix):
    c = _cfg(s)
    if key.strip() and key.strip() != c.get("key") and s.mode != "live":     # in the real mode every sale is real, also before the link
        # first link (or a new branch key): sales made before it were trials on this computer; they never reach
        # the website, so a test sale can't sell a real piece. Pieces still go (see _pending_pieces).
        trial = s.q("SELECT id, number FROM invoices WHERE kind='sale'")
        c["sent_invoices"] = list(set(c.get("sent_invoices", [])) | {r["id"] for r in trial})[-5000:]
        c["trial_invoices"] = list(set(c.get("trial_invoices", [])) | {r["id"] for r in trial})[-5000:]
        c["server_codes"] = []
    c.update({"url": url.rstrip("/"), "key": key.strip(), "prefix": prefix.strip().upper()})
    _save(s, c)
    if c["prefix"]:
        s.set_setting("code_prefix", c["prefix"])
        s.db.commit()
    return status(s)


def mark_price_changed(s):
    c = _cfg(s); c["price_pending"] = True; _save(s, c)


def status(s):
    c = _cfg(s)
    return {"linked": bool(c.get("url") and c.get("key")), "url": c.get("url", ""), "pair": (s.setting("pair", {}) or {}).get("status"), "prefix": c.get("prefix", ""),
            "last_ok": c.get("last_ok"), "last_error": c.get("last_error"), "refused": bool(c.get("refused")), "queued_sales": len(_pending_sales(s, c)),
            "queued_pieces": len(_pending_pieces(s, c)), "pulled": c.get("pulled_n", 0), "server_n": c.get("server_n"), "conflicts": []}


def _is_sent(c, r, sent=None):
    sent = sent if sent is not None else set(c.get("sent_invoices", []))
    return r["id"] in sent or (r["number"] in sent and not c.get("ids_v2_after_reset"))


def _pending_sales(s, c):
    sent = set(c.get("sent_invoices", []))
    rows = s.q("""SELECT i.id, i.number, i.customer_name, i.customer_phone, i.adjust_amount, i.adjust_reason, i.deposit
                  FROM invoices i WHERE i.kind='sale' AND i.desk IS NULL AND COALESCE(i.status,'')!='void' ORDER BY i.created_at""")
    return [r for r in rows if not _is_sent(c, r, sent)]


def _archived_pdf(s, inv):
    """The sale's electronic PDF: the copy already in the shop's invoice folder, or made now (and kept there)."""
    import os, invoice_render, invoice_link
    d = str(s.setting("invoice_dir", "") or "") or os.path.join(os.path.expanduser("~"), "Documents", "فواتير جمال المشرقي")
    p = os.path.join(d, str(inv.get("created_at") or "")[:7] or "other", "%s.pdf" % inv["number"])
    kept = invoice_link.archive_file(p, inv)       # an older invoice's file with the same number is set aside, not sent
    if kept:
        return kept
    raw = invoice_render.pdf_e(inv)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(raw)
    except OSError:
        pass
    return raw


def _ref(c, r):
    """The sale's name on the server. Older sales went as «A-DS000001»; numbers start again after a reset or a new
    install, so every new sale carries its own id too and can never be taken for an old one."""
    old = (c.get("sent_refs") or {}).get(r["id"])
    return old or f"{c.get('prefix') or ''}-{r['number']}-{r['id'][:10]}"


def _pending_voids(s, c):
    """Sales the server recorded that were cancelled here afterwards: the server cancels its copy too (the piece is back on sale)."""
    sent, done = set(c.get("sent_invoices", [])), set(c.get("sent_voids", []))
    trial = set(c.get("trial_invoices", []))
    rows = s.q("SELECT id, number, void_reason FROM invoices WHERE kind='sale' AND status='void' AND desk IS NULL")
    out = []
    for r in rows:
        if r["id"] in done or r["id"] in trial or not _is_sent(c, r, sent):
            continue
        refs = c.get("sent_refs") or {}
        codes = [x["code"] for x in s.q("SELECT p.code FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id WHERE ii.invoice_id=?", (r["id"],))]
        out.append({"ref": refs.get(r["id"]) or f"{c.get('prefix') or ''}-{r['number']}", "reason": r["void_reason"] or "", "codes": codes, "_id": r["id"]})
    return out


def _pending_pieces(s, c):
    """Pieces entered here that the website doesn't have yet: this branch's letter, plus any piece on sale here
    that the server's stock doesn't list (entered before the branch was linked, under another letter)."""
    pre = c.get("prefix") or ""
    sent = set(c.get("sent_pieces", []))
    out = [p for p in s.q("SELECT * FROM pieces WHERE code LIKE ? OR code GLOB ? ORDER BY created_at", (pre + "%", SECOND)) if p["code"] not in sent] if pre else []
    known = set(c.get("server_codes") or [])
    if known:                                   # learned on the first round after linking
        have = {p["code"] for p in out}
        out += [p for p in s.q("SELECT * FROM pieces WHERE status IN ('available','reserved') ORDER BY created_at")
                if p["code"] not in known and p["code"] not in sent and p["code"] not in have]
    return out


def _file_url(s, name):
    try:
        from PIL import Image
        im = Image.open(os.path.join(s.base_dir, "media", s.mode, name)); im.thumbnail((1600, 1600))
        b = io.BytesIO(); im.convert("RGB").save(b, "JPEG", quality=88)
        return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    except Exception:
        return None


def _photo(s, p):
    from core import original_photo
    f = original_photo(p)
    return _file_url(s, f) if f else None


def _show(p):
    k = p.keys()
    return {"new_until": p["new_until"] if "new_until" in k else None, "featured": int(p["featured"] or 0) if "featured" in k else 0,
            "featured_until": p["featured_until"] if "featured_until" in k else None}


def _ph_sig(p):
    from core import piece_roles
    return json.dumps(piece_roles(p), sort_keys=True)


def _media_sig(p):
    """photos + showcase (new arrival / featured): a change in either is sent to the server"""
    return {"ph": _ph_sig(p), "sh": json.dumps(_show(p), sort_keys=True)}


def _media(s, p):
    from core import piece_roles
    # only photos set here travel; a photo added on the server (e.g. from the phone) is never erased by a branch
    m = {k: _file_url(s, v) for k, v in piece_roles(p).items() if v}
    return {k: v for k, v in m.items() if v}                 # a file that is not on this laptop is not «no photo»


def _whole(s, p):
    """The second laptop alone sends a piece only when it holds its photos; otherwise the main one sends it later, complete."""
    from core import piece_roles
    if not getattr(s, "alone", False):
        return True
    return all(os.path.isfile(os.path.join(s.base_dir, "media", s.mode, str(v))) for v in piece_roles(p).values() if v)


def _pending_media(s, c):
    """Pieces already on the server whose photos changed here (e.g. the velvet shots added later)."""
    pre = c.get("prefix") or ""
    if not pre:
        return []
    sent, sigs = set(c.get("sent_pieces", [])), c.get("sent_media", {})
    return [p for p in s.q("SELECT * FROM pieces WHERE code LIKE ? OR code GLOB ? ORDER BY updated_at DESC", (pre + "%", SECOND))
            if p["code"] in sent and sigs.get(p["code"]) != _media_sig(p)]


def _pull_photos(s, c, stock, limit=6, L=None):
    """Photos added on the server come down. The downloads run WITHOUT the app lock (a slow network never freezes the cashier);
    only the short database writes take it."""
    import contextlib
    from core import piece_roles, PHOTO_ROLES
    L = L or contextlib.nullcontext()
    folder = os.path.join(s.base_dir, "media", s.mode)
    os.makedirs(folder, exist_ok=True)
    n = 0
    sigs = c.setdefault("sent_media", {})
    for x in stock:
        srv = x.get("media") or {}
        if not any(srv.values()):
            continue
        with L:
            p = s.one("SELECT * FROM pieces WHERE code=?", (x["code"],))
            if not p:
                continue
            loc = piece_roles(p)
        want = {k: srv[k] for k in PHOTO_ROLES if srv.get(k) and not loc.get(k)}
        if not want:
            continue
        got = {}
        for k, name in want.items():
            if n >= limit:
                break
            fp = os.path.join(folder, name)
            if not os.path.exists(fp):
                with urllib.request.urlopen(c["url"] + "/media/" + urllib.parse.quote(name), timeout=15) as r:
                    data = r.read()
                with open(fp, "wb") as f:
                    f.write(data)
                n += 1
            got[k] = name
        if got:
            merged = dict(loc, **got)
            ordered = [merged[k] for k in PHOTO_ROLES if merged.get(k)]
            with L:
                s.db.execute("UPDATE pieces SET media=?, photos=? WHERE id=?", (json.dumps(merged), json.dumps(ordered), p["id"]))
                s.db.commit()
                if x["code"] in set(c.get("sent_pieces", [])):
                    sigs[x["code"]] = _media_sig(s.one("SELECT * FROM pieces WHERE id=?", (p["id"],)))   # came from the server: nothing to send back
    with L:
        _save(s, c)


_ROUND = threading.RLock()        # one round at a time (the 30-second loop and "send now" never overlap)


def lock_is_none(L):
    import contextlib
    return isinstance(L, contextlib.nullcontext)


def run_once(s, timeout=25, lock=None, wait=None):
    """One round at a time: a second caller waits for the running round (up to `wait` seconds) and then runs its own."""
    if not _ROUND.acquire(timeout=-1 if wait is None else wait):
        return {"skipped": "busy"}
    try:
        return _run_once(s, timeout, lock)
    finally:
        _ROUND.release()


def push_now(s, lock=None, rounds=2, budget=12.0):
    """Before a customer gets an invoice link: send it to the server now (a sale whose piece is new goes the round after the
    piece, hence two rounds). Bounded, and silent: if the network is slow the 30-second loop carries it as before."""
    end = time.time() + budget
    out = None
    for _ in range(rounds):
        left = end - time.time()
        if left <= 1:
            break
        try:
            out = run_once(s, timeout=max(1, min(8, left)), lock=lock, wait=left)
        except Exception:
            break
    return out


def _run_once(s, timeout=25, lock=None):
    """One round. With `lock` (the app's lock) the network and the photo encoding run WITHOUT it: the cashier is never held up by
    a slow connection; the lock is taken only for the short database reads and writes."""
    import contextlib
    L = lock or contextlib.nullcontext()
    with L:
        c = _cfg(s)
        if not (c.get("url") and c.get("key")):
            return {"skipped": "not linked"}
        snap = _snapshot(s, c)
    return _round(s, c, snap, timeout, L)


def _snapshot(s, c):
    """What to send this round (database reads only; call with the lock held)."""
    pend = _pending_pieces(s, c)
    waiting = {p["code"] for p in pend}
    sales, need = [], []
    for inv in _pending_sales(s, c)[:50]:
        codes = [r["code"] for r in s.q("""SELECT p.code FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                                            JOIN pieces p ON p.id=ii.piece_id WHERE i.number=?""", (inv["number"],))]
        if waiting & set(codes):            # a piece of this sale is not on the server yet: send it first, the sale next round
            need += [x for x in codes if x in waiting]
            continue
        lines = s.q("""SELECT p.code, ii.gram_price, ii.making, ii.resize FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                        JOIN pieces p ON p.id=ii.piece_id WHERE i.id=?""", (inv["id"],))
        sales.append({"ref": _ref(c, inv), "codes": codes,
                      "items": [dict({"code": l["code"], "gram_price": l["gram_price"], "making_total": l["making"]},
                                **({"resize": l["resize"]} if l.get("resize") else {})) for l in lines],
                      "adjust": inv["adjust_amount"] or 0, "adjust_reason": inv["adjust_reason"] or "", "deposit": inv["deposit"] or 0,
                      "customer": inv["customer_name"] or "", "phone": inv["customer_phone"] or "", "number": inv["number"], "_n": inv["id"],
                      "currency": inv.get("pay_currency") or "",
                      "foreign": inv.get("pay_foreign"),
                      "exchange": [r["code"] for r in s.q("SELECT p.code FROM exchanges e JOIN pieces p ON p.id=e.piece_id WHERE e.invoice_id=?", (inv["id"],))],
                      "trade_in": [{"karat": t["karat"], "weight": t["weight"], "gram_price": t["gram_price"], "note": t["note"]}
                                   for t in s.q("SELECT karat, weight, gram_price, note FROM trade_ins WHERE invoice_id=? ORDER BY rowid", (inv["id"],))]})
        if len(sales) <= 5:                  # the electronic invoice (with the stamp) goes along: the server shows this very picture
            try:
                import base64, invoice_render
                full = s.invoice(inv["number"])
                sales[-1]["pic"] = base64.b64encode(invoice_render.png_small(full)).decode()
                sales[-1]["pdf"] = base64.b64encode(_archived_pdf(s, full)).decode()
            except Exception as e:
                print("invoice picture:", e, flush=True)
    pieces, nph = [], 0
    for p in sorted((p for p in pend if _whole(s, p)), key=lambda p: p["code"] not in need):       # photos are heavy: about four per round
        k = max(1, sum(1 for v in __import__("core").piece_roles(p).values() if v))
        if pieces and nph + k > 4:
            break
        pieces.append(dict(p)); nph += k
    upd = [dict(p) for p in _pending_media(s, c) if _whole(s, p)][:2] if len(pieces) < 2 else []
    try:
        dues = __import__("ledger").open_dues(s)                     # the debts with a last day to pay: the server sends the reminders
    except Exception:
        dues = []
    notices = list(s.setting("notice_outbox", []) or [])[:20]     # the stocktake and close-day reports for the owner's Telegram
    import desk
    return {"desk": desk.round_body(s), "sales": sales, "pieces": pieces, "upd": upd, "pr": s.current_prices(), "voids": _pending_voids(s, c)[:50], "dues": dues,
            "notices": notices}


def _round(s, c, snap, timeout, L):
    sales, pieces, upd, pr = snap["sales"], snap["pieces"], snap["upd"], snap["pr"]
    # the heavy part (photo encoding) and the network: no lock held
    body = {"key": c["key"], "sales": [{k: v for k, v in x.items() if k != "_n"} for x in sales],
            "pieces": [{"code": p["code"], "type": p["type"], "karat": p["karat"], "weight": p["weight"],
                        "making_mode": p["making_mode"], "making_value": p["making_value"], "category": p["category"],
                        "show_online": bool(p["show_online"]), "title": p.get("title") or "", "style": p.get("style") or "",
                        "occasion": p.get("occasion") or "", "description": p.get("description") or "", "photo": _photo(s, p),
                        "media": _media(s, p), "showcase": _show(p),
                        "set_code": p.get("set_code") or "", "set_title": p.get("set_title") or "", "set_slot": p.get("set_slot") or "",
                        "twin": p.get("twin") or ""}
                       for p in pieces]}
    if upd:
        sigs0 = c.get("sent_media", {})
        body["media_updates"] = [dict({"code": p["code"], "showcase": _show(p)},
                                      **({"media": _media(s, p)} if (sigs0.get(p["code"]) if isinstance(sigs0.get(p["code"]), dict) else {}).get("ph") != _ph_sig(p) else {}))
                                 for p in upd]
    body["dues"] = snap.get("dues") or []
    body["desk"], body["z"] = snap.get("desk"), 1            # z: the answer may come packed (a tenth of the size: the shop's line cuts long ones)
    if snap.get("notices"):
        body["notices"] = snap["notices"]
    tills = [t for f in TILLS for t in f(s)]
    if tills or c.get("tills_n"):
        body["till"] = tills
        snap["tills"] = len(tills)
    if snap.get("voids"):
        body["voids"] = [{k: v for k, v in x.items() if k != "_id"} for x in snap["voids"]]
    if c.get("reset_server"):
        body["reset_demo"] = True
    if c.get("price_pending") and pr:
        body["price"] = {k: pr.get(k) for k in ("k21_sell", "k21_buy", "k24_sell", "k24_buy", "pound_sell", "pound_buy")}
    try:
        req = urllib.request.Request(c["url"] + "/api/pos/sync", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            res = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    except Exception as e:                                      # offline: keep everything queued, try again later
        no = isinstance(e, urllib.error.HTTPError) and e.code in (400, 403)     # the server answered and refused this computer's key
        with L:
            c = _cfg(s)
            c["refused"] = no
            c["last_error"] = f"{time.strftime('%H:%M')} — {str(e)[:120]}"; _save(s, c)
        return {"offline": True, "error": str(e)}
    with L:
        more = False
        if isinstance(res.get("desk"), dict):          # what the sellers did on the site comes before the stock: their pieces are sold here by their own invoices
            import desk
            try:
                desk.apply(s, res["desk"], body.get("desk"), None if lock_is_none(L) else L)
                more = bool(res["desk"].get("more") or res["desk"].get("_bk"))
            except Exception as e:
                s.db.rollback()
                more = True
                print("desk:", repr(e), flush=True)
        res["_more"] = more
        out = _apply(s, c, body, res, sales, pieces, upd, pr, snap.get("voids") or [])
        if "tills" in snap:
            c = _cfg(s)
            c["tills_n"] = snap["tills"]
            _save(s, c)
        if snap.get("notices") and res.get("notices_ok"):          # delivered: take them out of the outbox
            sent = {n.get("id") for n in snap["notices"]}
            s.set_setting("notice_outbox", [n for n in (s.setting("notice_outbox", []) or []) if n.get("id") not in sent])
        stock = res.get("stock", [])
        c = _cfg(s)
    try:
        _pull_photos(s, c, stock, L=L)             # downloads without the lock
    except Exception as e:
        print("photo pull:", e, flush=True)
    return out


def _pull_new_pieces(s, c, stock):
    """Insert the server's pieces that are missing here (same code, same data; the photos follow in _pull_photos)."""
    owner = s.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")
    br = {"id": s.main_branch_id()} if s.main_branch_id() else None
    if not owner or not br:
        return []
    done = []
    for x in stock:
        code = str(x.get("code") or "").strip().upper()
        f = x.get("full")
        if not code or not isinstance(f, dict):
            continue
        have = s.one("SELECT id, status FROM pieces WHERE code=?", (code,))
        if have:
            # trial mode: the website is the truth for stock; a piece sold here in a trial that never reached the site comes back
            trial = set(c.get("trial_invoices", []))
            if (s.mode == "live" and have["status"] == "sold" and x.get("status") == "available" and not s.one("SELECT 1 FROM invoice_items WHERE piece_id=?", (have["id"],))
                    and s.one("SELECT 1 FROM audit WHERE action='sold_elsewhere' AND entity_id=?", (have["id"],))):      # closed here by mistake (over 500 pieces, Dec 2026) or its sale on the site was undone
                s.db.execute("UPDATE pieces SET status='available', updated_at=? WHERE id=?", (core.now(), have["id"]))
                done.append(code)
                continue
            live_sale = [r["id"] for r in s.q("""SELECT i.id FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                                                  WHERE ii.piece_id=? AND i.kind='sale' AND COALESCE(i.status,'')!='void'""", (have["id"],))]
            if (s.mode == "demo" and not (have["status"] == "inactive" and s.setting("book_on")) and have["status"] in ("sold", "inactive", "transfer") and x.get("status") in ("available", "reserved")
                    and all(i in trial for i in live_sale)):
                s.db.execute("UPDATE pieces SET status=? WHERE id=?", (x["status"], have["id"]))
                done.append(code)
            continue
        try:
            s.add_piece(owner["id"], x["type"], x["karat"], x["weight"], f.get("making_mode", "gram"), f.get("making_value", 0), br["id"],
                        f.get("category", "new"), None, "", bool(f.get("show_online", True)), str(f.get("own_title") or "")[:80], [],
                        str(f.get("style") or "")[:20], str(f.get("occasion") or "")[:20], str(f.get("description") or "")[:400], code=code)
            if f.get("set_code"):
                s.db.execute("UPDATE pieces SET set_code=?, set_title=?, set_slot=? WHERE code=?",
                             (str(f["set_code"])[:40], str(f.get("set_title") or "")[:60], str(f.get("set_slot") or "")[:20], code))
            if f.get("twin"):              # identical pieces («الحبات») stay one group here too
                s.db.execute("UPDATE pieces SET twin=? WHERE code=?", (str(f["twin"])[:20].upper(), code))
            if x.get("status") == "reserved":
                s.db.execute("UPDATE pieces SET status='reserved' WHERE code=?", (code,))
            done.append(code)
        except Exception as e:
            print("pull piece", code, e, flush=True)
    s.db.commit()
    return done


def _apply_holds(s, holds, stock):
    """Website orders reach this computer: the piece shows «محجوزة» here, the cashier is told, and when the order is
    cancelled on the server the piece is back on sale. A confirmed order can be sold here with its deposit deducted."""
    old = s.setting("web_holds", {}) or {}
    live = {x["code"]: x.get("status") for x in stock}
    for code, h in holds.items():
        p = s.one("SELECT id, status, title, type FROM pieces WHERE code=?", (code,))
        if not p:
            continue
        if p["status"] == "available":
            s.db.execute("UPDATE pieces SET status='reserved', updated_at=? WHERE id=?", (core.now(), p["id"]))
        if code not in old or old[code].get("status") != h.get("status"):
            try:
                import ops
                what = "تأكّد التحويل" if h.get("status") == "active" else "طلب جديد من الموقع"
                ops.notify(s, "reservation", f"{what} — {p['title'] or p['type']} ({code})",
                           f"الطلب {h.get('order')} · {h.get('name')} {h.get('phone')} · " +
                           ("شراء بتحويل كامل" if h.get("kind") == "full" else f"عربون {float(h.get('deposit') or 0):,.0f}"), h.get("order"))
            except Exception:
                pass
    for code in set(old) - set(holds):             # cancelled / expired on the server, and not sold: back on sale here
        if live.get(code) == "available":
            local_res = s.one("""SELECT 1 FROM reservations r JOIN pieces p ON p.id=r.piece_id
                                 WHERE p.code=? AND r.status='active'""", (code,))
            if not local_res:
                s.db.execute("UPDATE pieces SET status='available', updated_at=? WHERE code=? AND status='reserved'", (core.now(), code))
    s.set_setting("web_holds", holds)
    s.db.commit()


def _apply(s, c, body, res, sales, pieces, upd, pr, voids=()):
    """The answer is in: write it down (short; the lock is held)."""
    c = _cfg(s)
    done_refs = {a["ref"] for a in res.get("applied", [])} | {x["ref"] for x in res.get("conflicts", [])}
    c["sent_invoices"] = list(set(c.get("sent_invoices", [])) | {x["_n"] for x in sales if x["ref"] in done_refs})[-5000:]
    refs = dict(c.get("sent_refs") or {})
    refs.update({x["_n"]: x["ref"] for x in sales if x["ref"] in done_refs})
    c["sent_refs"] = dict(list(refs.items())[-5000:])
    vdone = set(res.get("voids_done") or [])
    if "voids_done" in res:
        c["sent_voids"] = list(set(c.get("sent_voids", [])) | {v["_id"] for v in voids if v["ref"] in vdone})[-5000:]
    c["sent_pieces"] = list(set(c.get("sent_pieces", [])) | {x["code"] for x in res.get("pieces", []) if x.get("ok") or x.get("dup") or x.get("error")})[-20000:]   # refused: the owner was told; never stuck «waiting»
    sigs = c.get("sent_media", {})
    byc = {p["code"]: p for p in pieces + upd}
    for x in res.get("pieces", []) + res.get("media", []):
        if (x.get("ok") or x.get("dup")) and x.get("code") in byc:
            sigs[x["code"]] = _media_sig(byc[x["code"]])
    c["sent_media"] = sigs
    if res.get("conflicts"):                     # an old server may still answer this; it is written down, never shown to the cashier
        c["settled"] = (c.get("settled", []) + res["conflicts"])[-100:]
    c["conflicts"] = []
    if "price" in body:
        c["price_pending"] = False
    if body.get("reset_demo"):
        c["reset_server"] = False
    if "demo_reset" in res:                 # «reset the demo pieces» pressed in Telegram: this computer puts its demo pieces back too
        try:
            n = int(res.get("demo_reset") or 0)
            seen = c.get("demo_reset_seen")
            if seen is None:
                c["demo_reset_seen"] = n         # first contact: adopt the server's number, nothing is reset
            elif n > int(seen):
                c["demo_reset_seen"] = n
                if s.mode == "demo":
                    import core as _core
                    _core.reset_demo_items(s)
                    for k in ("sent_pieces", "sent_invoices", "server_codes", "conflicts", "sent_voids", "trial_invoices", "settled"):
                        c[k] = []
                    c["sent_media"] = {}; c["sent_refs"] = {}; c["pulled_n"] = 0
        except Exception as e:
            print("demo reset from server:", e, flush=True)
    if isinstance(res.get("holds"), dict):
        _apply_holds(s, res["holds"], res.get("stock", []))
    if isinstance(res.get("web_orders"), list):
        old = {o.get("number") for o in (s.setting("web_orders", []) or [])}
        s.set_setting("web_orders", res["web_orders"][:30])
        for o in res["web_orders"][:30]:
            if o.get("number") not in old:
                try:
                    import ops
                    ops.notify(s, "reservation", "طلب جديد من الموقع: %s" % o.get("pieces"),
                               "الطلب %s · %s · %s ر.ي · راجعه من «الحجوزات»" % (o.get("number"), o.get("name"), f"{float(o.get('amount') or 0):,.0f}"), o.get("number"))
                except Exception:
                    pass
    if isinstance(res.get("features_off"), list):          # the switches set from Telegram reach this computer
        s.set_setting("features_off", [str(x)[:20] for x in res["features_off"]][:50])
    # pieces the website has but this computer doesn't: they come down, so the system and the site hold the same stock
    try:
        c["server_n"] = len(res.get("stock", []))
        pulled = _pull_new_pieces(s, c, res.get("stock", []))
        if pulled:
            c["sent_pieces"] = list(set(c.get("sent_pieces", [])) | set(pulled))[-20000:]
            c["pulled_n"] = int(c.get("pulled_n", 0)) + len(pulled)
    except Exception as e:
        print("pull pieces:", e, flush=True)
    # the shop-wide stock: anything this branch still shows as available but the server no longer offers was sold elsewhere
    live = {x["code"] for x in res.get("stock", [])}
    c["server_codes"] = sorted(live)[-20000:]
    known = set(c["sent_pieces"]) | {x["code"] for x in res.get("stock", [])}
    freed = {r["code"] for v in _pending_voids(s, c) for r in s.q("""SELECT p.code FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id
                                                                    WHERE ii.invoice_id=?""", (v["_id"],))}
    for p in s.q("SELECT code FROM pieces WHERE status IN ('available','reserved')") if not res.get("_more") else ():     # more to come: the piece may be sold in a line not here yet
        if p["code"] in known and p["code"] not in live and p["code"] not in freed:
            core.mark_sold_elsewhere(s, p["code"])
    sp = res.get("prices") or {}
    if sp.get("k21_sell") and not c.get("price_pending") and (
            not pr or any(sp.get(k) and pr.get(k) != sp[k] for k in ("k21_sell", "k21_buy", "k24_sell", "k24_buy"))):
        owner = s.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")
        if owner:
            s.set_prices(owner["id"], sp["k21_sell"], sp["k21_buy"], pound_sell=sp.get("pound_sell"), pound_buy=sp.get("pound_buy"),
                         k24_sell=sp.get("k24_sell"), k24_buy=sp.get("k24_buy"))
    if isinstance(res.get("interest"), dict):            # views / saves per piece from the website, for the pieces screen
        s.set_setting("piece_interest", {"at": time.strftime("%Y-%m-%d %H:%M"),
                                         "by_code": {str(k)[:20]: [int(v[0]), int(v[1])] for k, v in res["interest"].items()
                                                     if isinstance(v, (list, tuple)) and len(v) == 2}})
    c["last_ok"] = time.strftime("%Y-%m-%d %H:%M"); c["last_error"] = None; c["refused"] = False
    _save(s, c)
    return {"ok": True, "desk_more": bool(res.get("_more")), "applied": len(res.get("applied", [])), "conflicts": res.get("conflicts", []), "pieces": res.get("pieces", [])}




def pair_round(s, lock=None, post=None):
    """An installed program that isn't linked yet asks the shop's server by itself; the owner taps «اربطه» in Telegram,
    and on the next round the program takes its key. No address or key to type."""
    import contextlib, socket, core
    L = lock or contextlib.nullcontext()
    if getattr(s, "mode", "") == "live":
        return live_round(s, L, post)
    with L:
        c = _cfg(s)
        if c.get("key"):
            return "linked"
        p = dict(s.setting("pair", {}) or {})
        if not p.get("pid"):
            p = {"pid": secrets.token_hex(6), "secret": secrets.token_urlsafe(24)}
        url = (c.get("url") or core.SITE_DEFAULT).rstrip("/")
        mode = getattr(s, "mode", "")
    def ask(path, body):
        if post:
            return post(url + path, body)
        req = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    body = {"pid": p["pid"], "secret": p["secret"]}
    r = ask("/api/pos/pair_status", body)
    if r.get("status") == "unknown":
        r = ask("/api/pos/pair", dict(body, name=socket.gethostname()[:60], mode=mode))
    with L:
        p["status"] = r.get("status")
        s.set_setting("pair", p)
        s.db.commit()
        if r.get("status") == "approved" and r.get("key"):
            configure(s, url, r["key"], (_cfg(s).get("prefix") or r.get("prefix") or ""))
            return "linked"
    return p["status"]


# ---------------------------------------------------------------- the real mode: the owner's code (live_lock.py on the server)
def computer_id(base_dir):
    """This computer's own id and secret, one for the trial and the real mode, kept beside the books."""
    p = os.path.join(base_dir, "computer.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("pid") and d.get("secret"):
            return {"pid": d["pid"], "secret": d["secret"]}
    except (OSError, ValueError, AttributeError):
        pass
    d = {"pid": secrets.token_hex(6), "secret": secrets.token_urlsafe(24)}
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)
    return d


def live_call(s, what, code=None, post=None):
    """live_ask / live_enter / live_state. The server's «no» is a GoldError; no internet is an OSError."""
    import socket
    url = (_cfg(s).get("url") or core.SITE_DEFAULT).rstrip("/") + "/api/pos/" + what
    body = dict(computer_id(s.base_dir), name=socket.gethostname()[:60])
    if code is not None:
        body["code"] = str(code)
    if post:
        return post(url, body)
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except Exception:
            msg = None
        if msg and e.code < 500 and e.code != 404:
            raise core.GoldError(msg)
        raise OSError("server %s" % e.code)


def live_before(base_dir):
    """True when this computer is already linked in its real book: it may go back to it without the internet."""
    import sqlite3
    p = os.path.join(base_dir, "live.db")
    if not os.path.exists(p):
        return False
    db = sqlite3.connect(p, timeout=5)
    try:
        r = db.execute("SELECT value FROM settings WHERE key='sync'").fetchone()
        return bool(r and (json.loads(r[0]) or {}).get("key"))
    except (sqlite3.Error, ValueError):
        return False
    finally:
        db.close()


def forget_live_key(base_dir):
    """Before the real book opens after a new code: its old key is dropped (the sales sent and waiting stay as they are)."""
    import sqlite3
    p = os.path.join(base_dir, "live.db")
    if not live_before(base_dir):
        return
    db = sqlite3.connect(p, timeout=5)
    try:
        c = json.loads(db.execute("SELECT value FROM settings WHERE key='sync'").fetchone()[0])
        c["key"] = ""
        db.execute("UPDATE settings SET value=? WHERE key='sync'", (json.dumps(c),))
        db.commit()
    finally:
        db.close()


def live_round(s, L, post=None):
    """The real mode links by itself: the server knows this computer since the code was typed, and gives it its key."""
    with L:
        c = _cfg(s)
        if c.get("key"):
            return "linked"
        if not s.q("SELECT id FROM users LIMIT 1"):
            return "setup"                       # «الإعداد الأول» first
    r = live_call(s, "live_state", post=post)
    if r.get("status") != "on" or not r.get("key"):
        return r.get("status")
    with L:
        configure(s, (c.get("url") or core.SITE_DEFAULT), r["key"], c.get("prefix") or r.get("prefix") or "")
    return "linked"


class Worker(threading.Thread):
    """Every 30 seconds: send and receive. Never blocks a sale; a failed round simply waits for the next."""
    def __init__(self, app, every=30):
        super().__init__(daemon=True)
        self.app, self.every, self._ev = app, every, threading.Event()

    def poke(self):
        """Something changed on the server just now: the next round starts at once."""
        self._ev.set()

    def run(self):
        while True:
            try:
                import pos_update
                import till_link
                with self.app.lock:
                    new = till_link.undecided(self.app.store)     # maybe a second laptop: it must not ask the owner to link it to the site
                if pos_update.launcher_version() and not new:     # an installed program links itself (with the owner's tap)
                    pair_round(self.app.store, lock=self.app.lock)
            except Exception:
                pass
            try:
                run_once(self.app.store, timeout=20, lock=self.app.lock)       # never holds the lock during the network
            except Exception as e:
                try:
                    import guard
                    guard.report("pos sync loop", e)
                except Exception:
                    pass
            self._ev.wait(self.every)
            self._ev.clear()


def after_demo_reset(s):
    """The demo items were reset here: forget what was sent, and tell the website to reset its demo pieces too."""
    c = _cfg(s)
    c["sent_pieces"] = []; c["sent_media"] = {}; c["sent_invoices"] = []; c["server_codes"] = []; c["conflicts"] = []; c["pulled_n"] = 0
    c["sent_refs"] = {}; c["sent_voids"] = []; c["trial_invoices"] = []; c["settled"] = []; c["ids_v2_after_reset"] = True
    if c.get("url") and c.get("key"):
        c["reset_server"] = True
    _save(s, c)
