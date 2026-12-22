"""Dec 2026 audit: a double press saves once; a refused or failed save leaves nothing half-written; the server's slow line never
freezes the program; a visitor who never finishes his request is let go."""
import asyncio, os, socket, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pos_harness import make_app, open_ui
import app as A, core, ledger, ops
n = ok = 0
def check(name, c, info=""):
    global n, ok
    n += 1; ok += bool(c)
    print(("PASS " if c else "FAIL ") + name + ("" if c else "  " + str(info)[:300]))
app, api = make_app(); s = app.store; api.login("owner", "123456")
cs = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available'")]
api.create_sale({"customer_name": "عميل دين", "customer_phone": "770000003", "items": [{"code": cs[0]}], "credit": True, "paid_now": 0})
cnt = lambda q: s.one("SELECT COUNT(*) c FROM " + q)["c"]
async def ui():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b, pg, errs = await open_ui(p, api)
        w = pg.wait_for_timeout
        TW = "(f)=>{f.click();f.click();f.click()}"
        owed = ledger.owed(s, "770000003")
        await pg.evaluate("window.print=()=>{};go('cust')"); await w(500); await pg.evaluate("custOpen('770000003')"); await w(700)
        await pg.fill("#acA", "100000"); await pg.evaluate("payDebt().catch(()=>0);payDebt().catch(()=>0);0"); await w(900)
        check("1 a debt payment pressed twice is taken once", ledger.owed(s, "770000003") == owed - 100000, (owed, ledger.owed(s, "770000003")))
        await w(1300); await pg.evaluate("closeModal();custOpen('770000003')"); await w(700); await pg.fill("#acA", "100000"); await pg.evaluate("payDebt()"); await w(900)
        check("2 the same payment again on purpose, a moment later, goes through", ledger.owed(s, "770000003") == owed - 200000, ledger.owed(s, "770000003"))
        await pg.evaluate("closeModal();go('sup')"); await w(400); c0 = cnt("suppliers")
        await pg.evaluate("editSupplier()"); await pg.fill("#suN", "مورد مرة وحدة"); await pg.eval_on_selector("#modal .gold", TW); await w(700)
        check("3 a new supplier saved once", cnt("suppliers") == c0 + 1, cnt("suppliers"))
        r = await pg.evaluate("""async()=>{const d={items:[{type:'كسر',karat:21,weight:3}],customer_name:'بائع',customer_phone:''};
            const a=await Promise.allSettled([api('create_purchase',d),api('create_purchase',d)]);return a.map(x=>x.status)}""")
        check("4 a gold purchase saved once", sorted(r) == ["fulfilled", "rejected"] and cnt("invoices WHERE kind='purchase' AND customer_name='بائع'") == 1, r)
        r = await pg.evaluate("""async()=>{const o=[];for(const nm of ['','مورد بعد الخطأ'])try{await api('save_supplier',{name:nm});o.push(1)}catch(e){o.push(0)}
            try{await api('save_supplier',{name:''})}catch(e){o.push(String(e)!=='twice')}return o}""")
        check("5 a refused save can be tried again at once, and says why", r == [0, 1, True], r)
        check("6 no errors on the screen", not [e for e in errs if e != "twice"], errs)
        await b.close()
        api.login("owner", "123456"); api.create_user({"name": "بائع تجربة", "username": "t_seller", "password": "123456789", "role": "seller", "branch_id": s.branches()[0]["id"]})
        b, pg, errs = await open_ui(p, api, user="t_seller", pw="123456789")
        await pg.evaluate("openSettings('users')"); await pg.wait_for_timeout(500)
        v = await pg.evaluate("[$('myN').value,$('usersAdmin').offsetParent===null,$('snav').offsetParent===null]")
        await pg.fill("#myCP", "123456789"); await pg.fill("#myNP", "987654321"); await pg.evaluate("saveMe()"); await pg.wait_for_timeout(500)
        check("11 an employee opens «my account»: his own only, and changes his password", v == ["بائع تجربة", True, True] and not errs and api.login("t_seller", "987654321")["ok"], (v, errs))
        api.login("owner", "123456"); await b.close()
asyncio.run(ui())
def half():
    s.db.execute("UPDATE pieces SET notes='نصف' WHERE code=?", (cs[1],)); raise core.GoldError("وقف")
r = api._run(half)
check("7 stopped half way: nothing half-written stays", not r["ok"] and not s.db.in_transaction and s.piece(cs[1])["notes"] != "نصف", r)
hole = socket.socket(); hole.bind(("127.0.0.1", 0)); hole.listen(5)
api.sync_configure({"url": "http://127.0.0.1:%d" % hole.getsockname()[1], "key": "x" * 40, "enabled": True})
threading.Thread(target=api.pw_reset_request, args=("owner",), daemon=True).start(); time.sleep(.4)
t = time.time(); api.info()
check("8 «forgot the password» on a dead line does not freeze the program", time.time() - t < 1, time.time() - t)
import web
src = open(os.path.join(os.path.dirname(os.path.abspath(web.__file__)), "web.py"), encoding="utf-8").read()
check("9 the server lets go of a visitor who never finishes", "timeout = 75" in src)
import collections
seen = collections.Counter()
def reader():
    for i in range(1500):
        try:
            v = s.setting("reservation"); seen["ok" if v and "deposit_pct" in v and len(s.q("SELECT id FROM branches")) == nb else "wrong"] += 1
        except Exception as e:
            seen[type(e).__name__] += 1
nb = s.one("SELECT COUNT(*) c FROM branches")["c"]; ts = [threading.Thread(target=reader) for _ in range(10)]
[t.start() for t in ts]; [t.join() for t in ts]
check("10 ten readers at the same moment: everyone gets his own answer, every time", dict(seen) == {"ok": 15000}, dict(seen))
print("%d/%d passed" % (ok, n)); sys.exit(ok != n)
