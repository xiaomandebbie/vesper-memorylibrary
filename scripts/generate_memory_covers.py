#!/usr/bin/env python3
"""Generate the twelve static memory-book covers.

The covers are generated at 2x and downsampled, using only drawing primitives
and procedural paper texture.  They intentionally contain no readable text:
the website overlays titles, dates and tags with HTML.

Usage:
    python generate_memory_covers.py
    python generate_memory_covers.py --only first,rain,sea
    python generate_memory_covers.py --sheet

Output: ../prototype/assets/covers/memory-<id>.jpg
"""
from __future__ import annotations

import argparse
import math
import os
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "prototype" / "assets" / "covers"

S = 2                     # Supersampling factor
W, H = 640, 960           # Final 2:3 cover size
CW, CH = W * S, H * S
TAU = math.tau

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

def hx(value: str):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(int(round(a[i] * (1.0 - t) + b[i] * t)) for i in range(3))


def lighten(c, t=0.25):
    return mix(c, (255, 250, 238), t)


def darken(c, t=0.2):
    return mix(c, (24, 20, 15), t)


PALETTES = {
    "first": dict(
        paper=hx("e7dbc4"), ink=hx("2d2c27"), dark=hx("2a2925"),
        accent=hx("a57d44"), accent2=hx("70573b"), gold=hx("b08e58"),
        field=hx("cdbb97"), light=hx("f3e9d3"), seed=101,
    ),
    "rain": dict(
        paper=hx("e4d9c4"), ink=hx("2b373b"), dark=hx("232b2d"),
        accent=hx("6d8588"), accent2=hx("9d784f"), gold=hx("a98c5f"),
        field=hx("c4c0b2"), light=hx("f0e8d6"), seed=202,
    ),
    "sea": dict(
        paper=hx("e8dec7"), ink=hx("303c2e"), dark=hx("283124"),
        accent=hx("536647"), accent2=hx("9f7748"), gold=hx("ac8f58"),
        field=hx("c6bea2"), light=hx("f2ead5"), seed=303,
    ),
    "bookshop": dict(
        paper=hx("e7d9c1"), ink=hx("422d23"), dark=hx("31221c"),
        accent=hx("7e5134"), accent2=hx("9a6f42"), gold=hx("b08f5b"),
        field=hx("cbb796"), light=hx("f4ead7"), seed=404,
    ),
    "sunset": dict(
        paper=hx("eadbc3"), ink=hx("442b20"), dark=hx("34241c"),
        accent=hx("b65b2e"), accent2=hx("cc914a"), gold=hx("b78d4c"),
        field=hx("dcb98e"), light=hx("f7ecd5"), seed=505,
    ),
    "station": dict(
        paper=hx("e2dac6"), ink=hx("263238"), dark=hx("1f282c"),
        accent=hx("946c3f"), accent2=hx("53656c"), gold=hx("a78953"),
        field=hx("c2c1b2"), light=hx("f0ead9"), seed=606,
    ),
    "birthday": dict(
        paper=hx("e9d8c0"), ink=hx("48262c"), dark=hx("331f24"),
        accent=hx("8d4249"), accent2=hx("c1924e"), gold=hx("b89155"),
        field=hx("d2b29a"), light=hx("f6e9d2"), seed=707,
    ),
    "milk": dict(
        paper=hx("ecdfc7"), ink=hx("483b2b"), dark=hx("31291f"),
        accent=hx("ac7840"), accent2=hx("81684b"), gold=hx("b5955a"),
        field=hx("d8c6a6"), light=hx("f9efdb"), seed=808,
    ),
    "song": dict(
        paper=hx("e1d9c6"), ink=hx("2b2c3b"), dark=hx("21212e"),
        accent=hx("836b4b"), accent2=hx("434c69"), gold=hx("aa8c58"),
        field=hx("bdb9aa"), light=hx("efe8d6"), seed=909,
    ),
    "note": dict(
        paper=hx("e7ddc5"), ink=hx("39402f"), dark=hx("293022"),
        accent=hx("687a55"), accent2=hx("a37847"), gold=hx("ad9159"),
        field=hx("cac8ae"), light=hx("f4ecd8"), seed=1010,
    ),
    "newyear": dict(
        paper=hx("ead9c0"), ink=hx("45232b"), dark=hx("321a23"),
        accent=hx("8a3540"), accent2=hx("c4944e"), gold=hx("bb9356"),
        field=hx("d6b297"), light=hx("f7ebd2"), seed=1111,
    ),
    "snow": dict(
        paper=hx("e6e1d3"), ink=hx("33434b"), dark=hx("28353c"),
        accent=hx("6c8898"), accent2=hx("a08c6c"), gold=hx("a5926d"),
        field=hx("c8ccc4"), light=hx("f4f0e3"), seed=1212,
    ),
}

# ---------------------------------------------------------------------------
# Generic geometry helpers (all coordinates are in 640x960 design units)
# ---------------------------------------------------------------------------

def sc(v):
    return v * S


def P(x, y):
    return (x * S, y * S)


def B(x0, y0, x1, y1):
    return [x0 * S, y0 * S, x1 * S, y1 * S]


def lw(v):
    return max(1, int(round(v * S)))


def catmull(points, samples=14, closed=False):
    """Catmull-Rom spline through points. Returns design-unit tuples."""
    if len(points) < 2:
        return list(points)
    n = len(points)
    out = []
    if closed:
        for i in range(n):
            p0 = points[(i - 1) % n]
            p1 = points[i]
            p2 = points[(i + 1) % n]
            p3 = points[(i + 2) % n]
            for j in range(samples):
                t = j / samples
                t2, t3 = t * t, t * t * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                           (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                           (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                           (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                           (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                out.append((x, y))
        return out
    pts = [points[0]] + list(points) + [points[-1]]
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        for j in range(samples):
            t = j / samples
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(points[-1])
    return out


def stroke(img, pts, color, width=1.4, closed=False, smooth=False,
           cap=True, joint=True):
    if smooth:
        pts = catmull(pts, 12, closed=False)
    if closed:
        pts = list(pts) + [pts[0]]
    if len(pts) < 2:
        return
    hp = [(x * S, y * S) for x, y in pts]
    w = lw(width)
    d = ImageDraw.Draw(img)
    d.line(hp, fill=color, width=w, joint="curve" if joint else None)
    if cap and w >= 3 and not closed:
        r = w / 2.0
        for x, y in (hp[0], hp[-1]):
            d.ellipse([x - r, y - r, x + r, y + r], fill=color)


def fill_poly(img, pts, color):
    d = ImageDraw.Draw(img)
    d.polygon([(x * S, y * S) for x, y in pts], fill=color)


def shape(img, pts, fill=None, outline=None, width=1.5, smooth=True):
    if smooth:
        pts = catmull(pts, 12, closed=True)
    if fill is not None:
        fill_poly(img, pts, fill)
    if outline is not None:
        stroke(img, pts, outline, width=width, closed=True, cap=False)


def hline(img, x0, x1, y, color, width=1.3, cap=True):
    stroke(img, [(x0, y), (x1, y)], color, width=width, cap=cap)


def vline(img, x, y0, y1, color, width=1.3):
    stroke(img, [(x, y0), (x, y1)], color, width=width)


def rotate_pts(pts, cx, cy, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa,
             cy + (x - cx) * sa + (y - cy) * ca) for x, y in pts]


def circle_pts(cx, cy, r, n=48, ry=None):
    ry = r if ry is None else ry
    return [(cx + r * math.cos(TAU * i / n), cy + ry * math.sin(TAU * i / n))
            for i in range(n)]


def ellipse(img, cx, cy, rx, ry, fill=None, outline=None, width=1.4):
    d = ImageDraw.Draw(img)
    box = [sc(cx - rx), sc(cy - ry), sc(cx + rx), sc(cy + ry)]
    if fill is not None:
        d.ellipse(box, fill=fill)
    if outline is not None:
        d.ellipse(box, outline=outline, width=lw(width))


def arc(img, cx, cy, r, a0, a1, color, width=1.4, steps=48):
    pts = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
            cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
           for i in range(steps + 1)]
    stroke(img, pts, color, width=width, cap=False, joint=False)


def dotted_arc(img, cx, cy, r, a0, a1, color, dot=1.0, step=4.0):
    n = max(1, int(abs(a1 - a0) / step))
    d = ImageDraw.Draw(img)
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        d.ellipse(B(x - dot, y - dot, x + dot, y + dot), fill=color)


def dotted_line(img, p0, p1, color, dot=0.9, gap=5.0):
    x0, y0 = p0
    x1, y1 = p1
    length = math.hypot(x1 - x0, y1 - y0)
    n = max(1, int(length / gap))
    d = ImageDraw.Draw(img)
    for i in range(n + 1):
        t = i / n
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        d.ellipse(B(x - dot, y - dot, x + dot, y + dot), fill=color)


def star_poly(cx, cy, r, points=5, inner=None, rot=-90):
    if inner is None:
        inner = r * (0.45 if points == 5 else 0.42)
    pts = []
    for i in range(points * 2):
        a = math.radians(rot + i * 180.0 / points)
        rr = r if i % 2 == 0 else inner
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return pts


def star(img, cx, cy, r, color, points=5, inner=None, rot=-90, outline=None):
    d = ImageDraw.Draw(img)
    pts = star_poly(cx, cy, r, points, inner, rot)
    d.polygon([(x * S, y * S) for x, y in pts], fill=color)
    if outline is not None:
        stroke(img, pts, outline, width=0.8, closed=True, cap=False)


def sparkle(img, cx, cy, r, color, outline=None):
    pts = []
    for i in range(8):
        a = math.radians(-90 + i * 45)
        rr = r if i % 2 == 0 else r * 0.24
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    star(img, cx, cy, r, color, points=4, inner=r * 0.24, rot=-90, outline=outline)


def ticks(img, cx, cy, r_inner, r_outer, count, color, width=1.0, start=0.0,
          a0=0.0, a1=360.0):
    d = ImageDraw.Draw(img)
    for i in range(count):
        a = math.radians(start + (a1 - a0) * i / count)
        x0, y0 = cx + r_inner * math.cos(a), cy + r_inner * math.sin(a)
        x1, y1 = cx + r_outer * math.cos(a), cy + r_outer * math.sin(a)
        d.line([P(x0, y0), P(x1, y1)], fill=color, width=lw(width))


def hatch(img, pts, color, spacing=5.0, angle=45.0, width=0.55):
    """Fill a polygon with a clipped, evenly spaced hatch pattern."""
    hp = [(x * S, y * S) for x, y in pts]
    xs = [p[0] for p in hp]
    ys = [p[1] for p in hp]
    x0 = int(max(0, math.floor(min(xs))))
    y0 = int(max(0, math.floor(min(ys))))
    x1 = int(min(CW, math.ceil(max(xs))))
    y1 = int(min(CH, math.ceil(max(ys))))
    if x1 <= x0 or y1 <= y0:
        return

    bw, bh = x1 - x0, y1 - y0
    mask = Image.new("L", (bw, bh), 0)
    md = ImageDraw.Draw(mask)
    md.polygon([(x - x0, y - y0) for x, y in hp], fill=255)

    pattern = Image.new("L", (bw, bh), 0)
    pd = ImageDraw.Draw(pattern)
    cx, cy = bw / 2.0, bh / 2.0
    diag = math.hypot(bw, bh) + 4
    th = math.radians(angle)
    dx, dy = math.cos(th), math.sin(th)
    nx, ny = -dy, dx
    gap_px = max(2.0, spacing * S)
    n = int(diag / gap_px) + 2
    w_px = max(1, int(round(width * S)))
    for i in range(-n, n + 1):
        off = i * gap_px
        ax, ay = cx + nx * off - dx * diag, cy + ny * off - dy * diag
        bx, by = cx + nx * off + dx * diag, cy + ny * off + dy * diag
        pd.line([(ax, ay), (bx, by)], fill=255, width=w_px)

    mask = ImageChops.multiply(mask, pattern)
    img.paste(color, (x0, y0, x1, y1), mask)


def hatch_ellipse(img, cx, cy, rx, ry, color, spacing=5.0, angle=45.0, width=0.5):
    hatch(img, circle_pts(cx, cy, rx, 48, ry), color, spacing, angle, width)


def clip_fill(img, pts, color, smooth=True):
    """Fill an arbitrary polygon outside the normal ImageDraw path (same as fill_poly)."""
    if smooth:
        pts = catmull(pts, 14, closed=True)
    fill_poly(img, pts, color)


def draw_textless_lines(img, x0, x1, y0, y1, count, color, width=0.9, slant=0.0):
    """Faux handwritten lines: irregular short strokes, no readable glyphs."""
    rnd = random.Random(int(x0 * 13 + y0 * 7 + count * 3))
    for i in range(count):
        t = (i + 0.5) / count
        y = y0 + (y1 - y0) * t
        xs = x0 + rnd.uniform(0, 8)
        xe = x1 - rnd.uniform(10, 44) * (0.35 + 0.65 * rnd.random())
        pts = []
        segs = 6
        for j in range(segs + 1):
            u = j / segs
            pts.append((xs + (xe - xs) * u + rnd.uniform(-2.0, 2.0),
                        y + rnd.uniform(-1.8, 1.8) + slant * (u - 0.5) * 3))
        stroke(img, pts, color, width=width, smooth=True, cap=False)
        # a disconnected little pen lift / dot at the end
        if rnd.random() < 0.55:
            stroke(img, [(xe + rnd.uniform(3, 6), y + rnd.uniform(-1, 1)),
                         (xe + rnd.uniform(6, 12), y + rnd.uniform(-1.4, 1.4))],
                   color, width=width, cap=False)


# ---------------------------------------------------------------------------
# Paper, leather and frame
# ---------------------------------------------------------------------------

def noise_layer(w, h, cell, blur, rng):
    sw = max(2, int(w / cell) + 2)
    sh = max(2, int(h / cell) + 2)
    arr = rng.random((sh, sw)).astype(np.float32)
    im = Image.fromarray((arr * 255).astype(np.uint8)).resize(
        (w, h), Image.Resampling.BICUBIC
    )
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    return np.asarray(im, dtype=np.float32) / 255.0 - 0.5


def texture(size, base, seed, coarse=0.055, mid=0.032, fine=0.018,
            vignette=0.10):
    w, h = size
    rng = np.random.default_rng(seed)
    n1 = noise_layer(w, h, 190, 35, rng)
    n2 = noise_layer(w, h, 58, 7, rng)
    n3 = noise_layer(w, h, 15, 1.2, rng)
    grain = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)

    base_arr = np.array(base, dtype=np.float32)
    factor = 1.0 + coarse * n1 + mid * n2 + fine * n3 + 0.011 * grain
    # slightly uneven, warmer/yellower low spots
    arr = base_arr[None, None, :] * factor[..., None]
    arr[..., 0] += n1 * 5.0
    arr[..., 2] -= n1 * 4.0

    # Vignette: stronger toward the outer frame, gentle in the field.
    yy, xx = np.mgrid[0:h, 0:w]
    dx = (xx / (w - 1) - 0.5) * 2.0
    dy = (yy / (h - 1) - 0.5) * 2.0
    v = np.clip((np.abs(dx) ** 2.5 + np.abs(dy) ** 2.5) * 0.5, 0.0, 1.0)
    arr *= (1.0 - vignette * v)[..., None]

    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def make_canvas(pal, seed):
    paper = texture((CW, CH), pal["paper"], seed, coarse=0.060, mid=0.040,
                    fine=0.020, vignette=0.115)
    leather = texture((CW, CH), pal["dark"], seed + 71, coarse=0.17, mid=0.09,
                      fine=0.035, vignette=0.22)

    mask = Image.new("L", (CW, CH), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle(B(30, 30, 610, 930), radius=18 * S, fill=255)

    canvas = leather.copy()
    canvas.paste(paper, (0, 0), mask)

    # A soft inner shadow where the paper meets the cloth binding.
    glow = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i in range(7):
        alpha = int(70 * (1.0 - i / 7.0) ** 2)
        gd.rounded_rectangle(B(31 + i, 31 + i, 609 - i, 929 - i),
                             radius=max(2, 17 - i),
                             outline=(*pal["dark"], alpha), width=lw(0.9))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")
    return canvas


def corner_disk(img, cx, cy, R, qs, pal):
    dark = pal["dark"]
    gold = pal["gold"]
    d = ImageDraw.Draw(img)
    d.ellipse(B(cx - R, cy - R, cx + R, cy + R), fill=dark)

    # engraved diagonal shading on the binding corner
    hatch(img, circle_pts(cx, cy, R - 6, 96), mix(dark, gold, 0.26),
          spacing=4.3, angle=45 if qs in (0, 180) else 135, width=0.38)

    for rr, wd in ((R - 8, 1.3), (R - 20, 0.8), (R - 43, 0.65)):
        d.arc(B(cx - rr, cy - rr, cx + rr, cy + rr), start=qs, end=qs + 90,
              fill=gold, width=lw(wd))

    for k in range(1, 8):
        a = math.radians(qs + k * 90.0 / 8.0)
        x0, y0 = cx + (R * 0.23) * math.cos(a), cy + (R * 0.23) * math.sin(a)
        x1, y1 = cx + (R - 25) * math.cos(a), cy + (R - 25) * math.sin(a)
        d.line([P(x0, y0), P(x1, y1)], fill=mix(dark, gold, 0.56), width=lw(0.55))

    a = math.radians(qs + 45)
    rx, ry = cx + (R * 0.62) * math.cos(a), cy + (R * 0.62) * math.sin(a)
    d.ellipse(B(rx - 7.5, ry - 7.5, rx + 7.5, ry + 7.5), fill=pal["accent"])
    d.ellipse(B(rx - 5, ry - 5, rx + 5, ry + 5), outline=gold, width=lw(0.7))
    d.ellipse(B(rx - 1.7, ry - 1.7, rx + 1.7, ry + 1.7), fill=gold)


def draw_frame(img, pal, seed):
    d = ImageDraw.Draw(img)
    dark, gold = pal["dark"], pal["gold"]

    # Fine rules in the cloth binding.
    d.rounded_rectangle(B(9, 9, 631, 951), radius=5, outline=mix(dark, gold, 0.55),
                        width=lw(1.0))
    d.rounded_rectangle(B(17, 17, 623, 943), radius=4, outline=gold, width=lw(1.25))
    d.rounded_rectangle(B(25, 25, 615, 935), radius=3, outline=mix(dark, gold, 0.5),
                        width=lw(0.7))

    # The parchment edge, doubled with a hairline inside.
    d.rounded_rectangle(B(30, 30, 610, 930), radius=18, outline=dark, width=lw(2.0))
    d.rounded_rectangle(B(36, 36, 604, 924), radius=14, outline=gold, width=lw(0.55))

    R = 88
    for (cx, cy, qs) in ((30, 30, 0), (610, 30, 90), (610, 930, 180), (30, 930, 270)):
        corner_disk(img, cx, cy, R, qs, pal)

    # Side clasps at mid height, echoing a field notebook binding.
    for side, cx in (("l", 30), ("r", 610)):
        cy = 480
        d.ellipse(B(cx - 31, cy - 31, cx + 31, cy + 31), fill=dark)
        hatch(img, circle_pts(cx, cy, 26, 40), mix(dark, gold, 0.26),
              spacing=3.8, angle=45, width=0.35)
        d.arc(B(cx - 27, cy - 27, cx + 27, cy + 27), start=0 if side == "l" else 180,
              end=180 if side == "l" else 360, fill=gold, width=lw(0.9))
        d.arc(B(cx - 18, cy - 18, cx + 18, cy + 18), start=0 if side == "l" else 180,
              end=180 if side == "l" else 360, fill=mix(gold, dark, 0.35), width=lw(0.6))
        diamond = [(cx, cy - 8), (cx + 8, cy), (cx, cy + 8), (cx - 8, cy)]
        d.polygon([P(*p) for p in diamond], fill=pal["accent"])
        d.ellipse(B(cx - 2.2, cy - 2.2, cx + 2.2, cy + 2.2), fill=gold)

    # Tiny center points at the top and bottom of the binding.
    for cy in (19, 941):
        diamond = [(320, cy - 4), (327, cy), (320, cy + 4), (313, cy)]
        d.polygon([P(*p) for p in diamond], fill=gold)

    # Very quiet tick marks along the top/bottom paper margins.
    for x in range(90, 560, 24):
        d.line([P(x, 43), P(x, 46)], fill=mix(pal["paper"], pal["ink"], 0.35),
               width=lw(0.45))
        d.line([P(x, 914), P(x, 917)], fill=mix(pal["paper"], pal["ink"], 0.35),
               width=lw(0.45))


def dotted_guide(img, pal, y0=262, y1=846, x=320):
    col = mix(pal["paper"], pal["ink"], 0.30)
    dotted_line(img, (x, y0), (x, y1), col, dot=0.7, gap=9.0)


def corner_marks(img, pal, x0=78, x1=562, y0=258, y1=848):
    col = mix(pal["paper"], pal["ink"], 0.38)
    for x, y, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1),
                          (x0, y1, 1, -1), (x1, y1, -1, -1)):
        stroke(img, [(x, y), (x + 12 * dx, y)], col, width=0.55, cap=False)
        stroke(img, [(x, y), (x, y + 12 * dy)], col, width=0.55, cap=False)
        stroke(img, [(x + 3.5 * dx, y + 8 * dy), (x + 8 * dx, y + 3.5 * dy)],
               col, width=0.45, cap=False)


