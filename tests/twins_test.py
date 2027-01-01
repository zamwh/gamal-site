"""«الحبات» (Dec 2026): identical pieces entered once with a count. Each has its own code and label (so the stocktake counts
every one and nothing is scanned twice), they share their photos, the website and the channel show them as one piece,
any of their labels opens that piece, and the piece stays on offer until the last one is sold."""
import asyncio, json, os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core, ops, pos_sync, tg_channel
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

d = tempfile.mkdtemp(); s = core.Store("demo", d)
s.set_setting("storefront", {"only": False})
owner = s.login("owner", "123456")["id"]; br = s.branches()[0]["id"]
before = s.one("SELECT COUNT(*) n FROM pieces")["n"]
notes0 = s.one("SELECT COUNT(*) n FROM notifications")["n"]
p = s.add_piece(owner, "خاتم", 21, 4.35, "gram", 3000, br, title="خاتم الوردة", media={"card": "a.jpg"})
codes = s.add_twins(owner, p["code"], 10)
s.db.execute("UPDATE pieces SET created_at=? WHERE twin=?", (core.now(), p["code"])); s.db.commit()     # one second for all: the order is the codes'
rows = [s.piece(c) for c in codes]
check("1 ten pieces, ten different codes", len(codes) == 10 and len(set(codes)) == 10 and s.one("SELECT COUNT(*) n FROM pieces")["n"] == before + 10, codes)
check("2 the same weight, name, type and making for all", all(r["weight"] == 4.35 and r["title"] == "خاتم الوردة" and r["type"] == "خاتم"
      and r["making_value"] == 3000 for r in rows))
check("3 one group: the first code", all(r["twin"] == p["code"] for r in rows), [r["twin"] for r in rows])
check("4 every label is its own: the label link carries its own code", len({s.label(c)["link"] for c in codes}) == 10
      and all(s.label(c)["link"].endswith("/p/" + c) for c in codes))
check("5 all start with the first one's photos", all(core.piece_roles(r).get("card") == "a.jpg" for r in rows))
s.set_piece_photos(owner, codes[3], {"macro": "m.jpg"})
check("6 a photo added to one goes to all", all(core.piece_roles(s.piece(c)).get("macro") == "m.jpg" for c in codes))
other = s.add_piece(owner, "حلق", 21, 3, "gram", 2000, br, media={"card": "z.jpg"})
check("7 other pieces keep their own photos", core.piece_roles(s.piece(other["code"])).get("macro") is None)
check("8 one «photos» notice at most for the ten, not ten", s.one("SELECT COUNT(*) n FROM notifications")["n"] - notes0 <= 2)
check("9 a count of 1 or junk adds nothing extra", len(s.add_twins(owner, other["code"], 1)) == 1 and len(s.add_twins(owner, other["code"], "0")) == 1)
try:
    big = s.add_twins(owner, s.add_piece(owner, "خاتم", 21, 1, "gram", 0, br)["code"], 999)
    check("10 at most 50 in one entry", len(big) == 50, len(big))
except Exception as e:
    check("10 at most 50 in one entry", False, e)

# the website
from web import Server
class A: pass
app = A(); app.lock = threading.RLock(); app.store = s
from agent import SalesAgent
app.agent = SalesAgent(s, app.lock, None)
srv = Server.__new__(Server); srv.app = app
alias = {}
lp = srv.live_pieces(s, False, alias)
mine = [x for x in lp if x["code"] in codes]
check("11 the site shows the ten as one piece", len(mine) == 1 and mine[0]["code"] == codes[0], [x["code"] for x in mine])
check("12 every other label opens it", all(alias.get(c) == codes[0] for c in codes[1:]) and codes[0] not in alias, alias)
ag = [x for x in app.agent._available() if x["code"] in codes]
check("13 the sales assistant sees one, not ten", len(ag) == 1, len(ag))

# selling them one by one
ops.open_shift(s, owner, 0)
s.create_sale(owner, [{"code": codes[0]}], "زبون", "", pay_method="cash")
alias = {}; lp = srv.live_pieces(s, False, alias)
mine = [x for x in lp if x["code"] in codes]
check("14 the first one sold: the next one takes its place on the site", len(mine) == 1 and mine[0]["code"] == codes[1], [x["code"] for x in mine])
check("15 the sold label (and the others) open the one on offer", alias.get(codes[0]) == codes[1] and alias.get(codes[5]) == codes[1], alias)
check("16 not «نفذ» while others are left", not [x for x in srv.soldout(s, False) if x["code"] in codes])
for c in codes[1:9]:
    s.create_sale(owner, [{"code": c}], "زبون", "", pay_method="cash")
