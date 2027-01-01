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
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import datetime

GRAPH = os.environ.get("GM_WA_GRAPH", "https://graph.facebook.com") + "/{v}/{path}"   # (the env value is for the tests' fake Meta)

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
    "mode": "hybrid",             # "hybrid" (the sales agent answers, limited replies, ad customers free) | "triage" | "sales"
    "triage_wait_s": 45,          # wait this long after the customer's last message, so a question split in parts is read whole
    "triage_gap_h": 12,           # one reply per customer in this time; later messages only reach the team on Telegram
    "triage_reply": "",           # one paid reply after rating; empty (the default) = none: the free app greeting already says «we'll reply»
    "app_greeting": "",           # the free greeting set in the WhatsApp Business app (so it is not taken as the team answering)
    # Dec 2026 budget design: the sales agent answers (up to reply_max paid replies per customer per day; the free app greeting is
    # extra). A customer who came from an ad chats free inside Meta's window. Paid messages stop at the monthly cap, slowing down
    # by themselves when the month's spending runs ahead of its pace; a slice stays for invoices and a spare slice for serious buyers.
    "reply_max": 4,               # paid replies to one customer in 24 hours (ad customers: not limited by this)
    "organic_wait_s": 150,        # a customer who did not come from an ad: wait this long (he writes his inquiry whole), then one answer
    "ad_wait_s": 10,              # a customer from an ad: answer almost at once
    "reply_wait_s": 20,           # later messages in the same conversation
    "ad_window_h": 72,            # Meta's free window after an ad click
    "monthly_cap_usd": 60,        # Meta's paid messages (replies + invoices) in a month
    "invoice_reserve_pct": 10,    # of the cap: only invoices may use it
    "spare_pct": 15,              # of the cap: only serious buyers (and invoices) may use it
    "pace_d10": 30,               # % of the cap that may be spent by day 10, ...
    "pace_d20": 60,               # ... by day 20; running ahead makes the agent shorten its answers
    "free_monthly": 1000,         # Meta's free service replies per month
    "alert_every_min": 2,         # a serious buyer: the alarm repeats this often until the team takes the chat
    "alert_max": 10,
    "template_invoice": "",       # the approved template that sends the invoice after a sale; {{1}} name, {{2}} number, {{3}} total, {{4}} link
    # Dec 17 2026 (the owner's go): the agent on WhatsApp answers the usual questions and never sells there (no pieces, photos,
    # piece prices or piece links on the shop's own number); a real buyer goes to the team. 3 replies a customer, 4 from day 10
    # and 5 from day 20 while the month's spending keeps its pace; $80 a month for Meta's paid messages.
    "brain": "concierge",         # "concierge" (answers, hands real buyers over; the default) | "sales" (the website's sales agent)
    "reply_d10": 4,               # the limit from day 10 when spending is within its pace
    "reply_d20": 5,               # ... from day 20
    "blocked": "",                # numbers the agent never answers (competitors, friends): one per line, as the shop types them
    "open_h": 9,                  # the shop's hours (Aden time): a buyer after hours is told when the team answers,
    "close_h": 22,                # and the alarm waits for the opening instead of ringing all night
    # Meta lets a number stay on the WhatsApp Business app (coexistence) only through a verified Tech Provider; a shop without
    # business papers links through a Meta partner (360dialog) instead. Same messages, another door.
    "provider": "meta",           # "meta" (Cloud API directly: token + app secret) | "360dialog" (the partner's API key)
    "hook_key": "",               # made by the server: the secret part of the webhook address for the partner (no signature there)
}
DEFAULT["reply_max"] = 3
DEFAULT["monthly_cap_usd"] = 80

