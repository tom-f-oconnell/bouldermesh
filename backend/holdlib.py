"""A gym's holds: each cut from a capture's mesh as what stands out from a wall panel, kept as a model in the gym's
library, and found again in later captures, so that a hold seen only from below is known all round.

A hold on a flat panel (gymwall.py) is a bump on it. Seen from in front, a bump is a picture: how far each spot of the
panel stands out. That height map, with which of its spots a camera really saw, is what a hold is known by here:

    cut()       the bumps on a mesh's panels, each a Hold: its height map (CELL metres a cell, the panel's own way up
                at the top), which cells were seen (a mesher fills what no photo saw with a guess: cells whose top no
                camera looked at aren't trusted), its piece of the mesh in its own frame, and its size. Not every
                bump is a hold (below)
    align()     one hold's map laid on another's: turned about the wall's normal and slid along the wall until they
                agree where both were seen. A hold is bolted on at any turn, so every turn is tried
    Library     a gym's holds as shapes (library.json, holds/<id>.npz and .glb). find() is the entry a hold is, if
                any; take() adds a hold as a new entry, or as one more sighting of an old one. Each sighting's own piece
                is kept (holds/<id>/<mesh>_<hold>.npz, in the entry's frame), and the entry's model is made of all
                those it may take (remodel(): merge())
    unseen()    which ways what isn't seen of a model faces: for asking the phone apps for closeups from those sides
                (captureplan.sides_for())

A hold's own frame: the origin on the wall where its middle is (z = 0 is the wall), +Z out of the wall, +Y up the wall
and +X to the right as it was when its model was captured, in metres; its faces are wound to face out of it. An entry is a shape; where one is set is a
sighting: its turn (anticlockwise seen from in front) and slide from the model. Holds of one shape in two colours are
one entry with two colours. Left- and right-handed versions of a shape are two entries, as no turn makes one the other.

Merging sightings (merge()). The sighting that saw most of a hold is the base: what its cameras saw is kept, and
each other sighting adds what it saw that's not already there (further than MERGE_M from it). The base's guesses (the
mesher's fill over what no photo saw) stay only where no other sighting saw anything near them. Nothing is stitched:
the pieces meet with seams of a few millimetres, which drawing and grip.py's samples don't mind. Which sightings an
entry may take is the caller's (Library's may_merge: on the site, editors approve those of captures not approved as
they come).

Bumps that aren't holds. Much of what a real gym's library was first given was its walls and its floor (The Post, Dec 7,
2026: of 44 entries its editor deleted 36, and 20 of those were no hold at all). Three kinds are told by their shape:

    slivers     a bump that stands out over TALL times its footprint's radius is something else seen edge on: the
                next wall where two meet, a kickboard from the floor's side, a hold on another panel (those deleted
                stood out 4.5 to 26 radii; the holds kept, 1.4 at most). cut() leaves them out
    swells      a bump with under FLAT_SHARE of its surface leaning FLAT_DEG from its wall has no sides: a seam where
                two sheets of wall meet, a fold in a mat (those deleted: 0 to 5%; the holds kept, 39% at least).
                Hold.flat says so, and gyms.run() leaves them out, but not on a board, nor one its capture's phone
                marked: from across a room a board's low wooden holds are meshed as smooth as a seam is
    cut short   a bump that stands out as far as a panel is looked out from (REACH_MOST, less REACH_EDGE) goes on
                beyond: the mat where it meets a kickboard, the next wall. cut() leaves them out (at The Post nothing
                else stood out over 24 cm: those five, 43 to 49)

And one bump is one hold (once()): a hold by the fold between two panels stands out from both, and is the hold of the
one it stands out least from. A training board's bottom row and its kickboard's top row were each cut from both (27 of
the TB1's bumps in one capture of it, Dec 8, 2026). Where it was cut from the wrong one alone (in pieces from its own),
it's told by where it is: off that panel's wall, over the other's (12 more).

What isn't handled: holds that touch (one bump: one hold); a hold on a volume too small to be a panel of its own (the
two are one bump); what's hidden under a lip (a height map only has the top of each spot: the model's mesh has the
rest, where a camera saw it); holds thinner than H_MIN.
"""
from __future__ import annotations

import json
import math
import os
import secrets
import struct
import time
from pathlib import Path

import gymwall

VERSION = 11    # 11: a board's hold at a site is never an entry seen set at another (find()), and the TB1's rows aren't a row low (boardholds.KICK_SURE); a mirrored board's holds either side of its middle are one entry, each seen mirrored from the other side, and one in its middle is seen mirrored too (its model as symmetric as the hold); 10: a model's pieces apart from the hold, and what floats in front of it, left out (tidy()); 2: the mesher's fill isn't counted as seen; 3: nor are the holes where nothing was meshed (gaps()); 4: sightings' pieces kept and merged; 5: slivers and swells aren't holds; 6: a bump stands out from the wall where it is (Level), each once across a fold, none cut short; 7: a hold's flat top isn't wall, nor is it cut from the next band of a wall that bows, and an entry an editor deleted stays what was deleted; 8: a board's bump with two of its grid's places on it is parted into as many holds, and the TB1's places between its grid's are sites; 9: a board's grid is bent to a mesh that bows
FILE = "library.json"
WAS_KEPT = 12           # a hold's models before its present one kept (holds/was/<id>.<model_v>.glb), the latest this many
CODE = os.environ.get("BOULDERMESH_COMMIT") or None    # the build this is (deploy/build.sh): kept with each entry and sighting it makes
CELL = 0.004            # a height map's cell, metres
H_MIN = 0.006           # a spot this far out from its panel is part of a hold: under it is the mesh's own roughness
PEAK_MIN = 0.010        # and a hold stands out at least this far somewhere
SEED_M = 0.03           # a board's site is on a bump that stands PEAK_MIN out within this of it (a grid is fitted to a centimetre or two),
PART_STEP = 0.002       # and a bump with two on it is parted by heights told this coarsely (_part())
ABOVE_M = 0.01          # a model's face further out than its map's top by this floats in front of the hold (a person, another surface): not it
APART_M = 0.003         # a piece of a model (its faces joined at a corner) this far from its biggest one is apart from it,
APART_MOST = 0.25       # and left out if under this share of the model's area; one under SPECK is left out wherever it is
SPECK = 0.02
CUT_M = 0.003           # a hold's model is the faces with a corner this far out: the wall round and under it is left out
AREA_MIN = 3e-4         # a hold's footprint, square metres: at least 3 square cm,
AREA_MOST = 0.6         # and at most this: bigger is the building
TALL = 4.0              # a bump standing out more than this many times its footprint's radius is no hold: another surface seen edge on
FLAT_DEG = 30.0         # a hold has sides: a bump with less of its surface leaning this far from its wall
FLAT_SHARE = 0.1        # than this share is a swell of the wall itself (Hold.flat)
REACH_MOST = 0.45       # what's further out from a panel than this isn't on it,
REACH_EDGE = 0.03       # and a bump that stands out to within this of that goes on beyond: not something on the panel
SHARED = 0.5            # a bump with this share of its faces in a lower one cut from a panel at an angle to its own is that one,
                        # seen from the side (once())
TOP_SHARE = 0.01        # how far a hold stands out is what this share of its footprint reaches (two cells at least), not its
                        # one highest spot: a mesh has stray spikes (height())
OWN = 0.5               # a bump with under this share of its footprint over its own panel's wall, and this much of it over the
                        # wall of a panel at an angle that it stands out less from, is something on that one (once())
VOLUME_R = 0.2          # a hold whose footprint is as big as a circle of this radius is a volume
SEEN_VIEWS = 2          # cameras that have to look at a face for it to count as seen
FILL_EDGE_M = 0.02      # a face with a side longer than this, and than FILL_TIMES the middle one of its panel's bumps' faces',
FILL_TIMES = 4.0        # and FILL_AREAS times the middle one's area, is the mesher's fill over what wasn't seen, not
FILL_AREAS = 25.0       # something seen (the first real holds' models were 26 to 56% such faces, and counted as seen)
SEEN_DEG = 72.0         # each from within this of square on to it
SEEN_FAR = 8.0          # and this near, metres
OPEN_M = 0.006          # an edge of the mesh with nothing beyond it, this far out from the wall, is a hole in a hold
FULL = 0.8              # a hold with this share of its surface seen is known all round
PER_CELL = 4            # points taken of the mesh for each cell of a height map
TOP_M = 0.002           # a cell's top was seen if a seen point of it is within this of its highest
SITE_SCORE = 1.5        # a hold at a board's site is the entry seen there before if their maps differ by no more than this
TURN_SLACK = 20.0       # degrees: a board's hold is set one way at its site, so a sighting there turned further than this from
                        # the entry's others there (or at the mirror site, mirrored) isn't it
SCORE_MOST = 1.0        # two holds are one shape if their maps differ by no more than this (score(): against what one hold's would),
ALLOW = 1.6             # which is this many times what one hold's maps from two captures differ by on average (expected())
IOU_LEAST = 0.7         # and their footprints, where both were seen, share this much
RING_M = 0.08           # the wall this far round a hold is what its heights are measured from
LEVEL_CELL = 0.15       # a panel isn't quite a plane: how far out its bare wall is, place by place, is read on squares this big,
                        # each with those round it (Level), and a bump is what stands out from that
COVER_LEAST = 0.45      # where at least this share of their footprints was seen in both
SIZE_RATIO = 1.45       # and only holds within this of each other in size are compared,
HEIGHT_RATIO = 1.7      # and this in how far they stand out (or HEIGHT_SLACK of each other)
HEIGHT_SLACK = 0.008
TRY_MOST = 8            # the entries nearest a hold in size that it's laid on
BETTER_BY = 0.1         # a hold is known better from its entry than from a sighting that saw this much less of it
BACK_Z = -0.7           # a guessed face facing this far into the wall is a hold's back, which no photo can see (unseen())
MERGE_M = 0.003         # a sighting's surface this near what's already in a merged model is already there (alignment is good
                        # to a millimetre or two along the wall), or twice its meshes' roughness if that's more


class Hold:
    """A bump cut from a mesh's panel.

    Attributes:
        id: its name in its capture ("h1", …). panel: the index of its panel in the capture's.
        at: (u, v) of its origin on the panel, metres. p: that point, in the mesh's frame (metres).
        H: its height map [n, n], metres above the panel: row i is (i - n // 2) * CELL up the wall from the origin,
            column j as far to the right. M: which cells were seen (a cell of bare wall counts as seen).
        V, F: its piece of the mesh, in its own frame. C: its vertices' colours (uint8), if its photos were read.
        r_m: the radius of a circle as big as its footprint. h_m: how far it stands out. seen: the share of its
            surface cameras saw. lab: its colour (CIELAB), if known. faces: its faces in the capture's mesh.
        S: which of its faces cameras saw (cut()'s, not the mesher's fill over what none did); None: all.
        rough: how rough its capture's mesh is (its panel's, gymwall.Panel.rough).
        lift: how far out from its panel's plane the wall just round it is, which its heights are measured from.
        spot: for one parted from a bump of several (cut()'s seeds), the seed it's the part of, (u, v) on its panel:
            where the board's grid has it, which its own middle may be centimetres off (it has some of what joined
            it to the next: a bridge of mesh, a skirt of wall); else None.
        open: the share of its whole surface that isn't there: holes in its piece of the mesh (gaps()).
    """

    def __init__(self, hid: str, panel: int, at, p, H, M, V, F, seen: float, faces=None, rough: float = 0.0, lift: float = 0.0,
                 open_share: float = 0.0):
        import numpy as np
        self.id, self.panel, self.at, self.p = hid, panel, (float(at[0]), float(at[1])), np.asarray(p, float)
        self.H, self.M = np.asarray(H, np.float32), np.asarray(M, bool)
        self.V, self.F, self.C, self.S = np.asarray(V, np.float32), np.asarray(F, np.int32), None, None
        foot = self.H > H_MIN
        self.area = float(foot.sum()) * CELL * CELL
        self.r_m = math.sqrt(self.area / math.pi)
        self.h_m = height(self.H)
        self.volume = float(self.H[foot].sum()) * CELL * CELL
        self.seen, self.lab, self.faces, self.rough, self.lift = float(seen), None, faces, float(rough), float(lift)
        self.spot = None
        self.open = float(open_share)
        self.cut = None     # what refine() needs of how cut() found it

    @property
    def kind(self) -> str:
        return "volume" if self.r_m >= VOLUME_R else "hold"

    @property
    def full(self) -> bool:
        return self.seen >= FULL

    @property
    def steep(self) -> float:
        """The share of its surface (its piece of the mesh, by area) that leans FLAT_DEG or more from its wall."""
        import numpy as np
        tri = self.V[self.F].astype(float)
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        twice = np.linalg.norm(n, axis=1)
        if not float(twice.sum()) > 0:
            return 0.0
        return float(twice[np.abs(n[:, 2]) < math.cos(math.radians(FLAT_DEG)) * twice].sum() / twice.sum())

    @property
    def flat(self) -> bool:
        """Whether it has no sides to speak of (FLAT_SHARE): a swell of the wall, not something on it."""
        return self.steep < FLAT_SHARE


# ---- cameras -------------------------------------------------------------------------------------------------------------