mine = [x for x in srv.live_pieces(s, False, {}) if x["code"] in codes]
check("17 one left: still on the site", len(mine) == 1 and mine[0]["code"] == codes[9])
s.create_sale(owner, [{"code": codes[9]}], "زبون", "", pay_method="cash")
check("18 the last one sold: off the site", not [x for x in srv.live_pieces(s, False, {}) if x["code"] in codes])
so = [x for x in srv.soldout(s, False) if x["code"] in codes]
check("19 then «نفذ» once, not ten times", len(so) == 1, [x["code"] for x in so])

# the stocktake: every label counts once
s2 = core.Store("demo", tempfile.mkdtemp()); o2 = s2.login("owner", "123456")["id"]
q = s2.add_piece(o2, "خاتم", 21, 2.5, "gram", 1000, s2.branches()[0]["id"]); cs = s2.add_twins(o2, q["code"], 5)
ops.open_shift(s2, o2, 0)
tid = ops.stocktake_start(s2, o2, s2.branches()[0]["id"])
tid = tid["id"] if isinstance(tid, dict) else tid
board = ops.stocktake_board(s2, tid)
check("20 the shelf list has all five, each by its own code", all(c in json.dumps(board, ensure_ascii=False) for c in cs))
ops.stocktake_add(s2, o2, tid, [{"code": c, "ts": core.now()} for c in cs])
ops.stocktake_add(s2, o2, tid, [{"code": cs[2], "ts": core.now()}])
sc = json.loads(s2.one("SELECT scanned FROM stocktakes WHERE id=?", (tid,))["scanned"] or "[]")
check("21 five labels counted as five, the repeat not counted again", sorted(x for x in sc if x in cs) == sorted(cs), sc)

# the channel: one post for the group, «تم البيع» only with the last one
s3 = core.Store("demo", tempfile.mkdtemp()); s3.set_setting("storefront", {"only": False}); o3 = s3.login("owner", "123456")["id"]
q = s3.add_piece(o3, "خاتم", 21, 2.5, "gram", 1000, s3.branches()[0]["id"], media={"card": "c.jpg", "macro": "m.jpg", "orig": "o.jpg"})
cs = s3.add_twins(o3, q["code"], 3)
s3.db.execute("DELETE FROM channel_posts"); s3.db.commit()
tg_channel.save(s3, dict(tg_channel.get(s3), id=-100, auto=True, since="", pause_until=0))
first = tg_channel.next_piece(s3, now=9e12)
check("22 the channel picks one of them", first and first["code"] in cs, first and first["code"])
s3.db.execute("INSERT INTO channel_posts (code, chat_id, message_id, sold, posted_at) VALUES (?,?,?,0,?)", (first["code"], -100, 7, core.now()))
s3.db.commit()
nxt = tg_channel.next_piece(s3, now=9e12)
check("23 and never posts the others", not nxt or nxt["code"] not in cs, nxt and nxt["code"])
check("24 not in the seed list either", not [c for c in tg_channel.seed_candidates(s3) if c in cs])
ops.open_shift(s3, o3, 0)
s3.create_sale(o3, [{"code": first["code"]}], "زبون", "", pay_method="cash")
check("25 the posted one sold, others left: the post stays on offer", tg_channel.unsold_posts(s3, [first["code"]]) == [])
for c in cs:
    if c != first["code"]:
        s3.create_sale(o3, [{"code": c}], "زبون", "", pay_method="cash")
check("26 the last one sold: the post becomes «تم البيع»", [r["code"] for r in tg_channel.unsold_posts(s3, [cs[-1] if cs[-1] != first["code"] else cs[0]])] == [first["code"]])

# the sync carries the group both ways
from sync_client import _pull_new_pieces
srvs = core.Store("demo", tempfile.mkdtemp()); srvs.set_setting("storefront", {"only": False})
shop = core.Store("demo", tempfile.mkdtemp()); so_ = shop.login("owner", "123456")["id"]
q = shop.add_piece(so_, "حلق", 21, 3.1, "gram", 1500, shop.branches()[0]["id"]); cs = shop.add_twins(so_, q["code"], 3)
import sync_client
src = open(sync_client.__file__, encoding="utf-8").read()
check("27 the shop sends the group with each piece", '"twin": p.get("twin")' in src)
key = pos_sync.keys(srvs, srvs.login("owner", "123456")["id"])[0]["key"]
payload = {"key": key, "sales": [], "pieces": [{"code": c, "type": "حلق", "karat": 21, "weight": 3.1, "making_mode": "gram", "making_value": 1500,
           "twin": q["code"], "show_online": True} for c in cs]}
r = pos_sync.sync(srvs, payload)
check("28 the server keeps them as one group", all((srvs.one("SELECT twin FROM pieces WHERE code=?", (c,)) or {}).get("twin") == q["code"] for c in cs),
      [srvs.one("SELECT twin FROM pieces WHERE code=?", (c,)) for c in cs])
