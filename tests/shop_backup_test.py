"""Dec 2026: the shop computer's own book reaches the owner's Telegram after a shift close and once a day (shop_backup.py).
Real HTTP between the program and the server; only Telegram is replaced."""
import hashlib, json, os, shutil, sqlite3, sys, tempfile, threading, time, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import core, ledger, ops, shop_backup as B, sync_client, app as APP
k = kit(); web = k.server; web.start(); URL = "http://127.0.0.1:%d" % web.httpd.server_address[1]; time.sleep(.3)
k.store.set_setting("telegram", dict(k.store.setting("telegram") or {}, token="1:T", staff={"111": "المالك", "222": "موظف"}))
k.store.set_setting("pos_keys", {"b1": "gm_good"}); k.store.db.commit()
got, down = [], {"v": False}
def upload(token, method, fields, files):
    if down["v"]: raise OSError("telegram down")
    p = files["document"]; got.append((method, fields, os.path.basename(p), open(p, "rb").read())); return {"ok": True}
k.app.bot.upload = upload
d = tempfile.mkdtemp(); a = APP.App.__new__(APP.App); a.lock = threading.RLock(); a.server = None; a._sync = a._upd = a._dev = object(); a.base_logo = ""; a.analytics = a.agent = None
a.store = s = core.Store("demo", d); api = APP.Api(a); api.login("owner", "123456"); u = api._uid
a._bak = W = B.Sender(a)                                     # not started: the test calls the rounds itself
check("1 not linked: nothing sent, the screen says why", (B.ask(s), W.round())[1] == "not_linked" and "مربوط" in B.status(s)["err"], B.status(s))
c = sync_client._cfg(s); c.update(url=URL, key="gm_bad"); sync_client._save(s, c); r = W.round()
inbox = os.path.join(k.store.base_dir, "shop_inbox")
check("2 a wrong key is refused and nothing is written on the server", r == "failed" and "مفتاح" in B.status(s)["err"] and not os.path.exists(inbox) and not got, B.status(s))
c["key"] = "gm_good"; sync_client._save(s, c); s.set_setting(B.KEY, {}); s.db.commit()
check("3 a trial computer sends nothing by itself", W.round() == "not_due" and not got)

if not ops.current_shift(s, u): ops.open_shift(s, u, 0)
code = next(p["code"] for p in s.list_pieces("available") if p["weight"] > 5)
api.create_sale({"items": [{"code": code}], "customer_name": "علي", "customer_phone": "771234567", "credit": True, "pay_method": "credit", "paid_now": 1000})
api.create_purchase({"items": [{"type": "كسر", "karat": 21, "weight": .01}], "customer_name": "صالح علي"})
sid = ops.save_supplier(s, u, {"name": "مورد"}); ops.supplier_tx(s, u, {"supplier_id": sid, "kind": "buyg", "grams": 100})
for _ in range(9000): s.log(u, "x", "x", os.urandom(40).hex())           # a book of a few megabytes: several pieces
s.db.commit()
bad = api.shift_close(0, "", "wrong"); check("4 a shift not closed asks for no copy", not bad["ok"] and not B.status(s)["wait"], bad)
r = api.shift_close(0, "", "123456"); check("5 closing the shift asks for one", r["ok"] and B.status(s)["wait"], r)
cuts = []; real = B._post
def flaky(url, body):                                                     # the network goes in the middle
    if len(cuts) < 2: 
        if body["off"] >= B.CHUNK: cuts.append(body["off"]); raise OSError("cut")
    return real(url, body)
