"""WhatsApp agent as agreed on Dec 17 2026: it answers the usual questions on the shop's own number and never sells there
(no pieces, photos, piece prices or piece links); a real buyer goes to the team with an alarm; 3 replies a customer a day,
4 from day 10 and 5 from day 20 while spending keeps its pace; $80 cap; blocked numbers; after-hours; restarts; Meta's errors
through a real local HTTP server standing in for Meta; the 360dialog door; the link check."""
import datetime, hashlib, hmac, http.server, json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import whatsapp

# ---------------------------------------------------------------- a fake Meta (and 360dialog) on this machine
GOT, MODE = [], {"next": []}          # requests received; scripted answers (status, body) popped one by one, else 200 ok


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _answer(self, default):
        st, body = MODE["next"].pop(0) if MODE["next"] else (200, default)
        b = json.dumps(body).encode()
        self.send_response(st); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        GOT.append(("POST", self.path, dict(self.headers), body))
        self._answer({"messages": [{"id": "wamid.%d" % len(GOT)}]})

    def do_GET(self):
        GOT.append(("GET", self.path, dict(self.headers), None))
        if "subscribed_apps" in self.path:
            return self._answer({"data": [{"whatsapp_business_api_data": {"name": "gamal"}}]})
        if "message_templates" in self.path:
            return self._answer({"data": [{"name": "invoice_ar", "language": "ar", "status": "APPROVED"}]})
        if "configs/webhook" in self.path:
            return self._answer({"url": MODE.get("hook", "")})
        if "configs/templates" in self.path:
            return self._answer({"waba_templates": [{"name": "invoice_ar", "language": "ar", "status": "approved"}]})
        return self._answer({"display_phone_number": "+967 770 088 801", "verified_name": "جمال المشرقي", "quality_rating": "GREEN",
                             "platform_type": "CLOUD_API", "name_status": "APPROVED"})


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
LOCAL = "http://127.0.0.1:%d" % srv.server_address[1]
whatsapp.GRAPH = LOCAL + "/{v}/{path}"
whatsapp.D360 = LOCAL + "/d360/{path}"

# ---------------------------------------------------------------- the shop, with the model replaced by a script
k = kit()
k.store.set_setting("public_url", "https://almshrqigold.com")
ag = k.app.agent
ag.save({"enabled": True, "api_key": "sk-test"}) if hasattr(ag, "save") else None
c_ai = dict(k.store.setting("ai", {}) or {}); c_ai.update({"enabled": True, "api_key": "sk-test"}); k.store.set_setting("ai", c_ai)
ASKED, REPLY = [], {"q": []}


