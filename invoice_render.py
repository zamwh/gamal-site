"""The sale invoice on the shop's approved A5 design (Dec 2026): «الفاتورة المعتمدة».

The design itself (gold frame, logo, table, QR to the «تواصل معنا» page) is two pictures in assets/ — the customer's copy and the
shop's copy — drawn from the approved PDF at 300 dots per inch. Here the sale is written onto them: date, time, number, the
customer, up to 8 lines (type and code, weight in grams and «ملي», count, total), the total, the amount in words, the currency.
More than 8 pieces continue on another page, and so does their count (9 to 16, 17 to 24…). The same pictures are printed (a sale:
the customer's copy alone; the shop's copy only when asked for from the invoices screen, 29 Dec 2026),
sent on Telegram, and shown behind the invoice link a customer opens on WhatsApp — the same look everywhere.

All positions are in the PDF's points (1/72 inch) of one copy, the copy sitting 6.37 points from the top of the A5 page."""
import io
import os

from PIL import Image, ImageChops, ImageDraw

import label_print

BASE = os.path.dirname(os.path.abspath(__file__))
BG = {"customer": os.path.join(BASE, "assets", "invoice_a5_customer.png"), "shop": os.path.join(BASE, "assets", "invoice_a5_shop.png")}
PAGE_MM = (210.0, 148.5)                 # A5 on its side
TOP = 6.37                               # where the copy starts on the page (points)
ROWS = [167.2, 183.5, 199.8, 216.1, 232.4, 248.7, 265.0, 281.3, 297.6]      # the 8 lines of the table
COL = {"n": (549.8, 582.9), "total": (459.6, 549.8), "milli": (425.1, 459.6), "gram": (390.6, 425.1), "count": (359.8, 390.6),
       "karat": (324.4, 359.8), "item": (66.6, 324.4), "kasr": (12.4, 66.6)}
INK = (24, 20, 14)
AR, LAT = "label-plex-ar-700.ttf", "label-plex-lat-700.ttf"
DIGITS = "label-digits-700.ttf"           # the letter the design's own 1…8 are printed in
PER_PAGE = 8
SIGN_DOWN, THANKS_DOWN = 58, 98           # how far the signature box and the thanks come down (the design's own pixels)
LABELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "labels")
STAMP = os.path.join(BASE, "assets", "stamp_ring.png")
STAMP_INK = (24, 48, 138)                # stamp-pad blue


def _money(v):
    v = float(v or 0)
    return ("{:,.0f}".format(v) if abs(v - round(v)) < 1e-9 else "{:,.2f}".format(v))


def _weight_parts(w):
    """12.35 g -> ('12', '350'): grams, and the rest in thousandths of a gram (ملي)."""
    w = round(float(w or 0) + 1e-9, 3)
    g = int(w)
    m = int(round((w - g) * 1000))
    if m == 1000:
        g, m = g + 1, 0
    return str(g), ("%03d" % m if m else "000")


def stamp_image(date, size, paper=True):
    """The shop's round stamp as real ink, `size` dots across, with the day under the name; turned a little like a hand does."""
    ring = Image.open(STAMP).getchannel("A")
    n = ring.width
    if paper:                                        # the same stamp, but a printed paper is not «an electronic invoice»: «معتمد»
        ring = ring.copy()
        ring.paste(0, (int(n * .27), int(n * .655), int(n * .73), int(n * .728)))
        w = label_print._line("معتمد", "label-messiri-700.ttf", LAT, int(n * .062))
        ring.paste(255, (int(n / 2 - w.width / 2), int(n * .69 - w.height / 2)), w.convert("L").point(lambda v: 255 - v))
    if date:
        y, m, dd = (date.split("-") + ["", "", ""])[:3]
        txt = "%s / %s / %s" % (y, m, dd) if dd else date
        f = label_print._font(LAT, int(n * .072))            # day / month / year, left to right like the paper
        ln = Image.new("L", (int(f.getlength(txt)) + 8, int(n * .15)), 255)
        ImageDraw.Draw(ln).text((4, 4), txt, font=f, fill=0)
        ln = ln.crop(Image.eval(ln, lambda v: 255 - v).getbbox())
        if ln.width > n * .36:
            ln = ln.resize((int(n * .36), max(1, int(ln.height * n * .36 / ln.width))), Image.LANCZOS)
        ring = ring.copy()
        ring.paste(255, (int(n / 2 - ln.width / 2), int(n * .585 - ln.height / 2)), ln.point(lambda v: 255 - v))
    ring = ring.resize((size, size), Image.LANCZOS)
    # real ink: the pressure is uneven across the stamp (soft patches) and the pad leaves tiny dry specks
    press = Image.effect_noise((10, 10), 50).resize((size, size), Image.BICUBIC).point(lambda v: 200 + int(v * 55 / 255))
    grain = Image.effect_noise((size, size), 100).point(lambda v: 255 if v > 18 else 110)
    alpha = Image.composite(ring, Image.eval(ring, lambda v: int(v * .35)), grain)
    alpha = ImageChops.multiply(alpha, press)
    lay = Image.new("RGBA", (size, size), STAMP_INK + (0,))
    lay.putalpha(alpha)
    lay = lay.rotate(-8, expand=True, resample=Image.BICUBIC)
    return lay


