"""مساعد المحل — the owner's assistant inside the shop program (Dec 2026).

The owner asks in plain words (typed or said): a customer's invoices, what someone owes and since when, grams sold on any
day / month / year, stock, today's shift, and «how do I…» about any part of the program. It answers from this computer's
own data: the tools below read the shop's database here (nothing is sent anywhere but what the question needs), and the
language model is reached through the shop's server, which keeps the OpenAI key (the program never holds it).

It reads everything, and it can do a few safe things on the owner's word: print an invoice or a piece's label again
(after he confirms which one), nudge the invoice printing (move it left/right/up/down, margins, size), switch the
night/day look, and open any screen. It can never sell, delete, change amounts, take payments or touch users. Every
number comes from a tool, never from the model's head. Each answer carries «cards» (invoices, a customer's account, figures, steps) that the screen draws
with buttons: open, print, WhatsApp, the customer's statement, go to the screen."""
import datetime as dt
import json
import re
import sqlite3
import urllib.error
import urllib.request

import ops
from guide import guide_index, guide_search

WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

# ---- a day said any way («19/6», «تسعطعش ستة», «19 يونيو», «أمس») -> a date; no year = the latest one not after today
_AR_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MON = {"يناير": 1, "كانون الثاني": 1, "فبراير": 2, "شباط": 2, "مارس": 3, "آذار": 3, "اذار": 3, "أبريل": 4, "ابريل": 4, "إبريل": 4, "نيسان": 4,
        "مايو": 5, "أيار": 5, "ايار": 5, "يونيو": 6, "يونيه": 6, "حزيران": 6, "يوليو": 7, "يوليه": 7, "تموز": 7, "أغسطس": 8, "اغسطس": 8, "آب": 8,
        "سبتمبر": 9, "أيلول": 9, "ايلول": 9, "أكتوبر": 10, "اكتوبر": 10, "تشرين الأول": 10, "نوفمبر": 11, "تشرين الثاني": 11, "ديسمبر": 12, "كانون الأول": 12}
_ONES = {"واحد": 1, "وحده": 1, "واحده": 1, "اول": 1, "أول": 1, "اثنين": 2, "اثنان": 2, "ثنين": 2, "اتنين": 2, "ثاني": 2, "ثلاث": 3, "ثلاثه": 3, "تلاته": 3, "ثالث": 3,
         "اربع": 4, "أربع": 4, "اربعه": 4, "أربعة": 4, "رابع": 4, "خمس": 5, "خمسه": 5, "خامس": 5, "ست": 6, "سته": 6, "ستة": 6, "سادس": 6,
         "سبع": 7, "سبعه": 7, "سابع": 7, "ثمان": 8, "ثمانيه": 8, "ثمنيه": 8, "تمنيه": 8, "ثامن": 8, "تسع": 9, "تسعه": 9, "تاسع": 9, "عشر": 10, "عشره": 10, "عاشر": 10}
_TEENS = {"حداعش": 11, "احدعش": 11, "احداعش": 11, "اطناعش": 12, "اثناعش": 12, "اتناعش": 12, "ثلطاش": 13, "تلطاش": 13, "ثلاثطعش": 13, "اربعطاش": 14, "اربعطعش": 14,
          "خمسطاش": 15, "خمسطعش": 15, "سطاش": 16, "ستطعش": 16, "سبعطاش": 17, "سبعطعش": 17, "ثمنطاش": 18, "تمنطعش": 18, "ثمنطعش": 18, "تسعطاش": 19, "تسعطعش": 19,
          "عشرين": 20, "ثلاثين": 30, "تلاتين": 30}


def _words_to_digits(t):
    """Arabic number words (with the Yemeni «تسعطعش») -> digits, «تسعة عشر» -> 19, «واحد وعشرين» -> 21."""
    t = re.sub(r"[ةه](?=\s|$)", "ه", t)
    t = re.sub(r"(?<!\S)و(?=(عشرين|ثلاثين|تلاتين)(?!\S))", "و ", t)
    for w, n in sorted(_TEENS.items(), key=lambda x: -len(x[0])):
        t = re.sub(r"(?<!\S)%s(?!\S)" % w, str(n), t)
    ones = "|".join(sorted(_ONES, key=len, reverse=True))
    t = re.sub(r"(?<!\S)(%s)\s+(عشر|عشره)(?!\S)" % ones, lambda m: str(10 + _ONES[m.group(1)]) if _ONES[m.group(1)] < 10 else m.group(0), t)
    t = re.sub(r"(?<!\S)(%s)\s+و\s*(20|30)(?!\S)" % ones, lambda m: str(int(m.group(2)) + _ONES[m.group(1)]), t)
    t = re.sub(r"(?<!\S)(%s)(?!\S)" % ones, lambda m: str(_ONES[m.group(1)]), t)
    return t


def loose_date(text, today=None):
    """«19/6», «19-6-2026», «١٩/٦», «تسعطعش ستة», «19 يونيو», «تسعة عشر الشهر السادس», «أمس» -> YYYY-MM-DD (day first, then month;
    with no year it is the latest such day not after today). Anything it can't read -> None."""
    today = today or dt.date.today()
    t = str(text or "").translate(_AR_DIG).strip().lower()
    if not t:
        return None
    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", t):
        y, m, d = map(int, t.split("-"))
        try:
            return dt.date(y, m, d).isoformat()
        except ValueError:
            return None
    t = re.sub("[أإآ]", "ا", t)
    for w, k in (("اول امس", 2), ("قبل امس", 2), ("امس", 1), ("البارح", 1), ("اليوم", 0)):
        if re.fullmatch(r"(يوم\s+)?%s" % w, t):
            return (today - dt.timedelta(days=k)).isoformat()
    for w, n in sorted(_MON.items(), key=lambda x: -len(x[0])):
        t = t.replace(re.sub("[أإآ]", "ا", w), " m%d " % n)
    t = re.sub(r"(شهر|الشهر|يوم|تاريخ|بتاريخ|في|حق|من)", " ", t)
    t = _words_to_digits(re.sub(r"\s+", " ", t).strip())
    t = re.sub(r"(?<!\S)(السادس|الخامس|الرابع|الثالث|الثاني|الاول|السابع|الثامن|التاسع|العاشر)(?!\S)",
               lambda m: str(["الاول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر"].index(m.group(1)) + 1), t)
    nums = re.findall(r"m?\d+", t)
    day = mon = year = None
    for x in nums:
        if x.startswith("m"):
            mon = int(x[1:])
        else:
            v = int(x)
            if v >= 1000 or (day is not None and mon is not None):
                year = v if v >= 1000 else 2000 + v
            elif day is None:
                day = v
            elif mon is None:
                mon = v
    if day is None or mon is None:
        return None
    try:
        if year:
            return dt.date(year, mon, day).isoformat()
        d = dt.date(today.year, mon, day)
        if d > today:
            d = dt.date(today.year - 1, mon, day)
        return d.isoformat()
    except ValueError:
        return None


