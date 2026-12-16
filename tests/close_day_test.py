"""«إقفال اليوم» in the shop program: stocktake with a live count and the missing pieces by name, the cash drawer,
then one report and a backup. A branch has no Telegram, so its reports ride the next sync to the server, which tells the owner once."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import ops, pos_sync
k = kit()
held = []
def setup(s, o):
    held.append(s)
js = """(async()=>{ const w=ms=>new Promise(r=>setTimeout(r,ms)); const out={};
  await w(1300); await api('shift_open',1000);
  await closeDay(); await w(300); out.first=document.getElementById('modal').innerText; out.dis=document.getElementById('cdGo').disabled; try{await api('close_day');out.early='closed'}catch(e){out.early=String(e)}
  [...document.querySelectorAll('#modal button')].find(b=>b.textContent.includes('ابدأ الجرد')).click(); await w(1500);
  const codes=PIECES.filter(p=>p.status==='available').map(p=>p.code); out.n=codes.length;
  for (const c of codes.slice(0,codes.length-2)){ document.getElementById('cscan').value=c; await countScan(); await w(150) }
  out.count=document.getElementById('countBox').innerText;
  await closeCount(); await w(1500); out.second=document.getElementById('modal').innerText;
  document.getElementById('cdC').value='1000'; document.getElementById('cdP').value='123456'; await cdCash(); await w(800);
  out.third=document.getElementById('modal').innerText;
  await cdFinish(); await w(800); out.done=document.getElementById('modal').innerText;
  return out })()"""
v = k.pos(js, setup, shift=False)
if v is not None:
    check("1 the close starts with the stocktake", "ابدأ الجرد" in v["first"] and "إقفال اليوم" in v["first"], v["first"][:200])
    check("1b the close button is locked and the program refuses to close the day before the stocktake", v["dis"] and "جرد" in v["early"], (v["dis"], v["early"]))
    check("2 the stocktake shows «scanned X of Y» live", ("مسحت %d من %d" % (v["n"] - 2, v["n"])) in v["count"], v["count"][:200])
    check("3 after the stocktake the close comes back with it done and the missing count", "انتهى الجرد" in v["second"] and "ناقص 2" in v["second"], v["second"][:300])
    check("4 the cash drawer is counted with the manager password", "ما فيه وردية مفتوحة" in v["third"], v["third"][:300])
    check("5 the final report lists sales, stocktake, drawer and backup", all(x in v["done"] for x in ("انقفل اليوم", "الجرد", "الدرج", "النسخة الاحتياطية: تمت")), v["done"])
    s = held[0]
    box = s.setting("notice_outbox", []) or []
    kinds = [n["kind"] for n in box]
    check("6 a branch keeps the reports for the server (stocktake, drawer, close)", {"stocktake", "shift", "closeday"} <= set(kinds), kinds)
    st = [n for n in box if n["kind"] == "stocktake"][0]
    check("7 the stocktake report names the missing pieces", st["body"].count("• D") == 2 and "المدة" in st["body"], st["body"])
# the server side: the reports reach the owner once
got = []
k.store.notify_cb = got.append
key = pos_sync.keys(k.store, k.owner)[0]["key"]
notes = [{"id": "n1", "kind": "stocktake", "title": "⚠️ انتهى الجرد وفيه ناقص", "body": "• D000006"}, {"id": "n2", "kind": "closeday", "title": "🌙 إقفال اليوم", "body": "المبيعات: 0"}]
r = pos_sync.sync(k.store, {"key": key, "notices": notes})
check("8 the server tells the owner each branch report", r.get("notices_ok") and len(got) == 2 and "انتهى الجرد" in got[0], got)
pos_sync.sync(k.store, {"key": key, "notices": notes})
check("9 a report sent twice reaches the owner once", len(got) == 2, got)
done()
