#!/usr/bin/env python3
"""Carrying a mesh's dense cloud over to its remake (densecloud.py): reading and adding to OpenMVS's cloud, the kept
file, which points are carried, and those new photos see past. On small clouds built here. Offline."""
from __future__ import annotations

import pathlib
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

try:
    import numpy as np
    from scipy.spatial import cKDTree  # noqa: F401
except ImportError:
    print("numpy or scipy not installed: skipping")
    sys.exit(0)

import camalign  # noqa: E402
import densecloud  # noqa: E402

rng = np.random.default_rng(2)
tmp = pathlib.Path(tempfile.mkdtemp())


def ply(path: pathlib.Path, xyz, views: list[list[int]], colour: bool = True) -> None:
    """A dense cloud as OpenMVS writes one: x, y, z, (colour, normal,) then the photos a point was fused from and their weights."""
    head = "ply\nformat binary_little_endian 1.0\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\n" % len(xyz)
    if colour:
        head += "property uchar red\nproperty uchar green\nproperty uchar blue\nproperty float nx\nproperty float ny\nproperty float nz\n"
    head += "property list uchar uint view_indices\nproperty list uchar float view_weights\nend_header\n"
    with open(path, "wb") as f:
        f.write(head.encode())
        for p, v in zip(xyz, views):
            f.write(struct.pack("<3f", *p) + (struct.pack("<3B3f", 10, 20, 30, 0, 0, 1) if colour else b""))
            f.write(struct.pack(f"<B{len(v)}I", len(v), *v) + struct.pack(f"<B{len(v)}f", len(v), *[(i + 1) * 51 / 255 for i in v]))


def wall(n: int, x0: float, x1: float, z: float = 0.0):
    """n points on the wall z over x0..x1 by 0..1."""
    return np.column_stack([rng.uniform(x0, x1, n), rng.uniform(0, 1, n), np.full(n, z)]).astype(np.float32)


def rows(c) -> list:
    """A cloud's points, each with its photos and weights, in an order of their own."""
    ends = np.cumsum(c.counts.astype(np.int64))
    return sorted((tuple(p), tuple(c.views[e - k:e].tolist()), tuple(np.round(c.weights[e - k:e] * 255).tolist())) for p, e, k in zip(c.xyz.tolist(), ends, c.counts.tolist()))


# ---- OpenMVS's cloud read, added to and read again; the kept file
for colour in (True, False):
    xyz = wall(500, 0, 1)
    views = [[int(i) for i in rng.choice(4, rng.integers(2, 5), replace=False)] for _ in xyz]
    f = tmp / f"cloud{int(colour)}.ply"
    ply(f, xyz, views, colour)
    names = ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]
    c = densecloud.read_ply(f, names)
    assert len(c) == 500 and np.array_equal(c.xyz, xyz) and c.counts.tolist() == [len(v) for v in views], "read as written"
    assert c.views.tolist() == [i for v in views for i in v] and np.allclose(c.weights, [(i + 1) * 51 / 255 for v in views for i in v])
    part = c.take(np.arange(500) % 5 == 0)
    assert len(part) == 100 and part.views.tolist() == [i for k, v in enumerate(views) if k % 5 == 0 for i in v]
    densecloud.append_ply(f, part)
    both = densecloud.read_ply(f, names)
    assert len(both) == 600 and np.array_equal(both.xyz[:500], xyz) and np.array_equal(both.xyz[500:], part.xyz)
    assert np.array_equal(both.views[len(c.views):], part.views) and np.array_equal(both.weights[len(c.weights):], part.weights)
    assert densecloud.merged(c, part).views.tolist() == both.views.tolist()
    size = densecloud.save(tmp / "kept.bin", both)
    back = densecloud.load(tmp / "kept.bin")
    assert size == (tmp / "kept.bin").stat().st_size and back.names == names and len(back) == 600
    assert rows(back) == rows(both), "kept in another order (by place, to pack small), each point with its photos and weights"
try:
    densecloud.read_ply(tmp / "cloud1.ply", ["a.jpg"])
    raise AssertionError("a cloud naming photos its scene hasn't is refused")
except ValueError:
    pass
print("reading, adding and keeping OK")

# ---- what's carried: the old cloud's points where the new one has none near
old_names = ["a.jpg", "b.jpg", "c.jpg"]
new_names = ["n1.jpg", "c.jpg", "a.jpg", "b.jpg", "n2.jpg"]     # numbered another way, with two photos more
left, right = wall(4000, 0, 1), wall(4000, 1, 2)
from densecloud import Cloud  # noqa: E402


