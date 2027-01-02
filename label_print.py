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


def _tray(label, k):
    """A tray's label: the QR on one face; its kind, its number large, how many it holds on the other."""
    W, H = int(round(TAIL["w"] * k)), int(round(TAIL["h"] * k))
    can, m = Image.new("L", (W, H), 255), _qr_matrix(label["link"])
    d, n = ImageDraw.Draw(can), len(m)
    mod = max(1, int(min(10.6 * k, H - 2 * k) // n))
    qx, qy = int(round(TAIL["tail"] * k + (TAIL["face"] * k - n * mod) / 2)), (H - n * mod) // 2
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                d.rectangle([qx + c * mod, qy + r * mod, qx + (c + 1) * mod - 1, qy + (r + 1) * mod - 1], fill=0)
    fx, fw = (TAIL["tail"] + TAIL["face"] + TAIL["fold"]) * k, TAIL["face"] * k
    ims = []
    for t, mm in (("طبق " + label["kind"], 2.6), (str(label["tray"]), 4.6), ("السعة %d" % label["cap"], 2.1)):
        im = _line(t, "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", int(round(mm * k)))
        ims.append(im.crop(Image.eval(im, lambda v: 255 - v).getbbox()))
    top, bot = 1.4 * k, H - 1.4 * k
    gap, y = (bot - top - sum(i.height for i in ims)) / 2, top
    for im in ims:
        can.paste(im, (int(round(fx + (fw - im.width) / 2)), int(round(y))))
        y += im.height + gap
    return can


def ear_cut(label):
    """Where an earring's label is cut, both sides of the fold. With the word beside the QR a little more is kept (31 Dec 2026)."""
    d = 2.8 if label.get("origin") else 0
    return EAR_CUT_L + d, EAR_CUT_R - d


def _origin(can, k, x0, x1, text):
    """One or two words standing beside the QR (between x0 and x1, dots), read from the bottom up: the QR stays where it is, same size."""
    H = can.height
    for mm in (2.7, 2.55, 2.4, 2.25, 2.1, 1.95, 1.8, 1.65, 1.5):
        im = _line(text, "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", max(6, int(round(mm * k))))
        im = im.crop(Image.eval(im, lambda v: 255 - v).getbbox() or (0, 0, im.width, im.height))
        if im.width <= H - 2.2 * k and im.height <= x1 - x0:
            break
    im = im.rotate(90, expand=True, fillcolor=255)
    can.paste(im, (int(round(x0 + (x1 - x0 - im.width) / 2)), int(round((H - im.height) / 2))), Image.eval(im, lambda v: 255 - v))


def is_earring(label):
    """Earrings get their own layout (a cut zone across the fold)."""
    return "حلق" in str((label or {}).get("type") or "")


LABEL_STYLES = ("classic", "hero", "badge", "rules")     # the regular piece label's designs, picked once in the settings


def render_tail(label, dpi=300, dx=0.0, dy=0.0, flip=False, earring_name=False, style="classic"):
    """The tail label as a black-and-white picture, exactly 75×13 mm at `dpi` dots per inch. dx/dy (mm) nudge the whole print.
    flip: the roll's tail is on the right: the parts change sides, the writing stays upright.
    An earring (type «حلق») keeps the QR exactly where it always is, and its writing in a block the QR's size mirrored
    across the fold: everything between them stays blank, so the spare part can be cut off after sticking.
    The shop's name is left off an earring unless earring_name is on.
    style: the regular label's design (classic / hero / badge / rules); earrings always keep their own layout."""
    k = dpi / 25.4
    if label.get("tray"):
        return _finish(_tray(label, k), k, flip, dx, dy)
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
        qx = int(round((TAIL["tail"] + ear_cut(label)[0]) / 2 * k - q / 2)) if not label.get("origin") else int(round((TAIL["tail"] + 1.0) * k))
    d = ImageDraw.Draw(can)
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                d.rectangle([qx + c * mod, qy + r * mod, qx + (c + 1) * mod - 1, qy + (r + 1) * mod - 1], fill=0)
    if is_earring(label):   # cut guides: thin dashes at the two cuts, mirrored across the fold (they meet when folded)
        cut_l, cut_r = (c * k for c in ear_cut(label))
        lw, dash, gap_ = max(1, int(round(.2 * k))), .8 * k, .6 * k
        for cx in (cut_l, cut_r):
            yy = .6 * k
            while yy < H - .6 * k:
                x0 = int(round(cx - lw / 2))
                d.rectangle([x0, int(round(yy)), x0 + lw - 1, int(round(min(yy + dash, H - .6 * k)))], fill=0)
                yy += dash + gap_
    if label.get("origin"):
        _origin(can, k, qx + q + 1.0 * k, (ear_cut(label)[0] - .5 if is_earring(label) else TAIL["tail"] + TAIL["face"] - .5) * k, label["origin"])
    # face 2: the shop, a line, type · karat, code, weight — fitted to the face, shrinking together if a long type needs it
    f2x = (TAIL["tail"] + TAIL["face"] + TAIL["fold"]) * k
    f2w = TAIL["face"] * k
    pad_x, top, bottom = 0.9 * k, 1.15 * k, H - 1.15 * k        # room above and below: a roll a little off cuts nothing (Dec 2026)
    ear = is_earring(label)
    with_name = (not ear) or bool(earring_name)
    if ear:                                            # breathing room above and below (less when the name takes a line)
        m_v = 0.6 if earring_name else 1.0
        top, bottom = m_v * k, H - m_v * k
    if ear:   # writing centred on what is kept of face two after the cut (the cut to the label's end), 1.3 mm in from each
        f2x = (ear_cut(label)[1] + 1.3) * k
        f2w, pad_x = (TAIL["w"] - 1.3 - ear_cut(label)[1] - 1.3) * k, 0.3 * k
    typ = str(label.get("type") or "").strip()
    weight = ("%g" % float(label.get("weight") or 0))
    sizes = {"top": 2.15, "name": 2.75, "type": 2.1, "code": 2.6, "w": 2.1}        # font size, mm
    if ear:                                            # smaller writing on the earring's short block
        sizes.update(name=2.6, type=2.1, code=2.4, w=2.2)
    tk = "%s · ع%s" % (typ, label.get("karat")) if typ else "ع%s" % label.get("karat")
    one = None                                         # type · karat · weight on one line under the code: four clear lines, not five tight ones
    if not ear:
        sizes = {"top": 2.15, "name": 2.75, "type": 2.0, "code": 2.6}
        full = lambda mm: _line(tk + " · " + weight + " جم", "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", max(6, int(round(mm * k))))
        one = next((x for x in (full(mm) for mm in (2.1, 2.0, 1.9, 1.8, 1.7)) if x.width <= f2w - 2 * pad_x), None)
        if one is None:                                # a very long type: the weight keeps its own line
            sizes = {"top": 2.15, "name": 2.75, "type": 2.1, "code": 2.6, "w": 2.1}
    for scale in (1.0, .95, .9, .85, .8, .75, .7, .65, .6, .55, .5):
        px = {key: max(6, int(round(v * scale * k))) for key, v in sizes.items()}
        lines = (([] if ear else [_line(SHOP_TOP, "label-messiri-700.ttf", "label-plex-lat-700.ttf", px["top"])]) + [
            _line(SHOP_NAME, "label-messiri-700.ttf", "label-plex-lat-700.ttf", px["name"]),
            "rule",
        ] if with_name else []) + ([
            _line(str(label["code"]), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["code"]), one] if one is not None else [
            _line("%s · ع%s" % (typ, label.get("karat")) if typ else "ع%s" % label.get("karat"), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["type"]),
            _line(str(label["code"]), "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["code"]),
            _line(weight + " جم", "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", px["w"]),
        ])
        ink = [x for x in lines if x != "rule"]
        rule_h = max(1, int(round(.2 * k)))
        need = sum(x.height for x in ink) + (rule_h if with_name else 0)
        widest = max(x.width for x in ink)
        if widest <= f2w - 2 * pad_x and need <= (bottom - top) * (.97 if one is None and not ear else .86):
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
    return _finish(can, k, flip, dx, dy, ear_cut(label) if ear else None)


def _tail_right(im, k, ear):
    """The same label for a roll wound with its tail on the right (the factory's, Dec 2026): each part changes sides and keeps
    its writing upright — the text, the fold, the QR, then the tail. (It used to be a half turn: right on the piece, but it
    came out of the printer upside down.) An earring's cut lines change sides with the parts they cut."""
    a, b, c, w = TAIL["tail"], TAIL["tail"] + TAIL["face"], TAIL["tail"] + TAIL["face"] + TAIL["fold"], TAIL["w"]
    parts = [(a, b), (c, w)]
    if ear:
        t = .3
        cl, cr = ear
        parts = [(a, cl - t), (cl - t, cl + t), (cr - t, cr + t), (cr + t, w)]
    out = Image.new(im.mode, im.size, 1 if im.mode == "1" else 255)
    for x0, x1 in parts:
        p0, p1 = int(round(x0 * k)), min(im.width, int(round(x1 * k)))
        out.paste(im.crop((p0, 0, p1, im.height)), (im.width - p1, 0))
    return out


def _finish(can, k, flip, dx, dy, ear=None):
    # black and white only: a thermal printer has no grey
    out = can.point(lambda v: 0 if v < 185 else 255, "1")       # edges count as ink: strokes stay full, as on screen
    if flip:
        out = _tail_right(out, k, ear)
    sx, sy = int(round(dx * k)), int(round(dy * k))
    if sx or sy:
        moved = Image.new("1", out.size, 1)
        moved.paste(out, (sx, sy))
        out = moved
    return out


# ---------------------------------------------------------------- the other designs of the regular label
def _styled(label, dpi, style):
    """Designs made for a 203-dpi thermal head: 1.4 mm clear of every edge of face two (a slightly shifted roll never cuts
    them), no hairlines, white writing only as large digits.
    hero: the name, the code large in the middle, type · karat · weight on one line;
    badge: a black stamp with the karat in large white digits, the details beside it;
    rules: the name over a thick rule, the code, then weight | karat | type.
    The QR is the current label's, same dots, same place."""
    k = dpi / 25.4
    W, H = int(round(TAIL["w"] * k)), int(round(TAIL["h"] * k))
    can = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(can)
    f1x, f2x, fw = TAIL["tail"] * k, (TAIL["tail"] + TAIL["face"] + TAIL["fold"]) * k, TAIL["face"] * k
    typ = str(label.get("type") or "").strip()
    karat = str(label.get("karat") or "")
    weight = ("%g" % float(label.get("weight") or 0)) + " جم"
    code = str(label["code"])
    AR, LAT, NAMEF = "label-plex-ar-700.ttf", "label-plex-lat-700.ttf", "label-messiri-700.ttf"
    M = 1.4 * k
    c2 = f2x + fw / 2
    # the QR exactly as on the current label
    m = _qr_matrix(label["link"])
    n = len(m)
    side = min(11.5 * k, (TAIL["h"] - 1.2) * k)
    mod = max(1, int(side // n))
    q = n * mod
    qx, qy = int(round(f1x + (fw - q) / 2)), int(round((H - q) / 2))
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                d.rectangle([qx + c * mod, qy + r * mod, qx + (c + 1) * mod - 1, qy + (r + 1) * mod - 1], fill=0)

    if label.get("origin"):
        _origin(can, k, qx + q + 1.0 * k, (TAIL["tail"] + TAIL["face"] - .5) * k, label["origin"])

    def line(text, font, mm, maxw):
        while True:
            im = _line(text, font, LAT, max(6, int(round(mm * k))))
            if im.width <= maxw or mm < 1.2:
                return im
            mm *= .94

    def put(img, cx, y, white=False):
        can.paste(255 if white else img, (int(round(cx - img.width / 2)), int(round(y))), Image.eval(img, lambda v: 255 - v))

    def column(items, cx, top, bot):
        """items stacked from top to bot with equal gaps (a rule is ('rule', thickness, width))."""
        hs = [it[1] if isinstance(it, tuple) else it.height for it in items]
        g = max(0.0, (bot - top - sum(hs)) / max(1, len(items) - 1))
        y = top
        for it, h in zip(items, hs):
            if isinstance(it, tuple):
                d.rectangle([int(round(cx - it[2] / 2)), int(round(y)), int(round(cx + it[2] / 2)), int(round(y)) + it[1] - 1], fill=0)
            else:
                put(it, cx, y)
            y += h + g

    full = fw - 2 * M
    top, bot = M - .35 * k, H - M + .35 * k
    if style == "hero":
        tk = " · ".join(x for x in (typ, "ع" + karat, weight) if x.strip())
        column([line(SHOP_NAME, NAMEF, 2.35, full), line(code, LAT, 3.5, full), line(tk, AR, 1.95, full)], c2, top, bot)
    elif style == "badge":
        bw = 6.0 * k
        bx, by = f2x + fw - M - bw, (H - bw) / 2
        d.rounded_rectangle([bx, by, bx + bw, by + bw], radius=int(1.2 * k), fill=0)
        num = line(karat or "21", LAT, 3.1, bw - 1.2 * k)
        kk = line("K", LAT, 1.5, bw)

        def ink_rows(im):                              # the inked rows of a line (its picture has padding above and below)
            bb = Image.eval(im, lambda v: 255 - v).getbbox() or (0, 0, im.width, im.height)
            return bb[1], bb[3]
        n0, n1 = ink_rows(num)
        k0, k1 = ink_rows(kk)
        gap = .55 * k
        hh = (n1 - n0) + gap + (k1 - k0)
        y0 = by + (bw - hh) / 2
        put(num, bx + bw / 2, y0 - n0, white=True)
        put(kk, bx + bw / 2, y0 + (n1 - n0) + gap - k0, white=True)
        left, right = f2x + M, bx - .9 * k
        mw = right - left
        items = [line(SHOP_NAME, NAMEF, 2.0, mw)] + ([line(typ, AR, 1.85, mw)] if typ else []) + [line(code, LAT, 2.45, mw), line(weight, AR, 1.85, mw)]
        column(items, (left + right) / 2, top, bot)
    else:   # rules
        nm = line(SHOP_NAME, NAMEF, 2.45, full)
        thick = max(2, int(round(.35 * k)))
        tail = " | ".join(x for x in (weight, "ع" + karat, typ) if x.strip())
        column([nm, ("rule", thick, full), line(code, LAT, 3.0, full), line(tail, AR, 1.85, full)], c2, top, bot)
    return can


# ---------------------------------------------------------------- ZPL (Zebra): the picture as one graphic field
def zpl(img, copies=1, ink=0.0, top=0):
    """^GF with the picture's own dots: 1 = black in ZPL; Pillow's '1' mode stores 1 = white, so the bits are flipped.
    ink −50…+50 %: the Zebra's own darkness, relative to its setting (^MD −30…+30).
    top: dot rows the whole print moves, minus = up (^LT, the printer's own label top: nothing is cut off the picture)."""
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
    # ^LT is sent every time (0 too): the printer keeps the last one it was given
    return ("^XA^CI28^MNY%s^LT%d^PW%d^LL%d^LH0,0^FO0,0^GFA,%d,%d,%d,%s^FS^PQ%d,0,1,Y^XZ"
            % ("^MD%d" % md if md else "", max(-120, min(120, int(top))), w, h, total, total, row, raw.hex().upper(), max(1, min(50, int(copies))))).encode("ascii")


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
        # up/down is the printer's job (Dec 2026): moved inside the picture, «مجوهرات» on the top edge was cut off at half a millimetre
        send_raw(name, zpl(render_tail(label, res, dx, 0, flip, earring_name, style), copies, ink, int(round(dy * res / 25.4))))
        return "zpl"
    res = int(dpi or 0) or printer_dpi(name) or 300
    gdi_print(name, render_tail(label, res, dx, dy, flip, earring_name, style), TAIL["w"], TAIL["h"], copies)
    return "gdi"
