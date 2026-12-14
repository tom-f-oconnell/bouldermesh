#!/usr/bin/env python3
"""Climbs' lines from their videos' climbers (betalines.py): runs, the line videos agree on with the ones that are off
left out, laying it on a mesh, where its name goes, and when lines are made again. On tracks and a wall built here.
Offline.

    python3 tests/test_betalines.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping")
    sys.exit(0)
import beta  # noqa: E402
import betalines as bl  # noqa: E402

rng = np.random.default_rng(7)
SIZE = 4.0


def track(points, t0=0.0, wobble=0.03, each=6):
    """A centre track along the straight legs between points: each leg `each` frames, half a second apart, wobbling."""
    out, t = [], t0
    for i, (a, b) in enumerate(zip(points, points[1:])):
        for k in range(each + (i == len(points) - 2)):     # the last leg to its end
            p = np.asarray(a, float) + (np.asarray(b, float) - a) * k / each + rng.normal(0, wobble, 3) * [1, 1, 0]
            out.append([round(t, 2), *p])
            t += 0.5
    return out


# ---- runs: pieces joined over a moment's gap, apart over a jump; standing, and there and back, aren't climbs
up = track([[1, 0.5, 0], [1, 2, 0]])
on = track([[1, 2.1, 0], [1, 3.5, 0]], t0=up[-1][0] + 2)                    # lost for 2 s, found again just above
far = track([[3, 0.5, 0], [3, 3, 0]], t0=on[-1][0] + 1)                     # found again 2 away: another run
got = bl.runs([up, on, far], SIZE)
assert len(got) == 2, [len(r) for r in got]
assert abs(got[0][0][1] - 0.5) < 0.15 and abs(got[0][-1][1] - 3.5) < 0.15, "the first two pieces are one run, bottom to top"
steps = np.linalg.norm(np.diff(got[0], axis=0), axis=1)
assert np.allclose(steps, steps[0], rtol=0.2) and abs(steps[0] - bl.STEP * SIZE) < 0.4 * bl.STEP * SIZE, "points evenly along it"
assert bl.runs([track([[2, 1, 0], [2.05, 1.02, 0], [2, 1, 0], [2.03, 1, 0]], each=10)], SIZE) == [], "standing"
assert bl.runs([track([[2, 1, 0], [2, 3, 0], [2, 1.1, 0]])], SIZE) == [], "up and back down ends up nowhere"
assert bl.runs([], SIZE) == [] and bl.runs([[[0, 0, 0, 0]]], SIZE) == []
# lost for longer and found further off: one run if that's on up the way it was going, not if it's back down (a fall)
low = track([[1, 0.5, 0], [1, 2, 0]], wobble=0.01)
onward = track([[1.1, 2.9, 0], [1.1, 3.6, 0]], t0=low[-1][0] + 8, wobble=0.01)
fell = track([[1, 1.1, 0], [1, 0.8, 0]], t0=low[-1][0] + 8, wobble=0.01)
across = track([[1.9, 2.0, 0], [2.6, 2.0, 0]], t0=low[-1][0] + 8, wobble=0.01)
assert len(bl.runs([low, onward], SIZE)) == 1 and bl.runs([low, onward], SIZE)[0][-1][1] > 3.4, "0.9 further up, 8 s later: carried on"
assert len(bl.runs([low, fell], SIZE)) == 1 and bl.runs([low, fell], SIZE)[0][-1][1] > 1.8, "found again below, going down: not part of it (and too short to be a run)"
assert bl.runs([low, across], SIZE)[0][-1][0] < 1.3, "off to the side: not the way it was going"
assert not bl._joins(low, track([[1.1, 2.9, 0], [1.1, 3.6, 0]], t0=low[-1][0] + 12), SIZE), "too long after"
assert not bl._joins(low, track([[1.0, 3.5, 0], [1.0, 3.9, 0]], t0=low[-1][0] + 8), SIZE), "too far off (over JOIN_JUMP of the rock)"

# ---- a climb's line: where its videos agree. Three go up x = 1; one of them walks in from the right first; a fourth
# is off on its own (another climb, or matched to the wrong place); one of both this climb and another agrees too
walked = [track([[3.2, 0.5, 0], [1, 0.5, 0], [1, 3.5, 0]], each=8)]
videos = [{"url": "a1", "centre": walked},
          {"url": "a2", "centre": [track([[1.05, 0.6, 0], [0.95, 3.4, 0]], each=14)]},
          {"url": "a3", "centre": [track([[0.95, 0.5, 0], [1.05, 2.0, 0]], each=8), track([[1.05, 2.1, 0], [1, 3.5, 0]], t0=6, each=8)]},
          {"url": "off", "centre": [track([[3.5, 0.5, 0], [3.6, 3.5, 0]], each=14)]},
          {"url": "both", "centre": [track([[1, 0.6, 0], [1, 3.3, 0]], each=14)]},
          {"url": "b1", "centre": [track([[2, 0.5, 0], [2.6, 3.0, 0]], each=14), track([[2.2, 0.4, 0], [2.25, 0.45, 0]], t0=30)]},
          {"url": "noise", "centre": []}]
of = {"A": ["a1", "a2", "a3", "off", "both"], "B": ["b1", "both"], "C": ["both"], "D": []}
found = bl.lines(videos, of, SIZE)
assert set(found) == {"A", "B"}, f"C's only video is of two climbs, D has none: {set(found)}"
A = found["A"]["points"]
assert np.abs(A[:, 0] - 1).max() < 0.2, f"up x = 1, without the walk in or the video that's off: {A[:, 0].min():.2f}..{A[:, 0].max():.2f}"
assert min(A[0][1], A[-1][1]) < 0.8 and max(A[0][1], A[-1][1]) > 3.2, "from its bottom to its top"
assert (found["A"]["videos"], found["A"]["agree"]) == (5, 4), found["A"]
wobble = np.abs(np.diff(A[:, 0], 2)).max()
assert wobble < 0.02, f"smooth: no one video's wobble ({wobble:.3f})"
B = found["B"]["points"]
assert (found["B"]["videos"], found["B"]["agree"]) == (2, 1), "the video of both climbs goes up A, not B"
assert abs(B[0][0] - 2) < 0.2 and abs(B[-1][0] - 2.6) < 0.2 and len(B) > 20, "one video of its own: its run that goes somewhere"

# two videos that never agree: the one that ends up furthest, rather than none
apart = bl.climb_line([bl.runs([track([[0.5, 0.5, 0], [0.5, 1.5, 0]], each=10)], SIZE)], [], SIZE)
assert apart is not None and apart["agree"] == 1
two = bl.climb_line([bl.runs([track([[0.5, 0.5, 0], [0.5, 1.5, 0]], each=10)], SIZE), bl.runs([track([[3, 0.5, 0], [3, 3.5, 0]], each=14)], SIZE)], [], SIZE)
assert abs(two["points"][:, 0].mean() - 3) < 0.1 and (two["videos"], two["agree"]) == (2, 1), two
assert bl.climb_line([], [bl.runs(walked, SIZE)], SIZE) is None and bl.climb_line([[]], [], SIZE) is None

# one video: a long way along the ground by the start, then the climb, shorter, with a gap between. The climb is the
# line, as it's where the video's holds are; without holds to go by, it's the run that ends up furthest
ground = [track([[0.3, 0.3, 0], [3.3, 0.35, 0]], each=14), track([[3.3, 1.2, 0], [3.3, 3.0, 0]], t0=40, each=10)]
up = [{"p": [3.3, y, 0]} for y in (1.2, 1.8, 2.4, 3.0)]
by_holds = bl.lines([{"url": "g", "centre": ground, "holds": up + [{"p": [0.3, 0.3, 0], "stray": True}]}], {"G": ["g"]}, SIZE, 0.5)["G"]["points"]
assert np.abs(by_holds[:, 0] - 3.3).max() < 0.1 and np.ptp(by_holds[:, 1]) > 1.5, "the climb, not the walk along the ground"
no_holds = bl.lines([{"url": "g", "centre": ground}], {"G": ["g"]}, SIZE, 0.5)["G"]["points"]
assert np.ptp(no_holds[:, 0]) > 2.5, "no holds: the run that ends up furthest, as before"
rs = bl.runs(ground, SIZE)
assert [bl.held(r, [h["p"] for h in up], 0.5) for r in rs] == [False, True] and bl.held(rs[0], [], 0.5)
none_held = bl.climb_line([rs], [], SIZE, [[False, False]])
assert none_held is not None and np.ptp(none_held["points"][:, 0]) > 2.5, "no run its holds are along: still the furthest"

# past where videos agree, one's run is kept while it carries on the same way (seen for longer: on up the climb)
longer = bl.climb_line([bl.runs([track([[1, 0.5, 0], [1, 3.6, 0]], each=16)], SIZE), bl.runs([track([[1, 0.5, 0], [1, 2.0, 0]], each=10)], SIZE)], [], SIZE)
assert longer["points"][:, 1].max() > 3.3, "the top only one video shows is kept"

# a short end doubling back is cut off; a line that's a real there-and-back isn't
hook = np.array([[0, y, 0] for y in np.linspace(0, 3, 31)] + [[0.05, y, 0] for y in np.linspace(2.9, 2.7, 3)])
assert len(bl._unhooked(hook)) == 31 and np.allclose(bl._unhooked(hook[::-1])[0], [0, 3, 0])
vee = np.array([[x, abs(x), 0] for x in np.linspace(-1, 1, 41)])
assert len(bl._unhooked(vee)) == 41

# ---- on the mesh: a wall at z = 0 with a bulge, points off it put back on it, with its normal
n = 81
gx, gy = np.meshgrid(np.linspace(0, 4, n), np.linspace(0, 4, n), indexing="ij")
V = np.stack([gx.ravel(), gy.ravel(), 0.3 * np.exp(-((gx.ravel() - 3) ** 2 + (gy.ravel() - 3) ** 2) / 0.5)], axis=1)
idx = np.arange(n * n).reshape(n, n)
F = np.concatenate([np.stack([idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()], axis=1),
                    np.stack([idx[:-1, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()], axis=1)])
size = beta.rock_size(V)
assert abs(size - 3.6) < 0.05, size
surface = bl.Surface(V, F, bl.PATCH * size)
for _ in range(40):     # the grid finds what going through every vertex does
    p = np.array([rng.uniform(-1, 5), rng.uniform(-1, 5), rng.uniform(-2, 2)])
    brute = np.linalg.norm(V - p, axis=1)
    assert np.isclose(np.linalg.norm(V[surface.nearest(p, 0.05)] - p), brute.min(), rtol=1e-5)
    h = rng.uniform(0.05, 0.6)
    inside = surface.within(p, h)
    assert inside is None or set(inside.tolist()) == set(np.flatnonzero((np.abs(V - p) <= h).all(axis=1)).tolist())
P, N = surface.drape(A + [0, 0, 0.15], size)
assert np.abs(P[:, 2]).max() < 0.01 and np.allclose(P[:, :2], A[:, :2], atol=0.01), "straight back onto the wall"
assert np.allclose(np.abs(N[:, 2]), 1, atol=0.01) and np.allclose(np.linalg.norm(N, axis=1), 1)
bulge, bn = surface.drape(np.array([[3.0, 3.0, 0.5], [2.7, 3.0, 0.5]]), size)
assert 0.25 < bulge[0][2] < 0.31 and abs(bn[1][0]) > 0.15, "onto the bulge, whose side leans"

# ---- where a line's name goes: along its middle, away from the other lines
line = np.array([[1, y, 0] for y in np.linspace(0, 4, 41)])
assert bl.label_at(line, []) == 22
near_top = np.array([[1.1, y, 0] for y in np.linspace(2.5, 4, 16)])
at = bl.label_at(line, [near_top])
assert 12 <= at <= 16, f"by its lower part, the other line being by its upper: {at}"

# ---- holds by the lines: those further than a reach from their climb's line are off, and the rest's roles given again
held = lambda limb, t0, t1: {"limb": limb, "t0": t0, "t1": t1}  # noqa: E731
found_holds = [
    {"id": 0, "role": "start", "p": [3.4, 0.4, 0], "contacts": [held("lh", 0, 1), held("rh", 0, 1)]},     # a touch of the rock, walking in
    {"id": 1, "role": "hand", "p": [0.8, 0.7, 0], "contacts": [held("lh", 5, 8)]},
    {"id": 2, "role": "hand", "p": [1.3, 0.9, 0], "contacts": [held("rh", 5, 9)]},
    {"id": 3, "role": "hand", "p": [0.9, 2.0, 0], "contacts": [held("lh", 9, 14), held("rf", 16, 18)]},
    {"id": 4, "role": "hand", "p": [1.2, 3.3, 0], "contacts": [held("rh", 14, 18)]},
    {"id": 5, "role": "hand", "p": [1.0, 3.5, 0], "contacts": [held("lh", 15, 18)]},
    {"id": 6, "role": "foot", "p": [1.1, 0.3, 0], "contacts": [held("lf", 5, 9)]},
    {"id": 7, "role": "finish", "p": [3.5, 3.0, 0], "contacts": [held("lh", 30, 31), held("rh", 30, 31)]},  # walking off the top
    {"id": 8, "role": "foot", "p": [3.0, 0.2, 0], "contacts": [held("rf", 0, 2)]},
    {"id": 9, "role": "foot", "p": [0.9, 1.2, 0], "contacts": [held("rf", 9, 13)]},
    {"id": 10, "role": "foot", "p": [1.1, 2.4, 0], "contacts": [held("lf", 14, 18)]}]
up_one = np.array([[1.0, y, 0.0] for y in np.linspace(0.5, 3.5, 31)])
with_holds = [{"url": "a1", "holds": found_holds}, {"url": "a2", "holds": [dict(found_holds[0], id=0), dict(found_holds[3], id=1, role="finish")]},
              {"url": "none", "holds": []}, {"url": "both", "holds": [dict(found_holds[0], id=0), dict(found_holds[8], id=1)]}]
by = {"A": ["a1", "a2", "none", "both"], "B": ["both"], "C": []}
agreed = {"A": {"p": up_one, "near": ["a1", "none"], "agree": 2}}
got = bl.holds_by_lines(with_holds, by, agreed, 1.0)
assert got["a1"] == {"off": [0, 7, 8], "roles": {"1": "start", "2": "start", "4": "finish", "5": "finish"}}, got["a1"]
assert got["a2"] == {"off": [0], "roles": {"1": "start"}}, "a line two videos agree on speaks for the climb's others too"
assert got["both"] == {"off": [0, 1], "roles": {}} and "none" not in got
alone = bl.holds_by_lines(with_holds, by, {"A": {"p": up_one, "near": ["a1"], "agree": 1}}, 1.0)
assert set(alone) == {"a1"}, "a line from one video says nothing of the others' holds"
also_b = bl.holds_by_lines(with_holds, by, {**agreed, "B": {"p": up_one + [2.4, 0, 0], "near": ["both"], "agree": 1}}, 1.0)
assert "both" not in also_b, "a video of two climbs keeps a hold near either's line (and its roles stay)"
assert bl.holds_by_lines(with_holds, by, {}, 1.0) == {} and bl.holds_by_lines(with_holds, by, agreed, 9.0) == {}
# a line checks itself: a third of its own videos' holds beyond a reach of it, and it says nothing of holds
assert abs(bl.astray(with_holds, agreed, 1.0)["A"] - 3 / 11) < 1e-9 and bl.astray(with_holds, {"A": {**agreed["A"], "near": ["none"]}}, 1.0) == {"A": 0.0}
short = {"A": {"p": up_one[:8], "near": ["a1"], "agree": 2}}        # a line that stops at 1.2 of the 3.5 its climb goes up
assert bl.astray(with_holds, short, 1.0)["A"] > bl.ASTRAY and bl.holds_by_lines(with_holds, by, short, 1.0) == {}, "its top's holds aren't off"
assert abs(bl._from_line([1.5, 2.0, 0], up_one) - 0.5) < 1e-9 and abs(bl._from_line([1.0, 4.5, 0], up_one) - 1.0) < 1e-9
# roles by the line. A hand's finish is its hold furthest along the line, not the last it held: here both hands are
# held again low down after the top (another go), which by when they were held alone makes those the finish holds
again = [{"id": 0, "role": "start", "p": [1.0, 0.6, 0], "contacts": [held("lh", 2, 4), held("rh", 2, 4)]},
         {"id": 1, "role": "finish", "p": [0.9, 1.6, 0], "contacts": [held("lh", 5, 7), held("lh", 20, 22)]},
         {"id": 2, "role": "finish", "p": [1.1, 2.4, 0], "contacts": [held("rh", 6, 9), held("rh", 21, 23)]},
         {"id": 3, "role": "hand", "p": [1.0, 3.3, 0], "contacts": [held("lh", 9, 12)]},
         {"id": 4, "role": "hand", "p": [1.1, 3.2, 0], "contacts": [held("rh", 10, 12)]},
         {"id": 5, "role": "foot", "p": [1.0, 0.4, 0], "contacts": [held("lf", 2, 9)]}]
assert beta.roles([h["contacts"] for h in again]) == [h["role"] for h in again], "as beta finds them"
assert bl.roles_by_line(again, up_one, 1.0) == ["start", "hand", "hand", "finish", "finish", "foot"]
level = again[:3] + [dict(again[3], contacts=[held("lh", 9, 10)]), again[4], {"id": 6, "role": "hand", "p": [0.9, 3.27, 0], "contacts": [held("lh", 10, 12)]}]
assert bl.roles_by_line(level, up_one, 1.0)[3:] == ["hand", "finish", "finish"], "of two as far along (within LEVEL of a reach), the last held"
past = again[:5] + [{"id": 6, "role": "hand", "p": [1.2, 4.1, 0], "contacts": [held("lh", 12, 13)]}]
assert bl.roles_by_line(past, up_one, 1.0)[3:] == ["hand", "finish", "finish"], "a hold past the line's end is as far along as its end: the last held"
assert bl.roles_by_line(again[:1], up_one, 1.0) == ["start"] and bl.roles_by_line([again[5]], up_one, 1.0) == ["foot"] and bl.roles_by_line([], up_one, 1.0) == []
# a video that first shows its climber over a third of the way along the line has no start holds
assert bl.roles_by_line(again, up_one, 1.0, started_partway=True) == ["hand", "hand", "hand", "finish", "finish", "foot"]
rise = lambda y0, y1, x=1.0, t0=0.0: [[t0 + 0.5 * k, x, y0 + (y1 - y0) * k / 10, 0.0] for k in range(11)]  # noqa: E731
assert not bl.partway([rise(0.5, 3.5)], up_one, 0.3) and bl.partway([rise(2.0, 3.5)], up_one, 0.3), "first seen at its foot; first seen halfway up"
assert not bl.partway([rise(1.0, 3.5)], up_one, 0.3), "under a third of the way along, over its first four points"
assert not bl.partway([rise(2.0, 2.2, x=3.0), rise(0.5, 3.5, t0=9.0)], up_one, 0.3), "what it does off the line first doesn't count"
assert not bl.partway([rise(2.0, 3.5, x=3.0)], up_one, 0.3) and not bl.partway([], up_one, 0.3), "never on the line: no saying"
both_ways = [{"url": "a1", "holds": again, "centre": [rise(0.5, 3.5)]}, {"url": "a3", "holds": again, "centre": [rise(2.0, 3.5)]},
             {"url": "two", "holds": again, "centre": [rise(0.5, 3.5)]}]
lined = {"A": {"p": up_one, "near": ["a1", "a3", "two"], "agree": 3}, "B": {"p": up_one + [0.3, 0, 0], "near": ["two"], "agree": 2}}
by_line = bl.holds_by_lines(both_ways, {"A": ["a1", "a3", "two"], "B": ["two"]}, lined, 1.0, 0.3)
assert by_line["a1"] == {"off": [], "roles": {"1": "hand", "2": "hand", "3": "finish", "4": "finish"}}, by_line["a1"]
assert by_line["a3"] == {"off": [], "roles": {"0": "hand", "1": "hand", "2": "hand", "3": "finish", "4": "finish"}}, "it starts partway"
assert "two" not in by_line, "a video of two climbs with lines: by when each was held, as found"
# a line carried on to its videos' last holds: the middle of the hand holds past its end, where two videos have some
short_line = up_one[:21]         # stops at y = 2.5
tops = lambda *ys: [{"holds": [{"p": [1.0 + 0.1 * k, y, 0], "contacts": [held("lh", 1, 2)]}, {"p": [1.0, 2.0, 0], "contacts": [held("rh", 1, 2)]},
                               {"p": [1.0, y + 0.1, 0], "contacts": [held("lf", 1, 2)]}]} for k, y in enumerate(ys)]  # noqa: E731
carried = bl.to_the_top(short_line, tops(3.1, 3.3), 1.0, 0.1)
assert abs(carried[-1][1] - 3.2) < 1e-9 and abs(carried[-1][0] - 1.05) < 1e-9 and len(carried) == len(short_line) + 7, "to the middle of two videos' hands past it (feet don't count)"
assert len(bl.to_the_top(short_line, tops(3.1, 2.2), 1.0, 0.1)) == len(short_line), "one video's hand alone, of two"
assert bl.to_the_top(short_line, tops(3.1), 1.0, 0.1)[-1][1] > 3.0, "its only video's"
assert len(bl.to_the_top(short_line, tops(3.8, 3.9), 1.0, 0.1)) == len(short_line), "over a reach past its end"
assert len(bl.to_the_top(short_line, [], 1.0, 0.1)) == len(short_line)
# and on, step by step, where the hands go on up: a highball's top half, filmed in clips of its own
clip = lambda x: {"holds": [{"p": [x, y, 0], "contacts": [held("lh", 1, 2)]} for y in (3.2, 4.0, 4.8, 5.6)]}  # noqa: E731
assert abs(bl.to_the_top(short_line, [clip(1.0), clip(1.1)], 1.0, 0.1)[-1][1] - 5.6) < 1e-9, "up its clips' holds, a reach at a time"
# a reach and the lengths here: in metres where the scale is known, whatever the rock's size; else shares of it
assert bl.reach(4.0) == bl.REACH * 4.0 and abs(bl.reach(4.0, 1.0) - bl.REACH_M) < 1e-9 and abs(bl.reach(4.0, 2.5) - bl.REACH_M / 2.5) < 1e-9
assert bl.reach(4.0, 0) == bl.reach(4.0) and abs(bl.reach(100.0, 1.0) - bl.REACH_M) < 1e-9, "a hillside's reach is a reach"
assert bl.unit(4.0) == 4.0 and abs(bl.unit(100.0, 0.5) - bl.UNIT_M / 0.5) < 1e-9
# a scale is gone by only where it makes the rock a size a rock can be
assert bl.trusted(5.0, 1.2) == 1.2 and bl.trusted(5.0, 0) is None and bl.trusted(5.0, 777.0) is None and bl.trusted(5.0, 0.01) is None
# a record as shown: off marked, roles given, what was found kept; nothing changed without lines for it
rec = {"videos": [{"url": "a1", "holds": json.loads(json.dumps(found_holds))}, {"url": "zz", "holds": [dict(found_holds[1])]}]}
seen = bl.shown(rec, {"holds": got})
h = {x["id"]: x for x in seen["videos"][0]["holds"]}
assert seen is rec and [i for i, x in h.items() if x.get("off")] == [0, 7, 8] and h[0]["role"] == "start", "an off hold keeps the role found"
assert (h[1]["role"], h[1]["found_role"], h[5]["role"], h[3]["role"]) == ("start", "hand", "finish", "hand") and "found_role" not in h[3]
assert seen["videos"][1]["holds"] == [found_holds[1]] and bl.shown(None, None) is None and bl.shown({"videos": [{"url": "a1"}]}, None) == {"videos": [{"url": "a1"}]}

def grips(points, t0=0.0, step=0.3, each=1.5):
    """The holds a climber's hands took along the straight legs between points: one every `step`, left and right in
    turn 0.1 either side, a new one every `each` seconds and held for nearly two of those. A mesh's lines are laid
    along where hands went (lines_of_goes()), not where the climber's middle was cast."""
    out, t = [], t0
    for a, b in zip(points, points[1:]):
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = max(1, int(round(np.linalg.norm(b - a) / step)))
        for k in range(n + 1):
            p = a + (b - a) * k / n + [0.1 if len(out) % 2 else -0.1, 0, 0]
            out.append({"id": len(out), "role": "hand", "p": [round(float(x), 4) for x in p],
                        "contacts": [{"limb": "rh" if len(out) % 2 else "lh", "t0": t, "t1": t + 1.8 * each}]})
            t += each
    return out


