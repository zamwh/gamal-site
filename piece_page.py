# -*- coding: utf-8 -*-
"""The page a customer sees when he scans the label of a piece, while the store itself is still closed to customers (29 Dec 2026).
One piece and nothing else: a greeting, its photo (or its weight, set as a picture), weight, today's price and a few words about it. No menu, no other piece,
no word of a shop on the internet. The words are drawn anew at every opening, so two scans hardly ever read the same."""
import datetime as dt
import html
import json
import os
import random

import core

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")

# ---- the greeting above, by the hour
MORNING = ["صباح الخير، حياك الله", "صباح النور، نورت المحل", "يا صباح الذهب", "صباحك جميل مثل اختيارك", "أسعد الله صباحك"]
EVENING = ["مساء الخير، حياك الله", "مساء النور، نورت المحل", "يا مساء الذهب", "مساؤك جميل مثل اختيارك", "أسعد الله مساءك"]
ANYTIME = ["حياك الله في جمال المشرقي", "يا هلا ومرحبا", "نورت جمال المشرقي", "أهلاً وسهلاً، تشرفنا بك", "حيّاك وبيّاك", "مرحباً بك بين أجمل القطع", "يا مرحبا بصاحب الذوق",
           "شرفتنا بزيارتك", "حللت أهلاً ونزلت سهلاً", "الله يحييك"]

# ---- the compliment, large
PRAISE = ["اختيار رائع", "ذوقك فريد", "عينك على الجمال", "ذوق رفيع", "اختيار يليق بك", "ما شاء الله على ذوقك", "وقفت عند الأجمل", "ذوقك يتكلم عنك", "نظرة تعرف الذهب",
          "اختيار أهل الذوق", "ذوق راقي", "اختيار ملكي", "أحسنت الاختيار", "ذوقك ذهب", "اختيار يشرح الصدر", "وقع نظرك على الفخامة", "اختيار في محله", "لمحة خبير",
          "ذوق ما يخيب", "اختيار من القلب", "تعرف وش تختار", "الجمال لفت نظرك", "ذوقك يسبقك", "اختيار يستاهلك", "نظرتك ما تخطئ", "ذوق من طراز خاص", "اختيار بكل ثقة",
          "الفخامة تعرف أهلها", "لك نظرة مميزة", "اختيار ينذكر", "ذوقك عالي", "اختيار يكمل الفرحة", "بداية جميلة", "عين الذوّاق", "اختيار له هيبة", "ذوق أصيل"]
# ---- and the line that takes turns under it
SOFT = ["قطع مثل هذي ما تمر مرور الكرام.", "فيه قطع تختارك قبل ما تختارها.", "الذوق ما يتعلّم، وأنت عندك منه الكثير.", "الجميل يلفت نظر الجميل.", "خذ وقتك وتأملها، تستاهل.",
        "اللي يعرف الذهب يوقف هنا.", "بعض القطع تحكي لحالها.", "قرّبها من الضوء وشوف كيف تلمع.", "نظرة وحدة كفاية عشان تعرف قيمتها.", "الفخامة في التفاصيل، وأنت لاحظتها.",
        "قطعة تزيد مع الأيام محبة.", "الذهب زينة وخزينة.", "اختيارك يقول الكثير عن ذوقك.", "شي جميل ينتظر صاحبه.", "الأناقة قرار، وقرارك واضح.", "لمعتها أجمل على الطبيعة.",
        "هدية تنحفظ في القلب قبل العلبة.", "الجمال الهادئ له أهله.", "كل ما رجعت لها شفت فيها شي جديد.", "قطعة تنشاف من بعيد وتنعشق من قريب.", "ذكرى حلوة تبدأ من هنا.",
        "اسألنا عنها، يسعدنا نحكي لك.", "ذوقك محل تقدير عندنا.", "ما كل من شاف الذهب عرف يختار."]

# ---- the words about the piece: one from each row, so 26 x 26 x 22 different descriptions. Only what is true of any piece of ours: nobody described this one yet.
D1 = ["قطعة حصرية من تشكيلات جمال المشرقي.", "من القطع اللي نختارها بعناية لأهل الذوق.", "تصميم فريد يتميز بجاذبيته.", "قطعة لها حضورها من أول نظرة.", "من تشكيلاتنا المختارة قطعةً قطعة.",
      "ذهب عيار {k} بلمعته الأصيلة.", "تصميم يجمع بين الأصالة والأناقة.", "قطعة تنطق بالفخامة.", "من أجمل ما يضمه محلنا.", "صياغة راقية لعين تعرف الجمال.", "قطعة بطابع خاص ما يشبه غيره.",
      "تصميم يخطف النظر بهدوء.", "جمال المشرقي في قطعة وحدة.", "قطعة اخترناها لأنها تستاهل.", "روح المشرق في لمعة ذهب.", "تصميم أنيق ينسجم مع كل ذوق رفيع.", "قطعة من النوع اللي ينحفظ ويتوارث.",
      "أناقة واضحة بدون تكلّف.", "ذهب خالص الجمال عيار {k}.", "تشكيلة مميزة وقطعة أميز.", "قطعة تجمع الهيبة والنعومة.", "اختيار يرفع مقام الهدية.", "فخامة شرقية بلمسة عصرية.",
      "قطعة تليق بأجمل المناسبات.", "تصميم له شخصيته.", "من القطع اللي تسبقها سمعتها."]
