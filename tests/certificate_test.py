"""The invoice's QR is the pieces' certificate on the shop's site: photo, kind, weight, karat, the day sold, and nothing about the buyer."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import invoice_link
k = kit()
s = k.store
import pos_sync
pos_sync.keys(s, None)
inv = s.create_sale(k.owner, [{"code": "D000002"}, {"code": "D000004"}], customer_name="أم خالد", customer_phone="967771234567")
check("1 a sale invoice's QR holds the certificate link with its pieces", inv.get("cert") == "https://almshrqigold.com/c/D000002.D000004/" + invoice_link.cert_sig(invoice_link.cert_key(s), "D000002.D000004"), inv.get("cert"))
page = k.server.certificate("d000002.D000004")
check("2 the certificate shows each piece, its weight and karat, and the day it was sold", all(x in page for x in ("D000002", "D000004", "جم", "عيار", "بيعت من محلنا بتاريخ")), page[:300])
check("3 nothing about the buyer", "أم خالد" not in page and "4567" not in page)
check("4 an unknown number is said plainly", "غير مسجل" in k.server.certificate("ZZ999"))
import urllib.request
k.server.start(); base = "http://127.0.0.1:%d" % k.server.httpd.server_address[1]; g1 = invoice_link.cert_sig(invoice_link.cert_key(s), "D000001")
r = [urllib.request.urlopen(base + u) for u in ("/C/D000001/" + g1.upper(), "/c/D000001/" + g1)]
check("5 the site answers the certificate link (capitals too)", all(x.status == 200 and "text/html" in x.headers["content-type"] and "شهادة قطعة أصلية" in x.read().decode() for x in r))
sg = invoice_link.cert_sig(invoice_link.cert_key(s), "D000002")
for n, (c_, g_) in enumerate((("D000002", None), ("D000002", "0" * 12), ("D000004", sg), ("D000002.D000004", sg)), 6):
    ok, pg_ = k.server.certificate_page(c_, g_)
    check("%d an unsigned, wrong or borrowed signature shows nothing about any piece" % n, not ok and "D00000" not in pg_ and "بيعت" not in pg_ and "الوزن" not in pg_)
check("10 the right one opens (capitals too)", k.server.certificate_page("D000002", sg.upper())[0])
done()
