# -*- coding: utf-8 -*-
"""Entry point: opens the staff program window and starts the local website for QR scans and the assistant."""
import json
import os
import re
import sys
import threading

import core
from agent import SalesAgent, DEFAULT_AI
from analytics import Analytics
import media
import net_trust
import prints
from core import GoldError, Store

BASE = os.environ.get("GAMAL_CODE_DIR") or getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("GAMAL_SITE"):      # the site's own server borrows some of these functions (desk.py): its calls stay as they are
    net_trust.install()          # before anything talks to the server
MODE_FILE = os.path.join(core.BASE_DIR, "mode.json")


def read_mode():
    try:
        with open(MODE_FILE, encoding="utf-8") as f:
            return json.load(f).get("mode", "demo")
    except (OSError, ValueError):
        return "demo"


def write_mode(mode):
    os.makedirs(core.BASE_DIR, exist_ok=True)
    with open(MODE_FILE, "w", encoding="utf-8") as f:
        json.dump({"mode": mode}, f)


class App:
    def __init__(self):
        self.lock = threading.RLock()
        self.server = None
        self.public_url = ""         # web.py asks for it on every page; only the website's server has one
        self.base_logo = os.path.join(BASE, "site", "img", "logo_night.png")
        self.load(read_mode())

    def load(self, mode):
        with self.lock:
            if getattr(self, "store", None):
                self.store.close()
            self.store = Store(mode)
            try:
                self.analytics = Analytics(os.path.join(self.store.base_dir, f"analytics-{mode}.db"))
            except Exception:
                self.analytics = None       # analytics must never stop sales
            self.agent = SalesAgent(self.store, self.lock, self.analytics)
            if not getattr(self, "_sync", None):      # branch ↔ server, every 30 s in the background
                import sync_client
                self._sync = sync_client.Worker(self)
                self._sync.start()
                import desk_print                     # the sellers' papers come out of this laptop's printer
                self._prn = desk_print.Printer(self)
                self._prn.start()
            if not getattr(self, "_bak", None):       # this computer's own book to the owner's Telegram
                import shop_backup
                self._bak = shop_backup.Sender(self)
                self._bak.start()
            if not getattr(self, "_upd", None):       # the program updates itself from the server (only when started by the launcher)
                try:
                    import pos_update
                    self._upd = pos_update.Updater(self).start()
                except Exception as e:
                    print("updater:", e, flush=True)
            if not getattr(self, "_dev", None) and sys.platform == "win32":   # printers / readers plugged in: found and set up by themselves
                try:
                    import devices
                    self._dev = devices.Watcher(self)
                    self._dev.start()
                except Exception:
                    self._dev = None
            if not getattr(self, "_hub", None):       # a second laptop at the same till (till_link.py): silent until the owner links one
                try:
                    import till_link
                    self._hub = till_link.Hub(self)
                except Exception as e:
                    self._hub = None
                    print("till:", e, flush=True)
            try:
                from core import refresh_demo_photos
                refresh_demo_photos(self.store)
            except Exception:
                pass
            try:
                self.store.daily_backup_if_needed()
            except Exception:
                pass


WIN_TITLE = "جمال المشرقي للذهب والمجوهرات"


def _hwnd(app):
    import ctypes
    w = getattr(app, "window", None)
    try:
        h = int(w.native.Handle.ToInt64())
        if h:
            return h
    except Exception:
        pass
    return ctypes.windll.user32.FindWindowW(None, WIN_TITLE)


def _monitor_rect(h):
    """The whole screen the window is on, in the same pixels Windows uses for this window."""
    import ctypes
    from ctypes import wintypes
    class MI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    u = ctypes.windll.user32
    m = u.MonitorFromWindow(h, 2)                    # MONITOR_DEFAULTTONEAREST
    mi = MI(); mi.cbSize = ctypes.sizeof(MI)
    u.GetMonitorInfoW(m, ctypes.byref(mi))
    r = mi.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _frame_edge(h, px):
    """pywebview's window shadow pulls Windows' frame 1 px into the window: on a dark screen it shows as a thin light frame.
    Full screen takes it away (0), a normal window gets its shadow edge back (1)."""
    import ctypes

    class M(ctypes.Structure):
        _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]
    try:
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(ctypes.c_void_p(h), ctypes.byref(M(px, px, px, px)))
    except Exception:
        pass


