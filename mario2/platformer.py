"""Gesture-controlled Super Mario Bros.-style platformer: four worlds, four levels
each, in the shape of the original Worlds 1 to 4.

  1-1 overworld   1-2 underground   1-3 athletic    1-4 castle
  2-1 overworld   2-2 underwater    2-3 bridges     2-4 castle
  3-1 night       3-2 night         3-3 lifts       3-4 firebars
  4-1 buzzies     4-2 beanstalk     4-3 athletic    4-4 maze castle

Level data and geometry validation live in levels.py; this file is the engine.

Steering maps a fixed band of the camera frame straight onto speed: the band's
right edge is full speed forward, its left edge is full speed back, its middle is
stopped. The band is drawn on the camera preview. Nothing is calibrated, so it is
in the same place every session. --steer-zone LO HI moves it.

Your LEFT hand steers and your RIGHT hand throws, decided by hand detection rather
than by which side of the frame you hold them. If reversed, press H.

  Steer hand   lean left/right to walk, lean further to run,
               flick UP to jump (height scales with flick speed),
               flick up again in mid-air to double jump,
               drop the hand low to duck -- and to enter a pipe.
  Fire hand    sweep the hand quickly to throw a fireball.

Grab a mushroom to grow: big Mario takes a hit before dying and smashes bricks from
below. Green pipes with a dark mouth can be entered by ducking on them.

Deliberately forgiving, because ~50-80ms of photon-to-pixel latency is unavoidable:
coyote time, jump buffering, ledge assist, generous stomp windows.

Keyboard fallback is always live: arrows, shift=run, space=jump, X=fire, down=duck.
F toggles full screen; Esc leaves full screen, or quits from a window.

  python platformer.py [--world 1-4] [--level 1-4] [--no-camera] [--camera N]
                       [--steer-zone LO HI] [--swap-hands] [--log [PATH]]
                       [--fullscreen] [--cpu-tracking]
"""

import argparse
import collections
import csv
import math
import os
import random
import sys
import time

import pygame

import hd_art as HD
import hd_creatures as HC
import levels as LV
import music as MU
import two_hand_spike as tracker_mod
from two_hand_spike import (
    LOG_FIELDS, RUN_THRESHOLD, STEER_DEADZONE, STEER_ZONE, TwoHandTracker, clamp,
    tuning_meta,
)

STEER_ZONE_DEFAULT = STEER_ZONE

# ==========================================
# WINDOW / WORLD
# ==========================================
WIDTH, HEIGHT = 1280, 720
FPS = 60
TILE = 40
HUD_H = 64
CAM_PREVIEW = (240, 180)

# Physics, in pixels and frames at 60fps. Unchanged from the tuned version.
GRAVITY = 0.58
MAX_FALL = 14.0
WALK_SPEED = 3.1
RUN_SPEED = 6.2
DUCK_FACTOR = 0.35
AIR_CONTROL = 0.85
JUMP_MIN, JUMP_MAX = 11.2, 16.4
DOUBLE_JUMP_FACTOR = 0.88
LEDGE_SNAP = 14
COYOTE_TIME = 0.15
JUMP_BUFFER = 0.15
STOMP_BOUNCE = 8.5

# Water levels: you sink slowly and every flick is a swim stroke.
WATER_GRAVITY = 0.16
WATER_MAX_FALL = 3.2
WATER_STROKE = 5.6
WATER_DRAG = 0.72

FIREBALL_SPEED = 8.0
FIREBALL_GRAVITY = 0.30
FIREBALL_BOUNCE = -5.2
FIREBALL_LIFE = 2.6
MAX_FIREBALLS = 4
ENEMY_SPEED = 1.15
KOOPA_SPEED = 1.45
SHELL_SPEED = 7.0
CHEEP_SPEED = 1.7
LEAP_INTERVAL = 2.4
LEAP_SPEED = -13.0
PODOBOO_INTERVAL = 3.6            # long enough that the clear window
                                  # is wider than a crossing takes
PODOBOO_SPEED = -13.5

LIFT_SPEED = 1.5                  # px/frame for moving platforms
PARA_AMPLITUDE = 34               # px a paratroopa rises and falls
PARA_PERIOD = 1.9                 # s of one flap cycle
PARA_RANGE = 6 * TILE             # px either side of home a flyer patrols. Left
                                  # unbounded they drift the whole level and clip
                                  # you mid-jump 30 tiles from where they started,
                                  # which makes a level unpredictable to design for.
HAMMER_INTERVAL = 2.8             # s between thrown hammers. 1.9 gave a walking
                                  # player no window to pass underneath at all.
HAMMER_VX, HAMMER_VY = 4.6, -8.0
HAMMER_LIFE = 3.0
BULLET_SPEED = 3.4                # px/frame a Bullet Bill travels
BULLET_INTERVAL = 3.1             # s between shots from one cannon
BULLET_RANGE = 22 * TILE          # px in front of the cannon it bothers to fire
BULLET_LIFE = 6.0                 # s before a bullet gives up
LAKITU_INTERVAL = 3.4             # s between spinies dropped
SPINY_LEAD = 3.5 * TILE           # px ahead of the player a spiny is thrown
BOWSER_HP = 5                     # fireballs to finish him
BOWSER_HOP = -9.5                 # he hops rather than walks
BOWSER_HOP_EVERY = 2.2            # s
BOWSER_BREATH_EVERY = 2.7         # s
BREATH_SPEED = 5.2                # px/frame; his fire flies flat and does not drop
QUAKE_LIFE = 1.1                  # s a slam's shockwave runs before dying out
BREATH_LIFE = 0.85                # short range on purpose: at 2.2s his fire flew
                                  # 17 tiles and hit players who could not yet see
                                  # him, which is not a fight, just an ambush
FIREBAR_RATE = 1.15               # radians/second
FIREBAR_SEG = 22                  # px between fire segments

MUSHROOM_SPEED = 1.9
# The other mushrooms (World 5 on). Rot is slow on purpose: it is a trap you are
# meant to see coming out of the block and then jump or burn, not a coin flip.
ITEM_SPEED = {"mushroom": MUSHROOM_SPEED, "life": 2.3, "spring": MUSHROOM_SPEED,
              "gold": 2.1, "rot": 1.25, "fire": MUSHROOM_SPEED}
GOLD_BOUNCE = 7.0                 # px/frame; the gold one hops as it goes
POWER_TIME = 20.0                 # s every timed mushroom lasts
SPRING_TIME = POWER_TIME          # s of higher jumps
SPRING_BOOST = 1.18               # jump speed multiplier: ~1.4x the height
GOLD_TIME = POWER_TIME            # s of smashing through enemies untouched
FIRE_TIME = POWER_TIME            # s of blazing fire: three-ball volleys that
                                  # burn even buzzy beetles
FIRE_SPREAD = (-4.5, -1.0, 2.0)   # starting vy of each ball in a blazing volley
POWER_WARN = 2.0                  # s before a power runs out that it flickers

# Cinder bats (World 5-8 castles). They give a tell -- a flutter in place -- and
# then commit to an arc aimed where you WERE, so moving or firing answers them;
# a bat that homed in mid-dive could not be dodged at gesture latency.
BAT_WAKE = 5.0 * TILE             # px: how close you get before it stirs
BAT_TELL = 0.5                    # s of fluttering before the dive
BAT_SWOOP_TIME = 1.5              # s for the whole dive and climb
BAT_SWOOP_DIST = 8 * TILE         # px it travels across in one dive
BAT_REST = 2.4                    # s hanging before it can dive again

SPRINGBOARD_VY = 18.5             # px/frame up: about 7 tiles of height

# Piranha plants live in pipes. They are shy -- they will not come out while you
# are close -- and a plant never catches you standing on its pipe, because a
# jump onto a pipe at gesture latency is something you cannot see coming.
PIRANHA_W, PIRANHA_H = 30, 46     # px of plant that shows above the pipe
PIRANHA_RISE = 0.6                # s to rise (and to sink)
PIRANHA_UP = 1.3                  # s it stays out
PIRANHA_HIDE = 1.7                # s it stays down
PIRANHA_SHY = 1.7 * TILE          # px, hero centre to pipe centre: no emerging

# Octopuses (the underwater levels): they drift, then jet at where you were, and
# every third jet they squirt a cloud of ink and flee. Aimed at where you WERE,
# so a swimmer who keeps moving dodges every jet.
OCT_SINK = 0.5                    # px/frame of drift between jets
OCT_REST = 1.1                    # s between jets
OCT_PULSE = 0.55                  # s of a jet
OCT_SPEED = 3.6                   # px/frame at the peak of a jet
OCT_WAKE = 12 * TILE              # px: they only stir when you are this close
OCT_INK_RANGE = 8 * TILE
OCT_INK_EVERY = 3                 # every Nth jet is an ink-and-flee
INK_LIFE = 4.6                    # s a cloud of ink lasts

SKELETON_SPEED = 1.0              # px/frame; a shade slower than a goomba
SKELETON_REST = 3.4               # s a stomped skeleton lies in a heap
SKELETON_RATTLE = 0.8             # s of rattling before it stands: the warning
SKELETON_CLEAR = 1.6 * TILE       # it will not stand up with you this close --
                                  # rising into the player is a hit they could not
                                  # see coming, so it waits, still rattling
GROW_PAUSE = 0.35                 # s of freeze while growing/shrinking
# A smasher (Aiden's idea): a carved stone hanging on chains. It drops when you
# come within reach, so the timing is the whole game: from the tell to the floor
# takes about 0.86 s. Walking in at the edge of its reach you have ~0.45 s to
# stop; running, you are through before it lands. Its climb back is the window.
# It is solid rock: stand on its top and ride it, walk into a wall, bump your head
# on it from below. Only coming down on your head hurts, and that costs a life,
# mushroom or not.
SMASHER_W, SMASHER_H = 72, 72     # px: two tiles wide, nearly two tall
SMASHER_REACH = 2.5 * TILE        # px either side of it where you set it off
SMASHER_SHAKE = 0.5               # s it shudders before it drops: the tell
SMASHER_GRAVITY = 1.3             # px/frame^2 as it drops
SMASHER_MAX_FALL = 20.0
SMASHER_REST = 0.7                # s it sits where it landed
SMASHER_RISE = 1.5                # px/frame back up: slow, so you can get under
SMASHER_COOLDOWN = 0.8            # s at the top before it will drop again
SMASHER_JOLT = 0.3                # s the screen shakes when it lands
SMASHER_WARY = 2 * TILE           # px creatures keep from it: room to step out
                                  # from under it before you meet one
SMASHER_GRAZE = 10                # px: caught under its very edge by less than
                                  # this, you are nudged out, not squashed
WALKERS = ("goomba", "koopa", "buzzy", "spiny", "skeleton")
C_DUST = (198, 184, 158)
HURT_INVULN = 1.6                 # s of invulnerability after being shrunk
BUMP_TIME = 0.18                  # s of block bump animation
RESPAWN_PAUSE = 1.1
START_LIVES = 5
PIPE_TRAVEL = 0.7                 # s spent sliding into a pipe

# ==========================================
# THEMES -- each level looks like where it is
# ==========================================
THEMES = {
    LV.THEME_OVERWORLD: dict(
        sky_top=(92, 148, 252), sky_bottom=(150, 196, 255),
        ground=(150, 90, 44), ground_top=(86, 172, 62),
        brick=(196, 92, 44), brick_line=(140, 58, 26),
        stone=(180, 180, 190), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=True, clouds=True, stars=False, night=False,
    ),
    LV.THEME_NIGHT: dict(
        sky_top=(4, 6, 30), sky_bottom=(16, 22, 62),
        ground=(92, 62, 112), ground_top=(152, 92, 172),
        brick=(120, 80, 140), brick_line=(70, 44, 90),
        stone=(150, 150, 170), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=True, clouds=False, stars=True, night=True,
    ),
    LV.THEME_UNDERGROUND: dict(
        sky_top=(0, 0, 0), sky_bottom=(6, 8, 24),
        ground=(0, 118, 160), ground_top=(0, 168, 200),
        brick=(0, 128, 168), brick_line=(0, 78, 110),
        stone=(120, 160, 180), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=False, clouds=False, stars=False, night=False,
    ),
    LV.THEME_CASTLE: dict(
        sky_top=(0, 0, 0), sky_bottom=(24, 10, 10),
        ground=(120, 120, 128), ground_top=(160, 160, 170),
        brick=(148, 148, 156), brick_line=(96, 96, 104),
        stone=(96, 96, 104), block=(200, 150, 60), block_edge=(120, 84, 16),
        hills=False, clouds=False, stars=False, night=False,
    ),
    LV.THEME_WATER: dict(
        sky_top=(0, 60, 140), sky_bottom=(0, 108, 190),
        ground=(190, 160, 90), ground_top=(210, 190, 120),
        brick=(0, 128, 168), brick_line=(0, 78, 110),
        stone=(150, 170, 190), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=False, clouds=False, stars=True, night=False,
    ),
    # ---- Worlds 5-8: a look per world (see levels.py) ----
    LV.THEME_AUTUMN: dict(
        sky_top=(236, 132, 78), sky_bottom=(255, 214, 150),
        ground=(132, 78, 40), ground_top=(214, 130, 40),
        brick=(176, 86, 44), brick_line=(120, 52, 24),
        stone=(176, 150, 124), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=True, clouds=True, stars=False, night=False,
        hill_cols=((178, 86, 40), (206, 122, 50)), cloud_col=(255, 232, 210),
        weather="leaves",
    ),
    LV.THEME_HARVEST: dict(
        sky_top=(16, 10, 40), sky_bottom=(70, 40, 70),
        ground=(96, 58, 40), ground_top=(160, 100, 40),
        brick=(140, 80, 50), brick_line=(90, 50, 30),
        stone=(150, 130, 120), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=True, clouds=False, stars=True, night=True,
        hill_cols=((44, 30, 48), (60, 40, 60)), backdrop="moon",
        weather="fireflies",
    ),
    LV.THEME_HIGHLANDS: dict(
        sky_top=(110, 150, 214), sky_bottom=(214, 230, 248),
        ground=(104, 92, 88), ground_top=(236, 244, 252),
        brick=(150, 108, 92), brick_line=(100, 66, 56),
        stone=(186, 194, 210), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=False, clouds=True, stars=False, night=False,
        backdrop="mountains", weather="snow",
    ),
    LV.THEME_AURORA: dict(
        sky_top=(4, 8, 26), sky_bottom=(18, 36, 66),
        ground=(70, 66, 80), ground_top=(210, 222, 240),
        brick=(110, 90, 120), brick_line=(70, 54, 80),
        stone=(160, 168, 190), block=(232, 178, 62), block_edge=(150, 104, 20),
        hills=False, clouds=False, stars=True, night=True,
        backdrop="aurora", weather="snow",
    ),
    LV.THEME_STORM: dict(
        sky_top=(36, 42, 56), sky_bottom=(88, 98, 116),
        ground=(84, 76, 62), ground_top=(64, 116, 70),
        brick=(126, 88, 66), brick_line=(84, 56, 40),
        stone=(140, 146, 156), block=(214, 164, 60), block_edge=(130, 90, 20),
        hills=True, clouds=True, stars=False, night=False,
        hill_cols=((48, 82, 58), (58, 96, 66)), cloud_col=(74, 80, 96),
        weather="rain",
    ),
    LV.THEME_ASHEN: dict(
        # The glow is on the horizon, not the bottom of the screen: pits show the
        # sky, and a red-orange pit reads as lava.
        sky_top=(30, 6, 10), sky_bottom=(84, 30, 24),
        ground=(66, 52, 54), ground_top=(104, 84, 64),
        brick=(116, 62, 50), brick_line=(70, 34, 28),
        stone=(124, 112, 112), block=(214, 150, 60), block_edge=(130, 80, 20),
        hills=False, clouds=False, stars=False, night=False,
        backdrop="volcanoes", weather="ash",
    ),
    LV.THEME_KEEP: dict(
        sky_top=(8, 0, 2), sky_bottom=(42, 12, 10),
        ground=(108, 98, 104), ground_top=(146, 136, 144),
        brick=(132, 118, 124), brick_line=(84, 70, 76),
        stone=(90, 80, 88), block=(200, 150, 60), block_edge=(120, 84, 16),
        hills=False, clouds=False, stars=False, night=False,
        backdrop="torches", weather="embers",
    ),
}

# The name of each world from 5 on, shown on a title card as a level starts.
WORLD_NAMES = {5: "THE AMBER WILDS", 6: "THE FROSTPEAK HIGHLANDS",
               7: "THE STORM COAST", 8: "THE ASHEN KINGDOM"}
TITLE_CARD_SECS = 2.6

# One colour per role, everywhere: blue is the LEFT hand and moves you, orange is
# the RIGHT hand and throws fire. The HUD used to colour these by whether the hand
# was currently tracked, which meant the colours said nothing about which hand did
# what -- the thing a player actually needs to know at a glance.
C_ROLE_MOVE = (60, 170, 255)
C_ROLE_FIRE = (255, 140, 50)

C_PIPE = (26, 168, 74)
C_PIPE_DARK = (14, 108, 48)
C_PIPE_MOUTH = (10, 60, 28)
C_COIN = (252, 206, 70)
C_COIN_EDGE = (188, 138, 20)
C_FIRE_A = (255, 156, 40)
C_FIRE_B = (255, 232, 130)
C_BLAZE_RIM = (230, 50, 30)
C_WING = (250, 252, 255)
C_WING_EDGE = (120, 180, 230)
C_FLAG = (240, 240, 240)
C_FLAG_POLE = (72, 72, 84)
C_LAVA_A = (232, 70, 20)
C_LAVA_B = (255, 150, 40)
C_WATER = (40, 120, 210)
C_BRIDGE = (170, 110, 50)
C_TEXT = (255, 255, 255)
C_HUD_BG = (18, 20, 30)

# ==========================================
# SPRITES
# ==========================================
HERO_SMALL = [
    "..RRRR..",
    ".RRRRRR.",
    ".SSKSK..",
    ".SSSSSS.",
    "..RRRR..",
    ".RTRRTR.",
    ".TT..TT.",
    ".bb..bb.",
]
HERO_BIG = [
    "...RRRR...",
    "..RRRRRR..",
    "..SSKSK...",
    "..SSSSSS..",
    "...SSSS...",
    "..RRRRRR..",
    ".RRTRRTRR.",
    "RR.TTTT.RR",
    "...TTTT...",
    "...TTTT...",
    "...T..T...",
    "..bb..bb..",
    ".bbb..bbb.",
]
GOOMBA_PIXELS = [
    "..EEEE..",
    ".EEEEEE.",
    "EEWWWWEE",
    "EEWKWKEE",
    "EEEEEEEE",
    ".EEEEEE.",
    ".FF..FF.",
    "FFF..FFF",
]
KOOPA_PIXELS = [
    "...GGG..",
    "..GWKG..",
    "...GGG..",
    "..YYYY..",
    ".YGGGGY.",
    ".YGGGGY.",
    "..YYYY..",
    "..F..F..",
]
SHELL_PIXELS = [
    "........",
    "..YYYY..",
    ".YGGGGY.",
    "YGGGGGGY",
    "YGGGGGGY",
    ".YGGGGY.",
    "..YYYY..",
    "........",
]
CHEEP_PIXELS = [
    "........",
    "..RRRR..",
    ".RRWKRR.",
    "RRRRRRRO",
    "RRRRRRRO",
    ".RRRRRR.",
    "..RRRR..",
    "........",
]
PARA_PIXELS = [
    "..GGG.WW",
    ".GWKG.WW",
    "..GGG.WW",
    ".YYYYWW.",
    "YGGGGY..",
    "YGGGGY..",
    ".YYYY...",
    ".F..F...",
]
BUZZY_PIXELS = [
    "........",
    "..KKKK..",
    ".KBBBBK.",
    "KBBBBBBK",
    "KBBWKWBK",
    ".KBBBBK.",
    "..KKKK..",
    ".F....F.",
]
HAMMER_BRO_PIXELS = [
    "..GGGG..",
    ".GWKWKG.",
    "..GGGG..",
    ".YHHHHY.",
    "HYGGGGYH",
    ".YGGGGY.",
    "..YYYY..",
    ".FF..FF.",
]
SPINY_PIXELS = [
    "K.K.K.K.",
    ".KKKKKK.",
    "KOOOOOOK",
    "KOWKWKOK",
    ".OOOOOO.",
    "..OOOO..",
    ".F....F.",
    "........",
]
LAKITU_PIXELS = [
    "..WWWW..",
    ".WWWWWW.",
    "WW.GG.WW",
    "WWGWKGWW",
    ".WGGGGW.",
    "..WWWW..",
    "...GG...",
    "..G..G..",
]
MUSHROOM_PIXELS = [
    "..MMMM..",
    ".MWWMWM.",
    "MWWMMWWM",
    "MMMMMMMM",
    ".SSSSSS.",
    ".SKSSKS.",
    ".SSSSSS.",
    "..SSSS..",
]
# The other mushrooms. Same stalk and face as the plain one so they read as
# mushrooms at a glance; the cap is what tells you which one it is.
LIFE_MUSH_PIXELS = [                 # a heart for a cap: an extra life
    ".QQ..QQ.",
    "QWQQQQQQ",
    "QQQQQQQQ",
    ".QQQQQQ.",
    ".SSQQSS.",
    ".SKSSKS.",
    ".SSSSSS.",
    "..SSSS..",
]
SPRING_MUSH_PIXELS = [               # an up-chevron on a teal cap: big jumps
    "..JJJJ..",
    ".JJWWJJ.",
    "JJWJJWJJ",
    "JWJJJJWJ",
    ".SSSSSS.",
    ".SKSSKS.",
    ".SSSSSS.",
    "..SSSS..",
]
GOLD_MUSH_PIXELS = [                 # a shining gold cap: untouchable
    "..ZZZZ..",
    ".ZWZZzZ.",
    "ZWZZZzZZ",
    "zZZZZZZz",
    ".SSSSSS.",
    ".SKSSKS.",
    ".SSSSSS.",
    "..SSSS..",
]
FIRE_MUSH_PIXELS = [                 # a flame-orange cap with a hot core: blazing fire
    "..OOOO..",
    ".OMYYMO.",
    "OMYWWYMO",
    "OOMYYMOO",
    ".SSSSSS.",
    ".SKSSKS.",
    ".SSSSSS.",
    "..SSSS..",
]
ROT_MUSH_PIXELS = [                  # a sickly spotted cap and a scowl: poison
    "..VVVV..",
    ".VyVVyV.",
    "VVVVyVVV",
    "VyVVVVVV",
    ".ssssss.",
    ".sKssKs.",
    ".ssKKss.",
    "..ssss..",
]
# Skeletons, World 8. Ten rows rather than eight: they stand a head taller than a
# goomba, which is most of what makes them read as walking bones. Face left.
SKELETON_A = [
    "..DDDD..",
    ".DDDDDD.",
    ".DeDDeD.",
    ".DDDDDd.",
    "..DKDK..",
    "...dD...",
    ".DdDdDD.",
    "D.dDdD.D",
    "...dD...",
    "..D..D..",
]
SKELETON_B = SKELETON_A[:8] + [
    "...dD...",
    "...DD...",
]
BAT_HANG = [                         # folded, upside down, ember eyes open
    "...KK...",
    "..NNNN..",
    ".nNNNNn.",
    ".nNeeNn.",
    "..NNNN..",
    "...NN...",
]
BAT_UP = [
    "n......n",
    "nn.NN.nn",
    ".nNNNNn.",
    "..NeeN..",
    "...NN...",
    "........",
]
BAT_DOWN = [
    "........",
    "...NN...",
    "..NNNN..",
    ".nNeeNn.",
    "nn.NN.nn",
    "n......n",
]
OCTOPUS_OPEN = [                     # tentacles trailing: drifting
    "..UUUU..",
    ".uUUUUU.",
    "UUWKUWKU",
    "UUUUUUUU",
    ".UUUUUU.",
    "U.UUUU.U",
    "U.U..U.U",
    ".U....U.",
]
OCTOPUS_SHUT = [                     # tentacles gathered: mid-jet
    "..UUUU..",
    ".uUUUUU.",
    "UUWKUWKU",
    "UUUUUUUU",
    ".UUUUUU.",
    "..UUUU..",
    "..U..U..",
    "..U..U..",
]
BONES_PIXELS = [                     # stomped: a heap that pulls itself back up
    "........",
    "........",
    "........",
    "........",
    "........",
    "........",
    "...DDD..",
    "..DeDd..",
    ".dDDdDD.",
    "DDdDDdDD",
]
PIXEL_COLORS = {
    "R": (224, 52, 48), "S": (250, 200, 156), "T": (46, 82, 200),
    "Q": (236, 84, 140), "J": (40, 170, 190), "Z": (250, 196, 40),
    "z": (196, 128, 20), "V": (104, 112, 52), "y": (206, 214, 80),
    "s": (196, 198, 176), "D": (232, 226, 206), "d": (160, 150, 130),
    "e": (255, 110, 40), "N": (96, 66, 84), "n": (226, 104, 52),
    "U": (150, 74, 176), "u": (206, 132, 220),
    "K": (20, 20, 30), "E": (168, 84, 36),
    "F": (72, 40, 20), "W": (250, 250, 250), "G": (60, 180, 70),
    "Y": (240, 210, 90), "M": (228, 60, 50), "O": (250, 170, 60),
    "B": (60, 60, 90),          # buzzy beetle shell
    "H": (190, 190, 200),       # hammer
    "b": (86, 44, 20),          # boots
}


