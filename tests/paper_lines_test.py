"""31 Dec 2026, from the shop: the site could not draw a phone sale's invoice (500): the laptop that prints sends its picture; the seller's name over the
customer's signature; paid, left and the days on a credit sale; a square X on every window, on the phone and in the program."""
import asyncio, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import numpy as np
import core, desk, desk_print, invoice_link, invoice_render as R, pos_sync, sync_client, app as A_
from pos_harness import make_app, open_ui
from till_ui_help import free
from web import Server, LIMITS
from playwright.async_api import async_playwright
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:900],)), flush=True)


# ---- the paper itself
IT = [{"description": "خاتم", "code": "D000009", "weight": 5, "karat": 21, "line_total": 317500}]
INV = {"number": "DKS000002", "kind": "sale", "created_at": "2026-12-31 22:21:00", "customer_name": "علي", "customer_phone": "", "total": 317500, "words": "", "items": IT}
dark = lambda im, x0, y0, x1, y1: np.asarray(im.convert("L"))[y0:y1, x0:x1] < 170
one = lambda **k: R.render(dict(INV, **k), 300, ("customer",))[0]
np.random.seed(1)
old, new, cr = one(), one(user_name="محمد علي"), one(user_name="محمد علي", debt_rest=217500, debt_days=30)
box = lambda im, d=0: dark(im, 38, 1366 + d, 474, 1636 + d)
check("1 the signature box is the same, dot for dot, a little lower", (box(new, R.SIGN_DOWN)[60:] == box(old)[60:]).all() and not dark(new, 60, 1428, 440, 1430).any())
check("2 it stays inside the paper's frame", not dark(new, 40, 1694, 474, 1700).any() and (dark(new, 38, 1700, 474, 1754) == dark(old, 38, 1700, 474, 1754)).all())
check("3 the seller's name is over it, in clear letters", dark(new, 46, 1370, 466, 1426).sum() > 1500)
check("4 no credit: the thanks stay where they were", (dark(new, 886, 1366, 1722, 1700) == dark(old, 886, 1366, 1722, 1700)).all())
check("5 credit: the thanks come down as they are, three boxes are over them", (dark(cr, 886, 1420 + R.THANKS_DOWN, 1722, 1570 + R.THANKS_DOWN) == dark(old, 886, 1420, 1722, 1570)).all() and all(dark(cr, x, 1424, x + 230, 1484).sum() > 900 for x in (912, 1186, 1460)))
big = one(user_name="عبدالرحمن محمد عبدالله الصالحي المرادي", debt_rest=123456789, total=987654321, debt_days=365)
check("6 long names and large amounts stay between the stamp and the contact box", not dark(big, 1708, 1380, 1722, 1490).any() and not dark(big, 886, 1380, 893, 1490).any() and not dark(big, 20 + 12, 1370, 44, 1426).any())
SAID = []
put = R._Page.put
R._Page.put = lambda self, s, *a, **k: (SAID.append(str(s)), put(self, s, *a, **k))[1]
def said(**k): SAID.clear(); one(**k); return [x for i, x in enumerate(SAID) if x.startswith("البائع") or x in ("المدفوع", "الباقي", "مهلة السداد") or SAID[max(0, i - 1)] in ("المدفوع", "الباقي", "مهلة السداد")]
check("7 the words", said(user_name="سامي", debt_rest=217500, debt_days=30) == ["البائع: سامي", "المدفوع", "100,000", "الباقي", "217,500", "مهلة السداد", "30 يوم"], SAID)
check("8 no days given: they aren't mentioned; days in good Arabic", said(debt_rest=17500, debt_days=0) == ["المدفوع", "300,000", "الباقي", "17,500"] and said(debt_rest=1, debt_days=7)[-1] == "7 أيام" and said(debt_rest=1, debt_days=2)[-1] == "يومين" and said() == [], SAID)
R._Page.put = put

for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % PORT
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
for q in (s, S): q.db.execute("UPDATE pieces SET status='inactive'"); q.db.commit()
s._quiet = True; api.login("owner", "123456"); s.create_user("sami", "سامي", "seller", "123456", br)
P_ = [s.add_piece(o, "خاتم", 21, 5 + i, "gram", 3000, br, title="خاتم %d" % i)["code"] for i in range(6)]
assert api.desk_do("on")["ok"]
for _ in range(6): sync_client.run_once(s, lock=app.lock)
OUT = []
A_.Api.print_invoice = lambda self, no, opts=None: (OUT.append(no), {"ok": True, "data": True})[1]
SHOT = os.environ.get("SHOTS")


