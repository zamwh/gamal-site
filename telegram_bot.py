"""Telegram bot for the shop's staff only: sale/reservation/restock notices, piece photos from the phone, the internal
agent, and the shop's channel. Customers never talk to it: they follow the channel, whose posts lead to the sales team
on WhatsApp and to the website. Anyone else writing to the bot gets a short note pointing there (no AI).
Long-polling with the standard library only. Settings live in the shop database (setting "telegram")."""
import hmac, json, mimetypes, os, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request, uuid

API = "https://api.telegram.org/bot{}/{}"


def cfg(store):
    c = store.setting("telegram", {}) or {}
    c.setdefault("staff", {})
    return c


LINK_TTL, LINK_TRIES, LINK_HOUR = 600, 10, 30        # an official's code: 10 minutes, dies after 10 wrong tries; 30 wrong tries an hour in all


def link_code(store):
    """The code shown in the admin panel for linking an official: a fresh one each 10 minutes. (code, seconds left)"""
    c = cfg(store)
    left = int(float(c.get("link_until") or 0) - time.time())
    if not c.get("link_code") or left < 60 or left > LINK_TTL:
        c["link_code"], c["link_until"], c["link_bad"] = f"{secrets.randbelow(900000) + 100000}", time.time() + LINK_TTL, 0
        store.set_setting("telegram", c)
        store.db.commit()
        left = LINK_TTL
    return c["link_code"], left