other_shop = core.Store("demo", tempfile.mkdtemp())
for c in cs:
    other_shop.db.execute("DELETE FROM pieces WHERE code=?", (c,))
other_shop.db.commit()
_pull_new_pieces(other_shop, {}, [x for x in r["stock"] if x["code"] in cs])
check("29 a device that pulls them from the server gets the group too", all((other_shop.one("SELECT twin FROM pieces WHERE code=?", (c,)) or {}).get("twin") == q["code"] for c in cs))


# the program's screen
import pos_harness as H
from playwright.async_api import async_playwright
happ, hapi = H.make_app()
async def m():
    async with async_playwright() as pw:
        b, pg, errs = await H.open_ui(pw, hapi)
        await pg.evaluate("localStorage.setItem('theme','light');applyTheme&&applyTheme()")
        await pg.click('#nav a[data-v=pieces]'); await pg.wait_for_timeout(700)
        await pg.evaluate("openAddPiece()"); await pg.wait_for_timeout(300)
        check("30 the new-piece window has «العدد», starting at 1", await pg.is_visible('#ap_n') and await pg.input_value('#ap_n') == '1')
        await pg.fill('#ap_ti', 'خاتم الهلال'); await pg.fill('#ap_w', '3.2'); await pg.fill('#ap_mv', '2500'); await pg.fill('#ap_n', '6'); await pg.click("#ap_or button:has-text('خليجي')")
        await pg.dispatch_event('#ap_n', 'input'); await pg.wait_for_timeout(100)
        check("31 the button says how many labels", '6 ملصقات' in await pg.inner_text('#apSave'), await pg.inner_text('#apSave'))
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "twins_add.png"))
        H.CALLS.clear()
        await pg.click('#apSave'); await pg.wait_for_timeout(1500)
        ap = [a for m_, a in H.CALLS if m_ == 'add_piece']
        check("32 sent once with the count", len(ap) == 1 and ap[0][0].get("count") == 6, ap)
        n = happ.store.one("SELECT COUNT(*) n FROM pieces WHERE title='خاتم الهلال'")["n"]
        check("33 six pieces in the program", n == 6, n)
        t = await pg.inner_text('#modal')
        check("34 the label window prints six labels, each with its own code", '6 ملصقات' in t, t[:300])
        tw = await pg.evaluate("window._lbl.twins")
        check("35 the six codes are the six pieces", tw and len(tw) == 6 and len(set(tw)) == 6, tw)
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "twins_labels.png"))
        # printing on the label printer: one call per code, in order
        await pg.evaluate("localStorage.setItem('gm_label',JSON.stringify(Object.assign(lbGet(),{sz:'tail75'})))")
        printed = []
        hapi.print_label = lambda code, n, o: (printed.append((code, n)), {"ok": True, "data": True})[1]
        await pg.evaluate("doPrint()"); await pg.wait_for_timeout(1500)
        check("36 each label printed once with its own code", [c for c, _ in printed] == tw and all(k == 1 for _, k in printed), printed)
        # the cashier: the six are one card with their count; each tap adds the next one
        await pg.evaluate("closeModal()")
        await pg.click('#nav a[data-v=sale]'); await pg.wait_for_timeout(900)
        cards = await pg.evaluate("[...document.querySelectorAll('#pgrid .pcd')].filter(c=>c.textContent.includes('خاتم الهلال')).map(c=>c.textContent)")
        check("38 the cashier shows the six as one card", len(cards) == 1 and '×6' in cards[0] and '6 حبات' in cards[0], cards)
        card = "[...document.querySelectorAll('#pgrid .pcd')].find(c=>c.textContent.includes('خاتم الهلال'))"
        await pg.evaluate(card + ".click()"); await pg.wait_for_timeout(700)
        await pg.evaluate(card + ".click()"); await pg.wait_for_timeout(700)
        inv = await pg.evaluate("CART.map(c=>c.code)")
        check("39 two taps add two different ones, in order", inv == tw[:2], inv)
        t = await pg.evaluate(card + ".textContent")
        check("40 the card says how many are in the invoice", 'في الفاتورة 2 من 6' in t, t)
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "twins_cashier.png"))
        await pg.fill('#scan', tw[4]); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(700)
        check("41 scanning a label adds that exact one", tw[4] in await pg.evaluate("CART.map(c=>c.code)"))
        for _ in range(3):
            await pg.evaluate(card + ".click()"); await pg.wait_for_timeout(600)
        inv = await pg.evaluate("CART.map(c=>c.code)")
        check("42 all six in the invoice, none twice", sorted(inv) == sorted(tw), inv)
        await pg.evaluate(card + ".click()"); await pg.wait_for_timeout(400)
        check("43 one more tap adds nothing", len(await pg.evaluate("CART")) == 6)
        check("37 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
