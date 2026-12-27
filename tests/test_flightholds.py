#!/usr/bin/env python3
"""Tests for backend/flightholds.py: the close passes on a flight's holds. No drone is flown: what's checked is that
every photo keeps the flight's limits, sees its holds, and that what's said of the result is what the numbers are.

    python3 tests/test_flightholds.py
"""
from __future__ import annotations

import math
import pathlib
import random
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import captureplan  # noqa: E402
import flightgeom as fg  # noqa: E402
import flightholds as fh  # noqa: E402
import holdsolid  # noqa: E402

DRONE = fg.DRONES["mini2"]
S = {"drone": "mini2", "face_away_m": 8.0, "line_away_m": 5.0, "hold_away_m": 3.0, "clear_m": 3.0, "relief_m": 1.0, "low_m": 2.0,
     "high_m": 60.0, "overlap": 80, "side": 70, "line_views": "few", "face_views": 1, "margin_m": 1.0, "speed_ms": 1.5,
     "battery_min": 18, "hold_mm": 0.5, "scenery_out_m": 12.0}


def at(shot: dict) -> tuple[float, float, float]:
    return shot["x"], shot["y"], shot["z"]


def a_wall(turn: float = 0.0, lean: float = 0.0) -> fg.Wall:
    return fg.Wall(fg.Camera(1.5, 66.0), 12.0, None, turn, lean)


# ---- the numbers are the repo's own
need = captureplan.NEED["detail"]
assert (fh.VIEW_DEG, fh.SIDES_DEG, fh.LADDER, fh.PHONE_M) == (need["view_deg"], need["sides_deg"], need["ladder"], need["close_m"])
assert (fh.FINE_MM, fh.COARSE_MM) == (holdsolid.FINE_MM, holdsolid.COARSE_MM)
assert abs(fg.mm_per_px(DRONE, 3.0) - 1.08) < 0.01       # a Mini 2 at 3 m
print("what a detailed hold needs, as the capture plan and the hold kits have it: OK")

# ---- the directions: straight on, and round to each side, above and below, 20 degrees between neighbours
ways = fh.views()
assert len(ways) == len(set(ways)) == 9 and (0.0, 0.0) in ways
assert {w for w in ways if w[1] == 0} == {(-40.0, 0.0), (-20.0, 0.0), (0.0, 0.0), (20.0, 0.0), (40.0, 0.0)}
assert {w for w in ways if w[0] == 0} == {(0.0, -40.0), (0.0, -20.0), (0.0, 0.0), (0.0, 20.0), (0.0, 40.0)}
print("the directions round a hold: OK")

# ---- the ladder: from the nearest out to the wider passes', no step more than twice the last
for near, wide in ((4.0, 9.0), (4.0, 4.0), (4.0, 3.0), (1.5, 13.0), (2.0, 4.0), (2.0, 4.01), (3.7, 60.0)):
    steps = fh.ladder(near, wide)
    assert steps[0] == near and abs(steps[-1] - max(near, wide)) < 1e-9, steps
    assert all(1.0 < b / a <= fh.LADDER + 1e-9 for a, b in zip(steps, steps[1:])), steps
    assert len(steps) == 1 + (math.ceil(math.log2(wide / near) - 1e-9) if wide > near * 1.001 else 0), steps
assert fh.ladder(4.0, 9.0) == [4.0, 6.0, 9.0]
print("the ladder's steps: OK")

# ---- one hold on a plain upright wall: every view, at its angle and distance
wall = a_wall()
passes, warnings = fh.plan(wall, [{"id": "h1", "name": "the crimp", "s": 1.0, "h": 6.0, "off": 0.0, "r_m": 0.1}], S, DRONE)
assert len(passes) == 1 and passes[0]["kind"] == "hold" and passes[0]["of"] == "h1" and passes[0]["holds"] == ["h1"]
shots, target = passes[0]["shots"], wall.flight(1.0, 6.0)
assert len(shots) == 9 + 3 + 3, len(shots)       # the nearest views, and the ladder's two steps out to the face's 8 m (+ relief)
assert all(s["at"] == [1.0, 6.0] for s in shots)
far = [math.dist(at(s), target) for s in shots]
assert abs(far[4] - 4.0) < 1e-3 and abs(passes[0]["away_m"] - 4.0) < 0.01          # straight on: clear_m in front of relief_m
assert abs(passes[0]["mm_px"] - fg.mm_per_px(DRONE, 4.0)) < 0.01
seen = set()
for s in shots[:9]:
    d = fg.unit(fg.add(at(s), target, -1.0))
    seen.add((round(math.degrees(math.atan2(d[0], d[1])) / 20) * 20, round(math.degrees(math.asin(d[2])) / 20) * 20))
