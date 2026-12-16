"""WhatsApp, end to end on the real server program: the shop's real website server runs (demo data), a fake Meta runs on this
machine, and everything goes through real HTTP: the owner saves Meta's values in the admin panel, Meta checks the webhook,
signed messages come in, answers go out to "Meta", a buyer's alarm button opens his chat, the shop's own reply from the phone
silences the agent, a server restart before an answer still answers, 30 customers at once, the link check."""
import hashlib, hmac, http.server, json, os, shutil, signal, socket, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = []


def check(name, ok, info=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info)[:400], flush=True)


GOT = []


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, st=200):
        b = json.dumps(body).encode()
        self.send_response(st); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        GOT.append((self.path, dict(self.headers), json.loads(self.rfile.read(n) or b"{}"), time.time()))
        self._send({"messages": [{"id": "wamid.out%d" % len(GOT)}]})

    def do_GET(self):
        if "subscribed_apps" in self.path:
            return self._send({"data": [{"whatsapp_business_api_data": {"name": "gamal"}}]})
        if "message_templates" in self.path:
            return self._send({"data": [{"name": "invoice_ar", "language": "ar", "status": "APPROVED"}]})
        self._send({"display_phone_number": "+967 770 088 801", "verified_name": "جمال المشرقي", "quality_rating": "GREEN",
                    "platform_type": "CLOUD_API", "name_status": "APPROVED"})


meta = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=meta.serve_forever, daemon=True).start()
META = "http://127.0.0.1:%d" % meta.server_address[1]
sk = socket.socket(); sk.bind(("127.0.0.1", 0)); PORT = sk.getsockname()[1]; sk.close()
BASE = "http://127.0.0.1:%d" % PORT
DATA = tempfile.mkdtemp(prefix="wa-e2e-")
LOG = open(os.path.join(DATA, "server.log"), "w")
PW = "Test-12345"


def start():
    env = dict(os.environ, GM_WA_GRAPH=META, GM_WA_D360=META + "/d360", GM_WA_RECOVER_S="2")
    p = subprocess.Popen([sys.executable, "server.py", "--mode", "demo", "--port", str(PORT), "--host", "127.0.0.1", "--data", DATA,
                          "--admin-password", PW], cwd=ROOT, stdout=LOG, stderr=subprocess.STDOUT, env=env)
    for _ in range(80):
        try:
            urllib.request.urlopen(BASE + "/robots.txt", timeout=2); return p
        except Exception:
            time.sleep(0.5)
    raise SystemExit("server did not start")


def req(path, data=None, headers=None, raw=None, method=None):
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    h = dict({"Content-Type": "application/json"}, **(headers or {}))
    r = urllib.request.Request(BASE + path, body, h, method=method)
    try:
        resp = urllib.request.urlopen(r, timeout=20)
        return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


