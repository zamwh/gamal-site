"""Dec 2026: two employees count together with two readers on one laptop. Windows merges both into one keyboard: labels read at the same
moment arrive mixed. Real shapes of mixing, thousands of them: each piece is counted, or it is asked for again — never a wrong one."""
import asyncio, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store; s._quiet = True
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
for k in range(8):
    p = s.add_piece(own, ["خاتم", "سلسلة", "حلق", "أسورة"][k % 4], 21, 2 + k, "gram", 3000, br, title="قطعة %d" % k); s.add_twins(own, p["code"], 50)
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code")]
U = "HTTPS://ALMSHRQIGOLD.COM/P/"; rnd = random.Random(7)
def mix(a, b, lag, jit):
    """Two typed labels, the second starting `lag` letters later, each letter with a little jitter (its own reader's order kept)."""
    ev = []
    for w, st in ((a, 0), (b, lag)):
        t = st
        for ch in U + w + "\n": t += 1 + rnd.uniform(-jit, jit); ev.append((t, ch))
    return "".join(c for _, c in sorted(ev, key=lambda x: x[0]))
KEY = """t=>{for(const ch of t){const o=ch==='\\n'?{key:'Enter',code:'Enter'}:/[A-Z]/.test(ch)?{key:ch,code:'Key'+ch}:/[0-9]/.test(ch)?{key:ch,code:'Digit'+ch}:ch===':'?{key:':',code:'Semicolon',shiftKey:true}:{key:ch,code:ch==='/'?'Slash':'Period'};
  document.dispatchEvent(new KeyboardEvent('keydown',Object.assign({bubbles:true,cancelable:true},o)))}}"""
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("go('count')"); await pg.wait_for_timeout(700); await pg.evaluate("startCount()"); await pg.wait_for_timeout(2000)
        cases, truth = [], []
        for i in range(3000):
            x, y = rnd.sample(codes, 2); cases.append(mix(x, y, rnd.uniform(0, 36), rnd.choice([0, .3, .45]))); truth.append(sorted((x, y)))
        out = await pg.evaluate("L=>L.map(t=>{const m=fcUnmix(t);return m&&m.codes})", cases)
        wrong = [(t, o) for t, o in zip(truth, out) if o and o != t]; got = sum(1 for o in out if o)
        print("   mixed at random moments: %d of %d put back, %d asked again" % (got, len(out), len(out) - got))
        check("1 3000 mixed pairs: never a wrong piece", not wrong, wrong[:2]); check("2 and most are put back by themselves", got > .75 * len(out), got)
        N = lambda: pg.evaluate("+$('fcN').textContent")
        t = mix(codes[0], codes[1], 12, .3); await pg.evaluate(KEY, t); await pg.wait_for_timeout(350)
        check("3 two labels at the same moment on the real screen: both counted", await N() == 2, await N())
        check("4 both employees see their answer", "on" in await pg.evaluate("document.querySelector('#fcFlash .pv').className") and codes[0] in await pg.inner_text("#fcFlash") and codes[1] in await pg.inner_text("#fcFlash"), await pg.inner_text("#fcFlash"))
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "two_g.png"))
        await pg.wait_for_timeout(1200); t = mix(codes[2], codes[1], 12, .3); await pg.evaluate(KEY, t); await pg.wait_for_timeout(200)
        k = await pg.evaluate("[$('fcFlash').className,document.querySelector('#fcFlash .pv').className].join(' ')")
        check("5 a new one and a repeat together: green and red, each named", await N() == 3 and " r " in " " + k + " " and " g " in " " + k + " ", k)
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "two_r.png"))
        await pg.wait_for_timeout(1200); amb = next(c for c, o in zip(cases, out) if not o); n = await N(); await pg.evaluate(KEY, amb); await pg.wait_for_timeout(300)
        check("6 when it can't be sure: nothing counted, orange, read again", await N() == n and "y" in (await pg.evaluate("$('fcFlash').className")).split(), await N())
        await pg.wait_for_timeout(1700); n = await N(); rest = codes[10:90]
        for i in range(0, 80, 2): await pg.evaluate(KEY, mix(rest[i], rest[i + 1], rnd.uniform(15, 40), .3)); await pg.wait_for_timeout(120)
        await pg.wait_for_timeout(700); left = [c for c in rest if not await pg.evaluate("c=>FC.sc[c]!==undefined", c)]
        check("7 80 pieces by two readers at speed: all counted, no other piece touched", not left and await N() == n + 80, (left, await N(), n))
        check("8 no strange-label stop came out of the mixing", not await pg.evaluate("FC.stop||FC.al.length")); check("9 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
