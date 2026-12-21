"""The back of the A5 invoice for the printing house (Dec 2026): «شروط وتوضيحات البيع», the shop's approved look.

    python3 tools/make_invoice_back.py          -> docs/print/invoice_back_A5_print.pdf (+ a preview PNG beside it)

A5 landscape, 210 × 148 mm, with 3 mm bleed all round (216 × 154 mm page; TrimBox and BleedBox set for the press), text
and QR kept 10 mm inside the cut, fonts embedded, the QR and the frame as vectors, the logo watermark at print resolution.
Sources: docs/print/src (the watermark from the shop's logo file, the QR traced from the shop's own QR to /c)."""
import base64
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "docs", "print", "src")
OUT = os.path.join(ROOT, "docs", "print", "invoice_back_A5_print.pdf")
PREVIEW = os.path.join(ROOT, "docs", "print", "invoice_back_A5_preview.png")
BLEED = 3.0
W, H = 210.0 + 2 * BLEED, 148.0 + 2 * BLEED

TITLE = "شروط وتوضيحات البيع"
THANKS = "نعتز بثقتكم، ونسعد دائماً بخدمتكم"
TERMS = [
    ("الوزن والعيار", "يُعتمد الوزن والعيار الموضّحان في الفاتورة."),
    ("الاستبدال", "يُتاح استبدال القطعة خلال 24 ساعة من تاريخ الشراء بالفاتورة الأصلية، بشرط بقائها بحالتها كما استُلمت، دون تلف أو تغيير."),
    ("الاسترجاع", "لا يُقبل إرجاع الذهب أو استرداد قيمته بعد خروجه من المحل."),
    ("خصم الأحجار والفصوص", "يُستبعد وزن الأحجار والفصوص من الوزن الإجمالي عند احتساب وزن الذهب."),
    ("الاحتفاظ بالفاتورة", "يُرجى الاحتفاظ بالفاتورة الأصلية، فهي المرجع الأساسي لإثبات عملية الشراء ومراجعة بيانات القطعة."),
]
DIGITS = "٠١٢٣٤٥٦٧٨٩"

GOLD, GOLD_D, INK, CREAM = "#B48A3C", "#8B6014", "#3A2E22", "#FBF7EE"

# the contact icons the owner supplied (Dec 2026, vector, docs/print/src/icons)
ICON_ORDER = ["whatsapp", "tiktok", "instagram", "facebook", "telegram", "web"]


def _b64(path):
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def corner(transform):
    """One calligraphic corner (tools/ornament.py), drawn for the top-left and turned for the others."""
    import ornament
    return f'<g transform="{transform} scale(1.02)" fill="{GOLD}">{ornament.corner_svg()}</g>'


def side_ornament(x, y, vertical=False):
    """The ornament in the middle of each side, on a cream patch that interrupts the frame lines."""
    import ornament
    rot = " rotate(90)" if vertical else ""
    return (f'<g transform="translate({x} {y}){rot}"><rect x="-12.6" y="-1.4" width="25.2" height="2.8" fill="{CREAM}"/>'
            f'<g fill="{GOLD}" transform="scale(.9)">{ornament.side_svg()}</g></g>')


def diamond_rule(width, y, x):
    """A fine gold rule with a small diamond in its middle."""
    c = x + width / 2
    return (f'<line x1="{x}" y1="{y}" x2="{c - 3.2}" y2="{y}" stroke="{GOLD}" stroke-width=".28"/>'
            f'<line x1="{c + 3.2}" y1="{y}" x2="{x + width}" y2="{y}" stroke="{GOLD}" stroke-width=".28"/>'
            f'<path d="M{c - 2.2} {y} L{c} {y - 1.1} L{c + 2.2} {y} L{c} {y + 1.1} Z" fill="{GOLD}"/>'
            f'<circle cx="{c - 4.4}" cy="{y}" r=".45" fill="{GOLD}"/><circle cx="{c + 4.4}" cy="{y}" r=".45" fill="{GOLD}"/>')


def html():
    f = lambda n: "file://" + os.path.join(ROOT, n)
    b, o1, o2 = BLEED, BLEED + 7.0, BLEED + 8.8               # page edge → cut line → outer and inner frame lines
    frame = (f'<rect x="{o1}" y="{o1}" width="{W - 2 * o1}" height="{H - 2 * o1}" fill="none" stroke="{GOLD}" stroke-width=".42"/>'
             f'<rect x="{o2}" y="{o2}" width="{W - 2 * o2}" height="{H - 2 * o2}" fill="none" stroke="{GOLD}" stroke-width=".2"/>')
    k = o2 + .5                                        # each corner sits on the inner frame's corner, drawn inwards
    cs = [f"translate({k} {k})", f"translate({W - k} {k}) scale(-1 1)",
          f"translate({k} {H - k}) scale(1 -1)", f"translate({W - k} {H - k}) scale(-1 -1)"]
    mids = (side_ornament(W / 2, o1 + .9) + side_ornament(W / 2, H - o1 - .9)
            + side_ornament(o1 + .9, H / 2, True) + side_ornament(W - o1 - .9, H / 2, True))
    rules = diamond_rule(72, b + 34.4, W - b - 29 - 72)
    terms = "".join(f'<div class="t"><h3><span class="n">{DIGITS[i + 1]}.</span> {h}:</h3><p>{p}</p></div>' for i, (h, p) in enumerate(TERMS))
    icons = "".join(f'<img class="ic" src="data:image/svg+xml;base64,{_b64(os.path.join(SRC, "icons", k + ".svg"))}" alt="">' for k in ICON_ORDER)
    return f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>
