# -*- coding: utf-8 -*-
"""The shop computer's own book, sent to the owner's Telegram (Dec 2026).

The server's daily copy holds the website's data and the sales. Gold purchase vouchers, customers' debts, suppliers, shifts, the
drawer and the gift cards live only in the shop computer's database. So that computer sends its whole database, zipped, through
the server to the owner's chat: after every shift close, and at least once a day in the real mode (a trial computer sends only at
a shift close or by the button). No network, or Telegram down: it stays waiting and is tried again; a cut upload goes on from where
it stopped. The server keeps nothing once Telegram has it. The pictures and the sellers' IDs are not in it.

To bring a shop back: install the program, close it, unzip the newest file over live.db (demo.db for a trial) in its data folder,
open it, then enter the real mode again with the owner's code."""
import base64
import hashlib
import json
import os
import re
import socket
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from core import GoldError

KEY = "shop_backup"                      # {ok, since, wait, err}
CHUNK = 256 * 1024
MAX = 48_000_000                         # a Telegram bot sends files up to 50 MB
UNLINKED = "الجهاز غير مربوط بالموقع، تُرسل فور أن يُربط"
DAY, LATE = 86400, 2 * 86400


# ================================================================ in the shop program
def state(s):
    return dict(s.setting(KEY, {}) or {})


def _save(s, **kw):
    s.set_setting(KEY, dict(state(s), **kw))


def ask(s):
    """A copy is wanted as soon as possible (a shift was closed, or the button)."""
    _save(s, wait=time.time())


def status(s):
    st = state(s)
    last = st.get("ok") or st.get("since") or 0
    return {"ok": st.get("ok"), "wait": bool(st.get("wait")), "err": st.get("err") or "",
            "late": bool(s.mode == "live" and last and time.time() - last > LATE)}


def due(s, now=None):
    st, t = state(s), now or time.time()
    return bool(st.get("wait")) or (s.mode == "live" and t - float(st.get("ok") or 0) > DAY)


def pack(s, lock, folder):
    """The whole database as it is this moment, zipped, and proven readable before it leaves."""
    with lock:
        db, mode = s.backup(folder), s.mode
    c = sqlite3.connect(db)
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise GoldError("نسخة الجهاز فحصها فشل")
    finally:
        c.close()
    z = os.path.join(folder, "copy.zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.write(db, mode + ".db")
    os.remove(db)
    return z


def _post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read()).get("error")
        except Exception:
            why = ""
        raise GoldError(why or "الموقع لم يستلم النسخة (%s)" % e.code)


class Sender(threading.Thread):
    """Looks every minute whether a copy is due. The cashier is never held up: only the copy itself is taken under the lock."""
    def __init__(self, app, every=60, post=None):
        super().__init__(daemon=True, name="shop-backup")
        self.app, self.every, self.post = app, every, post or _post
        self._ev, self._one = threading.Event(), threading.Lock()
        self._ready, self._fails, self._next = None, 0, 0

    def poke(self):
        self._next = 0
        self._ev.set()

    def run(self):
        self._ev.wait(20)
        while True:
            self._ev.clear()
            try:
                if time.time() >= self._next:
                    self.round()
            except Exception as e:
                print("shop backup:", e, flush=True)
            self._ev.wait(self.every)

    def round(self):
        import sync_client
        with self._one:
            with self.app.lock:
                s = self.app.store
                c = sync_client._cfg(s)
                if not state(s).get("since"):
                    _save(s, since=time.time())
                paper = _paper(s)
                if not due(s) and not paper:
                    return "not_due"
                if not (c.get("url") and c.get("key")):
                    if state(s).get("err") != UNLINKED:
                        _save(s, err=UNLINKED)
                    return "not_linked"
                asked = state(s).get("wait")
            try:
                if paper:                                  # the day's closing first: small, and he waits for it
                    with open(paper, "rb") as f:
                        raw = f.read()
                    self._ship(c, {"raw": raw, "id": hashlib.sha256(raw).hexdigest()}, kind="closing", day=os.path.basename(paper)[8:18])
                    os.remove(paper)
                    if not due(s):
                        self._fails, self._next = 0, 0
                        return "sent"
                self._send(s, c, asked)
            except Exception as e:
                self._fails += 1
                self._next = time.time() + min(3600, 120 * 2 ** min(self._fails - 1, 5))      # 2, 4, 8 ... minutes, an hour at most
                with self.app.lock:
                    if self.app.store is s:
                        _save(s, err=str(e)[:200] if isinstance(e, GoldError) else "لم يصل للموقع، نعيد المحاولة")
                return "failed"
            self._fails, self._next, self._ready = 0, 0, None
            with self.app.lock:
                if self.app.store is s:
                    st = state(s)
                    _save(s, ok=time.time(), err="", wait=None if st.get("wait") == asked else st.get("wait"))   # asked again meanwhile: once more
            return "sent"

    def _send(self, s, c, asked):
        r = self._ready                                   # the copy of a cut upload goes on; a new request or an hour later: a fresh one
        if not r or r["for"] != (id(s), asked) or time.time() - r["ts"] > 3600:
            with tempfile.TemporaryDirectory() as d:
                with open(pack(s, self.app.lock, d), "rb") as f:
                    raw = f.read()
            if len(raw) > MAX:
                raise GoldError("نسخة الجهاز كبرت عن حد تليجرام، كلم المطور")
            r = self._ready = {"for": (id(s), asked), "ts": time.time(), "raw": raw, "id": hashlib.sha256(raw).hexdigest()}
        self._ship(c, r)

    def _ship(self, c, r, **more):
        raw, off = r["raw"], 0
        base = {"key": c["key"], "id": r["id"], "total": len(raw), "name": socket.gethostname()[:40], **more}
        for _ in range(2 * (len(raw) // CHUNK + 2)):
            a = self.post(c["url"].rstrip("/") + "/api/pos/backup", dict(base, off=off, data=base64.b64encode(raw[off:off + CHUNK]).decode()))
            if a.get("sent"):
                return
            off = max(0, min(int(a.get("have") or 0), len(raw)))
        raise GoldError("لم يكتمل إرسال النسخة")


def _paper(s):
    d = os.path.join(s.base_dir, "closing")
    L = sorted(f for f in os.listdir(d) if re.fullmatch(r"closing-\d{4}-\d\d-\d\d\.pdf", f)) if os.path.isdir(d) else []
    return os.path.join(d, L[0]) if L else ""


def paper(s, raw, day):
    """The closing of a day as a PDF: kept here until it has reached the owner's Telegram."""
    d = os.path.join(s.base_dir, "closing")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "new.tmp"), "wb") as f:
        f.write(raw)
    os.replace(os.path.join(d, "new.tmp"), os.path.join(d, "closing-%s.pdf" % day))


