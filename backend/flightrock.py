"""Planning a drone flight on a mesh kept on the phone (the flying app's rocks.py downloads them), where a photo alone
gives only a flat wall: a picture of the mesh, drawn from square in front of what's to be covered, stands in for the
photo that's drawn on; its climbs' lines, holds and size are filled in; no planned place, nor the straight way from one
to the next, comes nearer the rock or the ground than the flight's own limit; and the app is told where to draw the mesh
from, to know where the drone is by (EyesMesh.kt).

The mesh is kept here as a Solid: the middles of small cubes that its surface goes through. Distances from it are told a
little short, by as much as a cube can hide.

A wall with no mesh can be scouted instead: the app makes its shape from a flight along it by hand (Scout.kt). That shape
is rougher, and says nothing of what no picture showed, so such a Solid also has what was seen to be empty, and nothing is
flown outside it.

A mesh's coordinates have +Y up; flight frame and camera frame are flightgeom.py's.
"""
from __future__ import annotations

import math

import numpy as np

import flightgeom as fg
from flightmesh import _frame, _simplify, fit_plane

CELL_M = 0.15               # the cubes' size, or more where that'd be over MOST_CELLS
MOST_CELLS = 60_000
FIELD_M, FIELD_ROUND_M, MOST_FIELD = 0.4, 6.0, 1_500_000         # Solid.field()'s grid: its step, how far round the mesh, its most corners
CLOSE_M = 3.0               # Solid.near() is exact nearer than this
STEEP = 0.8                 # a surface facing this nearly straight up or down is ground or a roof, not the wall
LOOK_HFOV, MOST_HFOV = 55.0, 85.0       # the picture's field of view, and the widest where there's no room to stand back
ROOM = 1.35                 # it takes in this many times what's to be covered
HIDDEN_M = 0.3              # further than this behind what the picture shows there is hidden
AROUND_M = 1.5              # the wall is fitted to the rock within this far of what's to be covered, at least
BACK_STEP, MOST_BACK = 0.25, 8.0        # a place too near the rock is moved off in steps of this, this far at most
WAY_STEP = 0.4              # the way between two places is looked at every this many metres
MOST_TURN, MOST_SLAB, MOST_ROOF = 60.0, -55.0, 45.0      # how a flight's wall may stand to its picture (flightplan.CAMERA)
VIEW_W, VIEW_H = 1280, 720
ROUGH_M = 0.3               # a scouted surface may be this much nearer than it's told
UNSEEN_M = 0.5              # what a scouting flight didn't see is kept this far from, or LEAST_UNSEEN_M where the rock may be flown very near.
LEAST_UNSEEN_M = 0.3        # No more, as the way the scouting drone went itself is only known to be empty 0.8 m round (ScoutShape.kt)
CELL_SPARE_M = 0.18         # further than its least from the rock at a cell's middle, so that it's clear on the way to the next one's
FLOWN = 2                   # in a Solid's `empty`: the scouting drone itself was there
MOST_VIEWS = 20
VIEW_M, VIEW_DEG = 2.0, 25.0            # a planned place this near a view, or looking this little apart from it, needs none of its own


def _spread(some: np.ndarray, free: np.ndarray):
    """Cells of a grid, then those of `free` next to them, and so on: each time those come to anew, until there are none."""
    left = free & ~some
    while some.any():
        yield some
        new = np.zeros_like(some)
        new[1:] |= some[:-1]
        new[:-1] |= some[1:]
        new[:, 1:] |= some[:, :-1]
        new[:, :-1] |= some[:, 1:]
        new[:, :, 1:] |= some[:, :, :-1]
        new[:, :, :-1] |= some[:, :, 1:]
        some = new & left
        left = left & ~some


