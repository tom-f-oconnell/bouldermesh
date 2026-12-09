"""A mesh's dense cloud, kept beside it and carried over to the mesh made from more photos.

OpenMVS fuses each photo's depth map with its neighbours', and drops what they disagree on. Photos added to a mesh can
so take away points it had: Johnny can't lead's 78 photos and 207 video frames, cameras the same, made a cloud without
2.5% of what the photos alone gave, and a mesh without 2.5% of its faces (12.9% of its surface; experiments/lostsurface,
Dec 2026). So the cloud a mesh was made from is kept (FILE, its points and the photos each was fused from), and the next
mesh of those photos gets its points back wherever its own cloud has none near (carry()), before ReconstructMesh: 0.16%
of the faces lost in place of 2.5%. A point new photos see past (two of them have surface well behind it, where it
would hide that) is left out as gone from the rock: a pad moved, a climber.

    read_ply(path, names)       OpenMVS's scene_dense.ply, with each point's photos by name
    carry(new, old, ...)        new's points, and old's where new has none near; what was carried, to append_ply()
    append_ply(ply, cloud)      those added to the PLY ReconstructMesh reads
    save(path, cloud), load(path)

The cloud is also what says where a mesh's surface was measured: ReconstructMesh joins it up across what no photos
agreed on, and nothing in the mesh tells the two apart. The cloud itself is big, and is offloaded within days, so its
support is kept beside the mesh as well (SUPPORT, a megabyte or so): the cells of a grid that hold points of it, with how
many, and how many photos they were fused from.

    support(xyz, counts)        those cells; save_support(path, s), load_support(path)
    measured(s, P, reach)       for each spot of P, the photos the points about it were fused from; 0: none there
"""
from __future__ import annotations

import os
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

import camalign

FILE = "dense-cloud.bin"    # beside a mesh: the cloud its surface was made from, for the mesh made from more photos
RECORD = "dense-carry.json"  # beside a mesh: what its cloud took from the mesh before's (carry()'s report)
MAGIC = b"BMDC1\n"
RADIUS = 4.0        # times the new cloud's median spacing: an old point with no new one this near is carried over
VIEWS_LEAST = 2     # of the photos an old point was fused from, how many the new scene must have for it to be carried
PAST = 0.02         # a photo sees past a point when it has surface this share of the point's depth, or more, behind it
PAST_LEAST = 2      # photos the old cloud hadn't that must see past a point for it to be left out
CELL = 8            # pixels a side of the squares a photo's points are gathered into, to tell what it sees past
CHUNK = 2_000_000
SUPPORT = "dense-support.bin"   # beside a mesh: where its cloud has points (support()), which stays when the cloud is offloaded
SUPPORT_MAGIC = b"BMDS1\n"
REACH = 4.0             # times the cloud's spacing: surface with none of its points this near wasn't measured (as RADIUS)
SUPPORT_CELL = 2 / 3    # of that reach, a cell of the support's grid: a cell and those round it hold what's about that near
SUPPORT_MOST = 1_000_000    # cells kept at most: coarser cells where a cloud would fill more
POINTS_LEAST = 3        # points about a spot for it to count as measured: fewer are stray
DENSITY_CELLS = 256     # along the cloud's size: the grid its spacing is told from, without a tree of all its points
DENSITY_LEAST = 16      # points in the cell of the median point, for that grid to tell: twice as coarse till it has
# a point's nearest is about this share of 1 / sqrt(points an area): 0.0093 by spacing() against 0.0130 on a boulder's
# 538,000 points (Dec 2026), the same within 2% for grids of 64 to 256 cells
DENSITY_NEAREST = 0.7
SPAN = 1 << 20          # cells along an axis, at most, for a cell's three numbers to pack into one


