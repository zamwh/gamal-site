"""2 Jan 2027: the first cashier's screen over the new accounts (posDraw in ui/index.html): an amount for each piece, hold, take out, customer, longer, exchange, pay; in real Chrome."""
import asyncio, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
from pos_harness import make_app, open_ui
from playwright.async_api import async_playwright
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:500],)), flush=True)


app, api = make_app(False); s = app.store; s._quiet = True; api.login("owner", "123456")
assert api.book_do("golive", {"usd": 1600, "sar": 420, "price": 300000, "buy": 290000, "open": {"safe:YER": 5000000, "scrap:g21": 100}})["ok"]; assert api.shift_open({"YER": 0})["ok"]


async def main():
    async with async_playwright() as p:
        b, L, err = await open_ui(p, api, viewport=(1366, 800)); L.set_default_timeout(9000); ev, W = L.evaluate, L.wait_for_timeout
        cs = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' LIMIT 3")]; bill = "[BK.count(),CART.length,$('ctotal').textContent]"
        async def add(c): await L.fill("#scan", c); await L.press("#scan", "Enter"); await W(700)
        await add(cs[0]); await L.click("#pgrid .pcd:has-text('%s')" % cs[1]); await W(700); check("1 by its number and by its picture", await ev("BK.count()") == 2 and await L.is_disabled("#sellBtn"), await ev(bill))
        await L.press("#scan", "Enter"); await L.keyboard.type("44000000", delay=90); await L.keyboard.press("Enter"); await L.keyboard.type("28000000", delay=90); check("2 Enter goes from one amount to the next, and the total is theirs", await ev(bill) == [2, 2, "72,000,000"] and not await L.is_disabled("#sellBtn"), await ev(bill))
        await L.keyboard.press("F4"); await W(200); check("3 put aside", await ev("[BK.count(),$('heldN').textContent]") == [0, "1"]); await L.keyboard.press("F5"); await L.click(".bk-ov [data-o]"); await W(300); check("4 and back with its amounts", await ev(bill) == [2, 2, "72,000,000"], await ev(bill))
        await L.click("#rmBtn"); await L.fill("#scan", cs[1]); await L.press("#scan", "Enter"); await W(300); await L.click("#rmYes"); await W(300); check("5 «إزالة قطعة» takes that one out", await ev(bill) == [1, 1, "44,000,000"], await ev(bill))
        await L.keyboard.press("F3"); await L.wait_for_selector("#pcAdd"); await W(400); await L.fill("#pcN", "حسن علي"); await L.fill("#pcP", "773334444"); await W(200); await L.click("#pcAdd"); await W(1500); check("6 a new customer from the bill", await ev("[BK.bill().n,$('custLbl').textContent]") == ["حسن علي", "حسن علي"] and s.one("SELECT 1 FROM customers WHERE phone='773334444'"))
        await L.click("[data-rz='0']"); await L.click("#lL"); await L.fill("#lG", "1"); await L.click("#lY"); await W(300); check("7 longer, and its amount stays", await ev("[BK.bill().items[0].rz,BK.bill().items[0].price]") == [1, 44000000])
        await L.click("#trChip"); await L.fill("#aW", "10"); await L.click("#aY"); await W(300); check("8 the customer's scrap off the bill", await L.inner_text("#ctotal") == "41,100,000", await L.inner_text("#ctotal"))
        await L.keyboard.press("F2"); await W(400); check("9 the payment in its own window, his name already there", await L.input_value("#sqN") == "حسن علي" and await L.input_value("#sP [data-a]") == "41,100,000"); await L.keyboard.press("F2"); await W(200); check("10 F2 again opens no second one", await L.locator(".bk-ov").count() == 1)
        await L.click("#sG"); await W(3500); i = s.one("SELECT number, total FROM invoices ORDER BY rowid DESC LIMIT 1"); check("11 sold, the bill is empty and the piece left the pictures", i["total"] == 41100000 and await ev("BK.count()") == 0 and cs[0] not in await L.inner_text("#pgrid"), i); await ev("closeModal()")
        await L.keyboard.press("F8"); await L.fill("#aI", s.scan_of(s.setting("secret"), i["number"])); await L.click("#aY"); await L.click("#aL [data-i]"); await W(300); await add(cs[2]); await L.fill("[data-pv='0']", "60000000"); check("12 an exchange", await ev("BK.left()") == 60000000 - 149.6 * 300000, await ev("BK.left()"))
        await L.click(".acts4 .red"); await W(300); check("13 the whole bill cancelled", await ev("[BK.count(),BK.bill().ex.length,$('ctotal').textContent]") == [0, 0, "0"])
        await ev("go('pieces')"); await W(300); await ev("go('sale')"); await W(1200); check("14 the same page every time", await ev("[document.querySelector('.view.on').id,$('mainv').className]") == ["v-sale", "fit"]); await ev("go('bbuy')"); await W(900); check("15 buying stays where it was", await L.locator("#v-bk.on #bL").count() == 1)
        check("16 no page errors", not err, err); await b.close()

asyncio.run(main()); print("SUMMARY %d / %d" % (OK, N)); sys.exit(0 if OK == N else 1)