class Solid:
    """A mesh's surface as cubes. pts: their middles (N x 3, the mesh's own units); facing: which way the rock at each
    faces; mpu: metres a unit; cell: their size in metres. A scouted one's `empty` (else None) is a grid of what was seen to
    be empty: 0 not, 1 seen through, FLOWN where the drone was; its first corner, and its cells' size in the mesh's units."""

    def __init__(self, pts, facing, mpu: float, cell: float):
        self.pts, self.facing, self.mpu, self.cell = np.asarray(pts, np.float32), np.asarray(facing, np.float32), float(mpu), float(cell)
        self.nearest = None         # field()'s
        self.empty = None
        self._safe: dict[float, np.ndarray] = {}

    def scouted(self, empty, low, size: float) -> "Solid":
        self.empty, self.empty_low, self.empty_size = np.asarray(empty, np.uint8), np.asarray(low, float), float(size)
        return self

    def unseen(self, P, least: float) -> np.ndarray:
        """Which places (the mesh's units) are outside, or too near the edge of, what a scouting flight saw to be empty."""
        away = UNSEEN_M if least >= 1.5 else LEAST_UNSEEN_M
        if away not in self._safe:
            r = away / (self.empty_size * self.mpu)
            safe, reach = self.empty > 0, math.ceil(r)
            all_ = np.pad(safe, reach)
            for step in np.ndindex(*(2 * reach + 1,) * 3):
                if 0 < math.dist(step, (reach,) * 3) <= r:
                    safe = safe & all_[tuple(slice(k, k + n) for k, n in zip(step, safe.shape))]
            self._safe[away] = safe
        safe, at = self._safe[away], np.floor((np.asarray(P, float).reshape(-1, 3) - self.empty_low) / self.empty_size).astype(int)
        inside = ((at >= 0) & (at < safe.shape)).all(1)
        return ~(inside & safe[tuple(np.where(inside[:, None], at, 0).T)])

    def safe(self, P, least: float) -> np.ndarray:
        """near(), for flying by: a scouted surface's roughness taken off, and 0 where nothing is known. Only which are
        nearer than `least` metres is sure to be right."""
        if self.empty is None:
            return self.near(P, least)
        got = np.maximum(self.near(P, least + ROUGH_M) - ROUGH_M, 0.0)
        got[self.unseen(P, least)] = 0.0
        return got

    @classmethod
    def of(cls, V, F, mpu: float) -> "Solid":
        """From a mesh's points and faces. Raises ValueError if there's nothing of it."""
        V, F = np.asarray(V, np.float32), np.asarray(F, np.int64)
        F = F[(F < len(V)).all(1)] if len(F) else F
        if not len(F) or not np.isfinite(V).all():
            raise ValueError("the mesh is empty")
        T = V[F]
        across = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])      # twice each face's area, the way it faces
        cell = max(CELL_M, math.sqrt(float(np.linalg.norm(across, axis=1).sum()) / 2 * mpu * mpu / MOST_CELLS * 1.5))
        size = cell / mpu
        longest = np.sqrt(np.stack([((T[:, i] - T[:, i - 1]) ** 2).sum(1) for i in range(3)]).max(0))
        steps = np.clip(np.ceil(longest / (0.7 * size)).astype(int), 1, 400)
        keys, ways = [], []
        for n in np.unique(steps):
            some = np.flatnonzero(steps == n)
            corners = np.array([(i / n, j / n, (n - i - j) / n) for i in range(n + 1) for j in range(n + 1 - i)], np.float32)
            for k in range(0, len(some), max(1, 400_000 // len(corners))):
                one = some[k:k + max(1, 400_000 // len(corners))]
                P = np.einsum("cv,fvx->fcx", corners, T[one]).reshape(-1, 3)
                keys.append(np.floor(P / size).astype(np.int32))
                ways.append(np.repeat(across[one] / len(corners), len(corners), 0))
        keys, ways = np.concatenate(keys), np.concatenate(ways)
        low = keys.min(0)
        span = keys.max(0) - low + 1
        code = ((keys[:, 0] - low[0]).astype(np.int64) * span[1] + (keys[:, 1] - low[1])) * span[2] + (keys[:, 2] - low[2])
        got, which = np.unique(code, return_inverse=True)
        facing = np.stack([np.bincount(which, ways[:, i], len(got)) for i in range(3)], 1)
        facing /= np.maximum(np.linalg.norm(facing, axis=1, keepdims=True), 1e-12)
        at = np.stack([got // span[2] // span[1], got // span[2] % span[1], got % span[2]], 1) + low
        return cls((at + 0.5) * size, facing, mpu, cell)

    def field(self) -> None:
        """Finds, for each corner of a grid round the mesh, the cube nearest it, so that near() need only look at a few.
        Distances are squared and in steps of the grid, found along one axis after another."""
        size = max(FIELD_M, 1.5 * self.cell) / self.mpu
        low, high = self.pts.min(0) - FIELD_ROUND_M / self.mpu, self.pts.max(0) + FIELD_ROUND_M / self.mpu
        size = max(size, float(np.prod(high - low) / MOST_FIELD) ** (1 / 3))
        n = np.ceil((high - low) / size).astype(int) + 1
        at = np.rint((self.pts - low) / size).astype(int)
        # the cubes at each corner that has some, so that a corner's nearest is a row of them (a short row repeats its first)
        code = np.ravel_multi_index(tuple(at.T), tuple(n))
        order = np.argsort(code, kind="stable")
        corners, first, count = np.unique(code[order], return_index=True, return_counts=True)
        k = np.arange(count.max())[None]
        self.rows = order[first[:, None] + np.where(k < count[:, None], k, 0)].astype(np.int32)
        d = np.full(n, 1e9, np.float32)
        which = np.zeros(n, np.int32)
        d.ravel()[corners], which.ravel()[corners] = 0, np.arange(len(corners))
        for axis in range(3):
            D, W = np.moveaxis(d, axis, -1).reshape(-1, n[axis]), np.moveaxis(which, axis, -1).reshape(-1, n[axis])
            i = np.arange(n[axis], dtype=np.float32)
            far = (i[:, None] - i[None]) ** 2           # from column j to column i
            for k in range(0, len(D), 2048):
                all_ = D[k:k + 2048, None, :] + far[None]
                j = all_.argmin(2)
                W[k:k + 2048] = np.take_along_axis(W[k:k + 2048], j, 1)
                D[k:k + 2048] = np.take_along_axis(all_, j[..., None], 2)[..., 0]
            rest = [n[x] for x in range(3) if x != axis] + [n[axis]]
            d, which = np.ascontiguousarray(np.moveaxis(D.reshape(rest), -1, axis)), np.ascontiguousarray(np.moveaxis(W.reshape(rest), -1, axis))
        self.nearest, self.low, self.size = which, low, size

    def save(self, path) -> None:
        if self.nearest is None:
            self.field()
        with open(path, "wb") as f:
            np.savez(f, pts=self.pts, facing=self.facing, mpu=self.mpu, cell=self.cell, nearest=self.nearest, rows=self.rows, low=self.low, size=self.size,
                     **({} if self.empty is None else {"empty": self.empty, "empty_low": self.empty_low, "empty_size": self.empty_size}))

    @classmethod
    def load(cls, path) -> "Solid":
        with np.load(path) as z:
            one = cls(z["pts"], z["facing"], float(z["mpu"]), float(z["cell"]))
            one.nearest, one.rows, one.low, one.size = z["nearest"], z["rows"], z["low"], float(z["size"])
            return one.scouted(z["empty"], z["empty_low"], z["empty_size"]) if "empty" in z else one

    def near(self, P, least: float | None = None) -> np.ndarray:
        """How far each of some places (the mesh's units) is from the surface, in metres, told short by what a cube can hide.

        Args:
            least: only which are nearer than this is asked (metres), which is quicker: others' distances may be a little out.
        """
        P = np.asarray(P, np.float32).reshape(-1, 3)
        if not len(P):
            return np.zeros(0)
        if self.nearest is None:
            self.field()
        most = np.array(self.nearest.shape) - 1
        corner = np.floor((P - self.low) / self.size).astype(int)
        best = np.full(len(P), np.inf, np.float32)
        for step in np.ndindex(2, 2, 2):
            at = np.clip(corner + step, 0, most)
            for some in self.rows[self.nearest[tuple(at.T)]].T:
                d = P - self.pts[some]
                best = np.minimum(best, np.einsum("ab,ab->a", d, d))
        best = np.sqrt(best) * self.mpu
        # the nearest cube can be missed by a little: told short by that further off, and looked for among all of them near by
        short, hides = 0.75 * self.size * self.mpu, self.cell * math.sqrt(3) / 2
        close = np.flatnonzero(best < CLOSE_M if least is None else (best - hides >= least) & (best - hides - short < least))
        best[best >= (CLOSE_M if least is None else least + hides + short)] -= short
        for k in range(0, len(close), 64):
            d = P[close[k:k + 64], None] - self.pts[None]
            best[close[k:k + 64]] = np.sqrt(np.einsum("abc,abc->ab", d, d).min(1)) * self.mpu
        return np.maximum(best - hides, 0.0)

    def open(self, least: float, floor: float) -> np.ndarray:
        """Which corners of the grid can be flown to from outside it without coming nearer the surface than `least` metres or
        below a height (the mesh's units): so not a boulder's inside, nor a pocket whose mouth is too narrow."""
        if self.nearest is None:
            self.field()
        n = self.nearest.shape
        far = np.zeros(n, np.float32)
        for i in range(n[0]):
            at = np.stack(np.meshgrid([i], np.arange(n[1]), np.arange(n[2]), indexing="ij"), -1).reshape(-1, 3) * self.size + self.low
            far[i] = np.linalg.norm(at - self.pts[self.rows[self.nearest[i].ravel(), 0]], axis=1).reshape(n[1:])
        free = far * self.mpu >= least
        free[:, np.arange(n[1]) * self.size + self.low[1] < floor] = False
        got = np.zeros(n, bool)
        got[[0, -1]], got[:, -1], got[:, :, [0, -1]] = True, True, True
        got &= free
        count = 0
        while count != (count := int(got.sum())):
            for axis in range(3):       # onward along each axis, a few steps at a time, until it's come everywhere it can
                a, f = np.moveaxis(got, axis, 0), np.moveaxis(free, axis, 0)
                for i in range(1, len(a)):
                    a[i] |= a[i - 1] & f[i]
                for i in range(len(a) - 2, -1, -1):
                    a[i] |= a[i + 1] & f[i]
        return got

    def ground(self, at, within: float) -> float:
        """The height (the mesh's units) of the lowest rock or ground round a place, but for a few stray bits."""
        level = np.hypot(self.pts[:, 0] - at[0], self.pts[:, 2] - at[2]) * self.mpu
        some = self.pts[level < within]
        return float(np.percentile((some if len(some) > 20 else self.pts)[:, 1], 2))


def stand(solid: Solid, marks) -> dict:
    """Where to draw the mesh from, to plan on: level, square in front of some places on it (its lines and holds; none:
    all of it), as far back as shows them with room round them, or as there is room for.

    Returns:
        {w, h, hfov, eye, right, up, ahead}: the picture's size, and the camera in the mesh's coordinates.
    """
    P = np.asarray(marks, float).reshape(-1, 3)
    wall = np.abs(solid.facing[:, 1]) < STEEP
    if len(P):
        reach = max(AROUND_M, 0.15 * float(np.linalg.norm(P.max(0) - P.min(0))) * solid.mpu) / solid.mpu
        few = P[np.linspace(0, len(P) - 1, min(len(P), 60)).astype(int)].astype(np.float32)
        close = np.min([((solid.pts - p) ** 2).sum(1) for p in few], 0) < reach * reach
        some = solid.facing[wall & close]
        # which way it faces as seen from above: that of a plane fitted to it, on the side its surface faces
        out = np.zeros(3)
        if len(some) > 10:
            out = np.asarray(fit_plane(solid.pts[wall & close].astype(float))[0])
            out = out if out @ some.sum(0) > 0 else -out
            if math.hypot(out[0], out[2]) < 0.3:
                out = some.sum(0)
    else:
        P, some = solid.pts[wall], solid.facing[wall]
        P = np.stack([np.percentile(P, 2, 0), np.percentile(P, 98, 0)]) if len(P) else solid.pts
        out = some.sum(0)
    out = np.array([out[0], 0.0, out[2]], float)
    if np.linalg.norm(out) < 1e-6:
        out = np.array([0.0, 0.0, 1.0])
    out /= np.linalg.norm(out)
    up, ahead = np.array([0.0, 1.0, 0.0]), -out
    right = np.cross(ahead, up)
    side, high = P @ right, P @ up
    wide, tall = max(np.ptp(side) * solid.mpu, 2.0) * ROOM, max(np.ptp(high) * solid.mpu, 2.0) * ROOM
    w, h = (1500, 2000) if tall > wide else (2000, 1500)
    middle = right * (side.min() + side.max()) / 2 + up * (high.min() + high.max()) / 2 + out * float(np.median(P @ out))
    t = fg.tan(LOOK_HFOV / 2)
    want = max(wide / 2 / t, tall / 2 / (t * h / w), 3.0)
    sees = P[np.linspace(0, len(P) - 1, min(len(P), 12)).astype(int)]
    best = None
    for share in (1.0, 0.85, 0.7, 0.55, 0.4):
        away = want * share
        eye = middle + out * away / solid.mpu
        hfov = min(2 * math.degrees(math.atan(t / share)), MOST_HFOV)
        way = [eye + (p - eye) * k for p in sees for k in np.linspace(0, max(0.0, 1 - 0.8 / max(np.linalg.norm(p - eye) * solid.mpu, 0.9)), 12)]
        seen = float((solid.near(way).reshape(len(sees), -1).min(1) > 0).mean())
        if best is None or seen > best[0] + 0.05:
            best = (seen, eye, hfov)
        if seen > 0.95:
            break
    _, eye, hfov = best
    return {"w": w, "h": h, "hfov": round(hfov, 3), **{k: [float(x) for x in v] for k, v in (("eye", eye), ("right", right), ("up", up), ("ahead", ahead))}}


def _in_picture(cam: dict, X) -> tuple[np.ndarray, np.ndarray]:
    """Where places are in a picture, as shares of it, and how far ahead (the mesh's units)."""
    d = np.asarray(X, float).reshape(-1, 3) - np.asarray(cam["eye"])
    z = d @ np.asarray(cam["ahead"])
    t = fg.tan(cam["hfov"] / 2)
    safe = np.where(z > 1e-6, z, np.nan)
    return np.stack([(d @ np.asarray(cam["right"]) / safe / t + 1) / 2, (1 - d @ np.asarray(cam["up"]) / safe / (t * cam["h"] / cam["w"])) / 2], 1), z


def _hull(uv) -> list | None:
    """The outline round some points of a picture (their convex hull), or None if there's hardly any."""
    P = sorted({(round(float(min(max(u, 0), 1)), 3), round(float(min(max(v, 0), 1)), 3)) for u, v in uv})
    if len(P) < 3:
        return None

    def half(pts):
        out: list = []
        for p in pts:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    ring = half(P) + half(P[::-1])
    few = _simplify(ring + ring[:1], 0.01)[:-1]
    return [list(p) for p in few] if len(few) > 2 else None


def document(solid: Solid, cam: dict, far, lines: list[dict], holds: list[dict], heading_deg: float | None = None, place=None) -> tuple[dict, dict, list[str]]:
    """The part of a flight's document (flightplan.py) that a picture of the mesh gives.

    Args:
        cam: stand()'s. far: how far ahead (metres, 0: no rock) at each pixel of a smaller picture from there, rows first.
        lines: [{climb, name, p: [[x, y, z], ...]}]; holds: [{id, p, role, r_m, name}], as the site gives them.
        heading_deg: the compass bearing the mesh's -Z points. place: (lat, lng) of its middle.

    Returns:
        (the document's part, where the flight's frames are in the mesh (see Placed), notes for whoever plans it).

    Raises:
        ValueError: the picture shows too little of the wall.
    """
    far, mpu = np.asarray(far, float), solid.mpu
    fh, fw = far.shape
    notes: list[str] = []

    def seen(X, slack: float = HIDDEN_M):
        uv, z = _in_picture(cam, X)
        ok = (z > 0) & (uv > 0).all(1) & (uv < 1).all(1)
        ij = np.where(ok[:, None], uv, 0) * (fw, fh)
        d = far[ij[:, 1].astype(int).clip(0, fh - 1), ij[:, 0].astype(int).clip(0, fw - 1)]
        return uv, ok & (d > 0) & (z * mpu < d + slack)

    out_lines, gone = [], []
    for k, one in enumerate(lines or []):
        P = np.asarray(one.get("p") or [], float).reshape(-1, 3)
        if len(P) < 2:
            continue
        dense = np.concatenate([P[i] + (P[i + 1] - P[i]) * np.linspace(0, 1, 5)[:-1, None] for i in range(len(P) - 1)] + [P[-1:]])
        uv, ok = seen(dense)
        runs, run = [], []
        for at, good in zip(uv, ok):
            if good:
                run.append((float(at[0]), float(at[1])))
            elif run:
                runs, run = runs + [run], []
        runs = [r for r in (_simplify(r, 0.004) for r in (runs + [run] if run else runs)) if len(r) > 1 and sum(math.dist(a, b) for a, b in zip(r, r[1:])) > 0.01]
        name = str(one.get("name") or "Line")
        if not runs:
            gone.append(name)
        elif ok.mean() < 0.9:
            notes.append(f"{name}: part of its line is behind other rock here, and is left out.")
        out_lines += [{"id": f"m{k + 1}" + ("abcdefghijklmnopqrstuvwxyz"[i % 26] if len(runs) > 1 else ""), "name": name, "from": "mesh", "on": True,
                       "pts": [[round(x, 4), round(y, 4)] for x, y in r]} for i, r in enumerate(runs)]
    if gone:
        notes.append("Not seen from here: " + ", ".join(gone) + ".")
    marked = []
    if holds:
        uv, ok = seen([h["p"] for h in holds], 0.5)
        marked = [(i, h, uv[i]) for i, h in enumerate(holds) if ok[i]]
        if len(marked) < len(holds):
            notes.append(f"{len(holds) - len(marked)} of {len(holds)} holds are behind other rock here, and are left out.")

    # the wall: a plane fitted to the rock the picture shows round what's to be covered
    uv, ok = seen(solid.pts)
    ok &= np.abs(solid.facing[:, 1]) < STEEP
    pts = [p for line in out_lines for p in line["pts"]] + [list(m[2]) for m in marked]
    if pts:
        lo, hi = np.min(pts, 0), np.max(pts, 0)
        room = np.maximum(0.25 * (hi - lo), 0.06)
        ok &= ((uv > lo - room) & (uv < hi + room)).all(1)
    T, C = _frame({"ahead": np.asarray(cam["ahead"], float)}), np.asarray(cam["eye"], float)
    rock = ((solid.pts[ok] - C) @ T.T) * mpu
    if len(rock) < 20:
        raise ValueError("too little of the wall can be seen from in front of it to plan on")
    normal, on, _ = fit_plane(rock)
    if normal @ on > 0:
        normal = -normal
    turn, lean = math.degrees(math.atan2(float(normal[0]), -float(normal[2]))), math.degrees(math.asin(max(-1.0, min(1.0, -float(normal[1])))))
    if abs(turn) > MOST_TURN:
        raise ValueError("the rock to be covered faces away from where it can be seen from")
    if not MOST_SLAB <= lean <= MOST_ROOF:
        # flatter than a flight's wall may be: planned over one as steep as may be, as the mesh itself is what's kept clear of
        lean = min(max(lean, MOST_SLAB), MOST_ROOF)
        t, e = math.radians(turn), math.radians(lean)
        normal = np.array([math.sin(t) * math.cos(e), -math.sin(e), -math.cos(t) * math.cos(e)])
        notes.append("What's to be covered is nearly a roof or flat ground: photos from right under or over it may be missing.")
    stands_out = float(np.percentile((rock - on) @ normal, 95))
    middle = C + (T.T @ on) / mpu
    # the rock seen near that plane, as the flight's outline, and how high it goes, seen or not
    flat = uv[ok][np.abs((rock - on) @ normal) < max(2.0, stands_out + 0.5)]
    side = _in_picture(cam, solid.pts)[0][:, 0]
    level = (side > 0) & (side < 1) & (np.abs(solid.facing[:, 1]) < STEEP)
    eye_m = (float(C[1]) - solid.ground(middle, 4.0)) * mpu
    away = float(normal @ on + normal[1] * eye_m) / float(normal[2])
    if not away > 0.5:
        # a wall leaning back past where the picture's from: its foot is taken higher, where it's still ahead
        eye_m = max(0.0, (0.5 * float(normal[2]) - float(normal @ on)) / float(normal[1])) if abs(normal[1]) > 1e-6 else 0.0
        away = float(normal @ on + normal[1] * eye_m) / float(normal[2])
    if not away > 0.3:
        raise ValueError("no wall can be planned over from in front of it")
    top = float(np.percentile(solid.pts[level, 1], 99.5)) * mpu if level.any() else 0.0
    top = max(top - float(C[1]) * mpu + eye_m, 3.0)
    doc = {"face": not (out_lines or marked), "outline": _hull(flat), "top": {"kind": "height", "m": round(top, 1)}, "lines": out_lines, "scale": {"kind": "away", "m": round(away, 3)}, "foot": None,
           "holds": [{"id": str(h.get("id") if h.get("id") is not None else f"h{i + 1}"), "name": str(h.get("name") or f"{h.get('role') or 'hand'} {i + 1}"),
                      "at": [round(float(at[0]), 4), round(float(at[1]), 4)], "r_m": round(float(h.get("r_m") or 0.075), 3), "role": h.get("role") or "hand",
                      "from": "beta", "out_m": round(float(normal @ ((T @ (np.asarray(h["p"], float) - C)) * mpu - on)), 3), "on": True} for i, h, at in marked],
           "camera": {"hfov": cam["hfov"], "pitch": 0.0, "roll": 0.0, "turn": round(turn, 2), "lean": round(lean, 2), "eye_m": round(eye_m, 3)},
           "settings": {"relief_m": min(max(0.0, math.ceil(stands_out * 10) / 10), 3.0)}, "place": None}
    if solid.empty is not None:
        # the face and lines from about where the scouting drone was: little is known of what's behind that
        from flightplan import NUMBERS
        flown = (((np.argwhere(solid.empty == FLOWN) + 0.5) * solid.empty_size + solid.empty_low - C) @ T.T * mpu - on) @ normal
        far = math.floor(2 * float(np.percentile(flown, 40))) / 2 - doc["settings"]["relief_m"] if len(flown) else 0.0
        for k in ("face_away_m", "line_away_m"):
            usual, lo, _ = NUMBERS[k]
            doc["settings"][k] = max(lo, min(far, usual))
        notes.append("This is a rough shape from a scouting flight. The drone is kept to where that flight saw there was nothing, so parts it didn't see "
                     "from nearby may be missing: check the pictures of the plan.")
    if heading_deg is not None and place and place[0] is not None and place[1] is not None:
        lat, lng = float(place[0]), float(place[1])
        off = (C - (solid.pts.min(0) + solid.pts.max(0)) / 2) * mpu
        c, s = math.cos(math.radians(heading_deg)), math.sin(math.radians(heading_deg))
        north, east = -off[2] * c - off[0] * s, -off[2] * s + off[0] * c
        doc["place"] = {"lat": round(lat + north / 111320.0, 7), "lng": round(lng + east / (111320.0 * max(math.cos(math.radians(lat)), 1e-6)), 7),
                        "bearing": round((heading_deg + math.degrees(math.atan2(cam["ahead"][0], -cam["ahead"][2]))) % 360, 1)}
    return doc, {"turned": T.tolist(), "eye": C.tolist()}, notes


class Placed:
    """A mesh where one of its flights has it, in the flight frame.

    solid: its Solid. where: document()'s second. wall: the flight's wall (flightplan.wall_of()).
    """

    def __init__(self, solid: Solid, where: dict, wall: fg.Wall):
        self.mpu, self.cell = solid.mpu, solid.cell
        self.T, self.C = np.asarray(where["turned"], float), np.asarray(where["eye"], float)
        self.B, self.O = np.array([wall.along, wall.out, (0.0, 1.0, 0.0)], float), np.asarray(wall.origin, float)
        self.solid = solid
        self.least, self.wall, self.mid, self.round = 0.0, wall, (0.0, 0.0), None     # round: a boulder's flightplan._Round, to go round by

    def mesh(self, P) -> np.ndarray:
        """Places in the flight frame, in the mesh's coordinates."""
        return ((np.asarray(P, float).reshape(-1, 3) @ self.B + self.O) @ self.T) / self.mpu + self.C

    def near(self, P, least: float | None = None) -> np.ndarray:
        """How far places (flight frame) are from the rock or the ground, in metres; `least`: as Solid.near()'s."""
        return self.solid.near(self.mesh(P)) if least is None else self.solid.safe(self.mesh(P), least)

    def nearest(self, P) -> float:
        """The least of near(), exactly."""
        rough = self.near(P)
        some = self.mesh(np.asarray(P, float)[np.argsort(rough)[:40]])
        d = np.sqrt(((some[:, None].astype(np.float32) - self.solid.pts[None]) ** 2).sum(2).min()) * self.mpu
        return max(0.0, float(d) - self.cell * math.sqrt(3) / 2 - (0 if self.solid.empty is None else ROUGH_M))

    def off(self, p) -> float:
        return float(self.near([p], self.least)[0])

    def known(self, low_m: float, high_m: float) -> None:
        """For a scouted mesh: finds the cells of what was seen to be empty (`go`) that can be flown to from where the scouting
        drone was, `least` kept from the rock and from what wasn't seen, between two heights."""
        s = self.solid
        self.go = np.zeros(s.empty.shape, bool)
        cells = np.argwhere(s.empty > 0)
        at = self.flight((cells + 0.5) * s.empty_size + s.empty_low)
        good = (at[:, 2] >= low_m) & (at[:, 2] <= high_m)
        good[good] = self.near(at[good], self.least + CELL_SPARE_M) >= self.least + CELL_SPARE_M
        free = np.zeros_like(self.go)
        free[tuple(cells[good].T)] = True
        left = free & (s.empty == FLOWN)
        while left.any():       # where that's in parts with no way between, the biggest
            one, part = np.zeros_like(free), np.zeros_like(free)
            one[tuple(np.argwhere(left)[0])] = True
            for some in _spread(one, free):
                part |= some
            left &= ~part
            if part.sum() > self.go.sum():
                self.go = part

    def flight(self, M) -> np.ndarray:
        """Places in the mesh's coordinates, in the flight frame."""
        return (((np.asarray(M, float).reshape(-1, 3) - self.C) * self.mpu) @ self.T.T - self.O) @ self.B.T

    def _cells(self, P) -> tuple[np.ndarray, np.ndarray]:
        """The cells places (flight frame) are in, and whether each is one of `go`."""
        cell = np.floor((self.mesh(P) - self.solid.empty_low) / self.solid.empty_size).astype(int)
        inside = ((cell >= 0) & (cell < self.go.shape)).all(1)
        return cell, inside & self.go[tuple(np.where(inside[:, None], cell, 0).T)]

    def _through(self, a, b) -> list[tuple] | None:
        """way(), for a scouted mesh: the shortest through `go`'s cells, then straightened."""
        cell, good = self._cells([a, b])
        if not good.all():
            return None
        first, last = tuple(cell[0]), tuple(cell[1])
        begin = np.zeros_like(self.go)
        begin[last] = True
        steps = np.full(self.go.shape, -1, np.int32)
        for n, some in enumerate(_spread(begin, self.go)):
            steps[some] = n
            if some[first]:
                break
        else:
            return None
        at, by = first, [first]
        while steps[at] > 0:
            near = [tuple(at[k] + (d if k == axis else 0) for k in range(3)) for axis in range(3) for d in (1, -1)]
            at = next(q for q in near if all(0 <= x < n for x, n in zip(q, steps.shape)) and steps[q] == steps[at] - 1)
            by.append(at)
        points = [tuple(a), *(tuple(float(x) for x in p) for p in self.flight((np.array(by) + 0.5) * self.solid.empty_size + self.solid.empty_low)), tuple(b)]
        out, i = [], 0
        while i < len(points) - 1:      # on from each to the furthest that's straight ahead of it
            ahead = np.flatnonzero(self.clears(points[i], points[i + 1:]))
            if not len(ahead):
                return None
            i += 1 + int(ahead[-1])
            out.append(points[i])
        return out[:-1]

    def clear(self, a, b) -> bool:
        """Whether the straight way between two places keeps `least` from it."""
        return bool(self.clears(a, [b])[0])

    def clears(self, a, others: list) -> np.ndarray:
        """clear(), from one place to each of some."""
        a, others = np.asarray(a, float), np.asarray(others, float)
        steps = np.maximum(1, np.ceil(np.linalg.norm(others - a, axis=1) / WAY_STEP).astype(int))
        which = np.repeat(np.arange(len(others)), steps + 1)
        share = np.concatenate([np.arange(n + 1) / n for n in steps])[:, None]
        bad = self.near(a + (others[which] - a) * share, self.least - 0.02) < self.least - 0.02
        return np.bincount(which[bad], minlength=len(others)) == 0

    def way(self, a, b) -> list[tuple] | None:
        """Places to go by from a to b so that every leg is clear: out from the wall, along, and in again; [] where the
        straight way is clear, None where none was found. As flightplan._Round's."""
        if self.solid.empty is not None:
            return [] if self.clear(a, b) else self._through(a, b)
        by = self.round.way(a, b) if self.round else []
        if by is None or all(self.clear(p, q) for p, q in zip([a, *by], [*by, b])):
            return by
        if self.round:
            return None
        for k in range(1, 25):
            m = 0.5 * k
            for ways in (((0, m, 0),) * 2, ((0, m, m),) * 2, ((0, m, 0), (0, m, m)), ((0, m, m), (0, m, 0)), ((m, m, 0),) * 2, ((-m, m, 0),) * 2,
                         ((0, 0, m),) * 2, ((0, 0, 0), (0, m, 0)), ((0, m, 0), (0, 0, 0)), ((0, 0, 0), (0, m, m)), ((0, m, m), (0, 0, 0))):
                p, q = (tuple(x + d for x, d in zip(at, way)) for at, way in zip((a, b), ways))
                if self.clear(p, q) and self.clear(a, p) and self.clear(q, b):
                    return [x for x, end in ((p, a), (q, b)) if x != end]
        return None

    def back_off(self, passes: list[dict], drone: dict, st: dict) -> tuple[int, int]:
        """Moves each shot that's nearer the rock than clear_m, or that can't be flown to, off it, to the nearest place that's
        neither and still looks at what it's of; one with no such place is dropped.

        Returns:
            (how many were moved, how many dropped)
        """
        self.least, moved, lost = st["clear_m"], 0, 0
        if self.solid.empty is not None:
            self.known(st["low_m"], st["high_m"])
        else:
            reach = self.solid.open(self.least, self.C[1] + (self.O[1] + st["low_m"] - 0.5) / self.mpu)

        def ok(P):
            if self.solid.empty is not None:
                return self._cells(P)[1] & (self.near(P, self.least) >= self.least)
            at = self.mesh(P)
            cell = np.floor((at - self.solid.low) / self.solid.size).astype(int)
            most = np.array(reach.shape) - 1
            out = ((cell < 0) | (cell >= most)).any(1)      # further off than the grid goes
            for step in np.ndindex(2, 2, 2):
                out |= reach[tuple(np.clip(cell + step, 0, most).T)]
            return out & (self.solid.safe(at, self.least) >= self.least)
        flat = st["clear_m"] + st["relief_m"]
        shots = [q for p in passes for q in p["shots"]]
        bad = set(np.flatnonzero(~ok([(q["x"], q["y"], q["z"]) for q in shots])).tolist()) if shots else set()
        kept = []
        for i, q in enumerate(shots):
            if i not in bad:
                kept.append(q)
                continue
            _, _, ahead = fg.looking(q["turn"], q["tilt"])
            p = (q["x"], q["y"], q["z"])
            aim = q.get("target") or (self.wall.flight(*q["at"]) if q.get("at") else fg.add(p, ahead, 5.0))
            lo, hi = drone["tilt"]
            ways = [tuple(-x for x in ahead), (0.0, 1.0, 0.0), (0.0, 0.7071, 0.7071), (0.0, 0.0, 1.0)]
            if self.solid.empty is not None:        # what's behind may not have been seen: nearer, or lower, may be where it's known to be empty
                ways += [ahead, (0.0, 0.0, -1.0), (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0)]
            tries = [(k * BACK_STEP, fg.add(p, way, k * BACK_STEP)) for k in range(1, int(MOST_BACK / BACK_STEP) + 1)
                     for way in ways]
            tries = [t for t in tries if st["low_m"] <= t[1][2] <= st["high_m"] and self.wall.off(t[1]) >= flat]
            for (_, at), good in zip(tries, ok([t[1] for t in tries]) if tries else []):
                turn, tilt = fg.aim(at, aim)
                if good and lo <= tilt <= hi:
                    kept.append({**q, "x": at[0], "y": at[1], "z": at[2], "turn": turn, "tilt": tilt})
                    moved += 1
                    break
            else:
                kept.append(None)
                lost += 1
        n = 0
        for p in passes:
            m = len(p["shots"])
            p["shots"] = [q for q in kept[n:n + m] if q]
            n += m
        return moved, lost

    def start(self, start: dict, box: dict, shots: list[dict], drone: dict, st: dict) -> dict:
        """The flight's start, moved out until it's clear, and looking at the middle of what's covered."""
        q, middle = dict(start), self.wall.flight((box["s0"] + box["s1"]) / 2, (box["bottom"] + box["top"]) / 2)
        aims = [x["target"] for x in shots if x.get("target")]
        if aims:
            middle = tuple(float(x) for x in np.median(np.array(aims, float), 0))
        self.least, self.mid = st["clear_m"], middle[:2]
        p = (start["x"], start["y"], start["z"])
        if self.solid.empty is not None:
            if len(cells := np.argwhere(self.go)):
                at = self.flight((cells + 0.5) * self.solid.empty_size + self.solid.empty_low)
                p = tuple(float(x) for x in at[((at - p) ** 2).sum(1).argmin()])
        for k in range(200 if self.solid.empty is None else 0):
            p = (start["x"], start["y"] + 0.25 * k, start["z"])
            if self.off(p) >= self.least:
                break
            p = (start["x"], start["y"], min(start["z"] + 0.25 * k, st["high_m"]))
            if self.off(p) >= self.least:
                break
        turn, tilt = fg.aim(p, middle)
        lo, hi = drone["tilt"]
        return {**q, "x": p[0], "y": p[1], "z": p[2], "turn": turn, "tilt": min(max(tilt, lo), hi)}

    def camera(self, q: dict, hfov: float) -> dict:
        """A drone's camera at a place, in the mesh's coordinates, as rock.js draws from."""
        turned = [((np.asarray(v, float) @ self.B) @ self.T).tolist() for v in fg.looking(q["turn"], q["tilt"])]
        eye = self.mesh([(q["x"], q["y"], q["z"])])[0]
        return {"w": VIEW_W, "h": VIEW_H, "hfov": hfov, "eye": eye.tolist(), **dict(zip(("right", "up", "ahead"), turned))}

    def views(self, made: dict, drone: dict) -> list[dict]:
        """Where to draw the mesh from for a plan (flightplan.plan()'s), so that wherever the drone is on it a picture was
        drawn from near: [{x, y, z, turn, tilt, camera}], those round its start first."""
        hfov = 2 * math.degrees(math.atan(fg.field(drone)[0]))
        s = made["start"]
        places = [s, {**s, "y": s["y"] + 3.0}, {**s, "z": s["z"] + 2.0, "y": s["y"] + 1.0}]
        shots = [q for p in made["passes"] for q in p["shots"] if p["kind"] != "scenery"] + [q for q in ((made.get("follow") or {}).get("rail") or [])]
        for grown in (1.0, 1.4, 2.0, 2.8, 4.0, 6.0, 9.0):
            got = list(places)
            for q in shots:
                if all(math.dist((q["x"], q["y"], q["z"]), (v["x"], v["y"], v["z"])) > VIEW_M * grown
                       or math.hypot((q["turn"] - v["turn"] + 180) % 360 - 180, q["tilt"] - v["tilt"]) > VIEW_DEG * min(grown, 2.0) for v in got):
                    got.append(q)
            if len(got) <= MOST_VIEWS:
                break
        got = got[:MOST_VIEWS]
        return [{**{k: round(float(v[k]), 4) for k in ("x", "y", "z", "turn", "tilt")}, "camera": self.camera(v, round(hfov, 4))} for v in got]
