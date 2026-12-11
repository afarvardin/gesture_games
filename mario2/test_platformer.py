"""Headless playability tests for every level in every world.

No camera, no display: SDL runs on the dummy driver and the game is driven by a
bot. The point is to prove every level is completable at the *weakest* jump the
gesture layer can produce, because a gap that needs a full-strength flick is a gap
that will feel broken at 50-80ms of input latency.
"""
import os, sys, math
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")      # the music must never actually play in a test
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pygame
import levels as LV
import platformer as P

FAIL = []
def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   {extra}" if extra else ""))
    if not cond:
        FAIL.append(name)

DT = 1.0 / P.FPS
ALL = [(w, l) for w in range(1, len(LV.WORLDS) + 1) for l in (1, 2, 3, 4)]


def new_game(world=1, level=1):
    return P.Game(world=world, level=level, use_camera=False)


def footing_below(level, x, from_y, depth_tiles=5):
    """Is there anything to land on under x, within a survivable fall?

    Probing only at the hero's own foot height is wrong whenever it is standing on
    something raised: the row it is on reads empty while the real floor below is
    solid, so the bot sees a phantom hole and jumps far too early.
    """
    for d in range(0, depth_tiles * P.TILE, 8):
        if level.solid_at(x, from_y + 6 + d):
            return True
        if level.deadly_at(x, from_y + 6 + d):
            return False          # lava is not footing
    return False


def autoplay(g, strength, run_flag, lookahead=14, max_seconds=140, t0=1000.0):
    """Run right; jump holes, walls and enemies; burn what is in the way."""
    now = t0
    g.level_start = now
    g.hero.last_ground_t = now
    airtime = 2 * (P.JUMP_MIN + (P.JUMP_MAX - P.JUMP_MIN) * strength) / P.GRAVITY
    deaths = 0
    # Once a jump is committed at walking speed it has to STAY at walking speed.
    # Choosing walk for the take-off and then reverting to run on the airborne
    # frames overshoots the landing by three tiles, straight into the pit the slow
    # jump was chosen to avoid.
    commit_walk = False
    for _ in range(int(max_seconds * P.FPS)):
        now += DT
        h = g.hero
        if h.grounded:
            commit_walk = False
        want_run = run_flag and not commit_walk
        water = g.in_water()
        # Bowser cannot be stomped and takes five fireballs. Charging him is running
        # into a wall that hits back, so hold at range and shoot -- and do it whether
        # or not we happen to be grounded, since arriving mid-jump skipped the check
        # entirely and walked straight into him.
        if g.state == "play" and any(
                e.alive and e.dying <= 0 and e.armoured and 0 < e.x - h.x < 6 * P.TILE
                for e in g.enemies):
            lives_before = g.lives
            g.throw(now)
            if any(hm.alive and hm.flat and -0.5 * P.TILE < hm.x - h.x < 5 * P.TILE
                   for hm in g.hammers):
                h.request_jump(strength, now)
            g.update(0.0, False, False, DT, now)
            if g.lives < lives_before:
                deaths += 1
            if g.state == "dead":
                now = g.state_until
                g.update(0.0, False, False, DT, now)
            elif g.state in ("won", "complete"):
                return {"outcome": "won", "t": now - t0, "deaths": deaths,
                        "score": g.score, "x": g.hero.x}
            elif g.state == "gameover":
                return {"outcome": "gameover", "t": now - t0, "deaths": deaths,
                        "x": g.hero.x}
            continue
        if g.state == "play" and (h.grounded or water):
            probe = h.x + h.W + lookahead
            hole = not footing_below(g.level, probe, h.y)
            wall = g.level.solid_at(h.x + h.W + 2, h.y - h.height * 0.5)
            # Not smashers: a stone is waited out, never jumped at (see below).
            ahead = [e for e in g.enemies
                     if e.alive and e.dying <= 0 and not e.harmless
                     and e.kind != "smasher"
                     and 0 < e.x - h.x < 220 and abs(e.y - h.y) < 70]
            if ahead:
                h.facing = 1
                g.throw(now)
            # A stomp-proof enemy (spiny) must be jumped OVER, not onto, so commit
            # to the jump from further out. A fire-proof one (buzzy) can only be
            # stomped, so close the distance first. Treating both the same is how
            # the bot kept landing on spines.
            # Only actual spinies: "anything not stompable" also caught airborne
            # podoboos and firebars, which made the bot commit early jumps straight
            # into lava and broke four levels that had been passing.
            spiky = [e for e in ahead if e.kind == "spiny"]
            # Bowser's fire flies flat at body height, so waiting for it just means
            # being hit standing still. It is jumped, like everything else he does.
            if any(hm.alive and hm.flat and 0 < hm.x - h.x < 4 * P.TILE
                   for hm in g.hammers):
                h.request_jump(strength, now)
            # Bowser cannot be stomped and takes five fireballs. Charging him is
            # just running into a wall that hits back: hold at range and shoot.
            # Not from `ahead`: he hops, so half the time he is outside the vertical
            # window that filters ordinary walkers, and the standoff never fired.
            boss = [e for e in g.enemies
                    if e.alive and e.dying <= 0 and e.armoured
                    and 0 < e.x - h.x < 6 * P.TILE]
            if boss:
                lives_before = g.lives
                g.throw(now)
                # Still have to dodge while shooting: standing still at range is how
                # the bot got torched by the fire it was supposed to be jumping.
                if any(hm.alive and hm.flat and -0.5 * P.TILE < hm.x - h.x < 5 * P.TILE
                       for hm in g.hammers):
                    h.request_jump(strength, now)
                g.update(0.0, False, False, DT, now)
                if g.lives < lives_before:
                    deaths += 1
                if g.state == "dead":
                    now = g.state_until
                    g.update(0.0, False, False, DT, now)
                elif g.state == "gameover":
                    return {"outcome": "gameover", "t": now - t0,
                            "deaths": deaths, "x": g.hero.x}
                continue
            close = [e for e in ahead if e.x - h.x < (150 if spiky else 80)]
            # About to step off a RAISED ledge: jump instead of walking off. A fall
            # from a shelf carries you four tiles at running speed, which is how the
            # bot kept sailing off a brick row straight into the pit past its end.
            on_ledge = (h.y < LV.FLOOR * P.TILE - 4
                        and not g.level.solid_at(h.x + h.W + 6, h.y + 6))
            if on_ledge:
                drop = max(P.TILE, LV.FLOOR * P.TILE - h.y)
                fall_frames = math.sqrt(2 * drop / P.GRAVITY)
                speed = P.RUN_SPEED if run_flag else P.WALK_SPEED
                if not footing_below(g.level, h.x + fall_frames * speed, h.y,
                                     depth_tiles=8):
                    h.request_jump(strength, now)
            # Timed hazards are dodged by waiting, which is what a player does and
            # what the bot has to model, or a castle level looks uncompletable when
            # it is merely a matter of rhythm.
            # Wait if a timed hazard ahead is airborne OR about to launch: a
            # podoboo that fires while you are mid-jump is not dodgeable, so a
            # player waits for the window and so must the bot.
            # Podoboos are dodged by waiting for the window. Leapers are NOT:
            # they come up through the bridge you are standing on, so stopping is
            # the one thing that guarantees getting hit. Keep moving past those.
            hazard = any(e.kind == "podoboo"
                         and 0 < e.x - h.x < 4 * P.TILE
                         and (e.vy != 0.0 or e.timer - now < 1.0)
                         for e in g.enemies)
            # A thrown hammer is dodged the same way: let it land, then move.
            hazard = hazard or any(hm.alive and not hm.flat
                                   and -1.5 * P.TILE < hm.x - h.x < 5 * P.TILE
                                   for hm in g.hammers)
            # A piranha plant is a timed hazard: do not go for its pipe while it is
            # out, or about to come out. Inside its shy distance it stays down, so
            # the wait only matters on the approach.
            for e in g.enemies:
                if e.kind == "piranha" and e.alive and e.dying <= 0:
                    to_pipe = (e.x + 36) - (h.x + h.W * 0.5)
                    if 0 < to_pipe < 3.2 * P.TILE and (
                            e.pl_phase != "down" or e.timer - now < 0.9):
                        hazard = True
            # A firebar is a timed hazard too: it sweeps a circle, so wait until the
            # arc is not across the way ahead rather than walking into a spoke.
            front = h.x + h.W + 8
            for e in g.enemies:
                if e.kind != "firebar":
                    continue
                for px, py in e.firebar_points():
                    if abs(px - front) < 1.6 * P.TILE and \
                            h.y - h.height - 12 < py < h.y + 12:
                        hazard = True
                        break
                if hazard:
                    break
            # A smasher drops when you come near, so bait it from outside its drop,
            # wait out the slam, and go under while it climbs back -- once it is
            # high enough to clear your head. Under it already, keep going.
            for e in g.enemies:
                if e.kind != "smasher" or not e.alive:
                    continue
                er = e.rect()
                if 0 < er.left - (h.x + h.W) < 4 * P.TILE:
                    clear = er.bottom < h.y - h.height - 10
                    if e.sm_state in ("shake", "fall", "land") or (
                            e.sm_state == "rise" and not clear):
                        hazard = True
            if hazard and not water:
                before_wait = g.lives
                g.update(0.0, False, False, DT, now)
                if g.lives < before_wait:
                    deaths += 1
                if g.state == "dead":
                    now = g.state_until
                    g.update(0.0, False, False, DT, now)
                elif g.state == "gameover":
                    return {"outcome": "gameover", "t": now - t0,
                            "deaths": deaths, "x": g.hero.x}
                continue
            # A maze fork has a high road: climb onto the shelf rather than walking
            # into the barrier that blocks the low one.
            for col, above_row in getattr(g.level, "gates", []):
                gap_tiles = (col * P.TILE - h.x) / P.TILE
                if 0 < gap_tiles < 16 and h.y > above_row * P.TILE:
                    h.request_jump(strength, now)
                    break
            if water:
                # Swimming: stroke often enough to stay off the floor hazards.
                if int(now * 6) % 2 == 0:
                    h.request_jump(strength, now, True)
            elif hole or wall or close:
                safe = [flag for speed, flag in ((P.RUN_SPEED, True),
                                                 (P.WALK_SPEED, False))
                        if footing_below(g.level, h.x + airtime * speed, h.y)]
                if safe:
                    want_run = (run_flag and True in safe) or (safe == [True])
                    commit_walk = not want_run
                    h.request_jump(strength, now)
                elif close:
                    want_run = False
        before = g.lives
        g.update(1.0, want_run, False, DT, now)
        if g.lives < before:
            deaths += 1
        if g.state in ("won", "complete"):
            return {"outcome": "won", "t": now - t0, "deaths": deaths,
                    "score": g.score, "x": g.hero.x}
        if g.state == "gameover":
            return {"outcome": "gameover", "t": now - t0, "deaths": deaths,
                    "x": g.hero.x}
        if g.state == "dead":
            now = g.state_until
            g.update(0.0, False, False, DT, now)
    return {"outcome": "timeout", "t": now - t0, "deaths": deaths, "x": g.hero.x}


