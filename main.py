#!/usr/bin/env python3
"""Eight Arms, One Ramen Pot.

A pure-stdlib program that paints one square illustration: a focused
octopus chef in a headband running a busy ramen kitchen, all eight arms
working at once across a warm, lamplit counter.  The picture is drawn
with a tiny anti-aliased rasteriser written for this entry and encoded
as a PNG with zlib, so it runs anywhere Python 3 does.
"""

import math
import os
import struct
import sys
import zlib

W = 1024
H = 1024

# Framebuffer: rows of RGB bytes.
FB = [bytearray(W * 3) for _ in range(H)]


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def blend(x, y, color, alpha):
    """Alpha-blend one pixel; alpha is 0..1."""
    if alpha <= 0.0 or x < 0 or x >= W or y < 0 or y >= H:
        return
    if alpha >= 1.0:
        row = FB[y]
        i = x * 3
        row[i] = color[0]
        row[i + 1] = color[1]
        row[i + 2] = color[2]
        return
    row = FB[y]
    i = x * 3
    inv = 1.0 - alpha
    row[i] = int(color[0] * alpha + row[i] * inv)
    row[i + 1] = int(color[1] * alpha + row[i + 1] * inv)
    row[i + 2] = int(color[2] * alpha + row[i + 2] * inv)


def shade(color, f):
    """Scale a colour toward black (f<1) or white (f>1)."""
    if f <= 1.0:
        return (int(color[0] * f), int(color[1] * f), int(color[2] * f))
    t = f - 1.0
    return (
        int(color[0] + (255 - color[0]) * t),
        int(color[1] + (255 - color[1]) * t),
        int(color[2] + (255 - color[2]) * t),
    )


def vgradient(top, bottom):
    for y in range(H):
        t = y / (H - 1)
        c = (
            int(top[0] + (bottom[0] - top[0]) * t),
            int(top[1] + (bottom[1] - top[1]) * t),
            int(top[2] + (bottom[2] - top[2]) * t),
        )
        FB[y][:] = bytes(c) * W


def ellipse(cx, cy, rx, ry, color, alpha=1.0, soft=1.4):
    """Filled ellipse with a soft anti-aliased rim."""
    x0 = max(0, int(cx - rx - 2))
    x1 = min(W - 1, int(cx + rx + 2))
    y0 = max(0, int(cy - ry - 2))
    y1 = min(H - 1, int(cy + ry + 2))
    edge = soft / max(rx, ry)
    for y in range(y0, y1 + 1):
        dy = (y - cy) / ry
        dy2 = dy * dy
        if dy2 > 1.05:
            continue
        for x in range(x0, x1 + 1):
            dx = (x - cx) / rx
            d = math.sqrt(dx * dx + dy2)
            a = clamp((1.0 - d) / edge + 0.5) * alpha
            if a > 0.003:
                blend(x, y, color, a)


def ring(cx, cy, rx, ry, width, color, alpha=1.0):
    """Elliptical outline of the given stroke width."""
    x0 = max(0, int(cx - rx - width))
    x1 = min(W - 1, int(cx + rx + width))
    y0 = max(0, int(cy - ry - width))
    y1 = min(H - 1, int(cy + ry + width))
    for y in range(y0, y1 + 1):
        dy = (y - cy) / ry
        for x in range(x0, x1 + 1):
            dx = (x - cx) / rx
            d = math.sqrt(dx * dx + dy * dy)
            # Approximate pixel distance from the ellipse curve.
            dist = abs(d - 1.0) * min(rx, ry)
            a = clamp((width * 0.5 - dist) / 1.4 + 0.5) * alpha
            if a > 0.003:
                blend(x, y, color, a)


def polygon(points, color, alpha=1.0):
    """Scanline-filled polygon (even-odd), 2x vertical supersampling."""
    ys = [p[1] for p in points]
    y0 = max(0, int(math.floor(min(ys))))
    y1 = min(H - 1, int(math.ceil(max(ys))))
    n = len(points)
    for y in range(y0, y1 + 1):
        for sub in (0.25, 0.75):
            yy = y + sub
            nodes = []
            for i in range(n):
                ax, ay = points[i]
                bx, by = points[(i + 1) % n]
                if (ay <= yy < by) or (by <= yy < ay):
                    nodes.append(ax + (yy - ay) * (bx - ax) / (by - ay))
            nodes.sort()
            for k in range(0, len(nodes) - 1, 2):
                xa = max(0, int(math.ceil(nodes[k])))
                xb = min(W - 1, int(math.floor(nodes[k + 1])))
                for x in range(xa, xb + 1):
                    blend(x, y, color, alpha * 0.5)


