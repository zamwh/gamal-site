"""The 9 o'clock price question: yesterday's price with «same price» / «new price»; «same price» saves it for today in one tap."""
import os, sys, time, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import guard
k = kit()
s = k.store
with k.app.lock:
    s.db.execute("UPDATE prices SET created_at=datetime(created_at,'-1 day')")
    s.db.commit()
def at(h):
    d = guard.local().date()
    return (dt.datetime(d.year, d.month, d.day, h) - dt.timedelta(hours=guard.TZ) - dt.datetime(1970, 1, 1)).total_seconds()
sent = []
check("1 nothing before 9", not guard.morning_price(k.app, at(8), lambda x, b: sent.append((x, b))) and not sent)
check("2 at 9 the owner gets yesterday's price with two buttons", guard.morning_price(k.app, at(9), lambda x, b: sent.append((x, b))) and len(sent) == 1
      and "58,000" in sent[0][0] and "c:prs" in str(sent[0][1]) and "c:pr'" in str(sent[0][1]).replace('"', "'"), sent)
check("3 asked once a day", not guard.morning_price(k.app, at(10), lambda x, b: sent.append((x, b))) and len(sent) == 1)
before = s.current_prices()
t, codes = k.press("c:prs")
after = s.current_prices()
check("4 «same price» saves the same numbers for today", "تحدّث السعر" in t and str(after["created_at"])[:10] == guard.local().date().isoformat()
      and float(after["k21_buy"]) == float(before["k21_buy"]) and float(after["k21_sell"]) == float(before["k21_sell"]), (t, dict(after)))
s.set_setting("price_ask_day", "")
check("5 no question when today's price is already set", not guard.morning_price(k.app, at(11), lambda x, b: sent.append((x, b))))
done()
