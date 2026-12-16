"""NFC cards: VIP (making discount) and gift (prepaid balance) — issue, reader formats, spend, top-up, refund on void, limits."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, cards
from app import App, Api
from core import GoldError
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
def raises(fn, *a, **k):
    try: fn(*a, **k)
    except GoldError as e: return str(e)
    return None
d = tempfile.mkdtemp(); core.BASE_DIR = d
app = App.__new__(App)
import threading; app.lock = threading.RLock(); app.server = None; app._sync = object()
app.store = core.Store('demo', d); app.analytics = None
from agent import SalesAgent
app.agent = SalesAgent(app.store, app.lock, None)
s = app.store; api = Api(app)
api.login("owner", "123456")
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
sel = s.one("SELECT id FROM users WHERE username='seller'")["id"]
import ops; ops.open_shift(s, own, 0)              # selling needs the shift open
pcs = [p for p in s.list_pieces("available")][:4]

# issue
g = cards.issue(s, own, {"kind": "gift", "uid": "04:A1:B2:C3", "amount": 500000, "holder_name": "سارة"})
check("1 gift card issued with its balance, number GFT-0001", g["balance"] == 500000 and g["number"] == "GFT-0001" and g["history"][0]["kind"] == "issue", g)
v = cards.issue(s, own, {"kind": "vip", "uid": "0x99887766", "discount_pct": 10, "holder_name": "أحمد", "holder_phone": "770088801"})
check("2 VIP card issued with its percentage", v["discount_pct"] == 10 and v["number"] == "VIP-0001", v)
check("3 same card twice refused", raises(cards.issue, s, own, {"kind": "gift", "uid": "04A1B2C3", "amount": 1}), "")
check("4 a seller cannot issue", raises(cards.issue, s, sel, {"kind": "gift", "uid": "FFEEDDCC", "amount": 1000}), "")
check("5 VIP without a name / percent out of range / gift without amount refused",
      raises(cards.issue, s, own, {"kind": "vip", "uid": "AAAA1111", "discount_pct": 10}) and raises(cards.issue, s, own, {"kind": "vip", "uid": "AAAA1111", "discount_pct": 80, "holder_name": "x"})
      and raises(cards.issue, s, own, {"kind": "gift", "uid": "AAAA1111", "amount": 0}), "")

# reader formats
check("6 lookup by hex typed lowercase with separators", cards.find(s, "04-a1-b2-c3")["number"] == "GFT-0001")
check("7 lookup when the reader prints the bytes reversed", cards.find(s, "C3B2A104")["number"] == "GFT-0001")
check("8 lookup when the reader prints a decimal number", cards.find(s, str(int("C3B2A104", 16)))["number"] == "GFT-0001" and cards.find(s, str(int("04A1B2C3", 16)))["number"] == "GFT-0001")
check("9 lookup by the printed number, and an unknown card is not found", cards.find(s, "vip-0001")["number"] == "VIP-0001" and cards.find(s, "DEADBEEF") is None)

# top up / spend
cards.topup(s, sel, "04A1B2C3", 100000)
check("10 top-up adds to the balance", cards.find(s, "04A1B2C3")["balance"] == 600000)
check("11 top-up on a VIP card refused", raises(cards.topup, s, own, "99887766", 1000))
check("12 spending more than the balance refused, balance unchanged", raises(cards.spend, s, own, "04A1B2C3", 700000) and cards.find(s, "04A1B2C3")["balance"] == 600000)

# a sale paid from the gift card
code = pcs[0]["code"]
inv = api.create_sale({"customer_name": "عميل", "items": [{"code": code}], "gift_card": "04A1B2C3", "gift_amount": 200000})
check("13 sale paid partly from the gift card: balance drops, invoice says so", inv["ok"] and inv["data"]["card_paid"] == 200000 and cards.find(s, "04A1B2C3")["balance"] == 400000, inv)
no = api.create_sale({"customer_name": "عميل", "items": [{"code": pcs[1]["code"]}], "gift_card": "04A1B2C3", "gift_amount": 9_000_000})
check("14 asking more than the balance fails and sells nothing", not no["ok"] and s.piece(pcs[1]["code"])["status"] == "available", no)
# void -> refund
s.void_invoice(own, inv["data"]["number"], "اختبار")
check("15 voiding the invoice returns the money to the card, once", cards.find(s, "04A1B2C3")["balance"] == 600000, cards.find(s, "04A1B2C3")["balance"])
cards.refund(s, own, inv["data"]["number"])
check("16 a second refund attempt adds nothing", cards.find(s, "04A1B2C3")["balance"] == 600000)
# blocked
cards.set_status(s, own, "04A1B2C3", "blocked")
check("17 a blocked card cannot pay or be topped up", raises(cards.check_spend, s, "04A1B2C3", 1000) and raises(cards.topup, s, own, "04A1B2C3", 1000))
cards.set_status(s, own, "04A1B2C3", "active")

# VIP discount on a sale
p = s.piece(pcs[1]["code"]); mk = s.piece_price(p)["making"]
cap = round(mk * .10, 2)
ok = api.create_sale({"customer_name": "عميل", "items": [{"code": pcs[1]["code"]}], "vip_card": "99887766", "adjust_amount": -cap})
check("18 VIP discount up to its percentage of the making is accepted", ok["ok"] and abs(ok["data"]["adjust_amount"] + cap) < 1 and "VIP" in ok["data"]["adjust_reason"], ok)
bad = api.create_sale({"customer_name": "عميل", "items": [{"code": pcs[2]["code"]}], "vip_card": "99887766", "adjust_amount": -(s.piece_price(s.piece(pcs[2]["code"]))["making"] * .5)})
check("19 a bigger discount than the card allows is refused", not bad["ok"] and s.piece(pcs[2]["code"])["status"] == "available", bad)
bad2 = api.create_sale({"customer_name": "عميل", "items": [{"code": pcs[2]["code"]}], "vip_card": "04A1B2C3", "adjust_amount": -1000})
check("20 a gift card cannot be used as VIP", not bad2["ok"], bad2)
lst = cards.listing(s, "سارة")
check("21 search finds the card by holder name", len(lst) == 1 and lst[0]["number"] == "GFT-0001")
adj = cards.adjust(s, own, "04A1B2C3", 123000, "تصحيح")
check("22 owner can correct a balance with a reason, logged in history", adj["balance"] == 123000 and adj["history"][0]["kind"] == "adjust" and raises(cards.adjust, s, sel, "04A1B2C3", 1, "x"), adj)
print("%d/%d passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
