"""The ID of whoever sells gold to the shop, on the purchase voucher (Dec 2026).

The card is put on the glass of the shop's printer-scanner (Epson L3250, USB) and one press does the rest: Windows scans it
(WIA, through PowerShell: nothing new to install in the program), the card is found on the white glass, straightened and cut
out, and turned the right way up by the face on it (Windows' own face detector, on this computer). A «تدوير» button is there
for a card without a clear face.

Private by design: the picture never leaves this computer — no AI, no website, no sync, no Telegram. It is kept in the shop's
own database beside its voucher (so the daily backup has it) and is drawn only on the shop's copy of the voucher."""
import io
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

NOWIN = 0x08000000 if sys.platform == "win32" else 0
DPI = 300
A4_IN = (8.27, 11.69)                       # what the glass covers: the real dots per inch come from the picture's size
WORK = 60                                    # dots per inch used to look for the card
MIN_MM, STRIP_MM = (38.0, 24.0), 6.0         # smaller than this is not a card; thinner than this is the shade of the lid

ERRORS = {
    "no_scanner": "لم يُعثر على السكانر. تأكد أن الطابعة تعمل وموصولة بالكيبل، وأن تعريف السكانر (Epson Scan 2) مثبّت على الجهاز.",
    "busy": "السكانر مشغول. انتظر ينتهي ثم حاول مرة أخرى.",
    "offline": "السكانر لا يرد. أطفئ الطابعة وشغّلها، وتأكد من الكيبل، ثم حاول.",
    "timeout": "السكانر تأخر ولم يستجب. تأكد أن الطابعة تعمل ثم حاول مرة أخرى.",
    "error": "لم ينجح المسح. حاول مرة أخرى، وإذا تكرر أطفئ الطابعة وشغّلها.",
    "no_card": "لم يُعثر على هوية على الزجاج. ضع الهوية ووجهها على الزجاج، بعيد قليلاً عن الحافة، وأغلق الغطاء ثم حاول.",
    "not_windows": "المسح يعمل على جهاز المحل (ويندوز) فقط.",
}


class ScanError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(ERRORS.get(code, ERRORS["error"]))
        self.code, self.detail = code, str(detail)[:300]


# WIA by its numbers: 6146 colour, 6147/6148 dots per inch, 6149/6150 where the scan starts, 6151/6152 its size (the largest the
# glass allows). A driver that refuses one setting keeps its own; the picture still comes. BMP is the format every driver has.
SCAN_PS = r"""
$ErrorActionPreference = 'Stop'
function PutProp($item, $id, $value) {
  foreach ($p in $item.Properties) {
    if ($p.PropertyID -eq $id) {
      if ($value -eq 'max') { try { $value = $p.SubTypeMax } catch { return } }
      try { [void][System.__ComObject].InvokeMember('Value', [Reflection.BindingFlags]::SetProperty, $null, $p, @($value)) }
      catch { try { $p.Value = $value } catch { } }
      return
    }
  }
}
try {
  $dm = New-Object -ComObject WIA.DeviceManager
  $all = @()
  foreach ($d in $dm.DeviceInfos) {
    if ($d.Type -eq 1) {
      $n = ''
      foreach ($p in $d.Properties) { if ($p.PropertyID -eq 7) { $n = [string]$p.Value } }
      $all += [pscustomobject]@{ Info = $d; Name = $n }
    }
  }
  if ($all.Count -eq 0) { Write-Output 'ERR no_scanner'; exit }
  $pick = $all | Where-Object { $_.Name -match 'epson|L3250|L32' } | Select-Object -First 1
  if (-not $pick) { $pick = $all[0] }
  $dev = $pick.Info.Connect()
  $item = $null
  foreach ($i in $dev.Items) { $item = $i; break }
  PutProp $item 6146 1
  PutProp $item 6147 __DPI__
  PutProp $item 6148 __DPI__
  PutProp $item 6149 0
  PutProp $item 6150 0
  PutProp $item 6151 'max'
  PutProp $item 6152 'max'
  $img = $item.Transfer('{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}')
  if (Test-Path -LiteralPath $env:GM_SCAN_OUT) { Remove-Item -LiteralPath $env:GM_SCAN_OUT -Force }
  $img.SaveFile($env:GM_SCAN_OUT)
  Write-Output 'OK'
} catch {
  $e = $_.Exception
  while ($e.InnerException) { $e = $e.InnerException }
  Write-Output ('ERR 0x{0:X8} {1}' -f $e.HResult, $e.Message)
}
"""
WIA_CODES = {"0x80210006": "busy", "0x80210005": "offline", "0x8021000A": "offline", "0x80210015": "no_scanner", "0x80210016": "error"}