def build_sprite(pixels, scale, flip=False):
    w, h = len(pixels[0]), len(pixels)
    surf = pygame.Surface((w * scale, h * scale), pygame.SRCALPHA)
    for row, line in enumerate(pixels):
        for col, ch in enumerate(line):
            if ch == ".":
                continue
            c = col if not flip else (w - 1 - col)
            surf.fill(PIXEL_COLORS[ch], (c * scale, row * scale, scale, scale))
    return surf


# ---------- the Magma King, the World 8 boss ----------
# Too big and too animated for an 8x8 pixel map: he is drawn from outlined shapes
# instead, facing right, on a canvas in "design px", at 2x and then smoothed down
# so the ink lines stay clean. Low-slung on purpose: his fire leaves at leg height
# (so a jump clears it), so his mouth sits at leg height too and the jet visibly
# comes out of it.
MK_W, MK_H = 138, 112             # canvas, design px
MK_ANCHOR_X = 80                  # canvas x that sits over the middle of his hitbox
MK_FOOT_Y = 108                   # canvas y of the soles of his feet
MK_SS = 2                         # supersampling
MK_SCALE = 1.25                   # on screen: a final boss should tower a bit
MK_HINGE = (98, 86)               # jaw hinge: the head pivots round this
MK_INK = (24, 12, 16)
MK_SKIN, MK_SKIN_DK, MK_SKIN_LT = (104, 92, 110), (72, 62, 82), (140, 128, 146)
MK_BELLY, MK_BELLY_DK = (188, 168, 140), (146, 126, 104)
MK_SHELL, MK_SHELL_LT, MK_SHELL_RIM = (36, 28, 44), (78, 66, 96), (60, 50, 70)
MK_BONE, MK_BONE_DK = (236, 224, 196), (184, 168, 138)
MK_IRON, MK_IRON_LT = (98, 98, 112), (160, 160, 176)
MK_CRACK = [                      # glowing seams in the shell
    [(30, 62), (38, 53), (36, 45), (44, 38)],
    [(38, 53), (48, 59), (58, 52), (66, 57), (75, 49)],
    [(58, 52), (56, 43), (62, 35)],
    [(48, 59), (46, 70), (54, 78), (52, 88)],
    [(66, 57), (74, 67), (84, 66), (89, 74)],
    [(74, 67), (70, 79), (76, 88)],
    [(22, 76), (34, 73), (46, 70)],
]
MK_SHARDS = [((28, 42), (19, 26)), ((43, 32), (37, 13)),   # (base, tip) of the
             ((60, 28), (59, 9)), ((76, 34), (82, 17))]     # obsidian ridge


def _lerp_col(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3))


def _bez(p0, p1, p2, p3, n=12):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0]
                    + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1]
                    + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def _taper(line, w0, w1):
    """A polygon around a centreline, w0 wide at the root and w1 at the tip."""
    left, right = [], []
    n = len(line)
    for i, (x, y) in enumerate(line):
        ax, ay = line[max(0, i - 1)]
        bx, by = line[min(n - 1, i + 1)]
        dx, dy = bx - ax, by - ay
        d = math.hypot(dx, dy) or 1.0
        w = (w0 + (w1 - w0) * i / (n - 1)) / 2
        left.append((x - dy / d * w, y + dx / d * w))
        right.append((x + dy / d * w, y - dx / d * w))
    return left + right[::-1]


def _rot(pts, angle, pivot=MK_HINGE):
    c, s = math.cos(angle), math.sin(angle)
    px, py = pivot
    return [(px + (x - px) * c - (y - py) * s, py + (x - px) * s + (y - py) * c)
            for x, y in pts]


