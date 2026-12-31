"""31 Dec 2026: selling from a phone the way the shop's program does (camera, making, longer/shorter, currency, the name by voice), the owner and the accountant too;
the paper out of the laptop's printer by itself; the cuttings; the discounts report. A real site, a real shop book, the real print thread (the printer itself is a fake), real Chrome."""
import asyncio, base64, io, json, os, sys, tempfile, threading, time, uuid, wave
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import cv2, numpy as np, qrcode
import app as A_, core, cuts, desk, desk_print, ops, pos_sync, reports, sync_client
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
s._quiet = True; api.login("owner", "123456")
s.create_user("sami", "سامي", "seller", "123456", br); s.create_user("acc", "المحاسب", "accountant", "12345678", br)
P_ = [s.add_piece(o, "سلسلة", 21, 10 + i, "gram", 3000, br, title="سلسلة ورد %d" % i, origin="دبي أصلي" if i == 0 else "")["code"] for i in range(14)]
FX = s.add_piece(o, "خاتم", 21, 4, "fixed", 20000, br, title="خاتم مقطوع")["code"]
def go(n=1):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)
assert api.desk_do("on")["ok"]; go(6)
# the printer: what reaches it, and when
OUT, TROUBLE = [], []
def fake(self, no, opts=None):
    with self._app.lock: assert s.one("SELECT 1 FROM invoices WHERE number=?", (no,)) or s.one("SELECT 1 FROM vouchers WHERE number=?", (no,)), no
    OUT.append((no, dict(opts or {}), time.time())); return {"ok": True, "data": TROUBLE.pop(0) if TROUBLE else True}
A_.Api.print_invoice = fake
api.print_opts({"pr": "EPSON L3250", "margin": 4, "color": "1", "bad": {"x": 1}})
check("1 this laptop's own printer choice is kept for papers nobody presses for", desk_print.opts(s) == {"pr": "EPSON L3250", "margin": 4, "color": "1"})
PR = desk_print.Printer(app, force=True); PR.start()
# ---- the label's word
check("2 the word reaches the label, a wrong one doesn't, and it can be put right", s.label(P_[0])["origin"] == "دبي أصلي" and api.set_origin(P_[0], "وطني محلي")["data"]["origin"] == "وطني محلي" and not api.set_origin(P_[0], "سويسري")["ok"])
import label_print as LP
def reads(im):
    g = np.array(im.convert("L")); g = cv2.copyMakeBorder(cv2.resize(g, None, fx=3, fy=3, interpolation=0), 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=255); return cv2.QRCodeDetector().detectAndDecode(g)[0]
bad = []
for typ in ("خاتم", "حلق", "سلسلة"):
    for w in core.ORIGINS:
        for up in (0, 1):
            for st in LP.LABEL_STYLES:
                for flip in (False, True):
                    l = dict(code="A000123", type=typ, karat=21, weight=12.35, link="https://almshrqigold.com/p/A000123"); l["link"] = l["link"].upper() if up else l["link"]
                    a, b = LP.render_tail(dict(l, origin=w), 203, 0, 0, flip, False, st), LP.render_tail(l, 203, 0, 0, flip, False, st)
                    if reads(a) != l["link"]: bad.append((typ, w, up, st, flip, "read"))
                    if typ != "حلق":                                    # the QR and the writing stay dot for dot where they were
                        d = np.array(a) != np.array(b)
                        if (np.array(b)[d] == 0).any(): bad.append((typ, w, up, st, flip, "moved"))
check("3 every kind, design and roll side: the QR reads, and it hasn't moved a dot", not bad, bad[:4])
# ---- the cuttings by hand
check("4 cuttings: written in, taken out, put right by the scale", api.cuts_move("in", 50, "أول رصيد")["ok"] and not api.cuts_move("out", 60)["ok"] and api.cuts_move("out", 5)["ok"] and api.cuts_move("weigh", 44)["data"]["have"][0]["g"] == 44)
SEL = type(api)(app); SEL.login("sami", "123456"); check("5 not for a seller", not SEL.cuts_board()["ok"] and not SEL.cuts_move("in", 1)["ok"])

