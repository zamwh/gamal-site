"""Dec 2026: the customer picker at the cashier — the name by voice shows the words while speaking, a line icon (no
emoji), live search by name (same name however it is written, near names), «اعتماد» takes a known customer with his
number, and a new name says «العميل غير مسجل» with «إضافة عميل جديد»."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import ops
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
ops.save_customer(s, own, {"name": "محمد أحمد علي", "phone": "777111222"})
ops.save_customer(s, own, {"name": "فاطمة عبدالله", "phone": "777333444"})
# the microphone stand-in: words grow while «speaking»
said = ["محمد", "محمد احمد", "محمد احمد علي"]
st = {"n": 0}
api.voice_start = lambda *a: {"ok": True, "data": True}
def poll():
    st["n"] += 1
    return {"ok": True, "data": {"text": said[min(len(said) - 1, st["n"] // 3)], "live": True, "ended": False,
                                 "stopped": st["n"] >= 14, "auto": st["n"] >= 14}}
api.voice_poll = poll
api.voice_stop = lambda: {"ok": True, "data": "محمد احمد علي"}

async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(800)
        code = await pg.evaluate("PIECES[0].code")
        await pg.fill('#scan', code); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(400)
        await pg.evaluate("payModal()"); await pg.wait_for_timeout(500)
        html = await pg.inner_html('#modal')
        check('1 the microphone is a drawn icon, no emoji anywhere in the window', '<svg' in html and not any(e in html for e in '🎤🔒📋✓■'), html[:200])
        await pg.click('#modal .micb'); await pg.wait_for_timeout(250)
        early = await pg.input_value('#pcN')
        check('2 while speaking the button turns into a stop button', await pg.evaluate("document.querySelector('#modal .micb').classList.contains('rec')"))
        await pg.wait_for_timeout(1200)
        later = await pg.input_value('#pcN')
        check('3 the words appear in the name box while speaking (live)', early and len(later) > len(early), (early, later))
        hits = await pg.inner_text('#pcList')
        check('4 the list searches by name as the words come: «محمد احمد» finds «محمد أحمد علي» (أ/ا the same)', 'محمد أحمد علي' in hits and 'فاطمة' not in hits, hits)
        await pg.wait_for_timeout(1500)
        check('5 he stops talking: it finishes by itself (no second press) and the final words stay in the box',
              await pg.input_value('#pcN') == 'محمد احمد علي' and not await pg.evaluate("document.querySelector('#modal .micb').classList.contains('rec')"))
        await pg.evaluate("pcConfirm()"); await pg.wait_for_timeout(600)
        check('6 «اعتماد» on a registered name takes the customer with his number, and payment follows',
              await pg.evaluate("$('cp').value") == '777111222' and (await pg.inner_text('#modal')).startswith('الدفع'), await pg.evaluate("[$('cn').value,$('cp').value]"))
        await pg.evaluate("closeModal();setCust('','',true);pickCustomer(true)"); await pg.wait_for_timeout(400)
        await pg.fill('#pcN', 'فاطمه عبد الله'); await pg.wait_for_timeout(200)
        t = await pg.inner_text('#pcList')
        check('7 a near spelling («فاطمه عبد الله») still finds «فاطمة عبدالله» and says it is a near name', 'فاطمة عبدالله' in t and ('اسم قريب' in t or 'نفس الاسم' in t), t)
        await pg.evaluate("pcConfirm()"); await pg.wait_for_timeout(300)
        msg = await pg.inner_text('#pcMsg')
        check('8 «اعتماد» with a near name asks to choose (or go on with the name as said)', 'اختر العميل' in msg, msg)
        await pg.fill('#pcN', 'سالم الحميري'); await pg.wait_for_timeout(200)
        await pg.evaluate("pcConfirm()"); await pg.wait_for_timeout(300)
        msg = await pg.inner_text('#pcMsg')
        check('9 a new name: «العميل غير مسجل» with «إضافة عميل جديد»', 'العميل غير مسجل' in msg and 'إضافة عميل جديد' in msg, msg)
        await pg.fill('#pcP', '771234999'); await pg.click('#pcAdd'); await pg.wait_for_timeout(600)
        c = s.one("SELECT name FROM customers WHERE phone LIKE '%771234999'")
        check('10 adding him saves the customer and puts him on the invoice', c and c["name"] == 'سالم الحميري' and await pg.evaluate("$('cn').value") == 'سالم الحميري', c)
        check('11 no page errors', not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
