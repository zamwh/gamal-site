"""Finding a customer by the last 4 digits of the phone, in the sale screen and the customers list (Arabic digits too)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import ops
k = kit()
def setup(s, o):
    for n, p in (("أحمد", "967771234567"), ("سالم", "967774567123"), ("منى", "967733334567")):
        ops.save_customer(s, o, {"name": n, "phone": p, "notes": ""})
setup(k.store, k.owner)
r = ops.customers(k.store, "4567")
check("1 the list puts numbers ending with the digits first", [c["name"] for c in r][:2] in (["أحمد", "منى"], ["منى", "أحمد"]) and r[-1]["name"] == "سالم", [c["name"] for c in r])
r = ops.customers(k.store, "٤٥٦٧")
check("2 Arabic digits work", len(r) == 3 and r[-1]["name"] == "سالم", [c["name"] for c in r])
js = """(async()=>{ await new Promise(r=>setTimeout(r,1300)); await pickCustomer(); await new Promise(r=>setTimeout(r,300));
  const p=document.getElementById('pcP'); p.value='١٢٣٤٥٦٧'.slice(3); p.dispatchEvent(new Event('input'));
  const first=document.querySelector('#pcList .nt b').textContent;
  p.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'})); await new Promise(r=>setTimeout(r,200));
  return [first, document.getElementById('cn').value, document.getElementById('cp').value] })()"""
v = k.pos(js, setup)
if v is not None:
    check("3 in the sale screen, typing the last 4 digits (Arabic) shows that customer first", v[0] == "أحمد", v)
    check("4 Enter picks the customer for the invoice", v[1] == "أحمد" and v[2].endswith("4567"), v)
done()