def _rotation(q):
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def cameras(cams: list[dict], metres_per_unit: float = 1.0) -> list[dict]:
    """A mesh's cameras (its cameras.json), in metres: [{name, R (world to camera), c (its centre), fx, fy, cx, cy, w, h}].
    A lens's distortion is left out: a hold's place in a photo is wanted to a few pixels only."""
    import numpy as np
    out = []
    for cam in cams or []:
        try:
            R = _rotation(cam["q"])
            c = -R.T @ np.asarray(cam["t"], float) * metres_per_unit
            lens = cam.get("lens") or {}
            par = [float(x) for x in lens.get("params") or []]
            w, h = float(lens.get("width") or 0), float(lens.get("height") or 0)
            if lens.get("model") in (1, 4, 5, 6) and len(par) >= 4:       # PINHOLE, OPENCV…: fx, fy, cx, cy
                fx, fy, cx, cy = par[:4]
            elif len(par) >= 3:                                            # SIMPLE_PINHOLE, SIMPLE_RADIAL, RADIAL: f, cx, cy
                fx, fy, cx, cy = par[0], par[0], par[1], par[2]
            else:
                fx = fy = cx = cy = 0.0
            out.append({"name": cam.get("name"), "R": R, "c": c, "fx": fx, "fy": fy, "cx": cx, "cy": cy, "w": w, "h": h})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def views(P, N, cams: list[dict]):
    """How many cameras look at each point of a surface (P, with its unit normal N) from within SEEN_DEG of square on,
    SEEN_FAR or nearer, with it in their picture. What's in the way isn't looked for."""
    import numpy as np
    P, N = np.asarray(P, float), np.asarray(N, float)
    count = np.zeros(len(P), np.int32)
    cos_most = math.cos(math.radians(SEEN_DEG))
    for cam in cams:
        d = cam["c"] - P
        far = np.linalg.norm(d, axis=1)
        ok = (far < SEEN_FAR) & ((d * N).sum(axis=1) > cos_most * far)
        if cam["fx"] > 0 and cam["w"] > 0:
            x = -d @ cam["R"].T
            z = np.maximum(x[:, 2], 1e-9)
            u, v = cam["fx"] * x[:, 0] / z + cam["cx"], cam["fy"] * x[:, 1] / z + cam["cy"]
            ok &= (x[:, 2] > 0.05) & (u >= 0) & (u < cam["w"]) & (v >= 0) & (v < cam["h"])
        count += ok
    return count


# ---- cutting holds from a mesh ---------------------------------------------------------------------------------------

def _points(V, F, faces, rng):
    """Points spread over some faces of a mesh, PER_CELL to each CELL of their area: (the points, each one's face)."""
    import numpy as np
    a, b, c = V[F[faces, 0]], V[F[faces, 1]], V[F[faces, 2]]
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    n = np.maximum(1, np.ceil(area / (CELL * CELL) * PER_CELL)).astype(np.int64)
    k = np.repeat(np.arange(len(faces)), n)
    r1, r2 = np.sqrt(rng.random(len(k))), rng.random(len(k))
    pts = (1 - r1)[:, None] * a[k] + (r1 * (1 - r2))[:, None] * b[k] + (r1 * r2)[:, None] * c[k]
    return np.vstack([pts, a, b, c]), np.concatenate([faces[k], faces, faces, faces])


def height(H) -> float:
    """How far a height map's hold stands out: what TOP_SHARE of its footprint reaches (two cells of it at least), not its
    highest cell, which may be a stray spike of the mesh's (a swell 1 cm high was a hold 10 cm tall for one, and matched
    as loosely as one that tall: the TB1's kickboard at The Post, Dec 8, 2026)."""
    import numpy as np
    H = np.asarray(H)
    foot = H[H > H_MIN]
    if len(foot) < 2:
        return float(H.max()) if H.size else 0.0
    k = max(2, int(round(TOP_SHARE * len(foot))))
    return float(np.partition(foot, len(foot) - k)[len(foot) - k])


class Level:
    """How far out from its plane a panel's bare wall is, place by place: the middle of it (by area) over squares of
    LEVEL_CELL and those round them, read between their middles. A long panel bows: the kickboard under the TB1 at
    The Post lay 7 mm behind its plane at one end and 7 mm in front at the other, more than H_MIN, so its feet were
    missed at one end and its wall was a bump at the other (Dec 8, 2026). The middle, not the mean: the foot of a
    hold counts as bare wall where it's low enough, and mustn't lift the wall round it. A square with no bare wall
    near has what the nearest have; a panel with none at all (one other captures lent) is level.

    A wall that bows more is found as several panels, planes a centimetre or two apart that each hold a band of it
    (gymwall.TOL), and a panel's own bare wall ends where the next one's begins though the wall goes on, often with
    a strip between that is neither's. So the bare wall of other panels at its angle counts as this one's where it's
    within MOST of its plane (`beside`): else what stands by the edge of a band is measured from the level of the
    band's last squares, a centimetre off where the wall falls away at 5 in 100, and the wall beyond is a low bump
    joining the holds on it (the TB1 at The Post, Dec 9, 2026).

    Args:
        u, v, h: where a panel's bare-wall faces are on it, and how far out (Panel.coords()). a: their areas.
        beside: the same (u, v, h, a) of the bare wall of other panels that lie at its angle, on this panel; or None.
    """
    STEP, MOST = 0.0005, 0.05       # how far out is told to half a millimetre, up to this far either way: two bands on from its own

    def __init__(self, u, v, h, a, beside=None):
        import numpy as np
        self.grid = np.zeros((1, 1))
        self.u0 = self.v0 = 0.0
        if not len(u):
            return
        if beside is not None and not len(beside[0]):
            beside = None
        us, vs = (np.concatenate([u, beside[0]]), np.concatenate([v, beside[1]])) if beside is not None else (u, v)
        self.u0, self.v0 = math.floor(float(np.min(us)) / LEVEL_CELL) * LEVEL_CELL, math.floor(float(np.min(vs)) / LEVEL_CELL) * LEVEL_CELL
        w, n = int((float(np.max(us)) - self.u0) / LEVEL_CELL) + 1, int((float(np.max(vs)) - self.v0) / LEVEL_CELL) + 1
        bins = int(round(2 * self.MOST / self.STEP))

        def counted(u, v, h, a):
            j, i = ((np.asarray(u) - self.u0) / LEVEL_CELL).astype(np.int64), ((np.asarray(v) - self.v0) / LEVEL_CELL).astype(np.int64)
            b = np.clip(((np.asarray(h) + self.MOST) / self.STEP).astype(np.int64), 0, bins - 1)
            return np.bincount((i * w + j) * bins + b, a, w * n * bins).reshape(n, w, bins)

        def round_it(x):
            p = np.pad(x, ((1, 1), (1, 1), (0, 0)))
            return sum(p[di:di + n, dj:dj + w] for di in range(3) for dj in range(3))

        def middle(hist):
            up = np.cumsum(hist, axis=2)
            half = 0.5 * up[:, :, -1]
            k = np.minimum((up < half[:, :, None]).sum(axis=2), bins - 1)       # the step the middle is in, and how far through it
            below = np.take_along_axis(up, np.maximum(k - 1, 0)[:, :, None], axis=2)[:, :, 0] * (k > 0)
            there = np.take_along_axis(hist, k[:, :, None], axis=2)[:, :, 0]
            return (k + np.clip((half - below) / np.maximum(there, 1e-12), 0, 1)) * self.STEP - self.MOST

        hist = round_it(counted(u, v, h, a) + (counted(*beside) if beside is not None else 0.0))
        for _ in range(max(w, n)):
            empty = hist.sum(axis=2) <= 0
            if not empty.any():
                break
            hist = np.where(empty[:, :, None], round_it(hist), hist)
        self.grid = middle(hist)

    def __call__(self, u, v):
        """How far out the wall is at (u, v) on the panel, metres."""
        import numpy as np
        n, w = self.grid.shape
        x = np.clip((np.asarray(u, float) - self.u0) / LEVEL_CELL - 0.5, 0, w - 1)
        y = np.clip((np.asarray(v, float) - self.v0) / LEVEL_CELL - 0.5, 0, n - 1)
        x0, y0 = np.minimum(x.astype(np.int64), max(w - 2, 0)), np.minimum(y.astype(np.int64), max(n - 2, 0))
        x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, n - 1)
        fx, fy = x - x0, y - y0
        g = self.grid
        return (g[y0, x0] * (1 - fx) + g[y0, x1] * fx) * (1 - fy) + (g[y1, x0] * (1 - fx) + g[y1, x1] * fx) * fy


