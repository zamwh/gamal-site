"""Pieces screen: the row buttons are one tidy row of icons, the table fits without sideways scroll, the header never squeezes the
price chip to one letter, the avatar is the role's drawn icon; a piece's label window shows a big QR and checks a reader scan."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
k = kit()
js = """(async()=>{ const w=ms=>new Promise(r=>setTimeout(r,ms)); const out={};
  go('pieces'); await loadPieces(); await w(500);
  const rows=[...document.querySelectorAll('#piecesT tr')].slice(1);
  out.oneRow = rows.every(r=>{const b=[...r.querySelectorAll('.pacts .ib')].map(x=>Math.round(x.getBoundingClientRect().top));return b.length>=1&&new Set(b).size===1});
  const tw=document.querySelector('#v-pieces .tw'); out.fits = tw.scrollWidth<=tw.clientWidth+1;
  out.titles = [...rows[0].querySelectorAll('.pacts .ib')].map(b=>b.title);
  const ch=document.querySelector('#ticker .chip'); out.chip = ch ? ch.getBoundingClientRect().width : 999;
  out.avatar = !!document.querySelector('#avatar svg') && !document.getElementById('avatar').textContent.trim();
  await printLabel(PIECES[1].code); await w(400);
  out.qr = (document.querySelector('.lbqr img')||{}).naturalWidth>0;
  const e=document.getElementById('lbTry'); e.value='HTTPS://ALMSHRQIGOLD.COM/P/'+PIECES[1].code; lbTryScan(1); await w(50);
  out.read = document.getElementById('lbTryR').textContent;
  e.value='XYZ999'; lbTryScan(1); await w(50); out.bad = document.getElementById('lbTryR').textContent;
  out.code = PIECES[1].code; return out })()"""
def setup(s, o):
    pass
v = k.pos(js, setup)
if v is not None:
    check("1 every row's buttons sit in one line", v["oneRow"], v)
    check("2 the pieces table fits the screen (no sideways scroll)", v["fits"], v)
    check("3 icon buttons carry their names", "الملصق و QR" in v["titles"], v["titles"])
    check("4 the price chip in the header is never squeezed", v["chip"] > 120, v["chip"])
    check("5 the header avatar is the role's drawn icon, not a letter", v["avatar"])
    check("6 the label window shows a big QR", v["qr"])
    check("7 scanning the label link reads the piece", v["code"] in v["read"] and "قرأ القطعة" in v["read"], v["read"])
    check("8 an unknown scan says so", "ما هي قطعة معروفة" in v["bad"], v["bad"])
done()
