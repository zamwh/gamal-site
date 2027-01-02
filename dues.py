# -*- coding: utf-8 -*-
"""Reminders for debts with a last day to pay (credit sales made in the shop program).
The program sends its list of open debts with every sync (pos_dues). This file, on the server, does the reminders:
- the day BEFORE the last day: a WhatsApp message to the customer (once, a few tries if WhatsApp refuses);
- ON the last day, from 9 in the morning: one Telegram message to the staff with the list of customers who promised to pay that day,
  each with the amount and the phone number (Telegram makes a number tappable to call) and a WhatsApp button.
Times are Riyadh/Aden time (UTC+3)."""
import datetime, re, time

TZ = 3
MAX_TRIES = 3
WA_TEXT = ("عميلنا العزيز {name}، نود تذكيرك بأن عليك دفعات آخر مهلة لها غداً، والمتبقي عليك {amount} ريال يمني. "
           "الرجاء المسارعة في السداد. جمال المشرقي للذهب والمجوهرات")


def local_now():
    return datetime.datetime.utcnow() + datetime.timedelta(hours=TZ)


def intl(phone):
    """Local Yemeni numbers (7xxxxxxxx / 07xxxxxxxx) -> 9677xxxxxxxx; anything longer is kept as typed."""
    d = re.sub(r"\D", "", phone or "")
    if d.startswith("00"):
        d = d[2:]
    elif d.startswith("0"):
        d = "967" + d[1:]
    elif len(d) == 9:
        d = "967" + d
    return d


def _table(store):
    store.db.execute("""CREATE TABLE IF NOT EXISTS pos_dues (key TEXT PRIMARY KEY, phone TEXT, name TEXT, due TEXT, amount REAL, owed REAL,
                        wa_sent TEXT, wa_tries INTEGER DEFAULT 0, tg_sent TEXT)""")
    have = [r[1] for r in store.db.execute("PRAGMA table_info(pos_dues)").fetchall()]
    for col, typ in (("call_status", "TEXT"), ("call_ts", "TEXT"), ("call_by", "TEXT"), ("follow", "TEXT"), ("nudges", "INTEGER DEFAULT 0"), ("tg_ts", "REAL")):
        if col not in have:
            store.db.execute(f"ALTER TABLE pos_dues ADD COLUMN {col} {typ}")
    store.db.execute("""CREATE TABLE IF NOT EXISTS due_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, phone TEXT, name TEXT, by_user TEXT,
                        outcome TEXT, follow TEXT, owed REAL)""")


def whatsapp_round(app, today=None):
    """Messages for the debts whose last day is tomorrow. Returns how many were sent."""
    store, wa = app.store, getattr(app, "wa", None)
    if not wa:
        return 0
    c = wa.cfg()
    if not wa.ready(c) or not c.get("debt_reminder", True):
        return 0
    today = today or local_now().date()
    tomorrow = (today + datetime.timedelta(days=1)).isoformat()
    with app.lock:
        _table(store)
        rows = store.q("SELECT * FROM pos_dues WHERE due=? AND wa_sent IS NULL AND COALESCE(wa_tries,0)<? AND owed>0.005", (tomorrow, MAX_TRIES))
    sent = 0
    by_phone = {}
    for r in rows:                                   # one message per customer, for all his debts due that day
        by_phone.setdefault(r["phone"], []).append(r)
    for phone, items in by_phone.items():
        name = (items[0]["name"] or "").strip() or "عميلنا"
        owed = max(i["owed"] for i in items)
        amount = f"{owed:,.0f}"
        tpl = (c.get("template_debt") or "").strip()
        res = (wa.send_template(intl(phone), tpl, [name, amount], by="dues") if tpl
               else wa.send_text(intl(phone), WA_TEXT.format(name=name, amount=amount), by="dues"))
        with app.lock:
            for i in items:
                if res.get("ok"):
                    store.db.execute("UPDATE pos_dues SET wa_sent=? WHERE key=?", (today.isoformat(), i["key"]))
                else:
                    store.db.execute("UPDATE pos_dues SET wa_tries=COALESCE(wa_tries,0)+1 WHERE key=?", (i["key"],))
            store.db.commit()
        sent += 1 if res.get("ok") else 0
    return sent


OUTCOMES = {"p1": ("promise", 1, "وعد بالسداد غداً"), "p3": ("promise", 3, "وعد بالسداد بعد 3 أيام"), "p7": ("promise", 7, "وعد بالسداد بعد أسبوع"),
            "paid": ("claimed_paid", 1, "قال إنه سدّد (نتأكد من الكاشير)"), "na": ("noanswer", 1, "لم يستجب، نعيد الاتصال غداً"),
            "bad": ("wrong", 0, "الرقم خاطئ")}


def _epoch(now):
    """Seconds since 1970 of a Riyadh-time clock reading (the real clock when none is given)."""
    return time.time() if now is None else (now - datetime.timedelta(hours=TZ)).replace(tzinfo=datetime.timezone.utc).timestamp()


