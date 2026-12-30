"""Dec 2026: sets (each part its own piece and barcode, sold alone or together; a set only while its chain and earrings
are in stock), lengthening/shortening at the sale (sold at the new weight; the cut gold stays with the shop), the same
reaching the server through the sync, the set on the website, and the ink strength (invoices and Zebra labels)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import invoice_render, label_print, shop_ai
from core import GoldError
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
own = s.one("SELECT id FROM users WHERE username='owner'")["id"]
gp = s.gram_price(21, "sell")

# ---- sets
try:
    s.create_set(own, "طقم بدون سلسلة", [{"slot": "حلق", "weight": 5}, {"slot": "خاتم", "weight": 3}])
    check('1 a set without its chain is refused', False)
except GoldError as e:
    check('1 a set without its chain is refused', 'سلسلة' in str(e), e)
st = s.create_set(own, "طقم الوردة", [{"slot": "سلسلة", "weight": 20.5}, {"slot": "حلق", "weight": 6.25}, {"slot": "خاتم", "weight": 3},
                                        {"slot": "حزام", "weight": 0}], making_mode="gram", making_value=3000)
codes = [p["code"] for p in st["pieces"]]
check('2 one piece per part with its own code; an empty part is left out; base present → a set',
      len(codes) == 3 and len(set(codes)) == 3 and st["alive"] and [p["set_slot"] for p in st["pieces"]] == ["سلسلة", "حلق", "خاتم"]
      and st["code"].startswith("SET"), st)
check('3 each piece priced on its own (weight × today + making)', st["pieces"][0]["price"] == round(20.5 * gp + 20.5 * 3000), st["pieces"][0]["price"])
check('4 the pieces list finds them by the set\'s name', set(codes) <= {p["code"] for p in s.list_pieces(search="طقم الوردة")})
ring = codes[2]
inv = s.create_sale(own, [{"code": ring}], "زبون", "")
st2 = s.set_info(st["code"])
check('5 the ring sold alone: the rest is still a set', st2["alive"] and len(st2["available"]) == 2 and st2["missing"] == ["خاتم"], st2)

# ---- resize: shortening the chain by 2 g
chain = codes[0]
scrap0 = s.one("SELECT COALESCE(SUM(weight),0) w FROM scrap_lots")["w"]
inv = s.create_sale(own, [{"code": chain, "resize": -2}], "زبون", "")
it = inv["items"][0]
check('6 shortened by 2 g: sold as 18.5 g (gold and making on the new weight)', it["weight"] == 18.5 and it["line_total"] == round(18.5 * gp + 18.5 * 3000), it)
check('7 the invoice line says so', 'تقصير 2 جم' in it["description"], it["description"])
import cuts
check('8 the cut 2 g go into the cuttings, not the scrap', cuts.balance(s) == 2.0 and s.one("SELECT COALESCE(SUM(weight),0) w FROM scrap_lots")["w"] == scrap0)
check('9 the piece now weighs what was sold', s.piece(chain)["weight"] == 18.5)
st3 = s.set_info(st["code"])
check('10 the chain gone: no longer a set (the earrings sell alone)', not st3["alive"] and st3["available"] == [codes[1]], st3)
p = s.add_piece(own, "سلسلة", 21, 10, "gram", 1000, s.branches()[0]["id"])
inv = s.create_sale(own, [{"code": p["code"], "resize": 3}], "زبون", "")
check('11 lengthened by 3 g: sold as 13 g, «تطويل 3 جم», 3 g out of the cuttings', inv["items"][0]["weight"] == 13 and 'تطويل 3 جم' in inv["items"][0]["description"]
      and inv["total"] == round(13 * gp + 13 * 1000) and cuts.balance(s) == -1.0)
p = s.add_piece(own, "خاتم", 21, 4, "gram", 1000, s.branches()[0]["id"])
try:
    s.create_sale(own, [{"code": p["code"], "resize": -4}], "زبون", "")
    check('12 a cut to nothing is refused', False)
except GoldError:
    check('12 a cut to nothing is refused', s.piece(p["code"])["status"] == "available")

# ---- the server: the same sale through the sync applies the same new weight; the set fields arrive with the pieces
srv_app, srv_api = H.make_app()
srv = srv_app.store
import pos_sync
srv_own = srv.one("SELECT id FROM users WHERE username='owner'")["id"]
st4 = s.create_set(own, "طقم السلاسل", [{"slot": "سلسلة", "weight": 12}, {"slot": "حلق", "weight": 4}])
for q in st4["pieces"]:
    srv.add_piece(srv_own, q["type"], 21, q["weight"], q["making_mode"], q["making_value"], srv.branches()[0]["id"], code=q["code"])
    srv.db.execute("UPDATE pieces SET set_code=?, set_title=?, set_slot=? WHERE code=?", (q["set_code"], q["set_title"], q["set_slot"], q["code"]))
srv.db.commit()
c0 = st4["pieces"][0]["code"]
inv = s.create_sale(own, [{"code": c0, "resize": -1.5}], "زبون", "")
sale = {"ref": "t1", "codes": [c0], "items": [{"code": c0, "gram_price": inv["items"][0]["gram_price"], "making_total": inv["items"][0]["making"], "resize": -1.5}],
        "customer": "زبون", "number": inv["number"]}
pos_sync._settle_sale(srv, srv_own, srv.branches()[0]["id"], "t1", [c0], sale)
tot = srv.one("SELECT total FROM invoices WHERE kind='sale' ORDER BY created_at DESC LIMIT 1")["total"]
check('13 the server records the same new weight and total', tot == inv["total"] and srv.piece(c0)["weight"] == 10.5, (tot, inv["total"]))

# ---- the website
import web
srv2 = H.make_app()[0]
ss = srv2.store
o2 = ss.one("SELECT id FROM users WHERE username='owner'")["id"]
st5 = ss.create_set(o2, "طقم الهلال", [{"slot": "سلسلة", "weight": 15}, {"slot": "حلق", "weight": 5}, {"slot": "كف", "weight": 9}], making_value=2000)
pieces = [dict(srv2.agent._public(p), set_code=p.get("set_code"), set_slot=p.get("set_slot"), _set_title=p.get("set_title"))
          for p in ss.list_pieces() if p.get("set_code") == st5["code"]]
sets = web.Server.live_sets(pieces)
check('14 on the site: one set card with its pieces, the total weight and price, no word about anything missing',
      len(sets) == 1 and sets[0]["set"] and sets[0]["title"] == "طقم الهلال" and sets[0]["weight"] == 29 and len(sets[0]["items"]) == 3
      and sets[0]["price"] == sum(p["price"] for p in pieces) and all(p.get("set_title") == "طقم الهلال" for p in pieces), sets)
pieces2 = [p for p in pieces if p.get("set_slot") != "كف"]
sets = web.Server.live_sets(pieces2)
check('15 the hand piece sold: still a set, with what is there', len(sets) == 1 and sets[0]["parts"] == ["سلسلة", "حلق"], sets)
pieces3 = [p for p in pieces if p.get("set_slot") != "سلسلة"]
sets = web.Server.live_sets(pieces3)
check('16 the chain sold: the set disappears and its pieces are plain pieces', sets == [] and all(not p.get("set_code") for p in pieces3), pieces3)

# ---- ink
from PIL import Image
img = Image.new("RGB", (10, 10), (100, 150, 200))
lo, hi = invoice_render.ink(img, -20).getpixel((0, 0)), invoice_render.ink(img, 20).getpixel((0, 0))
check('17 «20% less ink» lightens every dot by a fifth (white stays white)', lo == (131, 171, 211) and invoice_render.ink(Image.new("RGB", (2, 2), (255, 255, 255)), -30).getpixel((0, 0)) == (255, 255, 255), lo)
check('18 «20% more» deepens it', all(h < c for h, c in zip(hi, (100, 150, 200))), hi)
check('19 normal leaves the page as it is', invoice_render.ink(img, 0) is img)
z = label_print.zpl(Image.new("1", (16, 8), 1), 1, -20).decode()
check('20 Zebra labels: lighter → ^MD-12; normal → no darkness command', '^MD-12' in z and '^MD' not in label_print.zpl(Image.new("1", (16, 8), 1), 1, 0).decode(), z[:40])
A = shop_ai.ShopAssistant(s, app.lock, None)
d, card = A.t_adjust_print(ink_change_percent=-20)
check('21 the assistant: «خلّ الحبر أقل 20%» → the ink change on the print settings', card["params"]["ink"] == -20, card)
d, card = A.t_adjust_print(label_ink_change_percent=15)
check('22 and for the labels', card["params"]["label_ink"] == 15, card)
print(f"{sum(res)}/{len(res)} passed")
