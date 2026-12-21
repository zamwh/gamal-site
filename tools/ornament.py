"""Calligraphic gold ornaments for print (Dec 2026): strokes that swell and taper like a pen, ending in spirals, with
pointed leaves and pearls — drawn as filled vector shapes, so the press prints them sharp at any size."""
import math


def bez(p0, p1, p2, p3, n=40):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def spiral(c, r0, r1, a0, turns, n=70):
    """From radius r0 at angle a0 (degrees) winding `turns` (negative = the other way) down to r1."""
    out = []
    for i in range(n + 1):
        t = i / n
        r = r0 * (r1 / r0) ** t
        a = math.radians(a0 + 360 * turns * t)
        out.append((c[0] + r * math.cos(a), c[1] + r * math.sin(a)))
    return out


def stroke(pts, w_max, w_start=.08, w_end=.05, peak=.35):
    """A filled pen stroke along the points: thin at both ends, widest at `peak` of its length."""
    L = [0.0]
    for i in range(1, len(pts)):
        L.append(L[-1] + math.dist(pts[i - 1], pts[i]))
    tot = L[-1] or 1
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        t = L[i] / tot
        if t <= peak:
            w = w_start + (w_max - w_start) * math.sin(math.pi / 2 * t / peak)
        else:
            w = w_end + (w_max - w_end) * math.cos(math.pi / 2 * (t - peak) / (1 - peak))
        a, b = pts[max(i - 1, 0)], pts[min(i + 1, len(pts) - 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(dx, dy) or 1
        nx, ny = -dy / d * w / 2, dx / d * w / 2
        left.append((x + nx, y + ny)); right.append((x - nx, y - ny))
    poly = left + right[::-1]
    return "M" + " L".join("%.3f %.3f" % p for p in poly) + " Z"


def curl(p0, p1, p2, p3, r0, r_end, turns, w, peak=.3):
    """A stem (cubic p0→p3) that rolls on into a spiral, tangent to it: turns > 0 curls clockwise on the page."""
    T = (p3[0] - p2[0], p3[1] - p2[1])
    d = math.hypot(*T) or 1
    tx, ty = T[0] / d, T[1] / d
    c = (p3[0] - ty * r0, p3[1] + tx * r0) if turns > 0 else (p3[0] + ty * r0, p3[1] - tx * r0)
    a0 = math.degrees(math.atan2(p3[1] - c[1], p3[0] - c[0]))
    pts = bez(p0, p1, p2, p3, 36) + spiral(c, r0, r_end, a0, turns, 80)[1:]
    return stroke(pts, w, peak=peak)


def leaf(base, tip, width, vein=True):
    """A pointed leaf from base to tip."""
    (x0, y0), (x1, y1) = base, tip
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    nx, ny = -dy / L * width, dx / L * width
    m1 = (x0 + dx * .35 + nx, y0 + dy * .35 + ny)
    m2 = (x0 + dx * .35 - nx, y0 + dy * .35 - ny)
    d = ("M%.3f %.3f C%.3f %.3f %.3f %.3f %.3f %.3f C%.3f %.3f %.3f %.3f %.3f %.3f Z" %
         (x0, y0, m1[0], m1[1], x1 - dx * .15 + nx * .3, y1 - dy * .15 + ny * .3, x1, y1,
          x1 - dx * .15 - nx * .3, y1 - dy * .15 - ny * .3, m2[0], m2[1], x0, y0))
    v = ""
    if vein:
        v = ' <path d="M%.3f %.3f Q%.3f %.3f %.3f %.3f" fill="none" stroke="var(--cream)" stroke-width=".16" stroke-linecap="round"/>' % (
            x0 + dx * .12, y0 + dy * .12, x0 + dx * .5 + nx * .12, y0 + dy * .5 + ny * .12, x0 + dx * .8, y0 + dy * .8)
    return '<path d="%s"/>%s' % (d, v)


def corner_half():
    """One side of a corner (along the top edge, corner at 0,0): the other side is this mirrored across the diagonal."""
    parts = [
        curl((3.6, 3.0), (9, 1.0), (15, 1.1), (19, 3.0), 2.5, .42, 1.42, .95),          # the main scroll, curling in
        curl((11.6, 1.7), (13.4, 3.3), (14.2, 5.2), (13.4, 7.0), 1.45, .3, -1.25, .55),  # a smaller one turning back
        curl((18.4, 1.7), (21.6, .7), (25.2, .7), (28.0, 2.0), 1.1, .25, 1.3, .38),      # the fine tendril along the edge
    ]
    out = "".join('<path d="%s"/>' % p for p in parts)
    out += leaf((7.4, 2.4), (10.4, 5.6), 1.05)
    out += "".join('<circle cx="%.2f" cy="%.2f" r="%.2f"/>' % c for c in ((30.6, 3.8, .42), (24.4, 6.6, .32)))
    return out


def corner_svg():
    """The whole corner (top-left, corner at 0,0): both halves, the central fleuron on the diagonal, a pearl and a diamond."""
    h = corner_half()
    fleuron = (leaf((5.0, 5.0), (12.2, 12.2), 2.0) + '<circle cx="13.9" cy="13.9" r=".55"/><circle cx="15.5" cy="15.5" r=".32"/>'
               + '<path d="M1.4 3.4 L3.4 1.4 L5.4 3.4 L3.4 5.4 Z"/><path d="M2.6 3.4 L3.4 2.6 L4.2 3.4 L3.4 4.2 Z" fill="var(--cream)"/>')
    return '<g>%s</g><g transform="matrix(0 1 1 0 0 0)">%s</g>%s' % (h, h, fleuron)


def side_svg():
    """The ornament in the middle of a side (centred at 0,0, along the x axis): a diamond with a leaf and a curl each way."""
    one = ('<path d="%s"/>' % curl((2.8, 0), (4.8, -.2), (6.8, -.6), (8.4, -1.4), 1.05, .22, -1.3, .46)
           + leaf((3.6, .35), (6.6, 1.5), .46, False) + '<circle cx="11.6" cy=".4" r=".3"/>')
    return ('<g>%s</g><g transform="scale(-1 1)">%s</g>' % (one, one)
            + '<path d="M-2.4 0 L0 -1.35 L2.4 0 L0 1.35 Z"/><path d="M-1 0 L0 -.56 L1 0 L0 .56 Z" fill="var(--cream)"/>')
