# -*- coding: utf-8 -*-
"""WhatsApp for the shop (Meta's official WhatsApp Cloud API), ready before it is linked.

Switched on by the owner only: Admin > Settings > «واتساب» (or Telegram «⚙️ التحكم» > «💬 الواتساب») once Meta's
values are typed there. Nothing secret is in the code: the token and app secret live in the shop database.

What it does
- Customers write to the shop's WhatsApp -> the same sales agent as the website answers (text, then up to 3 pieces
  as photo + caption + link). One answer at a time per customer, a daily cap per customer, the agent's own spending cap.
- Coexistence (the shop keeps its number on the WhatsApp Business app): when a person from the shop answers a customer
  from the phone, Meta sends an "echo" (field smb_message_echoes). The agent then stays quiet with that customer for
  `human_quiet_min` minutes, so the shop and the agent never talk over each other.
- After a phone call where the customer agreed, the owner presses «📲 أرسل له العروض على الواتساب» on the Telegram card
  (or it goes by itself when `auto_after_call` is on): an approved template message (a business-started message must
  be a template) with the customer's name and the site link.
- The owner can stop the agent on WhatsApp at any moment; messages are still recorded and reach Telegram.

Meta's side (done once, by the owner, see docs/SYSTEM_GUIDE.txt):
  webhook URL  = <public address>/api/wa/webhook   verify token = shown in the admin
  subscribe the app to the fields: messages (and smb_message_echoes with coexistence)
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

GRAPH = "https://graph.facebook.com/{v}/{path}"

DEFAULT = {
    "enabled": False,             # the agent answers customers on WhatsApp (off until the owner switches it on)
    "phone_number_id": "",        # Meta: WhatsApp > API setup > Phone number ID
    "waba_id": "",                # Meta: WhatsApp Business Account ID (for reference)
    "token": "",                  # Meta: a permanent System User access token (kept on the server only)
    "app_secret": "",             # Meta: App settings > Basic > App secret (to trust only Meta's webhook calls)
    "verify_token": "",           # made by the server; typed by the owner in Meta's webhook settings
    "graph_version": "v23.0",
    "per_customer_day": 40,       # agent answers to one customer in a day
    "human_quiet_min": 30,        # a person from the shop answered from the phone -> the agent waits this long
    "template_offer": "",         # the approved template sent after a call (e.g. "gold_offer"); {{1}} = the name
    "template_debt": "",          # the approved template for the debt reminder (a day before the last day to pay); {{1}} = name, {{2}} = amount
    "debt_reminder": True,        # remind customers on WhatsApp a day before their last day to pay
    "template_lang": "ar",
    "auto_after_call": False,     # send the template by itself when the call card says the customer agreed
    "notify_staff": True,         # a short notice on Telegram for every new customer conversation
    # Dec 2026: the agent on WhatsApp does not sell. It reads what the customer wants, rates the case, answers once, and the
    # shop's team (on the WhatsApp Business app, free) takes it from there. Each paid message counts after Meta's free 1,000/month.
    "mode": "triage",             # "triage" (read, rate, one reply) | "sales" (the website's sales agent, many messages)
    "triage_wait_s": 45,          # wait this long after the customer's last message, so a question split in parts is read whole
    "triage_gap_h": 12,           # one reply per customer in this time; later messages only reach the team on Telegram
    "triage_reply": "",           # one paid reply after rating; empty (the default) = none: the free app greeting already says «we'll reply»
    "app_greeting": "",           # the free greeting set in the WhatsApp Business app (so it is not taken as the team answering)
    "template_invoice": "",       # the approved template that sends the invoice after a sale; {{1}} name, {{2}} number, {{3}} total, {{4}} link
}


def to_wa(phone):
    """A number as the shop types it -> WhatsApp's form (country code first, digits only).
    770088801 / 0770088801 -> 967770088801 (Yemen) · 0551234567 / 551234567 -> 966551234567 (Saudi) · 00967.. / +967.. kept."""
    d = re.sub(r"\D", "", str(phone or ""))
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 10 and d.startswith("07"):
        d = d[1:]
    if len(d) == 9 and d.startswith("7"):
        return "967" + d
    if len(d) == 10 and d.startswith("05"):
        return "966" + d[1:]
    if len(d) == 9 and d.startswith("5"):
        return "966" + d
    return d


TRIAGE_KINDS = ("شراء", "بيع ذهب", "سؤال عن السعر", "حجز", "متابعة طلب", "شكوى", "استفسار عام", "أخرى")
TRIAGE_PROMPT = (
    "أنت تقيّم رسائل زبائن محل ذهب في إب (جمال المشرقي للذهب والمجوهرات) على الواتساب. لا ترد على الزبون. "
    "اقرأ رسالته وأرجع JSON فقط بهذه المفاتيح: "
    '{"kind": واحد من [' + "، ".join(TRIAGE_KINDS) + '], "score": رقم من 1 إلى 5 لجدية الزبون (5 = جاهز يشتري أو يبيع الآن), '
    '"summary": سطر واحد قصير بالعربي عن طلبه, "prepare": سطر قصير عن اللي يجهزه الفريق قبل الرد (قطعة، وزن، ميزانية، سعر...), '
    '"urgent": true إذا يحتاج رد سريع (زبون جاهز، أو شكوى)}. لا تخترع معلومات غير موجودة في الرسالة.')

WELCOME_OFF = ("أهلاً وسهلاً بك في جمال المشرقي للذهب والمجوهرات. وصلت رسالتك، وفريق المبيعات يرد عليك في أقرب وقت. "
               "الدوام يومياً من 9 الصبح إلى 10 بالليل.")


def norm_wa(p):
    """Meta's wa_id (digits, country code first) -> +967..."""
    d = re.sub(r"\D", "", p or "")
    return "+" + d if d else ""


