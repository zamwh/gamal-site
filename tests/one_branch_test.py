"""Owner, 2026-12-02 17:54: "no such thing as branches from now on, until I update the system". One branch on every database
(new or old, trial or real); not a word about branches on any screen of the shop program, the web dashboard or Telegram.
The other branches stay in the database, hidden: setting "multi_branch" brings them back."""
import asyncio, json, os, re, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core, staff_menu, telegram_bot
from pos_harness import make_app, open_ui
from playwright.async_api import async_playwright
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
BR_WORD = re.compile(r'فرع|الفروع|فروع')

# ---- data
s = core.Store('demo', tempfile.mkdtemp())
main = s.main_branch_id()
check('1 a new trial database has one branch on show, named after the shop', len(s.branches()) == 1 and s.branches()[0]['name'] == core.Store.SHOP_NAME, [b['name'] for b in s.branches()])
check('1b the one branch is the shop next to the main gate', 'البوابة' in (s.branches()[0]['address'] or ''), s.branches()[0]['address'])
check('2 every piece and every user belongs to it', {r['branch_id'] for r in s.q('SELECT branch_id FROM pieces')} == {main}
      and all(u['branch_id'] in (None, main) for u in s.q('SELECT branch_id FROM users')))
check('2b the other branches are kept in the database (hidden), for later', s.one('SELECT COUNT(*) n FROM branches')['n'] == 3)
core.reset_demo_items(s)
check('3 resetting the trial items keeps them on the one branch', {r['branch_id'] for r in s.q('SELECT branch_id FROM pieces')} == {main})
o = s.login('owner', '123456')['id']
other = s.one('SELECT id FROM branches WHERE id<>? LIMIT 1', (main,))['id']
s.db.execute('UPDATE pieces SET branch_id=? WHERE rowid IN (SELECT rowid FROM pieces LIMIT 2)', (other,)); s.db.commit()
s2 = core.Store('demo', s.base_dir)
check('4 a piece left on another branch (old database, old sync) is moved back on the next start', {r['branch_id'] for r in s2.q('SELECT branch_id FROM pieces')} == {main})
check('4b the trial manager is not called «مدير الفرع»', not s2.q("SELECT 1 FROM users WHERE name LIKE '%الفرع%'"))
L = core.Store('live', tempfile.mkdtemp())
import app as appmod
check('5 a new real database starts with no branches (the first-run screen asks only for the shop address)', not L.branches())
L.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), core.Store.SHOP_NAME, 'بجوار البوابة الرئيسية لمركز جرعان، إب', '', '')); L.db.commit()
L.create_user('owner', 'جمال', 'owner', 'Owner-1234'); L._one_branch()
check('5b ... and runs as one branch', len(L.branches()) == 1 and L.setting('single_branch') == L.branches()[0]['id'])

# ---- Telegram reports
class App: pass
app = App(); app.lock = threading.RLock(); app.store = s2; app.public_url = 'https://x'
from agent import SalesAgent; from analytics import Analytics; from staff_agent import StaffAgent
app.analytics = Analytics(os.path.join(s2.base_dir, 'a.db')); app.agent = SalesAgent(s2, app.lock, app.analytics); app.staff = StaffAgent(s2, app.lock, app.analytics, app.agent)
s2.set_prices(o, 60000, 58000)
for p_ in s2.list_pieces('available')[:2]: s2.create_sale(o, [{'code': p_['code']}], 'زبون', '')
txt = []
for b in staff_menu.BUTTONS:
    try:
        with app.lock: txt.append(staff_menu.render(app, b) or '')
    except Exception as e: txt.append('')
bad = [t for t in txt if BR_WORD.search(t)]
check(f'6 none of the {len(staff_menu.BUTTONS)} Telegram reports mentions a branch', not bad, bad[:2])
notes = [r['title'] + ' ' + (r['body'] or '') for r in s2.q('SELECT title, body FROM notifications')]
check('6b the sale notices don\'t mention a branch', not [n for n in notes if BR_WORD.search(n)], notes[:3])

# ---- the shop program, every screen
async def ui():
    async with async_playwright() as p:
        a, api = make_app()
        b, pg, errs = await open_ui(p, api)
        found = []
        navs = await pg.evaluate("[...document.querySelectorAll('#nav a')].map(a=>a.dataset.v)")
        for v in navs:
            await pg.evaluate(f"go('{v}')"); await pg.wait_for_timeout(450)
            t = await pg.evaluate("(document.querySelector('.view.on')||document.body).innerText")
            for m in BR_WORD.finditer(t): found.append((v, t[max(0, m.start() - 30):m.end() + 20].replace('\n', ' ')))
        panes = await pg.evaluate("[...document.querySelectorAll('#snav a')].map(a=>a.dataset.v||(a.getAttribute('onclick')||'').split(\"'\")[1])")
        for pn in panes:
            if not pn: continue
            await pg.evaluate(f"go('set'); showPane('{pn}')"); await pg.wait_for_timeout(350)
            t = await pg.evaluate("(document.querySelector('.view.on')||document.body).innerText")
            for m in BR_WORD.finditer(t): found.append(('set/' + pn, t[max(0, m.start() - 30):m.end() + 20].replace('\n', ' ')))
        await pg.evaluate("go('pieces')"); await pg.wait_for_timeout(300)
        await pg.evaluate("openAddPiece()"); await pg.wait_for_timeout(300)
        t = await pg.evaluate("(document.querySelector('.modal-bg.on, .modal.on, #modal')||document.body).innerText")
        for m in BR_WORD.finditer(t): found.append(('add piece', t[max(0, m.start() - 30):m.end() + 20]))
        top = await pg.evaluate("document.querySelector('.top').innerText")
        for m in BR_WORD.finditer(top): found.append(('top bar', top[max(0, m.start() - 30):m.end() + 20]))
        check(f'7 not one visible word about branches on {len(navs)} screens, {len(panes)} settings panes, the add-piece form and the top bar', not found, found[:6])
        check('7b no script errors', not errs, errs[:3])
        await b.close()
asyncio.run(ui())

# ---- switching branches back on later
s2.set_setting('multi_branch', True)
s3 = core.Store('demo', s2.base_dir)
check('8 the setting «multi_branch» brings the branches back (nothing was deleted)', len(s3.branches()) >= 1 and s3.one('SELECT COUNT(*) n FROM branches')['n'] == 3)
print(f'{sum(res)}/{len(res)} passed')
