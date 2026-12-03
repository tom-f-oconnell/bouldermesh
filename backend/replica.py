"""Replicas of outdoor climbs on a gym's walls: which of the gym's holds to put where, turned how, so that each is to
a hand what the rock's hold is, and they're as far apart as the rock's are.

What counts, most first:

1. *The holds.* Each of the climb's holds has a record of what a hand gets from the rock there (`backend/grip.py`),
   and each of the gym's library holds one of its model on a wall. A library hold on a given wall at a given turn is
   as unlike the rock's hold as their records differ (grip.differ()), both read in the same frame: gravity's, so a
   flat edge on an overhanging rock is matched by a hold whose top is level once it's on the gym's wall, whatever
   that wall's angle.
2. *The spacing.* How far apart the holds are, each pair's distance as the rock has it (nearer pairs counting more).
   The climb is first put on the walls whole, turned about the vertical and moved, never stretched, each hold going
   to the nearest place on a wall. Where the walls aren't the rock's shape (a climb over a lip, set on one flat wall)
   that squashes it, so the holds are then moved along their walls until they're as far apart as on the rock, and as
   nearly as far above one another as that allows: the rock unrolled onto the wall.
3. *The wall.* How far the wall's angle at each hold is from the rock's there. It counts for less than the other
   two, and where a gym has no wall like the rock the plan says how far off it is.

Two ways to set one. "free": any library hold anywhere on a wall at any turn, each used no more often than the gym
has it. "as set": only holds where they are now (a spray wall, or a gym nobody may reset): the climb is laid over
the wall wherever the holds already there serve best.

A plan is a suggestion to a setter, and says what it's unsure of: how well the rock's size is known (every distance
scales with it), how coarse the rock's mesh is at each hold (a crimp can't be told from a smaller one on triangles
its own size), and each hold's nearest misses.
"""
from __future__ import annotations

import json
import math
import secrets
import sys
import time
from pathlib import Path

import grip

VERSION = 1
TURN_DEG = 10               # library holds are tried at turns this far apart
WALL_M = 0.35               # the rock's face at a hold is what's within this of it
NEAR_M = 1.0                # pairs of holds count for less the further apart they are, over about this
GRIP_SD = 0.06              # holds this unlike (grip.differ()) cost as much as...
SPACE_SD_M = 0.05           # ...two holds this far out against each other, or...
WALL_SD_DEG = 15.0          # ...a wall this far off the rock's angle, times WEIGHTS
WEIGHTS = {"grip": 1.0, "spacing": 1.0, "wall": 0.25, "foot": 0.5, "crowded": 4.0, "missing": 16.0}
STEP_M = 0.1                # where a climb may go on a wall is tried this far apart, then closer
REACH_M = 0.3               # as set: a hold this far from where the climb wants one can't stand in for it
SHORTLIST = 4               # places kept for each wall and turn of the climb, to try holds on
PATCH_MM = (50.0, 150.0)    # a rock hold's patch is its own size (r_m), within these; grip.PATCH_MM without one
LIBRARY_MM = (60.0, 250.0)  # a library hold's is its footprint and a little, within these
UNSEEN_M = 0.06             # a hold this far from any of the mesh is one the mesh doesn't show,
UNSEEN_EDGE_MM = 40.0       # and so is one where its triangles are this long: a hole filled in, not rock that was seen
HEIGHT = 0.15               # what keeping holds as far above one another counts for, against keeping them as far apart
SNAP_M = 0.25               # on T-nuts: a hold no T-nut of its wall is this near (once its bolt hole is over it) has none to go on
HOLE_SAME_M = 0.008         # holes found in a library hold's model by several captures this near one another are one
GUESS_UNLIKE = 0.15         # a library hold whose model is all a mesher's guess counts as this much more unlike any hold
                            # of the rock's (about what holds of different kinds are apart), and in its share for less
FOLDER, GRIPS = "replicas", "grips"         # in a gym's folder: plans, and its library holds' records


def _np():
    import numpy as np
    return np


def _yaw(deg: float):
    """A turn about the vertical (+y), anticlockwise seen from above."""
    np = _np()
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, 0, s], [0, 1.0, 0], [-s, 0, c]])


def _spin(deg: float):
    """A turn about +z (out of the wall), anticlockwise seen from in front."""
    np = _np()
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def overhang_deg(n, up=(0.0, 1.0, 0.0)) -> float:
    """How far past vertical a surface facing `n` leans: above zero overhanging, below a slab."""
    np = _np()
    n = np.asarray(n, float)
    return -math.degrees(math.asin(max(-1.0, min(1.0, float(n @ np.asarray(up, float)) / float(np.linalg.norm(n))))))


# ----------------------------------------------------------------------------------------------------------- climbs
def climb(V, F, holds: list[dict], metres_per_unit: float, up=(0.0, 1.0, 0.0), progress=None) -> dict:
    """A climb's holds as the setter needs them, from the rock's mesh.

    Args:
        V, F: the mesh (its own units; `up` in its coordinates).
        holds: [{"id", "p": [x, y, z] in the mesh's coordinates, "role": "start" | "hand" | "finish" | "foot",
            "r_m"?: how far round p the hold is, "given"?: what the hold is, by someone who knows it, in place of
            what the mesh shows: {"shape": one of gripshapes' ("ledge", "jug", "block", "pocket", "dome"), its
            arguments in millimetres and degrees, "turn_deg": how it's turned on the rock's face}}].
        progress: called with (done, of) as holds are measured.

    Returns:
        {"holds": [{"id", "role", "p", "x": metres, +y up, "n": the way the rock faces there, "overhang_deg",
        "frame": rows x, y, z of the hold's record's frame in the climb's, "rec": grip.patch()'s (None where the mesh
        doesn't show the hold: "unseen"), "radius_mm", "summary": grip.summary()'s, "given": whether it was}],
        "facing": the level way the climb faces as a whole (None for a roof), "up": [0, 1, 0]}; x, n, frame and
        facing are in a frame with +y up (the mesh's turned, if its up isn't +y).

    Raises:
        ValueError: no holds, or no mesh anywhere near one of them.
    """
    np = _np()
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if not holds:
        raise ValueError("no holds")
    up = np.asarray(up, float) / np.linalg.norm(up)
    level = _level(up)                                              # the mesh's coordinates -> +y up
    mid = V[F].mean(1)
    size = np.sqrt(((V[F] - mid[:, None]) ** 2).sum(2)).max(1)            # how far each face reaches from its middle
    cross = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])     # each face's normal, as long as twice its area
    out, faces = [], []
    for h in holds:
        p = np.asarray(h["p"], float)
        d2 = ((mid - p) ** 2).sum(1)
        far = np.sqrt(d2) - size
        near = far <= WALL_M / metres_per_unit
        if not near.any():
            raise ValueError(f"no mesh near hold {h.get('id')}")
        n = cross[near].sum(0)
        faces.append(n / max(np.linalg.norm(n), 1e-12))
        radius = grip.PATCH_MM if not h.get("r_m") else min(max(h["r_m"] * 1000, PATCH_MM[0]), PATCH_MM[1])
        out.append({"id": h.get("id"), "role": h.get("role") or "hand", "p": [float(x) for x in p], "radius_mm": radius,
                    "given": h.get("given"), "unseen": bool(far.min() * metres_per_unit > UNSEEN_M),
                    "_near": far <= (radius + grip.MARGIN_MM) * 1.1 / 1000 / metres_per_unit})
    faces = np.array(faces)
    flat = faces - (faces @ up)[:, None] * up
    whole = flat.sum(0)
    facing = whole / np.linalg.norm(whole) if np.linalg.norm(whole) > 0.2 * len(holds) else None
    for i, h in enumerate(out):
        n = faces[i]
        way = flat[i] if np.linalg.norm(flat[i]) > 0.25 else facing if facing is not None else _any_level(up)
        frame = grip.frame_of(up, way)
        sub, given = F[h.pop("_near")], h.pop("given")
        if given:
            rec = _given(given, frame, n, up)
        elif h["unseen"]:
            rec = None
        else:
            used, inv = np.unique(sub, return_inverse=True)
            rec = grip.patch(V[used], inv.reshape(-1, 3), h["p"], frame, metres_per_unit * 1000, h["radius_mm"], out=n)
            if rec["edge_mm"] > UNSEEN_EDGE_MM or rec["samples"] < 50:
                rec = None
        kind = "foot" if h["role"] == "foot" else "hand"
        h.update(x=level @ (np.asarray(h["p"]) * metres_per_unit), n=level @ n, overhang_deg=round(overhang_deg(n, up), 1),
                 frame=frame @ level.T, rec=rec, summary=grip.summary(rec, kind) if rec else None, given=bool(given),
                 unseen=rec is None)
        if progress:
            progress(i + 1, len(out))
    return {"holds": out, "facing": None if facing is None else level @ facing, "up": [0.0, 1.0, 0.0]}


