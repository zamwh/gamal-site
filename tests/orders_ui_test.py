"""Dec 2026: the screens of website orders: the morning review in the shop program, the orders in «الحجوزات», the admin's number pad."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H, base64, io
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright
res = []; SH = os.environ.get("SHOTS")
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
im = Image.new("RGB", (360, 520), "#f4f7f4"); d = ImageDraw.Draw(im); d.rectangle((0, 0, 360, 90), fill="#1f7a48"); [d.rectangle((40, 130 + i * 55, 320 - i * 22, 150 + i * 55), fill="#c9d3cb") for i in range(6)]
b = io.BytesIO(); im.save(b, "JPEG"); IMG = "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
O = [{"number": "R00031", "kind": "deposit", "name": "سالم", "phone": "777100200", "payer": "سالم علي", "amount": 38000, "pieces": [{"code": "A000011", "title": "خاتم خليجي"}], "ts": "2026-12-23 23:42", "night": True, "held": True, "verdict": "ok",
      "lines": [["المبلغ مطابق", 0], ["الحساب حساب المحل", 0], ["تاريخ التحويل: 2026-12-23 23:40", 0], ["رقم العملية أول مرة يستخدم", 0]]},
     {"number": "R00032", "kind": "deposit", "name": "<b>خالد</b>", "phone": "777300400", "payer": "خ", "amount": 510000, "pieces": [{"code": "A000024", "title": "عقد صدر شبك"}], "ts": "2026-12-24 01:10", "night": True, "held": False, "verdict": "suspect",
      "lines": [["المبلغ مطابق", 0], ["رقم العملية غير ظاهر", 1], ["يشبه طلب وهمي سابق: نفس الشركة والشكل", 1]]}]
app, api = H.make_app(); ACTS = []; ST = {"net": True}
api.web_orders = lambda night=False: {"ok": True, "data": [o for o in O if not any(o["number"] == a[0] for a in ACTS)]} if ST["net"] else {"ok": False, "error": "لا يوجد اتصال بالسيرفر الآن. حاول بعد قليل"}
api.web_receipt = lambda n: {"ok": True, "data": IMG}
api.web_order_act = lambda n, a: (ACTS.append((n, a)), {"ok": True, "data": {"msg": "تأكد الطلب " + n if a == "ok" else "أُلغي الطلب " + n}})[1]
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api); T = lambda: pg.inner_text("#modal"); shown = lambda: pg.evaluate("$('mbg').style.display==='flex'")
        async def shot(n):
            if SH: await pg.wait_for_timeout(350); await pg.screenshot(path=os.path.join(SH, n + ".png"))
        await pg.evaluate("window.pywebview.api.shift_open;0"); await pg.evaluate("shiftOpen0=async()=>true;shiftOpen(0)"); await pg.wait_for_timeout(1200)
        t = await T(); check("1 the shift opened: last night's orders come up, with the reading", "راجع حجوزات الليل (2)" in t and "مشتبه" in t and "المبلغ مطابق" in t and "R00031" in t, t)
        check("2 names are shown as text, never run", await pg.evaluate("!$('modal').querySelector('.wo b b')") and "<b>خالد</b>" in t); check("3 the receipts are there", await pg.evaluate("[...$('modal').querySelectorAll('.wo-r img')].every(i=>i.naturalWidth>100)")); await shot("night_day")
        check("3b nothing is cut: the receipt and the closing button are inside the window", await pg.evaluate("(()=>{const m=$('modal').getBoundingClientRect();return [...$('modal').querySelectorAll('.wo-r,#woEnd .btn')].every(e=>{const r=e.getBoundingClientRect();return r.left>=m.left&&r.right<=m.right})&&$('woEnd').getBoundingClientRect().bottom<=Math.min(m.bottom,innerHeight)})()"))
        await pg.mouse.click(5, 400); check("4 a touch beside it doesn't close it", await shown())
        await pg.click("#wo-R00031 .wo-r"); check("5 the receipt opens large", await pg.query_selector(".wo-big") is not None); await pg.click(".wo-big")
        await pg.click("#wo-R00031 .btn.gold"); check("6 «تأكيد» asks once more", not ACTS and "رأيت المبلغ" in await T()); await shot("night_ask"); await pg.click("#wo-R00031 .btn.gold"); await pg.wait_for_timeout(400); check("7 then confirms", ACTS == [("R00031", "ok")], ACTS)
        await pg.click("#woEnd .btn"); check("8 closing with one left warns", await shown() and "باقي 1" in await T(), await T()); await pg.click("#woEnd .btn.gold"); await pg.wait_for_timeout(300); check("9 and then lets it go", not await shown() and ACTS[-1] == ("", "close"), ACTS)
        ACTS.clear(); ST["net"] = False; await pg.evaluate("nightReview()"); await pg.wait_for_timeout(300); check("10 no internet: nothing blocks the shop, it comes by itself later", not await shown() and await pg.evaluate("_nightT>0")); ST["net"] = True
        await pg.evaluate("USER.role='seller';nightReview()"); await pg.wait_for_timeout(600); check("11 a seller sees them without buttons", "المالك أو المحاسب" in await T() and not await pg.query_selector("#modal .wo .btn")); await pg.click("#woEnd .btn"); await pg.wait_for_timeout(200); check("12 his closing goes as a reminder", ACTS[-1] == ("", "close") and not await shown())
        ACTS.clear(); await pg.evaluate("USER.role='owner';go('res')"); await pg.wait_for_timeout(900); check("13 «الحجوزات» lists the waiting orders", "بانتظار المراجعة (2)" in await pg.inner_text("#woBox"), await pg.inner_text("#woBox")); await pg.evaluate("toggleTheme()"); await shot("night_dark")
        await pg.click("#woBox #wo-R00032 .btn.red"); await pg.click("#woBox #wo-R00032 .btn.red"); await pg.wait_for_timeout(500); check("14 «حظر» from there", ("R00032", "bl") in ACTS and "(1)" in await pg.inner_text("#woBox"), ACTS)
        check("15 no page errors", not errs, errs); await b.close()
        # the admin's first screen
        from feat_kit import kit
        import control, pin_gate
        k = kit(); control.set_admin_password(k.app, "Right#Pass99"); pin_gate.set_pin(k.store, "482915"); k.server.start(); U = "http://127.0.0.1:%d/admin" % k.server.httpd.server_address[1]
        own = k.store.one("SELECT username FROM users WHERE role='owner'")["username"]
        b = await p.chromium.launch(executable_path=H.CHROME if hasattr(H, "CHROME") else None) if hasattr(H, "CHROME") else await p.chromium.launch(channel=None, executable_path=next(x for x in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if os.path.exists(x)))
        pg = await b.new_page(viewport={"width": 390, "height": 800}); await pg.goto(U); await pg.wait_for_timeout(900)
        check("16 the panel opens on the number pad", await pg.query_selector(".ppad") is not None and not await pg.query_selector("#lp"))
        for c in "111": await pg.click(f".ppad [data-k='{c}']")
        if SH: await pg.screenshot(path=os.path.join(SH, "pin.png"))
        for c in "111": await pg.click(f".ppad [data-k='{c}']")
        await pg.wait_for_timeout(700); check("17 a wrong number is said, the dots empty", "غير صحيح" in await pg.inner_text("#pe") and not await pg.query_selector(".pdots .on"))
        await pg.keyboard.type("482915"); await pg.wait_for_timeout(900); check("18 the right one opens the user name and password", await pg.query_selector("#lp") is not None)
        await pg.fill("#lu", own); await pg.fill("#lp", "Right#Pass99"); await pg.click("#lf .btn"); await pg.wait_for_timeout(1200); check("19 and in", await pg.query_selector("#out") is not None); await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