class Bot(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.offset = 0
        self.mode = {}          # staff chat id -> "staff" | "customer"
        self.status = "stopped"
        self.last_ok = 0.0
        self.username = ""
        self.waiting = {}       # staff chat id -> (piece code, photo role) after pressing a photo button
        self.pw_wait = {}       # owner chat id -> time, while the owner types the new admin-panel password
        self.tech_wait = {}     # owner chat id -> time, while the owner types a problem or a request for the smart technician
        self.price_wait = {}    # staff chat id -> {"step": "buy"|"sell", "buy": n} while the gold price is typed in two messages
        self.inv_wait = {}      # staff chat id -> time, while an invoice number is typed («🧾 الفواتير»)
        self.vip_wait = {}      # staff chat id -> {"step": "name"|"phone", "name": ...} while a premium customer is added
        self.dom_wait = {}      # staff chat id -> time, after pressing «✏️ اكتب الدومين الجديد»
        self.hero_wait = {}     # staff chat id -> {"slot": 0..2} after pressing «الصورة N» in «صور الواجهة»
        self.link_wait = {}     # staff chat id -> {"kind": "video"|"arrival"} while the piece code of a hero video / new-arrival photo is typed
        self._ch_last = 0       # last channel check
        self._pub = {}          # chat -> last time the "staff only" note went out
        self.pin_wait = {}      # owner chat id -> time, while the owner types the panel's 6-digit number

    # ---------- telegram calls
    def call(self, token, method, data=None, timeout=35):
        req = urllib.request.Request(API.format(token, method), json.dumps(data or {}).encode(),
                                     {"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())

    def send(self, token, chat, text, buttons=None, markup=None):
        d = {"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True}
        if buttons:
            d["reply_markup"] = {"inline_keyboard": [[b] for b in buttons]}
        elif markup:
            d["reply_markup"] = markup
        try:
            self.call(token, "sendMessage", d)
        except Exception as e:
            print("telegram send:", e, flush=True)

    def upload(self, token, method, fields, files):
        """multipart call with photo files: files = {field name: path}. Returns Telegram's answer; raises on refusal."""
        bnd = uuid.uuid4().hex
        body = b""
        for k, v in fields.items():
            body += f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, path in files.items():
            with open(path, "rb") as f:
                data = f.read()
            body += (f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{os.path.basename(path)}\"\r\n"
                     f"Content-Type: {mimetypes.guess_type(path)[0] or ('application/octet-stream' if method == 'sendDocument' else 'image/jpeg')}\r\n\r\n").encode() + data + b"\r\n"
        body += f"--{bnd}--\r\n".encode()
        req = urllib.request.Request(API.format(token, method), body, {"Content-Type": f"multipart/form-data; boundary={bnd}"})
        return json.loads(urllib.request.urlopen(req, timeout=90).read())

    def send_photo(self, token, chat, path, caption, buttons=None):
        fields = {"chat_id": str(chat), "caption": caption[:1000]}
        if buttons:
            fields["reply_markup"] = json.dumps({"inline_keyboard": [[b] for b in buttons]}, ensure_ascii=False)
        try:
            self.upload(token, "sendPhoto", fields, {"photo": path})
        except Exception as e:
            print("telegram photo:", e, flush=True)
            self.send(token, chat, caption, buttons)

    def notify(self, text):
        """Owner/staff notices (sales, reservations, restock). Sent in the background, never blocks a sale."""
        def go():
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                token = (c.get("token") or "").strip()
                if not token or not c.get("enabled", True):
                    return
                for chat in list((c.get("staff") or {}).keys()):
                    if chat not in (c.get("muted") or []):
                        self.send(token, chat, text)
            except Exception as e:
                print("telegram notify:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()

    def _file_notice(self):
        """A one-time message to the owner: whatever NOTIFY.txt (next to this file) says, sent once per change."""
        import hashlib
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "NOTIFY.txt")
        if not os.path.exists(path):
            return
        raw = open(path, "rb").read()
        sha = hashlib.sha1(raw).hexdigest()
        with self.app.lock:
            if self.app.store.setting("notice_sha", "") == sha:
                return
        text = raw.decode("utf-8", "ignore").strip()
        if text and self.notify_update(text):
            with self.app.lock:
                self.app.store.set_setting("notice_sha", sha)
                self.app.store.db.commit()

    def notify_update(self, text):
        """Send a confirmed GitHub pull report; return True if Telegram accepts it."""
        try:
            with self.app.lock:
                c = cfg(self.app.store)
            token = (c.get("token") or "").strip()
            if not token or not c.get("enabled", True):
                return False
            muted = {str(x) for x in (c.get("muted") or [])}
            chats = [str(chat) for chat in (c.get("staff") or {}) if str(chat) not in muted]
            if not chats:
                return False
            delivered = False
            for chat in chats:
                try:
                    result = self.call(token, "sendMessage", {
                        "chat_id": chat, "text": text[:3900], "disable_web_page_preview": True
                    }, timeout=20)
                    delivered = bool(result.get("ok")) or delivered
                except Exception:
                    print("telegram update report failed", flush=True)
            return delivered
        except Exception:
            print("telegram update report failed", flush=True)
            return False

    def _on_due(self, token, q):
        """A button under a debt call card (dues.py): the staff writes down the result of the call."""
        import dues
        try:
            self.call(token, "answerCallbackQuery", {"callback_query_id": q["id"]})
        except Exception:
            pass
        who = str(q.get("from", {}).get("id", ""))
        with self.app.lock:
            c = cfg(self.app.store)
        if who not in (c.get("staff") or {}) and str(q["message"]["chat"]["id"]) not in (c.get("staff") or {}):
            return
        name = (q.get("from", {}).get("first_name") or q.get("from", {}).get("username") or "").strip()
        res = dues.on_callback(self.app, q, name)
        if res is None:
            return
        m = q["message"]
        edit = {"chat_id": m["chat"]["id"], "message_id": m["message_id"], "disable_web_page_preview": True}
        if isinstance(res, dict):                      # «change the result»: the card comes back with its buttons
            today = dues.local_now().date().isoformat()
            t, kb = dues._card(res["phone"], {"name": res["name"], "owed": res["owed"], "due": today, "status": None}, today)
            edit.update(text=t, reply_markup={"inline_keyboard": kb})
        else:
            phone = (q.get("data") or "").split(":", 2)[2]
            edit.update(text=res, reply_markup={"inline_keyboard": [[{"text": "🔄 غيّر النتيجة", "callback_data": "dc:re:" + phone}]]})
        try:
            self.call(token, "editMessageText", edit)
        except Exception as e:
            print("dues edit:", e, flush=True)

    def notify_card(self, text, buttons):
        """A short notice with buttons (e.g. a phone call's card: the details only when the owner taps)."""
        def go():
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                token = (c.get("token") or "").strip()
                if not token or not c.get("enabled", True):
                    return
                for chat in list((c.get("staff") or {}).keys()):
                    if chat not in (c.get("muted") or []):
                        self.send(token, chat, text, buttons)
            except Exception as e:
                print("telegram card:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()

    # ---------- piece photos from the phone: buttons -> send a photo -> saved in its place on the site
    ROLES = (("card", "صورة المخمل"), ("macro", "اللقطة القريبة"), ("orig", "الصورة الأصلية"))

    def _photo_buttons(self, code):
        import core
        with self.app.lock:
            r = core.piece_roles(self.app.store.piece(code))
        return [{"text": ("✓ " if r.get(k) else "+ ") + name, "callback_data": f"ph:{code}:{k}"} for k, name in self.ROLES]

    def piece_alert(self, code):
        """New piece entered in the shop program: ask for its photos."""
        def go():
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                    p = self.app.store.piece(code)
                token = (c.get("token") or "").strip()
                if not token or not c.get("enabled", True):
                    return
                text = (f"قطعة جديدة {p['code']}\n{p['title'] or p['type']} · {float(p['weight']):.2f} جم\n"
                        "اضغط نوع الصورة وأرسلها، وتنزل في الموقع على طول.")
                for chat in list((c.get("staff") or {}).keys()):
                    self.send(token, chat, text, self._photo_buttons(code))
            except Exception as e:
                print("piece_alert:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()

    def _save_photo(self, token, chat, msg, code, role):
        import core, media
        from web import media_dir
        fid = None
        if msg.get("photo"):
            fid = msg["photo"][-1]["file_id"]
        elif (msg.get("document") or {}).get("mime_type", "").startswith("image/"):
            fid = msg["document"]["file_id"]
        if not fid:
            return self.send(token, chat, "أرسل صورة.")
        f = self.call(token, "getFile", {"file_id": fid})["result"]
        raw = urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{f['file_path']}", timeout=60).read()
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(raw))
        im.load()
        with self.app.lock:
            s = self.app.store
            logo = getattr(self.app, "base_logo", None) or os.path.join(os.path.dirname(os.path.abspath(__file__)), "site", "img", "logo_night.png")
            name = media.save_image(im, media_dir(s), logo, None, role != "card")
            owner = s.one("SELECT id FROM users WHERE role='owner' ORDER BY id LIMIT 1")["id"]
            p = s.set_piece_photos(owner, code, {role: name})
        self.waiting.pop(chat, None)
        names = dict(self.ROLES)
        miss = [names[k] for k, v in core.piece_roles(p).items() if not v]
        import tg_channel
        with self.app.lock:
            ch = tg_channel.get(self.app.store)
            to_channel = (not miss and ch.get("id") and ch.get("auto", True) and p["status"] == "available"
                          and p["show_online"] and not tg_channel.posted(self.app.store, code))
        self.send(token, chat, f"تم حفظ {names[role]} للقطعة {code} ونزلت في الموقع."
                  + (f"\nباقي: {'، '.join(miss)}" if miss else "\nصور القطعة كاملة." + (" وبتنزل في قناة المحل خلال دقيقة." if to_channel else "")),
                  self._photo_buttons(code) if miss else None)

    def _pending_list(self, token, chat, kind="none", mid=None):
        """kind "none": pieces with no photo at all; "partial": a photo is in, the velvet/close-up/original missing."""
        import ops, staff_menu
        with self.app.lock:
            rows = ops.missing_photos(self.app.store, 10, kind)
            part = len(ops.missing_photos(self.app.store, 400, "partial")) if kind == "none" else 0
        if kind == "none":
            head = (f"{staff_menu._pcs(len(rows))} بدون أي صورة، تحت كل وحدة أزرار الصور." if rows else "كل القطع لها صور.") \
                + (f"\nوفيه {staff_menu._pcs(part)} ناقصها صورة المخمل أو القريبة: اضغط «ناقصها مخمل أو قريبة»." if part else "")
        else:
            head = f"{staff_menu._pcs(len(rows))} ناقصها صورة، تحت كل وحدة أزرار الصور." if rows else "ما فيه قطع ناقصها صور."
        self._edit(token, chat, mid, head, staff_menu.section_kb("القطع والصور"))
        for r in rows:
            self.send(token, chat, f"{r['code']} · {r['title']} · {r['weight']:.2f} جم", self._photo_buttons(r["code"]))

    def _edit(self, token, chat, mid, text, kb):
        """Rewrite a section's message in place; a new message when there is none to rewrite."""
        if mid:
            try:
                return self.call(token, "editMessageText", {"chat_id": chat, "message_id": mid, "text": text[:4000],
                                                            "reply_markup": kb, "disable_web_page_preview": True})
            except urllib.error.HTTPError as e:
                if "not modified" in e.read().decode(errors="ignore"):
                    return None
            except Exception as e:
                print("edit:", e, flush=True)
        return self.send(token, chat, text, markup=kb)

    def _staff_menu(self, token, chat, uid, text, mid=None):
        """The staff sections (keyboard under the chat) and their options (inside the chat). True when handled."""
        import staff_menu
        app = self.app
        if text.startswith("o:"):
            self._officials(token, chat, uid, text, mid)
            return True
        if text.startswith(("c:", "t:")):
            self._control(token, chat, uid, text, mid)
            return True
        if text.startswith("w:"):
            self._orders(token, chat, uid, text, mid)
            return True
        if text.startswith("v:"):
            self._invoices(token, chat, text, mid)
            return True
        sec = staff_menu.section_name(text)
        if sec == "الفواتير":
            import invoices_tg
            self.send(token, chat, invoices_tg.INTRO, markup=invoices_tg.kb_main())
            return True
        if sec == "التحكم":
            import control
            self.send(token, chat, control.INTRO, markup=control.kb(app))
            return True
        if sec == "سعر الذهب":
            import control
            t, k = control.group_view("pr")
            self.send(token, chat, t, markup=k)
            return True
        if sec == "الأجهزة الجديدة":
            self._control(token, chat, uid, "c:nd")
            return True
        if text in staff_menu.INNER:                                 # a section opened from inside another one
            sec = staff_menu.INNER[text]
            with app.lock:
                muted = uid in (cfg(app.store).get("muted") or [])
            self._edit(token, chat, mid, staff_menu.INTRO[sec], staff_menu.section_kb(sec, muted if sec == "التنبيهات" else None))
            return True
        if sec == "قناة المحل" or text == "s:ch":
            self._channel_cmd(token, chat, uid, "/channel")
            return True
        if sec:                                                      # a section button
            with app.lock:
                muted = uid in (cfg(app.store).get("muted") or [])
            self.send(token, chat, staff_menu.INTRO[sec], markup=staff_menu.section_kb(sec, muted if sec == "التنبيهات" else None))
            return True
        if text in ("p:none", "p:part"):
            self._pending_list(token, chat, "none" if text == "p:none" else "partial", mid)
            return True
        if text in ("n:on", "n:off"):
            with app.lock:
                c = cfg(app.store)
                m = [x for x in (c.get("muted") or []) if x != uid] + ([uid] if text == "n:off" else [])
                c["muted"] = m
                app.store.set_setting("telegram", c)
            self._edit(token, chat, mid, "وقفت التنبيهات عندك. تقدر تشغلها من نفس الزر." if text == "n:off" else "رجعت التنبيهات عندك: يوصلك كل بيع وكل حجز.",
                       staff_menu.section_kb("التنبيهات", text == "n:off"))
            return True
        if text in staff_menu.SECTION_OF or text in staff_menu.BUTTONS or text in staff_menu.ALONE:
            name = staff_menu.SECTION_OF.get(text)
            muted = False
            try:
                with app.lock:
                    muted = uid in (cfg(app.store).get("muted") or [])
                    rep = staff_menu.render(app, text)
            except Exception as e:
                print("report:", text, e, flush=True)
                rep = "ما قدرت أطلع التقرير الحين."
            if name:
                self._edit(token, chat, mid, rep or "ما فيه بيانات.", staff_menu.section_kb(name, muted if name == "التنبيهات" else None))
            else:
                self.send(token, chat, rep or "ما فيه بيانات.")
            return True
        return False

    # ---------- «🧾 الفواتير»: by number or by date (month, then day), the invoice on the approved design, PDF, WhatsApp
    def _invoices(self, token, chat, text, mid=None):
        import invoices_tg as V
        app = self.app
        try:
            if text == "v:menu":
                return self._edit(token, chat, mid, V.INTRO, V.kb_main())
            if text == "v:num":
                self.inv_wait[chat] = time.time()
                return self._edit(token, chat, mid, "🔎 اكتب رقم الفاتورة (مثل DS000012)، أو جزء منه:", {"inline_keyboard": [V._back("v:menu")]})
            if text.startswith("v:i:"):
                return self._invoice_card(token, chat, text[4:])
            if text.startswith("v:p:"):
                with app.lock:
                    inv, _, _ = V.card(app.store, text[4:])
                p = V.pdf_file(inv)
                try:
                    self.upload(token, "sendDocument", {"chat_id": str(chat), "caption": "📄 فاتورة %s (نسخة العميل + نسخة المحل، A5)" % inv["number"]},
                                {"document": p})
                finally:
                    try:
                        os.remove(p)
                        os.rmdir(os.path.dirname(p))
                    except OSError:
                        pass
                return None
            with app.lock:
                if text == "v:cal":
                    body, kb = V.months(app.store)
                elif text.startswith("v:m:"):
                    body, kb = V.days(app.store, text[4:])
                elif text.startswith("v:d:"):
                    body, kb = V.day_list(app.store, text[4:])
                elif text == "v:last":
                    body, kb = V.last(app.store)
                else:
                    body, kb = V.INTRO, V.kb_main()
            return self._edit(token, chat, mid, body, kb)
        except Exception as e:
            import traceback
            print("invoices:", text, traceback.format_exc(), flush=True)
            why = "الفاتورة غير موجودة" if "غير موجودة" in str(e) else (type(e).__name__ + ": " + str(e))[:160]
            return self.send(token, chat, "ما قدرت أفتح الفاتورة الحين. جرّب بعد شوي.\n(السبب: %s)" % why)

    def _invoice_card(self, token, chat, server_number):
        import invoices_tg as V
        with self.app.lock:
            inv, cap, buttons = V.card(self.app.store, server_number)
        return self.send(token, chat, cap, markup={"inline_keyboard": [[b] for b in buttons]})

    def invoice_notice(self, server_number):
        """After every sale from the shop: the invoice card with «📤 واتساب العميل» to each staff member (in the background)."""
        def go():
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                token = (c.get("token") or "").strip()
                if not token or not c.get("enabled", True):
                    return
                for chat in list((c.get("staff") or {}).keys()):
                    if chat not in (c.get("muted") or []):
                        self._invoice_card(token, chat, server_number)
            except Exception as e:
                print("telegram invoice notice:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()

    def _invoice_search(self, token, chat, text):
        import invoices_tg as V
        with self.app.lock:
            num, msg, kb = V.search(self.app.store, text)
        if num:
            return self._invoice_card(token, chat, num)
        return self.send(token, chat, msg, markup=kb)

    # ---------- full control from the chat (control.py): status, switches, price, premium customers, calls, backup, restart
    def _control(self, token, chat, uid, text, mid=None):
        import control
        app = self.app
        try:
            if text == "c:menu":
                return self._edit(token, chat, mid, control.INTRO, control.kb(app))
            if text == "c:pw":
                if not self._is_owner(chat):
                    return self._edit(token, chat, mid, "تغيير كلمة السر للمالك فقط.", control._back())
                self.pw_wait[chat] = time.time()
                return self._edit(token, chat, mid, "🔑 اكتب كلمة السر الجديدة للوحة التحكم (8 خانات أو أكثر). ما تحتاج القديمة، وأحذف رسالتك بعد ما أحفظها.",
                                  control._back([[{"text": "🔢 الرقم السري قبل كلمة السر", "callback_data": "c:pin"}], [{"text": "إلغاء", "callback_data": "c:g:sys"}]]))
            if text == "c:pin":                              # the 6-digit number on the panel's first screen (pin_gate.py)
                import pin_gate
                if not self._is_owner(chat):
                    return self._edit(token, chat, mid, "الرقم السري للمالك فقط.", control._back())
                self.pw_wait.pop(chat, None)
                self.pin_wait[chat] = time.time()
                return self._edit(token, chat, mid, "🔢 الرقم السري للوحة الإدارة %s.\n\nاكتب هنا 6 أرقام. تطلبها اللوحة قبل اسم المستخدم وكلمة السر، وأحذف رسالتك بعد ما أحفظه.\n"
                                  "نسيته؟ ترجع هنا وتحط غيره." % ("مفعّل ✅" if pin_gate.is_set(app.store) else "غير مفعّل للحين"),
                                  control._back([[{"text": "إلغاء", "callback_data": "c:g:sys"}]]))
            if text.startswith(("t:ap:", "t:no:")) and (self.tech_wait.get(chat) or {}).get("mode") == "after":
                self.tech_wait.pop(chat, None)      # applied or dropped: what the owner types next is not for the technician
            if text.startswith("t:") or text in ("c:tk", "c:tka", "c:tkb", "c:tkc", "c:tkl", "c:tkr", "c:tkry", "c:tke", "c:tkgo"):
                return self._tech_cb(token, chat, mid, text)
            if text == "c:up" or text.startswith("c:up"):
                return self._updates_cb(token, chat, mid, text)
            if text.startswith("c:g:"):
                t, k = control.group_view(text[4:])
                return self._edit(token, chat, mid, t, k)
            if text == "c:st":
                with app.lock:
                    t = control.status(app)
                return self._edit(token, chat, mid, t, control._back([[{"text": "🔁 تحديث", "callback_data": "c:st"}]]))
            if text in ("c:ai", "c:vo", "c:ph", "c:wa"):
                with app.lock:
                    t, k = control.state_view(app, text[2:])
                return self._edit(token, chat, mid, t, k)
            if text == "c:wachk" and getattr(app, "wa", None):      # the WhatsApp link, step by step (reads Meta; outside the lock)
                try:
                    t = app.wa.check_text()
                except Exception as e:
                    t = "ما قدرت أفحص الربط: " + str(e)[:120]
                return self._edit(token, chat, mid, t, control._back([[{"text": "🔁 افحص مرة ثانية", "callback_data": "c:wachk"}],
                                                                       [{"text": "💬 الواتساب", "callback_data": "c:wa"}]]))
            if text == "c:wareh" and getattr(app, "wa", None):      # tough customers through the real model, nothing sent on WhatsApp
                def _run(chat=chat, token=token):
                    try:
                        out = app.wa.rehearse()
                    except Exception as e:
                        out = "ما قدرت أجرّب: " + str(e)[:150]
                    for i in range(0, len(out), 3800):
                        self.send(token, chat, out[i:i + 3800])
                threading.Thread(target=_run, daemon=True).start()
                return self._edit(token, chat, mid, "🧪 أجرّب الوكيل على 14 زبون صعب (بدون ما ينرسل شي لأحد)… النتيجة توصلك خلال دقيقة.",
                                  control._back([[{"text": "💬 الواتساب", "callback_data": "c:wa"}]]))
            if text in ("c:tai", "c:tvo", "c:tph", "c:twa"):
                control.toggle(app, text[3:])
                with app.lock:
                    t, k = control.state_view(app, text[3:])
                return self._edit(token, chat, mid, "تم ✅\n" + t, k)
            if text in ("c:so", "c:so0", "c:so1", "c:soy"):         # the store: hidden until its official launch
                if text != "c:so" and not self._is_owner(chat):
                    return self._edit(token, chat, mid, "إطلاق المتجر وإخفاؤه لصاحب المحل فقط.", control._back())
                if text == "c:so1":
                    return self._edit(token, chat, mid, "متأكد؟ الموقع كامل يفتح لكل الناس على طول، ويقدرون يحجزون ويشترون منه.",
                                      control._back([[{"text": "نعم، أطلق المتجر", "callback_data": "c:soy"}, {"text": "لا", "callback_data": "c:so"}]]))
                t, k = control.site_view(app, {"c:soy": True, "c:so0": False}.get(text))
                return self._edit(token, chat, mid, t, k)
            if text == "c:nd":
                t, k = control.devices_view(app)
                return self._edit(token, chat, mid, t, k)
            if text.startswith("c:dk"):                              # the sellers' devices (desk.py)
                import desk
                note, by = "", ""
                try:
                    with app.lock:
                        by = str((cfg(app.store).get("staff") or {}).get(str(chat)) or "")[:40] + " (تليجرام)"
                        if text in ("c:dkon", "c:dkoff"):
                            if not self._is_owner(chat):
                                raise desk.GoldError("تشغيل كاشير البائعين وإيقافه لصاحب المحل فقط.")
                            desk.switch(app.store, text == "c:dkon", by)
                        elif text == "c:dkgo":
                            desk.go_on(app.store)
                            app.store.db.commit()
                            note = "✅ انفتح البيع عند البائعين."
                        elif text.startswith(("c:dk1:", "c:dk0:")):
                            d = desk.decide(app.store, text[6:], text.startswith("c:dk1:"), by)
                            note = ("✅ وافقت على جهاز %s (%s)." if text.startswith("c:dk1:") else "⛔ انوقف جهاز %s (%s).") % (d["who"] or "", d["name"])
                except desk.GoldError as e:
                    note = "⚠️ " + str(e)
                t, k = (control.devices_view if text.startswith("c:dk1:") or note.startswith("⛔") and any(control.new_devices(app)) else control.desk_view)(app, note)
                return self._edit(token, chat, mid, t, k)
            if text == "c:ft" or text.startswith("c:f:"):
                if text.startswith("c:f:"):
                    try:
                        control.feature_flip(app, text[4:])
                    except Exception:
                        pass
                t, k = control.features_view(app)
                return self._edit(token, chat, mid, t, k)
            if text.startswith("c:pr1:") or text.startswith("c:pr0:"):      # a new install asked to be linked
                import pos_sync as _ps
                parts = text.split(":")
                with app.lock:
                    pr = _ps.pair_decide(app.store, parts[2], text.startswith("c:pr1:"), parts[3] if len(parts) > 3 else None)
                if not pr:
                    return self._edit(token, chat, mid, "⌛ طلب الربط هذا انتهى. افتح البرنامج مرة ثانية ويوصلك طلب جديد.", None)
                return self._edit(token, chat, mid, (f"✅ انربط «{pr.get('name') or 'الكمبيوتر'}» بالسيرفر. خلال دقيقة يبدأ يرسل ويستقبل لحاله."
                                                     if pr["status"] == "approved" else f"❌ رفضت ربط «{pr.get('name') or 'الكمبيوتر'}»."), None)
            if text == "c:dmr":                       # the domain was renewed: one more year from its old end
                import datetime as _dt, guard as _g
                with app.lock:
                    exp = str(app.store.setting("domain_expires") or _g.DOMAIN_EXPIRES)[:10]
                    d = _dt.date.fromisoformat(exp)
                    new = d.replace(year=d.year + 1) if not (d.month == 2 and d.day == 29) else d.replace(year=d.year + 1, day=28)
                    app.store.set_setting("domain_expires", new.isoformat())
                    app.store.set_setting("domain_warned", None)
                    app.store.db.commit()
                return self._edit(token, chat, mid, f"✅ تمام. التذكير الجاي قبل {new.isoformat()} بشهر.", None)
            if text == "c:prs":                       # the morning question: same price as the last one
                with app.lock:
                    p = app.store.current_prices()
                if not p:
                    return self._edit(token, chat, mid, "ما فيه سعر سابق. اضغط «سعر جديد».", control._back([[{"text": "✏️ سعر جديد", "callback_data": "c:pr"}]]))
                t = control.save_price(app, float(p["k21_buy"]), float(p["k21_sell"]), float(p["pound_buy"] or 0) or None, float(p["pound_sell"] or 0) or None,
                                       float(p["k24_buy"] or 0) or None, float(p["k24_sell"] or 0) or None)
                return self._edit(token, chat, mid, t, None)
            if text == "c:pr":
                with app.lock:
                    p = app.store.current_prices()
                cur = ("الحالي: شراء {:,.0f} · بيع {:,.0f} ({})".format(float(p["k21_buy"]), float(p["k21_sell"]), str(p["created_at"])[:16])
                       if p else "ما فيه سعر مسجل.")
                self.price_wait[chat] = {"step": "buy", "ts": time.time()}
                return self._edit(token, chat, mid, "💰 سعر جرام 21\n" + cur + "\n\n1️⃣ اكتب سعر الشراء الحين (رقم بس):",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:prx"}]]))
            if text == "c:prk":
                w = self.price_wait.get(chat) or {}
                if w.get("step") not in ("pbuy", "b24"):
                    self.price_wait.pop(chat, None)
                    return self._edit(token, chat, mid, "انتهت جلسة السعر. اضغط «💰 تحديث سعر الذهب» من جديد.", control._back())
                if w["step"] == "pbuy":                   # the pound is worked out; the bars' gram is still to be asked
                    self._edit(token, chat, mid, "الجنيه: جرام × 8.", None)
                    return self._ask24(token, chat, dict(w, pbuy=None, psell=None))
                self.price_wait.pop(chat, None)
                return self._edit(token, chat, mid, control.save_price(app, w["buy"], w["sell"], w.get("pbuy"), w.get("psell")), control._back())
            if text == "c:prp":
                return self._edit(token, chat, mid, self._post_price(token), control._back())
            if text == "c:prx":
                self.price_wait.pop(chat, None)
                return self._edit(token, chat, mid, "انلغى تحديث السعر.", control._back())
            if text == "c:dm":
                self.dom_wait.pop(chat, None)
                with app.lock:
                    t, k = control.domain_view(app)
                return self._edit(token, chat, mid, t, k)
            if text == "c:dme":
                self.dom_wait[chat] = time.time()
                return self._edit(token, chat, mid, "🌐 اكتب الدومين الجديد، مثل almshrqi.com",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:dm"}]]))
            if text == "c:hero":
                t, k = control.hero_view(app)
                return self._edit(token, chat, mid, t, k)
            if text in ("c:gd", "c:gdr"):
                import guard
                if text == "c:gdr":
                    res = guard.tick(app, notify=lambda x: None)
                else:
                    with app.lock:
                        res = (app.store.setting("guard_last", {}) or {}).get("res") or guard.run_checks(app)
                bad = [r for r in res if not r["ok"]]
                errs = guard.recent(3)
                t = "🩺 الدعم الفني\n\n" + guard.board(res) + ("\n\nآخر الأخطاء:\n" + "\n".join("• %s: %s" % (e["where"], e["msg"][:80]) for e in errs) if errs else "")
                t += "\n\n" + ("كل شي سليم ✅" if not bad else "فيه %d مشكلة ⚠️ (الحارس يحاول يصلحها بنفسه ويخبرك)" % len(bad))
                return self._edit(token, chat, mid, t[:3900], control._back([[{"text": "🔧 افحص وأصلح الآن", "callback_data": "c:gdr"}], [{"text": "💾 نسخة احتياطية الآن", "callback_data": "c:gdb"}]]))
            if text == "c:gdb":
                import guard
                _, note, ok = guard.backup_job(app)
                return self._edit(token, chat, mid, "💾 " + note + (" وأرسلتها لك في تليجرام." if ok else ""), control._back([[{"text": "↩️ الدعم الفني", "callback_data": "c:gd"}]]))
            if text == "c:cats":
                with app.lock:
                    t, k = control.cats_view(app)
                return self._edit(token, chat, mid, t, k)
            if text == "c:cpm":
                t, k = control.prompts_view()
                return self._edit(token, chat, mid, t, k)
            if text.startswith("c:pm:"):
                import cat_prompts as cp
                key = text[5:]
                keys = [k for k, _, _ in cp.KINDS] if key == "all" else ([key] if key in cp.NAME else [])
                for k in keys:
                    body = cp.prompt(k).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    try:
                        self.call(token, "sendMessage", {"chat_id": chat, "parse_mode": "HTML", "disable_web_page_preview": True,
                                                         "text": "📋 " + cp.NAME[k] + "\n<pre>" + body + "</pre>"})
                    except Exception as e:
                        print("telegram prompt:", e, flush=True)
                return
            if text.startswith("c:cp:") and text[5:] in __import__("cat_prompts").SITE_KEYS:
                import cat_prompts as cp
                self.hero_wait[chat] = {"kind": "cat", "cat": text[5:], "ts": time.time()}
                return self._edit(token, chat, mid, "🗂️ أرسل الحين صورة قسم «%s» (الأفضل مربعة 1:1، وكـ «ملف» عشان تبقى جودتها)." % cp.NAME[text[5:]],
                                  control._back([[{"text": "إلغاء", "callback_data": "c:cats"}]]))
            if text == "c:cp0":
                return self._edit(token, chat, mid, "⚠️ أرجّع كل صور الأقسام للصور الافتراضية؟ الصور اللي رفعتها تختفي من الموقع (تقدر ترجعها بعدها بزر «تراجع»).",
                                  control._back([[{"text": "نعم، رجّعها افتراضية", "callback_data": "c:cp0y"}], [{"text": "لا، خلها", "callback_data": "c:cats"}]]))
            if text == "c:cp0y":
                control.clear_cats(app)
                with app.lock:
                    t, k = control.cats_view(app)
                k["inline_keyboard"].insert(0, [{"text": "↩️ تراجع، رجّع صوري", "callback_data": "c:cpu"}])
                return self._edit(token, chat, mid, "✅ رجعت صور الأقسام للافتراضية.\n\n" + t, k)
            if text == "c:cpu":
                n = control.undo_cats(app)
                with app.lock:
                    t, k = control.cats_view(app)
                return self._edit(token, chat, mid, ("✅ رجعت صورك (%d)." % n if n else "ما فيه شي أتراجع عنه. جرّب «🔎 استرجاع صوري».") + "\n\n" + t, k)
            if text == "c:cpr":
                import cat_prompts as cp
                from web import media_dir
                files = control.orphan_cat_files(app)[:10]
                if not files:
                    with app.lock:
                        dd = media_dir(app.store)
                    tot = len([n for n in os.listdir(dd) if n.startswith("ct_")])
                    return self._edit(token, chat, mid, "🔎 ما لقيت صور محفوظة تنرجع (ملفات صور الأقسام في السيرفر: %d)." % tot, control._back([[{"text": "↩️ صور الأقسام", "callback_data": "c:cats"}]]))
                self._edit(token, chat, mid, "🔎 لقيت %d صورة. أرسلتها لك تحت، وتحت كل صورة اضغط القسم اللي تبغاها له." % len(files), control._back([[{"text": "↩️ صور الأقسام", "callback_data": "c:cats"}]]))
                with app.lock:
                    d = media_dir(app.store)
                sites = [(k, n) for k, n, s in cp.KINDS if s]
                for f in files:
                    kb = [[{"text": n, "callback_data": "c:cpa:%s:%s" % (f, k)} for k, n in sites[i:i + 3]] for i in range(0, len(sites), 3)]
                    try:
                        self.upload(token, "sendPhoto", {"chat_id": str(chat), "caption": "لأي قسم هذي الصورة؟",
                                                         "reply_markup": json.dumps({"inline_keyboard": kb}, ensure_ascii=False)},
                                    {"photo": os.path.join(d, f)})
                    except Exception as e:
                        print("telegram orphan photo:", e, flush=True)
                return None
            if text.startswith("c:cpa:"):
                import cat_prompts as cp
                from web import media_dir
                _, _, stem, key = (text.split(":") + ["", ""])[:4]
                with app.lock:
                    d = media_dir(app.store)
                name = stem
                if re.fullmatch(r"ct_\d+_[0-9a-f]{10}\.(jpg|png|webp)", stem) and key in cp.SITE_KEYS and os.path.exists(os.path.join(d, name)):
                    with app.lock:
                        cur = dict(app.store.setting("cat_imgs", None) or {})
                        cur[key] = name
                        app.store.set_setting("cat_imgs", cur)
                        app.store.db.commit()
                    return self.send(token, chat, "✅ رجعت الصورة لقسم «%s» في الموقع." % cp.NAME[key])
                return self.send(token, chat, "ما لقيت هذي الصورة.")
            if text == "c:hv":
                self.hero_wait[chat] = {"kind": "video", "ts": time.time()}
                return self._edit(token, chat, mid, "🎬 أرسل الحين فيديو الواجهة.\nالأفضل ترسله كـ «ملف» (File) عشان تبقى جودته كما هي، وبحجم أقل من 20 ميجا. الصوت يُحذف والفريمات تبقى كما هي.",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:hero"}]]))
            if text == "c:ha":
                self.hero_wait[chat] = {"kind": "arrival", "ts": time.time()}
                return self._edit(token, chat, mid, "✨ أرسل الحين صورة «وصل حديثاً» (صورة واضحة للقطعة، الأفضل كـ «ملف» عشان تبقى جودتها).",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:hero"}]]))
            if text == "c:hvl":
                self.link_wait[chat] = {"kind": "video", "ts": time.time()}
                return self._edit(token, chat, mid, "🔗 اكتب رمز القطعة اللي ينفتح عند الضغط على الفيديو (مثل D000123)، أو 0 عشان ما ينفتح شيء.",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:hero"}]]))
            if text == "c:hvx":
                control.clear_hero_video(app)
                t, k = control.hero_view(app)
                return self._edit(token, chat, mid, "✅ انشال الفيديو، رجعت صور الواجهة.\n\n" + t, k)
            if text in ("c:h1", "c:h2", "c:h3"):
                self.hero_wait[chat] = {"kind": "slot", "slot": int(text[3]) - 1, "ts": time.time()}
                return self._edit(token, chat, mid, f"🖼️ أرسل الحين الصورة {text[3]} (صورة عريضة وواضحة).",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:hero"}]]))
            if text == "c:h0":
                with app.lock:
                    app.store.set_setting("hero", [])
                    app.store.db.commit()
                control.clear_hero_video(app)
                with app.lock:
                    app.store.set_setting("arrival", None)
                    app.store.db.commit()
                t, k = control.hero_view(app)
                return self._edit(token, chat, mid, "✅ رجعت صور الواجهة تلقائي من صور القطع.\n\n" + t, k)
            if text == "c:vip":
                self.vip_wait.pop(chat, None)
                with app.lock:
                    t, k = control.vip_view(app)
                return self._edit(token, chat, mid, t, k)
            if text == "c:va":
                self.vip_wait[chat] = {"step": "phone", "ts": time.time()}
                return self._edit(token, chat, mid, "➕ عميل جديد\nاكتب رقم جواله اليمني (مثل 771234567):",
                                  control._back([[{"text": "إلغاء", "callback_data": "c:vip"}]]))
            if text in ("c:vy", "c:vr"):
                w = self.vip_wait.get(chat) or {}
                if not w.get("phone"):
                    with app.lock:
                        t, k = control.vip_view(app)
                    return self._edit(token, chat, mid, t, k)
                if text == "c:vr":
                    self.vip_wait[chat] = {"step": "name", "phone": w["phone"], "ts": time.time()}
                    return self._edit(token, chat, mid, f"📱 {w['phone']}\nاكتب اسم العميل:",
                                      control._back([[{"text": "إلغاء", "callback_data": "c:vip"}]]))
                self.vip_wait.pop(chat, None)
                n = control.vip_add(app, w["name"], w["phone"])
                with app.lock:
                    t, k = control.vip_view(app)
                return self._edit(token, chat, mid, f"✅ انضاف {w['name']} ({w['phone']}). العدد الحين {n}.\n\n" + t, k)
            m_ = re.fullmatch(r"c:v([nsd]?)(\d+)", text)
            if m_:
                op, i = m_.group(1), int(m_.group(2))
                if op == "":
                    with app.lock:
                        t, k = control.vip_one(app, i)
                    return self._edit(token, chat, mid, t, k)
                if op == "d":
                    name = control.vip_remove(app, i)
                    with app.lock:
                        t, k = control.vip_view(app)
                    return self._edit(token, chat, mid, (f"✅ انحذف {name}.\n\n" if name else "") + t, k)
                v = control.vip_list(app)
                if i < len(v):
                    r = app.phone.call(v[i]["name"], v[i]["phone"], "strong" if op == "s" else "normal", by_user="telegram")
                    t = "📞 بدأ الاتصال على %s. يوصلك ملخص المكالمة هنا لما تخلص." % v[i]["name"] if r.get("ok") else "ما بدأ الاتصال: " + str(r.get("why"))
                    return self._edit(token, chat, mid, t, control._back([[{"text": "⭐ القائمة", "callback_data": "c:vip"}]]))
            if text == "c:call":
                t, k = control.bulk_view(app)
                return self._edit(token, chat, mid, t, k)
            if text in ("c:cn", "c:cs"):
                t, k = control.bulk_confirm("normal" if text == "c:cn" else "strong", app)
                return self._edit(token, chat, mid, t, k)
            if text in ("c:cyn", "c:cys"):
                t = control.bulk_start(app, "normal" if text == "c:cyn" else "strong", self.notify)
                return self._edit(token, chat, mid, t, control._back())
            if text == "c:cstop":
                control._bulk["stop"] = True
                return self._edit(token, chat, mid, "⏹️ بيوقف بعد المكالمة الحالية.", control._back())
            if text == "c:bk" and not self._is_owner(chat):          # the copy holds the keys and the customers
                return self._edit(token, chat, mid, "النسخة الاحتياطية للمالك فقط.", control._back())
            if text == "c:bk":
                path = control.backup(app)
                try:
                    self.upload(token, "sendDocument", {"chat_id": str(chat), "caption": "💾 نسخة احتياطية كاملة من قاعدة البيانات. احفظها عندك."},
                                {"document": path})
                    return self._edit(token, chat, mid, "💾 انرسلت النسخة الاحتياطية تحت.", control._back())
                except Exception as e:
                    return self._edit(token, chat, mid, f"💾 انحفظت النسخة في السيرفر، بس ما قدرت أرسلها: {e}", control._back())
            if text == "c:ib":                       # the back of the invoice, ready for the printing house (tools/make_invoice_back.py)
                try:
                    self.upload(token, "sendDocument", {"chat_id": str(chat), "caption": "🖨️ ظهر الفاتورة «شروط وتوضيحات البيع» جاهز للمطبعة: "
                                "A5 بالعرض 210×148 مم، ومعه 3 مم زيادة للقص من كل جهة، والخطوط مدمجة. سلّموه للمطبعة كما هو."},
                                {"document": control.INVOICE_BACK})
                    return self._edit(token, chat, mid, "🖨️ انرسل ملف ظهر الفاتورة تحت.", control._back())
                except Exception as e:
                    return self._edit(token, chat, mid, f"ما قدرت أرسل الملف: {e}", control._back())
            if text == "c:rs":
                return self._edit(token, chat, mid, "🔄 أعيد تشغيل النظام؟ يرجع خلال ثواني، والبيانات ما تتأثر.",
                                  control._back([[{"text": "نعم، أعد التشغيل", "callback_data": "c:rsy"}]]))
            if text == "c:rd":
                if app.store.mode != "demo":
                    return self._edit(token, chat, mid, "🧪 هذا الزر للتجربة فقط، والنظام الحين على البيانات الحقيقية، فما ينفع هنا.", control._back())
                return self._edit(token, chat, mid, "🧪 أرجّع القطع التجريبية كما حطيناها (D000001 وما بعدها)، هنا وفي الموقع؟\n"
                                  "فواتير وحجوزات التجربة تنمسح. المستخدمون والأسعار والإعدادات والقناة والروابط تبقى.",
                                  control._back([[{"text": "نعم، أرجعها", "callback_data": "c:rdy"}]]))
            if text == "c:rdy":
                import core as _core
                with app.lock:
                    n = 0
                    _core.reset_demo_items(app.store)
                    app.store.set_setting("demo_reset_n", int(app.store.setting("demo_reset_n", 0) or 0) + 1)
                    app.store.db.commit()
                    n = len(app.store.q("SELECT 1 FROM pieces WHERE status='available' AND show_online=1"))
                return self._edit(token, chat, mid, "✅ رجعت القطع التجريبية (%d قطعة معروضة في الموقع). الموقع يتحدّث خلال دقيقة.\n"
                                  "برنامج الكاشير على اللابتوب يرجّعها عنده مع أول مزامنة (يلزم يكون شغّال ومتصل)." % n, control._back())
            if text == "c:bl" or text.startswith("c:blu:"):           # who can't order from the website (orders.py)
                import orders
                with app.lock:
                    n = orders.unblock(app.store, text[6:]) if text.startswith("c:blu:") else None
                    rows = orders.blocked_list(app.store)
                t = ("✅ انلغى حظر %s.\n\n" % n if n else "") + ("🚫 المحظورين من الطلب في الموقع (%d):\n" % len(rows) + "\n".join(
                    "• %s %s، طلب %s (%s)" % (w["name"], w["phone"], w["order"], w["ts"]) for w in rows[:30]) if rows else
                    "🚫 ما فيه أحد محظور. الحظر من زر «حظر» في رسالة الطلب.")
                return self._edit(token, chat, mid, t, control._back([[{"text": "إلغاء حظر %s" % w["name"], "callback_data": "c:blu:" + w["order"]}] for w in rows[:30]]))
            if text == "c:lc" or text in ("c:lca", "c:lcy", "c:lcz") or text.startswith(("c:lcr:", "c:lcx:")):     # the one live computer (live_lock.py)
                import live_lock
                if not self._is_owner(chat):
                    return self._edit(token, chat, mid, "هذا للمالك فقط.", control._back())
                t, rows = live_lock.view(app) if text == "c:lc" else live_lock.press(app, text)
                return self._edit(token, chat, mid, t, control._back(rows + ([] if text == "c:lc" else [[{"text": "↩️ الجهاز الحقيقي", "callback_data": "c:lc"}]])))
            if text in ("c:lv", "c:lv1", "c:lvy", "c:lvd"):     # the trial ↔ the real data (golive.py): owner only, confirmed twice
                import golive
                if not self._is_owner(chat):
                    return self._edit(token, chat, mid, "هذا للمالك فقط.", control._back())
                live = app.store.mode == "live"
                if text == "c:lv":
                    if live:
                        return self._edit(token, chat, mid, "🟢 النظام الحين على البيانات الحقيقية.\n\nتبي ترجّعه لبيانات التجربة؟ البيانات الحقيقية تبقى محفوظة.",
                                          control._back([[{"text": "↩️ نعم، رجّعه للتجربة", "callback_data": "c:lvd"}]]))
                    return self._edit(token, chat, mid, "🧪 النظام الحين على بيانات التجربة (الموقع يعرض القطع التجريبية).\n\n"
                                      "تشغيل الوضع الحقيقي: الموقع والبوت ينتقلون لدفتر حقيقي جديد فيه كل الإعدادات والمفاتيح، "
                                      "بدون القطع والمبيعات التجريبية. أجهزة التجربة ما تقدر ترسل له شي.\nقبلها تنرسل لك نسخة احتياطية.",
                                      control._back([[{"text": "🟢 شغّل الوضع الحقيقي", "callback_data": "c:lv1"}]]))
                if text == "c:lv1" and not live:
                    return self._edit(token, chat, mid, "⚠️ متأكد؟ الموقع يبدأ بدون قطع، والمحل يسجّل قطعه من جهاز المحل الحقيقي.",
                                      control._back([[{"text": "نعم، متأكد — شغّله", "callback_data": "c:lvy"}]]))
                if text == "c:lvy" and not live:
                    msg, bk = golive.go_live(app)
                    try:
                        if bk:
                            self.upload(token, "sendDocument", {"chat_id": str(chat), "caption": "💾 نسخة احتياطية من بيانات التجربة قبل التحويل."},
                                        {"document": bk})
                    except Exception:
                        pass
                    self._edit(token, chat, mid, msg, control._back())
                    control.restart_later()
                    return None
                if text == "c:lvd" and live:
                    self._edit(token, chat, mid, golive.go_demo(app), control._back())
                    control.restart_later()
                    return None
                return self._edit(token, chat, mid, "تغيّر الوضع قبل شوي. اضغط «⚙️ التحكم» من جديد.", control._back())
            if text == "c:rsy":
                self._edit(token, chat, mid, "🔄 جاري إعادة التشغيل... اضغط «🩺 حالة النظام» بعد دقيقة.", control._back())
                control.restart_later()
                return None
            if text == "c:help":
                return self._edit(token, chat, mid, control.HELP, control._back())
        except Exception as e:
            print("control:", text, e, flush=True)
            return self._edit(token, chat, mid, f"صار خطأ: {e}", control._back())
        return None

    # ---------- the smart technician (tech.py): only the owner (the first linked official) may use it
    def _is_owner(self, chat):
        with self.app.lock:
            staff = list((cfg(self.app.store).get("staff") or {}).keys())
        return bool(staff) and str(chat) == str(staff[0])

    # ---------- the shop program's updates (pos_release.py): what each branch runs, and the owner's controls
    def _updates_cb(self, token, chat, mid, text):
        import pos_release, control
        app = self.app
        data = app.store.base_dir
        back = control._back
        home = [{"text": "↩️ تحديثات البرنامج", "callback_data": "c:up"}]
        if text not in ("c:up", "c:upv") and not self._is_owner(chat):
            return self._edit(token, chat, mid, "التحكم بالتحديثات للمالك فقط.", back())
        with app.lock:
            p = pos_release.policy(app.store)
            branches = {str(b["id"]): b["name"] for b in app.store.branches()}
            seen = app.store.setting("pos_branches", {}) or {}
        rs = pos_release.releases(data)
        newest = rs[-1] if rs else 0
        prev = rs[-2] if len(rs) > 1 else newest
        if text in ("c:up", "c:upv"):
            mode = {"auto": "تلقائي: كل الفروع تاخذ أحدث إصدار", "pilot": "تجربة على فرع واحد أولاً", "hold": "موقوف على الإصدار %s" % p.get("hold_r")}[p["mode"]]
            lines = ["📦 تحديثات برنامج المحل", "", "أحدث إصدار على السيرفر: %s" % (newest or "ما فيه"), "الوضع: " + mode, ""]
            if not seen:
                lines.append("ما اتصل أي فرع بنظام التحديث للحين.")
            for bid, row in seen.items():
                ago = int((time.time() - row.get("seen", 0)) // 60)
                st = {"updated": "✅", "rolled_back": "↩️", "installer": "✅"}.get(row.get("status"), "•")
                lines.append("%s %s: الإصدار %s (آخر اتصال قبل %s)" % (st, branches.get(bid) or row.get("name") or "فرع " + bid, row.get("r"),
                                                                       ("%d دقيقة" % ago) if ago < 120 else ("%d ساعة" % (ago // 60))))
            inst = pos_release.installer_info(data)
            lines += ["", "برنامج التثبيت على السيرفر: " + (inst.get("tag") or "ما فيه")]
            kb = [[{"text": "✅ تلقائي لكل الفروع", "callback_data": "c:upa"}], [{"text": "🧪 جرّب الجديد على فرع واحد أولاً", "callback_data": "c:upp"}],
                  [{"text": "⏸️ أوقف التحديثات عند الإصدار الحالي", "callback_data": "c:uph"}], [{"text": "↩️ رجّع الكل للإصدار السابق", "callback_data": "c:upb"}],
                  [{"text": "⬇️ جلب برنامج تثبيت جديد من GitHub", "callback_data": "c:upi"}]]
            return self._edit(token, chat, mid, "\n".join(lines)[:3900], back(kb))
        if text == "c:upa":
            with app.lock:
                pos_release.set_policy(app.store, data, mode="auto")
            return self._edit(token, chat, mid, "✅ صار تلقائي: كل فرع ياخذ أحدث إصدار خلال دقائق، ويتبدل لما يكون البرنامج فاضي.", back([home]))
        if text == "c:upp":
            kb = [[{"text": name, "callback_data": "c:upp:" + bid}] for bid, name in branches.items()] or [[{"text": "فرع 1", "callback_data": "c:upp:1"}]]
            return self._edit(token, chat, mid, "أي فرع يجرّب الإصدار %s أولاً؟ باقي الفروع تبقى على %s." % (newest, prev), back(kb + [home]))
        if text.startswith("c:upp:"):
            bid = text[6:]
            with app.lock:
                pos_release.set_policy(app.store, data, mode="pilot", pilot_branch=bid, pilot_r=newest, base_r=prev)
            return self._edit(token, chat, mid, "🧪 %s ياخذ الإصدار %s، والباقي على %s. لما تتأكد إنه سليم اضغط «✅ تلقائي لكل الفروع»." % (branches.get(bid, "الفرع"), newest, prev), back([home]))
        if text == "c:uph":
            with app.lock:
                pos_release.set_policy(app.store, data, mode="hold", hold_r=newest)
            return self._edit(token, chat, mid, "⏸️ الفروع تبقى على الإصدار %s، وأي تعديل جديد ما يوصلها لين ترجعه تلقائي." % newest, back([home]))
        if text == "c:upb":
            return self._edit(token, chat, mid, "↩️ أرجّع كل الفروع للإصدار %s؟" % prev, back([[{"text": "نعم، رجّع", "callback_data": "c:upby"}], home]))
        if text == "c:upby":
            with app.lock:
                pos_release.set_policy(app.store, data, mode="hold", hold_r=prev)
            return self._edit(token, chat, mid, "↩️ كل الفروع ترجع للإصدار %s خلال دقائق. لما يتصلح الخلل اضغط «✅ تلقائي لكل الفروع»." % prev, back([home]))
        if text == "c:upi":
            self._edit(token, chat, mid, "⬇️ أجلب برنامج التثبيت على أجزاء… أخبرك لما يخلص.", None)

            def go():
                try:
                    with app.lock:
                        tok = app.store.setting("github_token", "") or ""
                    info = pos_release.fetch_installer(data, token=tok)
                    self.send(token, chat, "✅ برنامج التثبيت %s جاهز على السيرفر. الفروع اللي تحتاجه تنزّله وتثبّته لحالها وقت الهدوء." % info["tag"])
                except Exception as e:
                    self.send(token, chat, "⚠️ ما قدرت أجلبه: %s" % str(e)[:200])
            threading.Thread(target=go, daemon=True).start()
            return None
        return self._edit(token, chat, mid, "أمر غير معروف.", back())

    def _pw_set(self, token, chat, text, msg=None):
        import control
        pw = text.strip()
        try:
            if msg and msg.get("message_id"):
                self.call(token, "deleteMessage", {"chat_id": chat, "message_id": msg["message_id"]})
        except Exception:
            pass
        if not self._is_owner(chat):
            return self.send(token, chat, "تغيير كلمة السر للمالك فقط.")
        if len(pw) < 8 or " " in pw:
            self.pw_wait[chat] = time.time()
            return self.send(token, chat, "لازم 8 خانات أو أكثر وبدون مسافات. اكتبها مرة ثانية:")
        names = control.set_admin_password(self.app, pw)
        return self.send(token, chat, "✅ تغيّرت كلمة سر لوحة التحكم.\nاسم الدخول: %s\nكل من كان داخل اللوحة لازم يدخل من جديد." % "، ".join(names))

    def _tech_chat(self, token, chat, text):
        import tech
        w = self.tech_wait.get(chat)
        self.call(token, "sendChatAction", {"chat_id": chat, "action": "typing"})

        def go():
            try:
                r = tech.chat_turn(self.app, w["history"], text)
            except Exception as e:
                return self.send(token, chat, "الفني ما رد الحين: %s" % str(e)[:150])
            kb = [[{"text": "🔚 إنهاء المحادثة", "callback_data": "c:tke"}]]
            body = r["reply"]
            if r["ready"]:
                w["request"] = r["request"]
                body += "\n\n📋 الطلب النهائي:\n" + r["request"][:2500]
                kb.insert(0, [{"text": "✅ نفّذ", "callback_data": "c:tkgo"}])
            self.send(token, chat, (body + "\n\n" + r["cost"])[:4000], markup={"inline_keyboard": kb})
        threading.Thread(target=go, daemon=True).start()

    def _tech_ask(self, token, chat, text, quiet=False):
        import tech
        if not quiet:
            self.send(token, chat, "🧰 استلمت. أفحص النظام وأقرأ الكود… (دقيقة أو دقيقتين)")

        def card(t, b=None):
            self.send(token, chat, t, markup={"inline_keyboard": b} if b else None)
        threading.Thread(target=tech.run_and_send, args=(self.app, "طلب المالك: " + text[:6000], card), daemon=True).start()

    def _tech_build(self, token, chat, req, words="", reply=""):
        """Run the builder in the background. Until the owner leaves, a plain reply goes back to the technician
        with what it said last, so «مسموح، كمّل» after a stop just works."""
        import tech as _tech
        before = (self.tech_wait.get(chat) or {}).get("last", "")
        w = {"ts": time.time(), "mode": "after", "request": req, "words": words, "last": "", "busy": True}
        self.tech_wait[chat] = w
        full = req if not reply else req + "\n\nنتيجتك السابقة:\n" + before + "\n\nرد المالك عليها (نفّذ على أساسه):\n" + reply

        def card(t, b=None):
            if t.startswith("🧰"):
                w["last"], w["busy"], w["ts"] = t[:2500], False, time.time()
                b = (b or []) + [[{"text": "🏁 خلصت مع الفني", "callback_data": "c:tke"}]]
                t += "\n\n💬 تقدر ترد هنا بكلامك، والفني يكمّل على أساسه."
            self.send(token, chat, t, markup={"inline_keyboard": b} if b else None)
        threading.Thread(target=_tech.run_feature, args=(self.app, full, card, words), daemon=True).start()

    def _tech_cb(self, token, chat, mid, text):
        import tech, control, guard
        back = control._back
        if not self._is_owner(chat):
            return self._edit(token, chat, mid, "الفني الذكي للمالك فقط.", back())
        if text == "c:tk":
            last = tech.last_applied()
            t = ("🧰 الفني الذكي\n✨ ميزة أو تعديل: تتناقش معه، وبعدها يكتب التعديل ويجرّبه على نسخة جانبية.\n🐞 عطل: تكتب المشكلة ويشخّصها.\n"
                 "ما يتغير شي إلا بزرك، ويرجع تلقائياً لو ساء النظام.\n💰 سقف الطلب الواحد: %.0f ريال\n\n" % tech.cap_sar(self.app)
                 + ("آخر تعديل مطبّق: " + last["summary"] if last else "ما فيه تعديلات مطبّقة."))
            return self._edit(token, chat, mid, t, back([[{"text": "✨ ميزة أو تعديل", "callback_data": "c:tka"}],
                                                          [{"text": "🐞 عطل أو مشكلة", "callback_data": "c:tkb"}],
                                                          [{"text": "💰 تغيير السقف", "callback_data": "c:tkc"}],
                                                          [{"text": "📋 آخر التعديلات", "callback_data": "c:tkl"}],
                                                          [{"text": "↩️ تراجع عن آخر تعديل", "callback_data": "c:tkr"}]]))
        if text == "c:tkc":                       # the cost cap per request: 5 -> 10 -> 20 -> 5
            cur = tech.cap_sar(self.app)
            nxt = {5: 10, 10: 20}.get(int(cur), 5)
            with self.app.lock:
                self.app.store.set_setting("tech_cap", nxt)
            return self._tech_cb(token, chat, mid, "c:tk")
        if text == "c:tkb":
            self.tech_wait[chat] = {"ts": time.time(), "mode": "fault", "history": [], "request": ""}
            return self._edit(token, chat, mid, "🐞 اكتب المشكلة بكلامك: وش صار، ووين، ومتى. والفني يفحص ويرد عليك.",
                              back([[{"text": "إلغاء", "callback_data": "c:tke"}]]))
        if text == "c:tka":
            self.tech_wait[chat] = {"ts": time.time(), "history": [], "request": ""}
            return self._edit(token, chat, mid, "💬 بدأت محادثة مع الفني (سول). اكتب مشكلتك أو فكرتك بكلامك العادي، وتناقش معه براحتك. ما ينفذ أي شي لين تضغط «✅ نفّذ».",
                              back([[{"text": "🔚 إنهاء المحادثة", "callback_data": "c:tke"}]]))
        if text == "c:tke":
            self.tech_wait.pop(chat, None)
            return self._edit(token, chat, mid, "🔚 انتهت المحادثة مع الفني.", back([[{"text": "↩️ الفني الذكي", "callback_data": "c:tk"}]]))
        if text == "c:tkgo":
            w = self.tech_wait.pop(chat, None) or {}
            req = w.get("request")
            if not req:
                return self._edit(token, chat, mid, "ما فيه طلب جاهز. ابدأ محادثة جديدة.", back([[{"text": "↩️ الفني الذكي", "callback_data": "c:tk"}]]))
            self._edit(token, chat, mid, "🛠️ بدأ الفني: يقرأ دليل النظام والمقاطع اللي يحتاجها، ويكتب التعديل ويجرّبه. (من 3 إلى 10 دقائق)\n💰 السقف: %.0f ريال" % tech.cap_sar(self.app), None)
            words = "\n".join(h["content"] for h in w.get("history", []) if h.get("role") == "user")

            return self._tech_build(token, chat, req, words)
        if text == "c:tkl":
            ps = tech._patches()[-8:]
            names = {"proposed": "مقترح", "watch": "قيد المراقبة", "applied": "مطبّق", "rolled_back": "مُرجَّع", "rejected": "مرفوض", "obsolete": "قديم"}
            t = "📋 آخر التعديلات:\n" + ("\n".join("• %s — %s" % (p["summary"], names.get(p["status"], p["status"])) for p in reversed(ps)) if ps else "ما فيه.")
            return self._edit(token, chat, mid, t, back([[{"text": "↩️ الفني الذكي", "callback_data": "c:tk"}]]))
        if text == "c:tkr":
            last = tech.last_applied()
            if not last:
                return self._edit(token, chat, mid, "ما فيه تعديل مطبّق أتراجع عنه.", back([[{"text": "↩️ الفني الذكي", "callback_data": "c:tk"}]]))
            return self._edit(token, chat, mid, "أتراجع عن «%s» وأعيد تشغيل السيرفر؟" % last["summary"],
                              back([[{"text": "نعم، تراجع", "callback_data": "c:tkry"}], [{"text": "لا", "callback_data": "c:tk"}]]))
        if text == "c:tkry":
            last = tech.last_applied()
            ok = bool(last) and tech.rollback(last["id"])
            return self._edit(token, chat, mid, "↩️ رجّعت التعديل وأعدت التشغيل." if ok else "ما قدرت أرجّعه.", back())
        kind, _, arg = text[2:].partition(":")
        if kind == "no":
            return self._edit(token, chat, mid, "تجاهلت الاقتراح. ما غيّرت شي.", back())
        if kind == "df":
            return self._edit(token, chat, mid, tech.diff_text(arg), back([[{"text": "✅ طبّق التعديل", "callback_data": "t:ap:" + arg}], [{"text": "❌ تجاهل", "callback_data": "t:no:" + arg}]]))
        if kind == "pb":
            if arg not in tech.PLAYBOOKS:
                return self._edit(token, chat, mid, "حل غير معروف.", back())
            return self._edit(token, chat, mid, "🔧 " + (guard.repair(self.app, arg) or "ما قدرت أنفذه."), back())
        if kind == "ap":
            self._edit(token, chat, mid, "⏳ أتحقق من التعديل على نسخة جانبية قبل التطبيق…", None)

            def go():
                ok, line = tech.apply_patch(self.app, arg)
                self.send(token, chat, ("✅ " if ok else "⚠️ ") + line)
            threading.Thread(target=go, daemon=True).start()
            return None
        return self._edit(token, chat, mid, "أمر غير معروف.", back())

    def _ask24(self, token, chat, w):
        """The last question of the price: the 24 gram, for the bars."""
        self.price_wait[chat] = dict(w, step="b24", ts=time.time())
        return self.send(token, chat, "5️⃣ جرام عيار 24 (السبائك)\nاكتب سعر الشراء (المحسوب {:,.0f}):".format(round(w["buy"] * 24 / 21)),
                         markup={"inline_keyboard": [[{"text": "⏭️ تخطّي (محسوب من 21)", "callback_data": "c:prk"}], [{"text": "إلغاء", "callback_data": "c:prx"}]]})

    def _price_step(self, token, chat, text):
        """The gold price, one number a message: 21 buying and selling, the pound, then the 24 gram for the bars."""
        import control
        w = self.price_wait.get(chat) or {}
        if time.time() - w.get("ts", 0) > 900:
            self.price_wait.pop(chat, None)
            return self.send(token, chat, "انتهى وقت تحديث السعر. اضغط «💰 تحديث سعر الذهب» من جديد.")
        v = control.num(text)
        if v is None:
            return self.send(token, chat, "اكتب رقم بس، مثل 51000. أو اضغط «إلغاء».")
        if w.get("step") == "buy":
            self.price_wait[chat] = {"step": "sell", "buy": v, "ts": time.time()}
            return self.send(token, chat, ("سعر الشراء: {:,.0f}\n2️⃣ اكتب الحين " + ("سعر البيع، والمصنعية داخله:" if self.app.store.setting("book_on") else "سعر البيع:")).format(v),
                             markup={"inline_keyboard": [[{"text": "إلغاء", "callback_data": "c:prx"}]]})
        cancel = [{"text": "إلغاء", "callback_data": "c:prx"}]
        skip = [{"text": "⏭️ تخطّي (الجنيه = جرام × 8)", "callback_data": "c:prk"}]
        if w.get("step") == "sell":
            buy = w.get("buy")
            if v < buy:
                return self.send(token, chat, "سعر البيع ({:,.0f}) أقل من الشراء ({:,.0f}). اكتب سعر البيع مرة ثانية:".format(v, buy))
            self.price_wait[chat] = {"step": "pbuy", "buy": buy, "sell": v, "ts": time.time()}
            return self.send(token, chat, "سعر البيع: {:,.0f}\n3️⃣ اكتب سعر شراء الجنيه (مثلاً 462000):".format(v), markup={"inline_keyboard": [skip, cancel]})
        if w.get("step") == "pbuy":
            self.price_wait[chat] = dict(w, step="psell", pbuy=v, ts=time.time())
            return self.send(token, chat, "شراء الجنيه: {:,.0f}\n4️⃣ اكتب سعر بيع الجنيه:".format(v), markup={"inline_keyboard": [cancel]})
        pb = w.get("pbuy")
        if w.get("step") == "psell":
            if v < pb:
                return self.send(token, chat, "بيع الجنيه ({:,.0f}) أقل من الشراء ({:,.0f}). اكتب سعر بيع الجنيه مرة ثانية:".format(v, pb))
            return self._ask24(token, chat, dict(w, psell=v))
        near = lambda x, k21: k21 < x < k21 * 1.5            # a missing or extra zero is asked again at once
        if w.get("step") == "b24":
            if not near(v, w["buy"]):
                return self.send(token, chat, "الرقم {:,.0f} ما يناسب عيار 24 (المحسوب {:,.0f}). اكتب سعر الشراء مرة ثانية:".format(v, round(w["buy"] * 24 / 21)))
            self.price_wait[chat] = dict(w, step="s24", b24=v, ts=time.time())
            return self.send(token, chat, "شراء 24: {:,.0f}\n6️⃣ اكتب سعر بيع جرام 24 (المحسوب {:,.0f}):".format(v, round(w["sell"] * 24 / 21)), markup={"inline_keyboard": [cancel]})
        if not near(v, w["sell"]) or v < w["b24"]:
            return self.send(token, chat, "الرقم {:,.0f} ما يناسب بيع عيار 24 (المحسوب {:,.0f}). اكتبه مرة ثانية:".format(v, round(w["sell"] * 24 / 21)))
        self.price_wait.pop(chat, None)
        try:
            return self.send(token, chat, control.save_price(self.app, w["buy"], w["sell"], pb, w.get("psell"), w["b24"], v))
        except Exception as e:
            return self.send(token, chat, f"ما انحفظ السعر: {e}")

    def _vip_step(self, token, chat, text):
        """Adding a premium customer: the number first (Yemeni; +967 is added by itself), then the name typed by hand."""
        import control
        w = self.vip_wait.get(chat) or {}
        if time.time() - w.get("ts", 0) > 900:
            self.vip_wait.pop(chat, None)
            return self.send(token, chat, "انتهى الوقت. اضغط «➕ إضافة عميل» من جديد.")
        cancel = {"inline_keyboard": [[{"text": "إلغاء", "callback_data": "c:vip"}]]}
        if w.get("step") == "name":
            name = re.sub(r"[^\w\s؀-ۿ.-]", "", text).strip()[:40]
            if not name:
                return self.send(token, chat, "اكتب اسم العميل.", markup=cancel)
            self.vip_wait.pop(chat, None)
            n = control.vip_add(self.app, name, w["phone"])
            with self.app.lock:
                t, k = control.vip_view(self.app)
            return self.send(token, chat, f"✅ انضاف {name} ({w['phone']}). العدد الحين {n}.\n\n" + t, markup=k)
        ph = control.yemen_phone(text)
        if not ph:
            return self.send(token, chat, "الرقم مو يمني صحيح. اكتبه مثل 771234567:", markup=cancel)
        self.vip_wait[chat] = {"step": "name", "phone": ph, "ts": time.time()}
        return self.send(token, chat, f"📱 {ph}\nاكتب اسم العميل:", markup=cancel)

    TG_LIMIT = 20 * 1024 * 1024        # a bot can only download files up to 20 MB from Telegram

    def _hero_file(self, token, msg, video):
        """The file id and size the staff sent: a video (as video, animation or file) or an image (photo or file)."""
        doc = msg.get("document") or {}
        mime = doc.get("mime_type", "")
        if video:
            v = msg.get("video") or msg.get("animation") or (doc if mime.startswith("video/") else None)
            return (v or {}).get("file_id"), (v or {}).get("file_size") or 0
        if msg.get("photo"):
            ph = msg["photo"][-1]
            return ph["file_id"], ph.get("file_size") or 0
        if mime.startswith("image/"):
            return doc["file_id"], doc.get("file_size") or 0
        return None, 0

    def _download(self, token, fid, size):
        """Telegram file -> bytes. Says plainly when the file is over the 20 MB limit instead of failing silently."""
        if size and size > self.TG_LIMIT:
            raise ValueError("الملف %.0f ميجا، وتيليجرام ما يسمح للبوت ينزل أكثر من 20 ميجا. صغّره وأرسله ثاني." % (size / 1048576))
        try:
            f = self.call(token, "getFile", {"file_id": fid})["result"]
        except Exception as e:
            if "too big" in str(e).lower():
                raise ValueError("الملف أكبر من 20 ميجا، وتيليجرام ما يسمح للبوت ينزله. صغّره وأرسله ثاني.")
            raise
        return urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{f['file_path']}", timeout=120).read()

    def _save_hero(self, token, chat, msg):
        import control, media, io, tempfile
        from web import media_dir
        w = self.hero_wait.get(chat) or {}
        kind = w.get("kind", "slot")
        doc = msg.get("document") or {}
        is_vid = bool(msg.get("video") or msg.get("animation") or doc.get("mime_type", "").startswith("video/"))
        if kind == "cat" and is_vid:
            return self.send(token, chat, "هذا فيديو. أرسل صورة للقسم.")
        if kind == "video" and not is_vid:
            return self.send(token, chat, "أرسل فيديو (الأفضل كـ «ملف»).")
        if kind != "video" and is_vid:
            return self.send(token, chat, "هذا فيديو. ارجع لـ «🖼️ صور الواجهة» واضغط «🎬 فيديو الواجهة» أول.")
        fid, size = self._hero_file(token, msg, is_vid)
        if not fid:
            return self.send(token, chat, "أرسل " + ("الفيديو." if kind == "video" else "صورة."))
        cap = (msg.get("caption") or "").strip()
        if kind == "video":
            self.send(token, chat, "📥 وصلني الملف (%.1f ميجا)، جاري تنزيله..." % ((size or 0) / 1048576))
        try:
            raw = self._download(token, fid, size)
            if kind == "video":
                self.send(token, chat, "⏳ نزل الفيديو، جاري تجهيزه للموقع (نص دقيقة تقريباً)...")
                with tempfile.TemporaryDirectory() as td:
                    src = os.path.join(td, "in.bin")
                    open(src, "wb").write(raw)
                    with self.app.lock:
                        folder = media_dir(self.app.store)
                    vname, pname = media.compress_video(src, folder)
                control.set_hero_video(self.app, vname, pname)
                done = "✅ فيديو الواجهة انحفظ (%.1f ميجا بعد التجهيز)." % (os.path.getsize(os.path.join(folder, vname)) / 1048576)
                if not pname:
                    done = "✅ فيديو الواجهة انحفظ كما هو (أداة التصغير مو موجودة على السيرفر، فما تصغّر)."
            else:
                try:
                    from PIL import Image  # lint-ok
                except ImportError:
                    Image = None
                pre = "ar_" if kind == "arrival" else ("ct_" if kind == "cat" else "")
                if Image is None:        # no Pillow on this server: the photo is kept exactly as it came
                    with self.app.lock:
                        name = media.save_raw_image(raw, media_dir(self.app.store), pre)
                else:
                    im = Image.open(io.BytesIO(raw))
                    im.load()
                    with self.app.lock:
                        name = (media.save_image(im, media_dir(self.app.store), None, None, False, prefix="ar_", quality=92, max_edge=2000)
                                if kind == "arrival" else
                                media.save_image(im, media_dir(self.app.store), None, None, False, prefix="ct_", quality=92, max_edge=1600)
                                if kind == "cat" else media.save_image(im, media_dir(self.app.store), None, None, False))
                if kind == "cat":
                    import cat_prompts as cp
                    control.set_cat(self.app, w.get("cat", ""), name)
                    self.hero_wait.pop(chat, None)
                    with self.app.lock:
                        t, k = control.cats_view(self.app)
                    return self.send(token, chat, "✅ تغيرت صورة قسم «%s» في الموقع.\n\n" % cp.NAME.get(w.get("cat"), "") + t, markup=k)
                if kind == "arrival":
                    control.set_arrival(self.app, name)
                    done = "✅ صورة «وصل حديثاً» تغيرت."
                else:
                    control.set_hero(self.app, int(w.get("slot", 0)), name)
                    done = f"✅ تغيرت الصورة {int(w.get('slot', 0)) + 1} في واجهة الموقع."
        except ValueError as e:
            return self.send(token, chat, str(e))
        except Exception as e:
            return self.send(token, chat, f"ما انحفظ: {e}")
        self.hero_wait.pop(chat, None)
        try:                      # a caption written with the photo tells the assistant what is in it
            note = re.sub(r"[A-Za-z]{1,3}\d{3,8}", "", cap).strip(" -:،.\n")
            if note:
                key = "arrival" if kind == "arrival" else ("video" if kind == "video" else f"h{int(w.get('slot', 0)) + 1}")
                self.app.agent.set_front_note(key, note, "staff")
        except Exception:
            pass
        if kind in ("video", "arrival"):
            m = re.search(r"([A-Za-z]{1,3}\d{3,8})", cap)
            if m and self._piece_ok(m.group(1).upper()):
                control.set_link(self.app, kind, m.group(1).upper())
                t, k = control.hero_view(self.app)
                return self.send(token, chat, done + " وينفتح على القطعة " + m.group(1).upper() + ".\n\n" + t, markup=k)
            self.link_wait[chat] = {"kind": kind, "ts": time.time()}
            return self.send(token, chat, done + "\nاكتب رمز القطعة اللي ينفتح عند الضغط عليها (مثل D000123)، أو 0 لتخطي.",
                             markup=control._back([[{"text": "تخطي", "callback_data": "c:hero"}]]))
        t, k = control.hero_view(self.app)
        return self.send(token, chat, done + "\n\n" + t, markup=k)

    def _hero_safe(self, token, chat, msg):
        try:
            self._save_hero(token, chat, msg)
        except Exception as e:
            print("telegram hero:", e, flush=True)
            self.send(token, chat, "صار خطأ وأنا أجهز الفيديو: %s" % str(e)[:300])

    def _piece_ok(self, code):
        try:
            with self.app.lock:
                return bool(self.app.store.piece(code))
        except Exception:
            return False

    def _save_hero_link(self, token, chat, text):
        import control
        w = self.link_wait.get(chat) or {}
        t = text.strip()
        if t == "0":
            code = ""
        else:
            m = re.search(r"([A-Za-z]{1,3}\d{3,8})", t)
            code = m.group(1).upper() if m else ""
            if not code or not self._piece_ok(code):
                return self.send(token, chat, "ما لقيت قطعة بهذا الرقم. اكتب رمزها مثل D000123، أو 0 لتخطي.")
        self.link_wait.pop(chat, None)
        control.set_link(self.app, w.get("kind", "video"), code)
        t2, k = control.hero_view(self.app)
        return self.send(token, chat, ("✅ ينفتح على القطعة " + code if code else "✅ بدون قطعة") + "\n\n" + t2, markup=k)

    def _control_cmd(self, token, chat, text):
        import control
        app = self.app
        t = text.strip()
        try:
            if t.startswith("/price"):
                return self.send(token, chat, control.set_price(app, t[6:]))
            if t.startswith("/vip"):
                return self.send(token, chat, control.vip_cmd(app, t))
            if t.startswith("/call"):
                return self.send(token, chat, control.one_call(app, t))
            if t.startswith("/status"):
                with app.lock:
                    return self.send(token, chat, control.status(app))
        except Exception as e:
            return self.send(token, chat, f"صار خطأ: {e}")

    # ---------- website orders with a receipt (orders.py): the money arrived, ignore, or block the sender
    def _orders(self, token, chat, uid, text, mid=None):
        import orders
        from core import GoldError
        app = self.app
        _, what, n = (text.split(":", 2) + ["", ""])[:3]
        with app.lock:
            who = (cfg(app.store).get("staff") or {}).get(str(uid)) or str(uid)
            rows = [r for r in orders._rows(app.store, n) if r["status"] == "pending"]
            v = orders._view(app.store, rows) if rows else None
        if not v:
            return self._edit(token, chat, mid, "الطلب %s انرد عليه من قبل." % n, {"inline_keyboard": []})
        if what in ("ok", "bl"):                      # money or a block: one more tap
            q = ("وصل المبلغ %s ر.ي فعلاً في الحساب؟ تأكد من الحساب نفسه، مو من الصورة." % f"{v['amount']:,.0f}" if what == "ok" else
                 "تحظر %s؟ ينلغي الطلب، ورقم جواله وجهازه ما يقدرون يطلبون من الموقع مرة ثانية." % v["name"])
            return self._edit(token, chat, mid, orders.card_text(v) + "\n\n❓ " + q, {"inline_keyboard": [
                [{"text": "نعم، وصل المبلغ" if what == "ok" else "نعم، احظره", "callback_data": "w:%sy:%s" % (what, n)}], [{"text": "رجوع", "callback_data": "w:v:" + n}]]})
        if what == "v":
            return self._edit(token, chat, mid, orders.card_text(v), {"inline_keyboard": orders.buttons(n)})
        try:
            msg = orders.act(app, n, {"oky": "ok", "bly": "bl", "ig": "ig"}.get(what, ""), who)
        except GoldError as e:
            return self._edit(token, chat, mid, str(e), {"inline_keyboard": []})
        self._edit(token, chat, mid, ("✅ " if what == "oky" else "⛔ " if what == "bly" else "") + msg + "\nبواسطة: " + who, {"inline_keyboard": []})

    # ---------- officials: invite by a one-time link, see who is linked, remove someone
    WELCOME = ("تم ربطك. يوصلك هنا كل بيع وكل حجز وتنبيهات الشراء، وكل قطعة جديدة تطلب صورها.\n"
               "الأقسام في الأزرار تحت، وكل قسم يفتح خياراته هنا. وأي سؤال ثاني اكتبه والوكيل يجاوبك.\n"
               "/customer تجربة المستشار كزبون، /staff للرجوع")

    def _officials(self, token, chat, uid, text, mid=None):
        import staff_menu
        app = self.app
        kb = staff_menu.section_kb("المسؤولين")
        with app.lock:
            c = cfg(app.store)
            staff = dict(c.get("staff") or {})
        owner = bool(staff) and str(uid) == next(iter(staff))
        if text.startswith(("o:ok:", "o:no:")):                     # a new official waits for the owner's word
            if not owner:
                return self._edit(token, chat, mid, "هذا للمالك فقط.", kb)
            sid = text.split(":", 2)[2]
            with app.lock:
                c = cfg(app.store)
                w = (c.get("pending") or {}).pop(sid, None)
                if w and time.time() - w.get("ts", 0) > 86400:
                    w = None
                if w and text.startswith("o:ok:"):
                    c["staff"][sid] = w["name"]
                app.store.set_setting("telegram", c)
                app.store.db.commit()
            if not w:
                return self._edit(token, chat, mid, "الطلب انتهى أو انرد عليه.", kb)
            if text.startswith("o:ok:"):
                self.send(token, sid, self.WELCOME, markup=staff_menu.keyboard())
                return self._edit(token, chat, mid, f"✅ {w['name'] or sid} انضاف للمسؤولين.", kb)
            self.send(token, sid, "صاحب المحل ما وافق على طلبك.")
            return self._edit(token, chat, mid, f"❌ رفضت {w['name'] or sid}، وما يوصله شي.", kb)
        if text.startswith(("o:rm:", "o:rmy:")) and not owner:
            return self._edit(token, chat, mid, "إزالة المسؤولين للمالك فقط.", kb)
        if text == "o:add":
            code = secrets.token_hex(6)
            with app.lock:
                c = cfg(app.store)
                inv = {k: v for k, v in (c.get("invites") or {}).items() if time.time() - v.get("ts", 0) < 86400}
                inv[code] = {"by": uid, "ts": time.time()}
                c["invites"] = inv
                app.store.set_setting("telegram", c)
                app.store.db.commit()
            if not self.username:
                return self._edit(token, chat, mid, "البوت للحين ما اتصل، جرّب بعد دقيقة.", kb)
            return self._edit(token, chat, mid, "➕ رابط دعوة لمسؤول جديد:\n"
                              f"https://t.me/{self.username}?start=inv_{code}\n\n"
                              "أرسله للشخص اللي تبغاه. يفتحه ويضغط «ابدأ»، ويوصل المالك طلب، وينضاف بعد موافقته. "
                              "الرابط يشتغل مرة وحدة خلال 24 ساعة.", kb)
        if text == "o:list":
            lines = [f"• {name or 'بدون اسم'}" + (" (أنت)" if sid == uid else "") for sid, name in staff.items()]
            rows = [[{"text": f"❌ إزالة {name or sid}", "callback_data": f"o:rm:{sid}"}] for sid, name in staff.items() if sid != uid and owner]
            return self._edit(token, chat, mid, f"📋 المسؤولين الحاليين ({len(staff)}):\n" + "\n".join(lines),
                              {"inline_keyboard": rows + kb["inline_keyboard"]})
        if text.startswith("o:rm:"):
            sid = text.split(":", 2)[2]
            if sid not in staff or sid == uid:
                return self._officials(token, chat, uid, "o:list", mid)
            return self._edit(token, chat, mid, f"أزيل {staff[sid] or sid} من المسؤولين؟ ما عاد يوصله شي من البوت.",
                              {"inline_keyboard": [[{"text": "نعم، أزله", "callback_data": f"o:rmy:{sid}"},
                                                    {"text": "لا", "callback_data": "o:list"}]]})
        if text.startswith("o:rmy:"):
            sid = text.split(":", 2)[2]
            if sid == uid or sid not in staff:
                return self._officials(token, chat, uid, "o:list", mid)
            with app.lock:
                c = cfg(app.store)
                name = c["staff"].pop(sid, "")
                c["muted"] = [x for x in (c.get("muted") or []) if x != sid]
                app.store.set_setting("telegram", c)
                app.store.db.commit()
            return self._edit(token, chat, mid, f"تمت إزالة {name or sid}.", kb)
        return None

    def _link_try(self, token, chat, uid, msg, code):
        """/admin CODE. The code lives 10 minutes; wrong tries are counted for everybody together and kept in the database."""
        import staff_menu
        app = self.app
        if not code:
            return self.send(token, chat, "اكتب /admin ومعه الرمز اللي في لوحة الإدارة (الإعدادات، مربع بوت التليجرام)، مثل: /admin 123456")
        now, tell = time.time(), False
        with app.lock:
            c = cfg(app.store)
            if uid in c["staff"]:
                ok = "already"
            else:
                fails = [t for t in (c.get("link_fails") or []) if now - t < 3600]
                live = c.get("link_code") and now < float(c.get("link_until") or 0)
                if len(fails) >= LINK_HOUR:
                    ok = "many"
                elif not live:
                    ok = "old"                       # no code is open now: there is nothing to guess, so nothing is counted
                elif hmac.compare_digest(str(c["link_code"]).encode(), code.encode()):
                    c["link_code"], c["link_until"] = "", 0                                      # one use
                    ok = "in"
                else:
                    c["link_fails"] = fails + [now]
                    c["link_bad"] = int(c.get("link_bad") or 0) + 1
                    ok = "bad"
                    if c["link_bad"] >= LINK_TRIES:
                        c["link_code"], c["link_until"], tell = "", 0, True
                app.store.set_setting("telegram", c)
                app.store.db.commit()
        if tell:
            import guard
            guard.owner_card("🛡️ أحد يخمّن رمز ربط المسؤولين. لغيت الرمز، وما دخل أحد.", None, app)
        if ok == "in":
            return self._ask_in(token, chat, uid, msg)
        self.send(token, chat, {"already": "أنت مضاف من قبل.", "many": "محاولات كثيرة. جرّب بعد ساعة.", "bad": "الرمز غير صحيح.",
                                "old": "الرمز انتهى. افتح لوحة الإدارة وخذ رمز جديد، ويشتغل 10 دقائق."}[ok],
                  markup=staff_menu.keyboard() if ok == "already" else None)

    def _ask_in(self, token, chat, uid, msg):
        """Right code or link. The very first one is the owner; everybody after him waits for the owner's button."""
        import staff_menu
        app = self.app
        fr = msg.get("from") or {}
        name = re.sub(r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", " ", str(fr.get("first_name") or "")).strip()[:40]
        with app.lock:
            c = cfg(app.store)
            first = not c["staff"]
            if first:
                c["staff"][uid] = name
            else:
                p = {k: v for k, v in (c.get("pending") or {}).items() if time.time() - v.get("ts", 0) < 86400}
                p[uid] = {"name": name, "user": str(fr.get("username") or "")[:40], "ts": time.time()}
                c["pending"] = dict(list(p.items())[-10:])
            app.store.set_setting("telegram", c)
            app.store.db.commit()
            owner = next(iter(c["staff"]))
        if first:
            return self.send(token, chat, self.WELCOME, markup=staff_menu.keyboard())
        self.send(token, chat, "وصل طلبك لصاحب المحل. أول ما يوافق يوصلك هنا.")
        self.send(token, owner, "👤 %s%s يبغى يدخل مع المسؤولين.\nإذا وافقت يوصله كل بيع وحجز، ويقدر يستخدم أزرار البوت.\nما تعرفه؟ اضغط رفض." % (
            name or "شخص بدون اسم", (" (@%s)" % fr["username"]) if fr.get("username") else ""),
            markup={"inline_keyboard": [[{"text": "✅ موافق", "callback_data": "o:ok:" + uid}, {"text": "❌ رفض", "callback_data": "o:no:" + uid}]]})

    def _join(self, token, chat, uid, msg, code):
        """Someone opened an official's invite link: it works once, and he waits for the owner's approval."""
        import staff_menu
        app = self.app
        with app.lock:
            c = cfg(app.store)
            inv = c.get("invites") or {}
            v = inv.get(code)
            ok = "already" if uid in c["staff"] else "in" if v and time.time() - v.get("ts", 0) <= 86400 else "expired"
            if ok == "in":
                inv.pop(code, None)
                c["invites"] = inv
                app.store.set_setting("telegram", c)
                app.store.db.commit()
        if ok == "in":
            return self._ask_in(token, chat, uid, msg)
        if ok == "expired":
            return self.send(token, chat, "الرابط انتهى أو انستخدم. اطلب رابط جديد من أحد المسؤولين.")
        self.send(token, chat, "أنت مضاف من قبل.", markup=staff_menu.keyboard())

    # ---------- the shop's channel: new pieces posted by themselves, sold ones marked sold
    @staticmethod
    def _site(app):
        """The website address for the channel's buttons: the last real one the site was opened on."""
        return (app.store.setting("public_url", "") or "").rstrip("/")

    def price_posted(self, row):
        """Called after every new price (store.price_cb), from Telegram, the admin or a branch: posted in the channel in the background,
        once per distinct price (the same numbers again within 6 hours are not posted twice)."""
        key = [row.get(k) for k in ("k21_buy", "k21_sell", "pound_buy", "pound_sell")]

        def go():
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                    last = self.app.store.setting("price_post_last", {}) or {}
                token = (c.get("token") or "").strip()
                if not token or not c.get("enabled", True):
                    return
                if last.get("key") == key and time.time() - last.get("ts", 0) < 6 * 3600:
                    return
                out = self._post_price(token)
                if "✅" in out:
                    with self.app.lock:
                        self.app.store.set_setting("price_post_last", {"key": key, "ts": time.time()})
            except Exception as e:
                print("price post:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()

    def _post_price(self, token):
        """The gold price in the shop's channel, with a photo of a recently added piece. Returns a line for the owner."""
        import tg_channel
        with self.app.lock:
            s = self.app.store
            ch = tg_channel.get(s)
            if not s.current_prices():
                return "ما فيه سعر مسجل."
            cap = tg_channel.price_caption(s)
            photo = tg_channel.price_photo(s)
        if not ch.get("id"):
            return "القناة غير مربوطة بالبوت."
        try:
            if photo:
                self.upload(token, "sendPhoto", {"chat_id": ch["id"], "caption": cap}, {"photo": photo})
            else:
                self.call(token, "sendMessage", {"chat_id": ch["id"], "text": cap})
            return "📣 نشرت السعر في القناة ✅"
        except Exception as e:
            return "ما قدرت أنشر في القناة: %s" % str(e)[:150]

    def _post_piece(self, token, code):
        import tg_channel
        app = self.app
        with app.lock:
            s = app.store
            ch = tg_channel.get(s)
            p = s.piece(code)
            photo = tg_channel.main_photo(s, p)
            cap = tg_channel.caption(s, p)
            kb = tg_channel.buttons(s, p, self._site(app))
        if not ch.get("id"):
            return None
        if not photo:                               # photo file missing on disk: skipped after a few tries
            with app.lock:
                tg_channel.failed(app.store, code, "صور القطعة غير موجودة على السيرفر", retry_after=1)
            return None
        try:
            r = self.upload(token, "sendPhoto", {"chat_id": ch["id"], "caption": cap, "parse_mode": "HTML",
                                                 "reply_markup": json.dumps(kb, ensure_ascii=False)}, {"photo": photo})
            mid = r["result"]["message_id"]
        except Exception as e:
            why, wait = str(e), None
            if isinstance(e, urllib.error.HTTPError):
                try:
                    body = json.loads(e.read().decode(errors="ignore") or "{}")
                    why = body.get("description") or why
                    wait = (body.get("parameters") or {}).get("retry_after")
                except Exception:
                    pass
            with app.lock:
                n = tg_channel.failed(app.store, code, why, wait)
                first = n == 1 and ch.get("last_error") != why
            print("channel post:", code, why, flush=True)
            if first and not wait:
                self.notify(f"ما قدرت أنشر القطعة {code} في قناة المحل.\nالسبب من تليجرام: {why}\n"
                            "تأكد إن البوت مشرف في القناة وله صلاحية نشر الرسائل. بحاول مرة ثانية بعد ربع ساعة.")
            return None
        with app.lock:
            tg_channel.record(app.store, code, ch["id"], mid, kb)
            sold = app.store.piece(code)["status"] == "sold"
        if sold:                                    # sold while it was uploading
            self._mark_sold(token, [code])
        return mid

    def _fix_buttons(self, token, limit=3):
        """The website address or the WhatsApp number changed: old posts get the new buttons, a few a minute."""
        import tg_channel
        with self.app.lock:
            items = tg_channel.stale_buttons(self.app.store, self._site(self.app), limit)
        for r, kb in items:
            try:
                self.call(token, "editMessageReplyMarkup", {"chat_id": r["chat_id"], "message_id": r["message_id"], "reply_markup": kb})
            except urllib.error.HTTPError as e:
                print("channel buttons:", r["code"], e.read().decode(errors="ignore")[:160], flush=True)   # post deleted etc.: don't retry
            except Exception as e:
                print("channel buttons:", e, flush=True)
                continue
            with self.app.lock:
                tg_channel.set_markup(self.app.store, r["code"], kb)

    def _verify_posts(self, token, codes=None):
        """Which recorded posts were deleted from the channel by hand. Asks Telegram to set the same buttons again:
        "not modified" means the post is there, "not found" means it's gone. Nothing visible changes."""
        import tg_channel
        with self.app.lock:
            rows = [r for r in tg_channel.live_posts(self.app.store) if codes is None or r["code"] in codes]
        gone = []
        for r in rows:
            try:
                kb = json.loads(r["markup"]) if r.get("markup") else {"inline_keyboard": []}
                self.call(token, "editMessageReplyMarkup", {"chat_id": r["chat_id"], "message_id": r["message_id"], "reply_markup": kb})
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="ignore").lower()
                if "not found" in body or "message_id_invalid" in body or "can't be edited" in body:
                    gone.append(r["code"])
            except Exception as e:
                print("verify post:", e, flush=True)
        return gone

    def _on_like(self, token, q):
        """«أبغى مثلها» pressed under a sold piece in the channel: counted once per person, a short thank-you,
        and the number on the button goes up. Anyone can press it; nothing else opens."""
        import tg_channel
        code = (q.get("data") or "")[3:].strip().upper()[:20]
        app = self.app
        with app.lock:
            known = app.store.one("SELECT code FROM pieces WHERE code=?", (code,))
            new, n = tg_channel.add_like(app.store, code, (q.get("from") or {}).get("id")) if known else (False, 0)
            kb = tg_channel.buttons(app.store, app.store.piece(code), self._site(app), sold=True) if known else None
        try:
            self.call(token, "answerCallbackQuery", {"callback_query_id": q["id"], "text": (
                "وصل طلبك، شكراً لك. رأيك يحدد البضاعة الجاية." if new else "طلبك مسجل من قبل، شكراً لك.")})
        except Exception:
            pass
        m = q.get("message") or {}
        if new and kb and m.get("message_id"):
            try:
                self.call(token, "editMessageReplyMarkup", {"chat_id": m["chat"]["id"], "message_id": m["message_id"], "reply_markup": kb})
                with app.lock:
                    tg_channel.set_markup(app.store, code, kb)
            except Exception as e:
                print("like count:", e, flush=True)

    def _on_reactions(self, r):
        """Telegram's reaction totals on a channel post (anonymous, grouped, a few minutes late)."""
        import tg_channel
        total = sum(int(x.get("total_count") or 0) for x in r.get("reactions") or [])
        with self.app.lock:
            tg_channel.set_reactions(self.app.store, (r.get("chat") or {}).get("id"), r.get("message_id") or 0, total)

    def _channel_tick(self, token, force=False):
        import tg_channel
        with self.app.lock:
            every = 20 if tg_channel.get(self.app.store).get("queue") else tg_channel.EVERY_S
        if not self.username or (not force and time.time() - self._ch_last < every):
            return None
        self._ch_last = time.time()
        with self.app.lock:
            p = tg_channel.next_piece(self.app.store)
        if p:
            return self._post_piece(token, p["code"])
        self._fix_buttons(token)
        return None

    def _mark_sold(self, token, codes):
        import tg_channel
        with self.app.lock:
            s = self.app.store
            rows = tg_channel.unsold_posts(s, codes)
            caps = {r["code"]: tg_channel.caption(s, s.piece(r["code"]), sold=True) for r in rows}
            kbs = {r["code"]: tg_channel.buttons(s, s.piece(r["code"]), self._site(self.app), sold=True) for r in rows}
        for r in rows:
            try:
                self.call(token, "editMessageCaption", {"chat_id": r["chat_id"], "message_id": r["message_id"],
                                                        "caption": caps[r["code"]], "parse_mode": "HTML",
                                                        "reply_markup": kbs[r["code"]]})
                ok = True
            except urllib.error.HTTPError as e:
                ok = "not modified" in e.read().decode(errors="ignore")
            except Exception as e:
                print("channel sold:", e, flush=True)
                ok = False
            if ok:
                with self.app.lock:
                    tg_channel.mark_sold(self.app.store, r["code"], kbs[r["code"]])

    def channel_sold(self, codes):
        """Called after every sale (store.sold_cb): the piece's post in the channel becomes "تم البيع". Never blocks a sale."""
        def go():
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                token = (c.get("token") or "").strip()
                if token and c.get("enabled", True):
                    self._mark_sold(token, list(codes or []))
            except Exception as e:
                print("channel_sold:", e, flush=True)
        if codes:
            threading.Thread(target=go, daemon=True).start()

    def _on_member(self, token, m):
        """The bot was added to (or removed from) a channel."""
        import tg_channel
        chat, who = m.get("chat") or {}, str((m.get("from") or {}).get("id", ""))
        new = m.get("new_chat_member") or {}
        if chat.get("type") != "channel":
            return
        st, app = new.get("status"), self.app
        with app.lock:
            c = cfg(app.store)
            cur = tg_channel.get(app.store)
            staff = who in (c.get("staff") or {})
            if st == "administrator" and staff:
                tg_channel.link(app.store, chat, who, new.get("can_post_messages", True))
            elif st == "administrator":
                tg_channel.set_pending(app.store, chat, who)
            elif cur.get("id") == chat.get("id"):
                tg_channel.unlink(app.store)
        if st == "administrator" and staff:
            return self._linked_msg(token, who, chat.get("title") or "", new.get("can_post_messages", True))
        if st == "administrator":
            return self.send(token, who, "وصلني إنك أضفتني للقناة. ربطها يكون من حساب صاحب المحل: "
                                         "أرسل /admin مع الرمز من لوحة الإدارة، وبعدها أرسل /channel")
        if cur.get("id") == chat.get("id"):
            self.notify(f"انفصلت قناة «{cur.get('title', '')}» عن البوت، فوقف النشر فيها.")

    def _linked_msg(self, token, chat, title, can_post=True):
        import tg_channel
        with self.app.lock:
            n = len(tg_channel.seed_candidates(self.app.store))
        text = (f"تم ربط قناة «{title}».\n"
                "أي قطعة جديدة تكتمل صورها تنزل في القناة لحالها، وإذا انباعت يتعدل منشورها إلى «تم البيع».")
        if not can_post:
            text += "\n\nتنبيه: البوت ما عنده صلاحية نشر الرسائل في القناة. فعّلها من إعدادات المشرفين."
        btn = [{"text": f"📤 انشر القطع الموجودة الحين ({n})", "callback_data": "ch:seed"}] if n else None
        self.send(token, chat, text, btn)

    def _channel_cmd(self, token, chat, uid, text):
        import tg_channel
        app = self.app
        with app.lock:
            linked_now = bool(tg_channel.get(app.store).get("id"))
        if text.startswith("ch:") and not linked_now:
            return self.send(token, chat, "القناة مو مربوطة، أرسل /channel")
        if text == "ch:seed":
            gone = self._verify_posts(token)
            with app.lock:
                tg_channel.forget(app.store, gone)
                n = tg_channel.seed(app.store)
            return self.send(token, chat, (f"تمام، بتنزل {n} قطعة في القناة، وحدة كل نص دقيقة تقريباً." if n else "كل القطع المعروضة منشورة في القناة.")
                             + (f"\n{len(gone)} منشور انحذف من القناة، فبتنزل قطعته من جديد." if gone else ""))
        with app.lock:
            s = app.store
            pe, cur = tg_channel.pending(s), tg_channel.get(s)
            auto = None
            if text.startswith("ch:auto:"):
                tg_channel.set_auto(s, text.endswith(":1"))
                auto = tg_channel.get(s).get("auto")
        if auto is not None:                          # Telegram is called outside the lock, so the site never waits on it
            return self.send(token, chat, "▶️ النشر التلقائي شغال." if auto else "⏸️ وقفت النشر التلقائي. تقدر تنشر قطعة بنفسك: /post ورقم القطعة")
        with app.lock:
            s = app.store
            if pe.get("id") and pe.get("id") != cur.get("id"):
                tg_channel.link(s, {"id": pe["id"], "title": pe.get("title"), "username": pe.get("username")}, uid)
                linked = pe.get("title") or ""
            else:
                linked = None
                st = tg_channel.status(s)
        if linked is not None:
            return self._linked_msg(token, chat, linked)
        if not st["linked"]:
            return self.send(token, chat, "قناة المحل مو مربوطة.\n"
                                          "1. سوّ قناة في تليجرام.\n"
                                          f"2. من إعدادات القناة: المشرفين، ثم إضافة مشرف، وابحث عن @{self.username or 'البوت'} واحفظ.\n"
                                          "وترتبط لحالها، ويوصلك تأكيد هنا.")
        btn = [{"text": "📤 انشر القطع الموجودة (والمحذوفة من القناة)", "callback_data": "ch:seed"},
               {"text": "⏸️ وقف النشر التلقائي" if st["auto"] else "▶️ شغّل النشر التلقائي", "callback_data": "ch:auto:" + ("0" if st["auto"] else "1")}]
        self.send(token, chat, f"قناة المحل: «{st['title']}»\nنزل فيها {st['posted']} قطعة"
                  + (f"، وباقي {st['queued']} بالدور" if st["queued"] else "") + ".\n"
                  + ("النشر التلقائي شغال." if st["auto"] else "النشر التلقائي موقف.")
                  + (f"\nآخر مشكلة: {st['last_error']}" if st.get("last_error") else "")
                  + "\n/post ورقم القطعة: تنشرها الحين.", btn)

    def _public_reply(self, token, chat):
        """Someone who is not staff wrote to the bot: one short note (no AI), at most every 10 minutes."""
        now = time.time()
        if now - self._pub.get(chat, 0) < 600:
            return
        if len(self._pub) > 5000:
            self._pub.clear()
        self._pub[chat] = now
        import tg_channel
        with self.app.lock:
            ch = tg_channel.get(self.app.store)
            num = re.sub(r"\D", "", (self.app.store.setting("links", {}) or {}).get("whatsapp", "") or "")
            site = self._site(self.app)
        btn = []
        if ch.get("username"):
            btn.append({"text": "قناة جمال المشرقي", "url": f"https://t.me/{ch['username']}"})
        if num:
            btn.append({"text": "تواصل مع فريق المبيعات", "url": f"https://wa.me/{num}"})
        if site:
            btn.append({"text": "الموقع", "url": site})
        self.send(token, chat, "أهلاً بك. هذا الحساب خاص بإدارة محل جمال المشرقي للذهب والمجوهرات.\n"
                               "تابع قطعنا الجديدة في قناتنا، وللاستفسار تواصل مع فريق المبيعات.", btn or None)

    def _menu_once(self, token):
        """New report buttons: every linked staff account gets them once, without having to ask."""
        import staff_menu
        with self.app.lock:
            c = cfg(self.app.store)
            if c.get("menu_v") == staff_menu.VERSION:
                return
            c["menu_v"] = staff_menu.VERSION
            self.app.store.set_setting("telegram", c)
            chats = list((c.get("staff") or {}).keys())
        for chat in chats:
            self.send(token, chat, "✨ صارت الأزرار تحت خمسة بس: التقارير والفواتير، القطع والقناة، سعر الذهب، الأجهزة الجديدة، والتحكم. التنبيهات والمسؤولين داخل «⚙️ التحكم»، والقناة واهتمامات العملاء داخل «💎 القطع والقناة».",
                      markup=staff_menu.keyboard())

    # ---------- loop
    def run(self):
        while True:
            try:
                with self.app.lock:
                    c = cfg(self.app.store)
                token = (c.get("token") or "").strip()
                if not token or not c.get("enabled", True):
                    self.status = "stopped"
                    time.sleep(20)
                    continue
                if not self.username:
                    me = self.call(token, "getMe")
                    self.username = me["result"].get("username", "")
                    self._menu_once(token)
                self.status = "running"
                r = self.call(token, "getUpdates", {"offset": self.offset, "timeout": 25,
                                                    "allowed_updates": ["message", "callback_query", "my_chat_member",
                                                                        "message_reaction_count"]}, timeout=40)
                self.last_ok = time.time()
                for u in r.get("result", []):
                    self.offset = u["update_id"] + 1
                    try:
                        self.handle(token, u)
                    except Exception as e:
                        print("telegram handle:", e, flush=True)
                        import guard
                        guard.report("telegram handle", e)
                        try:
                            m = u.get("message") or (u.get("callback_query") or {}).get("message") or {}
                            who = str((u.get("message") or u.get("callback_query") or {}).get("from", {}).get("id", ""))
                            with self.app.lock:
                                staff_ids = cfg(self.app.store)["staff"]
                            if m.get("chat", {}).get("id") and who in staff_ids:
                                self.send(token, m["chat"]["id"], "صار خطأ عندي: %s" % str(e)[:300])
                        except Exception:
                            pass
                try:
                    self._channel_tick(token)
                except Exception as e:
                    print("channel tick:", e, flush=True)
                try:
                    self._file_notice()
                except Exception as e:
                    print("file notice:", e, flush=True)
            except urllib.error.HTTPError as e:
                self.status = f"error {e.code}"
                self.username = ""
                time.sleep(30)
            except Exception as e:
                self.status = "offline"
                time.sleep(10)

    def handle(self, token, u):
        if u.get("my_chat_member"):
            return self._on_member(token, u["my_chat_member"])
        if u.get("message_reaction_count"):
            return self._on_reactions(u["message_reaction_count"])
        if u.get("callback_query") and (u["callback_query"].get("data") or "").startswith("lk:"):
            return self._on_like(token, u["callback_query"])
        if u.get("callback_query") and (u["callback_query"].get("data") or "").startswith("dc:"):
            return self._on_due(token, u["callback_query"])
        if u.get("callback_query"):
            q = u["callback_query"]
            self.call(token, "answerCallbackQuery", {"callback_query_id": q["id"]})
            msg = {"chat": q["message"]["chat"], "from": q["from"], "text": q.get("data", ""), "_mid": q["message"].get("message_id")}
        else:
            msg = u.get("message") or {}
        text = (msg.get("text") or "").strip()
        chat, uid = msg.get("chat", {}).get("id"), str(msg.get("from", {}).get("id", ""))
        app = self.app
        with app.lock:
            c = cfg(app.store)
        staff = uid in c["staff"]
        if staff and text.startswith("wo:"):           # the call's customer agreed: the offers on WhatsApp
            with app.lock:
                r = app.store.one("SELECT name, phone, transcript FROM phone_calls WHERE id=?", (text[3:20],))
            wa = getattr(app, "wa", None)
            if not r or not wa:
                return self.send(token, chat, "ما لقيت المكالمة، أو الواتساب ما انربط.")
            ph = getattr(app, "phone", None)
            if not ph or not ph.has_whatsapp_consent(r["transcript"] or ""):
                return self.send(token, chat, "ما ظهرت موافقة صريحة في المكالمة؛ ما أرسلت أي شيء.")
            res = wa.offer_after_call(r["name"], r["phone"], by="telegram")
            return self.send(token, chat, ("📲 انرسلت العروض لـ%s على الواتساب." % r["name"]) if res.get("ok") else "ما انرسلت: " + str(res.get("why")))
        if staff and text.startswith("pc:"):           # a phone call's card: its details on request
            with app.lock:
                r = app.store.one("SELECT * FROM phone_calls WHERE id=?", (text[3:20],))
            if not r:
                return self.send(token, chat, "ما لقيت المكالمة.")
            return self.send(token, chat, "تفاصيل مكالمة %s (%s):\n\n%s" % (r["name"], r["phone"], r["transcript"] or "ما فيه كلام مسجل."))
        # piece photos: a button press, then the photo (or a photo captioned "D000123 مخمل")
        if staff and text.startswith("ph:"):
            _, code, role = (text.split(":") + ["", ""])[:3]
            if role in dict(self.ROLES):
                self.waiting[chat] = (code, role)
                return self.send(token, chat, f"أرسل الحين {dict(self.ROLES)[role]} للقطعة {code}.")
        vid_in = bool(msg.get("video") or msg.get("animation") or (msg.get("document") or {}).get("mime_type", "").startswith("video/"))
        if staff and (msg.get("photo") or msg.get("document") or vid_in) and chat in self.hero_wait:
            if vid_in:
                threading.Thread(target=self._hero_safe, args=(token, chat, msg), daemon=True).start()
                return
            return self._save_hero(token, chat, msg)
        if staff and vid_in:
            return self.send(token, chat, "للفيديو: افتح «🖼️ صور الواجهة» من التحكم، واضغط «🎬 فيديو الواجهة»، وبعدها أرسله.")
        if staff and (msg.get("photo") or msg.get("document")):
            cap = (msg.get("caption") or "").strip()
            target = self.waiting.get(chat)
            if cap:
                import re as _re
                m = _re.search(r"([A-Za-z]{1,3}\d{3,8})", cap)
                role = "card" if any(w in cap for w in ("مخمل", "عرض")) else "macro" if any(w in cap for w in ("ماكرو", "قريب")) \
                    else "orig" if any(w in cap for w in ("اصل", "أصل", "حقيق")) else (target[1] if target else "card")
                if m:
                    target = (m.group(1).upper(), role)
            if not target:
                return self.send(token, chat, "اضغط أول على نوع الصورة تحت القطعة، أو اكتب مع الصورة رقم القطعة ونوعها مثل: D000123 مخمل")
            try:
                with app.lock:
                    app.store.piece(target[0])
            except Exception:
                return self.send(token, chat, f"ما لقيت قطعة برقم {target[0]}.")
            return self._save_photo(token, chat, msg, target[0], target[1])
        if not chat or not text:
            return
        if staff and chat in self.link_wait:
            import staff_menu
            if text.startswith("/") or re.match(r"^[a-z]{1,3}:", text) or staff_menu.section_name(text):
                self.link_wait.pop(chat, None)
            else:
                return self._save_hero_link(token, chat, text)
        if staff and chat in self.dom_wait:
            import staff_menu
            if text.startswith("/") or re.match(r"^[a-z]{1,3}:", text) or staff_menu.section_name(text):
                self.dom_wait.pop(chat, None) if text != "c:dme" else None
            else:
                import control
                dom = control.clean_domain(text)
                if not dom:
                    return self.send(token, chat, "اكتب الدومين بس، مثل almshrqi.com")
                self.dom_wait.pop(chat, None)
                control.set_domain(app, dom)
                with app.lock:
                    t, k = control.domain_view(app)
                return self.send(token, chat, "✅ صار عنوان الموقع https://" + dom + "\n\n" + t, markup=k)
        if staff and chat in self.vip_wait:
            import staff_menu
            if text.startswith("/") or re.match(r"^[a-z]{1,3}:", text) or staff_menu.section_name(text):
                self.vip_wait.pop(chat, None) if text not in ("c:va", "c:vy", "c:vr") else None
            else:
                return self._vip_step(token, chat, text)
        if staff and chat in self.inv_wait:
            import staff_menu
            w = self.inv_wait.pop(chat, None)
            if not (text.startswith("/") or re.match(r"^[a-z]{1,3}:", text) or staff_menu.section_name(text)) and time.time() - (w or 0) < 900:
                return self._invoice_search(token, chat, text)
        if staff and chat in self.pin_wait:
            w = self.pin_wait.pop(chat)
            if not (text.startswith("/") or re.match(r"^[a-z]{1,3}:", text)) and time.time() - w < 900 and self._is_owner(chat):
                import pin_gate
                from core import GoldError
                try:
                    if msg.get("message_id"):
                        self.call(token, "deleteMessage", {"chat_id": chat, "message_id": msg["message_id"]})
                except Exception:
                    pass
                try:
                    with app.lock:
                        pin_gate.set_pin(app.store, text)
                except GoldError as e:
                    self.pin_wait[chat] = time.time()
                    return self.send(token, chat, "%s. اكتبه مرة ثانية:" % e)
                return self.send(token, chat, "✅ انحفظ الرقم السري. من الحين لوحة الإدارة تطلبه أول.")
        if staff and chat in self.pw_wait:
            self.pw_wait.pop(chat, None)
            if not (text.startswith("/") or re.match(r"^[a-z]{1,3}:", text)):
                return self._pw_set(token, chat, text, msg)
        if staff and chat in self.tech_wait:
            w = self.tech_wait[chat]
            if re.match(r"^[a-z]{1,3}:", text):
                pass                                # a button: handled below, the discussion stays open
            elif text.startswith("/") or time.time() - w.get("ts", 0) > (1800 if w.get("mode") == "after" else 3600):
                self.tech_wait.pop(chat, None)
            elif w.get("mode") == "fault":
                self.tech_wait.pop(chat, None)
                return self._tech_ask(token, chat, text)
            elif w.get("mode") == "after":
                import staff_menu as _sm
                if _sm.section_name(text):              # a menu button under the chat: the owner moved on
                    self.tech_wait.pop(chat, None)
                elif w.get("busy"):
                    return self.send(token, chat, "⏳ الفني لسا يشتغل على الطلب. انتظر رده، وبعدها رد عليه.")
                else:
                    self.send(token, chat, "🛠️ وصل ردك للفني، يكمّل على أساسه… (من 3 إلى 10 دقائق)")
                    return self._tech_build(token, chat, w["request"], w.get("words", ""), reply=text)
            else:
                w["ts"] = time.time()
                return self._tech_chat(token, chat, text)
        if staff and chat in self.price_wait:
            import staff_menu
            if text.startswith("/") or re.match(r"^[a-z]{1,3}:", text) or staff_menu.section_name(text):
                self.price_wait.pop(chat, None) if not text.startswith("c:pr") else None
            else:
                return self._price_step(token, chat, text)
        if staff and re.match(r"/(price|vip|call|status)\b", text):
            return self._control_cmd(token, chat, text)
        if staff and text in ("/photos", "/صور", "قطع بدون صور"):
            return self._pending_list(token, chat)
        if text.startswith("/start inv_"):
            return self._join(token, chat, uid, msg, text.split("inv_", 1)[1].strip())
        if staff and text in ("/start", "/menu", "/القائمة"):
            import staff_menu
            return self.send(token, chat, "الأقسام في الأزرار تحت، وكل قسم يفتح خياراته هنا. وأي سؤال ثاني اكتبه والوكيل يجاوبك.",
                             markup=staff_menu.keyboard())
        if staff and self._staff_menu(token, chat, uid, text, msg.get("_mid")):
            return
        if staff and (text in ("/channel", "/قناة") or text.startswith("ch:")):
            return self._channel_cmd(token, chat, uid, text)
        if staff and text.startswith("/post"):
            code = (text.split() + [""])[1].strip().upper()
            import tg_channel
            with app.lock:
                ch = tg_channel.get(app.store)
                try:
                    p = app.store.piece(code) if code else None
                except Exception:
                    p = None
                why = ("القناة مو مربوطة، أرسل /channel" if not ch.get("id") else "اكتب رقم القطعة: /post D000123" if not code
                       else f"ما لقيت قطعة برقم {code}." if not p else "القطعة مو معروضة في الموقع أو انباعت." if p["status"] != "available" or not p["show_online"]
                       else "القطعة ما لها صور." if not any(__import__("core").piece_roles(p).values()) else "")
                was = bool(tg_channel.posted(app.store, code)) if not why else False
            if was:
                gone = self._verify_posts(token, [code])
                with app.lock:
                    tg_channel.forget(app.store, gone)
                    if tg_channel.posted(app.store, code):
                        why = "منشورها موجود في القناة."
            if why:
                return self.send(token, chat, why)
            return self.send(token, chat, "نزلت في القناة." if self._post_piece(token, code) else "ما قدرت أنشرها الحين، وبحاول مرة ثانية.")
        if text.startswith("/admin"):
            return self._link_try(token, chat, uid, msg, text.split()[-1] if len(text.split()) > 1 else "")
        if not staff:                                 # the bot is the shop's tool; customers follow the channel
            if (msg.get("chat") or {}).get("type") == "private":
                self._public_reply(token, chat)
            return
        if staff and text in ("/customer", "/staff"):
            self.mode[chat] = text[1:]
            self.send(token, chat, "وضع الزبون: كلمني كأنك زبون." if text == "/customer" else "رجعنا للوكيل الداخلي.")
            return
        if staff and self.mode.get(chat, "staff") == "staff":
            self.call(token, "sendChatAction", {"chat_id": chat, "action": "typing"})
            ans = app.staff.ask(f"tg{uid}", text if not text.startswith("/") else "عطني ملخص اليوم")
            self.send(token, chat, ans)
            return
        # ---- staff testing as a customer (/customer): the same sales brain as the website
        if text == "/start":
            text = "السلام عليكم"
        self.call(token, "sendChatAction", {"chat_id": chat, "action": "typing"})
        res = app.agent.chat(f"tg{chat}", text, visitor=f"tg{uid}")
        base = getattr(app, "public_url", "") or ""
        if res.get("text"):
            self.send(token, chat, res["text"].replace("{BASE}", base))
        media = os.path.join(app.store.base_dir, "media", app.store.mode)
        for p in res.get("pieces", [])[:3]:
            cap = f"{p['title']}\nعيار {p['karat']} · {p['weight']} جم\n{p['price']:,} ريال يمني (بسعر اليوم شامل المصنعية)"
            btn = [{"text": "أبغى هذي", "callback_data": f"أبغى {p['code']}"}]
            if base:
                btn.append({"text": "صفحة القطعة", "url": f"{base}/p/{p['code']}"})
            photo = (p.get("photo") or "").split("?")[0].replace("/media/", "")
            fp = os.path.join(media, photo) if photo else ""
            if fp and os.path.isfile(fp):
                self.send_photo(token, chat, fp, cap, btn)
            else:
                self.send(token, chat, cap, btn)
        if res.get("offer"):
            o = res["offer"]
            btn = [{"text": "احجز أو اشترِ من الموقع" if __import__("core").site_open(app.store) else "صفحة القطعة", "url": f"{base}/p/{o['code']}"}] if base else []
            if o.get("wa"):
                btn.append({"text": "كلّم المبيعات على واتساب", "url": o["wa"].replace("%7BBASE%7D", base).replace("{BASE}", base)})
            self.send(token, chat, f"{o['title']} — {o['price']:,} ريال. اختر الطريقة:", btn or None)
        elif res.get("handoff"):
            self.send(token, chat, "للتواصل مع فريق المبيعات:", [{"text": "واتساب", "url": res["handoff"].replace("%7BBASE%7D", base).replace("{BASE}", base)}])