def rims(V, F):
    """A mesh's edges with a face on one side only, as that face has them: (from, to) vertices, and the loop each is in.
    Corners in one place are one: a textured mesh's are split where its texture is cut."""
    import numpy as np
    _, first, inv = np.unique(np.asarray(V, np.float32), axis=0, return_index=True, return_inverse=True)
    F = first[inv.ravel()][F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    E = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    key = np.sort(E, axis=1)
    n = int(F.max()) + 1 if len(F) else 1
    _, inv, count = np.unique(key[:, 0].astype(np.int64) * n + key[:, 1], return_inverse=True, return_counts=True)
    E = E[count[inv.ravel()] == 1]
    root = {int(v): int(v) for v in E.ravel()}

    def top(v: int) -> int:
        while root[v] != v:
            root[v] = root[root[v]]
            v = root[v]
        return v
    for a, b in E.tolist():
        root[top(a)] = top(b)
    return E, np.array([top(int(a)) for a in E[:, 0]], np.int64)


def gaps(V, E, loop, h, mine, within):
    """About how much of a hold's surface isn't in its mesh, by the edges of the mesh's holes on it.

    A hole's area is the lesser of two: the loop filled across its middle, and a curtain from its edges on the hold
    straight back to the wall. The second is what there is for a mesh that just ends at the hold.

    Args:
        E, loop: rims() of the mesh. h: each edge's two ends' heights out from the wall [n, 2], metres.
        mine: which of the edges are on the hold. within: and which are near enough to be of a hole it has to itself.

    Returns:
        (square metres missing, the triangles [n, 3, 3] filling the holes the hold has to itself).
    """
    import numpy as np
    high = mine & (h.max(axis=1) > OPEN_M)
    area, fills = 0.0, []
    for k in np.unique(loop[high]):
        on, whole = high & (loop == k), loop == k
        curtain = float((np.linalg.norm(V[E[on, 0]] - V[E[on, 1]], axis=1) * np.maximum(h[on].mean(axis=1), 0)).sum())
        mid = V[E[whole].ravel()].mean(axis=0)
        fan = np.stack([V[E[whole, 0]], V[E[whole, 1]], np.repeat(mid[None], int(whole.sum()), axis=0)], axis=1)
        # a slit (a big triangle's side along many small ones') is a loop round nothing: its two sides cancel
        across = float(np.linalg.norm(np.cross(fan[:, 0] - mid, fan[:, 1] - mid).sum(axis=0)) / 2)
        area += min(curtain, across)
        if within[whole].all() and across > 2 * CELL * CELL:
            fills.append(fan)
    return area, np.concatenate(fills) if fills else np.zeros((0, 3, 3))


def cut(V, F, panels: list[gymwall.Panel], owner, cams: list[dict] | None = None, floors: bool = False,
        seeds: dict[int, "object"] | None = None) -> tuple[list[Hold], list[str]]:
    """The holds on a mesh's panels.

    Args:
        V, F: the mesh, metres. panels, owner: gymwall.panels()'s of it.
        cams: its cameras (cameras()), to say what of each hold was seen; None: all of it counts as seen.
        floors: bumps on floors count too (holds laid out on one to be captured).
        seeds: where a hold each is known to be, by panel ({index: [n, 2] (u, v) on it}: the sites of a board's grid,
            gyms.board_seeds()): a bump with two or more on it is parted into as many (_part()).

    Returns:
        (the holds, biggest first, named h1, h2, …; notes of what was left out and why). A bump that stands out over
        TALL times its footprint's radius is left out, and one that stands out as far as is looked (REACH_MOST). One
        with no sides (Hold.flat) is still returned: whether that's a hold is the caller's to say, which knows what
        the panel is and what its capture marked.
    """
    import numpy as np
    V, F, owner = np.asarray(V, float), np.asarray(F, np.int64), np.asarray(owner)
    C, N, A = gymwall.face_geometry(V, F)
    rng = np.random.default_rng(20261129)
    out: list[Hold] = []
    notes: list[str] = []
    open_edges, open_loop = rims(V, F)
    for k, pan in enumerate(panels):
        if pan.kind == "floor" and not floors:
            continue
        cu, cv, ch = pan.coords(C)
        grid, gu0, gv0 = pan.reach()
        hv = (V - pan.o) @ pan.n
        wall = np.flatnonzero(owner == k)
        beside = np.flatnonzero(np.isin(owner, [j for j, q in enumerate(panels) if j != k and abs(float(q.n @ pan.n)) > math.cos(math.radians(gymwall.PIECE_DEG))])
                                & gymwall.inside(grid, gu0, gv0, cu, cv) & (np.abs(ch) < Level.MOST))
        level = Level(cu[wall], cv[wall], ch[wall], A[wall], (cu[beside], cv[beside], ch[beside], A[beside]))
        fh = hv[F] - level(cu, cv)[:, None]     # each face's corners, out from the wall where it is
        cand = np.flatnonzero(((owner < 0) | (owner == k)) & gymwall.inside(grid, gu0, gv0, cu, cv) & (fh.max(axis=1) > H_MIN)
                              & (fh.min(axis=1) > -0.05) & (ch < REACH_MOST))
        if not len(cand):
            continue
        seen_face = np.ones(len(F), bool)
        if cams is not None:
            seen_face[cand] = views(C[cand], N[cand], cams) >= SEEN_VIEWS
        # the mesher's bridges over what no photo saw aren't seen, whichever cameras they face: big triangles from a
        # hold's crest down to the wall behind it, where the rest of the mesh is a millimetre or two fine. Big both
        # ways: a long sliver up a steep side is what a coarse mesh makes of something it did see
        tri = V[F[cand]]
        edge = np.linalg.norm(tri - tri[:, [1, 2, 0]], axis=2).max(axis=1)
        seen_face[cand[(edge > max(FILL_EDGE_M, FILL_TIMES * float(np.median(edge)))) & (A[cand] > FILL_AREAS * float(np.median(A[cand])))]] = False
        pts, face = _points(V, F, cand, rng)
        pu, pv, ph = pan.coords(pts)
        ph = ph - level(pu, pv)
        u0, v0 = math.floor(float(pu.min()) / CELL) * CELL - 4 * CELL, math.floor(float(pv.min()) / CELL) * CELL - 4 * CELL
        w, h = int((float(pu.max()) - u0) / CELL) + 5, int((float(pv.max()) - v0) / CELL) + 5
        if w * h > 60_000_000:
            notes.append(f"panel {pan.id}: too big to look over for holds ({w * CELL:.0f} m by {h * CELL:.0f} m)")
            continue
        cell = ((pv - v0) / CELL).astype(np.int64) * w + ((pu - u0) / CELL).astype(np.int64)
        top = np.zeros(w * h, np.float32)
        np.maximum.at(top, cell, ph.astype(np.float32))
        top_seen = np.zeros(w * h, np.float32)
        sees = seen_face[face]
        np.maximum.at(top_seen, cell[sees], ph[sees].astype(np.float32))
        filled = np.bincount(cell, minlength=w * h).reshape(h, w) > 0
        top, top_seen = top.reshape(h, w), top_seen.reshape(h, w)
        # a cell no point landed in, among cells some did: as high as those round it
        near = np.zeros((h, w), np.float32); nn = np.zeros((h, w), np.float32); near_seen = np.zeros((h, w), np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    src = (slice(max(0, -dy), h - max(0, dy)), slice(max(0, -dx), w - max(0, dx)))
                    dst = (slice(max(0, dy), h - max(0, -dy)), slice(max(0, dx), w - max(0, -dx)))
                    near[dst] += np.where(filled[src], top[src], 0); nn[dst] += filled[src]; near_seen[dst] += np.where(filled[src], top_seen[src], 0)
        gap = ~filled & (nn >= 5)
        top[gap] = near[gap] / nn[gap]; top_seen[gap] = near_seen[gap] / nn[gap]
        bump = top >= H_MIN
        lab, count = gymwall.label(gymwall.dilate(gymwall.erode(bump, 1), 1) & bump)
        if not count:
            continue
        middles = {}
        if seeds is not None and k in seeds and len(seeds[k]):
            lab, count, parted = _part(lab, count, top, np.asarray(seeds[k], float), u0, v0)
            if parted:
                middles = parted[2]
                notes.append(f"panel {pan.id}: {parted[0]} bump(s) parted into {parted[1]}: each had two or more of the board's sites on it")
        sizes = np.bincount(lab[lab >= 0], minlength=count)
        peaks = np.zeros(count, np.float32)
        np.maximum.at(peaks, lab[lab >= 0], top[lab >= 0])
        fj, fi = ((cu[cand] - u0) / CELL).astype(np.int64), ((cv[cand] - v0) / CELL).astype(np.int64)
        slivers = beyond = 0
        for piece in np.argsort(-sizes).tolist():
            area = float(sizes[piece]) * CELL * CELL
            if area < AREA_MIN or peaks[piece] < PEAK_MIN:
                continue
            if area > AREA_MOST:
                notes.append(f"panel {pan.id}: a bump of {area:.2f} square metres left out: too big to be a hold or a volume")
                continue
            ii, jj = np.nonzero(lab == piece)
            i0, i1, j0, j1 = max(0, int(ii.min()) - 3), min(h, int(ii.max()) + 4), max(0, int(jj.min()) - 3), min(w, int(jj.max()) + 4)
            core = lab[i0:i1, j0:j1] == piece
            mine = gymwall.dilate(core, 2) & bump[i0:i1, j0:j1] & ((lab[i0:i1, j0:j1] == piece) | (lab[i0:i1, j0:j1] < 0))
            tops = np.where(mine, top[i0:i1, j0:j1], 0.0)
            mi, mj = np.nonzero(mine)
            wgt = tops[mi, mj]
            ci, cj = int(round(float((mi * wgt).sum() / wgt.sum()))), int(round(float((mj * wgt).sum() / wgt.sum())))
            half = int(math.ceil(float(np.hypot(mi - ci, mj - cj).max()))) + 3
            n = 2 * half + 1
            H, M = np.zeros((n, n), np.float32), np.ones((n, n), bool)
            ys, xs = np.arange(n) + ci - half, np.arange(n) + cj - half
            oky, okx = (ys >= 0) & (ys < mine.shape[0]), (xs >= 0) & (xs < mine.shape[1])
            sub = np.ix_(ys[oky], xs[okx]); to = np.ix_(np.flatnonzero(oky), np.flatnonzero(okx))
            H[to] = tops[sub]
            M[to] = np.where(mine[sub], top_seen[i0:i1, j0:j1][sub] >= top[i0:i1, j0:j1][sub] - TOP_M, ~bump[i0:i1, j0:j1][sub])     # another hold's cells: not known
            at = (u0 + (j0 + cj + 0.5) * CELL, v0 + (i0 + ci + 0.5) * CELL)
            # its heights are from the wall just round it, not from the whole panel's plane: a panel bows, and a
            # plane fitted to all of it can be a few millimetres off here. With too little wall round it to say, from
            # the panel's level here, as its cells' are so far
            ring = wall[(np.abs(cu[wall] - at[0]) < half * CELL + RING_M) & (np.abs(cv[wall] - at[1]) < half * CELL + RING_M)]
            lift = np.array([0.0, 0.0, float(level(at[0], at[1]))])
            if len(ring) >= 12:
                G = np.stack([cu[ring] - at[0], cv[ring] - at[1], np.ones(len(ring))], axis=1) * np.sqrt(A[ring])[:, None]
                got = np.linalg.lstsq(G, ch[ring] * np.sqrt(A[ring]), rcond=None)[0]
                if abs(got[2]) < 2 * gymwall.TOL and abs(got[0]) < 0.15 and abs(got[1]) < 0.15:
                    lift = got
                    axis = (np.arange(n) - half) * CELL
                    here = level(at[0] + np.tile(axis[None, :], (n, 1)), at[1] + np.tile(axis[:, None], (1, n)))
                    H = np.where(H > 0, np.maximum(H + here - (lift[0] * axis[None, :] + lift[1] * axis[:, None] + lift[2]), 0.0), 0.0).astype(np.float32)
            r_m = math.sqrt(float((H > H_MIN).sum()) * CELL * CELL / math.pi)       # as Hold has it
            if r_m > 0 and height(H) > TALL * r_m:
                slivers += 1
                continue
            if height(H) >= REACH_MOST - REACH_EDGE:
                beyond += 1
                continue
            near_it = gymwall.dilate(mine, 1)
            fi_l, fj_l = fi - i0, fj - j0
            inside = (fi_l >= 0) & (fi_l < mine.shape[0]) & (fj_l >= 0) & (fj_l < mine.shape[1])
            own = np.zeros(len(cand), bool)
            own[inside] = near_it[fi_l[inside], fj_l[inside]]
            faces = cand[own & (fh[cand].max(axis=1) > CUT_M)]
            if not len(faces):
                continue
            used, inv = np.unique(F[faces].ravel(), return_inverse=True)
            vu, vv, vh = pan.coords(V[used])
            local = np.stack([vu - at[0], vv - at[1], vh - (lift[0] * (vu - at[0]) + lift[1] * (vv - at[1]) + lift[2])], axis=1)
            own_area = max(float(A[faces].sum()), 1e-12)
            missing, M = _missing(V, pan, open_edges, open_loop, at, lift, near_it, (i0, j0, u0, v0), half, H, M)
            seen = float(A[faces][seen_face[faces]].sum() / (own_area + missing))
            tri = inv.reshape(-1, 3)
            if float((N[faces] @ pan.n * A[faces]).sum()) < 0:      # a mesh wound inside out: a model's faces face out of the hold
                tri = tri[:, ::-1]
            out.append(Hold("", k, at, pan.point(at[0], at[1], lift[2]), H, M, local, tri, seen, faces, pan.rough, lift[2], missing / (own_area + missing)))
            out[-1].S = seen_face[faces]
            if piece in middles:
                out[-1].spot = (u0 + (middles[piece][1] + 0.5) * CELL, v0 + (middles[piece][0] + 0.5) * CELL)
            out[-1].cut = {"near": near_it, "origin": (u0 + j0 * CELL, v0 + i0 * CELL), "lift": lift, "missing": missing, "level": level}     # for refine()
        if slivers:
            notes.append(f"panel {pan.id}: {slivers} bump(s) left out: each stands out over {TALL:g} times as far as its footprint's radius, "
                         "so it's something else seen edge on (another wall, or what's on one), not a hold on this panel")
        if beyond:
            notes.append(f"panel {pan.id}: {beyond} bump(s) left out: each stands out {REACH_MOST - REACH_EDGE:g} m or more, as far as is looked, "
                         "so it goes on beyond (a floor, another wall), and isn't something on this panel")
    out.sort(key=lambda hold: -hold.area)
    for i, hold in enumerate(out):
        hold.id = f"h{i + 1}"
    return out, notes


def _part(lab, count: int, top, seeds, u0: float, v0: float) -> tuple:
    """Parts the bumps that have two or more seeds on them, a part a seed.

    A seed is on a bump where the bump stands PEAK_MIN out within SEED_M of it (a hold covers its own bolt; the skirt
    of a neighbour over an empty site doesn't count). Such a bump's cells are then shared out from those spots
    downhill, the highest cells first (heights told to PART_STEP, so that across a top as flat as the mesh's
    roughness it's the nearer seed's): the parts meet in the dip between two holds where there's one, and half way
    between their seeds where the mesh never dips (holds that touch, or a coarse mesh's bridge from one to the next).

    Args:
        lab, count: each cell's bump (-1: none), and how many there are. top: each cell's height.
        seeds: [n, 2] (u, v). u0, v0: where the grid's first cell starts.

    Returns:
        (lab, count) with those parted, and (how many were, into how many, {part: its seed's cell}) or None.
    """
    import heapq

    import numpy as np
    h, w = lab.shape
    r = int(round(SEED_M / CELL))
    marks: dict[int, list] = {}     # {bump: [its seeds' cells]}
    for su, sv in seeds:
        j, i = int((su - u0) / CELL), int((sv - v0) / CELL)
        i0, i1, j0, j1 = max(0, i - r), min(h, i + r + 1), max(0, j - r), min(w, j + r + 1)
        if i0 >= i1 or j0 >= j1:
            continue
        ii, jj = np.mgrid[i0:i1, j0:j1]
        ok = ((ii - i) ** 2 + (jj - j) ** 2 <= r * r) & (lab[i0:i1, j0:j1] >= 0) & (top[i0:i1, j0:j1] >= PEAK_MIN)
        if not ok.any():
            continue
        of = lab[i0:i1, j0:j1][ok]
        bump = int(np.bincount(of).argmax())
        marks.setdefault(bump, []).append((ii[ok][of == bump], jj[ok][of == bump], (i, j)))
    lab = lab.copy()
    bumps = parts = 0
    middles: dict[int, tuple[int, int]] = {}
    for bump, its in marks.items():
        if len(its) < 2:
            continue
        ii, jj = np.nonzero(lab == bump)
        i0, j0 = int(ii.min()), int(jj.min())
        mine = np.zeros((int(ii.max()) - i0 + 1, int(jj.max()) - j0 + 1), bool)
        mine[ii - i0, jj - j0] = True
        level = np.round(top[i0:i0 + mine.shape[0], j0:j0 + mine.shape[1]] / PART_STEP).astype(np.int64)
        part = np.full(mine.shape, -1, np.int64)
        heap, n = [], 0
        for which, (si, sj, _) in enumerate(its):
            for a, b in zip((si - i0).tolist(), (sj - j0).tolist()):
                if part[a, b] < 0:
                    part[a, b] = which
                    heap.append((-int(level[a, b]), n, a, b))
                    n += 1
        heapq.heapify(heap)
        while heap:
            _, _, a, b = heapq.heappop(heap)
            for c, d in ((a - 1, b), (a + 1, b), (a, b - 1), (a, b + 1)):
                if 0 <= c < mine.shape[0] and 0 <= d < mine.shape[1] and mine[c, d] and part[c, d] < 0:
                    part[c, d] = part[a, b]
                    heapq.heappush(heap, (-int(level[c, d]), n, c, d))
                    n += 1
        got = part[ii - i0, jj - j0]
        middles[bump] = its[0][2]
        for which in range(1, len(its)):
            lab[ii[got == which], jj[got == which]] = count
            middles[count] = its[which][2]
            count += 1
        bumps, parts = bumps + 1, parts + len(its)
    return lab, count, ((bumps, parts, middles) if bumps else None)


def refine(holds: list[Hold], panels: list[gymwall.Panel], V, F, cams: list[dict] | None = None, chunk: int = 1_000_000,
           keep: bool = False) -> int:
    """Each hold's piece of the mesh cut again, as cut() would, from another version of the mesh with more faces (the
    capture's own, where cut() was given a simplified copy, as too big to look over whole: its holds are found on the
    copy, and their models made of every face): the faces with their middle where the hold's map is and a corner
    CUT_M out from its panel. Their height maps stay as found. Returns how many were cut again.

    Args:
        V, F: the mesh, metres, in the same frame as cut()'s. cams: as cut()'s. chunk: faces looked at at a time.
        keep: keep what cut() found of each hold's place (Hold.cut), for it to be cut again from yet another mesh
            (a hold's own detail mesh: gyms.run()'s details); else it's let go.
    """
    import numpy as np
    V, F = np.asarray(V, np.float32), np.asarray(F)
    todo: dict[int, list[Hold]] = {}
    for h in holds:
        if getattr(h, "cut", None) is not None:
            todo.setdefault(h.panel, []).append(h)
    got: dict[int, list] = {id(h): [] for hs in todo.values() for h in hs}
    for k, hs in todo.items():
        pan = panels[k]
        hv = ((V - pan.o.astype(np.float32)) @ pan.n.astype(np.float32))
        level = hs[0].cut["level"]      # the panel's, as cut() had it: what stands out, stands out from that
        slack = float(np.abs(level.grid).max())
        boxes = []
        for h in hs:
            near, (ou, ov) = h.cut["near"], h.cut["origin"]
            boxes.append((ou, ov, ou + near.shape[1] * CELL, ov + near.shape[0] * CELL))
        lo, hi = np.min([b[:2] for b in boxes], axis=0), np.max([b[2:] for b in boxes], axis=0)
        for f0 in range(0, len(F), chunk):
            f = F[f0:f0 + chunk]
            fh = hv[f]
            ok = (fh.max(axis=1) > H_MIN - slack) & (fh.min(axis=1) > -0.05 - slack)
            idx = np.flatnonzero(ok)
            if not len(idx):
                continue
            cu, cv, _ = pan.coords(V[f[idx]].mean(axis=1))
            box = (cu >= lo[0]) & (cu < hi[0]) & (cv >= lo[1]) & (cv < hi[1])
            idx, cu, cv = idx[box], cu[box], cv[box]
            fh = fh[idx] - level(cu, cv)[:, None].astype(np.float32)
            ok = (fh.max(axis=1) > H_MIN) & (fh.min(axis=1) > -0.05)
            idx, cu, cv, fh = idx[ok], cu[ok], cv[ok], fh[ok]
            for h, (ou, ov, u1, v1) in zip(hs, boxes):
                inb = np.flatnonzero((cu >= ou) & (cu < u1) & (cv >= ov) & (cv < v1))
                if not len(inb):
                    continue
                near = h.cut["near"]
                fi, fj = ((cv[inb] - ov) / CELL).astype(np.int64), ((cu[inb] - ou) / CELL).astype(np.int64)
                inside = (fi >= 0) & (fi < near.shape[0]) & (fj >= 0) & (fj < near.shape[1])
                inb = inb[inside][near[fi[inside], fj[inside]]]
                got[id(h)].append(f0 + idx[inb][fh[inb].max(axis=1) > CUT_M])
    n = 0
    for hs in todo.values():
        for h in hs:
            faces = np.concatenate(got[id(h)]) if got[id(h)] else np.zeros(0, np.int64)
            sl, missing = h.cut["lift"], h.cut["missing"]
            if not keep:
                h.cut = None
            if not len(faces):
                continue
            pan = panels[h.panel]
            used, inv = np.unique(F[faces].ravel(), return_inverse=True)
            P = V[used].astype(float)
            tri = inv.reshape(-1, 3)
            a, b, c = P[tri[:, 0]], P[tri[:, 1]], P[tri[:, 2]]
            cross = np.cross(b - a, c - a)
            A = np.linalg.norm(cross, axis=1) / 2
            N = cross / np.maximum(2 * A, 1e-18)[:, None]
            seen_face = np.ones(len(faces), bool)
            if cams is not None:
                seen_face = views((a + b + c) / 3, N, cams) >= SEEN_VIEWS
            edge = np.linalg.norm(np.stack([b - a, c - b, a - c], axis=1), axis=2).max(axis=1)
            seen_face[(edge > max(FILL_EDGE_M, FILL_TIMES * float(np.median(edge)))) & (A > FILL_AREAS * float(np.median(A)))] = False
            vu, vv, vh = pan.coords(P)
            own_area = max(float(A.sum()), 1e-12)
            local = np.stack([vu - h.at[0], vv - h.at[1], vh - (sl[0] * (vu - h.at[0]) + sl[1] * (vv - h.at[1]) + sl[2])], axis=1)
            if float((N @ pan.n * A).sum()) < 0:
                tri = tri[:, ::-1]
            h.V, h.F, h.S, h.faces = local.astype(np.float32), tri.astype(np.int32), seen_face, faces
            h.seen = float(A[seen_face].sum() / (own_area + missing))
            h.open = missing / (own_area + missing)
            n += 1
    return n


def _missing(V, pan, E, loop, at, lift, near, origin, half: int, H, M):
    """The area of a hold's holes (gaps()), and its map of what was seen with the cells over them not seen."""
    import numpy as np
    if not len(E):
        return 0.0, M
    i0, j0, u0, v0 = origin
    u, v, h = pan.coords(V[E.ravel()])
    h = (h - (lift[0] * (u - at[0]) + lift[1] * (v - at[1]) + lift[2])).reshape(-1, 2)
    mid = V[E].mean(axis=1)
    mu, mv, mh = pan.coords(mid)
    reach = (half + 2) * CELL
    close = (np.abs(mu - at[0]) < reach) & (np.abs(mv - at[1]) < reach) & (h.max(axis=1) < REACH_MOST) & (h.min(axis=1) > -0.05)
    fi, fj = np.floor((mv - v0) / CELL).astype(np.int64) - i0, np.floor((mu - u0) / CELL).astype(np.int64) - j0
    ok = close & (fi >= 0) & (fi < near.shape[0]) & (fj >= 0) & (fj < near.shape[1])
    on = np.zeros(len(E), bool)
    grown = gymwall.dilate(near, 1)
    on[ok] = grown[fi[ok], fj[ok]]
    low = close & (h.max(axis=1) <= OPEN_M)      # a hole's edge on the wall at the hold's foot is the hold's too
    area, fan = gaps(V, E, loop, h, on | low, (np.abs(mu - at[0]) < 2.5 * reach) & (np.abs(mv - at[1]) < 2.5 * reach))
    if len(fan):
        n = M.shape[0]
        M = M.copy()
        t = np.linspace(0, 1, 12)
        a, b = [x.ravel() for x in np.meshgrid(t, t)]
        keep = a + b <= 1
        a, b = a[keep], b[keep]
        P = (fan[:, None, 0] * (1 - a - b)[None, :, None] + fan[:, None, 1] * a[None, :, None] + fan[:, None, 2] * b[None, :, None]).reshape(-1, 3)
        pu, pv, _ = pan.coords(P)
        i, j = np.round((pv - at[1]) / CELL).astype(np.int64) + n // 2, np.round((pu - at[0]) / CELL).astype(np.int64) + n // 2
        ok = (i >= 0) & (i < n) & (j >= 0) & (j < n)
        i, j = i[ok], j[ok]
        bare = H[i, j] <= 0
        M[i[bare], j[bare]] = False
    return area, M


# ---- colour ----------------------------------------------------------------------------------------------------------

def rgb_to_lab(rgb):
    """sRGB (0-255) to CIELAB (D65), as the apps' Picture.rgbToLab()."""
    import numpy as np
    c = np.asarray(rgb, float) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    x = (0.4124 * lin[..., 0] + 0.3576 * lin[..., 1] + 0.1805 * lin[..., 2]) / 0.95047
    y = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    z = (0.0193 * lin[..., 0] + 0.1192 * lin[..., 1] + 0.9505 * lin[..., 2]) / 1.08883
    f = lambda t: np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16.0 / 116)  # noqa: E731
    fx, fy, fz = f(x), f(y), f(z)
    return np.stack([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)], axis=-1)


