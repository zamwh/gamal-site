"""Gold bars («سبيكة», Dec 2026): 24 or 21, the employee chooses; the 24 gram has its own price typed every morning in the program, the admin or
Telegram; the bar is priced on it in the shop, on the site, on the invoice and by the assistant. Everything else stays 21."""
import asyncio, base64, http.cookiejar, io, json, os, shutil, subprocess, sys, tempfile, time, urllib.request, urllib.error
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from playwright.async_api import async_playwright
import core, sales_rules as SR, sync_client, cat_prompts
import pos_harness as H
SH = os.environ.get("SHOTS")
res = []
def check(n, ok, i=""): res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + n, "" if ok else str(i)[:400], flush=True)
app, api = H.make_app(); s = app.store
api.login("owner", "123456"); b = s.branches()[0]["id"]
# ---- the price
r = api.set_prices({"k21_sell": 52000, "k21_buy": 50000, "k24_sell": 60000, "k24_buy": 57500}); p = s.current_prices()
check("1 the 24 gram is kept as typed", r["ok"] and p["k24_sell"] == 60000 and p["k24_buy"] == 57500, r)
bad = [api.set_prices({"k21_sell": 52000, "k21_buy": 50000, **x}) for x in ({"k24_sell": 6000}, {"k24_sell": 600000}, {"k24_buy": 5750}, {"k24_sell": 58000, "k24_buy": 59000})]
check("2 a missing or extra zero, or buying above selling, is refused and changes nothing", not any(x["ok"] for x in bad) and s.current_prices()["k24_sell"] == 60000, bad)
api.set_prices({"k21_sell": 52500, "k21_buy": 50000}); p = s.current_prices()
check("3 left empty: worked out from today's 21, never yesterday's number", p["k24_sell"] == 60000 == round(52500 * 24 / 21), dict(p))
api.set_prices({"k21_sell": 52000, "k21_buy": 50000, "k24_sell": 60500, "k24_buy": 57500})
# ---- pieces
add = lambda t, k, w=10, **x: api.add_piece(dict({"type": t, "title": t, "branch_id": b, "karat": k, "weight": w, "making_mode": "fixed", "making_value": 5000, "show_online": True}, **x))
r24, r21 = add("سبيكة", 24), add("سبيكة", 21)
c24, c21 = r24["data"]["code"], r21["data"]["code"]
check("4 a 24 bar on the 24 price, a 21 bar on the 21 price", s.piece_price(s.piece(c24))["total"] == 610000 and s.piece_price(s.piece(c21))["total"] == 525000, (s.piece_price(s.piece(c24)), s.piece_price(s.piece(c21))))
check("5 nothing but a bar can be 24 (nor 18)", not add("خاتم", 24)["ok"] and not add("سبيكة", 18)["ok"] and add("خاتم", 21)["ok"])
tw = add("سبيكة", 24, 5, count=3)["data"]
check("6 three identical bars: three labels, each 24", len(tw["codes"]) == 3 and all(s.piece(c)["karat"] == 24 for c in tw["codes"]), tw)
lab = api.label(c24); check("7 the label carries 24", lab["ok"] and int(lab["data"]["karat"]) == 24, lab if not lab["ok"] else "")
inv = api.create_sale({"items": [{"code": c24}], "customer_name": "محمد", "pay_method": "cash"})
check("8 sold at the 24 price, the invoice line says 24", inv["ok"] and inv["data"]["total"] == 610000 and inv["data"]["items"][0]["karat"] == 24, inv)
r = api.create_sale({"items": [{"code": c21}], "customer_name": "محمد", "pay_method": "cash", "seen": 52000, "seen24": 60000})
check("9 two laptops: the 24 price just changed on the other: told, not sold at a surprise price", not r["ok"] and "تغيّر" in r["error"], r)
import invoice_render
if SH: invoice_render.render(s.invoice(inv["data"]["number"]))[0].resize((1654, 1169)).save(os.path.join(SH, "bar_invoice.png"))
# ---- the assistant
F = {"prices": dict(s.current_prices()), "price_today": True, "bars": [24, 21]}
say = lambda k, f: SR.answer([k], f)[0]
check("10 «which karat?» with bars on offer, and without", "24 و21" in say("karat", F) and "18" in say("karat", F) and "ولا 24" in say("karat", dict(F, bars=[])))
check("11 the gram price: the 24 is told only when a 24 bar is on offer", "60,500" in say("gold_price", F) and "60,500" not in say("gold_price", dict(F, bars=[21])))
probs = lambda t, bars: [k for k, _ in SR.check_reply(t, {"sources": SR.numbers("24 21 18"), "kinds": {}, "bars": bars})["problems"]]
check("12 24 may be said of bars on offer, never of jewellery, never without a bar; 18 never",
      "karat" not in probs("السبيكة المتوفرة عيار 24", [24]) and "karat" in probs("عندنا خواتم عيار 24", [24]) and "karat" in probs("السبيكة عيار 24", []) and "karat" in probs("السبيكة عيار 18", [24]))