def climbed(url, points, t0=0.0, **more):
    """A video of someone climbing along points: their hands' holds, and a centre track for as long (which says when
    they were followed, where no poses were kept)."""
    holds = grips(points, t0)
    last = holds[-1]["contacts"][0]["t1"]
    return {"url": url, "goes": beta.GOES_VERSION, "holds": holds, "centre": [[[round(t0 + 0.5 * k, 2), *points[0]] for k in range(int((last - t0) / 0.5) + 2)]], **more}


# ---- a mesh's: made from its beta and which videos are of which climb, kept, and known to be of them still. Three
# go up x = 1 (one only halfway), a fourth is off on its own, one of both this climb and another agrees too
centre_only = videos
videos = [climbed("a1", [[1, 0.6, 0], [1, 3.4, 0]]), climbed("a2", [[1.05, 0.6, 0], [0.95, 3.4, 0]]), climbed("a3", [[0.95, 0.6, 0], [1.05, 2.0, 0]]),
          climbed("off", [[3.5, 0.6, 0], [3.6, 3.4, 0]]), climbed("both", [[1, 0.6, 0], [1, 3.3, 0]]), climbed("b1", [[2, 0.6, 0], [2.6, 3.0, 0]]),
          {"url": "noise", "centre": []}]
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    with open(d / "mesh.ply", "w") as f:
        f.write(f"ply\nformat ascii 1.0\nelement vertex {len(V)}\nproperty float x\nproperty float y\nproperty float z\n"
                f"element face {len(F)}\nproperty list uchar int vertex_indices\nend_header\n")
        f.write("\n".join(" ".join(f"{x:.5f}" for x in v) for v in V) + "\n")
        f.write("\n".join(f"3 {a} {b} {c}" for a, b, c in F) + "\n")
    record = {"status": "done", "videos": videos}
    beta.save(d, record)
    kept = bl.make(d, of)
    assert bl.load(d) == kept and set(kept["lines"]) == {"A", "B"}
    one = kept["lines"]["A"]
    # along the hands of those who had a go at it: not the one off on its own, whose holds are none of the climb's, nor
    # the video of two climbs, whose goes there's no telling the climb of
    assert len(one["p"]) == len(one["n"]) > 20 and 0 < one["at"] < len(one["p"]) - 1 and (one["videos"], one["agree"]) == (3, 3)
    assert all(abs(p[0] - 1) < 0.12 for p in one["p"]) and one["p"][0][1] < 0.9 and one["p"][-1][1] > 3.3, "from the holds they began on to the last"
    assert [(g["sent"], g["shown"]) for u in ("a1", "a2", "a3") for g in kept["holds"][u]["goes"]] == [(True, True), (True, True), (False, True)]
    assert kept["holds"]["off"]["goes"] == [] and "goes" not in kept["holds"].get("both", {}), "nobody on the climb in one; no telling in the other"
    assert max(abs(p[2]) for p in one["p"]) < 0.01 and len(json.dumps(kept)) < 20000
    k = bl.key(bl.tracks(record), of)
    assert kept["key"] == k
    assert bl.key(bl.tracks({**record, "status": "queued", "progress": "video 2 of 3"}), of) == k, "the same tracks, written again"
    assert bl.key(bl.tracks(record), {**of, "D": ["off"]}) != k, "a video now of another climb"
    assert bl.key(bl.tracks({"videos": videos[:-2]}), of) != k, "a video's track gone"
    assert bl.key(bl.tracks({"videos": [dict(videos[0], holds=found_holds), *videos[1:]]}), of) != k, "its holds found again"
    assert bl.key(bl.tracks(record), of, "", 1.5) != k and bl.key(bl.tracks(record), of, "", 1.5) == bl.key(bl.tracks(record), of, "", 1.50001), "its scale"
    # a video of one climb's holds, by its goes at it (betagoes.py) along the climb's line, by its scale: the wall's
    # size is 3.6, so a reach is 1.08 of its units unsized, 0.7 at 2.5 m a unit. a1 touches the rock 1.0 from the
    # line walking in, then goes up it; as found, its last hold is its start, and one touched off the top its finish
    some = [{"id": 0, "role": "hand", "p": [2.0, 0.6, 0], "contacts": [held("lh", 0, 1), held("rh", 0, 1)]},
            {"id": 1, "role": "hand", "p": [0.9, 1.0, 0], "contacts": [held("lh", 4, 5.5)]},
            {"id": 2, "role": "finish", "p": [1.1, 1.6, 0], "contacts": [held("rh", 4.5, 6)]},
            {"id": 3, "role": "hand", "p": [0.9, 2.2, 0], "contacts": [held("lh", 6, 7)]},
            {"id": 4, "role": "start", "p": [1.1, 2.9, 0], "contacts": [held("rh", 6.5, 8)]},
            {"id": 5, "role": "foot", "p": [0.9, 0.5, 0], "contacts": [held("lf", 4, 6)]},
            {"id": 6, "role": "foot", "p": [1.1, 1.2, 0], "contacts": [held("rf", 6, 8)]},
            {"id": 7, "role": "finish", "p": [1.0, 3.4, 0], "stray": True, "off": True, "contacts": [held("lh", 30, 31)]}]
    beta.save(d, {"status": "done", "videos": [dict(centre_only[0], holds=some), *centre_only[1:]]})
    told = bl.make(d, of)
    assert set(told["holds"]) == {"a1"}, "the videos of one climb with holds: the rest have none, or are of two"
    assert told["holds"]["a1"]["off"] == [7] and told["holds"]["a1"]["roles"] == {"0": "start", "2": "hand", "4": "finish"}, told["holds"]["a1"]
    assert [(g["sent"], g["shown"]) for g in told["holds"]["a1"]["goes"]] == [(True, True)] and (told["zones"]["A"]["by"], told["zones"]["A"]["videos"]) == ("line", 1)
    sized = bl.make(d, of, metres_per_unit=2.5)
    assert sized["holds"]["a1"]["off"] == [0, 7] and sized["holds"]["a1"]["roles"] == {"1": "start", "2": "start", "4": "finish"}, \
        "the touch is beyond a reach of 0.7; the left hand's last hold is too far below the right's to be a finish"
    as_shown = bl.shown(beta.load(d), sized)["videos"][0]
    assert as_shown["attempts"] == sized["holds"]["a1"]["goes"] and [h.get("off", False) for h in as_shown["holds"]] == [True] + [False] * 6 + [True]
    assert "stray" not in as_shown["holds"][7] and as_shown["holds"][4]["found_role"] == "start", "what its goes say, whatever was marked as found"
    # a climb whose videos' hands go neither forward along its line nor up: no telling, and none is a start or finish
    flat = [{"id": k, "role": role, "p": [1.0 + 0.3 * (k % 2), 2.0, 0], "contacts": [held("lh" if k % 2 else "rh", 4 + k, 5 + k)]}
            for k, role in enumerate(("start", "hand", "hand", "finish"))]
    beta.save(d, {"status": "done", "videos": [dict(centre_only[0], holds=flat), *centre_only[1:]]})
    untold = bl.make(d, of)
    assert untold["holds"] == {"a1": {"off": [], "roles": {"0": "hand", "3": "hand"}}} and "A" not in untold["zones"], untold["holds"]
    beta.save(d, record)
    assert bl.key(bl.tracks(record), {c: list(reversed(u)) for c, u in reversed(list(of.items()))}) == k, "in whatever order"
    os.remove(d / bl.FILE)
    none = bl.make(d, {"A": []})
    assert none["lines"] == {} and bl.load(d) == none, "no line is kept as none, not as not yet made"
    beta.save(d, {"status": "done", "videos": [{"url": "x"}]})
    os.remove(d / "mesh.ply")
    assert bl.make(d, {"A": ["x"]})["lines"] == {}, "with no tracks, the mesh isn't read"
    beta.save(d, record)
    assert bl.make(d, of) == {"key": k, "lines": {}, "holds": {}, "zones": {}}, "no mesh to read: none, kept as made"