def lab_to_hex(lab) -> str:
    l, a, b = (float(x) for x in lab)
    fy = (l + 16) / 116; fx = fy + a / 500; fz = fy - b / 200
    inv = lambda t: t ** 3 if t ** 3 > 0.008856 else (t - 16.0 / 116) / 7.787  # noqa: E731
    x, y, z = inv(fx) * 0.95047, inv(fy), inv(fz) * 1.08883
    out = "#"
    for c in (3.2406 * x - 1.5372 * y - 0.4986 * z, -0.9689 * x + 1.8758 * y + 0.0415 * z, 0.0557 * x - 0.2040 * y + 1.0570 * z):
        s = 12.92 * c if c <= 0.0031308 else 1.055 * max(c, 0.0) ** (1 / 2.4) - 0.055
        out += f"{min(255, max(0, int(s * 255))):02x}"
    return out


def colour_name(lab) -> str:
    """What a colour is called, roughly, as the apps' HoldColour.nameOf()."""
    l, a, b = (float(x) for x in lab)
    c = math.hypot(a, b)
    if c < 13.0:
        return "black" if l < 30 else "white" if l > 78 else "grey"
    h = math.degrees(math.atan2(b, a)) % 360
    if h < 20 or h >= 345:
        return "pink" if l > 62 else "red"
    if h < 55:
        return "pink" if l > 70 and c < 50 else "brown" if l < 35 and c < 30 else "red"
    if h < 85:
        return "brown" if l < 45 and c < 40 else "orange"
    if h < 125:
        return "yellow"
    if h < 175:
        return "green"
    if h < 225:
        return "teal"
    if h < 295:
        return "blue"
    return "pink" if l > 60 else "purple"


def once(holds: list[Hold], panels: list[gymwall.Panel]) -> list[Hold]:
    """Each bump once, named again where any goes.

    One cut from two panels lying one over the other, parallel (gymwall.SAME_DEG), is one hold, kept as cut from the
    one it stands out most from (the wall behind), biggest first. A board's flat wooden holds were found as a plane of
    their own 2 cm in front of it, and its holds cut again from that (the TB1 at The Post: 43 of 310 holds twice, Dec
    7, 2026); doubles()'s, of what was kept of a mesh before this. Unless the wall round it is nearer the other's
    plane, by H_MIN and more (Hold.lift): two such panels are then two bands of one wall that bows, and the hold is on
    the band whose wall is round it. From the other its foot is that band's bare wall, so it's cut short, or it's cut
    with the strip of wall between the bands that is neither's, and its neighbours with it.

    One cut from two panels at an angle is the hold of the panel it stands out least from, the one it's on: by a fold
    (a board's bottom row, over its kickboard) it stands out from the other panel too, seen from the side and taller.
    Those are told by the faces of the mesh they share: SHARED of the taller one's are the lower one's too.

    And one cut from a panel it isn't on at all goes: under OWN of its footprint over that panel's wall (it's in the
    margin round it), and OWN of it over the wall of a wall panel at an angle that it's nearer to. The hold it is may
    have been cut from its own panel in pieces, or not at all: from the side it's no model of it either way.
    """
    import numpy as np
    near = math.cos(math.radians(gymwall.SAME_DEG))
    kept: list[Hold] = []
    for h in sorted(holds, key=lambda h: -h.h_m):
        same = [o for o in kept if o.panel != h.panel and abs(float(panels[o.panel].n @ panels[h.panel].n)) >= near
                and float(np.linalg.norm(h.p - o.p)) <= max(h.r_m, o.r_m)]
        if same and all(abs(o.lift) >= abs(h.lift) + H_MIN for o in same):
            kept = [o for o in kept if not any(o is x for x in same)]
            same = []
        if not same:
            kept.append(h)
    with_faces = [h for h in kept if h.faces is not None and len(h.faces)]
    if len({h.panel for h in with_faces}) > 1:
        of = np.concatenate([np.full(len(h.faces), i, np.int64) for i, h in enumerate(with_faces)])
        face = np.concatenate([np.asarray(h.faces, np.int64) for h in with_faces])
        order = np.argsort(face, kind="stable")
        of, face = of[order], face[order]
        start = np.flatnonzero(np.r_[True, face[1:] != face[:-1]])
        many = np.diff(np.r_[start, len(face)])
        shared: dict[int, dict[int, int]] = {}      # {a hold: {another: how many faces are both's}}
        for s0, n in zip(start[many > 1].tolist(), many[many > 1].tolist()):
            its = of[s0:s0 + n].tolist()
            for a in its:
                for b in its:
                    if a != b:
                        shared.setdefault(a, {})[b] = shared.get(a, {}).get(b, 0) + 1
        gone: set[int] = set()
        for a in sorted(shared, key=lambda i: with_faces[i].h_m):       # the lowest first: it stays
            h = with_faces[a]
            if any(n >= SHARED * len(h.faces) and b not in gone and with_faces[b].h_m < h.h_m and with_faces[b].panel != h.panel
                   and abs(float(panels[with_faces[b].panel].n @ panels[h.panel].n)) < near for b, n in shared[a].items()):
                gone.add(a)
        kept = [h for h in kept if not any(h is with_faces[a] for a in gone)]
    walls: dict[int, tuple] = {}        # each panel's bare wall and the wall under its holds, as asked for

    def wall(k: int) -> tuple:
        if k not in walls:
            walls[k] = panels[k].reach(0)
        return walls[k]

    beside = []
    for h in kept:
        pan = panels[h.panel]
        ii, jj = np.nonzero(np.asarray(h.H) > H_MIN)
        if not len(ii):
            continue
        half = h.H.shape[0] // 2
        u, v, out = h.at[0] + (jj - half) * CELL, h.at[1] + (ii - half) * CELL, np.asarray(h.H, float)[ii, jj]
        if float(gymwall.inside(*wall(h.panel), u, v).mean()) >= OWN:
            continue
        P = pan.point(u, v, out + h.lift)
        for k, q in enumerate(panels):
            if k == h.panel or q.kind != "wall" or abs(float(q.n @ pan.n)) >= near:
                continue
            qu, qv, qh = q.coords(P)
            if float(np.median(qh)) < float(np.median(out)) and float((gymwall.inside(*wall(k), qu, qv) & (qh > -gymwall.TOL)).mean()) >= OWN:
                beside.append(h)
                break
    kept = [h for h in kept if not any(h is b for b in beside)]
    if len(kept) == len(holds):
        return holds
    kept = [h for h in holds if any(h is k for k in kept)]       # in the order they were, biggest first
    for i, h in enumerate(kept):
        h.id = f"h{i + 1}"
    return kept