class _Page:
    def __init__(self, which, dpi):
        self.k = dpi / 72.0
        self.img = Image.open(BG[which]).convert("RGB")
        if abs(dpi - 300) > .5:
            w, h = int(round(PAGE_MM[0] / 25.4 * dpi)), int(round(PAGE_MM[1] / 25.4 * dpi))
            self.img = self.img.resize((w, h), Image.LANCZOS)
        self.d = ImageDraw.Draw(self.img)

    def px(self, x, y):
        return x * self.k, (y + TOP) * self.k

    def text(self, s, x0, x1, y0, y1, size_pt, align="center", fill=INK, ar=AR, shrink=True):
        """Write `s` inside the box (points), right-to-left, shrinking a long text to fit."""
        s = str(s or "").strip()
        if not s:
            return
        box_w = (x1 - x0) * self.k
        px = max(6, int(round(size_pt * self.k)))
        for _ in range(12):
            ln = label_print._line(s, ar, LAT, px)
            if ln.width <= box_w - 4 or not shrink or px <= 8:
                break
            px = int(px * .9)
        ln = ln.crop((0, 0, min(ln.width, int(box_w)), ln.height))
        X0, Y0 = self.px(x0, y0)
        X1, Y1 = self.px(x1, y1)
        y = int(round(Y0 + ((Y1 - Y0) - ln.height) / 2))
        if align == "right":
            x = int(round(X1 - ln.width - 2))
        elif align == "left":
            x = int(round(X0 + 2))
        else:
            x = int(round(X0 + ((X1 - X0) - ln.width) / 2))
        mask = ln.point(lambda v: 255 - v)
        self.img.paste(Image.new("RGB", ln.size, fill), (x, y), mask)
        return (x / self.k, (x + ln.width) / self.k)          # where it landed (points), e.g. to centre something under it

    def count_from(self, first, rows):
        """The design has 1, 2, 3… printed beside its lines: on the second page and after, the count goes on from the page before."""
        if first <= 1:
            return
        font = label_print._font(DIGITS, int(round(9 * self.k)))
        for r in range(rows):
            X0, Y0 = self.px(COL["n"][0] + 1.2, ROWS[r] + 1.2)
            X1, Y1 = self.px(COL["n"][1] - 2.0, ROWS[r + 1] - 1.2)
            self.d.rectangle([X0, Y0, X1, Y1], fill=(255, 255, 255))
            s = str(first + r)
            b = self.d.textbbox((0, 0), s, font=font)
            self.d.text(((X0 + X1) / 2 - (b[0] + b[2]) / 2, (Y0 + Y1) / 2 - (b[1] + b[3]) / 2), s, font=font, fill=(140, 98, 19))

    def tick(self, x0, y0, x1, y1):
        X0, Y0 = self.px(x0, y0)
        X1, Y1 = self.px(x1, y1)
        w = max(2, int(self.k * .9))
        self.d.line([(X0 + (X1 - X0) * .18, Y0 + (Y1 - Y0) * .52), (X0 + (X1 - X0) * .42, Y0 + (Y1 - Y0) * .8),
                     (X0 + (X1 - X0) * .88, Y0 + (Y1 - Y0) * .16)], fill=INK, width=w, joint="curve")

    def barcode(self, code, x1, y0, y1, centre=False):
        """Code 128 of `code`, right edge at x1 (points) — or centred on x1 — whole dots per bar so it stays sharp on paper."""
        if not code:
            return
        try:
            from barcode.codex import Code128
            mods = Code128(code).build()[0]
        except Exception:
            return                                   # no barcode library: the number is still printed above
        m = max(2, int(round(self.k * (.97 if len(code) <= 9 else .74))))   # one bar ≈ 0.34 mm (0.25 mm for the longer secret code)
        X1, Y0 = self.px(x1, y0)
        _, Y1 = self.px(x1, y1)
        x = int(round(X1)) - (m * len(mods)) // (2 if centre else 1)
        for i, b in enumerate(mods):
            if b == "1":
                self.d.rectangle([x + i * m, int(Y0), x + (i + 1) * m - 1, int(Y1)], fill=(0, 0, 0))

    def put(self, s, x0, y0, x1, y1, px, fill=INK, align="center"):
        if not str(s or "").strip():
            return
        s = str(s).translate({40: 41, 41: 40}) if any("\u0600" <= c <= "\u06ff" for c in str(s)) else s      # brackets in a right-to-left line
        ln = label_print._line(s, AR, LAT, int(px * (self.img.width / 1240.0)))
        x = int(x1 * (self.img.width / 1240.0) - ln.width) if align == "right" else int(x0 * (self.img.width / 1240.0) + ((x1 - x0) * (self.img.width / 1240.0) - ln.width) / 2)
        y = int(y0 * (self.img.width / 1240.0) + ((y1 - y0) * (self.img.width / 1240.0) - ln.height) / 2)
        self.img.paste(Image.new("RGB", ln.size, fill), (x, y), ln.point(lambda v: 255 - v))

    def word(self, key, x1, base, scale=1.0, dry=False, fill=(140, 98, 19)):
        """One of the design's gold words (assets/labels), its right edge at x1, standing on the line `base`. Returns its width."""
        S = self.img.width / 1240.0
        im = Image.open(os.path.join(LABELS, key + ".png"))
        k = .2125 * scale * S                           # 120-dot letters to the size of «مباع للأخ:» on the design
        if not dry:
            m = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
            self.img.paste(Image.new("RGB", m.size, fill), (int(x1 * S - m.width), int(base * S - 135 * k)), m)
        return im.width * k / S

    def heading(self, key):
        """The paper's name in the middle, in the lettering of «فاتورة بيع نقداً»."""
        k = 1.08
        self.word(key, 620 + self.word(key, 0, 0, k, True) / 2, 232, k, fill=(26, 26, 26))

    def party(self, name, phone="", id_no="", who=None):
        """The line of the name (Dec 2026): the name has the whole line; «المحترم/ة» always in the same place, whatever its length;
        «الجوال:» and his number (and «الهوية:») at the end of the page, under the number and its barcode."""
        S = self.img.width / 1240.0
        self.d.rectangle([18 * S, 264 * S, 107 * S, 298 * S], fill=(255, 255, 255))        # the design's own «المحترم», far on the left
        x1 = 1096.0
        if who:                                          # «مباع للأخ/ت:», «استلمنا من:»… in the place of the design's own «مباع للأخ:»
            self.d.rectangle([1108 * S, 262 * S, 1220 * S, 298 * S], fill=(255, 255, 255))
            if who[0] == "=":                            # a word nobody drew: in the invoice's own font
                self.put(who[1:], 1100, 264, 1217, 298, 20, (140, 98, 19), "right")
                x1 = min(x1, 1092)
            else:
                x1 = min(x1, 1217 - self.word(who, 1217, 289, .95) - 16)
        name, px, room = str(name or "").strip(), 21.0, x1 - 546
        while name and px > 11 and label_print._line(name, AR, LAT, int(px * S)).width / S > room:
            px *= .95
        self.put(name, 546, 264, x1, 298, px, INK, "right")
        self.word("mohtaram", 530, 289, .95)
        parts = [(k, str(v).strip()) for k, v in (("jawwal", phone), ("hawiya", id_no)) if str(v or "").strip()]
        k = .86
        while parts:
            f = label_print._font(LAT, max(8, int(21 * k * S)))
            wide = [(a, b, self.word(a, 0, 0, k, True), (f.getlength(b) if b.isascii() else label_print._line(b, AR, LAT, int(18 * k * S)).width) / S) for a, b in parts]
            tot = sum(w + n + 8 for _, _, w, n in wide) + 20 * (len(wide) - 1)
            if tot <= 356 or k < .5:
                break
            k *= .95
        if parts:
            x = min(392.0, 216 + tot / 2)
            for a, b, w, n in wide:
                self.word(a, x, 292, k)
                x -= w + 8
                if b.isascii():
                    self.d.text((x * S, 292 * S), b, font=f, fill=INK, anchor="rs")
                else:
                    self.put(b, x - n - 2, 272, x, 300, 18 * k, INK, "right")
                x -= n + 20

    def seal(self, date):
        """The electronic invoice: the two signature boxes give way to the shop's round stamp, dated the day of the sale."""
        k = self.k * 72 / 300.0                          # the design's own pixels (300 dpi) to this picture's
        self.d.rectangle((38 * k, 1366 * k, 878 * k, 1636 * k), fill=(255, 255, 255))
        self._press(date, 330, 470, 1522, False)

    def shop_seal(self, date):
        """On paper (Dec 2026): the shop's stamp in the place of the seller's signature; the customer still signs in his box."""
        k = self.k * 72 / 300.0
        self.d.rectangle((474 * k, 1366 * k, 884 * k, 1636 * k), fill=(255, 255, 255))
        self._press(date, 284, 680, 1506)

    def seller(self, name):
        """«البائع: فلان» over the customer's signature, whose box comes down a little for it, itself unchanged (31 Dec 2026)."""
        name = str(name or "").strip()
        if not name:
            return
        k = self.k * 72 / 300.0
        x0, y0, x1, y1 = (int(v * k) for v in (38, 1366, 474, 1636))
        box = self.img.crop((x0, y0, x1, y1))
        self.d.rectangle((x0, y0, x1, y1), fill=(255, 255, 255))
        self.img.paste(box, (x0, y0 + int(SIGN_DOWN * k)))
        self.fitted("البائع: " + name, 46, 1370, 466, 1426, 38)

    def debt(self, paid, rest, days):
        """A sale on credit: what he paid, what is left and the days he has, each in its box over the thanks, which come down for them."""
        k = self.k * 72 / 300.0
        x0, y0, x1, y1 = (int(v * k) for v in (886, 1420, 1722, 1570))
        box = self.img.crop((x0, y0, x1, y1))
        self.d.rectangle((x0, y0, x1, y1), fill=(255, 255, 255))
        self.img.paste(box, (x0, y0 + int(THANKS_DOWN * k)))
        d, line, gold = int(days or 0), (190, 146, 40), (140, 98, 19)
        cells = [("المدفوع", _money(paid)), ("الباقي", _money(rest))]
        if d > 0:
            cells.append(("مهلة السداد", "يوم واحد" if d == 1 else "يومين" if d == 2 else "%d %s" % (d, "أيام" if d <= 10 else "يوم")))
        left, right, top, head, end, gap = 896, 1704, 1374, 1420, 1494, 16
        w = (right - left - gap * (len(cells) - 1)) / float(len(cells))
        for i, (name, val) in enumerate(cells):                    # right to left
            r = right - i * (w + gap)
            o = [int(v * k) for v in (r - w, top, r, end)]
            self.d.rounded_rectangle(o, int(18 * k), fill=(251, 245, 230))
            self.d.rectangle([o[0], int(head * k), o[2], o[3] - int(20 * k)], fill=(255, 255, 255))
            self.d.rounded_rectangle([o[0], o[3] - int(40 * k), o[2], o[3]], int(18 * k), fill=(255, 255, 255))
            self.d.line([o[0], int(head * k), o[2], int(head * k)], fill=line, width=max(1, int(2 * k)))
            self.d.rounded_rectangle(o, int(18 * k), outline=line, width=max(2, int(4 * k)))
            self.fitted(name, r - w + 12, top + 3, r - 12, head, 30, gold)
            self.fitted(val, r - w + 14, head + 2, r - 14, end - 3, 44)

    def fitted(self, s, x0, y0, x1, y1, px, fill=INK):
        """One centred line in a box given in the design's own pixels (300 dpi), smaller when it is long."""
        f = 1240.0 / 2480
        while px > 16 and label_print._line(s, AR, LAT, int(px * f * self.img.width / 1240.0)).width > (x1 - x0) * self.img.width / 2480.0:
            px *= .95
        self.put(s, x0 * f, y0 * f, x1 * f, y1 * f, px * f, fill)

    def _press(self, date, size, cx, cy, paper=True):
        k = self.k * 72 / 300.0
        lay = stamp_image(date, int(size * k), paper)
        self.img.paste(lay, (int(cx * k - lay.width / 2), int(cy * k - lay.height / 2)), lay)

    def stamp(self, s, color):
        """A big slanted word across the copy (ملغاة / تجريبية)."""
        px = int(46 * self.k)
        ln = label_print._line(s, AR, LAT, px)
        mask = ln.point(lambda v: int((255 - v) * .55))
        lay = Image.new("RGBA", ln.size, color + (0,))
        lay.putalpha(mask)
        lay = lay.rotate(18, expand=True, resample=Image.BICUBIC)
        cx, cy = self.px(297.6, 230)
        self.img.paste(lay, (int(cx - lay.width / 2), int(cy - lay.height / 2)), lay)