class WhatsApp:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.lock = threading.Lock()
        self.busy = set()            # customers whose answer is being written (one at a time each)
        self.seen = {}               # Meta message id -> time (Meta may deliver the same message twice)
        self.pend = {}               # triage: a customer's messages waiting to be read together
        with app.lock:
            self.store.db.execute("""CREATE TABLE IF NOT EXISTS wa_messages (
                id TEXT PRIMARY KEY, wa TEXT, dir TEXT, kind TEXT, body TEXT, ts REAL, status TEXT, by TEXT)""")
            self.store.db.execute("CREATE INDEX IF NOT EXISTS wa_messages_wa ON wa_messages (wa, ts)")
            c = dict(self.store.setting("whatsapp", {}) or {})
            if not c.get("verify_token"):
                c["verify_token"] = secrets.token_hex(12)
                self.store.set_setting("whatsapp", c)
            self.store.db.commit()

    # ---------- settings
    def cfg(self):
        c = dict(DEFAULT)
        c.update({k: v for k, v in (self.store.setting("whatsapp", {}) or {}).items() if k in DEFAULT})
        return c

    def ready(self, c=None):
        c = c or self.cfg()
        return bool(c["phone_number_id"] and c["token"])

    def save(self, d):
        with self.app.lock:
            c = dict(self.store.setting("whatsapp", {}) or {})
            for k in DEFAULT:
                if k not in d or k == "verify_token":
                    continue
                v = d[k]
                if k in ("token", "app_secret") and (not v or "•" in str(v)):
                    continue                       # masked value sent back unchanged: keep the stored one
                if isinstance(DEFAULT[k], bool):
                    v = bool(v)
                elif isinstance(DEFAULT[k], int):
                    try:
                        v = int(v)
                    except (TypeError, ValueError):
                        continue
                else:
                    v = str(v).strip()[:400]
                if k == "mode" and v not in ("triage", "sales"):
                    continue
                c[k] = v
            self.store.set_setting("whatsapp", c)
            self.store.db.commit()
        return self.settings_view()

    def settings_view(self):
        c = self.cfg()
        mask = lambda s: ("•" * 8 + s[-4:]) if s else ""
        base = self._base()
        return {"enabled": c["enabled"], "phone_number_id": c["phone_number_id"], "waba_id": c["waba_id"],
                "token": mask(c["token"]), "app_secret": mask(c["app_secret"]), "verify_token": c["verify_token"],
                "graph_version": c["graph_version"], "per_customer_day": c["per_customer_day"],
                "human_quiet_min": c["human_quiet_min"], "template_offer": c["template_offer"],
                "template_debt": c["template_debt"], "debt_reminder": c["debt_reminder"],
                "template_lang": c["template_lang"], "auto_after_call": c["auto_after_call"],
                "notify_staff": c["notify_staff"], "ready": self.ready(c), "mode": c.get("mode", "triage"),
                "template_invoice": c.get("template_invoice", ""), "app_greeting": c.get("app_greeting", ""),
                "triage_reply": c.get("triage_reply", ""),
                "webhook_url": (base + "/api/wa/webhook") if base else "/api/wa/webhook"}

    # ---------- Meta's webhook
    def verify_get(self, q):
        """GET /api/wa/webhook?hub.mode=subscribe&hub.verify_token=...&hub.challenge=... -> the challenge, or None."""
        c = self.cfg()
        g = lambda k: (q.get(k) or [""])[0]
        if g("hub.mode") == "subscribe" and c["verify_token"] and hmac.compare_digest(g("hub.verify_token"), c["verify_token"]):
            return g("hub.challenge")[:200]
        return None

    def _signed(self, raw, header):
        c = self.cfg()
        if not c["app_secret"]:
            return False                          # no secret typed yet: trust nothing
        want = "sha256=" + hmac.new(c["app_secret"].encode(), raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, (header or "").strip())

    def webhook(self, raw, sig_header):
        """POST from Meta. Always quick: the answers are written in the background."""
        if not self._signed(raw, sig_header):
            return 401
        try:
            d = json.loads(raw.decode("utf-8"))
        except Exception:
            return 400
        for e in d.get("entry") or []:
            for ch in e.get("changes") or []:
                v = ch.get("value") or {}
                field = ch.get("field")
                if field == "smb_message_echoes":            # the shop answered from the WhatsApp Business app
                    for m in v.get("message_echoes") or []:
                        body = ((m.get("text") or {}).get("body") or "")[:1000]
                        to = norm_wa(m.get("to"))
                        self._log(m.get("id") or secrets.token_hex(8), to, "out", m.get("type", "text"), body, "sent",
                                  "auto" if self._is_auto_greeting(to, body) else "staff")
                    continue
                if field != "messages":
                    continue
                for m in v.get("messages") or []:
                    mid = m.get("id") or ""
                    with self.lock:
                        if mid in self.seen:
                            continue
                        self.seen[mid] = time.time()
                        if len(self.seen) > 2000:
                            for k in sorted(self.seen, key=self.seen.get)[:1000]:
                                self.seen.pop(k, None)
                    name = ((v.get("contacts") or [{}])[0].get("profile") or {}).get("name", "")
                    threading.Thread(target=self._on_message, args=(m, name), daemon=True).start()
                for st in v.get("statuses") or []:
                    with self.app.lock:
                        self.store.db.execute("UPDATE wa_messages SET status=? WHERE id=?", (st.get("status"), st.get("id")))
                        self.store.db.commit()
        return 200

    # ---------- answering
    def _text_of(self, m):
        t = m.get("type")
        if t == "text":
            return (m.get("text") or {}).get("body", "")
        if t == "button":
            return (m.get("button") or {}).get("text", "")
        if t == "interactive":
            i = m.get("interactive") or {}
            return (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
        return ""

    def _on_message(self, m, name):
        wa = norm_wa(m.get("from"))
        text = self._text_of(m).strip()
        kind = m.get("type", "text")
        self._log(m.get("id") or secrets.token_hex(8), wa, "in", kind, text[:1000] or "[" + kind + "]", "received", name[:40])
        c = self.cfg()
        if c.get("mode", "triage") == "triage":
            return self._queue_triage(wa, name, text or "[" + kind + "]", c)
        first = self._count(wa, "in", 86400 * 30) <= 1
        if c["notify_staff"] and first:
            self._notify(f"💬 زبون جديد على الواتساب: {name or ''} {wa}\n«{text[:120]}»")
        if not c["enabled"] or not self.ready(c):
            if first and self.ready(c):
                self.send_text(wa, WELCOME_OFF, by="auto")
            return
        if self._human_recent(wa, c):
            return                                 # someone from the shop is talking with him
        if not text:
            return self.send_text(wa, "وصلتني رسالتك. اكتب لي طلبك كتابة، مثل نوع القطعة أو الميزانية، وأخدمك على طول.", by="agent")
        if self._count(wa, "out", 86400, by="agent") >= int(c["per_customer_day"]):
            return
        with self.lock:
            if wa in self.busy:
                return
            self.busy.add(wa)
        try:
            r = self.app.agent.chat("wa" + re.sub(r"\D", "", wa)[-12:], text, "wa" + re.sub(r"\D", "", wa)[-12:])
            interest = r.get("interest") or ""
            if interest in ("chitchat", "abuse"):          # off the subject: once to the site, then no more paid messages
                last = (self._flow().get(wa) or {}).get("redirected", 0)
                if time.time() - last > self.CHAT_GAP:
                    self._set_flow(wa, redirected=time.time())
                    self.send_text(wa, self._redirect_text(interest == "abuse"), by="agent")
                return
            if interest:
                self._set_flow(wa, redirected=0)
            ready = bool(r.get("ready")) or r.get("handoff") is not None
            reply = re.sub(r"\[\[[A-Za-z0-9]+\]\]", "", r.get("text") or "")
            if ready:                                     # there is no «button below» on WhatsApp
                reply = "\n".join(x for x in reply.split("\n") if "الزر" not in x and "الأزرار" not in x)
            reply = re.sub(r"\n{3,}", "\n\n", reply).strip()
            if ready:
                reply = (reply + "\n" if reply else "") + "أبشر، فريق المبيعات في المحل يكمل معك هنا مباشرة."
            if reply:
                self.send_text(wa, reply, by="agent")
            for p in (r.get("pieces") or [])[:3]:
                self._send_piece(wa, p)
            if ready:
                self._handoff_owner(wa, name, text, r)
        except Exception as e:
            print("whatsapp answer:", e, flush=True)
        finally:
            with self.lock:
                self.busy.discard(wa)

    # ---------- triage: read, rate, one reply, the team takes over (Dec 2026)
    def _is_auto_greeting(self, wa, body):
        """The WhatsApp Business app's own greeting/away message: free, automatic, not the team answering."""
        g = (self.cfg().get("app_greeting") or "").strip()
        if g and body.strip()[:40] == g[:40]:
            return True
        with self.app.lock:
            r = self.store.one("SELECT MAX(ts) t FROM wa_messages WHERE wa=? AND dir='in'", (wa,))
            prev = self.store.one("SELECT COUNT(*) n FROM wa_messages WHERE wa=? AND dir='out' AND ts>?", (wa, time.time() - 86400))
        return bool(r and r["t"] and time.time() - r["t"] < 20 and prev["n"] == 0)

    def _queue_triage(self, wa, name, text, c):
        with self.lock:
            p = self.pend.setdefault(wa, {"texts": [], "name": name})
            p["texts"].append(text[:1000])
            p["name"] = name or p["name"]
            if p.get("timer"):
                p["timer"].cancel()
            t = threading.Timer(max(0, int(c.get("triage_wait_s") or 0)), self._triage_fire, (wa,))
            t.daemon = True
            p["timer"] = t
        t.start()

    def _triage_fire(self, wa):
        with self.lock:
            p = self.pend.pop(wa, None)
        if not p:
            return
        c = self.cfg()
        name, text = p["name"] or "", "\n".join(p["texts"])[-3000:]
        num = re.sub(r"\D", "", wa)
        last = float((self._flow().get(wa) or {}).get("triaged") or 0)
        if time.time() - last < float(c.get("triage_gap_h") or 12) * 3600:
            if not self._human_recent(wa, c):          # already rated today: the team just sees what he added (free)
                self._notify(f"↪️ إضافة من {name} +{num}:\n«{text[:300]}»\nكلّمه: https://wa.me/{num}")
            return
        r = self.assess(text)
        self._set_flow(wa, triaged=time.time(), kind=r["kind"], score=r["score"])
        replied = False
        reply = (c.get("triage_reply") or "").strip()
        if reply and c["enabled"] and self.ready(c) and not self._human_recent(wa, c):    # empty reply = no paid message at all
            res = self.send_text(wa, reply, by="agent")
            replied = bool(res and res.get("ok", True))
        stars = "★" * r["score"] + "☆" * (5 - r["score"])
        self._notify(("🔴 عاجل · " if r.get("urgent") else "") + f"📋 زبون واتساب: {name} +{num}\n"
                     f"الطلب: {r['kind']} · الجدية {stars}\n{r['summary']}" + (f"\nجهّزوا: {r['prepare']}" if r.get("prepare") else "") +
                     f"\n\nكلامه: «{text[:400]}»\nكلّمه من جوال المحل: https://wa.me/{num}" + ("" if replied else ""))
        return r

    def assess(self, text):
        """What the customer wants and how serious: the cheap model when it's on and under its caps, else plain word rules."""
        rule = self._assess_rules(text)
        ag = getattr(self.app, "agent", None)
        try:
            cfg = ag.cfg() if ag else None
            if not cfg or not cfg.get("enabled") or not cfg.get("api_key"):
                return rule
            day, month = ag._spent()
            if day >= float(cfg["daily_cap_usd"]) or month >= float(cfg["monthly_cap_usd"]):
                return rule
            out = ag._call(dict(cfg, no_tools=True, max_out_tokens=300, extra={"response_format": {"type": "json_object"}}),
                           [{"role": "system", "content": TRIAGE_PROMPT}, {"role": "user", "content": text[:3000]}])
            u = out.get("usage") or {}
            t_in, t_out = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            cost = t_in / 1e6 * float(cfg["price_in"]) + t_out / 1e6 * float(cfg["price_out"])
            try:
                with self.app.lock:
                    ag._log("wa-triage", text[:500], "", "triage", t_in, t_out, round(cost, 6))
                    self.store.db.commit()
            except Exception:
                pass
            d = json.loads((out["choices"][0]["message"].get("content") or "{}"))
            kind = d.get("kind") if d.get("kind") in TRIAGE_KINDS else rule["kind"]
            score = max(1, min(5, int(d.get("score") or rule["score"])))
            return {"kind": kind, "score": score, "summary": str(d.get("summary") or rule["summary"])[:200],
                    "prepare": str(d.get("prepare") or "")[:160], "urgent": bool(d.get("urgent")), "ai": True}
        except Exception as e:
            print("whatsapp triage:", e, flush=True)
            return rule

    @staticmethod
    def _assess_rules(text):
        t = text or ""
        has = lambda *ws: any(w in t for w in ws)
        if has("ابيع", "أبيع", "بيع ذهب", "عندي ذهب", "كسر", "شراء ذهب مستعمل"):
            kind = "بيع ذهب"
        elif has("حجز", "احجز", "أحجز", "عربون"):
            kind = "حجز"
        elif has("شكوى", "مشكلة", "زعلان", "غلط", "ما وصل"):
            kind = "شكوى"
        elif has("طلبي", "طلبت", "حولت", "حوّلت", "تحويل"):
            kind = "متابعة طلب"
        elif has("اشتري", "أشتري", "ابغى", "أبغى", "ابي ", "أبي ", "عقد", "خاتم", "حلق", "طقم", "اسوارة", "أسوارة", "كف", "حزام", "سلسل"):
            kind = "شراء"
        elif has("سعر", "كم الجرام", "بكم", "كم سعر"):
            kind = "سؤال عن السعر"
        else:
            kind = "استفسار عام"
        score = 4 if kind in ("شراء", "بيع ذهب", "حجز") and has("اليوم", "الحين", "الآن", "بكرة", "ميزانية", "مليون", "ألف", "الف") else \
            3 if kind in ("شراء", "بيع ذهب", "حجز", "متابعة طلب") else 2
        return {"kind": kind, "score": score, "summary": t.strip().replace("\n", " ")[:120], "prepare": "",
                "urgent": kind in ("شكوى",) or score >= 4, "ai": False}

    # ---------- the invoice to the customer after a sale (an approved template; costs about a cent)
    def queue_invoice(self, phone, name, number, total, link=""):
        wa = to_wa(phone)
        if len(wa) < 11:
            return False
        with self.app.lock:
            q = list(self.store.setting("wa_invoice_queue", []) or [])
            if any(x.get("number") == number for x in q):
                return False
            q.append({"wa": wa, "name": (name or "")[:40], "number": number, "total": total, "link": link, "tries": 0, "ts": time.time()})
            self.store.set_setting("wa_invoice_queue", q[-200:])
            self.store.db.commit()
        return True

    def take_pending(self):
        """Sales the shop's program sent in (pos_sync) -> the invoice queue, with the piece's certificate link."""
        with self.app.lock:
            pend = list(self.store.setting("wa_invoice_pending", []) or [])
            if pend:
                self.store.set_setting("wa_invoice_pending", [])
                self.store.db.commit()
        import core
        base = self._base() or core.SITE_DEFAULT
        for x in pend:
            link = (f"{base}/C/{'.'.join(x.get('codes') or [])}" if base and x.get("codes") else base)
            self.queue_invoice(x.get("phone"), x.get("name"), x.get("number"), x.get("total"), link)
        return len(pend)

    def flush_invoices(self):
        self.take_pending()
        c = self.cfg()
        if not (self.ready(c) and (c.get("template_invoice") or "").strip()):
            return 0
        with self.app.lock:
            q = list(self.store.setting("wa_invoice_queue", []) or [])
        sent, keep = 0, []
        for x in q:
            r = self.send_template("+" + x["wa"], c["template_invoice"],
                                   [x.get("name") or "عميلنا", x["number"], f"{float(x.get('total') or 0):,.0f} ريال", x.get("link") or self._base()],
                                   by="invoice")
            if r and r.get("ok", True) and not r.get("error"):
                sent += 1
            elif int(x.get("tries") or 0) < 3 and time.time() - float(x.get("ts") or 0) < 3 * 86400:
                keep.append(dict(x, tries=int(x.get("tries") or 0) + 1))
        with self.app.lock:
            now_q = [y for y in (self.store.setting("wa_invoice_queue", []) or []) if y.get("number") not in {x["number"] for x in q}]
            self.store.set_setting("wa_invoice_queue", keep + now_q)
            self.store.db.commit()
        return sent

    def _base(self):
        """The site's real address: the saved one (checked against the shop's domains), never one a request made up."""
        return (self.store.setting("public_url", "") or "").rstrip("/")

    def _send_piece(self, wa, p):
        base = self._base()
        link = f"{base}/p/{p['code']}" if base else ""
        price = p.get("price")
        cap = (f"{p.get('title') or p.get('kind')}\nالوزن {p.get('weight')} جم · عيار {p.get('karat')}"
               + (f"\nالسعر بسعر اليوم: {float(price):,.0f} ريال" if price else "") + (f"\n{link}" if link else ""))
        if base and p.get("photo"):
            return self._api({"messaging_product": "whatsapp", "to": re.sub(r"\D", "", wa), "type": "image",
                              "image": {"link": base + p["photo"], "caption": cap[:1000]}}, wa, "image", cap, "agent")
        return self.send_text(wa, cap, by="agent")

    # ---------- sending
    def send_text(self, wa, text, by="agent"):
        return self._api({"messaging_product": "whatsapp", "to": re.sub(r"\D", "", wa), "type": "text",
                          "text": {"body": text[:4000], "preview_url": True}}, wa, "text", text, by)

    def send_template(self, wa, name, params=None, by="owner"):
        c = self.cfg()
        tpl = (name or c["template_offer"] or "").strip()
        if not tpl:
            return {"ok": False, "why": "اكتب اسم قالب العروض المعتمد في إعدادات الواتساب"}
        comp = [{"type": "body", "parameters": [{"type": "text", "text": str(x)[:60]} for x in (params or [])]}] if params else []
        body = {"messaging_product": "whatsapp", "to": re.sub(r"\D", "", wa), "type": "template",
                "template": {"name": tpl, "language": {"code": c["template_lang"] or "ar"}, "components": comp}}
        return self._api(body, wa, "template", tpl + " " + " ".join(map(str, params or [])), by)

    def offer_after_call(self, name, phone, by="owner"):
        """The customer agreed on the call: the approved offers template, {{1}} = his name."""
        c = self.cfg()
        if not self.ready(c):
            return {"ok": False, "why": "الواتساب للحين ما انربط"}
        return self.send_template(phone, c["template_offer"], [name or "عميلنا"], by=by)

    def _api(self, body, wa, kind, text, by):
        c = self.cfg()
        if not self.ready(c):
            return {"ok": False, "why": "الواتساب للحين ما انربط"}
        url = GRAPH.format(v=c["graph_version"] or "v23.0", path=c["phone_number_id"] + "/messages")
        req = urllib.request.Request(url, json.dumps(body, ensure_ascii=False).encode(),
                                     {"Content-Type": "application/json", "Authorization": "Bearer " + c["token"]})
        try:
            d = json.loads(urllib.request.urlopen(req, timeout=30).read())
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read().decode()).get("error", {})
                why = f"{err.get('code', e.code)}: {err.get('message', '')}"[:200]
            except Exception:
                why = str(e.code)
            self._log(secrets.token_hex(8), wa, "out", kind, (text or "")[:1000], "failed: " + why, by)
            return {"ok": False, "why": why}
        except Exception as e:
            self._log(secrets.token_hex(8), wa, "out", kind, (text or "")[:1000], "failed: " + str(e)[:150], by)
            return {"ok": False, "why": str(e)[:150]}
        mid = ((d.get("messages") or [{}])[0]).get("id") or secrets.token_hex(8)
        self._log(mid, wa, "out", kind, (text or "")[:1000], "sent", by)
        return {"ok": True, "id": mid}

    # ---------- records
    def _log(self, mid, wa, dr, kind, body, status, by):
        with self.app.lock:
            self.store.db.execute("INSERT OR REPLACE INTO wa_messages (id,wa,dir,kind,body,ts,status,by) VALUES (?,?,?,?,?,?,?,?)",
                                  (mid, wa, dr, kind, body, time.time(), status, by))
            self.store.db.commit()

    def _count(self, wa, dr, within, by=None):
        with self.app.lock:
            q = "SELECT COUNT(*) n FROM wa_messages WHERE wa=? AND dir=? AND ts>?" + (" AND by=?" if by else "")
            return self.store.one(q, (wa, dr, time.time() - within) + ((by,) if by else ()))["n"]

    def _human_recent(self, wa, c):
        with self.app.lock:
            r = self.store.one("SELECT MAX(ts) t FROM wa_messages WHERE wa=? AND dir='out' AND by='staff'", (wa,))
        if r and r["t"] and time.time() - r["t"] < int(c["human_quiet_min"]) * 60:
            return True
        hold = (self.store.setting("wa_hold", {}) or {}).get(wa, 0)      # handed to the shop's team by the agent
        return bool(hold and time.time() < hold)

    # ---------- keeping the conversation on gold: chit-chat goes to the site, a convinced buyer goes to the shop's team
    CHAT_GAP = 12 * 3600
    HOLD_MIN = 120

    def _flow(self):
        return self.store.setting("wa_flow", {}) or {}

    def _set_flow(self, wa, **kw):
        d = self._flow()
        now = time.time()
        d = {k: v for k, v in d.items() if now - v.get("ts", 0) < 7 * 86400}
        e = dict(d.get(wa) or {}, **kw, ts=now)
        d[wa] = e
        self.store.set_setting("wa_flow", d)
        self.store.db.commit()

    def _redirect_text(self, abuse=False):
        if abuse:
            return "نعتذر منك، أقدر أخدمك فقط في الذهب والمجوهرات."
        base = self._base()
        t = ("حياك الله في جمال المشرقي للذهب والمجوهرات. هنا على الواتساب أخدمك في الذهب والقطع والأسعار. "
             "وإذا تحب تسولف أو تستكشف التشكيلات براحتك، المستشار في موقعنا يرحب بك ويساعدك")
        return t + (": " + base if base else ".") + "\nوإذا احتجت شيئاً من الذهب أنا حاضر هنا."

    def _handoff_owner(self, wa, name, text, r):
        """A convinced buyer: the shop's team takes over; the agent stays quiet with him for a while."""
        hold = self.store.setting("wa_hold", {}) or {}
        now = time.time()
        hold = {k: v for k, v in hold.items() if v > now}
        already = hold.get(wa, 0) > now
        hold[wa] = now + self.HOLD_MIN * 60
        self.store.set_setting("wa_hold", hold)
        self.store.db.commit()
        if not already:
            codes = [p.get("code") for p in (r.get("pieces") or []) if p.get("code")]
            self._notify("🔔 زبون جاهز يشتري على الواتساب: %s +%s\nآخر كلامه: «%s»%s\nكلّمه الحين: https://wa.me/%s" % (
                name or "", re.sub(r"\D", "", wa), text[:140], ("\nالقطعة: " + ", ".join(codes)) if codes else "",
                re.sub(r"\D", "", wa)))
        return not already

    def _notify(self, text):
        bot = getattr(self.app, "bot", None)
        try:
            if bot:
                bot.notify(text)
        except Exception:
            pass

    def stats(self):
        day = time.time() - 86400
        with self.app.lock:
            g = lambda q, a=(): self.store.one(q, a)["n"]
            return {"in_today": g("SELECT COUNT(*) n FROM wa_messages WHERE dir='in' AND ts>?", (day,)),
                    "out_today": g("SELECT COUNT(*) n FROM wa_messages WHERE dir='out' AND ts>?", (day,)),
                    "customers_today": g("SELECT COUNT(DISTINCT wa) n FROM wa_messages WHERE dir='in' AND ts>?", (day,)),
                    "failed_today": g("SELECT COUNT(*) n FROM wa_messages WHERE status LIKE 'failed%' AND ts>?", (day,))}
