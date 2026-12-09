"""How much of a mesh's shown surface the mesh made to replace it lacks.

A mesh made again with more photos should have what the one before had. Three of them didn't (Dec 2026, measured in
experiments/lostsurface): Vanishing Point Boulder lost three quarters of its surface to a placing that kept 2 of its 24
cameras, Johnny can't lead a sixth, TB1 small patches. compare() measures it for any two meshes that share cameras: the
two lined up by those (camalign.py), then by the surfaces themselves, and the older one's shown faces looked up in the
newer one's surface. server.run_reconstruct() leaves the mesh before current where it says too much is gone (worse()).

Made to run on the server beside everything else: a GLB is read through a memory map, a primitive and a million faces
at a time, so a mesh of 28M faces costs a few hundred MB for a moment, not its file several times over.
"""
from __future__ import annotations

import json
import struct
import time
from pathlib import Path

import camalign
import glbjson
import meshclean

FILE = "lost-surface.json"  # beside the newer mesh: what compare() found against the one before
TOLERANCE = 0.03    # of the older mesh's size: a face of it with none of the newer's surface this near is lost
LOST_MOST = 0.05    # the share of the older mesh's shown faces lost past which it stays the current one
OLD_SAMPLE, NEW_SAMPLE = 100_000, 1_500_000
CHUNK = 1_000_000   # faces looked at at once
ICP_ROUNDS, ICP_SAMPLE, ICP_KEEP, ICP_TARGET = 20, 30_000, 0.8, 200_000
ICP_SCALE = 1.1     # the most the surfaces' own fit may change the cameras' scale by, either way
SHOWN_SHARE = 0.5       # of a hidden piece's area that the mesh before showed, for it to be shown again
SHOW_NEAR = 1 / 3       # of the tolerance: how near the mesh before's shown surface that area has to be
SHOW_SAMPLE = 400_000   # of the hidden faces looked at for it, at most
SHOW_LEAST = 10         # of them a piece needs
ABSENT_MOST = 0.5       # over this share of the older surface nowhere near the newer, with cameras that agree: not lined up
RESIDUAL_MOST = 0.15    # shared cameras' centres missing each other by more of their spread than this aren't of one shape
RESIDUAL_SURE = 0.05    # and by more than this, with over half the surface found lost, the two may just not be lined up


class Unreadable(ValueError):
    """A mesh's geometry can't be read this way (its buffers aren't in its file's BIN chunk, or it isn't plain triangles)."""


