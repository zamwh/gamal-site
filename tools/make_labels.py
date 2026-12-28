# -*- coding: utf-8 -*-
"""The small gold words of the invoice's paper («الجوال:», «المحترم/ة»…) in the design's own lettering (Noto Kufi Arabic Bold, SIL Open
Font License), kept as pictures in assets/labels/ so the program needs no extra font. Run by hand when a word is added:
    python3 tools/make_labels.py NotoKufiArabic-Bold.ttf [the font with «/», when the Arabic one has none]"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "labels")
WORDS = {"mubaa": ("مباع للأخ/ت", 1), "mohtaram": ("المحترم/ة", 0), "jawwal": ("الجوال", 1), "hawiya": ("الهوية", 1), "min": ("استلمنا من", 1), "ishtarayna": ("اشترينا من", 1), "ala": ("على العميل", 1),
         "t_receipt": ("سند قبض", 0), "t_debt": ("سند دين", 0), "t_buy": ("سند شراء ذهب", 0)}
PX, H, BASE = 120, 200, 135                 # the font's size, the picture's height and the line the letters stand on


def main(font, latin=None):
    f, fl = ImageFont.truetype(font, PX), ImageFont.truetype(latin or font, PX)
    os.makedirs(OUT, exist_ok=True)
    for k, (w, colon) in WORDS.items():
        im = Image.new("L", (1400, H), 0)
        d = ImageDraw.Draw(im)
        x = 1380
        for i, part in enumerate(w.split("/")):
            if i:
                d.text((x - 2, BASE), "/", font=fl, fill=255, anchor="rs")
                x -= fl.getlength("/") + 4
            d.text((x, BASE), part, font=f, fill=255, anchor="rs", direction="rtl", language="ar")
            x -= f.getlength(part, direction="rtl", language="ar")
        if colon:                            # the design's two square dots
            x, q = im.getbbox()[0] - 16, 22
            d.rectangle((x - q, BASE - q, x, BASE), fill=255)
            d.rectangle((x - q, BASE - 78, x, BASE - 78 + q), fill=255)
        b = im.getbbox()
        im.crop((b[0], 0, b[2], H)).save(os.path.join(OUT, k + ".png"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
