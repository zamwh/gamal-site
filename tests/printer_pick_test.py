import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app
A = app.Api.__new__(app.Api)
n = ok = 0
def check(name, c, info=""):
    global n, ok
    n += 1; ok += bool(c); print(("PASS " if c else "FAIL ") + name, "" if c else info)
P = lambda name, d=False, v=None: {"name": name, "default": d, "virtual": any(x in name.lower() for x in app.Api._VIRTUAL) if v is None else v}
A._printers = lambda: [P("Adobe PDF", True), P("Microsoft Print to PDF"), P("Xprinter XP-365B"), P("POS-80")]
check("1 default is Adobe PDF -> the first real printer is used", A._pick_printer("") == "Xprinter XP-365B", A._pick_printer(""))
check("2 a named printer is always respected", A._pick_printer("POS-80") == "POS-80")
A._printers = lambda: [P("HP LaserJet", True), P("Adobe PDF")]
check("3 a real default is left alone", A._pick_printer("") == "")
A._printers = lambda: [P("Adobe PDF", True), P("Microsoft Print to PDF")]
check("4 only PDF printers -> None (the screen shows its own window, not Adobe's)", A._pick_printer("") is None)
A._printers = lambda: []
check("5 printers unknown -> default behaviour", A._pick_printer("") == "")
# Dec 2026: Windows made the Zebra the default and a customer statement (a full page) went to the label printer and hung
A._printers = lambda: [P("ZDesigner ZD230-203dpi ZPL", True), P("Microsoft Print to PDF"), P("EPSON L1250 Series")]
check("6 a page never goes to the label printer that Windows made the default", A._pick_printer("", True) == "EPSON L1250 Series", A._pick_printer("", True))
check("7 a page named for the label printer goes to the real page printer instead", A._pick_printer("ZDesigner ZD230-203dpi ZPL", True) == "EPSON L1250 Series")
check("8 the page's own printer from the settings is used", A._pick_printer("EPSON L1250 Series", True) == "EPSON L1250 Series")
check("9 labels still go to the Zebra", A._pick_printer("", False) == "" and A._pick_printer("ZDesigner ZD230-203dpi ZPL") == "ZDesigner ZD230-203dpi ZPL")
A._printers = lambda: [P("ZDesigner ZD230-203dpi ZPL", True), P("Microsoft Print to PDF")]
check("10 only the Zebra and PDF -> None for a page (a clear message, no hang)", A._pick_printer("", True) is None)
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "index.html"), encoding="utf-8").read()
check("11 the screen sends statements/vouchers to the invoice printer from the settings", "return directPrint(PRINT_SIZE,h,0,o.doc||'')" in src)
print("SUMMARY", ok, "/", n); sys.exit(0 if ok == n else 1)
