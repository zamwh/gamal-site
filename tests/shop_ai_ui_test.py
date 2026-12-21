"""Dec 2026: the assistant panel (beside the screens, minimized and back with the conversation kept; invoices by a spoken
date opened in the invoices screen; the customer opened on the customers page; the stocktake and the close-day in the
program's official screens), the reports screen, the invoices day arrows and the new piece by voice — in the real
program screen. The model is a stand-in; the cards come from the program's own tools, and the actions (confirm with a
password, close the day inside the chat with the stocktake's scans) run against the program for real."""
import asyncio, datetime as dt, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import shop_ai
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 4")]
i1 = s.create_sale(own, [{"code": codes[0]}], "محمد أحمد علي", "777111222")
i1 = i1["number"] if isinstance(i1, dict) else i1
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
    "فاتورة محمد اليوم": [("find_invoices", {"customer": "محمد احمد", "date": "%d/%d" % (dt.date.today().day, dt.date.today().month)})],
    "فاتورة محمد قديم": [("find_invoices", {"customer": "محمد احمد", "date": "1/1/2020"})],
    "ابدأ الجرد": [("start_stocktake", {})],
})

async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        check('1 the assistant button is in the menu for the owner', await pg.evaluate("$('navAI').style.display!=='none'"))
        w0 = await pg.evaluate("$('mainv').getBoundingClientRect().width")
        await pg.click('#navAI'); await pg.wait_for_timeout(500)
        w1 = await pg.evaluate("$('mainv').getBoundingClientRect().width")
        dock = await pg.evaluate("(()=>{const d=$('aiDock').getBoundingClientRect(),m=$('mainv').getBoundingClientRect();return {dl:d.left,dr:d.right,ml:m.left,mr:m.right,vis:getComputedStyle($('aiDock')).display}})()")
        check('2 the same menu button opens the panel beside the screen: the screen narrows, nothing is covered',
              dock['vis'] == 'flex' and w1 < w0 - 200 and (dock['dr'] <= dock['ml'] + 1 or dock['dl'] >= dock['mr'] - 1)
              and await pg.evaluate("$('v-sale').classList.contains('on')") and await pg.evaluate("$('navAI').classList.contains('on')"), (w0, w1, dock))
        html = await pg.inner_html('#aiDock')
        emo = re.findall(r'[\U0001F300-\U0001FAFF☀-⛿✀-➿]', html)
        big = await pg.evaluate("[...document.querySelectorAll('.ai-bigb')].map(b=>b.textContent.trim())")
        check('3 welcome: two big buttons (today\'s sales, ask by voice), no «close the day», a microphone, no emoji',
              big == ['مبيعات اليوم', 'اسأل بالصوت'] and await pg.evaluate("!!$('aiMic')") and not [e for e in emo if e not in '✓'] and 'آخر محادثات الموقع' not in html, (big, emo))
        async def ask(q):
            await pg.fill('#aiIn', q); await pg.press('#aiIn', 'Enter'); await pg.wait_for_timeout(600)
        await ask("فواتير محمد")
        check('4 the question shows, the answer shows, then the invoice and the customer cards',
              await pg.evaluate("document.querySelectorAll('.ai-msg.u').length") == 1 and 'افتح الفاتورة' in await pg.inner_text('.ai-cards') and 'واتساب' in await pg.inner_text('.ai-cards')
              and 'افتح حسابه' in await pg.inner_text('.ai-cards'))
        await pg.click('.ai-hb[title^="تصغير"]'); await pg.wait_for_timeout(300)
        hid = await pg.evaluate("getComputedStyle($('aiDock')).display")
        await pg.evaluate("go('pieces')"); await pg.click('#navAI'); await pg.wait_for_timeout(300)
        check('5 minimize hides it; back from another screen, the same conversation is there and that screen stays',
              hid == 'none' and await pg.evaluate("document.querySelectorAll('.ai-msg.u').length") == 1 and await pg.evaluate("$('v-pieces').classList.contains('on')"), hid)
        await ask("فاتورة محمد اليوم")
        last = pg.locator('.ai-cards').last
        t = await last.inner_text()
        check('6 an invoice by a spoken date («d/m»): shown in the chat with its pieces, weight and total', i1 in t and 'جم' in t and 'الإجمالي' in t and 'محمد' in t, t[:300])
        await last.locator('text=افتح الفاتورة').click(); await pg.wait_for_timeout(900)
        check('7 «open the invoice»: the invoices screen opens on it (highlighted) and its window opens; the panel stays',
              await pg.evaluate("$('v-inv').classList.contains('on')") and await pg.input_value('#iq') == i1
              and await pg.evaluate("!!document.querySelector('#invT tr.flash')") and i1 in await pg.inner_text('#modal')
              and await pg.evaluate("getComputedStyle($('aiDock')).display") == 'flex')
        await pg.evaluate("closeModal()")
        await ask("فاتورة محمد قديم")
        t = await pg.locator('.ai-cards').last.inner_text()
        check('8 nothing on that day: says so and shows his nearest invoice', 'أقرب' in t and i1 in t, t[:200])
        await pg.locator('.ai-cards >> nth=0').locator('text=افتح حسابه').click(); await pg.wait_for_timeout(900)
        check('9 «open his account»: the customers page, his details beside the list on the same page (no pop-up window)',
              await pg.evaluate("$('v-cust').classList.contains('on')") and await pg.evaluate("$('cuWrap').classList.contains('open')")
              and 'محمد' in await pg.inner_text('#cuPane') and i1 in await pg.inner_text('#cuPane') and await pg.evaluate("getComputedStyle($('mbg')).display") == 'none')
        await ask("كم بعنا")
        check('10 figures: grams, amount, invoices, scrap and the change against the period before', 'الجرامات المباعة' in await pg.inner_text('.ai-cards >> nth=-1') and re.search('عن قبل|جديد', await pg.inner_text('.ai-cards >> nth=-1')))
        await ask("كيف أسكر الوردية")
        check('11 how-to: numbered steps and a button to open the screen', await pg.evaluate("document.querySelectorAll('.ai-cards')[document.querySelectorAll('.ai-cards').length-1].querySelectorAll('.ai-steps li').length") >= 4 and 'افتح الشاشة' in await pg.inner_text('.ai-cards >> nth=-1'))
        await ask("ليلي")
        check('12 «night mode» switches the look at once', await pg.evaluate("document.documentElement.classList.contains('dark')"))
        await ask("فراغ يسار")
        o = await pg.evaluate("invGet()")
        check('13 «more space on the left»: printing moves 1.5 mm left and a test sheet is offered', o['dx'] == -1.5 and 'ورقة تجريبية' in await pg.inner_text('.ai-cards >> nth=-1'), o)
        await ask("سعر")
        card = pg.locator('.ai-act').last
        await card.locator('input[type=password]').fill('wrong'); await card.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(500)
        check('14 a confirm card with the password: a wrong one changes nothing', (s.current_prices() or {}).get('k21_sell') != 61234)
        await card.locator('input[type=password]').fill('123456'); await card.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(600)
        check('15 the right password sets the prices and says so in the chat', s.current_prices()['k21_sell'] == 61234 and 'اعتمدت أسعار اليوم' in await pg.inner_text('#aiFeed'))
        # the stocktake in its official screen
        await ask("ابدأ الجرد")
        card = pg.locator('.ai-cards').last
        await card.locator('input[type=password]').fill('123456'); await card.locator('.ai-btn.gold').click(); await pg.wait_for_timeout(1200)
        check('16 «start the stocktake»: the password in the chat, then the official stocktake screen opens with it started',
              await pg.evaluate("$('v-count').classList.contains('on')") and s.one("SELECT id FROM stocktakes WHERE status='open'") and await pg.evaluate("!!(FC&&FC.id)"))   # the fast stocktake screen (Dec 2026)
        # close the day in the official window
        await ask("نقفل اليوم")
        await pg.wait_for_timeout(600)
        check('17 «let\'s close the day»: the official close-day window opens, with the steps in the chat',
              await pg.evaluate("getComputedStyle($('mbg')).display") != 'none' and 'إقفال اليوم' in await pg.inner_text('#modal')
              and 'عدّ الدرج' in await pg.inner_text('.ai-cards >> nth=-1'))
        await pg.evaluate("closeModal()")
        await pg.click('.ai-hb[title="محادثة جديدة"]'); await pg.wait_for_timeout(300)
        check('18 «new conversation» clears it back to the welcome', await pg.evaluate("!!document.querySelector('.ai-empty')"))
        # the customers page by itself
        await pg.evaluate("custClose();go('cust')"); await pg.wait_for_timeout(600)
        await pg.click('#custT tr[data-p]'); await pg.wait_for_timeout(700)
        check('19 the customers page: a click on a customer opens him beside the list', await pg.evaluate("$('cuWrap').classList.contains('open')") and await pg.evaluate("!!document.querySelector('#custT tr.sel')"))
        await pg.click('#cuPane .ai-hb[title="إغلاق"]'); await pg.wait_for_timeout(200)
        check('20 closing him goes back to the list', not await pg.evaluate("$('cuWrap').classList.contains('open')"))
        await pg.click('#navAI'); await pg.wait_for_timeout(200)
        # reports
        await pg.evaluate("go('dash')"); await pg.wait_for_timeout(900)
        t0 = await pg.inner_text('#rpT')
        check('21 reports open on today with figures and the change', 'اليوم' in t0 and 'الجرامات المباعة' in await pg.inner_text('#stats'), t0)
        await pg.click("#rpP span[data-v=month]"); await pg.wait_for_timeout(700)
        check('22 a month: a bar per day and the log day by day', await pg.evaluate("document.querySelectorAll('#rpChart div').length") >= 1 and 'يوم بيوم' in await pg.inner_text('#rpLogT'))
        await pg.click(".rp-nav .rp-ar >> nth=0"); await pg.wait_for_timeout(600)
        t1 = await pg.inner_text('#rpT')
        await pg.click("#rpP span[data-v=year]"); await pg.wait_for_timeout(600)
        check('23 the arrows go to the month before, and a year shows month by month', t1 != t0 and 'شهر بشهر' in await pg.inner_text('#rpLogT'), (t0, t1))
        check('24 the restock box: grams against 300 with a bar', '300' in (await pg.inner_text('#restockBox')).replace('٬', '').replace(',', ''))
        # invoices arrows
        await pg.evaluate("go('inv')"); await pg.wait_for_timeout(500)
        await pg.click("button[title='اليوم السابق']"); await pg.wait_for_timeout(300)
        d1 = await pg.input_value('#iday')
        await pg.click("button[title='اليوم السابق']"); await pg.wait_for_timeout(300)
        d2 = await pg.input_value('#iday')
        check('25 the invoices arrows step day by day', d1 == today and d2 == (dt.date.today() - dt.timedelta(days=1)).isoformat(), (d1, d2))
        # new piece by voice
        await pg.evaluate("go('pieces')"); await pg.wait_for_timeout(400)
        await pg.evaluate("openAddPiece()"); await pg.wait_for_timeout(400)
        await pg.evaluate("$('ap_ti').value='حلق على شكل هلال وزنه 4.5 جرام';apVoice($('ap_ti').value)"); await pg.wait_for_timeout(150)
        k = await pg.evaluate("APK"); w = await pg.input_value('#ap_w'); t = await pg.input_value('#ap_ti')
        check('26 «حلق على شكل هلال وزنه 4.5 جرام»: kind حلق, weight 4.5, name without the weight', k == 'حلق' and w == '4.5' and 'هلال' in t and 'جرام' not in t, (k, w, t))
        for said, kind in (("طقم الوردة مع الحزام", "طقم"), ("خاتم فص ناعم", "خاتم"), ("الأساور المبرومة", "أسورة"), ("سلسلة جنزير", "سلسلة")):
            got = await pg.evaluate("kindFromText(%s)" % json.dumps(said))
            check('27 «%s» → %s' % (said, kind), got == kind, got)
        check('28 no page errors', not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