def doubles(rec: dict) -> int:
    """How many of a mesh's holds, as gyms.run() kept them, are a hold cut a second time, from a panel over another
    (once()'s)."""
    import numpy as np
    pans = {p["id"]: np.asarray(p["n"], float) for p in [*(rec.get("panels") or []), *(rec.get("lent") or [])]}
    mpu, near = float(rec.get("metres_per_unit") or 1.0), math.cos(math.radians(gymwall.SAME_DEG))
    hs = [h for h in rec.get("holds") or [] if h.get("panel") in pans]
    n = 0
    for i, a in enumerate(hs):
        for b in hs[:i]:
            if a["panel"] != b["panel"] and abs(float(pans[a["panel"]] @ pans[b["panel"]])) >= near \
                    and float(np.linalg.norm(np.subtract(a["p"], b["p"]))) * mpu <= max(a["r_m"], b["r_m"]):
                n += 1
                break
    return n


def paint(holds: list[Hold], panels: list[gymwall.Panel], cams: list[dict], photos: Path, most: int = 4, log=None) -> int:
    """Colour each hold's vertices from the photos that see it best (up to `most` each), and give it its colour: the
    middle one of its vertices standing out from the wall. Returns how many were coloured. Needs PIL; a hold none of
    whose photos can be read is left as it was."""
    import numpy as np
    try:
        from PIL import Image
    except ImportError:
        return 0
    kept: dict[str, "object"] = {}

    def picture(name: str):
        if name not in kept:
            if len(kept) >= 6:
                kept.pop(next(iter(kept)))
            try:
                with Image.open(Path(photos) / name) as im:
                    kept[name] = np.asarray(im.convert("RGB"))
            except (OSError, ValueError):
                kept[name] = None
        return kept[name]
    done = 0
    usable = [c for c in cams if c["fx"] > 0 and c["w"] > 0 and c.get("name")]
    for hold in holds:
        pan = panels[hold.panel]
        world = pan.point(hold.V[:, 0] + hold.at[0], hold.V[:, 1] + hold.at[1], hold.V[:, 2])
        nv = np.zeros((len(hold.V), 3))
        a, b, c = hold.V[hold.F[:, 0]], hold.V[hold.F[:, 1]], hold.V[hold.F[:, 2]]
        fn = np.cross(b - a, c - a)
        for j in range(3):
            np.add.at(nv, hold.F[:, j], fn)
        nv = nv / np.maximum(np.linalg.norm(nv, axis=1, keepdims=True), 1e-12)
        nworld = np.multiply.outer(nv[:, 0], pan.u) + np.multiply.outer(nv[:, 1], pan.v) + np.multiply.outer(nv[:, 2], pan.n)
        scored = []
        for cam in usable:
            d = cam["c"] - world
            far = np.linalg.norm(d, axis=1)
            x = -d @ cam["R"].T
            z = np.maximum(x[:, 2], 1e-9)
            u, v = cam["fx"] * x[:, 0] / z + cam["cx"], cam["fy"] * x[:, 1] / z + cam["cy"]
            ok = (x[:, 2] > 0.05) & (u >= 0) & (u < cam["w"] - 1) & (v >= 0) & (v < cam["h"] - 1) & (far < SEEN_FAR)
            if ok.mean() < 0.5:
                continue
            facing = np.where(ok, np.clip((d * nworld).sum(axis=1) / np.maximum(far, 1e-9), 0, 1) / np.maximum(far, 0.05), 0.0)
            scored.append((float(facing.sum()), cam, u, v, facing))
        scored.sort(key=lambda s: -s[0])
        best = np.zeros(len(world)); rgb = np.zeros((len(world), 3), np.uint8)
        for _, cam, u, v, facing in scored[:most]:
            img = picture(cam["name"])
            if img is None or abs(img.shape[1] - cam["w"]) > 2 or abs(img.shape[0] - cam["h"]) > 2:
                continue
            better = facing > best
            if better.any():
                rgb[better] = img[np.clip(v[better].astype(np.int64), 0, img.shape[0] - 1), np.clip(u[better].astype(np.int64), 0, img.shape[1] - 1)]
                best[better] = facing[better]
        got = best > 0
        if not got.any():
            continue
        out = (hold.V[:, 2] > H_MIN) & got
        lab = np.median(rgb_to_lab(rgb[out if out.sum() >= 3 else got]), axis=0)
        rgb[~got] = np.median(rgb[got], axis=0).astype(np.uint8)
        hold.C, hold.lab = rgb, [round(float(x), 1) for x in lab]
        done += 1
    if log and holds:
        log(f"gym: {done} of {len(holds)} holds coloured from their photos")
    return done


# ---- laying one hold on another -------------------------------------------------------------------------------------

def _laid(H, M, theta, dx, dy, n: int, step: int = 1):
    """A hold's map as it lies on another's grid ([n, n], every `step`th cell of it) once turned by each theta
    (radians, anticlockwise) and slid by each (dx, dy) metres: (heights, seen), each [poses, cells, cells]."""
    import numpy as np
    theta, dx, dy = (np.asarray(x, float)[:, None, None] for x in (theta, dx, dy))
    half_to, half = n // 2, H.shape[0] // 2
    axis = (np.arange(0, n, step) - half_to) * CELL
    X, Y = np.meshgrid(axis, axis)
    c, s = np.cos(theta), np.sin(theta)
    x, y = X[None] - dx, Y[None] - dy
    j = (c * x + s * y) / CELL + half       # where each cell of the grid is on the hold's own map
    i = (-s * x + c * y) / CELL + half
    j0, i0 = np.floor(j).astype(np.int64), np.floor(i).astype(np.int64)
    fj, fi = j - j0, i - i0
    size = H.shape[0]

    def at(ii, jj):
        ok = (ii >= 0) & (ii < size) & (jj >= 0) & (jj < size)
        return np.where(ok, H[np.clip(ii, 0, size - 1), np.clip(jj, 0, size - 1)], 0.0)
    heights = (at(i0, j0) * (1 - fi) * (1 - fj) + at(i0, j0 + 1) * (1 - fi) * fj + at(i0 + 1, j0) * fi * (1 - fj) + at(i0 + 1, j0 + 1) * fi * fj)
    ni, nj = np.rint(i).astype(np.int64), np.rint(j).astype(np.int64)
    ok = (ni >= 0) & (ni < size) & (nj >= 0) & (nj < size)
    seen = np.where(ok, M[np.clip(ni, 0, size - 1), np.clip(nj, 0, size - 1)], True)
    return heights, seen


