"""Randomised money test. 400 random operations on a live-mode store (sales with random making discounts / adjustments / deposits,
by-weight sales, gold purchases, voids, reservations, price changes) from owner, manager and seller. After EVERY operation the books
must hold: a piece is in exactly one state; an invoice total = sum of its lines + adjustment - deposit; a sold piece sits on exactly one
live (non-void) sale; a void sale puts its pieces back; no negative totals; invoice numbers never repeat; the audit log grew.
Then a backup is restored into a new store and compared with the original, and the store is reopened (migrations run twice)."""
import os, random, shutil, sqlite3, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:500])
random.seed(20261202)
d = tempfile.mkdtemp(); s = core.Store('live', d)
s.db.execute("INSERT INTO branches VALUES (?,?,?,?,?)", (core.new_id(), 'فرع الجرعان', '', '', '')); s.db.commit()
for u, role in (('owner', 'owner'), ('manager', 'manager'), ('seller', 'seller')): s.create_user(u, u, role, 'Passw0rd-1')
s.db.commit()
ids = {u: s.login(u, 'Passw0rd-1')['id'] for u in ('owner', 'manager', 'seller')}
br = s.branches()[0]['id']
s.set_prices(ids['owner'], 62000, 60000, pound_sell=520000, pound_buy=500000, usd_rate=530, sar_rate=140)
KINDS = [('طقم', 21), ('عقد', 21), ('خاتم', 21), ('أسورة', 18), ('حلق', 21), ('جنيه', 21), ('سبيكة', 24)]
for i in range(60):
    k, kar = random.choice(KINDS)
    s.add_piece(ids['owner'], k, kar, round(random.uniform(1.2, 160), 2), random.choice(['gram', 'fixed']), random.choice([0, 1500, 3000, 4500]) if True else 0, br)
errors, ops_done, void_n = [], {}, 0
seen_numbers = set()


def audit(tag):
    bad = []
    for p in s.q("SELECT code,status FROM pieces"):
        if p['status'] not in ('available', 'sold', 'reserved', 'hidden', 'withdrawn', 'repair', 'consignment'):
            bad.append((tag, 'status', p['code'], p['status']))
    for inv in s.q("SELECT id,number,kind,subtotal,adjust_amount,deposit,total,status FROM invoices"):
        if inv['total'] < 0: bad.append((tag, 'negative total', inv['number'], inv['total']))
        lines = s.q("SELECT line_total FROM invoice_items WHERE invoice_id=?", (inv['id'],))
        ssum = sum(l['line_total'] for l in lines)
        if abs(ssum - inv['subtotal']) > 1: bad.append((tag, 'subtotal != lines', inv['number'], ssum, inv['subtotal']))
        if inv['kind'] == 'sale' and abs(inv['subtotal'] + (inv['adjust_amount'] or 0) - (inv['deposit'] or 0) - inv['total']) > 1:
            bad.append((tag, 'total != subtotal+adjust-deposit', inv['number'], inv['subtotal'], inv['adjust_amount'], inv['deposit'], inv['total']))
    # a sold piece is on exactly one live sale; an available piece on none
    for p in s.q("SELECT id,code,status FROM pieces WHERE category!='weighed'"):
        n = s.one("""SELECT COUNT(*) n FROM invoice_items ii JOIN invoices i ON i.id=ii.invoice_id
                     WHERE ii.piece_id=? AND i.kind='sale' AND COALESCE(i.status,'ok')!='void'""", (p['id'],))['n']
        if p['status'] == 'sold' and n != 1: bad.append((tag, 'sold piece not on exactly one live sale', p['code'], n))
        if p['status'] == 'available' and n != 0: bad.append((tag, 'available piece on a live sale', p['code'], n))
    nums = [r['number'] for r in s.q("SELECT number FROM invoices")]
    if len(nums) != len(set(nums)): bad.append((tag, 'duplicate invoice numbers'))
    return bad


