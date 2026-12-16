"""Dec 2026: «مساعد المحل» — the owner's assistant inside the shop program. The language model is a stand-in that calls the
tools the way the real one does; everything else is the program's own code: the tools on the shop's data (invoices by a
name written any way, a customer's debt and lateness, grams per day/month/year with the period before, stock, the shop
now, the how-to guide), the actions with their confirm cards and passwords, the close-day flow, the server side (key
stays there, only a linked branch, a daily cap) and the reports."""
import datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import ops, ledger, shop_ai, reports, pos_ai, pos_sync, guide
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
api.login("owner", "123456")
codes = [r["code"] for r in s.q("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 6")]
i1 = s.create_sale(own, [{"code": codes[0]}], "محمد أحمد علي", "777111222")
i2 = s.create_sale(own, [{"code": codes[1]}], "فاطمة عبدالله", "777333444")
i3 = s.create_sale(own, [{"code": codes[2]}], "محمد احمد علي", "777111222", pay_method="credit")
ledger.ensure(s)
ledger.add_sale_debt(s, own, i3, 100000, 5)
s.db.execute("UPDATE debts SET due=? WHERE invoice=?", ((dt.date.today() - dt.timedelta(days=4)).isoformat(), i3["number"])); s.db.commit()
old_day = (dt.date.today() - dt.timedelta(days=40)).isoformat()
s.db.execute("UPDATE invoices SET created_at=? WHERE number=?", (old_day + " 11:00:00", i2["number"])); s.db.commit()

A = shop_ai.ShopAssistant(s, app.lock, None)
out, card = A.tool("find_invoices", {"customer": "محمد احمد"})
check('1 invoices by a name written another way (احمد/أحمد) find both of his', out["count"] == 2 and card["type"] == "invoices", out)
out, card = A.tool("customer_account", {"name_or_phone": "محمد أحمد علي"})
check('2 his account: what he owes, 4 days late, the last day to pay, and his purchases',
      out.get("owes", 0) > 0 and out["days_late"] == 4 and out["due_date"] and out["purchases"] == 2 and card["type"] == "customer", out)
out, card = A.tool("customer_account", {"name_or_phone": "1222"})
check('3 the last 4 digits of the phone find him too', out.get("phone", "").endswith("777111222"), out)
out, card = A.tool("debtors", {"only_late": True})
check('4 the late debtors list', out["count"] == 1 and out["rows"][0]["days_late"] == 4, out)
today = dt.date.today().isoformat()
out, card = A.tool("sales_report", {"date_from": today, "date_to": today})
check('5 grams sold today with the day before to compare', out["invoices"] == 2 and out["grams"] > 0 and "previous_period" in out and card["type"] == "stats", out)
out, _ = A.tool("sales_report", {"date_from": old_day[:7] + "-01", "date_to": today})
check('6 a longer period is grouped and counts the old sale too', out["invoices"] == 3, out["invoices"])
out, card = A.tool("stock", {})
out2, card2 = A.tool("stock", {"q": codes[3]})
check('7 stock by kind, and a piece by its code', out["available_pieces"] > 0 and out2["count"] == 1 and card2["type"] == "pieces")
out, card = A.tool("today_status", {})
check('8 the shop now: the shift (open in tests), today\'s sales, the restock counter at 300 g', out["shift"]["open"] and out["restock"]["alert_at_grams"] == 300 and card["type"] == "status", out)
for q, key in (("كيف أسكر الوردية", "shift_close"), ("كيف أقفل اليوم", "close_day"), ("الطابعة ما تطبع", "printer_trouble"), ("ليش البيع مقفول", "locked")):
    out, card = A.tool("guide", {"topic": q})
    check('9 guide: «%s» → %s' % (q, key), out["sections"] and guide.guide_search(q)[0]["key"] == key and card["type"] == "guide")
out, _ = A.tool("run_sql", {"sql": "SELECT COUNT(*) n FROM invoices"})
bad, _ = A.tool("run_sql", {"sql": "DELETE FROM invoices"})
prot, _ = A.tool("run_sql", {"sql": "SELECT * FROM users"})
check('10 free questions read only: a SELECT works; deleting and the users table are refused', out.get("rows") and out["rows"][0]["n"] >= 3 and "error" in bad and "error" in prot, (out, bad, prot))
# actions
out, card = A.tool("print_invoice", {"number": i1["number"]})
check('11 printing waits for the owner: a confirm card naming the invoice, the customer and the amount',
      card["type"] == "action" and card["do"] == "print_invoice" and not card["auto"] and "محمد" in card["label"] and card["need"] == "confirm")