def _given(given: dict, frame, n, up) -> dict:
    """The record of a hold someone described, as it'd be on the rock's face (facing n), in the hold's frame."""
    np = _np()
    import gripshapes
    kw = {k: v for k, v in given.items() if k not in ("shape", "turn_deg")}
    if given.get("shape") not in ("ledge", "jug", "block", "pocket", "dome"):
        raise ValueError(f"no such shape: {given.get('shape')}")
    V, F = getattr(gripshapes, given["shape"])(**kw)
    rec = grip.patch(V, F, [0, 0, 0], np.eye(3), 1.0, wall=True)
    rec["edge_mm"] = 0.0                                            # a shape is exact, however few its triangles
    v = up - (up @ n) * n                                           # up the rock's face; for a roof or a ledge's top, any way along it
    v = v / np.linalg.norm(v) if np.linalg.norm(v) > 0.2 else _any_level(n)
    face = np.stack([np.cross(v, n), v, n], 1)                      # the shape's frame -> the mesh's
    return grip.turned(rec, np.asarray(frame) @ face @ _spin(given.get("turn_deg") or 0))


def _level(up):
    """The turn that takes `up` to +y by the shortest way: rows of a rotation."""
    np = _np()
    y = np.array([0.0, 1.0, 0.0])
    axis = np.cross(up, y)
    s, c = float(np.linalg.norm(axis)), float(up @ y)
    if s < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    k = axis / s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K


def _any_level(up):
    np = _np()
    a = np.array([1.0, 0, 0]) if abs(up[0]) < 0.9 else np.array([0, 0, 1.0])
    a = a - (a @ up) * up
    return a / np.linalg.norm(a)


# ------------------------------------------------------------------------------------------------------------- gyms
def panel(pid, o, u, v, n, mask=None, u0: float = 0.0, v0: float = 0.0, cell: float = 0.05, kind: str = "wall") -> dict:
    """A flat piece of a gym's wall for the setter: a point of it `o`, `u` along it to the right, `v` up it, `n` out
    of it (metres and unit vectors in the gym's frame, +y up), and where it is: `mask` [rows up v, columns along u]
    of cells `cell` across starting at (u0, v0)."""
    np = _np()
    n = np.asarray(n, float)
    return {"id": pid, "o": np.asarray(o, float), "u": np.asarray(u, float), "v": np.asarray(v, float), "n": n,
            "mask": np.ones((1, 1), bool) if mask is None else np.asarray(mask, bool), "u0": float(u0), "v0": float(v0),
            "cell": float(cell), "kind": kind, "overhang_deg": round(overhang_deg(n), 1)}


def library_hold(hid, V, F, r_m: float | None = None, count: int = 1, kind: str = "hold", mm_per_unit: float = 1000.0,
                 recs: dict | None = None, captured: bool = False, missing: float = 0.0) -> dict:
    """A gym's hold for the setter, from its model (in a hold's own frame: the wall is z = 0, +z out, +y up as it was
    captured, its middle at the origin; metres unless `mm_per_unit` says otherwise).

    Its record is made at each of grip.COARSE_MM, to compare with a rock hold's from a mesh that coarse ("recs",
    {coarseness: record}; given, they aren't made again).

    `captured` says the model is from photos, not a made shape: "guessed" is then the share of it that's its mesher's
    bridging over what no photo saw (grip.patch()), and all of it where its triangles are too long for a hold its
    size to have any shape (longer than half its radius). `missing`, the share of its surface that's holes in the model
    (holdlib's "open"), counts as guessed too: there's nothing there to say what a hand would get. The setter is that much less keen on it (GUESS_UNLIKE).
    """
    np = _np()
    V = np.asarray(V, float)
    if r_m is None:
        r_m = float(np.sqrt((V[:, :2] ** 2).sum(1)).max()) * mm_per_unit / 1000 if len(V) else 0.05
    if recs is None:
        radius = min(max(r_m * 1000 + 20, LIBRARY_MM[0]), LIBRARY_MM[1])
        recs = {c: grip.patch(V, F, [0, 0, 0], np.eye(3), mm_per_unit, radius, wall=True, blur_mm=c, guess=captured) for c in grip.COARSE_MM}
        if captured and recs[grip.COARSE_MM[0]]["edge_mm"] > 500 * r_m:
            for rec in recs.values():
                rec["guessed"] = 1.0
    if missing > 0:
        recs = {c: {**r, "guessed": 1 - (1 - float(r.get("guessed") or 0.0)) * (1 - missing)} for c, r in recs.items()}
    rec = recs[grip.COARSE_MM[0]]
    return {"id": hid, "kind": kind, "r_m": float(r_m), "count": int(count), "recs": recs, "rec": rec,
            "guessed": float(rec.get("guessed") or 0.0), "summary": grip.summary(rec)}


def instance(sid, lib, p, R) -> dict:
    """A hold as it's set on a wall now: which library hold, where its middle is (the gym's frame, metres), and its
    model's frame in the gym's (R's columns are its x, y and z: z out of the wall)."""
    np = _np()
    R = np.asarray(R, float)
    return {"id": sid, "lib": lib, "p": np.asarray(p, float), "R": R / np.linalg.norm(R, axis=0)}


def _on_panels(Z, panels: list[dict]):
    """Where points land on a gym's walls: for Z [..., 3], (panel index, u, v, how far in front of it, on any). A
    point goes to the panel it's nearest of those it's over; -1 where it's over none."""
    np = _np()
    shape = Z.shape[:-1]
    Z = Z.reshape(-1, 3)
    best = np.full(len(Z), np.inf)
    pi = np.full(len(Z), -1)
    a, b, off = np.zeros(len(Z)), np.zeros(len(Z)), np.zeros(len(Z))
    for k, p in enumerate(panels):
        if p["kind"] == "floor":
            continue
        rel = Z - p["o"]
        pa, pb, ps = rel @ p["u"], rel @ p["v"], rel @ p["n"]
        col, row = np.floor((pa - p["u0"]) / p["cell"]).astype(np.int64), np.floor((pb - p["v0"]) / p["cell"]).astype(np.int64)
        h, w = p["mask"].shape
        inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        inside[inside] = p["mask"][row[inside], col[inside]]
        better = inside & (np.abs(ps) < best)
        best[better], pi[better], a[better], b[better], off[better] = np.abs(ps[better]), k, pa[better], pb[better], ps[better]
    return pi.reshape(shape), a.reshape(shape), b.reshape(shape), off.reshape(shape), (pi >= 0).reshape(shape)


def _on_own(x, on: list[dict]):
    """Whether each place x [h, 3] is on the panel given for it (bool [h])."""
    np = _np()
    out = np.zeros(len(x), bool)
    for i, p in enumerate(on):
        rel = x[i] - p["o"]
        col, row = int(math.floor((rel @ p["u"] - p["u0"]) / p["cell"])), int(math.floor((rel @ p["v"] - p["v0"]) / p["cell"]))
        out[i] = 0 <= row < p["mask"].shape[0] and 0 <= col < p["mask"].shape[1] and bool(p["mask"][row, col])
    return out


