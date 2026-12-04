# دليل النظام للفني (اقرأه قبل أي شيء)

نظام محل جمال المشرقي للذهب. كل شيء يعمل من ملف server.py على السيرفر، وبرنامج الكاشير في الفروع يتحدث من السيرفر.
اللغة: Python بدون مكتبات خارجية، وقاعدة SQLite، والموقع HTML/CSS/JS عادي بدون أطر.
اكتب بنفس أسلوب الملف الذي تعدّله (نفس الدوال المساعدة، نفس شكل الأسماء، نصوص عربية بلهجة المحل).

## أين يوجد كل شيء

### الموقع (للزبائن)
- site/index.html: الصفحة الوحيدة. يحمّل site/js/site.js و site/css/site.css و site/css/v7.css برقم نسخة مثل `?v=1203-nt`.
  **إذا عدّلت site.js أو ملف css لازم تغيّر رقم النسخة في index.html** (مثلاً `?v=1205-sim`)، وإلا الجوالات تعرض النسخة القديمة.
- site/js/site.js (ملف كبير، اقرأه بالمقاطع):
  - `SITE` بيانات الموقع كلها تأتي من `/api/site` (الأسعار، القطع، الإعدادات). `SITE.pieces` القطع المعروضة، `BY[code]` القطعة برقمها.
  - `card(p, extra)` يرسم بطاقة قطعة (الصورة، الاسم، الوزن، السعر). `bindCards(el)` يربط أزرار البطاقات داخل عنصر.
  - `renderPiece(code, via)` صفحة القطعة الواحدة (المعرض، السعر، أزرار الشراء، وفي آخرها قسم «قطع مشابهة»).
  - `money(yer)` و `moneyH(yer)` لعرض السعر بعملة الزائر. `esc(t)` لتأمين النصوص. `$` و `$$` لاختيار العناصر.
  - `T(type, code, ...)` يسجّل حدثاً للإحصاءات (مثل piece_view).
  - حالة القطعة `p.status`: available متوفرة، reserved محجوزة، sold مباعة.
- site/css/v7.css: أحدث تنسيقات الموقع. الألوان متغيرات: `var(--gold)` الذهبي، `var(--mut)` الرمادي الهادئ، `var(--card)` خلفية البطاقة.
  أضف التنسيقات الجديدة في آخر v7.css.
- web.py: خادم الموقع.
  - `site_payload()` يبني ما يصل للموقع في `/api/site`. أي إعداد جديد يحتاجه الموقع يضاف هنا.
  - `live_pieces(s, bid)` القطع المعروضة (متوفرة ومحجوزة فقط). `soldout()` المباعة حديثاً.
- analytics.py: الإحصاءات. `piece_interest()` يرجع لكل رقم قطعة `[عدد الأشخاص الذين فتحوها، عدد من حفظها]`. الوصول من web.py: `self.app.analytics`.

### لوحة الإدارة (للمالك من المتصفح)
- site/admin.html و site/js/admin.js (الواجهة)، و admin.py (الخلفية: `get()` للقراءة و `post()` للحفظ حسب المسار `/api/admin/...`).
- إعدادات اللوحة في admin.js دالة `settings(mp)`، وفي admin.py المسار `/api/admin/settings`.

### تليجرام (للمالك والموظفين)
- telegram_bot.py: البوت. الأزرار تصل كنص يبدأ بـ `c:` وتوزَّع داخل `_handle`.
- control.py: قائمة «⚙️ التحكم». `GROUPS` الأقسام وأزرارها. `features_view(app)` شاشة «🧩 الميزات» ومفاتيحها، و `feature_flip(app, key)` يقلب المفتاح.
- staff_menu.py: القائمة الرئيسية للموظفين (التقارير، القطع، القناة...). tg_channel.py: النشر في قناة المحل.

### مفاتيح التشغيل والإطفاء (الطريقة الصحيحة لأي ميزة قابلة للإطفاء)
- core.py: `FEATURES` قائمة `(المفتاح، الاسم العربي)`. أضف الميزة هنا فتظهر تلقائياً بزر في تليجرام داخل «🧩 الميزات».
- `core.features(s)` يرجع `{المفتاح: مشغّلة؟}`، وكل ميزة مشغّلة افتراضياً.
- لتصل الحالة للموقع: أضف في `site_payload()` سطراً مثل `"اسم": bool(core.features(s).get("المفتاح", True))`، وفي site.js اقرأ `SITE.اسم`.
- لا تبنِ نظام مفاتيح جديداً.

### الأسعار والقطع والبيع
- core.py: قاعدة البيانات والأسعار والقطع والبيع والحجوزات. `s.list_pieces()`، `s.setting(key, default)`، `s.set_setting(key, value)`.
- لا تغيّر قواعد الأسعار أو البيع إلا بطلب صريح.

