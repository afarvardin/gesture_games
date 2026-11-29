"""Lit, original creatures for every world's enemies.

Drawn the same way as everything in hd_art.py (four times too big, each shape
shaded as a soft dome, then shrunk and cached). Every enemy keeps its job and its
hitbox from platformer.py, but has a look of its own that fits the painted worlds:

    koopa     a snail: stomped, it hides in its shell (then the shell slides)
    para      a snail on dragonfly wings: a stomp knocks the wings off
    buzzy     an armoured pill bug: fire bounces off, stomped it rolls up
    spiny     a burr, a spiky seed case on little feet: never stomp it
    lakitu    a crow that drops burrs ahead of you
    hammer    a squirrel that lobs acorns
    cheep     a striped reef fish
    leaper    a flying fish that leaps up through the bridges
    octopus   an octopus, drifting or jetting
    podoboo   a magma fish leaping out of the lava
    bullet    an iron cannonball trailing smoke
    skeleton  a skeleton, and the heap of bones it falls into
    bat       a cinder bat
    lifts     wooden platforms (stone ones in the castles)
    smasher   a mossy carved stone on chains (Aiden's idea): it glares, shudders,
              drops, and hauls itself back up

Sprites face left (the way enemies set off); callers ask for the flipped one.
"""
import math

import pygame

from hd_art import (Canvas, INK, _fin, capsule, circle, ellipse, mix, mul, poly, rrect,
                    thick)

_CACHE = {}


def _cached(key, build):
    spr = _CACHE.get(key)
    if spr is None:
        spr = _CACHE[key] = build()
    return spr


def _facing(key, build, right):
    """A sprite drawn facing left, or its mirror image."""
    pair = _cached(key, lambda: (lambda s: (s, pygame.transform.flip(s, True, False)))(build()))
    return pair[1 if right else 0]


def _turned(key, spr, angle):
    """A sprite rotated (anti-clockwise, degrees), smoothly, cached by angle."""
    return _cached((key, "rot", angle), lambda: _fin(pygame.transform.rotozoom(spr, angle, 1.0)))


def _spiral(s, col, c, r, turns=2.1, w=1.3, rot=0.0):
    pts = []
    for k in range(41):
        t = k / 40
        a = rot + t * turns * 2 * math.pi
        rr = r * (0.1 + 0.9 * t)
        pts.append((c[0] + math.cos(a) * rr, c[1] + math.sin(a) * rr))
    thick(s, col, pts, w)


def _eye(cv, c, r, look=-1.0, pupil=0.5, brow=None):
    """A round white eye with a pupil looking along x, and an optional brow."""
    cv.part(lambda s, col: circle(s, col, c, r), (252, 252, 250), ow=0.6, bevel=r * 0.6)
    cv.flat(lambda s: (circle(s, INK, (c[0] + look * r * 0.35, c[1] + r * 0.12), r * pupil),
                       circle(s, (255, 255, 255), (c[0] + look * r * 0.15, c[1] - r * 0.25),
                              r * 0.2)))
    if brow:
        cv.flat(lambda s: thick(s, INK, brow, max(0.8, r * 0.42)))


# ==========================================
# SNAILS (koopa, para)
# ==========================================
SNAIL_BODY, SNAIL_SHELL = (188, 216, 112), (226, 142, 62)


def _snail(i, winged=False, flap=0):
    h = 50 if winged else 40
    cv = Canvas(48, h)
    fx, fy = 26.0, h - 0.5
    k = math.sin(i * math.pi / 2)            # the foot stretches and gathers
    st = 1.0 + 0.07 * k
    sx, sy = fx + 4, fy - 15.5               # shell centre
    tips = ((fx - 20.5 * st, fy - 24 - k), (fx - 14.5 * st, fy - 25.5 + k))

    def wing(front):
        up = (-58, -18)[flap]
        a = math.radians(up + (8 if front else -14))
        base = (sx + (1 if front else 4), sy - 9)
        tip = (base[0] + math.cos(a) * 19, base[1] + math.sin(a) * 19)
        mid = ((base[0] + tip[0]) / 2, (base[1] + tip[1]) / 2)
        cv.part(lambda s, c: ellipse(s, c, mid, 10.5, 4.6, a), (214, 236, 255),
                ink=(84, 132, 190), ow=0.8, alpha=235, bevel=1.8, spec=0.6)
        cv.flat(lambda s: thick(s, (150, 190, 226), [base, mid, tip], 0.5))

    if winged:
        wing(False)

    def foot(s, c):
        capsule(s, c, (fx - 14 * st, fy - 4.6), (fx + 13, fy - 4.2), 4.4)
        ellipse(s, c, (fx - 15 * st, fy - 10.5), 5.6, 7.4, -0.25)
        capsule(s, c, (fx - 16 * st, fy - 15), tips[0], 1.3)
        capsule(s, c, (fx - 13.5 * st, fy - 15.5), tips[1], 1.3)
    cv.part(foot, SNAIL_BODY, spec=0.45)
    cv.part(lambda s, c: circle(s, c, (sx, sy), 11.5), SNAIL_SHELL, spec=0.5)
    cv.flat(lambda s: _spiral(s, mul(SNAIL_SHELL, 0.58), (sx + 0.5, sy + 0.5), 9.5, w=1.4,
                              rot=math.pi))
    for t in tips:
        _eye(cv, t, 2.7, look=-1)
    cv.flat(lambda s: thick(s, INK, [(fx - 19.5 * st, fy - 8.6), (fx - 17.2 * st, fy - 7.4),
                                     (fx - 15.5 * st, fy - 7.8)], 0.7))
    if winged:
        wing(True)
    return cv.done()


