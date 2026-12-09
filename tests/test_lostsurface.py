#!/usr/bin/env python3
"""What a mesh's remake lacks of it (lostsurface.py), and lining two placings up by their cameras (camalign.py), on
small meshes built here. Offline."""
from __future__ import annotations

import base64
import json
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
import lostsurface  # noqa: E402
import meshclean  # noqa: E402

rng = np.random.default_rng(1)


def rot(axis, deg: float):
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    a = np.radians(deg)
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


def quat(R) -> list[float]:
    w = np.sqrt(max(0.0, 1 + np.trace(R))) / 2
    if w > 1e-6:
        return [w, (R[2, 1] - R[1, 2]) / (4 * w), (R[0, 2] - R[2, 0]) / (4 * w), (R[1, 0] - R[0, 1]) / (4 * w)]
    i = int(np.argmax(np.diag(R)))
    j, k = (i + 1) % 3, (i + 2) % 3
    s = np.sqrt(max(0.0, 1 + R[i, i] - R[j, j] - R[k, k])) * 2
    q = [0.0] * 4
    q[0], q[1 + i], q[1 + j], q[1 + k] = (R[k, j] - R[j, k]) / s, s / 4, (R[j, i] + R[i, j]) / s, (R[k, i] + R[i, k]) / s
    return q


def some_cameras(n: int) -> list[dict]:
    """n cameras around a sheet at the origin, as cameras.json has them."""
    out = []
    for i in range(n):
        R = rot(rng.normal(size=3), rng.uniform(0, 60))
        C = np.array([rng.uniform(-4, 4), rng.uniform(-4, 4), rng.uniform(4, 7)])
        out.append({"name": f"p{i:03d}.jpg", "q": quat(R), "t": (-R @ C).tolist()})
    return out


def moved(cams: list[dict], s: float, Rw, tw, names=None) -> list[dict]:
    """The same cameras in a world that is s Rw x + tw of theirs."""
    out = []
    for c in cams:
        R = camalign.rotation(c["q"])
        C = -R.T @ np.array(c["t"])
        R2, C2 = R @ Rw.T, s * Rw @ C + tw
        out.append({"name": c["name"], "q": quat(R2), "t": (-R2 @ C2).tolist()})
    return [c for c in out if names is None or c["name"] in names]


def sheet(n: int = 60, x0: float = -3.0, x1: float = 3.0):
    """A bumpy sheet over x0..x1 by -3..3: 2 n^2 triangles."""
    xs, ys = np.linspace(x0, x1, n + 1), np.linspace(-3, 3, n + 1)
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    P = np.stack([X, Y, 0.4 * np.sin(X) * np.cos(1.3 * Y)], axis=-1).reshape(-1, 3).astype("<f4")
    idx = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel()
    return P, np.concatenate([np.stack([a, b, c], 1), np.stack([b, d, c], 1)]).astype("<u4")


