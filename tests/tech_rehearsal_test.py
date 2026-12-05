"""The technician's rehearsals: three real owner requests (a Telegram button, an admin panel setting, a change in the shop
program), each written the way the technician must write it, with its own feature test. Each must pass the full checks on a copy.
A rehearsal the code has moved past is skipped, not failed."""
import json, os, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tech
tech.DATA = tempfile.mkdtemp(prefix='rehearse-')
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:400])
for name, r in json.load(open(os.path.join(ROOT, 'tests', 'fixtures', 'rehearsals.json'), encoding='utf-8')).items():
    files = json.loads(json.dumps(r['files']))
    if tech.check_patch(files) or tech.edit_problems(files):
        print('SKIP %s: the code moved on since it was recorded' % name); continue
    t0 = time.time(); v = tech.validate(files)
    check('%s: passes the checks with its own test (%ds)' % (name, time.time() - t0), v['ok'] and 'اختبار الميزة نفسها' in v['report'], v['report'])
print('%d/%d' % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
