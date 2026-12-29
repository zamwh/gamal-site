"""A new laptop whose Windows holds no certificate authorities (29 Dec 2026): the program brings its own list, checks as strictly as before, and says
why it cannot reach the server. Real TLS servers on this computer."""
import os, socket, ssl, subprocess, sys, tempfile, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for k in list(os.environ):
    if k.lower().endswith("_proxy") or k in ("SSL_CERT_FILE", "SSL_CERT_DIR"): os.environ.pop(k)
import net_trust as N
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
T = tempfile.mkdtemp(); p = lambda f: os.path.join(T, f)
def ossl(*a): subprocess.run(["openssl", *a], check=True, capture_output=True)
ossl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", p("ca.key"), "-out", p("ca.pem"), "-days", "30", "-subj", "/CN=Test CA", "-addext", "keyUsage=critical,keyCertSign")
def leaf(name, host, *dates):
    ossl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", p(name + ".key"), "-out", p(name + ".csr"), "-subj", "/CN=" + host)
    open(p(name + ".ext"), "w").write("subjectAltName=DNS:%s\nauthorityKeyIdentifier=keyid\n" % host)
    ossl("x509", "-req", "-in", p(name + ".csr"), "-CA", p("ca.pem"), "-CAkey", p("ca.key"), "-CAcreateserial", "-out", p(name + ".pem"), "-extfile", p(name + ".ext"), *(dates or ("-days", "5")))
SEEN = []
class Hd(BaseHTTPRequestHandler):
    def do_GET(s):
        SEEN.append(s.headers.get('User-Agent') or '')
        if s.path == '/shield': s.send_response_only(403); s.send_header('Server', 'cloudflare'); s.end_headers(); s.wfile.write(b'error code: 1010\n'); return
        s.send_response(int(s.path[1:] or 200)); s.end_headers(); s.wfile.write(b"ok")
    def log_message(s, *a): pass
class Srv(HTTPServer):
    def handle_error(s, *a): pass
def serve(name):
    s = Srv(("127.0.0.1", 0), Hd); c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(p(name + ".pem"), p(name + ".key"))
    s.socket = c.wrap_socket(s.socket, server_side=True); threading.Thread(target=s.serve_forever, daemon=True).start(); return s.server_port
leaf("good", "localhost"); leaf("other", "example.org")
try: leaf("old", "localhost", "-days", "-1")
except subprocess.CalledProcessError: leaf("old", "localhost", "-not_before", "20200101000000Z", "-not_after", "20200201000000Z")      # newer openssl
good, other, old = map(serve, ("good", "other", "old"))
ON = False
def get(port, path="/"):
    (N.install if ON else lambda: urllib.request.install_opener(None))()
    try: return urllib.request.urlopen("https://localhost:%d%s" % (port, path), timeout=5).read()
    except Exception as e: return N.why(e)
open(p("none.pem"), "w").close(); os.environ["SSL_CERT_FILE"] = p("none.pem"); os.environ["SSL_CERT_DIR"] = T + "/x"      # the empty store of a new Windows
check("1 the fault itself: an empty store refuses a good site", get(good) == ("cert", "CERT-20"), get(good))
check("2 the list the program brings is the browsers' (over 100 authorities)", len(ssl.create_default_context(cafile=N.ROOTS).get_ca_certs()) > 100)
names = str(ssl.create_default_context(cafile=N.ROOTS).get_ca_certs())
check("3 with the authorities Cloudflare's certificates come from", all(x in names for x in ("GTS Root R4", "ISRG Root X1", "SSL.com")))
real, N.ROOTS = N.ROOTS, p("ca.pem"); ON = True
check("4 with its own list the same site opens", get(good) == b"ok", get(good))
c = ssl.create_default_context(); check("5 every connection is still checked: name and authority", c.check_hostname and c.verify_mode == ssl.CERT_REQUIRED)
check("6 another site's certificate is refused", get(other)[0] == "cert", get(other))
check("7 a date outside the certificate's: the computer's clock is named", get(old) == ("clock", "CERT-10"), get(old))
N.ROOTS = real; check("8 an unknown authority is still refused", get(good)[0] == "cert", get(good))
N.ROOTS = p("ca.pem"); keep = N._default
def broken(*a, **k):
    if not k.get("cafile"): raise ssl.SSLError("not enough data")
    return keep(*a, **k)
N._default = broken; check("9 a damaged certificate in the Windows store does not stop it", get(good) == b"ok", get(good)); N._default = keep
check("10 the server restarting / refusing", get(good, "/502") == ("server", "HTTP-502") and get(good, "/403") == ("refused", "HTTP-403"))
check("10b the program says its own name, not Python's (Cloudflare turns that away)", SEEN[-1] == N.NAME == "GamalAlmshrqi/1.0" and not any("urllib" in x for x in SEEN), SEEN)
check("10c the site's shield is told apart from the server", get(good, "/shield") == ("shield", "HTTP-403-1010"), get(good, "/shield"))
s = socket.socket(); s.bind(("127.0.0.1", 0)); shut = s.getsockname()[1]; s.close()
check("11 nothing answers: blocked", get(shut)[0] == "blocked", get(shut))
W = lambda e: N.why(urllib.error.URLError(e))[0]
check("12 no address / slow / cannot write", W(socket.gaierror(11001, "x")) == "dns" and W(TimeoutError()) == "slow" and N.why(PermissionError(13, "x", "a.py"))[0] == "disk")
ui = open(os.path.join(os.path.dirname(N.__file__), "ui", "index.html"), encoding="utf-8").read(); m = ui[ui.index("const UPD_MSG"):ui.index("async function updNow")]
check("13 every reason has its sentence on the screen", all(k + ":'" in m for k in "clock cert dns blocked slow server refused shield disk error".split()))
import pos_release
have = {f["path"] for f in pos_release.scan()}; check("14 the list travels with the program", {"assets/roots.pem", "net_trust.py"} <= have)
iss = open(os.path.join(os.path.dirname(N.__file__), "installer", "setup.iss"), encoding="utf-8").read()
check("15 a new installer removes the older downloaded copies, and nothing else of the shop's", iss.count("InstallDelete") == 1 and 'Name: "{localappdata}\\GamalAlmshrqi\\code\\r*"' in iss and "UninstallDelete" not in iss)
src = {f: open(os.path.join(os.path.dirname(N.__file__), f), encoding="utf-8").read() for f in ("app.py", "sync_client.py", "pos_update.py", "till_link.py", "shop_backup.py")}
check("16 set before anything else, and no other road out", "net_trust.install()" in src["app.py"].split("def ")[0] and not any("build_opener" in x or "HTTPSConnection" in x for x in src.values()))
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