# --------------------------------------------------------------------------------------------------- holds compared
def _stack(recs: list[dict]):
    np = _np()
    return np.stack([grip.vector(r) for r in recs]) if recs else np.zeros((0, len(grip.directions()), 5), np.float32)


def _turned_stack(S, R):
    """vector()s [n, 162, 5] as they are once their surfaces are turned by R (grip.turning())."""
    idx, w, _ = grip.turning(R)
    return (S[:, idx, :] * w[None, :, :, None]).sum(2)


def _rock(cl: dict, yaw):
    """A climb's holds' records in the gym's frame, for a turn of the climb (a rotation): vectors [h, 162, 5], all
    zero for a hold the mesh doesn't show."""
    np = _np()
    A = []
    for h in cl["holds"]:
        if h["rec"] is None:
            A.append(np.zeros((len(grip.directions()), 5), np.float32))
            continue
        idx, w, _ = grip.turning(yaw @ h["frame"].T)                # the record's frame -> the gym's
        A.append((grip.vector(h["rec"])[idx] * w[:, :, None]).sum(1))
    return np.stack(A)


def _counts(cl: dict, wall_n):
    """What each direction and column counts for, for each of a climb's holds on a wall facing wall_n (the gym's
    frame) [h, 162, 5], summing to 1 a hold; all zero for a hold the mesh doesn't show, which is then like anything."""
    np = _np()
    W = []
    for h in cl["holds"]:
        if h["rec"] is None:
            W.append(np.zeros((len(grip.directions()), 5)))
            continue
        w = grip.pulls("foot" if h["role"] == "foot" else "hand", wall_n)
        W.append(w[:, None] * grip.channels(h["rec"].get("edge_mm", 0.0))[None, :])
    return np.stack(W)


def _coarse(cl: dict) -> list[float]:
    """Which of a library hold's records each of a climb's holds is compared with: the one as coarse as its mesh."""
    return [grip.COARSE_MM[0] if h["rec"] is None else grip.coarseness(h["rec"].get("edge_mm", 0.0)) for h in cl["holds"]]


def _differ(A, W, B):
    """How unlike each of A's holds [h, 162, 5] is to each of B's [m, 162, 5], weighted by W (as A): [h, m]."""
    np = _np()
    h, m = len(A), len(B)
    a, w, b = A.reshape(h, -1).astype(np.float64), W.reshape(h, -1).astype(np.float64), B.reshape(m, -1).astype(np.float64)
    sq = (w * a * a).sum(1)[:, None] - 2 * (w * a) @ b.T + w @ (b * b).T
    return np.sqrt(np.maximum(sq, 0))


def _table(cl: dict, A, stacks: dict, wall):
    """Each of a climb's holds against each library hold on a wall whose frame is `wall` (columns u, v, n), at its best
    turn: (how unlike [h, l], the turn in degrees [h, l]). stacks: {coarseness: the library's vectors [l, 162, 5]}."""
    np = _np()
    turns = np.arange(0, 360, TURN_DEG)
    W, coarse = _counts(cl, wall[:, 2]), np.array(_coarse(cl))
    n = len(next(iter(stacks.values())))
    unlike, turn = np.zeros((len(A), n)), np.zeros((len(A), n))
    for c in np.unique(coarse):
        rows = np.flatnonzero(coarse == c)
        D = np.stack([_differ(A[rows], W[rows], _turned_stack(stacks[float(c)], wall @ _spin(t))) for t in turns])     # [t, rows, l]
        unlike[rows], turn[rows] = D.min(0), turns[D.argmin(0)]
    return unlike, turn