def _candidates(store, today):
    """The customers to call today: their last day came (or passed) and nobody has written down the result of a call yet,
    or a promised / retry date came. Never the ones whose number was marked wrong."""
    rows = store.q("""SELECT * FROM pos_dues WHERE owed>0.005 AND COALESCE(call_status,'')!='wrong' AND COALESCE(follow, due)<=?
                      ORDER BY owed DESC""", (today,))
    people = {}
    for r in rows:
        p = people.setdefault(r["phone"], {"name": r["name"], "owed": 0.0, "rows": [], "due": r["due"], "status": r["call_status"],
                                           "listed": r["tg_sent"], "nudges": r["nudges"] or 0, "tg_ts": r["tg_ts"] or 0, "call_ts": r["call_ts"] or ""})
        p["owed"] = max(p["owed"], r["owed"]); p["rows"].append(r["key"]); p["due"] = min(p["due"], r["due"])
    return people


def _card(phone, p, today, nudge=False):
    late = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(p["due"])).days
    d = intl(phone)
    t = f"{'⏰ ' if nudge else ''}📞 {p['name'] or 'بدون اسم'}\nالمتبقي: {p['owed']:,.0f} ريال يمني\n📞 +{d}"
    if p["status"] == "claimed_paid":
        t += "\n⚠️ قال إنه سدّد، لكن ما زال عليه في النظام. تأكد منه."
    elif p["status"] == "noanswer":
        t += "\n(لم يستجب آخر مرة)"
    elif late > 0:
        t += f"\n⚠️ متأخر {late} يوم عن موعده ({p['due']})"
    if nudge:
        t += "\nما زال لم تُسجَّل نتيجة الاتصال."
    kb = [[{"text": "📅 وعد غداً", "callback_data": f"dc:p1:{phone}"}, {"text": "📅 3 أيام", "callback_data": f"dc:p3:{phone}"},
           {"text": "📅 أسبوع", "callback_data": f"dc:p7:{phone}"}],
          [{"text": "✅ قال سدّد", "callback_data": f"dc:paid:{phone}"}, {"text": "📵 لم يستجب", "callback_data": f"dc:na:{phone}"},
           {"text": "❌ رقم خاطئ", "callback_data": f"dc:bad:{phone}"}],
          [{"text": "💬 واتساب", "url": f"https://wa.me/{d}"}]]
    return t, kb


def _chats(app):
    import telegram_bot
    with app.lock:
        c = telegram_bot.cfg(app.store)
    token = (c.get("token") or "").strip()
    chats = [ch for ch in (c.get("staff") or {}) if ch not in (c.get("muted") or [])]
    return (token, chats) if token and c.get("enabled", True) and chats else (None, [])


def telegram_round(app, now=None):
    """The call list (from 9 am): one card per customer with buttons for the result of the call, once a day per customer.
    The call is not finished until somebody taps a result: the card comes back as a nudge, and next morning as overdue. Returns the customers listed."""
    bot = getattr(app, "bot", None)
    if not bot:
        return 0
    ts0 = _epoch(now)
    now = now or local_now()
    if now.hour < 9:
        return 0
    today = now.date().isoformat()
    store = app.store
    with app.lock:
        _table(store)
        people = {k: v for k, v in _candidates(store, today).items() if not v["listed"] or v["listed"] < today}
    token, chats = _chats(app)
    if not people or not token:
        return 0
    ok = False
    head = (f"📞 قائمة الاتصال اليوم ({len(people)})\nكل عميل له بطاقة تحتها أزرار. سجّل نتيجة كل اتصال، "
            "ولا ينتهي الاتصال إلا عندما تضغط نتيجته، وإلا أذكّرك بعد ساعات وغداً يظهر متأخر.")
    for ch in chats:
        try:
            bot.call(token, "sendMessage", {"chat_id": ch, "text": head, "disable_web_page_preview": True}); ok = True
        except Exception as e:
            print("dues telegram:", e, flush=True)
        for phone, p in list(people.items())[:30]:
            t, kb = _card(phone, p, today)
            try:
                bot.call(token, "sendMessage", {"chat_id": ch, "text": t, "disable_web_page_preview": True, "reply_markup": {"inline_keyboard": kb}})
            except Exception as e:
                print("dues telegram:", e, flush=True)
    if ok:
        with app.lock:
            for p in people.values():
                for k in p["rows"]:
                    store.db.execute("UPDATE pos_dues SET tg_sent=?, tg_ts=?, nudges=0 WHERE key=?", (today, ts0, k))
            store.db.commit()
        return len(people)
    return 0