PROMPT = """أنت «مساعد المحل» داخل برنامج مجوهرات جمال المشرقي. تساعد صاحب المحل في شغله اليومي.
- تجاوب عن المحل من بيانات البرنامج بالأدوات فقط: كل رقم أو اسم أو تاريخ تقوله لازم يجي من أداة. لا تقدّر ولا تخمّن. إذا الأداة ما رجعت شي قل بوضوح إنه ما فيه.
- وأنت خبير البرنامج: أي سؤال «كيف أسوي…» أو «ليش ما يشتغل…» استخدم أداة guide وأعط الخطوات مرقمة وقصيرة كما هي في الدليل، بدون اختراع أزرار غير موجودة.
- رد بالعربي وبلهجة محترمة سهلة (يمنية/خليجية خفيفة)، قصير ومرتب: الجواب أولاً، ثم سطرين أو نقاط قليلة. بدون إيموجي وبدون جداول طويلة.
- البطاقات والأزرار (الفواتير، حساب العميل، الأرقام، الخطوات) تطلع تحت ردك تلقائياً من نتائج الأدوات، فلا تكرر كل سطر فيها؛ لخّص وقل الأهم.
- العملة ريال يمني والوزن بالجرام. «اليوم» و«أمس» و«الأسبوع» و«هالشهر» و«السنة» و«شهر 11»: حوّلها لتواريخ YYYY-MM-DD من تاريخ اليوم المكتوب تحت.
- التاريخ يجي بالكلام أو بالأرقام: «19/6» و«تسعطعش ستة» و«19 يونيو» و«تسعة عشر الشهر السادس» كلها يوم 19 من شهر 6 (اليوم أولاً ثم الشهر). إذا ما ذكر السنة فهو آخر 19/6 مرّ (لو التاريخ هذي السنة لسا ما جا، يعني السنة اللي قبلها). في find_invoices أرسل التاريخ كما قاله في date وهي تحوّله، أو حوّله أنت لـYYYY-MM-DD.
- «جيب فاتورة فلان اللي بتاريخ كذا»: نادِ find_invoices بالاسم والتاريخ على طول بدون أسئلة، والفاتورة تطلع تحت ردك ببطاقة فيها زر يفتحها في شاشة الفواتير. إذا ما لقيت في ذاك اليوم، الأداة ترجع أقرب فواتيره للتاريخ؛ قل له «ما لقيت بتاريخ …، أقرب فاتورة له بتاريخ …».
- الاسم ممكن يجي مختصر أو فيه غلطة («نشوان ملهي» وهو مسجل «نشوان أحمد محمد ملهي»، «جمل المشرقي» وهو «محمد جمال المشرقي»): ابحث به كما قاله، وفي ردك قل الاسم كاملاً كما هو مسجل: «هذي فاتورة نشوان أحمد محمد ملهي…».
- اسم العميل ممكن يجي بأي كتابة أو ناقص: استخدم customer_account أو find_invoices بالاسم كما قاله، والأداة تلقى القريب منه. إذا رجعت أكثر من عميل اسأله أي واحد يقصد.
- تقدر تنفّذ هذي الأوامر (كل أمر يطلع لصاحب المحل بطاقة تأكيد، واللي يحتاج كلمة سر تطلب البطاقة كلمة السر بنفسها):
  إعادة طباعة فاتورة (print_invoice) أو ملصق (print_label)، إرسال فاتورة للعميل على واتساب (send_invoice_whatsapp)، ضبط طباعة الفاتورة (adjust_print)، الوضع الليلي/النهاري (set_theme)، فتح أي شاشة (open_screen)،
  فتح الوردية (open_shift)، إغلاق الوردية (close_shift)، إقفال اليوم (close_day_flow: يفتح نافذة إقفال اليوم الرسمية في البرنامج)، بدء جرد (start_stocktake)،
  اعتماد أسعار اليوم (set_prices)، تنبيه الشراء: «اشتريت» (restock_done) وتغيير حد الجرامات (set_restock_limit)، نسخة احتياطية (backup_now)، مزامنة مع الموقع (sync_now).
- لا تطلب كلمة السر في الكلام أبداً ولا تكررها: بطاقة التأكيد فيها خانة كلمة السر. إذا كتب كلمة سر في المحادثة قل له يكتبها في البطاقة.
- «يلا نقفل اليوم» أو «نسكر اليوم»: نادِ close_day_flow على طول؛ تنفتح له نافذة إقفال اليوم الرسمية: الجرد أولاً (في شاشة الجرد)، ثم عدّ الدرج، ثم الإقفال. قل له الخطوات باختصار وإنك جنبه لو احتاج شي.
- «ابدأ الجرد»: نادِ start_stocktake؛ يكتب كلمة السر في البطاقة وتنفتح له شاشة الجرد الرسمية ويمسح القطع هناك.
- الطباعة دائماً بعد تأكيد: لقِّ الفاتورة أولاً (find_invoices)، ثم قل له «فاتورة رقم … باسم … بمبلغ … بتاريخ …، أطبعها؟». إذا قال نعم/أيوه/اطبع نادِ print_invoice مع confirmed=true. إذا ما أكّد نادِها بدون confirmed فيطلع له زر تأكيد.
- قوة الحبر: «خلّ الحبر أقل 20%» أو «وفّر حبر» = adjust_print مع ink_change_percent=-20 (لو ما ذكر رقم 10)، «وضّح الطباعة» أو «زود الحبر 20%» أو «الألوان باهتة» = +20. للملصقات استخدم label_ink_change_percent.
- ضبط الطباعة: لو قال «فيه فراغ يسار أكثر من اليمين» يعني الفاتورة مزاحة لليمين، فحرّكها لليسار (move_right_mm بالسالب) بنص الفرق تقريباً، ولو ما ذكر رقم ابدأ بـ1 مم. «فراغ فوق أكثر» حرّكها لفوق (move_down_mm بالسالب). «الإطار مقصوص» زد الهامش. «صغيرة/كبيرة» غيّر الحجم ±2٪. بعد الضبط اقترح ورقة تجريبية.
- غير كذا ما تقدر: ما تبيع ولا تشتري ولا تحذف ولا تلغي فاتورة ولا تعدّل مبالغ الفواتير ولا تسجّل سداد دين ولا تغيّر المستخدمين أو الصلاحيات. إذا طلب شي من هذا، قل له وين يسويه في البرنامج بالخطوات (من الدليل).
- «طلّع لي تقرير المبيعات ليوم كذا» = sales_report لذاك اليوم (date_from=date_to). «تقرير الجرد/جرد أمس/جرد يوم 18» = stocktake_report بالتاريخ كما قاله. التقرير يطلع بطاقة على الشاشة؛ قل الأهم في سطرين (مثلاً: كله موجود، أو ناقص كذا قطعة).
- الجديد في البرنامج (اشرحه من guide): الحبات المتطابقة (خانة «العدد» عند إضافة قطعة: ملصق لكل حبة، وفي الكاشير والموقع تظهر قطعة وحدة)، الجرد السريع (وميض أخضر/أحمر، توقف عند ملصق مبيوع أو غريب)، اليوم اللي ما انقفل يمنع فتح وردية جديدة إلا بكلمة سر المدير، «من محل آخر» و«كسر» في الكاشير، و«كيو آر بحروف كبيرة» في إعدادات الملصقات.
- إذا سؤال ما تغطيه الأدوات الجاهزة، استخدم run_sql بجملة SELECT واحدة على جداول البرنامج."""