async def main():
    async with async_playwright() as p:
        b, L, perr = await open_ui(p, api, viewport=(1366, 800))
        c = await b.new_context(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True); g = await c.new_page(); errs = []
        g.on("pageerror", lambda e: errs.append(str(e))); g.on("dialog", lambda x: asyncio.ensure_future(x.accept()))
        async def shot(x, n):
            if SHOT: await x.screenshot(path=SHOT + "/" + n + ".png")
        await g.goto(URL + "/cashier"); await g.fill("#u", "sami"); await g.fill("#p", "123456"); await g.click("#f button"); await g.wait_for_timeout(700)
        w = (await asyncio.to_thread(api.desk_state))["data"]["live"]["wait"]; assert (await asyncio.to_thread(api.desk_do, "dev_ok", {"id": w[-1]["id"]}))["ok"]
        await g.wait_for_timeout(3200); await g.fill("#oc", "0"); await g.click("#v .b.g"); await g.wait_for_timeout(700)
        async def sale(code, name, credit=False):
            await g.fill("#sc", code); await g.press("#sc", "Enter"); await g.wait_for_timeout(400); await g.fill("#cn", name)
            if credit: await g.fill("#ph", "773000222"); await g.check("#cr"); await g.fill("#cp", "20000"); await g.fill("#cd", "15")
            await g.click("#ok"); await g.wait_for_timeout(1200)
        # the site can't draw, and no laptop is there
        real = desk.paper
        def broken(*a): raise ImportError("cannot import name '_imaging'")
        desk.paper = broken
        await sale(P_[0], "علي أحمد"); no = S.one("SELECT number n FROM invoices WHERE desk IS NOT NULL ORDER BY rowid DESC LIMIT 1")["n"]
        check("9 no picture yet: he isn't told of a failure at once", "تجهز" in await g.inner_text(".ov .pg"), await g.inner_text(".ov"))
        PR = desk_print.Printer(app, force=True); PR.start()
        for _ in range(60):
            await g.wait_for_timeout(300)
            if await g.locator(".ov .pg img").count(): break
        check("10 the laptop prints it and its picture appears on the phone", OUT == [no] and await g.locator(".ov .pg img").count() == 1 and await g.evaluate("document.querySelector('.ov .pg img').naturalWidth") > 1000, (OUT, await g.inner_text(".ov"))); await shot(g, "phone_sale")
        x = await g.evaluate("(()=>{const m=document.querySelector('.ov .mx').getBoundingClientRect(),h=document.querySelector('.ov h2').getBoundingClientRect();return [m.width,m.height,m.left,h.left,m.right,h.top]})()")
        check("11 the square X is there, large enough for a finger, beside the title", x[0] >= 44 and x[1] >= 44 and x[2] < 60 and x[5] < 120, x)
        await g.click(".ov .mx"); await g.wait_for_timeout(300); check("12 it closes the window", await g.locator(".ov").count() == 0)
        i = s.invoice(no); check("13 the shop's book and the site both know who sold", i["user_name"] == S.invoice(no)["user_name"] == "سامي", (i["user_name"], S.invoice(no)["user_name"]))
        check("14 the customer's link has its file too", (invoice_link.stored_pic(S, no, "pdf") or b"")[:4] == b"%PDF")
        # credit
        await sale(P_[1], "ناصر سعد", True); no = S.one("SELECT number n FROM invoices WHERE desk IS NOT NULL ORDER BY rowid DESC LIMIT 1")["n"]; a, z = s.invoice(no) if s.one("SELECT 1 FROM invoices WHERE number=?", (no,)) else {}, S.invoice(no)
        for _ in range(60):
            await g.wait_for_timeout(300)
            if await g.locator(".ov .pg img").count(): break
        a = s.invoice(no); check("15 the credit is told the same on both", a["debt_rest"] == z["debt_rest"] == z["total"] - 20000 and a["debt_days"] == z["debt_days"] == 15, (a.get("debt_days"), z.get("debt_days")))
        for _ in range(40):
            if invoice_link.stored_pic(S, z["debt_voucher"]): break
            await g.wait_for_timeout(300)
        await g.click("[data-db]"); await g.wait_for_timeout(1500); check("16 the debt paper's picture came with it", await g.locator(".ov >> nth=-1 >> .pg img").count() == 1, await g.locator(".ov").last.inner_text())
        await g.locator(".ov .mx").last.click(); check("17 the X closes the top window only", await g.locator(".ov").count() == 1); await g.click(".ov .mx")
        # nobody has it: the reason is on the screen
        PR.off = True; os.remove(invoice_link.pic_path(S, no)); desk._PAPERS.clear(); await g.click("#n [data-t=inv]"); await g.wait_for_timeout(700); await g.locator("#il .ln").filter(has_text="ناصر").first.click(); await g.wait_for_timeout(1200)
        t = await g.locator(".ov").last.inner_text(); check("18 the reason can be read from a photo of his screen", "500" in t and "ImportError paper_lines_test.py" in t, t); await shot(g, "phone_why"); await g.locator(".ov .mx").last.click()
        desk.paper = real; desk._PAPERS.clear(); q = desk.paper_piece(site, {"id": S.one("SELECT desk d FROM shifts WHERE desk IS NOT NULL")["d"]}, no, 0, 0); check("19 a site that can draw draws it itself", q[0][:4] == b"\x89PNG" and q[1] > 40000)
        f = invoice_link.pic_path(S, no); open(f, "wb").write(b"\x89PNG\r\n\x1a\nold"); os.utime(f, (1e9, 1e9)); check("20 an older file with the same number is never shown", desk._sent_picture(S, no) is None)
        try: desk.pos(site, {"op": "pic", "key": KEY, "d": {"no": "DS000001", "png": "x"}}); ok = False
        except core.GoldError: ok = True
        try: desk.pos(site, {"op": "pic", "key": "wrong", "d": {"no": no, "png": "x"}}); ok = False
        except Exception: pass
        check("21 a picture is taken only for a seller's paper, and only with the shop's key", ok)
        check("22 no page errors on the phone", not errs, errs)
        # ---- the program
        E = L.evaluate; vis = lambda: E("document.getElementById('mbg').style.display==='flex'")
        n = 0
        for f in ("userMenu()", "openAddPiece()", "openAddSet()", "editCustomer('','')", "editSupplier()", "showHeld()", "scrapModal()", "openNotifs&&openNotifs()"):
            try: await E(f)
            except Exception as e: print("     skipped", f, str(e)[:80]); continue
            await L.wait_for_timeout(250)
            if not await vis(): print("     no window", f); continue
            r = await E("(()=>{const m=document.querySelector('#modal .mx').getBoundingClientRect(),w=document.getElementById('modal').getBoundingClientRect(),h=document.querySelector('#modal h2').getBoundingClientRect(),e=document.elementFromPoint(m.left+22,m.top+22);return [m.width,m.left-w.left,m.top-w.top,!!e.closest('.mx')]})()")
            await L.click("#modal .mx"); await L.wait_for_timeout(100); n += r[0] == 44 and 0 < r[1] < 40 and 0 < r[2] < 40 and r[3] and not await vis()
        check("23 the program's windows: the X in the corner, it closes", n >= 6, n)
        await E("openAddPiece()"); await L.wait_for_timeout(400); await shot(L, "pc_day")
        await E("document.getElementById('modal').scrollTop=9999"); check("24 it stays in sight in a long window", await E("(()=>{const m=document.querySelector('#modal .mx').getBoundingClientRect(),w=document.getElementById('modal').getBoundingClientRect();return m.top>=w.top-1&&m.top<w.top+60})()")); await L.click("#modal .mx")
        r = await E("(async()=>{const k=PYA.shift_open;PYA.shift_open=async()=>({ok:false,error:'يوجد جرد مفتوح'});const p=shiftOpen0(0);await new Promise(r=>setTimeout(r,150));document.querySelector('#modal .mx').click();const v=await Promise.race([p,new Promise(r=>setTimeout(()=>r('hang'),500))]);PYA.shift_open=k;return v})()") if await E("typeof shiftOpen0==='function'") else False
        check("25 a window that waits for an answer gets «no» from the X", r is False, r)
        await E("CART=[{code:'X',tit:'x'}];rmMode(true);modal('<h2>إزالة</h2><button class=\"btn\" onclick=\"closeModal();rmMode(false)\">تراجع، اتركها</button>')"); await L.click("#modal .mx"); check("26 and one with something to undo undoes it", await E("RMODE") is False and not await vis())
        await E("CART=[];modal('<h2>س</h2><button class=\"btn red\" onclick=\"window.BAD=1\">إلغاء الفاتورة</button>')"); await L.click("#modal .mx"); check("27 the X never presses «إلغاء الفاتورة»", not await E("window.BAD") and not await vis())
        await E("document.documentElement.classList.add('dark');userMenu()"); await L.wait_for_timeout(300); await shot(L, "pc_dark"); await L.click("#modal .mx")
        await E("const d=document.createElement('div');d.innerHTML='<img src=\"data:image/gif;base64,R0lGODlhAQABAAAAACw=\">';woBig(d)"); await L.click(".wo-x"); check("28 the enlarged picture too", await L.locator(".wo-big").count() == 0)
        k = await E("(()=>{const u=USER;USER=null;tlFirst();const n=document.querySelectorAll('#modal .mx').length;USER=u;window._tlF=false;closeModal();return n})()"); check("29 «أي لابتوب هذا؟» must be answered: no X", k == 0)
        check("30 no page errors in the program", not perr, perr)
        await b.close()

asyncio.run(main())
print("SUMMARY %d / %d" % (OK, N)); os._exit(0 if OK == N else 1)