def _snail_shell(rot):
    cv = Canvas(30, 30)
    c = (15.0, 17.0)
    cv.part(lambda s, col: circle(s, col, c, 12), SNAIL_SHELL, spec=0.5)
    cv.flat(lambda s: _spiral(s, mul(SNAIL_SHELL, 0.58), c, 10, w=1.4, rot=rot))
    return cv.done()


def snail(i, right=False):
    return _facing(("snail", i % 4), lambda: _snail(i % 4), right)


def winged_snail(flap, right=False):
    return _facing(("wsnail", flap % 2), lambda: _snail(0, True, flap % 2), right)


def snail_shell(spin=0):
    k = spin % 8
    return _cached(("shell", k), lambda: _snail_shell(-k * math.pi / 4))


# ==========================================
# PILL BUG (buzzy beetle)
# ==========================================
BUG_PLATE, BUG_DARK, BUG_LIGHT = (90, 106, 142), (42, 50, 74), (160, 180, 218)


def _pillbug(i):
    cv = Canvas(44, 32)
    fx, fy = 23.0, 31.5
    bx, by, rx, ry = fx + 1, fy - 5, 17.0, 13.0

    def legs(s):
        for j in range(6):
            lx = fx - 12 + j * 5
            lift = 1.2 if (j + i) % 2 else 0.0
            thick(s, BUG_DARK, [(lx, fy - 5), (lx - 1.8, fy - 0.8 - lift)], 1.1)
    cv.flat(legs)

    def dome(s, c):
        poly(s, c, [(bx + rx * math.cos(t), by - ry * math.sin(t))
                    for t in (math.pi * j / 30 for j in range(31))] + [(bx - rx, by + 1.5),
                                                                       (bx + rx, by + 1.5)])
    cv.part(dome, BUG_PLATE, spec=0.6, shine=18)

    def plates(s):
        for j in range(1, 6):
            x = bx - rx + j * (2 * rx / 6)
            top = by - ry * math.sqrt(max(0.0, 1 - ((x - bx) / rx) ** 2))
            pts = [(x + 1.2 * (1 - u) ** 2, by + 1 - (by + 1 - top) * u) for u in
                   (v / 6 for v in range(7))]
            thick(s, BUG_DARK, pts, 0.9)
            thick(s, BUG_LIGHT, [(p[0] - 1.2, p[1] + 0.6) for p in pts[1:-1]], 0.5)
    cv.flat(plates)
    cv.part(lambda s, c: ellipse(s, c, (fx - 15.5, fy - 6.2), 5.0, 4.6), (64, 70, 90))
    cv.flat(lambda s: (thick(s, BUG_DARK, [(fx - 17.5, fy - 9.5), (fx - 21.5, fy - 13.5),
                                           (fx - 24.5, fy - 13)], 0.8),
                       thick(s, BUG_DARK, [(fx - 16, fy - 10), (fx - 18.5, fy - 15),
                                           (fx - 21.5, fy - 16)], 0.8)))
    _eye(cv, (fx - 17.2, fy - 6.8), 1.9, look=-1,
         brow=[(fx - 19.6, fy - 9.6), (fx - 15.6, fy - 8.6)])
    return cv.done()


def _rolled_bug(rot):
    cv = Canvas(30, 30)
    c = (15.0, 17.0)
    cv.part(lambda s, col: circle(s, col, c, 12.5), BUG_PLATE, spec=0.6, shine=18)

    def bands(s):
        for j in range(-2, 3):
            pts = []
            for v in range(13):
                u = -1 + v / 6
                a = rot + j * 0.55
                x = c[0] + math.sin(a) * 12 * math.sqrt(max(0.0, 1 - u * u))
                pts.append((x, c[1] + u * 12))
            if abs(math.cos(rot + j * 0.55)) > 0.15:
                thick(s, BUG_DARK, pts[1:-1], 0.9)
    cv.flat(bands)
    return cv.done()


def pillbug(i, right=False):
    return _facing(("bug", i % 2), lambda: _pillbug(i % 2), right)


def rolled_bug(spin=0):
    k = spin % 8
    return _cached(("ball", k), lambda: _rolled_bug(k * math.pi / 8))


# ==========================================
# BURR (spiny)
# ==========================================
BURR, BURR_TIP = (128, 158, 64), (226, 228, 156)