def _ink(surf, pts, fill, width=1.6):
    """Fill a polygon and give it a round-jointed ink outline."""
    p = [(x * MK_SS, y * MK_SS) for x, y in pts]
    pygame.draw.polygon(surf, fill, p)
    w = max(1, round(width * MK_SS))
    pygame.draw.lines(surf, MK_INK, True, p, w)
    for x, y in p:
        pygame.draw.circle(surf, MK_INK, (round(x), round(y)), w // 2)


def _stroke(surf, pts, col, width):
    p = [(x * MK_SS, y * MK_SS) for x, y in pts]
    w = max(1, round(width * MK_SS))
    pygame.draw.lines(surf, col, False, p, w)
    for x, y in p:
        pygame.draw.circle(surf, col, (round(x), round(y)), w // 2)


def _dot(surf, centre, r, col):
    pygame.draw.circle(surf, col, (round(centre[0] * MK_SS),
                                   round(centre[1] * MK_SS)), max(1, round(r * MK_SS)))


def _leg(x0, x1, top, ground):
    """A thick pillar of a leg with a splayed foot, toes forward (to the right)."""
    return [(x0 + 3, top), (x1 - 3, top), (x1, ground - 9), (x1 + 4, ground - 4),
            (x1 + 4, ground), (x0 - 2, ground), (x0 - 1, ground - 6)]


def _claws(surf, x1, ground):
    for k in range(3):
        tx = x1 - 9 + k * 5
        _ink(surf, [(tx, ground - 5), (tx + 7, ground - 1), (tx, ground)],
             MK_BONE, 1.2)


def draw_magma_king(mouth, glow, pal=None, scale=None):
    """One frame of the boss, facing right.

    mouth: 0 shut .. 1 roaring wide.  glow: 0 embers .. 1 white-hot, for the cracks
    in his shell, his eye and his throat -- it climbs as he winds up to breathe.
    """
    pal = pal or MAGMA_KING_PAL
    S = MK_SS
    surf = pygame.Surface((MK_W * S, MK_H * S), pygame.SRCALPHA)
    ground = MK_FOOT_Y
    hot = _lerp_col(*pal["hot"], glow)
    warm = _lerp_col(*pal["warm"], glow)

    # Tail, sweeping back, with a row of small obsidian spurs.
    _ink(surf, _bez((26, 82), (14, 86), (8, 94), (1, 102))
         + _bez((1, 102), (10, 105), (22, 106), (34, 104)), pal["skin"])
    for bx, by, tx, ty in ((9, 94, 4, 88), (15, 89, 11, 82)):
        _ink(surf, [(bx - 3, by + 1), (tx, ty), (bx + 3, by - 1)], pal["shell"], 1.2)

    # Far legs, in shadow, a step up the screen so they read as further away.
    _ink(surf, _leg(42, 62, 82, ground - 3), pal["skin_dk"])
    _ink(surf, _leg(62, 84, 82, ground - 3), pal["skin_dk"])

    # Body, and the ash-pale plates of his belly under the shell.
    _ink(surf, _bez((22, 90), (22, 70), (96, 70), (98, 90))
         + _bez((98, 90), (96, 106), (24, 106), (22, 90)), pal["skin"])
    _ink(surf, [(34, 93), (86, 93), (84, 102), (36, 102)], pal["belly"], 1.2)
    for x in range(42, 84, 8):
        _stroke(surf, [(x, 94), (x - 1, 101)], pal["belly_dk"], 1.0)

    # Near legs.
    for x0, x1 in ((28, 54), (72, 98)):
        _ink(surf, _leg(x0, x1, 84, ground), pal["skin"])
        _stroke(surf, [(x0 + 4, 92), (x0 + 9, 90)], pal["skin_dk"], 1.2)
        _stroke(surf, [(x0 + 5, 98), (x0 + 11, 96)], pal["skin_dk"], 1.2)
        _claws(surf, x1, ground)

    # Neck.
    _ink(surf, [(80, 60), (98, 64), (102, 90), (82, 96)], pal["skin"])

    # The shell: a cracked obsidian dome with a riveted rim.
    top = _bez((14, 94), (8, 58), (24, 26), (52, 26)) \
        + _bez((52, 26), (80, 26), (98, 56), (94, 90))
    bottom = _bez((94, 90), (70, 99), (36, 101), (14, 94))
    _ink(surf, top + bottom, pal["shell"], 2.0)
    _stroke(surf, _bez((19, 76), (14, 52), (28, 36), (47, 32)), pal["shell_lt"], 2.2)
    rim_up = [(x, y - 7) for x, y in bottom[::-1]]
    _ink(surf, bottom + rim_up, pal["shell_rim"], 1.4)
    for i in range(2, len(bottom) - 1, 2):
        x, y = bottom[i]
        _stroke(surf, [(x, y - 1), (x + 1, y - 6)], MK_INK, 1.0)
        _dot(surf, (x + 3, y - 4), 0.9, pal["shell_lt"])

    # Heat bleeding out round the cracks, added on top so it only lights the shell.
    halo = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    for crack in MK_CRACK:
        for (ax, ay), (bx, by) in zip(crack, crack[1:]):
            for t in (0.0, 0.5):
                _dot(halo, (ax + (bx - ax) * t, ay + (by - ay) * t), 4.5,
                     _lerp_col(*pal["halo"], glow))
    surf.blit(halo, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    for crack in MK_CRACK:
        _stroke(surf, crack, pal["seam"], 3.2)
        _stroke(surf, crack, warm, 2.0)
        _stroke(surf, crack, hot, 0.9)

    # Obsidian shards along the ridge, each with a lit facet.
    for (bx, by), (tx, ty) in MK_SHARDS:
        dx, dy = tx - bx, ty - by
        d = math.hypot(dx, dy)
        nx, ny = -dy / d * 6, dx / d * 6
        mid = (bx + dx * 0.55, by + dy * 0.55)
        shard = [(bx - nx, by - ny), (mid[0] - nx * 0.8, mid[1] - ny * 0.8),
                 (tx, ty), (mid[0] + nx * 0.8, mid[1] + ny * 0.8), (bx + nx, by + ny)]
        _ink(surf, shard, pal["shell"], 1.4)
        pygame.draw.polygon(surf, pal["shell_lt"], [
            (p[0] * S, p[1] * S) for p in (shard[0], shard[1], shard[2], (bx, by))])

    # Head, drawn a size up round the hinge so it holds its own against the shell.
    # The jaw drops round the hinge and the skull tips back a little as it does,
    # which is what turns "mouth open" into a roar.
    hs = 1.22
    lift = -0.16 * mouth
    drop = 0.55 * mouth

    def head(pts):
        hx, hy = MK_HINGE
        return _rot([(hx + (x - hx) * hs, hy + (y - hy) * hs) for x, y in pts], lift)

    def jawp(pts):
        hx, hy = MK_HINGE
        return _rot([(hx + (x - hx) * hs, hy + (y - hy) * hs) for x, y in pts], drop)

    skull = head(_bez((92, 72), (94, 58), (108, 54), (116, 64))
                 + _bez((116, 64), (121, 68), (126, 71), (127, 79))
                 + [(125, 85), (100, 86), (92, 80)])
    jaw = jawp([(95, 84), (122, 85), (120, 90), (111, 95), (99, 95), (93, 90)])

    # Throat, then the jaw with its lower teeth, so the skull covers the hinge.
    _ink(surf, [head([(94, 84)])[0], head([(124, 85)])[0], jawp([(121, 86)])[0],
                jawp([(100, 92)])[0]],
         _lerp_col(*pal["throat"], glow * mouth), 1.0)
    if mouth > 0.2:
        _dot(surf, _rot(head([(108, 87)]), drop * 0.4)[0], (3 + 3 * mouth) * hs, hot)
    for x in (105, 111, 117):
        _ink(surf, jawp([(x - 2, 85), (x, 81), (x + 2, 85)]), pal["bone"], 1.0)
    _ink(surf, jaw, pal["skin"])
    _stroke(surf, jawp([(101, 91), (116, 90)]), pal["skin_dk"], 1.0)

    horn_far = head(_taper(_bez((106, 62), (103, 51), (98, 45), (91, 42)), 6, 0.6))
    _ink(surf, horn_far, pal["bone_dk"], 1.4)

    _ink(surf, skull, pal["skin"])
    _ink(surf, head([(97, 70), (106, 62), (103, 68)]), pal["skin_lt"], 0.0)
    for x in (103, 109, 115, 121):                       # upper teeth
        size = 5 if x == 115 else 3.4
        _ink(surf, head([(x - 2, 85.5), (x, 85.5 + size), (x + 2, 85.5)]),
             pal["bone"], 1.0)
    _stroke(surf, head([(97, 78), (103, 80)]), pal["skin_dk"], 1.2)   # cheek
    _stroke(surf, head([(96, 82), (101, 83)]), pal["skin_dk"], 1.2)
    ex, ey = head([(110, 73)])[0]
    rx, ry = 5.0 * hs, 3.9 * hs
    pygame.draw.ellipse(surf, MK_INK, ((ex - rx) * S, (ey - ry) * S, 2 * rx * S,
                                       2 * ry * S))
    pygame.draw.ellipse(surf, hot, ((ex - rx + 1.2) * S, (ey - ry + 1.2) * S,
                                    (2 * rx - 2.4) * S, (2 * ry - 2.4) * S))
    pygame.draw.ellipse(surf, MK_INK, ((ex - 0.8) * S, (ey - ry + 1.2) * S,
                                       1.8 * S, (2 * ry - 2.4) * S))
    _ink(surf, head([(101, 64), (113, 66), (120, 74), (104, 68.5)]),  # brow,
         pal["skin_dk"], 1.3)                               # slanting down: a scowl
    nose = head([(122.5, 75.5)])[0]
    pygame.draw.ellipse(surf, MK_INK, ((nose[0] - 2) * S, (nose[1] - 1.2) * S,
                                       4 * S, 2.4 * S))
    _dot(surf, nose, 0.7, warm)

    horn = head(_taper(_bez((100, 65), (95, 53), (89, 47), (81, 45)), 8, 0.8))
    _ink(surf, horn, pal["bone"], 1.6)
    for i in (3, 6):                                     # growth rings
        _stroke(surf, [horn[i], horn[-1 - i]], pal["bone_dk"], 1.0)

    if pal.get("crown"):
        # An iron crown, a size too small, with an ember set in it.
        _ink(surf, head([(99, 61), (113, 58.5), (116, 49), (111.5, 54),
                         (107.5, 45.5), (104, 54.5), (99.5, 50.5)]), pal["iron"], 1.4)
        _stroke(surf, head([(100.5, 59), (112, 57)]), pal["iron_lt"], 1.0)
        gem = head([(106.5, 57.5)])[0]
        _dot(surf, gem, 2.2, MK_INK)
        _dot(surf, gem, 1.4, hot)

    return pygame.transform.smoothscale(
        surf, (round(MK_W * (scale or MK_SCALE)),
               round(MK_H * (scale or MK_SCALE))))

# Each boss is the same rig in a different hide. Cracks, eye and throat take the
# "hot"/"warm"/"halo" ramps, so a boss's fire colour runs through its whole body.
MAGMA_KING_PAL = dict(
    skin=MK_SKIN, skin_dk=MK_SKIN_DK, skin_lt=MK_SKIN_LT,
    belly=MK_BELLY, belly_dk=MK_BELLY_DK,
    shell=MK_SHELL, shell_lt=MK_SHELL_LT, shell_rim=MK_SHELL_RIM,
    bone=MK_BONE, bone_dk=MK_BONE_DK, iron=MK_IRON, iron_lt=MK_IRON_LT,
    hot=((255, 120, 30), (255, 236, 150)), warm=((150, 40, 12), (255, 120, 30)),
    halo=((40, 10, 0), (120, 44, 6)), seam=(90, 20, 8),
    throat=((96, 18, 20), (255, 150, 40)), crown=True,
)
WHELP_PAL = dict(MAGMA_KING_PAL,              # young, rust-red, no crown yet
                 skin=(160, 84, 58), skin_dk=(118, 56, 40), skin_lt=(200, 118, 86),
                 shell=(74, 30, 26), shell_lt=(128, 64, 52), shell_rim=(100, 46, 38),
                 crown=False)
WARDEN_PAL = dict(MAGMA_KING_PAL,             # slate hide, white-hot slag seams
                  skin=(90, 100, 116), skin_dk=(60, 68, 84), skin_lt=(128, 140, 158),
                  shell=(46, 44, 50), shell_lt=(98, 94, 104), shell_rim=(72, 68, 76),
                  hot=((255, 214, 110), (255, 255, 226)),
                  warm=((170, 96, 20), (255, 200, 80)),
                  halo=((40, 26, 0), (120, 90, 20)), seam=(80, 50, 10),
                  throat=((90, 60, 30), (255, 220, 120)), crown=False)
DRAKE_PAL = dict(MAGMA_KING_PAL,              # storm-blue, lightning in the seams
                 skin=(54, 90, 102), skin_dk=(34, 62, 72), skin_lt=(88, 128, 140),
                 shell=(24, 30, 54), shell_lt=(64, 78, 126), shell_rim=(42, 50, 84),
                 hot=((90, 200, 255), (226, 250, 255)),
                 warm=((20, 60, 130), (90, 200, 255)),
                 halo=((0, 10, 40), (10, 54, 130)), seam=(10, 30, 70),
                 throat=((20, 40, 80), (140, 220, 255)), crown=False)

# The four castle bosses. Same hop-and-fire rhythm the bot and the player already
# know from the Magma King, each with one thing of its own:
#   breath  -- a jet at leg height, jump it
#   double  -- two jets in quick succession, so one jump is not enough
#   quake   -- no fire: he slams down, and a shockwave runs out along the floor
BOSSES = {
    "whelp": dict(name="CINDER WHELP", hp=3, scale=0.95, pal=WHELP_PAL,
                  hop=-8.0, hop_every=1.7, breath_every=2.9, attack="breath"),
    "warden": dict(name="SLAG WARDEN", hp=4, scale=1.1, pal=WARDEN_PAL,
                   hop=-11.0, hop_every=2.6, breath_every=None, attack="quake"),
    "drake": dict(name="STORM DRAKE", hp=4, scale=1.1, pal=DRAKE_PAL,
                  hop=-9.0, hop_every=2.3, breath_every=3.1, attack="double"),
    "bowser": dict(name="MAGMA KING", hp=BOWSER_HP, scale=MK_SCALE,
                   pal=MAGMA_KING_PAL, hop=BOWSER_HOP, hop_every=BOWSER_HOP_EVERY,
                   breath_every=BOWSER_BREATH_EVERY, attack="breath"),
}
DOUBLE_GAP = 0.45                 # s between a drake's two jets
QUAKE_SPEED = 4.2                 # px/frame a shockwave runs along the floor


# ==========================================
# ENTITIES
# ==========================================
class Fireball:
    R = 7

    def __init__(self, x, y, vx, born, vy=2.0, blaze=False, volley=0):
        self.x, self.y = float(x), float(y)
        self.vx, self.vy = vx, vy
        self.born = born
        self.alive = True
        self.blaze = blaze            # thrown under a fire mushroom
        self.volley = volley          # the balls of one throw share this

    def update(self, level, now):
        if now - self.born > FIREBALL_LIFE:
            self.alive = False
            return
        self.vy = min(self.vy + FIREBALL_GRAVITY, MAX_FALL)
        self.x += self.vx
        self.y += self.vy
        if level.solid_at(self.x, self.y + self.R):
            self.y = math.floor((self.y + self.R) / TILE) * TILE - self.R
            self.vy = FIREBALL_BOUNCE
        if level.solid_at(self.x + math.copysign(self.R, self.vx), self.y):
            self.alive = False
        if not (0 <= self.x <= level.pw) or self.y > level.ph + 100:
            self.alive = False

    def rect(self):
        return pygame.Rect(int(self.x - self.R), int(self.y - self.R),
                           self.R * 2, self.R * 2)


class Hammer:
    """A thrown hammer, or -- flat=True -- a boss's jet of fire, or -- quake=True
    -- a slam's shockwave running along the floor."""
    R = 9

    def __init__(self, x, y, vx, born, flat=False, quake=False):
        self.x, self.y = float(x), float(y)
        self.flat = flat
        self.quake = quake
        self.vx, self.vy = vx, 0.0 if flat else HAMMER_VY
        self.born = born
        self.alive = True
        self.spin = 0.0

    def rect(self):
        return pygame.Rect(int(self.x - self.R), int(self.y - self.R),
                           self.R * 2, self.R * 2)

    def update(self, level, now):
        life = QUAKE_LIFE if self.quake else BREATH_LIFE if self.flat else HAMMER_LIFE
        if now - self.born > life:
            self.alive = False
            return
        if not self.flat:
            self.vy = min(self.vy + GRAVITY, MAX_FALL)
        self.x += self.vx
        self.y += self.vy
        self.spin += 0.5
        if self.y > level.ph + 120 or not (-40 <= self.x <= level.pw + 40):
            self.alive = False


class Ink:
    """A cloud of octopus ink: harmless, but it hides whatever is inside it."""

    def __init__(self, x, y, born):
        self.x, self.y, self.born = float(x), float(y), born
        self.alive = True
        # A fixed scatter of blobs, so a cloud looks the same every time.
        self.blobs = [(math.cos(i * 2.4) * (10 + (i % 5) * 15),
                       math.sin(i * 2.4) * (8 + (i % 4) * 12), 24 + (i * 7) % 20)
                      for i in range(16)]

    def update(self, now):
        if now - self.born > INK_LIFE:
            self.alive = False

    def scale(self, now):
        return 0.35 + 0.65 * min(1.0, (now - self.born) / 0.7)

    def alpha(self, now):
        age = now - self.born
        fade = max(0.0, (age - 0.55 * INK_LIFE) / (0.45 * INK_LIFE))
        return int(236 * (1.0 - fade))

    def covers(self, px, py, now):
        sc = self.scale(now)
        return any(math.hypot(px - (self.x + bx * sc), py - (self.y + by * sc)) < r * sc
                   for bx, by, r in self.blobs)


# ==========================================
# REWARD EFFECTS
# ==========================================
# Purely visual: nothing in here touches the simulation, so a reward animation can
# never change how a level plays. Positions are world px like everything else
# drawn under the camera; the level-clear fireworks are in screen px instead.
FX_GRAVITY = 900.0                # px/s^2 for sparks, chunks and confetti
POPUP_RISE = 52.0                 # px a score popup floats up over its life
POPUP_LIFE = 0.95                 # s
HUD_PULSE = 0.35                  # s a HUD counter swells after it goes up
C_SPARK = (255, 250, 214)
C_1UP = (120, 240, 120)
# Two colours per mushroom: its cap, and a lighter glint.
MUSH_FX = {
    "mushroom": ((228, 60, 50), (255, 255, 255)),
    "life": ((236, 84, 140), (255, 196, 220)),
    "spring": ((40, 170, 190), (176, 242, 252)),
    "gold": ((250, 196, 40), (255, 246, 196)),
    "fire": ((250, 120, 40), (255, 230, 130)),
    "rot": ((104, 112, 52), (206, 214, 80)),
}
FIREWORK_COLORS = [(255, 90, 90), (255, 206, 70), (110, 220, 255),
                   (150, 255, 130), (255, 130, 230), (255, 255, 255)]


class Spark:
    """One particle. kind: dot, star (a cross-glint), chunk (a square that
    tumbles), confetti (a flat strip that flutters as it falls)."""
    __slots__ = ("x", "y", "vx", "vy", "born", "life", "color", "size", "grav",
                 "kind", "screen", "drag")

    def __init__(self, x, y, vx, vy, born, life, color, size, grav, kind, screen,
                 drag=0.0):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.born, self.life = born, life
        self.color, self.size, self.grav = color, size, grav
        self.kind, self.screen, self.drag = kind, screen, drag


class Popup:
    __slots__ = ("x", "y", "text", "born", "life", "color", "big")

    def __init__(self, x, y, text, born, color, big):
        self.x, self.y, self.text, self.born = x, y, text, born
        self.life = POPUP_LIFE * (1.5 if big else 1.0)
        self.color, self.big = color, big


class Effects:
    """Every reward animation in the game: score popups, bursts, rings, coins
    springing out of blocks, HUD counters that pulse, and level-clear fireworks."""

    def __init__(self):
        self.rng = random.Random(7)   # its own and seeded: reproducible, and never
                                      # touches anything the game rolls
        self.hud_pulse = {}
        self.clear()

    def clear(self):
        self.sparks, self.popups, self.rings, self.coins, self.shells = [], [], [], [], []

    # ---- spawning ----
    def pop(self, x, y, text, now, color=C_TEXT, big=False):
        self.popups.append(Popup(x, y, text, now, color, big))

    def burst(self, x, y, now, colors, n=14, speed=260.0, life=0.55, size=4.0,
              grav=FX_GRAVITY * 0.35, kind="dot", screen=False, up=0.0):
        rng = self.rng
        for i in range(n):
            a = 2 * math.pi * i / n + rng.uniform(-0.3, 0.3)
            sp = speed * rng.uniform(0.5, 1.0)
            self.sparks.append(Spark(
                x, y, math.cos(a) * sp, math.sin(a) * sp - up, now,
                life * rng.uniform(0.7, 1.15), rng.choice(colors),
                size * rng.uniform(0.7, 1.2), grav, kind, screen))

    def ring(self, x, y, now, color, radius=64.0, life=0.45, screen=False):
        self.rings.append((x, y, now, life, color, radius, screen))

    def coin(self, x, y, now):
        """A coin knocked out of a ? block: it jumps, spins, and bursts at the top."""
        self.coins.append([x, y, -560.0, now])

    def debris(self, x, y, now, color, line):
        """A broken brick: four chunks thrown up and out, tumbling as they fall."""
        for dx, vx in ((-8, -170), (8, 170), (-6, -110), (6, 110)):
            self.sparks.append(Spark(x + dx, y, vx, -self.rng.uniform(380, 520),
                                     now, 0.9, self.rng.choice((color, line)),
                                     9.0, FX_GRAVITY * 1.4, "chunk", False))

    def pulse(self, now, *keys):
        for k in keys:
            self.hud_pulse[k] = now

    def celebrate(self, now):
        """Level clear: a run of fireworks over the screen, then confetti."""
        rng = self.rng
        for i in range(8):
            self.shells.append([now + 0.1 + i * 0.32 + rng.uniform(0, 0.12),
                                rng.uniform(0.14, 0.86) * WIDTH,
                                rng.uniform(0.2, 0.46) * HEIGHT,
                                rng.choice(FIREWORK_COLORS)])
        for _ in range(70):
            self.sparks.append(Spark(
                rng.uniform(0, WIDTH), rng.uniform(-HEIGHT * 0.5, -10),
                rng.uniform(-50, 50), rng.uniform(60, 160), now + rng.uniform(0, 0.6),
                3.2, rng.choice(FIREWORK_COLORS), rng.uniform(8, 12),
                FX_GRAVITY * 0.06, "confetti", True, drag=1.0))

    # ---- stepping ----
    def update(self, dt, now):
        alive = []
        for sp in self.sparks:
            age = now - sp.born
            if age >= sp.life:
                continue
            if age >= 0:
                sp.vy += sp.grav * dt
                if sp.drag:
                    sp.vx += math.sin(now * 5 + sp.x * 0.05) * 160 * dt   # flutter
                    sp.vx *= max(0.0, 1 - sp.drag * dt)
                sp.x += sp.vx * dt
                sp.y += sp.vy * dt
            alive.append(sp)
        self.sparks = alive
        self.popups = [p for p in self.popups if now - p.born < p.life]
        self.rings = [r for r in self.rings if now - r[2] < r[3]]
        coins = []
        for c in self.coins:
            c[2] += FX_GRAVITY * 1.6 * dt
            c[1] += c[2] * dt
            if c[2] > 140:            # past the top of its jump: burst
                self.burst(c[0], c[1], now, (C_COIN, C_SPARK), n=10, speed=170,
                           life=0.4, size=3, kind="star")
            else:
                coins.append(c)
        self.coins = coins
        shells = []
        for sh in self.shells:
            if now >= sh[0] + 0.5:
                self.burst(sh[1], sh[2], now, (sh[3], sh[3], C_SPARK), n=40,
                           speed=340, life=1.1, size=6, grav=FX_GRAVITY * 0.18,
                           screen=True)
                self.burst(sh[1], sh[2], now, (C_SPARK,), n=10, speed=140,
                           life=0.7, size=4, kind="star", screen=True)
                self.ring(sh[1], sh[2], now, sh[3], radius=110, life=0.5,
                          screen=True)
            else:
                shells.append(sh)
        self.shells = shells

    def pulse_k(self, key, now):
        """0..1: how far into its swell a HUD counter is (0 = not pulsing)."""
        t = now - self.hud_pulse.get(key, -99.0)
        return 0.0 if t >= HUD_PULSE or t < 0 else 1.0 - t / HUD_PULSE

    # ---- drawing ----
    def draw(self, s, ox, oy, now, font, big_font, screen=False):
        """World effects under the HUD, or (screen=True) the fireworks over it."""
        for sh in (self.shells if screen else ()):  # rockets climbing to burst
            t = now - sh[0]
            if 0 <= t < 0.5:
                y = HEIGHT - (HEIGHT - sh[2]) * (1 - (1 - t / 0.5) ** 2)
                pygame.draw.circle(s, C_SPARK, (int(sh[1]), int(y)), 3)
                pygame.draw.line(s, sh[3], (int(sh[1]), int(y) + 4),
                                 (int(sh[1]), int(y) + 22), 2)
        for x, y, born, life, col, rad, scr in self.rings:
            if scr != screen:
                continue
            k = (now - born) / life
            px, py = (x, y) if scr else (x - ox, y + oy)
            w = max(1, int(5 * (1 - k)))
            pygame.draw.circle(s, col, (int(px), int(py)), int(8 + rad * k), w)
        for sp in self.sparks:
            age = now - sp.born
            if age < 0 or sp.screen != screen:
                continue
            k = age / sp.life
            px, py = (sp.x, sp.y) if sp.screen else (sp.x - ox, sp.y + oy)
            px, py = int(px), int(py)
            if sp.kind == "confetti":
                w = max(1, int(sp.size * abs(math.cos(now * 9 + sp.x * 0.1))))
                pygame.draw.rect(s, sp.color, (px, py, w, int(sp.size * 0.6) + 2))
            elif sp.kind == "chunk":
                sz = int(sp.size)
                pygame.draw.rect(s, sp.color, (px - sz // 2, py - sz // 2, sz, sz))
            elif sp.kind == "star":
                r = max(1, int(sp.size * 2.2 * (1 - k)))
                pygame.draw.line(s, sp.color, (px - r, py), (px + r, py), 2)
                pygame.draw.line(s, sp.color, (px, py - r), (px, py + r), 2)
            else:
                r = max(1, int(sp.size * (1 - k * 0.8)))
                pygame.draw.circle(s, sp.color, (px, py), r)
        if screen:
            return
        for x, y, vy, born in self.coins:
            spr = HD.coin(int((now - born) * 22 / (2 * math.pi) * HD.COIN_FRAMES))
            s.blit(spr, (int(x - ox - spr.get_width() / 2),
                         int(y + oy - spr.get_height() / 2)))
        for p in self.popups:
            k = (now - p.born) / p.life
            rise = POPUP_RISE * (1 - (1 - k) ** 2)
            surf = (big_font if p.big else font).render(p.text, True, p.color)
            if k < 0.15:                          # a quick pop in
                sc = 0.5 + 0.5 * k / 0.15 + (0.25 if p.big else 0.12) * math.sin(
                    math.pi * k / 0.15)
                surf = pygame.transform.smoothscale(
                    surf, (max(1, int(surf.get_width() * sc)),
                           max(1, int(surf.get_height() * sc))))
            if k > 0.6:
                surf.set_alpha(int(255 * (1 - (k - 0.6) / 0.4)))
            shadow = (big_font if p.big else font).render(p.text, True, (20, 20, 30))
            if k > 0.6:
                shadow.set_alpha(int(200 * (1 - (k - 0.6) / 0.4)))
            px = int(p.x - ox - surf.get_width() / 2)
            py = int(p.y + oy - rise - surf.get_height() / 2)
            if k >= 0.15:
                s.blit(shadow, (px + 2, py + 2))
            s.blit(surf, (px, py))


class Mushroom:
    """Any mushroom: kind is "mushroom" (grow), "life", "spring", "gold", "fire"
    or "rot"."""
    W = H = 30

    def __init__(self, x, y, kind="mushroom"):
        self.x, self.y = float(x), float(y)
        self.kind = kind
        self.vx, self.vy = ITEM_SPEED.get(kind, MUSHROOM_SPEED), 0.0
        self.alive = True
        self.emerging = 0.45          # s rising out of the block

    def rect(self):
        return pygame.Rect(int(self.x), int(self.y - self.H), self.W, self.H)

    def update(self, level, dt):
        if self.emerging > 0:
            self.emerging -= dt
            self.y -= 34 * dt         # slide up out of the block
            return
        self.vy = min(self.vy + GRAVITY, MAX_FALL)
        self.x += self.vx
        r = self.rect()
        if level.solid_at(r.right if self.vx > 0 else r.left, r.centery):
            self.vx = -self.vx
            self.x += self.vx * 2
        self.y += self.vy
        r = self.rect()
        if level.solid_at(r.centerx, r.bottom):
            self.y = (r.bottom // TILE) * TILE
            self.vy = -GOLD_BOUNCE if self.kind == "gold" else 0.0
        if self.y > level.ph + 120:
            self.alive = False


class Enemy:
    """Goomba, koopa, shell, cheep-cheep, leaper or podoboo.

    One class with a kind rather than six: they differ only in how they move and
    what a stomp does, and keeping the collision handling in one place is what
    stops "stomp works on goombas but not koopas" bugs.
    """
    W, H = 32, 32

    def __init__(self, x, y, kind, now=0.0):
        self.x, self.y = float(x), float(y)
        # Lifts and firebars carry parameters in their kind string.
        self.span, self.width, self.length, self.face = 4, 3, 4, -1
        if ":" in kind:
            parts = kind.split(":")
            kind = parts[0]
            if kind == "firebar":
                self.length = int(parts[1])
            elif kind == "cannon":
                self.face = int(parts[1])
            else:
                self.span, self.width = int(parts[1]), int(parts[2])
        self.kind = kind
        self.angle = 0.0
        self.dx = self.dy = 0.0          # movement this frame, for riders
        self.alive = True
        self.dying = 0.0
        self.shell = False
        self.throw_now = False
        self.target_x = float(x)
        self.hp = BOSSES[kind]["hp"] if kind in BOSSES else 1
        self.max_hp = self.hp
        self.second_at = None                    # a drake's second jet
        self.quake_now = False                   # a warden just slammed down
        self.vy = 0.0
        # A podoboo at rest sits BELOW the lava surface. Resting it at floor level
        # left a permanent hazard parked on the lip of the pit you have to land on.
        self.home_y = float(y) + (TILE if kind == "podoboo" else 0)
        self.timer = now + (x % 17) * 0.11        # stagger, without randomness
        self.breath_at = self.timer + 1.1        # offset, so hop and breath differ
        self.landed_at = -9.0                    # for the boss's landing squash
        self.hurt_until = 0.0                    # and his hit flash
        self.collapsed = False                   # a skeleton, knocked into a heap
        self.rise_at = 0.0                       # and when it gets back up
        if kind == "skeleton":
            self.H = 40                          # a head taller than a goomba
        if kind == "piranha":
            self.W, self.H = PIRANHA_W, PIRANHA_H
            self.ext = 0.0                       # px of plant above the pipe
            self.pl_phase = "down"
            self.pl_t0 = 0.0
            self.timer = now + 0.9 + (x % 7) * 0.19   # staggered, never random
            self.target_y = 0.0
            self.over_pipe = False               # hero standing on its pipe
        if kind == "octopus":
            self.W = self.H = 32
            self.oct_state = "drift"
            self.oct_t0 = 0.0
            self.pulses = 0
            self.dirx = self.diry = 0.0
            self.timer = now + 0.8 + (x % 11) * 0.13
            self.target_y = 0.0
            self.inked = False                   # has burst on death
        if kind == "smasher":
            self.W, self.H = SMASHER_W, SMASHER_H
            self.sm_state = "wait"               # wait -> shake -> fall -> land -> rise
            self.sm_t0 = -99.0
            self.landed_now = False              # the game jolts the screen
            self.target_y = 0.0
            self.floor_y = None                  # where it lands, found on first use
        if kind == "bat":
            self.H = 24
            self.bat_state = "hang"              # hang -> wake -> swoop -> hang
            self.swoop_at = self.swoop_t0 = 0.0
            self.swoop_dir = -1
            self.x0, self.y0 = self.x, self.y
        speed = {"goomba": ENEMY_SPEED, "koopa": KOOPA_SPEED,
                 "buzzy": ENEMY_SPEED, "cheep": CHEEP_SPEED,
                 "spiny": ENEMY_SPEED * 1.2,
                 "skeleton": SKELETON_SPEED}.get(kind, 0.0)
        self.vx = -speed
        self.home_x = float(x)
        self.lift_dir = 1

    @property
    def submerged(self):
        """A podoboo is harmless (and invisible) while down in the lava."""
        return self.kind == "podoboo" and self.y >= self.home_y - 4

    @property
    def stompable(self):
        # A spiny has spikes on its back: fire is the only way past it, which is the
        # mirror image of the buzzy beetle shrugging off fire.
        return self.kind in ("goomba", "koopa", "cheep", "buzzy", "para", "hammer",
                             "bullet", "skeleton", "bat", "octopus")   # not spiny, not
                                                     # bowser (armoured)

    @property
    def fireproof(self):
        """Buzzy beetles shrug off fireballs -- that is the whole point of them."""
        return self.kind in ("buzzy", "podoboo", "firebar", "lift_v", "lift_h",
                             "cannon", "lakitu", "smasher")

    @property
    def armoured(self):
        """Bosses take several fireballs, and cannot be stomped at all."""
        return self.kind in BOSSES

    @property
    def is_platform(self):
        return self.kind in ("lift_v", "lift_h")

    @property
    def harmless(self):
        # A stomped shell just sits there. In the original you kick it, and it
        # comes back and kills you -- at 7px/frame it overtakes a walking player
        # from behind with no warning, which is a miserable way to lose a life.
        # Here a shell is scenery until you stomp it again. A heap of bones is
        # scenery too, until it stands back up.
        if self.kind == "piranha":
            # Hidden, or just the lip of a leaf showing -- or you are on its pipe.
            return self.ext < 8 or self.over_pipe
        return self.is_platform or self.submerged or self.shell or self.collapsed

    def platform_rect(self):
        return pygame.Rect(int(self.x), int(self.y), self.width * TILE, 12)

    def firebar_points(self):
        """Centres of the fire segments, from the pivot outward."""
        cx, cy = self.x + TILE * 0.5, self.y + TILE * 0.5
        return [(cx + math.cos(self.angle) * FIREBAR_SEG * i,
                 cy + math.sin(self.angle) * FIREBAR_SEG * i)
                for i in range(1, self.length + 1)]

    def rect(self):
        if self.kind == "piranha":
            ext = max(1, int(self.ext))
            return pygame.Rect(int(self.x) + 21, int(self.y) - ext, PIRANHA_W, ext)
        return pygame.Rect(int(self.x), int(self.y - self.H), self.W, self.H)

    def update(self, level, dt, now):
        if self.dying > 0:
            self.dying -= dt
            if self.dying <= 0:
                self.alive = False
            return

        if self.kind == "smasher":
            self.update_smasher(level, now)
            return

        if self.is_platform:
            # Lifts shuttle between two points; riders are moved by the game using
            # dx/dy, so the platform stays the single source of truth.
            before_x, before_y = self.x, self.y
            reach = self.span * TILE
            if self.kind == "lift_v":
                self.y += LIFT_SPEED * self.lift_dir
                if abs(self.y - self.home_y) > reach:
                    self.lift_dir = -self.lift_dir
                    self.y = clamp(self.y, self.home_y - reach, self.home_y + reach)
            else:
                self.x += LIFT_SPEED * self.lift_dir
                if abs(self.x - self.home_x) > reach:
                    self.lift_dir = -self.lift_dir
                    self.x = clamp(self.x, self.home_x - reach, self.home_x + reach)
            self.dx, self.dy = self.x - before_x, self.y - before_y
            return

        if self.kind == "firebar":
            self.angle += FIREBAR_RATE * dt
            return

        if self.kind == "cannon":
            if now >= self.timer:
                self.timer = now + BULLET_INTERVAL
                self.throw_now = True      # the game spawns the bullet
            return

        if self.kind == "bullet":
            # Bullet Bills ignore gravity and terrain; they just keep coming.
            self.x += self.vx
            if now - self.home_y > BULLET_LIFE or not (-60 <= self.x <= level.pw + 60):
                self.alive = False
            return

        if self.kind == "spiny":
            # Fall to the ground first. Without this a dropped spiny hovered at the
            # height Lakitu released it, which is exactly where a jumping player's
            # head goes -- an invisible mine at head height.
            if not level.solid_at(self.x + self.W * 0.5, self.y + 2):
                self.vy = min(self.vy + GRAVITY, MAX_FALL)
                self.y += self.vy
                if self.y > level.ph + 120:
                    self.alive = False
                return
            if self.vy > 0:
                self.y = float(int(self.y // TILE) * TILE)   # sit on the tile, not in it
            self.vy = 0.0
            self.x += self.vx
            ahead = self.x + (self.W if self.vx > 0 else 0) + math.copysign(2, self.vx)
            if level.solid_at(ahead, self.y - self.H * 0.5) or \
                    not level.solid_at(ahead, self.y + 4):
                self.vx = -self.vx
                self.x += self.vx * 2
            return

        if self.kind == "piranha":
            speed = PIRANHA_H / PIRANHA_RISE               # px/s
            dx = abs(self.target_x + 15 - (self.x + 36))   # hero to pipe centre
            # Standing on the pipe (feet at its lip) must never cost a life.
            self.over_pipe = dx < 40 and abs(self.target_y - self.y) < 10
            above = dx < PIRANHA_SHY * 0.7 and self.target_y <= self.y + 6
            if self.pl_phase == "down":
                self.ext = 0.0
                if now >= self.timer and dx >= PIRANHA_SHY:
                    self.pl_phase = "rising"
            elif self.pl_phase == "rising":
                self.ext = min(PIRANHA_H, self.ext + speed * dt)
                if above:
                    self.pl_phase = "sinking"
                elif self.ext >= PIRANHA_H:
                    self.pl_phase, self.pl_t0 = "up", now
            elif self.pl_phase == "up":
                if now - self.pl_t0 >= PIRANHA_UP or above:
                    self.pl_phase = "sinking"
            else:                                           # sinking
                self.ext = max(0.0, self.ext - speed * dt)
                if self.ext <= 0.0:
                    self.pl_phase, self.timer = "down", now + PIRANHA_HIDE
            return

        if self.kind == "octopus":
            floor_y = LV.FLOOR * TILE - 4
            if self.oct_state == "drift":
                self.y += OCT_SINK + math.sin(now * 3 + self.home_x) * 0.35
                awake = abs(self.target_x - self.x) < OCT_WAKE
                if awake and now >= self.timer:
                    self.oct_state, self.oct_t0 = "pulse", now
                    self.pulses += 1
                    # Aim at where the hero is NOW; it cannot steer mid-jet.
                    dx = (self.target_x + 15) - (self.x + 16)
                    dy = (self.target_y - 20) - (self.y - 16)
                    d = math.hypot(dx, dy) or 1.0
                    if self.pulses % OCT_INK_EVERY == 0 and d < OCT_INK_RANGE:
                        self.throw_now = True               # squirt, then flee
                        self.dirx, self.diry = -dx / d, -dy / d - 0.3
                    else:
                        self.dirx, self.diry = dx / d, dy / d
            else:
                t = (now - self.oct_t0) / OCT_PULSE
                if t >= 1.0:
                    self.oct_state, self.timer = "drift", now + OCT_REST
                else:
                    v = OCT_SPEED * math.sin(math.pi * t)
                    self.x += self.dirx * v
                    self.y += self.diry * v
            self.x = clamp(self.x, 8, level.pw - 40)
            self.y = clamp(self.y, 2 * TILE + self.H, floor_y)
            return

        if self.kind == "bat":
            if self.bat_state == "hang":
                if now >= self.timer and abs(self.target_x - self.x) < BAT_WAKE:
                    self.bat_state = "wake"
                    self.swoop_at = now + BAT_TELL
                    self.swoop_dir = 1 if self.target_x > self.x else -1
                return
            if self.bat_state == "wake":
                if now >= self.swoop_at:
                    self.bat_state = "swoop"
                    self.swoop_t0 = now
                    self.x0, self.y0 = self.x, self.y
                return
            t = (now - self.swoop_t0) / BAT_SWOOP_TIME
            if t >= 1.0:
                self.bat_state = "hang"
                self.y = self.y0
                self.timer = now + BAT_REST
                return
            # Down through head height at the middle of the arc, then back up.
            low = LV.FLOOR * TILE - 8
            self.x = clamp(self.x0 + self.swoop_dir * BAT_SWOOP_DIST * t,
                           8, level.pw - 40)
            self.y = self.y0 + (low - self.y0) * (1 - (2 * t - 1) ** 2)
            return

        if self.kind == "skeleton" and self.collapsed:
            if now < self.rise_at:
                return
            if abs(self.target_x - self.x) < SKELETON_CLEAR:
                self.rise_at = now + 0.2          # wait for room, still rattling
                return
            self.collapsed = False
            # Up, and after whoever knocked it down.
            self.vx = math.copysign(SKELETON_SPEED, self.target_x - self.x)
            return

        if self.kind in BOSSES:
            spec = BOSSES[self.kind]
            # Airborne BEFORE this frame's gravity: standing still also gains a
            # little vy each frame and is snapped back down, and counting that as
            # a landing fired a slam -- and its shockwaves -- every single frame.
            airborne = self.y < self.home_y - 0.5 or self.vy < 0
            self.vy = min(self.vy + GRAVITY, MAX_FALL)
            self.y += self.vy
            if self.y >= self.home_y:
                if airborne:
                    self.landed_at = now
                    if spec["attack"] == "quake":
                        self.quake_now = True     # the game sends out the waves
                self.y, self.vy = self.home_y, 0.0
                if now >= self.timer:
                    self.timer = now + spec["hop_every"]
                    self.vy = spec["hop"]
            if spec["breath_every"] and now >= self.breath_at:
                self.breath_at = now + spec["breath_every"]
                self.throw_now = True
                if spec["attack"] == "double":
                    self.second_at = now + DOUBLE_GAP
            if self.second_at is not None and now >= self.second_at:
                self.second_at = None
                self.throw_now = True
            return

        if self.kind == "lakitu":
            # Hovers over the player and lobs spinies down at them.
            target = self.target_x
            self.x += clamp((target - self.x) * 0.02, -2.6, 2.6)
            self.y = self.home_y + math.sin(now * 1.4) * 12
            if now >= self.timer:
                self.timer = now + LAKITU_INTERVAL
                self.throw_now = True
            return

        if self.kind == "para":
            # Flies a slow up-and-down path; a stomp knocks the wings off.
            self.x += self.vx if self.vx else -ENEMY_SPEED
            self.y = self.home_y + math.sin(
                (now - self.timer) * (2 * math.pi / PARA_PERIOD)) * PARA_AMPLITUDE
            if (abs(self.x - self.home_x) > PARA_RANGE
                    or self.x < 8 or self.x > level.pw - 40):
                self.vx = -(self.vx or -ENEMY_SPEED)
                self.x = clamp(self.x, self.home_x - PARA_RANGE,
                               self.home_x + PARA_RANGE)
            return

        if self.kind == "hammer":
            # Hops on the spot and lobs hammers. Standing still and throwing is
            # what makes it a wall you have to time rather than just run past.
            if now >= self.timer:
                self.timer = now + HAMMER_INTERVAL
                self.throw_now = True
            self.y = self.home_y - abs(math.sin(now * 2.2)) * 16
            return

        if self.kind == "podoboo":
            # Rises out of the lava and falls back, forever.
            if now >= self.timer:
                self.vy = PODOBOO_SPEED
                self.timer = now + PODOBOO_INTERVAL
            self.vy = min(self.vy + GRAVITY, MAX_FALL)
            self.y += self.vy
            if self.y > self.home_y:
                self.y, self.vy = self.home_y, 0.0
            return

        if self.kind == "leaper":
            # Sits under the bridge and jumps up through it.
            if self.vy == 0.0 and now >= self.timer:
                self.vy = LEAP_SPEED
                self.timer = now + LEAP_INTERVAL
            if self.vy != 0.0:
                self.vy = min(self.vy + GRAVITY, MAX_FALL)
                self.y += self.vy
                if self.y > self.home_y:
                    self.y, self.vy = self.home_y, 0.0
            return

        if self.kind == "cheep":
            self.x += self.vx
            self.y += math.sin((now + self.x * 0.02) * 1.6) * 0.9
            if (abs(self.x - self.home_x) > PARA_RANGE
                    or self.x < 8 or self.x > level.pw - 40):
                self.vx = -self.vx
                self.x = clamp(self.x, self.home_x - PARA_RANGE,
                               self.home_x + PARA_RANGE)
            return

        # Walkers: goomba, koopa, and a kicked shell.
        speed = SHELL_SPEED if self.shell else abs(self.vx)
        step = math.copysign(speed, self.vx) if self.vx else 0.0
        self.x += step
        if level.water_level:
            return
        ahead = self.x + (self.W if step > 0 else 0) + math.copysign(2, step or 1)
        blocked = level.solid_at(ahead, self.y - self.H * 0.5)
        if blocked and self.shell and abs(self.vx) > 0.1:
            self.dying = 0.2          # a kicked shell spends itself on the wall
            return                    # rather than rebounding into the player
        if blocked or not level.solid_at(ahead, self.y + 4):
            self.vx = -self.vx
            self.x += self.vx * 2

    def update_smasher(self, level, now):
        """Hang until the hero comes within reach below, shudder (the tell),
        drop like a stone, sit, then climb back slowly."""
        if self.floor_y is None:
            cols = (int((self.x + 4) // TILE), int((self.x + self.W - 4) // TILE))
            r = int(self.home_y // TILE)
            while r < len(level.rows) and not any(level.tile_at(c, r) in level.solids
                                                  for c in cols):
                r += 1
            self.floor_y = float(r * TILE)
        st = self.sm_state
        if st == "wait":
            hx = self.target_x + Hero.W * 0.5            # the hero's middle
            near = (self.x - SMASHER_REACH < hx < self.x + self.W + SMASHER_REACH
                    and self.target_y > self.y)           # and below it
            if near and now - self.sm_t0 >= SMASHER_COOLDOWN:
                self.sm_state, self.sm_t0 = "shake", now
        elif st == "shake":
            if now - self.sm_t0 >= SMASHER_SHAKE:
                self.sm_state, self.vy = "fall", 0.0
        elif st == "fall":
            self.vy = min(self.vy + SMASHER_GRAVITY, SMASHER_MAX_FALL)
            self.y += self.vy
            if self.y >= self.floor_y:
                self.y, self.vy = self.floor_y, 0.0
                self.sm_state, self.sm_t0 = "land", now
                self.landed_now = True
        elif st == "land":
            if now - self.sm_t0 >= SMASHER_REST:
                self.sm_state = "rise"
        else:
            self.y = max(self.home_y, self.y - SMASHER_RISE)
            if self.y <= self.home_y:
                self.sm_state, self.sm_t0 = "wait", now

    def stomped(self, now=0.0):
        """Returns True if the stomp killed it outright."""
        if self.kind == "skeleton":
            # Bones do not stay down. Only fire finishes one.
            self.collapsed = True
            self.rise_at = now + SKELETON_REST
            return False
        if self.kind == "para":
            self.kind = "koopa"           # wings off, now an ordinary koopa
            self.vx = -KOOPA_SPEED
            self.home_y = self.y
            return False
        if self.kind in ("koopa", "buzzy") and not self.shell:
            self.shell = True                 # first stomp: into the shell
            self.vx = 0.0
            return False
        self.dying = 0.25
        return True

    def kick(self, direction):
        """Kept for completeness; the game no longer kicks shells at the player."""
        self.vx = math.copysign(SHELL_SPEED, direction)


class Hero:
    W = 30
    H_SMALL, H_BIG = 38, 72
    DUCK_SMALL, DUCK_BIG = 26, 40

    def __init__(self, x, y):
        self.spawn = (float(x), float(y))
        self.big = False
        self.reset()

    def reset(self, keep_power=False):
        self.x, self.y = self.spawn
        self.vx = self.vy = 0.0
        self.facing = 1
        self.grounded = True
        self.jumps_used = 0
        self.ducking = False
        self.last_ground_t = -99.0
        self.buffered_jump = None
        self.walk_phase = 0.0
        self.was_falling = False     # descending BEFORE this frame's landing
        self.was_airborne = False    # and airborne before it, too
        self.grow_until = 0.0
        self.invuln_until = 0.0
        self.pipe_until = 0.0
        if not keep_power:
            self.big = False
            self.spring_until = 0.0       # a pipe trip keeps these, a death not
            self.gold_until = 0.0
            self.fire_until = 0.0

    @property
    def height(self):
        if self.ducking:
            return self.DUCK_BIG if self.big else self.DUCK_SMALL
        return self.H_BIG if self.big else self.H_SMALL

    def rect(self):
        return pygame.Rect(int(self.x), int(self.y - self.height), self.W,
                           self.height)

    def head_rect(self):
        r = self.rect()
        return pygame.Rect(r.x + 4, r.y - 2, r.w - 8, 6)

    def request_jump(self, strength, now, water=False):
        """Apply a jump flick. In water every stroke works, mid-stroke or not."""
        if now < self.grow_until or now < self.pipe_until:
            return "BUSY"
        if water:
            self.vy = -WATER_STROKE
            self.grounded = False
            return "STROKE"
        coyote = self.jumps_used == 0 and (now - self.last_ground_t) <= COYOTE_TIME
        boost = SPRING_BOOST if now < self.spring_until else 1.0
        if self.grounded or coyote:
            self.vy = -(JUMP_MIN + (JUMP_MAX - JUMP_MIN) * strength) * boost
            self.grounded = False
            self.jumps_used = 1
            return "JUMP"
        if self.jumps_used < 2:
            self.vy = -(JUMP_MIN + (JUMP_MAX - JUMP_MIN) * strength) * \
                DOUBLE_JUMP_FACTOR * boost
            self.jumps_used = 2
            return "DOUBLE"
        self.buffered_jump = (now, strength)
        return "BUFFERED"

    def grow(self, now):
        if self.big:
            return False
        self.big = True
        self.y += 0                       # feet stay put; the rect grows upward
        self.grow_until = now + GROW_PAUSE
        return True

    def shrink(self, now):
        self.big = False
        self.grow_until = now + GROW_PAUSE
        self.invuln_until = now + HURT_INVULN


# ==========================================
# LEVEL
# ==========================================
class Level:
    """A built level from levels.py, plus the mutable state of its blocks."""

    def __init__(self, data):
        self.data = data
        self.name = data["name"]
        self.theme = data["theme"]
        self.rows = [list(r) for r in data["rows"]]
        self.cols = len(self.rows[0])
        self.pw, self.ph = self.cols * TILE, len(self.rows) * TILE
        self.solids = set(LV.SOLID)
        self.pipe_links = dict(data["pipe_links"])
        self.end_kind, self.end_col = data["end"]
        self.water_level = data["theme"] == LV.THEME_WATER
        self.ceiling = data["ceiling"]
        self.gates = list(data.get("gates", []))
        self.checkpoints = list(data.get("checkpoints", []))
        self.bumps = {}                    # (col,row) -> seconds left of bump
        self.start = (data["start_col"] * TILE, LV.FLOOR * TILE)

    def tile_at(self, col, row):
        if 0 <= row < len(self.rows) and 0 <= col < self.cols:
            return self.rows[row][col]
        return LV.EMPTY

    def solid_at(self, px, py):
        if px < 0 or px > self.pw:
            return True                    # the level edges are walls
        return self.tile_at(int(px // TILE), int(py // TILE)) in self.solids

    def deadly_at(self, px, py):
        return self.tile_at(int(px // TILE), int(py // TILE)) in LV.DEADLY

    def water_at(self, px, py):
        return self.tile_at(int(px // TILE), int(py // TILE)) == LV.WATER

    def take_coin(self, col, row):
        if self.tile_at(col, row) == LV.COIN:
            self.rows[row][col] = LV.EMPTY
            return True
        return False

    def hit_block(self, col, row, big):
        """Bump a block from below. Returns what came out."""
        ch = self.tile_at(col, row)
        if ch not in LV.QBLOCKS and ch != LV.BRICK:
            return None
        self.bumps[(col, row)] = BUMP_TIME
        if ch in LV.QBLOCKS:
            self.rows[row][col] = LV.USED
            return LV.QBLOCKS[ch]
        if big:                            # only big Mario breaks bricks
            self.rows[row][col] = LV.EMPTY
            return "break"
        return "bump"

    def pipe_dest(self, col):
        """Where the pipe mouth at this column leads, if anywhere."""
        for c in (col, col - 1):
            if c in self.pipe_links:
                return self.pipe_links[c]
        return None

    def enterable_at(self, px, py):
        """The column of a pipe mouth under these coordinates, or None."""
        col, row = int(px // TILE), int(py // TILE)
        if self.tile_at(col, row) in (LV.PIPE_IN, LV.EXIT):
            return col
        return None

    def vine_at(self, rect):
        """The column of a beanstalk this rect is touching, or None."""
        for col in range(rect.left // TILE, rect.right // TILE + 1):
            for row in range(rect.top // TILE, rect.bottom // TILE + 1):
                if self.tile_at(col, row) == LV.VINE:
                    return col
        return None


# ==========================================
# GAME
# ==========================================
class Game:
    def __init__(self, world=1, level=1, use_camera=True, camera_id=0,
                 log_path=None, fullscreen=False, audio=True):
        pygame.init()
        pygame.display.set_caption("Gesture Platformer")
        # SCALED: the game always draws at 1280x720 and the GPU stretches that to
        # the screen, so full screen costs no extra drawing and every layout stays
        # put. The aspect ratio is kept, so a 16:10 Mac screen gets thin bars.
        # One window per process: a SCALED window cannot always be created twice
        # (the headless tests build a fresh Game per level), so reuse it.
        self.fullscreen = fullscreen
        self.screen = pygame.display.get_surface() or pygame.display.set_mode(
            (WIDTH, HEIGHT), pygame.SCALED | (pygame.FULLSCREEN if fullscreen else 0))
        pygame.mouse.set_visible(not fullscreen)
        self._preview_seq, self._preview = None, None
        self.clock = pygame.time.Clock()
        self.font = self._mono(20, bold=True)
        self.small = self._mono(15)
        self.big_font = self._mono(44, bold=True)

        self.spr = {
            "hero_s": build_sprite(HERO_SMALL, 5),
            "hero_s_l": build_sprite(HERO_SMALL, 5, flip=True),
            "hero_b": build_sprite(HERO_BIG, 6),
            "hero_b_l": build_sprite(HERO_BIG, 6, flip=True),
            "goomba": build_sprite(GOOMBA_PIXELS, 4),
            "koopa": build_sprite(KOOPA_PIXELS, 4),
            "shell": build_sprite(SHELL_PIXELS, 4),
            "cheep": build_sprite(CHEEP_PIXELS, 4),
            "leaper": build_sprite(CHEEP_PIXELS, 4),
            "mushroom": build_sprite(MUSHROOM_PIXELS, 4),
            "para": build_sprite(PARA_PIXELS, 4),
            "buzzy": build_sprite(BUZZY_PIXELS, 4),
            "hammer": build_sprite(HAMMER_BRO_PIXELS, 4),
            "spiny": build_sprite(SPINY_PIXELS, 4),
            "lakitu": build_sprite(LAKITU_PIXELS, 4),
            "life": build_sprite(LIFE_MUSH_PIXELS, 4),
            "spring": build_sprite(SPRING_MUSH_PIXELS, 4),
            "gold": build_sprite(GOLD_MUSH_PIXELS, 4),
            "rot": build_sprite(ROT_MUSH_PIXELS, 4),
            "fire": build_sprite(FIRE_MUSH_PIXELS, 4),
            "skel_a": build_sprite(SKELETON_A, 4),
            "skel_b": build_sprite(SKELETON_B, 4),
            "skel_a_r": build_sprite(SKELETON_A, 4, flip=True),
            "skel_b_r": build_sprite(SKELETON_B, 4, flip=True),
            "bones": build_sprite(BONES_PIXELS, 4),
            "oct_open": build_sprite(OCTOPUS_OPEN, 4),
            "oct_shut": build_sprite(OCTOPUS_SHUT, 4),
            "bat_hang": build_sprite(BAT_HANG, 4),
            "bat_up": build_sprite(BAT_UP, 4),
            "bat_down": build_sprite(BAT_DOWN, 4),
        }
        HD.prewarm()                     # the lit character art, built once
        HC.prewarm()                     # and every enemy's
        self.sky_cache = {}
        self.shake_until = 0.0           # a smasher's landing jolts the view
        self.mk_cache = {}               # boss frames, by (mouth, glow) step
        self.music = MU.Music(enabled=audio)
        self.boss_music = False          # inside a boss arena
        self.inks = []

        self.log_path = log_path
        self._csv_file = self._csv = None
        if log_path:
            self._csv_file = open(log_path, "w", newline="")
            self._csv = csv.DictWriter(self._csv_file, fieldnames=LOG_FIELDS,
                                       restval="", extrasaction="ignore")
            self._csv.writeheader()
            self._csv.writerow({"kind": "meta", "t": 0, "note": tuning_meta()})
            print(f"[Log] writing {log_path}")
        self.tracker = (TwoHandTracker(camera_id=camera_id,
                                       logging_on=bool(log_path))
                        if use_camera else None)

        self.lives = START_LIVES
        self.score = 0
        self.coins_taken = 0
        self.run_start = time.perf_counter()
        self.fx = Effects()
        self.won_at = 0.0
        self.world, self.level_no = world, level
        self.load_level(world, level)
        if self.music.ok:
            # Render the first level's tune now and the rest while it plays.
            first = MU.TRACK_FOR_THEME.get(self.level.theme, "meadow")
            MU.Music.prewarm([first, "dead", "clear", "boss", "bonus"]
                             + list(MU.ALL_LOOPS) + ["gameover", "win"])
        self.state = "play"
        self.state_until = 0.0
        self.toast = ""
        self.toast_until = 0.0
        self.log = collections.deque(maxlen=6)

    @staticmethod
    def _mono(size, bold=False):
        for name in ("menlo", "dejavusansmono", "consolas", "couriernew"):
            try:
                f = pygame.font.SysFont(name, size, bold=bold)
                if f:
                    return f
            except Exception:
                continue
        return pygame.font.Font(None, size + 4)

    # ---------- level plumbing ----------
    def load_level(self, world, level, keep_power=False):
        self.world, self.level_no = world, level
        self.fx.clear()
        self.main = Level(LV.load(world, level))
        self.bonus = None
        self.in_bonus = False
        self.level = self.main
        self.hero = Hero(*self.main.start)
        self.hero.big = keep_power and getattr(self, "hero", None) is not None \
            and self.hero.big
        self.spawn_entities()
        self.warm_art()                  # before the clock starts, not on frame one
        self.cam_x = 0.0
        self.level_start = time.perf_counter()
        self.return_col = None
        self.title_at = None             # set on the first frame of play
        self.checkpoint = None           # column of the last banner passed
        # Gems are counted across the level AND its bonus room, which is rebuilt
        # every time you go in -- so the ones taken are remembered by position.
        self.gems_found = set()
        bonus = LV.load_bonus(self.main.name)
        self.gems_total = sum("".join(d["rows"]).count(LV.GEM)
                              for d in (self.main.data, bonus) if d)

    def spawn_entities(self, now=0.0):
        self.enemies = [Enemy(c * TILE + 4, (r + 1) * TILE, kind, now)
                        for c, r, kind in self.level.data["enemies"]]
        self.fireballs = []
        self.volleys = 0
        self.items = []
        self.hammers = []
        self.inks = []

    # ---------- music ----------
    def music_track(self):
        """What should be playing right now."""
        st = self.state
        if st == "dead":
            return "dead"
        if st == "gameover":
            return "gameover"
        if st == "won":
            return "clear"
        if st == "complete":
            return "win"
        if st == "piping":
            return self.music.current or MU.TRACK_FOR_THEME.get(self.level.theme)
        if self.in_bonus:
            return "bonus"
        h = self.hero
        # In a boss arena the music changes; it changes back a little further out,
        # so walking along the edge does not flip it back and forth.
        reach = (15 if self.boss_music else 11) * TILE
        for e in self.enemies:
            if e.kind in BOSSES and e.alive and e.dying <= 0 and abs(e.x - h.x) < reach:
                self.boss_music = True
                return "boss"
        self.boss_music = False
        return MU.TRACK_FOR_THEME.get(self.level.theme, "meadow")

    def toggle_music(self, now):
        muted = self.music.toggle_mute()
        self._toast("music off" if muted else "music on", now, 1.0)

    def respawn_point(self):
        """The last checkpoint banner passed, or the start."""
        if self.checkpoint is not None:
            return (self.checkpoint * TILE, LV.FLOOR * TILE)
        return self.main.start

    def enter_pipe(self, col, now):
        """Duck on a pipe mouth to travel."""
        dest = self.level.pipe_dest(col)
        if dest is None:
            return False
        self.hero.pipe_until = now + PIPE_TRAVEL
        self.state_until = now + PIPE_TRAVEL
        self.state = "piping"
        self._pipe_target = dest
        self._toast("down the pipe...", now, PIPE_TRAVEL)
        return True

    def smasher_landed(self, e, now):
        """Thud: the screen jolts, dust flies off both sides, and whatever it
        came down on is flattened."""
        self.shake_until = now + SMASHER_JOLT
        er = e.rect()
        for x0 in (er.left + 4, er.right - 4):
            self.fx.burst(x0, er.bottom - 4, now, (C_DUST, (170, 156, 132), (226, 216, 196)),
                          n=10, speed=170, life=0.55, size=5, grav=FX_GRAVITY * 0.5, up=150)
        for o in self.enemies:
            if (o is not e and o.alive and o.dying <= 0 and not o.armoured
                    and o.kind not in ("firebar", "cannon", "lift_v", "lift_h", "smasher",
                                       "piranha", "podoboo", "bullet")
                    and o.rect().colliderect(er)):
                o.dying = 0.25

    def stones(self):
        """Smashers: solid rock to the hero -- its top, its sides, underneath."""
        return [e for e in self.enemies if e.kind == "smasher" and e.alive]

    def stone_moved(self, e, prev_y, now):
        """A smasher moved. Whoever stands on it rides along, and whoever it
        comes down on is squashed: the one way it hurts. Caught under its very
        edge, you are nudged out instead. It never pushes a rider into a roof;
        it waits there until he steps off."""
        h = self.hero
        if self.state != "play":
            return
        overlap = min(h.x + h.W, e.x + e.W) - max(h.x, e.x)
        if overlap <= 0:
            return
        dy = e.y - prev_y
        if overlap > 4 and abs(h.y - (prev_y - e.H)) <= 2 and h.vy >= 0:   # on top
            head = h.y + dy - h.height
            if dy < 0 and (self.level.solid_at(h.x + 4, head)
                           or self.level.solid_at(h.x + h.W - 4, head)):
                e.y = prev_y
                return
            h.y = e.y - e.H
            return
        head = h.y - h.height
        if dy > 0 and prev_y - 1 <= head < e.y:            # it came down on his head
            if overlap >= SMASHER_GRAZE:
                self.kill(now, "squashed", force=True)
            else:
                h.x = e.x - h.W if h.x + h.W * 0.5 < e.x + e.W * 0.5 else e.x + e.W

    def warm_art(self):
        """Build the current level's lit tiles now, during the load, not mid-run."""
        th = THEMES[self.level.theme]
        ts = HD.tileset(self.level.theme, th)
        ts.painted = HD.background(self.level.theme, HEIGHT - HUD_H) is not None
        HD.warm_level(ts, self.level, HUD_H, HEIGHT)

    def finish_pipe(self, now):
        target = self._pipe_target
        if target in ("bonus", "sky"):
            data = LV.load_bonus(self.main.name)
            if data is None:
                self.state = "play"
                return
            self.bonus = Level(data)
            for name, c, r in self.gems_found:
                if name == self.bonus.name:
                    self.bonus.rows[r][c] = LV.EMPTY
            self.level = self.bonus
            self.in_bonus = True
            self.hero.spawn = self.bonus.start
        else:
            # Leaving a bonus room: rejoin the main level further along.
            self.level = self.main
            self.in_bonus = False
            self.hero.spawn = (target * TILE, LV.FLOOR * TILE)
        keep = self.hero.big
        self.hero.reset(keep_power=True)
        self.hero.big = keep
        self.spawn_entities(now)
        self.warm_art()
        self.cam_x = clamp(self.hero.x - WIDTH * 0.42, 0,
                           max(0, self.level.pw - WIDTH))
        self.state = "play"

    def next_level(self, now):
        w, l = self.world, self.level_no + 1
        if l > len(LV.WORLDS[w - 1]):
            w, l = w + 1, 1
        if w > len(LV.WORLDS):
            self.state = "complete"
            self.state_until = now + 8.0
            return
        self.load_level(w, l, keep_power=True)
        self.state = "play"

    # ---------- main loop ----------
    def run(self):
        print(__doc__)
        running = True
        while running:
            dt = self.clock.tick(FPS) / 1000.0
            now = time.perf_counter()

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_f or (
                            event.key == pygame.K_ESCAPE and self.fullscreen):
                        self.toggle_fullscreen()
                    elif event.key in (pygame.K_ESCAPE, pygame.K_q):
                        running = False
                    elif event.key == pygame.K_m:
                        self.toggle_music(now)
                    elif event.key == pygame.K_h and self.tracker:
                        sw = self.tracker.toggle_hand_polarity()
                        self._toast("hand detection swapped" if sw
                                    else "hand detection normal", now)
                    elif event.key == pygame.K_r:
                        self.restart(now)
                    elif event.key == pygame.K_n:
                        self.next_level(now)
                    elif event.key == pygame.K_SPACE and self.state == "play":
                        self._do_jump(self.hero.request_jump(
                            1.0, now, self.in_water()))
                    elif event.key == pygame.K_x and self.state == "play":
                        self.throw(now)

            analog, run_flag, duck = 0.0, False, False
            snap = None
            if self.tracker:
                snap, events = self.tracker.read()
                analog, run_flag, duck = snap["analog"], snap["run"], snap["duck"]
                if self._csv:
                    self._csv.writerows(self.tracker.drain_log())
                if self.state == "play":
                    for ev in events:
                        if ev["kind"] == "flick":
                            label = self._do_jump(self.hero.request_jump(
                                ev["strength"], now, self.in_water()))
                            self._csv_event(ev, now, label)
                        else:
                            self.throw(now)
                            self._csv_event(ev, now, "FIREBALL")

            keys = pygame.key.get_pressed()
            kdir = (1.0 if keys[pygame.K_RIGHT] else 0.0) - \
                   (1.0 if keys[pygame.K_LEFT] else 0.0)
            if kdir:
                analog = kdir
                run_flag = bool(keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT])
            if keys[pygame.K_DOWN]:
                duck = True

            self.update(analog, run_flag, duck, dt, now)
            if self.tracker:
                # Between lives, levels and pipes a tracking hitch costs nothing,
                # so that is when the tracker swaps out its leaking GPU detector.
                self.tracker.game_quiet = self.state != "play"
            self.draw(snap, now)

        if self.tracker:
            if self._csv:
                self._csv.writerows(self.tracker.drain_log())
            self.tracker.close()
        if self._csv:
            self._csv_file.close()
            print(f"[Log] wrote {self.log_path}")
        pygame.quit()

    def toggle_fullscreen(self):
        pygame.display.toggle_fullscreen()
        self.fullscreen = not self.fullscreen
        pygame.mouse.set_visible(not self.fullscreen)

    def in_water(self):
        h = self.hero
        return self.level.water_level and self.level.water_at(
            h.x + h.W * 0.5, h.y - h.height * 0.5)

    def _toast(self, text, now, secs=1.6):
        self.toast, self.toast_until = text, now + secs

    def _do_jump(self, label):
        self.log.append(label)
        return label

    def _csv_event(self, ev, now, outcome):
        if not self._csv:
            return
        self._csv.writerow({
            "kind": ev["kind"],
            "t": round(ev["t_capture"] - self.tracker.t0, 4),
            "lat_ms": round((now - ev["t_capture"]) * 1000, 2),
            "vel": round(ev.get("vel", 0.0), 3),
            "strength": round(ev["strength"], 3) if "strength" in ev else "",
            "outcome": outcome,
        })

    def throw(self, now):
        if self.state != "play":
            return
        h = self.hero
        blaze = now < h.fire_until
        spread = FIRE_SPREAD if blaze else (2.0,)
        if len([f for f in self.fireballs if f.alive]) + len(spread) > \
                MAX_FIREBALLS * len(spread):
            return
        self.volleys += 1
        x = h.x + (h.W + 4 if h.facing > 0 else -4)
        for vy in spread:
            self.fireballs.append(Fireball(x, h.y - h.height * 0.55,
                                           FIREBALL_SPEED * h.facing, now, vy=vy,
                                           blaze=blaze, volley=self.volleys))

    def restart(self, now):
        self.lives = START_LIVES
        self.score = 0
        self.load_level(self.world, self.level_no)
        self.state, self.state_until = "play", 0.0

    # ---------- simulation ----------
    def update(self, analog, run_flag, duck, dt, now):
        self.music.play(self.music_track())
        self.fx.update(dt, now)
        if self.state == "piping":
            if now >= self.state_until:
                self.finish_pipe(now)
            return
        if self.state == "dead":
            if now >= self.state_until:
                if self.lives <= 0:
                    self.state = "gameover"
                else:
                    self.level = self.main
                    self.in_bonus = False
                    self.hero.spawn = self.respawn_point()
                    self.hero.reset()
                    self.spawn_entities(now)
                    self.cam_x = clamp(self.hero.x - WIDTH * 0.42, 0,
                                       max(0, self.level.pw - WIDTH))
                    self.state = "play"
            return
        if self.state in ("won", "gameover", "complete"):
            if self.state == "won" and now >= self.state_until:
                self.next_level(now)
            return

        if self.title_at is None:
            self.title_at = now
        h = self.hero
        water = self.in_water()
        if now < h.grow_until or now < h.pipe_until:
            self.step_world(dt, now)          # the world keeps moving; Mario waits
            return

        h.ducking = duck and h.grounded and not water

        # Ducking on a pipe mouth enters it.
        if duck and h.grounded:
            col = self.level.enterable_at(h.x + h.W * 0.5, h.y + 4)
            if col is not None and self.enter_pipe(col, now):
                return

        target = analog * (RUN_SPEED if run_flag else WALK_SPEED)
        if h.ducking:
            target *= DUCK_FACTOR
        if not h.grounded:
            target *= AIR_CONTROL
        if water:
            target *= WATER_DRAG
        h.vx = target
        if abs(h.vx) > 0.1:
            h.facing = 1 if h.vx > 0 else -1
            h.walk_phase += abs(h.vx) * dt * 6
        self.move_x(h)

        # Standing on a lift overrides gravity for this frame.
        rode = self.carry_on_lifts(dt)

        grav = WATER_GRAVITY if water else GRAVITY
        cap = WATER_MAX_FALL if water else MAX_FALL
        h.vy = min(h.vy + grav, cap)
        # Remember that we were descending BEFORE move_y lands us and zeroes vy.
        # Collisions run after movement, so asking "are you falling?" there always
        # answered no -- which meant landing squarely on an enemy could never count
        # as a stomp and always killed you instead.
        h.was_falling = h.vy > 0
        if rode:
            h.vy = min(h.vy, 0.0)
        was_grounded = h.grounded
        # Standing on the floor still leaves vy positive (gravity is applied then
        # cancelled by the landing), so "descending" alone cannot separate a stomp
        # from a side bump. Coming out of the AIR while descending can.
        h.was_airborne = not was_grounded
        self.move_y(h, now)
        if h.grounded and not was_grounded and h.buffered_jump:
            bt, bs = h.buffered_jump
            if now - bt <= JUMP_BUFFER:
                h.request_jump(bs, now, water)
            h.buffered_jump = None
        if h.grounded:
            h.last_ground_t = now

        # Leaving a bonus area: walk off the far end, or fall out of it.
        if self.in_bonus and (h.x > self.level.pw - TILE * 1.5
                              or h.y > self.level.ph + 60):
            dest = None
            for col, target in self.level.pipe_links.items():
                dest = target
            self._pipe_target = dest if dest is not None else self.main.start[0] // TILE
            self.finish_pipe(now)
            self._toast("back to the level", now)
            return

        # Pits, lava.
        if h.y > self.level.ph + 80:
            self.kill(now, "fell")
            return
        r = h.rect()
        if self.level.deadly_at(r.centerx, r.bottom - 2):
            self.kill(now, "lava", force=True)
            return

        # A beanstalk carries you up to a sky area, the way a pipe takes you down.
        vine = self.level.vine_at(h.rect())
        if vine is not None:
            dest = self.level.pipe_dest(vine)
            if dest is not None:
                self._toast("up the beanstalk!", now, PIPE_TRAVEL)
                self.hero.pipe_until = now + PIPE_TRAVEL
                self.state_until = now + PIPE_TRAVEL
                self.state = "piping"
                self._pipe_target = dest
                return

        # Checkpoint banners: pass one, and that is where a death brings you back.
        if not self.in_bonus:
            for col in self.level.checkpoints:
                if (self.checkpoint is None or col > self.checkpoint) and \
                        h.x + h.W * 0.5 >= (col + 0.5) * TILE:
                    self.checkpoint = col
                    self.score += 200
                    self._toast("CHECKPOINT!", now, 1.2)
                    cx, cy = (col + 0.5) * TILE, h.y - h.height
                    self.fx.burst(cx, cy, now, FIREWORK_COLORS, n=22, speed=320,
                                  life=0.8, size=5, kind="confetti")
                    self.fx.pop(cx, cy - 20, "+200", now)
                    self.fx.pulse(now, "SCORE")

        self.step_world(dt, now)
        if self.state != "play":
            return
        if self.hazard_hits(now):
            return
        self.collide_entities(now)
        if self.state != "play":
            return
        self.collect_coins(now)
        self.check_end(now)

        target_cam = h.x - WIDTH * 0.42
        self.cam_x += (target_cam - self.cam_x) * min(1.0, dt * 7.0)
        self.cam_x = clamp(self.cam_x, 0, max(0, self.level.pw - WIDTH))

    def carry_on_lifts(self, dt):
        """Move the hero with whatever platform it is standing on."""
        h = self.hero
        hr = h.rect()
        for e in self.enemies:
            if not e.is_platform:
                continue
            top = e.platform_rect()
            landing = pygame.Rect(hr.x, hr.bottom - 4, hr.w, 10)
            if landing.colliderect(top) and h.vy >= 0:
                h.y = float(top.top)
                h.vy = 0.0
                h.grounded = True
                h.jumps_used = 0
                h.x += e.dx
                h.y += e.dy
                return True
        return False

    def hazard_hits(self, now):
        """Firebars and hammers: contact hurts, and no mushroom saves you from
        touching a firebar the way it does from a goomba -- it just shrinks you."""
        hr = self.hero.rect()
        for e in self.enemies:
            if e.kind != "firebar":
                continue
            for px, py in e.firebar_points():
                if hr.collidepoint(px, py):
                    self.hurt(now)
                    return True
        for hm in self.hammers:
            if hm.alive and hm.rect().colliderect(hr):
                hm.alive = False
                self.hurt(now)
                return True
        return False

    def step_world(self, dt, now):
        for hm in self.hammers:
            if hm.alive:
                hm.update(self.level, now)
        self.hammers = [hm for hm in self.hammers if hm.alive]
        for f in self.fireballs:
            if f.alive:
                f.update(self.level, now)
        self.fireballs = [f for f in self.fireballs if f.alive]
        for it in self.items:
            it.update(self.level, dt)
        self.items = [it for it in self.items if it.alive]
        spawned = []
        smashers = [e for e in self.enemies if e.kind == "smasher"]
        for e in self.enemies:
            if e.kind in ("lakitu", "skeleton", "bat", "piranha", "octopus", "smasher"):
                e.target_x = self.hero.x
                e.target_y = self.hero.y          # feet
            prev_y = e.y
            e.update(self.level, dt, now)
            if e.kind == "smasher":
                if e.y != prev_y:
                    self.stone_moved(e, prev_y, now)
                if e.landed_now:
                    e.landed_now = False
                    self.smasher_landed(e, now)
            if smashers and e.kind in WALKERS and e.dying <= 0 and e.vx:
                # Creatures keep clear of a smasher: they turn back a couple of
                # tiles short of it. Otherwise one waits at the edge while you are
                # under the stone, and stomping it means jumping into the stone --
                # two things at once is not a fair fight.
                er = e.rect()
                for sm in smashers:
                    toward = (e.vx > 0) == (er.centerx < sm.x + sm.W * 0.5)
                    if toward and er.right > sm.x - SMASHER_WARY \
                            and er.left < sm.x + sm.W + SMASHER_WARY and er.bottom > sm.y:
                        e.vx = -e.vx
                        e.x += e.vx * 3
                        break
            if e.quake_now:
                # Two shockwaves out along the floor, one each way, low enough
                # that any jump clears them.
                e.quake_now = False
                for d in (-1, 1):
                    self.hammers.append(Hammer(e.x + 16 + d * 30, e.home_y - 9,
                                               QUAKE_SPEED * d, now, flat=True,
                                               quake=True))
            if e.kind == "octopus" and e.dying > 0 and not e.inked:
                e.inked = True                      # a last burst as it goes
                self.inks.append(Ink(e.x + 16, e.y - 16, now))
            if not getattr(e, "throw_now", False):
                continue
            e.throw_now = False
            if e.kind == "octopus":
                self.inks.append(Ink(e.x + 16, e.y - 16, now))
            elif e.kind == "hammer":
                direction = -1 if self.hero.x < e.x else 1
                self.hammers.append(Hammer(e.x + 16, e.y - 30,
                                           HAMMER_VX * direction, now))
            elif e.kind in BOSSES:
                direction = -1 if self.hero.x < e.x else 1
                # Leg height, so a jump clears it. Spawned at head height, the only
                # "dodge" available was to duck -- and jumping, the obvious reflex
                # and the one the original teaches, moved you INTO it.
                self.hammers.append(Hammer(e.x + 16 * direction, e.y - 18,
                                           BREATH_SPEED * direction, now,
                                           flat=True))
            elif e.kind == "cannon":
                # Only fire when the player is in front of it and near enough to
                # see the shot coming; a cannon firing off-screen is just noise.
                ahead = (self.hero.x - e.x) * e.face
                if -BULLET_RANGE < ahead < 0 or (e.face < 0 and
                                                 0 < e.x - self.hero.x < BULLET_RANGE):
                    bullet = Enemy(e.x + (20 if e.face > 0 else -20),
                                   LV.FLOOR * TILE - 8, "bullet", now)
                    bullet.vx = BULLET_SPEED * e.face
                    bullet.home_y = now          # bullets use home_y as a birth stamp
                    spawned.append(bullet)
            elif e.kind == "lakitu":
                # Thrown AHEAD of the player, not dropped on their head. A
                # stomp-proof enemy landing straight down on you cannot be dodged
                # or answered; landing in front, it is an obstacle you can see and
                # burn. Two at a time is plenty.
                live = sum(1 for x in self.enemies
                           if x.alive and x.kind == "spiny" and x.dying <= 0)
                if live < 2:
                    lead = SPINY_LEAD * (1 if self.hero.facing >= 0 else -1)
                    spawned.append(Enemy(e.x + lead, e.y + TILE, "spiny", now))
        self.enemies = [e for e in self.enemies if e.alive] + spawned
        for ink in self.inks:
            ink.update(now)
        self.inks = [i for i in self.inks if i.alive]
        for key in list(self.level.bumps):
            self.level.bumps[key] -= dt
            if self.level.bumps[key] <= 0:
                del self.level.bumps[key]

    def collect(self, item, now):
        """What each mushroom does when you touch it."""
        h = self.hero
        kind = item.kind
        cx, cy = h.x + h.W * 0.5, h.y - h.height * 0.5
        if kind != "rot":
            cap, glint = MUSH_FX.get(kind, MUSH_FX["mushroom"])
            self.fx.ring(cx, cy, now, cap, radius=70)
            self.fx.burst(cx, cy, now, (cap, glint, C_SPARK), n=18, speed=300,
                          life=0.6, size=3.5, kind="star")
            self.fx.pulse(now, "SCORE")
        if kind == "life":
            self.lives += 1
            self.score += 1000
            self._toast("HEART! +1 LIFE", now)
            self.fx.pop(cx, cy - h.height * 0.6, "1UP", now, C_1UP, big=True)
            self.fx.pulse(now, "LIVES")
        elif kind == "spring":
            h.spring_until = now + SPRING_TIME
            self.score += 500
            self.fx.pop(cx, cy - h.height * 0.6, "+500", now)
            self._toast(f"SPRING! big jumps for {SPRING_TIME:.0f}s", now)
        elif kind == "gold":
            h.gold_until = now + GOLD_TIME
            self.score += 500
            self.fx.pop(cx, cy - h.height * 0.6, "+500", now)
            self._toast(f"GOLD! smash through enemies for {GOLD_TIME:.0f}s", now)
        elif kind == "fire":
            h.fire_until = now + FIRE_TIME
            self.score += 500
            self.fx.pop(cx, cy - h.height * 0.6, "+500", now)
            self._toast(f"FIRE! triple shots that burn anything for {FIRE_TIME:.0f}s",
                        now)
        elif kind == "rot":
            if now < h.gold_until:
                self.score += 100             # gold shrugs it off like anything else
                self.fx.pop(cx, cy - h.height * 0.6, "+100", now)
                self.fx.burst(cx, cy, now, MUSH_FX["rot"], n=10, speed=200)
                return
            self.hurt(now)
            if self.state == "play":
                self._toast("ROTTEN! -- burn those, or jump them", now)
        elif h.grow(now):
            self.score += 1000
            self._toast("MUSHROOM! +1000", now)
            self.fx.pop(cx, cy - h.height * 0.6, "+1000", now)
        else:
            self.score += 200
            self.fx.pop(cx, cy - h.height * 0.6, "+200", now)

    def collide_entities(self, now):
        h = self.hero
        hr = h.rect()
        for it in self.items:
            if not it.alive or it.emerging > 0:
                continue
            if it.kind == "rot":
                # Fire burns a rot mushroom: the always-available answer to it.
                for f in self.fireballs:
                    if f.alive and f.rect().colliderect(it.rect()):
                        f.alive = it.alive = False
                        self.score += 100
                        ir = it.rect()
                        self.fx.burst(ir.centerx, ir.centery, now, MUSH_FX["rot"],
                                      n=12, speed=220)
                        self.fx.pop(ir.centerx, ir.top, "+100", now)
                        break
            if it.alive and hr.colliderect(it.rect()):
                it.alive = False
                self.collect(it, now)
                if self.state != "play":
                    return

        gold = now < h.gold_until
        for e in self.enemies:
            if not e.alive or e.dying > 0 or e.harmless:
                continue
            er = e.rect()
            for f in self.fireballs:
                if f.alive and f.rect().colliderect(er):
                    f.alive = False
                    if e.fireproof and not (f.blaze and e.kind == "buzzy"):
                        continue          # buzzy beetles are made for this
                    if e.armoured:
                        # A blazing volley is three balls, but a boss takes it
                        # as one: the fire mushroom is not a boss skip.
                        if f.volley and getattr(e, "last_volley", 0) == f.volley:
                            continue
                        e.last_volley = f.volley
                        e.hp -= 1
                        e.hurt_until = now + 0.2
                        name = BOSSES[e.kind]["name"]
                        if e.hp > 0:
                            self._toast(f"{name}: {e.hp} more!", now, 0.9)
                            continue
                        self.score += 5000
                        self._toast(f"{name} DOWN!", now, 2.0)
                        self.fx.burst(er.centerx, er.centery, now, FIREWORK_COLORS,
                                      n=48, speed=420, life=1.1, size=5)
                        self.fx.ring(er.centerx, er.centery, now, C_COIN,
                                     radius=160, life=0.7)
                        self.fx.pop(er.centerx, er.top - 30, "+5000", now, C_COIN,
                                    big=True)
                    e.dying = 0.25
                    self.score += 100
                    self.fx.burst(er.centerx, er.centery, now,
                                  (C_FIRE_A, C_FIRE_B, C_SPARK), n=12, speed=220)
                    self.fx.pop(er.centerx, er.top, "+100", now)
                    self.fx.pulse(now, "SCORE")
            if e.dying > 0:
                continue
            if e.kind == "smasher":
                continue          # solid rock (move_x, move_y): only its fall hurts
            if not hr.colliderect(er):
                continue
            if gold:
                # Untouchable: anything you can beat, you beat by walking into it.
                # Hazards (firebars, podoboos, cannons) and the boss just do not
                # hurt you -- gold is not a way to skip the last fight.
                if not e.armoured and e.kind not in ("firebar", "podoboo", "cannon"):
                    e.dying = 0.25
                    self.score += 200
                    self.fx.burst(er.centerx, er.centery, now, MUSH_FX["gold"] + (C_SPARK,),
                                  n=14, speed=260, kind="star")
                    self.fx.pop(er.centerx, er.top, "+200", now, C_COIN)
                    self.fx.pulse(now, "SCORE")
                continue

            # Generous stomp: either the feet are above the enemy's middle, or we
            # came down out of the air onto it at all. Walkers patrol, so an enemy
            # will always wander into the spot a jump lands -- no placement rule can
            # prevent that, and "I came down on it and died" is exactly the
            # unfairness this latency budget cannot afford. Hitting one from below
            # or walking into its side still hurts.
            came_down = h.was_airborne and h.was_falling
            if (came_down or hr.bottom <= er.centery + 8) and e.stompable \
                    and hr.top < er.top:
                killed = e.stomped(now)
                h.vy = -STOMP_BOUNCE
                h.jumps_used = min(h.jumps_used, 1)
                self.score += 100
                self.fx.burst(er.centerx, er.top + 6, now, (C_SPARK, (220, 220, 230)),
                              n=8, speed=180, life=0.35, size=4, grav=0.0)
                self.fx.pop(er.centerx, er.top, "+100", now)
                self.fx.pulse(now, "SCORE")
                if not killed:
                    self._toast("bones! burn it, or it gets back up" if
                                e.kind == "skeleton" else "shell!", now,
                                1.4 if e.kind == "skeleton" else 0.7)
            else:
                self.hurt(now)
                return

    def hurt(self, now):
        """Big Mario shrinks; small Mario dies."""
        h = self.hero
        if now < h.invuln_until or now < h.gold_until:
            return
        if h.big:
            h.shrink(now)
            self._toast("ouch -- shrunk", now)
        else:
            self.kill(now, "hit")

    def collect_coins(self, now=0.0):
        hr = self.hero.rect()
        for col in range(hr.left // TILE, hr.right // TILE + 1):
            for row in range(hr.top // TILE, hr.bottom // TILE + 1):
                if self.level.take_coin(col, row):
                    self.score += 50
                    self.coins_taken += 1
                    cx, cy = (col + 0.5) * TILE, (row + 0.5) * TILE
                    self.fx.burst(cx, cy, now, (C_COIN, C_SPARK), n=8, speed=150,
                                  life=0.4, size=3, kind="star", grav=0.0)
                    self.fx.pop(cx, cy - 14, "+50", now, C_COIN)
                    self.fx.pulse(now, "COINS", "SCORE")
                elif self.level.tile_at(col, row) == LV.GEM:
                    self.level.rows[row][col] = LV.EMPTY
                    self.take_gem(col, row, now)

    def take_gem(self, col, row, now):
        """Ember gems: three to a level from World 5. All three is a life."""
        self.gems_found.add((self.level.name, col, row))
        got = len(self.gems_found)
        self.score += 1000
        cx, cy = (col + 0.5) * TILE, (row + 0.5) * TILE
        self.fx.ring(cx, cy, now, (255, 110, 60), radius=80, life=0.55)
        self.fx.burst(cx, cy, now, ((255, 90, 40), (255, 170, 110), C_SPARK), n=20,
                      speed=300, life=0.7, size=4, kind="star")
        self.fx.pop(cx, cy - 20, "+1000", now, (255, 170, 120))
        self.fx.pulse(now, "SCORE")
        if got >= self.gems_total:
            self.lives += 1
            self.fx.pop(cx, cy - 64, "1UP", now, C_1UP, big=True)
            self.fx.pulse(now, "LIVES")
            self._toast(f"ALL {self.gems_total} EMBER GEMS! +1 LIFE", now, 2.2)
        else:
            self._toast(f"EMBER GEM {got}/{self.gems_total}", now, 1.4)

    def check_end(self, now):
        lv = self.level
        h = self.hero
        if lv.end_kind == "exit":
            return                          # bonus rooms end by their pipe
        ex = lv.end_col * TILE
        # Reaching the column is enough, at any height. Requiring a vertical band
        # too meant a hero swimming high in 2-2 crossed the axe without finishing.
        if h.x + h.W >= ex:
            self.state = "won"
            bonus = 2000 if lv.end_kind == "axe" else 1000
            self.score += bonus
            self.state_until = now + 3.0
            self.won_at = now
            self.fx.celebrate(now)
            self.fx.pop(h.x + h.W * 0.5, h.y - h.height - 10, f"+{bonus}", now,
                        C_COIN, big=True)
            self.fx.pulse(now, "SCORE")

    def move_x(self, h):
        h.x += h.vx
        r = h.rect()
        if h.vx > 0:
            if (self.level.solid_at(r.right, r.top + 4)
                    or self.level.solid_at(r.right, r.bottom - 4)):
                if not self.ledge_assist(h, r.right):
                    h.x = (r.right // TILE) * TILE - h.W - 1
        elif h.vx < 0:
            if (self.level.solid_at(r.left, r.top + 4)
                    or self.level.solid_at(r.left, r.bottom - 4)):
                if not self.ledge_assist(h, r.left):
                    h.x = (r.left // TILE + 1) * TILE + 1
        for e in self.stones():                 # a smasher's sides are walls
            top = e.y - e.H
            if not (h.y > top + 0.5 and h.y - h.height < e.y - 0.5
                    and h.x < e.x + e.W and h.x + h.W > e.x):
                continue
            if h.vy > 0 and h.y - top <= LEDGE_SNAP:      # clipped its lip: step up
                h.y, h.vy = float(top), 0.0
                h.grounded, h.jumps_used = True, 0
                continue
            h.x = e.x - h.W if h.x + h.W * 0.5 < e.x + e.W * 0.5 else e.x + e.W

    def ledge_assist(self, h, edge_x):
        """Turn 'clipped the lip of the ledge' into 'just made it'.

        A jump that lands a few pixels low hits the side of the far platform, gets
        pushed back, and drops into the pit -- which reads as the game cheating you,
        and at 50-80ms of input latency it happens constantly. If the hero is
        falling and the blocking tile's surface is only a little above its feet,
        stand it on top instead.
        """
        if h.vy <= 0:
            return False
        col = int(edge_x // TILE)
        for row in range(int(h.y // TILE), int(h.y // TILE) + 2):
            top = row * TILE
            if 0 <= h.y - top <= LEDGE_SNAP and \
                    self.level.tile_at(col, row) in self.level.solids:
                h.y = float(top)
                h.vy = 0.0
                if not h.grounded:
                    h.grounded = True
                    h.jumps_used = 0
                return True
        return False

    def move_y(self, h, now):
        h.y += h.vy
        r = h.rect()
        if h.vy >= 0:
            if (self.level.solid_at(r.left + 4, r.bottom)
                    or self.level.solid_at(r.right - 4, r.bottom)):
                h.y = (r.bottom // TILE) * TILE
                h.vy = 0.0
                if not h.grounded:
                    h.grounded = True
                    h.jumps_used = 0
                row = int(r.bottom // TILE)
                for col in (int((r.left + 4) // TILE), int((r.right - 4) // TILE)):
                    if self.level.tile_at(col, row) == LV.SPRING:
                        # Thrown high. jumps_used=1 keeps the double jump for
                        # steering the way down.
                        h.vy = -SPRINGBOARD_VY
                        h.grounded = False
                        h.jumps_used = 1
                        self.level.bumps[(col, row)] = BUMP_TIME
                        break
            else:
                h.grounded = False
        else:
            if (self.level.solid_at(r.left + 4, r.top)
                    or self.level.solid_at(r.right - 4, r.top)):
                self.bump_head(h, r, now)
                h.y = (r.top // TILE + 1) * TILE + h.height
                h.vy = 0.0
            h.grounded = False
        for e in self.stones():                 # a smasher's top is floor, its
            if not (h.x + 4 < e.x + e.W and h.x + h.W - 4 > e.x):   # underside roof
                continue
            top, head = e.y - e.H, h.y - h.height
            if h.vy >= 0 and h.y - h.vy <= top + 0.5 and h.y >= top:
                h.y, h.vy = float(top), 0.0
                if not h.grounded:
                    h.grounded, h.jumps_used = True, 0
            elif h.vy < 0 and head - h.vy >= e.y - 0.5 and head < e.y:
                h.y, h.vy = e.y + h.height, 0.0

    def bump_head(self, h, r, now):
        """Hitting a block from below: coins, mushrooms, broken bricks."""
        row = r.top // TILE
        for col in (int((r.left + 4) // TILE), int((r.right - 4) // TILE)):
            what = self.level.hit_block(col, row, h.big)
            bx = col * TILE + TILE * 0.5
            if what == "coin":
                self.score += 50
                self.coins_taken += 1
                self.fx.coin(bx, row * TILE - 12, now)
                self.fx.pop(bx, row * TILE - 70, "+50", now, C_COIN)
                self.fx.pulse(now, "COINS", "SCORE")
            elif what in ITEM_SPEED:
                self.items.append(Mushroom(col * TILE + 5, row * TILE + TILE, what))
                self._toast({"mushroom": "a mushroom!",
                             "life": "a heart mushroom!",
                             "spring": "a spring mushroom!",
                             "gold": "a GOLD mushroom!",
                             "fire": "a FIRE mushroom!",
                             "rot": "uh oh -- a rotten one. burn it!"}[what], now)
            elif what == "break":
                self.score += 50
                th = THEMES[self.level.theme]
                self.fx.debris(bx, row * TILE + TILE * 0.5, now, th["brick"],
                               th["brick_line"])
            if what:
                break

    def kill(self, now, why, force=False):
        h = self.hero
        if not force and now < h.invuln_until:
            return
        self.lives -= 1
        self.state = "dead"
        self.state_until = now + RESPAWN_PAUSE
        h.vy = -8.0
        self._toast({"hit": "ouch", "lava": "too hot!", "fell": "watch the gap",
                     "squashed": "squashed! go under as it climbs"}.get(why, "ouch"), now)

    # ---------- drawing ----------
    def draw(self, snap, now):
        th = THEMES[self.level.theme]
        self.draw_sky(th)
        ox = int(self.cam_x)
        if now < self.shake_until:            # a smasher just landed
            ox += int(math.sin(now * 95) * 6 * (self.shake_until - now) / SMASHER_JOLT)
        self.draw_background(th, ox, now)
        self.draw_tiles(th, ox, now)
        self.draw_loop_gates(ox, now)
        self.draw_entities(ox, now)
        self.draw_inks(ox, now)
        self.draw_weather(th, ox, now)
        HD.draw_foreground(HD.tileset(self.level.theme, th), self.screen, ox, HEIGHT)
        self.fx.draw(self.screen, ox, HUD_H, now, self.font, self.big_font)
        self.draw_hud(snap, now)
        self.draw_overlays(now)
        self.fx.draw(self.screen, ox, HUD_H, now, self.font, self.big_font,
                     screen=True)
        pygame.display.flip()

    def draw_sky(self, th):
        key = (th["sky_top"], th["sky_bottom"])
        surf = self.sky_cache.get(key)
        if surf is None:
            surf = pygame.Surface((1, HEIGHT))
            for i in range(HEIGHT):
                t = i / HEIGHT
                surf.set_at((0, i), tuple(
                    int(th["sky_top"][k] + (th["sky_bottom"][k] - th["sky_top"][k]) * t)
                    for k in range(3)))
            surf = pygame.transform.scale(surf, (WIDTH, HEIGHT))
            self.sky_cache[key] = surf
        self.screen.blit(surf, (0, 0))

    def draw_background(self, th, ox, now):
        """The theme's painting (art/backgrounds), scrolling slowly. Without one,
        parallax hills and clouds, so the levels do not all look the same."""
        painting = HD.background(self.level.theme, HEIGHT - HUD_H)
        if painting:
            HD.draw_background(self.screen, painting, ox, HUD_H)
            # The painting has its own hills, peaks, aurora, volcanoes and torches;
            # the harvest moon is still the game's own.
            if th.get("backdrop") == "moon":
                self.draw_backdrop_moon(ox, now)
            return
        if th["stars"]:
            for i in range(60):
                sx = (i * 197 - int(ox * 0.1)) % WIDTH
                sy = HUD_H + (i * 83) % 260
                pygame.draw.circle(self.screen, (200, 230, 255), (sx, sy), 1)
        backdrop = th.get("backdrop")
        if backdrop:
            getattr(self, f"draw_backdrop_{backdrop}")(ox, now)
        if th["hills"]:
            near, far = th.get("hill_cols", ((60, 150, 60), (78, 168, 74)))
            for i in range(-1, WIDTH // 320 + 3):
                bx = i * 320 - int(ox * 0.35) % 320
                base = HUD_H + LV.FLOOR * TILE
                pygame.draw.polygon(self.screen, near, [
                    (bx, base), (bx + 90, base - 78), (bx + 180, base)])
                pygame.draw.polygon(self.screen, far, [
                    (bx + 150, base), (bx + 215, base - 48), (bx + 280, base)])
        if th["clouds"]:
            col = th.get("cloud_col", (250, 250, 255))
            for i in range(-1, WIDTH // 260 + 3):
                cx = i * 260 - int(ox * 0.18) % 260
                cy = 110 + (i % 3) * 46
                for dx, dy, rr in ((0, 0, 22), (24, 6, 18), (-22, 6, 16)):
                    pygame.draw.circle(self.screen, col, (cx + dx, cy + dy), rr)

    # ---- backdrops for Worlds 5-8. All positions come from an index and the
    # clock, never random numbers, so a frame is reproducible for the tests. ----
    def draw_backdrop_moon(self, ox, now):
        """A low harvest moon over 5-3."""
        cx, cy = WIDTH - 260 - int(ox * 0.04) % 80, HUD_H + 120
        glow = pygame.Surface((260, 260), pygame.SRCALPHA)
        for r, a in ((128, 18), (100, 26), (80, 40)):
            pygame.draw.circle(glow, (255, 190, 110, a), (130, 130), r)
        self.screen.blit(glow, (cx - 130, cy - 130))
        pygame.draw.circle(self.screen, (252, 196, 120), (cx, cy), 62)
        for dx, dy, r in ((-18, -14, 11), (20, 8, 8), (-6, 24, 6), (26, -22, 5)):
            pygame.draw.circle(self.screen, (232, 170, 100), (cx + dx, cy + dy), r)

    def _ridge(self, ox, rate, spacing, height, base, col, cap=None, seed=0):
        """A repeating band of peaks; cap colours the snow on top."""
        for i in range(-1, WIDTH // spacing + 3):
            k = (i + int(ox * rate) // spacing + seed) % 5
            bx = i * spacing - int(ox * rate) % spacing
            h = height * (0.65 + 0.35 * ((k * 37) % 10) / 10)
            peak = (bx + spacing // 2, base - h)
            pygame.draw.polygon(self.screen, col,
                                [(bx - spacing // 3, base), peak,
                                 (bx + spacing + spacing // 3, base)])
            if cap:
                t = 0.28
                pygame.draw.polygon(self.screen, cap, [
                    peak,
                    (peak[0] - (spacing // 2 + spacing // 3) * t, peak[1] + h * t),
                    (peak[0] - 6, peak[1] + h * t * 0.7),
                    (peak[0] + 4, peak[1] + h * t),
                    (peak[0] + (spacing // 2 + spacing // 3) * t, peak[1] + h * t)])

    def draw_backdrop_mountains(self, ox, now):
        base = HUD_H + LV.FLOOR * TILE
        self._ridge(ox, 0.12, 300, 300, base, (168, 182, 210), (246, 250, 255), 0)
        self._ridge(ox, 0.28, 220, 190, base, (118, 134, 162), (232, 240, 250), 2)

    def draw_backdrop_aurora(self, ox, now):
        """Northern lights over 6-3, then the peaks in silhouette."""
        sky = pygame.Surface((WIDTH, 300), pygame.SRCALPHA)
        for band, (col, y0, amp) in enumerate((((60, 255, 170), 90, 30),
                                               ((80, 200, 255), 130, 24),
                                               ((170, 120, 255), 70, 18))):
            pts = []
            for i in range(0, WIDTH + 40, 40):
                x = i
                y = y0 + amp * math.sin(i * 0.006 + now * 0.5 + band * 1.7) \
                    + 10 * math.sin(i * 0.02 - now * 0.9 + band)
                pts.append((x, y))
            for w, a in ((26, 22), (14, 40), (5, 90)):
                pygame.draw.lines(sky, col + (a,), False, pts, w)
        self.screen.blit(sky, (0, HUD_H))
        base = HUD_H + LV.FLOOR * TILE
        self._ridge(ox, 0.12, 300, 300, base, (26, 34, 58), (90, 104, 136), 0)
        self._ridge(ox, 0.28, 220, 190, base, (16, 22, 40), (70, 84, 112), 2)

    def draw_backdrop_volcanoes(self, ox, now):
        """World 8's skyline: volcanoes with glowing mouths and smoke."""
        base = HUD_H + LV.FLOOR * TILE
        spacing = 520
        for i in range(-1, WIDTH // spacing + 3):
            bx = i * spacing - int(ox * 0.15) % spacing
            top = base - 250 - (i % 2) * 40
            pygame.draw.polygon(self.screen, (26, 8, 10), [
                (bx - 140, base), (bx + 120, top), (bx + 170, top),
                (bx + 430, base)])
            pulse = 0.6 + 0.4 * math.sin(now * 2 + i)
            pygame.draw.polygon(self.screen, (int(255 * pulse), int(110 * pulse), 30), [
                (bx + 120, top), (bx + 170, top), (bx + 160, top + 12),
                (bx + 130, top + 12)])
            for k in range(6):                       # a smoke plume, drifting
                t = (now * 0.25 + k / 6) % 1.0
                r = int(14 + 30 * t)
                sm = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
                pygame.draw.circle(sm, (70, 50, 52, int(120 * (1 - t))), (r, r), r)
                self.screen.blit(sm, (bx + 145 - r + int(60 * t), top - 10 - int(170 * t) - r))
        self._ridge(ox, 0.3, 260, 120, base, (18, 6, 8), None, 1)

    def draw_backdrop_torches(self, ox, now):
        """Torches along the castle wall, lit and flickering."""
        for c in range(max(0, ox // TILE - 1), (ox + WIDTH) // TILE + 2):
            if c % 9 != 4:
                continue
            x = c * TILE - ox + TILE // 2
            y = HUD_H + (LV.FLOOR - 6) * TILE
            pygame.draw.rect(self.screen, (60, 46, 40), (x - 3, y, 6, 22))
            pygame.draw.rect(self.screen, (90, 70, 60), (x - 8, y + 2, 16, 4))
            f = 0.75 + 0.25 * math.sin(now * 13 + c * 1.7) * math.sin(now * 7 + c)
            glow = pygame.Surface((120, 120), pygame.SRCALPHA)
            pygame.draw.circle(glow, (255, 140, 50, int(40 * f)), (60, 60), 56)
            self.screen.blit(glow, (x - 60, y - 66))
            pygame.draw.polygon(self.screen, (255, 140, 40), [
                (x - 7, y), (x, y - int(22 * f)), (x + 7, y)])
            pygame.draw.polygon(self.screen, (255, 230, 140), [
                (x - 3, y), (x, y - int(12 * f)), (x + 3, y)])

    def draw_weather(self, th, ox, now):
        """Foreground weather for Worlds 5-8: a level's own, or its theme's."""
        kind = self.level.data.get("weather") or th.get("weather")
        if not kind:
            return
        s = self.screen
        top, span = HUD_H, HEIGHT - HUD_H
        if kind == "leaves":
            cols = ((230, 110, 40), (200, 70, 40), (240, 180, 60))
            for i in range(36):
                x = (i * 211 + now * 40 - ox * 0.6) % (WIDTH + 40) - 20
                x += 18 * math.sin(now * 1.5 + i)
                y = top + (i * 97 + now * (34 + i % 5 * 6)) % span
                a = now * 3 + i
                dx, dy = 5 * math.cos(a), 2.5 * math.sin(a)
                pygame.draw.polygon(s, cols[i % 3], [(x - dx, y - dy), (x + dy, y - dx),
                                                     (x + dx, y + dy), (x - dy, y + dx)])
        elif kind == "snow":
            for i in range(70):
                x = (i * 137 - ox * (0.3 + (i % 3) * 0.2)) % WIDTH
                x += 10 * math.sin(now * 0.9 + i)
                y = top + (i * 61 + now * (24 + i % 4 * 10)) % span
                pygame.draw.circle(s, (250, 252, 255), (int(x), int(y)), 1 + i % 2)
        elif kind == "rain":
            for i in range(110):
                x = (i * 157 - ox * 0.9 - now * 120) % (WIDTH + 60)
                y = top + (i * 71 + now * 640) % span
                pygame.draw.line(s, (170, 186, 214), (x, y), (x - 5, y + 16), 1)
            phase = now % 7.3                        # lightning, now and then
            if phase < 0.07 or 0.15 < phase < 0.21:
                flash = pygame.Surface((WIDTH, HEIGHT - HUD_H), pygame.SRCALPHA)
                flash.fill((230, 236, 255, 90))
                s.blit(flash, (0, HUD_H))
        elif kind == "fireflies":
            for i in range(28):
                x = (i * 173 - ox * 0.5 + 30 * math.sin(now * 0.6 + i * 2)) % WIDTH
                y = top + 120 + (i * 53) % (span - 200) + 20 * math.sin(now * 0.8 + i)
                k = 0.5 + 0.5 * math.sin(now * 3 + i * 1.3)
                if k < 0.25:
                    continue
                glow = pygame.Surface((16, 16), pygame.SRCALPHA)
                pygame.draw.circle(glow, (220, 255, 120, int(90 * k)), (8, 8), 7)
                s.blit(glow, (int(x) - 8, int(y) - 8))
                pygame.draw.circle(s, (240, 255, 170), (int(x), int(y)), 1)
        elif kind in ("ash", "embers"):
            if kind == "ash":
                for i in range(50):
                    x = (i * 149 - ox * 0.5 + 14 * math.sin(now * 0.7 + i)) % WIDTH
                    y = top + (i * 67 + now * (20 + i % 4 * 7)) % span
                    pygame.draw.circle(s, (120, 110, 110), (int(x), int(y)), 1 + i % 2)
            for i in range(26 if kind == "ash" else 40):
                x = (i * 191 - ox * 0.7 + 12 * math.sin(now * 1.3 + i)) % WIDTH
                t = (now * (0.10 + (i % 5) * 0.03) + i * 0.137) % 1.0
                y = HEIGHT - t * span
                k = 1 - t
                pygame.draw.circle(s, (255, int(120 + 100 * k), 40), (int(x), int(y)),
                                   1 + (i % 3 == 0))
        elif kind == "bubbles":
            for i in range(30):
                x = (i * 167 - ox * 0.8 + 8 * math.sin(now * 2 + i)) % WIDTH
                y = HEIGHT - (i * 59 + now * (40 + i % 4 * 12)) % span
                pygame.draw.circle(s, (190, 230, 255), (int(x), int(y)), 2 + i % 3, 1)

    def draw_tiles(self, th, ox, now):
        first = max(0, ox // TILE - 1)
        last = min(self.level.cols, (ox + WIDTH) // TILE + 2)
        ts = HD.tileset(self.level.theme, th)
        ts.painted = HD.background(self.level.theme, HEIGHT - HUD_H) is not None
        ts.checkpoint = None if self.in_bonus else self.checkpoint
        extras = []                     # leafy clumps, drawn once every tile is down
        HD.draw_below(ts, self.screen, self.level, first, last, ox, HUD_H, HEIGHT)
        for r, row in enumerate(self.level.rows):
            y = r * TILE + HUD_H
            for c in range(first, last):
                ch = row[c]
                if ch in (LV.EMPTY, LV.START):
                    continue
                x = c * TILE - ox
                bump = self.level.bumps.get((c, r), 0.0)
                if bump:
                    y_off = -int(10 * math.sin(math.pi * bump / BUMP_TIME))
                else:
                    y_off = 0
                if not HD.draw_tile(ts, self.screen, self.level, ch, x, y + y_off,
                                    c, r, now, extras):
                    self.draw_tile(th, ch, x, y + y_off, c, r, now)
        for spr, x, y in extras:
            self.screen.blit(spr, (x, y))

    def draw_tile(self, th, ch, x, y, c, r, now):
        s = self.screen
        if ch == LV.GROUND:
            pygame.draw.rect(s, th["ground"], (x, y, TILE, TILE))
            if self.level.tile_at(c, r - 1) not in self.level.solids:
                pygame.draw.rect(s, th["ground_top"], (x, y, TILE, 9))
            pygame.draw.line(s, th["brick_line"], (x, y), (x, y + TILE))
        elif ch == LV.BRICK:
            pygame.draw.rect(s, th["brick"], (x, y, TILE, TILE))
            for i in range(0, TILE, 10):
                pygame.draw.line(s, th["brick_line"], (x, y + i), (x + TILE, y + i))
            pygame.draw.line(s, th["brick_line"], (x + 20, y), (x + 20, y + 10))
        elif ch == LV.STONE:
            pygame.draw.rect(s, th["stone"], (x, y, TILE, TILE))
            pygame.draw.rect(s, th["brick_line"], (x, y, TILE, TILE), 2)
        elif ch in LV.QBLOCKS:
            pulse = 0.5 + 0.5 * math.sin(now * 5 + c)
            col = tuple(int(v * (0.8 + 0.2 * pulse)) for v in th["block"])
            pygame.draw.rect(s, col, (x, y, TILE, TILE))
            pygame.draw.rect(s, th["block_edge"], (x, y, TILE, TILE), 3)
            q = self.small.render("?", True, th["block_edge"])
            s.blit(q, (x + TILE // 2 - q.get_width() // 2,
                       y + TILE // 2 - q.get_height() // 2))
        elif ch == LV.USED:
            pygame.draw.rect(s, th["block_edge"], (x, y, TILE, TILE))
            pygame.draw.rect(s, (90, 62, 10), (x, y, TILE, TILE), 3)
        elif ch in (LV.PIPE, LV.PIPE_IN, LV.EXIT):
            pygame.draw.rect(s, C_PIPE, (x, y, TILE, TILE))
            pygame.draw.rect(s, C_PIPE_DARK, (x, y, 7, TILE))
            top = self.level.tile_at(c, r - 1) not in (LV.PIPE, LV.PIPE_IN, LV.EXIT)
            if top:
                pygame.draw.rect(s, C_PIPE, (x - 4, y, TILE + 8, 13))
                pygame.draw.rect(s, C_PIPE_DARK, (x - 4, y, TILE + 8, 13), 2)
                if ch in (LV.PIPE_IN, LV.EXIT):
                    # A dark mouth is the only cue that this one can be entered.
                    pygame.draw.rect(s, C_PIPE_MOUTH, (x, y + 4, TILE, 9))
        elif ch == LV.COIN:
            cx, cy = x + TILE // 2, y + TILE // 2
            bob = int(math.sin(now * 4 + c) * 3)
            pygame.draw.ellipse(s, C_COIN, (cx - 8, cy - 11 + bob, 16, 22))
            pygame.draw.ellipse(s, C_COIN_EDGE, (cx - 8, cy - 11 + bob, 16, 22), 2)
        elif ch == LV.LAVA:
            wob = int(math.sin(now * 3 + c * 0.6) * 3)
            pygame.draw.rect(s, C_LAVA_A, (x, y, TILE, TILE))
            pygame.draw.rect(s, C_LAVA_B, (x, y + 4 + wob, TILE, 7))
        elif ch == LV.WATER:
            pygame.draw.rect(s, C_WATER, (x, y, TILE, TILE))
            if self.level.tile_at(c, r - 1) != LV.WATER:
                wob = int(math.sin(now * 2 + c * 0.5) * 2)
                pygame.draw.line(s, (140, 200, 255), (x, y + wob),
                                 (x + TILE, y + wob), 2)
        elif ch == LV.BRIDGE:
            pygame.draw.rect(s, C_BRIDGE, (x, y, TILE, 12))
            pygame.draw.line(s, (110, 70, 30), (x, y + 12), (x + TILE, y + 12), 2)
            pygame.draw.line(s, (110, 70, 30), (x + TILE // 2, y + 12),
                             (x + TILE // 2, y + TILE), 2)
        elif ch == LV.POLE:
            pygame.draw.rect(s, C_FLAG_POLE, (x + TILE // 2 - 3, y, 6, TILE))
            if self.level.tile_at(c, r - 1) != LV.POLE:
                wave = int(math.sin(now * 3) * 4)
                pygame.draw.polygon(s, C_FLAG, [
                    (x + TILE // 2 + 3, y + 2),
                    (x + TILE // 2 + 40 + wave, y + 16),
                    (x + TILE // 2 + 3, y + 30)])
        elif ch == LV.CASTLE:
            pygame.draw.rect(s, (170, 80, 50), (x - 30, y - TILE, TILE + 60, TILE * 2))
            for i in range(4):
                pygame.draw.rect(s, (170, 80, 50),
                                 (x - 30 + i * 26, y - TILE - 14, 16, 16))
            pygame.draw.rect(s, (30, 20, 20), (x + 6, y + 8, 28, 32))
        elif ch == LV.CANNON:
            pygame.draw.rect(s, (40, 40, 50), (x, y, TILE, TILE))
            pygame.draw.rect(s, (90, 90, 105), (x, y, TILE, TILE), 2)
            if self.level.tile_at(c, r - 1) != LV.CANNON:
                pygame.draw.rect(s, (20, 20, 28), (x + 2, y + 10, TILE - 4, 16))
        elif ch == LV.VINE:
            for i in range(6):
                yy = y - i * 22
                pygame.draw.line(s, (60, 170, 70), (x + 20, yy), (x + 20, yy - 22), 5)
                side = -1 if i % 2 else 1
                pygame.draw.ellipse(s, (80, 200, 90),
                                    (x + 20 + side * 12 - 6, yy - 16, 14, 10))
        elif ch == LV.SPRING:
            squash = 8 if (c, r) in self.level.bumps else 0
            top = y + 10 + squash
            pygame.draw.rect(s, (70, 74, 90), (x + 4, y + TILE - 8, TILE - 8, 8))
            for i in range(4):                     # the coil
                yy = top + 8 + i * (TILE - 18 - squash) // 4
                pygame.draw.line(s, (200, 206, 220), (x + 10, yy), (x + TILE - 10, yy + 4), 3)
            pygame.draw.rect(s, (230, 70, 60), (x + 2, top, TILE - 4, 8), border_radius=3)
            pygame.draw.rect(s, (255, 150, 140), (x + 6, top + 1, TILE - 12, 2))
        elif ch == LV.GEM:
            bob = math.sin(now * 3 + c) * 3
            cx, cy = x + TILE // 2, y + TILE // 2 + bob
            glow = pygame.Surface((48, 48), pygame.SRCALPHA)
            pygame.draw.circle(glow, (255, 90, 40, int(50 + 30 * math.sin(now * 4 + c))),
                               (24, 24), 22)
            s.blit(glow, (cx - 24, cy - 24))
            gem = [(cx, cy - 13), (cx + 10, cy - 4), (cx, cy + 13), (cx - 10, cy - 4)]
            pygame.draw.polygon(s, (220, 40, 40), gem)
            pygame.draw.polygon(s, (255, 120, 80), [(cx, cy - 13), (cx + 10, cy - 4),
                                                     (cx, cy - 1), (cx - 10, cy - 4)])
            pygame.draw.polygon(s, (120, 10, 20), gem, 2)
            if int(now * 2 + c) % 3 == 0:                      # a glint
                pygame.draw.line(s, (255, 255, 230), (cx - 4, cy - 8), (cx - 1, cy - 8))
        elif ch == LV.CHECK:
            taken = (not self.in_bonus and self.checkpoint is not None
                     and c <= self.checkpoint)
            pygame.draw.rect(s, (70, 70, 84), (x + 10, y + TILE - 6, 20, 6))
            pygame.draw.rect(s, (190, 190, 205), (x + 18, y - TILE * 2 + 8, 4,
                                                   TILE * 3 - 14))
            pygame.draw.circle(s, (230, 230, 240), (x + 20, y - TILE * 2 + 8), 4)
            wave = math.sin(now * 4 + c) * 3
            cloth = (255, 150, 50) if taken else (110, 124, 150)
            top = y - TILE * 2 + 12
            if taken:
                glow = pygame.Surface((90, 70), pygame.SRCALPHA)
                pygame.draw.ellipse(glow, (255, 160, 60, 50), (0, 0, 90, 70))
                s.blit(glow, (x - 4, top - 16))
            pygame.draw.polygon(s, cloth, [(x + 22, top), (x + 52 + wave, top + 8),
                                           (x + 46, top + 15), (x + 52 - wave, top + 24),
                                           (x + 22, top + 26)])
            pygame.draw.polygon(s, tuple(v // 2 for v in cloth),
                                [(x + 22, top), (x + 52 + wave, top + 8),
                                 (x + 46, top + 15), (x + 52 - wave, top + 24),
                                 (x + 22, top + 26)], 2)
        elif ch == LV.AXE:
            pygame.draw.rect(s, (150, 110, 60), (x + 16, y + 10, 6, 28))
            pygame.draw.polygon(s, (220, 230, 240), [
                (x + 8, y + 6), (x + 32, y + 12), (x + 8, y + 18)])

    def draw_loop_gates(self, ox, now):
        """Light up the barrier at a maze fork, so the way on reads at a glance."""
        for col, above_row in getattr(self.level, "gates", []):
            x = col * TILE - ox
            if x < -TILE or x > WIDTH + TILE:
                continue
            top = (above_row + 1) * TILE + HUD_H
            bottom = LV.FLOOR * TILE + HUD_H
            glow = 0.5 + 0.5 * math.sin(now * 3)
            pygame.draw.rect(self.screen, (int(150 + 80 * glow), 60, 50),
                             (x + 2, top, TILE - 4, bottom - top), 3)
            arrow = self.small.render("", True, (255, 210, 140))
            self.screen.blit(arrow, (x - 22, top - 20))

    def draw_boss(self, e, ox, now):
        """A castle boss: winds up, roars, squashes on landing, flashes when hit."""
        spec = BOSSES[e.kind]
        scale = spec["scale"]
        # Mouth and glow are read off his breath timer, so the wind-up always
        # matches the jet that follows it -- a tell the player can learn.
        if spec["breath_every"]:
            def roar_after(t):                # 1 at a jet, easing shut over 0.4s
                return clamp(1 - t / 0.4, 0.0, 1.0) if t >= 0 else 0.0
            charge = clamp(1 - (e.breath_at - now) / 0.6, 0.0, 1.0)
            since = now - (e.breath_at - spec["breath_every"])
            roar = roar_after(since)
            if spec["attack"] == "double":
                roar = max(roar, roar_after(since - DOUBLE_GAP))
        else:
            # A warden has no breath: he roars on the way up, and the slam is
            # the tell, the cracks flaring as he lands.
            charge = 0.7 if e.y < e.home_y - 0.5 else 0.0
            roar = clamp(1 - (now - e.landed_at) / 0.4, 0.0, 1.0)
        mouth = max(charge * 0.4, roar)
        glow = clamp(0.35 + 0.12 * math.sin(now * 4) + 0.55 * max(charge, roar),
                     0.0, 1.0)
        key = (e.kind, round(mouth * 8), round(glow * 8))
        spr = self.mk_cache.get(key)
        if spr is None:
            spr = self.mk_cache[key] = draw_magma_king(key[1] / 8, key[2] / 8,
                                                       spec["pal"], scale)

        # Squash and stretch: crouch before a hop, stretch rising, flatten landing.
        sx = sy = 1.0
        if e.y < e.home_y - 0.5:
            sx, sy = (0.94, 1.07) if e.vy < 0 else (0.97, 1.03)
        elif now - e.landed_at < 0.2:
            k = 1 - (now - e.landed_at) / 0.2
            sx, sy = 1 + 0.12 * k, 1 - 0.12 * k
        elif e.timer - now < 0.18:
            k = 1 - max(0.0, e.timer - now) / 0.18
            sx, sy = 1 + 0.07 * k, 1 - 0.07 * k
        else:
            sy = 1 + 0.012 * math.sin(now * 3.2)          # breathing

        face = -1 if self.hero.x < e.x else 1             # same rule as his fire
        if face < 0:
            spr = pygame.transform.flip(spr, True, False)
        if (sx, sy) != (1.0, 1.0):
            w, h = spr.get_size()
            spr = pygame.transform.smoothscale(spr, (round(w * sx), round(h * sy)))
        if (now < e.hurt_until or e.dying > 0) and int(now * 30) % 2 == 0:
            spr = spr.copy()
            spr.fill((190, 190, 190), special_flags=pygame.BLEND_RGB_ADD)

        # The sprite canvas is in design px; MK_SCALE takes it to screen px.
        cx = e.x + e.W / 2 - ox
        anchor = (MK_ANCHOR_X if face > 0 else MK_W - MK_ANCHOR_X) * scale * sx
        body_cx = cx - face * 16 * scale                 # middle of the shell
        foot = e.home_y + HUD_H
        shrink = clamp(1 - (e.home_y - e.y) / 160, 0.4, 1.0)
        sw, sh = round(120 * scale), 16
        shadow = pygame.Surface((sw, sh), pygame.SRCALPHA)
        pygame.draw.ellipse(shadow, (0, 0, 0, 90), (sw / 2 * (1 - shrink),
                                                    sh / 2 * (1 - shrink),
                                                    sw * shrink, sh * shrink))
        self.screen.blit(shadow, (round(body_cx - sw / 2), round(foot - sh / 2)))
        self.screen.blit(spr, (round(cx - anchor),
                               round(e.y + HUD_H - MK_FOOT_Y * scale * sy)))

        if e.dying <= 0:
            bar = max(0, e.hp) / e.max_hp
            top = round(e.y + HUD_H - 99 * scale * sy - 14)
            bw = 84
            pygame.draw.rect(self.screen, (60, 20, 20), (body_cx - bw / 2, top, bw, 7))
            pygame.draw.rect(self.screen, (230, 60, 50),
                             (body_cx - bw / 2, top, round(bw * bar), 7))
            pygame.draw.rect(self.screen, MK_INK, (body_cx - bw / 2, top, bw, 7), 1)

    def draw_piranha(self, e, ox, now):
        """A plant rising out of its pipe. Clipped to above the pipe's lip, so it
        grows out of the opening instead of being painted over the front."""
        ext = e.ext
        if e.dying > 0:
            ext *= max(0.0, e.dying / 0.25)           # it shrivels back down
        if ext < 1:
            return
        lip = int(e.y + HUD_H)
        cx = int(e.x + 36 - ox)
        s = self.screen
        s.set_clip(pygame.Rect(0, 0, WIDTH, lip))
        cy = int(lip - ext + 17)                       # head centre
        sway = int(math.sin(now * 3 + e.home_x) * 2)
        stem, leaf_l, leaf_r = HD.trap_stem()
        s.blit(stem, (cx - stem.get_width() // 2, cy),
               (0, 0, stem.get_width(), max(0, lip - cy + 8)))
        s.blit(leaf_l, (cx - leaf_l.get_width() + 3, cy + 12))
        s.blit(leaf_r, (cx - 3, cy + 17))
        chomp = (math.sin(now * 11 + e.home_x) + 1) / 2
        head = HD.trap_head(chomp)
        s.blit(head, (cx + sway - head.get_width() // 2, cy - head.get_height() // 2))
        s.set_clip(None)

    def draw_octopus(self, e, r, ox, now):
        """Arms trailing while it drifts, gathered to a point while it jets."""
        spr = HC.octopus(e.oct_state == "pulse" or e.dying > 0)
        if e.dying > 0:
            spr = spr.copy()
            spr.set_alpha(int(255 * e.dying / 0.25))
        elif e.oct_state == "drift":
            glow = pygame.Surface((56, 52), pygame.SRCALPHA)
            pygame.draw.ellipse(glow, (150, 74, 176, 40), (0, 0, 56, 52))
            self.screen.blit(glow, (r.centerx - ox - 28, r.centery + HUD_H - 26))
        self.screen.blit(spr, (r.centerx - ox - spr.get_width() // 2, r.centery + HUD_H - 16))

    def draw_inks(self, ox, now):
        """Over everything, the hero included: ink is for not seeing."""
        for ink in self.inks:
            sc, a = ink.scale(now), ink.alpha(now)
            if a <= 0:
                continue
            cx = int(ink.x - ox)
            cy = int(ink.y + HUD_H - 12 * (now - ink.born))     # it drifts up
            if cx < -160 or cx > WIDTH + 160:
                continue
            surf = pygame.Surface((300, 240), pygame.SRCALPHA)
            for bx, by, r in ink.blobs:
                pygame.draw.circle(surf, (8, 6, 18, a), (150 + int(bx * sc),
                                   120 + int(by * sc)), int(r * sc))
            self.screen.blit(surf, (cx - 150, cy - 120))

    def draw_skeleton(self, e, r, ox, now):
        """Walking, a heap of bones, or a heap about to stand up (it rattles)."""
        if e.dying > 0 or e.collapsed:
            spr = HC.bones()
            shake = 0
            if e.collapsed and e.rise_at - now < SKELETON_RATTLE:
                shake = (-2, 2)[int(now * 24) % 2]
            if e.dying > 0:                      # burned: the heap sinks away
                spr = spr.copy()
                spr.set_alpha(int(255 * e.dying / 0.25))
            self.screen.blit(spr, (r.centerx - ox - spr.get_width() // 2 + shake,
                                   r.bottom + HUD_H - spr.get_height()))
            return
        sh = HD.shadow(r.w + 4)
        self.screen.blit(sh, (r.centerx - ox - sh.get_width() // 2,
                              r.bottom + HUD_H - sh.get_height() // 2 - 1))
        spr = HC.skeleton(int(e.x / 9), e.vx > 0)
        self.screen.blit(spr, (r.centerx - ox - spr.get_width() // 2,
                               r.bottom + HUD_H - spr.get_height()))

    def draw_entities(self, ox, now):
        s = self.screen
        for it in self.items:
            r = it.rect()
            spr = HD.mushroom(it.kind)
            s.blit(spr, (r.centerx - ox - spr.get_width() // 2,
                         r.bottom + HUD_H - spr.get_height()))
            if it.kind == "gold" and int(now * 6) % 3 == 0:     # a glint
                gx, gy = r.x - ox + 6 + int(now * 40) % 18, r.y + HUD_H + 4
                pygame.draw.line(s, (255, 255, 230), (gx - 3, gy), (gx + 3, gy))
                pygame.draw.line(s, (255, 255, 230), (gx, gy - 3), (gx, gy + 3))
        for e in self.enemies:
            r = e.rect()
            # The boss is drawn well past his hitbox, so he gets a wider margin
            # or he pops in and out at the screen edge.
            margin = MK_W * MK_SCALE if e.kind in BOSSES else 40
            if r.right - ox < -margin or r.left - ox > WIDTH + margin:
                continue
            if e.kind in BOSSES:
                self.draw_boss(e, ox, now)           # he flashes out, not flattens
                continue
            if e.kind == "skeleton":
                self.draw_skeleton(e, r, ox, now)
                continue
            if e.kind == "piranha":
                self.draw_piranha(e, ox, now)
                continue
            if e.kind == "octopus":
                self.draw_octopus(e, r, ox, now)
                continue
            if e.kind == "bat":
                self.draw_bat(e, r, ox, now)
                continue
            if e.kind == "smasher":
                self.draw_smasher(e, r, ox, now)
                continue
            if e.kind == "goomba":
                self.draw_acorn(e, r, ox, now)
                continue
            if e.is_platform:
                pr = e.platform_rect()
                lift = HC.lift(max(1, pr.w // TILE),
                               stone=HD.STYLE.get(self.level.theme) == "rock")
                s.blit(lift, (pr.x - ox, pr.y + HUD_H))
                continue
            if e.kind == "firebar":
                # Light first (it adds up along the bar), then the balls of fire.
                pts = [(int(px - ox), int(py + HUD_H)) for px, py in e.firebar_points()]
                for cx, cy in pts:
                    halo = HD.glow(22, (120, 52, 8))
                    s.blit(halo, (cx - 22, cy - 22), special_flags=pygame.BLEND_RGB_ADD)
                for i, (cx, cy) in enumerate(pts):
                    ball = HD.fireball(9 if i < e.length - 1 else 7)
                    s.blit(ball, (cx - ball.get_width() // 2, cy - ball.get_height() // 2))
                continue
            if e.kind == "podoboo":
                if e.submerged:
                    continue
                cx, cy = r.centerx - ox, r.centery + HUD_H
                halo = HD.glow(32, (170, 66, 10))
                s.blit(halo, (cx - 32, cy - 32), special_flags=pygame.BLEND_RGB_ADD)
                fish = HC.magma_fish(e.vy < 0)
                s.blit(fish, (cx - fish.get_width() // 2, cy - fish.get_height() // 2))
                continue
            if e.kind == "cannon":
                continue                        # drawn as a tile, not a sprite
            if e.kind == "bullet":
                cx, cy = r.centerx - ox, r.centery + HUD_H
                back = -1 if e.vx > 0 else 1    # smoke streams out behind it
                for k in range(3):
                    puff = HC.smoke_puff(170 - k * 55)
                    s.blit(puff, (cx + back * (15 + k * 11) - 10,
                                  int(cy - 10 - k * 2 + math.sin(now * 9 + k) * 1.5)))
                ball = HC.cannonball()
                s.blit(ball, (cx - ball.get_width() // 2, cy - ball.get_height() // 2))
                continue
            self.draw_critter(e, r, ox, now)

        for hm in self.hammers:
            hx, hy = int(hm.x - ox), int(hm.y + HUD_H)
            if hm.quake:                       # a low rolling crest of rubble
                for dx, r in ((-12, 6), (0, 9), (12, 6)):
                    pygame.draw.circle(s, (150, 130, 110), (hx + dx, hy + 4 - r // 2), r)
                pygame.draw.ellipse(s, (255, 214, 110), (hx - 18, hy + 2, 36, 7))
                pygame.draw.line(s, (90, 70, 60), (hx - 20, hy + 9),
                                 (hx + 20, hy + 9), 2)
                continue
            if hm.flat:                        # a boss's jet of fire, glowing
                halo = HD.glow(30, (170, 70, 12))
                s.blit(halo, (hx - 30, hy - 30), special_flags=pygame.BLEND_RGB_ADD)
                back = -1 if hm.vx > 0 else 1
                for k, rr in ((2, 5), (1, 7), (0, 9)):
                    ball = HD.fireball(rr)
                    s.blit(ball, (hx + back * k * 9 - ball.get_width() // 2,
                                  hy - ball.get_height() // 2))
                continue
            nut = HC.nut(hm.spin)               # a squirrel's acorn, spinning
            s.blit(nut, (hx - nut.get_width() // 2, hy - nut.get_height() // 2))

        for f in self.fireballs:
            fx, fy = int(f.x - ox), int(f.y + HUD_H)
            # A warm halo first (light adds up), then the ball itself. Under a
            # fire mushroom it burns hotter: redder, with a white core.
            halo = HD.glow(f.R * 3, (150, 70, 10) if not f.blaze else (170, 40, 20))
            s.blit(halo, (fx - halo.get_width() // 2, fy - halo.get_height() // 2),
                   special_flags=pygame.BLEND_RGB_ADD)
            ball = HD.fireball(f.R, f.blaze)
            s.blit(ball, (fx - ball.get_width() // 2, fy - ball.get_height() // 2))

        h = self.hero
        if now < h.invuln_until and int(now * 20) % 2 == 0:
            return                          # flicker while invulnerable
        r = h.rect()
        if h.grounded:
            sh = HD.shadow(r.w + 10)
            s.blit(sh, (r.centerx - ox - sh.get_width() // 2,
                        r.bottom + HUD_H - sh.get_height() // 2 - 1))
        spr = HD.hero(h.big, *self.hero_pose(h, now), left=h.facing < 0)
        # Powers show on the hero: a gold shimmer, a red-orange flicker for fire,
        # or a teal tint for spring. All flicker for their last couple of
        # seconds, so running out is never a surprise.
        for until, tint, shimmer in ((h.gold_until, (150, 110, 0), True),
                                     (h.fire_until, (110, 30, 0), True),
                                     (h.spring_until, (0, 60, 70), False)):
            left = until - now
            if left > 0 and (left > POWER_WARN or int(now * 8) % 2 == 0):
                if shimmer:
                    k = 0.6 + 0.4 * math.sin(now * 14)
                    tint = tuple(int(v * k) for v in tint)
                spr = spr.copy()
                spr.fill(tint, special_flags=pygame.BLEND_RGB_ADD)
                break
        self.draw_wings(s, r, ox, now)          # behind him, so under the sprite
        s.blit(spr, (r.centerx - ox - spr.get_width() // 2,
                     r.bottom + HUD_H - spr.get_height()))

    def hero_pose(self, h, now):
        """Which frame of the hero to show: (pose, frame index)."""
        if h.ducking:
            return "duck", 0
        if not h.grounded:
            if self.in_water():
                return "swim", int(now * 4) % 2
            return ("jump" if h.vy < 0 else "fall"), 0
        if abs(h.vx) > 0.2:
            # walk_phase runs at 2*pi per stride pair; 0.6 of it reads as a
            # natural cadence at walking speed and a scamper when running.
            k = h.walk_phase * 0.6 / (2 * math.pi)
            return "walk", int(k * HD.WALK_FRAMES) % HD.WALK_FRAMES
        return "idle", 0

    def draw_critter(self, e, r, ox, now):
        """Snails, pill bugs, burrs, the crow, squirrels and fish (hd_creatures)."""
        s = self.screen
        k, right = e.kind, e.vx > 0
        step = int(abs(e.x) / 7)             # walkers step as they go
        rolling = abs(e.vx) > 0.1
        grounded = True
        if k == "koopa":
            spr = HC.snail_shell(step if rolling else 0) if e.shell else HC.snail(step, right)
        elif k == "para":
            spr, grounded = HC.winged_snail(int(now * 9) % 2, right), False
        elif k == "buzzy":
            spr = HC.rolled_bug(step if rolling else 0) if e.shell else HC.pillbug(step, right)
        elif k == "spiny":
            spr = HC.burr(step, right)
        elif k == "lakitu":
            spr, grounded = HC.crow(int(now * 8) % 3, self.hero.x > e.x), False
        elif k == "hammer":
            # It raises the acorn just before each throw: a tell you can learn.
            spr = HC.squirrel(1 if e.timer - now < 0.45 else 0, self.hero.x > e.x)
        elif k == "cheep":
            spr, grounded = HC.reef_fish(int(now * 8) % 3, right), False
        elif k == "leaper":
            spr, grounded = HC.flying_fish(int(now * 10) % 2, e.vy), False
        else:
            spr = self.spr.get(k, self.spr["goomba"])
        if e.dying > 0:                      # squashed flat and fading away
            t = max(0.0, min(1.0, e.dying / 0.25))
            spr = pygame.transform.smoothscale(
                spr, (spr.get_width(), max(4, int(spr.get_height() * (0.35 + 0.65 * t)))))
            spr.set_alpha(int(255 * t))
        elif grounded:
            sh = HD.shadow(r.w + 6)
            s.blit(sh, (r.centerx - ox - sh.get_width() // 2,
                        r.bottom + HUD_H - sh.get_height() // 2 - 1))
        y = (r.bottom + HUD_H - spr.get_height() if grounded
             else r.centery + HUD_H - spr.get_height() // 2)
        s.blit(spr, (r.centerx - ox - spr.get_width() // 2, y))

    def draw_smasher(self, e, r, ox, now):
        """Chains up to the sky (or the cave roof), its shadow on the floor where it
        will land, and the stone itself: calm, wide-eyed and shaking, or furious."""
        s = self.screen
        st = e.sm_state
        if e.floor_y is not None:             # the shadow darkens as it comes down
            k = 1.0 - min(1.0, (e.floor_y - r.bottom) / max(1.0, e.floor_y - e.home_y))
            sh = HD.shadow(int(r.w * (0.75 + 0.35 * k))).copy()
            sh.set_alpha(int(110 + 145 * k))
            s.blit(sh, (r.centerx - ox - sh.get_width() // 2,
                        int(e.floor_y) + HUD_H - sh.get_height() // 2 - 1))
        jit = (int(now * 40) % 3 - 1) * 2 if st == "shake" else 0
        link = HC.chain()
        roof = (2 * TILE if self.level.data.get("ceiling") else 0) + HUD_H
        for cx in (r.left + 14, r.right - 14):
            y = r.top + HUD_H + 2
            while y > roof:
                y -= link.get_height() - 2
                s.blit(link, (cx - ox - link.get_width() // 2 + jit, y))
        face = {"shake": "alert", "fall": "angry", "land": "angry"}.get(st, "calm")
        spr = HC.smasher(face)
        s.blit(spr, (r.centerx - ox - spr.get_width() // 2 + jit, r.bottom + HUD_H - 78))

    def draw_bat(self, e, r, ox, now):
        """A cinder bat: hanging, waking (frantic), or swooping with an ember glow."""
        s = self.screen
        if e.bat_state == "hang":
            spr = HC.bat("hang")
        else:
            rate = 22 if e.bat_state == "wake" else 12   # frantic when waking
            spr = HC.bat("up" if int(now * rate) % 2 else "down")
        jit = (int(now * 30) % 3 - 1) if e.bat_state == "wake" else 0
        if e.dying > 0:
            spr = spr.copy()
            spr.set_alpha(int(255 * max(0.0, e.dying) / 0.25))
        elif e.bat_state != "hang":              # an ember glow, so you see it come
            halo = HD.glow(30, (110, 44, 10))
            s.blit(halo, (r.centerx - ox - 30, r.centery + HUD_H - 30),
                   special_flags=pygame.BLEND_RGB_ADD)
        if e.bat_state == "hang":
            s.blit(spr, (r.centerx - ox - spr.get_width() // 2 + jit, r.y + HUD_H - 6))
        else:
            s.blit(spr, (r.centerx - ox - spr.get_width() // 2 + jit,
                         r.centery + HUD_H - spr.get_height() // 2))

    def draw_acorn(self, e, r, ox, now):
        """The stompable walker: a grumpy acorn. Flattened when stomped."""
        s = self.screen
        if e.dying > 0:
            spr = HD.acorn(0, squashed=True).copy()
            spr.set_alpha(int(255 * min(1.0, e.dying / 0.25)))
        else:
            sh = HD.shadow(r.w + 6)
            s.blit(sh, (r.centerx - ox - sh.get_width() // 2,
                        r.bottom + HUD_H - sh.get_height() // 2 - 1))
            spr = HD.acorn(int(e.x / 7), right=e.vx > 0)
        s.blit(spr, (r.centerx - ox - spr.get_width() // 2,
                     r.bottom + HUD_H - spr.get_height()))

    def draw_wings(self, s, r, ox, now):
        """The spring mushroom's wings: three feathers fanned from the back
        shoulder. They beat fast while Mario is in the air, rise a little harder
        when he is going up, and rest folded on the ground. Purely visual."""
        h = self.hero
        left = h.spring_until - now
        if left <= 0 or not (left > POWER_WARN or int(now * 8) % 2 == 0):
            return False
        grow = min(1.0, (now - (h.spring_until - SPRING_TIME)) / 0.3)   # sprout
        back = -h.facing
        sx = r.centerx - ox + back * r.w * 0.2
        sy = r.top + HUD_H + h.height * 0.32
        if h.grounded:
            lift = 28 + 6 * math.sin(now * 3)                  # folded, breathing
        else:
            beat = math.sin(now * (26 if h.vy < 0 else 18))
            lift = 52 + 42 * beat
        for i, length in enumerate((40, 34, 27)):
            ang = math.radians(lift - i * 24)
            ln = length * grow
            tip = (sx + back * math.cos(ang) * ln, sy - math.sin(ang) * ln)
            # A feather is a thin kite: the shoulder, two sides, the tip.
            nx, ny = -math.sin(ang) * back, -math.cos(ang)
            mid = (sx + (tip[0] - sx) * 0.55, sy + (tip[1] - sy) * 0.55)
            w = 7 * grow
            pts = [(sx, sy), (mid[0] + nx * w, mid[1] + ny * w), tip,
                   (mid[0] - nx * w, mid[1] - ny * w)]
            pygame.draw.polygon(s, C_WING, pts)
            pygame.draw.polygon(s, C_WING_EDGE, pts, 2)
        return True

    def draw_steer_bar(self, snap, x, y, w=240, h=18):
        bar = pygame.Rect(x, y, w, h)
        pygame.draw.rect(self.screen, (12, 14, 22), bar, border_radius=3)
        cx = bar.centerx
        dz = int(w * 0.5 * STEER_DEADZONE)
        pygame.draw.rect(self.screen, (30, 36, 52), (cx - dz, bar.top, dz * 2, h))
        for sign in (-1, 1):
            rx = cx + sign * int(w * 0.5 * RUN_THRESHOLD)
            pygame.draw.line(self.screen, (150, 130, 60), (rx, bar.top), (rx, bar.bottom))
        pygame.draw.line(self.screen, (140, 150, 170), (cx, bar.top), (cx, bar.bottom))
        val = snap["analog"] if snap else 0.0
        if abs(val) > 0.001:
            fw = int(abs(val) * w * 0.5)
            pygame.draw.rect(self.screen, C_ROLE_MOVE,
                             (cx if val > 0 else cx - fw, bar.top + 3, fw, h - 6),
                             border_radius=2)
        pygame.draw.rect(self.screen, (70, 80, 100), bar, 1, border_radius=3)

    def draw_hud(self, snap, now):
        pygame.draw.rect(self.screen, C_HUD_BG, (0, 0, WIDTH, HUD_H))
        elapsed = int(now - self.level_start)
        label = self.level.name if self.in_bonus else \
            f"{self.world}-{self.level_no}"
        x = 18
        for key, txt in (("SCORE", f"SCORE {self.score:06d}"),
                         ("COINS", f"COINS {self.coins_taken:02d}"),
                         ("LIVES", f"LIVES {max(0, self.lives)}"),
                         ("WORLD", f"WORLD {label}"), ("TIME", f"TIME {elapsed:3d}")):
            # A counter that just went up swells and flashes for a moment.
            k = self.fx.pulse_k(key, now)
            col = C_1UP if key == "LIVES" else C_COIN
            surf = self.font.render(txt, True, C_TEXT if k <= 0 else col)
            w, hgt = surf.get_size()
            if k > 0:
                sc = 1 + 0.16 * math.sin(math.pi * k)
                big = pygame.transform.smoothscale(surf, (int(w * sc), int(hgt * sc)))
                self.screen.blit(big, (x + w // 2 - big.get_width() // 2,
                                       12 + hgt // 2 - big.get_height() // 2))
            else:
                self.screen.blit(surf, (x, 12))
            x += w + 26
        # Gems found, then running powers, on a second line under the score.
        x = 18
        if self.gems_total:
            label = self.small.render("GEMS", True, (255, 150, 120))
            self.screen.blit(label, (x, 40))
            x += label.get_width() + 8
            for i in range(self.gems_total):
                cx, cy = x + 6, 49
                pts = [(cx, cy - 7), (cx + 6, cy), (cx, cy + 7), (cx - 6, cy)]
                if i < len(self.gems_found):
                    pygame.draw.polygon(self.screen, (230, 50, 50), pts)
                pygame.draw.polygon(self.screen, (255, 150, 120), pts, 1)
                x += 16
            x += 18
        h = self.hero
        for name, until, col in (("SPRING", h.spring_until, (90, 220, 235)),
                                 ("GOLD", h.gold_until, (255, 205, 60)),
                                 ("FIRE", h.fire_until, (255, 120, 60))):
            left = until - now
            if left <= 0:
                continue
            surf = self.small.render(f"{name} {left:4.1f}s", True, col)
            self.screen.blit(surf, (x, 40))
            x += surf.get_width() + 22

        if self.tracker and snap:
            bx = WIDTH - CAM_PREVIEW[0] - 18
            roles = (("MOVE", "left", snap["steer_seen"], snap.get("steer_side"),
                      C_ROLE_MOVE),
                     ("FIRE", "right", snap["fire_seen"], snap.get("fire_side"),
                      C_ROLE_FIRE))
            for i, (label, want, seen, side, col) in enumerate(roles):
                y = 12 + i * 22
                # The role's own colour always; dimmed when that hand is not in
                # frame, so presence reads without the colour changing meaning.
                shown = col if seen else tuple(c // 3 for c in col)
                pygame.draw.circle(self.screen, shown, (bx - 104, y + 8), 6)
                text = f"{label} {want} hand" if seen else f"{label} -- no hand"
                self.screen.blit(self.small.render(text, True, shown),
                                 (bx - 92, y))
                # If detection disagrees with the hand this role is meant to be,
                # say so plainly and name the fix.
                if seen and side and side != want:
                    warn = self.small.render("press H", True, (255, 90, 90))
                    self.screen.blit(warn, (bx - 92 + 132, y))
            self.draw_steer_bar(snap, bx - 100, 44)
            if snap["frame"] is not None:
                surf = self.tracker_surface(snap)
                self.screen.blit(surf, (bx, HEIGHT - CAM_PREVIEW[1] - 12))
                pygame.draw.rect(self.screen, (40, 48, 68),
                                 (bx, HEIGHT - CAM_PREVIEW[1] - 12,
                                  CAM_PREVIEW[0], CAM_PREVIEW[1]), 1)
        elif not self.tracker:
            s = self.small.render(
                "keyboard: arrows, shift=run, space=jump, X=fire, down=duck/pipe",
                True, (150, 160, 180))
            self.screen.blit(s, (WIDTH - s.get_width() - 18, 22))

    def tracker_surface(self, snap):
        """The camera preview, rebuilt only when the camera has a new frame.

        The camera delivers 30 frames a second and the game draws 60, so
        converting on every draw did each frame's work twice. Shrinking in OpenCV
        first and handing pygame BGR directly is also several times cheaper than
        converting the full frame and smoothscaling it down.
        """
        if snap["seq"] != self._preview_seq:
            import cv2
            small = cv2.resize(snap["frame"], CAM_PREVIEW, interpolation=cv2.INTER_AREA)
            self._preview = pygame.image.frombuffer(small.tobytes(), CAM_PREVIEW, "BGR")
            self._preview_seq = snap["seq"]
        return self._preview

    def draw_victory(self, now):
        """The end of the game deserves more than a line of text.

        Sparks, a trophy, a rainbow title and the run's numbers. What was here
        before named the wrong number of worlds -- left over from when there were
        only two, and by the end simply untrue.
        """
        t = now - self.state_until + 8.0                # seconds since the win
        veil = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        veil.fill((6, 4, 26, 232))
        self.screen.blit(veil, (0, 0))

        if not hasattr(self, "_sparks"):
            self._sparks = [_Spark(i) for i in range(VICTORY_SPARKS)]
        for sp in self._sparks:
            sp.draw(self.screen, t)

        cx = WIDTH // 2
        # Sunburst behind the trophy.
        for k in range(16):
            a = t * 0.6 + k * math.pi / 8
            x2 = cx + math.cos(a) * 300
            y2 = 250 + math.sin(a) * 300
            pygame.draw.line(self.screen, (44, 34, 90), (cx, 250), (int(x2), int(y2)), 12)

        # Trophy.
        bob = int(math.sin(t * 2) * 6)
        base = 300 + bob
        pygame.draw.rect(self.screen, (196, 150, 40), (cx - 46, base - 70, 92, 60),
                         border_radius=10)
        pygame.draw.rect(self.screen, (250, 214, 90), (cx - 38, base - 64, 76, 46),
                         border_radius=8)
        for side in (-1, 1):
            pygame.draw.arc(self.screen, (196, 150, 40),
                            (cx + side * 60 - 22, base - 66, 44, 44),
                            -1.4 if side > 0 else 1.7, 1.7 if side > 0 else 4.5, 7)
        pygame.draw.rect(self.screen, (196, 150, 40), (cx - 12, base - 12, 24, 22))
        pygame.draw.rect(self.screen, (150, 110, 26), (cx - 40, base + 8, 80, 16),
                         border_radius=5)
        star = 0.6 + 0.4 * math.sin(t * 5)
        pygame.draw.circle(self.screen, (255, int(240 * star), 160), (cx, base - 42), 10)

        # Title, letter by letter in shifting colours.
        title = "YOU SAVED THE KINGDOM!"
        widths = [self.big_font.size(ch)[0] for ch in title]
        x = cx - sum(widths) // 2
        for i, ch in enumerate(title):
            wob = int(math.sin(t * 4 + i * 0.4) * 7)
            col = (int(180 + 75 * math.sin(t * 2 + i * 0.5)),
                   int(180 + 75 * math.sin(t * 2 + i * 0.5 + 2.1)),
                   int(180 + 75 * math.sin(t * 2 + i * 0.5 + 4.2)))
            self.screen.blit(self.big_font.render(ch, True, col),
                             (x, 390 + wob))
            x += widths[i]

        sub = self.font.render("all 8 worlds, 32 levels", True, (200, 210, 240))
        self.screen.blit(sub, (cx - sub.get_width() // 2, 452))

        elapsed = int(now - self.run_start) if hasattr(self, "run_start") else 0
        stats = [f"SCORE  {self.score:06d}", f"COINS  {self.coins_taken}",
                 f"LIVES LEFT  {max(0, self.lives)}",
                 f"TIME  {elapsed // 60}:{elapsed % 60:02d}"]
        y = 500
        for line in stats:
            surf = self.font.render(line, True, C_COIN)
            self.screen.blit(surf, (cx - surf.get_width() // 2, y))
            y += 30
        hint = self.small.render("R to play again    Esc to quit", True, (170, 180, 210))
        self.screen.blit(hint, (cx - hint.get_width() // 2, y + 12))

    def draw_title_card(self, now):
        """'WORLD 6-2 / THE FROSTPEAK HIGHLANDS', fading out as the level starts."""
        name = WORLD_NAMES.get(self.world)
        if not name or self.in_bonus or self.title_at is None or self.state != "play":
            return
        t = now - self.title_at
        if t >= TITLE_CARD_SECS:
            return
        fade = clamp(min(t / 0.25, (TITLE_CARD_SECS - t) / 0.6), 0.0, 1.0)
        box = pygame.Rect(0, HUD_H + 150, WIDTH, 130)
        band = pygame.Surface(box.size, pygame.SRCALPHA)
        band.fill((8, 8, 14, int(170 * fade)))
        self.screen.blit(band, box.topleft)
        for text, font, col, dy in ((f"WORLD {self.world}-{self.level_no}",
                                     self.big_font, C_COIN, 22),
                                    (name, self.font, C_TEXT, 84)):
            surf = font.render(text, True, col)
            surf.set_alpha(int(255 * fade))
            self.screen.blit(surf, (WIDTH // 2 - surf.get_width() // 2, box.y + dy))

    def draw_boss_bar(self, now):
        """Name the boss as you walk into its arena, then keep a big health bar
        up for the fight."""
        h = self.hero
        boss = next((e for e in self.enemies if e.kind in BOSSES and e.alive
                     and e.dying <= 0 and abs(e.x - h.x) < 11 * TILE), None)
        if boss is None or self.state != "play":
            return
        spec = BOSSES[boss.kind]
        if getattr(boss, "intro_at", None) is None:
            boss.intro_at = now
        t = now - boss.intro_at
        if t < 2.2:                                   # the entrance banner
            fade = clamp(min(t / 0.25, (2.2 - t) / 0.5), 0.0, 1.0)
            name = self.big_font.render(spec["name"], True, (255, 170, 90))
            name.set_alpha(int(255 * fade))
            self.screen.blit(name, (WIDTH // 2 - name.get_width() // 2, HUD_H + 150))
            hint = {"breath": "jump the fire -- burn him down",
                    "double": "he breathes twice -- jump twice",
                    "quake": "his slams shake the floor -- jump the shockwave"}
            sub = self.font.render(f"{spec['hp']} fireballs.  {hint[spec['attack']]}",
                                   True, C_TEXT)
            sub.set_alpha(int(255 * fade))
            self.screen.blit(sub, (WIDTH // 2 - sub.get_width() // 2, HUD_H + 206))
        bw = 420
        x0, y0 = WIDTH // 2 - bw // 2, HUD_H + 54     # below the toast line
        label = self.small.render(spec["name"], True, (255, 200, 160))
        self.screen.blit(label, (WIDTH // 2 - label.get_width() // 2, y0))
        pygame.draw.rect(self.screen, (40, 14, 14), (x0, y0 + 20, bw, 12))
        pygame.draw.rect(self.screen, (230, 70, 40),
                         (x0, y0 + 20, round(bw * max(0, boss.hp) / boss.max_hp), 12))
        for i in range(1, boss.max_hp):               # one notch per fireball
            nx = x0 + bw * i // boss.max_hp
            pygame.draw.line(self.screen, (40, 14, 14), (nx, y0 + 20), (nx, y0 + 31), 2)
        pygame.draw.rect(self.screen, (255, 200, 160), (x0, y0 + 20, bw, 12), 1)

    def draw_overlays(self, now):
        self.draw_title_card(now)
        self.draw_boss_bar(now)
        if self.toast and now < self.toast_until:
            s = self.font.render(self.toast, True, (255, 255, 255))
            self.screen.blit(s, (WIDTH // 2 - s.get_width() // 2, HUD_H + 20))
        banner = None
        if self.state == "won":
            last = (self.world, self.level_no) == (len(LV.WORLDS),
                                                   len(LV.WORLDS[-1]))
            nxt = "" if last else "next level..."
            sub = nxt or "R to restart"
            if self.gems_total:
                sub = f"ember gems {len(self.gems_found)}/{self.gems_total}     {sub}"
            banner = (f"{self.level.name} CLEAR!", sub)
        elif self.state == "complete":
            self.draw_victory(now)
            return
        elif self.state == "gameover":
            banner = ("GAME OVER", "R to try again")
        if banner:
            box = pygame.Rect(WIDTH // 2 - 320, HEIGHT // 2 - 90, 640, 160)
            won = self.state == "won"
            t = now - self.won_at
            if won and t < 0.5:
                # Drop in from above and settle with a little overshoot.
                k = t / 0.5
                ease = 1 + 2.7 * (k - 1) ** 3 + 1.7 * (k - 1) ** 2
                box.y = int(-box.h + (box.y + box.h) * ease)
            shade = pygame.Surface(box.size, pygame.SRCALPHA)
            shade.fill((10, 12, 20, 220))
            self.screen.blit(shade, box.topleft)
            pygame.draw.rect(self.screen, (90, 110, 150), box, 2)
            col = C_COIN
            if won:                               # the title shimmers gold to white
                g = 0.5 + 0.5 * math.sin(t * 7)
                col = tuple(int(a + (255 - a) * g * 0.6) for a in C_COIN)
            title = self.big_font.render(banner[0], True, col)
            if won:
                sc = 1 + 0.05 * math.sin(t * 6)
                title = pygame.transform.smoothscale(
                    title, (int(title.get_width() * sc), int(title.get_height() * sc)))
            ty = box.y + 50 - title.get_height() // 2
            self.screen.blit(title, (box.centerx - title.get_width() // 2, ty))
            if won:                               # two glints circling the title
                for i in (0, 1):
                    a = t * 3 + i * math.pi
                    gx = box.centerx + int(math.cos(a) * (title.get_width() / 2 + 26))
                    gy = box.y + 50 + int(math.sin(a) * 26)
                    r = 6 + int(3 * math.sin(t * 10 + i))
                    pygame.draw.line(self.screen, C_SPARK, (gx - r, gy), (gx + r, gy), 2)
                    pygame.draw.line(self.screen, C_SPARK, (gx, gy - r), (gx, gy + r), 2)
            s = self.small.render(banner[1], True, C_TEXT)
            self.screen.blit(s, (box.centerx - s.get_width() // 2, box.y + 96))


VICTORY_SPARKS = 90


class _Spark:
    """One drifting spark on the victory screen. Positions are derived from an
    index rather than random numbers, so the celebration is identical every time
    and the whole file stays reproducible for tests."""

    def __init__(self, i):
        self.i = i
        self.x = (i * 137) % WIDTH
        self.base_y = (i * 71) % HEIGHT
        self.speed = 18 + (i % 7) * 9
        self.size = 2 + (i % 4)
        self.hue = i % 4

    COLORS = ((255, 226, 120), (255, 255, 255), (255, 170, 90), (170, 230, 255))

    def draw(self, screen, t):
        y = int((self.base_y - t * self.speed) % (HEIGHT + 40)) - 20
        # Clamped: 0.45 + 0.55*sin dips just below zero, and a negative colour
        # component is a hard ValueError out of pygame rather than a dim spark.
        twinkle = clamp(0.45 + 0.55 * math.sin(t * 3 + self.i), 0.05, 1.0)
        col = tuple(int(clamp(c * twinkle, 0, 255)) for c in self.COLORS[self.hue])
        r = max(1, int(self.size * (0.6 + 0.4 * twinkle)))
        pygame.draw.circle(screen, col, (self.x, y), r)
        if self.size >= 4:                       # the big ones get a cross-glint
            pygame.draw.line(screen, col, (self.x - r * 3, y), (self.x + r * 3, y))
            pygame.draw.line(screen, col, (self.x, y - r * 3), (self.x, y + r * 3))


def _hero_arg(text):
    try:
        return HD.hero_look(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(str(err)) from None


def parse_args(argv):
    p = argparse.ArgumentParser(description="Gesture-controlled platformer.")
    p.add_argument("--world", type=int, default=1, help="world number (1-4)")
    p.add_argument("--level", type=int, default=1, help="level number (1-4)")
    p.add_argument("--hero", type=_hero_arg, default=None, metavar="N",
                   help="Aiden's outfit, by number or name: " + ", ".join(
                       f"{i} {name}" + (" (default)" if name == HD.HERO_LOOK else "")
                       for i, name in enumerate(HD.HERO_LOOKS, 1)))
    p.add_argument("--no-camera", action="store_true",
                   help="keyboard only; useful for testing the game itself")
    p.add_argument("--camera", type=int, default=0, metavar="N",
                   help="camera device index (default 0)")
    p.add_argument("--steer-zone", nargs=2, type=float, metavar=("LO", "HI"),
                   help="steering band as fractions of frame width "
                        "(default %.2f %.2f)" % STEER_ZONE_DEFAULT)
    p.add_argument("--swap-hands", action="store_true",
                   help="flip left/right hand detection (or press H while playing)")
    p.add_argument("--log", nargs="?", const="auto", default=None, metavar="PATH",
                   help="write a CSV of poses and events for analyse_log.py")
    p.add_argument("--fullscreen", action="store_true",
                   help="start in full screen (or press F while playing)")
    p.add_argument("--cpu-tracking", action="store_true",
                   help="run hand tracking on the CPU instead of the GPU")
    p.add_argument("--no-music", action="store_true",
                   help="start with the music off (or press M while playing)")
    return p.parse_args(argv)


if __name__ == "__main__":
    opts = parse_args(sys.argv[1:])
    path = opts.log
    if path == "auto":
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            time.strftime("play-log-%Y%m%d-%H%M%S.csv"))
    if opts.steer_zone:
        tracker_mod.STEER_ZONE = tuple(opts.steer_zone)
    if opts.cpu_tracking:
        tracker_mod.USE_GPU = False
    if opts.hero:                        # before Game() builds the hero's frames
        HD.HERO_LOOK = opts.hero
    game = Game(world=opts.world, level=opts.level,
                use_camera=not opts.no_camera, camera_id=opts.camera,
                log_path=path, fullscreen=opts.fullscreen,
                audio=not opts.no_music)
    if opts.swap_hands and game.tracker:
        game.tracker.swap_handedness = True
    game.run()
