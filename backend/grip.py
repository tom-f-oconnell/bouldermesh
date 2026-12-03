"""What a hand gets from a patch of surface: for each way of pulling on it, how much of it holds that pull, how much
of a finger, a hand's fingers or a palm fits there, and where.

It's made the same way from a hold on a boulder's mesh and from a gym hold's model on a wall (`backend/holdlib.py`),
so the two can be compared (`backend/replica.py`): a hold is like another when a hand gets the same from both, pulled
the same ways, whatever either looks like.

How it's worked out. The patch (PATCH_MM round a point) becomes samples a few millimetres apart, each with the way its
surface faces and the area it stands for. A sample counts only where a finger can get to it: a ball of FINGER_MM
resting on it touches nothing else, or it's within a fingertip of one that does (so a thin edge under a wall counts,
and the inside of a slot too narrow for a finger doesn't, past its rim). A sample holds a pull in direction d (the way
the hand pulls the hold) if its surface faces against d to within FRICTION_DEG, less the further off it is. Then for
each of 162 directions and each of four sizes (SCALES_MM: a fingertip's pad, a finger, four fingers, a palm), the
record keeps the most of a disc of that size that holds the pull, anywhere in the patch: 1 for a ledge bigger than
the disc, 0.7 for a strip 8 mm deep under a fingertip, 0.1 for the same under a palm. A pocket and an edge of one
depth differ at the sizes wider than the pocket. Pulls two opposite ways held by faces a hand's span apart, on a part
that stands out, are a pinch.

Directions are in a frame of the patch's own: x to the right (facing the surface), y up, z out. A record turned
(turned()) is the record of the surface turned, so a gym hold's is made once and read at any turn on any wall.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

VERSION = 2
FRICTION_DEG = 40.0             # a surface holds pulls within this of square on to it (a chalked hand on rock or plastic)
FINGER_MM = 9.0                 # the ball that must be able to rest on a sample: a finger's radius, with SLACK off it
REACH_MM = 8.0                  # and how far past where it rests a fingertip's pad still gets
SCALES_MM = (7.0, 14.0, 28.0, 50.0)     # discs: a fingertip's pad, a finger's two joints, four fingers' pads, a palm
PATCH_MM = 120.0                # the patch is this far round its middle: where a hand may be, not only where it was seen
MARGIN_MM = 15.0                # surface this much further out still gets in a finger's way
SPACING_MM = 2.5                # samples are about this far apart
SAMPLES_MAX = 16000             # more than this and they're made further apart
PINCH_MM = (10.0, 20.0, 70.0, 95.0)     # opposite faces can be pinched from the first of these apart to the last, best between the middle two
FINGER_WIDE_MM = 20.0           # a finger's width, for saying how many fit
PAD_MM = 6.0                    # a fingertip's pad takes the surface under it as one: which way a sample faces is the mean over this far
PAD_DEG = 60.0                  # of the samples facing within this of it (so not round a sharp edge)
COARSE_MM = (0.0, 5.0, 10.0, 20.0)      # a library hold's record is also made as meshes with triangles this long would have it
GUESS_MM = 20.0                 # a triangle longer than this (a finger's width), and GUESS_TIMES the mesh's own there,
GUESS_TIMES = 4.0               # is where a mesher bridged what no photo saw: its guess, not surface
GUESS_SAY = 0.25                # a record with this share of its surface guessed says so,
GUESS_MOST = 0.5                # and one with this much says nothing else


def _np():
    import numpy as np
    return np


# ------------------------------------------------------------------------------------------------------ directions
_SPHERES: dict = {}


def _sphere(level: int):
    """The corners of an icosahedron divided `level` times, as unit vectors: 42 at 1, 162 at 2. Each has its opposite
    among them, and so do the six ways along the axes."""
    if level not in _SPHERES:
        np = _np()
        t = (1 + math.sqrt(5)) / 2
        V = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
             (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
        F = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
             (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
             (8, 6, 7), (9, 8, 1)]
        V = np.array(V, float)
        V /= np.linalg.norm(V, axis=1)[:, None]
        F = np.array(F)
        for _ in range(level):
            mid = lambda a, b: (V[a] + V[b]) / np.linalg.norm(V[a] + V[b], axis=1)[:, None]  # noqa: E731
            a, b, c = F[:, 0], F[:, 1], F[:, 2]
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            n, k = len(V), len(F)
            V = np.vstack([V, ab, bc, ca])
            iab, ibc, ica = n + np.arange(k), n + k + np.arange(k), n + 2 * k + np.arange(k)
            F = np.vstack([np.c_[a, iab, ica], np.c_[b, ibc, iab], np.c_[c, ica, ibc], np.c_[iab, ibc, ica]])
            _, first, inv = np.unique(np.round(V, 6) + 0.0, axis=0, return_index=True, return_inverse=True)
            V, F = V[first], inv.ravel()[F]
        order = np.lexsort((np.round(V[:, 0], 6), np.round(V[:, 1], 6), np.round(V[:, 2], 6)))
        got = np.ascontiguousarray(V[order])
        got.setflags(write=False)
        back = np.empty(len(order), np.int64)
        back[order] = np.arange(len(order))
        _SPHERES[level] = got
        _SPHERES[level, "faces"] = back[F]
    return _SPHERES[level]


def directions():
    """The record's directions of pull: 162 unit vectors [162, 3], in an order that never changes (records on disk
    are in it)."""
    return _sphere(2)


_OPP = None


def opposite():
    """For each direction, the index of the one pointing the other way."""
    global _OPP
    if _OPP is None:
        np = _np()
        D = directions()
        _OPP = np.argmax(D @ -D.T, axis=1)
    return _OPP


# --------------------------------------------------------------------------------------------------------- samples
def samples(V, F, spacing: float = SPACING_MM, within: float | None = None):
    """A mesh as samples about `spacing` apart: (positions [k, 3], unit normals [k, 3], areas [k]), in V's units;
    with `within`, only what's that near the origin.

    Every triangle's area is counted exactly once. One longer than `spacing` is cut into equal smaller ones first;
    then those in one cell of a grid of `spacing` that face nearest the same one of 42 directions are one sample (in
    the middle of their area, facing their mean way), so the two faces at a sharp edge stay apart, and the two sides
    of a thin flake.
    """
    np = _np()
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if not len(F):
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    cross = np.cross(b - a, c - a)
    area = 0.5 * np.linalg.norm(cross, axis=1)
    ok = area > 0
    a, b, c, cross, area = a[ok], b[ok], c[ok], cross[ok], area[ok]
    normal = cross / (2 * area)[:, None]
    longest = np.sqrt(np.maximum(np.maximum(((b - a) ** 2).sum(1), ((c - b) ** 2).sum(1)), ((a - c) ** 2).sum(1)))
    cuts = np.clip(np.ceil(longest / spacing), 1, 4096).astype(int)
    P, N, A = [np.zeros((0, 3))], [np.zeros((0, 3))], [np.zeros(0)]
    for n in np.unique(cuts):
        # the middles of the n*n small triangles, as shares of the corners
        i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        up, down = i + j < n, i + j < n - 1
        st = np.vstack([np.c_[3 * i[up] + 1, 3 * j[up] + 1], np.c_[3 * i[down] + 2, 3 * j[down] + 2]]) / (3 * n)
        s, t = st[:, 0][None, :, None], st[:, 1][None, :, None]
        which = np.flatnonzero(cuts == n)
        some = max(1, 2_000_000 // len(st))
        for k in range(0, len(which), some):
            m = which[k:k + some]
            pts = (a[m][:, None, :] * (1 - s - t) + b[m][:, None, :] * s + c[m][:, None, :] * t).reshape(-1, 3)
            keep = slice(None) if within is None else (pts ** 2).sum(1) <= within * within
            P.append(pts[keep])
            N.append(np.repeat(normal[m], len(st), axis=0)[keep])
            A.append(np.repeat(area[m] / len(st), len(st))[keep])
    P, N, A = np.vstack(P), np.vstack(N), np.concatenate(A)
    if not len(P):
        return P, N, A
    cell = np.floor((P - P.min(0)) / spacing).astype(np.int64)
    span = cell.max(0) + 1
    code = ((cell[:, 0] * span[1] + cell[:, 1]) * span[2] + cell[:, 2]) * 64 + np.argmax(N @ _sphere(1).T, axis=1)
    _, inv = np.unique(code, return_inverse=True)
    inv = inv.ravel()
    k = inv.max() + 1
    area_sum = np.bincount(inv, A, k)
    pos = np.stack([np.bincount(inv, A * P[:, i], k) for i in range(3)], 1) / area_sum[:, None]
    nor = np.stack([np.bincount(inv, A * N[:, i], k) for i in range(3)], 1)
    nor /= np.maximum(np.linalg.norm(nor, axis=1), 1e-12)[:, None]
    return pos, nor, area_sum


def _pairs(A, B, r: float):
    """Every (i, j, distance) with A[i] within r of B[j], by a grid of cells r across."""
    np = _np()
    A, B = np.asarray(A, np.float64), np.asarray(B, np.float64)
    if not len(A) or not len(B):
        return np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0)
    low = np.minimum(A.min(0), B.min(0))
    ca, cb = np.floor((A - low) / r).astype(np.int64) + 1, np.floor((B - low) / r).astype(np.int64) + 1
    span = np.maximum(ca.max(0), cb.max(0)) + 2
    code = lambda c: (c[:, 0] * span[1] + c[:, 1]) * span[2] + c[:, 2]  # noqa: E731
    kb = code(cb)
    order = np.argsort(kb, kind="stable")
    kb = kb[order]
    I, J, Dn = [], [], []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                there = code(ca + [dx, dy, dz])
                lo, hi = np.searchsorted(kb, there, "left"), np.searchsorted(kb, there, "right")
                n = hi - lo
                total = int(n.sum())
                if not total:
                    continue
                i = np.repeat(np.arange(len(A)), n)
                j = order[np.repeat(lo, n) + np.arange(total) - np.repeat(np.cumsum(n) - n, n)]
                d = np.sqrt(((A[i] - B[j]) ** 2).sum(1))
                keep = d <= r
                I.append(i[keep])
                J.append(j[keep])
                Dn.append(d[keep])
    if not I:
        return np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0)
    return np.concatenate(I), np.concatenate(J), np.concatenate(Dn)


def reachable(P, N, spacing: float = SPACING_MM, finger: float = FINGER_MM, reach: float = REACH_MM):
    """Which samples a finger can get to (bool [k]): a ball of `finger` resting on it is clear of every other sample
    (by `finger` less the samples' own roughness), or it's within `reach` of one where that's so."""
    np = _np()
    k = len(P)
    need = finger - max(1.1 * spacing, 0.25 * finger)
    i, _, _ = _pairs(P + finger * N, P, need)
    clear = np.ones(k, bool)
    clear[i] = False
    if not clear.any() or reach <= 0:
        return clear
    out = clear.copy()
    rest = np.flatnonzero(~clear)
    i, _, _ = _pairs(P[rest], P[clear], reach)
    out[rest[i]] = True
    return out


def _thinned(P, cell: float):
    """Middles of the cells of a grid of `cell` that hold any of P: fewer points, as evenly spread."""
    np = _np()
    c = np.floor((P - P.min(0)) / cell).astype(np.int64)
    span = c.max(0) + 1
    _, inv = np.unique((c[:, 0] * span[1] + c[:, 1]) * span[2] + c[:, 2], return_inverse=True)
    inv = inv.ravel()
    n = np.bincount(inv)
    return np.stack([np.bincount(inv, P[:, i]) for i in range(3)], 1) / n[:, None]


# ---------------------------------------------------------------------------------------------------------- record
def measure(P, N, A, spacing: float = SPACING_MM, inside=None, friction_deg: float = FRICTION_DEG, out=None) -> dict:
    """The record of samples already in the patch's frame, in millimetres, its middle at the origin.

    Args:
        P, N, A: samples() of the surface (all that may get in a finger's way).
        inside: which of them are the patch itself (bool [k]; None for all): only those hold anything.
        out: the way the wall the patch is on faces (the mean way the patch does, unless given).

    Returns:
        {"fit": float32 [162, 4]: for each direction of pull and each of SCALES_MM, the most of a disc that size
        that holds it, 0..1; "pinch": float32 [162]: as fit at a finger's size for pulls both ways along this
        direction, where the faces holding them can be pinched; "at": float32 [162, 3]: where a finger's disc
        holds each pull best (mm); "depth", "width": float32 [162]: the extent (mm, at most a palm's) of what holds
        each pull round there, across and along; "face": float32 [162, 3]: which way that surface faces, a unit
        vector (zero where nothing holds the pull); "out": float32 [3]: the way the wall faces; "samples": how many,
        "area_mm2": of the patch}. The wall itself is in "fit": a bare one holds every pull into it (bare()).
    """
    np = _np()
    D = directions()
    nd, k = len(D), len(P)
    rec = {"fit": np.zeros((nd, len(SCALES_MM)), np.float32), "pinch": np.zeros(nd, np.float32),
           "at": np.zeros((nd, 3), np.float32), "depth": np.zeros(nd, np.float32), "width": np.zeros(nd, np.float32),
           "face": np.zeros((nd, 3), np.float32), "out": np.array([0, 0, 1], np.float32), "samples": int(k), "area_mm2": 0.0}
    if out is not None:
        rec["out"] = (np.asarray(out, float) / np.linalg.norm(out)).astype(np.float32)
    if k < 4:
        return rec
    P, N, A = np.asarray(P, np.float64), np.asarray(N, np.float64), np.asarray(A, np.float64)
    ok = reachable(P, N, spacing)
    i, j, _ = _pairs(P, P, PAD_MM)                  # a mesh's roughness under a fingertip isn't the hold's shape
    same = (N[i] * N[j]).sum(1) >= math.cos(math.radians(PAD_DEG))
    i, j = i[same], j[same]
    N = np.stack([np.bincount(i, A[j] * N[j, c], k) for c in range(3)], 1)
    N /= np.maximum(np.linalg.norm(N, axis=1), 1e-12)[:, None]
    mine = np.ones(k, bool) if inside is None else np.asarray(inside, bool)
    ok &= mine
    rec["area_mm2"] = float(A[mine].sum())
    if out is None and mine.any():
        mean = (A[mine, None] * N[mine]).sum(0)
        if np.linalg.norm(mean) > 0:
            rec["out"] = (mean / np.linalg.norm(mean)).astype(np.float32)
    P, N, A = P[ok], N[ok], A[ok]
    if len(P) < 4:
        return rec
    cone = math.radians(friction_deg)
    off = np.arccos(np.clip(-(N @ D.T), -1, 1))
    holds = np.where(off < cone, np.cos(off * (math.pi / 2 / cone)) ** 2, 0) * A[:, None]    # [k, 162]: the area of each that holds each pull
    most = max(1, int((holds > 0).sum(1).max()))
    which = np.argpartition(-holds, min(most, nd - 1), axis=1)[:, :most]       # each sample's pulls, the rest of its row being 0
    much = np.take_along_axis(holds, which, 1)
    soft = spacing / 2
    for si, rho in enumerate(SCALES_MM):
        C = _thinned(P, rho / 2.5) if rho / 2.5 > spacing else P
        M = np.zeros(len(C) * nd)
        ci, pj, dist = _pairs(C, P, rho + soft)
        for i in range(0, len(ci), 200000):
            part = slice(i, i + 200000)
            w = np.clip((rho + soft - dist[part]) / (2 * soft), 0, 1)
            M += np.bincount((ci[part, None] * nd + which[pj[part]]).ravel(), (w[:, None] * much[pj[part]]).ravel(), len(M))
        M = M.reshape(len(C), nd)
        where = M.argmax(0)
        best = M[where, np.arange(nd)]
        rec["fit"][:, si] = np.minimum(best / (math.pi * rho * rho), 1)
        if si == 1:
            rec["at"] = C[where].astype(np.float32)
            rec["at"][best <= 0] = 0
    # what holds each pull round where a finger does best: its extent and which way it faces
    palm = SCALES_MM[-1]
    for di in np.flatnonzero(rec["fit"][:, 1] > 0.02):
        near = ((P - rec["at"][di]) ** 2).sum(1) <= palm * palm
        w = holds[near, di]
        if w.sum() <= 0:
            continue
        Q = P[near]
        mid = (w[:, None] * Q).sum(0) / w.sum()
        n = (w[:, None] * N[near]).sum(0)
        n /= max(np.linalg.norm(n), 1e-12)
        R = Q - mid
        R = R - (R @ n)[:, None] * n
        vals = np.linalg.eigvalsh((w[:, None] * R).T @ R / w.sum())
        rec["depth"][di] = math.sqrt(12 * max(vals[1], 0))
        rec["width"][di] = math.sqrt(12 * max(vals[2], 0))
        rec["face"][di] = n
    opp = opposite()
    apart = ((rec["at"][opp] - rec["at"]) * D).sum(1)
    both = np.minimum(rec["fit"][:, 1], rec["fit"][opp, 1])
    a, b, c, d = PINCH_MM
    rec["pinch"] = (both * np.clip(np.minimum((apart - a) / (b - a), (d - apart) / (d - c)), 0, 1)).astype(np.float32)
    return rec


def frame_of(up, out):
    """A patch's frame as rows (x right, y up, z out) from which way is up and roughly which way the surface faces:
    z is `out` with its up-and-down part taken off, so y is exactly up.

    Raises:
        ValueError: `out` is straight up or down (a roof, or a ledge's top): give the way the wall round it faces.
    """
    np = _np()
    y = np.asarray(up, float) / np.linalg.norm(up)
    z = np.asarray(out, float) - np.dot(out, y) * y
    if np.linalg.norm(z) < 1e-6 * max(np.linalg.norm(out), 1e-12):
        raise ValueError("out is along up")
    z /= np.linalg.norm(z)
    return np.stack([np.cross(y, z), y, z])


def patch(V, F, centre, frame, mm_per_unit: float, radius_mm: float = PATCH_MM, wall: bool = False,
          spacing: float | None = None, blur_mm: float = 0.0, out=None, guess: bool = False) -> dict:
    """The record of a mesh round a point.

    Args:
        V, F: the mesh, in any units and frame.
        centre: the patch's middle, in the mesh's coordinates.
        frame: rows x (right), y (up), z (out) in the mesh's coordinates (frame_of()); for a hold's own model, the
            identity.
        mm_per_unit: millimetres to one of the mesh's units.
        wall: the mesh is a hold's model standing on the plane z = 0 of its frame, which isn't in it: the wall is put
            there, wherever the hold doesn't cover it.
        blur_mm: make the record of the surface as a mesh with triangles this long would have it (blurred()), to
            compare with one from such a mesh.
        out: the way the wall round the patch faces, in the mesh's coordinates (the frame's z for a hold's model; else
            the mean way the patch itself faces, unless given).
        guess: the mesh is from photos, so its much longer triangles (GUESS_MM, GUESS_TIMES) are where its mesher
            bridged what none of them saw. Not for a made shape, whose big flat faces are what it is.

    Returns:
        measure()'s, with "edge_mm" (the median edge of the mesh's triangles there: detail much finer than it isn't
        in the record), "guessed" (the share of the mesh's surface in the patch that's such bridging, 0..1; 0 unless
        `guess`), "spacing" and "v" (VERSION).
    """
    np = _np()
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    X = ((V - np.asarray(centre, float)) * mm_per_unit) @ np.asarray(frame, float).T
    reach = radius_mm + MARGIN_MM
    if len(F):                                      # the faces that reach into the patch, however big they are
        mid = X[F].mean(1)
        size = np.sqrt(((X[F] - mid[:, None]) ** 2).sum(2)).max(1)
        F = F[np.sqrt((mid ** 2).sum(1)) <= reach + size]
    edges = np.concatenate([np.linalg.norm(X[F[:, a]] - X[F[:, b]], axis=1) for a, b in ((0, 1), (1, 2), (2, 0))]) if len(F) else np.zeros(0)
    edge_mm = float(np.median(edges)) if len(edges) else 0.0
    given = spacing is not None
    spacing = spacing if given else max(SPACING_MM, blur_mm / 3)
    while True:
        P, N, A = samples(X, F, spacing, within=reach + spacing)
        own = float(A[(P ** 2).sum(1) <= radius_mm * radius_mm].sum())
        if wall:
            P, N, A = _on_wall(P, N, A, reach, spacing)
        keep = (P ** 2).sum(1) <= reach * reach
        P, N, A = P[keep], N[keep], A[keep]
        if given or len(P) <= SAMPLES_MAX:
            break
        spacing *= math.sqrt(len(P) / SAMPLES_MAX) * 1.05
    guessed = 0.0
    if guess and len(F) and own > 0:
        long = F[edges.reshape(3, -1).max(0) > max(GUESS_MM, GUESS_TIMES * edge_mm)]
        if len(long):
            Pg, _, Ag = samples(X, long, spacing, within=reach + spacing)
            guessed = min(1.0, float(Ag[(Pg ** 2).sum(1) <= radius_mm * radius_mm].sum()) / own)
    if blur_mm > 0 and len(P):
        P, N = blurred(P, N, A, blur_mm)
    out = [0.0, 0.0, 1.0] if wall and out is None else None if out is None else np.asarray(frame, float) @ np.asarray(out, float)
    got = measure(P, N, A, spacing, inside=(P ** 2).sum(1) <= radius_mm * radius_mm, out=out)
    got.update(edge_mm=max(edge_mm, blur_mm), guessed=guessed, spacing=float(spacing), v=VERSION)
    return got


def blurred(P, N, A, radius: float):
    """Samples as a coarser mesh would have them: each moved to the middle of the surface within `radius` of it, and
    facing the mean way that surface faces. Edges and corners are rounded by about that much, and what's smaller is
    smoothed away: (positions, normals)."""
    np = _np()
    i, j, _ = _pairs(P, P, radius)
    k = len(P)
    area = np.bincount(i, A[j], k)
    Pb = np.stack([np.bincount(i, A[j] * P[j, c], k) for c in range(3)], 1) / area[:, None]
    Nb = np.stack([np.bincount(i, A[j] * N[j, c], k) for c in range(3)], 1)
    return Pb, Nb / np.maximum(np.linalg.norm(Nb, axis=1), 1e-12)[:, None]


def _on_wall(P, N, A, reach: float, spacing: float):
    """Samples with the wall added: the plane z = 0, facing +z, out to `reach`, in every cell no sample stands over."""
    np = _np()
    n = int(math.ceil(reach / spacing))
    covered = np.zeros((2 * n + 3, 2 * n + 3), bool)
    if len(P):
        ij = np.floor(P[:, :2] / spacing).astype(np.int64) + n + 1
        ok = ((ij >= 0) & (ij < 2 * n + 3)).all(1)
        covered[ij[ok, 0], ij[ok, 1]] = True
    i, j = np.meshgrid(np.arange(-n, n + 1), np.arange(-n, n + 1), indexing="ij")
    x, y = (i + 0.5) * spacing, (j + 0.5) * spacing
    free = ~covered[i + n + 1, j + n + 1] & (x * x + y * y <= reach * reach)
    W = np.c_[x[free], y[free], np.zeros(int(free.sum()))]
    return (np.vstack([P, W]), np.vstack([N, np.tile([0.0, 0.0, 1.0], (len(W), 1))]),
            np.concatenate([A, np.full(len(W), spacing * spacing)]))


# ------------------------------------------------------------------------------------------------- turning, comparing
def turning(R):
    """How to read a record in another frame: (index [162, 3], weight [162, 3], nearest [162]).

    R takes the record's own frame to the new one (new = R @ own: its columns are the record's x, y and z in the new
    frame). A value for a direction of the new frame is the weighted mean of the record's at `index`, the corners of
    the triangle of directions it falls in (exact wherever the record changes evenly between them); "at" is read at
    `nearest` and then turned by R.
    """
    np = _np()
    D = directions()
    Q = D @ np.asarray(R, float)                    # each direction of the new frame, in the record's own
    if "inverse" not in _SPHERES:
        tri = _SPHERES[2, "faces"]
        _SPHERES["inverse"] = np.linalg.inv(np.transpose(D[tri], (0, 2, 1)))        # [320, 3, 3]
    tri = _SPHERES[2, "faces"]
    shares = np.einsum("tij,qj->qti", _SPHERES["inverse"], Q)       # of each triangle's corners: all above zero in the one it's in
    inside = shares.min(2).argmax(1)
    w = np.clip(shares[np.arange(len(D)), inside], 0, None)
    idx = tri[inside]
    return idx, (w / w.sum(1)[:, None]).astype(np.float32), np.argmax(Q @ D.T, axis=1)


def turned(rec: dict, R) -> dict:
    """A record as it is once its surface is turned by R (see turning()): the same hold on another wall, or turned
    on its bolt."""
    np = _np()
    R = np.asarray(R, float)
    idx, w, nearest = turning(R)
    out = dict(rec)
    out["fit"] = (rec["fit"][idx] * w[:, :, None]).sum(1)
    for key in ("pinch", "depth", "width"):
        out[key] = (rec[key][idx] * w).sum(1)
    for key in ("at", "face"):
        out[key] = (rec[key][nearest].astype(np.float64) @ R.T).astype(np.float32)
    out["out"] = (R @ rec["out"].astype(np.float64)).astype(np.float32)
    return out


def bare(out, friction_deg: float = FRICTION_DEG):
    """What a bare wall facing `out` holds of each direction of pull, 0..1 [162]: pulls into it, at every size."""
    np = _np()
    cone = math.radians(friction_deg)
    off = np.arccos(np.clip(-(directions() @ (np.asarray(out, float) / np.linalg.norm(out))), -1, 1))
    return np.where(off < cone, np.cos(off * (math.pi / 2 / cone)) ** 2, 0)


def vector(rec: dict):
    """A record's numbers to compare by: float32 [162, 5], fit at each size and pinch."""
    np = _np()
    return np.concatenate([rec["fit"], rec["pinch"][:, None]], 1).astype(np.float32)


CHANNELS = (0.2, 0.3, 0.25, 0.15, 0.1)      # what each of vector()'s columns counts for, on a mesh fine enough for all


def channels(edge_mm: float = 0.0):
    """What each of vector()'s columns counts for when one of the two surfaces has triangles `edge_mm` long: a size
    under about one and a half of them isn't in such a mesh, and counts for less, down to a fifth."""
    np = _np()
    c = np.array(CHANNELS, float)
    sizes = np.array(SCALES_MM + (SCALES_MM[1],))
    if edge_mm > 0:
        c = c * np.clip(sizes / (1.5 * edge_mm), 0.2, 1)
    return c / c.sum()


def pulls(kind: str = "hand", wall=(0.0, 0.0, 1.0), towards=None, spread_deg: float = 45.0):
    """How much each direction of pull counts when two records are compared, summing to 1.

    For a hand, every way counts alike except pressing into the wall (which faces `wall`, in the records' frame),
    which counts for little: the wall holds that, whatever is on it. A hold as good in a way nobody is seen to pull
    is still a different hold. With `towards` (the way this climb pulls on it, where that's known), pulls that way
    count for twice as much, falling off over `spread_deg`. For a foot, it's pushes down and a little into the wall
    that count, falling off over `spread_deg`, with a fifth shared by the rest.
    """
    np = _np()
    D = directions()
    wall = np.asarray(wall, float) / np.linalg.norm(wall)
    if kind == "foot":
        f = np.array([0.0, -1.0, 0.0]) - 0.15 * wall
        ang = np.degrees(np.arccos(np.clip(D @ (f / np.linalg.norm(f)), -1, 1)))
        w = np.exp(-0.5 * (ang / spread_deg) ** 2)
        return 0.2 / len(D) + 0.8 * w / w.sum()
    w = np.clip((D @ wall + 0.75) / 0.55, 0.15, 1)
    if towards is not None:
        t = np.asarray(towards, float)
        ang = np.degrees(np.arccos(np.clip(D @ (t / np.linalg.norm(t)), -1, 1)))
        w = w * (1 + np.exp(-0.5 * (ang / spread_deg) ** 2))
    return w / w.sum()


BODY = (0.0, -0.85, 0.5)        # where a climber's middle is from a hand hold, when nothing says: below and out


def differ(a, b, w=None, c=None) -> float:
    """How unlike two records (or their vector()s) are, 0 (the same) to 1: the root of the mean squared difference
    over directions (weighted by `w`, pulls(); evenly without) and columns (by `c`, channels())."""
    np = _np()
    a = vector(a) if isinstance(a, dict) else np.asarray(a)
    b = vector(b) if isinstance(b, dict) else np.asarray(b)
    w = np.full(len(a), 1 / len(a)) if w is None else np.asarray(w)
    c = channels() if c is None else np.asarray(c)
    return float(math.sqrt(max(0.0, ((a - b) ** 2 * w[:, None] * c[None, :]).sum())))


def beyond(rec: dict):
    """A record's fit less what the bare wall it's on would hold [162, 4]: what the hold adds to its wall."""
    np = _np()
    return np.clip(rec["fit"] - bare(rec["out"])[:, None], 0, 1)


def used(rec: dict, kind: str = "hand", towards=None) -> int:
    """The direction a record is best pulled in, by what it adds to its wall (beyond()): for a hand, leaning towards
    those nearer `towards` (BODY's way without: a hold good both for hanging under and for pressing down on is
    described as hung from) and away from pressing into the wall; for a foot, of those near straight down."""
    np = _np()
    D = directions()
    score = beyond(rec) @ np.array([0.2, 0.35, 0.3, 0.15])
    if kind == "foot":
        w = pulls("foot", rec["out"])
        return int(np.argmax(score * w / w.max()))
    w = pulls("hand", rec["out"])
    t = np.asarray(BODY if towards is None else towards, float)
    return int(np.argmax(score * (w / w.max()) * (0.75 + 0.25 * (D @ (t / np.linalg.norm(t))))))


def summary(rec: dict, kind: str = "hand", towards=None, pull_words: bool = True) -> dict:
    """A record in a climber's terms, for the pull it's best in (used()). Without pull_words, its text says nothing of
    which way it's pulled: for a gym's library hold, which is bolted on at any turn, that's the setter's to choose.

    Returns:
        {"pull": [x, y, z] the pull's direction (the frame's: down is -y), "way": words for it, "depth_mm", "width_mm",
        "fingers" (how many fit side by side, at most 8: two hands), "lean_deg" (how far the surface holding it faces
        back towards the wall's side, as gravity has it: above zero incut, below sloping, so an edge square to a wall
        that leans 20 degrees over slopes 20), "fit": [4] at SCALES_MM, beyond what the bare wall holds, "pinch": 0..1
        (the most, any way), "kind": a word for it, "guessed": the share of the surface that's a mesher's guess (patch()),
        "text": all of it as a phrase: nothing but that too little was seen, for one mostly guessed}.
    """
    np = _np()
    D = directions()
    di = used(rec, kind, towards)
    d = D[di]
    fit = [round(float(x), 3) for x in beyond(rec)[di]]
    depth, width = float(rec["depth"][di]), float(rec["width"][di])
    wall = rec["out"].astype(np.float64)
    lean = math.degrees(math.asin(max(-1.0, min(1.0, -float(rec["face"][di][2])))))     # back towards the wall's side: an incut
    fingers = max(0, min(8, int(round(width / FINGER_WIDE_MM))))
    pinch = float(rec["pinch"].max())
    ways = []
    if d[1] < -0.5:
        ways.append("down")
    elif d[1] > 0.5:
        ways.append("up (an undercling)")
    if abs(d[0]) > 0.5:
        ways.append("to the left" if d[0] < 0 else "to the right")
    if d @ wall > 0.6:
        ways.append("out")
    elif d @ wall < -0.6:
        ways.append("in")
    way = " and ".join(ways) or "down"
    if fit[1] < 0.15:
        what = "nothing to hold"
    elif pinch >= 0.6 and pinch > fit[2] + 0.15:
        what = "pinch"
    elif depth >= 25 and lean <= -20:
        what = "sloper"
    elif fit[2] >= 0.75 and depth >= 30:
        what = "jug" if lean >= 8 else "ledge"
    elif depth < 11 or fit[1] < 0.5:
        what = "crimp"
    elif fingers <= 2 and width < 50:
        what = "pocket" if fingers >= 1 else "crimp"
    else:
        what = "edge"
    slope = "flat" if abs(lean) < 4 else f"{abs(lean):.0f}° {'incut' if lean > 0 else 'sloping'}"
    text = what if what == "nothing to hold" else (
        f"{what}, {depth:.0f} mm deep, {width:.0f} mm wide ({fingers} finger{'' if fingers == 1 else 's'}), {slope}" + (f", pulled {way}" if pull_words else ""))
    guessed = float(rec.get("guessed") or 0.0)
    if guessed >= GUESS_MOST:
        text = "too little of it seen to say"
    elif guessed >= GUESS_SAY:
        text += f"; about {10 * round(10 * guessed):.0f}% of it not seen (a guess there)"
    return {"pull": [round(float(x), 3) for x in d], "way": way, "depth_mm": round(depth, 1), "width_mm": round(width, 1),
            "fingers": fingers, "lean_deg": round(lean, 1), "fit": fit, "pinch": round(pinch, 3), "kind": what,
            "guessed": round(guessed, 2), "text": text}


UP_SECOND = 0.8         # a hold whose best pull more than UP_APART_DEG round from its best holds this share as much has no
UP_APART_DEG = 60.0     # one edge or face to grab (a guess: no hold sorted by hand has been set against it)
UP_FLAT = 0.75          # pulls further out of the wall or into it than this (the share of them that's along z) say nothing of up
UP_WIDE_MM = 80.0       # and a pull counts less where less is held side by side than four fingers' width (an edge's ends hold side pulls)


def upright(rec: dict) -> float | None:
    """The turn about the wall's normal (degrees, anticlockwise seen from in front) that puts a hold's one edge, or
    the one face a hand grabs, at its top: its best pull (used()'s measure, with no way of holding it preferred, and
    less for a narrow hold: UP_WIDE_MM) made straight down. None if no pull along the wall stands out (a pinch, a hold with edges all round, or nothing to
    hold), or if what's best is pressing into the wall or pulling out from it."""
    np = _np()
    D = directions()
    w = pulls("hand", rec["out"])
    score = beyond(rec) @ np.array([0.2, 0.35, 0.3, 0.15]) * (w / w.max()) * np.sqrt(np.clip(np.asarray(rec["width"], float) / UP_WIDE_MM, 0, 1))
    along = np.abs(D[:, 2]) < UP_FLAT
    if not along.any() or float(score[along].max()) <= 0:
        return None
    i = int(np.argmax(np.where(along, score, -1.0)))
    if beyond(rec)[i][1] < 0.15:        # summary()'s "nothing to hold"
        return None
    ang = np.arctan2(D[:, 1], D[:, 0])
    off = lambda phi: np.abs((ang - phi + math.pi) % (2 * math.pi) - math.pi)  # noqa: E731
    phi = math.atan2(float(D[i, 1]), float(D[i, 0]))
    second = float(score[along & (off(phi) > math.radians(UP_APART_DEG))].max()) if (along & (off(phi) > math.radians(UP_APART_DEG))).any() else 0.0
    if second >= UP_SECOND * float(score[i]):
        return None
    # the directions are ~17 degrees apart: the way between those near the best that hold nearly as much
    near = along & (off(phi) < math.radians(35)) & (score >= 0.85 * score[i])
    phi = math.atan2(float((score[near] * np.sin(ang[near])).sum()), float((score[near] * np.cos(ang[near])).sum()))
    return round((math.degrees(-math.pi / 2 - phi) + 180) % 360 - 180, 1)


def spun(deg: float):
    """The turn of a frame about its z (anticlockwise seen from in front), as turned() takes it."""
    np = _np()
    t = math.radians(deg)
    return np.array([[math.cos(t), -math.sin(t), 0.0], [math.sin(t), math.cos(t), 0.0], [0.0, 0.0, 1.0]])


# ------------------------------------------------------------------------------------------------------------ files
KEYS = ("fit", "pinch", "at", "depth", "width", "face", "out")
NUMBERS = ("edge_mm", "spacing", "area_mm2", "samples", "guessed")


def save(path: Path, recs: dict, **more) -> None:
    """Keep records, {a name: record} (a library hold's are named by how coarse: COARSE_MM), with whatever else is
    named (what they were made from), as an .npz."""
    np = _np()
    out = {"v": VERSION, "names": np.array([str(k) for k in recs])}
    for name, rec in recs.items():
        for k in KEYS:
            out[f"{name}/{k}"] = rec[k]
        out[f"{name}/numbers"] = np.array([float(rec.get(k, 0)) for k in NUMBERS])
    tmp = Path(f"{path}.{threading.get_ident()}.partial.npz")      # two threads may measure one library at once
    np.savez_compressed(tmp, **out, **more)
    tmp.replace(path)


def load(path: Path) -> tuple[dict, dict] | None:
    """What save() kept: ({name: record}, what else was kept); None if there's none, or it's another version's."""
    np = _np()
    try:
        with np.load(path, allow_pickle=False) as z:
            if int(z["v"]) != VERSION:
                return None
            got = {k: z[k] for k in z.files}
    except (OSError, ValueError, KeyError):
        return None
    recs = {}
    for name in got.pop("names").tolist():
        rec = {k: got.pop(f"{name}/{k}") for k in KEYS}
        rec.update(zip(NUMBERS, (float(x) for x in got.pop(f"{name}/numbers"))), v=VERSION)
        rec["samples"] = int(rec["samples"])
        recs[name] = rec
    got.pop("v")
    return recs, got


def coarseness(edge_mm: float) -> float:
    """Which of COARSE_MM a mesh with triangles `edge_mm` long is nearest, by ratio."""
    return min(COARSE_MM, key=lambda c: abs(math.log(max(edge_mm, 1.0) / max(c, 2.5))))
