"""Dec 2026: the customer's side of a website order, in a real browser: warned of another order, told by day / by night, a refused receipt, the strip."""
import asyncio, base64, io, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit
import core, guard, orders, web as W
from PIL import Image
from playwright.async_api import async_playwright
res = []; SH = os.environ.get("SHOTS")
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
k = kit(); s = k.store; guard._APP = k.app; W.LIMITS.update(request=(999, 1), terms=(999, 1)); k.server.start(); U = "http://127.0.0.1:%d/" % k.server.httpd.server_address[1]
s.set_setting("payments", [{"name": "بنك الكريمي", "holder": "جمال أحمد المشرقي", "account": "3012345678"}]); s.db.commit()
R = {"n": 0, "wrong": False}
def read(app, blob, past):
    R["n"] += 1; a = orders.aden(); am = s.order_amount([CODE], "deposit")
    return {"is_receipt": True, "clear": True, "amount": 5 if R["wrong"] else am, "currency": "YER", "date": a.date().isoformat(), "time": a.strftime("%H:%M"), "sender": "ف ل", "reference": "TT%05d" % R["n"], "to_account": "3012345678", "edited": "no", "repeat": "no"}
orders.read = read; NIGHT = [False]; orders.is_open = lambda st, ts=None: not NIGHT[0]
CODE = next(p["code"] for p in s.list_pieces() if p["status"] == "available" and core.online_ok(s, p))
def pic(c):
    b = io.BytesIO(); Image.new("RGB", (300, 400), c).save(b, "JPEG"); return {"name": "r.jpg", "mimeType": "image/jpeg", "buffer": b.getvalue()}
async def m():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=next(x for x in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if os.path.exists(x)))
        errs = []
        async def buyer():
            c = await b.new_context(viewport={"width": 390, "height": 844}); pg = await c.new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); await pg.goto(U + "p/" + CODE); await pg.wait_for_timeout(1800); return pg
        async def go(pg, color, name):
            await pg.evaluate("[...document.querySelectorAll('button,a')].find(x=>/احجز|اشتر|شراء|حجز/.test(x.textContent)&&x.offsetParent&&!x.closest('#modal')).click()"); await pg.wait_for_timeout(500)
            if await pg.query_selector("#modal [data-k=deposit]"): await pg.click("#modal [data-k=deposit]")
            await pg.click("#agree"); await pg.click("#toAcc"); await pg.wait_for_selector("#toForm"); busy = await pg.query_selector(".ckbusy") is not None
            if busy and SH: await pg.screenshot(path=os.path.join(SH, "site_busy.png"))
            await pg.click("#toForm"); await pg.fill("#fName", name); await pg.fill("#fPhone", "777123" + str(len(name)) * 3); await pg.fill("#fPayer", name); await pg.set_input_files("#fRec", pic(color)); await pg.wait_for_timeout(500); await pg.click("#submit"); await pg.wait_for_timeout(1500); return busy
        a = await buyer(); R["wrong"] = True; await go(a, "#123456", "سالم"); check("1 a receipt with another amount: told why, on the form", "ما يطابق" in await a.inner_text("#ckErr"), await a.inner_text("#modal"))
        R["wrong"] = False; await a.set_input_files("#fRec", pic("#654321")); await a.wait_for_timeout(400); await a.click("#submit"); await a.wait_for_timeout(1500); t = await a.inner_text("#modal")
        check("2 the right one: by day he knows it isn't held yet", "وصل طلبك" in t and "ما تنحجز إلا بعد" in t, t); ck = await a.context.cookies(); ls = await a.evaluate("localStorage.getItem('gm_dev')"); check("3 the browser's number is in both places", any(x["name"] == "gm_dev" and x["value"] == ls and len(ls) == 32 for x in ck), ck)
        c = await buyer(); NIGHT[0] = True; busy = await go(c, "#abcdef", "خالد ب"); t = await c.inner_text("#modal"); check("4 the second customer is warned before he pays", busy); check("5 by night: held until the morning", "محجوزة لك لين" in t and CODE in core.held_codes(s), t)
        n = s.one("SELECT number FROM reservations WHERE hold=1")["number"]; orders.act(k.app, n, "ok"); await c.reload(); await c.wait_for_timeout(2500); await a.reload(); await a.wait_for_timeout(2500)
        check("6 confirmed: he sees it on the site", "تأكد طلبك" in await c.inner_text("#ordStrip")); check("7 the other is told his money comes back", "يرجع لك" in await a.inner_text("#ordStrip"))
        if SH: await a.screenshot(path=os.path.join(SH, "site_strip.png"))
        await a.click("#ordStrip button"); await a.reload(); await a.wait_for_timeout(2500); check("8 closed stays closed", not await a.query_selector("#ordStrip")); check("9 no page errors", not errs, errs); await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
