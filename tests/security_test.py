"""Security hardening: the visitor's real address drives the limits (not the tunnel's 127.0.0.1), wrong passwords lock an account for
15 minutes (per address and for everyone), the owner is told, the right password still works for others, admin passwords need 8
characters, pairing requests are limited, the address of the shop never takes a port."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import core, admin
k = kit()
st = k.store
notes = []
st.on_lockout = lambda u, who: notes.append((u, who))
st.create_user("sec_owner", "مدير", "owner", "longpass8", demo=False)
try:
    st.create_user("x1", "x", "manager", "short12"); ok = False
except core.GoldError:
    ok = True
check("1 an owner/manager password under 8 characters is refused", ok)
try:
    st.create_user("c1", "x", "seller", "short6"); ok = True
except core.GoldError:
    ok = False
check("2 a cashier keeps the 6-character minimum", ok)
def bad(ip, n=1):
    for _ in range(n):
        try:
            st.login("sec_owner", "nope", ip=ip)
        except core.GoldError as e:
            last = str(e)
    return last
bad("1.1.1.1", 5)
try:
    st.login("sec_owner", "longpass8", ip="1.1.1.1"); locked = False
except core.GoldError as e:
    locked = "15" in str(e)
check("3 five wrong tries lock that address, even for the right password", locked)
check("4 the owner is told once", len(notes) == 1 and notes[0][0] == "sec_owner", notes)
u = st.login("sec_owner", "longpass8", ip="2.2.2.2")
check("5 the same user from another address still gets in", u["username"] == "sec_owner")
st._login_fails.clear()
for i in range(20):
    try: st.login("sec_owner", "x", ip="9.9.%d.1" % i)
    except core.GoldError: pass
try:
    st.login("sec_owner", "longpass8", ip="3.3.3.3"); ok = False
except core.GoldError as e:
    ok = "15" in str(e)
check("6 guessing from many addresses locks the user for everyone", ok)
st._login_fails.clear()
try: st.login("ghost_user", "whatever", ip="4.4.4.4")
except core.GoldError as e: msg1 = str(e)
try: st.login("sec_owner", "whatever", ip="4.4.4.4")
except core.GoldError as e: msg2 = str(e)
check("7 a missing user and a wrong password look the same", msg1 == msg2)
# the real address behind the tunnel
import web, io, ipaddress
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web.py"), encoding="utf-8").read()
check("8 limits use the address Cloudflare saw, believed only from this machine", "ipaddress.ip_address(cf)" in src and 'peer in ("127.0.0.1", "::1"' in src)
check("9 the shop's own domain never takes a port", 'hn = h.split(":")[0]' in src and 'site_host_ok(app.store, hn)' in src and '"https://" + hn' in src)
check("10 pairing requests have their own hourly limit", '"pair": (6, 3600)' in src and 'server.limited(ip, "pair")' in src)
check("11 the admin cookie is Secure on the shop's domain", 'in core.SITE_DOMAINS) else ""' in src)
done()