print(f"\n[1] all {len(ALL)} levels build and validate")
for w, l in ALL:
    try:
        data = LV.load(w, l)
        ok = bool(data["rows"]) and data["end"] is not None
        check(f"{w}-{l} builds ({data['theme']}, {len(data['rows'][0])} tiles)", ok)
    except AssertionError as e:
        check(f"{w}-{l} builds", False, str(e)[:160])
for name in LV.BONUS:
    check(f"bonus room for {name} builds", LV.load_bonus(name) is not None)

print("\n[2] the worlds are actually different from each other")
sigs, themes, widths = {}, {}, {}
for w, l in ALL:
    d = LV.load(w, l)
    sigs[(w, l)] = "".join(d["rows"])
    themes[(w, l)] = d["theme"]
    widths[(w, l)] = len(d["rows"][0])
check("no two levels have identical layouts", len(set(sigs.values())) == len(sigs),
      f"{len(set(sigs.values()))} distinct of {len(sigs)}")
check("at least five themes are used", len(set(themes.values())) >= 5,
      str(sorted(set(themes.values()))))
check("levels differ in length", len(set(widths.values())) >= 3,
      str(sorted(set(widths.values()))))
tiles_used = set("".join(sigs.values()))
for want, label in ((LV.PIPE, "pipes"), (LV.QMUSH, "mushroom blocks"),
                    (LV.LAVA, "lava"), (LV.WATER, "water"),
                    (LV.BRIDGE, "bridges"), (LV.PIPE_IN, "enterable pipes"),
                    (LV.POLE, "flagpoles"), (LV.AXE, "axes"),
                    (LV.STONE, "stone"), (LV.COIN, "coins"),
                    (LV.VINE, "beanstalks")):
    check(f"the worlds contain {label}", want in tiles_used)

print("\n[3] jump arithmetic vs the widest gap in any level")
widest = 0
for w, l in ALL:
    d = LV.load(w, l)
    row = d["rows"][LV.FLOOR]
    run = None
    for c, ch in enumerate(row + "#"):
        if ch not in LV.SOLID and run is None:
            run = c
        elif ch in LV.SOLID and run is not None:
            widest = max(widest, c - run)
            run = None
weakest = P.JUMP_MIN + (P.JUMP_MAX - P.JUMP_MIN) * 0.45
airtime = 2 * weakest / P.GRAVITY
check("weakest jump clears the widest gap at a WALK",
      airtime * P.WALK_SPEED > widest * P.TILE * 1.15,
      f"reach {airtime*P.WALK_SPEED:.0f}px vs gap {widest*P.TILE}px "
      f"({airtime*P.WALK_SPEED/max(widest*P.TILE,1):.2f}x)")

print("\n[3b] the new worlds bring new things with them")
kinds = set()
for w, l in ALL:
    for _, _, k in LV.load(w, l)["enemies"]:
        kinds.add(k.split(":")[0])
for kind, label in (("para", "paratroopas"), ("buzzy", "buzzy beetles"),
                    ("hammer", "hammer bros"), ("firebar", "firebars"),
                    ("lift_v", "vertical lifts"), ("lift_h", "horizontal lifts"),
                    ("podoboo", "podoboos"), ("koopa", "koopas"),
                    ("cheep", "cheep-cheeps"), ("leaper", "leaping cheeps")):
    check(f"the game contains {label}", kind in kinds)
gates = sum(len(LV.load(w, l).get("gates", [])) for w, l in ALL)
check("the castles have maze forks", gates >= 3, f"{gates} fork(s)")
night = [f"{w}-{l}" for w, l in ALL if LV.load(w, l)["theme"] == LV.THEME_NIGHT]
check("World 3 is after dark", len(night) >= 3, str(night))

