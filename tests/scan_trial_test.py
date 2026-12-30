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
h, b = head("/cashier/scan"); check("1 the page may open the camera, no other page may", "camera=(self)" in h["Permissions-Policy"] and "camera=()" in head("/cashier")[0]["Permissions-Policy"])
check("2 not for search engines, and it asks the shop's data nothing", "noindex" in h["X-Robots-Tag"] and b"/api/" not in b)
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
    n, d, v = int(await g.inner_text("#cnt")), await g.evaluate("DUPS"), await g.evaluate("__v"); codes = await g.evaluate("[...G.keys()]"); cm = con + err + out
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
        film(110, 1.2, 8, f); os.system("ffmpeg -loglevel error -y -i %s -c:v mjpeg -q:v 5 %s" % (f, m)); r = await run(p, m, "far"); print("     small and blurred (a weak camera): %d of 12" % r[0])
    print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