# ---- a line is where hands went, not where the climber's middle was cast: under a roof that's the ground below,
# and between goes it's wherever they walked. One video's middle goes along the wall's foot the whole time its hands
# go up x = 1; another's hands only touch the rock in passing. The first's line goes up, the second has none
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    with open(d / "mesh.ply", "w") as f:
        f.write(f"ply\nformat ascii 1.0\nelement vertex {len(V)}\nproperty float x\nproperty float y\nproperty float z\n"
                f"element face {len(F)}\nproperty list uchar int vertex_indices\nend_header\n")
        f.write("\n".join(" ".join(f"{x:.5f}" for x in v) for v in V) + "\n")
        f.write("\n".join(f"3 {a} {b} {c}" for a, b, c in F) + "\n")
    roofed = climbed("r1", [[1, 0.6, 0], [1, 3.4, 0]])
    roofed["centre"] = [[[row[0], 0.5 + 3.0 * k / (len(roofed["centre"][0]) - 1), 0.3, 0.0] for k, row in enumerate(roofed["centre"][0])]]
    touched = {"url": "t1", "goes": beta.GOES_VERSION, "centre": [[[0.5 * k, 2.5 + 0.02 * k, 0.4, 0.0] for k in range(20)]],
               "holds": [{"id": 0, "role": "hand", "p": [2.5, 1.5, 0], "contacts": [held("lh", 2, 3)]},
                         {"id": 1, "role": "hand", "p": [2.6, 1.5, 0], "contacts": [held("rh", 2.5, 3.5)]}]}
    beta.save(d, {"status": "done", "videos": [roofed, touched]})
    made = bl.make(d, {"R": ["r1"], "T": ["t1"]})
    assert set(made["lines"]) == {"R"}, "nobody had a go at T: no line, though someone was followed past it"
    R = made["lines"]["R"]["p"]
    assert all(abs(p[0] - 1) < 0.12 for p in R) and R[0][1] < 0.9 and R[-1][1] > 3.3, "up where the hands went, not along the foot of the wall"
    assert "goes" not in made["holds"].get("t1", {}) and set(made["zones"]) == {"R"} and made["zones"]["R"]["by"] == "line", "no telling of T"
    # a go's hands' way: from the middle of the holds it began on, and only on up the climb: a hold felt lower down
    # mid-go doesn't take the line back
    import betagoes
    go = {"hands": [(0.0, 3.0, "lh", 0, 0.0), (0.5, 4.0, "rh", 1, 0.2), (4.0, 6.0, "lh", 2, 1.0), (5.0, 5.5, "rh", 3, 0.1), (6.0, 8.0, "rh", 4, 1.6)], "starts": {0, 1}}
    places = [[0.9, 1.0, 0], [1.1, 1.2, 0], [0.9, 2.0, 0], [1.1, 1.1, 0], [1.1, 2.6, 0]]
    way = betagoes.way(go, places)
    assert [[round(c, 2) for c in p[1:3]] for p in way] == [[1.0, 1.1], [1.0, 1.6], [1.0, 2.3]], way
    assert len(betagoes.way(go, places, forward=False)) == 4, "as held, back down and all"
    assert bl.hand_run(way, SIZE) is not None and bl.hand_run(way[:1], SIZE) is None and bl.hand_run([[0, 1, 1, 0], [1, 1.05, 1.0, 0]], SIZE) is None
    # a run is kept to the rock: where a go's hands were next found on something else a way off, the run between is in
    # the air, and is cut there
    wall = bl.Surface(V, F, bl.PATCH * beta.rock_size(V))
    gap = np.array([[1.0, 1 + 0.03 * k, 0.0 if k < 25 or k >= 45 else 1.5] for k in range(70)])
    assert [len(x) for x in bl.on_surface(gap, wall, 0.4, SIZE)] == [25, 25] and len(bl.on_surface(gap, None, 0.4, SIZE)) == 1
    assert wall.close([[1, 1, 0.3], [1, 1, 1.5], [9, 9, 9]], 0.2).tolist() == [True, False, False]
    # a send's way is kept whole, though the climb's other video only got partway; without one, the line is cut back
    # towards where they agree
    send = np.stack([np.full(40, 1.0), np.linspace(0.6, 3.5, 40), np.zeros(40)], axis=1)
    part = np.stack([np.full(14, 1.02), np.linspace(0.6, 1.5, 14), np.zeros(14)], axis=1)
    whole = bl.lines_of_goes({"s": [(True, [[0, *p] for p in send])], "p": [(False, [[0, *p] for p in part])]}, {"C": ["s", "p"], "E": ["none"]}, SIZE)
    assert set(whole) == {"C"} and whole["C"]["points"][-1][1] > 3.4 and (whole["C"]["videos"], whole["C"]["agree"]) == (2, 2), whole
    assert bl.lines_of_goes({"s": [], "p": []}, {"C": ["s", "p"]}, SIZE) == {"C": None}, "told, and nobody went anywhere on it: no line"


