"""The server goes from the trial data to the real data with one tap in Telegram (Dec 2026).

The website, Telegram and everything on the server run on ONE book: demo.db (the trial) or live.db (the real shop).
Which one is kept in data/server_mode.json, read at every start (server.py), so a restart keeps it.

Going live the first time builds live.db from the trial's SETTINGS only — the keys (OpenAI, Telegram, WhatsApp, calls),
the links, the front and category pictures, the shop's addresses, the owner's and managers' accounts, today's price —
and none of the trial's pieces, sales, reservations or the trial computers' link keys: a trial computer can never send
anything to the real website. The trial book stays as it was, and «رجوع لوضع التجربة» switches back at any time."""
import json
import os
import secrets
import shutil
import sqlite3
import tempfile

import core

MODE_FILE = "server_mode.json"

# the trial's working state, never carried into the real book (everything else in the settings is carried)
SKIP = {"book_on", "book_up", "book_dn", "book_join", "secret", "pos_keys", "till_keys", "pos_pairs", "pos_prefixes_used", "pos_last_sync", "pos_branches", "pos_update", "pos_ai_spend",
        "pair", "sync", "invoice_seq", "piece_seq", "res_seq", "web_holds", "restock", "piece_interest", "notice_outbox",
        "notice_sha", "notice_seen", "closed_day", "owner_report_due", "owner_report_day", "last_backup_date", "demo_reset_n",
        "demo_clean_v1", "wa_invoice_pending", "wa_invoice_queue", "wa_alarms", "wa_hold", "wa_last_hook", "wa_cap_noted",
        "wa_warn80", "wa_trouble", "guard_state", "shop_backup", "shop_backup_seen", "guard_pulse", "guard_probe", "guard_last", "guard_upd_seen", "price_ask_day",
        "price_post_last", "ai_cap_alert", "dues_summary_day", "pw_codes", "admin_pw_arg", "tech_cost", "code_prefix",
        "invoice_dir", "devices", "single_branch", "live_codes", "live_fail", "live_asks", "live_notes"}


def read_mode(data, default="demo"):
    try:
        with open(os.path.join(data, MODE_FILE), encoding="utf-8") as f:
            m = json.load(f).get("mode")
        return m if m in ("demo", "live") else default
    except (OSError, ValueError, AttributeError):
        return default


def write_mode(data, mode):
    tmp = os.path.join(data, MODE_FILE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"mode": mode}, f)
    os.replace(tmp, os.path.join(data, MODE_FILE))


def _files(store):
    """The front/category pictures and films the carried settings name (kept per book under media/<mode>)."""
    src = os.path.join(store.base_dir, "media", store.mode)
    try:
        names = os.listdir(src)
    except OSError:
        return []
    txt = json.dumps([r["value"] for r in store.q("SELECT value FROM settings")], ensure_ascii=False)
    return [n for n in names if len(n) > 4 and n in txt and os.path.isfile(os.path.join(src, n))]