def thick_segment(ax, ay, bx, by, wa, wb, color, alpha=1.0):
    """One tapered capsule segment from A (width wa) to B (width wb)."""
    pad = max(wa, wb) * 0.5 + 2
    x0 = max(0, int(min(ax, bx) - pad))
    x1 = min(W - 1, int(max(ax, bx) + pad))
    y0 = max(0, int(min(ay, by) - pad))
    y1 = min(H - 1, int(max(ay, by) + pad))
    vx = bx - ax
    vy = by - ay
    length2 = vx * vx + vy * vy or 1.0
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            t = clamp(((x - ax) * vx + (y - ay) * vy) / length2)
            px = ax + vx * t
            py = ay + vy * t
            dist = math.hypot(x - px, y - py)
            half = (wa + (wb - wa) * t) * 0.5
            a = clamp((half - dist) / 1.4 + 0.5) * alpha
            if a > 0.003:
                blend(x, y, color, a)


def path(points, widths, color, alpha=1.0):
    """Polyline through points; widths is a per-point width list."""
    for i in range(len(points) - 1):
        ax, ay = points[i]
        bx, by = points[i + 1]
        thick_segment(ax, ay, bx, by, widths[i], widths[i + 1], color, alpha)


def bezier(p0, p1, p2, p3, steps=26):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0]
        y = u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]
        pts.append((x, y))
    return pts


def curve(p0, p1, p2, p3, w0, w1, color, alpha=1.0):
    """Tapered cubic-bezier stroke."""
    pts = bezier(p0, p1, p2, p3)
    n = len(pts)
    widths = [w0 + (w1 - w0) * i / (n - 1) for i in range(n)]
    path(pts, widths, color, alpha)
    return pts


def glow(cx, cy, radius, color, strength):
    """Soft radial lamplight."""
    x0 = max(0, int(cx - radius))
    x1 = min(W - 1, int(cx + radius))
    y0 = max(0, int(cy - radius))
    y1 = min(H - 1, int(cy + radius))
    for y in range(y0, y1 + 1):
        dy = y - cy
        for x in range(x0, x1 + 1):
            d = math.hypot(x - cx, dy) / radius
            if d < 1.0:
                blend(x, y, color, strength * (1.0 - d) * (1.0 - d))


# Palette: lamplit wood, broth gold, coral octopus, teal accents.
INK = (58, 32, 40)
WALL_TOP = (46, 30, 52)
WALL_BOT = (122, 62, 36)
WOOD = (146, 88, 48)
WOOD_DARK = (96, 54, 30)
WOOD_LIGHT = (196, 132, 74)
TEAL = (24, 92, 96)
TEAL_DARK = (16, 64, 70)
CREAM = (255, 238, 205)
PAPER = (250, 226, 182)
RED = (206, 52, 44)
RED_DARK = (158, 36, 34)
CORAL = (244, 112, 92)
CORAL_DARK = (205, 72, 66)
CORAL_LIGHT = (255, 158, 128)
PINK = (255, 190, 170)
BROTH = (250, 176, 66)
BROTH_LIGHT = (255, 214, 110)
NOODLE = (255, 222, 130)
GREEN = (86, 178, 84)
GREEN_DARK = (44, 128, 62)
STEAM = (255, 246, 230)
LAMP = (255, 196, 92)
METAL = (176, 182, 190)
METAL_DARK = (104, 112, 124)
WHITE = (255, 252, 244)


def lantern(cx, cy, r, body):
    """A glowing paper lantern on a cord."""
    path([(cx, 0), (cx, cy - r)], [5, 5], INK)
    glow(cx, cy, r * 3.4, LAMP, 0.34)
    ellipse(cx, cy, r, r * 0.86, body)
    ellipse(cx - r * 0.3, cy - r * 0.34, r * 0.42, r * 0.3, shade(body, 1.22), 0.8)
    for f in (-0.55, -0.28, 0.0, 0.28, 0.55):
        ring(cx, cy + f * r * 0.8, r * math.sqrt(max(0.05, 1 - f * f)), r * 0.16, 3, shade(body, 0.78), 0.55)
    ellipse(cx, cy - r * 0.88, r * 0.34, r * 0.13, INK)
    ellipse(cx, cy + r * 0.88, r * 0.34, r * 0.13, INK)
    path([(cx, cy + r * 0.95), (cx - 4, cy + r * 1.45)], [4, 3], RED)
    path([(cx, cy + r * 0.95), (cx + 5, cy + r * 1.4)], [4, 3], RED)


# Tiny seven-segment style letters for the wooden sign.
SEGMENTS = {
    "R": "abcefg",
    "A": "abcefg",
    "M": "acef",
    "E": "adefg",
    "N": "acef",
    "!": "b",
}


