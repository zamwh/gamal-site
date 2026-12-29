"""The store is hidden from customers until its launch (29 Dec 2026): a scanned label opens that piece alone, with a greeting and words that change every time; everything else
is the contact page. The computer itself (guard, updater) and the signed-in owner still see the site; the owner launches it from Telegram."""
import http.cookiejar, json, os, random, re, sys, tempfile, threading, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, control, piece_page as PP, server, tg_channel, web
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:600])
app = server.App("demo", tempfile.mkdtemp()); s = app.store
own = s.one("SELECT * FROM users WHERE role='owner'")["id"]
bid = s.one("SELECT branch_id b FROM pieces WHERE code='D000001'")["b"]
add = lambda t, n, w, **k: s.add_piece(own, t, 21, w, "gram", 3000, bid, "new", None, "", k.get("on", True), n, [], "", "", k.get("d", ""))["code"]
ring, bar, hid, evil = add("خاتم", "", 4.35), add("سبيكة", "سبيكة", 10), add("خاتم", "سري", 5, on=False), add("عقد", "<script>x</script>", 70, d="وصف <b>المحل</b>")
import socket
q = socket.socket(); q.bind(("127.0.0.1", 0)); port = q.getsockname()[1]; q.close()
srv = web.Server(app, port, "127.0.0.1"); srv.start() if hasattr(srv, "start") else None
class NoR(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None
def get(path, host="almshrqigold.com", data=None, cookie="", cf="5.5.5.5"):
    hd = {"Host": host, "Cookie": cookie}
    if cf: hd["Cf-Connecting-Ip"] = cf
    if data is not None: hd["Content-Type"] = "application/json"
    try: r = urllib.request.build_opener(NoR).open(urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(data).encode() if data is not None else None, hd), timeout=20)
    except urllib.error.HTTPError as e: r = e
    return r.status if hasattr(r, "status") else r.code, r.read().decode("utf-8", "ignore"), r.headers
