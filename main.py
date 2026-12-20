#!/usr/bin/env python3
"""One Image: Santa's Reindeer Caught Napping on the Job.

A fully procedural, standard-library-only picture-book scene rendered to a
1024x1024 PNG at /output/entry.png.  No fonts, no text, no assets, no
network: every shape is rasterised here (2x supersampling for smooth edges)
and the PNG is encoded with zlib + struct.
"""

import math
import os
import struct
import zlib

SIZE = 1024
SS = 2                      # supersampling factor
W = SIZE * SS
H = SIZE * SS


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return (int(lerp(c1[0], c2[0], t)),
            int(lerp(c1[1], c2[1], t)),
            int(lerp(c1[2], c2[2], t)))


def bez(p0, p1, p2, p3, n=40):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1.0 - t
        x = u*u*u*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t*t*t*p3[0]
        y = u*u*u*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t*t*t*p3[1]
        pts.append((x, y))
    return pts


def quad(p0, p1, p2, n=32):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1.0 - t
        pts.append((u*u*p0[0] + 2*u*t*p1[0] + t*t*p2[0],
                    u*u*p0[1] + 2*u*t*p1[1] + t*t*p2[1]))
    return pts


class RNG:
    """Deterministic LCG so every run is byte-identical."""
    def __init__(self, seed):
        self.s = seed & 0x7FFFFFFF

    def next(self):
        self.s = (1103515245 * self.s + 12345) & 0x7FFFFFFF
        return self.s / 0x7FFFFFFF

    def between(self, a, b):
        return a + (b - a) * self.next()