def _burr(i):
    cv = Canvas(40, 40)
    cx, cy = 20.0, 22.0

    def spikes(s, c):
        for k in range(18):
            a = 2 * math.pi * k / 18 + 0.17
            if 1.2 < a < 1.95:                  # keep the bottom clear for its feet
                continue
            poly(s, c, [(cx + 9 * math.cos(a - 0.17), cy + 9 * math.sin(a - 0.17)),
                        (cx + 9 * math.cos(a + 0.17), cy + 9 * math.sin(a + 0.17)),
                        (cx + 17 * math.cos(a), cy + 17 * math.sin(a))])
    lift = (0.0, 1.4)[i % 2]
    cv.part(lambda s, c: ellipse(s, c, (cx - 5, 36.5 - lift), 3.6, 2.2), (110, 70, 36), ow=0.7)
    cv.part(lambda s, c: ellipse(s, c, (cx + 5, 36.5 - (1.4 - lift)), 3.6, 2.2), (110, 70, 36),
            ow=0.7)
    cv.part(spikes, BURR_TIP, ow=0.6, bevel=0.8)
    cv.part(lambda s, c: circle(s, c, (cx, cy), 11), BURR, spec=0.35)
    cv.flat(lambda s: [circle(s, mul(BURR, 0.76), (cx + dx, cy + dy), 0.8)
                       for dx, dy in ((-6, -6), (2, -8), (7, -3), (5, 5), (-2, -2), (8, 3))])
    _eye(cv, (cx - 5.5, cy + 1.5), 2.6, look=-1, brow=[(cx - 9, cy - 2.6), (cx - 3.4, cy - 1.0)])
    _eye(cv, (cx + 0.8, cy + 1.5), 2.6, look=-1, brow=[(cx - 1.2, cy - 1.0), (cx + 4.2, cy - 2.6)])
    return cv.done()


def burr(i, right=False):
    return _facing(("burr", i % 2), lambda: _burr(i % 2), right)


# ==========================================
# CROW (lakitu)
# ==========================================
CROW, CROW_DK, BEAK = (48, 50, 68), (30, 30, 44), (248, 178, 52)


def _crow(f):
    cv = Canvas(60, 48)
    cx, cy = 30.0, 28.0
    up = (52, 14, -30)[f]

    def wing(k, front):
        base = (cx + 2, cy - 4)

        def draw(s, c):
            for j in range(3):
                a = math.radians(up + j * 16 - (6 if front else 0))
                ln = 19 - j * 3.2
                mid = (base[0] + math.cos(a) * ln / 2, base[1] - math.sin(a) * ln / 2)
                ellipse(s, c, mid, ln / 2, 3.8, -a)
        cv.part(draw, mul(CROW, k), spec=0.45)
    wing(0.72, False)
    cv.part(lambda s, c: [ellipse(s, c, (cx + 15, cy + 3 + j * 1.6), 7.5, 2.4, 0.25 + j * 0.18)
                          for j in range(3)], CROW_DK)
    cv.flat(lambda s: (thick(s, BEAK, [(cx - 2, cy + 8), (cx - 3, cy + 13)], 1.0),
                       thick(s, BEAK, [(cx + 3, cy + 8), (cx + 2.5, cy + 13)], 1.0)))
    cv.part(lambda s, c: ellipse(s, c, (cx, cy), 13, 9.5, -0.15), CROW, spec=0.7, shine=16)
    cv.part(lambda s, c: circle(s, c, (cx - 11, cy - 7), 7.5), CROW, spec=0.6, shine=16)
    cv.part(lambda s, c: poly(s, c, [(cx - 16, cy - 10), (cx - 27, cy - 6.5), (cx - 16, cy - 4)]),
            BEAK, ow=0.7, spec=0.5)
    _eye(cv, (cx - 13, cy - 9), 2.3, look=-1, brow=[(cx - 16.5, cy - 12.5), (cx - 10, cy - 11)])
    wing(1.0, True)
    return cv.done()


def crow(f, right=False):
    return _facing(("crow", f % 3), lambda: _crow(f % 3), right)


# ==========================================
# SQUIRREL (hammer) and its acorns
# ==========================================
FUR, FUR_LT, BELLY = (208, 114, 54), (234, 152, 82), (246, 224, 186)
NUT, NUT_CAP = (220, 150, 76), (124, 84, 48)


def _nut(cv, c, k=1.0):
    cv.part(lambda s, col: ellipse(s, col, (c[0], c[1] + 1.6 * k), 3.4 * k, 4.0 * k), NUT,
            ow=0.7, spec=0.6)
    cv.part(lambda s, col: ellipse(s, col, (c[0], c[1] - 1.4 * k), 4.2 * k, 2.4 * k), NUT_CAP,
            ow=0.7)
    cv.flat(lambda s: thick(s, NUT_CAP, [(c[0], c[1] - 3.4 * k), (c[0] + 0.8 * k, c[1] - 5 * k)],
                            0.9 * k))


