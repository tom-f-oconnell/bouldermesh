#!/usr/bin/env python3
"""T-nuts and holds' holes found in photos (tnuts.py): a made-up wall with T-nuts on a grid, a seam between its sheets
and specks of dirt, a hold bolted over one T-nut (its bolt's head in a recess in the middle of its face, a set screw's
hole beside it), photographed from several sides. Offline, a few seconds."""
from __future__ import annotations

import math
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import cv2  # noqa: F401
    import numpy as np
    from PIL import Image
except ImportError:
    print("numpy, cv2 or PIL not installed: skipping")
    sys.exit(0)
import gymwall  # noqa: E402
import holdlib  # noqa: E402
import tnuts  # noqa: E402

# the wall: the plane z = 0 seen from +z, 1.2 m square round the origin; T-nuts every 20 cm, 11 mm across
NUTS = [(u, v) for u in np.arange(-0.5, 0.51, 0.2) for v in np.arange(-0.5, 0.51, 0.2)]
HOLD_AT, HOLD_HALF, HOLD_OUT = (0.1, 0.1), 0.06, 0.03       # a hold over the T-nut at (0.1, 0.1): a block 12 cm square, 3 cm out
SCREW = (0.035, -0.03)                                      # a set screw's hole on its face, 4.5 mm across
SPECKS = [(0.0, -0.2), (-0.2, 0.2)]                         # 3 mm dirt: too small for a T-nut
pan = gymwall.Panel([0, 0, 0], [0, 0, 1], np.ones((int(1.2 / gymwall.CELL), int(1.2 / gymwall.CELL)), bool), -0.6, -0.6, 1.44,
                    up=(0, 1, 0), pid="p1", u=[1, 0, 0], v=[0, 1, 0])
