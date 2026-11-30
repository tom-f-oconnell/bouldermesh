"""Holds of known shape, as meshes: what `backend/grip.py` and `backend/replica.py` are tested on, where the answer is
known, and the stand-ins for a gym's library until it has one.

Each is in a hold's own frame, in millimetres: the wall is the plane z = 0, +z out of it, +y up, +x to the right
(facing the wall), and its triangles face outwards. None has a back, as a gym hold's model hasn't.
"""
from __future__ import annotations

import math


def _np():
    import numpy as np
    return np


def _quads(quads):
    """Triangles from four-cornered faces, each given anticlockwise seen from outside: (V, F)."""
    np = _np()
    V, F = [], []
    for q in quads:
        n = len(V)
        V += [list(p) for p in q]
        F += [[n, n + 1, n + 2], [n, n + 2, n + 3]]
    return np.array(V, float), np.array(F)


def _along_x(profile, width: float):
    """A shape whose section (in y, z) is `profile` all the way along x, closed at both ends. The profile goes round
    the solid clockwise seen from +x (up the wall side first), open along the wall."""
    np = _np()
    x0, x1 = -width / 2, width / 2
    quads = []
    for (ya, za), (yb, zb) in zip(profile[:-1], profile[1:]):
        quads.append([(x1, ya, za), (x0, ya, za), (x0, yb, zb), (x1, yb, zb)])
    V, F = _quads(quads)
    V, F = list(map(list, V)), list(map(list, F))
    mid = (sum(p[0] for p in profile) / len(profile), sum(p[1] for p in profile) / len(profile))
    for x, flip in ((x0, True), (x1, False)):                       # the ends, as fans round the section's middle
        n = len(V)
        V.append([x, mid[0], mid[1]])
        ring = profile + [profile[0]]
        for (ya, za), (yb, zb) in zip(ring[:-1], ring[1:]):
            k = len(V)
            V += [[x, ya, za], [x, yb, zb]]
            F.append([n, k + 1, k] if flip else [n, k, k + 1])
    return np.array(V, float), np.array(F)


def ledge(depth: float = 20, width: float = 100, lean_deg: float = 0, drop: float | None = None):
    """An edge to pull down on: its top `depth` from the wall to its lip, `width` along the wall, and leaning
    `lean_deg` towards the wall (an incut) or, below zero, away (sloping). Below the lip it runs back to the wall
    `drop` lower (twice the depth unless given), so its underside holds nothing."""
    drop = 2 * depth if drop is None else drop
    rise = depth * math.tan(math.radians(lean_deg))
    return _along_x([(-rise, 0.0), (0.0, depth), (-drop, 0.0)], width)


def jug(depth: float = 45, width: float = 120):
    """A deep incut edge: a ledge leaning 30 degrees in."""
    return ledge(depth, width, 30)


def block(width: float = 40, height: float = 120, depth: float = 40):
    """A box on the wall: with `width` under a hand's span and `height` long, a rail to pinch."""
    w, h, d = width / 2, height / 2, depth
    return _quads([
        [(-w, -h, d), (w, -h, d), (w, h, d), (-w, h, d)],           # front
        [(-w, h, 0), (-w, h, d), (w, h, d), (w, h, 0)],             # top
        [(-w, -h, 0), (w, -h, 0), (w, -h, d), (-w, -h, d)],         # bottom
        [(-w, -h, 0), (-w, -h, d), (-w, h, d), (-w, h, 0)],         # left
        [(w, -h, 0), (w, h, 0), (w, h, d), (w, -h, d)],             # right
    ])


