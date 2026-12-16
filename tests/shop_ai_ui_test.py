"""Dec 2026: the assistant screen, the reports screen, the invoices day arrows and the new piece by voice — in the real
program screen. The model is a stand-in; the cards come from the program's own tools, and the actions (confirm with a
password, close the day inside the chat with the stocktake's scans) run against the program for real."""
import asyncio, datetime as dt, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import ops, shop_ai
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 4")]
i1 = s.create_sale(own, [{"code": codes[0]}], "محمد أحمد علي", "777111222")
T = shop_ai.ShopAssistant(s, app.lock, None)
SCRIPT = {}
def fake_ask(message, context=None):
    with app.lock:
        cards = [c for c in (T.tool(n, a)[1] for n, a in SCRIPT.get(message, [])) if c]
    return {"ok": True, "data": {"text": "تفضل: " + message, "cards": cards}}
api.assistant_ask = fake_ask
today = dt.date.today().isoformat()
SCRIPT.update({
    "فواتير محمد": [("find_invoices", {"customer": "محمد احمد"}), ("customer_account", {"name_or_phone": "محمد"})],
    "كم بعنا": [("sales_report", {"date_from": today[:8] + "01", "date_to": today})],
    "كيف أسكر الوردية": [("guide", {"topic": "كيف أسكر الوردية"})],
    "ليلي": [("set_theme", {"mode": "dark"})],
    "فراغ يسار": [("adjust_print", {"move_right_mm": -1.5})],
    "سعر": [("set_prices", {"k21_sell": 61234, "k21_buy": 60234})],
    "نقفل اليوم": [("close_day_flow", {})],
})

