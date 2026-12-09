"""A gym's walls, from the meshes of captures of them: flat panels, and those of several captures put together.

A gym wall is plywood panels, each flat, with holds bolted on that change every few weeks while the wall stays. So a
mesh of a stretch of wall is split into panels (panels()): each a plane, with which way is out of it, which way is up
it, how far it overhangs, and where on it bare wall was seen. Everything standing out from a panel is then a hold or a
volume (holdlib.py). Lengths here are metres, +Y up.

Captures of one gym each have a frame of their own. Where two can be tied (they share photos, as a capture adding to a
mesh does, or one's photos can be placed against the other's: tie_by_located()), their panels go into one section
(merge()), a panel of the later capture joining the one it lies on: its plane found again from both, and the bare wall
either saw. A patch hidden under a hold in one set is bare in another, so a section's panels fill in from set to set.
Captures that can't be tied are sections of their own. A capture's holds are then cut with what the others know of its
wall (with_prior()): bare wall they saw counts as wall here too.

    walls.json      {v, sections: [{id, meshes: [{mesh, scale, rot, shift}], panels: [panel]}]}
    a panel         {id, o, u, v, n, kind, overhang_deg, area_m2, grid: {u0, v0, cell, w, h, rows}, outline, seen}

`grid` is where bare wall was seen, on cells of CELL metres: rows of run-lengths, each row starting with a run of
empty cells. `outline` is the hull of it, in the panel's (u, v). A mesh's (scale, rot, shift) take its own units to
the section's metres: x_section = scale * rot @ x_mesh + shift.
"""
from __future__ import annotations

import json
import math
import secrets
from pathlib import Path

VERSION = 1
FILE = "walls.json"
CELL = 0.05             # a panel's bare wall is kept on cells this size, metres
TOL = 0.012             # a face within this of a panel's plane, facing its way, is bare wall
FIT_TOL = 0.02          # and faces this near are what its plane is fitted to
FACING_DEG = 60.0       # how far a bare-wall face's normal may lean from the panel's: a mesh's small bumps tilt its faces a lot
PATCH = 0.08            # which way the wall faces is read from patches of the mesh this big,
PATCH_FLAT = 0.006      # those that are flat to this (RMS): one with a hold in it isn't
MIN_AREA = 0.25         # a panel has at least this much bare wall, square metres;
SMALL_SHARE = 0.25      # of a mesh of less wall than a few panels (a close-up of one hold), this share of all it has,
SMALL_AREA = 0.02       # and never less than this
BUMP_OVER = 0.6         # a flat piece smaller than MIN_AREA with this share of it over a bigger panel, standing out
BUMP_OUT = (0.006, 0.45)    # from it by this much, is something on that panel (a hold's flat face, a volume), not wall
PIECE = 0.02            # which of a panel's bare wall is one piece with which is told on cells this size (_on_others()): finer
                        # than CELL, as the flat tops of a board's holds are centimetres apart,
PIECE_STEP = 0.004      # where neighbouring cells' wall isn't this near level they're two pieces: a flat top beside wall it's on,
PIECE_DEG = 10.0        # and a piece is something on another panel only if that one lies this near its own angle
CARRY = 1.5             # a panel's bare wall carries on past TOL where it's level with it cell after cell (CARRY_STEP, 1 in 10: a
CARRY_STEP = 0.002      # smooth mesh's hold has sides no steeper than 1 in 5), to this many times TOL: under the 2 cm of a board's thinnest holds
MOST = 24               # panels looked for in one mesh
SAME_DEG = 4.0          # panels of two captures are one if their normals are this near,
SAME_M = 0.03           # their planes this near where they meet,
SAME_SHARE = 0.1        # and this share of the smaller lies on the other (or they touch)
LENT_M = 0.08           # a panel other captures lend a capture is one of its own if their planes are this near: a tie between
                        # two captures puts a wall a few centimetres off (with_prior())


def unit(v):
    import numpy as np
    v = np.asarray(v, float)
    return v / max(float(np.linalg.norm(v)), 1e-12)


def face_geometry(V, F):
    """Each face's middle, unit normal and area."""
    import numpy as np
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    cr = np.cross(b - a, c - a)
    twice = np.linalg.norm(cr, axis=1)
    return (a + b + c) / 3.0, cr / np.maximum(twice, 1e-20)[:, None], twice / 2.0


def components(n: int, a, b):
    """The connected component of each of n things, joined in pairs (a[i], b[i]): the lowest of its things."""
    import numpy as np
    parent = np.arange(n)
    a, b = np.asarray(a, np.int64), np.asarray(b, np.int64)
    while len(a):
        pa, pb = parent[a], parent[b]
        differ = pa != pb
        if not differ.any():
            break
        np.minimum.at(parent, np.maximum(pa, pb)[differ], np.minimum(pa, pb)[differ])
        while True:
            jumped = parent[parent]
            if (jumped == parent).all():
                break
            parent = jumped
        a, b = a[differ], b[differ]
    return parent


