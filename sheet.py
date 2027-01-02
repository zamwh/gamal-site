"""One look for every statement and report (Dec 2026): the shop's logo, a title, a ruled table, the totals. The same content goes to
the printer (A5 on its side, the paper already in the shop's printer), to a PDF (A4) and to an Excel file, with nothing added to
the program: the pages are drawn like the invoice, and the Excel file is written here (it is a zip of a few small texts).

doc = {"title", "sub", "name" (file name), "info": [(label, value)], "head": [..], "w": [column weights], "num": {columns that are
numbers}, "rows": [[..]], "open": [..] or None, "total": [..] or None, "sum": [(label, value)], "sign": [..]}"""
import io
import os
import re
import zipfile
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

import label_print

BASE = os.path.dirname(os.path.abspath(__file__))
AR, LAT, MES = "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", "label-messiri-700.ttf"
INK, MUT, GOLD, HEAD, SOFT, RULE = (34, 27, 16), (110, 97, 72), (143, 101, 22), (244, 237, 220), (251, 248, 240), (222, 210, 184)
W_MM, DPI = 210.0, 200
STAMP = "*"
SHOP = "جمال المشرقي للذهب والمجوهرات"


def show(v, dec=None):
    """A number as people read it: 1,250,000 · 12.40; text as it is; nothing for None."""
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return "{:,.{p}f}".format(v, p=dec or 0)
    return str(v)


class _Sheet:
    def __init__(self, h_mm):
        self.k = DPI / 25.4
        self.w, self.h = int(W_MM * self.k), int(h_mm * self.k)
        self.img = Image.new("RGB", (self.w, self.h), "white")
        self.d = ImageDraw.Draw(self.img)

    def text(self, s, x0, x1, y0, y1, mm, align="right", fill=INK, ar=AR):
        s = str(s or "").strip().translate({40: 41, 41: 40}) if re.search("[\u0600-\u06ff]", str(s or "")) else str(s or "").strip()   # brackets turn round in a right-to-left line
        s = re.sub(r"(?<![\w-])-(?=\d)", "\u2212", s)                    # the real minus: stays on the number's left in an Arabic line
        if not s:
            return
        k, px = self.k, max(8, int(mm * self.k))
        while True:
            ln = label_print._line(s, ar, LAT, px)
            if ln.width <= (x1 - x0) * k or px <= 11:
                break
            px = int(px * .93)
        ln = ln.convert("L").crop((0, 0, min(ln.width, int((x1 - x0) * k)), ln.height))
        x = x1 * k - ln.width if align == "right" else x0 * k if align == "left" else (x0 + x1) / 2 * k - ln.width / 2
        self.img.paste(Image.new("RGB", ln.size, fill), (int(x), int((y0 + y1) / 2 * k - ln.height / 2)), ln.point(lambda v: 255 - v))

    def box(self, x0, y0, x1, y1, fill, r=0):
        k = self.k
        self.d.rounded_rectangle((x0 * k, y0 * k, x1 * k, y1 * k), int(r * k), fill=fill)

    def line(self, x0, x1, y, fill=RULE, mm=.2):
        k = self.k
        self.d.line((x0 * k, y * k, x1 * k, y * k), fill=fill, width=max(1, int(mm * k)))


def _wide(s, mm):
    """A text's width on paper, in mm."""
    return label_print._line(s, AR, LAT, int(mm * DPI / 25.4)).width * 25.4 / DPI if str(s or "").strip() else 0