# Windows' own face detector (Windows 10 and later): the four turns of the card are tried, a line per turn: angle, faces, widest
FACE_PS = r"""
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  [void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
  [void][Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
  [void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
  [void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType = WindowsRuntime]
  [void][Windows.Media.FaceAnalysis.FaceDetector, Windows.Media, ContentType = WindowsRuntime]
  [void][Windows.Media.FaceAnalysis.DetectedFace, Windows.Media, ContentType = WindowsRuntime]
  $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($op, $type) {
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    [void]$t.Wait(15000)
    $t.Result
  }
  $det = Await ([Windows.Media.FaceAnalysis.FaceDetector]::CreateAsync()) ([Windows.Media.FaceAnalysis.FaceDetector])
  foreach ($a in 0, 90, 180, 270) {
    $f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Join-Path $env:GM_FACE_DIR "$a.png"))) ([Windows.Storage.StorageFile])
    $s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $d = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $b = Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $g = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($b, [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8)
    $r = Await ($det.DetectFacesAsync($g)) ([System.Collections.Generic.IList[Windows.Media.FaceAnalysis.DetectedFace]])
    $w = 0
    foreach ($x in $r) { if ($x.FaceBox.Width -gt $w) { $w = $x.FaceBox.Width } }
    Write-Output "FACE $a $($r.Count) $w"
    $s.Dispose()
  }
} catch { Write-Output ('ERR ' + $_.Exception.Message) }
"""


def _run_ps(script, env, timeout):
    """A script in its own temporary file, run without a window. Returns what it wrote."""
    fd, path = tempfile.mkstemp(suffix=".ps1")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(b"\xef\xbb\xbf" + script.encode("utf-8"))
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass", "-File", path],
                           capture_output=True, timeout=timeout, creationflags=NOWIN, env=dict(os.environ, **env))
        return p.stdout.decode("utf-8", "replace")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def scan(timeout=120):
    """The whole glass as a picture. Raises ScanError with a reason the shop can act on."""
    if sys.platform != "win32":
        raise ScanError("not_windows")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:        # the full scan is not kept anywhere
        out = os.path.join(d, "scan.bmp")
        try:
            said = _run_ps(SCAN_PS.replace("__DPI__", str(DPI)), {"GM_SCAN_OUT": out}, timeout)
        except subprocess.TimeoutExpired:
            raise ScanError("timeout")
        lines = [x.strip() for x in said.splitlines() if x.strip()]
        if "OK" not in lines or not os.path.exists(out):
            err = next((x for x in lines if x.startswith("ERR")), "no answer")
            word = (err.split() + ["", ""])[1]
            raise ScanError(word if word in ERRORS else WIA_CODES.get("0x" + word[2:].upper(), "error"), err)
        with Image.open(out) as im:
            return im.convert("RGB")


# ------------------------------------------------------------------ finding the card on the glass (no numpy in the shop's program)
def _mask(im):
    """What is not the white lid: any colour away from the background, and any sharp edge (a pale card's own border)."""
    bg = []
    for ch in im.split():                       # the lid's own white: the most common bright value
        h = ch.histogram()
        bg.append(max(range(150, 256), key=lambda v: h[v]))
    diff = None
    for ch, b in zip(im.split(), bg):
        x = ch.point([min(255, abs(v - b)) for v in range(256)])
        diff = x if diff is None else ImageChops.lighter(diff, x)
    grey = im.convert("L")
    edge = ImageChops.subtract(grey.filter(ImageFilter.MaxFilter(3)), grey.filter(ImageFilter.MinFilter(3)))
    m = ImageChops.lighter(diff.point(lambda v: 255 if v > 14 else 0), edge.point(lambda v: 255 if v > 5 else 0))
    m = m.filter(ImageFilter.MedianFilter(3))                    # specks of dust go
    return _no_shade(m), tuple(bg)


def _no_shade(m):
    """The dark band the lid leaves along the sides of the glass is wiped: full-length rows and columns at the very edge."""
    w, h = m.size
    deep = int(STRIP_MM * 1.4 / 25.4 * WORK)
    rows = list(m.resize((1, h), Image.BOX).tobytes())           # how much of each row / column is marked (0..255)
    cols = list(m.resize((w, 1), Image.BOX).tobytes())
    d = ImageDraw.Draw(m)

    def reach(v):
        full = [i for i in range(min(deep, len(v))) if v[i] > 150]
        return max(full) + 2 if full else 0
    t, b, l, r = reach(rows), reach(rows[::-1]), reach(cols), reach(cols[::-1])
    for n, box in ((t, (0, 0, w, t - 1)), (b, (0, h - b, w, h)), (l, (0, 0, l - 1, h)), (r, (w - r, 0, w, h))):
        if n:
            d.rectangle(box, fill=0)
    return m