def _set_full(app, h, full):
    """Full screen = the window covers the whole screen exactly (set by hand: «maximize» on a frameless window is not reliable).
    Normal = back to where it was, or a centred window."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    if u.IsZoomed(h) or u.IsIconic(h):
        u.ShowWindow(h, 9)                           # SW_RESTORE first, so the size we set is the size it keeps
    flags = 0x0004 | 0x0020 | 0x0040                 # SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW
    if full:
        if not getattr(app, "win_full", False):
            r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
            app.win_normal = (r.left, r.top, r.right - r.left, r.bottom - r.top)
        x, y, w, hh = _monitor_rect(h)
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(ctypes.c_int(1)), 4)   # square corners on full screen
        except Exception:
            pass
        try:                                         # no thin light frame around the screen (Windows 11 draws one round every window)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 34, ctypes.byref(ctypes.c_uint(0xFFFFFFFE)), 4)
        except Exception:
            pass
    else:
        x, y, w, hh = _monitor_rect(h)
        nx, ny, nw, nh = getattr(app, "win_normal", None) or (0, 0, 0, 0)
        if nw < 600 or nh < 400 or nw >= w or nh >= hh:
            nw, nh = int(w * .78), int(hh * .82)
            nx, ny = x + (w - nw) // 2, y + (hh - nh) // 2
        x, y, w, hh = nx, ny, nw, nh
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(ctypes.c_int(2)), 4)
        except Exception:
            pass
        try:                                         # a normal window keeps Windows' own edge
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 34, ctypes.byref(ctypes.c_uint(0xFFFFFFFF)), 4)
        except Exception:
            pass
    _frame_edge(h, 0 if full else 1)
    u.SetWindowPos(h, 0, int(x), int(y), int(w), int(hh), flags)
    app.win_full = bool(full)


def window_do(app, action):
    """min | max (toggle full screen / normal) | maxon (always full screen) | close."""
    w = getattr(app, "window", None)
    if w is None:
        return False
    if os.name == "nt":
        import ctypes
        u = ctypes.windll.user32
        h = _hwnd(app)
        if h:
            if action == "min":
                u.ShowWindow(h, 6)                       # SW_MINIMIZE
            elif action == "max":
                _set_full(app, h, not getattr(app, "win_full", False))
            elif action == "maxon":
                _set_full(app, h, True)
            elif action == "close":
                w.destroy()
            return True
    if action == "min":
        w.minimize()
    elif action in ("max", "maxon"):
        w.maximize()
    elif action == "close":
        w.destroy()
    return True


def Image_blend(a, b):
    from PIL import Image
    return Image.blend(a.convert("RGB"), b.convert("RGB"), .35)


class Api:
    """Methods called from the staff UI. Every call returns {ok, data} or {ok: False, error}."""

    def __init__(self, app):
        self._app = app
        self._uid = None
        self._till = "main"          # which laptop this is (till_link.py)
        self._ai_at = app            # where the assistant's talk is kept

    def _run(self, fn, *a, **k):
        self._app.last_activity = __import__("time").time()     # an update never restarts the program while someone is using it
        try:
            with self._app.lock:
                try:
                    return {"ok": True, "data": fn(*a, **k)}
                except Exception:
                    self._app.store.db.rollback()     # stopped half way: nothing half-written waits for the next save
                    raise
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    @property
    def _s(self):
        return self._app.store

    def _need_login(self):
        if not self._uid:
            raise GoldError("سجّل الدخول أولاً")
        return self._uid

    # ---- session
    def info(self):
        def f():
            s = self._s
            return {"mode": s.mode, "shop": s.setting("shop"), "prices": s.current_prices(),
                    "needs_setup": not s.q("SELECT id FROM users LIMIT 1"),
                    "site_url": self._app.server.url() if self._app.server else "",
                    "media_base": f"http://127.0.0.1:{self._app.server.port}/media/" if self._app.server else "",
                    "user": s.user(self._uid) if self._uid else None}
        return self._run(f)

    def login(self, username, password):
        def f():
            u = self._s.login(username, password)
            self._uid = u["id"]
            return u
        return self._run(f)

    def win(self, action):
        """The program's own window bar: minimize, maximize / back to normal size, close.
        On Windows it talks to the window directly (ShowWindow), which works from any thread and with the frameless window."""
        try:                                     # no shop lock here: closing must never wait on it
            return {"ok": True, "data": window_do(self._app, action)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _server_post(self, path, body, timeout=20):
        import sync_client, urllib.request, urllib.error
        with self._app.lock:
            c = sync_client._cfg(self._s)
        if not c.get("url") or not c.get("key"):
            raise GoldError("البرنامج غير مربوط بالسيرفر. اطلب من صاحب المحل يغيّر كلمة السر من حسابه")
        req = urllib.request.Request(c["url"].rstrip("/") + path, json.dumps(dict(body, key=c["key"])).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                raise GoldError(json.loads(e.read()).get("error") or "تعذر الاتصال بالسيرفر")
            except ValueError:
                raise GoldError("تعذر الاتصال بالسيرفر")
        except OSError:
            raise GoldError("لا يوجد اتصال بالسيرفر الآن. حاول بعد قليل")

    def pw_reset_request(self, username):
        """«نسيت كلمة السر»: the server sends a code to the owner's Telegram."""
        return self._net(lambda: self._server_post("/api/pos/pw_code", {"username": username}))

    @staticmethod
    def _net(fn):
        """A call to the server, outside the program's lock: a slow line never freezes the rest of the program."""
        try:
            return {"ok": True, "data": fn()}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    def pw_reset_finish(self, username, code, new_password):
        def f():
            if len(new_password or "") < 6:
                raise GoldError("كلمة السر يجب أن تكون 6 أحرف على الأقل")
            self._server_post("/api/pos/pw_check", {"username": username, "code": code})
            with self._app.lock:
                return self._s.reset_password(username, new_password)
        return self._net(f)

    def features(self):
        try:
            with self._app.lock:
                return {"ok": True, "data": dict(core.features(self._s), desks=bool(self._s.setting("desks_on")))}      # a drawer for each seller: off until the owner turns it on (desk.py)
        except Exception:
            return {"ok": True, "data": {}}

    # ---- devices: printers and readers found and set up by themselves (devices.py)
    def devices_scan(self):
        import devices
        try:
            devs, prns = devices.scan(), devices.printers()
            cfg = self._s.setting("devices", {}) or {}
            return {"ok": True, "data": {"devices": devs, "printers": prns, "plan": devices.plan(devs, prns), "auto": cfg.get("auto", True)}}
        except Exception as e:
            return {"ok": False, "error": "تعذّر فحص الأجهزة: " + str(e)[:120]}

    def devices_install(self):
        import devices, sync_client
        try:
            devs = devices.scan()
            r = devices.install(devs, sync_client._cfg(self._s).get("url", ""))
            r["plan"] = devices.plan(devices.scan(), devices.printers())
            return {"ok": True, "data": r}
        except Exception as e:
            return {"ok": False, "error": "تعذّر تثبيت التعريف: " + str(e)[:160]}

    def devices_events(self):
        w = getattr(self._app, "_dev", None)
        return {"ok": True, "data": w.take() if w else []}

    def devices_auto(self, on):
        def f():
            c = dict(self._s.setting("devices", {}) or {}); c["auto"] = bool(on)
            self._s.set_setting("devices", c); self._s.db.commit(); return c["auto"]
        return self._run(f)

    def login_users(self):
        try:
            with self._app.lock:
                return {"ok": True, "data": self._s.login_users()}
        except Exception:
            return {"ok": True, "data": []}

    def logout(self):
        import holdings
        holdings.shut(self._s, self._uid)
        self._uid = None
        return {"ok": True, "data": None}

    def setup_live(self, owner_name, username, password, branches):
        def f():
            s = self._s
            if s.mode != "live" or s.q("SELECT id FROM users LIMIT 1"):
                raise GoldError("الإعداد الأول متاح مرة واحدة فقط في الوضع الحقيقي")
            names = [b for b in branches if b.get("name", "").strip()]
            if not names:
                raise GoldError("اكتب عنوان المحل")
            for b in names:
                s.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)",
                             (core.new_id(), b["name"].strip(), b.get("address", ""), b.get("phone", ""), ""))
            s.db.commit()
            s.create_user(username, owner_name, "owner", password)
            s._one_branch()
            return True
        return self._run(f)

    def readers_wait(self, sec=6):
        """The stocktake screen waits here for the next label and which reader read it (readers.py)."""
        import readers
        return self._net(lambda: readers.ONE.wait(min(float(sec or 0), 10)))

    # ---- the real mode: the server sends a code to the owner's Telegram, and lets one computer in (live_lock.py)
    def _to_live(self):
        """The server said yes: this computer opens its real book."""
        import sync_client
        with self._app.lock:
            url = sync_client._cfg(self._s).get("url")
            write_mode("live")
            self._app.load("live")
            self._uid = None
            c = sync_client._cfg(self._s)
            if url and not c.get("url"):
                c["url"] = url
                sync_client._save(self._s, c)
        return {"status": "on"}

    def _live(self, what, code=None):
        import sync_client
        def f():
            with self._app.lock:
                if self._uid:
                    self._s.require(self._uid, "owner")
                if self._s.mode == "live":
                    return {"status": "on"}
                s = self._s
            try:
                r = sync_client.live_call(s, what, code)
            except OSError:
                if what == "live_ask" and sync_client.live_before(s.base_dir):       # the shop's own computer, no internet now
                    return self._to_live()
                raise GoldError("تعذّر الوصول إلى الموقع. تأكد من الإنترنت وحاول مرة أخرى")
            if r.get("status") != "on":
                return r
            if what == "live_enter":             # a new key is waiting for it: an old one (a computer let in again) is dropped
                sync_client.forget_live_key(s.base_dir)
            return self._to_live()
        return self._net(f)

    def live_ask(self):
        return self._live("live_ask")

    def live_enter(self, code):
        return self._live("live_enter", str(code or "")[:12])

    def switch_mode(self, mode):
        def f():
            if self._uid:
                self._s.require(self._uid, "owner")
            if mode != "demo":
                raise GoldError("الوضع الحقيقي يحتاج الرمز الذي يصل المالك في تليجرام")
            write_mode(mode)
            self._app.load(mode)
            self._uid = None
            return mode
        try:
            return {"ok": True, "data": f()}
        except GoldError as e:
            return {"ok": False, "error": str(e)}

    def reset_demo(self):
        def f():
            if self._s.mode != "demo":
                raise GoldError("إعادة الضبط متاحة في وضع التجربة فقط")
            self._s.close()
            core.reset_demo()
            self._app.load("demo")
            self._uid = None
            return True
        return self._run(f)

    def reset_demo_items(self):
        """Back to the demo items (here and on the website); users, prices and the website link stay."""
        def f():
            u = self._s.require(self._need_login(), "owner")
            core.reset_demo_items(self._s)
            import sync_client
            sync_client.after_demo_reset(self._s)
            return True
        return self._run(f)

    # ---- prices / branches
    def set_prices(self, p):
        def f():
            r = self._s.set_prices(self._need_login(), **p)
            import sync_client
            sync_client.mark_price_changed(self._s)        # the new price goes to the website and every branch
            return r
        return self._run(f)

    # ---- link to the server (one stock for the three branches and the website)
    def sync_status(self):
        import sync_client
        return self._run(lambda: sync_client.status(self._s))

    def sync_configure(self, d):
        import sync_client
        def f():
            self._s.require(self._need_login(), "owner")
            if self._s.mode == "live":
                raise GoldError("في الوضع الحقيقي الجهاز يُربط تلقائياً بعد الرمز")
            return sync_client.configure(self._s, d.get("url", ""), d.get("key", ""), d.get("prefix", ""))
        return self._run(f)

    def sync_now(self):
        import sync_client
        try:                                         # the network part runs without the app lock (the screen never freezes)
            return {"ok": True, "data": sync_client.run_once(self._s, lock=self._app.lock)}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    def branches(self):
        return self._run(self._s.branches)

    # ---- pieces
    def add_piece(self, p):
        def f():
            uid = self._need_login()
            if int(p["karat"]) != 21 and not (int(p["karat"]) == 24 and "سبيك" in str(p["type"])):
                raise GoldError("القطع عيار 21. عيار 24 للسبائك فقط")
            r = self._s.add_piece(
                uid, p["type"], p["karat"], p["weight"], p["making_mode"], p["making_value"],
                p["branch_id"], p.get("category", "new"), p.get("cost_per_gram") or None, p.get("notes", ""),
                p.get("show_online", True), p.get("title", ""), p.get("photos") or [], p.get("style", ""),
                p.get("occasion", ""), p.get("description", ""), media=p.get("media") or None, origin=str(p.get("origin") or ""))
            n = int(p.get("count") or 1)
            if n > 1:                          # «الحبات»: identical pieces in one entry, each its own code and label
                r = dict(r, codes=self._s.add_twins(uid, r["code"], n))
            return r
        return self._run(f)

    def exchange_lookup(self, code):
        """A sold piece brought back for exchange: what the customer gets for it (its weight at today's price)."""
        def f():
            uid = self._need_login()
            keys = ("code", "title", "karat", "weight", "gram_price", "making", "line_total", "old_number")
            self._s.user(uid)
            inv = self._s.exchange_from_invoice(code)          # only the original invoice's barcode
            return {"invoice": inv["invoice"], "customer": inv["customer"], "scan": inv["scan"],
                    "pieces": [dict({k: x[k] for k in keys}, scan=inv["scan"]) for x in inv["pieces"]]}
        return self._run(f)

    def trade_prices(self):
        """Today's buying and selling price per gram for each karat: the customer's old gold against a sale."""
        def f():
            self._need_login()
            out = {}
            for k in core.KARATS:
                try:
                    out[str(k)] = {"buy": self._s.gram_price(k, "buy"), "sell": self._s.gram_price(k, "sell")}
                except GoldError:
                    pass
            return out
        return self._run(f)

    # ---- sets: each part its own piece and barcode; one set name over them
    def create_set(self, d):
        def f():
            uid = self._need_login()
            return self._s.create_set(uid, d.get("title", ""), d.get("parts") or [], 21, d.get("making_mode", "gram"),
                                      d.get("making_value") or 0, d.get("branch_id") or None, bool(d.get("show_online", True)),
                                      d.get("style", ""), d.get("occasion", ""), d.get("description", ""), str(d.get("origin") or ""))
        return self._run(f)

    def set_info(self, code):
        return self._run(lambda: (self._need_login(), self._s.set_info(code))[1])

    def list_sets(self):
        return self._run(lambda: (self._need_login(), self._s.list_sets())[1])

    def upload_photo(self, data_url, role=None):
        """Staff uploads a photo (from PC or phone): resized, watermarked, stored under media/.
        The styled velvet shot is already finished, so only real photos get the gentle clarity pass."""
        def f():
            self._need_login()
            from web import media_dir
            return media.save_piece_photo(data_url, media_dir(self._s), self._app.base_logo, enhance_it=role != "card")
        return self._run(f)

    # ---- operations: notifications, customers, suppliers, shifts, stocktake
    def _ops(self, fn, *a):
        import ops
        return self._run(lambda: (self._need_login(), getattr(ops, fn)(self._s, *a))[1])

    def _opsu(self, fn, *a):
        import ops
        return self._run(lambda: getattr(ops, fn)(self._s, self._need_login(), *a))

    def notifications(self):
        return self._ops("notifications")

    def notifications_seen(self):
        return self._ops("mark_seen")

    def restock(self):
        return self._ops("restock_state")

    def restock_done(self, threshold=None):
        return self._opsu("restock_done", threshold)

    def restock_threshold(self, g):
        return self._opsu("set_restock_threshold", g)

    def customers(self, search=""):
        return self._ops("customers", search)

    def save_customer(self, d):
        return self._opsu("save_customer", d)

    def customer_invoices(self, phone):
        return self._ops("customer_invoices", phone)

    def suppliers(self):
        return self._ops("suppliers")

    def save_supplier(self, d):
        return self._opsu("save_supplier", d)

    def supplier_tx(self, d):
        if __import__("book").on(self._s) and not core.past().get("late"):
            return {"ok": False, "error": "حركات الموردين أصبحت في «الحسابات»"}
        return self._opsu("supplier_tx", d)

    def _doc(self, kind, o):
        import ops, reports
        with self._app.lock:
            uid = self._need_login()
            if kind == "customer":                    # whoever takes the payment prints the customer's account
                import ledger
                return ledger.statement_doc(self._s, str(o.get("phone") or ""))
            if str(kind)[:3] == "bk_":
                import book_sheet
                if kind != "bk_cust":
                    self._s.require(uid, "owner", "manager", "accountant")
                return book_sheet.doc(self._s, uid, kind, o)
            self._s.require(uid, "owner", "manager", "accountant")
            if kind == "supplier":
                return ops.supplier_doc(self._s, str(o.get("id") or "") or None, str(o.get("a") or ""), str(o.get("b") or ""))
            if kind not in reports.KINDS:
                raise GoldError("نوع التقرير غير معروف")
            a, b = reports.bounds(o.get("period") or "day", o.get("anchor"), o.get("to"))[:2]
            return reports.sheet_doc(self._s, kind, a, b, self._s.user(uid)["role"] in core.BOSS)

    def sheet_view(self, kind, o=None):
        """A statement or a report as it will look on paper: its pages as pictures."""
        try:
            import base64, io, sheet
            ps = sheet.pages(self._doc(kind, o or {}))
            out = []
            for p in ps[:12]:
                b = io.BytesIO()
                p.resize((1240, int(p.height * 1240 / p.width))).save(b, "PNG")
                out.append("data:image/png;base64," + base64.b64encode(b.getvalue()).decode())
            return {"ok": True, "data": {"pages": out, "n": len(ps)}}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    def sheet_save(self, kind, o=None, what="pdf"):
        """Saves it as PDF or Excel in «الكشوفات والتقارير», inside the shop's invoices folder, and opens it."""
        try:
            import re as _re, sheet
            doc = self._doc(kind, o or {})
            ext = "xlsx" if what == "xlsx" else "pdf"
            d = os.path.join(self._invoice_dir(), "الكشوفات والتقارير")
            os.makedirs(d, exist_ok=True)
            base = _re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", doc["name"]).strip(" .")[:90] or "كشف"
            raw = sheet.xlsx(doc) if ext == "xlsx" else sheet.pdf(doc)
            for i in range(1, 30):                       # the same file still open in Excel is locked: the next name
                p = os.path.join(d, base + ("" if i == 1 else " (%d)" % i) + "." + ext)
                try:
                    with open(p, "wb") as fh:
                        fh.write(raw)
                    break
                except PermissionError:
                    continue
            else:
                raise GoldError("الملف مفتوح في برنامج آخر، أغلقه وحاول")
            if sys.platform == "win32":
                try:
                    os.startfile(p)                      # noqa: lint-ok (Windows only)
                except OSError:
                    pass                                 # nothing here opens this kind of file: it is saved all the same
            return {"ok": True, "data": {"path": p, "file": os.path.basename(p)}}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "تعذّر حفظ الملف: " + str(e)}

    @prints.anywhere
    def sheet_print(self, kind, o=None, opts=None):
        """Straight to the invoice printer, on the A5 paper already in it. True, or a reason like print_invoice's."""
        if not self._uid:
            return {"ok": False, "error": "سجّل الدخول أولاً"}
        if sys.platform != "win32" and not prints.sinking():
            return {"ok": True, "data": "not_windows"}
        if not prints.sinking() and not self._gate():
            return {"ok": True, "data": "busy"}
        res, opts = "error", opts or {}
        try:
            import invoice_render, label_print, sheet
            pr = str(opts.get("pr") or "").strip() or ("" if prints.sinking() else label_print.default_printer())
            if not pr and not prints.sinking():
                raise OSError("no_printer")
            ps = [invoice_render.ink(invoice_render.fit_page(p, *self._inv_fit(opts), dpi=sheet.DPI), opts.get("ink")) for p in sheet.pages(self._doc(kind, o or {}), 148.5)]
            prints.send("gdi_pages", pr, ps, 210.0, 148.5, paper=11, landscape=True, color=None, title="Gamal " + kind)
            res = True
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:
            res = str(e) if str(e) in ("no_printer", "printer_unavailable") else "error"
            self._print_log("sheet %s: %s" % (kind, e))
        except Exception as e:
            self._print_log("sheet %s: %r" % (kind, e))
        finally:
            if not prints.sinking():
                Api._print_gate.release()
        return {"ok": True, "data": res}

    def supplier_statement(self, sid):
        return self._ops("supplier_statement", sid)

    def shift_current(self):
        return self._opsu("current_shift")

    def list_desk_today(self):
        """With a drawer for each seller: what the whole shop sold since its shift opened (the laptops and the phones), and a mark that changes with every sale or piece."""
        import desk, ops
        def f():
            self._need_login()
            s = self._s
            if not desk.on(s):
                return None
            sh = s.one("SELECT opened_at FROM shifts WHERE closed_at IS NULL AND desk IS NULL ORDER BY opened_at DESC LIMIT 1")
            at = sh["opened_at"] if sh else core.today().isoformat()
            a = s.one("SELECT %s n, COALESCE(SUM(%s),0) amount FROM invoices WHERE kind='sale' AND status='ok' AND created_at>=?" % (ops.OWN_N, ops.OWN_TOTAL), (at,))
            g = s.one("SELECT COALESCE(SUM(ii.weight),0) g FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE i.kind='sale' AND i.status='ok' AND %s AND i.created_at>=?" % ops.OWN_ITEM, (at,))["g"]
            m = s.one("SELECT (SELECT COUNT(*) FROM pieces WHERE status='available') p, (SELECT COUNT(*) FROM invoices) i, (SELECT COUNT(*) FROM invoices WHERE status!='ok') v")
            return {"sales_n": a["n"], "sales_amount": a["amount"], "grams": round(g, 2), "mark": "%d-%d-%d" % (m["p"], m["i"], m["v"])}
        return self._run(f)

    def shift_open(self, cash=0, manager_password=""):
        return self._heard(self._opsu("open_shift", cash, manager_password))

    def _heard(self, r):
        """The shop's shift or count has just changed: the site hears now, not in half a minute (the sellers' drawers follow it)."""
        import desk
        try:
            if r.get("ok") and desk.on(self._s) and hasattr(self._app._sync, "poke"):
                self._app._sync.poke()
        except Exception:
            pass
        return r

    def shift_close(self, counted, note="", password=""):
        def f():
            self._need_login()
            if not self._s.check_manager_password(password):
                raise GoldError("كلمة سر المدير غير صحيحة — إغلاق الوردية يحتاج كلمة سر المدير")
        r = self._run(f)
        if not r.get("ok"):
            return r
        r = self._opsu("close_shift", counted, note)
        if r.get("ok"):
            self._ask_backup()
        return self._heard(r)

    def _ask_backup(self):
        """This computer's copy to the owner's Telegram, in the background. Never in the way of what was just done."""
        try:
            import shop_backup
            with self._app.lock:
                shop_backup.ask(self._s)
            b = getattr(self._app, "_bak", None)
            if b:
                b.poke()
        except Exception as e:
            self._print_log("backup ask: %r" % e)

    def backup_send(self):
        r = self._run(self._need_login)
        if r.get("ok"):
            self._ask_backup()
            return {"ok": True, "data": True}
        return r

    def backup_status(self):
        import shop_backup
        return self._run(lambda: shop_backup.status(self._s))

    def shifts(self):
        return self._ops("shifts")

    def stocktake_start(self, branch_id=None):
        import desk
        if desk.on(self._s) and not core.past().get("late"):      # the sellers stop first, and all they sold reaches this book: then the shelf is counted
            r = self._run(lambda: self._s.require(self._need_login(), *__import__("ops").bosses(self._s)))
            r = r if not r.get("ok") else self._net(lambda: self._desk_ready())
            if not r.get("ok"):
                return r
        return self._heard(self._opsu("stocktake_start", branch_id))

    # ---- the sellers' devices and drawers (desk.py): what only the site knows is asked there; the money is read from this book
    def _desk_ask(self, op, d=None):
        """One order to the site. The same order again (the line was cut before the answer) is the same one there, never two."""
        import time as _t, uuid
        with self._app.lock:
            u = self._s.user(self._need_login())
        body = {"op": op, "d": dict(d or {}, uid=u["id"]), "by": u["name"], "u": uuid.uuid4().hex}
        for i in range(3):
            try:
                return self._server_post("/api/pos/desk", body)
            except GoldError as e:
                if "لا يوجد اتصال" not in str(e):
                    raise
                if i == 2:
                    raise GoldError(__import__("desk").NET)
                _t.sleep(1 + i)

    def _desk_pull(self):
        import desk
        if not desk.pull(self._app):
            raise GoldError(desk.NET)

    def _desk_ready(self):
        self._desk_ask("stop")
        self._desk_pull()

    def desk_state(self, fresh=False):
        """«الأدراج»: the drawers from this book, and the devices from the site ("net": False when it can't be reached)."""
        import desk
        r = self._run(lambda: self._s.require(self._need_login(), "owner", "manager", "accountant"))
        if not r.get("ok"):
            return r
        live = None
        try:
            live = self._server_post("/api/pos/desk", {"op": "live"})
            if desk.on(self._s) or live.get("on"):
                desk.pull(self._app, rounds=3, timeout=10)
        except Exception as e:
            print("desk state:", e, flush=True)
        return self._run(lambda: dict(desk.board(self._s), on=desk.on(self._s), net=bool(live), live=live, linked=bool((self._s.setting("sync", {}) or {}).get("key"))))

    def desk_do(self, op, d=None):
        """on | off | dev_ok | dev_no | stop | go | approve | close | give | take."""
        def f():
            with self._app.lock:
                self._s.require(self._need_login(), *(("owner",) if op in ("on", "off") else ("owner", "manager", "accountant")))
            if op not in ("on", "off", "dev_ok", "dev_no", "stop", "go", "approve", "close", "give", "take"):
                raise GoldError("أمر غير معروف")
            if op == "go":                       # this book knows best whether a count is open; the site is told first
                import ops
                with self._app.lock:
                    if ops.counting(self._s):
                        raise GoldError("الجرد جارٍ. أنهِ الجرد أولاً، بعدها افتح البيع لهم")
                self._desk_pull()
            r = self._desk_ask(op, d)
            self._desk_pull()
            return r
        return self._net(f)

    def set_origin(self, code, origin=""):
        return self._run(lambda: self._s.set_origin(self._need_login(), code, str(origin or "")))

    def print_opts(self, o):
        """The window tells this laptop's own printer choice, for the papers that print by themselves (desk_print.py)."""
        import desk_print
        try:
            return {"ok": True, "data": desk_print.opts(self._app.store, o if isinstance(o, dict) else {})}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def cuts_board(self):
        """«القصات»: what is there by weight, and every movement (cuts.py)."""
        import cuts
        return self._run(lambda: (self._s.require(self._need_login(), "owner", "manager", "accountant"), cuts.board(self._s))[1])

    def cuts_move(self, kind, grams, note=""):
        import cuts
        return self._run(lambda: cuts.move(self._s, self._need_login(), kind, grams, note))

    def stocktake_tally(self, tid, entries):
        return self._opsu("stocktake_tally", tid, entries)

    def stocktake_compare(self, tid):
        return self._ops("stocktake_compare", tid)

    def count_how(self):
        """Which kinds are counted by number (tally.py), and all the kinds."""
        import tally
        return self._run(lambda: {"kinds": tally.KINDS, "sets": tally.SETS, "how": tally.how(self._s)})

    def save_count_how(self, d):
        import tally

        def f():
            uid = self._s.require(self._need_login(), "owner")["id"]
            self._s.set_setting("count_how", tally.clean_how(d))
            self._s.log(uid, "count_how", "setting", None, tally.how(self._s))
            self._s.db.commit()
            return tally.how(self._s)
        return self._run(f)

    def count_phones(self, tid, d):
        """The open count and the sellers' phones: what this screen has goes up, what they read comes back (desk.count_share). Changes nothing here:
        the screen saves it like its own scans. None: the shop has no sellers' devices."""
        import desk
        if not desk.on(self._s):
            return {"ok": True, "data": None}
        return self._net(lambda: self._desk_ask("count", dict(d if isinstance(d, dict) else {}, id=str(tid))))

    def stocktake_scan(self, tid, code):
        return self._opsu("stocktake_scan", tid, code)

    def stocktake_board(self, tid):
        return self._ops("stocktake_board", tid)

    def stocktake_add(self, tid, items):
        return self._opsu("stocktake_add", tid, items)

    def stocktake_check(self, tid, code):
        return self._ops("stocktake_check", tid, code)

    def count_hold(self, take=False):
        """The count is done on one laptop. "" = here (free, or taken over with take); otherwise the name of the laptop it is open on."""
        def f():
            self._need_login()
            h, by = getattr(self._app, "_hub", None), getattr(self._app, "_count_by", None)
            if not (h and h.on()):
                return ""
            if by and by != self._till and not take and self._s.one("SELECT 1 FROM stocktakes WHERE status='open'") and (by == "main" or h.live(by)):
                return "اللابتوب الرئيسي" if by == "main" else "اللابتوب الثاني"
            self._app._count_by = self._till
            return ""
        return self._run(f)

    # ---- a second laptop at the same till (till_link.py): the owner links it here, on the main one
    def _hubo(self, fn):
        def f():
            self._s.require(self._need_login(), "owner")
            h = getattr(self._app, "_hub", None)
            if not h:
                raise GoldError("الربط لم يعمل على هذا الجهاز. أغلق البرنامج وافتحه")
            return fn(h)
        return self._run(f)

    def till_status(self):
        return self._hubo(lambda h: h.status())

    def till_pair(self):
        return self._hubo(lambda h: h.pair_start())

    def till_pair_state(self):
        return self._hubo(lambda h: h.pair_state())

    def till_pair_stop(self):
        return self._hubo(lambda h: h.pair_stop())

    def till_remove(self, did):
        def f(h):
            self._s.log(self._uid, "till_removed", "till", str(did), {})
            self._s.db.commit()
            return h.remove(str(did))
        return self._hubo(f)

    def till_firewall(self):
        """Windows' own permission window; asked once. No lock: it waits for a person."""
        import till_link
        r = self._hubo(lambda h: True)
        return self._net(till_link.firewall_open) if r.get("ok") else r

    def till_pulse(self):
        """"" while there is no second laptop."""
        h = getattr(self._app, "_hub", None)
        return {"ok": True, "data": h.pulse() if h and h.on() else ""}

    def till_can_join(self):
        """The «this is a second laptop» choice: only on a trial computer that is not a main one itself. first: a computer just installed,
        nothing done on it yet: the program asks which laptop this is before anything else."""
        def f():
            s, h = self._s, getattr(self._app, "_hub", None)
            may = s.mode == "demo" and not (h and h.on())
            return {"may": bool(may), "first": bool(may and __import__("till_link").undecided(s))}
        return self._run(f)

    def till_first(self):
        """«هذا اللابتوب الرئيسي»: not asked again."""
        def f():
            self._s.set_setting("till_first", 1)
            self._s.db.commit()
            sy = getattr(self._app, "_sync", None)
            if hasattr(sy, "poke"):
                sy.poke()                        # now it may ask the shop's site to be linked
            return True
        return self._run(f)

    def till_join(self, code):
        import till_link

        def f():
            if not (self.till_can_join().get("data") or {}).get("may"):
                raise GoldError("هذا هو جهاز المحل الرئيسي، لا يُربط كجهاز آخر")
            r = till_link.join(code)
            threading.Timer(2.5, till_link.restart).start()
            return r
        return self._net(f)

    def stocktake_close(self, tid):
        at = self.count_hold()
        if at.get("ok") and at["data"]:
            return {"ok": False, "error": "الجرد مفتوح على %s. أنهِه من هناك" % at["data"]}
        return self._heard(self._opsu("stocktake_close", tid))

    def stocktake_get(self, tid):
        return self._ops("stocktake_get", tid)

    def stocktakes(self):
        return self._ops("stocktakes")

    def day_status(self):
        return self._opsu("day_status")

    def close_day(self):
        import desk
        if desk.on(self._s) and not core.past().get("late"):
            r = self._net(self._desk_ready)
            if not r.get("ok"):
                return r
        r = self._opsu("close_day")
        if r.get("ok") and desk.on(self._s) and hasattr(self._app._sync, "poke"):
            self._app._sync.poke()                    # the site hears that the day is closed: the sellers may open tomorrow's drawers
        if r.get("ok"):
            self._closing_paper()
        return r

    def _closing_paper(self):
        """The safe's summary and the two sides as one PDF, on its way to the owner's Telegram. Never stops the closing."""
        bak = getattr(self._app, "_bak", None)
        try:
            import book
            if bak and book.on(self._s):
                import book_sheet, shop_backup
                shop_backup.paper(self._s, book_sheet.closing_pdf(self._s), core.now()[:10])
                bak.poke()
        except Exception as e:
            self._print_log("closing paper: %r" % (e,))

    def upload_logo(self, data_url):
        """Shop logo for invoices and the program's top bar (PNG with a clear background works best)."""
        def f():
            self._s.require(self._need_login(), "owner")
            import base64, re as _re
            m = _re.match(r"data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url or "", _re.S)
            if not m:
                raise GoldError("الشعار يجب أن يكون PNG أو JPG")
            from web import media_dir
            from PIL import Image
            import io
            im = Image.open(io.BytesIO(base64.b64decode(m.group(2))))
            im.thumbnail((900, 900))
            name = "shop_logo.png"
            im.save(os.path.join(media_dir(self._s), name), "PNG")
            sh = dict(self._s.setting("shop") or {})
            sh["logo"] = name
            self._s.set_setting("shop", sh)
            return name
        return self._run(f)

    _VIRTUAL = ("pdf", "xps", "onenote", "fax", "anydesk", "send to", "snagit", "document writer", "cutepdf", "primopdf")
    _prn_cache = (0, [])

    def _printers(self):
        """[{name, default}] of the printers Windows knows (cached a minute); [] elsewhere or on error."""
        if sys.platform != "win32":
            return []
        import time as _t, subprocess, json as _j
        at, cached = Api._prn_cache
        if _t.time() - at < 60 and cached:
            return cached
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-CimInstance Win32_Printer | Select-Object Name,Default | ConvertTo-Json -Compress"],
                                 capture_output=True, text=True, timeout=12, creationflags=0x08000000).stdout.strip()
            d = _j.loads(out) if out else []
            d = d if isinstance(d, list) else [d]
            lst = [{"name": x.get("Name") or "", "default": bool(x.get("Default")),
                    "virtual": any(v in (x.get("Name") or "").lower() for v in Api._VIRTUAL)} for x in d if x.get("Name")]
            Api._prn_cache = (_t.time(), lst)
            return lst
        except Exception:
            return []

    def get_print(self, m, a=None):
        """The paper a print button makes, for a linked laptop that has a printer of its own (prints.py)."""
        def f():
            self._need_login()
            if m not in prints.KIND:
                raise GoldError("أمر غير معروف")
        r = self._run(f)
        return r if not r.get("ok") else self._net(lambda: prints.parcel(self, m, list(a or [])))

    def list_printers(self):
        return self._run(lambda: (self._need_login(), self._printers())[1])

    @staticmethod
    def _is_label_printer(name):
        import re as _re, label_print
        return label_print.is_zpl_printer(name) or bool(_re.search(r"label|zebra|tsc|godex|xp-[34]\d\d", (name or "").lower()))

    def _pick_printer(self, wanted, page=False):
        """The named printer; or the default one, but never a PDF/XPS/fax «printer» (those open Adobe's dialog): then the first real one.
        A page (statement, voucher) never goes to the label printer, even when Windows made it the default (Dec 2026: a
        customer statement sent to the Zebra hung the program)."""
        if wanted and not (page and self._is_label_printer(wanted)):
            return wanted
        lst = self._printers()
        if not lst:
            return ""                        # could not list printers: the default, as before
        dflt = next((x for x in lst if x["default"]), None)
        if dflt and not dflt["virtual"] and not (page and self._is_label_printer(dflt["name"])):
            return ""                        # the default is a real printer: leave it
        real = [x for x in lst if not x["virtual"] and not (page and self._is_label_printer(x["name"]))]
        return real[0]["name"] if real else None     # None = no real printer at all

    # ---- «إحضار التحديثات الآن» on the login screen
    def update_now(self):
        """Ask the server for a new version now, download it, and restart into it (from the login screen: no sale is open)."""
        import pos_update
        try:
            r = pos_update.running_r()
        except Exception:
            r = 0
        upd = getattr(self._app, "_upd", None)
        if upd is None:
            return {"ok": True, "data": {"res": "not_launcher", "r": r}}
        res = upd.check_now()
        if res in ("ready", "installer_ready"):
            threading.Timer(2.5, upd.apply).start()      # the screen first says «يعيد التشغيل», then the program switches
        return {"ok": True, "data": {"res": res, "r": r, "code": getattr(upd, "code", "")}}

    # ---- piece labels: drawn here and sent straight to the printer (label_print.py), never through the screen's engine
    def _label_data(self, code, upper=False):
        with self._app.lock:
            self._need_login()
            d = self._s.label(code)
        if upper:                 # «كيو آر بحروف كبيرة» (Dec 2026): a smaller grid, so bigger squares; the site takes /P/ too
            d = dict(d, link=d["link"].upper())
        return d

    def label_png(self, code, opts=None):
        """The tail label exactly as the printer will get it (a 300-dpi picture), for the label window."""
        def f():
            import base64, io, label_print
            o = opts or {}
            img = label_print.render_tail(self._label_data(code, bool(o.get("uq"))), 300, float(o.get("dx") or 0), 0, bool(o.get("r")),       # up/down corrects the printer, not the label's design
                                         bool(o.get("en")), str(o.get("ls") or "classic"))
            buf = io.BytesIO()
            img.convert("L").save(buf, "PNG")
            return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        try:
            return {"ok": True, "data": f()}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    def label_style_png(self, style="classic", opts=None):
        """A sample label in one of the designs (no piece needed), for choosing the design in the settings."""
        try:
            import base64, io, label_print
            o = opts or {}
            sample = {"code": "D000012", "type": "خاتم", "karat": 21, "weight": 4.35, "link": "https://almshrqigold.com/p/D000012"}
            if o.get("uq"):
                sample["link"] = sample["link"].upper()
            if o.get("earring"):
                sample["type"] = "حلق"
            img = label_print.render_tail(sample, 300, 0, 0, False, bool(o.get("en")), str(style or "classic"))
            buf = io.BytesIO()
            img.convert("L").save(buf, "PNG")
            return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    @prints.anywhere
    def print_label(self, code, copies=1, opts=None):
        """Print `copies` tail labels of one piece. True, or a reason the screen says in Arabic (no_printer / busy /
        printer_unavailable / error / not_windows). One print at a time; the shop lock is held only to read the piece."""
        if not self._uid:
            return {"ok": False, "error": "سجّل الدخول أولاً"}
        if sys.platform != "win32" and not prints.sinking():
            return {"ok": True, "data": "not_windows"}
        if not prints.sinking() and not self._gate():
            return {"ok": True, "data": "busy"}
        import time as _t
        t0, how, res = _t.time(), "", "error"
        o = opts or {}
        try:
            import label_print
            lab = self._label_data(code, bool(o.get("uq")))
            pr = str(o.get("pr") or "").strip()
            how = prints.send("print_tail", lab, pr, int(copies or 1), float(o.get("dx") or 0), float(o.get("dy") or 0), bool(o.get("r")),
                                         str(o.get("kind") or "auto"), int(o.get("dpi") or 0), float(o.get("ink") or 0),
                                         bool(o.get("en")), str(o.get("ls") or "classic"))
            res = True
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:
            res = str(e) if str(e) in ("no_printer", "printer_unavailable") else "error"
            self._print_log("label %s x%s on %r: %s" % (code, copies, o.get("pr") or "default", e))
        except Exception as e:
            self._print_log("label %s x%s on %r: %r" % (code, copies, o.get("pr") or "default", e))
        finally:
            if not prints.sinking():
                Api._print_gate.release()
        self._print_log("label %s x%s on %r via %s -> %s in %.1fs" % (code, copies, o.get("pr") or "default", how or "-", res, _t.time() - t0))
        return {"ok": True, "data": res}

    def label_png_tray(self, kind, no=1, opts=None):
        """A tray's label as the printer will get it."""
        def f():
            import base64, io, label_print, tally
            self._need_login()
            o, b = opts or {}, io.BytesIO()
            try:
                lab = tally.tray_label(self._s, str(kind), int(no or 1))
            except ValueError as e:
                raise GoldError(str(e))
            label_print.render_tail(lab, 203, float(o.get("dx") or 0), 0, bool(o.get("r"))).convert("L").save(b, "PNG")
            return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
        return self._run(f)

    @prints.anywhere
    def print_trays(self, kind, a, b, opts=None):
        """The labels of trays a to b of one kind, each once. The data is how many came out, or a reason as print_label gives."""
        import tally

        def f():
            self._s.require(self._need_login(), "owner", "manager", "accountant")
            try:
                return [tally.tray_label(self._s, str(kind), n) for n in range(int(a), int(b) + 1)]
            except (TypeError, ValueError) as e:
                raise GoldError(str(e) if "الطبق" in str(e) else "اكتب رقم الطبق")
        r = self._run(f)
        if not r.get("ok"):
            return r
        if not r["data"]:
            return {"ok": False, "error": "اكتب رقم الطبق"}
        if sys.platform != "win32" and not prints.sinking():
            return {"ok": True, "data": "not_windows"}
        if not prints.sinking() and not self._gate():
            return {"ok": True, "data": "busy"}
        o, n, res = opts or {}, 0, ""
        try:
            import label_print
            for lab in r["data"]:
                prints.send("print_tail", lab, str(o.get("pr") or "").strip(), 1, float(o.get("dx") or 0), float(o.get("dy") or 0), bool(o.get("r")), str(o.get("kind") or "auto"),
                                       int(o.get("dpi") or 0), float(o.get("ink") or 0))
                n += 1
        except OSError as e:
            res = str(e) if str(e) in ("no_printer", "printer_unavailable") else "error"
        except Exception as e:
            res = "error"
            self._print_log("trays %s: %r" % (kind, e))
        finally:
            if not prints.sinking():
                Api._print_gate.release()
        self._print_log("trays %s %s-%s on %r -> %s printed %s" % (kind, a, b, o.get("pr") or "default", n, res))
        return {"ok": True, "data": n if n else res or "error"}

    def _print_log(self, line):
        """print.log beside the shop data: one line per label job, so a problem can be read instead of guessed."""
        try:
            import datetime as _dt
            p = os.path.join(getattr(self._s, "base_dir", "") or core.BASE_DIR, "print.log")
            if os.path.exists(p) and os.path.getsize(p) > 300_000:
                os.replace(p, p + ".old")
            with open(p, "a", encoding="utf-8") as f:
                f.write(_dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
        except Exception:
            pass

    _print_gate = threading.Lock()       # one print at a time: WebView2 refuses a second job while one is running

    def _gate(self):
        """One laptop: a second press while printing is «busy». Two laptops: the other one's paper waits its turn, it is never lost."""
        h = getattr(self._app, "_hub", None)
        return Api._print_gate.acquire(timeout=60) if h and h.on() else Api._print_gate.acquire(blocking=False)

    def print_silent(self, paper="a4", height_mm=0, width_mm=0, printer=""):
        """Print straight to the printer, no dialog (Windows WebView2), and WAIT for the printer's real answer.
        Never holds the shop lock (the sale, the screen and the photos keep working while the printer works).
        Returns True, or a short reason the screen turns into an Arabic message:
        no_printer / no_webview / busy / printer_unavailable / timeout / error. False = not Windows (the screen uses the browser's print)."""
        if not self._uid:
            return {"ok": False, "error": "سجّل الدخول أولاً"}
        if sys.platform != "win32":
            return {"ok": True, "data": False}
        if not self._gate():
            return {"ok": True, "data": "busy"}
        import time as _t
        t0 = _t.time()
        try:
            res = self._print_now(paper, height_mm, width_mm, printer)
            self._print_log("page %s on %r -> %s in %.1fs" % (paper, printer or "default", res, _t.time() - t0))
            return {"ok": True, "data": res}
        except Exception as e:
            print("print:", e, flush=True)
            self._print_log("page %s on %r: %r" % (paper, printer or "default", e))
            return {"ok": True, "data": "error"}     # never block a sale on printing
        finally:
            Api._print_gate.release()

    def _print_now(self, paper, height_mm, width_mm, printer):
        import webview
        pick = self._pick_printer(str(printer or "").strip(), paper != "label")   # may ask Windows for its printers (a few seconds): no lock held
        if pick is None:
            return "no_printer"              # only PDF «printers» here: nothing real to print on
        w = webview.windows[0]
        form = w.native
        wv = getattr(getattr(form, "browser", None), "webview", None)
        if wv is None or wv.CoreWebView2 is None:
            return "no_webview"
        from System import Action
        box = {}

        def go():                            # on the window's own thread: only start the job, never wait here
            try:
                core2 = wv.CoreWebView2
                ps = core2.Environment.CreatePrintSettings()
                ps.ShouldPrintBackgrounds = True
                ps.ShouldPrintHeaderAndFooter = False
                if pick:
                    try:
                        ps.PrinterName = str(pick)              # a named printer (the label printer); empty = the default one
                    except Exception:
                        pass
                if paper == "label":         # labels: the label's own size, no margins, no shrinking
                    ps.PageWidth, ps.PageHeight = max(15.0, float(width_mm or 75)) / 25.4, max(10.0, float(height_mm or 13)) / 25.4
                    ps.MarginTop = ps.MarginBottom = ps.MarginLeft = ps.MarginRight = 0
                    try:
                        ps.ScaleFactor = 1.0
                    except Exception:
                        pass
                elif paper in ("th80", "th58"):   # a thermal roll: 80 or 58 mm wide, as long as the content
                    ps.PageWidth, ps.PageHeight = (58 if paper == "th58" else 80) / 25.4, max(60.0, float(height_mm or 0)) / 25.4
                    ps.MarginTop = ps.MarginBottom = 0.04
                    ps.MarginLeft = ps.MarginRight = 0.06
                elif paper == "a5":
                    ps.PageWidth, ps.PageHeight = 5.83, 8.27
                else:
                    ps.PageWidth, ps.PageHeight = 8.27, 11.69
                box["task"] = core2.PrintAsync(ps)
            except Exception as e:
                box["err"] = e
        form.Invoke(Action(go))
        if box.get("err") is not None:
            msg = str(box["err"]).lower()
            return "busy" if "progress" in msg else "error"
        t = box.get("task")
        if t is None:
            return "error"
        try:
            if not t.Wait(90000):            # the printer's answer comes back on the window's thread; this thread only waits
                return "timeout"
            st = str(t.Result)
        except Exception as e:
            msg = str(e).lower()
            return "busy" if "progress" in msg else "error"
        if st.endswith("Succeeded"):
            return True
        if st.endswith("PrinterUnavailable"):
            return "printer_unavailable"
        return "error"

    def open_url(self, url):
        """Open a WhatsApp chat in the computer's browser/app (WhatsApp's own links only)."""
        def f():
            self._need_login()
            if not str(url).startswith(("https://wa.me/", "https://api.whatsapp.com/")):
                raise GoldError("رابط غير مسموح")
            import webbrowser
            webbrowser.open(url)
            return True
        return self._run(f)

    def set_showcase(self, code, d):
        return self._run(lambda: self._s.set_showcase(self._need_login(), code, d.get("new_days"), d.get("featured"),
                                                      d.get("featured_days")))

    def showcase_settings(self, d=None):
        def f():
            uid = self._need_login()
            cur = dict(self._s.setting("showcase", {}) or {})
            cur.setdefault("new_days", 14)
            if d is not None:
                self._s.require(uid, "owner", "manager")
                cur["new_days"] = max(0, min(90, int(d.get("new_days", cur["new_days"]))))
                self._s.set_setting("showcase", cur)
            return cur
        return self._run(f)

    def set_piece_photos(self, code, roles):
        return self._run(lambda: self._s.set_piece_photos(self._need_login(), code, roles))

    def piece_photos(self, code):
        def f():
            import core
            p = self._s.piece(code)
            return {"code": p["code"], "title": p["title"] or p["type"], "roles": core.piece_roles(p)}
        return self._run(f)

    def set_piece_media(self, code, d):
        return self._run(lambda: self._s.set_piece_media(self._need_login(), code, d.get("title"), d.get("photos"),
                                                         d.get("style"), d.get("occasion"), d.get("description"),
                                                         d.get("show_online")))

    def list_pieces(self, status=None, branch_id=None, search=""):
        def f():
            rows = self._s.list_pieces(status or None, branch_id or None, search or "")
            pi = (self._s.setting("piece_interest", {}) or {}).get("by_code") or {}
            for r in rows:                         # from the website, through the sync: people who opened it / saved it
                v = pi.get(r["code"]) or [0, 0]
                r["views"], r["saves"] = v[0], v[1]
            return rows
        return self._run(f)

    def interest_info(self):
        return self._run(lambda: {"at": (self._s.setting("piece_interest", {}) or {}).get("at")})

    def piece(self, code):
        def f():
            self._need_login()
            p = self._s.piece(code)
            p["pricing"] = self._s.piece_price(p)
            res = self._s.reservation_for_piece(p["id"])
            if not res and p["status"] == "reserved":            # held by a website order (known from the server)
                wh = (self._s.setting("web_holds", {}) or {}).get(p["code"])
                if wh:
                    res = {"number": wh.get("number"), "order": wh.get("order"), "deposit": float(wh.get("deposit") or 0) if wh.get("status") == "active" else 0,
                           "web": True, "status": wh.get("status"), "name": wh.get("name"), "phone": wh.get("phone"), "kind": wh.get("kind")}
            p["reservation"] = res
            return p
        return self._run(f)

    def set_piece_status(self, code, status, reason=""):
        return self._run(lambda: self._s.set_piece_status(self._need_login(), code, status, reason))

    def transfer_piece(self, code, to_branch):
        return self._run(lambda: self._s.transfer_piece(self._need_login(), code, to_branch))

    def label(self, code):
        return self._run(lambda: dict(self._s.label(code), url=(self._app.server.url() if self._app.server
                                                                 else "") + "/p/" + code))

    # ---- invoices
    def create_sale(self, d):
        def f(d=d):
            import cards
            import ops
            uid, s = self._need_login(), self._s
            ops.till_gate(s, uid)                     # only with the branch's shift open, never during/after a stocktake
            if len(" ".join(str(d.get("customer_name") or "").split())) < 2:
                raise GoldError("اكتب اسم العميل — لا تظهر فاتورة بدون اسم")
            pr = s.current_prices() or {}
            if any(d.get(a) and pr.get(b) and abs(float(d[a]) - float(pr[b])) > .01 for a, b in (("seen", "k21_sell"), ("seen24", "k24_sell"))):     # two laptops: the other one just changed it
                raise GoldError("تغيّر سعر الذهب قبل لحظات. راجع المبلغ الجديد ثم اضغط دفع")
            adj, reason = float(d.get("adjust_amount") or 0), d.get("adjust_reason", "")
            vip, gift = (d.get("vip_card") or "").strip(), (d.get("gift_card") or "").strip()
            gamt = float(d.get("gift_amount") or 0)
            if vip:                                   # a VIP card takes at most its percentage off the making
                c, cap = cards.vip_cap(s, vip, d["items"])
                disc = round(-adj, 2) if adj < 0 else 0
                if adj > 0 or disc > cap + 1:
                    raise GoldError("خصم VIP أكبر من المسموح لهذه البطاقة")
                if disc:
                    reason = f"خصم بطاقة VIP {c['number']} ({c['discount_pct']:g}%)"
            if gift and gamt > 0:
                cards.check_spend(s, gift, gamt)
            pm = d.get("pay_method")
            if gift and gamt > 0 and pm in (None, "", "cash"):
                pm = "gift"
            credit = bool(d.get("credit"))
            if credit:
                import ledger, ops  # lint-ok
                if len(ops._norm_phone(d.get("customer_phone"))) < 7:
                    raise GoldError("البيع الآجل يحتاج جوال العميل")
                pm = pm or "credit"
            done = {}
            import book
            bk = book.on(s) and (d.get("book") or d.get("pays") is not None)      # the book's sale: whole amounts, and how each currency was paid
            if book.on(s) and not bk and not core.past().get("late"):
                raise GoldError("حدّث البرنامج: البيع أصبح بالنظام الجديد")
            if bk:
                me = book.person(s, uid)
                if vip:
                    raise GoldError("بطاقات VIP متوقفة")
                items = d["items"] if d.get("book") else book.sale_items(s, me, d)
                d = dict(d, items=items)
                gamt, adj, reason = 0, 0, ""

            def settle(v):                            # inside the sale: refused here, nothing at all is saved
                total = float(v["total"])
                if bk:
                    p = book.sale_pays(s, me, d, total)
                    if p["debt"]:
                        done["debt_voucher"] = ledger.add_sale_debt(s, uid, v, round(total - p["debt"], 2), d.get("days") or d.get("due_days"), commit=False)
                    if p["gift"]:
                        done.update(card_paid=p["gift"], card_balance=cards.spend(s, uid, gift, p["gift"], v["number"], commit=False), card_number=cards.find(s, gift)["number"])
                    rows = p["pays"]
                    kinds = {"cash" if x["m"] == "cash" else "gift" if x["m"] == "gift" else "transfer" for x in rows}
                    how = "credit" if p["debt"] else "mixed" if len(kinds) > 1 else (list(kinds) or ["cash"])[0]
                    one = rows[0] if len(rows) == 1 and rows[0]["cur"] != "YER" else None
                    cash = sum(x["amt"] * (x["rate"] or 0) for x in rows if x["m"] == "cash") - sum(x["amt"] * (x["rate"] or 0) for x in p["change"] if x["m"] == "cash")
                    s.db.execute("UPDATE invoices SET pay_method=?, pay_currency=?, pay_foreign=?, cash_in=? WHERE id=?", (how, one and one["cur"], one and one["amt"], round(cash, 2), v["id"]))
                    done["pledge"] = book.sale_done(s, me, v, d, p, d["items"]) or ""
                    return
                card = min(gamt, max(0.0, total)) if gift else 0
                if credit:                            # checked before the drawer line below fits the paid amount into the bill
                    done["debt_voucher"] = ledger.add_sale_debt(s, uid, v, d.get("paid_now") or 0, d.get("due_days"), card=card, commit=False)
                self._cash_part(s, v, d, credit, card)
                if card > 0:
                    done.update(card_paid=card, card_balance=cards.spend(s, uid, gift, card, v["number"], commit=False),
                                card_number=cards.find(s, gift)["number"])
            inv = s.create_sale(uid, d["items"], d.get("customer_name", ""), d.get("customer_phone", ""), adj, reason, 0, pm,
                                trade_in=d.get("trade_in") if isinstance(d.get("trade_in"), list) else None,
                                pay_currency=d.get("currency") if d.get("currency") in ("SAR", "USD") else None,
                                pay_foreign=d.get("foreign_amount") if d.get("currency") in ("SAR", "USD") else None,
                                exchange=d.get("exchange") if isinstance(d.get("exchange"), list) else None,
                                exchange_ok=(bk and bool(d.get("exchange")) and bool(d.get("pw")) and s.check_manager_password(str(d["pw"]))) or bool(d.get("exchange")) and s.check_manager_password(d.get("exchange_password") or ""),
                                settle=settle)
            if credit:
                done["debt_balance"] = ledger.owed(s, d.get("customer_phone"))
            return dict(inv, **done)
        r = self._run(f)
        if r.get("ok") and r["data"].get("number"):           # the electronic invoice goes into the shop's invoice folder
            threading.Thread(target=self._archive_invoice, args=(r["data"]["number"],), daemon=True).start()
        return r

    @staticmethod
    def _cash_part(s, inv, d, credit, card):
        """What of this sale went into the drawer as cash, when it is not simply all of it or none of it."""
        total, pm = float(inv["total"]), d.get("pay_method")
        cash = None
        if credit:
            cash = 0 if d.get("paid_by") == "transfer" else min(max(0.0, float(d.get("paid_now") or 0)), max(0.0, total - card))
        elif card > 0:                                    # a card, then the rest: in cash unless the seller chose a transfer
            rest = max(0.0, total - card)
            cash = 0 if pm == "transfer" else min(rest, max(0.0, float(d.get("cash_part") or 0))) if pm == "mixed" else rest
        elif pm == "mixed" and d.get("cash_part") not in (None, ""):
            cash = float(d["cash_part"])
            if not 0 <= cash <= total:
                cash = max(0.0, min(cash, total))
        elif total < 0 and pm in (None, "", "cash"):      # more given back than the drawer holds: the rest came from outside it
            import ops
            sh = ops.current_shift(s, inv.get("user_id")) or {}
            now_ = float(sh.get("expected_now") or 0)
            if sh and now_ < 0:
                cash = min(0.0, total - now_)
        if cash is not None:
            s.db.execute("UPDATE invoices SET cash_in=? WHERE id=?", (round(cash, 2), inv["id"]))

    # ---- the shop's own folder of electronic invoices (every one, kept on this computer; the server keeps 60 days)
    def _invoice_dir(self):
        with self._app.lock:
            d = str(self._s.setting("invoice_dir", "") or "")
        return d or os.path.join(os.path.expanduser("~"), "Documents", "فواتير جمال المشرقي")

    def _archive_path(self, inv):
        return os.path.join(self._invoice_dir(), str(inv.get("created_at") or "")[:7] or "other", "%s.pdf" % inv["number"])

    def _archive_invoice(self, number):
        try:
            import invoice_render
            with self._app.lock:
                inv = self._s.invoice(number)
            p = self._archive_path(inv)
            import invoice_link
            if invoice_link.archive_file(p, inv):        # an older invoice's file with the same number is set aside
                return p
            os.makedirs(os.path.dirname(p), exist_ok=True)
            raw = invoice_render.pdf_e(inv)
            with open(p + ".tmp", "wb") as fh:
                fh.write(raw)
            os.replace(p + ".tmp", p)
            return p
        except Exception as e:
            self._print_log("archive %s: %r" % (number, e))
            return None

    def invoice_folder(self):
        """Opens the folder of electronic invoices (made if missing)."""
        d = self._invoice_dir()
        try:
            os.makedirs(d, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(d)                      # noqa: lint-ok (Windows only)
            return {"ok": True, "data": d}
        except Exception as e:
            return {"ok": False, "error": "تعذّر فتح المجلد: %s" % e}

    # ---- NFC cards (VIP and gift)
    def _cards(self, fn, *a):
        import cards
        return self._run(lambda: getattr(cards, fn)(self._s, self._need_login(), *a))

    def cards_list(self, search="", kind=""):
        import cards
        return self._run(lambda: (self._need_login(), cards.listing(self._s, search, kind))[1])

    def card_lookup(self, raw):
        import cards
        return self._run(lambda: (self._need_login(), cards.lookup(self._s, raw))[1])

    def card_issue(self, d):
        return self._cards("issue", d)

    def card_topup(self, raw, amount, note="", method="cash"):
        return self._cards("topup", raw, amount, note, method)

    def card_status(self, raw, status):
        return self._cards("set_status", raw, status)

    def card_adjust(self, raw, balance, note):
        return self._cards("adjust", raw, balance, note)

    # ---- customer debts and vouchers
    def debtors(self, search=""):
        import ledger
        return self._run(lambda: (self._need_login(), {"rows": ledger.debtors(self._s, search), "totals": ledger.totals(self._s)})[1])

    def debt_statement(self, phone):
        import ledger
        return self._run(lambda: (self._need_login(), ledger.statement(self._s, phone))[1])

    def debt_pay(self, phone, amount, note="", method="cash"):
        import ledger
        if __import__("book").on(self._s) and not core.past().get("late"):
            return {"ok": False, "error": "السداد أصبح على كل فاتورة على حدة من «الحسابات»"}
        return self._run(lambda: ledger.receive(self._s, self._need_login(), phone, amount, note, method))

    def voucher(self, number):
        import ledger
        return self._run(lambda: (self._need_login(), ledger.voucher(self._s, number))[1])

    # ---- the seller's ID for the purchase voucher: scanned on the shop's printer, kept on this computer only (seller_id.py)
    _scan_gate = threading.Lock()

    def _id_view(self):
        import base64, seller_id
        c = getattr(self, "_idcard", None)
        if not c:
            return None
        return {"token": c["token"], "sure": c["sure"],
                "img": "data:image/jpeg;base64," + base64.b64encode(seller_id.jpeg(c["img"], 85, 900)).decode()}

    def id_scan(self):
        """Scan the card on the glass, cut it out and turn it. About twenty seconds; the shop's lock is not held."""
        import seller_id, uuid
        if not self._uid:
            return {"ok": False, "error": "سجّل الدخول أولاً"}
        if not Api._scan_gate.acquire(blocking=False):
            return {"ok": False, "error": seller_id.ERRORS["busy"]}
        try:
            img, sure = seller_id.take()
            self._idcard = {"token": uuid.uuid4().hex, "img": img, "sure": sure}
            return {"ok": True, "data": self._id_view()}
        except seller_id.ScanError as e:
            self._print_log("id scan: %s %s" % (e.code, e.detail))
            return {"ok": False, "error": str(e)}
        except Exception as e:
            self._print_log("id scan: %r" % (e,))
            return {"ok": False, "error": seller_id.ERRORS["error"]}
        finally:
            Api._scan_gate.release()

    def id_turn(self):
        """«تدوير»: a quarter turn each press."""
        def f():
            import seller_id
            self._need_login()
            c = getattr(self, "_idcard", None)
            if c:
                c["img"], c["sure"] = seller_id.turn(c["img"], 90), True
            return self._id_view()
        return self._run(f)

    def id_clear(self):
        self._idcard = None
        return {"ok": True, "data": True}

    def report_days(self, period="day"):
        """The list on the reports page: the days (months, years) to pick from."""
        import reports
        return self._run(lambda: (self._s.require(self._need_login(), "owner", "manager", "accountant"), reports.day_list(self._s, period))[1])

    def report_detail(self, kind, period="day", anchor=None, date_to=None):
        def f():
            import reports
            uid = self._need_login()
            self._s.require(uid, "owner", "manager", "accountant")
            if kind not in reports.KINDS:
                raise GoldError("نوع التقرير غير معروف")
            a, b = reports.bounds(period, anchor, date_to)[:2]
            return reports.detail(self._s, kind, a, b, self._s.user(uid)["role"] in core.BOSS)
        return self._run(f)

    def purchase_list(self, period="day", anchor=None, date_to=None):
        """The reports page: the purchase vouchers of the chosen day, month, year or range."""
        def f():
            import reports, seller_id
            self._s.require(self._need_login(), "owner", "manager", "accountant")
            a, b = reports.bounds(period, anchor, date_to)[:2]
            return seller_id.purchases(self._s, a, b)
        return self._run(f)

    def create_purchase(self, d):
        def f():
            import ops
            uid = self._need_login()
            ops.till_gate(self._s, uid)
            import book
            if book.on(self._s):
                s, me = self._s, book.person(self._s, uid)
                if len(" ".join(str(d.get("customer_name") or "").split())) < 2:
                    raise GoldError("اكتب اسم البائع — لا تظهر فاتورة شراء بدون اسم")
                book.buy_check(s, me, d)
                s._hold = True                                # the paper and its money are saved together, or neither
                try:
                    inv = s.create_purchase(uid, d["items"], d.get("customer_name", ""), d.get("customer_phone", ""), d.get("customer_id_note", ""))
                    rows = book.buy_done(s, me, inv, d)
                    yer = round(sum(x["amt"] * (x["rate"] or 0) for x in rows if x["m"] == "cash"), 2)
                    s.db.execute("UPDATE invoices SET cash_out=? WHERE id=?", (yer, inv["id"]))
                finally:
                    s._hold = False
                s.db.commit()
                inv = dict(inv, cash_out=yer)
                return self._id_keep(inv, d)
            if len(" ".join(str(d.get("customer_name") or "").split())) < 2:
                raise GoldError("اكتب اسم البائع — لا تظهر فاتورة شراء بدون اسم")
            sh = ops.current_shift(self._s, uid)
            have = max(0.0, float(sh["expected_now"])) if sh else None      # what the drawer holds before he is paid
            inv = self._s.create_purchase(uid, d["items"], d.get("customer_name", ""), d.get("customer_phone", ""),
                                          d.get("customer_id_note", ""))
            # paid from the drawer as far as it reaches; the rest (or all of it, when the seller says so) came from outside it
            out = 0.0 if d.get("paid_from") == "other" else inv["total"] if have is None else min(have, inv["total"])
            if out < inv["total"]:
                self._s.db.execute("UPDATE invoices SET cash_out=? WHERE id=?", (round(out, 2), inv["id"]))
                self._s.db.commit()
                inv = dict(inv, cash_out=round(out, 2))
            return self._id_keep(inv, d)
        return self._run(f)

    def _id_keep(self, inv, d):
        c = getattr(self, "_idcard", None)
        if c and d.get("id_token") and d["id_token"] == c["token"]:       # this seller's card, never the one before
            try:
                import seller_id
                seller_id.save(self._s, inv["number"], c["img"])
            except Exception as e:                    # the voucher is already saved: say so, never save it twice
                self._print_log("id save %s: %r" % (inv["number"], e))
                inv["id_failed"] = True
        self._idcard = None
        return inv

    # ---- the money and weight book (book.py): one door to do, one to ask
    def book_do(self, m, d=None):
        import book
        if m == "golive" and not core.past():
            r = self._net(lambda: book.ask_first(self._app))
            if not r.get("ok"):
                return r
        r = self._run(lambda: book.do(self._s, self._need_login(), str(m), d))
        if r.get("ok"):
            try:
                if hasattr(self._app._sync, "poke"):
                    self._app._sync.poke()                    # the phones hear it now
            except Exception:
                pass
        return r

    def list_book(self, m, d=None):
        import book
        return self._run(lambda: book.look(self._s, self._need_login(), str(m), d))

    # ---- the customer's name by voice: live words while speaking (the microphone button next to the name)
    def voice_start(self, live=True, kind="name"):
        kind = kind if kind in ("name", "ask", "piece") else "name"
        def f():
            self._need_login()
            import sync_client
            c = sync_client._cfg(self._s)
            if not (c.get("url") and c.get("key")):
                raise GoldError("البرنامج غير مربوط بالموقع — الصوت يحتاج الربط")
            return c
        r = self._run(f)
        if not r.get("ok"):
            return r
        import mic
        try:
            mic.start(r["data"]["url"], r["data"]["key"], live=bool(live), kind=kind)
        except Exception as e:
            return {"ok": False, "error": "تعذّر فتح الميكروفون: %s" % e}
        return {"ok": True, "data": True}

    def voice_poll(self):
        """What is written so far (the screen asks several times a second)."""
        import mic
        cur = mic.current()
        return {"ok": True, "data": cur.poll() if cur else {"text": "", "live": False, "ended": True}}

    def voice_stop(self):
        """Stops and returns the final words. The talk with the server happens outside the program's lock."""
        import mic, sync_client
        r = self._run(lambda: (self._need_login(), sync_client._cfg(self._s))[1])
        if not r.get("ok"):
            return r
        c = r["data"]
        try:
            cur = mic.current()
            kind = getattr(cur, "kind", "name") if cur else "name"
            return {"ok": True, "data": mic.finish(lambda wav: mic.transcribe(c.get("url", ""), c.get("key", ""), wav, kind))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def voice_cancel(self):
        import mic
        try:
            mic.finish(None)
        except Exception:
            pass
        return {"ok": True}

    # ---- «مساعد المحل»: the owner's assistant (shop_ai.py); its tools read this computer's data, the model is reached
    #      through the shop's server (the key stays there). The owner, the manager and the accountant.
    def _assistant(self):
        import shop_ai, sync_client
        with self._app.lock:
            uid = self._need_login()
            self._s.require(uid, "owner")
            c = sync_client._cfg(self._s)
        if not (c.get("url") and c.get("key")):
            raise GoldError("المساعد يحتاج البرنامج مربوط بالموقع (الإعدادات ← الربط بالموقع)")
        a = getattr(self._ai_at, "assistant", None)
        if a is None or getattr(a, "_link", None) != (c["url"], c["key"], uid):        # another person signed in: his own talk
            a = shop_ai.ShopAssistant(self._s, self._app.lock, shop_ai.server_model(c["url"], c["key"]))
            a._link = (c["url"], c["key"], uid)
            self._ai_at.assistant = a
        return a

    def assistant_ask(self, message, context=None):
        """One question; the answer text and its cards. The model call happens outside the program's lock."""
        try:
            a = self._assistant()
            return {"ok": True, "data": a.ask(message, context)}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200] or "المساعد لم يستجب"}

    # ---- the screen's own settings (printing fit, labels, paper, auto-print, night look) kept in the program's database:
    # the window's memory is wiped when the program closes, so these would otherwise go back to the defaults
    UI_KEYS = ("gm_inv", "gm_label", "gm_paper", "gm_autoprint", "gm_a5", "theme")

    def ui_prefs(self):
        try:
            with self._app.lock:
                d = self._s.setting("ui_prefs", {}) or {}
            return {"ok": True, "data": {k: v for k, v in d.items() if k in self.UI_KEYS and isinstance(v, str)}}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def ui_pref_set(self, key, value):
        try:
            if key not in self.UI_KEYS:
                return {"ok": False, "error": "إعداد غير معروف"}
            value = str(value if value is not None else "")[:4000]
            with self._app.lock:
                d = dict(self._s.setting("ui_prefs", {}) or {})
                d[key] = value
                self._s.set_setting("ui_prefs", d)
                back = (self._s.setting("ui_prefs", {}) or {}).get(key)
            return {"ok": back == value, "data": back}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def assistant_reset(self):
        a = getattr(self._ai_at, "assistant", None)
        if a:
            a.reset()
        return {"ok": True}

    def assistant_do(self, do, params=None, fields=None):
        """A card the owner confirmed in the assistant: the things that change the shop's data run here, with the manager's
        password where it is needed (the password never goes to the model)."""
        p, fl = dict(params or {}), dict(fields or {})
        pw = str(fl.get("password") or "")

        def need_pw():
            if not self._s.check_manager_password(pw):
                raise GoldError("كلمة السر غير صحيحة")

        def f():
            import ops
            uid = self._need_login()
            self._s.require(uid, "owner")
            if do == "shift_open":
                r = ops.open_shift(self._s, uid, float(fl.get("cash") if fl.get("cash") not in (None, "") else p.get("cash") or 0))
                return {"text": "فُتحت الوردية، والدرج %s ريال." % "{:,.0f}".format(r["opening_cash"])}
            if do == "shift_close":
                need_pw()
                r = ops.close_shift(self._s, uid, float(fl.get("cash") or 0), "من المساعد")
                diff = float(r.get("counted_cash") or 0) - float(r.get("expected_cash") or 0)
                return {"text": "أُغلقت الوردية. المتوقع %s · المعدود %s · %s" % ("{:,.0f}".format(r.get("expected_cash") or 0), "{:,.0f}".format(r.get("counted_cash") or 0),
                                                                              "مطابق" if abs(diff) < 1 else ("زيادة " if diff > 0 else "عجز ") + "{:,.0f}".format(abs(diff)))}
            if do == "stocktake_start":
                need_pw()
                cur = self._s.one("SELECT id FROM stocktakes WHERE status='open' ORDER BY started_at DESC LIMIT 1")
                t = ops.stocktake_get(self._s, cur["id"]) if cur else ops.stocktake_start(self._s, uid, None)
                return {"text": "بدأ الجرد. امسح القطع هنا.", "stocktake": t}
            if do == "stocktake_scan":
                return {"stocktake": ops.stocktake_scan(self._s, uid, p.get("id"), str(fl.get("code") or p.get("code") or ""))}
            if do == "stocktake_close":
                r = ops.stocktake_close(self._s, uid, p.get("id"))
                res = r.get("result") if isinstance(r.get("result"), dict) else json.loads(r.get("result") or "{}")
                miss = res.get("missing") or []
                return {"text": "انتهى الجرد: %s من %s%s" % (res.get("found_n", 0), res.get("expected_n", 0),
                                                              " — كله موجود" if not miss else " — ناقص %d: %s" % (len(miss), "، ".join(m.get("code", "") for m in miss[:12]))),
                        "stocktake": r}
            if do == "close_day":
                need_pw()
                r = ops.close_day(self._s, uid)
                return {"text": "أُغلق اليوم وأُرسل التقرير.\n" + "\n".join(r.get("lines") or []), "closed": True}
            if do == "set_prices":
                need_pw()
                prm = {k: float(p[k]) for k in ("k21_sell", "k21_buy", "k24_sell", "k24_buy", "pound_sell", "pound_buy") if p.get(k)}
                self._s.set_prices(uid, **prm)
                import sync_client
                sync_client.mark_price_changed(self._s)
                return {"text": "اعتمدت أسعار اليوم: بيع %s · شراء %s. تصل للموقع والقناة." % ("{:,.0f}".format(prm["k21_sell"]), "{:,.0f}".format(prm["k21_buy"]))}
            if do == "restock_done":
                r = ops.restock_done(self._s, uid)
                return {"text": "تمام، بدأ عدّ الجرامات من جديد (التنبيه عند %s جرام)." % "{:,.0f}".format(r["threshold_g"])}
            if do == "restock_limit":
                r = ops.set_restock_threshold(self._s, uid, p.get("grams") or 0)
                return {"text": "تنبيه الشراء أصبح كل %s جرام." % "{:,.0f}".format(r["threshold_g"])}
            if do == "backup":
                self._s.backup()
                return {"text": "تمت النسخة الاحتياطية."}
            if do == "whatsapp":
                return {"text": "فُتح واتساب العميل، اضغط إرسال.", "url": None, "number": p.get("number")}
            raise GoldError("أمر غير معروف")
        r = self._run(f)
        if r.get("ok") and do == "whatsapp":                    # the link is made outside the lock (same as the share button)
            u = self.invoice_share(p.get("number"))
            if not u.get("ok"):
                return u
            r["data"]["url"] = u["data"]
        a = getattr(self._ai_at, "assistant", None)
        if r.get("ok") and a and r["data"].get("text"):
            a.note(r["data"]["text"])
        return r

    def till_lock(self):
        """Why the cashier is closed right now ("" when open) — the cashier screen shows it."""
        return self._opsu("till_lock")

    def invoice(self, number):
        return self._run(lambda: (self._need_login(), self._s.invoice(number))[1])

    def list_invoices(self, kind=None, q="", day=""):
        return self._run(lambda: (self._need_login(), self._s.list_invoices(kind or None, q=q or "", day=day or ""))[1])

    # ---- the sale invoice on the approved A5 design (invoice_render.py): picture, print, share
    def _invoice_data(self, number):
        with self._app.lock:
            self._need_login()
            return self._s.invoice(number)

    def _seller_card(self, number):
        import seller_id
        with self._app.lock:
            return seller_id.load(self._s, number)

    @staticmethod
    def _is_voucher(number):
        return bool(re.fullmatch(r"(RC|DB|PY|RH)-\d{3,9}", str(number or "").strip().upper()))

    def _voucher_data(self, number):
        import ledger
        with self._app.lock:
            self._need_login()
            return ledger.voucher(self._s, number)

    def invoice_png(self, number):
        """The customer's copy as a picture, for the invoice window."""
        try:
            import base64, io, invoice_render
            if self._is_voucher(number):
                b = io.BytesIO()
                img = invoice_render.render_voucher(self._voucher_data(number), 300, ("shop",))[0]
                img.resize((1700, int(img.height * 1700 / img.width))).save(b, "PNG")
                return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()}
            inv = self._invoice_data(number)
            if inv["kind"] == "purchase":                 # the shop's copy: the one with the seller's ID
                img = invoice_render.render_purchase(inv, 300, ("shop",), self._seller_card(number))[-1]
                b = io.BytesIO()
                img.resize((1700, int(img.height * 1700 / img.width))).save(b, "PNG")
                return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()}
            return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(invoice_render.png(inv, "customer", 1700)).decode()}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    @prints.anywhere
    def print_invoice(self, number, opts=None):
        """Print an invoice or a voucher on A5, straight to the printer (never through the screen's engine): the customer's copy alone. The
        shop's copy (with the seller's ID on a purchase) comes only when asked for by name, from the document's own window. True, or a reason (no_printer / busy / printer_unavailable / error / not_windows)."""
        if not self._uid:
            return {"ok": False, "error": "سجّل الدخول أولاً"}
        if sys.platform != "win32" and not prints.sinking():
            return {"ok": True, "data": "not_windows"}
        if not prints.sinking() and not self._gate():
            return {"ok": True, "data": "busy"}
        import time as _t
        t0, res, o, which = _t.time(), "error", opts or {}, ()
        try:
            import invoice_render, label_print
            inv = {"kind": "voucher"} if self._is_voucher(number) else self._invoice_data(number)
            which = ("shop",) if o.get("copies") == "shop" else ("customer",)
            pr = str(o.get("pr") or "").strip() or ("" if prints.sinking() else label_print.default_printer())
            if not pr and not prints.sinking():
                raise OSError("no_printer")
            pages = (invoice_render.render_voucher(self._voucher_data(number), 300, which) if inv["kind"] == "voucher" else
                     invoice_render.render_purchase(inv, 300, which, self._seller_card(number)) if inv["kind"] == "purchase"
                     else invoice_render.render(inv, 300, which))
            pages = [invoice_render.ink(invoice_render.fit_page(p, *self._inv_fit(o)), o.get("ink")) for p in pages]
            color = o.get("color")
            prints.send("gdi_pages", pr, pages, 210.0, 148.5, paper=11, landscape=True,
                                  color=None if color in (None, "", "auto") else bool(int(color)) if str(color).isdigit() else bool(color),
                                  title="Gamal invoice " + str(number))
            res = True
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:
            res = str(e) if str(e) in ("no_printer", "printer_unavailable") else "error"
            self._print_log("invoice %s on %r: %s" % (number, o.get("pr") or "default", e))
        except Exception as e:
            self._print_log("invoice %s on %r: %r" % (number, o.get("pr") or "default", e))
        finally:
            if not prints.sinking():
                Api._print_gate.release()
        self._print_log("invoice %s (%s) on %r -> %s in %.1fs" % (number, "+".join(which), o.get("pr") or "default", res, _t.time() - t0))
        return {"ok": True, "data": res}

    @staticmethod
    def _inv_fit(o):
        """margin (mm, default 3: what an ordinary inkjet cannot reach), size %, move right/down (mm)."""
        def num(k, d):
            try:
                return float(o.get(k) if o.get(k) not in (None, "") else d)
            except (TypeError, ValueError):
                return d
        return num("margin", 3.0), num("scale", 100.0), num("dx", 0.0), num("dy", 0.0)

    def invoice_print_preview(self, opts=None):
        """What the printer will get, as a picture for the settings: the page with the chosen margin, size and move, and
        the strip the printer cannot ink (about 3 mm) shaded, so the frame can be seen to sit inside it."""
        try:
            import base64, io, invoice_render
            from PIL import ImageDraw
            o = opts or {}
            row = None
            with self._app.lock:
                self._need_login()
                row = self._s.one("SELECT number FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")
            if row:
                inv = self._invoice_data(row["number"])
            else:
                inv = {"number": "DS000000", "created_at": core.now(), "customer_name": "عميل تجريبي",
                       "items": [{"description": "خاتم", "code": "D000001", "weight": 4.25, "line_total": 425000}],
                       "total": 425000, "words": "", "demo": True}
            page = invoice_render.ink(invoice_render.fit_page(invoice_render.render(inv, 300, ("customer",))[0], *self._inv_fit(o)), o.get("ink"))
            img = page.resize((1000, int(page.height * 1000 / page.width)))
            k = 1000 / 210.0
            edge = int(round(3 * k))
            shade = img.copy()
            d = ImageDraw.Draw(shade)
            W, H = img.size
            for box in ((0, 0, W, edge), (0, H - edge, W, H), (0, 0, edge, H), (W - edge, 0, W, H)):
                d.rectangle(box, fill=(235, 90, 90))
            img = Image_blend(img, shade)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "خطأ غير متوقع: " + str(e)}

    def invoice_share(self, number):
        """WhatsApp: the customer's chat (or WhatsApp's contact picker) with a short message and the invoice link, which
        opens the same invoice picture on the shop's site. Without a link to the server: the old text message."""
        try:                                          # the invoice reaches the site before WhatsApp opens (no lock held: the screen never waits on the network)
            import sync_client
            sync_client.push_now(self._s, lock=self._app.lock)
        except Exception:
            pass
        def f():
            import invoice_link, sync_client
            inv = self._invoice_data(number)
            with self._app.lock:
                c = sync_client._cfg(self._s)
                shop = (self._s.setting("shop", {}) or {}).get("name") or "جمال المشرقي للذهب والمجوهرات"
            ph = re.sub(r"\D", "", str(inv.get("customer_phone") or ""))
            if ph.startswith("00"):
                ph = ph[2:]
            elif ph.startswith("0"):
                ph = "967" + ph[1:]
            elif len(ph) == 9:
                ph = "967" + ph
            key = c.get("key") or ""
            if key:                                   # the same message and link the staff send from Telegram
                import invoices_tg
                return invoices_tg.wa_url(inv, invoice_link.url(core.SITE_DEFAULT, key, inv["number"]))
            lines = [shop, "فاتورة رقم %s" % inv["number"], ""]
            lines += ["الإجمالي: {:,.0f} ريال يمني".format(float(inv.get("total") or 0)), ""]
            lines.append("شكراً لثقتكم، نتشرف بخدمتكم دائماً.")
            import urllib.parse as _u
            return "https://api.whatsapp.com/send?" + ("phone=%s&" % ph if ph else "") + "text=" + _u.quote("\n".join(lines), safe="")
        return self._run(f)

    def void_invoice(self, number, reason):
        r = self._run(lambda: (self._need_login(), self._s.one("SELECT desk, status FROM invoices WHERE number=?", (str(number),)))[1])
        x = r.get("data") or {}
        if x.get("desk") and core.past().get("late"):        # made on the second laptop while alone: the site told both
            return self._run(lambda: None if x["status"] == "void" else self._s.void_invoice(self._need_login(), number, reason))
        if x.get("desk"):                                     # a seller's invoice: his drawer is on the site, so it is cancelled there first
            def g():
                with self._app.lock:
                    self._s.require(self._need_login(), "owner", "manager")
                if not str(reason or "").strip():
                    raise GoldError("سبب الإلغاء مطلوب")
                a = self._desk_ask("void", {"number": number, "reason": reason})
                self._desk_pull()
                with self._app.lock:
                    self._void_told(number, reason)
                return a
            return self._net(g)

        def f():
            import ops
            uid = self._need_login()
            ops.till_gate(self._s, uid)               # a void moves the drawer too
            self._s.void_invoice(uid, number, reason)
            self._void_told(number, reason)
        return self._run(f)

    def _void_told(self, number, reason):
        """The owner hears of every cancelled invoice on Telegram: a second trace, outside this computer."""
        import ops
        s = self._s
        i = s.one("SELECT total, customer_name FROM invoices WHERE number=?", (str(number),)) or {}
        ops.notify(s, "shift", "أُلغيت الفاتورة " + str(number), "ألغاها %s · المبلغ %s ر.ي · العميل %s\nالسبب: %s" % (
            s.user(self._uid)["name"], "{:,.0f}".format(i.get("total") or 0), i.get("customer_name") or "", str(reason)[:200]))

    # ---- website orders waiting for the shop's word (orders.py on the server)
    def web_orders(self, night=False):
        return self._net(lambda: self._server_post("/api/pos/orders", {"night": bool(night)}).get("orders") or [])

    def web_receipt(self, number):
        return self._net(lambda: self._server_post("/api/pos/order_receipt", {"number": str(number)}).get("img") or "")

    def web_order_act(self, number, act):
        """ok (the money arrived) · ig · bl · close (the morning screen was closed)"""
        def f():
            import sync_client
            with self._app.lock:
                uid = self._need_login()
                u = self._s.user(uid)
                may = u["role"] in core.BOSS
                if act not in ("ok", "ig", "bl", "close") or (not may and act != "close"):
                    raise GoldError("مراجعة الطلبات للمالك أو المدير أو المحاسب")
            r = self._server_post("/api/pos/order_act", {"number": str(number or ""), "act": act if may else "remind", "who": u["name"]})
            sy = getattr(self._app, "_sync", None)
            if act != "close" and sy is not None and hasattr(sy, "poke"):
                sy.poke()                       # the pieces' state comes down now, not in half a minute
            return r
        return self._net(f)

    # ---- reservations
    def reservations(self):
        return self._run(lambda: (self._need_login(), self._s.list_reservations())[1])

    def confirm_reservation(self, number):
        return self._run(lambda: self._s.confirm_reservation(self._need_login(), number))

    def close_reservation(self, number, status, note=""):
        return self._run(lambda: self._s.close_reservation(self._need_login(), number, status, note))

    # ---- reports
    def dashboard(self):
        def f():
            self._need_login()
            d = self._s.dashboard()
            d["handoffs"] = self._s.q("SELECT * FROM handoffs WHERE handled=0 ORDER BY id DESC LIMIT 20")
            d["pending_res"] = self._s.one("SELECT COUNT(*) n FROM reservations WHERE status='pending'")["n"]
            return d
        return self._run(f)

    def report(self, period="day", anchor=None, date_to=None):
        """«التقارير»: a day / month / year / range, with the period before and the log."""
        import reports
        return self._run(lambda: (self._s.require(self._need_login(), "owner", "manager", "accountant"),
                                  reports.report(self._s, period, anchor, date_to))[1])

    def audit(self, only=""):
        return self._run(lambda: (self._s.require(self._need_login(), "owner", "manager"), self._s.audit_log(only=str(only or "")))[1])

    def handoff_done(self, hid):
        return self._run(lambda: (self._need_login(), self._s.db.execute(
            "UPDATE handoffs SET handled=1 WHERE id=?", (hid,)), self._s.db.commit())[0] and True)

    def chat_logs(self):
        return self._run(lambda: (self._s.require(self._need_login(), "owner", "manager"), self._s.q(
            "SELECT session, ts, role, content, skills, cost FROM chat_logs ORDER BY id DESC LIMIT 200"))[1])

    # ---- users / settings
    def users(self):
        return self._run(lambda: (self._s.require(self._need_login(), "owner"), self._s.q(
            "SELECT u.id,u.username,u.name,u.role,u.active,u.branch_id,b.name AS branch_name FROM users u "
            "LEFT JOIN branches b ON b.id=u.branch_id WHERE u.active IN (0,1) ORDER BY u.created_at"))[1])

    def update_my_account(self, d):
        return self._run(lambda: self._s.update_my_account(self._need_login(), d.get("current_password"), d.get("name"), d.get("username"), d.get("new_password")))

    def owner_update_user(self, d):
        return self._run(lambda: self._s.owner_update_user(self._need_login(), d["id"], d.get("name"), d.get("username"), d.get("new_password"), d.get("role"),
                                                           d["branch_id"] if "branch_id" in d else "__keep__", d.get("active"), bool(d.get("delete"))))

    def create_user(self, d):
        return self._run(lambda: (self._s.require(self._need_login(), "owner"), self._s.create_user(
            d["username"], d["name"], d["role"], d["password"], d.get("branch_id") or None, by=self._uid))[1])

    def get_settings(self):
        def f():
            self._s.require(self._need_login(), "owner")
            ai = self._app.agent.cfg()
            ai["api_key"] = ("••••" + ai["api_key"][-4:]) if ai.get("api_key") else ""
            return {"shop": self._s.setting("shop"), "reservation": self._s.setting("reservation"),
                    "min_scrap_margin": self._s.setting("min_scrap_margin"),
                    "pound_weight": self._s.setting("pound_weight"), "ai": ai,
                    "links": self._s.setting("links", {}), "payments": self._s.setting("payments", []),
                    "ai_spent": dict(zip(("today", "month"), self._app.agent._spent()))}
        return self._run(f)

    def save_settings(self, d):
        def f():
            uid = self._s.require(self._need_login(), "owner")["id"]
            s = self._s
            if "shop" in d:
                s.set_setting("shop", dict(s.setting("shop"), **d["shop"]))
            if "reservation" in d:
                s.set_setting("reservation", dict(s.setting("reservation"),
                                                  **{k: float(v) for k, v in d["reservation"].items()}))
            for k in ("min_scrap_margin", "pound_weight"):
                if k in d:
                    s.set_setting(k, float(d[k]))
            if "ai" in d:
                ai = dict(s.setting("ai", {}))
                new = d["ai"]
                if new.get("api_key") and not new["api_key"].startswith("••••"):
                    ai["api_key"] = new["api_key"].strip()
                for k in DEFAULT_AI:
                    if k in new and k != "api_key":
                        ai[k] = new[k]
                if ai.get("api_key") and "enabled" not in new:
                    ai["enabled"] = True        # saving a key turns the assistant on
                s.set_setting("ai", ai)
            if "links" in d:
                s.set_setting("links", {k: str(d["links"].get(k, ""))[:200] for k in ("tiktok", "facebook",
                                                                                     "instagram", "whatsapp", "telegram")})
            if "payments" in d:
                s.set_setting("payments", [{k: str(a.get(k, ""))[:80] for k in ("name", "holder", "account")}
                                           for a in d["payments"]][:8])
            s.log(uid, "settings_change", "settings", None, {k: ("***" if k == "ai" else v) for k, v in d.items()})
            s.db.commit()
            return True
        return self._run(f)

    # ---- website analytics
    def analytics(self, a, b, section="overview"):
        def f():
            self._s.require(self._need_login(), "owner", "manager")
            an = self._app.analytics
            if not an:
                raise GoldError("التحليلات غير متاحة")
            if section == "overview":
                return an.overview(a, b)
            if section == "products":
                rows = an.products(a, b)
                for r in rows:
                    try:
                        p = self._s.piece(r["code"])
                        r.update({"title": p["title"] or p["type"], "status": p["status"],
                                  "photo": __import__("core").card_photo(p)})
                    except GoldError:
                        r.update({"title": r["code"], "status": "?"})
                    r["sold"] = bool(self._s.one(
                        "SELECT 1 FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN pieces p ON "
                        "p.id=ii.piece_id WHERE p.code=? AND i.kind='sale' AND i.status='ok'", (r["code"],)))
                return rows
            if section == "ai":
                d = an.ai(a, b)
                cfg = self._app.agent.cfg()
                d["projection"] = an.projection(a, b, cfg["price_in"], cfg["price_cached"], cfg["price_out"])
                d["model"] = cfg["model"]
                d["handoffs"] = self._s.one("SELECT COUNT(*) n FROM handoffs WHERE substr(ts,1,10) BETWEEN ? AND ?",
                                            (a, b))["n"]
                # requests (reservation/purchase) that came from sessions that talked to the assistant
                d["requests_from_ai_sessions"] = d.get("requests_after_ai", 0)
                return d
            if section == "funnel":
                return an.funnel(a, b)
            if section == "sessions":
                return an.recent_sessions(a, b)
            raise GoldError("قسم غير معروف")
        return self._run(f)

    def session_path(self, session):
        return self._run(lambda: (self._s.require(self._need_login(), "owner", "manager"),
                                  self._app.analytics.session_path(session))[1])

    def backup_now(self):
        return self._run(lambda: (self._need_login(), self._s.backup())[1])

    def test_chat(self, message, session="staff-test"):
        def f():
            self._need_login()
        r = self._run(f)
        if not r["ok"]:
            return r
        return {"ok": True, "data": self._app.agent.chat(session, message)}


