"""Dec 2026: the daily count is a must — a new day's shift opens only after the day before it was closed (stocktake →
drawer → «إقفال اليوم»). In an emergency the manager's password opens it, and the owner is told."""
import asyncio, datetime as dt, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
s = core.Store("demo", tempfile.mkdtemp())
own = s.login("owner", "123456")["id"]
y = (dt.date.today() - dt.timedelta(days=1)).isoformat()
check("1 a brand-new shop (no day before): the shift opens", ops.open_shift(s, own, 0) and True)
ops.close_shift(s, own, 0)
s.db.execute("UPDATE shifts SET opened_at=?, closed_at=?", (y + " 09:00:00", y + " 22:00:00")); s.db.commit()
try:
    ops.open_shift(s, own, 0); check("2 yesterday not closed: today's shift refused", False)
except core.GoldError as e:
    check("2 yesterday not closed: today's shift refused, saying which day and what to do", y in str(e) and "إقفال اليوم" in str(e) and ops.UNCLOSED in str(e), e)
try:
    ops.open_shift(s, own, 0, "wrong-pass"); check("3 a wrong manager password: refused", False)
except core.GoldError as e:
    check("3 a wrong manager password: refused", "غير صحيحة" in str(e), e)
sh = ops.open_shift(s, own, 5000, "123456")
n = s.one("SELECT title, body FROM notifications WHERE kind='shift' ORDER BY id DESC LIMIT 1")
check("4 the manager's password opens it in an emergency, and the owner is told", sh and sh["opening_cash"] == 5000 and y in n["title"], n)
ops.close_shift(s, own, 5000)
s.db.execute("DELETE FROM shifts WHERE substr(opened_at,1,10)=?", (dt.date.today().isoformat(),)); s.db.commit()
s.set_setting("closed_day", y)
check("5 yesterday closed: today's shift opens normally", ops.open_shift(s, own, 0) and True)
ops.close_shift(s, own, 0)
s.db.execute("DELETE FROM shifts WHERE substr(opened_at,1,10)=?", (dt.date.today().isoformat(),)); s.set_setting("closed_day", None); s.db.commit()
s.set_setting("features_off", ["count"]); s.db.commit()
check("6 a shop that switched the daily count off: not held", ops.day_unclosed(s) == "")
s.set_setting("features_off", []); s.db.commit()
check("7 two shifts in one day: the second one is not held by today", ops.day_unclosed(s) == y)

# the screen: the refusal asks for the manager's password, which opens the shift
import pos_harness as H
from playwright.async_api import async_playwright
app, api = H.make_app(shift=False); s2 = app.store
o2 = s2.one("SELECT id FROM users WHERE username='owner'")["id"]
ops.open_shift(s2, o2, 0); ops.close_shift(s2, o2, 0)
s2.db.execute("UPDATE shifts SET opened_at=?, closed_at=?", (y + " 09:00:00", y + " 22:00:00")); s2.db.commit()


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(800)
        await pg.fill('#tlC-sale', '1000'); await pg.click('#tlock-sale .btn.gold'); await pg.wait_for_timeout(800)
        t = await pg.inner_text('#modal')
        check("8 the cashier: «اليوم اللي قبل ما انقفل» with a box for the manager's password", 'ما انقفل' in t and await pg.evaluate("!!$('shPw')"), t)
        await pg.fill('#shPw', '123456'); await pg.click('#shPwOk'); await pg.wait_for_timeout(1000)
        check("9 the password opens the shift and the cashier", ops.current_shift(s2, o2) and not await pg.evaluate("$('tlock-sale').classList.contains('on')"))
        check("10 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