# ---- a piece its cleanup hides: a fragment in front of the wall's foot, which the first holds found are on (rays
# past the rock's edge). They're nobody's, and the line is laid on the wall alone, from the first hold on it
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    m = 11
    sx, sy = np.meshgrid(np.linspace(1.5, 2.5, m), np.linspace(0, 1.2, m), indexing="ij")
    SV = np.stack([sx.ravel(), sy.ravel(), np.full(m * m, 0.3)], axis=1)
    si = np.arange(m * m).reshape(m, m) + len(V)
    SF = np.concatenate([np.stack([si[:-1, :-1].ravel(), si[1:, :-1].ravel(), si[1:, 1:].ravel()], axis=1),
                         np.stack([si[:-1, :-1].ravel(), si[1:, 1:].ravel(), si[:-1, 1:].ravel()], axis=1)])
    V2, F2 = np.vstack([V, SV]), np.vstack([F, SF])
    with open(d / "mesh.ply", "w") as f:
        f.write(f"ply\nformat ascii 1.0\nelement vertex {len(V2)}\nproperty float x\nproperty float y\nproperty float z\n"
                f"element face {len(F2)}\nproperty list uchar int vertex_indices\nend_header\n")
        f.write("\n".join(" ".join(f"{x:.5f}" for x in v) for v in V2) + "\n")
        f.write("\n".join(f"3 {a} {b} {c}" for a, b, c in F2) + "\n")
    climb = [[0.5 * k, 2.0, 0.2 + 0.1 * k, 0.3 if 0.2 + 0.1 * k <= 1.2 else 0.0] for k in range(33)]     # its foot on the fragment
    s1 = climbed("s1", [[2.0, 0.4, 0], [2.0, 3.4, 0]])
    for h in s1["holds"]:
        h["p"][2] = 0.3 if h["p"][1] <= 1.2 else 0.0
    beta.save(d, {"status": "done", "videos": [s1]})
    whole = bl.make(d, {"S": ["s1"]})["lines"]["S"]
    assert max(p[2] for p in whole["p"]) > 0.2 and min(p[1] for p in whole["p"]) < 0.7, "nothing hidden: the fragment is rock like any"
    assert bl.shown_faces(d, len(F2)) is None and bl.shown_stamp(d) == ""
    (d / "cleanup_faces.bin").write_bytes(np.r_[np.zeros(len(F), "<u2"), np.ones(len(SF), "<u2")].tobytes())
    (d / "cleanup.json").write_text(json.dumps({"label_bytes": 2, "faces": len(F2), "pieces": [{"id": 0}, {"id": 1}], "removed": [1]}))
    shown = bl.shown_faces(d, len(F2))
    assert shown.sum() == len(F) and not shown[len(F):].any() and bl.shown_faces(d, len(F2) - 1) is None
    assert bl.key("t", {}, bl.shown_stamp(d)) != bl.key("t", {}, ""), "its cleanup changed: its lines are made again"
    made = bl.make(d, {"S": ["s1"]})
    hidden = made["lines"]["S"]
    wall_z = lambda p: 0.3 * np.exp(-((p[0] - 3) ** 2 + (p[1] - 3) ** 2) / 0.5)  # noqa: E731
    assert max(abs(p[2] - wall_z(p)) for p in hidden["p"]) < 0.01, "on the wall alone"
    assert 1.2 < min(p[1] for p in hidden["p"]) < 1.7 and max(p[1] for p in hidden["p"]) > 3.2, "from the first holds on the wall"
    assert made["holds"]["s1"]["off"] == [h["id"] for h in s1["holds"] if h["p"][2] > 0.2], "the holds on the fragment are off"
    surface = bl.Surface(V2, F2[shown], bl.PATCH * size)
    assert len(surface.V) == len(V) and surface.near([[2, 0.5, 0.05], [2, 0.5, 0.3], [9, 9, 9]]).tolist() == [True, False, False]
    assert [len(p) for p in bl.on_rock([climb], surface)] == [22] and bl.on_rock([[], climb[:1]], surface) == []
    (d / "cleanup.json").write_text(json.dumps({"deleted": True}))
    assert bl.shown_faces(d, len(F2)) is None, "a cleanup deleted hides nothing"