def nudge_round(app, now=None):
    """Between noon and 9 pm: the customers listed today whose call has no result yet, every 3 hours, twice at most. Returns how many."""
    bot = getattr(app, "bot", None)
    real = now is None
    now = now or local_now()
    if not bot or not (12 <= now.hour < 21):
        return 0
    today = now.date().isoformat()
    store = app.store
    ts = time.time() if real else (now - datetime.timedelta(hours=TZ)).replace(tzinfo=datetime.timezone.utc).timestamp()
    with app.lock:
        _table(store)
        todo = {k: v for k, v in _candidates(store, today).items()
                if v["listed"] == today and v["nudges"] < 2 and ts - v["tg_ts"] >= 3 * 3600 and not v["call_ts"].startswith(today)}
    token, chats = _chats(app)
    if not todo or not token:
        return 0
    for ch in chats:
        for phone, p in list(todo.items())[:30]:
            t, kb = _card(phone, p, today, nudge=True)
            try:
                bot.call(token, "sendMessage", {"chat_id": ch, "text": t, "disable_web_page_preview": True, "reply_markup": {"inline_keyboard": kb}})
            except Exception as e:
                print("dues nudge:", e, flush=True)
    with app.lock:
        for p in todo.values():
            for k in p["rows"]:
                store.db.execute("UPDATE pos_dues SET nudges=COALESCE(nudges,0)+1, tg_ts=? WHERE key=?", (ts, k))
        store.db.commit()
    return len(todo)


def summary_round(app, now=None):
    """At 9 pm, once: how many calls were confirmed today and who is left."""
    bot = getattr(app, "bot", None)
    now = now or local_now()
    if not bot or now.hour < 21:
        return 0
    today = now.date().isoformat()
    store = app.store
    with app.lock:
        _table(store)
        if store.setting("dues_summary_day", "") == today:
            return 0
        listed = [v for v in _candidates(store, today).values() if v["listed"] == today]
        left = [v for v in listed if not v["call_ts"].startswith(today)]
        done_n = len(listed) - len(left)
    token, chats = _chats(app)
    if not listed or not token:
        return 0
    txt = f"🧾 ملخص الاتصال اليوم: تم تسجيل {done_n} من {len(listed)}."
    if left:
        txt += "\nلم تُسجَّل نتيجتهم:\n" + "\n".join(f"• {v['name'] or 'بدون اسم'} (المتبقي {v['owed']:,.0f})" for v in left) + "\nسيظهرون لك غداً متأخرين."
    for ch in chats:
        try:
            bot.call(token, "sendMessage", {"chat_id": ch, "text": txt})
        except Exception as e:
            print("dues summary:", e, flush=True)
    with app.lock:
        store.set_setting("dues_summary_day", today); store.db.commit()
    return len(left)


def on_callback(app, q, who_name="", today=None):
    """A button under a call card: dc:<result>:<phone>. Returns the text to show in place of the card."""
    parts = (q.get("data") or "").split(":", 2)
    if len(parts) != 3 or parts[1] not in OUTCOMES and parts[1] != "re":
        return None
    act, phone = parts[1], re.sub(r"\D", "", parts[2])
    store = app.store
    today = today or local_now().date().isoformat()
    with app.lock:
        _table(store)
        rows = store.q("SELECT * FROM pos_dues WHERE phone=? ORDER BY due", (phone,))
        if not rows:
            return "هذا العميل لم يبقَ عليه شيء في النظام (أو تحدّثت القائمة)."
        name = rows[0]["name"] or phone
        owed = max(r["owed"] for r in rows)
        if act == "re":
            return {"redo": True, "phone": phone, "name": name, "owed": owed}
        status, days, label = OUTCOMES[act]
        follow = (datetime.date.fromisoformat(today) + datetime.timedelta(days=days)).isoformat() if days else None
        stamp = local_now().strftime("%Y-%m-%d %H:%M")
        for r in rows:
            store.db.execute("UPDATE pos_dues SET call_status=?, call_ts=?, call_by=?, follow=? WHERE key=?", (status, stamp, who_name[:40], follow, r["key"]))
        store.db.execute("INSERT INTO due_calls (ts,phone,name,by_user,outcome,follow,owed) VALUES (?,?,?,?,?,?,?)",
                         (stamp, phone, name, who_name[:40], status, follow, owed))
        store.db.commit()
    line = f"✅ {name}: {label}" + (f" ({follow})" if follow and status == "promise" else "") + f"\nسجّله {who_name or 'الموظف'} {stamp[11:]}"
    if status == "wrong":
        line += "\nصحّح رقمه من العملاء في البرنامج."
    return line


def tick(app):
    n = 0
    try:
        n += whatsapp_round(app)
    except Exception as e:
        print("dues whatsapp:", e, flush=True)
    for fn in (telegram_round, nudge_round, summary_round):
        try:
            n += fn(app)
        except Exception as e:
            print("dues telegram:", e, flush=True)
    return n


def start(app):
    import threading

    def loop():
        time.sleep(45)
        while True:
            import guard
            guard.beat("dues")
            try:
                tick(app)
            except Exception as e:
                print("dues:", e, flush=True)
                guard.report("dues", e)
            time.sleep(300)
    threading.Thread(target=loop, daemon=True).start()
