"""The mind (brain.py + its hook in the agent): understands the customer first, fails open, shared by site and WhatsApp."""
import json, os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, brain
from agent import SalesAgent
from taste import seed_demo_traits

res = []
def check(name, ok, info=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else ("| " + str(info)[:300]))

MIND = {"persona": "مازح ومستعجل", "asked": "يبغى سلسلة خفيفة بدون شراشيب", "wants": "هدية",
        "must": ["بدون شراشيب", "خفيفة"], "plan": "يجاوب طلبه ويعرض سلسلة خفيفة", "tool": "search_pieces kind=سلسلة", "tone": "خفيفة ومرحة"}
check("1 parse a clean JSON", brain.parse(json.dumps(MIND, ensure_ascii=False))["must"] == ["بدون شراشيب", "خفيفة"])
check("2 parse tolerates text around the JSON", brain.parse("هذا: " + json.dumps(MIND, ensure_ascii=False) + " تم")["asked"])
check("3 bad JSON -> None", brain.parse("لا شيء") is None and brain.parse("{oops") is None)
note = brain.render(brain.parse(json.dumps(MIND, ensure_ascii=False)))
check("4 the note carries the request, the limits and the plan", "بدون شراشيب" in note and "الخطة" in note and "النبرة" in note, note)
out = brain.run(lambda m: (json.dumps(MIND, ensure_ascii=False), {"prompt_tokens": 300, "completion_tokens": 80}), "أبغى سلسلة خفيفة")
check("5 the graph (langgraph or the fallback runner) returns note, mind and usage",
      out["note"] and out["mind"]["asked"] and out["usage"]["prompt_tokens"] == 300, out)
def boom(m): raise RuntimeError("down")
out = brain.run(boom, "x")
check("6 a model error fails open", out["note"] == "" and out["mind"] is None)

d = tempfile.mkdtemp()
s = core.Store("demo", d)
s.set_setting("storefront", {"only": False})
seed_demo_traits(s)
s.set_setting("ai", {"enabled": True, "api_key": "test-key"})
ag = SalesAgent(s, threading.RLock())
seen = []
def fake(cfg, msgs):
    seen.append((bool(cfg.get("no_tools")), msgs))
    if cfg.get("no_tools"):
        return {"choices": [{"message": {"content": json.dumps(MIND, ensure_ascii=False)}}], "usage": {"prompt_tokens": 300, "completion_tokens": 80}}
    return {"choices": [{"message": {"content": "أبشر، أعطيك الخفيفة."}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1000, "completion_tokens": 30}}
ag._call = fake
out = ag.chat("b1", "أبغى سلسلة خفيفة بدون شراشيب", visitor="vb1")
mind_calls = [m for nt, m in seen if nt]
main_calls = [m for nt, m in seen if not nt]
check("7 one short mind call and one composer call", len(mind_calls) == 1 and len(main_calls) == 1, [len(x) for x in (mind_calls, main_calls)])
check("8 the composer reads the mind's note right before the customer's message",
      main_calls and "فهم الزبون" in main_calls[0][-2]["content"] and main_calls[0][-1]["role"] == "user", main_calls and [m["role"] for m in main_calls[0]])
check("9 the mind call has no tools and is small", mind_calls and all(len(str(m)) < 4000 for m in mind_calls[0]))
st = ag._ctx("b1")["state"]
check("10 the understanding is remembered for the next turn", st.get("mind", {}).get("persona") == "مازح ومستعجل", st.get("mind"))
check("11 the reply still passes the usual checks and comes out", out["text"].strip() and not out.get("error"), out)
def dead(cfg, msgs):
    if cfg.get("no_tools"): raise RuntimeError("down")
    return fake(cfg, msgs)
ag._call = dead
out = ag.chat("b2", "أبغى عقد", visitor="vb2")
check("12 the mind down -> the agent still answers", out["text"].strip() and not out.get("error"), out)
print("%d/%d passed" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