# ================================================================ on the server
_srv = threading.Lock()


def _check(path, sha):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest() == sha


def receive(app, d):
    """One piece of a shop computer's copy; the last one sends the file to the owner's chat only. Returns {"have": n} or {"sent": True}."""
    import pos_sync
    with app.lock:
        branch = pos_sync._branch_for(app.store, d.get("key"))         # refused before anything is written
        mode, tg, seen = app.store.mode, app.store.setting("telegram", {}) or {}, app.store.setting("shop_backup_seen", []) or []
        folder = os.path.join(app.store.base_dir, "shop_inbox")
    sha = str(d.get("id") or "")
    try:
        total, off, data = int(d.get("total") or 0), int(d.get("off") or 0), base64.b64decode(str(d.get("data") or ""), validate=True)
    except (TypeError, ValueError):
        raise GoldError("نسخة غير صحيحة")
    if not re.fullmatch(r"[0-9a-f]{64}", sha) or not 0 < total <= MAX or off < 0 or len(data) > CHUNK:
        raise GoldError("نسخة غير صحيحة")
    if sha in seen:                                                    # Telegram has it already: only our answer was lost
        return {"sent": True}
    with _srv:
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, sha + ".part")
        for f in os.listdir(folder):                                   # one copy at a time: what was left of an older one goes
            if f != sha + ".part":
                os.remove(os.path.join(folder, f))
        have = os.path.getsize(p) if os.path.exists(p) else 0
        if have < total:
            if off != have:
                return {"have": have}
            with open(p, "ab") as f:
                f.write(data[:total - have])
            have = os.path.getsize(p)
            if have < total:
                return {"have": have}
        if not _check(p, sha):
            os.remove(p)
            raise GoldError("النسخة وصلت تالفة، تُرسل من جديد")
        bot, chats = getattr(app, "bot", None), list((tg.get("staff") or {}).keys())[:1]
        if bot is None or not tg.get("token") or not chats:
            raise GoldError("تليجرام المالك غير مربوط بالموقع")
        import guard
        pdf = d.get("kind") == "closing"
        if pdf:
            with open(p, "rb") as f:
                pdf = f.read(5) == b"%PDF-"
            if not pdf:
                os.remove(p)
                raise GoldError("ملف الإقفال غير صحيح")
        day = re.sub(r"[^0-9-]", "", str(d.get("day") or ""))[:10]
        out = os.path.join(folder, "closing-%s.pdf" % (day or "day")) if pdf else os.path.join(folder, "gamal-shop-%s-%s.zip" % ("real" if mode == "live" else "trial", guard.local().strftime("%Y%m%d-%H%M")))
        os.replace(p, out)
        try:
            bot.upload(tg["token"], "sendDocument", {"chat_id": str(chats[0]), "caption": ("📄 إقفال يوم %s: خلاصة الخزنة ولنا وعلينا%s" % (day, "" if mode == "live" else " · تجربة")) if pdf else "💾 نسخة جهاز المحل%s (%s)\nفيها كل السندات والديون والموردين والدرج. احفظها عندك، ولا ترسلها لأحد."
                       % ("" if mode == "live" else " · تجربة", str(d.get("name") or "")[:40])}, {"document": out})
        except Exception as e:
            os.replace(out, p)                                         # kept: the next try only sends it
            print("shop backup send:", type(e).__name__, flush=True)
            raise GoldError("تليجرام لم يستلم النسخة، نعيد المحاولة")
        os.remove(out)
        with app.lock:
            app.store.set_setting("shop_backup_seen", (seen + [sha])[-20:])
            app.store.log(None, "shop_backup", "branch", str(branch), {"bytes": total, "name": str(d.get("name") or "")[:40]})
            app.store.db.commit()
    return {"sent": True}
