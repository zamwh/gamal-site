# -*- coding: utf-8 -*-
"""A second laptop at the same till (Dec 2026).

One laptop is the main one: the book, the printers, the link to the website and the backups are all there, as before. The second one
has no book of its own: it shows the main one's screens and every button pressed on it runs on the main one, through the shop's own
network (no internet needed). So there is one drawer, one shift, one row of invoice numbers, and a piece can't be sold twice. When the
main one is off the second does everything from a copy, linked to the site itself, and hands it over when the main one is back: till_off.py.
When both are on but the Wi-Fi doesn't join them, the same closed messages pass through the shop's site: till_relay.py.

  Hub   runs in the main laptop's program: it listens only after the owner linked a laptop (or while he is linking one).
  Link  runs in the second laptop's program instead of the shop's book.

Linking: the main laptop shows 6 digits, they are typed once on the second. It finds the main one by itself (no address to type), also
later when the router gives it another address. The digits are never sent: both sides prove they know them (SPEKE), a listener learns
nothing and a guesser has 5 tries. From then on everything between the two is encrypted and signed with a key only they have.

Nothing is done twice and nothing is left in doubt: each press has its own number. When the network drops in the middle, the second
laptop asks again with the same number: the main one answers with what it already did, or says it never got it. What changes money is
also written in a small journal (till.db), so the answer survives a restart of the main program."""
import base64
import collections
import hashlib
import hmac
import http.client
import http.server
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zlib

import core
import prints
import till_off
from core import GoldError

PORTS = (8797, 8798, 8799)
UDP = 8796
HELLO = b"GAMAL-TILL?1"
CODE_TTL = 300                 # the 6 digits live 5 minutes
TRIES = 5
LATE = 25                      # a press the main laptop hears of later than this is never carried out: the employee was told to press again
# belongs to the main laptop itself: linking, and which book is open
MAIN_ONLY = {"switch_mode", "live_ask", "live_enter", "reset_demo", "reset_demo_items", "setup_live", "till_pair", "till_pair_state", "till_pair_stop",
             "till_remove", "till_join", "till_can_join", "till_first", "till_firewall", "till_status"}
MAX_BODY = 48_000_000          # a piece with its photos
BASE = os.environ.get("GAMAL_CODE_DIR") or getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
ONLY_MAIN = "هذا يتسوى من اللابتوب الرئيسي"
CUT = "انقطع الاتصال باللابتوب الرئيسي"
# what changes the shop's book, a paper or money: never dropped half way, and kept in the journal
READS = re.compile(r"^(info|features|login_users|notifications|branches|piece|label|invoice|report|audit|users|analytics|dashboard|suppliers|customers|"
                   r"shifts|debtors|voucher|restock|reservations|stocktakes|trade_prices|till_lock|voice_link|"
                   r"(list|get|debt_statement|report|interest|sheet_view|sheet_file|supplier_statement|customer_invoices|purchase_list|cards_list|"
                   r"card_lookup|exchange_lookup|set_info|web_orders|web_receipt|label_png|label_style|invoice_png|invoice_print_preview|sync_status|"
                   r"backup_status|shift_current|stocktake_board|stocktake_check|stocktake_get|day_status|chat_logs|session_path|devices_scan|ui_prefs|"
                   r"piece_photos|count_hold|desk_state|count_phones|count_how|stocktake_compare|cuts_board)\w*)$")