def pages(doc, h_mm=297.0):
    """The pages as pictures: A4 (297) for the file, A5 on its side (148.5) for the shop's printer. Same width, same look."""
    L, R, rh = 12.0, W_MM - 12.0, 7.4
    w = doc["w"]
    tot = float(sum(w))
    xs, x = [], R
    for c in w:                                   # the first column is on the right
        n = x - (R - L) * c / tot
        xs.append((n, x))
        x = n
    num, dec = doc.get("num") or {}, 0
    out = []
    # a cell wider than its column: the widths follow what is written, and the whole table takes one size, never one tiny name beside big ones
    wide = [[show(h)] + [show(r[i], num.get(i, dec)) if i in num else show(r[i]) for r in doc["rows"] + [x for x in (doc.get("open"), doc.get("total")) if x]] for i, h in enumerate(doc["head"])]
    far = [sorted(set(c[1:]), key=lambda x: -_wide(x, 3.3))[:3] for c in wide]
    fit = lambda z: [max([_wide(c[0], min(3.0, z))] + [_wide(x, z) for x in f]) + 2.7 for c, f in zip(wide, far)]
    need, size = fit(3.3), 3.3
    if any(n > b - a_ for n, (a_, b) in zip(need, xs)):
        while sum(need) > R - L and size > 2.5:
            size = round(size - .05, 2)
            need = fit(size)
        if sum(need) > R - L:                     # still too much: a long note alone gets smaller, never the numbers
            over, long = sum(need) - (R - L), max(range(len(need)), key=lambda i: need[i])
            need[long] = max(need[long] - over, 20)
        x, xs, more = R, [], max(0, R - L - sum(need)) / len(need)
        for n in need:
            n = (n + more) * min(1, (R - L) / sum(need))
            xs.append((x - n, x))
            x -= n

    def cells(p, vals, y, size=size, fill=INK):
        for i, v in enumerate(vals):
            p.text(show(v, num.get(i, dec)) if i in num else show(v), xs[i][0] + 1.2, xs[i][1] - 1.2, y, y + rh, size, fill=fill)

    def begin():
        p = _Sheet(h_mm)
        out.append(p)
        if len(out) == 1:
            logo = Image.open(os.path.join(BASE, "assets", "logo_cut.png")).convert("RGBA")
            hh = int(21 * p.k)
            logo = logo.resize((int(logo.width * hh / logo.height), hh), Image.LANCZOS)
            p.img.paste(logo, (int(R * p.k - logo.width), int(8 * p.k)), logo)
            rx = R - logo.width / p.k - 4
            p.text("جمال المشرقي", 100, rx, 9.5, 18.5, 6.6, ar=MES)
            p.text("للذهب والمجوهرات", 100, rx, 18.5, 26.5, 5, ar=MES, fill=GOLD)
            p.text(doc["title"], L, 100, 9.5, 19, 7, "left", GOLD, MES)
            p.text(doc.get("sub"), L, 100, 19.5, 26, 3.4, "left", MUT)
            p.line(L, R, 32, (199, 154, 69), .5)
            p.line(L, R, 33, (199, 154, 69), .2)
            y = 36.0
            info = doc.get("info") or []
            if info:
                cw = (R - L) / len(info)
                for i, (a, b) in enumerate(info):
                    p.text(a, R - cw * (i + 1), R - cw * i, y, y + 5, 3, fill=MUT)
                    p.text(b, R - cw * (i + 1) + 2, R - cw * i, y + 5, y + 11.5, 4)
                y += 14
        else:
            p.text(doc["title"] + (" · " + str(doc["info"][0][1]) if doc.get("info") else ""), L, R, 8, 15, 4, fill=GOLD)
            y = 17.0
        p.box(L, y, R, y + 8.4, HEAD, 1.2)
        for i, h in enumerate(doc["head"]):
            p.text(h, xs[i][0] + 1.2, xs[i][1] - 1.2, y, y + 8.4, min(3, size), fill=(77, 58, 18))
        return p, y + 8.4
    p, y = begin()
    foot = 10.0
    rows = ([("o", doc["open"])] if doc.get("open") else []) + [("r", r) for r in doc["rows"]] + ([("t", doc["total"])] if doc.get("total") else [])
    if not doc["rows"]:
        rows.insert(len(rows) - (1 if doc.get("total") else 0), ("e", None))
    for kind, r in rows:
        if y + rh > h_mm - foot:
            p, y = begin()
        if kind == "e":
            p.text("لا توجد حركات في هذه الفترة", L, R, y, y + rh, 3.4, "center", MUT)
        else:
            if kind != "r":
                p.box(L, y + .2, R, y + rh, SOFT)
            if kind == "t":
                p.line(L, R, y, (199, 154, 69), .5)
            cells(p, r, y)
        y += rh
        p.line(L, R, y)
    need = (17 if doc.get("sum") else 0) + (29 if doc.get("sign") else 0)
    if y + need > h_mm - foot:
        p = _Sheet(h_mm)
        out.append(p)
        y = 8.0
    if doc.get("sum"):
        k = p.k                                   # a thin frame, not a filled band: this is printed, and a band drinks the ink
        p.d.rounded_rectangle((L * k, (y + 3) * k, R * k, (y + 16) * k), int(2 * k), outline=(199, 154, 69), width=max(2, int(.35 * k)))
        cw = (R - L - 8) / len(doc["sum"])
        for i, (a, b) in enumerate(doc["sum"]):
            x1 = R - 4 - cw * i
            p.text(a, x1 - cw + 2, x1, y + 4, y + 8.6, 2.9, fill=MUT)
            p.text(b, x1 - cw + 2, x1, y + 8.4, y + 15, 4.6)
        y += 17
    if doc.get("sign"):
        n = len(doc["sign"])
        cw = (R - L) / n
        for i, a in enumerate(doc["sign"]):
            if a == STAMP:                             # the shop's stamp in the place of its signature
                import invoice_render
                lay = invoice_render.stamp_image(doc.get("day") or "", int(25 * p.k))
                p.img.paste(lay, (int((R - cw * (i + .5)) * p.k - lay.width / 2), int((y + 15) * p.k - lay.height / 2)), lay)
                continue
            p.line(R - cw * (i + 1) + 8, R - cw * i - 8, y + 13, (168, 154, 124), .25)
            p.text(a, R - cw * (i + 1), R - cw * i, y + 13.5, y + 19, 3.1, "center", MUT)
    for i, q in enumerate(out):
        q.text("%d من %d" % (i + 1, len(out)), L, R, h_mm - 8, h_mm - 3.5, 2.8, "center", MUT)
    return [q.img for q in out]