def sign_letter(ch, x, y, w, h, color):
    # Segment endpoints in unit space: a top, b upper-right, c lower-right,
    # d bottom, e lower-left, f upper-left, g middle.
    seg = {
        "a": ((0.08, 0.0), (0.92, 0.0)),
        "b": ((1.0, 0.06), (1.0, 0.46)),
        "c": ((1.0, 0.54), (1.0, 0.94)),
        "d": ((0.08, 1.0), (0.92, 1.0)),
        "e": ((0.0, 0.54), (0.0, 0.94)),
        "f": ((0.0, 0.06), (0.0, 0.46)),
        "g": ((0.08, 0.5), (0.92, 0.5)),
    }
    if ch == "M":
        path([(x, y + h), (x, y), (x + w / 2, y + h * 0.55), (x + w, y), (x + w, y + h)],
             [11, 11, 11, 11, 11], color)
        return
    if ch == "N":
        path([(x, y + h), (x, y), (x + w, y + h), (x + w, y)], [11, 11, 11, 11], color)
        return
    if ch == "R":
        path([(x, y + h), (x, y)], [11, 11], color)
        curve((x, y + 4), (x + w * 1.05, y), (x + w * 1.05, y + h * 0.5), (x, y + h * 0.52), 11, 11, color)
        path([(x + w * 0.45, y + h * 0.52), (x + w, y + h)], [11, 11], color)
        return
    if ch == "A":
        path([(x, y + h), (x + w / 2, y), (x + w, y + h)], [11, 11, 11], color)
        path([(x + w * 0.22, y + h * 0.62), (x + w * 0.78, y + h * 0.62)], [10, 10], color)
        return
    for name in SEGMENTS.get(ch, ""):
        (ax, ay), (bx, by) = seg[name]
        path([(x + ax * w, y + ay * h), (x + bx * w, y + by * h)], [11, 11], color)


def background():
    vgradient(WALL_TOP, WALL_BOT)
    # Warm centre light behind the chef.
    glow(500, 470, 560, (255, 170, 80), 0.30)
    glow(500, 760, 520, (255, 150, 60), 0.18)
    # Back wall planks.
    for x in range(64, W, 128):
        path([(x, 120), (x, 780)], [4, 4], (0, 0, 0), 0.14)
    # Noren curtain across the top: teal panels with cream crests.
    polygon([(0, 0), (W, 0), (W, 96), (0, 96)], TEAL_DARK)
    for i in range(6):
        x = i * 172
        polygon([(x + 6, 0), (x + 166, 0), (x + 166, 128), (x + 6, 128)], TEAL)
        ring(x + 86, 58, 34, 34, 7, CREAM, 0.9)
        ellipse(x + 86, 58, 11, 11, CREAM, 0.9)
        path([(x + 6, 128), (x + 166, 128)], [6, 6], shade(TEAL, 0.7))
    path([(0, 132), (W, 132)], [7, 7], WOOD_DARK)
    # Wooden RAMEN sign, centre top.
    polygon([(330, 150), (694, 150), (694, 238), (330, 238)], WOOD_DARK)
    polygon([(342, 160), (682, 160), (682, 228), (342, 228)], WOOD)
    path([(342, 160), (682, 160)], [5, 5], WOOD_LIGHT)
    word = "RAMEN"
    for i, ch in enumerate(word):
        sign_letter(ch, 376 + i * 58, 174, 42, 42, CREAM)
    path([(392, 150), (392, 132)], [5, 5], INK)
    path([(632, 150), (632, 132)], [5, 5], INK)
    # Lanterns flanking the sign.
    lantern(140, 238, 58, RED)
    lantern(884, 238, 58, (244, 140, 52))
    lantern(512, 300, 34, (250, 176, 66))
    # Side shelves with jars, bowls and bottles.
    for sx in (36, 828):
        polygon([(sx, 430), (sx + 160, 430), (sx + 160, 446), (sx, 446)], WOOD_DARK)
        polygon([(sx, 560), (sx + 160, 560), (sx + 160, 576), (sx, 576)], WOOD_DARK)
    jar_cols = [TEAL, RED, (232, 164, 60), GREEN_DARK, (120, 84, 160), TEAL]
    for i in range(3):
        for base_x, base_y in ((52, 430), (844, 430)):
            jx = base_x + i * 52
            ellipse(jx + 20, base_y - 26, 21, 27, jar_cols[i + (0 if base_x < 400 else 3)])
            ellipse(jx + 20, base_y - 54, 14, 7, WOOD_DARK)
            ellipse(jx + 13, base_y - 36, 7, 12, WHITE, 0.35)
    for i in range(3):
        for base_x in (52, 844):
            bx = base_x + i * 52
            ellipse(bx + 20, 548, 24, 13, CREAM)
            ellipse(bx + 20, 542, 24, 8, BROTH)
            path([(bx + 2, 552), (bx + 38, 552)], [4, 4], RED)
    # Menu cards pinned either side.
    for mx, tilt in ((58, -6), (884, 6)):
        polygon([(mx, 600), (mx + 84, 600 + tilt), (mx + 84, 692 + tilt), (mx, 692)], PAPER)
        for r in range(4):
            yy = 622 + r * 17 + tilt * r / 4
            path([(mx + 12, yy), (mx + 72, yy + tilt / 3)], [5, 5], (150, 96, 60), 0.8)
        ellipse(mx + 42, 612 + tilt / 2, 7, 7, RED)
    # String of small bulbs.
    pts = bezier((0, 300), (300, 386), (724, 386), (1024, 300), 40)
    path(pts, [3] * len(pts), INK, 0.7)
    for i in range(1, 12):
        bx, by = pts[i * 3]
        glow(bx, by + 12, 42, LAMP, 0.30)
        ellipse(bx, by + 12, 9, 11, LAMP)
        ellipse(bx - 3, by + 8, 3, 4, WHITE, 0.8)



