"""Dec 2026: the fast count. Loaded once, each label counted on the screen at once and saved in the background; labels can
come one after another without waiting; a label counted before flashes red with its first time and is never counted
again; a sold or unknown label stops the count until confirmed, and the owner is told; the report keeps the alerts."""
import asyncio, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
owner = s.one("SELECT id FROM users WHERE username='owner'")["id"]
br = s.branches()[0]["id"]
for k in range(120):                     # a real-size shelf
    s.add_piece(owner, ["خاتم", "سلسلة", "حلق", "أسورة"][k % 4], 21, round(1.5 + k * .1, 2), "gram", 3000, br, "new", None, "", True, "", [])
sold = s.one("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 1")["code"]
s.create_sale(owner, [{"code": sold}], "سالم أحمد", "")
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status IN ('available','reserved') ORDER BY code")]
SHOTS = os.environ.get("SHOTS", "")


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("go('count')"); await pg.wait_for_timeout(700)
        await pg.evaluate("startCount()"); await pg.wait_for_timeout(1500)
        check("1 the count opens on the big board: big number, big bar, a bar per kind, the missing", await pg.evaluate("!!$('fcN')&&!!$('fcBar')&&!!$('fcCats')&&!!$('fcMiss')")
              and await pg.inner_text('#fcOf') == 'من %d قطعة' % len(codes), await pg.evaluate("$('fcOf')&&$('fcOf').textContent"))
        await pg.mouse.click(5, 300)                         # the focus nowhere in particular
        t0 = time.time()
        for i, c in enumerate(codes[:100]):                  # the reader, label after label, no waiting between them
            txt = ("https://almshrqigold.com/p/" + c) if i % 3 == 0 else ("HTTPS://ALMSHRQIGOLD.COM/P/" + c) if i % 3 == 1 else c
            await pg.keyboard.type(txt, delay=0); await pg.keyboard.press('Enter')
        took = time.time() - t0
        await pg.wait_for_timeout(1500)
        check("2 100 labels one after another (codes and QR links, any letter case): all 100 counted on the screen", await pg.inner_text('#fcN') == '100', await pg.inner_text('#fcN'))
        print("   (100 scans typed in %.1fs)" % took)
        st = ops.stocktake_get(s, s.one("SELECT id FROM stocktakes WHERE status='open'")["id"])
        check("3 ...and all 100 saved in the background", st["found_n"] == 100, st["found_n"])
        if SHOTS: await pg.screenshot(path=os.path.join(SHOTS, "fc_board.png"))
        await pg.keyboard.type(codes[5], delay=0); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(120)
        fl = await pg.evaluate("[$('fcFlash').className, $('fcFlash').innerText]")
        if SHOTS: await pg.screenshot(path=os.path.join(SHOTS, "fc_red.png"))
        check("4 a label counted before: the screen flashes red «انمسحت» with the time it was first counted", 'r' in fl[0] and 'انمسحت' in fl[1] and 'من قبل الساعة' in fl[1], fl)
        await pg.wait_for_timeout(1200)
        check("5 ...and it is not counted again (no count of repeats anywhere)", await pg.inner_text('#fcN') == '100' and 'مكرر' not in await pg.inner_text('#countBox'))
        await pg.keyboard.type(codes[100], delay=0); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(100)
        check("6 the next new label goes straight on: green, counted", 'g' in await pg.evaluate("$('fcFlash').className") and await pg.inner_text('#fcN') == '101')
        await pg.keyboard.type(sold, delay=0); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(900)
        if SHOTS: await pg.screenshot(path=os.path.join(SHOTS, "fc_stop.png"))
        txt = await pg.inner_text('#fcStop')
        check("7 a sold piece's label: everything stops — who, when, which invoice", await pg.evaluate("$('fcStop').classList.contains('on')") and 'ملصق قطعة مباعة' in txt
              and 'سالم أحمد' in txt and 'فاتورة' in txt, txt)
        await pg.keyboard.type(codes[101], delay=0); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(300)
        check("8 while stopped, more scans (and the reader's Enter) don't count and don't close it", await pg.inner_text('#fcN') == '101' and await pg.evaluate("$('fcStop').classList.contains('on')"))
        await pg.click('#fcStop .btn'); await pg.wait_for_timeout(300)
        await pg.keyboard.type(codes[101], delay=0); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(1500)
        check("9 confirmed: the count goes on", await pg.inner_text('#fcN') == '102' and await pg.inner_text('#fcAl') == '1')
        n = s.one("SELECT title, body FROM notifications WHERE kind='count_alert' ORDER BY id DESC LIMIT 1")
        check("10 the owner is told (Telegram notice) with the invoice", n and 'مباعة' in n["title"] and sold in n["body"], n)
        await pg.keyboard.type('ZZ999999', delay=0); await pg.keyboard.press('Enter'); await pg.wait_for_timeout(900)
        check("11 a label not in the program at all: the same stop", 'غير مسجل' in await pg.inner_text('#fcStop'))
        await pg.click('#fcStop .btn'); await pg.wait_for_timeout(300)
        # the screen closes and opens again (a restart): nothing lost
        await pg.evaluate("FC=null;COUNT=null;loadCount()"); await pg.wait_for_timeout(1500)
        check("12 reopened: the 102 counted and the 2 alerts are still there", await pg.inner_text('#fcN') == '102' and await pg.inner_text('#fcAl') == '2')
        await pg.evaluate("closeCount()"); await pg.wait_for_timeout(1500)
        r = s.one("SELECT result FROM stocktakes ORDER BY started_at DESC LIMIT 1")["result"]
        import json
        r = json.loads(r)
        check("13 the report: 102 found, the rest missing, the two alerts kept", r["found_n"] == 102 and len(r["missing"]) == len(codes) - 102 and len(r["extra"]) == 2, (r["found_n"], len(r["extra"])))
        check("14 no page errors", not errs, errs)
        await b.close()

asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
