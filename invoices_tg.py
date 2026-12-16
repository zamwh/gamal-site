"""«🧾 الفواتير» in the staff's Telegram (Dec 2026): find a sale invoice by its number, or by date — the month, then the day,
with buttons — see it on the approved A5 design, get it as PDF, and share it on WhatsApp (the customer's chat opens with the
invoice link). Numbers are the ones on the customer's paper (the shop program's), the server's own numbers work too."""
import os
import re
import tempfile
import urllib.parse

import core
import invoice_link

MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
OPTIONS = [("🔎 بحث برقم الفاتورة", "v:num"), ("📅 بحث بالتاريخ", "v:cal"), ("🧾 آخر الفواتير", "v:last")]
INTRO = "🧾 الفواتير: ابحث برقم الفاتورة أو بالتاريخ، وتطلع لك الفاتورة بنفس شكلها المطبوع، مع PDF وزر مشاركة واتساب."


def _n(x):
    return "{:,.0f}".format(float(x or 0))


def kb_main():
    return {"inline_keyboard": [[{"text": t, "callback_data": cb}] for t, cb in OPTIONS]}


def _back(cb, text="↩️ رجوع"):
    return [{"text": text, "callback_data": cb}]


def months(store):
    rows = store.q("""SELECT substr(created_at,1,7) m, COUNT(*) n FROM invoices WHERE kind='sale'
                      GROUP BY m ORDER BY m DESC LIMIT 12""")
    if not rows:
        return "ما فيه فواتير بيع بعد.", {"inline_keyboard": [_back("v:menu")]}
    btn = [{"text": "%s %s (%d)" % (MONTHS[int(r["m"][5:7]) - 1], r["m"][:4], r["n"]), "callback_data": "v:m:" + r["m"]} for r in rows]
    kb = [btn[i:i + 2] for i in range(0, len(btn), 2)] + [_back("v:menu")]
    return "📅 اختر الشهر:", {"inline_keyboard": kb}


def days(store, ym):
    if not re.fullmatch(r"\d{4}-\d{2}", ym or ""):
        return months(store)
    rows = store.q("""SELECT substr(created_at,9,2) d, COUNT(*) n FROM invoices WHERE kind='sale' AND substr(created_at,1,7)=?
                      GROUP BY d ORDER BY d""", (ym,))
    if not rows:
        return "ما فيه فواتير في هذا الشهر.", {"inline_keyboard": [_back("v:cal")]}
    btn = [{"text": "%d (%d)" % (int(r["d"]), r["n"]), "callback_data": "v:d:%s-%s" % (ym, r["d"])} for r in rows]
    kb = [btn[i:i + 4] for i in range(0, len(btn), 4)] + [_back("v:cal", "↩️ الأشهر")]
    return "📅 %s %s — اختر اليوم (بين القوسين عدد الفواتير):" % (MONTHS[int(ym[5:7]) - 1], ym[:4]), {"inline_keyboard": kb}


def _rows_kb(store, rows, back):
    btn = []
    for r in rows:
        no = invoice_link.shop_number(store, r["number"])
        st = " ❌" if r["status"] == "void" else ""
        who = (" · " + r["customer_name"][:14]) if r["customer_name"] else ""
        btn.append([{"text": "%s · %s%s%s" % (no, _n(r["total"]), who, st), "callback_data": "v:i:" + r["number"]}])
    return {"inline_keyboard": btn + [back]}


def day_list(store, day):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or ""):
        return months(store)
    rows = store.q("""SELECT number, total, status, customer_name, created_at FROM invoices WHERE kind='sale' AND substr(created_at,1,10)=?
                      ORDER BY created_at DESC, rowid DESC LIMIT 40""", (day,))
    if not rows:
        return "ما فيه فواتير في هذا اليوم.", {"inline_keyboard": [_back("v:m:" + day[:7])]}
    total = sum(float(r["total"] or 0) for r in rows if r["status"] != "void")
    return ("🧾 فواتير %s: %d، الإجمالي %s ريال. اضغط على الفاتورة:" % (day, len(rows), _n(total)),
            _rows_kb(store, rows, _back("v:m:" + day[:7], "↩️ أيام الشهر")))


def last(store):
    rows = store.q("""SELECT number, total, status, customer_name, created_at FROM invoices WHERE kind='sale'
                      ORDER BY created_at DESC, rowid DESC LIMIT 10""")
    if not rows:
        return "ما فيه فواتير بيع بعد.", {"inline_keyboard": [_back("v:menu")]}
    return "🧾 آخر الفواتير، اضغط على الفاتورة:", _rows_kb(store, rows, _back("v:menu"))