c, t, h = get("/p/" + ring)
body = t[t.index("<main>"):t.index("</main>")]
check("1 the scanned piece: weight, today's price, karat, its number", c == 200 and "4.35" in body and "على سعر اليوم" in body and "عيار 21" in body and ring in body and "{:,.0f}".format(s.piece_price(s.piece(ring))["total"]) in body, body)
check("2 no way anywhere but «تواصل معنا»: no menu, no other piece, no word of a store", re.findall(r'href="([^"]+)"', body) == ["/c"] and not re.search(r"تسوّق|المتجر|اشتر|احجز|السلة|اختياراتي|تصفح|الموقع", body) and "site.js" not in t, body)
check("3 the making charge is never named; not kept by the browser nor by search engines", "مصنعي" not in t and h["Cache-Control"] == "no-store" and "noindex" in h["X-Robots-Tag"])
c2, t2, _ = get("/P/" + ring); check("4 the label's capital link leads there", c2 == 302)
c, t, _ = get("/p/D000001"); check("5 a piece with a photo shows its photo, weight and price", 'class="pics' in t and "/media/" in t and "148.60" in t and "{:,.0f}".format(s.piece_price(s.piece("D000001"))["total"]) in t)
seen = [get("/p/" + ring, cf="6.6.%d.%d" % (i // 200, i % 200))[1] for i in range(60)]
pick = lambda t, tag: re.search(tag, t, re.S).group(1)
check("6 the words change: 60 scans, many compliments, nearly every description different", len({pick(x, r"<h1>(.*?)</h1>") for x in seen}) >= 15 and len({pick(x, r'class="words">(.*?)</p>') for x in seen}) >= 55)
c, t, _ = get("/p/" + evil); b = t[t.index("<main>"):t.index("</main>")]
check("7 a name or description typed with signs stays text", "<script>x" not in b and "&lt;script&gt;" in b and "&lt;b&gt;المحل" in b)
for n, path in enumerate(("/api/site", "/api/avail", "/api/piece/" + ring, "/scene", "/api/voice/status")):
    c, t, _ = get(path); check("8%s closed: %s" % ("abcde"[n], path.replace(ring, "…")), c == 404 and ring not in t, (c, t[:100]))
c, _, h = get("/"); check("9 the site's address opens the contact page", c == 302 and h["Location"] == "/c")
c, t, _ = get("/c"); check("10 the contact page stays, without the website button", c == 200 and '"site"' not in t and "whatsapp" in t)
for n, path in enumerate(("/api/chat", "/api/terms", "/api/request", "/api/order_state", "/api/voice/open")):
    c, t, _ = get(path, data={"message": "x", "session": "abcdefgh1"}); check("11%s closed: %s" % ("abcde"[n], path), c == 404, (c, t[:100]))
check("12 search engines are told to stay out", "Disallow: /\n" in get("/robots.txt")[1])
check("13 the computer itself still sees the site: the guard and the updater's trial depend on it", get("/api/site", host="127.0.0.1", cf="")[0] == 200 and get("/", host="127.0.0.1", cf="")[0] == 200)
check("14 …and nobody from outside can pretend to be it", get("/api/site", host="127.0.0.1")[0] == 404)
import admin
with app.lock:
    s.db.execute("UPDATE users SET salt='ab', pw_hash=? WHERE id=?", (core._hash_pw("Test-12345", "ab"), own)); s.db.commit()
ck = "gm_admin=" + admin.login(app, s.one("SELECT username u FROM users WHERE id=?", (own,))["u"], "Test-12345", "1.1.1.1")[0]
check("15 the signed-in owner sees the whole site, and a label opens for him as for a customer", get("/api/site", cookie=ck)[0] == 200 and get("/", cookie=ck)[0] == 200 and "class=\"w0\"" in get("/p/" + ring, cookie=ck)[1])
c, t, _ = get("/p/" + hid); check("16 a piece kept off the site shows nothing about it", c == 404 and "سري" not in t and "نورت جمال المشرقي" in t)
c, t, _ = get("/p/NOPE1"); check("17 an unknown number: a greeting, no error page", c == 404 and "امسح الرمز" in t)
s.db.execute("UPDATE pieces SET status='sold' WHERE code='D000002'"); s.db.commit()
c, t, _ = get("/p/D000002"); check("18 a sold piece: said kindly, neither price nor weight", c == 200 and "من نصيب صاحبها" in t and "96.40" not in t and "ريال" not in t)
s.db.execute("UPDATE prices SET created_at='2026-12-20 09:00:00'"); s.db.commit()
c, t, _ = get("/p/" + ring); check("19 yesterday's price is never called today's: its day is written", "سعر اليوم" not in t and "20 ديسمبر" in t)
s.db.execute("DELETE FROM prices"); s.db.commit()
c, t, _ = get("/p/" + ring); check("20 no price at all: the team gives it", c == 200 and "فريق المبيعات" in t and "4.35" in t)
s.set_prices(own, 52000, 50000); s.db.commit()
class P(dict): pass
r = random.Random(3); ws = [PP.describe(P(type="خاتم", title="", weight=w, karat=21), n, r) for w in (3, 20, 90) for n in (0, 1) for _ in range(1500)]
allw = " ".join(PP.MORNING + PP.EVENING + PP.ANYTIME + PP.PRAISE + PP.SOFT + PP.D1 + PP.D2 + PP.D3 + PP.FRESH + PP.LIGHT + PP.HEAVY + PP.SAVE1 + PP.SAVE2 + PP.SAVE3)
check("21 thousands of descriptions; «وصلت حديثاً» only for a new piece", len(set(ws)) > 8000 and not any(any(f in w for f in PP.FRESH) for w in [PP.describe(P(type="خاتم", title="", weight=20, karat=21), 0, r) for _ in range(3000)]))
check("22 the shop's banned words are nowhere", not re.search(r"للبس|تلبس|فرع|\bصالة|مغترب|زوجت|أمك|أختك|بنتك|إيه|كده|بدك|مصنعي|تقسيط|خصم|بيرتفع|بيزيد", allw), allw)
check("23 bars and pounds get their own words", all(any(w.startswith(x) for x in PP.SAVE1) for w in [PP.describe(P(type="سبيكة", title="", weight=10, karat=24), 1, r) for _ in range(50)]))
t, k = control.features_view(app); check("24 Telegram: the switch is in «🧩 الميزات» and says hidden", "c:so" in json.dumps(k) and "مخفي" in json.dumps(k, ensure_ascii=False))
kb = json.dumps(tg_channel.buttons(s, s.piece("D000001"), "https://almshrqigold.com"), ensure_ascii=False)
check("25 the channel's button does not speak of buying while it is closed", "اشترِها" not in kb and "/p/D000001" in kb, kb)
control.site_view(app, True)
check("26 launched: the whole site opens for everyone, the label opens the piece in it", get("/")[0] == 200 and get("/api/site")[0] == 200 and "site.js" in get("/p/D000001")[1] and '"site"' in get("/c")[1])
control.site_view(app, False); check("27 hidden again", get("/")[0] == 302)
codes = [get("/p/" + ring, cf="9.9.9.9")[0] for _ in range(45)]; check("28 nobody can walk through the numbers quickly", 429 in codes and codes[0] == 200)
print("%d/%d passed" % (sum(res), len(res))); os._exit(0 if all(res) else 1)
