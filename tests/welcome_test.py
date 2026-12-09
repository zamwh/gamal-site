"""The welcome: a neon star draws the logo, the same logo flies into its place on the login card; the program's own window bar;
role icons (drawn, not letters or emoji); only the accounts that really exist."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
k = kit()
js = """(async()=>{ const w=ms=>new Promise(r=>setTimeout(r,ms)); const out={};
  await w(900);
  out.skippedInTests = document.getElementById('splash').style.display !== 'grid';
  try{sessionStorage.removeItem('welcomed')}catch(e){}
  Object.defineProperty(navigator,'webdriver',{get:()=>false});
  welcome(); await w(1300);
  out.drawing = [getComputedStyle(document.getElementById('star')).opacity, document.getElementById('splash').style.display, document.getElementById('logoL').style.visibility];
  await w(4110);
  const s=document.getElementById('stage').getBoundingClientRect(), l=document.getElementById('logoL').getBoundingClientRect();
  out.land = [Math.abs(s.left-l.left), Math.abs(s.top-l.top), Math.abs(s.height-l.height)];
  await w(1200);
  out.after = [document.getElementById('splash').style.display, document.getElementById('logoL').style.visibility, document.getElementById('wbar').classList.contains('hide'), document.getElementById('login').classList.contains('pre')];
  out.bar = [...document.querySelectorAll('#wbar .w button')].map(b=>[b.title, Math.round(b.getBoundingClientRect().left)]);
  out.drag = document.getElementById('wbar').classList.contains('pywebview-drag-region');
  out.users = [...document.querySelectorAll('#uPick .ua')].map(b=>[b.dataset.u, !!b.querySelector('.ic svg'), !b.querySelector('.av')]);
  return out })()"""
v = k.pos(js)
if v is not None:
    check("1 tests skip the welcome (no 4-second wait)", v["skippedInTests"], v)
    check("2 the star draws while the card's logo waits hidden", float(v["drawing"][0]) > 0 and v["drawing"][1] == "grid" and v["drawing"][2] == "hidden", v["drawing"])
    check("3 the same logo lands on its spot on the card (within 4 px)", all(x < 4 for x in v["land"]), v["land"])
    check("4 then the splash is gone and the card's logo shows", v["after"] == ["none", "", False, False], v["after"])
    order = [t for t, _ in sorted(v["bar"], key=lambda x: x[1])]
    check("5 window bar: close at the far left, then maximize, then minimize; drag from the bar", order == ["إغلاق", "تكبير", "تصغير"] and v["drag"], v["bar"])
    real = [r["username"] for r in k.store.login_users()]
    check("6 one card per real account, each with a drawn role icon", [u[0] for u in v["users"]] == real and all(u[1] and u[2] for u in v["users"]), (v["users"], real))
done()
