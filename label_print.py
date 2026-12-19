"""Piece labels printed STRAIGHT to the label printer (Dec 2026), never through the screen's engine.

Why: printing through the screen's engine (WebView2) could leave a print job hanging inside it, and then the whole screen froze
until the program was closed. Here the label is drawn as an exact black-and-white picture at the printer's own resolution
(203, 300 or 600 dots per inch) and handed to Windows' print queue:
  * a Zebra (ZPL) printer gets the picture as ZPL commands, sent raw: every dot exactly where it was drawn, nothing scaled;
  * any other printer gets the same picture through Windows' ordinary printing (GDI), on a page the label's size.
Nothing here touches the window, and nothing holds the shop lock.

The 75×13 mm tail label (the shop's roll): a 31 mm tail left bare, face 1 (21.5 mm) the QR, a 1 mm fold left bare,
face 2 (21.5 mm) «مجوهرات / جمال المشرقي», a line, «type · ع21», the piece code, the weight.
"""
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(BASE, "assets", "fonts")
try:
    import arabic_reshaper
except ImportError:                       # running from the source folder: the pure-python libraries sit in pos_lib
    sys.path.insert(0, os.path.join(BASE, "pos_lib"))
    import arabic_reshaper

TAIL = {"w": 75.0, "h": 13.0, "tail": 31.0, "face": 21.5, "fold": 1.0}
SHOP_TOP, SHOP_NAME = "مجوهرات", "جمال المشرقي"
_fonts = {}


def _font(name, px):
    key = (name, px)
    if key not in _fonts:
        basic = ImageFont.Layout.BASIC if hasattr(ImageFont, "Layout") else ImageFont.LAYOUT_BASIC     # older Pillow (the server's) has no Layout
        _fonts[key] = ImageFont.truetype(os.path.join(FONTS, name), px, layout_engine=basic)
    return _fonts[key]


def _is_ar(ch):
    return "؀" <= ch <= "ۿ" or "ﭐ" <= ch <= "﻿"


def _runs(text):
    """Logical runs: (kind, text), kind 'A' Arabic, 'L' digits/Latin, 'N' spaces and dots between them.
    A dot between digits belongs to the number (148.6)."""
    cls = []
    for ch in text:
        cls.append("A" if _is_ar(ch) else ("N" if ch.isspace() or ch in "·.-" else "L"))
    for i, ch in enumerate(text):                       # 148.6: the dot is part of the number
        if cls[i] == "N" and ch in ".-" and 0 < i < len(text) - 1 and cls[i - 1] == "L" and cls[i + 1] == "L":
            cls[i] = "L"
    out = []
    for ch, c in zip(text, cls):
        if out and out[-1][0] == c:
            out[-1] = (c, out[-1][1] + ch)
        else:
            out.append((c, ch))
    return out


def _line(text, ar_font, lat_font, px):
    """One right-to-left line as a tight grey picture (ink only)."""
    parts = []
    for kind, t in reversed(_runs(text)):                  # right-to-left: the last logical run is drawn leftmost
        if kind == "A":
            parts.append((arabic_reshaper.reshape(t)[::-1], _font(ar_font, px)))
        else:
            parts.append((t, _font(lat_font, px)))
    widths = [max(1, int(round(f.getlength(t)))) for t, f in parts]
    asc = max(f.getmetrics()[0] for _, f in parts)
    dsc = max(f.getmetrics()[1] for _, f in parts)
    img = Image.new("L", (sum(widths) + 4, asc + dsc + 4), 255)
    d = ImageDraw.Draw(img)
    x = 2
    for (t, f), w in zip(parts, widths):
        d.text((x, 2 + asc - f.getmetrics()[0]), t, font=f, fill=0)
        x += w
    box = Image.eval(img, lambda v: 255 - v).getbbox()
    return img.crop(box) if box else img.crop((0, 0, 1, 1))


def _qr_matrix(link):
    import qrcode
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=1, border=0)    # the white face around is the quiet zone
    q.add_data(link)
    q.make(fit=True)
    return q.get_matrix()


