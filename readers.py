"""Two QR readers in one stocktake (Dec 2026): which reader read this label?

A reader types like a keyboard, and the browser window sees all keyboards as one. Windows itself knows them apart («raw input» gives
the device with every key), so while the stocktake screen is open this listens beside it and hands the screen each label with its
reader's number: the first to read, the second... Nothing is kept: keys are looked at only while the stocktake screen is waiting and
our own window is in front, and only texts that look like a shop label are handed over. If Windows refuses, or anything here fails,
the screen goes on alone as before (it reads the keys itself)."""
import collections
import re
import sys
import threading
import time

LABEL = re.compile(r"^HTTPS?://[A-Z0-9.-]+/[PC]/[A-Z]{1,4}\d{6}$")
# the keys' places (not their letters), so an Arabic keyboard layout changes nothing
KEYS = dict(zip(range(0x02, 0x0C), "1234567890"))
KEYS.update(zip(range(0x10, 0x1A), "QWERTYUIOP"))
KEYS.update(zip(range(0x1E, 0x27), "ASDFGHJKL"))
KEYS.update(zip(range(0x2C, 0x33), "ZXCVBNM"))
KEYS.update({0x0C: "-", 0x27: ":", 0x34: ".", 0x35: "/"})
PAD = dict(zip((0x52, 0x4F, 0x50, 0x51, 0x4B, 0x4C, 0x4D, 0x47, 0x48, 0x49), "0123456789"))
ENTER = 0x1C


class Desk:
    """The labels of each reader, put together key by key."""
    def __init__(self, clock=time.monotonic):
        self.clock, self.buf, self.t, self.out = clock, {}, {}, collections.deque(maxlen=200)
        self.ids = {}                                  # Windows' device -> 1, 2, ... in the order they first read a label
        self.cv = threading.Condition()

    def key(self, dev, make, flags):
        if flags & 1:                                  # the key coming up
            return
        now = self.clock()
        with self.cv:
            if now - self.t.get(dev, 0) > 2.5:
                self.buf[dev] = ""
            self.t[dev] = now
            if make == ENTER:
                self._end(dev)
                return
            ch = KEYS.get(make) or ("" if flags & 2 else PAD.get(make, ""))
            if ch and (not flags & 2 or ch == "/"):
                self.buf[dev] = (self.buf.get(dev, "") + ch)[-200:]

    def _end(self, dev):
        v, self.buf[dev] = self.buf.get(dev, ""), ""
        if "/" in v or ":" in v:                       # a label (also a cut one: the screen says «ما انقرأ كامل»); typed words are not ours
            n = self.ids.setdefault(dev, len(self.ids) + 1)
            self.out.append([n, v])
            self.cv.notify_all()

    def idle(self):
        """A label whose Enter never came."""
        now = self.clock()
        with self.cv:
            for dev, v in list(self.buf.items()):
                if v and now - self.t[dev] > .3 and LABEL.match(v):
                    self._end(dev)

    def clear(self):
        with self.cv:
            self.buf.clear()
            self.out.clear()

    def take(self, wait):
        end = time.monotonic() + wait
        while True:
            self.idle()
            with self.cv:
                if self.out:
                    r = list(self.out)
                    self.out.clear()
                    return r
                left = end - time.monotonic()
                if left <= 0:
                    return []
                self.cv.wait(min(left, .1))


