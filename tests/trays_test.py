"""31 Dec 2026: trays (tally.py): how many and what each holds, a label for each, scanned in the count by the phone's camera, a reader there or the laptop's reader. Real site, real shop book, real Chrome."""
import asyncio, os, re, sys, tempfile, uuid, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import cv2, numpy as np
import core, label_print as LP, ops, pos_sync, sync_client, tally
from pos_harness import make_app, open_ui
from till_ui_help import free
from web import Server, LIMITS
from playwright.async_api import async_playwright
OK = N = 0
def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:900],)), flush=True)
for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % PORT
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
for q in (s, S): q.db.execute("UPDATE pieces SET status='inactive'"); q.db.commit()
s._quiet = True; s.create_user("sami", "سامي", "seller", "123456", br); api.login("owner", "123456")
for i in range(23): s.add_piece(o, "خاتم", 21, 3, "gram", 1000, br)
for i in range(9): s.add_piece(o, "سلسلة", 21, 8, "gram", 1000, br)
A1 = s.add_piece(o, "أسورة", 21, 12, "gram", 1000, br)["code"]
assert api.desk_do("on")["ok"]
for _ in range(6): sync_client.run_once(s, lock=app.lock)
# ---- the rules
E = lambda k, n, t=None, ts="2026-12-31 10:00:00", who="x": dict({"id": uuid.uuid4().hex, "k": k, "n": n, "ts": ts, "who": who}, **({"t": t} if t else {}))
D = lambda L: {e["id"]: e for e in L}
a, b, c = E("خواتم", 10, 1), E("خواتم", 7, 1, "2026-12-31 10:05:00"), E("خواتم", 10, 2)
check("1 the same tray counted again: its last count, never both, in any order", sum(e["n"] for e in tally.alive(D([a, b, c]))) == sum(e["n"] for e in tally.alive(D([c, b, a]))) == 17)
check("2 the later one taken back: the first stands again", sum(e["n"] for e in tally.alive(D([a, b, c, {"id": uuid.uuid4().hex, "x": b["id"], "ts": b["ts"], "who": "x"}]))) == 20)
check("3 written by hand beside the trays: added", sum(e["n"] for e in tally.alive(D([a, c, E("خواتم", 3)]))) == 23)
check("4 a tray's code is never a piece's", all(re.fullmatch(r"TR[1-9]\d{3}", tally.tray_code(k, n)) for k in tally.KINDS for n in (1, 200)) and len({tally.tray_code(k, n) for k in tally.KINDS for n in range(1, 201)}) == 1800)
import ast
js = re.search(r"TRKN=(\[.*?\])", open(ROOT + "/ui/index.html", encoding="utf-8").read()).group(1); jp = re.search(r"TRK=(\[.*?\])", open(ROOT + "/site/cashier.html", encoding="utf-8").read()).group(1)
check("5 the screens know the kinds in the same order", tuple(ast.literal_eval(js)) == tuple(ast.literal_eval(jp)) == tally.KINDS)
H = {"خواتم": {"num": True, "tray": 10, "n": 3}, "سلاسل": {"num": True, "tray": 5, "n": 2}}
check("6 what is typed is cleaned", tally.clean_how({"خواتم": {"num": True, "tray": 10, "n": 9999}, "أطقم": {"num": True, "tray": 5, "n": 5}, "حلق": {"num": True, "tray": "", "n": 4}, "سلاسل": {"num": True, "tray": 1e999, "n": "x"}}) == {"خواتم": {"num": True, "tray": 10, "n": 0}, "أطقم": {"num": True, "tray": 0, "n": 0}, "حلق": {"num": True, "tray": 0, "n": 0}, "سلاسل": {"num": True, "tray": 0, "n": 0}})
# ---- the labels
api.save_count_how(H); bad = []
for k, n in (("خواتم", 1), ("خواتم", 3), ("سلاسل", 2)):
    for dpi in (203, 300):
        for flip in (0, 1):
            g = np.array(LP.render_tail(tally.tray_label(s, k, n), dpi, 0, 0, bool(flip)).convert("L")); assert g.shape[1] == round(75 * dpi / 25.4)
            if cv2.QRCodeDetector().detectAndDecode(cv2.copyMakeBorder(cv2.resize(g, None, fx=3, fy=3, interpolation=0), 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=255))[0] != tally.tray_code(k, n): bad.append((k, n, dpi, flip))
