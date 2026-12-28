"""Two laptops at one till (till_link.py): the link itself, on real sockets. A main laptop, second laptops, a network that is cut at the worst
moments, a main program killed and started again, and strangers on the same Wi-Fi."""
import json, os, random, re, socket, subprocess, sys, tempfile, threading, time, http.client
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import core, till_link as T
from pos_harness import make_app
from app import Api
OK = N = 0


def check(name, cond, note=""):
    global OK, N
    N += 1; OK += bool(cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (note,)), flush=True)


def free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Wire:
    """A Wi-Fi between the two that can be made bad: bad(where) is asked for every message."""
    def __init__(self, to):
        self.to, self.mode, self.port = to, None, free()
        self.srv = socket.create_server(("127.0.0.1", self.port), backlog=100)
        self.n, self.log = 0, []
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            c, _ = self.srv.accept()
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        try:
            c.settimeout(20)
            data = b""
            while b"\r\n\r\n" not in data:
                b = c.recv(65536)
                if not b: return
                data += b
            h, body = data.split(b"\r\n\r\n", 1)
            m = re.search(rb"Content-Length: (\d+)", h)
            while m and len(body) < int(m[1]):
                body += c.recv(65536)
            how = self.mode() if callable(self.mode) else self.mode
            self.log.append(body)
            if how == "before": return                        # the question never arrives
            u = socket.create_connection(("127.0.0.1", self.to), timeout=5); u.settimeout(20)
            u.sendall(h + b"\r\n\r\n" + body)
            r = b""
            while True:
                b = u.recv(65536)
                if not b: break
                r += b
            u.close()
            if how == "after": return                         # done there, the answer is lost
            if how == "half": r = r[:len(r) // 2]
            if how == "bend" and len(r) > 200: r = r[:-20] + bytes([r[-20] ^ 1]) + r[-19:]
            c.sendall(r)
        except OSError:
            pass
        finally:
            c.close()


def main_laptop(shift=True):
    app, api = make_app(shift)
    port, udp = free(), free()
    app._hub = T.Hub(app, (port,), udp)
    api.login("owner", "123456")
    return app, api, app._hub, port, udp


def second(api, port, udp, wire=None, beat=.3, real_find=True):
    """A second laptop with its own folder, linked by the 6 digits."""
    st = api.till_pair()["data"]
    keep, core.BASE_DIR = core.BASE_DIR, tempfile.mkdtemp()
    try:
        T.join(st["code"], (port,), udp, () if real_find else ("127.0.0.1",))
        l = T.Link((port,), udp, beat)
        l.home = core.BASE_DIR
        if wire:
            l.at = ("127.0.0.1", wire.port); l.udp = free(); l.ports = (wire.port,)
        else:
            l.at = ("127.0.0.1", port)
        return l
    finally:
        core.BASE_DIR = keep


def gold(app, n, w=2.0):
    s = app.store
    o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
    b = s.branches()[0]["id"]
    out = [s.add_piece(o, "خاتم", 21, w, "gram", 3000, b, title="خاتم اختبار") for _ in range(n)]
    return [p["code"] if isinstance(p, dict) else p for p in out]


def sale(code, name="عميل اختبار", **k):
    return dict({"items": [{"code": code}], "customer_name": name, "pay_method": "cash"}, **k)


# ---------------------------------------------------------------- 1. linking
app, api, hub, port, udp = main_laptop()
check("1 no second laptop: nothing listens and the screens are told nothing", hub.httpd is None and api.till_pulse()["data"] == "" and api.till_status()["data"]["devices"] == [])
other = Api(app); other.login("seller1", "123456") if app.store.one("SELECT 1 FROM users WHERE username='seller1'") else None
check("2 only the owner may link", not other.till_pair()["ok"] and not Api(app).till_pair()["ok"])
st = api.till_pair()["data"]
check("3 six digits, five minutes", re.fullmatch(r"\d{6}", st["code"]) and 290 < st["left"] <= 300, st)
box = core.BASE_DIR
core.BASE_DIR = tempfile.mkdtemp()
bad = "%06d" % ((int(st["code"]) + 1) % 10 ** 6)
def tryjoin(c):
    try: return T.join(c, (port,), udp)
    except T.GoldError as e: return str(e)
r = tryjoin(bad)
check("4 a wrong code is refused and says how many tries are left", "غلط" in r and "4" in r and not T.linked(), r)
r = [tryjoin(bad) for _ in range(4)]
check("5 five wrong codes stop it", "كثيرة" in r[-1], r[-1])
r = tryjoin(st["code"])
check("6 after that even the right code is dead", isinstance(r, str) and not T.linked() and api.till_pair_state()["data"]["st"] == "locked", r)
st = api.till_pair()["data"]; hub.code["until"] = time.time() - 1
check("7 an old code is dead", isinstance(tryjoin(st["code"]), str) and api.till_pair_state()["data"]["st"] == "over")
st = api.till_pair()["data"]
r = tryjoin(st["code"].translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")))
check("8 the right code links, Arabic digits too, and finds the main laptop by itself", isinstance(r, dict) and T.linked(), r)
check("9 the main laptop sees it was linked", api.till_pair_state()["data"]["st"] == "done" and len(api.till_status()["data"]["devices"]) == 1)
check("10 the same code never works twice", isinstance(tryjoin(st["code"]), str))
core.BASE_DIR = box
check("11 the owner is told", any("لابتوب ثاني" in n["title"] for n in app.store.q("SELECT title FROM notifications")) and any(n["kind"] == "till" for n in app.store.setting("notice_outbox", [])))
key = hub.devices[0]["key"]
raw = b"".join(open(os.path.join(dp, f), "rb").read() for dp, _, fs in os.walk(app.store.base_dir) for f in fs if f.endswith(".db"))
check("12 the key is not inside the shop's book (its copies go to Telegram)", key.encode() not in raw)
check("13 no public answer of the main laptop gives the key or the code", key not in json.dumps(api.till_status()) and "code" not in T._card("127.0.0.1", port))

# ---------------------------------------------------------------- 2. working
W = Wire(port)
L = second(api, port, udp, W).start()
check("14 nobody is signed in on it at first", not L.call("customers", [""])["ok"])
check("15 a wrong password stays out", not L.call("login", ["owner", "nope"])["ok"] and not L.call("customers", [""])["ok"])
check("16 it signs in on its own; the main one keeps its own user", L.call("login", ["owner", "123456"])["ok"] and api._uid)
api.logout()
check("17 signing out on one leaves the other in", L.call("customers", [""])["ok"] and not api.customers("")["ok"])
api.login("owner", "123456")
C = gold(app, 60)
r = L.call("create_sale", [sale(C[0])])
check("18 a sale from the second laptop is in the one book", r["ok"] and app.store.piece(C[0])["status"] == "sold", r)
r2 = api.create_sale(sale(C[1]))
check("19 one row of invoice numbers", int(r2["data"]["number"][-6:]) == int(r["data"]["number"][-6:]) + 1)
check("20 what one sold the other can't sell", not L.call("create_sale", [sale(C[1])])["ok"] and not api.create_sale(sale(C[0]))["ok"])
check("21 one shift for both", L.call("shift_current", [])["data"]["sales_n"] == api.shift_current()["data"]["sales_n"] == 2)
check("22 what belongs to the main laptop alone is refused", all(not L.call(m, a)["ok"] for m, a in (("switch_mode", ["demo"]), ("reset_demo", []), ("live_ask", []), ("till_pair", []), ("till_remove", ["x"]), ("win", ["close"]), ("update_now", []), ("sync_configure", [{}]))))
check("23 nothing outside the program's own buttons can be called", all(not L.call(m, [])["ok"] for m in ("_run", "__init__", "_s", "_server_post", "nothing", "../x", "_hubo")))
h, b = L.get("/pos/index.html")
check("24 the screens come from the main laptop", h["st"] == "ok" and b"till_link" in b and b == open(os.path.join(ROOT, "ui", "index.html"), "rb").read())
check("25 only screens, logos and photos: no other file", all(L.get(p)[0]["st"] == "none" for p in ("/etc/passwd", "/../demo.db", "/media/../demo.db", "/assets/../app.py", "/till.json", "/media/..%2fdemo.db")))
v = L.v; api.create_sale(sale(C[2])); time.sleep(1)
check("26 a sale on one is felt on the other within a second", L.v and L.v != v)

# ---------------------------------------------------------------- 3. strangers on the same Wi-Fi
def raw_post(path, body, hd={}):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5); c.request("POST", path, body, hd); r = c.getresponse(); b = r.read(); c.close(); return r.status, b
did = hub.devices[-1]["id"]
check("27 no key, no entry", raw_post("/till", b"{}")[0] == 403 and raw_post("/till", b"x" * 100, {"X-D": did, "X-R": "1", "X-A": "0" * 64})[0] == 403)
W.log.clear(); L.call("login", ["owner", "123456"]); L.call("save_customer", [{"name": "سر العميل", "phone": "777123123"}])
seen = b"".join(W.log)
check("28 a listener sees no password, no name, no function", b"123456" not in seen and "سر العميل".encode() not in seen and b"login" not in seen and b"777123123" not in seen)
q = {"op": "call", "sid": L.sid, "n": 99999, "ack": 0, "m": "create_sale", "a": [sale(C[3])], "u": "x"}
box1 = T.seal(L.key, b"q", q); hd = {"X-D": did, "X-R": "r", "X-A": T._stamp(L.key, "r", len(box1))}
n0 = app.store.one("SELECT COUNT(*) n FROM invoices")["n"]
s1 = raw_post("/till", box1, hd); s2 = [raw_post("/till", box1, hd) for _ in range(5)]
check("29 a recorded message sent again does nothing new", app.store.one("SELECT COUNT(*) n FROM invoices")["n"] == n0 + 1 and s1[0] == 200)
bent = bytearray(box1); bent[40] ^= 1
check("30 a message changed on the way is thrown away", raw_post("/till", bytes(bent), hd)[0] == 400)
o = T.seal(L.key, b"q", {"op": "open", "c": "old"})
check("31 an old «open» can't push the real laptop out", T.unseal(L.key, b"r", raw_post("/till", o, dict(hd, **{"X-A": T._stamp(L.key, "r", len(o))}))[1])[0]["st"] == "again" and L.call("features", [])["ok"])
def junk():
    for _ in range(40):
        try:
            c = socket.create_connection(("127.0.0.1", port), 2); c.sendall(os.urandom(300)); c.close()
            raw_post(random.choice(["/pair", "/till", "/x"]), os.urandom(200), {"X-D": did})
        except OSError: pass
ts = [threading.Thread(target=junk) for _ in range(6)]; [t.start() for t in ts]; ok = L.call("branches", [])["ok"]; [t.join() for t in ts]
check("32 a flood of rubbish: the second laptop goes on", ok and L.call("branches", [])["ok"])

# ---------------------------------------------------------------- 4. both at once
L2 = second(api, port, udp, beat=.4).start(); L2.call("login", ["owner", "123456"])
race = gold(app, 25); wins, errs = [], []
def go(f, code, who):
    r = f(code)
    (wins if r["ok"] else errs).append((code, who, r.get("error")))
for c in race:
    ts = [threading.Thread(target=go, args=x) for x in ((lambda k: api.create_sale(sale(k)), c, "main"), (lambda k: L.call("create_sale", [sale(k)]), c, "second"), (lambda k: L2.call("create_sale", [sale(k)]), c, "third"))]
    random.shuffle(ts); [t.start() for t in ts]; [t.join() for t in ts]
check("33 the same piece at the same instant on three: 25 pieces, 25 sales", sorted(w[0] for w in wins) == sorted(race) and len(errs) == 50, (len(wins), errs[:2]))
check("34 the refused ones say why", all(e[2] and "خطأ غير متوقع" not in e[2] for e in errs), {e[2] for e in errs})
many = gold(app, 240); parts = [many[i::6] for i in range(6)]; out = []
fs = [lambda k: api.create_sale(sale(k)), lambda k: L.call("create_sale", [sale(k)]), lambda k: L2.call("create_sale", [sale(k)])] * 2
def run(f, p):
    for c in p: out.append(f(c))
t0 = time.time(); ts = [threading.Thread(target=run, args=x) for x in zip(fs, parts)]; [t.start() for t in ts]; [t.join() for t in ts]
nums = [int(r["data"]["number"][-6:]) for r in out if r["ok"]]
check("35 240 sales from three laptops together: none lost, no number twice, no gap", len(nums) == 240 and len(set(nums)) == 240 and max(nums) - min(nums) == 239, (len(nums), [r for r in out if not r["ok"]][:2]))
print("     240 sales in %.1f s" % (time.time() - t0))
inv = app.store.one("SELECT SUM(total) t, COUNT(*) n FROM invoices WHERE kind='sale' AND status='ok'")
sh = api.shift_current()["data"]
check("36 the shift's totals are exactly the invoices", abs(sh["sales_amount"] - inv["t"]) < 1 and sh["sales_n"] == inv["n"], (sh["sales_amount"], inv))

# ---------------------------------------------------------------- 5. a bad network
def count(): return app.store.one("SELECT COUNT(*) n FROM invoices WHERE kind='sale'")["n"]
c = gold(app, 80); n0 = count()
once = {"k": 0}
def lose(how, times=1):
    once["k"] = times
    def f():
        if once["k"] > 0: once["k"] -= 1; return how
        return None
    return f
L.stopped = True; time.sleep(.8)                              # only the sale itself is on the wire now
for i, how in enumerate(("before", "after", "half", "bend")):
    W.mode = lose(how, 2); r = L.call("create_sale", [sale(c[i])])
    check("37.%d cut «%s» twice: sold exactly once, and the screen gets its invoice" % (i + 1, how), r["ok"] and count() == n0 + i + 1 and app.store.piece(c[i])["status"] == "sold", r)
W.mode = lambda: random.choice(["before", "after", "half", "bend", None, None, None])
n1 = count(); res = []
def bad(cs):
    for x in cs: res.append((x, L.call("create_sale", [sale(x)])))
ts = [threading.Thread(target=bad, args=(c[10 + i:58:4],)) for i in range(4)]; [t.start() for t in ts]; [t.join(150) for t in ts]
good = [x for x, r in res if r["ok"]]
check("38 48 sales over a terrible network: every answer is true", len(res) == 48 and count() == n1 + len(good) and all((app.store.piece(x)["status"] == "sold") == r["ok"] for x, r in res), (len(res), len(good), count() - n1))
W.mode = None; L.stopped = False; L.start(); time.sleep(1)
cash0 = app.store.one("SELECT COUNT(*) n FROM invoices WHERE kind='purchase'")["n"]
W.mode = lose("after", 3)
r = L.call("create_purchase", [{"seller_name": "بائع", "seller_phone": "777", "items": [{"type": "أسورة", "karat": 21, "weight": 3, "gram_price": 50000, "category": "scrap"}], "customer_name": "بائع", "customer_phone": "777000111"}])
W.mode = None
check("39 buying gold with three lost answers: one voucher", app.store.one("SELECT COUNT(*) n FROM invoices WHERE kind='purchase'")["n"] == cash0 + (1 if r["ok"] else 0) and r["ok"], r)
W.mode = "before"; keep = T.LATE; T.LATE = 2
box2 = {}
t = threading.Thread(target=lambda: box2.update(r=L.call("create_sale", [sale(c[70])]))); t.start(); time.sleep(4.5)
check("40 while it is cut the screen knows it", L.state in ("down", "search") and t.is_alive(), L.state)
q0 = time.time(); rr = L.call("customers", [""])
check("41 looking at something while cut: a clear answer, no waiting for ever", not rr["ok"] and time.time() - q0 < 8 and "انقطع" in rr["error"], rr)
W.mode = None; t.join(15); T.LATE = keep
check("42 the network came back too late: not sold behind the employee's back, and he is told", not box2["r"]["ok"] and "ما انحفظت" in box2["r"]["error"] and app.store.piece(c[70])["status"] == "available", box2)
def up(l, sec=8):
    end = time.time() + sec
    while time.time() < end and l.state != "up": time.sleep(.1)
    return l.state == "up"
check("43 it goes on by itself, still signed in", up(L) and L.call("create_sale", [sale(c[70])])["ok"])
slow = Api.print_label
def long(self, *a): time.sleep(9); return {"ok": True, "data": "printed"}
Api.print_label = long; T._TILL_API and None
t0 = time.time(); r = L.call("print_label", [c[71]]); Api.print_label = slow
check("44 something slow (nine seconds) is waited for, not repeated", r == {"ok": True, "data": "printed"} and time.time() - t0 > 8.5, r)
big = "data:image/jpeg;base64," + "A" * 9_000_000
seen_len = {}
Api.echo_len = lambda self, x: {"ok": True, "data": len(x)}
check("45 a big photo goes through whole", L.call("echo_len", [big])["data"] == len(big))
del Api.echo_len

# ---------------------------------------------------------------- 6. the count, the price, the shift
check("46 the count starts on one", L.call("stocktake_start", [None])["ok"] and L.call("count_hold", [])["data"] == "")
tid = app.store.one("SELECT id FROM stocktakes WHERE status='open'")["id"]
check("47 the other is told where it is open", api.count_hold()["data"] == "اللابتوب الثاني" and not api.stocktake_close(tid)["ok"])
check("48 while counting neither can sell", not api.create_sale(sale(c[72]))["ok"] and not L.call("create_sale", [sale(c[72])])["ok"])
left = [p["code"] for p in app.store.q("SELECT code FROM pieces WHERE status='available'")]
ts = [threading.Thread(target=lambda k=k: L.call("stocktake_add", [tid, [{"code": x} for x in k]])) for k in (left[::2], left[1::2], left[:20])]; [t.start() for t in ts]; [t.join() for t in ts]
check("49 the main one can take it over with nothing lost", api.count_hold(True)["data"] == "" and L.call("count_hold", [])["data"] == "اللابتوب الرئيسي" and len(api.stocktake_board(tid)["data"]["scanned"]) == len(left))
r = api.stocktake_close(tid)
check("50 and close it complete", r["ok"] and (r["data"]["result"] if isinstance(r["data"]["result"], dict) else json.loads(r["data"]["result"]))["found_n"] == len(left))
exp = app.store.one("SELECT 1 x") and L.call("shift_close", [0, "", "wrong"])
check("51 closing the shift still needs the manager's password", not exp["ok"])
check("52 closed from the second, closed on the main", L.call("shift_close", [0, "", "123456"])["ok"] and api.shift_current()["data"] is None)
time.sleep(1.2); L.call("shift_open", [1000, "123456"]); r53 = api.shift_open(1000, "123456")
check("53 opening from both opens one", app.store.one("SELECT COUNT(*) n FROM shifts WHERE closed_at IS NULL")["n"] == 1)
p = app.store.current_prices()
api.set_prices({"k21_sell": p["k21_sell"] + 500, "k21_buy": p["k21_buy"] + 500})
r = L.call("create_sale", [sale(c[73], seen=p["k21_sell"])])
check("54 the price changed a moment ago on the other laptop: no invoice with a surprise amount", not r["ok"] and "تغيّر" in r["error"], r)
check("55 with the new price it goes", L.call("create_sale", [sale(c[73], seen=p["k21_sell"] + 500)])["ok"], L.call("till_lock", []))

# ---------------------------------------------------------------- 7. removed
api.till_remove(did); time.sleep(2.5)
r = L.call("create_sale", [sale(c[74])])
check("56 unlinked by the owner: it can do nothing from that moment", not r["ok"] and L.state == "removed" and app.store.piece(c[74])["status"] == "available", (L.state, r))
check("57 the others go on", L2.call("create_sale", [sale(c[74])])["ok"])
app.store.db.execute("UPDATE users SET active=1"); store = app.store
app.store = core.Store("demo", tempfile.mkdtemp()); r = L2.call("customers", [""]); app.store = store
check("58 another book opened on the main laptop: nobody stays signed in", not r["ok"], r)
L.stopped = L2.stopped = True

# ---------------------------------------------------------------- 8. the main program dies and comes back (real processes)
home = tempfile.mkdtemp(); port, udp = free(), free()
CHILD = r'''
import sys, os, json, time, threading
sys.path[:0] = [%r, %r]
import core; core.BASE_DIR = %r
import till_link as T
from app import App, Api
from agent import SalesAgent
import ops
app = App.__new__(App); app.lock = threading.RLock(); app.server = None; app._sync = None; app.analytics = None; app.base_logo = ""
app.store = core.Store("demo", core.BASE_DIR); app.agent = SalesAgent(app.store, app.lock, None)
o = app.store.one("SELECT id FROM users WHERE username='owner'")["id"]
if not ops.current_shift(app.store, o): ops.open_shift(app.store, o, 0, "123456")
if sys.argv[1] == "slow":                      # the book is saved, the answer not yet: killed exactly there
    f = Api.create_sale
    def g(self, d):
        r = f(self, d); open(os.path.join(core.BASE_DIR, "sold"), "w").close(); time.sleep(30); return r
    Api.create_sale = g
app._hub = T.Hub(app, (%d,), %d)
api = Api(app); api.login("owner", "123456")
print(json.dumps({"code": api.till_pair()["data"]["code"] if sys.argv[1] == "first" else ""}), flush=True)
time.sleep(600)
''' % (ROOT, os.path.join(ROOT, "tests"), home, port, udp)
def boot(how):
    pr = subprocess.Popen([sys.executable, "-c", CHILD, how], stdout=subprocess.PIPE, text=True)
    for line in pr.stdout:
        if line.startswith("{"): return pr, json.loads(line)
pr, d = boot("first")
keep, core.BASE_DIR = core.BASE_DIR, tempfile.mkdtemp()
T.join(d["code"], (port,), udp); K = T.Link((port,), udp, .3).start(); core.BASE_DIR = keep
K.call("login", ["owner", "123456"])
pcs = [p["code"] for p in K.call("list_pieces", ["available", "", ""])["data"]]
r = K.call("create_sale", [sale(pcs[0])]); e0 = K.epoch
check("59 a sale to a main program in another process", r["ok"], r)
pr.kill(); pr.wait(); time.sleep(3)
check("60 the main program closed: known", K.state == "down", K.state)
box3 = {}; t = threading.Thread(target=lambda: box3.update(r=K.call("create_sale", [sale(pcs[1])]))); t.start(); time.sleep(1)
pr, _ = boot("again"); t.join(40); up(K)
check("61 opened again: back by itself, and the waiting sale is told truly it was not saved", K.state == "up" and K.epoch > e0 and not box3["r"]["ok"], (K.state, box3))
check("62 everyone signs in again", not K.call("customers", [""])["ok"] and K.call("login", ["owner", "123456"])["ok"])
check("63 that piece is still for sale", [p for p in K.call("list_pieces", ["available", "", ""])["data"] if p["code"] == pcs[1]] and K.call("create_sale", [sale(pcs[1])])["ok"])
pr.kill(); pr.wait(); pr, _ = boot("slow"); time.sleep(2); K.call("login", ["owner", "123456"])
box4 = {}; t = threading.Thread(target=lambda: box4.update(r=K.call("create_sale", [sale(pcs[2])]))); t.start()
for _ in range(100):
    if os.path.exists(os.path.join(home, "sold")): break
    time.sleep(.1)
pr.kill(); pr.wait(); pr, _ = boot("again"); t.join(40)
check("64 killed between saving and answering: never «not saved», he is told to look before repeating", not box4["r"]["ok"] and "راجع" in box4["r"]["error"], box4)
K.call("login", ["owner", "123456"])
check("65 and repeating it can't sell it twice", not K.call("create_sale", [sale(pcs[2])])["ok"])
port2 = free(); W2 = Wire(port); K.at = ("127.0.0.1", port2)
time.sleep(5)
check("66 the main laptop got another address from the router: found again by itself", K.state == "up" and K.at[1] == port, (K.state, K.at))
K.stopped = True; pr.kill()

# ---------------------------------------------------------------- 9. small things
cmd = T.firewall_cmd(r"C:\Program Files\Gamal\GamalAlmshrqi.exe")
check("67 the Windows permission: old block removed first, the shop's own network only", cmd.index("delete") < cmd.index("add rule") and "remoteip=localsubnet" in cmd and cmd.count(r'program="C:\Program Files\Gamal\GamalAlmshrqi.exe"') == 2)
check("68 a sale, a payment, a print are kept in the journal; looking is not", not any(T.READS.match(m) for m in ("create_sale", "create_purchase", "debt_pay", "void_invoice", "card_topup", "shift_close", "supplier_tx", "set_prices", "print_label", "save_settings", "assistant_do", "web_order_act", "card_issue", "add_piece", "stocktake_add", "close_day")) and all(T.READS.match(m) for m in ("info", "list_pieces", "till_lock", "shift_current", "piece", "customers")))
d = tempfile.mkdtemp(); keep, core.BASE_DIR = core.BASE_DIR, d
check("69 a computer that was never linked starts as always", not T.linked())
open(os.path.join(d, "second.json"), "w").write("{broken")
check("70 a damaged link file never stops the program", not T.linked()); core.BASE_DIR = keep
# the second laptop's own start, with the window library played by a stand-in
import types
core.BASE_DIR = tempfile.mkdtemp(); T._write(T.second_file(), {"main": "m", "main_name": "الرئيسي", "id": "d", "key": "11" * 32, "ip": "127.0.0.1", "port": free()})
wv = types.ModuleType("webview"); got = {}
class Ev:
    def __iadd__(self, f): return self
def create_window(title, url, js_api=None, **k):
    got.update(url=url, api=js_api, k=k); w = types.SimpleNamespace(events=types.SimpleNamespace(shown=Ev())); return w
wv.create_window, wv.start = create_window, lambda debug=False: None
sys.modules["webview"] = wv
import app as program, pos_update, urllib.request, inspect
starts = []; pos_update.Updater.start = lambda self: (starts.append(self._cfg()), self)[1]
program.main()
page = urllib.request.urlopen(got["url"], timeout=5).read().decode()
check("71 a linked laptop opens the waiting page, with no book of its own", "tl_state" in page and not [f for f in os.listdir(core.BASE_DIR) if f.endswith(".db")] and got["k"]["frameless"])
check("72 its updates come from the shop's site, without the shop's key", starts == [(core.SITE_DEFAULT, "")], starts)
names = [n for n in dir(got["api"]) if not n.startswith("_")]
check("73 the window sees only plain functions", all(inspect.ismethod(getattr(got["api"], n)) for n in names) and set(T.SecondApi._LOCAL) <= set(names), names)
real = {n for n in dir(Api) if not n.startswith("_") and callable(getattr(Api, n))}
check("74 every name kept local is a real button of the program", set(T.SecondApi._LOCAL) - {"till_unlink"} <= real, set(T.SecondApi._LOCAL) - real)
# two papers at the same moment: the second waits its turn
a2, p2 = make_app(); a2._hub = types.SimpleNamespace(on=lambda: True); Api._print_gate.acquire()
threading.Timer(1, Api._print_gate.release).start(); t0 = time.time()
check("75 two laptops print together: the second paper waits, it is not lost", p2._gate() and time.time() - t0 > .8); Api._print_gate.release()
a2._hub = None; Api._print_gate.acquire(); check("76 with one laptop a double press while printing is still dropped", not p2._gate()); Api._print_gate.release()
check("77 WhatsApp opens on the laptop that asked, and only WhatsApp", not got["api"].open_url("https://evil.example")["ok"] and not got["api"].open_url("https://wa.me.evil.example/")["ok"])
print("%d/%d passed" % (OK, N), flush=True)
os._exit(0 if OK == N else 1)