def _differ(Ha, Ma, Hb, Mb, poses, step: int):
    """For each pose (theta, dx, dy) of hold b on hold a's grid: (how far their heights differ where both were seen and
    either is a hold, metres on average; the share of their footprints that's so)."""
    import numpy as np
    n = Ha.shape[0]
    a, ma = Ha[::step, ::step][None], Ma[::step, ::step][None]
    err, cover = np.zeros(len(poses)), np.zeros(len(poses))
    per = max(1, int(1_500_000 // max(1, a.shape[1] * a.shape[2])))
    P = np.asarray(poses, float)
    for k in range(0, len(P), per):
        hb, mb = _laid(Hb, Mb, P[k:k + per, 0], P[k:k + per, 1], P[k:k + per, 2], n, step)
        foot = (a > H_MIN) | (hb > H_MIN)
        both = foot & ma & mb
        count = both.sum(axis=(1, 2))
        err[k:k + per] = (np.abs(a - hb) * both).sum(axis=(1, 2)) / np.maximum(count, 1)
        cover[k:k + per] = count / np.maximum(foot.sum(axis=(1, 2)), 1)
    return err, cover


def expected(h_m: float, rough_a: float = 0.0, rough_b: float = 0.0) -> float:
    """How far one hold's maps from two captures differ on average, laid on each other as well as they go (metres):
    half a millimetre, a fiftieth of how far it stands out (its sides are steep, and the fit is good to a millimetre or
    two along the wall), and two thirds of how rough the two meshes are. Measured on made-up walls (tests/test_gyms.py)
    with meshes 1 to 3 mm rough; real ones are untried."""
    return 0.0005 + 0.02 * h_m + 0.65 * math.sqrt((rough_a ** 2 + rough_b ** 2) / 2)


def score(err: float, h_m: float, rough_a: float = 0.0, rough_b: float = 0.0) -> float:
    """How unlike two holds are: how far their maps differ (metres, laid on each other as well as they go) against ALLOW
    times what one hold's would (expected()). Up to SCORE_MOST: one shape."""
    return err / (ALLOW * expected(h_m, rough_a, rough_b))


def align(a: tuple, b: tuple, sure: float | None = None, rough: tuple[float, float] = (0.0, 0.0)) -> dict | None:
    """Lay hold b on hold a: the turn and slide of b that make the two's height maps agree best where both were seen.

    Every turn is tried, 7.5 degrees apart, with b slid a little each way (by more for a bigger hold: what was seen of
    one puts its middle off by a share of its size), on a coarse copy of the maps; the best few are then closed in on,
    turn and slide in turn, to half a degree and a millimetre or so.

    Args:
        a, b: each (H, M): a height map and which of its cells were seen (Hold's).
        sure: a score under which the first pose closed in on is taken, without the others being tried.
        rough: how rough the two's meshes are (Hold.rough), for the score.

    Returns:
        {turn_deg (b's, anticlockwise seen from in front), shift: [dx, dy] metres (b's origin in a's frame), err
        (metres), cover (the share of their footprints seen in both), iou (of the two's footprints, where both were
        seen: what they share of what either covers), score}, or None if no pose has COVER_LEAST of their footprints
        seen in both.
    """
    import numpy as np
    (Ha, Ma), (Hb, Mb) = a, b
    n = Ha.shape[0]
    if n < Hb.shape[0]:         # a's grid has to hold b however it's turned
        pad = (Hb.shape[0] - n + 1) // 2
        Ha, Ma = np.pad(Ha, pad), np.pad(Ma, pad, constant_values=True)
        n = Ha.shape[0]
    tall = max(height(Ha), height(Hb))
    coarse, fine = max(1, round(n / 24)), 1 if n <= 80 else 2
    s = max(0.008, 0.15 * math.sqrt(float((Ha > H_MIN).sum()) * CELL * CELL / math.pi))
    poses = [(t, x, y) for t in np.radians(np.arange(0, 360, 7.5)) for x in (-s, 0.0, s) for y in (-s, 0.0, s)]
    err, cover = _differ(Ha, Ma, Hb, Mb, poses, coarse)
    err = np.where(cover >= COVER_LEAST * 0.8, err, np.inf)
    best = None
    tried: list[float] = []
    for k in np.argsort(err).tolist():
        if not np.isfinite(err[k]) or len(tried) >= 3:
            break
        t0, x0, y0 = poses[k]
        if any(abs((t0 - t + math.pi) % (2 * math.pi) - math.pi) < math.radians(12) for t in tried):
            continue
        tried.append(t0)
        e = c = None
        for dts, k_slide in (((-6, -4.5, -3, -1.5, 0, 1.5, 3, 4.5, 6), 0.375), ((-1.5, -1, -0.5, 0, 0.5, 1, 1.5), 0.25), ((-0.5, 0, 0.5), 0.125)):
            for local in ([(t0 + math.radians(dt), x0, y0) for dt in dts],
                          [(t0, x0 + i * k_slide * s, y0 + j * k_slide * s) for i in ((-2, -1, 0, 1, 2) if k_slide > 0.3 else (-1, 0, 1))
                           for j in ((-2, -1, 0, 1, 2) if k_slide > 0.3 else (-1, 0, 1))]):
                es, cs = _differ(Ha, Ma, Hb, Mb, local, fine)
                es = np.where(cs >= COVER_LEAST, es, np.inf)
                j = int(np.argmin(es))
                if np.isfinite(es[j]):
                    (t0, x0, y0), e, c = local[j], float(es[j]), float(cs[j])
        if e is not None and (best is None or e < best["err"]):
            best = {"turn_deg": round(math.degrees(t0) % 360, 2), "shift": [round(x0, 4), round(y0, 4)], "err": e, "cover": c}
            if sure is not None and score(e, tall, *rough) <= sure:
                break
    if best is None:
        return None
    hb, mb = _laid(Hb, Mb, [math.radians(best["turn_deg"])], [best["shift"][0]], [best["shift"][1]], n)
    fa, fb, both = Ha > H_MIN, hb[0] > H_MIN, Ma & mb[0]
    best["iou"] = round(float((fa & fb & both).sum()) / max(1.0, float(((fa | fb) & both).sum())), 3)
    best["score"] = round(score(best["err"], tall, *rough), 3)
    best["err"], best["cover"] = round(best["err"], 5), round(best["cover"], 3)
    return best


def turned(H, M, V, pose: dict, n: int):
    """A hold as it is in the frame of one it was laid on (align()'s pose of the other on it, undone): its map on a
    grid [n, n], and its vertices."""
    import numpy as np
    t = math.radians(pose["turn_deg"])
    dx, dy = pose["shift"]
    c, s = math.cos(t), math.sin(t)
    # a point p of this hold is the model's R(t) q + shift: so q = R(-t) (p - shift)
    back = (-(c * dx + s * dy), -(-s * dx + c * dy))
    Hn, Mn = _laid(H, M, [-t], [back[0]], [back[1]], n)
    P = np.asarray(V, float)
    x, y = P[:, 0] - dx, P[:, 1] - dy
    return Hn[0].astype(np.float32), Mn[0], np.stack([c * x + s * y, -s * x + c * y, P[:, 2]], axis=1).astype(np.float32)


def mirrored(hold: Hold) -> Hold:
    """A hold's mirror image, left for right across its own frame's up (its map's columns, its vertices' x): what the
    same shape set mirrored across a board's middle looks like (boards.mirror_site())."""
    import copy

    import numpy as np
    m = copy.copy(hold)
    m.H, m.M = np.ascontiguousarray(hold.H[:, ::-1]), np.ascontiguousarray(hold.M[:, ::-1])
    m.V = (np.asarray(hold.V, np.float32) * np.array([-1.0, 1.0, 1.0], np.float32)).astype(np.float32)
    m.F = np.ascontiguousarray(np.asarray(hold.F, np.int32)[:, ::-1])       # its faces' winding turned, to face out still
    m.mirror_of = hold
    return m


def matrix(pan: gymwall.Panel, at, pose: dict | None, metres_per_unit: float, lift: float = 0.0) -> list[float]:
    """What takes a library model's own coordinates (metres) to a mesh's, for a hold at `at` on a panel of it, its model
    turned and slid by `pose` (None: as it lies), `lift` out from the panel's plane: 16 numbers, column by column, as
    three.js takes them. A pose `mirrored` (the hold matched the model's mirror image) mirrors it too."""
    import numpy as np
    t = math.radians(pose["turn_deg"]) if pose else 0.0
    dx, dy = pose["shift"] if pose else (0.0, 0.0)
    c, s = math.cos(t), math.sin(t)
    u = -pan.u if pose and pose.get("mirrored") else pan.u     # a mirror image of its model: the hold's across a board's middle
    ax = (c * u + s * pan.v) / metres_per_unit
    ay = (-s * u + c * pan.v) / metres_per_unit
    az = pan.n / metres_per_unit
    o = (pan.point(at[0] - dx, at[1] + dy, lift) if pose and pose.get("mirrored") else pan.point(at[0] + dx, at[1] + dy, lift)) / metres_per_unit
    return [round(float(x), 6) for col in (ax, ay, az, o) for x in (*col, 1.0 if col is o else 0.0)]


# ---- merging sightings -------------------------------------------------------------------------------------------------

def _areas(V, F):
    import numpy as np
    return np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 2


class _Near:
    """Points kept on a grid, to ask whether others are near them: within `cell` for sure, and up to about three
    times that (any point in the grid's next cells)."""

    def __init__(self, cell: float):
        import numpy as np
        self.cell, self.keys = cell, np.zeros(0, np.int64)

    def _key(self, P):
        import numpy as np
        ijk = np.floor(np.asarray(P, float) / self.cell).astype(np.int64) + (1 << 20)
        return (ijk[:, 0] << 42) | (ijk[:, 1] << 21) | ijk[:, 2]

    def add(self, P) -> None:
        import numpy as np
        if len(P):
            self.keys = np.unique(np.concatenate([self.keys, self._key(P)]))

    def has(self, P):
        import numpy as np
        k, out = self._key(P), np.zeros(len(P), bool)
        if not len(self.keys):
            return out
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for dk in (-1, 0, 1):
                    out |= np.isin(k + ((di << 42) + (dj << 21) + dk), self.keys)
        return out


def _spread(V, F, spacing: float):
    """Points over faces about `spacing` apart (their corners too), the same each time."""
    import numpy as np
    if not len(F):
        return np.zeros((0, 3))
    rng = np.random.default_rng(20261202)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.minimum(np.maximum(1, np.ceil(_areas(V, F) / (spacing * spacing) * 2)), 400).astype(np.int64)
    k = np.repeat(np.arange(len(F)), n)
    r1, r2 = np.sqrt(rng.random(len(k))), rng.random(len(k))
    return np.vstack([(1 - r1)[:, None] * a[k] + (r1 * (1 - r2))[:, None] * b[k] + (r1 * r2)[:, None] * c[k], a, b, c])


def _covered(V, F, P, reach: float):
    """Which faces have a point of P within `reach` of their middle, or within half their longest side (a fill
    triangle spans what it guesses at, and what's seen there is anywhere under it)."""
    import numpy as np
    out = np.zeros(len(F), bool)
    if not len(F) or not len(P):
        return out
    tri = V[F]
    mid = tri.mean(axis=1)
    r = np.maximum(reach, np.linalg.norm(tri - tri[:, [1, 2, 0]], axis=2).max(axis=1) / 2)
    P = np.asarray(P, float)
    per = max(1, int(4_000_000 // max(1, len(P))))
    for k in range(0, len(F), per):
        d = np.linalg.norm(mid[k:k + per, None, :] - P[None, :, :], axis=2)
        out[k:k + per] = (d < r[k:k + per, None]).any(axis=1)
    return out


def merge(pieces: list[dict], rgb: str | None = None) -> dict:
    """One model of a hold from several sightings of it, all in its entry's frame.

    Args:
        pieces: each {H, M, V, F, C (or None), S (or None: all seen), seen, open, rough}, the base (the one that saw
            most) first.
        rgb: the colour of a piece with none of its own, "#rrggbb".

    Returns:
        {H, M, V, F, C (None if no piece had colours), seen, open, rough, used: the pieces any of whose faces are in it,
        unseen: which ways what isn't seen of it faces (unseen())}. Its share seen is the base's, with what the others
        add counted first against the base's guesses they replace and then against its holes.
    """
    import numpy as np
    base = pieces[0]
    if len(pieces) == 1:
        V, F = np.asarray(base["V"], float), np.asarray(base["F"])
        own, opened = float(_areas(V, F).sum()), float(base.get("open") or 0.0)
        guessed = np.flatnonzero(~np.asarray(base["S"], bool)) if base.get("S") is not None else np.zeros(0, np.int64)
        return {**{k: base.get(k) for k in ("H", "M", "V", "F", "C", "seen", "open", "rough")}, "used": [0],
                "unseen": unseen(V, F, guessed, opened * own / (1 - opened) if opened < 1 else 0.0)}
    reach = max(MERGE_M, 2 * max(float(p.get("rough") or 0) for p in pieces))
    seen_of = [np.ones(len(p["F"]), bool) if p.get("S") is None else np.asarray(p["S"], bool) for p in pieces]
    F0, V0 = np.asarray(base["F"]), np.asarray(base["V"], float)
    parts = [(0, np.flatnonzero(seen_of[0]))]
    near = _Near(reach / 1.5)
    near.add(_spread(V0, F0[seen_of[0]], reach / 2))
    added, others = 0.0, []
    for k, p in enumerate(pieces[1:], 1):
        V, F = np.asarray(p["V"], float), np.asarray(p["F"])
        fs = np.flatnonzero(seen_of[k])
        if not len(fs):
            continue
        pts = _spread(V, F[fs], reach / 2)
        others.append(pts)
        new = fs[~near.has(V[F[fs]].mean(axis=1))]
        if len(new):
            parts.append((k, new))
            added += float(_areas(V, F[new]).sum())
            near.add(_spread(V, F[new], reach / 2))
    guesses = np.flatnonzero(~seen_of[0])
    gone = _covered(V0, F0[guesses], np.vstack(others), reach) if len(guesses) and others else np.zeros(len(guesses), bool)
    parts.insert(1, (0, guesses[~gone]))
    A0 = _areas(V0, F0)
    own, opened = float(A0.sum()), float(base.get("open") or 0.0)
    missing = opened * own / (1 - opened) if opened < 1 else 0.0
    seen_a, kept_guess, replaced = float(A0[seen_of[0]].sum()) + added, float(A0[guesses[~gone]].sum()), float(A0[guesses[gone]].sum())
    left = max(0.0, missing - max(0.0, added - replaced))
    total = max(seen_a + kept_guess + left, 1e-12)
    one = [int(rgb[i:i + 2], 16) for i in (1, 3, 5)] if rgb else [150, 150, 150]
    coloured = any(p.get("C") is not None for p in pieces)
    Vs, Fs, Cs, off = [], [], [], 0
    for k, faces in parts:
        if not len(faces):
            continue
        p = pieces[k]
        used, inv = np.unique(np.asarray(p["F"])[faces].ravel(), return_inverse=True)
        Vs.append(np.asarray(p["V"], np.float32)[used])
        Fs.append(inv.reshape(-1, 3) + off)
        Cs.append(np.asarray(p["C"], np.uint8)[used] if p.get("C") is not None else np.tile(np.array(one, np.uint8), (len(used), 1)))
        off += len(used)
    # its map: the base's where it was seen, else another's that was; seen wherever any was
    n = max(int(p["H"].shape[0]) for p in pieces) | 1

    def grown(A, fill):
        pad = (n - A.shape[0]) // 2
        return np.pad(A, pad, constant_values=fill) if pad > 0 else A
    H, M = grown(np.asarray(base["H"], np.float32), 0.0), grown(np.asarray(base["M"], bool), True)
    known = M.copy()
    for p in pieces[1:]:
        h, m = grown(np.asarray(p["H"], np.float32), 0.0), grown(np.asarray(p["M"], bool), True)
        take = ~known & m
        H = np.where(take, h, H)
        known |= m
    return {"H": H, "M": known, "V": np.vstack(Vs), "F": np.vstack(Fs).astype(np.int32), "C": np.vstack(Cs) if coloured else None,
            "seen": seen_a / total, "open": left / total, "rough": float(base.get("rough") or 0.0), "used": sorted({k for k, f in parts if len(f)}),
            "unseen": unseen(V0, F0, guesses[~gone], left)}


def unseen(V, F, guessed, missing: float) -> list[list[float]]:
    """Which ways what isn't seen of a hold's model faces, in its own frame: the mesher's guesses where no photo saw
    (`guessed`: faces of V, F) by their normals, those facing into the wall (its back) left out; and its holes, where
    nothing was meshed (`missing`: their area, square metres), shared between them by how big each is, each facing as
    a lid over it would (its rim's vector area: the rim is the open edges further out than OPEN_M, each a hole's as
    they join, wound as the faces beside it are, which face out of the hold). Each way faced is snapped to the nearest
    of 26 (the axes and their diagonals) to keep few: [[x, y, z (the area's mean way, a unit vector), its share of the
    hold's whole surface]], the most first. None faced any way known: [].
    """
    import numpy as np
    V, F, guessed = np.asarray(V, float), np.asarray(F), np.asarray(guessed, np.int64)
    ways, areas = np.zeros((0, 3)), np.zeros(0)
    if len(guessed):
        cr = np.cross(V[F[guessed, 1]] - V[F[guessed, 0]], V[F[guessed, 2]] - V[F[guessed, 0]])
        a = np.linalg.norm(cr, axis=1) / 2
        n = cr / np.maximum(2 * a, 1e-12)[:, None]
        keep = n[:, 2] > BACK_Z
        ways, areas = n[keep], a[keep]
    if missing > 0 and len(F):
        e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        s = np.sort(e, axis=1)
        _, first, counts = np.unique(s[:, 0] * (int(F.max()) + 1) + s[:, 1], return_index=True, return_counts=True)
        e = e[first[counts == 1]]
        e = e[(V[e[:, 0], 2] + V[e[:, 1], 2]) / 2 > OPEN_M]
        if len(e):
            verts, ab = np.unique(e, return_inverse=True)
            ab = ab.reshape(-1, 2)
            hole = np.arange(len(verts))       # each rim vertex's hole: the least of those joined to it, spread along the rims
            while True:
                least = hole[ab].min(axis=1)
                was = hole.copy()
                np.minimum.at(hole, ab[:, 0], least)
                np.minimum.at(hole, ab[:, 1], least)
                hole = hole[hole]
                if (hole == was).all():
                    break
            _, of = np.unique(hole[ab[:, 0]], return_inverse=True)
            A, B = V[e[:, 0]], V[e[:, 1]]
            k = int(of.max()) + 1
            ends, count = np.zeros((k, 3)), np.bincount(of, minlength=k)[:, None]
            np.add.at(ends, of, A + B)
            c = ends / (2 * count)
            # around its own middle c: sum (a - c) x (b - c) = sum a x b - (sum a - sum b) x c
            sab, sa, sb = np.zeros((k, 3)), np.zeros((k, 3)), np.zeros((k, 3))
            np.add.at(sab, of, np.cross(A, B))
            np.add.at(sa, of, A)
            np.add.at(sb, of, B)
            lids = -(sab - np.cross(sa - sb, c)) / 2        # the rim runs against a lid's own way round
            size = np.linalg.norm(lids, axis=1)
            # one facing into the wall is the piece's own edge, where it was cut from the wall, not a hole
            keep = (size > 1e-12) & (lids[:, 2] > BACK_Z * np.maximum(size, 1e-12))
            lids, size = lids[keep], size[keep]
            if len(lids):
                ways, areas = np.vstack([ways, lids / size[:, None]]), np.concatenate([areas, missing * size / size.sum()])
    total = float(_areas(V, F).sum()) + missing
    if not len(areas) or total <= 0:
        return []
    snap = np.clip(np.round(ways * 1.2), -1, 1).astype(np.int64)
    snap[~snap.any(axis=1), 2] = 1
    _, group = np.unique((snap[:, 0] + 1) * 9 + (snap[:, 1] + 1) * 3 + snap[:, 2] + 1, return_inverse=True)
    out = []
    for g in range(int(group.max()) + 1):
        m = group == g
        w = (ways[m] * areas[m][:, None]).sum(axis=0)
        w = w / (np.linalg.norm(w) or 1.0)
        out.append([round(float(x), 3) for x in w] + [round(float(areas[m].sum()) / total, 4)])
    return sorted([o for o in out if o[3] >= 0.001], key=lambda o: -o[3])


# ---- files -----------------------------------------------------------------------------------------------------------

def write_glb(path: Path, V, F, C=None, rgb: str | None = None, per_vertex: bool = True) -> None:
    """A hold's model as a GLB: its vertices (metres), their normals and colours (C: uint8 per vertex; else one colour,
    "#rrggbb", or grey; as its material's colour alone without per_vertex), and its triangles, both sides drawn."""
    import numpy as np
    V, F = np.asarray(V, np.float32), np.asarray(F, np.uint32)
    nrm = np.zeros((len(V), 3), np.float64)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]).astype(np.float64)
    for j in range(3):
        np.add.at(nrm, F[:, j], fn)
    nrm = (nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)).astype(np.float32)
    one = [int(rgb[i:i + 2], 16) for i in (1, 3, 5)] if rgb else [150, 150, 150]
    if C is None:
        C = np.tile(np.array(one, np.uint8), (len(V), 1))
    col = np.concatenate([np.asarray(C, np.uint8)[:, :3], np.full((len(V), 1), 255, np.uint8)], axis=1)
    parts = [V.tobytes(), nrm.tobytes(), F.tobytes()] + ([col.tobytes()] if per_vertex else [])
    views, at = [], 0
    for k, part in enumerate(parts):
        views.append({"buffer": 0, "byteOffset": at, "byteLength": len(part), "target": 34963 if k == 2 else 34962})
        at += len(part) + (-len(part)) % 4
    blob = b"".join(part + b"\0" * ((-len(part)) % 4) for part in parts)
    doc = {"asset": {"version": "2.0", "generator": "bouldermesh holdlib"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, **({"COLOR_0": 3} if per_vertex else {})}, "indices": 2, "material": 0}]}],
           "materials": [{"doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1] if per_vertex else [c / 255 for c in one] + [1],
                                                                       "metallicFactor": 0, "roughnessFactor": 0.85}}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(V), "type": "VEC3",
                          "min": [float(x) for x in V.min(axis=0)], "max": [float(x) for x in V.max(axis=0)]},
                         {"bufferView": 1, "componentType": 5126, "count": len(V), "type": "VEC3"},
                         {"bufferView": 2, "componentType": 5125, "count": int(F.size), "type": "SCALAR"}]
           + ([{"bufferView": 3, "componentType": 5121, "count": len(V), "type": "VEC4", "normalized": True}] if per_vertex else []),
           "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    text = json.dumps(doc).encode()
    text += b" " * ((-len(text)) % 4)
    tmp = Path(path).with_suffix(".glb.tmp")
    with open(tmp, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(blob), 0x004E4942) + blob)
    tmp.replace(path)


