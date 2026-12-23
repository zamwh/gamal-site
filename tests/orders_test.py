"""Dec 2026: website orders (orders.py). Receipts are read by the AI (played here: the picture says what it «reads»), the rules decide:
wrong amount / account / date / reused → refused; unclear → «مشتبه», nothing held; by day nothing is held until the money is confirmed;
by night a good order holds until the morning review; first confirmed wins; blocking by phone, device, and the address for a day."""
import datetime as dt, http.client as HC, base64, json, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import core, guard, orders, pos_sync, sync_client, app as APP, web as W
k = kit(); s = k.store; web = k.server; web.start(); PORT = web.httpd.server_address[1]; guard._APP = k.app; time.sleep(.3)
W.LIMITS.update(request=(9999, 1), terms=(9999, 1), api=(99999, 1)); orders.TRIES_DAY = 9999; orders.READS_DAY = orders.READS_MONTH = 99999
photos = []; k.bot.send_photo = lambda t, c, p, cap, b=None: photos.append((str(c), os.path.exists(p)))
s.set_setting("telegram", dict(s.setting("telegram"), staff={"111": "المالك", "222": "المحاسب"}))
s.set_setting("payments", [{"name": "بنك الكريمي", "holder": "جمال أحمد المشرقي", "account": "3012 345 678"}, {"name": "جيب", "holder": "جمال أحمد المشرقي", "account": "770123456"}]); s.db.commit()
CLOCK = [None]; real = time.time                                   # the shop's clock (Aden), moved by the test
def at(h, m=0, day=0):
    d = (dt.datetime.utcfromtimestamp(real()) + dt.timedelta(hours=3)).replace(hour=h, minute=m, second=0, microsecond=0) + dt.timedelta(days=day)
    CLOCK[0] = (d - dt.timedelta(hours=3) - dt.datetime(1970, 1, 1)).total_seconds() - real()
class T:
    def __getattr__(self, n): return getattr(time, n)
    def time(self): return real() + (CLOCK[0] or 0)
orders.time = T()
PNG = b"\x89PNG\r\n\x1a\n"; NOAI = [False]; PAST = []
def read(app, blob, past): PAST.append(past); return None if NOAI[0] else json.loads(blob[8:].decode())
orders.read = read
n_ = [1000]
def rec(amt, **kw):
    n_[0] += 1; a = orders.aden()
    return dict({"is_receipt": True, "clear": True, "amount": amt, "currency": "YER", "date": a.date().isoformat(), "time": a.strftime("%H:%M"), "sender": "محول %d عميل%d" % (n_[0], n_[0]),
                 "reference": "TRX%d99" % n_[0], "to_account": "3012345678", "to_name": "جمال احمد المشرقي", "company": "الكريمي", "layout": "أخضر", "edited": "no", "edited_why": "", "repeat": "no", "repeat_why": ""}, **kw)
def http(path, body, ip="10.0.0.1", cookie=""):
    c = HC.HTTPConnection("127.0.0.1", PORT, timeout=20); c.request("POST", path, json.dumps(body), {"Content-Type": "application/json", "Cf-Connecting-Ip": ip, "Cookie": cookie}); r = c.getresponse(); return r.status, json.loads(r.read())
def dev(n): return ("%x" % n) * 32
def order(codes, change=None, d=1, ip="10.0.0.1", phone="777100200", name="سالم", kind="deposit", raw=None, cookie="", payer="سالم علي ناصر"):
    st, t = http("/api/terms", {"codes": codes, "kind": kind, "accepted": True, "dev": dev(d) if d else ""}, ip, cookie)
    if st != 200: return st, t
    blob = raw or PNG + json.dumps(rec(t["amount"], **{k_: (v(t["amount"]) if callable(v) else v) for k_, v in (change or {}).items()})).encode()
    st, x = http("/api/request", {"codes": codes, "kind": kind, "token": t["token"], "name": name, "phone": phone, "payer": payer, "receipt": "data:image/png;base64," + base64.b64encode(blob).decode(), "dev": dev(d) if d else ""}, ip, cookie)
    order.blob = blob; order.busy = t.get("busy"); time.sleep(.05); return st, x
held = lambda: core.held_codes(s)
rows = lambda n: s.q("SELECT * FROM reservations WHERE grp=? OR number=? ORDER BY number", (n, n))
def cards(w): time.sleep(.2); return [x for m, x in k.sent if m == "sendMessage" and w in x["text"]]
for _i in range(14): s.add_piece(k.owner, "خاتم", 21, 3 + _i / 10, "gram", 3000, core.online_branch(s) or s.branches()[0]["id"], "new", None, "", True, "خاتم %d" % _i, [])
C = [p["code"] for p in s.list_pieces() if p["status"] == "available" and core.online_ok(s, p)]
at(12); piece = iter(C)

