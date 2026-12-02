"""The cashier never freezes while the branch talks to the server: the app lock is free during the network round."""
import io, json, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, sync_client
import urllib.request
n = ok = 0
def check(name, c, info=""):
    global n, ok
    n += 1; ok += bool(c); print(("PASS " if c else "FAIL ") + name, "" if c else info)
s = core.Store("demo", tempfile.mkdtemp())
s.set_setting("sync", {"url": "http://server.invalid", "key": "k", "prefix": "Z"}); s.db.commit()
lock = threading.RLock()
state = {"in_net": threading.Event()}
class R(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
def slow(req, timeout=None):
    state["in_net"].set(); time.sleep(2.5)
    return R(json.dumps({"applied": [], "conflicts": [], "pieces": [], "stock": []}).encode())
real = urllib.request.urlopen
urllib.request.urlopen = slow
try:
    out = {}
    t = threading.Thread(target=lambda: out.update(sync_client.run_once(s, timeout=20, lock=lock))); t.start()
    check("1 the round reached the network", state["in_net"].wait(5))
    t0 = time.time(); got = lock.acquire(timeout=1.0); dt = time.time() - t0
    if got:
        lock.release()
    check("2 the app lock is free while the server is slow (the cashier does not hang)", got and dt < .5, (got, dt))
    t.join(10)
    check("3 the round still completes and records success", out.get("ok") and s.setting("sync", {}).get("last_ok"), out)
    # offline: the failure is written down without holding the lock during the wait
    def boom(req, timeout=None):
        state["in_net"].set(); time.sleep(1.5); raise OSError("no route")
    urllib.request.urlopen = boom
    state["in_net"].clear(); out2 = {}
    t = threading.Thread(target=lambda: out2.update(sync_client.run_once(s, timeout=20, lock=lock))); t.start(); state["in_net"].wait(5)
    got = lock.acquire(timeout=.5); got and lock.release()
    t.join(10)
    check("4 offline: lock free meanwhile, error kept for later", got and out2.get("offline") and s.setting("sync", {}).get("last_error"), out2)
finally:
    urllib.request.urlopen = real
print("SUMMARY", ok, "/", n)
