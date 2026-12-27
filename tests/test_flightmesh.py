#!/usr/bin/env python3
"""Tests for backend/flightmesh.py: a flight started from a mesh's own photo. A made-up mesh (a wall that leans and is
turned, on flat ground, with a slab hung in front of part of it), cameras placed as a reconstruction would have them
with a lens that's off centre and bends, in each of the ways up a phone stores a photo.

    python3 tests/test_flightmesh.py
"""
from __future__ import annotations

import json
import math
import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image, ImageOps

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))

import beta  # noqa: E402
import flightgeom as fg  # noqa: E402
import flightmesh  # noqa: E402
from capture_fixture import quat  # noqa: E402

MPU = 0.4                   # metres one of the mesh's units is
LEAN, PHI = 12.0, 25.0      # the wall overhangs by this, and is turned this far round (degrees)
GROUND = -1.5               # the ground's height, in the mesh's units
A = np.array([math.cos(math.radians(PHI)), 0.0, math.sin(math.radians(PHI))])       # along the wall
OUT = np.cross(A, [0.0, 1.0, 0.0])                                                  # level, out from it
OUT = OUT if OUT[2] > 0 else -OUT
UP = math.cos(math.radians(LEAN)) * np.array([0.0, 1.0, 0.0]) + math.sin(math.radians(LEAN)) * OUT
NORMAL = math.cos(math.radians(LEAN)) * OUT - math.sin(math.radians(LEAN)) * np.array([0.0, 1.0, 0.0])
FOOT = np.array([1.0, GROUND, -2.0])


def on_wall(s: float, h: float, off: float = 0.0):
    """A place on the wall, in the mesh's units: along it, up it, and out from it."""
    return FOOT + s * A + h * UP + off * NORMAL


def grid(origin, a, b, na: int, nb: int, la: float, lb: float):
    V = [origin + a * (la * i / na) + b * (lb * j / nb) for i in range(na + 1) for j in range(nb + 1)]
    F = []
    for i in range(na):
        for j in range(nb):
            p, q = i * (nb + 1) + j, (i + 1) * (nb + 1) + j
            F += [(p, q, q + 1), (p, q + 1, p + 1)]
    return V, F


def made_mesh():
    V, F = [], []
    for part in (grid(on_wall(-12, 0), A, UP, 24, 30, 24.0, 30.0),                                       # the wall
                 grid(np.array([-40.0, GROUND, -40.0]), np.array([1.0, 0, 0]), np.array([0, 0, 1.0]), 20, 20, 80.0, 80.0),   # the ground
                 grid(on_wall(2.0, 11.0, 3.0), A, UP, 2, 2, 3.0, 3.0)):                                  # a slab hung in front
        F += [tuple(i + len(V) for i in f) for f in part[1]]
        V += part[0]
    return np.array(V), np.array(F)


def camera(name: str, centre, target, n: int, roll_deg: float = 0.0, f: float = 3100.0, k: float = 0.04) -> dict:
    """A photo taken at centre looking at target, rolled, whose pixels are stored n quarter turns from upright."""
    c, fwd = np.asarray(centre, float), np.asarray(target, float) - np.asarray(centre, float)
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0.0, 1.0, 0.0])      # the mesh is right-handed with +Y up: right, down, ahead
    right /= np.linalg.norm(right)
    down = np.cross(fwd, right)
    r = math.radians(roll_deg)
    right, down = math.cos(r) * right + math.sin(r) * down, math.cos(r) * down - math.sin(r) * right
    # stored axes for each way up: shown right and down as stored x and y
    x, y = ((right, down), (down, -right), (-right, -down), (-down, right))[n]
    R = np.array([x, y, fwd])
    assert abs(np.linalg.det(R) - 1) < 1e-9
    return {"name": name, "q": quat(R), "t": list(-R @ c),
            "lens": {"model": 2, "width": 4000, "height": 3000, "params": [f, 2060.0, 1470.0, k]}}


ORIENT = {0: 1, 1: 6, 2: 3, 3: 8}       # quarter turns: the EXIF orientation that says so

# ---- how stored pixels are shown, against what PIL makes of each orientation
for n, tag in ORIENT.items():
    im = Image.new("L", (40, 30), 0)
    im.putpixel((7, 4), 255)
    exif = Image.Exif()
    exif[0x0112] = tag
    with tempfile.TemporaryDirectory() as tmp:
        im.save(pathlib.Path(tmp) / "a.png", exif=exif)
        up = ImageOps.exif_transpose(Image.open(pathlib.Path(tmp) / "a.png"))
    assert flightmesh.turns(tag) == n
    x, y = flightmesh.shown(n, (7.5, 4.5), (40, 30))
    assert up.getpixel((int(x * up.width), int(y * up.height))) == 255, (tag, x, y)
    u, v = flightmesh.stored(n, (x, y), (40, 30))
    assert abs(u - 7.5) < 1e-9 and abs(v - 4.5) < 1e-9
