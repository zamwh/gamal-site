# -*- coding: utf-8 -*-
"""The guard: watches the three layers (the site and server, the Telegram bot, the sales assistant) and the shop program's sync, every 5 minutes.
It repairs what it can by itself (a dead bot, a missing backup, a full disk, a site that stopped answering), tells the owner on Telegram once per
problem in plain Arabic (and again when it is fixed), keeps a ring of the last errors, and sends a short «all fine» every morning so that a silent
guard is itself a warning. Nothing here changes code or data except by the listed repairs."""
import collections
import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import urllib.request

TZ = 3                       # Riyadh / Aden
EVERY = 300
KEEP_BACKUPS = 14
RING = collections.deque(maxlen=200)       # the last errors: {ts, where, type, msg, tb}
BEATS = {}                                  # name -> last time that background loop turned
AGENT = {"ok": 0.0, "fails": 0}
_lock = threading.Lock()
_APP = None


def now():
    return time.time()


def local(ts=None):
    return dt.datetime.utcfromtimestamp(ts or now()) + dt.timedelta(hours=TZ)


# ---------- what the other modules call
def report(where, exc=None, note=""):
    """An error that used to be swallowed: it is kept (last 200) and printed. Never raises."""
    try:
        e = {"ts": now(), "where": where, "type": type(exc).__name__ if exc else "", "msg": (str(exc) if exc else note)[:300],
             "tb": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1200:] if exc is not None and exc.__traceback__ else ""}
        with _lock:
            RING.append(e)
        print("guard:", where, e["type"], e["msg"], flush=True)
    except Exception:
        pass


def beat(name):
    BEATS[name] = now()


def agent_ok():
    AGENT["ok"], AGENT["fails"] = now(), 0


def agent_fail(exc=None):
    AGENT["fails"] += 1
    report("agent", exc)


def install_hooks():
    """Uncaught errors in any thread end up in the ring instead of only on a console nobody reads."""
    def th(args):
        report("thread " + str(getattr(args.thread, "name", "")), args.exc_value)
    threading.excepthook = th


def recent(n=8):
    with _lock:
        return list(RING)[-n:]


# ---------- the checks: each returns (ok, plain-Arabic detail)
def _site(app):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{app.site_port}/api/site", timeout=10) as r:
            d = json.loads(r.read())
        return (bool(d.get("prices") is not None), "الموقع يرد" if d.get("prices") is not None else "الموقع يرد لكن بدون أسعار")
    except Exception as e:
        return False, "الموقع ما يرد (%s)" % str(e)[:80]


def _db(app):
    try:
        with app.lock:
            app.store.set_setting("guard_probe", int(now()))
            ok = app.store.setting("guard_probe") is not None
        return ok, "القاعدة تقرأ وتكتب" if ok else "القاعدة ما تقرأ ما كتبته"
    except Exception as e:
        return False, "القاعدة فيها مشكلة (%s)" % str(e)[:80]


def _disk(app):
    try:
        u = shutil.disk_usage(app.store.base_dir)
        free_gb, pct = u.free / 1e9, 100 * u.free / u.total
        return (free_gb > 1.0 and pct > 8), "القرص: متبقي %.1f جيجا (%d%%)" % (free_gb, pct)
    except Exception as e:
        return True, "ما قدرت أقيس القرص (%s)" % str(e)[:60]


def _backup(app, t=None):
    last = app.store.setting("last_backup_date")
    today = local(t).date().isoformat()
    yday = (local(t).date() - dt.timedelta(days=1)).isoformat()
    return (last in (today, yday)), "آخر نسخة احتياطية: %s" % (last or "ما فيه")


