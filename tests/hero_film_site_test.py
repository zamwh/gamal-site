"""The home hero as a film and the «وصل حديثاً» photo, in a real browser: on a computer the words sit at the start (right) and the
film at the left; on a phone the film fills the hero; pressing the film opens its piece; the bokeh paints; nothing overflows."""
import asyncio, os, shutil, subprocess, sys, time, json, urllib.request
sys.path.insert(0, '/home/claude/gamal_pos')
from playwright.async_api import async_playwright
import core, media
from PIL import Image

ROOT = '/home/claude/gamal_pos'; DATA = '/tmp/tst/data_film'; PORT = 8098
shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
s = core.Store('demo', DATA)
mdir = os.path.join(DATA, 'media', 'demo'); os.makedirs(mdir, exist_ok=True)
clip = '/tmp/tst/clip_film.mp4'; os.makedirs('/tmp/tst', exist_ok=True)
subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x1280:rate=24:duration=8', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', clip], capture_output=True, check=True)
vname, pname = media.compress_video(clip, mdir)
Image.new('RGB', (1600, 2000), (140, 100, 30)).save(os.path.join(mdir, 'ar_1_a.jpg'), 'JPEG')
code = next(p['code'] for p in s.list_pieces(status='available') if core.online_ok(s, p) and core.card_photo(p))
s.set_setting('hero_video', {'file': vname, 'poster': pname, 'code': code})
s.set_setting('arrival', {'file': 'ar_1_a.jpg', 'code': code})
s.db.commit(); s.db.close() if hasattr(s, 'db') and hasattr(s.db, 'close') else None
srv = subprocess.Popen([sys.executable, 'server.py', '--mode', 'demo', '--port', str(PORT), '--host', '127.0.0.1', '--data', DATA, '--admin-password', 'Test-12345'],
                       cwd=ROOT, stdout=open('/tmp/tst/srv_film.log', 'w'), stderr=subprocess.STDOUT)
time.sleep(3)
B = f'http://127.0.0.1:{PORT}'
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else i)

RECT = "(q) => { const e = document.querySelector(q); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, r.width, r.height] }"

