"""Dec 2026 security review: the 6-digit number before the admin password, officials let in by the owner only, backups to the owner only,
and the site's fixed address. (The signed certificate: certificate_test.py.)"""
import http.client as HC, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import core, pin_gate, telegram_bot, control
k = kit(); s = k.store; web = k.server; web.start(); PORT = web.httpd.server_address[1]; time.sleep(.3)
import web as W
W.LIMITS["login"] = (500, 300); W.LIMITS["api"] = (5000, 60)
def http(method, path, body=None, cookie="", ip="10.1.1.1", host="almshrqigold.com", **h):
    c = HC.HTTPConnection("127.0.0.1", PORT, timeout=20); hd = {"Host": host, "Cf-Connecting-Ip": ip, "Content-Type": "application/json", "Cookie": cookie, **h}
    c.request(method, path, json.dumps(body) if body is not None else None, hd); r = c.getresponse(); t = r.read().decode(errors="replace")
    return r.status, (json.loads(t) if t[:1] in "{[" else t), (r.getheader("Set-Cookie") or "")
own = s.one("SELECT username FROM users WHERE role='owner'")["username"]; control.set_admin_password(k.app, "Right#Pass99")
fails = lambda: sum(len(v) for kk, v in (getattr(s, "_login_fails", None) or {}).items())
login = lambda pw, ck="", ip="10.1.1.1": http("POST", "/api/admin/login", {"username": own, "password": pw}, ck, ip)

check("1 no number set yet: the panel opens on the password as before", http("GET", "/api/admin/gate")[1] == {"pin": False} and login("Right#Pass99")[0] == 200)
t, cb = k.press("c:pw"); check("2 the number is offered in Telegram beside the password", "c:pin" in cb)
t, cb = k.press("c:pin")
def say(uid, text, name="x"):
    n = len(k.sent); k._n = getattr(k, "_n", 0) + 1
    k.bot.handle("T", {"update_id": 9000 + k._n, "message": {"message_id": 70 + k._n, "from": {"id": uid, "first_name": name}, "chat": {"id": uid, "type": "private"}, "text": text}}); time.sleep(.1)
    return [x for m, x in k.sent[n:] if m == "sendMessage"], [m for m, x in k.sent[n:]]
a, m = say(111, "123456"); check("3 an easy number is refused", "سهل" in a[-1]["text"] and not pin_gate.is_set(s), a)
a, m = say(111, "٤٨٢٩١٥"); check("4 six digits (Arabic too) are saved, and the message is deleted", pin_gate.is_set(s) and "deleteMessage" in m, (a, m))
check("5 kept hashed, never as typed", "482915" not in json.dumps([dict(r) for r in s.q("SELECT * FROM settings")]))
k.press("c:pin") ; k.bot.pin_wait.clear()
k._n += 1; k.bot.handle("T", {"update_id": 9900, "message": {"message_id": 5, "from": {"id": 222}, "chat": {"id": 222, "type": "private"}, "text": "c:pin"}}); check("6 only the owner sets it", 222 not in k.bot.pin_wait and "222" not in k.bot.pin_wait)

f0 = fails(); r = [login("wrong%d" % i, ip="10.2.0.%d" % (i % 9)) for i in range(40)]
check("7 without the number the password is not looked at and nothing is counted", all(x[0] == 403 and x[1].get("pin") for x in r) and fails() == f0, r[0])
check("7b not even the right password", login("Right#Pass99")[0] == 403)
P = lambda pin, ip="10.1.1.1": http("POST", "/api/admin/pin", {"pin": pin}, "", ip)
r = [P("111222", "10.3.0.1") for _ in range(5)]; check("8 five wrong numbers: that address waits a minute", all(x[0] == 400 for x in r) and "دقيقة" in r[4][1]["error"], r[4])
r = P("482915", "10.3.0.1"); check("9 there even the right number waits", r[0] == 400 and "انتظر" in r[1]["error"], r)
r = P("482915", "10.1.1.1"); ck = r[2].split(";")[0]
check("10 the owner elsewhere is not touched: his number opens", r[0] == 200 and ck.startswith("gm_pin=") and "HttpOnly" in r[2] and "Secure" in r[2] and "SameSite=Strict" in r[2] and "Max-Age=600" in r[2], r)
b = pin_gate._BAD["10.3.0.1"]; waits = []
for _ in range(5): b[1] = 0; P("111222", "10.3.0.1"); waits.append(round(b[1] - time.time(), -1))
check("11 the wait grows, to five minutes at most", waits == [120, 180, 300, 300, 300], waits)
for i in range(12): P("333444", "10.4.0.%d" % i)
al = [x for m, x in k.sent if m == "sendMessage" and "أرقام غلط" in x["text"]]
check("12 many wrong numbers in an hour: one alert, to the owner only", len(al) == 1 and str(al[0]["chat_id"]) == "111", al)
check("13 the gate knows who passed", http("GET", "/api/admin/gate", cookie=ck)[1] == {"pin": False} and http("GET", "/api/admin/gate")[1] == {"pin": True})
r = login("Right#Pass99", ck); check("14 number then password: in", r[0] == 200, r)
r = [login("no%d" % i, ck, "10.5.0.1") for i in range(5)]; r5 = login("Right#Pass99", ck, "10.5.0.1")
check("15 after the number, wrong passwords lock for 15 minutes as today", all(x[0] == 400 for x in r) and "15 دقيقة" in r5[1]["error"], r5)
for kk in pin_gate._PASS: pin_gate._PASS[kk] = time.time() - 1
check("16 the pass ends after its ten minutes", login("Right#Pass99", ck)[0] == 403); check("17 a made-up pass is nothing", login("Right#Pass99", "gm_pin=" + "a" * 43)[0] == 403)