def label(mask, diagonal: bool = True):
    """The cells of a grid that are set, in pieces that touch (also corner to corner, with diagonal).

    Returns:
        (labels, how many): each set cell's piece, 0 up, and -1 where the grid isn't set.
    """
    import numpy as np
    mask = np.asarray(mask, bool)
    idx = np.full(mask.shape, -1, np.int64)
    cells = np.flatnonzero(mask)
    idx.flat[cells] = np.arange(len(cells))
    a, b = [], []
    h, w = mask.shape
    for dy, dx in ((0, 1), (1, 0)) + (((1, 1), (1, -1)) if diagonal else ()):
        y0, y1 = max(0, -dy), h - max(0, dy)
        x0, x1 = max(0, -dx), w - max(0, dx)
        p = idx[y0:y1, x0:x1]
        q = idx[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
        both = (p >= 0) & (q >= 0)
        a.append(p[both])
        b.append(q[both])
    root = components(len(cells), np.concatenate(a), np.concatenate(b))
    _, small = np.unique(root, return_inverse=True)
    out = np.full(mask.shape, -1, np.int64)
    out.flat[cells] = small
    return out, int(small.max()) + 1 if len(cells) else 0


def dilate(mask, by: int = 1):
    """A grid's set cells, grown by `by` cells every way (a square)."""
    import numpy as np
    out = np.asarray(mask, bool)
    for _ in range(by):
        grown = out.copy()
        grown[1:, :] |= out[:-1, :]; grown[:-1, :] |= out[1:, :]
        grown[:, 1:] |= out[:, :-1]; grown[:, :-1] |= out[:, 1:]
        grown[1:, 1:] |= out[:-1, :-1]; grown[:-1, :-1] |= out[1:, 1:]
        grown[1:, :-1] |= out[:-1, 1:]; grown[:-1, 1:] |= out[1:, :-1]
        out = grown
    return out


def erode(mask, by: int = 1):
    import numpy as np
    return ~dilate(~np.asarray(mask, bool), by)


def fill_holes(mask):
    """A grid with the unset cells that its set ones wall in set too: a panel's wall under its holds."""
    import numpy as np
    mask = np.asarray(mask, bool)
    padded = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), bool)
    padded[1:-1, 1:-1] = mask
    lab, _ = label(~padded, diagonal=False)
    return (lab != lab[0, 0])[1:-1, 1:-1]


def hull(points):
    """The convex hull of 2D points, anticlockwise (Andrew's chain)."""
    pts = sorted(set((round(float(x), 4), round(float(y), 4)) for x, y in points))
    if len(pts) < 3:
        return [list(p) for p in pts]

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return [list(p) for p in half(pts) + half(reversed(pts))]


def inside(grid, u0: float, v0: float, u, v):
    """Whether each (u, v) is on a set cell of a grid of CELL cells whose first is at (u0, v0)."""
    import numpy as np
    i = np.floor((np.asarray(v, float) - v0) / CELL).astype(np.int64)
    j = np.floor((np.asarray(u, float) - u0) / CELL).astype(np.int64)
    ok = (i >= 0) & (i < grid.shape[0]) & (j >= 0) & (j < grid.shape[1])
    out = np.zeros(np.shape(ok), bool)
    out[ok] = grid[i[ok], j[ok]]
    return out


class Panel:
    """One flat piece of wall.

    Attributes:
        o: a point of it (the middle of its bare wall).
        n: the unit normal, out of the wall. u, v: unit vectors along it, v up the wall (for a floor or a roof, the
            way the world's -Z lies along it) and u to the right as seen from in front, so that u x v = n.
        mask: where bare wall was seen, [h, w] cells of CELL, cell (i, j) being v0 + i * CELL up and u0 + j * CELL
            along from o.
        area: its bare wall's, square metres. seen: how many captures it's from.
        rough: how rough the mesh is on it: how far its bare wall's vertices are from the wall, RMS, each against the
            wall just round it (so that a panel that bows doesn't count as rough).
        faces: the mesh's faces that are its bare wall (only as found in one mesh: panels()).
    """

    def __init__(self, o, n, mask, u0: float, v0: float, area: float, up=(0.0, 1.0, 0.0), pid: str | None = None, seen: int = 1,
                 u=None, v=None, faces=None, rough: float = 0.0):
        import numpy as np
        self.id = pid or secrets.token_hex(3)
        self.o, self.n = np.asarray(o, float), unit(n)
        if u is None or v is None:
            v = np.asarray(up, float) - float(np.dot(up, self.n)) * self.n
            if np.linalg.norm(v) < 0.2:         # a floor or a roof: no way up it
                v = np.array([0.0, 0.0, -1.0]) - (-self.n[2]) * self.n
            v = unit(v)
            u = np.cross(v, self.n)
        self.u, self.v = unit(u), unit(v)
        self.mask, self.u0, self.v0 = np.asarray(mask, bool), float(u0), float(v0)
        self.area, self.seen, self.faces, self.rough = float(area), int(seen), faces, float(rough)
        self.up = unit(up)

    @property
    def overhang_deg(self) -> float:
        """How far past vertical it leans: over the climber if positive, a slab if negative."""
        return math.degrees(math.asin(max(-1.0, min(1.0, -float(self.n @ self.up)))))

    @property
    def kind(self) -> str:
        lean = float(self.n @ self.up)
        return "floor" if lean > 0.8 else "roof" if lean < -0.8 else "wall"

    def coords(self, P):
        """Points as (u, v, height above it)."""
        import numpy as np
        d = np.asarray(P, float) - self.o
        return d @ self.u, d @ self.v, d @ self.n

    def point(self, u, v, h=0.0):
        import numpy as np
        return self.o + np.multiply.outer(u, self.u) + np.multiply.outer(v, self.v) + np.multiply.outer(h, self.n)

    def cells(self, u, v):
        """Which cell of the grid each (u, v) is in: (row, column), which may be outside it."""
        import numpy as np
        return np.floor((np.asarray(v, float) - self.v0) / CELL).astype(np.int64), np.floor((np.asarray(u, float) - self.u0) / CELL).astype(np.int64)

    def contains(self, u, v):
        """Whether each (u, v) is on its bare wall as seen."""
        return inside(self.mask, self.u0, self.v0, u, v)

    def reach(self, margin: int = 2) -> tuple:
        """Where a hold on it can be: its bare wall, the wall under its holds (walled in by it), and `margin` cells round
        that. Returns (grid, u0, v0), a grid as its mask is but bigger (inside() asks it)."""
        import numpy as np
        pad = margin + 3
        grid = np.zeros((self.mask.shape[0] + 2 * pad, self.mask.shape[1] + 2 * pad), bool)
        grid[pad:-pad, pad:-pad] = self.mask
        return dilate(fill_holes(erode(dilate(grid, 2), 2)), margin), self.u0 - pad * CELL, self.v0 - pad * CELL

    def record(self) -> dict:
        import numpy as np
        ii, jj = np.nonzero(self.mask)
        corners = [(self.u0 + (j + dj) * CELL, self.v0 + (i + di) * CELL) for i, j in zip(ii.tolist(), jj.tolist()) for di in (0, 1) for dj in (0, 1)]
        rows = []
        for row in self.mask:
            runs, at, on = [], 0, False
            edges = np.flatnonzero(np.diff(np.r_[False, row, False].astype(np.int8)))
            for e in edges.tolist():
                runs.append(e - at); at = e; on = not on
            rows.append(runs)
        r5 = lambda x: [round(float(c), 5) for c in x]  # noqa: E731
        return {"id": self.id, "o": r5(self.o), "u": r5(self.u), "v": r5(self.v), "n": r5(self.n), "kind": self.kind,
                "overhang_deg": round(self.overhang_deg, 1), "area_m2": round(self.area, 3), "seen": self.seen, "rough_m": round(self.rough, 5),
                "grid": {"u0": round(self.u0, 4), "v0": round(self.v0, 4), "cell": CELL, "w": int(self.mask.shape[1]), "h": int(self.mask.shape[0]), "rows": rows},
                "outline": hull(corners)}

    @classmethod
    def of(cls, rec: dict, up=(0.0, 1.0, 0.0)) -> "Panel":
        import numpy as np
        g = rec["grid"]
        mask = np.zeros((g["h"], g["w"]), bool)
        for i, runs in enumerate(g["rows"]):
            at, on = 0, False
            for r in runs:
                if on:
                    mask[i, at:at + r] = True
                at += r; on = not on
            if on:
                mask[i, at:] = True
        return cls(rec["o"], rec["n"], mask, g["u0"], g["v0"], rec.get("area_m2") or 0.0, up, rec.get("id"), rec.get("seen") or 1, rec["u"], rec["v"],
                   rough=rec.get("rough_m") or 0.0)