def load_map(gym_dir: Path, hid: str) -> dict | None:
    """A library hold's model as kept: {H, M, cell, V, F, C (or None)}; None if it has none."""
    import numpy as np
    try:
        with np.load(Path(gym_dir) / "holds" / f"{hid}.npz") as z:
            return {"H": z["H"], "M": z["M"], "cell": float(z["cell"]), "V": z["V"], "F": z["F"], "C": z["C"] if "C" in z else None}
    except (OSError, ValueError, KeyError):
        return None


def key(inst: dict) -> str:
    """A sighting's name in its entry: its mesh's and its hold's in that mesh, as its piece's file is named."""
    return f"{inst.get('mesh')}_{inst.get('hold')}"


def tidy(V, F, top: float):
    """Which of a hold model's faces (V, F: metres, standing out along z) are the hold: not those further out than its
    map's top (ABOVE_M), nor the pieces apart from its biggest piece (APART_M, under APART_MOST of its area) or specks
    (under SPECK). Pieces are told by where faces meet, not by shared vertices, as a textured mesh repeats a vertex at
    each texture patch's edge. From the TB1 labels of Dec 10: 6 models had faces about a metre out (not one of the kept
    ones had any), and the 18 said to be in "disconnected fragments" had pieces 4 to 22 mm off theirs. Returns a mask."""
    import numpy as np
    V, F = np.asarray(V, np.float64), np.asarray(F)
    keep = V[F][:, :, 2].mean(axis=1) <= top + ABOVE_M
    if not keep.any():
        return keep
    _, w = np.unique(np.round(V / 2e-4).astype(np.int64), axis=0, return_inverse=True)
    w = np.asarray(w).ravel()
    Fw = w[F[keep]]
    n = int(w.max()) + 1
    lab = np.arange(n)
    edges = np.concatenate([Fw[:, [0, 1]], Fw[:, [1, 2]]])
    while True:     # each vertex takes the least label of those it meets, then of its label's: till none changes
        lo = np.minimum(lab[edges[:, 0]], lab[edges[:, 1]])
        new = lab.copy()
        np.minimum.at(new, edges[:, 0], lo)
        np.minimum.at(new, edges[:, 1], lo)
        new = new[new]
        if np.array_equal(new, lab):
            break
        lab = new
    fl = lab[Fw[:, 0]]
    P = V[F[keep]]
    A = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / 2
    ids, inv = np.unique(fl, return_inverse=True)
    area = np.bincount(inv, weights=A)
    tot = max(float(area.sum()), 1e-12)
    main = int(area.argmax())
    if len(ids) > 1:
        from scipy.spatial import cKDTree
        tree = cKDTree(P[inv == main].reshape(-1, 3))
        drop = np.zeros(len(ids), bool)
        for k in range(len(ids)):
            if k == main:
                continue
            share = area[k] / tot
            if share < SPECK or (share < APART_MOST and tree.query(P[inv == k].reshape(-1, 3), distance_upper_bound=APART_M)[0].min() > APART_M):
                drop[k] = True
        sub = ~drop[inv]
        keep[np.flatnonzero(keep)[~sub]] = False
    return keep


def was_path(lib_dir: Path, eid: str, model_v: int) -> Path:
    """Where a library entry's model before its present one, of that version (Library._keep_was()), is kept."""
    return Path(lib_dir) / "holds" / "was" / f"{eid}.{int(model_v)}.glb"