print("\n[4] a bot completes every level on the WEAKEST flick")
# Bullet Bills are dodged by jumping, so the bot has to treat one like a wall it
# cannot fight: fire does not stop them.
for w, l in ALL:
    for run_flag, label in ((False, "walking"), (True, "running")):
        g = new_game(w, l)
        res = autoplay(g, strength=0.45, run_flag=run_flag)
        check(f"{w}-{l} completed while {label}", res["outcome"] == "won",
              f"{res['outcome']} at x={res['x']:.0f}/{g.level.pw} "
              f"after {res['t']:.0f}s, deaths={res['deaths']}")

print("\n[4b] maze forks block the low road; nothing rewinds the player")
# The reported 8-4 bug: an invisible trigger teleported you backwards, and the high
# road was a shelf you walked UNDERNEATH -- so being sent back just meant walking
# under it again, for ever. A fork must be a wall you can see, never a rewind.
forked = [(w, l) for w, l in ALL if LV.load(w, l).get("gates")]
check("some levels have forks at all", forked, str(forked))
for w, l in forked:
    g = new_game(w, l)
    for col, above_row in g.level.gates:
        blocked = g.level.solid_at(col * P.TILE + P.TILE / 2,
                                   (LV.FLOOR - 1) * P.TILE + 4)
        open_above = not g.level.solid_at(col * P.TILE + P.TILE / 2,
                                          (above_row - 1) * P.TILE)
        check(f"{w}-{l}: the low road at col {col} is walled off", blocked)
        check(f"{w}-{l}: the high road over col {col} is clear", open_above)
    # And walking right must never yank the hero backwards.
    g.hero.x = float(g.level.gates[0][0] - 14) * P.TILE
    g.hero.y = float(LV.FLOOR * P.TILE)
    g.hero.grounded = True
    now, worst_back = 5000.0, 0.0
    for _ in range(14 * P.FPS):
        now += DT
        before = g.hero.x
        g.update(1.0, False, False, DT, now)
        worst_back = max(worst_back, before - g.hero.x)
        if g.state != "play":
            break
    check(f"{w}-{l}: walking into the fork never rewinds you",
          worst_back < P.TILE, f"largest backwards jump {worst_back:.0f}px")

print("\n[5] mushrooms, growing and taking a hit")
g = new_game(1, 1)
now = 2000.0
h = g.hero
h.big = False
g.items.append(P.Mushroom(h.x + 10, h.y))
g.items[0].emerging = 0.0
for _ in range(6):
    now += DT
    g.update(0.0, False, False, DT, now)
check("touching a mushroom grows you", h.big)
now += P.GROW_PAUSE + 0.1
check("big Mario is taller", h.height > P.Hero.H_SMALL,
      f"{h.height}px vs {P.Hero.H_SMALL}px")
e = g.enemies[0]
h.x, h.y = e.x - 6, e.y
h.vy = 0.0
h.grounded = True
lives = g.lives
g.update(1.0, False, False, DT, now)
check("big Mario shrinks instead of dying", not h.big and g.lives == lives,
      f"big={h.big} lives={g.lives}")
now += 0.05
g.update(1.0, False, False, DT, now)
check("and is briefly invulnerable", g.lives == lives, f"lives={g.lives}")

g = new_game(1, 1)
now = 2100.0
h = g.hero
e = g.enemies[0]
h.x, h.y = e.x - 6, e.y
h.grounded = True
lives = g.lives
g.update(1.0, False, False, DT, now)
check("small Mario dies on contact", g.lives == lives - 1)

print("\n[6] ? blocks, bricks and bumping")
g = new_game(1, 1)
now = 2200.0
found = None
for r, row in enumerate(g.level.rows):
    for c, ch in enumerate(row):
        if ch == LV.QMUSH:
            found = (c, r)
            break
    if found:
        break
check("a mushroom block exists in 1-1", found is not None, str(found))
if found:
    c, r = found
    before = len(g.items)
    g.level.hit_block(c, r, big=False)
    out = g.level.tile_at(c, r)
    check("hitting it uses it up", out == LV.USED, f"tile now '{out}'")
g = new_game(1, 1)
qc = next(((c, r) for r, row in enumerate(g.level.rows)
           for c, ch in enumerate(row) if ch == LV.QCOIN), None)
check("a coin block exists", qc is not None)
if qc:
    check("it yields a coin", g.level.hit_block(qc[0], qc[1], big=False) == "coin")
brick = next(((c, r) for r, row in enumerate(g.level.rows)
              for c, ch in enumerate(row) if ch == LV.BRICK), None)
if brick:
    g2 = new_game(1, 1)
    check("small Mario only bumps a brick",
          g2.level.hit_block(brick[0], brick[1], big=False) == "bump")
    g3 = new_game(1, 1)
    check("big Mario breaks it",
          g3.level.hit_block(brick[0], brick[1], big=True) == "break")

print("\n[7] pipes lead somewhere and come back")
g = new_game(1, 1)
now = 2300.0
col = next(iter(g.main.pipe_links))
check("1-1 has an enterable pipe", g.main.pipe_dest(col) == "bonus", f"col {col}")
g.hero.x = col * P.TILE
g.hero.y = (LV.FLOOR - 4) * P.TILE
g.hero.grounded = True
entered = g.enter_pipe(col, now)
check("ducking on it starts the trip", entered and g.state == "piping")
g.update(0.0, False, True, DT, now + P.PIPE_TRAVEL + 0.05)
check("you arrive in the bonus room", g.in_bonus and g.level.name.endswith("bonus"),
      g.level.name)
check("the bonus room is full of coins",
      sum(r.count(LV.COIN) for r in g.level.rows) > 10)
ex = next(iter(g.level.pipe_links))
g.hero.x = ex * P.TILE
g.hero.y = (LV.FLOOR - 1) * P.TILE
g.hero.grounded = True
g.enter_pipe(ex, now + 5)
g.update(0.0, False, True, DT, now + 5 + P.PIPE_TRAVEL + 0.05)
check("and the exit pipe puts you back in the level",
      not g.in_bonus and g.level is g.main, g.level.name)

print("\n[8] hazards: lava kills, water swims")
g = new_game(1, 4)
now = 2400.0
lava = next(((c, r) for r, row in enumerate(g.level.rows)
             for c, ch in enumerate(row) if ch == LV.LAVA), None)
check("1-4 has lava", lava is not None)
if lava:
    lives = g.lives
    g.hero.x = lava[0] * P.TILE
    g.hero.y = lava[1] * P.TILE + 4
    g.hero.big = True                    # lava ignores the mushroom
    g.update(0.0, False, False, DT, now)
    check("lava kills even when big", g.lives == lives - 1 and g.state == "dead")
g = new_game(2, 2)
check("2-2 is a water level", g.level.water_level)
g.hero.x, g.hero.y = 20 * P.TILE, 6 * P.TILE
check("the hero is in water there", g.in_water())
now = 2500.0
g.hero.vy = 0.0
for _ in range(30):
    now += DT
    g.update(0.0, False, False, DT, now)
check("sinking in water is slow", g.hero.vy <= P.WATER_MAX_FALL + 0.01,
      f"vy={g.hero.vy:.2f} (cap {P.WATER_MAX_FALL})")
g.hero.request_jump(0.5, now, water=True)
check("a stroke lifts you", g.hero.vy < 0, f"vy={g.hero.vy:.2f}")

print("\n[9] koopas shell before they die")
g = new_game(1, 3)
k = next((e for e in g.enemies if e.kind == "koopa"), None)
check("1-3 has koopas", k is not None)
if k:
    check("first stomp shells it", k.stomped() is False and k.shell)
    check("second stomp kills it", k.stomped() is True)

