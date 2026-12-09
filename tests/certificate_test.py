"""The invoice's QR is the pieces' certificate on the shop's site: photo, kind, weight, karat, the day sold, and nothing about the buyer."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
k = kit()
s = k.store
inv = s.create_sale(k.owner, [{"code": "D000002"}, {"code": "D000004"}], customer_name="أم خالد", customer_phone="967771234567")
check("1 a sale invoice's QR holds the certificate link with its pieces", inv.get("cert") == "HTTPS://ALMSHRQIGOLD.COM/C/D000002.D000004", inv.get("cert"))
page = k.server.certificate("d000002.D000004")
check("2 the certificate shows each piece, its weight and karat, and the day it was sold", all(x in page for x in ("D000002", "D000004", "جم", "عيار", "بيعت من محلنا بتاريخ")), page[:300])
check("3 nothing about the buyer", "أم خالد" not in page and "4567" not in page)
check("4 an unknown number is said plainly", "غير مسجل" in k.server.certificate("ZZ999"))
v = k.page("", "fetch('/C/D000001').then(r => r.status + ' ' + r.headers.get('content-type')).then(async x => x + ' ' + (await (await fetch('/c/D000001')).text()).includes('شهادة قطعة أصلية'))")
if v is not None:
    check("5 the site answers the certificate link (capitals too)", v.startswith("200 text/html") and v.endswith("true"), v)
done()
