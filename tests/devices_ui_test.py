import asyncio, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright
import pos_harness as H
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
async def m():
    app, api = H.make_app()
    api.devices_scan = lambda: {"ok": True, "data": {"auto": True, "printers": [], "devices": [
        {"id": "1", "name": "POS80 Printer", "kind": "receipt", "kind_ar": "طابعة فواتير حرارية", "vid": "0483", "pid": "5743", "ok": False, "needs_driver": True},
        {"id": "2", "name": "Honeywell", "kind": "scanner", "kind_ar": "قارئ QR / باركود", "vid": "0C2E", "pid": "0B61", "ok": True, "needs_driver": False}],
        "plan": {"doc": "POS-58", "paper": "th58", "label": "Xprinter XP-365B", "label_size": "40x30"}}}
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("openSettings('devices')"); await pg.wait_for_timeout(1500)
        t = await pg.inner_text('#devT')
        check('1 devices listed with their kind and state', 'POS80 Printer' in t and 'يحتاج تعريف' in t and 'قارئ QR' in t, t)
        check('2 install button shown when a driver is missing', await pg.evaluate("$('devInst').style.display") == '')
        o = await pg.evaluate("[PRINT_SIZE, lbGet().doc, lbGet().pr, lbGet().sz]")
        check('3 printing set by itself: 58 mm paper, invoice and label printers, label size stays the 75x13 tail label', o == ['th58', 'POS-58', 'Xprinter XP-365B', 'tail75'], o)
        await pg.evaluate("$('print').innerHTML=invHTML({number:'X1',kind:'sale',items:[],total:1000,created_at:'2026-12-02',customer_name:'a',lines:[],shop:{}})"); 
        w = await pg.evaluate("(()=>{TH();const e=document.querySelector('#print .inv.th');return e?getComputedStyle(e).width:null})()")
        check('4 the invoice is laid out for 58 mm', w is not None and float(w[:-2]) < 200, w)
        check('5 no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(m()); print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