@font-face{{font-family:Messiri;src:url({f("assets/fonts/el-messiri-arabic-700-normal.woff2")})}}
@font-face{{font-family:Naskh;font-weight:700;src:url({f("site/fonts/noto-naskh-arabic-arabic-700-normal.woff2")})}}
@font-face{{font-family:Naskh;font-weight:600;src:url({f("site/fonts/noto-naskh-arabic-arabic-600-normal.woff2")})}}
@page{{size:{W}mm {H}mm;margin:0}}
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{W}mm;height:{H}mm}}
body{{position:relative;overflow:hidden;background:{CREAM};-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.wm{{position:absolute;left:{W / 2 - 40}mm;top:{b + 22}mm;width:80mm;opacity:.12}}
svg.art{{position:absolute;inset:0;width:{W}mm;height:{H}mm}}
.tx{{position:absolute;right:{b + 30}mm;left:{b + 17}mm;top:{b + 18.5}mm;text-align:right}}
h1{{font-family:Messiri;font-weight:700;font-size:23pt;line-height:1.15;color:{GOLD_D};letter-spacing:0}}
.list{{margin-top:7.2mm}}
.t{{margin-bottom:2.1mm}}
h3{{font-family:Naskh;font-weight:700;font-size:11.4pt;line-height:1.25;color:{INK}}}
h3 .n{{color:{GOLD_D}}}
p{{font-family:Naskh;font-weight:600;font-size:9.6pt;line-height:1.5;color:{INK};padding-right:5.4mm;font-variant-ligatures:no-discretionary-ligatures}}
.thx{{position:absolute;left:0;right:0;top:{H - b - 46.4}mm;text-align:center;font-family:Messiri;font-weight:700;font-size:12.5pt;color:{GOLD_D}}}
.qrbox{{position:absolute;left:{W / 2 - 9.6}mm;top:{H - b - 38.4}mm;width:19.2mm;height:19.2mm;border:.3mm solid {GOLD};border-radius:2.4mm;background:#fff;padding:1.6mm}}
.qrbox img{{width:100%;height:100%;display:block}}
.icons{{position:absolute;left:0;right:0;top:{H - b - 17.4}mm;display:flex;justify-content:center;gap:2.2mm;direction:ltr}}
.ic{{width:5.6mm;height:5.6mm;object-fit:contain}}
</style></head><body>
<img class="wm" src="data:image/png;base64,{_b64(os.path.join(SRC, "watermark.png"))}" alt="">
<svg class="art" viewBox="0 0 {W} {H}">{frame}{''.join(corner(t) for t in cs)}{mids}{rules}</svg>
<div class="tx"><h1>{TITLE}</h1><div class="list">{terms}</div></div>
<div class="thx">{THANKS}</div>
<div class="qrbox"><img src="data:image/svg+xml;base64,{_b64(os.path.join(SRC, "qr.svg"))}" alt=""></div>
<div class="icons">{icons}</div>
</body></html>"""


def build(out=OUT, preview=PREVIEW):
    from playwright.sync_api import sync_playwright
    page_html = os.path.join(tempfile.mkdtemp(), "back.html")
    with open(page_html, "w", encoding="utf-8") as fh:
        fh.write(html())
    raw = out + ".raw.pdf"
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = b.new_page()
        pg.goto("file://" + page_html)
        pg.wait_for_timeout(600)
        pg.pdf(path=raw, width=f"{W}mm", height=f"{H}mm", print_background=True, margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
        if preview:
            pg.set_viewport_size({"width": int(W / 25.4 * 150), "height": int(H / 25.4 * 150)})
            pg.evaluate("document.body.style.zoom=%f" % (150 / 96))
            pg.wait_for_timeout(300)
            pg.screenshot(path=preview)
        b.close()
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import RectangleObject
    r, w = PdfReader(raw), PdfWriter()
    pt = 72 / 25.4
    for page in r.pages[:1]:
        mb = page.mediabox
        page.bleedbox = RectangleObject([mb.left, mb.bottom, mb.right, mb.top])
        page.trimbox = RectangleObject([mb.left + BLEED * pt, mb.bottom + BLEED * pt, mb.right - BLEED * pt, mb.top - BLEED * pt])
        w.add_page(page)
    w.add_metadata({"/Title": "Invoice back - A5 - Gamal Almshrqi Gold and Jewelry", "/Author": "Nashwan Ahmed"})
    with open(out, "wb") as fh:
        w.write(fh)
    os.remove(raw)
    return out


if __name__ == "__main__":
    print(build(*sys.argv[1:3]) if len(sys.argv) > 1 else build())
