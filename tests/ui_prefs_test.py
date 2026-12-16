"""Dec 2026: the screen's settings (invoice printing fit, paper, auto-print, labels, night look) are kept in the
program's database, so they are still there after the program is closed and opened again (the window's own memory is
wiped on close). Each «open» below is a new browser with an empty memory, like a restart."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app()


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("openSettings('invoice')"); await pg.wait_for_timeout(500)
        await pg.click("button[title='يسار']"); await pg.click("button[title='يسار']"); await pg.click("button[title='فوق']")
        await pg.evaluate("invStep('scale',-2)")
        await pg.click("#ivMg span[data-v='2']")
        await pg.select_option('#stAuto', '0')
        await pg.evaluate("toggleTheme()")
        await pg.click("text=حفظ إعدادات الطباعة"); await pg.wait_for_timeout(600)
        t = await pg.inner_text('#toast')
        check('1 «حفظ» says saved only after reading it back', 'انحفظت' in t, t)
        saved = app.store.setting("ui_prefs", {})
        check('2 written in the program\'s database', '"dx":-1' in saved.get("gm_inv", "").replace(" ", "") and saved.get("gm_autoprint") == "0" and saved.get("theme") == "dark", saved)
        check('3 no page errors', not errs, errs)
        await b.close()

        b, pg, errs = await H.open_ui(p, api)          # «restart»: a new window, its memory empty
        o = await pg.evaluate("invGet()")
        check('4 after a restart the printing fit is the same (left 1 mm, up 0.5 mm, 98%, margin 2 mm)',
              o['dx'] == -1 and o['dy'] == -0.5 and o['scale'] == 98 and o['margin'] == 2, o)
        check('5 auto-print and night look kept', await pg.evaluate("AUTO_PRINT") is False and await pg.evaluate("document.documentElement.classList.contains('dark')"))
        await pg.evaluate("openSettings('invoice')"); await pg.wait_for_timeout(500)
        check('6 the settings screen shows the kept values', 'يسار 1 مم' in await pg.inner_text('#ivDxV') and await pg.input_value('#stAuto') == '0',
              await pg.inner_text('#ivDxV'))
        # a change without pressing «حفظ» is kept too (written as it is made)
        await pg.evaluate("invReset()"); await pg.wait_for_timeout(400)
        await b.close()
        b, pg, errs2 = await H.open_ui(p, api)
        o = await pg.evaluate("invGet()")
        check('7 a change is written at once as well (back to default survives a restart)', o['dx'] == 0 and o['scale'] == 100, o)
        r = api.ui_pref_set("password", "x")
        check('8 only the screen\'s own settings can be written this way', not r["ok"])
        check('9 no page errors', not errs and not errs2, errs + errs2)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
