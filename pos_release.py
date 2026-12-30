# -*- coding: utf-8 -*-
"""Releases of the shop program, made and served by the server.

Every time the program's files on the server change (an update from GitHub, or a patch by the smart technician), a new numbered release is frozen
into data/updates/releases/r<N>/ (a copy of the files + manifest.json listing every file with its size and fingerprint). Branches ask which release
they should run, then fetch only the files that differ from theirs, in small pieces, and can resume after a cut.

Which release a branch gets: by default the newest, for every branch (fully automatic). From Telegram the owner can pause, try a release on one
branch first, or send everybody back to an earlier release.
A full installer (only needed when the frozen launcher or the libraries change) is kept beside the releases and served the same way."""
import hashlib
import json
import os
import shutil
import threading
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CHUNK = 256 * 1024
PIECE = 24 * 1024                  # what a shop asks for at a time: some lines cut longer answers, and then nothing of them is kept by programs before r115
KEEP = 5
ROOT_SKIP = {"server.py", "launcher.py"}          # only these are never run inside the shop program (the launcher is frozen in the exe)
DIRS = ("ui", "site", "assets", "skills")
SKIP_EXT = (".wasm", ".pyc", ".db", ".log", ".zip", ".exe", ".mp4", ".mov", ".psd", ".tmp", ".part")
_lock = threading.RLock()
_cache = {}                     # path -> (mtime, size, sha)


def code_files(base=BASE):
    """The program's files, relative paths with '/'. Server-only helpers are left out (they are never run by a branch)."""
    out = []
    for f in sorted(os.listdir(base)):
        p = os.path.join(base, f)
        if f.endswith(".py") and os.path.isfile(p) and f not in ROOT_SKIP and not f.startswith("_"):
            out.append(f)
    for d in DIRS:
        top = os.path.join(base, d)
        for root, dirs, files in os.walk(top):
            dirs[:] = sorted(x for x in dirs if x not in ("__pycache__", "preview", "uploads", "media"))
            for f in sorted(files):
                if f.endswith(SKIP_EXT) or f.startswith("."):
                    continue
                out.append(os.path.relpath(os.path.join(root, f), base).replace(os.sep, "/"))
    lib = os.path.join(base, "pos_lib")                    # pure-python libraries a release may bring with it
    if os.path.isdir(lib):
        for root, dirs, files in os.walk(lib):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            for f in files:
                if not f.endswith(".pyc"):
                    rel = os.path.relpath(os.path.join(root, f), lib).replace(os.sep, "/")
                    out.append("lib/" + rel)
    return out


def _src(base, rel):
    if rel.startswith("lib/"):
        return os.path.join(base, "pos_lib", *rel[4:].split("/"))
    return os.path.join(base, *rel.split("/"))


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def scan(base=BASE):
    """[{path, size, sha}] for the program as it is on disk now (fingerprints cached by time and size)."""
    out = []
    for rel in code_files(base):
        p = _src(base, rel)
        st = os.stat(p)
        c = _cache.get(p)
        if not c or c[0] != st.st_mtime or c[1] != st.st_size:
            c = (st.st_mtime, st.st_size, sha_file(p))
            _cache[p] = c
        out.append({"path": rel, "size": st.st_size, "sha": c[2]})
    return out