def _squirrel(f):
    cv = Canvas(48, 50)
    fx, fy = 22.0, 49.5
    curve = [(fx + 6, fy - 6), (fx + 12, fy - 13), (fx + 15, fy - 21), (fx + 15, fy - 29),
             (fx + 12, fy - 36), (fx + 7, fy - 39)]
    cv.part(lambda s, c: [circle(s, c, p, 5.5 + 1.6 * math.sin(math.pi * j / 5))
                          for j, p in enumerate(curve)], FUR_LT, spec=0.3)
    cv.flat(lambda s: thick(s, mul(FUR_LT, 1.12), curve[2:], 1.2))
    for dx in (-4.5, 4.0):
        cv.part(lambda s, c, dx=dx: ellipse(s, c, (fx + dx, fy - 2.2), 5, 2.4), (124, 66, 32),
                ow=0.7)
    cv.part(lambda s, c: ellipse(s, c, (fx + 1, fy - 13), 9.5, 12), FUR, spec=0.35)
    cv.part(lambda s, c: ellipse(s, c, (fx - 3, fy - 12), 5.6, 9), BELLY, ink=None, bevel=2.5)
    for ex, ey in ((fx - 1.5, fy - 37.5), (fx + 4, fy - 35.5)):
        cv.part(lambda s, c, ex=ex, ey=ey: poly(s, c, [(ex - 3, ey + 4), (ex, ey - 4.5),
                                                       (ex + 3, ey + 4)]), FUR, ow=0.8)
    cv.part(lambda s, c: circle(s, c, (fx - 3, fy - 29), 8.5), FUR, spec=0.35)
    cv.part(lambda s, c: ellipse(s, c, (fx - 7.5, fy - 26.5), 3.8, 3.1), BELLY, ink=None, bevel=1.5)
    cv.flat(lambda s: (ellipse(s, INK, (fx - 6.5, fy - 31), 1.9, 2.4),
                       circle(s, (255, 255, 255), (fx - 7.0, fy - 32), 0.7),
                       thick(s, INK, [(fx - 9.5, fy - 34.5), (fx - 4.5, fy - 34)], 0.9),
                       circle(s, INK, (fx - 11.3, fy - 28.6), 1.2),
                       poly(s, (255, 255, 250), [(fx - 10.6, fy - 25.6), (fx - 8.8, fy - 25.6),
                                                 (fx - 9.7, fy - 23.6)])))
    if f == 0:          # holding an acorn to its chest
        cv.part(lambda s, c: capsule(s, c, (fx - 2, fy - 19), (fx - 8, fy - 16), 2.0), FUR)
        _nut(cv, (fx - 10, fy - 17.5))
    else:               # winding up: the acorn held high
        cv.part(lambda s, c: capsule(s, c, (fx + 1, fy - 20), (fx + 4, fy - 33), 2.0), FUR)
        _nut(cv, (fx + 4.5, fy - 37))
    return cv.done()


def squirrel(f, right=False):
    return _facing(("squirrel", f % 2), lambda: _squirrel(f % 2), right)


def nut(spin):
    """A thrown acorn, spinning: frame by angle."""
    k = int(spin * 4) % 12
    base = _cached("nut", lambda: (lambda cv: (_nut(cv, (12, 13), 1.9), cv.done())[1])(Canvas(24, 26)))
    return _turned("nut", base, k * 30)


# ==========================================
# FISH (cheep, leaper) and the magma fish (podoboo)
# ==========================================
REEF, REEF_STRIPE, REEF_FIN = (252, 208, 62), (46, 114, 208), (246, 150, 46)


def _reef_fish(f):
    cv = Canvas(42, 30)
    cx, cy = 18.0, 15.0
    wag = (-1, 0, 1)[f] * 2.2
    cv.part(lambda s, c: poly(s, c, [(cx + 10, cy), (cx + 20, cy - 7 + wag), (cx + 17, cy + wag),
                                     (cx + 20, cy + 7 + wag)]), REEF_FIN, ow=0.8)
    cv.part(lambda s, c: poly(s, c, [(cx - 5, cy - 8), (cx + 2, cy - 14), (cx + 9, cy - 7)]),
            REEF_STRIPE, ow=0.8)
    cv.part(lambda s, c: ellipse(s, c, (cx, cy), 13, 10), REEF, spec=0.55)
    for x, ry in ((1.5, 9.6), (7.2, 8.0)):
        cv.part(lambda s, c, x=x, ry=ry: ellipse(s, c, (cx + x, cy), 2.1, ry), REEF_STRIPE,
                ink=None, bevel=1.0)
    cv.part(lambda s, c: ellipse(s, c, (cx + 1, cy + 4.5), 3.6, 2.0, 0.4), REEF_FIN, ow=0.6)
    _eye(cv, (cx - 6.5, cy - 2), 3.0, look=-1)
    cv.flat(lambda s: thick(s, INK, [(cx - 12.6, cy + 2.4), (cx - 10.6, cy + 3.2)], 0.7))
    return cv.done()


def reef_fish(f, right=False):
    return _facing(("reef", f % 3), lambda: _reef_fish(f % 3), right)


FLY_BODY, FLY_BACK, FLY_FIN = (196, 218, 238), (64, 108, 178), (220, 238, 255)


def _flying_fish(f):
    cv = Canvas(48, 36)
    cx, cy = 22.0, 20.0
    spread = f == 0

    def fin(front):
        tips = ([(cx + 10, cy - 15), (cx + 17, cy - 12), (cx + 12, cy - 3)] if spread else
                [(cx + 12, cy - 6), (cx + 17, cy - 3), (cx + 11, cy)])
        off = 0 if front else 3
        cv.part(lambda s, c: poly(s, c, [(cx - 3 + off, cy - 1)] +
                                  [(x + off, y - (0 if front else 2)) for x, y in tips]),
                FLY_FIN, ink=(110, 150, 200), ow=0.6, alpha=230, bevel=1.2)
    fin(False)
    cv.part(lambda s, c: poly(s, c, [(cx + 12, cy), (cx + 22, cy - 8), (cx + 18, cy),
                                     (cx + 22, cy + 8)]), FLY_BACK, ow=0.8)
    cv.part(lambda s, c: ellipse(s, c, (cx, cy), 15, 6.8), FLY_BODY, spec=0.7,
            bands=[(cy - 8, cy - 1.2, FLY_BACK)])
    _eye(cv, (cx - 9.5, cy - 1.6), 2.6, look=-1)
    fin(True)
    return cv.done()