def _assign(cost):
    """Each row its own column so the total is least (rows no more than columns): the column of each row."""
    np = _np()
    cost = np.asarray(cost, float)
    n, m = cost.shape
    if n > m:
        raise ValueError("more rows than columns")
    u, v = np.zeros(n + 1), np.zeros(m + 1)
    match = np.zeros(m + 1, np.int64)                               # the row of each column, 1-based; 0 for none
    way = np.zeros(m + 1, np.int64)
    for i in range(1, n + 1):
        match[0] = i
        j0 = 0
        least = np.full(m + 1, np.inf)
        done = np.zeros(m + 1, bool)
        while True:
            done[j0] = True
            i0 = match[j0]
            cur = cost[i0 - 1] - u[i0] - v[1:]
            free = ~done[1:]
            better = free & (cur < least[1:])
            least[1:][better] = cur[better]
            way[1:][better] = j0
            masked = np.where(free, least[1:], np.inf)
            j1 = int(np.argmin(masked)) + 1
            delta = masked[j1 - 1]
            u[match[done]] += delta
            v[done] -= delta
            least[1:][free] -= delta
            j0 = j1
            if match[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            match[j0] = match[j1]
            j0 = j1
    out = np.zeros(n, np.int64)
    for j in range(1, m + 1):
        if match[j]:
            out[match[j] - 1] = j - 1
    return out


# ------------------------------------------------------------------------------------------------------ the setter
def _pairs(X):
    """How much each pair of a climb's holds counts for spacing [h, h]: more the nearer, each hold's summing to 1."""
    np = _np()
    d = np.sqrt(((X[:, None] - X[None]) ** 2).sum(2))
    k = np.exp(-(d / NEAR_M) ** 2)
    np.fill_diagonal(k, 0)
    k = k / np.maximum(k.sum(1), 1e-12)[:, None]
    return (k + k.T) / 2


def _spacing(r, P):
    """What moving holds by r [..., h, 3] costs in spacing, a hold [..., h]: the mean square of how far each moves
    against the others (weighted by P), over SPACE_SD_M squared. For putting a climb somewhere whole: at least what
    _apart() makes of the same places."""
    np = _np()
    sq = (r ** 2).sum(-1)
    cross = np.einsum("...ic,ij,...jc->...i", r, P, r)
    return (sq * P.sum(1) - 2 * cross + np.einsum("ij,...j->...i", P, sq)) / SPACE_SD_M ** 2


def _apart(x, D, P):
    """What holds at x [h, 3] cost in spacing, a hold [h]: the mean square of how much nearer or further each is from
    the others than the rock's are (D [h, h], weighted by P), over SPACE_SD_M squared."""
    np = _np()
    d = np.sqrt(((x[:, None] - x[None]) ** 2).sum(2))
    return (P * (d - D) ** 2).sum(1) / SPACE_SD_M ** 2


def _unrolled(x, U, V, D, P, heights, inside=None, rounds: int = 400):
    """Holds moved along their walls (each along its own U and V [h, 3]) from x [h, 3] until they're as far apart as
    the rock's are (D, weighted by P), and as nearly as far above one another (heights [h]) as that allows. `inside`
    says which of some places are still on the walls (bool [h]); a hold stays where it is rather than leave them."""
    np = _np()
    x = np.array(x, float)
    dh = heights[:, None] - heights[None]

    def cost(x):
        diff = x[:, None] - x[None]
        d = np.sqrt((diff ** 2).sum(2)) + np.eye(len(x))
        e, hy = d - D - np.eye(len(x)), diff[..., 1] - dh
        grad = 2 * ((P * e / d)[:, :, None] * diff).sum(1)
        grad[:, 1] += 2 * HEIGHT * (P * hy).sum(1)
        return float((P * e ** 2).sum() / 2 + HEIGHT * (P * hy ** 2).sum() / 2), grad

    now, grad = cost(x)
    step = 0.25
    for _ in range(rounds):
        move = -((grad * U).sum(1)[:, None] * U + (grad * V).sum(1)[:, None] * V)
        if float(np.abs(move).max()) * step < 1e-5:
            break
        there = x + step * move
        if inside is not None:
            ok = inside(there)
            there[~ok] = x[~ok]
        new, new_grad = cost(there)
        if new < now:
            x, now, grad, step = there, new, new_grad, step * 1.2
        else:
            step /= 2
            if step < 1e-5:
                break
    return x


def _yaws(cl: dict, gym: dict) -> list[float]:
    """The turns of a climb worth trying: facing each wall, and 15 degrees either side; every 30 for a roof."""
    np = _np()
    if cl["facing"] is None:
        return [float(a) for a in range(0, 360, 30)]
    f = cl["facing"]
    mine = math.degrees(math.atan2(f[0], f[2]))
    out: list[float] = []
    for p in gym["panels"]:
        n = p["n"]
        if p["kind"] == "floor" or math.hypot(n[0], n[2]) < 0.25:
            continue
        theirs = math.degrees(math.atan2(n[0], n[2]))
        for more in (0, -15, 15):
            a = (theirs - mine + more) % 360
            if all(min(abs(a - b), 360 - abs(a - b)) > 4 for b in out):
                out.append(a)
    return out or [float(a) for a in range(0, 360, 30)]


def _weights(cl: dict):
    np = _np()
    return np.array([WEIGHTS["foot"] if h["role"] == "foot" else 1.0 for h in cl["holds"]])


def _geometry(Y, Nr, t, gym: dict, P, wt):
    """What putting a turned climb at each of the shifts t [g, 3] costs before its holds are chosen.

    Returns:
        (cost [g]: spacing and wall, infinite where a hold is off the walls; panel [g, h]; u, v [g, h]; how far in
        front of the wall each hold is wanted [g, h]; spacing cost a hold [g, h]; wall's angle off the rock's, degrees
        [g, h]).
    """
    np = _np()
    Z = Y[None] + t[:, None]
    pi, a, b, off, ok = _on_panels(Z, gym["panels"])
    normals = np.stack([p["n"] for p in gym["panels"]])
    n = normals[np.maximum(pi, 0)]
    r = -off[..., None] * n                                          # from where a hold is wanted to where it goes
    space = _spacing(r, P)
    ang = np.degrees(np.arccos(np.clip((n * Nr[None]).sum(2), -1, 1)))
    cost = (wt * (WEIGHTS["spacing"] * space + WEIGHTS["wall"] * (ang / WALL_SD_DEG) ** 2)).sum(1)
    return np.where(ok.all(1), cost, np.inf), pi, a, b, off, space, ang


def _bolts(h: dict):
    """Where a library hold's bolt holes are on the wall, in its model's own coordinates [k, 2]: its middle if none
    were found in its photos."""
    np = _np()
    b = h.get("bolts")
    return np.asarray(b, float)[:, :2] if b is not None and len(b) else np.zeros((1, 2))


def _snap(pi, a, b, chosen: list[dict], turns, gym: dict):
    """Holds moved to their walls' T-nuts: each so that a bolt hole of its (turned as it's to be put) is over one, the
    nearest it can be to where it was wanted, no T-nut taking two holds.

    Args:
        pi, a, b: each hold's panel and place on it [h]. chosen: each one's library hold. turns: each one's turn, degrees.

    Returns:
        (a, b [h] moved, how far each moved [h] metres, which T-nut [h] (its panel and index in it, (-1, -1) for a hold
        with none within SNAP_M: left where it was)).
    """
    np = _np()
    T = [(k, j, t) for k, p in enumerate(gym["panels"]) for j, t in enumerate(p.get("tnuts") if p.get("tnuts") is not None else [])]
    n = len(pi)
    far = SNAP_M ** 2
    cost = np.full((n, max(1, len(T))), 4 * far)
    where = np.zeros((n, max(1, len(T)), 2))
    if T:
        TK = np.array([t[0] for t in T])
        TP = np.array([t[2] for t in T], float)
        for i in range(n):
            mine = np.flatnonzero(TK == pi[i])
            if not len(mine):
                continue
            c, s = math.cos(math.radians(float(turns[i]))), math.sin(math.radians(float(turns[i])))
            off = _bolts(chosen[i]) @ np.array([[c, s], [-s, c]])     # each bolt hole's place on the wall from the hold's middle
            centre = TP[mine][:, None] - off[None]                      # [t, k, 2]: the hold's middle with that hole on that T-nut
            d2 = ((centre - np.array([a[i], b[i]])) ** 2).sum(-1)
            k = d2.argmin(1)
            best = d2[np.arange(len(mine)), k]
            ok = best <= far
            cost[i, mine[ok]] = best[ok]
            where[i, mine] = centre[np.arange(len(mine)), k]
    pick = _assign(np.hstack([cost, np.full((n, n), 4 * far)]))       # a column each for "none near"
    a2, b2 = np.array(a, float), np.array(b, float)
    which = np.full((n, 2), -1)
    for i, j in enumerate(pick):
        if j < len(T) and cost[i, j] <= far:
            a2[i], b2[i] = where[i, j]
            which[i] = T[j][:2]
    return a2, b2, np.hypot(a2 - a, b2 - b), which


def _free(cl: dict, gym: dict, progress=None, tnuts: bool = False) -> dict | None:
    np = _np()
    X = np.stack([h["x"] for h in cl["holds"]])
    N = np.stack([h["n"] for h in cl["holds"]])
    P, wt = _pairs(X), _weights(cl)
    lib = [h for h in gym["library"] if h["kind"] != "volume"]
    if not lib:
        raise ValueError("the gym's library has no holds")
    stacks = {c: _stack([h["recs"][c] for h in lib]) for c in sorted(set(_coarse(cl)))}
    radius = np.array([h["r_m"] for h in lib])
    D = np.sqrt(((X[:, None] - X[None]) ** 2).sum(2))
    room = (D + np.eye(len(X)) * 1e9).min(1) if len(X) > 1 else np.full(1, np.inf)      # how far each hold's nearest neighbour is
    crowded = WEIGHTS["crowded"] * (radius[None, :] > 0.55 * room[:, None])
    unsure = GUESS_UNLIKE * np.array([h.get("guessed") or 0.0 for h in lib])
    columns = np.concatenate([np.full(min(h["count"], len(X)), i) for i, h in enumerate(lib)])
    if len(columns) < len(X):
        raise ValueError(f"the gym's library has {len(columns)} holds to use and the climb needs {len(X)}")
    tables: dict = {}
    best = None
    yaws = _yaws(cl, gym)
    for yi, deg in enumerate(yaws):
        R = _yaw(deg)
        Y, Nr = X @ R.T, N @ R.T
        rock = None
        mid = Y.mean(0)
        shortlist = []
        for k, p in enumerate(gym["panels"]):
            if p["kind"] == "floor":
                continue
            rows, cols = np.nonzero(p["mask"])
            every = max(1, int(round(STEP_M / p["cell"])))
            keep = (rows % every == 0) & (cols % every == 0)
            if not keep.any():
                continue
            a, b = p["u0"] + (cols[keep] + 0.5) * p["cell"], p["v0"] + (rows[keep] + 0.5) * p["cell"]
            t = p["o"] + a[:, None] * p["u"] + b[:, None] * p["v"] - mid
            cost = _geometry(Y, Nr, t, gym, P, wt)[0]
            for g in np.argsort(cost)[:SHORTLIST]:
                if np.isfinite(cost[g]):
                    shortlist.append((float(cost[g]), t[g]))
        for _, t0 in sorted(shortlist, key=lambda s: s[0])[:3 * SHORTLIST]:
            t = _settle(Y, Nr, t0, gym, P, wt)
            cost, pi, a, b, off, space, ang = (x[0] for x in _geometry(Y, Nr, t[None], gym, P, wt))
            if not np.isfinite(cost):
                continue
            # along their walls, to as far apart as the rock's
            on = [gym["panels"][k] for k in pi]
            O, U, Vv = np.stack([q["o"] for q in on]), np.stack([q["u"] for q in on]), np.stack([q["v"] for q in on])
            stays = lambda x: _on_own(x, on)  # noqa: E731
            x = _unrolled(O + a[:, None] * U + b[:, None] * Vv, U, Vv, D, P, Y[:, 1], stays)
            a, b = ((x - O) * U).sum(1), ((x - O) * Vv).sum(1)
            space = _apart(x, D, P)
            cost = float((wt * (WEIGHTS["spacing"] * space + WEIGHTS["wall"] * (ang / WALL_SD_DEG) ** 2)).sum())
            if rock is None:
                rock = _rock(cl, R)
            unlike, turn = np.zeros((len(X), len(lib))), np.zeros((len(X), len(lib)))
            for k in np.unique(pi):
                if (yi, int(k)) not in tables:
                    q = gym["panels"][k]
                    tables[yi, int(k)] = _table(cl, rock, stacks, np.stack([q["u"], q["v"], q["n"]], 1))
                on = pi == k
                unlike[on], turn[on] = tables[yi, int(k)][0][on], tables[yi, int(k)][1][on]
            each = wt[:, None] * (WEIGHTS["grip"] * ((unlike + unsure) / GRIP_SD) ** 2 + crowded)
            chosen = columns[_assign(each[:, columns])]
            turned = turn[np.arange(len(X)), chosen]
            snapped = None
            if tnuts:       # each hold's bolt hole over a T-nut: moved from where it was wanted, and the spacing as that leaves it
                a, b, moved, which = _snap(pi, a, b, [lib[c] for c in chosen], turned, gym)
                space = _apart(O + a[:, None] * U + b[:, None] * Vv, D, P)
                cost = float((wt * (WEIGHTS["spacing"] * space + WEIGHTS["wall"] * (ang / WALL_SD_DEG) ** 2 + WEIGHTS["missing"] * (which[:, 0] < 0))).sum())
                snapped = {"moved": moved, "tnut": which}
            total = float(cost + each[np.arange(len(X)), chosen].sum())
            if best is None or total < best["score"]:
                best = {"score": total, "yaw_deg": deg, "R": R, "t": t, "panel": pi, "u": a, "v": b, "off": off, "space": space,
                        "wall": ang, "lib": chosen, "turn": turned, "unlike": unlike, "turns": turn, "snapped": snapped}
        if progress:
            progress(yi + 1, len(yaws))
    if best is None:
        return None
    best["library"] = lib
    return best


def _settle(Y, Nr, t, gym: dict, P, wt):
    """A shift made better by small moves: each way by a step, halving it, while the cost before holds falls."""
    np = _np()
    step = STEP_M / 2
    cost = _geometry(Y, Nr, t[None], gym, P, wt)[0][0]
    ways = np.vstack([np.eye(3), -np.eye(3)])
    while step >= 0.004:
        costs = _geometry(Y, Nr, t[None] + step * ways, gym, P, wt)[0]
        g = int(np.argmin(costs))
        if costs[g] < cost - 1e-9:
            t, cost = t + step * ways[g], costs[g]
        else:
            step /= 2
    return t


def _as_set(cl: dict, gym: dict, progress=None) -> dict | None:
    np = _np()
    X = np.stack([h["x"] for h in cl["holds"]])
    N = np.stack([h["n"] for h in cl["holds"]])
    P, wt = _pairs(X), _weights(cl)
    by_id = {h["id"]: h for h in gym["library"]}
    there = [s for s in gym.get("set") or [] if s.get("lib") in by_id and by_id[s["lib"]]["kind"] != "volume"]
    if not there:
        raise ValueError("nothing in the gym's library is known to be set on its walls")
    Q, Nw = np.stack([s["p"] for s in there]), np.stack([s["R"][:, 2] for s in there])
    D = np.sqrt(((X[:, None] - X[None]) ** 2).sum(2))
    coarse = np.array(_coarse(cl))
    B = {float(c): np.stack([_turned_stack(grip.vector(by_id[s["lib"]]["recs"][float(c)])[None], s["R"])[0] for s in there])
         for c in np.unique(coarse)}
    unsure = GUESS_UNLIKE * np.array([by_id[s["lib"]].get("guessed") or 0.0 for s in there])
    walls, on = np.unique(np.round(Nw, 2), axis=0, return_inverse=True)         # the holds on walls facing one way
    on = on.ravel()
    miss = WEIGHTS["missing"]
    best = None
    yaws = _yaws(cl, gym)
    for yi, deg in enumerate(yaws):
        R = _yaw(deg)
        Y, Nr = X @ R.T, N @ R.T
        A = _rock(cl, R)
        unlike = np.zeros((len(X), len(there)))
        for k in range(len(walls)):
            W, cols = _counts(cl, Nw[on == k][0]), np.flatnonzero(on == k)
            for c in np.unique(coarse):
                rows = np.flatnonzero(coarse == c)
                unlike[np.ix_(rows, cols)] = _differ(A[rows], W[rows], B[float(c)][cols])
        ang = np.degrees(np.arccos(np.clip(Nr @ Nw.T, -1, 1)))
        own = wt[:, None] * (WEIGHTS["grip"] * ((unlike + unsure) / GRIP_SD) ** 2 + WEIGHTS["wall"] * (ang / WALL_SD_DEG) ** 2)
        starts = {(i, int(s)) for i in range(len(X)) for s in np.argsort(own[i])[:12]}
        shapes = [Y]                                                # the climb as it is, and unrolled onto each way the walls face
        for n in walls:
            n = n / np.linalg.norm(n)
            u = np.cross([0.0, 1.0, 0.0], n) if abs(n[1]) < 0.95 else np.array([1.0, 0.0, 0.0])
            u = u / np.linalg.norm(u)
            v = np.cross(n, u)
            flat = Y - ((Y - Y.mean(0)) @ n)[:, None] * n
            shapes.append(_unrolled(flat, np.tile(u, (len(Y), 1)), np.tile(v, (len(Y), 1)), D, P, Y[:, 1]))
        for Y, (i, s) in ((shape, start) for shape in shapes for start in sorted(starts)):
            t = Q[s] - Y[i]
            chosen = None
            for _ in range(4):
                far = np.sqrt(((Q[None] - (Y + t)[:, None]) ** 2).sum(2))          # [h, s]
                cost = own + wt[:, None] * WEIGHTS["spacing"] * (far / SPACE_SD_M) ** 2 / 2
                cost = np.where(far <= REACH_M, np.minimum(cost, miss * wt[:, None]), miss * wt[:, None])
                pad = np.zeros((len(X), len(X))) + miss * wt[:, None]               # a column each for "no hold there"
                pick = _assign(np.hstack([cost, pad]))
                got = pick < len(there)
                if chosen is not None and (pick == chosen).all():
                    break
                chosen = pick
                if got.any():
                    t = t + (wt[got, None] * (Q[pick[got]] - (Y + t)[got])).sum(0) / wt[got].sum()
            got = chosen < len(there)
            if not got.any():
                continue
            ci = np.minimum(chosen, len(there) - 1)
            space = _apart(Q[ci], D, P * got[:, None] * got[None, :])
            each = np.where(got, own[np.arange(len(X)), ci] + wt * WEIGHTS["spacing"] * space, miss * wt)
            total = float(each.sum())
            if best is None or total < best["score"]:
                best = {"score": total, "yaw_deg": deg, "R": R, "t": t, "set": np.where(got, chosen, -1), "space": space,
                        "wall": ang[np.arange(len(X)), ci], "unlike": unlike, "wanted": Y + t}
        if progress:
            progress(yi + 1, len(yaws))
    if best is None:
        return None
    best.update(there=there, library=[by_id[s["lib"]] for s in there])
    return best


def plan(cl: dict, gym: dict, mode: str = "free", progress=None, tnuts: bool = False) -> dict:
    """Set a climb in a gym.

    Args:
        cl: climb()'s.
        gym: {"panels": [panel()], "library": [library_hold()], "set": [instance()] (what's on the walls now: only
            "as set" needs it)}, all in one frame, +y up, metres.
        mode: "free" or "as set".
        progress: called with (done, of).
        tnuts: free: each hold put with a bolt hole of its (its library hold's "bolts", found in photos; its middle if
            none were) over one of its wall's T-nuts (its panel's "tnuts", [k, 2] u, v), none taking two holds.

    Returns:
        {"v", "mode", "found": False} if the climb fits nowhere (free: no wall takes every hold), else {"v", "mode",
        "found": True, "score", "yaw_deg" and "shift": the climb's metres (+y up) turned about +y then moved are the
        gym's, "holds": [one for each of the climb's, in its order: {"id", "role", "wanted": [x, y, z] where the
        climb puts it (the gym's frame; as set, the climb as it was laid over the wall, whole or unrolled), "p": where the gym's hold goes, "lib", "unlike" (grip.differ(), 0 the same;
        None for a hold the rock's mesh doesn't show: "unseen"), "spacing_cm" (how much nearer or further
        it is from the holds round it than the rock's is), "off_wall_cm" (how far in front of the wall, or below zero
        behind, the rock's hold would be were the climb put there whole),
        "wall_deg" (the gym's wall's overhang there less the rock's), "rock" and "hold": grip.summary()s of the
        rock's hold and of the gym's as it's put, "edge_mm": how coarse the rock's mesh is there, "guessed": the share
        of the gym's hold's model that's a guess (library_hold()); free: "panel", "at":
        [u, v], "turn_deg", "others": [{"lib", "turn_deg", "unlike"}] the next best; as set: "set" (which of the
        holds on the wall), or "missing": True where none can stand in}], "totals": {"unlike" (mean), "spacing_cm"
        (root mean square), "wall_deg" (mean, signed), "missing", "unseen", "guessed" (how many of the holds put are
        ones with grip.GUESS_SAY of their model guessed)}}. On T-nuts, each free hold also has "tnut" ([u, v] of the
        one it's bolted to; None if no T-nut of its wall was near enough: "no_tnut"), "moved_cm" (how far that moved
        it from where the climb wanted it), "bolt_found" (whether its bolt hole was found in photos, or its middle
        taken); the totals "no_tnut" and "moved_cm" (root mean square); and the plan "tnuts": {panel id: [[u, v]]}, all
        of the walls' used, to draw.

    Raises:
        ValueError: the gym has nothing to set with, or (on T-nuts) its walls have no T-nuts known.
    """
    np = _np()
    if mode not in ("free", "as set"):
        raise ValueError("mode is free or as set")
    tnuts = tnuts and mode == "free"
    if tnuts and not any(p.get("tnuts") is not None and len(p["tnuts"]) for p in gym["panels"]):
        raise ValueError("no T-nuts have been found in these walls' photos yet, so holds can't be put on them: set it without")
    got = _free(cl, gym, progress, tnuts) if mode == "free" else _as_set(cl, gym, progress)
    out = {"v": VERSION, "mode": mode, "made": time.time(), "found": got is not None, "tnuts_on": tnuts}
    if got is None:
        return out
    R, t = got["R"], got["t"]
    panels = gym["panels"]
    holds = []
    for i, h in enumerate(cl["holds"]):
        wanted = got["wanted"][i] if "wanted" in got else R @ h["x"] + t
        kind = "foot" if h["role"] == "foot" else "hand"
        one = {"id": h["id"], "role": h["role"], "wanted": [round(float(x), 4) for x in wanted], "rock": h["summary"],
               "rock_overhang_deg": h["overhang_deg"], "unseen": h["unseen"], "given": h["given"],
               "edge_mm": None if h["rec"] is None else round(float(h["rec"].get("edge_mm", 0.0)), 1)}
        if mode == "free":
            p, lib, turn = panels[got["panel"][i]], got["library"][got["lib"][i]], float(got["turn"][i])
            at, off, unlike = [float(got["u"][i]), float(got["v"][i])], float(got["off"][i]), float(got["unlike"][i, got["lib"][i]])
            order = np.argsort(got["unlike"][i])
            one["others"] = [] if h["unseen"] else [
                {"lib": got["library"][j]["id"], "turn_deg": float(got["turns"][i, j]), "unlike": round(float(got["unlike"][i, j]), 3)}
                for j in order[:4] if j != got["lib"][i]][:3]
            wall = np.stack([p["u"], p["v"], p["n"]], 1) @ _spin(turn)
            one.update(panel=p["id"], at=[round(x, 3) for x in at], turn_deg=turn, wall_deg=round(p["overhang_deg"] - h["overhang_deg"], 1),
                       p=[round(float(x), 4) for x in p["o"] + at[0] * p["u"] + at[1] * p["v"]])
            if got.get("snapped"):
                k, j = (int(x) for x in got["snapped"]["tnut"][i])
                one.update(tnut=[round(float(x), 4) for x in panels[k]["tnuts"][j]] if k >= 0 else None, no_tnut=k < 0,
                           moved_cm=round(100 * float(got["snapped"]["moved"][i]), 1), bolt_found=lib.get("bolts") is not None and len(lib["bolts"]) > 0)
        else:
            s = int(got["set"][i])
            if s < 0:
                holds.append({**one, "missing": True})
                continue
            inst, lib, unlike = got["there"][s], got["library"][s], float(got["unlike"][i, s])
            wall = inst["R"]
            off = float((wanted - inst["p"]) @ wall[:, 2])
            one.update(set=inst["id"], p=[round(float(x), 4) for x in inst["p"]],
                       wall_deg=round(overhang_deg(wall[:, 2]) - h["overhang_deg"], 1))
        one.update(lib=lib["id"], unlike=None if h["unseen"] else round(unlike, 3), guessed=round(float(lib.get("guessed") or 0.0), 2),
                   spacing_cm=round(100 * SPACE_SD_M * math.sqrt(max(0.0, float(got["space"][i]))), 1), off_wall_cm=round(100 * off, 1))
        # the gym's hold as it's put, in the rock hold's own frame: the two summaries then speak of the same directions
        as_put = grip.turned(lib["rec"], h["frame"] @ R.T @ wall)
        one["hold"] = grip.summary(as_put, kind, towards=h["summary"]["pull"] if h["summary"] else None)
        holds.append(one)
    put = [h for h in holds if not h.get("missing")]
    seen = [h["unlike"] for h in put if h["unlike"] is not None]
    out.update(score=round(got["score"], 2), yaw_deg=round(got["yaw_deg"], 1), shift=[round(float(x), 4) for x in t], holds=holds,
               totals={"unlike": round(float(np.mean(seen)), 3) if seen else None,
                       "spacing_cm": round(float(np.sqrt(np.mean([h["spacing_cm"] ** 2 for h in put]))), 1) if put else None,
                       "wall_deg": round(float(np.mean([h["wall_deg"] for h in put])), 1) if put else None,
                       "missing": len(holds) - len(put), "unseen": sum(1 for h in holds if h["unseen"]),
                       "guessed": sum(1 for h in put if h["guessed"] >= grip.GUESS_SAY)})
    if got.get("snapped"):
        out["totals"].update(no_tnut=sum(1 for h in holds if h.get("no_tnut")),
                             moved_cm=round(float(np.sqrt(np.mean([h["moved_cm"] ** 2 for h in holds]))), 1))
        used = {h["panel"] for h in holds}
        out["tnuts"] = {p["id"]: [[round(float(x), 4) for x in t] for t in p["tnuts"]] for p in panels if p["id"] in used and p.get("tnuts") is not None}
    return out


# ------------------------------------------------------------------------------------------------------------ files
def _plain(x):
    """numpy's numbers and arrays as json's."""
    np = _np()
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, np.generic):
        return x.item()
    raise TypeError(type(x).__name__)


