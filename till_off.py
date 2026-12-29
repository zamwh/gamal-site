# -*- coding: utf-8 -*-
"""The second laptop goes on selling when the main one is away (Dec 2026).

While the two are connected the second one keeps a copy of the book, refreshed after every change (keys and tokens are taken out before
it leaves the main laptop). When the line is cut it opens that copy and sells from it, with invoice numbers of its own that the main
laptop never gives out. Every sale is first written in a list on the disk (wait.db). When the line is back the list goes to the main
laptop, one by one, before anything else, and is written in the book as it happened: its time, its prices, its number, its total.

Only what a customer waits for is done alone: signing in, opening the shift, the day's gold price, selling, buying gold, printing.
The rest (the count, closing the day, exchange, gift cards, debts, settings…) waits for the main laptop.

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

import core

DOES = {"login", "logout", "shift_open", "create_sale", "create_purchase", "set_prices"}      # what it can do alone, besides looking and printing
PRINTS = {"print_invoice", "sheet_print"}
NEEDS = "هذا يحتاج اللابتوب الرئيسي، وهو مو متصل الآن"
NOT_ALONE = re.compile(r"^(supplier|report_sup|web_|session_path|chat_logs|analytics|interest|audit|backup_status|sync_status)")   # not in the copy
NUMBERS = 1000                 # so many invoice barcodes are made ready ahead
KEEP = {"shop", "shop_name", "links", "payments", "purchase", "reservation", "pound_weight", "min_scrap_margin", "min_making_gram", "single_branch",
        "multi_branch", "features_off", "restock", "closed_day", "web_holds", "policy", "credit_limit", "buy_price_range", "label_base", "public_url",
        "site_domains", "open_hours", "till_first", "till_alias", "piece_seq", "invoice_seq", "res_seq", "showcase", "ui_prefs",
        "single_shop_v1", "tg_link_v1", "one_shop_home_v1", "demo_clean_v1", "demo_reset_n"}
TABLES = {"branches", "users", "prices", "pieces", "invoices", "invoice_items", "exchanges", "trade_ins", "scrap_lots", "reservations", "customers",
          "shifts", "stocktakes", "cards", "card_tx", "debts", "vouchers", "settings"}


# ================================================================ on the main laptop
def book_id(s):
    import hashlib
    return s.mode + "-" + hashlib.sha256(("book|" + str(s.setting("secret"))).encode()).hexdigest()[:16]


def letters(n):
    """The second laptop's own letters in its invoice numbers: ZA, ZB … (never used again for another laptop)."""
    return "Z" + (chr(65 + n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)


def first_no(mode, pre, seq):
    return "%s%sS%06d" % ("D" if mode == "demo" else "", pre, seq)


def copy_of(store, pre):
    """The book for the second laptop: a true copy, without a single key, token or message in it."""
    d = tempfile.mkdtemp()
    f = os.path.join(d, "c.db")
    try:
        src, out = sqlite3.connect(store.path, timeout=20), sqlite3.connect(f)
        try:
            src.backup(out)
        finally:
            src.close()
        out.execute("PRAGMA foreign_keys=OFF")
        sec = json.loads(out.execute("SELECT value FROM settings WHERE key='secret'").fetchone()[0])
        for (t,) in out.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            if t not in TABLES:
                out.execute('DELETE FROM "%s"' % t)
        out.executemany("DELETE FROM settings WHERE key=?", [(k,) for (k,) in out.execute("SELECT key FROM settings").fetchall() if k not in KEEP])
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
            return {"mode": store.mode, "book": book_id(store), "pre": pre, "n": n}, fh.read()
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


def replay(hub, dev, q):
    """One line of the second laptop's list. {"st": "done"} once it is in the book (also when it already was), "stuck" when it can't be
    written (the owner is told everything about it), "wait" while the same press is still running here."""
    import ops
    app, m, u = hub.app, str(q["m"]), str(q["u"])
    with hub.rl:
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
            if sold and s.one("SELECT 1 FROM invoices WHERE number=?", (no,)):
                return {"st": "done"}
            if m == "lost":
                return _stuck(hub, q, "طفى اللابتوب وهي تنحفظ، وما نقدر نتأكد منها")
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
            core._PAST.d = {"ts": q["ts"], "prices": q.get("prices")}
            try:
                r = {"create_sale": _sale, "create_purchase": _purchase, "shift_open": _shift, "set_prices": _prices}[m](hub, dev, api, s, q)
            except Exception as e:
                s.db.rollback()
                r = {"ok": False, "error": repr(e)}
            finally:
                core._PAST.d = None
            if not r.get("ok"):
                hub._j("DELETE FROM j WHERE u=?", (u,))
                return _stuck(hub, q, str(r.get("error") or ""))
            hub._j("UPDATE j SET r=? WHERE u=?", (json.dumps({"ok": True, "data": {"number": no} if sold else None}), u))
            if sold:
                x = s.one("SELECT total FROM invoices WHERE number=?", (no,))
                closed = core.features(s).get("shifts") is not False and s.one("SELECT 1 FROM shifts WHERE opened_at<=? AND (closed_at IS NULL)", (q["ts"],)) is None
                hub.late.append((m, float(x["total"]), closed))
            return {"st": "done"}


def _stuck(hub, q, why):
    import ops
    d, r = (q.get("a") or [{}])[0], q.get("res") or {}
    if isinstance(d, dict) and r.get("number"):
        body = "%s %s · %s · %s %s · %s ر.ي\n%s\nالسبب: %s\nاكتبها يدوي بعد ما تراجعها." % (
            "سند شراء" if q["m"] == "create_purchase" else "فاتورة بيع", r["number"], q["ts"][:16], d.get("customer_name") or "", d.get("customer_phone") or "",
            "{:,.0f}".format(float(r.get("total") or 0)), "\n".join("• " + str(x) for x in q.get("what") or []), why)
    else:
        body = "%s · %s\nالسبب: %s" % ({"shift_open": "فتح وردية", "set_prices": "سعر الذهب"}.get(q["m"], q["m"]), q["ts"][:16], why)
    ops.notify(hub.app.store, "till", "عملية من اللابتوب الثاني ما انحفظت", body)
    print("till stuck:", q["m"], why, flush=True)
    return {"st": "stuck"}


def _sale(hub, dev, api, s, q):
    """As it was sold there. A piece that is no longer here (sold on both) goes in as gold sold by weight, so the money and the paper
    stay right, and the owner is told."""
    import ops
    d, twice = json.loads(json.dumps(q["a"][0])), []
    for k in ("seen", "seen24", "vip_card", "gift_card", "gift_amount"):
        d.pop(k, None)
    d["adjust_reason"] = q["res"].get("adjust_reason") or d.get("adjust_reason") or ""
    for i, it in enumerate(d["items"]):
        if it.get("weighed"):
            continue
        code = str(it["code"]).strip().upper()
        was = q["pieces"].get(code) or {}
        p = s.one("SELECT code, status FROM pieces WHERE code=?", (code,))
        if p and (p["status"] == "available" or p["status"] == "reserved" and was.get("status") == "reserved"):
            continue
        mk = it.get("making")
        d["items"][i] = {"weighed": {"type": was["type"], "weight": round(float(was["weight"]) + float(it.get("resize") or 0), 3), "karat": was["karat"],
                                     "making_mode": was["making_mode"], "making_value": was["making_value"] if mk in (None, "") else mk,
                                     "note": was.get("title") or was["type"]}, "gram_price": it.get("gram_price")}
        old = s.one("""SELECT i.number FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN pieces p ON p.id=ii.piece_id
                       WHERE p.code=? AND i.status='ok' ORDER BY i.created_at DESC LIMIT 1""", (code,))
        twice.append("القطعة %s: %s" % (code, "انباعت كمان في فاتورة %s" % old["number"] if old and p and p["status"] == "sold"
                                        else "محجوزة هنا" if p and p["status"] == "reserved" else "مو متاحة هنا"))
    core._PAST.d.update(no=q["res"]["number"], total=q["res"]["total"], vno=q["res"].get("debt_voucher"))
    r = api.create_sale(d)
    core._PAST.d.update(no=None, total=None, vno=None)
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
        s.db.commit()
    return r


def _shift(hub, dev, api, s, q):
    """One drawer, one shift: the shift opened there is the one open here, from the earlier of the two times."""
    import ops
    sh = ops.current_shift(s, q["uid"]) or s.one("SELECT * FROM shifts WHERE opened_at>=? ORDER BY opened_at LIMIT 1", (q["ts"],))
    if not sh:
        r = ops.open_shift(s, q["uid"], (q.get("a") or [0])[0] or 0)
        return {"ok": bool(r)}
    if sh["opened_at"] > q["ts"]:
        before = s.one("SELECT MAX(closed_at) c FROM shifts WHERE id<>?", (sh["id"],))["c"] or ""
        s.db.execute("UPDATE shifts SET opened_at=? WHERE id=?", (max(q["ts"], before), sh["id"]))
        s.db.commit()
    return {"ok": True}


def _prices(hub, dev, api, s, q):
    core._PAST.d.pop("prices", None)
    cur = s.current_prices()
    if cur and cur["created_at"] >= q["ts"]:           # a newer price was entered here
        return {"ok": True}
    return api.set_prices(*q["a"])


def finish(hub, dev):
    """The whole list has arrived: one message for the owner."""
    import ops
    late, hub.late = hub.late, []
    if late:
        sales, after = [x for x in late if x[0] == "create_sale"], sum(1 for x in late if x[2])
        buys = len(late) - len(sales)
        with hub.app.lock:
            ops.notify(hub.app.store, "till", "وصل بيع اللابتوب الثاني", "كان يبيع بدون اتصال: %d فاتورة بمبلغ %s ر.ي%s. كلها محفوظة الآن.%s" % (
                len(sales), "{:,.0f}".format(sum(x[1] for x in sales)), "، و%d سند شراء" % buys if buys else "",
                "\nمنها %d ما هي داخل الوردية المفتوحة الآن. راجع الدرج والجرد." % after if after else ""))
    return {"st": "ok"}


# ================================================================ on the second laptop
class Copy(core.Store):
    """The copy of the book. The invoice's barcode comes ready from the main laptop: what makes it stays there."""
    def __init__(self, mode, d):
        super().__init__(mode, d)
        if not self.setting("secret"):
            self.set_setting("secret", secrets.token_hex(32))

    def invoice_scan_code(self, number):
        number = str(number or "").strip().upper()
        r = self.one("SELECT scan FROM off_scan WHERE number=?", (number,))
        return r["scan"] if r else number

    def parse_invoice_scan(self, payload):
        r = self.one("SELECT number FROM off_scan WHERE scan=?", (str(payload or "").strip().upper(),))
        return (self.setting("till_alias", {}) or {}).get(r["number"], r["number"]) if r else None


class _App:
    """The little of the program that the staff functions need around the copy."""
    def __init__(self, store):
        self.lock, self.store = threading.RLock(), store
        self.server = self._sync = self.analytics = self.agent = self._hub = self.window = None
        self.base_logo, self.last_activity = "", time.time()


class Off:
    def __init__(self, folder):
        self.dir = os.path.join(folder, "till_copy")
        self.lk = threading.RLock()
        self.on, self.app, self.api, self.v, self.sent = False, None, None, 0, 0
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
            r = self.wdb.execute(sql, a).fetchall()
            self.wdb.commit()
            return r

    def waiting(self):
        return self._w("SELECT id, u, q FROM w WHERE st<>'stuck' ORDER BY id")

    def count(self):
        return sum(1 for r in self.waiting() if json.loads(r[2])["m"] in ("create_sale", "create_purchase"))

    def _mend(self):
        """This program was closed in the middle of a sale: it is in the copy (then it is sent), or it never happened."""
        for i, u, q in self._w("SELECT id, u, q FROM w WHERE st='new'"):
            q = json.loads(q)
            try:
                self._open()
                inv = self.app.store.one("SELECT number FROM invoices WHERE number=?", (q["no"],)) if q.get("no") else None
                if inv:
                    self._keep(i, q, self.app.store.invoice(q["no"]))
                    continue
            except Exception as e:
                print("till mend:", repr(e), flush=True)
                if q.get("no"):                               # the copy itself is damaged: the owner is told, never silence
                    q["m"], q["res"] = "lost", {"number": q["no"], "total": 0}
                    self._w("UPDATE w SET st='ok', q=? WHERE id=?", (json.dumps(q, ensure_ascii=False, default=str), i))
                    continue
            if not q.get("no") and q["m"] != "create_sale":      # a shift or a price: said again, nothing is counted twice
                self._w("UPDATE w SET st='ok' WHERE id=?", (i,))
            else:
                self._w("DELETE FROM w WHERE id=?", (i,))

    # ---- the copy, refreshed while the line is good
    def take(self, head, blob):
        with self.lk:
            if self.on or self.waiting():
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
            from till_link import _write
            _write(os.path.join(self.dir, "copy.json"), head)
            self.head, self.got = head, time.time()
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
            from till_link import till_api_class
            core.SKEW = float(self.head.get("skew") or 0)
            s = Copy(self.head["mode"], self.dir)
            s.set_setting("code_prefix", self.head["pre"])
            self.app = _App(s)
            self.api = till_api_class()(self.app, {"id": "second"})

    def _close(self):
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
            return True

    def call(self, m, a, u):
        """A button pressed while alone. None: the line came back just now, ask the main laptop."""
        from till_link import READS
        if m in DOES or m in PRINTS:
            with self.lk:
                return self._do(m, a, u) if self.on else None
        api = self.api
        if not self.on or api is None:
            return None
        if not READS.match(m) or NOT_ALONE.match(m) or not callable(getattr(api, m, None)):
            return {"ok": False, "error": NEEDS}
        try:
            return json.loads(json.dumps(getattr(api, m)(*a), ensure_ascii=False, default=str))
        except sqlite3.ProgrammingError:
            return None if not self.on else {"ok": False, "error": NEEDS}

    def _do(self, m, a, u):
        api, s = self.api, self.app.store
        if m in ("login", "logout"):
            return getattr(api, m)(*a)
        if m in PRINTS:
            return self._print(m, a)
        d = a[0] if a and isinstance(a[0], dict) else {}
        if m == "create_sale" and (d.get("exchange") or d.get("gift_card") and float(d.get("gift_amount") or 0) > 0):
            return {"ok": False, "error": ("الاستبدال" if d.get("exchange") else "بطاقة الهدية") + " تحتاج اللابتوب الرئيسي، وهو مو متصل الآن"}
        if m == "create_purchase" and any(not i.get("as_scrap", True) for i in d.get("items") or []):
            return {"ok": False, "error": "القطعة النظيفة تحتاج اللابتوب الرئيسي، وهو مو متصل الآن. اشترها كسر أو انتظر الاتصال"}
        q = {"m": m, "a": a if m != "shift_open" else [a[0] if a else 0], "uid": api._uid, "book": self.head["book"], "pre": self.head["pre"], "ts": core.now()}
        with self.app.lock:
            q["prices"] = s.current_prices() if m != "set_prices" else None
            if m == "create_sale":
                q["pieces"] = {}
                for it in d.get("items") or []:
                    c = str(it.get("code") or "").strip().upper()
                    if c and not it.get("weighed"):
                        q["pieces"][c] = s.one("SELECT type,title,karat,weight,making_mode,making_value,status FROM pieces WHERE code=?", (c,)) or {}
            if m in ("create_sale", "create_purchase"):
                q["no"] = self._number(s, "S" if m == "create_sale" else "P")
        self._w("INSERT INTO w (u,st,q) VALUES (?,'new',?)", (u, json.dumps(q, ensure_ascii=False, default=str)))
        i = self._w("SELECT MAX(id) FROM w")[0][0]
        core._PAST.d = {"no": q.get("no"), "vno": self._vno(s) if d.get("credit") else None}
        try:
            r = getattr(api, m)(*a)
        except BaseException:
            self._w("DELETE FROM w WHERE id=?", (i,))
            raise
        finally:
            core._PAST.d = None
        if not r.get("ok"):
            self._w("DELETE FROM w WHERE id=?", (i,))
            return r
        self._keep(i, q, r["data"] if q.get("no") else None)
        self.v += 1
        return json.loads(json.dumps(r, ensure_ascii=False, default=str))

    def _keep(self, i, q, inv):
        if inv:
            v = self.app.store.one("SELECT number FROM vouchers WHERE kind='debt' AND invoice=?", (inv["number"],))
            q["res"] = {"number": inv["number"], "total": inv["total"], "adjust_reason": inv.get("adjust_reason"), "cash_out": inv.get("cash_out"),
                        "debt_voucher": v["number"] if v else None}
            q["ts"] = inv["created_at"]
            q["what"] = ["%s %s · %s جم · %s" % (x.get("description") or "", x.get("code") or "", x["weight"], "{:,.0f}".format(x["line_total"])) for x in inv["items"]]
        self._w("UPDATE w SET st='ok', q=? WHERE id=?", (json.dumps(q, ensure_ascii=False, default=str), i))

    def _number(self, s, k):
        """The next of its own numbers: after the last in the copy and the last ever used on this laptop."""
        head = first_no(s.mode, self.head["pre"], 0)[:-7] + k
        used = [r["number"] for r in s.q("SELECT number FROM invoices WHERE number LIKE ?", (head + "%",))]
        used += list(s.setting("till_alias", {}) or {})
        used += [json.loads(q).get("no") or "" for _, _, q in self._w("SELECT id,u,q FROM w")]
        n = max([int(x[len(head):]) for x in used if x.startswith(head) and x[len(head):].isdigit()] + [0])
        return head + "%06d" % (n + 1)

    def _vno(self, s):
        head = "DB-9%03d" % self.head.get("idx", 0)
        n = max([int(r["number"][len(head):]) for r in s.q("SELECT number FROM vouchers WHERE number LIKE ?", (head + "%",))] + [0])
        return head + "%05d" % (n + 1)

    def _print(self, m, a):
        """On the printer plugged into this laptop, if there is one."""
        import devices
        a = list(a) + [None] * ((2 if m == "print_invoice" else 3) - len(a))
        real = [p for p in devices.printers() if not any(v in p["name"].lower() for v in devices.VIRTUAL)]
        o = dict(a[-1] or {})
        if o.get("pr") not in [p["name"] for p in real]:
            pick = next((p["name"] for p in real if p["default"]), "")
            if os.name == "nt" and not pick:
                return {"ok": True, "data": "no_printer"}
            o["pr"] = pick
        a[-1] = o
        return getattr(self.api, m)(*a)

    # ---- the line is back
    def back(self, link):
        """Everything sold alone goes to the main laptop first. True when nothing is left and the main one can take over."""
        n = 0
        while True:
            rows = self.waiting()
            if not rows:
                break
            for i, u, q in rows:
                q = json.loads(q)
                while True:
                    h, _ = link._send({"op": "replay", "u": u, **{k: q.get(k) for k in ("m", "a", "uid", "book", "pre", "ts", "prices", "pieces", "res", "what")}}, 30)
                    if h.get("st") != "wait":
                        break
                    time.sleep(.5)
                if h.get("st") not in ("done", "stuck"):
                    return False
                if h["st"] == "done":
                    self._w("DELETE FROM w WHERE id=?", (i,))
                else:
                    self._w("UPDATE w SET st='stuck' WHERE id=?", (i,))
                n += bool(q.get("res"))
        if n:
            link._send({"op": "late"}, 15)
            self.sent += n
        return True
