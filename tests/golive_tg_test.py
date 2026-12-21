"""The owner's button in Telegram (Dec 2026): «⚙️ التحكم» › 🩺 › «🟢 الوضع الحقيقي / التجربة». Owner only, two confirmations,
a backup sent first, the server restarts on the real book; a staff member can't; the way back works the same."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import control, golive, core
k = kit()
restarts, uploads = [], []
control.restart_later = lambda: restarts.append(1)
k.bot.upload = lambda token, method, fields, files: uploads.append((method, fields, files)) or {"ok": True}

t, codes = k.press("c:g:sys")
check("1 the button is in «🩺 الدعم الفني والنظام»", "c:lv" in codes, codes)
t, codes = k.press("c:lv")
check("2 it says the system is on the trial and what going live does", "التجربة" in t and "نسخة احتياطية" in t and "c:lv1" in codes, t)
t, codes = k.press("c:lv1")
check("3 a second «متأكد؟» before anything happens", "متأكد" in t and "c:lvy" in codes and not restarts and golive.read_mode(k.dir) == "demo", t)

# a staff member who is not the owner
s = k.store
tg = dict(s.setting("telegram")); tg["staff"] = {"111": "صاحب المحل", "222": "موظف"}; s.set_setting("telegram", tg)
k._n += 1
k.bot.handle("T", {"update_id": 900, "callback_query": {"id": "q", "from": {"id": 222}, "data": "c:lvy", "message": {"chat": {"id": 222}, "message_id": 9}}})
last = [x for mt, x in k.sent if mt in ("sendMessage", "editMessageText")][-1]
check("4 someone who isn't the owner: refused, nothing changes", "للمالك فقط" in (last.get("text") or "") and not restarts and golive.read_mode(k.dir) == "demo", last.get("text"))

t, codes = k.press("c:lvy")
check("5 «نعم، متأكد»: the backup is sent first, the server is marked live and restarts", uploads and uploads[0][0] == "sendDocument"
      and os.path.exists(uploads[0][2]["document"]) and golive.read_mode(k.dir) == "live" and restarts == [1], (uploads, restarts))
check("6 the owner is told the next three steps", "🔑" in t and "الإعداد الأول" in t and "اربطه" in t, t)
live = core.Store("live", k.dir)
check("7 the real book has the Telegram link and staff (the bot keeps working after the restart)",
      (live.setting("telegram") or {}).get("token") == "T" and "111" in ((live.setting("telegram") or {}).get("staff") or {}))
check("8 and no trial piece", live.one("SELECT COUNT(*) n FROM pieces")["n"] == 0)

# after the restart the bot runs on the real book: the same button offers the way back
k.app.store = live; k.bot.app.store = live
t, codes = k.press("c:lv")
check("9 on the real data the button offers going back, and says the real data stays", "الحقيقية" in t and "c:lvd" in codes, t)
t, codes = k.press("c:lvd")
check("10 back to the trial: marked and restarted, the real book kept", golive.read_mode(k.dir) == "demo" and restarts == [1, 1]
      and os.path.exists(os.path.join(k.dir, "live.db")), t)
t, codes = k.press("c:lvy")
check("11 a stale «نعم» after the change does nothing", restarts == [1, 1] and golive.read_mode(k.dir) == "demo", t)
done()