def flying_fish(f, vy, right=False):
    """Nose up while it rises, down as it falls: the arc of a leap."""
    base = _facing(("flyfish", f % 2), lambda: _flying_fish(f % 2), right)
    k = max(-1.0, min(1.0, -vy / 10.0))
    angle = int(round(k * 6)) * 15
    return _turned(("flyfish", f % 2, right), base, -angle if not right else angle)


MAGMA, MAGMA_HOT, MAGMA_FIN = (98, 52, 40), (255, 170, 50), (255, 206, 90)


def _magma_fish():
    cv = Canvas(44, 32)
    cx, cy = 20.0, 16.0
    cv.part(lambda s, c: poly(s, c, [(cx + 10, cy), (cx + 21, cy - 8), (cx + 17, cy),
                                     (cx + 21, cy + 8)]), MAGMA_FIN, ink=(170, 50, 10), ow=0.7,
            amb=0.8)
    cv.part(lambda s, c: poly(s, c, [(cx - 6, cy - 7), (cx + 1, cy - 14), (cx + 4, cy - 10),
                                     (cx + 8, cy - 13), (cx + 9, cy - 6)]), MAGMA_FIN,
            ink=(170, 50, 10), ow=0.7, amb=0.8)
    cv.part(lambda s, c: ellipse(s, c, (cx, cy), 13, 9), MAGMA, spec=0.3)
    cv.flat(lambda s: [thick(s, MAGMA_HOT, line, 1.5) for line in (
        [(cx - 4, cy - 7), (cx - 1, cy - 2), (cx - 3, cy + 3), (cx, cy + 7)],
        [(cx + 3, cy - 8), (cx + 5, cy - 2), (cx + 8, cy + 1)],
        [(cx + 5, cy - 2), (cx + 4, cy + 5)])])
    cv.part(lambda s, c: circle(s, c, (cx - 6.5, cy - 2), 2.8), (255, 232, 120), ow=0.6, amb=0.9)
    cv.flat(lambda s: ellipse(s, INK, (cx - 7, cy - 2), 0.8, 2.0))
    return cv.done()


def magma_fish(rising):
    """Nose up as it leaps, nose down as it drops back into the lava."""
    base = _cached("magma", _magma_fish)
    return _turned("magma", base, -90 if rising else 90)


# ==========================================
# OCTOPUS
# ==========================================
OCTO, OCTO_LT = (156, 84, 194), (216, 154, 232)


def _octopus(shut):
    cv = Canvas(44, 48)
    cx, hy = 22.0, 16.0

    def arms(s, c):
        for k in range(5):
            bx = cx - 8 + k * 4
            pts = []
            for v in range(9):
                t = v / 8
                if shut:            # gathered into a point: jetting
                    x = bx + (cx - bx) * t * 0.8
                    y = hy + 8 + t * 24
                else:               # trailing and curling: drifting
                    x = bx + (k - 2) * 4.2 * t + math.sin(t * 4 + k) * 2.4 * t
                    y = hy + 8 + t * 19
                pts.append((x, y))
            for j in range(8):
                capsule(s, c, pts[j], pts[j + 1], 2.3 * (1 - 0.6 * j / 8))
    cv.part(arms, mul(OCTO, 0.9), spec=0.3)
    rx, ry = (10, 15) if shut else (12, 13)
    cv.part(lambda s, c: ellipse(s, c, (cx, hy), rx, ry), OCTO, spec=0.55)
    cv.part(lambda s, c: [circle(s, c, (cx + dx, hy + dy), rr) for dx, dy, rr in
                          ((-5, -7, 1.6), (3, -9, 1.3), (6, -4, 1.1), (-1, -3, 0.9))],
            OCTO_LT, ink=None, bevel=0.8, amb=0.75)
    _eye(cv, (cx - 4.5, hy + 3), 3.2, look=-0.4)
    _eye(cv, (cx + 4.0, hy + 3), 3.2, look=-0.4)
    return cv.done()


def octopus(shut):
    return _cached(("octo", bool(shut)), lambda: _octopus(bool(shut)))


# ==========================================
# CANNONBALL (bullet)
# ==========================================
def cannonball():
    def build():
        cv = Canvas(30, 30)
        cv.part(lambda s, c: circle(s, c, (15, 15), 11.5), (44, 46, 58), ink=(14, 14, 20),
                ow=0.8, spec=0.9, shine=10)
        return cv.done()
    return _cached("cannonball", build)