@dataclass
class Cloud:
    """Points (n, 3) float32; how many photos each was fused from (n,) and those photos' numbers and weights, one point's
    after another's (sum of counts,); names: the photo each number stands for."""
    xyz: "np.ndarray"
    counts: "np.ndarray"
    views: "np.ndarray"
    weights: "np.ndarray"
    names: list[str]

    def __len__(self) -> int:
        return len(self.xyz)

    def take(self, keep) -> "Cloud":
        """The points numbered (or masked) by keep."""
        import numpy as np
        idx = np.flatnonzero(keep) if np.asarray(keep).dtype == bool else np.asarray(keep, dtype=np.int64)
        c = self.counts.astype(np.int64)
        first = np.cumsum(c) - c
        which = np.repeat(first[idx], c[idx]) + _within(c[idx])
        return Cloud(self.xyz[idx], self.counts[idx], self.views[which], self.weights[which], self.names)


def _within(counts) -> "np.ndarray":
    """0, 1, .. k-1 for each k of counts, one after another."""
    import numpy as np
    counts = np.asarray(counts, dtype=np.int64)
    total = int(counts.sum())
    return np.arange(total) - np.repeat(np.cumsum(counts) - counts, counts)


def _header(data) -> tuple[int, int, int, list[str]]:
    """(where a binary PLY's points start, how many it has, the bytes of a point before its lists, its properties)."""
    end = bytes(data[:4096]).index(b"end_header\n") + len(b"end_header\n")
    head = bytes(data[:end]).decode()
    if "format binary_little_endian" not in head:
        raise ValueError("not a binary little-endian PLY")
    n = int(re.search(r"element vertex (\d+)", head)[1])
    props = [l.split()[1:] for l in head.splitlines() if l.startswith("property")]
    sizes = {"float32": 4, "float": 4, "uint8": 1, "uchar": 1}
    if [p[-1] for p in props[:3]] != ["x", "y", "z"] or [p[-1] for p in props[-2:]] != ["view_indices", "view_weights"]:
        raise ValueError("not a dense cloud as OpenMVS writes it (x, y, z first; view_indices and view_weights last)")
    return end, n, sum(sizes[p[0]] for p in props[:-2]), [p[-1] for p in props]


def read_ply(path: Path, names: list[str]) -> Cloud:
    """OpenMVS's dense cloud: its points, and the photos each was fused from (numbered as its scene has them: names)."""
    import numpy as np
    data = np.memmap(path, dtype=np.uint8, mode="r")
    start, n, fixed, _ = _header(data)
    body = memoryview(data)[start:]
    offs, counts = np.empty(n, np.int64), np.empty(n, np.uint8)
    off = 0
    for i in range(n):      # a point's length goes by its lists', so they're walked in turn
        k = body[off + fixed]
        offs[i], counts[i] = off, k
        off += fixed + 2 + 8 * k
    buf = np.frombuffer(data, np.uint8, offset=start)
    xyz = np.empty((n, 3), np.float32)
    views, weights = np.empty(int(counts.astype(np.int64).sum()), np.uint32), np.empty(int(counts.astype(np.int64).sum()), np.float32)
    at = 0
    for lo in range(0, n, CHUNK):
        o, c = offs[lo:lo + CHUNK], counts[lo:lo + CHUNK].astype(np.int64)
        xyz[lo:lo + CHUNK] = buf[o[:, None] + np.arange(12)].copy().view("<f4").reshape(-1, 3)
        within, m = _within(c), int(c.sum())
        base = np.repeat(o + fixed + 1, c) + 4 * within
        views[at:at + m] = buf[base[:, None] + np.arange(4)].copy().view("<u4").ravel()
        base = np.repeat(o + fixed + 2 + 4 * c, c) + 4 * within
        weights[at:at + m] = buf[base[:, None] + np.arange(4)].copy().view("<f4").ravel()
        at += m
    if len(views) and int(views.max()) >= len(names):
        raise ValueError(f"the cloud names photo {int(views.max())}, and its scene has {len(names)}")
    return Cloud(xyz, counts, views, weights, list(names))


