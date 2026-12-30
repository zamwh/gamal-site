# -*- coding: utf-8 -*-
"""Run the website + assistant + admin on a server (no desktop window).

    python3 server.py --mode demo --port 8095 --data /opt/gamal/data

Open  http://SERVER:PORT/        the website
      http://SERVER:PORT/admin   the owner dashboard (demo login: owner / 123456)
"""
import argparse
import os
import threading
import time

os.environ["GAMAL_SITE"] = "1"      # app.py, borrowed by desk.py, leaves this program's own calls out as they are
import tech
tech.boot()             # first of all: puts the smart technician's applied patches back on the files, or undoes one that crash-loops
import core
from agent import SalesAgent
from analytics import Analytics
from web import Server


class App:
    def __init__(self, mode, data):
        self.lock = threading.RLock()
        self.store = core.Store(mode, data)
        self.analytics = Analytics(os.path.join(data, f"analytics-{mode}.db"))
        self.agent = SalesAgent(self.store, self.lock, self.analytics)
        from staff_agent import StaffAgent
        self.staff = StaffAgent(self.store, self.lock, self.analytics, self.agent)
        from voice import Voice
        self.voice = Voice(self)        # the voice salesman: staff-only until the owner approves it for customers
        from phone import Phone
        self.phone = Phone(self)
        from whatsapp import WhatsApp
        self.wa = WhatsApp(self)        # the shop's WhatsApp (Meta Cloud API): off until the owner links it        # phone calls to premium customers (Zadarma line, GPT-Live over SIP)
        pu = self.store.setting("public_url", "") or ""
        if not pu or "trycloudflare" in pu:            # the shop's fixed domain from the start
            pu = core.SITE_DEFAULT
            self.store.set_setting("public_url", pu)
            self.store.db.commit()
        self.public_url = pu
        try:
            n = core.refresh_demo_photos(self.store)
            if n:
                print(f"updated {n} demo photos", flush=True)
        except Exception as e:
            print("photo refresh skipped:", e, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="demo", choices=["demo", "live"])
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--admin-password", default="", help="sets the password of every staff account")
    ap.add_argument("--smoke", action="store_true", help="only the website (no Telegram, no background jobs): used to test an update before it goes live")
    ap.add_argument("--data", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
    a = ap.parse_args()
    os.makedirs(a.data, exist_ok=True)
    import golive                       # Dec 2026: the trial or the real book, as switched from Telegram (kept across restarts)
    a.mode = golive.read_mode(a.data, a.mode)
    app = App(a.mode, a.data)
    if a.admin_password:
        # applied once per new value only: a password the owner changes later from Telegram survives restarts and updates
        import hashlib
        tag = hashlib.sha256(a.admin_password.encode()).hexdigest()
        if app.store.setting("admin_pw_arg") != tag:
            if len(a.admin_password) < 8:
                raise SystemExit("admin password must be at least 8 characters")
            import secrets
            for u in app.store.q("SELECT id FROM users"):
                salt = secrets.token_hex(16)
                app.store.db.execute("UPDATE users SET salt=?, pw_hash=? WHERE id=?",
                                     (salt, core._hash_pw(a.admin_password, salt), u["id"]))
            app.store.set_setting("admin_pw_arg", tag)
            app.store.db.commit()
    app.site_port = a.port
    import guard
    guard.install_hooks()
    srv = Server(app, a.port, a.host)
    srv.start()
    print(f"site: http://{a.host}:{a.port}/   admin: /admin   mode: {a.mode}", flush=True)
    if a.smoke:
        while True:
            time.sleep(3600)

    def tagger():                       # reads the look of new pieces from their photo, a few at a time
        time.sleep(20)
        while True:
            guard.beat("tagger")
            try:
                n = app.agent.tag_traits(6)
                if n:
                    print(f"read the look of {n} pieces", flush=True)
                m = app.agent.describe_front()
                if m:
                    print(f"described {m} front pictures", flush=True)
            except Exception as e:
                print("tagger:", e, flush=True)
            time.sleep(600)
    threading.Thread(target=tagger, daemon=True).start()
    import telegram_bot
    app.bot = telegram_bot.Bot(app)
    app.bot.start()
    import update_notifier
    update_notifier.start(app)
    import dues
    def releases():                     # every change to the shop program's files becomes a numbered release the branches download
        time.sleep(30)
        import pos_release
        while True:
            guard.beat("releases")
            try:
                r = pos_release.refresh(app.store.base_dir)
                if r:
                    print("pos release r%d" % r, flush=True)
            except Exception as e:
                guard.report("pos release", e)
            time.sleep(60)
    threading.Thread(target=releases, daemon=True, name="releases").start()
    guard.start(app)                    # the guard: checks everything every 5 minutes, repairs, tells the owner
    dues.start(app)                     # debt reminders: WhatsApp the day before, Telegram call list on the day
    app.store.notify_cb = app.bot.notify        # every sale, reservation and restock reminder reaches the owner on Telegram
    app.store.invoice_cb = app.bot.invoice_notice   # every sale from the shop: its invoice card with «📤 واتساب العميل»
    app.store.piece_cb = app.bot.piece_alert     # a new piece asks for its photos, sent straight from the phone
    app.store.price_cb = app.bot.price_posted    # every new gold price is posted in the shop's channel
    app.store.sold_cb = app.bot.channel_sold     # a sold piece's post in the shop's channel becomes "تم البيع"
    app.agent.notify = app.bot.notify            # complaints from customers and the assistant's spending cap reach the owner
    try:                                         # strict: old electronic invoices are cleared at every start too
        import invoice_link
        invoice_link.prune(app.store)
    except Exception as e:
        guard.report("invoice files", e)
    while True:
        time.sleep(3600)
        try:
            guard.daily_backup(app)
        except Exception as e:
            guard.report("daily backup", e)
        try:                                     # electronic invoices older than 60 days leave the server (the shop keeps them)
            import invoice_link
            invoice_link.prune(app.store)
        except Exception as e:
            guard.report("invoice files", e)


if __name__ == "__main__":
    main()