def film(codes, name):
    out = cv2.VideoWriter(name + ".avi", cv2.VideoWriter_fourcc(*"MJPG"), 20, (1280, 720)); bg = np.full((720, 1280), 110, np.uint8)
    for c in [None] + codes + [None] * 3:
        for k in range(24):
            im = bg.copy()
            if c:
                q = qrcode.QRCode(border=3, error_correction=1); q.add_data("https://almshrqigold.com/p/" + c); q.make(); m = cv2.resize(np.array(q.make_image().convert("L")), (170, 170), interpolation=cv2.INTER_AREA); im[270 + k:440 + k, 540:710] = m
            out.write(cv2.cvtColor(im, cv2.COLOR_GRAY2BGR))
    out.release(); os.system("ffmpeg -loglevel error -y -i %s.avi -c:v mjpeg -q:v 3 %s.mjpeg" % (name, name)); return name + ".mjpeg"
def voice_file(p):                       # half a second of quiet, a second and a half of «speech», quiet
    r = 48000; t = np.arange(int(r * 1.5)) / r; x = np.concatenate([np.zeros(r // 2), .4 * np.sin(2 * np.pi * 180 * t) * (1 + np.sin(2 * np.pi * 4 * t)) / 2 + .05, np.zeros(r * 4)])
    w = wave.open(p, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(r); w.writeframes((x * 32000).astype("<i2").tobytes()); w.close(); return p
class V:
    got = []
    def name_from_voice(self, raw, kind="name"): V.got.append(raw); return "محمد أحمد علي", None
site.voice = V()
SHOT = os.environ.get("SHOTS")
async def shot(g, n):
    if SHOT: await g.screenshot(path=SHOT + "/" + n + ".png")

async def main():
    async with async_playwright() as p:
        b, L, perr = await open_ui(p, api, viewport=(1366, 900)); d = tempfile.mkdtemp()
        cb = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required",
              "--use-file-for-fake-video-capture=" + film([P_[0], P_[1], P_[0]], d + "/v"), "--use-file-for-fake-audio-capture=" + voice_file(d + "/a.wav")])
        async def dev(u, pw="123456", w=390, h=780, touch=True):
            c = await cb.new_context(viewport={"width": w, "height": h}, has_touch=touch, is_mobile=touch, permissions=["camera", "microphone"]); g = await c.new_page(); g.errs = []
            g.on("pageerror", lambda e: g.errs.append(str(e))); g.on("dialog", lambda x: asyncio.ensure_future(x.accept())); await g.goto(URL + "/cashier"); await g.fill("#u", u); await g.fill("#p", pw); await g.click("#f button"); await g.wait_for_timeout(700)
            w_ = (await asyncio.to_thread(api.desk_state))["data"]["live"]["wait"]; assert (await asyncio.to_thread(api.desk_do, "dev_ok", {"id": w_[-1]["id"]}))["ok"]; await g.wait_for_timeout(3200); await g.fill("#oc", "0"); await g.click("#v .b.g"); await g.wait_for_timeout(700); return g
        A = await dev("sami"); await shot(A, "1_sale")
        await A.click("#sm")
        for _ in range(100):
            await A.wait_for_timeout(100)
            if await A.evaluate("CART.length") >= 2: break
        await A.wait_for_timeout(300); await shot(A, "2_camera")
        await A.wait_for_timeout(1500); check("6 the phone's camera puts the pieces in the bill, each once, with its price", [x["code"] for x in await A.evaluate("CART")] == P_[:2], await A.evaluate("CART"))
        await A.click("#ce"); await A.click("#cart .ln >> nth=0 >> div")
        await A.fill("#em", "9999"); await A.wait_for_timeout(100); check("7 the making never goes above the piece's own", await A.evaluate("num(document.querySelector('#ek').innerText)") == 30000)
        await A.fill("#em", "2500"); await A.click(".stp [data-s='0.5']"); await A.click(".stp [data-s='0.5']"); await A.wait_for_timeout(100); await shot(A, "3_edit"); await A.click("#ey")
        await A.click("#cart .ln >> nth=1 >> div"); await A.fill("#er", "-2"); await A.click("#ey")
        gp = S.gram_price(21, "sell"); want = round(11 * gp + 11 * 2500) + round(9 * gp + 9 * 3000); check("8 longer and shorter, and the making: the amount on the screen", await A.evaluate("sum()") == want, (await A.evaluate("sum()"), want))
        await A.click("#mb"); await A.wait_for_timeout(500); on = await A.evaluate("document.querySelector('#mb').className"); await shot(A, "4_voice")
        for _ in range(80):
            await A.wait_for_timeout(100)
            if await A.input_value("#cn"): break
        w = wave.open(io.BytesIO(V.got[0])) if V.got else None
        check("9 he says the name, it stops by itself and is written", "on" in on and await A.input_value("#cn") == "محمد أحمد علي" and w and w.getframerate() == 16000 and 1 < w.getnframes() / 16000 < 6, (on, V.got and len(V.got[0])))
        await A.click("#cur [data-c=SAR]"); await A.click("#ok"); await A.wait_for_timeout(200); check("10 the currency's amount is asked for", "ريال السعودي" in await A.inner_text("#toast")); await A.fill("#fx", "9000"); await A.fill("#ph", "771234567"); await A.evaluate("document.querySelector('#cur').scrollIntoView()"); await shot(A, "5_pay")
        t0 = time.time(); await A.click("#ok")
        for _ in range(150):
            await A.wait_for_timeout(50)
            if OUT: break
        el = time.time() - t0; await A.wait_for_timeout(1400); no = OUT[0][0] if OUT else ""
        check("11 the paper came out of the laptop's printer by itself (%.1f s after «دفع»), with its margins" % el, len(OUT) == 1 and el < 5 and OUT[0][1]["margin"] == 3, OUT); t = await A.inner_text(".ov"); check("12 he sees that it printed", "انطبعت من طابعة المحل" in t and "واتساب" in t, t); await shot(A, "6_printed")
        a, z = s.invoice(no), S.invoice(no)
        check("13 the two books say the same", a["total"] == z["total"] == want and a["pay_currency"] == z["pay_currency"] == "SAR" and a["pay_foreign"] == 9000 and [(x["weight"], x["making"], x["resize"]) for x in a["items"]] == [(x["weight"], x["making"], x["resize"]) for x in z["items"]] == [(11.0, 27500, 1.0), (9.0, 27000, -2.0)], (a, z))
        check("14 the cuttings: one gram out, two in", cuts.balance(s) == 45 and cuts.balance(S) == 1, (cuts.balance(s), cuts.balance(S)))
        await A.click("[data-pr]"); await A.click("[data-pr]", force=True); await A.wait_for_timeout(2500); check("15 pressed twice quickly: one more paper, not two", len(OUT) == 2, OUT)
        TROUBLE.append("printer_unavailable"); await A.wait_for_timeout(2600); await A.click("[data-pr]"); await A.wait_for_timeout(2500); t = await A.inner_text(".ov"); check("16 the printer is off: he is told why", "الطابعة طافية" in t and await A.locator("[data-lp]").is_visible(), t); await A.click(".ov [data-x]")
        TROUBLE.extend(["busy", "busy"])
        # the owner from his phone, on a cashier machine the accountant
        O = await dev("owner"); check("17 the owner is in, with a drawer of his own", "سامي" not in await O.inner_text("header") and S.one("SELECT COUNT(*) n FROM shifts WHERE desk IS NOT NULL")["n"] == 2)
        s.set_setting("min_making_gram", 1500); go(2)
        async def sale(g, code, mk, nm="عميل"):
            await g.fill("#sc", code); await g.press("#sc", "Enter"); await g.wait_for_timeout(400); await g.click("#cart .ln >> nth=0 >> div"); await g.fill("#em", str(mk)); await g.click("#ey"); await g.fill("#cn", nm); await g.click("#ok"); await g.wait_for_timeout(1200)
        await sale(A, P_[2], 1000); check("18 the shop's lowest making holds for a seller", "أقل من المسموح" in await A.inner_text("#toast"), await A.inner_text("#toast"))
        n0 = len(OUT); await sale(O, P_[3], 1000); await O.wait_for_timeout(3500); check("19 not for the owner, as in the program; a busy printer is waited for", len(OUT) == n0 + 3 and len({x[0] for x in OUT[n0:]}) == 1, OUT[n0:]); await O.click(".ov [data-x]")
        await O.fill("#sc", FX); await O.press("#sc", "Enter"); await O.wait_for_timeout(400); await O.click("#cart .ln >> nth=0 >> div"); check("20 a piece with a fixed making", "للقطعة" in await O.inner_text(".ov")); await O.fill("#em", "15000"); await O.click("#ey"); await O.fill("#cn", "عميل"); await O.click("#ok"); await O.wait_for_timeout(2500)
        check("21 on the laptop's book it is the owner's own sale", s.one("SELECT user_id u FROM invoices WHERE number=?", (OUT[-1][0],))["u"] == o); await O.click(".ov [data-x]")
        C = await dev("acc", "12345678", 1280, 800, False); await C.click("#n [data-t=buy]"); await C.fill("#cn", "بائع ذهب"); await C.fill("#bl [data-k=w]", "3"); n0 = len(OUT); await C.click("#bo"); await C.wait_for_timeout(2500); check("22 the accountant buys gold, the voucher prints by itself", len(OUT) == n0 + 1 and "KP" in OUT[-1][0], OUT[n0:]); await C.click(".ov [data-x]"); await C.click("#n [data-t=sale]"); await C.wait_for_timeout(300); await shot(C, "7_wide")
        # the discounts
        r = reports.discounts(s, core.today().isoformat(), core.today().isoformat()); w = {x[0]: x[2] for x in reports.by_who(r)}; on = s.user(o)["name"]
        check("23 who gave a discount, how much, on which piece, the owner's too", w == {"سامي": 5500, on: 2000 * 13 + 5000} and {x["code"] for x in r} == {P_[0], P_[3], FX}, r)
        await L.click("#nav a[data-v=shifts]"); await L.wait_for_timeout(500); await L.evaluate("(async()=>{const a=api;api=async(m,...x)=>{const r=await a(m,...x);if(m==='day_status'){r.count='closed';r.shift=false;r.drawer_diff=0;r.desks={open:[],wait:[]}}return r};await loadDay();api=a})()"); await L.wait_for_timeout(500); t = await L.inner_text("#dayBox"); await shot(L, "8_day"); check("24 in the end of the day on the laptop", "الخصومات اليوم" in t and "سامي" in t and P_[0] in t, t)
        await L.evaluate("RP.kind='disc';go('dash')"); await L.wait_for_timeout(1200); await shot(L, "9_report"); check("25 and in the reports", "سلسلة ورد 0" in await L.inner_text("#rpDet"), await L.inner_text("#rpDet"))
        import sheet; dd = reports.sheet_doc(s, "disc", core.today().isoformat(), core.today().isoformat(), True); reports.sheet_doc(s, "cuts", core.today().isoformat(), core.today().isoformat(), True); check("26 printed or in Excel too", dd["total"][5] == 36500 and len(dd["rows"]) == 3, dd)
        await L.evaluate("RP.kind='cuts';rpTabs();rpDet()"); await L.wait_for_timeout(500); await L.evaluate("go('pieces')"); await L.wait_for_timeout(500); await L.click("#cutsB"); await L.wait_for_timeout(600); await shot(L, "10_cuts"); t = await L.inner_text("#modal"); check("27 the cuttings' window", "45.00" in t and "تطويل" in t and "تقصير" in t and "وزن فعلي" in t, t); await L.fill("#cutG", "5"); await L.click("#modal .btn.gold"); await L.wait_for_timeout(600); check("28 added by hand", cuts.balance(s) == 50)
        await L.evaluate("openAddPiece()"); await L.wait_for_timeout(400); await shot(L, "11_add"); await L.fill("#ap_w", "5"); await L.click("#apSave"); await L.wait_for_timeout(400); check("29 a piece isn't saved before its origin is chosen", "اختر المصدر" in await L.inner_text("body") and await L.locator("#ap_or").count() == 1)
        await L.click("#ap_or button:has-text('خليجي')"); await L.click("#apSave"); await L.wait_for_timeout(1200); check("30 saved with it", s.one("SELECT origin FROM pieces ORDER BY rowid DESC LIMIT 1")["origin"] == "خليجي مستورد"); await L.wait_for_timeout(500); await shot(L, "12_label")
        # voided: the gold goes back
        r = await asyncio.to_thread(api.void_invoice, no, "تجربة"); check("31 voided: the cuttings and the pieces as they were, on both books", r["ok"] and cuts.balance(s) == 49 and cuts.balance(S) == 0 and s.piece(P_[0])["weight"] == S.piece(P_[0])["weight"] == 10, (r, cuts.balance(s), cuts.balance(S)))
        # the laptop away
        PR.off = True; await asyncio.sleep(1); PR.join(30); desk_print._SEEN.clear(); n0 = len(OUT); await sale(A, P_[4], 3000); await A.wait_for_timeout(600); t = await A.inner_text(".ov"); check("32 the laptop is away: the sale is done, and he is told about the paper", "تمت الفاتورة" in t and "ما فيه لابتوب" in t and len(OUT) == n0, t); await shot(A, "13_away")
        pr2 = desk_print.Printer(app, force=True); pr2.start(); await A.wait_for_timeout(6500); check("33 it comes back: the paper comes out, once", len(OUT) == n0 + 1 and "انطبعت" in await A.inner_text(".ov"), (OUT[n0:], await A.inner_text(".ov")))
        pr2.off = True; pr2.join(30); await A.click(".ov [data-x]"); await sale(A, P_[5], 3000); S.db.execute("UPDATE desk_job SET at=at-700 WHERE st='new'"); S.db.commit(); n0 = len(OUT); pr3 = desk_print.Printer(app, force=True); pr3.start(); await A.wait_for_timeout(3000); check("34 a paper nobody took in ten minutes doesn't come out in the morning", len(OUT) == n0)
        # an answer lost on the way: asked again under the same name, printed once
        x = desk_print.Printer(app, force=True); x.done["j"] = {"ok": True, "why": ""}; x._api = lambda: type("Z", (), {"_server_post": lambda self, *a, **k: {"jobs": [{"id": "j", "no": "X"}]}})(); n0 = len(OUT); x.round(0); x.round(0); check("35 the same order twice: one paper, two answers", len(OUT) == n0 and [a["id"] for a in x.ack] == ["j"] and x.ack[0]["ok"])
        def j(body, key=KEY):
            import urllib.request, urllib.error
            try: return json.loads(urllib.request.urlopen(urllib.request.Request(URL + "/api/pos/desk", json.dumps(dict(body, key=key)).encode(), {"Content-Type": "application/json"}), timeout=30).read())
            except urllib.error.HTTPError as e: return {"st": e.code}
        check("36 without the shop's key no one gets the papers", (await asyncio.to_thread(j, {"op": "print", "wait": 0}, "nope")).get("st") in (400, 403))
        x = await A.evaluate("look('print',{number:%s}).then(()=>'in',e=>e.e)" % json.dumps(OUT[-1][0] if "KP" in OUT[-1][0] else s.one("SELECT number FROM invoices WHERE user_id=? ORDER BY rowid DESC", (o,))["number"])); check("37 a seller prints only his own", x == "الفاتورة غير موجودة عندك", x)
        S.set_setting("desk_said", {"day": desk._today(), "n": desk.SAY}); x = await A.evaluate("post('voice',{audio:btoa('RIFF'+'x'.repeat(4000))}).then(()=>'in',e=>e.e)"); check("38 the day's limit on said names", "حد الصوت" in x, x)
        # a hundred orders while the laptop is asking: every one once
        check("39 no error on any screen", not (perr + A.errs + O.errs + C.errs), perr + A.errs + O.errs + C.errs)
        go(3); x = [s.one("SELECT COUNT(*) n, SUM(total) t FROM invoices WHERE desk IS NOT NULL AND status='ok'"), S.one("SELECT COUNT(*) n, SUM(total) t FROM invoices WHERE desk IS NOT NULL AND status='ok'")]; check("40 at the end the books agree", x[0] == x[1] and not s.one("SELECT 1 FROM notifications WHERE title LIKE '%ما انحفظت%'"), x)
        print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main())
