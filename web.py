# -*- coding: utf-8 -*-
"""Website server: customer site, piece pages (/p/CODE, also the QR target), assistant, analytics, requests.

Security: strict headers + CSP, per-IP rate limits, body-size limits, whitelisted static paths, receipts stored
outside any served folder, payment accounts revealed only after the terms are accepted (signed token).
"""
import base64
import hashlib
import hmac
import core
import ipaddress
import json, datetime as dt
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import GoldError
import admin

BASE = os.environ.get("GAMAL_CODE_DIR") or getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.join(BASE, "site")
SITE = os.path.join(SITE_DIR, "index.html")
MAX_BODY = 20_000
MAX_UPLOAD = 4_500_000          # receipt image as base64 JSON
MAX_SYNC = 12_000_000           # a branch sending new pieces with their three photos
MAX_RELAY = 12_000_000          # one message between the shop's two laptops (till_relay.py)
MAX_PIECE = 400_000             # a piece of the shop computer's own copy (shop_backup.py)
MAX_VOICE = 1_500_000           # one recorded sentence (up to ~25 s) as base64 JSON
STATIC = re.compile(r"/(img|fonts|js|css)/([A-Za-z0-9_.-]+\.(png|jpg|jpeg|webp|woff2|js|css|svg))")
CTYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "woff2": "font/woff2",
          "mp4": "video/mp4", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8", "svg": "image/svg+xml"}
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; "
       "base-uri 'self'; form-action 'self'; object-src 'none'")
LIMITS = {"pair": (6, 3600), "live": (20, 3600), "upd": (900, 60), "voice": (60, 60), "turn": (20, 60), "login": (6, 300), "chat": (12, 60), "terms": (10, 60), "request": (3, 600), "ev": (40, 60), "api": (240, 60), "relay": (1200, 60), "static": (600, 60), "desk": (1200, 60), "desk_in": (40, 300), "scan": (40, 60)}


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def media_dir(store, kind="media"):
    d = os.path.join(store.base_dir, kind, store.mode)
    os.makedirs(d, exist_ok=True)
    return d


def _codes(data):
    """One piece («code») or several («codes»: the customer's picks or a bride set), cleaned, in a fixed order."""
    raw = data.get("codes") if isinstance(data.get("codes"), list) else [data.get("code", "")]
    return sorted({re.sub(r"[^A-Z0-9]", "", str(c).upper())[:20] for c in raw if str(c).strip()} - {""})[:20]