class Surface:
    """A GLB's triangles, read through a memory map: its primitives in the order a cleanup's labels go by."""

    def __init__(self, path: Path):
        import numpy as np
        self.path = Path(path)
        with open(self.path, "rb") as f:
            magic, _, _ = struct.unpack("<III", f.read(12))
            if magic != 0x46546C67:
                raise Unreadable("not a GLB file")
            n, _ = struct.unpack("<II", f.read(8))
            j = glbjson.load(f, n)
            start = 20 + n + 8
        self.parts = []     # (positions (nv, 3) float32, triangles (nf, 3))
        if any(b.get("uri") for b in j.get("buffers", [])):     # some in its JSON (glbjson.py): read whole, if there's room
            try:
                j, bufs = meshclean._read_glb(self.path)
                for _, _, p in meshclean._primitives(j):
                    if p.get("mode", 4) != 4 or "indices" not in p:
                        raise Unreadable("only indexed triangles are supported")
                    self.parts.append((meshclean._accessor(j, bufs, p["attributes"]["POSITION"]),
                                       meshclean._accessor(j, bufs, p["indices"]).reshape(-1, 3)))
            except MemoryError as e:
                raise Unreadable(f"its buffers aren't all in its file's binary part, and it's too big to read whole ({e})") from e
        else:
            mm = np.memmap(self.path, dtype=np.uint8, mode="r")
            for _, _, p in meshclean._primitives(j):
                if p.get("mode", 4) != 4 or "indices" not in p:
                    raise Unreadable("only indexed triangles are supported")
                self.parts.append((self._accessor(j, mm, start, p["attributes"]["POSITION"]),
                                   self._accessor(j, mm, start, p["indices"]).reshape(-1, 3)))
        if not self.parts:
            raise Unreadable("no geometry")
        self.counts = np.array([len(I) for _, I in self.parts], dtype=np.int64)
        self.faces = int(self.counts.sum())

    @staticmethod
    def _accessor(j: dict, mm, start: int, i: int):
        import numpy as np
        a = j["accessors"][i]
        if "bufferView" not in a or a["componentType"] not in meshclean._DTYPES:
            raise Unreadable("compressed or unusual geometry isn't supported")
        v = j["bufferViews"][a["bufferView"]]
        dtype = np.dtype(meshclean._DTYPES[a["componentType"]])
        c = meshclean._COMPONENTS[a["type"]]
        if v.get("buffer", 0) != 0 or v.get("byteStride", dtype.itemsize * c) != dtype.itemsize * c:
            raise Unreadable("interleaved geometry, or in another buffer, isn't supported")
        data = np.frombuffer(mm, dtype, a["count"] * c, start + v.get("byteOffset", 0) + a.get("byteOffset", 0))
        return data.reshape(-1, c) if c > 1 else data

    def corners(self, faces) -> "np.ndarray":
        """The three corners (n, 3, 3) of these faces, numbered over every primitive."""
        import numpy as np
        faces = np.asarray(faces, dtype=np.int64)
        out = np.empty((len(faces), 3, 3))
        part = np.searchsorted(np.cumsum(self.counts), faces, side="right")
        first = np.concatenate([[0], np.cumsum(self.counts)[:-1]])
        for k, (P, I) in enumerate(self.parts):
            mine = np.flatnonzero(part == k)
            if len(mine):
                out[mine] = P[np.asarray(I[faces[mine] - first[k]], dtype=np.int64)]
        return out

    def areas(self) -> "np.ndarray":
        """Each face's area (float32), a CHUNK at a time."""
        import numpy as np
        out, at = np.empty(self.faces, dtype=np.float32), 0
        for P, I in self.parts:
            for lo in range(0, len(I), CHUNK):
                T = P[np.asarray(I[lo:lo + CHUNK], dtype=np.int64)].astype(np.float64)
                out[at:at + len(T)] = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
                at += len(T)
        return out


def hidden_faces(mesh_dir: Path, faces: int):
    """Which of a mesh's faces its cleanup hides (bool, per face), or None where it has no cleanup that says."""
    import numpy as np
    rec = meshclean.load(mesh_dir)
    if not rec or rec.get("deleted") or rec.get("faces") != faces or not (mesh_dir / meshclean.FACES_FILE).is_file():
        return None
    labels = meshclean._read_labels(mesh_dir, rec)
    if len(labels) != faces:
        return None
    return np.isin(labels, np.array(rec.get("removed") or [], dtype=labels.dtype))


def _centres(surface: Surface, among, n: int, rng) -> "np.ndarray":
    """The centres of n faces taken evenly from those numbered in among."""
    faces = among[rng.integers(0, len(among), n)] if len(among) else among
    return surface.corners(faces).mean(axis=1)


def _spread(surface: Surface, weight, n: int, rng) -> "np.ndarray":
    """n points spread evenly over the surface of the faces with weight (each face's area, 0 for one left out)."""
    import numpy as np
    total = np.cumsum(weight, dtype=np.float64)
    if not len(total) or total[-1] <= 0:
        return np.zeros((0, 3))
    faces = np.minimum(np.searchsorted(total, rng.random(n) * total[-1], side="right"), len(total) - 1)
    T = surface.corners(faces)
    u, v = rng.random(n), rng.random(n)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    return T[:, 0] + u[:, None] * (T[:, 1] - T[:, 0]) + v[:, None] * (T[:, 2] - T[:, 0])


