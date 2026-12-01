"""Painted backgrounds and lit, film-style art for the platformer.

Aiden's picture (Gemini_Generated_super_mario_Aiden_imagination.jpeg) set the
target: soft sunlight, a hazy painted distance, rounded shapes that look sculpted,
leaves everywhere and a blurred foreground. This module is how a 2D pygame game
gets close to that:

* Backgrounds are paintings (art/backgrounds/bg_<theme>.png, made in Gemini from
  art/GEMINI_PROMPTS.md), scrolled slowly behind the level and mirrored end to end
  so they never run out.
* Everything else is drawn here in code, SS times too big, and lit: a shape's
  silhouette is "inflated" into a soft dome (a distance transform gives its height)
  and shaded from a light at the top left, then shrunk back down. That is what
  gives the clay-like 3D look and the clean edges.
* All of it is drawn once and cached. The game only blits.

Nothing here touches gameplay: sizes on screen follow the hitboxes in
platformer.py, and platformer.py falls back to its plain drawing for anything this
module does not cover (or when a picture is missing).
"""
import math
import os
import random
import zlib

import numpy as np
import pygame
import pygame.gfxdraw as gfx

import levels as LV

try:
    import cv2
except ImportError:                       # the hand tracker needs cv2, so it is
    cv2 = None                            # always there in practice

HERE = os.path.dirname(os.path.abspath(__file__))
BG_DIR = os.path.join(HERE, "art", "backgrounds")
SS = 4                                    # every sprite is drawn 4x, then smoothed
TILE = 40
INK = (40, 28, 32)                        # outline colour
WHITE = (255, 255, 255, 255)
BG_PARALLAX = 0.16                        # the painting moves this much per px of camera
FG_PARALLAX = 1.35                        # and the blurred leaves in front, this much


def _norm(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


LIGHT = _norm((-0.5, -0.75, 0.8))         # from the top left, towards the viewer
HALF = _norm((LIGHT[0], LIGHT[1], LIGHT[2] + 1.0))


def mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def mul(c, k):
    return tuple(max(0, min(255, int(round(v * k)))) for v in c[:3])


def _hash(*args):
    return zlib.crc32(repr(args).encode()) & 0xFFFFFFFF


def _fin(surf, alpha=True):
    """Convert for fast blitting once there is a display (never in a bare test)."""
    if pygame.display.get_surface() is None:
        return surf.copy()
    return surf.convert_alpha() if alpha else surf.convert()


# ==========================================
# LIGHTING
# ==========================================
def _lit_rgb(alpha, base, bevel=None, amb=0.45, spec=0.35, shine=24.0):
    """Colour a silhouette as a rounded, lit solid.

    alpha is a (w, h) mask. Its distance-to-edge, pushed through a quarter circle,
    is a height field: a dome for a full bevel, a pillow with a flat top for a
    small one. Normals from that height, a light at the top left and a little
    specular give the shading. The flat top keeps exactly the base colour, so the
    colours chosen in this file are the colours you see."""
    m = (alpha > 0).astype(np.uint8)
    if cv2 is not None:
        d = cv2.distanceTransform(m, cv2.DIST_L2, 5)
    else:
        d = m.astype(np.float32) * 3.0
    r = float(bevel) if bevel else max(1.0, float(d.max()))
    t = np.clip(d / r, 0.0, 1.0)
    h = np.sqrt(1.0 - (1.0 - t) ** 2) * r
    gx, gy = np.gradient(h)
    inv = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    nx, ny, nz = -gx * inv, -gy * inv, inv
    diff = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0.0, 1.0)
    flat = amb + (1.0 - amb) * LIGHT[2]
    k = (amb + (1.0 - amb) * diff) / flat
    sp = np.clip(nx * HALF[0] + ny * HALF[1] + nz * HALF[2], 0.0, 1.0) ** shine * spec
    sp_flat = HALF[2] ** shine * spec
    out = np.empty(alpha.shape + (3,), np.float32)
    for i in range(3):
        out[..., i] = base[i] * k + 255.0 * (sp - sp_flat)
    return np.clip(out, 0, 255).astype(np.uint8)


def _surf(rgb, alpha):
    w, h = alpha.shape
    s = pygame.Surface((w, h), pygame.SRCALPHA)
    px = pygame.surfarray.pixels3d(s)
    px[...] = rgb
    del px
    pa = pygame.surfarray.pixels_alpha(s)
    pa[...] = alpha
    del pa
    return s


# ---------- drawing in design px onto an SS canvas ----------
def _p(pt):
    return (pt[0] * SS, pt[1] * SS)


def circle(s, col, c, r):
    pygame.draw.circle(s, col, _p(c), max(1.0, r * SS))


def _ell_pts(c, rx, ry, ang=0.0, n=40, k=1.0):
    ca, sa = math.cos(ang), math.sin(ang)
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        pts.append(((c[0] + ex * ca - ey * sa) * k, (c[1] + ex * sa + ey * ca) * k))
    return pts


def ellipse(s, col, c, rx, ry, ang=0.0):
    pygame.draw.polygon(s, col, _ell_pts(c, rx, ry, ang, k=SS))


def poly(s, col, pts):
    pygame.draw.polygon(s, col, [_p(p) for p in pts])


def capsule(s, col, a, b, r):
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(dx, dy) or 1e-6
    nx, ny = -dy / ln * r, dx / ln * r
    poly(s, col, [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny),
                  (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])
    circle(s, col, a, r)
    circle(s, col, b, r)


def thick(s, col, pts, w):
    for a, b in zip(pts, pts[1:]):
        capsule(s, col, a, b, w / 2)


def rrect(s, col, x, y, w, h, rad):
    pygame.draw.rect(s, col, pygame.Rect(round(x * SS), round(y * SS),
                                         round(w * SS), round(h * SS)),
                     border_radius=max(0, int(rad * SS)))


