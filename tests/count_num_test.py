"""The count by number and with the sellers' phones (tally.py, desk.count_*): a real site, a real shop program, real Chrome for the laptop and two phones."""
import asyncio, json, os, random, sys, tempfile, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import cv2, numpy as np, qrcode
import core, desk, ops, pos_sync, reports, sync_client, tally
from pos_harness import make_app, open_ui
from till_ui_help import free, gold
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
s._quiet = True
for u, n in (("sami", "سامي"), ("walid", "وليد")): s.create_user(u, n, "seller", "123456", br)
R = [s.add_piece(o, "خاتم", 21, 3 + i / 100, "gram", 1000, br)["code"] for i in range(100)]
B = [s.add_piece(o, "حزام", 21, 40 + i, "gram", 1000, br, title="حزام ورد %d" % i)["code"] for i in range(8)]
E_ = [s.add_piece(o, "حلق", 21, 5, "gram", 1000, br)["code"] for _ in range(20)]
def mkset(t, slots): return s.create_set(o, t, [{"slot": x, "weight": 10} for x in slots], making_value=1000, branch_id=br)
W5 = [mkset("طقم خمسة %d" % i, ["سلسلة", "حلق", "خاتم", "كف", "حزام"]) for i in range(3)]; W2 = [mkset("طقم اثنين %d" % i, ["سلسلة", "حلق"]) for i in range(4)]
setp = lambda c: {p["set_slot"]: p["code"] for p in s.q("SELECT code, set_slot FROM pieces WHERE set_code=?", (c,))}
sc = [r["set_code"] for r in s.q("SELECT DISTINCT set_code FROM pieces WHERE set_code IS NOT NULL AND status='available' ORDER BY set_title")]
two, five = [c for c in sc if len(setp(c)) == 2], [c for c in sc if len(setp(c)) == 5]
def go(n=1):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)
while S.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"] < s.one("SELECT COUNT(*) n FROM pieces WHERE status='available'")["n"]: go()
go()
E = lambda k, n, **x: dict({"id": uuid.uuid4().hex, "k": k, "n": n, "ts": core.now(), "who": "x"}, **x)
rows = lambda: list(ops._expected(s, None).values())
H = {k: {"num": True, "tray": 42 if k == "خواتم" else 0} for k in ("خواتم", "حلق", "أطقم")}
def cmp(ent, h=H): return {r["k"]: r for r in tally.compare(rows(), h, {e["id"]: e for e in ent})}
# ---- the numbers
ks = tally.kinds(rows())
check("1 a set's pieces are sets, not rings or earrings", ks[setp(five[0])["خاتم"]] == "أطقم" and ks[R[0]] == "خواتم" and list(ks.values()).count("أطقم") == 23)
c = cmp([E("خواتم", 42), E("خواتم", 42), E("خواتم", 16)]); check("2 trays in any order: only the total counts", c["خواتم"]["ok"] and c["خواتم"]["got"] == 100 and c["حلق"]["got"] is None)
allsets = [E("أطقم", 5) for _ in range(3)] + [E("أطقم", 2) for _ in range(4)]
check("3 sets: one press each, all there", cmp(allsets)["أطقم"]["ok"])
c = cmp(allsets[1:] + [E("أطقم", 4)])["أطقم"]; check("4 a belt gone without a sale: only the sets of five are shown to look at", c["diff"] == -1 and c["off"] == {4: 1, 5: -1} and [x["n"] for x in c["look"]] == [5, 5, 5], c)
c = cmp(allsets[1:-1] + [E("أطقم", 4), E("أطقم", 3)])["أطقم"]; check("5 the same number of pieces but laid with another set: not called complete", c["diff"] == 0 and not c["ok"], c)
c = cmp(allsets[1:] + [E("أطقم", 4), E("حلق", 21)]); check("6 a set's earring laid with the earrings: both sides point at each other", c["أطقم"]["with"] == "حلق" and c["حلق"]["with"] == "أطقم")
e = E("خواتم", 42); check("7 taken back", cmp([e, {"id": uuid.uuid4().hex, "x": e["id"], "ts": core.now(), "who": "x"}, E("خواتم", 100)])["خواتم"]["got"] == 100)
check("8 the same list put together twice, in another order: the same", tally.alive({x["id"]: x for x in allsets}) == tally.alive({x["id"]: x for x in reversed(allsets + allsets)}))
bad = tally.clean([{"id": "zz", "k": "خواتم", "n": 1}, E("خواتم", -1), E("خواتم", "abc"), E("لا شي", 3), E("أطقم", 99), E("خواتم", 10 ** 9), None, 5, E("خواتم", 3)]); check("9 nonsense is dropped", len(bad) == 1 and bad[0]["n"] == 3, bad)
# ---- a sale changes what is expected, by itself
api.login("owner", "123456"); assert api.create_sale({"items": [{"code": setp(five[0])["حزام"]}, {"code": R[0]}, {"code": setp(two[0])["سلسلة"]}], "customer_name": "عميل", "pay_method": "cash"})["ok"]
c = cmp([E("خواتم", 99)] + allsets[1:-1] + [E("أطقم", 4), E("حلق", 21)]); check("10 a belt, a ring and a chain sold: the set is of four, the lone earring is with the earrings", all(r["ok"] for r in c.values()), c)
check("11 the choice is the owner's, and cleaned", api.save_count_how({"خواتم": {"num": True, "tray": 42}, "حلق": {"num": True, "tray": 9999}, "أطقم": {"num": True, "tray": 7}, "x": {"num": True}})["data"] == {"خواتم": {"num": True, "tray": 42, "n": 0}, "حلق": {"num": True, "tray": 0, "n": 0}, "أطقم": {"num": True, "tray": 0, "n": 0}})
SHOT = os.environ.get("SHOTS")
async def shot(g, n, full=False):
    if SHOT: await g.screenshot(path=SHOT + "/" + n + ".png", full_page=full)