def render(inv, dpi=300, copies=("customer", "shop"), e=False):
    """[pictures]: for each page of up to 8 pieces, one picture per copy (customer first, then shop).
    e=True is the electronic invoice (WhatsApp, link, share): no signature boxes, the shop's stamp with the sale's date instead."""
    items = list(inv.get("items") or [])
    for t in inv.get("trade_ins") or []:      # scrap the customer brought, taken off the bill: its weight in the «كسر» column, «خصم» on its value
        items.append({"description": ("ذهب من رصيد العميل عيار %s × %s للجرام" if t.get("note") == "من رصيده" else "كسر استلمناه من العميل عيار %s × %s للجرام") % (t.get("karat", 21), _money(t.get("gram_price"))),
                      "weight": t.get("weight"), "karat": t.get("karat", 21), "line_total": -abs(float(t.get("line_total") or 0)), "code": "", "_trade": True})
    for x in inv.get("exchanges") or []:      # a piece brought back for this one: what it counts for, taken off (no price breakdown)
        items.append({"description": "استبدال قطعة %s%s · %s جم" % (x.get("code"), (" من فاتورة " + x["old_number"]) if x.get("old_number") else "",
                                                       ("%.3f" % float(x.get("weight") or 0)).rstrip("0").rstrip(".")),
                      "weight": x.get("weight"), "karat": x.get("karat", 21), "line_total": -abs(float(x.get("line_total") or 0)), "code": "", "_exch": True})
    chunks = [items[i:i + PER_PAGE] for i in range(0, len(items), PER_PAGE)] or [[]]
    when = str(inv.get("created_at") or "")
    date, time_ = (when[:10], when[11:16]) if len(when) >= 16 else (when[:10], "")
    if time_:
        h, mi = int(time_[:2]), time_[3:5]
        time_ = "%d:%s %s" % ((h % 12) or 12, mi, "م" if h >= 12 else "ص")
    out = []
    for ci, chunk in enumerate(chunks):
        last = ci == len(chunks) - 1
        for which in copies:
            pg = _Page(which, dpi)
            pg.count_from(ci * PER_PAGE + 1, PER_PAGE)
            pg.text(date, 468, 542.5, 89.2, 102.2, 9.5, "right")        # level with «التاريخ:» and «الساعة:» on the design
            pg.text(time_, 468, 542.5, 104.2, 117.2, 9.5, "right")
            ph = str(inv.get("customer_phone") or "").strip()
            pg.party(inv.get("customer_name"), "" if e else ph, "", "mubaa")         # his phone on the paper, not on the link
            nx = pg.text(str(inv.get("number") or "") + (" (%d/%d)" % (ci + 1, len(chunks)) if len(chunks) > 1 else ""), 40, 146, 96, 110, 10.5, "right")
            pg.barcode(str(inv.get("scan") or inv.get("number") or ""), (nx[0] + nx[1]) / 2 if nx else 120, 110.2, 123.2, centre=True)    # under the number
            for r, it in enumerate(chunk):
                y0, y1 = ROWS[r], ROWS[r + 1]
                g, m = _weight_parts(it.get("weight"))
                desc = str(it.get("description") or "").strip()
                code = str(it.get("code") or "").strip()
                pg.text(desc + ("  " + code if code else ""), COL["item"][0] + 3, COL["item"][1] - 3, y0, y1, 8.6, "right")
                lt = float(it.get("line_total") or 0)
                kt = int(it.get("karat") or 21)
                if kt != 21:                 # the design has «21» printed in every row: another karat is written over it
                    X0, Y0 = pg.px(COL["karat"][0] + 1.2, y0 + 1.2)
                    X1, Y1 = pg.px(COL["karat"][1] - 1.2, y1 - 1.2)
                    pg.d.rectangle([X0, Y0, X1, Y1], fill=(255, 255, 255))
                    pg.text(str(kt), *COL["karat"], y0, y1, 9.5)
                if it.get("_exch"):
                    pg.text("خصم " + _money(-lt), COL["total"][0] + 2, COL["total"][1] - 2, y0, y1, 9)
                    continue
                if it.get("_trade"):
                    pg.text(("%.3f" % float(it.get("weight") or 0)).rstrip("0").rstrip(".") + " جم", COL["kasr"][0] + 2, COL["kasr"][1] - 2, y0, y1, 9)
                    pg.text("خصم " + _money(-lt), COL["total"][0] + 2, COL["total"][1] - 2, y0, y1, 9)
                    continue
                pg.text(g, *COL["gram"], y0, y1, 9)
                pg.text(m, *COL["milli"], y0, y1, 9)
                pg.text("1", *COL["count"], y0, y1, 9)
                pg.text(_money(lt), COL["total"][0] + 2, COL["total"][1] - 2, y0, y1, 9)
            cur = {"SAR": "ريال سعودي", "USD": "دولار"}.get(inv.get("pay_currency") or "")
            paid = ("المبلغ المدفوع: %s %s" % (_money(inv["pay_foreign"]), cur)) if cur and inv.get("pay_foreign") else ""
            if last and paid and len(chunk) < PER_PAGE:
                y0, y1 = ROWS[len(chunk)], ROWS[len(chunk) + 1]
                X0, Y0 = pg.px(COL["karat"][0] + 1.2, y0 + 1.2)
                X1, Y1 = pg.px(COL["karat"][1] - 1.2, y1 - 1.2)
                pg.d.rectangle([X0, Y0, X1, Y1], fill=(255, 255, 255))          # not a piece: no karat on this line
                pg.text(paid, COL["item"][0] + 3, COL["item"][1] - 3, y0, y1, 8.6, "right")
                paid = ""
            if last:
                tot = float(inv.get("total") or 0)
                pg.text(_money(tot) if tot >= 0 else "يرد " + _money(-tot), 461.6, 547.8, 298.5, 318, 10.5)   # an exchange can give a little back
                pg.text((inv.get("words") or "") + (" · " + paid if paid else ""), 168, 408, 299.5, 317, 8, "right")
                x0 = {"SAR": 69.0, "USD": 32.1}.get(inv.get("pay_currency") or "", 111.9)    # the box of the currency it was paid in
                pg.tick(x0, 304.5, x0 + 6.6, 311.1)
            else:
                pg.text("يتبع في الصفحة التالية", 168, 408, 299.5, 317, 8, "right")
            if e:
                pg.seal(date)
            else:
                pg.shop_seal(date)
                pg.seller(inv.get("user_name"))
            if last and float(inv.get("debt_rest") or 0) > 0:
                pg.debt(float(inv.get("total") or 0) - float(inv["debt_rest"]), inv["debt_rest"], inv.get("debt_days"))
            if inv.get("status") == "void":
                pg.stamp("ملغاة", (176, 20, 20))
            elif inv.get("demo"):
                pg.stamp("نسخة تجريبية", (150, 110, 30))
            out.append(pg.img)
    return out