D2 = ["شكلها لافت ولمعتها دافية.", "تلفت الأنظار من أول لمحة.", "كل زاوية فيها تعطيك لمعة مختلفة.", "تفاصيلها تستاهل نظرة ثانية.", "حضورها هادئ وفخامتها واضحة.", "جاذبيتها في بساطتها وقوتها.",
      "تلمع مع كل حركة.", "ضوء الذهب فيها يملأ العين.", "تناسقها يريح النظر.", "لونها الذهبي غني وعميق.", "جمالها يبان أكثر كل ما قرّبتها.", "تجمع بين الرقة والحضور.", "ملمسها يحكي عن جودتها.",
      "تكتمل بها الأناقة.", "شكلها يبقى في الذاكرة.", "فيها من الذوق الشي الكثير.", "بريقها يعرف طريقه للعين.", "خطوطها أنيقة ومتوازنة.", "تنشاف من بعيد وتنعشق من قريب.", "تعطي إطلالة لها هيبة.",
      "فيها دفء الذهب وروعته.", "رونقها ثابت مع الأيام.", "تزيد جمال المناسبة جمالاً.", "تبرز بدون ما تتكلف.", "لمستها ناعمة وأثرها كبير.", "تصميمها يعيش وما يقدم."]
D3 = ["زينة وقيمة في قطعة وحدة.", "هدية ما تنسى.", "اختيار تفتخر به.", "للزينة وللذكرى الحلوة.", "قطعة ترافق العمر.", "وتبقى قيمتها فيها.", "لمن يعرف قيمة الجمال.", "تستاهل مكانها بين أجمل ما عندك.",
      "تفرح القلب قبل العين.", "ذكرى تنحفظ سنين.", "لأجمل لحظات العمر.", "تكبر قيمتها في القلب كل يوم.", "وصاحبها محظوظ.", "اختيار يجمع الجمال والقيمة.", "لمناسبة تستاهل الأفضل.",
      "تنتظر من يقدّرها.", "وتقول عن صاحبها الكثير.", "قطعة تبدأ معها حكاية.", "جمال يبقى.", "ذهب تفرح به وتطمئن له.", "لأهل الذوق الرفيع.", "تستاهلها وتستاهلك."]
FRESH = ["وصلت حديثاً.", "وصلت حديثاً إلى المحل.", "من أحدث ما وصلنا.", "جديدة عندنا.", "وصلت قريباً إلى محلنا."]
LIGHT = ["خفيفة الوزن كبيرة الأثر.", "وزن خفيف وحضور جميل.", "ناعمة وتناسب كل يوم.", "خفتها سر أناقتها."]
HEAVY = ["وزن يملأ العين.", "ثقلها يحكي عن قيمتها.", "قطعة بوزن وهيبة.", "حضور كبير ووزن يستاهل."]
SAVE1 = ["ذهب للادخار بشكله الأوضح.", "قيمة تنحفظ مع الأيام.", "اختيار اللي يفكر لبعيد.", "لمن يحب ذهبه قريب منه.", "قطعة للادخار بوزن واضح.", "بداية ادخار تفتح النفس.", "خزينة صغيرة بقيمة كبيرة."]
SAVE2 = ["وزنها معروف وسعرها على سعر اليوم.", "سهلة الحفظ وقيمتها فيها.", "لمعة هادئة وقيمة راسخة.", "وزن دقيق وبريق أصيل.", "صغيرة في الكف، كبيرة في القيمة."]
SAVE3 = ["هدية لها قيمتها.", "لغدٍ مطمئن.", "لأهل النظرة البعيدة.", "قرار تفرح به بعدين.", "ذهب تطمئن له."]


def describe(p, new, rnd=random):
    kind = "%s %s" % (p["type"] or "", (p["title"] if "title" in p.keys() else "") or "")
    if "سبيك" in kind or "جنيه" in kind:
        return " ".join((rnd.choice(SAVE1), rnd.choice(SAVE2), rnd.choice(SAVE3)))
    w = float(p["weight"] or 0)
    out = [rnd.choice(D1), rnd.choice(D2), rnd.choice(D3)]
    if new:
        out.insert(0, rnd.choice(FRESH))
    elif 0 < w < 6 and rnd.random() < .5:
        out[1] = rnd.choice(LIGHT)
    elif w >= 50 and rnd.random() < .5:
        out[1] = rnd.choice(HEAVY)
    return " ".join(out).replace("{k}", str(p["karat"] or 21))


