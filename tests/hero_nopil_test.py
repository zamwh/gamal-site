"""A server with no Pillow (the shop's real one): the hero film still works, and hero photos are kept as they came."""
import io, os, subprocess, sys, tempfile, threading, time, urllib.request
sys.modules["PIL"] = None            # importing PIL now raises ImportError, like on that server
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, telegram_bot, web, media
from analytics import Analytics
from agent import SalesAgent

res = []
def check(name, ok, info=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else info)

d = tempfile.mkdtemp(); s = core.Store("demo", d)
owner = s.login("owner", "123456")["id"]
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = "https://x"
app.analytics = Analytics(os.path.join(d, "an.db")); app.agent = SalesAgent(s, app.lock, app.analytics)
bot = telegram_bot.Bot(app); bot.username = "B"
s.set_setting("telegram", {"token": "T", "enabled": True, "staff": {"111": "x"}, "link_code": "123456"})
sent = []
bot.send = lambda token, chat, text, buttons=None, markup=None: sent.append(text)
bot._edit = lambda token, chat, mid, text, markup=None: sent.append(text)
src = os.path.join(d, "c.mp4")
subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", src], capture_output=True, check=True)
jpg = b"\xff\xd8\xff\xe0" + b"0" * 500
cur = {"raw": open(src, "rb").read()}
class R:
    def read(self): return cur["raw"]
urllib.request.urlopen = lambda *a, **k: R()
bot.call = lambda token, method, data=None, timeout=35: {"ok": True, "result": {"file_path": "f"}}
cbq = lambda data: {"update_id": 2, "callback_query": {"id": "q", "from": {"id": 111}, "data": data, "message": {"chat": {"id": 111}, "message_id": 9}}}
msgd = lambda **kw: {"update_id": 3, "message": dict({"chat": {"id": 111}, "from": {"id": 111}}, **kw)}
def wait():
    for _ in range(300):
        if not [t for t in threading.enumerate() if t is not threading.main_thread() and t.daemon and 'hero' in repr(getattr(t, '_target', ''))]: break
        time.sleep(0.1)

try:
    import PIL
    check("0 Pillow is really unavailable in this run", False)
except ImportError:
    check("0 Pillow is really unavailable in this run", True)
bot.handle("T", cbq("c:hv")); bot.handle("T", msgd(document={"file_id": "D", "mime_type": "video/mp4", "file_size": 5000})); wait()
hv = s.setting("hero_video") or {}
check("1 the film is saved without Pillow", hv.get("file", "").endswith(".mp4") and os.path.exists(os.path.join(web.media_dir(s), hv["file"])), (hv, sent[-3:]))
check("2 the bot said it received the file at once", any("وصلني الملف" in t for t in sent), sent)
cur["raw"] = jpg
bot.handle("T", cbq("c:h1")); bot.handle("T", msgd(photo=[{"file_id": "P", "file_size": len(jpg)}]))
h = s.setting("hero") or []
check("3 a hero photo is kept as it came when Pillow is missing", h and h[0].endswith(".jpg") and open(os.path.join(web.media_dir(s), h[0]), "rb").read() == jpg, (h, sent[-1]))
cur["raw"] = b"not an image"
bot.handle("T", cbq("c:h2")); bot.handle("T", msgd(photo=[{"file_id": "P", "file_size": 12}]))
check("4 a file that is not an image is refused kindly", "JPG" in sent[-1] and not (s.setting("hero") or ["", ""])[1], sent[-1])
print("%d/%d" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