def smoke_puff(alpha):
    def build():
        cv = Canvas(20, 20)
        cv.part(lambda s, c: circle(s, c, (10, 10), 8), (196, 196, 204), ink=None, amb=0.75)
        return cv.done()
    base = _cached("puff", build)
    a = int(alpha) // 32 * 32
    return _cached(("puff", a), lambda: (lambda s: (s.set_alpha(a), s)[1])(base.copy()))


# ==========================================
# SKELETON
# ==========================================
BONE, BONE_DK, EMBER = (240, 232, 210), (178, 166, 140), (255, 126, 44)


def _bone(s, c, a, b, r):
    """A bone: a rod with knobs at both ends."""
    capsule(s, c, a, b, r)
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * r * 0.7, dx / ln * r * 0.7
    for p in (a, b):
        circle(s, c, (p[0] + nx, p[1] + ny), r * 1.05)
        circle(s, c, (p[0] - nx, p[1] - ny), r * 1.05)


def _skull(cv, c, r, dim=False):
    cv.part(lambda s, col: (circle(s, col, c, r),
                            rrect(s, col, c[0] - r * 0.95, c[1] + r * 0.35, r * 1.35, r * 0.75,
                                  r * 0.25)), BONE, spec=0.3)
    eye = mul(EMBER, 0.6) if dim else EMBER
    cv.flat(lambda s: [(ellipse(s, (30, 22, 24), (c[0] + dx, c[1] - r * 0.05), r * 0.27, r * 0.33),
                        circle(s, eye, (c[0] + dx, c[1]), r * 0.13))
                       for dx in (-r * 0.5, r * 0.1)])
    cv.flat(lambda s: (poly(s, (40, 30, 30), [(c[0] - r * 0.35, c[1] + r * 0.3),
                                              (c[0] - r * 0.2, c[1] + r * 0.5),
                                              (c[0] - r * 0.5, c[1] + r * 0.5)]),
                       [thick(s, BONE_DK, [(c[0] - r * 0.85 + k * r * 0.3, c[1] + r * 0.62),
                                           (c[0] - r * 0.85 + k * r * 0.3, c[1] + r * 0.98)],
                              r * 0.08) for k in range(4)]))


def _skeleton(i):
    cv = Canvas(40, 50)
    cx, fy = 20.0, 49.5
    p = 2 * math.pi * i / 4
    s_ = math.sin(p)
    hip = (cx + 1, fy - 17)
    for k, ang in ((0.8, -22 * s_), (1.0, 22 * s_)):
        a = math.radians(ang)
        knee = (hip[0] + math.sin(a) * 8, hip[1] + math.cos(a) * 8)
        foot = (knee[0] + math.sin(a * 0.4) * 8, knee[1] + math.cos(a * 0.4) * 7.5)
        cv.part(lambda s, c, knee=knee, foot=foot: (_bone(s, c, hip, knee, 1.3),
                                                    _bone(s, c, knee, foot, 1.2),
                                                    ellipse(s, c, (foot[0] - 1.8, foot[1] + 0.8),
                                                            3.2, 1.6)),
                mul(BONE, k), spec=0.25)
    sh = (cx + 1.5, fy - 32)
    cv.part(lambda s, c: _bone(s, c, sh, (sh[0] + 6 * s_ * 0.5 + 2, sh[1] + 12), 1.1),
            mul(BONE, 0.8), spec=0.25)
    cv.part(lambda s, c: (capsule(s, c, hip, (cx + 1.5, fy - 33), 1.5),
                          ellipse(s, c, hip, 5.5, 2.8)), BONE, spec=0.25)

    def ribs(s, c):
        for j in range(3):
            y = fy - 30.5 + j * 3.6
            w = 6.2 - j * 0.8
            thick(s, c, [(cx + 2.5, y - 0.6), (cx - w * 0.5, y - 0.2), (cx - w, y + 1.6)], 1.4)
    cv.part(ribs, BONE, spec=0.25, ow=0.8)
    cv.part(lambda s, c: _bone(s, c, sh, (sh[0] - 6 * s_ * 0.5 - 3, sh[1] + 12), 1.1), BONE,
            spec=0.25)
    _skull(cv, (cx - 1, fy - 40), 7.8)
    return cv.done()


def skeleton(i, right=False):
    return _facing(("skel", i % 4), lambda: _skeleton(i % 4), right)


def bones():
    def build():
        cv = Canvas(42, 26)
        for a, b, r in (((6, 22), (26, 18), 1.4), ((14, 24), (34, 21), 1.3),
                        ((10, 17), (24, 24), 1.2), ((24, 16), (36, 24), 1.2)):
            cv.part(lambda s, c, a=a, b=b, r=r: _bone(s, c, a, b, r), BONE, spec=0.25)
        cv.part(lambda s, c: [thick(s, c, [(18 + k * 3, 21), (16 + k * 3, 24)], 1.2)
                              for k in range(3)], BONE, spec=0.25)
        _skull(cv, (21, 13), 7.0, dim=True)
        return cv.done()
    return _cached("bones", build)


# ==========================================
# CINDER BAT
# ==========================================
BAT, BAT_WING = (66, 54, 62), (92, 70, 82)


