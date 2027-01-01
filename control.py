# -*- coding: utf-8 -*-
"""Full control of the system from Telegram (section «⚙️ التحكم» in the staff bot), so the owner can run everything
by buttons while away: system status, switches for the customer agent / the voice / the phone calls, the gold price,
the premium-customers list and the calls to them, a backup sent to the chat, and a restart.
No AI here: every button reads or writes the shop database directly. Only linked officials reach it."""
import datetime as dt
import os
import re
import subprocess
import threading
import time

START = time.time()
HERE = os.path.dirname(os.path.abspath(__file__))

# the control menu is grouped by speciality: the main screen shows the groups, each opens its own buttons
GROUPS = [("site", "🌐 الموقع والعملاء", [("🖼️ صور الواجهة", "c:hero"), ("🗂️ صور الأقسام", "c:cats"), ("🌐 زوار الموقع اليوم", "r:web"), ("⭐ العملاء المميزين", "c:vip"), ("🚫 المحظورين من الموقع", "c:bl"), ("🖨️ ظهر الفاتورة للمطبعة", "c:ib")]),
          ("ag", "🤖 الوكيل والمكالمات", [("🤖 وكيل الزبائن", "c:ai"), ("💬 الواتساب", "c:wa"), ("📞 المكالمات", "c:ph"), ("📣 اتصل بالمميزين", "c:call"), ("🧪 جودة الوكيل", "r:qa")]),
          ("of", "👥 المسؤولين والتنبيهات", [("👥 المسؤولين", "s:of"), ("🔔 التنبيهات", "s:al")]),
          ("sys", "🩺 النظام والنسخ", [("📊 حالة النظام", "c:st"), ("💾 نسخة احتياطية", "c:bk"), ("🩺 الدعم الفني", "c:gd"), ("📦 تحديثات البرنامج", "c:up"), ("🧩 الميزات والصوت", "c:ft"), ("🔧 أدوات نادرة", "c:g:adv")]),
          # not on the control screen: opened from another button
          ("pr", "💰 سعر الذهب", [("💰 تحديث سعر الذهب", "c:pr"), ("📣 نشر السعر في القناة", "c:prp"), ("👁️ السعر الحالي", "r:price")]),
          ("adv", "🔧 أدوات نادرة", [("🔄 إعادة تشغيل", "c:rs"), ("🧰 الفني الذكي", "c:tk"), ("🔑 كلمة سر لوحة التحكم", "c:pw"), ("🌐 الدومين", "c:dm"), ("🟢 الوضع الحقيقي / التجربة", "c:lv"), ("💻 الجهاز الحقيقي", "c:lc")])]
MAIN = ("site", "ag", "of", "sys")
OLD = {"im": "site", "ft": "sys", "tr": "adv", "hp": "sys"}      # groups of older messages still in the chats
OPTIONS = [o for _, _, opts in GROUPS for o in opts]       # flat list (tests and the old callers)
INTRO = "⚙️ التحكم: اختر من تحت."
HELP = ("كل شي بالأزرار. وللي يحب الكتابة، هذي أوامر اختيارية:\n"
        "/price 52000 51000  تحديث سعر جرام 21 (البيع ثم الشراء)\n"
        "/vip add الاسم 77xxxxxxx  إضافة عميل مميز\n"
        "/vip del 77xxxxxxx  حذف عميل مميز\n"
        "/vip  قائمة المميزين\n"
        "/call الاسم 77xxxxxxx  اتصال واحد (نزول عادي)\n"
        "/call الاسم 77xxxxxxx قوي  اتصال واحد (نزول قوي)\n"
        "/status  حالة النظام\n"
        "والأزرار في «⚙️ التحكم» تسوي الباقي.")

_bulk = {"running": False, "done": 0, "total": 0, "kind": "", "stop": False}