def keep(gym_dir: Path, plan: dict) -> dict:
    """Keep a plan in its gym's folder (FOLDER/<id>.json), giving it an id if it has none: the plan, with it."""
    folder = Path(gym_dir) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    plan = {**plan, "id": plan.get("id") or secrets.token_hex(4)}
    tmp = folder / f"{plan['id']}.json.partial"
    tmp.write_text(json.dumps(plan, default=_plain))
    tmp.replace(folder / f"{plan['id']}.json")
    return plan


def kept(gym_dir: Path, pid: str) -> dict | None:
    """A plan kept by keep(), or None."""
    if not isinstance(pid, str) or not pid or any(c not in "0123456789abcdef" for c in pid):
        return None
    try:
        got = json.loads((Path(gym_dir) / FOLDER / f"{pid}.json").read_text())
        return got if isinstance(got, dict) else None
    except (OSError, ValueError):
        return None


def listed(gym_dir: Path) -> list[dict]:
    """A gym's kept plans without their holds (but how many: "holds_n"), newest first."""
    out = []
    for path in (Path(gym_dir) / FOLDER).glob("*.json"):
        got = kept(gym_dir, path.stem)
        if got:
            out.append({**{k: v for k, v in got.items() if k != "holds"}, "holds_n": len(got.get("holds") or [])})
    return sorted(out, key=lambda p: -(p.get("made") or p.get("asked") or 0))