# ---------------------------------------------------------------- the lock on every message
P = int("FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
        "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
        "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9"
        "DE2BCBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)      # RFC 3526, group 14


def _xor(raw, key):
    n = len(raw)
    return (int.from_bytes(raw, "little") ^ int.from_bytes(hashlib.shake_256(key).digest(n), "little")).to_bytes(n, "little") if n else b""


def seal(key, way, head, blob=b""):
    """head (JSON) + blob → packed, encrypted, signed. way: b"q" (asking) or b"r" (answering), so an answer can't be sent back as a question."""
    h = json.dumps(head, ensure_ascii=False, default=str).encode()
    raw = len(h).to_bytes(4, "big") + h + blob
    raw = b"z" + zlib.compress(raw, 1) if len(raw) > 1500 else b"p" + raw
    nonce = secrets.token_bytes(16)
    ct = _xor(raw, hashlib.sha256(key + b"enc" + way + nonce).digest())
    return nonce + ct + hmac.new(hashlib.sha256(key + b"mac").digest(), way + nonce + ct, hashlib.sha256).digest()


def unseal(key, way, box):
    if len(box) < 49:
        raise ValueError("short")
    nonce, ct, tag = box[:16], box[16:-32], box[-32:]
    if not hmac.compare_digest(tag, hmac.new(hashlib.sha256(key + b"mac").digest(), way + nonce + ct, hashlib.sha256).digest()):
        raise ValueError("signature")
    raw = _xor(ct, hashlib.sha256(key + b"enc" + way + nonce).digest())
    raw = zlib.decompress(raw[1:]) if raw[:1] == b"z" else raw[1:]
    n = int.from_bytes(raw[:4], "big")
    return json.loads(raw[4:4 + n]), raw[4 + n:]


def _gen(code, main_id):
    return pow(int.from_bytes(hashlib.shake_256(("gamal-till|%s|%s" % (main_id, code)).encode()).digest(256), "big") % P, 2, P)


def _shared(mine, theirs, a, b):
    if not 1 < theirs < P - 1:
        raise ValueError("bad number")
    z = pow(theirs, mine, P)
    return hashlib.sha256(b"|".join((b"till", b"%x" % a, b"%x" % b, b"%x" % z))).digest()


def _proof(k, who):
    return hmac.new(k, b"proof-" + who, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- small files beside the books (never inside them: the book's copies go to Telegram)
def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def second_file():
    return os.path.join(core.BASE_DIR, "second.json")


def linked():
    """Is this computer a second laptop?"""
    d = _read(second_file())
    return bool(d.get("key") and d.get("main") and d.get("id"))


def undecided(s):
    """A computer just installed: it has not been said yet whether it is the main laptop or a second one."""
    return (getattr(s, "mode", "") == "demo" and not s.setting("till_first") and not (s.setting("sync", {}) or {}).get("key")
            and not s.one("SELECT 1 FROM invoices WHERE kind='sale' LIMIT 1"))


def restart():
    exe = sys.executable
    subprocess.Popen([exe] + sys.argv[1:] if getattr(sys, "frozen", False) else [exe] + sys.argv, close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    os._exit(0)


def host_name():
    return (socket.gethostname() or "لابتوب")[:40]


# ---------------------------------------------------------------- Windows' firewall: asked once, when the owner links a laptop
FW = "Gamal Almshrqi Till"


def firewall_ok():
    if sys.platform != "win32":
        return True
    try:
        return subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", "name=" + FW], capture_output=True, timeout=15,
                              creationflags=0x08000000).returncode == 0
    except Exception:
        return False


def firewall_cmd(exe):
    """An old «block» answer for the program wins over any permission, so it goes first; then the shop's own network only."""
    return ('/c "netsh advfirewall firewall delete rule name=all dir=in program="%s" & netsh advfirewall firewall add rule name="%s" dir=in action=allow '
            'program="%s" profile=any remoteip=localsubnet"' % (exe, FW, exe))


def firewall_open():
    """Windows shows its own yes/no window (administrator)."""
    if sys.platform != "win32" or firewall_ok():
        return True
    import ctypes
    fn = ctypes.WinDLL("shell32").ShellExecuteW
    fn.restype = ctypes.c_void_p
    if int(fn(None, "runas", "cmd.exe", firewall_cmd(sys.executable), None, 0) or 0) <= 32:
        return False                                    # «لا»
    for _ in range(20):
        time.sleep(.5)
        if firewall_ok():
            return True
    return False


# ================================================================ the main laptop
def till_api_class():
    """The shop program's functions as a second laptop may use them. Made on first use (app.py imports this file)."""
    global _TILL_API
    if _TILL_API:
        return _TILL_API
    from app import Api

    class TillApi(Api):
        def __init__(self, app, dev):
            super().__init__(app)
            self._till = dev["id"]
            self._ai_at = self              # its own talk with the assistant

        def info(self):
            r = super().info()
            if r.get("ok"):
                r["data"]["media_base"] = "/media/"
            return r

        def voice_link(self):
            """The second laptop's own microphone talks to the shop's site directly; the key stays in its memory, never on its disk."""
            import sync_client

            def f():
                self._need_login()
                c = sync_client._cfg(self._s)
                if not (c.get("url") and c.get("key")):
                    raise GoldError("البرنامج مو مربوط بالموقع — الصوت يحتاج الربط")
                return {"url": c["url"], "key": c["key"]}
            return self._run(f)

        def sheet_file(self, kind, o=None, what="pdf"):
            """The statement itself: it is saved and opened on the laptop that asked for it."""
            import sheet
            try:
                doc = self._doc(kind, o or {})
                raw = sheet.xlsx(doc) if what == "xlsx" else sheet.pdf(doc)
                return {"ok": True, "data": {"name": doc["name"], "ext": "xlsx" if what == "xlsx" else "pdf", "b64": base64.b64encode(raw).decode()}}
            except GoldError as e:
                return {"ok": False, "error": str(e)}
            except Exception as e:
                return {"ok": False, "error": "ما قدرت أجهز الملف: " + str(e)}

    def no(name):
        def f(self, *a, **k):
            return {"ok": False, "error": ONLY_MAIN}
        f.__name__ = name
        return f
    for n in ("win", "open_url", "readers_wait", "print_silent", "update_now", "invoice_folder", "sheet_save", "voice_start", "voice_poll", "voice_stop", "voice_cancel",
              "devices_install", "devices_events") + tuple(MAIN_ONLY - {"till_status"}):
        setattr(TillApi, n, no(n))
    _TILL_API = TillApi
    return TillApi


_TILL_API = None


class _Call:
    __slots__ = ("ev", "res", "t")

    def __init__(self):
        self.ev, self.res, self.t = threading.Event(), None, time.time()


class _Session:
    def __init__(self, hub, dev):
        self.sid, self.dev = secrets.token_hex(12), dev["id"]
        self.api, self.store = till_api_class()(hub.app, dev), hub.app.store
        self.calls, self.floor, self.seen, self.lk = {}, 0, time.time(), threading.Lock()


class Hub:
    def __init__(self, app, ports=PORTS, udp=UDP):
        self.app, self.ports, self.udp = app, ports, udp
        self.base = app.store.base_dir
        self.path = os.path.join(self.base, "till.json")
        d = _read(self.path)
        self.id, self.devices = d.get("id") or secrets.token_hex(8), list(d.get("devices") or [])
        self.gone = [x for x in (d.get("gone") or []) if time.time() - x.get("t", 0) < 30 * 86400]     # unlinked: only what it had sold before may still arrive
        self.nth = int(d.get("nth") or 0)
        self.sessions, self.chal = {}, {}
        self.doing, self.late, self.rl, self.cl = set(), [], threading.RLock(), threading.Lock()
        self.code = None                          # {"code", "until", "tries", "half": {sid: ...}, "done": name}
        self.lk = threading.RLock()
        self.httpd = self.sock = self.port = None
        self.error = ""
        self._pv = self._kw = ""
        self._jl = threading.Lock()
        self._jdb = None
        self.pcan, self.pq, self.pcv = {}, [], threading.Condition()      # which linked laptop can print what; papers waiting for one (prints.py)
        self.lan, self.far, self._rl = {}, False, None      # when each was last heard on the shop's own network
        import sync_client
        sync_client.TILLS.append(self._tills)
        if self.devices:
            self.start()

    def on(self):
        return bool(self.devices)

    def _save(self):
        _write(self.path, {"id": self.id, "devices": self.devices, "gone": self.gone, "nth": self.nth})

    # ---- listening
    def start(self):
        with self.lk:
            if self.httpd:
                return True
            hub = self

            class S(http.server.ThreadingHTTPServer):
                daemon_threads, request_queue_size = True, 64

                def handle_error(self, request, client_address):
                    pass                          # a laptop that went away in the middle: nothing to say
            if os.name == "nt":
                S.allow_reuse_address = False     # on Windows «reuse» would let two programs share the door
            for p in self.ports:
                try:
                    self.httpd = S(("0.0.0.0", p), _handler(hub))
                    self.port = self.httpd.server_address[1]
                    break
                except OSError as e:
                    self.error = str(e)
            if not self.httpd:
                return False
            def serve(h=self.httpd):
                if sys.platform == "win32":           # while another laptop depends on it, this one does not fall asleep by itself
                    try:
                        import ctypes
                        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)     # until this thread ends
                    except Exception:
                        pass
                h.serve_forever()
            threading.Thread(target=serve, daemon=True, name="till").start()
            threading.Thread(target=self._listen, daemon=True, name="till-site").start()
            try:
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sock.bind(("0.0.0.0", self.udp))
                threading.Thread(target=self._answer, args=(self.sock,), daemon=True, name="till-find").start()
            except OSError:
                self.sock = None                  # the second laptop also looks for the door itself
            return True

    # ---- through the site, when a linked laptop is not heard on the shop's network (till_relay.py)
    def _tills(self, store):
        """The second laptops' own keys for the site, told to it with every round."""
        return [{"id": d["id"], "k": d["skey"]} for d in self.devices if d.get("skey")] if store is getattr(self.app, "store", None) else []

    def _site(self):
        import sync_client
        with self.app.lock:
            c = sync_client._cfg(self.app.store)
        return (c["url"].rstrip("/"), c["key"]) if c.get("url") and c.get("key") else None

    def _listen(self):
        while self.httpd:
            try:
                quiet = [d for d in self.devices + self.gone if d.get("skey") and time.time() - self.lan.get(d["id"], 0) > 6]
                net = self._site() if quiet else None
                if not net:
                    time.sleep(2)
                    continue
                for x in relay(net, {"op": "wait"}, 45).get("q") or []:
                    threading.Thread(target=self._reply, args=(net, x), daemon=True).start()
            except Down:
                time.sleep(8)
            except Exception as e:
                print("till relay:", repr(e), flush=True)
                time.sleep(8)

    def _reply(self, net, x):
        try:
            code, body = self.take(x.get("hd") or {}, base64.b64decode(x.get("box") or ""))
            relay(net, {"op": "ans", "id": x["id"], "code": code, "box": base64.b64encode(body).decode()}, 60)
        except Exception as e:
            print("till relay answer:", repr(e), flush=True)

    def take(self, hd, box, lan=False):
        """One closed message from a second laptop, whichever way it came: (code, closed answer)."""
        try:
            dev = next((d for d in self.devices if d["id"] == hd.get("X-D")), None)
            left = None if dev else next((d for d in self.gone if d["id"] == hd.get("X-D")), None)
            dev = dev or left
            if not dev or not hmac.compare_digest(str(hd.get("X-A") or ""), _stamp(bytes.fromhex(dev["key"]), str(hd.get("X-R") or ""), len(box))):
                return 403, b""
            key = bytes.fromhex(dev["key"])
            q, _ = unseal(key, b"q", box)
            if left and not (q.get("op") == "late" or q.get("op") == "replay" and str(q.get("ts")) <= left["till"]):
                return 403, b""
            if lan:
                self.lan[dev["id"]] = time.time()
            head, blob = self.message(dev, q)
            return 200, seal(key, b"r", dict(head, q=q.get("q")), blob)
        except (ValueError, KeyError, TypeError, zlib.error):
            return 400, b""

    def stop(self):
        with self.lk:
            h, s, self.httpd, self.sock = self.httpd, self.sock, None, None
        if h:
            h.shutdown()
            h.server_close()
        if s:
            s.close()

    def card(self):
        return {"till": 1, "id": self.id, "name": host_name(), "port": self.port, "pairing": self._open_code() is not None}

    def _answer(self, sock):
        while True:
            try:
                b, a = sock.recvfrom(200)
                if b == HELLO:
                    sock.sendto(json.dumps(self.card()).encode(), a)
            except ConnectionResetError:          # Windows: the asker closed before the answer
                continue
            except OSError:
                return

    # ---- linking
    def _open_code(self):
        c = self.code
        return c if c and not c.get("done") and time.time() < c["until"] and c["tries"] < TRIES else None

    def pair_start(self):
        with self.lk:
            if not self.start():
                raise GoldError("ما قدرت أفتح الربط على هذا اللابتوب: " + self.error[:80])
            self.code = {"code": "%06d" % secrets.randbelow(10 ** 6), "until": time.time() + CODE_TTL, "tries": 0, "half": {}}
            return self.pair_state()

    def pair_state(self):
        c = self.code
        if not c:
            return {"st": "off"}
        if c.get("done"):
            return {"st": "done", "name": c["done"]}
        if c["tries"] >= TRIES:
            return {"st": "locked"}
        left = int(c["until"] - time.time())
        return {"st": "code", "code": c["code"], "left": left} if left > 0 else {"st": "over"}

    def pair_stop(self):
        self.code = None
        if not self.devices and not self.sessions:
            self.stop()

    def pair_msg(self, d):
        with self.lk:
            c = self._open_code()
            if not c:
                return {"st": "closed"}
            if d.get("t") == "p1":
                if len(c["half"]) > 40:
                    return {"st": "closed"}
                a = int(str(d["a"])[:600], 16)
                x = secrets.randbits(512)
                b = pow(_gen(c["code"], self.id), x, P)
                sid = secrets.token_hex(8)
                c["half"][sid] = _shared(x, a, a, b)
                return {"st": "ok", "b": "%x" % b, "s": sid}
            k = c["half"].pop(str(d.get("s")), None)
            if k is None:
                return {"st": "closed"}
            if not hmac.compare_digest(_proof(k, b"second"), str(d.get("proof"))):
                c["tries"] += 1
                return {"st": "wrong", "left": TRIES - c["tries"]}
            dev = {"id": secrets.token_hex(8), "name": (re.sub(r"[<>&\"']", "", str(d.get("name") or "")).strip() or "لابتوب ثاني")[:40],
                   "key": secrets.token_hex(32), "at": core.now()[:16]}
            self.devices = [x for x in self.devices if x.get("pc") != d.get("pc")] + [dict(dev, pc=str(d.get("pc") or dev["id"])[:40])]
            self._save()
            c["done"] = dev["name"]
        try:
            import ops
            with self.app.lock:
                ops.notify(self.app.store, "till", "ارتبط لابتوب ثاني بنقطة البيع", "%s\nإذا ما كنت أنت، افصله من الإعدادات ← الأجهزة والملصقات." % dev["name"])
                self.app.store.log(None, "till_linked", "till", dev["id"], {"name": dev["name"]})
                self.app.store.db.commit()
        except Exception as e:
            print("till notice:", e, flush=True)
        return {"st": "linked", "proof": _proof(k, b"main"), "box": base64.b64encode(seal(k, b"r", {"id": dev["id"], "key": dev["key"], "name": host_name()})).decode()}

    def remove(self, did):
        with self.lk:
            gone = [d for d in self.devices if d["id"] == did]
            self.gone += [dict(d, t=time.time(), till=core.now()) for d in gone]
            self.devices = [d for d in self.devices if d["id"] != did]
            self.sessions.pop(did, None)
            self._save()
        self._poke()                                 # the site refuses its key from now on
        return bool(gone)                         # still listening until the program closes: the removed laptop hears that it was removed

    def status(self):
        now = time.time()
        out = []
        for d in self.devices:
            s = self.sessions.get(d["id"])
            live = bool(s and now - s.seen < 12)
            who = ""
            if live and s.api._uid:
                try:
                    who = (self.app.store.user(s.api._uid) or {}).get("name") or ""
                except Exception:
                    pass
            out.append({"id": d["id"], "name": d["name"], "at": d["at"], "live": live, "who": who, "can": self.pcan.get(d["id"], (0, {}))[1] if live else {}})
        return {"can": prints.can(False), "devices": out, "ok": bool(self.httpd) or not self.devices, "name": host_name()}

    def live(self, did):
        s = self.sessions.get(did)
        return bool(s and time.time() - s.seen < 12)

    def pulse(self):
        """One short word for the state of the shop: when it changes, both screens refresh what they show."""
        if self.app.lock.acquire(timeout=.5):
            try:
                s = self.app.store
                q = lambda sql: list((s.one(sql) or {"": 0}).values())
                v = [s.mode, q("SELECT COUNT(*), SUM(status='available') a, SUM(status='reserved') r, SUM(weight*(status='available')) w FROM pieces"),
                     q("SELECT COUNT(*) n, SUM(status='void') v FROM invoices"), s.current_prices(),
                     q("SELECT COUNT(*) n, SUM(closed_at IS NULL) o FROM shifts"), q("SELECT COUNT(*) n, SUM(status='open') o FROM stocktakes"),
                     q("SELECT COUNT(*) n, SUM(status='pending') p, SUM(status='active') a FROM reservations"), getattr(self.app, "_count_by", None)]
                k = s.one("SELECT (SELECT MAX(id) FROM audit) a, (SELECT COUNT(*) FROM customers) c, (SELECT SUM(LENGTH(scanned)) FROM stocktakes WHERE status='open') n")
                self._kw = "%(a)s-%(c)s-%(n)s" % k           # anything at all was written: the screens don't mind, the second laptop's copy does
                self._pv = hashlib.sha1(json.dumps(v, default=str).encode()).hexdigest()[:12]
            except Exception as e:
                print("till pulse:", e, flush=True)
            finally:
                self.app.lock.release()
        return self._pv

    def _letters(self, dev):
        with self.lk:
            if dev.get("nth") is None:
                dev["nth"], self.nth = self.nth, self.nth + 1
                self._save()
            if not dev.get("skey"):                      # its own key for the site: told to the site at once, refused there once it is unlinked
                dev["skey"] = "gs_" + secrets.token_urlsafe(24)
                self._save()
                self._poke()
            return till_off.letters(dev["nth"])

    def _poke(self):
        sy = getattr(self.app, "_sync", None)
        if hasattr(sy, "poke"):
            sy.poke()

    # ---- the journal
    def _j(self, sql, a=()):
        with self._jl:
            if self._jdb is None:
                self._jdb = sqlite3.connect(os.path.join(self.base, "till.db"), check_same_thread=False)
                self._jdb.execute("CREATE TABLE IF NOT EXISTS j (u TEXT PRIMARY KEY, dev TEXT, m TEXT, t REAL, r TEXT)")
            r = self._jdb.execute(sql, a).fetchall()
            self._jdb.commit()
            return r

    # ---- messages from a linked laptop
    def message(self, dev, q):
        op = q.get("op")
        if op == "hello":
            c = secrets.token_hex(16)
            self.chal[dev["id"]] = c
            return {"st": "ok", "c": c, "r": int(os.environ.get("GAMAL_CODE_R") or 0)}, b""
        if op == "open":                              # an old «open» recorded from the air is worth nothing: the number is new each time
            if not q.get("c") or self.chal.pop(dev["id"], None) != q["c"]:
                return {"st": "again"}, b""
            s = _Session(self, dev)
            self.sessions[dev["id"]] = s
            return {"st": "ok", "sid": s.sid}, b""
        if op == "ask":                               # after a restart here: what became of that press?
            r = self._j("SELECT r FROM j WHERE u=? AND dev=?", (str(q.get("u")), dev["id"]))
            return ({"st": "no"} if not r else {"st": "unsure"} if r[0][0] is None else {"st": "done", "r": json.loads(r[0][0])}), b""
        if op == "get":
            return self._file(str(q.get("p") or ""))
        if op == "copy":
            with self.cl:
                v, head, blob = self.pulse(), *till_off.copy_of(self.app.store, self._letters(dev), dev["skey"])
                return dict(head, st="ok", v=v, idx=dev["nth"], now=core.now()), blob
        if op == "replay":
            return till_off.replay(self, dev, q), b""
        if op == "late":
            return till_off.finish(self, dev, q), b""
        s = self.sessions.get(dev["id"])
        if not s or s.sid != q.get("sid") or s.store is not self.app.store:      # restarted, linked again, or another book was opened
            return {"st": "gone"}, b""
        s.seen = time.time()
        if op == "ping":
            if isinstance(q.get("can"), dict):
                self.pcan[dev["id"]] = (time.time(), q["can"])
            with self.pcv:
                n = sum(1 for x in self.pq if x["dev"] == dev["id"] and not x["at"])
            return {"st": "ok", "v": self.pulse(), "k": self._kw, "p": n}, b""
        if op == "prn":                               # its papers, each given once
            with self.pcv:
                x = next((x for x in self.pq if x["dev"] == dev["id"] and not x["at"]), None)
                if not x:
                    return {"st": "none"}, b""
                x["at"] = time.time()
                return {"st": "ok", "id": x["id"]}, json.dumps(x["p"]).encode()
        if op == "prd":
            with self.pcv:
                for x in self.pq:
                    if x["id"] == q.get("id") and x["dev"] == dev["id"]:
                        x["res"] = q.get("res")
                self.pcv.notify_all()
            return {"st": "ok"}, b""
        if op == "call":
            return self._call(s, q), b""
        return {"st": "bad"}, b""

    def prints(self, kind):
        """A linked laptop that is on and has a working printer of this kind, or None."""
        now = time.time()
        L = [(t, d) for d, (t, c) in list(self.pcan.items()) if now - t < 12 and c.get(kind) and any(x["id"] == d for x in self.devices)]
        return max(L)[1] if L else None

    def print_there(self, p):
        """A paper drawn here, printed there. One nobody took is taken back; one that was taken is never given to another: it may be printed."""
        dev = self.prints(p["kind"])
        if not dev:
            return "no_printer"
        x = {"id": secrets.token_hex(8), "dev": dev, "p": p, "at": 0, "res": None, "t": time.time()}
        with self.pcv:
            self.pq.append(x)
            while x["res"] is None and time.time() - (x["at"] or x["t"]) < (prints.DONE if x["at"] else prints.TAKE):
                self.pcv.wait(1)
            self.pq.remove(x)
        return x["res"] if x["res"] is not None else "timeout" if x["at"] else "printer_unavailable"

    def _call(self, s, q):
        n, m = int(q["n"]), str(q["m"])
        with s.lk:
            c = s.calls.get(n)
            if c is None:
                if n <= s.floor:
                    return {"st": "gone"}
                if float(q.get("age") or 0) > LATE:
                    c = s.calls[n] = _Call()
                    c.res = json.dumps({"ok": False, "error": CUT + ". ما انحفظت العملية، أعدها"}, ensure_ascii=False)
                    c.ev.set()
                else:
                    c = s.calls[n] = _Call()
                    threading.Thread(target=self._do, args=(s, c, m, list(q.get("a") or []), str(q.get("u") or "")), daemon=True).start()
            for k in [k for k in s.calls if k < int(q.get("ack") or 0)]:         # answered and received: forgotten
                del s.calls[k]
                s.floor = max(s.floor, k)
        if not c.ev.wait(4):
            return {"st": "wait"}
        return {"st": "done", "r": json.loads(c.res)}

    def _do(self, s, c, m, a, u):
        res = None
        self.doing.add(u)
        try:
            fn = None if m.startswith("_") or not re.fullmatch(r"[a-z0-9_]{2,40}", m) else getattr(s.api, m, None)
            if not callable(fn):
                raise GoldError("أمر غير معروف")
            keep = bool(u) and not READS.match(m)
            if keep and self._j("SELECT 1 FROM j WHERE u=?", (u,)):      # already here: sold alone and handed over, and this old message came after it
                raise GoldError("انحفظت من قبل")
            if keep:
                self._j("INSERT OR REPLACE INTO j (u,dev,m,t,r) VALUES (?,?,?,?,NULL)", (u, s.dev, m, time.time()))
            res = json.dumps(fn(*a), ensure_ascii=False, default=str)
            if keep:
                self._j("UPDATE j SET r=? WHERE u=?", (res if len(res) < 400_000 else json.dumps({"ok": True, "data": None}), u))
                self._j("DELETE FROM j WHERE t<?", (time.time() - 30 * 86400,))
        except GoldError as e:
            res = json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)
        except Exception as e:
            if res is None:
                res = json.dumps({"ok": False, "error": "خطأ غير متوقع: " + str(e)}, ensure_ascii=False)
            print("till call", m, repr(e), flush=True)
        self.doing.discard(u)
        c.res = res
        c.ev.set()

    def _file(self, path):
        """The screens, logos and piece photos: the same few places the program's own server gives, nothing else."""
        from web import CTYPES, media_dir
        if path == "/pos/index.html":
            f, ct = os.path.join(BASE, "ui", "index.html"), "text/html; charset=utf-8"
        elif path == "/pos/book.js":
            f, ct = os.path.join(BASE, "ui", "book.js"), "text/javascript; charset=utf-8"
        else:
            m = re.fullmatch(r"/assets/((?:fonts/)?[A-Za-z0-9_.-]+\.(png|woff2|jpg|webp))", path)
            f = os.path.join(BASE, "assets", m.group(1)) if m else None
            if not m:
                m = re.fullmatch(r"/media/([A-Za-z0-9_-]+\.(jpg|jpeg|png|webp|mp4))", path)
                if not m:
                    return {"st": "none"}, b""
                with self.app.lock:
                    f = os.path.join(media_dir(self.app.store), m.group(1))
            ct = CTYPES[m.group(2)]
        try:
            with open(f, "rb") as fh:
                return {"st": "ok", "ct": ct}, fh.read()
        except OSError:
            return {"st": "none"}, b""


def _handler(hub):
    class H(http.server.BaseHTTPRequestHandler):
        timeout = 20
        server_version, sys_version = "GM", ""

        def log_message(self, *a):
            pass

        def _out(self, code, body):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._out(200 if self.path == "/till" else 404, json.dumps(hub.card()).encode() if self.path == "/till" else b"")

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if self.path == "/pair":
                    if not 0 < n < 5000:
                        return self._out(413, b"")
                    return self._out(200, json.dumps(hub.pair_msg(json.loads(self.rfile.read(n)))).encode())
                dev = next((d for d in hub.devices if d["id"] == self.headers.get("X-D")), None) if self.path == "/till" else None
                dev = dev or (next((d for d in hub.gone if d["id"] == self.headers.get("X-D")), None) if self.path == "/till" else None)
                # who asks is proved before a single byte of the message is read
                if not dev or not 0 < n <= MAX_BODY or not hmac.compare_digest(str(self.headers.get("X-A") or ""), _stamp(bytes.fromhex(dev["key"]), str(self.headers.get("X-R") or ""), n)):
                    return self._out(403, b"")
                self._out(*hub.take(self.headers, self.rfile.read(n), lan=True))
            except (ValueError, KeyError, TypeError, zlib.error):
                self._out(400, b"")
    return H


def _stamp(key, r, n):
    return hmac.new(key, ("%s|%d" % (r, n)).encode(), hashlib.sha256).hexdigest()


# ================================================================ the second laptop
def _local_ips():
    ips = set()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return [i for i in ips if not i.startswith(("127.", "169.254."))]


def _card(ip, port, timeout=.6):
    try:
        c = http.client.HTTPConnection(ip, port, timeout=timeout)
        c.request("GET", "/till")
        d = json.loads(c.getresponse().read(2000))
        c.close()
        return dict(d, ip=ip, port=port) if d.get("till") == 1 else None
    except (OSError, ValueError, http.client.HTTPException, AttributeError):
        return None


def find(want=None, wait=1.2, ports=PORTS, udp=UDP, hints=(), deep=True):
    """The main laptops on this network: asked aloud first; if the router keeps laptops from hearing each other's calls, every address
    of the shop's network is tried (a few seconds). want: a test for the one looked for; stops at the first."""
    want = want or (lambda c: True)
    got = {}
    for ip in hints:
        for p in ports:
            c = _card(ip, p)
            if c and want(c):
                return [c]
    ips = _local_ips()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(.2)
        end = time.time() + wait
        tell = 0
        while time.time() < end:
            if time.time() - tell > .4:
                tell = time.time()
                for to in ["255.255.255.255", "127.0.0.1"] + [i.rsplit(".", 1)[0] + ".255" for i in ips]:
                    try:
                        s.sendto(HELLO, (to, udp))
                    except OSError:
                        pass
            try:
                b, a = s.recvfrom(2000)
                d = json.loads(b)
                if d.get("till") == 1 and a[0] not in got:
                    d["ip"] = a[0]
                    if want(d) and all(x.get("id") != d.get("id") for x in got.values()):     # the same laptop heard on two addresses is one
                        got[a[0]] = d
                        end = min(end, time.time() + .3)
            except (OSError, ValueError, AttributeError):
                pass
    finally:
        s.close()
    if got or not deep:
        return list(got.values())
    todo = collections.deque((i.rsplit(".", 1)[0] + ".%d" % k, p) for p in ports for i in ips for k in range(1, 255))

    def look():
        while todo and not got:
            try:
                ip, p = todo.popleft()
            except IndexError:
                return
            c = _card(ip, p, .7)
            if c and want(c):
                got[ip] = c
    ts = [threading.Thread(target=look, daemon=True) for _ in range(80)]
    [t.start() for t in ts]
    [t.join(9) for t in ts]
    return list({c.get("id"): c for c in got.values()}.values())


def join(code, ports=PORTS, udp=UDP, hints=()):
    """The 6 digits typed on the second laptop. Finds the main one, proves the digits, keeps the key."""
    code = re.sub(r"\D", "", str(code or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    if len(code) != 6:
        raise GoldError("الرمز 6 أرقام")
    mains = find(lambda c: c.get("pairing"), wait=2, ports=ports, udp=udp, hints=hints)
    if not mains:
        raise GoldError("ما لقيت اللابتوب الرئيسي. تأكد أن الجهازين على نفس الواي فاي، وأن الرمز ظاهر الآن على شاشة الرئيسي")
    said = {}
    for m in mains:
        try:
            x = secrets.randbits(512)
            a = pow(_gen(code, m["id"]), x, P)

            def post(d):
                c = http.client.HTTPConnection(m["ip"], m["port"], timeout=12)
                c.request("POST", "/pair", json.dumps(d).encode())
                r = json.loads(c.getresponse().read())
                c.close()
                return r
            r = post({"t": "p1", "a": "%x" % a})
            if r.get("st") != "ok":
                said = said or r
                continue
            b = int(r["b"], 16)
            k = _shared(x, b, a, b)
            r = post({"t": "p2", "s": r["s"], "proof": _proof(k, b"second"), "name": host_name(), "pc": _pc()})
            if r.get("st") != "linked":
                said = r
                continue
            if not hmac.compare_digest(_proof(k, b"main"), str(r.get("proof"))):
                raise ValueError("main")
            d, _ = unseal(k, b"r", base64.b64decode(r["box"]))
            _write(second_file(), {"main": m["id"], "main_name": d["name"], "id": d["id"], "key": d["key"], "ip": m["ip"], "port": m["port"]})
            return {"main": d["name"]}
        except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
            print("till join:", repr(e), flush=True)
            said = said or {"st": "net"}
    if said.get("st") == "wrong":
        raise GoldError("الرمز غلط. باقي لك %d محاولات" % said["left"] if said.get("left") else "محاولات كثيرة غلط. اطلع رمز جديد من اللابتوب الرئيسي")
    if said.get("st") == "closed":
        raise GoldError("الرمز انتهى. اطلع رمز جديد من اللابتوب الرئيسي")
    raise GoldError("انقطع الاتصال أثناء الربط، جرّب مرة ثانية")


def _pc():
    p = os.path.join(core.BASE_DIR, "till_pc.json")
    d = _read(p)
    if not d.get("pc"):
        d = {"pc": uuid.uuid4().hex}
        _write(p, d)
    return d["pc"]


class Down(Exception):
    pass


def relay(net, d, timeout):
    """One word with the shop's site (till_relay.py). net: (address, key)."""
    import urllib.error
    import urllib.request
    try:
        rq = urllib.request.Request(net[0] + "/api/pos/relay", json.dumps(dict(d, key=net[1])).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(rq, timeout=timeout) as a:
            return json.loads(a.read())
    except urllib.error.HTTPError as e:
        raise Down("refused" if e.code == 403 else "site")
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Down("site: " + str(e)[:80])


class Link:
    """The second laptop's line to the main one."""
    def __init__(self, ports=PORTS, udp=UDP, beat=1.5):
        self.cfg = _read(second_file())
        self.key = bytes.fromhex(self.cfg["key"])
        self.at = (self.cfg.get("ip") or "", int(self.cfg.get("port") or ports[0]))
        self.ports, self.udp, self.beat = ports, udp, beat
        self.state, self.v, self.epoch, self.sid = "search", "", 0, None
        self.k = ""
        self.n, self.open = 0, set()
        self.lk, self.ol = threading.Lock(), threading.Lock()
        self.fails, self.stopped, self.printing = 0, False, False
        self.net, self.far, self._ask, self._asked = None, False, None, 0      # the way through the site; far: on it now
        self.off, self.who = None, None              # till_off.Off, and who is signed in here (in memory only)
        self._wake = threading.Event()

    def start(self):
        threading.Thread(target=self._heart, daemon=True, name="till-heart").start()
        if self.off:
            self.net = self.off.net()
            threading.Thread(target=self._copy, daemon=True, name="till-copy").start()
        return self

    # ---- one message
    def _send(self, q, timeout=9):
        q = dict(q, q=secrets.token_hex(8))
        box, r = seal(self.key, b"q", q), secrets.token_hex(8)
        hd = {"X-D": self.cfg["id"], "X-R": r, "X-A": _stamp(self.key, r, len(box))}
        code, body = self._far(hd, box, timeout) if self.far else self._near(hd, box, timeout)
        if code == 403:
            raise Down("removed")
        try:
            head, blob = unseal(self.key, b"r", body)
        except (ValueError, zlib.error):
            raise Down("another computer answered")
        if head.get("q") != q["q"]:                  # an answer to another question
            raise Down("old answer")
        return head, blob

    def _near(self, hd, box, timeout):
        went = False
        try:
            c = http.client.HTTPConnection(self.at[0], self.at[1], timeout=min(timeout, 2.5))
            try:
                c.connect()
                c.sock.settimeout(timeout)
                went = True
                c.request("POST", "/till", box, hd)
                a = c.getresponse()
                return a.status, a.read()
            finally:
                c.close()
        except (OSError, http.client.HTTPException):
            raise Down("lost" if went else "away")

    def _far(self, hd, box, timeout):
        if len(box) > 7_500_000:
            raise Down("away")
        try:
            a = relay(self.net, {"op": "ask", "hd": hd, "box": base64.b64encode(box).decode()}, max(35, timeout))
        except Down:
            self.far = False
            raise Down("lost")
        if "box" not in a:
            self.far = False
            raise Down("away" if a.get("none") == 1 else "lost")
        return int(a["code"]), base64.b64decode(a["box"])

    def _through(self):
        """The main laptop is not on this Wi-Fi: is it listening at the site? Asked aside, so nothing waits for the internet."""
        if self.far or not self.net or time.time() - self._asked < 5 or self._ask and self._ask.is_alive():
            return

        def look():
            self._asked = time.time()
            try:
                a = relay(self.net, {"op": "here"}, 8)
                if a.get("here"):
                    self.far = True
                if a.get("on") is False:
                    self.state = "removed"
            except Down:
                pass
            self._asked = time.time()
        self._ask = threading.Thread(target=look, daemon=True)
        self._ask.start()

    def _open(self, was=None):
        """A session on the main laptop (a new one after it restarted: everyone signs in again)."""
        with self.ol:
            if self.sid and self.sid != was:
                return self.sid
            h, _ = self._send({"op": "hello"}, 4)
            o, _ = self._send({"op": "open", "c": h.get("c")}, 4)
            if o.get("st") != "ok":
                raise Down("open")
            with self.lk:
                self.n, self.sid = 0, o["sid"]
                self.open = set()
            if not self._sign():
                self.epoch += 1
            return self.sid

    def _sign(self):
        """The main program opened again, or the line is back: whoever was signed in here goes on without typing again."""
        who = self.who
        if not who:
            return False
        if self._say("login", list(who)).get("ok"):
            return True
        self.who = None                              # another password by now
        return False

    def _say(self, m, a):
        with self.lk:
            self.n += 1
            n, sid = self.n, self.sid
            self.open.add(n)
        try:
            for _ in range(10):
                h, _b = self._send({"op": "call", "sid": sid, "n": n, "ack": n, "m": m, "a": a, "u": ""})
                if h.get("st") != "wait":
                    break
        finally:
            self._done(sid, n)
        return h["r"] if h.get("st") == "done" else {}

    def _back(self):
        """What was sold alone is handed over, then the main laptop takes over again."""
        o = self.off
        if not o or not (o.on or o.owes()):
            return True
        if not o.back(self):
            return False
        with o.lk:
            if o.waiting():                          # one more, sold while the others were on their way
                return False
            if o.on:
                if not self.who:                     # signed out meanwhile
                    self._say("logout", [])
                elif not self._sign():
                    self.epoch += 1
                o.on = False
                if o.site:
                    o.site.off = True
        return True

    def _copy(self):
        """The copy of the book, kept fresh: after a change, not more often than the laptops can bear."""
        o, had, seen = self.off, None, set()
        while not self.stopped:
            time.sleep(min(2, self.beat * 2))
            try:
                if self.state != "up" or o.on or not self.v:
                    continue
                age = time.time() - o.got
                now = (self.v, self.k)
                if o.head and (had == now and age < 300 or age < max(10 if self.beat >= 1 else .5, o.cost * 40, 120 if self.far else 0)):
                    continue
                t = time.time()
                h, b = self._send({"op": "copy"}, 60)
                if h.get("st") != "ok":              # the main laptop has an older version
                    time.sleep(5)
                    continue
                import datetime as dt
                skew = (dt.datetime.fromisoformat(h.pop("now")) - dt.datetime.now()).total_seconds()
                h = dict({k: h.get(k) for k in ("mode", "book", "pre", "n", "idx", "v", "full")}, skew=skew if abs(skew) > 5 else 0, at=core.now())
                o.cost = time.time() - t
                if o.take(h, b):
                    had = now
                    self.net = o.net()
                    self._pics(o, seen)
            except Down:
                pass
            except Exception as e:
                print("till copy:", repr(e), flush=True)
                time.sleep(3)

    def _pics(self, o, seen):
        """The photos of the newest pieces on sale, a few at a time, so they also show while alone."""
        db = sqlite3.connect(os.path.join(o.dir, o.head["mode"] + ".db"))
        try:
            rows = db.execute("SELECT photos FROM pieces WHERE status IN ('available','reserved') AND photos LIKE '[\"%' ORDER BY created_at DESC LIMIT 600").fetchall()
        finally:
            db.close()
        n = 0
        for (x,) in rows:
            f = str(json.loads(x)[0])
            if f in seen or n >= 60 or self.state != "up":
                continue
            seen.add(f)
            if not os.path.exists(o.photo(f)):
                n += 1
                h, b = self.get("/media/" + f)
                if h.get("st") == "ok":
                    o.photo(f, b)
                time.sleep(.05)

    # ---- is it there?
    def _heart(self):
        near = time.time()
        while not self.stopped:
            t = time.time()
            if self.far and t - near > 10:               # back on the same Wi-Fi?
                near = t
                c = _card(*self.at) or next(iter(find(lambda c: c.get("id") == self.cfg["main"], wait=.7, ports=self.ports, udp=self.udp, deep=False)), None)
                if c and c.get("id") == self.cfg["main"]:
                    self.at, self.far = (c.get("ip") or self.at[0], c.get("port") or self.at[1]), False
            try:
                h, _ = self._send({"op": "ping", "sid": self._open(), "can": prints.can(False)}, 4)
                if h.get("st") == "gone":
                    self._open(self.sid)
                elif h.get("st") == "ok":
                    if not self._back():
                        time.sleep(.3)
                        continue
                    self.k = h.get("k") or ""
                    if h.get("p") and not self.printing:
                        self.printing = True
                        threading.Thread(target=self._papers, daemon=True, name="till-print").start()
                    self.v, self.fails, self.state = h["v"], 0, "up"
                    if self.cfg.get("ip") != self.at[0] or self.cfg.get("port") != self.at[1]:
                        self.cfg.update(ip=self.at[0], port=self.at[1])
                        _write(second_file(), dict(_read(second_file()), ip=self.at[0], port=self.at[1]))
                    self._wake.wait(self.beat)
                    self._wake.clear()
                    continue
            except Down as e:
                self.fails += 1
                self._through()
                removed = str(e) == "removed" or self.state == "removed"
                if removed:
                    self.state = "removed"
                    if self.off and self.off.ready():    # what it sold before that still reaches the shop; then the copy goes
                        try:
                            if self.off.back(self):
                                self.off.wipe()
                        except Down:
                            pass
                elif self.fails >= 2:
                    self.state = "down"
                    if self.off:
                        self.off.enter(self.who)
                if self.fails >= 2:                  # moved to another address? (removed: another laptop may sit at the old address)
                    try:
                        m = find(lambda c: c.get("id") == self.cfg["main"], wait=.7, ports=self.ports, udp=self.udp, deep=self.fails % 10 == 5)
                        if m and (m[0]["ip"], m[0]["port"]) != self.at:
                            self.at, self.fails = (m[0]["ip"], m[0]["port"]), 0
                            continue
                    except OSError:
                        pass
            except Exception as e:
                print("till heart:", repr(e), flush=True)
            time.sleep(max(.3, 1 - (time.time() - t)))

    def _papers(self):
        """Papers the main laptop has no printer for: they come out of this one's."""
        try:
            while not self.stopped:
                h, b = self._send({"op": "prn", "sid": self.sid}, 30)
                if h.get("st") != "ok":
                    return
                r = prints.put(json.loads(b), prints.log_to(core.BASE_DIR))
                for i in range(5):
                    try:
                        self._send({"op": "prd", "sid": self.sid, "id": h["id"], "res": r}, 8)
                        break
                    except Down:
                        time.sleep(1 + i)
        except Exception as e:
            print("till print:", repr(e), flush=True)
        finally:
            self.printing = False

    def print_here(self, m, a):
        """A print button pressed on this laptop: on its own printer when it has one. None: the main laptop prints it."""
        if (self.off and self.off.on) or not prints.can()[prints.KIND[m]]:
            return None
        r = self.call("get_print", [m, a])
        if not r.get("ok") or not isinstance(r.get("data"), dict):           # the main laptop is one update behind, or the paper can't be drawn: its own words
            return None
        res = prints.put(r["data"], prints.log_to(core.BASE_DIR))
        return None if res in prints.GONE else prints.said(r["data"], res)

    # ---- a button pressed here
    def call(self, m, a):
        t0, keep, u = time.time(), not READS.match(m), uuid.uuid4().hex
        sid = n = None
        sent, off = False, self.off
        while True:
            if off and off.on:
                r = off.call(m, a, u)
                if r is not None and not (sent and r.get("error") == till_off.NEEDS):
                    return r
            try:
                if sid is None:
                    sid = self._open()
                    with self.lk:
                        if sid != self.sid:
                            sid = None
                            continue
                        self.n += 1
                        n = self.n
                        self.open.add(n)
                with self.lk:
                    ack = min(self.open) if self.sid == sid and self.open else n
                h, _ = self._send({"op": "call", "sid": sid, "n": n, "ack": min(ack, n), "m": m, "a": a, "u": u, "age": time.time() - t0})
                st = h.get("st")
                if st == "wait":
                    continue
                if st == "done":
                    self._done(sid, n)
                    self._wake.set()
                    return h["r"]
                if st == "gone":                     # the main program restarted under us
                    self._open(sid)
                    if self.who and m not in ("login", "logout"):      # signed in again by itself: go on
                        if keep:
                            h, _ = self._send({"op": "ask", "u": u})
                        if not keep or h.get("st") == "no" and time.time() - t0 < LATE:
                            sid = None
                            continue
                    if not keep:
                        return {"ok": False, "error": "سجّل الدخول من جديد", "gone": True}
                    h, _ = self._send({"op": "ask", "u": u})
                    if h.get("st") == "done":
                        return h["r"]
                    return {"ok": False, "gone": True, "error": "ما نقدر نتأكد أن العملية انحفظت. راجع آخر العمليات قبل ما تعيدها" if h.get("st") == "unsure"
                            else "ما انحفظت العملية: البرنامج في اللابتوب الرئيسي انفتح من جديد. ادخل وأعدها"}
                return {"ok": False, "error": "خطأ في الاتصال"}
            except Down as e:
                sent = sent or n is not None and str(e) != "away"
                if off and off.ready() and str(e) != "removed" and (self.state != "up" or time.time() - t0 > 5):
                    off.enter(self.who)
                    if off.on and (not sent or not keep or m in till_off.AGAIN):
                        self._done(sid, n)
                        continue                     # answered above, from the copy
                    if off.on and time.time() - t0 > 8:
                        self._done(sid, n)
                        return {"ok": False, "error": CUT + " قبل ما نتأكد أن العملية انحفظت. راجعها بعد ما يرجع الاتصال"}
                if str(e) == "removed" and time.time() - t0 > 3:
                    self._done(sid, n)
                    return {"ok": False, "error": "هذا اللابتوب انفصل من الرئيسي"}
                if not keep and (self.state != "up" or time.time() - t0 > 6):
                    self._done(sid, n)
                    return {"ok": False, "error": CUT}
                if sid is None and time.time() - t0 > LATE:         # never left this laptop
                    return {"ok": False, "error": CUT + ". ما انحفظت العملية"}
                time.sleep(.5)                       # what changes the book waits for a sure answer; the screen says why
        # not reached

    def _done(self, sid, n):
        with self.lk:
            if self.sid == sid:
                self.open.discard(n)

    def get(self, path):
        return self._send({"op": "get", "p": path}, 15)


class _NoBook:
    """The second laptop has no book. The updater asks it for the server's address: none, so the shop's own site."""
    mode, base_dir = "second", ""

    def setting(self, k, d=None):
        return d


class SecondApp:
    def __init__(self):
        self.lock, self.window, self.store = threading.RLock(), None, _NoBook()
        self.store.base_dir = core.BASE_DIR
        self.last_activity = time.time()
        self._upd = None


class SecondApi:
    """What the second laptop's window can call. `tl_call` runs anything on the main laptop; the rest belongs to this laptop itself:
    its window, its QR readers, its microphone, WhatsApp, its own copy of a statement, day or night look."""
    _LOCAL = ("win", "open_url", "readers_wait", "update_now", "voice_start", "voice_poll", "voice_stop", "voice_cancel", "sheet_save", "print_silent",
             "devices_events", "ui_prefs", "ui_pref_set", "till_unlink", "invoice_folder", "devices_install")

    def __init__(self, app, link):
        from app import Api
        self._app, self._l = app, link
        self._a = Api(app)
        self._a._uid = "second"
        self._voice = {}

    def tl_state(self):
        l, o = self._l, self._l.off
        d = {"st": l.state, "v": l.v, "e": l.epoch, "main": l.cfg.get("main_name") or ""}
        if o:
            d.update(n=o.count(), sent=o.sent, far=l.far and l.state == "up" and not o.on)
            if o.on and l.state != "removed":
                d.update(st="off", v="off%d" % o.v, at=str(o.head.get("at") or "")[:10])
        return {"ok": True, "data": d}

    def tl_call(self, m, a=None):
        self._app.last_activity = time.time()
        r = self._l.print_here(m, list(a or [])) if m in prints.KIND else None
        r = r or self._l.call(str(m), list(a or []))
        if m == "login" and r.get("ok"):
            self._l.who = tuple(a[:2])
        elif m == "logout":
            self._l.who = None
        elif m == "update_my_account" and r.get("ok") and self._l.who:      # his own new name or password: signed in with it from now on
            d = (a or [{}])[0]
            self._l.who = (d.get("username") or self._l.who[0], d.get("new_password") or self._l.who[1])
        return r

    def till_unlink(self):
        """Back to a computer of its own (the trial). The main laptop keeps everything."""
        if self._l.off:
            if self._l.off.owes():
                return {"ok": False, "error": "فيه شغل انعمل هنا وما وصل للابتوب الرئيسي (%d فاتورة). وصّله بالرئيسي أول، وبعدها فك الربط" % self._l.off.count()}
            self._l.off.wipe()
        self._l.stopped = True
        try:
            os.replace(second_file(), second_file() + ".old")
            os.remove(second_file() + ".old")
        except OSError:
            pass
        threading.Timer(1.5, restart).start()
        return {"ok": True, "data": True}

    # ---- this laptop's own
    def win(self, action):
        return self._a.win(action)

    def readers_wait(self, sec=6):
        return self._a.readers_wait(sec)

    def update_now(self):
        return self._a.update_now()

    def print_silent(self, paper="a4", height_mm=0, width_mm=0, printer=""):
        return self._a.print_silent(paper, height_mm, width_mm, "")

    def devices_events(self):
        return {"ok": True, "data": []}

    def devices_install(self):
        return self._a.devices_install()             # the driver goes where the button was pressed

    def invoice_folder(self):
        return {"ok": False, "error": "مجلد الفواتير في اللابتوب الرئيسي"}

    def open_url(self, url):
        if not str(url).startswith(("https://wa.me/", "https://api.whatsapp.com/")):
            return {"ok": False, "error": "رابط غير مسموح"}
        import webbrowser
        webbrowser.open(url)
        return {"ok": True, "data": True}

    def ui_prefs(self):
        r = self._l.call("ui_prefs", [])
        if r.get("ok"):
            r["data"] = dict(r["data"], theme=_read(second_file()).get("theme") or "light")
        return r

    def ui_pref_set(self, key, value):
        if key != "theme":
            return self._l.call("ui_pref_set", [key, value])
        d = _read(second_file())
        if d.get("key"):
            d["theme"] = str(value)[:10]
            _write(second_file(), d)
        return {"ok": True, "data": value}

    def sheet_save(self, kind, o=None, what="pdf"):
        r = self._l.call("sheet_file", [kind, o, what])
        if not r.get("ok"):
            return r
        d = r["data"]
        folder = os.path.join(os.path.expanduser("~"), "Documents", "فواتير جمال المشرقي", "الكشوفات والتقارير")
        try:
            os.makedirs(folder, exist_ok=True)
            base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", d["name"]).strip(" .")[:90] or "كشف"
            for i in range(1, 30):
                p = os.path.join(folder, base + ("" if i == 1 else " (%d)" % i) + "." + ("xlsx" if d["ext"] == "xlsx" else "pdf"))
                try:
                    with open(p, "wb") as fh:
                        fh.write(base64.b64decode(d["b64"]))
                    break
                except PermissionError:
                    continue
            else:
                raise OSError("الملف مفتوح في برنامج ثاني")
            if sys.platform == "win32":
                try:
                    os.startfile(p)                  # noqa: lint-ok (Windows only)
                except OSError:
                    pass
            return {"ok": True, "data": {"path": p, "file": os.path.basename(p)}}
        except OSError as e:
            return {"ok": False, "error": "ما قدرت أحفظ الملف: " + str(e)}

    def voice_start(self, live=True, kind="name"):
        r = self._l.call("voice_link", [])
        if not r.get("ok"):
            return r
        self._voice = r["data"]
        import mic
        try:
            mic.start(self._voice["url"], self._voice["key"], live=bool(live), kind=kind if kind in ("name", "ask", "piece") else "name")
        except Exception as e:
            return {"ok": False, "error": "ما قدرت أفتح الميكروفون: %s" % e}
        return {"ok": True, "data": True}

    def voice_poll(self):
        return self._a.voice_poll()

    def voice_stop(self):
        import mic
        try:
            cur, c = mic.current(), self._voice
            kind = getattr(cur, "kind", "name") if cur else "name"
            return {"ok": True, "data": mic.finish(lambda wav: mic.transcribe(c.get("url", ""), c.get("key", ""), wav, kind))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def voice_cancel(self):
        return self._a.voice_cancel()


def second_server(link, port=0):
    """The second laptop's window opens this small server on itself: the main one's screens, photos and logos pass through it."""
    from web import CSP
    page = os.path.join(BASE, "ui", "second.html")

    class H(http.server.BaseHTTPRequestHandler):
        timeout = 60
        server_version, sys_version = "GM", ""

        def log_message(self, *a):
            pass

        def _out(self, code, body, ct="text/plain", cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if (self.headers.get("Host") or "").split(":")[0] != "127.0.0.1":
                return self._out(404, b"")
            if path == "/":
                with open(page, "rb") as f:
                    return self._out(200, f.read(), "text/html; charset=utf-8")
            m = re.fullmatch(r"/assets/((?:fonts/)?[A-Za-z0-9_.-]+\.(png|woff2|jpg|webp))", path)
            own = os.path.join(BASE, "assets", m.group(1)) if m else ""
            if own and os.path.isfile(own):
                from web import CTYPES
                with open(own, "rb") as f:
                    return self._out(200, f.read(), CTYPES[m.group(2)], "public, max-age=86400")
            off, pic = link.off, re.fullmatch(r"/media/([A-Za-z0-9_-]+\.(jpg|jpeg|png|webp))", path)
            if off and pic and off.ready() and os.path.isfile(off.photo(pic.group(1))):
                from web import CTYPES
                with open(off.photo(pic.group(1)), "rb") as f:
                    return self._out(200, f.read(), CTYPES[pic.group(2)], "public, max-age=600")
            try:
                if off and off.on:                   # alone: this laptop's own screens
                    if path.startswith("/pos"):
                        js = path == "/pos/book.js"
                        with open(os.path.join(BASE, "ui", "book.js" if js else "index.html"), "rb") as f:
                            h, blob = {"st": "ok", "ct": "text/javascript; charset=utf-8" if js else "text/html; charset=utf-8"}, f.read()
                    else:
                        h, blob = {"st": "none"}, b""
                else:
                    h, blob = link.get("/pos/index.html" if path in ("/pos", "/pos/") else path)
                    if off and pic and off.ready() and h.get("st") == "ok":
                        off.photo(pic.group(1), blob)
            except Down:
                if path == "/pos/book.js":
                    return self._out(502, b"")
                if path.startswith("/pos"):          # not there now: the waiting page, which comes back by itself
                    with open(page, "rb") as f:
                        return self._out(200, f.read(), "text/html; charset=utf-8")
                return self._out(502, b"")
            if h.get("st") != "ok":
                return self._out(404, b"")
            if path == "/pos/book.js":
                return self._out(200, blob, h["ct"])
            if path.startswith("/pos"):
                blob = blob.replace(b"<head>", b"<head><script>window.TILL2=" + json.dumps({"local": SecondApi._LOCAL}).encode() + b"</script>", 1)
                return self._out(200, blob, h["ct"])
            return self._out(200, blob, h["ct"], "public, max-age=600")

    class S(http.server.ThreadingHTTPServer):
        daemon_threads, request_queue_size = True, 64
    for p in ([port] if port else list(range(8181, 8200)) + [0]):
        try:
            srv = S(("127.0.0.1", p), H)
            break
        except OSError:
            continue
    threading.Thread(target=srv.serve_forever, daemon=True, name="till-screen").start()
    return srv


def second_main():
    """The program on a second laptop: the same window, with the main laptop behind it."""
    import webview
    from app import WIN_TITLE, window_do
    app = SecondApp()
    link = Link()
    link.off = till_off.Off(core.BASE_DIR)
    link.start()
    srv = second_server(link)
    api = SecondApi(app, link)
    try:
        import pos_update
        app._upd = pos_update.Updater(app).start()
    except Exception as e:
        print("updater:", e, flush=True)
    app.window = webview.create_window(WIN_TITLE, "http://127.0.0.1:%d/" % srv.server_address[1], js_api=api, width=1360, height=860, min_size=(1100, 700),
                                       background_color="#f6ead0", frameless=True, easy_drag=False)

    def full():
        try:
            window_do(app, "maxon")
        except Exception:
            pass
    try:
        app.window.events.shown += full
    except Exception:
        pass
    webview.start(debug=False)
