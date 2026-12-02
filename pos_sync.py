"""Branch POS ↔ server sync.

The shop POS (.exe) sells offline in each branch and keeps a queue. When the network is there it calls
POST /api/pos/sync with its branch key. The server — the single source of truth — applies every queued sale
in one place, so a piece can only be sold once across the three branches and the website. It answers with the
current stock and gold price, so every branch and the site see the same thing.

Conflicts (the same piece sold offline in two branches) are never silently dropped: the second sale is returned
as a conflict and logged for the accountant.
"""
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
    for bid, k in (store.setting("pos_keys", {}) or {}).items():
        if key and hmac.compare_digest(str(k), str(key)):
            return bid
    raise GoldError("مفتاح الفرع غير صحيح")


def _branch_user(store, branch_id):
    """A dedicated system seller per branch, so every synced sale is traceable to its branch."""
    name = f"pos_branch_{branch_id}"
    u = store.one("SELECT id FROM users WHERE username=?", (name,))
    if u:
        return u["id"]
    owner = store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
    store.create_user(name, f"برنامج المحل — فرع {branch_id}", "seller", secrets.token_urlsafe(18), branch_id, by=owner)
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


def sync(store, data):
    branch_id = _branch_for(store, data.get("key"))
    uid = _branch_user(store, branch_id)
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
                            str(np.get("description", ""))[:400], code=code, media=roles or None)
            if isinstance(np.get("showcase"), dict):
                _apply_show(store, code, np["showcase"], keep_new=True)
            pieces_in.append({"code": code, "ok": True})
        except Exception as e:
            pieces_in.append({"code": code, "error": str(e)[:120]})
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
    for s in (data.get("sales") or [])[:200]:
        ref = str(s.get("ref", ""))[:40]
        codes = [str(c).strip().upper() for c in (s.get("codes") or [])][:30]
        if not codes:
            continue
        # idempotent: a retried sync must not sell twice
        if ref and store.one("SELECT 1 FROM audit WHERE action='pos_sale' AND details LIKE ?", (f'%"ref": "{ref}"%',)):
            applied.append({"ref": ref, "dup": True})
            continue
        try:
            inv = store.create_sale(uid, [{"code": c} for c in codes], str(s.get("customer", ""))[:80],
                                    str(s.get("phone", ""))[:20])
            store.log(uid, "pos_sale", "invoice", None, {"ref": ref, "invoice": inv["number"], "codes": codes})
            store.db.commit()
            applied.append({"ref": ref, "invoice": inv["number"]})
        except GoldError as e:
            store.log(uid, "pos_conflict", "piece", None, {"ref": ref, "codes": codes, "error": str(e)})
            store.db.commit()
            conflicts.append({"ref": ref, "codes": codes, "error": str(e)})
    pr = data.get("price")
    if pr and pr.get("k21_sell") and pr.get("k21_buy"):
        owner = store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
        store.set_prices(owner, pr["k21_sell"], pr["k21_buy"], pound_sell=pr.get("pound_sell") or None,
                         pound_buy=pr.get("pound_buy") or None)
    held = core.hold_info(store)
    stock = [{"code": p["code"], "status": "reserved" if p["code"] in held else p["status"], "type": p["type"], "weight": p["weight"], "karat": p["karat"],
              "branch_id": p["branch_id"], "title": (p["title"] if "title" in p.keys() else None) or p["type"],
              "media": core.piece_roles(p),
              "full": {"making_mode": p["making_mode"], "making_value": p["making_value"], "category": p["category"],
                       "show_online": bool(p["show_online"]), "style": p.get("style") or "", "occasion": p.get("occasion") or "",
                       "description": p.get("description") or "", "own_title": p.get("title") or ""}}
             for p in store.list_pieces() if p["status"] in ("available", "reserved")]
    cur = store.current_prices() or {}
    return {"ok": True, "branch_id": branch_id, "features_off": store.setting("features_off", []) or [], "holds": held, "media": media_out, "applied": applied, "conflicts": conflicts, "pieces": pieces_in, "stock": stock,
            "prices": {k: cur.get(k) for k in ("k21_sell", "k21_buy", "pound_sell", "pound_buy", "created_at")}}
