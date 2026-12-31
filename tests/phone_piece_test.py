"""31 Dec 2026: a new piece from the phone, its label out of the laptop's label printer; the accountant with all of a manager's rights; the log nobody can erase.
A real site, a real shop book, the real print thread (the printer itself is a fake), real Chrome. SHOTS=dir takes pictures."""
import asyncio, json, os, sqlite3, sys, tempfile, time, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.environ["HOME"] = tempfile.mkdtemp()
import app as A_, core, desk, desk_print, ops, pos_sync, sync_client, till_off
from pos_harness import make_app, open_ui
from till_ui_help import free
from web import Server, LIMITS
from playwright.async_api import async_playwright
OK = N = 0
SH = os.environ.get("SHOTS")


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:700],)), flush=True)


def until(f, t=20):
    end = time.time() + t
    while time.time() < end:
        if f(): return True
        time.sleep(.15)
    return False


for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); PORT = free(); site.server = Server(site, PORT, "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % PORT
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
for q in (s, S): q.db.execute("UPDATE pieces SET status='inactive'"); q.db.commit()
api.login("owner", "123456")
s.create_user("sami", "سامي", "seller", "123456", br); s.create_user("acc", "فهد المحاسب", "accountant", "12345678", br); s.create_user("mgr", "المدير", "manager", "12345678", br)
U = {n: s.one("SELECT id FROM users WHERE username=?", (n,))["id"] for n in ("sami", "acc", "mgr")}
ACC = type(api)(app); ACC.login("acc", "12345678")
SEL = type(api)(app); SEL.login("sami", "123456")
P = [s.add_piece(o, "خاتم", 21, 4 + i, "gram", 3000, br, title="خاتم %d" % i)["code"] for i in range(8)]
# ================ the accountant = a manager, the drawers still off
check("1 his own password closes and opens, with the drawers off too", not s.setting("desks_on") and s.check_manager_password("12345678") and not s.check_manager_password("123457"))
x = s.current_prices(); r = ACC.set_prices({"k21_sell": x["k21_sell"] + 100, "k21_buy": x["k21_buy"]}); check("2 the gold price", r["ok"], r)
s.set_setting("min_making_gram", 2000)
lo = {"items": [{"code": P[0], "making": 500}], "customer_name": "علي أحمد", "pay_method": "cash"}
a, b = SEL.create_sale(lo), ACC.create_sale(lo); check("3 below the least making: a seller is refused, he isn't", not a["ok"] and b["ok"], (a, b)); num = b["data"]["number"]
check("4 a seller can't cancel an invoice", not SEL.void_invoice(num, "جرب")["ok"] and s.one("SELECT status FROM invoices WHERE number=?", (num,))["status"] == "ok")
r = ACC.void_invoice(num, "العميل غيّر رأيه"); check("5 he can, with a reason", r["ok"] and s.one("SELECT status FROM invoices WHERE number=?", (num,))["status"] == "void", r)
v = s.one("SELECT a.*, u.name FROM audit a JOIN users u ON u.id=a.user_id WHERE action='invoice_void' ORDER BY a.id DESC"); check("6 the log has his name, the number and the reason", v and v["name"] == "فهد المحاسب" and num in v["details"] and "غيّر رأيه" in v["details"], v)
box = s.setting("notice_outbox"); check("7 and the owner is told on Telegram", any(num in n["title"] and "فهد" in n["body"] and "غيّر رأيه" in n["body"] for n in box), box)
check("8 a piece's state and photos, the cards, the log", ACC.set_piece_status(P[7], "inactive", "صيانة")["ok"] and ACC.audit()["ok"] and s.set_piece_photos(U["acc"], P[6], {}) and __import__("cards").set_status is not None)
MG = type(api)(app); MG.login("mgr", "12345678")
r = [X.create_user({"username": "z%d" % i, "name": "موظف %d" % i, "role": "seller", "password": "123456", "branch_id": br}) for i, X in enumerate((ACC, MG))] + [X.save_settings({"pound_weight": 8}) for X in (ACC, MG)] + [X.get_settings() for X in (ACC, MG)] + [X.users() for X in (ACC, MG)]
check("9 the settings and the staff are the manager's and the accountant's too, a seller's not", all(z["ok"] for z in r) and not SEL.users()["ok"] and not SEL.get_settings()["ok"] and not SEL.create_user({"username": "q", "name": "q", "role": "seller", "password": "123456"})["ok"], r)
z1 = r[0]["data"]; r = [ACC.owner_update_user({"id": z1, "name": "اسم جديد"}), MG.owner_update_user({"id": z1, "active": 0}), ACC.owner_update_user({"id": z1, "delete": True}), MG.owner_update_user({"id": U["acc"], "name": "فهد المحاسب"})]
check("9b they change, stop and delete staff, each in his own name in the log", all(z["ok"] for z in r) and s.one("SELECT user_id u FROM audit WHERE action='user_delete' ORDER BY id DESC")["u"] == U["acc"], r)
r = [MG.owner_update_user({"id": o, "new_password": "87654321"}), ACC.owner_update_user({"id": o, "active": 0}), ACC.owner_update_user({"id": o, "delete": True}), MG.owner_update_user({"id": o, "role": "seller"}), ACC.owner_update_user({"id": U["sami"], "role": "owner"}), MG.create_user({"username": "o2", "name": "x", "role": "owner", "password": "12345678"})]
check("9c only the owner's own account is his alone: nobody shuts him out or makes another", not any(z["ok"] for z in r) and api.login("owner", "123456")["ok"], r)
import admin
tok, u = admin.login(app, "acc", "12345678"); check("10 the site's panel opens the stock to him", isinstance(admin.get(app, u, "/api/admin/stock", {}), list))
check("11 and its settings and linking", isinstance(admin.get(app, u, "/api/admin/settings", {}), dict) and isinstance(admin.get(app, u, "/api/admin/pos_keys", {}), list))
# ================ the log
n0 = s.one("SELECT COUNT(*) n FROM audit")["n"]


def refused(st, q):
    try: st.db.execute(q); st.db.commit(); return False
    except sqlite3.DatabaseError: st.db.rollback(); return True


check("12 the database itself refuses to delete or change a line of the log", all(refused(st, q) for st in (s, S) for q in ("DELETE FROM audit", "DELETE FROM audit WHERE id=1", "UPDATE audit SET details=''", "UPDATE audit SET user_id=NULL WHERE id=1")) and s.one("SELECT COUNT(*) n FROM audit")["n"] == n0)
d = tempfile.mkdtemp(); L = core.Store("live", d); L.db.execute("INSERT INTO branches VALUES ('b','جمال المشرقي','إب','','')"); L.db.commit(); lo_ = L.create_user("owner", "المالك", "owner", "12345678"); L.set_prices(lo_, 52000, 50000)
lp = L.add_piece(lo_, "خاتم", 21, 3, "gram", 2000, "b"); ops.open_shift(L, lo_, 0); li = L.create_sale(lo_, [{"code": lp["code"]}], "علي أحمد")["number"]
check("13 in the real shop an invoice is never deleted either, only cancelled", refused(L, "DELETE FROM invoices") and (L.void_invoice(lo_, li, "خطأ"), L.one("SELECT status FROM invoices WHERE number=?", (li,))["status"])[1] == "void")
L2 = core.Store("live", d); check("14 still so after the program is opened again", refused(L2, "DELETE FROM audit") and refused(L2, "DELETE FROM invoices"))
for i in range(320): s.log(o, "sale", "invoice", None, {"number": "X%d" % i})
s.db.commit()
check("15 hundreds of sales later the cancellation is still found at once", not any(z["action"] == "invoice_void" for z in api.audit()["data"]) and any(num in (z["details"] or "") for z in api.audit("watch")["data"]))
core.reset_demo_items(S); check("16 the trial mode can still be reset, its log stays", S.one("SELECT COUNT(*) n FROM audit")["n"] > 0)
S.db.execute("UPDATE pieces SET status='inactive'"); S.db.commit()
c = till_off.copy_of(s, "ZA", KEY); check("17 the second laptop's copy is still made", bool(c))
# ================ a piece from the phone
def go(n=1):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


OUT, TROUBLE = [], []


def fake(self, code, copies=1, opts=None):
    with self._app.lock: l = self._s.label(code)
    if TROUBLE: return {"ok": True, "data": TROUBLE.pop(0)}
    OUT.append((code, l, copies, dict(opts or {}))); return {"ok": True, "data": True}


A_.Api.print_label = fake
check("17b the accountant turns the drawers on", ACC.desk_do("on")["ok"]); go(6)


def act(n, m, u=None, **d):
    try: return desk.act(site, U[n], m, d, u or uuid.uuid4().hex)
    except core.GoldError as e: return {"error": str(e)}


def job(c): return desk_print.state(S, "L:" + c)["st"]


PC = dict(type="خاتم", title="خاتم ورد", karat=21, weight=5.125, count=1, mode="gram", mv=3500, origin="دبي أصلي", online=True)
r = act("sami", "piece", **PC); check("18 a seller can't add a piece before it is opened for him", "مقفولة" in r.get("error", ""), r)
me = lambda n: S.one("SELECT id, name FROM desk_users WHERE id=?", (U[n],))
check("19 his page knows it", not desk.state(S, me("sami"))["add"] and desk.state(S, me("acc"))["add"])
try: desk.look(S, me("sami"), "added", {}); no = False
except core.GoldError: no = True
check("20 nor ask for them by hand", no)
# ---- opened for him by one of the three, from the phone
desk.look(S, me("sami"), "askadd", {}); desk.look(S, me("sami"), "askadd", {}); L_ = desk.state(S, me("mgr"))["adders"]
check("20a he asks: it shows on the phones of the three, once, and not on a seller's", [x["ask"] for x in L_ if x["name"] == "سامي"] == [True] and desk.state(S, me("sami"))["asked"] and desk.state(S, me("sami"))["adders"] is None, L_)
check("20b he can't open it for himself", "للمالك" in act("sami", "adder", id=U["sami"], on=True).get("error", ""))
r = act("mgr", "adder", id=U["sami"], on=True); st_ = desk.state(S, me("sami")); check("20c the manager opens it", r.get("ok") and st_["add"] and not st_["asked"] and [x["by"] for x in desk.state(S, me("acc"))["adders"] if x["on"]] == ["المدير"], r)
r = act("sami", "piece", **dict(PC, title="من سامي", weight=7)); cs = r["codes"][0]; check("20d he adds a piece", S.piece(cs)["title"] == "من سامي", r)
go(2); a = [dict(z) for z in s.q("SELECT a.action, a.details, u.name FROM audit a JOIN users u ON u.id=a.user_id WHERE action IN ('piece_open','piece_add') ORDER BY a.id DESC LIMIT 2")]
check("20e the laptop's log: who opened it and for whom, and who added the piece", [(z["action"], z["name"]) for z in a] == [("piece_add", "سامي"), ("piece_open", "المدير")] and "سامي" in a[1]["details"], a)
import io, base64
from PIL import Image
def jpg(c, w=900):
    b = io.BytesIO(); Image.new("RGB", (w, 700), c).save(b, "JPEG"); return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
r = desk.photo(site, me("sami"), {"code": cs, "role": "orig", "data": jpg("gold")}); check("20f and its photo", r["photos"]["orig"].startswith("/media/") and not r["photos"]["card"], r)
def no_photo(**d):
    try: desk.photo(site, me("sami"), d); return False
    except core.GoldError: return True
check("20g not a photo, not a place, not a piece: refused", no_photo(code=cs, role="orig", data="data:text/html;base64,PGI+") and no_photo(code=cs, role="x", data=jpg("red")) and no_photo(code="NONE", role="orig", data=jpg("red")))
go(2); check("20h the photo comes down to the laptop", core.piece_roles(s.piece(cs))["orig"] == core.piece_roles(S.piece(cs))["orig"] and os.path.exists(os.path.join(s.base_dir, "media", s.mode, core.piece_roles(s.piece(cs))["orig"])))
act("acc", "adder", id=U["sami"], on=False); check("20i closed: no piece, no photo, no label", "مقفولة" in act("sami", "piece", **PC).get("error", "") and no_photo(code=cs, role="orig", data=jpg("red")) and not desk.state(S, me("sami"))["add"])
act("acc", "adder", id=U["sami"], on=True); t_ = desk._today; desk._today = lambda: "2099-01-01"; x_ = desk.state(S, me("sami"))["add"]; desk._today = t_
check("20j the next day it is closed by itself", not x_ and desk.state(S, me("sami"))["add"]); act("acc", "adder", id=U["sami"], on=False)
PR = desk_print.Printer(app, force=True); api.print_opts({"pr": "EPSON"})
u1 = uuid.uuid4().hex; r = act("acc", "piece", u1, **PC); c1 = r["codes"][0]; check("21 the accountant adds one, with no drawer open", len(r["codes"]) == 1 and S.piece(c1)["weight"] == 5.125 and S.piece(c1)["origin"] == "دبي أصلي", r)
check("22 the same press again is the same piece", act("acc", "piece", u1, **PC) == r and S.one("SELECT COUNT(*) n FROM pieces WHERE title='خاتم ورد'")["n"] == 1)
PR.start(); check("23 no label printer chosen on the laptop: said, and never sent to the paper printer", until(lambda: job(c1) == "err") and not OUT and "طابعة الملصقات" in desk_print.state(S, "L:" + c1)["why"], (job(c1), OUT))
api.print_opts({"pr": "EPSON", "lab": {"pr": "ZDesigner", "dx": 1.5, "ink": 5, "ls": "hero", "bad": [1]}})
desk.look(S, me("acc"), "label", {"code": c1}); check("24 chosen and asked again: it prints, with that printer's own corrections", until(lambda: job(c1) == "ok") and OUT[-1][0] == c1 and OUT[-1][3] == {"pr": "ZDesigner", "dx": 1.5, "ink": 5, "ls": "hero"}, OUT)
p = s.piece(c1); check("25 the laptop has the same piece: name, weight, making, origin, and who added it", (p["title"], p["weight"], p["making_value"], p["origin"], p["created_by"]) == ("خاتم ورد", 5.125, 3500, "دبي أصلي", U["acc"]), dict(p))
check("26 the label carries the origin", OUT[-1][1]["origin"] == "دبي أصلي" and c1 in OUT[-1][1]["link"])
a = s.one("SELECT u.name FROM audit a JOIN users u ON u.id=a.user_id WHERE action='piece_add' AND details LIKE ?", ("%" + c1 + "%",)); check("27 and the laptop's log has his name", a and a["name"] == "فهد المحاسب", a)
OUT.clear(); r = act("mgr", "piece", **dict(PC, title="توأم", count=6)); C6 = r["codes"]
check("28 six alike: six codes, six labels, in order", len(set(C6)) == 6 and until(lambda: len(OUT) == 6, 40) and [z[0] for z in OUT] == C6 and {s.piece(c)["twin"] for c in C6} == {C6[0]} and {s.piece(c)["origin"] for c in C6} == {"دبي أصلي"}, OUT)
go(3); check("29 after the ordinary rounds both books have each piece once, still for sale", all(st.one("SELECT COUNT(*) n FROM pieces WHERE code=? AND status='available'", (c,))["n"] == 1 for st in (s, S) for c in C6 + [c1]))
bad = [act("acc", "piece", **dict(PC, **z)) for z in ({"weight": 0}, {"weight": "nan"}, {"weight": -3}, {"weight": None}, {"karat": 24}, {"karat": 18}, {"type": ""}, {"type": "سبيكة", "karat": 0}, {"count": 0}, {"count": 51}, {"mv": None}, {"mv": -1}, {"origin": "غيره"})]
check("30 wrong numbers are refused, nothing half saved", all(z.get("error") for z in bad) and not S.one("SELECT 1 FROM desk_ev WHERE st='new'"), bad)
r = act("acc", "piece", **dict(PC, type="سبيكة", title="", karat=24, origin="")); check("31 a bar of 24", S.piece(r["codes"][0])["karat"] == 24, r)
# the server stops half way through a lot
end, S_add, k = desk._end, S.add_piece, [0]
def stop(*a, **kw):
    k[0] += 1
    if k[0] == 3: raise KeyboardInterrupt
    return S_add(*a, **kw)
S.add_piece = stop; u = uuid.uuid4().hex; e_ = desk._mend
try: desk.act(site, U["acc"], "piece", dict(PC, title="انقطاع", count=4), u)
except KeyboardInterrupt: pass
S.db.rollback(); S.add_piece = S_add; core._PAST.d = None
r = act("acc", "piece", u, **dict(PC, title="انقطاع", count=4)); check("32 the server stopped half way: the same press finishes the lot, four and no more", len(r.get("codes", [])) == 4 and S.one("SELECT COUNT(*) n FROM pieces WHERE title='انقطاع'")["n"] == 4, r)
go(3); check("33 and the laptop too", s.one("SELECT COUNT(*) n FROM pieces WHERE title='انقطاع'")["n"] == 4)
t = api.stocktake_start()["data"]["id"]; go(1); r = act("acc", "piece", **PC); check("34 not during a count", "الجرد" in r.get("error", ""), r); api.stocktake_close(t); go(1)
r = act("acc", "sale", items=[{"code": c1}], pay="cash", name="علي أحمد"); check("35 selling still needs his drawer", "افتح درجك" in r.get("error", ""), r)
api.desk_do("go"); act("acc", "open", cash=0); r = act("acc", "sale", items=[{"code": c1, "mk": 100}], pay="cash", name="علي أحمد"); check("36 with it he sells the piece he added, below the least making", r.get("number"), r)
go(2); r2 = ACC.void_invoice(r["number"], "تجربة"); check("37 he cancels it from the laptop: the log says him, not the owner", r2["ok"] and s.one("SELECT u.name FROM audit a JOIN users u ON u.id=a.user_id WHERE action='invoice_void' ORDER BY a.id DESC")["name"] == "فهد المحاسب", r2)


async def said(pg, x, t):
    for _ in range(t * 5):
        if x in await pg.evaluate("(document.querySelector('[data-st]')||{}).textContent||''"): return
        await pg.wait_for_timeout(200)
    raise SystemExit("never said: " + x + " / " + await pg.inner_text("body"))


async def ui():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome"); cx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, is_mobile=True)
        pg = await cx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(URL + "/cashier"); await pg.fill("#u", "acc"); await pg.fill("#p", "12345678"); await pg.click("#f button"); await pg.wait_for_selector("#w:not([hidden])")
        w = api.desk_state()["data"]["live"]["wait"][-1]; api.desk_do("dev_ok", {"id": w["id"]}); await pg.wait_for_selector("#app:not([hidden])", timeout=9000)
        await pg.click('nav [data-t=piece]'); await pg.wait_for_selector("#pk"); await pg.wait_for_timeout(400)
        check("38 the buttons fit on a phone, nothing runs off the side", await pg.evaluate("document.documentElement.scrollWidth<=innerWidth&&[...document.querySelectorAll('nav button')].every(x=>x.scrollWidth<=x.clientWidth)"))
        if SH: await pg.screenshot(path=SH + "/piece_empty.png")
        await pg.click("#ps"); check("39 it asks for what is missing", "النوع" in await pg.inner_text("#toast"))
        await pg.click('#pk [data-k="سبيكة"]'); check("40 a bar asks 24 or 21", await pg.is_visible("#pkr"))
        await pg.click('#pk [data-k="حلق"]'); await pg.fill("#pt", "حلق هلال"); await pg.click('#po [data-v="خليجي مستورد"]'); await pg.fill("#pw", "٣٫٤٥"); await pg.fill("#pv", "4000"); await pg.fill("#pc", "2"); f_ = tempfile.mktemp(suffix=".jpg"); open(f_, "wb").write(base64.b64decode(jpg("#c9a24a", 3000).split(",")[1])); await pg.set_input_files('#pp0 [data-r=orig]', f_); await pg.wait_for_selector("#pp0 .has img")
        S.set_prices(S.one("SELECT id FROM users WHERE username='owner'")["id"], 60000, 58000); await pg.evaluate("refresh(true)"); await pg.wait_for_timeout(500)
        check("41 the price changed meanwhile: what he typed stays", await pg.input_value("#pw") == "٣٫٤٥" and await pg.input_value("#pt") == "حلق هلال")
        if SH: await pg.evaluate("document.querySelector('#toast').hidden=true"); await pg.screenshot(path=SH + "/piece_full.png")
        OUT.clear(); await pg.click("#ps"); await said(pg, "انطبعت الملصقات", 30)
        check("42 saved and printed, both labels", len(OUT) == 2 and OUT[0][1]["type"] == "حلق" and OUT[0][1]["weight"] == 3.45, OUT)
        for _ in range(60):
            if "انحفظت الصور" in await pg.inner_text(".ov"): break
            await pg.wait_for_timeout(200)
        ro = [core.piece_roles(S.piece(z[0]))["orig"] for z in OUT]; im_ = Image.open(os.path.join(S.base_dir, "media", S.mode, ro[0])) if ro[0] else None; check("42b its photo went with it, made lighter on the phone, and both pieces share it", ro[0] and ro[0] == ro[1] and max(im_.size) <= 2000, (ro, await pg.inner_text(".ov")))
        if SH: await pg.screenshot(path=SH + "/piece_done.png")
        await pg.click(".ov [data-x]"); await pg.wait_for_timeout(500)
        check("43 ready for the next one: the weight is empty, the kind and origin stay", await pg.input_value("#pw") == "" and "on" in (await pg.get_attribute('#pk [data-k="حلق"]', "class") or ""))
        await pg.click("#pl [data-f]"); await pg.wait_for_selector(".ov .ph.has img"); await pg.set_input_files('.ov [data-r=card]', f_)
        for _ in range(60):
            if "انحفظت الصورة" in await pg.inner_text(".ov"): break
            await pg.wait_for_timeout(200)
        check("43b a photo added later to a piece already in", await pg.locator(".ov .ph.has").count() == 2)
        if SH: await pg.screenshot(path=SH + "/piece_photos.png")
        await pg.click(".ov [data-x]")
        # an employee on his own phone
        cx2 = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, is_mobile=True); g = await cx2.new_page(); g.on("pageerror", lambda e: errs.append(str(e)))
        await g.goto(URL + "/cashier"); await g.fill("#u", "sami"); await g.fill("#p", "123456"); await g.click("#f button"); await g.wait_for_selector("#w:not([hidden])")
        w = api.desk_state()["data"]["live"]["wait"][-1]; api.desk_do("dev_ok", {"id": w["id"]}); await g.wait_for_selector("#app:not([hidden])", timeout=9000); await g.click('nav [data-t=piece]')
        if SH: await g.screenshot(path=SH + "/emp_closed.png")
        await g.click("text=اطلب فتحها"); await g.wait_for_timeout(500); check("43c the employee asks from his phone", "وصل طلبك" in await g.inner_text("#v"))
        await pg.fill("#pw", "9"); await pg.evaluate("refresh(true)"); await pg.wait_for_timeout(600); check("43d the accountant sees it at once, and what he is typing stays", "سامي" in await pg.inner_text("#toast") and await pg.locator('nav [data-t=piece] i').count() == 1 and await pg.input_value("#pw") == "9")
        await pg.evaluate("document.querySelector('#toast').hidden=true;document.querySelector('#pa').parentNode.scrollIntoView()"); 
        if SH: await pg.screenshot(path=SH + "/adders.png")
        await pg.click('#pa .ln:first-child button'); await pg.wait_for_timeout(700); check("43e one press opens it", "اقفلها" in await pg.inner_text("#pa") and await pg.locator('nav [data-t=piece] i').count() == 0 and await pg.input_value("#pw") == "9")
        await g.evaluate("refresh(true)"); await g.wait_for_timeout(700); check("43f and the form opens on his phone by itself", await g.is_visible("#pk") and not await g.locator("#pa").count())
        await cx2.close(); await pg.fill("#pw", "")
        TROUBLE.append("printer_unavailable"); await pg.click("#pl [data-l]"); await said(pg, "طافية", 20)
        await pg.click("[data-ag]"); await said(pg, "انطبع الملصق", 20); check("44 the printer was off: he is told, and prints it again from the list", True)
        await pg.click(".ov [data-x]")
        PR.off = True; desk_print._SEEN.clear(); desk_print.LIVE = -1; await pg.click("#pl [data-l]"); await said(pg, "ما فيه لابتوب", 20); check("45 the laptop is off: the piece is saved, and he is told what to do", True)
        if SH: await pg.screenshot(path=SH + "/piece_off.png")
        check("46 no error on the page", not errs, errs)
        await pg.click(".ov [data-x]"); await cx.close(); await b.close()
        b, pg, errs = await open_ui(p, api, "acc", "12345678")
        nav = await pg.inner_text("#nav"); await pg.evaluate("go('log')"); await pg.wait_for_timeout(700); t = await pg.inner_text("#logT")
        check("47 the log on the laptop, in the shop's words", "بيع" in t and "invoice_" not in t and "{" not in t, t[:300])
        await pg.click('#logF [data-f=watch]'); await pg.wait_for_timeout(600); t = await pg.inner_text("#logT"); check("48 «الإلغاء والتعديل» shows who cancelled what and why", "إلغاء فاتورة" in t and num in t and "العميل غيّر رأيه" in t and "فهد المحاسب" in t, t[:400])
        if SH: await pg.screenshot(path=SH + "/log.png")
        await pg.evaluate("go('inv')"); await pg.wait_for_timeout(500); await pg.evaluate("go('cards')"); await pg.wait_for_timeout(500)
        check("49 the accountant sees the manager's buttons", await pg.evaluate("canCards()&&$('cdNew').style.display===''&&subsOf('shifts').map(x=>x[0]).join()") and "الإعدادات" in nav, nav)
        await pg.evaluate("openSettings('users')"); await pg.wait_for_timeout(900); u_ = await pg.inner_text("#usersT"); check("49b the staff list: buttons for everyone but the owner", "سامي" in u_ and await pg.locator("#usersT tr", has_text="صاحب المحل").locator("button").count() == 0 and await pg.locator("#usersT tr", has_text="سامي").locator("button").count() == 3, u_[:300])
        if SH: await pg.screenshot(path=SH + "/users.png")
        check("50 no error there", not errs, errs); await b.close()


asyncio.run(ui())
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