# ---- officials
C = lambda: s.setting("telegram")
code, left = telegram_bot.link_code(s); check("18 the code is new, for ten minutes", len(code) == 6 and 590 < left <= 600 and telegram_bot.link_code(s)[0] == code)
def tweak(**kw):
    c = C(); c.update(kw); s.set_setting("telegram", c); s.db.commit()
tweak(link_until=time.time() - 1); a, _ = say(500, "/admin " + code, "سعيد"); check("19 an expired code lets nobody in", "انتهى" in a[-1]["text"] and not C().get("pending") and not C().get("link_fails"), a)
new, _ = telegram_bot.link_code(s); check("20 and the panel shows another", new != code)
a, _ = say(500, "/admin " + new, "سعيد"); own_card = [x for x in a if str(x["chat_id"]) == "111"]
check("21 the right code: he waits, the owner is asked", "500" not in C()["staff"] and "500" in C()["pending"] and own_card and "سعيد" in own_card[0]["text"], a)
a, _ = say(501, "/admin " + new, "آخر"); check("22 the code worked once", "501" not in (C().get("pending") or {}))
def cbk(uid, data):
    n = len(k.sent); k._n += 1; k.bot.handle("T", {"update_id": 9000 + k._n, "callback_query": {"id": "q", "from": {"id": uid}, "data": data, "message": {"chat": {"id": uid}, "message_id": 9}}}); time.sleep(.1); return [x for m, x in k.sent[n:]]
cbk(500, "o:ok:500"); check("23 he can't approve himself", "500" not in C()["staff"])
cbk(111, "o:ok:500"); check("24 the owner's button lets him in", C()["staff"].get("500") == "سعيد" and "500" not in C()["pending"])
cbk(500, "o:rmy:111"); check("25 an official can't remove the owner", "111" in C()["staff"])
n, _ = telegram_bot.link_code(s); say(502, "/admin " + n, "غريب"); cbk(500, "o:ok:502"); check("26 nor approve anyone", "502" not in C()["staff"]); x = cbk(111, "o:no:502"); cbk(111, "o:ok:502")
check("27 refused is refused", "502" not in C()["staff"] and "502" not in (C().get("pending") or {}))
n, _ = telegram_bot.link_code(s); bad = "100000" if n != "100000" else "100001"
for i in range(10): say(600 + i, "/admin " + bad)
check("28 ten wrong tries from ten accounts kill the code, kept in the database", not C()["link_code"] and len(C()["link_fails"]) == 10 and any("يخمّن" in x["text"] and str(x["chat_id"]) == "111" for m, x in k.sent if m == "sendMessage"))
tweak(link_fails=[time.time()] * 30); n, _ = telegram_bot.link_code(s); a, _ = say(700, "/admin " + n)
check("29 thirty wrong tries in an hour: even the right code waits", "محاولات كثيرة" in a[-1]["text"] and "700" not in (C().get("pending") or {}), a)

# ---- backups
up = []; k.bot.upload = lambda *a_, **kw: up.append(a_) or {"ok": True}
cbk(500, "c:bk"); check("30 the backup is not for the other officials", not up); cbk(111, "c:bk"); check("31 the owner gets it", len(up) == 1 and str(up[0][2]["chat_id"]) == "111", up)

# ---- the address
p0 = k.app.public_url; w0 = s.setting("public_url")
for h in ("evil.example.com", "1.2.3.4:8095", "almshrqigold.com.evil.com", "x.trycloudflare.com"): http("GET", "/robots.txt", host=h)
check("32 a made-up Host changes nothing", k.app.public_url == p0 and s.setting("public_url") == w0, k.app.public_url)
http("GET", "/robots.txt", host="almshrqigold.com"); check("33 the shop's own address is used", k.app.public_url == "https://almshrqigold.com" == s.setting("public_url"), k.app.public_url)
http("GET", "/robots.txt", host="almshrqigold.com:2082"); check("34 without a port", k.app.public_url == "https://almshrqigold.com")
check("35 no «رابط الموقع تغيّر» message is left", "رابط الموقع تغيّر" not in open(os.path.join(os.path.dirname(core.__file__), "guard.py"), encoding="utf-8").read())
done()
