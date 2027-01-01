"""The site's server on another clock (UTC): the shop's rates, requests and reports follow the shop's time (Aden)."""
import os, sys, time
os.environ["TZ"] = "UTC"; time.tzset()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import tempfile; os.environ["HOME"] = tempfile.mkdtemp()
import book, core, desk, pos_sync
from pos_harness import make_app
site, _ = make_app(False); S = site.store; o = S.one("SELECT id FROM users WHERE username='owner'")["id"]; pos_sync.keys(S, o); S._quiet = True
me = {"id": o, "name": "x", "role": "owner"}; S.set_setting("book_on", {"ts": "x"}); aden = desk._now(S)
core._PAST.d = {"u": "a" * 32, "ts": aden}; book.do(S, o, "cfg", {"usd": 1600, "sar": 420}); core._PAST.d = None
a = book.cfg(S)["usd"] == 1600; core._PAST.d = {"u": "b" * 32, "ts": aden}; book.post(S, "ask1", "ask", me, {"what": "adv", "amt": 1, "cur": "YER"}, []); core._PAST.d = None
b = len(book.asks(S)) == 1 and book.look(S, o, "start", {})["today"] == aden[:10] and book.clock(S)[:16] == aden[:16]
c = book.look(S, o, "moves", {"a": aden[:10]}); print("ok" if a else "FAIL", "1 a rate written now is used now"); print("ok" if b else "FAIL", "2 the day and the hour are the shop's"); print("SUMMARY %d / 2" % (a + b)); os._exit(0 if a and b else 1)
