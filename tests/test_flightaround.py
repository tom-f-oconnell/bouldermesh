"""Tests of the passes that fly all the way round a boulder (backend/flightaround.py): that on many random boulders and
settings every photo's place AND every straight leg between one place and the next keeps relief_m + clear_m from the
footprint (or is that far above the top), within the flying heights and the gimbal's tilt; that each part of the
boulder's sides is in at least three photos at the default settings; and what it says when it can't be sure.

    python3 tests/test_flightaround.py
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import flightaround as fa  # noqa: E402
import flightgeom as fg  # noqa: E402

DRONE = fg.DRONES["mini2"]
SETTINGS = {"drone": "mini2", "face_away_m": 8, "line_away_m": 5, "hold_away_m": 3, "clear_m": 3, "relief_m": 1, "low_m": 2,
            "high_m": 60, "overlap": 80, "side": 70, "line_views": "few", "face_views": 1, "margin_m": 1, "speed_ms": 1.5,
            "battery_min": 18, "hold_mm": 0.5, "scenery_out_m": 12, "side_m": 15}
LEG_STEP_M = 0.05       # legs are looked at this often along them


def wall(lean=0.0, away=10.0, turn=0.0):
    return fg.Wall(fg.Camera(1.5, 66.0), away, turn_deg=turn, lean_deg=lean)


def box(s0, s1, h0, h1):
    return [(s0, h0), (s1, h0), (s1, h1), (s0, h1)]


def shots_of(passes):
    return [shot for p in passes for shot in p["shots"]]


def top_of(w, outline):
    return max(h for _, h in outline) * math.cos(math.radians(w.lean))


def check_safe(passes, shape, top, s, what):
    """Every place, and every leg between consecutive places sampled densely, keeps the limits. Returns the nearest."""
    least = s["clear_m"] + s["relief_m"]
    shots = shots_of(passes)
    lo, hi = DRONE["tilt"]
    nearest = math.inf
    for q in shots:
        assert lo - 1e-9 <= q["tilt"] <= hi + 1e-9, (what, q)
        assert -180.0 <= q["turn"] <= 180.0 and all(math.isfinite(q[k]) for k in ("x", "y", "z", "turn", "tilt")), (what, q)
    for a, b in zip(shots, shots[1:] + shots[-1:]):
        pa, pb = (a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])
        n = max(int(math.dist(pa, pb) / LEG_STEP_M), 1)
        for i in range(n + 1):
            p = tuple(pa[k] + (pb[k] - pa[k]) * i / n for k in range(3))
            assert s["low_m"] - 1e-6 <= p[2] <= s["high_m"] + 1e-6, (what, p)
            out = fa.outside(shape, p[:2])
            assert out >= least - 1e-6 or p[2] >= top + least - 1e-6, (what, "too near", p, out, least, top)
            assert fa.clear(p, shape, top, s), (what, p)
            if p[2] < top + least:
                nearest = min(nearest, out)
    return nearest


# ---- the shapes' own arithmetic ---------------------------------------------------------------------------------------
square = fa.hull([(0, 0), (2, 0), (2, 2), (0, 2), (1, 1), (1, 0)])
assert sorted(square) == [(0, 0), (0, 2), (2, 0), (2, 2)], square
assert fa.outside(square, (1, 1)) == 0.0 and abs(fa.outside(square, (5, 1)) - 3) < 1e-9
assert abs(fa.outside(square, (5, 6)) - 5) < 1e-9
assert fa.leg_outside(square, (-1, 1), (3, 1)) == 0.0                   # straight through it
assert abs(fa.leg_outside(square, (3, -1), (-1, 3 - 4)) - 1) < 1e-9     # along one side, 1 m off
assert abs(fa.leg_outside(square, (4, 1), (1, 4)) - math.sqrt(2) / 2 * 1) < 1e-9     # past a corner
print("hull, distances from a footprint, legs past it OK")

# ---- defaults: a 3 m boulder ------------------------------------------------------------------------------------------
w = wall()
outline = box(-1.5, 1.5, 0.0, 3.0)
passes, warnings, ground = fa.passes(w, outline, {"depth_m": None, "over": True, "footprint": None}, SETTINGS, DRONE)
shape = [tuple(p) for p in ground]
assert sorted(shape) == [(-1.5, -3.0), (-1.5, 0.0), (1.5, -3.0), (1.5, 0.0)], shape         # as deep as it's wide, behind the plane
assert all(p["kind"] == "around" and p["of"] is None and p["shots"] for p in passes)
assert all("target" in q and "at" not in q for q in shots_of(passes))
assert any("guess" in x and "far side" in x for x in warnings), warnings
assert any("doesn't sense" in x for x in warnings), warnings
nearest = check_safe(passes, shape, 3.0, SETTINGS, "default")
assert nearest >= 4.0, nearest
names = [p["name"] for p in passes]
assert names[-2:] == ["Round the boulder, looking down", "Over the boulder's top"], names
down = passes[-2]["shots"]
assert down[0].get("via") and all(-60.0 - 1e-6 <= q["tilt"] <= -45.0 + 1e-6 for q in down[1:]), [q["tilt"] for q in down]
assert all(q["tilt"] == -90.0 and q["z"] >= 3.0 + 4.0 for q in passes[-1]["shots"])
# rings: each at one height, all the way round (every direction from the middle, no gap over 60 degrees)
for p in passes[:-2]:
    assert len({round(q["z"], 6) for q in p["shots"]}) == 1, p["name"]
    angles = sorted(math.degrees(math.atan2(q["y"] + 1.5, q["x"])) for q in p["shots"])
    gaps = [b - a for a, b in zip(angles, angles[1:])] + [angles[0] + 360 - angles[-1]]
    assert max(gaps) < 60, (p["name"], max(gaps))
# the way from a ring to the next is straight up
for a, b in zip(passes[:-2], passes[1:-2]):
    assert math.dist((a["shots"][-1]["x"], a["shots"][-1]["y"]), (b["shots"][0]["x"], b["shots"][0]["y"])) < 1e-9
print(f"a 3 m boulder: {len(shots_of(passes))} photos in {len(passes)} passes, nearest {nearest:.2f} m, rings, over OK")

no_over, _, _ = fa.passes(w, outline, {"depth_m": 2.0, "over": False}, SETTINGS, DRONE)
assert all(p["name"].startswith("Round the boulder, ") and "down" not in p["name"] for p in no_over)
assert max(q["z"] for q in shots_of(no_over)) <= 3.0
print("without over: rings only OK")


# ---- coverage: each part of the sides in 3 photos at least, at default settings ---------------------------------------
def coverage(passes, shape, foot, top):
    """The fewest photos any place on the boulder's sides is in: in the picture, and seen from its own side of the
    rock no more than 65 degrees off square on."""
    shots = shots_of(passes)
    fewest, n = math.inf, len(shape)
    for i in range(n):
        a, b = shape[i], shape[(i + 1) % n]
        length = math.dist(a, b)
        nrm = ((b[1] - a[1]) / length, -(b[0] - a[0]) / length)
        for j in range(max(int(length / 0.3), 1) + 1):
            t = j / max(int(length / 0.3), 1)
            for l in range(7):
                p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, foot + (top - foot) * l / 6)
                seen = 0
                for q in shots:
                    d = (q["x"] - p[0], q["y"] - p[1], q["z"] - p[2])
                    square_on = (d[0] * nrm[0] + d[1] * nrm[1]) / math.sqrt(fg.dot(d, d))
                    seen += square_on >= math.cos(math.radians(65.0)) and fg.sees(q, DRONE, p)
                fewest = min(fewest, seen)
    return fewest


random.seed(11)
worst = math.inf
for case in range(40):
    width, height = random.uniform(1.0, 12.0), random.uniform(1.0, 10.0)
    left = random.uniform(-4.0, 2.0)
    outline = box(left, left + width, 0.0, height)
    w = wall(lean=random.choice([0.0, 0.0, random.uniform(-15, 20)]))
    depth = random.choice([None, random.uniform(1.0, 10.0)])
    over = random.random() < 0.5
    passes, _, ground = fa.passes(w, outline, {"depth_m": depth, "over": over}, SETTINGS, DRONE)
    shape = [tuple(p) for p in ground]
    rings = [p for p in passes if p["name"][-2:] == "up"]
    fewest = coverage(rings, shape, 0.0, top_of(w, outline))
    assert fewest >= 3, (case, width, height, depth, w.lean, fewest)
    worst = min(worst, fewest)
print(f"40 random boulders at default settings: every place on the sides is in {worst} photos or more OK")

# ---- safety: random boulders, footprints and settings ------------------------------------------------------------------
random.seed(5)
count = shots = tight = overs = 0
closest_margin = math.inf
for case in range(150):
    width, height = random.uniform(0.6, 18.0), random.uniform(0.5, 14.0)
    left, foot = random.uniform(-10.0, 4.0), random.choice([0.0, 0.0, random.uniform(-0.5, 1.5)])
    outline = [(left, foot), (left + width, foot + random.uniform(0, 0.5)), (left + width * random.random(), foot + height),
               (left + width * 0.1, foot + height * 0.6)]
    w = wall(lean=random.choice([0.0, random.uniform(-30, 40)]), away=random.uniform(4, 25))
    s = dict(SETTINGS)
    s.update(clear_m=random.choice([0.5, 0.5, 0.75, 1.5, 3.0, random.uniform(0.5, 8.0)]), relief_m=random.choice([0.0, 1.0, random.uniform(0, 4)]),
             face_away_m=random.choice([2.0, 8.0, random.uniform(2.0, 25.0)]), low_m=random.uniform(1.0, 5.0),
             overlap=random.uniform(50, 95), side=random.uniform(40, 95))
    s["high_m"] = random.choice([60.0, 120.0, random.uniform(s["low_m"], s["low_m"] + 12.0)])
    boulder = {"depth_m": random.choice([None, random.uniform(0.5, 15.0)]), "over": random.random() < 0.7}
    if case % 3 == 0:       # a mesh's own footprint: any points on the ground
        cx, cy, r = left + width / 2, -random.uniform(0.5, 6.0), random.uniform(0.5, 8.0)
        boulder["footprint"] = [[cx + r * random.uniform(-1, 1), cy + r * random.uniform(-1, 1)] for _ in range(random.randint(3, 40))]
    passes, warnings, ground = fa.passes(w, outline, boulder, s, DRONE)
    shape = [tuple(p) for p in ground]
    assert passes and warnings, case
    assert shape == fa.hull(shape) and len(shape) >= 3, case      # convex, as the file's rules need it
    if boulder.get("footprint"):
        assert all(fa.outside(shape, p) < 1e-9 for p in boulder["footprint"]), case
        assert not any("guess" in x for x in warnings) and any("mesh" in x for x in warnings), warnings
    else:
        assert any("guess" in x for x in warnings), warnings
        # the photo's side of the boulder, wherever the leaning plane has it, is inside the footprint
        for sx, h in outline:
            p = w.flight(sx, h)
            assert fa.outside(shape, p[:2]) < 1e-9, (case, p)
    top = top_of(w, outline)
    least = s["clear_m"] + s["relief_m"]
    nearest = check_safe(passes, shape, top, s, case)
    closest_margin = min(closest_margin, nearest - least)
    if boulder["over"]:
        said = any("Nothing is flown above" in x for x in warnings)
        has = any(p["name"] == "Over the boulder's top" for p in passes)
        assert said != has, (case, warnings)
        assert said == (top + least > s["high_m"] + 1e-9), (case, top, least, s["high_m"])
        overs += has
        for p in passes:
            if p["name"] == "Over the boulder's top":
                assert all(q["z"] >= top + least - 1e-9 and q["tilt"] == -90.0 for q in p["shots"]), case
            if p["name"] == "Round the boulder, looking down":
                assert all(q["z"] >= top + least - 1e-9 for q in p["shots"]), case
                assert all(-60 - 1e-6 <= q["tilt"] <= -45 + 1e-6 for q in p["shots"] if not q.get("via")), case
    # each photo looks at the boulder: its target is on the footprint (straight down: in the box round it) and in the picture
    for q in shots_of(passes):
        if q["tilt"] == -90.0:
            assert min(p[0] for p in shape) - 1e-9 <= q["x"] <= max(p[0] for p in shape) + 1e-9, (case, q)
            assert min(p[1] for p in shape) - 1e-9 <= q["y"] <= max(p[1] for p in shape) + 1e-9, (case, q)
        else:
            assert fa.outside(shape, q["target"][:2]) < 1e-6, (case, q)
        assert fg.sees(q, DRONE, q["target"], 0.75), (case, q)
    count, shots, tight = count + 1, shots + len(shots_of(passes)), tight + (s["clear_m"] < 1.0)
assert count >= 100 and tight >= 30 and overs >= 30, (count, tight, overs)
assert closest_margin >= 0.0, closest_margin
print(f"{count} random boulders ({tight} with clear_m under 1 m, {overs} flown over): {shots} places and every leg between them "
      f"keep the limits; the nearest is {closest_margin * 100:.1f} cm more than needed OK")

# ---- clear_m 0.5, relief 0: the tightest allowed, flown as near as that ----------------------------------------------
s = dict(SETTINGS, clear_m=0.5, relief_m=0.0, face_away_m=0.5, low_m=1.0)
w = wall()
outline = box(0.0, 2.0, 0.0, 2.5)
passes, _, ground = fa.passes(w, outline, {"depth_m": 1.0, "over": True}, s, DRONE)
nearest = check_safe(passes, [tuple(p) for p in ground], 2.5, s, "tight")
assert 0.5 <= nearest < 0.56, nearest         # legs cut corners: the ring went out just enough for them
print(f"clear_m 0.5 with no relief: legs come to {nearest:.3f} m, never under 0.5 OK")

# ---- what can't be flown says so ---------------------------------------------------------------------------------------
s = dict(SETTINGS, high_m=5.0)
passes, warnings, ground = fa.passes(wall(), box(-2, 2, 0, 14), {"depth_m": 3.0, "over": True}, s, DRONE)
assert any("Nothing is flown above" in x for x in warnings) and any("above the highest flying height" in x for x in warnings), warnings
assert max(q["z"] for q in shots_of(passes)) <= 5.0
check_safe(passes, [tuple(p) for p in ground], 14.0, s, "low ceiling")
passes, warnings, ground = fa.passes(wall(), box(-2, 2, 0, 3), {"depth_m": 3.0, "over": True}, dict(SETTINGS, low_m=9, high_m=4), DRONE)
assert passes == [] and len(ground) == 4 and any("under the lowest" in x for x in warnings), warnings
for bad, words in ((dict(depth_m=-1), "depth"), (dict(depth_m="deep"), "depth"), (dict(footprint=[[0, 0], [1, 1]]), "footprint"),
                   (dict(footprint=[[0, 0], [1, 1], [2, 2]]), "footprint"), (dict(footprint="x"), "footprint"),
                   (dict(footprint=[[0, 0], [1, float("nan")], [2, 0]]), "footprint")):
    try:
        fa.passes(wall(), box(-2, 2, 0, 3), bad, SETTINGS, DRONE)
        raise AssertionError(bad)
    except ValueError as e:
        assert words in str(e), (bad, e)
for bad in ([], [(0, 0)], [(0, 0), (0, 3)], [(0, 0), (3, 0)], None, [(0, "a"), (1, 2)]):
    try:
        fa.passes(wall(), bad, {"depth_m": 2}, SETTINGS, DRONE)
        raise AssertionError(bad)
    except ValueError as e:
        assert "outline" in str(e), (bad, e)
_, warnings, _ = fa.passes(wall(), box(-2, 2, 0, 3), {"footprint": [[5, -1], [9, -1], [9, -4], [5, -4]]}, SETTINGS, DRONE)
assert any("out of place" in x for x in warnings), warnings
print("ceilings, impossible settings, bad boulders and misplaced footprints are said plainly OK")

print("ALL FLIGHTAROUND TESTS PASSED")
