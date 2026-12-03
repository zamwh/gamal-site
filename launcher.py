# -*- coding: utf-8 -*-
"""The shop program's launcher: the only part frozen into GamalAlmshrqi.exe. It never changes in a normal update.

The program's own code (app.py, core.py, the screens ui/ and site/ ...) is NOT inside the exe: it is a folder of plain files.
  - the copy that came with the installer:            <exe>/_internal/app_code   (release number in release.json)
  - copies that came from the server, one per release: %LOCALAPPDATA%/GamalAlmshrqi/code/r<N>
The launcher starts the newest good copy. A copy that fails to start, or crashes 3 times before it has run healthy for 90 seconds,
is marked bad and the previous copy is started instead, by itself, so a broken update can never stop the shop.
Only the standard library is used here."""
import importlib.abc
import importlib.machinery
import json
import os
import subprocess
import sys
import time
import traceback

LAUNCHER_VERSION = 2

if os.environ.get("GAMAL_NEVER_SET_THIS"):          # never true: only tells the exe builder which libraries to pack
    import app, web, admin, analytics, agent, core, media, pos_sync, staff_agent, telegram_bot, devices, sync_client, pos_update  # noqa

ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "GamalAlmshrqi")
CODE = os.path.join(ROOT, "code")
STATE = os.path.join(CODE, "state.json")
LOG = os.path.join(CODE, "launcher.log")


def bundled_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    d = os.path.join(base, "app_code")
    return d if os.path.isdir(d) else os.path.dirname(os.path.abspath(__file__))


def log(*a):
    try:
        os.makedirs(CODE, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    except Exception:
        pass


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    os.makedirs(CODE, exist_ok=True)
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def release_of(d):
    try:
        with open(os.path.join(d, "release.json"), encoding="utf-8") as f:
            return int(json.load(f).get("r", 0))
    except Exception:
        return 0


def complete(d):
    """Every file listed in the copy's release.json is there."""
    try:
        with open(os.path.join(d, "release.json"), encoding="utf-8") as f:
            files = json.load(f).get("files", [])
        return all(os.path.isfile(os.path.join(d, *x["path"].split("/"))) for x in files)
    except Exception:
        return False


def candidates(st):
    """Good copies, newest first: (release, folder)."""
    bad = set(st.get("bad", []))
    out = []
    b = bundled_dir()
    out.append((release_of(b), b))
    if os.path.isdir(CODE):
        for n in os.listdir(CODE):
            if n.startswith("r") and n[1:].isdigit():
                d = os.path.join(CODE, n)
                r = int(n[1:])
                if r not in bad and complete(d) and r <= int(st.get("max_r", 10 ** 9)):
                    out.append((r, d))
    out.sort(key=lambda x: -x[0])
    return out


def choose():
    st = load_state()
    cands = candidates(st)
    r, d = cands[0]
    t = st.get("trial") or {}
    if t.get("r") == r and not t.get("healthy"):
        t["boots"] = t.get("boots", 0) + 1
        if t["boots"] > 3:                                   # crashing again and again: this copy is bad
            mark_bad(st, r, "توقف قبل ما يكمل 90 ثانية، 3 مرات")
            return choose()
    elif t.get("r") != r:
        t = {"r": r, "boots": 1, "healthy": False, "since": time.time()}
    st["trial"] = t
    st["current"] = r
    save_state(st)
    return r, d


def mark_bad(st, r, why):
    if r == release_of(bundled_dir()):
        return                                               # the installer's own copy is the last resort, never removed
    st.setdefault("bad", [])
    if r not in st["bad"]:
        st["bad"].append(r)
    st["rolled_back"] = {"r": r, "why": why, "ts": time.time(), "told": False}
    st["trial"] = {}
    save_state(st)
    log("rolled back r%s:" % r, why)


class CodeFirst(importlib.abc.MetaPathFinder):
    """The program's modules are always taken from the chosen code folder, even if a copy is also packed inside the exe."""

    def __init__(self, paths):
        self.paths = paths

    def find_spec(self, name, path=None, target=None):
        if "." in name:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, self.paths)
        if spec is None or spec.origin in (None, "namespace"):   # folders like site/ or ui/ are not modules
            return None
        return spec


def restart():
    exe = sys.executable
    args = [exe] + ([] if getattr(sys, "frozen", False) else [os.path.abspath(__file__)])
    subprocess.Popen(args, close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    os._exit(0)


def main():
    r, d = choose()
    paths = [d, os.path.join(d, "lib")]
    sys.path[:0] = paths
    sys.meta_path.insert(0, CodeFirst(paths))
    os.environ["GAMAL_CODE_DIR"] = d
    os.environ["GAMAL_CODE_R"] = str(r)
    os.environ["GAMAL_LAUNCHER"] = str(LAUNCHER_VERSION)
    log("start r%s from %s" % (r, d))
    try:
        import app as program
        program.main()
    except SystemExit:
        raise
    except BaseException:
        log("crash r%s:\n%s" % (r, traceback.format_exc()))
        st = load_state()
        if r != release_of(bundled_dir()):
            mark_bad(st, r, "ما اشتغل: " + traceback.format_exc().strip().splitlines()[-1][:200])
            restart()
        raise


if __name__ == "__main__":
    main()