# ---- refused at once: nothing held, nothing stored
a = next(piece)
for n, (what, ch, word) in enumerate((("a smaller amount", {"amount": lambda m: m - 5000}, "ما يطابق"), ("another account", {"to_account": "9998887776", "to_name": "محمد صالح"}, "حساب ثاني"),
        ("another account, half hidden", {"to_account": "****7776", "to_name": "محمد صالح"}, "حساب ثاني"),
        ("a receipt of three days ago", {"date": (orders.aden() - dt.timedelta(days=3)).date().isoformat()}, "قديم"), ("yesterday noon", {"date": (orders.aden() - dt.timedelta(days=1)).date().isoformat(), "time": "12:00"}, "قديم"),
        ("not a receipt", {"is_receipt": False}, "مو إيصال"), ("clearly edited", {"edited": "clear"}, "الصورة الأصلية")), 1):
    st, x = order([a], ch); check("%d %s: refused, politely" % (n, what), st == 400 and word in x["error"], x)
check("8 nothing was kept or held", not s.q("SELECT 1 FROM reservations") and not held())
st, x = order([a]); check("9 a right receipt passes", st == 200 and x["number"], x); one = x["number"]; blob1 = order.blob; ref1 = json.loads(blob1[8:])["reference"]
b = next(piece)
st, x = order([b], raw=blob1); check("10 the same picture again: refused", st == 400 and "انستخدم" in x["error"], x)
st, x = order([b], {"reference": "  " + ref1.lower()[:3] + "-" + ref1[3:]}); check("11 the same reference number in another picture: refused", st == 400 and "انستخدم" in x["error"], x)

# ---- unclear: to the shop, marked, never refused
for n, (what, ch, word) in enumerate((("hidden account and other name", {"to_account": None, "to_name": None}, "المستلم"), ("no reference", {"reference": None}, "رقم العملية"), ("blurred", {"clear": False}, "واضحة"),
        ("riyals of another country", {"currency": "SAR"}, "SAR"), ("more than asked", {"amount": lambda m: m + 90000}, "أكثر"), ("maybe edited", {"edited": "maybe", "edited_why": "الخط مختلف"}, "معدلة")), 12):
    st, x = order([b], ch); v = orders._view(s, rows(x.get("number", "?"))) if st == 200 else {}
    check("%d %s: goes on as «مشتبه», nothing held" % (n, what), st == 200 and v["verdict"] == "suspect" and any(word in t and w for t, w in v["lines"]) and b not in held(), (x, v.get("lines")))
st, x = order([b], {"to_account": "****678"}); check("18 a half hidden account that ends like the shop's is the shop's", orders._view(s, rows(x["number"]))["verdict"] == "ok", x)
NOAI[0] = True; at(23); st, x = order([b], {"layout": "noai"}); check("19 the AI is off: the order still arrives, marked, and holds nothing even by night", st == 200 and x["held"] is False and orders._view(s, rows(x["number"]))["verdict"] == "suspect", x); NOAI[0] = False; at(12)
s.set_setting("payments", []); st, x = order([b]); check("20 no shop accounts written: marked, not refused", st == 200 and orders._view(s, rows(x["number"]))["verdict"] == "suspect"); s.set_setting("payments", [{"name": "بنك الكريمي", "holder": "جمال أحمد المشرقي", "account": "3012 345 678"}])
st, t = http("/api/terms", {"codes": [b], "kind": "deposit", "accepted": True, "dev": dev(1)}); pr = s.current_prices(); s.set_prices(k.owner, pr["k21_sell"] + 3000, pr["k21_buy"])
blob = PNG + json.dumps(rec(t["amount"])).encode(); st, x = http("/api/request", {"codes": [b], "kind": "deposit", "token": t["token"], "name": "س", "phone": "777100200", "payer": "س", "receipt": "data:image/png;base64," + base64.b64encode(blob).decode(), "dev": dev(1)})
check("21 the gold price moved while he paid: the amount he was shown is right", st == 200, x)