def steam_curl(cx, cy, scale, alpha=0.75, flip=1):
    """A rising S-curl of steam."""
    pts = bezier(
        (cx, cy),
        (cx - 34 * scale * flip, cy - 52 * scale),
        (cx + 38 * scale * flip, cy - 92 * scale),
        (cx - 6 * scale * flip, cy - 150 * scale),
        30,
    )
    widths = [17 * scale * (1 - i / (len(pts) * 1.6)) for i in range(len(pts))]
    path(pts, widths, STEAM, alpha * 0.55)
    widths = [8 * scale * (1 - i / (len(pts) * 1.6)) for i in range(len(pts))]
    path(pts, widths, WHITE, alpha * 0.7)


def tentacle(p0, p1, p2, p3, w0=64, w1=30, suckers=True):
    """One octopus arm: shaded tapered curve with a row of suckers."""
    pts = bezier(p0, p1, p2, p3, 30)
    n = len(pts)
    widths = [w0 + (w1 - w0) * i / (n - 1) for i in range(n)]
    # Dark outline pass, then body, then a top highlight.
    path(pts, [w + 9 for w in widths], CORAL_DARK)
    path(pts, widths, CORAL)
    hi = [(x - w * 0.16, y - w * 0.2) for (x, y), w in zip(pts, widths)]
    path(hi, [w * 0.42 for w in widths], CORAL_LIGHT, 0.75)
    if suckers:
        for i in range(4, n - 2, 4):
            x, y = pts[i]
            w = widths[i]
            ellipse(x + w * 0.14, y + w * 0.22, w * 0.17, w * 0.13, PINK, 0.95)
            ellipse(x + w * 0.14, y + w * 0.22, w * 0.08, w * 0.06, CORAL_DARK, 0.55)
    return pts[-1]


def noodle_strands(cx, top_y, length, count=7, spread=46, sway=16):
    """Wavy noodle strands hanging from a lifted bundle."""
    for i in range(count):
        fx = cx + (i - (count - 1) / 2) * (spread / max(1, count - 1)) * 2
        drop = length * (0.82 + 0.3 * ((i * 37) % 10) / 10)
        pts = []
        steps = 22
        for s in range(steps + 1):
            t = s / steps
            pts.append((fx + math.sin(t * 9 + i * 1.7) * sway * t, top_y + drop * t))
        path(pts, [7] * len(pts), shade(NOODLE, 0.82))
        path([(x - 2, y) for x, y in pts], [4] * len(pts), NOODLE)


def ramen_bowl(cx, cy, r, body=RED_DARK, toppings=True):
    """A steaming bowl of ramen centred at (cx, cy) on its rim."""
    # Bowl body: a half-disc under the rim ellipse.
    pts = []
    for i in range(25):
        a = math.pi * i / 24
        pts.append((cx + r * math.cos(a), cy + r * 0.62 * math.sin(a)))
    polygon(pts, body)
    polygon([(cx - r * 0.34, cy + r * 0.58), (cx + r * 0.34, cy + r * 0.58),
             (cx + r * 0.26, cy + r * 0.74), (cx - r * 0.26, cy + r * 0.74)], shade(body, 0.72))
    # Decorative band and broth surface.
    band = []
    for i in range(25):
        a = math.pi * i / 24
        band.append((cx + r * 0.97 * math.cos(a), cy + r * 0.16 + r * 0.5 * math.sin(a)))
    path(band, [r * 0.09] * len(band), CREAM, 0.9)
    ellipse(cx, cy, r, r * 0.30, shade(body, 1.18))
    ellipse(cx, cy, r * 0.9, r * 0.25, BROTH)
    ellipse(cx - r * 0.25, cy - r * 0.05, r * 0.45, r * 0.12, BROTH_LIGHT, 0.85)
    if toppings:
        # Noodle nest, egg half, narutomaki swirl, scallions, nori.
        for k in range(3):
            ring(cx - r * 0.34 + k * r * 0.1, cy + r * 0.02, r * (0.3 - k * 0.07), r * 0.1, 5, NOODLE)
        ellipse(cx + r * 0.42, cy, r * 0.2, r * 0.13, WHITE)
        ellipse(cx + r * 0.42, cy, r * 0.1, r * 0.08, (248, 156, 40))
        ellipse(cx + r * 0.08, cy - r * 0.1, r * 0.14, r * 0.1, WHITE)
        ring(cx + r * 0.08, cy - r * 0.1, r * 0.07, r * 0.05, 4, (240, 110, 150))
        polygon([(cx - r * 0.78, cy - r * 0.34), (cx - r * 0.5, cy - r * 0.44),
                 (cx - r * 0.44, cy + r * 0.02), (cx - r * 0.72, cy + r * 0.04)], (26, 52, 40))
        for i in range(9):
            gx = cx + ((i * 53) % 90 - 45) / 100 * r
            gy = cy + ((i * 29) % 26 - 13) / 100 * r
            ellipse(gx, gy, 6, 4, GREEN)
            ellipse(gx, gy, 2.5, 1.8, GREEN_DARK)
    return (cx, cy)


