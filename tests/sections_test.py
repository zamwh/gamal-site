"""The program's 8 sections (Dec 2026): suppliers' accounts in riyals and gold with their statements (paper, PDF, Excel), the end of
the day as one page of three steps (also after midnight), the reports picked from a list of days, one report per kind."""
import asyncio, datetime as dt, io, os, sys, tempfile, zipfile
import xml.dom.minidom
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pos_harness import make_app, open_ui
import core, ops, reports, sheet
n = ok = 0
def check(name, c, info=""):
    global n, ok
    n += 1; ok += bool(c)
    print(("PASS " if c else "FAIL ") + name + ("" if c else "  " + str(info)[:400]))
app, api = make_app(); s = app.store
api.login("owner", "123456"); uid = s.one("SELECT id FROM users WHERE username='owner'")["id"]
D = lambda r: r.get("data") if r.get("ok") else r
api._invoice_dir = lambda d=tempfile.mkdtemp(): d
# ---- suppliers
a = D(api.save_supplier({"name": "مورد ألف (تجريبي)", "phone": "770000001"})); b = D(api.save_supplier({"name": "مورد باء"}))
def tx(sid, kind, g, m, day, note=""):
    r = api.supplier_tx({"supplier_id": sid, "kind": kind, "grams": g, "amount": m, "note": note})
    if r["ok"]:
        s.db.execute("UPDATE supplier_tx SET ts=? WHERE id=?", (day + " 12:00:00", r["data"])); s.db.commit()
    return r
tx(a, "buy", 100, 5_000_000, "2026-11-02"); tx(a, "pay", 0, 2_000_000, "2026-11-10"); tx(a, "return", 10, 500_000, "2026-11-12")
st = D(api.supplier_statement(a))
check("1 an account in riyals: received, paid, returned, what is left", (st["balance"]["due"], st["balance"]["grams"], st["balance"]["paid"], st["balance"]["due_g"]) == (2_500_000, 90, 2_000_000, 0), st["balance"])
check("2 a riyal-only account has no gold column in its statement", len(ops.supplier_doc(s, a)["head"]) == 6 and len(ops.supplier_doc(s, a)["rows"][0]) == 6)
tx(a, "buyg", 50, 150_000, "2026-12-01", "أجور"); tx(a, "payg", 20, 0, "2026-12-05")
bal = D(api.supplier_statement(a))["balance"]
check("3 gold paid back in gold: 30 g left, and only the wages in riyals", (bal["due_g"], bal["due"], bal["paid_g"], bal["grams"]) == (30, 2_650_000, 20, 140), bal)
check("4 refused: no weight, no amount, a minus, an unknown kind", not any(tx(a, *x, "2026-12-06")["ok"] for x in (("buy", 0, 5), ("pay", 0, 0), ("buy", 5, -3), ("xx", 1, 1))))
d = ops.supplier_doc(s, a, "2026-12-01", "2026-12-31")
check("5 a period starts with what was before it, and ends with the same balance", d["open"][5] == 2_500_000 and d["rows"][-1][5:] == [2_650_000, 30] and len(d["rows"]) == 2 and d["total"][3] == 150_000, d)
check("6 dates the wrong way round are turned", ops.supplier_doc(s, a, "2026-12-31", "2026-12-01")["rows"] == d["rows"])
al = ops.supplier_doc(s)
check("7 everyone's balances in one paper", len(al["rows"]) == 2 and al["total"][4] == 2_650_000 and al["total"][5] == 30, al)
seller = s.one("SELECT username FROM users WHERE role='seller'")
# ---- the files
z = zipfile.ZipFile(io.BytesIO(sheet.xlsx(ops.supplier_doc(s, a))))
xmls = {k: z.read(k).decode() for k in z.namelist()}
[xml.dom.minidom.parseString(v) for v in xmls.values()]
sh = xmls["xl/worksheets/sheet1.xml"]
check("8 the Excel file: right-to-left, numbers are numbers, every part well formed", 'rightToLeft="1"' in sh and "<v>5000000.0</v>" in sh and len(xmls) == 6)
try:
    import openpyxl
    w = openpyxl.load_workbook(io.BytesIO(sheet.xlsx(ops.supplier_doc(s, a)))).active
    vals = [r for r in w.iter_rows(values_only=True)]
    check("8b Excel reads back the same last balance", vals[-1][5] == 2_650_000 and vals[-1][6] == 30, vals[-1])
except ImportError:
    pass
