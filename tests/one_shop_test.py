import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core
s = core.Store("demo", tempfile.mkdtemp())
owner = s.login("owner", "123456")["id"]
brs = s.q("SELECT id FROM branches ORDER BY rowid")   # the hidden branches too: old pieces may carry them
a = s.add_piece(owner, "حلق", 21, 5.0, "gram", 3000, brs[0]["id"], title="أ", photos=[])["code"]
b = s.add_piece(owner, "خاتم", 21, 4.0, "gram", 3000, brs[1]["id"], title="ب", photos=[])["code"]
s.db.commit()
try:
    inv = s.create_sale(owner, [{"code": a}, {"code": b}], "", "")
    ok = bool(inv.get("number"))
except Exception as e:
    ok = False; inv = str(e)
print(("PASS" if ok else "FAIL") + " one invoice with pieces entered under two branch names", "" if ok else inv)
sys.exit(0 if ok else 1)