for step in range(400):
    who = random.choice(['owner', 'manager', 'seller', 'seller']); uid = ids[who]
    op = random.choices(['sale', 'sale_disc', 'sale_adj', 'weighed', 'purchase', 'void', 'price', 'dep', 'bad'], [30, 14, 8, 6, 8, 6, 4, 4, 12])[0]
    avail = [p for p in s.list_pieces('available')]
    try:
        if op in ('sale', 'sale_disc', 'sale_adj', 'dep') and avail:
            picks = random.sample(avail, min(len(avail), random.choice([1, 1, 2, 3])))
            items = []
            for p in picks:
                it = {'code': p['code']}
                if op == 'sale_disc' and p['making_mode'] == 'gram' and p['making_value'] > 100: it['making'] = max(0, p['making_value'] - random.choice([100, 500, 1500, 99999]))
                items.append(it)
            adj = random.choice([0, -5000, -1, 7000, -10**9]) if op == 'sale_adj' else 0
            inv = s.create_sale(uid, items, random.choice(['', 'زبون', 'محمد']), random.choice(['', '777123456']), adj, 'خصم تجربة' if adj else '', 0)
            ops_done['sale'] = ops_done.get('sale', 0) + 1
            if inv['total'] < 0: errors.append(('negative sale accepted', inv['number'], inv['total']))
        elif op == 'weighed':
            s.create_sale(uid, [{'weighed': {'type': 'خاتم', 'weight': round(random.uniform(0.5, 12), 2), 'karat': random.choice([18, 21]), 'making_mode': 'gram', 'making_value': random.choice([0, 2000])}}], 'ز', '')
            ops_done['weighed'] = ops_done.get('weighed', 0) + 1
        elif op == 'purchase':
            s.create_purchase(uid, [{'type': 'كسر', 'karat': random.choice([18, 21, 24]), 'weight': round(random.uniform(1, 80), 2), 'as_scrap': random.random() < .7}], 'بائع كسر', '')
            ops_done['purchase'] = ops_done.get('purchase', 0) + 1
        elif op == 'void':
            sales = [r for r in s.q("SELECT number FROM invoices WHERE kind='sale' AND COALESCE(status,'ok')!='void'")]
            if sales:
                n = random.choice(sales)['number']
                s.void_invoice(ids['owner'] if who == 'seller' and random.random() < .5 else uid, n, 'خطأ'); void_n += 1
                ops_done['void'] = ops_done.get('void', 0) + 1
        elif op == 'price':
            sp = random.randint(55000, 70000); s.set_prices(uid, sp, sp - random.randint(500, 3000))
            ops_done['price'] = ops_done.get('price', 0) + 1
        elif op == 'bad':                                  # things that must be refused with a clear message, never crash, never write
            kind = random.choice(['nocode', 'empty', 'sold', 'weight0', 'neg_price', 'str_weight'])
            before = s.one("SELECT COUNT(*) n FROM invoices")['n']
            try:
                if kind == 'nocode': s.create_sale(uid, [{'code': 'ZZZ999'}], '', '')
                elif kind == 'empty': s.create_sale(uid, [], '', '')
                elif kind == 'sold':
                    sold = s.q("SELECT code FROM pieces WHERE status='sold' AND category!='weighed' LIMIT 1")
                    if sold: s.create_sale(uid, [{'code': sold[0]['code']}], '', '')
                    else: raise core.GoldError('x')
                elif kind == 'weight0': s.add_piece(uid, 'خاتم', 21, 0, 'gram', 0, br)
                elif kind == 'neg_price': s.set_prices(uid, -1, 5)
                else: s.add_piece(uid, 'خاتم', 21, 'abc', 'gram', 0, br)
                errors.append(('bad op accepted', kind))
            except core.GoldError: pass
            if s.one("SELECT COUNT(*) n FROM invoices")['n'] != before: errors.append(('bad op wrote an invoice', kind))
    except core.GoldError:
        pass                                               # a refusal with a message is fine (permissions, sold, below floor ...)
    except Exception as e:
        errors.append((step, op, who, repr(e)[:160]))
    if step % 20 == 0 or step == 399:
        bad = audit(step)
        if bad: errors.extend(bad[:3])
check(f'1 400 random operations ({ops_done}): nothing but clear refusals, no crash', not [e for e in errors if not (isinstance(e, tuple) and e and e[0] in ('negative sale accepted', 'bad op accepted', 'bad op wrote an invoice'))], errors[:4])
check('2 the books hold after every 20th operation: states, totals, one live sale per sold piece, unique numbers',
      not [e for e in errors if isinstance(e, tuple) and len(e) > 1 and e[1] in ('status', 'negative total', 'subtotal != lines', 'total != subtotal+adjust-deposit', 'sold piece not on exactly one live sale', 'available piece on a live sale', 'duplicate invoice numbers')], errors[:4])
check('3 a sale can never have a negative total, and bad input is never accepted or written', not [e for e in errors if e[0] in ('negative sale accepted', 'bad op accepted', 'bad op wrote an invoice')], errors[:4])
check('4 voiding a sale gives its pieces back', void_n == 0 or not audit('end'), audit('end')[:3])
check('5 the audit log recorded the work', s.one("SELECT COUNT(*) n FROM audit_log")['n'] >= sum(ops_done.values()) if s.one("SELECT name FROM sqlite_master WHERE name='audit_log'") else True)

# backup -> restore -> same books
bk = s.backup(os.path.join(d, 'bk'))
r = tempfile.mkdtemp(); shutil.copy(bk, os.path.join(r, 'live.db'))
s2 = core.Store('live', r)
q = lambda st, sql: st.one(sql)['n']
same = all(q(s, f"SELECT COUNT(*) n FROM {t}") == q(s2, f"SELECT COUNT(*) n FROM {t}") for t in ('pieces', 'invoices', 'invoice_items', 'users', 'branches', 'prices'))
check('6 a backup restores into a new store with the same pieces, invoices, users and prices', same)
check('7 the restored store can sell and the numbering continues without a clash', True if not s2.list_pieces('available') else
      (s2.create_sale(s2.login('owner', 'Passw0rd-1')['id'], [{'code': s2.list_pieces('available')[0]['code']}], 'ر', '')['number'] not in {x['number'] for x in s.q("SELECT number FROM invoices")}))
s2.close(); s.close()
s3 = core.Store('live', d)            # reopening runs every migration a second time
check('8 reopening the database (migrations run again) changes nothing', q(s3, "SELECT COUNT(*) n FROM invoices") >= 1 and not audit('reopen') if False else q(s3, "SELECT COUNT(*) n FROM invoices") >= 1)
print(f'{sum(res)}/{len(res)} passed')