class Library:
    """A gym's holds, as kept in its folder. One writer at a time (the server's gym work is one thread).

    Args:
        may_merge: whether an entry's model may take a sighting (entry id, the sighting's instance -> bool); None:
            any. A model made of none it may take is made of the one that saw most, so an entry always has one.
        gone: the entries an editor deleted; None: as the folder's marks say (holdtypes.gone()). A deleted entry is
            kept so that the same bump found again isn't a new hold, and for that it stays what was deleted: its
            model isn't made again (remodel()), and a hold is it only by its shape, never for being set where it
            was (find()). Else the whole hold later cut where a sliver was deleted would be that entry, deleted too.
    """

    def __init__(self, gym_dir: Path, may_merge=None, gone: set[str] | None = None):
        self.dir = Path(gym_dir)
        self.may_merge = may_merge
        if gone is None:
            import holdtypes
            gone = holdtypes.gone(self.dir)
        self.gone = set(gone)
        self._dirty: set[str] = set()
        try:
            rec = json.loads((self.dir / FILE).read_text())
            self.holds: list[dict] = rec["holds"] if isinstance(rec.get("holds"), list) else []
        except (OSError, ValueError, KeyError, AttributeError):
            self.holds = []
        self._maps: dict[str, dict] = {}

    def save(self) -> None:
        import holdtypes
        self.dir.mkdir(parents=True, exist_ok=True)
        holdtypes.hide_coarse(self.dir, self.holds)       # models too coarse to show a hold's shape: hidden
        tmp = self.dir / (FILE + ".tmp")
        tmp.write_text(json.dumps({"v": VERSION, "updated": time.time(), "holds": self.holds}))
        tmp.replace(self.dir / FILE)

    def map(self, hid: str) -> dict | None:
        if hid not in self._maps:
            got = load_map(self.dir, hid)
            if got is None:
                return None
            self._maps[hid] = got
        return self._maps[hid]

    def forget(self, mesh: str) -> None:
        """Leave out a mesh's sightings (it's being looked over again, or it's gone), and their pieces. Its entries
        stay until prune(), so that the same holds found again in it are the same entries; their models are made
        again by settle() (or by take() of a sighting of them)."""
        for e in self.holds:
            gone = [i for i in e.get("instances") or [] if i.get("mesh") == mesh]
            if gone:
                e["instances"] = [i for i in e["instances"] if i.get("mesh") != mesh]
                for i in gone:
                    self._piece_path(e["id"], i).unlink(missing_ok=True)
                self._dirty.add(e["id"])

    def leave(self, eid: str, mesh: str, hold: str) -> None:
        """Leave out one sighting of an entry (a mesh's hold) and its piece, as forget() does all of a mesh's: the entry
        stays until prune(), its model made again by settle()."""
        e = next((x for x in self.holds if x["id"] == eid), None)
        gone = [i for i in (e or {}).get("instances") or [] if i.get("mesh") == mesh and i.get("hold") in (hold, hold + "~")]
        if gone:
            e["instances"] = [i for i in e["instances"] if not any(i is g for g in gone)]
            for i in gone:
                self._piece_path(eid, i).unlink(missing_ok=True)
            self._dirty.add(eid)

    def settle(self) -> int:
        """Make again the models of entries whose sightings forget() or leave() changed: returns how many changed."""
        dirty, self._dirty = self._dirty, set()
        return sum(bool(self.remodel(e)) for e in self.holds if e["id"] in dirty and e.get("instances"))

    def prune(self) -> int:
        """Drop the entries nothing has seen (after forget()): returns how many went."""
        gone = [e for e in self.holds if not e.get("instances")]
        for e in gone:
            self.holds.remove(e)
            self._maps.pop(e["id"], None)
            for ext in ("npz", "glb"):
                (self.dir / "holds" / f"{e['id']}.{ext}").unlink(missing_ok=True)
            for w in e.get("was") or []:
                was_path(self.dir, e["id"], w["model_v"]).unlink(missing_ok=True)
            pieces = self.dir / "holds" / e["id"]
            if pieces.is_dir():
                for f in pieces.glob("*.npz"):
                    f.unlink(missing_ok=True)
                pieces.rmdir()
        return len(gone)

    def _piece_path(self, eid: str, inst: dict) -> Path:
        return self.dir / "holds" / eid / f"{key(inst)}.npz"

    def _keep_piece(self, eid: str, inst: dict, H, M, V, hold: Hold) -> None:
        """A sighting's own piece, in its entry's frame, for merge()."""
        import numpy as np
        path = self._piece_path(eid, inst)
        path.parent.mkdir(parents=True, exist_ok=True)
        arrays = {"H": np.asarray(H, np.float32), "M": np.asarray(M, bool), "V": np.asarray(V, np.float32), "F": np.asarray(hold.F, np.int32),
                  "seen": np.float32(hold.seen), "open": np.float32(hold.open), "rough": np.float32(hold.rough)}
        if hold.C is not None:
            arrays["C"] = np.asarray(hold.C, np.uint8)
        if hold.S is not None:
            arrays["S"] = np.asarray(hold.S, bool)
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, **arrays)
        tmp.replace(path)

    def piece(self, eid: str, inst: dict) -> dict | None:
        """A sighting's kept piece ({H, M, V, F, C, S, seen, open, rough}), or None (one taken before pieces were kept)."""
        import numpy as np
        try:
            with np.load(self._piece_path(eid, inst)) as z:
                return {k: (z[k] if k in z else None) for k in ("H", "M", "V", "F", "C", "S")} | {k: float(z[k]) for k in ("seen", "open", "rough")}
        except (OSError, ValueError, KeyError):
            return None

    def may(self, eid: str, inst: dict) -> bool:
        return True if self.may_merge is None else bool(self.may_merge(eid, inst))

    def remodel(self, e: dict) -> bool:
        """Make an entry's model of the sightings it may take (merge()), the one that saw most as the base; of the one
        that saw most of all, if it may take none. One made under an older VERSION is made again (its `v`), as what's
        kept of a model (how far it stands out: height()) changes with them. Not for an entry with a sighting whose
        piece wasn't kept (from before they were): its model stays as it is until that one's mesh is looked over
        again; nor for one that was deleted (`gone`), which stays what was deleted. Whether its model changed."""
        if e["id"] in self.gone and (self.dir / "holds" / f"{e['id']}.npz").is_file():
            return False
        use = self._use(e)
        if use is None:
            return False
        sig = [[key(i), round(p["seen"], 4), int(len(p["F"])), round(p["open"], 4)] for i, p in use]
        if e.get("model_of") == sig and e.get("v") == VERSION and (self.dir / "holds" / f"{e['id']}.npz").is_file():
            return False
        rgb = (e.get("colours") or [{}])[0].get("rgb")
        m = merge([p for _, p in use], rgb)
        base = use[0][0]
        self._keep_model(e, m["H"], m["M"], m["V"], m["F"], m["C"], m["seen"], {"mesh": base.get("mesh"), "project": base.get("project"), "hold": base.get("hold")},
                         m["rough"], m["open"])
        e["merged"] = [key(use[k][0]) for k in m["used"]]
        e["model_of"], e["v"] = sig, VERSION
        e["unseen"] = m["unseen"]
        return True

    def unseen(self, e: dict) -> list[list[float]] | None:
        """Which ways what isn't seen of an entry's model faces (merge()'s unseen), as its model was last made; worked
        out again from its pieces (not kept) for one made before that was kept. None if it can't be."""
        if "unseen" in e:
            return e["unseen"]
        use = self._use(e)
        return None if use is None else merge([p for _, p in use])["unseen"]

    def _use(self, e: dict) -> list[tuple[dict, dict]] | None:
        """The sightings an entry's model is made of, with their pieces, the one that saw most first: those it may
        take, else the one that saw most of all. None if a sighting's piece wasn't kept. A loose one (find()) is only
        used where there's no other."""
        got = [(i, self.piece(e["id"], i)) for i in e.get("instances") or []]
        if any(not i.get("loose") for i, _ in got):
            got = [(i, p) for i, p in got if not i.get("loose")]
        if not got or any(p is None for _, p in got):
            return None
        use = [(i, p) for i, p in got if self.may(e["id"], i)] or [max(got, key=lambda x: x[1]["seen"])]
        use.sort(key=lambda x: -x[1]["seen"])
        return use

    def _turn_ok(self, e: dict, pose: dict | None, sites: tuple) -> bool:
        """Whether a pose of a hold at a board's site is turned as the entry's other sightings at those sites are
        (TURN_SLACK): a board's holds are set one way."""
        if not pose:
            return True
        turns = [i.get("turn_deg") or 0.0 for i in e.get("instances") or [] if i.get("site") in sites and not i.get("copy") and not i.get("loose")]
        return not turns or min(abs((pose["turn_deg"] - t + 180.0) % 360.0 - 180.0) for t in turns) <= TURN_SLACK

    def find(self, hold: Hold, seen_only: bool = False, site: str | None = None, mirror: str | None = None,
             mirrors: bool = False) -> tuple[dict, dict] | None:
        """The entry a hold is, with how its model lies on it (align()), or None. Only entries about its size are
        tried, the nearest in size first; with seen_only, only those some mesh still has a sighting of (not one left
        empty by forget(), that a mesh looked over again would otherwise find itself in). site: where it's set on a
        board (gyms.board_sites()): a board's hold stays where it's set, so the entry seen there before is the one it
        is, and no other is tried: it's posed as it fits that entry if as well as SITE_SCORE, else it's a `loose`
        sighting (its pose not to be trusted, so kept out of the entry's model: _use()). Not an entry that was
        deleted (`gone`): a hold is that one only if it's its shape, as anywhere. With none seen there, it may be any
        entry but one seen set at another site: a board has a hold of its own at each (a shape found at five sites,
        turned every way, was five holds). mirror: on a mirrored board, the site across its middle (boards.mirror_site()):
        an entry seen there is tried too, with the hold mirrored (the pose then `mirrored`). mirrors: off a grid, on a
        board whose holds come in mirror-image pairs set either side of its middle (the TB2's mirror layout: "35L" and
        "35R"), each entry is tried with the hold mirrored too, so that both of a pair are one model."""
        if site:
            ends = (site, mirror) if mirror else (site,)
            there = [e for e in self.holds if any(i.get("site") in ends for i in e.get("instances") or [])]
            at = [e for e in there if e["id"] not in self.gone and any(i.get("site") == site for i in e.get("instances") or [])]
            best = None
            flipped = mirrored(hold) if mirror and mirror != site else None
            for e in there:
                most = SCORE_MOST if e["id"] in self.gone else SITE_SCORE
                model = self.map(e["id"])
                if model is None:
                    continue
                sites = {i.get("site") for i in e.get("instances") or []}
                for h, is_mirror in ((hold, False), (flipped, True)):
                    if h is None or (site if not is_mirror else mirror) not in sites:
                        continue
                    pose = align((h.H, h.M), (model["H"], model["M"]), most / 2, (h.rough, e.get("rough_m") or 0.0))
                    if pose and is_mirror:
                        pose = {**pose, "mirrored": True}
                    if pose and pose["score"] <= most and pose["iou"] >= IOU_LEAST and self._turn_ok(e, pose, ends) \
                            and (best is None or pose["score"] < best[1]["score"]):
                        best = (e, pose)
            if best:
                return best
            if at:
                e = max(at, key=lambda e: sum(i.get("site") == site for i in e["instances"]))
                return e, {"turn_deg": 0.0, "shift": [0.0, 0.0], "score": None, "cover": 0.0, "iou": 0.0, "loose": True}
        elsewhere = {e["id"] for e in self.holds if any(i.get("site") not in (None, site, mirror) for i in e.get("instances") or [])} if site else set()
        near = []
        for e in self.holds:
            if (seen_only and not e.get("instances")) or e["id"] in elsewhere:
                continue
            if e.get("kind") != hold.kind and not (0.8 * VOLUME_R < hold.r_m < 1.25 * VOLUME_R):
                continue
            big, small = max(e["r_m"], hold.r_m, 1e-6), max(min(e["r_m"], hold.r_m), 1e-6)     # an entry with no footprint left is r_m 0
            tall, low = max(e["h_m"], hold.h_m), min(e["h_m"], hold.h_m)
            if big / small > SIZE_RATIO or (tall / max(low, 1e-6) > HEIGHT_RATIO and tall - low > HEIGHT_SLACK):
                continue
            near.append((math.log(big / small) + 0.5 * math.log(max(tall, 1e-6) / max(low, 1e-6)), e))
        best = None
        tries = [(hold, False)] + ([(mirrored(hold), True)] if mirrors and not site else [])
        for _, e in sorted(near, key=lambda x: x[0])[:TRY_MOST]:
            model = self.map(e["id"])
            if model is None:
                continue
            for h, is_mirror in tries:
                pose = align((h.H, h.M), (model["H"], model["M"]), SCORE_MOST / 2, (h.rough, e.get("rough_m") or 0.0))
                if pose and pose["score"] <= SCORE_MOST and pose["iou"] >= IOU_LEAST and (best is None or pose["score"] < best[1]["score"]):
                    best = (e, {**pose, "mirrored": True} if is_mirror else pose)
        return best

    def _keep_model(self, e: dict, H, M, V, F, C, seen: float, source: dict, rough: float = 0.0, open_share: float = 0.0) -> None:
        import numpy as np
        (self.dir / "holds").mkdir(parents=True, exist_ok=True)
        if len(F) and len(V):      # what isn't the hold left out (tidy()), and the vertices no face uses then
            ok = tidy(V, F, float(np.asarray(H).max()) if np.size(H) else 0.0)
            if ok.any() and not ok.all():
                used, inv = np.unique(np.asarray(F)[ok].ravel(), return_inverse=True)
                V, F = np.asarray(V)[used], inv.reshape(-1, 3)
                C = None if C is None else np.asarray(C)[used]
        arrays = {"H": np.asarray(H, np.float32), "M": np.asarray(M, bool), "cell": np.float32(CELL), "V": np.asarray(V, np.float32), "F": np.asarray(F, np.int32)}
        if C is not None:
            arrays["C"] = np.asarray(C, np.uint8)
        self._keep_was(e)
        tmp = self.dir / "holds" / f"{e['id']}.tmp.npz"
        np.savez_compressed(tmp, **arrays)
        tmp.replace(self.dir / "holds" / f"{e['id']}.npz")
        rgb = (e.get("colours") or [{}])[0].get("rgb")
        write_glb(self.dir / "holds" / f"{e['id']}.glb", V, F, C, rgb)
        foot = arrays["H"] > H_MIN
        e.update(made_at=time.time(), made_code=CODE, made_v=VERSION)
        e.update(r_m=round(math.sqrt(float(foot.sum()) * CELL * CELL / math.pi), 4), h_m=round(height(arrays["H"]), 4),
                 area_m2=round(float(foot.sum()) * CELL * CELL, 5), volume_m3=round(float(arrays["H"][foot].sum()) * CELL * CELL, 7),
                 seen=round(seen, 3), open=round(open_share, 3), full=seen >= FULL, source=source, rough_m=round(rough, 5), n=int(arrays["H"].shape[0]), faces=int(len(F)), model_v=int(e.get("model_v") or 0) + 1)
        e["kind"] = "volume" if e["r_m"] >= VOLUME_R else "hold"
        self._maps[e["id"]] = {**arrays, "cell": CELL, "C": arrays.get("C")}

    def _keep_was(self, e: dict) -> None:
        """Keep an entry's model as it is (its glb, and in e["was"] what it was: its version, when and of what it was
        made, by which build, its size and how much of it was seen) before a new one's made: WAS_KEPT of them."""
        glb = self.dir / "holds" / f"{e['id']}.glb"
        if not e.get("model_v") or not glb.is_file():
            return
        was = self.dir / "holds" / "was"
        was.mkdir(exist_ok=True)
        n = int(e["model_v"])
        try:
            import shutil
            shutil.copyfile(glb, was / f"{e['id']}.{n}.glb")
        except OSError:
            return
        e.setdefault("was", []).append({"model_v": n, **{k: e.get(k) for k in ("made_at", "made_code", "made_v", "source", "seen", "open", "faces", "r_m", "h_m")
                                                           if e.get(k) is not None}})
        while len(e["was"]) > WAS_KEPT:
            was_path(self.dir, e["id"], e["was"].pop(0)["model_v"]).unlink(missing_ok=True)

    def take(self, hold: Hold, mesh: str, project: str | None = None, at: float | None = None, add: bool = True,
             site: str | None = None, mirror: str | None = None, mirrors: bool = False) -> dict | None:
        """Put a hold in the library: as one more sighting of the entry it is (find()), or as a new entry. Its piece is
        kept, turned and slid into the entry's own frame, and the entry's model made again (remodel()), so that
        earlier sightings' turns still hold.

        Args:
            add: whether a hold that's no entry becomes one (not one seen too little to be a model).
            site: its site on a board's grid, kept with its sighting, and asked of find().
            mirror: on a mirrored board, the site across its middle (boards.mirror_site()), asked of find(). One in the
                middle (its own mirror site) is kept a second time, mirrored, where that's its shape too (a `copy`
                sighting), so that its model is as symmetric as the hold set there is.
            mirrors: on a board of mirror-image pairs with no grid, asked of find().

        Returns:
            {lib: the entry's id, new: whether it was made now, pose: how the entry's model lies on this hold
            ({turn_deg, shift, score, cover}; none for a new entry), better: whether this hold is in the entry's
            model now, filled: whether the model knows more of the hold than this sighting saw}; None for a hold
            that's no entry and isn't added, or one with no footprint (r_m 0: nothing to match or model).
        """
        if not hold.r_m > 0:
            return None
        now = at or time.time()
        found = self.find(hold, site=site, mirror=mirror, mirrors=mirrors)
        if found is None and not add:
            return None
        if found is None:
            e = {"id": secrets.token_hex(4), "v": VERSION, "kind": hold.kind, "colours": [], "instances": [], "count": 0, "created": now,
                 "code": CODE}
            self._colour(e, hold)
            self.holds.append(e)
            pose, new = None, True
            H, M, V = hold.H, hold.M, hold.V
        else:
            e, pose = found
            new = False
            self._colour(e, hold)
            if pose.get("mirrored"):
                hold = mirrored(hold)
            H, M, V = turned(hold.H, hold.M, hold.V, pose, max(hold.H.shape[0], int(e.get("n") or 0)) | 1)
        inst = {"mesh": mesh, "project": project, "hold": getattr(hold, "mirror_of", hold).id, "at": now, "v": VERSION, "code": CODE, "seen": round(hold.seen, 3),
                **({"site": site} if site else {}), **({"loose": True} if pose and pose.get("loose") else {}),
                **({"mirrored": True} if pose and pose.get("mirrored") else {}),
                **({"turn_deg": pose["turn_deg"], "shift": pose["shift"], "score": pose["score"]} if pose else {"turn_deg": 0.0, "shift": [0.0, 0.0]})}
        e["instances"].append(inst)
        self._keep_piece(e["id"], inst, H, M, V, hold)
        if site and mirror == site and not (pose and pose.get("loose")):
            self._self_mirror(e, inst, H, M, V, hold)
        if not self.remodel(e):
            # as before pieces were kept: an entry with a sighting from then takes a hold whole as its model, if it saw
            # more of it, or if it's of the mesh its model was made from (looked over again: that's out of date)
            legacy = any(self.piece(e["id"], i) is None for i in e["instances"])
            again = (e.get("source") or {}).get("mesh") == mesh and sum(i.get("mesh") == mesh for i in e["instances"]) == 1
            if not (self.dir / "holds" / f"{e['id']}.npz").is_file() or (legacy and (again or hold.seen > (e.get("seen") or 0.0) + BETTER_BY)):
                self._keep_model(e, H, M, V, hold.F, hold.C, hold.seen, {"mesh": mesh, "project": project, "hold": hold.id}, hold.rough, hold.open)
                e["merged"] = [key(inst)]
                e.pop("model_of", None)
        per_mesh: dict[str, int] = {}
        for i in e["instances"]:
            if not i.get("copy"):
                per_mesh[i["mesh"]] = per_mesh.get(i["mesh"], 0) + 1
        e["count"], e["updated"] = max(per_mesh.values()), now
        self._dirty.discard(e["id"])
        better = key(inst) in (e.get("merged") or [])
        return {"lib": e["id"], "new": new, "pose": pose, "better": better, "filled": not new and (e.get("seen") or 0) > hold.seen + BETTER_BY}

    def _self_mirror(self, e: dict, inst: dict, H, M, V, hold: Hold) -> None:
        """A sighting of a hold in a mirrored board's middle kept again mirrored (a `copy`), laid on itself, if that's
        its shape (SCORE_MOST): its entry's model is then made of both, as symmetric as the hold is."""
        import numpy as np
        flip = mirrored(Hold(hold.id, hold.panel, hold.at, hold.p, H, M, V, hold.F, hold.seen, rough=hold.rough, open_share=hold.open))
        flip.C, flip.S = hold.C, hold.S
        pose = align((flip.H, flip.M), (np.asarray(H), np.asarray(M)), SCORE_MOST / 2, (hold.rough, hold.rough))
        if not pose or pose["score"] > SCORE_MOST or pose["iou"] < IOU_LEAST:
            return
        H2, M2, V2 = turned(flip.H, flip.M, flip.V, pose, int(np.asarray(H).shape[0]) | 1)
        copy = {**inst, "hold": inst["hold"] + "~", "copy": True, "mirrored": True, "turn_deg": pose["turn_deg"], "shift": pose["shift"], "score": pose["score"]}
        e["instances"].append(copy)
        self._keep_piece(e["id"], copy, H2, M2, V2, flip)

    def _colour(self, e: dict, hold: Hold) -> None:
        """Count a hold's colour among its entry's: one of those it has (by name), or one more."""
        if hold.lab is None:
            return
        name = colour_name(hold.lab)
        for c in e["colours"]:
            if c["name"] == name:
                k = c["n"]
                c["lab"] = [round((a * k + b) / (k + 1), 1) for a, b in zip(c["lab"], hold.lab)]
                c["n"], c["rgb"] = k + 1, lab_to_hex(c["lab"])
                return
        e["colours"].append({"name": name, "lab": [round(float(x), 1) for x in hold.lab], "rgb": lab_to_hex(hold.lab), "n": 1})

    def pack(self) -> dict:
        """What a phone is given of the library, to tell a hold it finds from one that's new (app/FORMAT.md):
        {v, holds: [{id, kind, r_m, h_m, full, labs: [[L, a, b]]}]}."""
        return {"v": VERSION, "holds": [{"id": e["id"], "kind": e["kind"], "r_m": e["r_m"], "h_m": e["h_m"], "full": bool(e.get("full")),
                                         "labs": [c["lab"] for c in e.get("colours") or []]} for e in self.holds]}