class Listener:
    def __init__(self):
        self.desk, self.ok, self.waits, self.last, self.err = Desk(), None, 0, 0.0, ""
        self._start = threading.Lock()

    def wait(self, sec=6):
        """Called by the stocktake screen again and again: {"ok": bool, "labels": [[reader, text], ...]}."""
        if sys.platform != "win32":
            return {"ok": False, "labels": []}
        with self._start:
            if self.ok is None:
                ready = threading.Event()
                threading.Thread(target=self._run, args=(ready,), daemon=True, name="readers").start()
                ready.wait(5)
                self.ok = bool(self.ok)
        if not self.ok:
            return {"ok": False, "labels": [], "why": self.err}
        if time.monotonic() - self.last > 2 and not self.waits:
            self.desk.clear()
        self.waits += 1
        try:
            return {"ok": True, "labels": self.desk.take(sec)}
        finally:
            self.waits -= 1
            self.last = time.monotonic()

    def _run(self, ready):
        try:
            self._listen(ready)
        except Exception as e:
            self.err = "%s: %s" % (type(e).__name__, e)
            print("readers:", self.err, flush=True)
        self.ok = False
        ready.set()

    def _listen(self, ready):
        import ctypes as C
        import os
        from ctypes import wintypes as W
        u, k = C.WinDLL("user32", use_last_error=True), C.WinDLL("kernel32", use_last_error=True)
        LRESULT = C.c_ssize_t
        PROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

        class WNDCLASS(C.Structure):
            _fields_ = [("style", W.UINT), ("lpfnWndProc", PROC), ("cbClsExtra", C.c_int), ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE),
                        ("hIcon", W.HANDLE), ("hCursor", W.HANDLE), ("hbrBackground", W.HANDLE), ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR)]

        class RID(C.Structure):
            _fields_ = [("usUsagePage", W.USHORT), ("usUsage", W.USHORT), ("dwFlags", W.DWORD), ("hwndTarget", W.HWND)]

        class HEAD(C.Structure):
            _fields_ = [("dwType", W.DWORD), ("dwSize", W.DWORD), ("hDevice", W.HANDLE), ("wParam", W.WPARAM)]

        class KB(C.Structure):
            _fields_ = [("MakeCode", W.USHORT), ("Flags", W.USHORT), ("Reserved", W.USHORT), ("VKey", W.USHORT), ("Message", W.UINT), ("ExtraInformation", W.ULONG)]

        class RAW(C.Structure):
            _fields_ = [("h", HEAD), ("k", KB), ("pad", C.c_byte * 64)]
        k.GetModuleHandleW.argtypes, k.GetModuleHandleW.restype = [W.LPCWSTR], W.HMODULE
        u.RegisterClassW.argtypes, u.RegisterClassW.restype = [C.POINTER(WNDCLASS)], W.ATOM
        u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
        u.CreateWindowExW.restype = W.HWND
        u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = [W.HWND, W.UINT, W.WPARAM, W.LPARAM], LRESULT
        u.RegisterRawInputDevices.argtypes, u.RegisterRawInputDevices.restype = [C.POINTER(RID), W.UINT, W.UINT], W.BOOL
        u.GetRawInputData.argtypes, u.GetRawInputData.restype = [W.HANDLE, W.UINT, W.LPVOID, C.POINTER(W.UINT), W.UINT], W.UINT
        u.GetForegroundWindow.restype = W.HWND
        u.GetWindowThreadProcessId.argtypes, u.GetWindowThreadProcessId.restype = [W.HWND, C.POINTER(W.DWORD)], W.DWORD
        u.GetMessageW.argtypes, u.GetMessageW.restype = [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT], C.c_int
        u.DispatchMessageW.argtypes, u.DispatchMessageW.restype = [C.POINTER(W.MSG)], LRESULT
        me = os.getpid()

        def ours():
            pid = W.DWORD()
            h = u.GetForegroundWindow()
            return bool(h) and bool(u.GetWindowThreadProcessId(h, C.byref(pid))) and pid.value == me

        def proc(hwnd, msg, wp, lp):
            if msg == 0x00FF:                          # WM_INPUT
                try:
                    if (self.waits or time.monotonic() - self.last < 2) and ours():
                        r, n = RAW(), W.UINT(C.sizeof(RAW))
                        got = u.GetRawInputData(lp, 0x10000003, C.byref(r), C.byref(n), C.sizeof(HEAD))
                        if got not in (0, 0xFFFFFFFF) and r.h.dwType == 1:
                            self.desk.key(int(r.h.hDevice or 0), r.k.MakeCode, r.k.Flags)
                except Exception as e:
                    print("readers key:", e, flush=True)
            return u.DefWindowProcW(hwnd, msg, wp, lp)
        self._keep = cb = PROC(proc)
        inst = k.GetModuleHandleW(None)
        wc = WNDCLASS(lpfnWndProc=cb, hInstance=inst, lpszClassName="GamalReaders")
        if not u.RegisterClassW(C.byref(wc)):
            raise OSError("class %d" % C.get_last_error())
        hw = u.CreateWindowExW(0, "GamalReaders", "", 0, 0, 0, 0, 0, W.HWND(-3), None, inst, None)      # a window nobody sees (HWND_MESSAGE)
        if not hw:
            raise OSError("window %d" % C.get_last_error())
        rid = RID(1, 6, 0x100, hw)                     # keyboards; RIDEV_INPUTSINK: the keys go to the screen as well, as always
        if not u.RegisterRawInputDevices(C.byref(rid), 1, C.sizeof(RID)):
            raise OSError("register %d" % C.get_last_error())
        self.ok = True
        ready.set()
        m = W.MSG()
        while u.GetMessageW(C.byref(m), None, 0, 0) > 0:
            u.DispatchMessageW(C.byref(m))


ONE = Listener()
