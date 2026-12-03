"""Static guard: every .py compiles, and no function imports a name locally that it already uses (or that is imported at module level and used in it
before the local import): that made `core` an unbound local and broke the sync on 2026-12-03."""
import ast, glob, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = []
for f in sorted(glob.glob(os.path.join(ROOT, '*.py')) + glob.glob(os.path.join(ROOT, 'tests', '*.py'))):
    try:
        t = ast.parse(open(f, encoding='utf-8').read(), f)
    except SyntaxError as e:
        bad.append(f'{os.path.basename(f)}: syntax error {e}'); continue
    for fn in ast.walk(t):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        first = {}
        for n in ast.walk(fn):
            names = []
            if isinstance(n, ast.Import): names = [(a.asname or a.name).split('.')[0] for a in n.names]
            elif isinstance(n, ast.ImportFrom): names = [a.asname or a.name for a in n.names]
            for nm in names: first[nm] = min(first.get(nm, 10 ** 9), n.lineno)
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in first and n.lineno < first[n.id]:
                bad.append(f'{os.path.basename(f)}:{n.lineno} {fn.name}(): «{n.id}» used before its local import at line {first[n.id]}')
print('FAIL ' + '\n'.join(bad) if bad else 'PASS every file compiles and no local import shadows an earlier use')
sys.exit(1 if bad else 0)
