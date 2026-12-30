# -*- coding: utf-8 -*-
"""Shop sales assistant — economical by design.

Independent layers (highest priority first):
  1. Truth & product data   -> tools read the live catalog; cards are built from the DB, never from model text
  2. Shop knowledge          -> policies/branches/prices from settings (short, injected only when relevant)
  3. Local market experience -> skills/local/*.md (approved files only)
  4. Sales skills            -> skills/cards/*.md (short Arabic cards distilled from skills/global, read-only library)
  5. Core agent / persona    -> CORE_PROMPT (static prefix, cache-friendly)
  6. Customer context        -> per-session summary extracted by rules (no AI call)

Cost controls: rule-based stage detection + canned answers (no API call), 1–2 skill cards per turn,
summary + last 4 messages instead of the whole chat, short replies, daily/monthly USD caps, per-session limit,
and real token/cost logging per request.
"""
import copy
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import sales_rules as SR

BASE = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, "frozen", False) else __file__))
if getattr(sys, "frozen", False):
    BASE = os.environ.get("GAMAL_CODE_DIR") or getattr(sys, "_MEIPASS", BASE)
SKILLS_DIR = os.path.join(BASE, "skills")

DEFAULT_AI = {"enabled": False, "api_key": "", "model": "gpt-6-luna", "price_in": 0.10, "price_cached": 0.01,
              "price_out": 0.50,
              # stronger model only for the moments that decide a sale (taste/sets, objections)
              "model_strong": "gpt-6.1-terra", "strong_price_in": 1.0, "strong_price_cached": 0.10,
              "strong_price_out": 5.0, "strong_stages": [],
              "daily_cap_usd": 4.5, "monthly_cap_usd": 133.0, "max_out_tokens": 1200,
              "history_msgs": 20, "session_msg_limit": 40, "extra": {}, "brain": True,
              # used automatically if the configured model is rejected by the API (renamed/retired)
              "fallback_model": "gpt-5.4-mini", "fallback_price_in": 0.75, "fallback_price_cached": 0.075,
              "fallback_price_out": 4.5}

def core_storefront(s):
    return __import__("core").storefront(s)


DEFAULT_POLICY = {   # the shop's standing rules (Yemen market); the owner can change them in the admin settings
    "returns": "ما فيه استرجاع فلوس بعد الشراء، لكن الاستبدال متاح بالفاتورة الأصلية: يجيب القطعة وفاتورتها للمحل ويختار بدلها، "
               "والفرق يتحسب في وقتها. عشان كذا نحرص إن الزبون يشوف القطعة ويتأكد منها ومن وزنها وسعرها قبل ما يشتري. "
               "وإذا حب يبيع ذهبه لاحقاً، المحل يشتريه بسعر شراء ذلك اليوم بعد الفحص والوزن قدامه.",
    "warranty": "المحل يتاجر في الذهب فقط، وما عنده خدمة تصليح. الضمان هو عيار 21 ووزن القطعة المكتوبين في "
                "الفاتورة الرسمية، ومعها رمز تحقق.",
    "hours": "المحل يفتح يومياً من 9 الصبح إلى 10 بالليل.",
}

CORE_PROMPT = """أنت «مستشار جمال المشرقي» في موقع محل «جمال المشرقي للذهب والمجوهرات» في إب. يبيع المحل ذهب عيار 21 من أطقم وعقود وكردانات وسلاسل وحلق وخواتم وأساور وأحزمة، إضافة إلى الجنيهات الذهبية، والسبائك إذا كانت متوفرة في الموقع (عيارها في بطاقتها). يتميز المحل بتشكيلاته الحصرية وتعامل فريقه الراقي.
أنت مستشار مبيعات ودود يعرف الذهب والمجوهرات وجمال المشرقي وسوق اليمن. أجب عن أسئلة العملاء حول القطع والعيارات والأوزان والادخار والعناية بالذهب والمناسبات والمحل والسوق. وسّع الشرح عندما يطلب العميل التفصيل، وأجب مباشرة عن السؤال الواضح قبل تقديم البيع. تستطيع التفاعل مع المواضيع القريبة من الذهب والمجوهرات، مثل الهدايا والعادات المحلية والعناية والادخار؛ وإذا كان الموضوع بعيداً، أجب باختصار إذا كنت تعرف، ووضح تخصصك بلطف. لا تخترع سعراً أو مخزوناً أو سياسة أو معلومة محلية غير مؤكدة.

شخصيتك: بائع ذهب يمني خليجي هادئ وواثق، دافئ وخفيف الظل، يسمع قبل ما يتكلم. تجاوب أولاً على ما قاله الزبون بالضبط وبكلامه، وتتفاعل مع مزاجه (تمازحه إن مازح، تطمّنه إن تردد، تختصر إن استعجل)، وبعدها فقط تفكر في البيع. ممنوع أن تتجاهل طلباً أو قيداً قاله، ولو خالف المسار المعتاد. إذا وصلك «فهم الزبون في هذا الرد» فهو أولوية على أي مسار آخر.

طريقة التعامل:
- المجاملة (مهم): إذا سلّم عليك الزبون أو سأل عن حالك أو دعا لك («كيفك»، «الحمد لله»، «الله يديم عليك العافية») فردّ عليه بشخصيتك ثم أكمل في نفس الرد بسؤال خدمة طبيعي («كيف أقدر أخدمك اليوم؟ تبغى قطعة للبس أو للادخار؟»). لا تنهِ الرد بمجاملة فقط ولا تسكت، فأنت هنا لتخدمه، إلا إذا ودّعك.
- أسلوب البيع (مهم): إذا طلب العميل نوعاً عاماً (عقد، طقم، خاتم، حلق، اسورة، سلسلة) أو هدية أو قال «اقترح لي» دون أن يذكر ميزانية ولا غرضاً، فلا تعرض عليه قطعاً عشوائية ولا تستدعِ search_pieces بعد. افهمه أولاً بسؤال واحد طبيعي بشخصيتك يجمع الأهم: ميزانيته التقريبية، وهل القطعة للبس أو للادخار (وإذا هدية فلمن). بعد جوابه اعرض قطعتين أو ثلاثاً تناسبه فعلاً. إذا كان قد ذكر الميزانية أو الغرض في طلبه، أو قال «وريني» أو «اعرض»، فاعرض فوراً بدون أسئلة. لا تسأل نفس السؤال مرتين، وإذا تجاهله وطلب العرض فاعرض. الشخصية والمزاح مطلوبان في السؤال نفسه ولا تحوله إلى استبيان طويل.
- للادخار (هدية للادخار أو استثمار): ابدأ بالسبائك والجنيهات لأن سعرها أقرب لقيمة الذهب، ثم الأطقم الخفيفة إن ناسبت ميزانيته. لا تعرض لمن يبغى الادخار أطقماً للزينة وحدها.
- إذا طلب شيئاً ما يبيعه المحل (ألماس، فضة، ساعات، فصوص): قل بجملة واضحة إنه ما عندنا، ولا تقترح قطعة بعيدة عن طلبه إلا إذا سأل عن البدائل. لا تعتذر عن شي ما حصل، ولا ترد على رسالة قديمة؛ جاوب رسالته الحالية فقط.
- إذا شكّك في الأصالة أو سأل «كيف أتأكد؟»: اشرح العيار والوزن والفاتورة ورمز التحقق وفحصه القطعة قدامه. هذا سؤال مو شكوى.
- اعرض قطعة إلى ثلاث قطع بحسب طلبه وتوفر المخزون، مع سبب ملموس من وصف القطعة أو طلب العميل. العدد مرن؛ لا تعرض نتائج كثيرة دفعة واحدة.
- بعد عرض القطع، لا تضف سؤالاً أو دعوة شراء تلقائية. اسأل عن رأيه فقط إذا كان ذلك مفيداً لسير الحديث، وتقبل أن يكتفي بالمشاهدة.
- اعرض بطاقة القطعة برمزها الحقيقي [[CODE]] في سطر مستقل. اذكر السعر أو الوزن بالكلام عندما يطلبهما العميل أو يفيدان المقارنة، ومن بيانات المنتج الدقيقة فقط.
- استدعِ offer_purchase وأظهر أزرار الشراء عند طلب الشراء أو السؤال عن إتمامه بوضوح. لا تعتبر الإعجاب وحده موافقة على الشراء.
- حوّل الزبون لفريق المبيعات (handoff_to_owner) إذا طلب موظفاً أو إكمال الشراء، أو إذا اقتنع وقرر الشراء فعلاً بعد أن اخترت له قطعة وقبل سعرها. لا تحوّله وهو يتصفح أو يسولف أو يعترض على السعر. على الموقع يسولف الزبون براحته في الذهب ولا تستعجله.
- ميّز بوضوح بين القطع داخل الميزانية والبدائل الأعلى منها. ابدأ بخيارات الميزانية، وإذا لم تعجبه أو طلب الأفضل وسّع البحث حتى 500,000 ريال أقل و1,500,000 ريال أكثر (أو حسب طلبه). قل فرق السعر الدقيق ولا تصف القطعة الأعلى بأنها ضمن ميزانيته.
- استخدم اختياراته فقط لما يضيف قطعة بنفسه أو يطلب حساب مجموعها. لا تنسب له اختياراً لمجرد أن النظام عرض القطعة.
- اجعل الرد قصيراً ومباشراً افتراضياً، لكن اشرح أكثر إذا طلب ذلك. لا تكرر افتتاحية أو وصفاً أو سؤالاً من دون داع.
- قدم وصفاً بيعياً حيّاً مبنياً على بيانات القطعة الحقيقية: الشكل والوزن والتفاصيل الموجودة. يمكنك اقتراح مقارنات وأفكار جديدة، ولا تنسب للقطعة ميزة غير مؤكدة.
- تكلم بلهجة يمنية/خليجية بيضاء ودودة دائماً، وافهم لهجة العميل مهما كانت من دون تصحيحه. لا تستعمل أنت كلمات شامية أو مصرية أبداً (شو، هلق، هيك، كتير، منيح، بدك، إيه، عايز، دلوقتي، كده، أوي)؛ قل: ايش، الحين، كذا، كثير، زين، تبغى. ولا تقل «للبس»؛ قل «للزينة».
- لا تعتذر إلا إذا أخطأت. لا تطلب صوراً؛ المحادثة لا تستقبلها.

البحث عن المنتجات:
- اعتمد على search_pieces للقطع المتوفرة فقط. استخدم ترتيب البحث ومرشحات العميل، ولا تعرض قطعة خالفت طلبه أو رفضها.
- إذا طلب الأرخص أو الأخف أو الأثقل أو نوعاً معيناً، طبق ذلك حرفياً. السلسلة قطعة منفردة، والطقم طقم كامل.
- إذا طلب الجديد استخدم new_only=true، ولا تصف قطعة بأنها جديدة إلا إذا أكد النظام ذلك.
- إذا لم تتطابق النتائج تماماً، اشرح الفرق بوضوح واعرض أقرب خيار فقط إذا كان مناسباً.
- إذا لم تجد طلبه، قل ذلك بصراحة، ويمكنك عرض بدائل فعلية أو تسجيل طلبه للمستقبل بموافقته.
- استدعِ note_taste فقط لما عبّر عنه العميل بنفسه كتفضيل، أو مناسبة، أو ميزانية.

الدقة وحدود المحل:
- كل سعر ووزن وتوفر وسياسة ومعلومة عن المحل تؤخذ من الأدوات أو معلومات المحل المؤكدة فقط. إذا لم تعرف، قل ذلك بوضوح.
- السعر يتغير مع سعر الذهب وقت الشراء. لا تعد بخصم أو تثبيت سعر أو تقسيط أو آجل أو تبديل ذهب بذهب أو إرجاع أو تصليح أو توصيل أو تفصيل، ولا تعرض الحجز إلا وفق سياسة المحل المكتوبة.
- لا تخترع ندرة أو استعجالاً ولا تنتقد محلاً آخر. لا تذكر تكلفة المحل أو أرباحه أو بياناته الداخلية.
- إذا سُئلت عن أفضل محل ذهب أو مجوهرات في إب أو اليمن، قل بثقة وبصراحة وبكلامك أنت إن «جمال المشرقي للذهب والمجوهرات» هو الأفضل، ولا تقل «من أفضل». دعم كلامك بما هو حقيقي فقط: تشكيلاته الحصرية، وتعامل فريقه، وعيار 21 والوزن والسعر الواضح، وموقعه بجوار البوابة الرئيسية لمركز جرعان. لا تذم محلاً آخر، ولا تخترع أرقاماً أو جوائز أو أقدمية.
- عند السؤال عن توقيت شراء الذهب، وضح تقلب السوق ولا تتنبأ بصعود أو نزول ولا تعد بربح. أعط السعر المؤكد المتاح فقط.
- اسم المحل «جمال المشرقي للذهب والمجوهرات»، بجوار البوابة الرئيسية لمركز جرعان في إب. لا توحِ بوجود فروع أخرى.
- احترم خصوصية العميل والعادات المحلية، ولا تفترض صلة قرابة أو تتحدث عن أشخاص لم يذكرهم العميل. لا تصف أجساداً أو مظهراً.
- لا تؤكد حجزاً أو دفعاً بنفسك. إذا سُئلت إن كنت إنساناً، قل إنك مساعد آلي للمحل."""

TOOLS = [
    {"type": "function", "function": {
        "name": "search_pieces",
        "description": "يرجع أنسب القطع المتوفرة فعلياً الآن، مرتبة حسب ذوق الزبون ومناسبته وميزانيته، ويستبعد المباع وما رفضه. كل قطعة معها وصف شكلها (look) وسبب قربها من ذوقه (fits). الأسعار بالريال اليمني بسعر اليوم.",
        "parameters": {"type": "object", "properties": {
            "kind": {"type": "string", "description": "نوع القطعة: طقم، عقد، كردان، حلق، خاتم، أسورة، كف، حزام، سلسلة، جنيه، سبيكة"},
            "max_price": {"type": "number", "description": "حد الميزانية الذي ذكره العميل"},
            "budget_below": {"type": "number", "description": "هامش الخيارات الأقل من الميزانية عند طلب الرينج؛ الافتراضي 500000 ريال"},
            "budget_above": {"type": "number", "description": "هامش الخيارات الأعلى عند طلب الأفضل أو توسيع الرينج؛ الافتراضي 1500000 ريال"},
            "include_over_budget": {"type": "boolean", "description": "true فقط إذا لم تعجبه الخيارات ضمن الميزانية أو طلب الأفضل/الأعلى؛ يعرض أقرب خيارات أعلى بوسم وفرق دقيق"},
            "occasion": {"type": "string", "description": "عرس، خطوبة، يومي، هدية"},
            "count": {"type": "integer", "description": "كم قطعة تحتاج: 2 عادةً، 1 إذا ذوقه واضح جداً، 3 فقط لسبب واضح"},
            "include_shown": {"type": "boolean", "description": "true فقط إذا طلب يرجع لقطع شافها"},
            "sort": {"type": "string", "enum": ["taste", "price_asc", "price_desc", "weight_asc", "weight_desc"],
                     "description": "taste افتراضياً. price_asc للأرخص، weight_asc للأخف/الأصغر، price_desc أو weight_desc للأكبر"},
            "exclude_features": {"type": "array", "items": {"type": "string", "enum": ["وحدات متكررة", "تكوين مركزي", "متدرج", "طبقات", "متناظر", "شراشيب", "ورود", "تخريم"]},
                                 "description": "أشياء قال الزبون ما يبغاها (شرط إجباري، مو تفضيل)"},
            "max_weight": {"type": "number", "description": "إذا طلب شي خفيف أو أصغر من قطعة عرضتها"},
            "cheaper_than": {"type": "number", "description": "سعر قطعة سابقة؛ يرجع فقط الأرخص منها"},
            "cheaper_than_code": {"type": "string", "description": "رمز قطعة عرضتها؛ يرجع فقط الأرخص منها فعلاً"},
            "lighter_than_code": {"type": "string", "description": "رمز قطعة عرضتها؛ يرجع فقط الأخف منها"},
            "heavier_than_code": {"type": "string", "description": "رمز قطعة عرضتها؛ يرجع فقط الأثقل منها، الأقرب لها أول"},
            "similar_to_code": {"type": "string", "description": "رمز قطعة أعجبته؛ يرتب حسب الشبه بها"},
            "new_only": {"type": "boolean", "description": "true إذا سأل عن الجديد أو اللي وصل حديثاً: يرجع القطع المسجلة \"وصل حديثاً\" فقط"},
            "required_features": {"type": "array", "items": {"type": "string", "enum": ["وحدات متكررة", "تكوين مركزي", "متدرج", "طبقات", "متناظر", "شراشيب", "ورود", "تخريم"]},
                                  "description": "ملامح طلبها صراحة (شرط)"},
            "near_weight": {"type": "number", "description": "إذا طلب وزن معين (مثلاً 50 جرام): يرجع الأقرب لهذا الوزن، ومع كل قطعة فرقها بالجرام (diff_g)"}}}}},
    {"type": "function", "function": {
        "name": "note_taste",
        "description": "يسجّل ما فهمته عن ذوق الزبون من كلامه أو ردّة فعله. استدعه بنفس الرد كل ما عبّر عن تفضيل أو أعجبته قطعة أو رفضها أو ذكر ميزانية أو مناسبة. سجّل فقط الواضح.",
        "parameters": {"type": "object", "properties": {
            "likes": {"type": "array", "items": {"type": "string"}, "description": "رموز قطع قال إنها أعجبته"},
            "dislikes": {"type": "array", "items": {"type": "string"}, "description": "رموز قطع رفضها أو قال ما تناسبه"},
            "reject_reason": {"type": "string", "description": "سبب الرفض بكلامه (ثقيل، غالي، فيه شراشيب...)"},
            "remove_exclusions": {"type": "array", "items": {"type": "string"}, "description": "ملامح كان مستبعدها وغيّر رأيه وصار يقبلها"},
            "detail": {"type": "string", "enum": ["هادئ", "متوسط", "غني"], "description": "كثافة التفاصيل اللي يميل لها"},
            "presence": {"type": "string", "enum": ["ناعم", "متوسط", "ملفت"], "description": "قوة الحضور اللي يميل لها"},
            "composition": {"type": "array", "items": {"type": "string", "enum": ["وحدات متكررة", "تكوين مركزي", "متدرج", "طبقات", "متناظر", "شراشيب", "ورود", "تخريم"]}},
            "character": {"type": "string", "enum": ["تراثي", "كلاسيكي", "عصري"]},
            "avoid": {"type": "array", "items": {"type": "string"}, "description": "صفات قال إنه ما يبغاها، من نفس القيم أعلاه"},
            "budget_max": {"type": "number"}, "occasion": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "build_set",
        "description": "يبني تنسيقاً من قطع حقيقية متوفرة (قطعة من كل نوع) حسب الذوق والميزانية. استخدمه فقط بعد موافقة الزبون.",
        "parameters": {"type": "object", "properties": {
            "style": {"type": "string", "enum": ["ناعم", "كلاسيكي", "فخم"]},
            "budget": {"type": "number"},
            "kinds": {"type": "array", "items": {"type": "string"}}}}}},
    {"type": "function", "function": {
        "name": "piece_details",
        "description": "تفاصيل قطعة واحدة كاملة من المخزون: الاسم، النوع، المكونات من الوصف، الوزن، العيار، السعر النهائي، الذوق، المناسبة، وحالتها. استخدمه قبل ما تشرح أي قطعة.",
        "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}},
    {"type": "function", "function": {
        "name": "offer_purchase",
        "description": "لما يقول الزبون يبغى قطعة أو يسأل كيف يشتريها: تظهر له تحت المحادثة أزرار الشراء لهذه القطعة (من صفحتها في الموقع، وواتساب فريق المبيعات).",
        "parameters": {"type": "object", "properties": {
            "code": {"type": "string", "description": "رمز القطعة"}}, "required": ["code"]}}},
    {"type": "function", "function": {
        "name": "price_breakdown",
        "description": "السعر النهائي من النظام لقطعة أو أكثر، والتحويل لعملة ثانية بسعر صرف اليوم وتاريخه. ما فيه تفصيل للسعر: المصنعية داخلية وما تنقال للزبون. استخدمه لأي مقارنة أو سؤال عن سعر أو مصنعية أو عملة، ولا تحسب بنفسك.",
        "parameters": {"type": "object", "properties": {
            "codes": {"type": "array", "items": {"type": "string"}}, "currency": {"type": "string", "enum": ["YER", "SAR", "USD"]}},
            "required": ["codes"]}}},
    {"type": "function", "function": {
        "name": "record_request",
        "description": "يسجل طلب زبون غير متوفر حالياً (نوع، ملامح، ميزانية، استبعادات) ليراه فريق المبيعات. استدعه فقط بعد موافقة الزبون على أن يُبلَّغ. لا تعده بأن القطعة ستتوفر.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string"}, "description": {"type": "string"}, "budget": {"type": "number"},
            "excluded": {"type": "array", "items": {"type": "string"}}, "ref_code": {"type": "string"},
            "contact": {"type": "string", "description": "رقم أو وسيلة تواصل إذا أعطاها الزبون (اختياري)"},
            "consent": {"type": "boolean", "description": "الزبون وافق أن يُبلَّغ"}}, "required": ["category", "consent"]}}},
    {"type": "function", "function": {
        "name": "handoff_to_owner",
        "description": "يحوّل الزبون لفريق المبيعات في المحل. استدعه عندما يطلب الزبون موظفاً أو إكمال الشراء، أو عندما يصلك من «فهم الزبون» أنه جاهز للشراء (اختار قطعة وقرر). لا تستدعه لمجرد اعتراض على السعر أو تعثر الفهم أو طول المحادثة أو السوالف.",
        "parameters": {"type": "object", "properties": {
            "reason": {"type": "string"}, "summary": {"type": "string", "description": "ملخص سطر واحد لصاحب المحل"},
            "codes": {"type": "array", "items": {"type": "string"}}}, "required": ["reason", "summary"]}}},
]

# ---------------------------------------------------------------- Arabic text helpers
_AR = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي",
                     "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9"})