def _fit(C, w):
    """The plane nearest weighted points: (a point of it, its unit normal)."""
    import numpy as np
    c = (C * w[:, None]).sum(axis=0) / w.sum()
    d = C - c
    _, vecs = np.linalg.eigh((d * w[:, None]).T @ d)
    return c, vecs[:, 0]


def _patches(C, N, A):
    """A mesh in cubes of PATCH metres: each cube's faces as one patch, with the plane nearest them.

    A mesh's faces are a few millimetres across and as rough as that, so one face's normal says little of which way
    the wall faces; a patch's, fitted across PATCH, does.

    Returns:
        (each face's patch; and of each patch: its middle, its unit normal (the way its faces face), how thick it is
        about its plane (RMS, metres)).
    """
    import numpy as np
    key = np.floor(C / PATCH).astype(np.int64)
    key -= key.min(axis=0)
    span = key.max(axis=0) + 1
    code = (key[:, 0] * span[1] + key[:, 1]) * span[2] + key[:, 2]
    _, patch = np.unique(code, return_inverse=True)
    n = int(patch.max()) + 1
    w = np.maximum(np.bincount(patch, A, n), 1e-20)
    mid = np.stack([np.bincount(patch, A * C[:, k], n) for k in range(3)], axis=1) / w[:, None]
    d = C - mid[patch]
    cov = np.zeros((n, 3, 3))
    for i in range(3):
        for j in range(i, 3):
            cov[:, i, j] = cov[:, j, i] = np.bincount(patch, A * d[:, i] * d[:, j], n) / w
    vals, vecs = np.linalg.eigh(cov)
    normal = vecs[:, :, 0]
    faces_way = np.stack([np.bincount(patch, A * N[:, k], n) for k in range(3)], axis=1)
    normal = normal * np.where((normal * faces_way).sum(axis=1) < 0, -1.0, 1.0)[:, None]
    return patch, mid, normal, np.sqrt(np.maximum(vals[:, 0], 0))


def least_area(total: float) -> float:
    """The least bare wall a panel of a mesh of `total` square metres has.

    MIN_AREA for a mesh of a wall. A capture of one hold from close up is a third of a square metre at most, with the
    wall as a rim round the hold: the first real one (Nov 2026) was 0.15 m2 in all, 0.09 of it wall, and found no panel
    (so no hold) under MIN_AREA. Its hold's own flat face was 0.03 m2, which the share keeps from being a panel.
    """
    return min(MIN_AREA, max(SMALL_AREA, SMALL_SHARE * total))


