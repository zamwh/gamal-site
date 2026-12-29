"""A Windows without WebView2 gets a clear message and is repaired, never a broken window (engine.py). The real thing is tried on Windows by .github/try_installer.ps1."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
import engine, pos_update
ok = n = 0
def check(name, c):
    global ok, n
    n += 1; ok += bool(c); print(("ok   " if c else "FAIL ") + name)
check("1 not Windows: nothing to do", engine.ready())
class OS:                                   # only engine.py sees Windows
    name = "nt"; path = os.path
engine.os = OS
said, ran, opened, there = [], [], [], [False]
engine._say = lambda t, cancel=True: (said.append(t), answer[0])[1]
class SP:
    @staticmethod
    def run(a, timeout=0): ran.append(a); there[0] = works[0]
    @staticmethod
    def Popen(a, **k): opened.append(a)
engine.subprocess = SP; engine._there = lambda: there[0]; engine._setup = lambda: setup[0]
import webbrowser; webbrowser.open = lambda u: opened.append(u)
def go(good=False, t=False, s="x.exe", w=True, a=True):
    global answer, works, setup
    said.clear(); ran.clear(); opened.clear(); there[0] = t; answer, works, setup = [a], [w], [s]; engine._good = lambda: good
    pos_update._save_state({"trial": {"r": 5, "boots": 3}}); return engine.ready()
check("2 it is there: opens at once, no word said", go(good=True) and not said)
check("3 missing: asked, installed, opened again by itself", not go() and said == [engine.ASK] and ran == [["x.exe", "/install"]] and len(opened) == 1 and opened[0][0] == sys.executable)
check("4 a good release is not taken back because of it", pos_update._state()["trial"]["boots"] == 0)
check("5 no internet: said plainly, and Microsoft's page", not go(w=False) and said == [engine.ASK, engine.FAILED] and opened == [engine.PAGE])
check("6 he closed the message: nothing is installed", not go(a=False) and not ran and not opened)
check("7 an old installer without the file: the page", not go(s="") and said == [engine.FAILED] and not ran)
check("8 an old Windows: told to update it", not go(t=True) and said == [engine.OLD] and not ran)
print("%d/%d passed" % (ok, n)); sys.exit(ok != n)