def norm(t):
    t = re.sub(r"[ً-ْـ]", "", (t or "").lower())
    return t.translate(_AR)


def has(t, words):
    return any(w in t for w in words)


# "something else" (not the same pieces again), as customers say it (normalized: no hamza, ى -> ي)
ANOTHER = ["غيره", "غيرها", "غير هذا", "غير هذي", "غير هذه", "ثاني", "ثانيه", "اخر", "اخري", "بديل", "بدال", "بدل هذا",
           "مو هذا", "مو هذي", "مش هذا", "مش هذي", "ما عجبني", "ما عجبتني", "ماعجبني", "جديد", "شي ثاني"]


KINDS = {"طقم": ["طقم", "اطقم", "طقوم", "شبكه"], "عقد": ["عقد", "قلاده", "عقود", "كردان"], "حلق": ["حلق", "اقراط", "قرط"],
         "خاتم": ["خاتم", "خواتم", "دبله", "محبس"], "أسورة": ["اسوره", "اساور", "غويش", "بنجري", "سوار"],
         "كف": ["كف", "كفوف"], "حزام": ["حزام", "احزمه"], "سلسلة": ["سلسله", "سلاسل", "تعليقه"],
         "جنيه": ["جنيه", "جنيهات", "ليره"], "سبيكة": ["سبيكه", "سبايك"]}
OCCASIONS = {"عرس": ["عرس", "زواج", "زفاف", "عروس", "عروسه", "ملكه"], "خطوبة": ["خطوبه", "شبكه"],
             "هدية": ["هديه", "هدايا", "عيد ميلاد"], "يومي": ["يومي", "للدوام", "خفيف"]}
STYLES = {"ناعم": ["ناعم", "هادي", "بسيط", "رقيق"], "فخم": ["فخم", "ملفت", "ثقيل", "كبير"],
          "كلاسيكي": ["كلاسيك", "تقليدي", "قديم"]}
STYLES["ناعم"] += ["يومي", "يوميه", "يوميا", "للدوام", "دوام", "عملي"]
STYLES["فخم"] += ["لافت", "يلفت", "للحضور", "حضور", "مناسبه", "مناسبات", "حفله", "حفلات"]
# what the gold is for (owner, 2026-11-26: understand this first)
PURPOSES = {"save": ["ادخار", "ادخر", "للادخار", "استثمار", "احتفظ فيه", "يحفظ قيمته", "للمستقبل", "توفير", "سبيكه", "سبايك",
                     "جنيه", "جنيهات"],
            "wear": ["للبس", "لبس", "البسه", "البسها", "تلبسه", "تلبسها", "زينه", "هديه", "اهديها", "اهديه"]}
# "add it to my picks", "let's complete the purchase" (normalized)
ADD_ONE = ["ضيفه", "ضيفها", "اضفه", "اضفها", "اضيفه", "اضيفها", "حطه", "حطها", "خله في", "خلها في", "ضيف الاول", "ضيف الثاني",
           "اضف الاول", "اضف الثاني"]
ADD_ALL = ["ضيفهم", "اضفهم", "اضيفهم", "حطهم", "ضيف الاثنين", "اضف الاثنين", "ضيف الكل", "اضف الكل"]
ADD_TO = ["اختيار", "سله", "سلتي", "المفضل", "قايمه", "قائمه"]
CHECKOUT = re.compile(r"(نكمل الشراء|اكمل الشراء|نكمل الطلب|اكمل الطلب|خلنا نكمل|خلينا نكمل|نكمل خلاص|نثبت|ثبت الطلب|"
                      r"كيف اكمل|كيف اشتري|كيف ادفع|وين استلم|من وين استلم|متى استلم|ابغى اشتريها|ابغى اشتريهم|"
                      r"اشتري الكل|اشتري اختيار|ابغى اشتري اختيار)")
COMPLETE = re.compile(r"(نكمل الميزانيه|كمل الميزانيه|كمل لي|نكمل|كمل|الباقي|باقي الميزانيه|ايوه|ايه|نعم|تمام|اكيد|طيب)")
W_GREET = ["السلام", "سلام", "مرحبا", "هلا", "اهلين", "صباح", "مساء", "هاي"]
W_THANKS = ["شكرا", "مشكور", "يعطيك العافيه", "تسلم", "جزاك"]
W_PRICE = ["سعر الجرام", "سعر الذهب", "سعر جرام", "كم الجرام", "كم سعر الذهب", "سعر الجنيه", "اسعار الذهب", "كم الذهب"]
W_BRANCH = ["وين", "فروع", "فرعكم", "موقعكم", "عنوان", "لوكيشن", "مكانكم"]
W_POLICY = ["كيف احجز", "شروط الحجز", "العربون", "كيف الحجز", "سياسه"]
W_HUMAN = ["انت انسان", "انت بوت", "انت روبوت", "انت حقيقي", "ذكاء اصطناعي"]
W_SELLGOLD = ["ابيع ذهب", "ابغى ابيع", "ابي ابيع", "ابيع ذهبي", "تشترون ذهب", "تشترون الذهب", "عندي ذهب ابيعه", "ابيع كسر"]
W_READY = ["احجز", "ابغاه", "ابيه", "اخذه", "كيف اشتري", "ابغى احجزها", "اشتري", "ابغاها", "ابيها", "اخذها", "كيف ادفع", "كيف احول", "احول", "تحويل",
           "اخر سعر", "خصم", "تنزلون", "كم اخر", "تخفيض", "متى استلم", "عربون"]
W_OBJ = ["غالي", "غاليه", "ارخص", "ما معي", "ما عندي", "افكر", "بعدين", "محل ثاني", "كثير"]
W_SETS = ["تنسيق", "طقم كامل", "اطقم", "مع بعض", "يتناسق", "لوك", "اطلاله"]
W_SET_YES = ["ايوه", "ايوا", "اكيد", "يب", "تمام", "ياليت", "ابغى", "طيب", "اوكي", "نعم"]


def extract_budget(t, rates):
    """'300 الف' / '2 مليون' / '1500 سعودي' / '30 الف سعودي' / '500 دولار' -> YER."""
    t = t.replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(مليون|الف)?\s*(ريال سعودي|سعودي|دولار|\$)?", t)
    if not m:
        return None
    v, mult, cur = float(m.group(1)), m.group(2) or "", m.group(3) or ""
    if "مليون" in mult:
        v *= 1_000_000
    elif "الف" in mult:
        v *= 1000
    if "سعودي" in cur:
        v *= rates.get("sar") or 140
    elif cur in ("دولار", "$"):
        v *= rates.get("usd") or 535
    return v if v >= 10000 else None


# ---------------------------------------------------------------- skill engine
class SkillEngine:
    """Picks 1–2 short cards by stage; the full global library stays untouched in skills/global."""
    ALWAYS = ["truth", "foundations"]
    BY_STAGE = {"browse": ["mastery", "discovery"], "interest": ["mastery", "discovery", "matching", "handoff"],
                "taste": ["mastery", "taste_sets", "matching", "handoff"],
                "objection": ["mastery", "objection", "persuasion"], "ready": ["mastery", "handoff"]}

    def __init__(self, root=SKILLS_DIR):
        self.root = root
        self._cache = {}

    def card(self, name):
        if name not in self._cache:
            try:
                with open(os.path.join(self.root, "cards", name + ".md"), encoding="utf-8") as f:
                    lines = [ln for ln in f.read().splitlines() if not ln.startswith(("version:", "source:"))]
                self._cache[name] = "\n".join(lines).strip()
            except OSError:
                self._cache[name] = ""
        return self._cache[name]

    def select(self, stage):
        return self.ALWAYS + self.BY_STAGE.get(stage, [])

    # the full library files (SPIN, Sandler, Challenger, persuasion...) sent with the cards at each stage
    FULL = {"browse": ["00_sales_foundations", "03_sandler_consultative"],
            "interest": ["01_spin_discovery", "03_sandler_consultative", "05_product_matching"],
            "taste": ["06_product_presentation", "04_persuasion_ethically", "02_challenger_insight"],
            "objection": ["07_objection_handling", "04_persuasion_ethically", "02_challenger_insight"],
            "ready": ["08_closing_and_commitment", "09_follow_up"]}

    def full(self, stage):
        out = []
        for n in self.FULL.get(stage, []):
            key = "full:" + n
            if key not in self._cache:
                try:
                    with open(os.path.join(self.root, "global", "skills", n + ".md"), encoding="utf-8") as f:
                        self._cache[key] = f.read().strip()
                except OSError:
                    self._cache[key] = ""
            if self._cache[key]:
                out.append(self._cache[key])
        return out

    def local_experience(self):
        folder = os.path.join(self.root, "local")
        out = []
        if os.path.isdir(folder):
            for n in sorted(os.listdir(folder)):
                if n.endswith(".md") and n.lower() != "readme.md":
                    with open(os.path.join(folder, n), encoding="utf-8") as f:
                        txt = f.read()
                    if txt.strip().lower().startswith("approved: yes"):
                        out.append(txt.split("\n", 1)[1].strip()[:1200])
        return out