async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--autoplay-policy=no-user-gesture-required'])
        # ---------- computer
        ctx = await b.new_context(viewport={'width': 1440, 'height': 900})
        pg = await ctx.new_page(); errs = []; pg.on('pageerror', lambda x: errs.append(str(x)))
        await pg.goto(B + '/?nosplash=1'); await pg.wait_for_timeout(3000)
        ev = pg.evaluate
        check('1 the hero switches to film mode', await ev("document.querySelector('#g2h').classList.contains('has-vid')"))
        check('2 the film element has its source and poster', await ev("(() => { const v = document.querySelector('#g2hVid video'); return !!v && v.getAttribute('src').endsWith('.mp4') && !!v.getAttribute('poster') && v.muted && !v.loop })()"))
        vr, tr = await ev(RECT, '#g2hVid'), await ev(RECT, '.g2h-t')
        check('3 computer: the film is on the left and the title on the right', vr and tr and vr[0] < 300 and vr[2] < 1440 * .6 and tr[0] > vr[2] - 120 and tr[2] > 1440 * .55, (vr, tr))
        check('4 the film is as tall as the hero (whole piece visible, not cropped)', vr and abs(vr[5] - (await ev(RECT, '#g2h'))[5]) < 3, vr)
        ok = False
        for _ in range(10):
            st = await ev("(() => { const v = document.querySelector('#g2hVid video'); return [v.readyState, v.paused, v.currentTime] })()")
            if st[0] >= 2 and not st[1] and st[2] > 0: ok = True; break
            await pg.wait_for_timeout(500)
        check('5 the film plays by itself while on screen', ok, st)
        D = await ev("document.querySelector('#g2hVid video').duration")
        await ev("(() => { const v = document.querySelector('#g2hVid video'); v.currentTime = v.duration - 0.25 })()"); await pg.wait_for_timeout(150)
        o_end = await ev("+document.querySelector('#g2hVid video').style.opacity")
        check('5b near its end the film is fading out (almost black)', o_end < .3, (D, o_end))
        o_dark = None
        for _ in range(120):          # headless Chrome plays slowly: wait (up to ~6 s) until the film really ends, then look
            o_dark = await ev("(() => { const v = document.querySelector('#g2hVid video'); return [+v.style.opacity, v.ended, v.currentTime] })()")
            if o_dark[0] == 0: break
            await pg.wait_for_timeout(50)
        check('5c at the very end the screen is completely black', o_dark[0] == 0, o_dark)
        await pg.wait_for_timeout(650)
        o_start = await ev("(() => { const v = document.querySelector('#g2hVid video'); return [+v.style.opacity, v.currentTime, v.paused] })()")
        await pg.wait_for_timeout(1500)
        o_up = await ev("+document.querySelector('#g2hVid video').style.opacity")
        check('5d it restarts from the dark and fades up to full', o_start[1] < 1.5 and not o_start[2] and o_start[0] < .95 and o_up >= .95, (o_start, o_up))
        check('6 the dots and the photo slider are gone in film mode', await ev("getComputedStyle(document.querySelector('#g2hDots')).display == 'none' && getComputedStyle(document.querySelector('#g2hIms')).display == 'none'"))
        check('7 the words stay clickable over the film', await ev("(() => { const a = document.querySelector('.g2h-cta .btn'); const r = a.getBoundingClientRect(); const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return a.contains(e) })()"))
        cx = vr[0] + vr[4] / 2; cy = vr[1] + vr[5] / 2
        await pg.mouse.click(cx, cy); await pg.wait_for_timeout(700)
        check('8 pressing the film opens its piece', (await ev("location.hash")) == '#p-' + code, await ev("location.hash"))
        await pg.goto(B + '/?nosplash=1'); await pg.wait_for_timeout(2500)
        check('9 no sideways scroll on the computer', await ev("document.documentElement.scrollWidth <= innerWidth"))
        # new arrival
        await ev("document.querySelector('#g2n').scrollIntoView()"); await pg.wait_for_timeout(1800)
        check('10 the new-arrival section shows, with its photo loaded', await ev("(() => { const s = document.querySelector('#g2n'); const i = document.querySelector('#g2nImg'); return !s.hidden && i.complete && i.naturalWidth > 0 })()"))
        hh = await ev(RECT, '#g2nH'); hp = await ev(RECT, '#g2nPh')
        fs = await ev("parseFloat(getComputedStyle(document.querySelector('#g2nH')).fontSize)")
        vw = await ev("innerWidth")
        check('11b the title «وصل حديثاً» is big and sits above the photo, inside the screen', hh[3] <= hp[1] + 2 and fs >= 36 and hh[0] >= 0 and hh[2] <= vw and 'وصل حديثاً' in await ev("document.querySelector('#g2nH').textContent"), (hh, hp[1], fs, vw))
        check('11c the small word is no longer repeated under the photo', await ev("!document.querySelector('.g2n-tx .eyebrow')"))
        check('11 it names the piece and links to it', await ev(f"document.querySelector('#g2nBtn').getAttribute('href') == '#p-{code}' && document.querySelector('#g2nT').textContent.length > 2 && document.querySelector('#g2nPh').getAttribute('href') == '#p-{code}'"))
        paint = await ev("(() => { const c = document.querySelector('#g2nFx'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 8) n++; return n })()")
        check('12 the gold bokeh is painted over the photo', paint > 500, paint)
        a = await ev("(() => { const c = document.querySelector('#g2nFx'); return c.getContext('2d').getImageData(0, 0, c.width, c.height).data.join('').length })()")
        await pg.wait_for_timeout(1500)
        moved = await ev("(() => { const c = document.querySelector('#g2nFx'); return c.getContext('2d').getImageData(0, 0, c.width, c.height).data.join('').length })()")
        check('13 the bokeh moves', a != moved)
        check('13b there is no sideways light sweep any more', await ev("!document.querySelector('.g2n-sweep') && !document.getAnimations().some(x => /g2sw/.test(x.animationName || ''))"))
        ZJS = '''(() => { const c = document.querySelector('#g2nFx'), W = c.width, H = c.height, ctx = c.getContext('2d');
          const cnt = (x0, y0, x1, y1) => { const d = ctx.getImageData(Math.floor(x0 * W), Math.floor(y0 * H), Math.ceil((x1 - x0) * W), Math.ceil((y1 - y0) * H)).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 10) n++; return n / (d.length / 4) };
          return { mid: cnt(.3, .3, .7, .75), corner: cnt(0, 0, .35, .35), far: cnt(.65, .65, 1, 1) } })()'''
        zones = await ev(ZJS); await pg.wait_for_timeout(5000); zones2 = await ev(ZJS)
        smooth = await ev('''(() => { const c = document.querySelector('#g2nFx'), W = c.width, H = c.height, ctx = c.getContext('2d'), k = W / c.getBoundingClientRect().width; let jumps = 0, n = 0;
          const inD = (x, y) => c._discs.some(d => Math.abs(x - d.x * k) < d.r * k + 6 && Math.abs(y - d.y * k) < d.r * k + 6);
          for (const fy of [.05, .1, .15, .2, .25, .3]) { const y = Math.floor(fy * H), d = ctx.getImageData(0, y, Math.floor(W * .5), 1).data; for (let i = 7; i < d.length; i += 4) { if (inD(i >> 2, y) || inD((i >> 2) - 1, y)) continue; n++; if (Math.abs(d[i] - d[i - 4]) > 9) jumps++ } }
          return jumps / n })()''')
        check('13e the light is a soft haze: no stripes or hard rays (measured away from the hexagons)', smooth < .02, smooth)
        D = await ev("(() => document.querySelector('#g2nFx')._discs.map(d => ({x: d.x, y: d.y, r: d.r})))()")
        await pg.wait_for_timeout(3000)
        D2 = await ev("(() => document.querySelector('#g2nFx')._discs.map(d => ({x: d.x, y: d.y, r: d.r})))()")
        def over(L): return sum(1 for i in range(len(L)) for j in range(i + 1, len(L)) if ((L[i]['x'] - L[j]['x']) ** 2 + (L[i]['y'] - L[j]['y']) ** 2) ** .5 < (L[i]['r'] + L[j]['r']) * .9)
        big = sorted(d['r'] for d in D)[len(D) // 2] if D else 0
        W0, H0 = await ev("(() => { const r = document.querySelector('#g2nFx').getBoundingClientRect(); return [r.width, r.height] })()")
        EDGE = sorted(min(1, (((d['x'] / W0 - .5) / .5) ** 2 + ((d['y'] / H0 - .5) / .5) ** 2) ** .5 / 1.4142) for d in D) if D else [0]
        check('13f many round lights (30 or more), thick toward the edges (the middle one is past 0.7 of the way out)', len(D) >= 30 and EDGE[len(EDGE) // 2] >= .7, (len(D), EDGE[len(EDGE) // 2]))
        mv = max(min(((a['x'] - b['x']) ** 2 + (a['y'] - b['y']) ** 2) ** .5 for b in D2) for a in D) if D and D2 else 999
        check('13g they move clearly but calmly: between 8 and 48px in 3 seconds', 8 <= mv < 48, mv)
        FR = lambda L, w, h: sorted((round(d['x'] / w, 1), round(d['y'] / h, 1)) for d in L)
        vp = pg.viewport_size
        await pg.set_viewport_size({'width': vp['width'], 'height': vp['height'] - 70}); await pg.wait_for_timeout(600)       # the phone's browser bar moving
        W1, H1 = await ev("(() => { const r = document.querySelector('#g2nFx').getBoundingClientRect(); return [r.width, r.height] })()")
        D3 = await ev("(() => document.querySelector('#g2nFx')._discs.map(d => ({x: d.x, y: d.y, r: d.r})))()")
        A2 = [(d['x'] / W0, d['y'] / H0) for d in D2]; A3 = [(d['x'] / W1, d['y'] / H1) for d in D3]
        same = sum(1 for b in A3 if min(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** .5 for a in A2) < .09)
        check('13h a resize from scrolling (browser bar) does not reshuffle the lights', len(D3) == len(D2) and same >= len(D2) * .8, (len(D2), len(D3), same))
        await pg.set_viewport_size(vp)
        await pg.evaluate("document.querySelector('#g2n').scrollIntoView({behavior: 'instant'})"); await pg.wait_for_timeout(300)
        await pg.evaluate("window.scrollTo({top: 0, behavior: 'instant'})"); await pg.wait_for_timeout(1200)
        await pg.evaluate("document.querySelector('#g2n').scrollIntoView({behavior: 'instant'})"); await pg.wait_for_timeout(500)
        PA = await ev("(() => { const c = document.querySelector('#g2nFx'); return c.getContext('2d').getImageData(0, 0, c.width, c.height).data.join('').length })()")
        await pg.wait_for_timeout(2500)
        PB = await ev("(() => { const c = document.querySelector('#g2nFx'); return c.getContext('2d').getImageData(0, 0, c.width, c.height).data.join('').length })()")
        T1 = await ev("(() => document.querySelector('#g2nFx')._discs.map(d => d.x + ',' + d.y).join('|'))()"); await pg.wait_for_timeout(1500)
        T2 = await ev("(() => document.querySelector('#g2nFx')._discs.map(d => d.x + ',' + d.y).join('|'))()")
        check('13i after scrolling away and back it keeps moving (does not freeze)', T1 != T2, (T1[:60], T2[:60]))
        check('13c the middle (the piece) is kept clean of bokeh and light', zones['mid'] < .01 and zones2['mid'] < .01, (zones, zones2))
        print(zones, zones2); check('13d the haze is strongest at the light corner, the edges carry the hexagons, the middle stays empty', zones['corner'] > .12 and zones2['corner'] > .12 and zones['mid'] < .01 and zones['far'] > zones['mid'], (zones, zones2))
        tp = await ev(RECT, '#g2nPh'); tt = await ev(RECT, '#g2nT')
        check('14 computer: photo and words side by side, no overflow', tp and tt and tp[2] <= tt[0] + 5 or tp[0] >= tt[2] - 5, (tp, tt))
        check('15 no script errors (computer)', not errs, errs)
        await ctx.close()
        # ---------- phone
        ctx = await b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        pg = await ctx.new_page(); errs = []; pg.on('pageerror', lambda x: errs.append(str(x)))
        await pg.goto(B + '/?nosplash=1'); await pg.wait_for_timeout(3000)
        ev = pg.evaluate
        vr, hr = await ev(RECT, '#g2hVid'), await ev(RECT, '#g2h')
        check('16 phone: the film fills the hero', vr and hr and vr[4] >= 389 and abs(vr[5] - hr[5]) < 3, (vr, hr))
        t, c = await ev(RECT, '.g2h-t'), await ev(RECT, '.g2h-cta .btn')
        check('17 phone: title and button are inside the screen', t[0] >= 0 and t[2] <= 390 and c[2] <= 390 and c[3] <= hr[3], (t, c))
        check('18 phone: no sideways scroll', await ev("document.documentElement.scrollWidth <= innerWidth"))
        await ev("document.querySelector('#g2n').scrollIntoView()"); await pg.wait_for_timeout(1200)
        tp = await ev(RECT, '#g2nPh')
        check('19 phone: the new-arrival photo fits the screen width', tp and tp[0] >= 0 and tp[2] <= 391, tp)
        check('20 phone: no sideways scroll after it', await ev("document.documentElement.scrollWidth <= innerWidth"))
        check('21 no script errors (phone)', not errs, errs)
        await ctx.close()
        # ---------- no film: the photos come back
        s2 = core.Store('demo', DATA); s2.set_setting('hero_video', None); s2.set_setting('arrival', None); s2.db.commit()
        ctx = await b.new_context(viewport={'width': 1440, 'height': 900}); pg = await ctx.new_page(); await pg.goto(B + '/?nosplash=1'); await pg.wait_for_timeout(2500)
        ev = pg.evaluate
        check('22 with no film the old photo hero stays', not await ev("document.querySelector('#g2h').classList.contains('has-vid')") and await ev("document.querySelectorAll('#g2hIms img').length") >= 1)
        check('23 with no arrival photo the newest piece fills the section', await ev("(() => { const s = document.querySelector('#g2n'); return !s.hidden && /^#p-/.test(document.querySelector('#g2nBtn').getAttribute('href')) })()"))
        await b.close()
try:
    asyncio.run(m())
finally:
    srv.terminate()
print('SUMMARY %d / %d' % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
