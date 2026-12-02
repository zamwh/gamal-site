"""Hero film + new-arrival photo from Telegram: the staff sends a video, it is shrunk for the site keeping its frame rate and
picture (no audio), a poster is made, the piece it opens is chosen; the site serves it with byte ranges (iPhone needs them)."""
import io, json, os, subprocess, sys, tempfile, threading, urllib.request, urllib.error
_real_urlopen = urllib.request.urlopen
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, control, telegram_bot, web
from analytics import Analytics
from agent import SalesAgent

res = []
def check(name, ok, info=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else info)

d = tempfile.mkdtemp(); s = core.Store("demo", d)
owner = s.login("owner", "123456")["id"]
s.set_prices(owner, 60000, 58000)
br = s.q("SELECT id FROM branches LIMIT 1")[0]["id"]
pc = s.add_piece(owner, "عقد", 21, 12.5, "gram", 1000, br, title="طقم مجدول", media={"orig": "x.jpg"})
code = pc["code"]
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s; app.public_url = "https://x.example"
app.analytics = Analytics(os.path.join(d, "an.db")); app.agent = SalesAgent(s, app.lock, app.analytics)
bot = telegram_bot.Bot(app); bot.username = "B"
calls = []
s.set_setting("telegram", {"token": "T", "enabled": True, "staff": {"111": "صاحب المحل"}, "link_code": "123456"})
cbq = lambda who, data: {"update_id": 2, "callback_query": {"id": "q", "from": {"id": who}, "data": data, "message": {"chat": {"id": who}, "message_id": 9}}}
msgd = lambda **kw: {"update_id": 3, "message": dict({"chat": {"id": 111}, "from": {"id": 111}}, **kw)}
texts = lambda: [x.get("text", "") for m, x in calls if m in ("sendMessage", "editMessageText")]
cbs = lambda m: {b["callback_data"] for r in (m.get("reply_markup") or {}).get("inline_keyboard", []) for b in r}
last = lambda: [x for m, x in calls if m in ("sendMessage", "editMessageText")][-1]

# a real 8-second, 24fps, portrait clip with an audio track (like the film from Flow)
src = os.path.join(d, "clip.mp4")
subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24:duration=3", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src], capture_output=True, check=True)
raw = open(src, "rb").read()
class R:
    def read(self): return raw
urllib.request.urlopen = lambda *a, **k: R()
state = {"size": len(raw)}
def call(token, method, data=None, timeout=35):
    calls.append((method, data or {}))
    if method == "getFile":
        if state.get("big"):
            raise RuntimeError("Bad Request: file is too big")
        return {"ok": True, "result": {"file_path": "v.mp4"}}
    return {"ok": True, "result": {}}
bot.call = call
import time as _t
_h = bot.handle
def handle(token, u):
    _h(token, u)
    for _ in range(300):
        if not [t for t in threading.enumerate() if t is not threading.main_thread() and t.name.startswith('Thread-') and t.daemon and t.is_alive() and 'hero' in repr(getattr(t, '_target', ''))]: break
        _t.sleep(0.1)
bot.handle = handle
bot.send = lambda token, chat, text, markup=None, **k: calls.append(("sendMessage", {"text": text, "reply_markup": markup})) or {}
bot._edit = lambda token, chat, mid, text, markup=None: calls.append(("editMessageText", {"text": text, "reply_markup": markup})) or {}

bot.handle("T", cbq(111, "c:hero"))
check("1 the hero menu has the film and the new-arrival buttons", {"c:hv", "c:ha", "c:h1", "c:h0"} <= cbs(last()), last())
bot.handle("T", msgd(video={"file_id": "V", "file_size": 999}))
check("2 a video sent with no button pressed is answered, not ignored", "فيديو الواجهة" in texts()[-1], texts()[-1])
bot.handle("T", cbq(111, "c:hv"))
bot.handle("T", msgd(photo=[{"file_id": "P"}]))
check("3 a photo while waiting for the film is refused kindly", "أرسل فيديو" in texts()[-1], texts()[-1])
state["big"] = True
bot.handle("T", msgd(video={"file_id": "V", "file_size": 30 * 1048576}))
check("4 a video over 20 MB gets a plain reason, not silence", "20 ميجا" in texts()[-1], texts()[-1])
state["big"] = False
bot.handle("T", msgd(video={"file_id": "V", "file_size": len(raw)}))
hv = s.setting("hero_video") or {}
mdir = web.media_dir(s)
vpath = os.path.join(mdir, hv.get("file", "x"))
check("5 the film is saved as a shrunk mp4 with a poster", hv.get("file", "").endswith(".mp4") and os.path.exists(vpath) and hv.get("poster") and os.path.exists(os.path.join(mdir, hv["poster"])), hv)
pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", vpath], capture_output=True, text=True).stdout)
streams = pr["streams"]
v = [x for x in streams if x["codec_type"] == "video"][0]
check("6 no audio, same 24 fps, same picture size, h264", not [x for x in streams if x["codec_type"] == "audio"] and v["r_frame_rate"] == "24/1"
      and (v["width"], v["height"]) == (720, 1280) and v["codec_name"] == "h264", (v["r_frame_rate"], v["width"], v["height"], v["codec_name"]))
