"""The agent's «mind»: a small LangGraph that understands the customer before the reply is written.

Two LLM roles, two jobs each (fewer calls = fewer tokens):
  1. mind     (this file, one short call): the customer (personality, mood) + what he really asked and wants
              + the plan for this reply (what to do, which tool, what tone).
  2. composer (agent.py, the existing tool loop): prepares the tools and writes the reply with the seller's character.
The rule checks (sales_rules.check_reply) run after the composer without any model.

Graph:  START -> understand -> brief -> END      (the composer reads `brief` as a system note)

Everything here fails open: no langgraph installed, a model error or bad JSON -> the agent answers exactly as before.
langgraph is optional (requirements.txt); without it a tiny sequential runner runs the same two nodes.
"""
import json
import re
from typing import Any, TypedDict

try:                                    # optional: the server keeps working without it
    from langgraph.graph import StateGraph, START, END
    HAVE_LANGGRAPH = True
except Exception:                       # pragma: no cover - depends on the server's packages
    HAVE_LANGGRAPH = False

class State(TypedDict, total=False):
    call: Any
    message: str
    hist: list
    facts: str
    prev: dict
    mind: Any
    usage: dict
    note: str


MIND_PROMPT = """أنت «عقل» مستشار مبيعات ذهب في محل جمال المشرقي للذهب والمجوهرات في إب. لا تكتب ردّاً للزبون. مهمتك تحليل الزبون وتخطيط الرد في JSON فقط.
اقرأ رسالته الأخيرة مع آخر المحادثة، وأرجع هذه المفاتيح بالضبط:
{"persona": "من هو الزبون الآن: مزاجه وأسلوبه (جاد، مازح، مستعجل، متردد، فضولي، غاضب، يقارن...) في سطر قصير",
 "asked": "طلبه الصريح في هذه الرسالة بكلماته هو، ولو كان سؤالاً عاماً أو بعيداً عن البيع",
 "wants": "الرغبة الأعمق إن ظهرت من كلامه (ادخار، مناسبة، إعجاب بشكل معين...) وإلا فاترك النص فارغاً",
 "must": ["كل قيد أو طلب قاله وتجب مراعاته في الرد: نوع، ميزانية، وزن، شيء رفضه، أو كلمة يجب الرد عليها"],
 "plan": "ماذا يفعل المستشار في هذا الرد بالضبط، في جملة أو جملتين: يجاوب سؤاله أولاً؟ يعرض؟ يمازحه؟ يطمّنه؟",
 "tool": "اسم الأداة المناسبة (search_pieces أو price_breakdown أو piece_details أو offer_purchase أو none) ومعها الشروط الأهم",
 "tone": "نبرة الرد المناسبة لهذا الزبون الآن في كلمات قليلة",
 "interest": "واحدة فقط: buy إذا يتكلم عن شراء قطعة أو سعر أو زيارة المحل، browse إذا يتصفح أو يسأل عن القطع، gold إذا يسأل عن الذهب والادخار والعناية بشكل عام، chitchat إذا يسولف في أمور بعيدة عن الذهب والمحل، abuse إذا يسيء أو يستهزئ",
 "ready": "true فقط إذا اقتنع الزبون وقرر: اختار قطعة بعينها وقبل سعرها، أو يسأل كيف يشتري أو متى يأتي ليشتري، أو طلب الحجز. وإلا false"}
قواعد: لا تخترع شيئاً لم يقله الزبون. الأولوية دائماً لما طلبه هو الآن، حتى لو خالف المسار المعتاد للبيع. إذا طلب نوعاً عاماً أو هدية أو اقتراحاً دون ميزانية ولا غرض، فالخطة سؤال واحد طبيعي يفهم به الزبون (ميزانيته التقريبية وهل هي للبس أو للادخار، ولمن إذا هدية) والأداة none، ولا تعرض قطعاً عشوائية قبل ذلك. وإذا ذكر ميزانية أو غرضاً أو قال وريني فالخطة العرض بـ search_pieces. وإذا كان سؤال معلومة عن الذهب أو أنواعه (الفرق بين السبيكة والجنيه، أيهم أسهل للبيع، كيف أتأكد...) فالخطة جواب مباشر من معرفة المستشار والأداة none، ولا تعرض قطعاً إلا إذا طلبها. اكتب بالعربية المختصرة."""