check("7 every tray's label reads, either side of the roll", not bad, bad)
P_ = []; LP.print_tail = lambda lab, *a, **k: P_.append(lab["link"]); sys.platform = "win32"
check("8 printed: one label for each tray asked for", api.print_trays("خواتم", 2, 3, {"pr": "Z"})["data"] == 2 and P_ == ["TR1002", "TR1003"], P_)
check("9 a tray that isn't there is refused", not api.print_trays("خواتم", 1, 4)["ok"] and not api.print_trays("حلق", 1, 1)["ok"] and len(P_) == 2)
def boom(lab, *a, **k):
    if lab["tray"] == 3: raise OSError("printer_unavailable")
LP.print_tail = boom; check("10 the roll ends in the middle: he is told how many came out", api.print_trays("خواتم", 1, 3)["data"] == 2 and api.print_trays("خواتم", 3, 3)["data"] == "printer_unavailable"); LP.print_tail = lambda lab, *a, **k: P_.append(lab["link"])
sys.platform = "linux"
def film(name):
    out = cv2.VideoWriter(name + ".avi", cv2.VideoWriter_fourcc(*"MJPG"), 20, (1280, 720)); q = np.array(LP.render_tail(tally.tray_label(s, "خواتم", 1), 203).convert("L")); q = q[:, 250:415]; q = cv2.resize(q, None, fx=2.6, fy=2.6, interpolation=cv2.INTER_AREA)
    for k in range(60):
        im = np.full((720, 1280), 110, np.uint8); im[200:200 + q.shape[0], 430:430 + q.shape[1]] = q; out.write(cv2.cvtColor(im, cv2.COLOR_GRAY2BGR))
    out.release(); os.system("ffmpeg -loglevel error -y -i %s.avi -c:v mjpeg -q:v 3 %s.mjpeg" % (name, name)); return name + ".mjpeg"
SHOT = os.environ.get("SHOTS")
async def shot(g, n):
    if SHOT: await g.screenshot(path=SHOT + "/" + n + ".png")
