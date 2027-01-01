"""The shop's papers come out of the main laptop's printer (31 Dec 2026); while it is away, out of the second laptop's own, if it has one. A paper made or asked for on the sellers' page comes out of it by itself:
  the site      add (a line in desk_job) / wait (the laptop's question, held open until there is something: the order arrives within a second) / state (what the page shows)
                «L:» and a piece's code: its label, from the label printer
  the laptop    Printer, a thread: asks, brings its book up to date, prints with this laptop's own margins and colours, says how it went
A paper is printed once: the order keeps its name, the laptop remembers those it printed, and an order nobody took in ten minutes is dropped."""
import json
import os
import sys
import threading
import time
import uuid
import core
from core import GoldError

SCHEMA = "CREATE TABLE IF NOT EXISTS desk_job (id TEXT PRIMARY KEY, no TEXT NOT NULL, st TEXT NOT NULL, why TEXT, at REAL NOT NULL, sent REAL)"
KEEP, AGAIN, LIVE, HOLD = 600, 12, 45, 20      # an order's life; asked again when unanswered; the laptop counts as there; how long its question is held
_CV, _SEEN = threading.Condition(), {}
WHY = {"no_printer": "ما فيه طابعة مختارة في اللابتوب", "printer_unavailable": "الطابعة طافية أو مفصولة", "busy": "الطابعة مشغولة", "not_windows": "هذا الجهاز ما يطبع"}


# ---------------------------------------------------------------- on the site
def add(s, no):
    """No commit of its own at the wrong moment: call it after the paper is saved."""
    now = time.time()
    r = s.one("SELECT id FROM desk_job WHERE no=? AND st IN ('new','sent') AND at>?", (no, now - 60))       # pressed twice
    if not r:
        s.db.execute("DELETE FROM desk_job WHERE at<?", (now - 86400,))
        s.db.execute("INSERT INTO desk_job (id,no,st,at) VALUES (?,?,'new',?)", (uuid.uuid4().hex, no, now))
        s.db.commit()
    with _CV:
        _CV.notify_all()


def live(s, main=False):
    """A laptop is there to print. main: the main one."""
    return time.time() - max(_SEEN.get(s.path, 0), 0 if main else _SEEN.get((s.path, 2), 0)) < LIVE


def state(s, no):
    r = s.one("SELECT st, why, at FROM desk_job WHERE no=? ORDER BY at DESC, rowid DESC LIMIT 1", (no,))
    st = "" if not r else "old" if r["st"] in ("new", "sent") and time.time() - r["at"] > KEEP else r["st"]
    return {"st": st, "why": (r or {}).get("why") or "", "live": live(s)}


def _take(s, who="1"):
    """who: "1" the main laptop, "2" the second. An order given to one of them goes to the other only after a long silence: it may be printing it."""
    now = time.time()
    rows = s.q("SELECT id, no FROM desk_job WHERE at>? AND (st='new' OR (st='sent' AND sent<? AND (COALESCE(who,'1')=? OR sent<?))) ORDER BY at, rowid LIMIT 5",
               (now - KEEP, now - AGAIN, who, now - 90))
    for r in rows:
        s.db.execute("UPDATE desk_job SET st='sent', sent=?, who=? WHERE id=?", (now, who, r["id"]))
    if rows:
        s.db.commit()
    return rows


def wait(app, data):
    import desk
    import pos_sync
    import till_relay
    end = time.time() + max(0, min(HOLD, float(data.get("wait") or 0)))
    first = True
    while True:
        with app.lock:
            s = app.store
            if first:
                pos_sync._branch_for(s, data.get("key"))
                sec = bool(till_relay.second_of(s, data.get("key")))
                for d in (data.get("done") or [])[:50]:
                    if isinstance(d, dict):
                        s.db.execute("UPDATE desk_job SET st=?, why=? WHERE id=?", ("ok" if d.get("ok") else "err", str(d.get("why") or "")[:120], str(d.get("id") or "")))
                s.db.commit()
                first = False
            _SEEN[(s.path, 2) if sec else s.path] = time.time()
            jobs = _take(s, "2" if sec else "1") if desk.on(s) and not data.get("bye") and not (sec and live(s, main=True)) else []      # the main one first, whenever it is there
            if jobs or time.time() >= end:
                return {"jobs": jobs}
        with _CV:
            _CV.wait(min(1.0, max(.05, end - time.time())))


