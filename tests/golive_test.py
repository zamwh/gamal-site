"""Dec 2026: the server goes from the trial book to the real one from Telegram (golive.py): every setting and key comes
along, no trial piece, sale or trial computer's key does; the trial stays; a restart keeps the choice; back and forth."""
import json, os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, golive
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])

d = tempfile.mkdtemp()
demo = core.Store("demo", d)
owner = demo.login("owner", "123456")["id"]
demo.set_setting("ai", {"enabled": True, "api_key": "sk-test-not-real", "model": "gpt-6-luna"})
demo.set_setting("telegram", {"token": "123:TEST", "staff": {"555": "المالك"}, "channel": "@x"})
demo.set_setting("whatsapp", {"provider": "meta", "token": "wa-test"})
demo.set_setting("hero", ["front_1.jpg", "", ""])
demo.set_setting("pos_keys", {"b1": "gm_trialkey"})
demo.set_setting("sync", {"key": "x"})
os.makedirs(os.path.join(d, "media", "demo"), exist_ok=True)
for n in ("front_1.jpg", "piece_photo_9.jpg"):
    with open(os.path.join(d, "media", "demo", n), "wb") as f: f.write(b"\xff\xd8 picture")
demo.create_sale(owner, [{"code": demo.list_pieces("available")[0]["code"]}], "سالم", "")
demo.db.commit()
n_demo = demo.one("SELECT COUNT(*) n FROM pieces")["n"]
owner_hash = demo.one("SELECT pw_hash FROM users WHERE id=?", (owner,))["pw_hash"]

check("1 no mode file: the server keeps the mode it was started with", golive.read_mode(d, "demo") == "demo" and golive.read_mode(d, "live") == "live")

class App: pass
app = App(); app.lock = threading.RLock(); app.store = demo
msg, bk = golive.go_live(app)
check("2 a backup of the trial is made first", bk and os.path.exists(bk))
check("3 the server is marked to start on the real book", golive.read_mode(d) == "live")
check("4 the owner is told the next steps (new admin password, the shop computer, the code)", "🔑" in msg and "الإعداد الأول" in msg and "رمز" in msg, msg)

live = core.Store("live", d)
st = lambda k: live.setting(k)
check("5 the keys came along: OpenAI, Telegram (staff + channel), WhatsApp", (st("ai") or {}).get("api_key") == "sk-test-not-real"
      and (st("telegram") or {}).get("token") == "123:TEST" and (st("telegram") or {}).get("staff") == {"555": "المالك"} and (st("whatsapp") or {}).get("token") == "wa-test")
check("6 the front pictures came along (setting and file), not the trial's piece photos",
      st("hero") == ["front_1.jpg", "", ""] and os.path.exists(os.path.join(d, "media", "live", "front_1.jpg"))
      and not os.path.exists(os.path.join(d, "media", "live", "piece_photo_9.jpg")))
check("7 no trial computer's key: a trial computer can't send anything to the real website", not (st("pos_keys") or {}).get("b1") and st("sync") in (None, {}))
check("8 its own new secret (invoice links and barcodes of the real shop)", st("secret") and st("secret") != demo.setting("secret"))
check("9 no trial piece, sale or reservation", live.one("SELECT COUNT(*) n FROM pieces")["n"] == 0 and live.one("SELECT COUNT(*) n FROM invoices")["n"] == 0
      and live.one("SELECT COUNT(*) n FROM reservations")["n"] == 0)
check("10 the shop's address (branch) is there, the same", [b["id"] for b in live.branches()][:1] == [b["id"] for b in demo.branches()][:1])
u = live.one("SELECT * FROM users WHERE username='owner'")
check("11 the owner's account is there, with a password nobody knows until he sets it from Telegram",
      u and u["role"] == "owner" and u["pw_hash"] != owner_hash and not live.q("SELECT 1 FROM users WHERE name LIKE '%(تجريبي)%' AND active=1"), u and dict(u))
try:
    live.login("owner", "123456"); check("12 the trial's password does not open the real book", False)
except core.GoldError:
    check("12 the trial's password does not open the real book", True)
check("13 today's price came along", live.current_prices() and live.current_prices()["k21_sell"] == demo.current_prices()["k21_sell"])
check("14 the trial book is untouched", demo.one("SELECT COUNT(*) n FROM pieces")["n"] == n_demo and demo.setting("pos_keys") == {"b1": "gm_trialkey"})