print("\n[10] progression walks through all four worlds")
g = new_game(1, 1)
seen = []
for _ in range(len(ALL)):
    seen.append((g.world, g.level_no))
    g.next_level(3000.0)
    if g.state == "complete":
        break
check(f"{len(ALL)} levels in order", seen == ALL, str(seen))
check("finishing the last level completes the game",
      g.state == "complete", g.state)

print("\n[10b] the ending is a celebration, not a stale line of text")
g = new_game(1, 1)
g.state, g.state_until = "complete", 9000.0
g.score, g.coins_taken, g.lives = 123456, 214, 3
ok = True
try:
    for i in range(180):                  # three seconds, every frame
        g.draw(None, 9000.0 + i / P.FPS)
except Exception as exc:
    import traceback; traceback.print_exc()
    ok = False
check("the victory screen animates without erroring", ok)
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "platformer.py")).read()
check("no stale 'both worlds' wording survives", "BOTH WORLDS" not in src.upper())
check("the ending names the real size of the game",
      "8 worlds" in src and "32 levels" in src)
for state in ("won", "gameover", "dead", "play"):
    g.state = state
    try:
        g.draw(None, 9100.0)
        fine = True
    except Exception:
        fine = False
    check(f"the '{state}' screen still draws", fine)

print("\n[12] World 8 skeletons: stomped they fall apart and get back up")
w8 = [k for l in (1, 2, 3, 4) for _, _, k in LV.load(8, l)["enemies"]]
check("World 8 has skeletons", w8.count("skeleton") >= 6, f"{w8.count('skeleton')}")
check("and no other world does",
      not any(k == "skeleton" for w in range(1, 8) for l in (1, 2, 3, 4)
              for _, _, k in LV.load(w, l)["enemies"]))


def lone_skeleton(now):
    g = new_game(8, 3)
    sk = P.Enemy(30 * P.TILE, LV.FLOOR * P.TILE, "skeleton", now)
    g.enemies = [sk]
    return g, sk


now = 7000.0
g, sk = lone_skeleton(now)
h = g.hero
h.x, h.y, h.vy = sk.x, sk.y - sk.H + 6, 4.0       # feet just into its skull
h.was_airborne = h.was_falling = True
h.grounded = False
lives = g.lives
g.collide_entities(now)
check("a stomp knocks it into a heap", sk.collapsed and sk.alive and g.lives == lives)
check("a heap is harmless", sk.harmless)
h.x = sk.x - 8 * P.TILE                    # step well clear
for _ in range(int((P.SKELETON_REST - 0.5) * P.FPS)):
    now += DT
    sk.target_x = h.x
    sk.update(g.level, DT, now)
check("it stays down for a while", sk.collapsed)
for _ in range(int(1.0 * P.FPS)):
    now += DT
    sk.target_x = h.x
    sk.update(g.level, DT, now)
check("then pulls itself back together", not sk.collapsed and sk.alive)
check("and comes after you", sk.vx < 0, f"vx={sk.vx}")

g, sk = lone_skeleton(now)
sk.stomped(now)
for _ in range(int((P.SKELETON_REST + 2.0) * P.FPS)):
    now += DT
    sk.target_x = sk.x + 10                # player standing right on top of it
    sk.update(g.level, DT, now)
check("it will not stand up into a player standing next to it", sk.collapsed)

g, sk = lone_skeleton(now)
g.fireballs.append(P.Fireball(sk.x + 16, sk.y - 16, 0.0, now))
g.collide_entities(now)
check("fire finishes one for good", sk.dying > 0)

print("\n[13] the other mushrooms, from World 5 on")
counts = {}
for w in range(1, len(LV.WORLDS) + 1):
    for l in (1, 2, 3, 4):
        rows = "".join(LV.load(w, l)["rows"])
        for ch in (LV.QLIFE, LV.QSPRING, LV.QGOLD, LV.QROT, LV.QFIRE):
            if ch in rows:
                counts.setdefault(LV.QBLOCKS[ch], []).append((w, l))
for kind in ("life", "spring", "gold", "rot", "fire"):
    where = counts.get(kind, [])
    check(f"{kind} mushrooms are in the game", len(where) >= 2, str(where))
    check(f"{kind} mushrooms only appear from World 5 on",
          all(w >= 5 for w, _ in where), str(where))


def touch(kind, now, **hero):
    g = new_game(5, 1)
    g.enemies = []
    for k, v in hero.items():
        setattr(g.hero, k, v)
    it = P.Mushroom(g.hero.x + 4, g.hero.y, kind)
    it.emerging = 0.0
    g.items = [it]
    g.collide_entities(now)
    return g


now = 7500.0
g = touch("life", now)
check("a heart mushroom is an extra life", g.lives == P.START_LIVES + 1, f"{g.lives}")
g = touch("rot", now, big=True)
check("a rot mushroom hurts: big shrinks", not g.hero.big and g.lives == P.START_LIVES)
g = touch("rot", now, big=False)
check("and small dies", g.lives == P.START_LIVES - 1)
g = touch("gold", now, big=False)
check("gold makes you untouchable for a while", g.hero.gold_until - now == P.GOLD_TIME)
e = P.Enemy(g.hero.x, g.hero.y, "goomba", now)
g.enemies = [e]
g.collide_entities(now + 1)
check("and enemies you walk into are smashed",
      e.dying > 0 and g.lives == P.START_LIVES and g.state == "play")
g = touch("spring", now)
h = g.hero
check("a spring mushroom gives Mario wings", g.draw_wings(g.screen, h.rect(), 0, now + 1))
h.grounded = False
check("and they flap while he is in the air", g.draw_wings(g.screen, h.rect(), 0, now + 1.1))
check("and are gone when the power runs out",
      not g.draw_wings(g.screen, h.rect(), 0, now + P.SPRING_TIME + 1))
h.grounded = True
h.grounded, h.jumps_used = True, 0
h.request_jump(0.45, now + 1)
sprung = -h.vy
h.spring_until = 0.0
h.grounded, h.jumps_used = True, 0
h.request_jump(0.45, now + 1)
check("a spring mushroom makes the same flick jump higher", sprung > -h.vy * 1.1,
      f"{sprung:.1f} vs {-h.vy:.1f} px/frame")

g = new_game(5, 1)
g.enemies = []
it = P.Mushroom(g.hero.x + 8 * P.TILE, g.hero.y, "rot")
it.emerging = 0.0
g.items = [it]
g.fireballs.append(P.Fireball(it.x + 10, it.y - 12, 0.0, now))
g.collide_entities(now)
check("fire burns a rot mushroom", not it.alive and g.lives == P.START_LIVES)

g = new_game(5, 1)
qc = next(((c, r) for r, row in enumerate(g.level.rows)
           for c, ch in enumerate(row) if ch == LV.QLIFE), None)
check("5-1 has a heart block", qc is not None)
if qc:
    check("it gives up a heart mushroom", g.level.hit_block(qc[0], qc[1], False) == "life")

g = touch("fire", now)
check("a fire mushroom sets a blaze for a while", g.hero.fire_until - now == P.FIRE_TIME)
g.state = "play"
g.fireballs = []
g.throw(now + 1)
check("blazing, one throw is a volley of three",
      len(g.fireballs) == 3 and all(f.blaze for f in g.fireballs)
      and len({f.volley for f in g.fireballs}) == 1, str(len(g.fireballs)))
