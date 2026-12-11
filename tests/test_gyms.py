#!/usr/bin/env python3
"""Gyms (gyms.py), their walls (gymwall.py) and their hold libraries (holdlib.py), on made-up walls (gym_fixture.py):
which gym a capture is of; a wall's panels and the holds on them; a hold found again, turned, from below; a gym's walls
from two captures."""
from __future__ import annotations

import json
import math
import pathlib
import shutil
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))

import numpy as np  # noqa: E402

import boards  # noqa: E402
import captureplan  # noqa: E402
import frames  # noqa: E402
import gymwall  # noqa: E402
import gyms  # noqa: E402
import holdlib  # noqa: E402
from capture_fixture import quat  # noqa: E402
from gym_fixture import below, front, shape, wall, write_mesh  # noqa: E402

tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-gyms-"))
rng = np.random.default_rng(11)

# ---- which gym a capture is of --------------------------------------------------------------------------------------
root = tmp / "gyms"
here = (34.1601, -118.1353)
a = gyms.assign(root, "p1", *here, now=1.0)
assert a["name"] == f"Gym {a['id']}" and not a["named"], a
north = lambda m: (here[0] + m / 111_195.0, here[1])  # noqa: E731
assert abs(gyms.metres(*here, *north(400)) - 400) < 1
assert gyms.assign(root, "p2", *north(390), now=2.0)["id"] == a["id"], "a capture a quarter of a mile off is of the same gym"
b = gyms.assign(root, "p3", *north(1200), name="  The   Other Gym ", now=3.0)
assert b["id"] != a["id"] and b["name"] == "The Other Gym" and b["named"], b
assert gyms.assign(root, "p4", None, None, like="p3")["id"] == b["id"], "a capture adding to a gym capture's mesh is of its gym, with no fix of its own"
assert gyms.assign(root, "p5", None, None) is None, "and one nothing places is of none"
assert gyms.assign(root, "p2", *north(1200))["id"] == a["id"], "a capture stays in the gym it was put in"
assert gyms.of_project(root, "p4")["id"] == b["id"] and gyms.of_project(root, "p5") is None
assert gyms.near(root, *north(100))["id"] == a["id"] and gyms.near(root, *north(700)) is None
assert gyms.near(root, *north(700), radius_m=900) is not None
gyms.note_mesh(root, "p1", "aa11")
assert gyms.of_mesh(root, "aa11")["id"] == a["id"]
assert gyms.rename(root, a["id"], "Home wall")["name"] == "Home wall" and gyms.get(root, a["id"])["named"]
g = gyms.get(root, a["id"])
assert abs(g["lat"] - (here[0] + north(390)[0]) / 2) < 1e-5, "a gym is where the middle one of its captures was taken"
gyms.drop(root, "p2")
assert gyms.of_project(root, "p2") is None
# a capture in the wrong gym (a fix indoors a few hundred metres out) is moved: to a gym of its own, or to another
assert gyms.assign(root, "p6", *north(250), now=6.0)["id"] == a["id"], "as the first real gym capture joined a wall at a home 250 m away"
old, own = gyms.move(root, "p6", now=7.0)
assert old["id"] == a["id"] and own["id"] not in (a["id"], b["id"]) and own["name"] == f"Gym {own['id']}" and gyms.of_project(root, "p6")["id"] == own["id"]
assert abs(own["lat"] - north(250)[0]) < 1e-5 and abs(gyms.get(root, a["id"])["lat"] - here[0]) < 1e-5, "each gym is where its own captures were taken"
assert gyms.assign(root, "p7", *north(260), now=8.0)["id"] == own["id"], "and the next capture there is of the new one, the nearer"
assert gyms.move(root, "p7", b["id"])[1]["id"] == b["id"] and gyms.of_project(root, "p7")["id"] == b["id"]
assert gyms.move(root, "p7", b["id"]) is None and gyms.move(root, "p7", "00000000") is None and gyms.move(root, "nope") is None
assert [c["project"] for c in gyms.get(root, own["id"])["captures"]] == ["p6"] and len(gyms.load(root)) == 3

# where a capture was taken: its photos' own fixes, not its record's `place` (an older app's average of the whole way there)
shot = lambda at, acc=12.0: {"name": "x.jpg", "kept": True, "blob": {"gps": {"lat": at[0], "lng": at[1], "acc": acc}}}  # noqa: E731
rec_far = {"place": {"lat": north(1200)[0], "lng": here[1], "acc_m": 1.0, "n": 300, "seconds": 2000.0},
           "shots": [shot(north(2400 + d)) for d in (0, 8, -6, 15)] + [shot(north(5000), acc=400.0), {"name": "y.jpg", "blob": {}}]}
lat, lng, by = gyms.fix_of(rec_far)
assert by == "photos" and abs(gyms.metres(lat, lng, *north(2404)) ) < 6, (lat, lng, by)
assert gyms.fix_of({"place": rec_far["place"], "shots": rec_far["shots"][:2]})[2] == "place", "two photos' fixes aren't enough to say"
assert gyms.fix_of({"shots": []}) is None and gyms.fix_of({"place": {"lat": 0.0, "lng": 0.0}}) is None and gyms.fix_of(None) is None
# captures put in gyms by such places are put again by their photos' fixes, as the first real ones were: one that joined
# a wall at a home on the way, and two that made a gym of their own between there and where all three were taken
root2 = tmp / "gyms2"
home = gyms.assign(root2, "h1", *here, now=1.0)
assert gyms.assign(root2, "h2", *north(3), now=2.0)["id"] == home["id"] and gyms.assign(root2, "g1", *north(250), now=3.0)["id"] == home["id"]
mid = gyms.assign(root2, "g2", *north(1000), now=4.0)
assert mid["id"] != home["id"] and gyms.assign(root2, "g3", *north(1100), now=5.0)["id"] == mid["id"]
was, real = gyms.refix(root2, "g1", lat, lng, now=6.0)
assert was["id"] == home["id"] and real["id"] not in (home["id"], mid["id"]) and gyms.metres(real["lat"], real["lng"], lat, lng) < 1
assert abs(gyms.get(root2, home["id"])["lat"] - (here[0] + north(3)[0]) / 2) < 1e-5, "the home wall is where its own two were taken again"
assert gyms.refix(root2, "g2", *north(2411))[1]["id"] == real["id"] and gyms.get(root2, mid["id"]) is not None
assert gyms.refix(root2, "g3", *north(2395))[1]["id"] == real["id"] and gyms.get(root2, mid["id"]) is None, "a gym nobody named, left with no capture, goes"
assert sorted(c["project"] for c in gyms.get(root2, real["id"])["captures"]) == ["g1", "g2", "g3"] and len(gyms.load(root2)) == 2
# one whose fix was a little out stays where it is; so does a gym's only capture with no other gym near (the gym moves with it)
assert gyms.refix(root2, "g2", *north(2380)) is None and gyms.of_project(root2, "g2")["id"] == real["id"]
lone = gyms.assign(root2, "g4", *north(5000), now=7.0)
assert gyms.refix(root2, "g4", *north(6000)) is None and abs(gyms.get(root2, lone["id"])["lat"] - north(6000)[0]) < 1e-5
assert gyms.refix(root2, "nope", *here) is None

# ---- grids -----------------------------------------------------------------------------------------------------------
m = np.zeros((8, 9), bool)
m[1:7, 1:8] = True
m[3:5, 3:6] = False        # a hole
m[0, 0] = True             # touching the rest only at a corner
lab, n = gymwall.label(m)
assert n == 1 and gymwall.label(m, diagonal=False)[1] == 2
assert gymwall.fill_holes(m)[3:5, 3:6].all() and not gymwall.fill_holes(m)[7, 8]
assert gymwall.dilate(m)[7, 8] and not gymwall.erode(m)[1, 1] and gymwall.erode(gymwall.dilate(m))[3:5, 3:6].all(), "grown then shrunk, a small hole is closed"
assert gymwall.hull([(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5)]) == [[0, 0], [1, 0], [1, 1], [0, 1]]