def chopsticks(x, y, angle, length=170):
    """A pair of chopsticks whose tips meet near (x, y)."""
    dx = math.cos(angle)
    dy = math.sin(angle)
    px = -dy
    py = dx
    for off in (-9, 9):
        path([(x + px * off * 0.25, y + py * off * 0.25),
              (x + dx * length + px * off, y + dy * length + py * off)],
             [7, 10], WOOD_DARK)
        path([(x + dx * length * 0.82 + px * off * 0.9, y + dy * length * 0.82 + py * off * 0.9),
              (x + dx * length + px * off, y + dy * length + py * off)],
             [10, 10], RED)



def sparkle(cx, cy, r, color=LAMP):
    polygon([(cx, cy - r), (cx + r * 0.22, cy - r * 0.22), (cx + r, cy),
             (cx + r * 0.22, cy + r * 0.22), (cx, cy + r),
             (cx - r * 0.22, cy + r * 0.22), (cx - r, cy),
             (cx - r * 0.22, cy - r * 0.22)], color, 0.9)


def motion_arc(cx, cy, r, a0, a1, color=CREAM):
    pts = []
    for i in range(13):
        a = a0 + (a1 - a0) * i / 12
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    path(pts, [6] * len(pts), color, 0.55)


def big_pot():
    """The one great ramen pot, bubbling on the left burner."""
    cx, cy, rx = 222, 692, 142
    # Stove and flame.
    polygon([(cx - 118, 806), (cx + 118, 806), (cx + 100, 848), (cx - 100, 848)], METAL_DARK)
    for i in range(7):
        fx = cx - 84 + i * 28
        ellipse(fx, 822, 13, 18, (250, 128, 40), 0.9)
        ellipse(fx, 828, 7, 11, LAMP, 0.95)
    # Pot body and rim.
    polygon([(cx - rx, cy), (cx + rx, cy), (cx + rx * 0.88, cy + 118), (cx - rx * 0.88, cy + 118)], METAL)
    polygon([(cx - rx, cy), (cx - rx * 0.55, cy), (cx - rx * 0.48, cy + 118), (cx - rx * 0.88, cy + 118)],
            shade(METAL, 1.14))
    polygon([(cx + rx * 0.62, cy), (cx + rx, cy), (cx + rx * 0.88, cy + 118), (cx + rx * 0.55, cy + 118)],
            shade(METAL, 0.8))
    ring(cx - rx - 14, cy + 34, 26, 20, 11, METAL_DARK)
    ring(cx + rx + 14, cy + 34, 26, 20, 11, METAL_DARK)
    ellipse(cx, cy, rx, 40, METAL_DARK)
    ellipse(cx, cy, rx * 0.92, 34, BROTH)
    ellipse(cx - 34, cy - 6, 66, 18, BROTH_LIGHT, 0.9)
    glow(cx, cy - 10, 190, (255, 170, 70), 0.22)
    # Bubbles and floating scallions in the broth.
    for i in range(14):
        bx = cx + ((i * 67) % 220 - 110)
        by = cy + ((i * 31) % 40 - 20)
        ellipse(bx, by, 7 + (i % 3) * 3, 4 + (i % 3) * 2, BROTH_LIGHT, 0.95)
    for i in range(10):
        bx = cx + ((i * 83) % 210 - 105)
        by = cy + ((i * 41) % 36 - 18)
        ellipse(bx, by, 6, 3.5, GREEN)
    # Riveted band.
    path([(cx - rx * 0.94, cy + 62), (cx + rx * 0.94, cy + 62)], [7, 7], METAL_DARK, 0.7)
    for i in range(9):
        ellipse(cx - 104 + i * 26, cy + 62, 4, 4, shade(METAL, 1.2))