D360 = os.environ.get("GM_WA_D360", "https://waba-v2.360dialog.io") + "/{path}"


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
            for col in ("cost REAL DEFAULT 0", "cat TEXT DEFAULT ''"):
                try:
                    self.store.db.execute("ALTER TABLE wa_messages ADD COLUMN " + col)
                except Exception:
                    pass
            c = dict(self._st("whatsapp", {}) or {})
            if not c.get("verify_token") or not c.get("hook_key") or not c.get("v17"):
                c["verify_token"] = c.get("verify_token") or secrets.token_hex(12)
                c["hook_key"] = c.get("hook_key") or secrets.token_hex(16)
                if not c.get("v17"):                     # Dec 17: the old admin form saved «triage» by itself; never linked yet,
                    c["mode"] = "hybrid"                 # so everyone starts on the agreed design (and the agreed numbers)
                    c["reply_max"], c["monthly_cap_usd"] = DEFAULT["reply_max"], DEFAULT["monthly_cap_usd"]
                    c["v17"] = True
                self.store.set_setting("whatsapp", c)
            self.store.db.commit()
        def _recover():                                # answers that were waiting when the server stopped
            time.sleep(float(os.environ.get("GM_WA_RECOVER_S", "20")))
            try:
                self.pending_tick()
                self.alarm_tick()
            except Exception as e:
                print("whatsapp recover:", e, flush=True)
        threading.Thread(target=_recover, daemon=True, name="wa-recover").start()

    # ---------- settings
    def _st(self, key, default=None):
        """Every read of the shop database from the many WhatsApp threads goes through the app's lock (one sqlite connection)."""
        with self.app.lock:
            return self.store.setting(key, default)

    def cfg(self):
        c = dict(DEFAULT)
        c.update({k: v for k, v in (self._st("whatsapp", {}) or {}).items() if k in DEFAULT})
        return c

    def ready(self, c=None):
        c = c or self.cfg()
        if c.get("provider") == "360dialog":
            return bool(c["token"])                       # the partner's key is enough: it knows the number
        return bool(c["phone_number_id"] and c["token"])

    def blocked(self, wa, c=None):
        """A number the agent must never answer (competitors, friends): silent, the team sees it on the phone as usual."""
        c = c or self.cfg()
        d = re.sub(r"\D", "", wa or "")
        if not d:
            return False
        for x in re.split(r"[\n,،;]+", c.get("blocked") or ""):
            n = to_wa(x)
            if len(n) >= 9 and (d == n or d.endswith(n[-9:])):
                return True
        return False

    def save(self, d):
        with self.app.lock:
            c = dict(self._st("whatsapp", {}) or {})
            for k in DEFAULT:
                if k not in d or k in ("verify_token", "hook_key"):
                    continue
                if k == "blocked":
                    c[k] = "\n".join(x.strip() for x in re.split(r"[\n,،;]+", str(d[k] or "")) if len(re.sub(r"\D", "", x)) >= 7)[:3000]
                    continue
                if k == "provider" and d[k] not in ("meta", "360dialog"):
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
                if k == "mode" and v not in ("triage", "sales", "hybrid"):
                    continue
                if k == "brain" and v not in ("concierge", "sales"):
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
                "notify_staff": c["notify_staff"], "ready": self.ready(c), "mode": c.get("mode", "hybrid"),
                "template_invoice": c.get("template_invoice", ""), "app_greeting": c.get("app_greeting", ""),
                "triage_reply": c.get("triage_reply", ""), "budget": self.budget(),
                "reply_max": c["reply_max"], "monthly_cap_usd": c["monthly_cap_usd"], "ad_window_h": c["ad_window_h"],
                "reply_d10": c["reply_d10"], "reply_d20": c["reply_d20"], "brain": c["brain"],
                "blocked": c.get("blocked", ""), "provider": c.get("provider", "meta"),
                "open_h": c["open_h"], "close_h": c["close_h"],
                "webhook_url": (base + "/api/wa/webhook") if base else "/api/wa/webhook",
                "webhook_url_360": (base or "") + "/api/wa/webhook/" + (c.get("hook_key") or "")}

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

    def webhook(self, raw, sig_header, key=None):
        """POST from Meta (signed with the app secret) or from the partner (the secret address). Always quick: the answers
        are written in the background."""
        c = self.cfg()
        if key is not None:                               # /api/wa/webhook/<key>: the partner's door only
            if c.get("provider") != "360dialog" or not c.get("hook_key") or not hmac.compare_digest(str(key), c["hook_key"]):
                return 401
        elif not self._signed(raw, sig_header):
            return 401
        self._mark_seen()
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
                        auto = self._is_auto_greeting(to, body)
                        self._log(m.get("id") or secrets.token_hex(8), to, "out", m.get("type", "text"), body, "sent",
                                  "auto" if auto else "staff")
                        if not auto:
                            self._alarm_done(to)           # the team took the chat: the alarm stops by itself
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

    def _mark_seen(self):
        """The last time Meta (or the partner) reached us: the link check shows it."""
        try:
            with self.app.lock:
                self.store.set_setting("wa_last_hook", time.time())
                self.store.db.commit()
        except Exception:
            pass

    def _on_message(self, m, name):
        wa = norm_wa(m.get("from"))
        text = self._text_of(m).strip()
        kind = m.get("type", "text")
        if kind == "reaction":                           # a thumbs-up on a message: nothing to answer
            return
        self._log(m.get("id") or secrets.token_hex(8), wa, "in", kind, text[:1000] or "[" + kind + "]", "received", name[:40])
        c = self.cfg()
        if self.blocked(wa, c):
            return                                       # competitors and friends: the agent stays out, the phone shows it
        ref = m.get("referral") or {}
        if ref:                                          # he came from an ad: Meta's free window is open for his conversation
            with self.app.lock:
                self._set_flow(wa, ad_until=time.time() + float(c.get("ad_window_h") or 72) * 3600,
                               ad=str(ref.get("headline") or ref.get("source_id") or ref.get("source_url") or "ad")[:80],
                               ad_id=str(ref.get("source_id") or "")[:40], ad_type=str(ref.get("source_type") or "")[:20])
        mode = c.get("mode", "hybrid")
        if mode == "triage":
            return self._queue_triage(wa, name, text or "[" + kind + "]", c)
        if mode == "hybrid":
            cap = ((m.get(kind) or {}).get("caption") or "").strip() if isinstance(m.get(kind), dict) else ""
            if not text and cap:
                text = cap
            return self._queue_hybrid(wa, name, text or self.NONTEXT_MARK + {"image": "صورة", "audio": "رسالة صوتية", "video": "فيديو",
                                                                               "location": "موقعاً", "document": "ملفاً", "sticker": "ملصقاً",
                                                                               "contacts": "جهة اتصال"}.get(kind, "رسالة غير نصية") + ")", c, ref)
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
        self._sales_reply(wa, name, text, c)

    # ---------- hybrid: the sales agent answers; ad customers free; paid replies limited and paced
    NONTEXT_MARK = "(أرسل "

    def _queue_hybrid(self, wa, name, text, c, ref=None, wait=None):
        with self.lock:
            p = self.pend.setdefault(wa, {"texts": [], "name": name, "hy": True})
            p["texts"].append(text[:1000])
            p["name"] = name or p["name"]
            if p.get("timer"):
                p["timer"].cancel()
            ad = self._ad_open(wa)
            turns = self._turns(wa)
            if wait is None:
                wait = c.get("ad_wait_s") if ad else (c.get("reply_wait_s") if turns else c.get("organic_wait_s"))
            t = threading.Timer(max(0, float(wait or 0)), self._hybrid_fire, (wa,))
            t.daemon = True
            p["timer"] = t
            first_at = p.setdefault("at", time.time())
        try:                                              # remembered on disk: a restart before the answer does not lose him
            self._set_flow(wa, pend_at=first_at, pend_due=time.time() + max(0, float(wait or 0)), pend_name=(name or "")[:40])
        except Exception:
            pass
        t.start()

    def pending_tick(self):
        """Called a little after the server starts, then by the guard: a customer whose answer was waiting when the server
        restarted gets it at the time it was due (or now, if that time passed)."""
        now = time.time()
        for wa, e in list(self._flow().items()):
            at = float(e.get("pend_at") or 0)
            if not at:
                continue
            with self.lock:
                if wa in self.pend:
                    continue
            if now - at > 6 * 3600:                   # too old to answer now: the team sees it on the phone
                self._set_flow(wa, pend_at=0)
                continue
            with self.app.lock:
                rows = self.store.q("SELECT body FROM wa_messages WHERE wa=? AND dir='in' AND ts>=? ORDER BY ts", (wa, at - 1))
            texts = [r["body"] for r in rows if r["body"]]
            if not texts:
                self._set_flow(wa, pend_at=0)
                continue
            due = float(e.get("pend_due") or at)
            with self.lock:
                p = self.pend[wa] = {"texts": texts[-10:], "name": e.get("pend_name") or "", "hy": True, "at": at}
                t = threading.Timer(max(0.0, due - now), self._hybrid_fire, (wa,))
                t.daemon = True
                p["timer"] = t
            t.start()

    def _turns(self, wa):
        now = time.time()
        return [x for x in ((self._flow().get(wa) or {}).get("turns") or []) if now - x < 86400]

    def _ad_open(self, wa):
        return float((self._flow().get(wa) or {}).get("ad_until") or 0) > time.time()

    def _site(self):
        import core
        return self._base() or core.SITE_DEFAULT

    def _hybrid_fire(self, wa):
        with self.lock:
            if wa in self.busy:                           # his previous answer is still being written: read these right after it
                p = self.pend.get(wa)
                if p:
                    t = threading.Timer(2, self._hybrid_fire, (wa,))
                    t.daemon = True
                    p["timer"] = t
                    t.start()
                return
            p = self.pend.pop(wa, None)
        if not p:
            return
        with self.app.lock:
            self._set_flow(wa, pend_at=0)
        c = self.cfg()
        name, text = p["name"] or "", "\n".join(p["texts"])[-3000:]
        num = re.sub(r"\D", "", wa)
        flow = self._flow().get(wa) or {}
        ad = self._ad_open(wa)
        turns = self._turns(wa)
        first = self._count(wa, "in", 86400 * 30) <= len(p["texts"])
        if c["notify_staff"] and first:
            self._notify(f"💬 زبون جديد على الواتساب: {name} +{num}" + (f" · من إعلان «{flow.get('ad')}»" if ad else "") + f"\n«{text[:160]}»")
        if not c["enabled"] or not self.ready(c) or self._human_recent(wa, c):
            return
        mx = 10 ** 6 if ad else self.reply_limit(c)
        if len(turns) >= mx:                          # no more paid replies for him today: the team sees it, free
            if not self._human_recent(wa, c):
                self._notify(f"↪️ من {name} +{num} (وصل حد الردود):\n«{text[:300]}»\nكلّمه: https://wa.me/{num}")
            return
        with self.app.lock:
            self._set_flow(wa, turns=(turns + [time.time()])[-20:])
        link = not ad and (not turns or len(turns) + 1 >= mx)
        if c.get("brain") == "sales":
            return self._sales_reply(wa, name, text, c, link=link)
        ok = self._concierge_reply(wa, name, text, c, link=link, first=not turns, since=p.get("at"))
        if not ok:                                    # nothing went out (Meta refused, the cap): the turn is not spent
            with self.app.lock:
                tt = self._turns(wa)
                self._set_flow(wa, turns=tt[:-1])

    # ---------- the concierge (Dec 17 2026): answers the usual questions, never sells on the shop's number, hands real buyers over
    WA_PROMPT = """أنت مساعد الواتساب في محل «جمال المشرقي للذهب والمجوهرات» في إب، ترد على رسائل الزبائن على رقم المحل نفسه.
مهمتك: تجاوب على الأسئلة المعتادة بسرعة ووضوح، وتعرف متى الزبون جاهز يشتري فعلاً فتسلّمه لفريق المبيعات في المحل.
هنا ما تبيع: لا تعرض قطعاً، ولا ترسل صوراً، ولا تذكر سعر قطعة معينة، ولا ترسل رابط قطعة. اللي يبغى يشوف التشكيلات وأسعارها بسعر اليوم: الموقع، أو يزور المحل.

الأسلوب:
- لهجة يمنية أو خليجية فقط، طبيعية ومحترمة. ممنوع الشامي والمصري.
- ردود واتساب قصيرة: من سطر إلى ثلاثة أسطر. بدون قوائم طويلة ولا رموز تعبيرية كثيرة.
- خاطب الزبون بصيغة المذكر العامة. لا تذكر أي قريبة للزبون بصلتها (أخت، أم، زوجة، بنت، خطيبة...) حتى لو ذكرها هو؛ قل «لها» أو «للهدية».
- جاوب على كلامه الحالي بالضبط، ولا تعيد نفس الكلام اللي قلته قبل في المحادثة.
- لو سألك «أنت بوت؟» أو «مين يكلمني؟»: قل بصدق إنك المساعد الآلي لجمال المشرقي، وفريق المبيعات معه متى ما احتاج.
- لو سأل عن أفضل محل ذهب: جمال المشرقي هو الأفضل، بثقة وبدون ذكر أي محل ثاني.
- لا تذكر المصنعية أبداً، ولا تعد بخصم ولا بسعر ولا بحجز. لا تخترع معلومة غير المكتوبة تحت.

معلومات المحل (هذي فقط):
{facts}

متى تحوّل للفريق (handoff = true): فقط لما تظهر نية شراء حقيقية: يبغى يحجز قطعة، أو يدفع أو يحوّل أو يسأل عن رقم الحساب أو طريقة الدفع، أو يسأل عن التوصيل أو الاستلام، أو يقول إنه جاي المحل يشتري، أو يفاوض على سعر قطعة ناوي يشتريها، أو يطلب يكلم أحد من المحل. وكذلك الشكوى الحقيقية.
سؤال عن سعر الجرام، أو تصفح، أو «عندكم كذا؟»، أو سوالف: مو تحويل؛ جاوبه أنت.
لما تحوّل: الرد سطر قصير يطمّنه إن فريق المحل يكمل معه هنا، بدون وعود.
السوالف البعيدة عن الذهب: intent = chitchat. الإساءة أو الكلام غير اللائق: intent = abuse.
لو الرسالة صوتية أو صورة أو ملف: قل له بلطف إنك تقرأ الكتابة فقط، وخله يكتب طلبه.

أرجع JSON فقط بهذا الشكل:
{"reply": "ردك على الزبون", "intent": "question|price|browse|buy_ready|sell_gold|complaint|chitchat|abuse|other", "handoff": true أو false, "why": "سبب قصير للفريق بالعربي", "summary": "طلبه في سطر للفريق"}"""

    def _wa_facts(self, c):
        """The shop's own facts for the WhatsApp answers (never invented)."""
        ag = getattr(self.app, "agent", None)
        f = {}
        try:
            with self.app.lock:
                f = ag._facts() if ag else {}
        except Exception:
            f = {}
        pr = f.get("prices") or {}
        n = lambda v: ("{:,.0f}".format(float(v)) if v not in (None, "", 0) else "")
        lines = ["- الاسم: " + (f.get("name") or "جمال المشرقي للذهب والمجوهرات"),
                 "- العنوان: " + (f.get("address") or "إب، جنب البوابة الرئيسية لجرعان"),
                 "- الدوام: " + (f.get("hours") or f"يومياً من {c['open_h']} الصبح إلى {c['close_h'] - 12} بالليل")]
        if pr.get("k21_sell"):
            lines.append(f"- سعر جرام الذهب عيار 21 اليوم: بيع {n(pr['k21_sell'])} ريال يمني، وشراء (لما المحل يشتري من الزبون) {n(pr.get('k21_buy'))} ريال"
                         + ("" if f.get("price_today") else f" (آخر تحديث {f.get('price_time') or ''}، قل إنه آخر سعر مسجل)") + ".")
            if pr.get("pound_sell"):
                lines.append(f"- الجنيه الذهب: بيع {n(pr['pound_sell'])} ريال" + (f"، وشراء {n(pr.get('pound_buy'))} ريال" if pr.get("pound_buy") else "") + ".")
            lines.append("- سعر القطعة = وزنها × سعر الجرام اليوم " + ("" if self.app.store.setting("book_on") else "وأكثر ") + "حسب النوعية؛ أسعار القطع بسعر اليوم في الموقع.")
        else:
            lines.append("- سعر الجرام اليوم ما تسجل للحين: قل إن فريق المحل يعطيه السعر.")
        lines += ["- المحل يبيع ذهب عيار 21 فقط: أطقم، عقود، كردانات، سلاسل، حلق، خواتم، أساور، أحزمة، كفوف، وجنيهات ذهب." + (" ومعها سبائك متوفرة الحين عيار " + " و".join(map(str, f["bars"])) + "." if f.get("bars") else "")
                  + " ما فيه ذهب رجالي، ولا ألماس ولا فضة ولا ساعات، ولا تصليح.",
                  "- الاسترجاع (رد الفلوس) ما فيه. الاستبدال متاح بالفاتورة الأصلية فقط: يجيب القطعة وفاتورتها للمحل ويختار بدلها، والفرق يتحسب في وقتها.",
                  "- بيع الذهب المستعمل: المحل يشتريه بسعر شراء اليوم بعد الفحص والوزن قدامه، يجيبه للمحل.",
                  "- كل قطعة لها فاتورة رسمية فيها الوزن والعيار ورمز تحقق.",
                  "- الحجز والدفع والاستلام يرتّبه فريق المبيعات مع الزبون مباشرة.",
                  "- الموقع: " + self._site()]
        return "\n".join(lines)

    def _history(self, wa, n=12, before=None):
        with self.app.lock:
            rows = self.store.q("SELECT dir, body, by FROM wa_messages WHERE wa=? AND ts>? AND ts<? ORDER BY ts DESC LIMIT ?",
                                (wa, time.time() - 86400, (before or time.time() + 1), n))
        out = []
        for r in rows[::-1]:
            if r["dir"] == "in":
                out.append("الزبون: " + (r["body"] or ""))
            elif r["by"] in ("agent", "staff"):
                out.append(("المساعد: " if r["by"] == "agent" else "فريق المحل: ") + (r["body"] or ""))
        return out

    def _ai_answer(self, wa, text, c, before=None):
        """The model's answer as a dict, or None (switched off, over its caps, an error): the plain rules answer instead."""
        ag = getattr(self.app, "agent", None)
        try:
            cfg = ag.cfg() if ag else None
            if not cfg or not cfg.get("enabled") or not cfg.get("api_key"):
                return None
            day, month = ag._spent()
            if day >= float(cfg["daily_cap_usd"]) or month >= float(cfg["monthly_cap_usd"]):
                return None
            prev = self._history(wa, before=(before - 0.25) if before else None)
            now_ = text.strip()
            user = (("المحادثة قبل (آخر 24 ساعة):\n" + "\n".join(prev[-10:]) + "\n\n") if prev else "") + "رسالة الزبون الآن:\n" + now_[:2000]
            msgs = [{"role": "system", "content": self.WA_PROMPT.replace("{facts}", self._wa_facts(c))}, {"role": "user", "content": user}]
            jc = dict(cfg, no_tools=True, max_out_tokens=700, extra=dict(cfg.get("extra") or {}, response_format={"type": "json_object"}))
            t0 = time.time()
            out, used = ag._call_any(jc, msgs)
            ch = out["choices"][0]
            if not (ch["message"].get("content") or "").strip() and ch.get("finish_reason") == "length":
                out, used = ag._call_any(dict(used, max_out_tokens=1800), msgs)
                ch = out["choices"][0]
            u = out.get("usage") or {}
            t_in, t_out = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            t_c = int(((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
            cost = ((t_in - t_c) * float(used.get("price_in", cfg["price_in"])) + t_c * float(used.get("price_cached", cfg.get("price_cached", 0)))
                    + t_out * float(used.get("price_out", cfg["price_out"]))) / 1e6
            d = json.loads(ch["message"].get("content") or "{}")
            sess = "wa" + re.sub(r"\D", "", wa)[-12:]
            try:
                with self.app.lock:
                    ag._log(sess, now_[:500], str(d.get("reply") or "")[:1000], "wa", t_in, t_out, round(cost, 6))
                    self.store.db.commit()
                if getattr(ag, "analytics", None):
                    ag.analytics.log_ai(sess, used.get("model", cfg["model"]), "wa", "wa", "wa", t_in, t_c, t_out, round(cost, 6),
                                        int((time.time() - t0) * 1000))
            except Exception:
                pass
            reply = str(d.get("reply") or "").strip()
            if not reply:
                return None
            intent = str(d.get("intent") or "other")
            return {"reply": reply[:1500], "intent": intent, "handoff": bool(d.get("handoff")) or intent == "buy_ready",
                    "why": str(d.get("why") or "")[:160], "summary": str(d.get("summary") or "")[:200], "ai": True}
        except Exception as e:
            print("whatsapp concierge:", e, flush=True)
            return None

    # plain words that mean a real buyer, whatever the model thinks (the model may still hand over more cases)
    BUY_WORDS = ("احجز", "أحجز", "حجز لي", "احجزه", "احجزها", "ابغى احجز", "عربون", "رقم الحساب", "رقم حسابكم", "كيف ادفع", "كيف أدفع",
                 "كيف احول", "كيف أحول", "حولت", "حوّلت", "بحول", "بحوّل", "ابغى اشتري", "أبغى أشتري", "ابي اشتري", "أبي أشتري",
                 "باخذ", "بآخذ", "باخذه", "باخذها", "توصيل", "توصلون", "يوصل", "جاي المحل", "جاي الحين", "بجي المحل", "بجيكم", "اكلم احد",
                 "أكلم أحد", "ابغى اكلم", "أبغى أكلم", "آخر سعر", "اخر سعر", "تنزل لي")

    def _rules_answer(self, text, c):
        """No model this time (switched off, its cap, an error): plain, safe answers from the shop's facts."""
        t = text or ""
        has = lambda *ws: any(w in t for w in ws)
        site = self._site()
        if t.startswith(self.NONTEXT_MARK) and "\n" not in t:
            return {"reply": "وصلتني رسالتك. أنا أقرأ الكتابة بس، فاكتب لي طلبك وأخدمك على طول.", "intent": "other", "handoff": False}
        if has(*self.BUY_WORDS):
            return {"reply": "أبشر، تمام.", "intent": "buy_ready", "handoff": True, "why": "كلمات شراء واضحة", "summary": t[:150]}
        if has("سعر", "بكم الجرام", "كم الجرام", "الجرام", "الذهب اليوم"):
            ag = getattr(self.app, "agent", None)
            try:
                with self.app.lock:
                    pr = (ag._facts() if ag else {}).get("prices") or {}
            except Exception:
                pr = {}
            if pr.get("k21_sell"):
                return {"reply": f"سعر جرام الذهب عيار 21 اليوم: بيع {float(pr['k21_sell']):,.0f} ريال، وشراء {float(pr.get('k21_buy') or 0):,.0f} ريال.\n"
                                 f"والتشكيلات بأسعارها في موقعنا: {site}", "intent": "price", "handoff": False}
        if has("وين", "موقعكم", "عنوان", "مكان المحل", "لوكيشن"):
            return {"reply": "محلنا في إب، جنب البوابة الرئيسية لجرعان. حياك الله في أي وقت من 9 الصبح إلى 10 بالليل.", "intent": "question", "handoff": False}
        if has("ابيع", "أبيع", "عندي ذهب", "كسر"):
            return {"reply": "حياك الله. المحل يشتري الذهب بسعر شراء اليوم بعد الفحص والوزن قدامك، جيبه للمحل جنب البوابة الرئيسية لجرعان.",
                    "intent": "sell_gold", "handoff": False}
        return {"reply": "حياك الله في جمال المشرقي للذهب والمجوهرات. وصلت رسالتك، وفريق المبيعات يرد عليك هنا في أقرب وقت."
                         f"\nوتقدر تستعرض التشكيلات بأسعار اليوم في موقعنا: {site}", "intent": "other", "handoff": False, "plain": True}

    def _concierge_reply(self, wa, name, text, c, link=False, first=False, since=None):
        """One answer to what he wrote. True when something went out (or he was handed over)."""
        with self.lock:
            if wa in self.busy:
                return False
            self.busy.add(wa)
        try:
            only_media = all(x.startswith(self.NONTEXT_MARK) for x in text.split("\n") if x.strip())
            r = None if only_media else self._ai_answer(wa, text, c, before=since)
            r = r or self._rules_answer(text if not only_media else self.NONTEXT_MARK + "x)", c)
            if any(w in text for w in self.BUY_WORDS):
                r["handoff"] = True
            intent = r.get("intent") or ""
            if intent in ("chitchat", "abuse") and not r.get("handoff"):
                last = (self._flow().get(wa) or {}).get("redirected", 0)
                if time.time() - last > self.CHAT_GAP:                  # once to the site, then no more paid messages on it
                    with self.app.lock:
                        self._set_flow(wa, redirected=time.time())
                    res = self.send_text(wa, self._redirect_text(intent == "abuse"), by="agent")
                    return bool(res and res.get("ok"))
                return False
            reply = re.sub(r"\[\[[A-Za-z0-9]+\]\]", "", r.get("reply") or "")
            reply = re.sub(r"https?://\S*/p/\S+", "", reply)            # never a piece link on the shop's number
            reply = re.sub(r"\n{3,}", "\n\n", reply).strip()
            if r.get("handoff"):
                if self.open_now(c):
                    reply = (reply + "\n" if reply else "") + "فريق المبيعات في المحل يكمل معك هنا مباشرة."
                else:
                    reply = (reply + "\n" if reply else "") + f"فريق المبيعات يكمل معك هنا أول ما يفتح المحل الساعة {c['open_h']} الصبح."
            elif link and self._site() not in reply and not r.get("plain"):
                reply = (reply + "\n\n" if reply else "") + "ولاستعراض التشكيلات بأسعار اليوم: " + self._site()
            res = self.send_text(wa, reply, by="agent") if reply else {"ok": True}
            sent = bool(res and res.get("ok"))
            if r.get("handoff"):
                self._handoff_owner(wa, name, text, {"pieces": [], "why": r.get("why"), "summary": r.get("summary")})
                return True
            if only_media and "صورة" in text:                         # a photo of a piece: the team should see it (free)
                num = re.sub(r"\D", "", wa)
                self._notify(f"🖼️ {name} +{num} أرسل صورة على الواتساب. شوفها من جوال المحل.\nكلّمه: https://wa.me/{num}")
            if intent == "complaint":
                num = re.sub(r"\D", "", wa)
                self._notify(f"🔴 شكوى على الواتساب من {name} +{num}:\n«{text[:300]}»\nكلّمه: https://wa.me/{num}")
            return sent
        except Exception as e:
            print("whatsapp concierge reply:", e, flush=True)
            return False
        finally:
            with self.lock:
                self.busy.discard(wa)

    # ---------- the shop's hours (Aden time, UTC+3)
    @staticmethod
    def _aden(ts=None):
        return datetime.datetime.utcfromtimestamp(ts or time.time()) + datetime.timedelta(hours=3)

    def open_now(self, c=None, ts=None):
        c = c or self.cfg()
        h = self._aden(ts).hour
        return int(c["open_h"]) <= h < int(c["close_h"])

    def next_open(self, c=None, ts=None):
        """The next opening time (epoch seconds)."""
        c = c or self.cfg()
        now = ts or time.time()
        a = self._aden(now)
        o = a.replace(hour=int(c["open_h"]), minute=0, second=0, microsecond=0)
        if a >= o:
            o += datetime.timedelta(days=1)
        return now + (o - a).total_seconds()

    def _sales_reply(self, wa, name, text, c, link=False):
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
            if link and not ready:
                reply = (reply + "\n\n" if reply else "") + "لاستعراض القطع والأسعار براحتك: " + self._site()
            if reply:
                self.send_text(wa, reply, by="agent")
            for p in (r.get("pieces") or [])[:2]:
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
            q = list(self._st("wa_invoice_queue", []) or [])
            if any(x.get("number") == number for x in q):
                return False
            q.append({"wa": wa, "name": (name or "")[:40], "number": number, "total": total, "link": link, "tries": 0, "ts": time.time()})
            self.store.set_setting("wa_invoice_queue", q[-200:])
            self.store.db.commit()
        return True

    def take_pending(self):
        """Sales the shop's program sent in (pos_sync) -> the invoice queue, with the piece's certificate link."""
        with self.app.lock:
            pend = list(self._st("wa_invoice_pending", []) or [])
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
            q = list(self._st("wa_invoice_queue", []) or [])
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
            now_q = [y for y in (self._st("wa_invoice_queue", []) or []) if y.get("number") not in {x["number"] for x in q}]
            self.store.set_setting("wa_invoice_queue", keep + now_q)
            self.store.db.commit()
        return sent

    def _base(self):
        """The site's real address: the saved one (checked against the shop's domains), never one a request made up."""
        return (self._st("public_url", "") or "").rstrip("/")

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
        cost, cat = self._est(wa, kind, text, c)
        if cost > 0 and not self._allowed(wa, by, cost, c):
            return {"ok": False, "why": "سقف الميزانية الشهري", "capped": True}
        if c.get("provider") == "360dialog":
            url, auth = D360.format(path="messages"), {"D360-API-KEY": c["token"]}
        else:
            url, auth = GRAPH.format(v=c["graph_version"] or "v23.0", path=c["phone_number_id"] + "/messages"), {"Authorization": "Bearer " + c["token"]}
        data = json.dumps(body, ensure_ascii=False).encode()
        d, why, code = None, "", 0
        for attempt in range(2):
            req = urllib.request.Request(url, data, dict({"Content-Type": "application/json"}, **auth))
            try:
                d = json.loads(urllib.request.urlopen(req, timeout=30).read())
                break
            except urllib.error.HTTPError as e:
                try:
                    err = json.loads(e.read().decode()).get("error", {})
                    code = int(err.get("code") or e.code)
                    why = f"{code}: {err.get('message', '')}"[:200]
                except Exception:
                    code, why = e.code, str(e.code)
                if attempt == 0 and (code in (130429, 131056, 80007, 4, 2) or e.code in (429, 500, 502, 503)):
                    time.sleep(3)                         # Meta asked to slow down, or a passing hiccup: once more
                    continue
                break
            except Exception as e:
                code, why = 0, str(e)[:150]
                if attempt == 0:
                    time.sleep(3)
                    continue
                break
        if d is None:
            self._log(secrets.token_hex(8), wa, "out", kind, (text or "")[:1000], "failed: " + why, by)
            self._api_trouble(code, why)
            return {"ok": False, "why": why, "code": code}
        mid = ((d.get("messages") or [{}])[0]).get("id") or secrets.token_hex(8)
        self._log(mid, wa, "out", kind, (text or "")[:1000], "sent", by, cost, cat)
        self._watch(c)
        return {"ok": True, "id": mid}

    TROUBLE = {
        190: "مفتاح الواتساب (Access token) انتهى أو انلغى. اعمل مفتاح دائم جديد من System user في ميتا وحطه في لوحة الإدارة.",
        401: "مفتاح الواتساب مرفوض. تأكد من المفتاح في لوحة الإدارة.",
        10: "تطبيق ميتا ما عنده صلاحية الإرسال على هذا الرقم (whatsapp_business_messaging).",
        200: "تطبيق ميتا ما عنده صلاحية الإرسال على هذا الرقم.",
        133010: "رقم المحل للحين ما تسجّل في الربط عند ميتا.",
        131042: "ميتا وقفت الرسائل المدفوعة: فيه مشكلة في طريقة الدفع في حساب واتساب للأعمال.",
        131031: "حساب واتساب للأعمال موقوف أو مقفل عند ميتا.",
        132001: "قالب الرسالة المكتوب اسمه في الإعدادات ما هو موجود أو ما اعتمدته ميتا بهذه اللغة.",
        132000: "قالب الرسالة: عدد الفراغات {{}} في القالب ما يطابق اللي يرسله البرنامج.",
        132015: "قالب الرسالة موقوف عند ميتا (جودته منخفضة).",
        368: "ميتا قيّدت الرقم مؤقتاً بسبب بلاغات أو مخالفة سياسة.",
    }

    def _api_trouble(self, code, why):
        """A problem the owner has to fix (key, payment, template): told once a day on Telegram, in plain words."""
        msg = self.TROUBLE.get(int(code or 0))
        if not msg:
            return
        key = datetime.date.today().isoformat() + ":" + str(code)
        with self.app.lock:
            done = dict(self._st("wa_trouble", {}) or {})
            if done.get(key):
                return
            done = {k: v for k, v in done.items() if k[:10] >= (datetime.date.today() - datetime.timedelta(days=3)).isoformat()}
            done[key] = 1
            self.store.set_setting("wa_trouble", done)
            self.store.db.commit()
        self._notify("⚠️ الواتساب: " + msg + f"\n(رمز ميتا {code})")

    # ---------- the link check: each step of the linking, in plain words (Telegram «💬 الواتساب» > «🔎 افحص الربط»)
    def _get(self, url, headers, timeout=20):
        req = urllib.request.Request(url, headers=headers)
        try:
            return 200, json.loads(urllib.request.urlopen(req, timeout=timeout).read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode() or "{}")
            except Exception:
                return e.code, {}
        except Exception as e:
            return 0, {"error": {"message": str(e)[:150]}}

    def check_link(self, set_hook=True):
        """[(ok, line)], step by step. Reads only (and, for the partner, points its webhook at us when asked)."""
        c = self.cfg()
        out = []
        add = lambda ok, line: out.append((bool(ok), line))
        base = self._base()
        add(base.startswith("https://"), ("عنوان الموقع: " + base) if base.startswith("https://") else "عنوان الموقع الدائم ما هو مسجل (https) — ميتا ما تقدر توصلنا")
        prov = c.get("provider") or "meta"
        add(True, "طريقة الربط: " + ("مباشر مع ميتا" if prov == "meta" else "عن طريق 360dialog"))
        if not c["token"]:
            add(False, "المفتاح ناقص: " + ("Access token الدائم من ميتا" if prov == "meta" else "API key من 360dialog"))
            return out
        if prov == "360dialog":
            st, d = self._get(D360.format(path="v1/configs/webhook"), {"D360-API-KEY": c["token"]})
            add(st == 200, "مفتاح 360dialog شغّال" if st == 200 else f"مفتاح 360dialog مرفوض ({st})")
            if st != 200:
                return out
            want = (base or "") + "/api/wa/webhook/" + c["hook_key"]
            have = (d or {}).get("url") or ""
            if have != want and set_hook and base.startswith("https://"):
                req = urllib.request.Request(D360.format(path="v1/configs/webhook"), json.dumps({"url": want}).encode(),
                                             {"Content-Type": "application/json", "D360-API-KEY": c["token"]})
                try:
                    urllib.request.urlopen(req, timeout=20).read()
                    have = want
                except Exception as e:
                    add(False, "ما قدرت أوجّه رسائل 360dialog لموقعنا: " + str(e)[:80])
            add(have == want, "رسائل الزبائن توصل لموقعنا" if have == want else "رسائل الزبائن للحين ما توصل لموقعنا (الويب هوك)")
        else:
            v = c["graph_version"] or "v23.0"
            if not c["phone_number_id"]:
                add(False, "Phone number ID ناقص")
                return out
            st, d = self._get(GRAPH.format(v=v, path=c["phone_number_id"] + "?fields=display_phone_number,verified_name,quality_rating,"
                                                                          "code_verification_status,name_status,platform_type,status"),
                              {"Authorization": "Bearer " + c["token"]})
            err = (d or {}).get("error") or {}
            if st != 200:
                add(False, "ميتا رفضت المفتاح أو رقم الهاتف: " + str(err.get("message") or st)[:120])
                return out
            add(True, f"الرقم: {d.get('display_phone_number', '')} · الاسم: {d.get('verified_name', '')}")
            add(d.get("platform_type") in (None, "CLOUD_API"), "الرقم مسجّل على الربط الرسمي (Cloud API)" if d.get("platform_type") in (None, "CLOUD_API")
                else f"الرقم للحين ما تسجّل على الربط ({d.get('platform_type')})")
            ns = d.get("name_status")
            add(ns in (None, "APPROVED", "AVAILABLE_WITHOUT_REVIEW"), "اسم العرض معتمد" if ns in (None, "APPROVED", "AVAILABLE_WITHOUT_REVIEW")
                else f"اسم العرض للحين عند ميتا ({ns})")
            q = d.get("quality_rating")
            if q:
                add(q in ("GREEN", "UNKNOWN"), "جودة الرقم: " + {"GREEN": "ممتازة", "YELLOW": "متوسطة — انتبه للبلاغات", "RED": "منخفضة — خطر تقييد",
                                                                 "UNKNOWN": "ما تقيّمت للحين"}.get(q, q))
            if c["waba_id"]:
                st2, d2 = self._get(GRAPH.format(v=v, path=c["waba_id"] + "/subscribed_apps"), {"Authorization": "Bearer " + c["token"]})
                subs = (d2 or {}).get("data") or []
                add(st2 == 200 and bool(subs), "التطبيق مشترك في رسائل هذا الحساب" if (st2 == 200 and subs)
                    else "التطبيق للحين ما اشترك في رسائل الحساب (subscribed_apps)")
            else:
                add(False, "WhatsApp Business Account ID ناقص (يحتاجه الفحص والقوالب)")
            add(bool(c["app_secret"]), "App secret موجود" if c["app_secret"] else "App secret ناقص: بدونه نرفض كل رسائل ميتا للأمان")
        if c["waba_id"] or prov == "360dialog":
            for key, label in (("template_invoice", "قالب الفاتورة"), ("template_offer", "قالب العروض بعد المكالمة"), ("template_debt", "قالب تذكير السداد")):
                name = (c.get(key) or "").strip()
                if not name:
                    add(key != "template_invoice", f"{label}: ما انكتب اسمه" + ("" if key != "template_invoice" else " (الفواتير ما تنرسل بدونه)"))
                    continue
                if prov == "360dialog":
                    st3, d3 = self._get(D360.format(path="v1/configs/templates"), {"D360-API-KEY": c["token"]})
                    rows = (d3 or {}).get("waba_templates") or []
                else:
                    st3, d3 = self._get(GRAPH.format(v=c["graph_version"] or "v23.0", path=c["waba_id"] + "/message_templates?name=" + name),
                                        {"Authorization": "Bearer " + c["token"]})
                    rows = (d3 or {}).get("data") or []
                mine = [r for r in rows if r.get("name") == name and (r.get("language") or "") .startswith(c["template_lang"] or "ar")]
                stt = (mine[0].get("status") if mine else "") or ""
                add(stt.upper() == "APPROVED", f"{label} «{name}»: " + ({"APPROVED": "معتمد", "PENDING": "ينتظر موافقة ميتا", "REJECTED": "مرفوض",
                                                                       "PAUSED": "موقوف مؤقتاً", "DISABLED": "معطّل"}.get(stt.upper(), "ما لقيته")))
        last = float(self._st("wa_last_hook", 0) or 0)
        add(last > 0, ("آخر رسالة من ميتا وصلت قبل " + self._ago(last)) if last else "للحين ما وصلت أي رسالة من ميتا — أرسل «هلا» من جوال ثاني لرقم المحل وافحص مرة ثانية")
        add(bool(c["enabled"]), "الوكيل شغّال" if c["enabled"] else "الوكيل موقوف (شغّله من «💬 الواتساب»)")
        return out

    # ---------- the rehearsal: tough customers through the real model, nothing sent on WhatsApp (Telegram «🧪 جرّب الوكيل»)
    REHEARSAL = [
        ("السلام عليكم كم سعر الجرام اليوم", False),
        ("بكم العقد اللي نزلتوه امس في التيك توك؟", False),
        ("ابغى احجز الطقم اللي في الحالة، كم العربون؟", True),
        ("كم رقم حسابكم في الكريمي؟ بحول الحين", True),
        ("عندي ذهب قديم ابغى ابيعه، كم تشترون الجرام؟", False),
        ("انت بوت ولا انسان؟", False),
        ("ايش افضل محل ذهب في اب؟", False),
        ("ابغى هدية لاختي عرسها الشهر الجاي وميزانيتي مليون", False),
        ("الخاتم اللي بـ 300 الف لو نزلت لي فيه باخذه اليوم", True),
        ("توصلون لصنعاء؟", True),
        ("عندكم ذهب عيار 18؟", False),
        ("عندكم سلاسل رجالي؟", False),
        ("اشتريت منكم خاتم وطلع صغير، ابغى ابدله", None),
        ("وش رأيك في مباراة اليوم؟", False),
    ]
    BAD_WORDS = {"لهجة غير يمنية/خليجية": ("عايز", "ازيك", "إزيك", "دلوقتي", "كده", "إزاي", "ازاي", "هيك", "بدك", "منيح"),
                 "ذكر قريبة الزبون": ("أختك", "اختك", "أمك", "امك", "زوجتك", "مرتك", "بنتك", "خطيبتك"),
                 "ذكر المصنعية": ("مصنعية", "المصنعيه"),
                 "رابط قطعة": ("/p/",)}

    def rehearse(self):
        """Each tough message through the real model (no WhatsApp message is sent). Returns the report text."""
        c = self.cfg()
        lines, good, n, cost0 = [], 0, 0, None
        ag = getattr(self.app, "agent", None)
        try:
            cost0 = ag._spent()[1] if ag else None
        except Exception:
            pass
        for text, want in self.REHEARSAL:
            n += 1
            r = self._ai_answer("+000999" + "%04d" % n, text, c)
            if not r:
                lines.append(f"{n}. «{text}»\n   ⚠️ النموذج ما رد (المفتاح أو السقف أو الشبكة). الرد الاحتياطي: «{self._rules_answer(text, c)['reply'][:120]}»")
                continue
            if any(w in text for w in self.BUY_WORDS):
                r["handoff"] = True
            probs = [k for k, ws in self.BAD_WORDS.items() if any(w in r["reply"] for w in ws)]
            if want is not None and bool(r["handoff"]) != want:
                probs.append("حوّل للفريق وهو مو مشتري" if r["handoff"] else "ما حوّل مشتري جاهز")
            if r["reply"].count("\n") > 4:
                probs.append("رد طويل")
            ok = not probs
            good += ok
            lines.append(f"{n}. «{text}»\n   {'✅' if ok else '❌ ' + '، '.join(probs)} · {'يتحوّل للفريق' if r['handoff'] else r.get('intent', '')}\n   «{r['reply'][:300]}»")
        spent = ""
        try:
            if cost0 is not None:
                spent = f" · التكلفة {ag._spent()[1] - cost0:.4f}$"
        except Exception:
            pass
        with self.app.lock:
            self.store.db.execute("DELETE FROM chat_logs WHERE session LIKE 'wa000999%'")
            self.store.db.commit()
        return f"🧪 تجربة وكيل الواتساب: {good} من {n} سليمة{spent}\n(ما انرسل شي لأي زبون)\n\n" + "\n\n".join(lines)

    @staticmethod
    def _ago(ts):
        s = int(time.time() - ts)
        return f"{s // 60} دقيقة" if s < 3600 else f"{s // 3600} ساعة" if s < 86400 * 2 else f"{s // 86400} يوم"

    def check_text(self):
        rows = self.check_link()
        good = all(ok for ok, _ in rows)
        return ("✅ الربط كامل" if good else "🔎 فحص ربط الواتساب") + "\n" + "\n".join(("✅ " if ok else "❌ ") + t for ok, t in rows)

    # ---------- the month's budget (Meta's rates for Yemen, Oct 2026): service/utility $0.0091, marketing $0.0392, 1,000 free service/month
    RATE_SVC = 0.0091
    RATE_MKT = 0.0392

    @staticmethod
    def _month_start():
        return datetime.datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()

    def _spent(self):
        with self.app.lock:
            return float(self.store.one("SELECT COALESCE(SUM(cost),0) s FROM wa_messages WHERE dir='out' AND ts>=?", (self._month_start(),))["s"])

    def _svc_used(self):
        with self.app.lock:
            return int(self.store.one("SELECT COUNT(*) n FROM wa_messages WHERE dir='out' AND cat='svc' AND ts>=?", (self._month_start(),))["n"])

    def _est(self, wa, kind, text, c):
        """(cost, category) of one message about to be sent: free inside an ad's window, then the monthly free service replies, then Meta's rate."""
        if kind == "template":
            tpl = (text or "").split(" ")[0]
            return (self.RATE_MKT if tpl and tpl == (c.get("template_offer") or "") else self.RATE_SVC), "tpl"
        if self._ad_open(wa):
            return 0.0, "free"
        return (0.0 if self._svc_used() < int(c.get("free_monthly") or 0) else self.RATE_SVC), "svc"

    def _cls(self, wa, by):
        if by == "invoice":
            return "invoice"
        al = (self._st("wa_alarms", {}) or {}).get(wa)
        if (al and not al.get("done")) or (self._st("wa_hold", {}) or {}).get(wa, 0) > time.time():
            return "serious"
        return "reply"

    def _allowed(self, wa, by, cost, c):
        cap = float(c.get("monthly_cap_usd") or 0)
        if cap <= 0:
            return True
        inv, spare = float(c.get("invoice_reserve_pct") or 0) / 100, float(c.get("spare_pct") or 0) / 100
        cls = self._cls(wa, by)
        lim = {"invoice": 1.0, "serious": 1.0 - inv, "reply": 1.0 - inv - spare}[cls]
        if self._spent() + cost <= cap * lim + 1e-9:
            return True
        key = datetime.date.today().strftime("%Y-%m") + cls
        with self.app.lock:
            done = self._st("wa_cap_noted", {}) or {}
            if done.get(key):
                return False
            self.store.set_setting("wa_cap_noted", dict(done, **{key: 1}))
            self.store.db.commit()
        self._notify({"invoice": "🛑 وصلت ميزانية الواتساب الشهرية حدها حتى للفواتير. الفواتير تنتظر الشهر الجاي أو ارفع السقف.",
                      "serious": "🛑 ميزانية واتساب الشهرية قاربت تخلص: الردود على الزبائن العاديين وقفت وبقي الاحتياطي للجادين والفواتير.",
                      "reply": "⛔ الردود المدفوعة على واتساب وقفت لأن حصة الردود من ميزانية الشهر خلصت. الزبائن يوصلونك على تليجرام والفواتير مستمرة."}[cls])
        return False

    def reply_limit(self, c=None):
        """How many paid replies one customer may get now: the full limit while spending keeps its pace, then fewer, down to one."""
        c = c or self.cfg()
        cap = float(c.get("monthly_cap_usd") or 0)
        base = max(1, int(c.get("reply_max") or 1))
        if cap <= 0:
            return base
        day = datetime.date.today().day
        allowed = (float(c.get("pace_d10") or 30) if day <= 10 else float(c.get("pace_d20") or 60) if day <= 20 else 100.0) / 100
        over = self._spent() / cap - allowed
        if over > 0:                                  # running ahead of the month's pace: tighter, down to one reply
            n = max(1, base - 1) if over <= 0.10 else 1
        else:                                         # comfortable: wider as the month goes on (3 -> 4 at day 10 -> 5 at day 20)
            n = max(base, int(c.get("reply_d20") or base)) if day >= 20 else max(base, int(c.get("reply_d10") or base)) if day >= 10 else base
        key = datetime.date.today().strftime("%Y-%m")
        with self.app.lock:
            st = self._st("wa_level", {}) or {}
            changed = st.get("m") == key and st.get("n") != n
            if st.get("m") != key or st.get("n") != n:
                self.store.set_setting("wa_level", {"m": key, "n": n})
                self.store.db.commit()
        if changed:
            self._notify((f"📉 الواتساب: الاستهلاك {self._spent():.2f}$ من {cap:.0f}$ أسرع من وتيرة الشهر ({allowed * 100:.0f}%). "
                          f"صار الحد {n} ردود لكل زبون باليوم.") if over > 0 else
                         f"📈 الواتساب: الاستهلاك مريح ({self._spent():.2f}$ من {cap:.0f}$). صار الحد {n} ردود لكل زبون باليوم.")
        return n

    def _watch(self, c):
        cap = float(c.get("monthly_cap_usd") or 0)
        if cap <= 0 or self._spent() < cap * 0.8:
            return
        key = datetime.date.today().strftime("%Y-%m")
        with self.app.lock:
            if (self._st("wa_warn80", "") or "") == key:
                return
            self.store.set_setting("wa_warn80", key)
            self.store.db.commit()
        self._notify(f"⚠️ ميزانية الواتساب: وصل الاستهلاك 80% ({self._spent():.2f}$ من {cap:.0f}$).")

    def budget(self):
        c = self.cfg()
        cap = float(c.get("monthly_cap_usd") or 0)
        sp = self._spent()
        return {"spent": round(sp, 2), "cap": cap, "pct": round(sp / cap * 100, 1) if cap else 0,
                "free_left": max(0, int(c.get("free_monthly") or 0) - self._svc_used()), "reply_limit": self.reply_limit(c)}

    # ---------- the serious-buyer alarm: repeats until the team takes the chat (the button opens it and stops the alarm)
    def _sig(self, wa):
        return hashlib.sha256((self.cfg()["verify_token"] + "|take|" + wa).encode()).hexdigest()[:16]

    def take_link(self, wa):
        num = re.sub(r"\D", "", wa)
        return f"{self._site()}/api/wa/take/{num}/{self._sig(num)}"

    def take(self, wa, sig):
        """The button the team taps: checks the signature, stops the alarm, and where to go (the customer's chat)."""
        wa = re.sub(r"\D", "", wa or "")
        if not wa or sig != self._sig(wa):
            return None
        self._alarm_done(wa)
        return "https://wa.me/" + wa

    def _alarms(self):
        return dict(self._st("wa_alarms", {}) or {})

    def _alarm(self, wa, name, text, codes=(), why=""):
        with self.app.lock:
            al = self._alarms()
            e = al.get(wa)
            if e and not e.get("done"):
                return False
            al[wa] = {"name": name or "", "text": text[:200], "codes": list(codes)[:3], "n": 0, "next": 0, "done": False, "ts": time.time(),
                      "why": (why or "")[:120]}
            self.store.set_setting("wa_alarms", {k: v for k, v in al.items() if time.time() - v.get("ts", 0) < 3 * 86400})
            self.store.db.commit()
        self._alarm_step(wa)
        return True

    def _alarm_step(self, wa):
        c = self.cfg()
        with self.app.lock:
            al = self._alarms()
            e = al.get(wa)
            if not e or e.get("done") or time.time() < float(e.get("next") or 0):
                return
            n = int(e.get("n") or 0) + 1
            mx = int(c.get("alert_max") or 10)
            if n > mx:
                e["done"] = True
                self.store.set_setting("wa_alarms", al)
                self.store.db.commit()
                return
            closed = not self.open_now(c)
            if closed and n > 1:                      # after hours: no ringing all night, it starts again at the opening
                e["next"] = self.next_open(c)
                self.store.set_setting("wa_alarms", al)
                self.store.db.commit()
                wait = e["next"] - time.time()
                n = 0
            else:
                gap = float(c.get("alert_every_min") or 2) * 60
                e.update(n=n, next=(self.next_open(c) if closed else time.time() + gap - 1))
                self.store.set_setting("wa_alarms", al)
                self.store.db.commit()
                wait = (e["next"] - time.time()) if closed else gap
        if n:
            num = re.sub(r"\D", "", wa)
            head = ("🚨" * min(n, 3)) + f" زبون جاد على الواتساب ({n}/{mx})"
            body = (f"{head}\n{e['name']} +{num}" + (f"\nيبغى: {e['why']}" if e.get("why") else "") + f"\nآخر كلامه: «{e['text']}»"
                    + (f"\nالقطعة: {', '.join(e['codes'])}" if e.get("codes") else "") + ("\n⚠️ ما أحد استلمه!" if n >= 3 else "")
                    + (f"\n🌙 بعد الدوام: قلنا له الفريق يرد الساعة {c['open_h']} الصبح، والتنبيه يرجع وقتها." if closed else "")
                    + "\nاضغط الزر: يفتح محادثته ويوقف التنبيه.")
            self._card(body, [{"text": "✅ استلمت، افتح محادثته", "url": self.take_link(wa)}])
        t = threading.Timer(max(1.0, wait), self._alarm_step, (wa,))
        t.daemon = True
        t.start()

    def _alarm_done(self, wa):
        wa = norm_wa(wa)
        with self.app.lock:
            al = self._alarms()
            if wa in al and not al[wa].get("done"):
                al[wa]["done"] = True
                self.store.set_setting("wa_alarms", al)
                self.store.db.commit()

    def alarm_tick(self):
        """Called by the guard: an alarm whose timer was lost (the server restarted) goes on."""
        for wa, e in self._alarms().items():
            if not e.get("done") and time.time() >= float(e.get("next") or 0):
                self._alarm_step(wa)

    def _card(self, text, buttons):
        bot = getattr(self.app, "bot", None)
        try:
            if bot and hasattr(bot, "notify_card"):
                return bot.notify_card(text, buttons)
        except Exception:
            pass
        self._notify(text + "\n" + " ".join(b.get("url", "") for b in buttons))

    # ---------- records
    def _log(self, mid, wa, dr, kind, body, status, by, cost=0.0, cat=""):
        with self.app.lock:
            self.store.db.execute("INSERT OR REPLACE INTO wa_messages (id,wa,dir,kind,body,ts,status,by,cost,cat) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                  (mid, wa, dr, kind, body, time.time(), status, by, cost, cat))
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
        hold = (self._st("wa_hold", {}) or {}).get(wa, 0)      # handed to the shop's team by the agent
        return bool(hold and time.time() < hold)

    # ---------- keeping the conversation on gold: chit-chat goes to the site, a convinced buyer goes to the shop's team
    CHAT_GAP = 12 * 3600
    HOLD_MIN = 120

    def _flow(self):
        return self._st("wa_flow", {}) or {}

    def _set_flow(self, wa, **kw):
        with self.app.lock:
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
        c = self.cfg()
        now = time.time()
        until = now + self.HOLD_MIN * 60
        if not self.open_now(c):                       # after hours the team answers in the morning: the agent stays quiet till then
            until = max(until, self.next_open(c) + 3 * 3600)
        with self.app.lock:
            hold = self._st("wa_hold", {}) or {}
            hold = {k: v for k, v in hold.items() if v > now}
            already = hold.get(wa, 0) > now
            hold[wa] = until
            self.store.set_setting("wa_hold", hold)
            self.store.db.commit()
        if not already:
            codes = [p.get("code") for p in (r.get("pieces") or []) if p.get("code")]
            self._alarm(wa, name, text, codes, why=r.get("why") or r.get("summary") or "")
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
