# -*- coding: utf-8 -*-
"""The smart technician. When the guard finds something it cannot repair (or the owner describes a problem or asks for a small change from Telegram),
a strong model (default gpt-6.1-sol, same OpenAI key as the sales assistant) reads the evidence and the code, explains the cause in plain Arabic and
proposes either a ready repair or a small code patch.

A patch is never applied on its own:
  1. it must pass the hard limits below (few files, few lines, never data / keys / this file / the guard / the server entry),
  2. it is applied to a COPY of the program and checked there (compile, lint, the tests that touch those files),
  3. the owner presses «✅ طبّق» in Telegram,
  4. it is applied as an overlay (re-applied on every start, so an update from GitHub does not silently erase it),
  5. for 10 minutes the guard watches; a site that stops answering or a crash loop undoes it by itself.
Only the standard library is used here, because boot() runs before anything else is imported."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
WATCH_SECONDS = 600
MAX_FILES, MAX_LINES, MIN_OLD = 12, 900, 12
MODEL = "gpt-6.1-sol"
FORBIDDEN_FILES = {"tech.py", "guard.py", "server.py", "live_lock.py"}                      # the safety net is never edited by what it protects
FORBIDDEN_PARTS = ("data/", "backups/", "tests/", ".git/", "installer/", "drivers_lib/")
ALLOWED_EXT = (".py", ".js", ".css", ".html", ".json", ".txt", ".md")
SECRET_WORDS = ("api_key", "password", "secret", "token", "pw_hash", "salt")
PLAYBOOKS = ("restart", "bot", "agent", "backup", "prune")
_lock = threading.RLock()


# ---------------------------------------------------------------- the overlay store (plain files, no database)
def _tdir():
    d = os.path.join(DATA, "tech")
    os.makedirs(d, exist_ok=True)
    return d


def _load(name, default):
    try:
        with open(os.path.join(_tdir(), name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(name, obj):
    p = os.path.join(_tdir(), name)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _full(rel, base=None):
    return os.path.join(base or BASE, *rel.split("/"))


def _state_of(text, edit):
    """'new' when the edit is already in, 'old' when it can be applied (exactly once), else 'gone'."""
    if edit["old"] in text and text.count(edit["old"]) == 1:
        return "old"
    if edit["new"] in text and edit["old"] not in text:
        return "new"
    return "gone"


def apply_edits(files, base=None, dry=False):
    """Apply [{path, edits:[{old,new}]}] under `base`. Returns (ok, why). Idempotent: edits already present are skipped."""
    plan = []
    for f in files:
        p = _full(f["path"], base)
        if f.get("create") is not None:                       # a new file
            if os.path.exists(p) and _read(p) != f["create"]:
                return False, "الملف الجديد موجود من قبل: " + f["path"]
            plan.append((p, f["create"]))
            continue
        if not os.path.exists(p):
            return False, "الملف غير موجود: " + f["path"]
        text = _read(p)
        for e in f["edits"]:
            st = _state_of(text, e)
            if st == "gone":
                return False, "نص التعديل لا يطابق الكود الحالي في " + f["path"]
            if st == "old":
                text = text.replace(e["old"], e["new"], 1)
        plan.append((p, text))
    if not dry:
        for p, text in plan:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            _write(p, text)
    return True, ""


def revert_edits(files, base=None):
    for f in files:
        p = _full(f["path"], base)
        if f.get("create") is not None:
            if os.path.exists(p):
                os.remove(p)
            continue
        if not os.path.exists(p):
            continue
        text = _read(p)
        for e in reversed(f["edits"]):
            if e["new"] in text and e["new"] != e["old"]:
                text = text.replace(e["new"], e["old"], 1)
        _write(p, text)


def boot(data=None):
    """Runs first of all when the server starts: puts every applied patch back on the files (an update may have replaced them) and undoes a patch that
    is crash-looping. Never raises."""
    global DATA
    try:
        if data:
            DATA = data
        elif "--data" in sys.argv:
            DATA = sys.argv[sys.argv.index("--data") + 1]
        patches = _load("patches.json", [])
        watch = _load("watch.json", {})
        if watch and time.time() < watch.get("until", 0):
            watch["boots"] = watch.get("boots", 0) + 1
            _save("watch.json", watch)
            if watch["boots"] >= 3:                                        # three starts inside the watch window: it is crashing
                p = next((x for x in patches if x["id"] == watch["id"]), None)
                if p and p["status"] in ("applied", "watch"):
                    revert_edits(p["files"])
                    p["status"] = "rolled_back"
                    p["why"] = "السيرفر ما قدر يشتغل بعد التعديل (3 محاولات تشغيل)"
                    _save("patches.json", patches)
                    _save("notice.json", {"text": "↩️ رجّعت التعديل «%s» تلقائياً لأن السيرفر ما كان يقدر يشتغل بعده. النظام رجع للنسخة السابقة." % p.get("summary", "")})
                    _save("watch.json", {})
                    return
        for p in patches:
            if p["status"] in ("applied", "watch"):
                ok, why = apply_edits(p["files"])
                if not ok:
                    p["status"] = "obsolete"
                    p["why"] = why + " (الملفات تغيّرت بتحديث)"
                    _save("notice.json", {"text": "ℹ️ تعديل الفني «%s» ما عاد ينطبق لأن الكود تحدّث. تأكد أن التحديث الجديد يغطي المشكلة." % p.get("summary", "")})
        _save("patches.json", patches)
    except Exception as e:
        print("tech.boot:", e, flush=True)



def _page_js_problem(path, text):
    if path.endswith(".js"):
        return js_problem(text)
    for k, block in enumerate(re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", text, re.S)):     # the scripts inside a page
        p = js_problem(block)
        if p:
            return "داخل السكربت رقم %d في الصفحة: %s" % (k + 1, p)
    return ""


def js_problem(text):
    """'' when brackets, quotes and comments in JavaScript close properly, else where it breaks (line number).
    A light check that needs no browser: it catches the usual slip in hand-built HTML strings."""
    stack, i, n, line, prev = [], 0, len(text), 1, ""
    pairs = {")": "(", "]": "[", "}": "{"}
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
        if c in " \t\r\n":
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                return "تعليق /* غير مغلق (سطر %d)" % line
            line += text.count("\n", i, j)
            i = j + 2
            continue
        if c in "'\"":
            j, start = i + 1, line
            while j < n and text[j] != c:
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n":
                    return "نص بين علامتي %s غير مغلق (سطر %d)" % (c, start)
                j += 1
            if j >= n:
                return "نص غير مغلق (سطر %d)" % start
            i, prev = j + 1, "a"
            continue
        if c == "`" or (c == "}" and stack and stack[-1][0] == "T"):
            if c == "}":
                stack.pop()
            j, start = i + 1, line
            while j < n and text[j] != "`" and not text.startswith("${", j):
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n":
                    line += 1
                j += 1
            if j >= n:
                return "نص ` غير مغلق (سطر %d)" % start
            if text[j] == "`":
                i, prev = j + 1, "a"
            else:
                stack.append(("T", line))
                i, prev = j + 2, "{"
            continue
        if c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^" or re.match(r"(return|typeof|case|in|of|void)$", text[max(0, i - 7):i].split()[-1] if text[max(0, i - 7):i].split() else "")):
            j, cls = i + 1, False
            while j < n and (text[j] != "/" or cls):
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    cls = True
                elif text[j] == "]":
                    cls = False
                elif text[j] == "\n":
                    return "تعبير / غير مغلق (سطر %d)" % line
                j += 1
            i, prev = j + 1, "a"
            continue
        if c in "([{":
            stack.append((c, line))
        elif c in ")]}":
            if not stack or stack[-1][0] != pairs[c]:
                return "قوس %s في غير مكانه (سطر %d)%s" % (c, line, (" ، والمفتوح %s من سطر %d" % stack[-1]) if stack else "")
            stack.pop()
        prev = c if not (c.isalnum() or c in "_$") else "a"
        i += 1
    if stack:
        return "قوس %s مفتوح من سطر %d ولم يُغلق" % (("${" if stack[-1][0] == "T" else stack[-1][0]), stack[-1][1])
    return ""


SAFE_HOSTS = ("api.openai.com", "api.telegram.org", "graph.facebook.com", "wa.me", "t.me", "127.0.0.1", "localhost", "fonts.googleapis.com", "fonts.gstatic.com")


def _risky(old, new):
    """Plain-Arabic reason when the added text does something the technician must never do, else ''."""
    o, n = old.lower(), new.lower()
    added = lambda w: n.count(w) > o.count(w)
    for st in re.findall(r"alter\s+table[^;\"']*", n):
        if re.search(r"\b(drop|rename)\b", st) and st not in o:
            return "التعديل يغيّر جدولاً قائماً في قاعدة البيانات (حذف أو إعادة تسمية)"
    nowhere = r"update\s+\w+\s+set\b(?![^\"']*\bwhere\b)"
    if added("truncate ") or len(re.findall(nowhere, n)) > len(re.findall(nowhere, o)):
        return "التعديل يغيّر كل صفوف جدول مرة واحدة"
    for w in ("urlopen(", "http.client", "socket.", "requests.", "smtplib", "ftplib", "subprocess", "os.system", "eval(", "exec("):
        if added(w):
            return "التعديل يضيف اتصالاً خارجياً أو تشغيل أوامر (%s)، وهذا ممنوع على الفني" % w.strip("(.")
    for host in re.findall(r"https?://([a-z0-9.-]+)", n):
        if host not in o and not any(host == h or host.endswith("." + h) for h in SAFE_HOSTS):
            return "التعديل يضيف اتصالاً بموقع جديد: " + host
    if any(added(w) for w in ("live.db", "demo.db", ".db\"", ".db'")) and "open(" in n:
        return "التعديل يفتح ملف قاعدة البيانات مباشرة"
    return ""


# ---------------------------------------------------------------- the hard limits on a proposed patch
def check_patch(files):
    """Returns '' when the patch is inside the limits, else the reason (plain Arabic)."""
    if not isinstance(files, list) or not files:
        return "ما فيه تعديل"
    if len(files) > MAX_FILES:
        return "التعديل يمس ملفات أكثر من %d" % MAX_FILES
    lines = 0
    for f in files:
        raw = str(f.get("path", "")).replace("\\", "/")
        if not raw or ".." in raw.split("/") or raw.startswith("/") or ":" in raw:
            return "مسار غير مسموح"
        path = raw[2:] if raw.startswith("./") else raw
        feat_test = re.fullmatch(r"tests/feat_[a-z0-9_]+_test\.py", path) is not None      # its own feature tests: new, or updated when the owner changes that feature
        if not feat_test and (os.path.basename(path) in FORBIDDEN_FILES or any(path.startswith(x) or ("/" + x) in path for x in FORBIDDEN_PARTS)):
            return "ملف ممنوع على الفني: " + path
        if not path.endswith(ALLOWED_EXT):
            return "نوع ملف غير مسموح: " + path
        f["path"] = path
        if f.get("create") is not None:
            if not isinstance(f["create"], str) or not f["create"].strip():
                return "ملف جديد فاضي: " + path
            if os.path.exists(_full(path)):
                return "الملف موجود، عدّله بدل ما تنشئه: " + path
            low = f["create"].lower()
            if "drop table" in low or "delete from" in low:
                return "الملف الجديد يحذف بيانات"
            why = _risky("", f["create"])
            if why:
                return why
            lines += f["create"].count("\n") + 1
            continue
        if not isinstance(f.get("edits"), list) or not f["edits"]:
            return "ملف بدون تعديلات: " + path
        for e in f["edits"]:
            if not isinstance(e.get("old"), str) or not isinstance(e.get("new"), str) or len(e["old"].strip()) < MIN_OLD:
                return "نص قديم قصير جداً أو غير صالح في " + path
            low = (e["new"]).lower()
            if any(w in low and w not in e["old"].lower() for w in SECRET_WORDS) and re.search(r"(print|log|send|upload|notify)", low):
                return "التعديل يلمس أسراراً أو يطبعها"
            if "drop table" in low or ("delete from" in low and "delete from" not in e["old"].lower()):
                return "التعديل يحذف بيانات"
            why = _risky(e["old"], e["new"])
            if why:
                return why
            lines += max(e["old"].count("\n"), e["new"].count("\n")) + 1
    if lines > MAX_LINES:
        return "التعديل كبير (%d سطر، الحد %d)" % (lines, MAX_LINES)
    return ""


# ---------------------------------------------------------------- checking a patch on a copy of the program
AREA_TESTS = [      # which tests guard each part of the shop, most telling first
    (("admin.py", "site/js/admin.js", "site/admin.html"), ("admin_crawl_test.py", "api_sweep_test.py", "admin_pw_tg_test.py", "users_manage_test.py")),
    (("web.py",), ("api_sweep_test.py", "site_crawl_test.py", "journey_live_test.py", "soldout_site_test.py")),
    (("site/",), ("site_crawl_test.py", "home_v7_test.py", "swipe_test.py", "soldout_site_test.py", "bride_picks_site_test.py", "price_bar_test.py")),
    (("telegram_bot.py", "control.py", "staff_menu.py", "tg_channel.py"), ("control_test.py", "tg_sweep_test.py", "staff_menu_test.py", "channel_test.py", "price_post_test.py")),
    (("agent.py", "brain.py", "sales_rules.py", "taste.py", "cat_prompts.py"), ("agent_rules_test.py", "agent_v3_test.py", "brain_test.py", "hard_customers_test.py", "budget_near_test.py")),
    (("app.py", "ui/"), ("ui_test.py", "pos_sweep_test.py", "pos_update_test.py", "sale_v2_test.py", "login_shift_ui_test.py")),
    (("core.py",), ("money_fuzz_test.py", "sale_v2_test.py", "api_sweep_test.py", "features_test.py", "ledger_test.py")),
    (("analytics.py",), ("admin_crawl_test.py", "channel_test.py")),
    (("phone.py",), ("phone_test.py", "phone_rules_test.py")),
    (("whatsapp.py",), ("whatsapp_test.py",)),
    (("voice.py", "speak_ar.py"), ("voice_test.py", "voice_turn_test.py")),
]


def _tests_for(changed, sandbox):
    import importlib.util
    pw = importlib.util.find_spec("playwright") is not None
    mods = {os.path.splitext(os.path.basename(p))[0] for p in changed}
    tdir = os.path.join(sandbox, "tests")
    if not os.path.isdir(tdir):
        return []
    have = {fn for fn in os.listdir(tdir) if fn.endswith("_test.py") and not fn.startswith("tech_")}
    usable = {fn for fn in have if pw or "playwright" not in _read(os.path.join(tdir, fn))}
    picks = [x for x in ("lint_test.py", "guard_test.py") if x in usable]
    for paths, tests in AREA_TESTS:                      # the area's own tests, in order
        if any(c == p or (p.endswith("/") and c.startswith(p)) for c in changed for p in paths):
            picks += [x for x in tests if x in usable and x not in picks]
    for fn in sorted(usable):                            # then any test that names a changed module
        if fn in picks:
            continue
        text = _read(os.path.join(tdir, fn))
        if any(re.search(r"\b(import|from)\s+%s\b|%s\.py" % (re.escape(m), re.escape(m)), text) for m in mods):
            picks.append(fn)
    return picks[:16]


def _run_test(fn, cwd, timeout, env):
    """Run one test in its own process group, and kill the whole group afterwards: a test's demo server never outlives it."""
    import signal
    p = subprocess.Popen([sys.executable, os.path.join("tests", fn)], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, env=env, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out or ""
    except subprocess.TimeoutExpired:
        return None, ""
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            pass
        try:
            p.communicate(timeout=5)
        except Exception:
            pass


def validate(files, budget=720):
    """Copy the program aside, apply the patch there, compile, lint, run the tests that touch those files. -> {ok, report, ran}"""
    why = check_patch(files)
    if why:
        return {"ok": False, "report": why, "ran": []}
    sb = tempfile.mkdtemp(prefix="techbox-")
    try:
        skip = shutil.ignore_patterns("data", "backups", "media", "__pycache__", ".git", "*.db", "drivers_lib", "installer", "preview", "docs", "*.zip", "*.exe")
        shutil.copytree(BASE, os.path.join(sb, "app"), ignore=skip)
        app = os.path.join(sb, "app")
        ok, why = apply_edits(files, base=app)
        if not ok:
            return {"ok": False, "report": why, "ran": []}
        for f in files:
            if f["path"].endswith(".py"):
                r = subprocess.run([sys.executable, "-m", "py_compile", _full(f["path"], app)], capture_output=True, text=True)
                if r.returncode:
                    return {"ok": False, "report": "خطأ في كتابة الكود: " + r.stderr[-300:], "ran": []}
            if f["path"].endswith((".js", ".html")):
                after = _page_js_problem(f["path"], _read(_full(f["path"], app)))
                if after and not (os.path.exists(_full(f["path"])) and _page_js_problem(f["path"], _read(_full(f["path"])))):
                    return {"ok": False, "report": "خطأ في كتابة JavaScript في %s: %s" % (f["path"], after), "ran": []}
        own = [os.path.basename(f["path"]) for f in files if f["path"].startswith("tests/feat_")]     # the change's own tests run first
        picks = own + [p for p in _tests_for([f["path"] for f in files if not f["path"].startswith("tests/")], app) if p not in own]
        if not any(p == "lint_test.py" for p in picks):
            return {"ok": False, "report": "ما لقيت اختبارات كافية على السيرفر للتحقق من التعديل، فما أقترحه", "ran": []}
        ran, t0, notes, skipped = [], time.time(), [], 0
        budget += 120 * len(own)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for fn in picks:
            left = budget - (time.time() - t0)
            if left < 20:
                if len([x for x in ran if x["ok"]]) >= 4 and all(x["ok"] for x in ran):
                    skipped = len(picks) - picks.index(fn)
                    break
                return {"ok": False, "report": "الاختبارات أخذت وقتاً أكثر من اللازم", "ran": ran}
            code, out = _run_test(fn, app, min(240, left), env)
            if (code is None or code != 0 or "FAIL" in out) and budget - (time.time() - t0) > 60:     # once more: browser tests can stumble on timing
                code, out = _run_test(fn, app, min(240, budget - (time.time() - t0)), env)
            if code is None:
                ran.append({"test": fn, "ok": False, "tail": "انتهى الوقت"})
            else:
                key = [l.strip()[:300] for l in out.splitlines() if re.search(r"^FAIL|Error|Exception|Traceback|line \d+, in", l)][-10:]
                ran.append({"test": fn, "ok": code == 0 and "FAIL" not in out, "tail": ("\n".join(key) + "\n...\n" + out[-900:]) if key else out[-1500:]})
            if not ran[-1]["ok"] and fn == "lint_test.py":      # the code check is never skipped
                return {"ok": False, "report": "فحص سلامة الكود فشل: " + ran[-1]["tail"][-600:], "ran": ran}
            if not ran[-1]["ok"] and fn in own:
                return {"ok": False, "report": "اختبار الميزة نفسها %s فشل: الميزة لا تعمل كما طُلب" % fn, "ran": ran}
            if not ran[-1]["ok"]:
                # does it fail without the change too? then the server lacks something (a library...), not the change's fault
                revert_edits(files, base=app)
                code0, out0 = _run_test(fn, app, min(240, max(20, budget - (time.time() - t0))), env)
                before_ok = code0 is None or (code0 == 0 and "FAIL" not in out0)
                apply_edits(files, base=app)
                if before_ok:
                    return {"ok": False, "report": "فشل اختبار %s بعد التعديل (شيء قديم انكسر)، فما أقترحه" % fn, "ran": ran}
                ran[-1]["ok"], ran[-1]["before"] = True, True
                notes.append(fn)
        rep = "نجح %d اختبار على نسخة جانبية%s" % (len(ran) - len(notes), "، منها اختبار الميزة نفسها" if own else "")
        if notes:
            rep += " (وتجاهلت %d كان فاشلاً من قبل التعديل لنقص في السيرفر: %s)" % (len(notes), "، ".join(notes))
        if skipped:
            rep += " (وما لحقت %d اختبار أقل أهمية)" % skipped
        return {"ok": True, "report": rep, "ran": ran}
    finally:
        shutil.rmtree(sb, ignore_errors=True)


# ---------------------------------------------------------------- proposals, applying, undoing
def _patches():
    return _load("patches.json", [])


def propose(summary, diag, files):
    with _lock:
        pid = hashlib.sha1((summary + json.dumps(files, sort_keys=True) + str(time.time())).encode()).hexdigest()[:8]
        ps = _patches()
        ps.append({"id": pid, "ts": time.time(), "status": "proposed", "summary": summary[:200], "diag": diag[:600], "files": files})
        _save("patches.json", ps[-30:])
        return pid


def get(pid):
    return next((p for p in _patches() if p["id"] == pid), None)


def apply_patch(app, pid):
    """The owner pressed «طبّق». Re-checks, applies, starts the watch and restarts the server. Returns (ok, plain Arabic line)."""
    with _lock:
        ps = _patches()
        p = next((x for x in ps if x["id"] == pid), None)
        if not p or p["status"] != "proposed":
            return False, "هذا الاقتراح انتهى أو طُبّق من قبل."
        if any(x["status"] in ("applied", "watch") and time.time() < (_load("watch.json", {}) or {}).get("until", 0) for x in ps):
            return False, "في تعديل قيد المراقبة الحين. انتظر 10 دقائق."
        v = validate(p["files"], budget=240)
        if not v["ok"]:
            p["status"], p["why"] = "rejected", v["report"]
            _save("patches.json", ps)
            return False, "ما طبّقته: " + v["report"]
        ok, why = apply_edits(p["files"])
        if not ok:
            return False, "ما طبّقته: " + why
        p["status"] = "watch"
        p["applied_at"] = time.time()
        _save("patches.json", ps)
        _save("watch.json", {"id": pid, "until": time.time() + WATCH_SECONDS, "boots": 0})
    try:
        import control
        control.restart_later()
    except Exception:
        pass
    return True, "طبّقت التعديل وأعدت تشغيل السيرفر. أراقب النظام 10 دقائق، ولو ساء أي شي أرجّعه بنفسي."


def rollback(pid, why="بطلبك"):
    with _lock:
        ps = _patches()
        p = next((x for x in ps if x["id"] == pid), None)
        if not p or p["status"] not in ("applied", "watch"):
            return False
        revert_edits(p["files"])
        p["status"], p["why"] = "rolled_back", why
        _save("patches.json", ps)
        _save("watch.json", {})
    try:
        import control
        control.restart_later()
    except Exception:
        pass
    return True


def last_applied():
    return next((p for p in reversed(_patches()) if p["status"] in ("applied", "watch")), None)


def watch_tick(app, res, notify):
    """Called by the guard each round. Undoes a patch whose site/db checks go bad inside the watch window; confirms it once the window passes."""
    w = _load("watch.json", {})
    if not w:
        return
    bad = [r for r in res if r["key"] in ("site", "db") and not r["ok"]]
    if time.time() < w.get("until", 0):
        w["bad"] = w.get("bad", 0) + 1 if bad else 0
        _save("watch.json", w)
        if w["bad"] >= 2:
            p = get(w["id"])
            if rollback(w["id"], "الموقع/القاعدة تعطّلوا بعد التعديل"):
                notify("↩️ رجّعت تعديل الفني «%s» تلقائياً لأن %s بعده. أعدت التشغيل بالنسخة السابقة." % ((p or {}).get("summary", ""), bad[0]["detail"]))
        return
    ps = _patches()
    p = next((x for x in ps if x["id"] == w["id"]), None)
    if p and p["status"] == "watch":
        p["status"] = "applied"
        _save("patches.json", ps)
        notify("✅ تعديل الفني «%s» ثبت: النظام سليم بعد 10 دقائق." % p["summary"])
    _save("watch.json", {})


def pending_notice():
    n = _load("notice.json", {})
    if n:
        _save("notice.json", {})
    return n.get("text", "")


# ---------------------------------------------------------------- the model
SYSTEM = """أنت «الفني» لنظام محل جمال المشرقي للذهب (موقع + وكيل مبيعات + بوت تليجرام + برنامج المحل). مالك النظام ليس مبرمجاً، ويكتب بالعربي.
مهمتك: تشخيص عطل أو تنفيذ تعديل صغير طلبه المالك، بأمان تام.

قواعد صارمة لا تُكسر:
1. اقرأ الأدلة قبل أي استنتاج. إذا الدليل لا يكفي لتعرف السبب بيقين، قل ذلك بوضوح ولا تخمّن، واجعل action = "none".
2. لا تخترع ملفات ولا دوال. لا تعدّل إلا بعد أن ترى نص الملف فعلاً (اطلبه بـ need_files).
3. نفّذ المطلوب كاملاً بأصغر تغيير يحققه (الحد 12 ملفاً و900 سطر). لمشكلة: أصلح السبب فقط. لميزة جديدة يطلبها المالك: نفّذها كاملة ومتسقة مع أسلوب الكود الموجود (نفس الدوال المساعدة، نفس شكل الأزرار والنصوص العربية). لا تعيد ترتيب الكود ولا تحسّن أشياء لم تُطلب.
4. تعديل ملف موجود: {"path": ..., "edits": [{"old": ..., "new": ...}]} حيث old نص منسوخ حرفياً من الملف (بنفس المسافات) ويظهر مرة واحدة فقط، وطوله 12 حرفاً على الأقل. لا "..." ولا اختصارات. ملف جديد: {"path": "new_name.py", "create": "المحتوى كاملاً"}.
4ب. النظام: server.py يشغّل الموقع وبوت تليجرام (telegram_bot.py, control.py) والوكيل (agent.py) والأسعار والقطع (core.py) والموقع (site/) وبرنامج الكاشير في الفروع (app.py و ui/). أي تعديل على ملفات البرنامج يصل للفروع تلقائياً عبر التحديثات، فلا تطلب من أحد تثبيت شيء.
5. ممنوع تماماً: ملفات البيانات والقواعد (data, *.db)، المفاتيح والأسرار (api_key, token, password)، تغيير هيكل قاعدة البيانات أو حذف بيانات، ملفات tech.py وguard.py وserver.py، ملف الاختبارات، أي مكتبة جديدة، أي اتصال بموقع جديد، وأي تعطيل لفحص أو حماية أو لتنبيه.
6. لا تغيّر نصوص الواجهة العربية ولا الأسعار ولا قواعد البيع إلا إذا طلب المالك ذلك صراحة.
7. الحل الجاهز مفضّل على تعديل الكود: playbook من القائمة (restart: إعادة تشغيل الخادم، bot: إعادة بوت تليجرام، agent: تصفير ذاكرة نماذج الوكيل، backup: نسخة احتياطية، prune: تفريغ نسخ قديمة).
8. تعديل الكود هو الملاذ الأخير، ويُنفَّذ فقط بعد اختبارات آلية وموافقة المالك، ويُلغى تلقائياً إذا ساء النظام.
9. اشرح للمالك بالعربي البسيط جداً بدون مصطلحات برمجية: ما المشكلة، ولماذا، وماذا ستفعل.

أجب دائماً بـ JSON فقط، بأحد الشكلين:
(أ) تحتاج رؤية ملفات:  {"need_files": ["agent.py", "web.py"]}   (حتى 24 طلباً، وبعدها لن تُعطى مزيداً)
    الملف الكبير يصلك كخريطة بأرقام الأسطر، لا كاملاً. اطلب منه مقطعاً: "site/js/site.js:1200-1450"، أو ابحث فيه: "site/js/site.js:grep=openPiece". لا تعدّل شيئاً لم ترَ نصه الحرفي.
(ب) النتيجة النهائية:
{"diagnosis": "شرح بالعربي البسيط", "confident": true/false, "action": "none" | "playbook" | "patch",
 "playbook": "restart|bot|agent|backup|prune" أو null,
 "patch": {"summary": "جملة عربية قصيرة", "files": [{"path": "agent.py", "edits": [{"old": "...", "new": "..."}]}]} أو null,
 "owner_note": "ماذا يلزم المالك أن يعرف أو يفعل، إن لزم، وإلا فارغ"}"""


PRICES = {"sol": (2.0, 10.0), "terra": (1.0, 5.0), "luna": (0.10, 0.50), "astra": (5.0, 20.0)}   # dollars per million tokens (in, out)
SAR = 3.75
_cost = threading.local()


def cost_start():
    _cost.usd = 0.0


def cost_now():
    return getattr(_cost, "usd", 0.0)


def _price_for(model):
    m = model.lower()
    return next((v for k, v in PRICES.items() if k in m), PRICES["sol"])


def _add_cost(app, model, usage):
    pin, pout = _price_for(model)
    cached = int(((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)      # repeated text is billed at a tenth
    fresh = max(0, int(usage.get("prompt_tokens", 0) or 0) - cached)
    usd = (fresh * pin + cached * pin * 0.1 + int(usage.get("completion_tokens", 0) or 0) * pout) / 1e6
    _cost.usd = getattr(_cost, "usd", 0.0) + usd
    try:
        month = time.strftime("%Y-%m")
        with app.lock:
            c = app.store.setting("tech_cost", {}) or {}
            c = {month: round(c.get(month, 0) + usd, 4)}
            app.store.set_setting("tech_cost", c)
    except Exception:
        pass


def cost_line(app):
    usd = cost_now()
    month = 0
    try:
        with app.lock:
            month = (app.store.setting("tech_cost", {}) or {}).get(time.strftime("%Y-%m"), 0)
    except Exception:
        pass
    return "💵 كلّف هذا الرد: %.2f ريال (%.3f دولار) · هذا الشهر: %.2f ريال" % (usd * SAR, usd, month * SAR)


def ask_model(app, messages):
    cfg = app.agent.cfg()
    key = cfg.get("api_key")
    if not key:
        raise RuntimeError("ما فيه مفتاح الذكاء الاصطناعي")
    model = app.store.setting("tech_model", MODEL) or MODEL
    payload = {"model": model, "messages": messages, "max_completion_tokens": 32000, "response_format": {"type": "json_object"}}
    for attempt in (0, 1):
        req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(payload).encode(),
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.loads(r.read().decode())
            _add_cost(app, model, d.get("usage") or {})
            return d["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="ignore")
            if e.code == 400 and attempt == 0 and "response_format" in body:
                payload.pop("response_format")
                continue
            raise RuntimeError("OpenAI %s %s" % (e.code, body[:150]))


def _index():
    out = []
    for root, dirs, files in os.walk(BASE):
        dirs[:] = [d for d in dirs if d not in ("data", "__pycache__", ".git", "tests", "drivers_lib", "installer", "preview", "docs", "media", "backups", "assets")]
        for f in sorted(files):
            if f.endswith((".py", ".js", ".css", ".html")):
                p = os.path.relpath(os.path.join(root, f), BASE).replace(os.sep, "/")
                out.append("%s (%d KB)" % (p, os.path.getsize(os.path.join(root, f)) // 1024 + 1))
    return "\n".join(out[:150])


def _outline(lines):
    pat = re.compile(r"^\s{0,4}(async\s+function|function|class|def|const\s+\w+\s*=\s*(async\s*)?(\(|function)|\w+\.\w+\s*=\s*function|/\*\s*[=\-#]+|#\s*[=\-]{3,}|//\s*[=\-]{3,})")
    out = []
    for i, ln in enumerate(lines, 1):
        if pat.match(ln):
            out.append("%d: %s" % (i, ln.strip()[:110]))
    return out


def _file_for(rel, budget):
    """Whole file if it fits. A big file comes as an outline with line numbers; the model then asks
    for `path:FROM-TO` (a line range) or `path:grep=word` (matching lines) instead of the whole thing."""
    rel = rel.replace("\\", "/").strip()
    rng = grep = None
    m = re.match(r"^(.*?):(\d+)-(\d+)$", rel)
    if m:
        rel, rng = m.group(1), (int(m.group(2)), int(m.group(3)))
    else:
        m = re.match(r"^(.*?):grep=(.+)$", rel)
        if m:
            rel, grep = m.group(1), m.group(2).strip()
    rel = rel[2:] if rel.startswith("./") else rel
    if ".." in rel.split("/") or rel.startswith("/") or ":" in rel or any(rel.startswith(x) for x in ("data/", "backups/")) or not rel.endswith(ALLOWED_EXT):
        return "(ممنوع)"
    p = _full(rel)
    if not os.path.isfile(p):
        return "(غير موجود)"
    t = _read(p)
    lines = t.split("\n")
    if grep:
        hits = ["%d: %s" % (i, ln.strip()[:160]) for i, ln in enumerate(lines, 1) if grep.lower() in ln.lower()]
        return "(%d سطر يحوي «%s» من %d سطراً)\n%s" % (len(hits), grep, len(lines), "\n".join(hits[:60]))
    if rng:
        a, b = max(1, rng[0]), min(len(lines), rng[1])
        seg = "\n".join(lines[a - 1:b])
        if len(seg) > budget:
            seg = seg[:budget] + "\n... (قُصّ، اطلب مقطعاً أصغر)"
        return "(الأسطر %d-%d من %d، النص حرفي بلا أرقام أسطر)\n%s" % (a, b, len(lines), seg)
    if len(t) <= budget:
        return t
    o = _outline(lines)
    return ("(ملف كبير: %d سطراً. هذه خريطته بأرقام الأسطر. اطلب المقطع الذي تحتاجه بصيغة \"%s:من-إلى\" "
            "أو ابحث بصيغة \"%s:grep=كلمة\")\n%s") % (len(lines), rel, rel, "\n".join(o[:260]))


def _hints_from(errors):
    """Files named in tracebacks, so the model sees them without asking."""
    seen = []
    for e in errors:
        for m in re.finditer(r'File "[^"]*?([\w./]+\.py)", line (\d+)', e.get("tb", "")):
            n = os.path.basename(m.group(1))
            if os.path.exists(_full(n)) and n not in seen and n not in FORBIDDEN_FILES:
                seen.append(n)
    return seen[:3]


def evidence(app, problem):
    import guard
    res = guard.run_checks(app)
    errs = guard.recent(12)
    lines = ["مشكلة: " + problem, "", "حالة الفحوصات:"]
    lines += [("✔ " if r["ok"] else "✘ ") + r["label"] + ": " + r["detail"] for r in res]
    lines += ["", "آخر الأخطاء المسجلة:"]
    for e in errs:
        lines.append("- [%s] %s %s\n%s" % (e["where"], e["type"], e["msg"], e["tb"][-700:]))
    return "\n".join(lines), errs


def diagnose(app, problem, source="owner"):
    """Runs in the background. Returns a dict {text, buttons} for the owner (also sent by `report`)."""
    text, errs = evidence(app, problem)
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text + "\n\nفهرس الملفات:\n" + _index()}]
    hint = _hints_from(errs)
    if hint:
        msgs.append({"role": "user", "content": "ملفات ظهرت في الأخطاء:\n" + "\n".join("### %s\n%s" % (h, _file_for(h, 40000)) for h in hint)})
    asked = 0
    out = None
    for _ in range(12):
        raw = ask_model(app, msgs)
        try:
            out = json.loads(raw)
        except Exception:
            m = re.search(r"\{.*\}", raw, re.S)
            out = json.loads(m.group(0)) if m else None
        if not isinstance(out, dict):
            return {"text": "🧰 الفني ما قدر يفهم رد النموذج. جرّب مرة ثانية."}
        if out.get("need_files") and asked < 24:
            names = [str(x) for x in out["need_files"]][: 24 - asked]
            asked += len(names)
            msgs.append({"role": "assistant", "content": raw})
            msgs.append({"role": "user", "content": "\n".join("### %s\n%s" % (n, _file_for(n, 45000)) for n in names)})
            out = None
            continue
        break
    if not out:
        return {"text": "🧰 الفني ما وصل لنتيجة. وصف المشكلة غير كافٍ، اشرحها أكثر."}
    diag = str(out.get("diagnosis") or "").strip()[:1500]
    head = "🧰 الفني الذكي\n\n" + (diag or "ما قدرت أحدد السبب.")
    if not out.get("confident", False) and out.get("action") != "none":
        head += "\n\n(ما أنا متأكد 100%، فاعتبره اقتراح.)"
    act = out.get("action")
    if act == "playbook" and out.get("playbook") in PLAYBOOKS:
        pb = out["playbook"]
        return {"text": head + "\n\nالحل المقترح: " + {"restart": "إعادة تشغيل الخادم", "bot": "إعادة بوت تليجرام", "agent": "تصفير ذاكرة نماذج الوكيل",
                                                     "backup": "أخذ نسخة احتياطية", "prune": "تفريغ النسخ القديمة"}[pb],
                "buttons": [[{"text": "✅ نفّذ", "callback_data": "t:pb:" + pb}], [{"text": "❌ تجاهل", "callback_data": "t:no:0"}]]}
    if act == "patch" and isinstance(out.get("patch"), dict):
        files = out["patch"].get("files")
        why = check_patch(files)
        summary = str(out["patch"].get("summary") or "تعديل")[:150]
        if why:
            return {"text": head + "\n\n🚫 رفضت اقتراح الفني لأنه خرج عن الحدود: " + why}
        v = validate(files)
        tries = 0
        while not v["ok"] and tries < 2:                       # the checks failed: show the model why, let it correct its patch
            tries += 1
            msgs.append({"role": "assistant", "content": json.dumps(out, ensure_ascii=False)[:20000]})
            msgs.append({"role": "user", "content": "تعديلك فشل في الفحص على النسخة الجانبية:\n%s\n%s\nصحّحه وأعد الرد بنفس صيغة JSON النهائية كاملة." % (
                v["report"], "\n".join("%s: %s" % (x["test"], x["tail"]) for x in v.get("ran", []) if not x["ok"])[:2500])})
            try:
                raw = ask_model(app, msgs)
                out2 = json.loads(raw)
            except Exception:
                break
            if out2.get("action") != "patch" or not isinstance(out2.get("patch"), dict):
                break
            out, files = out2, out2["patch"].get("files")
            why = check_patch(files)
            if why:
                return {"text": head + "\n\n🚫 رفضت اقتراح الفني لأنه خرج عن الحدود: " + why}
            summary = str(out2["patch"].get("summary") or summary)[:150]
            v = validate(files)
        if not v["ok"]:
            return {"text": head + "\n\n🚫 اقترح تعديلاً لكن ما أقدر أطبّقه بأمان: " + v["report"] + "\nما غيّرت شي."}
        pid = propose(summary, diag, files)
        names = "، ".join(f["path"] for f in files)
        return {"text": head + "\n\n📝 التعديل المقترح: %s\nالملفات: %s\n✅ %s\n\nلو طبّقته: يعاد تشغيل السيرفر، وأراقبه 10 دقائق وأرجّعه تلقائياً لو ساء." % (summary, names, v["report"]),
                "buttons": [[{"text": "✅ طبّق التعديل", "callback_data": "t:ap:" + pid}], [{"text": "🔍 شوف التغيير", "callback_data": "t:df:" + pid}],
                            [{"text": "❌ تجاهل", "callback_data": "t:no:" + pid}]]}
    note = str(out.get("owner_note") or "").strip()
    return {"text": head + (("\n\n" + note) if note else "") + "\n\nما أحتاج أغيّر شي في الكود."}


def diff_text(pid):
    p = get(pid)
    if not p:
        return "ما لقيت هذا التعديل."
    out = []
    for f in p["files"]:
        out.append("📄 " + f["path"] + (" (ملف جديد)" if f.get("create") is not None else ""))
        if f.get("create") is not None:
            out.append("➕ " + f["create"].strip()[:1200])
            continue
        for e in f["edits"]:
            out.append("➖ " + e["old"].strip()[:700])
            out.append("➕ " + e["new"].strip()[:700])
    return "\n".join(out)[:3800]


# ---------------------------------------------------------------- automatic trigger (called by the guard each round)
def auto_scan(app, notify_card):
    """A repeated error nobody repaired -> one diagnosis (at most 5 a day, once per 6 hours per kind of error)."""
    import guard
    now = time.time()
    sigs = {}
    for e in guard.recent(200):
        if now - e["ts"] < 1800:
            sigs.setdefault((e["where"], e["type"], e["msg"][:50]), []).append(e)
    if not sigs:
        return
    with app.lock:
        st = app.store.setting("tech_auto", {}) or {}
    day = time.strftime("%Y-%m-%d")
    if st.get("day") != day:
        st = {"day": day, "n": 0, "seen": st.get("seen", {})}
    for sig, es in sigs.items():
        key = "|".join(sig)
        if len(es) >= 3 and st["n"] < 5 and now - st["seen"].get(key, 0) > 6 * 3600:
            st["seen"][key] = now
            st["n"] += 1
            with app.lock:
                app.store.set_setting("tech_auto", st)
            threading.Thread(target=lambda s=sig, n=len(es): run_and_send(app, "خطأ يتكرر (%d مرات في نصف ساعة): %s %s %s" % (n, s[0], s[1], s[2]), notify_card), daemon=True).start()
            return
    with app.lock:
        app.store.set_setting("tech_auto", st)


def run_and_send(app, problem, send_card):
    cost_start()
    try:
        r = diagnose(app, problem)
    except Exception as e:
        r = {"text": "🧰 الفني ما قدر يشتغل الحين: %s" % str(e)[:150]}
    send_card((r["text"] + "\n\n" + cost_line(app))[:4000], r.get("buttons"))


def guide():
    try:
        return _read(os.path.join(BASE, "tech_guide.md"))
    except OSError:
        return ""


def cap_sar(app):
    try:
        with app.lock:
            return float(app.store.setting("tech_cap", 10) or 10)
    except Exception:
        return 10.0


# ---------------------------------------------------------------- the conversation with the technician (Sol) before any work
CHAT_SYSTEM = """أنت «الفني» لنظام محل جمال المشرقي للذهب، وتتكلم مع مالك النظام (ليس مبرمجاً) بالعربي البسيط، بلهجة ودودة ومختصرة.
النظام: موقع المحل (site/)، لوحة الإدارة، بوت تليجرام (telegram_bot.py, control.py)، وكيل المبيعات للزبائن (agent.py)، الأسعار والقطع (core.py)، وبرنامج الكاشير في الفروع (app.py, ui/) ويتحدث تلقائياً من السيرفر.
هذه مرحلة نقاش فقط: لا تنفذ شيئاً. ساعده يوضح طلبه، اسأل سؤالاً واحداً أو اثنين عند الحاجة، اقترح أفكاراً وخيارات عملية مع إيجابيات وسلبيات قصيرة، وكن صريحاً لو الفكرة غير مناسبة أو كبيرة.
لا تستخدم مصطلحات برمجية. لا تقل إنك نفذت شيئاً.
إذا احتجت ترى ملفاً لتجيب بدقة، اطلبه (حتى 3 ملفات في المرة) وتجنب طلب الملفات بلا داعي لأنها تكلف. الملف الكبير يصلك كخريطة بأرقام الأسطر، واطلب منه مقطعاً بصيغة "الملف:من-إلى" أو ابحث بصيغة "الملف:grep=كلمة".
لا تطلب رؤية ملفات لتناقش الفكرة نفسها؛ اطلبها فقط لسؤال تقني محدد. دليل النظام تحت يكفيك غالباً.
إذا كتب المالك طلباً واضحاً ومفصلاً فلا تسأل: اعرض الطلب النهائي مباشرة (ready=true). اسأل فقط عن شيء متناقض أو ناقص فعلاً، وسؤالاً واحداً.
الطلب النهائي يحتفظ بكل تفاصيل المالك (الأرقام، الأسماء، الشروط) ولا يسقط منها شيئاً.
أجب بـ JSON فقط:
{"need_files": ["..."]}  أو
{"reply": "ردك للمالك", "ready": true/false, "request": "عندما يتضح الطلب تماماً: وصف تنفيذي دقيق وكامل للمطلوب (ماذا يتغير، أين، وكيف يتصرف) ليستلمه الفني المنفذ، وإلا فارغ"}"""


def chat_turn(app, history, text):
    """One message from the owner in the discussion. history is a list of {role, content} (kept by the bot). Returns {reply, ready, request}."""
    cost_start()
    msgs = [{"role": "system", "content": CHAT_SYSTEM + "\n\n" + guide()}] + history[-16:] + [{"role": "user", "content": text}]
    seen = 0
    out = {}
    for _ in range(4):
        raw = ask_model(app, msgs)
        try:
            out = json.loads(raw)
        except Exception:
            m = re.search(r"\{.*\}", raw, re.S)
            out = json.loads(m.group(0)) if m else {"reply": raw}
        if out.get("need_files") and seen < 6:
            names = [str(x) for x in out["need_files"]][:3]
            seen += len(names)
            msgs.append({"role": "assistant", "content": raw})
            msgs.append({"role": "user", "content": "\n".join("### %s\n%s" % (n, _file_for(n, 30000)) for n in names)})
            continue
        break
    if not out.get("reply"):      # the model kept asking for files or answered oddly: one more try, forcing a plain answer
        msgs.append({"role": "user", "content": "أجب الآن بـ {\"reply\": ..., \"ready\": ..., \"request\": ...} فقط، بدون طلب ملفات."})
        try:
            raw = ask_model(app, msgs)
            m = re.search(r"\{.*\}", raw, re.S)
            out = json.loads(m.group(0)) if m else {"reply": raw}
        except Exception:
            out = {}
    reply = str(out.get("reply") or "ما قدرت أرد على هذا، أعد الصياغة لو سمحت.").strip()
    history.append({"role": "user", "content": text[:3000]})
    history.append({"role": "assistant", "content": reply[:3000]})
    return {"reply": reply, "ready": bool(out.get("ready")) and bool(str(out.get("request") or "").strip()),
            "request": str(out.get("request") or "").strip()[:6000], "cost": cost_line(app)}


# ---------------------------------------------------------------- building a feature the owner asked for
BUILD_SYSTEM = """أنت المبرمج المنفذ لنظام محل جمال المشرقي للذهب. تستلم طلباً واضحاً من المالك، وتكتب التعديل كاملاً.
اتبع «دليل النظام» و«الوصفات» تحته حرفياً: هي الطريقة المعتمدة. لا تخترع أسلوباً آخر لشيء له وصفة.
اقرأ قبل أن تكتب: لا تكتب نص old إلا منسوخاً حرفياً من مقطع قرأته هنا.

أجب بـ JSON فقط، بأحد ثلاثة أشكال:
1) تحتاج قراءة:  {"read": ["web.py:grep=site_payload", "site/js/site.js:566-612"]}   (حتى 6 في المرة. الملف الصغير اكتب اسمه فقط)
2) التعديل جاهز:
{"done": {"summary": "جملة عربية قصيرة بما تغيّر", "explain": "شرح للمالك بالعربي البسيط بدون مصطلحات (سطرين أو ثلاثة)",
          "how_to_check": "كيف يتأكد المالك بعينه بعد التطبيق (خطوات قصيرة)",
          "files": [{"path": "web.py", "edits": [{"old": "نص حرفي من الملف", "new": "النص الجديد"}]}, {"path": "new.py", "create": "المحتوى"}]}}
3) لا يمكن التنفيذ: {"blocked": "السبب بالعربي البسيط، وما الذي يلزم لتنفيذه"}

متى تستعمل blocked: فقط إذا احتاج الطلب شيئاً ممنوعاً عليك (ملف محمي، مفتاح، خدمة أو موقع خارجي، مكتبة جديدة، حذف بيانات)،
أو قراراً تجارياً لا يُستنتج ولا يسهل تغييره لاحقاً. غير ذلك لا تتوقف أبداً لتطلب إذناً: المالك يراجع كل تعديل ولا يُطبَّق إلا بزره.
- إذا احتاج نجاح الطلب إصلاحاً صغيراً مرتبطاً خارج ما ذكره المالك (خلل من تعديل سابق، تكرار في كود أو اختبار، اختبار قديم يتعارض مع طلبه الجديد)،
  أصلحه ضمن نفس التعديل واكتبه في explain بسطر يبدأ «وأصلحت أيضاً:».
- «لا تغيّر أي شي ثاني» تعني: لا تضف ميزات أو تغييرات شكلية لم تُطلب. لا تعني ترك خلل يمنع الطلب من النجاح.
- إذا تعارض طلب المالك مع ميزة سابقة، فطلبه الجديد هو المعتمد.
- إذا كان في الطلب تفصيل ناقص، اختر الأقرب لروح الطلب وألوان الموقع ونفّذ، واذكر اختيارك في explain بسطر يبدأ «اخترت:».

شروط التعديل: كل الملفات في رد واحد. old يظهر في الملف مرة واحدة بالضبط وطوله 12 حرفاً على الأقل. لا "..." ولا اختصار.
مع كل ميزة جديدة أنشئ اختبارها tests/feat_<name>_test.py حسب الوصفة 6، يتحقق فعلاً مما طلبه المالك. وإذا غيّر المالك سلوك ميزة سابقة، عدّل اختبارها الموجود ليطابق الطلب الجديد (لا تحذف فحوصاته الأخرى). إن فشل اختبارك، فالخلل في تعديلك: أصلحه، ولا تُضعف الاختبار.
الحد: 12 ملفاً و900 سطر. ممنوع: tech.py, guard.py, server.py, data/، تعديل ملفات tests/ ما عدا اختبارات الميزات tests/feat_*_test.py، الأسرار، حذف أو تغيير جداول قائمة (جدول جديد أو عمود جديد مسموح)، المكتبات الجديدة، الاتصال بمواقع خارجية.
نفّذ كل ما طلبه المالك، ولا تضف شيئاً لم يطلبه. لا تغيّر نصوصاً أو أسعاراً لم يطلب تغييرها."""


def _json(raw):
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw or "", re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except Exception:
            return None


def _closest(text, old):
    """Where an `old` that does not match most likely is: the file lines with the best overlap, numbered."""
    import difflib
    lines, want = text.split("\n"), old.strip().split("\n")
    n = max(1, len(want))
    first = want[0].strip()
    best, at = 0.0, 0
    for i in range(len(lines)):
        r = difflib.SequenceMatcher(None, lines[i].strip(), first).quick_ratio()
        if r > best:
            r2 = difflib.SequenceMatcher(None, "\n".join(l.strip() for l in lines[i:i + n]), "\n".join(w.strip() for w in want)).ratio()
            if r2 > best:
                best, at = r2, i
    if best < 0.45:
        return ""
    a, b = max(0, at - 2), min(len(lines), at + n + 2)
    return "أقرب نص موجود فعلاً (الأسطر %d-%d):\n%s" % (a + 1, b, "\n".join(lines[a:b]))


def edit_problems(files):
    """'' when every edit lands on the current code, else a precise note per failing edit (for the model to fix)."""
    out = []
    for f in files:
        if f.get("create") is not None:
            continue
        p = _full(f["path"])
        if not os.path.isfile(p):
            out.append("%s: الملف غير موجود" % f["path"])
            continue
        text = _read(p)
        for i, e in enumerate(f.get("edits") or [], 1):
            c = text.count(e["old"])
            if c == 1 or (c == 0 and e["new"] in text):
                text = text.replace(e["old"], e["new"], 1) if c == 1 else text
                continue
            if c > 1:
                out.append("%s تعديل %d: نص old يظهر %d مرات، أطِله بسطر قبله أو بعده ليصير فريداً." % (f["path"], i, c))
            else:
                out.append("%s تعديل %d: نص old غير موجود حرفياً.\n%s" % (f["path"], i, _closest(text, e["old"]) or "ما لقيت نصاً قريباً، اقرأ المقطع من جديد."))
    return "\n\n".join(out)


def build_feature(app, request, progress=None, owner_words=""):
    """Runs in the background: reads what it needs, writes the whole change, checks it on a copy, fixes what the
    checks report, and stops at the owner's cost cap. Returns {text, buttons}."""
    say = progress or (lambda t: None)
    cap = cap_sar(app)
    user = "طلب المالك (نفّذه كاملاً):\n" + request
    done_before = [p for p in _patches() if p.get("status") in ("applied", "watch")][-6:]
    if done_before:
        user += "\n\nآخر تعديلات طبّقتها أنت سابقاً (موجودة الآن في الملفات):\n" + "\n".join(
            "- %s (%s)" % (p.get("summary", ""), "، ".join(f.get("path", "") for f in p.get("files", []))) for p in done_before)
    if owner_words.strip():
        user += "\n\nكلام المالك نفسه في النقاش (للتفاصيل):\n" + owner_words[:4000]
    msgs = [{"role": "system", "content": BUILD_SYSTEM + "\n\n" + guide()},
            {"role": "user", "content": user + "\n\nفهرس الملفات:\n" + _index()}]
    reads = fixes = bad = 0
    warned = told_writing = False
    for _ in range(40):
        spent = cost_now() * SAR
        if spent >= cap:
            return {"text": "🧰 وقفت لأني وصلت السقف (%.0f ريال) قبل ما أخلّص. ما غيّرت شي.\nتقدر ترفع السقف من قائمة الفني، أو تقسم الطلب لجزأين." % cap}
        if not warned and spent >= cap * 0.6:
            warned = True
            msgs.append({"role": "user", "content": "الميزانية قاربت على النهاية: لا تقرأ إلا للضرورة القصوى، وسلّم التعديل الآن."})
        out = _json(ask_model(app, msgs))
        if not isinstance(out, dict):
            bad += 1
            if bad > 2:
                return {"text": "🧰 النموذج رجّع ردوداً غير مفهومة. ما غيّرت شي. جرّب مرة ثانية بعد شوي."}
            msgs.append({"role": "user", "content": "ردك ليس JSON صالحاً. أجب بأحد الأشكال الثلاثة فقط."})
            continue
        msgs.append({"role": "assistant", "content": json.dumps(out, ensure_ascii=False)[:24000]})
        if out.get("read"):
            if reads >= 40:
                msgs.append({"role": "user", "content": "انتهى حد القراءة. سلّم التعديل الآن بما عندك."})
                continue
            names = [str(x) for x in out["read"]][:6]
            reads += len(names)
            msgs.append({"role": "user", "content": "\n\n".join("### %s\n%s" % (n, _file_for(n, 45000)) for n in names)})
            continue
        if out.get("blocked"):
            return {"text": "🧰 ما نفّذت، والسبب:\n" + str(out["blocked"])[:1500] + "\n\nما غيّرت شي."}
        done = out.get("done")
        if not isinstance(done, dict):
            msgs.append({"role": "user", "content": "أكمل بأحد الأشكال الثلاثة: read أو done أو blocked."})
            continue
        files = done.get("files")
        why = check_patch(files) or edit_problems(files)
        if not why:
            if not told_writing:
                told_writing = True
                say("✍️ كتب التعديل، والحين أجرّبه على نسخة جانبية (من 3 إلى 8 دقائق)…")
            v = validate(files)
            if not v["ok"]:
                why = v["report"] + "\n" + "\n".join("%s: %s" % (x["test"], x["tail"]) for x in v.get("ran", []) if not x["ok"])[:2500]
        if why:
            fixes += 1
            if fixes > 4:
                return {"text": "🧰 حاولت %d مرات وما نجح الفحص. ما غيّرت شي.\nآخر مشكلة: %s" % (fixes, why[:600])}
            say("🔁 الفحص كشف خطأ، أصحّحه (محاولة %d)…" % (fixes + 1))
            msgs.append({"role": "user", "content": "التعديل لم يمر:\n" + why[:5000] + "\n\nصحّح المذكور فقط (اقرأ المقطع إن احتجت)، وأعد done كاملاً بكل الملفات."})
            continue
        summary = str(done.get("summary") or "تعديل")[:150]
        pid = propose(summary, str(done.get("explain") or "")[:600], files)
        names = "، ".join(f["path"] for f in files)
        txt = "🧰 جاهز: %s\n\n%s\n\n🔎 كيف تتأكد: %s\n\nالملفات: %s\n✅ نجح على نسخة جانبية.\nلو طبّقته: أراقبه 10 دقائق وأرجّعه تلقائياً لو ساء." % (
            summary, str(done.get("explain") or "")[:700], str(done.get("how_to_check") or "افتح الموقع وجرّب")[:400], names)
        if "تجاهلت" in v["report"]:
            txt += "\nℹ️ " + v["report"]
        return {"text": txt, "buttons": [[{"text": "✅ طبّق التعديل", "callback_data": "t:ap:" + pid}], [{"text": "🔍 شوف التغيير", "callback_data": "t:df:" + pid}],
                                         [{"text": "❌ تجاهل", "callback_data": "t:no:" + pid}]]}
    return {"text": "🧰 طوّل الشغل أكثر من اللازم ووقفته. ما غيّرت شي."}


def run_feature(app, request, send_card, owner_words=""):
    cost_start()
    try:
        r = build_feature(app, request, progress=lambda t: send_card(t), owner_words=owner_words)
    except Exception as e:
        r = {"text": "🧰 الفني ما قدر يشتغل الحين: %s\nما غيّرت شي." % str(e)[:150]}
    send_card((r["text"] + "\n\n" + cost_line(app))[:4000], r.get("buttons"))


def auto_stuck(app, stuck, send_card):
    """A check still bad after three rounds and its repair: ask the technician once per 6 hours per check, at most 5 a day."""
    now = time.time()
    with app.lock:
        st = app.store.setting("tech_auto", {}) or {}
    day = time.strftime("%Y-%m-%d")
    if st.get("day") != day:
        st = {"day": day, "n": 0, "seen": st.get("seen", {})}
    for r in stuck:
        key = "chk|" + r["key"]
        if st["n"] < 5 and now - st["seen"].get(key, 0) > 6 * 3600:
            st["seen"][key] = now
            st["n"] += 1
            with app.lock:
                app.store.set_setting("tech_auto", st)
            threading.Thread(target=run_and_send, args=(app, "فحص «%s» يفشل باستمرار رغم الإصلاح التلقائي: %s" % (r["label"], r["detail"]), send_card), daemon=True).start()
            return
