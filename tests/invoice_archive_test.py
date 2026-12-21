"""Dec 2026: every sale's electronic invoice (PDF with the stamp) is kept in the shop computer's own folder, by month,
goes to the server with the sale (kept there 60 days), and the shop's WhatsApp share carries the invoice link."""
import base64, os, sys, tempfile, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pos_harness as H
import sync_client, pos_sync, invoice_link as IL
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])
app, api = H.make_app(); s = app.store
api.login("owner", "123456")
folder = tempfile.mkdtemp(); s.set_setting("invoice_dir", folder)
code = s.one("SELECT code FROM pieces WHERE status='available' LIMIT 1")["code"]
r = api.create_sale({"items": [{"code": code}], "customer_name": "سالم", "customer_phone": "777123456"})
inv = r["data"]
p = os.path.join(folder, inv["created_at"][:7], inv["number"] + ".pdf")
for _ in range(50):
    if os.path.exists(p): break
    time.sleep(.1)
raw = open(p, "rb").read() if os.path.exists(p) else b""
check('1 the sale\'s PDF lands in the shop\'s invoice folder, in its month', raw[:5] == b"%PDF-" and 50_000 < len(raw) < 700_000, (p, len(raw)))
check('2 opening the folder answers with its place', api.invoice_folder()["data"] == folder)
c = sync_client._cfg(s); c.update({"url": "https://almshrqigold.com", "key": "gm_k", "prefix": "Z"}); sync_client._save(s, c)
snap = sync_client._snapshot(s, sync_client._cfg(s))
sale = [x for x in snap["sales"] if x["number"] == inv["number"]][0]
check('3 the sale goes to the server with that very PDF (made once) and the picture', base64.b64decode(sale["pdf"]) == raw and sale.get("pic"))
os.remove(p)
snap = sync_client._snapshot(s, sync_client._cfg(s))
sale = [x for x in snap["sales"] if x["number"] == inv["number"]][0]
check('4 a missing file is made again (and put back in the folder)', base64.b64decode(sale["pdf"])[:5] == b"%PDF-" and os.path.exists(p))
u = api.invoice_share(inv["number"])["data"]
t = urllib.parse.unquote(u.split("text=", 1)[1])
check('5 the shop program\'s WhatsApp share: the customer\'s chat with the thank-you message and his invoice link',
      u.startswith("https://api.whatsapp.com/send?phone=967777123456&text=") and "ملبوس العافية" in t and "/i/%s/" % inv["number"] in t and IL.sig("gm_k", inv["number"]) in t, t)
# the server keeps what the shop sent
srv = H.make_app()[0].store
key = pos_sync.keys(srv, srv.one("SELECT id FROM users WHERE username='owner'")["id"])[0]["key"]
code2 = srv.one("SELECT code FROM pieces WHERE status='available' LIMIT 1")["code"]
pdfb = open(p, "rb").read()
pos_sync.sync(srv, {"key": key, "sales": [{"ref": "D-DS000009-abcdef1234", "codes": [code2], "items": [{"code": code2}], "customer": "سالم", "phone": "",
                                           "number": "DS000009", "pdf": base64.b64encode(pdfb).decode(), "pic": sale["pic"]}]})
srvno = srv.one("SELECT invoice FROM pos_refs WHERE ref='D-DS000009-abcdef1234'")["invoice"]
check('6 the server keeps the shop\'s PDF and picture for that sale', IL.stored_pic(srv, srvno, "pdf") == pdfb and IL.stored_pic(srv, srvno, "png"))
check('7 a file that is not a PDF is refused', not IL.keep_pic(srv, "X1", b"<html>", "pdf") and not IL.keep_pic(srv, "X1", b"%PDF-" + b"0" * 4_000_000, "pdf"))
# Dec 2026: invoice numbers start again after a reset / new install. A file with the same number made BEFORE this invoice
# belongs to an older one: the customer's «تحميل» opened an old invoice. It is now set aside (kept) and the right one made.
old = b"%PDF-1.4 an older invoice with the same number"
mon = os.path.dirname(p)
def stale():
    with open(p, "wb") as f:
        f.write(old)
    t = time.mktime(time.strptime(inv["created_at"][:19], "%Y-%m-%d %H:%M:%S")) - 86400
    os.utime(p, (t, t))
stale()
snap = sync_client._snapshot(s, sync_client._cfg(s))
sale = [x for x in snap["sales"] if x["number"] == inv["number"]][0]
sent = base64.b64decode(sale["pdf"])
kept = [f for f in os.listdir(mon) if f.startswith(inv["number"] + " قديمة")]
check('8 an older invoice\'s file with the same number is never sent: the right PDF is made', sent[:5] == b"%PDF-" and sent != old and open(p, "rb").read() == sent, len(sent))
check('9 the older file is kept beside, renamed, not deleted', len(kept) == 1 and open(os.path.join(mon, kept[0]), "rb").read() == old, kept)
check('10 the file made with the invoice is used as it is', base64.b64decode([x for x in sync_client._snapshot(s, sync_client._cfg(s))["sales"] if x["number"] == inv["number"]][0]["pdf"]) == sent)
for f in kept:
    os.remove(os.path.join(mon, f))
stale()
api._archive_invoice(inv["number"])
check('11 the shop\'s own folder gets the right PDF too (the older one set aside)', open(p, "rb").read() != old
      and any(f.startswith(inv["number"] + " قديمة") for f in os.listdir(mon)))
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web.py"), encoding="utf-8").read()
check('12 the phone never shows its own older copy of a PDF or picture', 'kept_pdf, "application/pdf", "no-store"' in src and 'kept_png, "image/png", "no-store"' in src)
print(f"{sum(res)}/{len(res)} passed")