def _icp(X, target, tol: float) -> tuple:
    """(s, R, t) that brings the points X nearer the surface points in target: each round fits the nearer ICP_KEEP of
    those within tol to what they're nearest. Kept only if it leaves them nearer than they were, and the scale within
    ICP_SCALE of what it was."""
    import numpy as np
    from scipy.spatial import cKDTree
    same = 1.0, np.eye(3), np.zeros(3)
    s, R, t = same
    first = None
    target = target[:ICP_TARGET]
    tree = cKDTree(target)
    for _ in range(ICP_ROUNDS):
        Y = s * (X @ R.T) + t
        d, i = tree.query(Y, distance_upper_bound=tol)
        ok = np.isfinite(d)
        if ok.sum() < 100:
            break
        if first is None:
            first = float(np.median(d[ok]))
        ok &= d <= np.quantile(d[ok], ICP_KEEP)
        s2, R2, t2 = camalign.umeyama(Y[ok], target[i[ok]])
        s, R, t = s2 * s, R2 @ R, s2 * (R2 @ t) + t2
        if not (np.isfinite(s) and 1 / ICP_SCALE <= s <= ICP_SCALE and np.isfinite(t).all()):
            return same
    if first is None:
        return same
    d, _ = tree.query(s * (X @ R.T) + t, distance_upper_bound=tol)
    ok = np.isfinite(d)
    if ok.sum() < 100 or float(np.median(d[ok])) > first:
        return same
    return s, R, t


def _shown_before(b: Surface, new: Path, hid_b, area, X, near: float, rng) -> list[int]:
    """The pieces new's rule hid that are surface the mesh before showed: SHOWN_SHARE or more of a piece's area (by a
    sample of its faces' middles) within `near` of X, the older mesh's shown surface in new's world. Only pieces hidden by
    the rule: one an editor hid by hand stays hidden."""
    import numpy as np
    from scipy.spatial import cKDTree
    rec = meshclean.load(new) or {}
    ruled = np.array(sorted(set(rec.get("removed") or []) & set(rec.get("automatic") or [])), dtype=np.int64)
    if not len(ruled):
        return []
    labels = meshclean._read_labels(new, rec)
    faces = np.flatnonzero(hid_b & np.isin(labels, ruled))
    if not len(faces):
        return []
    if len(faces) > SHOW_SAMPLE:
        faces = np.sort(rng.choice(faces, SHOW_SAMPLE, replace=False))
    C = b.corners(faces).mean(axis=1)
    hit = cKDTree(X).query(C, distance_upper_bound=near)[0] <= near
    piece, w = labels[faces].astype(np.int64), area[faces]
    n = int(piece.max()) + 1
    of, on, seen = np.bincount(piece, weights=w, minlength=n), np.bincount(piece, weights=w * hit, minlength=n), np.bincount(piece, minlength=n)
    return [int(i) for i in np.flatnonzero((seen >= SHOW_LEAST) & (on >= SHOWN_SHARE * np.maximum(of, 1e-300)) & (of > 0))]


