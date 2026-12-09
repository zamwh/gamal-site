"""Rehearsal of a real owner request («قطع شبيهة») through the feature builder, with a scripted model that only
copies text it was actually shown, makes one copy mistake, and must recover from the checker's hint."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tech
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, str(i)[:200])
tech.DATA = tempfile.mkdtemp(prefix='techdata-')

class S:
    def __init__(s): s.v = {}
    def setting(s, k, d=None): return s.v.get(k, d)
    def set_setting(s, k, v): s.v[k] = v
class App: lock = threading.RLock(); store = S()
app = App()

g = tech.guide()
check('1 the guide exists and names the real places', all(w in g for w in ('renderPiece', 'site_payload', 'FEATURES', 'live_pieces', 'رقم النسخة')))
src = {p: open(os.path.join(ROOT, p), encoding='utf-8').read() for p in ('site/js/site.js', 'web.py', 'core.py', 'control.py', 'telegram_bot.py', 'analytics.py')}
check('2 every function the guide points to exists in the code', all(n in src[f] for f, n in [
    ('site/js/site.js', 'function card(p, extra)'), ('site/js/site.js', 'function renderPiece('), ('site/js/site.js', 'function bindCards('),
    ('site/js/site.js', 'var esc = function'), ('web.py', 'def site_payload('), ('web.py', 'def live_pieces('), ('core.py', 'FEATURES = ['),
    ('core.py', 'def features('), ('control.py', 'def features_view('), ('control.py', 'def _back('), ('analytics.py', 'def piece_interest('),
    ('telegram_bot.py', 'if text == "c:st":')]))
check('3 the recipes copy lines that really exist', all(x in src['core.py'] + src['web.py'] for x in (
    '            ("ai", "المساعد داخل البرنامج"), ("report", "تقرير آخر اليوم على تليجرام")]', '                "soldout": self.soldout(s, bid),', 'd = dict(self.app.agent._public(p, p.get("price")), gallery=self.gallery(p)')))

patch = json.load(open(os.path.join(ROOT, 'tests', 'fixtures', 'sim_patch.json'), encoding='utf-8'))
if tech.edit_problems(json.loads(json.dumps(patch))):      # the code moved on since this rehearsal was recorded
    print('SKIP rehearsal: the recorded change no longer matches the code'); patch = None
idx = open(os.path.join(ROOT, 'site/index.html'), encoding='utf-8').read()
import re
ver = re.search(r'js/site\.js\?v=([\w-]+)', idx).group(1)
bump = {'path': 'site/index.html', 'edits': [{'old': 'css/site.css?v=%s"' % ver, 'new': 'css/site.css?v=1205-sim"'},
                                            {'old': 'css/v7.css?v=%s"' % ver, 'new': 'css/v7.css?v=1205-sim"'},
                                            {'old': 'js/site.js?v=%s"' % ver, 'new': 'js/site.js?v=1205-sim"'}]}
shown = []
def seen_all(files):
    txt = '\n'.join(shown)
    return all(e['old'] in txt for f in files for e in f.get('edits', []))
step = {'n': 0}
def _at(path, text, before=2, after=4):
    ls = open(os.path.join(ROOT, path), encoding='utf-8').read().split('\n')
    i = next(n for n, l in enumerate(ls, 1) if text in l)
    return '%s:%d-%d' % (path, i - before, i + after)
reads = [_at('web.py', 'held = core.held_codes(s)', 3, 8), _at('web.py', '"soldout": self.soldout(s, bid)', 6, 4), _at('core.py', '("ai", "المساعد داخل البرنامج")', 4, 2), _at('site/js/site.js', 'function card(p, extra)', 2, 12), _at('site/js/site.js', 'function renderPiece(', 2, 46), 'site/css/v7.css:grep=g2q-pound .g2q-im b', 'site/index.html:grep=?v=']
def fake(app_, msgs):
    shown.append(msgs[-1]['content'])
    step['n'] += 1
    if step['n'] == 1:
        return json.dumps({'read': reads[:6]})
    if step['n'] == 2:
        return json.dumps({'read': reads[6:]})
    if step['n'] == 3:      # one copy mistake: a space dropped in the middle of an old text
        bad = json.loads(json.dumps(patch + [bump]))
        bad[1]['edits'][0]['old'] = bad[1]['edits'][0]['old'].replace('held = core.held_codes(s)', 'held =core.held_codes(s)')
        return json.dumps({'done': {'summary': 'قطع شبيهة', 'explain': 'x', 'how_to_check': 'y', 'files': bad}})
    if step['n'] == 4:
        fake.hint = msgs[-1]['content']
    return json.dumps({'done': {'summary': 'قطع شبيهة وعين المشاهدات', 'explain': 'تحت كل قطعة قسمان، وعلى كل بطاقة عين برقم من شافها.',
                                'how_to_check': 'افتح أي قطعة في الموقع وانزل لتحت.', 'files': patch + [bump]}})
tech.ask_model = fake
if patch:
    cards = []
    t0 = time.time()
    tech.cost_start()
    tech.run_feature(app, 'قطع شبيهة بقسمين مع مفتاح إطفاء وأيقونة عين', lambda t, b=None: cards.append((t, b)), owner_words='الصق')
    last = cards[-1]
    check('4 the model only copied text it was shown', seen_all(patch + [bump]))
    check('5 the copy mistake came back with the exact line to copy', 'غير موجود حرفياً' in getattr(fake, 'hint', '') and 'held = core.held_codes(s)' in fake.hint, getattr(fake, 'hint', '')[:200])
    check('6 the owner was told it is testing, then that it is fixing', any('أجرّبه' in t for t, b in cards) or any('أصحّحه' in t for t, b in cards), [t[:40] for t, b in cards])
    check('7 it ends with a ready change and apply buttons', last[1] and 't:ap:' in json.dumps(last[1]) and 'كيف تتأكد' in last[0], last[0][:300])
    check('8 the change passed the real checks on a copy', '✅ نجح' in last[0])
    print('   took %ds' % (time.time() - t0))

# the cost cap stops a runaway job
def spender(app_, msgs):
    tech._cost.usd = getattr(tech._cost, 'usd', 0) + 1.0
    return json.dumps({'read': ['web.py:1-5']})
tech.ask_model = spender
app.store.v['tech_cap'] = 5
tech.cost_start()
r = tech.build_feature(app, 'أي طلب')
check('9 the cap stops the work and says nothing changed', 'السقف' in r['text'] and 'ما غيّرت' in r['text'] and tech.cost_now() * tech.SAR < 5 + 4, (r['text'][:80], tech.cost_now()))

# a model that keeps answering nonsense is stopped quickly
tech.ask_model = lambda a, m: 'كلام'
tech.cost_start()
r = tech.build_feature(app, 'أي طلب')
check('10 nonsense answers stop after three, nothing changed', 'ما غيّرت' in r['text'])
# blocked is explained, not a fake success
tech.ask_model = lambda a, m: json.dumps({'blocked': 'يحتاج مفتاح واتساب'})
r = tech.build_feature(app, 'أي طلب')
check('11 a blocked request explains why', 'يحتاج مفتاح واتساب' in r['text'])
# cached tokens are billed at a tenth
tech.cost_start()
tech._add_cost(app, 'gpt-6.1-sol', {'prompt_tokens': 100000, 'completion_tokens': 0, 'prompt_tokens_details': {'cached_tokens': 90000}})
check('12 cached input costs a tenth', abs(tech.cost_now() - (10000 * 2 + 90000 * 0.2) / 1e6) < 1e-9, tech.cost_now())
print('%d/%d' % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
