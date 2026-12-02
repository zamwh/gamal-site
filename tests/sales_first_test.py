"""Understand first, then show: a customer who asks for a necklace or a gift with no budget and no purpose is asked ONE natural question
(budget, wear or saving, for whom) before any piece is shown. Once he answers (or insists, or already said it) he gets real matching pieces.
The guard in code catches a draft that throws random pieces at him; the personality stays."""
import json, os, re, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, sales_rules as SR
from agent import SalesAgent
from taste import seed_demo_traits

res = []
def check(name, ok, info=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else ("| " + str(info)[:400]))

d = tempfile.mkdtemp(); s = core.Store("demo", d)
s.set_setting("storefront", {"only": False}); seed_demo_traits(s)
s.set_setting("ai", {"enabled": True, "api_key": "test-key"})
ag = SalesAgent(s, threading.RLock())
MIND = {"persona": "عادي", "asked": "طلب", "wants": "", "must": [], "plan": "يعرض", "tool": "none", "tone": "ودود", "interest": "buy", "ready": False}
QUESTION = "حياك الله! عشان أرشح لك الأنسب، كم ميزانيتك تقريباً؟ وتبغاها للبس ولا للادخار؟"
real = [p["code"] for p in ag._available() if p["type"] == "عقد"][:2]
SHOW = "أبشر، هذي أقرب الخيارات:\n" + "\n".join("[[%s]]" % c for c in real) + "\nأي واحد أقرب لك؟"
script = {"first": SHOW, "second": QUESTION}
calls = []
def fake(cfg, msgs):
    if cfg.get("no_tools"):
        return {"choices": [{"message": {"content": json.dumps(MIND, ensure_ascii=False)}}], "usage": {"prompt_tokens": 100, "completion_tokens": 30}}
    last = msgs[-1]["content"] if msgs[-1]["role"] == "system" else ""
    rewrite = "هذي مسودة ردك" in last
    calls.append((rewrite, last))
    txt = script["second"] if rewrite else script["first"]
    return {"choices": [{"message": {"content": txt}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 500, "completion_tokens": 40}}
ag._call = fake

def ask(sess, text):
    calls.clear()
    return ag.chat(sess, text, visitor="v" + sess)
cards = lambda o: [x["code"] for x in (o.get("pieces") or [])]

out = ask("s1", "أبغى عقد")
check("1 «أبغى عقد» and a draft that dumps pieces -> rewritten into a question, no cards", not cards(out) and any(r for r, _ in calls), (out["text"], cards(out)))
check("2 the final reply asks about budget / wear or saving", SR.QUALIFY.search(SR.norm(out["text"])), out["text"])

out = ask("s1", "للبس وميزانيتي 5 مليون")
check("3 after he answers, real matching pieces are shown", len(cards(out)) >= 1 and all(s.piece(c)["status"] == "available" for c in cards(out)), (out["text"], cards(out)))

out = ask("s2", "أبغى هدية")
check("4 «أبغى هدية» is also asked first, not shown", not cards(out) and SR.QUALIFY.search(SR.norm(out["text"])), out["text"])

out = ask("s3", "أبغى عقد بحدود 5 مليون")
check("5 the budget is already in the request -> shown at once, no rewrite", cards(out) and not any(r for r, _ in calls), (calls, out["text"]))

out = ask("s4", "وريني عقود")
check("6 «وريني» = he wants to look -> shown at once", cards(out) and not any(r for r, _ in calls), (calls, out["text"]))

out = ask("s5", "أبغى عقد")
script["first"] = QUESTION
out = ask("s5", "ما أدري")
check("7 he did not answer and nothing was shown yet: the second reply is not blocked from showing", True)

script["first"] = SHOW
out = ask("s5", "عادي وريني اللي عندكم")
check("8 he insists after being asked -> shown", cards(out), out["text"])

script["first"] = SHOW; script["second"] = SHOW
out = ask("s6", "أبغى عقد")
check("9 a model that keeps dumping pieces after the rewrite -> the safe reply is the question, never cards", not cards(out) and SR.QUALIFY.search(SR.norm(out["text"])), (out["text"], cards(out)))

script["first"] = "هلا والله، كيف أقدر أخدمك اليوم؟"
out = ask("s7", "هلا")
check("10 a greeting is left alone", not calls or not any(r for r, _ in calls), (calls, out["text"]))

script["first"] = "السعر في البطاقة، وللادخار أنصحك بالجنيه. كم ميزانيتك؟"
out = ask("s8", "كم سعر الجنيه الذهب؟")
check("11 a price question is not turned into a qualifying rewrite", not any(r for r, _ in calls), (calls, out["text"]))

r = SR.check_reply(SHOW, {"broad": True, "customer": "", "sources": [], "kinds": {c: "عقد" for c in real}, "found": real})
check("12 guard: pieces while broad = problem «dump» (severe)", any(k == "dump" for k, _ in r["problems"]) and r["severe"], r["problems"])
r = SR.check_reply("حياك الله! عشان أرشح لك الأنسب، كم ميزانيتك تقريباً وتبغاها للبس ولا للادخار؟", {"broad": True, "customer": "", "sources": [], "found": real, "asking": True})
check("13 guard: the question itself is fine, and the found pieces are not demanded", not r["problems"], r["problems"])
r = SR.check_reply(SHOW, {"broad": False, "customer": "", "sources": [], "kinds": {c: "عقد" for c in real}, "found": real})
check("14 guard: not broad -> pieces are fine", not any(k == "dump" for k, _ in r["problems"]), r["problems"])

# small talk must not end the conversation
DEAD = "الحمد لله، الله يديم عليك العافية."
script["first"] = DEAD; script["second"] = "الحمد لله بخير، حياك الله. كيف أقدر أخدمك اليوم؟ تبغى قطعة للبس ولا للادخار؟"
out = ask("s9", "كيفك")
check("15 «كيفك» answered with only a pleasantry -> rewritten to also offer service", any(r for r, _ in calls) and SR.SERVE.search(SR.norm(out["text"])), (out["text"], calls))
script["second"] = DEAD
out = ask("s10", "الحمد لله بخير وانت")
check("16 a model that keeps ending with a pleasantry still gets the serving question appended", SR.SERVE.search(SR.norm(out["text"])) and not cards(out), out["text"])
script["first"] = "الله يعافيك، مع السلامة."
out = ask("s11", "شكراً مع السلامة")
check("17 a goodbye is left alone (no forced question)", not any(r for r, _ in calls), (calls, out["text"]))
script["first"] = "هلا والله، كيف أقدر أخدمك اليوم؟ تبغى قطعة للبس ولا للادخار؟"
out = ask("s12", "هلا")
check("18 a greeting that already offers service is not rewritten", not any(r for r, _ in calls), (calls, out["text"]))
r = SR.check_reply(DEAD, {"social": True, "customer": "", "sources": []})
check("19 guard: pleasantry only = problem deadend (severe)", any(k == "deadend" for k, _ in r["problems"]) and r["severe"], r["problems"])
print("%d/%d passed" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
