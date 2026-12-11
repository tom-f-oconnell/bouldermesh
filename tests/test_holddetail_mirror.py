#!/usr/bin/env python3
"""A mirrored board's hold meshed with its mirror image's photos too (holddetail.add_mirrored(), mirror_fit()):
each flipped photo is a camera that sees the reflected scene where the photo shows it, and shares the model's points;
the reflection is closed in on from the board's middle by the mesh round the two holds. Offline: a made-up model."""
import math
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import cv2
    import numpy as np
except ImportError:
    print("cv2/numpy not installed: skipping")
    sys.exit(0)
import holddetail  # noqa: E402

rng = np.random.default_rng(3)
# a wall in the plane z = 0, its middle x = 0; a bump at (+0.4, 0.5) and its mirror image at (-0.4, 0.5)
P = np.c_[rng.uniform(-1, 1, 200), rng.uniform(0, 1, 200), rng.uniform(0, 0.05, 200)]
P = np.r_[P, P * [-1, 1, 1]]        # a scene the same either side of the middle, so each reflected point is one of its own
S = np.diag([-1.0, 1.0, 1.0, 1.0])     # the reflection across the middle


def project(R, t, f, cx, cy, X):
    x = X @ R.T + t
    return np.c_[f * x[:, 0] / x[:, 2] + cx, f * x[:, 1] / x[:, 2] + cy]


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    (d / "sparse").mkdir()
    (d / "images").mkdir()
    W, H, f = 640, 480, 500.0
    cams = {1: ["PINHOLE", W, H, [f, f, 300.0, 250.0]]}
    ims, pts = {}, {k + 1: {"xyz": P[k], "rgb": ["1", "2", "3"], "err": "0.5", "track": []} for k in range(len(P))}
    poses = {}
    for k, (cx_world, a) in enumerate(((-0.4, 0.2), (-0.3, -0.3), (0.4, 0.1))):   # two of the left bump, one of the right
        R = rot_y(a) @ np.diag([1.0, -1.0, -1.0])         # looking at the wall (down -z), y down in the picture
        c = np.array([cx_world, 0.5, 1.5])
        t = -R @ c
        uv = project(R, t, f, 300.0, 250.0, P)
        ok = (uv[:, 0] > 0) & (uv[:, 0] < W) & (uv[:, 1] > 0) & (uv[:, 1] < H)
        idx = np.flatnonzero(ok)
        name = f"p{k}.jpg"
        ims[k + 1] = {"q": holddetail._quat(R), "t": t, "cam": 1, "name": name, "xy": uv[idx], "ids": idx + 1}
        for j, i in enumerate(idx):
            pts[i + 1]["track"].append((k + 1, j))
        poses[name] = (R, t)
        pic = np.zeros((H, W, 3), np.uint8)
        pic[:, : W // 2] = 255          # its left half white: flipped, the right
        cv2.imwrite(str(d / "images" / name), pic)
    assert np.allclose(holddetail._rot(*holddetail._quat(poses["p0.jpg"][0])), poses["p0.jpg"][0])
    holddetail.write_text_model(d / "sparse", cams, ims, pts)
    made = holddetail.add_mirrored(d, ["p0.jpg", "p1.jpg"], {"p2.jpg"}, S, 0.004)
    c2, i2, p2 = holddetail.read_text_model(d / "sparse")
    names = {im["name"] for im in i2.values()}
    assert made == ["mirror-p0.jpg", "mirror-p1.jpg"] and names == {"p2.jpg", "mirror-p0.jpg", "mirror-p1.jpg"}, names
    flip = cv2.imread(str(d / "images" / "mirror-p0.jpg"))
    assert flip[0, -1].sum() > 600 and flip[0, 0].sum() == 0, "the picture flipped left for right"
    for im in i2.values():
        if not im["name"].startswith("mirror-"):
            continue
        R2 = holddetail._rot(*im["q"])
        assert abs(np.linalg.det(R2) - 1) < 1e-6, "a camera still"
        cam = c2[im["cam"]]
        uv = project(R2, im["t"], cam[3][0], cam[3][2], cam[3][3], np.array([p2[int(i)]["xyz"] for i in im["ids"] if i >= 0]))
        got = im["xy"][im["ids"] >= 0]
        assert len(got) > 20 and np.abs(uv - got).max() < 0.05, np.abs(uv - got).max()     # it sees the points it shares where its picture has them
    # the mirror images' points are shared with the right bump's photo: neighbours for OpenMVS
    assert sum(1 for pt in p2.values() for a, _ in pt["track"] if i2[a]["name"].startswith("mirror-")) > 50

# ---- mirror_fit(): the board's middle off by 2 cm and 1.5 degrees, closed in on from the two holds' surfaces --------
g = np.linspace(-0.12, 0.12, 49)
X, Y = np.meshgrid(g, g)


def bump(x0, sign):
    Z = 0.03 * np.exp(-((X * sign - 0.02) ** 2 / 0.002 + (Y - 0.01) ** 2 / 0.001)) + 0.012 * np.exp(-((X * sign + 0.04) ** 2 + (Y + 0.03) ** 2) / 0.0004)
    return np.c_[X.ravel() + x0, Y.ravel() + 0.5, Z.ravel()]


n = len(g)
quads = np.array([[i * n + j, i * n + j + 1, (i + 1) * n + j] for i in range(n - 1) for j in range(n - 1)]
                 + [[i * n + j + 1, (i + 1) * n + j + 1, (i + 1) * n + j] for i in range(n - 1) for j in range(n - 1)])
right, left = bump(0.4, 1.0), bump(-0.4, -1.0)
V = np.r_[right, left]
F = np.r_[quads, quads + len(right)]
T0 = S.copy()
T0[:3, 3] = [0.02, 0.0, 0.0]
a = math.radians(1.5)
T0[:3, :3] = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]]) @ T0[:3, :3]
T, said = holddetail.mirror_fit(T0, (V, F), [0.4, 0.5, 0.0], [-0.4, 0.5, 0.0], 0.1, 1.0)
assert T is not None, said
assert np.abs(T[:3, :3] - S[:3, :3]).max() < 0.01 and np.abs(T[:3, 3]).max() < 0.002, (T, said)
flat = np.r_[right, np.c_[left[:, :2], np.zeros(len(left))]]
assert holddetail.mirror_fit(T0, (flat, F), [0.4, 0.5, 0.0], [-0.4, 0.5, 0.0], 0.1, 1.0)[0] is None, "not its mirror image: not used"
print("ok")