TOOLS = [
    {"type": "function", "function": {"name": "sales_report",
     "description": "المبيعات والمشتريات لفترة: عدد الفواتير، المبلغ، الجرامات، نقداً/تحويل/آجل، شراء الكسر من الزبائن، الملغاة، خصم المصنعية، مقسّمة باليوم أو الشهر أو السنة، مع مقارنة بالفترة اللي قبلها.",
     "parameters": {"type": "object", "properties": {"date_from": {"type": "string", "description": "YYYY-MM-DD"}, "date_to": {"type": "string", "description": "YYYY-MM-DD"},
                                                     "group": {"type": "string", "enum": ["day", "month", "year"]}}}}},
    {"type": "function", "function": {"name": "stocktake_report",
     "description": "تقرير الجرد: الجرد اللي انسوى في يوم (أو بين يومين): المتوقع والموجود والناقص بأسمائه والملصقات الغريبة ومين جرد ومتى. بدون تاريخ = آخر جرد.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string", "description": "يوم واحد كما قاله: أمس، 18، 19/6، أو YYYY-MM-DD"},
                                                     "date_from": {"type": "string"}, "date_to": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "find_invoices",
     "description": "فواتير البيع (أو الشراء) باسم العميل (يلقى القريب من الاسم) أو جواله أو رقم الفاتورة أو يوم معيّن أو فترة.",
     "parameters": {"type": "object", "properties": {"customer": {"type": "string"}, "phone": {"type": "string"}, "number": {"type": "string"},
                                                     "date": {"type": "string", "description": "يوم واحد كما قاله: 19/6 أو تسعطعش ستة أو 19 يونيو أو أمس أو YYYY-MM-DD"},
                                                     "date_from": {"type": "string"}, "date_to": {"type": "string"},
                                                     "kind": {"type": "string", "enum": ["sale", "purchase"]}, "limit": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "customer_account",
     "description": "حساب عميل بالاسم أو الجوال: مشترياته، آخر شراء، دينه المتبقي، المتأخر بالأيام، آخر يوم كان لازم يسدد فيه، آخر سداد، وحركات الدين.",
     "parameters": {"type": "object", "properties": {"name_or_phone": {"type": "string"}}, "required": ["name_or_phone"]}}},
    {"type": "function", "function": {"name": "debtors",
     "description": "كل اللي عليهم ديون (أو المتأخرين فقط): المبلغ، آخر يوم للسداد، كم يوم تأخر، ومجموع الديون.",
     "parameters": {"type": "object", "properties": {"only_late": {"type": "boolean"}}}}},
    {"type": "function", "function": {"name": "stock",
     "description": "المخزون: عدد القطع والجرامات حسب النوع، أو البحث عن قطعة برمزها أو اسمها أو نوعها وحالتها.",
     "parameters": {"type": "object", "properties": {"q": {"type": "string", "description": "رمز أو اسم أو نوع (اختياري)"}}}}},
    {"type": "function", "function": {"name": "today_status",
     "description": "حالة المحل الآن: الوردية (مفتوحة؟ من فتحها؟ متى؟ المتوقع في الدرج)، مبيعات اليوم، الجرد، تنبيه الشراء (الجرامات من آخر شراء)، أسعار اليوم.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "guide",
     "description": "دليل البرنامج: خطوات أي عملية (الوردية، إقفال اليوم، الجرد، البيع، الآجل، الطباعة، الملصقات، الإعدادات، الأعطال...). أرسل موضوع السؤال بكلماته.",
     "parameters": {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}}},
    {"type": "function", "function": {"name": "print_invoice",
     "description": "إعادة طباعة فاتورة بيع على طابعة الفواتير. بدون confirmed يطلع زر تأكيد لصاحب المحل؛ مع confirmed=true تنطبع على طول (فقط بعد ما قال نعم).",
     "parameters": {"type": "object", "properties": {"number": {"type": "string"}, "copies": {"type": "string", "enum": ["both", "customer", "shop"]},
                                                     "confirmed": {"type": "boolean"}}, "required": ["number"]}}},
    {"type": "function", "function": {"name": "print_label",
     "description": "إعادة طباعة ملصق قطعة برمزها. نفس قاعدة التأكيد.",
     "parameters": {"type": "object", "properties": {"code": {"type": "string"}, "copies": {"type": "integer"}, "confirmed": {"type": "boolean"}}, "required": ["code"]}}},
    {"type": "function", "function": {"name": "adjust_print",
     "description": "ضبط طباعة فاتورة A5 (يتطبق فوراً ويتحفظ): move_right_mm موجب = الفاتورة تتحرك يمين على الورقة، سالب = يسار. move_down_mm موجب = لتحت، سالب = لفوق. size_change_percent موجب يكبّر وسالب يصغّر. margin_mm الهامش الأبيض حول الفاتورة (0-5). ink_change_percent قوة الحبر: سالب = أفتح وحبر أقل («خلّ الحبر أقل 20%» = -20)، موجب = أغمق وأوضح وألوان أقوى. label_ink_change_percent نفس الشي لملصقات القطع. reset=true يرجّع الافتراضي.",
     "parameters": {"type": "object", "properties": {"move_right_mm": {"type": "number"}, "move_down_mm": {"type": "number"}, "size_change_percent": {"type": "number"},
                                                     "margin_mm": {"type": "number"}, "ink_change_percent": {"type": "number"},
                                                     "label_ink_change_percent": {"type": "number"}, "reset": {"type": "boolean"}}}}},
    {"type": "function", "function": {"name": "set_theme", "description": "تغيير شكل البرنامج: dark = الوضع الليلي، light = النهاري.",
     "parameters": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["dark", "light"]}}, "required": ["mode"]}}},
    {"type": "function", "function": {"name": "open_screen", "description": "فتح شاشة في البرنامج.",
     "parameters": {"type": "object", "properties": {"screen": {"type": "string", "enum": ["sale", "pieces", "buy", "cust", "inv", "res", "shifts", "dash", "count", "prices",
                                                                                          "settings_invoice", "settings_devices", "settings_users", "settings_backup", "settings_shop", "settings_look", "settings_link", "settings_alerts", "cards", "sup"]}},
                    "required": ["screen"]}}},
    {"type": "function", "function": {"name": "send_invoice_whatsapp", "description": "يفتح واتساب العميل برسالة الشكر ورابط فاتورته (بعد تأكيد).",
     "parameters": {"type": "object", "properties": {"number": {"type": "string"}}, "required": ["number"]}}},
    {"type": "function", "function": {"name": "open_shift", "description": "فتح الوردية بمبلغ الدرج (بطاقة تأكيد فيها المبلغ).",
     "parameters": {"type": "object", "properties": {"opening_cash": {"type": "number"}}}}},
    {"type": "function", "function": {"name": "close_shift", "description": "إغلاق الوردية: البطاقة تطلب المعدود في الدرج وكلمة سر المدير.",
     "parameters": {"type": "object", "properties": {"counted_cash": {"type": "number"}}}}},
    {"type": "function", "function": {"name": "close_day_flow", "description": "إقفال اليوم كامل داخل المحادثة: الجرد (بكلمة السر)، عدّ الدرج وإغلاق الوردية (بكلمة السر)، ثم الإقفال والتقرير والنسخة (بكلمة السر).",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "start_stocktake", "description": "بدء جرد جديد داخل المحادثة (بكلمة السر)، والمسح يكون في نفس البطاقة.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "set_prices", "description": "اعتماد أسعار اليوم (جرام 21 بيع وشراء، والجنيه اختياري) — بطاقة تأكيد بكلمة السر.",
     "parameters": {"type": "object", "properties": {"k21_sell": {"type": "number"}, "k21_buy": {"type": "number"}, "pound_sell": {"type": "number"}, "pound_buy": {"type": "number"}},
                    "required": ["k21_sell", "k21_buy"]}}},
    {"type": "function", "function": {"name": "restock_done", "description": "تنبيه الشراء: «اشتريت» يبدأ عدّ الجرامات من جديد (بعد تأكيد).",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "set_restock_limit", "description": "تغيير حد تنبيه الشراء بالجرامات (بعد تأكيد).",
     "parameters": {"type": "object", "properties": {"grams": {"type": "number"}}, "required": ["grams"]}}},
    {"type": "function", "function": {"name": "backup_now", "description": "نسخة احتياطية الآن.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "sync_now", "description": "مزامنة البرنامج مع الموقع الآن (إرسال المبيعات وجلب القطع والأسعار).", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "run_sql",
     "description": "استعلام قراءة فقط (SELECT واحد) لأي سؤال ما تغطيه الأدوات. الجداول: invoices(number,kind sale/purchase,total,status ok/void,created_at,customer_name,customer_phone,pay_method), invoice_items(invoice_id,description,karat,weight,line_total,making,making_discount), pieces(code,type,title,karat,weight,status available/sold/reserved/inactive,created_at), customers(name,phone,created_at), debts(phone,name,ts,kind sale/receipt,amount,invoice,due), vouchers(number,kind,phone,name,amount,ts), shifts(opened_at,closed_at,opening_cash,counted_cash,expected_cash), stocktakes(started_at,closed_at,status,result), reservations(number,status,deposit,created_at), suppliers(name), supplier_tx(supplier_id,kind,grams,amount,ts), prices(k21_sell,k21_buy,created_at), notifications(ts,kind,title).",
     "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}}},
]


def ar_norm(v):
    """The same name however it is written: hamzas, ة/ه, ى/ي, tashkeel, «عبد الله»/«عبدالله»."""
    v = re.sub(r"[ً-ْٰـ]", "", str(v or ""))
    v = re.sub(r"[أإآٱ]", "ا", v).replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    v = re.sub(r"\bعبد\s+", "عبد", v)
    return " ".join(re.sub(r"[^\w\s]", " ", v).split())


def _lev(a, b):
    if a == b:
        return 0
    p = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        c = [i]
        for j, cb in enumerate(b, 1):
            c.append(min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (ca != cb)))
        p = c
    return p[-1]