W.post = flaky; r1 = W.round(); one = W._ready["id"]; W._next = 0; W.round(); W._next = 0; seen = []
W.post = lambda url, body: (seen.append(body["off"]), real(url, body))[1]; r3 = W.round()
check("6 cut twice: the rest goes on from where it stopped", r1 == "failed" and r3 == "sent" and len(got) == 1 and seen.count(0) == 1 and 0 < min(x for x in seen if x) and len(seen) < 3 + os.path.getsize(s.path if hasattr(s, "path") else os.path.join(d, "demo.db")) // B.CHUNK, (r1, r3, seen))
m, f, name, raw = got[0]
check("7 to the owner's chat only, named as a trial", m == "sendDocument" and f["chat_id"] == "111" and "تجربة" in f["caption"] and name.startswith("gamal-shop-trial-") and hashlib.sha256(raw).hexdigest() == one, (f, name))
check("8 the server keeps no copy", os.listdir(inbox) == [], os.listdir(inbox))
st = B.status(s); check("9 the screen: sent, nothing waiting", st["ok"] and not st["wait"] and not st["err"], st)

r = tempfile.mkdtemp(); open(os.path.join(r, "c.zip"), "wb").write(raw); zipfile.ZipFile(os.path.join(r, "c.zip")).extractall(r)
n = core.Store("demo", r)                                                 # the shop brought back on another computer
same = lambda q: [tuple(x.values()) for x in n.q(q)] == [tuple(x.values()) for x in s.q(q)]
check("10 opened on another computer: every voucher, debt, supplier, shift and card is there",
      all(same(q) for q in ("SELECT number,kind,total FROM invoices ORDER BY number", "SELECT phone,amount,voucher FROM debts", "SELECT number,amount FROM vouchers", "SELECT kind,grams FROM supplier_tx", "SELECT * FROM shifts", "SELECT * FROM card_tx", "SELECT code,status FROM pieces ORDER BY code"))
      and ledger.owed(n, "771234567") == ledger.owed(s, "771234567") > 0 and ops.supplier_balance(n, sid)["due_g"] == 100 and n.q("SELECT 1 FROM invoices WHERE kind='purchase'") and n.login("owner", "123456"))
n.close()

down["v"] = True; api.backup_send(); r = W.round(); left = os.listdir(inbox)
check("11 Telegram down: it stays waiting and says so", r == "failed" and B.status(s)["wait"] and "تليجرام" in B.status(s)["err"] and len(left) == 1, B.status(s))
check("12 and it does not hammer: the next try is minutes away", W._next > time.time() + 60)
down["v"] = False; seen.clear(); r = W.round()
check("13 Telegram back: sent without uploading all again", r == "sent" and len(got) == 2 and len(seen) <= 2, (r, seen))
def lost(url, body):
    x = real(url, body)
    if x.get("sent"): W.post = real; raise OSError("answer lost")
    return x
api.backup_send(); W.post = lost; r = W.round(); r2 = W.round()
check("14 our answer was lost: the owner does not get it twice", (r, r2) == ("failed", "sent") and len(got) == 3, (r, r2, len(got)))
def again(url, body): B.ask(s) if body["off"] == 0 else None; return real(url, body)
api.backup_send(); W.post = again; W.round(); W.post = real
check("15 a shift closed while sending: one more copy after it", B.status(s)["wait"] and W.round() == "sent" and not B.status(s)["wait"])
for body in ({"id": "../../x", "total": 10}, {"id": "a" * 64, "total": 10 ** 9}, {"id": "a" * 64, "total": 10, "off": -1}, {"id": "a" * 64, "total": 10, "data": "@@"}, {"id": "a" * 64, "total": "x"}):
    try: real(URL + "/api/pos/backup", dict(body, key="gm_good")); ok = False
    except core.GoldError: ok = True
    check("16 refused: %s" % str(body)[:60], ok)
try: real(URL + "/api/pos/backup", {"key": "gm_good", "id": "a" * 64, "total": 3, "off": 0, "data": "AAAA"}); ok = False
except core.GoldError as e: ok = "تالفة" in str(e)
check("17 a damaged copy never reaches the owner", ok and os.listdir(inbox) == [])

live = type("S", (), {})(); box = {}
live.mode = "live"; live.setting = lambda key, dflt=None: box.get(key, dflt)
box[B.KEY] = {"ok": time.time() - 3600}; x1 = B.due(live)
box[B.KEY] = {"ok": time.time() - 90000}; x2 = (B.due(live), B.status(live)["late"])
box[B.KEY] = {"ok": time.time() - 3 * 86400}; x3 = B.status(live)["late"]
box[B.KEY] = {"since": time.time() - 3 * 86400}; x4 = B.status(live)["late"]; box[B.KEY] = {}; x5 = (B.due(live), B.status(live)["late"])
check("18 the real mode: once a day by itself; two days without one shows on the screen", (x1, x2, x3, x4, x5) == (False, (True, False), True, True, (True, False)), (x1, x2, x3, x4, x5))
k.app.bot = None; api.backup_send(); r = W.round(); check("19 no Telegram on the site: said plainly", r == "failed" and "مربوط" in B.status(s)["err"], B.status(s))
done()
