import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sales_rules as S
F = {"name": "x", "address": "إب", "hours": "9", "prices": {"k21_sell": 52000}, "price_today": True,
     "warranty": "المحل يتاجر في الذهب فقط، وما عنده خدمة تصليح. الضمان هو عيار 21 ووزن القطعة المكتوبين في الفاتورة الرسمية، ومعها رمز تحقق."}
n = ok = 0
def check(name, c, info=""):
    global n, ok
    n += 1; ok += bool(c); print(("PASS " if c else "FAIL ") + name, "" if c else info)
r = S.route("كيف أعرف إنه ذهب أصلي وما فيه غش؟")
check("1 authenticity question is not a complaint", "complaint" not in r["faq"] and "authentic" in r["faq"], r)
t = S.answer(r["faq"], F, 0, "x")[0]
check("2 it explains karat, weight, invoice, verification, no apology/handoff", "رمز تحقق" in t and "آسفين" not in t, t)
check("3 «وين الأسعار؟» gives the price, not the address", S.route("وين الأسعار؟")["faq"] == ["gold_price"])
r = S.route("يا ولد وين الأسعار؟ ما عندكم احترام"); t = S.answer(r["faq"], F, 0, "x")[0]
check("4 rude + price: apology first, then the price", t.startswith("حقك علينا") and "52,000" in t, t)
check("5 a real accusation is still a complaint", S.route("هذا غش ونصابين")["faq"] == ["complaint"])
check("6 «وين المحل» is still the address", S.route("وين المحل")["faq"] == ["location"])
check("7 «لو كان مو أصلي وش يصير؟» is authenticity", S.route("الحلق هذا لو كان مو أصلي وش يصير؟")["faq"] == ["authentic"])
pre = "ما نسوي تبديل ذهب بذهب. وإذا حاب تبيع ذهبك، المحل يشتريه بسعر شراء اليوم بعد الفحص والوزن قدامك."
out = S.drop_repeats(pre, "يا هلا يا غالي. إذا ذهبك عيار 21 سعر الشراء 50,000 ريال. وإذا حاب تبيع ذهبك، المحل يشتريه بسعر شراء اليوم بعد الفحص والوزن قدامك. كم عيار ذهبك؟", True)
check("8 after a ready answer: no second greeting and no repeated sentence", "يا هلا" not in out and out.count("يشتريه") == 0 and "كم عيار" in out, out)
r = S.route("ما أثق في الأسعار، كيف أتأكد؟")
check("9 doubt about prices is answered from the shop's rule, not as selling gold", r["faq"] == ["price_doubt"] and "سعر يوم الشراء" in S.answer(r["faq"], F, 0, "x")[0], r)
check("10 no second greeting at the start of a mid-conversation reply", S.strip_lead_greet("هلا والله، لعرس وبحدود مليونين لقيت لك هذا الطقم") .startswith("لعرس") and S.strip_lead_greet("هلا") == "هلا")
r = S.route("ما أثق، المحل الثاني قال لي إن عندكم غش")
check("11 «they say you sell fake gold» is answered as authenticity, not an apology + hand-over", r["faq"] and "complaint" not in r["faq"] and "authentic" in r["faq"], r)
check("12 «اشتريت وطلع مغشوش» is still a complaint", "complaint" in S.route("اشتريت منكم وطلع مغشوش")["faq"])
out = S.drop_repeats(pre, "أبشر.\nبس للتوضيح، ما عندنا تبديل ذهب بذهب؛ ذهبك القديم يُفحص. عندنا طقم وزنه 38.5 جم وسعره 2,117,500 ريال.", True)
check("13 a restated policy and a bare «أبشر» are dropped, the offer stays", "تبديل" not in out and "أبشر" not in out and "طقم" in out, out)
check("14 an apology for a delay that did not happen is dropped from the start", S.strip_lead_greet("أعتذر لك باختصار عن التأخير السابق. خاتم الألماس ما عندنا، المحل يبيع ذهب.").startswith("خاتم"))
print("SUMMARY", ok, "/", n)