def name_score(q, n):
    q, n = ar_norm(q), ar_norm(n)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    if n.startswith(q):
        return .93
    if q in n:
        return .88
    r = lambda x, y: 1 - _lev(x, y) / max(len(x), len(y))
    qt, nt = q.split(), n.split()
    tok = sum(max(r(t, u) for u in nt) for t in qt) / len(qt)
    return max(r(q, n), tok * .95)


def _num(v):
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


class ShopAssistant:
    def __init__(self, store, lock, ask_model):
        """ask_model(payload) -> the model's message dict (through the shop's server)."""
        self.s, self.lock, self.ask_model = store, lock, ask_model
        self.history = []

    # ------------------------------------------------------------------ dates
    @staticmethod
    def _d(v, default):
        try:
            return dt.date.fromisoformat(str(v)[:10]).isoformat()
        except (TypeError, ValueError):
            return loose_date(v) or default

    def _range(self, a, b):
        today = dt.date.today().isoformat()
        a = self._d(a, today)
        b = self._d(b, a)
        return (a, b) if a <= b else (b, a)

    # ------------------------------------------------------------------ tools (read-only)
    def tool(self, name, args):
        f = getattr(self, "t_" + name, None)
        if not f:
            return {"error": "أداة غير معروفة"}, None
        return f(**{k: v for k, v in (args or {}).items() if v not in (None, "")})

    def _period(self, a, b):
        import reports
        return reports.figures(self.s, a, b)

    def t_sales_report(self, date_from=None, date_to=None, group=None):
        a, b = self._range(date_from, date_to)
        cur = self._period(a, b)
        da, db = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
        span = (db - da).days + 1
        pa, pb = (da - dt.timedelta(days=span)).isoformat(), (da - dt.timedelta(days=1)).isoformat()
        prev = self._period(pa, pb)
        group = group or ("day" if span <= 62 else "month" if span <= 800 else "year")
        n = {"day": 10, "month": 7, "year": 4}[group]
        rows = self.s.q(f"""SELECT substr(i.created_at,1,{n}) k, COUNT(DISTINCT i.id) invoices, ROUND(SUM(ii.line_total),2) amount,
                            ROUND(SUM(ii.weight),3) grams FROM invoices i JOIN invoice_items ii ON ii.invoice_id=i.id
                            WHERE i.kind='sale' AND i.status='ok' AND COALESCE(ii.outside,0)=0 AND substr(i.created_at,1,10) BETWEEN ? AND ?
                            GROUP BY k ORDER BY k""", (a, b))
        out = {"from": a, "to": b, "days": span, "group": group, **cur, "previous_period": {"from": pa, "to": pb, **prev}, "by": rows}
        return out, {"type": "stats", "from": a, "to": b, "cur": cur, "prev": prev, "by": rows, "group": group}

    def t_stocktake_report(self, date=None, date_from=None, date_to=None):
        if date:
            day = loose_date(date)
            if not day:
                return {"error": "ما فهمت التاريخ «%s»، قله مثل 19/6" % date}, None
            date_from = date_to = day
        if date_from or date_to:
            a, b = self._range(date_from, date_to)
            ids = self.s.q("SELECT id FROM stocktakes WHERE substr(started_at,1,10) BETWEEN ? AND ? ORDER BY started_at DESC LIMIT 7", (a, b))
        else:
            a = b = None
            ids = self.s.q("SELECT id FROM stocktakes ORDER BY started_at DESC LIMIT 1")
        if not ids:
            last = self.s.one("SELECT substr(started_at,1,10) d FROM stocktakes WHERE substr(started_at,1,10)<=? ORDER BY started_at DESC LIMIT 1",
                              (b or "9999",))
            return {"found": False, "from": a, "to": b, "last_stocktake_before": last and last["d"],
                    "note": "ما فيه جرد في هذا اليوم"}, None
        rows = []
        for r in ids:
            t = ops.stocktake_get(self.s, r["id"])
            res = t.get("result") if t["status"] == "closed" and isinstance(t.get("result"), dict) else t
            u = self.s.one("SELECT name FROM users WHERE id=?", (t.get("user_id"),)) or {}
            mins = None
            try:
                end = t.get("closed_at") or dt.datetime.now().isoformat(sep=" ", timespec="seconds")
                mins = int((dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(t["started_at"])).total_seconds() // 60)
            except Exception:
                pass
            rows.append({"id": t["id"], "open": t["status"] != "closed", "started_at": t["started_at"], "closed_at": t.get("closed_at"),
                         "by": u.get("name") or "", "minutes": mins,
                         "expected_n": res.get("expected_n"), "found_n": res.get("found_n"),
                         "expected_g": res.get("expected_g"), "found_g": res.get("found_g"),
                         "missing": [{"code": m.get("code"), "title": m.get("title") or m.get("type") or "", "weight": m.get("weight")}
                                     for m in (res.get("missing") or [])][:40],
                         "missing_n": len(res.get("missing") or []),
                         "extra": [{"code": x.get("code"), "why": x.get("why")} for x in (res.get("extra") or [])][:20]})
        out = {"found": True, "from": a, "to": b, "stocktakes": rows}
        return out, {"type": "counts", "from": a, "to": b, "rows": rows}

    def t_find_invoices(self, customer=None, phone=None, number=None, date=None, date_from=None, date_to=None, kind="sale", limit=20):
        s, kind = self.s, ("purchase" if kind == "purchase" else "sale")
        if date:
            day = loose_date(date)
            if not day:
                return {"error": "ما فهمت التاريخ «%s»، قله مثل 19/6" % date}, None
            date_from = date_to = day
        base = "SELECT number, created_at, customer_name, customer_phone, total, status, pay_method FROM invoices WHERE kind=?"
        args = [kind]
        if number:
            base += " AND number LIKE ?"
            args.append("%" + str(number).strip().upper())
        if phone:
            d = ops._norm_phone(phone)[-7:]
            base += " AND REPLACE(REPLACE(customer_phone,' ',''),'-','') LIKE ?"
            args.append("%" + d + "%")

        def scored(rows):
            sc = [(name_score(customer, r["customer_name"]), r) for r in rows]
            return sc, max([x for x, _ in sc] or [0])

        def by_name(rows, floor=0):
            if not customer:
                return rows
            sc, best = scored(rows)
            best = max(best, floor)
            cut = .99 if best >= .99 else .75 if best >= .75 else .62
            return [r for x, r in sc if x >= cut]

        sql, a, b, note = base, None, None, None
        if date_from or date_to:
            a, b = self._range(date_from, date_to)
            sql += " AND substr(created_at,1,10) BETWEEN ? AND ?"
        # a short or misheard name («نشوان ملهي» for «نشوان أحمد محمد ملهي»): the closest customer over all his invoices
        # decides who is meant, so another, merely similar name on that day isn't taken for him
        floor = scored(s.q(base + " ORDER BY created_at DESC LIMIT 3000", tuple(args)))[1] if customer and a else 0
        rows = by_name(s.q(sql + " ORDER BY created_at DESC LIMIT 1500", tuple(args + ([a, b] if a else []))), floor)
        if not rows and a and (customer or phone):
            # nothing that day: the same customer's invoices nearest to it
            near = by_name(s.q(base + " ORDER BY created_at DESC LIMIT 1500", tuple(args)))
            mid = dt.date.fromisoformat(a)
            near.sort(key=lambda r: abs((dt.date.fromisoformat(r["created_at"][:10]) - mid).days))
            rows = near[:3]
            if rows:
                note = "ما فيه فاتورة له بتاريخ %s؛ هذي أقرب فواتيره لذاك اليوم" % (a if a == b else a + " إلى " + b)
        rows = rows[: max(1, min(int(limit or 20), 50))]
        rows = [dict(r) for r in rows]
        if len(rows) <= 3:
            for r in rows:
                r["items"] = [dict(x) for x in s.q("""SELECT ii.description, ii.karat, ROUND(ii.weight,2) weight, ii.line_total FROM invoice_items ii
                                                      JOIN invoices i ON i.id=ii.invoice_id WHERE i.number=? ORDER BY ii.rowid""", (r["number"],))]
        tot = round(sum(r["total"] for r in rows if r["status"] == "ok"), 2)
        names = sorted({r["customer_name"] or "" for r in rows})
        out = {"count": len(rows), "total_ok": tot, "customers_found": names[:8], "invoices": rows}
        if a:
            out["date_from"], out["date_to"] = a, b
        if note:
            out["note"] = note
        return (out, {"type": "invoices", "kind": kind, "rows": rows, "total": tot, "note": note,
                      "day": a if a and a == b and not note else "", "customer": names[0] if len(names) == 1 else ""})

    def _customers_like(self, q):
        s = self.s
        digits = re.sub(r"\D", "", str(q))
        cands = {}
        for r in s.q("SELECT name, phone FROM customers"):
            cands[ops._norm_phone(r["phone"])] = r["name"]
        for r in s.q("SELECT MAX(customer_name) name, customer_phone phone FROM invoices WHERE customer_phone IS NOT NULL AND customer_phone!='' GROUP BY customer_phone"):
            cands.setdefault(ops._norm_phone(r["phone"]), r["name"])
        for r in s.q("SELECT MAX(name) name, phone FROM debts GROUP BY phone"):
            cands.setdefault(ops._norm_phone(r["phone"]), r["name"])
        if len(digits) >= 4:
            return [(1.0, n, p) for p, n in cands.items() if p and p.endswith(digits[-9:]) or (len(digits) <= 6 and p.endswith(digits))]
        sc = sorted(((name_score(q, n), n, p) for p, n in cands.items() if n), reverse=True)
        best = sc[0][0] if sc else 0
        cut = .99 if best >= .99 else .75 if best >= .75 else .62
        out = [x for x in sc if x[0] >= cut][:6]
        if not out:                          # a name with no phone at all: only in invoices
            for r in s.q("SELECT DISTINCT customer_name name FROM invoices WHERE customer_name IS NOT NULL AND customer_name!=''"):
                x = name_score(q, r["name"])
                if x >= .75:
                    out.append((x, r["name"], ""))
            out = sorted(out, reverse=True)[:6]
        return out

    def t_customer_account(self, name_or_phone):
        s = self.s
        found = self._customers_like(name_or_phone)
        if not found:
            return {"found": 0, "note": "ما لقيت عميل بهذا الاسم أو الرقم"}, None
        if len(found) > 1 and found[0][0] < .99:
            return ({"found": len(found), "choose_one": [{"name": n, "phone": p} for _, n, p in found]},
                    {"type": "choose", "rows": [{"name": n, "phone": p} for _, n, p in found]})
        same = [f for f in found if f[0] >= .99]
        if len(same) > 1:
            return ({"found": len(same), "choose_one": [{"name": n, "phone": p} for _, n, p in same]},
                    {"type": "choose", "rows": [{"name": n, "phone": p} for _, n, p in same]})
        _, name, ph = found[0]
        today = dt.date.today()
        if ph:
            inv = s.q("SELECT number, created_at, total, status FROM invoices WHERE kind='sale' ORDER BY created_at DESC")
            inv = [r for r in s.q("SELECT number, created_at, total, status, customer_phone FROM invoices WHERE kind='sale' ORDER BY created_at DESC")
                   if ops._norm_phone(r["customer_phone"]) == ph]
        else:
            inv = s.q("SELECT number, created_at, total, status FROM invoices WHERE kind='sale' AND customer_name=? ORDER BY created_at DESC", (name,))
        ok = [r for r in inv if r["status"] == "ok"]
        acc = {"name": name, "phone": ph, "purchases": len(ok), "purchases_total": round(sum(r["total"] for r in ok), 2),
               "last_purchase": ok[0]["created_at"][:10] if ok else "", "recent_invoices": [r["number"] for r in ok[:5]]}
        owed, due, late, last_pay, lines = 0.0, "", 0, "", []
        if ph:
            import ledger
            ledger.ensure(s)
            st = ledger.statement(s, ph)
            owed = st["owed"]
            d = s.one("SELECT MIN(due) d FROM debts WHERE phone=? AND kind='sale' AND due IS NOT NULL", (ph,)) or {}
            due = d.get("d") or ""
            if due and owed > 0.005 and due < today.isoformat():
                late = (today - dt.date.fromisoformat(due)).days
            p = s.one("SELECT MAX(ts) t, (SELECT -amount FROM debts WHERE phone=? AND kind='receipt' ORDER BY id DESC LIMIT 1) a FROM debts WHERE phone=? AND kind='receipt'", (ph, ph)) or {}
            last_pay = (p.get("t") or "")[:10]
            lines = [{"date": (r["ts"] or "")[:10], "kind": "دين" if r["amount"] > 0 else "سداد", "amount": abs(r["amount"]),
                      "invoice": r.get("invoice") or "", "voucher": r.get("voucher") or "", "due": r.get("due") or "", "balance": r["running"]}
                     for r in st["lines"][:12]]
            acc["last_payment_amount"] = _num(p.get("a"))
        acc.update({"owes": round(owed, 2), "due_date": due, "days_late": late, "last_payment": last_pay, "debt_lines": lines})
        return acc, {"type": "customer", **acc}

    def t_debtors(self, only_late=False):
        import ledger
        ledger.ensure(self.s)
        today = dt.date.today()
        rows = []
        for r in ledger.debtors(self.s):
            if r["owed"] <= 0.005:
                continue
            late = (today - dt.date.fromisoformat(r["due"])).days if r.get("late") else 0
            if only_late and not late:
                continue
            rows.append({"name": r["name"] or "", "phone": r["phone"], "owes": r["owed"], "due_date": r["due"], "days_late": late})
        rows.sort(key=lambda r: (-r["days_late"], -r["owes"]))
        tot = round(sum(r["owes"] for r in rows), 2)
        return {"count": len(rows), "total": tot, "rows": rows[:40]}, {"type": "debtors", "rows": rows[:40], "total": tot}

    def t_stock(self, q=None):
        s = self.s
        if q:
            qq = str(q).strip()
            rows = s.q("""SELECT code, type, title, karat, weight, status, created_at FROM pieces
                          WHERE code=? OR title LIKE ? OR type LIKE ? ORDER BY status='available' DESC, created_at DESC LIMIT 25""",
                       (qq.upper(), "%" + qq + "%", "%" + qq + "%"))
            if not rows:
                rows = [r for r in s.q("SELECT code, type, title, karat, weight, status, created_at FROM pieces ORDER BY created_at DESC LIMIT 2000")
                        if name_score(qq, (r["title"] or "") + " " + (r["type"] or "")) >= .7][:25]
            return {"count": len(rows), "pieces": rows}, {"type": "pieces", "rows": rows}
        by = s.q("""SELECT type kind, COUNT(*) pieces, ROUND(SUM(weight),2) grams FROM pieces WHERE status='available'
                    GROUP BY type ORDER BY pieces DESC""")
        tot = s.one("SELECT COUNT(*) n, ROUND(COALESCE(SUM(weight),0),2) g FROM pieces WHERE status='available'")
        res = s.one("SELECT COUNT(*) n FROM pieces WHERE status='reserved'")["n"]
        return ({"available_pieces": tot["n"], "available_grams": tot["g"], "reserved": res, "by_kind": by},
                {"type": "stock", "by": by, "n": tot["n"], "g": tot["g"], "reserved": res})

    def t_today_status(self):
        s = self.s
        today = dt.date.today().isoformat()
        owner = s.one("SELECT id FROM users WHERE role='owner' AND active=1 LIMIT 1")
        sh = ops.current_shift(s, owner["id"]) if owner else None
        st = s.one("SELECT status, started_at, closed_at FROM stocktakes WHERE substr(started_at,1,10)=? ORDER BY started_at DESC LIMIT 1", (today,))
        rs = ops.restock_state(s)
        p = s.current_prices() or {}
        out = {"date": today, "shift": ({"open": True, "opened_at": sh["opened_at"], "opened_by": sh.get("opened_by"),
                                         "opening_cash": sh["opening_cash"], "expected_in_drawer_now": sh["expected_now"],
                                         "sales_in_shift": sh["sales_amount"], "invoices_in_shift": sh["sales_n"]} if sh else {"open": False}),
               "today": self._period(today, today),
               "stocktake_today": ({"status": "مفتوح" if st["status"] == "open" else "انتهى", "started_at": st["started_at"]} if st else "ما انعمل جرد اليوم"),
               "restock": {"grams_since_last_purchase": round(rs["sold_g"], 2), "alert_at_grams": rs["threshold_g"], "due": rs["due"]},
               "prices": {k: p.get(k) for k in ("k21_sell", "k21_buy", "pound_sell", "pound_buy", "created_at")} if p else "ما فيه سعر معتمد",
               "till_lock": ops.till_lock(s, owner["id"]) if owner else ""}
        return out, {"type": "status", **out}

    def t_guide(self, topic):
        hits = guide_search(topic, 3)
        if not hits:
            return {"note": "ما لقيت هذا في الدليل", "topics": guide_index()}, None
        return ({"sections": [{"title": h["title"], "steps": h["steps"], "notes": h.get("notes", [])} for h in hits]},
                {"type": "guide", "rows": [{"title": h["title"], "steps": h["steps"], "notes": h.get("notes", []), "view": h.get("view", "")} for h in hits[:2]]})

    # ---- the few things it may do (the screen carries them out)
    def t_print_invoice(self, number, copies="both", confirmed=False):
        no = str(number).strip().upper()
        inv = self.s.one("SELECT number, created_at, customer_name, total, status, kind FROM invoices WHERE number=? OR number LIKE ?", (no, "%" + no))
        if not inv:
            return {"error": "ما لقيت فاتورة بهذا الرقم"}, None
        if inv["kind"] != "sale":
            return {"error": "هذي فاتورة شراء، تنطبع من شاشة الفواتير"}, None
        label = "فاتورة %s · %s · %s ريال · %s" % (inv["number"], inv["customer_name"] or "بدون اسم", "{:,.0f}".format(inv["total"]), inv["created_at"][:10])
        copies = copies if copies in ("both", "customer", "shop") else "both"
        card = {"type": "action", "do": "print_invoice", "params": {"number": inv["number"], "copies": copies}, "label": label, "need": "confirm", "auto": bool(confirmed)}
        return ({"done": "انرسلت للطابعة" if confirmed else "بانتظار تأكيد صاحب المحل", "invoice": dict(inv), "void": inv["status"] == "void"}, card)

    def t_print_label(self, code, copies=1, confirmed=False):
        p = self.s.one("SELECT code, type, title, weight FROM pieces WHERE code=?", (str(code).strip().upper(),))
        if not p:
            return {"error": "ما لقيت قطعة بهذا الرمز"}, None
        n = max(1, min(int(copies or 1), 10))
        label = "ملصق %s · %s · %s جم%s" % (p["code"], p["title"] or p["type"], p["weight"], " × %d" % n if n > 1 else "")
        return ({"done": "انرسل للطابعة" if confirmed else "بانتظار التأكيد", "piece": dict(p)},
                {"type": "action", "do": "print_label", "params": {"code": p["code"], "copies": n}, "label": label, "need": "confirm", "auto": bool(confirmed)})

    def t_adjust_print(self, move_right_mm=0, move_down_mm=0, size_change_percent=0, margin_mm=None, reset=False,
                       ink_change_percent=0, label_ink_change_percent=0):
        ch = {"dx": max(-10.0, min(10.0, _num(move_right_mm))), "dy": max(-10.0, min(10.0, _num(move_down_mm))),
              "scale": max(-15.0, min(15.0, _num(size_change_percent))), "reset": bool(reset),
              "ink": max(-50.0, min(50.0, _num(ink_change_percent))), "label_ink": max(-50.0, min(50.0, _num(label_ink_change_percent)))}
        if margin_mm is not None:
            ch["margin"] = max(0.0, min(5.0, _num(margin_mm)))
        return ({"done": "تطبّق الضبط وانحفظ", "change": ch}, {"type": "action", "do": "adjust_print", "params": ch, "auto": True, "need": "none",
                                                              "label": "ضبط طباعة الفاتورة"})

    def t_set_theme(self, mode):
        mode = "dark" if mode == "dark" else "light"
        return {"done": "تغيّر الشكل"}, {"type": "action", "do": "theme", "params": {"mode": mode}, "auto": True, "need": "none",
                                         "label": "الوضع الليلي" if mode == "dark" else "الوضع النهاري"}

    def t_open_screen(self, screen):
        return {"done": "انفتحت الشاشة"}, {"type": "action", "do": "open", "params": {"screen": str(screen)}, "auto": True, "need": "none", "label": "فتح الشاشة"}

    def _act(self, do, label, need="confirm", **params):
        return {"type": "action", "do": do, "label": label, "need": need, "params": params, "auto": False}

    def t_send_invoice_whatsapp(self, number):
        inv = self.s.one("SELECT number, customer_name, customer_phone, total FROM invoices WHERE kind='sale' AND (number=? OR number LIKE ?)",
                         (str(number).upper(), "%" + str(number).upper()))
        if not inv:
            return {"error": "ما لقيت الفاتورة"}, None
        return ({"waiting": "تأكيد", "invoice": dict(inv)},
                self._act("whatsapp", "إرسال فاتورة %s إلى %s %s" % (inv["number"], inv["customer_name"] or "العميل", inv["customer_phone"] or "(بدون رقم)"), number=inv["number"]))

    def t_open_shift(self, opening_cash=None):
        owner = self.s.one("SELECT id FROM users WHERE role='owner' AND active=1 LIMIT 1")
        if owner and ops.current_shift(self.s, owner["id"]):
            return {"note": "الوردية مفتوحة من قبل"}, None
        return {"waiting": "تأكيد"}, self._act("shift_open", "فتح الوردية", "cash", cash=_num(opening_cash))

    def t_close_shift(self, counted_cash=None):
        owner = self.s.one("SELECT id FROM users WHERE role='owner' AND active=1 LIMIT 1")
        sh = ops.current_shift(self.s, owner["id"]) if owner else None
        if not sh:
            return {"note": "ما فيه وردية مفتوحة"}, None
        return ({"waiting": "المعدود وكلمة السر", "expected_in_drawer": sh["expected_now"]},
                self._act("shift_close", "إغلاق الوردية — المتوقع في الدرج %s ريال" % "{:,.0f}".format(sh["expected_now"]), "cash_password", cash=_num(counted_cash) if counted_cash is not None else None))

    def t_close_day_flow(self):
        owner = self.s.one("SELECT id FROM users WHERE role='owner' AND active=1 LIMIT 1")
        d = ops.day_status(self.s, owner["id"]) if owner else {}
        return ({"stocktake_today": d.get("count") or "ما بدأ", "shift_open": d.get("shift"), "day_closed": d.get("closed")},
                {"type": "closeday", "auto": False, "status": d})

    def t_start_stocktake(self):
        open_ = self.s.one("SELECT id FROM stocktakes WHERE status='open' ORDER BY started_at DESC LIMIT 1")
        return ({"waiting": "كلمة السر", "already_open": bool(open_)},
                {"type": "stocktake", "auto": False, "open_id": open_["id"] if open_ else ""})

    def t_set_prices(self, k21_sell, k21_buy, pound_sell=None, pound_buy=None):
        a, b = _num(k21_sell), _num(k21_buy)
        if not (a > 0 and b > 0) or b > a:
            return {"error": "الأسعار غير منطقية (الشراء لازم أقل من البيع)"}, None
        prm = {"k21_sell": a, "k21_buy": b}
        if pound_sell:
            prm["pound_sell"] = _num(pound_sell)
        if pound_buy:
            prm["pound_buy"] = _num(pound_buy)
        old = self.s.current_prices() or {}
        lab = "اعتماد سعر جرام 21: بيع %s · شراء %s" % ("{:,.0f}".format(a), "{:,.0f}".format(b))
        if old.get("k21_sell"):
            lab += " (السابق %s / %s)" % ("{:,.0f}".format(old["k21_sell"]), "{:,.0f}".format(old["k21_buy"]))
        return {"waiting": "تأكيد بكلمة السر"}, self._act("set_prices", lab, "password", **prm)

    def t_restock_done(self):
        return {"waiting": "تأكيد"}, self._act("restock_done", "اشتريت بضاعة — يبدأ عدّ الجرامات من جديد")

    def t_set_restock_limit(self, grams):
        g = max(0, int(_num(grams)))
        return {"waiting": "تأكيد"}, self._act("restock_limit", "تنبيه الشراء كل %d جرام" % g, grams=g)

    def t_backup_now(self):
        return {"waiting": "تأكيد"}, self._act("backup", "نسخة احتياطية الآن")

    def t_sync_now(self):
        return {"done": "بدأت المزامنة"}, dict(self._act("sync", "مزامنة مع الموقع"), auto=True)

    def t_run_sql(self, sql):
        sql = str(sql or "").strip().rstrip(";")
        if not re.match(r"(?is)^\s*(select|with)\b", sql) or ";" in sql or re.search(
                r"(?i)\b(attach|pragma|insert|update|delete|drop|alter|create|replace|vacuum|load_extension)\b", sql):
            return {"error": "مسموح استعلام قراءة واحد فقط (SELECT)"}, None
        if re.search(r"(?i)\b(users|settings|sessions|audit|seller_ids)\b", sql):
            return {"error": "هذا الجدول محمي"}, None
        db = sqlite3.connect("file:%s?mode=ro" % self.s.path, uri=True)
        db.row_factory = sqlite3.Row
        try:
            rows = [dict(r) for r in db.execute(sql).fetchmany(200)]
            return {"rows": rows, "n": len(rows)}, None
        except Exception as e:
            return {"error": str(e)[:200]}, None
        finally:
            db.close()

    # ------------------------------------------------------------------ the conversation
    def system(self):
        t = dt.date.today()
        return (PROMPT + "\nتاريخ اليوم: %s (%s، %d %s %d). مواضيع الدليل: %s"
                % (t.isoformat(), WEEKDAYS[t.weekday()], t.day, MONTHS[t.month - 1], t.year, "، ".join(guide_index())))

    def ask(self, message, context=None):
        message = str(message or "").strip()[:1500]
        if not message:
            return {"text": "", "cards": []}
        sysmsg = self.system()
        if context:
            sysmsg += "\nإعدادات طباعة الفاتورة الحالية في هذا الجهاز: " + json.dumps(context, ensure_ascii=False)[:400]
        msgs = [{"role": "system", "content": sysmsg}] + self.history[-12:] + [{"role": "user", "content": message}]
        cards, text = [], ""
        for rnd in range(6):
            m = self.ask_model({"messages": msgs, "tools": TOOLS, "tool_choice": "none" if rnd == 5 else "auto"})
            calls = m.get("tool_calls") or []
            if not calls:
                text = m.get("content") or ""
                break
            msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
            for c in calls:
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except ValueError:
                    args = {}
                try:
                    with self.lock:
                        res, card = self.tool(c["function"]["name"], args)
                except Exception as e:
                    res, card = {"error": str(e)[:200]}, None
                if card:
                    cards = [x for x in cards if x["type"] != card["type"] or card["type"] == "action"] + [card]
                    card["id"] = "c%d" % (len(self.history) * 10 + len(cards))
                msgs.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(res, ensure_ascii=False, default=str)[:14000]})
        text = (text or "ما قدرت أطلع جواب الحين، جرّب تسأل بطريقة ثانية.").replace("**", "").strip()
        self.history += [{"role": "user", "content": message}, {"role": "assistant", "content": text[:2000]}]
        self.history = self.history[-16:]
        acts = [c for c in cards if c["type"] == "action"]
        return {"text": text, "cards": [c for c in cards if c["type"] != "action"][-3:] + acts[-4:]}

    def note(self, text):
        """What happened after a card was confirmed on the screen, so the conversation knows (no model call)."""
        self.history.append({"role": "assistant", "content": str(text)[:600]})
        self.history = self.history[-16:]

    def reset(self):
        self.history = []


def server_model(url, key, timeout=60):
    """The language model through the shop's server (which keeps the key): payload in, the model's message out."""
    def ask(payload):
        body = json.dumps(dict(payload, key=key), ensure_ascii=False).encode()
        req = urllib.request.Request(url.rstrip("/") + "/api/pos/ai", body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())["message"]
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("error")
            except Exception:
                msg = None
            raise RuntimeError(msg or "السيرفر ما رد (%s)" % e.code)
        except OSError:
            raise RuntimeError("ما فيه إنترنت — المساعد يحتاج اتصال")
    return ask
