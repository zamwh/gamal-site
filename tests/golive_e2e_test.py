"""The whole day of going live, for real, over the network (Dec 2026): a trial server with a trial laptop linked → the owner
taps «🟢 الوضع الحقيقي» → the real server starts (its own process) → the shop's real computer gets in with the owner's code → sells its
own piece, another shop's gold and both on one invoice → everything reaches the website → the customer's invoice link
and «تحميل» give the right PDF → the drawer leaves the other shop's money out → the trial laptop can't reach the real site."""
import base64, json, os, socket, subprocess, sys, tempfile, threading, time, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core, golive, ops, pos_sync, sync_client, invoice_link as IL
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

D = tempfile.mkdtemp()
with socket.socket() as so:
    so.bind(("127.0.0.1", 0)); PORT = so.getsockname()[1]
URL = "http://127.0.0.1:%d" % PORT

# ---- the trial server as it is today: keys, pictures, a trial laptop linked, trial pieces on the site
demo = core.Store("demo", D)
downer = demo.login("owner", "123456")["id"]
demo.set_setting("ai", {"enabled": True, "api_key": "sk-test-not-real"})
demo.set_setting("telegram", {"token": "1:TEST", "staff": {"777": "المالك"}, "channel": "@c"})
trial_key = pos_sync.keys(demo, downer)[0]["key"]
demo.db.commit()
n_trial_online = demo.one("SELECT COUNT(*) n FROM pieces WHERE status='available' AND show_online=1")["n"]
demo.close()

class A: pass
app = A(); app.lock = threading.RLock(); app.store = core.Store("demo", D)
msg, bk = golive.go_live(app)
app.store.close()
check("1 «🟢 الوضع الحقيقي»: backup made, real book ready, server marked live", bk and os.path.exists(bk) and golive.read_mode(D) == "live", msg)

srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--smoke", "--port", str(PORT), "--host", "127.0.0.1", "--data", D],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT)
def get(path, raw=False):
    r = urllib.request.urlopen(URL + path, timeout=30)
    b = r.read()
    return (r, b) if raw else json.loads(b)
