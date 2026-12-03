"""Static guard: every .py compiles, and no function uses a name that it imports locally somewhere it is not guaranteed to have run yet
(before the import, or outside the if/try block holding it). That made `core` an unbound local and broke the sync on 2026-12-03."""
import ast, glob, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = []
OK = '# lint-ok'      # on an import line whose later use is guarded by the same condition (reviewed by hand)
def end(n): return getattr(n, 'end_lineno', n.lineno)
for f in sorted(glob.glob(os.path.join(ROOT, '*.py')) + glob.glob(os.path.join(ROOT, 'tests', '*.py'))):
    try:
        src = open(f, encoding='utf-8').read(); t = ast.parse(src, f); lines = src.split('\n')
    except SyntaxError as e:
        bad.append(f'{os.path.basename(f)}: syntax error {e}'); continue
    for fn in ast.walk(t):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        parent = {}
        for p in ast.walk(fn):
            for c in ast.iter_child_nodes(p): parent[c] = p
        imps = []
        for n in ast.walk(fn):
            names = []
            if isinstance(n, ast.Import): names = [(a.asname or a.name).split('.')[0] for a in n.names]
            elif isinstance(n, ast.ImportFrom): names = [a.asname or a.name for a in n.names]
            if names and OK not in lines[n.lineno - 1]:
                blk = parent.get(n)
                top = blk is fn
                lo, hi = (n.lineno, end(fn)) if top else (blk.lineno, end(blk))    # where the name is surely bound
                imps += [(nm, lo, hi, n.lineno) for nm in names]
        for nm, lo, hi, ln in imps:
            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id == nm and not (lo <= n.lineno <= hi):
                    if any(o[0] == nm and o[1] <= n.lineno <= o[2] for o in imps): continue     # covered by another import of the same name
                    bad.append(f'{os.path.basename(f)}:{n.lineno} {fn.name}(): «{nm}» is imported locally at line {ln} but used where it may not be bound')
print('FAIL ' + '\n'.join(sorted(set(bad))) if bad else 'PASS every file compiles and no function uses a locally imported name outside its import')
sys.exit(1 if bad else 0)
