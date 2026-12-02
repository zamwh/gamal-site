"""The film's edges must not show: with a film whose black is a little lighter than the page's (like real AI footage), the pixels
at the film box's left/right/bottom edges must match the page right next to them."""
import asyncio, io, os, shutil, subprocess, sys, time
sys.path.insert(0, '/home/claude/gamal_pos')
from playwright.async_api import async_playwright
from PIL import Image
import core, media

ROOT = '/home/claude/gamal_pos'; DATA = '/tmp/tst/data_edge'; PORT = 8099
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
s = core.Store('demo', DATA); mdir = os.path.join(DATA, 'media', 'demo'); os.makedirs(mdir, exist_ok=True)
clip = '/tmp/tst/edge.mp4'; os.makedirs('/tmp/tst', exist_ok=True)
# flat dark-brown frame: lighter than the page's 7,6,5 (30,26,22 here), the worst case for a visible rectangle
subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'color=c=0x1e1a16:size=720x1280:rate=24:duration=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '12', clip], capture_output=True, check=True)
vname, pname = media.compress_video(clip, mdir)
s.set_setting('hero_video', {'file': vname, 'poster': pname, 'code': ''}); s.db.commit()
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'],
                       cwd=ROOT, stdout=open('/tmp/tst/srv_edge.log', 'w'), stderr=subprocess.STDOUT)
time.sleep(3)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else i)
async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--autoplay-policy=no-user-gesture-required'])
        for W, H in ((1440, 900), (1920, 1080), (1280, 720)):
            pg = await (await b.new_context(viewport={'width': W, 'height': H})).new_page()
            await pg.goto(f'http://127.0.0.1:{PORT}/?nosplash=1'); await pg.wait_for_timeout(2500)
            await pg.add_style_tag(content='.g2h-in,.g2h-fade,.g2h:before,.hdr,.pbar{display:none!important}')   # look at the film box alone on the page
            await pg.wait_for_timeout(300)
            r = await pg.evaluate("(() => { const r = document.querySelector('#g2hVid').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] })()")
            im = Image.open(io.BytesIO(await pg.screenshot())).convert('RGB')
            L, T, R, Bm = [int(x) for x in r]
            mid = (T + Bm) // 2
            def d(a, c): return max(abs(a[i] - c[i]) for i in range(3))
            inl, outl = im.getpixel((L + 2, mid)), im.getpixel((max(0, L - 8), mid))
            inr, outr = im.getpixel((min(W - 1, R - 3), mid)), im.getpixel((min(W - 1, R + 8), mid))
            cx = (L + R) // 2
            inb, outb = im.getpixel((cx, min(H - 1, Bm - 3))), im.getpixel((cx, min(H - 1, Bm + 8))) if Bm + 8 < H else None
            check(f'{W}: left edge of the film matches the page beside it', d(inl, outl) <= 2, (inl, outl))
            check(f'{W}: right edge matches the page', d(inr, outr) <= 2, (inr, outr))
            if outb: check(f'{W}: bottom edge matches the page', d(inb, outb) <= 3, (inb, outb))
            wd, ht = R - L, Bm - T
            EXP = im.getpixel((cx, mid))      # the film's own colour where the mask is fully open (its colour is checked in hero_tone_test)
            for lab, (px, py) in (('the necklace\'s left end (15% across)', (L + int(wd * .15), mid)), ('the right earring (88% across)', (L + int(wd * .88), mid)),
                                  ('the bracelet (12% down)', (cx, T + int(ht * .12))), ('the bust base (90% down)', (cx, T + int(ht * .90)))):
                check(f'{W}: {lab} keeps the film\'s own brightness (gold is not dimmed)', d(im.getpixel((px, py)), EXP) <= 2, im.getpixel((px, py)))
            center = im.getpixel((cx, mid))
            check(f'{W}: the middle of the film keeps the film\'s own colour', center[0] > center[2], center)
        await b.close()
try: asyncio.run(m())
finally: srv.terminate()
print('SUMMARY %d / %d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