assert flightmesh.turns(None) == 0 and flightmesh.turns(2) == 0
print("stored pixels to the photo as shown, each way up: OK")

# ---- the plane's fit isn't pulled by what stands out of it
rng = np.random.default_rng(3)
P = np.column_stack([rng.uniform(-5, 5, 400), rng.uniform(0, 8, 400), np.zeros(400)]) + rng.normal(0, 0.02, (400, 3))
P[:60, 2] += rng.uniform(1.0, 3.0, 60)
nrm, mid, spread = flightmesh.fit_plane(P)
assert abs(abs(nrm[2]) - 1) < 1e-3 and abs(mid[2]) < 0.02 and spread < 0.1, (nrm, mid, spread)
print("a plane fitted past what stands out of it: OK")

# ---- a flight started from a photo, each way up
V, F = made_mesh()
mesh = beta.Mesh(V, F)
assert abs(mesh.ground - GROUND) < 1e-6
LINE = [on_wall(-3.0, 1.0), on_wall(-2.0, 6.0), on_wall(0.5, 9.0), on_wall(3.5, 12.5), on_wall(6.0, 15.0), on_wall(6.5, 19.0)]
HOLDS = [{"id": "a1", "p": list(on_wall(-2.5, 3.0)), "role": "start", "r_m": 0.1},
         {"id": "a2", "p": list(on_wall(0.0, 8.0, 0.5)), "role": "hand"},                 # stands 0.5 units proud
         {"id": "a3", "p": list(on_wall(3.5, 12.5, -0.05)), "role": "hand", "r_m": 0.08},  # behind the slab
         {"id": "a4", "p": list(on_wall(6.0, 17.0)), "role": "finish", "r_m": 0.2},
         {"id": "a5", "p": list(on_wall(11.5, 29.0)), "role": "hand"}]                    # out of the frame
LINES = [{"climb": "c1", "name": "Made Up", "grade": "V3", "p": [list(p) for p in LINE]},
         {"climb": "c2", "name": "Round the Back", "grade": "V1", "p": [list(on_wall(-11.5, 28.0)), list(on_wall(-11.0, 29.5))]}]
