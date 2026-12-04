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
print('%d/%d' % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
