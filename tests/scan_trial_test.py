"""The trial of counting with a phone's camera (site/scan, /cashier/scan): real Chrome, a made-up camera that passes over real labels one by one, comes back to some."""
import asyncio, os, random, sys, tempfile, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import cv2, numpy as np, qrcode
from pos_harness import make_app
from till_ui_help import free
from web import Server
from playwright.async_api import async_playwright
OK = N = 0
def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond); print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:600],)), flush=True)
site, _ = make_app(False); site.server = Server(site, free(), "127.0.0.1"); site.server.start(); URL = "http://127.0.0.1:%d" % site.server.port
def head(p):
    r = urllib.request.urlopen(URL + p); return r.headers, r.read()
h, b = head("/cashier/scan"); check("1 the page may open the camera, the shop's site may not", "camera=(self)" in h["Permissions-Policy"] and "camera=()" in head("/admin")[0]["Permissions-Policy"])
check("2 not for search engines, and it asks the shop's data nothing", "noindex" in h["X-Robots-Tag"] and b"/api/" not in b)
class NoGo(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None
try: urllib.request.build_opener(NoGo).open(urllib.request.Request(URL + "/cashier/scan", headers={"Cf-Connecting-Ip": "1.2.3.4"})); loc = ""
except urllib.error.HTTPError as e: loc = e.headers.get("Location")
check("2b from outside the trial is over: its address goes to the sellers' page", loc == "/cashier", loc)
h, b = head("/cashier/scan/reader.wasm"); check("3 the reader is served from the shop's own address", h["Content-Type"] == "application/wasm" and b[:4] == b"\0asm")
import pos_release
check("4 and is not sent to the shop's laptops", "x.wasm".endswith(pos_release.SKIP_EXT))

random.seed(5); W, H, F = 1280, 720, 20
def qr(c, px):
    q = qrcode.QRCode(border=3, error_correction=qrcode.constants.ERROR_CORRECT_L); q.add_data("https://almshrqigold.com/p/" + c); q.make(); m = np.array(q.make_image().convert("L"))
    return cv2.resize(m, (px, px), interpolation=cv2.INTER_AREA)
CODES = ["A%06d" % random.randrange(10 ** 6) for _ in range(12)]; PATH = CODES + [CODES[3], CODES[7]]
def film(px, blur, noise, name):
    out = cv2.VideoWriter(name, cv2.VideoWriter_fourcc(*"MJPG"), F, (W, H)); rng = np.random.default_rng(1)
    bg = cv2.GaussianBlur(rng.integers(60, 190, (H, W), np.uint8), (0, 0), 9)
    for c in [None] + PATH + [None] * 3:
        lab = qr(c, px) if c else None; a = random.uniform(-25, 25)
        for k in range(22):                                   # each label crosses the picture in about a second, turned a little, tilted
            im = bg.copy()
            if c:
                x = W / 2 + (k - 11) * 14; y = H / 2 + (k - 11) * 5; s = px / 2; r = np.deg2rad(a); d = np.float32([[-s, -s], [s, -s], [s, s * .86], [-s, s * .92]])
                p = np.float32([[x + u * np.cos(r) - v * np.sin(r), y + u * np.sin(r) + v * np.cos(r)] for u, v in d]); M = cv2.getPerspectiveTransform(np.float32([[0, 0], [px, 0], [px, px], [0, px]]), p)
                w = cv2.warpPerspective(lab, M, (W, H)); m = cv2.warpPerspective(np.full_like(lab, 255), M, (W, H)); im = np.where(m > 127, w, im)
            im = cv2.GaussianBlur(im, (0, 0), blur); im = np.clip(im * .8 + 20 + rng.normal(0, noise, im.shape), 0, 255).astype(np.uint8)
            out.write(cv2.cvtColor(im, cv2.COLOR_GRAY2BGR))
    out.release()
async def run(p, mj, tag):
    b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + mj])
    c = await b.new_context(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True, permissions=["camera"]); g = await c.new_page(); err = []; g.on("pageerror", lambda e: err.append(str(e))); out = []
    g.on("request", lambda r: out.append(r.url) if not r.url.startswith((URL, "data:", "blob:")) else None); con = []; g.on("console", lambda m: con.append(m.text) if m.type in ("error", "warning") else None)
    g.on("response", lambda r: con.append(r.url) if r.status >= 400 else None)
    await g.add_init_script("window.__v=[];navigator.vibrate=function(x){__v.push(JSON.stringify(x));return true}")
    await g.goto(URL + "/cashier/scan"); S = os.environ.get("SHOTS")
    if S: await g.screenshot(path=S + "/scan_home.png")
    await g.click("#go"); await g.wait_for_selector("#cam:not([hidden])", timeout=20000)
    for i in range(300):
        await g.wait_for_timeout(100)
        if S and i % 3 == 0:
            k = await g.get_attribute("#cam", "class")
            if k and not os.path.exists(S + "/scan_%s.png" % k): await g.screenshot(path=S + "/scan_%s.png" % k)
        if i > 190 or int(await g.inner_text("#cnt")) == 12 and await g.evaluate("DUPS") >= 2: break
    n, d, v = int(await g.inner_text("#cnt")), await g.evaluate("DUPS"), await g.evaluate("__v"); codes = await g.evaluate("[...LK.all.keys()]"); cm = con + err + out
    await g.click("#end"); await g.fill("#real", "١٢"); cmp = await g.inner_text("#cmp")
    if S: await g.screenshot(path=S + "/scan_result.png")
    await b.close(); return n, d, v, codes, cmp, cm, tag