# --------------------------------------------------------------------------
# canvas: scanline fills on an RGB bytearray, coordinates in 1024-space
# --------------------------------------------------------------------------
class Canvas:
    def __init__(self):
        self.buf = bytearray(W * H * 3)

    # -- low level ---------------------------------------------------------
    def _span(self, y, x0, x1, color, alpha=255):
        if y < 0 or y >= H:
            return
        if x0 < 0:
            x0 = 0
        if x1 > W:
            x1 = W
        if x1 <= x0:
            return
        base = (y * W + x0) * 3
        n = x1 - x0
        if alpha >= 255:
            self.buf[base:base + n * 3] = bytes(color) * n
        else:
            a = alpha / 255.0
            ia = 1.0 - a
            r, g, b = color
            buf = self.buf
            for i in range(base, base + n * 3, 3):
                buf[i] = int(buf[i] * ia + r * a)
                buf[i + 1] = int(buf[i + 1] * ia + g * a)
                buf[i + 2] = int(buf[i + 2] * ia + b * a)

    # -- shapes ------------------------------------------------------------
    def poly(self, pts, color, alpha=255, grad=None):
        """Filled polygon. grad=(top_color, bottom_color) shades by y."""
        sp = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in sp]
        y0 = max(0, int(math.floor(min(ys))))
        y1 = min(H - 1, int(math.ceil(max(ys))))
        top_c = bot_c = None
        if grad is not None:
            top_c, bot_c = grad
            gy0, gy1 = min(ys), max(ys)
            gspan = max(1.0, gy1 - gy0)
        edges = []
        m = len(sp)
        for i in range(m):
            x1, yy1 = sp[i]
            x2, yy2 = sp[(i + 1) % m]
            if yy1 != yy2:
                edges.append((x1, yy1, x2, yy2))
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            xs = []
            for x1, yy1, x2, yy2 in edges:
                if (yy1 <= yc < yy2) or (yy2 <= yc < yy1):
                    xs.append(x1 + (yc - yy1) * (x2 - x1) / (yy2 - yy1))
            if len(xs) < 2:
                continue
            xs.sort()
            if grad is not None:
                t = min(1.0, max(0.0, (yc - gy0) / gspan))
                col = mix(top_c, bot_c, t)
            else:
                col = color
            for i in range(0, len(xs) - 1, 2):
                self._span(y, int(math.ceil(xs[i] - 0.5)),
                           int(math.ceil(xs[i + 1] - 0.5)), col, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255, grad=None, rot=0.0):
        if rot == 0.0 and grad is None and alpha >= 255:
            # fast exact row spans
            scx, scy, srx, sry = cx * SS, cy * SS, rx * SS, ry * SS
            y0 = max(0, int(math.floor(scy - sry)))
            y1 = min(H - 1, int(math.ceil(scy + sry)))
            for y in range(y0, y1 + 1):
                dy = (y + 0.5 - scy) / sry
                if dy * dy >= 1.0:
                    continue
                dx = srx * math.sqrt(1.0 - dy * dy)
                self._span(y, int(math.ceil(scx - dx - 0.5)),
                           int(math.ceil(scx + dx - 0.5)), color)
            return
        pts = []
        ca, sa = math.cos(rot), math.sin(rot)
        for i in range(72):
            t = 2.0 * math.pi * i / 72
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * ca - ey * sa, cy + ex * sa + ey * ca))
        self.poly(pts, color, alpha=alpha, grad=grad)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha=alpha)

    def glow(self, cx, cy, r, color, strength=120):
        """Soft radial glow (alpha falls off quadratically)."""
        scx, scy, sr = cx * SS, cy * SS, r * SS
        y0 = max(0, int(scy - sr))
        y1 = min(H - 1, int(scy + sr))
        buf = self.buf
        cr, cg, cb = color
        for y in range(y0, y1 + 1):
            dy = (y + 0.5 - scy) / sr
            rem = 1.0 - dy * dy
            if rem <= 0:
                continue
            dx = sr * math.sqrt(rem)
            x0 = max(0, int(scx - dx))
            x1 = min(W - 1, int(scx + dx))
            base = (y * W + x0) * 3
            for x in range(x0, x1 + 1):
                ddx = (x + 0.5 - scx) / sr
                d2 = ddx * ddx + dy * dy
                if d2 >= 1.0:
                    continue
                a = strength * (1.0 - d2) ** 2 / 255.0
                ia = 1.0 - a
                i = base + (x - x0) * 3
                buf[i] = int(buf[i] * ia + cr * a)
                buf[i + 1] = int(buf[i + 1] * ia + cg * a)
                buf[i + 2] = int(buf[i + 2] * ia + cb * a)

    def line(self, pts, width, color, alpha=255):
        """Thick polyline with round joints/caps (stamped discs)."""
        r = width / 2.0
        step = max(1.0, r * 0.8)
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            dist = math.hypot(x2 - x1, y2 - y1)
            n = max(1, int(dist / step))
            for k in range(n + 1):
                t = k / n
                self.circle(lerp(x1, x2, t), lerp(y1, y2, t), r, color,
                            alpha=alpha)

    def stroke_poly(self, pts, width, color, alpha=255):
        self.line(list(pts) + [pts[0]], width, color, alpha=alpha)

    def rect(self, x, y, w, h, color, alpha=255, grad=None, rot=0.0):
        cx, cy = x + w / 2.0, y + h / 2.0
        ca, sa = math.cos(rot), math.sin(rot)
        pts = []
        for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h)):
            dx, dy = px - cx, py - cy
            pts.append((cx + dx * ca - dy * sa, cy + dx * sa + dy * ca))
        self.poly(pts, color, alpha=alpha, grad=grad)

    def rrect(self, x, y, w, h, rad, color, alpha=255, grad=None, rot=0.0):
        pts = []
        for cx, cy, a0 in ((x + w - rad, y + rad, -90), (x + w - rad, y + h - rad, 0),
                           (x + rad, y + h - rad, 90), (x + rad, y + rad, 180)):
            for k in range(9):
                t = math.radians(a0 + 90 * k / 8)
                pts.append((cx + rad * math.cos(t), cy + rad * math.sin(t)))
        if rot:
            cx, cy = x + w / 2.0, y + h / 2.0
            ca, sa = math.cos(rot), math.sin(rot)
            pts = [(cx + (px - cx) * ca - (py - cy) * sa,
                    cy + (px - cx) * sa + (py - cy) * ca) for px, py in pts]
        self.poly(pts, color, alpha=alpha, grad=grad)


# --------------------------------------------------------------------------
# palette
# --------------------------------------------------------------------------
NIGHT_TOP = (10, 24, 56)
NIGHT_BOT = (44, 78, 128)
MOON = (255, 236, 190)
SNOW_HI = (238, 245, 255)
SNOW_LO = (176, 198, 232)
SNOW_SHADOW = (128, 148, 205)
PINE = (18, 52, 58)
PINE_FAR = (30, 70, 92)
BROWN_HI = (172, 112, 66)
BROWN_LO = (128, 76, 42)
BROWN_DARK = (92, 52, 28)
CREAM = (246, 226, 196)
CREAM_LO = (226, 198, 162)
ANTLER = (120, 84, 52)
RED = (196, 36, 44)
RED_DARK = (146, 24, 34)
RED_HI = (226, 72, 72)
GOLD = (240, 184, 64)
GOLD_DARK = (196, 138, 36)
GREEN = (38, 122, 74)
GREEN_DARK = (26, 92, 56)
INK = (38, 30, 44)
NOSE = (240, 52, 56)