class Canvas:
    """A sprite drawn at SS times its size, in design px, then smoothed down."""

    def __init__(self, w, h):
        self.w, self.h = int(w), int(h)
        self.surf = pygame.Surface((self.w * SS, self.h * SS), pygame.SRCALPHA)
        self._mask = pygame.Surface(self.surf.get_size(), pygame.SRCALPHA)

    def part(self, draw, base, ink=INK, ow=1.0, bevel=None, amb=0.45, spec=0.35,
             shine=24.0, alpha=255, bands=None):
        """One lit shape. draw(mask, colour) paints its silhouette; it gets an
        outline of ow design px (none if ink is None) and is shaded as a dome.
        bands: [(y_from, y_to, colour)] in design px recolour horizontal stripes
        of it (a striped jumper) while keeping the one, continuous shading."""
        mk = self._mask
        mk.fill((0, 0, 0, 0))
        draw(mk, WHITE)
        a = pygame.surfarray.array_alpha(mk)
        cols = np.nonzero(a.any(axis=1))[0]
        if not len(cols):
            return
        rows = np.nonzero(a.any(axis=0))[0]
        pad = int(math.ceil(ow * SS)) + 2
        x0, x1 = max(0, cols[0] - pad), min(a.shape[0], cols[-1] + pad + 1)
        y0, y1 = max(0, rows[0] - pad), min(a.shape[1], rows[-1] + pad + 1)
        crop = np.ascontiguousarray(a[x0:x1, y0:y1])
        if ink is not None and ow > 0 and cv2 is not None:
            k = max(1, int(round(ow * SS)))
            ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
            grown = cv2.dilate(crop, ker)
            if alpha < 255:
                grown = (grown.astype(np.uint16) * alpha // 255).astype(np.uint8)
            self.surf.blit(_surf(np.array(ink[:3], np.uint8), grown), (x0, y0))
        if bands:
            grey = 200.0
            rgb = _lit_rgb(crop, (grey, grey, grey), bevel * SS if bevel else None, amb,
                           spec, shine).astype(np.float32)
            ys = (y0 + np.arange(crop.shape[1])) / SS
            col = np.tile(np.array(base[:3], np.float32), (len(ys), 1))
            for b0, b1, bc in bands:
                col[(ys >= b0) & (ys < b1)] = bc[:3]
            rgb = np.clip(rgb * col[None, :, :] / grey, 0, 255).astype(np.uint8)
        else:
            rgb = _lit_rgb(crop, base, bevel * SS if bevel else None, amb, spec, shine)
        if alpha < 255:
            crop = (crop.astype(np.uint16) * alpha // 255).astype(np.uint8)
        self.surf.blit(_surf(rgb, crop), (x0, y0))

    def flat(self, draw):
        """Details painted straight on (draw(surface) in design px helpers)."""
        draw(self.surf)

    def soft(self, draw):
        """Translucent details: painted on a layer, then blended."""
        layer = pygame.Surface(self.surf.get_size(), pygame.SRCALPHA)
        draw(layer)
        self.surf.blit(layer, (0, 0))

    def done(self):
        return _fin(pygame.transform.smoothscale(self.surf, (self.w, self.h)))


# ==========================================
# BACKGROUNDS (the Gemini paintings)
# ==========================================
_BG = {}


def _unmark(img):
    """Paint out the small sparkle Gemini stamps in the bottom-right corner."""
    if cv2 is None:
        return img
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    mask[int(h * 0.87):int(h * 0.992), int(w * 0.94):int(w * 0.996)] = 255
    return cv2.inpaint(img, mask, 7, cv2.INPAINT_TELEA)


def background(theme, height):
    """(image, mirrored image) scaled to height, or None if there is no picture."""
    key = (theme, height)
    if key in _BG:
        return _BG[key]
    res = None
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        path = os.path.join(BG_DIR, f"bg_{theme}{ext}")
        if os.path.exists(path) and cv2 is not None:
            img = cv2.imread(path, cv2.IMREAD_COLOR)
            if img is None:
                continue
            img = _unmark(img)
            h, w = img.shape[:2]
            nw = max(1, round(w * height / h))
            img = cv2.resize(img, (nw, height), interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            surf = _fin(pygame.image.frombuffer(rgb.tobytes(), (nw, height), "RGB"),
                        alpha=False)
            res = (surf, pygame.transform.flip(surf, True, False))
            break
    _BG[key] = res
    return res


def draw_background(screen, pair, ox, top):
    """Scroll the painting slowly. Every other copy is mirrored, so the joins
    always match and a level of any length never runs out of picture."""
    img, flipped = pair
    w = img.get_width()
    shift = ox * BG_PARALLAX
    k = int(shift // w)
    x = -(shift - k * w)
    while x < screen.get_width():
        screen.blit(img if k % 2 == 0 else flipped, (int(x), top))
        x += w
        k += 1


# ==========================================
# THE HERO
# ==========================================
# Aiden as the hero, drawn from a photo of him (art/heros/, which git ignores):
# curly dark-brown hair with a fringe, big brown eyes and a wide grin. His face
# and hair never change; HERO_LOOKS dresses him, and HERO_LOOK is the outfit the
# game uses.
FACE_COLS = dict(
    skin=(240, 196, 160), hair=(76, 46, 30), hair_lt=(128, 86, 56), iris=(84, 52, 32),
    mouth=(124, 32, 44), tongue=(236, 116, 122), teeth=(255, 255, 250),
    blush=(255, 128, 120), label=(46, 56, 92),
)
DINO = ((92, 150, 216), (80, 184, 170))          # the dinosaurs on his pyjamas
CAP_RED, CAP_INK = (218, 40, 46), (110, 12, 22)  # his red cap, with a stitched A
_SNOW = (250, 250, 250)
_J_BLUE, _J_CREAM, _J_GREY, _J_RIB = (142, 172, 210), (244, 240, 230), (150, 154, 164), (118, 156, 208)
_KIT = (216, 44, 48)
_TEAL, _TEAL_DK = (44, 156, 172), (32, 122, 138)

# An outfit: the jumper (a base colour, stripes as fractions of its height), the
# sleeve as pieces from shoulder (0) to hand (1) with how baggy each is, the legs
# as pieces from hip (0) through the knee (0.5) to the ankle (1), the shoes, and
# extras: the cap, a cape, a backpack, a hood, a pocket, a star, the jumper's
# patch, the dinosaurs on his pyjamas.
_PHOTO: dict = dict(
    torso=_J_GREY, bands=((0.0, 0.36, _J_BLUE), (0.36, 0.64, _J_CREAM), (0.9, 1.0, _J_RIB)),
    collar=_J_RIB, patch=True,
    sleeve=((0.0, 0.42, _J_CREAM, 1.0), (0.4, 0.68, _J_GREY, 0.97), (0.66, 0.76, _J_RIB, 1.02)),
    legs=((0.0, 1.0, (236, 240, 247), 1.0),), dinos=True,
    shoe=(64, 120, 214), sole=(248, 248, 248))
# Numbered 1-5 in this order, as on the outfit sheet: --hero picks one by number or name.
HERO_LOOKS: dict[str, dict] = {
    "pyjamas": dict(_PHOTO, cap=True),                    # 1 what he wore in the photo, with his A cap
    "caped": dict(_PHOTO, cap=True, cape=(204, 32, 44)),  # 2 playing superhero in them
    "football": dict(                                     # 3 his football kit
        cap=True, torso=_KIT, bands=((0.9, 1.0, _SNOW),), collar=_SNOW, star=True,
        sleeve=((0.0, 0.44, _KIT, 1.12), (0.4, 0.5, _SNOW, 1.14)),
        legs=((0.0, 0.34, _SNOW, 1.22), (0.62, 0.95, _KIT, 1.0)),
        shoe=(36, 36, 44), sole=_SNOW),
    "explorer": dict(                                     # 4 off exploring, with a backpack
        cap=True, torso=_TEAL, bands=((0.9, 1.0, _TEAL_DK),), collar=_TEAL_DK, hood=True,
        pocket=True, sleeve=((0.0, 0.7, _TEAL, 1.0), (0.68, 0.78, _TEAL_DK, 1.04)),
        legs=((0.0, 0.4, (200, 174, 124), 1.22), (0.74, 0.95, (232, 232, 226), 1.0)),
        shoe=(120, 74, 42), sole=(66, 48, 36), pack=(238, 132, 42)),
    "photo": _PHOTO,                                      # 5 just as in the photo, no cap
}
HERO_LOOK = "football"               # the one Aiden's family chose; --hero picks another


def hero_look(choice):
    """The outfit for --hero: its number on the outfit sheet (1-5) or its name."""
    names = list(HERO_LOOKS)
    key = str(choice).strip().lower()
    if key.isdigit() and 1 <= int(key) <= len(names):
        return names[int(key) - 1]
    if key in HERO_LOOKS:
        return key
    raise ValueError(f"no hero {choice!r}: pick 1-{len(names)} or one of " + ", ".join(names))

# Design sizes, chosen so the drawn figure sits inside the hitbox in platformer.py
# (30x38 small, 30x72 big): the hair or cap may poke a few px above it, as before.
HERO_DIM = {
    False: dict(W=40, H=44, hr=10.0, neck=7.4, torso=10.5, tw=13.5, thigh=4.7,
                shin=4.5, lw=3.0, arm=8.0, aw=2.5, bw=4.6, bh=2.6),
    True: dict(W=48, H=80, hr=12.0, neck=10.5, torso=23.0, tw=18.5, thigh=12.0,
               shin=11.5, lw=4.0, arm=17.0, aw=3.2, bw=5.6, bh=3.2),
}
WALK_FRAMES = 8

# His hair, in head radii from the centre of his head, facing right: the outline
# from the nape, over the top, down to the fringe and back round behind the ear,
# then the curls that make the edge bumpy.
HAIR = [(-0.9, 0.56), (-1.06, 0.14), (-1.06, -0.36), (-0.84, -0.8), (-0.38, -1.06),
        (0.16, -1.08), (0.64, -0.9), (0.96, -0.56), (1.02, -0.3),
        (0.9, -0.22), (0.8, -0.1), (0.66, -0.28), (0.5, -0.12), (0.34, -0.3),
        (0.16, -0.16), (-0.02, -0.32), (-0.24, -0.18), (-0.44, -0.02), (-0.5, 0.3),
        (-0.64, 0.58)]
CURLS = [(-0.96, 0.38, 0.2), (-1.04, -0.06, 0.22), (-0.98, -0.5, 0.22), (-0.7, -0.88, 0.22),
         (-0.24, -1.02, 0.2), (0.24, -1.02, 0.2), (0.66, -0.84, 0.2), (0.94, -0.5, 0.18),
         (-0.78, 0.58, 0.16)]
SHINE_CURLS = [[(-0.72, -0.62), (-0.52, -0.8), (-0.3, -0.76)],
               [(0.0, -0.92), (0.24, -0.98), (0.46, -0.86)],
               [(-0.96, -0.18), (-0.92, 0.06), (-0.8, 0.2)],
               [(0.5, -0.56), (0.72, -0.62), (0.88, -0.46)],
               [(-0.36, -0.5), (-0.14, -0.6), (0.06, -0.52)]]


def _hero_pose(name, i):
    """Leg (thigh angle, knee bend) and arm angles in degrees: 0 is straight
    down, positive is forward. cape: its angle above straight back; wave: where
    its ripple is."""
    if name == "walk":
        p = 2 * math.pi * i / WALK_FRAMES
        s, c = math.sin(p), math.cos(p)
        return dict(legs=((26 * s, 50 * max(0.0, c)), (-26 * s, 50 * max(0.0, -c))),
                    arms=(-34 * s, 34 * s), ground=True, mouth="grin", cape=-32, wave=p)
    if name == "jump":
        return dict(legs=((62, 88), (-12, 36)), arms=(78, -168), ground=False, mouth="open",
                    cape=-64, wave=1.0)
    if name == "fall":
        return dict(legs=((22, 30), (-18, 46)), arms=(96, -128), ground=False, mouth="open",
                    cape=28, wave=2.0)
    if name == "duck":
        return dict(legs=((95, 165), (70, 150)), arms=(38, 12), ground=True, crouch=True,
                    mouth="grin", cape=-22, wave=0.5)
    if name == "swim":
        return (dict(legs=((24, 24), (-26, 12)), arms=(104, -150), ground=False, mouth="grin",
                     cape=2, wave=0.0) if i == 0 else
                dict(legs=((-8, 12), (16, 32)), arms=(62, 64), ground=False, mouth="grin",
                     cape=-8, wave=2.0))
    return dict(legs=((4, 6), (-4, 6)), arms=(8, -8), ground=True, mouth="grin", cape=-70,
                wave=0.0)


def _hero_frame(big, name, i=0, look="photo"):
    D, F, L = HERO_DIM[big], FACE_COLS, HERO_LOOKS[look]
    P = _hero_pose(name, i)
    extra = (24 if big else 14) if L.get("cape") else 0   # room for a cape streaming back
    W, H = D["W"] + 2 * extra, D["H"]
    cv = Canvas(W, H)
    fx, fy = W / 2 - 1.5, H - 0.6          # under his feet; the nose sticks out front
    crouch = P.get("crouch", False)
    r, tw = D["hr"], D["tw"]

    def leg_pts(th, bend):
        a1, a2 = math.radians(th), math.radians(th - bend)
        knee = (math.sin(a1) * D["thigh"], math.cos(a1) * D["thigh"])
        ank = (knee[0] + math.sin(a2) * D["shin"], knee[1] + math.cos(a2) * D["shin"])
        return knee, ank

    legs = [leg_pts(*lg) for lg in P["legs"]]
    low = max(l[1][1] for l in legs) if P["ground"] else D["thigh"] + D["shin"]
    hip = (fx, fy - low - D["bh"] * 1.05)
    torso = D["torso"] * (0.62 if crouch else 1.0)
    top = hip[1] - torso
    th = torso + D["lw"] * 0.7             # the jumper comes down over his hips
    head = (fx + 1.0, top - D["neck"] * (0.7 if crouch else 1.0))
    hx, hy = head
    dark = 0.76

    def at(p, q, t):
        return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)

    sh_y = top + D["aw"] * 1.7
    sh_front, sh_back = (fx + tw * 0.1, sh_y), (fx - tw * 0.2, sh_y)

    def arm(sh, ang, k):
        a = math.radians(ang)
        hand = (sh[0] + math.sin(a) * D["arm"], sh[1] + math.cos(a) * D["arm"])
        aw = D["aw"]
        cv.part(lambda s, c: capsule(s, c, at(sh, hand, 0.3), at(sh, hand, 0.95), aw * 0.66),
                mul(F["skin"], k), ow=0.8)            # the bare arm, under any sleeve
        for t0, t1, col, fat in L["sleeve"]:
            cv.part(lambda s, c, t0=t0, t1=t1, fat=fat:
                    capsule(s, c, at(sh, hand, t0), at(sh, hand, t1), aw * fat),
                    mul(col, k), ow=0.9)
        cv.part(lambda s, c: circle(s, c, hand, aw * 1.08), mul(F["skin"], k), ow=0.8)

    def leg(knee, ank, k):
        kp = (hip[0] + knee[0], hip[1] + knee[1])
        ap = (hip[0] + ank[0], hip[1] + ank[1])
        hp = (hip[0], hip[1] - D["lw"] * 0.6)

        def along(t):
            return at(hp, kp, t * 2) if t <= 0.5 else at(kp, ap, t * 2 - 1)

        def piece(t0, t1, rad):
            ts = [t0] + ([0.5] if t0 < 0.5 < t1 else []) + [t1]

            def draw(s, c):
                for ta, tb in zip(ts, ts[1:]):
                    capsule(s, c, along(ta), along(tb), rad * (1.0 if tb <= 0.5 else 0.9))
            return draw

        if not any(t0 <= 0.0 and t1 >= 1.0 for t0, t1, _, _ in L["legs"]):
            cv.part(piece(0.0, 1.0, D["lw"] * 0.8), mul(F["skin"], k))      # bare legs
        for t0, t1, col, fat in L["legs"]:
            cv.part(piece(t0, t1, D["lw"] * fat), mul(col, k), spec=0.2)
        if L.get("dinos"):
            def dinos(s):
                for j, (t, p, q, off) in enumerate(((0.4, hp, kp, 0.3), (0.85, hp, kp, -0.35),
                                                    (0.45, kp, ap, 0.2))):
                    c0 = at(p, q, t)
                    col = mul(DINO[j % 2], k)
                    ellipse(s, col, (c0[0] + D["lw"] * off, c0[1]), D["lw"] * 0.36,
                            D["lw"] * 0.24, 0.5 * j)
                    circle(s, col, (c0[0] + D["lw"] * (off + 0.3), c0[1] - D["lw"] * 0.2),
                           D["lw"] * 0.15)
            cv.flat(dinos)
        foot = (ap[0] + D["bw"] * 0.35, ap[1] + D["bh"] * 0.15)
        cv.part(lambda s, c: ellipse(s, c, foot, D["bw"], D["bh"]), mul(L["shoe"], k), spec=0.5)
        cv.part(lambda s, c: ellipse(s, c, (foot[0] + D["bw"] * 0.06, foot[1] + D["bh"] * 0.72),
                                     D["bw"] * 1.02, D["bh"] * 0.36),
                mul(L["sole"], k), ow=0.6, bevel=1.0)

    # ---- back to front ----
    if L.get("cape"):                      # streams out behind him, so it goes first
        # Cloth, not a board: the centre line bends down towards hanging as it
        # goes (gravity), ripples, widens towards a rounded hem, and has folds.
        ln = D["torso"] * 0.95 + D["thigh"] * 1.2
        n_seg = 12
        pts, x, y = [], fx - tw * 0.4, top + 1.0
        step = ln / n_seg
        for j in range(n_seg + 1):
            t = j / n_seg
            pts.append((x, y, t))
            phi = math.radians(P["cape"] + (-90 - P["cape"]) * 0.45 * t
                               + 22 * t * math.sin(P["wave"] + t * 3.8))
            x, y = x - math.cos(phi) * step, y - math.sin(phi) * step
        edge_a, edge_b, folds = [], [], [[], []]
        for j, (px, py, t) in enumerate(pts):
            qx, qy, _ = pts[min(j + 1, n_seg)] if j < n_seg else pts[j]
            if j == n_seg:
                qx, qy = 2 * px - pts[j - 1][0], 2 * py - pts[j - 1][1]
            dx, dy = qx - px, qy - py
            dl = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / dl, dx / dl
            half = tw * (0.18 + 0.32 * t)
            edge_a.append((px + nx * half, py + ny * half))
            edge_b.append((px - nx * half, py - ny * half))
            for f, side in zip(folds, (0.4, -0.35)):
                f.append((px + nx * half * side, py + ny * half * side))
        px, py, _ = pts[-1]
        ex, ey = px - pts[-2][0], py - pts[-2][1]
        el = math.hypot(ex, ey) or 1.0
        hem = [(px + ex / el * tw * 0.12 * math.sin(math.pi * k / 6)
                + (edge_a[-1][0] - px) * math.cos(math.pi * k / 6),
                py + ey / el * tw * 0.12 * math.sin(math.pi * k / 6)
                + (edge_a[-1][1] - py) * math.cos(math.pi * k / 6)) for k in range(1, 6)]
        floor = fy - 0.4                   # crouching, it rests on the ground
        outline = [(px, min(py, floor)) for px, py in edge_a + hem + edge_b[::-1]]
        folds = [[(px, min(py, floor)) for px, py in f] for f in folds]
        cv.part(lambda s, c: poly(s, c, outline), mul(L["cape"], 0.92), bevel=2.2, spec=0.25)
        cv.flat(lambda s: [thick(s, mul(L["cape"], 0.7), f[3:], max(0.5, tw * 0.03))
                           for f in folds])
    arm(sh_back, P["arms"][1], dark)
    leg(*legs[1], dark)
    leg(*legs[0], 1.0)
    if L.get("pack"):                      # a backpack, behind his jumper
        pk = L["pack"]
        bx = fx - tw / 2 - tw * 0.3
        cv.part(lambda s, c: rrect(s, c, bx, top + D["aw"] * 0.6, tw * 0.52, torso * 0.78,
                                   tw * 0.16), pk, bevel=2.5, spec=0.3)
        cv.part(lambda s, c: rrect(s, c, bx - 0.2, top + D["aw"] * 0.4, tw * 0.52 + 0.4,
                                   torso * 0.28, tw * 0.14), mul(pk, 0.84), ow=0.7, bevel=1.5)

    # the jumper, its stripes and extras
    bands = [(top + f0 * th - (1 if f0 <= 0 else 0), top + f1 * th + (1 if f1 >= 1 else 0), col)
             for f0, f1, col in L.get("bands", ())]
    cv.part(lambda s, c: rrect(s, c, fx - tw / 2, top, tw, th, tw * 0.42), L["torso"],
            spec=0.25, bands=bands or None)
    if L.get("pocket"):                    # a hoodie's front pocket
        cv.part(lambda s, c: rrect(s, c, fx - tw * 0.16, top + th * 0.56, tw * 0.6, th * 0.26,
                                   tw * 0.1), mul(L["torso"], 0.86), ow=0.6, bevel=1.2)
    if L.get("patch") and big:             # the jumper's patch and stitched lettering
        cv.part(lambda s, c: rrect(s, c, fx - tw * 0.02, top + th * 0.43, tw * 0.4, th * 0.12, 0.5),
                (250, 250, 250), ink=F["label"], ow=0.6, bevel=0.8)
        cv.flat(lambda s: thick(s, (250, 252, 255), [(fx - tw * 0.05, top + th * 0.2),
                                                    (fx + tw * 0.15, top + th * 0.14),
                                                    (fx + tw * 0.35, top + th * 0.22)], 0.7))
    if L.get("star") and big:              # a star on a football shirt
        sc, sr = (fx + tw * 0.18, top + th * 0.3), tw * 0.11
        cv.part(lambda s, c: poly(s, c, [(sc[0] + sr * (1 if k % 2 == 0 else 0.45) *
                                          math.sin(math.pi * k / 5),
                                          sc[1] - sr * (1 if k % 2 == 0 else 0.45) *
                                          math.cos(math.pi * k / 5)) for k in range(10)]),
                _SNOW, ow=0.5, bevel=0.8)
    if L.get("pack"):                      # the strap over his shoulder
        cv.flat(lambda s: thick(s, mul(L["pack"], 0.72),
                                [(fx + tw * 0.04, top + 0.8), (fx - tw * 0.1, top + th * 0.45),
                                 (fx - tw * 0.38, top + th * 0.7)], D["aw"] * 0.55))
    cv.part(lambda s, c: ellipse(s, c, (fx + 0.8, top + 0.4), tw * 0.34, D["aw"] * 0.55),
            L["collar"], ow=0.7, bevel=1.0)
    if L.get("hood"):
        cv.part(lambda s, c: ellipse(s, c, (fx - tw * 0.32, top + 1.4), tw * 0.3, D["aw"] * 1.3),
                mul(L["torso"], 0.9), ow=0.8, bevel=1.5)
    if L.get("cape"):                      # tied round his neck, with a gold clasp
        cv.part(lambda s, c: capsule(s, c, (fx - tw * 0.38, top + 0.9), (fx + tw * 0.2, top + 0.7),
                                     D["aw"] * 0.42), L["cape"], ow=0.7, bevel=1.0)
        cv.part(lambda s, c: circle(s, c, (fx + tw * 0.22, top + 0.9), D["aw"] * 0.45),
                (250, 202, 70), ink=(120, 80, 10), ow=0.6, spec=0.7)

    # ---- his head ----
    cv.part(lambda s, c: circle(s, c, (hx, hy), r), F["skin"], spec=0.2, amb=0.62,
            bevel=r * 0.45)
    cv.part(lambda s, c: ellipse(s, c, (hx - r * 0.3, hy + r * 0.16), r * 0.15, r * 0.21),
            F["skin"], ow=0.7)

    def face(s):
        # big brown cartoon eyes, a sparkle in each (a white ring round them
        # read as glasses at this size)
        for (ex, ey), rx, ry in (((hx + r * 0.08, hy + r * 0.22), r * 0.11, r * 0.17),
                                 ((hx + r * 0.52, hy + r * 0.23), r * 0.12, r * 0.18)):
            ellipse(s, INK, (ex, ey), rx + r * 0.03, ry + r * 0.03)
            ellipse(s, F["iris"], (ex, ey), rx, ry)
            ellipse(s, mul(F["iris"], 0.55), (ex + r * 0.01, ey + r * 0.03), rx * 0.6, ry * 0.6)
            circle(s, (255, 255, 255), (ex + r * 0.04, ey - r * 0.07), r * 0.055)
            circle(s, (255, 255, 255), (ex - r * 0.03, ey + r * 0.07), r * 0.025)
        # the big grin: teeth on top, a bit of tongue
        low = 0.92 if P.get("mouth") == "open" else 0.82
        grin = [(hx + r * 0.18, hy + r * 0.56), (hx + r * 0.74, hy + r * 0.52),
                (hx + r * 0.66, hy + r * (low - 0.12)), (hx + r * 0.46, hy + r * low),
                (hx + r * 0.27, hy + r * (low - 0.1))]
        poly(s, INK, [(x + (x - hx - r * 0.46) * 0.12, y + (y - hy - r * 0.66) * 0.18)
                      for x, y in grin])
        poly(s, F["mouth"], grin)
        ellipse(s, F["tongue"], (hx + r * 0.47, hy + r * (low - 0.08)), r * 0.12, r * 0.06)
        poly(s, F["teeth"], [(hx + r * 0.21, hy + r * 0.57), (hx + r * 0.71, hy + r * 0.53),
                             (hx + r * 0.69, hy + r * 0.62), (hx + r * 0.24, hy + r * 0.66)])
    cv.flat(face)
    cv.soft(lambda s: (circle(s, (*F["blush"], 70), (hx - r * 0.06, hy + r * 0.52), r * 0.14),
                       circle(s, (*F["blush"], 60), (hx + r * 0.82, hy + r * 0.48), r * 0.1)))
    cv.part(lambda s, c: ellipse(s, c, (hx + r * 0.98, hy + r * 0.36), r * 0.16, r * 0.14),
            F["skin"], ow=0.6)

    def hair(s, c):
        poly(s, c, [(hx + x * r, hy + y * r) for x, y in HAIR])
        for x, y, rr in CURLS:
            circle(s, c, (hx + x * r, hy + y * r), rr * r)
    cv.part(hair, F["hair"], spec=0.4, shine=16)
    cv.flat(lambda s: [thick(s, F["hair_lt"], [(hx + x * r, hy + y * r) for x, y in curl],
                             r * 0.075) for curl in SHINE_CURLS])
    cv.flat(lambda s: [thick(s, F["hair"], [a, b], r * 0.08) for a, b in
                       (((hx - r * 0.1, hy - r * 0.02), (hx + r * 0.18, hy - r * 0.04)),
                        ((hx + r * 0.36, hy - r * 0.04), (hx + r * 0.66, hy - r * 0.01)))])

    if L.get("cap"):
        # A red baseball cap with a long brim and his initial stitched straight
        # on the front: curls escape at the back, the fringe under the brim.
        R, ccx, ccy = r * 1.14, hx - r * 0.02, hy - r * 0.1

        def crown(s, c):
            pts = [(ccx + R * math.cos(a), ccy + R * math.sin(a))
                   for a in (math.radians(192 + 160 * k / 24) for k in range(25))]
            pts += [(hx + r * 0.86, hy - r * 0.26), (hx + r * 0.2, hy - r * 0.3),
                    (hx - r * 0.5, hy - r * 0.16), (hx - r * 1.08, hy + r * 0.02)]
            poly(s, c, pts)
        cv.part(crown, CAP_RED, spec=0.35)
        cv.flat(lambda s: thick(s, mul(CAP_RED, 0.72), [(hx + r * 0.04, hy - r * 1.2),
                                                       (hx + r * 0.14, hy - r * 0.8),
                                                       (hx + r * 0.2, hy - r * 0.32)], r * 0.05))
        glyph = _font(max(6, int(round(r * 0.86)))).render("A", True, WHITE)
        br = glyph.get_bounding_rect()
        gx = (hx + r * 0.6) * SS - (br.x + br.w / 2)
        gy = (hy - r * 0.66) * SS - (br.y + br.h / 2)
        cv.part(lambda s, c: s.blit(glyph, (gx, gy)), (252, 252, 250), ink=CAP_INK, ow=0.45,
                bevel=0.7, spec=0.3)
        cv.part(lambda s, c: circle(s, c, (hx + r * 0.03, hy - r * 1.24), r * 0.1), CAP_RED,
                ink=CAP_INK, ow=0.5)

        def brim(s, c):
            poly(s, c, [(hx + r * 0.6, hy - r * 0.36), (hx + r * 1.15, hy - r * 0.38),
                        (hx + r * 1.5, hy - r * 0.32), (hx + r * 1.62, hy - r * 0.22),
                        (hx + r * 1.5, hy - r * 0.15), (hx + r * 1.12, hy - r * 0.17),
                        (hx + r * 0.6, hy - r * 0.2)])
        cv.part(brim, mul(CAP_RED, 0.84), ink=CAP_INK, ow=0.8, bevel=1.2, spec=0.3)

    arm(sh_front, P["arms"][0], 1.0)
    return cv.done()


_HERO = {}


def hero(big, name, i=0, left=False, look=None):
    """A frame of the hero: name is idle, walk (i of WALK_FRAMES), jump, fall,
    duck or swim (i of 2), in an outfit from HERO_LOOKS (HERO_LOOK unless given)."""
    look = look or HERO_LOOK
    key = (look, bool(big), name, i)
    pair = _HERO.get(key)
    if pair is None:
        spr = _hero_frame(bool(big), name, i, look)
        pair = _HERO[key] = (spr, pygame.transform.flip(spr, True, False))
    return pair[1 if left else 0]


# ==========================================
# CREATURES AND THINGS
# ==========================================
NUT, NUT_CAP, NUT_FEET = (218, 140, 70), (134, 92, 54), (88, 52, 30)


def _acorn(i, squashed=False):
    """The walker you stomp: a grumpy acorn on little feet. Faces left."""
    cv = Canvas(40, 40)
    fx, fy = 20.0, 39.5
    if squashed:
        cv.part(lambda s, c: ellipse(s, c, (fx, fy - 5), 15, 5.2), NUT, spec=0.5)
        cv.part(lambda s, c: ellipse(s, c, (fx, fy - 10), 16, 4.4), NUT_CAP)

        def xs(s):
            for ex in (fx - 6, fx + 3):
                thick(s, INK, [(ex - 2, fy - 7.5), (ex + 2, fy - 3.5)], 1.1)
                thick(s, INK, [(ex - 2, fy - 3.5), (ex + 2, fy - 7.5)], 1.1)
        cv.flat(xs)
        return cv.done()
    p = i * math.pi / 2
    l1, l2 = max(0.0, math.sin(p)) * 2.4, max(0.0, -math.sin(p)) * 2.4
    by = fy - 14 - abs(math.sin(p)) * 0.8
    cv.part(lambda s, c: ellipse(s, c, (fx + 6, fy - 2.8 - l2), 5, 3), mul(NUT_FEET, 0.8),
            ow=0.9)
    cv.part(lambda s, c: ellipse(s, c, (fx - 6, fy - 2.8 - l1), 5, 3), NUT_FEET, ow=0.9)
    cv.part(lambda s, c: ellipse(s, c, (fx, by), 13.5, 11.5), NUT, spec=0.6, shine=30)
    cv.part(lambda s, c: capsule(s, c, (fx + 1, by - 14), (fx + 3.2, by - 19.5), 1.6),
            mul(NUT_CAP, 0.85), ow=0.8)
    cv.part(lambda s, c: ellipse(s, c, (fx, by - 8.5), 15.5, 7.5), NUT_CAP)

    def scales(s):
        dk = mul(NUT_CAP, 0.68)
        for row, (yy, n) in enumerate(((by - 12.5, 4), (by - 9.2, 6), (by - 5.8, 7))):
            for k in range(n):
                xx = fx - 12 + 24 * (k + 0.5 + 0.5 * (row % 2)) / (n + 0.5)
                if ((xx - fx) / 15) ** 2 + ((yy - (by - 8.5)) / 7.5) ** 2 < 0.8:
                    thick(s, dk, [(xx - 1.4, yy - 0.6), (xx, yy + 0.7), (xx + 1.4, yy - 0.6)], 0.7)

    def face(s):
        for ex in (fx - 6, fx + 1.2):
            ellipse(s, INK, (ex, by + 1.2), 3.7, 4.5)
            ellipse(s, (255, 255, 255), (ex, by + 1.2), 3.0, 3.8)
            circle(s, INK, (ex - 1.0, by + 1.9), 1.8)
            circle(s, (255, 255, 255), (ex - 0.4, by + 1.0), 0.6)
        thick(s, (70, 34, 20), [(fx - 10.2, by - 3.4), (fx - 3.4, by - 1.2)], 1.6)
        thick(s, (70, 34, 20), [(fx - 1.6, by - 1.2), (fx + 4.8, by - 3.4)], 1.6)
        thick(s, INK, [(fx - 6.5, by + 8.0), (fx - 3.4, by + 6.8), (fx - 0.3, by + 8.0)], 1.0)
        poly(s, (255, 255, 255), [(fx - 5.0, by + 7.3), (fx - 3.6, by + 7.0), (fx - 4.3, by + 9.0)])
    cv.flat(scales)
    cv.flat(face)
    return cv.done()


_ACORN = {}


def acorn(i, right=False, squashed=False):
    key = (i % 4, squashed)
    pair = _ACORN.get(key)
    if pair is None:
        spr = _acorn(i % 4, squashed)
        pair = _ACORN[key] = (spr, pygame.transform.flip(spr, True, False))
    return pair[1 if right else 0]


TRAP_GREEN, TRAP_LIP, TRAP_IN = (124, 200, 70), (214, 62, 84), (150, 24, 58)
CHOMP_STEPS = 6


def _trap_head(k):
    """A snapping trap-plant's head, jaws apart by step k of CHOMP_STEPS."""
    c = k / (CHOMP_STEPS - 1)
    gap = 1.5 + 11.0 * c
    cv = Canvas(46, 46)
    cx, cy = 23.0, 23.0
    up, lo = cy - gap / 2, cy + gap / 2
    cv.part(lambda s, col: ellipse(s, col, (cx, cy), 13, gap / 2 + 4), TRAP_IN, bevel=2,
            amb=0.6)

    def teeth(s, col, edge, d):
        n, ln = 5, 3.4 + 2.2 * c
        for j in range(n):
            x = cx - 12 + 24 * j / (n - 1)
            poly(s, col, [(x - 1.8, edge), (x + 1.8, edge), (x, edge + d * ln)])

    def lower(s, col):
        poly(s, col, [(cx + 15 * math.cos(t), lo + 9.5 * math.sin(t))
                      for t in (math.pi * j / 24 for j in range(25))])

    def upper(s, col):
        poly(s, col, [(cx + 16.5 * math.cos(t), up - 13 * math.sin(t))
                      for t in (math.pi * j / 24 for j in range(25))])
    def cilia(s, col):
        # the bristles round a trap's rim: what makes it read as a plant, not a mouth
        for side in (-1, 1):
            for j, (edge, d) in enumerate(((up, -1), (lo, 1))):
                for i in range(4):
                    bx = cx + side * (9 + i * 2.2)
                    tip = (cx + side * (15.5 + i * 2.0), edge + d * (4.5 + i * 1.6 - j * 0.5))
                    thick(s, col, [(bx, edge + d * 0.5), tip], 1.1)
    cv.part(cilia, (178, 214, 92), ow=0.5, bevel=0.6)
    cv.part(lambda s, col: teeth(s, col, lo, -1), (250, 246, 230), ow=0.6)
    cv.part(lower, mul(TRAP_GREEN, 0.92), spec=0.4)
    cv.part(lambda s, col: thick(s, col, [(cx - 14.4, lo + 0.6), (cx + 14.4, lo + 0.6)], 2.2),
            TRAP_LIP, ow=0.5, bevel=1.0)
    cv.part(lambda s, col: teeth(s, col, up, 1), (250, 246, 230), ow=0.6)
    cv.part(upper, TRAP_GREEN, spec=0.45)
    cv.part(lambda s, col: thick(s, col, [(cx - 16, up - 0.6), (cx + 16, up - 0.6)], 2.4),
            TRAP_LIP, ow=0.5, bevel=1.0)

    def veins(s):
        dk = mul(TRAP_GREEN, 0.72)
        for dx in (-9, -3, 3, 9):
            thick(s, dk, [(cx + dx * 0.4, up - 10.5), (cx + dx, up - 3.5)], 0.7)
        for sx in (-8, 0, 8):
            circle(s, mix(TRAP_GREEN, (250, 250, 160), 0.45), (cx + sx, up - 7.5 - abs(sx) * 0.1), 1.0)
    cv.flat(veins)
    return cv.done()


_TRAP = {}


def trap_head(chomp):
    k = max(0, min(CHOMP_STEPS - 1, int(round(chomp * (CHOMP_STEPS - 1)))))
    if k not in _TRAP:
        _TRAP[k] = _trap_head(k)
    return _TRAP[k]


def trap_stem():
    if "stem" not in _TRAP:
        cv = Canvas(12, 150)
        cv.part(lambda s, c: rrect(s, c, 2.5, 0, 7, 150, 3.5), (74, 160, 72), ow=0.9)
        cv.flat(lambda s: thick(s, (58, 128, 58), [(7.2, 2), (7.2, 148)], 0.8))
        _TRAP["stem"] = cv.done()
        for side in (-1, 1):
            lf = Canvas(24, 14)
            cx = 12
            ang = -0.45 * side
            lf.part(lambda s, c: ellipse(s, c, (cx + side * 4, 7), 8.5, 3.6, ang),
                    (100, 192, 82), ow=0.8)
            lf.flat(lambda s: thick(s, (64, 140, 60), [(cx, 7 + side * 1.6),
                                                      (cx + side * 9, 7 - side * 3.4)], 0.6))
            _TRAP[("leaf", side)] = lf.done()
    return _TRAP["stem"], _TRAP[("leaf", -1)], _TRAP[("leaf", 1)]


# Mushrooms: the cap is what tells you which one it is.
MUSH = {"mushroom": (226, 64, 52), "life": (238, 92, 150), "spring": (44, 174, 198),
        "gold": (252, 202, 52), "fire": (252, 140, 40), "rot": (112, 120, 56)}


def _mushroom(kind):
    base = MUSH.get(kind, MUSH["mushroom"])
    cv = Canvas(32, 32)
    cx, by = 16.0, 31.5
    stem = (200, 202, 180) if kind == "rot" else (250, 238, 214)
    cv.part(lambda s, c: rrect(s, c, cx - 8, by - 16, 16, 15.5, 6), stem)

    def eyes(s):
        for ex in (cx - 3.3, cx + 3.3):
            ellipse(s, INK, (ex, by - 7.5), 1.4, 2.4)
            circle(s, (255, 255, 255), (ex + 0.3, by - 8.4), 0.5)
        if kind == "rot":
            thick(s, INK, [(cx - 3, by - 3), (cx, by - 4.2), (cx + 3, by - 3)], 0.8)
    cv.flat(eyes)

    def cap(s, c):
        poly(s, c, [(cx + 15 * math.cos(t), by - 14 - 13 * math.sin(t))
                    for t in (math.pi * j / 24 for j in range(25))])
        ellipse(s, c, (cx, by - 14), 15, 3)
    cv.part(cap, base, ow=1.1, spec=0.5)
    cream = (252, 246, 230)
    if kind in ("mushroom", "rot"):
        dots = (206, 214, 80) if kind == "rot" else cream
        for (dx, dy, rr) in ((-8, -20, 3.4), (1, -24.5, 3.0), (8.5, -18.5, 3.2)):
            cv.part(lambda s, c, dx=dx, dy=dy, rr=rr: ellipse(s, c, (cx + dx, by + dy), rr, rr * 0.85),
                    dots, ink=None, amb=0.7, bevel=1.5)
    elif kind == "life":
        def heart(s, c):
            circle(s, c, (cx - 2.6, by - 21), 3.1)
            circle(s, c, (cx + 2.6, by - 21), 3.1)
            poly(s, c, [(cx - 5.5, by - 20), (cx + 5.5, by - 20), (cx, by - 14.5)])
        cv.part(heart, (255, 226, 238), ow=0.6, bevel=2)
    elif kind == "spring":
        cv.part(lambda s, c: thick(s, c, [(cx - 6, by - 16.5), (cx, by - 22.5), (cx + 6, by - 16.5)], 2.8),
                cream, ow=0.6, bevel=1.5)
    elif kind == "fire":
        cv.part(lambda s, c: poly(s, c, [(cx, by - 26), (cx + 4.5, by - 19), (cx + 2.5, by - 15.5),
                                         (cx - 2.5, by - 15.5), (cx - 4.5, by - 19)]),
                (255, 232, 120), ink=None, amb=0.75)
    elif kind == "gold":
        cv.flat(lambda s: (thick(s, (255, 255, 236), [(cx - 6, by - 21), (cx - 2, by - 21)], 1),
                           thick(s, (255, 255, 236), [(cx - 4, by - 23), (cx - 4, by - 19)], 1)))
    return cv.done()


_MUSH = {}


def mushroom(kind):
    if kind not in _MUSH:
        _MUSH[kind] = _mushroom(kind)
    return _MUSH[kind]


COIN_FRAMES = 16
_COIN = {}


def coin(k):
    """A coin turning: frame k of COIN_FRAMES."""
    k %= COIN_FRAMES
    if k in _COIN:
        return _COIN[k]
    w = abs(math.cos(2 * math.pi * k / COIN_FRAMES))
    rx, ry = max(1.3, 9.0 * w), 12.0
    cv = Canvas(22, 28)
    c = (11.0, 14.0)
    cv.part(lambda s, col: ellipse(s, col, c, rx, ry), (214, 148, 28), ink=(124, 72, 12),
            ow=0.9, spec=0.7, shine=14)
    if rx > 3:
        cv.part(lambda s, col: ellipse(s, col, c, rx * 0.7, ry * 0.74), (254, 210, 70),
                ink=None, spec=0.8, shine=14, bevel=2.5)
        if w > 0.5:
            cv.part(lambda s, col: rrect(s, col, c[0] - 1.3 * w, c[1] - 5.5, 2.6 * w, 11, 1),
                    (232, 172, 40), ink=None, bevel=1.0)
    _COIN[k] = cv.done()
    return _COIN[k]


_FIRE = {}


def fireball(r, blaze=False):
    key = (r, blaze)
    if key not in _FIRE:
        n = int(r * 2 + 6)
        cv = Canvas(n, n)
        c = (n / 2, n / 2)
        cv.part(lambda s, col: circle(s, col, c, r), (255, 120, 30) if not blaze else (255, 80, 40),
                ink=(190, 40, 10) if not blaze else (150, 10, 10), ow=0.7, spec=0.9, shine=8)
        cv.part(lambda s, col: circle(s, col, (c[0] - r * 0.15, c[1] - r * 0.15), r * 0.55),
                (255, 236, 140) if not blaze else (255, 255, 240), ink=None, amb=0.85)
        _FIRE[key] = cv.done()
    return _FIRE[key]


def glow(radius, color):
    """A soft additive halo (blit with BLEND_RGB_ADD)."""
    key = ("glow", radius, color)
    if key not in _FIRE:
        n = radius * 2
        y, x = np.mgrid[0:n, 0:n]
        d = np.sqrt((x - radius + 0.5) ** 2 + (y - radius + 0.5) ** 2) / radius
        k = np.clip(1 - d, 0, 1) ** 2
        rgb = (np.array(color, np.float32)[None, None, :] * k[..., None]).astype(np.uint8)
        surf = pygame.Surface((n, n))
        pygame.surfarray.blit_array(surf, rgb.transpose(1, 0, 2))
        _FIRE[key] = _fin(surf, alpha=False)
    return _FIRE[key]


def shadow(w):
    """A soft oval shadow, w px wide, for something standing on the ground."""
    w = max(8, int(w))
    key = ("shadow", w)
    if key not in _FIRE:
        h = max(4, w // 4)
        y, x = np.mgrid[0:h, 0:w]
        d = np.sqrt(((x - w / 2 + 0.5) / (w / 2)) ** 2 + ((y - h / 2 + 0.5) / (h / 2)) ** 2)
        a = (np.clip(1 - d, 0, 1) ** 1.2 * 110).astype(np.uint8)
        _FIRE[key] = _surf(np.zeros((w, h, 3), np.uint8), a.T.copy())
    return _FIRE[key]


def prewarm():
    """Build every character frame up front (about 0.2 s, once per run), so
    the first jump or the first mushroom never costs a dropped frame."""
    for big in (False, True):
        for name, n in (("idle", 1), ("walk", WALK_FRAMES), ("jump", 1), ("fall", 1),
                        ("duck", 1), ("swim", 2)):
            for i in range(n):
                hero(big, name, i)
    for i in range(4):
        acorn(i)
    acorn(0, squashed=True)
    for k in range(CHOMP_STEPS):
        trap_head(k / (CHOMP_STEPS - 1))
    trap_stem()
    for kind in MUSH:
        mushroom(kind)
    for k in range(COIN_FRAMES):
        coin(k)
    for blaze in (False, True):
        fireball(7, blaze)


# ==========================================
# TILES
# ==========================================
# How each theme's ground is finished on top.
STYLE = {LV.THEME_OVERWORLD: "grass", LV.THEME_NIGHT: "grass", LV.THEME_AUTUMN: "grass",
         LV.THEME_HARVEST: "grass", LV.THEME_STORM: "grass", LV.THEME_HIGHLANDS: "snow",
         LV.THEME_AURORA: "snow", LV.THEME_WATER: "sand", LV.THEME_UNDERGROUND: "rock",
         LV.THEME_CASTLE: "rock", LV.THEME_KEEP: "rock", LV.THEME_ASHEN: "rock"}
TEX_W, TEX_H = 640, 320                   # the dirt repeats every 16 x 8 tiles
STRIP_TOP = 14                            # grass blades rise this far above a tile
PIPES = (LV.PIPE, LV.PIPE_IN, LV.EXIT)
STALK_COL = (236, 224, 200)
# Mushroom-platform caps, by theme: the overworld alternates green and orange
# like the giant mushrooms in its painting.
CAP_COLS = {LV.THEME_OVERWORLD: ((92, 174, 88), (230, 142, 72)),
            LV.THEME_NIGHT: ((98, 114, 198), (152, 98, 192)),
            LV.THEME_AUTUMN: ((200, 98, 52), (226, 152, 62)),
            LV.THEME_HARVEST: ((166, 72, 60), (200, 112, 52)),
            LV.THEME_HIGHLANDS: ((124, 172, 216),),
            LV.THEME_AURORA: ((98, 152, 212), (152, 112, 202)),
            LV.THEME_STORM: ((114, 146, 98),)}
# Palette tweaks for the lit tiles only (the game's THEMES stay as they are for
# the fallback drawing): the underground's bright cyan becomes the blue-grey rock
# of its crystal-cave painting.
THEME_TWEAKS = {LV.THEME_UNDERGROUND: dict(ground=(60, 78, 106), ground_top=(108, 138, 174),
                                           brick=(72, 102, 142), brick_line=(38, 54, 80),
                                           stone=(128, 152, 180))}
C_PIPE = (40, 176, 84)


def _tile_noise(rng, cx, cy, w, h):
    """Smooth noise that repeats seamlessly every w x h px. Shape (w, h)."""
    g = rng.random((cx, cy)).astype(np.float32)
    big = np.tile(g, (3, 3))
    up = cv2.resize(big, (h * 3, w * 3), interpolation=cv2.INTER_CUBIC)
    return up[w:2 * w, h:2 * h]


def _cyl(w, h, base, spec=0.55, shine=30.0):
    """A vertical cylinder face, lit from the left: an RGB array (w, h, 3)."""
    x = (np.arange(w) + 0.5) / w * 2 - 1
    nx, nz = x, np.sqrt(np.clip(1 - x * x, 0.0, 1.0))
    lx, lz = _norm((LIGHT[0], LIGHT[2]))
    hx, hz = _norm((lx, lz + 1.0))
    diff = np.clip(nx * lx + nz * lz, 0.0, 1.0)
    sp = np.clip(nx * hx + nz * hz, 0.0, 1.0) ** shine * spec
    k = (0.35 + 0.65 * diff) / (0.35 + 0.65 * lz)
    col = np.clip(np.array(base, np.float32)[None, :] * k[:, None] + 255 * sp[:, None], 0, 255)
    return np.repeat(col[:, None, :], h, axis=1).astype(np.uint8)


class TileSet:
    """The lit tiles of one theme, built on first use and cached."""

    def __init__(self, name, th):
        self.name, self.th = name, th
        self.style = STYLE.get(name, "grass")
        self.cache = {}
        self._dirt = self._strip = None
        self.painted = False            # set by the game when there is a painting
        self.checkpoint = None          # and the column of the banner reached

    def soil(self):
        """The earth colour. Under grass it is pulled a little towards a cool
        brown: the theme's flat orange-brown reads as clay once it is lit."""
        g = self.th["ground"]
        return mix(g, (112, 80, 58), 0.3) if self.style == "grass" else g

    # ---------- the ground ----------
    def dirt(self):
        if self._dirt is None:
            rng = np.random.default_rng(_hash(self.name, "dirt"))
            soil = self.soil()
            base = np.array(soil, np.float32)
            n = (0.55 * _tile_noise(rng, 12, 6, TEX_W, TEX_H)
                 + 0.3 * _tile_noise(rng, 40, 20, TEX_W, TEX_H)
                 + 0.15 * _tile_noise(rng, 160, 80, TEX_W, TEX_H))
            y = np.arange(TEX_H, dtype=np.float32)[None, :]
            strata = 0.05 * np.sin(y * 2 * math.pi * 7 / TEX_H + n * 4.0)
            k = 0.8 + 0.4 * n + strata
            rgb = np.clip(base[None, None, :] * k[..., None], 0, 255).astype(np.uint8)
            surf = pygame.Surface((TEX_W, TEX_H))
            pygame.surfarray.blit_array(surf, rgb)
            surf = surf.convert_alpha() if pygame.display.get_surface() else surf
            r2 = random.Random(_hash(self.name, "pebbles"))
            stone = mix(soil, (196, 186, 170), 0.6)
            pebbles = []
            for i in range(8):
                pw, ph = r2.uniform(6, 15), r2.uniform(4, 9)
                cv = Canvas(int(pw) + 4, int(ph) + 4)
                col = mul(stone, r2.uniform(0.85, 1.15))
                cv.part(lambda s, c, pw=pw, ph=ph: ellipse(s, c, (pw / 2 + 2, ph / 2 + 2),
                                                            pw / 2, ph / 2),
                        col, ink=mul(soil, 0.5), ow=0.7, spec=0.35)
                pebbles.append(cv.done())
            for i in range(30):
                p = pebbles[r2.randrange(len(pebbles))]
                x, y0 = r2.uniform(0, TEX_W), r2.uniform(0, TEX_H)
                for dx in (-TEX_W, 0, TEX_W):
                    for dy in (-TEX_H, 0, TEX_H):
                        surf.blit(p, (int(x + dx), int(y0 + dy)))
            for i in range(900):              # grit
                x, y0 = r2.randrange(TEX_W), r2.randrange(TEX_H)
                c = mul(soil, r2.choice((0.72, 0.8, 1.18, 1.25)))
                surf.fill(c, (x, y0, r2.choice((1, 2)), 1))
            self._dirt = surf
        return self._dirt

    def strip(self):
        """The top finish (grass, snow, sand or rock), 640 px wide and seamless.
        The tile's top edge is STRIP_TOP px down from the top of the strip."""
        if self._strip is not None:
            return self._strip
        W, H, y0, k = TEX_W, 42, STRIP_TOP, 2
        rng = random.Random(_hash(self.name, "strip"))
        top = self.th["ground_top"]
        style = self.style
        surf = pygame.Surface((W * k, H * k), pygame.SRCALPHA)
        # the shadow the overhang casts on the dirt
        shade = pygame.Surface((W * k, H * k), pygame.SRCALPHA)
        for i in range(10 * k):
            a = int(120 * (1 - i / (10 * k)) ** 1.6)
            pygame.draw.line(shade, (0, 0, 0, a), (0, (y0 + 6) * k + i), (W * k, (y0 + 6) * k + i))
        surf.blit(shade, (0, 0))
        if style == "snow":
            light, dark, depth = (250, 252, 255), (178, 196, 222), 9
        elif style == "rock":
            light, dark, depth = mix(top, (255, 255, 255), 0.22), mul(top, 0.7), 6
        elif style == "sand":
            light, dark, depth = mix(top, (255, 250, 220), 0.3), mul(top, 0.75), 6
        else:
            light, dark, depth = mix(top, (255, 255, 200), 0.32), mul(top, 0.58), 10
        # the band: a wavy lower edge with tufts hanging over the dirt
        mask = pygame.Surface((W * k, H * k), pygame.SRCALPHA)
        pts = []
        for x in range(0, W + 1, 4):
            t = 2 * math.pi * x / W
            yb = y0 + depth + 1.8 * math.sin(t * 9) + 1.2 * math.sin(t * 23 + 1.3)
            pts.append((x * k, yb * k))
        topline = []
        for x in range(W, -1, -4):
            t = 2 * math.pi * x / W
            bump = 1.6 * abs(math.sin(t * 31)) if style == "snow" else 0.5 * math.sin(t * 40)
            topline.append((x * k, (y0 - 1.5 - bump) * k))
        pygame.draw.polygon(mask, WHITE, pts + topline)
        n_tufts = 34 if style in ("grass", "snow") else 0
        for i in range(n_tufts):
            x = rng.uniform(0, W)
            ln = rng.uniform(3, 7) if style == "grass" else rng.uniform(2, 5)
            for dx in (-W, 0, W):
                xx = x + dx
                if style == "snow":        # icicles
                    pygame.draw.polygon(mask, WHITE, [((xx - 1.6) * k, (y0 + depth) * k),
                                                      ((xx + 1.6) * k, (y0 + depth) * k),
                                                      (xx * k, (y0 + depth + ln) * k)])
                else:
                    pygame.draw.polygon(mask, WHITE, [((xx - 3) * k, (y0 + depth - 1) * k),
                                                      ((xx + 3) * k, (y0 + depth - 1) * k),
                                                      ((xx + rng.uniform(-1, 1)) * k,
                                                       (y0 + depth + ln) * k)])
        a = pygame.surfarray.array_alpha(mask)
        ys = (np.arange(H * k, dtype=np.float32) / k - (y0 - 2)) / (depth + 4)
        t = np.clip(ys, 0, 1)[None, :, None]
        lo, hi = np.array(dark, np.float32), np.array(light, np.float32)
        nz = _tile_noise(np.random.default_rng(_hash(self.name, "bandnoise")), 80, 6, W * k, H * k)
        rgb = (hi * (1 - t) + lo * t) * (0.9 + 0.2 * nz[..., None])
        surf.blit(_surf(np.clip(rgb, 0, 255).astype(np.uint8), a), (0, 0))
        if style == "grass":                   # blades, then a few tiny flowers
            for layer, (count, lo_t, hi_t) in enumerate(((520, 0.0, 0.55), (420, 0.35, 1.0))):
                for i in range(count):
                    x = rng.uniform(0, W)
                    h = rng.uniform(4, 11) + (2 if layer else 0)
                    lean = rng.uniform(-2.5, 2.5)
                    w = rng.uniform(1.0, 2.0)
                    base_y = y0 + rng.uniform(0.5, 3.5)
                    col = mix(dark, light, rng.uniform(lo_t, hi_t))
                    for dx in (-W, 0, W):
                        xx = x + dx
                        pygame.draw.polygon(surf, col, [((xx - w / 2) * k, base_y * k),
                                                        ((xx + w / 2) * k, base_y * k),
                                                        ((xx + lean) * k, (base_y - h) * k)])
            for i in range(14):
                x, y = rng.uniform(0, W), y0 - rng.uniform(2, 6)
                petal = rng.choice(((255, 255, 255), (255, 236, 120), (255, 200, 220)))
                for dx in (-W, 0, W):
                    for a2 in range(5):
                        ang = a2 * 2 * math.pi / 5
                        pygame.draw.circle(surf, petal, ((x + dx + math.cos(ang) * 1.2) * k,
                                                         (y + math.sin(ang) * 1.2) * k), 1.0 * k)
                    pygame.draw.circle(surf, (250, 200, 60), ((x + dx) * k, y * k), 0.7 * k)
        self._strip = _fin(pygame.transform.smoothscale(surf, (W, H)))
        return self._strip

    def _caps(self):
        """Rounded ends for the top finish where the ground stops at a pit."""
        if "caps" not in self.cache:
            top = self.th["ground_top"]
            col = (236, 242, 252) if self.style == "snow" else mix(top, (255, 255, 200), 0.12)
            caps = []
            for side in (-1, 1):
                cv = Canvas(14, 26)
                cx = 7 + side * 2         # centred on the tile's edge
                cv.part(lambda s, c, cx=cx: ellipse(s, c, (cx, 13), 4.6, 7.2), col,
                        ink=mul(top, 0.45), ow=0.6)
                caps.append(cv.done())
            self.cache["caps"] = caps
        return self.cache["caps"]

    def ground_tile(self, c, depth, top, el, er, eb):
        key = ("g", c % 16, min(depth, 6), top, el, er, eb)
        hit = self.cache.get(key)
        if hit:
            return hit
        tile = self.dirt().subsurface(((c % 16) * TILE, (depth * TILE) % TEX_H, TILE, TILE)).copy()
        px = pygame.surfarray.pixels3d(tile)
        yd = depth * TILE + np.arange(TILE, dtype=np.float32)
        k = 1.0 - 0.38 * np.clip(yd / 190.0, 0, 1)            # darker deeper down
        kk = np.repeat(k[None, :], TILE, axis=0)
        edge = np.arange(TILE, dtype=np.float32)
        side = np.clip(edge / 7.0, 0, 1) * 0.42 + 0.58          # exposed faces in shade
        if el:
            kk *= side[:, None]
        if er:
            kk *= side[::-1][:, None]
        if eb:
            kk *= side[::-1][None, :]
        px[...] = np.clip(px * kk[..., None], 0, 255).astype(np.uint8)
        del px
        surf = pygame.Surface((TILE + 8, TILE + STRIP_TOP), pygame.SRCALPHA)
        surf.blit(tile, (4, STRIP_TOP))
        ink = (*mul(self.soil(), 0.35), 255)
        if el:
            pygame.draw.line(surf, ink, (4, STRIP_TOP), (4, STRIP_TOP + TILE))
        if er:
            pygame.draw.line(surf, ink, (TILE + 3, STRIP_TOP), (TILE + 3, STRIP_TOP + TILE))
        if eb:
            pygame.draw.line(surf, ink, (4, STRIP_TOP + TILE - 1), (TILE + 3, STRIP_TOP + TILE - 1))
        if top:
            surf.blit(self.strip(), (4, 0), ((c % 16) * TILE, 0, TILE, 42))
            caps = self._caps()
            if el:
                surf.blit(caps[0], (0, STRIP_TOP - 8))
            if er:
                surf.blit(caps[1], (TILE - 6, STRIP_TOP - 8))
        hit = self.cache[key] = (_fin(surf), -4, -STRIP_TOP)
        return hit

    def decor(self):
        """Leafy clumps that sit on the grass here and there."""
        if "decor" not in self.cache:
            out = []
            top = self.th["ground_top"]
            leaf = mix(top, (60, 150, 50), 0.3)
            for v in range(4):
                rng = random.Random(_hash(self.name, "decor", v))
                big = v >= 2                      # two little sprigs, two bushes
                W, H = (72, 42) if big else (50, 30)
                cv = Canvas(W, H)
                leaves = []
                spread, reach = (22, 26) if big else (12, 17)
                for i in range(rng.randint(11, 15) if big else rng.randint(7, 9)):
                    bx = W / 2 + rng.uniform(-spread, spread)
                    ang = -math.pi / 2 + (bx - W / 2) / spread * 0.9 + rng.uniform(-0.3, 0.3)
                    ln = rng.uniform(0.45, 1.0) * reach * (1 - 0.35 * abs(bx - W / 2) / spread)
                    leaves.append((bx + math.cos(ang) * ln * 0.5, H - 3 + math.sin(ang) * ln,
                                   rng.uniform(5.0, 7.5) if big else rng.uniform(4.0, 5.6),
                                   ang, rng.uniform(0.82, 1.15)))
                leaves.sort(key=lambda l: l[1])     # far (high) leaves first
                for (lx, ly, lr, ang, tone) in leaves:
                    # a rounded leaf, shading darker towards the bottom of the bush
                    depth = 0.78 + 0.3 * (1 - (ly / H))
                    cv.part(lambda s, c, lx=lx, ly=ly, lr=lr, ang=ang:
                            ellipse(s, c, (lx, ly), lr * 1.18, lr * 0.92, ang + math.pi / 2),
                            mul(leaf, tone * depth), ink=mul(leaf, 0.42), ow=0.6, spec=0.3)
                    cv.flat(lambda s, lx=lx, ly=ly, lr=lr, ang=ang, tone=tone:
                            thick(s, mul(leaf, 0.7 * tone),
                                  [(lx - math.cos(ang) * lr * 0.6, ly - math.sin(ang) * lr * 0.6),
                                   (lx + math.cos(ang) * lr * 0.6, ly + math.sin(ang) * lr * 0.6)],
                                  0.5))
                out.append(cv.done())
            self.cache["decor"] = out
        return self.cache["decor"]

    # ---------- blocks ----------
    def brick(self, c):
        key = ("brick", c % 2)
        if key not in self.cache:
            if "brickpair" not in self.cache:
                rng = random.Random(_hash(self.name, "brick"))
                cv = Canvas(160, 40)
                base, line = self.th["brick"], self.th["brick_line"]
                cv.flat(lambda s: rrect(s, mul(line, 0.8), 0, 0, 160, 40, 0))
                for row in (0, 1):
                    off = 0 if row == 0 else -20
                    for b in range(5):
                        x = off + b * 40
                        tone = 0.92 + 0.16 * (_hash(self.name, x % 80, row) % 100) / 100
                        cv.part(lambda s, col, x=x, row=row: rrect(s, col, x + 1.2, row * 20 + 1.2,
                                                                   37.6, 17.6, 3),
                                mul(base, tone), ink=None, bevel=3.5, spec=0.25)
                cv.flat(lambda s: [circle(s, mul(base, rng.choice((0.8, 1.15))),
                                          (rng.uniform(0, 160), rng.uniform(0, 40)), 0.6)
                                   for _ in range(60)])
                self.cache["brickpair"] = cv.done().subsurface((40, 0, 80, 40)).copy()
            self.cache[key] = self.cache["brickpair"].subsurface(((c % 2) * 40, 0, 40, 40))
        return self.cache[key]

    def stone(self, c, r):
        v = _hash(c, r) % 3
        key = ("stone", v)
        if key not in self.cache:
            rng = random.Random(_hash(self.name, "stone", v))
            base = self.th["stone"]
            cv = Canvas(40, 40)
            cv.part(lambda s, col: rrect(s, col, 0.6, 0.6, 38.8, 38.8, 4), base,
                    ink=mul(base, 0.42), ow=0.8, bevel=6, spec=0.2)

            def grain(s):
                for _ in range(22):
                    circle(s, mul(base, rng.choice((0.82, 1.12))),
                           (rng.uniform(5, 35), rng.uniform(5, 35)), rng.uniform(0.5, 1.1))
                x, y = rng.uniform(8, 20), rng.uniform(8, 16)
                thick(s, mul(base, 0.68), [(x, y), (x + rng.uniform(3, 7), y + rng.uniform(3, 8)),
                                           (x + rng.uniform(6, 12), y + rng.uniform(6, 12))], 0.7)
            cv.flat(grain)
            self.cache[key] = cv.done()
        return self.cache[key]

    def _block_face(self, used):
        th = self.th
        base = mix(th["block_edge"], (110, 76, 40), 0.35) if used else th["block"]
        edge = mul(th["block_edge"], 0.7)
        cv = Canvas(40, 40)
        cv.part(lambda s, col: rrect(s, col, 0.8, 0.8, 38.4, 38.4, 6), base, ink=edge, ow=1.2,
                bevel=7, spec=0.45 if not used else 0.15)
        for (x, y) in ((6, 6), (34, 6), (6, 34), (34, 34)):
            cv.part(lambda s, col, x=x, y=y: circle(s, col, (x, y), 2.0),
                    mix(base, (255, 255, 255), 0.2) if not used else mul(base, 0.85),
                    ink=mul(edge, 0.9), ow=0.5, spec=0.6)
        if not used:
            font = _font(31)
            glyph = font.render("?", True, WHITE)
            br = glyph.get_bounding_rect()
            gx, gy = 20 * SS - (br.x + br.w / 2), 20.5 * SS - (br.y + br.h / 2)

            def q(s, col):
                s.blit(glyph, (gx, gy))
            sh = pygame.Surface(cv.surf.get_size(), pygame.SRCALPHA)
            g2 = glyph.copy()
            g2.fill((90, 50, 0, 120), special_flags=pygame.BLEND_RGBA_MULT)
            sh.blit(g2, (gx + 1.6 * SS, gy + 2.0 * SS))
            cv.surf.blit(sh, (0, 0))
            cv.part(q, (255, 250, 232), ink=mul(edge, 0.85), ow=1.0, bevel=2.2, spec=0.5)
        return cv.done()

    def qblock(self):
        if "q" not in self.cache:
            self.cache["q"] = self._block_face(False)
        return self.cache["q"]

    def used(self):
        if "used" not in self.cache:
            self.cache["used"] = self._block_face(True)
        return self.cache["used"]

    def shine(self, f):
        """A glint sweeping across a ? block: frame f of 12."""
        key = ("shine", f)
        if key not in self.cache:
            y, x = np.mgrid[0:TILE, 0:TILE].astype(np.float32)
            pos = -16 + f * (TILE * 2 + 32) / 11.0
            a = 150 * np.exp(-((x + y) / 1.414 - pos / 1.414) ** 2 / (2 * 3.5 ** 2))
            corner = np.ones_like(a)
            corner[:3, :3] = corner[:3, -3:] = corner[-3:, :3] = corner[-3:, -3:] = 0
            a = (a * corner).astype(np.uint8)
            self.cache[key] = _surf(np.full((TILE, TILE, 3), 255, np.uint8), a.T.copy())
        return self.cache[key]

    def water(self):
        if "water" not in self.cache:
            w = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
            w.fill((40, 120, 210, 96))
            self.cache["water"] = _fin(w)
        return self.cache["water"]

    # ---------- pipes ----------
    def pipe_parts(self, open_mouth):
        key = ("pipe", open_mouth)
        if key not in self.cache:
            ink = np.array(mul(C_PIPE, 0.32), np.uint8)
            body = _cyl(80, TILE, C_PIPE)
            body[:2] = ink
            body[-2:] = ink
            body_s = _fin(_surf(body, np.full((80, TILE), 255, np.uint8)))
            rim = _cyl(88, 20, mix(C_PIPE, (255, 255, 255), 0.06))
            rim[:2], rim[-2:], rim[:, :2], rim[:, -2:] = ink, ink, ink, ink
            ra = np.full((88, 20), 255, np.uint8)
            for (cx, cy) in ((0, 0), (85, 0), (0, 17), (85, 17)):
                ra[cx:cx + 3, cy:cy + 3] = 0
            rim_s = pygame.Surface((88, 26), pygame.SRCALPHA)
            rim_s.blit(_surf(rim, ra), (0, 6))
            cv = Canvas(88, 14)
            cv.part(lambda s, col: ellipse(s, col, (44, 7), 42.5, 5.2),
                    mix(C_PIPE, (255, 255, 255), 0.12), ink=tuple(ink), ow=0.8, bevel=2)
            if open_mouth:
                cv.part(lambda s, col: ellipse(s, col, (44, 7.3), 35, 3.6), (8, 30, 16),
                        ink=None, amb=0.9, spec=0.0)
            else:
                cv.part(lambda s, col: ellipse(s, col, (44, 7.2), 35, 3.4), mul(C_PIPE, 0.8),
                        ink=None, bevel=1.5)
            rim_s.blit(cv.done(), (0, 0))
            self.cache[key] = (body_s, _fin(rim_s))
        return self.cache[key]

    # ---------- the end of a level ----------
    def pole(self):
        if "pole" not in self.cache:
            col = np.clip(_cyl(6, TILE, (132, 150, 140), spec=0.7), 0, 255)
            seg = _fin(_surf(col, np.full((6, TILE), 255, np.uint8)))
            cv = Canvas(16, 16)
            cv.part(lambda s, c: circle(s, c, (8, 8), 6), (246, 200, 70), ink=(130, 86, 10),
                    ow=0.8, spec=0.8, shine=12)
            self.cache["pole"] = (seg, cv.done())
        return self.cache["pole"]

    def castle(self):
        if "castle" not in self.cache:
            W, H = 140, 142
            cv = Canvas(W, H)
            bx, by = 70.0, H - 0.5
            stone, roof, wood = (206, 182, 146), (210, 84, 62), (110, 66, 38)
            ink = mul(stone, 0.4)
            glow = (255, 214, 122)

            def merlons(x0, x1, y, n, w=7.5, h=7):
                for i in range(n):
                    x = x0 + (x1 - x0 - w) * i / max(1, n - 1)
                    cv.part(lambda s, c, x=x: rrect(s, c, x, y - h, w, h + 2, 1.5), stone,
                            ink=ink, ow=0.9, bevel=2.5)
            for tx in (bx - 52, bx + 52):
                merlons(tx - 13, tx + 13, by - 80, 3)
                cv.part(lambda s, c, tx=tx: rrect(s, c, tx - 13, by - 80, 26, 80, 2), stone,
                        ink=ink, ow=1.0, bevel=5)
            merlons(bx - 44, bx + 44, by - 62, 5)
            cv.part(lambda s, c: rrect(s, c, bx - 46, by - 62, 92, 62, 2), stone, ink=ink,
                    ow=1.0, bevel=5)
            cv.part(lambda s, c: rrect(s, c, bx - 18, by - 98, 36, 42, 2), stone, ink=ink,
                    ow=1.0, bevel=5)
            cv.part(lambda s, c: poly(s, c, [(bx - 24, by - 96), (bx, by - 128), (bx + 24, by - 96)]),
                    roof, ink=mul(roof, 0.4), ow=1.0, bevel=6)

            def masonry(s):
                dk = mul(stone, 0.8)
                for (x0, x1, y0, y1) in ((bx - 46, bx + 46, by - 60, by), (bx - 65, bx - 39, by - 78, by),
                                         (bx + 39, bx + 65, by - 78, by), (bx - 18, bx + 18, by - 96, by - 58)):
                    yy, row = y0 + 9, 0
                    while yy < y1 - 2:
                        thick(s, dk, [(x0 + 2, yy), (x1 - 2, yy)], 0.5)
                        xx = x0 + (9 if row % 2 else 3)
                        while xx < x1 - 3:
                            thick(s, dk, [(xx, yy - 9 + 1), (xx, yy - 1)], 0.5)
                            xx += 12
                        yy += 9
                        row += 1
                thick(s, (240, 236, 226), [(bx, by - 128), (bx, by - 140 + 4)], 0.8)
                poly(s, (232, 70, 56), [(bx + 0.5, by - 136), (bx + 10, by - 133), (bx + 0.5, by - 130)])
            cv.flat(masonry)
            for (x, y, w, h) in ((bx - 31, by - 46, 9, 13), (bx + 22, by - 46, 9, 13),
                                 (bx - 4.5, by - 88, 9, 13), (bx - 56.5, by - 66, 9, 13),
                                 (bx + 47.5, by - 66, 9, 13)):
                cv.part(lambda s, c, x=x, y=y, w=w, h=h: rrect(s, c, x, y, w, h, 4.5), glow,
                        ink=ink, ow=0.9, amb=0.8)
            cv.part(lambda s, c: rrect(s, c, bx - 13, by - 32, 26, 34, 13), wood, ink=ink,
                    ow=1.0, bevel=4)
            cv.flat(lambda s: [thick(s, mul(wood, 0.7), [(bx + dx, by - 28), (bx + dx, by - 1)], 0.6)
                               for dx in (-6, 0, 6)])
            self.cache["castle"] = cv.done()
        return self.cache["castle"]

    # ---------- mushroom platforms ----------
    def mushroom_cap(self, n, variant):
        """A whole platform's cap, n tiles wide plus 8 px of rim each side: a
        flat top to stand on, a rounded rim, cream gills underneath, spots."""
        key = ("cap", n, variant)
        if key not in self.cache:
            cols = CAP_COLS.get(self.name, ((176, 124, 92),))
            col = cols[variant % len(cols)]
            w = n * TILE + 16
            cv = Canvas(w, TILE)
            cv.part(lambda s, c: ellipse(s, c, (w / 2, 27), w / 2 - 9, 7), (238, 222, 192),
                    bevel=2.5, spec=0.2)
            cv.part(lambda s, c: rrect(s, c, 1, 0.5, w - 2, 27, 13), col, bevel=9, spec=0.45)
            rng = random.Random(_hash(self.name, "cap", n, variant))
            spots = []
            for i in range(n * 2 + 2):
                for _ in range(12):
                    x, y, rr = rng.uniform(9, w - 9), rng.uniform(6, 20), rng.uniform(2.4, 4.6)
                    if all((x - a) ** 2 + (y - b) ** 2 > (rr + q + 2) ** 2 for a, b, q in spots):
                        spots.append((x, y, rr))
                        break
            cream = (252, 246, 228) if self.style != "snow" else (255, 255, 255)
            cv.part(lambda s, c: [ellipse(s, c, (x, y), rr, rr * 0.8) for x, y, rr in spots],
                    cream, ink=None, bevel=1.5, amb=0.72)
            self.cache[key] = cv.done()
        return self.cache[key]

    def stalk(self, top, bottom):
        key = ("stalk", top, bottom)
        if key not in self.cache:
            stem = _cyl(20, TILE, STALK_COL, spec=0.25)
            ink = np.array(mul(STALK_COL, 0.45), np.uint8)
            stem[:1], stem[-1:] = ink, ink
            surf = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
            surf.blit(_surf(stem, np.full((20, TILE), 255, np.uint8)), (10, 0))
            if top or bottom:
                cv = Canvas(TILE, TILE)
                if top:                    # the ring under the cap
                    cv.part(lambda s, c: ellipse(s, c, (20, 7), 13, 3.6), mix(STALK_COL, (255, 255, 255), 0.25),
                            ow=0.7, bevel=1.5)
                if bottom:                 # a flared foot
                    cv.part(lambda s, c: ellipse(s, c, (20, 37), 14, 5), STALK_COL, ow=0.7,
                            bevel=2.5)
                surf.blit(cv.done(), (0, 0))
            self.cache[key] = _fin(surf)
        return self.cache[key]

    # ---------- lava ----------
    def lava(self):
        """(surface strip, body strip, glow): 360 px wide so any 40 px window
        of the first 320 is seamless, scrolled to make the lava flow."""
        if "lava" not in self.cache:
            W, H = 320, TILE
            rng = np.random.default_rng(_hash(self.name, "lava"))
            n = 0.6 * _tile_noise(rng, 10, 3, W, H) + 0.4 * _tile_noise(rng, 32, 6, W, H)
            y = np.arange(H, dtype=np.float32)[None, :] / H
            hot, mid, deep = (np.array(c, np.float32) for c in ((255, 196, 70), (246, 96, 24),
                                                                (150, 24, 10)))
            t = np.clip(y * 0.9 + (n - 0.5) * 0.6, 0, 1)[..., None]
            body = np.where(t < 0.5, hot * (1 - t * 2) + mid * (t * 2),
                            mid * (2 - t * 2) + deep * (t * 2 - 1))
            crust = (n > 0.66)[..., None]
            body = np.where(crust, body * 0.55, body)
            body = np.clip(body, 0, 255).astype(np.uint8)
            body = np.concatenate([body, body[:40]], axis=0)
            body_s = _fin(_surf(body, np.full(body.shape[:2], 255, np.uint8)), alpha=False)
            surf_rgb = body.copy()
            wave = 3 + 1.6 * np.sin(np.arange(W + 40) * 2 * np.pi * 8 / W)
            a = np.full(surf_rgb.shape[:2], 255, np.uint8)
            for x in range(W + 40):
                top = int(wave[x])
                a[x, :top] = 0
                surf_rgb[x, top:top + 3] = (255, 236, 150)
                surf_rgb[x, top + 3:top + 6] = (255, 190, 80)
            surf_s = _fin(_surf(surf_rgb, a))
            g = np.zeros((TILE, 28, 3), np.float32)
            fall = (np.arange(28, dtype=np.float32)[None, :] / 27.0) ** 2
            g[:] = (np.array((150, 60, 10), np.float32)[None, None, :] * fall[..., None])
            glow_s = pygame.Surface((TILE, 28))
            pygame.surfarray.blit_array(glow_s, g.astype(np.uint8))
            self.cache["lava"] = (surf_s, body_s, _fin(glow_s, alpha=False))
        return self.cache["lava"]

    # ---------- bridges ----------
    def bridge(self, c):
        key = ("bridge", c % 2)
        if key not in self.cache:
            if "bridgepair" not in self.cache:
                rng = random.Random(_hash(self.name, "bridge"))
                cv = Canvas(120, TILE)
                wood = (176, 116, 60)
                for k in range(12):
                    x = k * 10
                    cv.part(lambda s, col, x=x: rrect(s, col, x + 0.6, 0.5, 8.8, 11, 1.5),
                            mul(wood, rng.uniform(0.9, 1.08)), ink=mul(wood, 0.42), ow=0.6,
                            bevel=2, spec=0.25)
                cv.part(lambda s, col: rrect(s, col, 0, 11, 120, 3.5, 1), mul(wood, 0.62),
                        ink=None, bevel=1)
                cv.flat(lambda s: [circle(s, (64, 50, 40), (k * 10 + 5, 3), 0.7) for k in range(12)])

                def ropes(s):
                    for x0 in (0, 40, 80):
                        pts = [(x0 + t * 4, 15 + 7 * math.sin(math.pi * t / 10)) for t in range(11)]
                        thick(s, (150, 120, 80), pts, 1.1)
                cv.flat(ropes)
                self.cache["bridgepair"] = cv.done().subsurface((20, 0, 80, TILE)).copy()
            self.cache[key] = self.cache["bridgepair"].subsurface(((c % 2) * 40, 0, 40, TILE))
        return self.cache[key]

    # ---------- beanstalk, springboard, gems, checkpoints, axe, cannons ----------
    def vine(self):
        if "vine" not in self.cache:
            H = 158
            cv = Canvas(TILE, H)
            green = (76, 168, 76)
            stems = [[(20 + 6 * math.sin(y * 0.09 + ph), y) for y in range(H, 2, -4)]
                     for ph in (0.0, math.pi)]
            cv.part(lambda s, c: thick(s, c, stems[1], 3.0), mul(green, 0.78), spec=0.3)
            cv.part(lambda s, c: thick(s, c, stems[0], 3.4), green, spec=0.3)
            for k, y in enumerate(range(H - 14, 10, -18)):
                side = 1 if k % 2 else -1
                x = 20 + 6 * math.sin(y * 0.09)
                cv.part(lambda s, c, x=x, y=y, side=side: ellipse(s, c, (x + side * 7, y - 2), 6.5, 3.6,
                                                                  -0.5 * side),
                        mix(green, (180, 240, 120), 0.2), ow=0.8, spec=0.3)
            self.cache["vine"] = cv.done()
        return self.cache["vine"]

    def spring(self, squashed):
        key = ("spring", squashed)
        if key not in self.cache:
            cv = Canvas(TILE, TILE)
            top = 10 + (8 if squashed else 0)
            cv.part(lambda s, c: rrect(s, c, 4, 32, 32, 8, 2), (76, 80, 96), ow=0.8, bevel=2)
            for k in range(4):
                yy = top + 8 + k * (32 - top - 8) / 4
                cv.part(lambda s, c, yy=yy: ellipse(s, c, (20, yy + 2), 11, 2.4), (206, 212, 226),
                        ink=(90, 96, 110), ow=0.6, bevel=1, spec=0.8)
            cv.part(lambda s, c: rrect(s, c, 2, top, 36, 8, 3), (232, 70, 60), ow=0.9, bevel=2.5,
                    spec=0.5)
            cv.flat(lambda s: thick(s, (255, 226, 220), [(7, top + 2.5), (33, top + 2.5)], 1.0))
            self.cache[key] = cv.done()
        return self.cache[key]

    def gem(self):
        if "gem" not in self.cache:
            cv = Canvas(26, 30)
            cv.part(lambda s, c: poly(s, c, [(13, 2), (24, 11), (13, 28), (2, 11)]), (222, 36, 50),
                    ink=(110, 10, 22), ow=0.9, bevel=2.5, spec=0.9, shine=10)
            cv.part(lambda s, c: poly(s, c, [(13, 2), (24, 11), (13, 13), (2, 11)]), (255, 116, 116),
                    ink=None, bevel=1.5, spec=0.6)
            cv.part(lambda s, c: poly(s, c, [(2, 11), (13, 13), (13, 28)]), (172, 20, 36),
                    ink=None, bevel=1.0)
            cv.flat(lambda s: thick(s, (255, 240, 240), [(8, 7), (11, 5)], 1.0))
            self.cache["gem"] = cv.done()
        return self.cache["gem"]

    def axe(self):
        if "axe" not in self.cache:
            cv = Canvas(40, 44)
            cv.part(lambda s, c: capsule(s, c, (25, 41), (18, 6), 2.2), (156, 104, 58), spec=0.3)
            cv.part(lambda s, c: poly(s, c, [(19, 4), (8, 1), (2, 10), (3, 19), (8, 25), (19, 17)]),
                    (204, 214, 228), ink=(70, 76, 90), ow=0.9, bevel=3, spec=0.9, shine=12)
            cv.flat(lambda s: thick(s, (255, 255, 255), [(5, 9), (4, 15), (6, 20)], 0.9))
            cv.part(lambda s, c: circle(s, c, (19, 10), 2.4), (120, 120, 132), ow=0.6, spec=0.7)
            self.cache["axe"] = cv.done()
        return self.cache["axe"]

    def cannon(self, top):
        key = ("cannon", top)
        if key not in self.cache:
            cv = Canvas(TILE, TILE)
            iron, bronze = (60, 62, 76), (204, 156, 72)
            if top:
                cv.part(lambda s, c: rrect(s, c, 2, 3, 36, 37, 5), iron, ow=0.9, bevel=4, spec=0.5)
                cv.part(lambda s, c: circle(s, c, (20, 18), 11.5), bronze, ow=0.9, spec=0.8)
                cv.part(lambda s, c: circle(s, c, (20, 18), 7.5), (18, 18, 22), ink=None, amb=0.9)
                cv.flat(lambda s: [circle(s, mul(bronze, 0.9), (x, 35), 1.3) for x in (8, 20, 32)])
            else:
                cv.part(lambda s, c: rrect(s, c, 4, 0, 32, 40, 1.5), mul(iron, 0.9), ow=0.9, bevel=4,
                        spec=0.4)
                for yy in (6, 32):
                    cv.part(lambda s, c, yy=yy: rrect(s, c, 3, yy - 2, 34, 4, 1), bronze, ow=0.6,
                            bevel=1, spec=0.7)
            self.cache[key] = cv.done()
        return self.cache[key]

    # ---------- the blurred leaves in front of everything ----------
    def foreground(self):
        if "fg" in self.cache:
            return self.cache["fg"]
        fg = None
        if self.style == "grass" and cv2 is not None:
            W, H, pad = 1600, 190, 140
            rng = random.Random(_hash(self.name, "fg"))
            top = self.th["ground_top"]
            if self.style == "snow":
                base = (196, 212, 232)
            else:
                base = mix(top, (34, 96, 40), 0.45)
            surf = pygame.Surface((W + 2 * pad, H), pygame.SRCALPHA)
            x = rng.uniform(0, 80)
            clumps = []
            while x < W - 60:
                clumps.append((x, rng.uniform(95, 165), rng.uniform(70, 120)))
                x += rng.uniform(190, 360)

            def leaf(cx, cy, ln, wd, ang, col):
                """A broad pointed leaf from its base, with a midrib."""
                ca, sa = math.cos(ang), math.sin(ang)
                pts = []
                for i in range(13):
                    t = i / 12
                    half = wd * math.sin(math.pi * t) ** 0.8
                    pts.append((t * ln, -half))
                for i in range(11, 0, -1):
                    t = i / 12
                    half = wd * math.sin(math.pi * t) ** 0.8
                    pts.append((t * ln, half))
                for dx in (-W, 0, W):
                    tp = [(cx + dx + pad + px * ca - py * sa, cy + px * sa + py * ca) for px, py in pts]
                    pygame.draw.polygon(surf, (*col, 255), tp)
                    pygame.draw.line(surf, (*mul(col, 0.7), 255), tp[0], tp[12], 3)

            for cx, ch, cw in clumps:
                for i in range(rng.randint(14, 20)):
                    # leaves fan up and out from the clump's root below the screen
                    ang = -math.pi / 2 + rng.uniform(-1.15, 1.15)
                    ln = rng.uniform(0.55, 1.0) * ch * (1 - 0.3 * abs(ang + math.pi / 2))
                    tone = rng.uniform(0.7, 1.15)
                    leaf(cx + rng.uniform(-cw, cw) * 0.35, H + 12, ln, rng.uniform(16, 26),
                         ang, mul(base, tone))
            rgb = pygame.surfarray.array3d(surf).astype(np.float32)
            a = pygame.surfarray.array_alpha(surf).astype(np.float32) / 255.0
            pre = rgb * a[..., None]
            pre = cv2.GaussianBlur(pre, (0, 0), 4.5)
            a = cv2.GaussianBlur(a, (0, 0), 4.5)
            rgb = pre / np.maximum(a[..., None], 1e-3)
            rgb = np.clip(rgb * 0.78, 0, 255).astype(np.uint8)
            a = np.clip(a * 255, 0, 255).astype(np.uint8)
            full = _surf(rgb, a)
            fg = _fin(full.subsurface((pad, 0, W, H)).copy())
        self.cache["fg"] = fg
        return fg


_TILESETS = {}


def tileset(name, th):
    ts = _TILESETS.get(name)
    if ts is None:
        ts = _TILESETS[name] = TileSet(name, dict(th, **THEME_TWEAKS.get(name, {})))
    return ts


_FONTS = {}


def _font(px):
    if px not in _FONTS:
        if not pygame.font.get_init():
            pygame.font.init()
        f = None
        for name in ("arialroundedmtbold", "arialrounded", "verdanabold", "arialblack", "arial"):
            try:
                f = pygame.font.SysFont(name, px * SS, bold=True)
                if f:
                    break
            except Exception:
                f = None
        _FONTS[px] = f or pygame.font.Font(None, px * SS)
    return _FONTS[px]


# ==========================================
# DRAWING A LEVEL'S TILES
# ==========================================
def draw_tile(ts, s, level, ch, x, y, c, r, now, extras):
    """Draw one tile the HD way. False if this tile is not covered here."""
    if ch == LV.GROUND:
        _ground(ts, s, level, x, y, c, r, extras)
    elif ch == LV.BRICK:
        s.blit(ts.brick(c), (x, y))
    elif ch == LV.STONE and _cap_run(level, c, r):
        s0, s1 = _cap_run(level, c, r)
        n, k = s1 - s0 + 1, c - s0
        cap = ts.mushroom_cap(n, _hash(s0, r) % 2)
        ax, w = k * TILE + 8, TILE
        if k == 0:
            ax, w = 0, w + 8
        if k == n - 1:
            w += 8
        s.blit(cap, (x - (8 if k == 0 else 0), y), (ax, 0, w, TILE))
    elif ch == LV.STONE:
        s.blit(ts.stone(c, r), (x, y))
    elif ch == LV.STALK:
        s.blit(ts.stalk(level.tile_at(c, r - 1) != LV.STALK,
                        level.tile_at(c, r + 1) != LV.STALK), (x, y))
    elif ch == LV.LAVA:
        surf, body, glow_strip = ts.lava()
        if level.tile_at(c, r - 1) != LV.LAVA:
            off = int(c * TILE + now * 14) % 320
            wob = int(math.sin(now * 3 + c * 0.6) * 2)
            s.blit(body, (x, y + 6), (off, 6, TILE, TILE - 6))
            s.blit(surf, (x, y + wob), (off, 0, TILE, TILE))
            s.blit(glow_strip, (x, y - 28 + wob), special_flags=pygame.BLEND_RGB_ADD)
            h = _hash("bubble", c, int(now * 1.3))
            if h % 4 == 0:                     # a bubble swells and pops
                t = (now * 1.3) % 1.0
                bx = x + 8 + (h >> 4) % 24
                pygame.draw.circle(s, (255, 214, 110), (bx, y + 8 + wob), int(2 + 4 * t), 2)
        else:
            off = int(c * TILE + now * 8) % 320
            s.blit(body, (x, y), (off, 0, TILE, TILE))
    elif ch == LV.BRIDGE:
        s.blit(ts.bridge(c), (x, y))
    elif ch == LV.VINE:
        spr = ts.vine()
        s.blit(spr, (x, y + TILE - spr.get_height()))
    elif ch == LV.SPRING:
        s.blit(ts.spring((c, r) in level.bumps), (x, y))
    elif ch == LV.GEM:
        bob = math.sin(now * 3 + c) * 3
        halo = glow(24, (150, 40, 20) if int(now * 2 + c) % 2 else (120, 30, 16))
        s.blit(halo, (x + 20 - 24, int(y + 20 + bob - 24)), special_flags=pygame.BLEND_RGB_ADD)
        spr = ts.gem()
        s.blit(spr, (x + 20 - spr.get_width() // 2, int(y + 20 + bob - spr.get_height() / 2)))
        if int(now * 2 + c) % 3 == 0:          # a glint
            gx, gy = x + 14, int(y + 12 + bob)
            pygame.draw.line(s, (255, 255, 230), (gx - 4, gy), (gx + 4, gy))
            pygame.draw.line(s, (255, 255, 230), (gx, gy - 4), (gx, gy + 4))
    elif ch == LV.CHECK:
        taken = ts.checkpoint is not None and c <= ts.checkpoint
        seg, ball = ts.pole()
        for k, h in enumerate((TILE, TILE, TILE - 14)):   # from 72 px up down to the base
            s.blit(seg, (x + TILE // 2 - 3, y - 2 * TILE + 8 + k * TILE), (0, 0, 6, h))
        s.blit(ball, (x + TILE // 2 - 8, y - 2 * TILE - 2))
        pygame.draw.rect(s, (70, 70, 84), (x + 10, y + TILE - 6, 20, 6), border_radius=2)
        if taken:
            halo = glow(36, (120, 60, 10))
            s.blit(halo, (x + 34 - 36, y - 2 * TILE + 26 - 36), special_flags=pygame.BLEND_RGB_ADD)
        _flag(s, x + TILE // 2 + 3, y - 2 * TILE + 10, now + c,
              (255, 156, 56) if taken else (132, 146, 176),
              (226, 118, 30) if taken else (104, 116, 144),
              (255, 255, 255) if taken else (220, 228, 240))
    elif ch == LV.AXE:
        pulse = 0.5 + 0.5 * math.sin(now * 3)
        halo = glow(30, (int(60 + 50 * pulse), int(46 + 36 * pulse), 6))
        s.blit(halo, (x + 20 - 30, y + 18 - 30), special_flags=pygame.BLEND_RGB_ADD)
        s.blit(ts.axe(), (x, y - 4))
    elif ch == LV.CANNON:
        s.blit(ts.cannon(level.tile_at(c, r - 1) != LV.CANNON), (x, y))
    elif ch in LV.QBLOCKS:
        s.blit(ts.qblock(), (x, y))
        t = (now * 0.9 + c * 0.37) % 2.4         # a glint sweeps across now and then
        if t < 0.55:
            s.blit(ts.shine(int(t / 0.55 * 12) % 12), (x, y))
    elif ch == LV.USED:
        s.blit(ts.used(), (x, y))
    elif ch in PIPES:
        start = c
        while level.tile_at(start - 1, r) in PIPES:
            start -= 1
        half = (c - start) % 2
        body, rim = ts.pipe_parts(ch in (LV.PIPE_IN, LV.EXIT))
        s.blit(body, (x, y), (half * 40, 0, 40, TILE))
        if level.tile_at(c, r - 1) not in PIPES:
            s.blit(rim, (x - 4 + half * 4, y - 6), (half * 44, 0, 44, 26))
    elif ch == LV.COIN:
        spr = coin(int(now * 12 + c * 3))
        bob = math.sin(now * 3 + c) * 2.5
        s.blit(spr, (x + (TILE - spr.get_width()) // 2, int(y + (TILE - spr.get_height()) / 2 + bob)))
    elif ch == LV.POLE:
        seg, ball = ts.pole()
        s.blit(seg, (x + TILE // 2 - 3, y))
        if level.tile_at(c, r - 1) != LV.POLE:
            _flag(s, x + TILE // 2 + 3, y + 4, now)
            s.blit(ball, (x + TILE // 2 - 8, y - 12))
    elif ch == LV.WATER and ts.painted:
        # See-through, so the painting shows: a tint, and a bright rippling line
        # on top. In the swimming levels the painting is already underwater, so
        # only the surface is drawn.
        surface = level.tile_at(c, r - 1) != LV.WATER
        if surface or ts.name != LV.THEME_WATER:
            s.blit(ts.water(), (x, y))
        if surface:
            wob = math.sin(now * 2 + c * 0.5) * 2
            pygame.draw.line(s, (190, 230, 255), (x, y + wob), (x + TILE, y + wob), 2)
    elif ch == LV.CASTLE:
        spr = ts.castle()
        s.blit(spr, (x + TILE // 2 - spr.get_width() // 2, y + TILE - spr.get_height()))
    else:
        return False
    return True


def _flag(s, px, py, now, cloth=(250, 244, 232), shade=(226, 218, 204), emblem=None):
    """A pennant with a forked tail, waving."""
    n = 10
    top, bot = [], []
    for i in range(n + 1):
        t = i / n
        wave = math.sin(now * 4.2 - t * 5.0) * 3.0 * t
        top.append((px + 44 * t, py + 2 + 6 * t + wave))
        bot.append((px + 44 * t, py + 30 - 6 * t + wave))
    tip = (px + 34, py + 16 + math.sin(now * 4.2 - 3.9) * 2.6)
    pts = top + [tip] + bot[::-1]
    ipts = [(int(round(a)), int(round(b))) for a, b in pts]
    gfx.filled_polygon(s, ipts, cloth)
    lower = [(int(round(a)), int(round(b))) for a, b in
             [((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) for p, q in zip(top, bot)] + [tip] + bot[::-1]]
    gfx.filled_polygon(s, lower, shade)
    gfx.aapolygon(s, ipts, mul(shade, 0.5))
    cx, cy = px + 14, py + 16 + math.sin(now * 4.2 - 1.6) * 1.0
    if emblem is not None:                 # a checkpoint: a plain round badge
        gfx.filled_circle(s, int(cx), int(cy), 5, emblem)
        gfx.aacircle(s, int(cx), int(cy), 5, mul(shade, 0.6))
        return
    gfx.filled_circle(s, int(cx), int(cy), 6, (64, 168, 84))
    gfx.aacircle(s, int(cx), int(cy), 6, (30, 100, 50))
    gfx.filled_polygon(s, [(int(cx - 3), int(cy + 2)), (int(cx), int(cy - 4)), (int(cx + 3), int(cy + 2))],
                       (220, 250, 210))


def _cap_run(level, c, r):
    """(first, last) column of the stone run this tile is in, if that run is a
    mushroom platform (a stalk stands under it), else None."""
    s0 = s1 = c
    while level.tile_at(s0 - 1, r) == LV.STONE:
        s0 -= 1
    while level.tile_at(s1 + 1, r) == LV.STONE:
        s1 += 1
    if any(level.tile_at(x, r + 1) == LV.STALK for x in range(s0, s1 + 1)):
        return s0, s1
    return None


def _depth(level, c, r):
    d = 0
    while d < 6 and level.tile_at(c, r - d - 1) == LV.GROUND:
        d += 1
    return d


def _ground(ts, s, level, x, y, c, r, extras, below=False):
    rows = len(level.rows)
    if below:                                  # the cliff under the bottom row
        rr = rows - 1
        depth = _depth(level, c, rr) + (r - rr)
        top, eb = False, False
    else:
        rr = r
        depth = _depth(level, c, r)
        top = depth == 0
        eb = r + 1 < rows and level.tile_at(c, r + 1) not in level.solids
    el = c > 0 and level.tile_at(c - 1, rr) not in level.solids
    er = c + 1 < level.cols and level.tile_at(c + 1, rr) not in level.solids
    surf, dx, dy = ts.ground_tile(c, depth, top, el, er, eb)
    s.blit(surf, (x + dx, y + dy))
    if top and ts.style == "grass" and extras is not None:
        h = _hash("decor", level.name if hasattr(level, "name") else "", c, r)
        clear = all(level.tile_at(c + d, r - 1) == LV.EMPTY for d in (-1, 0, 1))
        if clear and h % 4 == 0 and not el and not er:
            spr = ts.decor()[(h >> 4) % 4]
            extras.append((spr, x + TILE // 2 - spr.get_width() // 2 + ((h >> 8) % 17) - 8,
                           y - spr.get_height() + 9))


def draw_below(ts, s, level, first, last, ox, top_y, screen_h):
    """Carry the ground down to the bottom of the screen, so a level stands on a
    cliff of earth rather than floating over sky."""
    rows = len(level.rows)
    y = top_y + rows * TILE
    r = rows
    while y < screen_h:
        for c in range(first, last):
            bottom = level.tile_at(c, rows - 1)
            if bottom == LV.GROUND:
                _ground(ts, s, level, c * TILE - ox, y, c, r, None, below=True)
            elif bottom == LV.LAVA:             # a lava pit runs down off the screen
                body = ts.lava()[1]
                s.blit(body, (c * TILE - ox, y), (int(c * TILE + y * 3) % 320, 0, TILE, TILE))
        y += TILE
        r += 1


def warm_level(ts, level, top, screen_h):
    """Build everything a level's tiles need up front, while it loads, so the
    first frame (or the first cannon, cap or lava pit) never stutters: draw
    every tile once onto a scratch surface, and load the painting."""
    background(ts.name, screen_h - top)
    ts.foreground()
    scratch = pygame.Surface((TILE * 4, TILE * 6), pygame.SRCALPHA)
    for r, row in enumerate(level.rows):
        for c, ch in enumerate(row):
            if ch != LV.EMPTY:
                draw_tile(ts, scratch, level, ch, TILE, TILE * 4, c, r, 0.0, [])
    draw_below(ts, scratch, level, 0, level.cols, 0, -len(level.rows) * TILE, TILE * 2)


def draw_foreground(ts, s, ox, screen_h):
    fg = ts.foreground()
    if fg is None:
        return
    w = fg.get_width()
    x = -((ox * FG_PARALLAX) % w)
    y = screen_h - fg.get_height() + 40
    while x < s.get_width():
        s.blit(fg, (int(x), y))
        x += w
