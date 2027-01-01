"""A whole month of the shop on the new accounts, one day after another: the owner on the laptop, the accountant and five sellers on their phones, every function of the
program, drawers opened and closed every day, cut lines, presses sent twice, and mistakes put right. Beside it a second accountant (class Paper) keeps his own sums by hand,
from what people did and nothing else; at every day's end the two must say the same: money in each place and currency, gold by weight, every debt, every supplier.
DAYS=30 SEED=7 python3 tests/month_test.py"""
import datetime as _d
STEP = [0.0]
_RD, _RT = _d.date, _d.datetime
STEP[0] = (_RT.combine(_RD.today(), _d.time(9)) - _RT.now()).total_seconds()      # the shop opens at nine
class _T(_RT):
    @classmethod
    def now(cls, tz=None): x = _RT.now(tz) + _d.timedelta(seconds=STEP[0]); return cls(x.year, x.month, x.day, x.hour, x.minute, x.second, x.microsecond, x.tzinfo)
class _D(_RD):
    @classmethod
    def today(cls): x = _T.now(); return cls(x.year, x.month, x.day)
_d.datetime, _d.date = _T, _D
import collections, json, os, random, sqlite3, sys, tempfile, threading, time, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]; os.environ["HOME"] = tempfile.mkdtemp()
import book, core, desk, ledger, ops, pos_sync, sheet, sync_client
import holdings; holdings.is_open = lambda *a: True      # the safe's password is holdings_test.py's work
from core import GoldError
from pos_harness import make_app
from till_ui_help import free
from web import Server, LIMITS
DAYS, R = int(os.environ.get("DAYS") or 30), random.Random(int(os.environ.get("SEED") or 7))
OK = N = 0; BAD = []; DONE, NO = collections.Counter(), collections.Counter(); T_ = collections.defaultdict(list)


def check(name, cond, note="", loud=False):
    global OK, N
    N += 1; OK += bool(cond)
    if not cond: BAD.append(name)
    if loud or not cond: print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  << %s" % (str(note)[:1200],)), flush=True)


