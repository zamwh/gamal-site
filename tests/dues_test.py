"""Credit sale with a last day to pay (owner, 2026-12-02): the days are typed in the credit window; the program shows the date; the server
WhatsApps the customer the day before and gives the staff a call list on Telegram on the day."""
import asyncio, datetime, json, os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import core, ledger, pos_sync, dues
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
TODAY = datetime.date.today()
iso = lambda n: (TODAY + datetime.timedelta(days=n)).isoformat()

# ---------- the ledger (the shop program) ----------
app, api = H.make_app(); s = app.store
owner = s.login("owner", "123456")["id"]
pcs = s.q("SELECT code FROM pieces WHERE status='available' LIMIT 3")
def credit(code, phone, name, days, paid=0):
    inv = s.create_sale(owner, [{"code": code}], name, phone, 0, "", 0, "credit")
    ledger.add_sale_debt(s, owner, inv, paid, days); return inv
i1 = credit(pcs[0]["code"], "0777111222", "علي", 15)
i2 = credit(pcs[1]["code"], "0777333444", "سالم", 0)
d = s.q("SELECT invoice,due FROM debts WHERE kind='sale' ORDER BY id")
check("1 the date is today + the days typed; zero days means no date", d[0]["due"] == iso(15) and d[1]["due"] is None, d)
od = ledger.open_dues(s)
check("2 only the debt with a date goes to the server list", len(od) == 1 and od[0]["phone"] == "777111222" and od[0]["due"] == iso(15) and od[0]["owed"] > 0, od)
check("3 the statement and the customers list carry the date", ledger.statement(s, "0777111222")["lines"][0]["due"] == iso(15)
      and [c for c in __import__("ops").customers(s) if c["phone"] == "777111222"][0]["due"] == iso(15))
ledger.receive(s, owner, "0777111222", ledger.owed(s, "0777111222"), "كامل")
check("4 a customer who paid everything leaves the list", ledger.open_dues(s) == [])
try:
    ledger.add_sale_debt(s, owner, s.create_sale(owner, [{"code": pcs[2]["code"]}], "x", "0777555666", 0, "", 0, "credit"), 0, 99999); ok = False
except core.GoldError: ok = True
check("5 an absurd number of days is refused", ok)

# ---------- the server: list, WhatsApp the day before, Telegram on the day ----------
srv = H.make_app()[0]; ss = srv.store
class WA:
    def __init__(self): self.sent = []; self.ok = True
    def cfg(self): return {"debt_reminder": True, "template_debt": ""}
    def ready(self, c=None): return True
    def send_text(self, to, text, by=""): self.sent.append(("text", to, text)); return {"ok": self.ok}
    def send_template(self, to, name, params=None, by=""): self.sent.append(("tpl", to, name, params)); return {"ok": self.ok}
class Bot:
    def __init__(self): self.sent = []
    def call(self, token, method, data, timeout=0): self.sent.append(data); return {"ok": True}
srv.wa = WA(); srv.bot = Bot()
ss.set_setting("telegram", {"token": "T", "enabled": True, "staff": {"111": {}}, "link_code": "1"}); ss.db.commit()
def push(rows):
    pos_sync._apply_dues(ss, rows)
rows = [{"key": "A1", "phone": "0777111222", "name": "علي", "due": iso(1), "amount": 5e6, "owed": 5e6},
        {"key": "A2", "phone": "0777333444", "name": "سالم", "due": iso(0), "amount": 2e6, "owed": 2e6},
        {"key": "A3", "phone": "0777999000", "name": "خالد", "due": iso(0), "amount": 1e6, "owed": 1e6},
        {"key": "A4", "phone": "0777888000", "name": "ناصر", "due": iso(7), "amount": 3e6, "owed": 3e6}]
push(rows)
check("6 the server keeps the program's list", len(ss.q("SELECT * FROM pos_dues")) == 4)
n = dues.whatsapp_round(srv)
w = srv.wa.sent
check("7 WhatsApp: only the one whose last day is tomorrow, with name, amount and «غداً»", n == 1 and len(w) == 1 and w[0][1] == "967777111222" and "علي" in w[0][2] and "5,000,000" in w[0][2] and "غداً" in w[0][2], w)
check("8 …and only once", dues.whatsapp_round(srv) == 0 and len(srv.wa.sent) == 1)
push(rows)
check("9 a new sync does not reset the marks", dues.whatsapp_round(srv) == 0)
D = lambda h, m=0, days=0: datetime.datetime.combine(TODAY + datetime.timedelta(days=days), datetime.time(h, m))
check("10 Telegram before 9 in the morning sends nothing", dues.telegram_round(srv, D(8, 30)) == 0 and not srv.bot.sent)
k = dues.telegram_round(srv, D(9, 5))
msgs = srv.bot.sent
cards = [m for m in msgs if "reply_markup" in m]
alltxt = "\n".join(m["text"] for m in msgs)
check("11 Telegram at 9: a header and one card per customer of today (not tomorrow's, not next week's)", k == 2 and len(cards) == 2 and "سالم" in alltxt and "خالد" in alltxt and "علي" not in alltxt and "ناصر" not in alltxt
      and "+967777333444" in alltxt and "2,000,000" in alltxt, alltxt)