import agent
check("13 bars and pounds are two kinds", agent.norm("ابغى سبائك") and SR.route(agent.norm("ابغى سبائك للادخار"))["kinds"] == ["سبيكة"] and SR.route(agent.norm("ابغى جنيه"))["kinds"] == ["جنيه"], SR.route(agent.norm("ابغى سبائك"))["kinds"])
check("14 the assistant finds them", {i["kind"] for i in app.agent.search_products({"kind": "سبيكة", "count": 3}, None, None, {}).get("items", [])} == {"سبيكة"})
check("15 the picture prompt for the section: the bar alone, no model", "bars" in cat_prompts.SITE_KEYS and "no people" in cat_prompts.prompt("bars") and "MODEL" not in cat_prompts.prompt("bars"))
# ---- the server, the site
DATA, PORT = "/tmp/tst/data_bars", 8131; shutil.rmtree(DATA, ignore_errors=True); os.makedirs(DATA)
srv = subprocess.Popen([sys.executable, "server.py", "--mode", "demo", "--port", str(PORT), "--host", "127.0.0.1", "--data", DATA, "--admin-password", "Test-12345"], cwd=ROOT,
                       stdout=open("/tmp/tst/bars_srv.log", "w"), stderr=subprocess.STDOUT)
B = f"http://127.0.0.1:{PORT}"; op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def call(path, d=None):
    try: return json.loads(op.open(urllib.request.Request(B + path, json.dumps(d).encode() if d is not None else None, {"Content-Type": "application/json"}), timeout=20).read())
    except urllib.error.HTTPError as e: return {"HTTP": e.code, "body": e.read().decode()[:200]}
