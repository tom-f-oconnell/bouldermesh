#!/usr/bin/env python3
"""The ground by a capture's mesh, from the points its phone tracked (ground.py): found where it's broad, level and below a
mesh that ends above it, on a slope too; not where nothing stands out, too little was seen or much is below it. Offline.

    python3 tests/test_ground.py
"""
from __future__ import annotations

import json
import math
import pathlib
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import numpy as np  # noqa: E402

import ground  # noqa: E402
import splat  # noqa: E402

rng = np.random.default_rng(3)
MESH = rng.uniform([-.6, -.6, -.3], [.6, .3, .3], (3000, 3))        # a piece of rock from 0.6 m below the phone's start up
CAMS = np.c_[rng.uniform(-1, 1, 12), rng.uniform(-.4, .1, 12), rng.uniform(1.0, 2.0, 12)]
ROCK = rng.uniform([-.8, -1.5, -.4], [.8, .8, .4], (1500, 3))


def floor(y: float, n: int = 2500, slope: float = 0.0, w: float = 2.2):
    P = np.c_[rng.uniform(-w, w, n), np.zeros(n), rng.uniform(-w, w, n)]
    P[:, 1] = y + slope * P[:, 0] + rng.normal(0, .01, n)
    return P


got, why, found = ground.in_tracking(np.vstack([floor(-1.5), ROCK]), MESH, CAMS)
assert got and abs(ground.height(got, 0, 0) + 1.5) < .03 and abs(found["gap_m"] - .88) < .1, (why, found)
got, why, found = ground.in_tracking(np.vstack([floor(-1.5, slope=math.tan(math.radians(6))), ROCK]), MESH, CAMS)
assert got and abs(ground.height(got, 1, 0) - (-1.5 + math.tan(math.radians(6)))) < .06 and 5 < got["tilt"] < 7, (why, found)
for P, cams, like in ((ROCK, CAMS, ""), (np.vstack([floor(-1.5, n=60, w=.3)]), CAMS, "too few"),
                      (np.vstack([floor(-1.5), ROCK]), CAMS + [0, 2, 0], "above it"),
                      (np.vstack([floor(-1.5, slope=math.tan(math.radians(25))), ROCK]), CAMS, ""),
                      (np.vstack([floor(-1.5), rng.uniform([-2, -2.4, -2], [2, -1.8, 2], (200, 3)), ROCK]), CAMS, "below")):
    got, why, found = ground.in_tracking(P, MESH, cams)
    assert not got and like in why and why, (why, found)

# a ledge above a broad floor isn't the ground
got, why, found = ground.in_tracking(np.vstack([floor(-.9, 600, w=.8), floor(-2.0), ROCK]), MESH, CAMS)
assert got and abs(ground.height(got, 0, 0) + 2.0) < .03, (why, found)

# a whole capture, its mesh at another scale, turn and place: the plane is in the mesh's coordinates
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    a, k, shift = math.radians(40), 4.0, np.array([3.0, 1.0, -2.0])
    R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    q_turn = [math.cos(a / 2), 0, math.sin(a / 2), 0]            # the turn as a quaternion, w first
    cams, shots = [], []
    for i, p in enumerate(CAMS):                               # every camera unturned in the tracking's world
        Rcw = np.asarray(splat.rotation(splat._conj(q_turn)))
        cams.append({"name": f"cap_{i}.jpg", "q": splat._conj(q_turn), "t": list(-Rcw @ (k * R @ p + shift))})
        shots.append({"name": f"cap_{i}.jpg", "kept": True, "blob": {"ar": {"s": "a1", "p": list(p), "q": [1, 0, 0, 0]}}})
    (d / "cameras.json").write_text(json.dumps(cams))
    (d / "capture.json").write_text(json.dumps({"shots": shots}))
    P = np.vstack([floor(-1.5), ROCK])
    (d / "capture-points.bin").write_bytes(b"BMP1" + struct.pack("<I", len(P)) + b"".join(struct.pack("<fffH", *p, 1) for p in P))
    V = k * MESH @ R.T + shift
    rec = ground.find(d, d, V)
    assert rec["status"] == "found", rec
    A, B, C = rec["plane"]
    for x, z in ((0, 0), (1, .5)):
        w = k * R @ np.array([x, -1.5, z]) + shift
        assert abs(A * w[0] + B * w[2] + C - w[1]) < .15, (rec, w)
    assert ground.shown(d) is None, "not saved yet"
    ground.save(d, rec)
    assert set(ground.shown(d)) == {"plane", "middle", "reach", "gap_m"} and abs(ground.shown(d)["gap_m"] - .88) < .1
    (d / "cameras.json").write_text(json.dumps(cams[:11]))
    assert ground.load(d) is None, "its mesh's coordinates are others now"
    (d / "capture-points.bin").unlink()
    assert ground.find(d, d, V) is None, "nothing to look in"
print("ALL GROUND TESTS PASSED")