NOTE_HEAD = "## فهم الزبون في هذا الرد (من عقل المستشار؛ التزم به قبل أي مسار آخر)"


def _clip(s, n):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def parse(raw):
    """The model's text -> a clean dict, or None."""
    if not raw:
        return None
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    out = {k: _clip(d.get(k), 220) for k in ("persona", "asked", "wants", "plan", "tool", "tone")}
    must = d.get("must") or []
    if isinstance(must, str):
        must = [must]
    out["must"] = [_clip(x, 120) for x in must if _clip(x, 120)][:6]
    it = _clip(d.get("interest"), 20).lower()
    out["interest"] = it if it in ("buy", "browse", "gold", "chitchat", "abuse") else ""
    rd = d.get("ready")
    out["ready"] = rd is True or str(rd).strip().lower() == "true"
    return out if (out["asked"] or out["plan"]) else None


def render(mind, prev=None):
    """The system note the composer reads."""
    lines = [NOTE_HEAD]
    if mind.get("persona"):
        lines.append("- الزبون: " + mind["persona"])
    if mind.get("asked"):
        lines.append("- طلبه الآن: " + mind["asked"])
    if mind.get("wants"):
        lines.append("- رغبته: " + mind["wants"])
    if mind.get("must"):
        lines.append("- يجب مراعاته: " + "؛ ".join(mind["must"]))
    if mind.get("plan"):
        lines.append("- الخطة: " + mind["plan"])
    if mind.get("tool") and not str(mind["tool"]).strip().lower().startswith("none"):
        lines.append("- الأداة المقترحة: " + mind["tool"])
    if mind.get("tone"):
        lines.append("- النبرة: " + mind["tone"])
    if mind.get("ready"):
        lines.append("- الزبون جاهز للشراء: اختم بجملة تطمّنه أن فريق المبيعات في المحل سيكمل معه مباشرة، واستدعِ handoff_to_owner بالقطعة التي اختارها.")
    if prev and prev.get("persona") and prev.get("persona") != mind.get("persona"):
        lines.append("- كان قبل ذلك: " + prev["persona"])
    lines.append("- جاوب على ما طلبه أولاً وبكلامه، وبشخصية البائع الودود، ثم أي شيء آخر. لا تتجاهل طلباً ولا قيداً.")
    return "\n".join(lines)


def _understand(state):
    """Node 1: one short model call (customer + request + desire + plan)."""
    call = state.get("call")
    if not call:
        return {}
    hist = "\n".join(("الزبون: " if h["role"] == "user" else "المستشار: ") + _clip(h["content"], 200)
                     for h in (state.get("hist") or [])[-6:])
    facts = state.get("facts") or ""
    prev = state.get("prev") or {}
    user = ("آخر المحادثة:\n" + hist + "\n\n" if hist else "") + \
           ("ما نعرفه: " + facts + "\n" if facts else "") + \
           ("فهمنا السابق للزبون: " + prev.get("persona", "") + "\n" if prev.get("persona") else "") + \
           "رسالته الأخيرة: " + _clip(state.get("message"), 500)
    try:
        raw, usage = call([{"role": "system", "content": MIND_PROMPT}, {"role": "user", "content": user}])
    except Exception:
        return {}
    return {"mind": parse(raw), "usage": usage or {}}


def _brief(state):
    """Node 2: the note the composer will read."""
    mind = state.get("mind")
    return {"note": render(mind, state.get("prev")) if mind else ""}


def _build():
    g = StateGraph(State)
    g.add_node("understand", _understand)
    g.add_node("brief", _brief)
    g.add_edge(START, "understand")
    g.add_edge("understand", "brief")
    g.add_edge("brief", END)
    return g.compile()


_GRAPH = None


def run(call, message, hist=None, facts="", prev=None):
    """-> {"note": str, "mind": dict|None, "usage": dict}. Never raises."""
    global _GRAPH
    state = {"call": call, "message": message, "hist": hist or [], "facts": facts, "prev": prev or {}}
    try:
        if HAVE_LANGGRAPH:
            if _GRAPH is None:
                _GRAPH = _build()
            out = _GRAPH.invoke(state)
        else:
            out = dict(state)
            out.update(_understand(out))
            out.update(_brief(out))
        return {"note": out.get("note", ""), "mind": out.get("mind"), "usage": out.get("usage") or {}}
    except Exception:
        return {"note": "", "mind": None, "usage": {}}
