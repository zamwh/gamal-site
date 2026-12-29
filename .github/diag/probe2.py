import collections, http.client, json, os, sys, time, urllib.request
sys.path.insert(0, os.getcwd())
import pos_release
U = "https://almshrqigold.com"
def post(path, body):
    q = urllib.request.Request(U + path, json.dumps(dict(body, key="")).encode(), {"Content-Type": "application/json", "User-Agent": "GamalAlmshrqi/1.0"})
    with urllib.request.urlopen(q, timeout=60) as r: return r.read(), dict(r.headers)
b, h = post("/api/pos/update/manifest", {"r": 0, "launcher": 2}); m = json.loads(b)
s = json.loads(post("/api/pos/update/manifest", {"r": 0, "launcher": 2, "small": 1})[0]); print("SERVED", s["r"], "chunk", s.get("chunk"), "list", s.get("list")); print("R", m["r"], "files", len(m["files"]), "manifest bytes", len(b), "headers", {k: v for k, v in h.items() if k.lower() in ("content-length", "transfer-encoding", "content-encoding", "cf-ray", "server", "connection")}, "installer", m.get("installer"))
mine = {f["path"]: f["sha"] for f in pos_release.scan()}
need = [f for f in m["files"] if mine.get(f["path"]) != f["sha"]]
print("NEED a new install downloads", len(need), "files", sum(f["size"] for f in need), "bytes; biggest", sorted(((f["size"], f["path"]) for f in need), reverse=True)[:6])
big = max(m["files"], key=lambda f: f["size"]); c = collections.Counter(); T = []
for i in range(40):
    for name, a in (("manifest", ("/api/pos/update/manifest", {"r": 0, "launcher": 2})), ("piece", ("/api/pos/update/piece", {"r": m["r"], "path": big["path"], "off": 0, "n": 262144}))):
        t = time.time()
        try: post(*a); c[name + " ok"] += 1
        except Exception as e: c[name + " " + repr(e)[:90]] += 1
        T.append(time.time() - t)
print("RESULT", dict(c), "slowest %.1fs" % max(T))