for _ in range(10):
    g.throw(now + 1)
check("and the fireball cap scales with the volley",
      len(g.fireballs) == 3 * P.MAX_FIREBALLS, str(len(g.fireballs)))
bz = P.Enemy(g.hero.x + 8 * P.TILE, g.hero.y, "buzzy", now)
g.enemies = [bz]
g.fireballs = [P.Fireball(bz.x + 8, bz.y - 12, 0.0, now, blaze=True, volley=1)]
g.collide_entities(now + 1)
check("blazing fire burns a buzzy beetle", bz.dying > 0)
bz = P.Enemy(g.hero.x + 8 * P.TILE, g.hero.y, "buzzy", now)
g.enemies = [bz]
g.fireballs = [P.Fireball(bz.x + 8, bz.y - 12, 0.0, now)]
g.collide_entities(now + 1)
check("plain fire still bounces off one", bz.dying == 0 and bz.alive)
g.hero.fire_until = 0.0
g.fireballs = []
g.throw(now + 1)
check("when the blaze ends, throws are single again",
      len(g.fireballs) == 1 and not g.fireballs[0].blaze)

LATE = [(w, l) for w in (5, 6, 7, 8) for l in (1, 2, 3, 4)]

print("\n[14] Worlds 5-8 each look like somewhere of their own")
for w in (5, 6, 7, 8):
    themes_w = {LV.load(w, l)["theme"] for l in (1, 2, 3, 4)}
    early = {LV.load(e, l)["theme"] for e in (1, 2, 3, 4) for l in (1, 2, 3, 4)}
    check(f"World {w} has a theme no early world uses", themes_w - early,
          str(sorted(themes_w)))
    check(f"World {w} has a name on its title card", w in P.WORLD_NAMES)
weathered = [f"{w}-{l}" for w, l in LATE
             if LV.load(w, l)["weather"] or P.THEMES[LV.load(w, l)["theme"]].get("weather")]
check("every World 5-8 level has weather", len(weathered) == len(LATE), str(weathered))
check("water levels keep swim physics",
      all(LV.load(7, l)["theme"] == LV.THEME_WATER for l in (2, 3)))
g = new_game(6, 3)
g.update(0.0, False, False, DT, 8000.0)
try:
    g.draw(None, 8000.5)
    ok = True
except Exception:
    import traceback; traceback.print_exc()
    ok = False
check("the title card draws", ok and g.title_at == 8000.0)

print("\n[15] checkpoints: die past one and you come back there")
for w, l in LATE:
    check(f"{w}-{l} has a checkpoint", LV.load(w, l)["checkpoints"])
g = new_game(5, 1)
cp = g.level.checkpoints[0]
now = 8100.0
g.hero.x = (cp + 1) * P.TILE
g.update(0.0, False, False, DT, now)
check("passing the banner sets it", g.checkpoint == cp, f"{g.checkpoint}")
g.kill(now, "fell", force=True)
now = g.state_until + 0.01
g.update(0.0, False, False, DT, now)
check("and a death respawns you at it", abs(g.hero.x - cp * P.TILE) < 1,
      f"x={g.hero.x} vs {cp * P.TILE}")
g = new_game(1, 1)
check("World 1 has no checkpoints", not g.level.checkpoints)

print("\n[16] ember gems: three a level, all three is a life")
for w, l in LATE:
    g = new_game(w, l)
    check(f"{w}-{l} has 3 gems", g.gems_total == 3, f"{g.gems_total}")
g = new_game(5, 1)
spots = [(c, r) for r, row in enumerate(g.level.rows) for c, ch in enumerate(row)
         if ch == LV.GEM]
lives, now = g.lives, 8200.0
for c, r in spots:
    g.hero.x, g.hero.y = c * P.TILE + 4, (r + 1) * P.TILE
    g.collect_coins(now)
check("collecting all three gems is a life", g.lives == lives + 1
      and len(g.gems_found) == 3, f"lives {lives}->{g.lives}")
g = new_game(5, 2)
g.hero.x = 18 * P.TILE
g._pipe_target = "bonus"
g.finish_pipe(now)
spot = next((c, r) for r, row in enumerate(g.level.rows) for c, ch in enumerate(row)
            if ch == LV.GEM)
g.hero.x, g.hero.y = spot[0] * P.TILE + 4, (spot[1] + 1) * P.TILE
g.collect_coins(now)
g._pipe_target = 22
g.finish_pipe(now)
g._pipe_target = "bonus"
g.finish_pipe(now)
check("a gem taken in a bonus room stays taken", LV.GEM not in "".join(
    "".join(r) for r in g.level.rows), g.level.name)

print("\n[17] every World 5-8 castle ends with a boss")
for w in (5, 6, 7, 8):
    bosses = [k for _, _, k in LV.load(w, 4)["enemies"] if k in P.BOSSES]
    check(f"{w}-4 has a boss", len(bosses) == 1, str(bosses))
check("the bosses are all different", len({k for w in (5, 6, 7, 8)
                                            for _, _, k in LV.load(w, 4)["enemies"]
                                            if k in P.BOSSES}) == 4)


def lone_boss(kind, now):
    g = new_game(8, 4)
    b = P.Enemy(60 * P.TILE, LV.FLOOR * P.TILE, kind, now)
    g.enemies = [b]
    return g, b


now = 8300.0
g, b = lone_boss("drake", now)
hp = b.hp
g.fireballs = [P.Fireball(b.x + 10, b.y - 20, 0.0, now, blaze=True, volley=1)
               for _ in range(3)]
g.collide_entities(now)
check("a blazing volley hits a boss once, not three times", b.hp == hp - 1,
      f"{hp} -> {b.hp}")

g, b = lone_boss("warden", now)
slams = 0
for _ in range(int(6 * P.FPS)):
    now += DT
    b.update(g.level, DT, now)
    slams += b.quake_now
    b.quake_now = False
check("a warden slams once per landing, not every frame", 1 <= slams <= 4,
      f"{slams} slams in 6s")
g, b = lone_boss("drake", now)
jets = 0
for _ in range(int(4 * P.FPS)):
    now += DT
    b.update(g.level, DT, now)
    jets += b.throw_now
    b.throw_now = False
check("a drake breathes twice per wind-up", jets >= 2 and jets % 2 == 0, f"{jets}")
g, b = lone_boss("whelp", now)
hp = b.hp
for _ in range(hp):
    g.fireballs = [P.Fireball(b.x + 16, b.y - 16, 0.0, now)]
    g.collide_entities(now)
check("a whelp goes down to its fireballs", b.dying > 0, f"hp {hp}")

print("\n[18] cinder bats: a tell, then a dive through head height")
check("the World 5-8 castles have bats",
      all(any(k == "bat" for _, _, k in LV.load(w, 4)["enemies"]) for w in (5, 6, 7, 8)))
g = new_game(5, 4)
bat = next(e for e in g.enemies if e.kind == "bat")
g.enemies = [bat]
now = 8400.0
bat.target_x = bat.x - 3 * P.TILE
bat.update(g.level, DT, now)
check("it stirs when you come near", bat.bat_state == "wake")
low = bat.y
for _ in range(int((P.BAT_TELL + P.BAT_SWOOP_TIME + 0.1) * P.FPS)):
    now += DT
    bat.update(g.level, DT, now)
    low = max(low, bat.y)
check("then dives to head height", LV.FLOOR * P.TILE - low < 40,
      f"lowest {LV.FLOOR * P.TILE - low:.0f}px above the floor")