def pocket(width: float = 40, height: float = 25, depth: float = 25, body: float = 160, thick: float | None = None):
    """A hole in the front of a flat body: `width` across, `height` up and down, `depth` in. The body's front is
    `body` square and stands `thick` off the wall (the pocket's depth and a little, unless given), and its sides run
    out to the wall at a slope too flat to hold anything."""
    np = _np()
    t = depth + 6 if thick is None else thick
    b, w, h = body / 2, width / 2, height / 2
    o = b + 1.3 * t
    quads = [
        [(-o, o, 0), (-b, b, t), (b, b, t), (o, o, 0)],             # the sides: top, bottom, left, right
        [(-o, -o, 0), (o, -o, 0), (b, -b, t), (-b, -b, t)],
        [(-o, -o, 0), (-b, -b, t), (-b, b, t), (-o, o, 0)],
        [(o, -o, 0), (o, o, 0), (b, b, t), (b, -b, t)],
        [(-b, -b, t), (b, -b, t), (b, -h, t), (-b, -h, t)],         # the front, round the hole
        [(-b, h, t), (b, h, t), (b, b, t), (-b, b, t)],
        [(-b, -h, t), (-w, -h, t), (-w, h, t), (-b, h, t)],
        [(w, -h, t), (b, -h, t), (b, h, t), (w, h, t)],
        [(-w, -h, t - depth), (w, -h, t - depth), (w, h, t - depth), (-w, h, t - depth)],       # its back
        [(-w, -h, t - depth), (-w, -h, t), (w, -h, t), (w, -h, t - depth)],                     # its floor, facing up
        [(-w, h, t - depth), (w, h, t - depth), (w, h, t), (-w, h, t)],                         # its roof
        [(-w, -h, t - depth), (-w, h, t - depth), (-w, h, t), (-w, -h, t)],                     # its left side
        [(w, -h, t - depth), (w, -h, t), (w, h, t), (w, h, t - depth)],                         # its right side
    ]
    return _quads(quads)


def dome(radius: float = 120, height: float = 50, steps: int = 24):
    """A sloper: the cap of a ball of `radius` standing `height` off the wall."""
    np = _np()
    top = math.acos(max(-1.0, min(1.0, 1 - height / radius)))
    V, F = [[0.0, 0.0, height]], []
    rings = max(4, steps // 2)
    for i in range(1, rings + 1):
        a = top * i / rings
        for j in range(steps):
            b = 2 * math.pi * j / steps
            V.append([radius * math.sin(a) * math.cos(b), radius * math.sin(a) * math.sin(b), radius * math.cos(a) - (radius - height)])
    for j in range(steps):
        F.append([0, 1 + j, 1 + (j + 1) % steps])
    for i in range(rings - 1):
        for j in range(steps):
            a, b = 1 + i * steps + j, 1 + i * steps + (j + 1) % steps
            F += [[a, a + steps, b + steps], [a, b + steps, b]]
    return np.array(V, float), np.array(F)


def turn(V, deg: float):
    """A shape turned on the wall, anticlockwise seen from in front."""
    np = _np()
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.asarray(V, float) @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]]).T


def spin(deg: float):
    """The matrix that turn() uses: a turn about +z."""
    np = _np()
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def tilt(deg: float):
    """The matrix that leans a wall's frame back over the climber by `deg` (an overhang; below zero a slab): a turn
    about x that takes the wall's +z (out) towards down."""
    np = _np()
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[1.0, 0, 0], [0, c, -s], [0, s, c]])


def on_wall(V, F, size: float = 400, cell: float = 0):
    """A hold's shape with a square of wall round it (`size` across, facing +z), as one mesh: what a boulder's mesh
    has round a hold. The wall isn't cut where the hold stands on it, which hides that part of it. With `cell`, the
    wall is in squares that size (so that rough() has corners to move)."""
    np = _np()
    n = max(1, int(round(size / cell))) if cell else 1
    step = size / n
    quads = [[(-size / 2 + i * step, -size / 2 + j * step, 0), (-size / 2 + (i + 1) * step, -size / 2 + j * step, 0),
              (-size / 2 + (i + 1) * step, -size / 2 + (j + 1) * step, 0), (-size / 2 + i * step, -size / 2 + (j + 1) * step, 0)]
             for i in range(n) for j in range(n)]
    Vw, Fw = _quads(quads)
    return np.vstack([np.asarray(V, float), Vw]), np.vstack([np.asarray(F), Fw + len(V)])