# ---- by day
check("22 by day the piece stays on sale, on the site and at the counter", a not in held() and a not in core.hold_info(s) and s.piece(a)["status"] == "available")
cd = cards(one); check("23 the owner and the accountant get the receipt and a card with the three buttons", {str(x["chat_id"]) for x in cd} == {"111", "222"} and all(w in json.dumps(cd[0]["reply_markup"]) for w in ("w:ok:", "w:ig:", "w:bl:")) and photos and all(p[1] for p in photos), cd[:1])
st, x = order([a], d=2, ip="10.0.0.2", phone="777300400", name="خالد", payer="خالد سعيد"); two = x["number"]; check("24 a second order on the same piece is taken, and he was warned before paying", st == 200 and order.busy is True, x)
def tap(uid, data):
    k._n = getattr(k, "_n", 0) + 1; n = len(k.sent); k.bot.handle("T", {"update_id": 8000 + k._n, "callback_query": {"id": "q", "from": {"id": uid}, "data": data, "message": {"chat": {"id": uid}, "message_id": 9}}}); time.sleep(.15); return " ".join(x.get("text", "") for m, x in k.sent[n:])
t = tap(222, "w:ok:" + two); check("25 «تأكيد» asks once more", "فعلاً" in t and a not in held())
t = tap(222, "w:oky:" + two); check("26 confirmed: only now it is held, for a day", a in held() and s.piece(a)["status"] == "reserved" and rows(two)[0]["status"] == "active" and rows(two)[0]["expires_at"], t)
r = cards("انحجزت"); check("27 the first confirmed wins: the other order is cancelled, and staff get his refund message ready", rows(one)[0]["status"] == "cancelled" and r and one in r[0]["text"] and "wa.me/967777100200" in json.dumps(r[0]["reply_markup"]), (rows(one)[0]["status"], r[:1]))
check("28 answering it again changes nothing", "من قبل" in tap(111, "w:oky:" + one) and rows(one)[0]["status"] == "cancelled")
st, x = http("/api/order_state", {"dev": dev(1)}); st2, y = http("/api/order_state", {"dev": dev(2)}); st3, z = http("/api/order_state", {"dev": dev(9)})
check("29 each customer sees his own order on the site, nobody else's", {"number": one, "state": "refund"} in x["orders"] and y["orders"] == [{"number": two, "state": "ok"}] and z["orders"] == [], (x, y, z))
c = next(piece); st, x = order([c]); sale = s.create_sale(k.owner, [{"code": c}], "زبون", "777555666", pay_method="cash"); check("30 sold at the counter before confirmation: sold, the order cancelled, refund message", s.piece(c)["status"] == "sold" and rows(x["number"])[0]["status"] == "cancelled" and any(x["number"] in y["text"] and "انباعت" in y["text"] for y in cards("انباعت")))
d1, d2 = next(piece), next(piece); st, g = order([d1, d2]); s.create_sale(k.owner, [{"code": d1}], "زبون", "777555666", pay_method="cash"); tap(111, "w:oky:" + g["number"])
check("31 an order of two: the sold one is refunded, the other is confirmed", [r["status"] for r in rows(g["number"])] == ["cancelled", "active"] and d2 in held())