check("and climbs back up to hang", bat.bat_state == "hang")
g.fireballs = [P.Fireball(bat.x + 16, bat.y - 12, 0.0, now)]
g.collide_entities(now)
check("fire kills it", bat.dying > 0)

print("\n[19] springboards throw you high")
g = new_game(6, 1)
col = next(c for c in range(g.level.cols) if g.level.tile_at(c, LV.FLOOR - 1) == LV.SPRING)
h = g.hero
h.x, h.y, h.vy, h.grounded = col * P.TILE + 4, (LV.FLOOR - 1) * P.TILE - 2, 6.0, False
g.move_y(h, 8500.0)
check("landing on one launches you", h.vy <= -P.SPRINGBOARD_VY + 0.01, f"vy={h.vy}")

print("\n[20] piranha plants: shy, timed, and never a surprise on landing")
plant_levels = [f"{w}-{l}" for w, l in ALL
                if any(k == "piranha" for _, _, k in LV.load(w, l)["enemies"])]
check("plants live in pipes across the game", len(plant_levels) >= 6, str(plant_levels))
b = LV.Builder(60, LV.THEME_OVERWORLD, "plant test")
b.floor(); b.start(3); b.pipe(20, 2, enterable=True, dest="bonus"); b.piranha(20)
b.flag(55)
try:
    b.build()
    refused = False
except AssertionError:
    refused = True
check("the builder will not put a plant in a pipe you can enter", refused)


def lone_plant(now, hero_dx_px):
    g = new_game(6, 2)
    col = 46
    top = next(r for r in range(LV.ROWS) if g.level.tile_at(col, r) == LV.PIPE)
    pl = P.Enemy(col * P.TILE + 4, top * P.TILE, "piranha", now)
    g.enemies = [pl]
    pl.target_x = pl.x + 36 - 15 + hero_dx_px
    pl.target_y = LV.FLOOR * P.TILE
    return g, pl


now = 9500.0
g, pl = lone_plant(now, -12 * P.TILE)
check("a plant starts hidden, and hidden is harmless", pl.harmless and pl.ext == 0)
top_ext, was_down_after = 0.0, False
for _ in range(int(9 * P.FPS)):
    now += DT
    pl.update(g.level, DT, now)
    top_ext = max(top_ext, pl.ext)
    was_down_after = was_down_after or (top_ext >= P.PIRANHA_H and pl.ext == 0)
check("it rises to its full height", abs(top_ext - P.PIRANHA_H) < 1.0, f"{top_ext:.0f}px")
check("and sinks away again", was_down_after)
g, pl = lone_plant(now, 40)          # hero right beside the pipe
shy = 0.0
for _ in range(int(10 * P.FPS)):
    now += DT
    pl.update(g.level, DT, now)
    shy = max(shy, pl.ext)
check("it will not come out while you are beside its pipe", shy == 0.0, f"{shy:.0f}px")
g, pl = lone_plant(now, 0)
pl.ext, pl.pl_phase = P.PIRANHA_H, "up"
g.hero.x, g.hero.y = pl.x + 21, pl.y            # standing on the pipe's lip
pl.target_x, pl.target_y = g.hero.x, g.hero.y
pl.update(g.level, DT, now)
lives = g.lives
g.collide_entities(now)
check("standing on its pipe never costs a life", g.lives == lives and pl.harmless)
g, pl = lone_plant(now, 0)
pl.ext, pl.pl_phase = P.PIRANHA_H, "up"
g.hero.x, g.hero.y, g.hero.vy = pl.x + 21, pl.y - 30, 0.0     # at head height
pl.target_x, pl.target_y = g.hero.x, g.hero.y
pl.update(g.level, DT, now)
lives = g.lives
g.collide_entities(now)
check("but meeting an out plant at head height does", g.lives == lives - 1)
g, pl = lone_plant(now, -6 * P.TILE)
pl.ext, pl.pl_phase = P.PIRANHA_H, "up"
g.fireballs = [P.Fireball(pl.x + 36, pl.y - 20, 0.0, now)]
g.collide_entities(now)
check("fire kills a plant that is out", pl.dying > 0)
g, pl = lone_plant(now, -6 * P.TILE)
g.fireballs = [P.Fireball(pl.x + 36, pl.y - 6, 0.0, now)]
g.collide_entities(now)
check("and cannot touch one that is hidden", pl.dying == 0 and g.fireballs[0].alive)

print("\n[21] octopuses: jet at where you were, squirt ink, flee")
for name in ("2-2", "7-2"):
    w, l = map(int, name.split("-"))
    n = sum(1 for _, _, k in LV.load(w, l)["enemies"] if k == "octopus")
    check(f"{name} has octopuses", n >= 3, str(n))
check("only the swimming levels do", all(
    not any(k == "octopus" for _, _, k in LV.load(w, l)["enemies"])
    for w, l in ALL if (w, l) not in ((2, 2), (7, 2))))
g = new_game(7, 2)
oc = next(e for e in g.enemies if e.kind == "octopus")
g.enemies = [oc]
h = g.hero
now = 9600.0
x0, ys, most_ink = oc.x, [], 0
fled = False
for _ in range(int(30 * P.FPS)):
    now += DT
    h.x, h.y, h.vy, h.invuln_until = x0 - 4 * P.TILE, oc.y + 10, 0.0, now + 99
    g.update(0.0, False, False, DT, now)
    ys.append(oc.y)
    most_ink = max(most_ink, len(g.inks))
    if oc.oct_state == "pulse" and oc.pulses % P.OCT_INK_EVERY == 0 and oc.dirx > 0.3:
        fled = True               # hero is to its left; fleeing means going right
check("it comes after you", abs(oc.x - x0) > 40, f"moved {oc.x - x0:+.0f}px")
check("it stays inside the water", min(ys) - oc.H >= 2 * P.TILE - 1
      and max(ys) <= LV.FLOOR * P.TILE, f"{min(ys) - oc.H:.0f}..{max(ys):.0f}")
check("it squirts ink", most_ink >= 1, f"{most_ink} clouds at most")
check("and flees from the cloud it makes", fled)
ink = P.Ink(500, 300, 100.0)
check("a cloud hides what is inside it", ink.covers(500, 300, 100.8))
check("and grows as it spreads", ink.scale(100.0) < ink.scale(100.7) <= 1.0)
check("then thins out", ink.alpha(100.0) > 200 and ink.alpha(100 + P.INK_LIFE) <= 1)
ink.update(100 + P.INK_LIFE + 0.1)
check("and is gone", not ink.alive)
g = new_game(7, 2)
oc = next(e for e in g.enemies if e.kind == "octopus")
g.enemies = [oc]
g.fireballs = [P.Fireball(oc.x + 16, oc.y - 16, 0.0, now)]
g.collide_entities(now)
check("fire kills an octopus", oc.dying > 0)
g.step_world(DT, now)
check("which bursts into ink as it goes", len(g.inks) == 1)

print("\n[22] music: original tunes, one for every theme")
import music as MU
check("a tune for every theme the levels use",
      all(MU.TRACK_FOR_THEME.get(LV.load(w, l)["theme"]) in MU.TRACKS for w, l in ALL),
      str(sorted({LV.load(w, l)["theme"] for w, l in ALL})))
check("at least a dozen different tunes", len(MU.TRACKS) >= 12, str(len(MU.TRACKS)))
rendered = {}
for name in list(MU.TRACKS) + list(MU.JINGLES):
    rendered[name] = MU.render(name)