def panels(V, F, up=(0.0, 1.0, 0.0), eyes=None, min_area: float | None = None, most: int = MOST) -> tuple[list[Panel], "object"]:
    """The flat panels of a mesh of a wall.

    The biggest flat piece is found first, by which way most of the mesh's flat patches face and how far along that way
    most of them are, its plane fitted to the faces near it, and its faces taken out; then the next, until what's left
    has no flat piece of min_area. A plane's faces that don't touch (two panels in line, either side of a corner) are
    panels of their own. A piece smaller than MIN_AREA that lies over a bigger panel and stands out from it is left as
    something on that panel (BUMP_OVER, BUMP_OUT), for the holds to be cut from; so, once all are found, are the pieces
    of a panel that lie over another's bare wall (_on_others(): the flat tops of holds all as thick), and each panel
    is given the wall that carries its own on past TOL (_carried_on(): a wall that bows).

    Args:
        V, F: the mesh, metres.
        eyes: where its photos were taken from, if known: a panel faces them (else the way its faces do).
        min_area: the least bare wall a panel has; None for what the mesh's size says (least_area()).

    Returns:
        (the panels, biggest first; each face's panel as an index into them, -1 for none).
    """
    import numpy as np
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    C, N, A = face_geometry(V, F)
    if min_area is None:
        min_area = least_area(float(A.sum()))
    patch, pmid, pnormal, pthick = _patches(C, N, A)
    flat = pthick < PATCH_FLAT
    owner = np.full(len(F), -1, np.int64)
    spent = np.zeros(len(pmid), bool)       # patches whose way of facing gave no panel
    out: list[Panel] = []
    cos_face, cos_bin = math.cos(math.radians(FACING_DEG)), math.cos(math.radians(12.0))
    for _ in range(most * 3):
        if len(out) >= most:
            break
        left = np.flatnonzero((owner < 0) & (A > 0))
        area = np.bincount(patch[left], A[left], len(pmid))      # each patch's faces not yet a panel's
        vote = np.flatnonzero(flat & ~spent & (area > 0.1 * PATCH * PATCH))
        if area[vote].sum() < min_area:
            break
        key = np.round(pnormal[vote] * 6).astype(np.int64)       # which way patches face, in bins about 10 degrees across
        code = (key[:, 0] + 8) * 289 + (key[:, 1] + 8) * 17 + key[:, 2] + 8
        _, inv = np.unique(code, return_inverse=True)
        best = int(np.argmax(np.bincount(inv, area[vote])))
        in_bin = vote[inv == best]
        n0 = unit((pnormal[in_bin] * area[in_bin, None]).sum(axis=0))
        near = vote[pnormal[vote] @ n0 > cos_bin]
        d = pmid[near] @ n0
        lo = float(d.min())
        hist = np.bincount(((d - lo) / 0.01).astype(np.int64), area[near])
        smooth = np.convolve(hist, np.ones(3), "same")
        k = int(np.argmax(smooth))
        if smooth[k] < 0.5 * min_area:
            spent[in_bin] = True
            continue
        on = near[np.abs(d - (lo + (k + 0.5) * 0.01)) < 0.015]
        c0 = (pmid[on] * area[on, None]).sum(axis=0) / area[on].sum()
        n0 = unit((pnormal[on] * area[on, None]).sum(axis=0))
        for _ in range(4):
            sel = left[(np.abs((C[left] - c0) @ n0) < FIT_TOL) & (N[left] @ n0 > cos_face)]
            if A[sel].sum() < 0.5 * min_area:
                break
            c0, n1 = _fit(C[sel], A[sel])
            n0 = n1 if n1 @ n0 > 0 else -n1
        hv = (V - c0) @ n0          # a face is bare wall only if all of it is near the plane: one that spans from wall to hold isn't
        inl = left[(np.abs((C[left] - c0) @ n0) < TOL) & (N[left] @ n0 > cos_face) & (np.abs(hv[F[left]]).max(axis=1) < 2 * TOL)]
        if A[inl].sum() < min_area:
            spent[in_bin] = True
            continue
        if eyes is not None and len(eyes) and np.median((np.asarray(eyes, float) - c0) @ n0) < 0:
            n0 = -n0
        frame = Panel(c0, n0, np.zeros((1, 1), bool), 0.0, 0.0, 0.0, up)
        fu, fv, _ = frame.coords(C[inl])
        u0, v0 = math.floor(float(fu.min()) / CELL) * CELL, math.floor(float(fv.min()) / CELL) * CELL
        j, i = ((fu - u0) / CELL).astype(np.int64), ((fv - v0) / CELL).astype(np.int64)
        w, h = int(j.max()) + 1, int(i.max()) + 1
        cover = np.bincount(i * w + j, A[inl], w * h).reshape(h, w) / (CELL * CELL)
        seen = cover > 0.15
        lab, count = label(dilate(seen, 1))
        made = False
        for piece in range(count):
            grid = seen & (lab == piece)
            mine = inl[grid[i, j]]
            got = float((A[mine] * np.abs(N[mine] @ n0)).sum())      # as it lies on the plane: a rough mesh's own area is more
            if got < min_area:
                continue
            ii, jj = np.nonzero(grid)
            if got < MIN_AREA and _on_a_panel(frame.point(u0 + (jj + 0.5) * CELL, v0 + (ii + 0.5) * CELL), got, out):
                continue
            i0, i1, j0, j1 = int(ii.min()), int(ii.max()) + 1, int(jj.min()), int(jj.max()) + 1
            mid = (C[mine] * A[mine, None]).sum(axis=0) / A[mine].sum()
            mid = mid - float((mid - c0) @ n0) * n0
            du, dv = float((mid - c0) @ frame.u), float((mid - c0) @ frame.v)
            owner[mine] = len(out)
            used = np.unique(F[mine])
            pu, pv, ph = frame.coords(V[used])
            block = np.floor(pu / PATCH).astype(np.int64) * 100003 + np.floor(pv / PATCH).astype(np.int64)
            _, b = np.unique(block, return_inverse=True)
            rough = float(np.sqrt(np.mean((ph - (np.bincount(b, ph) / np.bincount(b))[b]) ** 2)))
            out.append(Panel(mid, n0, grid[i0:i1, j0:j1], u0 + j0 * CELL - du, v0 + i0 * CELL - dv, got, up, u=frame.u, v=frame.v, faces=mine, rough=rough))
            made = True
        if not made:
            spent[in_bin] = True
    out, owner = _on_others(out, owner, C, N, A, min_area)
    owner = _carried_on(out, owner, C, N, A)
    order = sorted(range(len(out)), key=lambda k: -out[k].area)
    rank = np.full(len(out) + 1, -1, np.int64)
    rank[order] = np.arange(len(order))
    return [out[k] for k in order], rank[owner]