out, card = A.tool("print_invoice", {"number": i1["number"], "confirmed": True})
check('12 ...after his «نعم» it prints straight away', card["auto"] and card["params"]["number"] == i1["number"])
out, card = A.tool("adjust_print", {"move_right_mm": -1.5})
check('13 «more space on the left»: the invoice moves left 1.5 mm, applied at once', card["auto"] and card["params"]["dx"] == -1.5)
out, card = A.tool("set_theme", {"mode": "dark"})
check('14 «night mode»', card["params"]["mode"] == "dark" and card["auto"])
out, card = A.tool("set_prices", {"k21_sell": 61234, "k21_buy": 60234})
bad, _ = A.tool("set_prices", {"k21_sell": 50000, "k21_buy": 60234})
check('15 prices need the password card; a buy price above the sell price is refused', card["need"] == "password" and "error" in bad)
out, card = A.tool("close_shift", {})
check('16 closing the shift: a card asking the counted cash and the password, with what should be in the drawer', card["need"] == "cash_password" and "expected_in_drawer" in out)
out, card = A.tool("close_day_flow", {})
check('17 «let\'s close the day»: the three-step card', card["type"] == "closeday")

# the program side: passwords, the close-day flow inside the chat
r = api.assistant_do("set_prices", {"k21_sell": 61234, "k21_buy": 60234}, {"password": "wrong"})
check('18 a wrong password changes nothing', not r["ok"] and (s.current_prices() or {}).get("k21_sell") != 61234, r)
r = api.assistant_do("set_prices", {"k21_sell": 61234, "k21_buy": 60234}, {"password": "123456"})
check('19 with the password the prices are set', r["ok"] and s.current_prices()["k21_sell"] == 61234, r)
r = api.assistant_do("stocktake_start", {}, {"password": "x"})
check('20 the stocktake will not start without the password', not r["ok"])
r = api.assistant_do("stocktake_start", {}, {"password": "123456"})
tid = r["data"]["stocktake"]["id"]
left = [x["code"] for x in s.q("SELECT code FROM pieces WHERE status IN ('available','reserved')")]
for c in left[:-1]:
    r2 = api.assistant_do("stocktake_scan", {"id": tid}, {"code": c})
check('21 scans inside the chat count up', r2["ok"] and r2["data"]["stocktake"]["found_n"] == len(left) - 1)
r = api.assistant_do("stocktake_close", {"id": tid}, {})
check('22 finishing says what is missing', r["ok"] and "ناقص 1" in r["data"]["text"], r)
check('23 the cashier is now closed (stocktake during the shift)', "انتهى الجرد" in api.till_lock()["data"])
r = api.assistant_do("close_day", {}, {"password": "123456"})
check('24 closing the day before the drawer is counted is refused', not r["ok"] and "الدرج" in r["error"], r)
r = api.assistant_do("shift_close", {}, {"cash": "0", "password": "123456"})
check('25 the drawer counted with the password closes the shift', r["ok"] and "انقفلت الوردية" in r["data"]["text"], r)
r = api.assistant_do("close_day", {}, {"password": "123456"})
check('26 then the day closes, with the report', r["ok"] and r["data"]["closed"], r)
r = api.assistant_do("shift_open", {}, {"cash": "25000"})
check('27 opening the shift from the chat', r["ok"] and ops.current_shift(s, own)["opening_cash"] == 25000, r)
r = api.assistant_do("restock_limit", {"grams": 350}, {})
check('28 the restock limit changes', r["ok"] and ops.restock_state(s)["threshold_g"] == 350)
seller = s.one("SELECT id FROM users WHERE role!='owner' AND active=1 LIMIT 1")
if seller:
    api._uid = seller["id"]
    r = api.assistant_do("restock_done", {}, {})
    check('29 only the owner: anyone else is refused', not r["ok"])
    api._uid = own

# the conversation with a stand-in model
script = []
def fake_model(payload):
    return script.pop(0)(payload)
A2 = shop_ai.ShopAssistant(s, app.lock, fake_model)
script = [lambda p: {"tool_calls": [{"id": "t1", "function": {"name": "customer_account", "arguments": json.dumps({"name_or_phone": "محمد احمد"})}}]},
          lambda p: {"content": "محمد عليه %s ريال ومتأخر 4 أيام." % [m for m in p["messages"] if m["role"] == "tool"][0]["content"][:5]}]