def append_ply(ply: Path, cloud: Cloud) -> None:
    """Add these points to OpenMVS's dense cloud, as it lays them out (grey, with no normal, where it has those)."""
    import numpy as np
    if not len(cloud):
        return
    with open(ply, "rb") as f:
        head = f.read(4096)
    start, n, fixed, props = _header(head)
    text = head[:start].decode().replace(f"element vertex {n}", f"element vertex {n + len(cloud)}", 1)
    tmp = ply.with_name(ply.name + ".carrying")
    with open(ply, "rb") as src, open(tmp, "wb") as out:
        src.seek(start)
        out.write(text.encode())
        while block := src.read(1 << 24):
            out.write(block)
        rest = np.zeros(fixed - 12, np.uint8)
        at = 12
        for name in props[3:-2]:
            if name in ("red", "green", "blue"):
                rest[at - 12] = 128
            at += 1 if name in ("red", "green", "blue", "alpha") else 4
        c = cloud.counts.astype(np.int64)
        first = np.cumsum(c) - c
        for lo in range(0, len(cloud), CHUNK // 4):
            k = c[lo:lo + CHUNK // 4]
            size = fixed + 2 + 8 * k
            o = np.cumsum(size) - size
            buf = np.zeros(int(size.sum()), np.uint8)
            buf[o[:, None] + np.arange(12)] = cloud.xyz[lo:lo + len(k)].astype("<f4").view(np.uint8).reshape(-1, 12)
            if fixed > 12:
                buf[o[:, None] + 12 + np.arange(fixed - 12)] = rest
            buf[o + fixed] = k
            buf[o + fixed + 1 + 4 * k] = k
            within, m = _within(k), int(k.sum())
            src_at = slice(int(first[lo]), int(first[lo]) + m)
            base = np.repeat(o + fixed + 1, k) + 4 * within
            buf[base[:, None] + np.arange(4)] = cloud.views[src_at].astype("<u4").view(np.uint8).reshape(-1, 4)
            base = np.repeat(o + fixed + 2 + 4 * k, k) + 4 * within
            buf[base[:, None] + np.arange(4)] = cloud.weights[src_at].astype("<f4").view(np.uint8).reshape(-1, 4)
            out.write(buf.tobytes())
    os.replace(tmp, ply)


def _planes(a) -> bytes:
    """An array's bytes, each value's first bytes together, then their second: packs far smaller."""
    import numpy as np
    a = np.ascontiguousarray(a)
    return a.view(np.uint8).reshape(a.size, a.itemsize).T.tobytes()


def _unplanes(b: bytes, dtype: str, n: int):
    import numpy as np
    size = np.dtype(dtype).itemsize
    return np.frombuffer(b, np.uint8).reshape(size, n).T.copy().view(dtype).ravel()


def save(path: Path, cloud: Cloud) -> int:
    """Keep a cloud: its points in order of place (so that they pack), their photos' numbers, and weights to 1/255.
    About 11 bytes a point, where OpenMVS's PLY has 58. Returns the bytes written."""
    import numpy as np
    n = len(cloud)
    order = np.arange(0)
    if n:
        lo, hi = np.percentile(cloud.xyz, 1, axis=0), np.percentile(cloud.xyz, 99, axis=0)
        cell = np.clip((cloud.xyz - lo) / max(float((hi - lo).max()), 1e-30) * 512, 0, 511).astype(np.int64)
        order = np.lexsort((cell[:, 2], cell[:, 1], cell[:, 0]))
    c = cloud.take(order)
    parts = [("\n".join(c.names)).encode(), *(_planes(c.xyz[:, a].astype("<f4")) for a in range(3)), c.counts.astype(np.uint8).tobytes(),
             _planes(c.views.astype("<u2" if len(c.names) <= 65536 else "<u4")),
             np.clip(np.round(c.weights * 255), 0, 255).astype(np.uint8).tobytes()]
    packed = [zlib.compress(p, 6) for p in parts]
    tmp = path.with_name(path.name + ".partial")
    with open(tmp, "wb") as f:
        f.write(MAGIC)
        f.write(np.array([n, len(c.views), len(c.names), *(len(p) for p in packed)], "<u8").tobytes())
        for p in packed:
            f.write(p)
    os.replace(tmp, path)
    return path.stat().st_size


def load(path: Path) -> Cloud:
    """A cloud save() kept. ValueError if it isn't one."""
    import numpy as np
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"{path.name} isn't a kept dense cloud")
        n, m, k, *sizes = np.frombuffer(f.read(8 * 10), "<u8").astype(np.int64).tolist()
        parts = [zlib.decompress(f.read(s)) for s in sizes]
    names = parts[0].decode().split("\n") if k else []
    xyz = np.stack([_unplanes(parts[1 + a], "<f4", n) for a in range(3)], axis=1) if n else np.zeros((0, 3), np.float32)
    views = _unplanes(parts[5], "<u2" if k <= 65536 else "<u4", m).astype(np.uint32) if m else np.zeros(0, np.uint32)
    return Cloud(xyz, np.frombuffer(parts[4], np.uint8), views, np.frombuffer(parts[6], np.uint8).astype(np.float32) / 255, names)


def spacing(xyz, tree=None, sample: int = 20_000) -> float:
    """A cloud's median distance from a point to the next."""
    import numpy as np
    from scipy.spatial import cKDTree
    if len(xyz) < 2:
        return 0.0
    tree = tree or cKDTree(xyz)
    pick = np.random.default_rng(0).choice(len(xyz), min(sample, len(xyz)), replace=False)
    return float(np.median(tree.query(xyz[pick], k=2)[0][:, 1]))


def _lens(cam: dict) -> tuple[float, float, float, float, int, int]:
    """(fx, fy, cx, cy, width, height) of a camera as orientation.read_cameras() has it."""
    L = cam["lens"]
    p = L["params"]
    fx, fy, cx, cy = (p[0], p[1], p[2], p[3]) if L.get("model") == 1 else (p[0], p[0], p[1], p[2])
    return fx, fy, cx, cy, int(L["width"]), int(L["height"])


def seen_past(X, new: Cloud, cams: list[dict], fresh: set[str]) -> "np.ndarray":
    """Which of the points X at least PAST_LEAST of the photos named in fresh see past: each photo's own points of the
    new cloud are gathered into squares of CELL pixels, and it sees past a point whose square has some, the nearest of
    them and of the eight squares around over PAST of the point's depth behind it. (The nearest, and the squares
    around: by an edge they hold the near side of it too, and so see past nothing.)

    Args:
        cams: the new scene's cameras (orientation.read_cameras() of its undistorted model), each with its lens.
    """
    import numpy as np
    votes = np.zeros(len(X), np.int32)
    if not len(X) or not fresh:
        return votes >= PAST_LEAST
    number = {n: i for i, n in enumerate(new.names)}
    order = np.argsort(new.views, kind="stable")
    bounds = np.searchsorted(new.views[order], np.arange(len(new.names) + 1))
    point_of = np.repeat(np.arange(len(new)), new.counts.astype(np.int64))
    X = np.asarray(X, dtype=np.float64)
    for cam in cams:
        i = number.get(cam["name"])
        if i is None or cam["name"] not in fresh or "lens" not in cam:
            continue
        mine = point_of[order[bounds[i]:bounds[i + 1]]]
        if not len(mine):
            continue
        R, t = camalign.rotation(cam["q"]), np.asarray(cam["t"], dtype=float)
        fx, fy, cx, cy, w, h = _lens(cam)
        gw, gh = w // CELL + 1, h // CELL + 1

        def squares(P):
            p = P @ R.T + t
            z = p[:, 2]
            ok = z > 1e-9
            u, v = np.zeros(len(P)), np.zeros(len(P))
            u[ok], v[ok] = fx * p[ok, 0] / z[ok] + cx, fy * p[ok, 1] / z[ok] + cy
            ok &= (u >= 0) & (u < w) & (v >= 0) & (v < h)
            return (v // CELL).astype(np.int64) * gw + (u // CELL).astype(np.int64), z, ok

        cell, z, ok = squares(new.xyz[mine].astype(np.float64))
        nearest = np.full(gw * gh, np.inf)
        np.minimum.at(nearest, cell[ok], z[ok])
        pad = np.pad(nearest.reshape(gh, gw), 1, constant_values=np.inf)
        around = np.min([pad[dy:dy + gh, dx:dx + gw] for dy in range(3) for dx in range(3)], axis=0).ravel()
        cell, z, ok = squares(X)
        behind = np.zeros(len(X), bool)
        behind[ok] = np.isfinite(nearest[cell[ok]]) & (around[cell[ok]] > z[ok] * (1 + PAST))
        votes += behind
    return votes >= PAST_LEAST


def carry(new: Cloud, old: Cloud, T: dict | None = None, cams: list[dict] | None = None, radius: float | None = None,
          threads: int = 1) -> tuple[Cloud, dict]:
    """The points of the cloud before that the new one has none near, to add to it.

    Args:
        new: the cloud just made; old: the one kept with the mesh before.
        T: what takes old's world to new's (camalign.similarity() of their cameras); None where they're the same.
        cams: the new scene's cameras with their lenses, to leave out what its new photos see past (seen_past());
            None to carry those too.
        radius: how near a new point must be for an old one to be left; by default RADIUS times new's spacing.

    Returns:
        (the points carried, numbered by new's photos; {old, carried, gone (the new photos see past them), unseen
        (fused from photos the new scene hasn't VIEWS_LEAST of), radius, spacing}).
    """
    import numpy as np
    from scipy.spatial import cKDTree
    number = {n: i for i, n in enumerate(new.names)}
    to = np.array([number.get(n, -1) for n in old.names], dtype=np.int64)
    views = to[old.views.astype(np.int64)] if len(old.names) else np.zeros(0, np.int64)
    c = old.counts.astype(np.int64)
    point_of = np.repeat(np.arange(len(old)), c)
    left = np.bincount(point_of[views >= 0], minlength=len(old))
    report = {"old": len(old), "new": len(new), "carried": 0, "gone": 0, "unseen": int((left < VIEWS_LEAST).sum())}
    empty = Cloud(np.zeros((0, 3), np.float32), np.zeros(0, np.uint8), np.zeros(0, np.uint32), np.zeros(0, np.float32), list(new.names))
    if not len(old) or not len(new):
        return empty, report
    X = old.xyz.astype(np.float64)
    if T is not None:
        X = camalign.apply(T, X)
    tree = cKDTree(new.xyz)
    gap = spacing(new.xyz, tree)
    r = radius if radius is not None else RADIUS * gap
    report.update(radius=round(float(r), 6), spacing=round(gap, 6))
    near = np.zeros(len(old), bool)
    for lo in range(0, len(old), CHUNK):
        near[lo:lo + CHUNK] = np.isfinite(tree.query(X[lo:lo + CHUNK], distance_upper_bound=r, workers=threads)[0])
    keep = ~near & (left >= VIEWS_LEAST)
    if cams is not None and keep.any():
        idx = np.flatnonzero(keep)
        past = seen_past(X[idx], new, cams, set(new.names) - set(old.names))
        report["gone"] = int(past.sum())
        keep[idx[past]] = False
    idx = np.flatnonzero(keep)
    report["carried"] = len(idx)
    if not len(idx):
        return empty, report
    mask = keep[point_of] & (views >= 0)
    return Cloud(X[idx].astype(np.float32), left[idx].astype(np.uint8), views[mask].astype(np.uint32), old.weights[mask], list(new.names)), report


def merged(new: Cloud, more: Cloud) -> Cloud:
    """The new cloud with the points carried over to it."""
    import numpy as np
    return Cloud(np.concatenate([new.xyz, more.xyz]), np.concatenate([new.counts, more.counts]),
                 np.concatenate([new.views, more.views]), np.concatenate([new.weights, more.weights]), list(new.names))


def _binned(xyz, counts, lo, cell: float):
    """The cells of a grid (its corner at lo, each `cell` across) that hold points: (each one's three numbers packed
    into one, in order; how many points it holds; the sum of their counts, or None without counts). CHUNK points at a
    time, so a cloud of any size costs little more than its cells."""
    import numpy as np
    keys, ns, sums = [], [], []
    for at in range(0, len(xyz), CHUNK):
        ijk = np.floor((xyz[at:at + CHUNK].astype(np.float64) - lo) / cell).astype(np.int64)
        ok = ((ijk >= 0) & (ijk < SPAN)).all(axis=1)
        u, inv = np.unique((ijk[ok, 0] * SPAN + ijk[ok, 1]) * SPAN + ijk[ok, 2], return_inverse=True)
        keys.append(u)
        ns.append(np.bincount(inv, minlength=len(u)))
        if counts is not None:
            sums.append(np.bincount(inv, weights=np.asarray(counts[at:at + CHUNK])[ok], minlength=len(u)))
    if not keys:
        return np.zeros(0, np.int64), np.zeros(0, np.int64), None if counts is None else np.zeros(0)
    u, inv = np.unique(np.concatenate(keys), return_inverse=True)
    n = np.bincount(inv, weights=np.concatenate(ns), minlength=len(u)).astype(np.int64)
    return u, n, None if counts is None else np.bincount(inv, weights=np.concatenate(sums), minlength=len(u))


def spacing_by_cells(xyz) -> float:
    """A cloud's spacing, about as spacing() has it, from how many points share a cell of a grid: no tree of its
    points, which the server has no room for. 0 for a cloud too small to say."""
    import numpy as np
    if len(xyz) < 2 * DENSITY_LEAST:
        return 0.0
    some = xyz[np.random.default_rng(0).choice(len(xyz), min(1_000_000, len(xyz)), replace=False)]
    size = float((np.percentile(some, 99, axis=0) - np.percentile(some, 1, axis=0)).max())
    if not size > 0:
        return 0.0
    lo, cell = xyz.min(axis=0).astype(np.float64), size / DENSITY_CELLS
    for _ in range(8):
        _, n, _ = _binned(xyz, None, lo, cell)
        order = np.argsort(n)
        run = np.cumsum(n[order])
        median = int(n[order][np.searchsorted(run, run[-1] / 2)])      # of the cell the median point is in
        if median >= DENSITY_LEAST:
            break
        cell *= 2
    return DENSITY_NEAREST * cell / median ** 0.5


def support(xyz, counts) -> dict | None:
    """Where a cloud has points: the cells of a grid that hold some (SUPPORT_CELL of REACH times its spacing across,
    coarser for a cloud that would fill over SUPPORT_MOST), or None for a cloud too small to tell its spacing.

    Returns:
        {lo (the grid's corner), cell, reach, spacing, points, key (each cell's numbers packed into one, in order),
        n (the points in each), photos (how many each of them was fused from, on average)}
    """
    import numpy as np
    gap = spacing_by_cells(xyz)
    if not gap > 0:
        return None
    lo, reach = xyz.min(axis=0).astype(np.float64), REACH * gap
    cell = SUPPORT_CELL * reach
    while True:
        key, n, total = _binned(xyz, counts, lo, cell)
        if len(key) <= SUPPORT_MOST:
            break
        cell *= 1.5
    return {"lo": lo, "cell": float(cell), "reach": float(reach), "spacing": float(gap), "points": int(len(xyz)), "key": key, "n": n,
            "photos": total / np.maximum(n, 1)}


def save_support(path: Path, s: dict) -> int:
    """Keep a cloud's support: its cells' numbers, their points (to 65,535) and photos (to a tenth). Returns the bytes written."""
    import numpy as np
    key = s["key"]
    parts = [b"".join(_planes(((key >> shift) & (SPAN - 1)).astype("<u4")) for shift in (40, 20, 0)),
             _planes(np.minimum(s["n"], 65535).astype("<u2")), np.clip(np.round(s["photos"] * 10), 0, 255).astype(np.uint8).tobytes()]
    packed = [zlib.compress(p, 6) for p in parts]
    tmp = path.with_name(path.name + ".partial")
    with open(tmp, "wb") as f:
        f.write(SUPPORT_MAGIC)
        f.write(np.array([len(key), s["points"], *(len(p) for p in packed)], "<u8").tobytes())
        f.write(np.array([*s["lo"], s["cell"], s["reach"], s["spacing"]], "<f8").tobytes())
        for p in packed:
            f.write(p)
    os.replace(tmp, path)
    return path.stat().st_size


def load_support(path: Path) -> dict:
    """A support save_support() kept. ValueError if it isn't one."""
    import numpy as np
    with open(path, "rb") as f:
        if f.read(len(SUPPORT_MAGIC)) != SUPPORT_MAGIC:
            raise ValueError(f"{path.name} isn't a kept cloud's support")
        k, points, *sizes = np.frombuffer(f.read(8 * 5), "<u8").astype(np.int64).tolist()
        *lo, cell, reach, gap = np.frombuffer(f.read(8 * 6), "<f8").tolist()
        parts = [zlib.decompress(f.read(size)) for size in sizes]
    i, j, c = (_unplanes(parts[0][4 * k * a:4 * k * (a + 1)], "<u4", k).astype(np.int64) for a in range(3))
    return {"lo": np.array(lo), "cell": cell, "reach": reach, "spacing": gap, "points": points, "key": (i * SPAN + j) * SPAN + c,
            "n": _unplanes(parts[1], "<u2", k).astype(np.int64), "photos": np.frombuffer(parts[2], np.uint8) / 10}


def measured(s: dict, P, reach: float | None = None) -> "np.ndarray":
    """For each spot of P (m, 3), how many photos the cloud's points about it were fused from, on average; 0 where it
    has fewer than POINTS_LEAST there: surface nothing measured.

    Args:
        s: the cloud's support(), or load_support().
        reach: how near counts as about a spot, where that's further than the support's own reach (a spot on a coarse
            copy of the mesh is off the surface by up to the copy's coarseness). The cells are gathered into ones
            SUPPORT_CELL of it across, and a spot has its own cell's points and those of the 26 round it.
    """
    import numpy as np
    P = np.asarray(P, dtype=np.float64).reshape(-1, 3)
    cell = SUPPORT_CELL * max(s["reach"], reach or 0.0, s["cell"] / SUPPORT_CELL)
    key = s["key"]
    mid = (np.stack([key >> 40, (key >> 20) & (SPAN - 1), key & (SPAN - 1)], axis=1) + 0.5) * (s["cell"] / cell)
    ijk = np.floor(mid).astype(np.int64)
    u, inv = np.unique((ijk[:, 0] * SPAN + ijk[:, 1]) * SPAN + ijk[:, 2], return_inverse=True)
    n = np.bincount(inv, weights=s["n"], minlength=len(u))
    photos = np.bincount(inv, weights=s["n"] * s["photos"], minlength=len(u))
    at = np.floor((P - s["lo"]) / cell).astype(np.int64)
    points, total = np.zeros(len(P)), np.zeros(len(P))
    if not len(u):
        return total
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            for dk in (-1, 0, 1):
                q = at + (di, dj, dk)
                ok = ((q >= 0) & (q < SPAN)).all(axis=1)
                flat = (q[:, 0] * SPAN + q[:, 1]) * SPAN + q[:, 2]
                where = np.minimum(np.searchsorted(u, flat), len(u) - 1)
                ok &= u[where] == flat
                points[ok] += n[where[ok]]
                total[ok] += photos[where[ok]]
    return np.where(points >= POINTS_LEAST, total / np.maximum(points, 1), 0.0)


def load_points(path: Path) -> tuple["np.ndarray", "np.ndarray"]:
    """A kept cloud's points and how many photos each was fused from, without the photos themselves (most of load()'s
    memory). ValueError if it isn't one."""
    import numpy as np
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"{path.name} isn't a kept dense cloud")
        n, _, _, *sizes = np.frombuffer(f.read(8 * 10), "<u8").astype(np.int64).tolist()
        f.seek(sizes[0], 1)     # its photos' names
        xyz = np.empty((n, 3), np.float32)
        for a in range(3):
            xyz[:, a] = _unplanes(zlib.decompress(f.read(sizes[1 + a])), "<f4", n)
        return xyz, np.frombuffer(zlib.decompress(f.read(sizes[4])), np.uint8)


def points_in(path: Path) -> int:
    """How many points a kept cloud has, from its first bytes."""
    import numpy as np
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"{path.name} isn't a kept dense cloud")
        return int(np.frombuffer(f.read(8), "<u8")[0])