def _telegram(app, t=None):
    b = getattr(app, "bot", None)
    if b is None:
        return False, "بوت تليجرام ما اشتغل"
    cfgd = app.store.setting("telegram", {}) or {}
    if not (cfgd.get("token") and cfgd.get("enabled", True)):
        return True, "تليجرام مطفي من الإعدادات"
    alive = b.is_alive()
    lag = (now() if t is None else t) - float(getattr(b, "last_ok", 0) or 0)
    if not alive:
        return False, "خيط بوت تليجرام واقف"
    if getattr(b, "last_ok", 0) and lag > 240:
        return False, "بوت تليجرام ما رد على تليجرام من %d دقيقة (%s)" % (lag // 60, getattr(b, "status", ""))
    return True, "بوت تليجرام شغّال"


def _agent(app):
    ag = getattr(app, "agent", None)
    if ag is None:
        return True, ""
    cfgd = ag.cfg()
    if not cfgd.get("enabled"):
        return True, "الوكيل مطفي"
    if not cfgd.get("api_key"):
        return False, "الوكيل شغّال لكن ما فيه مفتاح الذكاء الاصطناعي"
    if AGENT["fails"] >= 3:
        return False, "الوكيل فشل في الرد %d مرات متتالية" % AGENT["fails"]
    return True, "الوكيل سليم"


def _price(app, t=None):
    p = app.store.current_prices()
    if not p:
        return False, "ما فيه سعر ذهب مسجل"
    today = local(t).date().isoformat()
    if local(t).hour < 11:
        return True, "السعر: ننتظر تحديث اليوم"       # the morning update has not been due yet
    return str(p["created_at"])[:10] == today, "سعر الذهب آخر تحديث %s" % str(p["created_at"])[:16]


def _pos(app, t=None):
    p = app.store.setting("pos_last_sync")
    if not p:
        return True, "برنامج المحل ما زامن للحين"
    age = (now() if t is None else t) - float(p.get("ts") or 0)
    h = local(t).hour
    if 8 <= h <= 23 and age > 4 * 3600:
        return False, "برنامج المحل (اللابتوب) ما زامن من %d ساعة" % (age // 3600)
    return True, "برنامج المحل زامن قبل %d دقيقة" % (age // 60)


def _threads(app):
    bad = []
    for name, lim in (("tagger", 1800), ("dues", 900), ("updates", 300), ("releases", 600)):
        ts = BEATS.get(name)
        if ts and now() - ts > lim:
            bad.append(name)
    return (not bad), ("الخلفيات شغّالة" if not bad else "خلفيات واقفة: " + "، ".join(bad))


# key, label, layer, function, repair name
CHECKS = [("site", "الموقع", "الخادم", _site, "restart"), ("db", "القاعدة", "الخادم", _db, None), ("disk", "القرص", "الخادم", _disk, "prune"),
          ("backup", "النسخة الاحتياطية", "الخادم", _backup, "backup"), ("threads", "الخلفيات", "الخادم", _threads, "restart"),
          ("telegram", "تليجرام", "تليجرام", _telegram, "bot"), ("agent", "الوكيل", "الوكيل", _agent, "agent"),
          ("price", "سعر الذهب", "الوكيل", _price, None), ("pos", "برنامج المحل", "البرنامج", _pos, None)]


# ---------- repairs
def backup_job(app, send=True):
    """Backup, proven readable, only the last KEEP_BACKUPS kept, a copy to the owner's Telegram. Returns (path, note)."""
    with app.lock:
        path = app.store.backup()
        app.store.set_setting("last_backup_date", local().date().isoformat())
        app.store.db.commit()
        folder = os.path.dirname(path)
    try:
        c = sqlite3.connect(path)
        ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        c.close()
    except Exception as e:
        ok = False
        report("backup check", e)
    mode = app.store.mode
    files = sorted(f for f in os.listdir(folder) if f.startswith(mode + "-") and f.endswith(".db"))
    for f in files[:-KEEP_BACKUPS]:
        try:
            os.remove(os.path.join(folder, f))
        except OSError:
            pass
    note = "نسخة سليمة" if ok else "النسخة انحفظت لكن فحصها فشل"
    b = getattr(app, "bot", None)
    if send and ok and b is not None:
        try:
            with app.lock:
                c2 = app.store.setting("telegram", {}) or {}
            chats = list((c2.get("staff") or {}).keys())[:1]            # the owner's chat only: the copy holds the keys
            if c2.get("token") and chats:
                b.upload(c2["token"], "sendDocument", {"chat_id": str(chats[0]), "caption": "💾 نسخة احتياطية يومية (%s). احفظها عندك." % local().date().isoformat()}, {"document": path})
        except Exception as e:
            report("backup send", e)
    return path, note, ok


def repair(app, name):
    """Returns a plain-Arabic line about what was done, or '' when nothing could be done."""
    try:
        if name == "backup":
            _, note, ok = backup_job(app)
            return "أخذت نسخة احتياطية الحين: " + note
        if name == "prune":
            global KEEP_BACKUPS
            keep, KEEP_BACKUPS = KEEP_BACKUPS, 5
            try:
                backup_job(app, send=False)
            finally:
                KEEP_BACKUPS = keep
            return "حذفت النسخ الاحتياطية القديمة وأبقيت آخر 5 لتحرير مساحة"
        if name == "bot":
            b = getattr(app, "bot", None)
            if b is not None:
                if not b.is_alive():
                    import telegram_bot
                    nb = telegram_bot.Bot(app)
                    nb.offset = b.offset
                    nb.start()
                    app.bot = nb
                    app.store.notify_cb, app.store.piece_cb, app.store.sold_cb, app.store.price_cb = nb.notify, nb.piece_alert, nb.channel_sold, nb.price_posted
                    app.agent.notify = nb.notify
                    return "أعدت تشغيل بوت تليجرام"
                b.username = ""
                return "نبّهت بوت تليجرام يعيد الاتصال"
        if name == "agent":
            ag = getattr(app, "agent", None)
            if ag is not None:
                ag._good = {}
                ag._reff = {}
                AGENT["fails"] = 0
                return "صفّرت ذاكرة النماذج في الوكيل وأعدت المحاولة"
        if name == "restart":
            import control
            control.restart_later()
            return "أعدت تشغيل الخادم (يرجع خلال ثواني)"
    except Exception as e:
        report("repair " + name, e)
    return ""


# ---------- the round
def run_checks(app, t=None):
    out = []
    for key, label, layer, fn, fix in CHECKS:
        try:
            ok, detail = fn(app, t) if fn in (_backup, _price, _pos, _telegram) else fn(app)
        except Exception as e:
            ok, detail = False, "الفحص نفسه فشل (%s)" % str(e)[:80]
            report("check " + key, e)
        out.append({"key": key, "label": label, "layer": layer, "ok": bool(ok), "detail": detail, "fix": fix})
    return out


def board(res):
    """A short plain-Arabic status card."""
    lines = []
    for layer in ("الخادم", "تليجرام", "الوكيل", "البرنامج"):
        for r in res:
            if r["layer"] == layer:
                lines.append(("✅ " if r["ok"] else "⚠️ ") + r["detail"])
    return "\n".join(lines)


def tick(app, t=None, notify=None):
    """One round: run the checks, repair what is repairable, alert on changes. `notify(text)` sends to the owner. Returns the results."""
    notify = notify or (getattr(getattr(app, "bot", None), "notify", None) or (lambda x: None))
    res = run_checks(app, t)
    with app.lock:
        st = app.store.setting("guard_state", {}) or {}
    stamp = now() if t is None else t
    msgs = []
    for r in res:
        s = st.get(r["key"], {"bad": 0, "alerted": 0})
        if r["ok"]:
            if s.get("alerted"):
                msgs.append("✅ رجع سليم: %s" % r["detail"])
            st[r["key"]] = {"bad": 0, "alerted": 0}
            continue
        s["bad"] = s.get("bad", 0) + 1
        if s["bad"] >= 2 or r["key"] in ("db", "disk"):                 # two bad rounds in a row, so a passing blip is not a problem
            fixed = repair(app, r["fix"]) if r["fix"] and s["bad"] <= 3 else ""
            if not s.get("alerted") or stamp - s["alerted"] > 6 * 3600:
                msgs.append("⚠️ %s%s" % (r["detail"], ("\n🔧 " + fixed) if fixed else ("\n(ما أقدر أصلحه لحالي: يحتاج تدخل)" if not r["fix"] else "")))
                s["alerted"] = stamp
        st[r["key"]] = s
    with app.lock:
        app.store.set_setting("guard_state", st)
        app.store.set_setting("guard_last", {"ts": stamp, "res": res})
    try:                                # what the safe updater (ops/safe_update.py) did with the last version from GitHub
        with open(os.path.join(app.store.base_dir, "update_status.json"), encoding="utf-8") as f:
            us = json.load(f)
        with app.lock:
            seen_u = app.store.setting("guard_upd_seen", 0)
        if us.get("ts", 0) > (seen_u or 0):
            with app.lock:
                app.store.set_setting("guard_upd_seen", us["ts"])
            msgs.append({"updated": "🔄 السيرفر تحدّث للنسخة الجديدة ✅ (%s)", "rejected": "🛑 وصل تحديث فيه خلل فما ركّبته، والموقع شغّال على النسخة السابقة.\nالسبب: %s",
                         "rolled_back": "↩️ %s"}.get(us.get("result"), "%s") % us.get("msg", ""))
    except FileNotFoundError:
        pass
    except Exception as e:
        report("update status", e)
    url = (getattr(app, "public_url", "") or "").rstrip("/")
    with app.lock:
        seen = app.store.setting("guard_url", "")
    if url and url != seen:
        with app.lock:
            app.store.set_setting("guard_url", url)
        import core as _core
        import urllib.parse as _up
        if seen and (_up.urlparse(url).hostname or "") not in _core.SITE_DOMAINS:     # the shop's own domain is the fixed address, never «changed»
            msgs.append("🔗 رابط الموقع تغيّر. الرابط الجديد:\n" + url)
    try:
        import tech
        tech.watch_tick(app, res, notify)
        n = tech.pending_notice()
        if n:
            msgs.append(n)
    except Exception as e:
        report("tech watch", e)
    if msgs:
        notify("🩺 الحارس:\n" + "\n".join(msgs))
    stuck = [r for r in res if not r["ok"] and st.get(r["key"], {}).get("bad", 0) >= 3 and r["key"] in ("site", "telegram", "agent", "threads", "db")]
    if stuck:                       # a check that stays bad after the repairs: the smart technician looks into it (at most 5 a day)
        try:
            import tech
            tech.auto_stuck(app, stuck, lambda t, b=None: owner_card(t, b, app))
        except Exception as e:
            report("tech auto", e)
    try:
        import tech
        tech.auto_scan(app, lambda t, b=None: owner_card(t, b, app))
    except Exception as e:
        report("tech scan", e)
    # the morning pulse: «all fine» once a day at 9, so silence means the guard itself is down
    lt = local(t)
    with app.lock:
        pulse = app.store.setting("guard_pulse")
    if lt.hour >= 9 and pulse != lt.date().isoformat():
        with app.lock:
            app.store.set_setting("guard_pulse", lt.date().isoformat())
        errs = [e for e in recent(200) if stamp - e["ts"] < 86400]
        bad = [r for r in res if not r["ok"]]
        notify("🩺 الحارس صباح الخير: %s\nأخطاء آخر 24 ساعة: %d" % ("كل شي سليم ✅" if not bad else "فيه %d مشكلة ⚠️" % len(bad), len(errs)))
    try:
        morning_price(app, t)
        domain_renewal(app, t)
        owner_report(app, t)
        try:                                    # invoices waiting for WhatsApp (sent once it is linked and the template approved)
            if getattr(app, "wa", None):
                app.wa.flush_invoices()
                app.wa.alarm_tick()
                app.wa.pending_tick()
        except Exception as e:
            print("guard wa invoices:", e, flush=True)
    except Exception as e:
        report("morning price", e)
    return res


def morning_price(app, t=None, send=None):
    """At 9 the owner gets yesterday's price with «same price» and «new price»: on a quiet day it is one tap."""
    lt = local(t)
    if lt.hour < 9:
        return False
    today = lt.date().isoformat()
    with app.lock:
        asked = app.store.setting("price_ask_day")
        p = app.store.current_prices()
    if asked == today or not p or str(p["created_at"])[:10] == today:
        return False
    with app.lock:
        app.store.set_setting("price_ask_day", today)
    text = ("☀️ سعر الذهب اليوم\nآخر سعر ({}):\nجرام 21: شراء {:,.0f} · بيع {:,.0f}\nالجنيه: شراء {:,.0f} · بيع {:,.0f}\n\nنفس السعر اليوم؟").format(
        str(p["created_at"])[:10], float(p["k21_buy"]), float(p["k21_sell"]), float(p["pound_buy"] or 0), float(p["pound_sell"] or 0))
    (send or (lambda x, b: owner_card(x, b, app)))(text, [[{"text": "✅ نفس السعر", "callback_data": "c:prs"}, {"text": "✏️ سعر جديد", "callback_data": "c:pr"}]])
    return True


def owner_report(app, t=None, send=None):
    """The day's report to the owner's Telegram right after the day's stocktake, whatever the hour.
    No stocktake that day: at 9 the next morning the report still comes, saying the stocktake wasn't done."""
    import owner_report as _rep, datetime as _dt
    lt = local(t)
    with app.lock:
        if "report" in (app.store.setting("features_off", []) or []):
            return False
        due = app.store.setting("owner_report_due")
        last = str(app.store.setting("owner_report_day") or "")
    day, note = None, ""
    if not last:                                # first run: start counting from yesterday, nothing to send yet
        with app.lock:
            app.store.set_setting("owner_report_day", (lt.date() - _dt.timedelta(days=1)).isoformat())
        last = (lt.date() - _dt.timedelta(days=1)).isoformat()
    if due and str(due)[:10] > last:
        day = str(due)[:10]
    else:
        y = (lt.date() - _dt.timedelta(days=1)).isoformat()
        if lt.hour >= 9 and y > last and last:
            day, note = y, "\n\n⚠️ الجرد ما انعمل ذاك اليوم"
    if not day:
        return False
    with app.lock:
        app.store.set_setting("owner_report_day", day)
        app.store.set_setting("owner_report_due", None)
        app.store.db.commit()
        text = _rep.build(app.store, getattr(app, "analytics", None), day) + note
    (send or (lambda x, b: owner_card(x, b, app)))(text, None)
    return True


DOMAIN_EXPIRES = "2027-12-09"     # almshrqigold.com, bought 2026-12-09 for one year; the owner changes it with the setting


def domain_renewal(app, t=None, send=None):
    """30 days before the domain runs out the owner hears, once a week, until he sets the new date."""
    import datetime as _dt
    lt = local(t)
    if lt.hour < 10:
        return False
    with app.lock:
        exp = str(app.store.setting("domain_expires") or DOMAIN_EXPIRES)[:10]
        last = app.store.setting("domain_warned")
    try:
        left = (_dt.date.fromisoformat(exp) - lt.date()).days
    except ValueError:
        return False
    if left > 30:
        return False
    if last:
        try:
            if (lt.date() - _dt.date.fromisoformat(str(last)[:10])).days < 7:
                return False
        except ValueError:
            pass
    with app.lock:
        app.store.set_setting("domain_warned", lt.date().isoformat())
        app.store.db.commit()
    text = (f"🌐 تجديد الدومين almshrqigold.com\n" +
            (f"باقي {left} يوم وينتهي ({exp})." if left > 0 else f"⚠️ الدومين انتهى ({exp})! الموقع والفواتير والملصقات بتوقف لين تجدده.") +
            "\nجدده من Cloudflare ← Domain Registration ← Renew.\nبعد التجديد اضغط الزر تحت.")
    (send or (lambda x, b: owner_card(x, b, app)))(text, [[{"text": "✅ جددته لسنة", "callback_data": "c:dmr"}]])
    return True


def start(app):
    global _APP
    _APP = app
    install_hooks()

    def loop():
        time.sleep(90)
        while True:
            beat("guard")
            try:
                tick(app)
            except Exception as e:
                report("guard", e)
            time.sleep(EVERY)
    threading.Thread(target=loop, daemon=True, name="guard").start()


def daily_backup(app):
    """Called by the hourly loop: one verified backup a day."""
    with app.lock:
        last = app.store.setting("last_backup_date")
    if last != local().date().isoformat():
        backup_job(app)


def owner_card(text, buttons=None, app=None):
    """A message with buttons to the owner's chat only."""
    app = app or _APP
    if app is None:
        return
    b = getattr(app, "bot", None)
    with app.lock:
        c = app.store.setting("telegram", {}) or {}
    chats = list((c.get("staff") or {}).keys())[:1]
    if b is not None and c.get("token") and chats:
        b.send(c["token"], chats[0], text, markup={"inline_keyboard": buttons} if buttons else None)
