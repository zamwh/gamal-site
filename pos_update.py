# -*- coding: utf-8 -*-
"""The shop program updates itself from the server, with nobody in the shop touching anything.

Every minute it asks the server which release it should run (same address and branch key as the sales sync; before linking, the shop's site with no key). When that differs from what it
runs, it builds the new copy beside the current one: files that did not change are copied locally, the others are downloaded in small pieces
(256 KB) that resume after a cut, and every file is checked against its fingerprint. The switch happens when the program is idle for 15
minutes (never in the middle of a sale) or at the next start. The launcher undoes a copy that does not start by itself.

A full installer (rare: only when the launcher or the libraries change) comes the same way and is run silently when the program is idle."""
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "GamalAlmshrqi")
CODE = os.path.join(ROOT, "code")
STATE = os.path.join(CODE, "state.json")
EVERY = 60                # ask the server every minute (a tiny request)
IDLE = 900
HEALTHY_AFTER = 90


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(st):
    os.makedirs(CODE, exist_ok=True)
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def running_r():
    return int(os.environ.get("GAMAL_CODE_R") or 0)


def launcher_version():
    return int(os.environ.get("GAMAL_LAUNCHER") or 0)


class Updater:
    WAITS = (1, 2, 4, 8)               # a shop's line that cuts: asked again after these seconds

    def __init__(self, app, post=None):
        self.app = app
        self.post = post or self._post
        self.status = "idle"
        self.code = ""                 # why the last «إحضار التحديثات» failed, short enough to read in a photo
        self.ready = None              # "code" | "installer" when something waits for an idle moment
        self.started = time.time()
        self._lk = threading.Lock()     # one check at a time: the minute loop and the «إحضار التحديثات» button

    # ---------------------------------------------------------------- talking to the server
    def _cfg(self):
        import sync_client
        with self.app.lock:
            c = sync_client._cfg(self.app.store)
        import core
        # not linked to the server yet (a fresh install, the demo): updates still come from the shop's own site
        return (c.get("url") or core.SITE_DEFAULT).rstrip("/"), c.get("key") or ""

    def _post(self, path, body, raw=False):
        url, key = self._cfg()
        data = json.dumps(dict(body, key=key)).encode()
        for wait in self.WAITS + (None,):
            got = b""
            try:
                req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    size = int(r.headers.get("Content-Length") or 0)
                    while True:
                        b = r.read1(65536)
                        if not b:
                            break
                        got += b
                if len(got) < size:
                    raise http.client.IncompleteRead(got, size - len(got))
                return got if raw else json.loads(got)
            except (OSError, ValueError, http.client.HTTPException) as e:
                if raw and got:
                    return got                          # the line was cut: what arrived is kept and the rest is asked for from there
                if wait is None or (isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429):
                    raise
            time.sleep(wait)

    def report(self, status, note=""):
        try:
            name = ""
            try:
                with self.app.lock:
                    name = self.app.store.setting("shop_name", "") or ""
            except Exception:
                pass
            self.post("/api/pos/update/report", {"r": running_r(), "status": status, "note": note[:300], "launcher": launcher_version(), "name": name})
        except Exception:
            pass

    # ---------------------------------------------------------------- health, told to the launcher
    def mark_healthy(self):
        st = _state()
        t = st.get("trial") or {}
        newly = t.get("r") == running_r() and not t.get("healthy")
        if t.get("r") == running_r():
            t["healthy"] = True
            st["trial"] = t
        rb = st.get("rolled_back") or {}
        if rb and not rb.get("told"):
            rb["told"] = True
            st["rolled_back"] = rb
            _save_state(st)
            self.report("rolled_back", "الإصدار %s ما اشتغل: %s" % (rb.get("r"), rb.get("why", "")))
            return
        _save_state(st)
        if newly and st.get("last_told") != running_r():
            st["last_told"] = running_r()
            _save_state(st)
            self.report("installer" if st.get("installer_running") else ("installed" if running_r() == 0 else "updated"))
            st.pop("installer_running", None)
            _save_state(st)

    # ---------------------------------------------------------------- one round
    def check_once(self):
        url, key = self._cfg()
        if not url:
            return "not_linked"
        if not launcher_version():
            return "not_launcher"                       # started from the source code (development): never touch files
        man = self.post("/api/pos/update/manifest", {"r": running_r(), "launcher": launcher_version(), "small": 1})
        inst = man.get("installer") or {}
        if inst.get("launcher", 0) > launcher_version() and inst.get("sha"):
            if self._get_installer(inst):
                self.ready = "installer"
                return "installer_ready"
        tgt = int(man.get("r") or 0)
        if not tgt:
            return "no_release"
        st = _state()
        if tgt == running_r():
            if st.get("max_r") != tgt:
                st["max_r"] = tgt
                _save_state(st)
            return "up_to_date"
        if tgt in st.get("bad", []):
            return "bad_release"
        self.status = "downloading"
        chunk = int(man.get("chunk") or 262144)
        files = man.get("files")
        if files is None:                                # the list of files comes in pieces too: it is longer than some lines let through
            p = os.path.join(CODE, "list%d.json" % tgt)
            os.makedirs(CODE, exist_ok=True)
            self._download(lambda off, n: self.post("/api/pos/update/piece", {"r": tgt, "path": "release.json", "off": off, "n": n}, raw=True),
                           p, man["list"]["size"], man["list"]["sha"], chunk)
            with open(p, encoding="utf-8") as fh:
                files = json.load(fh)["files"]
            os.remove(p)
        self._build(tgt, files, chunk)
        st = _state()
        st["max_r"] = tgt
        _save_state(st)
        self.status = "ready"
        self.ready = "code"
        return "ready"

    def _build(self, r, files, chunk):
        dst = os.path.join(CODE, "r%d" % r)
        cur = os.environ.get("GAMAL_CODE_DIR") or ""
        os.makedirs(dst, exist_ok=True)
        rel = os.path.join(dst, "release.json")
        if os.path.exists(rel):
            os.remove(rel)                               # the launcher only trusts a copy whose release.json is written last
        for f in files:
            p = os.path.join(dst, *f["path"].split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if os.path.isfile(p) and os.path.getsize(p) == f["size"] and _sha(p) == f["sha"]:
                continue
            src = os.path.join(cur, *f["path"].split("/")) if cur else ""
            if src and os.path.isfile(src) and os.path.getsize(src) == f["size"] and _sha(src) == f["sha"]:
                shutil.copy2(src, p)
                continue
            self._download(lambda off, n, path=f["path"]: self.post("/api/pos/update/piece", {"r": r, "path": path, "off": off, "n": n}, raw=True),
                           p, f["size"], f["sha"], chunk)
        with open(rel + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"r": r, "files": files}, fh, ensure_ascii=False)
        os.replace(rel + ".tmp", rel)

    @staticmethod
    def _download(get, path, size, sha, chunk):
        part = path + ".part"
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have > size:
            os.remove(part)
            have = 0
        while have < size:
            b = get(have, min(chunk, size - have))
            if not b:
                raise IOError("انقطع التحميل")
            with open(part, "ab") as fh:
                fh.write(b)
            have += len(b)
        if _sha(part) != sha:
            os.remove(part)                              # a damaged file is thrown away and fetched again next round
            raise IOError("ملف وصل تالف: " + os.path.basename(path))
        os.replace(part, path)

    def _get_installer(self, inst):
        st = _state()
        tries = st.get("installer_tries", {})
        if tries.get(inst.get("tag", ""), 0) >= 2:
            return False                                 # tried twice and the launcher did not change: stop trying
        d = os.path.join(ROOT, "installer")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "setup.exe")
        if not (os.path.isfile(p) and os.path.getsize(p) == inst["size"] and _sha(p) == inst["sha"]):
            self.status = "downloading installer"
            self._download(lambda off, n: self.post("/api/pos/update/installer", {"off": off, "n": n}, raw=True), p, inst["size"], inst["sha"], 262144)
        self.installer = (p, inst.get("tag", ""))
        return True

    # ---------------------------------------------------------------- switching when the shop is quiet
    def idle(self):
        last = getattr(self.app, "last_activity", self.started)
        h = time.localtime().tm_hour
        return time.time() - last > IDLE or 2 <= h < 5          # quiet, or the middle of the night (the shop is closed)

    def apply(self):
        if self.ready == "installer":
            p, tag = self.installer
            st = _state()
            st.setdefault("installer_tries", {})[tag] = st.get("installer_tries", {}).get(tag, 0) + 1
            st["installer_running"] = True
            _save_state(st)
            subprocess.Popen([p, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"], close_fds=True,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            os._exit(0)
        if self.ready == "code":
            exe = sys.executable
            subprocess.Popen([exe] + sys.argv[1:] if getattr(sys, "frozen", False) else [exe] + sys.argv, close_fds=True,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            os._exit(0)

    def loop(self):
        time.sleep(HEALTHY_AFTER)
        try:
            self.mark_healthy()
        except Exception as e:
            print("update health:", e, flush=True)
        while True:
            try:
                with self._lk:
                    if self.ready is None:
                        self.check_once()
            except Exception as e:
                self.status = "error: %s" % str(e)[:100]
                print("update:", e, flush=True)
            if self.ready and self.idle():
                self.apply()
            time.sleep(60 if self.ready else EVERY)

    def check_now(self):
        """The login screen's «إحضار التحديثات الآن»: ask the server now and download what is new (waits for a check
        already running). 'ready' / 'installer_ready' mean the caller may switch at once (apply)."""
        with self._lk:
            if self.ready:
                return "installer_ready" if self.ready == "installer" else "ready"
            self.code = ""
            try:
                return self.check_once()
            except Exception as e:
                import net_trust
                self.status = "error: %s" % str(e)[:100]
                res, self.code = net_trust.why(e)
                print("update now:", self.code, e, flush=True)
                return res

    def start(self):
        threading.Thread(target=self.loop, daemon=True, name="pos-update").start()
        return self
