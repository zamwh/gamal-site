"""Keeping conversations on gold: WhatsApp chit-chat goes to the site once, a convinced buyer goes to the shop's team,
the site lets the customer talk freely about gold. Scripted stand-ins, no real model."""
import hashlib, hmac, json, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, whatsapp, brain
from agent import SalesAgent
from taste import seed_demo_traits

res = []
def check(name, ok, info=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info)[:300])

# ---- the mind reads interest and readiness
m = brain.parse(json.dumps({"persona": "هادئ", "asked": "x", "plan": "y", "interest": "chitchat", "ready": "false"}, ensure_ascii=False))
check("1 interest and ready are parsed", m["interest"] == "chitchat" and m["ready"] is False, m)
m = brain.parse(json.dumps({"asked": "x", "plan": "y", "interest": "weird", "ready": True}, ensure_ascii=False))
check("2 an unknown interest becomes empty; ready true is kept", m["interest"] == "" and m["ready"] is True, m)
check("3 a ready buyer makes the mind ask for the hand-off", "handoff_to_owner" in brain.render(m))

# ---- WhatsApp
d = tempfile.mkdtemp()
s = core.Store("demo", d)
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s
s.set_setting("public_url", "https://shop.example")
notes = []
class Bot:
    def notify(self, t): notes.append(t)
app.bot = Bot()
NEXT = {}
asked = []
class Agent:
    def chat(self, session, message, visitor=None, picks=None):
        asked.append(message)
        return dict(NEXT)
app.agent = Agent()
sent = []
class Resp:
    def __init__(self, b): self.b = b
    def read(self): return self.b
def fake_open(req, timeout=30):
    sent.append(json.loads(req.data.decode()))
    return Resp(json.dumps({"messages": [{"id": "wamid.%d" % len(sent)}]}).encode())
whatsapp.urllib.request.urlopen = fake_open
wa = whatsapp.WhatsApp(app); app.wa = wa
wa.save({"phone_number_id": "111", "token": "EAAtoken1234", "app_secret": "sec", "enabled": True, "mode": "sales"})   # the sales agent's own path
wa.open_now = lambda c=None, ts=None: True      # (the shop's hours are tested in wa_concierge_test)
def post(frm, text, mid):
    body = {"entry": [{"changes": [{"field": "messages", "value": {"contacts": [{"profile": {"name": "أبو محمد"}}],
            "messages": [{"from": frm, "id": mid, "type": "text", "text": {"body": text}}]}}]}]}
    raw = json.dumps(body, ensure_ascii=False).encode()
    wa.webhook(raw, "sha256=" + hmac.new(b"sec", raw, hashlib.sha256).hexdigest())
def wait(n, t=3):
    t0 = time.time()
    while len(sent) < n and time.time() - t0 < t: time.sleep(0.02)
    time.sleep(0.15)
def texts(): return [x.get("text", {}).get("body", "") for x in sent if x.get("type") == "text"]

NEXT.update({"text": "ههه الله يسعدك، الجو حار فعلاً.", "pieces": [], "interest": "chitchat", "ready": False})
post("967711000001", "وش رايك بالمباراة أمس؟", "m1"); wait(1)
t1 = texts()
check("4 chit-chat on WhatsApp: one message that points to the site, not the agent's own chat",
      len(t1) == 1 and "https://shop.example" in t1[0] and "تستكشف" in t1[0] and "الجو حار" not in t1[0] and "جمال المشرقي للذهب والمجوهرات" in t1[0], t1)
post("967711000001", "والله مباراة حلوة", "m2"); time.sleep(0.4)
check("5 more chit-chat: silence (no more paid messages)", len(texts()) == 1, texts())
NEXT.update({"text": "عندنا أطقم حلوة، وش الميزانية؟", "pieces": [], "interest": "browse", "ready": False})
post("967711000001", "أبغى طقم", "m3"); wait(2)
check("6 back to gold: the agent answers again", len(texts()) == 2 and "أطقم" in texts()[-1], texts())
NEXT.update({"text": "هلا والله", "pieces": [], "interest": "abuse", "ready": False})
post("967711000002", "انت غبي", "m4"); wait(3)
check("7 abuse: a short polite line, no argument", any("نعتذر" in x for x in texts()), texts())
before = len(sent)
NEXT.update({"text": "ممتاز، اخترت الطقم.\nاضغط الزر تحت للتواصل.", "pieces": [], "interest": "buy", "ready": True})
post("967711000003", "خلاص ابغى هذا الطقم، متى اجي؟", "m5"); wait(before + 1)
last = texts()[-1]
check("8 a convinced buyer: told the shop's team continues with him, and no «button below» on WhatsApp",
      "فريق المبيعات" in last and "الزر" not in last, last)
check("9 the owner gets the serious-buyer alarm with the button that opens his chat", any("زبون جاد" in n and "/api/wa/take/967711000003/" in n for n in notes), notes)
n_asked, n_sent = len(asked), len(sent)
post("967711000003", "طيب انتظرك", "m6"); time.sleep(0.5)
check("10 after the hand-off the agent stays quiet with him", len(sent) == n_sent and len(asked) == n_asked, (len(sent), n_sent))

# ---- the site: free talk about gold, nothing is closed on him
s2 = core.Store("demo", tempfile.mkdtemp()); s2.set_setting("storefront", {"only": False}); seed_demo_traits(s2)
s2.set_setting("ai", {"enabled": True, "api_key": "test-key"})
ag = SalesAgent(s2, threading.RLock())
MIND = {"persona": "فضولي", "asked": "يسأل عن الادخار", "plan": "يشرح", "interest": "gold", "ready": False}
def fake(cfg, msgs):
    if cfg.get("no_tools"):
        return {"choices": [{"message": {"content": json.dumps(MIND, ensure_ascii=False)}}], "usage": {"prompt_tokens": 200, "completion_tokens": 50}}
    return {"choices": [{"message": {"content": "الجنيه والسبيكة من أسهل طرق الادخار بالذهب."}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 900, "completion_tokens": 30}}
ag._call = fake
outs = [ag.chat("site1", q, visitor="vs1") for q in ("وش الادخار بالذهب؟", "وايش الفرق بين الجنيه والسبيكة؟", "وكم المصنعية؟", "طيب وش العيار الأفضل؟", "والعناية بالذهب؟", "وفي الصيف؟")]
check("11 the site keeps talking about gold after six messages (nothing closed)", all(o["text"].strip() for o in outs) and sum(1 for o in outs if o.get("interest") == "gold") >= 4, [(o.get("interest"), bool(o.get("canned"))) for o in outs])
MIND.update({"interest": "buy", "ready": True})
o = ag.chat("site2", "خلاص ابغى هذي", visitor="vs2")
check("12 the result carries the interest and ready flags for the channel", o.get("interest") == "buy" and o.get("ready") is True, o)
print("%d/%d passed" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