def fake_call_any(cfg, msgs):
    ASKED.append(msgs)
    r = REPLY["q"].pop(0) if REPLY["q"] else {"reply": "حياك الله، كيف أقدر أخدمك؟", "intent": "question", "handoff": False}
    if r == "ERROR":
        raise RuntimeError("model down")
    return ({"choices": [{"message": {"content": json.dumps(r, ensure_ascii=False)}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 900, "completion_tokens": 60}}, cfg)


ag._call_any = fake_call_any
wa = whatsapp.WhatsApp(k.app); k.app.wa = wa
notes, cards = [], []
wa._notify = lambda t: notes.append(t)
wa._card = lambda t, b: cards.append((t, b))
wa.save({"phone_number_id": "PN1", "waba_id": "WB1", "token": "EAAtok", "app_secret": "sec", "enabled": True,
         "organic_wait_s": 0, "ad_wait_s": 0, "reply_wait_s": 0, "template_invoice": "invoice_ar", "free_monthly": 1000})
wa.open_now = lambda c=None, ts=None: True                      # shop open, unless a test says otherwise
n_ = [0]


def say(text, frm, kind="text", ref=None, extra=None, wait=0.35):
    n_[0] += 1
    m = {"from": frm, "id": "wamid.in%d" % n_[0], "type": kind}
    if kind == "text":
        m["text"] = {"body": text}
    if extra:
        m.update(extra)
    if ref:
        m["referral"] = ref
    wa._on_message(m, "علي")
    time.sleep(wait)


def out_to(frm):
    num = "".join(ch for ch in frm if ch.isdigit())
    return [b for (mth, path, h, b) in GOT if mth == "POST" and b and b.get("to") == num]


def texts_to(frm):
    return [(b.get("text") or {}).get("body", "") for b in out_to(frm) if b.get("type") == "text"]


# 1 the agreed numbers, and an old saved «triage» moved to the agreed design
c = wa.cfg()
check("1 hybrid + concierge, 3 replies (4 at day 10, 5 at day 20), $80 a month",
      c["mode"] == "hybrid" and c["brain"] == "concierge" and (c["reply_max"], c["reply_d10"], c["reply_d20"], c["monthly_cap_usd"]) == (3, 4, 5, 80), c)
st = dict(k.store.setting("whatsapp")); st.pop("v17"); st["mode"] = "triage"; st["reply_max"] = 4; k.store.set_setting("whatsapp", st)
wa2 = whatsapp.WhatsApp(k.app)
check("2 an old form's «triage» becomes the agreed design once", wa2.cfg()["mode"] == "hybrid" and wa2.cfg()["reply_max"] == 3)
wa.save({"mode": "triage"}); w3 = whatsapp.WhatsApp(k.app)
check("3 ... and only once (the owner may still choose later)", w3.cfg()["mode"] == "triage")
wa.save({"mode": "hybrid"})

# blocked numbers
wa.save({"blocked": "0771234567\n+967 733 000 111, 550000111"})
check("4 the blocked list keeps any way the shop types the numbers",
      all(wa.blocked(x) for x in ("+967771234567", "967733000111", "+966550000111")) and not wa.blocked("+967771234568"))
GOT.clear(); notes.clear()
say("عندكم عقود؟ وبكم الجرام", "967771234567")
check("5 a blocked number gets no answer and no team note", not out_to("967771234567") and not notes, (GOT[-1:], notes))

# a normal question: the model answers; piece links never go out; the first answer carries the site
REPLY["q"] = [{"reply": "سعر الجرام اليوم 60,000 بيع. شوف هذي: https://almshrqigold.com/p/D000001 [[D000001]]", "intent": "price", "handoff": False}]
say("كم سعر الجرام اليوم؟", "967700000001")
t = texts_to("967700000001")
check("6 the customer gets one answer", len(t) == 1, t)
check("7 no piece link and no piece card ever leave on the shop's number", t and "/p/" not in t[0] and "[[" not in t[0], t)
check("8 the first answer ends with the site link", t and t[0].rstrip().endswith("https://almshrqigold.com"), t)
sysmsg = ASKED[-1][0]["content"]
check("9 the model is told the shop's real price and rules (21 only, exchange with the invoice, no selling here)",
      "60,000" in sysmsg and "عيار 21 فقط" in sysmsg and "بالفاتورة الأصلية" in sysmsg and "ما تبيع" in sysmsg, sysmsg[:200])
check("10 the model is never given the making charge to talk about", "لا تذكر المصنعية" in sysmsg)
check("11 no piece images are ever sent", not [b for (_, _, _, b) in GOT if b and b.get("type") == "image"])
check("12 the AI cost is counted in the shop's AI spending", ag._spent()[1] > 0, ag._spent())

# history: the model sees the earlier talk, not the current message twice
REPLY["q"] = [{"reply": "أكيد، الطقم يكون ببطاقة الفاتورة.", "intent": "question", "handoff": False}]
say("طيب والفاتورة فيها الوزن؟", "967700000001")
u = ASKED[-1][1]["content"]
check("13 the model reads the last messages of this chat (and the current one once)",
      "كم سعر الجرام اليوم" in u and u.count("طيب والفاتورة فيها الوزن") == 1, u)
check("14 later answers don't repeat the site link", "almshrqigold.com" not in texts_to("967700000001")[-1])

# a real buyer: handed over, alarm with the button, the agent goes quiet with him
cards.clear(); REPLY["q"] = [{"reply": "أبشر بالخير.", "intent": "buy_ready", "handoff": True, "why": "يبغى يحجز الطقم", "summary": "حجز طقم"}]
say("ابغى الطقم اللي في الموقع، كيف احجزه؟", "967700000002", wait=0.6)
t = texts_to("967700000002")
check("15 the buyer is told the shop's team continues with him here", t and "فريق المبيعات" in t[-1], t)
check("16 the team's alarm names what he wants and opens his chat", cards and "يحجز الطقم" in cards[0][0] and "/api/wa/take/967700000002/" in cards[0][1][0]["url"], cards[:1])
n_before = len(texts_to("967700000002"))
REPLY["q"] = [{"reply": "رد ما لازم يطلع", "intent": "question", "handoff": False}]
say("متى أجي؟", "967700000002")
check("17 while the team has him, the agent stays quiet", len(texts_to("967700000002")) == n_before)

# words that always mean a buyer, even when the model misses it; and no over-eager handover
cards.clear(); REPLY["q"] = [{"reply": "تمام.", "intent": "other", "handoff": False}]
say("حولت المبلغ على حسابكم الحين", "967700000003", wait=0.6)
check("18 «حولت» hands him over even if the model said no", cards and "967700000003" in cards[0][1][0]["url"], cards)
cards.clear(); REPLY["q"] = [{"reply": "سعر الجرام اليوم 60,000.", "intent": "price", "handoff": False}]
say("كم سعر الجرام؟ وعندكم خصم؟", "967700000004", wait=0.5)
check("19 a price question (even asking about a discount) is answered, not handed over", not cards and texts_to("967700000004"), cards)

# the model is down: plain safe answers
REPLY["q"] = ["ERROR"]
say("بكم الجرام اليوم؟", "967700000005")
t = texts_to("967700000005")
check("20 model down: the price comes from the shop's own record", t and "60,000" in t[0] and "58,000" in t[0], t)
c_ai["enabled"] = False; k.store.set_setting("ai", c_ai)
say("السلام عليكم، وين محلكم؟", "967700000006")
t = texts_to("967700000006")
check("21 AI switched off: still a polite, correct answer", t and "جرعان" in t[0], t)
c_ai["enabled"] = True; k.store.set_setting("ai", c_ai)

# voice notes, photos, captions, reactions
n_ask = len(ASKED)
say("", "967700000007", kind="audio", extra={"audio": {"id": "A1"}})
t = texts_to("967700000007")
check("22 a voice note: asked to write, without paying the model", t and "اكتب" in t[0] and len(ASKED) == n_ask, t)
notes.clear()
say("", "967700000008", kind="image", extra={"image": {"id": "I1"}})
check("23 a photo: asked to write, and the team is told to look at it on the phone", texts_to("967700000008") and any("أرسل صورة" in x for x in notes), notes)
REPLY["q"] = [{"reply": "هذا النوع عندنا منه تشكيلة في الموقع.", "intent": "browse", "handoff": False}]
say("", "967700000009", kind="image", extra={"image": {"id": "I2", "caption": "عندكم مثل هذا العقد؟"}})
check("24 a photo with words: the words are read like a message", "عندكم مثل هذا العقد" in ASKED[-1][1]["content"])
before = len(GOT)
wa._on_message({"from": "967700000009", "id": "wamid.r1", "type": "reaction", "reaction": {"emoji": "👍"}}, "علي"); time.sleep(0.2)
check("25 a thumbs-up reaction costs nothing and gets nothing", len(GOT) == before)

# chit-chat: once to the site, then silence
REPLY["q"] = [{"reply": "x", "intent": "chitchat", "handoff": False}, {"reply": "y", "intent": "chitchat", "handoff": False}]
say("وش رأيك في الكورة اليوم؟", "967700000010"); say("طيب والطقس؟", "967700000010")
t = texts_to("967700000010")
check("26 chit-chat is sent once to the site's advisor, then no more paid messages on it", len(t) == 1 and "almshrqigold.com" in t[0], t)

# the daily limit: 3 a day, then the team sees it free
LIM = wa.reply_limit()                       # 3, or 4 / 5 later in the month while spending is comfortable
for i in range(LIM + 2):
    REPLY["q"] = [{"reply": "جواب %d" % i, "intent": "question", "handoff": False}]
    say("سؤال رقم %d عن الذهب" % i, "967700000011")
t = texts_to("967700000011")
check("27 a normal customer gets today's limit of answers (%d), no more" % LIM, len(t) == LIM and LIM in (3, 4, 5), len(t))
check("28 the last answer carries the site link again", "almshrqigold.com" in t[-1] and all("almshrqigold.com" not in x for x in t[1:-1]), t)
check("29 after that the team sees his messages on Telegram (free)", any("وصل حد الردود" in x for x in notes))

# an ad customer: free and unlimited inside Meta's window
for i in range(5):
    say("سؤال من الإعلان %d" % i, "967700000012", ref={"source_id": "AD9", "headline": "أطقم الأعراس", "source_type": "ad"})
check("30 a customer from an ad gets every answer (free window)", len(texts_to("967700000012")) == 5)
free = k.store.q("SELECT cost, cat FROM wa_messages WHERE wa='+967700000012' AND dir='out'")
check("31 ... all counted free", free and all(r["cost"] == 0 and r["cat"] == "free" for r in free))

# the month's pace: widening and tightening
real_date = whatsapp.datetime.date


class D(real_date):
    day_ = 5

    @classmethod
    def today(cls):
        t = real_date.today()
        return real_date(t.year, t.month, D.day_)


whatsapp.datetime.date = D
k.store.db.execute("DELETE FROM wa_messages WHERE cost>0"); k.store.db.commit()
lv = []
for d in (5, 12, 25):
    D.day_ = d
    lv.append(wa.reply_limit())
check("32 spending comfortable: 3 replies, 4 from day 10, 5 from day 20", lv == [3, 4, 5], lv)
D.day_ = 5
wa._log("p1", "+967700000099", "out", "text", "x", "sent", "agent", 80 * 0.35, "svc")     # 35% by day 5 (pace 30%)
check("33 spending ahead of the pace: one reply fewer", wa.reply_limit() == 2, wa.reply_limit())
wa._log("p2", "+967700000099", "out", "text", "x", "sent", "agent", 80 * 0.10, "svc")     # 45%
check("34 far ahead: one reply a customer", wa.reply_limit() == 1)
check("35 the team is told when the level changes", any("صار الحد" in x for x in notes))
whatsapp.datetime.date = real_date
k.store.db.execute("DELETE FROM wa_messages WHERE id IN ('p1','p2')"); k.store.db.commit()

# after hours: the buyer is told the opening hour, the alarm does not ring all night
wa.open_now = lambda c=None, ts=None: False
cards.clear()
REPLY["q"] = [{"reply": "أبشر.", "intent": "buy_ready", "handoff": True, "why": "يبغى يدفع"}]
say("ابغى ادفع العربون الحين", "967700000013", wait=0.6)
t = texts_to("967700000013")
check("36 after hours the buyer hears the team answers at 9 in the morning", t and "9 الصبح" in t[-1], t)
al = wa._alarms().get("+967700000013") or {}
check("37 one card now, the next one waits for the opening", len(cards) == 1 and al.get("next", 0) > time.time() + 60 and "بعد الدوام" in cards[0][0], (len(cards), al))
hold = (k.store.setting("wa_hold") or {}).get("+967700000013", 0)
check("38 the agent stays quiet with him until after the opening", hold > wa.next_open() if hasattr(wa, "next_open") else False)
wa.open_now = lambda c=None, ts=None: True
import calendar
utc = lambda h, m=0: calendar.timegm((2026, 12, 17, h, m, 0))
o = [whatsapp.WhatsApp.open_now(wa, ts=utc(5, 30)), whatsapp.WhatsApp.open_now(wa, ts=utc(6, 5)), whatsapp.WhatsApp.open_now(wa, ts=utc(18, 59)),
     whatsapp.WhatsApp.open_now(wa, ts=utc(19, 1))]
nx = whatsapp.WhatsApp.next_open(wa, ts=utc(20, 0))
check("39 the hours are Aden time (UTC+3): 8:30 closed, 9:05 open, 21:59 open, 22:01 closed; after closing the next opening is 9 next morning",
      o == [False, True, True, False] and abs(nx - utc(6, 0) - 86400) < 1, (o, nx - utc(6, 0)))

# someone from the shop answered from the phone: the agent waits
say("مرحبا", "967700000014")
wa.webhook  # noqa
wa._log("echo1", "+967700000014", "out", "text", "هلا والله، تفضل", "sent", "staff")
n0 = len(texts_to("967700000014"))
say("كم الجرام؟", "967700000014")
check("40 after the shop answered from the phone, the agent stays out", len(texts_to("967700000014")) == n0)

# Meta's errors, through the real HTTP path
GOT.clear(); notes.clear()
MODE["next"] = [(429, {"error": {"code": 130429, "message": "rate"}}), (200, {"messages": [{"id": "wamid.ok"}]})]
r = wa.send_text("+967700000015", "تجربة")
check("41 Meta says «slow down» once: retried and sent", r.get("ok") and len([g for g in GOT if g[0] == "POST"]) == 2, (r, len(GOT)))
MODE["next"] = [(401, {"error": {"code": 190, "message": "Session has expired"}}), (401, {"error": {"code": 190, "message": "expired"}})]
r = wa.send_text("+967700000015", "تجربة")
MODE["next"] = [(401, {"error": {"code": 190, "message": "expired"}})]
wa.send_text("+967700000015", "تجربة 2")
check("42 an expired key: not sent, the owner told once (in plain words)", not r.get("ok") and sum("انتهى" in x for x in notes) == 1, notes)
MODE["next"] = [(400, {"error": {"code": 131047, "message": "re-engagement"}})]
r = wa.send_text("+967700000015", "تجربة 3")
check("43 an ordinary refusal (24h window) does not alarm the owner", not r.get("ok") and sum("الواتساب:" in x for x in notes) == 1)
fails = k.store.one("SELECT COUNT(*) n FROM wa_messages WHERE status LIKE 'failed%'")["n"]
check("44 failures are recorded", fails >= 2, fails)
check("45 the key goes in the header, never in the address", all("EAAtok" not in g[1] for g in GOT) and
      any((g[2].get("Authorization") or "") == "Bearer EAAtok" for g in GOT))

# a failed answer does not spend his daily turn
MODE["next"] = [(500, {"error": {"code": 1, "message": "x"}}), (500, {"error": {"code": 1, "message": "x"}})]
REPLY["q"] = [{"reply": "جواب", "intent": "question", "handoff": False}]
say("سؤال", "967700000016", wait=7)
check("46 Meta refused the answer: his turn is given back", len(wa._turns("+967700000016")) == 0, wa._turns("+967700000016"))

# two batches while the first answer is still being written: the second is answered right after
slow = {"n": 0}
orig = ag._call_any


def slow_call(cfg, msgs):
    slow["n"] += 1
    time.sleep(1.2)
    return orig(cfg, msgs)


ag._call_any = slow_call
REPLY["q"] = [{"reply": "الأول", "intent": "question", "handoff": False}, {"reply": "الثاني", "intent": "question", "handoff": False}]
say("سؤال أول", "967700000017", wait=0.3)
say("وسؤال ثاني", "967700000017", wait=7)
ag._call_any = orig
t = texts_to("967700000017")
check("47 a message that came while he was being answered is answered right after (not lost)", len(t) == 2 and "الثاني" in t[1], t)

# a restart before the answer: the guard answers him
wa.save({"organic_wait_s": 300})
say("سؤال قبل ما السيرفر يطفي", "967700000018", wait=0.1)
check("48 waiting answers are remembered on disk", (wa._flow().get("+967700000018") or {}).get("pend_at", 0) > 0)
with wa.lock:                                   # the server went down: the timer is gone
    p = wa.pend.pop("+967700000018"); p["timer"].cancel()
f = dict(k.store.setting("wa_flow")); f["+967700000018"]["pend_at"] -= 600; f["+967700000018"]["pend_due"] -= 600; k.store.set_setting("wa_flow", f)
wa_new = whatsapp.WhatsApp(k.app); wa_new._notify = wa._notify; wa_new._card = wa._card; wa_new.open_now = wa.open_now
REPLY["q"] = [{"reply": "رجعنا، تفضل", "intent": "question", "handoff": False}]
wa_new.pending_tick(); time.sleep(0.4)
check("49 after the restart the guard answers him", texts_to("967700000018") and "رجعنا" in texts_to("967700000018")[-1], texts_to("967700000018"))
check("50 ... once only", (wa_new._flow().get("+967700000018") or {}).get("pend_at") == 0)
wa.save({"organic_wait_s": 0})

# the webhook's doors
raw = json.dumps({"entry": [{"changes": [{"field": "messages", "value": {"contacts": [{"profile": {"name": "سالم"}}],
                                                                        "messages": [{"from": "967700000019", "id": "wamid.hookA", "type": "text", "text": {"body": "هلا"}}]}}]}]}).encode()
sig = "sha256=" + hmac.new(b"sec", raw, hashlib.sha256).hexdigest()
check("51 Meta's signed call is accepted", wa.webhook(raw, sig) == 200)
check("52 a call with a wrong signature is refused", wa.webhook(raw, "sha256=" + "0" * 64) == 401)
check("53 the partner's door is shut while the link is direct with Meta", wa.webhook(raw, "", wa.cfg()["hook_key"]) == 401)
time.sleep(0.3)
check("54 the same message delivered twice is answered once", wa.webhook(raw, sig) == 200 and
      k.store.one("SELECT COUNT(*) n FROM wa_messages WHERE id='wamid.hookA'")["n"] == 1)
check("55 the time of Meta's last call is kept for the link check", float(k.store.setting("wa_last_hook", 0)) > time.time() - 60)

# the 360dialog door
r_ = wa.save({"provider": "360dialog", "token": "D360KEY"})
key = wa.cfg()["hook_key"]
raw2 = raw.replace(b"wamid.hookA", b"wamid.hookB")
check("56 360dialog: the secret address is accepted, a wrong one refused, a bare one refused",
      wa.webhook(raw2, "", key) == 200 and wa.webhook(raw2, "", "f" * 32) == 401 and wa.webhook(raw2, "") == 401)
GOT.clear()
wa.send_text("+967700000020", "عبر الشريك")
g = [x for x in GOT if x[0] == "POST"][-1]
check("57 360dialog: sent to the partner with its key header and Meta's body", g[1] == "/d360/messages" and g[2].get("D360-Api-Key", g[2].get("D360-API-KEY")) == "D360KEY"
      and g[3]["to"] == "967700000020", g[:3])
MODE["hook"] = ""
rows = wa.check_link()
check("58 360dialog link check: the key works and our address is set at the partner by itself",
      all(ok for ok, t in rows if "مفتاح" in t or "توصل" in t) and any(x[0] == "POST" and x[1] == "/d360/v1/configs/webhook" and
                                                                     x[3]["url"].endswith("/api/wa/webhook/" + key) for x in GOT), rows)
wa.save({"provider": "meta", "token": "EAAtok"})

# the Meta link check
rows = wa.check_link()
txt = "\n".join(("✅ " if ok else "❌ ") + t for ok, t in rows)
check("59 Meta link check: number, name, quality, subscription, secret, invoice template", all(s in txt for s in
      ("✅ الرقم", "اسم العرض معتمد", "جودة الرقم: ممتازة", "✅ التطبيق مشترك", "✅ App secret", "قالب الفاتورة «invoice_ar»: معتمد")), txt)
MODE["next"] = [(400, {"error": {"code": 100, "message": "Unsupported get request"}})]
rows = wa.check_link()
check("60 a wrong phone number ID is said plainly and the check stops", not rows[-1][0] and "رفضت" in rows[-1][1], rows[-1])

# the Telegram button
t, codes = k.press("c:wa")
check("61 Telegram «💬 الواتساب» shows the month's budget and the link check button", "ميزانية الشهر" in t and "c:wachk" in codes, (t, codes))
t, codes = k.press("c:wachk")
check("62 «🔎 افحص الربط» answers step by step", "الربط" in t and "✅" in t, t[:200])

# the admin form keeps the design (no checkbox switching it to «triage» any more)
k.admin("/api/admin/settings", {"whatsapp": {"phone_number_id": "PN1", "provider": "meta", "blocked": "0779999999", "enabled": True}})
check("63 saving from the admin keeps hybrid + the agreed numbers, and the blocked list",
      wa.cfg()["mode"] == "hybrid" and wa.cfg()["reply_max"] == 3 and wa.blocked("+967779999999"))
v = k.admin("/api/admin/settings")["whatsapp"]
check("64 the admin never sees the key or the secret in full", "EAAtok" not in json.dumps(v) and v["token"].endswith("Atok"))
js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site/js/admin.js"), encoding="utf-8").read()
check("65 the admin form no longer has the old «sales/triage» switch, and has the link check", "waSales" not in js and "/api/admin/wa_check" in js)

# invoices still go after a sale
GOT.clear()
wa.queue_invoice("770000021", "علي", "N-77", 1250000, "https://almshrqigold.com/C/D1")
wa.flush_invoices()
g = [x for x in GOT if x[0] == "POST" and x[3].get("type") == "template"]
check("66 the invoice template goes to the number with the country code", g and g[0][3]["to"] == "967770000021" and
      g[0][3]["template"]["name"] == "invoice_ar", g[:1])
# the rehearsal button: tough customers through the model, nothing sent to anyone
GOT.clear()
want = [w for _, w in whatsapp.WhatsApp.REHEARSAL]
REPLY["q"] = [{"reply": "حياك الله، أبشر.", "intent": "question", "handoff": bool(w)} for w in want]
REPLY["q"][1] = {"reply": "عايز تشوف العقد؟ شوف هنا https://almshrqigold.com/p/D000001", "intent": "browse", "handoff": False}
REPLY["q"][7] = {"reply": "أختك تستاهل، حياك.", "intent": "browse", "handoff": False}
REPLY["q"][2] = {"reply": "تمام.", "intent": "question", "handoff": False}         # missed a buyer… but «احجز» catches it
REPLY["q"][4] = {"reply": "حياك.", "intent": "sell_gold", "handoff": True}         # over-eager
rep = wa.rehearse()
check("67 the rehearsal sends nothing on WhatsApp", not [g for g in GOT if g[0] == "POST"])
check("68 it flags a non-Yemeni word, a piece link, a female relative and an over-eager handover",
      "لهجة غير يمنية" in rep and "رابط قطعة" in rep and "ذكر قريبة الزبون" in rep and "حوّل للفريق وهو مو مشتري" in rep, rep[:600])
check("69 it counts the sound ones", "11 من 14 سليمة" in rep, rep[:120])
check("70 its practice talks don't stay in the chat records", not k.store.q("SELECT 1 FROM chat_logs WHERE session LIKE 'wa000999%'"))
t, codes = k.press("c:wa")
check("71 Telegram has «🧪 جرّب الوكيل» next to the link check", "c:wareh" in codes, codes)
done()
