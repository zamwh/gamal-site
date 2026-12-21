# -*- coding: utf-8 -*-
"""Devices: find the receipt printer, the label printer, the QR/barcode reader and the NFC reader plugged into this
computer, install a missing driver by itself, and set the program's printing (which printer, which paper) to fit.

How a driver is found, in order (all inside ONE Windows admin prompt):
  1. the driver library that ships with the program (drivers\\<folder>\\*.inf)  -> seconds
  2. the driver library on the shop's server (/drivers/<folder>.zip)              -> seconds to a minute
  3. Windows Update (drivers only)                                                -> about a minute
Readers that type like a keyboard (almost every QR/barcode reader) and NFC readers that use Windows' own
smart-card driver need nothing and show as ready."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
NOWIN = 0x08000000

# vendor id -> (vendor, default kind, driver folder). kind: receipt | label | office | scanner | nfc
VENDORS = {
    "04B8": ("Epson", "receipt", "epson_tm"),
    "0416": ("POS-58/80 (Winbond)", "receipt", "pos_generic"),
    "0483": ("Xprinter / POS", "receipt", "xprinter"),
    "1FC9": ("Xprinter / POS", "receipt", "xprinter"),
    "2D37": ("Xprinter", "receipt", "xprinter"),
    "0FE6": ("Rongta / POS", "receipt", "pos_generic"),
    "6868": ("Gprinter", "receipt", "pos_generic"),
    "1504": ("Bixolon", "receipt", "bixolon"),
    "0DD4": ("Custom", "receipt", "pos_generic"),
    "154F": ("SNBC", "receipt", "pos_generic"),
    "0A5F": ("Zebra", "label", "zebra"),
    "1203": ("TSC", "label", "tsc"),
    "195F": ("Godex", "label", "godex"),
    "0C2E": ("Honeywell", "scanner", ""),
    "05E0": ("Zebra/Symbol", "scanner", ""),
    "1EAB": ("Newland", "scanner", ""),
    "0536": ("Hand Held", "scanner", ""),
    "05F9": ("Datalogic", "scanner", ""),
    "072F": ("ACS (ACR122U)", "nfc", "acs_nfc"),
    "076B": ("HID Omnikey", "nfc", "acs_nfc"),
    "04E6": ("Identiv", "nfc", "acs_nfc"),
    "03F0": ("HP", "office", ""),
    "04A9": ("Canon", "office", ""),
    "04F9": ("Brother", "office", ""),
    "043D": ("Lexmark", "office", ""),
    "04E8": ("Samsung", "office", ""),
}
LABEL_HINTS = ("365", "label", "lable", "zd", "gk", "gc4", "tsc", "ttp", "te2", "dt-", "xp-3", "xp-4", "barcode printer")
NAME_HINTS = [  # when the vendor id is unknown, the name Windows shows tells the kind
    (r"label|xp-3\d\d|xp-4\d\d|zebra|zdesigner|tsc|godex", "label"),     # Zebra's driver is named «ZDesigner ...» (no "zebra")
    (r"pos-?58|pos-?80|receipt|thermal|tm-t|xp-?58|xp-?80|xp-n160|rp80|rongta|gprinter|80mm|58mm", "receipt"),
    (r"acr12|nfc|smart ?card|contactless|omnikey", "nfc"),
    (r"barcode|scanner|qr|honeywell|newland|symbol|datalogic", "scanner"),
]
KIND_AR = {"receipt": "طابعة فواتير حرارية", "label": "طابعة ملصقات", "office": "طابعة عادية", "scanner": "قارئ QR / باركود", "nfc": "قارئ بطاقات NFC"}


def _ps(cmd, timeout=25):
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                         capture_output=True, text=True, timeout=timeout, creationflags=NOWIN).stdout.strip()
    if not out:
        return []
    d = json.loads(out)
    return d if isinstance(d, list) else [d]


def classify(name, hwids, cls):
    """-> (kind, vendor, folder, vid, pid) or None for things that are not shop devices."""
    hw = " ".join(hwids or []).upper()
    m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", hw)
    vid, pid = (m.group(1), m.group(2)) if m else ("", "")
    low = (name or "").lower()
    kind = vendor = folder = ""
    if vid in VENDORS:
        vendor, kind, folder = VENDORS[vid]
        if kind in ("receipt", "office") and any(h in low for h in LABEL_HINTS):
            kind = "label"
    for rx, k in NAME_HINTS:
        if not kind and re.search(rx, low):
            kind = k
    c = (cls or "").lower()
    if not kind:
        if c in ("printer", "printqueue") and "usb" in hw:
            kind = "office"
        elif c == "smartcardreader":
            kind = "nfc"
    if not kind:
        return None
    if kind == "receipt" and not folder:
        folder = "pos_generic"
    return kind, vendor or (name or "").split(" ")[0], folder, vid, pid


def scan(raw=None):
    """Shop devices plugged in now. raw: injected rows for tests (same fields as Windows gives)."""
    if raw is None:
        if sys.platform != "win32":
            return []
        try:
            raw = _ps("Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB*' -or $_.Class -in 'Printer','SmartCardReader','PrintQueue' } | "
                      "Select-Object FriendlyName,Class,Status,ConfigManagerErrorCode,InstanceId,HardwareID | ConvertTo-Json -Compress -Depth 3")
        except Exception:
            return []
    out, seen = [], set()
    for r in raw:
        hw = r.get("HardwareID") or []
        hw = hw if isinstance(hw, list) else [hw]
        c = classify(r.get("FriendlyName"), hw + [r.get("InstanceId") or ""], r.get("Class"))
        if not c:
            continue
        kind, vendor, folder, vid, pid = c
        key = (vid, pid, kind) if vid else (r.get("InstanceId"),)
        if key in seen:
            continue
        seen.add(key)
        err = int(r.get("ConfigManagerErrorCode") or 0)
        ok = (r.get("Status") or "").upper() == "OK" and err == 0
        out.append({"id": r.get("InstanceId") or "", "name": r.get("FriendlyName") or vendor, "kind": kind, "kind_ar": KIND_AR[kind],
                    "vendor": vendor, "vid": vid, "pid": pid, "folder": folder, "ok": ok,
                    "needs_driver": (not ok) and kind in ("receipt", "label", "office", "nfc"),
                    "hwids": [h for h in hw if h][:4]})
    return out


def printers(raw=None):
    if raw is None:
        if sys.platform != "win32":
            return []
        try:
            raw = _ps("Get-CimInstance Win32_Printer | Select-Object Name,DriverName,PortName,Default,WorkOffline | ConvertTo-Json -Compress")
        except Exception:
            return []
    return [{"name": p.get("Name") or "", "driver": p.get("DriverName") or "", "port": p.get("PortName") or "",
             "default": bool(p.get("Default")), "offline": bool(p.get("WorkOffline"))} for p in raw if p.get("Name")]


VIRTUAL = ("pdf", "xps", "onenote", "fax", "send to", "microsoft print")


def plan(devs, prns):
    """Which Windows printer is the invoice printer / the label printer, and which paper fits. -> dict the screen applies."""
    real = [p for p in prns if not any(v in p["name"].lower() for v in VIRTUAL)]
    usb = [p for p in real if p["port"].upper().startswith(("USB", "DOT4", "TMUSB", "ESDPRT"))] or real

    def kind_of(p):
        txt = (p["name"] + " " + p["driver"]).lower()
        for rx, k in NAME_HINTS:
            if re.search(rx, txt) and k in ("receipt", "label"):
                return k
        for d in devs:
            if d["kind"] in ("receipt", "label") and d["vendor"] and d["vendor"].split(" ")[0].lower() in txt:
                return d["kind"]
        return "office"
    rec = [p for p in usb if kind_of(p) == "receipt"]
    lab = [p for p in usb if kind_of(p) == "label"]
    off = [p for p in usb if kind_of(p) == "office"]
    out = {}
    if rec:
        p = rec[0]
        out.update(doc=p["name"], paper="th58" if re.search(r"58", p["name"] + p["driver"]) else "th80")
    elif off:
        out.update(doc=off[0]["name"], paper="a4")
    if lab:
        out["label"] = lab[0]["name"]
        if re.search(r"365|xp-3\d\d", (lab[0]["name"] + lab[0]["driver"]).lower()):
            out["label_size"] = "40x30"
    return out


# ---------------- install (one admin prompt for everything) ----------------
def _lib_dirs():
    return [os.path.join(HERE, "drivers"), os.path.join(os.path.dirname(sys.executable), "drivers"), os.path.join(HERE, "installer", "drivers"),
            os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "GamalAlmshrqi", "drivers")]


def find_local(folder):
    for d in _lib_dirs():
        p = os.path.join(d, folder)
        if folder and os.path.isdir(p) and any(f.lower().endswith(".inf") for _, _, fs in os.walk(p) for f in fs):
            return p
    return ""


def fetch_from_server(server_url, folder):
    """Download drivers\\<folder>.zip from the shop's server into the local library. '' when the server doesn't have it."""
    if not server_url or not folder:
        return ""
    dst = os.path.join(_lib_dirs()[-1], folder)
    try:
        with urllib.request.urlopen(server_url.rstrip("/") + "/drivers/" + folder + ".zip", timeout=60) as r:
            data = r.read()
        os.makedirs(dst, exist_ok=True)
        zp = os.path.join(tempfile.gettempdir(), folder + ".zip")
        with open(zp, "wb") as f:
            f.write(data)
        with zipfile.ZipFile(zp) as z:
            for n in z.namelist():
                if ".." in n or n.startswith(("/", "\\")):
                    continue
                z.extract(n, dst)
        return dst if find_local(folder) else ""
    except Exception:
        return ""


PS_WU = r"""
try {
  $s = New-Object -ComObject Microsoft.Update.Session; $q = $s.CreateUpdateSearcher()
  $q.ServiceID = '7971f918-a847-4430-9279-4a52d1efe18d'; $q.SearchScope = 1; $q.ServerSelection = 3
  $r = $q.Search("IsInstalled=0 and Type='Driver'")
  $want = @(%HW%); $pick = New-Object -ComObject Microsoft.Update.UpdateColl
  foreach ($u in $r.Updates) { foreach ($w in $want) { if ($u.DriverHardwareID -and $w -like ($u.DriverHardwareID + '*')) { [void]$pick.Add($u); break } } }
  if ($pick.Count -gt 0) { $d = $s.CreateUpdateDownloader(); $d.Updates = $pick; [void]$d.Download()
    $i = $s.CreateUpdateInstaller(); $i.Updates = $pick; [void]$i.Install(); Add-Content $log ('wu:' + $pick.Count) } else { Add-Content $log 'wu:0' }
} catch { Add-Content $log ('wu-error:' + $_) }
"""


def install(devs, server_url="", run=True):
    """Install drivers for the devices that need one. Returns {"done": [...], "missing": [...], "ran": bool}."""
    need = [d for d in devs if d.get("needs_driver")]
    if not need:
        return {"done": [], "missing": [], "ran": False}
    lines, done, wu_hw = [], [], []
    for d in need:
        p = find_local(d["folder"]) or fetch_from_server(server_url, d["folder"])
        if p:
            lines.append(f"pnputil /add-driver \"{p}\\*.inf\" /subdirs /install | Out-Null; Add-Content $log 'lib:{d['folder']}'")
            done.append(d["name"])
        else:
            wu_hw += d.get("hwids") or []
    if wu_hw:
        lines.append(PS_WU.replace("%HW%", ",".join("'" + h.replace("'", "") + "'" for h in wu_hw[:12])))
    lines.append("pnputil /scan-devices | Out-Null")
    log = os.path.join(tempfile.gettempdir(), "gm_drivers.log")
    script = os.path.join(tempfile.gettempdir(), "gm_drivers.ps1")
    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(f"$log = '{log}'\nSet-Content $log 'start'\n" + "\n".join(lines) + "\nAdd-Content $log 'end'\n")
    if not run or sys.platform != "win32":
        return {"done": done, "missing": [], "ran": False, "script": script}
    try:
        os.remove(log)
    except OSError:
        pass
    # one admin prompt (Windows asks: allow this program to change the device?)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"{script}\"'"],
                   timeout=900, creationflags=NOWIN)
    time.sleep(3)
    after = {x["id"]: x for x in scan()}
    missing = [d["name"] for d in need if not after.get(d["id"], {}).get("ok", False) and d["id"] in after]
    return {"done": [n for n in done if n not in missing], "missing": missing, "ran": True}


class Watcher(threading.Thread):
    """Every few seconds: a newly plugged shop device is announced to the screen, and (auto mode) its driver goes in."""
    def __init__(self, app, every=5):
        super().__init__(daemon=True)
        self.app, self.every, self.known, self.events, self.busy = app, every, None, [], False

    def run(self):
        while True:
            try:
                devs = scan()
                ids = {d["id"] for d in devs}
                if self.known is not None:
                    for d in devs:
                        if d["id"] not in self.known:
                            self.events.append({"t": "new", "dev": d})
                            if d["needs_driver"] and self.auto() and not self.busy:
                                threading.Thread(target=self._install, args=([d],), daemon=True).start()
                self.known = ids
            except Exception:
                pass
            time.sleep(self.every)

    def auto(self):
        try:
            return (self.app.store.setting("devices", {}) or {}).get("auto", True)
        except Exception:
            return True

    def _install(self, devs):
        self.busy = True
        try:
            url = ""
            try:
                import sync_client
                url = sync_client._cfg(self.app.store).get("url", "")
            except Exception:
                pass
            r = install(devs, url)
            self.events.append({"t": "installed", "res": r, "plan": plan(scan(), printers())})
        finally:
            self.busy = False

    def take(self):
        ev, self.events = self.events, []
        return ev
