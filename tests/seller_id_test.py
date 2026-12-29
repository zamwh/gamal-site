"""Dec 2026: the seller's ID on the purchase voucher. The scanner itself is Windows' (a stand-in here); everything after it is
the real code: finding the card on the glass (leaning, pale, near the edge, with the lid's shade), cutting it straight, the
turn by the face detector's answer, the voucher on the invoice's design, the ID on the shop's copy only, kept in the shop's
database and nowhere else, and the screens: buying gold, printing, the reports list."""
import asyncio, io, json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
from PIL import Image, ImageDraw, ImageFilter
import seller_id as S, invoice_render as R, sync_client, ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

W, HH = int(8.27 * 300), int(11.69 * 300)
CW, CH = int(85.6 / 25.4 * 300), int(54 / 25.4 * 300)

def a_card(base=(214, 226, 232)):
    """A made-up card: a red corner mark at the top left, a blue one at the bottom right, a portrait block and lines."""
    im = Image.new("RGB", (CW, CH), base); d = ImageDraw.Draw(im)
    d.rectangle([30, 30, 130, 110], fill=(200, 30, 30)); d.rectangle([CW - 130, CH - 110, CW - 30, CH - 30], fill=(30, 60, 200))
    d.rectangle([60, 170, 300, 500], fill=(120, 105, 95))
    for i in range(6): d.rectangle([380, 180 + i * 60, 900 - i * 40, 200 + i * 60], fill=(50, 50, 60))
    return im

def glass(card=None, at=(1200, 900), lean=0.0, shade=False, dust=False, scale=1.0):
    g = Image.new("RGB", (W, HH), (246, 247, 246))
    if card:
        m = Image.new("L", card.size, 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, card.width - 1, card.height - 1], 36, fill=255)
        c, m = card.rotate(lean, expand=True, resample=Image.BICUBIC), m.rotate(lean, expand=True, resample=Image.BICUBIC)
        g.paste(c, (int(at[0] - c.width / 2), int(at[1] - c.height / 2)), m)
    d = ImageDraw.Draw(g)
    if shade: d.rectangle([W - 22, 0, W, HH], fill=(150, 150, 150)); d.rectangle([0, HH - 16, W, HH], fill=(170, 170, 170))
    if dust:
        random.seed(4)
        for _ in range(60):
            x, y = random.randrange(W), random.randrange(HH); d.ellipse([x, y, x + 5, y + 5], fill=(90, 90, 90))
    n = Image.effect_noise((W, HH), 6)
    g = Image.merge("RGB", [Image.blend(ch, n, .06) for ch in g.split()])
    return g if scale == 1.0 else g.resize((int(W * scale), int(HH * scale)))

def right(img, card_w=CW, card_h=CH, tol=18):
    """Cut to the card's own size, and the corner marks are in opposite corners (straight, whole)."""
    if abs(img.width - card_w) > tol or abs(img.height - card_h) > tol: return False
    px = lambda x, y: img.getpixel((int(x * img.width / CW), int(y * img.height / CH)))
    red = lambda p: p[0] > 150 and p[1] < 90; blue = lambda p: p[2] > 150 and p[0] < 90
    a, b = px(80, 70), px(CW - 80, CH - 70)
    return (red(a) and blue(b)) or (blue(a) and red(b))

for name, kw in (("straight", {}), ("leaning 7 degrees", {"lean": 7}), ("leaning 38 degrees", {"lean": -38}), ("standing on its side", {"lean": 90}),
                 ("on its side and leaning", {"lean": 97}), ("upside down", {"lean": 180}), ("with the lid's shade and dust", {"lean": 3, "shade": True, "dust": True}),
                 ("close to the shaded side", {"at": (W - 22 - CW / 2 - 40, 1500), "lean": 2, "shade": True}), ("in the corner of the glass", {"at": (CW / 2 + 4, CH / 2 + 4)})):
    c = S.find_card(glass(a_card(), **kw))
    check("card found and cut straight: " + name, right(c, tol=26 if kw.get("dust") else 18), (c.size, (CW, CH)))       # 18 dots = 1.5 mm in all; specks beside the card may leave 2