def finer(V, F, edge: float):
    """The same surface in triangles no longer than `edge`, with corners shared: as a meshed photo's would be."""
    np = _np()
    V, F = np.asarray(V, float), np.asarray(F)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    longest = np.sqrt(np.maximum(np.maximum(((b - a) ** 2).sum(1), ((c - b) ** 2).sum(1)), ((a - c) ** 2).sum(1)))
    cuts = np.clip(np.ceil(longest / edge), 1, 400).astype(int)
    P = []
    for n in np.unique(cuts):
        m = cuts == n
        i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        up, down = i + j < n, i + j < n - 1
        # each small triangle's corners, as steps along the two sides from the first corner
        st = np.vstack([np.stack([np.c_[i[up], j[up]], np.c_[i[up] + 1, j[up]], np.c_[i[up], j[up] + 1]], 1),
                        np.stack([np.c_[i[down] + 1, j[down]], np.c_[i[down] + 1, j[down] + 1], np.c_[i[down], j[down] + 1]], 1)]) / n
        s_, t_ = st[None, :, :, 0, None], st[None, :, :, 1, None]
        P.append((a[m][:, None, None, :] + (b[m] - a[m])[:, None, None, :] * s_ + (c[m] - a[m])[:, None, None, :] * t_).reshape(-1, 3))
    P = np.vstack(P)
    uniq, inv = np.unique(np.round(P, 4), axis=0, return_inverse=True)
    return uniq, inv.ravel().reshape(-1, 3)


def rough(V, sd: float, seed: int = 0):
    """Corners moved at random by about `sd` each way: a mesh's noise."""
    np = _np()
    return np.asarray(V, float) + np.random.default_rng(seed).normal(0, sd, np.shape(V))


def coarse(V, F, cell: float, reach: float = 200):
    """A hold on its wall as a coarse mesh of photos taken from in front might have it: a grid of squares `cell`
    across over the wall out to `reach`, each corner as far out as the hold's outermost surface is on average within
    half a cell of it. Nothing under a lip is left, and edges are rounded by about a cell: (V, F). A stand-in, for
    tests: what a real coarse mesh does to a hold hasn't been measured."""
    np = _np()
    import grip
    P, _, _ = grip.samples(V, F, min(cell / 3, grip.SPACING_MM))
    n = int(math.ceil(reach / cell)) + 1
    H, W = np.zeros((2 * n + 1, 2 * n + 1)), np.zeros((2 * n + 1, 2 * n + 1))
    if len(P):
        fine = cell / 3
        key = np.floor(P[:, :2] / fine).astype(np.int64)
        order = np.lexsort((P[:, 2], key[:, 1], key[:, 0]))
        key, P = key[order], P[order]
        Q = P[np.r_[(key[1:] != key[:-1]).any(1), True]]               # the outermost sample over each small square
        ij = np.round(Q[:, :2] / cell).astype(np.int64) + n
        ok = ((ij >= 0) & (ij <= 2 * n)).all(1)
        np.add.at(H, (ij[ok, 0], ij[ok, 1]), Q[ok, 2])
        np.add.at(W, (ij[ok, 0], ij[ok, 1]), 1)
        # a corner with only part of its square under the hold stands out by that part of it
        H = H / np.maximum(W, (cell / fine) ** 2)
    x = cell * (np.arange(2 * n + 1) - n)
    X, Y = np.meshgrid(x, x, indexing="ij")
    i, j = np.meshgrid(np.arange(2 * n), np.arange(2 * n), indexing="ij")
    m = 2 * n + 1
    a, b, c, d = (i * m + j).ravel(), ((i + 1) * m + j).ravel(), ((i + 1) * m + j + 1).ravel(), (i * m + j + 1).ravel()
    return np.c_[X.ravel(), Y.ravel(), H.ravel()], np.vstack([np.c_[a, b, c], np.c_[a, c, d]])