### وكيل المبيعات وبرنامج الكاشير
- agent.py وكيل الزبائن (واتساب والموقع). `_public(p, price)` شكل القطعة المرسلة للموقع.
- app.py و ui/index.html برنامج الكاشير في الفروع. لا تلمسهما إلا إذا طُلب تعديل البرنامج نفسه.

## قواعد التعديل
- كل تعديل `old` لازم يكون نصاً منسوخاً حرفياً من مقطع قرأته، ويظهر في الملف مرة واحدة. انسخ سطراً أو سطرين كاملين مميزين.
- الأفضل أن يبدأ `old` وينتهي بسطر كامل، ولا تغيّر المسافات في أوله.
- قبل أن تعدّل جزءاً من site.js اطلب مقطعه بأرقام الأسطر، لا تخمّن.
- لا تلمس: tech.py و guard.py و server.py و tests/ و data/، والأسرار، وهيكل قاعدة البيانات.

## وصفات جاهزة (انسخ الشكل حرفياً وغيّر الأسماء فقط)

### وصفة 1: ميزة جديدة لها زر تشغيل وإطفاء في تليجرام وتصل للموقع
core.py، أضف عنصراً في آخر `FEATURES` (الزر في «🧩 الميزات» يظهر وحده بدون أي تعديل في تليجرام):
```
            ("ai", "المساعد داخل البرنامج"), ("KEY", "الاسم العربي للميزة")]
```
web.py داخل `site_payload()` بعد سطر soldout:
```
                "soldout": self.soldout(s, bid),
                "FLAG": bool(core.features(s).get("KEY", True)),
```
site.js: استعمل `SITE.FLAG === false` لإخفاء الميزة (لا تستعمل `!SITE.FLAG` لأن الموقع قد يعمل بدون سيرفر في التجربة).

### وصفة 2: معلومة جديدة لكل قطعة تصل للموقع
web.py داخل `live_pieces`: المعلومة تضاف في سطر `d = dict(...)` كوسيط جديد، مثال حقيقي:
```
            d = dict(self.app.agent._public(p, p.get("price")), gallery=self.gallery(p), NEWFIELD=VALUE)
```
وما تحتاج حسابه مرة واحدة (مثل الإحصاءات) احسبه قبل حلقة `for` ومعه try/except حتى لا يتعطل الموقع لو فشل:
```
        try:
            seen = self.app.analytics.piece_interest() if self.app.analytics else {}
        except Exception:
            seen = {}
```

### وصفة 3: صف بطاقات قطع يُسحب يمين وشمال
CSS في آخر site/css/v7.css:
```
.rail{display:flex;gap:14px;overflow-x:auto;scroll-snap-type:x mandatory;-webkit-overflow-scrolling:touch;padding-bottom:8px;scrollbar-width:none}
.rail::-webkit-scrollbar{display:none}
.rail .card{flex:0 0 min(72vw,260px);scroll-snap-align:start}
```
وفي site.js قسم بعنوان، يختفي إذا القائمة فاضية:
```
'<section class="band" style="padding-top:20px"><div class="sh"><div><span class="eyebrow">عنوان صغير</span><h2 class="ttl">عنوان <em>كبير</em></h2></div></div><div class="rail">' + list.map(function (x) { return card(x) }).join('') + '</div></section>'
```
وبعد وضعه في الصفحة: `$$('.rail', container).forEach(function (r) { bindCards(r) })`.
القطع المتاحة للعرض فقط: `x.status === 'available'`.

### وصفة 4: زر جديد في قائمة التحكم بتليجرام
control.py: أضف الزر في القسم المناسب داخل `GROUPS` بصيغة `("🔹 الاسم", "c:xx")`، واكتب دالة ترجع النص والأزرار:
```
def xx_view(app):
    with app.lock:
        ...اقرأ ما تحتاجه من app.store...
    return "النص للمالك", _back([[{"text": "زر", "callback_data": "c:xx1"}]])
```
telegram_bot.py داخل `_handle`، بجانب معالجة `c:st` وبنفس شكلها:
```
            if text == "c:xx":
                t, k = control.xx_view(app)
                return self._edit(token, chat, mid, t, k)
```
اختر رمزاً `c:` غير مستعمل (ابحث عنه بـ grep قبل استعماله).

### وصفة 5: تغيير شيء في الموقع
بعد أي تعديل في site.js أو css، غيّر رقم النسخة في site/index.html في الأسطر الثلاثة (site.css و v7.css و site.js) إلى رقم واحد جديد.

## طريقة العمل
1. افهم الطلب، وحدد الوصفات التي تحتاجها.
2. اقرأ فقط المقاطع التي ستعدّلها (بأرقام الأسطر أو grep). لا تقرأ ملفاً كاملاً بلا داعٍ: كل قراءة تكلّف.
3. اكتب التعديل كاملاً مرة واحدة، كل الملفات معاً.
4. إذا رجع لك خطأ من الفحص، صحّح المذكور فقط وأعد التعديل كاملاً.
