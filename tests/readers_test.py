"""Dec 2026: two readers told apart in one stocktake (readers.py) and the split screen: first reader left, second right, for the whole
count. The keys of each device come as Windows gives them (places on the keyboard); Windows itself is tried in the shop."""
import asyncio, os, random, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H, readers
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
MAKE = {v: k for k, v in readers.KEYS.items()}; U = "HTTPS://ALMSHRQIGOLD.COM/P/"
def keys(txt, enter=True): return [x for ch in txt.upper() for x in ((0x2A, 0), (MAKE[ch], 0), (MAKE[ch], 1), (0x2A, 1))] + ([(0x1C, 0), (0x1C, 1)] if enter else [])
rnd = random.Random(3); clk = [0.0]
d = readers.Desk(lambda: clk[0]); wrong = 0; n = 30000
for _ in range(n):                                              # 30,000 pairs started at the very same moment: what the keys alone can't separate
    a, b = ("A%06d" % rnd.randrange(10**6) for _ in range(2)); q = [[(7, *k) for k in keys(U + a)], [(9, *k) for k in keys(U + b)]]
    while q[0] or q[1]:
        s = rnd.choice([x for x in q if x]); d.key(*s.pop(0))
    if sorted(x[1][-7:] + str(x[0]) for x in d.take(0)) not in (sorted((a + "1", b + "2")), sorted((a + "2", b + "1"))): wrong += 1
    ids = dict(d.ids)
check("1 %d pairs at the very same moment: every label whole, with its own reader" % n, wrong == 0 and len(ids) == 2, wrong)
d.key(7, 0x1C, 0); [d.key(5, *k) for k in keys("OWNER123")]; check("2 typed words and passwords are never handed over", d.take(0) == [])
[d.key(7, *k) for k in keys(U + "D000001", False)]; clk[0] += .4; check("3 a lost Enter", [x[1] for x in d.take(0)] == [U + "D000001"])
r = readers.Listener().wait(0); check("4 not Windows: it says so and the screen goes on alone", r["ok"] is False or sys.platform == "win32", r)

app, api = H.make_app(); s = app.store; s._quiet = True
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
p = s.add_piece(own, "خاتم", 21, 3, "gram", 3000, br, title="خاتم خليجي"); s.add_twins(own, p["code"], 40)
C = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code")]
FEED = {"ok": True}; Q = []; on = [False]
def wait(sec=6):
    if not on[0]: return {"ok": True, "data": {"ok": False, "labels": []}}
    out = [Q.pop(0) for _ in range(len(Q))]; return {"ok": True, "data": {"ok": True, "labels": out}}
KEY = """t=>{for(const ch of t){const o=ch==='\\n'?{key:'Enter',code:'Enter'}:/[A-Z]/.test(ch)?{key:ch,code:'Key'+ch}:/[0-9]/.test(ch)?{key:ch,code:'Digit'+ch}:ch===':'?{key:':',code:'Semicolon',shiftKey:true}:{key:ch,code:ch==='/'?'Slash':'Period'};
  document.dispatchEvent(new KeyboardEvent('keydown',Object.assign({bubbles:true,cancelable:true},o)))}}"""
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        # the bridge: the program's answer comes when a label is there, as on Windows
        await pg.evaluate("""()=>{window._q=[];const old=window.pywebview.api;window.pywebview.api=new Proxy({},{get:(_,m)=>m==='readers_wait'?(sec)=>new Promise(r=>{const t0=performance.now();const f=()=>{
          if(window._dead)return r({ok:true,data:{ok:true,labels:[]}});if(_q.length||performance.now()-t0>sec*1000)r({ok:true,data:{ok:true,labels:_q.splice(0)}});else setTimeout(f,5)};f()}):old[m]});0}""")
        await pg.evaluate("go('count')"); await pg.wait_for_timeout(700); await pg.evaluate("startCount()"); await pg.wait_for_timeout(2300)
        N = lambda: pg.evaluate("+$('fcN').textContent")
        async def scan(dev, code, lag=20):                     # the keys and, a moment apart, Windows' word for the same label
            await pg.evaluate(KEY, U + code + "\n"); await pg.wait_for_timeout(lag); await pg.evaluate("x=>{_q.push(x)}", [dev, U + code])
        side = lambda i: pg.evaluate("i=>{const e=$('fcH'+i);return e.className+' '+e.innerText}", i)
        check("5 Windows answers: the screen waits for each label's reader", await pg.evaluate("_rdOn"))
        await scan(1, C[0]); await pg.wait_for_timeout(120)
        check("6 one reader alone: the whole screen, as always", await N() == 1 and "on" in await pg.evaluate("$('fcFlash').className") and " on" not in await side(0), await N())
        await pg.wait_for_timeout(900); await scan(2, C[1]); await pg.wait_for_timeout(120)
        check("7 the second reader's first label: the right half", " g on" in await side(1) and C[1] in await side(1) and " on" not in await side(0), await side(1))
        await pg.wait_for_timeout(1000); await scan(1, C[2]); await pg.wait_for_timeout(120); check("8 the first one: the left half from now on", " g on" in await side(0) and C[2] in await side(0) and " on" not in await side(1), await side(0))
        await pg.wait_for_timeout(1000); await scan(1, C[0]); await scan(2, C[3]); await pg.wait_for_timeout(150)
        a, c = await side(0), await side(1); check("9 together: the wrong one red on his side, the other green on his", " r on" in a and C[0] in a and " g on" in c and C[3] in c and "on" not in await pg.evaluate("$('fcFlash').className.replace('x','')"), (a, c))
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "sides.png"))
        n = await N(); await pg.wait_for_timeout(1300); mixd = "".join(x + y for x, y in zip(U + C[4] + "\n", U + C[5] + "\n"))
        await pg.evaluate(KEY, mixd); await pg.evaluate("x=>{_q.push(...x)}", [[1, U + C[4]], [2, U + C[5]]]); await pg.wait_for_timeout(700)
        check("10 letters fully mixed (it was orange before): both counted, each on his side", await N() == n + 2 and " y" not in await side(0) + await side(1) and C[4] in await side(0) and C[5] in await side(1), (await N(), await side(0), await side(1)))
        await pg.wait_for_timeout(1000); await scan(1, C[6]); await scan(2, C[6]); await pg.wait_for_timeout(150)
        check("11 both read the same piece: green for the first, red for the second", " g on" in await side(0) and " r on" in await side(1) and await N() == n + 3, (await side(0), await side(1)))
        await pg.wait_for_timeout(1300); await scan(2, C[7], 700); await pg.wait_for_timeout(200)
        check("12 Windows late: counted from the keys, once, and no false red", await N() == n + 4 and " r on" not in await side(1), (await N(), await side(1)))
        await pg.wait_for_timeout(900); await pg.evaluate("window._dead=1;0")
        for i in range(8, 13): await pg.evaluate(KEY, U + C[i] + "\n"); await pg.wait_for_timeout(600)
        check("13 Windows gone silent: nothing lost, and it stops waiting", await N() == n + 9 and not await pg.evaluate("_rdOn"), (await N(), n + 9))
        k = await pg.evaluate("Object.keys(FC.sc).length"); await pg.wait_for_timeout(1200); check("14 the count and the saved list agree", k == n + 9 and len(__import__("json").loads(s.one("SELECT scanned FROM stocktakes WHERE status='open'")["scanned"])) == n + 9, k)
        check("15 no page errors", not errs, errs); await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
