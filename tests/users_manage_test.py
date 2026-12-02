import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core
from core import GoldError
d = tempfile.mkdtemp(); s = core.Store('demo', d)
u = {x['username']: x['id'] for x in s.q("SELECT id,username FROM users")}
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, i)
def fails(f, *a, **k):
    try: f(*a, **k); return False
    except GoldError: return True
check('1 owner changes his own username+password', s.update_my_account(u['owner'], '123456', username='nashwan', new_password='abc12345'))
check('2 old password no longer logs in, new does', fails(s.login, 'nashwan', '123456') and s.login('nashwan', 'abc12345')['role'] == 'owner')
check('3 wrong current password refused', fails(s.update_my_account, u['seller'], 'bad', name='x'))
check('4 seller changes only his own account', s.update_my_account(u['seller'], '123456', name='سالم') and s.user(u['seller'])['name'] == 'سالم')
check('5 seller cannot manage others', fails(s.owner_update_user, u['seller'], u['manager'], name='x'))
check('6 owner edits another user', s.owner_update_user(u['owner'], u['manager'], name='المدير الجديد', new_password='mgr12345') and s.login('manager', 'mgr12345'))
check('7 owner stops a user -> cannot log in', s.owner_update_user(u['owner'], u['seller'], active=0) and fails(s.login, 'seller', '123456'))
check('8 owner resumes him', s.owner_update_user(u['owner'], u['seller'], active=1) and s.login('seller', '123456'))
check('9 owner deletes a user: gone from lists and login', s.owner_update_user(u['owner'], u['accountant'], delete=True) and fails(s.login, 'accountant', '123456') and 'accountant' not in [x['username'] for x in s.login_users()])
check('10 owner cannot delete himself here', fails(s.owner_update_user, u['owner'], u['owner'], delete=True))
check('11 username clash refused', fails(s.update_my_account, u['seller'], '123456', username='manager'))
print('%d/%d' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