assert seen == {(int(a), int(b)) for a, b in fh.views()}, seen
rungs = sorted({round(f, 1) for f in far[9:]} | {round(far[4], 1)})
assert rungs == [4.0, 6.0, 9.0], rungs
assert any(abs(f - 6.0) < 1e-3 for f in far[9:]) and any(abs(f - 9.0) < 1e-3 for f in far[9:]), far
print("one hold's views and ladder: OK")

# ---- what's said: the numbers a group gets, what that makes, what would be needed, and the phone's close-ups
said = warnings[0]
assert said.startswith("the crimp: 1.4 mm a pixel, from 4.0 m"), said
assert "triangles of about 14 mm" in said and "only that a hold bulges" in said and "3.6 mm" in said and "without its small edges" in said
need_m = fg.away_for(DRONE, 0.5)
assert f"{need_m:.1f} m from the hold for it" in said and "0.5 mm a pixel asked for" in said and "kept 4.0 m away" in said, said
assert "phone app's close-ups" in said and "15 cm" in said
assert f"{fg.away_for(DRONE, 0.4):.1f} m for triangles of 1 mm" in said
nums = [float(v) for v in re.findall(r"(\d+\.\d+) mm a pixel", said)]
assert abs(nums[0] - passes[0]["mm_px"]) < 0.06
# asked for what it can do, nothing is said to be missed; and it goes no nearer than what's asked needs
easy = {**S, "hold_mm": 2.0}
p2, w2 = fh.plan(wall, [{"id": "h1", "name": "the crimp", "s": 1.0, "h": 6.0, "off": 0.0, "r_m": 0.1}], easy, DRONE)
assert abs(p2[0]["away_m"] - fg.away_for(DRONE, 2.0)) < 0.01 and abs(p2[0]["mm_px"] - 2.0) < 0.01
assert len(w2) == 1 and "asked for" not in w2[0] and "2.0 mm a pixel" in w2[0], w2
# asked to go nearer than is safe, it doesn't
near = {**S, "hold_away_m": 0.5, "hold_mm": 0.1}
p3, w3 = fh.plan(wall, [{"id": "h1", "name": "x", "s": 1.0, "h": 6.0, "off": 0.0, "r_m": 0.1}], near, DRONE)
assert min(wall.off(at(s)) for s in p3[0]["shots"]) >= 4.0 - 1e-6 and "0.1 mm a pixel asked for" in w3[0]
print("what's said of each group: OK")

# ---- a hold that stands out is kept clear of itself, and nearer ones share pictures
proud = [{"id": "a", "name": "A", "s": 0.0, "h": 5.0, "off": 1.6, "r_m": 0.1}]       # further out than relief_m says rock may be
p4, _ = fh.plan(wall, proud, S, DRONE)
tip = wall.flight(0.0, 5.0, 1.6)
assert min(math.dist(at(s), tip) for s in p4[0]["shots"]) >= 3.0 - 1e-6
assert min(wall.off(at(s)) for s in p4[0]["shots"]) >= 4.0 - 1e-6 and abs(p4[0]["away_m"] - 3.0) < 0.01     # straight on: 3 m off its tip
close = [{"id": f"h{i}", "name": f"H{i}", "s": 0.4 * i, "h": 4.0 + 0.4 * i, "off": 0.0, "r_m": 0.1} for i in range(5)]
p5, w5 = fh.plan(wall, close + [{"id": "far", "name": "Far", "s": 9.0, "h": 14.0, "off": 0.0, "r_m": 0.1}], S, DRONE)
assert [len(p["holds"]) for p in p5] == [5, 1] and p5[0]["name"] == "H0, H1 and 3 more" and len(w5) == 2
assert len(p5[0]["shots"]) <= 15        # five holds, one hold's worth of photos
print("a hold standing out, and holds near each other: OK")

