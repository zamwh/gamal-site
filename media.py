# -*- coding: utf-8 -*-
"""Piece photos: validate, orient, resize, gentle clarity, small corner watermark. Uploads from PC or phone."""
import base64
import io
import os
import re
import secrets
import time

try:
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
except ImportError:       # a server without Pillow still serves films and keeps photos as they came
    Image = ImageEnhance = ImageFilter = ImageOps = None

from core import GoldError

MAX_EDGE = 1600


def enhance(im):
    """Gentle: a touch of contrast, warmth-safe saturation and clarity. Never changes the piece's look."""
    im = ImageOps.exif_transpose(im).convert("RGB")
    if max(im.size) > MAX_EDGE:
        im.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    im = ImageEnhance.Contrast(im).enhance(1.06)
    im = ImageEnhance.Color(im).enhance(1.05)
    im = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=55, threshold=2))
    return im


def watermark(im, logo_path, rel=0.11, opacity=0.6):
    """Small logo in the bottom-left corner, away from the piece."""
    if not logo_path or not os.path.exists(logo_path):
        return im
    logo = Image.open(logo_path).convert("RGBA")
    w = max(48, int(im.width * rel))
    logo = logo.resize((w, int(logo.height * w / logo.width)), Image.LANCZOS)
    a = logo.split()[3].point(lambda v: int(v * opacity))
    logo.putalpha(a)
    m = int(im.width * 0.025)
    base = im.convert("RGBA")
    base.alpha_composite(logo, (m, base.height - logo.height - m))
    return base.convert("RGB")


def _own():
    """A new picture's name. In a press made on the second laptop while alone: the same name on both laptops (core.past)."""
    import core
    return "s" + core.new_id()[:20] if core.past().get("u") else "%d_%s" % (time.time(), secrets.token_hex(5))


def save_piece_photo(data_url, folder, logo_path=None, crop=None, enhance_it=True):
    m = re.match(r"data:image/(jpeg|jpg|png|webp|heic);base64,(.+)$", data_url or "", re.S)
    if not m:
        raise GoldError("الصورة لازم تكون JPG أو PNG")
    blob = base64.b64decode(m.group(2), validate=False)
    if len(blob) > 15_000_000:
        raise GoldError("الصورة كبيرة جداً")
    try:
        im = Image.open(io.BytesIO(blob))
        im.load()
    except Exception:
        raise GoldError("ملف الصورة غير صالح")
    return save_image(im, folder, logo_path, crop, enhance_it)


def save_image(im, folder, logo_path=None, crop=None, enhance_it=True, prefix="", quality=86, max_edge=None):
    if enhance_it:
        im = enhance(im)
    else:                                    # already processed at the branch: keep it as it is
        im = ImageOps.exif_transpose(im).convert("RGB")
        me = max_edge or MAX_EDGE
        if max(im.size) > me:
            im.thumbnail((me, me), Image.LANCZOS)
    if crop:
        im = im.crop(crop)
    im = watermark(im, logo_path)
    name = f"{prefix}{_own()}.jpg"
    os.makedirs(folder, exist_ok=True)
    im.save(os.path.join(folder, name), "JPEG", quality=quality, optimize=True, progressive=True)
    return name


def compress_video(src, folder, max_sec=20):
    """The shop's hero video: keeps the source's own frame rate and picture, no audio, small file that starts playing at once
    (faststart). Returns (video file name, poster file name). The poster is a lit frame from the middle, not the dark first frame."""
    import shutil
    import subprocess
    ff = shutil.which("ffmpeg")
    os.makedirs(folder, exist_ok=True)
    base = f"hv_{int(time.time())}_{secrets.token_hex(4)}"
    if not ff:       # no video tool on this computer: an ordinary mp4 of a sensible size is kept exactly as it came (no poster)
        head = open(src, "rb").read(12)
        if head[4:8] == b"ftyp" and os.path.getsize(src) <= 15 * 1048576:
            shutil.copyfile(src, os.path.join(folder, base + ".mp4"))
            return base + ".mp4", ""
        raise GoldError("ما لقيت أداة تصغير الفيديو على السيرفر. أرسل الفيديو بصيغة mp4 وبحجم أقل من 15 ميجا.")
    out, poster = os.path.join(folder, base + ".mp4"), os.path.join(folder, base + ".jpg")
    dur = 0.0
    try:
        pr = shutil.which("ffprobe")
        if pr:
            dur = float(subprocess.run([pr, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                       capture_output=True, text=True, timeout=30).stdout.strip() or 0)
    except Exception:
        dur = 0.0
    r = subprocess.run([ff, "-y", "-i", src, "-t", str(max_sec), "-an", "-vf", "scale='min(1080,iw)':-2:flags=lanczos",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "21", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out],
                       capture_output=True, timeout=600)
    if r.returncode != 0 or not os.path.isfile(out):
        raise GoldError("الفيديو ما اشتغل، جرّب تعيد إرساله")
    at = max(0.0, min(dur, max_sec) * 0.62) if dur else 1.0
    subprocess.run([ff, "-y", "-ss", "%.2f" % at, "-i", out, "-frames:v", "1", "-q:v", "3", poster], capture_output=True, timeout=60)
    if not os.path.isfile(poster):
        poster = ""
    return base + ".mp4", (base + ".jpg") if poster else ""


def save_raw_image(raw, folder, prefix=""):
    """No Pillow here: keep a JPEG/PNG/WebP exactly as it came (checked by its first bytes) under a new name."""
    ext = "jpg" if raw[:3] == b"\xff\xd8\xff" else "png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else "webp" if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" else None
    if not ext:
        raise GoldError("الصورة لازم تكون JPG أو PNG")
    if len(raw) > 15_000_000:
        raise GoldError("الصورة كبيرة جداً")
    os.makedirs(folder, exist_ok=True)
    name = f"{prefix}{_own()}.{ext}"
    with open(os.path.join(folder, name), "wb") as f:
        f.write(raw)
    return name