check("7 it asks which piece the film opens", "رمز القطعة" in texts()[-1] and 111 in bot.link_wait, texts()[-1])
bot.handle("T", {"update_id": 4, "message": {"chat": {"id": 111}, "from": {"id": 111}, "text": "D999999"}})
check("8 a piece that does not exist is refused, and it keeps asking", "ما لقيت" in texts()[-1] and 111 in bot.link_wait, texts()[-1])
bot.handle("T", {"update_id": 5, "message": {"chat": {"id": 111}, "from": {"id": 111}, "text": code.lower()}})
check("9 the real piece code links the film to it", (s.setting("hero_video") or {}).get("code") == code and 111 not in bot.link_wait, s.setting("hero_video"))

srv = web.Server.__new__(web.Server); srv.app = app
pay = srv.site_payload()
check("10 the website payload carries the film, its poster and its piece",
      pay["heroVideo"] and pay["heroVideo"]["src"] == "/media/" + hv["file"] and pay["heroVideo"]["poster"] and pay["heroVideo"]["code"] == code, pay.get("heroVideo"))

# a caption with the code links it at once
bot.handle("T", cbq(111, "c:hv"))
bot.handle("T", msgd(document={"file_id": "D", "mime_type": "video/mp4", "file_size": len(raw)}, caption="للأسبوع " + code))
check("11 a video sent as a file with the code in its caption links at once", (s.setting("hero_video") or {}).get("code") == code and 111 not in bot.link_wait, s.setting("hero_video"))
files = [n for n in os.listdir(mdir) if n.startswith("hv_")]
check("12 the replaced film's files are cleaned (one film + its poster left)", len(files) == 2, files)

# the new-arrival photo
from PIL import Image
buf = io.BytesIO(); Image.new("RGB", (2400, 3000), (150, 110, 30)).save(buf, "JPEG"); jraw = buf.getvalue()
class RJ:
    def read(self): return jraw
urllib.request.urlopen = lambda *a, **k: RJ()
bot.handle("T", cbq(111, "c:ha"))
bot.handle("T", msgd(photo=[{"file_id": "P", "file_size": len(jraw)}]))
ar = s.setting("arrival") or {}
im = Image.open(os.path.join(mdir, ar["file"])) if ar.get("file") else None
check("13 the new-arrival photo is saved at high quality (2000 px edge) and asks for its piece", ar.get("file", "").startswith("ar_") and im and max(im.size) == 2000 and "رمز القطعة" in texts()[-1], (ar, im and im.size))
bot.handle("T", {"update_id": 6, "message": {"chat": {"id": 111}, "from": {"id": 111}, "text": "0"}})
check("14 zero means no piece", (s.setting("arrival") or {}).get("code") == "" and srv.site_payload()["arrival"]["photo"].startswith("/media/ar_"))

# the server: byte ranges
urllib.request.urlopen = _real_urlopen
hv = s.setting("hero_video"); vpath = os.path.join(mdir, hv["file"])
srv2 = web.Server(app, port=0, host="127.0.0.1"); srv2.start()
port = srv2.httpd.server_address[1]
def get(rng=None):
    rq = urllib.request.Request("http://127.0.0.1:%d/media/%s" % (port, hv["file"]), headers={"Range": rng} if rng else {})
    try:
        with urllib.request.urlopen(rq) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b""
size = os.path.getsize(vpath)
st, h, b = get()
check("15 the whole film is served as video/mp4 and says it accepts ranges", st == 200 and h["Content-Type"] == "video/mp4" and h.get("Accept-Ranges") == "bytes" and len(b) == size, (st, h))
st, h, b = get("bytes=0-99")
check("16 a range request gets 206 with the right slice", st == 206 and len(b) == 100 and h["Content-Range"] == "bytes 0-99/%d" % size and b == open(vpath, "rb").read()[:100], (st, h))
st, h, b = get("bytes=%d-" % (size - 50))
check("17 an open-ended range reaches the end", st == 206 and len(b) == 50, (st, len(b)))
st, h, b = get("bytes=-30")
check("18 a suffix range gets the last bytes", st == 206 and len(b) == 30, (st, len(b)))
st, h, b = get("bytes=%d-" % (size + 10))
check("19 a range past the end is refused with 416", st == 416, st)
srv2.stop()

# removing the film brings the photos back
control.clear_hero_video(app)
check("20 removing the film clears it and its files", not s.setting("hero_video") and not [n for n in os.listdir(mdir) if n.startswith("hv_")] and srv.site_payload()["heroVideo"] is None)
print("%d/%d" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