def build_live(demo):
    """live.db made from the trial book's settings (only when there is no live.db yet). Returns what was carried."""
    data = demo.base_dir
    dst = os.path.join(data, "live.db")
    if os.path.exists(dst):
        return None
    tmp = tempfile.mkdtemp(dir=data)
    try:
        live = core.Store("live", tmp)
        rows = [r for r in demo.q("SELECT key, value FROM settings") if r["key"] not in SKIP]
        for r in rows:
            live.db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", (r["key"], r["value"]))
        for b in demo.q("SELECT * FROM branches ORDER BY rowid"):
            live.db.execute("INSERT OR REPLACE INTO branches (id, name, address, phone, map_url) VALUES (?,?,?,?,?)",
                            (b["id"], b["name"], b["address"], b["phone"], b["map_url"]))
        users = demo.q("SELECT * FROM users WHERE active=1 AND role IN ('owner','manager') ORDER BY rowid")
        for u in users:          # a fresh password nobody knows: the owner sets the real one from Telegram («🔑»)
            salt = secrets.token_hex(16)
            live.db.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,1,?)",
                            (u["id"], u["username"], (u["name"] or "").replace("(تجريبي)", "").strip() or u["username"], u["role"], u["branch_id"], salt,
                             core._hash_pw(secrets.token_urlsafe(24), salt), u["created_at"]))
        pr = demo.current_prices()
        if pr:                   # today's price, so the website never opens without one
            uid = users[0]["id"] if users else None
            live.db.execute("""INSERT INTO prices (id, k21_sell, k21_buy, k18_sell, k18_buy, k24_sell, k24_buy, pound_sell, pound_buy,
                               usd_rate, sar_rate, user_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (core.new_id(), pr["k21_sell"], pr["k21_buy"], pr["k18_sell"], pr["k18_buy"], pr["k24_sell"], pr["k24_buy"],
                             pr["pound_sell"], pr["pound_buy"], pr["usd_rate"], pr["sar_rate"], uid, core.now()))
        import book              # the currencies' rates as written in the trial; the new accounts are on by themselves (book.ensure)
        rates = {k: v for k, v in book.cfg(demo).items() if v}
        if rates:
            book.post(live, core.new_id(), "cfg", {"name": "من التجربة"}, {"cfg": rates}, [])
        live.db.commit()
        live._one_branch()
        live.db.commit()
        live.close()
        pics = _files(demo)
        os.makedirs(os.path.join(data, "media", "live"), exist_ok=True)
        for n in pics:
            shutil.copy2(os.path.join(data, "media", "demo", n), os.path.join(data, "media", "live", n))
        if os.path.exists(dst):            # made meanwhile by someone else: never overwrite a real book
            return None
        os.replace(os.path.join(tmp, "live.db"), dst)
        return {"settings": len(rows), "users": [u["username"] for u in users], "pictures": len(pics), "price": bool(pr)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


IDLE = {"settings", "branches", "users", "prices", "audit", "notifications", "presses", "sqlite_sequence", "bk", "bl"}     # rows here are not the shop's work


def _look(path):
    """An existing real book: "" when the shop never worked in it, "known" when it has its live computer, else what is in it."""
    db = sqlite3.connect(path, timeout=10)
    try:
        r = db.execute("SELECT value FROM settings WHERE key='live_pcs'").fetchone()
        if r and json.loads(r[0]):
            return "known"
        n = {t: db.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
             for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() if t not in IDLE}
    finally:
        db.close()
    if not any(n.values()):
        return ""
    return "القطع %d، الفواتير %d" % (n.get("pieces", 0), n.get("invoices", 0))


def refresh_live(demo):
    """Someone switched to the real book once to look and came back: that book is empty but keeps the settings of that day. It is put
    aside in backups/ (never deleted) and made again from today's settings. A book with work in it is never touched.
    Returns (what was carried or None, a warning for the owner or "")."""
    dst = os.path.join(demo.base_dir, "live.db")
    if not os.path.exists(dst):
        return build_live(demo), ""
    has = _look(dst)
    if has == "known":
        return None, ""
    if has:
        return None, ("⚠️ الدفتر الحقيقي فيه بيانات من قبل (%s)، فما لمسته وفتحته بإعداداته القديمة. "
                      "تأكد من حسابات التحويل والرقم السري والمسؤولين والسعر." % has)
    os.makedirs(os.path.join(demo.base_dir, "backups"), exist_ok=True)
    aside = os.path.join(demo.base_dir, "backups", "live-old-%s-%s.db" % (core.now()[:19].replace(":", "").replace(" ", "-"), secrets.token_hex(2)))
    os.replace(dst, aside)
    try:
        made = build_live(demo)
    except Exception:
        if not os.path.exists(dst):
            os.replace(aside, dst)
        raise
    db = sqlite3.connect(aside, timeout=10)      # a panel password already set for the real mode goes on working
    try:
        old = db.execute("SELECT id, salt, pw_hash FROM users").fetchall()
    finally:
        db.close()
    db = sqlite3.connect(dst, timeout=10)
    try:
        for i, salt, h in old:
            db.execute("UPDATE users SET salt=?, pw_hash=? WHERE id=?", (salt, h, i))
        db.commit()
    finally:
        db.close()
    return made, ""


def go_live(app, ready=None):
    """From Telegram, owner only, after two confirmations; or from the shop's computer with the owner's code (live_lock.py).
    Backs up the trial, makes live.db if needed, runs `ready` (the live computer is written in the real book), and marks the
    server to start on it (the caller restarts). Returns (text for the owner, backup path)."""
    with app.lock:
        s = app.store
        if s.mode == "live":
            return "النظام أصلاً على البيانات الحقيقية.", None
        bk = s.backup()
        made, warn = refresh_live(s)
        if ready:
            ready()
        write_mode(s.base_dir, "live")
    if made:
        txt = ("✅ تجهّز الوضع الحقيقي: انتقلت الإعدادات والمفاتيح (%d) وصور الواجهة والأقسام (%d)%s، بدون أي قطعة أو مبيعة تجريبية.\n\n"
               % (made["settings"], made["pictures"], " وسعر اليوم" if made["price"] else ""))
    else:
        txt = "✅ رجع النظام للبيانات الحقيقية التي كانت محفوظة.\n\n" + (warn + "\n\n" if warn else "")
    app.golive_warn = warn
    return txt + ("النظام يعيد تشغيل نفسه الآن ويرجع خلال دقيقة على الحقيقي.\n"
                  "بعدها:\n1) اضغط «⚙️ التحكم» ← «🔑 كلمة سر لوحة التحكم» وضع كلمة سر جديدة (القديمة لا تعمل في الحقيقي).\n"
                  "2) في جهاز المحل: اضغط «الانتقال للوضع الحقيقي»، ويصلك هنا رمز. اكتبه في الجهاز.\n"
                  "3) في الجهاز: «الإعداد الأول». ويُربط بالموقع تلقائياً.\n"
                  "4) نظام الحسابات يعمل من أول دخول. اكتب «أرصدة البداية»: الموجود في الخزنة والكسر والقصات.\n\n"
                  "بيانات التجربة محفوظة كما هي، ويمكنك أن ترجع لها من نفس الزر."), bk


def go_demo(app):
    with app.lock:
        s = app.store
        if s.mode == "demo":
            return "النظام أصلاً على التجربة."
        s.backup()
        write_mode(s.base_dir, "demo")
    return ("↩️ النظام يرجع لبيانات التجربة خلال دقيقة. البيانات الحقيقية محفوظة كما هي، وترجع لها من نفس الزر.\n"
            "تنبيه: جهاز المحل الحقيقي لا يستطيع أن يرسل مبيعاته للموقع وهو على التجربة.")
