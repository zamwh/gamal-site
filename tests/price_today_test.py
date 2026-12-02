"""«كم سعر القطعة؟» (owner, 2026-12-02): the assistant answers plainly with the system's price on today's gold price; with a piece code typed
in any common wording it does not ask «which one?»; if the shop has not updated the price today it says «آخر سعر مسجل», never «اليوم»."""
import os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core
from agent import SalesAgent
from taste import seed_demo_traits
res = []
def check(n, ok, i=""): res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + n, "" if ok else "| " + str(i)[:300])
s = core.Store("demo", tempfile.mkdtemp()); s.set_setting("storefront", {"only": False}); seed_demo_traits(s)
ag = SalesAgent(s, threading.RLock())
ps = s.q("SELECT code,title FROM pieces WHERE status='available' AND show_online=1 LIMIT 2")
c0, c1 = ps[0]["code"], ps[1]["code"]
tot = lambda c: f"{s.piece_price(s.piece(c))['total']:,.0f}"
for i, m in enumerate([f"كم سعر {c0}", f"بكم {c0}", f"وش سعر {c0}", f"{c0} بكم", f"قديش {c0}", f"سعر {c0}؟", f"كم تسوي {c0}"]):
    t = ag.chat(f"a{i}", m)["text"]
    check(f"1.{i} «{m}»: the exact price on today's gold price, no «which one?»", tot(c0) in t and "على سعر الذهب اليوم" in t and "تقصد أي" not in t, t)
ag.chat("b", "أبغى عقد"); ag.chat("b", "أبغى طقم")
t = ag.chat("b", f"كم سعر {c1}")["text"]
check("2 after browsing two pieces, a typed code still gets its own price", tot(c1) in t and "تقصد أي" not in t, t)
t = ag.chat("b", "كم سعرها؟")["text"]
check("3 «how much is it» with several shown and none named asks which, once", "تقصد أي" in t, t)
t = ag.chat("c", f"كم سعر {c0} بالدولار")["text"]
check("4 dollars: converted at today's rate and says the rate", "دولار" in t and "535" in t, t)
s.db.execute("UPDATE prices SET created_at='2026-11-20 10:00:00'"); s.db.commit()
t = SalesAgent(s, threading.RLock()).chat("d", f"كم سعر {c0}")["text"]
check("5 prices not updated today: «آخر سعر ذهب مسجل», not «اليوم»", "آخر سعر ذهب مسجل" in t and "الذهب اليوم" not in t, t)
sys.exit(0 if all(res) else 1)