def _on_others(found: list[Panel], owner, C, N, A, min_area: float) -> tuple[list[Panel], "object"]:
    """Takes out of the panels found the pieces of each that are something on another: a piece of its bare wall (cells
    of PIECE that touch side to side and are level with each other, PIECE_STEP) smaller than MIN_AREA, lying over the
    bare wall of a panel at its own angle (PIECE_DEG) and standing out from it (BUMP_OVER, BUMP_OUT, as _on_a_panel()):
    from that panel's wall where the piece is (_wall_round()), not from its plane, as where two such planes meet the
    wall of one is the other's too, a centimetre out of its plane. The panel's own wall counts as such a panel's: its
    pieces of MIN_AREA and more, which a hold's flat top lies in the plane of as well where the wall is low in it (TOL
    either way is more than such a hold is thick).

    A board's wooden holds are all as thick, with flat tops: together their tops are a plane of a square metre and more,
    its pieces near enough each other to be one at CELL, and a wall that bows is found as planes a centimetre or two
    apart, one of which the tops of the holds on the next lie in. Either way the tops were bare wall, and what was
    cut of those holds was their sides: rims and slivers (the TB1 at The Post, Dec 9, 2026).

    Returns:
        (the panels left, each with its mask, area and faces as they are without those pieces; each face's panel as an
        index into them, -1 for none). A panel left with under min_area isn't one.
    """
    import numpy as np
    round_ = [_wall_round(p, C[owner == k], A[owner == k]) for k, p in enumerate(found)]
    cos_near = math.cos(math.radians(PIECE_DEG))
    gone = np.zeros(len(owner), bool)
    for k, p in enumerate(found):
        others = [j for j, q in enumerate(found) if j != k and abs(float(q.n @ p.n)) > cos_near]
        mine = np.flatnonzero(owner == k)
        if not len(mine):
            continue
        u, v, out = p.coords(C[mine])
        flat = A[mine] * np.abs(N[mine] @ p.n)
        jj, ii = np.floor(u / PIECE).astype(np.int64), np.floor(v / PIECE).astype(np.int64)
        jj, ii = jj - int(jj.min()), ii - int(ii.min())
        w, h = int(jj.max()) + 1, int(ii.max()) + 1
        cover = np.bincount(ii * w + jj, flat, w * h).reshape(h, w)
        level = np.bincount(ii * w + jj, flat * out, w * h).reshape(h, w) / np.maximum(cover, 1e-12)
        has = cover > 0.1 * PIECE * PIECE
        idx = np.full((h, w), -1, np.int64)
        idx[has] = np.arange(int(has.sum()))
        a, b = [], []
        for one, two in (((slice(None), slice(0, w - 1)), (slice(None), slice(1, w))), ((slice(0, h - 1), slice(None)), (slice(1, h), slice(None)))):
            join = has[one] & has[two] & (np.abs(level[one] - level[two]) < PIECE_STEP)
            a.append(idx[one][join]); b.append(idx[two][join])
        root = components(int(has.sum()), np.concatenate(a), np.concatenate(b))
        _, small = np.unique(root, return_inverse=True)
        count = int(small.max()) + 1 if len(small) else 0
        lab = np.full((h, w), -1, np.int64)
        lab[has] = small
        piece = lab[ii, jj]
        on = piece >= 0
        if not count or not on.any():
            continue
        area = np.maximum(np.bincount(piece[on], flat[on], count), 1e-12)
        hit = np.zeros(count, bool)
        whole = on & (area >= MIN_AREA)[np.maximum(piece, 0)]       # the panel's own wall: its pieces too big to be something on it
        own = (_wall_round(p, C[mine[whole]], A[mine[whole]]), float(area[area >= MIN_AREA].sum())) if whole.any() else None
        for q, (near_q, u0, v0, base), q_area in [(found[j], round_[j], found[j].area) for j in others] + ([(p, *own)] if own else []):
            qu, qv, qh = q.coords(C[mine[on]])
            near = inside(near_q, u0, v0, qu, qv)
            qi, qj = np.floor((qv - v0) / CELL).astype(np.int64), np.floor((qu - u0) / CELL).astype(np.int64)
            above = np.where(near, qh - base[np.clip(qi, 0, base.shape[0] - 1), np.clip(qj, 0, base.shape[1] - 1)], 0.0)
            over = np.bincount(piece[on], flat[on] * near, count) / area
            stands = np.bincount(piece[on], flat[on] * above, count) / np.maximum(over * area, 1e-12)      # out from that wall, where it is
            hit |= (area < MIN_AREA) & (q_area >= 2 * area) & (over >= BUMP_OVER) & (stands >= BUMP_OUT[0]) & (stands <= BUMP_OUT[1])
        gone[mine[on][hit[piece[on]]]] = True
    if not gone.any():
        return found, owner
    owner = np.where(gone, -1, owner)
    left, index = [], np.full(len(found) + 1, -1, np.int64)
    for k, p in enumerate(found):
        mine = np.flatnonzero(owner == k)
        if len(mine) == len(p.faces if p.faces is not None else mine):
            index[k] = len(left)
            left.append(p)
            continue
        got = float((A[mine] * np.abs(N[mine] @ p.n)).sum())
        if got < min_area:
            continue
        u, v, _ = p.coords(C[mine])
        i, j = p.cells(u, v)
        h, w = p.mask.shape
        ok = (i >= 0) & (i < h) & (j >= 0) & (j < w)
        cover = np.bincount(i[ok] * w + j[ok], A[mine][ok], w * h).reshape(h, w) / (CELL * CELL)
        p.mask, p.area, p.faces = p.mask & (cover > 0.15), got, mine
        index[k] = len(left)
        left.append(p)
    return left, index[owner]