def _bat(state):
    if state == "hang":                     # folded, upside down, ember eyes open
        cv = Canvas(28, 34)
        cx = 14.0
        cv.flat(lambda s: (thick(s, (40, 32, 36), [(cx - 2, 1), (cx - 2, 5)], 1.0),
                           thick(s, (40, 32, 36), [(cx + 2, 1), (cx + 2, 5)], 1.0)))
        cv.part(lambda s, c: ellipse(s, c, (cx, 17), 9, 12), BAT_WING, spec=0.3)
        cv.part(lambda s, c: (poly(s, c, [(cx - 6, 27), (cx - 4, 33), (cx - 1.5, 27.5)]),
                              poly(s, c, [(cx + 6, 27), (cx + 4, 33), (cx + 1.5, 27.5)]),
                              circle(s, c, (cx, 24), 6)), BAT, spec=0.3)
        cv.flat(lambda s: [circle(s, EMBER, (cx + dx, 25.5), 1.6) for dx in (-2.6, 2.6)])
        return cv.done()
    cv = Canvas(56, 36)
    cx, cy = 28.0, 18.0
    up = state == "up"

    def wings(s, c):
        for side in (-1, 1):
            tip = (cx + side * 26, cy - 13 if up else cy + 9)
            elbow = (cx + side * 14, cy - 14 if up else cy - 4)
            low = []
            for k in range(4):                   # the scalloped trailing edge
                t = (k + 1) / 4
                low.append((tip[0] + (cx + side * 4 - tip[0]) * t,
                            tip[1] + (cy + 5 - tip[1]) * t + (3 if up else 2) * math.sin(math.pi * t)))
            poly(s, c, [(cx + side * 3, cy - 3), elbow, tip] + low)
    cv.part(wings, BAT_WING, spec=0.3, bevel=2.0)
    cv.flat(lambda s: [thick(s, mul(BAT_WING, 0.7), [(cx + side * 4, cy - 2),
                                                     (cx + side * 14, cy - 14 if up else cy - 4),
                                                     (cx + side * 26, cy - 13 if up else cy + 9)],
                             0.7) for side in (-1, 1)])
    cv.part(lambda s, c: (poly(s, c, [(cx - 6, cy - 4), (cx - 4, cy - 12), (cx - 1.5, cy - 5)]),
                          poly(s, c, [(cx + 6, cy - 4), (cx + 4, cy - 12), (cx + 1.5, cy - 5)]),
                          ellipse(s, c, (cx, cy), 7, 8)), BAT, spec=0.35)
    cv.flat(lambda s: ([circle(s, EMBER, (cx + dx, cy - 1.5), 1.8) for dx in (-3, 3)],
                       [circle(s, (255, 230, 170), (cx + dx, cy - 2), 0.6) for dx in (-3, 3)],
                       [poly(s, (255, 255, 245), [(cx + dx - 0.8, cy + 3.5), (cx + dx + 0.8, cy + 3.5),
                                                  (cx + dx, cy + 5.6)]) for dx in (-1.8, 1.8)]))
    return cv.done()


def bat(state):
    return _cached(("bat", state), lambda: _bat(state))


# ==========================================
# LIFTS
# ==========================================
def lift(n_tiles, stone=False):
    def build():
        w = n_tiles * 40
        cv = Canvas(w, 14)
        if stone:
            col = (150, 144, 140)
            cv.part(lambda s, c: rrect(s, c, 0.5, 0.5, w - 1, 12, 3), col, bevel=3)
            cv.flat(lambda s: [thick(s, mul(col, 0.7), [(x, 2), (x, 11)], 0.7)
                               for x in range(40, w, 40)])
        else:
            wood = (186, 126, 68)
            cv.part(lambda s, c: rrect(s, c, 0.5, 0.5, w - 1, 12, 3), wood, bevel=3, spec=0.25)
            cv.flat(lambda s: ([thick(s, mul(wood, 0.66), [(x, 2), (x, 11)], 0.6)
                                for x in range(20, w, 20)],
                               [circle(s, (70, 52, 40), (x + dx, 6.5), 0.7)
                                for x in range(0, w, 20) for dx in (3, 17)]))
            for x in (1.5, w - 7.5):
                cv.part(lambda s, c, x=x: rrect(s, c, x, 0.5, 6, 12, 1.5), (150, 156, 166),
                        ow=0.7, bevel=1.5, spec=0.6)
        return cv.done()
    return _cached(("lift", n_tiles, stone), build)


# ==========================================
# SMASHER (from Aiden's picture, in our own carving)
# ==========================================
SM_STONE, SM_INK, SM_MOSS = (152, 152, 140), (50, 50, 48), (98, 152, 70)
SM_EYE = {"calm": (255, 184, 64), "alert": (255, 236, 130), "angry": (255, 120, 40)}


