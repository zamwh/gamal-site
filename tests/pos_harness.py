"""Runs the staff program's screen (ui/index.html) in real Chrome with the Python Api behind it, as pywebview does in the real program."""
import asyncio, json, os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core
from app import App, Api
from agent import SalesAgent

CALLS = []      # every call the screen made to the program: (method, args)
STUB = """window.pywebview = {api: new Proxy({}, {get: (_, m) => (...a) => window.__py(m, JSON.stringify(a)).then(JSON.parse)})};"""

def make_app(shift=True):
    d = tempfile.mkdtemp(); core.BASE_DIR = d
    app = App.__new__(App)
    app.lock = threading.RLock(); app.server = None; app._sync = object(); app.base_logo = ""
    app.store = core.Store("demo", d); app.analytics = None
    app.agent = SalesAgent(app.store, app.lock, None)
    if shift:
        open_shift(app)
    return app, Api(app)

def open_shift(app):
    """Dec 2026: selling needs the branch's shift open; most screen tests start with it open."""
    import ops
    owner = app.store.one("SELECT id FROM users WHERE username='owner'")["id"]
    if not ops.current_shift(app.store, owner):
        ops.open_shift(app.store, owner, 0)


async def open_ui(p, api, user="owner", pw="123456", viewport=(1366, 768)):
    b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
    pg = await b.new_page(viewport={"width": viewport[0], "height": viewport[1]})
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda dlg: asyncio.ensure_future(dlg.accept("")))
    async def py(m, args):
        fn = getattr(api, m, None)
        CALLS.append((m, json.loads(args)))
        if fn is None: return json.dumps({"ok": False, "error": "no method " + m})
        return json.dumps(fn(*json.loads(args)), ensure_ascii=False, default=str)
    await pg.expose_function("__py", py)
    await pg.add_init_script(STUB)
    await pg.goto("file://" + os.path.join(ROOT, "ui", "index.html"))
    await pg.wait_for_timeout(300)
    await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(500)
    await pg.fill("#lu", user); await pg.fill("#lp", pw); await pg.press("#lp", "Enter"); await pg.wait_for_timeout(1500)
    return b, pg, errs
