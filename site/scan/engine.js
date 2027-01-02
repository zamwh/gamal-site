/* A phone's camera as a label reader: used by the sellers' page (count) and the trial page.
   Samsung phones are the reason for most of this: their browser may open the wrong back lens (not «camera2 0») or never focus up close, so the lens is
   chosen by name, the picture is brought nearer by zoom (the phone is held farther, where the lens can focus), the focus is asked for again and again,
   the other lenses are tried by themselves, and in the end a photo taken with the phone's own camera program is read the same way. */
'use strict';
var Cam=(function(){
  var V,O,BOX,ST=null,ON=false,PAINT=[],C=document.createElement('canvas'),X=C.getContext('2d',{willReadFrequently:true}),ZX=0,NAT=0,CB={},LOCK=null,
    BACK=[],CUR=0,LAST=0,T0=0,TRIED={},I={},FOC=0,Z=1,SMALL=document.createElement('canvas'),SX=SMALL.getContext('2d',{willReadFrequently:true}),AND=/Android/i.test(navigator.userAgent);
  function mem(k,v){try{if(v===undefined)return localStorage.getItem(k);localStorage.setItem(k,v)}catch(e){return null}}
  /* ---- the readers: ours on every phone, and the phone's own beside it where there is one */
  function reader(){var a=ZX?Promise.resolve():Promise.resolve().then(function(){return ZXingWASM.prepareZXingModule({overrides:{locateFile:function(){return'/cashier/scan/reader.wasm'}},fireImmediately:true})}).then(function(){ZX=1},function(e){I.err='reader '+(e&&e.message||e)});
    var b=NAT||!window.BarcodeDetector?Promise.resolve():Promise.resolve().then(function(){return BarcodeDetector.getSupportedFormats()}).then(function(f){if(f.indexOf('qr_code')>=0)NAT=new BarcodeDetector({formats:['qr_code']})}).catch(function(){});
    return Promise.all([a,b]).then(function(){if(!ZX&&!NAT)throw{t:'لم يُحمَّل القارئ. تأكد من الإنترنت وحاول مرة أخرى'}})}
  function zx(src,n){return ZXingWASM.readBarcodes(src,{formats:['QRCode'],maxNumberOfSymbols:n||10,tryHarder:true,tryInvert:false,tryDownscale:true}).then(function(L){return L.filter(function(r){return r.isValid&&r.text}).map(function(r){var p=r.position;return{t:r.text,q:[p.topLeft,p.topRight,p.bottomRight,p.bottomLeft]}})})}
  function nat(src){return NAT.detect(src).then(function(L){return L.filter(function(r){return r.rawValue}).map(function(r){return{t:r.rawValue,q:r.cornerPoints}})})}
  /* only what he sees on the screen is read, at the camera's full sharpness; close: the middle of it, twice as large */
  function frame(close){var w=BOX.clientWidth,h=BOX.clientHeight,vw=V.videoWidth,vh=V.videoHeight,s=Math.max(w/vw,h/vh),cw=Math.min(vw,w/s),ch=Math.min(vh,h/s),m=Math.min(cw,ch);ch=Math.min(ch,m*1.15);cw=Math.min(cw,m*1.15);if(close){cw*=.5;ch*=.5}
    var x=Math.round((vw-cw)/2),y=Math.round((vh-ch)/2),k=close?Math.min(2,1100/Math.max(cw,ch)):Math.min(1,1280/Math.max(cw,ch));C.width=Math.round(cw*k);C.height=Math.round(ch*k);X.drawImage(V,x,y,cw,ch,0,0,C.width,C.height);return{x:x,y:y,k:k}}
  function read(n){var miss=Date.now()-LAST>900,f=frame(miss&&n%3===2),go=ZX?zx(X.getImageData(0,0,C.width,C.height)):Promise.resolve([]);
    return go.then(function(L){return L.length||!NAT||(ZX&&n%2)?L:nat(C)}).then(function(L){return L.map(function(r){return{t:r.t,q:r.q.map(function(p){return{x:p.x/f.k+f.x,y:p.y/f.k+f.y}})}})})}
  function loop(n){if(!ON)return;if(V.readyState<2||!V.videoWidth||document.hidden){setTimeout(loop,120,n);return}var t=performance.now();
    read(n).then(function(L){if(!ON)return;I.frames=(I.frames||0)+1;if(L.length){LAST=Date.now();if(!I.read){I.read=1;var c=BACK[CUR];if(c)mem('gm_cam',c.deviceId)}}PAINT=L.map(function(r){return{k:CB.read(r.t),q:r.q}});draw()},function(e){I.err=String(e&&e.message||e).slice(0,90)})
    .then(function(){watch(n);setTimeout(loop,Math.max(12,55-(performance.now()-t)),n+1)})}
  function draw(){var w=O.clientWidth,h=O.clientHeight,d=Math.min(devicePixelRatio||1,2);if(O.width!==Math.round(w*d)||O.height!==Math.round(h*d)){O.width=Math.round(w*d);O.height=Math.round(h*d)}
    var x=O.getContext('2d'),s=Math.max(w/V.videoWidth,h/V.videoHeight),dx=(w-V.videoWidth*s)/2,dy=(h-V.videoHeight*s)/2;x.setTransform(d,0,0,d,0,0);x.clearRect(0,0,w,h);x.lineWidth=5;x.lineJoin='round';
    PAINT.forEach(function(p){x.strokeStyle={dup:'#ff4a32',stop:'#ff9a1f'}[p.k]||'#36d67a';x.beginPath();p.q.forEach(function(a,i){x[i?'lineTo':'moveTo'](a.x*s+dx,a.y*s+dy)});x.closePath();x.stroke()})}
  /* nothing read for a while: the focus is asked for again; nothing read since it opened: the next lens; then the photo */
  function watch(n){var now=Date.now(),q=now-Math.max(LAST,T0);if(n%25===0)look();
    if(q>1800&&now-FOC>2600){FOC=now;focus()}
    if(!I.read&&now-T0>7000){if(AND&&BACK.length>1&&Object.keys(TRIED).length<BACK.length){swap(true);return}if(!I.help){I.help=1;CB.help&&CB.help()}}}
  function look(){var w=64,h=64,vw=V.videoWidth,vh=V.videoHeight,m=Math.min(vw,vh)*.4;if(!m)return;SMALL.width=w;SMALL.height=h;SX.drawImage(V,(vw-w)/2,(vh-h)/2,w,h,0,0,w,h);var d=SX.getImageData(0,0,w,h).data,s=0,e=0;for(var i=0;i<w*h-1;i++){var a=d[i*4+1];s+=a;if((i+1)%w)e+=Math.abs(a-d[i*4+5])}I.light=Math.round(s/(w*h));I.sharp=Math.round(e/(w*h)*10)/10}
  function track(){return ST&&ST.getVideoTracks()[0]}
  function caps(){var t=track();return t&&t.getCapabilities?t.getCapabilities():{}}
  function set(o){var t=track();return t?t.applyConstraints({advanced:[o]}).catch(function(e){I.err='set '+(e&&e.name)}):Promise.resolve()}
  function focus(pt){var c=caps(),m=c.focusMode||[],o={};if(pt&&c.pointsOfInterest)o.pointsOfInterest=[pt];
    if(m.indexOf('single-shot')>=0){o.focusMode='single-shot';return set(o).then(function(){if(m.indexOf('continuous')>=0)setTimeout(function(){set({focusMode:'continuous'})},1500)})}
    if(m.indexOf('continuous')>=0){o.focusMode='continuous';return set(o)}}
  function zoom(z){var c=caps();if(!c.zoom)return Promise.resolve();Z=Math.min(c.zoom.max,Math.max(c.zoom.min,z));return set({zoom:Z})}
  function get(id){var v={width:{ideal:1920},height:{ideal:1080}};if(id)v.deviceId={exact:id};else v.facingMode={ideal:'environment'};return navigator.mediaDevices.getUserMedia({audio:false,video:v})}
  function drop(){if(ST)ST.getTracks().forEach(function(t){t.stop()});ST=null}
  /* the back lenses, the main one first: «camera2 0, facing back» on Android; elsewhere the phone's own choice is right */
  function lenses(){return navigator.mediaDevices.enumerateDevices().then(function(L){var t=track(),now=t&&t.getSettings?t.getSettings().deviceId:'';BACK=L.filter(function(d){return d.kind==='videoinput'&&!/front|user|أمام/i.test(d.label)});
      function n(d){var m=/camera2? ?(\d+)/i.exec(d.label);return m?+m[1]:50}
      if(AND)BACK.sort(function(a,b){return n(a)-n(b)});CUR=Math.max(0,BACK.findIndex(function(d){return d.deviceId===now}));
      var keep=mem('gm_cam'),i=BACK.findIndex(function(d){return d.deviceId===keep});if(i<0&&AND&&BACK.length>1&&/camera2? ?\d/i.test(BACK[0].label))i=0;return i>=0&&i!==CUR?use(i):0})}
  function use(i){var was=BACK[CUR]&&BACK[CUR].deviceId;drop();return get(BACK[i].deviceId).then(function(s){ST=s;CUR=i},function(e){I.err='lens '+e.name;return get(was).then(function(s){ST=s})})}
  function ready(){V.srcObject=ST;var t=track(),c=caps();T0=Date.now();FOC=T0;TRIED[(BACK[CUR]||{}).deviceId||'x']=1;I.cam=(t&&t.label||'').slice(0,40);I.lenses=BACK.length;I.zoom=c.zoom?c.zoom.min+'-'+c.zoom.max:'no';I.focus=(c.focusMode||[]).join('/')||'no';
    return V.play().then(function(){return focus()}).then(function(){return zoom(AND?2:1)}).then(function(){CB.tools&&CB.tools({zoom:!!(c.zoom&&c.zoom.max>=2),torch:!!c.torch,lens:BACK.length>1,near:Z>=2})})}
  function swap(auto){if(BACK.length<2)return;ON=false;var i=(CUR+1)%BACK.length;if(auto)while(TRIED[BACK[i].deviceId]&&i!==CUR)i=(i+1)%BACK.length;I.read=0;return use(i).then(ready).then(function(){ON=true;loop(1)}).catch(function(e){I.err='swap '+(e&&e.name);ON=true;loop(1)})}
  function why(e){if(e&&e.t)return e.t;var n=e&&e.name;I.err=n||String(e);return n==='NotAllowedError'?'الكاميرا مغلقة على هذه الصفحة. اسمح لها من إعدادات المتصفح، ثم اضغط مرة أخرى':n==='NotFoundError'?'لم يُعثر على كاميرا في الجهاز':'لم تُفتح الكاميرا. أقفل أي برنامج يستخدمها وحاول مرة أخرى'}
  return{
    open:function(v,o,box,cb){V=v;O=o;BOX=box;CB=cb;I={ua:(/Android [\d.]+; ?([^;)]+)|iPhone OS [\d_]+/.exec(navigator.userAgent)||[''])[0]+' '+(/(SamsungBrowser|CriOS|Chrome|Version)\/[\d]+/.exec(navigator.userAgent)||[''])[0]};TRIED={};LAST=0;
      if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia)return Promise.reject('هذا المتصفح لا يفتح الكاميرا. افتح الصفحة من Safari في الآيفون أو Chrome في الأندرويد');
      return get().then(function(s){ST=s;return Promise.all([reader(),lenses()])}).then(ready).then(function(){ON=true;try{navigator.wakeLock.request('screen').then(function(l){LOCK=l}).catch(function(){})}catch(e){}loop(1)}).catch(function(e){Cam.close();throw why(e)})},
    close:function(){ON=false;PAINT=[];drop();if(LOCK){LOCK.release().catch(function(){});LOCK=null}},
    on:function(){return ON},swap:function(){return swap(false)},
    near:function(){Z>=2?zoom(1):zoom(2);return Z>=2},torch:function(y){return set({torch:y})},
    tap:function(e){var r=BOX.getBoundingClientRect();focus({x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height})},
    photo:function(file){return reader().then(function(){return createImageBitmap(file)}).then(function(b){var out={},k=Math.min(1,4000/Math.max(b.width,b.height)),c=document.createElement('canvas'),x=c.getContext('2d',{willReadFrequently:true});c.width=Math.round(b.width*k);c.height=Math.round(b.height*k);x.drawImage(b,0,0,c.width,c.height);
        /* whole, then in four overlapping parts: small labels far from each other are all found */
        var P=[[0,0,1,1],[0,0,.6,.6],[.4,0,.6,.6],[0,.4,.6,.6],[.4,.4,.6,.6]],p=Promise.resolve();P.forEach(function(a){p=p.then(function(){var w=Math.round(c.width*a[2]),h=Math.round(c.height*a[3]),d=x.getImageData(Math.round(c.width*a[0]),Math.round(c.height*a[1]),w,h);return ZX?zx(d,60):nat(d)}).then(function(L){L.forEach(function(r){out[r.t]=1})})});
        return p.then(function(){I.photo=c.width+'x'+c.height;return Object.keys(out)})})},
    info:function(){var t=V||{};return[I.ua,I.cam,'عدسات '+(I.lenses||0),(t.videoWidth||0)+'x'+(t.videoHeight||0),'zoom '+(I.zoom||'')+' @'+Z,'focus '+(I.focus||''),'حدة '+(I.sharp==null?'?':I.sharp),'ضوء '+(I.light==null?'?':I.light),'قارئ '+(ZX?'z':'')+(NAT?'n':''),'لقطات '+(I.frames||0),I.photo?'صورة '+I.photo:'',I.err?'خطأ '+I.err:''].filter(Boolean).join(' · ')}}
})();
/* what a read label is: new, the same look going on, or a label passed over again. The camera sees one label many times a second: that is one look */
function Looks(){var G=new Map(),SEQ=0,GONE=700,LONG=1800;        /* out of sight this long (LONG when nothing else was read in between): seen again is a repeat */
  return{all:G,see:function(c,now){var g=G.get(c);if(!g){SEQ++;G.set(c,{last:now,seq:SEQ,dup:0});return'new'}
      var away=now-g.last,again=away>LONG||(away>GONE&&SEQ!==g.seq);g.last=now;if(SEQ!==g.seq){SEQ++;g.seq=SEQ}if(again){g.dup++;g.red=now;return'again'}return g.red&&now-g.red<1200?'dup':'ok'}}}
var Tone=(function(){var AC=null,mute=false;function beep(L){if(mute||!AC)return;var t=AC.currentTime;L.forEach(function(n){var o=AC.createOscillator(),g=AC.createGain();o.type=n[2]||'sine';o.frequency.value=n[0];g.gain.setValueAtTime(.35,t+n[1]);g.gain.exponentialRampToValueAtTime(.001,t+n[1]+.13);o.connect(g);g.connect(AC.destination);o.start(t+n[1]);o.stop(t+n[1]+.15)})}
  function buzz(p){if(navigator.vibrate)navigator.vibrate(p)}
  return{wake:function(){try{AC=AC||new(window.AudioContext||window.webkitAudioContext)();AC.resume()}catch(e){}},mute:function(){mute=!mute;return mute},
    play:function(k){if(k==='new'){beep([[1320,0]]);buzz(60)}else if(k==='dup'){beep([[260,0,'square'],[200,.17,'square']]);buzz([170,90,170])}else{beep([[880,0],[660,.18],[880,.36],[660,.54]]);buzz([350,120,350,120,350])}}}})();
function codeOf(t){t=String(t||'').trim();var m=/\/[pc]\/([a-z0-9]+)\/?$/i.exec(t);return m?m[1].toUpperCase():t}
