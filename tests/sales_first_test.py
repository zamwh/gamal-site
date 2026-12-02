"""Show first, ask later: a customer who asks for a necklace or a gift gets real pieces at once, never a budget / saving-reason / occasion
interview first. The personality stays; the guard in code catches a draft that interrogates."""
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
MIND = {"persona": "عادي", "asked": "طلب", "wants": "", "must": [], "plan": "يعرض", "tool": "search_pieces", "tone": "ودود", "interest": "buy", "ready": False}
INTERROGATE = "حياك الله! عشان أخدمك صح، كم ميزانيتك تقريباً؟ وللادخار ولا للزينة؟"
script = {"first": INTERROGATE, "second": None}
calls = []
def fake(cfg, msgs):
    if cfg.get("no_tools"):
        return {"choices": [{"message": {"content": json.dumps(MIND, ensure_ascii=False)}}], "usage": {"prompt_tokens": 100, "completion_tokens": 30}}
    last = msgs[-1]["content"] if msgs[-1]["role"] == "system" else ""
    rewrite = "هذي مسودة ردك" in last
    calls.append((rewrite, last))
    if rewrite:
        txt = script["second"]
        if txt is None:             # a good rewrite: shows the real codes the note listed
            codes = re.findall(r"\[\[([A-Za-z0-9]+)\]\]", last.split("القطع الحقيقية", 1)[-1])
            txt = "أبشر، هذي أقرب الخيارات لطلبك:\n" + "\n".join("[[%s]]" % c for c in codes[:2]) + "\nأي واحد أقرب لك؟"
        return {"choices": [{"message": {"content": txt}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 500, "completion_tokens": 40}}
    return {"choices": [{"message": {"content": script["first"]}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1000, "completion_tokens": 40}}
ag._call = fake

def ask(sess, text):
    calls.clear()
    return ag.chat(sess, text, visitor="v" + sess)
cards = lambda o: [x["code"] for x in (o.get("pieces") or [])]

out = ask("s1", "أبغى عقد")
check("1 «أبغى عقد» with an interviewing draft -> pieces are shown at once", len(cards(out)) >= 1, out)
check("2 the final reply has no budget or saving question", not SR.QUALIFY.search(SR.norm(out["text"])), out["text"])
check("3 the rewrite note carried real pieces from the stock", calls and calls[-1][0] and "القطع الحقيقية" in calls[-1][1] and re.search(r"\[\[[A-Za-z0-9]+\]\]", calls[-1][1].split("القطع الحقيقية")[-1]), calls and calls[-1][1][-300:])
shown = [x.upper() for x in cards(out)]
check("4 the shown codes are real, available pieces", shown and all(s.piece(c)["status"] == "available" for c in shown), shown)

out = ask("s2", "أبغى هدية")
check("5 «أبغى هدية» -> pieces at once as well", len(cards(out)) >= 1 and not SR.QUALIFY.search(SR.norm(out["text"])), out["text"])

script["first"] = "أبشر، شف هذي:\n[[%s]]\nتحب أوريك غيرها؟" % next(iter(shown))
out = ask("s3", "أبغى عقد")
check("6 a draft that already shows pieces and asks one light question is left alone", not any(r for r, _ in calls) and cards(out), (calls, out["text"]))

script["first"] = INTERROGATE; script["second"] = INTERROGATE
out = ask("s4", "أبغى عقد")
check("7 a model that keeps interviewing after the rewrite -> the safe reply shows pieces anyway", len(cards(out)) >= 1 and not SR.QUALIFY.search(SR.norm(out["text"])), out["text"])

script["second"] = None
script["first"] = "حياك الله، كم ميزانيتك تقريباً؟"
real = ag._safe_pieces
ag._safe_pieces = lambda c, st, prof: []
out = ask("s5", "أبغى عقد")
check("8 nothing in stock to show -> a question is allowed, no invented pieces", not cards(out) and not any(r for r, _ in calls) and "ميزانيتك" in out["text"], (calls, out["text"]))
ag._safe_pieces = real

script["first"] = "هلا والله، كيف أقدر أخدمك اليوم؟"
out = ask("s6", "هلا")
check("9 a greeting is not treated as a request for pieces", not calls and "هلا" in out["text"], (calls, out["text"]))

script["first"] = "السعر في البطاقة، وللادخار أنصحك بالجنيه. كم ميزانيتك؟"
out = ask("s7", "كم سعر الجنيه الذهب؟")
check("10 a price question is not rewritten into a piece list", not any(r for r, _ in calls) or not cards(out), (calls, out["text"]))

for w, ok in (("ايش ميزانيتك؟", True), ("كم تبغى تصرف؟", True), ("للادخار ولا للزينة؟", True), ("لمن الهدية؟", True), ("وش المناسبة؟", True),
              ("تبغاها لامعة ولا مطفية؟", False), ("أي واحد أقرب لك؟", False)):
    r = SR.check_reply(w, {"wants": True, "customer": "", "sources": []})
    check("11 question «%s» %s" % (w, "is held back" if ok else "is fine"), any(k == "interrogate" for k, _ in r["problems"]) == ok, r["problems"])
print("%d/%d passed" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
