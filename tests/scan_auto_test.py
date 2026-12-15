"""Scanning in the shop program: a reader's fast typing adds the piece with no Enter, scanning it again offers to take it out,
the label's link (capitals) gives the piece, and codes typed while the Arabic keyboard is on are read right."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
k = kit()
AR = {'q': 'ض', 'w': 'ص', 'e': 'ث', 'r': 'ق', 't': 'ف', 'y': 'غ', 'u': 'ع', 'i': 'ه', 'o': 'خ', 'p': 'ح', 'a': 'ش', 's': 'س', 'd': 'ي', 'f': 'ب', 'g': 'ل',
      'h': 'ا', 'j': 'ت', 'k': 'ن', 'l': 'م', 'z': 'ئ', 'x': 'ء', 'c': 'ؤ', 'v': 'ر', 'n': 'ى', 'm': 'ة', '.': 'ز', '/': 'ظ',
      'D': ']', 'H': 'أ', 'T': 'لإ', 'P': '؛', 'S': 'ٍ', 'A': 'ِ', 'L': '/', 'M': '’', 'R': 'ٌ', 'Q': 'َ', 'I': '÷', 'G': 'لأ', 'O': '×', 'C': '}'}
def arabic(txt):
    return ''.join(AR.get(ch, ch) for ch in txt)
link = k.store.label('D000003')['link']
check('1 the label holds the piece link on the shop domain, in small letters (every phone takes it as a link)', link == 'https://almshrqigold.com/p/D000003', link)
js = """(async()=>{
  const out = {};
  async function scan(t){ const e=document.getElementById('scan'); e.focus(); e.value=''; for (const ch of t){ e.value+=ch; e.dispatchEvent(new Event('input',{bubbles:true})); await new Promise(r=>setTimeout(r,8)) } await new Promise(r=>setTimeout(r,1200)) }
  await new Promise(r=>setTimeout(r,1300));
  await scan('D000001'); out.a = CART.map(c=>c.code);
  await scan('D000001'); out.modal = document.getElementById('mbg').style.display==='flex' && !!document.getElementById('rmYes');
  document.getElementById('rmYes').click(); await new Promise(r=>setTimeout(r,300)); out.b = CART.map(c=>c.code);
  await scan('%s'); out.c = CART.map(c=>c.code);
  await scan('%s'); out.d = CART.map(c=>c.code);
  await scan('%s'); out.e = CART.map(c=>c.code);
  const e=document.getElementById('scan'); e.value=''; for (const ch of 'D00'){ e.value+=ch; e.dispatchEvent(new Event('input',{bubbles:true})); await new Promise(r=>setTimeout(r,300)) }
  await new Promise(r=>setTimeout(r,800)); out.slow = CART.length;
  return out })()""" % (link, arabic('D000004'), arabic('HTTPS://ALMSHRQIGOLD.COM/P/D000005'))
v = k.pos(js)
if v is not None:
    check('2 a fast scan adds the piece with no Enter', v['a'] == ['D000001'], v)
    check('3 scanning the same piece again asks, and «إزالة» takes it out', v['modal'] and v['b'] == [], v)
    check('4 the label link adds its piece', v['c'] == ['D000003'], v)
    check('5 a code typed with the Arabic keyboard on is read right', v['d'] == ['D000003', 'D000004'], v)
    check('6 a link typed with the Arabic keyboard on is read right', v['e'] == ['D000003', 'D000004', 'D000005'], v)
    check('7 a person typing slowly is not treated as a scan', v['slow'] == 3, v)
js2 = """(async()=>{ const w=ms=>new Promise(r=>setTimeout(r,ms));
  await w(1300); go('count'); await loadCount(); await w(300);
  if (!COUNT) { await startCount(); await w(300) }
  document.activeElement && document.activeElement.blur(); document.body.focus();
  document.dispatchEvent(new KeyboardEvent('keydown', {key: 'D', bubbles: true}));
  return document.activeElement ? document.activeElement.id : '' })()"""
v2 = k.pos(js2)
if v2 is not None:
    check('9 on the stocktake screen a reader scan lands in the count box wherever the focus was', v2 == 'cscan', v2)
u = k.page("", "fetch('/P/D000001').then(r => r.url + ' ' + r.status)")
if u is not None:
    check('8 the capital-letter link opens the piece page', u.endswith('/p/D000001 200'), u)
done()
