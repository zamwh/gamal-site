import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tech
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, str(i)[:120])
big = tech._file_for('site/js/site.js', 45000)
check('1 a big file arrives as an outline with line numbers, not cut in the middle', 'ملف كبير' in big and 'renderPiece' in big and len(big) < 45000, len(big))
rg = tech._file_for('site/js/site.js:566-570', 45000)
check('2 a line range returns exactly that text', 'function renderPiece' in rg and rg.count('\n') <= 6, rg[:60])
gp = tech._file_for('site/js/site.js:grep=renderPiece', 45000)
check('3 grep returns matching lines with numbers', '566:' in gp, gp[:80])
check('4 forbidden paths stay forbidden with a range', tech._file_for('data/x.py:1-5', 100) == '(ممنوع)' and tech._file_for('../x.py:1-5', 100) == '(ممنوع)')
small = tech._file_for('tech.py:1-3', 45000)
check('5 range works on python files', 'الأسطر 1-3' in small)
picks = tech._tests_for(['core.py', 'web.py', 'site/js/site.js'], '.')
check('6 lint test is always among the picked tests, even when many tests mention the files', 'lint_test.py' in picks and picks[0] in ('control_test.py', 'guard_test.py', 'lint_test.py'), picks[:4])

check("8 the bot no longer cuts a request at 1500 characters", "text[:1500]" not in open("telegram_bot.py", encoding="utf-8").read().split("def _tech_ask")[1].split("def _tech_cb")[0])

# a test that already fails before the change (a library missing on the server) does not block a good change
import tempfile
fb = tempfile.mkdtemp(prefix='techpre-'); os.makedirs(os.path.join(fb, 'tests'))
open(os.path.join(fb, 'm.py'), 'w').write('def price(x):\n    return x * 2   # doubles the price here\n')
open(os.path.join(fb, 'tests', 'lint_test.py'), 'w').write('print("PASS lint")\n')
open(os.path.join(fb, 'tests', 'qr_test.py'), 'w').write('import m  # m.py\nimport qrcode_missing_lib\n')
open(os.path.join(fb, 'tests', 'm_test.py'), 'w').write('import sys, os\nsys.path.insert(0, os.getcwd())\nimport m\nprint("PASS" if m.price(2) in (3, 4) else "FAIL")\nsys.exit(0 if m.price(2) in (3, 4) else 1)\n')
old_base = tech.BASE; tech.BASE = fb
good = [{'path': 'm.py', 'edits': [{'old': 'return x * 2   # doubles the price here', 'new': 'return x + 1   # adds one here'}]}]
v = tech.validate(good, budget=120)
check('9 a test failing before the change too is ignored and named', v['ok'] and 'qr_test.py' in v['report'], v['report'])
bad = [{'path': 'm.py', 'edits': [{'old': 'return x * 2   # doubles the price here', 'new': 'return x * 5   # wrong here'}]}]
v = tech.validate(bad, budget=120)
check('10 a test the change itself breaks still blocks it', not v['ok'] and 'm_test.py' in v['report'], v['report'])
tech.BASE = old_base
print('%d/%d' % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
