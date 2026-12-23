#!/usr/bin/env python3
"""A walk's frames placed by their own features (backend/walksfm.py): which frames are matched, matched features joined
into tracks, a track's point from the frames' places, a frame found again from the points, and frames the tracking had
somewhere else altogether put back (recheck()). Offline, on a made-up room: its points and cameras are made here, so no
COLMAP is run (the features, the matching and the adjustment are its own, and tried on a real walk)."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import numpy as np  # noqa: E402

import walksfm  # noqa: E402

rng = np.random.default_rng(3)
K = [[900.0, 0, 540.0], [0, 900.0, 960.0], [0, 0, 1]]
DIST = [0.07, -0.07, 0.001, 0.0005]
W, H = 1080, 1920
N = 48


def look(eye, at):
    """World to camera (x right, y down, z ahead) of a camera at eye looking at `at`, the world's +Y up."""
    z = np.asarray(at, float) - eye
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 1.0, 0])
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(z, x), z])


# a room's worth of points, and a walk twice round its middle looking in: each point is seen from all over
X = rng.uniform([-2, 0, -2], [2, 2.5, 2], (600, 3))
C = np.array([[3.5 * np.cos(a), 1.4 + 0.2 * np.sin(3 * a), 3.5 * np.sin(a)] for a in np.linspace(0, 4 * np.pi, N, endpoint=False)])
R = np.array([look(c, [0, 1.2, 0]) for c in C])
px, depth = walksfm._project(np.repeat(X[None], N, 0).reshape(-1, 3), np.repeat(R, len(X), 0), np.repeat(C, len(X), 0), K, DIST)
px, depth = px.reshape(N, len(X), 2), depth.reshape(N, len(X))
sees = (depth > 0.5) & (px[..., 0] > 0) & (px[..., 0] < W) & (px[..., 1] > 0) & (px[..., 1] < H) & (rng.random((N, len(X))) < 0.7)
kps, where = [], []
for i in range(N):
    ids = np.flatnonzero(sees[i])
    kps.append(px[i, ids].astype(np.float32))
    where.append({int(p): k for k, p in enumerate(ids)})

