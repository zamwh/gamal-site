"""Dec 2026: the reader in continuous mode reads label after label; the stocktake screen must keep up on the shop's laptop.
A shelf of 1500 pieces, a processor slowed six times, labels arriving far faster than a hand can sweep them. Also: the laptop
is quiet by itself (the reader beeps already), a label still under the reader is not a repeat, a broken read is not an alarm."""
import asyncio, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import ops
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]; br = s.branches()[0]["id"]
s._quiet = True
for k in range(30):
    p = s.add_piece(own, ["خاتم", "سلسلة", "حلق", "أسورة", "عقد"][k % 5], 21, round(1.5 + k * .1, 2), "gram", 3000, br, title="قطعة %d" % k); s.add_twins(own, p["code"], 50)
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code")]
FEED = """(codes,gap)=>new Promise(done=>{let i=0;const lag=[];const t0=performance.now();
  const key=(k,c,sh)=>document.dispatchEvent(new KeyboardEvent('keydown',{key:k,code:c,shiftKey:!!sh,bubbles:true,cancelable:true}));
  const one=()=>{const a=performance.now();for(const ch of 'HTTPS://ALMSHRQIGOLD.COM/P/'+codes[i]){if(/[A-Z]/.test(ch))key(ch,'Key'+ch,1);else if(/[0-9]/.test(ch))key(ch,'Digit'+ch);else if(ch===':')key(ch,'Semicolon',1);else key(ch,ch==='/'?'Slash':'Period')}
    key('Enter','Enter');lag.push(performance.now()-t0-i*gap);i++;
    if(i<codes.length)setTimeout(one,Math.max(0,t0+i*gap-performance.now()));else requestAnimationFrame(()=>requestAnimationFrame(()=>done({total:performance.now()-t0,worst:Math.max(...lag),shown:+$('fcN').textContent})))};one()})"""