# ---------------------------------------------------------------------------
# Reusable illustrated pieces
# ---------------------------------------------------------------------------

def feather(img, base, ctrl, tip, width, fillc, ink, hatchc, shaftc):
    """A tapered, curved feather with a shaft, barbs and hatching."""
    p0, p1, p2 = base, ctrl, tip
    left, right, center = [], [], []
    steps = 26
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t ** 2 * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t ** 2 * p2[1]
        dx = 2 * (1 - t) * (p1[0] - p0[0]) + 2 * t * (p2[0] - p1[0])
        dy = 2 * (1 - t) * (p1[1] - p0[1]) + 2 * t * (p2[1] - p1[1])
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        half = width * (1.0 - t) ** 0.62 * (0.25 + 0.75 * min(1.0, t * 4.0))
        center.append((x, y))
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    poly = left + list(reversed(right))
    fill_poly(img, poly, fillc)
    hatch(img, poly, hatchc, spacing=3.8, angle=28, width=0.38)
    stroke(img, poly, ink, width=1.25, closed=True, cap=False)
    stroke(img, center, shaftc, width=1.0, cap=False)
    # a handful of barbs slanting toward the tip
    for t in (0.20, 0.30, 0.40, 0.52, 0.64, 0.76, 0.86):
        i = int(t * steps)
        x, y = center[i]
        dx = center[min(steps, i + 2)][0] - center[max(0, i - 2)][0]
        dy = center[min(steps, i + 2)][1] - center[max(0, i - 2)][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        half = width * (1.0 - t) ** 0.62 * (0.25 + 0.75 * min(1.0, t * 4.0))
        s = half * 0.88
        stroke(img, [(x, y), (x + nx * s + dx / ln * 4, y + ny * s + dy / ln * 4)],
               mix(hatchc, ink, 0.3), width=0.55, cap=False)
        stroke(img, [(x, y), (x - nx * s + dx / ln * 4, y - ny * s + dy / ln * 4)],
               mix(hatchc, ink, 0.3), width=0.55, cap=False)


def leaf(img, base, tip, width, fillc, ink, vein=None, hatchc=None, curve=0.0):
    """Small pointed leaf."""
    bx, by = base
    tx, ty = tip
    dx, dy = tx - bx, ty - by
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln, dx / ln
    mx, my = (bx + tx) / 2 + nx * ln * curve, (by + ty) / 2 + ny * ln * curve
    left, right = [], []
    steps = 18
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * bx + 2 * (1 - t) * t * mx + t ** 2 * tx
        y = (1 - t) ** 2 * by + 2 * (1 - t) * t * my + t ** 2 * ty
        dxx = 2 * (1 - t) * (mx - bx) + 2 * t * (tx - mx)
        dyy = 2 * (1 - t) * (my - by) + 2 * t * (ty - my)
        l2 = math.hypot(dxx, dyy) or 1.0
        nxx, nyy = -dyy / l2, dxx / l2
        half = width * math.sin(math.pi * t) ** 0.75
        left.append((x + nxx * half, y + nyy * half))
        right.append((x - nxx * half, y - nyy * half))
    poly = left + list(reversed(right))
    fill_poly(img, poly, fillc)
    if hatchc is not None:
        hatch(img, poly, hatchc, spacing=4.0, angle=45, width=0.35)
    stroke(img, poly, ink, width=0.9, closed=True, cap=False)
    stroke(img, [(bx, by), (mx, my), (tx, ty)], ink, width=0.55,
           smooth=True, cap=False)


def sprig(img, base, direction_deg, length, pal, leaves=6, leaf_size=22,
          stem_color=None, leaf_fill=None, flip=1.0):
    ink = pal["ink"]
    stem_color = stem_color or mix(pal["ink"], pal["accent"], 0.35)
    leaf_fill = leaf_fill or pal["field"]
    ang = math.radians(direction_deg)
    tip = (base[0] + math.cos(ang) * length, base[1] + math.sin(ang) * length)
    bend = 14 * flip
    mid = ((base[0] + tip[0]) / 2 + bend, (base[1] + tip[1]) / 2 - abs(bend) * 0.4)
    stroke(img, [base, mid, tip], stem_color, width=1.1, smooth=True)
    for i in range(leaves):
        t = (i + 1) / (leaves + 1)
        x = (1 - t) ** 2 * base[0] + 2 * (1 - t) * t * mid[0] + t ** 2 * tip[0]
        y = (1 - t) ** 2 * base[1] + 2 * (1 - t) * t * mid[1] + t ** 2 * tip[1]
        side = 1 if i % 2 == 0 else -1
        aa = ang + side * 1.1
        lx = x + math.cos(aa) * leaf_size * (0.65 + 0.35 * (1 - t))
        ly = y + math.sin(aa) * leaf_size * (0.65 + 0.35 * (1 - t))
        leaf(img, (x, y), (lx, ly), 5.0 + 2.5 * (1 - t), leaf_fill, ink,
             hatchc=mix(pal["field"], pal["ink"], 0.25), curve=0.07 * side)
    # terminal leaf
    leaf(img, tip, (tip[0] + math.cos(ang) * leaf_size * 0.8,
                    tip[1] + math.sin(ang) * leaf_size * 0.8),
         5.5, leaf_fill, ink, hatchc=mix(pal["field"], pal["ink"], 0.25))


def flourish(img, cx, y, half_width, pal, curl=26, color=None):
    color = color or mix(pal["ink"], pal["accent"], 0.35)
    left = [(cx - half_width, y), (cx - half_width * 0.62, y - curl * 0.45),
            (cx - half_width * 0.28, y + curl * 0.3), (cx, y)]
    right = [(cx, y), (cx + half_width * 0.28, y + curl * 0.3),
             (cx + half_width * 0.62, y - curl * 0.45), (cx + half_width, y)]
    stroke(img, left, color, width=0.95, smooth=True)
    stroke(img, right, color, width=0.95, smooth=True)
    for side in (-1, 1):
        ex = cx + side * half_width
        # little spiral curl at each end
        pts = [(ex, y), (ex + side * 12, y - 4), (ex + side * 20, y - 14),
               (ex + side * 14, y - 22), (ex + side * 5, y - 18),
               (ex + side * 7, y - 11)]
        stroke(img, pts, color, width=0.8, smooth=True)
    sparkle(img, cx, y, 5.2, pal["gold"])


def note_shape(img, x, y, scale, color, stem_color=None, flag=True, tilt=-12):
    """A simple drawn musical note (not text)."""
    stem_color = stem_color or color
    head = [(x + 6 * math.cos(TAU * i / 20) * scale,
             y + 4 * math.sin(TAU * i / 20) * scale) for i in range(20)]
    head = rotate_pts(head, x, y, tilt)
    fill_poly(img, head, color)
    # stem
    top = (x + 6.0 * scale, y - 31 * scale)
    stem = rotate_pts([(x + 4.6 * scale, y), top], x, y, tilt)
    stroke(img, stem, stem_color, width=1.6 * scale + 0.2, cap=True)
    if flag:
        fx, fy = stem[1]
        pts = [(fx, fy), (fx + 10 * scale, fy + 4 * scale),
               (fx + 12 * scale, fy + 13 * scale), (fx + 7 * scale, fy + 19 * scale)]
        stroke(img, pts, stem_color, width=1.2 * scale, smooth=True)


def double_note(img, x, y, scale, color, tilt=-8):
    note_shape(img, x, y, scale, color, tilt=tilt)
    note_shape(img, x + 18 * scale, y - 5 * scale, scale, color, tilt=tilt)
    p1 = rotate_pts([(x + 4.6 * scale, y - 29 * scale)], x, y, tilt)[0]
    p2 = rotate_pts([(x + 22.6 * scale, y - 34 * scale)], x + 18 * scale, y - 5 * scale, tilt)[0]
    stroke(img, [p1, p2], color, width=2.0 * scale, cap=True)
    # beam
    stroke(img, [(p1[0], p1[1]), (p2[0], p2[1])], color, width=2.4 * scale, cap=True)
    stroke(img, [(p1[0], p1[1] + 5 * scale), (p2[0], p2[1] + 5 * scale)],
           color, width=1.4 * scale, cap=True)


def tree_fir(img, x, base_y, height, pal, fill=None, snow=True, scale=1.0):
    fill = fill or mix(pal["ink"], pal["accent2"], 0.45)
    ink = pal["ink"]
    tiers = 4
    for i in range(tiers):
        t = i / tiers
        yy = base_y - height * t
        half = height * (0.10 + 0.22 * (1 - t)) * 0.78
        top = (x, yy - height * 0.36)
        left = (x - half, yy)
        right = (x + half, yy)
        poly = [top, (x - half * 0.45, yy - height * 0.16), left,
                (x - half * 0.42, yy + 2), (x + half * 0.42, yy + 2),
                right, (x + half * 0.45, yy - height * 0.16)]
        fill_poly(img, poly, fill)
        hatch(img, poly, mix(fill, ink, 0.45), spacing=4.0, angle=65, width=0.35)
        stroke(img, poly, ink, width=0.8, closed=True, cap=False)
        if snow:
            cap = [(top[0], top[1] - 1), (x - half * 0.28, yy - height * 0.26),
                   (x - half * 0.50, yy - height * 0.11), (x - half * 0.20, yy - height * 0.2),
                   (x + half * 0.20, yy - height * 0.2), (x + half * 0.50, yy - height * 0.11),
                   (x + half * 0.28, yy - height * 0.26)]
            fill_poly(img, cap, pal["light"])
            stroke(img, cap, ink, width=0.45, smooth=True, closed=True, cap=False)
    vline(img, x, base_y + 1, base_y + height * 0.16, ink, width=2.2)


# ---------------------------------------------------------------------------
# Motif 01 — first message: a winged sealed letter
# ---------------------------------------------------------------------------

def motif_first(img, pal, rng):
    ink, gold, accent = pal["ink"], pal["gold"], pal["accent"]
    soft = mix(pal["paper"], ink, 0.55)
    faint = mix(pal["paper"], ink, 0.32)
    field, light = pal["field"], pal["light"]
    cx, cy = 320, 575

    # Halo of fine rings and radiating ticks behind the wings.
    for rr, dotsize in ((252, 0.9), (266, 0.65)):
        dotted_arc(img, cx, cy, rr, 0, 360, faint, dot=dotsize, step=3.6)
    for a in range(0, 360, 4):
        ar = math.radians(a)
        r0, r1 = 237, 247 if a % 12 else 256
        stroke(img, [(cx + math.cos(ar) * r0, cy + math.sin(ar) * r0),
                     (cx + math.cos(ar) * r1, cy + math.sin(ar) * r1)],
               mix(pal["paper"], accent, 0.5), width=0.45, cap=False)
    for a in (245, 295, 65, 115):
        ar = math.radians(a)
        sx, sy = cx + math.cos(ar) * 266, cy + math.sin(ar) * 266
        sparkle(img, sx, sy, 7.0, gold, outline=ink)

    # Left wing: long primaries, then shorter coverts.
    tips = [(213, 397), (177, 408), (142, 435), (113, 470), (97, 512), (96, 555), (108, 600)]
    ctrls = [(231, 463), (211, 466), (190, 478), (172, 503), (162, 528), (162, 558), (176, 591)]
    widths = [16, 17, 18, 19, 20, 21, 22]
    for i, (tip, ctrl, w) in enumerate(zip(tips, ctrls, widths)):
        fillc = light if i % 2 == 0 else field
        feather(img, (250, 600), ctrl, tip, w, fillc, ink,
                mix(field, ink, 0.28), mix(ink, accent, 0.25))
    # coverts, layered closer to the shoulder
    cov_tips = [(231, 497), (208, 501), (186, 516), (169, 539), (159, 567)]
    cov_ctrls = [(242, 546), (229, 548), (214, 554), (200, 567), (193, 580)]
    for i, (tip, ctrl) in enumerate(zip(cov_tips, cov_ctrls)):
        feather(img, (250, 600), ctrl, tip, 14, field if i % 2 else light, ink,
                mix(field, ink, 0.3), mix(ink, accent, 0.25))

    # Mirror everything for the right wing.
    mirror = lambda pts: [(640 - x, y) for x, y in pts]
    for i, (tip, ctrl, w) in enumerate(zip(tips, ctrls, widths)):
        fillc = light if i % 2 == 0 else field
        feather(img, (390, 600), mirror([ctrl])[0], mirror([tip])[0], w, fillc, ink,
                mix(field, ink, 0.28), mix(ink, accent, 0.25))
    for i, (tip, ctrl) in enumerate(zip(cov_tips, cov_ctrls)):
        feather(img, (390, 600), mirror([ctrl])[0], mirror([tip])[0], 14,
                field if i % 2 else light, ink, mix(field, ink, 0.3),
                mix(ink, accent, 0.25))

    # The letter.
    ecx, ecy, ang = 320, 594, -6.0
    hw, hh = 86, 55
    base = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    base = rotate_pts(base, 0, 0, ang)
    base = [(ecx + x, ecy + y) for x, y in base]
    shadow = [(x + 8, y + 12) for x, y in base]
    fill_poly(img, shadow, mix(pal["paper"], pal["dark"], 0.35))
    fill_poly(img, base, light)
    hatch(img, base, mix(field, ink, 0.22), spacing=4.2, angle=34, width=0.33)
    stroke(img, base, ink, width=2.0, closed=True, cap=False)
    # inner hairline
    inset = rotate_pts([(-hw + 6, -hh + 6), (hw - 6, -hh + 6),
                        (hw - 6, hh - 6), (-hw + 6, hh - 6)], 0, 0, ang)
    inset = [(ecx + x, ecy + y) for x, y in inset]
    stroke(img, inset, mix(ink, accent, 0.4), width=0.6, closed=True, cap=False)

    # flap
    flap = [(-hw, -hh), (0, 42), (hw, -hh)]
    flap = [(ecx + x, ecy + y) for x, y in rotate_pts(flap, 0, 0, ang)]
    fill = [(ecx + x, ecy + y) for x, y in rotate_pts([(-hw, -hh), (0, 42), (hw, -hh)], 0, 0, ang)]
    # fill the flap area below its top edge only (triangle as drawn)
    fill_poly(img, flap, mix(field, light, 0.45))
    hatch(img, flap, mix(field, ink, 0.22), spacing=4.5, angle=30, width=0.3)
    stroke(img, [flap[0], flap[1], flap[2]], ink, width=1.2, cap=False, joint=True)

    # lower diagonal crease lines
    for sign in (-1, 1):
        p0 = (ecx + sign * hw, ecy + hh)
        p1 = (ecx + sign * 36, ecy + 6)
        # rotate endpoints properly around the envelope centre
        rp = rotate_pts([(sign * hw, hh), (sign * 34, 8)], 0, 0, ang)
        stroke(img, [(ecx + rp[0][0], ecy + rp[0][1]),
                     (ecx + rp[1][0], ecy + rp[1][1])],
               mix(ink, accent, 0.45), width=0.7, cap=False)

    # wax seal
    sx, sy = 320 + rotate_pts([(0, 42)], 0, 0, ang)[0][0], ecy + rotate_pts([(0, 42)], 0, 0, ang)[0][1]
    seal = []
    for i in range(24):
        rr = 24 if i % 2 == 0 else 20.5
        a = TAU * i / 24
        seal.append((sx + rr * math.cos(a), sy + rr * math.sin(a)))
    fill_poly(img, seal, accent)
    hatch(img, seal, mix(accent, ink, 0.45), spacing=3.0, angle=50, width=0.35)
    stroke(img, seal, ink, width=1.1, closed=True, cap=False)
    ellipse(img, sx, sy, 13, 13, fill=mix(accent, pal["paper"], 0.16), outline=ink, width=0.9)
    star(img, sx, sy, 10.5, pal["paper"], points=8, inner=3.4, rot=-90, outline=ink)

    # Flight trail and tiny loose stars.
    trail = [(122, 392), (156, 348), (210, 329), (268, 340)]
    dotted_line(img, trail[0], trail[1], faint, dot=0.85, gap=5.5)
    dotted_line(img, trail[1], trail[2], faint, dot=0.85, gap=5.5)
    dotted_line(img, trail[2], trail[3], faint, dot=0.85, gap=5.5)
    sparkle(img, 112, 403, 5.5, gold, outline=ink)
    sparkle(img, 284, 333, 4.5, gold, outline=ink)
    sparkle(img, 532, 410, 5.5, gold, outline=ink)
    sparkle(img, 548, 438, 3.0, accent)
    for x, y, r in ((152, 720, 2.4), (486, 722, 2.0), (135, 750, 1.7),
                    (506, 748, 1.8), (320, 806, 2.0)):
        ellipse(img, x, y, r, r, fill=mix(pal["paper"], accent, 0.65))

    flourish(img, 320, 802, 120, pal, curl=22)


# ---------------------------------------------------------------------------
# Motif 02 — rain: an open umbrella below a rain cloud
# ---------------------------------------------------------------------------

def motif_rain(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.52)
    faint = mix(pal["paper"], ink, 0.30)
    field, light = pal["field"], pal["light"]

    # gentle vertical guides / airiness
    for x in (110, 530):
        dotted_line(img, (x, 320), (x, 740), faint, dot=0.7, gap=9.0)
    for a in range(210, 331, 10):
        ar = math.radians(a)
        stroke(img, [(320 + 220 * math.cos(ar), 520 + 220 * math.sin(ar)),
                     (320 + 232 * math.cos(ar), 520 + 232 * math.sin(ar))],
               faint, width=0.45, cap=False)

    # Rain below the cloud, slanting across the page.
    for i in range(86):
        x = rng.uniform(108, 532)
        y = rng.uniform(405, 700)
        ln = rng.uniform(16, 46)
        col = soft if i % 5 else mix(pal["paper"], accent, 0.55)
        w = rng.uniform(0.45, 0.8)
        stroke(img, [(x, y), (x - ln * 0.22, y + ln)], col, width=w, cap=False)
    # heavier drops with little teardrop heads
    for x, y, r in ((160, 478, 3.0), (462, 512, 3.3), (226, 552, 2.6),
                    (392, 586, 2.7), (140, 640, 2.2), (500, 628, 2.4)):
        drop = [(x, y - r * 1.7), (x + r, y + r * 0.4), (x, y + r * 1.5),
                (x - r, y + r * 0.4)]
        fill_poly(img, drop, mix(accent, pal["paper"], 0.15))
        stroke(img, drop, ink, width=0.55, closed=True, cap=False)
        stroke(img, [(x, y + r), (x - r * 1.6, y + r * 3.2)], soft, width=0.55,
               cap=False)

    # Cloud.
    cloud = [(214, 431), (230, 423), (241, 409), (243, 394), (251, 377),
             (263, 366), (264, 347), (279, 336), (293, 328), (302, 311),
             (322, 302), (342, 305), (355, 322), (369, 320), (387, 326),
             (398, 341), (416, 343), (430, 357), (434, 376), (449, 389),
             (454, 406), (445, 422), (428, 431)]
    shape(img, cloud, fill=field, outline=ink, width=2.0, smooth=True)
    cloud_poly = catmull(cloud, 14, closed=True)
    hatch(img, cloud_poly, mix(field, ink, 0.28), spacing=4.0, angle=32, width=0.36)
    # inner billow lines
    stroke(img, [(274, 365), (281, 350), (297, 343), (309, 354)], soft,
           width=1.0, smooth=True, cap=False)
    stroke(img, [(337, 337), (351, 337), (363, 350)], soft,
           width=1.0, smooth=True, cap=False)
    stroke(img, [(392, 359), (407, 361), (414, 374)], soft,
           width=1.0, smooth=True, cap=False)
    # lower flat edge of the cloud
    stroke(img, [(214, 431), (428, 431)], ink, width=1.8, cap=False)
    for x in (246, 278, 311, 344, 377, 408):
        stroke(img, [(x, 421), (x - 5, 433)], mix(field, ink, 0.45), width=0.55, cap=False)

    # Umbrella.  The canopy is built from rib-shaped curved panels.
    apex = (320, 495)
    rim_y = 590
    bounds = [164, 225.6, 287.2, 348.8, 410.4, 472]
    ribs = []
    for bx in bounds:
        ctrl = ((320 + bx) / 2.0, 548)
        pts = []
        for i in range(25):
            t = i / 24
            x = (1 - t) ** 2 * apex[0] + 2 * (1 - t) * t * ctrl[0] + t ** 2 * bx
            y = (1 - t) ** 2 * apex[1] + 2 * (1 - t) * t * ctrl[1] + t ** 2 * rim_y
            pts.append((x, y))
        ribs.append(pts)

    panel_fills = [light, field, light, field, light]
    for i in range(5):
        seam = []
        # bottom scallop from left boundary to right boundary (dips down)
        for j in range(17):
            t = j / 16
            x = bounds[i] + (bounds[i + 1] - bounds[i]) * t
            y = rim_y + 13.0 * math.sin(math.pi * t)
            seam.append((x, y))
        poly = ribs[i] + seam + list(reversed(ribs[i + 1]))
        fill_poly(img, poly, panel_fills[i])
        hatch(img, poly, mix(field, ink, 0.24), spacing=4.2, angle=52, width=0.33)
        stroke(img, seam, ink, width=1.3, cap=False, joint=False)
    for rib in ribs:
        stroke(img, rib, ink, width=1.25, cap=False)
    # outer edges darker
    stroke(img, ribs[0], ink, width=2.0, cap=False)
    stroke(img, ribs[-1], ink, width=2.0, cap=False)
    # curved decorative band across the panels
    band = []
    for j in range(41):
        t = j / 40
        x = 164 + (472 - 164) * t
        y = 560 + 10 * math.sin(math.pi * t)
        # make the middle of the band follow the dome
        band.append((x, y - 22 * (abs(t - 0.5) * 2) ** 2))
    stroke(img, band, mix(gold, ink, 0.25), width=1.0, smooth=True, cap=False)
    for bx in (225.6, 287.2, 348.8, 410.4):
        x = bx
        y = 560 + 10 * math.sin(math.pi * (x - 164) / 308) - 22 * (abs((x - 320) / 154)) ** 2
        ellipse(img, x, y, 4.0, 4.0, fill=accent, outline=ink, width=0.7)
        sparkle(img, x, y, 7.5, gold, outline=ink)

    # ferrule and shaft
    stroke(img, [(320, 494), (320, 468)], ink, width=2.4)
    ellipse(img, 320, 462, 6.0, 6.0, fill=gold, outline=ink, width=0.9)
    ellipse(img, 320, 497, 6.5, 4.5, fill=accent, outline=ink, width=0.8)
    stroke(img, [(320, 500), (320, 748)], ink, width=3.3)
    stroke(img, [(321.2, 508), (321.2, 740)], mix(pal["paper"], gold, 0.55),
           width=0.9, cap=False)
    handle = [(320, 748), (320, 780), (330, 797), (348, 800), (361, 788),
              (363, 771), (354, 763)]
    stroke(img, handle, ink, width=3.4, smooth=True)
    stroke(img, [(321.3, 748), (321.3, 778), (332, 793), (348, 796), (356, 786)],
           mix(pal["paper"], gold, 0.55), width=0.8, smooth=True, cap=False)

    # Puddle with rings.
    ellipse(img, 320, 821, 154, 23, fill=mix(field, light, 0.75), outline=ink, width=1.2)
    for rr, ry in ((112, 16), (76, 10), (40, 5)):
        ellipse(img, 320, 820, rr, ry, outline=mix(soft, ink, 0.25), width=0.75)
    for x, y, r in ((236, 812, 2.0), (292, 830, 1.6), (354, 811, 2.0),
                    (407, 827, 1.6), (452, 811, 1.4)):
        sparkle(img, x, y, r * 2.1, mix(ink, accent, 0.4))

    # splash little "V" marks
    for x, y in ((206, 801), (274, 800), (372, 801), (436, 800)):
        stroke(img, [(x - 8, y - 2), (x, y - 8), (x + 8, y - 2)], soft,
               width=0.65, cap=False)

    flourish(img, 320, 857, 94, pal, curl=16)


# ---------------------------------------------------------------------------
# Motif 03 — sea: scallop shell, engraved waves and wind
# ---------------------------------------------------------------------------

def motif_sea(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.55)
    faint = mix(pal["paper"], ink, 0.30)
    field, light = pal["field"], pal["light"]

    # A dotted sea-chart ring behind the shell.
    dotted_arc(img, 320, 560, 258, 0, 360, faint, dot=0.8, step=4.2)
    dotted_arc(img, 320, 560, 272, 180, 360, faint, dot=0.6, step=6.0)
    ticks(img, 320, 560, 252, 261, 48, mix(pal["paper"], ink, 0.42), width=0.4)
    for a in (208, 236, 304, 332):
        ar = math.radians(a)
        star(img, 320 + 272 * math.cos(ar), 560 + 272 * math.sin(ar), 5.0,
             gold, points=4, inner=1.6, outline=ink)

    # Scallop shell.
    hinge = (320, 742)
    R = 251
    a0, a1 = 201.0, 339.0
    lobes = 9

    def shell_r(a):
        u = (a - a0) / (a1 - a0)
        return R * (1.0 + 0.027 * math.cos(TAU * lobes * u))

    # full shell silhouette
    outer = []
    steps = 240
    for i in range(steps + 1):
        a = a0 + (a1 - a0) * i / steps
        r = shell_r(a)
        outer.append((hinge[0] + r * math.cos(math.radians(a)),
                      hinge[1] + r * math.sin(math.radians(a))))
    poly = outer + [(hinge[0], hinge[1] + 8)]
    fill_poly(img, poly, field)
    hatch(img, poly, mix(field, ink, 0.24), spacing=4.3, angle=64, width=0.32)

    # alternating tinted ribs
    rib_angles = [a0 + (a1 - a0) * i / lobes for i in range(lobes + 1)]
    for i in range(lobes):
        if i % 2 == 1:
            aa0, aa1 = rib_angles[i], rib_angles[i + 1]
            seg = [(hinge[0] + 34 * math.cos(math.radians(aa0)),
                    hinge[1] + 34 * math.sin(math.radians(aa0)))]
            for j in range(13):
                a = aa0 + (aa1 - aa0) * j / 12
                r = shell_r(a) - 2
                seg.append((hinge[0] + r * math.cos(math.radians(a)),
                            hinge[1] + r * math.sin(math.radians(a))))
            seg.append((hinge[0] + 34 * math.cos(math.radians(aa1)),
                        hinge[1] + 34 * math.sin(math.radians(aa1))))
            fill_poly(img, seg, mix(accent, pal["paper"], 0.60))
            hatch(img, seg, mix(accent, ink, 0.35), spacing=4.8, angle=70, width=0.28)

    # outer edge and ribs
    stroke(img, outer, ink, width=1.7, cap=False)
    for i, a in enumerate(rib_angles):
        r = shell_r(a)
        a_rad = math.radians(a)
        p0 = (hinge[0] + 34 * math.cos(a_rad), hinge[1] + 34 * math.sin(a_rad))
        pm = (hinge[0] + r * 0.55 * math.cos(a_rad) + 2.5 * math.sin(a_rad),
              hinge[1] + r * 0.55 * math.sin(a_rad) - 2.5 * math.cos(a_rad))
        p1 = (hinge[0] + (r - 4) * math.cos(a_rad), hinge[1] + (r - 4) * math.sin(a_rad))
        stroke(img, [p0, pm, p1], ink if i % 2 == 0 else mix(ink, accent, 0.25),
               width=1.15 if i in (0, lobes) else 0.9, smooth=True, cap=False)
        # little terminal ribs at the scallop edge
        for s in (-1, 1):
            b = a + s * 2.4
            br = math.radians(b)
            p2 = (hinge[0] + (r - 12) * math.cos(br), hinge[1] + (r - 12) * math.sin(br))
            p3 = (hinge[0] + (r - 2) * math.cos(br), hinge[1] + (r - 2) * math.sin(br))
            stroke(img, [p2, p3], mix(ink, field, 0.2), width=0.45, cap=False)

    # growth rings
    for rr, width in ((70, 0.8), (112, 0.75), (154, 0.7), (196, 0.65), (228, 0.55)):
        arc(img, hinge[0], hinge[1], rr, a0 + 2, a1 - 2, mix(ink, field, 0.35),
            width=width, steps=70)
    # hinge
    ellipse(img, hinge[0] - 34, hinge[1] - 2, 27, 15, fill=accent2, outline=ink, width=1.2)
    ellipse(img, hinge[0] + 34, hinge[1] - 2, 27, 15, fill=accent2, outline=ink, width=1.2)
    hatch_ellipse(img, hinge[0] - 34, hinge[1] - 2, 24, 12,
                  mix(accent2, ink, 0.35), spacing=3.6, angle=35, width=0.3)
    hatch_ellipse(img, hinge[0] + 34, hinge[1] - 2, 24, 12,
                  mix(accent2, ink, 0.35), spacing=3.6, angle=145, width=0.3)
    ellipse(img, hinge[0], hinge[1] + 1, 34, 20, fill=accent, outline=ink, width=1.3)
    ellipse(img, hinge[0], hinge[1] + 1, 20, 11, fill=mix(accent, pal["paper"], 0.25),
            outline=ink, width=0.7)
    star(img, hinge[0], hinge[1] + 1, 9, gold, points=6, inner=3.2, outline=ink)

    # Wind curls, upper left and upper right.
    wind = [
        [(146, 472), (112, 448), (103, 419), (117, 396), (139, 396), (146, 410), (133, 418)],
        [(496, 446), (527, 424), (538, 397), (524, 377), (504, 379), (498, 393), (509, 400)],
        [(178, 392), (154, 373), (152, 352), (166, 340), (181, 345), (180, 357)],
        [(470, 359), (491, 342), (493, 323), (482, 312), (467, 317), (468, 327)],
    ]
    for i, w in enumerate(wind):
        stroke(img, w, mix(accent, ink, 0.36), width=0.95 if i < 2 else 0.7,
               smooth=True, cap=True)

    # Layered stylised waves at the base.
    wave_specs = [(774, 20, 0.0, 0.0, 0.0), (800, 17, 0.9, 0.4, 0.12),
                  (825, 13, 1.7, 0.3, 0.22), (846, 8, 2.4, 0.2, 0.2)]
    for y0, amp, phase, xoff, fill_t in wave_specs:
        pts_top = []
        for j in range(121):
            x = 92 + (536 - 92) * j / 120
            y = y0 + amp * math.sin(j / 120 * TAU * 2.0 + phase) + \
                amp * 0.32 * math.sin(j / 120 * TAU * 5.0 + phase * 0.7)
            pts_top.append((x, y))
        pts_bottom = [(x, y + 20) for x, y in reversed(pts_top)]
        fillc = mix(accent, pal["paper"], 0.72 - fill_t)
        fill_poly(img, pts_top + pts_bottom, fillc)
        hatch(img, pts_top + pts_bottom, mix(accent, ink, 0.30), spacing=4.4,
              angle=18, width=0.28)
        stroke(img, pts_top, ink if y0 > 780 else mix(accent, ink, 0.4),
               width=1.1, cap=False)
    # curling crests
    for cx, cy, s, flip in ((212, 786, 1.0, 1), (382, 794, 0.85, -1),
                            (470, 812, 0.7, -1), (156, 815, 0.65, 1)):
        pts = [(cx - 30 * s * flip, cy + 6), (cx - 13 * s * flip, cy - 2),
               (cx + 3 * s * flip, cy - 15 * s), (cx + 20 * s * flip, cy - 12 * s),
               (cx + 24 * s * flip, cy - 1 * s), (cx + 14 * s * flip, cy + 5 * s),
               (cx + 6 * s * flip, cy - 1 * s)]
        stroke(img, pts, ink, width=1.5, smooth=True)
        ellipse(img, cx + 7 * s * flip, cy - 4 * s, 2.0, 1.6, fill=light)

    # Spray dots
    for x, y, r in ((122, 752, 1.7), (150, 766, 1.2), (488, 760, 1.8),
                    (516, 775, 1.0), (282, 758, 1.2), (354, 762, 1.5),
                    (430, 778, 1.1)):
        ellipse(img, x, y, r, r, fill=mix(accent, ink, 0.2))

    # A tiny distant sail to the left of the shell.
    sail = [(118, 668), (154, 622), (150, 692), (116, 692)]
    fill_poly(img, sail, light)
    stroke(img, sail, ink, width=1.0, closed=True, cap=False)
    stroke(img, [(152, 628), (152, 700)], ink, width=1.0)
    hull = [(102, 692), (170, 692), (158, 705), (112, 705)]
    fill_poly(img, hull, accent2)
    stroke(img, hull, ink, width=0.9, closed=True, cap=False)

    flourish(img, 320, 878, 110, pal, curl=18)


# ---------------------------------------------------------------------------
# Final texture pass
# ---------------------------------------------------------------------------

def finalize(img, seed):
    out = img.resize((W, H), Image.Resampling.LANCZOS)
    out = out.filter(ImageFilter.UnsharpMask(radius=0.55, percent=42, threshold=2))
    arr = np.asarray(out, dtype=np.float32)
    rng = np.random.default_rng(seed + 911)
    grain = rng.normal(0.0, 1.45, (H, W, 1)).astype(np.float32)
    arr = arr + grain
    # A little overall warmth, like a scanned plate.
    arr[..., 0] += 1.2
    arr[..., 2] -= 1.0
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


# ---------------------------------------------------------------------------
# Motif 04 — bookshop: an arched bookcase, rain outside, an open book
# ---------------------------------------------------------------------------

def arch_polygon(cx, cy, hw, bottom, steps=70):
    pts = [(cx + hw * math.cos(math.radians(180 + 180 * i / steps)),
            cy + hw * math.sin(math.radians(180 + 180 * i / steps)))
           for i in range(steps + 1)]
    pts += [(cx + hw, bottom), (cx - hw, bottom)]
    return pts


def book_row(img, pal, rng, x0, x1, shelf_y, max_h, min_h):
    """A row of varied book spines standing on a shelf."""
    x = x0
    while x < x1 - 7:
        w = rng.choice([8, 9, 10, 11, 12, 13, 15, 18])
        if rng.random() < 0.10:
            x += rng.choice([6, 9, 12])
            continue
        h = rng.uniform(min_h, max_h)
        w = min(w, max(7, x1 - x))
        if w < 7:
            break
        top = shelf_y - h
        lean = rng.uniform(-2.0, 2.0) if rng.random() < 0.20 else 0.0
        pts = [(x, shelf_y), (x + w, shelf_y),
               (x + w + lean, top), (x + lean, top)]
        choices = [
            (pal["field"], mix(pal["field"], pal["ink"], 0.28)),
            (mix(pal["accent"], pal["paper"], 0.12), mix(pal["accent"], pal["ink"], 0.4)),
            (pal["light"], mix(pal["field"], pal["ink"], 0.25)),
            (mix(pal["accent2"], pal["paper"], 0.22), mix(pal["accent2"], pal["ink"], 0.35)),
            (mix(pal["gold"], pal["paper"], 0.12), mix(pal["gold"], pal["ink"], 0.35)),
        ]
        fillc, hatchc = choices[rng.randrange(len(choices))]
        fill_poly(img, pts, fillc)
        hatch(img, pts, hatchc, spacing=4.4, angle=90, width=0.28)
        stroke(img, pts, pal["ink"], width=1.0, closed=True, cap=False)
        if w >= 9:
            for yy in (top + 7, shelf_y - 7):
                stroke(img, [(x + 1.5, yy), (x + w - 1.5 + lean * 0.7, yy)],
                       mix(pal["ink"], fillc, 0.35), width=0.55, cap=False)
        if h > 44 and rng.random() < 0.65:
            my = (top + shelf_y) / 2
            dpts = [(x + w / 2, my - 4), (x + w / 2 + 3, my),
                    (x + w / 2, my + 4), (x + w / 2 - 3, my)]
            fill_poly(img, dpts, mix(pal["ink"], fillc, 0.25))
        x += w + rng.choice([0, 0, 0, 1, 2])


def motif_bookshop(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.52)
    faint = mix(pal["paper"], ink, 0.30)
    field, light = pal["field"], pal["light"]
    wood = mix(accent2, ink, 0.25)
    inner = mix(pal["dark"], pal["ink"], 0.22)

    # faint rain and dotted verticals outside the shop front
    for i in range(74):
        x = rng.uniform(94, 546)
        y = rng.uniform(362, 742)
        if 170 < x < 470:
            continue
        ln = rng.uniform(14, 38)
        stroke(img, [(x, y), (x - ln * 0.2, y + ln)],
               faint if i % 3 else mix(pal["paper"], accent, 0.55),
               width=rng.uniform(0.42, 0.7), cap=False)
    for x in (105, 535):
        dotted_line(img, (x, 362), (x, 720), faint, dot=0.65, gap=9.0)

    # the arched shop front
    cx, cy, hw_out, hw_in = 320, 505, 140, 116
    bottom, floor = 750, 736
    outer = arch_polygon(cx, cy, hw_out, bottom)
    inner_poly = arch_polygon(cx, cy, hw_in, floor)
    fill_poly(img, outer, wood)
    hatch(img, outer, mix(wood, ink, 0.35), spacing=4.8, angle=57, width=0.35)
    stroke(img, outer, ink, width=2.3, closed=True, joint=True, cap=False)
    fill_poly(img, inner_poly, inner)
    stroke(img, inner_poly, mix(gold, ink, 0.35), width=1.2, closed=True, cap=False)

    # bookshelf rows
    shelf_ys = [522, 612, 700]
    for sy in shelf_ys:
        book_row(img, pal, rng, 218, 422, sy, 58 if sy == 522 else 68, 40)
        board = [(204, sy), (436, sy), (436, sy + 9), (204, sy + 9)]
        fill_poly(img, board, wood)
        hatch(img, board, mix(wood, light, 0.28), spacing=4.2, angle=0, width=0.35)
        hline(img, 204, 436, sy, ink, width=1.3)
        hline(img, 204, 436, sy + 9, mix(ink, wood, 0.35), width=0.8)
        for xx in range(220, 430, 28):
            stroke(img, [(xx, sy + 2), (xx, sy + 8)], mix(wood, ink, 0.58),
                   width=0.5, cap=False)

    # horizontal books in the bottom compartment
    for i in range(3):
        yy = 730 - i * 6
        x0 = 238 + i * 9
        x1 = 404 - i * 6
        fillc = [field, mix(accent, pal["paper"], 0.25), light][i]
        rect = [(x0, yy), (x1, yy), (x1 - 2, yy + 6), (x0 + 2, yy + 6)]
        fill_poly(img, rect, fillc)
        stroke(img, rect, ink, width=0.75, closed=True, cap=False)
        stroke(img, [(x0 + 22, yy + 2), (x1 - 28, yy + 2)],
               mix(ink, fillc, 0.35), width=0.45, cap=False)

    # keystone and pilasters
    keystone = [(303, 348), (337, 348), (343, 380), (297, 380)]
    fill_poly(img, keystone, field)
    hatch(img, keystone, mix(field, ink, 0.25), spacing=4.0, angle=35, width=0.3)
    stroke(img, keystone, ink, width=1.2, closed=True, cap=False)
    star(img, 320, 364, 10, gold, points=8, inner=3.6, outline=ink)
    ellipse(img, 320, 364, 13, 13, outline=mix(gold, ink, 0.35), width=0.65)
    for side in (-1, 1):
        xx = 320 + side * (hw_out + 17)
        rect = [(xx - 11, 518), (xx + 11, 518), (xx + 11, 750), (xx - 11, 750)]
        fill_poly(img, rect, wood)
        hatch(img, rect, mix(wood, ink, 0.4), spacing=5.5, angle=90, width=0.32)
        stroke(img, rect, ink, width=1.1, closed=True, cap=False)
        for yy in (528, 552, 736):
            hline(img, xx - 13, xx + 13, yy, ink, width=1.1)
        for yy in (538, 562, 716):
            stroke(img, [(xx - 8, yy), (xx + 8, yy)], mix(wood, light, 0.35),
                   width=0.45, cap=False)

    for rr, width in ((hw_out - 8, 0.65), (hw_out - 18, 0.45)):
        arc(img, cx, cy, rr, 180, 360, mix(gold, wood, 0.35), width=width, steps=64)
    ticks(img, cx, cy, hw_out, hw_out + 8, 28, mix(gold, ink, 0.35), width=0.55,
          start=180, a0=180, a1=360)

    # counter / sill
    sill = [(148, 752), (492, 752), (500, 766), (140, 766)]
    fill_poly(img, sill, wood)
    hatch(img, sill, mix(wood, light, 0.25), spacing=4.2, angle=0, width=0.35)
    stroke(img, sill, ink, width=1.5, closed=True, cap=False)
    hline(img, 146, 494, 758, mix(gold, wood, 0.35), width=0.7)
    for xx in range(170, 480, 32):
        stroke(img, [(xx, 761), (xx + 14, 761)], ink, width=0.45, cap=False)

    # rain passing over the glass shoulders of the shopfront
    for i in range(22):
        x = rng.choice([rng.uniform(172, 190), rng.uniform(450, 468)])
        y = rng.uniform(380, 740)
        stroke(img, [(x, y), (x - 4, y + 18)], faint, width=0.45, cap=False)

    # open book on the counter
    cover = [(148, 797), (300, 770), (320, 780), (340, 770), (492, 797),
             (474, 850), (340, 852), (320, 842), (300, 852), (166, 850)]
    fill_poly(img, cover, mix(accent2, ink, 0.25))
    stroke(img, cover, ink, width=1.6, closed=True, cap=False)
    left = [(166, 794), (298, 765), (318, 778), (318, 836), (288, 846), (174, 832)]
    right = [(474, 794), (342, 765), (322, 778), (322, 836), (352, 846), (466, 832)]
    for page in (left, right):
        fill_poly(img, page, light)
        hatch(img, page, mix(field, ink, 0.18), spacing=5.0, angle=76, width=0.28)
        stroke(img, page, ink, width=1.2, closed=True, cap=False)
    for i, off in enumerate((3, 6, 9)):
        stroke(img, [(174 + off, 836 + off), (290 + off, 850 + off),
                     (318, 840 + off)], mix(ink, field, 0.45), width=0.55,
               smooth=True, cap=False)
        stroke(img, [(466 - off, 836 + off), (350 - off, 850 + off),
                     (322, 840 + off)], mix(ink, field, 0.45), width=0.55,
               smooth=True, cap=False)
    for k in range(4):
        y_left = 803 + k * 8
        stroke(img, [(194, y_left + 3), (294, y_left - 9)], soft, width=0.55, cap=False)
        stroke(img, [(446, y_left + 3), (346, y_left - 9)], soft, width=0.55, cap=False)
    stroke(img, [(320, 779), (320, 839)], ink, width=1.5)
    ribbon = [(317, 837), (329, 838), (332, 874), (324, 867), (316, 876)]
    fill_poly(img, ribbon, accent)
    stroke(img, ribbon, ink, width=0.85, closed=True, cap=False)
    for x, y, r in ((169, 709, 1.5), (478, 707, 1.6), (161, 681, 1.2),
                    (482, 681, 1.1), (320, 888, 1.7)):
        ellipse(img, x, y, r, r, fill=mix(accent, ink, 0.2))
    sparkle(img, 493, 401, 5.0, gold, outline=ink)
    sparkle(img, 147, 397, 4.4, gold, outline=ink)

    flourish(img, 320, 884, 88, pal, curl=14)


# ---------------------------------------------------------------------------
# Motif 05 — sunset: the sun setting over a river, two walkers
# ---------------------------------------------------------------------------

def tiny_walker(img, pal, x, base_y, height, flip=1.0, dress=False, camera=False):
    ink = pal["ink"]
    hip = base_y - height * 0.40
    shoulder = base_y - height * 0.70
    head_y = base_y - height * 0.82
    hr = height * 0.10
    stroke(img, [(x + flip * 2, hip), (x - 3 * flip, base_y)], ink, width=height * 0.075,
           cap=True)
    stroke(img, [(x + flip * 2, hip), (x + 5 * flip, base_y)], ink, width=height * 0.075,
           cap=True)
    if dress:
        body = [(x - 5, shoulder), (x + 5, shoulder), (x + 8, hip + 2), (x - 8, hip + 2)]
    else:
        body = [(x - 5.4, shoulder), (x + 5.4, shoulder), (x + 4.3, hip + 1),
                (x - 4.3, hip + 1)]
    fill_poly(img, body, ink)
    ellipse(img, x, head_y, hr, hr * 1.1, fill=ink)
    stroke(img, [(x - flip * 4, shoulder + 2), (x - flip * 15, shoulder + 9)],
           ink, width=height * 0.055, cap=True)
    if camera:
        cx, cy = x + flip * 10, head_y - 2
        stroke(img, [(x + flip * 4, shoulder + 2), (cx, cy + 6)], ink,
               width=height * 0.05, cap=True)
        rect = [(cx - 6, cy - 4), (cx + 6, cy - 4), (cx + 6, cy + 4), (cx - 6, cy + 4)]
        fill_poly(img, rect, ink)
        ellipse(img, cx + flip * 1, cy, 2.7, 2.7, fill=mix(ink, pal["paper"], 0.42))
        ellipse(img, cx + flip * 1, cy, 1.4, 1.4, fill=mix(ink, pal["paper"], 0.1))
        stroke(img, [(cx + 5 * flip, cy - 4), (cx + 7 * flip, cy - 8)],
               ink, width=height * 0.04, cap=True)


def motif_sunset(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]

    for rr, dotsize, a0, a1 in ((238, 0.75, 198, 342), (260, 0.55, 210, 330)):
        dotted_arc(img, 320, 600, rr, a0, a1, faint, dot=dotsize, step=4.5)
    for a in range(196, 345, 6):
        ar = math.radians(a)
        stroke(img, [(320 + 246 * math.cos(ar), 600 + 246 * math.sin(ar)),
                     (320 + 250 * math.cos(ar), 600 + 250 * math.sin(ar))],
               faint, width=0.4, cap=False)

    horizon_y = 602

    # Alternating pointed rays, like the sun plate of an old field manual.
    for i in range(25):
        a = 187 + i * (166 / 24)
        ar = math.radians(a)
        if i % 2 == 0:
            r1 = 173 if i % 4 == 0 else 156
            wedge = [(320 + 120 * math.cos(ar - 0.026), horizon_y + 120 * math.sin(ar - 0.026)),
                     (320 + r1 * math.cos(ar), horizon_y + r1 * math.sin(ar)),
                     (320 + 120 * math.cos(ar + 0.026), horizon_y + 120 * math.sin(ar + 0.026))]
            fill_poly(img, wedge, mix(accent2, light, 0.38 if i % 4 == 0 else 0.60))
            stroke(img, wedge, ink, width=0.6, closed=True, cap=False)
        else:
            stroke(img, [(320 + 122 * math.cos(ar), horizon_y + 122 * math.sin(ar)),
                         (320 + 150 * math.cos(ar), horizon_y + 150 * math.sin(ar))],
                   ink, width=0.55, cap=False)
        # tiny spark at the base of each long ray
        if i % 4 == 0:
            ellipse(img, 320 + 182 * math.cos(ar), horizon_y + 182 * math.sin(ar),
                    2.0, 2.0, fill=gold, outline=ink, width=0.4)
    dotted_arc(img, 320, horizon_y, 184, 190, 350, faint, dot=0.6, step=4.2)

    sun_poly = [(320 - 112, horizon_y)] + \
               [(320 + 112 * math.cos(math.radians(180 + 180 * i / 70)),
                 horizon_y + 112 * math.sin(math.radians(180 + 180 * i / 70)))
                for i in range(71)] + [(320 + 112, horizon_y)]
    fill_poly(img, sun_poly, accent2)
    for rr, col, wd in ((98, mix(accent2, light, 0.4), 0.7),
                        (80, mix(accent, accent2, 0.5), 0.65),
                        (58, mix(accent2, light, 0.5), 0.55)):
        arc(img, 320, horizon_y, rr, 182, 358, col, width=wd, steps=70)
    hatch(img, sun_poly, mix(accent, ink, 0.28), spacing=5.6, angle=20, width=0.32)
    arc(img, 320, horizon_y, 112, 180, 360, ink, width=1.8, steps=80)
    hline(img, 208, 432, horizon_y, ink, width=1.7)

    # Two small, engraved evening clouds; kept light so they do not read as
    # solid blocks.
    for (ccx, ccy, cw, ch) in ((176, 435, 104, 29), (463, 405, 122, 33),
                               (372, 467, 62, 17)):
        pts = [(ccx - cw * 0.50, ccy + ch * 0.48),
               (ccx - cw * 0.50, ccy + ch * 0.08),
               (ccx - cw * 0.36, ccy - ch * 0.22),
               (ccx - cw * 0.25, ccy - ch * 0.58),
               (ccx - cw * 0.06, ccy - ch * 0.66),
               (ccx + cw * 0.08, ccy - ch * 0.28),
               (ccx + cw * 0.25, ccy - ch * 0.48),
               (ccx + cw * 0.38, ccy - ch * 0.12),
               (ccx + cw * 0.49, ccy + ch * 0.18),
               (ccx + cw * 0.50, ccy + ch * 0.48)]
        fillc = mix(field, pal["paper"], 0.40)
        shape(img, pts, fill=fillc, outline=ink, width=0.85, smooth=True)
        hatch(img, catmull(pts, 12, closed=True), mix(fillc, ink, 0.22),
              spacing=4.6, angle=6, width=0.24)
        stroke(img, pts[-1:] + pts[:5], faint, width=0.5, smooth=True, cap=False)

    for x, y, s in ((445, 396, 1.0), (474, 381, 0.75), (417, 375, 0.65),
                    (176, 418, 0.75)):
        stroke(img, [(x - 12 * s, y - 2 * s), (x - 4 * s, y + 1 * s), (x, y)],
               ink, width=0.85, cap=False)
        stroke(img, [(x, y), (x + 4 * s, y + 1 * s), (x + 12 * s, y - 2 * s)],
               ink, width=0.85, cap=False)

    river_top = horizon_y + 2
    river_bottom = 842
    # The water is engraved as a stack of softly waving colour bands; the
    # banks are drawn over its sides afterwards.
    bands = []
    for i in range(10):
        base_y = river_top + (river_bottom - river_top) * i / 9
        amp = 0.0 if i in (0, 9) else 2.2
        pts = []
        for j in range(31):
            x = 56 + 528 * j / 30
            pts.append((x, base_y + amp * math.sin((x - 56) / 528 * TAU * 2.0 + i * 0.7)))
        bands.append(pts)
    band_colors = [
        mix(accent2, light, 0.62), mix(accent2, light, 0.52),
        mix(accent2, field, 0.55), mix(field, light, 0.45),
        mix(field, light, 0.58), mix(field, light, 0.70),
        mix(field, light, 0.82), mix(field, light, 0.65),
        mix(field, light, 0.55),
    ]
    for i in range(9):
        poly = bands[i] + list(reversed(bands[i + 1]))
        fill_poly(img, poly, band_colors[i])
        hatch(img, poly, mix(accent2, ink, 0.16) if i < 4 else mix(field, ink, 0.2),
              spacing=6.2, angle=3, width=0.26)
    stroke(img, bands[0], mix(ink, accent2, 0.25), width=1.2, cap=False)

    for i in range(24):
        y = river_top + 12 + i * 10.0
        x0 = rng.uniform(168, 420)
        x1 = min(462, x0 + rng.uniform(28, 68))
        stroke(img, [(x0, y), ((x0 + x1) / 2, y - 1.6), (x1, y)],
               mix(ink, field, 0.6), width=0.5, smooth=True, cap=False)
    for i in range(27):
        t = i / 26
        y = river_top + 6 + t * 222
        half = 13 + 82 * t ** 1.3
        xx = 320 + rng.uniform(-12, 12)
        col = mix(accent2, accent, 0.15 + 0.25 * rng.random()) if i % 2 else \
            mix(light, gold, 0.38)
        stroke(img, [(xx - half, y), (xx + half, y + rng.uniform(-2, 2))],
               mix(col, ink, 0.12), width=rng.uniform(1.8, 3.6) * (0.62 + 0.45 * t),
               cap=False)

    left_edge = [(190, 602), (181, 631), (172, 660), (160, 693), (146, 729),
                 (127, 765), (109, 801), (97, 826), (94, 843)]
    right_edge = [(x if x == 94 else 640 - x, y) for x, y in left_edge]
    left_bank = [(52, 602)] + left_edge + [(52, 843)]
    right_bank = [(588, 602)] + right_edge + [(588, 843)]
    for bank, edge in ((left_bank, left_edge), (right_bank, right_edge)):
        fill_poly(img, bank, mix(accent2, ink, 0.62))
        hatch(img, bank, mix(accent2, ink, 0.24), spacing=4.4, angle=66, width=0.34)
        stroke(img, edge, ink, width=1.5, smooth=True, cap=False)
        stroke(img, [(x - 5, y) for x, y in edge], mix(gold, accent2, 0.4),
               width=0.55, smooth=True, cap=False)

    # reeds and grass along the two banks
    for x, y, h, lean in ((112, 812, 38, -6), (128, 802, 50, 4), (145, 790, 39, 8),
                          (516, 791, 45, -5), (530, 803, 35, 5), (543, 813, 44, 8)):
        stroke(img, [(x, y), (x + lean * 0.4, y - h * 0.55), (x + lean, y - h)],
               ink, width=0.85, smooth=True, cap=False)
        leaf(img, (x + lean * 0.4, y - h * 0.5), (x + lean * 0.4 - 7, y - h * 0.72),
             2.4, mix(accent2, field, 0.4), ink, curve=-0.08)
        leaf(img, (x + lean * 0.6, y - h * 0.7), (x + lean * 0.6 + 8, y - h * 0.92),
             2.2, mix(accent2, field, 0.4), ink, curve=0.08)

    # foreground embankment with a pale footpath
    front_top = []
    for j in range(41):
        x = 52 + 536 * j / 40
        y = 842 + 2.2 * math.sin((x - 52) / 536 * TAU * 2.2 + 0.6)
        front_top.append((x, y))
    front_smooth = catmull(front_top, 4)
    front = front_smooth + [(590, 868), (50, 868)]
    fill_poly(img, front, mix(accent2, ink, 0.62))
    hatch(img, front, mix(accent2, ink, 0.25), spacing=4.3, angle=12, width=0.32)
    stroke(img, front_top, ink, width=1.2, smooth=True, cap=False)
    path = [(172, 845), (468, 845), (458, 857), (184, 857)]
    fill_poly(img, path, mix(light, field, 0.35))
    hatch(img, path, mix(field, ink, 0.22), spacing=4.5, angle=8, width=0.26)
    stroke(img, path, mix(ink, field, 0.35), width=0.75, closed=True, cap=False)
    tiny_walker(img, pal, 286, 853, 47, flip=1, camera=True)
    tiny_walker(img, pal, 348, 854, 43, flip=-1, dress=True)

    for x, y, h, lean in ((86, 844, 26, -4), (106, 841, 22, 5), (536, 841, 25, -5),
                          (556, 845, 20, 4)):
        stroke(img, [(x, y), (x + lean * 0.5, y - h * 0.55), (x + lean, y - h)],
               ink, width=0.8, smooth=True, cap=False)

    for x, y, r in ((178, 744, 1.2), (462, 736, 1.0), (320, 748, 1.3),
                    (141, 716, 0.9), (500, 711, 1.0)):
        ellipse(img, x, y, r, r, fill=mix(light, gold, 0.55))

    flourish(img, 320, 895, 84, pal, curl=12)


# ---------------------------------------------------------------------------
# Motif 06 — station: a hanging railway clock above a steam locomotive
# ---------------------------------------------------------------------------

def wheel(img, cx, cy, r, pal, spokes=10, dark=False):
    ink = pal["ink"]
    fillc = mix(pal["dark"], ink, 0.2) if dark else mix(pal["accent2"], ink, 0.45)
    ellipse(img, cx, cy, r, r, fill=fillc, outline=ink, width=2.0)
    ellipse(img, cx, cy, r * 0.83, r * 0.83, outline=mix(pal["gold"], ink, 0.25),
            width=0.85)
    for i in range(spokes):
        a = TAU * i / spokes
        stroke(img, [(cx + r * 0.11 * math.cos(a), cy + r * 0.11 * math.sin(a)),
                     (cx + r * 0.82 * math.cos(a), cy + r * 0.82 * math.sin(a))],
               mix(pal["gold"], ink, 0.35), width=0.65, cap=False)
    ellipse(img, cx, cy, r * 0.22, r * 0.22, fill=pal["gold"], outline=ink, width=0.8)
    ellipse(img, cx, cy, r * 0.08, r * 0.08, fill=ink)


def motif_station(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]

    # The dial sits a little lower than the title block. Its halo is kept to
    # the sides and the lower half so no guide line crosses the HTML subtitle.
    for rr, ds in ((154, 0.7), (168, 0.5)):
        dotted_arc(img, 320, 495, rr, 12, 168, faint, dot=ds, step=4.3)
    for a in range(12, 169, 5):
        ar = math.radians(a)
        r0, r1 = 172, 184 if a % 15 else 192
        stroke(img, [(320 + r0 * math.cos(ar), 495 + r0 * math.sin(ar)),
                     (320 + r1 * math.cos(ar), 495 + r1 * math.sin(ar))],
               faint, width=0.42, cap=False)

    ccx, ccy, R = 320, 495, 118
    ellipse(img, ccx, ccy, R + 15, R + 15, fill=pal["dark"], outline=ink, width=2.0)
    for i in range(36):
        a = TAU * i / 36
        xx, yy = ccx + (R + 8) * math.cos(a), ccy + (R + 8) * math.sin(a)
        ellipse(img, xx, yy, 2.2, 2.2, fill=mix(gold, ink, 0.25))
    ellipse(img, ccx, ccy, R, R, fill=gold, outline=ink, width=1.6)
    ellipse(img, ccx, ccy, R - 12, R - 12, fill=field, outline=ink, width=1.2)
    ellipse(img, ccx, ccy, R - 20, R - 20, fill=light, outline=ink, width=1.1)
    for i in range(60):
        a = TAU * i / 60
        r0 = R - 29 if i % 5 else R - 37
        r1 = R - 23
        stroke(img, [(ccx + r0 * math.cos(a), ccy + r0 * math.sin(a)),
                     (ccx + r1 * math.cos(a), ccy + r1 * math.sin(a))],
               ink if i % 5 else mix(ink, accent, 0.3), width=1.1 if i % 5 == 0 else 0.55,
               cap=False)
    for i in range(12):
        a = TAU * i / 12
        xx, yy = ccx + (R - 49) * math.cos(a), ccy + (R - 49) * math.sin(a)
        if i % 3 == 0:
            star(img, xx, yy, 9.5, accent, points=4, inner=3.0, rot=0, outline=ink)
        else:
            ellipse(img, xx, yy, 3.6, 3.6, fill=accent, outline=ink, width=0.55)
    ellipse(img, ccx, ccy, R - 62, R - 62, outline=mix(gold, ink, 0.2), width=0.6)

    def hand(angle_deg, length, base_w, tip_w, color):
        a = math.radians(angle_deg)
        tail = 20
        dx, dy = math.sin(a), -math.cos(a)
        nx, ny = -dy, dx
        pts = [(ccx - dx * tail + nx * base_w, ccy - dy * tail + ny * base_w),
               (ccx + dx * length + nx * tip_w, ccy + dy * length + ny * tip_w),
               (ccx + dx * (length + 9), ccy + dy * (length + 9)),
               (ccx + dx * length - nx * tip_w, ccy + dy * length - ny * tip_w),
               (ccx - dx * tail - nx * base_w, ccy - dy * tail - ny * base_w)]
        fill_poly(img, pts, color)
        stroke(img, pts, ink, width=0.75, closed=True, cap=False)
    hand(300, 92, 4.2, 2.4, ink)
    hand(354, 65, 5.2, 3.2, ink)
    ellipse(img, ccx, ccy, 8.5, 8.5, fill=gold, outline=ink, width=1.0)
    ellipse(img, ccx, ccy, 3.0, 3.0, fill=ink)
    ellipse(img, ccx, ccy - R - 20, 12, 12, fill=accent, outline=ink, width=1.0)
    star(img, ccx, ccy - R - 20, 6.0, gold, points=4, inner=2.2, outline=ink)

    smoke_defs = [(352, 641, 20, 12), (382, 635, 22, 15), (410, 620, 20, 14),
                  (438, 600, 18, 12), (462, 577, 13, 9)]
    for i, (sx, sy, rx, ry) in enumerate(smoke_defs):
        ellipse(img, sx, sy, rx, ry, fill=mix(light, field, 0.35 if i % 2 else 0.7),
                outline=ink, width=0.9)
        arc(img, sx, sy + 1, rx * 0.6, 200, 340, mix(soft, ink, 0.2), width=0.5, steps=18)

    pole_x, tip_y = 122, 646
    vline(img, pole_x, 660, 812, ink, width=2.2)
    ellipse(img, pole_x, 655, 5.0, 5.0, fill=accent, outline=ink, width=0.8)
    arm = [(pole_x - 2, tip_y), (pole_x + 56, tip_y - 12), (pole_x + 56, tip_y - 2),
           (pole_x - 2, tip_y + 9)]
    fill_poly(img, arm, accent)
    hatch(img, arm, mix(accent, ink, 0.35), spacing=4.0, angle=30, width=0.3)
    stroke(img, arm, ink, width=1.1, closed=True, cap=False)
    ellipse(img, pole_x + 58, tip_y - 6, 6, 6, fill=gold, outline=ink, width=0.8)
    ellipse(img, pole_x, 676, 4.3, 7.5, fill=gold, outline=ink, width=0.7)
    vline(img, pole_x, 812, 824, ink, width=3.0)

    track_y = 823
    for yy in (track_y + 5, track_y + 20):
        hline(img, 88, 552, yy, ink, width=1.3)
    for i in range(29):
        xx = 94 + i * 16
        stroke(img, [(xx, track_y + 2), (xx, track_y + 24)], mix(ink, field, 0.3),
               width=1.5, cap=False)
    for i in range(20):
        xx = 100 + i * 23
        stroke(img, [(xx, 838), (xx + 16, 852)], faint, width=0.45, cap=False)
    hline(img, 88, 552, track_y + 31, ink, width=2.0)
    hline(img, 90, 550, track_y + 36, mix(ink, field, 0.35), width=0.65)

    cab = [(142, 650), (229, 650), (229, 766), (142, 766)]
    fill_poly(img, cab, mix(accent2, ink, 0.35))
    hatch(img, cab, mix(accent2, ink, 0.18), spacing=4.6, angle=90, width=0.3)
    stroke(img, cab, ink, width=1.8, closed=True, cap=False)
    roof = [(132, 638), (239, 638), (246, 650), (126, 650)]
    fill_poly(img, roof, pal["dark"])
    stroke(img, roof, ink, width=1.4, closed=True, cap=False)
    window = [(158, 663), (204, 663), (204, 713), (158, 713)]
    fill_poly(img, window, light)
    stroke(img, window, ink, width=1.0, closed=True, cap=False)
    stroke(img, [(181, 663), (181, 713)], ink, width=0.8, cap=False)
    hline(img, 158, 204, 688, ink, width=0.55)
    boiler = [(224, 688), (394, 688), (408, 700), (408, 754), (394, 766),
              (224, 766)]
    shape(img, boiler, fill=field, outline=ink, width=1.7, smooth=False)
    for xx in (250, 292, 334, 376):
        stroke(img, [(xx, 690), (xx, 764)], mix(ink, accent, 0.25), width=0.8, cap=False)
    stroke(img, [(232, 706), (396, 706)], mix(light, ink, 0.25), width=0.55, cap=False)
    stroke(img, [(232, 748), (396, 748)], mix(ink, field, 0.42), width=0.55, cap=False)
    hatch(img, boiler, mix(field, ink, 0.22), spacing=4.5, angle=28, width=0.28)
    ellipse(img, 405, 727, 14, 28, fill=mix(accent2, ink, 0.25), outline=ink, width=1.1)
    ellipse(img, 406, 724, 7.0, 7.0, fill=gold, outline=ink, width=0.8)
    ellipse(img, 406, 724, 3.0, 3.0, fill=light)
    stack = [(340, 690), (340, 652), (334, 641), (370, 641), (364, 652),
             (364, 690)]
    fill_poly(img, stack, mix(accent2, ink, 0.15))
    stroke(img, stack, ink, width=1.3, closed=True, cap=False)
    ellipse(img, 352, 640, 19, 5.5, fill=gold, outline=ink, width=0.9)
    ellipse(img, 286, 680, 15, 13, fill=accent, outline=ink, width=1.0)
    vline(img, 300, 664, 686, ink, width=2.0)
    ellipse(img, 300, 660, 4.0, 4.0, fill=gold, outline=ink, width=0.7)
    hline(img, 138, 424, 767, ink, width=2.0)
    hline(img, 140, 422, 771, mix(ink, accent, 0.3), width=0.6)
    wheel(img, 190, 790, 24, pal, spokes=8, dark=True)
    wheel(img, 250, 790, 29, pal, spokes=10, dark=True)
    wheel(img, 312, 790, 29, pal, spokes=10, dark=True)
    wheel(img, 374, 790, 29, pal, spokes=10, dark=True)
    stroke(img, [(250, 790), (312, 790), (374, 790)], mix(gold, ink, 0.4),
           width=2.6, cap=True, joint=True)
    stroke(img, [(250, 783), (374, 783)], mix(gold, ink, 0.28), width=1.2,
           cap=True, joint=True)
    for xx in (250, 312, 374):
        ellipse(img, xx, 790, 4.5, 4.5, fill=gold, outline=ink, width=0.6)
    cow = [(412, 766), (448, 807), (448, 815), (408, 800)]
    fill_poly(img, cow, ink)
    for i in range(1, 4):
        t = i / 4
        stroke(img, [(414 + 30 * t, 770 + 34 * t), (414 + 30 * t, 800 + 5 * t)],
               mix(gold, ink, 0.35), width=0.55, cap=False)
    hline(img, 88, 552, 816, mix(ink, field, 0.35), width=0.9)
    sparkle(img, 476, 610, 4.2, gold, outline=ink)
    for x, y, r in ((452, 580, 1.1), (492, 594, 0.9), (112, 608, 0.8),
                    (530, 566, 0.9)):
        ellipse(img, x, y, r, r, fill=mix(accent, ink, 0.2))

    flourish(img, 320, 874, 100, pal, curl=16)


# ---------------------------------------------------------------------------
# Motif 07 — birthday: a single candle and cake in front of the midnight dial
# ---------------------------------------------------------------------------

def motif_birthday(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]
    ccx, ccy, R = 320, 452, 188

    # The dial is deliberately open at the top. The HTML title and subtitle sit
    # in that gap, so no tick, arc or numeral has to fight the lettering.
    a_start, a_end = 330.0, 570.0
    for rr, dot in ((202, 0.85), (214, 0.55)):
        dotted_arc(img, ccx, ccy, rr, a_start, a_end, faint, dot=dot, step=4.0)
    for a in range(int(a_start), int(a_end) + 1, 4):
        ar = math.radians(a)
        r0, r1 = 196, 208 if a % 12 else 218
        stroke(img, [(ccx + math.cos(ar) * r0, ccy + math.sin(ar) * r0),
                     (ccx + math.cos(ar) * r1, ccy + math.sin(ar) * r1)],
               faint, width=0.42, cap=False)
    arc(img, ccx, ccy, R, a_start, a_end, ink, width=1.25, steps=150)
    arc(img, ccx, ccy, R - 10, a_start, a_end, gold, width=0.65, steps=150)
    for i in range(61):
        a = math.radians(a_start + (a_end - a_start) * i / 60.0)
        r0 = R - 20 if i % 5 else R - 27
        r1 = R - 13
        stroke(img, [(ccx + r0 * math.cos(a), ccy + r0 * math.sin(a)),
                     (ccx + r1 * math.cos(a), ccy + r1 * math.sin(a))],
               ink if i % 5 else accent, width=0.85 if i % 5 == 0 else 0.45, cap=False)
    for i in range(12):
        a = math.radians(a_start + (a_end - a_start) * (i + 0.5) / 12.0)
        if i % 3 == 0:
            star(img, ccx + (R - 46) * math.cos(a), ccy + (R - 46) * math.sin(a),
                 7.5, accent, points=4, inner=2.3, outline=ink)
    for a in (a_start, a_end):
        ar = math.radians(a)
        ellipse(img, ccx + R * math.cos(ar), ccy + R * math.sin(ar), 5.2, 5.2,
                fill=gold, outline=ink, width=0.8)
        ellipse(img, ccx + R * math.cos(ar), ccy + R * math.sin(ar), 2.0, 2.0, fill=ink)

    # minute hand at one minute past, hour hand just past midnight
    def clock_hand(angle, length, base_w, tip_w, color):
        a = math.radians(angle)
        dx, dy = math.sin(a), -math.cos(a)
        nx, ny = -dy, dx
        pts = [(ccx - dx * 18 + nx * base_w, ccy - dy * 18 + ny * base_w),
               (ccx + dx * length + nx * tip_w, ccy + dy * length + ny * tip_w),
               (ccx + dx * (length + 8), ccy + dy * (length + 8)),
               (ccx + dx * length - nx * tip_w, ccy + dy * length - ny * tip_w),
               (ccx - dx * 18 - nx * base_w, ccy - dy * 18 - ny * base_w)]
        fill_poly(img, pts, color)
        stroke(img, pts, ink, width=0.7, closed=True, cap=False)
    clock_hand(6.0, 86, 3.4, 1.8, ink)     # minute hand, one minute past
    clock_hand(0.6, 58, 4.2, 2.6, ink)     # hour hand
    ellipse(img, ccx, ccy, 8.0, 8.0, fill=gold, outline=ink, width=0.9)
    ellipse(img, ccx, ccy, 2.8, 2.8, fill=ink)

    # ribbon scrolls and confetti behind the cake
    scroll_l = [(178, 556), (142, 534), (124, 506), (137, 483), (160, 486),
                (165, 503), (151, 512), (143, 505)]
    scroll_r = [(462, 556), (498, 534), (516, 506), (503, 483), (480, 486),
                (475, 503), (489, 512), (497, 505)]
    for pts in (scroll_l, scroll_r):
        stroke(img, pts, mix(accent, gold, 0.3), width=1.1, smooth=True)
        stroke(img, [(x + 2, y + 3) for x, y in pts], mix(accent, ink, 0.12),
               width=0.5, smooth=True, cap=False)
    for i in range(46):
        x = rng.uniform(122, 518)
        y = rng.uniform(346, 780)
        if 215 < x < 425 and (470 < y < 790 or y < 438):
            continue
        if i % 5 == 0:
            star(img, x, y, rng.uniform(3.2, 5.5), i % 2 and accent or accent2,
                 points=4, inner=1.2)
        elif i % 4 == 0:
            pts = [(x, y - 3.5), (x + 4, y + 3), (x - 4, y + 3)]
            fill_poly(img, pts, i % 2 and gold or accent)
        else:
            rr = rng.uniform(0.9, 2.0)
            ellipse(img, x, y, rr, rr, fill=mix(accent, ink, 0.15))
    # tiny streamers
    for x, y, f in ((155, 700, 1), (492, 690, -1)):
        pts = [(x, y), (x + f * 18, y - 18), (x + f * 10, y - 36),
               (x - f * 4, y - 30), (x + f * 6, y - 20)]
        stroke(img, pts, accent2, width=0.85, smooth=True, cap=False)

    # cake stand
    ellipse(img, 320, 797, 142, 22, fill=mix(field, light, 0.5), outline=ink, width=1.4)
    ellipse(img, 320, 793, 130, 17, outline=mix(accent, ink, 0.3), width=0.7)
    ellipse(img, 320, 852, 76, 14, fill=field, outline=ink, width=1.2)
    ellipse(img, 320, 848, 60, 8, fill=mix(field, light, 0.55), outline=ink, width=0.65)
    stem = [(303, 814), (337, 814), (342, 840), (298, 840)]
    fill_poly(img, stem, field)
    stroke(img, stem, ink, width=1.1, closed=True, cap=False)
    ellipse(img, 320, 822, 22, 6, fill=light, outline=ink, width=0.7)

    # cake body and piped frosting
    body = [(228, 681), (228, 768), (242, 783), (275, 790), (320, 792),
            (365, 790), (398, 783), (412, 768), (412, 681)]
    shape(img, body, fill=mix(field, light, 0.4), outline=ink, width=1.8, smooth=True)
    body_poly = catmull(body, 14, closed=True)
    hatch(img, body_poly, mix(field, ink, 0.2), spacing=4.6, angle=70, width=0.3)
    # vertical piping swags
    for x in (260, 285, 320, 355, 380):
        pts = [(x, 707), (x - 9, 735), (x, 766), (x + 9, 735), (x, 707)]
        stroke(img, pts, mix(accent, light, 0.35), width=0.8, smooth=True, cap=False)
        for yy in (709, 735, 765):
            ellipse(img, x, yy, 2.8, 2.8, fill=accent, outline=ink, width=0.45)
    # rosette row near the base
    for x in range(250, 400, 15):
        arc(img, x, 779, 5.2, 180, 360, mix(accent, ink, 0.25), width=0.6, steps=10)
        ellipse(img, x, 777, 2.0, 2.0, fill=mix(accent2, light, 0.3))

    # top plate and icing drips
    ellipse(img, 320, 678, 94, 18, fill=light, outline=ink, width=1.3)
    ellipse(img, 320, 674, 86, 12, fill=mix(light, field, 0.2), outline=mix(accent, ink, 0.3),
            width=0.55)
    for i in range(9):
        x = 240 + i * 20
        r = 8.5 if i % 2 else 6.5
        ellipse(img, x, 686, r, r * 0.85, fill=light, outline=ink, width=0.65)
        hatch_ellipse(img, x, 686, r - 1.6, r * 0.85 - 1.6, mix(field, ink, 0.2),
                      spacing=3.2, angle=55, width=0.25)
        ellipse(img, x, 686, r, r * 0.85, outline=ink, width=0.55)
    # a couple of small cherries on the cake top
    for x in (278, 362):
        ellipse(img, x, 668, 7.0, 7.0, fill=accent, outline=ink, width=0.7)
        ellipse(img, x - 2, 666, 2.0, 2.0, fill=light)
        stroke(img, [(x, 661), (x + 3, 652), (x + 8, 650)], ink, width=0.65, smooth=True)

    # the candle
    candle = [(311, 585), (329, 585), (330, 682), (310, 682)]
    fill_poly(img, candle, light)
    hatch(img, candle, accent, spacing=10.0, angle=58, width=1.6)
    stroke(img, candle, ink, width=1.15, closed=True, cap=False)
    # wax drips
    for x, y, r in ((311, 598, 4.2), (328, 613, 3.4), (311, 630, 2.8)):
        ellipse(img, x, y, r, r * 1.8, fill=light, outline=ink, width=0.6)
    ellipse(img, 320, 584, 9, 3.0, fill=light, outline=ink, width=0.65)
    stroke(img, [(320, 584), (320, 574)], ink, width=1.0)
    # flame
    flame = [(320, 511), (330, 530), (330, 548), (324, 562), (320, 569),
             (315, 562), (310, 548), (310, 532)]
    shape(img, flame, fill=mix(accent2, gold, 0.25), outline=ink, width=1.0, smooth=True)
    flame_poly = catmull(flame, 14, closed=True)
    hatch(img, flame_poly, mix(accent, ink, 0.25), spacing=4.2, angle=62, width=0.3)
    inner_flame = [(320, 533), (325, 545), (323, 556), (320, 562), (316, 554),
                   (315, 544)]
    shape(img, inner_flame, fill=mix(light, (255, 245, 200), 0.55), outline=None,
          width=0.4, smooth=True)
    # glow
    for a in range(0, 360, 30):
        ar = math.radians(a)
        stroke(img, [(320 + math.cos(ar) * 45, 536 + math.sin(ar) * 45),
                     (320 + math.cos(ar) * 55, 536 + math.sin(ar) * 55)],
               mix(accent2, gold, 0.3), width=0.55, cap=False)
    for a in (245, 270, 295):
        ar = math.radians(a)
        sparkle(img, 320 + 58 * math.cos(ar), 536 + 58 * math.sin(ar), 4.5, gold, outline=ink)

    flourish(img, 320, 885, 92, pal, curl=15)


# ---------------------------------------------------------------------------
# Small snowflake (used on milk and snow)
# ---------------------------------------------------------------------------

def snow_crystal(img, cx, cy, r, color, width=0.65, rot=-90, branches=True):
    for k in range(6):
        a = math.radians(rot + k * 60)
        dx, dy = math.cos(a), math.sin(a)
        p0, p1 = (cx, cy), (cx + r * dx, cy + r * dy)
        stroke(img, [p0, p1], color, width=width, cap=True)
        if branches:
            for t, ll in ((0.42, 0.34), (0.63, 0.26), (0.80, 0.18)):
                bx, by = cx + r * t * dx, cy + r * t * dy
                for s in (-1, 1):
                    ba = a + s * math.radians(58)
                    stroke(img, [(bx, by), (bx + r * ll * math.cos(ba),
                                           by + r * ll * math.sin(ba))],
                           color, width=width * 0.75, cap=True)
            # little terminal diamond
            d = [(p1[0], p1[1] - 3.4), (p1[0] + 2.6, p1[1]),
                 (p1[0], p1[1] + 3.4), (p1[0] - 2.6, p1[1])]
            fill_poly(img, d, color)
    # central hexagon
    hx = [(cx + r * 0.17 * math.cos(math.radians(rot + 30 + k * 60)),
           cy + r * 0.17 * math.sin(math.radians(rot + 30 + k * 60)))
          for k in range(6)]
    stroke(img, hx, color, width=width, closed=True, cap=False)
    ellipse(img, cx, cy, r * 0.055, r * 0.055, fill=color)


def motif_milk(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]
    cx = 320

    # warm window of light and a dotted cream halo
    ellipse(img, cx, 566, 198, 198, fill=mix(light, field, 0.12))
    for rr, dot in ((214, 0.8), (228, 0.55)):
        dotted_arc(img, cx, 566, rr, 0, 360, faint, dot=dot, step=4.2)
    for a in range(0, 360, 5):
        ar = math.radians(a)
        r0, r1 = 232, 244 if a % 3 else 252
        stroke(img, [(cx + math.cos(ar) * r0, 566 + math.sin(ar) * r0),
                     (cx + math.cos(ar) * r1, 566 + math.sin(ar) * r1)],
               mix(pal["paper"], accent2, 0.42), width=0.42, cap=False)
    # rays inside the warm disc
    for a in range(0, 360, 15):
        ar = math.radians(a)
        stroke(img, [(cx + math.cos(ar) * 180, 566 + math.sin(ar) * 180),
                     (cx + math.cos(ar) * 198, 566 + math.sin(ar) * 198)],
               mix(pal["paper"], gold, 0.45), width=0.5, cap=False)

    # small winter snowflakes
    for (sx, sy, sr, sd) in ((142, 433, 19, 0.0), (507, 450, 22, 0.0),
                             (112, 627, 13, 0.0), (531, 614, 15, 0.0),
                             (149, 734, 10, 0.0), (494, 724, 9, 0.0)):
        snow_crystal(img, sx, sy, sr, mix(accent, ink, 0.25), width=0.72)
        ellipse(img, sx, sy, sr * 0.07, sr * 0.07, fill=gold)
    for x, y, r in ((184, 350, 1.2), (470, 358, 1.0), (125, 530, 1.4),
                    (520, 536, 1.3), (170, 685, 0.9), (482, 678, 1.0),
                    (202, 295, 0.9), (445, 283, 0.8)):
        ellipse(img, x, y, r, r, fill=mix(accent, ink, 0.15))
    for x, y, r in ((177, 396, 3.5), (489, 397, 2.8), (150, 598, 3.0),
                    (511, 577, 2.6)):
        sparkle(img, x, y, r, gold, outline=ink)

    # steam curls rising from the cap
    steam = [
        ([(311, 487), (290, 452), (305, 421), (286, 394), (296, 360),
          (283, 333)], 2.6, mix(pal["paper"], ink, 0.38)),
        ([(325, 487), (339, 457), (324, 430), (338, 403), (326, 375),
          (334, 345)], 2.2, mix(pal["paper"], accent2, 0.50)),
        ([(300, 469), (311, 445), (299, 420), (306, 396)], 1.5,
         mix(pal["paper"], accent2, 0.35)),
    ]
    for pts, wd, col in steam:
        stroke(img, pts, col, width=wd, smooth=True)
        stroke(img, [(x + 4, y - 2) for x, y in pts], mix(pal["paper"], light, 0.4),
               width=wd * 0.45, smooth=True, cap=False)

    # saucer
    ellipse(img, cx, 828, 112, 18, fill=mix(field, light, 0.45), outline=ink, width=1.2)
    ellipse(img, cx, 825, 95, 12, outline=mix(accent2, ink, 0.3), width=0.65)
    for i in range(16):
        a = TAU * i / 16
        ellipse(img, cx + 99 * math.cos(a), 827 + 14 * math.sin(a), 1.2, 1.2,
                fill=mix(accent2, ink, 0.25))

    # bottle: glass body
    outline = [(296, 520), (344, 520), (345, 557), (344, 578), (360, 599),
               (376, 620), (386, 648), (386, 790), (375, 813), (350, 823),
               (320, 825), (290, 823), (265, 813), (254, 790), (254, 648),
               (264, 620), (280, 599), (296, 578), (295, 557)]
    fill_poly(img, catmull(outline, 16, closed=True), mix(light, field, 0.22))
    bottle_poly = catmull(outline, 16, closed=True)
    # milk
    milk = [(299, 583), (341, 583), (342, 598), (360, 618), (377, 640),
            (374, 790), (366, 807), (345, 816), (320, 818), (295, 816),
            (274, 807), (266, 790), (263, 640), (280, 618), (298, 598)]
    fill_poly(img, catmull(milk, 14, closed=True), (251, 245, 231))
    # milk surface at the neck
    ellipse(img, cx, 583, 21, 5.0, fill=(250, 244, 229), outline=mix(accent2, ink, 0.35),
            width=0.55)
    # faint milk hatching down both edges
    hatch(img, catmull(milk, 14, closed=True), mix(field, ink, 0.15), spacing=5.2,
          angle=88, width=0.24)

    # glass outline and highlights
    stroke(img, outline, ink, width=2.0, closed=True, smooth=True, cap=False)
    stroke(img, [(295, 557), (295, 578), (279, 600), (264, 622), (255, 650)],
           mix(ink, light, 0.35), width=0.75, smooth=True, cap=False)
    stroke(img, [(345, 557), (345, 578), (361, 600), (377, 622), (386, 650)],
           mix(ink, light, 0.35), width=0.75, smooth=True, cap=False)
    # vertical glints
    stroke(img, [(270, 650), (267, 700), (267, 760), (272, 794)],
           mix(light, (255, 253, 243), 0.6), width=3.0, smooth=True, cap=False)
    stroke(img, [(279, 640), (276, 672)], mix(light, (255, 253, 243), 0.55),
           width=1.2, smooth=True, cap=False)
    stroke(img, [(373, 652), (376, 710), (374, 775)], mix(field, ink, 0.28),
           width=1.1, smooth=True, cap=False)
    stroke(img, [(265, 801), (280, 815), (300, 821)], mix(field, ink, 0.38),
           width=1.0, smooth=True, cap=False)

    # label with an ornamental emblem (no lettering)
    label = [(272, 644), (368, 644), (370, 736), (270, 736)]
    fill_poly(img, label, light)
    hatch(img, label, mix(field, ink, 0.15), spacing=5.5, angle=75, width=0.25)
    stroke(img, label, ink, width=1.2, closed=True, cap=False)
    inner_label = [(278, 651), (362, 651), (363, 729), (277, 729)]
    stroke(img, inner_label, mix(accent2, ink, 0.3), width=0.65, closed=True, cap=False)
    for yy in (653, 727):
        hline(img, 282, 358, yy, mix(accent2, ink, 0.2), width=0.5)
    ellipse(img, cx, 682, 24, 24, fill=mix(field, light, 0.35), outline=ink, width=0.9)
    ellipse(img, cx, 682, 19, 19, outline=mix(accent2, ink, 0.25), width=0.55)
    star(img, cx, 682, 12, accent2, points=8, inner=4.2, outline=ink)
    # tiny milk-drop rays beneath the emblem
    for x in range(292, 348, 8):
        leaf(img, (x, 716), (x + 4, 722), 2.2, mix(field, light, 0.3), ink,
             curve=0.12 if x % 16 else -0.12)
    stroke(img, [(300, 733), (340, 733)], mix(accent2, ink, 0.2), width=0.55, cap=False)
    ellipse(img, 320, 694, 2.8, 2.8, fill=ink)

    # cap: crimped metal crown
    ellipse(img, cx, 493, 36, 9.5, fill=mix(accent2, gold, 0.35), outline=ink, width=1.1)
    cap = [(285, 493), (355, 493), (352, 517), (349, 522), (343, 517),
           (337, 523), (331, 517), (325, 523), (319, 517), (313, 523),
           (307, 517), (301, 523), (295, 517), (288, 521), (286, 517)]
    fill_poly(img, cap, gold)
    hatch(img, cap, mix(accent2, ink, 0.35), spacing=4.2, angle=88, width=0.45)
    stroke(img, cap, ink, width=1.2, closed=True, cap=False)
    ellipse(img, cx, 493, 35, 8.5, fill=mix(gold, light, 0.2), outline=ink, width=0.8)
    ellipse(img, cx, 492, 22, 4.2, outline=mix(accent2, ink, 0.35), width=0.5)

    # small base shelf line
    for x, y, r in ((248, 850, 1.3), (392, 850, 1.2), (280, 848, 0.8),
                    (360, 848, 0.8)):
        ellipse(img, x, y, r, r, fill=mix(accent2, ink, 0.15))

    flourish(img, 320, 886, 86, pal, curl=13)


# ---------------------------------------------------------------------------
# Motif 09 — song: an old gramophone under the night sky
# ---------------------------------------------------------------------------

def motif_song(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]
    wood = mix(accent, ink, 0.25)
    darkmetal = mix(accent2, ink, 0.35)

    # Night-sky guides.
    for rr, ds in ((224, 0.75), (240, 0.5)):
        dotted_arc(img, 320, 560, rr, 195, 345, faint, dot=ds, step=4.5)
    for a in range(197, 345, 7):
        ar = math.radians(a)
        stroke(img, [(320 + 250 * math.cos(ar), 560 + 250 * math.sin(ar)),
                     (320 + 262 * math.cos(ar), 560 + 262 * math.sin(ar))],
               faint, width=0.4, cap=False)

    # Stars: small dots, four-point sparks and one constellation.
    stars = [(135, 438, 4.5), (180, 397, 3.0), (239, 355, 2.2), (423, 345, 3.4),
             (485, 380, 4.7), (521, 447, 3.0), (478, 497, 2.2), (151, 514, 3.2),
             (470, 305, 2.2), (377, 307, 1.8), (265, 298, 1.7), (407, 410, 2.1),
             (159, 575, 2.5), (512, 560, 2.0), (452, 630, 1.7), (188, 658, 2.0)]
    for i, (x, y, r) in enumerate(stars):
        if i % 3 == 0:
            sparkle(img, x, y, r * 1.8, gold, outline=ink)
        else:
            ellipse(img, x, y, r * 0.55, r * 0.55, fill=mix(ink, accent, 0.35))
    constellation = [(118, 470), (150, 455), (178, 468), (171, 495), (205, 500)]
    for p0, p1 in zip(constellation, constellation[1:]):
        dotted_line(img, p0, p1, faint, dot=0.55, gap=7.0)
    for x, y in constellation:
        ellipse(img, x, y, 2.0, 2.0, fill=gold)

    # Full moon, quietly engraved.
    mx, my, mr = 142, 373, 35
    ellipse(img, mx, my, mr, mr, fill=mix(field, light, 0.45), outline=ink, width=1.1)
    hatch_ellipse(img, mx, my, mr - 2, mr - 2, mix(field, ink, 0.2), spacing=4.8,
                  angle=35, width=0.28)
    ellipse(img, mx, my, mr, mr, outline=ink, width=1.1)
    for cx0, cy0, r0 in ((mx - 11, my - 7, 6.5), (mx + 9, my + 5, 8.0),
                         (mx - 6, my + 17, 4.2), (mx + 15, my - 13, 3.8)):
        ellipse(img, cx0, cy0, r0, r0, outline=mix(ink, field, 0.35), width=0.55)
        arc(img, cx0, cy0, r0 * 0.7, 25, 155, mix(ink, field, 0.45), width=0.45, steps=14)

    # Cabinet, first.
    for fx in (222, 390):
        foot = [(fx, 840), (fx + 30, 840), (fx + 26, 853), (fx + 4, 853)]
        fill_poly(img, foot, wood)
        stroke(img, foot, ink, width=1.0, closed=True, cap=False)
    top = [(222, 730), (418, 730), (434, 748), (206, 748)]
    fill_poly(img, top, mix(wood, light, 0.2))
    hatch(img, top, mix(wood, ink, 0.35), spacing=4.5, angle=24, width=0.3)
    stroke(img, top, ink, width=1.5, closed=True, cap=False)
    front = [(208, 748), (432, 748), (432, 841), (208, 841)]
    fill_poly(img, front, wood)
    hatch(img, front, mix(wood, ink, 0.45), spacing=5.2, angle=88, width=0.32)
    stroke(img, front, ink, width=1.8, closed=True, cap=False)
    panel = [(226, 761), (414, 761), (414, 828), (226, 828)]
    fill_poly(img, panel, mix(wood, field, 0.18))
    stroke(img, panel, ink, width=1.1, closed=True, cap=False)
    inner = [(235, 769), (405, 769), (405, 820), (235, 820)]
    stroke(img, inner, mix(gold, ink, 0.25), width=0.6, closed=True, cap=False)
    for xx in (250, 390):
        ellipse(img, xx, 779, 4.2, 4.2, fill=gold, outline=ink, width=0.55)
    medallion = [(320, 776), (350, 793), (320, 812), (290, 793)]
    fill_poly(img, medallion, field)
    stroke(img, medallion, ink, width=0.85, closed=True, cap=False)
    star(img, 320, 793, 9.0, accent, points=8, inner=3.2, outline=ink)
    ellipse(img, 320, 793, 14, 14, outline=mix(gold, ink, 0.35), width=0.55)
    for xx in (236, 404):
        vline(img, xx, 754, 835, mix(gold, ink, 0.35), width=1.0)
    # crank
    stroke(img, [(432, 792), (464, 786), (465, 802), (477, 806)], ink, width=2.4,
           smooth=True)
    ellipse(img, 479, 807, 7.5, 7.5, fill=gold, outline=ink, width=0.8)

    # The horn, its neck tucked behind the record.
    horn_left = [(207, 451), (221, 499), (245, 546), (272, 598), (294, 648),
                 (304, 686), (304, 739)]
    horn_right = [(433, 451), (419, 499), (395, 546), (368, 598), (346, 648),
                  (336, 686), (336, 739)]
    horn_poly = horn_left + list(reversed(horn_right))
    horn_smooth = catmull(horn_left, 12) + list(reversed(catmull(horn_right, 12)))
    fill_poly(img, horn_smooth, mix(field, light, 0.28))
    hatch(img, horn_smooth, mix(accent2, ink, 0.18), spacing=5.0, angle=65, width=0.3)
    stroke(img, horn_smooth, ink, width=1.7, closed=True, cap=False)
    # fluting of the horn
    for k in range(1, 10):
        t = k / 10
        x0 = 217 + (321 - 217) * 0 + (207 + 20) + t * 226
        # starting points across the lower rim
        sx = 205 + t * 230
        sy = 466 + 15 * math.sin(math.pi * t)
        ex = 304 + t * 32
        ey = 690
        c1 = (sx * 0.55 + ex * 0.45, sy + (ey - sy) * 0.2)
        c2 = (sx * 0.30 + ex * 0.70, sy + (ey - sy) * 0.68)
        stroke(img, [(sx, sy), c1, c2, (ex, ey)], mix(accent2, ink, 0.35),
               width=0.75, smooth=True, cap=False)
    # bell rim.
    ellipse(img, 320, 440, 144, 44, fill=mix(accent2, gold, 0.38), outline=ink, width=2.0)
    ellipse(img, 320, 441, 132, 38, fill=darkmetal, outline=mix(gold, ink, 0.15), width=0.9)
    ellipse(img, 320, 443, 103, 27, fill=mix(accent2, ink, 0.55), outline=mix(accent2, light, 0.25), width=0.65)
    ellipse(img, 320, 445, 69, 17, fill=mix(pal["dark"], ink, 0.3), outline=mix(gold, ink, 0.35), width=0.55)
    ellipse(img, 320, 447, 37, 8, fill=ink)
    # rim beads
    for i in range(30):
        a = TAU * i / 30
        xx, yy = 320 + 138 * math.cos(a), 440 + 41 * math.sin(a)
        ellipse(img, xx, yy, 2.0, 2.0, fill=mix(gold, light, 0.2))
    # a few reflections inside the bell
    for a0, a1 in ((200, 236), (304, 340), (248, 292)):
        arc(img, 320, 442, 116, a0, a1, mix(field, gold, 0.35), width=0.65, steps=24)
    arc(img, 320, 442, 88, 118, 170, mix(gold, ink, 0.25), width=0.9, steps=20)
    # collar / neck
    collar = [(297, 686), (343, 686), (345, 700), (295, 700)]
    fill_poly(img, collar, mix(accent2, ink, 0.15))
    stroke(img, collar, ink, width=1.0, closed=True, cap=False)
    hline(img, 297, 343, 690, mix(gold, ink, 0.3), width=0.6)
    hline(img, 297, 343, 695, mix(gold, ink, 0.3), width=0.6)
    stroke(img, [(300, 700), (304, 734)], ink, width=2.2, smooth=True, cap=False)
    stroke(img, [(340, 700), (336, 734)], ink, width=2.2, smooth=True, cap=False)

    # record on top
    ellipse(img, 320, 728, 108, 22, fill=mix(ink, accent2, 0.28), outline=ink, width=1.6)
    for rr, ry in ((95, 18), (80, 15), (64, 11.5), (48, 8.5)):
        ellipse(img, 320, 727, rr, ry, outline=mix(pal["paper"], ink, 0.42), width=0.55)
    ellipse(img, 320, 727, 31, 7.5, fill=accent2, outline=ink, width=0.8)
    ellipse(img, 320, 727, 12, 3.0, fill=light, outline=ink, width=0.5)
    ellipse(img, 320, 727, 3.5, 1.4, fill=ink)
    # small tonearm and rest
    stroke(img, [(409, 714), (376, 721), (352, 727)], mix(gold, ink, 0.3), width=1.6,
           smooth=True)
    ellipse(img, 409, 714, 5.0, 4.0, fill=gold, outline=ink, width=0.7)
    ellipse(img, 351, 727, 4.8, 3.0, fill=gold, outline=ink, width=0.65)
    stroke(img, [(416, 714), (422, 735)], ink, width=1.2, cap=False)

    # Sound rings from the horn mouth.
    for rr, ds in ((166, 0.8), (182, 0.6), (199, 0.45)):
        dotted_arc(img, 320, 440, rr, 194, 248, faint, dot=ds, step=4.0)
        dotted_arc(img, 320, 440, rr, 292, 346, faint, dot=ds, step=4.0)

    # Floating musical notes.
    double_note(img, 132, 593, 1.02, ink, tilt=-9)
    note_shape(img, 487, 556, 1.05, ink, flag=True, tilt=-12)
    note_shape(img, 492, 624, 0.78, accent, flag=True, tilt=-10)
    note_shape(img, 206, 690, 0.66, accent, flag=False, tilt=-12)
    for x, y, r in ((136, 554, 2.0), (503, 588, 1.7), (174, 641, 1.4),
                    (462, 664, 1.5), (380, 565, 1.2), (258, 555, 1.1)):
        ellipse(img, x, y, r, r, fill=mix(accent2, ink, 0.15))

    # A musical staff at the foot, drawn as a quiet ornament.
    for k in range(5):
        base_y = 860 + k * 4.2
        pts = []
        for j in range(61):
            x = 158 + (482 - 158) * j / 60
            y = base_y + 1.7 * math.sin((x - 158) / 324 * TAU * 1.2 + 0.4)
            pts.append((x, y))
        stroke(img, pts, faint, width=0.48, cap=False)
    note_shape(img, 288, 866, 0.55, accent2, flag=True, tilt=-10)
    note_shape(img, 366, 862, 0.48, accent2, flag=False, tilt=-10)
    sparkle(img, 322, 890, 4.5, gold, outline=ink)


# ---------------------------------------------------------------------------
# Motif 10 — note: a pinned slip of paper, open book, quill and pressed sprigs
# ---------------------------------------------------------------------------

def small_blossom(img, cx, cy, r, pal):
    ink, accent, accent2, field = pal["ink"], pal["accent"], pal["accent2"], pal["field"]
    for k in range(5):
        a = math.radians(-90 + k * 72)
        px, py = cx + r * 0.62 * math.cos(a), cy + r * 0.62 * math.sin(a)
        pts = [(px + r * 0.45 * math.cos(a + 0.7), py + r * 0.45 * math.sin(a + 0.7)),
               (px + r * 0.76 * math.cos(a), py + r * 0.76 * math.sin(a)),
               (px + r * 0.45 * math.cos(a - 0.7), py + r * 0.45 * math.sin(a - 0.7))]
        shape(img, pts, fill=mix(field, pal["light"], 0.3), outline=ink, width=0.45,
              smooth=True)
    ellipse(img, cx, cy, r * 0.32, r * 0.32, fill=accent2, outline=ink, width=0.55)
    ellipse(img, cx, cy, r * 0.10, r * 0.10, fill=pal["light"])


def motif_note(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]

    # quiet halo
    for rr, dot in ((246, 0.75), (260, 0.5)):
        dotted_arc(img, 320, 575, rr, 0, 360, faint, dot=dot, step=4.4)
    for a in range(0, 360, 6):
        ar = math.radians(a)
        stroke(img, [(320 + 270 * math.cos(ar), 575 + 270 * math.sin(ar)),
                     (320 + 280 * math.cos(ar), 575 + 280 * math.sin(ar))],
               faint, width=0.4, cap=False)
    # small constellation-like marks
    for x, y, r in ((138, 392, 4.0), (511, 407, 4.5), (155, 700, 3.0),
                    (497, 685, 3.4), (110, 472, 2.6), (534, 474, 2.4)):
        sparkle(img, x, y, r, gold, outline=ink)
    for x, y, r in ((178, 433, 1.2), (462, 426, 1.0), (130, 712, 1.3),
                    (516, 662, 1.1), (207, 318, 0.9), (450, 311, 1.0)):
        ellipse(img, x, y, r, r, fill=mix(accent2, ink, 0.15))

    # book cover under the pages
    cover = [(118, 726), (297, 694), (320, 705), (343, 694), (522, 726),
             (506, 853), (336, 850), (320, 841), (304, 850), (134, 853)]
    fill_poly(img, cover, mix(accent2, ink, 0.38))
    stroke(img, cover, ink, width=1.8, closed=True, cap=False)
    # book block thickness
    for i, off in enumerate((3, 6, 9)):
        stroke(img, [(132 - off * 0.2, 728 + off), (146 + off * 0.3, 822 + off),
                     (296 + off * 0.2, 846 + off), (318, 836 + off)],
               mix(accents := accent, ink, 0.55 - off * 0.05), width=0.55,
               smooth=True, cap=False)
        stroke(img, [(508 + off * 0.2, 728 + off), (494 - off * 0.3, 822 + off),
                     (344 - off * 0.2, 846 + off), (322, 836 + off)],
               mix(accent, ink, 0.55 - off * 0.05), width=0.55,
               smooth=True, cap=False)
    # pages
    left_page = [(136, 724), (292, 697), (316, 710), (316, 823), (296, 837),
                 (148, 819)]
    right_page = [(504, 724), (348, 697), (324, 710), (324, 823), (344, 837),
                  (492, 819)]
    for page, flip in ((left_page, 1), (right_page, -1)):
        fill_poly(img, page, light)
        stroke(img, page, ink, width=1.2, closed=True, cap=False)
    # book hatching along the gutter and edges
    for i in range(3):
        x = 303 - i * 7
        stroke(img, [(x, 709 + i * 2), (x - 2, 835 - i * 1.5)], mix(soft, ink, 0.15),
               width=0.55, cap=False)
        x = 337 + i * 7
        stroke(img, [(x, 709 + i * 2), (x + 2, 835 - i * 1.5)], mix(soft, ink, 0.15),
               width=0.55, cap=False)
    # page rules that follow the perspective of each page
    for k in range(3):
        t = k / 2
        stroke(img, [(l := 162 + t * 24, 745 + t * 3),
                     (293 - t * 5, 724 + t * 4), (309, 736 + t * 4)],
               mix(field, ink, 0.35), width=0.45, smooth=True, cap=False)
        stroke(img, [(478 - t * 24, 745 + t * 3), (347 + t * 5, 724 + t * 4),
                     (331, 736 + t * 4)], mix(field, ink, 0.35), width=0.45,
               smooth=True, cap=False)
    # bookmark ribbon
    ribbon = [(315, 832), (326, 833), (347, 874), (337, 866), (326, 878)]
    fill_poly(img, ribbon, accent2)
    stroke(img, ribbon, ink, width=0.8, closed=True, cap=False)
    hline(img, 318, 330, 835, mix(gold, ink, 0.3), width=0.45)

    # pressed sprigs on the left page
    sprig(img, (177, 799), -74, 176, pal, leaves=6, leaf_size=18,
          stem_color=mix(accent2, ink, 0.35),
          leaf_fill=mix(accent, pal["paper"], 0.50), flip=1)
    sprig(img, (214, 796), -108, 140, pal, leaves=5, leaf_size=15,
          stem_color=mix(accent2, ink, 0.4),
          leaf_fill=mix(accent, field, 0.42), flip=-1)
    small_blossom(img, 183, 623, 13, pal)
    small_blossom(img, 228, 641, 9, pal)
    # a few loose leaves, pressed flat
    for bx, by, tx, ty in ((151, 750, 136, 731), (199, 702, 210, 686),
                            (146, 698, 160, 681), (238, 716, 250, 701)):
        leaf(img, (bx, by), (tx, ty), 5.0, mix(accent, field, 0.38), ink,
             hatchc=mix(accent, ink, 0.3), curve=0.08)

    # the pinned note.  Its bottom edge is deliberately torn.
    note = [(262, 492), (417, 492), (419, 510), (417, 700), (406, 711),
            (397, 704), (389, 716), (376, 708), (366, 719), (354, 710),
            (342, 722), (331, 713), (320, 724), (309, 714), (297, 724),
            (286, 714), (274, 722), (265, 712), (254, 716), (252, 703),
            (256, 510)]
    shadow = [(x + 7, y + 9) for x, y in note]
    fill_poly(img, shadow, mix(pal["paper"], pal["dark"], 0.3))
    fill_poly(img, note, light)
    hatch(img, catmull(note, 12, closed=True), mix(light, field, 0.55),
          spacing=6.2, angle=65, width=0.22)
    stroke(img, note, ink, width=1.25, closed=True, cap=False)
    # folded top-right corner
    fold = [(400, 492), (417, 492), (419, 510), (401, 508)]
    fill_poly(img, fold, field)
    stroke(img, fold, ink, width=0.85, closed=True, cap=False)
    stroke(img, [(401, 508), (402, 493)], mix(ink, field, 0.3), width=0.55, cap=False)
    # an inner border, deliberately imperfect
    inner_note = [(269, 501), (411, 501), (411, 512), (410, 698),
                  (396, 694), (382, 702), (365, 695), (350, 704), (335, 697),
                  (320, 705), (305, 698), (290, 706), (276, 698), (267, 702),
                  (263, 687), (268, 611)]
    stroke(img, inner_note, mix(accent2, ink, 0.20), width=0.65, smooth=True,
           closed=True, cap=False)
    for x, y in ((267, 503), (407, 503), (264, 696)):
        ellipse(img, x, y, 2.4, 2.4, fill=accent2, outline=ink, width=0.45)
    # faux handwriting
    draw_textless_lines(img, (283), 396, 552, 646, 5, mix(ink, accent, 0.25),
                        width=0.85, slant=0.02)
    # a tiny star and underlined flourish, still no readable text
    sparkle(img, 372, 666, 6.0, accent2, outline=ink)
    stroke(img, [(286, 677), (350, 675), (408, 680)], mix(accent2, ink, 0.2),
           width=0.8, smooth=True, cap=False)
    # wax seal
    sx, sy = 320, 687
    seal = []
    for i in range(22):
        rr = 17.0 if i % 2 == 0 else 14.5
        a = TAU * i / 22
        seal.append((sx + rr * math.cos(a), sy + rr * math.sin(a)))
    fill_poly(img, seal, accent2)
    hatch(img, seal, mix(accent2, ink, 0.4), spacing=3.0, angle=45, width=0.3)
    stroke(img, seal, ink, width=0.95, closed=True, cap=False)
    ellipse(img, sx, sy, 9.5, 9.5, fill=mix(accent2, light, 0.22), outline=ink, width=0.6)
    star(img, sx, sy, 7.5, pal["light"], points=8, inner=2.6, outline=ink)
    # paperclip
    clip_outer = [(283, 511), (278, 491), (286, 482), (299, 484), (303, 501),
                  (301, 516)]
    clip_inner = [(287, 510), (284, 493), (289, 487), (295, 489), (297, 502),
                  (296, 511)]
    stroke(img, clip_outer, gold, width=2.0, smooth=True)
    stroke(img, clip_inner, gold, width=1.0, smooth=True)
    stroke(img, clip_outer, mix(gold, ink, 0.35), width=0.4, smooth=True, cap=False)

    # quill: feather on the right, with its nib resting over the book
    nib_base = (413, 744)
    feather(img, (436, 682), (479, 540), (540, 354), 17, field, ink,
            mix(field, ink, 0.28), accent2)
    shaft = [(436, 682), (422, 712), (411, 745)]
    stroke(img, shaft, accent2, width=1.6, smooth=True)
    stroke(img, [(413, 744), (406, 762), (410, 752), (404, 754)], ink,
           width=0.9, smooth=True)
    ellipse(img, 406, 757, 2.2, 4.2, fill=ink)
    # little ink sparkle at the nib
    for x, y, r in ((390, 781, 1.2), (403, 789, 0.9), (379, 770, 0.8)):
        ellipse(img, x, y, r, r, fill=ink)

    flourish(img, 320, 893, 90, pal, curl=13)


# ---------------------------------------------------------------------------
# Motif 11 — New Year's Eve: fireworks and two clinking glasses
# ---------------------------------------------------------------------------

def firework(img, cx, cy, r, pal, rng, rays=17, primary=None, secondary=None,
             style=0):
    ink, accent2, gold = pal["ink"], pal["accent2"], pal["gold"]
    primary = primary or pal["accent"]
    secondary = secondary or accent2
    for i in range(rays):
        a = TAU * i / rays + rng.uniform(-0.035, 0.035)
        dx, dy = math.cos(a), math.sin(a)
        length = r * (0.86 + 0.14 * math.sin(i * 1.7 + style))
        # dashed trail
        t = 0.18
        while t < 0.92:
            seg = rng.uniform(0.035, 0.075)
            x0, y0 = cx + dx * length * t, cy + dy * length * t
            x1, y1 = cx + dx * length * min(0.94, t + seg), cy + dy * length * min(0.94, t + seg)
            if t > 0.32:
                stroke(img, [(x0, y0), (x1, y1)], primary if i % 3 == 0 else secondary,
                       width=0.6, cap=False)
            t += seg + rng.uniform(0.025, 0.050)
        # a little ember at the outer end
        tipx, tipy = cx + dx * length, cy + dy * length
        if i % 3 == 0:
            sparkle(img, tipx, tipy, rng.uniform(3.4, 5.4), gold, outline=ink)
        else:
            ellipse(img, tipx, tipy, 1.7, 1.7, fill=secondary)
        # short inner ray
        if i % 2 == 0:
            x0, y0 = cx + dx * r * 0.12, cy + dy * r * 0.12
            x1, y1 = cx + dx * r * 0.26, cy + dy * r * 0.26
            stroke(img, [(x0, y0), (x1, y1)], mix(primary, ink, 0.12), width=0.6,
                   cap=False)
    # dotted inner ring and small residual sparks
    for rr, k in ((r * 0.36, 28), (r * 0.56, 36)):
        dotted_arc(img, cx, cy, rr, 0, 360, mix(secondary, ink, 0.2), dot=0.75,
                   step=(TAU * rr / k))
    for i in range(9):
        a = rng.uniform(0, TAU)
        rr = r * rng.uniform(0.50, 1.08)
        ellipse(img, cx + rr * math.cos(a), cy + rr * math.sin(a), 1.1, 1.1,
                fill=accent2)


def coupe_glass(img, pal, base_x, base_y, angle):
    """A tilted champagne coupe. Local coordinates have the foot centre at 0,0."""
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    field, light = pal["field"], pal["light"]

    def T(pts):
        return [(base_x + x, base_y + y) for x, y in rotate_pts(pts, 0, 0, angle)]

    def draw_shape(pts, fillc=None, outline=None, width=1.2, close=True):
        q = T(pts)
        if fillc is not None:
            fill_poly(img, q, fillc)
        if outline is not None:
            stroke(img, q, outline, width=width, closed=close, cap=False)

    # foot
    foot = [(x, y) for x, y in circle_pts(0, 0, 63, 36, 12)]
    draw_shape(foot, mix(field, light, 0.5), ink, 1.2)
    hatch(img, T(foot), mix(field, ink, 0.22), spacing=4.5, angle=18, width=0.28)
    draw_shape(foot, outline=ink, width=1.2)
    ellipse_pts = [(x, y) for x, y in circle_pts(0, -3, 47, 30, 7)]
    draw_shape(ellipse_pts, outline=mix(accent2, ink, 0.3), width=0.55)

    # stem with a knop
    stem = [(-5, -7), (5, -7), (3.3, -72), (6.2, -84), (4.2, -143),
            (-4.2, -143), (-6.2, -84), (-3.3, -72)]
    draw_shape(stem, mix(field, light, 0.45), ink, 0.95)
    draw_shape([(x, y) for x, y in circle_pts(0, -83, 10, 20, 4.2)],
               mix(accent2, light, 0.2), ink, 0.8)
    draw_shape([(x, y) for x, y in circle_pts(0, -66, 4.6, 18, 2.2)],
               accent2, ink, 0.6)

    # bowl silhouette, filled pale glass
    bowl = [(-64, -205), (-60, -187), (-48, -170), (-28, -158), (0, -152),
            (28, -158), (48, -170), (60, -187), (64, -205)]
    # close the bowl along the rim line
    draw_shape(bowl + [(64, -207), (-64, -207)],
               mix(light, field, 0.25), ink, 1.6, close=True)
    # liquid inside
    liquid = [(-52, -199), (52, -199), (45, -181), (26, -169), (0, -162),
              (-26, -169), (-45, -181)]
    draw_shape(liquid, mix(accent2, light, 0.18), mix(accent2, ink, 0.25), 0.65)
    hatch(img, T(liquid), mix(accent2, ink, 0.28), spacing=4.4, angle=15, width=0.28)
    # liquid surface
    draw_shape([(x, y) for x, y in circle_pts(0, -199, 52, 36, 7.2)],
               mix(accent2, light, 0.42), mix(accent2, ink, 0.3), 0.55)
    # rim
    rim = [(x, y) for x, y in circle_pts(0, -204, 63, 40, 12)]
    draw_shape(rim, mix(light, field, 0.2), ink, 1.6)
    draw_shape([(x, y) for x, y in circle_pts(0, -204, 54, 34, 8.2)],
               outline=mix(accent2, ink, 0.35), width=0.55)
    # glass highlights
    draw_shape([(-49, -192), (-40, -177), (-24, -164)], outline=mix(light, (255, 255, 245), 0.65),
               width=2.0, close=False)
    draw_shape([(45, -190), (37, -173), (20, -162)], outline=mix(field, ink, 0.22),
               width=0.9, close=False)
    # etched diamonds around the bowl
    for x, y, r in ((-29, -185, 4.2), (0, -193, 4.5), (29, -185, 4.2),
                    (-17, -169, 3.0), (17, -169, 3.0)):
        d = [(x, y - r), (x + r, y), (x, y + r), (x - r, y)]
        draw_shape(d, outline=mix(accent2, ink, 0.2), width=0.55)
    # bubbles rising in the glass
    for x, y, r in ((-40, -182, 2.0), (-27, -172, 1.4), (35, -180, 1.7),
                    (22, -168, 1.2)):
        draw_shape([(x + r * math.cos(TAU * i / 16), y + r * math.sin(TAU * i / 16))
                    for i in range(16)], fillc=None, outline=mix(accent2, ink, 0.25),
                   width=0.45)


def motif_newyear(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]

    # starry dusk guides
    for rr, ds in ((236, 0.75), (252, 0.5)):
        dotted_arc(img, 320, 545, rr, 192, 348, faint, dot=ds, step=4.3)
    for a in range(195, 345, 8):
        ar = math.radians(a)
        stroke(img, [(320 + 260 * math.cos(ar), 545 + 260 * math.sin(ar)),
                     (320 + 270 * math.cos(ar), 545 + 270 * math.sin(ar))],
               faint, width=0.38, cap=False)

    # three fireworks in the upper air
    firework(img, 320, 357, 82, pal, rng, rays=15, primary=accent, secondary=gold, style=1)
    firework(img, 202, 421, 94, pal, rng, rays=19, primary=gold, secondary=accent, style=2)
    firework(img, 439, 408, 98, pal, rng, rays=20, primary=accent, secondary=accent2, style=3)
    for x, y, r in ((137, 340, 2.0), (506, 338, 2.5), (258, 305, 1.7),
                    (393, 303, 1.6), (119, 510, 1.5), (523, 505, 1.7)):
        sparkle(img, x, y, r, gold, outline=ink)
    for x, y, r in ((161, 371, 1.2), (473, 353, 1.3), (362, 280, 1.0),
                    (247, 469, 1.1), (396, 492, 1.0), (511, 439, 1.1)):
        ellipse(img, x, y, r, r, fill=mix(accent, field, 0.5))

    # falling confetti / sequins
    for i in range(34):
        x = rng.uniform(116, 524)
        y = rng.uniform(330, 800)
        if 205 < x < 435 and y > 545:
            continue
        if i % 3 == 0:
            d = [(x, y - 3.2), (x + 3.5, y), (x, y + 3.2), (x - 3.5, y)]
            fill_poly(img, d, accent2 if i % 2 else accent)
        elif i % 4 == 0:
            star(img, x, y, 3.8, gold, points=4, inner=1.3, outline=ink)
        else:
            ellipse(img, x, y, 1.4, 1.4, fill=mix(accent, ink, 0.2))

    # streamers curling in from the upper corners
    stream_l = [(128, 300), (113, 340), (122, 382), (141, 420), (132, 459),
                (117, 448), (123, 424)]
    stream_r = [(512, 300), (527, 340), (518, 382), (499, 420), (508, 459),
                (523, 448), (517, 424)]
    for pts in (stream_l, stream_r):
        stroke(img, pts, accent2, width=2.2, smooth=True)
        stroke(img, [(x + 2, y + 2) for x, y in pts], mix(accent2, ink, 0.25),
               width=0.6, smooth=True, cap=False)

    # two champagne coupes, leaning in for the clink
    coupe_glass(img, pal, 214, 795, 14)
    coupe_glass(img, pal, 426, 795, -14)

    # clink star, bubbles and glints
    sparkle(img, 320, 575, 15.0, gold, outline=ink)
    sparkle(img, 320, 575, 24.0, mix(gold, light, 0.2), outline=ink)
    for a in range(0, 360, 45):
        ar = math.radians(a)
        stroke(img, [(320 + 30 * math.cos(ar), 575 + 30 * math.sin(ar)),
                     (320 + 42 * math.cos(ar), 575 + 42 * math.sin(ar))],
               mix(accent2, ink, 0.15), width=0.8, cap=False)
    for x, y, r in ((300, 538, 3.2), (327, 523, 2.1), (344, 548, 2.6),
                    (283, 562, 1.7), (358, 560, 1.9), (312, 503, 1.3)):
        ellipse(img, x, y, r, r, outline=mix(accent2, ink, 0.35), width=0.55)
        ellipse(img, x - r * 0.3, y - r * 0.3, r * 0.25, r * 0.25, fill=light)
    # small sparkles on the glass
    sparkle(img, 244, 616, 4.6, gold, outline=ink)
    sparkle(img, 395, 622, 3.8, gold, outline=ink)
    sparkle(img, 279, 665, 2.8, mix(gold, accent, 0.3))
    sparkle(img, 365, 650, 2.6, mix(gold, accent, 0.3))

    # three little floating stars and a ground dust
    for x, y, r in ((232, 728, 2.0), (410, 721, 1.8), (320, 715, 1.5)):
        star(img, x, y, r * 2.2, gold, points=4, inner=r * 0.7, outline=ink)
    for x, y, r in ((268, 843, 1.2), (343, 849, 1.1), (386, 839, 1.0),
                    (214, 837, 0.8), (438, 836, 0.9)):
        ellipse(img, x, y, r, r, fill=mix(accent, ink, 0.2))

    flourish(img, 320, 888, 94, pal, curl=14)


# ---------------------------------------------------------------------------
# Motif 12 — first snow: a large ice crystal above a tiny wintry hamlet
# ---------------------------------------------------------------------------

def snow_bar(img, p0, p1, w0, w1, fillc, ink, hatchc, outline_w=0.8):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    ln = math.hypot(dx, dy) or 1.0
    px, py = -dy / ln, dx / ln
    pts = [(p0[0] + px * w0, p0[1] + py * w0),
           (p1[0] + px * w1, p1[1] + py * w1),
           (p1[0] - px * w1, p1[1] - py * w1),
           (p0[0] - px * w0, p0[1] - py * w0)]
    fill_poly(img, pts, fillc)
    hatch(img, pts, hatchc, spacing=4.6, angle=42, width=0.27)
    stroke(img, pts, ink, width=outline_w, closed=True, cap=False)


def motif_snow(img, pal, rng):
    ink, accent, accent2, gold = pal["ink"], pal["accent"], pal["accent2"], pal["gold"]
    soft = mix(pal["paper"], ink, 0.5)
    faint = mix(pal["paper"], ink, 0.28)
    field, light = pal["field"], pal["light"]
    ice = (250, 247, 238)

    cx, cy, R = 320, 500, 184

    # chart rings and ticks around the crystal
    for rr, ds in ((205, 0.85), (220, 0.55)):
        dotted_arc(img, cx, cy, rr, 0, 360, faint, dot=ds, step=3.8)
    ticks(img, cx, cy, 196, 205, 72, mix(pal["paper"], ink, 0.42), width=0.38)
    for a in range(0, 360, 5):
        ar = math.radians(a)
        r1 = 236 if a % 15 else 246
        stroke(img, [(cx + 224 * math.cos(ar), cy + 224 * math.sin(ar)),
                     (cx + r1 * math.cos(ar), cy + r1 * math.sin(ar))],
               faint, width=0.4, cap=False)
    for a in (-90, -30, 30, 90, 150, 210):
        ar = math.radians(a)
        dotted_line(img, (cx + (R + 15) * math.cos(ar), cy + (R + 15) * math.sin(ar)),
                    (cx + 270 * math.cos(ar), cy + 270 * math.sin(ar)),
                    faint, dot=0.8, gap=6.0)
        star(img, cx + 232 * math.cos(ar), cy + 232 * math.sin(ar), 5.0, gold,
             points=4, inner=1.6, outline=ink)

    # background snow
    for i in range(58):
        x = rng.uniform(94, 546)
        y = rng.uniform(280, 720)
        r = rng.uniform(0.9, 2.0)
        ellipse(img, x, y, r, r, fill=mix(light, (255, 255, 250), 0.35),
                outline=mix(accent, ink, 0.2), width=0.35)
    for sx, sy, sr in ((132, 392, 17), (515, 372, 21), (121, 626, 14),
                       (525, 643, 18), (156, 300, 9), (488, 292, 10)):
        snow_crystal(img, sx, sy, sr, mix(accent, ink, 0.25), width=0.62)

    # the great snow crystal
    branch_levels = [(0.32, 0.34, 3.6), (0.50, 0.29, 3.2),
                     (0.66, 0.23, 2.7), (0.81, 0.16, 2.2)]
    for k in range(6):
        a = math.radians(-90 + k * 60)
        dx, dy = math.cos(a), math.sin(a)
        end = (cx + R * dx, cy + R * dy)
        for t, ll, bw in branch_levels:
            bx, by = cx + R * t * dx, cy + R * t * dy
            for s in (-1, 1):
                ba = a + s * math.radians(57)
                bl = R * ll
                qx, qy = bx + bl * math.cos(ba), by + bl * math.sin(ba)
                snow_bar(img, (bx, by), (qx, qy), bw, 1.1, ice, ink,
                         mix(accent, light, 0.45), outline_w=0.72)
                # fine twigs on each side branch
                for tt in (0.45, 0.68):
                    tx, ty = bx + (qx - bx) * tt, by + (qy - by) * tt
                    for ss in (-1, 1):
                        ta = ba + ss * math.radians(55)
                        tl = bl * (0.30 if tt < 0.5 else 0.20)
                        snow_bar(img, (tx, ty),
                                 (tx + tl * math.cos(ta), ty + tl * math.sin(ta)),
                                 1.4, 0.7, ice, ink, mix(accent, light, 0.5),
                                 outline_w=0.55)
                # bead at each branch joint
                ellipse(img, bx, by, 3.1, 3.1, fill=accent2, outline=ink, width=0.55)
        snow_bar(img, (cx, cy), end, 5.8, 2.1, ice, ink, mix(accent, light, 0.42),
                 outline_w=0.95)
        # arrowhead-like terminal diamond
        dpx, dpy = cx + (R + 5) * dx, cy + (R + 5) * dy
        tip = [(dpx + 14 * dx, dpy + 14 * dy),
               (dpx + 9 * math.cos(a + 1.57), dpy + 9 * math.sin(a + 1.57)),
               (dpx - 6 * dx, dpy - 6 * dy),
               (dpx + 9 * math.cos(a - 1.57), dpy + 9 * math.sin(a - 1.57))]
        fill_poly(img, tip, gold)
        stroke(img, tip, ink, width=0.8, closed=True, cap=False)
        sparkle(img, dpx + 22 * dx, dpy + 22 * dy, 4.5, gold, outline=ink)

    # hub
    ellipse(img, cx, cy, 39, 39, fill=light, outline=ink, width=1.5)
    hexagon = [(cx + 31 * math.cos(math.radians(-90 + k * 60)),
                cy + 31 * math.sin(math.radians(-90 + k * 60))) for k in range(6)]
    fill_poly(img, hexagon, field)
    hatch(img, hexagon, mix(accent, ink, 0.2), spacing=4.6, angle=60, width=0.28)
    stroke(img, hexagon, ink, width=1.0, closed=True, cap=False)
    for k in range(6):
        a = math.radians(-90 + k * 60)
        stroke(img, [(cx + 13 * math.cos(a), cy + 13 * math.sin(a)),
                     (cx + 30 * math.cos(a), cy + 30 * math.sin(a))],
               mix(ink, accent, 0.3), width=0.65, cap=False)
    ellipse(img, cx, cy, 15, 15, fill=accent, outline=ink, width=0.8)
    ellipse(img, cx, cy, 10, 10, fill=mix(accent, light, 0.35), outline=ink, width=0.55)
    star(img, cx, cy, 8.0, light, points=6, inner=2.8, outline=ink)
    for k in range(6):
        a = math.radians(-60 + k * 60)
        ellipse(img, cx + 24 * math.cos(a), cy + 24 * math.sin(a), 2.2, 2.2,
                fill=gold, outline=ink, width=0.45)

    # ---- the little snow landscape ----
    back_hill = [(86, 797), (122, 775), (158, 778), (194, 790), (232, 778),
                 (270, 789), (306, 781), (342, 791), (380, 779), (418, 783),
                 (456, 772), (494, 779), (526, 785), (554, 797), (554, 862),
                 (86, 862)]
    fill_poly(img, back_hill, mix(field, light, 0.3))
    hatch(img, back_hill, mix(field, accent, 0.28), spacing=6.0, angle=8, width=0.25)
    stroke(img, back_hill[:14], mix(ink, field, 0.35), width=1.2, smooth=True, cap=False)

    # sky behind the hills (soft far snow bank)
    for x, y, r in ((110, 752, 1.2), (170, 746, 0.9), (250, 752, 1.1),
                    (318, 744, 0.8), (382, 748, 1.0), (512, 752, 1.2)):
        ellipse(img, x, y, r, r, fill=mix(light, accent, 0.45))

    # cottage
    cx0, cy0 = 442, 782
    body = [(423, 770), (489, 770), (489, 809), (423, 809)]
    fill_poly(img, body, mix(accent2, field, 0.40))
    hatch(img, body, mix(accent2, ink, 0.25), spacing=4.8, angle=88, width=0.28)
    stroke(img, body, ink, width=1.1, closed=True, cap=False)
    roof = [(411, 775), (456, 742), (501, 775)]
    fill_poly(img, roof, light)
    hatch(img, roof, mix(accent, light, 0.5), spacing=4.4, angle=32, width=0.26)
    stroke(img, roof, ink, width=1.3, closed=True, cap=False)
    # snow-laden ridge and overhang
    snow_ridge = [(413, 772), (443, 755), (456, 746), (469, 756), (499, 772),
                  (494, 779), (467, 764), (456, 757), (445, 765), (417, 778)]
    fill_poly(img, snow_ridge, ice)
    stroke(img, snow_ridge, ink, width=0.75, smooth=True, closed=True, cap=False)
    # chimney and smoke
    chimney = [(470, 735), (482, 735), (482, 759), (470, 759)]
    fill_poly(img, chimney, mix(accent2, ink, 0.35))
    stroke(img, chimney, ink, width=0.9, closed=True, cap=False)
    for sx, sy, sr in ((478, 726, 4.5), (484, 716, 5.6), (478, 704, 4.0),
                       (485, 694, 3.0)):
        ellipse(img, sx, sy, sr, sr * 0.85, fill=mix(light, field, 0.35), outline=ink,
                width=0.55)
    # lit window
    window = [(432, 781), (450, 781), (450, 798), (432, 798)]
    fill_poly(img, window, mix(accent2, gold, 0.5))
    hatch(img, window, mix(gold, ink, 0.22), spacing=3.6, angle=50, width=0.25)
    stroke(img, window, ink, width=0.85, closed=True, cap=False)
    stroke(img, [(441, 781), (441, 798)], ink, width=0.55)
    stroke(img, [(432, 789), (450, 789)], ink, width=0.55)
    for a in (155, 172, 190):
        ar = math.radians(a)
        stroke(img, [(441 + 12 * math.cos(ar), 789 + 12 * math.sin(ar)),
                     (441 + 20 * math.cos(ar), 789 + 20 * math.sin(ar))],
               mix(gold, ink, 0.2), width=0.45, cap=False)
    # door
    door = [(462, 781), (478, 781), (478, 808), (462, 808)]
    fill_poly(img, door, mix(accent2, ink, 0.3))
    stroke(img, door, ink, width=0.85, closed=True, cap=False)
    ellipse(img, 474, 795, 1.4, 1.4, fill=gold)

    # fir trees
    tree_fir(img, 126, 817, 84, pal, fill=mix(ink, accent2, 0.4), snow=True)
    tree_fir(img, 160, 821, 63, pal, fill=mix(ink, accent2, 0.45), snow=True)
    tree_fir(img, 106, 824, 52, pal, fill=mix(ink, accent2, 0.35), snow=True)
    tree_fir(img, 526, 818, 72, pal, fill=mix(ink, accent2, 0.42), snow=True)
    tree_fir(img, 551, 825, 40, pal, fill=mix(ink, accent2, 0.38), snow=True)
    tree_fir(img, 386, 815, 46, pal, fill=mix(ink, accent2, 0.42), snow=True)

    # near snow drifts (cover tree feet and the cottage base)
    left_drift = [(86, 815), (118, 801), (162, 803), (204, 819), (236, 847),
                  (242, 860), (86, 860)]
    middle_drift = [(228, 844), (268, 827), (304, 832), (334, 840), (362, 853),
                    (377, 861), (224, 861)]
    right_drift = [(346, 833), (386, 815), (431, 811), (477, 820), (517, 838),
                   (554, 859), (345, 859)]
    for drift in (left_drift, middle_drift, right_drift):
        shape(img, drift, fill=light, outline=ink, width=1.2, smooth=True)
        hatch(img, catmull(drift, 14, closed=True), mix(accent, field, 0.45),
              spacing=5.0, angle=6, width=0.25)
        # little sparkling snow flecks
        for x in range(104, 540, 31):
            if 108 < x < 530 and 832 < x < 860:
                ellipse(img, x + (x // 7) % 9, 843 + (x // 11) % 10, 0.9, 0.9,
                        fill=mix(accent, ink, 0.25))

    # footprints from the cottage toward the viewer
    trail = [(474, 814), (462, 821), (449, 827), (435, 833), (421, 839),
             (406, 844), (392, 849), (378, 853), (365, 856)]
    for i, (fx, fy) in enumerate(trail):
        s = 2.0 + i * 0.17
        for side in (-1, 1):
            ellipse(img, fx + side * s * 1.8, fy + (side * s * 0.8), s, s * 0.62,
                    fill=mix(accent, ink, 0.2), outline=mix(light, ink, 0.35), width=0.4)
    # foreground snow base line
    hline(img, 90, 550, 863, mix(ink, field, 0.3), width=0.85)
    for x in range(120, 530, 34):
        stroke(img, [(x, 867), (x + 9, 875)], faint, width=0.4, cap=False)

    # tiny finishing stars
    for x, y, r in ((170, 880, 2.0), (470, 880, 1.8), (320, 887, 2.2)):
        star(img, x, y, r * 2.2, gold, points=4, inner=r * 0.7, outline=ink)


# ---------------------------------------------------------------------------
# Registry / CLI
# ---------------------------------------------------------------------------

MOTIFS = {
    "first": motif_first,
    "rain": motif_rain,
    "sea": motif_sea,
    "bookshop": motif_bookshop,
    "sunset": motif_sunset,
    "station": motif_station,
    "birthday": motif_birthday,
    "milk": motif_milk,
    "song": motif_song,
    "note": motif_note,
    "newyear": motif_newyear,
    "snow": motif_snow,
}

ORDER = list(MOTIFS.keys())


def build_cover(memory_id):
    pal = PALETTES[memory_id]
    seed = pal["seed"]
    canvas = make_canvas(pal, seed)
    draw_frame(canvas, pal, seed)
    corner_marks(canvas, pal)
    MOTIFS[memory_id](canvas, pal, random.Random(seed))
    final = finalize(canvas, seed)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"memory-{memory_id}.jpg"
    final.save(path, "JPEG", quality=88, optimize=True, progressive=True, subsampling=1)
    return path


def make_contact_sheet(memory_ids):
    """Optional review sheet (not used by the site)."""
    cols, rows = 4, 3
    tw, th = 320, 480
    gap = 16
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * gap,
                              rows * th + (rows + 1) * gap),
                      (30, 28, 24))
    for i, memory_id in enumerate(memory_ids):
        path = OUT_DIR / f"memory-{memory_id}.jpg"
        if not path.exists():
            continue
        im = Image.open(path).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        x = gap + (i % cols) * (tw + gap)
        y = gap + (i // cols) * (th + gap)
        sheet.paste(im, (x, y))
    preview_dir = ROOT / "scripts" / "_preview"
    preview_dir.mkdir(parents=True, exist_ok=True)
    path = preview_dir / "memory-covers-contact-sheet.jpg"
    sheet.save(path, "JPEG", quality=88, optimize=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="",
                        help="comma separated ids to render, e.g. first,rain,sea")
    parser.add_argument("--sheet", action="store_true",
                        help="also write a review contact sheet to scripts/_preview/")
    args = parser.parse_args()

    ids = ORDER
    if args.only:
        wanted = [part.strip() for part in args.only.split(",") if part.strip()]
        missing = [part for part in wanted if part not in MOTIFS]
        if missing:
            parser.error("unknown memory id(s): " + ", ".join(missing))
        ids = wanted

    for memory_id in ids:
        path = build_cover(memory_id)
        print(f"{path}  {path.stat().st_size / 1024:.0f} KB")

    if args.sheet:
        sheet = make_contact_sheet(ids)
        print(f"contact sheet: {sheet}")


if __name__ == "__main__":
    main()
