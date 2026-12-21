"""Dec 2026: «مساعد المحل» brings reports on the screen when asked: «طلّع لي جرد أمس», «جرد يوم 18», «تقرير مبيعات يوم كذا».
The stocktake report: expected and found (pieces and grams), the missing pieces by name, the strange labels, who counted and
when. It also knows the new features (units, fast stocktake, the closed-day rule, capital QR) from the guide."""
import asyncio, datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
from playwright.async_api import async_playwright
import core, ops, shop_ai, guide
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
api.login("owner", "123456")
br = s.branches()[0]["id"]
A = shop_ai.ShopAssistant(s, app.lock, None)

# a stocktake two days ago with two pieces missing and one sold label scanned
avail = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' AND branch_id=? ORDER BY code", (br,))]
sold = avail[-1]
s.create_sale(own, [{"code": sold}], "زبون", "", pay_method="cash")
avail = avail[:-1]
d2 = (dt.date.today() - dt.timedelta(days=2)).isoformat()
d1 = (dt.date.today() - dt.timedelta(days=1)).isoformat()
tid = ops.stocktake_start(s, own, br); tid = tid["id"] if isinstance(tid, dict) else tid
ops.stocktake_add(s, own, tid, [{"code": c, "ts": core.now()} for c in avail[2:]] + [{"code": sold, "ts": core.now()}])
ops.stocktake_close(s, own, tid)
s.db.execute("UPDATE stocktakes SET started_at=?, closed_at=? WHERE id=?", (d2 + " 21:10:00", d2 + " 21:34:00", tid)); s.db.commit()
# yesterday: everything there
tid2 = ops.stocktake_start(s, own, br); tid2 = tid2["id"] if isinstance(tid2, dict) else tid2
ops.stocktake_add(s, own, tid2, [{"code": c, "ts": core.now()} for c in avail])
ops.stocktake_close(s, own, tid2)
s.db.execute("UPDATE stocktakes SET started_at=?, closed_at=? WHERE id=?", (d1 + " 22:00:00", d1 + " 22:15:00", tid2)); s.db.commit()

out, card = A.tool("stocktake_report", {"date": d2})
t = out["stocktakes"][0] if out.get("stocktakes") else {}
check("1 the day's stocktake is found by its date", out.get("found") and len(out["stocktakes"]) == 1 and card["type"] == "counts", out)
check("2 expected and found pieces", t.get("expected_n") == len(avail) and t.get("found_n") == len(avail) - 2, t)
check("3 the two missing pieces by code and name", sorted(m["code"] for m in t["missing"]) == sorted(avail[:2]) and all(m["title"] for m in t["missing"]), t.get("missing"))
check("4 the sold label scanned is listed as strange, with why", [x["code"] for x in t["extra"]] == [sold] and "مباعة" in t["extra"][0]["why"], t.get("extra"))
check("5 who counted, when, how long", t["by"] and t["started_at"].startswith(d2) and t["minutes"] == 24, t)
out, card = A.tool("stocktake_report", {"date": "أمس"})
check("6 «أمس» is yesterday's stocktake, all there", out.get("found") and out["stocktakes"][0]["missing_n"] == 0 and out["stocktakes"][0]["started_at"].startswith(d1), out)
dd = dt.date.fromisoformat(d2)
out, _ = A.tool("stocktake_report", {"date": "%d/%d" % (dd.day, dd.month)})
check("7 «18/12» style dates work", out.get("found") and out["stocktakes"][0]["started_at"].startswith(d2), out)
out, card = A.tool("stocktake_report", {"date": (dt.date.today() - dt.timedelta(days=9)).isoformat()})
check("8 a day without a stocktake says so (no made-up card)", out.get("found") is False and card is None, out)
out, _ = A.tool("stocktake_report", {})
check("9 no date: the latest stocktake", out["stocktakes"][0]["started_at"].startswith(d1), out)
out, card = A.tool("stocktake_report", {"date_from": d2, "date_to": d1})
check("10 a range brings both", len(out["stocktakes"]) == 2)
out, card = A.tool("sales_report", {"date_from": d2, "date_to": d2})
check("11 the sales report of a given day still comes as a card", card["type"] == "stats" and card["from"] == d2, card)
tools = [t["function"]["name"] for t in shop_ai.TOOLS]
check("12 the model is offered the stocktake report", "stocktake_report" in tools)
check("13 the prompt tells it how to ask for reports", "stocktake_report" in shop_ai.PROMPT and "sales_report" in shop_ai.PROMPT)
g = json.dumps(guide.GUIDE if hasattr(guide, "GUIDE") else guide.guide_search("جرد"), ensure_ascii=False)
gs = lambda q: json.dumps(guide.guide_search(q), ensure_ascii=False)
check("14 the guide knows the fast stocktake", "تومض أخضر" in gs("الجرد وميض"))
check("15 the guide knows the closed-day rule", "كلمة سر المدير" in gs("فتح الوردية") and "ما انقفل" in gs("فتح الوردية"))
check("16 the guide knows the units", "العدد" in gs("حبات متطابقة"))
check("17 the guide knows the capital QR switch", "حروف كبيرة" in gs("طابعة الملصقات"))

# the card on screen (the answer comes from the stand-in model that calls the tool like the real one)
def fake_model(req):
    msgs = req["messages"]
    if msgs[-1]["role"] == "user":
        return {"tool_calls": [{"id": "x1", "type": "function", "function": {"name": "stocktake_report", "arguments": json.dumps({"date": d2})}}]}
    return {"content": "جرد ذاك اليوم ناقص قطعتين."}
A2 = shop_ai.ShopAssistant(s, app.lock, fake_model)
ans = A2.ask("طلع لي تقرير الجرد يوم " + d2)
check("18 the answer carries the stocktake card", any(c["type"] == "counts" for c in ans["cards"]), ans)


async def m():
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api)
        await pg.evaluate("localStorage.setItem('theme','light');applyTheme&&applyTheme()")
        api.assistant_ask = lambda t, ctx=None: {"ok": True, "data": ans}       # the program's answer, as the real chat gets it
        await pg.evaluate("aiDock(true)"); await pg.wait_for_timeout(400)
        await pg.evaluate("aiAsk('طلع لي تقرير الجرد يوم %s')" % d2); await pg.wait_for_timeout(900)
        t = await pg.evaluate("[...document.querySelectorAll('.ai-cards')].pop().innerText")
        check("19 the card shows expected, found and missing", "المتوقع" in t and "الموجود" in t and "الناقص" in t, t)
        check("20 the missing pieces are listed by code", all(c in t for c in avail[:2]), t)
        check("21 the strange label is listed", sold in t and "غريب" in t, t)
        check("22 who counted and how long", "24 دقيقة" in t, t)
        if os.environ.get("SHOTS"):
            await pg.evaluate("[...document.querySelectorAll('.ai-cards')].pop().scrollIntoView({block:'start'})"); await pg.wait_for_timeout(300)
            await pg.screenshot(path=os.path.join(os.environ["SHOTS"], "ai_stocktake.png"))
        check("23 no page errors", not errs, errs)
        await b.close()
asyncio.run(m())
print(f"{sum(res)}/{len(res)} passed")
