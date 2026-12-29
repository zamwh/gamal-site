"""The count screen says exactly which pieces are left, so a lost one can be looked for (Dec 2026)."""
import asyncio, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from pos_harness import make_app, open_ui
from playwright.async_api import async_playwright
SH = os.environ.get("SHOTS"); OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond); print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (note,)), flush=True)


async def main():
    app, api = make_app(True); api.login("owner", "123456"); s = app.store
    o = s.one("SELECT id FROM users WHERE username='owner'")["id"]; b0 = s.branches()[0]["id"]
    s.db.execute("UPDATE pieces SET status='inactive'"); s.db.commit()
    codes = {}
    for t, n in (("خاتم", 500), ("سلسلة", 30), ("حلق", 25)):
        codes[t] = [(lambda p: p["code"] if isinstance(p, dict) else p)(s.add_piece(o, t, 21, 2 + i % 7, "gram", 3000, b0, title="%s رقم %d" % (t, i + 1))) for i in range(n)]
    async with async_playwright() as p:
        r = await open_ui(p, api); pg = r[1] if isinstance(r, tuple) else r
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        async def shot(n):
            if SH: await pg.wait_for_timeout(400); await pg.screenshot(path=os.path.join(SH, n + ".png"))
        scan = lambda cs: pg.evaluate("cs=>{for(const c of cs)fcScan('https://almshrqigold.com/p/'+c)}", cs)
        shown = lambda: pg.evaluate("[...document.querySelectorAll('#fcMiss .fc-mi:not(.al) span')].map(e=>e.textContent.split(' ')[0])")
        await pg.evaluate("go('count')"); await pg.wait_for_timeout(600); await pg.evaluate("startCount()"); await pg.wait_for_timeout(1500)
        t = await pg.inner_text("#fcMh"); check("1 the heading says how many are left", t == "القطع الباقية (555)", t); await shot("c1_start")
        check("2 many left: the first of each kind and a button for the rest", len(await shown()) == 36 and await pg.locator(".fc-more").count() == 3)
        await pg.click(".fc-cat[data-k='خواتم']"); a = await shown(); check("3 a kind pressed: all of it", sorted(a) == sorted(codes["خاتم"]) and "خواتم" in await pg.inner_text("#fcMh"), len(a)); await shot("c2_kind")
        await scan(codes["خاتم"][:5]); await pg.wait_for_timeout(1500); check("4 scanned ones leave the list, the choice stays", sorted(await shown()) == sorted(codes["خاتم"][5:]))
        await pg.click("#fcAll"); await scan(codes["خاتم"][5:490]); await pg.wait_for_timeout(2500); a = await shown(); want = codes["خاتم"][490:] + codes["سلسلة"] + codes["حلق"]
        check("5 few left: every single one is shown", sorted(a) == sorted(want), (len(a), len(want))); await shot("c3_few")
        await scan(codes["خاتم"][490:499] + codes["سلسلة"] + codes["حلق"][:23]); await pg.wait_for_timeout(2500); a = await shown()
        check("6 the last three, large, by name", sorted(a) == sorted([codes["خاتم"][499]] + codes["حلق"][23:]) and await pg.evaluate("$('fcMiss').classList.contains('few')") and "خاتم رقم 500" in await pg.inner_text("#fcMiss"), a); await shot("c4_last")
        await pg.evaluate("setTheme('dark')"); await shot("c4_dark"); await pg.evaluate("setTheme('light')")
        await scan([codes["خاتم"][499]] + codes["حلق"][23:]); await pg.wait_for_timeout(1500); check("7 none left: says so", "كل القطع انمسحت" in await pg.inner_text("#fcMiss") and not await shown())
        check("8 no error on the screen", not errs, errs)
    print("%d/%d passed" % (OK, N), flush=True); os._exit(0 if OK == N else 1)

asyncio.run(main())
