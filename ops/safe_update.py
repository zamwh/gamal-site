#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Safe update of the server, run every minute by the system (installed once by install_updater.sh).

  1. asks GitHub whether there is a newer version (nothing to do most minutes),
  2. unpacks it ASIDE (never over the running site) and checks it there: every file compiles, the code-safety test passes,
     and a test copy of the site starts on a spare port with a copy of the data and answers,
  3. only then puts it in place and restarts the site,
  4. watches the live site for a minute: if it does not answer, puts the previous version back and restarts again.
A version that failed is never tried again (until a newer one comes). The result is written to data/update_status.json;
the guard tells the owner on Telegram. Only the standard library is used."""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import io
import time
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO, "data")
NEXT = "/tmp/gamal_next"
SERVICE = "gamal-site"
STATUS = os.path.join(DATA, "update_status.json")
BAD = os.path.join(DATA, "update_bad.json")
LOG = os.path.join(DATA, "update.log")
SMOKE_PORT = 8096


def log(*a):
    os.makedirs(DATA, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    try:
        if os.path.getsize(LOG) > 2_000_000:
            os.replace(LOG, LOG + ".1")
    except OSError:
        pass


def git(*args, check=True, cwd=REPO):
    r = subprocess.run(["git", "-c", "safe.directory=*"] + list(args), cwd=cwd, capture_output=True, text=True, timeout=180)
    if check and r.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(args), r.stderr.strip()[-300:]))
    return r.stdout.strip()


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, obj):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)
    owner(path)


def owner(path):
    """Files written by this root job belong to the user that runs the site."""
    try:
        st = os.stat(REPO)
        os.chown(path, st.st_uid, st.st_gid)
    except Exception:
        pass


def status(result, commit, msg):
    save(STATUS, {"ts": time.time(), "result": result, "commit": commit[:10], "msg": msg[:600]})
    log(result, commit[:10], msg)


def service_args():
    """--mode / --port of the running site, read from its service file."""
    if os.environ.get("GAMAL_UPD_PORT"):                  # tests only
        return "demo", int(os.environ["GAMAL_UPD_PORT"])
    mode, port = "demo", 8095
    try:
        txt = open("/etc/systemd/system/%s.service" % SERVICE, encoding="utf-8").read()
        m = re.search(r"--mode\s+(\w+)", txt)
        mode = m.group(1) if m else mode
        m = re.search(r"--port\s+(\d+)", txt)
        port = int(m.group(1)) if m else port
    except Exception:
        pass
    return mode, port


def answers(port, wait):
    end = time.time() + wait
    while time.time() < end:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/site" % port, timeout=8) as r:
                if r.status == 200 and "prices" in json.loads(r.read() or b"{}"):
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def check_aside(commit, mode):
    """Unpack the new version in NEXT and test it there. Returns '' when good, else the reason."""
    shutil.rmtree(NEXT, ignore_errors=True)
    os.makedirs(NEXT)
    raw = subprocess.run(["git", "-c", "safe.directory=*", "archive", commit], cwd=REPO, capture_output=True, timeout=180).stdout
    tarfile.open(fileobj=io.BytesIO(raw)).extractall(NEXT)
    r = subprocess.run([sys.executable, "-m", "compileall", "-q", "-x", r"(tests|preview|docs)/", NEXT], capture_output=True, text=True, timeout=300)
    if r.returncode:
        return "ملف فيه خطأ كتابة: " + (r.stdout + r.stderr)[-300:]
    for t in ("lint_test.py",):
        p = os.path.join(NEXT, "tests", t)
        if os.path.exists(p):
            r = subprocess.run([sys.executable, p], cwd=NEXT, capture_output=True, text=True, timeout=300)
            if r.returncode or "FAIL" in r.stdout:
                return "فحص الكود فشل: " + (r.stdout + r.stderr)[-300:]
    # a test copy of the site with a copy of the data, on a spare port, with nothing running in the background
    nd = os.path.join(NEXT, "_data")
    os.makedirs(nd)
    for f in os.listdir(DATA):
        if f.endswith(".db") or f in ("tech",):
            src = os.path.join(DATA, f)
            if os.path.isfile(src):
                subprocess.run(["sqlite3", src, ".backup '%s'" % os.path.join(nd, f)], capture_output=True) if shutil.which("sqlite3") else shutil.copy2(src, nd)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen([sys.executable, "server.py", "--smoke", "--mode", mode, "--port", str(SMOKE_PORT), "--host", "127.0.0.1", "--data", nd],
                         cwd=NEXT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    try:
        ok = answers(SMOKE_PORT, 40)
    finally:
        p.terminate()
        try:
            out = p.communicate(timeout=10)[0].decode(errors="ignore")
        except Exception:
            p.kill()
            out = ""
    if not ok:
        return "نسخة التجربة ما اشتغلت: " + out[-300:]
    return ""


def restart():
    cmd = os.environ.get("GAMAL_UPD_RESTART")             # tests only
    subprocess.run(cmd if cmd else ["systemctl", "restart", SERVICE], shell=bool(cmd), capture_output=True, timeout=60)


def ensure_libs():
    """Dec 2026: the invoice pictures need Pillow. A server without it gets the system's own package, once an hour at most
    while it is missing (the updater already runs as root). Nothing else is ever installed here."""
    import importlib.util
    if importlib.util.find_spec("PIL") is not None or os.geteuid() != 0:
        return
    mark = os.path.join(DATA, "pil_try.json")
    if time.time() - load(mark, {}).get("t", 0) < 3600:
        return
    save(mark, {"t": time.time()})
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    r = subprocess.run(["apt-get", "install", "-y", "-q", "python3-pil"], capture_output=True, text=True, timeout=600, env=env)
    if r.returncode:
        subprocess.run(["apt-get", "update", "-q"], capture_output=True, timeout=600, env=env)
        r = subprocess.run(["apt-get", "install", "-y", "-q", "python3-pil"], capture_output=True, text=True, timeout=600, env=env)
    if r.returncode:                                      # no system package: the plain pip route
        r2 = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "Pillow"], capture_output=True, text=True, timeout=600, env=env)
        if r2.returncode:
            r2 = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "Pillow"], capture_output=True, text=True, timeout=600, env=env)
        r = r2 if r2.returncode == 0 else r
    log("python3-pil", "installed" if r.returncode == 0 else "failed: " + (r.stdout + r.stderr)[-300:])


def main():
    os.makedirs(DATA, exist_ok=True)
    try:
        ensure_libs()
    except Exception as e:
        log("libs", e)
    lockf = open(os.path.join(DATA, "update.lock"), "w")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                            # the previous minute's run is still busy
    branch = git("rev-parse", "--abbrev-ref", "HEAD") or "main"
    git("fetch", "-q", "origin", branch)
    head, new = git("rev-parse", "HEAD"), git("rev-parse", "origin/" + branch)
    if head == new:
        return
    bad = load(BAD, [])
    if new in bad:
        return
    mode, port = service_args()
    why = check_aside(new, mode)
    if why:
        bad.append(new)
        save(BAD, bad[-50:])
        status("rejected", new, why)
        return
    git("reset", "-q", "--hard", new)                     # data/ is never part of git: untouched
    subprocess.run(["chown", "-R", "--reference=%s" % REPO, REPO], capture_output=True)
    restart()
    if answers(port, 60):
        status("updated", new, git("log", "-1", "--format=%s", new)[:200])
        shutil.rmtree(NEXT, ignore_errors=True)
        return
    git("reset", "-q", "--hard", head)                    # the live site did not come back: the previous version again
    subprocess.run(["chown", "-R", "--reference=%s" % REPO, REPO], capture_output=True)
    restart()
    bad.append(new)
    save(BAD, bad[-50:])
    status("rolled_back", new, "الموقع ما رجع يشتغل بعد التحديث، رجعت النسخة السابقة" + (" وهي شغالة ✅" if answers(port, 60) else " (وما زال ما يرد!)"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("error", e)