CENTRE, TARGET = on_wall(1.0, 4.0) + 26.0 * OUT + np.array([3.0, 0.0, 0.0]), on_wall(1.5, 10.0)
worst = 0.0
with tempfile.TemporaryDirectory() as tmp:
    d, photos_dir = pathlib.Path(tmp) / "mesh", pathlib.Path(tmp) / "photos"
    d.mkdir()
    photos_dir.mkdir()
    cams = []
    for n, tag in ORIENT.items():
        cams.append(camera(f"p{n}.jpg", CENTRE, TARGET, n, roll_deg=(0.0, 3.0, -2.0, 4.0)[n]))
        exif = Image.Exif()
        exif[0x0112] = tag
        Image.new("RGB", (400, 300), (90, 90, 90)).save(photos_dir / f"p{n}.jpg", exif=exif)   # a tenth of the lens's size
    cams.append(camera("yt_0a1b2c_004.jpg", CENTRE, TARGET, 0))
    Image.new("RGB", (400, 300)).save(photos_dir / "yt_0a1b2c_004.jpg")
    cams.append(camera("side.jpg", on_wall(-30.0, 6.0) + 4.0 * OUT, on_wall(0.0, 8.0), 0))       # along the wall
    Image.new("RGB", (400, 300)).save(photos_dir / "side.jpg")
    cams.append(camera("away.jpg", CENTRE, CENTRE + OUT, 0))                                    # its back to the rock
    Image.new("RGB", (400, 300)).save(photos_dir / "away.jpg")
    cams.append(camera("gone.jpg", CENTRE, TARGET, 0))                                          # no file kept
    (d / "cameras.json").write_text(json.dumps(cams))

    for n in ORIENT:
        doc, notes = flightmesh.start(d, photos_dir, f"p{n}.jpg", LINES, HOLDS, MPU, mesh=mesh)
        c = doc["camera"]
        size = (400, 300)
        aspect = 4 / 3 if n % 2 == 0 else 3 / 4
        wall = fg.Wall(fg.Camera(aspect, c["hfov"], c["pitch"], c["roll"]), doc["scale"]["m"], doc["foot"], c["turn"], c["lean"], c["eye_m"])
        assert abs(c["lean"] - LEAN) < 0.5, c
        assert abs(c["eye_m"] - (CENTRE[1] - GROUND) * MPU) < 1e-3, c
        assert abs(c["roll"] - (0.0, 3.0, -2.0, 4.0)[n]) < 0.5, c
        # the round trip: points of the mesh's wall, where the real lens puts them in the shown photo, against where
        # the flight's wall has them, in metres: up the wall from the ground, and between each other along it
        got, true = [], []
        for s in np.linspace(-6, 9, 7):
            for h in np.linspace(0.5, 24, 9):
                uv = beta.project(cams[n], size, on_wall(s, h))
                at = flightmesh.shown(n, uv, size)
                if not (0.03 < at[0] < 0.97 and 0.03 < at[1] < 0.97):
                    continue
                got.append(wall.at(at))
                true.append((s * MPU, h * MPU))
        assert len(got) > 25, len(got)
        got, true = np.array(got), np.array(true)
        shift = float(np.median(got[:, 0] - true[:, 0]))      # the wall's own s starts straight ahead of the camera
        err = np.hypot(got[:, 0] - true[:, 0] - shift, got[:, 1] - true[:, 1])
        worst = max(worst, float(err.max()))
        assert err.max() < 0.12, (n, err.max())        # of a wall 10 m off and 10 m high, through a lens that bends
        # ... and straight ahead of the camera is where s is 0
        through = beta.camera_ray(cams[n], size, (200, 150))[1]      # the ray through the photo's middle, which the lens's isn't quite
        level = np.array([through[0], 0.0, through[2]])
        level /= np.linalg.norm(level)
        t = ((FOOT - CENTRE) @ OUT) / (level @ OUT)
        want_turn = math.degrees(math.atan2(float(np.cross(level, [0.0, 1.0, 0.0]) @ NORMAL), -float(level @ NORMAL)))
        assert abs(c["turn"] - want_turn) < 0.3, (c["turn"], want_turn)
        assert abs(((CENTRE + t * level - FOOT) @ A) * MPU + shift) < 0.08, (n, shift)
        assert abs(doc["scale"]["m"] - t * MPU) < 0.08, (doc["scale"], t * MPU)
        # holds: where they are, how far out of the plane, and the hidden and unseen ones left out
        by = {h["id"]: h for h in doc["holds"]}
        assert set(by) == {"a1", "a2", "a4"}, set(by)
        assert abs(by["a2"]["out_m"] - 0.5 * MPU) < 0.03 and abs(by["a1"]["out_m"]) < 0.03, by
        assert by["a1"]["r_m"] == 0.1 and by["a2"]["r_m"] == flightmesh.DEFAULT_R_M and by["a1"]["role"] == "start"
        assert all(h["from"] == "beta" and h["on"] for h in doc["holds"])
        for h in HOLDS[:2]:
            s, hh = wall.at(by[h["id"]]["at"])
            want = ((np.array(h["p"]) - FOOT) @ A * MPU, (np.array(h["p"]) - FOOT) @ UP * MPU)
            assert math.hypot(s - shift - want[0], hh - want[1]) < 0.12, (h["id"], s - shift, hh, want)     # a2 is proud of the plane
        back = wall.photo(*wall.at(by["a1"]["at"]), by["a1"]["out_m"])
        assert math.dist(back, by["a1"]["at"]) < 2e-3
        # the line: cut where the slab hides it, each part on the photo's own pixels, and simplified
        mine = [one for one in doc["lines"] if one.get("climb") == "c1"]
        assert len(mine) == 2 and {one["id"] for one in mine} == {"m1a", "m1b"}, [one["id"] for one in doc["lines"]]
        assert all(one["from"] == "mesh" and one["on"] and one["name"] == "Made Up" and 2 <= len(one["pts"]) <= 12 for one in mine)
        first = flightmesh.shown(n, beta.project(cams[n], size, LINE[0]), size)
        last = flightmesh.shown(n, beta.project(cams[n], size, LINE[-1]), size)
        assert math.dist(mine[0]["pts"][0], first) < 2e-3 and math.dist(mine[1]["pts"][-1], last) < 2e-3
        for one in mine:
            for at in one["pts"]:
                s, hh = wall.at(at)
                s -= shift
                assert not (2.2 * MPU < s < 4.8 * MPU and 11.2 * MPU < hh < 13.8 * MPU), (s, hh)      # not under the slab
                # on the line as drawn: near one of its segments, in metres
                near = min(_d for _d in (np.linalg.norm(np.cross(b - a, a - on_wall(s / MPU, hh / MPU))) / np.linalg.norm(b - a)
                                         for a, b in zip(LINE, LINE[1:])))
                assert near * MPU < 0.1, near
        assert not any(one.get("climb") == "c2" for one in doc["lines"])
        assert any("Round the Back" in note for note in notes) and any("2 of 5 holds" in note for note in notes), notes
        assert doc["place"] is None and doc["foot"] is None
        print(f"a flight from a photo stored {n} quarter turns round: lean {c['lean']}, turn {c['turn']}, "
              f"{doc['scale']['m']} m off, worst {err.max() * 100:.1f} cm: OK")
    assert flightmesh.start(d, photos_dir, "p0.jpg", [], [], MPU, mesh=mesh)[0]["camera"]["lean"] == LEAN     # nothing marked: all the photo's rock

    # ---- where the photographer stood, and the bearing they looked
    doc, _ = flightmesh.start(d, photos_dir, "p0.jpg", LINES, HOLDS, MPU, heading_deg=40.0, place={"lat": 37.0, "lng": -119.0}, mesh=mesh)
    look = TARGET - CENTRE
    off = (doc["place"]["bearing"] - (40.0 + math.degrees(math.atan2(look[0], -look[2]))) + 180) % 360 - 180
    assert abs(off) < 1.5, doc["place"]       # the photo's middle is a degree off the lens's
    mid = (V.min(0) + V.max(0)) / 2
    north0 = flightmesh.start(d, photos_dir, "p0.jpg", [], [], MPU, heading_deg=0.0, place=(37.0, -119.0), mesh=mesh)[0]["place"]
    assert abs((north0["lat"] - 37.0) * flightmesh.EARTH_M - -(CENTRE[2] - mid[2]) * MPU) < 0.05          # -Z is north
    assert abs((north0["lng"] + 119.0) * flightmesh.EARTH_M * math.cos(math.radians(37.0)) - (CENTRE[0] - mid[0]) * MPU) < 0.05
    east0 = flightmesh.start(d, photos_dir, "p0.jpg", [], [], MPU, heading_deg=90.0, place=(37.0, -119.0), mesh=mesh)[0]["place"]
    assert abs((east0["lng"] + 119.0) * flightmesh.EARTH_M * math.cos(math.radians(37.0)) - -(CENTRE[2] - mid[2]) * MPU) < 0.05   # -Z is east
    doc, notes = flightmesh.start(d, photos_dir, "p0.jpg", [], [], MPU, place=(37.0, -119.0), mesh=mesh)
    assert doc["place"] is None and any("Which way" in note for note in notes)
    print("the photographer's place and bearing: OK")

    # ---- what can't be started from
    for name, why in (("nope.jpg", "placed"), ("away.jpg", "too little"), ("side.jpg", "along")):
        try:
            flightmesh.start(d, photos_dir, name, LINES, HOLDS, MPU, mesh=mesh)
            raise AssertionError(name)
        except ValueError as e:
            assert why in str(e), (name, e)
    try:
        flightmesh.start(d, photos_dir, "p0.jpg", LINES, HOLDS, 0, mesh=mesh)
        raise AssertionError("no size")
    except ValueError:
        pass
    print("photos no flight can start from say why: OK")

    # ---- the mesh read from its own folder, as the server would have it
    import pipeline
    pipeline.write_ply(d / "mesh.ply", [tuple(v) for v in V], [(120, 110, 100)] * len(V), [tuple(int(i) for i in f) for f in F])
    doc2, _ = flightmesh.start(d, photos_dir, "p1.jpg", LINES, HOLDS, MPU)
    doc1, _ = flightmesh.start(d, photos_dir, "p1.jpg", LINES, HOLDS, MPU, mesh=mesh)
    assert abs(doc2["scale"]["m"] - doc1["scale"]["m"]) < 0.01 and len(doc2["lines"]) == len(doc1["lines"])
    print("the mesh read from its folder: OK")

    # ---- which photos to start from
    sets = [{"id": "s1", "name": "Set", "climb": "c1", "holds": HOLDS[:4]}, {"id": "s2", "name": "Again", "climb": "c1", "holds": HOLDS[:2]}]
    best = flightmesh.photos(d, photos_dir, LINES[:1], sets)
    names = [p["name"] for p in best]
    assert "gone.jpg" not in names and len(names) == 7, names
    assert names[-1] == "yt_0a1b2c_004.jpg" and best[-1]["video"] and not any(p["video"] for p in best[:-1])
    assert set(names[:4]) == {"p0.jpg", "p1.jpg", "p2.jpg", "p3.jpg"} and names[-2] == "away.jpg", names
    assert best[0]["lines"] == 1 and best[0]["holds"] == 4 and best[0]["score"] > best[4]["score"] > 0, best
    assert names.index("side.jpg") == 4 and best[-2]["score"] == 0 and best[-2]["lines"] == 0
    assert [p["name"] for p in flightmesh.photos(d, None, [], [])][-1] == "yt_0a1b2c_004.jpg"
    assert flightmesh.photos(pathlib.Path(tmp) / "none", None, LINES, sets) == []
    print("the photos to start from, best first, a video's frames last: OK")

print(f"worst round trip {worst * 100:.1f} cm")
print("ALL FLIGHTMESH TESTS PASSED")