# ---- by night
at(23); N = [next(piece) for _ in range(5)]; st, n1 = order([N[0]], d=3, ip="10.0.0.3", phone="777000001", name="ليل واحد")
check("32 by night a good order holds until the morning", n1.get("held") is True and N[0] in held() and core.hold_info(s)[N[0]]["status"] == "pending", n1)
st, x = http("/api/terms", {"codes": [N[0]], "kind": "deposit", "accepted": True, "dev": dev(4)}); check("33 nobody else can order it", st == 400, x)
st, n2 = order([N[1]], {"reference": None}, d=4, ip="10.0.0.4", phone="777000002", name="ليل اثنين"); check("34 a suspect one holds nothing, by night too", n2["held"] is False and N[1] not in held())
st, n3 = order([N[2]], d=5, ip="10.0.0.5", phone="777000003", name="ليل ثلاثة", payer="حرامي بن حرامي", change={"sender": "سالم علي ناصر"}); st, n4 = order([N[3]], d=6, ip="10.0.0.6", phone="777000004", name="ليل أربعة")
at(8, 59, 1); check("35 still held before opening", N[0] in held()); orders.tick(k.app); check("36 the hours: nine to ten at night, Aden time", not orders.is_open(s) and (at(9, 0, 1), orders.is_open(s))[1] and (at(21, 59, 1), orders.is_open(s))[1] and (at(22, 0, 1), not orders.is_open(s))[1]); at(9, 10, 1)
bid = s.branches()[0]["id"]; key = pos_sync.keys(s, None)[0]["key"]
def pos(path, **b): return http("/api/pos/" + path, dict(b, key=key))
st, x = pos("orders", night=True); got = {o["number"]: o for o in x["orders"]}
check("37 the shift opens: every night order is listed with the reading", {n1["number"], n2["number"], n3["number"], n4["number"]} <= set(got) and got[n1["number"]]["held"] and any("المبلغ مطابق" in l[0] for l in got[n1["number"]]["lines"]) and one not in got and two not in got, list(got))
check("38 and its receipt picture", pos("order_receipt", number=n1["number"])[1]["img"].startswith("data:image/png")); check("39 not without the shop's key", http("/api/pos/orders", {"key": "x"})[0] == 403 and http("/api/pos/order_receipt", {"key": "", "number": n1["number"]})[0] == 403)
pos("order_act", number=n1["number"], act="ok", who="جمال"); check("40 «تأكيد»: the hold stays", N[0] in held() and rows(n1["number"])[0]["status"] == "active")
pos("order_act", number=n2["number"], act="ig", who="جمال"); check("41 «تجاهل»: free at once", rows(n2["number"])[0]["status"] == "cancelled")
pos("order_act", number=n3["number"], act="bl", who="جمال"); check("42 «حظر»: free, and blocked", N[2] not in held() and orders.blocked(s, [dev(5)]) and orders.blocked(s, phone="+967 777 000 003") and orders.blocked(s, ip="10.0.0.5"))
check("43 the one left is still held until the screen is closed", N[3] in held()); pos("order_act", act="remind"); check("44 a seller closing it only reminds the owner", N[3] in held() and any(str(x["chat_id"]) == "111" for x in cards("تنتظر مراجعتك")))
st, x = pos("order_act", act="close", who="جمال"); check("45 closed by who may decide: not reviewed → free at once, the owner told", x["left"] >= 1 and N[3] not in held() and any(n4["number"] in x["text"] for x in cards("ما انراجعت")), x)
check("46 not shown again next time", not pos("orders", night=True)[1]["orders"]); check("47 the money did arrive after all: it can still be confirmed", "error" not in pos("order_act", number=n4["number"], act="ok")[1] and N[3] in held())
check("47b two common words alike don't make a customer suspect", orders.judge(rec(100, sender="حرامي بن سالم"), {100.0}, s.setting("payments"), set(), [{"kind": "block", "order": "R1", "payer": "حرامي بن ناصر"}], orders.time.time())[0] == "ok")
at(23, 30, 1); st, x = order([N[4]], d=7, ip="10.0.0.7", phone="777000005"); at(10, 59, 2); orders.tick(k.app); h1 = N[4] in held(); at(11, 1, 2); orders.tick(k.app)
check("48 nobody opened the program: the hold ends two hours after opening, the owner told", h1 and N[4] not in held() and cards("انتهى وقت مراجعة"))

# ---- blocking
at(12, 0, 2); e = next(piece); st, x = http("/api/terms", {"codes": [e], "kind": "deposit", "accepted": True, "dev": dev(5)}, "10.9.9.9"); check("49 a blocked device is told before he pays", st == 400 and "الواتساب" in x["error"], x)
check("50 the cookie alone gives him away too", http("/api/terms", {"codes": [e], "kind": "deposit", "accepted": True, "dev": dev(8)}, "10.9.9.9", "gm_dev=" + dev(5))[0] == 400)
st, x = order([e], d=8, ip="10.9.9.9", phone="00967777000003"); check("51 another device, the blocked phone: refused", st == 400 and "الواتساب" in x["error"], x)
at(9, 30, 1); check("52 his address is blocked", http("/api/terms", {"codes": [e], "kind": "deposit", "accepted": True, "dev": dev(8)}, "10.0.0.5")[0] == 400); at(9, 30, 2); check("53 for a day only", http("/api/terms", {"codes": [e], "kind": "deposit", "accepted": True, "dev": dev(8)}, "10.0.0.5")[0] == 200)
c_ = HC.HTTPConnection("127.0.0.1", PORT); c_.request("GET", "/api/site", headers={"Cookie": "gm_dev=" + dev(5)}); check("54 he can still look around", c_.getresponse().status == 200)
st, x = order([e], d=8, ip="10.9.9.9", phone="777888999", name="اسم جديد", payer="حرامي", raw=PNG + json.dumps(rec(s.order_amount([e], "deposit"), sender="سالم علي ناصر")).encode())
v = orders._view(s, rows(x["number"])); check("55 new phone, device and address, the same payer's name: recognised, «مشتبه»", v["verdict"] == "suspect" and any("محظور" in t for t, w in v["lines"]), v["lines"])
check("56 the AI is shown the earlier fake orders", PAST[-1] and any(p.get("name") == "ليل ثلاثة" and p["phone_end"] == "0003" for p in PAST[-1]) and "777000003" not in json.dumps(PAST[-1]))
st, x = order([e], {"repeat": "sure", "repeat_why": "نفس الشكل ونفس الشركة"}, d=9, ip="10.8.8.8", phone="777888998"); check("57 the AI says it is the same person: marked with why", any("نفس الشكل" in t for t, w in orders._view(s, rows(x["number"]))["lines"]))
t, cb = k.press("c:bl"); check("58 Telegram lists the blocked, each with «إلغاء الحظر»", "ليل ثلاثة" in t and "c:blu:" + n3["number"] in cb, (t, cb)); k.press("c:blu:" + n3["number"]); check("59 unblocked: phone, device and address", not orders.blocked(s, [dev(5)], "10.0.0.5", "777000003"))
f = next(piece); st, x = order([f], d=11, ip="10.7.7.7", phone="777444333"); t = tap(111, "w:bl:" + x["number"]); check("60 «حظر» in Telegram asks first", "تحظر" in t and not orders.blocked(s, phone="777444333")); tap(111, "w:bly:" + x["number"]); check("61 then blocks", orders.blocked(s, phone="777444333"))
st, x = order([f], d=0, ip="10.6.6.6", phone="777444334"); check("62 an order without a device number is marked", st == 200 and orders._view(s, rows(x["number"]))["verdict"] == "suspect", x)
orders.TRIES_DAY = 2; [order([f], {"is_receipt": False}, d=12, ip="10.5.5.5") for _ in range(2)]; st, x = order([f], d=12, ip="10.5.5.6"); check("63 trying receipts one after the other: stopped", st == 400 and "الواتساب" in x["error"], x); orders.TRIES_DAY = 9999
orders.READS_DAY = 0; n = len(PAST); st, x = order([f], d=13, ip="10.5.5.7", phone="777444335"); check("64 the day's readings used up: no AI cost, the order arrives marked", st == 200 and len(PAST) == n and orders._view(s, rows(x["number"]))["verdict"] == "suspect"); orders.READS_DAY = 9999