c = S.find_card(glass(a_card((238, 240, 239)), lean=5))
check("a pale card, almost the colour of the lid", right(c, tol=30), c.size)
c = S.find_card(glass(a_card(), lean=4, scale=.5))
check("a scanner that kept another resolution", right(c, CW // 2, CH // 2), c.size)
for name, g in (("empty glass", glass()), ("empty with shade and dust", glass(shade=True, dust=True)), ("the lid left open", Image.new("RGB", (W, HH), (60, 62, 66)))):
    try: S.find_card(g); ok = False
    except S.ScanError as e: ok = e.code == "no_card" and "ما لقيت" in str(e)
    check("nothing on it, says so: " + name, ok)

check("the face decides the turn", S.pick_turn("FACE 0 0 0\nFACE 90 0 0\nFACE 180 1 210\nFACE 270 0 0") == 180)
check("two answers: the bigger face", S.pick_turn("FACE 0 1 40\nFACE 180 1 210") == 180)
check("no face, or no detector: no guess", S.pick_turn("FACE 0 0 0") is None and S.pick_turn("ERR x") is None and S.pick_turn("") is None)
up = a_card(); red = lambda i: i.getpixel((80, 70))[0] > 150
real_ps, plat = S._run_ps, sys.platform
seen = {}
def fake_face(script, env, timeout):
    out = []
    for deg in (0, 90, 180, 270):
        im = Image.open(os.path.join(env["GM_FACE_DIR"], "%d.png" % deg)).convert("RGB")
        k = im.width / CW
        good = im.width > im.height and im.getpixel((int(80 * k), int(70 * k)))[0] > 150 and im.getpixel((int(80 * k), int(70 * k)))[2] < 100
        out.append("FACE %d %d %d" % (deg, good, 200 if good else 0))
    return "\r\n".join(out)
try:
    S._run_ps = fake_face; sys.platform = "win32"
    u, sure = S.upright(S.turn(a_card(), 180))
    check("an upside-down card comes up the right way by itself", sure and red(u) and u.size == (CW, CH))
    def broken(*a): raise OSError("x")
    S._run_ps = broken
    u, sure = S.upright(a_card())
    check("an old Windows without the detector: as it is, and the screen asks to check", not sure and u.size == (CW, CH))
    # the scanner's answers
    def says(t):
        def f(script, env, timeout): return t
        return f
    for t, code in (("ERR no_scanner", "no_scanner"), ("ERR 0x80210006 busy", "busy"), ("ERR 0x80210005 x", "offline"), ("ERR 0x80210015 x", "no_scanner"),
                    ("ERR 0x80004005 what", "error"), ("", "error")):
        S._run_ps = says(t)
        try: S.scan(); ok = False
        except S.ScanError as e: ok = e.code == code
        check("scanner says «%s» → %s in Arabic" % (t[:16], code), ok)
    left = {}
    def good(script, env, timeout):
        left["p"] = env["GM_SCAN_OUT"]; left["dpi"] = "300" in script and "__DPI__" not in script
        glass(a_card()).save(env["GM_SCAN_OUT"]); return "OK\r\n"
    S._run_ps = good
    im = S.scan()
    check("a good scan comes back and no file of it is left on the disk", im.size == (W, HH) and not os.path.exists(left["p"]) and left["dpi"])
finally:
    S._run_ps, sys.platform = real_ps, plat

# ---- the voucher
app, api = H.make_app(); s = app.store
api.login("owner", "123456")
def lines(n): return [{"type": "خاتم" if i % 2 else "سلسلة", "karat": 21 if i % 3 else 18, "weight": 3.25 + i, "gram_price": None, "as_scrap": True} for i in range(n)]
r = api.create_purchase({"items": lines(2), "customer_name": "عبدالله محمد صالح", "customer_phone": "777123456", "customer_id_note": "01010123456"})
inv0 = r["data"]
check("a voucher without an ID saves as before", r["ok"] and S.load(s, inv0["number"]) is None)
api._idcard = {"token": "t1", "img": a_card(), "sure": True}
r = api.create_purchase({"items": lines(2), "customer_name": "عبدالله محمد صالح", "customer_phone": "777123456", "customer_id_note": "01010123456", "id_token": "t1"})
inv = r["data"]; kept = S.load(s, inv["number"])
check("the ID is kept with its voucher, full size", kept is not None and kept.size == (CW, CH))
check("and is gone from memory after saving", api._idcard is None)
api._idcard = {"token": "t2", "img": a_card(), "sure": True}
r = api.create_purchase({"items": lines(1), "customer_name": "سالم علي", "id_token": "old"})
check("another seller's card is never put on this voucher", S.load(s, r["data"]["number"]) is None)
real_save = S.save
def bad(*a): raise OSError("disk")
S.save = bad; api._idcard = {"token": "t3", "img": a_card(), "sure": True}
n0 = s.one("SELECT COUNT(*) n FROM invoices WHERE kind='purchase'")["n"]
r = api.create_purchase({"items": lines(1), "customer_name": "سالم علي", "id_token": "t3"}); S.save = real_save
check("the picture fails to save: the voucher stays, once, and the screen is told", r["ok"] and r["data"].get("id_failed") and s.one("SELECT COUNT(*) n FROM invoices WHERE kind='purchase'")["n"] == n0 + 1)

full = s.invoice(inv["number"]); plain = dict(full, demo=False)
cust, shop = R.render_purchase(plain, 300, ("customer", "shop"), kept)
_, none = R.render_purchase(plain, 300, ("customer", "shop"), None)
def has_card(p):
    reds = sum(1 for x in range(700, 1500, 6) for y in range(1250, 1720, 6) if p.getpixel((x, y))[0] > 170 and p.getpixel((x, y))[1] < 60)
    return reds > 20
check("A5 at 300 dots, two copies", cust.size == shop.size == (2481, 1754), shop.size)
check("the ID is on the shop's copy", has_card(shop)); check("and not on the seller's copy", not has_card(cust)); check("no ID: the same voucher without it", not has_card(none))
many = dict(plain, items=[dict(plain["items"][0]) for _ in range(8)])
check("more than six lines go on to a second sheet, the ID once on the last", len(R.render_purchase(many, 300, ("shop",), kept)) == 2
      and [has_card(p) for p in R.render_purchase(many, 300, ("shop",), kept)] == [False, True])
tall = R.render_purchase(plain, 300, ("shop",), a_card().rotate(90, expand=True))[0]
check("a tall card stays inside the frame", tall.getpixel((1100, 1712))[0] > 200)
check("the sale invoice is untouched", R.render(dict(plain, kind="sale"), 300, ("customer",))[0].getpixel((1240, 1290)) == Image.open(R.BG["customer"]).convert("RGB").getpixel((1240, 1290)))
if os.environ.get("SHOTS"):
    shop.save(os.path.join(os.environ["SHOTS"], "voucher_shop.png")); cust.save(os.path.join(os.environ["SHOTS"], "voucher_customer.png")); none.save(os.path.join(os.environ["SHOTS"], "voucher_none.png"))

# printing goes to the invoice printer: the seller's copy alone, the shop's (with the ID) by hand
import label_print
got = {}
rp = label_print.gdi_pages
label_print.gdi_pages = lambda pr, pages, *a, **k: got.update(pr=pr, n=len(pages), card=has_card(pages[-1]))
sys.platform = "win32"
try:
    pr = api.print_invoice(inv["number"], {"pr": "EPSON L3250 Series"}); auto = dict(got)
    api.print_invoice(inv["number"], {"pr": "EPSON L3250 Series", "copies": "shop"})
finally: sys.platform = plat; label_print.gdi_pages = rp
check("printed straight to the printer: the seller's copy alone, without the ID", pr.get("data") is True and auto == {"pr": "EPSON L3250 Series", "n": 1, "card": False}, (pr, auto))
check("the shop's copy when asked for by name: the ID is on it", got == {"pr": "EPSON L3250 Series", "n": 1, "card": True}, got)

# private: nothing of it leaves
sent = json.dumps(sync_client._collect(s, sync_client._cfg(s)) if hasattr(sync_client, "_collect") else {}, default=str, ensure_ascii=False)
src = open(sync_client.__file__, encoding="utf-8").read()
check("the sync never carries it", "seller_id" not in src and "seller_ids" not in sent)
import shop_ai
A = shop_ai.ShopAssistant(s, app.lock, None)
o, _ = A.tool("run_sql", {"sql": "SELECT img FROM seller_ids"})
check("the assistant cannot read it", "محمي" in str(o), o)
check("nor the picture through the voucher's data", "img" not in json.dumps(full, default=str, ensure_ascii=False) and "id_img" not in full)
import sqlite3
bk = sqlite3.connect(s.backup()); check("the backup has it", bk.execute("SELECT COUNT(*) FROM seller_ids").fetchone()[0] == 1)

# reports
today = __import__("core").now()[:10]
r = api.purchase_list("day", today)
row = next((x for x in r["data"] if x["number"] == inv["number"]), {})
check("the reports list has the vouchers of the day, with the ID marked", r["ok"] and len(r["data"]) >= 4 and row.get("has_id") == 1 and row["grams"] > 0, r)
check("another day is empty", api.purchase_list("day", "2020-01-01")["data"] == [])
api.logout(); api.login("seller", "123456")
check("a seller does not open the reports list", not api.purchase_list("day", today)["ok"])
api.logout(); api.login("owner", "123456")


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("localStorage.setItem('theme','light');applyTheme&&applyTheme()")
        await pg.evaluate("AUTO_PRINT=false;go('buy')"); await pg.wait_for_timeout(700)
        check("the buying screen has «امسح الهوية»", await pg.is_visible("#idGo"))
        await pg.click("#idGo"); await pg.wait_for_timeout(700)
        check("no scanner here: said, and the button is back", await pg.is_visible("#idGo") and await pg.evaluate("!IDBUSY&&!$('buySave').disabled"))
        turned = S.turn(a_card(), 180)
        async_wait = {"n": 0}
        def take():
            import time; time.sleep(.6); return turned, False
        S_take, S.take = S.take, take
        await pg.click("#idGo"); await pg.wait_for_selector("#idTurn", timeout=8000)
        t = await pg.inner_text("#idBox")
        check("the card shows with «تدوير»; not sure of its direction: asks to check", "تدوير" in t and "مقلوبة" in t, t)
        await pg.click("#idTurn"); await pg.wait_for_timeout(400); await pg.click("#idTurn"); await pg.wait_for_timeout(400)
        check("two presses turn it over", red(api._idcard["img"]))
        await pg.fill("#bn", "عبدالله محمد صالح"); await pg.fill("#bp", "777123456"); await pg.fill("#bi", "01010123456")
        await pg.fill("#buyLines .bt", "خاتم"); await pg.fill("#buyLines .bw", "6.25"); await pg.wait_for_timeout(150)
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "buy_screen.png"))
        await pg.click("#buySave"); await pg.wait_for_timeout(2500)
        no = await pg.evaluate("window._lastInv.number")
        check("saved with its ID", S.load(s, no) is not None)
        check("the window shows the voucher as it prints", (await pg.evaluate("($('invPv')||{}).src||''")).startswith("data:image/png"))
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "buy_voucher.png"))
        await pg.evaluate("closeModal()")
        check("the next seller starts empty", await pg.evaluate("IDC===null") and await pg.is_visible("#idGo") and api._idcard is None)
        await pg.click("#idGo"); await pg.wait_for_selector("#idDel", timeout=8000); await pg.click("#idDel"); await pg.wait_for_timeout(300)
        check("«شيلها» removes it", await pg.is_visible("#idGo") and api._idcard is None)
        S.take = S_take
        bt = "#buyLines>div:first-child .bt"; val = lambda: pg.input_value(bt)
        check("the kind is written already: «كسر ذهب»", await val() == "كسر ذهب")
        await pg.click(bt); await pg.keyboard.type("خاتم"); check("typing replaces it", await val() == "خاتم")
        await pg.fill(bt, "كسر ذهب"); await pg.select_option("#buyLines .bs", "0"); clean = await val()
        await pg.select_option("#buyLines .bs", "1"); check("a clean piece asks for its own name; back to scrap writes it again", clean == "" and await val() == "كسر ذهب", clean)
        await pg.fill("#bn", "سالم علي"); await pg.fill("#buyLines .bw", "3.5"); await pg.wait_for_timeout(200); await pg.screenshot(path="/tmp/buy_default.png")
        await pg.click("#buySave"); await pg.wait_for_timeout(2000)
        n2 = await pg.evaluate("window._lastInv.number"); it = s.invoice(n2)["items"][0]
        check("name and weight are enough: the voucher says «كسر ذهب»", n2 != no and it["description"] == "كسر ذهب" and it["weight"] == 3.5, it)
        await pg.evaluate("closeModal()")
        await pg.evaluate("go('dash')"); await pg.wait_for_timeout(1200)
        t = await pg.inner_text("#rpBuy")
        check("the reports page lists the vouchers", no in t and "موجودة" in t and "بدون" in t, t)
        if os.environ.get("SHOTS"):
            await pg.evaluate("$('rpBuy').scrollIntoView({block:'center'})"); await pg.wait_for_timeout(300); await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "buy_reports.png"))
        check("no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