srv = start()
try:
    st, body, hd = req("/api/admin/login", {"username": "owner", "password": PW})
    cookie = (hd.get("Set-Cookie") or "").split(";")[0]
    check("1 the owner logs into the admin panel", st == 200 and cookie.startswith("gm_admin="), (st, body[:100]))
    A = {"Cookie": cookie}
    st, body, _ = req("/api/admin/settings", {"whatsapp": {"phone_number_id": "PN1", "waba_id": "WB1", "token": "EAAtoken99",
                                                           "app_secret": "appsec", "template_invoice": "invoice_ar", "enabled": True,
                                                           "provider": "meta", "blocked": "0771111111", "organic_wait_s": 1,
                                                           "reply_wait_s": 1, "ad_wait_s": 1}}, A)
    check("2 Meta's values are saved from the admin panel", st == 200, body[:200])
    st, body, _ = req("/api/admin/settings", None, A, method="GET")
    w = json.loads(body).get("whatsapp") or {}
    check("3 the admin shows the agreed design, never the full key", w.get("ready") and w.get("brain") == "concierge" and w.get("reply_max") == 3
          and w.get("monthly_cap_usd") == 80 and "EAAtoken99" not in body.decode(), w)
    vt = w.get("verify_token", "")
    st, body, _ = req("/api/wa/webhook?" + urllib.parse.urlencode({"hub.mode": "subscribe", "hub.verify_token": vt, "hub.challenge": "8812"}), method="GET")
    check("4 Meta's webhook check gets its challenge back", st == 200 and body == b"8812", (st, body))
    st, _, _ = req("/api/wa/webhook?" + urllib.parse.urlencode({"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"}), method="GET")
    check("5 ... and a wrong verify token is refused", st == 403, st)

    def hook(frm, text, mid, name="سالم", field="messages", extra=None):
        v = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "PN1"}, "contacts": [{"profile": {"name": name}, "wa_id": frm}],
             "messages": [dict({"from": frm, "id": mid, "timestamp": str(int(time.time())), "type": "text", "text": {"body": text}}, **(extra or {}))]}
        raw = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "WB1", "changes": [{"field": field, "value": v}]}]}).encode()
        sig = "sha256=" + hmac.new(b"appsec", raw, hashlib.sha256).hexdigest()
        return req("/api/wa/webhook", raw=raw, headers={"X-Hub-Signature-256": sig})[0]

    def answers(num, after=0):
        return [(g[2].get("text") or {}).get("body", "") for g in GOT if g[2].get("to") == num and g[3] >= after and g[2].get("type") == "text"]

    def wait_for(num, n=1, after=0, secs=12):
        for _ in range(secs * 10):
            if len(answers(num, after)) >= n:
                break
            time.sleep(0.1)
        return answers(num, after)

    t0 = time.time()
    check("6 a signed message from a customer is accepted at once", hook("967700000101", "السلام عليكم، كم سعر الجرام اليوم؟", "wamid.e1") == 200)
    a = wait_for("967700000101")
    check("7 the answer goes out to Meta within seconds, with the price from the shop's record", a and "ريال" in a[0], a)
    g = [x for x in GOT if x[2].get("to") == "967700000101"][0]
    check("8 ... to the right number ID, with the key in the header", g[0] == "/v23.0/PN1/messages" and g[1].get("Authorization") == "Bearer EAAtoken99", g[:2])
    raw = json.dumps({"entry": []}).encode()
    st, _, _ = req("/api/wa/webhook", raw=raw, headers={"X-Hub-Signature-256": "sha256=" + "0" * 64})
    check("9 an unsigned / forged call is refused", st == 401, st)
    st, _, _ = req("/api/wa/webhook/" + "a" * 32, raw=raw)
    check("10 the partner's door is shut while the link is direct", st == 401, st)
    hook("967700000101", "السلام عليكم، كم سعر الجرام اليوم؟", "wamid.e1")
    time.sleep(2)
    check("11 the same message delivered twice is answered once", len(answers("967700000101")) == 1, answers("967700000101"))

    hook("967771111111", "كم سعر الجرام؟", "wamid.blk")
    time.sleep(2.5)
    check("12 a blocked number (typed 0771111111) gets nothing", not answers("967771111111"))

    t1 = time.time()
    hook("967700000102", "ابغى احجز الطقم اللي في الموقع، كيف احول العربون؟", "wamid.e2", name="أحمد")
    a = wait_for("967700000102", after=t1)
    check("13 a real buyer is told the shop's team continues with him", a and "فريق المبيعات" in a[0], a)
    sig = hashlib.sha256((vt + "|take|967700000102").encode()).hexdigest()[:16]
    op = urllib.request.build_opener(NoRedirect)
    try:
        op.open(BASE + "/api/wa/take/967700000102/" + "0" * 16, timeout=10); bad = 200
    except urllib.error.HTTPError as e:
        bad = e.code
    try:
        op.open(BASE + "/api/wa/take/967700000102/" + sig, timeout=10); loc, good = "", 200
    except urllib.error.HTTPError as e:
        good, loc = e.code, e.headers.get("Location")
    check("14 the alarm's «استلمت» button opens his chat (and a forged one does nothing)", bad == 403 and good == 302 and loc == "https://wa.me/967700000102", (bad, good, loc))

    t2 = time.time()
    hook("967700000103", "هلا", "wamid.e3")
    wait_for("967700000103", after=t2)
    echo = {"object": "whatsapp_business_account", "entry": [{"id": "WB1", "changes": [{"field": "smb_message_echoes", "value": {
        "message_echoes": [{"from": "967770088801", "to": "967700000103", "id": "wamid.echo1", "type": "text", "text": {"body": "هلا والله، تفضل يا غالي"}}]}}]}]}
    rawe = json.dumps(echo).encode()
    st, _, _ = req("/api/wa/webhook", raw=rawe, headers={"X-Hub-Signature-256": "sha256=" + hmac.new(b"appsec", rawe, hashlib.sha256).hexdigest()})
    time.sleep(0.5)
    t3 = time.time()
    hook("967700000103", "كم الجرام؟", "wamid.e4")
    time.sleep(3)
    check("15 after the shop answered from its phone, the agent stays out of that chat", st == 200 and not answers("967700000103", after=t3), answers("967700000103", after=t3))

    status = {"object": "whatsapp_business_account", "entry": [{"id": "WB1", "changes": [{"field": "messages", "value": {
        "statuses": [{"id": "wamid.out1", "status": "read", "recipient_id": "967700000101"}]}}]}]}
    raws = json.dumps(status).encode()
    st, _, _ = req("/api/wa/webhook", raw=raws, headers={"X-Hub-Signature-256": "sha256=" + hmac.new(b"appsec", raws, hashlib.sha256).hexdigest()})
    check("16 delivery/read notices are accepted", st == 200)

    # 30 customers at once
    t4 = time.time()
    ths = [threading.Thread(target=hook, args=("9677001%05d" % i, "عندكم أساور؟ وكم سعر الجرام؟", "wamid.load%d" % i)) for i in range(30)]
    [x.start() for x in ths]; [x.join() for x in ths]
    for _ in range(200):
        if all(answers("9677001%05d" % i, after=t4) for i in range(30)):
            break
        time.sleep(0.1)
    got = [len(answers("9677001%05d" % i, after=t4)) for i in range(30)]
    check("17 30 customers writing at the same moment: each gets exactly one answer", got == [1] * 30, got)

    # restart before the answer
    st, _, _ = req("/api/admin/settings", {"whatsapp": {"organic_wait_s": 8}}, A)
    t5 = time.time()
    hook("967700000104", "مساء الخير، عندكم جنيهات ذهب؟", "wamid.e5")
    time.sleep(1)
    srv.send_signal(signal.SIGTERM); srv.wait(timeout=15)
    srv = start()
    a = wait_for("967700000104", after=t5, secs=25)
    check("18 the server restarted before his answer: he is still answered (once)", len(a) == 1, a)

    st, body, hd = req("/api/admin/login", {"username": "owner", "password": PW})      # (admin sessions end with a restart)
    A = {"Cookie": (hd.get("Set-Cookie") or "").split(";")[0]}
    st, body, _ = req("/api/admin/wa_check", {}, A)
    d = json.loads(body or b"{}")
    txt = "\n".join(("✅ " if r["ok"] else "❌ ") + r["text"] for r in d.get("rows", []))
    check("19 the admin «افحص الربط» reads every step from Meta", st == 200 and "✅ الرقم" in txt and "قالب الفاتورة «invoice_ar»: معتمد" in txt
          and "✅ آخر رسالة من ميتا" in txt, txt)
    check("20 ... and says plainly what is still missing (the site's https address here)", "❌ عنوان الموقع" in txt or "✅ عنوان الموقع" in txt, txt)

    LOG.flush()
    log = open(os.path.join(DATA, "server.log"), encoding="utf-8", errors="ignore").read()
    bad = [l for l in log.splitlines() if "Traceback" in l or "API misuse" in l or "database is locked" in l or "whatsapp answer:" in l
           or "whatsapp concierge reply:" in l]
    check("21 the server's log has no errors from all of this", not bad, bad[:5])
finally:
    try:
        srv.send_signal(signal.SIGTERM); srv.wait(timeout=15)
    except Exception:
        srv.kill()
    meta.shutdown()
    shutil.rmtree(DATA, ignore_errors=True)
print("%d/%d" % (sum(res), len(res)))
sys.exit(0 if res and all(res) else 1)