def chef_back_arms():
    """Arms 1 and 4 reach high: strainer up left, noodle lift up right."""
    # Arm 1: shaking a strainer basket of noodles over the pot.
    tentacle((338, 392), (196, 330), (118, 262), (168, 214), 62, 30)
    motion_arc(190, 205, 96, math.radians(150), math.radians(215))
    motion_arc(190, 205, 118, math.radians(155), math.radians(205))
    # Strainer basket.
    pts = []
    for i in range(21):
        a = math.pi * i / 20
        pts.append((196 + 74 * math.cos(a), 196 + 44 * math.sin(a)))
    polygon(pts, METAL_DARK)
    for i in range(5):
        path([(140 + i * 28, 204), (146 + i * 26, 232)], [3, 3], shade(METAL, 1.25), 0.8)
    ellipse(196, 196, 74, 20, METAL)
    ellipse(196, 192, 64, 16, NOODLE)
    for k in range(3):
        ring(196, 190 - k * 5, 46 - k * 11, 11 - k * 2, 6, shade(NOODLE, 0.9))
    path([(262, 200), (322, 232)], [10, 9], WOOD_DARK)
    # Broth dripping back into the pot.
    for i, dx in enumerate((-44, -16, 14, 42)):
        path([(196 + dx, 238), (196 + dx + (6 if i % 2 else -6), 330 + i * 26)],
             [5, 3], BROTH_LIGHT, 0.85)
        ellipse(196 + dx + (6 if i % 2 else -6), 344 + i * 26, 5, 8, BROTH_LIGHT, 0.9)
    # Arm 4: chopsticks hoisting a tall bundle of noodles.
    tentacle((648, 392), (822, 330), (884, 238), (806, 208), 62, 30)
    motion_arc(786, 250, 104, math.radians(-70), math.radians(-12))
    chopsticks(752, 292, math.radians(-52), 190)
    ellipse(752, 292, 52, 26, NOODLE)
    for k in range(3):
        ring(752, 288 - k * 7, 40 - k * 9, 13 - k * 2, 6, shade(NOODLE, 0.88))
    noodle_strands(752, 306, 196, count=8, spread=42)
    steam_curl(712, 500, 0.8, 0.6)
    steam_curl(798, 506, 0.7, 0.55, flip=-1)


def chef_body():
    """Head, headband, determined face and apron."""
    # Apron and neckerchief behind the counter.
    polygon([(356, 612), (628, 612), (664, 812), (320, 812)], WHITE)
    polygon([(356, 612), (628, 612), (640, 700), (344, 700)], shade(WHITE, 0.94))
    path([(356, 612), (320, 812)], [8, 8], shade(WHITE, 0.82))
    path([(628, 612), (664, 812)], [8, 8], shade(WHITE, 0.82))
    polygon([(430, 596), (554, 596), (492, 676)], RED)
    ellipse(492, 602, 26, 18, RED_DARK)
    # Head dome.
    ellipse(492, 452, 212, 196, CORAL_DARK)
    ellipse(492, 446, 204, 188, CORAL)
    ellipse(418, 372, 104, 74, CORAL_LIGHT, 0.55)
    # Freckle spots.
    for sx, sy, sr in ((352, 420, 13), (382, 382, 9), (632, 408, 12), (606, 366, 8), (660, 470, 9)):
        ellipse(sx, sy, sr, sr * 0.8, CORAL_DARK, 0.5)
    # Headband: white band, red disc, fluttering tails.
    polygon([(676, 334), (756, 306), (746, 344), (682, 364)], WHITE)
    polygon([(680, 362), (752, 358), (728, 396), (676, 390)], shade(WHITE, 0.92))
    band = bezier((300, 392), (392, 318), (592, 318), (686, 392), 30)
    path(band, [58] * len(band), shade(WHITE, 0.9))
    band2 = bezier((300, 384), (392, 312), (592, 312), (686, 384), 30)
    path(band2, [50] * len(band2), WHITE)
    ellipse(492, 338, 34, 34, RED)
    ellipse(480, 326, 12, 10, shade(RED, 1.25), 0.9)
    ellipse(682, 356, 20, 24, WHITE)
    # Determined brows, angled down toward the middle.
    path([(356, 452), (452, 478)], [17, 15], INK)
    path([(628, 452), (532, 478)], [17, 15], INK)
    # Eyes, glancing right toward the flying noodles.
    for ex in (408, 576):
        ellipse(ex, 508, 44, 50, WHITE)
        ellipse(ex + 13, 518, 21, 26, INK)
        ellipse(ex + 20, 506, 8, 10, WHITE)
        ellipse(ex + 6, 530, 4, 5, WHITE, 0.9)
    # Small open mouth of concentration, tongue peeking.
    ellipse(492, 592, 30, 24, (122, 40, 48))
    ellipse(492, 602, 19, 12, (240, 120, 130))
    path([(466, 578), (492, 586), (518, 578)], [7, 7, 7], CORAL_DARK)
    # Blush and flying sweat drops: busy!
    ellipse(348, 556, 36, 20, (248, 130, 120), 0.75)
    ellipse(636, 556, 36, 20, (248, 130, 120), 0.75)
    for sx, sy in ((716, 286), (748, 330), (272, 300)):
        ellipse(sx, sy, 9, 14, (150, 214, 240), 0.95)
        polygon([(sx - 8, sy - 4), (sx + 8, sy - 4), (sx, sy - 26)], (150, 214, 240), 0.95)
        ellipse(sx - 3, sy + 2, 3, 5, WHITE, 0.9)



