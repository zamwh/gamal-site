"""«نسيت كلمة السر»: the server sends a 6-digit code to the owner's Telegram; the branch program takes the code and a new password.
A wrong code five times kills it, an old code expires, asking again within a minute waits."""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import pos_sync, app as appmod, core
k = kit()                                  # the server
told = []
k.store.notify_cb = told.append
key = pos_sync.keys(k.store, k.owner)[0]["key"]
def server_post(self, path, body):         # the branch program talks to this server
    b = dict(body, key=key)
    with k.app.lock:
        return (pos_sync.pw_code if path.endswith("pw_code") else pos_sync.pw_check)(k.store, b)
appmod.Api._server_post = server_post
r = pos_sync.pw_code(k.store, {"key": key, "username": "owner"})
code = re.search(r"\d{6}", told[-1]).group(0) if told else ""
check("1 the owner gets a 6-digit code on Telegram, with the user's name", r["ok"] and code and "owner" in told[-1], told[-1:])
try:
    pos_sync.pw_code(k.store, {"key": key, "username": "owner"}); again = False
except core.GoldError:
    again = True
check("2 asking again within a minute waits", again)
for i in range(5):
    try:
        pos_sync.pw_check(k.store, {"key": key, "username": "owner", "code": "000000" if code != "000000" else "111111"})
    except core.GoldError as e:
        last = str(e)
try:
    pos_sync.pw_check(k.store, {"key": key, "username": "owner", "code": code}); dead = False
except core.GoldError:
    dead = True
check("3 five wrong tries kill the code", dead and "اطلب رمزاً جديداً" in last, last)
c = dict(k.store.setting("pw_codes", {}))
try:
    pos_sync.pw_check(k.store, {"key": "wrong", "username": "owner", "code": "123456"}); badkey = False
except core.GoldError:
    badkey = True
check("4 a wrong branch key is refused", badkey)
# the whole thing in the shop program's login screen
js = """(async()=>{ const w=ms=>new Promise(r=>setTimeout(r,ms));
  await w(800); document.querySelector('#uPick [data-u="owner"]').click(); await w(200);
  forgotPw(); await w(200); await fpSend(); await w(600);
  return document.getElementById('fpStep2').style.display })()"""
def setup(s, o):
    k.store.set_setting("pw_codes", {})
v = k.pos(js, setup)
if v is not None:
    check("5 in the login screen «نسيت كلمة السر» sends the code", v == "", v)
k.store.set_setting("pw_codes", {})
pos_sync.pw_code(k.store, {"key": key, "username": "owner"})
code3 = re.search(r"\d{6}", told[-1]).group(0)
pos_sync.pw_check(k.store, {"key": key, "username": "owner", "code": code3})
k.store.reset_password("owner", "NewPass-77")
check("6 the right code, then the new password logs in", k.store.login("owner", "NewPass-77")["username"] == "owner")
try:
    pos_sync.pw_check(k.store, {"key": key, "username": "owner", "code": code3}); reused = True
except core.GoldError:
    reused = False
check("7 a used code can't be used again", not reused)
done()