# ---- the ground: a sloping floor with a wall standing on it. Points on the floor are on it, those up the wall aren't,
# however low the wall's top or far it is; a mesh whose lowest part is a roof's underside has no ground


def sheet(corner, a, b, n=41):
    """A grid of triangles from corner along a and b, facing a x b."""
    u, w = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n), indexing="ij")
    V = np.asarray(corner, float) + u.ravel()[:, None] * np.asarray(a, float) + w.ravel()[:, None] * np.asarray(b, float)
    k = np.arange(n * n).reshape(n, n)
    F = np.concatenate([np.stack([k[:-1, :-1].ravel(), k[1:, :-1].ravel(), k[1:, 1:].ravel()], axis=1),
                        np.stack([k[:-1, :-1].ravel(), k[1:, 1:].ravel(), k[:-1, 1:].ravel()], axis=1)])
    return V, F


def joined(*parts):
    Vs, Fs, at = [], [], 0
    for V, F in parts:
        Vs.append(V)
        Fs.append(F + at)
        at += len(V)
    return np.vstack(Vs), np.vstack(Fs)


floor = sheet([0, 0, 0], [0, 0.4, 6], [6, 0.6, 0])      # rising 0.1 m a metre each way, facing up
wall = sheet([2, 0, 0], [0, 3, 0], [0, 0, 6])           # standing on it at x = 2
V, F = joined(floor, wall)
assert np.cross(V[F[0, 1]] - V[F[0, 0]], V[F[0, 2]] - V[F[0, 0]])[1] > 0, "the floor faces up"
ground = bl.Ground(V, F, 1.0)
assert ground.seen
on = ground(np.array([[4.0, 0.4 + 0.07 * 4 + 0.05, 3.0], [1.0, 0.1 + 0.3 + 0.1, 5.0], [2.0, 2.0, 3.0], [2.0, 1.0, 1.0]]))
assert on.tolist() == [True, True, False, False], (on, ground.height(np.array([[4.0, 0.73, 3.0]])))
assert abs(ground.height(np.array([[5.0, 2.0, 5.0]]))[0] - (2.0 - 0.5 - 5 / 15)) < 0.1, "how high, over the slope"
roof = sheet([0, 1, 0], [6, 0, 0], [0, 0, 6])            # facing down, nothing under it
R, RF = roof
assert np.cross(R[RF[0, 1]] - R[RF[0, 0]], R[RF[0, 2]] - R[RF[0, 0]])[1] < 0
V2, F2 = joined(roof, sheet([0, 1, 0], [0, 2, 0], [0, 0, 6]))
under = bl.Ground(V2, F2, 1.0)
assert not under.seen and not under(np.array([[3.0, 1.0, 3.0]])).any(), "a roof isn't ground"
held = np.array([[1.0, 0.2, 1.0], [1.0, 0.3, 2.0], [1.5, 0.45, 4.0], [2.0, 1.5, 3.0]])    # three of four on the floor
assert bl.Ground(V, F, 1.0, held[3:]).seen and not bl.Ground(V, F, 1.0, held).seen, "the face climbed isn't ground"
# a mesh's rock size from its GLB's positions alone, as rock_size() of the whole: for lines made from its copy for phones
def glb_of(parts, path):
    import struct
    body, views, accs, prims = b"", [], [], []
    for P, F in parts:
        for arr, kind, comp in ((np.asarray(P, "<f4"), "VEC3", 5126), (np.asarray(F, "<u4").ravel(), "SCALAR", 5125)):
            views.append({"buffer": 0, "byteOffset": len(body), "byteLength": arr.nbytes})
            accs.append({"bufferView": len(views) - 1, "componentType": comp, "count": len(arr), "type": kind})
            body += arr.tobytes()
        prims.append({"attributes": {"POSITION": len(accs) - 2}, "indices": len(accs) - 1})
    j = json.dumps({"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(body)}], "bufferViews": views,
                    "accessors": accs, "meshes": [{"primitives": prims}]}).encode()
    j += b" " * (-len(j) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(j) + len(body)) + struct.pack("<II", len(j), 0x4E4F534A) + j
                     + struct.pack("<II", len(body), 0x004E4942) + body)
with tempfile.TemporaryDirectory() as td:
    rock = rng.normal(0, 1, (3000, 3)) * [3, 1, 2]
    parts = [(rock[:2000], [[0, 1, 2]]), (rock[2000:], [[0, 1, 2], [3, 4, 5]])]
    glb_of(parts, pathlib.Path(td) / "mesh.glb")
    assert abs(beta.glb_rock_size(pathlib.Path(td) / "mesh.glb") - beta.rock_size(rock.astype("<f4"))) < 1e-4
    copy = rock[::7] * 1.5      # a copy whose vertices spread unlike its GLB's: the GLB's size, not the copy's
    assert abs(beta.size_of(pathlib.Path(td), copy, np.zeros(1)) - beta.rock_size(rock.astype("<f4"))) < 1e-4
    assert beta.size_of(pathlib.Path(td), copy) == beta.rock_size(copy), "the mesh itself, read whole: its own"
print("ALL BETALINES TESTS PASSED")