r = A2.ask("كم على محمد؟")
check('30 a question runs the tool and comes back with the text and the customer card', "متأخر" in r["text"] and r["cards"] and r["cards"][0]["type"] == "customer", r)
sysmsg = []
script = [lambda p: (sysmsg.append(p["messages"][0]["content"]), {"content": "تمام"})[1]]
A2.ask("الهوامش", {"margin_mm": 3})
check('31 the screen\'s printing settings and today\'s date go with the question', "إعدادات طباعة الفاتورة" in sysmsg[0] and dt.date.today().isoformat() in sysmsg[0])

# the server side
srv_app = H.make_app()[0]
class Ag:
    def cfg(self): return {"api_key": "sk-x", "model": "gpt-6-luna", "price_in": 0.1, "price_out": 0.5}
srv_app.agent = Ag()
key = pos_sync.keys(srv_app.store, srv_app.store.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
sent = []
def opener(k, payload):
    sent.append((k, payload)); return {"choices": [{"message": {"content": "أهلاً"}}], "usage": {"prompt_tokens": 2000, "completion_tokens": 100}}
code, body = pos_ai.handle(srv_app, {"key": key, "messages": [{"role": "user", "content": "x"}], "tools": shop_ai.TOOLS}, opener)
check('32 the server answers a linked branch with the shop key and its own model', code == 200 and body["message"]["content"] == "أهلاً" and sent[0][0] == "sk-x" and sent[0][1]["model"] == "gpt-6-luna")
code, _ = pos_ai.handle(srv_app, {"key": "wrong", "messages": [{"role": "user", "content": "x"}]}, opener)
check('33 an unknown program is refused', code == 403)
srv_app.store.set_setting("pos_ai_spend", {"day": dt.date.today().isoformat(), "usd": 5.0, "n": 99})
code, body = pos_ai.handle(srv_app, {"key": key, "messages": [{"role": "user", "content": "x"}]}, opener)
check('34 the day cap stops it politely', code == 429 and "بكرة" in body["error"])

# reports
r = api.report("day", today)
check('35 the report for today with the day before', r["ok"] and r["data"]["cur"]["invoices"] == 2 and r["data"]["prev_from"] < today)
r = api.report("month", today)
check('36 a month: grouped by day, the log has today', r["ok"] and r["data"]["group"] == "day" and any(x["k"] == today for x in r["data"]["log"]))
r = api.report("year", today)
check('37 a year: grouped by month', r["ok"] and r["data"]["group"] == "month")
a, b, pa, pb = reports.bounds("month", "2026-03-15")
check('38 a month\'s bounds and the month before', (a, b, pa, pb) == ("2026-03-01", "2026-03-31", "2026-02-01", "2026-02-28"))
# Dec 2026: a day said any way
D0 = dt.date(2026, 12, 16)
for said, want in (("19/6", "2026-06-19"), ("١٩/٦", "2026-06-19"), ("تسعطعش ستة", "2026-06-19"), ("تسعة عشر الشهر السادس", "2026-06-19"),
                   ("19 يونيو", "2026-06-19"), ("19 حزيران 2025", "2025-06-19"), ("واحد وعشرين ثلاثة", "2026-03-21"), ("20/12", "2025-12-20"),
                   ("أمس", "2026-12-15"), ("بتاريخ 19-6-2026", "2026-06-19"), ("كلام", None)):
    got = shop_ai.loose_date(said, D0)
    check('39 «%s» → %s' % (said, want), got == want, got)
# Dec 2026: a short name and a date
a1 = s.create_sale(own, [{"code": s.one("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 1")["code"]}], "نشوان أحمد محمد ملهي", "777000111")
a2 = s.create_sale(own, [{"code": s.one("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 1")["code"]}], "نشوان علي سعيد", "777000222")
s.db.execute("UPDATE invoices SET created_at='2026-12-11 10:00:00' WHERE number=?", (a1["number"],)); s.db.commit()
o = A.t_find_invoices(customer="نشوان ملهي", date="11/12")[0]
check('40 «نشوان ملهي يوم 11 شهر 12» → نشوان أحمد محمد ملهي', [r["customer_name"] for r in o["invoices"]] == ["نشوان أحمد محمد ملهي"], o)
o = A.t_find_invoices(customer="نشوان ملهي", date=dt.date.today().strftime("%d/%m"))[0]
check('41 that day only a similar name bought: not taken for him; his nearest invoice instead', [r["number"] for r in o["invoices"]] == [a1["number"]] and "أقرب" in o.get("note", ""), o)
print(f"{sum(res)}/{len(res)} passed")