async def screens():
    for _ in range(60):
        try: urllib.request.urlopen(B + "/api/site", timeout=2); break
        except Exception: time.sleep(.5)
    call("/api/admin/login", {"username": "owner", "password": "Test-12345"}); key = call("/api/admin/pos_keys")[0]["key"]
    sync_client.configure(s, B, key, "B1"); sync_client.mark_price_changed(s)
    out = sync_client.run_once(s); out2 = sync_client.run_once(s)
    site = call("/api/site"); mine = [x for x in site["pieces"] if x["kind"] == "سبيكة"]
    check("16 the shop's 24 price and its bars reach the site", any(x["karat"] == 24 and x["price"] == 5 * 60500 + 5000 for x in mine), (out, mine[:2]))
    r = call("/api/admin/prices", {"k21_sell": 52000, "k21_buy": 50000, "k24_sell": 61000, "k24_buy": 58000}); sync_client.run_once(s)
    check("17 only the 24 changed in the admin: the shop takes it", r.get("ok") and s.current_prices()["k24_sell"] == 61000, (r, dict(s.current_prices())))
    n = s.one("SELECT COUNT(*) n FROM prices")["n"]; sync_client.run_once(s); sync_client.run_once(s)
    check("18 and it is not taken again and again", s.one("SELECT COUNT(*) n FROM prices")["n"] == n)
    r = call("/api/admin/piece_add", {"type": "سبيكة", "karat": 24, "weight": 20, "making_value": 0, "branch_id": call("/api/admin/branches")[0]["id"], "title": "سبيكة 20 جرام"})
    r2 = call("/api/admin/piece_add", {"type": "خاتم", "karat": 24, "weight": 2, "making_value": 0, "branch_id": call("/api/admin/branches")[0]["id"], "title": "خاتم"})
    ks = {x["code"]: x["karat"] for x in call("/api/site")["pieces"]}
    check("19 added from the admin: the bar 24, a ring always 21", ks.get(r.get("code")) == 24 and ks.get(r2.get("code"), 21) == 21, (r, r2, ks.get(r.get("code"))))
    async with async_playwright() as p:
        br = await p.chromium.launch(executable_path="/usr/bin/google-chrome"); errs = []
        pg = await br.new_page(viewport={"width": 1280, "height": 900}); pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(B + "/"); await pg.wait_for_timeout(2500)
        check("20 no picture yet: the home tiles have no empty «السبائك» square", "السبائك" not in await pg.inner_text("#g2s"))
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (900, 900), (34, 24, 16)); d = ImageDraw.Draw(im); d.rounded_rectangle((270, 150, 630, 750), 30, fill=(214, 170, 74), outline=(245, 214, 130), width=8)
        buf = io.BytesIO(); im.save(buf, "JPEG"); data = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        for x in call("/api/site")["pieces"]:
            if x["kind"] == "سبيكة": call("/api/admin/photo", {"code": x["code"], "role": "card", "data": data})
        await pg.goto(B + "/?x=1"); await pg.wait_for_timeout(2500)
        check("21 with a photo the section is there", "السبائك" in await pg.inner_text("#g2s"))
        await pg.goto(B + "/?x=1#collection-cat-bars"); await pg.wait_for_timeout(2500); t = await pg.inner_text("body")
        check("22 the section shows each bar with its own karat", "عيار 24" in t and "عيار 21" in t and "24K" in t, t[:300])
        if SH: await pg.screenshot(path=os.path.join(SH, "bar_site.png"))
        await pg.goto(B + "/?x=2#p-" + r["code"]); await pg.wait_for_timeout(2500); t = await pg.inner_text("body")
        check("23 its page says 24K at the 24 price", "24K" in t and "1,220,000" in t, t[:400]); check("24 no page errors", not errs, errs)
        check("24b no exchange rate set: never the same number with a dollar sign", "$ 1,220,000" not in t and "1,220,000 $" not in t and "1,220,000 ر.س" not in t, t[:500])
        await pg.click("#cur button[data-c=USD]"); await pg.wait_for_timeout(900); t = await pg.inner_text(".price"); check("24c even when he picks the dollar", "$" not in t and "ر.ي" in t, t)
        call("/api/admin/prices", {"k21_sell": 52000, "k21_buy": 50000, "k24_sell": 61000, "k24_buy": 58000, "usd_rate": 535, "sar_rate": 140})
        await pg.goto(B + "/?x=3#p-" + r["code"]); await pg.wait_for_timeout(2500); t = await pg.inner_text(".price"); check("24d with a rate it is worked out", "2,280" in t and "$" in t, t)
        if SH: await pg.screenshot(path=os.path.join(SH, "bar_page.png"))
        await br.close()
        # the program
        br, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("go('prices')"); await pg.wait_for_timeout(500); await pg.fill("#p21s", "53000"); await pg.fill("#p21b", "51000")
        check("25 the price page shows what 24 would be", (await pg.get_attribute("#p24s", "placeholder")).replace(",", "") == str(round(53000 * 24 / 21)))
        await pg.fill("#p24s", "61500"); await pg.fill("#p24b", "59000")
        if SH: await pg.screenshot(path=os.path.join(SH, "bar_prices.png"))
        await pg.click("#v-prices button:has-text('اعتماد')"); await pg.wait_for_timeout(900)
        check("26 saved from the screen", s.current_prices()["k24_sell"] == 61500 and "61,500" in await pg.inner_text("#lastPrice"))
        await pg.evaluate("openAddPiece()"); await pg.wait_for_timeout(300)
        check("27 a set or a ring: 21 only", await pg.evaluate("[...$('ap_k').options].map(o=>o.text).join()") == "21")
        await pg.fill("#ap_ti", "سبيكة 10 جرام"); await pg.wait_for_timeout(200)
        check("28 the name picks the kind, the karat waits for a choice", await pg.evaluate("APK") == "سبيكة" and await pg.input_value("#ap_k") == "")
        n = len(s.list_pieces()); await pg.fill("#ap_w", "10"); await pg.fill("#ap_mv", "0"); await pg.click("#apSave"); await pg.wait_for_timeout(500)
        check("29 not saved before the karat is chosen", len(s.list_pieces()) == n and "عيار السبيكة" in await pg.inner_text("#toast"))
        await pg.select_option("#ap_k", "24"); await pg.click("#ap_or button >> nth=0")
        if SH: await pg.evaluate("$('toast').style.display='none'"); await pg.wait_for_timeout(200); await pg.screenshot(path=os.path.join(SH, "bar_new.png"))
        await pg.click("#apSave"); await pg.wait_for_timeout(1500)
        last = s.one("SELECT * FROM pieces ORDER BY rowid DESC LIMIT 1"); check("30 saved: a 24 bar of 10 g", len(s.list_pieces()) == n + 1 and last["type"] == "سبيكة" and last["karat"] == 24, dict(last))
        await pg.evaluate("openAddPiece()"); await pg.evaluate("apKind('سبيكة');$('ap_k').value='24';apKind('خاتم')")
        check("31 back to a ring: 21 again", await pg.input_value("#ap_k") == "21"); await pg.evaluate("closeModal()")
        await pg.evaluate("go('sale')"); await pg.wait_for_timeout(700); await pg.click("#ptabs span:has-text('سبائك')"); await pg.wait_for_timeout(600)
        t = await pg.inner_text("#v-sale"); check("32 the cashier has a «سبائك» tab with the bars only", "عيار 24" in t and "خاتم" not in t.split("سبائك")[-1], t[:200])
        if SH: await pg.screenshot(path=os.path.join(SH, "bar_sale.png"))
        check("33 no errors on the screens", not errs, errs); await br.close()
try: asyncio.run(screens())
finally: srv.terminate()
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