# ------------------------------------------------------------------ the purchase voucher («سند شراء ذهب», Dec 2026)
BUY_ROWS = 6
BUY_NOTE = "أقرّ أن الذهب المذكور ملكي، وبعته للمحل بكامل رضاي بالسعر المذكور."
_LIFT = ROWS[8] - ROWS[BUY_ROWS]         # the total line moves up by the two rows taken out


class _BuyPage(_Page):
    """The invoice's own design turned into the purchase voucher: its title, «اشترينا من», six rows, one signature (the
    seller's), and the room under the table for the seller's ID."""

    def __init__(self, which):
        super().__init__(which, 300)
        S = self.img.width / 1240.0              # laid out on a 1240-wide picture of the page
        self.S = S

        def wipe(x0, y0, x1, y1):
            self.d.rectangle([x0 * S, y0 * S, x1 * S, y1 * S], fill=(255, 255, 255))
        gold = (150, 110, 30)
        wipe(500, 199.5, 742, 245)
        self.d.rectangle([507 * S, 240.3 * S, 733 * S, 243 * S], fill=(168, 122, 34))
        self.heading("t_buy")
        y = 362 + BUY_ROWS * 33.75
        total = self.img.crop((int(20 * S), int(632 * S), int(1222 * S), int(683 * S)))
        wipe(20, y, 1222, 684.5)
        self.img.paste(total, (int(20 * S), int(y * S)))
        self.top = y + 51                                        # where the room under the table starts
        wipe(240, self.top, 860, 848)
        self.put(BUY_NOTE, 250, self.top + 3, 855, self.top + 17, 9.6, (120, 100, 60))

    def card(self, img):
        """The seller's ID, as large as the room allows, in its own shape."""
        S = self.S
        room_w, room_h = 430 * S, (848 - (self.top + 22) - 4) * S
        k = min(room_w / img.width, room_h / img.height)
        im = img.convert("RGB").resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
        x, y = int(636 * S - im.width / 2), int((self.top + 22) * S)          # between the stamp and the contact box
        self.img.paste(im, (x, y))
        self.d.rectangle([x, y, x + im.width - 1, y + im.height - 1], outline=(170, 160, 135), width=2)