def pine(cv, x, base_y, h, color):
    w = h * 0.42
    cv.rect(x - h * 0.035, base_y - h * 0.12, h * 0.07, h * 0.14, (70, 48, 34))
    for i, (fy, fw) in enumerate(((0.0, 1.0), (0.30, 0.78), (0.58, 0.54))):
        ty = base_y - h * (0.10 + fy) - h * 0.34
        by = base_y - h * (0.10 + fy)
        cv.poly([(x - w * fw / 2, by), (x + w * fw / 2, by), (x, ty)], color)
        # snow dusting on the tier's shoulders
        cv.line([(x - w * fw * 0.30, by - h * 0.10), (x, ty + h * 0.06),
                 (x + w * fw * 0.30, by - h * 0.10)], max(2.0, h * 0.022),
                (220, 234, 250), alpha=115)


def bell(cv, x, y, r=11):
    cv.circle(x, y + 1.5, r, GOLD_DARK)
    cv.circle(x, y, r, GOLD)
    cv.ellipse(x - r * 0.32, y - r * 0.36, r * 0.34, r * 0.22, (255, 226, 150))
    cv.line([(x - r * 0.72, y + r * 0.42), (x + r * 0.72, y + r * 0.42)],
            max(2.0, r * 0.24), GOLD_DARK)
    cv.circle(x, y + r * 0.62, r * 0.20, (120, 80, 20))


def present(cv, x, y, w, h, body, ribbon, rot=0.0):
    cv.rrect(x, y, w, h, 6, body, rot=rot)
    cv.rrect(x, y, w, h, 6, body, grad=(mix(body, (255, 255, 255), 0.18),
                                        mix(body, (0, 0, 0), 0.16)), rot=rot)
    # ribbon cross (drawn in the box's rotated frame)
    cx, cy = x + w / 2.0, y + h / 2.0
    ca, sa = math.cos(rot), math.sin(rot)

    def rp(px, py):
        dx, dy = px - cx, py - cy
        return (cx + dx * ca - dy * sa, cy + dx * sa + dy * ca)

    bw = max(7.0, w * 0.16)
    cv.poly([rp(cx - bw / 2, y), rp(cx + bw / 2, y),
             rp(cx + bw / 2, y + h), rp(cx - bw / 2, y + h)], ribbon)
    cv.poly([rp(x, cy - bw / 2), rp(x + w, cy - bw / 2),
             rp(x + w, cy + bw / 2), rp(x, cy + bw / 2)], ribbon)
    # bow loops
    for sgn in (-1, 1):
        bx, by = rp(cx + sgn * w * 0.16, y - h * 0.10)
        cv.ellipse(bx, by, w * 0.17, h * 0.13, ribbon, rot=rot + sgn * 0.5)