class Server:
    def __init__(self, app, port=8080, host="0.0.0.0"):
        self.app = app
        self.port = port
        self.rate = {}
        self.rate_lock = threading.Lock()
        class _Srv(ThreadingHTTPServer):
            request_queue_size = 256         # many visitors at once (a TikTok post): queue them, never reset the connection
            daemon_threads = True
        self.httpd = _Srv((host, port), self._handler())
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()

    def url(self):
        return f"http://{lan_ip()}:{self.port}"

    def limited(self, ip, key):
        n, win = LIMITS[key]
        now = time.time()
        with self.rate_lock:
            b = [t for t in self.rate.get((ip, key), []) if now - t < win]
            b.append(now)
            self.rate[(ip, key)] = b
            if len(self.rate) > 20000:
                self.rate.clear()
        return len(b) > n

    # ---- signed token proving the terms were shown and accepted before accounts are revealed
    def _secret(self):
        return self.app.store.setting("secret").encode()

    def terms_token(self, code, kind, amount=0):
        """Carries the amount the customer was shown: if the gold price moves while he transfers, his receipt is still right."""
        ts, am = str(int(time.time())), str(int(round(amount)))
        sig = hmac.new(self._secret(), f"{code}|{kind}|{ts}|{am}".encode(), hashlib.sha256).hexdigest()[:32]
        return f"{ts}.{am}.{sig}"

    def token_amount(self, tok):
        try:
            return float(tok.split(".")[1])
        except (IndexError, ValueError):
            return 0

    def check_token(self, tok, code, kind):
        try:
            ts, am, sig = tok.split(".")
            if time.time() - int(ts) > 6 * 3600:
                return False
            good = hmac.new(self._secret(), f"{code}|{kind}|{ts}|{am}".encode(), hashlib.sha256).hexdigest()[:32]
            return hmac.compare_digest(good, sig)
        except Exception:
            return False

    # ---- payloads
    def shops(self):
        """Where customers can come: only the shop on show (by its shop name), or every shop when all are shown."""
        s = self.app.store
        st, bid = core.storefront(s), core.online_branch(s)
        rows = s.branches()
        if bid:
            b = next((x for x in rows if x["id"] == bid), None) or {}
            return [{"n": st["name"], "addr": st["address"], "phone": b.get("phone"), "map": b.get("map_url"), "one": True}]
        return [{"n": b["name"], "addr": b["address"], "phone": b["phone"], "map": b["map_url"]} for b in rows]

    def site_payload(self):
        s = self.app.store
        bid = core.online_branch(s)
        pr = s.current_prices()
        # the change is against the last price of an EARLIER day (yesterday's close), so fixing a typo today never shows a fake rise or fall
        prev = s.one("SELECT * FROM prices WHERE substr(created_at,1,10) < ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                     (str(pr["created_at"])[:10],)) if pr else None
        prices = None
        if pr:
            ch = lambda k: (pr[k] - prev[k]) if prev and prev[k] else 0
            prices = {"k21": {"sell": pr["k21_sell"], "buy": pr["k21_buy"], "chg": ch("k21_sell")},
                      "pound": {"sell": pr["pound_sell"], "buy": pr["pound_buy"], "chg": ch("pound_sell")},
                      "updated": pr["created_at"], "rates": {"sar": pr["sar_rate"], "usd": pr["usd_rate"]}}
        hist = s.q("""SELECT substr(created_at,1,10) d, k21_sell v FROM prices WHERE rowid IN
                      (SELECT MAX(rowid) FROM prices GROUP BY substr(created_at,1,10)) ORDER BY d DESC LIMIT 30""")[::-1]
        res = s.setting("reservation")
        ai = self.app.agent.cfg()
        alias = {}                   # label code of an identical piece («الحبات») → the one the site shows
        return {"v": 2, "demo": s.mode == "demo", "shop": s.setting("shop"), "prices": prices, "history": hist,
                "links": self._links(s), "deposit_pct": res["deposit_pct"],
                "branches": self.shops(),
                "pieces": self.live_pieces(s, bid, alias),
                "alias": alias,
                "soldout": self.soldout(s, bid),
                "policy": {"deposit": s.policy_text("deposit"), "full": s.policy_text("full")},
                "ai": bool(ai.get("enabled") and ai.get("api_key")),
                "hero": ["/media/" + n for n in (s.setting("hero", []) or []) if n][:3],
                "heroVideo": self._hero_video(s), "arrival": self._arrival(s),
                "catImgs": {k: "/media/" + n for k, n in (s.setting("cat_imgs", {}) or {}).items() if n}}

    @staticmethod
    def _links(s):
        """The shop's links, with the Telegram channel filled from the linked channel when none is typed."""
        lk = dict(s.setting("links", {}) or {})
        if not str(lk.get("telegram") or "").startswith("https://"):
            lk.pop("telegram", None)
            try:
                import tg_channel
                u = (tg_channel.get(s).get("username") or "").lstrip("@")
                if u:
                    lk["telegram"] = "https://t.me/" + u
            except Exception:
                pass
        return lk

    def live_pieces(self, s, bid=False, alias=None):
        """Pieces on offer, plus the ones under a website order: those stay on the page marked «محجوزة».
        Identical pieces («الحبات», one per label) show once: the free one first; every label's QR still opens it."""
        held = core.held_codes(s)
        out = []
        rows = [p for p in s.list_pieces(stock=True) if core.online_ok(s, p, bid)]
        order = {p["code"]: i for i, p in enumerate(rows)}
        rows.sort(key=lambda p: 1 if (p["status"] == "reserved" or p["code"] in held) and p.get("twin") else 0)
        rows, al = core.Store.one_of_twins(rows)
        shown = {p["twin"]: p["code"] for p in rows if p.get("twin")}
        for p in s.q("SELECT code, twin FROM pieces WHERE twin IS NOT NULL AND status='sold'"):
            if p["twin"] in shown:
                al[p["code"]] = shown[p["twin"]]          # a sold label of a piece still on offer opens the one on offer
        if alias is not None:
            alias.update(al)
        rows.sort(key=lambda p: order[p["code"]])
        for p in rows:
            d = dict(self.app.agent._public(p, p.get("price")), gallery=self.gallery(p))
            if p["code"] in held or p["status"] == "reserved":
                d["status"] = "reserved"
            if p.get("set_code"):
                d["set_code"], d["set_slot"], d["_set_title"] = p["set_code"], p.get("set_slot") or "", p.get("set_title") or ""
            out.append(d)
        return out + self.live_sets(out)

    @staticmethod
    def live_sets(pieces):
        """Dec 2026: a set on the site is its pieces still on offer, shown together as one set (with no word about what
        went); each piece also stays on sale by itself. Once its base (chain and earrings) is gone it is no longer a set."""
        groups = {}
        for d in pieces:
            if d.get("set_code") and d.get("status") == "available":
                groups.setdefault(d["set_code"], []).append(d)
        out = []
        for code, ps in groups.items():
            if not all(any(x.get("set_slot") == b for x in ps) for b in core.SET_BASE):
                for x in ps:
                    x.pop("set_code", None)            # separated: plain pieces now
                continue
            ps.sort(key=lambda x: core.SET_SLOTS.index(x["set_slot"]) if x.get("set_slot") in core.SET_SLOTS else 9)
            gal = []
            for x in ps:
                gal += [g for g in (x.get("gallery") or []) if g not in gal][:2]
            title = ps[0].get("_set_title") or ""
            out.append({"code": code, "set": True, "title": title, "kind": "طقم", "karat": ps[0]["karat"],
                        "weight": round(sum(x["weight"] for x in ps), 3), "price": sum(x["price"] or 0 for x in ps),
                        "photo": next((x["photo"] for x in ps if x.get("photo")), None), "gallery": gal[:8], "status": "available",
                        "style": ps[0].get("style"), "occasion": ps[0].get("occasion"), "is_new": any(x.get("is_new") for x in ps),
                        "featured": any(x.get("featured") for x in ps), "items": [x["code"] for x in ps],
                        "parts": [x.get("set_slot") for x in ps]})
            for x in ps:
                x["set_title"] = title
        for d in pieces:
            d.pop("_set_title", None)
        return out

    def soldout(self, s, bid=False):
        """Pieces that just sold: they stay on the page greyed out as «نفذ من المخزون», so visitors see the stock is moving."""
        days = int(s.setting("soldout_days", 21) or 0)
        if days <= 0:
            return []
        since = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        rows = s.q("SELECT * FROM pieces WHERE status='sold' AND show_online=1 AND category!='clean_scrap' AND updated_at>=? ORDER BY updated_at DESC LIMIT 12", (since,))
        out, twins = [], set()
        for p in rows:
            if not core.online_ok(s, p, bid):
                continue
            if p.get("twin"):              # identical pieces: «نفذ» only once the last one went, and shown once
                if p["twin"] in twins or s.one("SELECT 1 FROM pieces WHERE twin=? AND status IN ('available','reserved')", (p["twin"],)):
                    continue
                twins.add(p["twin"])
            try:
                out.append(dict(self.app.agent._public(p), gallery=self.gallery(p), price=None))
            except Exception:
                pass
        return out

    @staticmethod
    def _hero_video(s):
        hv = s.setting("hero_video", None) or {}
        if not hv.get("file"):
            return None
        return {"src": "/media/" + hv["file"], "poster": ("/media/" + hv["poster"]) if hv.get("poster") else "", "code": hv.get("code") or ""}

    @staticmethod
    def _arrival(s):
        ar = s.setting("arrival", None) or {}
        if not ar.get("file"):
            return None
        return {"photo": "/media/" + ar["file"], "code": ar.get("code") or ""}

    def gallery(self, p):
        """A piece's photos for the swipe strip inside its card: the card photo first, then the close-up and the original."""
        roles = core.piece_roles(p)
        first = core.card_photo(p)
        files = [first] + [roles[k] for k in core.PHOTO_ROLES if roles[k] and roles[k] != first] if first else []
        return [self.app.agent._murl(f) for f in dict.fromkeys(files)]

    def certificate_page(self, codes_text, sig):
        """The certificate opens only with the signature printed in the invoice's QR: piece numbers follow each other, so without it
        anyone could walk through them and see what was sold and when. (ok, page)"""
        import invoice_link, live_lock
        with self.app.lock:
            s = self.app.store
            keys = live_lock.link_keys(s) + [str(s.setting("secret", "") or "")]
        if sig and invoice_link.cert_check(keys, codes_text, sig):
            return True, self.certificate(codes_text)
        return False, """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>جمال المشرقي للذهب والمجوهرات</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;text-align:center;
font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;background:#0c0b09;color:#f3ead7}img{height:84px}h1{font-size:20px;color:#d8b35a}p{color:#d9cfb8}a{color:#d8b35a}</style></head>
<body><div><img src="/img/logo_night.png" alt="جمال المشرقي"><h1>الرابط غير صحيح</h1><p>امسح الرمز المطبوع على فاتورتك.</p><a href="/c">تواصل معنا</a></div></body></html>"""

    def certificate(self, codes_text):
        """A plain page proving the pieces came from the shop: photo, kind, weight, karat and the day it was sold.
        Nothing about the buyer."""
        import html as _h
        s = self.app.store
        cards = []
        for code in [x.strip().upper() for x in codes_text.split(".") if x.strip()][:12]:
            with self.app.lock:
                p = s.one("SELECT * FROM pieces WHERE code=?", (code,))
                sold = s.one("""SELECT i.created_at FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id JOIN pieces p ON p.id=ii.piece_id
                                WHERE p.code=? AND i.kind='sale' AND i.status='ok' ORDER BY i.created_at DESC LIMIT 1""", (code,))
            if not p:
                cards.append('<div class="c bad"><b>%s</b><p>هذا الرقم غير مسجل عندنا.</p></div>' % _h.escape(code))
                continue
            ph = (self.gallery(p) or [""])[0]
            title = p["title"] if "title" in p.keys() and p["title"] else p["type"]
            when = ("بيعت من محلنا بتاريخ " + str(sold["created_at"])[:10]) if sold else ("متوفرة في المحل" if p["status"] in ("available", "reserved") else "")
            cards.append('<div class="c">%s<div><b>%s</b><p>رقم القطعة: %s</p><p>الوزن: %s جم · عيار %s</p><p class="w">%s</p></div></div>' % (
                ('<img src="%s" alt="">' % _h.escape(ph)) if ph else "", _h.escape(title), _h.escape(p["code"]), p["weight"], p["karat"], _h.escape(when)))
        return ("""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>شهادة القطعة — جمال المشرقي للذهب والمجوهرات</title><style>
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;background:#0c0b09;color:#f3ead7}
.h{text-align:center;padding:28px 16px 8px}.h img{height:84px}.h h1{font-size:20px;color:#d8b35a;margin:12px 0 4px}.h p{margin:0;color:#b9ad93;font-size:14px}
.c{display:flex;gap:14px;align-items:center;margin:14px;padding:14px;border:1px solid #d8b35a55;border-radius:16px;background:#16140f}
.c img{width:110px;height:110px;object-fit:cover;border-radius:12px}.c b{font-size:17px}.c p{margin:6px 0;color:#d9cfb8;font-size:14px}
.c .w{color:#d8b35a}.bad{border-color:#a33}.f{text-align:center;color:#8d846f;font-size:13px;padding:18px}a{color:#d8b35a}
</style></head><body><div class="h"><img src="/img/logo_night.png" alt="جمال المشرقي"><h1>✓ شهادة قطعة أصلية</h1><p>جمال المشرقي للذهب والمجوهرات — إب</p></div>"""
                + "".join(cards) + '<div class="f">احتفظ بهذه الصفحة. <a href="/c">تواصل معنا</a></div></body></html>')

    def piece_payload(self, code):
        s = self.app.store
        p = s.piece(code)
        if not core.online_ok(s, p):
            return {"code": p["code"], "status": "hidden"}
        d = self.app.agent._public(p)
        roles = core.piece_roles(p)
        d.update({"photos": [self.app.agent._murl(f) for f in json.loads(p["photos"] or "[]")],
                  "gallery": [{"role": k, "url": self.app.agent._murl(roles[k])} for k in core.PHOTO_ROLES if roles[k]],
                  "description": p["description"], "occasion": p["occasion"],
                  "breakdown": s.piece_price(p), "price_time": (s.current_prices() or {}).get("created_at")})
        if p["status"] == "sold":              # a sold piece shows no price at all
            d["price"] = None
            d["breakdown"] = None
        return d

    def _handler(self):
        server = self

        class H(BaseHTTPRequestHandler):
            timeout = 75                      # a visitor whose line died never keeps a thread for ever
            server_version = "GM"
            sys_version = ""

            def log_message(self, *a):
                pass

            def _ip(self):
                """The visitor's real address. Behind Cloudflare's tunnel every request reaches us from 127.0.0.1, so the limits
                (login, api, ...) would be ONE bucket for the whole world — one person could lock the owner out of the panel. The
                header is believed only when the connection itself comes from this machine (the tunnel), never from outside."""
                peer = self.client_address[0]
                if peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                    cf = (self.headers.get("Cf-Connecting-Ip") or "").strip()
                    try:
                        return str(ipaddress.ip_address(cf))
                    except ValueError:
                        pass
                return peer

            def _vip(self):
                return self._ip()[:60]

            def _send(self, code, body, ctype="application/json; charset=utf-8", cache=None, extra=None):
                if isinstance(body, (dict, list)):
                    body = json.dumps(body, ensure_ascii=False).encode()
                elif isinstance(body, str):
                    body = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
                cam, self._camera = getattr(self, "_camera", False), False       # only the sellers' page and its reader's trial may open the camera
                self.send_header("Permissions-Policy", ("camera=(self)" if cam else "camera=()") + ", microphone=(self), geolocation=(), payment=()")
                self.send_header("Cross-Origin-Opener-Policy", "same-origin")
                self.send_header("Content-Security-Policy", CSP.replace("script-src ", "script-src 'wasm-unsafe-eval' ") if cam else CSP)
                if self.headers.get("X-Forwarded-Proto") == "https":
                    self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
                self.send_header("Cache-Control", cache or "no-store")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                for x in getattr(self, "_cookies", None) or ():
                    self.send_header("Set-Cookie", x)
                self._cookies = None
                if getattr(self, "_cookie", None):
                    self.send_header("Set-Cookie", self._cookie)
                    self._cookie = None
                try:
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                    pass      # the page stopped loading (reload, closed): nothing to send to, not an error

            def _file(self, path, ctype, cache="public, max-age=86400"):
                if not os.path.isfile(path):
                    return self._send(404, {"error": "not found"})
                with open(path, "rb") as f:
                    return self._send(200, f.read(), ctype, cache)

            def _video(self, path):
                """A hero video with byte ranges: phones (iPhone above all) refuse to play a video unless the server answers Range."""
                if not os.path.isfile(path):
                    return self._send(404, {"error": "not found"})
                size = os.path.getsize(path)
                start, end, code = 0, size - 1, 200
                m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
                if m and (m.group(1) or m.group(2)):
                    if m.group(1):
                        start, end = int(m.group(1)), (int(m.group(2)) if m.group(2) else size - 1)
                    else:
                        start, end = max(0, size - int(m.group(2))), size - 1
                    end = min(end, size - 1)
                    if start > end or start >= size:
                        return self._send(416, b"", "video/mp4", extra={"Content-Range": "bytes */%d" % size})
                    code = 206
                with open(path, "rb") as f:
                    f.seek(start)
                    body = f.read(end - start + 1)
                ex = {"Accept-Ranges": "bytes"}
                if code == 206:
                    ex["Content-Range"] = "bytes %d-%d/%d" % (start, end, size)
                return self._send(code, body, "video/mp4", "public, max-age=3600", extra=ex)

            def do_HEAD(self):
                self.do_GET()

            def _store_closed(self, staff=True):
                """True for a customer while the store waits for its launch (core.site_open): he gets the piece he scanned and the contact page, nothing else.
                This computer itself (the guard, the updater's trial, the tests) and whoever is signed in to the panel still see the whole site."""
                h = (self.headers.get("Host") or "").split(":")[0].strip().lower()
                if h in ("127.0.0.1", "localhost") and not self.headers.get("Cf-Connecting-Ip"):
                    return False
                with server.app.lock:
                    if core.site_open(server.app.store):
                        return False
                return not (staff and admin.user_for(server.app, self.headers.get("Cookie")))      # staff=False: a scanned label opens the same for everyone

            def do_GET(self):
                uu = urllib.parse.urlparse(self.path)
                path, u_q = uu.path, uu.query
                app = server.app
                h = self.headers.get("Host", "")
                # the shop's own address (or one the owner added in Telegram) is the only one ever believed; any other Host header changes nothing
                hn = h.split(":")[0].strip().lower()
                if hn and "https://" + hn != getattr(app, "public_url", "") and "trycloudflare" not in hn:
                    try:
                        import tg_channel
                        with app.lock:
                            if tg_channel.site_host_ok(app.store, hn):
                                app.public_url = "https://" + hn
                                if app.store.setting("public_url") != app.public_url:
                                    app.store.set_setting("public_url", app.public_url)
                                    app.store.db.commit()
                    except Exception as e:
                        print("public_url:", e, flush=True)
                if path.startswith("/api/") and server.limited(self._ip(), "api"):
                    return self._send(429, {"error": "too many requests"})
                try:
                    closed = path in ("/", "/robots.txt", "/scene", "/api/site", "/api/avail", "/api/voice/status") or path.startswith(("/p/", "/api/piece/"))
                    closed = closed and self._store_closed(not path.startswith("/p/"))
                    if closed and path.startswith("/p/") and re.fullmatch(r"/p/[A-Za-z0-9]{1,20}", path):
                        import piece_page
                        if server.limited(self._ip(), "scan"):
                            return self._send(429, "محاولات كثيرة، انتظر دقيقة", "text/plain; charset=utf-8")
                        code, html = piece_page.page(server, path[3:])
                        return self._send(code, html, "text/html; charset=utf-8", "no-store", {"X-Robots-Tag": "noindex, nofollow"})
                    if closed and path == "/":
                        return self._send(302, b"", "text/plain; charset=utf-8", "no-store", {"Location": "/c"})
                    if closed and path == "/robots.txt":
                        return self._send(200, b"User-agent: *\nDisallow: /\n", "text/plain; charset=utf-8", "no-cache")
                    if closed:
                        return self._send(404, {"error": "not found"})
                    if path == "/robots.txt":
                        return self._send(200, b"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api/\n", "text/plain; charset=utf-8", "no-cache")
                    mc = re.fullmatch(r"/[Cc]/([A-Za-z0-9.]{1,250})(?:/([A-Fa-f0-9]{1,40}))?", path)     # the certificate behind the invoice's QR
                    if mc:
                        ok, html = server.certificate_page(mc.group(1), mc.group(2))
                        return self._send(200 if ok else 404, html.encode(), "text/html; charset=utf-8", "no-store")
                    if re.fullmatch(r"/P/[A-Za-z0-9]{1,20}", path):          # label QR (capitals make a smaller code)
                        return self._send(302, b"", "text/plain; charset=utf-8", "no-cache", {"Location": "/p/" + path[3:].upper()})
                    if path == "/" or re.fullmatch(r"/p/[A-Za-z0-9]{1,20}", path):
                        with open(SITE, "rb") as f:
                            html = f.read().replace(b"<head>", b'<head><base href="/">', 1)
                        try:                      # the shop's own social pages, for search engines (sameAs)
                            with app.lock:
                                lk = app.store.setting("links", {}) or {}
                            same = [v for k, v in lk.items() if k != "whatsapp" and str(v).startswith("https://")]
                        except Exception:
                            same = []
                        html = html.replace(b"__SAMEAS__", json.dumps(same).encode())
                        return self._send(200, html, "text/html; charset=utf-8", "no-cache")
                    m = STATIC.fullmatch(path)
                    if m and server.limited(self._ip(), "static"):
                        return self._send(429, {"error": "too many requests"})
                    if m:
                        return self._file(os.path.join(SITE_DIR, m.group(1), m.group(2)), CTYPES[m.group(3)])
                    m = re.fullmatch(r"/media/([A-Za-z0-9_-]+\.(jpg|jpeg|png|webp|mp4))", path)
                    if m:
                        with app.lock:
                            d = media_dir(app.store)
                        if m.group(2) == "mp4":
                            return self._video(os.path.join(d, m.group(1)))
                        return self._file(os.path.join(d, m.group(1)), CTYPES[m.group(2)], "public, max-age=600")
                    m = re.fullmatch(r"/drivers/([a-z0-9_]{2,40})\.zip", path)   # the shop's driver library, for the branch programs
                    if m:
                        for d in (os.path.join(app.store.base_dir, "drivers"), os.path.join(BASE, "drivers_lib")):
                            fp = os.path.join(d, m.group(1) + ".zip")
                            if os.path.isfile(fp):
                                return self._file(fp, "application/zip", "public, max-age=3600")
                        return self._send(404, {"error": "not found"})
                    if path in ("/cashier", "/cashier/"):      # the sellers' page (desk.py): nothing in it until they sign in
                        self._camera = True                    # the count with the phone's camera
                        with open(os.path.join(SITE_DIR, "cashier.html"), "rb") as f:
                            return self._send(200, f.read(), "text/html; charset=utf-8", "no-cache", {"X-Robots-Tag": "noindex, nofollow"})
                    m = {"/cashier/scan": ("index.html", "text/html; charset=utf-8"), "/cashier/scan/zxing.js": ("zxing.js", "text/javascript; charset=utf-8"),
                         "/cashier/scan/engine.js": ("engine.js", "text/javascript; charset=utf-8"), "/cashier/scan/reader.wasm": ("zxing_reader.wasm", "application/wasm")}.get(path.rstrip("/"))
                    if m and m[0] == "index.html" and self.headers.get("Cf-Connecting-Ip"):      # the trial is over (1 Jan 2027): the same camera is inside the sellers' page
                        return self._send(302, b"", "text/plain; charset=utf-8", "no-store", {"Location": "/cashier"})
                    if m:                                      # the trial of counting with a phone's camera: reads labels in the browser, asks the shop's data nothing
                        self._camera = True
                        with open(os.path.join(SITE_DIR, "scan", m[0]), "rb") as f:
                            return self._send(200, f.read(), m[1], "no-cache" if m[0] in ("index.html", "engine.js") else "public, max-age=86400", {"X-Robots-Tag": "noindex, nofollow"})
                    if path == "/cashier/paper":
                        import desk
                        if server.limited(self._ip(), "desk"):
                            return self._send(429, {"error": "too many requests"})
                        q = urllib.parse.parse_qs(u_q)
                        with app.lock:
                            me = desk.who(app.store, self.headers.get("Cookie"))
                        k, o = (int(x) if x.isdigit() and len(x) < 9 else 0 for x in ((q.get("p") or ["0"])[0], (q.get("o") or ["0"])[0]))
                        try:
                            b, size, pages = desk.paper_piece(app, me, (q.get("n") or [""])[0], k, o)
                        except desk.NoPicture as e:
                            return self._send(500, {"error": "no picture", "why": str(e)}, cache="no-store")
                        return self._send(200, b, "application/octet-stream", "no-store", {"X-Pages": str(pages), "X-Size": str(size)})
                    if path in ("/pos/book.js", "/cashier/book.js"):      # the screens of the money and weight book, the same for both
                        with open(os.path.join(BASE, "ui", "book.js"), "rb") as f:
                            return self._send(200, f.read(), "text/javascript; charset=utf-8", "no-cache", {"X-Robots-Tag": "noindex, nofollow"})
                    if path in ("/pos", "/pos/", "/pos/index.html"):
                        # the shop program's own screen: only for the computer it runs on
                        if self.client_address[0] not in ("127.0.0.1", "::1"):
                            return self._send(404, {"error": "not found"})
                        with open(os.path.join(BASE, "ui", "index.html"), "rb") as f:
                            return self._send(200, f.read(), "text/html; charset=utf-8", "no-store")
                    m = re.fullmatch(r"/assets/((?:fonts/)?[A-Za-z0-9_.-]+\.(png|woff2|jpg|webp))", path)
                    if m:
                        return self._file(os.path.join(BASE, "assets", m.group(1)), CTYPES[m.group(2)])
                    mw = re.fullmatch(r"/w/([A-Za-z0-9-]{1,30})/([0-9a-f]{12})(\.png)?", path)
                    if mw:                              # staff (inside Telegram): copy the invoice picture, open the customer's WhatsApp
                        import invoice_link, invoices_tg
                        if server.limited(self._ip(), "api"):
                            return self._send(429, {"error": "too many requests"})
                        with app.lock:
                            ok = invoice_link.check([str(app.store.setting("secret", "") or "")], "w:" + mw.group(1), mw.group(2))
                            inv = None
                            if ok:
                                try:
                                    inv = dict(app.store.invoice(mw.group(1)))
                                    inv["number"] = invoice_link.shop_number(app.store, mw.group(1))
                                except Exception:
                                    inv = None
                        if not ok or not inv:
                            return self._send(404, {"error": "not found"})
                        import importlib.util
                        kept = invoice_link.stored_pic(app.store, mw.group(1))
                        pil = kept is not None or importlib.util.find_spec("PIL") is not None
                        if mw.group(3):
                            if kept:
                                return self._send(200, kept, "image/png", "no-store", {"X-Robots-Tag": "noindex"})
                            if not pil:
                                return self._send(503, {"error": "picture library missing"})
                            import invoice_render
                            return self._send(200, invoice_render.png(inv, "customer", 1600), "image/png", "no-store", {"X-Robots-Tag": "noindex"})
                        wa = invoices_tg.wa_url(inv)
                        page = ('''<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="robots" content="noindex,nofollow">
<title>فاتورة %(no)s</title><script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>body{margin:0;background:#0b0906;color:#f2eadb;font-family:Tahoma,sans-serif;text-align:center;padding:12px 12px max(18px,env(safe-area-inset-bottom))}
img{display:block;width:100%%;border-radius:10px;margin:0 auto 14px;-webkit-touch-callout:default}
button{display:block;width:100%%;border:0;border-radius:14px;padding:16px;font-size:18px;font-weight:700;font-family:inherit;background:linear-gradient(145deg,#f3dca2,#d9b872);color:#1a1205;margin-top:10px}
button.alt{background:#1f1a12;color:#f3dca2;border:1px solid rgba(217,184,114,.35);font-size:16px}
#msg{min-height:1.4em;margin-top:12px;font-size:15px;line-height:1.7}</style></head><body>
<img id="im" alt="فاتورة %(no)s" style="display:none">
<button id="go">📋 انسخ الفاتورة وافتح واتساب</button>
<button id="wa" class="alt">افتح واتساب فقط</button>
<div id="msg">%(first)s</div>
<script>
const tg=window.Telegram&&Telegram.WebApp;try{tg&&tg.ready();tg&&tg.expand()}catch(e){}
const WA=%(wa)s,IMG=%(pngj)s,NO=%(noj)s,msg=document.getElementById('msg');
let blobP=null,tries=0;const im=document.getElementById('im');
function load(){blobP=fetch(IMG+'?t='+Date.now(),{cache:'no-store'}).then(r=>{if(!r.ok)throw new Error('http '+r.status);return r.blob()})
  .then(b=>{const p=b.type==='image/png'?b:new Blob([b],{type:'image/png'});im.src=URL.createObjectURL(p);im.style.display='block';return p});
  blobP.catch(e=>{im.style.display='none';if(++tries<20){msg.textContent='⏳ الفاتورة تتجهز في السيرفر… لحظات ('+tries+')';setTimeout(load,6000)}
    else msg.textContent='ما قدرت أجهّز صورة الفاتورة ('+e.message+'). صوّر هذه الشاشة وأرسلها.'})}
load();
function openWA(){try{if(tg&&tg.openLink){tg.openLink(WA);return}}catch(e){}location.href=WA}
document.getElementById('go').onclick=async()=>{let ok=false,why='';
  try{if(navigator.clipboard&&window.ClipboardItem){await navigator.clipboard.write([new ClipboardItem({'image/png':blobP})]);ok=true}else why='no-api'}catch(e){why=e.name||String(e)}
  if(ok){msg.textContent='✓ انتسخت الفاتورة. في محادثة العميل: الصق ثم أرسل.';setTimeout(openWA,250);return}
  try{const b=await blobP,f=new File([b],'invoice-'+NO+'.png',{type:'image/png'});      // no copying here: the phone's share sheet sends the picture itself
    if(navigator.canShare&&navigator.canShare({files:[f]})){await navigator.share({files:[f]});msg.textContent='✓ تم. لو ما اخترت محادثة العميل اضغط «افتح واتساب فقط».';return}}catch(e){if(e&&e.name==='AbortError')return}
  msg.textContent='جوالك ما سمح بالنسخ من هنا ('+why+'): اضغط مطولاً على صورة الفاتورة ← نسخ، ثم «افتح واتساب فقط».'};
document.getElementById('wa').onclick=openWA;
</script></body></html>''') % {"no": inv["number"], "png": "/w/%s/%s.png" % (mw.group(1), mw.group(2)),
                                    "pngj": json.dumps("/w/%s/%s.png" % (mw.group(1), mw.group(2))), "wa": json.dumps(wa), "noj": json.dumps(inv["number"]),
                                    "first": ("الفاتورة %s · %s" % (inv["number"], (str(inv.get("customer_name") or "") or "بدون اسم").replace("<", "").replace("&", "")))
                                    if pil else "⏳ السيرفر يركّب مكتبة الصور الآن (مرة واحدة فقط)، الفاتورة تطلع خلال دقائق."}
                        return self._send(200, page.encode(), "text/html; charset=utf-8", "no-store", {"X-Robots-Tag": "noindex, nofollow"})
                    mi = re.fullmatch(r"/i/([A-Za-z0-9-]{1,30})/([0-9a-f]{12})(\.pdf|\.png)?", path)
                    if mi:                              # the invoice a customer got on WhatsApp: the same look as the paper
                        import invoice_link
                        if server.limited(self._ip(), "api"):
                            return self._send(429, {"error": "too many requests"})
                        with app.lock:
                            import live_lock
                            keys = live_lock.link_keys(app.store) + [str(app.store.setting("secret", "") or "")]
                            ok = invoice_link.check(keys, mi.group(1), mi.group(2))
                            inv = invoice_link.find(app.store, mi.group(1)) if ok else None
                        if not ok:
                            return self._send(404, {"error": "not found"})
                        if not inv or inv.get("kind") != "sale":
                            return self._send(200, ('<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                                                    '<meta name="robots" content="noindex"><meta http-equiv="refresh" content="5"><title>الفاتورة</title></head>'
                                                    '<body style="font-family:Tahoma,sans-serif;background:#050403;color:#f2eadb;display:grid;place-items:center;min-height:90vh;text-align:center">'
                                                    '<p>الفاتورة في الطريق، تظهر هنا خلال ثواني.</p></body></html>').encode(),
                                              "text/html; charset=utf-8", "no-store", {"X-Robots-Tag": "noindex, nofollow"})
                        import importlib.util
                        srvno = inv.get("server_number") or inv["number"]
                        kept_pdf = invoice_link.stored_pic(app.store, srvno, "pdf")
                        kept_png = invoice_link.stored_pic(app.store, srvno, "png")
                        can_draw = importlib.util.find_spec("PIL") is not None
                        old = str(inv.get("created_at") or "")[:10] < (dt.date.today() - dt.timedelta(days=invoice_link.KEEP_DAYS)).isoformat()
                        if (old and not (kept_pdf or kept_png)) or not (kept_pdf or kept_png or can_draw):
                            if mi.group(3):
                                return self._send(404, {"error": "expired"})
                            return self._send(200, ('<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                                                    '<meta name="robots" content="noindex"><title>الفاتورة</title></head>'
                                                    '<body style="font-family:Tahoma,sans-serif;background:#050403;color:#f2eadb;display:grid;place-items:center;min-height:90vh;text-align:center;padding:20px">'
                                                    '<div><p style="font-size:19px">انتهت صلاحية رابط الفاتورة %s.</p><p style="color:#bba980">اطلب نسخة جديدة من مجوهرات جمال المشرقي، فواتيرك محفوظة عندنا.</p></div></body></html>' % inv["number"]).encode(),
                                              "text/html; charset=utf-8", "no-store", {"X-Robots-Tag": "noindex, nofollow"})
                        if mi.group(3) == ".pdf":
                            if not kept_pdf:
                                import invoice_render
                                kept_pdf = invoice_render.pdf_e(inv)
                            # «تحميل»: a phone (WhatsApp's own browser too) ignores the link's download hint and only shows the
                            # page; "attachment" makes it save the PDF file (Dec 2026). Without ?dl it still opens in the browser.
                            how = "attachment" if "dl=1" in u_q.split("&") else "inline"
                            return self._send(200, kept_pdf, "application/pdf", "no-store",          # numbers repeat after a reset: never a phone's old copy
                                              {"Content-Disposition": '%s; filename="invoice-%s.pdf"' % (how, inv["number"]), "X-Robots-Tag": "noindex"})
                        if mi.group(3) == ".png":
                            if not kept_png:
                                import invoice_render
                                kept_png = invoice_render.png(inv, "customer", 1600)
                            return self._send(200, kept_png, "image/png", "no-store", {"X-Robots-Tag": "noindex"})
                        base = "/i/%s/%s" % (mi.group(1), mi.group(2))
                        full = core.SITE_DEFAULT + base
                        page = ('<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                                '<meta name="robots" content="noindex,nofollow"><title>فاتورة %(no)s · مجوهرات جمال المشرقي</title>'
                                '<meta property="og:title" content="فاتورة %(no)s · مجوهرات جمال المشرقي"><meta property="og:description" content="فاتورتك الإلكترونية — ملبوس العافية">'
                                '<meta property="og:image" content="%(full)s.png"><meta property="og:type" content="website">'
                                '<style>body{margin:0;background:#050403;color:#f2eadb;font-family:Tahoma,sans-serif;text-align:center;padding:14px}'
                                'img{display:block;width:100%%;max-width:1100px;margin:0 auto;border-radius:10px;box-shadow:0 10px 40px rgba(0,0,0,.5)}'
                                'a{display:inline-block;margin:16px 6px 4px;padding:13px 24px;border-radius:12px;background:#d9b872;color:#1a1205;text-decoration:none;font-weight:700}</style></head>'
                                '<body><img src="%(base)s.png" alt="فاتورة %(no)s"><a href="%(base)s.pdf?dl=1" download="invoice-%(no)s.pdf">تحميل الفاتورة PDF</a></body></html>'
                                % {"no": inv["number"], "base": base, "full": full})
                        return self._send(200, page.encode(), "text/html; charset=utf-8", "no-store", {"X-Robots-Tag": "noindex, nofollow"})
                    if path in ("/c", "/C", "/c/", "/C/"):    # «تواصل معنا»: reached only from the QR on the printed invoice
                        with open(os.path.join(SITE_DIR, "contact.html"), "rb") as f:
                            html = f.read()
                        site_on = True
                        try:
                            with app.lock:
                                lk = server._links(app.store)
                                site_on = core.features(app.store).get("contact_site", True) and core.site_open(app.store)
                        except Exception:
                            lk = {}
                        lk = {k: str(v) for k, v in lk.items() if k in ("whatsapp", "wa_channel", "telegram", "facebook", "tiktok", "instagram", "gmaps")}
                        if site_on:                        # the owner shows or hides the website button (Telegram «🧩 الميزات»)
                            lk["site"] = "https://" + core.SITE_DOMAINS[0]
                        html = html.replace(b"__LINKS__", json.dumps(lk).replace("</", "<\\/").encode())
                        return self._send(200, html, "text/html; charset=utf-8", "no-cache", {"X-Robots-Tag": "noindex, nofollow"})
                    if path == "/scene":        # standalone cinematic scroll prototype
                        with open(os.path.join(SITE_DIR, "scene.html"), "rb") as f:
                            return self._send(200, f.read(), "text/html; charset=utf-8", "no-store")
                    if path in ("/admin", "/admin/"):
                        with open(os.path.join(SITE_DIR, "admin.html"), "rb") as f:
                            return self._send(200, f.read(), "text/html; charset=utf-8", "no-store")
                    if path == "/api/admin/gate":           # which screen the panel opens on: the number, or the user name
                        import pin_gate
                        return self._send(200, {"pin": pin_gate.is_set(app.store) and not pin_gate.passed(self.headers.get("Cookie"))}, cache="no-store")
                    if path.startswith("/api/admin/"):
                        u = admin.user_for(app, self.headers.get("Cookie"))
                        if not u:
                            return self._send(401, {"error": "سجّل الدخول"})
                        m = re.fullmatch(r"/api/admin/receipt/([A-Za-z0-9_][A-Za-z0-9_.]*)", path)
                        if m:
                            fp = admin.receipt_path(app, m.group(1))
                            if not fp:
                                return self._send(404, {"error": "not found"})
                            return self._file(fp, CTYPES[fp.rsplit(".", 1)[1]], "private, no-store")
                        q = {k: v[0] for k, v in urllib.parse.parse_qs(u_q).items()}
                        with app.lock:                  # one database connection: never two requests in it at once
                            out = admin.get(app, u, path, q)
                        return self._send(200, out)
                    if path == "/api/voice/status":     # may this visitor talk to the voice salesman now?
                        v = getattr(app, "voice", None)
                        if not v:
                            return self._send(200, {"on": False})
                        vq = {k: x[0] for k, x in urllib.parse.parse_qs(u_q).items()}
                        staff = bool(admin.user_for(app, self.headers.get("Cookie")))
                        return self._send(200, v.status(str(vq.get("v", ""))[:40], self._vip(), staff))
                    mt = re.fullmatch(r"/api/wa/take/(\d{6,16})/([0-9a-f]{16})", path)
                    if mt:                              # the team's «I took it» button: stops the alarm, opens the customer's chat
                        wa_ = getattr(app, "wa", None)
                        to = wa_.take(mt.group(1), mt.group(2)) if wa_ else None
                        if not to:
                            return self._send(403, {"error": "forbidden"})
                        return self._send(302, b"", "text/plain; charset=utf-8", "no-cache", {"Location": to})
                    if path == "/api/wa/webhook":     # Meta checks the WhatsApp webhook address once
                        wa = getattr(app, "wa", None)
                        ch = wa.verify_get(urllib.parse.parse_qs(u_q)) if wa else None
                        if ch is None:
                            return self._send(403, {"error": "forbidden"})
                        return self._send(200, ch.encode(), "text/plain; charset=utf-8", "no-cache")
                    if path == "/api/site":
                        with app.lock:
                            return self._send(200, server.site_payload())
                    if path == "/api/eval/trace":   # evaluation sessions only: what the model asked the backend, step by step
                        sess = (urllib.parse.parse_qs(u_q).get("session") or [""])[0]
                        if not sess.startswith("evaltest"):
                            return self._send(404, {"error": "not found"})
                        with app.lock:
                            return self._send(200, {"rows": app.store.q("SELECT turn, tool, args, result FROM ai_trace WHERE session=? ORDER BY id", (sess,))})
                    if path == "/api/avail":      # live stock: what the page may still offer right now
                        with app.lock:
                            bid = core.online_branch(app.store)
                            rows = app.store.q("SELECT code, status FROM pieces WHERE show_online=1 AND status IN ('available','reserved')"
                                               + (" AND branch_id=?" if bid else ""), (bid,) if bid else ())
                            v = app.store.one("SELECT COALESCE(MAX(updated_at),'') AS v, COUNT(*) AS n FROM pieces")
                            held = core.held_codes(app.store)
                            hv = app.store.one("SELECT COUNT(*) n, COALESCE(MAX(created_at),'') t FROM reservations WHERE status='active' OR (status='pending' AND hold=1)")
                            sold = [x["code"] for x in server.soldout(app.store, bid)]
                        return self._send(200, {"v": f"{v['v']}|{v['n']}|{hv['n']}|{hv['t']}", "sold": sold,
                                                "available": [r["code"] for r in rows if r["status"] == "available" and r["code"] not in held],
                                                "reserved": [r["code"] for r in rows if r["status"] == "reserved" or r["code"] in held]})
                    m = re.fullmatch(r"/api/piece/([A-Za-z0-9]{1,20})", path)
                    if m:
                        with app.lock:
                            return self._send(200, server.piece_payload(m.group(1)))
                    return self._send(404, {"error": "not found"})
                except GoldError as e:
                    return self._send(404, {"error": str(e)})
                except Exception:
                    import traceback; traceback.print_exc()     # never hide an error: it goes to the server log
                    return self._send(500, {"error": "server error"})

            def _cashier(self, app, what, data, ip, https):
                """One request of the sellers' page: signing in, looking, or one press."""
                import desk
                if server.limited(ip, "desk"):
                    return self._send(429, {"error": "ضغط كثير، انتظر شوي"})
                ck = self.headers.get("Cookie")
                sets = {}
                try:
                    if what == "login":
                        if server.limited(ip, "desk_in"):
                            return self._send(429, {"error": "محاولات كثيرة، انتظر 5 دقائق"})
                        out, sets = desk.login(app, data, ck, ip, self.headers.get("User-Agent"))
                    elif what == "poll":
                        out, sets = desk.poll(app, ck)
                    elif what == "logout":
                        with app.lock:
                            desk.logout(app.store, ck)
                        out = {}
                    else:
                        with app.lock:
                            me = desk.who(app.store, ck)
                        if what == "act":
                            out = desk.act(app, me["id"], str(data.get("m") or ""), data.get("d"), str(data.get("u") or ""))
                        elif what == "look":
                            with app.lock:
                                out = desk.look(app.store, me, str(data.get("m") or ""), data.get("d") if isinstance(data.get("d"), dict) else {})
                        elif what == "photo":
                            out = desk.photo(app, me, data)
                        elif what == "voice":
                            try:
                                raw = base64.b64decode(str(data.get("audio") or ""), validate=True)
                            except Exception:
                                raw = b""
                            if raw[:4] != b"RIFF" or not 2000 < len(raw) <= 1_000_000:
                                raise GoldError("التسجيل قصير. اضغط وقل الاسم")
                            out = desk.said(app, raw)
                        else:
                            return self._send(404, {"error": "not found"})
                except desk.Out as e:
                    return self._send(401, {"error": str(e)}, cache="no-store")
                self._cookies = ["%s=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d%s" % (k, v, 400 * 86400 if k == "gm_desk" else desk.SESSION, https) for k, v in sets.items()]
                return self._send(200, {"r": out}, cache="no-store")

            def do_POST(self):
                path = urllib.parse.urlparse(self.path).path
                ip = self._ip()
                limit = (MAX_SYNC if path == "/api/pos/sync" else
                         MAX_PIECE if path == "/api/pos/backup" else MAX_RELAY if path == "/api/pos/relay" else
                         MAX_UPLOAD if path in ("/api/request", "/api/admin/photo", "/api/cashier/photo") else
                         MAX_VOICE if path in ("/api/voice/turn", "/api/pos/voice_name", "/api/pos/ai", "/api/cashier/voice", "/api/pos/desk") else MAX_BODY)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                if n <= 0 or n > limit:
                    return self._send(413, {"error": "حجم الطلب غير مسموح"})
                origin = self.headers.get("Origin")
                host = self.headers.get("Host", "")
                if origin and urllib.parse.urlparse(origin).netloc != host:
                    return self._send(403, {"error": "forbidden"})
                mh = re.fullmatch(r"/api/wa/webhook(?:/([0-9a-f]{32}))?", path)
                if mh:                                # Meta: WhatsApp messages (signed with the app secret, raw body); the partner: its secret address
                    wa = getattr(server.app, "wa", None)
                    raw = self.rfile.read(n)
                    if not wa:
                        return self._send(404, {"error": "not found"})
                    try:
                        code = wa.webhook(raw, self.headers.get("X-Hub-Signature-256", ""), mh.group(1))
                    except Exception:
                        import traceback; traceback.print_exc()
                        code = 500
                    return self._send(code, {"ok": code == 200})
                if path == "/api/phone/webhook":      # OpenAI: a call reached the shop's project (signed, raw body)
                    ph = getattr(server.app, "phone", None)
                    raw = self.rfile.read(n)
                    if not ph:
                        return self._send(404, {"error": "not found"})
                    try:
                        code, out = ph.webhook(raw, {k.lower(): v for k, v in self.headers.items()})
                    except Exception:
                        import traceback; traceback.print_exc()
                        code, out = 500, {"error": "server error"}
                    return self._send(code, out)
                try:
                    data = json.loads(self.rfile.read(n).decode() or "{}")
                    if not isinstance(data, dict):
                        raise ValueError
                except ValueError:
                    return self._send(400, {"error": "bad json"})
                app = server.app
                if (path in ("/api/chat", "/api/terms", "/api/request", "/api/order_state") or path.startswith("/api/voice/")) and self._store_closed():
                    return self._send(404, {"error": "not found"})
                try:
                    h_ = self.headers.get("Host", "")
                    https = "; Secure" if (self.headers.get("X-Forwarded-Proto") == "https" or h_.split(":")[0].lower() in core.SITE_DOMAINS) else ""
                    if path == "/api/admin/pin":           # the 6-digit number before the password (pin_gate.py)
                        import pin_gate
                        tok = pin_gate.enter(app, ip, str(data.get("pin", ""))[:20])
                        self._cookie = f"gm_pin={tok}; HttpOnly; SameSite=Strict; Path=/; Max-Age={pin_gate.PASS_TTL}{https}"
                        return self._send(200, {"ok": True})
                    if path == "/api/admin/login":
                        import pin_gate
                        if pin_gate.is_set(app.store) and not pin_gate.passed(self.headers.get("Cookie")):
                            return self._send(403, {"error": "اكتب الرقم السري أول", "pin": True})      # no password is looked at, nothing is counted
                        if server.limited(ip, "login"):
                            return self._send(429, {"error": "محاولات كثيرة، انتظر 5 دقائق"})
                        def _lock_note(user, who):
                            bot = getattr(app, "bot", None)
                            if bot:
                                bot.notify(f"🛡️ حاولوا يخمّنوا كلمة سر «{user}» عدة مرات من {who}. القفل 15 دقيقة. إذا ما كنت أنت، لا تسوي شي: الحماية اشتغلت.")
                        app.store.on_lockout = _lock_note
                        tok, u = admin.login(app, str(data.get("username", "")), str(data.get("password", "")), ip)
                        self._cookie = f"gm_admin={tok}; HttpOnly; SameSite=Strict; Path=/; Max-Age={admin.TTL}{https}"
                        return self._send(200, {"name": u["name"], "role": u["role"]})
                    if path == "/api/admin/logout":
                        admin.logout(self.headers.get("Cookie"))
                        self._cookie = "gm_admin=; Max-Age=0; Path=/"
                        return self._send(200, {"ok": True})
                    if path.startswith("/api/admin/"):
                        u = admin.user_for(app, self.headers.get("Cookie"))
                        if not u:
                            return self._send(401, {"error": "سجّل الدخول"})
                        if path == "/api/admin/wa_check":     # reads Meta / the partner: outside the lock, not for sellers
                            if u["role"] not in core.BOSS or not getattr(app, "wa", None):
                                return self._send(403, {"error": "للمالك والمدير والمحاسب"})
                            rows = app.wa.check_link()
                            return self._send(200, {"ok": all(o for o, _ in rows), "rows": [{"ok": o, "text": t} for o, t in rows]})
                        with app.lock:
                            out = admin.post(app, u, path, data)
                        return self._send(200, out)
                    if path == "/api/ev":
                        if server.limited(ip, "ev"):
                            return self._send(204, b"")
                        if app.analytics:
                            app.analytics.ingest(data)
                        return self._send(204, b"")
                    if path.startswith("/api/pos/update/"):   # the shop program's own updates, in small pieces
                        if server.limited(ip, "upd"):
                            return self._send(429, {"error": "too many requests"})
                        import pos_release, pos_sync
                        data_dir = app.store.base_dir
                        try:
                            with app.lock:
                                try:
                                    branch = pos_sync._branch_for(app.store, data.get("key"))
                                except GoldError:          # not linked yet (a new install, the demo): it still gets the newest program
                                    branch = None
                                tgt = pos_release.target(app.store, data_dir, branch)
                            if path == "/api/pos/update/manifest":
                                if not tgt:
                                    return self._send(200, {"r": 0})
                                man = pos_release.manifest(data_dir, tgt)
                                what = {"list": pos_release.listing(data_dir, tgt)} if data.get("small") else {"files": man["files"]}
                                return self._send(200, {"r": tgt, **what, "chunk": pos_release.PIECE,
                                                        "installer": {k: v for k, v in pos_release.installer_info(data_dir).items() if k in ("tag", "size", "sha", "launcher")}})
                            if path == "/api/pos/update/piece":
                                r = int(data.get("r") or 0)
                                if r not in pos_release.releases(data_dir):
                                    return self._send(404, {"error": "الإصدار غير موجود"})
                                return self._send(200, pos_release.piece(data_dir, r, str(data.get("path", "")), data.get("off"), data.get("n")), "application/octet-stream")
                            if path == "/api/pos/update/installer":
                                return self._send(200, pos_release.installer_piece(data_dir, data.get("off"), data.get("n")), "application/octet-stream")
                            if path == "/api/pos/update/report":
                                if branch is None:
                                    return self._send(200, {"ok": True, "target": tgt})
                                with app.lock:
                                    old, row = pos_release.report(app.store, branch, data)
                                    names = {str(b["id"]): b["name"] for b in app.store.branches()}
                                bot = getattr(app, "bot", None)
                                nm = names.get(str(branch)) or row.get("name") or ("فرع %s" % branch)
                                if bot and row["status"] in ("updated", "rolled_back", "installer", "installed") and (old.get("r"), old.get("status")) != (row["r"], row["status"]):
                                    msg = {"updated": "📦 %s تحدّث للإصدار %s ✅", "rolled_back": "↩️ %s رجع تلقائياً للإصدار %s لأن الجديد ما اشتغل",
                                           "installer": "📦 %s ثبّت برنامج التثبيت الجديد (الإصدار %s)",
                                           "installed": "📦 %s اشتغل على البرنامج المثبّت ✅ والتحديث عن بُعد مفعّل (الإصدار الأساسي %s). أول تحديث ينزل خلال دقائق."}[row["status"]] % (nm, row["r"])
                                    bot.notify(msg + (("\n" + row["note"]) if row["note"] and row["status"] == "rolled_back" else ""))
                                return self._send(200, {"ok": True, "target": tgt})
                            return self._send(404, {"error": "not found"})
                        except GoldError as e:
                            return self._send(403, {"error": str(e)})
                        except (ValueError, OSError) as e:
                            return self._send(404, {"error": str(e)})
                    if path == "/api/pos/backup":        # the shop computer's own book, on its way to the owner's Telegram
                        if server.limited(ip, "upd"):
                            return self._send(429, {"error": "too many requests"})
                        import shop_backup
                        try:
                            return self._send(200, shop_backup.receive(app, data), cache="no-store")
                        except GoldError as e:
                            return self._send(400, {"error": str(e)})
                    if path in ("/api/pos/pair", "/api/pos/pair_status"):     # a new install asks to be linked; the owner taps in Telegram
                        if server.limited(ip, "api") or (path == "/api/pos/pair" and server.limited(ip, "pair")):
                            return self._send(429, {"error": "too many requests"})
                        import pos_sync, guard as _guard
                        try:
                            with app.lock:
                                if path.endswith("status"):
                                    return self._send(200, pos_sync.pair_status(app.store, data))
                                st, new = pos_sync.pair_request(app.store, data)
                                card = pos_sync.pair_card(app.store, data.get("pid"), pos_sync._pairs(app.store)[data.get("pid")]) if new else None
                        except GoldError as e:
                            return self._send(400, {"error": str(e)})
                        if card:
                            threading.Thread(target=lambda: _guard.owner_card(card[0], card[1], app), daemon=True).start()
                        return self._send(200, {"status": st})
                    if path in ("/api/pos/live_ask", "/api/pos/live_enter", "/api/pos/live_state"):     # the real mode: the owner's code, one computer
                        if server.limited(ip, "api") or (path != "/api/pos/live_state" and server.limited(ip, "live")):
                            return self._send(429, {"error": "محاولات كثيرة، جرّب بعد شوي"})
                        import live_lock
                        try:
                            if path.endswith("state"):
                                with app.lock:
                                    return self._send(200, live_lock.state(app.store, data), cache="no-store")
                            return self._send(200, (live_lock.ask if path.endswith("ask") else live_lock.enter)(app, data, ip), cache="no-store")
                        except GoldError as e:
                            return self._send(400, {"error": str(e)})
                    if path in ("/api/pos/orders", "/api/pos/order_receipt", "/api/pos/order_act"):      # website orders, reviewed in the shop program
                        import orders, pos_sync
                        try:
                            with app.lock:
                                pos_sync._branch_for(app.store, data.get("key"))
                        except GoldError as e:
                            return self._send(403, {"error": str(e)})
                        try:
                            if path.endswith("orders"):
                                orders.tick(app)
                                with app.lock:
                                    return self._send(200, {"orders": orders.waiting(app.store, bool(data.get("night")))}, cache="no-store")
                            if path.endswith("receipt"):
                                with app.lock:
                                    img = orders.receipt(app.store, str(data.get("number", ""))[:30])
                                return self._send(200, {"img": ("data:image/%s;base64," % ("png" if img[:4] == b"\x89PNG" else "jpeg") + base64.b64encode(img).decode()) if img else ""}, cache="no-store")
                            who, what = str(data.get("who", ""))[:60], str(data.get("act", ""))
                            if what in ("close", "remind"):
                                return self._send(200, {"left": orders.close_night(app, who, what == "close")})
                            return self._send(200, {"msg": orders.act(app, str(data.get("number", ""))[:30], what, who)})
                        except GoldError as e:
                            return self._send(400, {"error": str(e)})
                    if path in ("/api/pos/pw_code", "/api/pos/pw_check"):     # «نسيت كلمة السر» in a branch
                        if server.limited(ip, "api"):
                            return self._send(429, {"error": "too many requests"})
                        import pos_sync
                        try:
                            with app.lock:
                                res = (pos_sync.pw_code if path.endswith("code") else pos_sync.pw_check)(app.store, data)
                        except GoldError as e:
                            return self._send(400, {"error": str(e)})
                        return self._send(200, res)
                    if path == "/api/pos/ai":           # «مساعد المحل» in the shop program: the model call only (key stays here)
                        if server.limited(ip, "api"):
                            return self._send(429, {"error": "too many requests"})
                        import pos_ai
                        code, body = pos_ai.handle(app, data)
                        return self._send(code, body, cache="no-store")
                    if path == "/api/pos/voice_live":   # a short-lived pass for live dictation at the cashier (key stays here)
                        if server.limited(ip, "api"):
                            return self._send(429, {"error": "too many requests"})
                        import pos_sync
                        try:
                            with app.lock:
                                pos_sync._branch_for(app.store, data.get("key"))
                        except GoldError as e:
                            return self._send(403, {"error": str(e)})
                        v = getattr(app, "voice", None)
                        if not v:
                            return self._send(503, {"error": "الصوت غير متاح في السيرفر"})
                        p, why = v.live_pass()
                        if why:
                            return self._send(502, {"error": why})
                        return self._send(200, p, cache="no-store")
                    if path == "/api/pos/voice_name":   # the cashier says the customer's name; the shop's OpenAI key writes it
                        if server.limited(ip, "api"):
                            return self._send(429, {"error": "too many requests"})
                        import pos_sync
                        try:
                            with app.lock:
                                pos_sync._branch_for(app.store, data.get("key"))
                        except GoldError as e:
                            return self._send(403, {"error": str(e)})
                        v = getattr(app, "voice", None)
                        if not v:
                            return self._send(503, {"error": "الصوت غير متاح في السيرفر"})
                        try:
                            raw = base64.b64decode(str(data.get("audio") or ""), validate=True)
                        except Exception:
                            return self._send(400, {"error": "bad audio"})
                        if not 2000 < len(raw) <= 1_000_000:
                            return self._send(400, {"error": "التسجيل قصير جداً — اضغط وقل الاسم"})
                        text, why = v.name_from_voice(raw, str(data.get("kind") or "name"))
                        if why:
                            return self._send(502, {"error": why})
                        return self._send(200, {"text": text})
                    if path == "/api/pos/relay":      # the shop's two laptops, when their Wi-Fi doesn't join them
                        if server.limited(ip, "relay"):
                            return self._send(429, {"error": "too many requests"})
                        import till_relay
                        try:
                            return self._send(200, till_relay.handle(app, data), cache="no-store")
                        except GoldError as e:
                            return self._send(403, {"error": str(e)})
                    if path == "/api/pos/sync":       # branch POS: queued offline sales in, live stock and price out
                        if server.limited(ip, "api"):
                            return self._send(429, {"error": "too many requests"})
                        import pos_sync
                        with app.lock:
                            res = pos_sync.sync(app.store, data)
                            due = app.store.setting("owner_report_due")
                            wa_pending = app.store.setting("wa_invoice_pending", []) or []     # read under the lock: the site may be using the database
                        if wa_pending and getattr(app, "wa", None):   # invoices to customers on WhatsApp
                            threading.Thread(target=app.wa.flush_invoices, daemon=True).start()
                        if due:                                # a stocktake just came in: the day's report now, not at the next guard round
                            import guard as _guard
                            threading.Thread(target=lambda: _guard.owner_report(app), daemon=True).start()
                        if app.analytics and res.get("stock"):     # who looked at each piece / saved it, shown next to it in the shop program
                            try:
                                res["interest"] = app.analytics.piece_interest([x["code"] for x in res["stock"]])
                            except Exception as e:
                                print("interest:", e, flush=True)
                        if data.get("z"):
                            import gzip
                            return self._send(200, gzip.compress(json.dumps(res, ensure_ascii=False).encode(), 5), "application/octet-stream")
                        return self._send(200, res)
                    if path == "/api/pos/desk":       # «الأدراج» in the shop program: devices, approvals, moves (desk.py)
                        if server.limited(ip, "desk"):
                            return self._send(429, {"error": "too many requests"})
                        import desk
                        return self._send(200, desk.pos(app, data), cache="no-store")
                    if path.startswith("/api/cashier/"):
                        return self._cashier(app, path[13:], data, ip, https)
                    if path.startswith("/api/voice/"):   # the voice salesman: open / delegate / beat / close
                        v = getattr(app, "voice", None)
                        if not v:
                            return self._send(404, {"error": "not found"})
                        if server.limited(self._vip(), "voice"):
                            return self._send(429, {"ok": False, "why": "rate"})
                        call = str(data.get("call", ""))[:20]
                        if path == "/api/voice/open":
                            staff = bool(admin.user_for(app, self.headers.get("Cookie")))
                            return self._send(200, v.open(str(data.get("visitor", ""))[:40], str(data.get("session", "")),
                                                          str(data.get("sdp", "")), self._vip(), staff, bool(data.get("resume")),
                                                          str(data.get("voice", ""))[:20] or None))
                        if path == "/api/voice/turn":      # «رد ورد» voices: one recorded sentence in, the answer and its audio out
                            if server.limited(self._vip(), "turn"):
                                return self._send(429, {"ok": False, "why": "rate"})
                            staff = bool(admin.user_for(app, self.headers.get("Cookie")))
                            picks = data.get("picks") if isinstance(data.get("picks"), list) else None
                            ms = data.get("ms")
                            return self._send(200, v.turn(str(data.get("visitor", ""))[:40], str(data.get("session", "")),
                                                          str(data.get("audio", "")), str(data.get("mime", ""))[:60],
                                                          ms if isinstance(ms, (int, float)) else 0, self._vip(), staff, picks,
                                                          bool(data.get("hello")), str(data.get("voice", ""))[:20] or None))
                        if path == "/api/voice/delegate":
                            picks = data.get("picks") if isinstance(data.get("picks"), list) else None
                            return self._send(200, v.delegate(call, str(data.get("text", "")), picks))
                        if path == "/api/voice/beat":
                            sbm = data.get("standby_ms")
                            return self._send(200, v.beat(call, sbm if isinstance(sbm, (int, float)) else None))
                        if path == "/api/voice/close":
                            usage = data.get("usage") if isinstance(data.get("usage"), (dict, list)) else None
                            sbm = data.get("standby_ms")
                            return self._send(200, v.close(call, usage, str(data.get("reason", "end"))[:20],
                                                           sbm if isinstance(sbm, (int, float)) else None))
                        return self._send(404, {"error": "not found"})
                    if path == "/api/chat":
                        if server.limited(ip, "chat"):
                            return self._send(429, {"error": "رسائل كثيرة، انتظر دقيقة"})
                        picks = data.get("picks") if isinstance(data.get("picks"), list) else None   # his shortlist, from his browser
                        return self._send(200, app.agent.chat(str(data.get("session", "")), str(data.get("message", "")), str(data.get("visitor", "") or ""), picks))
                    if path == "/api/terms":
                        if server.limited(ip, "terms"):
                            return self._send(429, {"error": "محاولات كثيرة"})
                        codes = _codes(data)
                        code, kind = ",".join(codes), str(data.get("kind", ""))
                        if not codes or kind not in ("deposit", "full") or not data.get("accepted"):
                            return self._send(400, {"error": "لازم توافق على الشروط"})
                        import orders
                        with app.lock:
                            if orders.blocked(app.store, orders.dev_ids(data, self.headers.get("Cookie")), ip):      # told before he pays anything
                                raise GoldError(orders.NOT_HERE)
                            held = core.held_codes(app.store)
                            pct = float(app.store.setting("reservation")["deposit_pct"])
                            price = amount = 0
                            for c in codes:
                                p = app.store.piece(c)
                                if p["status"] != "available" or not core.online_ok(app.store, p) or c in held:
                                    raise GoldError(f"القطعة {c} غير متاحة حالياً" if len(codes) > 1 else "القطعة غير متاحة حالياً")
                                pr = app.store.piece_price(p)["total"]
                                price += pr
                                amount += pr if kind == "full" else round(pr * pct / 100)
                            accounts = app.store.setting("payments", []) or []
                            busy = bool(app.store.one("SELECT 1 FROM reservations r JOIN pieces p ON p.id=r.piece_id WHERE r.status='pending' AND p.code IN (%s)" % ",".join("?" * len(codes)), codes))
                        return self._send(200, {"token": server.terms_token(code, kind, amount), "accounts": accounts,
                                                "amount": amount, "price": price, "busy": busy})
                    if path == "/api/order_state":         # the customer's own orders, known by his browser's number
                        import orders
                        with app.lock:
                            return self._send(200, {"orders": orders.mine(app.store, orders.dev_ids(data, self.headers.get("Cookie")))}, cache="no-store")
                    if path == "/api/request":
                        if server.limited(ip, "request"):
                            return self._send(429, {"error": "طلبات كثيرة، حاول بعد قليل"})
                        codes = _codes(data)
                        code, kind = ",".join(codes), str(data.get("kind", ""))
                        if not codes or not server.check_token(str(data.get("token", "")), code, kind):
                            return self._send(400, {"error": "اعرض الشروط ووافق عليها أولاً"})
                        raw = str(data.get("receipt", ""))
                        mm = re.match(r"data:image/(jpeg|jpg|png|webp);base64,(.+)$", raw, re.S)
                        if not mm:
                            return self._send(400, {"error": "أرفق صورة الإيصال (JPG أو PNG)"})
                        blob = base64.b64decode(mm.group(2), validate=False)
                        if len(blob) > 3_300_000 or not (blob[:3] == b"\xff\xd8\xff" or blob[:8] == b"\x89PNG\r\n\x1a\n"
                                                          or blob[8:12] == b"WEBP"):
                            return self._send(400, {"error": "الصورة غير صالحة أو كبيرة"})
                        import orders
                        r = orders.submit(app, codes, kind, data, blob, ip, self.headers.get("Cookie"), server.token_amount(str(data.get("token", ""))))
                        return self._send(200, r)
                    return self._send(404, {"error": "not found"})
                except GoldError as e:
                    return self._send(400, {"error": str(e)})
                except Exception:
                    import traceback; traceback.print_exc()     # never hide an error: it goes to the server log
                    return self._send(500, {"error": "server error"})

        return H
