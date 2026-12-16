"""Draws assets/stamp_ring.png: the shop's round stamp for the electronic invoice, everything but the date
(the date is written in the middle band for each sale by invoice_render). Run once on a developer machine (needs numpy)."""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import label_print  # noqa: E402

OUT = 640                       # final size (px); drawn 3x bigger and reduced
S = OUT * 3
C = S / 2.0
R_OUT, R_RING_IN = .488 * S, .458 * S       # thick outer ring
R_T_OUT, R_T_IN = .447 * S, .352 * S        # band of the curved words
R_IN_OUT, R_IN_IN = .345 * S, .333 * S      # thin inner ring
MS, PL = "label-messiri-700.ttf", "label-plex-lat-700.ttf"


def strip(text, ar, lat, h):
    """Text as ink (0..255) array, exactly h pixels high."""
    if text.isascii():                                  # Latin words keep their own left-to-right order
        f = label_print._font(lat, int(h * 1.25))
        ln = Image.new("L", (int(f.getlength(text)) + 8, int(h * 2)), 255)
        ImageDraw.Draw(ln).text((4, 2), text, font=f, fill=0)
        ln = ln.crop(Image.eval(ln, lambda v: 255 - v).getbbox())
    else:
        ln = label_print._line(text, ar, lat, int(h * 1.25))
    a = 255 - np.asarray(ln, dtype=np.float32)
    k = h / a.shape[0]
    im = Image.fromarray(a.astype(np.uint8)).resize((max(1, int(a.shape[1] * k)), h), Image.LANCZOS)
    return np.asarray(im, dtype=np.float32)


def arc(ink, text, ar, lat, top, fill_h, gap_deg):
    """Bends the text around the band: on top it reads clockwise, at the bottom upright (counter-clockwise)."""
    band = R_T_OUT - R_T_IN
    h = int(band * fill_h)
    t = strip(text, ar, lat, h)
    r_mid = (R_T_OUT + R_T_IN) / 2
    span = t.shape[1] / r_mid                          # radians the words take at the middle radius
    span = min(span, math.radians(180 - gap_deg))
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    x, y = xx - C, yy - C
    r = np.hypot(x, y)
    pad = (band - h) / 2
    if top:
        th = np.arctan2(x, -y)                         # 0 at 12 o'clock, growing clockwise
        v = (R_T_OUT - pad - r) / h
    else:
        th = np.arctan2(x, y)                          # 0 at 6 o'clock, growing to the right
        v = (r - (R_T_IN + pad)) / h
    u = (th + span / 2) / span
    ok = (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
    ui = np.clip((u * (t.shape[1] - 1)).astype(np.int32), 0, t.shape[1] - 1)
    vi = np.clip((v * (t.shape[0] - 1)).astype(np.int32), 0, t.shape[0] - 1)
    ink[ok] = np.maximum(ink[ok], t[vi[ok], ui[ok]])


def star(d, cx, cy, r):
    pts = []
    for i in range(10):
        a = math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * .42
        pts.append((cx + rr * math.cos(a), cy - rr * math.sin(a)))
    d.polygon(pts, fill=255)


def centre_text(base, text, ar, lat, h, cy):
    t = strip(text, ar, lat, int(h))
    im = Image.fromarray(t.astype(np.uint8))
    base.paste(255, (int(C - im.width / 2), int(cy - im.height / 2)), im)


def main():
    ink = np.zeros((S, S), np.float32)
    arc(ink, "مجوهرات جمال المشرقي", MS, PL, True, .78, 28)
    arc(ink, "GAMAL ALMSHRQI GOLD", MS, PL, False, .56, 28)
    img = Image.fromarray(ink.astype(np.uint8))
    d = ImageDraw.Draw(img)
    for r0, r1 in ((R_OUT, R_RING_IN), (R_IN_OUT, R_IN_IN)):
        d.ellipse((C - r0, C - r0, C + r0, C + r0), fill=255)
        d.ellipse((C - r1, C - r1, C + r1, C + r1), fill=0)
    # re-draw the words (the rings' black fill cleared the middle only; the words live between the rings)
    img = Image.fromarray(np.maximum(np.asarray(img, np.float32), ink).astype(np.uint8))
    d = ImageDraw.Draw(img)
    rm = (R_T_OUT + R_T_IN) / 2
    for sx in (-1, 1):
        star(d, C + sx * rm, C, .03 * S)
    # the middle: city, the date band (date added per sale), «فاتورة إلكترونية»
    bw, by, bh = .30 * S, C, .062 * S
    lw = max(3, int(.008 * S))
    for yy in (by - bh, by + bh):
        d.line((C - bw, yy, C + bw, yy), fill=255, width=lw)
    centre_text(img, "إب - اليمن", MS, PL, .07 * S, by - bh - .085 * S)
    centre_text(img, "فاتورة إلكترونية", MS, PL, .06 * S, by + bh + .075 * S)
    star(d, C, by - bh - .19 * S, .028 * S)
    img = img.resize((OUT, OUT), Image.LANCZOS)
    out = Image.new("LA", (OUT, OUT), 0)
    out.putalpha(img)
    out.save(os.path.join(BASE, "assets", "stamp_ring.png"))
    print("saved", OUT)


if __name__ == "__main__":
    main()