# ---- a wall's panels, and the holds on them ------------------------------------------------------------------------------
def place(seeds, cols=4, size=(2.4, 2.0), jitter=0.05):
    out = []
    for k, s in enumerate(seeds):
        x = 0.3 + (k % cols) * (size[0] - 0.6) / (cols - 1) + rng.uniform(-jitter, jitter)
        y = 0.3 + (k // cols) * 0.45 + rng.uniform(-jitter, jitter)
        out.append({"seed": s, "at": (x, y), "turn_deg": float(rng.uniform(0, 360))})
    return out


def looked(w, cams):
    """A made-up wall's panels and holds, each hold with which made-up hold it is (truth) and how that one was turned."""
    k = w["metres_per_unit"]
    V = w["V"] * k
    cs = holdlib.cameras(cams, k)
    pans, owner = gymwall.panels(V, w["F"], eyes=np.array([c["c"] for c in cs]))
    holds, notes = holdlib.cut(V, w["F"], pans, owner, cs)
    fr = w["frame"]
    for h in holds:
        d = [float(np.linalg.norm(h.p - (fr["o"] + p["at"][0] * fr["u"] + p["at"][1] * fr["v"]))) for p in w["placed"]]
        j = int(np.argmin(d))
        h.truth, h.turn, h.off = w["placed"][j]["seed"], w["placed"][j]["turn_deg"], d[j]
    return pans, holds, notes


seeds = list(range(12))
w1 = wall(place(seeds), seed=1, noise_m=0.0015, overhang_deg=15.0)
c1 = front(w1)
pans, holds, notes = looked(w1, c1)
assert sorted(p.kind for p in pans) == ["floor", "wall"], [p.kind for p in pans]
wallp = next(p for p in pans if p.kind == "wall")
assert abs(wallp.overhang_deg - 15.0) < 0.3, wallp.overhang_deg
assert math.degrees(math.acos(float(wallp.n @ w1["frame"]["n"]))) < 0.3 and math.degrees(math.acos(float(wallp.v @ w1["frame"]["v"]))) < 0.5
assert 0.8 * 4.8 < wallp.area + sum(h.area for h in holds) <= 4.9, wallp.area
assert 0.001 < wallp.rough < 0.0025, wallp.rough
again = gymwall.Panel.of(json.loads(json.dumps(wallp.record())))
assert (again.mask == wallp.mask).all() and np.allclose(again.o, wallp.o, atol=1e-4) and again.kind == "wall" and abs(again.rough - wallp.rough) < 1e-5
assert again.contains(0.0, 0.0) and not again.contains(5.0, 0.0)
assert not notes and len(holds) == 12, (len(holds), notes)
assert sorted(h.truth for h in holds) == seeds and max(h.off for h in holds) < 0.015, "each hold is found, where it is"
assert all(h.seen > 0.9 and h.full for h in holds), "photographed all round, all of each was seen"
for h in holds:
    f, _ = shape(h.truth)
    truth_h = float(max(f(x, y) for x in np.linspace(-0.12, 0.12, 49) for y in np.linspace(-0.12, 0.12, 49)))
    assert abs(h.h_m - truth_h) < 0.006, (h.id, h.h_m, truth_h)
    assert h.V[:, 2].max() < h.h_m + 0.004 and h.V[:, 2].min() > -0.01 and (np.abs(h.V[:, :2]).max() < h.H.shape[0] * holdlib.CELL)
    nz = np.cross(h.V[h.F[:, 1]] - h.V[h.F[:, 0]], h.V[h.F[:, 2]] - h.V[h.F[:, 0]])[:, 2]
    assert nz.sum() > 0, "a model's faces face out of the wall"

# one hold from close up: a mesh with less wall in all than a panel is asked to have (the first real capture of a hold was
# 0.15 m2, and found no panel). Its wall is still a panel, and the hold's own flat face isn't one
assert gymwall.least_area(5.0) == gymwall.MIN_AREA and abs(gymwall.least_area(0.2) - 0.05) < 1e-9 and gymwall.least_area(0.01) == gymwall.SMALL_AREA
near = wall([{"seed": 0, "at": (0.22, 0.22), "flat": (0.1, 0.06)}], size=(0.45, 0.45), floor=False, seed=6)
kn = near["metres_per_unit"]
cn = holdlib.cameras(front(near), kn)
eyes_n = np.array([c["c"] for c in cn])
assert gymwall.panels(near["V"] * kn, near["F"], eyes=eyes_n, min_area=gymwall.MIN_AREA)[0] == [], "under the area a wall's panel has, none"
np_, no_ = gymwall.panels(near["V"] * kn, near["F"], eyes=eyes_n)
assert [p.kind for p in np_] == ["wall"] and 0.12 < np_[0].area < 0.18, [(p.kind, p.area) for p in np_]
hn = holdlib.cut(near["V"] * kn, near["F"], np_, no_, cn)[0]
assert len(hn) == 1 and abs(hn[0].h_m - 0.06) < 0.006 and 0.09 < hn[0].r_m < 0.16, [(h.r_m, h.h_m) for h in hn]
small, _ = gymwall.panels(near["V"] * kn, near["F"], eyes=eyes_n, min_area=0.02)
assert [p.kind for p in small] == ["wall"], "its flat top (0.03 m2) stands out from the wall round it: not a panel, whatever the least area"
assert not gymwall._on_a_panel(np_[0].point(np.array([0.0, 0.05]), np.array([0.0, 0.05]), 0.6), 0.03, np_), "a flat piece far off a panel isn't something on it"

# a hold seen from one side: the mesher bridges from its crest down to the wall behind with a few big triangles (over
# half of the first real hold's model was that). Whichever cameras face them, those aren't seen
step = 0.004
part = wall([{"seed": 4, "at": (0.3, 0.3), "turn_deg": 0.0, "r": 0.08, "h": 0.05}], size=(0.6, 0.6), step=step, floor=False, seed=8, noise_m=0.0005)
nx = ny = int(0.6 / step) + 1
j0, j1, i0, i1, s10 = 75, 75 + 40, 75 - 40, 75 + 40, 10
cells = np.arange((ny - 1) * (nx - 1)).reshape(ny - 1, nx - 1)
gone = cells[i0:i1, j0:j1].ravel()
keep = np.ones(len(part["F"]), bool)
keep[gone] = keep[gone + (ny - 1) * (nx - 1)] = False
at = lambda i, j: i * nx + j  # noqa: E731
fan = [t for i in range(i0, i1, s10) for t in ((at(i, j0), at(i, j1), at(i + s10, j1)), (at(i, j0), at(i + s10, j1), at(i + s10, j0)))]
bridged = {**part, "F": np.vstack([part["F"][keep], np.array(fan)])}
kp = part["metres_per_unit"]
cp = holdlib.cameras(front(part), kp)
pp, po = gymwall.panels(bridged["V"] * kp, bridged["F"], eyes=np.array([c["c"] for c in cp]))
hb = holdlib.cut(bridged["V"] * kp, bridged["F"], pp, po, cp)[0]
whole = holdlib.cut(part["V"] * kp, part["F"], *gymwall.panels(part["V"] * kp, part["F"], eyes=np.array([c["c"] for c in cp])), cp)[0]
assert len(hb) == 1 and len(whole) == 1 and whole[0].seen > 0.9 and whole[0].full, [(h.seen, h.full) for h in whole]
assert 0.3 < hb[0].seen / (1 - hb[0].open) < 0.7 and not hb[0].full, hb[0].seen
was, holdlib.FILL_AREAS = holdlib.FILL_AREAS, 1e12
try:
    one = holdlib.cut(bridged["V"] * kp, bridged["F"], pp, po, cp)[0][0]
    assert one.seen / (1 - one.open) > 0.9, "which is that rule's doing: the cameras face the bridge"
finally:
    holdlib.FILL_AREAS = was
assert hb[0].open < 0.3 and whole[0].open < 0.02, "nothing missing of it but the bridge's two ends, which are open"

# the same side of it not meshed at all: a hole, which counts as surface not seen, and over which its map knows nothing.
# A mesh's corners split where its texture is cut are no holes; and a mesh that ends at the hold has one there
holed = part["F"][keep]
hh = holdlib.cut(part["V"] * kp, holed, *gymwall.panels(part["V"] * kp, holed, eyes=np.array([c["c"] for c in cp])), cp)[0]
assert len(hh) == 1 and 0.2 < hh[0].open < 0.6 and hh[0].seen < 0.75 and not hh[0].full, [(h.open, h.seen) for h in hh]
lost = abs(whole[0].open - hh[0].open) * float(np.linalg.norm(np.cross(*[whole[0].V[whole[0].F[:, k]] - whole[0].V[whole[0].F[:, 0]] for k in (1, 2)]), axis=1).sum() / 2)
assert 0.002 < lost < 0.03, lost
assert (~hh[0].M).sum() > (~whole[0].M).sum() + 20, "the cells over the hole aren't known to be bare wall"
Vs, Fs = (part["V"] * kp)[part["F"]].reshape(-1, 3), np.arange(3 * len(part["F"])).reshape(-1, 3)
split = holdlib.cut(Vs, Fs, *gymwall.panels(Vs, Fs, eyes=np.array([c["c"] for c in cp])), cp)[0]
assert len(split) == 1 and abs(split[0].open - whole[0].open) < 0.01, split[0].open
# looked over again, a hold's model is what's made of its mesh now, even where less of it was seen than was thought
with tempfile.TemporaryDirectory() as td:
    lib = holdlib.Library(pathlib.Path(td))
    lib.take(whole[0], "m1")
    lib.forget("m1")
    worse = holdlib.Hold(whole[0].id, 0, whole[0].at, whole[0].p, whole[0].H, whole[0].M, whole[0].V, whole[0].F, hh[0].seen, rough=whole[0].rough, open_share=hh[0].open)
    again = lib.take(worse, "m1")
    assert (again["better"] and not again["new"] and lib.holds[0]["seen"] == round(hh[0].seen, 3) and lib.holds[0]["open"] == round(hh[0].open, 3) and not lib.holds[0]["full"])
    lib.forget("m1")
    assert lib.take(whole[0], "m1")["better"] and lib.holds[0]["full"]

# two captures, each missing another side of the hold (not meshed there): its model is both, merged, and knows more of it
# than either; a sighting the library may not take (one of a capture still to be approved) is left out until it may
def holed_at(lo: int, hi: int):
    cut_out = cells[i0:i1, lo:hi].ravel()
    k = np.ones(len(part["F"]), bool)
    k[cut_out] = k[cut_out + (ny - 1) * (nx - 1)] = False
    F = part["F"][k]
    return holdlib.cut(part["V"] * kp, F, *gymwall.panels(part["V"] * kp, F, eyes=np.array([c["c"] for c in cp])), cp)[0]


right, left = holed_at(89, 120), holed_at(30, 61)
assert len(right) == 1 and len(left) == 1 and right[0].open > 0.05 and left[0].open > 0.05 and right[0].S is not None, (right[0].open, left[0].open)
allowed = {"p1"}
with tempfile.TemporaryDirectory() as td:
    lib = holdlib.Library(pathlib.Path(td), may_merge=lambda eid, inst: inst["project"] in allowed)
    first = lib.take(right[0], "m1", "p1")
    other = lib.take(left[0], "m2", "p2")
    e = lib.holds[0]
    assert len(lib.holds) == 1 and other["lib"] == first["lib"] and not other["new"], other
    assert not other["better"] and e["merged"] == ["m1_h1"] and e["seen"] == round(right[0].seen, 3), "p2's isn't taken yet"
    assert (pathlib.Path(td) / "holds" / e["id"] / "m2_h1.npz").is_file()
    ways = lib.unseen(e)        # what isn't seen of it faces where m1's hole is
    assert ways and ways[0][0] > 0.9 and captureplan.sides_for(ways, (0, 0, 1)) == ["right"], ways
    assert captureplan.sides_for([[w[1], -w[0], w[2], w[3]] for w in ways], (0, 0, 1)) == ["below"], "turned a quarter on its wall"
    allowed.add("p2")
    v = e["model_v"]
    assert lib.remodel(e) and e["model_v"] == v + 1 and sorted(e["merged"]) == ["m1_h1", "m2_h1"], e
    assert e["seen"] > max(right[0].seen, left[0].seen) + 0.05 and e["open"] < min(right[0].open, left[0].open), (e["seen"], e["open"], right[0].seen, left[0].seen)
    assert e["unseen"] == [] and lib.unseen(e) == [] and captureplan.sides_for([], (0, 0, 1)) is None, "each saw the other's hole: nothing left"
    merged = holdlib.load_map(pathlib.Path(td), e["id"])
    assert len(merged["F"]) > max(len(right[0].F), len(left[0].F)) and len(merged["F"]) < len(right[0].F) + len(left[0].F)
    assert merged["V"][:, 0].min() < right[0].V[:, 0].min() - 0.01 or merged["V"][:, 0].max() > right[0].V[:, 0].max() + 0.01, "it reaches where the base had no mesh"
    assert float(merged["V"][:, 2].max()) < 0.056 and float(merged["V"][:, 2].min()) > -0.01
    assert not lib.remodel(e), "nothing changed: made again only when its sightings are"
    lib.forget("m2")
    assert lib.settle() == 1 and e["merged"] == ["m1_h1"] and not (pathlib.Path(td) / "holds" / e["id"] / "m2_h1.npz").exists()
    lib.forget("m1")
    assert lib.prune() == 1 and not (pathlib.Path(td) / "holds" / e["id"]).exists()

# no floor holds unless asked for: a hold lying on the floor is one only with floors
k1 = w1["metres_per_unit"]
flat = wall([{"seed": 3, "at": (0.5, 0.5), "turn_deg": 20.0}], size=(1.2, 1.0), overhang_deg=-90.0, floor=False, seed=5)     # a wall laid flat: a floor
cf = holdlib.cameras(front(flat), flat["metres_per_unit"])
fp, fo = gymwall.panels(flat["V"] * flat["metres_per_unit"], flat["F"], eyes=np.array([c["c"] for c in cf]))
assert [p.kind for p in fp] == ["floor"]
assert holdlib.cut(flat["V"] * flat["metres_per_unit"], flat["F"], fp, fo, cf)[0] == []
assert len(holdlib.cut(flat["V"] * flat["metres_per_unit"], flat["F"], fp, fo, cf, floors=True)[0]) == 1

# ---- the same holds, set again elsewhere at other turns, seen only from below ------------------------------------------------
order = [int(s) for s in rng.permutation(seeds)]
w2 = wall(place(order), seed=2, noise_m=0.0015, overhang_deg=5.0, yaw_deg=-70.0, metres_per_unit=0.9, floor=False)
c2 = below(w2)
pans2, holds2, _ = looked(w2, c2)
assert len(holds2) == 12 and all(0.4 < h.seen < 0.95 for h in holds2), [round(h.seen, 2) for h in holds2]
by_truth = {h.truth: h for h in holds}
same, other = [], []
for h in holds2:
    for model in holds:
        if max(model.r_m, h.r_m) / min(model.r_m, h.r_m) > holdlib.SIZE_RATIO:
            continue
        pose = holdlib.align((h.H, h.M), (model.H, model.M), None, (h.rough, model.rough))
        if pose is None:
            continue
        if model.truth == h.truth:
            turn_off = abs((pose["turn_deg"] - (h.turn - model.turn) + 180) % 360 - 180)
            assert turn_off < 8 and math.hypot(*pose["shift"]) < 0.012, (h.truth, turn_off, pose)      # how well it then lies on it is checked below
            same.append(pose["score"])
        elif pose["iou"] >= holdlib.IOU_LEAST:
            other.append(pose["score"])
assert len(same) == 12 and max(same) < 0.85 * holdlib.SCORE_MOST, sorted(same)
assert min(other) > 1.15 * holdlib.SCORE_MOST, sorted(other)[:5]

# ---- the library ------------------------------------------------------------------------------------------------------
gdir = gyms.folder(root, a["id"])
write_mesh(tmp / "m1", w1)
fr1, k1 = w1["frame"], w1["metres_per_unit"]
marks = [{"id": f"g{i}", "p": list((fr1["o"] + p["at"][0] * fr1["u"] + p["at"][1] * fr1["v"] + 0.02 * fr1["n"]) / k1)} for i, p in enumerate(w1["placed"][:5])]
marks.append({"id": "gX", "p": list((fr1["o"] + 2.2 * fr1["u"] + 1.9 * fr1["v"]) / k1)})       # bare wall: no hold there
# what the phone made of the first as it photographed it (an app's record from v 10): facing 10 degrees off square to the wall
lean = math.radians(10.0)
marks[0].update(front=list(math.cos(lean) * fr1["n"] + math.sin(lean) * fr1["u"]), front_from="wall", sides=["front", "left"],
                sides_of=["front", "left", "right", "above"], sides_out=["below"], views=9)
said: list[str] = []
r1 = gyms.run(tmp / "m1", gdir, a["id"], "m1", "p1", k1, c1, marked=marks, log=said.append, now=10.0)
assert len(r1["holds"]) == 12 and all(h["new"] and h["full"] and h["lib"] and not h["filled"] for h in r1["holds"]), r1["holds"][0]
assert sorted(h["marked"] for h in r1["holds"] if h["marked"]) == [f"g{i}" for i in range(5)] and [u["id"] for u in r1["unmodelled"]] == ["gX"]
assert "12 hold(s)" in said[-2] and "12 new to it" in said[-2] and "1 of the 6 the phone marked" in said[-2], said
# held against the mesh: how far the phone had it from its bump, and how far off its wall it took it to face
ph = next(h for h in r1["holds"] if h["marked"] == "g0")["phone"]
assert ph["off_m"] < 0.03 and abs(ph["front_off_deg"] - 10.0) < 0.6 and ph["sides"] == ["front", "left"] and ph["views"] == 9, ph
assert "the phone had g0" in said[-1] and "facing 10° off its wall (by the wall round it)" in said[-1] and "front, left of front, left, right, above (below left out" in said[-1], said[-1]
assert all(set(h["phone"]) == {"off_m"} for h in r1["holds"] if h["marked"] and h["marked"] != "g0"), "an older app's holds: only how far off"
assert gyms.current(tmp / "m1") and gyms.record(tmp / "m1")["holds"] == r1["holds"]
assert gyms.wanted(r1) == []
lib = holdlib.Library(gdir)
assert len(lib.holds) == 12 and all(e["full"] and e["count"] == 1 and len(e["instances"]) == 1 for e in lib.holds)
one = lib.holds[0]
model = holdlib.load_map(gdir, one["id"])
assert model["H"].shape == (one["n"], one["n"]) and abs(holdlib.height(model["H"]) - one["h_m"]) < 1e-3 and len(model["F"]) == one["faces"]
glb = (gdir / "holds" / f"{one['id']}.glb").read_bytes()
assert glb[:4] == b"glTF" and struct.unpack("<I", glb[8:12])[0] == len(glb)
head = json.loads(glb[20:20 + struct.unpack("<I", glb[12:16])[0]])
assert head["accessors"][0]["count"] == len(model["V"]) and head["accessors"][2]["count"] == model["F"].size and head["accessors"][3]["type"] == "VEC4"
assert abs(head["accessors"][0]["max"][2] - one["h_m"]) < 0.004 and head["accessors"][0]["min"][2] > -0.011, "metres, the wall at 0"

# a hold's matrix puts its library model back on the mesh where the hold is
h0 = r1["holds"][0]
M = np.asarray(h0["matrix"], float).reshape(4, 4).T
top = holdlib.load_map(gdir, h0["lib"])["V"]
on_mesh = (M @ np.c_[top, np.ones(len(top))].T).T[:, :3]
near_mesh = np.abs(w1["V"][None, ::7] - on_mesh[::25, None]).sum(axis=2).min(axis=1)
assert float(np.median(near_mesh)) < 0.02 / k1, float(np.median(near_mesh))

# looked over again, a mesh changes nothing
r1b = gyms.run(tmp / "m1", gdir, a["id"], "m1", "p1", k1, c1, marked=marks, now=11.0)
lib = holdlib.Library(gdir)
assert len(lib.holds) == 12 and all(len(e["instances"]) == 1 for e in lib.holds) and len(r1b["holds"]) == 12
assert [(h["id"], h["lib"], h["new"]) for h in r1b["holds"]] == [(h["id"], h["lib"], False) for h in r1["holds"]], "each the entry it was"

# the second capture: every hold is one the library knows, and known better from it than from below
write_mesh(tmp / "m2", w2)
said.clear()
r2 = gyms.run(tmp / "m2", gdir, a["id"], "m2", "p2", w2["metres_per_unit"], c2, log=said.append, now=20.0)
lib = holdlib.Library(gdir)
assert len(lib.holds) == 12, f"{len(lib.holds)} holds in the library: the same twelve, set again, are the same twelve"
truth_of_lib = {r["lib"]: next(h.truth for h in holds if h.id == r["id"]) for r in r1["holds"]}
for r in r2["holds"]:
    h = next(x for x in holds2 if x.id == r["id"])
    assert r["lib"] and not r["new"] and truth_of_lib[r["lib"]] == h.truth, (r["id"], h.truth, r)
    assert r["full"] and r["filled"] and r["score"] <= holdlib.SCORE_MOST
assert "12 the library knew, 0 new" in said[-1] and "12 known better from the library" in said[-1], said
assert all(e["count"] == 1 and len(e["instances"]) == 2 for e in lib.holds)
# its top, which no photo from below saw, is where the made-up hold's top is: the library's model, laid on it
fr2, k2 = w2["frame"], w2["metres_per_unit"]
worst = 0.0
for r in r2["holds"]:
    placed = next(p for p in w2["placed"] if p["seed"] == truth_of_lib[r["lib"]])
    f, _ = shape(placed["seed"])
    M = np.asarray(r["matrix"], float).reshape(4, 4).T
    P = (M @ np.c_[holdlib.load_map(gdir, r["lib"])["V"], np.ones(len(holdlib.load_map(gdir, r["lib"])["V"]))].T).T[:, :3] * k2 - fr2["o"]
    x, y, z = P @ fr2["u"] - placed["at"][0], P @ fr2["v"] - placed["at"][1], P @ fr2["n"]
    t = math.radians(placed["turn_deg"])
    lx, ly = math.cos(t) * x + math.sin(t) * y, -math.sin(t) * x + math.cos(t) * y
    off = np.abs(z - f(lx, ly))
    worst = max(worst, float(np.percentile(off[z > 0.008], 90)))
assert worst < 0.008, f"the library's models, laid on the holds seen from below, are within {worst * 1000:.1f} mm of them at worst (9 in 10 of their points)"

# a hold the library has never seen is new to it, and wanted close up; one seen too little isn't added
w3 = wall([{"seed": 40, "at": (0.5, 1.0), "turn_deg": 10.0}, {"seed": 5, "at": (1.3, 1.0), "turn_deg": 200.0}], size=(1.8, 1.6), seed=3, noise_m=0.0015, floor=False)
write_mesh(tmp / "m3", w3)
r3 = gyms.run(tmp / "m3", gdir, a["id"], "m3", "p9", w3["metres_per_unit"], below(w3), now=30.0)
new = [r for r in r3["holds"] if r["new"]]
assert len(r3["holds"]) == 2 and len(new) == 1 and not new[0]["full"], r3["holds"]
assert [x["id"] for x in gyms.wanted(r3)] == [new[0]["id"]], "the hold the library doesn't know all round is the one to photograph close up"
lib = holdlib.Library(gdir)
assert len(lib.holds) == 13 and sum(1 for e in lib.holds if not e["full"]) == 1
# seen all round later, it becomes the model, and earlier sightings keep their turns
w4 = wall([{"seed": 40, "at": (0.9, 0.8), "turn_deg": 250.0}], size=(1.8, 1.6), seed=4, noise_m=0.0015)
write_mesh(tmp / "m4", w4)
r4 = gyms.run(tmp / "m4", gdir, a["id"], "m4", "p9", w4["metres_per_unit"], front(w4), now=40.0)
lib = holdlib.Library(gdir)
e40 = next(e for e in lib.holds if e["id"] == new[0]["lib"])
assert len(lib.holds) == 13 and r4["holds"][0]["lib"] == e40["id"] and e40["full"] and e40["source"]["mesh"] == "m4" and e40["model_v"] == 2, e40
assert gyms.wanted(gyms.run(tmp / "m3", gdir, a["id"], "m3", "p9", w3["metres_per_unit"], below(w3), now=41.0)) == [], "and it's no longer wanted in the capture from below"
pack = holdlib.Library(gdir).pack()
assert len(pack["holds"]) == 13 and all(set(h) == {"id", "kind", "r_m", "h_m", "full", "labs"} for h in pack["holds"])
# what a mesh gave goes with it
lib = holdlib.Library(gdir)
for mesh in ("m1", "m2"):
    lib.forget(mesh)
assert lib.prune() == 11 and len(lib.holds) == 2, len(lib.holds)       # left: the hold m3 saw too (seed 5), and m4's

# ---- holds' colours from their photos -------------------------------------------------------------------------------------
assert holdlib.colour_name(holdlib.rgb_to_lab([230, 200, 20])) == "yellow" and holdlib.colour_name(holdlib.rgb_to_lab([30, 110, 200])) == "blue"
back = holdlib.lab_to_hex(holdlib.rgb_to_lab([200, 30, 40]))
assert holdlib.colour_name(holdlib.rgb_to_lab([20, 20, 20])) == "black" and all(abs(int(back[i:i + 2], 16) - c) <= 1 for i, c in ((1, 200), (3, 30), (5, 40))), back
from PIL import Image  # noqa: E402
wc = wall([{"seed": 7, "at": (0.6, 0.6), "turn_deg": 0.0}], size=(1.2, 1.2), seed=6, noise_m=0.001, floor=False)
cc = front(wc)
cs = holdlib.cameras(cc, wc["metres_per_unit"])
pc, oc = gymwall.panels(wc["V"] * wc["metres_per_unit"], wc["F"], eyes=np.array([c["c"] for c in cs]))
hc, _ = holdlib.cut(wc["V"] * wc["metres_per_unit"], wc["F"], pc, oc, cs)
(tmp / "photos").mkdir()
frc = wc["frame"]
for cam, c in zip(cc, cs):      # each photo: grey wall, the hold's own patch of it green
    img = np.full((1920, 1080, 3), 128, np.uint8)
    d = np.array([0.6, 0.6])
    centre = c["R"] @ ((frc["o"] + 0.6 * frc["u"] + 0.6 * frc["v"] + 0.02 * frc["n"]) - c["c"])
    u, v = c["fx"] * centre[0] / centre[2] + c["cx"], c["fy"] * centre[1] / centre[2] + c["cy"]
    yy, xx = np.ogrid[:1920, :1080]
    img[(xx - u) ** 2 + (yy - v) ** 2 < (0.045 / centre[2] * c["fx"]) ** 2] = (30, 160, 60)
    Image.fromarray(img).save(tmp / "photos" / cam["name"], quality=92)
assert holdlib.paint(hc, pc, cs, tmp / "photos") == 1 and holdlib.colour_name(hc[0].lab) == "green", hc[0].lab
assert hc[0].C.shape == (len(hc[0].V), 3)

# ---- a gym's walls, from two captures of one wall ----------------------------------------------------------------------
# the same wall twice, with other holds on it (another set), the second capture's mesh in a frame and size of its own,
# and three photos of the first taken again in the second: what ties them
big = [{"seed": 20 + i, "at": at, "turn_deg": 30.0 * i, "r": 0.15, "h": 0.07} for i, at in enumerate(((0.5, 0.45), (1.5, 0.45), (0.5, 1.15), (1.5, 1.15)))]
set_a = wall(big, size=(2.0, 1.6), seed=7, noise_m=0.001, overhang_deg=20.0, yaw_deg=10.0, metres_per_unit=0.5)
set_b = wall([{"seed": 24 + i, "at": at, "turn_deg": 50.0 * i} for i, at in enumerate(((1.0, 0.4), (1.0, 0.8), (1.0, 1.2)))], size=(2.0, 1.6), seed=8, noise_m=0.001,
             overhang_deg=20.0, yaw_deg=10.0, metres_per_unit=0.5)
turn = math.radians(40.0)
Rb = np.array([[math.cos(turn), 0, math.sin(turn)], [0, 1, 0], [-math.sin(turn), 0, math.cos(turn)]])
sb, tb = 1.7, np.array([0.4, -0.2, 3.0])
set_b["V"] = sb * set_b["V"] @ Rb.T + tb             # b's own coordinates: x_b = sb * Rb @ x_a + tb
set_b["metres_per_unit"] = 0.5 / sb
for key in ("u", "v", "n"):
    set_b["frame"][key] = Rb @ set_b["frame"][key]
set_b["frame"]["o"] = (sb * Rb @ (set_b["frame"]["o"] / 0.5) + tb) * set_b["metres_per_unit"]
ca = front(set_a)
cb = [{**c, "name": "b_" + c["name"]} for c in front(set_b)]


def moved_cam(cam: dict) -> dict:
    """A camera of set_a's frame as set_b's has it."""
    R = holdlib._rotation(cam["q"])
    c = sb * Rb @ (-R.T @ np.asarray(cam["t"], float)) + tb
    R2 = R @ Rb.T
    return {**cam, "q": quat(R2), "t": list(-R2 @ c)}


shared = [moved_cam(c) for c in ca[:5]]
tie = frames.tie(ca, cb + shared)
assert tie["status"] == "tied" and abs(tie["scale"] - sb) < 1e-3, tie
ties = {"wa": gymwall.similarity(tie["scale"], tie["rot"], tie["shift"])}
g2 = gyms.folder(root, b["id"])
write_mesh(tmp / "wa", set_a)
write_mesh(tmp / "wb", set_b)
ra = gyms.run(tmp / "wa", g2, b["id"], "wa", "p3", set_a["metres_per_unit"], ca, now=50.0)
rb = gyms.run(tmp / "wb", g2, b["id"], "wb", "p4", set_b["metres_per_unit"], cb + shared, ties=ties, now=60.0)
assert len(ra["holds"]) == 4 and len(rb["holds"]) == 3 and len(holdlib.Library(g2).holds) == 7
walls = gyms.rebuild_walls(g2, [rb, ra])
assert len(walls["sections"]) == 1, "the two captures are one section: they're tied"
sec = walls["sections"][0]
assert [m["mesh"] for m in sec["meshes"]] == ["wa", "wb"] and sorted(p["kind"] for p in sec["panels"]) == ["floor", "wall"], [p["kind"] for p in sec["panels"]]
wp = next(p for p in sec["panels"] if p["kind"] == "wall")
assert wp["seen"] == 2 and abs(wp["overhang_deg"] - 20.0) < 0.5, wp
alone_a = next(p for p in ra["panels"] if p["kind"] == "wall")
bare = lambda p: sum(sum(r[1::2]) for r in p["grid"]["rows"]) * gymwall.CELL ** 2  # noqa: E731
assert bare(alone_a) < 2.0 * 1.6 - 0.1 and bare(wp) > bare(alone_a) + 0.1, "bare wall one set hid under its holds, the other saw"
assert bare(wp) < 2.0 * 1.6 + 0.3
# with no tie, they're two sections
assert len(gyms.rebuild_walls(g2, [ra, {**rb, "ties": {}}])["sections"]) == 2
walls = gyms.rebuild_walls(g2, [ra, rb])
now_set = gyms.set_now(g2, [ra, rb])
assert len(now_set) == 3 and {s["mesh"] for s in now_set} == {"wb"}, "what's set now is the later capture's holds"
# each in the section's frame (set_a's metres): where the made-up hold is
fa = set_a["frame"]
for s in now_set:
    spot = np.asarray(s["p"]) - fa["o"]
    at = (float(spot @ fa["u"]), float(spot @ fa["v"]))
    assert min(math.hypot(at[0] - p["at"][0], at[1] - p["at"][1]) for p in set_b["placed"]) < 0.02, at
    assert len(s["matrix"]) == 16

# a third capture of that wall, of which it saw bare wall only on the right (the left's is out of its photos, or under
# other holds): by itself it misses the hold on the left, with no wall there to measure it from; with what the first
# capture knows of the wall, it has it
set_c = wall([{"seed": 31, "at": (0.4, 0.8), "turn_deg": 25.0}, {"seed": 32, "at": (1.5, 0.8), "turn_deg": 140.0}], size=(2.0, 1.6), seed=9, noise_m=0.001,
             overhang_deg=20.0, yaw_deg=10.0, metres_per_unit=0.5, floor=False)
fc, kc = set_c["frame"], set_c["metres_per_unit"]
local = set_c["V"] * kc - fc["o"]
across, out_from = local @ fc["u"], local @ fc["n"]
bare_left = ((across[set_c["F"]] < 0.85) & (out_from[set_c["F"]] < 0.004)).all(axis=1)
set_c["F"] = set_c["F"][~bare_left]
cc3 = [{**c, "name": "c_" + c["name"]} for c in front(set_c)] + ca[:5]       # five of the first capture's photos taken again: what ties them
tie_c = frames.tie(ca, cc3)
assert tie_c["status"] == "tied" and abs(tie_c["scale"] - 1) < 1e-6
write_mesh(tmp / "wc", set_c)
alone = gyms.run(tmp / "wc", g2, b["id"], "wc", "p6", kc, cc3, now=70.0)
assert len(alone["holds"]) == 1 and not alone["lent"] and alone["wall_from_others"] == 0, [h["at"] for h in alone["holds"]]
ties_c = {"wa": gymwall.similarity(tie_c["scale"], tie_c["rot"], tie_c["shift"])}
prior = gyms.prior_panels([ra, rb], ties_c, kc)
assert sorted(p.kind for p in prior) == ["floor", "wall"]
said.clear()
helped = gyms.run(tmp / "wc", g2, b["id"], "wc", "p6", kc, cc3, ties=ties_c, prior=prior, log=said.append, now=71.0)
assert len(helped["holds"]) == 2 and helped["wall_from_others"] == 1 and not helped["lent"], (len(helped["holds"]), helped["wall_from_others"], said)
assert "known further from other captures" in said[-1], said[-1]
left = min(helped["holds"], key=lambda h: h["at"][0])
truth_h = float(max(shape(31)[0](x, y) for x in np.linspace(-0.1, 0.1, 41) for y in np.linspace(-0.1, 0.1, 41)))
assert abs(left["h_m"] - truth_h) < 0.006 and left["seen"] > 0.8, (left["h_m"], truth_h, left["seen"])
assert len(gyms.walls_of([ra, rb, helped])["sections"]) == 1 and len(gyms.record(tmp / "wc")["panels"]) == len(alone["panels"]), "its own panels are what it gives the gym's walls"
# a panel only the others saw: all its bare wall gone from this capture's mesh
set_d = wall([{"seed": 33, "at": (1.0, 0.8), "turn_deg": 70.0}], size=(2.0, 1.6), seed=10, noise_m=0.001, overhang_deg=20.0, yaw_deg=10.0, metres_per_unit=0.5, floor=False)
local = set_d["V"] * kc - fc["o"]
set_d["F"] = set_d["F"][~((local @ fc["n"])[set_d["F"]] < 0.004).all(axis=1)]
cd4 = [{**c, "name": "d_" + c["name"]} for c in front(set_d)] + ca[:5]
write_mesh(tmp / "wd", set_d)
assert gyms.run(tmp / "wd", g2, b["id"], "wd", "p7", kc, cd4, now=80.0)["holds"] == []
lone = gyms.run(tmp / "wd", g2, b["id"], "wd", "p7", kc, cd4, ties=ties_c, prior=prior, now=81.0)
assert len(lone["holds"]) == 1 and len(lone["lent"]) == 1 and lone["holds"][0]["panel"] == lone["lent"][0]["id"] and lone["panels"] == [], lone["holds"]
assert len(lone["holds"][0]["matrix"]) == 16 and abs(lone["holds"][0]["at"][0]) < 2 and lone["holds"][0]["lib"]

# captures tied by photos placed against the other's mesh: frames.tie() through gymwall.tie_by_located()
located = [{"name": c["name"], "R": holdlib._rotation(c["q"]).tolist(), "t": c["t"]} for c in ca[:6]]     # set_b's photos, where set_a's mesh has them
found = gymwall.tie_by_located(located, [{**c, "name": ca[i]["name"]} for i, c in enumerate(shared)] + [moved_cam(ca[5])])
assert found and abs(found["scale"] - sb) < 1e-3 and np.allclose(found["rot"], Rb, atol=1e-4), found
assert gymwall.tie_by_located(located[:2], shared) is None

for off, photos, no in ((0, 12, False), (2, 7, True), (3, 65, False), (5, 13, True)):      # real captures' tracking checks
    assert gyms.untracked({"phone": {"photos": photos, "off": {str(k): None for k in range(off)}}}) is no, (off, photos)
assert not gyms.untracked(None) and not gyms.untracked({"ok": True})

# ---- holds found on a simplified copy, their pieces cut again from every face (holdlib.refine()) --------------------------
few = [{"seed": s, "at": (0.5 + 0.7 * k, 0.8), "turn_deg": 40.0 * k} for k, s in enumerate((2, 5, 9))]
fine, coarse = wall(few, size=(2.4, 1.6), step=0.003, seed=31, noise_m=0.0005), wall(few, size=(2.4, 1.6), step=0.009, seed=31, noise_m=0.0005)
kf = fine["metres_per_unit"]
cc = holdlib.cameras(front(fine), kf)
cp_, co_ = gymwall.panels(coarse["V"] * kf, coarse["F"], eyes=np.array([c["c"] for c in cc]))
hc = holdlib.cut(coarse["V"] * kf, coarse["F"], cp_, co_, cc)[0]
hf = holdlib.cut(fine["V"] * kf, fine["F"], *gymwall.panels(fine["V"] * kf, fine["F"], eyes=np.array([c["c"] for c in cc])), cc)[0]
assert len(hc) == len(hf) == 3, (len(hc), len(hf))
before = [len(h.F) for h in hc]
assert holdlib.refine(hc, cp_, fine["V"] * kf, fine["F"], cc, chunk=50_000) == 3
for h in hc:
    twin = min(hf, key=lambda o: float(np.linalg.norm(o.p - h.p)))
    assert 0.85 < len(h.F) / len(twin.F) < 1.15, (len(h.F), len(twin.F), before)       # as many faces as cut from the fine mesh itself
    assert abs(float(h.V[:, 2].max()) - float(twin.V[:, 2].max())) < 0.003 and abs(h.seen - twin.seen) < 0.1, (h.V[:, 2].max(), twin.V[:, 2].max(), h.seen, twin.seen)
    assert h.cut is None and len(h.faces) == len(h.F) and fine["F"][h.faces].max() < len(fine["V"])
assert min(len(h.F) / b for h, b in zip(hc, before)) > 5, "every face, not the copy's"

# a mesh with too many faces to look over whole (gyms.LOOK_FACES): looked over as a simplified copy, its holds' models of
# every face it has, the holds and their entries as found whole
write_mesh(tmp / "fine", fine)
gfine = tmp / "gym-fine"
gfine.mkdir()
whole = gyms.run(tmp / "fine", gfine, a["id"], "fine", "pf", kf, front(fine), now=50.0)
was_look, gyms.LOOK_FACES = gyms.LOOK_FACES, len(fine["F"]) // 8
said = []
try:
    gcopy = tmp / "gym-copy"
    gcopy.mkdir()
    looked_copy = gyms.run(tmp / "fine", gcopy, a["id"], "fine", "pf", kf, front(fine), log=said.append, now=50.0)
finally:
    gyms.LOOK_FACES = was_look
assert any("looked over as" in x for x in said), said
assert len(looked_copy["holds"]) == len(whole["holds"]) == 3, (len(looked_copy["holds"]), len(whole["holds"]))
for gd, rec_ in ((gfine, whole), (gcopy, looked_copy)):
    lib_ = holdlib.Library(gd)
    for row in rec_["holds"]:
        e = next(e for e in lib_.holds if e["id"] == row["lib"])
        row["faces"] = len(lib_.piece(e["id"], next(i for i in e["instances"] if i["hold"] == row["id"]))["F"])
for x, y in zip(sorted(whole["holds"], key=lambda r: r["p"]), sorted(looked_copy["holds"], key=lambda r: r["p"])):
    assert 0.85 < y["faces"] / x["faces"] < 1.15 and abs(y["h_m"] - x["h_m"]) < 0.004, (x["faces"], y["faces"], x["h_m"], y["h_m"])

# holds meshed again on their own (holddetail.run(): gyms.run()'s details): a coarse mesh's holds' models are of those
import holddetail  # noqa: E402
write_mesh(tmp / "coarse", coarse)
gco, gco2 = tmp / "gym-coarse", tmp / "gym-coarse2"
gco.mkdir()
gco2.mkdir()
plain = gyms.run(tmp / "coarse", gco, a["id"], "coarse", "pc", kf, front(fine), now=50.0)
details = [{"p": row["p"], "V": holddetail.cut(fine["V"] * kf, fine["F"], np.asarray(row["p"]) * kf, 0.15)[0],
            "F": holddetail.cut(fine["V"] * kf, fine["F"], np.asarray(row["p"]) * kf, 0.15)[1]} for row in plain["holds"]]
said = []
detailed = gyms.run(tmp / "coarse", gco2, a["id"], "coarse", "pc", kf, front(fine), now=50.0, details=details, log=said.append)
assert any("3 of its holds' pieces cut from their own meshes" in x for x in said), said
for gd, rec_ in ((gco, plain), (gco2, detailed)):
    lib_ = holdlib.Library(gd)
    for row in rec_["holds"]:
        e = next(e for e in lib_.holds if e["id"] == row["lib"])
        row["faces"] = len(lib_.piece(e["id"], next(i for i in e["instances"] if i["hold"] == row["id"]))["F"])
for x, y, z in zip(*(sorted(r["holds"], key=lambda r: r["p"]) for r in (whole, plain, detailed))):
    assert y["faces"] * 5 < z["faces"] and 0.85 < z["faces"] / x["faces"] < 1.15, (x["faces"], y["faces"], z["faces"])

# its walls and holds looked at on a machine (gyms.look_task(), remote_job.py --task gymlook: look_from_task(), pack_look()),
# for a mesh too big for the server: the look-over of what came back (load_look(), run()'s looked) is the same as here
job = tmp / "look-job"
shutil.copytree(tmp / "coarse", job / "mesh")
(job / "mesh" / gyms.LOOK_DIR / "details").mkdir(parents=True)
files = []
for k, dd in enumerate(details):
    holddetail.write_ply(job / "mesh" / gyms.LOOK_DIR / "details" / f"h{k}.ply", dd["V"], dd["F"])
    files.append({"p": dd["p"], "file": job / "mesh" / gyms.LOOK_DIR / "details" / f"h{k}.ply"})
lend = gymwall.panels(fine["V"] * kf, fine["F"], eyes=np.array([c["c"] for c in cc]))[0]
task_, arrays_ = gyms.look_task(kf, front(fine), prior=lend, details=files)
key_ = gyms.look_key(tmp / "coarse", task_)
assert key_ == gyms.look_key(tmp / "coarse", json.loads(json.dumps(task_))) and key_ != gyms.look_key(tmp / "coarse", {**task_, "floors": True})
(job / "task.json").write_text(json.dumps({**task_, "key": key_}))
np.savez(job / "mesh" / gyms.LOOK_DIR / "prior.npz", **arrays_)
gyms.pack_look(gyms.look_from_task(job), job / "out", key_)
assert gyms.load_look(job / "out", "another") is None, "not of what it's asked of now"
came = gyms.load_look(job / "out", key_)
here = gyms.look(tmp / "coarse", kf, front(fine), prior=lend, details=details)
assert [h.id for h in came["holds"]] == [h.id for h in here["holds"]] and len(came["panels"]) == len(here["panels"]) and came["notes"] == here["notes"]
for x, y in zip(came["holds"], here["holds"]):
    assert np.array_equal(x.V, y.V) and np.array_equal(x.F, y.F) and np.array_equal(x.H, y.H) and x.seen == y.seen and x.r_m == y.r_m
for x, y in zip(came["panels"], here["panels"]):
    assert np.array_equal(x.mask, y.mask) and np.array_equal(x.o, y.o)       # (its id's its own: each look names them anew)
gfar, gnear = tmp / "gym-far", tmp / "gym-near"
gfar.mkdir()
gnear.mkdir()
far = gyms.run(tmp / "coarse", gfar, a["id"], "coarse", "pc", kf, front(fine), now=50.0, prior=lend, looked=came)
assert (tmp / "coarse" / gyms.WALL_GLB).is_file(), "the wall without its holds, from a machine's look too"
assert far["looked"] == {"far": True, "code": None} and "looked" not in gyms.run(tmp / "coarse", tmp / "gym-near0", a["id"], "coarse", "pc", kf, front(fine), now=50.0, looked=here)
near = gyms.run(tmp / "coarse", gnear, a["id"], "coarse", "pc", kf, front(fine), now=50.0, prior=lend, details=details)


def strip(r: dict) -> str:
    """A record without its time taken, its panels' and library entries' ids (each look's and library's own) by their order."""
    text = json.dumps({k: v for k, v in r.items() if k not in ("seconds", "looked")})
    for i, x in enumerate([pan["id"] for pan in r["panels"] + r["lent"]] + [h["lib"] for h in r["holds"] if h.get("lib")]):
        text = text.replace(f'"{x}"', f'"id{i}"')
    return text


if strip(far) != strip(near):
    import difflib
    print("\n".join(difflib.unified_diff(strip(near).split(", "), strip(far).split(", "), lineterm="", n=1)))
    raise AssertionError("the same look-over, from what came back")
(job / "out" / gyms.LOOK_NPZ).write_bytes(b"not an npz")
try:
    gyms.load_look(job / "out", key_)
    raise AssertionError("took a look that isn't whole")
except ValueError:
    pass
print("looked over on a machine OK")

# ---- a board on a grid (the TB1): only a hold at one of its sites may be new to its library, and a site's entry is tried
# first; its sites between the grid's (the middle of each four) are sites too, and a bump half way along a row is at none
pitch = 0.2032
on_grid = [{"seed": 40 + (c + r) % 4, "at": (0.18 + c * pitch, 0.25 + r * pitch), "turn_deg": 0.0, "r": 0.045, "h": 0.03}
           for c in range(11) for r in range(6)]
between = [{"seed": 60, "at": (0.18 + (c + 0.5) * pitch, 0.25 + 2.5 * pitch), "turn_deg": 0.0, "r": 0.02, "h": 0.03} for c in (2, 5, 8)]
stray = [{"seed": 61, "at": (0.18 + (c + 0.5) * pitch, 0.25 + pitch), "turn_deg": 0.0, "r": 0.02, "h": 0.03} for c in (1, 7)]
between = between + stray
tb = wall(on_grid + between, size=(2.4, 1.6), seed=41, noise_m=0.0005, overhang_deg=40.0)
ktb, ctb = tb["metres_per_unit"], front(tb)
tb1 = {"id": "tb1", "name": "Tension Board 1", "variant": "tb1-no-kickboard"}
blibs = tmp / "board-libs"
gtb = tmp / "gym-tb"
gtb.mkdir()
write_mesh(tmp / "tb-a", tb)
said = []
ra = gyms.run(tmp / "tb-a", gtb, "gtb", "tb-a", "pa", ktb, ctb, board=tb1, boards_dir=blibs, log=said.append, now=60.0)
assert any("at sites of its grid" in x for x in said), said
on = [r for r in ra["holds"] if r.get("board")]
sited = [r for r in on if r["board"].get("site")]
assert len(sited) == 69 and len({r["board"]["site"] for r in sited}) == 69, (len(on), len(sited))
half = sorted(r["board"]["site"] for r in sited if "." in r["board"]["site"])
assert half == ["C.5 15.5", "F.5 15.5", "I.5 15.5"] and all(r["board"].get("lib") for r in sited), half     # its top row seen is the 18th
off = [r for r in on if not r["board"].get("site")]
assert len(off) == 2 and not any(r["board"].get("new") for r in off), [(r["r_m"], r["board"]) for r in off]
blib = holdlib.Library(gyms.board_dir(blibs, "tb1"))
assert all(i.get("site") for e in blib.holds for i in e["instances"]), "nothing at no site is an entry"
# the same board captured again: every hold at a site its entry, none new
write_mesh(tmp / "tb-b", tb)
rb = gyms.run(tmp / "tb-b", gtb, "gtb", "tb-b", "pb", ktb, ctb, board=tb1, boards_dir=blibs, now=61.0)
lib_at = {r["board"]["site"]: r["board"]["lib"] for r in sited}
again = [r for r in rb["holds"] if (r.get("board") or {}).get("site")]
assert len(again) == 69 and not any(r["board"]["new"] for r in again) and all(lib_at[r["board"]["site"]] == r["board"]["lib"] for r in again)
assert len(holdlib.Library(gyms.board_dir(blibs, "tb1")).holds) == len(blib.holds)
# a hold at a site that fits its entry there badly is still that entry's, a loose sighting kept out of its model
n_entries = len(blib.holds)
odd = [dict(x, seed=77, r=0.06, h=0.045) if k == 30 else x for k, x in enumerate(on_grid)]
write_mesh(tmp / "tb-c", wall(odd + between, size=(2.4, 1.6), seed=41, noise_m=0.0005, overhang_deg=40.0))
rc = gyms.run(tmp / "tb-c", gtb, "gtb", "tb-c", "pc", ktb, ctb, board=tb1, boards_dir=blibs, now=62.0)
blib = holdlib.Library(gyms.board_dir(blibs, "tb1"))
assert len(blib.holds) == n_entries and not any(r["board"]["new"] for r in rc["holds"] if r.get("board")), len(blib.holds)
loose = [(e, i) for e in blib.holds for i in e["instances"] if i.get("loose")]
assert len(loose) == 1 and loose[0][0]["id"] == lib_at[loose[0][1]["site"]], loose
assert not any(i is loose[0][1] for i, _ in blib._use(loose[0][0]))
# two of its holds joined by a bridge of mesh (a coarse mesh's, between holds no photo saw between), and one joined to a
# hold between sites: each bump is parted at the grid's places, a hold a part, where cut alone they're one bump each
bridges = [{"seed": 0, "at": (0.18 + 3.5 * pitch, 0.25 + 4 * pitch), "flat": (0.06, 0.02)},
           {"seed": 0, "at": (0.18 + 2.25 * pitch, 0.25 + 2.25 * pitch), "flat": (0.05, 0.02)}]
tbd = wall(on_grid + between + bridges, size=(2.4, 1.6), seed=41, noise_m=0.0005, overhang_deg=40.0)
Vd = tbd["V"] * tbd["metres_per_unit"]
pd_, od_ = gymwall.panels(Vd, tbd["F"])
alone = holdlib.once(holdlib.cut(Vd, tbd["F"], pd_, od_)[0], pd_)
assert len(alone) == 69 and sum(h.r_m > 0.068 for h in alone) == 2, (len(alone), sorted(round(h.r_m, 3) for h in alone)[-4:])
write_mesh(tmp / "tb-d", tbd)
(tmp / "gym-tbd").mkdir()
said_d = []
rd = gyms.run(tmp / "tb-d", tmp / "gym-tbd", "gtbd", "tb-d", "pd", tbd["metres_per_unit"], front(tbd), board=tb1, boards_dir=tmp / "board-libs-d",
              log=said_d.append, now=63.0)
assert any("2 bump(s) parted into 4" in x for x in said_d), said_d
on_d = [r for r in rd["holds"] if r.get("board")]
sited_d = [r for r in on_d if r["board"].get("site")]
assert len(on_d) == 71 and len(sited_d) == 69 and len({r["board"]["site"] for r in sited_d}) == 69, (len(on_d), len(sited_d))
assert max(r["r_m"] for r in on_d) < 0.085, sorted(r["r_m"] for r in on_d)[-4:]        # the bridge is one hold's part: it's cut off both

# ---- each bump once: a hold cut from a panel lying over another, parallel, is the hold cut from that one (holdlib.once())
front_p = gymwall.Panel(wallp.o + 0.02 * wallp.n, wallp.n, wallp.mask, wallp.u0, wallp.v0, wallp.area, u=wallp.u, v=wallp.v)
two = [wallp, front_p]
h0 = next(h for h in holds if h.panel == pans.index(wallp))
import copy  # noqa: E402
again = copy.copy(h0)
again.panel, again.h_m, again.p = 1, h0.h_m - 0.02, h0.p + 0.02 * wallp.n
h0c = copy.copy(h0)
h0c.panel = 0
other = copy.copy(h0c)
other.p = h0c.p + 0.3 * wallp.u
kept = holdlib.once([again, h0c, other], two)
assert len(kept) == 2 and again not in kept and h0c in kept and other in kept, [k.panel for k in kept]
rec = {"metres_per_unit": 1.0, "panels": [{"id": "a", "n": wallp.n.tolist()}, {"id": "b", "n": wallp.n.tolist()}],
       "holds": [{"panel": "a", "p": h0c.p.tolist(), "r_m": h0c.r_m}, {"panel": "b", "p": again.p.tolist(), "r_m": again.r_m},
                 {"panel": "a", "p": other.p.tolist(), "r_m": other.r_m}]}
assert holdlib.doubles(rec) == 1

# ---- how far a hold stands out isn't its one highest spot: a stray spike of the mesh's doesn't make it taller, or match looser
spiked = holds[0].H.copy()
ci_, cj_ = np.unravel_index(int(np.argmax(spiked)), spiked.shape)
spiked[ci_, cj_] += 0.08
assert abs(holdlib.height(spiked) - holds[0].h_m) < 0.002 and holdlib.height(spiked) < float(spiked.max()) - 0.07, (holdlib.height(spiked), holds[0].h_m)
assert all(0.9 * float(h.H.max()) < h.h_m <= float(h.H.max()) for h in holds), [(round(h.h_m, 4), round(float(h.H.max()), 4)) for h in holds]
same_p, spike_p = (holdlib.align((holds[0].H, holds[0].M), (x, holds[0].M), None, (holds[0].rough, holds[0].rough)) for x in (holds[0].H, spiked))
assert abs(spike_p["score"] - same_p["score"]) < 0.1, (same_p["score"], spike_p["score"])

# ---- bumps that aren't holds: slivers of something else, swells of the wall itself, what lies on a floor unmarked --------------
assert not any(h.flat for h in holds) and min(h.steep for h in holds) > 2 * holdlib.FLAT_SHARE, sorted(round(h.steep, 2) for h in holds)[:3]
junk = wall([{"seed": 3, "at": (0.4, 0.5), "turn_deg": 0.0}, {"seed": 4, "at": (1.1, 0.5), "turn_deg": 0.0, "r": 0.02, "h": 0.2}], size=(1.8, 1.0),
            noise_m=0.0005, seed=9, floor=False)
kj, fj = junk["metres_per_unit"], junk["frame"]
Vj = junk["V"] * kj
xj, yj = (Vj - fj["o"]) @ fj["u"], (Vj - fj["o"]) @ fj["v"]
# a swell of the wall, 1.5 cm out over 16 cm (a seam where two sheets meet, a fold in a mat): nowhere steeper than 17 degrees
Vj = Vj + np.multiply.outer(0.015 * np.cos(np.clip(np.hypot(xj - 1.5, yj - 0.5) / 0.08, 0, 1) * math.pi / 2) ** 2, fj["n"])
junk["V"] = Vj / kj
cj = front({**junk, "placed": junk["placed"] + [{"at": (1.5, 0.5)}]})
csj = holdlib.cameras(cj, kj)
pj, oj = gymwall.panels(Vj, junk["F"], eyes=np.array([c["c"] for c in csj]))
hj, nj = holdlib.cut(Vj, junk["F"], pj, oj, csj)
where = lambda h: (float((h.p - fj["o"]) @ fj["u"]), float((h.p - fj["o"]) @ fj["v"]))  # noqa: E731
assert len(hj) == 2 and all(math.hypot(where(h)[0] - 1.1, where(h)[1] - 0.5) > 0.2 for h in hj), "the spike, 20 cm out of a 2 cm footprint, is no hold"
assert len(nj) == 1 and "1 bump(s) left out" in nj[0] and "seen edge on" in nj[0], nj
real, swell = sorted(hj, key=lambda h: where(h)[0])
assert not real.flat and swell.flat and swell.steep < 0.5 * holdlib.FLAT_SHARE and abs(swell.h_m - 0.015) < 0.004, (real.steep, swell.steep, swell.h_m)
write_mesh(tmp / "junk", junk)
mark = lambda name, x, y: {"id": name, "p": list((fj["o"] + x * fj["u"] + y * fj["v"] + 0.01 * fj["n"]) / kj)}  # noqa: E731
rj = gyms.run(tmp / "junk", tmp / "junkgym", "g", "junk", "pj", kj, cj, now=1.0)
assert len(rj["holds"]) == 1 and rj["holds"][0]["new"] and any("1 with no sides" in n for n in rj["notes"]), (rj["holds"], rj["notes"])
rj = gyms.run(tmp / "junk", tmp / "junkgym", "g", "junk", "pj", kj, cj, marked=[mark("g1", 1.5, 0.5)], now=2.0)
assert sorted(h["marked"] or "" for h in rj["holds"]) == ["", "g1"] and not any("no sides" in n for n in rj["notes"]), "the phone marked it: a hold, however low"

# on a floor, only what the phone marked is a hold
write_mesh(tmp / "floor", flat)
kf, ff = flat["metres_per_unit"], flat["frame"]
rf = gyms.run(tmp / "floor", tmp / "floorgym", "g", "floor", "pf", kf, front(flat), floors=True, now=1.0)
assert rf["holds"] == [] and any("1 on a floor that its phone didn't mark" in n for n in rf["notes"]) and holdlib.Library(tmp / "floorgym").holds == [], rf["notes"]
rf = gyms.run(tmp / "floor", tmp / "floorgym", "g", "floor", "pf", kf, front(flat), floors=True, now=2.0,
              marked=[{"id": "g1", "p": list((ff["o"] + 0.5 * ff["u"] + 0.5 * ff["v"] + 0.01 * ff["n"]) / kf)}])
assert len(rf["holds"]) == 1 and rf["holds"][0]["marked"] == "g1" and rf["holds"][0]["new"], rf["holds"]

# a capture taken to add holds: a bump its phone didn't mark is an entry of its own only if it's known all round
write_mesh(tmp / "m2h", w2)
part = sorted((h for h in holds2 if gyms.SEEN_LEAST < h.seen < holdlib.FULL), key=lambda h: h.id)
assert len(part) >= 2, [round(h.seen, 2) for h in holds2]
rh = gyms.run(tmp / "m2h", tmp / "addgym", "g", "m2h", "ph", w2["metres_per_unit"], c2, floors=True, now=1.0,
              marked=[{"id": "g1", "p": list((part[0].p + 0.01 * pans2[part[0].panel].n) / w2["metres_per_unit"])}])
by = {h["id"]: h for h in rh["holds"]}
assert by[part[0].id]["new"] and by[part[0].id]["marked"] == "g1", by[part[0].id]
assert all(not by[h.id]["lib"] for h in part[1:]) and all(by[h.id]["new"] for h in holds2 if h.seen >= holdlib.FULL), [(h["id"], h["seen"], h["lib"]) for h in rh["holds"]]
assert len(holdlib.Library(tmp / "addgym").holds) == 1 + sum(h.seen >= holdlib.FULL for h in holds2)
# ---- flat tops aren't wall: a board's wooden holds are all as thick, and their tops together are a plane of their own ----------
blocks = [{"seed": 0, "at": (0.15 + 0.16 * c, 0.15 + 0.16 * r), "flat": (0.05, 0.021)} for c in range(14) for r in range(9)]
wood = wall(blocks, size=(2.4, 1.6), noise_m=0.0005, seed=21, floor=False, overhang_deg=40.0)
Vw, fw = wood["V"] * wood["metres_per_unit"], wood["frame"]
pw, ow = gymwall.panels(Vw, wood["F"])
assert len(pw) == 1 and 2.3 < pw[0].area < 2.9, ([round(p.area, 2) for p in pw], "the tops, 0.8 square metres 21 mm out, are no panel")
hw, _ = holdlib.cut(Vw, wood["F"], pw, ow)
assert len(hw) == len(blocks) and all(0.05 < h.r_m < 0.065 and abs(h.h_m - 0.021) < 0.003 for h in hw), (len(hw), sorted(round(h.r_m, 3) for h in hw)[::20])
# and on a wall that bows 2 cm either way, found as planes a centimetre or two apart, the tops on one lie in the next one's
# plane: each block is still cut whole, as far out as it is, and those where two of the planes meet aren't joined by the wall there
Vw2 = Vw + np.multiply.outer(0.02 * np.cos(2 * math.pi * ((Vw - fw["o"]) @ fw["u"]) / 2.4), fw["n"])
pw2, ow2 = gymwall.panels(Vw2, wood["F"])
assert len(pw2) >= 2, [round(p.area, 2) for p in pw2]
hw2 = holdlib.once(holdlib.cut(Vw2, wood["F"], pw2, ow2)[0], pw2)
assert len(hw2) == len(blocks) and all(0.05 < h.r_m < 0.065 and abs(h.h_m - 0.021) < 0.004 for h in hw2), \
    (len(hw2), [round(p.area, 2) for p in pw2], sorted(round(h.r_m, 3) for h in hw2)[::20], sorted(round(h.h_m, 3) for h in hw2)[::20])

# ---- an entry an editor deleted stays what was deleted: the hold cut later where it was set isn't it, the same bump again is --------
with tempfile.TemporaryDirectory() as td:
    gd = pathlib.Path(td)
    by_size = sorted(holds, key=lambda h: h.r_m)
    small, big = by_size[0], by_size[-1]
    lib_ = holdlib.Library(gd)
    t1 = lib_.take(small, "ma", "pa", 1.0, site="D4")
    lib_.save()
    kept_model = (gd / "holds" / f"{t1['lib']}.npz").read_bytes()
    loose_ = holdlib.Library(gd).find(big, site="D4")
    assert loose_ and loose_[0]["id"] == t1["lib"] and loose_[1].get("loose"), "at its site, a hold is the entry seen there"
    (gd / "marks.json").write_text(json.dumps({t1["lib"]: {"state": "deleted"}}))
    lib_ = holdlib.Library(gd)
    assert lib_.gone == {t1["lib"]}
    t2 = lib_.take(big, "mb", "pb", 2.0, site="D4")
    assert t2["new"] and t2["lib"] != t1["lib"], t2
    t3 = lib_.take(small, "mb", "pb", 2.0, site="D4")
    assert not t3["new"] and t3["lib"] == t1["lib"] and (gd / "holds" / f"{t1['lib']}.npz").read_bytes() == kept_model, t3
    lib_.forget("ma")
    assert lib_.settle() == 0 and (gd / "holds" / f"{t1['lib']}.npz").read_bytes() == kept_model
    # a board has a hold of its own at each site: one at another isn't an entry seen set at D4, however alike
    assert holdlib.Library(gd).find(small, site="E9") is None or holdlib.Library(gd).find(small, site="E9")[0]["id"] not in (t1["lib"], t2["lib"])
    assert holdlib.Library(gd).find(small)[0]["id"] == t1["lib"], "and off a grid, it's the shape it is"

# ---- a mirrored board (the TB1): the hold across its middle is the same entry, seen mirrored; one in the middle is seen both ways ----
assert boards.mirror_site("tb1-full", "B3") == "J3" and boards.mirror_site("tb1-full", "F.5 7.5") == "E.5 7.5" and boards.mirror_site("tb1-full", "F7") == "F7"
assert boards.mirror_site("moon-2016", "B3") is None
with tempfile.TemporaryDirectory() as td:
    gd = pathlib.Path(td)
    lop = max(holds, key=lambda h: float(np.abs(h.H - h.H[:, ::-1]).sum()))      # the least symmetric
    lib_ = holdlib.Library(gd)
    left = lib_.take(lop, "mm", "pm", 1.0, site="B3", mirror="J3")
    right = lib_.take(holdlib.mirrored(lop), "mm", "pm", 1.0, site="J3", mirror="B3")
    assert left["new"] and not right["new"] and right["lib"] == left["lib"] and right["pose"].get("mirrored"), right
    e = lib_.holds[0]
    assert [bool(i.get("mirrored")) for i in e["instances"]] == [False, True] and e["count"] == 2
    assert lib_.take(lop, "mm", "pm", 1.0, site="C3", mirror="I3")["lib"] != left["lib"], "unmirrored, across the middle it's another hold"
    pan_ = pans[lop.panel]
    M_ = np.array(holdlib.matrix(pan_, lop.at, right["pose"], 1.0)).reshape(4, 4).T
    assert np.linalg.det(M_[:3, :3]) < 0, "drawn mirrored"
    even = holdlib.Hold("hs", lop.panel, lop.at, lop.p, (lop.H + lop.H[:, ::-1]) / 2, lop.M & lop.M[:, ::-1], lop.V, lop.F, lop.seen)
    mid = lib_.take(even, "mm", "pm", 1.0, site="F7", mirror="F7")
    e = next(x for x in lib_.holds if x["id"] == mid["lib"])
    assert [i.get("copy", False) for i in e["instances"]] == [False, True] and e["count"] == 1, e["instances"]
    lib_.leave(mid["lib"], "mm", "hs")
    assert not e["instances"], "its mirrored copy goes with it"
    # off a grid (the TB2's mirror layout), a hold's mirror image is its entry, mirrored, only where that's asked
    lib2 = holdlib.Library(gd / "tb2")
    first = lib2.take(lop, "mn", "pn", 1.0)
    assert lib2.find(holdlib.mirrored(lop)) is None or lib2.find(holdlib.mirrored(lop))[0]["id"] != first["lib"]
    other = lib2.take(holdlib.mirrored(lop), "mn", "pn", 1.0, mirrors=True)
    assert other["lib"] == first["lib"] and other["pose"].get("mirrored"), other
assert boards.mirrored_board("tb2-mirror-12x12") and not boards.mirrored_board("tb2-spray-12x12") and not boards.mirrored_board("kilter-homewall-7x10-full-ride")

# ---- a kickboard under a board: its wall isn't one plane, a hold by the fold is one hold, and what goes on beyond is none ------
# a wall that bows 9 mm either way along its length (more than H_MIN): each of its low feet is found, as far out as it is
feet = [{"seed": 3, "at": (0.2 + 0.2 * i, 0.2), "turn_deg": 0.0, "r": 0.025, "h": 0.012} for i in range(11)]
bow = wall(feet, size=(2.4, 0.4), noise_m=0.0005, seed=11, floor=False, overhang_deg=0.0)
kb, fb = bow["metres_per_unit"], bow["frame"]
flat_h = sorted(round(h.h_m, 4) for h in holdlib.cut(bow["V"] * kb, bow["F"], *gymwall.panels(bow["V"] * kb, bow["F"]))[0])
Vb = bow["V"] * kb
Vb = Vb + np.multiply.outer(0.009 * np.cos(2 * math.pi * ((Vb - fb["o"]) @ fb["u"]) / 2.4), fb["n"])
pb, ob = gymwall.panels(Vb, bow["F"])
assert len(pb) == 1, [p.kind for p in pb]
hb, _ = holdlib.cut(Vb, bow["F"], pb, ob)
assert len(flat_h) == 11 and len(hb) == 11, (len(flat_h), len(hb), "each foot, on the bowed wall as on the flat one")
assert max(abs(a - b) for a, b in zip(sorted(h.h_m for h in hb), flat_h)) < 0.003, (sorted(round(h.h_m, 4) for h in hb), flat_h)
level = holdlib.Level(*pb[0].coords(Vb[bow["F"]].mean(axis=1)), np.ones(len(bow["F"])))
assert float(level.grid.max() - level.grid.min()) > 0.012, ("the wall is 18 mm further out at its ends than at its middle", level.grid.min(), level.grid.max())

# a kickboard with a board leaning out over it: a hold of each by the fold stands out from both, and is the hold of its own
kick = wall([{"seed": 3, "at": (0.4, 0.34), "turn_deg": 0.0, "r": 0.03, "h": 0.012}, {"seed": 5, "at": (1.0, 0.15), "turn_deg": 0.0, "r": 0.03, "h": 0.012},
             {"seed": 6, "at": (1.65, 0.2), "turn_deg": 0.0, "r": 0.16, "h": 0.5}],
            size=(2.0, 0.4), noise_m=0.0005, seed=12, floor=False, overhang_deg=0.0, yaw_deg=0.0, metres_per_unit=1.0)
over = wall([{"seed": 7, "at": (0.9, 0.08), "turn_deg": 0.0, "r": 0.045, "h": 0.018}, {"seed": 8, "at": (0.5, 0.6), "turn_deg": 0.0, "r": 0.05, "h": 0.03}],
            size=(2.0, 1.0), noise_m=0.0005, seed=13, floor=False, overhang_deg=40.0, yaw_deg=0.0, metres_per_unit=1.0, shift=(3.0, 0.4, -2.0))
Vk, Fk = np.vstack([kick["V"], over["V"]]), np.vstack([kick["F"], over["F"] + len(kick["V"])])
pk, ok_ = gymwall.panels(Vk, Fk)
assert sorted(round(p.overhang_deg / 10) for p in pk) == [0, 4], [p.overhang_deg for p in pk]
hk, nk = holdlib.cut(Vk, Fk, pk, ok_)
assert any("goes on beyond" in n for n in nk), ("what stands out as far as is looked (a mat, the next wall) is left out", nk)
on_kick = lambda h: abs(pk[h.panel].overhang_deg) < 5  # noqa: E731
spot = lambda h: h.p + pk[h.panel].n * h.h_m / 2  # noqa: E731
once = holdlib.once(list(hk), pk)
assert len(hk) > 4 and len(once) == 4, (len(hk), len(once), "the two by the fold were cut from both panels")
assert sorted(on_kick(h) for h in once) == [False, False, True, True] and max(h.h_m for h in once) < 0.06, [(on_kick(h), round(h.h_m, 3)) for h in once]
for fr, at, kicks in ((kick["frame"], (0.4, 0.34), True), (over["frame"], (0.9, 0.08), False)):
    mine = [h for h in once if np.linalg.norm(spot(h) - (fr["o"] + at[0] * fr["u"] + at[1] * fr["v"])) < 0.06]
    assert len(mine) == 1 and on_kick(mine[0]) == kicks, (at, [(on_kick(h), round(h.h_m, 3)) for h in mine])
# and cut from the wrong panel alone (its own panel's cut of it missed, or in pieces), it's told by where it is and goes
for fr, at in ((kick["frame"], (0.4, 0.34)), (over["frame"], (0.9, 0.08))):
    twice = [h for h in hk if np.linalg.norm(spot(h) - (fr["o"] + at[0] * fr["u"] + at[1] * fr["v"])) < 0.08]
    wrong = [h for h in twice if not any(h is k for k in once)]
    far = next(h for h in once if not any(h is t for t in twice) and h.h_m < 0.06)
    assert len(twice) == 2 and len(wrong) == 1 and holdlib.once([wrong[0], far], pk) == [far], (at, len(twice), len(wrong))
# the kickboard is the board's where its top is by the board's bottom there, whatever lies lower in the board's plane elsewhere
boardp = next(p for p in pk if p.overhang_deg > 30)
bi, bj = np.nonzero(boardp.mask)
low = gymwall.Panel(boardp.o, boardp.n, np.ones((4, 4), bool), boardp.u0 + (bj.max() + 1) * gymwall.CELL + 1.0, boardp.v0 + bi.min() * gymwall.CELL - 0.9, 0.04,
                    u=boardp.u, v=boardp.v)       # in the board's plane, a metre beside it and 0.9 m further down it
assert gyms.board_panels(pk + [low], once) == {0, 1, 2}, gyms.board_panels(pk + [low], once)
assert gyms.board_panels(pk, once) == {0, 1}

# a kicker that runs on under the walls beside a board is still its kickboard; a hold on it under the board's columns may be
# new to the board's library, and one beyond them not (board_sites())
kfeet = [{"seed": 3, "at": (x, 0.2), "turn_deg": 0.0, "r": 0.025, "h": 0.012} for x in (0.4, 2.0, 3.2, 4.6)]       # the board is over 1.3 to 3.7
kw = wall(kfeet, size=(5.0, 0.4), noise_m=0.0005, seed=14, floor=False, overhang_deg=0.0, yaw_deg=0.0, metres_per_unit=1.0, shift=(1.7, 0.0, -2.0))
tbk = wall(on_grid, size=(2.4, 1.6), seed=41, noise_m=0.0005, overhang_deg=40.0, yaw_deg=0.0, metres_per_unit=1.0, shift=(3.0, 0.4, -2.0), floor=False)
Vw, Fw = np.vstack([kw["V"], tbk["V"]]), np.vstack([kw["F"], tbk["F"] + len(kw["V"])])
pw, ow = gymwall.panels(Vw, Fw)
hw = holdlib.once(holdlib.cut(Vw, Fw, pw, ow)[0], pw)
onb = gyms.board_panels(pw, hw)
assert len(pw) == 2 and onb == {0, 1}, (len(pw), onb)
sw = gyms.board_sites({"id": "tb1", "variant": "tb1-full"}, pw, [h for h in hw if h.panel in onb], 1.0)
feet_w = sorted((h for h in hw if abs(pw[h.panel].overhang_deg) < 5), key=lambda h: float(h.p[0]))
assert len(feet_w) == 4 and [h.id in sw for h in feet_w] == [True, False, False, True] and sw[feet_w[0].id] is None and sw[feet_w[3].id] is None, \
    [(round(float(h.p[0]), 2), sw.get(h.id, "unsaid")) for h in feet_w]
rows_w = {x[1:] for x in sw.values() if x}
assert sum(1 for h in hw if sw.get(h.id)) == 66 and rows_w == {str(r) for r in range(2, 8)}, (rows_w, "its six rows are counted from the kickboard, 25 cm under the lowest")

# on a kickboard, with no grid, a shape seen once is no entry of the board's library: the four feet alike are one, the odd
# one out isn't kept, unless its phone marked it
odd = {"seed": 9, "at": (2.6, 0.2), "turn_deg": 0.0, "r": 0.04, "h": 0.025}
kw2 = wall(kfeet + [odd], size=(5.0, 0.4), noise_m=0.0005, seed=14, floor=False, overhang_deg=0.0, yaw_deg=0.0, metres_per_unit=1.0, shift=(1.7, 0.0, -2.0))
kick_w = {**tbk, "V": np.vstack([kw2["V"], tbk["V"]]), "F": np.vstack([kw2["F"], tbk["F"] + len(kw2["V"])])}
cams_k = front(tbk) + [{**c, "name": "kick_" + c["name"]} for c in front(kw2)]
odd_p = kw2["frame"]["o"] + odd["at"][0] * kw2["frame"]["u"] + odd["at"][1] * kw2["frame"]["v"]
for tapped in (False, True):
    name = "kick-" + ("tapped" if tapped else "plain")
    write_mesh(tmp / name, kick_w)
    notes_k = []
    rk = gyms.run(tmp / name, tmp / (name + "-gym"), "gk", name, "pk", 1.0, cams_k, board={"id": "tb1", "name": "Tension Board 1", "variant": "tb1-full"},
                  boards_dir=tmp / (name + "-boards"), log=notes_k.append, now=80.0,
                  marked=[{"id": "g1", "p": list(odd_p + 0.01 * kw2["frame"]["n"])}] if tapped else None)
    on_k = [r for r in rk["holds"] if r.get("board") and abs(next(p for p in rk["panels"] if p["id"] == r["panel"])["overhang_deg"]) < 10]
    is_odd = lambda r: np.linalg.norm(np.array(r["p"]) - odd_p) < 0.05  # noqa: E731
    feet_k, odd_k = [r for r in on_k if not is_odd(r)], [r for r in on_k if is_odd(r)]
    foot_libs = [r["board"]["lib"] for r in feet_k if r["board"]["lib"]]      # one beyond the board's columns, taken before the entry was, is no sighting
    assert len(feet_k) == 4 and len(odd_k) == 1 and len(foot_libs) >= 2 and len(set(foot_libs)) == 1, [r["board"] for r in on_k]
    assert not any(r["board"].get("once") for r in feet_k)
    klib = holdlib.Library(gyms.board_dir(tmp / (name + "-boards"), "tb1"))
    assert len(next(e for e in klib.holds if e["id"] == foot_libs[0])["instances"]) == len(foot_libs)
    assert bool(odd_k[0]["board"]["lib"]) == tapped and bool(odd_k[0]["board"].get("once")) == (not tapped), odd_k[0]["board"]
    assert any("seen only once" in x for x in notes_k) == (not tapped), notes_k
    assert all(e["instances"] for e in klib.holds) and sum(1 for e in klib.holds if any(i["hold"] == odd_k[0]["id"] for i in e["instances"])) == int(tapped)

# a capture of a board is for its board: holds on a wall beside it aren't new to the gym's library, as they are when it's
# not said to be a board's
side = wall([{"seed": 3, "at": (0.5, 0.6), "turn_deg": 0.0}, {"seed": 4, "at": (0.5, 1.1), "turn_deg": 0.0}], size=(1.0, 1.6), noise_m=0.0005, seed=15,
            floor=False, overhang_deg=0.0, yaw_deg=-55.0, metres_per_unit=1.0, shift=(5.45, 0.4, -2.0))
tbs = wall(on_grid, size=(2.4, 1.6), seed=41, noise_m=0.0005, overhang_deg=40.0, yaw_deg=0.0, metres_per_unit=1.0, shift=(3.0, 0.4, -2.0), floor=False)
both_w = {**tbs, "V": np.vstack([tbs["V"], side["V"]]), "F": np.vstack([tbs["F"], side["F"] + len(tbs["V"])])}
cams_w = front(tbs) + [{**c, "name": "side_" + c["name"]} for c in front(side)]
for said, n_new in ((None, 2), ({"id": "tb1", "name": "Tension Board 1", "variant": "tb1-no-kickboard"}, 0)):
    name = "beside-" + ("board" if said else "wall")
    write_mesh(tmp / name, both_w)
    notes_w = []
    rw = gyms.run(tmp / name, tmp / (name + "-gym"), "gw", name, "pw", 1.0, cams_w, board=said, boards_dir=tmp / (name + "-boards"), log=notes_w.append, now=70.0)
    off = [r for r in rw["holds"] if not r.get("board") and abs(next(p for p in rw["panels"] if p["id"] == r["panel"])["overhang_deg"]) < 10]
    assert len(off) == 2 and sum(r["new"] for r in off) == n_new, (name, [(r["seen"], r["new"], r["lib"]) for r in off])
    assert bool(said) == any("beside the board aren't new" in x for x in notes_w), notes_w
    if said:
        assert holdlib.Library(tmp / (name + "-gym")).holds == [] and sum(1 for r in rw["holds"] if r.get("board")) >= 66

# a panel another capture lends that lies a few centimetres behind one of the capture's own is that one, seen through their tie
for back, lent_n in ((0.04, 0), (0.12, 1)):
    theirs = gymwall.moved(wallp, gymwall.similarity(shift=-back * wallp.n))
    both, lent = gymwall.with_prior([wallp], [theirs])
    assert len(lent) == lent_n and len(both) == 1 + lent_n, (back, len(lent))
print("ok")
