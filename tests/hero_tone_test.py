"""The hero film's gold: a coppery frame (like AI footage can come out) is pulled toward yellow gold on the page, without getting darker."""
import asyncio, colorsys, io, os, shutil, subprocess, sys, time
sys.path.insert(0, '/home/claude/gamal_pos')
from playwright.async_api import async_playwright
from PIL import Image
import core, media
ROOT = '/home/claude/gamal_pos'; DATA = '/tmp/tst/data_tone'; PORT = 8100
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
s = core.Store('demo', DATA); mdir = os.path.join(DATA, 'media', 'demo'); os.makedirs(mdir, exist_ok=True)
clip = '/tmp/tst/tone.mp4'; os.makedirs('/tmp/tst', exist_ok=True)
subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'color=c=0xac875c:size=720x1280:rate=24:duration=10', '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p', '-c:v', 'libx264', '-crf', '10',
                '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', clip], capture_output=True, check=True)
vname, pname = media.compress_video(clip, mdir)
s.set_setting('hero_video', {'file': vname, 'poster': pname, 'code': ''}); s.db.commit()
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'], cwd=ROOT, stdout=open('/tmp/tst/srv_tone.log', 'w'), stderr=subprocess.STDOUT)
time.sleep(3)
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else i)
async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--autoplay-policy=no-user-gesture-required'])
        for W, H in ((1440, 900), (390, 844)):
            pg = await (await b.new_context(viewport={'width': W, 'height': H}, is_mobile=W < 500)).new_page()
            await pg.goto(f'http://127.0.0.1:{PORT}/?nosplash=1'); await pg.wait_for_timeout(2500)
            await pg.add_style_tag(content='.g2h-in,.g2h-fade,.g2h:before{display:none!important}'); await pg.wait_for_timeout(300)
            r = await pg.evaluate("(() => { const r = document.querySelector('#g2hVid video').getBoundingClientRect(); return [r.left, r.top, r.width, r.height] })()")
            im = Image.open(io.BytesIO(await pg.screenshot())).convert('RGB')
            px = im.getpixel((int(r[0] + r[2] / 2), int(r[1] + r[3] / 2)))
            h, sat, v = colorsys.rgb_to_hsv(*(x / 255 for x in px))
            check(f'{W}: the coppery frame (hue 32) shows as yellow gold (hue 36 to 42)', 36 <= h * 360 <= 42, (px, round(h * 360, 1)))
            check(f'{W}: and it is not darker than the film itself', v >= 0.66, (px, round(v, 2)))
            check(f'{W}: the gold is richer than the film (saturation above 0.55, source 0.47)', sat >= .55, (px, round(sat, 2)))
        await b.close()
try: asyncio.run(m())
finally: srv.terminate()
print('SUMMARY %d / %d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