# the real book now holds real work: going back to the trial and live again never rebuilds it
import glob
def aside(): return glob.glob(os.path.join(d, "backups", "live-old-*.db"))
o_ = live.one("SELECT id FROM users WHERE role='owner'")["id"]; live.db.execute("UPDATE users SET salt='s1', pw_hash='h1' WHERE id=?", (o_,)); live.set_setting("payments", [{"account": "OLD"}]); live.set_setting("only_old", 1); live.db.commit(); live.close()
golive.write_mode(d, "demo"); app.store = demo; pay0 = demo.setting("payments"); demo.set_setting("payments", [{"account": "NEW"}]); demo.set_setting("admin_pin", {"h": "x", "s": "y"}); demo.db.commit()
m0, _ = golive.go_live(app); live = core.Store("live", d)
check("14b someone had looked at the real mode and come back: the empty old book takes today's settings", live.setting("payments") == [{"account": "NEW"}] and live.setting("admin_pin") == {"h": "x", "s": "y"} and "تجهّز" in m0, m0)
check("14c the old book is put aside, not deleted", len(aside()) == 1 and core.sqlite3.connect(aside()[0]).execute("SELECT COUNT(*) FROM settings WHERE key='only_old'").fetchone()[0] == 1, aside())
check("14d a panel password set for the real mode still works", dict(live.one("SELECT salt, pw_hash FROM users WHERE id=?", (o_,))) == {"salt": "s1", "pw_hash": "h1"})
live.set_setting("live_pcs", {"a" * 12: {"on": True, "key": "k", "name": "SHOP", "ts": "t", "h": "h"}}); live.db.commit(); golive.write_mode(d, "demo"); app.store = demo; m0, _ = golive.go_live(app)
check("14e the shop's computer is already in it: the same book, no warning", len(aside()) == 1 and core.Store("live", d).setting("live_pcs") and "⚠️" not in m0, m0)
live.set_setting("live_pcs", {}); live.db.commit(); golive.write_mode(d, "demo"); real = golive.build_live
def boom(s_): raise RuntimeError("disk")
golive.build_live = boom
try: golive.go_live(app); r_ = False
except RuntimeError: r_ = True
golive.build_live = real
check("14f it fails halfway: the old book is back in its place, still on the trial", r_ and os.path.exists(os.path.join(d, "live.db")) and golive.read_mode(d) == "demo" and len(aside()) == 1)
demo.set_setting("payments", pay0); demo.db.commit(); live = core.Store("live", d)
import random
live.add_piece(o_, "خاتم", 21, 3, "gram", 3000, live.branches()[0]["id"], "new", None, "", True, "خاتم", [])
live.set_setting("marker", "real work"); live.db.commit()
app.store = live
m2 = golive.go_demo(app)
check("15 back to the trial: marked, the real book kept", golive.read_mode(d) == "demo" and "محفوظة" in m2 and os.path.exists(os.path.join(d, "live.db")))
app.store = demo
msg2, _ = golive.go_live(app)
live2 = core.Store("live", d)
check("16 live again: the same real book, nothing rebuilt", live2.setting("marker") == "real work" and "اللي كانت محفوظة" in msg2, msg2)
check("16b it holds work, so its settings are left and the owner is warned", "⚠️" in msg2 and "القطع 1" in msg2 and len(aside()) == 1, msg2)
app.store = live2
check("17 already live: nothing happens", golive.go_live(app)[0].startswith("النظام أصلاً"))

import pos_sync
st_, new_ = pos_sync.pair_request(live2, {"pid": "a1b2c3d4e5f6", "secret": "s", "name": "LAPTOP", "mode": "demo"})
check("17b a computer on the trial asking to link to the real website: refused, the owner isn't even asked", st_ == "trial" and not new_
      and "a1b2c3d4e5f6" not in (live2.setting("pos_pairs") or {}))
st_, new_ = pos_sync.pair_request(live2, {"pid": "0a1b2c3d4e5f", "secret": "s", "name": "SHOP", "mode": "live"})
check("17c the card never links to the real book, whatever the computer says (it needs the owner's code)", st_ == "trial" and not new_
      and pos_sync.pair_decide(live2, "0a1b2c3d4e5f", True) is None)
src = lambda f: open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f), encoding="utf-8").read()
check("18 the server reads the choice at every start (restarts and updates keep it)", "a.mode = golive.read_mode(a.data, a.mode)" in src("server.py"))
import control
check("19 the button is in «⚙️ التحكم» › 🩺, owner only, confirmed twice, a backup sent first",
      ("🟢 الوضع الحقيقي / التجربة", "c:lv") in control.OPTIONS and "self._is_owner(chat)" in src("telegram_bot.py").split('text in ("c:lv"')[1][:300]
      and '"c:lv1"' in src("telegram_bot.py") and '"c:lvy"' in src("telegram_bot.py") and "sendDocument" in src("telegram_bot.py").split('text == "c:lvy"')[1][:400])
print(f"{sum(res)}/{len(res)} passed"); sys.exit(0 if all(res) else 1)