def render_purchase(inv, dpi=300, copies=("customer", "shop"), id_img=None):
    """[pictures] of the purchase voucher, like render(). The seller's ID goes on the shop's copy only: his own copy is
    a paper he may lose. No ID (some sellers do not hand one over): the same voucher, name and signature."""
    items = list(inv.get("items") or [])
    chunks = [items[i:i + BUY_ROWS] for i in range(0, len(items), BUY_ROWS)] or [[]]
    when = str(inv.get("created_at") or "")
    date, time_ = (when[:10], when[11:16]) if len(when) >= 16 else (when[:10], "")
    if time_:
        h = int(time_[:2])
        time_ = "%d:%s %s" % ((h % 12) or 12, time_[3:5], "م" if h >= 12 else "ص")
    out = []
    for ci, chunk in enumerate(chunks):
        last = ci == len(chunks) - 1
        for which in copies:
            pg = _BuyPage(which)
            pg.count_from(ci * BUY_ROWS + 1, BUY_ROWS)
            pg.text(date, 468, 542.5, 89.2, 102.2, 9.5, "right")
            pg.text(time_, 468, 542.5, 104.2, 117.2, 9.5, "right")
            pg.party(inv.get("customer_name"), inv.get("customer_phone"), inv.get("customer_id_note"), "ishtarayna")
            nx = pg.text(str(inv.get("number") or "") + (" (%d/%d)" % (ci + 1, len(chunks)) if len(chunks) > 1 else ""), 40, 146, 96, 110, 10.5, "right")
            pg.barcode(str(inv.get("number") or ""), (nx[0] + nx[1]) / 2 if nx else 120, 110.2, 123.2, centre=True)
            pg.shop_seal(date)
            for r, it in enumerate(chunk):
                y0, y1 = ROWS[r], ROWS[r + 1]
                g, m = _weight_parts(it.get("weight"))
                desc = str(it.get("description") or "كسر").strip()
                pg.text(desc + "  ·  سعر الجرام " + _money(it.get("gram_price")) if it.get("gram_price") else desc,
                        COL["item"][0] + 3, COL["item"][1] - 3, y0, y1, 8.6, "right")
                kt = int(it.get("karat") or 21)
                if kt != 21:
                    X0, Y0 = pg.px(COL["karat"][0] + 1.2, y0 + 1.2)
                    X1, Y1 = pg.px(COL["karat"][1] - 1.2, y1 - 1.2)
                    pg.d.rectangle([X0, Y0, X1, Y1], fill=(255, 255, 255))
                    pg.text(str(kt), *COL["karat"], y0, y1, 9.5)
                pg.text(g, *COL["gram"], y0, y1, 9)
                pg.text(m, *COL["milli"], y0, y1, 9)
                pg.text("1", *COL["count"], y0, y1, 9)
                pg.text(_money(it.get("line_total")), COL["total"][0] + 2, COL["total"][1] - 2, y0, y1, 9)
            if last:
                pg.text(_money(inv.get("total")), 461.6, 547.8, 298.5 - _LIFT, 318 - _LIFT, 10.5)
                pg.text(inv.get("words") or "", 168, 408, 299.5 - _LIFT, 317 - _LIFT, 8, "right")
                pg.tick(111.9, 304.5 - _LIFT, 118.5, 311.1 - _LIFT)
                if id_img is not None and which == "shop":
                    pg.card(id_img)
            else:
                pg.text("يتبع في الصفحة التالية", 168, 408, 299.5 - _LIFT, 317 - _LIFT, 8, "right")
            if inv.get("status") == "void":
                pg.stamp("ملغاة", (176, 20, 20))
            elif inv.get("demo"):
                pg.stamp("نسخة تجريبية", (150, 110, 30))
            img = pg.img
            if abs(dpi - 300) > .5:
                img = img.resize((int(round(PAGE_MM[0] / 25.4 * dpi)), int(round(PAGE_MM[1] / 25.4 * dpi))), Image.LANCZOS)
            out.append(img)
    return out