async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        check('1 the assistant button is in the menu for the owner', await pg.evaluate("$('navAI').style.display!=='none'"))
        await pg.click('#navAI'); await pg.wait_for_timeout(500)
        html = await pg.inner_html('#v-ai')
        emo = re.findall(r'[\U0001F300-\U0001FAFF☀-⛿✀-➿]', html)
        check('2 a welcome with suggestions, a big microphone, no emoji, no «site conversations»',
              await pg.evaluate("document.querySelectorAll('.ai-sug').length") == 6 and await pg.evaluate("!!$('aiMic')") and not [e for e in emo if e not in '✓'] and 'آخر محادثات الموقع' not in html, emo)
        async def ask(q):
            await pg.fill('#aiIn', q); await pg.press('#aiIn', 'Enter'); await pg.wait_for_timeout(600)
        await ask("فواتير محمد")
        check('3 the question shows, the answer shows, then the invoice card with open/print/WhatsApp and the customer card',
              await pg.evaluate("document.querySelectorAll('.ai-msg.u').length") == 1 and 'فتح' in await pg.inner_text('.ai-cards') and 'واتساب' in await pg.inner_text('.ai-cards')
              and 'كشف الحساب' in await pg.inner_text('.ai-cards'))
        await ask("كم بعنا")
        check('4 figures: grams, amount, invoices, scrap and the change against the period before', 'الجرامات المباعة' in await pg.inner_text('.ai-cards >> nth=-1') and re.search('عن قبل|جديد', await pg.inner_text('.ai-cards >> nth=-1')))
        await ask("كيف أسكر الوردية")
        check('5 how-to: numbered steps and a button to open the screen', await pg.evaluate("document.querySelectorAll('.ai-steps li').length") >= 4 and 'افتح الشاشة' in await pg.inner_text('.ai-cards >> nth=-1'))
        await ask("ليلي")
        check('6 «night mode» switches the look at once', await pg.evaluate("document.documentElement.classList.contains('dark')"))
        await ask("فراغ يسار")
        o = await pg.evaluate("invGet()")
        check('7 «more space on the left»: printing moves 1.5 mm left and a test sheet is offered', o['dx'] == -1.5 and 'ورقة تجريبية' in await pg.inner_text('.ai-cards >> nth=-1'), o)
        await ask("سعر")
        card = pg.locator('.ai-act').last
        await card.locator('input[type=password]').fill('wrong'); await card.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(500)
        check('8 a confirm card with the password: a wrong one changes nothing', (s.current_prices() or {}).get('k21_sell') != 61234)
        await card.locator('input[type=password]').fill('123456'); await card.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(600)
        check('9 the right password sets the prices and says so in the chat', s.current_prices()['k21_sell'] == 61234 and 'اعتمدت أسعار اليوم' in await pg.inner_text('#aiFeed'))
        # close the day, all inside the chat
        await ask("نقفل اليوم")
        wiz = pg.locator('.ai-wiz').last
        await wiz.locator('input[type=password]').first.fill('123456'); await wiz.locator('.ai-btn.gold').first.click(); await pg.wait_for_timeout(700)
        left = [x["code"] for x in s.q("SELECT code FROM pieces WHERE status IN ('available','reserved')")]
        for c in left:
            await wiz.locator('.ai-scan input').fill(c); await wiz.locator('.ai-scan input').press('Enter'); await pg.wait_for_timeout(120)
        txt = await wiz.inner_text()
        check('10 the stocktake starts with the password and the reader\'s scans count up in the chat', ('%d من %d' % (len(left), len(left))) in txt, txt[:200])
        await wiz.locator('.ai-scan .ai-btn').click(); await pg.wait_for_timeout(1200)
        txt = await wiz.inner_text()
        check('11 finishing moves to step 2: the drawer, with what it should hold', 'المتوقع في الدرج' in txt, txt[:300])
        await wiz.locator('input[type=number]').fill('0'); await wiz.locator('input[type=password]').fill('123456'); await wiz.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(1000)
        await wiz.locator('input[type=password]').fill('123456'); await wiz.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(1200)
        txt = await pg.inner_text('#aiFeed')
        check('12 the shift closes, then the day closes with its report — all in the chat', 'انقفل اليوم' in txt and not ops.current_shift(s, own), txt[-300:])
        await pg.click("text=محادثة جديدة"); await pg.wait_for_timeout(300)
        check('13 «new conversation» clears it back to the welcome', await pg.evaluate("!!document.querySelector('.ai-empty')"))
        # reports
        await pg.evaluate("go('dash')"); await pg.wait_for_timeout(900)
        t0 = await pg.inner_text('#rpT')
        check('14 reports open on today with figures and the change', 'اليوم' in t0 and 'الجرامات المباعة' in await pg.inner_text('#stats'), t0)
        await pg.click("#rpP span[data-v=month]"); await pg.wait_for_timeout(700)
        check('15 a month: a bar per day and the log day by day', await pg.evaluate("document.querySelectorAll('#rpChart div').length") >= 1 and 'يوم بيوم' in await pg.inner_text('#rpLogT'))
        await pg.click(".rp-nav .rp-ar >> nth=0"); await pg.wait_for_timeout(600)
        t1 = await pg.inner_text('#rpT')
        await pg.click("#rpP span[data-v=year]"); await pg.wait_for_timeout(600)
        check('16 the arrows go to the month before, and a year shows month by month', t1 != t0 and 'شهر بشهر' in await pg.inner_text('#rpLogT'), (t0, t1))
        check('17 the restock box: grams against 300 with a bar', '300' in (await pg.inner_text('#restockBox')).replace('٬', '').replace(',', ''))
        # invoices arrows
        await pg.evaluate("go('inv')"); await pg.wait_for_timeout(500)
        await pg.click("button[title='اليوم السابق']"); await pg.wait_for_timeout(300)
        d1 = await pg.input_value('#iday')
        await pg.click("button[title='اليوم السابق']"); await pg.wait_for_timeout(300)
        d2 = await pg.input_value('#iday')
        check('18 the invoices arrows step day by day', d1 == today and d2 == (dt.date.today() - dt.timedelta(days=1)).isoformat(), (d1, d2))
        # new piece by voice
        await pg.evaluate("go('pieces')"); await pg.wait_for_timeout(400)
        await pg.evaluate("openAddPiece()"); await pg.wait_for_timeout(400)
        await pg.evaluate("$('ap_ti').value='حلق على شكل هلال وزنه 4.5 جرام';apVoice($('ap_ti').value)"); await pg.wait_for_timeout(150)
        k = await pg.evaluate("APK"); w = await pg.input_value('#ap_w'); t = await pg.input_value('#ap_ti')
        check('19 «حلق على شكل هلال وزنه 4.5 جرام»: kind حلق, weight 4.5, name without the weight', k == 'حلق' and w == '4.5' and 'هلال' in t and 'جرام' not in t, (k, w, t))
        for said, kind in (("طقم الوردة مع الحزام", "طقم"), ("خاتم فص ناعم", "خاتم"), ("الأساور المبرومة", "أسورة"), ("سلسلة جنزير", "سلسلة")):
            got = await pg.evaluate("kindFromText(%s)" % json.dumps(said))
            check('20 «%s» → %s' % (said, kind), got == kind, got)
        check('21 no page errors', not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