def _git():
    try:
        out = subprocess.run(["git", "-C", HERE, "log", "-1", "--format=%h %cd", "--date=format:%m-%d %H:%M"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        return out or "?"
    except Exception:
        return "?"


def _on(x):
    return "شغّال ✅" if x else "موقف ⛔"


def kb(app):
    rows = [[(t, "c:g:" + k)] for k, t, _ in GROUPS if k in MAIN]
    n = len(new_devices(app)[0]) + len(new_devices(app)[1])
    rows.insert(0, [("📱 الأجهزة الجديدة" + (" (%d تنتظر)" % n if n else ""), "c:nd")])
    return {"inline_keyboard": [[{"text": t, "callback_data": cb} for t, cb in row] for row in rows]}


def new_devices(app):
    """What waits for a yes: sellers' devices, and laptops that ask to be linked."""
    import desk
    import pos_sync
    with app.lock:
        s = app.store
        w = desk.live(s)["wait"] if desk.on(s) else []
        p = [(k, v) for k, v in pos_sync._pairs(s).items() if v.get("status") == "pending"] if s.mode != "live" else []
    return w, p


def devices_view(app, note=""):
    """📱 The new devices: accepted or refused from Telegram, without going to the laptop."""
    import pos_sync
    w, p = new_devices(app)
    t, rows = "📱 الأجهزة الجديدة\n", []
    for x in w:
        t += "\n🧾 %s · %s\nالرقم على شاشته: %s\n" % (x["who"] or "", x["name"], x["code"])
        rows.append([{"text": "✅ اقبل %s · %s" % (x["who"] or "", x["code"]), "callback_data": "c:dk1:" + x["id"]}, {"text": "❌ ارفض", "callback_data": "c:dk0:" + x["id"]}])
    for k, v in p:
        t += "\n💻 برنامج جديد يطلب الربط: %s\n" % (v.get("name") or "بدون اسم")
        with app.lock:
            rows += pos_sync.pair_card(app.store, k, v)[1]
    if w:
        t += "\nاقبل بس إذا الرقم اللي عند البائع نفس هذا الرقم."
    elif not p:
        t += "\nما فيه جهاز ينتظر. أول ما يدخل بائع من جهاز جديد يوصلك طلبه هنا."
        if not app.store.setting("desks_on"):
            t += "\nكاشير البائعين موقوف الحين، شغّله من «أجهزة البائعين»."
    rows.append([{"text": "🔄 حدّث", "callback_data": "c:nd"}, {"text": "🧾 أجهزة البائعين", "callback_data": "c:dk"}])
    return (note + "\n\n" if note else "") + t, _back(rows)


def group_view(key):
    key = OLD.get(key, key)
    for k, t, opts in GROUPS:
        if k == key:
            rows = [opts[i:i + 2] for i in range(0, len(opts), 2)]
            kbd = [[{"text": a, "callback_data": b} for a, b in row] for row in rows]
            if key == "adv":
                kbd.append([{"text": "↩️ رجوع", "callback_data": "c:g:sys"}])
            return t, _back(kbd)
    return INTRO, _back()


def _back(extra=None):
    rows = list(extra or [])
    rows.append([{"text": "↩️ رجوع للتحكم", "callback_data": "c:menu"}])
    return {"inline_keyboard": rows}


def status(app):
    s = app.store
    ai = s.setting("ai", {}) or {}
    vo = s.setting("voice", {}) or {}
    ph = app.phone.cfg()
    d_ai, m_ai = app.agent._spent()
    try:
        d_vo = app.voice._spent_voice_today()
    except Exception:
        d_vo = 0.0
    today = dt.date.today().isoformat()
    month = dt.date.today().replace(day=1).isoformat()
    pd = s.one("SELECT COALESCE(SUM(cost),0) c, COUNT(*) n FROM phone_calls WHERE day=?", (today,))
    pm = s.one("SELECT COALESCE(SUM(cost),0) c FROM phone_calls WHERE day>=?", (month,))
    p = s.current_prices()
    price = ("{:,.0f} بيع / {:,.0f} شراء · آخر تحديث {}".format(float(p["k21_sell"]), float(p["k21_buy"]), str(p["created_at"])[:16])
             if p else "غير مسجل")
    up = int(time.time() - START)
    vip = s.setting("vip", []) or []
    lines = [
        "🩺 حالة النظام",
        f"النسخة: {_git()} · شغّال من {up // 3600} ساعة و{up % 3600 // 60} دقيقة",
        f"الرابط: {app.public_url or 'غير معروف'}",
        f"وكيل الزبائن: {_on(ai.get('enabled') and ai.get('api_key'))}" + ("" if ai.get("api_key") else " (المفتاح ناقص)"),
        f"الصوت للزبائن: {_on(vo.get('public'))}" + (" · وضع التجربة" if vo.get("test_mode", True) else ""),
        f"المكالمات: {_on(ph.get('enabled'))} · اليوم {pd['n']} من {ph.get('per_day')}",
        "الواتساب: " + (("ما انربط" if not app.wa.ready() else _on(app.wa.cfg().get("enabled"))) if getattr(app, "wa", None) else "غير موجود"),
        f"سعر جرام 21: {price}",
        f"العملاء المميزين: {len(vip)}",
        "",
        "💵 الصرف (دولار):",
        f"الوكيل: اليوم {d_ai:.2f} · الشهر {m_ai:.2f} (السقف {ai.get('daily_cap_usd', '?')} باليوم، {ai.get('monthly_cap_usd', '?')} بالشهر)",
        f"الصوت: اليوم {d_vo:.2f}",
        f"المكالمات: اليوم {float(pd['c']):.2f} · الشهر {float(pm['c']):.2f}",
        f"آخر نسخة احتياطية: {s.setting('last_backup_date', 'ما فيه')}",
    ]
    if _bulk["running"]:
        lines.append(f"📣 اتصال المميزين شغّال: {_bulk['done']} من {_bulk['total']}")
    return "\n".join(lines)


def toggle(app, what):
    """Flip a switch; returns the new state text."""
    s = app.store
    with app.lock:
        if what == "ai":
            c = dict(s.setting("ai", {}) or {})
            c["enabled"] = not c.get("enabled")
            s.set_setting("ai", c)
            on = c["enabled"]
            name = "وكيل الزبائن (الموقع والواتساب)"
        elif what == "vo":
            c = dict(s.setting("voice", {}) or {})
            c["public"] = not c.get("public")
            s.set_setting("voice", c)
            on = c["public"]
            name = "الصوت للزبائن في الموقع"
        elif what == "wa":
            c = dict(s.setting("whatsapp", {}) or {})
            c["enabled"] = not c.get("enabled")
            s.set_setting("whatsapp", c)
            on = c["enabled"]
            name = "وكيل الواتساب"
        else:
            c = dict(s.setting("phone", {}) or {})
            cur = app.phone.cfg().get("enabled", True)
            c["enabled"] = not cur
            s.set_setting("phone", c)
            on = c["enabled"]
            name = "المكالمات"
        s.db.commit()
    return f"{name}: {_on(on)}"


def state_view(app, what):
    s = app.store
    if what == "ai":
        on, name, note = bool((s.setting("ai", {}) or {}).get("enabled")), "🤖 وكيل الزبائن", "يرد على الزبائن في الموقع (والواتساب لما ينربط)."
    elif what == "vo":
        on, name, note = bool((s.setting("voice", {}) or {}).get("public")), "🎙️ الصوت للزبائن", "زر الكلام بالصوت في الموقع للزبائن."
    elif what == "wa":
        wa = getattr(app, "wa", None)
        on = bool(wa and wa.cfg().get("enabled"))
        name = "💬 وكيل الواتساب"
        if not (wa and wa.ready()):
            note = "الواتساب للحين ما انربط. القيم تنحط في لوحة الإدارة ← الإعدادات ← الواتساب."
        else:
            st = wa.stats()
            note = f"يرد على الزبائن في واتساب المحل.\nاليوم: {st['customers_today']} زبون · {st['in_today']} رسالة · {st['out_today']} رد"
    else:
        on, name, note = bool(app.phone.cfg().get("enabled", True)), "📞 المكالمات", "اتصال المستشار بالعملاء المميزين."
    btn = ("⛔ وقّفه" if on else "✅ شغّله")
    rows = [[{"text": btn, "callback_data": "c:t" + what}]]
    if what == "wa" and getattr(app, "wa", None):
        b = app.wa.budget()
        note += f"\nميزانية الشهر: {b['spent']:.2f}$ من {b['cap']:.0f}$ · الحد الحين {b['reply_limit']} ردود لكل زبون"
        rows.append([{"text": "🔎 افحص الربط", "callback_data": "c:wachk"}, {"text": "🧪 جرّب الوكيل", "callback_data": "c:wareh"}])
    return f"{name}: {_on(on)}\n{note}", _back(rows)


def features_view(app):
    import core
    with app.lock:
        f = core.features(app.store)
    rows = [[{"text": ("✅ " if f[k] else "⛔ ") + name, "callback_data": "c:f:" + k}] for k, name in core.FEATURES]
    rows.append([{"text": "🎙️ الصوت للزبائن", "callback_data": "c:vo"}])
    with app.lock:
        rows.insert(0, [{"text": "🌐 المتجر للعملاء: " + ("مفتوح" if core.site_open(app.store) else "مخفي"), "callback_data": "c:so"}])
        rows.insert(1, [{"text": "🧾 كاشير البائعين من المتصفح: " + ("شغال" if app.store.setting("desks_on") else "موقوف"), "callback_data": "c:dk"}])
    return ("🧩 الميزات: اضغط على أي ميزة تشغّلها أو توقفها. الموقوفة تختفي من برنامج المحل خلال دقيقة، وبياناتها تبقى محفوظة.",
            _back(rows))


def desk_view(app, note=""):
    """The sellers' devices and the switch (desk.py)."""
    import core
    import desk
    with app.lock:
        x = desk.live(app.store)
    rows = [[{"text": "✅ %s · %s · %s" % (w["who"] or "", w["name"], w["code"]), "callback_data": "c:dk1:" + w["id"]}, {"text": "❌ ارفض", "callback_data": "c:dk0:" + w["id"]}] for w in x["wait"]]
    rows += [[{"text": "⛔ وقّف جهاز %s (%s)" % (v["who"] or "—", v["name"]), "callback_data": "c:dk0:" + v["id"]}] for v in x["devs"][:12]]
    if x["on"] and x["stop"]:
        rows.append([{"text": "▶️ افتح البيع للبائعين", "callback_data": "c:dkgo"}])
    rows.append([{"text": "⛔ أوقف كاشير المتصفح", "callback_data": "c:dkoff"}] if x["on"] else [{"text": "✅ شغّل كاشير المتصفح", "callback_data": "c:dkon"}])
    t = "🧾 كاشير البائعين: %s\n" % ("شغال" if x["on"] else "موقوف")
    t += "العنوان للبائعين: %s/cashier\nالدخول باسم المستخدم وكلمة السر من «المستخدمين» في برنامج المحل.\n" % core.SITE_DEFAULT
    if x["on"]:
        t += "\nالبائعين: %s\nأجهزة تنتظر موافقتك: %d · أجهزة موافق عليها: %d" % ("، ".join(u["name"] for u in x["users"]) or "ما فيه", len(x["wait"]), len(x["devs"]))
        t += "\n⏸️ البيع موقوف عند البائعين بسبب الجرد." if x["stop"] else ""
    return (note + "\n\n" if note else "") + t, _back(rows)


def site_view(app, flip=None):
    """The store's official launch: one switch, asked twice."""
    import core
    with app.lock:
        if flip is not None:
            app.store.set_setting("site_open", bool(flip))
            app.store.db.commit()
        on = core.site_open(app.store)
    if on:
        return ("🌐 المتجر مفتوح: العملاء يشوفون الموقع كامل ويشترون ويحجزون منه.",
                _back([[{"text": "🔒 أخفِ المتجر", "callback_data": "c:so0"}]]))
    return ("🌐 المتجر مخفي: اللي يمسح ملصق قطعة تطلع له صفحة القطعة وحدها، والباقي صفحة التواصل بس.\n"
            "المسؤول الداخل للوحة التحكم يشوف الموقع كامل من جواله.\n\nالإطلاق الرسمي يفتح الموقع كامل للكل على طول.",
            _back([[{"text": "🚀 أطلق المتجر رسمياً", "callback_data": "c:so1"}]]))


def feature_flip(app, key):
    import core
    with app.lock:
        on = not core.features(app.store).get(key, True)
        core.set_feature(app.store, key, on)
    return on


def set_price(app, text):
    nums = [float(x.replace(",", "")) for x in re.findall(r"[\d,]+(?:\.\d+)?", text or "")]
    if len(nums) < 2:
        return "اكتب: /price سعر_البيع سعر_الشراء\nمثال: /price 52000 51000"
    sell, buy = nums[0], nums[1]
    if buy > sell:
        sell, buy = buy, sell
    with app.lock:
        owner = app.store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
        app.store.set_prices(owner, sell, buy)
        app.store.db.commit()
    return "✅ تحدّث سعر جرام 21: بيع {:,.0f} · شراء {:,.0f}\nالموقع والوكيل والمكالمات يستخدمونه الحين.".format(sell, buy)


def num(text):
    """A price typed in a message: 52000, 52,000 or ٥٢٠٠٠ -> 52000.0 (None if it is not a number)."""
    t = (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")).replace(",", "").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v > 0 else None


def save_price(app, buy, sell, pound_buy=None, pound_sell=None, b24=None, s24=None):
    with app.lock:
        owner = app.store.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
        app.store.set_prices(owner, sell, buy, pound_sell=pound_sell, pound_buy=pound_buy, k24_sell=s24, k24_buy=b24)
        app.store.db.commit()
        p = app.store.current_prices()
    return ("✅ تحدّث السعر:\nجرام 21: شراء {:,.0f} · بيع {:,.0f}\nجرام 24 (السبائك): شراء {:,.0f} · بيع {:,.0f}{}\nالجنيه: شراء {:,.0f} · بيع {:,.0f}{}\n"
            "الموقع وبرنامج المحل والوكيل والمكالمات يستخدمونه الحين، وينشر في القناة تلقائياً.").format(
        buy, sell, p["k24_buy"], p["k24_sell"], "" if s24 else " (محسوب من 21)", p["pound_buy"], p["pound_sell"], "" if pound_buy else " (محسوب: جرام × 8)")


def hero_view(app):
    h = list(app.store.setting("hero", []) or [])
    h += [""] * (3 - len(h))
    hv = app.store.setting("hero_video", None) or {}
    ar = app.store.setting("arrival", None) or {}
    lines = ["🖼️ واجهة الموقع:"]
    lines.append("🎬 فيديو الواجهة: " + (("شغّال ✅" + (" · ينقل للقطعة " + hv["code"] if hv.get("code") else " · بدون قطعة")) if hv.get("file") else "ما فيه (تظهر الصور)"))
    lines.append("✨ وصل حديثاً: " + (("صورة خاصة ✅" + (" · القطعة " + ar["code"] if ar.get("code") else "")) if ar.get("file") else "تلقائي (أحدث قطعة)"))
    lines.append("\nالصور الثلاث اللي تتغير فوق (تظهر إذا ما فيه فيديو):")
    for i in range(3):
        lines.append(f"{i + 1}. " + ("صورة خاصة ✅" if h[i] else "من صور القطع (تلقائي)"))
    lines.append("\nاضغط الزر المطلوب، وبعدها أرسل الفيديو أو الصورة. الفيديو أرسله كـ «ملف» عشان تحافظ جودته.")
    rows = [[{"text": "🎬 فيديو الواجهة", "callback_data": "c:hv"}, {"text": "✨ صورة وصل حديثاً", "callback_data": "c:ha"}],
            [{"text": f"🔁 الصورة {i + 1}", "callback_data": f"c:h{i + 1}"} for i in range(3)],
            [{"text": "↩️ رجّعها كلها تلقائي", "callback_data": "c:h0"}]]
    if hv.get("file"):
        rows.insert(1, [{"text": "🔗 غيّر قطعة الفيديو", "callback_data": "c:hvl"}, {"text": "🗑️ شيل الفيديو", "callback_data": "c:hvx"}])
    return "\n".join(lines), _back(rows)


def cats_view(app):
    """Section pictures of the site (the home tiles and the sections panel): which are the shop's own and which are the default."""
    import cat_prompts as cp
    cur = app.store.setting("cat_imgs", None) or {}
    lines = ["🗂️ صور الأقسام في الموقع:"]
    for k, n, site in cp.KINDS:
        if site:
            lines.append("• %s: %s" % (n, "صورة خاصة ✅" if cur.get(k) else "الافتراضية"))
    lines.append("\nاضغط القسم وأرسل صورته (الأفضل مربعة 1:1، وكـ «ملف» عشان تبقى جودتها).\nأو اضغط «📋 برومتات الصور» وتطلع لك البرومتات جاهزة للنسخ.")
    sites = [(k, n) for k, n, site in cp.KINDS if site]
    rows = [[{"text": "📋 برومتات الصور", "callback_data": "c:cpm"}, {"text": "🔎 استرجاع صوري", "callback_data": "c:cpr"}]]
    for i in range(0, len(sites), 3):
        rows.append([{"text": "🔁 " + n, "callback_data": "c:cp:" + k} for k, n in sites[i:i + 3]])
    rows.append([{"text": "↩️ رجّعها كلها افتراضية", "callback_data": "c:cp0"}])
    return "\n".join(lines), _back(rows)


def prompts_view():
    import cat_prompts as cp
    rows = []
    for i in range(0, len(cp.KINDS), 3):
        rows.append([{"text": n, "callback_data": "c:pm:" + k} for k, n, _ in cp.KINDS[i:i + 3]])
    rows.append([{"text": "📤 أرسل الكل", "callback_data": "c:pm:all"}])
    rows.append([{"text": "↩️ صور الأقسام", "callback_data": "c:cats"}])
    return ("📋 برومتات صور الأقسام: اضغط النوع وتجيك رسالة فيها البرومت، اضغط عليه مرة وينسخ.\n"
            "في فلو: ارفع صورة الموديل وصورة القطعة مع البرومت. البرومت يحدد اللقطة بس، والموديل ولبسها من صورتها."), {"inline_keyboard": rows}


def undo_cats(app):
    """Puts back the pictures from before the last «رجّعها افتراضية». Returns how many came back."""
    with app.lock:
        prev = dict(app.store.setting("cat_imgs_prev", None) or {})
        if not prev:
            return 0
        cur = dict(app.store.setting("cat_imgs", None) or {})
        cur.update({k: v for k, v in prev.items() if v})
        app.store.set_setting("cat_imgs", cur)
        app.store.set_setting("cat_imgs_prev", {})
        app.store.db.commit()
    return len(prev)


def orphan_cat_files(app):
    """Section picture files on disk that no section uses now (newest first): what a reset left behind."""
    from web import media_dir
    with app.lock:
        used = set((app.store.setting("cat_imgs", None) or {}).values())
        d = media_dir(app.store)
    out = []
    for n in os.listdir(d):
        if re.fullmatch(r"ct_\d+_[0-9a-f]{10}\.(jpg|png|webp)", n) and n not in used:
            out.append((os.path.getmtime(os.path.join(d, n)), n))
    return [n for _, n in sorted(out, reverse=True)]


def set_cat(app, key, name):
    with app.lock:
        cur = dict(app.store.setting("cat_imgs", None) or {})
        old = cur.get(key)
        cur[key] = name
        app.store.set_setting("cat_imgs", cur)
        app.store.db.commit()
    if old and old != name:
        try:
            from web import media_dir
            os.remove(os.path.join(media_dir(app.store), old))
        except Exception:
            pass


def clear_cats(app, key=None):
    """Back to the default pictures. The picture files stay on disk and the previous choice is kept, so «تراجع» and «استرجاع صوري» bring them back."""
    with app.lock:
        cur = dict(app.store.setting("cat_imgs", None) or {})
        if cur:
            app.store.set_setting("cat_imgs_prev", cur)
        for k in ([key] if key else list(cur)):
            cur.pop(k, None)
        app.store.set_setting("cat_imgs", cur)
        app.store.db.commit()


def set_hero(app, slot, name):
    with app.lock:
        h = list(app.store.setting("hero", []) or [])
        h += [""] * (3 - len(h))
        h[slot] = name
        app.store.set_setting("hero", h[:3])
        app.store.db.commit()
    _forget_note(app, f"h{slot + 1}")
    _kick(app)


def _forget_note(app, key):
    try:
        app.agent.set_front_note(key, "")
    except Exception:
        pass


def _kick(app):
    """After the front pictures change, let the assistant read them now instead of waiting for the next round."""
    import threading
    def hero_front_read():
        try:
            app.agent.describe_front()
        except Exception:
            pass
    threading.Thread(target=hero_front_read, daemon=True).start()


def _drop_old(app, base, keep):
    """Delete the replaced files of a hero video (names start with hv_) so the media folder doesn't grow."""
    try:
        from web import media_dir
        d = media_dir(app.store)
        for n in os.listdir(d):
            if n.startswith(base) and n not in keep:
                os.remove(os.path.join(d, n))
    except Exception:
        pass


def set_hero_video(app, file, poster):
    with app.lock:
        old = app.store.setting("hero_video", None) or {}
        app.store.set_setting("hero_video", {"file": file, "poster": poster, "code": ""})
        app.store.db.commit()
    _drop_old(app, "hv_", {file, poster})
    _forget_note(app, "video")
    _kick(app)


def clear_hero_video(app):
    with app.lock:
        app.store.set_setting("hero_video", None)
        app.store.db.commit()
    _forget_note(app, "video")
    _drop_old(app, "hv_", set())


def set_arrival(app, name):
    with app.lock:
        app.store.set_setting("arrival", {"file": name, "code": ""})
        app.store.db.commit()
    _drop_old(app, "ar_", {name})
    _forget_note(app, "arrival")
    _kick(app)


def set_link(app, kind, code):
    """Which piece opens when the hero video (kind "video") or the new-arrival photo ("arrival") is pressed."""
    key = "hero_video" if kind == "video" else "arrival"
    with app.lock:
        cur = dict(app.store.setting(key, None) or {})
        if not cur.get("file"):
            return False
        cur["code"] = code or ""
        app.store.set_setting(key, cur)
        app.store.db.commit()
    return True


def clean_domain(text):
    t = (text or "").strip().lower()
    t = re.sub(r"^https?://", "", t).split("/")[0].split(":")[0]
    return t if re.fullmatch(r"([a-z0-9-]+\.)+[a-z]{2,}", t) else None


def domain_view(app):
    s = app.store
    cur = s.setting("public_url", "") or "غير معروف"
    doms = s.setting("site_domains", []) or []
    base = (s.setting("public_url", "") or "").rstrip("/")
    lines = ["🌐 عنوان الموقع", f"الحالي: {cur}", f"الدومينات المعتمدة: {'، '.join(doms) if doms else 'ما فيه (للحين الرابط المؤقت)'}"]
    if base:
        lines += ["", "لو تغيّر العنوان، حدّث هذي في:",
                  f"• OpenAI (Webhooks): {base}/api/phone/webhook",
                  f"• ميتا (WhatsApp Webhook): {base}/api/wa/webhook"]
    return "\n".join(lines), _back([[{"text": "✏️ اكتب الدومين الجديد", "callback_data": "c:dme"}]])


def set_domain(app, dom):
    s = app.store
    with app.lock:
        doms = [d for d in (s.setting("site_domains", []) or []) if d != dom] + [dom]
        s.set_setting("site_domains", doms[-5:])
        s.set_setting("public_url", "https://" + dom)
        s.db.commit()
    app.public_url = "https://" + dom


def vip_list(app):
    return list(app.store.setting("vip", []) or [])


def yemen_phone(text):
    """771234567 / 0771234567 / 967771234567 / +967 77 123 4567 / Arabic digits -> +967771234567 (None if not Yemeni)."""
    from phone import norm_phone
    t = (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    d = re.sub(r"[^\d+]", "", t)
    if re.fullmatch(r"07\d{8}", d):
        d = d[1:]
    p = norm_phone(d)
    return p if p and re.fullmatch(r"\+9677\d{8}", p) else None


def vip_view(app):
    """The premium list as buttons: tap a customer to call or remove him, «➕ إضافة عميل» to add."""
    v = vip_list(app)
    rows = [[{"text": f"👤 {r['name']}", "callback_data": f"c:v{i}"}] for i, r in enumerate(v[:40])]
    rows.append([{"text": "➕ إضافة عميل", "callback_data": "c:va"}])
    text = (f"⭐ العملاء المميزين ({len(v)}). اضغط على أي عميل تتصل عليه أو تحذفه." if v
            else "⭐ العملاء المميزين: القائمة فاضية. اضغط «➕ إضافة عميل».")
    return text, _back(rows)


def vip_one(app, i):
    v = vip_list(app)
    if i >= len(v):
        return vip_view(app)
    r = v[i]
    return (f"👤 {r['name']}\n📱 {r['phone']}",
            _back([[{"text": "📞 اتصل (نزول عادي)", "callback_data": f"c:vn{i}"}, {"text": "📞 اتصل (نزول قوي)", "callback_data": f"c:vs{i}"}],
                   [{"text": "❌ احذفه", "callback_data": f"c:vd{i}"}, {"text": "⭐ القائمة", "callback_data": "c:vip"}]]))


def known_name(app, phone):
    """The customer's name from the shop's own records (customers, invoices, reservations), matched by the last 9 digits."""
    tail = re.sub(r"\D", "", phone or "")[-9:]
    if len(tail) < 9:
        return None
    s = app.store
    for sql in ("SELECT name n, phone p FROM customers", "SELECT customer_name n, customer_phone p FROM invoices ORDER BY created_at DESC",
                "SELECT customer_name n, customer_phone p FROM reservations ORDER BY created_at DESC"):
        try:
            for r in s.q(sql + (" LIMIT 5000" if "ORDER" in sql else "")):
                if r["n"] and r["p"] and re.sub(r"\D", "", r["p"])[-9:] == tail:
                    return str(r["n"]).strip()[:40]
        except Exception:
            continue
    return None


def vip_add(app, name, phone):
    with app.lock:
        v = [r for r in vip_list(app) if r["phone"] != phone] + [{"name": name.strip()[:40], "phone": phone}]
        app.store.set_setting("vip", v)
        app.store.db.commit()
    return len(v)


def vip_remove(app, i):
    with app.lock:
        v = vip_list(app)
        if i < len(v):
            r = v.pop(i)
            app.store.set_setting("vip", v)
            app.store.db.commit()
            return r["name"]
    return None


def vip_cmd(app, text):
    from phone import norm_phone
    parts = (text or "").split()
    if len(parts) < 2:
        return vip_view(app)[0]
    op = parts[1].lower()
    with app.lock:
        v = vip_list(app)
        if op in ("add", "اضف", "أضف") and len(parts) >= 4:
            ph = norm_phone(parts[-1])
            name = " ".join(parts[2:-1]).strip()[:40]
            if not ph or not ph.startswith("+967") or not name:
                return "اكتب اسم ورقم يمني صحيح: /vip add محمد علي 771234567"
            v = [r for r in v if r["phone"] != ph] + [{"name": name, "phone": ph}]
            app.store.set_setting("vip", v)
            app.store.db.commit()
            return f"✅ انضاف {name} ({ph}). العدد الحين {len(v)}."
        if op in ("del", "حذف", "rm") and len(parts) >= 3:
            ph = norm_phone(parts[2])
            n = len(v)
            v = [r for r in v if r["phone"] != ph]
            app.store.set_setting("vip", v)
            app.store.db.commit()
            return "✅ انحذف." if len(v) < n else "ما لقيت هذا الرقم في القائمة."
    return vip_view(app)[0]


def one_call(app, text):
    parts = (text or "").split()[1:]
    kind = "normal"
    if parts and parts[-1] in ("قوي", "strong"):
        kind = "strong"
        parts = parts[:-1]
    if len(parts) < 2:
        return "اكتب: /call الاسم 77xxxxxxx (وأضف «قوي» لو النزول قوي)"
    r = app.phone.call(" ".join(parts[:-1]), parts[-1], kind, by_user="telegram")
    return "📞 بدأ الاتصال. يوصلك ملخص المكالمة هنا لما تخلص." if r.get("ok") else "ما بدأ الاتصال: " + str(r.get("why"))


def bulk_view(app):
    v = vip_list(app)
    if _bulk["running"]:
        return (f"📣 الاتصال شغّال: {_bulk['done']} من {_bulk['total']} ({'نزول قوي' if _bulk['kind'] == 'strong' else 'نزول عادي'}).",
                _back([[{"text": "⏹️ وقّف الاتصال", "callback_data": "c:cstop"}]]))
    if not v:
        return "📣 ما فيه عملاء مميزين. أضفهم أول من «⭐ العملاء المميزين».", _back()
    n10, n20 = min(10, len(v)), min(20, len(v))
    return (f"📣 اتصل بالمميزين (المسجلين {len(v)}).\nالمكالمات وحدة ورا وحدة، كل مكالمة أقل من دقيقتين.\n"
            f"التكلفة تقريباً: {n10} مكالمة ≈ {n10 * 0.5:.1f}$ · {n20} مكالمة ≈ {n20 * 0.5:.1f}$ بالكثير.",
            _back([[{"text": f"⬇️ نزول عادي ({n10})", "callback_data": "c:cn"}, {"text": f"⬇️⬇️ نزول قوي ({n20})", "callback_data": "c:cs"}]]))


def bulk_confirm(kind, app):
    n = min(10 if kind == "normal" else 20, len(vip_list(app)))
    lab = "نزول عادي" if kind == "normal" else "نزول قوي"
    return (f"متأكد؟ بيتصل على {n} عميل ({lab}).",
            _back([[{"text": "نعم، ابدأ", "callback_data": "c:cy" + ("n" if kind == "normal" else "s")}, {"text": "لا", "callback_data": "c:call"}]]))


def bulk_start(app, kind, notify):
    if _bulk["running"]:
        return "الاتصال شغّال من قبل."
    v = vip_list(app)[:10 if kind == "normal" else 20]
    _bulk.update({"running": True, "done": 0, "total": len(v), "kind": kind, "stop": False})

    def run():
        ok = 0
        try:
            for r in v:
                if _bulk["stop"]:
                    break
                res = app.phone.call(r["name"], r["phone"], kind, by_user="telegram-bulk")
                if res.get("ok"):
                    ok += 1
                    t0 = time.time()
                    while time.time() - t0 < 240:          # one call at a time: the webhook matches the latest dialing call
                        time.sleep(5)
                        row = app.store.one("SELECT status FROM phone_calls WHERE id=?", (res["id"],))
                        app.phone.recent(1)                  # closes a call that never reached the advisor
                        if not row or row["status"] not in ("dialing", "ringing", "answered", "active"):
                            break
                else:
                    notify(f"ما انتصل على {r['name']}: {res.get('why')}")
                    if "حد المكالمات" in str(res.get("why")) or "أدخل" in str(res.get("why")) or "مفتاح" in str(res.get("why")):
                        break
                _bulk["done"] += 1
                time.sleep(8)
        finally:
            _bulk["running"] = False
            notify(f"📣 خلص الاتصال بالمميزين: {ok} مكالمة بدأت من {len(v)}.")
    threading.Thread(target=run, daemon=True).start()
    return f"📣 بدأ الاتصال على {len(v)} عميل، وحدة ورا وحدة. يوصلك ملخص كل مكالمة هنا."


def backup(app):
    with app.lock:
        path = app.store.backup()
        app.store.set_setting("last_backup_date", dt.date.today().isoformat())
        app.store.db.commit()
    return path


INVOICE_BACK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "print", "invoice_back_A5_print.pdf")


def restart_later():
    """The server starts itself again in place (same process, same arguments), so it comes back whatever runs it."""
    import sys

    def go():
        time.sleep(2)
        try:
            sys.stdout.flush()
        except Exception:
            pass
        os.execv(sys.executable, [sys.executable] + sys.argv)
    threading.Thread(target=go, daemon=True).start()


def set_admin_password(app, pw):
    """The owner's (and every manager's) password for the admin panel, from Telegram. Returns the usernames."""
    import secrets
    import core as _core
    with app.lock:
        rows = app.store.q("SELECT id, username FROM users WHERE role IN ('owner','manager','accountant') AND active=1")
        for u in rows:
            salt = secrets.token_hex(16)
            app.store.db.execute("UPDATE users SET salt=?, pw_hash=? WHERE id=?", (salt, _core._hash_pw(pw, salt), u["id"]))
        app.store.log(None, "admin_password_telegram", "users", None, {"n": len(rows)})
        app.store.db.commit()
    try:
        import admin
        admin.SESSIONS.clear()          # everybody logged in must log in again with the new password
    except Exception:
        pass
    return [u["username"] for u in rows]
