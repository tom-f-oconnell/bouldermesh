"""Tests of the scenery passes of a drone flight (backend/flightscenery.py): that every place keeps the settings'
limits on many random walls, that what's around is seen from several places apart and not from turns on one spot, that
neighbouring views share enough to match, and that some look back at the rock.

    python3 tests/test_flightscenery.py
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import flightgeom as fg  # noqa: E402
import flightscenery as fs  # noqa: E402

DRONE = fg.DRONES["mini2"]
SETTINGS = {"drone": "mini2", "face_away_m": 8, "line_away_m": 5, "hold_away_m": 3, "clear_m": 3, "relief_m": 1, "low_m": 2,
            "high_m": 60, "overlap": 80, "side": 70, "line_views": "few", "face_views": 1, "margin_m": 1, "speed_ms": 1.5,
            "battery_min": 18, "hold_mm": 0.5, "scenery_out_m": 12}


def wall(lean=0.0, away=10.0, turn=0.0):
    return fg.Wall(fg.Camera(1.5, 66.0), away, turn_deg=turn, lean_deg=lean)


def shots_of(passes):
    return [shot for p in passes for shot in p["shots"]]


def places_of(shots):
    """The different places photos were taken from, each with its shots."""
    places = {}
    for shot in shots:
        places.setdefault((round(shot["x"], 4), round(shot["y"], 4), round(shot["z"], 4)), []).append(shot)
    return places


def toward(turn, tilt):
    """The direction a turn and tilt look in."""
    return fg.looking(turn, tilt)[2]


def looks(shot, turn, tilt, margin=1.0):
    """Whether a shot's picture has in it what's far off in a direction."""
    return fg.sees(shot, DRONE, fg.add((shot["x"], shot["y"], shot["z"]), toward(turn, tilt), 1e6), margin)


def apart(found, least=1.0, want=3):
    """Whether `want` of these places are at least `least` from each other (greedy: enough for places in rows)."""
    kept = []
    for p in found:
        if all(math.dist(p, q) >= least for q in kept):
            kept.append(p)
    return len(kept) >= want


def shared(a, b, n=5):
    """The share of a's picture that b, at the same place, has too."""
    fx, fy = fg.field(DRONE)
    right, up, ahead = fg.looking(a["turn"], a["tilt"])
    at, hits = (a["x"], a["y"], a["z"]), 0
    for i in range(n):
        for j in range(n):
            d = fg.add(fg.add(ahead, right, fx * (2 * (i + 0.5) / n - 1)), up, fy * (2 * (j + 0.5) / n - 1))
            hits += fg.sees(b, DRONE, fg.add(at, d, 1e6))
    return hits / n / n


