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
R_T_OUT, R_T_IN = .455 * S, .352 * S        # band of the curved words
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


def ring(d, r, w):
    d.ellipse((C - r, C - r, C + r, C + r), outline=255, width=int(w))


def beads(d, r, n, size):
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = C + r * math.sin(a), C - r * math.cos(a)
        d.ellipse((x - size, y - size, x + size, y + size), fill=255)


def main():
    ink = np.zeros((S, S), np.float32)
    arc(ink, "مجوهرات جمال المشرقي للذهب", MS, PL, True, .74, 34)
    arc(ink, "GAMAL ALMSHRQI GOLD & JEWELRY", MS, PL, False, .5, 34)
    img = Image.fromarray(ink.astype(np.uint8))
    d = ImageDraw.Draw(img)
    ring(d, .495 * S, .016 * S)                        # the double outer border
    ring(d, .468 * S, .006 * S)
    ring(d, .338 * S, .006 * S)                        # the inner circle, with a row of beads inside it
    beads(d, .318 * S, 72, .0042 * S)
    rm = (R_T_OUT + R_T_IN) / 2
    for sx in (-1, 1):
        star(d, C + sx * rm, C, .028 * S)
    # the shop's mark in the middle, in the stamp's single ink
    em = Image.open(os.path.join(BASE, "assets", "logo_emblem.png")).convert("RGBA").getchannel("A")
    em = em.crop(em.getbbox())
    eh = int(.25 * S)
    em = em.resize((int(em.width * eh / em.height), eh), Image.LANCZOS)
    img.paste(255, (int(C - em.width / 2), int(C - .285 * S)), em)
    # the date box (the date itself is written for each sale) and the words under it
    bw, bh, by = .205 * S, .052 * S, C + .085 * S
    d.rounded_rectangle((C - bw, by - bh, C + bw, by + bh), radius=int(.018 * S), outline=255, width=int(.007 * S))
    centre_text(img, "فاتورة إلكترونية معتمدة", MS, PL, .042 * S, by + bh + .06 * S)
    img = img.resize((OUT, OUT), Image.LANCZOS)
    out = Image.new("LA", (OUT, OUT), 0)
    out.putalpha(img)
    out.save(os.path.join(BASE, "assets", "stamp_ring.png"))
    print("saved", OUT)


if __name__ == "__main__":
    main()