def pdf(doc):
    ps, b = pages(doc), io.BytesIO()
    ps[0].save(b, "PDF", resolution=float(DPI), save_all=True, append_images=ps[1:])
    return b.getvalue()


def _col(i):
    return chr(65 + i) if i < 26 else chr(64 + i // 26) + chr(65 + i % 26)


def xlsx(doc):
    """A real Excel file: right-to-left, the columns wide enough, numbers as numbers (they add up), the header row frozen."""
    num = doc.get("num") or {}
    n = len(doc["head"])
    rows, merges = [], []

    def cell(r, i, v, st):
        ref = _col(i) + str(r)
        if v is None or v == "":
            return '<c r="%s" s="%d"/>' % (ref, st)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, st, repr(round(float(v), 3)))
        v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v))
        return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, st, escape(v))

    def add(vals, st, ht=None):
        r = len(rows) + 1
        rows.append('<row r="%d"%s>%s</row>' % (r, ' ht="%s" customHeight="1"' % ht if ht else "",
                                               "".join(cell(r, i, v, st(i, v)) for i, v in enumerate(vals))))
        return r

    def wide(t, st, ht=None):
        r = add([t] + [None] * (n - 1), lambda i, v: st, ht)
        merges.append("A%d:%s%d" % (r, _col(n - 1), r))
    wide(doc["title"] + " — " + SHOP, 1, 30)
    for a, b in doc.get("info") or []:
        wide("%s: %s" % (a, b), 2, 19)
    hd = add(doc["head"], lambda i, v: 3, 24)

    def style(base):                              # 4.. plain, 7.. opening/total: text, whole number, two decimals
        return lambda i, v: base + ((2 if num[i] else 1) if i in num else 0)
    if doc.get("open"):
        add(doc["open"], style(7), 20)
    for r in doc["rows"]:
        add(r, style(4), 20)
    if doc.get("total"):
        add(doc["total"], style(7), 22)
    wd = [max([len(show(v, 2)) for v in [doc["head"][i]] + [r[i] for r in doc["rows"]] + [(doc.get("total") or doc["head"])[i]]]) for i in range(n)]
    cols = "".join('<col min="%d" max="%d" width="%.1f" customWidth="1"/>' % (i + 1, i + 1, min(48, max(12, c * 1.25 + 3))) for i, c in enumerate(wd))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet %s><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView rightToLeft="1" showGridLines="0" workbookViewId="0">'
             '<pane ySplit="%d" topLeftCell="A%d" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>%s</cols><sheetData>%s</sheetData>'
             '<mergeCells count="%d">%s</mergeCells><pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.3" footer="0.3"/>'
             '<pageSetup paperSize="9" fitToWidth="1" fitToHeight="0"/></worksheet>'
             % (ns, hd, hd + 1, cols, "".join(rows), len(merges), "".join('<mergeCell ref="%s"/>' % m for m in merges)))
    al = '<alignment horizontal="right" vertical="center" readingOrder="2"/>'

    def xf(f, fill, brd, fmt=0):
        return '<xf numFmtId="%d" fontId="%d" fillId="%d" borderId="%d" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">%s</xf>' % (fmt, f, fill, brd, al)
    fonts = "".join('<font>%s<sz val="%s"/><color rgb="FF%s"/><name val="Arial"/></font>' % ("<b/>" if b else "", z, c)
                    for b, z, c in ((0, 11, "221B10"), (1, 16, "8F6516"), (0, 11, "6E6148"), (1, 11, "3B2705"), (1, 11, "221B10")))
    fills = '<fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>' + "".join(
        '<fill><patternFill patternType="solid"><fgColor rgb="FF%s"/></patternFill></fill>' % c for c in ("E3C27A", "FBF3DD"))
    edge = "".join('<%s style="thin"><color rgb="FFDED2B8"/></%s>' % (e, e) for e in ("left", "right", "top", "bottom"))
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet %s><fonts count="5">%s</fonts><fills count="4">%s</fills>'
              '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border>%s<diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="10">%s</cellXfs></styleSheet>'
              % (ns, fonts, fills, edge, xf(0, 0, 0) + xf(1, 0, 0) + xf(2, 0, 0) + xf(3, 2, 1) + xf(0, 0, 1) + xf(0, 0, 1, 3) + xf(0, 0, 1, 4)
                 + xf(4, 3, 1) + xf(4, 3, 1, 3) + xf(4, 3, 1, 4)))
    od = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pk = "http://schemas.openxmlformats.org/package/2006"
    ct = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    h = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", h + '<Types xmlns="%s/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="%ssheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="%sworksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="%sstyles+xml"/></Types>' % (pk, ct, ct, ct))
        z.writestr("_rels/.rels", h + '<Relationships xmlns="%s/relationships"><Relationship Id="rId1" Type="%s/officeDocument" Target="xl/workbook.xml"/></Relationships>' % (pk, od))
        z.writestr("xl/workbook.xml", h + '<workbook %s xmlns:r="%s"><bookViews><workbookView/></bookViews><sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>' % (ns, od, escape(re.sub(r"[\\/*?:\[\]]", " ", doc["title"])[:31])))
        z.writestr("xl/_rels/workbook.xml.rels", h + '<Relationships xmlns="%s/relationships"><Relationship Id="rId1" Type="%s/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="%s/styles" Target="styles.xml"/></Relationships>' % (pk, od, od))
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/styles.xml", styles)
    return b.getvalue()