def fingerprint(files):
    return hashlib.sha256(json.dumps([[f["path"], f["sha"]] for f in files]).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- the frozen releases
def rdir(data):
    d = os.path.join(data, "updates", "releases")
    os.makedirs(d, exist_ok=True)
    return d


def releases(data):
    d = rdir(data)
    return sorted(int(n[1:]) for n in os.listdir(d) if n.startswith("r") and n[1:].isdigit() and os.path.isfile(os.path.join(d, n, "release.json")))


def manifest(data, r):
    with open(os.path.join(rdir(data), "r%d" % r, "release.json"), encoding="utf-8") as f:
        return json.load(f)


def latest(data):
    rs = releases(data)
    return rs[-1] if rs else 0


def refresh(data, base=BASE, note=""):
    """Freeze a new release when the program's files changed. Returns the new release number, or 0 when nothing changed."""
    with _lock:
        files = scan(base)
        fp = fingerprint(files)
        last = latest(data)
        if last and manifest(data, last).get("fp") == fp:
            return 0
        r = last + 1
        tmp = os.path.join(rdir(data), ".r%d.tmp" % r)
        shutil.rmtree(tmp, ignore_errors=True)
        for f in files:
            dst = os.path.join(tmp, *f["path"].split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(_src(base, f["path"]), dst)
            if sha_file(dst) != f["sha"]:                    # changed while copying: try again next round
                shutil.rmtree(tmp, ignore_errors=True)
                return 0
        man = {"r": r, "fp": fp, "ts": time.time(), "note": note[:200], "files": files, "size": sum(f["size"] for f in files)}
        with open(os.path.join(tmp, "release.json"), "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(rdir(data), "r%d" % r))
        for old in releases(data)[:-KEEP]:
            if old not in _pinned(data):
                shutil.rmtree(os.path.join(rdir(data), "r%d" % old), ignore_errors=True)
        return r


def stage_bundle(dst, data=None, base=BASE):
    """Used when building the installer: the program's files + release.json into `dst` (the installer's own copy)."""
    files = scan(base)
    shutil.rmtree(dst, ignore_errors=True)
    for f in files:
        p = os.path.join(dst, *f["path"].split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        shutil.copy2(_src(base, f["path"]), p)
    r = int(os.environ.get("GAMAL_RELEASE", "0") or 0)
    with open(os.path.join(dst, "release.json"), "w", encoding="utf-8") as f:
        json.dump({"r": r, "fp": fingerprint(files), "files": files}, f, ensure_ascii=False)


# ---------------------------------------------------------------- who gets what (the owner's controls)
def policy(store):
    """mode: auto (everybody gets the newest) | pilot (one branch tries pilot_r, the rest stay on base_r) | hold (everybody on hold_r)."""
    return dict({"mode": "auto"}, **(store.setting("pos_update", {}) or {}))


def _pinned(data):
    try:
        with open(os.path.join(data, "updates", "pinned.json"), encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def set_policy(store, data, **kw):
    p = dict({"mode": "auto"}, **kw)
    store.set_setting("pos_update", p)
    os.makedirs(os.path.join(data, "updates"), exist_ok=True)
    with open(os.path.join(data, "updates", "pinned.json"), "w", encoding="utf-8") as f:
        json.dump(sorted({int(p[k]) for k in ("pilot_r", "base_r", "hold_r") if p.get(k)}), f)
    return p


def target(store, data, branch):
    """The release this branch should run."""
    rs = releases(data)
    if not rs:
        return 0
    p = policy(store)
    ok = lambda r: r if r in rs else rs[-1]
    if p["mode"] == "hold" and p.get("hold_r"):
        return ok(p["hold_r"])
    if p["mode"] == "pilot" and p.get("pilot_r"):
        return ok(p["pilot_r"]) if str(p.get("pilot_branch")) == str(branch) else ok(p.get("base_r") or p["pilot_r"])
    return rs[-1]


def report(store, branch, d):
    """A branch says what it runs and how its update went."""
    st = store.setting("pos_branches", {}) or {}
    old = st.get(str(branch), {})
    row = {"r": int(d.get("r") or 0), "status": str(d.get("status") or "")[:40], "note": str(d.get("note") or "")[:300],
           "launcher": int(d.get("launcher") or 0), "seen": time.time(), "name": str(d.get("name") or old.get("name") or "")[:60]}
    st[str(branch)] = row
    store.set_setting("pos_branches", st)
    return old, row


# ---------------------------------------------------------------- serving pieces of files
def listing(data, r):
    """The release's own list of files, to be fetched in pieces like any file (it is the longest answer of all)."""
    p = os.path.join(rdir(data), "r%d" % r, "release.json")
    return {"size": os.path.getsize(p), "sha": sha_file(p)}


def piece(data, r, rel, off, n):
    man = manifest(data, r)
    if rel != "release.json" and not any(f["path"] == rel for f in man["files"]):
        raise ValueError("ملف غير موجود في هذا الإصدار")
    p = os.path.join(rdir(data), "r%d" % r, *rel.split("/"))
    n = max(1, min(int(n or CHUNK), 1024 * 1024))
    with open(p, "rb") as f:
        f.seek(max(0, int(off or 0)))
        return f.read(n)


# ---------------------------------------------------------------- the full installer (big updates)
def installer_info(data):
    try:
        with open(os.path.join(data, "updates", "installer", "info.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def installer_piece(data, off, n):
    info = installer_info(data)
    if not info:
        raise ValueError("ما فيه برنامج تثبيت على السيرفر")
    n = max(1, min(int(n or CHUNK), 1024 * 1024))
    with open(os.path.join(data, "updates", "installer", info["file"]), "rb") as f:
        f.seek(max(0, int(off or 0)))
        return f.read(n)


def fetch_installer(data, repo="zamwh/gamal-site", launcher=0, progress=None, token=""):
    """Download the newest installer from the GitHub releases into the server, in pieces, resuming a cut download. Returns info."""
    hd = {"Accept": "application/vnd.github+json", "User-Agent": "gamal"}
    if token:
        hd["Authorization"] = "Bearer " + token
    req = urllib.request.Request("https://api.github.com/repos/%s/releases?per_page=10" % repo, headers=hd)
    with urllib.request.urlopen(req, timeout=30) as r:
        rels = [x for x in json.loads(r.read()) if str(x.get("tag_name", "")).startswith("pos-") and not x.get("draft")]
    if not rels:
        raise RuntimeError("ما فيه إصدار لبرنامج المحل في GitHub")
    rel = rels[0]
    asset = next((a for a in rel.get("assets", []) if a["name"].lower().endswith(".exe")), None)
    if not asset:
        raise RuntimeError("آخر إصدار في GitHub ما فيه برنامج تثبيت")
    tag = rel.get("tag_name", "")
    old = installer_info(data)
    if old.get("tag") == tag:
        return old
    d = os.path.join(data, "updates", "installer")
    os.makedirs(d, exist_ok=True)
    part = os.path.join(d, "dl.part")
    size = int(asset["size"])
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > size:
        os.remove(part)
        have = 0
    while have < size:
        h2 = {"Range": "bytes=%d-%d" % (have, min(size, have + 4 * CHUNK) - 1), "User-Agent": "gamal"}
        if token:
            h2.update({"Authorization": "Bearer " + token, "Accept": "application/octet-stream"})
        req = urllib.request.Request(asset["url"] if token else asset["browser_download_url"], headers=h2)
        with urllib.request.urlopen(req, timeout=60) as r:
            b = r.read()
        if not b:
            raise RuntimeError("التحميل انقطع")
        with open(part, "ab") as f:
            f.write(b)
        have += len(b)
        if progress:
            progress(have, size)
    name = "setup_%s.exe" % "".join(c for c in tag if c.isalnum() or c in "._-")
    os.replace(part, os.path.join(d, name))
    import re
    m = re.search(r"-L(\d+)", tag)
    info = {"tag": tag, "file": name, "size": size, "sha": sha_file(os.path.join(d, name)), "launcher": int(m.group(1)) if m else int(launcher or 0), "ts": time.time()}
    for f in os.listdir(d):
        if f.endswith(".exe") and f != name:
            os.remove(os.path.join(d, f))
    with open(os.path.join(d, "info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f)
    return info