kb = cards[0]["reply_markup"]["inline_keyboard"]
flat = [b for r in kb for b in r]
cb = {b["callback_data"].split(":")[1] for b in flat if "callback_data" in b}
check("12 each card: promise (tomorrow, 3 days, a week), paid, no answer, wrong number, and a WhatsApp button", cb == {"p1", "p3", "p7", "paid", "na", "bad"} and any(b.get("url", "").startswith("https://wa.me/967777") for b in flat), flat)
check("13 the list is sent once a day", dues.telegram_round(srv, D(15)) == 0 and len(srv.bot.sent) == 3)
# --- the call is not finished until a result is written
n0 = len(srv.bot.sent)
check("13a before noon no nudge", dues.nudge_round(srv, D(11)) == 0)
check("13b at 12:30 (3 hours after the list went out) both unconfirmed customers get a nudge card", dues.nudge_round(srv, D(12, 30)) == 2 and len(srv.bot.sent) == n0 + 2 and all("ما زال لم تُسجَّل" in m["text"] for m in srv.bot.sent[n0:]))
check("13c …and not again straight away", dues.nudge_round(srv, D(12, 40)) == 0)
msg = dues.on_callback(srv, {"data": "dc:p3:0777333444"}, "أبو علي", today=TODAY.isoformat())
r = ss.one("SELECT call_status, follow, call_by FROM pos_dues WHERE key='A2'")
check("14a «وعد 3 أيام»: saved with the date and who wrote it", r["call_status"] == "promise" and r["follow"] == iso(3) and r["call_by"] == "أبو علي" and "وعد" in msg, (r, msg))
check("14b a confirmed customer gets no more nudges and is out of the list until the promised day", dues.nudge_round(srv, D(16)) == 1 and dues.telegram_round(srv, D(17)) == 0)
dues.on_callback(srv, {"data": "dc:bad:0777999000"}, "أبو علي", today=TODAY.isoformat())
check("14c «رقم خاطئ»: out of every list, and the message says to fix the number", ss.one("SELECT call_status FROM pos_dues WHERE key='A3'")["call_status"] == "wrong" and "صحّح" in dues.on_callback(srv, {"data": "dc:bad:0777999000"}, "x", today=TODAY.isoformat()))
check("14d the results are kept as a record", ss.one("SELECT COUNT(*) n FROM due_calls")["n"] >= 2)
before = len(srv.bot.sent); dues.summary_round(srv, D(20))
check("14e no summary before 9 pm", len(srv.bot.sent) == before)
push(rows + [])
# a customer nobody wrote a result for comes back next morning as overdue
push([dict(rows[1], key="A2", due=iso(0))]); ss.db.execute("UPDATE pos_dues SET call_status=NULL, follow=NULL, tg_sent=?, nudges=0, call_ts=NULL WHERE key='A2'", (iso(0),)); ss.db.commit()
left = dues.summary_round(srv, D(21, 10))
check("14f at 9 pm a summary names who is still unconfirmed", left == 1 and "سالم" in srv.bot.sent[-1]["text"] and "ملخص" in srv.bot.sent[-1]["text"], srv.bot.sent[-1])
check("14g …only once", dues.summary_round(srv, D(21, 20)) == 0)
n1 = len(srv.bot.sent)
k2 = dues.telegram_round(srv, D(9, 0, 1))
card = [m for m in srv.bot.sent[n1:] if "reply_markup" in m][0]
check("14h next morning he is back, marked overdue by a day", k2 == 1 and "متأخر 1 يوم" in card["text"] and "سالم" in card["text"], card)
dues.on_callback(srv, {"data": "dc:paid:0777333444"}, "أبو علي", today=iso(1))
k3 = dues.telegram_round(srv, D(9, 0, 2))
txt3 = " ".join(m["text"] for m in srv.bot.sent[-3:])
check("14i «قال سدّد» but the program still shows the debt next day: he comes back with a warning", k3 == 1 and "قال إنه سدّد" in txt3, txt3)
push([r_ for r_ in rows if r_["key"] != "A2"])
check("14j when the program shows it paid, he leaves the list by himself", ss.one("SELECT 1 FROM pos_dues WHERE key='A2'") is None)
srv.wa.ok = False; push([dict(rows[3], due=iso(1))])
for _ in range(5): dues.whatsapp_round(srv)
check("14 if WhatsApp refuses it tries 3 times, not more", len([x for x in srv.wa.sent if x[1] == "967777888000"]) == 3, srv.wa.sent)
srv.wa.ok = True; push([dict(rows[3], due=iso(1))])
check("15 …still no more tries after the 3", dues.whatsapp_round(srv) == 0)
push([dict(rows[3], due=iso(2))]); push([dict(rows[3], due=iso(1))])
check("16 a moved date starts the reminders over", dues.whatsapp_round(srv) == 1)
push([])
check("17 when the program says no debts, the server list empties", ss.q("SELECT * FROM pos_dues") == [])
srv.wa.cfg = lambda: {"debt_reminder": True, "template_debt": "debt_tpl"}; srv.wa.sent.clear()
push([dict(rows[0], key="B1", due=iso(1))]); dues.whatsapp_round(srv)
check("18 with an approved template it sends the template (name, amount)", srv.wa.sent and srv.wa.sent[0][:3] == ("tpl", "967777111222", "debt_tpl") and srv.wa.sent[0][3] == ["علي", "5,000,000"], srv.wa.sent)
check("19 intl(): local and international numbers", dues.intl("0777123456") == "967777123456" and dues.intl("777123456") == "967777123456" and dues.intl("00967777123456") == "967777123456")