ps = sheet.pages(ops.supplier_doc(s, a)); p5 = sheet.pages(ops.supplier_doc(s, a), 148.5)
check("9 A4 for the file, A5 on its side for the printer", len(ps) == 1 and abs(ps[0].height / ps[0].width - 297 / 210) < .01 and abs(p5[0].height / p5[0].width - 148.5 / 210) < .01)
for i in range(90):
    ops.supplier_tx(s, uid, {"supplier_id": b, "kind": "buy", "grams": 1, "amount": 1000, "note": "بند %d" % i})
check("10 a long account goes on to more pages", len(sheet.pages(ops.supplier_doc(s, b))) >= 3 and len(sheet.pages(ops.supplier_doc(s, b), 148.5)) >= 5)
r1, r2 = D(api.sheet_save("supplier", {"id": a}, "pdf")), D(api.sheet_save("supplier", {"id": a}, "xlsx"))
check("11 saved with the supplier's name, PDF and Excel", open(r1["path"], "rb").read(4) == b"%PDF" and open(r2["path"], "rb").read(2) == b"PK" and "مورد ألف" in r1["file"], (r1, r2))
check("12 an unknown report is refused", not api.sheet_view("../x", {})["ok"] and not api.report_detail("zzz")["ok"])
# ---- the reports
code = [p["code"] for p in s.q("SELECT code FROM pieces WHERE status='available'")]
sale = api.create_sale({"customer_name": "عميل", "items": [{"code": code[0]}]}); day = core.now()[:10]
L = D(api.report_days("day"))
check("13 the list of days: the newest first, today with its sale, a supplier's day too", L[0]["k"] == day and L[0]["sales"] == 1 and any(x["k"] == "2026-11-02" and x["sup"] == 1 for x in L), L[:2])
v = D(api.report_detail("sales", "day", day)); rep = D(api.report("day", day))
check("14 the sales report adds up to the summary", len(v) == 1 and sum(x["total"] for x in v) == rep["cur"]["amount"] and v[0]["what"], (v, rep["cur"]))
check("15 every kind draws its paper and Excel, empty days too", all(api.sheet_view(k, {"period": p, "anchor": x})["ok"] and sheet.xlsx(api._doc(k, {"period": p, "anchor": x})) for k in reports.KINDS for p, x in (("day", day), ("day", "2020-01-01"), ("month", day))))
check("16 the making charge is in none of the papers", not any("مصنعية" in str(api._doc(k, {"period": "month", "anchor": day})) for k in reports.KINDS))
# ---- the end of the day after midnight
app2, api2 = make_app(shift=False); s2 = app2.store; api2.login("owner", "123456"); u2 = s2.one("SELECT id FROM users WHERE username='owner'")["id"]
clock = ["2027-01-05 10:00:00"]
mods = [m for m in (ops, core) if hasattr(m, "now")]
old = [m.now for m in mods]
for m in mods:
    m.now = lambda: clock[0]
try:
    s2.set_setting("closed_day", "2027-01-04")
    ops.open_shift(s2, u2, 1000)
    cs = [p["code"] for p in s2.q("SELECT code FROM pieces WHERE status='available'")]
    def stock():
        t = ops.stocktake_start(s2, u2, None)["id"]
        for c in cs: ops.stocktake_scan(s2, u2, t, c)
        ops.stocktake_close(s2, u2, t)
    x = ops.day_status(s2, u2)
    check("17 in the day: today, the stocktake first", (x["day"], x["count"], x["shift"], x["closed"]) == ("2027-01-05", "", True, False), x)
    clock[0] = "2027-01-06 00:20:00"
    x = ops.day_status(s2, u2)
    check("18 after midnight it is still yesterday being closed", x["day"] == "2027-01-05" and x["today"] == "2027-01-06" and x["shift"], x)
    try:
        ops.close_day(s2, u2); early = True
    except core.GoldError:
        early = False
    stock(); y = ops.day_status(s2, u2)
    try:
        ops.close_day(s2, u2); early2 = True
    except core.GoldError:
        early2 = False
    check("19 no closing before the stocktake, nor before the drawer", not early and not early2 and y["count"] == "closed", y)
    ops.close_shift(s2, u2, 900); z_ = ops.day_status(s2, u2); r = ops.close_day(s2, u2)
    check("20 closed after midnight: the report and the day are yesterday's, with the drawer's difference", r["day"] == "2027-01-05" and s2.setting("closed_day") == "2027-01-05" and z_["drawer_diff"] == -100, (r, z_))
    clock[0] = "2027-01-06 09:00:00"
    check("21 the new day opens without the manager's password", ops.open_shift(s2, u2, 0) is not None)
    x = ops.day_status(s2, u2)
    check("22 and has its own end of day, with its own stocktake", (x["day"], x["count"], x["closed"]) == ("2027-01-06", "", False), x)
    ops.close_shift(s2, u2, 0); clock[0] = "2027-01-07 08:00:00"
    x = ops.day_status(s2, u2)
    check("23 forgotten: next morning it is yesterday that waits", x["day"] == "2027-01-06" and not x["closed"], x)
    stock(); r = ops.close_day(s2, u2)
    try:
        ops.close_day(s2, u2); twice = True
    except core.GoldError:
        twice = False
    check("24 closed once only", r["day"] == "2027-01-06" and not twice)
