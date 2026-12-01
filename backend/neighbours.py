"""Photos OpenMVS pairs with no other (too few shared points at a good angle) get no depth map, so what only they show is
missing from the mesh. In a capture of a gym's holds (occlusion.HOLDS is beside its people masks) they're given
neighbours by hand: the photos placed that share the most of the model's points, seen from 3 to 65 degrees apart.

    lone(work, n)              photos DensifyPointCloud paired with none, as it numbers them
    order(scene, names)        its numbering: the photos' names in the order scene.mvs has them
    choose(model, names, ks)   {number: [neighbours' numbers, the best first]}
"""
import re
import struct
from pathlib import Path

FILE = "neighbours.txt"     # in work/, as --view-neighbors-file takes it: "<photo> <neighbour>..."
LEAST_SHARED = 10           # points two photos must share
APART_DEG = (3, 65)         # the median angle between their views of those
WIDE_DEG = 25               # beyond this, the wider the less they're worth
MOST = 5
PAIRED = re.compile(r"Reference image\s+(\d+) paired with (\d+) views")


def lone(work: Path, n: int) -> list[int]:
    """Which of n photos DensifyPointCloud paired with none, by the logs it left in work/ (it doesn't print that): of
    some of those it says 0, and others it leaves out. None of them where no log says what it paired."""
    most: dict[int, int] = {}
    for f in work.glob("DensifyPointCloud*.log"):
        for m in PAIRED.finditer(f.read_text(errors="replace")):
            most[int(m[1])] = max(most.get(int(m[1]), 0), int(m[2]))
    return [k for k in range(n) if not most.get(k)] if most else []


def ply_points(ply: Path) -> int | None:
    """How many points a PLY says it has, or None if it can't be read."""
    try:
        with open(ply, "rb") as f:
            m = re.search(rb"element vertex (\d+)", f.read(4096))
    except OSError:
        return None
    return int(m[1]) if m else None


def order(scene: Path, names: list[str]) -> list[str] | None:
    """The photos' names in the order OpenMVS's scene has them, or None if it hasn't each of them once."""
    data = scene.read_bytes()
    at = {n: [m.start() for m in re.finditer(rb"/" + re.escape(n.encode()) + rb"(?![\w.])", data)] for n in names}
    if any(len(a) != 1 for a in at.values()):
        return None
    return sorted(names, key=lambda n: at[n][0])


def _read(model: Path) -> tuple[dict, dict]:
    """A model's photos {name: (centre, the points it sees)}, and its points {id: position}."""
    import numpy as np

    import orientation
    b, at, seen = (model / "images.bin").read_bytes(), 8, {}
    for _ in range(struct.unpack_from("<Q", b)[0]):
        q, t = struct.unpack_from("<4d", b, at + 4), struct.unpack_from("<3d", b, at + 36)
        end = b.index(b"\0", at + 64)
        n = struct.unpack_from("<Q", b, end + 1)[0]
        ids = np.frombuffer(b, "<i8", n * 3, end + 9)[2::3]
        seen[b[at + 64:end].decode()] = (-orientation._matrix(q).T @ np.array(t), set(ids[ids >= 0].tolist()))
        at = end + 9 + 24 * n
    b, at, points = (model / "points3D.bin").read_bytes(), 8, {}
    for _ in range(struct.unpack_from("<Q", b)[0]):
        points[struct.unpack_from("<Q", b, at)[0]] = np.array(struct.unpack_from("<3d", b, at + 8))
        at += 51 + 8 * struct.unpack_from("<Q", b, at + 43)[0]
    return seen, points


def choose(model: Path, names: list[str], ks: list[int]) -> dict[int, list[int]]:
    """Neighbours for photos, from the points they share with the others; none for one that shares too few.

    Args:
        model: the undistorted model (dense/sparse).
        names: its photos, as OpenMVS numbers them (order()).
        ks: the numbers of those to find neighbours for.
    """
    import numpy as np
    seen, points = _read(model)
    out: dict[int, list[int]] = {}
    for k in (k for k in ks if k < len(names)):
        mine, got = seen[names[k]], []
        for j, name in enumerate(names):
            shared = [points[p] for p in mine[1] & seen[name][1] if p in points] if j != k else []
            if len(shared) < LEAST_SHARED:
                continue
            u, v = mine[0] - np.array(shared), seen[name][0] - np.array(shared)
            cos = (u * v).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-12)
            deg = float(np.median(np.degrees(np.arccos(np.clip(cos, -1, 1)))))
            if APART_DEG[0] <= deg <= APART_DEG[1]:
                got.append((len(shared) * min(1.0, WIDE_DEG / deg), j))
        if got:
            out[k] = [j for _, j in sorted(got, reverse=True)[:MOST]]
    return out