async def main():
    async with async_playwright() as p:
        d = tempfile.mkdtemp(); f = d + "/a.avi"; film(150, 1.0, 5, f); m = d + "/a.mjpeg"; os.system("ffmpeg -loglevel error -y -i %s -c:v mjpeg -q:v 3 %s" % (f, m))
        n, dup, v, codes, cmp, bad, _ = await run(p, m, "near")
        check("5 every label once: 12, the right ones", n == 12 and set(codes) == set(CODES), (n, set(codes) ^ set(CODES), bad))
        check("6 those passed over again: red, not counted", dup >= 2, dup); check("7 another vibration for each", "60" in v and "[170,90,170]" in v and v.count("60") == 12, v)
        check("8 it matches the number he counted", cmp == "مطابق", cmp); check("9 no error, nothing asked from another address", not bad, bad)
        # Samsung: the browser offers the wrong back lens first, and a lens that never focuses reads nothing
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + m])
        async def phone(js, wait):
            c = await b.new_context(viewport={"width": 390, "height": 780}, user_agent="Mozilla/5.0 (Linux; Android 15; SM-A546E) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36", permissions=["camera"]); g = await c.new_page()
            await g.add_init_script("""const M=navigator.mediaDevices,G=M.getUserMedia.bind(M),NAMES=['camera2 2, facing back','camera2 1, facing front','camera2 0, facing back'];window.__op=[];let real;
M.enumerateDevices=async()=>NAMES.map((l,i)=>({kind:'videoinput',label:l,deviceId:'d'+i}));
M.getUserMedia=async q=>{const id=q.video.deviceId?q.video.deviceId.exact:'d0';__op.push(NAMES[+id[1]]);const s=await(BLIND(id)?blank():G({video:true}));s.getVideoTracks()[0].getSettings=()=>({deviceId:id});return s};
function blank(){const c=document.createElement('canvas');c.width=1280;c.height=720;const x=c.getContext('2d');setInterval(()=>{x.fillStyle='#777';x.fillRect(0,0,1280,720)},60);return c.captureStream(15)}
""" + js)
            await g.goto(URL + "/cashier/scan"); await g.click("#go")
            for _ in range(wait):
                await g.wait_for_timeout(250)
                if int(await g.inner_text("#cnt")) > 0 or not await g.is_hidden("#ph"): break
            return g
        g = await phone("const BLIND=id=>id==='d0'", 60); op = await g.evaluate("__op")
        check("10 Samsung: the main lens is chosen though the browser offered another", op[:2] == ["camera2 2, facing back", "camera2 0, facing back"] and int(await g.inner_text("#cnt")) > 0, op)
        g = await phone("const BLIND=id=>id==='d2'", 80); op = await g.evaluate("__op")
        check("11 the main lens reads nothing: the other one is tried by itself, never the front one", int(await g.inner_text("#cnt")) > 0 and "camera2 1, facing front" not in op, op)
        g = await phone("const BLIND=id=>true", 120)
        check("12 no lens reads: he is offered a photo with the phone's own camera", not await g.is_hidden("#ph"))
        im = np.full((3000, 2200, 3), 120, np.uint8)
        for i, c in enumerate(CODES): q = cv2.rotate(qr(c, 190), cv2.ROTATE_90_CLOCKWISE) if i % 2 else qr(c, 190); y, x = 150 + (i // 3) * 680, 120 + (i % 3) * 720; im[y:y + 190, x:x + 190] = q[..., None]
        cv2.imwrite(d + "/p.jpg", cv2.GaussianBlur(im, (0, 0), 1.2)); await g.set_input_files("#ph input", d + "/p.jpg"); await g.wait_for_timeout(4000)
        check("13 one photo of 12 labels: all 12", int(await g.inner_text("#cnt")) == 12, await g.inner_text("#say")); await g.click("#end"); t = await g.inner_text("#nfo")
        check("14 the result says which camera it was, for us to read", "SM-A546E" in t and "camera2" not in t or "حدة" in t, t); print("     " + t); await b.close()
        film(110, 1.2, 8, f); os.system("ffmpeg -loglevel error -y -i %s -c:v mjpeg -q:v 5 %s" % (f, m)); r = await run(p, m, "far"); print("     small and blurred (a weak camera): %d of 12" % r[0])
    print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