def draw():
    cv = Canvas()
    rng = RNG(20261224)

    # ---- sky -------------------------------------------------------------
    cv.poly([(0, 0), (1024, 0), (1024, 1024), (0, 1024)], NIGHT_TOP,
            grad=(NIGHT_TOP, NIGHT_BOT))
    # stars
    for _ in range(170):
        x = rng.between(6, 1018)
        y = rng.between(6, 560) ** 1.12 / 2.6
        r = rng.between(1.0, 2.6)
        a = int(rng.between(90, 235))
        cv.circle(x, y, r, (255, 250, 225), alpha=a)
        if r > 2.2:  # tiny sparkle cross on the brightest
            cv.line([(x - r * 3, y), (x + r * 3, y)], 1.6,
                    (255, 250, 225), alpha=90)
            cv.line([(x, y - r * 3), (x, y + r * 3)], 1.6,
                    (255, 250, 225), alpha=90)

    # crescent moon, upper right, with a warm halo
    cv.glow(858, 150, 190, (255, 226, 160), strength=52)
    outer, inner = [], []
    for i in range(49):
        t = math.radians(-115 + 230 * i / 48)
        outer.append((858 + 92 * math.cos(t), 150 + 92 * math.sin(t)))
    for i in range(49):
        t = math.radians(115 - 230 * i / 48)
        inner.append((812 + 78 * math.cos(t), 150 + 78 * math.sin(t)))
    cv.poly(outer + inner, MOON, grad=((255, 244, 205), (244, 205, 140)))

    # ---- distant hills + pines ------------------------------------------
    hill = bez((-40, 620), (220, 500), (520, 560), (760, 520), 48) + \
        bez((760, 520), (900, 500), (1000, 540), (1064, 560), 24) + \
        [(1064, 1024), (-40, 1024)]
    cv.poly(hill, (150, 178, 222), grad=((168, 196, 236), (128, 156, 208)))
    for x, by, h in ((70, 600, 210), (150, 585, 160), (905, 575, 190),
                     (975, 600, 240), (838, 560, 130), (30, 640, 260)):
        pine(cv, x, by, h, PINE_FAR)

    # ---- foreground snow --------------------------------------------------
    ground = bez((-40, 700), (260, 628), (620, 668), (1064, 640), 56) + \
        [(1064, 1064), (-40, 1064)]
    cv.poly(ground, SNOW_HI, grad=(SNOW_HI, SNOW_LO))
    # soft drifts / shading
    cv.ellipse(240, 920, 330, 90, SNOW_SHADOW, alpha=42)
    cv.ellipse(820, 960, 340, 100, SNOW_SHADOW, alpha=38)
    cv.ellipse(560, 800, 260, 46, (255, 255, 255), alpha=90)

    # nearer pines framing the scene
    pine(cv, 52, 760, 300, PINE)
    pine(cv, 982, 745, 320, PINE)
    pine(cv, 918, 690, 205, PINE)

    # ---- tracks: footprints that drag, then stop -------------------------
    # runner tracks sweeping in from the right, ending at the sleigh
    for off in (0, 26):
        pts = bez((1060, 806 + off), (920, 790 + off), (850, 772 + off),
                  (742, 762 + off), 36)
        cv.line(pts, 5, SNOW_SHADOW, alpha=120)
    # hoof prints from lower-left, spacing shrinking, last ones smeared
    prints = [(84, 928), (150, 900), (216, 878), (280, 862), (338, 850),
              (390, 842), (432, 836)]
    for i, (x, y) in enumerate(prints):
        smear = 1.0 + max(0, i - 3) * 0.55
        cv.ellipse(x, y, 13 * smear, 8, SNOW_SHADOW, alpha=150, rot=-0.25)
        cv.ellipse(x + 16, y + 15, 13 * smear, 8, SNOW_SHADOW, alpha=130,
                   rot=-0.25)

    cv.line(bez((436, 840), (360, 824), (292, 806), (238, 792), 28), 12,
            SNOW_SHADOW, alpha=70)
    # contact shadows
    cv.ellipse(400, 798, 265, 42, (110, 130, 195), alpha=110)
    cv.ellipse(818, 782, 185, 32, (110, 130, 195), alpha=110)

    # ======================================================================
    # SLEIGH (right, waiting)
    # ======================================================================
    # gift sack bulging behind the seat
    cv.ellipse(874, 528, 90, 92, GREEN_DARK)
    cv.ellipse(874, 528, 90, 92, GREEN, grad=(mix(GREEN, (255, 255, 255), 0.16),
                                                GREEN_DARK))
    cv.line(bez((822, 486), (812, 548), (830, 596), (862, 618), 24), 7, GREEN_DARK, alpha=140)
    cv.line(bez((928, 482), (940, 544), (926, 594), (896, 618), 24), 7, GREEN_DARK, alpha=140)
    cv.ellipse(838, 452, 44, 30, GREEN_DARK, rot=-0.5)   # tied neck of sack
    cv.line(quad((806, 470), (848, 496), (900, 478), 20), 9, GOLD)
    present(cv, 800, 420, 74, 62, RED, GOLD, rot=-0.16)
    present(cv, 884, 404, 64, 56, (52, 96, 168), (240, 240, 245), rot=0.14)
    present(cv, 848, 366, 56, 48, (240, 176, 52), RED, rot=-0.05)

    # runner: long gold curl
    runner = bez((648, 748), (760, 772), (920, 772), (972, 726), 40) + \
        bez((972, 726), (1002, 698), (996, 664), (962, 660), 24) + \
        bez((962, 660), (936, 657), (930, 682), (950, 694), 20)
    cv.line(runner, 13, GOLD_DARK)
    cv.line([(x, y - 3) for x, y in runner], 8, GOLD)
    # struts
    for x1, x2 in ((706, 716), (812, 806), (918, 900)):
        cv.line([(x1, 756), (x2, 688)], 11, GOLD_DARK)
        cv.line([(x1, 756), (x2, 688)], 6, GOLD)

    # sleigh body: classic curved hull, nose pointing left toward reindeer
    hull = bez((652, 612), (660, 700), (740, 726), (830, 722), 36) + \
        bez((830, 722), (922, 718), (962, 668), (958, 596), 36) + \
        bez((958, 596), (900, 632), (760, 640), (700, 624), 36) + \
        bez((700, 624), (672, 618), (656, 612), (652, 612), 12)
    cv.poly(hull, RED_DARK)
    inner_hull = [(x, y - 8) for x, y in hull]
    cv.poly(inner_hull, RED, grad=(RED_HI, RED_DARK))
    # gold trim along the top edge + a swirl medallion
    trim = bez((958, 588), (900, 624), (760, 632), (700, 616), 36) + \
        bez((700, 616), (672, 610), (656, 604), (652, 604), 12)
    cv.line(trim, 10, GOLD)
    cv.circle(812, 672, 30, GOLD)
    cv.circle(812, 672, 21, RED_DARK)
    star = []
    for i in range(10):
        t = -math.pi / 2 + i * math.pi / 5
        rr = 17 if i % 2 == 0 else 7.5
        star.append((812 + rr * math.cos(t), 672 + rr * math.sin(t)))
    cv.poly(star, GOLD)

    # lantern hanging at the sleigh's front, warm glow
    cv.line(bez((676, 624), (664, 566), (656, 528), (650, 508), 24), 8, GOLD_DARK)
    cv.glow(650, 548, 125, (255, 190, 90), strength=95)
    cv.line([(650, 508), (650, 520)], 6, INK)
    cv.rrect(628, 518, 44, 58, 9, INK)
    cv.rrect(635, 526, 30, 42, 7, (255, 214, 130))
    cv.ellipse(650, 548, 9, 15, (255, 246, 200))
    cv.poly([(622, 520), (678, 520), (662, 500), (638, 500)], GOLD_DARK)
    cv.circle(650, 496, 6, GOLD_DARK)

    # ======================================================================
    # REINDEER (centre-left, fast asleep mid-shift)
    # ======================================================================
    # far hind leg, kicked up mid-dream
    cv.line(bez((536, 702), (600, 694), (622, 636), (606, 576), 28), 44,
            BROWN_LO)
    # cream fetlock sock, then a clearly cloven two-toed hoof (not a tail)
    cv.ellipse(604, 580, 23, 14, CREAM, rot=0.5)
    cv.ellipse(589, 558, 16, 12, BROWN_DARK, rot=0.5)      # toe one
    cv.ellipse(614, 551, 16, 12, BROWN_DARK, rot=0.5)      # toe two
    cv.ellipse(586, 552, 9, 6, INK, rot=0.5)
    cv.ellipse(611, 545, 9, 6, INK, rot=0.5)
    cv.line([(601, 540), (603, 566)], 5, SNOW_HI)          # cleft between toes
    # dream-kick motion arcs
    for rr in (44, 66):
        arc = [(602 + rr * math.cos(math.radians(a)),
                562 + rr * math.sin(math.radians(a)))
               for a in range(128, 232, 6)]
        cv.line(arc, 5, (235, 244, 255), alpha=150)

    # body: big rounded loaf lying in the snow
    cv.ellipse(402, 682, 218, 122, BROWN_DARK, rot=-0.06)
    cv.ellipse(402, 674, 218, 122, BROWN_HI,
               grad=(mix(BROWN_HI, (255, 230, 200), 0.25), BROWN_LO), rot=-0.06)
    # cream belly
    cv.ellipse(420, 724, 168, 74, CREAM_LO, rot=-0.05)
    cv.ellipse(420, 716, 168, 74, CREAM,
               grad=(CREAM, CREAM_LO), rot=-0.05)
    # haunch shading
    cv.ellipse(520, 668, 84, 88, BROWN_LO, alpha=66, rot=0.25)
    # cream tail puff at the rump
    cv.ellipse(612, 616, 25, 16, CREAM, rot=-0.65)
    cv.ellipse(608, 608, 20, 12, BROWN_HI, rot=-0.65)

    # near hind leg folded along the snow, hoof poking out
    cv.line(bez((470, 742), (548, 768), (612, 764), (644, 738), 28), 46,
            BROWN_HI)
    cv.line(bez((470, 736), (548, 760), (610, 756), (640, 732), 28), 30,
            mix(BROWN_HI, (255, 230, 200), 0.18))
    cv.ellipse(652, 732, 27, 18, BROWN_DARK, rot=-0.35)
    cv.ellipse(662, 726, 15, 10, INK, rot=-0.35)

    # snow pillow mound under the head
    cv.ellipse(228, 772, 148, 34, SNOW_SHADOW, alpha=90)
    cv.ellipse(224, 758, 140, 34, (255, 255, 255), alpha=205)
    cv.ellipse(224, 750, 120, 28, SNOW_HI, alpha=220)

    # front legs folded under the chin like a pillow stack
    cv.line(bez((272, 738), (212, 770), (154, 772), (120, 750), 28), 42,
            BROWN_LO)
    cv.ellipse(112, 744, 25, 16, BROWN_DARK, rot=0.3)
    cv.line(bez((296, 712), (242, 746), (192, 750), (162, 730), 28), 40,
            BROWN_HI)
    cv.ellipse(154, 724, 24, 15, BROWN_DARK, rot=0.35)

    # ---- antlers (behind head) -------------------------------------------
    def antler(base, lean, scale):
        bx, by = base
        main = bez((bx, by), (bx + lean * 30, by - 120 * scale),
                   (bx + lean * 66, by - 210 * scale),
                   (bx + lean * 96, by - 268 * scale), 36)
        cv.line(main, 17 * scale, ANTLER)
        cv.line([(x - 2, y) for x, y in main], 9 * scale,
                mix(ANTLER, (255, 235, 205), 0.35))
        # tines branching clearly outward and up
        for t, ln in ((0.26, 82), (0.50, 96), (0.74, 82), (0.92, 58)):
            i = int(t * (len(main) - 1))
            px, py = main[i]
            tip = (px + lean * ln * 0.78 * scale, py - ln * 0.72 * scale)
            mid = (px + lean * ln * 0.30 * scale, py - ln * 0.48 * scale)
            cv.line(quad((px, py), mid, tip, 18), 12 * scale, ANTLER)
            cv.line([(x - 1.5, y) for x, y in quad((px, py), mid, tip, 18)],
                    6 * scale, mix(ANTLER, (255, 235, 205), 0.35))
        # brow tine sweeping forward over the face
        tip = (bx - 74 * scale, by - 58 * scale)
        cv.line(quad((bx, by - 26 * scale),
                     (bx - 52 * scale, by - 66 * scale), tip, 18),
                11 * scale, ANTLER)

    antler((292, 542), 0.95, 0.98)    # far antler, leaning right/up
    antler((230, 534), -0.95, 1.06)   # near antler

    # far ear flopped back
    cv.ellipse(322, 580, 46, 20, BROWN_LO, rot=0.65)
    cv.ellipse(326, 584, 32, 12, (222, 160, 140), rot=0.65)

    # ---- head resting sideways on the snow -------------------------------
    cv.ellipse(238, 644, 118, 98, BROWN_DARK, rot=0.18)
    cv.ellipse(238, 636, 118, 98, BROWN_HI,
               grad=(mix(BROWN_HI, (255, 230, 200), 0.28), BROWN_LO), rot=0.18)
    # muzzle
    cv.ellipse(152, 678, 66, 50, CREAM_LO, rot=0.28)
    cv.ellipse(152, 672, 66, 50, CREAM, grad=(CREAM, CREAM_LO), rot=0.28)
    # cheek blush
    cv.ellipse(216, 668, 30, 18, (240, 150, 130), alpha=120, rot=0.2)
    # near ear, flopped flat in sleep
    cv.ellipse(288, 582, 54, 23, BROWN_HI, rot=0.85)
    cv.ellipse(292, 588, 37, 14, (238, 178, 152), rot=0.85)

    # glowing red nose (the famous one) + soft halo in the snow
    cv.glow(104, 652, 96, (255, 90, 80), strength=90)
    cv.circle(104, 652, 27, (178, 28, 34))
    cv.circle(104, 650, 26, NOSE)
    cv.ellipse(95, 640, 10, 7, (255, 196, 190), rot=-0.5)

    # closed, contented eye: a peaceful downward arc + lashes
    eye = [(196 + 30 * math.cos(math.radians(a)),
            618 + 17 * math.sin(math.radians(a))) for a in range(18, 164, 6)]
    cv.line(eye, 8, INK)
    for a in (52, 92, 132):
        ex = 196 + 30 * math.cos(math.radians(a))
        ey = 618 + 17 * math.sin(math.radians(a))
        cv.line([(ex, ey), (ex + 3, ey + 12)], 5, INK)
    # raised sleepy brow
    brow = quad((168, 578), (198, 562), (230, 576), 20)
    cv.line(brow, 7, BROWN_DARK)
    # small satisfied smile under the muzzle
    smile = [(150 + 24 * math.cos(math.radians(a)),
              706 + 13 * math.sin(math.radians(a))) for a in range(25, 140, 6)]
    cv.line(smile, 6, (120, 66, 44))

    # ---- harness, HALF on -------------------------------------------------
    # chest strap: on, but sagging loose and slipped toward the belly
    strap = bez((330, 566), (300, 648), (308, 730), (356, 786), 36)
    cv.line(strap, 34, RED_DARK)
    cv.line(strap, 26, RED)
    cv.line([(x - 4, y) for x, y in strap], 7, RED_HI)
    for t in (0.16, 0.40, 0.64, 0.86):
        i = int(t * (len(strap) - 1))
        bell(cv, strap[i][0] - 6, strap[i][1] + 14, 12)
    # belly strap NOT finished: slipped diagonally across the flank (unlike
    # the neat, upright bell collar) and its end dangles unbuckled in
    # mid-air over the folded hind leg, pale underside and punch-holes out
    belly = bez((436, 560), (458, 648), (492, 724), (522, 772), 36)
    cv.line([(x + 5, y + 7) for x, y in belly[22:]], 24, BROWN_DARK, alpha=90)
    cv.line(belly, 30, RED_DARK)
    cv.line(belly, 22, RED)
    cv.line([(x - 4, y) for x, y in belly[:24]], 7, RED_HI)
    # flipped-over dangling tip: lighter underside, tapered, with holes
    tip = bez((492, 724), (508, 748), (518, 762), (526, 776), 16)
    cv.line(tip, 19, (232, 118, 104))
    cv.line(tip, 12, (244, 150, 132))
    for hx, hy in ((505, 742), (515, 758), (523, 771)):
        cv.circle(hx, hy, 3.6, RED_DARK)
    for t in (0.26, 0.52):
        i = int(t * (len(belly) - 1))
        bell(cv, belly[i][0] + 6, belly[i][1] + 12, 11)
    # the undone trace strap: trailing off the shoulder into the snow and
    # STOPPING well short of the sleigh -- slack S-curve, tip curling up
    # off the snow, open buckle on the free end, clear snow gap to the runner
    loose = bez((354, 768), (428, 820), (492, 836), (538, 820), 40)
    cv.line([(x, y + 9) for x, y in loose], 15, SNOW_SHADOW, alpha=90)
    cv.line(loose, 21, RED_DARK)
    cv.line(loose, 14, RED)
    for hx, hy in ((498, 830), (518, 826)):
        cv.circle(hx, hy, 3.2, RED_DARK)
    bell(cv, 452, 836, 11)
    # open gold buckle lifted at the free end, snow showing through it
    cv.ellipse(566, 838, 32, 8, SNOW_SHADOW, alpha=110)
    cv.rrect(536, 792, 48, 34, 8, GOLD_DARK, rot=-0.55)
    cv.rrect(539, 795, 42, 28, 7, GOLD, rot=-0.55)
    cv.rrect(550, 803, 21, 14, 4, SNOW_HI, rot=-0.55)
    cv.line([(552, 819), (567, 802)], 5, GOLD_DARK)   # loose buckle tongue
    # bells that have fallen off, half-buried in the snow beside the strap
    bell(cv, 486, 862, 12)
    bell(cv, 526, 876, 10)
    cv.ellipse(486, 874, 20, 7, (255, 255, 255), alpha=200)
    cv.ellipse(526, 886, 17, 6, (255, 255, 255), alpha=200)
    # collar ring where the reins attach
    cv.circle(352, 596, 17, GOLD_DARK)
    cv.circle(352, 596, 11, BROWN_HI)

    # rein: still hooked to the sleigh front, but its reindeer end is
    # UNCLIPPED -- it hangs slack, pools in an S on the snow and curls
    # back on itself, free clip ring lying in the snow, touching nothing
    reins = bez((676, 614), (650, 682), (642, 762), (634, 822), 36) + \
        bez((634, 822), (628, 864), (594, 882), (584, 858), 28) + \
        bez((584, 858), (578, 842), (590, 830), (608, 834), 16)
    cv.line([(x, y + 8) for x, y in reins[30:]], 10, SNOW_SHADOW, alpha=90)
    cv.line(reins, 11, (104, 52, 40))
    cv.line([(x, y - 2) for x, y in reins], 5, (150, 86, 58))
    cv.circle(676, 614, 10, GOLD_DARK)                # hook ring on sleigh
    cv.circle(676, 614, 5, RED)
    cv.circle(614, 834, 11, GOLD_DARK)                # free clip, unattached
    cv.circle(614, 834, 6, SNOW_HI)

    # ---- Santa's hat, dropped in the snow (shifted down-left so the
    # detached strap stays visible end to end above it) -------------------
    cv.ellipse(368, 920, 74, 16, SNOW_SHADOW, alpha=110)
    hat = bez((310, 916), (334, 854), (394, 830), (438, 864), 32) + \
        bez((438, 864), (466, 888), (460, 920), (422, 926), 24) + \
        [(334, 930)]
    cv.poly(hat, RED, grad=(RED_HI, RED_DARK))
    cv.line(bez((312, 918), (368, 936), (426, 930), (456, 914), 28), 24,
            (250, 250, 252))
    cv.circle(444, 880, 21, (250, 250, 252))          # pom-pom
    cv.circle(438, 873, 8, (255, 255, 255))

    # ---- dream bubbles instead of letters ---------------------------------
    for x, y, r in ((238, 494, 13), (312, 432, 19), (392, 362, 27)):
        cv.circle(x, y, r, (226, 240, 255), alpha=90)
        cv.stroke_poly([(x + r * math.cos(2 * math.pi * i / 40),
                         y + r * math.sin(2 * math.pi * i / 40))
                        for i in range(40)], 3.5, (235, 246, 255), alpha=170)
    # big bubble holding a carrot: dreaming of a snack, not the night shift
    bx, by, br = 494, 258, 76
    cv.circle(bx, by, br, (214, 234, 255), alpha=64)
    cv.stroke_poly([(bx + br * math.cos(2 * math.pi * i / 56),
                     by + br * math.sin(2 * math.pi * i / 56))
                    for i in range(56)], 4, (238, 248, 255), alpha=190)
    # leafy green top fanning from the carrot's shoulder
    for dx, dy in ((-8, -40), (10, -44), (28, -36), (38, -18)):
        cv.line(quad((bx + 24, by - 34), (bx + 24 + dx * 0.6, by - 34 + dy * 0.7),
                     (bx + 24 + dx, by - 34 + dy), 14), 10, GREEN)
        cv.line(quad((bx + 24, by - 34), (bx + 24 + dx * 0.6, by - 34 + dy * 0.7),
                     (bx + 24 + dx, by - 34 + dy), 14), 4.5,
                mix(GREEN, (255, 255, 255), 0.35))
    # orange tapered body, tip pointing down-left
    carrot = bez((bx + 42, by - 44), (bx + 14, by + 6), (bx - 22, by + 38),
                 (bx - 44, by + 56), 28) + \
        bez((bx - 44, by + 56), (bx - 30, by + 22), (bx - 2, by - 18),
            (bx + 8, by - 50), 28)
    cv.poly(carrot, (216, 96, 24), alpha=245)
    inner = [(bx + (x - bx) * 0.82 - 3, by + (y - by) * 0.88 - 3)
             for x, y in carrot]
    cv.poly(inner, (246, 138, 38), alpha=245)
    # ridge stripes across the carrot
    for t in (0.22, 0.45, 0.68):
        cxp = bx + 26 - 62 * t
        cyp = by - 34 + 78 * t
        cv.line([(cxp - 13 + 6 * t, cyp - 9), (cxp + 11 - 6 * t, cyp + 11)],
                5, (204, 92, 22), alpha=220)
    cv.circle(bx - 48, by - 30, 3.6, (255, 240, 190), alpha=200)

    # ---- falling snow ------------------------------------------------------
    for _ in range(240):
        x = rng.between(0, 1024)
        y = rng.between(0, 1024)
        r = rng.between(1.6, 4.6)
        cv.circle(x, y, r, (255, 255, 255), alpha=int(rng.between(70, 190)))

    # gentle vignette to warm the corners
    cv.glow(512, 470, 760, (255, 214, 160), strength=16)
    return cv


