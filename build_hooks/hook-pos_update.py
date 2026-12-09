"""Put into the program more than it uses today, so later features arrive as plain updates from the server, never a new installer:
the whole Python standard library, and the device libraries (NFC card readers, scales on a serial port)."""
import sys
from PyInstaller.utils.hooks import collect_submodules

SKIP = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "lib2to3", "ensurepip", "venv", "distutils", "pydoc_data",
        "antigravity", "this", "curses", "readline", "fcntl", "grp", "pwd", "termios", "resource", "posix", "pty", "tty",
        "crypt", "spwd", "nis", "syslog", "ossaudiodev", "_curses", "_curses_panel", "_posixsubprocess", "_posixshmem"}
hiddenimports = []
for name in sorted(getattr(sys, "stdlib_module_names", ())):
    if name in SKIP or name.startswith("_"):
        continue
    try:
        hiddenimports += collect_submodules(name, filter=lambda m: ".test" not in m and ".tests" not in m)
    except Exception:
        hiddenimports.append(name)
for lib in ("smartcard", "serial", "qrcode", "barcode", "PIL"):
    try:
        hiddenimports += collect_submodules(lib)
    except Exception:
        pass
