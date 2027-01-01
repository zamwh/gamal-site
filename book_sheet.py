"""The money and weight book on paper (book.py → sheet.py): the same reports as the screens, printed, as PDF or as Excel. 1 Jan 2027."""
import core

CUR = ("YER", "SAR", "USD")


def _u(u):
    return {"YER": "ر.ي", "SAR": "سعودي", "USD": "دولار", "g21": "جم", "g24": "جم 24"}.get(u, u)


def _t(rows, i):
    return round(sum(float(r[i] or 0) for r in rows), 2)


def _q(v, u):
    return "%s %s" % ("{:,.2f}".format(v) if u[0] == "g" or v % 1 else "{:,.0f}".format(v), _u(u))


def _bal(q):
    """What stands between us and somebody, in words: on him, or his."""
    q = {u: v for u, v in q.items() if abs(v) > (.004 if u[0] == "g" else .4)}
    return " · ".join(("عليه " if v > 0 else "له ") + _q(abs(v), u) for u, v in q.items()) or "لا يوجد رصيد"


_COL = dict(num={1: 2, 2: 0, 3: 2, 4: 2}, w=[46, 20, 24, 18, 16])
_V = lambda x, m=1: [m * x[c] if x.get(c) else None for c in ("g",) + CUR]


def summary_doc(d, x):
    z = x["sum"]
    rows = [["الموجود في المحل"] + _V(z["have"]), ["+ لنا لدى الغير"] + _V(z["ours"]), ["− علينا"] + _V(z["owe"], -1), ["− أمانات لا تخص المحل"] + _V(z["kept"], -1)]
    return dict(d, title="خلاصة الخزنة", info=[("التاريخ", core.now()[:16])], head=["البيان", "ذهب (جم 21)", "ر.ي", "سعودي", "دولار"], rows=rows, total=["= ممتلكات المحل"] + [z["net"][c] for c in ("g",) + CUR],
                sum=[("القيمة بسعر اليوم", "{:,.0f} ر.ي".format(x["val"]))], **_COL)


def sides_doc(d, x):
    rows = []
    for k, t, m in (("ours", "لنا", 1), ("owe", "علينا", -1), ("kept", "أمانة", 1)):
        for g in x[k]:
            rows += [["%s · %s: %s%s" % (t, g["say"], r["name"], " (%s)" % r["sub"] if r.get("sub") else "")] + _V(r, m) for r in g["rows"]]
    return dict(d, title="لنا وعلينا", info=[("التاريخ", core.now()[:16])], head=["البيان", "ذهب (جم 21)", "ر.ي", "سعودي", "دولار"], rows=rows, total=None, **_COL)


def closing_pdf(s):
    """After the day is closed: the summary of the safe and the two sides in one file, for the owner's Telegram."""
    import holdings
    import io
    import sheet
    day = core.now()[:10]
    d = {"sub": "تاريخ الطباعة " + day, "info": [], "total": None, "name": "إقفال اليوم " + day}
    x = holdings.summary(s)
    ps = sheet.pages(summary_doc(d, x)) + sheet.pages(sides_doc(d, holdings.sides(s)))
    b = io.BytesIO()
    ps[0].save(b, "PDF", resolution=float(sheet.DPI), save_all=True, append_images=ps[1:])
    return b.getvalue()


def doc(s, uid, kind, o):
    """The paper, always with a file's name (2 Jan 2027: a report without one couldn't be saved as PDF or Excel)."""
    r = _doc(s, uid, kind, o)
    if not r.get("name"):
        day = core.now()[:10]
        a, b = str(o.get("a") or day)[:10], str(o.get("b") or o.get("a") or day)[:10]
        r["name"] = "%s %s" % (r["title"], a if a == b else a + " - " + b)
    return r


def file(s, uid, kind, o, ext):
    import sheet
    d = doc(s, uid, kind, o)
    return d["name"] + "." + ext, sheet.xlsx(d) if ext == "xlsx" else sheet.pdf(d)