def search(store, text):
    """A typed number (or part of it): the shop's number or the server's. One match opens it; several are listed."""
    q = re.sub(r"[^A-Za-z0-9-]", "", str(text or "")).upper()[:30]
    if not q:
        return None, "اكتب رقم الفاتورة مثل DS000012.", None
    inv = invoice_link.find(store, q)
    if inv and inv.get("kind") == "sale":
        return inv.get("server_number") or inv["number"], None, None
    like = "%" + q + "%"
    rows = store.q("""SELECT DISTINCT i.number, i.total, i.status, i.customer_name, i.created_at FROM invoices i
                      LEFT JOIN pos_refs r ON r.invoice=i.number
                      WHERE i.kind='sale' AND (i.number LIKE ? OR r.ref LIKE ?) ORDER BY i.created_at DESC LIMIT 15""", (like, like)) \
        if _has_refs(store) else store.q("""SELECT number, total, status, customer_name, created_at FROM invoices
                                             WHERE kind='sale' AND number LIKE ? ORDER BY created_at DESC LIMIT 15""", (like,))
    if not rows:
        return None, "ما لقيت فاتورة بالرقم %s." % q, {"inline_keyboard": [[{"text": "🔎 بحث برقم ثاني", "callback_data": "v:num"}], _back("v:menu")]}
    if len(rows) == 1:
        return rows[0]["number"], None, None
    return None, "لقيت %d فواتير فيها «%s»:" % (len(rows), q), _rows_kb(store, rows, _back("v:menu"))


def _has_refs(store):
    return bool(store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pos_refs'"))


LINE = "━━━━━━━━━━━━━━"


def wa_text(inv, link=""):
    """The message the customer gets with his invoice (Dec 2026, laid out for WhatsApp: bold with *…*, a few fine emoji)."""
    name = " ".join(str(inv.get("customer_name") or "").split())
    out = ["✨ *مجوهرات جمال المشرقي* ✨", LINE, "",
           ("أهلاً وسهلاً *%s* 🌹" % name) if name else "أهلاً وسهلاً بك 🌹", "",
           "شكراً لزيارتكم، ونتمنى لكم *ملبوس العافية* 💍", "",
           "🧾 *فاتورتك رقم:* %s" % inv["number"]]
    if link:
        out += ["📄 لعرض الفاتورة وتحميلها:", link]
    out += ["", LINE,
            "💎 تابع أحدث التصاميم والعروض أول بأول:", "%s/c" % core.SITE_DEFAULT, "",
            "🤍 نتشرف بزيارتكم مرة ثانية"]
    return "\n".join(out)


def wa_url(inv, link=""):
    """WhatsApp's own «send» address: unlike wa.me, it keeps the emoji intact on iPhone."""
    ph = re.sub(r"\D", "", str(inv.get("customer_phone") or ""))
    if ph.startswith("00"):
        ph = ph[2:]
    elif ph.startswith("0"):
        ph = "967" + ph[1:]
    elif len(ph) == 9:
        ph = "967" + ph
    q = ("phone=%s&" % ph if ph else "") + "text=" + urllib.parse.quote(wa_text(inv, link), safe="")
    return "https://api.whatsapp.com/send?" + q


def staff_page(store, server_number):
    """The staff's «📤 واتساب العميل» page (inside Telegram): copies the invoice picture and opens the customer's chat."""
    secret = str(store.setting("secret", "") or "")
    return "%s/w/%s/%s" % (core.SITE_DEFAULT, server_number, invoice_link.sig(secret, "w:" + server_number))


def card(store, server_number):
    """(invoice with the paper's number, text, buttons) for one invoice: no picture in the chat, one button that opens the
    customer's WhatsApp with the thank-you message and the link to his invoice."""
    inv = dict(store.invoice(server_number))
    no = invoice_link.shop_number(store, server_number)
    inv["number"] = no
    cap = ["🧾 فاتورة %s%s" % (no, " (ملغاة)" if inv.get("status") == "void" else ""),
           "العميل: %s" % (inv.get("customer_name") or "—") + (" · %s" % inv["customer_phone"] if inv.get("customer_phone") else " · (ما فيه جوال: تختار المحادثة بنفسك)"),
           "القطع: %d · الإجمالي: %s ريال" % (len(inv.get("items") or []), _n(inv.get("total"))),
           "التاريخ: %s" % str(inv.get("created_at") or "")[:16],
           "", "📤 اضغط «واتساب العميل»: تنفتح محادثة العميل والرسالة ورابط فاتورته جاهزين — اضغط إرسال."]
    # Dec 2026: the customer gets a link to his invoice (PDF on the shop's site, kept 60 days): one tap opens his
    # WhatsApp with the message and the link ready — nothing to copy or paste
    buttons = [{"text": "📤 واتساب العميل", "url": wa_url(inv, invoice_link.customer_url(store, server_number, no))}]
    day = str(inv.get("created_at") or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        buttons.append({"text": "↩️ فواتير %s" % day, "callback_data": "v:d:" + day})
    return inv, "\n".join(cap), buttons


def picture_file(inv, store=None):
    import invoice_link
    raw = invoice_link.stored_pic(store, inv.get("server_number") or inv.get("number")) if store is not None else None
    if not raw:
        import invoice_render
        raw = invoice_render.png(inv, "customer", 1700)
    fd, p = tempfile.mkstemp(suffix=".png", prefix="inv_")
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    return p


def pdf_file(inv):
    import invoice_render
    d = tempfile.mkdtemp(prefix="inv_")
    p = os.path.join(d, "فاتورة-%s.pdf" % inv["number"])
    with open(p, "wb") as f:
        f.write(invoice_render.pdf(inv))
    return p
