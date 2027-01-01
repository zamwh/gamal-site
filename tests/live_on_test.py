"""2 Jan 2027: the real mode opens with the new accounts already on: the server's real book, the shop's computer, its screens, and the opening balances written once.
SHOTS=dir takes pictures."""
import asyncio, os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import core, book, golive, ops, sync_client, pos_sync
from pos_harness import make_app, open_ui
from till_ui_help import free
from web import Server
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:600], flush=True)

# ---- the server: trial → real
D = tempfile.mkdtemp(); demo = core.Store("demo", D); own = demo.login("owner", "123456")["id"]
check("1 the trial itself is not switched on by this", not book.on(demo))
book.post(demo, core.new_id(), "cfg", {"id": own, "name": "x"}, {"cfg": {"usd": 1600, "sar": 420}}, []); demo.set_prices(own, 300000, 290000); demo.db.commit()
class A: pass
a = A(); a.lock = threading.RLock(); a.store = demo; msg, _ = golive.go_live(a)
S = core.Store("live", D)
check("2 the server's real book is on from the start, with the rates and the price", book.on(S) and book.unopened(S) and book.cfg(S) == {"usd": 1600, "sar": 420} and S.current_prices()["k21_sell"] == 300000, book.cfg(S))
check("3 the owner is told what is left to write", "أرصدة البداية" in msg)
S.close(); golive.write_mode(D, "demo"); m, w = golive.refresh_live(demo)
check("4 that empty book is still made again when they come back later (the rates in it are not «work»)", m and not w, (m, w))
# ---- a real book that worked the old way is left alone
d2 = tempfile.mkdtemp(); q = core.Store("live", d2); q.set_setting("book_on", None); q.db.execute("INSERT INTO suppliers (id,name,phone,notes,created_at) VALUES ('s','x','','','2026')"); q.db.commit(); q.close()
check("5 a real book that already worked the old way stays as it is", not book.on(core.Store("live", d2)))

# ---- the shop's computer in the real mode, linked to a real site
site, _ = make_app(False); st = core.Store("live", D); site.store = st; site.mode = "live"
site.server = Server(site, free(), "127.0.0.1"); site.server.start(); URL = "http://127.0.0.1:%d" % site.server.port
app, api = make_app(True); app._sync = None; app.store.close(); home = tempfile.mkdtemp(); app.store = s = core.Store("live", home); app.mode = "live"
from agent import SalesAgent; app.agent = SalesAgent(s, app.lock, None)          # as App.load does
r = api.setup_live("صاحب المحل", "owner", "Strong#2026", [{"name": "جمال المشرقي", "address": "إب"}]); assert r["ok"], r
import hashlib, live_lock
c = sync_client._cfg(s); c["url"] = URL; sync_client._save(s, c)
me = sync_client.computer_id(s.base_dir); live_lock._record(st, me["pid"], hashlib.sha256(me["secret"].encode()).hexdigest(), "SHOP", ""); st.db.commit()
check("6 the shop's computer is on before it ever speaks to the site", book.on(s) and book.unopened(s))
check("7 it links", sync_client.pair_round(s) == "linked")
for _ in range(4): sync_client.run_once(s, timeout=20)
check("8 the rates arrive by themselves", book.cfg(s) == {"usd": 1600, "sar": 420}, book.cfg(s))
assert api.login("owner", "Strong#2026")["ok"]; u = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
s.create_user("ali", "علي", "seller", "123456", br)
SHOT = os.environ.get("SHOTS")
bal = lambda x, k, c="YER": book.bal(x, k, c)

async def ui():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b, g, err = await open_ui(p, api, pw="Strong#2026", viewport=(1366, 900))
        async def shot(n):
            if SHOT: await g.wait_for_timeout(1200); await g.screenshot(path=os.path.join(SHOT, n + ".png"))
        nav = await g.inner_text("#nav")
        check("9 the new menu from the first sign-in", await g.evaluate("BKON") and all(x in nav for x in ("البيع والشراء", "الحسابات", "الخزنة")), nav)
        check("10 and one notice: the opening balances", await g.locator("#v-bk #bkTip").is_visible() and "أرصدة البداية" in await g.inner_text("#bkTip")); await shot("1_first")
        # the shop may work before they are written: 50,000 out of the safe into the drawer
        assert api.shift_open({"YER": 50000})["ok"]; check("11 a shift opens before they are written", bal(s, "safe") == -50000, bal(s, "safe"))
        await g.click("#bkTip .btn.gold"); await g.wait_for_selector("#iP")
        check("12 the page has the price and the rates already in it", [await g.input_value("#" + i) for i in ("iU", "iS")] == ["1,600", "420"] and (await g.input_value("#iP")).replace(",", "").isdigit(), [await g.input_value("#" + i) for i in ("iP", "iU", "iS")]); await shot("2_page")
        await g.fill('[data-o="safe:YER"]', "1000000"); await g.fill('[data-o="scrap:g21"]', "25.5"); await g.click("#iG"); await g.wait_for_timeout(400); await shot("3_sure")
        await g.locator(".bk-ov .bt.g").last.click(); await g.wait_for_timeout(2500)
        check("13 written: what is there now, whatever moved before", bal(s, "safe") == 1000000 and bal(s, "scrap", "g21") == 25.5 and not book.unopened(s), (bal(s, "safe"), bal(s, "scrap", "g21")))
        check("14 no script error", not err, err); await b.close()
        b, g, err = await open_ui(p, api, pw="Strong#2026", viewport=(1366, 900)); await g.wait_for_timeout(800)
        check("15 the notice is gone, and its page with it", await g.locator("#bkTip").count() == 0 and not await g.evaluate("sgIn(SGRP[4]).some(n=>n[0]==='book')")); await shot("4_after"); await b.close()
assert s.set_prices(u, 300000, 290000) or 1
asyncio.run(ui())
GO = {"price": 300000, "buy": 290000, "usd": 1600, "sar": 420, "open": {"safe:YER": 5}}
r = api.book_do("golive", GO); check("16 never twice", not r["ok"] and "من قبل" in r["error"], r)
for _ in range(4): sync_client.run_once(s, timeout=20)
check("17 the site has the same", bal(st, "safe") == 1000000 and not book.unopened(st) and book.on(st), bal(st, "safe"))
api.logout(); api.login("ali", "123456"); r = api.list_book("on"); check("18 a seller sees the new screens too", r["ok"] and r["data"]["on"], r)
print("%d/%d passed" % (sum(res), len(res))); os._exit(0 if all(res) else 1)