def cloud(xyz, names, seen: list[int]) -> Cloud:
    n = len(xyz)
    return Cloud(xyz, np.full(n, len(seen), np.uint8), np.tile(np.array(seen, np.uint32), n), np.ones(n * len(seen), np.float32), list(names))


old = cloud(np.vstack([left, right]), old_names, [0, 1, 2])
new = cloud(left + rng.normal(scale=1e-4, size=left.shape).astype(np.float32), new_names, [2, 3, 0])   # the remake lost the right half
more, report = densecloud.carry(new, old)
assert report["old"] == 8000 and report["new"] == 4000 and report["gone"] == 0 and report["unseen"] == 0, report
inside = (more.xyz[:, 0] > 1 + report["radius"]).sum()
assert 3800 < report["carried"] == len(more) < 4300 and inside > 3700 and (more.xyz[:, 0] < 1 - report["radius"]).sum() == 0, report
assert set(more.views.tolist()) == {1, 2, 3} and more.names == new_names, "numbered by the new scene's photos"
assert densecloud.carry(new, cloud(left, old_names, [0, 1, 2]))[1]["carried"] == 0, "nothing where the new cloud has it all"

# in another world: taken to the new one's by what their cameras give
s, R, t = 2.5, camalign.rotation([0.9, 0.1, 0.3, 0.2] / np.linalg.norm([0.9, 0.1, 0.3, 0.2])), np.array([4.0, -2.0, 7.0])
T = {"s": s, "R": R, "t": t}
moved = lambda X: (s * (X.astype(np.float64) @ R.T) + t).astype(np.float32)  # noqa: E731
more2, report2 = densecloud.carry(cloud(moved(new.xyz), new_names, [2, 3, 0]), old, T)
assert abs(report2["carried"] - report["carried"]) < 50 and np.abs(more2.xyz - moved(old.xyz)[np.isin(np.arange(8000), np.flatnonzero(
    ~np.isfinite(cKDTree(moved(new.xyz)).query(moved(old.xyz), distance_upper_bound=report2["radius"])[0])))]).max() < 1e-3, report2

# points of photos the new scene hasn't: not carried with fewer than two of them left
few = cloud(np.vstack([left, right]), ["a.jpg", "x.jpg", "y.jpg"], [0, 1, 2])
assert densecloud.carry(new, few)[1] == {**densecloud.carry(new, few)[1], "carried": 0, "unseen": 8000}
print("carrying OK")

# ---- what new photos see past: a wall in front (z=0) that the new photos, from in front, see the wall behind (z=2) through
cam = lambda name, x: {"name": name, "q": [1, 0, 0, 0], "t": [-x, -0.5, 5.0],  # noqa: E731  (looking along +z from z=-5)
                       "lens": {"model": 0, "params": [800.0, 400.0, 300.0], "width": 800, "height": 600}}
cams = [cam("n1.jpg", 0.4), cam("n2.jpg", 0.6), cam("a.jpg", 0.5)]
front = wall(3000, 0, 1, 0.0)
behind = np.column_stack([rng.uniform(-0.5, 1.5, 20000), rng.uniform(-0.5, 1.5, 20000), np.full(20000, 2.0)]).astype(np.float32)
new = cloud(behind, new_names, [0, 4])          # fused from the two new photos
old = cloud(front, old_names, [0, 1, 2])
more, report = densecloud.carry(new, old, cams=cams)
assert report["gone"] > 2900 and report["carried"] < 100, f"seen past by both new photos: {report}"
more, report = densecloud.carry(new, old, cams=cams[:1] + cams[2:])
assert report["gone"] == 0 and report["carried"] == 3000, f"one photo's word isn't enough: {report}"
new = cloud(behind, new_names, [2, 3])          # the wall behind fused from the old photos: none of the new ones' say
assert densecloud.carry(new, old, cams=cams)[1]["gone"] == 0
beside = np.column_stack([rng.uniform(1.2, 1.5, 3000), rng.uniform(0, 1, 3000), np.full(3000, 2.0)]).astype(np.float32)
new = cloud(beside, new_names, [0, 4])          # new photos' points only off to the side of it: they don't see past it
assert densecloud.carry(new, old, cams=cams)[1]["gone"] == 0
print("seeing past OK")
print("ALL DENSE CLOUD TESTS PASSED")