def compare(old: Path, new: Path, tolerance: float = TOLERANCE, seed: int = 0, show: bool = False) -> dict:
    """What of the mesh in old's shown surface the mesh in new lacks.

    Args:
        old, new: the meshes' folders (mesh.glb, cameras.json, and their cleanups where they have them).
        tolerance: how near the newer surface has to be, as a share of the larger mesh's size (its faces' 5th to
            95th percentile box, corner to corner).
        show: also find the pieces new's cleanup rule hides that are surface old showed ("show": their ids,
            _shown_before()), and count them as shown: the caller is to show them (meshclean.set_removed()).

    Returns:
        {lost: the share of old's shown faces with none of new's shown surface within the tolerance (of all its
        surface, where new has no cleanup yet: "against" says which), absent: the share with none of new's surface at
        all, shown or hidden (so lost - absent is in new but hidden), shared, agree, residual (camalign.similarity()),
        scale, size, faces_old, faces_new, seconds}; or {"unknown": why} where it can't be told.
    """
    import numpy as np
    from scipy.spatial import cKDTree
    began, rng = time.time(), np.random.default_rng(seed)
    try:
        T = camalign.similarity(camalign.cameras(old), camalign.cameras(new))
    except (OSError, ValueError, KeyError) as e:
        return {"unknown": f"their cameras can't be read ({type(e).__name__}: {e})"}
    if T is None:
        return {"unknown": f"they share fewer than {camalign.LEAST} cameras that agree, so can't be lined up"}
    if T["residual"] is None or T["residual"] > RESIDUAL_MOST:
        return {"unknown": f"the {T['shared']} cameras they share aren't placed alike in the two (their centres miss by "
                           f"{T['residual']:.0%} of their spread), so they can't be lined up", "shared": T["shared"]}
    try:
        a, b = Surface(meshclean.mesh_file(old) or old / meshclean.MESH_FILE), Surface(meshclean.mesh_file(new) or new / meshclean.MESH_FILE)
    except (OSError, Unreadable, ValueError, KeyError) as e:
        return {"unknown": f"a mesh can't be read ({type(e).__name__}: {e})"}
    hid_a, hid_b = hidden_faces(old, a.faces), hidden_faces(new, b.faces)
    shown_a = np.flatnonzero(~hid_a) if hid_a is not None else np.arange(a.faces)
    if not len(shown_a) or not b.faces:
        return {"unknown": "a mesh has no faces shown"}
    X = camalign.apply(T, _centres(a, shown_a, OLD_SAMPLE, rng))
    box = lambda Y: float(np.linalg.norm(np.percentile(Y, 95, axis=0) - np.percentile(Y, 5, axis=0)))  # noqa: E731
    # the larger of the two, so that a mesh cropped to a sliver (Swing Dance Boulder's, Nov 2026) isn't held to its own size
    size = max(box(X), box(_centres(b, np.arange(b.faces), OLD_SAMPLE, rng)))
    if not size > 0:
        return {"unknown": "the meshes have no size"}
    tol = tolerance * size
    area = b.areas()
    every = _spread(b, area, NEW_SAMPLE, rng)
    tree = cKDTree(every)
    s, R, t = _icp(X[:ICP_SAMPLE], every, 2 * tol)
    X = s * (X @ R.T) + t
    absent = ~(tree.query(X, distance_upper_bound=tol)[0] <= tol)
    if absent.mean() > ABSENT_MOST:
        # the same cameras see the same rock: an older mesh turned or levelled after its cameras were written down (many of
        # Nov 2026's) isn't where they say, and nothing can be told from it
        return {"unknown": f"with the {T['agree']} cameras they share placed alike, {absent.mean():.0%} of the older surface is "
                           "nowhere near the newer: the older mesh may not be where its cameras' record says", "shared": T["shared"]}
    out = {"shared": T["shared"], "agree": T["agree"], "residual": T["residual"], "scale": round(T["s"] * s, 6),
           "tolerance": tolerance, "size": round(size, 5), "faces_old": int(len(shown_a)), "faces_new": b.faces,
           "absent": round(float(absent.mean()), 5), "against": "all"}
    lost = absent
    if hid_b is not None and hid_b.any():
        del tree, every
        if show and absent.mean() < 1:
            back = _shown_before(b, new, hid_b, area, X, SHOW_NEAR * tol, rng)
            if back:
                rec = meshclean.load(new)
                hid_b = hid_b & ~np.isin(meshclean._read_labels(new, rec), np.array(back, dtype=np.int64))
                out["show"] = back
        shown = _spread(b, np.where(hid_b, 0, area), NEW_SAMPLE, rng)
        if not len(shown):
            return {"unknown": "the newer mesh has no faces shown"}
        lost = ~(cKDTree(shown).query(X, distance_upper_bound=tol)[0] <= tol)
        out.update(against="shown", faces_new=int((~hid_b).sum()))
    elif hid_b is not None:
        out["against"] = "shown"
    if T["residual"] > RESIDUAL_SURE and lost.mean() > 0.5:
        return {"unknown": f"the {T['shared']} cameras they share are placed {T['residual']:.0%} of their spread apart in the "
                           "two, and most of the older surface isn't near the newer: they may not be lined up", "shared": T["shared"]}
    return {**out, "lost": round(float(lost.mean()), 5), "seconds": round(time.time() - began, 1)}


def worse(found: dict | None, most: float = LOST_MOST) -> bool:
    """Whether compare() found the newer mesh to lack too much of the older one for it to take over."""
    return bool(found) and found.get("lost") is not None and found["lost"] > most


def save(mesh_dir: Path, found: dict, before: str) -> None:
    (mesh_dir / FILE).write_text(json.dumps({**found, "before": before, "at": time.time()}))


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((mesh_dir / FILE).read_text())
    except (OSError, ValueError):
        return None
