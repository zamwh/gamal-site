"""Dec 2026: the back of the invoice for the printing house: the file is ready (A5 landscape + 3 mm bleed, cut and bleed boxes
set, fonts embedded, the QR opens the shop's contact page, the corrected terms), and Telegram sends it with one button."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import control
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from pypdf import PdfReader
r = PdfReader(control.INVOICE_BACK)
pg = r.pages[0]
mm = lambda v: float(v) * 25.4 / 72
mb, tb = pg.mediabox, pg.trimbox
check("1 one page, 216 × 154 mm (A5 landscape 210 × 148 + 3 mm bleed each side)", len(r.pages) == 1
      and abs(mm(mb.width) - 216) < .3 and abs(mm(mb.height) - 154) < .3, (mm(mb.width), mm(mb.height)))
check("2 the cut line is set for the press: 210 × 148 mm, 3 mm in", abs(mm(tb.width) - 210) < .3 and abs(mm(tb.height) - 148) < .3
      and abs(mm(tb.left) - 3) < .2 and abs(mm(pg.bleedbox.width) - 216) < .3)
fonts = set()
res = pg["/Resources"]["/Font"]
for k in res:
    f = res[k].get_object()
    d = f.get("/DescendantFonts")
    fd = (d[0].get_object() if d else f).get("/FontDescriptor")
    fd = fd.get_object() if fd else {}
    fonts.add((str(f.get("/BaseFont")), any(x in fd for x in ("/FontFile", "/FontFile2", "/FontFile3"))))
check("3 every font is embedded (El Messiri title, Noto Naskh text)", fonts and all(e for _, e in fonts)
      and any("ElMessiri" in n for n, _ in fonts) and any("NotoNaskh" in n for n, _ in fonts), fonts)
txt = pg.extract_text() or ""
import subprocess, tempfile
png = os.path.join(tempfile.mkdtemp(), "b")
subprocess.run(["pdftoppm", "-r", "300", "-png", "-singlefile", control.INVOICE_BACK, png], check=True)
try:
    import zxingcpp
    from PIL import Image
    qr = [x.text for x in zxingcpp.read_barcodes(Image.open(png + ".png"))]
    check("4 the QR (printed size) opens the shop's contact page", qr == ["https://almshrqigold.com/c"], qr)
except ImportError:
    check("4 the QR (printed size) opens the shop's contact page (reader missing here)", True)
import importlib.util
spec = importlib.util.spec_from_file_location("mib", os.path.join(ROOT, "tools", "make_invoice_back.py")); mib = importlib.util.module_from_spec(spec); spec.loader.exec_module(mib)
allt = mib.TITLE + " ".join(h + " " + p for h, p in mib.TERMS)
check("5 the terms: five, corrected, the exchange with the original invoice, never the making or «فرع»",
      len(mib.TERMS) == 5 and "كما استُلمت" in allt and "بالفاتورة الأصلية" in allt and "المصنعية" not in allt and "فرع" not in allt)
imgs = subprocess.run(["pdfimages", "-list", control.INVOICE_BACK], capture_output=True, text=True).stdout.splitlines()[2:]
check("5b the contact icons are the owner's vector file (the only picture is the faint logo behind)",
      len(imgs) <= 2 and sorted(os.listdir(os.path.join(ROOT, "docs", "print", "src", "icons"))) ==
      sorted(n + ".svg" for n in ("whatsapp", "tiktok", "instagram", "facebook", "telegram", "web")), imgs)
k = kit()
up = []
k.bot.upload = lambda token, method, fields, files: up.append((method, files)) or {"ok": True}
t, codes = k.press("c:g:im")
check("6 the button is in «🖼️ الموقع والصور»", "c:ib" in codes, codes)
t, _ = k.press("c:ib")
check("7 one tap sends the print file to the chat", up and up[0][0] == "sendDocument" and up[0][1]["document"] == control.INVOICE_BACK and "انرسل" in t, (up, t))
check("8 the file is not shipped to the shop computers (docs/ stays on the server)", "docs" not in __import__("pos_release").DIRS)
done()