def _carried_on(found: list[Panel], owner, C, N, A):
    """Gives each panel the wall that carries its bare wall on past TOL: faces that are no panel's, facing its way and
    within CARRY * TOL of its plane, in cells of PIECE that are level (CARRY_STEP) with a cell of its bare wall they
    touch side to side, or with one given it so, cell after cell. One that two panels' wall carries on to is the
    nearer plane's.

    A wall that bows is found as planes a centimetre or two apart, each with a band of it, and between two bands is a
    strip further than TOL from both planes: no panel's, so a low bump to both, which joined the holds on it into
    one, and with no wall of its own for how far out the wall is there to be read from (holdlib.Level). A hold's
    flat top isn't level with the wall its sides step down to, nor a sheet set proud of a wall with that wall.

    Returns:
        each face's panel, with those. The panels' masks, areas and faces are theirs with them.
    """
    import numpy as np
    cos_face = math.cos(math.radians(FACING_DEG))
    free = np.flatnonzero(owner < 0)
    whose, how_near = np.full(len(owner), -1, np.int64), np.full(len(owner), np.inf)
    for k, p in enumerate(found):
        mine = np.flatnonzero(owner == k)
        off = (C[free] - p.o) @ p.n
        more = free[(np.abs(off) < CARRY * TOL) & (N[free] @ p.n > cos_face)]
        if not len(mine) or not len(more):
            continue
        both = np.concatenate([mine, more])
        u, v, out = p.coords(C[both])
        flat = A[both] * np.abs(N[both] @ p.n)
        jj, ii = np.floor(u / PIECE).astype(np.int64), np.floor(v / PIECE).astype(np.int64)
        jj, ii = jj - int(jj.min()), ii - int(ii.min())
        w, h = int(jj.max()) + 1, int(ii.max()) + 1
        cell, is_mine = ii * w + jj, np.arange(len(both)) < len(mine)

        def laid(sel):
            cover = np.bincount(cell[sel], flat[sel], w * h).reshape(h, w)
            return cover > 0.1 * PIECE * PIECE, np.bincount(cell[sel], flat[sel] * out[sel], w * h).reshape(h, w) / np.maximum(cover, 1e-12)

        (wall, wall_out), (open_, open_out) = laid(is_mine), laid(~is_mine)
        got = open_ & wall & (np.abs(open_out - wall_out) < CARRY_STEP)
        level = np.where(wall, wall_out, np.where(got, open_out, 0.0))
        reached = wall | got
        for _ in range(w + h):
            new = np.zeros((h, w), bool)
            for src, dst in (((slice(None), slice(0, w - 1)), (slice(None), slice(1, w))), ((slice(None), slice(1, w)), (slice(None), slice(0, w - 1))),
                             ((slice(0, h - 1), slice(None)), (slice(1, h), slice(None))), ((slice(1, h), slice(None)), (slice(0, h - 1), slice(None)))):
                new[dst] |= reached[src] & open_[dst] & ~reached[dst] & (np.abs(open_out[dst] - level[src]) < CARRY_STEP)
            if not new.any():
                break
            level[new] = open_out[new]
            reached |= new
            got |= new
        take = more[got.ravel()[cell[~is_mine]]]
        nearer = np.abs((C[take] - p.o) @ p.n) < how_near[take]
        whose[take[nearer]], how_near[take[nearer]] = k, np.abs((C[take[nearer]] - p.o) @ p.n)
    if not (whose >= 0).any():
        return owner
    owner = np.where(whose >= 0, whose, owner)
    for k, p in enumerate(found):
        if not (whose == k).any():
            continue
        mine = np.flatnonzero(owner == k)
        u, v, _ = p.coords(C[mine])
        i, j = p.cells(u, v)
        h, w = p.mask.shape
        up, left, down, right = max(0, -int(i.min())), max(0, -int(j.min())), max(0, int(i.max()) + 1 - h), max(0, int(j.max()) + 1 - w)
        mask = np.pad(p.mask, ((up, down), (left, right)))
        h, w = mask.shape
        cover = np.bincount((i + up) * w + j + left, A[mine], w * h).reshape(h, w) / (CELL * CELL)
        p.mask, p.u0, p.v0 = mask | (cover > 0.15), p.u0 - left * CELL, p.v0 - up * CELL
        p.area, p.faces = float((A[mine] * np.abs(N[mine] @ p.n)).sum()), mine
    return owner


def _wall_round(p: Panel, C, A) -> tuple:
    """Where a panel's bare wall is and how far out of its plane, on cells of CELL: (which cells are within two of some
    of it, the u and v the first cell starts at, how far out the wall is at each: where there's none, as the nearest
    cells' that have some). For faces of the panel with middles C and areas A."""
    import numpy as np
    pad = 3
    h, w = p.mask.shape[0] + 2 * pad, p.mask.shape[1] + 2 * pad
    u0, v0 = p.u0 - pad * CELL, p.v0 - pad * CELL
    u, v, out = p.coords(C)
    i, j = np.floor((v - v0) / CELL).astype(np.int64), np.floor((u - u0) / CELL).astype(np.int64)
    ok = (i >= 0) & (i < h) & (j >= 0) & (j < w)
    got = np.bincount(i[ok] * w + j[ok], A[ok], h * w).reshape(h, w)
    lvl = np.bincount(i[ok] * w + j[ok], A[ok] * out[ok], h * w).reshape(h, w) / np.maximum(got, 1e-12)
    has = got > 0
    for _ in range(2):
        tot, n = np.zeros((h, w)), np.zeros((h, w))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                src = (slice(max(0, -dy), h - max(0, dy)), slice(max(0, -dx), w - max(0, dx)))
                dst = (slice(max(0, dy), h - max(0, -dy)), slice(max(0, dx), w - max(0, -dx)))
                tot[dst] += np.where(has[src], lvl[src], 0.0)
                n[dst] += has[src]
        fill = ~has & (n > 0)
        lvl[fill] = tot[fill] / n[fill]
        has = has | fill
    return has, u0, v0, lvl


