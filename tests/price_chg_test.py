"""The rise/fall arrow compares with the last price of an earlier day, not with the previous entry, so a corrected typo shows no fake change."""
import os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, web
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store('demo', d); own = s.login('owner', '123456')['id']
s.set_prices(own, 60000, 57000, pound_sell=460000, pound_buy=455000)
s.db.execute("UPDATE prices SET created_at='2000-01-01 10:00:00'"); s.db.commit()          # yesterday's close
s.set_prices(own, 60500, 57500, pound_sell=46800, pound_buy=462000)                        # typo today
s.set_prices(own, 60500, 57500, pound_sell=468000, pound_buy=462000)                       # corrected
class App: pass
app = App(); app.store = s; app.lock = threading.RLock(); app.public_url = ''
from agent import SalesAgent
from analytics import Analytics
app.analytics = Analytics(os.path.join(d, 'an.db')); app.agent = SalesAgent(s, app.lock, app.analytics)
P = web.Server.site_payload(type('X', (), {'app': app, '_links': staticmethod(lambda s: {})})(), ) if False else None
srv = object.__new__(web.Server); srv.app = app
try:
    p = srv.site_payload()["prices"]
except Exception as e:
    p = None; print(e)
check('1 pound change = today minus yesterday (8,000), not 421,200 from the typo', p and p["pound"]["chg"] == 8000, p)
check('2 gram change = 500', p and p["k21"]["chg"] == 500, p)
sys.exit(0 if all(res) else 1)