def greet(hour, rnd=random):
    return rnd.choice((MORNING if 4 <= hour < 12 else EVENING if hour >= 16 or hour < 4 else ANYTIME) + ANYTIME)


def _day(d):
    return "%s %d %s" % (DAYS[d.weekday()], d.day, MONTHS[d.month - 1])


def page(server, code):
    """(HTTP code, the page) for a scanned label. A sold piece shows neither price nor weight; an unknown one only the shop's greeting."""
    e = html.escape
    s = server.app.store
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=3)))      # the shop's own clock
    with server.app.lock:
        p = s.one("SELECT * FROM pieces WHERE code=?", (code.upper(),))
        if p and not core.online_ok(s, p):
            p = None
        price, when, pics, held = None, None, [], False
        if p and p["status"] in ("available", "reserved"):
            held = p["status"] == "reserved" or p["code"] in core.held_codes(s)
            try:
                pr = s.current_prices()
                price = float(s.piece_price(p)["total"]) if pr and pr["k21_sell"] else None
                when = dt.date.fromisoformat(str(pr["created_at"])[:10]) if price else None
            except Exception:
                price = None
            pics = server.gallery(p)
            if not pics and p["twin"]:                 # identical pieces («الحبات»): the photo was taken of one of them
                for q in s.q("SELECT * FROM pieces WHERE twin=? AND code!=?", (p["twin"], p["code"])):
                    pics = server.gallery(q)
                    if pics:
                        break
    with open(os.path.join(HERE, "site", "piece.html"), encoding="utf-8") as f:
        t = f.read()
    live = bool(p and p["status"] in ("available", "reserved"))
    if live:
        new = core.showcase_state(p)["new"]
        own = ((p["description"] if "description" in p.keys() else "") or "").strip()
        w = "%.2f" % float(p["weight"] or 0)
        title = ((p["title"] if "title" in p.keys() else "") or p["type"] or "قطعة ذهب").strip()
        if pics:
            stage = ('<div class="pics%s" id="pics">' % (" many" if len(pics) > 1 else "") + "".join('<img src="%s" alt="%s"%s>' % (e(u), e(title), "" if i == 0 else ' loading="lazy"') for i, u in enumerate(pics)) + "</div>"
                     + ('<div class="dots">' + "".join('<i class="on"></i>' if i == 0 else "<i></i>" for i in range(len(pics))) + "</div>" if len(pics) > 1 else "") + '<span class="glint"></span>')
        else:
            stage = '<div class="w0"><small>الوزن</small><b dir="ltr" data-n="%s">%s</b><span>جرام · عيار %s</span></div>' % (w, w, e(str(p["karat"] or 21)))
        if price:
            today = when == now.date()
            cost = '<div class="cost"><small>%s</small><b dir="ltr">%s</b><span>ريال يمني</span></div>' % ("السعر على سعر اليوم" if today else "السعر على سعر " + _day(when), "{:,.0f}".format(price))
            foot = _day(now.date()) if today else ""
        else:
            cost, foot = '<div class="cost"><small>السعر</small><em>يسعد فريق المبيعات يعطيك سعر اليوم</em></div>', ""
        facts = '<div class="facts"><div><small>الوزن</small><b><i dir="ltr">%s</i> جرام</b></div><div><small>العيار</small><b>%s</b></div></div>' % (w, e(str(p["karat"] or 21))) if pics else ""
        words = describe(p, new)
        if own:                                        # the shop described this one itself: its words first, then a short one of ours
            words = own[:300] + ("" if own[-1] in ".!؟…" else ".") + " " + random.choice(D3 if "سبيك" not in title and "جنيه" not in title else SAVE3)
        body = ('<p class="hi">%s</p><h1>%s</h1><p class="soft" id="soft">%s</p><section class="stage%s">%s</section><h2>%s</h2>%s%s%s<p class="words">%s</p>%s' % (
            e(greet(now.hour)), e(random.choice(PRAISE)), e(random.choice(SOFT)), " pic" if pics else "", stage, e(title), '<p class="held">محجوزة حالياً</p>' if held else "",
            cost, facts, e(words), '<p class="no">رقم القطعة <span dir="ltr">%s</span>%s</p>' % (e(p["code"]), " · " + foot if foot else "")))
    elif p:
        body = '<p class="hi">%s</p><h1>صارت من نصيب صاحبها</h1><p class="soft">هذي القطعة انباعت، ولأهل الذوق عندنا دايماً أجمل.</p>' % e(greet(now.hour))
    else:
        body = '<p class="hi">%s</p><h1>نورت جمال المشرقي</h1><p class="soft">امسح الرمز المطبوع على ملصق القطعة عشان تشوف تفاصيلها.</p>' % e(greet(now.hour))
    soft = random.sample(SOFT, 8)
    t = t.replace("__BODY__", body).replace("__CLS__", "live" if live else "calm").replace("__CODE__", json.dumps(p["code"] if live else "")).replace("__SOFT__", json.dumps(soft, ensure_ascii=False).replace("</", "<\\/"))
    return (200 if p else 404), t