def _on_a_panel(P, area: float, found: list[Panel]) -> bool:
    """Whether a small flat piece (its cells' middles P, its area) is something on one of the panels found so far."""
    import numpy as np
    for big in found:
        if big.area < 2 * area:
            continue
        u, v, h = big.coords(P)
        grid, gu0, gv0 = big.reach()
        if float(inside(grid, gu0, gv0, u, v).mean()) >= BUMP_OVER and BUMP_OUT[0] <= float(np.median(h)) <= BUMP_OUT[1]:
            return True
    return False


# ---- several captures' walls together -------------------------------------------------------------------------------

def similarity(scale: float = 1.0, rot=None, shift=None) -> dict:
    import numpy as np
    return {"scale": float(scale), "rot": (np.eye(3) if rot is None else np.asarray(rot, float)).tolist(),
            "shift": (np.zeros(3) if shift is None else np.asarray(shift, float)).tolist()}


def apply(t: dict, P):
    """Points taken by a similarity {scale, rot, shift}."""
    import numpy as np
    return t["scale"] * (np.asarray(P, float) @ np.asarray(t["rot"], float).T) + np.asarray(t["shift"], float)


def compose(outer: dict, inner: dict) -> dict:
    """The similarity that's `inner` then `outer`."""
    import numpy as np
    Ro, Ri = np.asarray(outer["rot"], float), np.asarray(inner["rot"], float)
    return similarity(outer["scale"] * inner["scale"], Ro @ Ri, outer["scale"] * Ro @ np.asarray(inner["shift"], float) + np.asarray(outer["shift"], float))


def inverse(t: dict) -> dict:
    import numpy as np
    R = np.asarray(t["rot"], float)
    return similarity(1.0 / t["scale"], R.T, -(R.T @ np.asarray(t["shift"], float)) / t["scale"])


def moved(p: Panel, t: dict) -> Panel:
    """A panel in another frame (t: metres to metres, so its scale is 1 but for how far two captures' sizes disagree,
    which its grid is made again for)."""
    import numpy as np
    R, s = np.asarray(t["rot"], float), float(t["scale"])
    ii, jj = np.nonzero(p.mask)
    uu, vv = (p.u0 + (jj + 0.5) * CELL) * s, (p.v0 + (ii + 0.5) * CELL) * s
    u0, v0 = math.floor(float(uu.min()) / CELL) * CELL, math.floor(float(vv.min()) / CELL) * CELL
    j, i = np.floor((uu - u0) / CELL).astype(np.int64), np.floor((vv - v0) / CELL).astype(np.int64)
    mask = np.zeros((int(i.max()) + 1, int(j.max()) + 1), bool)
    mask[i, j] = True
    if s > 1.0005:
        mask = erode(dilate(mask, 1), 1)        # the gaps stretching leaves
    return Panel(apply(t, p.o), R @ p.n, mask, u0, v0, p.area * s * s, p.up, p.id, p.seen, R @ p.u, R @ p.v, rough=p.rough * s)


def _on(a: Panel, b: Panel):
    """b's bare wall on a's grid: a grid as a's own, grown to hold it. Returns (a's mask in it, b's in it, u0, v0)."""
    import numpy as np
    ii, jj = np.nonzero(b.mask)
    pts = b.point(b.u0 + (jj + 0.5) * CELL, b.v0 + (ii + 0.5) * CELL)
    u, v, _ = a.coords(pts)
    u0 = min(a.u0, math.floor(float(u.min()) / CELL) * CELL) if len(u) else a.u0
    v0 = min(a.v0, math.floor(float(v.min()) / CELL) * CELL) if len(v) else a.v0
    u0 = a.u0 - round((a.u0 - u0) / CELL) * CELL        # whole cells from a's own
    v0 = a.v0 - round((a.v0 - v0) / CELL) * CELL
    w = max(int(round((a.u0 - u0) / CELL)) + a.mask.shape[1], int(math.floor((float(u.max()) - u0) / CELL)) + 1 if len(u) else 0)
    h = max(int(round((a.v0 - v0) / CELL)) + a.mask.shape[0], int(math.floor((float(v.max()) - v0) / CELL)) + 1 if len(v) else 0)
    ga, gb = np.zeros((h, w), bool), np.zeros((h, w), bool)
    oi, oj = int(round((a.v0 - v0) / CELL)), int(round((a.u0 - u0) / CELL))
    ga[oi:oi + a.mask.shape[0], oj:oj + a.mask.shape[1]] = a.mask
    if len(u):
        gb[np.floor((v - v0) / CELL).astype(np.int64), np.floor((u - u0) / CELL).astype(np.int64)] = True
        gb = erode(dilate(gb, 1), 1)        # the gaps a turned grid leaves
    return ga, gb, u0, v0


def same(a: Panel, b: Panel, within: float = SAME_M) -> bool:
    """Whether two panels, in one frame, are the same piece of wall: facing the same way, in one plane where b is (to
    `within`, metres), and b's bare wall on a's or touching it."""
    import numpy as np
    if math.degrees(math.acos(max(-1.0, min(1.0, float(a.n @ b.n))))) > SAME_DEG:
        return False
    ii, jj = np.nonzero(b.mask)
    if not len(ii):
        return False
    _, _, off = a.coords(b.point(b.u0 + (jj + 0.5) * CELL, b.v0 + (ii + 0.5) * CELL))
    if float(np.median(np.abs(off))) > within:
        return False
    ga, gb, _, _ = _on(a, b)
    return int((dilate(ga, 2) & gb).sum()) >= max(1, SAME_SHARE * min(int(ga.sum()), int(gb.sum())))


