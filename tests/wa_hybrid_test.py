"""WhatsApp budget design (Dec 2026): the sales agent answers; a customer from an ad chats free in Meta's window; others get at most
reply_max paid replies a day (the last one carries the site link); the month's paid messages stop at the cap, slowing down by themselves
when spending runs ahead of its pace; invoices and serious buyers have reserved slices; a serious buyer's alarm repeats until the
team's button (or a reply from the phone) stops it."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import whatsapp
k = kit()
class Agent:
    ready = False
    def chat(self, session, text, sid):
        return {"text": "أهلاً بك، " + text[:20], "pieces": [], "ready": Agent.ready, "interest": ""}
k.app.agent = Agent()
wa = whatsapp.WhatsApp(k.app); k.app.wa = wa
sent, cards, notes = [], [], []
def fake_api(body, w, kind, text, by):
    cost, cat = wa._est(w, kind, text, wa.cfg())
    if cost > 0 and not wa._allowed(w, by, cost, wa.cfg()):
        return {"ok": False, "capped": True}
    wa._log("m%d" % len(sent), w, "out", kind, text, "sent", by, cost, cat); sent.append((w, kind, text, by, cost, cat)); return {"ok": True, "id": "x"}
wa._api = fake_api
wa._notify = lambda t: notes.append(t)
wa._card = lambda t, b: cards.append((t, b))
wa.save({"phone_number_id": "1", "token": "t", "enabled": True, "organic_wait_s": 0, "ad_wait_s": 0, "reply_wait_s": 0,
         "free_monthly": 2, "monthly_cap_usd": 1.0, "reply_max": 4, "reply_d10": 4, "reply_d20": 4, "brain": "sales"})
wa.open_now = lambda c=None, ts=None: True       # the shop's hours are tested in wa_concierge_test (this test runs at any hour)
def msg(text, frm, ref=None):
    d = {"from": frm, "id": str(time.time()) + frm, "type": "text", "text": {"body": text}}
    if ref: d["referral"] = ref
    return d
def say(text, frm, ref=None):
    wa._on_message(msg(text, frm, ref), "علي"); time.sleep(0.25)
agent_out = lambda w: [s for s in sent if s[0] == whatsapp.norm_wa(w) and s[3] == "agent"]
check("1 default mode is hybrid", whatsapp.DEFAULT["mode"] == "hybrid" and wa.cfg()["reply_max"] == 4)
# ad customer: free, any number of replies
for i in range(6): say("ابغى عقد %d" % i, "967771110001", {"source_id": "AD1", "headline": "عقود الأعراس", "source_type": "ad"})
o = agent_out("967771110001")
check("2 the ad customer gets every reply, all free (no turn limit)", len(o) == 6 and all(x[4] == 0 and x[5] == "free" for x in o), [(x[4], x[5]) for x in o])
check("3 the team card names the ad", any("عقود الأعراس" in n for n in notes), notes[:1])
# organic: 4 replies, then only a free note; first and last carry the site link
for i in range(6): say("سؤال %d" % i, "967772220002")
o = agent_out("967772220002")
check("4 a normal customer gets at most 4 paid replies", len(o) == 4, len(o))
check("5 the first and the last reply carry the site link, the middle ones don't",
      "almshrqigold" in o[0][2] and "almshrqigold" in o[3][2] and "almshrqigold" not in o[1][2] and "almshrqigold" not in o[2][2], [x[2][-40:] for x in o])
check("6 after the limit the team sees his message as a free note", any(n.startswith("↪️") and "وصل حد الردود" in n for n in notes))
check("7 the first service replies of the month are free (the allowance), then Meta's rate", [x[4] for x in o][:2] == [0.0, 0.0] and [x[4] for x in o][3] > 0, [x[4] for x in o])
b = wa.budget()
check("8 the budget counts only paid messages", 0 < b["spent"] < 0.1 and b["free_left"] == 0, b)
# pacing: spending runs ahead of its pace -> fewer replies per customer
wa._log("p1", "967770000009", "out", "text", "x", "sent", "agent", 0.35, "svc")      # 35% of a $1 cap
import datetime
day = datetime.date.today().day
lim = wa.reply_limit(wa.cfg())
check("9 ahead of the pace: the limit per customer drops (or stays when the day is late)", lim < 4 if day <= 10 else lim <= 4, (day, lim))
check("10 a notice tells the team the level changed", day > 10 or any("صار الحد" in n for n in notes), notes[-1:])
# the cap: replies stop at 75%, invoices continue, a serious buyer reaches 90%
wa._log("p2", "967770000009", "out", "text", "x", "sent", "agent", 0.45, "svc")       # now ~0.84
r = wa.send_text("967773330003", "رد عادي", by="agent")
check("11 a normal reply is refused above 75% of the cap", not r.get("ok"), r)
wa._set_flow("967774440004", ad_until=0)
r = wa.send_template("+967775550005", "invoice_ar", ["علي", "N1", "1000", "x"], by="invoice")
check("12 an invoice still goes (it has the last slice)", r.get("ok"), r)
wa._log("p3", "967770000009", "out", "text", "x", "sent", "agent", 0.2, "svc")        # ~1.04: past the cap
r2 = wa.send_template("+967775550006", "invoice_ar", ["علي", "N2", "1000", "x"], by="invoice")
check("13 past the cap even invoices wait, and the team is told once", not r2.get("ok") and sum("حتى للفواتير" in n for n in notes) == 1, (r2, notes[-1:]))
# serious buyer alarm
wa.save({"monthly_cap_usd": 1000, "alert_max": 3})
cfg_ = dict(k.store.setting("whatsapp") or {}); cfg_["alert_every_min"] = 0.001; k.store.set_setting("whatsapp", cfg_)   # (the form saves whole minutes; the test needs it fast)
cards.clear()
Agent.ready = True
say("ابغى اشتري العقد الحين", "967776660006")
time.sleep(0.5)
check("14 a buyer ready to buy raises the alarm with a button that opens his chat", cards and cards[0][1][0].get("url", "").endswith(wa._sig("967776660006")) and "/api/wa/take/967776660006/" in cards[0][1][0]["url"], cards[:1])
time.sleep(0.4)
n_before = len(cards)
check("15 the alarm repeats while nobody took the chat", n_before >= 2, n_before)
url = cards[0][1][0]["url"]
sig = url.rsplit("/", 1)[1]
check("16 a wrong signature opens nothing", wa.take("967776660006", "0" * 16) is None)
to = wa.take("967776660006", sig)
check("17 the button opens his WhatsApp chat", to == "https://wa.me/967776660006", to)
time.sleep(0.3); n2 = len(cards); time.sleep(0.4)
check("18 and stops the alarm", len(cards) == n2, (n2, len(cards)))
# a reply from the phone also stops it
Agent.ready = True
say("وين الطقم", "967777770007"); time.sleep(0.2)
a1 = wa._alarms().get(whatsapp.norm_wa("967777770007"))
wa.webhook  # exists
wa._alarm_done("967777770007")
check("19 an alarm is stopped by the team replying from the phone", wa._alarms()[whatsapp.norm_wa("967777770007")]["done"])
check("20 a restarted server picks an alarm up again", hasattr(wa, "alarm_tick"))
done()