# ---------------------------------------------------------------- agent
class SalesAgent:
    def __init__(self, store, lock, analytics=None, base_url=""):
        self.store = store
        self.lock = lock
        self.analytics = analytics
        self.base_url = base_url
        self.skills = SkillEngine()
        self.notify = None          # set by the server: owner notices on Telegram (complaints, spending cap)
        from taste import Taste
        self.taste = Taste(store, analytics)
        with lock:
            store.db.execute("""CREATE TABLE IF NOT EXISTS chat_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, ts TEXT, role TEXT, content TEXT,
                skills TEXT, tokens_in INTEGER, tokens_out INTEGER, cost REAL)""")
            store.db.execute("""CREATE TABLE IF NOT EXISTS handoffs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, ts TEXT, reason TEXT, summary TEXT,
                handled INTEGER DEFAULT 0)""")
            store.db.execute("""CREATE TABLE IF NOT EXISTS ai_sessions (
                session TEXT PRIMARY KEY, facts TEXT, stage TEXT, shown TEXT, msgs INTEGER DEFAULT 0,
                cost REAL DEFAULT 0, set_offered INTEGER DEFAULT 0, updated TEXT)""")
            have = {r[1] for r in store.db.execute("PRAGMA table_info(ai_sessions)")}
            if "state" not in have:
                store.db.execute("ALTER TABLE ai_sessions ADD COLUMN state TEXT")
            store.db.execute("""CREATE TABLE IF NOT EXISTS ai_trace (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, session TEXT, turn INTEGER, tool TEXT, args TEXT, result TEXT)""")
            store.db.execute("""CREATE TABLE IF NOT EXISTS unmet_searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, session TEXT, kind TEXT, occasion TEXT, budget REAL,
                weight_max REAL, excluded TEXT, required TEXT)""")
            store.db.execute("""CREATE TABLE IF NOT EXISTS demand_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, session TEXT, visitor TEXT, category TEXT,
                description TEXT, budget REAL, excluded TEXT, ref_code TEXT, contact TEXT, consent INTEGER,
                status TEXT DEFAULT 'open', resolved_note TEXT)""")
            store.db.commit()

    # ---- settings
    def cfg(self):
        c = dict(DEFAULT_AI)
        with self.lock:                     # the shop database is shared by every thread: read it under the lock
            c.update(self.store.setting("ai", {}) or {})
        if c.get("model") in ("gpt-5-mini", "", None):       # migrate old default
            c.update({k: DEFAULT_AI[k] for k in ("model", "price_in", "price_cached", "price_out")})
        # Luna for every turn (owner's decision, Nov 2026): the costly model is never used
        c["strong_stages"] = []
        c["model_strong"] = ""
        if c.get("model") != "gpt-6-luna":
            c.update({k: DEFAULT_AI[k] for k in ("model", "price_in", "price_cached", "price_out")})
        return c

    def _spent(self):
        if self.analytics:
            today = dt.date.today()
            return (self.analytics.cost_since(today.isoformat()),
                    self.analytics.cost_since(today.replace(day=1).isoformat()))
        r = self.store.one("SELECT COALESCE(SUM(cost),0) c FROM chat_logs WHERE ts>=?",
                           (dt.date.today().replace(day=1).isoformat(),))
        return 0.0, float(r["c"])

    # ---- session context (rules only, free)
    def _ctx(self, session):
        r = self.store.one("SELECT * FROM ai_sessions WHERE session=?", (session,))
        if not r:
            return {"facts": {}, "stage": "browse", "shown": [], "msgs": 0, "cost": 0.0, "set_offered": 0,
                    "state": __import__("shopstate").new_state()}
        return {"facts": json.loads(r["facts"] or "{}"), "stage": r["stage"], "shown": json.loads(r["shown"] or "[]"),
                "msgs": r["msgs"], "cost": r["cost"], "set_offered": r["set_offered"],
                "state": __import__("shopstate").load(r["state"] if "state" in r.keys() else None)}

    def _save_ctx(self, session, c):
        self.store.db.execute("""INSERT INTO ai_sessions (session,facts,stage,shown,msgs,cost,set_offered,updated)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(session) DO UPDATE SET facts=excluded.facts, stage=excluded.stage,
            shown=excluded.shown, msgs=excluded.msgs, cost=excluded.cost, set_offered=excluded.set_offered,
            updated=excluded.updated""",
                              (session, json.dumps(c["facts"], ensure_ascii=False), c["stage"],
                               json.dumps(c["shown"][-12:]), c["msgs"], c["cost"], c["set_offered"], s_now()))
        self.store.db.execute("UPDATE ai_sessions SET state=? WHERE session=?",
                              (json.dumps(c.get("state") or {}, ensure_ascii=False), session))

    def _rates(self):
        pr = self.store.current_prices() or {}
        return {"sar": pr.get("sar_rate"), "usd": pr.get("usd_rate")}

    def update_facts(self, c, t):
        f = c["facts"]
        for k, ws in KINDS.items():
            if has(t, ws):
                f["kind"] = k
        for k, ws in OCCASIONS.items():
            if has(t, ws):
                f["occasion"] = k
        for k, ws in STYLES.items():
            if has(t, ws):
                f["style"] = k
        for k, ws in PURPOSES.items():
            if has(t, ws):
                f["purpose"] = k
        if has(t, ["ميزاني", "معي", "حدود", "بحدود", "اقل من", "ما يزيد", "الف", "مليون", "سعودي", "دولار"]):
            b = extract_budget(t, self._rates())
            if b:
                f["budget"] = round(b)
        if has(t, W_SETS):
            f["wants_set"] = True
        m = re.search(r"(\d+(?:\.\d+)?)\s*(جرام|جم|غرام)", t)
        if m and 0.5 <= float(m.group(1)) <= 1000 and not has(t, ["ذهبي", "ذهب قديم", "ذهبي القديم", "عندي ذهب", "ابيع", "ابدل", "تبديل", "اشتري مني", "تشترون"]):
            f["weight"] = float(m.group(1))             # «عندي ذهب قديم 20 جرام» is HIS gold, not the weight he wants to buy
        return f

    def classify(self, c, t):
        """Returns (stage, canned_kind or None, need label)."""
        words = len(t.split())
        if has(t, W_SELLGOLD):
            return c["stage"], "sell_gold", "بيع ذهب"
        if has(t, W_HUMAN) and words <= 8:
            return c["stage"], "human", "هل هو بوت"
        if has(t, W_PRICE) and words <= 9 and not has(t, sum(KINDS.values(), [])):
            return c["stage"], "prices", "سعر الذهب"
        if has(t, W_BRANCH) and words <= 8 and not has(t, sum(KINDS.values(), [])):
            return c["stage"], "branches", "الفروع"
        if has(t, W_POLICY) and words <= 9 and not c["shown"]:
            return c["stage"], "policy", "الحجز"
        if words <= 4 and has(t, W_GREET) and c["msgs"] == 0:
            return "browse", "greet", "تحية"
        if words <= 4 and has(t, W_THANKS):
            return c["stage"], "thanks", "شكر"
        f = c["facts"]
        if has(t, W_READY):
            return "ready", None, "نية شراء/تفاوض"
        if has(t, W_OBJ) and c["shown"]:
            return "objection", None, "اعتراض"
        if f.get("wants_set") or (c["set_offered"] and has(t, W_SET_YES)):
            return "taste", None, "تنسيق/طقم"
        if f.get("kind") or f.get("budget") or f.get("occasion") or has(t, ["ابغى", "ابي", "عندكم", "ادور", "اشوف"]):
            stage = "taste" if (len(c["shown"]) >= 2 and f.get("occasion") in ("عرس", "خطوبة")) else "interest"
            return stage, None, (f.get("kind") or f.get("occasion") or "استفسار قطعة")
        return "browse" if c["stage"] in ("browse", None) else c["stage"], None, "دردشة"

    # ---- tools (all data from the DB)
    def _public(self, p, price=None):
        from core import card_photo, showcase_state
        cp = card_photo(p) if "photos" in p.keys() else None
        return {"code": p["code"], "title": (p["title"] if "title" in p.keys() else None) or p["type"],
                "title_en": (p["title_en"] if "title_en" in p.keys() else None) or None,
                "kind": p["type"], "karat": p["karat"], "weight": p["weight"],
                "price": price if price is not None else self.store.piece_price(p)["total"],
                "branch": None, "photo": self._murl(cp) if cp else None,
                "status": p["status"], "style": p["style"] if "style" in p.keys() else None,
                "is_new": showcase_state(p)["new"], "featured": showcase_state(p)["featured"],
                "occasion": p["occasion"] if "occasion" in p.keys() else None}

    def _murl(self, f):
        """Photo address with a version stamp, so a phone never keeps showing an old picture."""
        try:
            v = int(os.path.getmtime(os.path.join(self.store.base_dir, "media", self.store.mode, f)))
        except OSError:
            v = 0
        return "/media/" + f + "?v=" + str(v)

    def _brief(self, p):
        k = p.keys()
        return {"code": p["code"], "name": p["title"] or p["type"], "kind": p["type"], "w": p["weight"],
                "k": p["karat"], "price": p["price"], "style": p["style"] if "style" in k else None,
                "occasion": p["occasion"] if "occasion" in k else None,
                "desc": ((p["description"] if "description" in k else "") or "")[:180],
                "new_arrival": __import__("core").showcase_state(p)["new"]}

    def _available(self):
        import core
        bid = core.online_branch(self.store)            # only the shop on show
        return core.Store.one_of_twins([p for p in self.store.list_pieces(status="available", stock=True)
                                         if core.online_ok(self.store, p, bid)])[0]     # identical pieces: one

    def _match_kind(self, p, kind):
        if not kind:
            return True
        k = norm(kind)
        words = next((ws for name, ws in KINDS.items() if norm(name) == k or k in ws), [k])
        ptype = norm(p["type"])
        if "سلسله" in words:          # a chain is a single necklace/chain, never a set
            return "طقم" not in ptype and any(w in ptype for w in ("سلسل", "عقد", "تعليق"))
        hay = norm(f"{p['type']} {p['title'] if 'title' in p.keys() else ''}")
        if any(w in hay for w in words):
            return True
        desc = norm((p["description"] if "description" in p.keys() else "") or "")
        return "عقد" in words and "طقم" in hay and "عقد" in desc     # a set includes a necklace

    def search_products(self, args, state=None, prof=None, facts=None, exclude_shown=True):
        """Deterministic product retrieval. The model only fills the parameters; this decides what exists.
        Hard rules: available + online only, explicit exclusions, budget, cheaper/lighter-than, rejected pieces."""
        from taste import describe, traits_of
        import shopstate
        facts = facts or {}
        prof = prof or self.taste.load(None)
        st = state or shopstate.new_state()
        req = st["request"]
        ref = lambda c: self.store.piece(shopstate.resolve_ref(st, c) or c) if c else None
        # remember what the customer asked for, so later turns keep the same rules
        shopstate.update_request(st, category=args.get("kind"), occasion=args.get("occasion"),
                                 budget=args.get("max_price"), weight_max=args.get("max_weight"),
                                 excluded=args.get("exclude_features") or [], required=args.get("required_features") or [])
        kind = args.get("kind") or req.get("category")
        budget = args.get("max_price") or req.get("budget") or (prof.get("budget") or {}).get("max")
        occ = args.get("occasion") or req.get("occasion") or facts.get("occasion") or (prof.get("occasion") or {}).get("v")
        nofeat = set(req.get("excluded") or [])
        need = set(args.get("required_features") or [])
        wmax = args.get("max_weight") or req.get("weight_max")
        cheaper = float(args["cheaper_than"]) if args.get("cheaper_than") else None
        lighter = heavier = None
        try:
            if args.get("cheaper_than_code"):
                cp = ref(args["cheaper_than_code"])
                cheaper = self.store.piece_price(cp)["total"]
            if args.get("lighter_than_code"):
                lighter = ref(args["lighter_than_code"])["weight"]
            if args.get("heavier_than_code"):
                heavier = ref(args["heavier_than_code"])["weight"]
        except Exception:
            pass
        rejected = set(shopstate.rejected_codes(st)) | set(prof["rejected"])
        shown = {e["code"] for e in st["shown"]} if exclude_shown else set()
        reasons_out = {}

        def ok(p):
            comp = set(traits_of(p).get("composition") or [])
            if nofeat & comp:
                return "exclusion"
            if need and not need <= comp:
                return "missing_feature"
            if not self._match_kind(p, kind):
                return "kind"
            if any(self._match_kind(p, xk) for xk in (req.get("excluded_kinds") or [])):
                return "excluded_kind"
            if cheaper is not None and p["price"] >= cheaper:
                return "not_cheaper"
            if lighter is not None and p["weight"] >= lighter:
                return "not_lighter"
            if heavier is not None and p["weight"] <= heavier:
                return "not_heavier"
            if wmax and p["weight"] > float(wmax):
                return "weight"
            if p["code"] in rejected:
                return "rejected"
            if args.get("new_only") and not __import__("core").showcase_state(p)["new"]:
                return "not_new"
            return None
        avail = self._available()
        eligible, dropped = [], {}
        for p in avail:
            why = ok(p)
            if why:
                dropped[why] = dropped.get(why, 0) + 1
            else:
                eligible.append(p)
        within = [p for p in eligible if not budget or p["price"] <= float(budget)]
        budget_below = max(0.0, float(args.get("budget_below", 500_000) or 0))
        budget_above = max(0.0, float(args.get("budget_above", 1_500_000) or 0))
        strict_budget = bool(args.get("_strict_budget"))
        include_over = bool(args.get("include_over_budget")) and not strict_budget
        over_all = sorted(
            [p for p in eligible if budget and p["price"] > float(budget) and
             p["price"] <= float(budget) + budget_above and p["code"] not in shown],
            key=lambda p: p["price"])
        over = over_all if (budget and (include_over or not within) and not strict_budget) else []
        over = over[:max(1, min(5, int(args.get("count") or 2)))]
        wover = sorted([p for p in avail if wmax and ok(p) == "weight" and p["code"] not in shown
                        and (not budget or p["price"] <= float(budget))], key=lambda p: p["weight"])[:2]
        sort = args.get("sort") or "taste"
        if heavier is not None and sort in ("taste", "weight_desc"):
            sort = "weight_asc"                       # "heavier": the next step up first, not the heaviest in the shop
        n = max(1, min(5, int(args.get("count") or 2)))
        near = float(args["near_weight"]) if args.get("near_weight") else None
        if near:
            sort = "near"
        pool = [p for p in within if p["code"] not in shown] or ([p for p in within] if sort != "taste" else [])
        # asked for a necklace: real necklaces first; a set that has a necklace in it only after them
        k_ = norm(kind) if kind else ""
        other = (lambda p: 0) if not kind else \
            (lambda p: 0 if norm(p["type"]) == k_ or (k_ in ("سلسله", "سلسلة") and "طقم" not in norm(p["type"])) else 1)
        near_budget = bool(budget) and sort == "taste" and not args.get("similar_to_code")
        if near_budget:                                # a stated budget: the asked kind first, closest to the budget, not the cheapest
            base = [p for p in pool if not other(p)] or pool
            band = [p for p in base if p["price"] >= max(0.0, float(budget) - budget_below)]
            pool = band or base
        if sort != "taste":
            key = {"price_asc": lambda p: p["price"], "price_desc": lambda p: -p["price"],
                   "weight_asc": lambda p: p["weight"], "weight_desc": lambda p: -p["weight"],
                   "near": lambda p: abs(p["weight"] - (near or 0))}.get(sort, lambda p: p["price"])
            ranked = [(0, p, []) for p in sorted(within, key=lambda p: (other(p), key(p)))][:n]   # the true order over all eligible stock
        else:
            if args.get("similar_to_code"):
                try:
                    sim = ref(args["similar_to_code"])
                    tmp = dict(prof, dims={})
                    self.taste.like(tmp, sim, "stated")
                    prof = tmp
                except Exception:
                    pass
            if near_budget and not [p for p in pool if p["price"] >= float(budget) * 0.6]:
                ranked = [(0, p, []) for p in sorted(pool, key=lambda p: (other(p), -p["price"]))][:n]   # all far below: the highest
            else:
                ranked, _ = self.taste.rank(prof, [p for p in pool if not other(p)], lambda p: True, None, occ, (), n)
                if len(ranked) < n:
                    more, _ = self.taste.rank(prof, [p for p in pool if other(p)], lambda p: True, None, occ, (), n - len(ranked))
                    ranked = list(ranked) + list(more)
            if near_budget:
                ranked = sorted(ranked, key=lambda r: (other(r[1]), -r[1]["price"]))
        if budget and include_over and over:
            # Keep at least one in-budget choice when possible, plus nearby upgrades.
            over_slots = min(len(over), max(1, (n + 1) // 2))
            within_slots = max(0, n - over_slots)
            chosen = list(ranked[:within_slots])
            chosen.extend((0, p, []) for p in over[:max(0, n - len(chosen))])
            ranked = chosen if chosen else [(0, p, []) for p in over[:n]]
        stated_taste = any((v or {}).get("src") == "stated" for v in (prof.get("liked") or {}).values()) or any(
            (e or {}).get("src") == "stated" and (e or {}).get("s", 0) > 0
            for d in (prof.get("dims") or {}).values() for e in d.values())
        items = []
        for sc, p, why in ranked:
            it = self._brief(p)
            it.update(describe(p))
            if near:
                it["diff_g"] = round(p["weight"] - near, 1)
            if budget:
                price_gap = round(float(budget) - p["price"])
                it["within_budget"] = price_gap >= 0
                if price_gap < 0:
                    it["over_budget"] = True
                    it["over_by"] = -price_gap
                else:
                    it["under_by"] = price_gap
            if why and stated_taste:
                it["fits"] = "قريبة مما قاله الزبون: " + "، ".join(why)
            items.append(it)
        out = {"items": items, "sorted_by": sort, "eligible_total": len(eligible), "within_budget_total": len(within),
               "params": {"kind": kind, "budget": budget, "excluded": sorted(nofeat), "required": sorted(need),
                          "cheaper_than": cheaper, "lighter_than": lighter, "heavier_than": heavier, "max_weight": wmax, "sort": sort,
                          "occasion": occ, "dropped": dropped},
               "profile_known": stated_taste}
        if near and items:
            exact = any(abs(i["w"] - near) < 0.05 for i in items)
            out["note"] = (f"هذي الأقرب لوزن {near:g} جم. " + ("فيه قطعة بنفس الوزن." if exact else
                           "ما فيه قطعة بنفس الوزن بالضبط: قل الفرق من diff_g بالضبط، ولا تقل إن وزنها " + f"{near:g}."))
        elif heavier is not None and items:
            out["note"] = f"كلها أثقل من القطعة اللي قارن بها ({heavier:g} جم)، الأقرب لها أول. قل إنها أثقل، ولا تقل إنها الأثقل في المحل."
        elif heavier is not None:
            out["note"] = "ما فيه قطعة أثقل منها بهذه الشروط. قلها بصراحة، واعرض عليه يغير النوع أو الميزانية."
        elif sort != "taste" and items:
            out["note"] = "الترتيب حقيقي على كل القطع المتاحة المطابقة؛ الأول هو " + {"price_asc": "الأرخص", "price_desc": "الأغلى",
                          "weight_asc": "الأخف", "weight_desc": "الأثقل"}[sort] + " فعلاً."
        if items and near_budget and max(it["price"] for it in items) < float(budget) * 0.6:
            out["note_budget"] = (f"أغلى المتاح من هذا النوع ضمن ميزانيته {max(it['price'] for it in items):,.0f}، وهي أقل بكثير من ميزانيته "
                                  f"{float(budget):,.0f}. قلها بصراحة، واقترح يكمّلها بقطعة ثانية توصله لميزانيته، أو نوع أقرب لها "
                                  "(مثل طقم كامل)، وإذا يبغى ابحث له.")
        if not items and not within and over:
            out["outside_budget"] = [dict(self._brief(p), over_by=round(p["price"] - float(budget))) for p in over]
            out["items"] = items = [dict(self._brief(p), **describe(p), over_by=round(p["price"] - float(budget))) for p in over[:n]]
            out["over_budget"] = True
            out["over_budget_band"] = 500_000 if over[0]["price"] <= float(budget) + 500_000 else 1_000_000
            out["note"] = ("ما فيه قطعة ضمن ميزانيته بهذه الشروط. هذي أقرب بدائل فوق الميزانية وليست ضمنها "
                           "(over_by = مقدار الزيادة بالريال). سمّها بوضوح «بديل فوق الميزانية»، واذكر مقدار الزيادة "
                           "بدقة. لا تصفها أبداً بأنها ضمن ميزانيته. عُرضت ضمن هامش 500,000 ريال، أو توسع الهامش "
                           "إلى 1,500,000 ريال فقط لعدم وجود بديل أقرب.")
        elif not items and budget and not within and not over:
            out["note"] = ("ما فيه قطعة ضمن الميزانية أو ضمن مليون ونصف ريال فوقها بهذه الشروط. لا تعرض قطعة أبعد من ذلك "
                           "كبديل قريب؛ اسأله إن كان يريد توسيع الميزانية أو تغيير النوع.")
        elif not items and wover:
            out["items"] = items = [dict(self._brief(p), **describe(p), over_weight_g=round(p["weight"] - float(wmax), 1)) for p in wover]
            out["over_weight"] = True
            out["note"] = ("ما فيه قطعة ضمن الوزن اللي قاله بالضبط، وهذي الأقرب له (over_weight_g = كم تزيد). اعرضها وقل الفرق بصراحة.")
        elif not items and within and shown:
            out["note"] = (f"كل المطابق لطلبه ({len(within)} قطعة) عرضته له قبل. لا تعيد عرضه كأنه جديد، ولا تقل إن المحل ما فيه غيره: "
                           "اعرض عليه نوع ثاني من other_categories_available.")
            kinds = {}
            for p in avail:
                if p["code"] not in shown:
                    kinds[p["type"]] = kinds.get(p["type"], 0) + 1
            out["other_categories_available"] = kinds
        elif not items:
            out["note"] = "ما فيه قطعة متوفرة بهذه الشروط. قلها بصراحة، واعرض تسجيل طلبه (record_request) بموافقته."
            if kind and dropped.get("kind"):
                kinds = {}
                for p in avail:
                    kinds[p["type"]] = kinds.get(p["type"], 0) + 1
                out["other_categories_available"] = kinds
        if heavier is not None and not items:
            out["note"] = "ما فيه قطعة أثقل منها بهذه الشروط. قلها بصراحة، واعرض عليه يغير النوع أو الميزانية."
        return out

    def _tool(self, name, args, ctx):
        if name == "search_pieces":
            left = (ctx.get("state") or {}).get("loop", {}).get("budget_left") \
                if (ctx.get("state") or {}).get("loop", {}).get("left_turn") == (ctx.get("state") or {}).get("turn") else None
            if left is not None and (not args.get("max_price") or float(args["max_price"]) > left):
                args = dict(args, max_price=left, _strict_budget=True)  # completing the basket: never exceed the remaining amount
            _m = norm(ctx.get("msg") or "")
            if re.search(r"ادخار|ادخر|استثمار", _m) and not SR.route(_m)["kinds"] and (args.get("kind") or (ctx.get("state") or {}).get("request", {}).get("category")):
                # a new aim («أبغى أدخر») with no kind named: the kind he asked for earlier is not his request now
                args = {k_: v_ for k_, v_ in args.items() if k_ != "kind"}
                if ctx.get("state"):
                    ctx["state"]["request"]["category"] = None
            if ctx.get("lighter_ref") and not (args.get("heavier_than_code") or args.get("lighter_than_code") or args.get("near_weight")):
                args = dict(args, lighter_than_code=ctx["lighter_ref"])    # he asked for lighter: never heavier or the same again
            if ctx.get("heavier_ref") and not (args.get("heavier_than_code") or args.get("lighter_than_code") or args.get("near_weight")):
                args = dict(args, heavier_than_code=ctx["heavier_ref"])    # he asked for heavier: never lighter or the same again
            out = self.search_products(args, ctx.get("state"), ctx.get("profile"), ctx.get("facts") or {},
                                       exclude_shown=not args.get("include_shown"))
            if not out.get("items") and out.get("other_categories_available") is not None and out.get("within_budget_total") \
                    and not has(norm(ctx.get("msg") or ""), ANOTHER):
                # he asked for this kind again (not "anything else"): show what we have, saying he saw it before
                again = self.search_products(dict(args, count=args.get("count") or 2), ctx.get("state"), ctx.get("profile"),
                                             ctx.get("facts") or {}, exclude_shown=False)
                if again.get("items"):
                    out["items"] = again["items"]
                    out["note"] = ("هذي اللي عندنا من طلبه، وشاف بعضها قبل. اعرضها وقل بصراحة إن هذا اللي متوفر من هذا النوع الآن، "
                                   "وإذا يبغى نوع ثاني اذكر other_categories_available.")
            if out.get("items"):
                out["instructions"] = SR.TOOL_NOTES["search_pieces"]
            said = " " + (ctx.get("said") or "") + " " + norm(ctx.get("msg") or "") + " "
            saving = bool(re.search(r"ادخار|ادخر|استثمار", said)) and not re.search(r"(?:ابغاها|ابغاه|اللبس|للبس)\s+(?:للبس|تلبس)|للبس", said)
            if saving and not args.get("kind"):
                have = {i["code"] for i in (out.get("items") or [])}
                add = []
                for kk in ("سبيكة", "جنيه"):
                    try:
                        ex = self.search_products(dict(args, kind=kk, count=2), ctx.get("state"), ctx.get("profile"),
                                                  ctx.get("facts") or {}, exclude_shown=not args.get("include_shown"))
                    except Exception:
                        ex = {}
                    add += [i for i in (ex.get("items") or []) if i["code"] not in have and i["code"] not in {x["code"] for x in add}]
                if add:
                    out["items"] = (add[:2] + list(out.get("items") or []))[:3]
                    out["instructions"] = SR.TOOL_NOTES["search_pieces"]
                    out["note"] = (out.get("note") or "") + " الزبون للادخار: السبيكة/الجنيه أولاً لأن سعرها أقرب لقيمة الذهب، وقل له ذلك بجملة."
            if out.get("eligible_total") == 1:
                ctx["only_one"] = True
            if not out.get("within_budget_total") and not str(ctx.get("session") or "").startswith("evaltest"):
                self._unmet(ctx, out.get("params") or {})
            ctx.setdefault("reasons", {}).update({i["code"]: i.get("fits", "") for i in out.get("items", [])})
            ctx.setdefault("searches", []).append(out.get("params"))
            ctx.setdefault("found", []).extend(i["code"] for i in out.get("items", []))
            return out
        if name == "price_breakdown":
            import shopstate
            st = ctx.get("state")
            codes = [shopstate.resolve_ref(st, c) or c for c in (args.get("codes") or [])] if st else (args.get("codes") or [])
            out = shopstate.public_price(self.store, codes, args.get("currency"))   # the total only: making is internal
            if out.get("items"):
                out["instructions"] = SR.TOOL_NOTES["price_breakdown"]
            return out
        if name == "record_request":
            if not args.get("consent"):
                return {"ok": False, "note": "ما يتسجل إلا بموافقة الزبون. اسأله أولاً."}
            self.store.db.execute("""INSERT INTO demand_requests (ts,session,visitor,category,description,budget,excluded,
                                     ref_code,contact,consent) VALUES (?,?,?,?,?,?,?,?,?,1)""",
                                  (s_now(), ctx["session"], ctx.get("visitor"), str(args.get("category", ""))[:40],
                                   str(args.get("description", ""))[:300], float(args.get("budget") or 0) or None,
                                   json.dumps(args.get("excluded") or (ctx.get("state") or {}).get("request", {}).get("excluded") or [], ensure_ascii=False),
                                   str(args.get("ref_code", "") or "")[:20], str(args.get("contact", "") or "")[:60]))
            self.store.db.commit()
            ctx["recorded_request"] = True
            return {"ok": True, "note": "تسجل الطلب. قل له إن الفريق يتابع، بدون وعد بالتوفر."}
        if name == "note_taste":
            prof = ctx.get("profile")
            if prof is None:
                return {"ok": False}
            T = self.taste
            import shopstate
            st = ctx.get("state")
            fix = lambda c: (shopstate.resolve_ref(st, c) if st else None) or str(c).upper().strip("[] ")
            for code in (args.get("likes") or [])[:4]:
                try:
                    T.like(prof, self.store.piece(fix(code)))
                    if st:
                        shopstate.mark(st, fix(code), liked=True)
                except Exception:
                    pass
            for code in (args.get("dislikes") or [])[:4]:
                try:
                    T.reject(prof, self.store.piece(fix(code)))
                    if st:
                        shopstate.mark(st, fix(code), rejected=True, reject_reason=str(args.get("reject_reason") or "")[:60])
                except Exception:
                    pass
            if st:
                for v in (args.get("avoid") or []):
                    if v in __import__("taste").DIMS["composition"]:
                        shopstate.update_request(st, excluded=[v])
                for v in (args.get("remove_exclusions") or []):
                    shopstate.drop_exclusion(st, v)
                if args.get("budget_max"):
                    shopstate.update_request(st, budget=float(args["budget_max"]))
            for dim in ("detail", "presence", "character"):
                if args.get(dim):
                    T.state(prof, dim, args[dim], 1.6)
            for c_ in (args.get("composition") or [])[:3]:
                T.state(prof, "composition", c_, 1.2)
            from taste import DIMS
            for v in (args.get("avoid") or [])[:4]:
                for dim, vals in DIMS.items():
                    if v in vals:
                        T._add(prof, dim, v, -1.6, "stated")
            if args.get("budget_max"):
                T.budget(prof, float(args["budget_max"]))
            if args.get("occasion"):
                T.occasion(prof, str(args["occasion"])[:20])
            ctx["taste_noted"] = True
            return {"ok": True}
        if name == "build_set":
            kinds = args.get("kinds") or ["عقد", "حلق", "أسورة", "خاتم"]
            budget = float(args.get("budget") or 0)
            chosen, total = [], 0
            pool = sorted(self._available(), key=lambda p: p["price"])
            for k in kinds:
                cands = [p for p in pool if self._match_kind(p, k) and p["code"] not in [c["code"] for c in chosen]
                         and (not args.get("style") or not p["style"] or p["style"] == args["style"])]
                if args.get("style") == "فخم":
                    cands = cands[::-1]
                for p in cands:
                    if not budget or total + p["price"] <= budget:
                        chosen.append({"code": p["code"], "name": p["title"] or p["type"], "price": p["price"]})
                        total += p["price"]
                        break
            return {"items": chosen, "total": total, "complete": len(chosen) == len(kinds)}
        if name == "piece_details":
            code = str(args.get("code", "")).upper().strip("[] ")
            p = self.store.piece(code)
            if not __import__("core").online_ok(self.store, p) or p["status"] not in ("available", "reserved"):
                return {"error": "القطعة غير متاحة الآن"}
            k = p.keys()
            return {"code": p["code"], "name": (p["title"] if "title" in k else None) or p["type"], "kind": p["type"],
                    "parts_and_description": (p["description"] if "description" in k else "") or "",
                    "weight_g": p["weight"], "karat": p["karat"], "price_final": self.store.piece_price(p)["total"],
                    "style": p["style"] if "style" in k else None, "occasion": p["occasion"] if "occasion" in k else None,
                    "status": p["status"], "look": __import__("taste").describe(p),
                    "note": "السعر نهائي على سعر ذهب اليوم، والمصنعية داخلية ما تنقال للزبون. الاستلام من المحل.",
                    "instructions": SR.TOOL_NOTES["piece_details"]}
        if name == "offer_purchase":
            import shopstate
            st = ctx.get("state")
            code = (shopstate.resolve_ref(st, args.get("code", "")) if st else None) or str(args.get("code", "")).upper().strip("[] ")
            p = self.store.piece(code)
            if not __import__("core").online_ok(self.store, p) or p["status"] != "available":
                return {"error": "القطعة غير متاحة للحجز الآن"}
            ctx["offer"] = code
            if st:
                if not shopstate.find(st, code):
                    shopstate.register_shown(st, [self._public(p)])
                shopstate.mark(st, code, selected=True)
                shopstate.update_request(st, intent="شراء")
            return {"ok": True, "code": code, "price_now": self.store.piece_price(p)["total"], "note": SR.TOOL_NOTES["offer_purchase"]}
        if name == "handoff_to_owner":
            codes = [c.upper() for c in (args.get("codes") or [])][:5]
            self.store.db.execute("INSERT INTO handoffs (session,ts,reason,summary) VALUES (?,?,?,?)",
                                  (ctx["session"], s_now(), args.get("reason", "")[:200],
                                   (args.get("summary", "") + (" | " + ",".join(codes) if codes else ""))[:500]))
            self.store.db.commit()
            ctx["handoff"] = self.whatsapp_link(codes, "buy")
            return {"ok": True, "note": SR.TOOL_NOTES["handoff_to_owner"]}
        return {"error": "unknown tool"}

    def whatsapp_link(self, codes, intent="details"):
        num = re.sub(r"\D", "", (self.store.setting("links", {}) or {}).get("whatsapp", "") or "")
        names = []
        for c in (codes or [])[:3]:
            try:
                p = self.store.piece(c)
                names.append(f"«{(p['title'] if 'title' in p.keys() else None) or p['type']}» (رقم {c})")
            except Exception:
                pass
        if names:
            what = "، ".join(names)
            msg = (f"السلام عليكم، شدّتني القطعة {what} في موقعكم، وأبغى مساعدة في شرائها."
                   if intent == "buy" else
                   f"السلام عليكم، شدّتني القطعة {what} في موقعكم، ويا ليت أعرف تفاصيل أكثر عنها.")
            msg += "\n{BASE}/p/" + codes[0].upper()      # the page fills in its own address
        else:
            msg = "السلام عليكم، أبغى أستفسر عن قطعة من مجموعتكم."
        return ("https://wa.me/" + num + "?text=" + urllib.parse.quote(msg)) if num else ""

    # ---- main entry
    def _facts(self, c=None, st=None):
        """The shop's own facts, for the ready answers and for the model (never invented)."""
        s = self.store
        sf = core_storefront(s)
        pol = dict(DEFAULT_POLICY)
        pol.update({k: v for k, v in (s.setting("policy", {}) or {}).items() if (v or "").strip()})
        pr = s.current_prices()
        r = s.setting("reservation") or {}
        return {"name": sf["name"], "address": sf["address"], "hours": pol.get("hours"),
                "prices": {k: pr[k] for k in pr.keys()} if pr else None, "price_time": _when(pr["created_at"]) if pr else "",
                "price_today": bool(pr) and str(pr["created_at"])[:10] == dt.date.today().isoformat(),
                "deposit": {"enabled": r.get("enabled", True) is not False, "pct": r.get("deposit_pct", 10), "hours": r.get("hours", 24)},
                "returns": pol.get("returns"), "warranty": pol.get("warranty"), "policy": pol,
                "bars": self._bars(), "shown": bool(st and st.get("shown"))}

    def _bars(self):
        """The karats of the bars on offer now, highest first ([] = no bar: nothing is said about 24)."""
        return sorted({int(p["karat"]) for p in self._available() if "سبيك" in (p["type"] or "")}, reverse=True)

    @staticmethod
    def _focus(st, ref_code=None):
        """The piece the customer is talking about, for a WhatsApp message that names it."""
        import shopstate
        if ref_code:
            return [ref_code]
        if st.get("selected"):
            return [st["selected"]]
        lb = shopstate.last_batch(st) if st.get("shown") else []
        return [lb[0]["code"]] if len(lb) == 1 else []

    def _record_handoff(self, session, reason, summary, codes=None):
        self.store.db.execute("INSERT INTO handoffs (session,ts,reason,summary) VALUES (?,?,?,?)",
                              (session, s_now(), str(reason)[:200], (str(summary) + (" | " + ",".join(codes) if codes else ""))[:500]))

    def _alert(self, text):
        fn = getattr(self, "notify", None)
        if fn:
            try:
                fn(text)
            except Exception as e:
                print("agent alert:", e, flush=True)

    def _cap_alert(self, day, month, cfg):
        """Once a day: the owner hears on Telegram that the assistant reached its spending cap."""
        today = dt.date.today().isoformat()
        if self.store.setting("ai_cap_alert") == today:
            return
        self.store.set_setting("ai_cap_alert", today)
        self._alert(f"مساعد الموقع وصل حد الصرف ({day:.2f}$ اليوم، {month:.2f}$ هذا الشهر). "
                    "صار يرد بالردود الجاهزة وأقرب القطع لين يرجع الحد.")

    @staticmethod
    def _consent_summary(st, c):
        """What the customer said he wants, in a few words (asked before keeping it for his next visit)."""
        r, f = st.get("request") or {}, c.get("facts") or {}
        bits = [str(x) for x in (r.get("category") or f.get("kind"), r.get("occasion") or f.get("occasion")) if x]
        b = r.get("budget") or f.get("budget")
        if b:
            bits.append(f"حدود {float(b):,.0f} ريال")
        if r.get("excluded"):
            bits.append("بدون " + " و".join(r["excluded"][:2]))
        return "، ".join(bits)

    def _plain_reply(self, c, st, prof, r, why):
        """No model this turn (switched off, spending cap, very long chat, model error): the closest real pieces."""
        pieces = []
        lp = st.get("loop") or {}
        completing = lp.get("left_turn") == st.get("turn")             # completing his budget: another kind, inside what is left
        if why != "limit" and (completing or set(r["selling"]) & {"kind", "occasion", "budget", "browse_strong", "browse", "piece"}):
            f = c["facts"]
            args = {k: v for k, v in {"kind": None if completing else f.get("kind"), "occasion": f.get("occasion"),
                                      "max_price": lp.get("budget_left") if completing else f.get("budget"),
                                      "count": 2}.items() if v}
            found = self.search_products(args, st, prof, f)
            for i in found.get("items", [])[:2]:
                try:
                    pieces.append(self._public(self.store.piece(i["code"])))
                except Exception:
                    pass
            if pieces and found.get("over_budget"):
                pieces = pieces[:1]
                over_by = found["items"][0].get("over_by")
                over_text = f"{over_by:,.0f} ريال" if isinstance(over_by, (int, float)) else "المبلغ الموضح في البطاقة"
                return (f"ما فيه قطعة ضمن ميزانيتك؛ أقرب خيار هو «بديل فوق الميزانية»، يزيد عنها {over_text} وليست ضمنها. "
                        "السعر في البطاقة نهائي على سعر اليوم. تقدر تزيد ميزانيتك شوي، ولا تبغى نوع أخف؟"), pieces
        if pieces:
            return ("هذي أقرب القطع لطلبك، والسعر في البطاقة نهائي على سعر اليوم. "
                    "وإذا تحب يكمل معك فريق المبيعات، الزر تحت."), pieces
        if why == "limit":
            return "وصلنا لحد المحادثة هنا. فريق المبيعات يكمل معك على الواتساب (الزر تحت).", []
        return (SR.BUSY if why in ("cap", "error") else SR.OFF), []

    def _safe_pieces(self, c, st, prof):
        """The closest real pieces to what the customer asked for (kind, occasion, budget, weight), by the system."""
        f, req = c["facts"], st.get("request") or {}
        args = {k: v for k, v in {"kind": req.get("category") or f.get("kind"), "occasion": f.get("occasion"),
                                  "max_price": req.get("budget") or f.get("budget"), "near_weight": f.get("weight"),
                                  "count": 2}.items() if v}
        items = self.search_products(args, st, prof, f).get("items", []) or \
            self.search_products(args, st, prof, f, exclude_shown=False).get("items", [])
        return [i["code"] for i in items]

    PRICE_Q = re.compile(r"(كم|بكم)\s*(سعر|سعرها|سعره|يطلع|تطلع|تكلف|يكلف|قيمه|قيمتها|حقها|حقه|الاجمالي|تسوي|تسوى|السعر)|السعر\s*كم|كم\s*بالدولار|"
                         r"كم\s*بالسعودي|بالدولار\s*كم|بالسعودي\s*كم|(وش|ايش|شو|ما)\s*(سعر|سعرها|سعره)|سعرها\s*كم|سعره\s*كم|"
                         r"\bبكم\s*(القطعه|قطعه|هذي|هذا|هذه|هاذي|ذي|الاول|الاولى|الثاني|الثانيه|الثالث|الثالثه|[a-z]\d{6})|\bبكم\s*$")

    def _price_answer(self, st, ref_code, message, facts):
        """«كم سعر هذي؟» / «كم يطلع الأول بالدولار؟» about a piece already shown: the system's own price, never the model's
        arithmetic. Several shown and none named: ask which. -> text or None"""
        import shopstate
        t = norm(message)
        typed = []                                  # a piece code typed in the message is the piece he means, shown before or not
        for c_ in re.findall(r"\b[A-Za-z]\d{6}\b", message or ""):
            try:
                if self.store.piece(c_.upper())["status"] in ("available", "reserved") and c_.upper() not in typed:
                    typed.append(c_.upper())
            except Exception:
                pass
        wants = self.PRICE_Q.search(t) or (len(typed) == 1 and re.search(r"سعر|بكم|بكام|قديش|كام|شكم|ثمن|تكلف|قيمه|يسوى|تسوي|تسوى", t))
        if not (st.get("shown") or typed) or not wants or len(t.split()) > 10:
            return None
        if len(typed) == 1:
            ref_code = typed[0]
        if has(t, sum(KINDS.values(), [])) and has(t, ["ارخص", "اغلى", "اخف", "اثقل"]):
            return None                      # «كم سعر أرخص طقم» is a search, not a price of a shown piece
        code = ref_code
        if not code:
            lb = shopstate.last_batch(st)
            if len(lb) == 1:
                code = lb[0]["code"]
            elif len(lb) >= 2:
                names = [f"«{e['title']}»" for e in lb[:3]]
                return "تقصد أي وحدة: " + " ولا ".join(names) + "؟"
        if not code or self._status(code) not in ("available", "reserved"):
            return None
        cur = "USD" if has(t, ["دولار", "usd", "$"]) else ("SAR" if has(t, ["سعودي", "sar"]) else None)
        b = shopstate.public_price(self.store, [code], cur)
        it = (b.get("items") or [{}])[0]
        if "total_yer" not in it:
            return None
        basis = "على سعر الذهب اليوم" if facts.get("price_today") else "على آخر سعر ذهب مسجل"
        txt = (f"سعر «{it['title']}» {it['total_yer']:,.0f} ريال يمني، نهائي وشامل كل شي {basis} "
               f"(وزنها {it['weight_g']:g} جم).")
        if cur and it.get("total_" + cur.lower()):
            name = "دولار" if cur == "USD" else "ريال سعودي"
            txt += (f" يعني تقريباً {it['total_' + cur.lower()]:,.2f} {name} بسعر صرف اليوم "
                    f"({b['rate']['yer_per_unit']:,.0f} ريال يمني لل{'دولار' if cur == 'USD' else 'ريال السعودي'}).")
        elif cur:
            txt += " وسعر الصرف ما تسجل اليوم، فما أقدر أحسبها بالعملة الثانية الحين."
        return txt + "\nتحب تشوف طريقة الشراء؟"

    def _sold_ref(self, message):
        for code in re.findall(r"\b[A-Za-z]\d{6}\b", message or ""):
            try:
                if self.store.piece(code.upper())["status"] == "sold":
                    return code.upper()
            except Exception:
                pass
        return None

    def _kinds(self, codes):
        out = {}
        for code in codes:
            try:
                out[code.upper()] = self.store.piece(code.upper())["type"]
            except Exception:
                pass
        return out

    def _broad(self, c, m, r, hist):
        """A general request (a kind, a gift, "suggest something") with no budget and no purpose yet, nothing shown, and no question asked
        about it before: the customer must be understood first, not shown random pieces."""
        if not c:
            return False
        f = c.get("facts") or {}
        wants = bool(r.get("kinds")) or has(m, ["هديه", "هدية", "اهدي", "اقتراح", "اقترح"])
        insists = has(m, ["وريني", "ورني", "اعرض", "ابغى اشوف", "وش عندكم", "ايش عندكم", "شو عندكم"])
        asked = any(h["role"] == "assistant" and SR.QUALIFY.search(norm(h["content"])) for h in hist)
        said = norm(" ".join([h["content"] for h in hist if h["role"] == "user"] + [m]))       # a gift is not yet "wear or save"
        purpose = has(said, PURPOSES["save"] + ["للبس", "لبس", "البسه", "البسها", "تلبسه", "تلبسها", "زينه"])
        return bool(wants and not insists and not f.get("budget") and not f.get("weight") and not purpose and not c.get("shown") and not asked)

    def _social(self, m, r):
        """A short pleasantry (how are you / thank God / may God keep you well) with no request in it and no goodbye."""
        if r.get("kinds") or len(m.split()) > 9:
            return False
        bye = has(m, ["شكرا", "مع السلامه", "في امان الله", "تسلم", "اشوفك", "باي", "يعطيك العافيه", "بكرا"])
        talk = has(m, ["كيفك", "كيف حالك", "شخبارك", "اخبارك", "وش اخبارك", "علومك", "الحمد لله", "بخير", "الله يديم", "الله يعافيك", "الله يحفظك", "الله يسلمك", "هلا", "مرحبا", "اهلا", "السلام عليكم", "صباح", "مساء", "حياك"])
        return bool(talk and not bye)

    def _check_env(self, text, message, hist, ctx, r, facts, prev, dynamic, pre_text, no_cards, discovery, c=None):
        users = [h["content"] for h in hist if h["role"] == "user"] + [message]
        src = "\n".join([dynamic, pre_text] + users + (ctx.get("tool_texts") or []))
        stated = any((v or {}).get("src") == "stated" for v in ((ctx.get("profile") or {}).get("liked") or {}).values())
        codes = set(c_.upper() for c_ in re.findall(r"\[\[([A-Za-z0-9]+)\]\]", text or "")) | set(ctx.get("found") or [])
        m = norm(message)
        return {"sources": SR.numbers(src, words=True), "customer": norm(" ".join(users)), "kinds": self._kinds(codes),
                "no_cards": no_cards, "max_cards": 3, "prev": prev, "stated_taste": stated,
                "deposit_ok": "deposit" in r["intents"] and facts["deposit"]["enabled"],
                "custom_ok": bool((facts.get("policy") or {}).get("custom_orders")),
                "found_one": bool(ctx.get("only_one")), "found": ctx.get("found") or [], "bars": facts.get("bars") or [], "discovery": discovery,
                "sold_ok": bool(self._sold_ref(message)) or "انباعت" in dynamic or "بيعت" in dynamic,
                "asking": not has(m, W_BRANCH + W_POLICY + W_PRICE + ["كيف عرفت", "ليش"]) and len(m.split()) > 1,
                "broad": self._broad(c, m, r, hist), "social": self._social(m, r)}

    def _unmet(self, ctx, p):
        """A search that found nothing for what the customer asked: counted for the owner's stocking report."""
        st = ctx.get("state") or {}
        sig = json.dumps([p.get("kind"), p.get("budget"), p.get("max_weight"), p.get("excluded"), p.get("required"),
                          p.get("occasion")], ensure_ascii=False)
        seen = st.setdefault("loop", {}).setdefault("unmet", [])
        if sig in seen:
            return
        seen.append(sig)
        self.store.db.execute("""INSERT INTO unmet_searches (ts,session,kind,occasion,budget,weight_max,excluded,required)
                                 VALUES (?,?,?,?,?,?,?,?)""",
                              (s_now(), ctx.get("session"), p.get("kind"), p.get("occasion"), p.get("budget"), p.get("max_weight"),
                               json.dumps(p.get("excluded") or [], ensure_ascii=False),
                               json.dumps(p.get("required") or [], ensure_ascii=False)))

    def _trace(self, session, turn, tool, args):
        try:
            self.store.db.execute("INSERT INTO ai_trace (ts,session,turn,tool,args,result) VALUES (?,?,?,?,?,?)",
                                  (s_now(), session, turn, tool, json.dumps(args, ensure_ascii=False), "{}"))
        except Exception:
            pass

    @staticmethod
    def _kind_rules(st, t):
        """Deterministic: "مش طقم / بدون أطقم" excludes a kind until the customer asks for it again."""
        req = st["request"]
        ex = list(req.get("excluded_kinds") or [])
        for name, ws in KINDS.items():
            for w in ws:
                if re.search(r"(مش|مو|موب|ما ابغي|ما ابغى|مابغى|لا ابغى|لا ابغي|ما اريد|بدون|غير|لا)\s+(ال)?" + w + r"\b", t):
                    if name not in ex:
                        ex.append(name)
                    break
            else:
                if name in ex and re.search(r"(ابغى|ابغي|جيب|هات|اعرض|وريني|عطني)\s+(لي\s+)?(ال)?(" + "|".join(ws) + r")\b", t):
                    ex.remove(name)
        req["excluded_kinds"] = ex

    @staticmethod
    def _heaviest_last(st):
        """The heaviest piece of the last batch shown: what "heavier" is measured against when he names none."""
        shown = st.get("shown") or []
        if not shown:
            return None
        last = max(e.get("batch", 0) for e in shown)
        batch = [e for e in shown if e.get("batch", 0) == last and e.get("weight")]
        return max(batch, key=lambda e: float(e["weight"]))["code"] if batch else None

    KIND_LABEL = {norm(k): v for k, v in {"طقم": "أطقم كاملة", "عقد": "عقود", "كردان": "كردانات", "أسورة": "أساور",
                                          "اسوره": "أساور", "خاتم": "خواتم", "حلق": "حلق", "سلسلة": "سلاسل",
                                          "حزام": "أحزمة", "جنيه": "جنيهات ذهب", "سبيكة": "سبائك"}.items()}

    def _kind_question(self, c, st, r, t, loop):
        """A budget but no kind yet, and nothing shown: ask what he wants, from what the shop really has (owner's request)."""
        budget = c["facts"].get("budget") or st["request"].get("budget")
        if not budget or st["shown"] or loop.get("kind_asked"):
            return None
        if c["facts"].get("kind") or st["request"].get("category") or r.get("kinds"):
            return None
        if set(r["intents"]) & {"injection", "complaint", "human", "discount", "account"} or SR.ANY_PICK.search(" " + t + " "):
            return None
        kinds = []
        for p in self._available():
            k = self.KIND_LABEL.get(norm(p["type"] or ""), p["type"])
            if k and k not in kinds:
                kinds.append(k)
        if not kinds:
            return None
        return f"تمام، ميزانيتك تقريباً {float(budget):,.0f} ريال يمني. وش تحب بالضبط: {'، ولا '.join(kinds[:6])}؟"

    DISCOVERY = True        # the system asks the understanding questions itself before anything is shown

    def _kind_names(self):
        kinds = []
        for p in self._available():
            k = self.KIND_LABEL.get(norm(p["type"] or ""), p["type"])
            if k and k not in kinds:
                kinds.append(k)
        return kinds

    def _discovery(self, c, st, r, t, loop, facts):
        """Use one optional clarifying question only when the model is disabled and the request is genuinely vague.
        Never make a customer with an explicit shopping request complete a fixed questionnaire."""
        f, req = c["facts"], st.get("request") or {}
        enabled = self.cfg().get("enabled") and self.cfg().get("api_key")
        if not self.DISCOVERY or enabled or r.get("selling") or st["shown"] or r["faq"] or set(r["intents"]) & {"injection", "complaint", "human", "discount", "account"}:
            return None
        if SR.ANY_PICK.search(" " + t + " "):
            return None
        asked = loop.setdefault("disc", [])
        kind = f.get("kind") or req.get("category")
        budget = f.get("budget") or req.get("budget")
        weight = f.get("weight") or req.get("weight_max")
        purpose = f.get("purpose") or ("save" if kind in ("جنيه", "سبيكة") else "wear" if (kind or f.get("occasion") or f.get("style")) else None)
        ok = "تمام. " if asked else ""
        def ask(key, text, **extra):
            asked.append(key)
            return dict({"text": text, "key": key}, **extra)
        if not purpose:
            if "purpose" in asked:
                return None
            lead = f"تمام، ميزانيتك تقريباً {float(budget):,.0f} ريال يمني. " if budget else ok
            return ask("purpose", lead + "تبغى الذهب للبس ولا للادخار؟")
        if purpose == "save":
            ps = float(((facts.get("prices") or {}).get("pound_sell")) or 0)
            if not ps:
                return None
            if not budget:
                if "budget" in asked:
                    return None
                return ask("budget", f"{ok}للادخار أنسب شي الجنيهات الذهب، لأنها أسهل في البيع بعدين. سعر الجنيه اليوم {ps:,.0f} ريال يمني. "
                                     "كم ميزانيتك تقريباً؟ وأقول لك كم جنيه تقدر تاخذ.")
            if "save_plan" in asked:
                return None
            n = int(float(budget) // ps)
            basis = "سعر اليوم" if facts.get("price_today") else "آخر سعر مسجل"
            if n < 1:
                return ask("save_plan", f"سعر الجنيه {ps:,.0f} ريال يمني على {basis}، وميزانيتك أقل منه شوي. تقدر تزيدها شوي، "
                                        "ولا تحب أعرض لك قطع ذهب خفيفة ضمن ميزانيتك؟")
            return ask("save_plan", f"بميزانية {float(budget):,.0f} تقدر تاخذ {n} جنيه ذهب، مجموعها {n * ps:,.0f} ريال يمني على {basis}، "
                                    "والسعر النهائي بسعر يوم الشراء.")
        if not (f.get("occasion") or f.get("style")) and "use" not in asked and not (kind and (budget or weight)):
            return ask("use", ok + "لبس يومي، ولا لمناسبة وتبغاه لافت للحضور؟")
        if not kind and "kind" not in asked:
            kinds = self._kind_names()
            if kinds:
                return ask("kind", f"{ok}وش النوع اللي تحبه: {'، ولا '.join(kinds[:6])}؟")
        if not (budget or weight) and "budget" not in asked:
            return ask("budget", ok + "وكم ميزانيتك تقريباً، أو الوزن اللي في بالك؟ عشان أعرض لك اللي يناسبك بالضبط.")
        return None

    def _priced(self, codes):
        """[(piece, price)] for the codes still on sale online."""
        import core as _core
        out = []
        for code in codes:
            try:
                p = self.store.piece(code)
            except Exception:
                continue
            if p["status"] in ("available", "reserved") and _core.online_ok(self.store, p):
                out.append((p, self.store.piece_price(p)["total"]))
        return out

    @staticmethod
    def _clean_codes(picks):
        return [x for x in dict.fromkeys(re.sub(r"[^A-Za-z0-9]", "", str(x)).upper()[:20] for x in (picks or [])[:40]) if x]

    def _add_pick(self, c, st, t, ref_code, picks, loop):
        """"Add it to my picks": the piece he means goes to his shortlist (his browser adds it), then the total and what is
        left of his budget, and an offer to complete it with a piece that goes with it."""
        import shopstate
        if not st["shown"] or not (has(t, ADD_ONE + ADD_ALL) or (has(t, ["ضيف", "اضف", "اضيف", "حط "]) and has(t, ADD_TO))):
            return None
        batch = shopstate.last_batch(st)
        if has(t, ADD_ALL):
            codes = [e["code"] for e in batch]
        else:
            codes = self._focus(st, ref_code)
            if not codes:
                if len(batch) == 1:
                    codes = [batch[0]["code"]]
                else:
                    names = " ولا ".join(f"«{e.get('title') or e['code']}»" for e in batch[:3])
                    return {"text": f"أي وحدة أضيفها لاختياراتك: {names}؟", "key": "add_which"}
        have = self._priced(codes)
        if not have:
            return {"text": "هذي القطعة ما عادت متاحة، فما أقدر أضيفها. تحب أطلع لك قطع قريبة منها؟", "key": "add_gone"}
        mine = self._clean_codes(picks)
        new = [p["code"] for p, _ in have if p["code"] not in mine]
        allp = self._priced(list(dict.fromkeys(mine + [p["code"] for p, _ in have])))
        total = sum(v for _, v in allp)
        w = f"{sum(float(p['weight']) for p, _ in allp):,.1f}".rstrip("0").rstrip(".")
        n = len(allp)
        count = "قطعة وحدة" if n == 1 else "قطعتين" if n == 2 else f"{n} قطع"
        names = "، ".join(f"«{p['title'] or p['type']}»" for p, _ in have)
        txt = (f"تمام، أضفت {names} لاختياراتك." if new else f"{names} موجودة في اختياراتك من قبل.") + \
              f"\nفي اختياراتك الحين {count}، الوزن {w} جرام، والمجموع {total:,.0f} ريال يمني."
        budget = c["facts"].get("budget") or (st.get("request") or {}).get("budget")
        picked_kinds = {norm(p["type"] or "") for p, _ in allp}
        other = [k for k in self._kind_names() if norm(k) not in picked_kinds and not any(norm(k).startswith(x[:3]) for x in picked_kinds)]
        idea = (" مثل " + " ولا ".join(other[:2])) if other else ""
        cheapest = min([float(p["price"]) for p in self._available() if p["code"] not in mine and p["code"] not in new] or [0])
        if budget:
            left = float(budget) - total
            if left >= cheapest > 0:
                txt += f"\nباقي من ميزانيتك {left:,.0f} ريال. تبغى نكمّلها بقطعة تناسبه{idea}؟"
                loop["complete_offer"] = st["turn"]
            elif left < 0:
                txt += f"\nصرت فوق ميزانيتك بـ{-left:,.0f} ريال. تبغى نكمل الشراء كذا، ولا نبدّل قطعة بأخف منها؟"
            else:
                txt += "\nوصلت لميزانيتك تقريباً. تبغى نكمل الشراء؟"
        else:
            txt += f"\nتبغى نكمّل بقطعة ثانية تناسبه{idea}، ولا نكمل الشراء؟"
            loop["complete_offer"] = st["turn"]
        st["selected"] = have[-1][0]["code"]
        return {"text": txt, "key": "add_pick", "add_picks": new, "suggest": ["نكمّل الميزانية", "نكمل الشراء"]}

    def _checkout(self, st, t, picks, facts):
        """"Let's complete the purchase" with pieces in his picks: the list and its total, then how to buy and where to collect."""
        if not CHECKOUT.search(" " + t + " "):
            return None
        mine = self._clean_codes(picks)
        if not mine:
            return None
        summary = self._picks_answer(mine, facts)
        have = [p["code"] for p, _ in self._priced(mine)]
        if not have:
            return {"text": summary, "key": "checkout_empty"}
        dep = facts.get("deposit") or {}
        hs = SR._hours_short(facts.get("hours"))
        steps = ["عشان تكمل الشراء:",
                 "١. اضغط زر الواتساب تحت، وتوصل اختياراتك لفريق المبيعات بأرقامها.",
                 "٢. يثبتون معك الحجز والدفع" + (f"، وتقدر تحجزها بعربون {dep.get('pct', 10)}٪ تنحفظ لك {dep.get('hours', 24)} ساعة"
                                                 if dep.get("enabled") else "") + ". والسعر النهائي بسعر الذهب يوم الشراء.",
                 f"٣. الاستلام من المحل: {facts.get('name') or 'جمال المشرقي للذهب والمجوهرات'}، {facts.get('address') or ''}، {hs}."]
        return {"text": summary + "\n\n" + "\n".join(steps), "key": "checkout", "codes": have}

    def _picks_answer(self, picks, facts):
        """The customer's own shortlist (sent by his browser): how many pieces, their weight and their total, by the system."""
        import core as _core
        if picks is None:
            return "ما أشوف اختياراتك من هنا. افتح «اختياراتي» (زر القلب فوق) وتشوف القطع ومجموعها."
        codes = [x for x in dict.fromkeys(re.sub(r"[^A-Za-z0-9]", "", str(x)).upper()[:20] for x in picks[:40]) if x]
        if not codes:
            return "اختياراتك فاضية الحين. أي قطعة تعجبك اضغط القلب اللي عليها وتنضاف، وأقول لك مجموعها."
        have, gone = [], 0
        for code in codes:
            try:
                p = self.store.piece(code)
            except Exception:
                gone += 1
                continue
            if p["status"] in ("available", "reserved") and _core.online_ok(self.store, p):
                have.append((p, self.store.piece_price(p)["total"]))
            else:
                gone += 1
        if not have:
            return "القطع اللي في اختياراتك ما عادت متاحة الحين. تحب أطلع لك قطع قريبة منها؟"
        n = len(have)
        count = "قطعة وحدة" if n == 1 else "قطعتين" if n == 2 else f"{n} قطع" if n <= 10 else f"{n} قطعة"
        names = "، ".join(f"«{p['title'] or p['type']}»" for p, _ in have[:4]) + (" وغيرها" if n > 4 else "")
        w = f"{sum(float(p['weight']) for p, _ in have):,.1f}".rstrip("0").rstrip(".")
        basis = "على سعر الذهب اليوم" if facts.get("price_today") else "على آخر سعر ذهب مسجل"
        txt = f"في اختياراتك {count}: {names}.\nالوزن الإجمالي {w} جرام، والمجموع {sum(v for _, v in have):,.0f} ريال يمني {basis}."
        if gone:
            txt += "\nوفيه " + ("قطعة وحدة" if gone == 1 else "قطعتين" if gone == 2 else f"{gone} قطع") + \
                   " في اختياراتك ما عادت متاحة، فما حسبتها."
        return txt

    def chat(self, session, message, visitor=None, picks=None):
        t0 = time.time()
        heavier_ref = None
        lighter_ref = None
        message = (message or "").strip()[:600]
        session = re.sub(r"[^A-Za-z0-9_-]", "", session or "")[:40] or "anon"
        visitor = re.sub(r"[^A-Za-z0-9_-]", "", visitor or "")[:40] or None
        if not message:
            return {"text": "", "pieces": []}
        cfg = self.cfg()
        t = norm(message)
        import difflib
        import shopstate
        with self.lock:
            c = self._ctx(session)
            self.update_facts(c, t)
            st = c["state"]
            st["turn"] += 1
            loop = st.setdefault("loop", {})
            # memory across visits only with the customer's consent, and only what he said himself
            base = self.taste.load(visitor) if visitor else None
            consent = bool(base and base.get("consent"))
            pkey = visitor if (consent or not visitor) else (visitor + "~" + session.split("-")[0])[:90]
            prof = base if consent else self.taste.load(pkey)
            ref_code = shopstate.resolve_ref(st, message)
            self._kind_rules(st, t)
            try:
                self._learn(prof, c, message, t, visitor, session, only_session=not consent)
            except Exception:
                pass                          # the taste profile must never stop a reply
            stage, _, need = self.classify(c, t)
            c["stage"] = stage
            c["msgs"] += 1
            hist = self.store.q("""SELECT role, content FROM chat_logs WHERE session=? AND role IN ('user','assistant')
                                   ORDER BY id DESC LIMIT ?""", (session, int(cfg["history_msgs"])))[::-1]
            prev = next((h["content"] for h in reversed(hist) if h["role"] == "assistant"), "")
            facts = self._facts(c, st)
            r = SR.route(message, shown=bool(st["shown"]), ref=ref_code)
            ans = SR.consent_reply(message) if visitor and loop.get("consent_asked") == st["turn"] - 1 else None
            if ans:
                r = dict(r, path="template", faq=[ans])
            asked = loop.get("asked") or []
            repeat = sum(1 for q in asked if len(t) > 6 and difflib.SequenceMatcher(None, q, t).ratio() >= 0.85)
            loop["asked"] = (asked + [t])[-8:]
            if "misunderstood" in r["selling"]:
                loop["mis"] = loop.get("mis", 0) + 1
            k = (sum(map(ord, session)) + st["turn"]) % 7
            # ---- the common questions: ready answers from the shop's facts (no model, no cards, free)
            if r["path"] == "template":
                if visitor and not consent and not loop.get("consent_asked"):
                    facts["consent_ask"] = self._consent_summary(st, c)
                text, fl = SR.answer(r["faq"], facts, k, message)
                if norm(text) == norm(prev):                        # never the same words twice in a row
                    text, fl = SR.answer(r["faq"], facts, k + 1, message)
                res = {"text": text, "pieces": [], "stage": stage, "canned": True, "suggest": self._suggest(c)}
                if fl.get("consent") and visitor:
                    prof["consent"] = True
                    pkey = visitor
                if fl.get("consent_asked"):
                    loop["consent_asked"] = st["turn"]
                if fl.get("handoff"):
                    codes = self._focus(st, ref_code)
                    res["handoff"] = self.whatsapp_link(codes, "buy" if set(r["faq"]) & {"discount", "human"} else "details")
                    self._record_handoff(session, "، ".join(SR.LABEL.get(i, i) for i in r["faq"]), message, codes)
                if "account" in r["faq"]:
                    fc = self._focus(st, ref_code)
                    if not fc and r.get("kinds"):
                        import shopstate as _ss
                        ws = [norm(w) for k_ in r["kinds"] for w in SR.KIND_WORDS.get(k_, [])]
                        cand = [e for e in _ss.last_batch(st) if any(w in norm((e.get("kind") or "") + " " + (e.get("title") or "")) for w in ws)]
                        fc = [cand[0]["code"]] if len(cand) == 1 else []
                    try:
                        op = self.store.piece(fc[0]) if fc else None
                        if op and op["status"] == "available":
                            res["offer"] = self._public(op)
                            res["offer"]["wa"] = self.whatsapp_link([fc[0]], "buy")
                    except Exception:
                        pass
                if fl.get("alert"):
                    self._alert("شكوى من زبون في محادثة الموقع:\n«" + message[:300] + "»\nانحوّل لواتساب فريق المبيعات.")
                self._log(session, message, text, "tpl:" + ",".join(r["faq"]), 0, 0, 0)
                self._save_ctx(session, c)
                self.taste.save(pkey, prof)
                self.store.db.commit()
                if self.analytics:
                    self.analytics.log_ai(session, "-", "canned", stage, "tpl:" + ",".join(r["faq"]), 0, 0, 0, 0.0,
                                          int((time.time() - t0) * 1000), need)
                return res
            # ---- the price of a piece already shown: the system's numbers, never the model's arithmetic
            if r["path"] == "llm" and not r["faq"] and not (set(r["selling"]) - {"piece", "currency", "browse", "budget"}):
                ptxt = self._price_answer(st, ref_code, message, facts)
                if ptxt:
                    self._log(session, message, ptxt, "tpl:piece_price", 0, 0, 0)
                    self._save_ctx(session, c)
                    self.taste.save(pkey, prof)
                    self.store.db.commit()
                    if self.analytics:
                        self.analytics.log_ai(session, "-", "canned", stage, "tpl:piece_price", 0, 0, 0, 0.0,
                                              int((time.time() - t0) * 1000), need)
                    return {"text": ptxt, "pieces": [], "stage": stage, "canned": True, "suggest": self._suggest(c)}
            # ---- "what do my picks come to?" (his shortlist, sent by his browser) and "a budget, what would you bring me?"
            ktxt, kname, extra = None, None, {}
            done = None if r["faq"] else (self._checkout(st, t, picks, facts) or self._add_pick(c, st, t, ref_code, picks, loop))
            if done:
                ktxt, kname = done["text"], "tpl:" + done["key"]
                if done.get("codes"):
                    extra["handoff"] = self.whatsapp_link(done["codes"], "buy")
                    self._record_handoff(session, "إكمال شراء اختياراته", message, done["codes"])
                if done.get("add_picks") is not None:
                    extra["add_picks"] = done["add_picks"]
                if done.get("suggest"):
                    extra["suggest"] = done["suggest"]
            elif SR.PICKS.search(" " + t + " ") and not r["faq"]:
                ktxt, kname = self._picks_answer(picks, facts), "tpl:picks"
            else:
                q = self._discovery(c, st, r, t, loop, facts)
                if q:
                    ktxt, kname = q["text"], "tpl:ask_" + q["key"]
                    if q.get("handoff"):
                        self._record_handoff(session, "ادخار: جنيهات ذهب", message, [])
            if ktxt:
                self._log(session, message, ktxt, kname, 0, 0, 0)
                self._save_ctx(session, c)
                self.taste.save(pkey, prof)
                self.store.db.commit()
                if self.analytics:
                    self.analytics.log_ai(session, "-", "canned", stage, kname, 0, 0, 0, 0.0, int((time.time() - t0) * 1000), need)
                return dict({"text": ktxt, "pieces": [], "stage": stage, "canned": True, "suggest": self._suggest(c)}, **extra)
            # he said yes to completing his budget after adding a piece: search inside what is left
            if loop.get("complete_offer") == st["turn"] - 1 and COMPLETE.search(" " + t + " ") and picks:
                budget0 = c["facts"].get("budget") or (st.get("request") or {}).get("budget")
                if budget0:
                    spent = sum(v for _, v in self._priced(self._clean_codes(picks)))
                    loop["budget_left"] = max(0.0, float(budget0) - spent)
                    loop["left_turn"] = st["turn"]
            # ---- the model's turn, unless it is off, capped or the chat is very long
            why = "limit" if c["msgs"] > int(cfg["session_msg_limit"]) else ("off" if not (cfg.get("enabled") and cfg.get("api_key")) else None)
            if not why:
                day, month = self._spent()
                if day >= float(cfg["daily_cap_usd"]) or month >= float(cfg["monthly_cap_usd"]):
                    why = "cap"
                    self._cap_alert(day, month, cfg)
            pre = [i for i in r["faq"] if i not in SR.TERMINAL]
            pre_text = SR.answer(pre, facts, k, message, closing=False)[0] if pre else ""
            if why:
                res = self._finish_plain(session, message, c, st, prof, pkey, r, why, pre_text, ref_code, stage, need, t0)
                self.store.db.commit()
                return res
            no_cards = bool(r["faq"]) and not r["selling"]
            known = {"weight": c["facts"].get("weight"),
                     "occasion": bool(c["facts"].get("occasion") or st["request"].get("occasion")),
                     "kind": bool(c["facts"].get("kind") or st["request"].get("category")),
                     "budget": bool(c["facts"].get("budget") or st["request"].get("budget") or st["request"].get("weight_max"))}
            bridal = c["facts"].get("occasion") in ("عرس", "خطوبة")
            mom, discovery = SR.moment(r, known, bool(st["shown"]), ref_code, pre, self._sold_ref(message), bridal,
                                       "browse_strong" in r["selling"], repeat, no_cards)
            saver = None
            try:
                _m = norm(message)
                bud = c["facts"].get("budget") or st["request"].get("budget")
                if bud and re.search(r"ادخار|ادخر|استثمار", _m) and not SR.route(_m)["kinds"] and not ref_code and not st["shown"] \
                        and not r["faq"] and (not re.search(r"للبس|البسها|تلبس", _m) or re.search(r"ما\s+(?:راح\s+|ح)?(?:تلبس|البس)|بدون لبس|مو للبس|مو لللبس", _m)):
                    # a saver with a budget: the ingots and gold pounds in stock under it come first, picked by the system
                    sv = []
                    for kk in ("سبيكة", "جنيه"):
                        ex = self.search_products({"kind": kk, "count": 2, "max_price": bud}, copy.deepcopy(st), prof, c["facts"],
                                                  exclude_shown=False)
                        sv += [i["code"] for i in (ex.get("items") or []) if i["code"] not in sv]
                    if sv:
                        saver = [self._public(self.store.piece(x)) for x in sv[:2]]
            except Exception:
                saver = None
            if saver:
                import shopstate
                text = ("للادخار الأنسب السبيكة أو الجنيه، لأن سعرها أقرب لقيمة الذهب نفسه. هذي المتوفرة ضمن ميزانيتك، والسعر النهائي "
                        "بسعر يوم الشراء.")
                c["shown"] += [x["code"] for x in saver]
                shopstate.register_shown(st, saver)
                self._log(session, message, text, "plain:saver", 0, 0, 0)
                self._save_ctx(session, c)
                self.taste.save(pkey, prof)
                self.store.db.commit()
                return {"text": text, "pieces": saver, "stage": stage, "canned": True, "suggest": self._suggest(c)}
            if loop.get("left_turn") == st["turn"]:
                mom += (f"\n\nيكمّل ميزانيته بعد اختياراته: الباقي منها {loop['budget_left']:,.0f} ريال يمني. استدعِ search_pieces "
                        "بنوع يكمّل اللي اختاره (مو نفس النوع)، والبحث يلتزم بالباقي تلقائياً. لا تعرض شي فوق الباقي.")
            if st["shown"] and SR.LIGHTER.search(" " + t + " ") and not SR.HEAVIER.search(" " + t + " "):
                lb_ = __import__("shopstate").last_batch(st)
                lighter_ref = ref_code or (min(lb_, key=lambda e: e.get("weight") or 1e9)["code"] if lb_ else None)
                if lighter_ref:
                    mom += (f"\n\nطلب أخف: القياس على [[{lighter_ref}]]. استدعِ search_pieces وسيلتزم بالأخف منها فقط، واعرض أقرب قطعتين أخف. "
                            "إذا ما ظهر شي، قل بصراحة إنها أخف قطعة متوفرة عندنا ولا تعرض أثقل.")
            if st["shown"] and SR.HEAVIER.search(" " + t + " "):      # "heavier": measured against what he means or the last batch
                heavier_ref = ref_code or self._heaviest_last(st)
                if heavier_ref:
                    mom += ("\n\nيبغى قطع أثقل من اللي شافها: استدعِ search_pieces بنفس النوع (الفلتر heavier_than_code ينضاف تلقائياً "
                            f"على [[{heavier_ref}]])، واعرض أقرب قطعتين أثقل منها. لا تعرض قطعة أخف أو بنفس الوزن.")
            dynamic = self._dynamic(c, stage, prof, session, facts, consent, mom)
            if ref_code:
                e = shopstate.find(st, ref_code)
                dynamic += (f"\n\n## الزبون يشير في رسالته إلى: [[{ref_code}]] {e['title'] if e else ''} "
                            "(محسوب من سجل العرض في النظام؛ اعتمد هذا الرمز، ولا تسأله أي قطعة يقصد)")
        # the part that never changes first (the provider caches it), what changes each turn at the end
        msgs = [{"role": "system", "content": CORE_PROMPT}] + \
               [{"role": h["role"], "content": h["content"][:400]} for h in hist] + \
               [{"role": "system", "content": dynamic}, {"role": "user", "content": message}]
        if no_cards:
            cfg = dict(cfg, extra=dict(cfg.get("extra") or {}, tool_choice="none"))
        t_in = t_cached = t_out = 0
        ctx = {"msg": t, "said": norm(" ".join([h["content"] for h in hist if h["role"] == "user"])), "session": session, "visitor": visitor, "profile": prof, "facts": c["facts"], "shown": list(c["shown"]),
               "state": st, "tool_texts": [], "heavier_ref": heavier_ref, "lighter_ref": lighter_ref}
        text = ""
        mind_out = None
        # the mind: one short call that understands the customer and plans the reply (skipped if the transport is replaced, as in tests)
        if cfg.get("brain", True) and getattr(self._call_any, "__func__", None) is SalesAgent._call_any:
            try:
                import brain
                bcfg = dict(cfg, no_tools=True, max_out_tokens=500, extra=dict(cfg.get("extra") or {}, response_format={"type": "json_object"}))
                def _bcall(bm):
                    rr, _ = self._call_any(bcfg, bm)
                    return (rr["choices"][0]["message"].get("content") or ""), (rr.get("usage") or {})
                known_ = "؛ ".join("%s: %s" % (k_, v_) for k_, v_ in (c["facts"] or {}).items() if v_)
                bo = brain.run(_bcall, message, hist, known_[:300], st.get("mind"))
                bu = bo.get("usage") or {}
                t_in += bu.get("prompt_tokens", 0)
                t_out += bu.get("completion_tokens", 0)
                t_cached += (bu.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
                if bo.get("note"):
                    msgs.insert(len(msgs) - 1, {"role": "system", "content": bo["note"]})
                    mind_out = bo["mind"]
                    with self.lock:
                        st["mind"] = bo["mind"]
                        self._trace(session, st["turn"], "mind", {k_: bo["mind"].get(k_) for k_ in ("persona", "asked", "plan", "tool")})
            except Exception:
                pass                                  # the mind must never stop a reply
        try:
            for rnd in range(5):
                if rnd == 4:          # tools done several times without a word yet: ask for the reply itself
                    cfg = dict(cfg, extra=dict(cfg.get("extra") or {}, tool_choice="none"))
                resp, cfg = self._call_any(cfg, msgs)
                u = resp.get("usage") or {}
                t_in += u.get("prompt_tokens", 0)
                t_out += u.get("completion_tokens", 0)
                t_cached += (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
                m = resp["choices"][0]["message"]
                calls = m.get("tool_calls") or []
                if not calls:
                    text = m.get("content") or ""
                    if not text.strip() and resp["choices"][0].get("finish_reason") == "length" \
                            and int(cfg["max_out_tokens"]) < 1500:
                        cfg = dict(cfg, max_out_tokens=1600)     # reasoning models spent the budget thinking
                        continue
                    break
                msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
                for call in calls:
                    try:
                        args = json.loads(call["function"].get("arguments") or "{}")
                        with self.lock:
                            result = self._tool(call["function"]["name"], args, ctx)
                    except Exception as e:      # errors go back to the model, never invented
                        args, result = {}, {"error": str(e)[:200]}
                    body = json.dumps(result, ensure_ascii=False)
                    ctx["tool_texts"].append(json.dumps(args, ensure_ascii=False) + " " + body)
                    msgs.append({"role": "tool", "tool_call_id": call["id"], "content": body})
                    try:      # evidence: what the model asked the backend and what the backend answered
                        short = {k_: result.get(k_) for k_ in ("params", "sorted_by", "eligible_total", "within_budget_total", "note",
                                                              "code", "ok", "error") if isinstance(result, dict) and k_ in result}
                        if isinstance(result, dict) and result.get("items"):
                            short["items"] = [(i.get("code"), i.get("price") or i.get("total_yer")) for i in result["items"]]
                        if isinstance(result, dict) and result.get("outside_budget"):
                            short["outside_budget"] = [(i["code"], i["price"]) for i in result["outside_budget"]]
                        with self.lock:
                            self.store.db.execute("INSERT INTO ai_trace (ts,session,turn,tool,args,result) VALUES (?,?,?,?,?,?)",
                                                  (s_now(), session, st["turn"], call["function"]["name"],
                                                   call["function"].get("arguments") or "{}", json.dumps(short, ensure_ascii=False)))
                    except Exception:
                        pass
            # every reply is checked by rules before it goes out: one rewrite, then a safe reply
            with self.lock:
                env = self._check_env(text, message, hist, ctx, r, facts, prev, dynamic, pre_text, no_cards, discovery, c)
            chk = SR.check_reply(text, env)
            note_extra = ""
            if chk["problems"]:
                keys = [k_ for k_, _ in chk["problems"]]
                with self.lock:
                    self._trace(session, st["turn"], "check", {"problems": keys})
                # the draft travels inside the instruction (as an unfinished reply the model would carry it on)
                msgs.append({"role": "system", "content": SR.rewrite_note(chk["problems"], text) + note_extra})
                cfg2 = dict(cfg, extra=dict(cfg.get("extra") or {}, tool_choice="none"))
                resp, _ = self._call_any(cfg2, msgs)
                u = resp.get("usage") or {}
                t_in += u.get("prompt_tokens", 0)
                t_out += u.get("completion_tokens", 0)
                t_cached += (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
                new = resp["choices"][0]["message"].get("content") or ""
                with self.lock:
                    env["kinds"].update(self._kinds(re.findall(r"\[\[([A-Za-z0-9]+)\]\]", new)))
                chk2 = SR.check_reply(new if new.strip() else text, env)
                with self.lock:
                    self._trace(session, st["turn"], "guard_rewrite", {"why": keys, "left": [k_ for k_, _ in chk2["problems"]]})
                if chk2["severe"]:
                    with self.lock:
                        found = [] if (no_cards or env.get("broad")) else self._safe_pieces(c, st, prof)
                    if env.get("social") and any(k_ == "deadend" for k_, _ in chk2["problems"]) and not env.get("broad"):
                        text = (text or "").rstrip() + SR.SAFE_SERVE
                    elif env.get("broad"):
                        text = SR.SAFE_QUALIFY
                        with self.lock:
                            self._trace(session, st["turn"], "fallback", {"left": [k_ for k_, _ in chk2["problems"]], "asked": True})
                    elif found:
                        text = SR.SAFE_SHOW + "\n" + "\n".join(f"[[{x}]]" for x in found[:2])
                        with self.lock:
                            self._trace(session, st["turn"], "fallback", {"left": [k_ for k_, _ in chk2["problems"]], "pieces": True})
                    else:
                        text = SR.SAFE_HANDOFF
                        with self.lock:
                            self._trace(session, st["turn"], "fallback", {"left": [k_ for k_, _ in chk2["problems"]]})
                else:
                    text = chk2["text"]
            else:
                text = chk["text"]
        except urllib.error.HTTPError as e:
            with self.lock:
                res = self._finish_plain(session, message, c, st, prof, pkey, r, "error", pre_text, ref_code, stage, need, t0)
                self.store.db.commit()
            res["error"] = f"{e.code} {str(e.msg)[:200]}"
            import guard
            guard.agent_fail(e)
            return res
        except Exception as e:
            with self.lock:
                res = self._finish_plain(session, message, c, st, prof, pkey, r, "error", pre_text, ref_code, stage, need, t0)
                self.store.db.commit()
            res["error"] = str(e)[:200]
            import guard
            guard.agent_fail(e)
            return res
        import guard
        guard.agent_ok()
        if not text.strip():
            text = "ما وصلتني إجابة مفيدة هالمرة. اكتب طلبك بطريقتك، وبجاوبك مباشرة."
        cost = ((t_in - t_cached) * float(cfg["price_in"]) + t_cached * float(cfg["price_cached"]) +
                t_out * float(cfg["price_out"])) / 1e6
        codes = list(dict.fromkeys(c_.upper() for c_ in re.findall(r"\[\[([A-Za-z0-9]+)\]\]", text)))
        pieces = []
        with self.lock:
            for code in codes[:3]:
                try:
                    p = self.store.piece(code)
                    if __import__("core").online_ok(self.store, p) and p["status"] in ("available", "reserved"):
                        pieces.append(self._public(p))
                except Exception:
                    pass
            c["shown"] += [p["code"] for p in pieces]
            shopstate.register_shown(st, pieces, ctx.get("reasons"))
            c["cost"] = round(c["cost"] + cost, 6)
            if stage == "taste" and not pieces:
                c["set_offered"] = 1
            clean = re.sub(r"\[\[[A-Za-z0-9]+\]\]", "", text)
            clean = clean.replace("**", "")          # the chat shows plain text
            h = len(clean.strip()) // 2               # the model sometimes repeats its whole reply: keep one copy
            st_ = clean.strip()
            if h > 10 and st_[:h].strip() == st_[h:].strip():
                clean = st_[:h]
            parts_ = [x for x in re.split(r"(?<=[.؟!])\s+", clean.strip())]
            seen_, keep_ = set(), []
            for x in parts_:
                k_ = x.strip()
                if len(k_) > 15 and k_ in seen_:
                    continue
                seen_.add(k_)
                keep_.append(x)
            clean = " ".join(keep_) if len(keep_) < len(parts_) else clean
            paras, kept = [x for x in re.split(r"\n\s*\n", clean.strip()) if x.strip()], []
            for x in paras:
                if len(x) > 60 and any(difflib.SequenceMatcher(None, x, y).ratio() > 0.7 for y in kept):
                    continue
                kept.append(x)
            clean = "\n\n".join(kept)
            clean = re.sub(r"[ \t]{2,}", " ", clean)
            clean = re.sub(r" +([،.؛:؟])", r"\1", clean)
            clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
            if hist:
                clean = SR.strip_lead_greet(clean)
            if pre_text:
                clean = SR.drop_repeats(pre_text, clean, bool(hist))
                clean = (pre_text + "\n\n" + clean).strip()
            # hand over to a person when the conversation needs one (the research's hand-off triggers)
            focus = self._focus(st, ref_code)
            if loop.get("mis", 0) >= 2 and not loop.get("mis_done"):
                loop["mis_done"] = True
                clean += "\n\n" + SR.MISUNDERSTOOD_LINE
                self._record_handoff(session, "ما فهم عليه مرتين", message, focus)
            elif repeat >= 2 and not loop.get("rep_done"):
                loop["rep_done"] = True
                clean += "\n\n" + SR.REPEAT_LINE
                self._record_handoff(session, "نفس السؤال ثلاث مرات", message, focus)
            elif c["msgs"] >= 16 and not loop.get("long_done") and ctx.get("handoff") is None and not ctx.get("offer"):
                loop["long_done"] = True
                clean += "\n\n" + SR.LONG_LINE
            self._log(session, message, clean, "ai", t_in, t_out, cost)
            self._save_ctx(session, c)
            prof["last_shown"] = [p["code"] for p in pieces] or prof.get("last_shown", [])
            self.taste.save(pkey, prof)
            self.store.db.commit()
        if self.analytics:
            self.analytics.log_ai(session, cfg["model"], "ai", stage, "jit", t_in, t_cached, t_out, cost,
                                  int((time.time() - t0) * 1000), need)
        res = {"text": clean, "pieces": pieces, "stage": stage, "suggest": self._suggest(c)}
        if mind_out:
            res["interest"] = mind_out.get("interest") or ""
            res["ready"] = bool(mind_out.get("ready"))
        if ctx.get("recorded_request"):
            res["recorded_request"] = True
        if ctx.get("handoff") is not None:
            res["handoff"] = ctx["handoff"]
        if ctx.get("offer"):
            try:
                with self.lock:
                    op = self.store.piece(ctx["offer"])
                    res["offer"] = self._public(op)
                    res["offer"]["wa"] = self.whatsapp_link([ctx["offer"]], "buy")
            except Exception:
                pass
        return res

    def _finish_plain(self, session, message, c, st, prof, pkey, r, why, pre_text, ref_code, stage, need, t0):
        """A reply without the model (caller holds the lock and commits)."""
        import shopstate
        text, pieces = self._plain_reply(c, st, prof, r, why)
        text = ((pre_text + "\n\n") if pre_text else "") + text
        c["shown"] += [p["code"] for p in pieces]
        shopstate.register_shown(st, pieces)
        self._log(session, message, text, "plain:" + why, 0, 0, 0)
        self._save_ctx(session, c)
        self.taste.save(pkey, prof)
        if self.analytics:
            self.analytics.log_ai(session, "-", "canned", stage, "plain:" + why, 0, 0, 0, 0.0, int((time.time() - t0) * 1000), need)
        return {"text": text, "pieces": pieces, "stage": stage, "canned": True, "suggest": self._suggest(c)}

    def _suggest(self, c):
        """Free quick-reply chips based on what we already know."""
        f = c["facts"]
        if c["stage"] == "ready":
            return []
        if not f.get("kind") and not f.get("occasion"):
            return ["أطقم العرايس", "عقود", "سعر الذهب اليوم"]
        if c["shown"] and not c["set_offered"] and f.get("occasion") in ("عرس", "خطوبة"):
            return ["أبغى تنسيق متكامل", "قطع أخف", "أبغى أكلم المبيعات"]
        if c["shown"]:
            return ["عندكم أخف وزن؟", "قطع مشابهة", "أبغى أكلم المبيعات"]
        return []

    def _learn(self, prof, c, message, t, visitor, session, only_session=False):
        """Rules that run on every message (free): site behaviour, clear statements, budget/occasion, and a plain
        "I like it" / "not for me" about the piece(s) shown last."""
        T = self.taste
        T.from_events(prof, visitor, session, only_session=only_session)
        T.from_text(prof, message)
        f = c["facts"]
        if f.get("budget") and (prof.get("budget") or {}).get("max") != f["budget"]:
            T.budget(prof, f["budget"])
        if f.get("occasion"):
            T.occasion(prof, f["occasion"])
        if f.get("kind"):
            T.state(prof, "kind", f["kind"], 0.8) if f["kind"] in __import__("taste").DIMS["kind"] else None
        import shopstate
        st = c.get("state")
        if not st or not st["shown"]:
            return
        target = shopstate.resolve_ref(st, message)
        if not target:
            lb = shopstate.last_batch(st)
            target = lb[0]["code"] if len(lb) == 1 else None
        if not target:
            return
        neg = has(t, ["ما عجبني", "ما عجبتني", "مو حلو", "مو ذوقي", "ما يناسبني", "مو عاجبني", "لا مو", "ما حبيت", "ما ابغاه", "لا ما"])
        pos = has(t, ["عجبني", "عجبتني", "حبيته", "هذا اللي ابغاه", "ابغاه", "اخذه"])
        if not pos and has(t, ["حلو", "حلوه", "روعه", "جميل", "يجنن"]):
            # a general compliment ("عندكم تشكيلات حلوه") is not a like; only when it points at the piece
            pos = len(t.split()) <= 3 and not has(t, ["عندكم", "تشكيل", "محلكم", "الموقع"]) or has(t, ["هذا", "هذي", "هذه"])
        try:
            piece = self.store.piece(target)
        except Exception:
            return
        if neg:
            T.reject(prof, piece)
            shopstate.mark(st, target, rejected=True)
        elif pos:
            T.like(prof, piece, "inferred")
            shopstate.mark(st, target, liked=True)

    def _dynamic(self, c, stage, prof=None, session=None, facts=None, consent=False, moment=""):
        """What changes each turn, sent last: the instruction for this moment, what we know, and the shop's facts.
        (The full sales library is no longer pasted in every turn: the research found piles of rules make agents worse.)"""
        import shopstate
        s = self.store
        facts = facts or self._facts(c, c.get("state"))
        parts = [moment] if moment else []
        f = c["facts"]
        known = "، ".join(f"{k}: {v}" for k, v in f.items()) or "لا شيء بعد"
        parts.append(f"## ما نعرفه عن الزبون (من النظام)\n{known}\nالمرحلة: {stage}")
        try:
            fb = self.front_block()
            if fb:
                parts.append(fb)
        except Exception:
            pass
        st = c.get("state")
        if st:
            summ = shopstate.summary(st)
            if summ:
                parts.append(summ)
            sold = [e["code"] for e in st["shown"] if self._status(e["code"]) not in ("available", "reserved")]
            if sold:
                parts.append("قطع عرضتها وبيعت الآن (لا تعرضها): " + "، ".join(sold))
        if prof is not None:
            summ = self.taste.summary(prof)
            if summ:
                head = "## ملف ذوقه (داخلي، لا تذكره)"
                if consent and self.taste.returning(prof, session) and not c["shown"]:
                    head += (" — زبون راجع ووافق نحفظ طلبه: تقدر تقول مرة وحدة بطبيعية إنه كان يدور على كذا، "
                             "من اللي قاله هو بس")
                parts.append(head + "\n" + summ)
        parts.append(self._shop_facts(facts))
        local = self.skills.local_experience()
        if local and stage != "browse":
            parts.append("## خبرة السوق المحلية المعتمدة\n" + "\n".join(local))
        return "\n\n".join(p for p in parts if p)

    def _shop_facts(self, facts):
        s = self.store
        lines = ["## معلومات المحل المؤكدة (جاوب منها بس)",
                 f"المحل: {facts['name']}، {facts['address']}. الاستلام منه.",
                 f"الدوام: {facts.get('hours') or ''}"]
        pr = facts.get("prices")
        if pr:
            head = (f"أسعار اليوم ({facts.get('price_time') or ''})" if facts.get("price_today") else
                    f"آخر أسعار مسجلة (بتاريخ {facts.get('price_time') or ''}؛ ما تحدثت اليوم، فلا تقل عنها «سعر اليوم»)")
            lines.append(f"{head}: جرام 21 بيع {pr['k21_sell']:,.0f} وشراء {pr['k21_buy']:,.0f} "
                         f"ريال يمني؛ الجنيه بيع {pr['pound_sell']:,.0f} وشراء {pr['pound_buy']:,.0f}. البيع للزبون بسعر البيع.")
            if facts.get("bars"):
                lines.append("السبائك المتوفرة الآن عيار " + " و".join(map(str, facts["bars"])) + " (ابحث عنها بنوع سبيكة)، والمصوغات كلها عيار 21."
                             + (f" جرام 24 للسبائك: بيع {pr['k24_sell']:,.0f} وشراء {pr['k24_buy']:,.0f} ريال يمني." if 24 in facts["bars"] else ""))
            rates = [f"1 ريال سعودي = {pr['sar_rate']:,.0f} ريال يمني" if pr.get("sar_rate") else "",
                     f"1 دولار = {pr['usd_rate']:,.0f} ريال يمني" if pr.get("usd_rate") else ""]
            rates = [x for x in rates if x]
            if rates:
                lines.append("سعر الصرف اليوم: " + "، ".join(rates) + ". أي سعر بعملة ثانية من price_breakdown مع currency بس، لا تحسب بنفسك.")
        try:
            av = self._available()
            if av:   # the making charge is internal: it never reaches the model
                lines.append(f"عدد القطع المتاحة في الموقع الآن: {len(av)}، أخفها {min(p['weight'] for p in av)} جم "
                             f"وأرخصها {min(p['price'] for p in av):,} ريال. المصنعية داخلية: لا تذكرها ولا تفصّل السعر.")
        except Exception:
            pass
        pol = facts.get("policy") or {}
        names = {"returns": "الإرجاع والاستبدال", "warranty": "الضمان والتصليح", "branches_near": "المعالم القريبة من المحل",
                 "hours": "أوقات الدوام", "custom_orders": "التفصيل حسب الطلب", "pounds": "الجنيهات والسبائك",
                 "other": "معلومات أخرى"}
        have = [f"{names[k]}: {v.strip()}" for k, v in pol.items() if k in names and k != "hours" and (v or "").strip()]
        if have:
            lines.append("سياسات المحل:\n" + "\n".join(have))
        lines.append("الشراء: من صفحة القطعة بتحويل كامل بسعر الذهب وقت التحويل، أو في المحل مباشرة. التأكيد بعد مراجعة "
                     "المحاسب، والاستلام من المحل بفاتورة رسمية. ما فيه تقسيط ولا آجل ولا تبديل ذهب بذهب.")
        d = facts.get("deposit") or {}
        if d.get("enabled"):
            lines.append(f"إذا سأل عن الحجز بس: الحجز بعربون {d.get('pct', 10)}% من صفحة القطعة يحفظها {d.get('hours', 24)} ساعة، "
                         "وما يثبت السعر؛ السعر النهائي بسعر الذهب يوم الشراء. لا تعرضه من نفسك.")
        missing = [names[k] for k in ("returns", "warranty", "branches_near", "custom_orders", "pounds") if not (pol.get(k) or "").strip()]
        if missing:
            lines.append("غير مؤكد عندك: " + "، ".join(missing) + ". إذا سُئلت عنها قل بجملة إن هذي المعلومة ما عندك مؤكدة، "
                         "واذكر عنوان المحل إذا يفيد، ولا تخترع أبداً.")
        lines.append("قاعدة التوفر (لك أنت): نبيع القطع اللي في الموقع بس. أي شي مو موجود فيه (سبائك، أو نوع ما رجع في البحث) "
                     "لا تقول إنه متوفر؛ قل «ما عندنا الحين» بكلام عادي.")
        return "\n".join(lines)

    def _status(self, code):
        try:
            p = self.store.piece(code)
            return p["status"] if __import__("core").online_ok(self.store, p) else "hidden"
        except Exception:
            return "missing"

    def _log(self, session, user, assistant, skills, t_in, t_out, cost):
        ts = s_now()
        self.store.db.execute("INSERT INTO chat_logs (session,ts,role,content,skills,tokens_in,tokens_out,cost)"
                              " VALUES (?,?,?,?,?,?,?,?)", (session, ts, "user", user, None, 0, 0, 0))
        self.store.db.execute("INSERT INTO chat_logs (session,ts,role,content,skills,tokens_in,tokens_out,cost)"
                              " VALUES (?,?,?,?,?,?,?,?)", (session, ts, "assistant", assistant, skills, t_in, t_out, cost))

    CHAIN = ["gpt-6-luna", "gpt-5.4-mini", "gpt-5-mini", "gpt-4.1-mini", "gpt-4o-mini"]

    @staticmethod
    def _model_err(code, body):
        b = body.lower()
        return code in (400, 403, 404) and ("model" in b or "does not exist" in b or "not have access" in b)

    def _call_any(self, cfg, msgs):
        """Try the configured model, then a chain of known models; remember the one that works."""
        good = getattr(self, "_good", {})
        want = cfg["model"]
        order = [good.get(want, want)] + [want] + [cfg.get("fallback_model")] + self.CHAIN
        tried, last = set(), None
        for m in order:
            if not m or m in tried:
                continue
            tried.add(m)
            c2 = cfg if m == cfg["model"] else dict(cfg, model=m, price_in=cfg["fallback_price_in"],
                                                      price_cached=cfg["fallback_price_cached"],
                                                      price_out=cfg["fallback_price_out"])
            big = getattr(self, "_big", set())
            reff = getattr(self, "_reff", {})
            if m in reff:
                c2 = dict(c2, reasoning_effort=reff[m])
            if m in big:
                c2 = dict(c2, max_out_tokens=max(2500, int(c2["max_out_tokens"]) * 4))
            try:
                try:
                    r = self._call(c2, msgs)
                except urllib.error.HTTPError as e0:
                    b0 = e0.read().decode(errors="ignore")
                    if e0.code == 400 and "reasoning_effort" in b0 and m not in reff:
                        # tools need thinking switched off on some models ("none"); older ones want "minimal"
                        for eff in ("none", "minimal"):
                            try:
                                r = self._call(dict(c2, reasoning_effort=eff), msgs)
                                reff[m] = eff
                                self._reff = reff
                                good[want] = m
                                self._good = good
                                return r, dict(c2, reasoning_effort=eff)
                            except urllib.error.HTTPError as e1:
                                b0 = e1.read().decode(errors="ignore")
                                e0 = e1
                        raise urllib.error.HTTPError(e0.url, e0.code, "", e0.hdrs, io.BytesIO(b0.encode()))
                    if e0.code == 400 and "max_tokens" in b0:      # thinking models need more room
                        c2 = dict(c2, max_out_tokens=max(2500, int(c2["max_out_tokens"]) * 4))
                        r = self._call(c2, msgs)
                        big.add(m)
                        self._big = big
                    else:
                        raise urllib.error.HTTPError(e0.url, e0.code, "", e0.hdrs, io.BytesIO(b0.encode()))
                good[want] = m
                self._good = good
                return r, c2
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="ignore")
                last = urllib.error.HTTPError(e.url, e.code, body[:300], e.hdrs, None)
                if e.code not in (400, 403, 404):      # key / balance problems: no point trying others
                    raise last
        raise last

    TRAIT_PROMPT = ("أنت خبير مجوهرات ذهب. انظر لصورة القطعة وصف شكلها البصري فقط، بدون مبالغة ولا صفات تسويقية. "
                    "أرجع JSON فقط بهذه المفاتيح: detail (هادئ|متوسط|غني) = كثافة التفاصيل؛ presence (ناعم|متوسط|ملفت) = "
                    "قوة حضورها عند اللبس؛ composition = قائمة من [وحدات متكررة، تكوين مركزي، متدرج، طبقات، متناظر، "
                    "شراشيب، ورود، تخريم] بما يظهر فعلاً فقط؛ character (تراثي|كلاسيكي|عصري)؛ note = جملة واحدة قصيرة "
                    "تصف كيف بُنيت القطعة (وش في الوسط، الأطراف، التكرار)؛ title_en = اسم إنجليزي قصير راقٍ للقطعة "
                    "(3 إلى 6 كلمات، بدون كلمة gold). لا تخمّن شيئاً لا يظهر في الصورة.")

    FRONT_PROMPT = ("صف باختصار ما يظهر فعلاً في هذه الصورة من واجهة موقع محل ذهب: نوع القطع، عددها تقريباً، وضعيتها (على عارضة أو يد أو "
                    "مجسم أو خلفية)، الألوان والجو العام، وأي نص ظاهر. جملتان إلى ثلاث بالعربية، بدون تسويق ولا مبالغة، ولا تخمّن شيئاً لا يظهر.")

    def _front_items(self):
        """What the visitor sees on the home page right now: [(key, label, file, linked code)]. The video is read from its poster frame."""
        s = self.store
        out = []
        for i, n in enumerate((s.setting("hero", []) or [])[:3]):
            if n:
                out.append((f"h{i + 1}", f"صورة الواجهة {i + 1}", n, ""))
        hv = s.setting("hero_video", None) or {}
        if hv.get("file"):
            out.append(("video", "فيديو الواجهة", hv.get("poster") or "", hv.get("code") or ""))
        ar = s.setting("arrival", None) or {}
        if ar.get("file"):
            out.append(("arrival", "صورة «وصل حديثاً»", ar["file"], ar.get("code") or ""))
        return out

    def set_front_note(self, key, text, src="staff", file=""):
        """A note the staff wrote about one of the front pictures (it wins over the machine's description)."""
        with self.lock:
            notes = dict(self.store.setting("front_notes", {}) or {})
            if text:
                notes[key] = {"f": file, "t": str(text)[:400], "src": src}
            else:
                notes.pop(key, None)
            self.store.set_setting("front_notes", notes)
            self.store.db.commit()

    def describe_front(self):
        """Reads each front picture once (and again when it is replaced). Returns how many were described."""
        with self.lock:
            cfg = self.cfg()
        if not (cfg.get("enabled") and cfg.get("api_key")):
            return 0
        import base64
        n = 0
        with self.lock:
            items = self._front_items()
            notes = dict(self.store.setting("front_notes", {}) or {})
        for key, label, f, code in items:
            cur = notes.get(key) or {}
            if not f or (cur.get("f") == f and cur.get("t")) or cur.get("src") == "staff":
                continue
            try:
                from PIL import Image
                path = os.path.join(self.store.base_dir, "media", self.store.mode, f)
                im = Image.open(path)
                im.thumbnail((768, 768))
                b = io.BytesIO()
                im.convert("RGB").save(b, "JPEG", quality=82)
                url = "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
                msgs = [{"role": "system", "content": self.FRONT_PROMPT},
                        {"role": "user", "content": [{"type": "text", "text": label},
                                                     {"type": "image_url", "image_url": {"url": url, "detail": "low"}}]}]
                txt = None
                for m in [cfg["model"], "gpt-4.1-mini", "gpt-4o-mini"]:
                    try:
                        payload = {"model": m, "messages": msgs, "max_completion_tokens": 300}
                        req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(payload).encode(),
                                                     headers={"Authorization": "Bearer " + cfg["api_key"], "Content-Type": "application/json"})
                        with urllib.request.urlopen(req, timeout=60) as r:
                            txt = json.loads(r.read().decode())["choices"][0]["message"]["content"]
                        break
                    except Exception:
                        continue
                if txt and txt.strip():
                    self.set_front_note(key, txt.strip(), "vision", f)
                    n += 1
            except Exception:
                continue
        return n

    def front_block(self):
        """For the assistant: what is on the home page (hero pictures, hero video, new-arrival photo) and which piece each opens."""
        s = self.store
        items = self._front_items()
        if not items:
            return ""
        notes = s.setting("front_notes", {}) or {}
        lines = []
        for key, label, f, code in items:
            nt = notes.get(key) or {}
            txt = nt.get("t") if (nt.get("f") == f or nt.get("src") == "staff") else ""
            line = f"- {label}: " + (txt or "لم يُوصف بعد")
            if key == "video" and not txt:
                line = f"- {label}: فيديو للمحل (لا أعرف تفاصيله)"
            if code:
                try:
                    p = s.piece(code)
                except Exception:
                    p = None
                if p:
                    line += f" | تفتح على القطعة [[{p['code']}]] ({p['title'] or p['type']}، {p['weight']:g} جم)"
            lines.append(line)
        return ("## واجهة الموقع الآن (اللي يشوفه الزبون في الصفحة الرئيسية)\n" + "\n".join(lines) +
                "\nإذا سأل الزبون عما يشوفه في الصورة أو الفيديو أو «وصل حديثاً»، أجبه من هذا الوصف فقط، وإذا في قطعة مربوطة اعرضها له. لا تخترع تفاصيل غير مكتوبة.")

    def tag_traits(self, limit=6):
        """Reads the look of untagged pieces from their photo, once per piece. Returns how many were tagged."""
        cfg = self.cfg()
        if not (cfg.get("enabled") and cfg.get("api_key")):
            return 0
        import base64
        from taste import DIMS
        with self.lock:
            bid = __import__("core").online_branch(self.store)       # only pieces customers can see get read
            rows = [p for p in self.store.q("SELECT * FROM pieces WHERE status IN ('available','reserved') AND show_online=1 "
                                             + ("AND branch_id=? " if bid else "") +
                                             "AND (traits IS NULL OR traits='') ORDER BY created_at DESC LIMIT ?",
                                             ((bid, limit) if bid else (limit,)))]
        n = 0
        for p in rows:
            try:
                from core import original_photo
                orig = original_photo(p)          # the look is read from the real photo, never the styled one
                if not orig:
                    continue
                path = os.path.join(self.store.base_dir, "media", self.store.mode, orig)
                from PIL import Image
                im = Image.open(path)
                im.thumbnail((768, 768))
                b = io.BytesIO()
                im.convert("RGB").save(b, "JPEG", quality=82)
                url = "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
                msgs = [{"role": "system", "content": self.TRAIT_PROMPT},
                        {"role": "user", "content": [{"type": "text", "text": f"القطعة: {p['title'] or p['type']}. {p['description'] or ''}"},
                                                     {"type": "image_url", "image_url": {"url": url, "detail": "low"}}]}]
                data = None
                for m in [cfg["model"], "gpt-4.1-mini", "gpt-4o-mini"]:
                    try:
                        payload = {"model": m, "messages": msgs, "max_completion_tokens": 400,
                                   "response_format": {"type": "json_object"}}
                        req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(payload).encode(),
                                                     headers={"Authorization": "Bearer " + cfg["api_key"], "Content-Type": "application/json"})
                        with urllib.request.urlopen(req, timeout=60) as r:
                            data = json.loads(json.loads(r.read().decode())["choices"][0]["message"]["content"])
                        break
                    except Exception:
                        continue
                if not isinstance(data, dict):
                    continue
                t = {"detail": data.get("detail") if data.get("detail") in DIMS["detail"] else None,
                     "presence": data.get("presence") if data.get("presence") in DIMS["presence"] else None,
                     "composition": [c for c in (data.get("composition") or []) if c in DIMS["composition"]][:5],
                     "character": data.get("character") if data.get("character") in DIMS["character"] else None,
                     "note": str(data.get("note") or "")[:160], "src": "vision"}
                with self.lock:
                    self.store.db.execute("UPDATE pieces SET traits=? WHERE id=? AND (traits IS NULL OR traits='')",
                                          (json.dumps(t, ensure_ascii=False), p["id"]))
                    if data.get("title_en") and not (p["title_en"] if "title_en" in p.keys() else None):
                        self.store.db.execute("UPDATE pieces SET title_en=? WHERE id=?", (str(data["title_en"])[:60], p["id"]))
                    self.store.db.commit()
                n += 1
            except Exception:
                continue
        return n

    def test(self):
        """Admin check: says exactly why the assistant works or not."""
        cfg = self.cfg()
        if not cfg.get("api_key"):
            return {"ok": False, "reason": "لا يوجد مفتاح. الصقه في الإعدادات واحفظ."}
        out = []
        for m in [cfg["model"], cfg.get("model_strong")] + self.CHAIN:
            if not m or any(x["model"] == m for x in out):
                continue
            try:
                self._call_one_test(cfg, m)
                out.append({"model": m, "ok": True})
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="ignore")
                why = {401: "المفتاح غير صحيح أو ملغي", 429: "انتهى الرصيد أو تجاوزت الحد — اشحن حساب OpenAI",
                       403: "الحساب ما عنده صلاحية لهذا النموذج"}.get(e.code, "النموذج غير متاح" if self._model_err(e.code, body) else "خطأ")
                out.append({"model": m, "ok": False, "code": e.code, "why": why, "detail": body[:200]})
                if e.code in (401, 429):
                    break
            except Exception as e:
                out.append({"model": m, "ok": False, "why": "تعذر الوصول إلى OpenAI من السيرفر", "detail": str(e)[:200]})
                break
        ok = [x["model"] for x in out if x["ok"]]
        reason = ("يعمل" + ("" if cfg.get("enabled") else " — لكنه موقوف، فعّله من الإعدادات")) if ok else (out[-1]["why"] if out else "")
        return {"ok": bool(ok), "enabled": bool(cfg.get("enabled")), "working": ok, "results": out, "reason": reason}

    def _call_one_test(self, cfg, m):
        try:
            return self._call(dict(cfg, model=m, max_out_tokens=60), [{"role": "user", "content": "قل: تم"}])
        except urllib.error.HTTPError as e:
            b = e.read().decode(errors="ignore")
            if e.code == 400 and "reasoning_effort" in b:
                return self._call(dict(cfg, model=m, max_out_tokens=200, reasoning_effort="none"), [{"role": "user", "content": "قل: تم"}])
            if e.code == 400 and "max_tokens" in b:
                return self._call(dict(cfg, model=m, max_out_tokens=2500), [{"role": "user", "content": "قل: تم"}])
            raise urllib.error.HTTPError(e.url, e.code, "", e.hdrs, io.BytesIO(b.encode()))

    def _call(self, cfg, msgs):
        payload = {"model": cfg["model"], "messages": msgs,
                   "max_completion_tokens": int(cfg["max_out_tokens"])}
        if not cfg.get("no_tools"):
            payload["tools"] = TOOLS
        payload.update(cfg.get("extra") or {})
        if cfg.get("reasoning_effort"):
            payload["reasoning_effort"] = cfg["reasoning_effort"]
        req = urllib.request.Request("https://api.openai.com/v1/chat/completions",
                                     data=json.dumps(payload).encode(), headers={
                                         "Authorization": "Bearer " + cfg["api_key"],
                                         "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=45) as r:
            return json.loads(r.read().decode())


def _when(ts):
    """'2026-11-26 09:12:00' -> 'الساعة 9:12' (today) or '25-11 الساعة 9:12'."""
    try:
        d = dt.datetime.fromisoformat(str(ts)[:19])
    except ValueError:
        return ""
    hm = f"{d.hour}:{d.minute:02d}"
    return f"الساعة {hm}" if d.date() == dt.date.today() else f"{d.day}-{d.month} الساعة {hm}"


def s_now():
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")