# ---- which frames are matched: each with those near it and looking its way, and those next in time
pairs = walksfm.near_pairs(C, R[:, 2, :])
assert all(a < b for a, b in pairs) and len(set(pairs)) == len(pairs)
assert all((i, i + k) in pairs for i in range(N - walksfm.NEXT) for k in range(1, walksfm.NEXT + 1)), "those next in time"
assert (0, N // 2) in pairs, "the second time round: the same place, a lap later"
far = [(a, b) for a, b in pairs if b - a > walksfm.NEXT and (np.linalg.norm(C[a] - C[b]) > walksfm.NEAR_M
                                                               or np.degrees(np.arccos(np.clip(R[a, 2] @ R[b, 2], -1, 1))) > walksfm.NEAR_DEG)]
assert not far, far[:5]
assert walksfm.near_pairs(C[:1], R[:1, 2, :]) == []
print("pairs OK")

# ---- matched features joined into tracks: a point seen by MIN_TRACK frames or more, by none twice
matched = []
for a, b in pairs:
    both = sorted(set(where[a]) & set(where[b]))
    if both:
        matched.append((a, b, np.array([[where[a][p], where[b][p]] for p in both])))
obs = walksfm.tracks(kps, matched)
assert obs["n"] > 400 and len(obs["track"]) == len(obs["frame"]) == len(obs["xy"])
assert (np.bincount(obs["track"]) >= walksfm.MIN_TRACK).all()
assert len(np.unique(obs["track"] * N + obs["frame"])) == len(obs["track"]), "a track with a frame twice"
# every sighting of a track is of one point
point_at = {(i, tuple(np.round(xy, 2))): p for i in range(N) for p, xy in zip(np.flatnonzero(sees[i]), px[i, sees[i]].astype(np.float32).astype(float))}
of = [point_at[(int(f), tuple(np.round(xy, 2)))] for f, xy in zip(obs["frame"], obs["xy"])]
assert all(len({of[k] for k in np.flatnonzero(obs["track"] == t)}) == 1 for t in range(0, obs["n"], 25))
# a wrong match joins two points' tracks through one frame: the track then has frames twice, and is dropped
a, b = matched[0][0], matched[0][1]
wrong = matched + [(a, b, np.array([[matched[0][2][0, 0], matched[0][2][1, 1]]]))]
assert walksfm.tracks(kps, wrong)["n"] == obs["n"] - 2
assert walksfm.tracks(kps, [])["n"] == 0
print("tracks OK")

# ---- a track's point, from the frames' places: right where they're right, and without a sighting that's far off
truth = np.array([X[of[np.flatnonzero(obs["track"] == t)[0]]] for t in range(obs["n"])])
tri = walksfm.triangulate(obs, R, C, K, DIST, 4.0)
assert tri["ok"].mean() > 0.95 and np.abs(tri["X"][tri["ok"]] - truth[tri["ok"]]).max() < 2e-3, np.abs(tri["X"][tri["ok"]] - truth[tri["ok"]]).max()
assert tri["inlier"].sum() > 0.95 * len(obs["track"]) and np.median(tri["err"][tri["inlier"]]) < 0.2
off = {**obs, "xy": obs["xy"].copy()}
off["xy"][0] += [150.0, -80.0]
tri2 = walksfm.triangulate(off, R, C, K, DIST, 4.0)
assert not tri2["inlier"][0] and np.abs(tri2["X"][obs["track"][0]] - truth[obs["track"][0]]).max() < 2e-3
# from only some of the frames: the rest's sightings don't count
some = np.zeros(N, bool)
some[:12] = True
tri3 = walksfm.triangulate(obs, R, C, K, DIST, 4.0, some)
assert not tri3["inlier"][obs["frame"] >= 12].any() and 0 < tri3["ok"].sum() < tri["ok"].sum()
# with the places a little off, as the tracking has them: loosely, the points still come
Cn = C + rng.normal(0, 0.03, C.shape)
assert walksfm.triangulate(obs, R, Cn, K, DIST, 60.0)["ok"].mean() > 0.9 > walksfm.triangulate(obs, R, Cn, K, DIST, 0.5)["ok"].mean()
print("points OK")

# ---- a frame found again from the points it shares with the rest
got = walksfm.relocate(7, obs, tri, K, DIST)
assert got and got[2] >= walksfm.TIED and walksfm._apart(R[7], C[7], got[0], got[1]) < (0.005, 0.05), got and walksfm._apart(R[7], C[7], got[0], got[1])
few = {**tri, "ok": tri["ok"] & (np.arange(obs["n"]) < 20)}
assert walksfm.relocate(7, obs, few, K, DIST) is None
print("found again OK")

# ---- frames the tracking had somewhere else: some on their own, and all those after it blinked, as one
stretch = np.zeros(N, int)
stretch[40:] = 1
Rb, Cb = R.copy(), C.copy()
Cb[14:17] += [0.6, 0.1, -0.4]          # three frames adrift, that agree with each other
Cb[40:] += [0.3, 0.0, 0.5]             # and everything after a blink
placed = np.ones(N, bool)
said = []
moved, note = walksfm.recheck(obs, Rb, Cb, K, DIST, placed, stretch, said.append)
assert {14, 15, 16} <= moved and set(range(40, N)) <= moved and not moved & set(range(0, 10)), sorted(moved)
assert np.linalg.norm(Cb - C, axis=1).max() < 0.02, np.linalg.norm(Cb - C, axis=1).round(3)
assert list(note["stretches"]) == [1] and 0.5 < note["stretches"][1] < 0.65 and note["checked"] == N and "as one" in said[0], (note, said)
# and with all of them where they should be, none is moved
moved, note = walksfm.recheck(obs, R.copy(), C.copy(), K, DIST, placed, np.zeros(N, int), said.append)
assert not moved and note["moved"] == 0, moved
print("put back OK")

# ---- what came after a second blink shares points only with what came after the first: tied through it, once that's tied
n0 = obs["n"]
first, second = (obs["frame"] >= 24) & (obs["frame"] < 36), obs["frame"] >= 36
chain = {"track": np.concatenate([obs["track"][~second], obs["track"][first | second] + n0]), "frame": np.concatenate([obs["frame"][~second], obs["frame"][first | second]]),
         "xy": np.concatenate([obs["xy"][~second], obs["xy"][first | second]]), "n": 2 * n0}
stretch = np.repeat([0, 1, 2], [24, 12, 12])
Rb, Cb = R.copy(), C.copy()
Cb[24:36] += [0.3, 0.0, 0.5]
Cb[36:] += [-0.4, 0.1, 0.2]
placed = np.ones(N, bool)
said = []
moved, note = walksfm.recheck(chain, Rb, Cb, K, DIST, placed, stretch, said.append)
assert list(note["stretches"]) == [1, 2] and not note["untied"] and placed.all(), note
assert np.linalg.norm(Cb - C, axis=1).max() < 0.03, np.linalg.norm(Cb - C, axis=1).round(3)
assert set(range(24, N)) <= moved and not moved & set(range(0, 20)), sorted(moved)
# its frames checked against all of the others, the ones taken just before it too: with only those to go by, it's tied
few = obs["frame"] < 40
got = walksfm.crosscheck({**obs, "track": obs["track"][few], "frame": obs["frame"][few], "xy": obs["xy"][few]}, R, C, K, DIST, np.ones(N, bool),
                         np.arange(N) < 36, np.arange(36, 40))
assert sorted(got) == [36, 37, 38, 39], sorted(got)

# ---- and a stretch that shares nothing with the rest is left out: nothing says where it is
split = {**obs, "track": np.where(obs["frame"] >= 36, obs["track"] + n0, obs["track"]), "n": 2 * n0}
stretch = np.repeat([0, 1], [36, 12])
Rb, Cb = R.copy(), C.copy()
Cb[36:] += [0.3, 0.0, 0.5]
placed = np.ones(N, bool)
said = []
moved, note = walksfm.recheck(split, Rb, Cb, K, DIST, placed, stretch, said.append)
assert note["untied"] == {1: 12} and not note["stretches"] and placed[:36].all() and not placed[36:].any(), (note, placed)
assert "left out" in said[0] and not moved, (said, moved)
assert np.linalg.norm(Cb[:36] - C[:36], axis=1).max() < 1e-9
# but for a frame of it that the others' points do place: that one is put where they have it
one = {**obs, "track": np.where((obs["frame"] >= 36) & (obs["frame"] != 41), obs["track"] + n0, obs["track"]), "n": 2 * n0}
Rb, Cb = R.copy(), C.copy()
Cb[36:] += [0.3, 0.0, 0.5]
placed = np.ones(N, bool)
moved, note = walksfm.recheck(one, Rb, Cb, K, DIST, placed, stretch, said.append)
assert note["untied"] == {1: 11} and placed[41] and placed.sum() == 37 and moved == {41}, (note, placed, moved)
assert np.linalg.norm(Cb[41] - C[41]) < 0.02
print("stretches tied, or left out OK")

# ---- moved as one back onto the tracking's world, by the frames that kept their place in it
turn = look(np.zeros(3), [0.3, 0.1, 1.0])
Cs, Rs = 0.8 * C @ turn.T + [1.0, 2.0, 3.0], R @ turn.T
R2, C2, s = walksfm._onto(Rs, Cs, R, Cb if False else C, placed, np.zeros(N, int), set())
assert abs(s - 1.25) < 1e-6 and np.abs(C2 - C).max() < 1e-6 and np.abs(R2 - R).max() < 1e-6
Cj = Cs.copy()
Cj[5] += [2.0, 0, 0]       # one that's elsewhere doesn't pull the rest
_, C3, _ = walksfm._onto(Rs, Cj, R, C, placed, np.zeros(N, int), set())
assert np.abs(np.delete(C3 - C, 5, axis=0)).max() < 1e-6
print("the tracking's world OK")

# ---- the model COLMAP adjusts: the frames placed, each with its sightings that count, and the points with theirs
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-walksfm-"))
names = [f"f{i:03d}.jpg" for i in range(N)]
placed[3] = False
tri = walksfm.triangulate(obs, R, C, K, DIST, 4.0, placed)
walksfm.write_model(tmp, names, R, C, K, DIST, (W, H), obs, tri, placed)
assert (tmp / "cameras.txt").read_text().split()[:4] == ["1", "OPENCV", str(W), str(H)]
lines = (tmp / "images.txt").read_text().splitlines()
heads, sightings = lines[0::2], lines[1::2]
assert [h.split()[-1] for h in heads] == [n for i, n in enumerate(names) if placed[i]]
q = [float(x) for x in heads[0].split()[1:5]]
t = np.array([float(x) for x in heads[0].split()[5:8]])
assert abs(np.linalg.norm(q) - 1) < 1e-9 and np.abs(t + R[0] @ C[0]).max() < 1e-6
points = {int(ln.split()[0]): ln.split() for ln in (tmp / "points3D.txt").read_text().splitlines()}
assert len(points) == int(tri["ok"].sum())
seen_in = [x.split() for x in sightings]
assert sum(len(x) // 3 for x in seen_in) == int(tri["inlier"].sum()) == sum((len(p) - 8) // 2 for p in points.values())
ids = {h.split()[0]: k for k, h in enumerate(heads)}
for p in list(points.values())[:40]:        # each point's sightings are that point's, in the frames it says
    for image, k in zip(p[8::2], p[9::2]):
        assert seen_in[ids[image]][3 * int(k) + 2] == p[0], (p[0], image, k)
print("the model OK")

# ---- a placing kept for a later fit of the same frames (save(), load()): read back as it was made, to the last bit;
# and not taken as these frames' where it's of others, or of these as place() would no longer be given or place them
views = [{"name": names[i], "viewmat": np.vstack([np.c_[R[i], -R[i] @ C[i]], [0, 0, 0, 1]]).tolist(), "K": K, "size": [W, H], "stretch": int(i >= 40)}
         for i in range(N)]
got = {"placed": {v["name"]: (np.array(v["viewmat"]) + 1e-3 * rng.standard_normal((4, 4))).tolist() for i, v in enumerate(views) if placed[i]},
       "K": [[901.25, 0, 539.5], [0, 902.5, 961.75], [0, 0, 1]], "dist": [0.0712, -0.0698, 0.0011, 0.0004],
       "points": rng.standard_normal((300, 3)).astype(np.float32), "colours": rng.random((300, 3)).astype(np.float32),
       "left": [n for i, n in enumerate(names) if not placed[i]], "made": 1798000000.25,
       "stats": {"frames": N, "placed": int(placed.sum()), "points": 300, "seconds": 12.5, "check": {"untied": {1: 4}}, "found_again": [names[3]]}}
assert got["left"], "some frame isn't placed, as in a real walk"
kept = tmp / "scene-placing.npz"
walksfm.save(kept, got, views)
assert sorted(f.name for f in tmp.iterdir() if "placing" in f.name) == [kept.name], "nothing half written left beside it"
back = walksfm.load(kept, views)
assert back["placed"] == got["placed"] and back["K"] == got["K"] and back["dist"] == got["dist"] and back["left"] == got["left"]
assert np.array_equal(back["points"], got["points"]) and np.array_equal(back["colours"], got["colours"]) and back["points"].dtype == np.float32
assert back["made"] == got["made"] and back["stats"] == json.loads(json.dumps(got["stats"])), back["stats"]
jitter = [{**v, "viewmat": (np.array(v["viewmat"]) + 1e-9).tolist()} for v in views]       # the same record, read with other rounding
assert walksfm.load(kept, jitter)["placed"] == got["placed"]
for what, other, why in (
        ("a frame fewer", views[:-1], "other frames"), ("in another order", views[::-1], "other frames"),
        ("one by another name", [{**views[0], "name": "other.jpg"}] + views[1:], "other frames"),
        ("the tracking read otherwise", [{**views[0], "viewmat": (np.array(views[0]["viewmat"]) + 1e-4).tolist()}] + views[1:], "tracking"),
        ("a blink counted that wasn't", [{**views[0], "stretch": 1}] + views[1:], "stretches"),
        ("another lens", [{**views[0], "K": [[910.0, 0, 540.0], [0, 900.0, 960.0], [0, 0, 1]]}] + views[1:], "lens"),
        ("another size", [{**views[0], "size": [H, W]}] + views[1:], "lens")):
    try:
        walksfm.load(kept, other)
        raise AssertionError(f"taken as these frames': {what}")
    except ValueError as e:
        assert why in str(e), (what, e)
was = walksfm.VERSION
walksfm.VERSION = was + 1       # placed as frames no longer are
try:
    walksfm.load(kept, views)
    raise AssertionError("an older placing taken")
except ValueError as e:
    assert "placed otherwise now" in str(e), e
walksfm.VERSION = was
for name, bad in (("cut.npz", kept.read_bytes()[:2000]), ("text.npz", b"not a placing"), ("empty.npz", b"")):
    (tmp / name).write_bytes(bad)
    try:
        walksfm.load(tmp / name, views)
        raise AssertionError(f"read: {name}")
    except ValueError as e:
        assert "can't be read" in str(e), e
np.savez(tmp / "less.npz", version=walksfm.VERSION, names=np.array(names))      # not all of one
try:
    walksfm.load(tmp / "less.npz", views)
    raise AssertionError("part of a placing read")
except ValueError as e:
    assert "can't be read" in str(e), e
with np.load(kept) as z:
    parts = {k: z[k] for k in z.files}
np.savez(tmp / "short.npz", **{**parts, "viewmats": parts["viewmats"][:-1]})     # and one whose parts don't fit each other
try:
    walksfm.load(tmp / "short.npz", views)
    raise AssertionError("a placing that isn't whole read")
except ValueError as e:
    assert "isn't whole" in str(e), e
try:
    walksfm.load(tmp / "none.npz", views)
    raise AssertionError("no file read")
except ValueError as e:
    assert "can't be read" in str(e), e
print("a placing kept and read back OK")

if walksfm.unavailable():
    try:
        walksfm.place(tmp, [{"name": "a.jpg", "viewmat": np.eye(4).tolist(), "K": K, "size": [W, H]}], tmp)
        raise AssertionError("placed without COLMAP")
    except RuntimeError as e:
        assert "can't be placed" in str(e), e
    print("no COLMAP here: said so")
print("ALL WALK PLACING TESTS PASSED")
