"""After the technician stops and asks, the owner's plain reply goes back to it (with what it said), not to the shop assistant."""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from feat_kit import kit, check, done
import tech
k = kit()
k.store.set_setting("telegram", {"token": "T", "enabled": True, "staff": {"111": "صاحب المحل"}, "link_code": "123456"})
calls = []
def fake_run(app, req, card, words=""):
    calls.append(req)
    time.sleep(0.2)
    card("🧰 ما نفّذت، والسبب:\nأحتاج إذنك أصلح تكرار العين خارج القسمين.\n\nما غيّرت شي.")
tech.run_feature = fake_run
k.bot.tech_wait[111] = {"ts": time.time(), "history": [{"role": "user", "content": "صغّر البطاقات"}], "request": "صغّر البطاقات في القسمين"}
k.press("c:tkgo"); time.sleep(0.6)
msgs = [x.get("text", "") for m, x in k.sent if m == "sendMessage"]
check("1 the stop message tells the owner he can reply", any("تقدر ترد هنا" in t for t in msgs), msgs[-1:])
k.say("مسموح، اصلح التكرار وكمّل"); time.sleep(0.6)
check("2 the reply went back to the technician with its previous words and the owner's answer",
      len(calls) == 2 and "صغّر البطاقات في القسمين" in calls[1] and "أحتاج إذنك" in calls[1] and "مسموح، اصلح التكرار" in calls[1], calls[-1:])
k.press("c:tke"); before = len(calls)
k.say("كم مبيعات اليوم؟"); time.sleep(0.4)
check("3 after «خلصت مع الفني», messages go back to the normal assistant", len(calls) == before)
# a menu button under the chat ends the follow-up too
k.bot.tech_wait[111] = {"ts": time.time(), "mode": "after", "request": "x", "last": "🧰 y", "busy": False}
k.say("📊 التقارير"); time.sleep(0.3)
check("4 a menu button is not sent to the technician", 111 not in k.bot.tech_wait and len(calls) == before)
# while it is still working, a reply waits
k.bot.tech_wait[111] = {"ts": time.time(), "mode": "after", "request": "x", "last": "", "busy": True}
t = k.say("كمّل")
check("5 while it works, the owner is told to wait", "لسا يشتغل" in t and len(calls) == before, t)
done()
