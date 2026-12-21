"""Device detection, driver source choice and printer/paper plan, without real hardware (Windows rows injected)."""
import os, sys, tempfile, zipfile, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devices
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
rows = [
    {"FriendlyName": "POS80 Printer", "Class": "Printer", "Status": "Error", "ConfigManagerErrorCode": 28, "InstanceId": "USB\\VID_0483&PID_5743\\1", "HardwareID": ["USB\\VID_0483&PID_5743&REV_0100", "USB\\VID_0483&PID_5743"]},
    {"FriendlyName": "XP-365B", "Class": "Printer", "Status": "Error", "ConfigManagerErrorCode": 28, "InstanceId": "USB\\VID_2D37&PID_DEAD\\2", "HardwareID": ["USB\\VID_2D37&PID_DEAD"]},
    {"FriendlyName": "HID Keyboard Device", "Class": "Keyboard", "Status": "OK", "ConfigManagerErrorCode": 0, "InstanceId": "HID\\VID_0C2E&PID_0B61\\3", "HardwareID": ["HID\\VID_0C2E&PID_0B61"]},
    {"FriendlyName": "ACS ACR122 0", "Class": "SmartCardReader", "Status": "OK", "ConfigManagerErrorCode": 0, "InstanceId": "USB\\VID_072F&PID_2200\\4", "HardwareID": ["USB\\VID_072F&PID_2200"]},
    {"FriendlyName": "USB Mouse", "Class": "Mouse", "Status": "OK", "ConfigManagerErrorCode": 0, "InstanceId": "USB\\VID_046D&PID_C077\\5", "HardwareID": ["USB\\VID_046D&PID_C077"]},
]
d = devices.scan(rows)
k = {x["name"]: x for x in d}
check('1 receipt printer found, needs a driver', k["POS80 Printer"]["kind"] == "receipt" and k["POS80 Printer"]["needs_driver"], d)
check('2 XP-365B is a label printer', k["XP-365B"]["kind"] == "label", k.get("XP-365B"))
check('3 QR reader is ready without a driver', k["HID Keyboard Device"]["kind"] == "scanner" and not k["HID Keyboard Device"]["needs_driver"])
check('4 NFC reader ready', k["ACS ACR122 0"]["kind"] == "nfc" and k["ACS ACR122 0"]["ok"])
check('5 mouse ignored', "USB Mouse" not in k)
prns = [{"Name": "Microsoft Print to PDF", "DriverName": "Microsoft Print To PDF", "PortName": "PORTPROMPT:", "Default": True},
        {"Name": "POS-80C", "DriverName": "POS-80C", "PortName": "USB001"},
        {"Name": "Xprinter XP-365B", "DriverName": "Xprinter XP-365B", "PortName": "USB002"}]
pl = devices.plan(d, devices.printers(prns))
check('6 invoices go to the receipt printer on 80 mm paper', pl.get("doc") == "POS-80C" and pl.get("paper") == "th80", pl)
check('7 labels go to the label printer, size 40x30', pl.get("label") == "Xprinter XP-365B" and pl.get("label_size") == "40x30", pl)
pl2 = devices.plan([], devices.printers([{"Name": "HP LaserJet", "DriverName": "HP", "PortName": "USB001"}, prns[0]]))
check('8 an office printer: A4, never the PDF printer', pl2 == {"doc": "HP LaserJet", "paper": "a4"}, pl2)
pl3 = devices.plan([], devices.printers([{"Name": "POS58 Printer", "DriverName": "POS58", "PortName": "USB001"}]))
check('9 a 58 mm printer gets 58 mm paper', pl3.get("paper") == "th58", pl3)
# driver source: local library first, then Windows Update
lib = os.path.join(devices.HERE, "drivers", "xprinter"); made = not os.path.exists(lib)
os.makedirs(lib, exist_ok=True); open(os.path.join(lib, "x.inf"), "w").write("[Version]")
r = devices.install(d, run=False); sc = open(r["script"], encoding="utf-8-sig").read()
check('10 local library used for the receipt printer (one script, pnputil)', "pnputil /add-driver" in sc and "xprinter" in sc and "POS80 Printer" in r["done"], sc[:300])
check('11 Windows Update asked only for what the library lacks', "Microsoft.Update.Session" not in sc or "VID_0483" not in sc.split("Microsoft.Update.Session")[1], sc)
if made: shutil.rmtree(os.path.join(devices.HERE, "drivers"))
r2 = devices.install(d, run=False); sc2 = open(r2["script"], encoding="utf-8-sig").read()
check('12 nothing local: Windows Update searches these exact devices', "Microsoft.Update.Session" in sc2 and "VID_0483&PID_5743" in sc2, sc2[:200])
check('13 nothing needs a driver: nothing runs', devices.install([x for x in d if not x["needs_driver"]], run=False)["ran"] is False)
# Dec 2026: Zebra's Windows driver is «ZDesigner ...» (no "zebra" in it): it was taken for an office printer and could
# become the invoice/statement printer. It is the label printer; the Epson stays the invoice printer.
pz = devices.plan([], devices.printers([{"Name": "ZDesigner ZD230-203dpi ZPL", "DriverName": "ZDesigner ZD230-203dpi ZPL", "PortName": "USB002"},
                                        {"Name": "EPSON L1250 Series", "DriverName": "EPSON L1250 Series", "PortName": "USB001"}]))
check('14 the Zebra (ZDesigner) is the label printer, never the invoice printer', pz.get("label", "").startswith("ZDesigner") and pz.get("doc") == "EPSON L1250 Series", pz)
print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