def film(codes, name):
    out = cv2.VideoWriter(name + ".avi", cv2.VideoWriter_fourcc(*"MJPG"), 20, (1280, 720)); bg = np.full((720, 1280), 110, np.uint8)
    for c in [None] + codes + [None] * 4:
        for k in range(20):
            im = bg.copy()
            if c:
                q = qrcode.QRCode(border=3, error_correction=1); q.add_data("https://almshrqigold.com/p/" + c); q.make(); m = cv2.resize(np.array(q.make_image().convert("L")), (160, 160), interpolation=cv2.INTER_AREA); im[280 + k:440 + k, 500 + 6 * k:660 + 6 * k] = m
            out.write(cv2.cvtColor(im, cv2.COLOR_GRAY2BGR))
    out.release(); os.system("ffmpeg -loglevel error -y -i %s.avi -c:v mjpeg -q:v 3 %s.mjpeg" % (name, name)); return name + ".mjpeg"

async def main():
    global api
    assert api.desk_do("on")["ok"]; go(2)
    async with async_playwright() as p:
        b, P, perr = await open_ui(p, api, viewport=(1366, 900))
        await P.evaluate("openSettings('counting')"); await P.wait_for_timeout(900); check("12 «طريقة الجرد» in the settings, as saved", await P.locator("#chBox .ch-r").count() == 9 and await P.input_value("[data-k='خواتم'] input") == "42"); await shot(P, "c_settings")
        await P.click("[data-k='سلاسل'] .bseg button:has-text('عد')"); await P.click(".sp-p[data-p=counting] > .btn"); await P.wait_for_timeout(600); check("13 changed and saved there", "سلاسل" in tally.how(s)); api.save_count_how(H)
        d = tempfile.mkdtemp(); f = film(B[:5] + [B[1]], d + "/v")
        cb = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + f])
        async def phone(u):
            c = await cb.new_context(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True, permissions=["camera"]); g = await c.new_page(); g.errs = []; g.on("pageerror", lambda e: g.errs.append(str(e))); g.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await g.goto(URL + "/cashier"); await g.fill("#u", u); await g.fill("#p", "123456"); await g.click("#f button"); await g.wait_for_timeout(700)
            w = api.desk_state()["data"]["live"]["wait"]; assert api.desk_do("dev_ok", {"id": w[-1]["id"]})["ok"]; await g.wait_for_timeout(3300); return g
        A, Z = await phone("sami"), await phone("walid")
        check("14 no count open: nothing about it on the phone", "الجرد" not in await A.inner_text("#app")); await A.fill("#oc", "0"); await A.click("#v .b.g"); await A.wait_for_timeout(600); await shot(A, "c_ph_sale")
        x = await A.evaluate("look('count',{id:'0123456789',codes:[]}).then(()=>'in',e=>e.e)"); check("15 and the shop refuses a phone that asks anyway", x == "انتهى الجرد", x)
        await P.click("#nav a[data-v=shifts]"); await P.wait_for_timeout(300); await P.click("#subn button:has-text('الجرد')"); await P.wait_for_timeout(300); await P.click("text=بدء جرد جديد"); await P.wait_for_timeout(3500)
        for g in (A, Z): await g.evaluate("refresh(true)"); await g.wait_for_timeout(500)
        t = await A.inner_text("#app"); check("16 the count began on the laptop: the button is on the sale page", "بدأ الجرد" in t and "ابدأ الجرد" in t); await shot(A, "c_ph_start")
        await A.click("text=ابدأ الجرد"); await A.wait_for_timeout(500); t = await A.inner_text("#v"); await shot(A, "c_ph_count", True)
        check("17 camera, reader and numbers in one page, never the expected number", "امسح بكاميرا الجوال" in t and "طبق كامل 42" in t and "99" not in t, t)
        await A.click("text=امسح بكاميرا الجوال"); got = False
        for i in range(120):
            await A.wait_for_timeout(100)
            if not got and await A.evaluate("!!document.querySelector('#cam.new #cs small')&&/حزام/.test(document.querySelector('#cs').innerText)"): got = True; await shot(A, "c_ph_cam")
            if int(await A.inner_text("#cn0")) >= 5 and got: break
        check("18 the camera counts the belts, each by its name", int(await A.inner_text("#cn0")) == 5 and got, await A.inner_text("#cam"))
        await A.click("#ce"); await Z.click("#n [data-t=count]"); await Z.wait_for_timeout(300)
        async def key(g, code):
            for ch in code + "\n": await g.evaluate("(c)=>dispatchEvent(new KeyboardEvent('keydown',c==='\\n'?{key:'Enter',code:'Enter'}:{key:c,code:/\\d/.test(c)?'Digit'+c:'Key'+c}))", ch)
            await g.wait_for_timeout(500)
        await key(Z, B[0]); t = await Z.inner_text("#toast"); check("19 the second phone reads one the first had: red, «counted by Sami»", "عند سامي" in t, t)
        for c in B[5:7]: await key(Z, c)
        gone = R[0]; await key(Z, gone); t = await Z.inner_text("#cS"); check("20 a sold piece's label: put aside, and why", "مباعة" in t and gone in t, t)
        await P.wait_for_timeout(4500); st = await P.evaluate("[FC.S.cats['أحزمة'].f,FC.al.length,document.querySelector('#fcWho').innerText]")
        check("21 the laptop has it all by itself: belts, the alert, who read how many", st[0] == 7 and st[1] == 1 and "سامي" in st[2] and "وليد" in st[2], st)
        # by number, from both phones and the laptop
        await A.click("text=طبق كامل 42"); await A.click("text=طبق ناقص"); await A.fill(".ov input", "2"); await A.click(".ov .g"); await A.wait_for_timeout(300)
        await Z.evaluate("Cn.num('خواتم')"); await Z.fill(".ov input", "17"); await Z.click(".ov .g")
        for n in (4, 5, 5): await Z.click(".six .b:has-text('%d')" % n)
        await Z.click(".six .b:has-text('6')"); await Z.locator("text=تراجع").last.click(); await Z.wait_for_timeout(300)
        await P.wait_for_timeout(4000)
        for n in (2, 2, 2): await P.evaluate("fcPut({k:'أطقم',n:%d})" % n)
        await P.evaluate("fcPut({k:'حلق',n:20})"); await P.wait_for_timeout(500); await shot(P, "c_laptop", True); t = await P.inner_text("#fcNums"); check("22 before asking, the laptop doesn't say what is expected either", "ناقص" not in t.replace("طبق ناقص", "") and "99" in t, t)
        await P.click("text=قارن بالمسجل"); await P.wait_for_timeout(1500); t = await P.inner_text("#fcNums"); await shot(P, "c_laptop_cmp", True)
        check("23 rings complete from three hands, one earring short", t.count("مكتمل") == 2 and "ناقص 1" in t, t)
        await P.evaluate("fcAgain('حلق')"); await P.wait_for_timeout(500); await P.evaluate("fcPut({k:'حلق',scan:true})"); await P.wait_for_timeout(4000); await A.evaluate("refresh(true)"); await A.wait_for_timeout(600)
        t = await A.inner_text("#v"); check("24 the earrings turned to scanning: the phones know", "تغيّرت للمسح" in t and "حلق" in t, t)
        lone = setp(two[0])["حلق"]; ear = E_ + [lone]
        for c in ear[:-1]: await key(Z, c)
        # the line is cut in the middle: the phone keeps reading
        await Z.context.set_offline(True); await key(Z, B[7]); await Z.wait_for_timeout(800); t = await Z.inner_text("#cL"); check("25 no internet: the phone goes on and keeps it", "محفوظة في الجهاز" in t and "1" in t, t)
        await Z.context.set_offline(False); await Z.wait_for_timeout(6500); check("26 back: sent by itself", await Z.inner_text("#cL") == "" and S.one("SELECT 1 FROM desk_cnt WHERE code=?", (B[7],)))
        await A.click("#cD"); await Z.click("#cD"); await P.wait_for_timeout(4000)
        await P.evaluate("closeCount()"); await P.wait_for_timeout(3500); r = s.one("SELECT status, result FROM stocktakes ORDER BY started_at DESC LIMIT 1"); res = json.loads(r["result"] or "{}")
        check("27 finished: the one missing earring by its name, the rest complete", r["status"] == "closed" and [m["code"] for m in res["missing"]] == [lone] and res["short"] == 0 and res["found_n"] == res["expected_n"] - 1 and len(res["kinds"]) == 2, (r["status"], {k: v for k, v in res.items() if k != "extra"}))
        await A.evaluate("refresh(true)"); await A.wait_for_timeout(600); check("28 the count is over: gone from the phones", "امسح بكاميرا" not in await A.inner_text("#v") and S.setting("desk_count") is None)
        z = reports.counts(s)[0]; check("29 the day's report has the numbers", z["missing_n"] == 1 and {k["k"] for k in z["kinds"]} == {"خواتم", "أطقم"}, z)
        n = s.one("SELECT title, body FROM notifications WHERE kind='count' OR title LIKE '%جرد%' ORDER BY ts DESC LIMIT 1") if s.one("SELECT 1 FROM pragma_table_info('notifications') WHERE name='ts'") else s.q("SELECT * FROM notifications")[-1]; check("30 the owner's message too", "خواتم بالعدد: 99" in n["body"], n)
        check("31 no error on any screen", not (perr + A.errs + Z.errs), perr + A.errs + Z.errs)
        # a plain count, everything scanned, no numbers: as before
        api.save_count_how({}); r = api.stocktake_start()["data"]; bd = api.stocktake_board(r["id"])["data"]; api.stocktake_add(r["id"], [{"code": p["code"], "ts": core.now()} for p in bd["pieces"]]); r = api.stocktake_close(r["id"])["data"]["result"]
        check("32 without numbers the count is exactly what it was", bd["how"] == {} and r["found_n"] == r["expected_n"] and not r["missing"] and r["found_g"] == r["expected_g"] and r["kinds"] == [], r)
        print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