def main():
    import engine
    if not engine.ready():               # Windows without what draws the screens: said and installed, never a broken window
        return
    import till_link
    if till_link.linked():               # a second laptop: the main one's screens, no book here
        return till_link.second_main()
    import webview
    from web import Server
    app = App()
    app.server = None
    for port in [8080] + list(range(8181, 8200)):     # 8080 may be taken by another program on this computer
        try:
            app.server = Server(app, port)
            app.server.start()
            break
        except OSError:
            app.server = None
    api = Api(app)
    # the screen is served by the program's own server, so fonts, logos and piece photos all load
    page = f"http://127.0.0.1:{app.server.port}/pos/index.html" if app.server else os.path.join(BASE, "ui", "index.html")
    # full screen from the first moment, with the program's own window bar instead of Windows' white one
    app.window = webview.create_window("جمال المشرقي للذهب والمجوهرات", page,
                                       js_api=api, width=1360, height=860, min_size=(1100, 700), background_color="#f6ead0",
                                       frameless=True, easy_drag=False)
    def _full():                         # the window starts full screen (the frameless window ignores the flag on some PCs)
        try:
            window_do(app, "maxon")
        except Exception:
            pass
    try:
        app.window.events.shown += _full
    except Exception:
        pass
    webview.start(debug=False)


if __name__ == "__main__":
    main()
