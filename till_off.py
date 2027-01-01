# -*- coding: utf-8 -*-
"""The second laptop does everything when the main one is away (Dec 2026).

While the two are connected the second one keeps a copy of the book, refreshed after every change (the shop's keys and tokens are taken
out before it leaves the main laptop; the second one has a key of its own for the site, dead the moment the owner unlinks it). When the
main laptop is off, the second opens that copy and is the shop's program in full: selling, the count, closing the day, debts, cards,
suppliers, settings. It is linked to the site itself meanwhile, so the website, Telegram and the assistant go on.

Every press that changes the book is first written in a list on the disk (wait.db). When the main laptop is back the list goes to it, one
by one, before anything else, and the same presses are carried out there as they happened: the same time, prices, numbers and ids
(core.past), so the two books end up the same. Invoice, voucher and piece numbers made alone are a series of their own, which the main
laptop never gives out.

  copy_of / replay   run on the main laptop (asked by till_link.Hub)
  Off                runs on the second one (used by till_link.Link)"""
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid

import core

# may be made again alone when the main laptop's answer was lost: the same press is known there by its name and never counted twice
AGAIN = {"login", "logout", "shift_open", "create_sale", "create_purchase", "set_prices"}
# carried out here and not repeated on the main laptop: looking, printing, asking the site
HERE = {"login", "logout", "sync_now", "backup_now", "assistant_ask", "assistant_reset", "invoice_share", "id_scan", "id_turn", "id_clear", "web_order_act",
        "test_chat", "desk_do", "count_phones", "pw_reset_request", "list_printers", "print_invoice", "print_label", "print_trays", "sheet_print"}
PRINTS = {"print_invoice", "sheet_print", "print_label", "print_trays"}
USERS = {"create_user", "owner_update_user", "update_my_account", "pw_reset_finish"}      # the account's row travels, never a typed password
NEEDS = "هذا يتسوى من اللابتوب الرئيسي"
NAMES = {"shift_open": "فتح وردية", "shift_close": "إقفال الوردية", "close_day": "إقفال اليوم", "stocktake_start": "بدء جرد", "stocktake_close": "إنهاء الجرد",
         "stocktake_add": "مسحات الجرد", "set_prices": "سعر الذهب", "debt_pay": "سداد دين", "void_invoice": "إلغاء فاتورة", "add_piece": "إضافة قطعة",
         "create_set": "إضافة طقم", "supplier_tx": "حركة مورد", "save_supplier": "بيانات مورد", "save_customer": "بيانات عميل", "card_issue": "بطاقة جديدة",
         "card_topup": "شحن بطاقة", "card_adjust": "تعديل بطاقة", "card_status": "حالة بطاقة", "users": "الحسابات", "save_settings": "الإعدادات",
         "confirm_reservation": "تأكيد حجز", "book_do": "حركة في الدفتر", "close_reservation": "إنهاء حجز"}
NUMBERS = 1000                 # so many invoice barcodes are made ready ahead
KEEP = {"shop", "shop_name", "links", "payments", "purchase", "reservation", "pound_weight", "min_scrap_margin", "min_making_gram", "single_branch",
        "multi_branch", "features_off", "restock", "closed_day", "web_holds", "policy", "credit_limit", "buy_price_range", "label_base", "public_url",
        "site_domains", "open_hours", "till_first", "till_alias", "devices", "piece_seq", "invoice_seq", "res_seq", "showcase", "ui_prefs",
        "desks_on", "desk_seq", "desk_ep", "count_how", "single_shop_v1", "book_on", "book_up", "book_dn", "tg_link_v1", "one_shop_home_v1", "demo_clean_v1", "demo_reset_n"}
TABLES = {"branches", "users", "prices", "pieces", "invoices", "invoice_items", "exchanges", "trade_ins", "scrap_lots", "cuts", "reservations", "customers",
          "shifts", "stocktakes", "cards", "card_tx", "debts", "vouchers", "desk_moves", "presses", "settings", "suppliers", "supplier_tx", "notifications", "bk", "bl"}


# ================================================================ on the main laptop
def book_id(s):
    import hashlib
    return s.mode + "-" + hashlib.sha256(("book|" + str(s.setting("secret"))).encode()).hexdigest()[:16]