# ---------------------------------------------------------------- on the main laptop
def _file(s):
    return os.path.join(s.base_dir, "print_opts.json")


def opts(s, new=None):
    """This laptop's printer, colours and margins, as chosen on its screen (kept there by the window): here for papers nobody presses for."""
    if new is not None:
        o = {k: new[k] for k in ("pr", "color", "dx", "dy", "margin", "scale", "ink") if isinstance(new.get(k), (str, int, float))}
        if isinstance(new.get("lab"), dict):          # the label printer and its corrections
            o["lab"] = {k: new["lab"][k] for k in ("pr", "dx", "dy", "r", "kind", "dpi", "ink", "en", "ls", "uq") if isinstance(new["lab"].get(k), (str, int, float))}
        with open(_file(s) + ".tmp", "w", encoding="utf-8") as f:
            json.dump(o, f, ensure_ascii=False)
        os.replace(_file(s) + ".tmp", _file(s))
        return o
    try:
        with open(_file(s), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def screen_opts(s):
    """The second laptop: the shop's margins and colours as the main one's screen saved them. Its printers are found by themselves (till_off._print)."""
    def of(k):
        try:
            d = json.loads((s.setting("ui_prefs", {}) or {}).get(k) or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}
    a, b = of("gm_inv"), of("gm_label")
    o = {"margin": 3, "scale": 100, "color": "1", "pr": b.get("doc") or ""}
    o.update({k: a[k] for k in ("color", "dx", "dy", "margin", "scale", "ink") if k in a})
    o["lab"] = {k: b[k] for k in ("pr", "dx", "dy", "r", "kind", "dpi", "ink", "en", "ls", "uq") if k in b}
    return o


class Printer(threading.Thread):
    def __init__(self, app, force=False, second=None):
        """second: the second laptop working alone prints through this (function name, arguments, the program's functions)."""
        super().__init__(daemon=True, name="desk-print")
        self.app, self.force, self.done, self.ack, self.off = app, force, {}, [], False
        self.second, self.busy, self.held = second, threading.Lock(), []
        self.pics, self.told = [], set()                # papers whose picture is still to go to the site; those already sent

    def _do(self, m, *a):
        return self.second(m, list(a), self._api()) if self.second else getattr(self._api(), m)(*a)

    def _opts(self):
        return screen_opts(self.app.store) if self.second else opts(self.app.store)

    def stop(self):
        """Ends; a paper on its way comes out first and is told to the site, so the main laptop never prints it again."""
        self.off = True
        if self.busy.acquire(timeout=60):
            self.busy.release()

    def _ready(self):
        import desk
        import sync_client
        if not (self.force or sys.platform == "win32"):
            return False
        with self.app.lock:
            c = sync_client._cfg(self.app.store)
            return desk.on(self.app.store) and bool(c.get("url") and c.get("key"))

    def run(self):
        bad = 0
        while not self.off:
            try:
                if not self._ready():
                    time.sleep(5)
                    continue
                self.round()
                bad = 0
            except Exception as e:
                bad += 1
                if bad in (1, 20):
                    print("desk print:", repr(e), flush=True)
                time.sleep(min(15, 2 * bad))

    def round(self, hold=HOLD):
        if self.second:
            return self._round2(hold)
        ack = list(self.ack)
        r = self._api()._server_post("/api/pos/desk", {"op": "print", "wait": 0 if ack or self.pics else hold, "done": ack}, timeout=hold + 20)
        self.ack = self.ack[len(ack):]
        if not r.get("jobs") and self.pics and not self.ack:
            self.picture(self.pics.pop(0))
        for j in r.get("jobs") or []:
            if j["id"] not in self.done:
                self.done[j["id"]] = self.paper(str(j["no"]))
            self.ack.append(dict(self.done[j["id"]], id=j["id"]))

    def _round2(self, hold):
        """One paper at a time, told to the site at once: this laptop may stop being the one that prints at any moment."""
        jobs = self._api()._server_post("/api/pos/desk", {"op": "print", "wait": hold, "done": []}, timeout=hold + 20).get("jobs") or []
        for j in jobs:
            with self.busy:
                if self.off:
                    return
                if j["id"] not in self.done:
                    self.done[j["id"]] = self.paper(str(j["no"]))
                a = dict(self.done[j["id"]], id=j["id"])
                for i in range(3):
                    try:
                        self._api()._server_post("/api/pos/desk", {"op": "print", "wait": 0, "bye": 1, "done": [a]}, timeout=15)
                        break
                    except GoldError:
                        time.sleep(1 + i)
                while self.pics and not self.off:
                    self.picture(self.pics.pop(0))

    def picture(self, no):
        """The paper's picture for the site, after it is printed: the seller's page shows it when the site can't draw one (31 Dec 2026), and the
        customer's link opens on it. A failure here never touches the printing."""
        import base64
        import invoice_render
        import ledger
        import sync_client
        try:
            with self.app.lock:
                s = self.app.store
                v = ledger.voucher(s, no) if "-" in no else None
                inv = None if v else s.invoice(no)
            d = {"no": no}
            if inv and inv.get("debt_voucher") and inv["debt_voucher"] not in self.told:
                self.pics.append(inv["debt_voucher"])            # its debt paper too: the page offers it beside the invoice
            if inv and inv["kind"] == "sale":
                d["png"] = invoice_render.png_small(inv)
                d["pdf"] = sync_client._archived_pdf(self.app.store, inv)
            else:
                d["png"] = invoice_render.small((invoice_render.render_voucher(v, 300, ("customer",)) if v else invoice_render.render_purchase(inv, 300, ("customer",), None))[0])
            self._api()._server_post("/api/pos/desk", {"op": "pic", "d": {k: x if k == "no" else base64.b64encode(x).decode() for k, x in d.items()}}, timeout=60)
            self.told.add(no)
        except Exception as e:
            print("desk picture:", repr(e), flush=True)

    def _api(self):
        import desk
        with self.app.lock:
            owner = self.app.store.one("SELECT id FROM users WHERE role='owner' AND active=1 ORDER BY rowid LIMIT 1")["id"]
        return desk._api_here(self.app, owner)

    def label(self, code):
        """One piece's label. The piece is brought down first when this book hasn't heard of it."""
        import desk
        for i in range(4):
            with self.app.lock:
                if self.app.store.one("SELECT 1 FROM pieces WHERE code=?", (code,)):
                    break
            if i:
                time.sleep(i)
            desk.pull(self.app, rounds=3)
        else:
            return {"ok": False, "why": "القطعة ما وصلت اللابتوب. اطبع الملصق مرة ثانية"}
        lab = self._opts().get("lab")
        if not self.second and not (lab or {}).get("pr") and not (getattr(self.app, "_hub", None) and self.app._hub.prints("label")):                   # never the paper printer by mistake
            return {"ok": False, "why": "اختر طابعة الملصقات في اللابتوب: الإعدادات، الأجهزة والملصقات"}
        r = {}
        for _ in range(25):
            r = self._do("print_label", code, 1, lab)
            if r.get("data") != "busy":
                break
            time.sleep(1)
        if r.get("ok") and r.get("data") is True:
            return {"ok": True, "why": ""}
        return {"ok": False, "why": {"no_printer": "ما فيه طابعة ملصقات مختارة في اللابتوب", "printer_unavailable": "طابعة الملصقات طافية أو مفصولة"}.get(r.get("data"))
                or WHY.get(r.get("data")) or r.get("error") or "الملصق ما انطبع. تأكد من الطابعة والرول"}

    def paper(self, no):
        import desk
        if no.startswith("L:"):
            return self.label(no[2:])
        r = {}
        for i in range(3):                         # the paper's own invoice comes down first
            desk.pull(self.app, rounds=3)
            with self.app.lock:
                s = self.app.store
                if s.one("SELECT 1 FROM invoices WHERE number=?", (no,)) or s.one("SELECT 1 FROM vouchers WHERE number=?", (no,)):
                    break
            time.sleep(1 + i)
        else:
            return {"ok": False, "why": "الفاتورة ما وصلت اللابتوب. اطبعها مرة ثانية"}
        if no not in self.told and no not in self.pics:
            self.pics.append(no)
        for i in range(25):
            r = self._do("print_invoice", no, self._opts())
            if r.get("data") != "busy":
                break
            time.sleep(1)
        if r.get("ok") and r.get("data") is True:
            return {"ok": True, "why": ""}
        return {"ok": False, "why": WHY.get(r.get("data")) or r.get("error") or "الطابعة ما طبعت. تأكد من الورق والطابعة"}