def join(a: Panel, b: Panel) -> Panel:
    """Two captures' views of one panel as one: a's frame, its plane moved to where the two's bare wall puts it (each by
    its area), and the bare wall either saw."""
    import numpy as np
    ga, gb, u0, v0 = _on(a, b)
    wa, wb = a.area * a.seen, b.area
    n = unit(a.n * wa + b.n * wb)
    ii, jj = np.nonzero(b.mask)
    _, _, off = a.coords(b.point(b.u0 + (jj + 0.5) * CELL, b.v0 + (ii + 0.5) * CELL))
    o = a.o + a.n * float(np.median(off)) * wb / (wa + wb)
    v = unit(a.v - float(a.v @ n) * n)      # a's own way up it, on the new plane: its grid stays where it was
    both = ga | gb
    return Panel(o, n, both, u0, v0, float(both.sum()) * CELL * CELL, a.up, a.id, a.seen + 1, np.cross(v, n), v, rough=min(a.rough, b.rough) if a.rough and b.rough else a.rough or b.rough)


def with_prior(own: list[Panel], prior: list[Panel]) -> tuple[list[Panel], list[Panel]]:
    """A capture's panels with what other captures of the same wall know of it (`prior`: their panels, in this
    capture's frame), for cutting its holds. A panel of its own takes the bare wall they saw of it too, as where a hold
    on it can be: its plane stays its own, the one its own mesh lies on. A panel only they saw (all of it under holds
    here, or its bare wall outside this capture's photos) is added as they have it; floors aren't. Theirs is one of
    its own if it's within LENT_M of it, looser than two panels of one frame are held to: their frame is tied to this
    one's a few centimetres off, and a panel added a few centimetres behind one of its own has everything on that one
    cut a second time, that much taller (the kickboard of the TB1 at The Post, 3.8 cm behind: 34 bumps, Dec 8, 2026).

    Returns:
        (the panels to cut holds from: its own, in their order, then those added; those added).
    """
    left = [q for q in prior if q.kind != "floor"]
    out = []
    for a in own:
        for q in list(left):
            if same(a, q, LENT_M):
                ga, gb, u0, v0 = _on(a, q)
                a = Panel(a.o, a.n, ga | gb, u0, v0, a.area, a.up, a.id, a.seen, a.u, a.v, faces=a.faces, rough=a.rough)
                left.remove(q)
        out.append(a)
    return out + left, left


def load(gym_dir: Path) -> dict:
    try:
        rec = json.loads((Path(gym_dir) / FILE).read_text())
        return rec if isinstance(rec, dict) and isinstance(rec.get("sections"), list) else {"v": VERSION, "sections": []}
    except (OSError, ValueError):
        return {"v": VERSION, "sections": []}


def save(gym_dir: Path, rec: dict) -> None:
    gym_dir = Path(gym_dir)
    gym_dir.mkdir(parents=True, exist_ok=True)
    tmp = gym_dir / (FILE + ".tmp")
    tmp.write_text(json.dumps({**rec, "v": VERSION}))
    tmp.replace(gym_dir / FILE)


def merge(rec: dict, mesh: str, found: list[Panel], metres_per_unit: float, ties: dict[str, dict] | None = None) -> dict:
    """Put a capture's panels into a gym's walls. A gym's walls are made afresh from its captures each time one is
    added or made again (gyms.py), oldest first, so a capture is only ever put in once.

    Args:
        rec: the gym's walls so far ({"sections": []} to start), changed in place.
        mesh: the capture's mesh.
        found: its panels, in its own frame, metres.
        metres_per_unit: its size.
        ties: for other meshes of the gym it's tied to, {mesh: the similarity taking that mesh's units to this one's}.
            It joins the section of the first of them that's in one (two sections it ties together stay two).

    Returns:
        {section, joined: panels of it that were there already, new: those that weren't, tied_to: the mesh it was tied
        by, or None}.
    """
    own = similarity(metres_per_unit)       # this mesh's units to its own metres
    home, to_home, tied_to = None, None, None
    for s in rec["sections"]:
        for m in s["meshes"]:
            t = (ties or {}).get(m["mesh"])
            if t is not None:       # this mesh's units -> that mesh's units -> the section's metres
                home, tied_to = s, m["mesh"]
                to_home = compose({"scale": m["scale"], "rot": m["rot"], "shift": m["shift"]}, inverse(t))
                break
        if home:
            break
    if home is None:
        home = {"id": secrets.token_hex(3), "meshes": [], "panels": []}
        rec["sections"].append(home)
        to_home = own
    home["meshes"].append({"mesh": mesh, **to_home})
    between = compose(to_home, inverse(own))        # its metres to the section's
    there = [Panel.of(p) for p in home["panels"]]
    joined = new = 0
    for p in found:
        q = moved(p, between)
        k = next((k for k, a in enumerate(there) if same(a, q)), None)
        if k is None:
            there.append(q); new += 1
        else:
            there[k] = join(there[k], q); joined += 1
    home["panels"] = [p.record() for p in there]
    return {"section": home["id"], "joined": joined, "new": new, "tied_to": tied_to}


def tie_by_located(located: list[dict], cams: list[dict]) -> dict | None:
    """How another mesh's coordinates sit in this one's, from photos of this one placed against the other
    (locate.place(): each {name, R, t} world to camera, in the other's coordinates) and where this one has those photos
    (its cameras.json). As frames.tie(), which does the work: None unless enough of them agree."""
    import frames
    import locateapi
    import numpy as np
    theirs = [{"name": c["name"], "q": [float(x) for x in locateapi.quat_of(np.asarray(c["R"], float))], "t": [float(x) for x in c["t"]]} for c in located]
    names = {c["name"] for c in theirs}
    found = frames.tie(theirs, [c for c in cams if c["name"] in names])
    return similarity(found["scale"], found["rot"], found["shift"]) if found.get("status") == "tied" else None
