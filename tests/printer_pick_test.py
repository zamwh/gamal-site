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
print("SUMMARY", ok, "/", n); sys.exit(0 if ok == n else 1)