async def main():
    async with async_playwright() as p:
        b, P, perr = await open_ui(p, api, viewport=(1366, 900)); api.save_count_how({})
        await P.evaluate("openSettings('counting')"); await P.wait_for_timeout(800); row = "#chBox [data-k='%s'] "
        await P.fill(row % "خواتم" + "[data-f=n]", "3"); await P.click(".sp-p[data-p=counting] > .btn"); await P.wait_for_timeout(300); check("11 a number of trays without what each holds is asked about", "كم يشيل" in await P.inner_text("#toast") and tally.how(s) == {})
        await P.fill(row % "خواتم" + "[data-f=tray]", "10"); await P.fill(row % "سلاسل" + "[data-f=tray]", "5"); await P.fill(row % "سلاسل" + "[data-f=n]", "2"); await shot(P, "t1_set")
        await P.click(row % "خواتم" + "button:has-text('اطبع')"); await P.wait_for_timeout(1000); check("12 typing is enough: saved, and the label is shown before printing", tally.how(s) == H and await P.evaluate("document.querySelector('#trPv').naturalWidth") > 500, tally.how(s)); await shot(P, "t2_print")
        sys.platform = "win32"; P_.clear(); await P.fill("#trA", "2"); await P.click("#trGo"); await P.wait_for_timeout(600); sys.platform = "linux"; check("13 printed from the window, only those asked for", P_ == ["TR1002", "TR1003"] and "انطبعت 2" in await P.inner_text("#toast"), (P_, await P.inner_text("#toast"))); await P.evaluate("closeModal()")
        cb = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + film(tempfile.mkdtemp() + "/v")])
        c = await cb.new_context(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True, permissions=["camera"]); g = await c.new_page(); errs = []; g.on("pageerror", lambda e: errs.append(str(e))); g.on("dialog", lambda x: asyncio.ensure_future(x.accept()))
        await g.goto(URL + "/cashier"); await g.fill("#u", "sami"); await g.fill("#p", "123456"); await g.click("#f button"); await g.wait_for_timeout(700); w = api.desk_state()["data"]["live"]["wait"]; assert api.desk_do("dev_ok", {"id": w[-1]["id"]})["ok"]; await g.wait_for_timeout(3300)
        await P.click("#nav a[data-v=shifts]"); await P.wait_for_timeout(300); await P.click("#subn button:has-text('الجرد')"); await P.wait_for_timeout(300); await P.click("text=بدء جرد جديد"); await P.wait_for_timeout(3500); await g.evaluate("refresh(true)"); await g.wait_for_timeout(500); await g.click("text=ابدأ الجرد"); await g.wait_for_timeout(400)
        await g.click("text=امسح بكاميرا الجوال"); await g.wait_for_selector(".ov [data-f]", timeout=15000); t = await g.inner_text(".ov"); check("14 the camera reads the tray: which one, full or not", "طبق خواتم رقم 1" in t and "كامل 10" in t, t); await shot(g, "t3_phone")
        await g.click(".ov [data-f]"); await g.wait_for_timeout(1500); check("15 one press; the label still in front of the camera doesn't ask again", await g.locator(".ov").count() == 0); await g.click("#ce")
        async def key(pg, code):
            for ch in code + "\n": await pg.evaluate("(c)=>dispatchEvent(new KeyboardEvent('keydown',c==='\\n'?{key:'Enter',code:'Enter'}:{key:c,code:/\\d/.test(c)?'Digit'+c:'Key'+c}))", ch)
            await pg.wait_for_timeout(400)
        await key(g, "TR1002"); await g.fill(".ov input", "000012"); await g.click(".ov [data-k]"); await g.wait_for_timeout(150); check("16 a piece's label read into the box isn't taken for a number", await g.locator(".ov").count() == 1); await g.fill(".ov input", "١"); await g.click(".ov [data-k]"); await g.wait_for_timeout(400)
        t = await g.inner_text("#cK"); check("17 the phone says what is left", "انعد 2 من 3 طبق، الباقي: 3" in t and "19" in t, t); await shot(g, "t4_left")
        await key(g, "TR3001"); check("18 a kind that is scanned piece by piece: said so", "تنمسح ملصق ملصق" in await g.inner_text("#toast")); await key(g, "TR1009"); check("19 a tray that isn't written", "مو مسجل" in await g.inner_text("#toast"))
        await P.wait_for_timeout(4500); t = await P.inner_text("#fcNums"); check("20 the laptop has them by itself", "انعد 2 من 3" in t and "سامي" in t, t)
        async def lap(code):
            await P.evaluate("(c)=>fcScan(c)", code); await P.wait_for_timeout(300)
        await lap("TR1001"); t = await P.inner_text("#modal"); check("21 the laptop's reader on a tray the phone counted: by whom, how many", "انعد من قبل: 10" in t and "سامي" in t, t); await shot(P, "t5_laptop"); await P.click("#trX")
        await lap("TR1003"); await P.fill("#trE", "6"); await P.click("#trK"); await P.wait_for_timeout(300)
        for x in ("TR2001",): await lap(x); await P.click("#trF"); await P.wait_for_timeout(300)
        await lap("TR2002"); await P.fill("#trE", "1"); await P.press("#trE", "Enter"); await P.wait_for_timeout(3800)
        await g.evaluate("refresh(true)"); await g.wait_for_timeout(500); await key(g, "TR1003"); t = await g.inner_text(".ov"); check("22 and the phone knows what the laptop counted", "انعد من قبل: 4" in t, t); await g.click(".ov [data-x]")
        await P.click("text=قارن بالمسجل"); await P.wait_for_timeout(1500); r = {x["k"]: x for x in await P.evaluate("FC.cmp")}; check("23 rings 10+9+4, chains 5+4: complete", r["خواتم"]["got"] == 23 and r["خواتم"]["ok"] and r["سلاسل"]["got"] == 9 and r["سلاسل"]["ok"], r)
        await lap("TR1001"); await P.fill("#trE", "2"); await P.click("#trK"); await P.wait_for_timeout(300); await P.click("text=قارن بالمسجل"); await P.wait_for_timeout(1200); r = {x["k"]: x for x in await P.evaluate("FC.cmp")}; check("24 a tray counted again changes its own number only", r["خواتم"]["got"] == 21 and r["خواتم"]["diff"] == -2, r)
        await lap("TR1001"); check("25 the same label straight after isn't asked twice", await P.evaluate("$('mbg').style.display") != "flex"); await P.wait_for_timeout(2600); await lap("TR1001"); await P.click("#trF"); await P.wait_for_timeout(300)
        await lap(A1); check("26 pieces are still read beside the trays", await P.evaluate("FC.S.found") == 1)
        await P.wait_for_timeout(800); await P.evaluate("closeCount()"); await P.wait_for_timeout(3500); x = s.one("SELECT status, result FROM stocktakes ORDER BY started_at DESC LIMIT 1"); z = json.loads(x["result"] or "{}"); check("27 finished: nothing missing", x["status"] == "closed" and not z["missing"] and z["short"] == 0 and z["found_n"] == z["expected_n"] == 33, z)
        check("28 no error on any screen", not (perr + errs), perr + errs)
        print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
