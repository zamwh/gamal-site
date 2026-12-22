"""Dec 2026: moving the label's print up cut «مجوهرات» off, because the move was made inside the picture. On a Zebra the printer
moves the print itself (^LT); the picture is always whole. The amount can be typed, and each press is 1 mm again."""
import asyncio, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import numpy as np
import label_print as LP
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
lab = s.label(s.one("SELECT code FROM pieces ORDER BY id LIMIT 1")["code"])
sent = []
LP.send_raw = lambda name, data: sent.append(data)
def job(dy, dpi=203, **k):
    sent.clear(); LP.print_tail(lab, "ZDesigner ZD421-203dpi ZPL", 1, 0, dy, dpi=dpi, **k); d = sent[0]
    return int(re.search(rb"\^LT(-?\d+)", d).group(1)), np.array(LP.zpl_picture(d).convert("L"))
t0, base = job(0)
check("1 no move: the printer's label top is set to 0 (it remembers the last one)", t0 == 0)
for dy, want in ((-.5, -4), (-2, -16), (-5, -40), (1, 8)):
    t, pic = job(dy)
    check("2 %+.1f mm: %d dots by the printer, the whole picture still there" % (dy, want), t == want and np.array_equal(pic, base), t)
check("3 the same at 300 dots per inch", job(-2, 300)[0] == -24)
check("4 every design and the turned label keep all their writing at 2 mm up", all(np.array_equal(job(-2, style=st, flip=f)[1], job(0, style=st, flip=f)[1])
      for st in LP.LABEL_STYLES for f in (False, True)))
check("5 never beyond what the printer takes", b"^LT-120^" in LP.zpl(LP.render_tail(lab, 203), 1, 0, -500))

async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("localStorage.setItem('gm_label',JSON.stringify({sz:'tail75',m75:1,st:0.5,dy:0.5,uq:0,pr:'ZDesigner'}))")
        await pg.evaluate("openSettings('devices')"); await pg.wait_for_timeout(1200)
        g = lambda e: pg.evaluate(e)
        check("6 an older setting of 0.5 becomes 1 mm a press, the shop's own move is kept", await g("lbGet().st") == 1 and await g("lbGet().dy") == .5)
        check("7 it reads «0.5 مم تحت»", await pg.input_value("#lbDyV") == "0.5" and "تحت" in await pg.inner_text("#lbDyVw"))
        await pg.click("button[onclick=\"lbMove('dy',-1)\"]"); await pg.wait_for_timeout(100)
        check("8 one press up: 1 mm", await g("lbGet().dy") == -.5 and "فوق" in await pg.inner_text("#lbDyVw"))
        await pg.fill("#lbDyV", "2"); await pg.press("#lbDyV", "Tab"); await pg.wait_for_timeout(100)
        check("9 typing 2 = 2 mm up (the direction it had)", await g("lbGet().dy") == -2, await g("lbGet()"))
        await pg.click("#lbDyVw"); check("10 a tap on the direction turns it", await g("lbGet().dy") == 2); await pg.click("#lbDyVw")
        await pg.fill("#lbDyV", "40"); await pg.press("#lbDyV", "Tab")
        check("11 at most 5 mm", await g("lbGet().dy") == -5 and await pg.input_value("#lbDyV") == "5")
        await g("lbSetMm('dy',0)"); await pg.fill("#lbDyV", "1.3"); await pg.press("#lbDyV", "Tab")
        check("12 from zero a typed number goes up", await g("lbGet().dy") == -1.3)
        await g("lbSave()")
        check("13 «save» keeps the move, the step, and the capital-QR switch off", await g("lbGet().dy") == -1.3 and await g("lbGet().uq") == 0 and await g("lbGet().st") == 1, await g("lbGet()"))
        await g("lbStepSet(0.1)"); await g("lbSave()"); await pg.reload(); await pg.wait_for_timeout(300)
        check("14 a step chosen after that is kept too", await g("lbGet().st") == .1)
        check("15 no page errors", not errs, errs)
        if os.environ.get("SHOTS"):
            b2, pg, errs = await H.open_ui(p, api)
            await pg.evaluate("localStorage.setItem('theme','light');applyTheme();lbSetMm('dy',-2);openSettings('devices')"); await pg.wait_for_timeout(1200)
            await pg.evaluate("$('lbDyV').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(300)
            await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "nudge.png"))
            await pg.evaluate("go('sale')"); await pg.wait_for_timeout(900)
            await pg.evaluate("addCode(PIECES[0].code)"); await pg.wait_for_timeout(500); await pg.evaluate("addCode(PIECES[1].code)"); await pg.wait_for_timeout(500)
            await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "cash1.png"))
            await pg.click("#rmBtn"); await pg.wait_for_timeout(200); await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "cash2.png"))
            await pg.evaluate("rmFind(PIECES[0].code)"); await pg.wait_for_timeout(300); await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "cash3.png"))
            await b2.close()
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