# ---------- the button handler inside the Telegram bot ----------
import telegram_bot
tb = telegram_bot.Bot(srv); calls = []
tb.call = lambda token, method, data=None, timeout=0: calls.append((method, data)) or {"ok": True}
ss.set_setting("telegram", {"token": "T", "enabled": True, "staff": {"111": {}}, "link_code": "1"}); ss.db.commit()
push([{"key": "Z1", "phone": "0777444555", "name": "فهد", "due": iso(0), "amount": 1e6, "owed": 1e6}])
q = {"id": "q1", "data": "dc:p7:0777444555", "from": {"id": 111, "first_name": "أبو علي"}, "message": {"chat": {"id": 111}, "message_id": 9}}
tb.handle("T", {"update_id": 1, "callback_query": q})
ed = [c for c in calls if c[0] == "editMessageText"]
check("25 a staff tap on a card button writes the result and replaces the card (with a way to change it)", ss.one("SELECT call_status, follow FROM pos_dues WHERE key='Z1'")["follow"] == iso(7)
      and ed and "وعد بالسداد بعد أسبوع" in ed[0][1]["text"] and "dc:re:" in ed[0][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], calls)
calls.clear(); q2 = dict(q, id="q2", data="dc:re:0777444555"); tb.handle("T", {"update_id": 2, "callback_query": q2})
check("26 «change the result» brings the buttons back", calls and any(c[0] == "editMessageText" and "dc:p3:" in json.dumps(c[1]) for c in calls), calls)
calls.clear(); q3 = dict(q, id="q3", data="dc:bad:0777444555", **{"from": {"id": 999, "first_name": "غريب"}}, message={"chat": {"id": 999}, "message_id": 3})
tb.handle("T", {"update_id": 3, "callback_query": q3})
check("27 someone who is not staff cannot write a result", ss.one("SELECT call_status FROM pos_dues WHERE key='Z1'")["call_status"] == "promise" and not [c for c in calls if c[0] == "editMessageText"], calls)

# ---------- the shop program's screen ----------
async def ui():
    app2, api2 = H.make_app()
    async with async_playwright() as p:
        b, pg, errs = await H.open_ui(p, api2)
        await pg.evaluate("go('sale')")
        pc = app2.store.q("SELECT code FROM pieces WHERE status='available' LIMIT 1")[0]["code"]
        await pg.fill('#scan', pc); await pg.press('#scan', 'Enter'); await pg.wait_for_timeout(500)
        await pg.evaluate("setCust('محمد','0777121212')"); await pg.keyboard.press('F2'); await pg.wait_for_timeout(500)
        await pg.keyboard.press('4'); await pg.wait_for_timeout(500)
        check("20 the credit window has the days field with quick buttons and the date", await pg.locator('#crD').is_visible() and await pg.locator('#crDs span').count() == 5 and 'آخر موعد' in await pg.inner_text('#crDt'))
        await pg.click('#crDs span[data-n="15"]'); await pg.wait_for_timeout(200)
        check("21 pressing 15 يوم fills the field", await pg.input_value('#crD') == '15')
        await pg.click('#modal .btn.gold'); await pg.wait_for_timeout(1500)
        due = app2.store.one("SELECT due FROM debts WHERE kind='sale' ORDER BY id DESC LIMIT 1")
        check("22 the sale was saved with that last day", due and due["due"] == (TODAY + datetime.timedelta(days=15)).isoformat(), due)
        await pg.evaluate("go('cust')"); await pg.wait_for_timeout(700)
        t = await pg.inner_text('#custT')
        check("23 the customers table shows the date", 'موعد السداد' in t and (TODAY + datetime.timedelta(days=15)).isoformat() in t, t[:200])
        check("24 no page errors", not errs, errs)
        await b.close()
asyncio.run(ui())
print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