# earring cuts: 8 mm each side of the middle of the fold (53 mm), so the two dashed lines meet when the label is folded
EAR_CUT_L = TAIL["tail"] + TAIL["face"] + TAIL["fold"] / 2 - 8.0
EAR_CUT_R = TAIL["tail"] + TAIL["face"] + TAIL["fold"] / 2 + 8.0


def is_earring(label):
    """Earrings get their own layout (a cut zone across the fold)."""
    return "حلق" in str((label or {}).get("type") or "")


LABEL_STYLES = ("classic", "royal", "band", "mono")     # the regular piece label's designs, picked once in the settings


def render_tail(label, dpi=300, dx=0.0, dy=0.0, flip=False, earring_name=False, style="classic"):
    """The tail label as a black-and-white picture, exactly 75×13 mm at `dpi` dots per inch. dx/dy (mm) nudge the whole print.
    An earring (type «حلق») keeps the QR exactly where it always is, and its writing in a block the QR's size mirrored
    across the fold: everything between them stays blank, so the spare part can be cut off after sticking.
    The shop's name is left off an earring unless earring_name is on.
    style: the regular label's design (classic / royal / band / mono); earrings always keep their own layout."""
    k = dpi / 25.4
    if style in LABEL_STYLES and style != "classic" and not is_earring(label):
        return _finish(_styled(label, dpi, style), k, flip, dx, dy)
    W, H = int(round(TAIL["w"] * k)), int(round(TAIL["h"] * k))
    can = Image.new("L", (W, H), 255)
    # face 1: the QR, every square a whole number of dots (sharp on any printer)
    m = _qr_matrix(label["link"])
    n = len(m)
    face1_x = TAIL["tail"] * k
    side = min(11.5 * k, (TAIL["h"] - 1.2) * k)
    mod = max(1, int(side // n))
    q = n * mod
    qx, qy = int(round(face1_x + (TAIL["face"] * k - q) / 2)), int(round((H - q) / 2))
    if is_earring(label):          # earring: the QR centred on what is kept of face one after the cut (the face's start to the cut)
        qx = int(round((TAIL["tail"] + EAR_CUT_L) / 2 * k - q / 2))
    d = ImageDraw.Draw(can)
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                d.rectangle([qx + c * mod, qy + r * mod, qx + (c + 1) * mod - 1, qy + (r + 1) * mod - 1], fill=0)
    if is_earring(label):   # cut guides: thin dashes at the two cuts, mirrored across the fold (they meet when folded)
        cut_l, cut_r = EAR_CUT_L * k, EAR_CUT_R * k
        lw, dash, gap_ = max(1, int(round(.2 * k))), .8 * k, .6 * k
        for cx in (cut_l, cut_r):
            yy = .6 * k
            while yy < H - .6 * k:
                x0 = int(round(cx - lw / 2))
                d.rectangle([x0, int(round(yy)), x0 + lw - 1, int(round(min(yy + dash, H - .6 * k)))], fill=0)
                yy += dash + gap_
    # face 2: the shop, a line, type · karat, code, weight — fitted to the face, shrinking together if a long type needs it
    f2x = (TAIL["tail"] + TAIL["face"] + TAIL["fold"]) * k
    f2w = TAIL["face"] * k
    pad_x, top, bottom = 0.9 * k, 0.45 * k, H - 0.45 * k
    ear = is_earring(label)
    with_name = (not ear) or bool(earring_name)
    if ear:                                            # breathing room above and below (less when the name takes a line)
        m_v = 0.6 if earring_name else 1.0
        top, bottom = m_v * k, H - m_v * k
    if ear:   # writing centred on what is kept of face two after the cut (the cut to the label's end), 1.3 mm in from each
        f2x = (EAR_CUT_R + 1.3) * k
        f2w, pad_x = (TAIL["w"] - 1.3 - EAR_CUT_R - 1.3) * k, 0.3 * k
    typ = str(label.get("type") or "").strip()
    weight = ("%g" % float(label.get("weight") or 0))
    sizes = {"top": 1.8, "name": 3.15, "type": 2.5, "code": 3.0, "w": 2.45}        # font size, mm
    if ear:                                            # smaller writing on the earring's short block
        sizes.update(name=2.6, type=2.1, code=2.4, w=2.2)
    for scale in (1.0, .95, .9, .85, .8, .75, .7, .65, .6, .55, .5):
        px = {key: max(6, int(round(v * scale * k))) for key, v in sizes.items()}
        lines = (([] if ear else [_line(SHOP_TOP, "label-messiri-600.ttf", "label-plex-lat-700.ttf", px["top"])]) + [
            _line(SHOP_NAME, "label-messiri-700.ttf", "label-plex-lat-700.ttf", px["name"]),
            "rule",
        ] if with_name else []) + [
            _line("%s · ع%s" % (typ, label.get("karat")) if typ else "ع%s" % label.get("karat"), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["type"]),
            _line(str(label["code"]), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["code"]),
            _line(weight + " جم", "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["w"]),
        ]
        ink = [x for x in lines if x != "rule"]
        rule_h = max(1, int(round(.2 * k)))
        need = sum(x.height for x in ink) + (rule_h if with_name else 0)
        widest = max(x.width for x in ink)
        if widest <= f2w - 2 * pad_x and need <= (bottom - top) * .86:
            break
    if ear and with_name:
        # the name keeps its small size; its line sits right under it; the type, code and weight below get the room left, larger
        nm = _line(SHOP_NAME, "label-messiri-700.ttf", "label-plex-lat-700.ttf", max(6, int(round(1.43 * k))))
        rule_h = max(1, int(round(.2 * k)))
        head = nm.height + int(round(.35 * k)) + rule_h
        room = (bottom - top) - head - .5 * k
        for scale in (1.0, .95, .9, .85, .8, .75, .7, .65, .6, .55, .5):
            px = {key: max(6, int(round(v * scale * k))) for key, v in sizes.items()}
            low = [_line("%s · ع%s" % (typ, label.get("karat")) if typ else "ع%s" % label.get("karat"), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["type"]),
                   _line(str(label["code"]), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["code"]),
                   _line(weight + " جم", "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["w"])]
            if max(x.width for x in low) <= f2w - 2 * pad_x and sum(x.height for x in low) <= room * .9:
                break
        y = top
        can.paste(nm, (int(round(f2x + (f2w - nm.width) / 2)), int(round(y))), Image.eval(nm, lambda v: 255 - v))
        y += nm.height + .35 * k
        rw = min(f2w - 2 * pad_x, nm.width + 1.6 * k)
        x0 = f2x + (f2w - rw) / 2
        d.rectangle([int(round(x0)), int(round(y)), int(round(x0 + rw)), int(round(y)) + rule_h - 1], fill=0)
        y += rule_h + .5 * k
        gap = (bottom - y - sum(x.height for x in low)) / 2
        for x in low:
            can.paste(x, (int(round(f2x + (f2w - x.width) / 2)), int(round(y))), Image.eval(x, lambda v: 255 - v))
            y += x.height + gap
        lines = []
    gaps = max(1, len(lines) - 1)
    gap = ((bottom - top) - need) / gaps
    y = top
    name_w = next((x.width for x in lines if x != "rule"), 0) if (with_name and ear) else (lines[1].width if with_name else 0)
    for x in lines:
        if x == "rule":
            rw = min(f2w - 2 * pad_x, name_w + 1.6 * k)
            x0 = f2x + (f2w - rw) / 2
            d.rectangle([int(round(x0)), int(round(y)), int(round(x0 + rw)), int(round(y)) + rule_h - 1], fill=0)
            y += rule_h + gap
            continue
        px0 = int(round(f2x + (f2w - x.width) / 2))
        can.paste(x, (px0, int(round(y))), Image.eval(x, lambda v: 255 - v))
        y += x.height + gap
    return _finish(can, k, flip, dx, dy)


def _finish(can, k, flip, dx, dy):
    # black and white only: a thermal printer has no grey
    out = can.point(lambda v: 0 if v < 185 else 255, "1")       # edges count as ink: strokes stay full, as on screen
    if flip:
        out = out.transpose(Image.Transpose.ROTATE_180 if hasattr(Image, "Transpose") else Image.ROTATE_180)
    sx, sy = int(round(dx * k)), int(round(dy * k))
    if sx or sy:
        moved = Image.new("1", out.size, 1)
        moved.paste(out, (sx, sy))
        out = moved
    return out


# ---------------------------------------------------------------- the other designs of the regular label
_MONO = {}


def _monogram():
    """The shop's mark (the diamond, the G and «جمال»), black on white, from the clean emblem file (cached)."""
    if "img" not in _MONO:
        im = Image.open(os.path.join(BASE, "assets", "logo_emblem.png")).convert("RGBA")
        a = im.getchannel("A").point(lambda v: 255 if v > 110 else 0)
        bb = a.getbbox()
        g = Image.eval(a, lambda v: 255 - v)
        _MONO["img"] = g.crop(bb) if bb else g
    return _MONO["img"]


def _styled(label, dpi, style):
    """royal: fine double frames and a diamond divider; band: the name in white on a black band, the code large under it;
    mono: the name across the top, the shop's mark beside the details. Same QR (same place, same size class) in all."""
    k = dpi / 25.4
    W, H = int(round(TAIL["w"] * k)), int(round(TAIL["h"] * k))
    can = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(can)
    f1x, f2x, fw = TAIL["tail"] * k, (TAIL["tail"] + TAIL["face"] + TAIL["fold"]) * k, TAIL["face"] * k
    lw = max(1, int(round(.18 * k)))
    typ = str(label.get("type") or "").strip()
    tk = "%s · ع%s" % (typ, label.get("karat")) if typ else "ع%s" % label.get("karat")
    weight = ("%g" % float(label.get("weight") or 0)) + " جم"
    AR, LAT, NAMEF = "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", "label-messiri-700.ttf"

    def qr(side_mm):
        m = _qr_matrix(label["link"])
        n = len(m)
        mod = max(1, int(side_mm * k // n))
        q = n * mod
        x0, y0 = int(round(f1x + (fw - q) / 2)), int(round((H - q) / 2))
        for r, row in enumerate(m):
            for c, v in enumerate(row):
                if v:
                    d.rectangle([x0 + c * mod, y0 + r * mod, x0 + (c + 1) * mod - 1, y0 + (r + 1) * mod - 1], fill=0)
        return x0, y0, q

    def put(img, cx, y, white=False):
        mask = Image.eval(img, lambda v: 255 - v)
        can.paste(255 if white else img, (int(round(cx - img.width / 2)), int(round(y))), mask)

    def fit(spec, maxw):
        """spec: [(text, font, mm)] → the lines, all shrunk together until the widest fits maxw."""
        for sc in (1.0, .95, .9, .85, .8, .75, .7, .65, .6, .55, .5):
            ls = [_line(t, f, LAT, max(6, int(round(mm * sc * k)))) for t, f, mm in spec]
            if max(x.width for x in ls) <= maxw:
                return ls
        return ls

    def diamond(cx, cy, r, fill=0):
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)

    c2 = f2x + fw / 2
    if style == "royal":
        x0, y0, q = qr(10.2)
        for g in (.55, .95):
            p = g * k
            d.rounded_rectangle([x0 - p, y0 - p, x0 + q + p, y0 + q + p], radius=int(.6 * k), outline=0, width=lw)
        m1, m2 = .5 * k, .85 * k
        d.rounded_rectangle([f2x + m1, m1, f2x + fw - m1, H - m1], radius=int(1.4 * k), outline=0, width=lw * 2)
        d.rounded_rectangle([f2x + m2, m2, f2x + fw - m2, H - m2], radius=int(1.0 * k), outline=0, width=lw)
        nm, t, c, w = fit([(SHOP_NAME, NAMEF, 2.3), (tk, AR, 1.7), (label["code"], AR, 2.2), (weight, AR, 1.7)], fw - 3.0 * k)
        top, bot = 1.25 * k, H - 1.25 * k
        g = (bot - top - (nm.height + t.height + c.height + w.height + .9 * k)) / 4
        y = top
        put(nm, c2, y)
        y += nm.height + g
        oy = y + .45 * k
        d.rectangle([c2 - 5.5 * k, oy, c2 - .8 * k, oy + lw - 1], fill=0)
        d.rectangle([c2 + .8 * k, oy, c2 + 5.5 * k, oy + lw - 1], fill=0)
        diamond(c2, oy + lw / 2, .42 * k)
        y += .9 * k + g
        for im in (t, c, w):
            put(im, c2, y)
            y += im.height + g
    elif style == "band":
        qr(11.0)
        bh = 4.3 * k
        d.rounded_rectangle([f2x + .5 * k, .5 * k, f2x + fw - .5 * k, .5 * k + bh], radius=int(.9 * k), fill=0)
        nm = fit([(SHOP_NAME, NAMEF, 2.55)], fw - 4.2 * k)[0]
        put(nm, c2, .5 * k + (bh - nm.height) / 2, white=True)
        diamond(f2x + 1.25 * k, .5 * k + bh / 2, .35 * k, fill=255)
        diamond(f2x + fw - 1.25 * k, .5 * k + bh / 2, .35 * k, fill=255)
        c, sub = fit([(label["code"], AR, 3.0), ("%s · %s" % (tk, weight), AR, 2.0)], fw - 1.6 * k)
        y = .5 * k + bh + .45 * k
        put(c, c2, y)
        y += c.height + .35 * k
        put(sub, c2, y)
    else:   # mono
        qr(11.0)
        nm = fit([(SHOP_NAME, NAMEF, 2.2)], fw - 2.4 * k)[0]
        y0 = .75 * k
        put(nm, c2, y0)
        yl = y0 + nm.height + .25 * k
        d.rectangle([f2x + 1.4 * k, yl, f2x + fw - 1.4 * k, yl + lw - 1], fill=0)
        bt, bb = yl + .55 * k, H - .75 * k
        g = _monogram()
        gh = max(1, int(bb - bt))
        g = g.resize((max(1, int(g.width * gh / g.height)), gh), Image.LANCZOS)
        gx = int(f2x + fw - 1.6 * k - g.width)
        can.paste(0, (gx, int(bt)), Image.eval(g, lambda v: 255 - v))
        vx = gx - .8 * k
        d.rectangle([vx, bt + .2 * k, vx + lw - 1, bb - .2 * k], fill=0)
        left = f2x + 1.2 * k
        cc = (left + vx - .3 * k) / 2
        t, c, w = fit([(tk, AR, 1.55), (label["code"], AR, 1.95), (weight, AR, 1.55)], vx - .5 * k - left)
        gg = (bb - bt - t.height - c.height - w.height) / 2
        y = bt
        for im in (t, c, w):
            put(im, cc, y)
            y += im.height + gg
    return can


# ---------------------------------------------------------------- ZPL (Zebra): the picture as one graphic field
def zpl(img, copies=1, ink=0.0):
    """^GF with the picture's own dots: 1 = black in ZPL; Pillow's '1' mode stores 1 = white, so the bits are flipped.
    ink −50…+50 %: the Zebra's own darkness, relative to its setting (^MD −30…+30)."""
    img = img.convert("1")
    w, h = img.size
    row = (w + 7) // 8
    raw = bytes(255 - b for b in img.tobytes())
    if w % 8:                                          # the padding dots at the end of each row stay white
        keep = (0xFF << (8 - w % 8)) & 0xFF
        b = bytearray(raw)
        for r in range(h):
            b[r * row + row - 1] &= keep
        raw = bytes(b)
    total = row * h
    try:
        md = int(round(max(-50.0, min(50.0, float(ink or 0))) * 30 / 50))
    except (TypeError, ValueError):
        md = 0
    # ^MNY: labels with a gap between them; the printer finds each gap with its sensor and starts every label there,
    # instead of counting ^LL dots from the first one (which slides the print a little further on every label).
    return ("^XA^CI28^MNY%s^PW%d^LL%d^LH0,0^FO0,0^GFA,%d,%d,%d,%s^FS^PQ%d,0,1,Y^XZ"
            % ("^MD%d" % md if md else "", w, h, total, total, row, raw.hex().upper(), max(1, min(50, int(copies))))).encode("ascii")


def zpl_picture(data):
    """Back from ZPL to the picture (for the tests: what the printer will draw)."""
    s = data.decode("ascii")
    m = re.search(r"\^PW(\d+)\^LL(\d+).*?\^GFA,(\d+),\d+,(\d+),([0-9A-F]+)\^FS", s)
    w, h, total, row, hx = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5)
    raw = bytes(255 - b for b in bytes.fromhex(hx))
    return Image.frombytes("1", (row * 8, total // row), raw).crop((0, 0, w, h))


def is_zpl_printer(name):
    n = (name or "").lower()
    return "zebra" in n or "zdesigner" in n or " zpl" in n or n.endswith("zpl")


def dpi_from_name(name):
    m = re.search(r"(203|300|600)\s*dpi", name or "", re.I)
    return int(m.group(1)) if m else 0


# ---------------------------------------------------------------- Windows: the print queue, through winspool / gdi32
def _win():
    import ctypes
    from ctypes import wintypes
    return ctypes, wintypes


_WS = None


def _winspool():
    """Windows' print-queue library. Its file is winspool.drv (not a .dll), so the windll shortcut never finds it
    (every print failed with AttributeError('winspool')): load it by its real name, once, with the argument types
    set so 64-bit handles are not cut short."""
    global _WS
    if _WS is not None:
        return _WS
    ctypes, wintypes = _win()
    ws = ctypes.WinDLL("winspool.drv", use_last_error=True)
    H, P, S, D = wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD
    sig = {
        "GetDefaultPrinterW": ([wintypes.LPWSTR, ctypes.POINTER(D)], wintypes.BOOL),
        "OpenPrinterW": ([S, ctypes.POINTER(H), P], wintypes.BOOL),
        "ClosePrinter": ([H], wintypes.BOOL),
        "StartDocPrinterW": ([H, D, P], D),
        "EndDocPrinter": ([H], wintypes.BOOL),
        "StartPagePrinter": ([H], wintypes.BOOL),
        "EndPagePrinter": ([H], wintypes.BOOL),
        "WritePrinter": ([H, P, D, ctypes.POINTER(D)], wintypes.BOOL),
        "DocumentPropertiesW": ([wintypes.HWND, H, S, P, P, D], wintypes.LONG),
    }
    for fn, (args, res) in sig.items():
        f = getattr(ws, fn)
        f.argtypes, f.restype = args, res
    _WS = ws
    return ws


_GDI = None


def _gdi32():
    """gdi32 with argument types set, so a 64-bit device-context handle is passed whole (never squeezed into an int)."""
    global _GDI
    if _GDI is not None:
        return _GDI
    ctypes, wintypes = _win()
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    HDC, I, P = wintypes.HDC, ctypes.c_int, ctypes.c_void_p
    sig = {
        "CreateDCW": ([wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, P], HDC),
        "DeleteDC": ([HDC], wintypes.BOOL),
        "GetDeviceCaps": ([HDC, I], I),
        "StartDocW": ([HDC, P], I),
        "EndDoc": ([HDC], I),
        "StartPage": ([HDC], I),
        "EndPage": ([HDC], I),
        "SetStretchBltMode": ([HDC, I], I),
        "StretchDIBits": ([HDC, I, I, I, I, I, I, I, I, P, P, wintypes.UINT, wintypes.DWORD], I),
    }
    for fn, (args, res) in sig.items():
        f = getattr(g, fn)
        f.argtypes, f.restype = args, res
    _GDI = g
    return g


def default_printer():
    ctypes, wintypes = _win()
    ws = _winspool()
    n = wintypes.DWORD(0)
    ws.GetDefaultPrinterW(None, ctypes.byref(n))
    if not n.value:
        return ""
    buf = ctypes.create_unicode_buffer(n.value)
    ok = ws.GetDefaultPrinterW(buf, ctypes.byref(n))
    return buf.value if ok else ""


def printer_dpi(name):
    """What the printer's driver says about its dots per inch (0 when it cannot say)."""
    ctypes, wintypes = _win()
    g = _gdi32()
    hdc = g.CreateDCW("WINSPOOL", name, None, None)
    if not hdc:
        return 0
    try:
        return int(g.GetDeviceCaps(hdc, 88))            # LOGPIXELSX
    finally:
        g.DeleteDC(hdc)


def send_raw(name, data, title="Gamal label"):
    """Bytes straight into the printer's queue, untouched by the driver (how ZPL is meant to be sent)."""
    ctypes, wintypes = _win()
    ws = _winspool()

    class DOC_INFO_1(ctypes.Structure):
        _fields_ = [("pDocName", wintypes.LPWSTR), ("pOutputFile", wintypes.LPWSTR), ("pDatatype", wintypes.LPWSTR)]
    h = wintypes.HANDLE()
    if not ws.OpenPrinterW(name, ctypes.byref(h), None):
        raise OSError("printer_unavailable")
    try:
        di = DOC_INFO_1(title, None, "RAW")
        if not ws.StartDocPrinterW(h, 1, ctypes.byref(di)):
            raise OSError("printer_unavailable")
        try:
            ws.StartPagePrinter(h)
            done = wintypes.DWORD(0)
            buf = ctypes.create_string_buffer(data, len(data))
            if not ws.WritePrinter(h, buf, len(data), ctypes.byref(done)) or done.value != len(data):
                raise OSError("error")
            ws.EndPagePrinter(h)
        finally:
            ws.EndDocPrinter(h)
    finally:
        ws.ClosePrinter(h)


def gdi_print(name, img, w_mm, h_mm, copies=1, title="Gamal label"):
    """Any other label printer: a page the label's size, the picture placed dot for dot at the printer's resolution."""
    gdi_pages(name, [img.convert("1")] * max(1, min(50, int(copies))), w_mm, h_mm, title=title)


def _devmode(name, w_mm, h_mm, paper=0, landscape=False, color=None):
    """The printer's own settings with the paper, orientation and colour set (DEVMODEW), checked by its driver."""
    ctypes, wintypes = _win()
    ws = _winspool()
    h = wintypes.HANDLE()
    if not ws.OpenPrinterW(name, ctypes.byref(h), None):
        return None
    try:
        size = ws.DocumentPropertiesW(None, h, name, None, None, 0)
        if size <= 0:
            return None
        dm = ctypes.create_string_buffer(size)
        if ws.DocumentPropertiesW(None, h, name, dm, None, 2) < 0:            # DM_OUT_BUFFER: the driver's current settings
            return None
        put = lambda off, val, n=2: ctypes.memmove(ctypes.addressof(dm) + off, int(val).to_bytes(n, "little", signed=True), n)
        fields = int.from_bytes(dm.raw[72:76], "little") | 0x1 | 0x2                    # DM_ORIENTATION | DM_PAPERSIZE
        put(76, 2 if landscape else 1)
        if paper:                                                                        # a standard paper (A5 = 11)
            put(78, paper)
            fields &= ~(0x4 | 0x8)
        else:                                                                            # the label's own size (tenths of a mm)
            put(78, 256)
            put(80, int(round((w_mm if landscape else h_mm) * 10)))
            put(82, int(round((h_mm if landscape else w_mm) * 10)))
            fields |= 0x4 | 0x8
        if color is not None:
            put(92, 2 if color else 1)                                                   # DMCOLOR_COLOR / MONOCHROME
            fields |= 0x800
        put(94, 1)                                                                       # one-sided
        fields |= 0x1000
        put(72, fields, 4)
        if ws.DocumentPropertiesW(None, h, name, dm, dm, 2 | 8) < 0:                     # DM_OUT_BUFFER | DM_IN_BUFFER: the driver checks it
            return None
        return dm
    finally:
        ws.ClosePrinter(h)


def gdi_pages(name, pages, w_mm, h_mm, paper=0, landscape=False, color=None, title="Gamal"):
    """Print pictures, one per page, through Windows' ordinary printing: the page set to the paper (A5) or the label size,
    each picture stretched to the page at the printer's own resolution. Raises OSError('printer_unavailable') when refused."""
    ctypes, wintypes = _win()
    g = _gdi32()
    dm = None
    try:
        dm = _devmode(name, w_mm, h_mm, paper, landscape, color)
    except Exception:
        dm = None
    hdc = g.CreateDCW("WINSPOOL", name, None, dm)
    if not hdc:
        raise OSError("printer_unavailable")
    try:
        dx, dy = g.GetDeviceCaps(hdc, 88), g.GetDeviceCaps(hdc, 90)
        offx, offy = g.GetDeviceCaps(hdc, 112), g.GetDeviceCaps(hdc, 113)      # the edge the printer cannot reach
        tw, th = int(round(w_mm / 25.4 * dx)), int(round(h_mm / 25.4 * dy))

        class BIH(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        class DOCINFOW(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", wintypes.LPCWSTR), ("lpszOutput", wintypes.LPCWSTR),
                        ("lpszDatatype", wintypes.LPCWSTR), ("fwType", wintypes.DWORD)]
        doc = DOCINFOW(ctypes.sizeof(DOCINFOW), title, None, None, 0)
        if g.StartDocW(hdc, ctypes.byref(doc)) <= 0:
            raise OSError("printer_unavailable")
        try:
            g.SetStretchBltMode(hdc, 4)                                         # HALFTONE: a smooth picture when scaled
            for img in pages:
                rgb = img.convert("RGB")
                sw, sh = rgb.size
                bmp = rgb.tobytes("raw", "BGR", (sw * 3 + 3) & ~3, -1)
                bi = BIH(ctypes.sizeof(BIH), sw, sh, 1, 24, 0, len(bmp), 0, 0, 0, 0)
                if g.StartPage(hdc) <= 0:
                    raise OSError("printer_unavailable")
                g.StretchDIBits(hdc, -offx, -offy, tw, th, 0, 0, sw, sh, bmp, ctypes.byref(bi), 0, 0x00CC0020)   # SRCCOPY
                g.EndPage(hdc)
        finally:
            g.EndDoc(hdc)
    finally:
        g.DeleteDC(hdc)


def print_tail(label, printer="", copies=1, dx=0.0, dy=0.0, flip=False, kind="auto", dpi=0, ink=0.0, earring_name=False, style="classic"):
    """Print `copies` tail labels on `printer` (empty = Windows' default). Returns 'zpl' or 'gdi' (how it was sent).
    Raises OSError('printer_unavailable' / 'no_printer' / 'error') when the printer cannot take it."""
    name = printer or default_printer()
    if not name:
        raise OSError("no_printer")
    zebra = kind == "zpl" or (kind == "auto" and is_zpl_printer(name))
    if zebra:
        res = int(dpi or 0) or dpi_from_name(name) or printer_dpi(name) or 203
        res = min((203, 300, 600), key=lambda v: abs(v - res))
        send_raw(name, zpl(render_tail(label, res, dx, dy, flip, earring_name, style), copies, ink))
        return "zpl"
    res = int(dpi or 0) or printer_dpi(name) or 300
    gdi_print(name, render_tail(label, res, dx, dy, flip, earring_name, style), TAIL["w"], TAIL["h"], copies)
    return "gdi"