def chef_front_arms():
    """Arms 2, 3, 5, 6, 7, 8: stir, hold, serve, sprinkle, pour, ticket."""
    # Arm 2: stirring the great pot with a long spoon.
    tentacle((312, 566), (176, 596), (148, 676), (252, 662), 60, 30)
    path([(252, 662), (196, 716)], [11, 9], WOOD_DARK)
    ellipse(190, 724, 22, 13, WOOD)
    ellipse(190, 720, 15, 8, BROTH_LIGHT)
    motion_arc(222, 700, 104, math.radians(190), math.radians(250))
    # Arm 3: holding a small bowl ready at the left.
    tentacle((330, 632), (196, 716), (104, 668), (124, 606), 58, 30)
    ramen_bowl(126, 578, 66)
    steam_curl(104, 566, 0.62, 0.65)
    steam_curl(150, 570, 0.55, 0.6, flip=-1)
    # Arm 5: serving a full bowl out to the right, noodles landing in it.
    tentacle((662, 566), (824, 632), (908, 596), (878, 548), 60, 30)
    ramen_bowl(828, 520, 84)
    steam_curl(792, 508, 0.7, 0.6)
    steam_curl(864, 512, 0.62, 0.55, flip=-1)
    # Arm 6: sprinkling scallions over the right-hand counter bowl.
    tentacle((648, 646), (772, 726), (742, 664), (700, 632), 56, 28)
    for i in range(16):
        gy = 676 + (i * 53) % 92
        gx = 712 + ((i * 47) % 70 - 35) * (0.4 + (gy - 676) / 110)
        ellipse(gx, gy, 7, 5, GREEN if i % 2 else GREEN_DARK)
        ellipse(gx, gy, 3, 2, CREAM, 0.8)
    motion_arc(700, 626, 54, math.radians(-150), math.radians(-40))
    # Arm 7: ladling golden broth into the centre bowl.
    tentacle((386, 664), (336, 786), (446, 756), (512, 700), 56, 28)
    path([(512, 700), (528, 664)], [10, 9], WOOD_DARK)
    ellipse(534, 656, 30, 17, METAL_DARK)
    ellipse(534, 650, 25, 12, BROTH_LIGHT)
    path([(522, 668), (520, 782)], [9, 6], BROTH_LIGHT, 0.9)
    path([(518, 668), (517, 782)], [4, 3], (255, 238, 170), 0.95)
    for i in range(5):
        ellipse(520 + (10 if i % 2 else -10), 700 + i * 20, 4, 6, BROTH_LIGHT, 0.9)
    # Arm 8: waving the next order ticket at the far right.
    tentacle((684, 478), (902, 442), (962, 604), (938, 682), 56, 28)
    polygon([(896, 612), (968, 596), (980, 676), (908, 692)], PAPER)
    polygon([(896, 612), (968, 596), (972, 622), (900, 638)], shade(PAPER, 0.9))
    for r in range(3):
        yy = 640 + r * 16
        path([(912, yy), (958, yy - 8)], [5, 5], (150, 96, 60), 0.85)
    ring(950, 660, 13, 13, 5, RED)
    motion_arc(938, 640, 76, math.radians(-40), math.radians(30))
    # The served bowl rides in front of the ticket arm.
    ramen_bowl(828, 520, 84)
    steam_curl(864, 512, 0.62, 0.55, flip=-1)