# ------------------------------------------------------------------ the receipt and the debt vouchers («سند قبض» / «سند دين», Dec 2026)
class _MoneyPage(_BuyPage):
    """The same paper again for money alone: no table of pieces, the amount large in its place."""

    def __init__(self, which, title):
        _Page.__init__(self, which, 300)
        S = self.S = self.img.width / 1240.0
        white, gold = (255, 255, 255), (150, 110, 30)
        self.d.rectangle([500 * S, 199.5 * S, 742 * S, 245 * S], fill=white)
        self.d.rectangle([507 * S, 240.3 * S, 733 * S, 243 * S], fill=(168, 122, 34))
        self.heading(title)
        self.d.rectangle([16 * S, 303 * S, 1224 * S, 684.5 * S], fill=white)
        self.d.rectangle([436 * S, 686 * S, 860 * S, 815 * S], fill=white)      # the thanks and the exchange rule are for pieces

    def frame(self, x0, y0, x1, y1, fill=None, w=2.4):
        S = self.S
        self.d.rounded_rectangle([x0 * S, y0 * S, x1 * S, y1 * S], int(12 * S), fill=fill, outline=(190, 146, 40), width=int(w * S))

    def tickbox(self, x, y, label, on):
        """A choice: its box on the right of the word."""
        S, k = self.S, 17
        self.d.rounded_rectangle([(x - k) * S, y * S, x * S, (y + k) * S], int(4 * S), outline=(150, 110, 30), width=int(1.8 * S))
        if on:
            self.d.line([((x - k + 3.5) * S, (y + 9) * S), ((x - k + 7.5) * S, (y + 13.5) * S), ((x - 3) * S, (y + 3.5) * S)], fill=INK, width=int(2.6 * S))
        self.put(label, x - k - 160, y - 4, x - k - 7, y + k + 4, 17, INK, "right")