def _doc(s, uid, kind, o):
    import book
    day = core.now()[:10]
    a, b = str(o.get("a") or day)[:10], str(o.get("b") or o.get("a") or day)[:10]
    k = kind[3:]
    d = {"sub": "تاريخ الطباعة " + day, "info": [("الفترة", a if a == b else a + " إلى " + b)], "total": None}
    L = lambda m, x=None: book.look(s, uid, m, dict(x or {}, a=a, b=b))
    if k == "types":
        x = L("types")
        rows = []
        for who, t in [("الكل", x["all"])] + [(y["name"], y) for y in x["by"]]:
            for side, n in (("sale", "بيع"), ("purchase", "شراء")):
                rows += [[who, n, r["k"], r["n"], r["g"], r["v"], r["avg"] or None] for r in t[side] if r["n"]]
        return dict(d, title="البيع والشراء بالنوع", head=["الموظف", "الحركة", "النوع", "القطع", "الوزن (جم)", "القيمة (ر.ي)", "متوسط الجرام"], w=[20, 10, 16, 9, 14, 20, 16], num={3: 0, 4: 2, 5: 0, 6: 0}, rows=rows)
    if k == "outs":
        x = L("outs")
        rows = [[r["ts"][:16], r["no"], " · ".join(y for y in (r["say"], r["to"], r["note"]) if y) + (" (انرجعت)" if r["undone"] else ""), p["srcn"], p["amt"], _u(p["cur"]), r["who"]] for r in x["rows"] for p in r["pays"]]
        return dict(d, title="دفتر الخارج", head=["الوقت", "السند", "على إيش", "من وين", "المبلغ", "العملة", "كتبها"], w=[16, 13, 32, 16, 16, 10, 15], num={4: 2 if any(r[4] % 1 for r in rows) else 0}, rows=rows,
                    sum=[(_u(c), "{:,.0f}".format(x["tot"][c])) for c in CUR if x["tot"][c]])
    if k == "closes":
        R, rows = L("closes"), []
        for r in R:
            for i, c in enumerate([c for c in CUR if c == "YER" or r["exp"][c] or r["got"][c]]):
                rows.append(([r["ts"][11:16] if a == b else r["ts"][:16], r["name"], r["sale"]["n"], r["sale"]["v"]] if not i else ["", "", None, None]) + [_u(c), r["cash"].get(c) or 0, r["exp"][c], r["got"][c], r["diff"].get(c) or 0, r["by"] if not i else "", r["why"] if not i else ""])
        return dict(d, title="دفتر الإغلاق", info=d["info"] + [("الأدراج", str(len(R)))], head=["وقت الاستلام", "الدرج", "القطع", "المبيعات (ر.ي)", "العملة", "بدأ بـ", "المفروض", "المعدود", "الفرق", "استلمه", "السبب"],
                    w=[15, 13, 8, 16, 10, 13, 15, 15, 12, 13, 18], num={2: 0, 3: 0, 5: 0, 6: 0, 7: 0, 8: 0}, rows=rows)
    if k == "shorts":
        rows = [[r["ts"][:16], r["where"], _u(r["u"]), r["exp"], r["got"], r["diff"], r["why"], r["who"], r["by"]] for r in L("shorts")]
        return dict(d, title="الفروقات", head=["الوقت", "المكان", "الوحدة", "المفروض", "الموجود", "الفرق", "السبب", "المسؤول", "كتبها"], w=[15, 14, 9, 15, 15, 13, 24, 14, 14], num={3: 2, 4: 2, 5: 2}, rows=rows)
    if k == "moves":
        rows = [[r["ts"][:16], r["say"], r["no"], r["what"] + (" (انرجعت)" if r["undone"] else ""), r["who"]] for r in L("moves")]
        return dict(d, title="كل الحركات", head=["الوقت", "الحركة", "الرقم", "التفاصيل", "الموظف"], w=[15, 16, 14, 52, 15], num={}, rows=rows)
    if k == "plg":
        rows = [[r["ts"][:10], r["name"], r["phone"], r["no"], r["what"], r["g"], r["left"], r["due"], "تأخر" if r["late"] else r["stn"], r["out"]["ts"][:10] if r["out"] else ""] for r in L("pledges")]
        return dict(d, title="الرهونات", info=[("العدد", str(len(rows)))], head=["التاريخ", "العميل", "الجوال", "الفاتورة", "الرهن", "الوزن", "باقي الدين", "الموعد", "الحالة", "تسلّم"], w=[12, 18, 14, 13, 20, 9, 15, 12, 18, 12], num={5: 2, 6: 0}, rows=rows)
    if k == "ext":
        sid = str(o.get("id") or "")
        sh = book.parties(s, "ext").get(sid) or {"name": "", "phone": ""}
        R = book.ext_items(s, sid)
        rows = [[r["day"], "أخذنا منه" if r["dir"] == "in" else "أخذ منا", (r["name"] + " " + (r.get("code") or "")).strip(), r["g"], r["mk"], r["left"]["g"] or None, r["left"]["m"] or None, r["left"]["st"]] for r in R][::-1]
        w, h = [r for r in R if r["dir"] == "in"], [r for r in R if r["dir"] == "out"]
        q = lambda z: "%.2f جم + %s ر.ي" % (sum(r["left"]["g"] for r in z), "{:,.0f}".format(sum(r["left"]["m"] for r in z)))
        return dict(d, title="كشف محل خارجي", name="كشف %s %s" % (sh["name"], day), info=[("المحل", sh["name"]), ("الجوال", sh["phone"] or "—")], head=["التاريخ", "الحركة", "الشي", "الوزن", "المصنعية", "باقي وزن", "باقي مصنعية", "الحالة"],
                    w=[12, 13, 28, 11, 14, 12, 15, 19], num={3: 2, 4: 0, 5: 2, 6: 0}, rows=rows, sum=[("له عندنا", q(w)), ("لنا عنده", q(h))])
    if k == "sup":
        x = book.look(s, uid, "sup", {"id": o.get("id")})
        rows = [[r["ts"][:10], r["say"] + (" (انرجعت)" if r["undone"] else ""), r["what"], r["ch"]["v"] or None, r["ch"]["g"] or None, r["ch"]["m"] or None, r["run"]["v"], r["run"]["g"], r["run"]["m"]] for r in x["rows"]][::-1]
        z = x["bal"]
        return dict(d, title="كشف حساب مورد", name="كشف %s %s" % (x["name"], day), info=[("المورد", x["name"]), ("الجوال", x["phone"] or "—")],
                    head=["التاريخ", "الحركة", "التفاصيل", "قيمة", "وزن", "مصنعية", "باقي القيمة", "باقي الوزن", "باقي المصنعية"], w=[11, 15, 27, 14, 9, 12, 15, 11, 14], num={3: 0, 4: 2, 5: 0, 6: 0, 7: 2, 8: 0}, rows=rows,
                    sum=[("قيمة الذهب", "{:,.0f} ر.ي".format(z["v"])), ("وزن ذهب", "%.2f جم" % z["g"]), ("المصنعية", "{:,.0f} ر.ي".format(z["m"]))])
    if k == "cust":
        x = book.customer(s, o.get("id"))
        rows, owe, mine = [], 0.0, 0.0
        for r in s.q("SELECT id, ts, kind, ref, d FROM bk WHERE party=? AND kind IN ('sale','deb0','debt_pay','cust_in','cust_out','deb_back','void','rev') ORDER BY ts, rowid", (x["phone"],)):
            dd, a, c, o_ = __import__("json").loads(r["d"]), 0.0, 0.0, []
            for ac, u, v in book.lines(s, r["id"]):
                if ac.startswith("deb:"):
                    a += v
                elif ac == "cust:" + x["phone"]:
                    c += v if u == "YER" else 0
                    o_ += [] if u == "YER" else ["رصيد %+.2f %s" % (v, _u(u))]
            if not a and not c and not o_:
                continue
            owe, mine = owe + a, mine + c
            due = " · موعده " + dd["due"] if dd.get("due") else ""
            rows.append([(dd.get("at") or r["ts"])[:10], book.name_of(r["kind"], dd) + (" " + r["ref"] if r["ref"] and r["kind"] != "sale" else "") + due + "".join(" · " + z for z in o_), dd.get("vno") or dd.get("no") or "", a if a > 0 else None, -a if a < 0 else None, owe, mine])
        return dict(d, title="كشف حساب عميل", name="كشف %s %s" % (x["name"] or x["phone"], day), info=[("العميل", x["name"] or "—"), ("الجوال", x["phone"])], head=["التاريخ", "البيان", "السند", "عليه", "سدد", "الباقي عليه", "رصيده عندنا"],
                    w=[12, 36, 15, 16, 16, 17, 16], num={3: 0, 4: 0, 5: 0, 6: 0}, rows=rows, total=["", "المجموع", "", _t(rows, 3), _t(rows, 4), owe, mine],
                    sum=[("الباقي عليه", "{:,.0f} ر.ي".format(x["owed"]))] + [("رصيده عندنا " + _u(c), "{:,.2f}".format(v)) for c, v in x["bal"].items()] + ([("رصيده ذهب", book.gr(x["gold"]))] if x["gold"] > .004 else []))
    import holdings
    if k in holdings.REPS:
        x = L(k)
        return dict(d, **{z: x[z] for z in ("title", "head", "w", "num", "rows", "total")})
    if k == "ledger":
        x = L("ledger", {"side": o.get("side"), "who": o.get("who")})
        z = lambda q: " ".join("%+.2f %s" % (v, _u(u)) if u[0] == "g" else "%s %s" % ("{:+,.0f}".format(v), _u(u)) for u, v in q.items())
        rows = [[r["ts"][:16], r["say"] + (" (انرجعت)" if r["undone"] else ""), r["name"], r["what"], z(r["our"]), z(r["mon"]), r["who"]] for r in x["rows"]]
        return dict(d, title="كشف الحركات", head=["الوقت", "الحركة", "الاسم", "التفاصيل", "لنا / علينا", "الفلوس", "الموظف"], w=[15, 15, 18, 36, 19, 19, 14], num={}, rows=rows)
    if k in ("worth", "summary"):
        return summary_doc(d, book.look(s, uid, "summary", {}))
    if k == "sides":
        return sides_doc(d, book.look(s, uid, "sides", {}))
    if k == "acct":
        x = book.look(s, uid, "acct", {"t": o.get("t"), "id": o.get("id")})
        R = [r for r in x["rows"] if not o.get("a") or a <= r["ts"][:10] <= b]
        side = lambda q, n: " + ".join(_q(abs(v), u) for u, v in q.items() if v * n > 0)
        rows = [[r["ts"][:10], r["say"] + (" (مصحَّحة)" if r["undone"] else ""), r["no"], r["what"], side(r["ch"], 1), side(r["ch"], -1), _bal(r["run"])] for r in R]
        return dict(d, title="كشف حساب", name="كشف حساب %s %s" % (x["name"], day), info=[("الاسم", x["name"]), ("الجوال", x["phone"] or "—")] + (d["info"] if o.get("a") else []),
                    head=["التاريخ", "البيان", "السند", "التفاصيل", "عليه", "له", "الرصيد"], w=[13, 17, 13, 36, 18, 18, 24], num={}, rows=rows, sum=[("الرصيد", _bal(x["bal"]))])
    raise core.GoldError("نوع التقرير غير معروف")