def _blobs(mask):
    """Connected areas of a 0/255 picture: [(pixels, box, {row: (first, last)})]."""
    w, h = mask.size
    a = bytearray(mask.tobytes())
    out, i = [], a.find(255)
    while i >= 0:
        a[i] = 0
        stack, n, rows = [i], 0, {}
        while stack:
            q = stack.pop()
            n += 1
            y, x = divmod(q, w)
            r = rows.get(y)
            rows[y] = (x, x) if r is None else (min(r[0], x), max(r[1], x))
            for nx, ok in ((q - 1, x > 0), (q + 1, x < w - 1), (q - w, y > 0), (q + w, y < h - 1)):
                if ok and a[nx]:
                    a[nx] = 0
                    stack.append(nx)
        out.append((n, (min(r[0] for r in rows.values()), min(rows), max(r[1] for r in rows.values()), max(rows)), rows))
        i = a.find(255, i)
    return out


def _smooth(rows, size):
    """The area filled in, without the specks of dust that touch its sides."""
    im = Image.new("L", size, 0)
    d = ImageDraw.Draw(im)
    for y, (a, b) in rows.items():
        d.line([(a, y), (b, y)], fill=255)
    im = ImageOps.expand(im, 6, 0).filter(ImageFilter.MinFilter(11)).filter(ImageFilter.MaxFilter(11)).crop((6, 6, 6 + size[0], 6 + size[1]))
    data, w, out = im.tobytes(), size[0], {}
    for y in range(size[1]):
        a, b = data.find(b"\xff", y * w, (y + 1) * w), data.rfind(b"\xff", y * w, (y + 1) * w)
        if a >= 0:
            out[y] = (a - y * w, b - y * w)
    return out


def _hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def half(ps):
        o = []
        for p in ps:
            while len(o) > 1 and (o[-1][0] - o[-2][0]) * (p[1] - o[-2][1]) - (o[-1][1] - o[-2][1]) * (p[0] - o[-2][0]) <= 0:
                o.pop()
            o.append(p)
        return o[:-1]
    return half(pts) + half(pts[::-1])


def _tight_box(pts):
    """The smallest leaning rectangle around the points: (centre x, centre y, width, height, angle in degrees)."""
    import math
    best = None
    for i in range(len(pts)):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % len(pts)]
        t = math.atan2(y1 - y0, x1 - x0)
        c, s = math.cos(t), math.sin(t)
        u = [x * c + y * s for x, y in pts]
        v = [-x * s + y * c for x, y in pts]
        w, h = max(u) - min(u), max(v) - min(v)
        if best is None or w * h < best[0]:
            mu, mv = (max(u) + min(u)) / 2, (max(v) + min(v)) / 2
            best = (w * h, mu * c - mv * s, mu * s + mv * c, w, h, math.degrees(t))
    _, cx, cy, w, h, a = best
    while a > 45:
        a, w, h = a - 90, h, w
    while a <= -45:
        a, w, h = a + 90, h, w
    return cx, cy, w, h, a


def find_card(img):
    """The card alone, cut out of the scan and straight, its long side across. ScanError('no_card') when the glass is empty."""
    img = img.convert("RGB")
    dpi = max(img.width / A4_IN[0], img.height / A4_IN[1])
    k = WORK / dpi
    small = img.resize((max(8, int(img.width * k)), max(8, int(img.height * k))), Image.BOX)
    mask, bg = _mask(small)
    pad = 6                                                     # joins a pale card's separate prints into one area
    big = ImageOps.expand(mask, pad * 2, 0)
    joined = big.filter(ImageFilter.MaxFilter(pad * 2 + 1)).filter(ImageFilter.MinFilter(pad * 2 + 1))
    joined = joined.crop((pad * 2, pad * 2, pad * 2 + small.width, pad * 2 + small.height))
    mm = 25.4 / WORK
    found = []
    for n, box, rows in _blobs(joined):
        if n * mm * mm < 150:
            continue
        rows = _smooth(rows, small.size)
        if not rows:
            continue
        pts = [(x, y) for y, (a, b) in rows.items() for x in (a, b + 1)] + [(x, y + 1) for y, (a, b) in rows.items() for x in (a, b + 1)]
        cx, cy, w, h, ang = _tight_box(_hull(pts))
        if min(w, h) * mm < STRIP_MM:                           # the shade along the edge of the lid
            continue
        if w * h > .85 * small.width * small.height:            # the lid is open: the whole glass is "something"
            continue
        w, h = w - 1.5, h - 1.5                                 # the edge finder marks a hair outside the card
        if max(w, h) * mm >= MIN_MM[0] and min(w, h) * mm >= MIN_MM[1]:
            found.append((w * h, cx, cy, w, h, ang))
    if not found:
        raise ScanError("no_card")
    _, cx, cy, w, h, ang = max(found)
    cx, cy, w, h = cx / k, cy / k, w / k, h / k
    r = int(max(w, h) * .75) + 8                                # only the card's neighbourhood is turned, at full sharpness
    part = img.crop((int(cx) - r, int(cy) - r, int(cx) + r, int(cy) + r))       # outside the glass comes black
    if int(cx) - r < 0 or int(cy) - r < 0 or int(cx) + r > img.width or int(cy) + r > img.height:
        base = Image.new("RGB", part.size, bg)
        x0, y0 = max(0, r - int(cx)), max(0, r - int(cy))
        inside = img.crop((max(0, int(cx) - r), max(0, int(cy) - r), min(img.width, int(cx) + r), min(img.height, int(cy) + r)))
        base.paste(inside, (x0, y0))
        part = base
    part = part.rotate(ang, resample=Image.BICUBIC, center=(r + cx - int(cx), r + cy - int(cy)), fillcolor=bg)
    x, y = r + cx - int(cx), r + cy - int(cy)
    card = part.crop((int(x - w / 2), int(y - h / 2), int(x + w / 2 + 1), int(y + h / 2 + 1)))
    if card.height > card.width:
        card = card.transpose(Image.ROTATE_90)
    return card