try:
    for _ in range(60):
        try:
            site = get("/api/site"); break
        except Exception:
            time.sleep(.5)
    check("2 the real server starts on its own: the website is the real shop, no trial piece on it", site["demo"] is False and not site.get("pieces"),
          (site.get("demo"), len(site.get("pieces") or []), n_trial_online))

    # ---- the shop's real computer: first setup, then it links itself, once the owner's code was typed on it (live_lock.py)
    shop = core.Store("live", tempfile.mkdtemp()); shop.set_setting("book_on", None)      # the older way of selling goes on working; the new one from the first minute: live_on_test.py
    shop.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), "جمال المشرقي للذهب والمجوهرات", "بجوار البوابة الرئيسية لمركز جرعان، إب", "", ""))
    shop.db.commit(); shop.create_user("owner", "صاحب المحل", "owner", "Strong#2026"); shop._one_branch(); shop.db.commit()
    so_ = shop.login("owner", "Strong#2026")["id"]
    shop.set_setting("invoice_dir", tempfile.mkdtemp())
    c = sync_client._cfg(shop); c["url"] = URL; sync_client._save(shop, c)
    r = sync_client.pair_round(shop)
    check("3 without the owner's code the shop's computer is not linked", r == "no", r)
    import hashlib, live_lock
    sv = core.Store("live", D); me = sync_client.computer_id(shop.base_dir)
    live_lock._record(sv, me["pid"], hashlib.sha256(me["secret"].encode()).hexdigest(), "SHOP", ""); sv.close()      # the right code typed (live_lock_test.py)
    r = sync_client.pair_round(shop)
    check("4 after the code it is linked to the real server by itself", r == "linked" and sync_client.status(shop)["linked"], r)

    # ---- the trial laptop: its trial key is unknown to the real server, and it can't link again
    lap = core.Store("demo", tempfile.mkdtemp())
    lc = sync_client._cfg(lap); lc.update({"url": URL}); sync_client._save(lap, lc)
    check("5 the trial laptop asking to link to the real server: refused, the owner isn't asked", sync_client.pair_round(lap) == "trial")
    req = urllib.request.Request(URL + "/api/pos/sync", json.dumps({"key": trial_key, "sales": [], "pieces": []}).encode(), {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20); trial_in = True
    except urllib.error.HTTPError:
        trial_in = False
    check("6 the trial laptop's old key opens nothing on the real server", not trial_in)

    # ---- a day in the shop: prices, pieces, the shift, three invoices
    shop.set_prices(so_, 52000, 50000)
    br = shop.branches()[0]["id"]
    p1 = shop.add_piece(so_, "خاتم", 21, 6.4, "gram", 4000, br, "new", None, "", True, "خاتم خليجي", [])
    p2 = shop.add_piece(so_, "سلسلة", 21, 12.25, "gram", 3500, br, "new", None, "", True, "سلسلة ناعمة", [])
    ops.open_shift(shop, so_, 200000)
    for _ in range(3):
        sync_client.run_once(shop, timeout=20)
    sv = core.Store("live", D)
    check("7 the shop's pieces reach the real website", {p1["code"], p2["code"]} <= {r["code"] for r in sv.q("SELECT code FROM pieces WHERE status='available'")})
    sv.close()
    O = lambda name, w, a: {"weighed": {"outside": True, "type": name, "weight": w, "amount": a}}
    i1 = shop.create_sale(so_, [{"code": p1["code"]}], "سالم أحمد", "777111222", pay_method="cash")
    i2 = shop.create_sale(so_, [O("خاتم خليجي", 4.25, 310000)], "خالد", "777333444", pay_method="cash")
    i3 = shop.create_sale(so_, [{"code": p2["code"]}, O("حلق", 3.1, 199000)], "ماجد", "777555666", pay_method="cash")
    for _ in range(4):
        sync_client.run_once(shop, timeout=20)
    sv = core.Store("live", D)
    refs = {r["ref"].split("-")[1]: r["invoice"] for r in sv.q("SELECT ref, invoice FROM pos_refs")}
    got = {n: sv.invoice(refs[n]) for n in (i1["number"], i2["number"], i3["number"]) if n in refs}
    check("8 all three invoices reach the server with the same totals", len(got) == 3 and all(round(got[i["number"]]["total"]) == round(i["total"]) for i in (i1, i2, i3)),
          {k: v["total"] for k, v in got.items()})
    so = {n: sv.one("SELECT outside FROM invoices WHERE number=?", (refs[n],))["outside"] for n in refs}
    check("9 the server keeps the other shop's money apart too", round(so.get(i2["number"], 0)) == 310000 and round(so.get(i3["number"], 0)) == 199000
          and round(so.get(i1["number"], -1)) == 0, so)
    import reports
    day = core.now()[:10]
    fs, fv = reports.figures(shop, day, day), reports.figures(sv, day, day)
    own = round(i1["total"] + i3["total"] - 199000)
    check("10 the shop's and the server's reports agree: only the shop's own sales", round(fs["amount"]) == own and round(fv["amount"]) == own
          and fs["invoices"] == 2 and fv["invoices"] == 2, (fs["amount"], fv["amount"], own))
    check("11 the other shop's gold never shows on the website", not any(p["category"] == "outside" for p in [dict(x) for x in sv.q("SELECT category FROM pieces WHERE show_online=1")]))
    keys = live_lock.link_keys(sv)
    sv.close()

    # ---- the customer's link on WhatsApp, the page, and «تحميل الفاتورة PDF»
    for inv in (i2, i3):
        u = IL.url(URL, keys[0], inv["number"])
        r, page = get(u[len(URL):], raw=True)
        r2, pdf = get(u[len(URL):] + ".pdf?dl=1", raw=True)
        shop_pdf = open(os.path.join(shop.setting("invoice_dir"), inv["created_at"][:7], inv["number"] + ".pdf"), "rb").read() \
            if os.path.exists(os.path.join(shop.setting("invoice_dir"), inv["created_at"][:7], inv["number"] + ".pdf")) else None
        check("12 %s: the page opens, «تحميل» saves the shop's own PDF of this invoice" % inv["number"],
              b"pdf?dl=1" in page and r2.headers.get("Content-Disposition", "").startswith("attachment") and pdf[:5] == b"%PDF-"
              and shop_pdf is not None and pdf == shop_pdf and r2.headers.get("Cache-Control") == "no-store", (r2.headers.get("Content-Disposition"), shop_pdf is None))

    # ---- closing the shift: the drawer leaves the other shop's money out, and says so
    sh = ops.shift_numbers(shop, ops.current_shift(shop, so_))
    check("13 the drawer expects only the shop's own cash", round(sh["expected_now"]) == 200000 + own and round(sh["outside"]) == 509000, sh)
    ops.close_shift(shop, so_, sh["expected_now"])
    note = shop.one("SELECT body FROM notifications WHERE kind='shift' ORDER BY rowid DESC LIMIT 1")["body"]
    check("14 the shift report says «انسحب لمحل آخر 509,000»", "انسحب لمحل آخر 509,000" in note, note)

    # ---- the server restarts (an update, a reboot): it stays on the real book
    srv.terminate(); srv.wait(10)
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--mode", "demo", "--smoke", "--port", str(PORT), "--host", "127.0.0.1", "--data", D],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT)
    for _ in range(60):
        try:
            site = get("/api/site"); break
        except Exception:
            time.sleep(.5)
    codes = {p["code"] for p in site.get("pieces") or []}
    check("15 restarted with the old «--mode demo»: still the real shop (its sold pieces stay off the shelf)", site["demo"] is False and not ({p1["code"], p2["code"]} & codes), (site["demo"], codes))
finally:
    srv.terminate()
    try:
        srv.wait(10)
    except Exception:
        srv.kill()
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