# the hold's piece of the mesh, in its own frame (on the panel at HOLD_AT): its face and four sides
h, o = HOLD_HALF, HOLD_OUT
Vh = np.array([[-h, -h, o], [h, -h, o], [h, h, o], [-h, h, o], [-h, -h, 0], [h, -h, 0], [h, h, 0], [-h, h, 0]], float)
Fh = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 1], [4, 1, 0], [5, 6, 2], [5, 2, 1], [6, 7, 3], [6, 3, 2], [7, 4, 0], [7, 0, 3]])
n = 41
H = np.zeros((n, n), np.float32)
k = int(round(h / holdlib.CELL))
H[n // 2 - k:n // 2 + k + 1, n // 2 - k:n // 2 + k + 1] = o
hold = holdlib.Hold("h1", 0, HOLD_AT, pan.point(*HOLD_AT), H, H > 0, Vh, Fh, 1.0)


def look_at(eye, target=(0.0, 0.0, 0.0), f=700.0, w=800, hgt=600, name="x"):
    eye, target = np.asarray(eye, float), np.asarray(target, float)
    z = (target - eye) / np.linalg.norm(target - eye)
    x = np.cross(z, [0.0, 1.0, 0.0]); x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return {"name": name, "R": np.stack([x, y, z]), "c": eye, "fx": f, "fy": f, "cx": w / 2, "cy": hgt / 2, "w": w, "h": hgt}


def render(cam):
    """A photo: rays to the hold's face first (green, its bolt hole dark), its sides (green), else the wall (light,
    T-nuts and specks dark, a seam at u = -0.3)."""
    w, hgt = int(cam["w"]), int(cam["h"])
    yy, xx = np.mgrid[0:hgt, 0:w].astype(float)
    d = np.stack([(xx - cam["cx"]) / cam["fx"], (yy - cam["cy"]) / cam["fy"], np.ones_like(xx)], -1) @ cam["R"]
    c = cam["c"]
    img = np.full((hgt, w), 60.0)
    t_wall = -c[2] / d[..., 2]
    P = c + t_wall[..., None] * d
    wall = 215.0 - 25 * (np.abs(P[..., 0] + 0.3) < 0.0015)
    for (u, v) in NUTS:
        wall = np.where(np.hypot(P[..., 0] - u, P[..., 1] - v) < 0.0055, 45.0, wall)
    for (u, v) in SPECKS:
        wall = np.where(np.hypot(P[..., 0] - u, P[..., 1] - v) < 0.0015, 70.0, wall)
    img = np.where(t_wall > 0, wall, img)
    # the hold: its face (z = HOLD_OUT), and its sides as a box
    t_face = (HOLD_OUT - c[2]) / d[..., 2]
    Q = c + t_face[..., None] * d
    dx, dy = Q[..., 0] - HOLD_AT[0], Q[..., 1] - HOLD_AT[1]
    face = (t_face > 0) & (np.abs(dx) <= HOLD_HALF) & (np.abs(dy) <= HOLD_HALF)
    r = np.hypot(dx, dy)
    # the bolt: its head's hex socket (6 mm), its light rim (to 13 mm), the dark recess round it (to 20 mm); the screw's hole
    bolt = np.where(r < 0.003, 30.0, np.where(r < 0.0065, 185.0, np.where(r < 0.010, 35.0, 110.0)))
    bolt = np.where(np.hypot(dx - SCREW[0], dy - SCREW[1]) < 0.00225, 30.0, bolt)
    img = np.where(face, bolt, img)
    for axis, side in ((0, -1), (0, 1), (1, -1), (1, 1)):
        plane = HOLD_AT[axis] + side * HOLD_HALF
        t_side = (plane - c[axis]) / d[..., axis]
        S = c + t_side[..., None] * d
        other = 1 - axis
        hit = (t_side > 0) & (S[..., 2] >= 0) & (S[..., 2] <= HOLD_OUT) & (np.abs(S[..., other] - HOLD_AT[other]) <= HOLD_HALF) & ~face
        img = np.where(hit & (t_side < t_wall), 95.0, img)
    rng = np.random.default_rng(abs(hash(cam["name"])) % 2**32)
    return np.clip(img + rng.normal(0, 3, img.shape), 0, 255).astype(np.uint8)


eyes = [(0.0, 0.0, 0.7), (0.35, 0.1, 0.6), (-0.3, 0.25, 0.65), (0.15, -0.35, 0.6), (-0.25, -0.2, 0.75)]
cams = [look_at(e, (0.0, 0.0, 0.0), name=f"c{i}.png") for i, e in enumerate(eyes)]
with tempfile.TemporaryDirectory() as tmp:
    for cam in cams:
        Image.fromarray(render(cam)).save(pathlib.Path(tmp) / cam["name"])
    found, holes = tnuts.find([pan], [hold], cams, tmp)

got = np.array([t["at"] for t in found])
under = [(u, v) for (u, v) in NUTS if abs(u - HOLD_AT[0]) < HOLD_HALF + 0.01 and abs(v - HOLD_AT[1]) < HOLD_HALF + 0.01]
assert len(under) == 1
# each T-nut a photo sees well (the middle ones: the outer ring is at the photos' edges, or too slanted) found, within 3 mm
inner = [(u, v) for (u, v) in NUTS if max(abs(u), abs(v)) < 0.35 and (u, v) not in under]
for u, v in inner:
    d = np.hypot(got[:, 0] - u, got[:, 1] - v).min()
    assert d < 0.003, ((u, v), d)
# nothing else: the specks, the seam and the hold's own hole aren't T-nuts, nor is the one under the hold
for t in found:
    near = min(math.hypot(t["at"][0] - u, t["at"][1] - v) for (u, v) in NUTS if (u, v) not in under)
    assert near < 0.004, t
    assert 8.0 <= t["d_mm"] <= 15.0 and t["views"] >= 2, t
# the hold's bolt: its socket in its middle, a bolt's by the ring round it; the set screw's hole, no wider, isn't
assert list(holes) == ["h1"] and len(holes["h1"]) == 2, holes
bolt = next(x for x in holes["h1"] if np.linalg.norm(np.array(x["p"]) - [0, 0, HOLD_OUT]) < 0.004)
screw = next(x for x in holes["h1"] if x is not bolt)
assert bolt["bolt"] and bolt["d_mm"] < tnuts.BOLT_MM and bolt["ringed"] >= 2, bolt
assert not screw["bolt"] and screw["ringed"] == 0 and np.linalg.norm(np.array(screw["p"][:2]) - SCREW) < 0.004, screw
# in the library model's own coordinates: a model put on the wall 90 degrees turned has it where the turn puts it
M = holdlib.matrix(pan, HOLD_AT, {"turn_deg": 90.0, "shift": [0.0, 0.0]}, 1.0)
inm = tnuts.in_model([bolt], hold, pan, M, 1.0)
assert np.linalg.norm(np.array(inm[0]["p"]) - [0, 0, HOLD_OUT]) < 0.004, inm
# an empty bolt hole, dark and wide, is a bolt's with no ring; a profile of the hold alone isn't one
flat = np.full((200, 200), 110, np.uint8)
assert tnuts.ringed(flat, 100, 100, 5) == 0
yy, xx = np.mgrid[0:200, 0:200]
rr = np.hypot(xx - 100, yy - 100)
target = np.where(rr < 5, 30, np.where(rr < 11, 185, np.where(rr < 17, 35, 110))).astype(np.uint8)
assert 30 <= tnuts.ringed(target, 100, 100, 5) <= 40, tnuts.ringed(target, 100, 100, 5)
assert tnuts.ringed(np.where(rr < 5, 30, 110).astype(np.uint8), 100, 100, 5) == 0, "a set screw's: dark, then the hold"
# several captures' finds as one
m = tnuts.merged([{"p": [0, 0, 0], "views": 2, "d_mm": 10}, {"p": [0.005, 0, 0], "views": 3, "d_mm": 12}, {"p": [0.1, 0, 0], "views": 2, "d_mm": 11}])
assert len(m) == 2 and m[0]["views"] == 5 and abs(m[0]["p"][0] - 0.003) < 1e-6, m
# a photo's spots kept (SPOTS_CACHE): the same as found afresh, and found again only when the photo changes
import os  # noqa: E402
import time  # noqa: E402

from PIL import Image  # noqa: E402
spot_dir = pathlib.Path(tempfile.mkdtemp())
pic = np.full((300, 400), 120, np.uint8)
yy, xx = np.mgrid[:300, :400]
pic[(yy - 150) ** 2 + (xx - 200) ** 2 < 36] = 30
Image.fromarray(pic).save(spot_dir / "p.png")
fresh = tnuts.spots(pic)
tnuts.SPOTS_CACHE = spot_dir / "kept"
first, again = tnuts.photo_spots(spot_dir / "p.png"), tnuts.photo_spots(spot_dir / "p.png")
assert np.array_equal(first[0], fresh) and np.array_equal(again[0], fresh) and again[1] == (300, 400) and len(fresh)
assert len(list((spot_dir / "kept").iterdir())) == 1
pic[(yy - 50) ** 2 + (xx - 50) ** 2 < 36] = 30
Image.fromarray(pic).save(spot_dir / "p.png")
os.utime(spot_dir / "p.png", ns=(time.time_ns() + 10**9,) * 2)
assert len(tnuts.photo_spots(spot_dir / "p.png")[0]) > len(fresh), "a changed photo's found again"
assert tnuts.photo_spots(spot_dir / "none.png") is None
tnuts.SPOTS_CACHE = None
print("ok")