bad = [n for n, a in rendered.items() if len(a) < MU.SR or not a.any()]
check("every tune and jingle renders, and is not silent", not bad, str(bad))
check("none clips", all(int(abs(a.astype(int)).max()) <= 32767 * 0.85
                        for a in rendered.values()))
check("loops are 15-45 seconds, jingles under 12",
      all(15 <= len(rendered[n]) / MU.SR <= 45 for n in MU.TRACKS)
      and all(len(rendered[n]) / MU.SR < 12 for n in MU.JINGLES))
check("loops start and end at silence, so they repeat without a click",
      all(abs(int(rendered[n][0]) - int(rendered[n][-1])) < 32767 * 0.08
          for n in MU.TRACKS))
check("the tunes really are different from each other",
      len({rendered[n][:20000].tobytes() for n in MU.TRACKS}) == len(MU.TRACKS))
# What plays when.
g = new_game(1, 1)
check("level 1-1 plays the meadow tune", g.music_track() == "meadow")
g.update(0.0, False, False, DT, 9700.0)
check("the music object follows", g.music.current == "meadow")
g.state = "dead"
check("dying plays the dead jingle", g.music_track() == "dead")
g.state = "won"
check("clearing a level plays the clear jingle", g.music_track() == "clear")
g.state = "gameover"
check("game over plays its jingle", g.music_track() == "gameover")
g.state = "play"
g.in_bonus = True
check("a bonus room has its own tune", g.music_track() == "bonus")
g.in_bonus = False
g = new_game(8, 4)
boss = next(e for e in g.enemies if e.kind in P.BOSSES)
g.hero.x = boss.x - 30 * P.TILE
check("far from the boss it is the level's tune", g.music_track() == "keep")
g.hero.x = boss.x - 9 * P.TILE
check("walking into the arena switches to the boss tune", g.music_track() == "boss")
g.hero.x = boss.x - 13 * P.TILE
check("and it does not flip back at the first step away", g.music_track() == "boss")
g.hero.x = boss.x - 20 * P.TILE
check("only well clear of the arena", g.music_track() == "keep")
boss.dying = 0.2
g.hero.x = boss.x - 5 * P.TILE
check("a beaten boss stops the boss tune", g.music_track() == "keep")
for w, l in ((5, 3), (6, 3), (7, 1), (8, 2), (2, 2), (3, 1), (1, 2)):
    gg = new_game(w, l)
    want = MU.TRACK_FOR_THEME[LV.load(w, l)["theme"]]
    check(f"{w}-{l} plays {want}", gg.music_track() == want)
# The player.
m = MU.Music(enabled=False)
m.play("meadow")
check("with audio off it still tracks what would play", m.current == "meadow" and not m.ok)
m = MU.Music(enabled=True)
m.play("cave")
m.play("cave")
check("asking for the tune already playing does nothing", m.current == "cave")
if m.ok:
    check("mute stops it and unmute brings it back",
          m.toggle_mute() is True and m.toggle_mute() is False and m.current == "cave")
import tempfile, wave
tmp = tempfile.mkdtemp()
with wave.open(os.path.join(tmp, "meadow.wav"), "wb") as wf:
    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(MU.SR)
    wf.writeframes(b"\0\0" * MU.SR)
old_dir, MU.MUSIC_DIR = MU.MUSIC_DIR, tmp
check("a file in music/ replaces the built-in tune",
      MU.user_file("meadow") and MU.user_file("cave") is None)
MU.MUSIC_DIR = old_dir
g = new_game(1, 1)
g.toggle_music(9800.0)
check("M toggles the music and says so", g.music.muted and g.toast.startswith("music"))

print("\n[11] one frame of every level renders")
for w, l in ALL:
    try:
        gg = new_game(w, l)
        gg.draw(None, 4000.0)
        ok = True
    except Exception as exc:
        import traceback; traceback.print_exc()
        ok = False
    check(f"{w}-{l} renders", ok)

print("\n[23] smashers (Aiden's idea): they drop when you come near, and climb back")
with_smashers = [f"{w}-{l}" for w, l in ALL
                 if any(k == "smasher" for _, _, k in LV.load(w, l)["enemies"])]
check("some levels have smashers", len(with_smashers) >= 3, str(with_smashers))
g = new_game(1, 1)
sm = next(e for e in g.enemies if e.kind == "smasher")
g.enemies = [sm]                         # just the stone: nothing else wanders in
h = g.hero
t = [7000.0]


def run_for(seconds, analog=0.0):
    for _ in range(int(seconds * P.FPS)):
        g.update(analog, False, False, DT, t[0])
        t[0] += DT


h.x = sm.x - 7 * P.TILE
run_for(0.5)
check("a smasher hangs still while you are far away",
      sm.sm_state == "wait" and sm.y == sm.home_y, sm.sm_state)
h.x = sm.x - 2 * P.TILE
run_for(0.05)
check("coming near makes it shudder first (the tell)", sm.sm_state == "shake", sm.sm_state)
check("the tell is long enough to react to", P.SMASHER_SHAKE >= 0.4)
h.x = sm.x - 6 * P.TILE                  # step back out of its way
run_for(P.SMASHER_SHAKE + 0.6)
check("then it drops onto the floor", sm.sm_state in ("land", "rise")
      and sm.floor_y == LV.FLOOR * P.TILE, f"{sm.sm_state} {sm.floor_y}")
check("its landing jolts the screen", g.shake_until > 7000.0)
check("standing clear of it costs nothing", g.lives == P.START_LIVES and g.state == "play")
run_for(P.SMASHER_REST + 4.0)
check("and it climbs back to where it hung", sm.y == sm.home_y and sm.sm_state == "wait")
# it flattens a walker it comes down on
acorn = P.Enemy(sm.x + 20, LV.FLOOR * P.TILE, "goomba", t[0])
acorn.vx = 0.0
g.enemies.append(acorn)
run_for(P.SMASHER_COOLDOWN + 0.1)
h.x = sm.x - 2 * P.TILE
run_for(P.SMASHER_SHAKE + 0.6)
check("it flattens an acorn it lands on", acorn.dying > 0 or not acorn.alive)
# creatures turn back at its edge rather than walk under it
g3 = new_game(1, 1)
sm3 = next(e for e in g3.enemies if e.kind == "smasher")
walker = P.Enemy(sm3.x + sm3.W + 3 * P.TILE, LV.FLOOR * P.TILE, "goomba", t[0])
g3.enemies = [sm3, walker]
g3.hero.x = sm3.x - 8 * P.TILE
for _ in range(int(4.0 * P.FPS)):
    g3.update(0.0, False, False, DT, t[0])
    t[0] += DT
check("creatures turn back well short of a smasher",
      walker.alive and walker.x >= sm3.x + sm3.W + P.SMASHER_WARY - 8,
      f"walker at {walker.x:.0f}, smasher {sm3.x:.0f}")
# and it hurts to be under it
g2 = new_game(1, 1)
sm2 = next(e for e in g2.enemies if e.kind == "smasher")
g2.enemies = [sm2]
g2.hero.x = sm2.x + 20
lives = g2.lives
for _ in range(int((P.SMASHER_SHAKE + 0.8) * P.FPS)):
    g2.update(0.0, False, False, DT, t[0])
    t[0] += DT
check("staying underneath when it lands costs a life", g2.lives < lives or g2.state == "dead",
      f"lives {lives}->{g2.lives} state {g2.state}")