# ------------------------------------------------------------------ the right way up
def turn(img, deg):
    """Clockwise by 90, 180 or 270."""
    t = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}.get(int(deg) % 360)
    return img.transpose(t) if t is not None else img


def pick_turn(said):
    """From the face detector's lines: the turn with the biggest face, or None when no face was seen."""
    best = None
    for ln in str(said or "").splitlines():
        p = ln.split()
        if len(p) == 4 and p[0] == "FACE":
            try:
                a, n, w = int(p[1]), int(p[2]), int(float(p[3]))
            except ValueError:
                continue
            if n and (best is None or w > best[1]):
                best = (a, w)
    return best[0] if best else None


def upright(img, timeout=40):
    """(picture, sure): the card turned so the face on it stands up. Without a face it stays as it is, and sure is False."""
    if sys.platform != "win32":
        return img, False
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            s = img.copy()
            s.thumbnail((1000, 1000), Image.LANCZOS)
            for a in (0, 90, 180, 270):
                turn(s, a).convert("RGB").save(os.path.join(d, "%d.png" % a))
            a = pick_turn(_run_ps(FACE_PS, {"GM_FACE_DIR": d}, timeout))
    except Exception:
        a = None                                 # an older Windows, or the detector is missing: the turn button is there
    return (img, False) if a is None else (turn(img, a), True)


def take():
    """One press: scan, cut out, turn. -> (picture, sure of its direction)."""
    return upright(find_card(scan()))


# ------------------------------------------------------------------ kept with the voucher, in the shop's own database
def ensure(s):
    s.db.execute("CREATE TABLE IF NOT EXISTS seller_ids (invoice TEXT PRIMARY KEY, img BLOB NOT NULL, ts TEXT NOT NULL)")


def jpeg(img, quality=90, width=None):
    im = img.convert("RGB")
    if width and im.width > width:
        im = im.resize((width, int(im.height * width / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=quality, dpi=(DPI, DPI))
    return b.getvalue()


def save(s, number, img):
    import core
    ensure(s)
    s.db.execute("INSERT OR REPLACE INTO seller_ids (invoice, img, ts) VALUES (?,?,?)", (number, jpeg(img), core.now()))
    s.db.commit()


def load(s, number):
    """The kept picture, or None."""
    ensure(s)
    r = s.one("SELECT img FROM seller_ids WHERE invoice=?", (number,))
    return Image.open(io.BytesIO(r["img"])).convert("RGB") if r else None


def purchases(s, a, b, limit=300):
    """The purchase vouchers between two days, for the reports page: who, how many grams, how much, with an ID or not."""
    ensure(s)
    return s.q("""SELECT i.number, i.created_at, i.customer_name, i.customer_phone, i.total, i.status, u.name AS user_name,
                         (SELECT ROUND(SUM(ii.weight),3) FROM invoice_items ii WHERE ii.invoice_id=i.id) grams,
                         EXISTS(SELECT 1 FROM seller_ids d WHERE d.invoice=i.number) has_id
                  FROM invoices i JOIN users u ON u.id=i.user_id WHERE i.kind='purchase' AND substr(i.created_at,1,10) BETWEEN ? AND ?
                  ORDER BY i.created_at DESC LIMIT ?""", (a, b, limit))