# ---- twenty people, one receipt, one moment
raw = PNG + json.dumps(rec(s.order_amount([f], "deposit"))).encode(); R = []; ts = [threading.Thread(target=lambda i=i: R.append(order([f], raw=raw, d=1, ip="10.4.0.%d" % i, phone="77700%04d" % i)[0])) for i in range(20)]
[x.start() for x in ts]; [x.join() for x in ts]; check("65 one receipt sent twenty times at once is one order", R.count(200) == 1, R)
at(23, 0, 2); g_ = next(piece); R = []; ts = [threading.Thread(target=lambda i=i: R.append(order([g_], d=(i % 9) + 1, ip="10.4.1.%d" % i, phone="77711%04d" % i)[0])) for i in range(12)]; [x.start() for x in ts]; [x.join() for x in ts]
check("66 twelve night orders at once on one piece: one holds it", R.count(200) == 1 and len(s.q("SELECT 1 FROM reservations r JOIN pieces p ON p.id=r.piece_id WHERE p.code=? AND r.hold=1", (g_,))) == 1, R)

# ---- the shop program
P = core.Store("demo", tempfile.mkdtemp()); sync_client.configure(P, "http://127.0.0.1:%d" % PORT, key, "A"); r = sync_client.run_once(P); check("67 the sync tells the shop program about waiting orders", P.setting("web_orders") and P.one("SELECT COUNT(*) n FROM notifications WHERE title LIKE 'طلب جديد من الموقع%'")["n"] >= 1, r)
A = APP.App.__new__(APP.App); A.lock = threading.RLock(); A.store = P; A.server = None; A._sync = A._upd = A._dev = object(); A.base_logo = ""; A.analytics = A.agent = None; api = APP.Api(A)
api._uid = P.one("SELECT id FROM users WHERE role='seller'")["id"]; L = api.web_orders(False); check("68 the program reads the list", L["ok"] and L["data"], L); num = L["data"][0]["number"]
check("69 a seller can't confirm or block", not api.web_order_act(num, "ok")["ok"] and not api.web_order_act(num, "bl")["ok"]); api._uid = P.one("SELECT id FROM users WHERE role='owner'")["id"]
check("70 the owner can", api.web_order_act(num, "ig")["ok"] and rows(num)[0]["status"] == "cancelled")
lg = s.q("SELECT * FROM reservations WHERE status='pending' LIMIT 1"); s.db.execute("UPDATE reservations SET hold=NULL, verdict=NULL, ai=NULL WHERE id=?", (lg[0]["id"],)); check("71 an old order from before this change still shows and holds nothing", orders.waiting(s) is not None)
done()