async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("go('count')"); await pg.wait_for_timeout(700); await pg.evaluate("startCount()"); await pg.wait_for_timeout(2500)
        cdp = await pg.context.new_cdp_session(pg); await cdp.send("Emulation.setCPUThrottlingRate", {"rate": 6})
        r = await pg.evaluate("([c,g])=>(%s)(c,g)" % FEED, [codes[:300], 60])
        print("   300 labels, one each 60 ms, slow processor:", {k: round(v) for k, v in r.items()})
        await cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
        check("1 all 300 counted, the number is right the moment the last one is read", r["shown"] == 300, r)
        check("2 the screen never falls behind the reader (under a quarter of a second)", r["worst"] < 250, r)
        if os.environ.get("OLD"): await b.close(); return
        await pg.wait_for_timeout(2500)
        tid = s.one("SELECT id FROM stocktakes WHERE status='open'")["id"]
        check("3 all 300 saved", len(json.loads(s.one("SELECT scanned FROM stocktakes WHERE id=?", (tid,))["scanned"])) == 300)
        check("4 the list of the missing and the bars caught up", "(%d)" % (len(codes) - 300) in await pg.inner_text("#fcMh") and await pg.evaluate(
              "[...document.querySelectorAll('.fc-cat .n')].reduce((a,e)=>a+parseInt(e.textContent),0)") == 300)
        # sounds
        await pg.evaluate("window._tones=[];const o=AudioContext.prototype.createOscillator;AudioContext.prototype.createOscillator=function(){_tones.push(1);return o.call(this)};0")
        T = lambda: pg.evaluate("_tones.splice(0).length")
        async def scan(t): await pg.evaluate("t=>{_fcB=t.toUpperCase();_fcT=performance.now();document.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter',bubbles:true,cancelable:true}))}", t); await pg.wait_for_timeout(110)
        L = lambda c: "https://almshrqigold.com/p/" + c
        fl = lambda: pg.evaluate("$('fcFlash').className")
        await scan(L(codes[300])); check("5 a new label: green, one soft chime", 0 < await T() <= 6 and "g" in (await fl()).split() and "on" in await fl(), await fl())
        check("5b the light never blurs the screen (that was the heaviest part)", await pg.evaluate("getComputedStyle($('fcFlash')).backdropFilter") == "none")
        await scan(L(codes[300]))
        check("5b the flash never blurs the screen (that was the heaviest part)", await pg.evaluate("getComputedStyle($('fcFlash')).backdropFilter") == "none")
        check("6 the label sent twice in one press: its green stays", await T() == 0 and "r" not in (await fl()).split(), await fl())
        await pg.wait_for_timeout(500); seen = []
        for _ in range(6):                                          # the same label again and again, faster than the light fades
            await pg.evaluate("$('fcFlash').className='x'"); await scan(L(codes[300])); seen.append(await fl())
        check("6b read again right away, over and over: red every single time, never silent", all("r" in x.split() and "on" in x for x in seen), seen)
        check("6c and it stays written beside the count", "انمسحت من قبل" in await pg.inner_text("#fcLast") and codes[300] in await pg.inner_text("#fcLast"), await pg.inner_text("#fcLast"))
        await pg.wait_for_timeout(950); await T()
        await scan(L(codes[7])); check("7 a label counted earlier: red «انمسحت» with its time, one low note pair", 0 < await T() <= 6 and "r" in (await fl()).split() and "من قبل" in await pg.inner_text("#fcFlash"), await fl())
        for c in codes[8:14]: await scan(L(c))
        check("7b a run of repeats does not nag: at most one more sound", await T() <= 6)
        await pg.wait_for_timeout(1700); await scan(L(codes[300])); check("8 the last label shown again later is red too", "r" in (await fl()).split() and "on" in await fl())
        for bad in ("https://almshrqigold.com/p/A0000", "https://almshqigold.com/p/A00001", "ttps://almshrqigold.com/", L(codes[5]) + "7"):
            await scan(bad)
        check("9 a read with letters missing is not an alarm: nothing stops, nothing is counted, no notice", not await pg.evaluate("FC.stop") and await pg.inner_text("#fcN") == "301"
              and s.one("SELECT COUNT(*) n FROM notifications WHERE kind='count_alert'")["n"] == 0 and "سحه" in await pg.inner_text("#fcLast"), await pg.inner_text("#fcLast"))
        check("9b but it shows: an orange flash", "y" in (await fl()).split(), await fl())
        n0 = int(await pg.inner_text("#fcN")); await pg.keyboard.type(L(codes[330]).upper(), delay=2); await pg.wait_for_timeout(600)
        check("9c a label whose Enter was lost is counted by itself", await pg.inner_text("#fcN") == str(n0 + 1) and "g" in (await fl()).split(), await pg.inner_text("#fcN"))
        await pg.evaluate("c=>{const p=FC.p[c];delete FC.sc[c];FC.S=fcStats();FC.last=null;fcUpdate(true)}", codes[330])
        await scan(L(codes[301]) + L(codes[302])); check("10 two labels run together (a lost Enter): both counted", await pg.inner_text("#fcN") == "303", await pg.inner_text("#fcN"))
        await pg.click("#fcSnd"); await T(); await scan(L(codes[303])); await pg.wait_for_timeout(1000); await scan(L(codes[20]))
        check("11 the switch: new labels and repeats go silent, and it is kept", await T() == 0 and await pg.evaluate("localStorage.getItem('gm_fcsnd')") == "0")
        await scan(L(codes[304]))
        await scan(L("A999999")); await pg.wait_for_timeout(500)
        check("13 a strange label still stops everything, with its alarm, whatever the switch", await T() >= 6 and await pg.evaluate("FC.stop"))
        await scan(L(codes[305])); check("14 while stopped nothing is counted", await pg.inner_text("#fcN") == "305", await pg.inner_text("#fcN"))
        await scan(L(codes[305])); await scan(L(codes[7])); await scan(L("A999998")); await scan(L(codes[306])); await scan(L(codes[307])); await pg.wait_for_timeout(300)
        check("14b the alert says how many wait (the same label twice in a row is one)", "بعدها: 5" in await pg.inner_text("#fcStop"), await pg.inner_text("#fcStop"))
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "count_hold.png"))
        await pg.click("#fcStop .btn"); await pg.wait_for_timeout(500)
        check("15 confirmed: the waiting ones are counted by themselves, up to another strange label, which stops again", await pg.inner_text("#fcN") == "306"
              and await pg.evaluate("FC.stop") and "A999998" in await pg.inner_text("#fcStop") and "بعدها: 2" in await pg.inner_text("#fcStop"), await pg.inner_text("#fcStop"))
        await pg.click("#fcStop .btn"); await pg.wait_for_timeout(300)
        check("15b then the rest", await pg.inner_text("#fcN") == "308" and not await pg.evaluate("FC.stop||FC.hold.length"), await pg.inner_text("#fcN"))
        await scan(L("A999997")); await pg.wait_for_timeout(300); await scan(L(codes[308])); await pg.click("#fcStop .btn"); await pg.wait_for_timeout(200)
        check("15c a single one read just before confirming is counted too", await pg.inner_text("#fcN") == "309", await pg.inner_text("#fcN"))
        await pg.evaluate("window._cf=0;window.confirm=()=>{_cf++;return false};0"); await pg.wait_for_timeout(1500)
        check("15d the reader's chip: all in", "وصل كله" in await pg.inner_text("#fcRd"))
        await pg.keyboard.press("KeyA"); await pg.evaluate("closeCount()")
        check("15e labels still arriving: the chip says so and the count can't be closed", "يوصل" in await pg.inner_text("#fcRd") and await pg.evaluate("_cf") == 0)
        if os.environ.get("SHOTS"): await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "count_arriving.png"))
        await pg.wait_for_timeout(1700); await pg.evaluate("closeCount()"); check("15f quiet: it asks as before", await pg.evaluate("_cf") == 1 and "وصل كله" in await pg.inner_text("#fcRd"))
        await pg.evaluate("_fcB='';0")
        if os.environ.get("SHOTS"): await pg.wait_for_timeout(1200); await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "count_new.png"))
        if os.environ.get("SHOTS"):
            for n, c in (("light_green", codes[400]), ("light_red", codes[30])):
                await pg.evaluate("c=>{fcScan(c)}", c); await pg.wait_for_timeout(170); await pg.screenshot(path=os.path.join(os.environ["SHOTS"], n + ".png")); await pg.wait_for_timeout(1700)
            w = await pg.evaluate("""async()=>{const A=new OfflineAudioContext(1,44100*7.2,44100);fcNotes(A,.2,'ok');fcNotes(A,.75,'ok');fcNotes(A,1.3,'ok');fcNotes(A,2.6,'re');fcNotes(A,4.2,'al');return [...(await A.startRendering()).getChannelData(0)].map(v=>Math.round(Math.max(-1,Math.min(1,v))*32767)+0)}""")
            import wave, array
            with wave.open(os.path.join(os.environ["SHOTS"], "sounds.wav"), "wb") as f: f.setnchannels(1); f.setsampwidth(2); f.setframerate(44100); f.writeframes(array.array("h", [int(x) for x in w]).tobytes())
            print("   peak", max(map(abs, w)))
        check("16 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
