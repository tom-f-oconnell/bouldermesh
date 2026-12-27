"""Tests of the rail a drone keeps to while following a climber (backend/flightfollow.py): that on many random walls,
lines and settings it's never nearer the climber than away_m (4 m at least), never nearer the rock than relief_m +
clear_m, never right above or below the climber, within the flying heights and the gimbal, with no jump in place, turn
or tilt from one step to the next; that it has exactly what was asked where that can be had, and says where it can't.

    python3 tests/test_flightfollow.py
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import flightfollow as ff  # noqa: E402
import flightgeom as fg  # noqa: E402

DRONE = fg.DRONES["mini2"]
SETTINGS = {"drone": "mini2", "face_away_m": 8, "line_away_m": 5, "hold_away_m": 3, "clear_m": 3, "relief_m": 1, "low_m": 2,
            "high_m": 60, "overlap": 80, "side": 70, "line_views": "few", "face_views": 1, "margin_m": 1, "speed_ms": 1.5,
            "battery_min": 18, "hold_mm": 0.5, "scenery_out_m": 12, "side_m": 15}
SPEC = {"line": "a1", "turn": 30, "up": 10, "away_m": 6}
BESIDE_M = 2.0          # the least a drone is to the side of a climber, level: not over their head, not under them


def wall(lean=0.0, away=10.0, turn=0.0):
    return fg.Wall(fg.Camera(1.5, 66.0), away, turn_deg=turn, lean_deg=lean)


def check_place(w, q, away, s, what):
    """One place of the drone and its climber: every limit. Returns (metres from the climber, metres off the plane)."""
    p, c = (q["x"], q["y"], q["z"]), q["climber"]
    lo, hi = DRONE["tilt"]
    far = math.dist(p, c)
    assert far >= max(away, 4.0) - 1e-9, (what, "too near the climber", far, away)
    assert w.off(p) >= s["clear_m"] + s["relief_m"] - 1e-9, (what, "too near the rock", w.off(p))
    assert s["low_m"] - 1e-9 <= p[2] <= s["high_m"] + 1e-9, (what, "height", p[2])
    assert math.hypot(p[0] - c[0], p[1] - c[1]) >= BESIDE_M - 1e-9, (what, "over or under the climber", p, c)
    assert lo - 1e-9 <= q["tilt"] <= hi + 1e-9, (what, "gimbal", q["tilt"])
    return far, w.off(p)


def check_rail(w, rail, away, s, what):
    """Every place, and the straight way between neighbours with the climber moving along too, keeps every limit; no
    step is a jump; the camera has the climber in the middle of its picture."""
    for q in rail:
        check_place(w, q, away, s, what)
        shot = {k: q[k] for k in ("x", "y", "z", "turn", "tilt")}
        assert fg.sees(shot, DRONE, q["climber"], 0.1), (what, "not looking at the climber", q)
    for a, b in zip(rail, rail[1:]):
        assert math.dist(a["climber"], b["climber"]) <= 0.5 + 1e-9, (what, "climber's step")
        move = math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))
        assert move <= 0.6 + 1e-9, (what, "the drone jumps", move)
        assert abs(a["turn"] - b["turn"]) <= 4.0 + 1e-9 and abs(a["tilt"] - b["tilt"]) <= 4.0 + 1e-9, (what, "it swings", a, b)
        for i in range(1, 10):
            mid = {k: a[k] + (b[k] - a[k]) * i / 10 for k in ("x", "y", "z", "turn", "tilt")}
            mid["climber"] = [a["climber"][k] + (b["climber"][k] - a["climber"][k]) * i / 10 for k in range(3)]
            check_place(w, mid, away, s, (what, "between places"))


# ---- what was asked, where nothing is in its way ---------------------------------------------------------------------
w = wall()
line = [(0.0, 4.0), (0.5, 8.0), (-0.5, 14.0)]
got, warnings = ff.follow(w, None, line, dict(SPEC, name="Left crack"), SETTINGS, DRONE)
assert (got["line"], got["name"], got["turn"], got["up"], got["away_m"]) == ("a1", "Left crack", 30.0, 10.0, 6.0), got
assert abs(got["length_m"] - (math.dist(line[0], line[1]) + math.dist(line[1], line[2]))) < 1e-9
rail = got["rail"]
assert set(rail[0]) == {"x", "y", "z", "turn", "tilt", "climber"}
assert abs(rail[0]["climber"][2] - 4.0) < 1e-9 and abs(rail[-1]["climber"][2] - 14.0) < 1e-9      # bottom to top
for q in rail:
    turn, up = ff.seen_from(q)
    assert abs(turn - 30) < 1e-6 and abs(up - 10) < 1e-6, (turn, up)
    assert 6.0 <= math.dist((q["x"], q["y"], q["z"]), q["climber"]) <= 6.06
    assert abs(q["turn"] + 30) < 1e-6 and abs(q["tilt"] + 10) < 1e-6        # looking back at them
    assert q["x"] > q["climber"][0]                                          # from the climber's right, facing the wall
check_rail(w, rail, 6.0, SETTINGS, "plain")
assert len(warnings) == 1 and "rope" in warnings[0] and "doesn't sense" in warnings[0], warnings
left, _ = ff.follow(w, None, line, dict(SPEC, turn=-40), SETTINGS, DRONE)
assert all(q["x"] < q["climber"][0] and q["turn"] > 0 for q in left["rail"])
print(f"a rail of {len(rail)} places: exactly the turn, angle above and distance asked, where nothing is in the way OK")

# ---- where it can't be had: the lowest flying height, the rock, the gimbal -------------------------------------------
got, warnings = ff.follow(w, None, [(0.0, 0.3), (0.0, 8.0)], SPEC, SETTINGS, DRONE)
check_rail(w, got["rail"], 6.0, SETTINGS, "from the ground")
assert got["rail"][0]["z"] == 2.0 and ff.seen_from(got["rail"][0])[1] > 14
said = [x for x in warnings if "can't be" in x]
assert len(said) == 1 and "no lower than 2 m" in said[0] and "rock" not in said[0], warnings
got, warnings = ff.follow(w, None, [(0.0, 5.0), (0.0, 12.0)], dict(SPEC, turn=75), SETTINGS, DRONE)
check_rail(w, got["rail"], 6.0, SETTINGS, "wide")
turns = [ff.seen_from(q)[0] for q in got["rail"]]
assert all(0 < t < 75 - 5 for t in turns), turns              # brought towards square on, on the side asked
assert all(abs(w.off((q["x"], q["y"], q["z"])) - 4.0) < 1e-3 for q in got["rail"])        # just as far as the rock needs
assert any("can't be" in x and "keeps 4 m from the rock" in x for x in warnings), warnings
got, warnings = ff.follow(w, None, [(0.0, 5.0), (0.0, 12.0)], dict(SPEC, up=80), dict(SETTINGS, clear_m=1.0), DRONE)
check_rail(w, got["rail"], 6.0, dict(SETTINGS, clear_m=1.0), "overhead")
assert all(abs(ff.seen_from(q)[1] - 60) < 1e-6 for q in got["rail"]) and any("60° above a climber" in x for x in warnings), warnings
got, warnings = ff.follow(w, None, [(0.0, 5.0), (0.0, 12.0)], dict(SPEC, up=-45), SETTINGS, DRONE)
check_rail(w, got["rail"], 6.0, SETTINGS, "from below")
assert all(q["tilt"] <= 18.0 + 1e-6 for q in got["rail"]) and any("looks up only so far" in x for x in warnings), warnings
got, warnings = ff.follow(w, None, [(0.0, 5.0), (0.0, 30.0)], SPEC, dict(SETTINGS, high_m=12), DRONE)
check_rail(w, got["rail"], 6.0, dict(SETTINGS, high_m=12), "over the ceiling")
assert any("no higher than 12 m" in x for x in warnings) and any("m from the climber, not 6 m" in x for x in warnings), warnings
print("lowest height, the rock's distance, overhead, the gimbal and the ceiling each give way smoothly and say so OK")

# ---- away_m: 4 m at least, whatever clear_m is -----------------------------------------------------------------------
tight = dict(SETTINGS, clear_m=0.5, relief_m=0.0)
got, warnings = ff.follow(w, None, [(0.0, 5.0), (0.0, 12.0)], dict(SPEC, away_m=1.0), tight, DRONE)
assert got["away_m"] == 4.0 and any("never set nearer a person" in x for x in warnings), warnings
check_rail(w, got["rail"], 4.0, tight, "near")
assert min(math.dist((q["x"], q["y"], q["z"]), q["climber"]) for q in got["rail"]) >= 4.0
for bad in (None, "x", dict(SPEC, turn="a"), dict(SPEC, up=None), dict(SPEC, away_m=float("nan")), dict(SPEC, turn=True)):
    try:
        ff.follow(w, None, [(0.0, 5.0), (0.0, 12.0)], bad, SETTINGS, DRONE)
        raise AssertionError(bad)
    except ValueError:
        pass
for bad in ([], [(0, 1)], [(0, 1), (0, 1)], "ab", [(0, 1), (0, float("inf"))]):
    try:
        ff.follow(w, None, bad, SPEC, SETTINGS, DRONE)
        raise AssertionError(bad)
    except ValueError:
        pass
try:
    ff.follow(w, None, [(0.0, 5.0), (0.0, 12.0)], SPEC, dict(SETTINGS, low_m=9, high_m=4), DRONE)
    raise AssertionError("heights")
except ValueError as e:
    assert "under the lowest" in str(e)
print("never nearer than 4 m to a climber, however near the rock may be flown; bad input is a plain error OK")

# ---- many random walls, lines, asks and settings ---------------------------------------------------------------------
random.seed(3)
places = warned = exact = 0
nearest_climber = nearest_rock = math.inf
for case in range(160):
    w = wall(lean=random.choice([0.0, random.uniform(-40, 45)]), away=random.uniform(4, 30))
    s = dict(SETTINGS)
    s.update(clear_m=random.choice([0.5, 0.5, 1.5, 3.0, random.uniform(0.5, 10.0)]), relief_m=random.choice([0.0, 1.0, random.uniform(0, 4)]),
             low_m=random.uniform(1.0, 6.0))
    s["high_m"] = random.choice([60.0, 120.0, random.uniform(s["low_m"], s["low_m"] + 15.0)])
    spec = {"line": "x", "turn": random.choice([0, 30, -30, random.uniform(-85, 85)]),
            "up": random.choice([10, 0, random.uniform(-20, 60), random.uniform(-90, 90)]), "away_m": random.choice([4, 6, random.uniform(4, 15)])}
    h, x = random.uniform(-0.5, 4.0), random.uniform(-8, 8)
    line = [(x, h)]
    for _ in range(random.randint(1, 12)):       # up, with traverses and the odd step down
        x, h = x + random.uniform(-2.5, 2.5), h + random.uniform(-0.6, 4.0)
        line.append((x, h))
    got, warnings = ff.follow(w, None, line, spec, s, DRONE)
    rail = got["rail"]
    check_rail(w, rail, spec["away_m"], s, case)
    assert abs(rail[0]["climber"][0] - line[0][0]) < 1e-9 and abs(rail[-1]["climber"][0] - line[-1][0]) < 1e-9, case
    # the climber's places are the line's own, in order
    on = [w.on(q["climber"]) for q in rail]
    k = 0
    for a in line:
        while math.dist(on[k], a) > 1e-6:
            k += 1
    off = [max(abs(ff.seen_from(q)[0] - got["turn"]), abs(ff.seen_from(q)[1] - got["up"])) for q in rail]
    said = any("can't be" in x for x in warnings)
    assert said == (max(off) > 2.0), (case, max(off), warnings)          # a warning exactly where what's asked isn't had
    warned, exact = warned + said, exact + (not said)
    places += len(rail)
    nearest_climber = min(nearest_climber, min(math.dist((q["x"], q["y"], q["z"]), q["climber"]) - got["away_m"] for q in rail))
    nearest_rock = min(nearest_rock, min(w.off((q["x"], q["y"], q["z"])) - s["clear_m"] - s["relief_m"] for q in rail))
assert warned >= 30 and exact >= 30, (warned, exact)
assert nearest_climber >= 0.0 and nearest_rock >= 0.0, (nearest_climber, nearest_rock)
print(f"160 random walls and lines ({places} places, {warned} with a warning that the angle can't be had, {exact} with it all the "
      f"way): every place and the way between keeps every limit, with no jumps OK")

# ---- no line: a sheet the climber may be anywhere on -----------------------------------------------------------------
random.seed(8)
for case in range(60):
    w = wall(lean=random.choice([0.0, random.uniform(-30, 40)]))
    s = dict(SETTINGS, clear_m=random.choice([0.5, 3.0, random.uniform(0.5, 6.0)]), low_m=random.uniform(1, 4))
    spec = {"line": None, "turn": random.uniform(-85, 85), "up": random.uniform(-30, 70), "away_m": random.uniform(4, 10)}
    s0, h0 = random.uniform(-10, 5), random.uniform(0, 3)
    outline = [(s0, h0), (s0 + random.uniform(1, 15), h0 + random.uniform(1, 20)), (s0 + 0.5, h0 + 0.5)]
    got, warnings = ff.follow(w, outline, None, spec, s, DRONE)
    assert got["rail"] is None and got["line"] is None and "length_m" not in got
    sheet, box = got["sheet"], got["box"]
    assert (sheet["s0"], sheet["h0"]) == (s0, h0) and sheet["s1"] == outline[1][0] and sheet["h1"] == outline[1][1]
    asked, _ = ff.spec_of(spec)
    for i in range(201):         # a climber wandering across the sheet, corner to corner and back
        t = i / 200
        sh = (sheet["s0"] + (sheet["s1"] - sheet["s0"]) * t, sheet["h0"] + (sheet["h1"] - sheet["h0"]) * (0.5 - 0.5 * math.cos(3 * math.pi * t)))
        q, _ = ff.place(w, w.flight(sh[0], sh[1], ff.BODY_OUT_M), asked, s, DRONE)
        check_place(w, q, asked["away_m"], s, (case, "sheet"))
        for axis in "xyz":
            assert box[axis + "0"] - 0.5 <= q[axis] <= box[axis + "1"] + 0.5, (case, axis, q, box)
print("with no line: a sheet, the box the drone stays in, and every limit kept wherever on it the climber is OK")

print("ALL FLIGHTFOLLOW TESTS PASSED")
