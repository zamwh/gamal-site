"""Dec 2026: the program's windows for entering the real mode (live_lock.py): the code, a wrong one, the refused computer, no internet."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H, core, sync_client, app as APP
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); APP.write_mode = lambda m: None
def load(m): app.store.close(); app.store = core.Store(m, app.store.base_dir)
app.load = load
ANS = {}; SEEN = []
def fake(s, what, code=None, post=None):
    SEEN.append((what, code)); a = ANS[what]
    if isinstance(a, Exception): raise a
    return a
sync_client.live_call = fake
SH = os.environ.get("SHOTS")
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        T = lambda: pg.inner_text("#modal")
        async def shot(n):
            if SH: await pg.wait_for_timeout(300); await pg.screenshot(path=os.path.join(SH, n + ".png"))
        ANS["live_ask"] = {"status": "locked", "msg": "الوضع الحقيقي مغلق على جهاز المحل، هذا الجهاز للتجربة"}
        await pg.evaluate("toggleMode(true).then(()=>$('tlMain').click())"); await pg.wait_for_timeout(500)
        check("1 a second computer: the message, no code box", "مغلق على جهاز المحل، هذا الجهاز للتجربة" in await T() and not await pg.query_selector("#lvC"), await T()); await shot("lv_locked")
        await pg.click("#modal .btn"); ANS["live_ask"] = OSError("no net"); await pg.wait_for_timeout(1300)
        await pg.evaluate("toggleMode(true).then(()=>$('tlMain').click())"); await pg.wait_for_timeout(500)
        check("2 no internet: it says so and the window closes", "الإنترنت" in await pg.inner_text("#toast") and await pg.evaluate("$('mbg').style.display") == "none" and app.store.mode == "demo")
        ANS["live_ask"] = {"status": "code"}; await pg.evaluate("toggleMode(true).then(()=>$('tlMain').click())"); await pg.wait_for_timeout(500)
        check("3 the code box, ready to type", "تليجرام المالك" in await T() and await pg.evaluate("document.activeElement.id") == "lvC", await T())
        await pg.keyboard.type("482"); await shot("lv_code"); n = len(SEEN); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(300)
        check("4 fewer than 6 digits: nothing is sent", len(SEEN) == n)
        ANS["live_enter"] = core.GoldError("الرمز غير صحيح"); await pg.fill("#lvC", "482915"); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(500)
        check("5 a wrong code: told, emptied, ready again", "غير صحيح" in await pg.inner_text("#toast") and await pg.input_value("#lvC") == "" and not await pg.is_disabled("#lvGo"))
        await pg.evaluate("toggleTheme()"); await shot("lv_code_dark"); await pg.evaluate("toggleTheme()")
        ANS["live_enter"] = {"status": "on"}; await pg.fill("#lvC", "٤٨٢٩١٦"); await pg.click("#lvGo"); await pg.wait_for_timeout(1200)
        await pg.evaluate("dispatchEvent(new Event('pywebviewready'))"); await pg.wait_for_timeout(900)
        check("6 the right code (Arabic digits too): the real book opens on «الإعداد الأول»", SEEN[-1] == ("live_enter", "482916") and app.store.mode == "live" and await pg.is_visible("#setupForm"), SEEN[-1]); await shot("lv_setup")
        check("7 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
