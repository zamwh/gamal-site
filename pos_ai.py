"""On the server: the language model for «مساعد المحل» inside the shop program (Dec 2026).

The shop program runs the assistant and its tools on its own data; only the model call comes here, so the shop's
OpenAI key never leaves the server. Only a linked branch (its sync key) may ask; the model, the answer length and a
daily spending cap are fixed here, whatever the program sends."""
import datetime as dt
import json
import urllib.error
import urllib.request

DAILY_CAP_USD = 1.0             # the shop assistant's own day cap (owner's questions only; normal use is a few cents)
MAX_CHARS = 200_000


def _post(key, payload):
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", json.dumps(payload).encode(),
                                 {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())


def handle(app, data, opener=None):
    """-> (http code, body)."""
    import pos_sync
    from core import GoldError
    try:
        with app.lock:
            pos_sync._branch_for(app.store, data.get("key"))
    except GoldError as e:
        return 403, {"error": str(e)}
    cfg = app.agent.cfg() if getattr(app, "agent", None) else {}
    key = cfg.get("api_key")
    if not key:
        return 503, {"error": "ما فيه مفتاح OpenAI في إعدادات الذكاء الاصطناعي"}
    msgs = data.get("messages")
    if not isinstance(msgs, list) or not msgs or len(msgs) > 60 or len(json.dumps(msgs, ensure_ascii=False)) > MAX_CHARS:
        return 400, {"error": "طلب غير صالح"}
    tools = data.get("tools") if isinstance(data.get("tools"), list) else []
    today = dt.date.today().isoformat()
    with app.lock:
        spend = dict(app.store.setting("pos_ai_spend", {}) or {})
    if spend.get("day") != today:
        spend = {"day": today, "usd": 0.0, "n": 0}
    cap = float(cfg.get("pos_ai_daily_usd") or DAILY_CAP_USD)
    if spend["usd"] >= cap:
        return 429, {"error": "المساعد وصل حد اليوم، يرجع بكرة"}
    payload = {"model": cfg.get("model") or "gpt-6-luna", "messages": msgs, "max_completion_tokens": 1500, "reasoning_effort": "none"}
    if tools:
        payload["tools"] = tools[:20]
        payload["tool_choice"] = "none" if data.get("tool_choice") == "none" else "auto"
    post = opener or _post
    try:
        try:
            r = post(key, payload)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="ignore")
            if e.code == 400 and "reasoning_effort" in body:
                r = post(key, {k: v for k, v in payload.items() if k != "reasoning_effort"})
            else:
                return 502, {"error": "OpenAI رفض الطلب (%s)" % e.code}
    except Exception as e:
        return 502, {"error": "ما قدرت أوصل للذكاء الاصطناعي (%s)" % str(e)[:80]}
    u = r.get("usage") or {}
    cost = (float(u.get("prompt_tokens") or 0) * float(cfg.get("price_in") or 0.1)
            + float(u.get("completion_tokens") or 0) * float(cfg.get("price_out") or 0.5)) / 1e6
    with app.lock:
        spend["usd"] = round(spend["usd"] + cost, 6)
        spend["n"] = spend.get("n", 0) + 1
        app.store.set_setting("pos_ai_spend", spend)
        app.store.db.commit()
    return 200, {"message": (r.get("choices") or [{}])[0].get("message") or {}, "cost": round(cost, 6)}
