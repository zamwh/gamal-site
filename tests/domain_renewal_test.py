"""The guard warns 30 days before the domain runs out, once a week, and «جددته» moves the date a year."""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import guard
k = kit()
sent = []
send = lambda t, b: sent.append((t, b))
def at(day):                               # noon UTC: afternoon in the shop
    return dt.datetime.fromisoformat(day + "T12:00:00+00:00").timestamp()
k.store.set_setting("domain_expires", "2027-12-09")
check("1 two months before: quiet", not guard.domain_renewal(k.app, at("2027-10-01"), send))
check("2 thirty days before: the owner hears with a renew button", guard.domain_renewal(k.app, at("2027-11-10"), send) and "29 يوم" in sent[-1][0], sent[-1:])
check("3 three days later: quiet (once a week)", not guard.domain_renewal(k.app, at("2027-11-13"), send))
check("4 a week later: again", guard.domain_renewal(k.app, at("2027-11-17"), send))
check("5 the button is c:dmr", sent[-1][1][0][0]["callback_data"] == "c:dmr")
t, _ = k.press("c:dmr")
check("6 «جددته لسنة» moves the end a year and clears the warning", k.store.setting("domain_expires") == "2028-12-09" and not k.store.setting("domain_warned") and "2028-12-09" in t, t)
check("7 after renewing: quiet", not guard.domain_renewal(k.app, at("2027-11-24"), send))
done()