def check(w, box, s, label):
    """Everything that must hold of one plan; returns its shots."""
    passes, warnings = fs.plan(w, box, s, DRONE)
    assert passes, (label, warnings)
    shots = shots_of(passes)
    lo, hi = DRONE["tilt"]
    for p in passes:
        assert p["kind"] == "scenery" and p["of"] is None and p["name"] and p["shots"], (label, p["name"])
    for shot in shots:
        at = (shot["x"], shot["y"], shot["z"])
        assert w.off(at) >= s["clear_m"] + s["relief_m"] - 1e-6, (label, "too near the rock", shot)
        assert s["low_m"] - 1e-6 <= shot["z"] <= s["high_m"] + 1e-6, (label, "height", shot)
        assert fs.from_face(w, box, at) <= s["scenery_out_m"] + 1e-6, (label, "too far out", shot)
        assert lo - 1e-9 <= shot["tilt"] <= hi + 1e-9 and -180 <= shot["turn"] <= 180, (label, "gimbal", shot)
        assert "at" not in shot and all(math.isfinite(shot[key]) for key in ("x", "y", "z", "turn", "tilt")), (label, shot)
    assert 80 <= len(shots) <= 250, (label, len(shots))
    places = places_of(shots)
    assert 6 <= len(places) <= 16, (label, len(places))

    # Every direction away from the rock, from along it one way round to along it the other and from the ground at
    # one's feet up to above level, is in the pictures of 3 places at least a metre from each other.
    for turn in range(90, 271, 9):
        for tilt in (-70, -62, -54, -46, -38, -30, -22, -14, -6, 2, 10, 15):
            found = [at for at, here in places.items() if any(looks(shot, turn, tilt) for shot in here)]
            assert apart(found), (label, "seen from too few places", turn, tilt, len(found))

    # At each place every view shares a quarter or more of its picture with another, and by such pairs all of the
    # place's views hang together: from the view back at the rock round to the views straight out and down.
    for at, here in places.items():
        joined, rest = [here[0]], here[1:]
        while rest:
            more = [b for b in rest if any(shared(a, b) >= 0.25 or shared(b, a) >= 0.25 for a in joined)]
            assert more, (label, "views that match nothing else at their place", at, len(rest))
            joined += more
            rest = [b for b in rest if b not in more]

    # Views that look back at the rock: one from most places, with the face well inside the picture, and near
    # square on to it (within 36 degrees, about as far round as photos of a thing still match).
    ties = [shot for shot in shots if shot.get("tie")]
    assert len(ties) >= max(3, len(places) // 2), (label, "tie views", len(ties), len(places))
    for shot in ties:
        s_at, h_at = w.on((shot["x"], shot["y"], shot["z"]))
        across = min(max(s_at, box["s0"]), box["s1"])
        targets = [w.flight(across, min(max(h, box["bottom"]), box["top"])) for h in (h_at, shot["z"] / math.cos(math.radians(w.lean)))]
        assert any(fg.sees(shot, DRONE, target, 0.7) for target in targets), (label, "a tie view without the rock", shot)
        round_by = math.degrees(math.atan2(max(box["s0"] - s_at, 0.0, s_at - box["s1"]), w.off((shot["x"], shot["y"], shot["z"]))))
        assert round_by <= 36, (label, "a tie view from too far round", round_by, shot)

    # Legs are short: a step along the rock, the block's depth and a step up at most between one place and the next.
    order = list(places)
    xs = sorted({at[0] for at in order})
    step = (xs[-1] - xs[0]) / (len(xs) - 1)
    assert step <= 4.01 or len(places) >= 14, (label, "few places for a long wall", step, len(places))
    for a, b in zip(order, order[1:]):
        assert math.dist(a, b) <= math.hypot(step, s["scenery_out_m"], fs.LEVEL_M / 2) + 1e-6, (label, "a long leg", a, b)
    assert (step > fs.WIDE_M) == any("shorter stretches" in text for text in warnings), (label, step, warnings)
    assert warnings and "walk" in warnings[0] and " m along" in warnings[0], (label, warnings)
    return shots, warnings


# The settings as they come, on an upright wall
shots, warnings = check(wall(), {"s0": -4.0, "s1": 4.0, "bottom": 0.0, "top": 8.0}, SETTINGS, "plain")
assert "behind where it was taken" in warnings[0] and "doesn't sense" in warnings[0], warnings
print(f"plain wall: {len(shots)} photos from {len(places_of(shots))} places; limits, parallax, overlap, ties OK")
print("  warning:", warnings[0])

# Walls of every sort
rng = random.Random(7)
counts = []
for n in range(60):
    kind = ("any", "tiny", "huge", "low ceiling", "leaning")[n % 5]
    lean = rng.uniform(-25, 25) if kind != "leaning" else rng.choice((-1, 1)) * rng.uniform(25, 40)
    width, height = rng.uniform(2, 30), rng.uniform(2, 40)
    s = dict(SETTINGS, clear_m=rng.uniform(1.5, 5), relief_m=rng.uniform(0, 2), low_m=rng.uniform(1, 4))
    s["scenery_out_m"] = s["clear_m"] + s["relief_m"] + rng.uniform(4, 20)
    s["high_m"] = s["low_m"] + rng.uniform(5, 100)
    if kind == "tiny":
        width, height = rng.uniform(0.5, 2), rng.uniform(1, 3)
    elif kind == "huge":
        width, height = rng.uniform(40, 120), rng.uniform(30, 110)
    elif kind == "low ceiling":
        s["high_m"] = s["low_m"] + rng.uniform(0, 1.2)
    left, bottom = rng.uniform(-width, 0), rng.choice((0.0, 0.0, rng.uniform(0, 1.5)))
    box = {"s0": left, "s1": left + width, "bottom": bottom, "top": bottom + height}
    w = wall(lean, rng.uniform(4, 30), rng.uniform(-30, 30))
    got, _ = check(w, box, s, (kind, n, round(lean), box, s))
    counts.append((len(got), kind, width, height))
small, big = min(counts), max(counts)
assert big[0] > small[0], counts
print(f"60 random walls (leaning, tiny, huge, low ceiling): {small[0]} to {big[0]} photos OK")

# The count grows with the wall
sizes = [len(shots_of(fs.plan(wall(), {"s0": 0.0, "s1": side, "bottom": 0.0, "top": side}, SETTINGS, DRONE)[0]))
         for side in (1.5, 6.0, 20.0, 60.0)]
assert sizes == sorted(sizes) and sizes[0] < sizes[-1], sizes
print(f"1.5, 6, 20 and 60 m walls: {sizes} photos OK")

# The same every time
box = {"s0": -3.0, "s1": 9.0, "bottom": 0.0, "top": 15.0}
assert fs.plan(wall(12.0), box, SETTINGS, DRONE) == fs.plan(wall(12.0), box, SETTINGS, DRONE)
print("deterministic OK")

# Nowhere to fly: nothing planned, and it says why
passes, warnings = fs.plan(wall(), box, dict(SETTINGS, scenery_out_m=3), DRONE)
assert passes == [] and len(warnings) == 1 and "distance out" in warnings[0], warnings
passes, warnings = fs.plan(wall(), box, dict(SETTINGS, low_m=10, high_m=5), DRONE)
assert passes == [] and warnings, warnings
# Hardly any room: what's planned still keeps every limit, and says what's lacking
s = dict(SETTINGS, scenery_out_m=4.5)
passes, warnings = fs.plan(wall(), box, s, DRONE)
for shot in shots_of(passes):
    at = (shot["x"], shot["y"], shot["z"])
    assert fg.Wall.off(wall(), at) >= 4 - 1e-6 and fs.from_face(wall(), box, at) <= 4.5 + 1e-6, shot
assert any("second row" in text for text in warnings), warnings
# A face wholly under the lowest flying height: no view square at it, or it says so
passes, warnings = fs.plan(wall(), {"s0": 0.0, "s1": 2.0, "bottom": 0.0, "top": 0.4}, dict(SETTINGS, low_m=30), DRONE)
assert not passes or any(shot.get("tie") for shot in shots_of(passes)) or any("square" in text for text in warnings), warnings
print("no room, little room, face out of reach OK")

print("ALL FLIGHT SCENERY TESTS PASSED")