# --------------------------------------------------------------------------
# downsample + PNG encode (stdlib only)
# --------------------------------------------------------------------------
def downsample(buf):
    out = bytearray(SIZE * SIZE * 3)
    stride = W * 3
    for y in range(SIZE):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        o = y * SIZE * 3
        for x in range(SIZE):
            i = x * 6
            j = o + x * 3
            out[j] = (buf[r0 + i] + buf[r0 + i + 3] +
                      buf[r1 + i] + buf[r1 + i + 3] + 2) >> 2
            out[j + 1] = (buf[r0 + i + 1] + buf[r0 + i + 4] +
                          buf[r1 + i + 1] + buf[r1 + i + 4] + 2) >> 2
            out[j + 2] = (buf[r0 + i + 2] + buf[r0 + i + 5] +
                          buf[r1 + i + 2] + buf[r1 + i + 5] + 2) >> 2
    return out


def encode_png(rgb):
    raw = bytearray()
    row = SIZE * 3
    for y in range(SIZE):
        raw.append(0)                       # filter: none
        raw += rgb[y * row:(y + 1) * row]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            chunk(b"IEND", b""))


def main():
    png = encode_png(downsample(draw().buf))
    try:
        os.makedirs("/output", exist_ok=True)
        with open("/output/entry.png", "wb") as f:
            f.write(png)
    except OSError:
        # local fallback only; in the sandbox /output is writable
        with open(os.path.join(os.getcwd(), "entry.png"), "wb") as f:
            f.write(png)


if __name__ == "__main__":
    main()