# It is solid rock: stand on it, ride it, walk into it, bump it from below. Only
# coming down on your head hurts (Aiden's rule).
def stone_game():
    gg = new_game(1, 1)
    s = next(e for e in gg.enemies if e.kind == "smasher")
    gg.enemies = [s]
    gg.update(0.0, False, False, DT, t[0])        # it finds its floor
    return gg, s, gg.hero


def frames(gg, n, analog=0.0):
    for _ in range(n):
        gg.update(analog, False, False, DT, t[0])
        t[0] += DT


def landed(gg, s):
    s.y, s.vy, s.sm_state, s.sm_t0 = s.floor_y, 0.0, "land", t[0]


def safe(gg, lives0):
    return gg.state == "play" and gg.lives == lives0


g4, sm4, h4 = stone_game()
h4.big = True
h4.x = sm4.x + 20
lives = g4.lives
frames(g4, int((P.SMASHER_SHAKE + 0.8) * P.FPS))
check("a mushroom does not save you from it", g4.lives == lives - 1,
      f"lives {lives}->{g4.lives}")
g5, sm5, h5 = stone_game()
landed(g5, sm5)
h5.x, h5.y, h5.vy, h5.grounded = sm5.x + 20, sm5.y - sm5.H - 60, 0.0, False
lives = g5.lives
frames(g5, 30)
check("jumping onto its top is safe: he stands on it",
      safe(g5, lives) and h5.grounded and h5.y == sm5.y - sm5.H,
      f"state {g5.state} feet {h5.y:.1f} top {sm5.y - sm5.H:.1f}")
frames(g5, int((P.SMASHER_REST + 4.0) * P.FPS))
check("he rides it up as it climbs back",
      safe(g5, lives) and sm5.y == sm5.home_y and h5.y == sm5.y - sm5.H,
      f"stone {sm5.y:.1f}/{sm5.home_y:.1f} feet {h5.y:.1f}")
check("and jumps off it like off the ground", h5.request_jump(0.5, t[0]) == "JUMP")
g5, sm5, h5 = stone_game()
h5.x = sm5.x - 2 * P.TILE                 # set it off from beside it...
frames(g5, 3)
h5.x, h5.y, h5.vy = sm5.x + 20, sm5.y - sm5.H, 0.0   # ...then hop on before it drops
lives = g5.lives
frames(g5, int((P.SMASHER_SHAKE + 0.8) * P.FPS))
check("riding it down is safe too",
      safe(g5, lives) and sm5.y == sm5.floor_y and h5.y == sm5.y - sm5.H,
      f"stone {sm5.y:.1f} feet {h5.y:.1f} state {g5.state}")
g5, sm5, h5 = stone_game()
landed(g5, sm5)
h5.x, h5.y = sm5.x - h5.W - 20, LV.FLOOR * P.TILE
lives = g5.lives
frames(g5, int(0.4 * P.FPS), analog=1.0)
check("walking into its side is a wall, not a hit",
      safe(g5, lives) and h5.x + h5.W <= sm5.x + 1, f"hero right {h5.x + h5.W:.1f} stone {sm5.x}")
g5, sm5, h5 = stone_game()
sm5.y, sm5.sm_state = sm5.home_y + 120, "rise"
h5.x, h5.y, h5.vy, h5.grounded = sm5.x + 20, sm5.y + h5.height + 30, -12.0, False
lives = g5.lives
frames(g5, 8)
check("jumping up into it only bumps his head",
      safe(g5, lives) and h5.y - h5.height >= sm5.y - 1 and h5.vy >= 0,
      f"head {h5.y - h5.height:.1f} stone bottom {sm5.y:.1f} vy {h5.vy:.1f}")
g5, sm5, h5 = stone_game()
h5.x = sm5.x - h5.W + 6                   # under its very edge
lives = g5.lives
frames(g5, int((P.SMASHER_SHAKE + 0.8) * P.FPS))
check("caught under its very edge, he is nudged out, not squashed",
      safe(g5, lives) and sm5.y == sm5.floor_y and h5.x + h5.W <= sm5.x,
      f"hero right {h5.x + h5.W:.1f} stone {sm5.x} state {g5.state}")
g5, sm5, h5 = stone_game()                # a roof over it: a big rider would not fit
for c in range(int(sm5.x // P.TILE), int((sm5.x + sm5.W) // P.TILE) + 1):
    g5.level.rows[2][c] = LV.STONE
landed(g5, sm5)
h5.big = True
h5.x, h5.y = sm5.x + 20, sm5.y - sm5.H
lives = g5.lives
frames(g5, int((P.SMASHER_REST + 4.0) * P.FPS))
held = sm5.y
check("it waits under a roof rather than squash a rider into it",
      safe(g5, lives) and sm5.sm_state == "rise" and held > sm5.home_y
      and h5.y - h5.height >= 3 * P.TILE - 1 and h5.y == sm5.y - sm5.H,
      f"stone {held:.1f} home {sm5.home_y} head {h5.y - h5.height:.1f}")
frames(g5, int(1.0 * P.FPS), analog=1.0)
check("and climbs on once he steps off", safe(g5, lives) and sm5.y < held - 10,
      f"stone {sm5.y:.1f} was held at {held:.1f}")
# the builder refuses a smasher you could drop under from a shelf, or past a pit
b = LV.Builder(60, LV.THEME_OVERWORLD, "test")
b.floor()
b.platform(LV.FLOOR - 4, 20, 4)
b.smasher(26)
check("the builder refuses a smasher just past a shelf",
      any("approach" in p for p in b.problems), str(b.problems))
b = LV.Builder(60, LV.THEME_OVERWORLD, "test")
b.floor()
b.gap(20, 21)
b.smasher(29)
check("and one inside a pit's landing corridor",
      any("past the pit" in p for p in b.problems), str(b.problems))

print("\n[24] heroes: --hero picks any of Aiden's five outfits")
import io, contextlib
HD = P.HD
check("the football kit is the default", HD.HERO_LOOK == "football", HD.HERO_LOOK)
picked = [P.parse_args(["--hero", str(n)]).hero for n in range(1, 6)]
check("--hero 1-5 are the outfits in the order of the sheet",
      picked == ["pyjamas", "caped", "football", "explorer", "photo"], str(picked))
check("--hero takes a name too", P.parse_args(["--hero", "Explorer"]).hero == "explorer")
check("no --hero keeps the default", P.parse_args([]).hero is None)
for bad in ("0", "6", "wizard"):
    said = io.StringIO()
    try:
        with contextlib.redirect_stderr(said):
            P.parse_args(["--hero", bad])
        refused = False
    except SystemExit:
        refused = "pick 1-5" in said.getvalue()
    check(f"--hero {bad} is refused with the choices", refused, said.getvalue().strip()[-80:])
POSES = (("idle", 1), ("walk", HD.WALK_FRAMES), ("jump", 1), ("fall", 1), ("duck", 1), ("swim", 2))
for look in HD.HERO_LOOKS:
    try:
        frames = [HD.hero(big, name, i, look=look)
                  for big in (False, True) for name, n in POSES for i in range(n)]
        HD.HERO_LOOK = look
        gg = new_game(1, 1)
        gg.hero.big = True
        gg.draw(None, 4000.0)
        ok = all(f.get_width() > 0 and f.get_height() > 0 for f in frames)
    except Exception:
        import traceback; traceback.print_exc()
        ok = False
    check(f"{look}: every pose draws, and so does a level with him in it", ok)
HD.HERO_LOOK = "football"

print("\n" + ("ALL PASS" if not FAIL else f"{len(FAIL)} FAILED: " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