def library(gym_dir: Path, progress=None) -> list[dict]:
    """A gym's library holds for the setter (library_hold()), from holdlib's models. Each one's records are kept in
    GRIPS/<id>.npz beside the library and made again only when its model changes; those of holds the library no
    longer has are deleted."""
    np = _np()
    import holdlib
    gym_dir = Path(gym_dir)
    lib = holdlib.Library(gym_dir)
    folder = gym_dir / GRIPS
    folder.mkdir(parents=True, exist_ok=True)
    entries = [e for e in lib.holds if e.get("kind") != "volume"]
    import holdtypes
    put_by = {k for k, v in holdtypes.marks(gym_dir).items() if v.get("state")}     # hidden or deleted by editors: measured still, never set
    out = []
    for i, e in enumerate(entries):
        model = gym_dir / "holds" / f"{e['id']}.npz"
        try:
            st = model.stat()
        except OSError:
            continue
        stamp = [float(st.st_size), float(st.st_mtime_ns // 1000)]
        got = grip.load(folder / f"{e['id']}.npz")
        recs = None
        if got and [float(x) for x in got[1].get("stamp", [])] == stamp:
            recs = {float(k): v for k, v in got[0].items()}
            if set(recs) != set(grip.COARSE_MM):
                recs = None
        if recs is None:
            m = holdlib.load_map(gym_dir, e["id"])
            if m is None or not len(m["F"]):
                continue
            one = library_hold(e["id"], m["V"], m["F"], e.get("r_m"), max(1, int(e.get("count") or 1)), e.get("kind") or "hold", captured=True)
            grip.save(folder / f"{e['id']}.npz", one["recs"], stamp=np.array(stamp))
            recs = one["recs"]
        one = library_hold(e["id"], np.zeros((0, 3)), np.zeros((0, 3), int), e.get("r_m") or 0.05, max(1, int(e.get("count") or 1)),
                           e.get("kind") or "hold", recs=recs, missing=float(e.get("open") or 0.0))
        one.update(colour=((e.get("colours") or [{}])[0]).get("rgb"), h_m=e.get("h_m"), seen=e.get("seen"), full=e.get("full"))
        if e["id"] not in put_by:
            out.append(one)
        if progress:
            progress(i + 1, len(entries))
    have = {e["id"] for e in lib.holds}
    for path in folder.glob("*.npz"):
        if len(path.stem) == 8 and all(c in "0123456789abcdef" for c in path.stem) and path.stem not in have:
            path.unlink(missing_ok=True)
    return out


def gym(root: Path, gid: str, meshes: Path, section: str | None = None, progress=None) -> dict:
    """A gym for the setter, from what gyms.py keeps of it.

    Args:
        root: the gyms' folder (<data>/gyms). gid: the gym. meshes: the meshes' folder (<data>/meshes).
        section: which of its walls' sections (captures tied to one another share one frame; those that aren't are
            sections of their own); the one with the most wall, unless given.

    Returns:
        plan()'s gym, with "id", "name", "section" and "sections" ([{id, area_m2, panels}], all of them).

    Raises:
        ValueError: no such gym, or section, or it has no walls yet.
    """
    np = _np()
    import gyms
    import gymwall
    about = gyms.get(root, gid)
    if about is None:
        raise ValueError("no such gym")
    gym_dir = gyms.folder(root, gid)
    sections = gymwall.load(gym_dir)["sections"]
    sizes = [{"id": s["id"], "area_m2": round(sum(p.get("area_m2") or 0 for p in s["panels"]), 2), "panels": len(s["panels"])} for s in sections]
    if not sections:
        raise ValueError("the gym has no walls yet")
    sec = next((s for s in sections if s["id"] == section), None) if section else max(sections, key=lambda s: sum(p.get("area_m2") or 0 for p in s["panels"]))
    if sec is None:
        raise ValueError("the gym has no such section")
    panels = section_panels(sec)
    records = [r for r in (gyms.record(Path(meshes) / c["mesh"]) for c in about.get("captures") or [] if c.get("mesh")) if r]
    for p in panels:
        p["tnuts"] = None
    for p, found in zip(panels, section_tnuts(sec, records, panels)):
        p["tnuts"] = found
    there = []
    for s in gyms.set_now(gym_dir, records):
        if s["section"] == sec["id"] and s.get("matrix") and s.get("lib"):
            M = np.asarray(s["matrix"], float).reshape(4, 4).T
            there.append(instance(s["hold"], s["lib"], M[:3, 3], M[:3, :3]))
    lib = library(gym_dir, progress)
    holes = library_holes(records)
    for e in lib:
        e["holes"] = holes.get(e["id"]) or []
        e["bolts"] = bolts_of(e["holes"], e["r_m"])
    return {"id": gid, "name": about.get("name"), "section": sec["id"], "sections": sizes, "panels": panels,
            "library": lib, "set": there}


def board_gym(root: Path, gid: str, meshes: Path, family: str, boards_dir: Path, progress=None) -> dict:
    """A training board in a gym, for the setter: its holds where they are on it, as "as set" sets with, each its board
    library's (gyms.run()'s `board`). The section is the one of the gym's walls most of the board's holds are on.

    Returns:
        plan()'s gym, as gym() has it, with "board" (the family) and "mesh" (the capture its holds are from).

    Raises:
        ValueError: no such gym, or none of its walls has that board's holds known on it.
    """
    np = _np()
    import gyms
    import gymwall
    about = gyms.get(root, gid)
    if about is None:
        raise ValueError("no such gym")
    gym_dir = gyms.folder(root, gid)
    records = [r for r in (gyms.record(Path(meshes) / c["mesh"]) for c in about.get("captures") or [] if c.get("mesh")) if r]
    on = [s for s in gyms.set_now(gym_dir, records) if s.get("board") == family and s.get("board_lib") and s.get("matrix")]
    if not on:
        raise ValueError("none of this gym's captures has that board's holds on it yet")
    sections = gymwall.load(gym_dir)["sections"]
    counts = {}
    for s in on:
        counts[s["section"]] = counts.get(s["section"], 0) + 1
    sec = next(x for x in sections if x["id"] == max(counts, key=counts.get))
    there, mesh = [], None
    for s in on:
        if s["section"] == sec["id"]:
            mesh = s["mesh"]
            M = np.asarray(s["matrix"], float).reshape(4, 4).T
            there.append(instance(s["hold"], s["board_lib"], M[:3, 3], M[:3, :3]))
    sizes = [{"id": x["id"], "area_m2": round(sum(p.get("area_m2") or 0 for p in x["panels"]), 2), "panels": len(x["panels"])} for x in sections]
    return {"id": gid, "name": about.get("name"), "section": sec["id"], "sections": sizes, "panels": section_panels(sec),
            "library": library(gyms.board_dir(boards_dir, family), progress), "set": there, "board": family, "mesh": mesh}


def section_panels(sec: dict) -> list[dict]:
    """A section of a gym's walls (gymwall's) as panel()s, each reaching as far as a hold on it can be."""
    import gymwall
    out = []
    for rec in sec["panels"]:
        p = gymwall.Panel.of(rec)
        grid, u0, v0 = p.reach()
        out.append(panel(p.id, p.o, p.u, p.v, p.n, grid, u0, v0, gymwall.CELL, p.kind))
    return out


def section_tnuts(sec: dict, records: list[dict], panels: list[dict]):
    """The T-nuts its captures found (gyms.run()'s "tnuts", tnuts.py) on each of a section's panels (section_panels()):
    [[k, 2] u, v] in the panels' order, those several captures found as one."""
    np = _np()
    import gymwall
    import tnuts
    by_mesh = {r["mesh"]: r for r in records}
    pts = []
    for m in sec["meshes"]:
        rec = by_mesh.get(m["mesh"])
        to = {"scale": m["scale"], "rot": m["rot"], "shift": m["shift"]}
        for t in (rec or {}).get("tnuts") or []:
            pts.append({"p": [float(x) for x in gymwall.apply(to, t["p"])], "views": t.get("views"), "d_mm": t.get("d_mm")})
    out = [np.zeros((0, 2)) for _ in panels]
    pts = tnuts.merged(pts)
    if not pts or not panels:
        return out
    pi, a, b, off, ok = _on_panels(np.array([t["p"] for t in pts]), panels)
    for k in range(len(panels)):
        mine = ok & (pi == k) & (np.abs(off) < 0.03)
        out[k] = np.stack([a[mine], b[mine]], 1)
    return out


def library_holes(records: list[dict]) -> dict:
    """The holes found in each library hold (gyms.run()'s holds' "holes", in its model's coordinates), those several
    captures found as one: {library id: [{p, d_mm, views, bolt, ...}]}."""
    import tnuts
    got: dict[str, list] = {}
    for rec in records:
        for h in rec.get("holds") or []:
            if h.get("lib") and h.get("holes"):
                got.setdefault(h["lib"], []).extend(h["holes"])
    return {k: tnuts.merged(v, HOLE_SAME_M) for k, v in got.items()}


def bolts_of(holes: list[dict], r_m: float):
    """A library hold's bolt holes [k, 3] (its model's coordinates), from those found: those wide enough for a bolt
    (tnuts.BOLT_MM) and within its footprint; None if none (the setter then takes its middle). A set screw's hole
    is no wider than a bolt head's hex socket, which is often all of a bolted hole that's dark, so a narrower hole
    isn't taken for the bolt's: the middle is the better guess."""
    np = _np()
    bolts = [x for x in holes if x.get("bolt") and math.hypot(x["p"][0], x["p"][1]) <= 1.2 * max(r_m, 0.03)]
    return np.array([x["p"] for x in bolts], float) if bolts else None


def climb_of(mesh_dir: Path, set_id: str | None = None, video: str | None = None, progress=None,
             names: str = "uploader") -> tuple[dict, dict]:
    """A climb for the setter from a mesh's folder: the holds of one of its sets of beta, or of one of its videos'.

    Args:
        names: what a video's climb is called by: beta.video_name()'s.

    Returns:
        (climb()'s, {"mesh", "set" or "video", "name", "scale": {"metres_per_unit", "low", "high", "method"}}).

    Raises:
        ValueError: the mesh's size isn't known, or it has no such set or video, or that has no holds.
    """
    import beta
    import describe
    import gyms
    mesh_dir = Path(mesh_dir)
    try:
        size = json.loads((mesh_dir / "scale.json").read_text())
        mpu = float(size["metres_per_unit"])
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("the mesh's size isn't known, so neither is how far apart its holds are") from None
    about = {"mesh": mesh_dir.name, "scale": {k: size.get(k) for k in ("metres_per_unit", "low", "high", "method")}}
    if set_id:
        one = next((s for s in beta.load_sets(mesh_dir) if s["id"] == set_id), None)
        if one is None:
            raise ValueError("the mesh has no such set of beta")
        holds = [{"id": h.get("id"), "p": h["p"], "role": h.get("role"), "r_m": h.get("r_m")} for h in one.get("holds") or []]
        about.update(set=set_id, name=one.get("name"))
    else:
        record = beta.apply_edits(beta.load(mesh_dir), beta.load_edits(mesh_dir))
        one = next((v for v in (record or {}).get("videos") or [] if v.get("tag") == video), None)
        if one is None:
            raise ValueError("the mesh has no such video's beta")
        holds = [{"id": h.get("id"), "p": h["p"], "role": h.get("role")} for h in one.get("holds") or [] if not h.get("off")]
        about.update(video=video, name=beta.video_name(one, names))
    if not holds:
        raise ValueError("that has no holds")
    V, F = gyms.read_mesh(mesh_dir)
    return climb(V, F, describe.apply(holds, describe.load(mesh_dir)), mpu, progress=progress), about


def text(plan: dict) -> str:
    """A plan as lines to read."""
    if not plan.get("found"):
        return "The climb fits on none of the gym's walls."
    t = plan["totals"]
    lines = [f"{plan['mode']}: holds unlike by {t['unlike']} on average (0 the same), spacing out by {t['spacing_cm']} cm, "
             f"wall {t['wall_deg']:+.0f}° against the rock's, {t['missing']} missing, {t['unseen']} the mesh doesn't show, "
             f"{t.get('guessed', 0)} of the gym's holds part guessed"]
    for h in plan["holds"]:
        rock = h["rock"]["text"] if h.get("rock") else "not in the mesh"
        if h.get("missing"):
            lines.append(f"  {str(h['id']):>10s} {h['role']:6s} nothing near enough on the wall | rock: {rock}")
            continue
        where = f"{h['panel']} at {h['at'][0]:.2f}, {h['at'][1]:.2f} m, turned {h['turn_deg']:.0f}°" if "panel" in h else f"the hold {h['set']}"
        lines.append(f"  {str(h['id']):>10s} {h['role']:6s} {h['lib']} on {where}: unlike {h['unlike']}, spacing {h['spacing_cm']} cm, "
                     f"wall {h['wall_deg']:+.0f}° | rock ({h['edge_mm']} mm mesh): {rock} | hold: {h['hold']['text']}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    """python3 backend/replica.py <data folder> <gym> <mesh> (--set ID | --video TAG) [--as-set] [--section ID] [--keep]"""
    import argparse
    ap = argparse.ArgumentParser(description="Set a climb from a mesh in a gym, from its library of holds.")
    ap.add_argument("data", type=Path, help="the data folder (with gyms/ and meshes/)")
    ap.add_argument("gym")
    ap.add_argument("mesh")
    ap.add_argument("--set", dest="set_id", help="one of the mesh's sets of beta")
    ap.add_argument("--video", help="one of its videos' beta, by its tag")
    ap.add_argument("--as-set", action="store_true", help="use only holds where they are on the walls now")
    ap.add_argument("--section", help="which of the gym's walls' sections")
    ap.add_argument("--keep", action="store_true", help="keep the plan in the gym's folder")
    a = ap.parse_args(argv)
    if bool(a.set_id) == bool(a.video):
        ap.error("give one of --set and --video")
    import gyms
    try:
        g = gym(a.data / "gyms", a.gym, a.data / "meshes", a.section)
        cl, about = climb_of(a.data / "meshes" / a.mesh, a.set_id, a.video)
        got = {**plan(cl, g, "as set" if a.as_set else "free"), **about, "gym": a.gym, "section": g["section"]}
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(text(got))
    if a.keep:
        print("kept as", keep(gyms.folder(a.data / "gyms", a.gym), got)["id"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