def _book_paper(v, dpi, copies):
    """A paper of the money and weight book (book.py): money taken or paid, each way and currency apart, or gold left as a pledge."""
    b, when, gold, out = v["bk"], str(v.get("ts") or ""), (150, 110, 30), []
    h = int(when[11:13] or 0)
    for which in copies:
        pg = _MoneyPage(which, b.get("head") or "t_receipt")
        S = pg.S
        if not b.get("head"):                              # no lettering was drawn for this name: the same place, in the invoice's own font
            pg.d.rectangle([500 * S, 199.5 * S, 742 * S, 239.5 * S], fill=(255, 255, 255))
            pg.put(b["title"], 490, 197, 752, 241, 31, (26, 26, 26), "center")
        pg.text(when[:10], 468, 542.5, 89.2, 102.2, 9.5, "right")
        pg.text("%d:%s %s" % ((h % 12) or 12, when[14:16], "م" if h >= 12 else "ص"), 468, 542.5, 104.2, 117.2, 9.5, "right")
        pg.party(v.get("name"), v.get("phone"), "", b.get("who"))
        nx = pg.text(str(v["number"]), 40, 146, 96, 110, 10.5, "right")
        pg.barcode(str(v["number"]), (nx[0] + nx[1]) / 2 if nx else 120, 110.2, 123.2, centre=True)
        pg.shop_seal(when[:10])
        pg.frame(24, 318, 1216, 462, w=3)
        pg.put(b["label"], 300, 332, 1192, 362, 19, gold, "right")
        pg.put(b["big"], 60, 362, 1192, 424, 42, (20, 20, 20), "right")
        pg.put(b.get("small") or "", 60, 424, 1192, 454, 16.5, (90, 72, 40), "right")
        L = b["boxes"][:4]
        w = 1192 / float(len(L) or 1)
        for i, (a, t) in enumerate(L):
            x1 = 1216 - w * i
            pg.frame(x1 - w + (8 if i < len(L) - 1 else 0), 480, x1, 578, w=1.8)
            pg.put(a, x1 - w + 20, 489, x1 - 12, 517, 17.5, gold)
            pg.put(t, x1 - w + 20, 519, x1 - 12, 568, 27, (20, 20, 20))
        pg.put("  ·  ".join(x for x in (b.get("line"), ("الموظف: " + str(v["user_name"])) if v.get("user_name") else "") if x), 40, 594, 1200, 626, 17, (70, 58, 36), "right")
        if v.get("demo"):
            pg.stamp("نسخة تجريبية", (150, 110, 30))
        img = pg.img
        if abs(dpi - 300) > .5:
            img = img.resize((int(round(PAGE_MM[0] / 25.4 * dpi)), int(round(PAGE_MM[1] / 25.4 * dpi))), Image.LANCZOS)
        out.append(img)
    return out


def render_voucher(v, dpi=300, copies=("customer", "shop")):
    """[pictures] of a receipt (the customer paid some of his debt) or of a debt voucher, on the invoice's paper."""
    if v.get("bk"):
        return _book_paper(v, dpi, copies)
    rec = v.get("kind") == "receipt"
    when = str(v.get("ts") or "")
    date, time_ = when[:10], when[11:16]
    if time_:
        h = int(time_[:2])
        time_ = "%d:%s %s" % ((h % 12) or 12, time_[3:5], "م" if h >= 12 else "ص")
    amt, left = float(v.get("amount") or 0), float(v.get("balance_after") or 0)
    was = left + amt if rec else left - amt
    gold = (150, 110, 30)
    out = []
    for which in copies:
        pg = _MoneyPage(which, "t_receipt" if rec else "t_debt")
        pg.text(date, 468, 542.5, 89.2, 102.2, 9.5, "right")
        pg.text(time_, 468, 542.5, 104.2, 117.2, 9.5, "right")
        pg.party(v.get("name"), v.get("phone"), "", "min" if rec else "ala")
        nx = pg.text(str(v.get("number") or ""), 40, 146, 96, 110, 10.5, "right")
        pg.barcode(str(v.get("number") or ""), (nx[0] + nx[1]) / 2 if nx else 120, 110.2, 123.2, centre=True)
        pg.shop_seal(date)
        # the amount
        pg.frame(24, 318, 1216, 462, w=3)
        pg.put("المبلغ المقبوض" if rec else "المبلغ المسجل دين", 900, 332, 1192, 362, 19, gold, "right")
        pg.put(_money(amt) + " ريال يمني", 640, 362, 1192, 424, 45, (20, 20, 20), "right")
        pg.put(v.get("words") or "", 300, 424, 1192, 454, 16.5, (90, 72, 40), "right")
        if rec:
            pg.put("طريقة الدفع", 60, 332, 330, 362, 19, gold, "right")
            tr = v.get("method") == "transfer"
            pg.tickbox(330, 376, "نقداً", not tr)
            pg.tickbox(200, 376, "تحويل", tr)
        elif v.get("due"):
            pg.put("آخر موعد للسداد", 60, 332, 330, 362, 19, gold, "right")
            pg.put(str(v["due"]), 60, 366, 330, 404, 25, INK, "right")
        # the account: before, this voucher, what is left
        w = 1192 / 3.0
        for i, (a, b, strong) in enumerate((("كان عليه", was, False), ("سدد الآن" if rec else "دين هذه الفاتورة", amt, False), ("الباقي عليه", left, True))):
            x1 = 1216 - w * i
            pg.frame(x1 - w + (8 if i < 2 else 0), 480, x1 - (0 if i == 0 else 0), 578, w=3 if strong else 1.8)
            pg.put(a, x1 - w + 20, 489, x1 - 12, 517, 17.5, gold)
            pg.put((_money(b) if b > 0.4 else "0" if not strong else "لا شيء عليه") + (" ريال" if b > 0.4 else ""), x1 - w + 20, 519, x1 - 12, 568, 31 if strong else 26, (20, 20, 20))
        line = "  ·  ".join(x for x in (("عن: " + str(v["note"])) if v.get("note") else "", ("الفاتورة " + str(v["invoice"])) if v.get("invoice") and str(v["invoice"]) not in str(v.get("note") or "") else "",
                                         ("الموظف: " + str(v["user_name"])) if v.get("user_name") else "") if x)
        pg.put(line, 40, 594, 1200, 626, 17, (70, 58, 36), "right")
        if v.get("demo"):
            pg.stamp("نسخة تجريبية", (150, 110, 30))
        img = pg.img
        if abs(dpi - 300) > .5:
            img = img.resize((int(round(PAGE_MM[0] / 25.4 * dpi)), int(round(PAGE_MM[1] / 25.4 * dpi))), Image.LANCZOS)
        out.append(img)
    return out