def _smasher(face):
    """72 px of carved stone on an 84 px canvas (6 px spare round it). Its look
    tells you what it is about to do: dozing, wide-eyed (it shudders), furious."""
    cv = Canvas(84, 84)
    x0, y0, sz = 6.0, 6.0, 72.0
    cv.part(lambda s_, c: rrect(s_, c, x0, y0, sz, sz, 9), SM_STONE, ink=SM_INK, ow=1.1,
            bevel=8, spec=0.25)
    cv.part(lambda s_, c: rrect(s_, c, x0 + 7, y0 + 9, sz - 14, sz - 16, 6), mul(SM_STONE, 0.9),
            ink=None, bevel=3, amb=0.55)
    cv.flat(lambda s_: [thick(s_, mul(SM_STONE, 0.62), line, 0.8) for line in (
        [(x0 + 9, y0 + 52), (x0 + 13, y0 + 57), (x0 + 11, y0 + 63)],
        [(x0 + 62, y0 + 12), (x0 + 58, y0 + 18), (x0 + 61, y0 + 22)],
        [(x0 + 50, y0 + 64), (x0 + 55, y0 + 60)])])
    # moss along the top, and the iron rings the chains hold
    cv.part(lambda s_, c: [circle(s_, c, (x0 + 8 + k * 7.6, y0 + 2 + (k % 3) * 1.4), 4.2 + (k % 2) * 1.3)
                           for k in range(8) if k not in (1, 7)], SM_MOSS, ink=mul(SM_MOSS, 0.45),
            ow=0.7, spec=0.2)
    for rx in (x0 + 14, x0 + sz - 14):
        cv.part(lambda s_, c, rx=rx: (circle(s_, c, (rx, y0 + 1), 4.2),
                                      circle(s_, (0, 0, 0, 0), (rx, y0 + 1), 2.2)),
                (128, 132, 142), ink=(40, 40, 46), ow=0.7, spec=0.7)
    eye = SM_EYE[face]
    open_ = {"calm": 2.2, "alert": 6.0, "angry": 3.6}[face]
    slant = {"calm": 1.5, "alert": 3.0, "angry": 6.5}[face]
    # glowing eyes in carved sockets, brows of stone over them
    for ex, side in ((x0 + 22, 1), (x0 + 50, -1)):      # brows low on the inside: a glare
        cv.part(lambda s_, c, ex=ex: rrect(s_, c, ex - 9, y0 + 24, 18, 13, 5), (34, 30, 30),
                ink=None, bevel=2, amb=0.9)
        cv.soft(lambda s_, ex=ex: circle(s_, (*eye, 70), (ex, y0 + 31), 9))
        cv.part(lambda s_, c, ex=ex: ellipse(s_, c, (ex, y0 + 31), 6.5, open_), eye, ink=None,
                amb=0.95, spec=0.6)
        cv.part(lambda s_, c, ex=ex, side=side:
                thick(s_, c, [(ex - 10 * side, y0 + 18), (ex + 9 * side, y0 + 18 + slant)], 4.2),
                mul(SM_STONE, 1.1), ink=SM_INK, ow=0.8, bevel=2)
    # a carved grimace with square teeth
    mh = {"calm": 7.0, "alert": 11.0, "angry": 15.0}[face]
    cv.part(lambda s_, c: rrect(s_, c, x0 + 15, y0 + 46, 42, mh, 3.5), (36, 30, 30), ink=SM_INK,
            ow=0.8, bevel=2, amb=0.9)
    teeth = mul(SM_STONE, 1.18)
    for k in range(5):
        tx = x0 + 17.5 + k * 8
        cv.part(lambda s_, c, tx=tx: rrect(s_, c, tx, y0 + 46.5, 6.4, min(4.5, mh * 0.45), 1),
                teeth, ink=None, bevel=1, amb=0.7)
        if mh > 9:
            cv.part(lambda s_, c, tx=tx: rrect(s_, c, tx, y0 + 46 + mh - 4.4, 6.4, 4.0, 1),
                    teeth, ink=None, bevel=1, amb=0.7)
    return cv.done()


def smasher(face):
    """face: calm (hanging, or climbing back), alert (shuddering), angry (dropping)."""
    return _cached(("smasher", face), lambda: _smasher(face))


def chain():
    """Two links of iron chain, a ring and one seen edge-on, 24 px tall."""
    def build():
        cv = Canvas(12, 26)
        cv.part(lambda s_, c: (ellipse(s_, c, (6, 7), 4.6, 6.6), ellipse(s_, (0, 0, 0, 0), (6, 7), 2.2, 4.2)),
                (118, 122, 132), ink=(36, 36, 42), ow=0.7, spec=0.7)
        cv.part(lambda s_, c: rrect(s_, c, 4.6, 12.5, 2.8, 13, 1.4), (100, 104, 114), ink=(36, 36, 42),
                ow=0.7, spec=0.6)
        return cv.done()
    return _cached("chain", build)


def prewarm():
    """Build every creature frame once (a fraction of a second)."""
    for i in range(4):
        snail(i)
        skeleton(i)
    for f in (0, 1):
        winged_snail(f)
        pillbug(f)
        burr(f)
        squirrel(f)
        octopus(f)
    for k in range(8):
        snail_shell(k)
        rolled_bug(k)
    for f in range(3):
        crow(f)
        reef_fish(f)
    for f in (0, 1):
        for vy in range(-12, 13, 2):
            flying_fish(f, vy)
    for rising in (True, False):
        magma_fish(rising)
    for k in range(12):
        nut(k / 4)
    cannonball()
    for a in range(0, 256, 32):
        smoke_puff(a)
    bones()
    for st in ("hang", "up", "down"):
        bat(st)
    for face in ("calm", "alert", "angry"):
        smasher(face)
    chain()