for k in ("desk", "desk_in", "api", "static"): LIMITS[k] = (10 ** 6, 60)
site, _ = make_app(False); site.server = Server(site, free(), "127.0.0.1"); site.server.start(); S = site.store; URL = "http://127.0.0.1:%d" % site.server.port
KEY = pos_sync.keys(S, S.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
app, api = make_app(True); s = app.store; app._sync = None; sync_client.configure(s, URL, KEY, "A"); br = s.branches()[0]["id"]; o = s.one("SELECT id FROM users WHERE username='owner'")["id"]
for q in (s, S): q.db.execute("UPDATE pieces SET status='inactive'"); q.db.commit()
s._quiet = S._quiet = True; api.login("owner", "123456")
SEL = ["سامي", "علي", "وليد", "ماجد", "هاني"]; UN = {n: "u%d" % i for i, n in enumerate(SEL)}
for n in SEL: s.create_user(UN[n], n, "seller", "123456", br)
s.create_user("acc", "المحاسب", "accountant", "12345678", br); UN["المحاسب"] = "acc"
U = {n: s.one("SELECT id FROM users WHERE username=?", (u,))["id"] for n, u in UN.items()}
KIND = ["خاتم", "أسورة", "سلسلة", "حلق", "عقد"]
CUR = ("YER", "SAR", "USD"); REF, BUY = 300000, 290000; RATE = {"YER": 1, "SAR": 420, "USD": 1600}


def go(n=3):
    for _ in range(n): sync_client.run_once(s, lock=app.lock)


def piece():
    w = round(R.uniform(2, 24), 2); c = s.add_piece(o, R.choice(KIND), 21, w, "gram", 0, br, title="%s %d" % (R.choice(KIND), R.randint(1, 999)), origin=R.choice(core.ORIGINS))["code"]; return c, w


class Paper:
    """The second accountant: his own sums."""
    def __init__(self):
        self.m = collections.defaultdict(float); self.shelf, self.out, self.debt, self.bal, self.sold = {}, {}, {}, collections.defaultdict(float), {}
        self.ext, self.plg, self.sup, self.gone = {}, {}, collections.defaultdict(float), []
        self.day = collections.defaultdict(float)
    def add(self, place, cur, x): self.m[(place, cur)] = round(self.m[(place, cur)] + x, 3)
P = Paper()
for _ in range(160): c, w = piece(); P.shelf[c] = w
def up():
    for _ in range(400):
        if all(S.one("SELECT 1 FROM pieces WHERE code=?", (c,)) for c in P.shelf): return
        go(1)
assert api.desk_do("on")["ok"]; go(6); up(); assert api.shift_close(ops.current_shift(s, o)["expected_now"], "", "123456")["ok"]
OPEN = {("safe", "YER"): 60e6, ("safe", "SAR"): 20000, ("safe", "USD"): 8000, ("kur", "YER"): 5e6, ("srf", "YER"): 4e6, ("scrap", "g21"): 300, ("cuts", "g21"): 40, ("links", "g21"): 10}
r = api.book_do("golive", {"price": REF, "buy": BUY, "usd": 1600, "sar": 420, "open": {"%s:%s" % k: v for k, v in OPEN.items()}}); assert r["ok"], r; go()
for k, v in OPEN.items(): P.m[k] = float(v)
for q in (s, S): q.mode = 'live'; book.ensure(q); q.mode = 'demo'           # the real book's own guard: nothing is ever deleted, all month
SH = {}; LAST = []


def ph(n, m, d=None, twice=None):
    """A press on n's phone. Now and then the same press arrives twice or three times, sometimes at once, as on a bad line: one answer, done once."""
    u = uuid.uuid4().hex; t0 = time.perf_counter()
    def one():
        try: return "ok", desk.act(site, U[n], m, d or {}, u)
        except GoldError as e: return "no", str(e)
    x = one(); T_[m].append(time.perf_counter() - t0)
    if x[0] == "ok" and (twice or R.random() < .12):
        res = []; T = [threading.Thread(target=lambda: res.append(one())) for _ in range(2)]; [t.start() for t in T]; [t.join() for t in T]; check("the same press again gives the same answer", all(y == x for y in res), (m, x, res)); DONE["ضغطة وصلت مرتين، انحسبت مرة"] += 1
    return x


def lap(m, *a):
    t0 = time.perf_counter(); r = getattr(api, m)(*a); T_["lap " + m].append(time.perf_counter() - t0); return ("ok", r.get("data")) if r.get("ok") else ("no", r.get("error"))


def bk(m, d=None): return lap("book_do", m, d or {})
def drawer(n): return "d:" + SH[n]
def pays(total, out=False, who=None):
    """A way of paying `total` rials: [rows], [change], {(place, cur): amount}."""
    k, rows, ch, mv = R.random(), [], [], collections.defaultdict(float); dr = drawer(who)
    def row(m, c, a): rows.append({"m": m, "cur": c, "amt": a}); mv[(dr if m == "cash" else m, c)] += a
    if k < .5: row("cash", "YER", total)
    elif k < .65: row("kur", "YER", total)
    elif k < .75: row("srf", "YER", total)
    elif k < .87 and total > 200000: a = round(total * .4); row("cash", "YER", a); row("kur", "YER", total - a)
    elif k < .94 and not out: a = int(total / RATE["SAR"]) + 50; row("cash", "SAR", a); b = round(a * RATE["SAR"] - total); ch.append({"m": "cash", "cur": "YER", "amt": b}); mv[(dr, "YER")] -= b
    elif not out: a = int(total / RATE["USD"]) + 10; row("cash", "USD", a); b = round(a * RATE["USD"] - total); ch.append({"m": "cash", "cur": "YER", "amt": b}); mv[(dr, "YER")] -= b
    else: row("cash", "YER", total)
    return rows, ch, mv


def have(mv, out=False): return all(P.m[k] + (-v if out else v) >= 0 for k, v in mv.items() if (v > 0) == out or v < 0)
CUST = [("عميل %d" % i, "7700%05d" % i) for i in range(1, 41)]


def sale(n, laptop=False, **force):
    """A sale of some kind, by a seller's phone or the laptop."""
    L = [c for c in P.shelf if c not in P.out]
    if len(L) < 8: return
    cs = R.sample(L, 1 if R.random() < .75 else 2); rz = {c: 0 for c in cs}; cu = ("عميل", "") if R.random() < .4 else R.choice(CUST)
    if R.random() < .15: c = cs[0]; rz[c] = R.choice([.5, 1, -.5, -1]); rz[c] = rz[c] if P.shelf[c] > 3 and P.m[("cuts", "g21")] > 2 else 0
    w = sum(round(P.shelf[c] + rz[c], 3) for c in cs); gp = REF + R.randint(-60, 60) * 1000; price = round(w * gp); total = price; items = [{"code": c, "rz": rz[c]} for c in cs]; scrap = 0
    if R.random() < .12: g, a = R.choice([1, 2.5, 4]), 0; a = round(g * 288000); items.append({"scrap": {"name": "كسر", "weight": g, "amount": a, "origin": R.choice(core.ORIGINS)}}); total += a; scrap -= g
    tr = []
    if R.random() < .1: g = R.choice([1, 2, 3.5]); tr = [{"karat": 21, "weight": g}]; total -= round(g * BUY); scrap += g
    if scrap < 0 and P.m[("scrap", "g21")] + scrap < 0 or total <= 0: return
    d = {"name": cu[0], "phone": cu[1], "items": items, "price": price, "trade": tr}; credit = 0; bal = 0
    if cu[1] and P.bal[(cu[1], "YER")] > 0 and R.random() < .6: bal = min(P.bal[(cu[1], "YER")], total); d["bal"] = [{"cur": "YER", "amt": bal}]
    if cu[1] and not bal and R.random() < .45: paid = round(total * R.choice([0, .2, .5])); credit = total - paid; d.update(credit=True, days=R.choice([0, 5, 20])); rows, ch, mv = pays(paid, who=n) if paid else ([], [], {}); 
    else: rows, ch, mv = pays(total - bal, who=n) if total - bal > 0 else ([], [], {})
    if credit and ch: rows, ch, mv = [{"m": "cash", "cur": "YER", "amt": paid}], [], {(drawer(n), "YER"): paid}
    if not have(mv): return
    d.update(pays=rows, change=ch)
    if laptop: r = lap("create_sale", {"items": [{"code": i["code"], "resize": i["rz"]} if "code" in i else i for i in items], "price": price, "pays": rows, "change": ch, "bal": d.get("bal") or [], "credit": bool(credit), "days": d.get("days"), "phone": cu[1], "customer_name": cu[0], "customer_phone": cu[1], "trade_in": tr or None, "sure": True})
    else: r = ph(n, "sale", d)
    if r[0] != "ok": return check("a sound sale is accepted", False, (r, d))
    no = r[1]["number"]; cash = {}
    for k, v in mv.items(): P.add(k[0], k[1], v)
    for c in cs: P.sold[c] = [no, round(P.shelf.pop(c) + rz[c], 3)]; P.add("cuts", "g21", -rz[c])
    P.add("scrap", "g21", scrap)
    if bal: P.bal[(cu[1], "YER")] -= bal
    if credit: P.debt[no] = [credit, cu]
    P.day["sales"] += total; P.day["n"] += 1; LAST.append((no, n, cs, rz, scrap, dict(mv), credit, bal, cu, total, price)); DONE["بيع"] += 1
    for k, v in (("بيع آجل", credit), ("كسر في الفاتورة أو ذهب قديم", scrap or tr), ("تطويل أو تقصير مع البيع", any(rz.values())), ("من رصيد العميل", bal), ("دفع بعملة ثانية والباقي يرجع له", ch), ("دفع مقسّم", len(rows) > 1)): DONE[k] += bool(v)
    return no


def wrong(n):
    """What must be refused, and must leave nothing behind."""
    L = [c for c in P.shelf if c not in P.out]; c = R.choice(L); w = P.shelf[c]; k = R.randint(0, 7); D = {"name": "عميل", "phone": "", "items": [{"code": c}], "price": round(w * REF), "pays": [{"m": "cash", "cur": "YER", "amt": round(w * REF)}]}
    if k == 0: r, t = ph(n, "sale", dict(D, price=round(w * REF * 10), pays=[])), "صفر زايد"
    elif k == 1: r, t = ph(n, "sale", dict(D, price=round(w * REF / 10), pays=[{"m": "cash", "cur": "YER", "amt": round(w * REF / 10)}])), "مبلغ ناقص صفر"
    elif k == 2: r, t = ph(n, "sale", dict(D, pays=[{"m": "cash", "cur": "YER", "amt": round(w * REF * .8)}])), "المدفوع ناقص بدون آجل"
    elif k == 3 and P.sold: r, t = ph(n, "sale", dict(D, items=[{"code": R.choice(list(P.sold))}])), "قطعة مباعة"
    elif k == 4: r, t = ph(n, "buy", {"name": "بائع", "items": [{"weight": 900, "gram": BUY}], "pays": [{"m": "cash", "cur": "YER", "amt": 900 * BUY}]}), "شراء والدرج ما يكفي"
    elif k == 5: r, t = ph(n, "bk_sup_pay", {"sup": "x", "what": "m", "pays": [{"m": "cash", "cur": "YER", "amt": 5}]}), "بائع يدفع لمورد"
    elif k == 6: r, t = ph(n, "bk_short", {"code": c, "cut": 1, "w1": w}), "أوزان ما تتطابق"
    else: r, t = ph(n, "sale", dict(D, name="")), "بدون اسم العميل"
    check("refused: " + t, r[0] == "no", r); NO[t] += 1


def act(n):
    """One thing a seller does, of everything his page can do."""
    k = R.random(); dr = drawer(n); boss = n == "المحاسب"
    if k < .5: return sale(n)
    if k < .56: return wrong(n)
    if k < .66:                                                         # buying, with an advance when the drawer is short
        g = R.choice([3, 5.5, 8, 12]); t = round(g * BUY); rows, _, mv = pays(t, True, n)
        if not have(mv, True):
            short = round(-min(P.m[(dr, "YER")] - mv.get((dr, "YER"), 0), 0))
            if not short or P.m[("safe", "YER")] < short + 1e6: return
            a = ph(n, "bk_ask", {"what": "adv", "amt": short}); go(1); who = R.choice(["owner", "acc"])
            x = [bk("ans", {"id": a[1]["id"], "ok": True}), ph("المحاسب", "bk_ans", {"id": a[1]["id"], "ok": True})] if who == "owner" else [ph("المحاسب", "bk_ans", {"id": a[1]["id"], "ok": True})]
            go(2); P.add("safe", "YER", -short); P.add(dr, "YER", short); P.add("adv:" + U[n], "YER", short); DONE["سلفة بموافقة"] += 1
        r = ph(n, "buy", {"name": "بائع ذهب", "items": [{"weight": g, "gram": BUY, "org": R.choice(core.ORIGINS)}], "pays": rows}); check("a sound purchase is accepted", r[0] == "ok", (r, rows, mv))
        if r[0] == "ok":
            for k_, v in mv.items(): P.add(k_[0], k_[1], -v)
            P.add("scrap", "g21", g); DONE["شراء ذهب"] += 1
    elif k < .74 and P.debt:
        no = R.choice(list(P.debt)); left, cu = P.debt[no]; a = left if R.random() < .5 else max(1000, round(left * .4)); rows, _, mv = pays(a, True, n); r = ph(n, "bk_debt_pay", {"no": no, "pays": rows}); check("a debt is paid on its own invoice", r[0] == "ok" and abs(r[1]["left"] - (left - a)) < 1, (r, left, a))
        for k_, v in mv.items(): P.add(k_[0], k_[1], v)
        P.debt[no][0] = left - a; DONE["سداد دين"] += 1
        if P.debt[no][0] <= 0:
            P.debt.pop(no)
            for i in [i for i, x in P.plg.items() if x[0] == no]: r = ph(n, "bk_pledge_out", {"id": i}); check("its pledge goes back", r[0] == "ok", r); P.add("plg", "g21", -P.plg.pop(i)[1]); DONE["تسليم رهن بعد السداد"] += 1
    elif k < .77 and P.debt:
        no = R.choice(list(P.debt)); g = R.choice([5, 9.5]); r = ph(n, "bk_pledge", {"no": no, "what": "أسورة", "g": g, "days": 10}); check("a pledge", r[0] == "ok", r); P.plg[r[1]["id"]] = [no, g]; P.add("plg", "g21", g); DONE["رهن"] += 1; r = ph(n, "bk_pledge_out", {"id": r[1]["id"]}); check("not given back before the debt is paid", r[0] == "no"); NO["تسليم رهن قبل السداد"] += 1
    elif k < .80:
        cu, a = R.choice(CUST), R.choice([100000, 350000, 1000000]); r = ph(n, "bk_cust_in", {"name": cu[0], "phone": cu[1], "pays": [{"m": "cash", "cur": "YER", "amt": a}]}); check("a deposit", r[0] == "ok", r); P.add(dr, "YER", a); P.bal[(cu[1], "YER")] += a; DONE["إيداع في رصيد عميل"] += 1
    elif k < .84:
        a = R.choice([2000, 5000, 15000])
        if P.m[(dr, "YER")] >= a: r = ph(n, "bk_exp", {"cat": R.choice([c for c in book.CATS if "موظف" not in c and c != "أخرى"]), "pays": [{"m": "cash", "cur": "YER", "amt": a}]}); check("an expense", r[0] == "ok", r); P.add(dr, "YER", -a); DONE["مصروف"] += 1; P.day["exp"] += a
    elif k < .89:                                                       # weights
        L = [c for c in P.shelf if c not in P.out and P.shelf[c] > 5]; a, b = R.sample(L, 2); q = R.random()
        if q < .5: g = R.choice([.5, 1, 1.5]); r = ph(n, "bk_short", {"code": a, "cut": g, "w1": round(P.shelf[a] - g, 3)}); check("shorter", r[0] == "ok", r); P.shelf[a] = round(P.shelf[a] - g, 3); P.add("cuts", "g21", g); DONE["تقصير"] += 1
        else:
            g, h = R.choice([.5, 1]), R.choice([.5, 1]); src = [{"t": "piece", "code": b, "g": g, "w1": round(P.shelf[b] - g, 3)}]; c = R.random()
            if c < .5 and P.m[("cuts", "g21")] > 3: src.append({"t": "cuts", "g": h})
            elif P.m[("links", "g21")] > 2: src.append({"t": "links", "g": h})
            else: h = 0
            r = ph(n, "bk_long", {"code": a, "src": src}); check("longer", r[0] == "ok", r); P.shelf[b] = round(P.shelf[b] - g, 3); P.shelf[a] = round(P.shelf[a] + g + h, 3); DONE["تطويل من أكثر من مصدر"] += 1
            if h: P.add(src[1]["t"], "g21", -h)
    elif k < .95: return ext(n)
    elif len(SH) > 2:                                                   # money from one drawer to another, or to the safe
        cur, a = "YER", R.choice([10000, 50000]); to = R.choice([x for x in SH if x not in (n, "المحل")] + [""])
        if P.m[(dr, cur)] < a: return
        r = ph(n, "give", {"to": SH[to] if to else "", "amount": a, "cur": cur}); check("money is handed over", r[0] == "ok", r); m = S.one("SELECT id FROM desk_moves WHERE state='wait' ORDER BY ts DESC, rowid DESC LIMIT 1")["id"]; yes = R.random() < .85
        if to: r = ph(to, "take", {"id": m, "ok": yes})
        else: go(2); r = lap("desk_do", "take", {"id": m, "ok": yes}); go(1)
        check("and received", r[0] == "ok", r)
        if yes: P.add(dr, cur, -a); P.add(drawer(to) if to else "safe", cur, a)
        DONE["تسليم مبلغ بين الأدراج"] += 1


def ext(n):
    """Outside shops, both ways, item by item."""
    op = [i for i, x in P.ext.items() if x["g"] > 0 or x["m"] > 0]; q = R.random()
    if q < .45 or not op:
        way, what, g, mk, e = R.choice(["in", "out"]), R.choice(["piece", "piece", "link", "scrap"]), R.choice([2, 4, 6.5]), R.choice([5000, 20000]), R.choice(EXT); d = {"shop": e, "dir": way, "what": what, "g": g, "mk": mk, "name": "خاتم خارجي"}; c = ""
        if way == "out" and what == "piece": c = R.choice([c for c in P.shelf if c not in P.out]); d["code"] = c; g = P.shelf[c]
        if way == "out" and what != "piece" and P.m[("links" if what == "link" else "scrap", "g21")] < g: return
        r = ph(n, "bk_ext_new", d); check("an outside shop's item", r[0] == "ok", r); P.ext[r[1]["id"]] = {"way": way, "what": what, "g": g, "mk": mk, "m": mk, "code": c, "sold": False, "part": False}; DONE["معلقة مع محل خارجي"] += 1
        if c: P.out[c] = 1; r = ph(n, "sale", {"name": "عميل", "items": [{"code": c}], "price": round(g * REF), "pays": [{"m": "cash", "cur": "YER", "amt": round(g * REF)}]}); check("a lent piece can't be sold", r[0] == "no"); NO["بيع قطعة معارة"] += 1
        elif what != "piece": P.add("links" if what == "link" else "scrap", "g21", g if way == "in" else -g)
        return
    i = R.choice(op); x = P.ext[i]; sg = 1 if x["way"] == "in" else -1
    if x["way"] == "in" and x["what"] == "piece" and not x["sold"] and not x["part"] and R.random() < .5:
        t = round(x["g"] * 305000); r = ph(n, "sale", {"name": "عميل", "items": [{"ext": i, "amount": t}], "pays": [{"m": "cash", "cur": "YER", "amt": t}]}); check("an outside piece is sold", r[0] == "ok", r); P.add(drawer(n), "YER", t); x["sold"] = True; DONE["بيع قطعة من محل خارجي"] += 1; return
    how = R.choice((["back"] if not x["sold"] and not x["part"] else []) + (["scrap", "gold"] if x["g"] > 0 else []) + (["mk"] if x["m"] > 0 else [])); d = {"id": i, "how": how}; a = 0
    if how == "scrap" and sg > 0 and P.m[("scrap", "g21")] < x["g"]: return
    if how in ("gold", "mk"):
        a = round(x["g"] * 290000) if how == "gold" else x["m"]
        if sg > 0 and P.m[("safe", "YER")] < a + 1e6: return
        d["pays"] = [{"m": "cash", "cur": "YER", "amt": a, "src": "safe"}]
    if how == "back" and sg < 0 and x["what"] != "piece": pass
    if how == "back" and sg > 0 and x["what"] != "piece" and P.m[("links" if x["what"] == "link" else "scrap", "g21")] < x["g"]: return
    go(2); r = bk("ext_set", d); check("settled: " + how, r[0] == "ok", (r, x)); DONE["تسوية مع محل خارجي"] += 1; x["part"] = True; go(1)
    if a: P.add("safe", "YER", -sg * a)
    if how == "back":
        if x["what"] != "piece": P.add("links" if x["what"] == "link" else "scrap", "g21", -sg * x["g"])
        if x["code"]: P.out.pop(x["code"])
        x["g"] = x["m"] = 0
    elif how == "mk": x["m"] = 0
    else:
        if how == "scrap": P.add("scrap", "g21", -sg * x["g"])
        x["g"] = 0
        if x["code"]: P.out.pop(x["code"]); P.shelf.pop(x["code"])


def office(day):
    """The owner on the laptop."""
    dr = drawer("المحل")
    for _ in range(R.randint(1, 3)): sale("المحل", True)
    if day % 2 == 0:
        g, mk = R.choice([20, 35]), R.choice([90000, 150000]); md = "gold"; v = round(g * 285000) if md == "buy" else 0; r = bk("sup_in", {"sup": SUP, "mode": md, "g": g, "mk": mk, "val": v}); check("goods from a supplier", r[0] == "ok", r); P.sup["m"] += mk; P.sup["v" if v else "g"] += v or g; DONE["استلام من مورد"] += 1
        for _ in range(4): c, w = piece(); P.shelf[c] = w; DONE["إضافة قطعة"] += 1
    if day % 3 == 0 and P.sup["g"] > 0 and P.m[("scrap", "g21")] > 30: g = min(P.sup["g"], 25); r = bk("sup_scrap", {"sup": SUP, "g": g}); check("scrap to a supplier", r[0] == "ok", r); P.sup["g"] -= g; P.add("scrap", "g21", -g); DONE["كسر لمورد"] += 1
    if P.sup["g"] > 5 and R.random() < .6 and P.m[("kur", "YER")] > 5e6:
        r = bk("sup_pay", {"sup": SUP, "what": "g", "gp": 290000, "pays": [{"m": "kur", "cur": "YER", "amt": 1450000}]}); check("gold paid for by a transfer, at the day's price", r[0] == "ok", r); P.sup["g"] = round(P.sup["g"] - 5, 3); P.add("kur", "YER", -1450000)
    for w in ("m", "v"):
        a = min(P.sup[w], 4000000)
        if R.random() < .4 and a > 1000 and P.m[("safe", "YER")] > a + 2e6 and P.m[(dr, "YER")] > 2000 + 1000: r = bk("sup_pay", {"sup": SUP, "what": w, "pays": [{"m": "cash", "cur": "YER", "amt": a - 1000, "src": "safe"}, {"m": "cash", "cur": "YER", "amt": 1000}]}); check("a supplier is paid from two places", r[0] == "ok", r); P.sup[w] -= a; P.add("safe", "YER", 1000 - a); P.add(dr, "YER", -1000); DONE["دفع لمورد من مكانين"] += 1
    if R.random() < .5: a = R.choice([20000, 60000]); r = bk("exp", {"cat": "إيجار", "pays": [{"m": "cash", "cur": "YER", "amt": a, "src": "safe"}]}); check("rent", r[0] == "ok", r); P.add("safe", "YER", -a); DONE["مصروف"] += 1; x = r[1]["id"]
    if R.random() < .35:
        a = R.choice([7000, 9000]); r = bk("exp", {"cat": "نقل", "pays": [{"m": "cash", "cur": "YER", "amt": a, "src": "safe"}]}); z = bk("rev", {"id": r[1]["id"], "why": "انكتب غلط"}); check("put right", z[0] == "ok", z); z = bk("rev", {"id": r[1]["id"], "why": "مرة ثانية"}); check("once", z[0] == "no"); DONE["تصحيح حركة"] += 1
    if R.random() < .5 and P.m[("safe", "YER")] > 9e6: r = bk("move", {"a": "safe", "b": "kur", "cur": "YER", "amt": 2000000}); check("to الكريمي", r[0] == "ok", r); P.add("safe", "YER", -2e6); P.add("kur", "YER", 2e6); DONE["نقل بين الخزنة والحسابات"] += 1
    elif P.m[("kur", "YER")] > 1.2e7: r = bk("move", {"a": "kur", "b": "safe", "cur": "YER", "amt": 9000000}); P.add("kur", "YER", -9e6); P.add("safe", "YER", 9e6); DONE["نقل بين الخزنة والحسابات"] += 1
    if day % 6 == 0:
        r = lap("card_issue", {"kind": "gift", "uid": "A1B2%04d" % day, "amount": 500000, "name": "هدية", "holder": "هدية", "method": "cash"}); check("a gift card", r[0] == "ok", r); P.add(dr, "YER", 500000); num = r[1]["number"]; c = R.choice([c for c in P.shelf if c not in P.out]); t = round(P.shelf[c] * REF); g = min(t, 500000); z = [{"m": "gift", "cur": "YER", "amt": g}] + ([{"m": "cash", "cur": "YER", "amt": t - g}] if t > g else [])
        r = lap("create_sale", {"items": [{"code": c}], "price": t, "pays": z, "gift_card": num, "customer_name": "صاحب البطاقة"}); check("used in a sale", r[0] == "ok", r); P.add(dr, "YER", t - g); P.sold[c] = [r[1]["number"], P.shelf.pop(c)]; DONE["بطاقة هدية"] += 1
    if day % 5 == 0 and P.sold:                                          # a sold piece made longer: its own new invoice
        c = R.choice(list(P.sold)); w = s.piece(c); 
        if w["status"] == "sold" and P.m[("cuts", "g21")] > 2: r = lap("create_sale", {"items": [{"added": {"code": c, "title": w["title"], "g": 1, "karat": 21, "amount": 305000, "src": [{"t": "cuts", "g": 1}]}}], "pays": [{"m": "cash", "cur": "YER", "amt": 305000}], "customer_name": "عميل"}); check("longer after the sale", r[0] == "ok", r); P.add(dr, "YER", 305000); P.add("cuts", "g21", -1); P.sold[c][1] = round(P.sold[c][1] + 1, 3); DONE["تطويل بعد البيع بفاتورة جديدة"] += 1
    if day % 4 == 0 and LAST:                                            # a sale is cancelled, its money and gold go back where they were
        no, n, cs, rz, scrap, mv, credit, bal, cu, total, price = R.choice(LAST)
        if no in {x[0] for x in P.plg.values()} or any(P.sold.get(c, [0])[0] != no for c in cs) or any(P.sold[c][1] != round(s.piece(c)["weight"], 3) for c in cs): return
        if credit and (no not in P.debt or P.debt[no][0] != credit): return
        if any(P.m[k] - v < 0 for k, v in mv.items()): return
        r = lap("void_invoice", no, "رجع العميل"); check("cancelled", r[0] == "ok", r)
        for k, v in mv.items(): P.add(k[0], k[1], -v)
        for c in cs: w = P.sold.pop(c)[1]; P.shelf[c] = round(w - rz[c], 3); P.add("cuts", "g21", rz[c])
        P.add("scrap", "g21", -scrap); P.debt.pop(no, None) if credit else None
        if bal: P.bal[(cu[1], "YER")] += bal
        P.day["sales"] -= total; P.day["n"] -= 1; DONE["إلغاء فاتورة"] += 1


def same(day, full=True):
    """The program's three sides against the paper."""
    go(4); bad = {}
    for nm, q in (("اللابتوب", s), ("الموقع", S)):
        have_ = {(r["acct"], r["unit"]): r["a"] for r in q.q("SELECT acct, unit, ROUND(SUM(amt),3) a FROM bl GROUP BY acct, unit")}
        for k in set(k for k in have_ if k[0] in ("safe", "kur", "srf", "scrap", "cuts", "links", "plg") or k[0][:2] == "d:" or k[0][:4] == "adv:") | set(P.m):
            a, b = have_.get(k) or 0, P.m.get(k) or 0
            if abs(a - b) > .6 and k[1] in CUR or abs(a - b) > .02 and k[1] not in CUR: bad[(nm,) + k] = (a, b)
        dv = {x["no"]: x["left"] for x in book.debts_of(q) if x["left"] > .5}; 
        if {k: round(v) for k, v in dv.items()} != {k: round(v[0]) for k, v in P.debt.items()}: bad[(nm, "debts")] = (dv, P.debt)
        cb = {k: round(v) for k, v in ((x[0], book.bal(q, "cust:" + x[0][0], x[0][1])) for x in P.bal.items()) if abs(v) > .5}
        if cb != {k: round(v) for k, v in P.bal.items() if abs(v) > .5}: bad[(nm, "balances")] = (cb, dict(P.bal))
        z = book.sup_bal(q, SUP)
        if any(abs(z[k] - P.sup[k]) > .6 for k in z): bad[(nm, "supplier")] = (z, dict(P.sup))
        w = {r["code"]: r["weight"] for r in q.q("SELECT code, weight FROM pieces WHERE status='available'")}
        if w != P.shelf: bad[(nm, "shelf")] = {c: (w.get(c), P.shelf.get(c)) for c in set(w) | set(P.shelf) if w.get(c) != P.shelf.get(c)}
        e = {i: (round(st["g"], 2), round(st["m"])) for i, st in ((i, book.ext_state(q, book.op(q, i))) for i in P.ext) if not st["done"]}
        if e != {i: (round(x["g"], 2), round(x["m"])) for i, x in P.ext.items() if x["g"] > 0 or x["m"] > 0}: bad[(nm, "outside")] = e
    check("يوم %d: البرنامج والموقع ودفتر اليد نفس الأرقام" % day, not bad, bad, True)


# ================================================================ the month
go(2); EXT = [bk("party", {"t": "ext", "name": n})[1]["id"] for n in ("محل النور", "محل الأمانة")]; SUP = bk("party", {"t": "sup", "name": "مصنع عدن"})[1]["id"]; go(3); T0 = time.time()
for D in range(1, DAYS + 1):
    LAST.clear(); P.day.clear(); P.m = collections.defaultdict(float, {k: v for k, v in P.m.items() if k[0][:2] != "d:"})
    if D % 7 == 0: REF += R.choice([-3000, 2000, 5000]); BUY = REF - 10000; s.set_prices(o, REF, BUY); sync_client.mark_price_changed(s); go(2); DONE["سعر مرجعي جديد"] += 1
    if D in (10, 20): RATE["USD"] += 10; r = ph("المحاسب", "bk_cfg", {"usd": RATE["USD"]}); check("the accountant changes the rate from his phone", r[0] == "ok", r); go(2); DONE["تغيير الصرف"] += 1
    c0 = {"YER": 3000000, "SAR": 0, "USD": 0}; r = ph("سامي", "open", {"cash": {"YER": 1}}) if D > 1 else ("no", ""); check("no seller opens before the shop's shift", r[0] == "no", r)
    r = lap("shift_open", c0); check("the shop's shift opens", r[0] == "ok", r); SH.clear(); SH["المحل"] = ops.current_shift(s, o)["id"]; P.add("safe", "YER", -3000000); P.add(drawer("المحل"), "YER", 3000000); go(2)
    for n in SEL + ["المحاسب"]:
        a = {"YER": R.choice([500000, 1000000, 1500000]), "SAR": R.choice([0, 100]), "USD": R.choice([0, 50])}; r = ph(n, "open", {"cash": a}); check("a drawer opens", r[0] == "ok", r); SH[n] = S.one("SELECT id FROM shifts WHERE desk=? AND closed_at IS NULL", (U[n],))["id"]; DONE["فتح درج"] += 1
        for c in CUR: P.add("safe", c, -a[c]); P.add(drawer(n), c, a[c])
    go(2); cut = D % 8 == 0                                            # on these days the laptop has no internet till the evening
    for _ in range(R.randint(38, 55)):
        STEP[0] += R.randint(200, 900)
        act(R.choice(SEL * 3 + ["المحاسب"]))
        if not cut and R.random() < .25: go(1)
    go(4); STEP[0] += 300; office(D); go(3); STEP[0] += 300
    if D == 15:                                                        # the laptop's book is lost and comes back from its backup
        f = s.backup(); q = sqlite3.connect(f); check("the backup opens whole, with the same money", q.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and q.execute("SELECT ROUND(SUM(amt),2), COUNT(*) FROM bl").fetchone() == tuple(s.one("SELECT ROUND(SUM(amt),2) a, COUNT(*) n FROM bl").values()), "", True); n0 = s.one("SELECT COUNT(*) n FROM bk")["n"]
        for m_ in range(3): ph(R.choice(SEL), "bk_cust_in", {"name": CUST[0][0], "phone": CUST[0][1], "pays": [{"m": "kur", "cur": "YER", "amt": 1000}]}); P.add("kur", "YER", 1000); P.bal[(CUST[0][1], "YER")] += 1000
        go(3); b = sqlite3.connect(f)
        with app.lock: s.db.commit(); b.backup(s.db); s.db.commit(); getattr(s, "_settings", {}) and s._settings.clear()
        go(6); check("restored from it: what was done since comes back from the site by itself", s.one("SELECT COUNT(*) n FROM bk")["n"] == n0 + 3, (n0, s.one("SELECT COUNT(*) n FROM bk")["n"]), True); DONE["استرجاع نسخة احتياطية"] += 1
    # the evening: the count, the drawers, the safe, the day
    r = lap("stocktake_start", None); check("the count starts", r[0] == "ok", r); tid = r[1]["id"]; go(1); x = ph("سامي", "sale", {"name": "عميل", "items": [{"code": next(iter(P.shelf))}], "price": 1, "pays": []}); check("no one sells during the count", x[0] == "no"); L = [c for c in P.shelf if c not in P.out]
    exp = ops._expected(s, None); exp = {c if isinstance(c, str) else c["code"] for c in exp}; check("the count looks for what is on the shelf, and not for what is lent", exp == set(L), exp ^ set(L))
    for i in range(0, len(L), 30): lap("stocktake_add", tid, [{"code": c} for c in L[i:i + 30]])
    r = lap("stocktake_close", tid); check("the count ends", r[0] == "ok", r); DONE["جرد"] += 1; go(2)
    for n in SEL + ["المحاسب"]:
        e = {c: P.m[(drawer(n), c)] for c in CUR}; g = dict(e); off = R.random() < .12 and e["YER"] > 5000
        if off: g["YER"] -= 1000
        r = ph(n, "hand", {"cash": g, "note": "فكة" if off else ""}); check("he hands over, and sees what it should have been", r[0] == "ok" and all(abs(r[1]["bk"]["expected"][c] - e[c]) < .6 for c in CUR), (r, e)); z = book.bal(S, "safe"); go(1)
        r = lap("desk_do", "approve", {"id": SH[n], "got": g, "why": "نقص فكة" if off else ""}); check("the management counts and accepts", r[0] == "ok", r); DONE["تسليم درج واعتماده"] += 1; DONE["نقص في درج مكتوب بسببه"] += bool(off)
        for c in CUR: P.add(drawer(n), c, -e[c]); P.add("safe", c, g[c])
        P.m[("adv:" + U[n], "YER")] = 0
    STEP[0] += 300; go(2); e = {c: P.m[(drawer("المحل"), c)] for c in CUR}; r = lap("shift_close", e, "", "000000"); check("not without the manager's password", r[0] == "no"); r = lap("shift_close", e, "", "123456"); check("the shop's drawer closes, exact", r[0] == "ok", (r, e))
    for c in CUR: P.add(drawer("المحل"), c, -e[c]); P.add("safe", c, e[c])
    if D % 3 == 0: miss = D % 9 == 0; r = bk("match", {"rows": [{"a": "safe", "u": "YER", "got": P.m[("safe", "YER")] - (500 if miss else 0), "why": "فكة" if miss else ""}, {"a": "scrap", "u": "g21", "got": P.m[("scrap", "g21")]}, {"a": "kur", "u": "YER", "got": P.m[("kur", "YER")]}]}); check("the safe is counted against the book", r[0] == "ok" and r[1]["bad"] == int(miss), r); P.add("safe", "YER", -500 if miss else 0); DONE["مطابقة الخزنة"] += 1
    r = lap("close_day"); check("the day closes with its report", r[0] == "ok" and any("الخزنة" in x for x in r[1]["lines"]), r); DONE["إقفال يوم"] += 1; go(3)
    if r[0] == "ok" and D == DAYS: print("       آخر تقرير:\n         " + "\n         ".join(r[1]["lines"]), flush=True)
    STEP[0] += 300; d0 = str(core.today()); x = s.one("SELECT COUNT(*) n, COALESCE(SUM(total),0) t FROM invoices WHERE kind='sale' AND status='ok' AND customer_name<>'صاحب البطاقة' AND substr(created_at,1,10)=? AND NOT EXISTS (SELECT 1 FROM invoice_items ii JOIN pieces p ON p.id=ii.piece_id WHERE ii.invoice_id=invoices.id AND (p.category='outside' OR p.type LIKE 'تطويل%'))", (d0,))
    check("the day's sales are what the sellers sold", x["n"] == P.day["n"] and abs(x["t"] - P.day["sales"]) < 1, (x, dict(P.day))); same(D); STEP[0] += (_RT.combine(_T.now().date() + _d.timedelta(days=1), _d.time(9)) - _RT.fromisoformat(core.now())).total_seconds()
    for _ in range(max(0, 130 - len(P.shelf))): c, w = piece(); P.shelf[c] = w; DONE["إضافة قطعة"] += 1
    up()

# ================================================================ the month's end
a, b = "2000-01-01", "2100-01-01"
for k in ("bk_types", "bk_closes", "bk_outs", "bk_shorts", "bk_moves", "bk_plg"): r = api.sheet_view(k, {"a": a, "b": b}); check("the month's report: " + k, r["ok"] and r["data"]["n"] >= 1, r if not r["ok"] else "", True)
for k, i in (("bk_sup", SUP), ("bk_ext", EXT[0]), ("bk_cust", CUST[0][1])): r = api.sheet_view(k, {"id": i}); check("an account on paper: " + k, r["ok"], r if not r["ok"] else "", True)
t = book.types(s, a, b); x = s.one("SELECT ROUND(SUM(ii.weight),2) g, SUM(ii.line_total) v FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id WHERE i.kind='sale' AND i.status='ok' AND COALESCE(ii.outside,0)=0"); check("the month's table by kind adds up to the invoices", abs(t["sale"][-1]["g"] - x["g"]) < .05 and abs(t["sale"][-1]["v"] - x["v"]) < 2, (t["sale"][-1], x), True)
L = s.q("SELECT id, kind FROM bk WHERE kind IN ('short','long','open','acc','mv','move') AND ABS((SELECT COALESCE(SUM(amt),0) FROM bl WHERE op=bk.id AND (unit LIKE 'g%' OR unit='YER') AND acct NOT LIKE 'adv:%'))>.6"); check("nothing appeared or vanished in any transfer", not L, L[:3], True)
A_, B_ = ({r["id"] for r in q.q("SELECT id FROM bk")} for q in (s, S)); check("every operation is in both books, once", A_ == B_, (len(A_), len(B_)), True)
check("no line was lost on the way (the owner was told of none)", not s.one("SELECT 1 FROM notifications WHERE title LIKE '%ما انحفظ%'"), s.q("SELECT title, body FROM notifications WHERE title LIKE '%ما انحفظ%' LIMIT 3"), True)
t0 = time.perf_counter(); desk.look(S, {"id": U["سامي"], "name": "سامي", "role": "seller"}, "state", {}); t1 = time.perf_counter(); book.look(s, o, "customers", {}); t2 = time.perf_counter(); book.look(s, o, "safe", {}); t3 = time.perf_counter()
print("       السرعة بعد الشهر (ثانية): بيع من الجوال %.3f · أبطأ بيع %.3f · صفحة البائع %.3f · العملاء %.3f · الخزنة %.3f" % (sum(T_["sale"]) / len(T_["sale"]), max(T_["sale"]), t1 - t0, t2 - t1, t3 - t2))
check("still quick after a month", sum(T_["sale"]) / len(T_["sale"]) < .5 and t3 - t0 < 2)
print("       انعمل خلال الشهر: " + " · ".join("%s %d" % x for x in DONE.most_common())); print("       ورفض البرنامج: " + " · ".join("%s %d" % x for x in NO.most_common()))
print("       فواتير %d · عمليات %d · حركات %d · قاعدة البيانات %.1f م.ب · المدة %d ث" % (s.one("SELECT COUNT(*) n FROM invoices")["n"], len(A_), s.one("SELECT COUNT(*) n FROM bl")["n"], os.path.getsize(s.path) / 1e6, time.time() - T0))
print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