def counter_and_customers():
    """Wooden counter, served bowls, and two hungry regulars."""
    # Counter top and front.
    polygon([(0, 806), (W, 788), (W, 844), (0, 862)], WOOD_LIGHT)
    polygon([(0, 806), (W, 788), (W, 806), (0, 824)], shade(WOOD_LIGHT, 1.12))
    polygon([(0, 862), (W, 844), (W, H), (0, H)], WOOD)
    for x in range(86, W, 128):
        path([(x, 858), (x, H)], [5, 5], WOOD_DARK, 0.65)
    path([(0, 862), (W, 844)], [7, 7], WOOD_DARK)
    # Hanging cloth strips under the counter edge.
    for i in range(8):
        x = 40 + i * 128
        polygon([(x, 866), (x + 76, 864), (x + 76, 916), (x, 918)], TEAL if i % 2 else RED_DARK)
        ring(x + 38, 890, 15, 15, 5, CREAM, 0.85)
    # Bowls already on the counter.
    ramen_bowl(300, 796, 66)
    ramen_bowl(522, 806, 76)
    ramen_bowl(730, 792, 66)
    steam_curl(282, 782, 0.66, 0.7)
    steam_curl(500, 792, 0.72, 0.7, flip=-1)
    steam_curl(548, 796, 0.6, 0.65)
    steam_curl(716, 778, 0.62, 0.7)
    # Small extras: soy bottle, egg basket, chopstick jar.
    ellipse(408, 776, 15, 24, (70, 40, 34))
    polygon([(400, 756), (416, 756), (413, 738), (403, 738)], RED)
    ellipse(640, 788, 34, 16, WOOD_DARK)
    for ex in (622, 640, 658):
        ellipse(ex, 774, 13, 16, (246, 226, 196))
        ellipse(ex - 4, 768, 4, 6, WHITE, 0.8)
    polygon([(842, 748), (884, 748), (880, 800), (846, 800)], TEAL_DARK)
    for i in range(4):
        path([(852 + i * 8, 752), (846 + i * 11, 706)], [5, 4], WOOD_DARK)
    # Cat regular, bottom left, paw raised with chopsticks.
    cat = (74, 62, 84)
    polygon([(66, 920), (92, 838), (140, 902)], cat)
    polygon([(196, 902), (244, 838), (270, 920)], cat)
    polygon([(84, 902), (98, 866), (124, 898)], (240, 150, 160))
    polygon([(212, 898), (238, 866), (252, 902)], (240, 150, 160))
    ellipse(168, 952, 104, 92, cat)
    ellipse(168, 952, 104, 92, shade(cat, 1.0))
    ring(168, 952, 104, 92, 7, (255, 180, 110), 0.5)
    for sx in (128, 168, 208):
        path([(sx, 872), (sx, 902)], [9, 8], shade(cat, 0.72))
    curve((252, 986), (330, 950), (344, 852), (322, 786), 40, 26, cat)
    chopsticks(308, 752, math.radians(52), 84)
    ellipse(308, 752, 30, 15, NOODLE)
    noodle_strands(308, 760, 34, count=5, spread=16, sway=6)
    # Rabbit regular, bottom right, ears up in anticipation.
    rab = (226, 214, 222)
    curve((826, 906), (796, 800), (800, 742), (828, 712), 44, 30, rab)
    curve((826, 896), (808, 806), (812, 756), (830, 730), 20, 14, (244, 170, 190))
    curve((918, 906), (950, 800), (946, 742), (918, 712), 44, 30, rab)
    curve((918, 896), (936, 806), (932, 756), (916, 730), 20, 14, (244, 170, 190))
    ellipse(872, 956, 102, 90, rab)
    ring(872, 956, 102, 90, 7, (255, 190, 120), 0.55)
    ellipse(872, 1006, 34, 22, (244, 170, 190), 0.8)
    curve((788, 990), (714, 950), (700, 852), (722, 786), 38, 24, rab)
    chopsticks(736, 752, math.radians(128), 84)
    ellipse(736, 752, 30, 15, NOODLE)
    noodle_strands(736, 760, 32, count=5, spread=16, sway=6)


def finishing():
    """Sparkles, drifting steam and a warm vignette."""
    for sx, sy, sr in ((196, 300, 20), (752, 210, 22), (828, 420, 18),
                       (126, 478, 16), (522, 716, 17), (938, 560, 16),
                       (356, 262, 14), (656, 262, 14)):
        sparkle(sx, sy, sr)
    steam_curl(222, 668, 1.15, 0.8)
    steam_curl(160, 676, 0.9, 0.65, flip=-1)
    steam_curl(292, 680, 0.85, 0.6)
    # Soft dark corners so the lamplight holds the centre.
    for cx, cy in ((0, 0), (W, 0), (0, H), (W, H)):
        glow(cx, cy, 430, (16, 8, 14), 0.34)


def write_png(path):
    raw = bytearray()
    for y in range(H):
        raw.append(0)
        raw.extend(FB[y])
    def chunk(kind, data):
        out = struct.pack(">I", len(data)) + kind + data
        out += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        return out
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main(argv):
    background()
    chef_back_arms()
    big_pot()
    chef_body()
    chef_front_arms()
    counter_and_customers()
    finishing()
    out = argv[1] if len(argv) > 1 else "/output/entry.png"
    size = write_png(out)
    print("wrote %s (%d bytes, %dx%d)" % (out, size, W, H))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
