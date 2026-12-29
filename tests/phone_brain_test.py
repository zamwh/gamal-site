"""The calls' brain and manners, on a fake OpenAI that plays whole calls: Zadarma's recording is not the customer, the clock starts with his voice, a question goes to
the brain, the goodbye closes the line, a phone company's recording is hung up on, a refused setting never loses a call, the summary for the team."""
import base64, hashlib, hmac, json, os, shutil, socket, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import phone, server
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else i)
SEEN = {"accept": [], "hangup": [], "reject": [], "client": [], "judge": []}
PLAY, REFUSE, JUDGE = {}, [], {"v": {}}
def frame(o):
    d = json.dumps(o, ensure_ascii=False).encode(); n = len(d)
    return bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + n.to_bytes(2, "big")) + d
class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, code, o):
        raw = json.dumps(o).encode(); self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"); sid = self.path.split("/")[-2]
        if self.path.endswith("/hangup"): SEEN["hangup"].append((sid, time.time())); return self.out(200, {})
        if self.path.endswith("/reject"): SEEN["reject"].append(sid); return self.out(200, {})
        if self.path.endswith("/accept"):
            SEEN["accept"].append(b["session"]); return self.out(REFUSE.pop(0) if REFUSE else 200, {})
        SEEN["judge"].append(b)
        if JUDGE["v"] is None: return self.out(500, {})
        self.out(200, {"output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": json.dumps(JUDGE["v"], ensure_ascii=False)}]}],
                       "usage": {"input_tokens": 1000, "output_tokens": 200}})
    def do_GET(self):
        if self.path.startswith("/v1/request/callback/"): return self.out(200, {"status": "success"})
        sid = self.path.split("/")[-2]
        acc = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101); self.send_header("Upgrade", "websocket"); self.send_header("Connection", "Upgrade"); self.send_header("Sec-WebSocket-Accept", acc); self.end_headers(); self.wfile.flush()
        c = self.connection; c.settimeout(0.05); buf = b""; t0 = time.time(); steps = list(PLAY[sid]); down = False
        while time.time() - t0 < 25:
            while steps and time.time() - t0 >= steps[0][0]:
                o = steps.pop(0)[1]
                if o == "cut": c.close(); return
                c.sendall(frame(o))
            if any(s == sid for s, _ in SEEN["hangup"]) and not down:
                down = True; c.sendall(frame({"type": "session.closed", "usage": {"seconds": 9}})); return
            try: k = c.recv(4096)
            except socket.timeout: continue
            except OSError: return
            if not k: return
            buf += k
            while len(buf) >= 6:
                n = buf[1] & 0x7F; off = 2
                if n == 126:
                    if len(buf) < 4: break
                    n = int.from_bytes(buf[2:4], "big"); off = 4
                if len(buf) < off + 4 + n: break
                m = buf[off:off + 4]; d = bytes(x ^ m[i % 4] for i, x in enumerate(buf[off + 4:off + 4 + n]))
                if buf[0] & 15 == 1: SEEN["client"].append((sid, time.time() - t0, json.loads(d)))
                buf = buf[off + 4 + n:]
fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=fake.serve_forever, daemon=True).start()
B = "127.0.0.1:%d" % fake.server_address[1]
phone.LIVE_URL, phone.WS_BASE, phone.ZD_API, phone.RESP_URL = "http://%s/v1/live/sessions" % B, "ws://%s/v1/live/sessions" % B, "http://" + B, "http://%s/v1/responses" % B
phone.BYE_QUIET_S = 1.2
U = lambda t, i=None: dict({"type": "session.input_transcript.delta", "delta": t}, **({"event_id": i} if i else {}))
A = lambda t: {"type": "session.output_transcript.delta", "delta": t}
tmp = tempfile.mkdtemp()
try:
    app = server.App("demo", tmp); ph, s = app.phone, app.store
    cards = []; app.agent.notify = lambda t: cards.append(t); app.bot = type('Bot', (), {'notify_card': staticmethod(lambda t, b: cards.append(t))})()
    s.set_setting("ai", {"enabled": True, "api_key": "sk-test"})
    sec = "whsec_" + base64.b64encode(b"k" * 32).decode()
    base = {"zd_key": "a", "zd_secret": "b", "wh_secret": sec, "per_day": 99}
    s.set_setting("phone", base)
    own = s.one("SELECT * FROM users WHERE role='owner'")
    s.set_prices(own["id"], 52000, 50000)
    s.db.execute("UPDATE prices SET created_at='2026-01-01 09:00:00'"); s.set_prices(own["id"], 50500, 49000); s.db.commit()
    def hook(sid, typ="live.transport.incoming"):
        raw = json.dumps({"type": typ, "data": {"type": "sip", "session_id": sid}}).encode(); ts = str(int(time.time()))
        return ph.webhook(raw, {"webhook-id": "m", "webhook-timestamp": ts, "webhook-signature": "v1," + base64.b64encode(hmac.new(b"k" * 32, ("m.%s." % ts).encode() + raw, hashlib.sha256).digest()).decode()})
    def run(sid, steps, wait=16, name="خالد", twice=False, **cfg):
        s.set_setting("phone", dict(base, **cfg)); PLAY[sid] = steps; n = len(cards)
        r = ph.call(name, "777123456", "normal"); assert r["ok"], r
        hook(sid)
        if twice: hook(sid, "live.call.incoming")
        end = time.time() + wait
        while time.time() < end and len(cards) == n: time.sleep(0.05)
        return dict(s.one("SELECT * FROM phone_calls WHERE id=?", (r["id"],))), cards[-1] if len(cards) > n else ""
    talk = [(0.2, U("Please wait", "e1")), (0.3, U(" for connection.", "e2")), (0.35, U(" for connection.", "e2")), (2.0, U("هلو")), (2.3, A("السلام عليكم ورحمة الله.")), (2.6, U("وعليكم السلام")),
            (2.9, A("كيف حالك أستاذ خالد؟")), (3.1, U("الحمد لله. بكم الجنيه اليوم؟")), (3.2, {"type": "session.delegation.created", "delegation": {"id": "d1", "target": "responses"}}),
            (3.5, {"type": "response.event", "delegation_id": "d1", "event": {"type": "response.completed", "response": {"model": "gpt-6.2-sol", "usage": {"input_tokens": 3000, "output_tokens": 300}}}}),
            (3.6, A("فريق المبيعات يأكد لك هالمعلومة. تحب نرسل لك القائمة على الواتساب؟")), (4.0, U("إيه أرسلوها")), (4.3, A("أبشر. أشكرك على وقتك، في أمان الله.")), (4.9, U("الله يسلمك مع السلامة"))]
    JUDGE["v"] = {"result": "وافق", "consent": True, "no_calls": False, "summary": "سأل عن سعر الجنيه ويبغى القائمة.", "next": "أرسلوا له القائمة"}
    row, card = run("s1", talk, twice=True)
    x = SEEN["accept"][0]; d = x["delegation"]["responses"]
    check("1  the newest voice model with Sol thinking behind it, quick thinking, no function names or facts lost", x["model"] == "gpt-live-1.2" and x["delegation"]["type"] == "responses"
          and d["model"] == "gpt-6.2-sol" and d["reasoning"] == {"effort": "low"} and x["audio"]["output"]["voice"] == "coral", x["model"])
    check("2  both scripts complete, for a woman's voice, nothing left unfilled", "{" not in x["instructions"] and "{" not in d["instructions"] and "المستشارة الآلية" in x["instructions"]
          and "Delegate to the backend when" in x["instructions"] and "Interruption policy" in x["instructions"] and "Backchannel policy" in x["instructions"])
    check("3  the brain has today's prices, the real drop since the last day, and the shop's rules", "50,500" in d["instructions"] and "1,500 ريال في الجرام" in d["instructions"]
          and "49,000" in d["instructions"] and "مركز جرعان" in d["instructions"] and "ما فيه استرجاع" in d["instructions"], d["instructions"][-1500:])
    check("4  the clock starts with the customer's own voice, not with Zadarma's recording", 1.8 < row["answered"] - row["created"] < 2.6, row["answered"] - row["created"])
    check("5  after the goodbye the line is closed by itself", row["reason"] == "bye" and 2.9 < row["talk_s"] < 6.5, row)
    check("6  the same notice twice: one call, nothing refused", not SEEN["reject"] and len(SEEN["accept"]) == 1, SEEN["reject"])
    check("7  a replayed event is counted once", row["transcript"].count("for connection") == 1, row["transcript"])
    check("8  the card: agreed, the summary, what the team should do, no conversation", "وافق" in card and "سأل عن سعر الجنيه" in card and "المطلوب: أرسلوا له القائمة" in card and "وعليكم" not in card, card)
    want = 0.144 + 0.0 + (3000 * 2 + 300 * 10 + 1000 * 2 + 200 * 10) / 1e6
    check("9  the brain's cost is in the call's cost", want < row["cost"] < want + 0.012, (row["cost"], want))
    JUDGE["v"] = dict(JUDGE["v"], consent=False)
    row, card = run("s2", talk)
    check("10 the brain doubts he agreed: not written as agreed", "وافق" not in card and "مهتم" in card, card)
    JUDGE["v"] = None
    row, card = run("s3", talk)
    check("11 the summary fails: the card still comes, by his clear words", "وافق" in card and row["status"] == "done", card)
    JUDGE["v"] = {"result": "اعتذر", "consent": False, "no_calls": True, "summary": "ما يبغى اتصالات.", "next": ""}
    row, card = run("s4", [(0.2, U("نعم")), (0.5, A("السلام عليكم")), (0.9, U("لا تتصلوا فيني مرة ثانية")), (1.3, A("أبشر، في أمان الله."))])
    check("12 he asked not to be called: said on the card", "طلب ما نتصل عليه" in card, card)
    row, card = run("s5", [(0.3, U("الرقم المطلوب مغلق")), (0.6, U(" حالياً"))])
    check("13 a phone company's recording: hung up at once, no summary paid", row["status"] == "no_answer" and row["reason"] == "recording" and row["cost"] < 0.01 and "تسجيل آلي" in card, (row, card))
    n = len(SEEN["judge"])
    row, card = run("s6", [(0.2, U("Please wait for connection."))], cb_ring_s=1.5)
    check("14 nobody answered: closed after the ringing time, no line minute counted", row["status"] == "no_answer" and row["talk_s"] == 0 and row["cost"] < 0.01 and len(SEEN["judge"]) == n, row)
    row, card = run("s7", [(0.2, U("هلا")), (0.5, A("يعطيك العافية، في أمان الله.")), (1.2, U("لحظة كم سعر الجرام")), (3.2, A("خمسين ألف وخمسمية ريال.")), (3.6, A(" في أمان الله."))])
    check("15 a new question after the goodbye keeps the line open until the next goodbye", row["reason"] == "bye" and row["talk_s"] > 4.2 and "خمسين ألف" in row["transcript"], row)
    REFUSE[:] = [400, 400]; k = len(SEEN["accept"])
    row, card = run("s8", talk)
    a = SEEN["accept"][k:]
    check("16 settings refused: Terra, then the plain old voice with the facts in its script; the call is not lost", [v["model"] for v in a] == ["gpt-live-1.2", "gpt-live-1.2", "gpt-live-1"]
          and a[1]["delegation"]["responses"]["model"] == "gpt-6.1-terra" and "delegation" not in a[2] and "50,500" in a[2]["instructions"] and "{" not in a[2]["instructions"] and row["status"] == "done", row)
    REFUSE[:] = [500]
    s.set_setting("phone", base); PLAY["s9"] = []; r = ph.call("سالم", "777123456", "normal"); k = len(SEEN["accept"]); hook("s9")
    check("17 OpenAI itself down: one try, said as failed", len(SEEN["accept"]) == k + 1 and s.one("SELECT status FROM phone_calls WHERE id=?", (r["id"],))["status"] == "failed")
    h = len(SEEN["hangup"])
    row, card = run("s10", [(0.2, U("هلا")), (0.6, A("السلام عليكم")), (1.0, "cut")])
    check("18 the server loses sight of a call: it is hung up, never left open", any(q == "s10" for q, _ in SEEN["hangup"][h:]), row)
    lim = phone.call_limits; phone.call_limits = lambda c: (1.0, 60.0); old = phone.SAY_BEFORE_S; phone.SAY_BEFORE_S = 58.0
    row, card = run("s11", [(0.2, U("هلا")), (0.5, A("كلام طويل"))] + [(1 + i * .3, U("كمل ")) for i in range(6)] + [(4.0, A("في أمان الله."))])
    phone.call_limits, phone.SAY_BEFORE_S = lim, old
    c = [m for q, _, m in SEEN["client"] if q == "s11"]
    check("19 near the limit: told to close, then the closing itself with his name, in the form OpenAI asks for", len(c) == 2 and all("delegation_id" in m and m["delegation_id"] is None for m in c)
          and c[0]["content"] == phone.WRAP and c[1]["content"].startswith("<say>") and "خالد" in c[1]["content"], c)
    check("20 the agreed time stands: 115 seconds, closing from 93", phone.call_limits(dict(phone.DEFAULT, max_s=500)) == (93, 115))
    x = SEEN["accept"][0]
    check("26 the voice itself carries today's numbers and the drop, so a price is answered at once", "الجرام كان بـ52,000، وصار اليوم بـ50,500 ريال، يعني كل عشرة جرام أوفر لك بـ15,000 ريال" in x["instructions"]
          and "بيع 50,500" in x["instructions"] and "الجنيه الذهب اليوم" in x["instructions"] and x["speech_eagerness"] == "high" and x["delegation"]["responses"]["service_tier"] == "priority", x["instructions"][:3000])
    phone.NUDGE_S, phone.NUDGES = 1.0, 2
    row, card = run("s12", [(0.2, U("هلا")), (0.5, A("الذهب نزل اليوم.")), (5.0, A("في أمان الله."))])
    c = [(round(t, 1), m["content"]) for q, t, m in SEEN["client"] if q == "s12"]
    check("27 quiet after his words: told to go on with a new idea and a question, twice at most, never after the goodbye", len(c) == 2 and all(m == phone.NUDGE for _, m in c) and 1.3 < c[0][0] < 2.2, c)
    row, card = run("s13", [(0.2, U("هلا")), (0.5, A("سؤال؟")), (0.7, {"type": "session.delegation.created"}), (3.5, A("الجواب، في أمان الله."))])
    check("28 while the brain thinks nobody hurries it", not [1 for q, _, m in SEEN["client"] if q == "s13"])
    T = lambda d, a, b, x: dict(d, start_ms=a, end_ms=b, event_id=x)
    row, card = run("s14", [(0.2, T(U("ألو"), 0, 200, "a")), (0.4, T(A("كلام طويل"), 300, 3400, "b")), (4.2, T(A(" في أمان الله."), 3500, 4200, "c"))])
    check("29 his voice is still heard after his words are written: not counted as quiet", not [1 for q, _, m in SEEN["client"] if q == "s14"], [m for q, _, m in SEEN["client"] if q == "s14"])
    phone.NUDGE_S, phone.NUDGES = 5, 3
    real = [(0.2, T(U("ألو"), 0, 200, "1")), (0.4, T(A("السلام"), 400, 700, "2")), (0.5, T(U(" "), 500, 510, "3")), (0.6, T(A(" عليكم ورحمة الله."), 710, 1300, "4")), (0.9, T(U("وعليكم السلام ورحمة"), 2000, 2700, "5")),
            (1.0, T(A("كيف"), 2750, 2900, "6")), (1.1, T(U(" الله"), 2710, 2950, "7")), (1.2, T(A(" حالك أستاذ؟"), 2910, 3600, "8")), (1.6, T(A("تمام، في أمان الله."), 5200, 5900, "9")),
            (2.0, T(U("تمام يعطيك"), 6000, 6300, "10")), (2.1, T(A(" الله"), 6310, 6400, "11")), (2.2, T(U(" العافية"), 6350, 6600, "12"))]
    row, card = run("s15", real)
    check("30 the written call reads as it was said, not word against word", row["transcript"].split("\n") == ["العميل: ألو", "المستشار: السلام عليكم ورحمة الله.", "العميل: وعليكم السلام ورحمة الله", "المستشار: كيف حالك أستاذ؟ تمام، في أمان الله. الله", "العميل: تمام يعطيك العافية"], row["transcript"])
    check("31 a goodbye mixed with his thanks still closes the line", row["reason"] == "bye", row["reason"])
    s.db.execute("DELETE FROM prices"); s.set_prices(own["id"], 50000, 48000); s.db.execute("UPDATE prices SET created_at=?", ((phone.dt.date.today() - phone.dt.timedelta(days=1)).isoformat() + " 09:00:00",)); s.set_prices(own["id"], 51000, 49000); s.db.commit()
    row, card = run("s16", talk)
    y = SEEN["accept"][-1]["instructions"]
    check("32 the book shows no drop: none is claimed, today's price is given, the team is told", "بـ51,000 ريال" in y and "فلا تقل إن السعر نزل" in y and "أوفر لك" not in y and "فما قال له إن الذهب نزل" in card, card)
    s.db.execute("UPDATE prices SET created_at=? WHERE k21_sell=50000", ((phone.dt.date.today() - phone.dt.timedelta(days=1)).isoformat() + " 09:00:00",))
    s.db.execute("INSERT INTO prices SELECT * FROM prices WHERE 0"); s.set_prices(own["id"], 53000, 50000); s.db.execute("UPDATE prices SET created_at=? WHERE k21_sell=53000", ((phone.dt.date.today() - phone.dt.timedelta(days=6)).isoformat() + " 09:00:00",)); s.db.commit()
    nw = ph._news("normal")[1]
    check("33 lower than two weeks' highest only: said exactly so", "عن أعلى سعر في آخر أسبوعين" in nw and "53,000" in nw and "نزل اليوم" not in nw, nw)
    check("34 it leads: news then a question, no early goodbye, an alternative to what is missing", all(w in phone.SCRIPT for w in ("أنت اللي تقود المكالمة", "هذا اهتمام مو وداع", "معها بديل متوفر", "للادخار ولا للزينة؟", "الختام مرة وحدة بس")))
    ph.save({"brain": "gpt-6.1-terra", "voice": "marin"}); ph.save({"brain": "evil"})
    v = ph.settings_view(); say, br = ph._prompts(ph.cfg(), "خالد", "strong")
    check("21 the owner's choice of brain is kept, an unknown one refused; the ladder is shorter", v["brain"] == "gpt-6.1-terra" and len(ph._sessions(ph.cfg(), say, br)) == 2)
    m = ph._prompts(dict(ph.cfg(), voice="echo"), "خالد", "normal")
    check("22 a man's voice speaks as a man", "المستشار الآلي" in m[0] and "المستشارة" not in m[0] + m[1])
    sizes = [len(t) for t in (say, br, phone.WRAP, phone.SAY)]
    check("23 sizes far inside OpenAI's limits (16,384 tokens; 500 for a note)", sizes[0] < 9000 and sizes[1] < 12000 and max(sizes[2:]) < 300, sizes)
    said = [t for t in phone.re.findall(r"«([^»]+)»", phone.SCRIPT.split("مواقف:")[0]) if len(t) > 12]
    check("24 what it says to a customer: no making charge, branch, discount or Egyptian words", not any(w in " ".join(said) for w in ("مصنعي", "فرع", "خصم", "كده", "إيه", "بدك", "تقسيط")), said)
    s.db.execute("DELETE FROM prices"); s.db.commit()
    check("25 no price written today: the brain is told not to give one", "غير مسجلة" in ph._facts() and "غير مسجل" in ph._gram())
finally:
    time.sleep(0.3); fake.shutdown(); shutil.rmtree(tmp, ignore_errors=True)
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