def png(inv, which="customer", width=1600):
    """One copy as a PNG (first page), for Telegram and the invoice link."""
    img = render(inv, 300, (which,), e=True)[0]
    if width and img.width > width:
        img = img.resize((width, int(img.height * width / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False)
    return buf.getvalue()


def fit_page(img, margin_mm=0.0, scale_pct=100.0, dx_mm=0.0, dy_mm=0.0, dpi=300):
    """The printed page: the invoice made smaller to sit inside `margin_mm` of white on every side (an ordinary inkjet
    cannot ink the last ~3 mm of plain paper), then `scale_pct` larger/smaller, centred, then moved dx/dy mm.
    Always the same paper size back; nothing is ever drawn outside it."""
    W, H = img.size
    k = dpi / 25.4
    m = max(0.0, min(15.0, float(margin_mm or 0))) * k
    f = min((W - 2 * m) / W, (H - 2 * m) / H) * max(50.0, min(110.0, float(scale_pct or 100))) / 100.0
    if abs(f - 1) < 1e-4 and not dx_mm and not dy_mm:
        return img
    w, h = max(1, int(round(W * f))), max(1, int(round(H * f)))
    small = img.convert("RGB").resize((w, h), Image.LANCZOS) if (w, h) != (W, H) else img.convert("RGB")
    out = Image.new("RGB", (W, H), (255, 255, 255))
    x = int(round((W - w) / 2 + max(-15.0, min(15.0, float(dx_mm or 0))) * k))
    y = int(round((H - h) / 2 + max(-15.0, min(15.0, float(dy_mm or 0))) * k))
    out.paste(small, (x, y))
    return out


def ink(img, pct=0):
    """Stronger or lighter print without touching the printer's driver: −50…+50 %. Lighter takes the same share of ink
    off every dot (white stays white, nothing disappears); stronger lays more ink and deepens the colours (black stays black)."""
    try:
        pct = max(-50.0, min(50.0, float(pct or 0)))
    except (TypeError, ValueError):
        pct = 0.0
    if abs(pct) < 0.5:
        return img
    from PIL import ImageEnhance
    f = 1 + pct / 100.0
    lut = [max(0, min(255, int(round(255 - (255 - v) * f)))) for v in range(256)]
    out = img.convert("RGB").point(lut * 3)
    if pct > 0:
        out = ImageEnhance.Color(out).enhance(1 + pct / 200.0)
    return out


def pdf_e(inv, width=1600):
    """The electronic invoice as a PDF for the customer: every page of the customer's copy, with the shop's stamp
    (about 220 KB a page)."""
    pages = render(inv, 300, ("customer",), e=True)
    pages = [p.convert("RGB").resize((width, int(p.height * width / p.width)), Image.LANCZOS) for p in pages]
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", resolution=width / (PAGE_MM[0] / 25.4), save_all=True, append_images=pages[1:],
                  title="فاتورة " + str(inv.get("number") or ""))
    return buf.getvalue()


def small(img, width=1654):
    """A page for a phone and its line: 200 dots an inch, 64 colours (about 100 KB)."""
    buf = io.BytesIO()
    img.convert("RGB").resize((width, int(img.height * width / img.width))).quantize(64).save(buf, "PNG")
    return buf.getvalue()


def png_small(inv):
    """The electronic invoice for sending with the sale (about 150 KB)."""
    img = Image.open(io.BytesIO(png(inv, "customer", 1600))).convert("RGB").quantize(256, method=Image.MEDIANCUT)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def pdf(inv, copies=("customer", "shop")):
    """All pages as one A5 PDF (the same pictures that are printed)."""
    pages = render(inv, 300, copies, e=True)
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", resolution=300.0, save_all=True, append_images=pages[1:])
    return buf.getvalue()