finally:
    for m, o in zip(mods, old):
        m.now = o
# ---- the screen
async def ui():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        br, pg, errs = await open_ui(p, api)
        w = pg.wait_for_timeout
        nav = await pg.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.innerText.trim())")
        check("25 eight sections, the settings last", len(nav) == 8 and nav[3] == "الموردين" and nav[-1] == "الإعدادات", nav)
        for v, g in (("cards", "cust"), ("res", "cust"), ("inv", "dash"), ("prices", "dash"), ("count", "shifts"), ("day", "shifts")):
            await pg.evaluate(f"go('{v}')"); await w(250)
            if (await pg.evaluate("[document.querySelector('#nav a.on').dataset.v,document.querySelector('.view.on').id,!!document.querySelector('#subn .on')]")) != [g, "v-" + v, True]:
                check("26 every page opens under its section", False, v); break
        else:
            check("26 every page opens under its section", True)
        await pg.click("#nav a[data-v=sup]"); await w(600)
        await pg.click("#v-sup .vh .gold"); await w(300)
        check("27 the new supplier's name has the microphone", await pg.evaluate("!!document.querySelector('#modal #suMic') && !!$('suN')"))
        await pg.fill("#suN", "مورد جديد"); await pg.evaluate("supSave('')"); await w(700)
        await pg.evaluate("supTx('buy')"); await w(150); await pg.click("#stS button[data-k=buyg]"); await pg.fill("#stG", "12.5"); await pg.fill("#stA", "40000"); await pg.click("#stGo"); await w(700)
        t = await pg.inner_text("#suP")
        check("28 a movement shows at once in the account", "12.50" in t and "40,000" in t and "مورد جديد" in t, t[:300])
        await pg.evaluate("supSheet()"); await w(2500)
        check("29 the statement shows the paper", await pg.evaluate("document.querySelectorAll('#shP img').length") == 1)
        await pg.evaluate("closeModal()")
        await pg.click("#nav a[data-v=dash]"); await w(900)
        await pg.click("#rpDays .rp-d >> nth=1"); await w(500)
        check("30 a day picked from the list", await pg.evaluate("RP.anchor") == L[1]["k"] if L[1]["k"] != day else True, await pg.evaluate("RP.anchor"))
        await pg.click("#rpDays .rp-d >> nth=0"); await pg.evaluate("RP.kind='sales';rpTabs();rpDet()"); await w(500)
        check("31 the sales of the day, row by row", sale["data"]["number"] in await pg.inner_text("#rpDet") if sale["ok"] else False, sale)
        await pg.click("#nav a[data-v=shifts]"); await w(600)
        check("32 the end of the day: one button for the step whose turn it is", await pg.evaluate("document.querySelectorAll('#dayBox .day-go').length") == 1 and await pg.evaluate("document.querySelectorAll('.day-st .now').length") == 1)
        check("33 no errors on the screen", not errs, errs)
        await br.close()
        if seller:
            br, pg, errs = await open_ui(p, api, user=seller["username"])
            nav = await pg.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.dataset.v)")
            await pg.click("#nav a[data-v=dash]"); await pg.wait_for_timeout(400)
            check("34 a seller: no suppliers, no settings, and the reports section opens on the invoices", "sup" not in nav and "set" not in nav and await pg.evaluate("document.querySelector('.view.on').id") == "v-inv", nav)
            check("35 and cannot read the reports or the accounts", not api.report_days("day")["ok"] and not api.report_detail("sales")["ok"] and not api.sheet_view("supplier", {"id": a})["ok"])
            await br.close()
asyncio.run(ui())
print("%d/%d passed" % (ok, n)); sys.exit(ok != n)