def letters(n):
    """The second laptop's own letters in its invoice numbers: ZA, ZB … (never used again for another laptop)."""
    return "Z" + (chr(65 + n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)


def first_no(mode, pre, seq):
    return "%s%sS%06d" % ("D" if mode == "demo" else "", pre, seq)


def copy_of(store, pre, key=""):
    """The book for the second laptop: a true copy, without the shop's keys, tokens or the sellers' IDs. key: the second laptop's own, for the site."""
    from agent import DEFAULT_AI
    d = tempfile.mkdtemp()
    f = os.path.join(d, "c.db")
    try:
        src, out = sqlite3.connect(store.path, timeout=20), sqlite3.connect(f)
        try:
            src.backup(out)
        finally:
            src.close()
        out.execute("PRAGMA foreign_keys=OFF")
        for (t,) in out.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():      # the main book's log stays there; the copy guards its own from its first opening
            out.execute('DROP TRIGGER "%s"' % t)
        sec = json.loads(out.execute("SELECT value FROM settings WHERE key='secret'").fetchone()[0])
        for (t,) in out.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            if t not in TABLES:
                out.execute('DELETE FROM "%s"' % t)
        ai = {k: v for k, v in (json.loads((out.execute("SELECT value FROM settings WHERE key='ai'").fetchone() or ["{}"])[0]) or {}).items() if k in DEFAULT_AI and k != "api_key"}
        sy = json.loads((out.execute("SELECT value FROM settings WHERE key='sync'").fetchone() or ["{}"])[0]) or {}
        out.executemany("DELETE FROM settings WHERE key=?", [(k,) for (k,) in out.execute("SELECT key FROM settings").fetchall() if k not in KEEP])
        if ai:
            out.execute("INSERT OR REPLACE INTO settings VALUES ('ai',?)", (json.dumps(ai, ensure_ascii=False),))
        if sy.get("key") and key:
            sy = {k: v for k, v in sy.items() if k in ("url", "prefix", "price_pending", "server_n", "last_ok", "demo_reset_seen", "ids_v2_after_reset", "pulled_n")
                  or k.startswith("sent_") or k in ("trial_invoices", "server_codes")}
            out.execute("INSERT OR REPLACE INTO settings VALUES ('sync',?)", (json.dumps(dict(sy, key=key), ensure_ascii=False),))
        # its own numbers go on from the last one the book knows
        head = first_no(store.mode, pre, 0)[:-6]
        n = max([int(x[len(head):]) for (x,) in out.execute("SELECT number FROM invoices WHERE number LIKE ?", (head + "%",)) if x[len(head):].isdigit()]
                + [int(x[len(head):]) for x in (store.setting("till_alias", {}) or {}) if x.startswith(head) and x[len(head):].isdigit()] + [0])
        out.execute("CREATE TABLE off_scan (number TEXT PRIMARY KEY, scan TEXT)")
        nums = [x for (x,) in out.execute("SELECT number FROM invoices WHERE kind='sale'").fetchall()] + [head + "%06d" % (n + i) for i in range(1, NUMBERS + 1)]
        out.executemany("INSERT OR REPLACE INTO off_scan VALUES (?,?)", [(x, core.Store.scan_of(sec, x)) for x in nums])
        out.commit()
        out.execute("VACUUM")
        out.close()
        with open(f, "rb") as fh:
            return {"mode": store.mode, "book": book_id(store), "pre": pre, "n": n, "full": 1}, fh.read()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _twin(s, q):
    """The same sale, done here just before the line was cut: its answer never arrived, so it was made again there."""
    d, r = q["a"][0], q["res"]
    kind = "sale" if q["m"] == "create_sale" else "purchase"
    x = s.one("""SELECT number FROM invoices WHERE kind=? AND user_id=? AND customer_name=? AND total=? AND number NOT LIKE ?
                 AND created_at BETWEEN ? AND ? ORDER BY created_at DESC LIMIT 1""",
              (kind, q["uid"], d.get("customer_name") or "", r["total"], "%" + q["pre"] + "_0%", core_shift(q["ts"], -180), core_shift(q["ts"], 5)))
    return x["number"] if x else None


def core_shift(ts, sec):
    import datetime as dt
    return (dt.datetime.fromisoformat(ts) + dt.timedelta(seconds=sec)).isoformat(sep=" ")


def _alias(s, off, main):
    a = dict(s.setting("till_alias", {}) or {})
    a[off] = main
    s.set_setting("till_alias", dict(list(a.items())[-500:]))


def _done(s, q):
    """Is this press in the book already? (Its name is saved together with what it did.)"""
    if (q.get("res") or {}).get("number"):
        return bool(s.one("SELECT 1 FROM invoices WHERE number=?", (q["res"]["number"],)))
    return bool(s.one("SELECT 1 FROM presses WHERE u=?", (q["u"],)))


def replay(hub, dev, q):
    """One line of the second laptop's list. {"st": "done"} once it is in the book (also when it already was), "stuck" when it can't be
    written (the owner is told everything about it), "wait" while the same press is still running here."""
    import ops
    import sync_client
    app, m, u = hub.app, str(q["m"]), str(q["u"])
    with hub.rl:
        import desk
        desk.before(app)                                  # what the sellers did on the site comes first: this press may be about it
        j = hub._j("SELECT r FROM j WHERE u=?", (u,))
        if j and j[0][0] is None and u in hub.doing:
            return {"st": "wait"}
        with app.lock:
            s = app.store
            if q.get("book") != book_id(s):
                if str(q.get("book")).startswith("demo-"):       # practice, and the shop has opened its real book since
                    return {"st": "done"}
                return _stuck(hub, q, "الدفتر المفتوح في اللابتوب الرئيسي غير اللي انباع منه")
            no = (q.get("res") or {}).get("number")
            sold = m in ("create_sale", "create_purchase")
            if m == "lost":
                return _stuck(hub, q, "طفى اللابتوب وهي تنحفظ، وما نقدر نتأكد منها")
            if _done(s, q):
                return {"st": "done"}
            main = None
            if j and j[0][0] is not None:                         # it was done here, only the answer was lost
                r = json.loads(j[0][0])
                if r.get("ok") and not sold:
                    return {"st": "done"}
                main = (r.get("data") or {}).get("number") if r.get("ok") else None
            elif j and sold:                                      # this program was closed in the middle of it
                main = _twin(s, q)
            if main:
                if main != no:
                    _alias(s, no, main)
                    ops.notify(s, "till", "فاتورة لها رقمين", "الفاتورة المطبوعة %s من «%s» محفوظة هنا برقم %s. هي نفسها، انحسبت مرة وحدة." % (no, dev["name"], main))
                return {"st": "done"}
            if not s.one("SELECT 1 FROM users WHERE id=? AND active=1", (q["uid"],)):
                q["uid"] = s.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")["id"]
            hub._j("INSERT OR REPLACE INTO j (u,dev,m,t,r) VALUES (?,?,?,?,NULL)", (u, dev["id"], m, time.time()))
            from till_link import till_api_class
            api = till_api_class()(app, dev)
            api._uid = q["uid"]
            code = q.get("code") or {}
            for k in range(int(code.get("used") or 0)):           # a new piece that already came down from the site, before this list
                p = s.one("SELECT id FROM pieces WHERE code=?", ("%s%06d" % (code["pre"], code["from"] + k),))
                if p and not s.one("SELECT 1 FROM invoice_items WHERE piece_id=?", (p["id"],)):
                    s.db.execute("DELETE FROM pieces WHERE id=?", (p["id"],))
            had = sync_client._cfg(s).get("price_pending")
            core._PAST.d = {"u": u, "late": True, "ts": q["ts"], "prices": q.get("prices"), "code": {"pre": code["pre"], "from": code["from"]} if code else None,
                            "vno": q.get("vno"), "card": q.get("card"), "ops": {x["id"]: x for x in q.get("ops") or []}}
            s.db.execute("INSERT OR IGNORE INTO presses VALUES (?,?)", (u, q["ts"]))      # saved with the first thing it saves
            try:
                f = {"create_sale": _sale, "create_purchase": _purchase, "shift_open": _shift, "set_prices": _prices, "users": _users}.get(m)
                if m == "assistant_do" and q["a"][0] == "set_prices":
                    f = _prices
                if m == "assistant_do" and q["a"][0] == "shift_open":
                    f = _shift
                if f:
                    r = f(hub, dev, api, s, q)
                elif m.startswith("stocktake_") and m != "stocktake_start" and not s.one("SELECT 1 FROM stocktakes WHERE id=?", (str(q["a"][0]),)):
                    r = {"ok": False, "quiet": True}              # the count it belongs to could not be written: said once
                else:
                    core._PAST.d["prices"] = q.get("prices")
                    api._app = _Counter(app) if m.startswith("stocktake_") else app
                    r = getattr(api, m)(*q["a"])
            except Exception as e:
                s.db.rollback()
                r = {"ok": False, "error": repr(e)}
            finally:
                core._PAST.d = None
            if q.get("price_sent") and not had:                   # the site has this price already, or a newer one
                c = sync_client._cfg(s)
                if c.get("price_pending"):
                    c["price_pending"] = False
                    sync_client._save(s, c)
            if not r.get("ok"):
                s.db.rollback()
                hub._j("DELETE FROM j WHERE u=?", (u,))
                return {"st": "stuck"} if r.get("quiet") else _stuck(hub, q, str(r.get("error") or ""))
            if q.get("found"):
                s.db.execute("UPDATE stocktakes SET result=? WHERE id=?", (q["found"], str(q["a"][0])))
            s.db.execute("INSERT OR IGNORE INTO presses VALUES (?,?)", (u, q["ts"]))
            s.db.commit()
            hub._j("UPDATE j SET r=? WHERE u=?", (json.dumps({"ok": True, "data": {"number": no} if sold else None}), u))
            if sold:
                x = s.one("SELECT total FROM invoices WHERE number=?", (no,))
                after = core.features(s).get("shifts") is not False and s.one("SELECT 1 FROM shifts WHERE opened_at<=? AND closed_at IS NULL AND desk IS NULL", (q["ts"],)) is None
                hub.late.append((m, float(x["total"]), after))
            return {"st": "done"}


class _Counter:
    """The program, for a count that was made on the other laptop: nobody here is asked where the count is open."""
    def __init__(self, app):
        self._a = app

    def __getattr__(self, k):
        if k == "_hub":
            return None
        return getattr(self._a, k)

    def __setattr__(self, k, v):
        object.__setattr__(self, k, v) if k == "_a" else setattr(self._a, k, v)


def _users(hub, dev, api, s, q):
    for row in q["a"][0]:
        old = s.one("SELECT id FROM users WHERE id=?", (row["id"],))
        if old:
            s.db.execute("UPDATE users SET %s WHERE id=?" % ",".join('"%s"=?' % k for k in row), list(row.values()) + [row["id"]])
        else:
            s.db.execute("INSERT INTO users (%s) VALUES (%s)" % (",".join('"%s"' % k for k in row), ",".join("?" * len(row))), list(row.values()))
    s.db.commit()
    return {"ok": True}


def _stuck(hub, q, why):
    import ops
    d, r = (q.get("a") or [{}])[0], q.get("res") or {}
    if isinstance(d, dict) and r.get("number"):
        body = "%s %s · %s · %s %s · %s ر.ي\n%s\nالسبب: %s\nاكتبها يدوي بعد ما تراجعها." % (
            "سند شراء" if q["m"] == "create_purchase" else "فاتورة بيع", r["number"], q["ts"][:16], d.get("customer_name") or "", d.get("customer_phone") or "",
            "{:,.0f}".format(float(r.get("total") or 0)), "\n".join("• " + str(x) for x in q.get("what") or []), why)
    else:
        what = " · ".join(str(x)[:60] for x in q.get("a") or [] if isinstance(x, (str, int, float)) and str(x) and not re.fullmatch(r"[0-9a-f]{32}", str(x)))
        body = "%s%s · %s\nالسبب: %s\nراجعها وأعدها إذا لازم." % (NAMES.get(q["m"], "عملية"), " (%s)" % what if what else "", q["ts"][:16], why)
    ops.notify(hub.app.store, "till", "عملية من اللابتوب الثاني ما انحفظت", body)
    print("till stuck:", q["m"], why, flush=True)
    return {"st": "stuck"}


def _sale(hub, dev, api, s, q):
    """As it was sold there. A piece that is no longer here (sold on both) goes in as gold sold by weight, so the money and the paper
    stay right, and the owner is told."""
    import ops
    d, twice = json.loads(json.dumps(q["a"][0])), []
    for k in ("seen", "seen24", "vip_card"):
        d.pop(k, None)
    d["adjust_reason"] = q["res"].get("adjust_reason") or d.get("adjust_reason") or ""
    for i, it in enumerate(d["items"]):
        if it.get("weighed") or not it.get("code"):
            continue
        code = str(it["code"]).strip().upper()
        was = q["pieces"].get(code) or {}
        p = s.one("SELECT id, code, status FROM pieces WHERE code=?", (code,))
        if not p and was.get("id"):                    # it came from the site to the other laptop, and never reached this one
            keys = [k for k in was if k in {c["name"] for c in s.q("PRAGMA table_info(pieces)")}]
            s.db.execute("INSERT INTO pieces (%s) VALUES (%s)" % (",".join('"%s"' % k for k in keys), ",".join("?" * len(keys))), [was[k] for k in keys])
            continue
        if p and p["status"] == "sold" and not s.one("SELECT 1 FROM invoice_items WHERE piece_id=?", (p["id"],)):
            s.db.execute("UPDATE pieces SET status='available' WHERE id=?", (p["id"],))      # the site told this laptop about this very sale first
            continue
        if p and (p["status"] == "available" or p["status"] == "reserved" and was.get("status") == "reserved"):
            continue
        mk = it.get("making")
        d["items"][i] = {"weighed": {"type": was["type"], "weight": round(float(was["weight"]) + float(it.get("resize") or 0), 3), "karat": was["karat"],
                                     "making_mode": was["making_mode"], "making_value": was["making_value"] if mk in (None, "") else mk,
                                     "note": was.get("title") or was["type"]}, "gram_price": it.get("gram_price"), "_own": True}
        if it.get("sum") is not None:
            d["items"][i]["sum"] = it["sum"]
        old = s.one("""SELECT i.number FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN pieces p ON p.id=ii.piece_id
                       WHERE p.code=? AND i.status='ok' ORDER BY i.created_at DESC LIMIT 1""", (code,))
        twice.append("القطعة %s: %s" % (code, "انباعت كمان في فاتورة %s" % old["number"] if old and p and p["status"] == "sold"
                                        else "محجوزة هنا" if p and p["status"] == "reserved" else "مو متاحة هنا"))
    core._PAST.d.update(no=q["res"]["number"], total=q["res"]["total"], vno=q.get("vno"))
    r = api.create_sale(d)
    core._PAST.d.update(no=None, total=None)
    if r.get("ok") and twice:
        ops.notify(s, "till", "راجع قطعة انباعت مرتين", "فاتورة %s من «%s» وقت انقطاع الاتصال:\n%s\nالفاتورة ومبلغها محفوظين. راجع أي قطعة طلعت فعلاً." % (
            q["res"]["number"], dev["name"], "\n".join(twice)))
    return r


def _purchase(hub, dev, api, s, q):
    core._PAST.d.update(no=q["res"]["number"])
    r = api.create_purchase(dict(q["a"][0], id_token=None))
    core._PAST.d.update(no=None)
    if r.get("ok"):                                    # how much came from the drawer: as it was there
        s.db.execute("UPDATE invoices SET cash_out=? WHERE number=?", (q["res"].get("cash_out"), q["res"]["number"]))
        if q.get("id_img"):
            import base64, io, seller_id
            from PIL import Image
            seller_id.save(s, q["res"]["number"], Image.open(io.BytesIO(base64.b64decode(q["id_img"]))).convert("RGB"))
        s.db.commit()
    return r


def _shift(hub, dev, api, s, q):
    """One drawer, one shift: the shift opened there is the one open here, from the earlier of the two times."""
    import ops
    sh = ops.current_shift(s, q["uid"]) or s.one("SELECT * FROM shifts WHERE opened_at>=? AND desk IS NULL ORDER BY opened_at LIMIT 1", (q["ts"],))
    if not sh:
        return getattr(api, q["m"])(*q["a"])
    import book
    for r in q.get("ops") or []:                       # its own drawer's money joins this one when the whole list has arrived (finish)
        if r["kind"] == "open" and r["ref"] != sh["id"]:
            book.take(s, r, 0)
            s.set_setting("book_join", dict(s.setting("book_join") or {}, **{r["ref"]: sh["id"]}))
    if sh["opened_at"] > q["ts"]:
        before = s.one("SELECT MAX(closed_at) c FROM shifts WHERE desk IS NULL AND id<>?", (sh["id"],))["c"] or ""
        s.db.execute("UPDATE shifts SET opened_at=? WHERE id=?", (max(q["ts"], before), sh["id"]))
        s.db.commit()
    return {"ok": True}


def _prices(hub, dev, api, s, q):
    core._PAST.d.pop("prices", None)
    cur = s.current_prices()
    if cur and cur["created_at"] >= q["ts"]:           # a newer price was entered here
        return {"ok": True}
    return getattr(api, q["m"])(*q["a"])


def finish(hub, dev, q=None):
    """The whole list has arrived: what the second laptop already gave to the site is not sent again, and one message for the owner
    about sales the site never heard of."""
    import ops
    import sync_client
    with hub.app.lock:
        import book
        for a, b in (hub.app.store.setting("book_join") or {}).items():
            for c, v in book.curs(hub.app.store, "d:" + a).items():
                if abs(v) > .004:
                    book.moved(hub.app.store, core.new_id(), {"id": "", "name": "البرنامج"}, a, b, c, v)
        if hub.app.store.setting("book_join"):
            hub.app.store.set_setting("book_join", None)
    late, hub.late = hub.late, []
    x = (q or {}).get("sync") or {}
    with hub.app.lock:
        s = hub.app.store
        c = sync_client._cfg(s)
        if x and c.get("key") and (q or {}).get("book") == book_id(s):
            for k in ("sent_invoices", "sent_pieces", "sent_voids"):
                c[k] = list(set(c.get(k) or []) | set(x.get(k) or []))[-20000:]
            c["sent_refs"] = dict(list(dict(c.get("sent_refs") or {}, **(x.get("sent_refs") or {})).items())[-5000:])
            sync_client._save(s, c)
        sales, after = [y for y in late if y[0] == "create_sale"], sum(1 for y in late if y[2])
        if late and (after or not x.get("ok")):
            buys = len(late) - len(sales)
            ops.notify(s, "till", "وصل شغل اللابتوب الثاني", "كان يشتغل والرئيسي مو متصل: %d فاتورة بمبلغ %s ر.ي%s. كلها محفوظة الآن.%s" % (
                len(sales), "{:,.0f}".format(sum(y[1] for y in sales)), "، و%d سند شراء" % buys if buys else "",
                "\nمنها %d ما دخلت في عدّ الدرج. راجع الدرج والجرد." % after if after else ""))
    sy = getattr(hub.app, "_sync", None)
    if hasattr(sy, "poke"):
        sy.poke()
    return {"st": "ok"}


# ================================================================ on the second laptop
class Copy(core.Store):
    """The copy of the book. The invoice's barcode comes ready from the main laptop: what makes it stays there."""
    alone = True

    def __init__(self, mode, d):
        super().__init__(mode, d)
        if not self.setting("secret"):
            self.set_setting("secret", secrets.token_hex(32))

    def invoice_scan_code(self, number):
        number = str(number or "").strip().upper()
        r = self.one("SELECT scan FROM invoices WHERE number=? AND scan IS NOT NULL", (number,)) or self.one("SELECT scan FROM off_scan WHERE number=?", (number,))
        return r["scan"] if r else number

    def parse_invoice_scan(self, payload):
        p = str(payload or "").strip().upper()
        r = self.one("SELECT number FROM invoices WHERE scan=?", (p,)) or self.one("SELECT number FROM off_scan WHERE scan=?", (p,))
        return (self.setting("till_alias", {}) or {}).get(r["number"], r["number"]) if r else None


class _App:
    """The program around the copy: what the staff functions need, and its own line to the site."""
    def __init__(self, store):
        self.lock, self.store = threading.RLock(), store
        self.server = self._sync = self.analytics = self.agent = self._hub = self.window = self._bak = None
        self.base_logo, self.last_activity = "", time.time()
        from agent import SalesAgent
        self.agent = SalesAgent(store, self.lock, None)


class _Site(threading.Thread):
    """The second laptop's own rounds with the site, only while it works alone."""
    def __init__(self, app, every):
        super().__init__(daemon=True, name="till-site")
        self.app, self.every, self.ev, self.off = app, every, threading.Event(), False

    def poke(self):
        self.ev.set()

    def run(self):
        import sync_client
        while not self.off:
            try:
                sync_client.run_once(self.app.store, timeout=20, lock=self.app.lock)
            except Exception as e:
                print("till site:", repr(e), flush=True)
            self.ev.wait(self.every)
            self.ev.clear()

    def stop(self):
        """Ends, and waits for a round that is on its way (its answer belongs in the copy)."""
        import sync_client
        self.off = True
        self.ev.set()
        if sync_client._ROUND.acquire(timeout=25):
            sync_client._ROUND.release()


_ALONE = None


def alone_api():
    """The program's functions on the copy. Each one that changes the book is written in the list first."""
    global _ALONE
    if _ALONE:
        return _ALONE
    from till_link import till_api_class, READS, MAIN_ONLY
    base = till_api_class()

    class Alone(base):
        pass

    def wrap(n):
        def f(self, *a):
            return self._off._do(n, list(a), None)
        f.__name__ = n
        return f
    for n in dir(base):
        if n.startswith("_") or n in HERE or n in MAIN_ONLY or READS.match(n) or not callable(getattr(base, n)):
            continue
        setattr(Alone, n, wrap(n))
    _ALONE = Alone
    return Alone


class Off:
    def __init__(self, folder):
        self.dir = os.path.join(folder, "till_copy")
        self.lk = threading.RLock()
        self.on, self.app, self.api, self.v, self.sent = False, None, None, 0, 0
        self.site, self.prn, self.every, self.tl = None, None, 30, threading.local()
        self.head = self._head()
        self.wdb = None
        self.got, self.cost = 0, 0
        if self.head and self.waiting():
            self._mend()

    # ---- small things
    def _head(self):
        try:
            with open(os.path.join(self.dir, "copy.json"), encoding="utf-8") as f:
                d = json.load(f)
            return d if os.path.exists(os.path.join(self.dir, d["mode"] + ".db")) else {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def ready(self):
        return bool(self.head)

    def _w(self, sql, a=()):
        with self.lk:
            if self.wdb is None:
                f = os.path.join(self.dir, "wait.db")
                if not os.path.exists(f) and not sql.startswith("INSERT"):
                    return []
                os.makedirs(self.dir, exist_ok=True)
                self.wdb = sqlite3.connect(f, check_same_thread=False)
                self.wdb.execute("PRAGMA synchronous=FULL")
                self.wdb.execute("CREATE TABLE IF NOT EXISTS w (id INTEGER PRIMARY KEY AUTOINCREMENT, u TEXT, st TEXT, q TEXT)")
                self.wdb.execute("CREATE TABLE IF NOT EXISTS hi (k TEXT PRIMARY KEY, n INTEGER)")
            r = self.wdb.execute(sql, a).fetchall()
            self.wdb.commit()
            return r

    def waiting(self):
        return self._w("SELECT id, u, q FROM w WHERE st<>'stuck' ORDER BY id")

    def count(self):
        return sum(1 for r in self.waiting() if json.loads(r[2])["m"] in ("create_sale", "create_purchase"))

    def owes(self):
        """Something was done alone, and the main laptop has not taken all of it yet."""
        return bool(self.head.get("owe") or self.waiting())

    def net(self):
        """(the site's address, this laptop's own key), or None."""
        if not self.head:
            return None
        try:
            db = sqlite3.connect(os.path.join(self.dir, self.head["mode"] + ".db"), timeout=3)
            try:
                c = json.loads(db.execute("SELECT value FROM settings WHERE key='sync'").fetchone()[0])
            finally:
                db.close()
            return (c["url"].rstrip("/"), c["key"]) if c.get("url") and c.get("key") else None
        except (sqlite3.Error, TypeError, ValueError, KeyError):
            return None

    def _save_head(self):
        from till_link import _write
        _write(os.path.join(self.dir, "copy.json"), self.head)

    def _mend(self):
        """This program was closed in the middle of a sale: it is in the copy (then it is sent), or it never happened."""
        for i, u, q in self._w("SELECT id, u, q FROM w WHERE st='new'"):
            q = json.loads(q)
            try:
                self._open()
                s = self.app.store
                if q.get("no") and s.one("SELECT 1 FROM invoices WHERE number=?", (q["no"],)):
                    self._keep(i, dict(q, u=u), s.invoice(q["no"]))
                    continue
                if not q.get("no") and (s.one("SELECT 1 FROM presses WHERE u=?", (u,)) or q["m"] == "stocktake_add"):
                    if q["m"] in USERS:
                        q.update(m="users", a=[s.q("SELECT * FROM users")])
                    self._w("UPDATE w SET st='ok', q=? WHERE id=?", (json.dumps(q, ensure_ascii=False, default=str), i))
                    continue
            except Exception as e:
                print("till mend:", repr(e), flush=True)
                if q.get("no"):                               # the copy itself is damaged: the owner is told, never silence
                    q["m"], q["res"] = "lost", {"number": q["no"], "total": 0}
                    self._w("UPDATE w SET st='ok', q=? WHERE id=?", (json.dumps(q, ensure_ascii=False, default=str), i))
                    continue
            self._w("DELETE FROM w WHERE id=?", (i,))

    # ---- the copy, refreshed while the line is good
    def take(self, head, blob):
        with self.lk:
            if self.on or self.owes():
                return False
            self._close()
            os.makedirs(self.dir, exist_ok=True)
            f = os.path.join(self.dir, head["mode"] + ".db")
            with open(f + ".new", "wb") as fh:
                fh.write(blob)
                fh.flush()
                os.fsync(fh.fileno())
            for x in os.listdir(self.dir):             # another book before (the trial): gone
                if x.endswith((".db", "-journal")) and x not in ("wait.db", head["mode"] + ".db"):
                    os.remove(os.path.join(self.dir, x))
            os.replace(f + ".new", f)
            self.head, self.got = head, time.time()
            self._save_head()
            return True

    def photo(self, name, blob=None):
        """Where a piece's photo is kept here (blob: keeps it)."""
        d = os.path.join(self.dir, "media", self.head.get("mode") or "x")
        f = os.path.join(d, os.path.basename(name))
        if blob is not None:
            os.makedirs(d, exist_ok=True)
            with open(f + ".tmp", "wb") as fh:
                fh.write(blob)
            os.replace(f + ".tmp", f)
        return f

    def wipe(self):
        if self.site:
            self.site.off = True
        if self.prn:
            self.prn.off = True
        with self.lk:
            self.on = False
            self._close()
            if self.wdb:
                self.wdb.close()
                self.wdb = None
            self.head = {}
            shutil.rmtree(self.dir, ignore_errors=True)

    def _open(self):
        if self.app is None:
            core.SKEW = float(self.head.get("skew") or 0)
            s = Copy(self.head["mode"], self.dir)
            s.set_setting("code_prefix", self.head["pre"])
            self.app = _App(s)
            self.api = alone_api()(self.app, {"id": "second"})
            self.api._off = self

    def _close(self):
        if self.prn:                                # a paper on its way comes out first
            self.prn.stop()
            self.prn = None
        if self.app is not None:
            with self.app.lock:
                self.app.store.db.close()
            self.app = self.api = None

    # ---- alone
    def enter(self, who=None):
        """The main laptop is not there: the copy opens, and whoever was signed in stays signed in."""
        with self.lk:
            if self.on or not self.head:
                return self.on
            try:
                self._open()
            except Exception as e:
                print("till copy:", repr(e), flush=True)
                self.app = self.api = None
                return False
            self.api._uid = None
            if who:
                self.api.login(*who)
            self.on, self.v = True, self.v + 1
            if (self.app.store.setting("sync", {}) or {}).get("key"):
                self.site = self.app._sync = _Site(self.app, self.every)
                threading.Timer(min(3, self.every), self.site.start).start()
                import desk_print                    # the phones' papers come out here while the main laptop is away
                if self.prn:
                    self.prn.stop()
                self.prn = desk_print.Printer(self.app, second=self._print)
                self.prn.start()
            return True

    def call(self, m, a, u):
        """A button pressed while alone. None: the line came back just now, ask the main laptop."""
        api = self.api
        if not self.on or api is None:
            return None
        fn = None if m.startswith("_") else getattr(api, m, None)
        if not callable(fn):
            return {"ok": False, "error": "أمر غير معروف"}
        self.tl.u = u
        try:
            r = self._print(m, a) if m in PRINTS else fn(*a)
            return None if r is None else json.loads(json.dumps(r, ensure_ascii=False, default=str))
        except sqlite3.ProgrammingError:                          # the copy was closed under it: the main laptop is back
            if self.on:
                raise
            return None
        except (TypeError, core.GoldError) as e:
            return {"ok": False, "error": str(e)}

    def _do(self, m, a, _):
        """One press that changes the book: written in the list, done on the copy, then marked done."""
        from till_link import till_api_class
        fn = getattr(till_api_class(), m)
        if getattr(self.tl, "deep", False):                        # part of another press
            return fn(self.api, *a)
        if m == "book_do" and a and a[0] == "golive" and self.on:    # outside the lock: a slow line never holds the program
            import book
            try:
                book.ask_first(self.app, True)
            except core.GoldError as e:
                return {"ok": False, "error": str(e)}
        with self.lk:
            if not self.on:
                return None
            if m == "assistant_do" and a and a[0] in ("whatsapp", "backup"):
                return fn(self.api, *a)
            if not self.head.get("full") and m not in AGAIN:       # the main laptop is one update behind: it would not understand the rest yet
                return {"ok": False, "error": "هذا يحتاج اللابتوب الرئيسي مرة وحدة بعد التحديث. افتح البرنامج فيه وانتظر دقيقة"}
            u, self.tl.u = getattr(self.tl, "u", None) or uuid.uuid4().hex, None
            api, s = self.api, self.app.store
            d = a[0] if a and isinstance(a[0], dict) else {}
            q = {"m": m, "a": _clean(fn, a), "uid": api._uid, "book": self.head["book"], "pre": self.head["pre"], "ts": core.now()}
            idc = getattr(api, "_idcard", None) if m == "create_purchase" and d.get("id_token") else None
            with self.app.lock:
                q["prices"] = s.current_prices()
                if m == "create_sale":
                    q["pieces"] = {}
                    for it in d.get("items") or []:
                        c = str(it.get("code") or "").strip().upper()
                        if c and not it.get("weighed"):
                            q["pieces"][c] = s.one("SELECT * FROM pieces WHERE code=?", (c,)) or {}
                if m in ("create_sale", "create_purchase"):
                    k = "S" if m == "create_sale" else "P"
                    head = first_no(s.mode, self.head["pre"], 0)[:-7] + k
                    q["no"] = head + "%06d" % self._next(k, "invoices", "number", head)
                q["code"] = {"pre": self.head["pre"], "from": self._next("C", "pieces", "code", self.head["pre"])}
                if m in ("create_sale", "debt_pay", "book_do"):
                    q["vno"] = {k: v + "%05d" % self._next(v, "vouchers", "number", v) for k, v in (("debt", self._vno("DB")), ("receipt", self._vno("RC"))) +
                                ((("out", self._vno("PY")), ("pledge", self._vno("RH"))) if m == "book_do" else ())}
                if m == "card_issue":
                    h = "9%02d" % (self.head.get("idx", 0) % 100)
                    q["card"] = h + "%04d" % max(self._next("V", "cards", "number", "VIP-" + h), self._next("V", "cards", "number", "GFT-" + h))
                users = {r["id"]: r for r in s.q("SELECT * FROM users")} if m in USERS else None
            if not self.head.get("owe"):
                self.head["owe"] = True
                self._save_head()
            self._w("INSERT INTO w (u,st,q) VALUES (?,'new',?)", (u, json.dumps(q, ensure_ascii=False, default=str)))
            i = self._w("SELECT MAX(id) FROM w")[0][0]
            p = core._PAST.d = {"u": u, "ts": q["ts"], "no": q.get("no"), "vno": q.get("vno"), "card": q.get("card"), "code": dict(q["code"])}
            self.tl.deep = True
            r = None
            try:
                if m == "pw_reset_finish":                         # it asks the site first: the program is not held up meanwhile
                    r = fn(api, *a)
                else:
                    import contextlib, sync_client             # these two ask the site while the book is held: a round on its way ends first, or each waits for the other
                    with sync_client._ROUND if m in ("close_day", "stocktake_start") else contextlib.nullcontext(), self.app.lock:
                        s.db.execute("INSERT OR IGNORE INTO presses VALUES (?,?)", (u, q["ts"]))      # saved with the first thing it saves
                        r = fn(api, *a)
                        if r.get("ok"):
                            s.db.commit()
                        else:
                            s.db.rollback()
            finally:
                core._PAST.d, self.tl.deep = None, False
                if not (r and r.get("ok")):
                    self._w("DELETE FROM w WHERE id=?", (i,))
            if not r.get("ok"):
                return r
            if p.get("made"):                                   # the money and weight lines exactly as they were written here
                import book
                q["ops"] = book.dump(s, p["made"])
            q["code"]["used"] = p["code"].get("n", 0)
            if q["code"]["used"]:
                self._used("C", q["code"]["from"] + q["code"]["used"] - 1)
            if users is not None:
                with self.app.lock:
                    q.update(m="users", a=[[x for x in s.q("SELECT * FROM users") if users.get(x["id"]) != x]])
            if m == "stocktake_close":                         # the count is what it found that day, whatever moved since
                q["found"] = s.one("SELECT result FROM stocktakes WHERE id=?", (str(a[0]),))["result"]
            if idc and idc.get("token") == d.get("id_token"):
                import base64, seller_id
                q["id_img"] = base64.b64encode(seller_id.jpeg(idc["img"])).decode()
            self._keep(i, q, r["data"] if q.get("no") else None)
            self.v += 1
            return r

    def _keep(self, i, q, inv):
        if inv:
            q["res"] = {"number": inv["number"], "total": inv["total"], "adjust_reason": inv.get("adjust_reason"), "cash_out": inv.get("cash_out")}
            q["what"] = ["%s %s · %s جم · %s" % (x.get("description") or "", x.get("code") or "", x["weight"], "{:,.0f}".format(x["line_total"])) for x in inv["items"]]
            self._used(inv["number"][-7:-6], int(inv["number"][-6:]))
        for v in (q.get("vno") or {}).values():
            if self.app.store.one("SELECT 1 FROM vouchers WHERE number=?", (v,)):
                self._used(v[:-5], int(v[-5:]))
        self._w("UPDATE w SET st='ok', q=? WHERE id=?", (json.dumps(q, ensure_ascii=False, default=str), i))

    def _used(self, k, n):
        self._w("INSERT INTO hi VALUES (?,?) ON CONFLICT(k) DO UPDATE SET n=MAX(n,excluded.n)", (k, n))

    def _next(self, k, table, col, head):
        """The next of its own numbers: after the last in the copy and the last ever used on this laptop, printed or not."""
        s = self.app.store
        x = [r["x"] for r in s.q("SELECT %s x FROM %s WHERE %s LIKE ?" % (col, table, col), (head + "%",))]
        if col == "number" and table == "invoices":
            x += list(s.setting("till_alias", {}) or {})
        n = max([int(y[len(head):]) for y in x if y.startswith(head) and y[len(head):].isdigit()] + [0])
        h = self._w("SELECT n FROM hi WHERE k=?", (k,))
        return max(n, h[0][0] if h else 0) + 1

    def _vno(self, pre):
        return "%s-9%03d" % (pre, self.head.get("idx", 0))

    def _print(self, m, a, api=None):
        """On the printer plugged into this laptop, if there is one. api: for the phones' papers, whoever is signed in here."""
        import devices
        api = api or self.api
        a = list(a) + [None] * ((2 if m == "print_invoice" else 3) - len(a))
        real = [p for p in devices.printers() if not any(v in p["name"].lower() for v in devices.VIRTUAL)]
        names = [p["name"] for p in real]
        o = dict(a[-1] or {})
        if m == "print_label":
            a[1] = a[1] or 1
            if os.name == "nt" and o.get("pr") not in names:
                o["pr"] = next((x for x in names if any(w in x.lower() for w in ("zebra", "zdesigner", "zpl", "label"))), "")
                if not o["pr"]:
                    return {"ok": True, "data": "no_printer"}
            a[-1] = o
            return getattr(api, m)(*a)
        if o.get("pr") not in names:
            pick = next((p["name"] for p in real if p["default"]), "")
            if os.name == "nt" and not pick:
                return {"ok": True, "data": "no_printer"}
            o["pr"] = pick
        a[-1] = o
        return getattr(api, m)(*a)

    # ---- the line is back
    def back(self, link):
        """Everything done alone goes to the main laptop first. True when nothing is left and the main one can take over."""
        import sync_client
        n, sync = 0, None
        while True:
            rows = self.waiting()
            if not rows:
                break
            sent = None
            if self.app is not None:
                with self.app.lock:
                    c = sync_client._cfg(self.app.store)
                sent = bool(c.get("key")) and not c.get("price_pending")
            for i, u, q in rows:
                q = json.loads(q)
                while True:
                    h, _ = link._send(dict({k: v for k, v in q.items() if k != "no"}, op="replay", u=u, price_sent=sent), 40)
                    if h.get("st") != "wait":
                        break
                    time.sleep(.5)
                if h.get("st") not in ("done", "stuck"):
                    return False
                if h["st"] == "done":
                    self._w("DELETE FROM w WHERE id=?", (i,))
                else:
                    self._w("UPDATE w SET st='stuck' WHERE id=?", (i,))
                n += 1
        if self.head.get("owe"):
            if self.site:
                self.site.stop()
            if self.waiting():                       # one more, made meanwhile
                return False
            if self.app is None:
                self._open()
            s = self.app.store
            with self.app.lock:
                c = sync_client._cfg(s)
                if c.get("key"):
                    sync = {k: c.get(k) for k in ("sent_invoices", "sent_pieces", "sent_voids", "sent_refs")}
                    sync["ok"] = not sync_client._pending_sales(s, c)
            h, _ = link._send({"op": "late", "sync": sync, "book": self.head.get("book")}, 30)
            if h.get("st") != "ok":
                return False
            with self.lk:
                if self.waiting():
                    return False
                self.head.pop("owe", None)
                self._save_head()
            self.sent += n
        return True


def _clean(fn, a):
    """The press without the passwords typed in it (they were checked here, and are never written on the disk)."""
    import inspect
    names = [p for p in inspect.signature(fn).parameters][1:]

    def no(x):
        if isinstance(x, dict):
            return {k: "" if "password" in str(k) else no(v) for k, v in x.items()}
        return [no(y) for y in x] if isinstance(x, list) else x
    return ["" if i < len(names) and "password" in names[i] else no(x) for i, x in enumerate(a)]