# ---- random walls, holds and settings: every limit kept, every hold seen, the ladder tied
random.seed(11)
count = groups = lost = 0
for trial in range(300):
    wall = a_wall(random.uniform(-30, 30), random.uniform(-25, 30))
    s = {**S, "clear_m": random.uniform(1.5, 5.0), "relief_m": random.uniform(0.0, 2.0), "hold_away_m": random.uniform(1.0, 6.0),
         "hold_mm": random.choice([0.3, 0.5, 1.0, 2.0]), "low_m": random.uniform(1.0, 3.0), "high_m": random.uniform(15.0, 60.0),
         "face_away_m": random.uniform(5.0, 15.0), "line_away_m": random.uniform(3.0, 8.0)}
    holds = [{"id": f"h{i}", "name": f"hold {i}", "s": random.uniform(-8, 8), "h": random.uniform(0.3, 20.0),
              "off": random.choice([0.0, 0.0, random.uniform(-0.5, 1.5)]), "r_m": random.uniform(0.03, 0.3)} for i in range(random.randint(1, 12))]
    passes, warnings = fh.plan(wall, holds, s, DRONE)
    points = {h["id"]: wall.flight(h["s"], h["h"], h["off"]) for h in holds}
    served = [i for p in passes for i in p["holds"]]
    assert len(served) == len(set(served)) and set(served) <= set(points)
    assert len(warnings) >= len(passes)
    for h in holds:     # each hold is in a pass, or said to have none
        assert h["id"] in served or any("no close pass" in w and h["name"] in w for w in warnings) or \
            any("no close pass" in w and "more" in w for w in warnings), (h, warnings)
    for p in passes:
        groups += 1
        assert p["shots"] and p["kind"] == "hold" and p["of"] == p["holds"][0]
        nearest = min(math.dist(at(o), points[i]) for o in p["shots"] for i in p["holds"])
        for o in p["shots"]:
            count += 1
            q = at(o)
            assert wall.off(q) >= s["clear_m"] + s["relief_m"] - 1e-6, (wall.off(q), s)
            assert s["low_m"] - 1e-6 <= q[2] <= s["high_m"] + 1e-6
            assert DRONE["tilt"][0] - 1e-6 <= o["tilt"] <= DRONE["tilt"][1] + 1e-6
            assert all(math.dist(q, x) >= s["clear_m"] - 1e-6 for x in points.values())       # from every hold, proud or not
            assert all(fg.sees(o, DRONE, points[i]) for i in p["holds"]), "a hold of the group isn't in its picture"
            again, moved = fg.safe(q, wall.flight(o["at"][0], o["at"][1], 0.0), wall, DRONE, s)
            assert again is not None and not moved          # flightgeom has nothing to move
        # the nearest photo is no nearer than the settings and the asked-for fineness say
        assert nearest >= min(s["clear_m"], fg.away_for(DRONE, s["hold_mm"])) - 1e-6
        said = next(w for w in warnings if w.startswith(p["name"] + ": ") and "mm a pixel, from" in w)
        assert f"{p['mm_px']:.1f} mm a pixel" in said and f"from {p['away_m']:.1f} m" in said
        assert ("asked for" in said) == (p["mm_px"] > s["hold_mm"] * 1.05), (said, s["hold_mm"])
        if "asked for" in said:
            assert f"be {fg.away_for(DRONE, s['hold_mm']):.1f} m from the hold" in said and "phone app's close-ups" in said
        # the ladder: sorted by distance from the group's middle, no photo more than twice as far as the one before
        middle = wall.flight(o["at"][0], o["at"][1], max(0.0, max(h["off"] for h in holds if h["id"] in p["holds"])))
        ds = sorted(math.dist(at(o), middle) for o in p["shots"])
        assert all(b / a <= 2.0 + 1e-6 for a, b in zip(ds, ds[1:])), ds
    lost += sum("can't be flown" in w for w in warnings)
assert count > 3000 and groups > 300
print(f"{count} photos of {groups} groups on 300 random walls keep every limit ({lost} groups lost some views): OK")

# ---- nothing to do, and holds with no place
assert fh.plan(a_wall(), [], S, DRONE) == ([], [])
assert fh.plan(a_wall(), [{"id": "x", "name": "x", "s": None, "h": 2.0}], S, DRONE) == ([], [])
# a hold under the lowest flying height on an overhang still gets what views can be had, or is said to get none
p6, w6 = fh.plan(a_wall(0, 30), [{"id": "low", "name": "Low", "s": 0.0, "h": 0.2, "off": 0.0, "r_m": 0.1}], {**S, "low_m": 6.0}, DRONE)
assert (p6 and all(o["z"] >= 6.0 - 1e-6 for o in p6[0]["shots"])) or "no close pass" in w6[0]
print("no holds, and holds out of reach: OK")
print("ALL FLIGHTHOLDS TESTS PASSED")
