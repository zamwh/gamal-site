"""Toolkit for the tests the technician writes for a new feature (tests/feat_*_test.py).
A demo shop with pieces, prices, the Telegram bot and the site data, in a temporary folder; nothing real is touched.

    from feat_kit import kit, check, done
    k = kit()
    t, buttons = k.press("c:top")          # press a Telegram control button as the owner -> (text, set of callback codes)
    k.view("D000002", 3)                   # 3 different visitors opened this piece on the site
    site = k.site()                        # what /api/site sends to the website (dict)
    k.admin("/api/admin/settings", {"x": 1})   # the owner saves in the admin panel; without data it reads
    val = k.page("#p-D000001", "document.querySelectorAll('.rail').length")   # run JS on the real page (None when no browser here)
    check("1 ...", condition, info)
    done()
"""
import json, os, shutil, socket, subprocess, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core, telegram_bot, web
from agent import SalesAgent
from analytics import Analytics
from phone import Phone
try:
    from playwright.sync_api import sync_playwright as _sync_playwright
except Exception:
    _sync_playwright = None

_res = []


def check(name, ok, info=""):
    _res.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info)[:300])


def done():
    print("%d/%d" % (sum(_res), len(_res)))
    sys.exit(0 if _res and all(_res) else 1)


class _Kit:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="feat-")
        s = self.store = core.Store("demo", self.dir)
        self.owner = s.login("owner", "123456")["id"]
        app = self.app = type("App", (), {})()
        app.lock = threading.RLock(); app.store = s; app.public_url = "https://x.example"
        app.analytics = Analytics(os.path.join(self.dir, "an.db"))
        app.agent = SalesAgent(s, app.lock, app.analytics)
        app.voice = type("V", (), {"_spent_voice_today": lambda self: 0.0})()
        app.phone = Phone(app)
        app.staff = type("Staff", (), {"ask": lambda self, who, text: "(رد المساعد العادي)"})()
        s.set_prices(self.owner, 60000, 58000)
        app.server = self.server = web.Server(app, port=0, host="127.0.0.1")
        self.bot = telegram_bot.Bot(app); self.bot.username = "AlmshrqiGoldBot"
        app.bot = self.bot
        self.sent = []
        self.bot.call = lambda token, method, data=None, timeout=35: self.sent.append((method, data or {})) or {"ok": True, "result": {}}
        self.bot.upload = lambda token, method, fields, files: {"ok": True}
        self.bot.notify = lambda t: self.sent.append(("notify", {"text": t}))
        s.set_setting("telegram", {"token": "T", "enabled": True, "staff": {"111": "صاحب المحل"}, "link_code": "123456"})
        self._n = 0

    def pieces(self):
        with self.app.lock:
            return [dict(p) for p in self.store.list_pieces()]

    def press(self, data):
        """The owner presses an inline button. Returns (text of the last message, set of the callback codes under it)."""
        self._n += 1
        self.bot.handle("T", {"update_id": self._n, "callback_query": {"id": "q", "from": {"id": 111}, "data": data,
                                                                         "message": {"chat": {"id": 111}, "message_id": 9}}})
        time.sleep(0.2)
        m = [x for mt, x in self.sent if mt in ("sendMessage", "editMessageText")]
        if not m:
            return "", set()
        last = m[-1]
        codes = {b.get("callback_data") for r in (last.get("reply_markup") or {}).get("inline_keyboard", []) for b in r}
        return last.get("text") or "", codes

    def say(self, text):
        """The owner types a message to the bot. Returns the text of the last reply."""
        self._n += 1
        self.bot.handle("T", {"update_id": self._n, "message": {"chat": {"id": 111, "type": "private"}, "from": {"id": 111}, "text": text}})
        time.sleep(0.2)
        m = [x for mt, x in self.sent if mt in ("sendMessage", "editMessageText")]
        return (m[-1].get("text") or "") if m else ""

    def view(self, code, people=1):
        """`people` different visitors open the piece on the site."""
        for i in range(people):
            self._n += 1
            sess = "fk%06d%03d" % (self._n, i)
            self.app.analytics.ingest({"s": sess, "v": "vis" + sess, "n": 1, "d": "m", "e": [{"id": "e" + sess, "t": "piece_view", "p": "p", "c": code}]})
        self.app.analytics._pi = (0, {})

    def pos(self, js, setup=None, user="owner", pw="123456", shift=True):
        """Open the shop program's screen (ui/index.html) logged in as `user`, run the JS expression `js` (it may be
        "(async()=>{ ... return x })()"), return its value. `setup(store, owner_id)` prepares the demo shop first
        (prices, pieces...). Returns None when this machine has no browser. Fails if the screen shows a script error."""
        if _sync_playwright is None:
            return None
        import asyncio
        from pos_harness import make_app, open_ui
        from playwright.async_api import async_playwright

        async def go():
            app, api = make_app(shift=shift)
            if setup:
                setup(app.store, app.store.login("owner", "123456")["id"])
            async with async_playwright() as p:
                try:
                    b, pg, errs = await open_ui(p, api, user, pw)
                except Exception:
                    return None
                val = await pg.evaluate(js)
                await pg.wait_for_timeout(300)
                await b.close()
                if errs:
                    raise AssertionError("أخطاء في شاشة برنامج المحل: " + "; ".join(errs[:3]))
                return val
        return asyncio.run(go())

    def admin(self, path, data=None):
        """The owner uses the admin panel's server side: admin("/api/admin/settings") reads, with data it saves. Returns the answer (dict)."""
        import admin
        u = dict(self.store.one("SELECT * FROM users WHERE id=?", (self.owner,)))
        return admin.post(self.app, u, path, data) if data is not None else admin.get(self.app, u, path, {})

    def site(self):
        with self.app.lock:
            return self.server.site_payload()

    def page(self, hash_, js, wait_ms=1500, views=None):
        """Open the real website on a demo server, go to `hash_`, return the value of the JS expression `js`.
        views={"D000002": 3} first makes 3 different visitors open that piece on that demo site.
        Returns None when this machine has no browser (then check the Python side only)."""
        if _sync_playwright is None:
            return None
        chrome = next((p for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if os.path.exists(p)), None)
        sk = socket.socket(); sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]; sk.close()
        data = tempfile.mkdtemp(prefix="featweb-")
        srv = subprocess.Popen([sys.executable, "server.py", "--mode", "demo", "--port", str(port), "--host", "127.0.0.1", "--data", data,
                                "--admin-password", "Test-12345"], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            import urllib.request
            for _ in range(60):
                try:
                    urllib.request.urlopen("http://127.0.0.1:%d/robots.txt" % port, timeout=2); break
                except Exception:
                    time.sleep(0.5)
            for code, n in (views or {}).items():
                for i in range(n):
                    sess = "pv%s%04d" % (code, i)
                    body = json.dumps({"s": sess, "v": "v" + sess, "n": 1, "d": "m", "e": [{"id": "e" + sess, "t": "piece_view", "p": "p", "c": code}]}).encode()
                    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/api/ev" % port, body, {"Content-Type": "application/json"}))
            with _sync_playwright() as p:
                b = p.chromium.launch(**({"executable_path": chrome} if chrome else {}))
                pg = b.new_page(viewport={"width": 390, "height": 800})
                errs = []
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.goto("http://127.0.0.1:%d/" % port); pg.wait_for_timeout(2000)
                if hash_:
                    pg.evaluate("location.hash=%s" % json.dumps(hash_.lstrip("#"))); pg.wait_for_timeout(wait_ms)
                val = pg.evaluate(js)
                b.close()
                if errs:
                    raise AssertionError("أخطاء في صفحة الموقع: " + "; ".join(errs[:3]))
                return val
        finally:
            srv.terminate()
            shutil.rmtree(data, ignore_errors=True)


def kit():
    return _Kit()