def glb(path: pathlib.Path, parts: list[tuple], uri_for_second: bool = False) -> None:
    """Primitives in the BIN chunk; with uri_for_second, all but the first in data URIs, as OpenMVS's develop wrote them."""
    j = {"asset": {"version": "2.0"}, "meshes": [{"primitives": []}], "buffers": [{}], "bufferViews": [], "accessors": []}
    bin_ = b""
    for k, (P, I) in enumerate(parts):
        blob = P.tobytes() + I.tobytes()
        b, base = 0, len(bin_)
        if uri_for_second and k:
            b, base = len(j["buffers"]), 0
            j["buffers"].append({"byteLength": len(blob), "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode()})
        else:
            bin_ += blob
        v = len(j["bufferViews"])
        j["bufferViews"] += [{"buffer": b, "byteOffset": base, "byteLength": P.nbytes}, {"buffer": b, "byteOffset": base + P.nbytes, "byteLength": I.nbytes}]
        a = len(j["accessors"])
        j["accessors"] += [{"bufferView": v, "componentType": 5126, "count": len(P), "type": "VEC3"},
                           {"bufferView": v + 1, "componentType": 5125, "count": I.size, "type": "SCALAR"}]
        j["meshes"][0]["primitives"].append({"attributes": {"POSITION": a}, "indices": a + 1})
    j["buffers"][0] = {"byteLength": len(bin_)}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    bin_ += b"\0" * (-len(bin_) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(bin_)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(bin_), 0x004E4942) + bin_)


def mesh(d: pathlib.Path, parts: list[tuple], cams: list[dict], hide: list[int] | None = None, **how) -> pathlib.Path:
    d.mkdir()
    glb(d / "mesh.glb", parts, **how)
    (d / "cameras.json").write_text(json.dumps(cams))
    if hide is not None:
        meshclean.clean(d, lambda s: None)
        meshclean.set_removed(d, hide)
    return d


def placed(P, s: float, Rw, tw):
    return (s * (P.astype(float) @ Rw.T) + tw).astype("<f4")


# ---- lining two placings up
cams = some_cameras(20)
Rw, tw, s = rot([1, 2, 3], 40), np.array([5.0, -2.0, 1.0]), 2.5
T = camalign.similarity(camalign.cameras(cams), camalign.cameras(moved(cams, s, Rw, tw)))
assert T["shared"] == 20 and T["agree"] == 20 and abs(T["s"] - s) < 1e-6 and np.allclose(T["R"], Rw, atol=1e-6) and np.allclose(T["t"], tw, atol=1e-5), T
far = moved(cams, s, Rw, tw)
for c in far[:3]:       # three cameras one placing has far off, turned otherwise: the fit is of the rest
    R = camalign.rotation(c["q"]) @ rot([0, 1, 0], 50)
    c["q"], c["t"] = quat(R), (-R @ np.array([300.0, 200.0, -500.0])).tolist()
T = camalign.similarity(camalign.cameras(cams), camalign.cameras(far))
assert T["agree"] == 17 and abs(T["s"] - s) < 1e-6 and np.allclose(T["R"], Rw, atol=1e-6) and T["residual"] < 1e-6, T
least = camalign.umeyama(np.array([c[1] for c in camalign.cameras(cams).values()]), np.array([c[1] for c in camalign.cameras(far).values()]))
assert abs(least[0] - s) > 1, "a least-squares fit of every centre follows the far ones"
assert camalign.similarity(camalign.cameras(cams[:2]), camalign.cameras(moved(cams, s, Rw, tw))) is None, "two shared: too few"
line = [{"name": f"l{i}.jpg", "q": [1, 0, 0, 0], "t": [-float(i), 0, 0]} for i in range(8)]    # on a line, none turned
T = camalign.similarity(camalign.cameras(line), camalign.cameras(moved(line, 2.0, Rw, tw)))
assert abs(T["s"] - 2) < 1e-6 and np.allclose(T["R"], Rw, atol=1e-6) and T["residual"] < 1e-6, "from the cameras' own rotations"
print("camalign OK")

# ---- what a remake lacks
tmp = pathlib.Path(tempfile.mkdtemp())
P, I = sheet()
old = mesh(tmp / "old", [(P, I)], cams)
whole = mesh(tmp / "whole", [(placed(P, s, Rw, tw), I)], moved(cams, s, Rw, tw))
r = lostsurface.compare(old, whole)
assert r["lost"] < 0.002 and r["absent"] < 0.002 and r["shared"] == 20 and abs(r["scale"] - s) < 0.01 and r["against"] == "all", r
assert not lostsurface.worse(r)

Pa, Ia = sheet(45, -3.0, 1.5)       # three quarters of it
part = mesh(tmp / "part", [(placed(Pa, s, Rw, tw), Ia)], moved(cams, s, Rw, tw))
r = lostsurface.compare(old, part)
assert 0.2 < r["lost"] < 0.27 and abs(r["lost"] - r["absent"]) < 1e-9, r
assert lostsurface.worse(r)
r = lostsurface.compare(part, old)      # the other way: nothing of the smaller is missing from the larger
assert r["lost"] < 0.002, r

Pb, Ib = sheet(15, 1.6, 3.0)        # the last quarter, apart from the rest: in the file, hidden by its cleanup
hid = mesh(tmp / "hid", [(placed(Pa, s, Rw, tw), Ia), (placed(Pb, s, Rw, tw), Ib)], moved(cams, s, Rw, tw), hide=[1])
r = lostsurface.compare(old, hid)
assert r["against"] == "shown" and 0.2 < r["lost"] < 0.27 and r["absent"] < 0.01 and r["faces_new"] == len(Ia), r
r = lostsurface.compare(old, hid, show=True)
assert "show" not in r and 0.2 < r["lost"] < 0.27, f"a piece hidden by hand stays hidden: {r}"


def ruled(d: pathlib.Path) -> pathlib.Path:
    """The mesh in d with what its cleanup hides hidden by the rule, as on a mesh just made."""
    rec = meshclean.load(d)
    (d / meshclean.JSON_FILE).write_text(json.dumps({**rec, "automatic": rec["removed"]}))
    return d


r = lostsurface.compare(old, ruled(hid), show=True)      # which the rule hid, and the mesh before showed: to be shown, and counted so
assert r["show"] == [1] and r["lost"] < 0.01 and r["faces_new"] == len(Ia) + len(Ib), r
far = (placed(Pb, s, Rw, tw) + (Rw @ np.array([0, 0, 1.5])) * s).astype("<f4")      # a hidden piece that isn't where the older surface was
r = lostsurface.compare(old, ruled(mesh(tmp / "far", [(placed(Pa, s, Rw, tw), Ia), (far, Ib)], moved(cams, s, Rw, tw), hide=[1])), show=True)
assert "show" not in r and 0.2 < r["lost"] < 0.27, r
shown = mesh(tmp / "shown", [(placed(Pa, s, Rw, tw), Ia), (placed(Pb, s, Rw, tw), Ib)], moved(cams, s, Rw, tw), hide=[])
r = lostsurface.compare(old, shown)
assert r["against"] == "shown" and r["lost"] < 0.01, r

uri = mesh(tmp / "uri", [(placed(Pa, s, Rw, tw), Ia), (placed(Pb, s, Rw, tw), Ib)], moved(cams, s, Rw, tw), uri_for_second=True)
r = lostsurface.compare(old, uri)
assert r["lost"] < 0.01 and r["faces_new"] == len(Ia) + len(Ib), f"buffers in the JSON are read too: {r}"
assert len(lostsurface.Surface(uri / "mesh.glb").parts) == 2 and b"base64" in (uri / "mesh.glb").read_bytes()

nudged = [dict(c) for c in moved(cams, s, Rw, tw)]      # cameras placed again, a little off: the surfaces' own fit takes it up
for c in nudged:
    R = camalign.rotation(c["q"])
    c["t"] = (-R @ (-R.T @ np.array(c["t"]) + rng.normal(scale=0.05, size=3))).tolist()
r = lostsurface.compare(old, mesh(tmp / "nudged", [(placed(P, s, Rw, tw), I)], nudged))
assert r["lost"] < 0.002 and 0 < r["residual"] < 0.05, r

sliver = mesh(tmp / "sliver", [sheet(4, 0.0, 0.05)], cams)      # a mesh cropped to a sliver isn't held to its own size
r = lostsurface.compare(sliver, whole)
assert r["lost"] < 0.01, r

r = lostsurface.compare(old, mesh(tmp / "few", [(placed(P, s, Rw, tw), I)], moved(cams, s, Rw, tw, names={"p000.jpg", "p001.jpg"})))
assert "fewer than 3" in r["unknown"] and not lostsurface.worse(r), r
other = moved(cams, s, Rw, tw)
for c in other:         # the same photos, placed in another shape altogether
    R = camalign.rotation(c["q"])
    c["t"] = (-R @ rng.uniform(-9, 9, size=3)).tolist()
r = lostsurface.compare(old, mesh(tmp / "other", [(placed(P, s, Rw, tw), I)], other))
assert "aren't placed alike" in r["unknown"], r
(tmp / "nocams").mkdir()
glb(tmp / "nocams" / "mesh.glb", [(P, I)])
assert "cameras can't be read" in lostsurface.compare(old, tmp / "nocams")["unknown"]
lostsurface.save(part, {"lost": 0.25}, "old")
assert lostsurface.load(part)["before"] == "old" and lostsurface.load(old) is None
print("lostsurface OK")
print("ALL LOST SURFACE TESTS PASSED")
