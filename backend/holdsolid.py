"""Holds of a climb's beta as solids to make: 3D printed, or machined in wood, and bolted to a wall's T-nuts.

A hold is {id, p, r_m, role} (a set of beta's, or a video's): the rock's mesh within r_m of p, cut square to a plane (the
wall it's to go on), closed down to a flat back on that plane, with a hole for its bolt and its head's seat, and a
screw's hole to stop it turning (or screws alone, where it's too thin for a bolt).

    the plane   walls(): one flat wall for the whole climb where its rock is flat enough (the plane fitted to the rock
                round all its holds), so that holds set on one wall leaning as it does are each turned as on the rock;
                as few walls as it takes where it isn't (a climb round a corner or over a lip). Or each wall turned to
                lean as a wall of a given angle does; or each hold square to the rock's face round itself. A hold
                whose rock is further off its wall than TILT_MAX_DEG is cut that far off its rock instead (a wedge
                that thick isn't a hold), and says what wall its back wants.
    print       the surface as the mesh has it, lips and pockets that overhang the plane too (columns() finds every
                surface a line through the plane crosses, not only the first), its rim rounded.
    wood        only what a cutter coming straight down at the plane reaches (the top surface), smoothed: roughness
                under about smooth_mm gone, every edge rounded to edge_mm, and no hollow tighter than the cutter.
    how fine    look(): the mesh's triangles at the hold, how much of it is a mesher's bridging or missing, and how far
                anything stands out of its own face. A hold the mesh shows only as a bulge is still made, and says so.

The solid is made as a field on a grid (above zero inside, in millimetres) and its surface taken by marching tetrahedra,
so it's closed whatever the mesh was. In its file x is right, y up the wall, z out of it, the back on z = 0, in
millimetres: as it lies on a printer's bed, or a router's.

    holdsolid.py <mesh folder> (--set <id> | --video <tag>) <out folder> [--holds a,b] [--wood] [--smooth mm]
        [--edge mm] [--tool mm] [--across mm] [--bolt 3/8|M10] [--head cap|countersunk] [--fixing auto|bolt|screws]
        [--plane climb|own] [--wall deg] [--tilt-max deg]
"""
from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

VERSION = 1
WALL_M = 0.35               # the rock's face at a hold, for the climb's plane, is what's within this of it (replica.py's)
WALL_NEAR_M = 0.12          # and what's nearer than about this counts for most of which way it faces
TILT_MAX_DEG = 20.0         # a hold's back is at most this far off the rock's face round it
R_M = (0.075, 0.03, 0.15)   # a hold's reach where it says none, and the least and most (beta.py's HOLD_R_*)
CELL_MM = 1.0               # the grid's step, for holds up to CELLS across; coarser for bigger ones
CELLS = 200
FLOOR_MM = 6.0              # the least there is between the back and the rock's surface anywhere
THICK_MAX_MM = 80.0         # a hold stands no further off its back than this: rock that falls away further is left flat
RIM_MM = 5.0                # a hole's recess comes no nearer the hold's rim than this
SEAT_MM = 13.0              # the least a bolt's head has under it (hold makers ask half an inch behind the washer)
LEVER = 0.5                 # a bolt is no further from the hold's middle than this share of its reach (EN 12572-3's 3:1)
SCREW_SEAT_MM = 6.0         # and a screw's
SCREW_GRIP_MM = 12.0        # a screw's head sits no higher off the wall than this, so one length of screw does for all
SCREW_TWO_MM = 65.0         # a bolted hold reaching further than this from its bolt gets a second screw, to stop it turning
SCREW_NEAR = 0.5            # ... as does one whose screw had to go nearer its bolt than this share of that reach
ARROW_MM = (12.0, 0.6)      # the arrow on a printed hold's back that points up the wall: its length, and how deep
SIMPLIFY_MM = 0.04          # the solid's flat parts are made of fewer triangles, none moving its surface more than this
FINE_MM, COARSE_MM = 3.0, 8.0   # triangles up to the first show a hold's edges; past the second, only that it bulges
GUESS_MM, GUESS_TIMES = 20.0, 4.0       # a mesher's bridging of what no photo saw (grip.py's)
# hardware, millimetres. A bolt's hole; for a cap head (a flat seat, the head on a washer): its recess, wide enough for
# the washer, and how far head and washer stand off the seat; for a countersunk head: how wide it is and its cone's
# angle. A wood screw's hole and its countersunk head's width.
BOLTS = {"3/8": {"name": '3/8"-16', "hole": 10.5, "cap": {"recess": 22.0, "stand": 11.5, "bolt": 'socket head cap screw (9/16" head)',
                                                         "washer": '3/8" SAE flat washer (13/16" across)'},
                 "countersunk": {"across": 20.0, "angle": 82.0, "bolt": "flat (countersunk) socket head screw, 82 degrees"}},
         "M10": {"name": "M10", "hole": 11.0, "cap": {"recess": 22.0, "stand": 12.5, "bolt": "socket head cap screw (ISO 4762, 16 mm head)",
                                                      "washer": "M10 flat washer (20 mm across, ISO 7089)"},
                 "countersunk": {"across": 21.0, "angle": 90.0, "bolt": "countersunk socket head screw (ISO 10642), 90 degrees"}}}
SCREW = {"name": "4.5-5 mm (#8-#10) countersunk wood screw", "hole": 5.0, "head": 10.5}
HEADS = ("cap", "countersunk")
DEFAULTS = {"print": {"smooth_mm": 0.0, "edge_mm": 3.0, "tool_mm": 0.0},
            "wood": {"smooth_mm": 6.0, "edge_mm": 4.0, "tool_mm": 6.35}}
LIMITS = {"smooth_mm": (0.0, 30.0), "edge_mm": (0.0, 20.0), "tool_mm": (0.0, 25.4), "wall_deg": (-30.0, 90.0), "tilt_max_deg": (0.0, 60.0),
          "across_mm": (2000 * R_M[1], 2000 * R_M[2])}


def _np():
    import numpy as np
    return np


def options(given: dict | None) -> dict:
    """What a solid is made by, from what was asked, each thing checked: {how: "print" | "wood", smooth_mm, edge_mm,
    tool_mm, bolt: "3/8" | "M10", head: "cap" | "countersunk", fixing: "auto" | "bolt" | "screws", plane: "climb" | "own", wall_deg: None (as the
    climb leans) or a wall's overhang, tilt_max_deg, across_mm: None (each hold as big as it's marked) or how wide to
    cut them all}.

    Raises:
        ValueError: something asked for isn't one of those.
    """
    g = dict(given or {})
    how = g.get("how") or "print"
    if how not in DEFAULTS:
        raise ValueError("how: print or wood")
    out = {"how": how, "bolt": g.get("bolt") or "3/8", "head": g.get("head") or "cap", "fixing": g.get("fixing") or "auto", "plane": g.get("plane") or "climb",
           "wall_deg": None, "tilt_max_deg": TILT_MAX_DEG, "across_mm": None}
    if out["bolt"] not in BOLTS:
        raise ValueError(f"bolt: one of {', '.join(BOLTS)}")
    if out["head"] not in HEADS:
        raise ValueError("head: cap or countersunk")
    if out["fixing"] not in ("auto", "bolt", "screws"):
        raise ValueError("fixing: auto, bolt or screws")
    if out["plane"] not in ("climb", "own"):
        raise ValueError("plane: climb or own")
    for k in ("smooth_mm", "edge_mm", "tool_mm", "wall_deg", "tilt_max_deg", "across_mm"):
        v = g.get(k)
        if v is None or v == "":
            v = DEFAULTS[how].get(k, out.get(k))
        if v is not None:
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k}: a number") from None
            lo, hi = LIMITS[k]
            if not (math.isfinite(v) and lo <= v <= hi):
                raise ValueError(f"{k}: from {lo:g} to {hi:g}")
        out[k] = v
    if how == "print":
        out["tool_mm"] = 0.0
    return out


def radius_mm(hold: dict) -> float:
    return 1000 * min(max(float(hold.get("r_m") or R_M[0]), R_M[1]), R_M[2])


# ------------------------------------------------------------------------------------------------- the rock at the holds
def near(V, F, holds: list[dict], metres_per_unit: float):
    """The part of a mesh the holds' solids and the climb's plane are made from: the faces with a corner within reach
    of a hold (WALL_M, or twice its radius where that's more), their vertices renumbered. (V, F)."""
    np = _np()
    V = np.asarray(V)
    F = np.asarray(F).reshape(-1, 3)
    keep = np.zeros(len(V), bool)
    for h in holds:
        p = np.asarray(h["p"], float)
        r = max(WALL_M, 2 * radius_mm(h) / 1000) / metres_per_unit
        for a in range(0, len(V), 2_000_000):
            keep[a:a + 2_000_000] |= ((V[a:a + 2_000_000] - p) ** 2).sum(1) <= r * r
    sub = F[keep[F].any(1)]
    used, inv = np.unique(sub, return_inverse=True)
    return np.asarray(V[used], np.float64), inv.reshape(-1, 3).astype(np.int64)


def _faces(V, F):
    """Each face's middle and its normal, as long as twice its area."""
    np = _np()
    T = V[F]
    return T.mean(1), np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])


def climb_plane(V, F, holds: list[dict], metres_per_unit: float, up=(0.0, 1.0, 0.0)) -> dict:
    """The plane fitted to the rock within WALL_M of some holds (each face counting by its area), facing as the rock
    does: {"n": the way it faces, "o": a point on it (the mesh's units), "overhang_deg" (above zero overhanging, below a
    slab), "off_mm": how far the rock round the holds is from it (RMS)}.

    Raises:
        ValueError: no mesh near the holds.
    """
    np = _np()
    up = np.asarray(up, float) / np.linalg.norm(up)
    mid, cross = _faces(np.asarray(V, float), np.asarray(F).reshape(-1, 3))
    reach = WALL_M / metres_per_unit
    near_any = np.zeros(len(mid), bool)
    for h in holds:
        near_any |= ((mid - np.asarray(h["p"], float)) ** 2).sum(1) <= reach * reach
    if near_any.sum() < 3:
        raise ValueError("no mesh near the climb's holds")
    mid, cross = mid[near_any], cross[near_any]
    w = np.linalg.norm(cross, axis=1)
    o = (mid * w[:, None]).sum(0) / w.sum()
    d = mid - o
    cov = (d * w[:, None]).T @ d / w.sum()
    vals, vecs = np.linalg.eigh(cov)
    n = vecs[:, 0]
    if n @ cross.sum(0) < 0:
        n = -n
    return {"n": [float(x) for x in n], "o": [float(x) for x in o], "overhang_deg": round(_overhang(n, up), 1),
            "off_mm": round(float(math.sqrt(max(vals[0], 0.0))) * metres_per_unit * 1000, 1)}


def _overhang(n, up) -> float:
    np = _np()
    return -math.degrees(math.asin(max(-1.0, min(1.0, float(np.dot(n, up)) / float(np.linalg.norm(n))))))


def local_wall(mid, cross, p, metres_per_unit: float):
    """The way the rock's face round a hold faces: its faces' within WALL_M of the hold (their middles and normals,
    _faces()'s), each by its area and by how near it is (so a hold beside an arete goes by its own side of it more than
    the other). Not the hold's own surface, which can face any way on its wall (a ledge's top faces up). None with no
    mesh there."""
    np = _np()
    d2 = ((mid - np.asarray(p, float)) ** 2).sum(1) * metres_per_unit ** 2
    inside = d2 <= WALL_M * WALL_M
    n = (cross[inside] * np.exp(-d2[inside] / (2 * WALL_NEAR_M ** 2))[:, None]).sum(0)
    size = float(np.linalg.norm(n))
    return n / size if inside.any() and size > 0 else None


def _angle(a, b) -> float:
    np = _np()
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b))))))


def _leaning(n, up, wall_deg: float | None):
    """A plane turned about the level line across it to lean as a wall of wall_deg's overhang does; as it is for a roof
    or a ledge's top, which face no level way, or with no angle given."""
    np = _np()
    flat = n - (n @ up) * up
    if wall_deg is None or np.linalg.norm(flat) <= 0.2:
        return n
    t = math.radians(wall_deg)
    return math.cos(t) * flat / np.linalg.norm(flat) - math.sin(t) * up


def walls(V, F, holds: list[dict], metres_per_unit: float, up=(0.0, 1.0, 0.0), tilt_max_deg: float = TILT_MAX_DEG,
          wall_deg: float | None = None, own: bool = False) -> dict:
    """The flat walls a climb's holds are cut square to: one, fitted to the rock round all of them (climb_plane()), where
    the rock's face at every hold is within tilt_max_deg of it; else as few as leave every hold that near its own (a
    climb that turns a corner or goes over a lip is set on as many walls in a gym too).

    Args:
        holds: all the climb's, not only those to be made, so a hold comes out the same whichever others are made.
        wall_deg: the overhang of the wall the holds are for: each wall is turned to lean that much (_leaning()), so a
            hold is to gravity as on the rock once on a wall of that angle.
        own: no walls shared: each hold square to the rock's face round itself.

    Returns:
        {"walls": [{"n", "overhang_deg", "rock_deg": the rock's own lean there, "holds": how many, "off_mm"}], "of":
        each hold's wall (an index into walls), "local": the rock's face at each hold (None where the mesh has none)}.

    Raises:
        ValueError: no mesh near the holds.
    """
    np = _np()
    up = np.asarray(up, float) / np.linalg.norm(up)
    mid, cross = _faces(np.asarray(V, float), np.asarray(F).reshape(-1, 3))
    local = [local_wall(mid, cross, h["p"], metres_per_unit) for h in holds]
    seen = [i for i, n in enumerate(local) if n is not None]
    if not seen:
        raise ValueError("no mesh near the climb's holds")
    W = np.array([local[i] for i in seen])

    def groups(k):      # the holds in k groups by which way their rock faces, the groups' middles started far apart
        C = [W.mean(0) / max(np.linalg.norm(W.mean(0)), 1e-9)]
        while len(C) < k:
            C.append(W[np.argmin(np.max(W @ np.array(C).T, axis=1))])
        C = np.array(C)
        for _ in range(20):
            label = np.argmax(W @ C.T, axis=1)
            C = np.array([W[label == j].sum(0) if (label == j).any() else C[j] for j in range(k)])
            C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-9)
        return np.argmax(W @ C.T, axis=1), C

    label, C = np.arange(len(seen)), W
    if not own:
        for k in range(1, len(seen) + 1):
            label, C = groups(k)
            if all(_angle(W[i], C[label[i]]) <= tilt_max_deg for i in range(len(seen))):
                break
    out, of = [], [0] * len(holds)
    for j in sorted(set(label.tolist())):
        members = [seen[i] for i in np.flatnonzero(label == j)]
        n, off = C[j], None
        if not own:         # the plane fitted to the rock round the wall's holds, where every one of them is near enough to it
            fit = climb_plane(V, F, [holds[i] for i in members], metres_per_unit, up)
            off = fit["off_mm"]
            if all(_angle(local[i], fit["n"]) <= tilt_max_deg for i in members):
                n = np.asarray(fit["n"])
        for i in members:
            of[i] = len(out)
        out.append({"n": [float(x) for x in _leaning(n, up, wall_deg)], "overhang_deg": round(_overhang(_leaning(n, up, wall_deg), up), 1),
                    "rock_deg": round(_overhang(n, up), 1), "holds": len(members), "off_mm": off})
    return {"walls": out, "of": of, "local": local}


def frame(n, own, up=(0.0, 1.0, 0.0), tilt_max_deg: float = TILT_MAX_DEG, along=None):
    """A hold's frame: rows x (right), y (up the wall), z (out of it), and how its back lies to its own face.

    Args:
        n: the plane it's wanted cut square to (its wall's). own: the way the rock's face round it faces (local_wall()).
        along: which way the climb goes, for a plane too level to have an up of its own (a roof).

    Returns:
        (the frame, {"tilt_deg": the rock's face round it off the plane it's cut to, "wanted_deg": off the plane wanted,
        "limited": whether it was cut nearer the rock's face than wanted}).
    """
    np = _np()
    n = np.asarray(n, float) / np.linalg.norm(n)
    up = np.asarray(up, float) / np.linalg.norm(up)
    wanted = math.degrees(math.acos(max(-1.0, min(1.0, float(n @ own))))) if own is not None else 0.0
    z, limited = n, False
    if own is not None and wanted > tilt_max_deg:       # as far towards the plane wanted as the limit lets it go
        axis = np.cross(own, n)
        axis /= np.linalg.norm(axis)
        t = math.radians(tilt_max_deg)
        z = own * math.cos(t) + np.cross(axis, own) * math.sin(t) + axis * (axis @ own) * (1 - math.cos(t))
        limited = True
    y = up - (up @ z) * z
    if np.linalg.norm(y) < 0.3:
        y = np.asarray(along, float) - (np.asarray(along, float) @ z) * z if along is not None else np.zeros(3)
        if np.linalg.norm(y) < 1e-6:
            y = np.cross(z, [1.0, 0.0, 0.0] if abs(z[0]) < 0.9 else [0.0, 0.0, 1.0])
    y /= np.linalg.norm(y)
    return np.stack([np.cross(y, z), y, z]), {"tilt_deg": round(min(wanted, tilt_max_deg) if limited else wanted, 1),
                                                "wanted_deg": round(wanted, 1), "limited": limited}


def look(X, F, r_mm: float) -> dict:
    """How well a mesh shows a hold: {edge_mm: its triangles' median edge there, guessed: the share of its surface that's
    a mesher's bridging (much longer triangles), relief_mm: how far the surface stands off its own flat (the middle 90%
    of it), faces, grade: "fine" | "soft" | "coarse" | "none", notes: what to know, in words}.

    Args:
        X: the mesh's vertices in millimetres from the hold's middle (any frame). r_mm: the hold's reach.
    """
    np = _np()
    T = X[F]
    mid = T.mean(1)
    T = T[(mid ** 2).sum(1) <= r_mm * r_mm]
    if len(T) < 3:
        return {"edge_mm": None, "guessed": 1.0, "relief_mm": 0.0, "faces": int(len(T)), "grade": "none",
                "notes": ["the mesh has nothing here: no hold can be made of it"]}
    E = np.stack([np.linalg.norm(T[:, a] - T[:, b], axis=1) for a, b in ((0, 1), (1, 2), (2, 0))])
    edge = float(np.median(E))
    area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
    guessed = float(area[E.max(0) > max(GUESS_MM, GUESS_TIMES * edge)].sum() / max(area.sum(), 1e-9))
    mid = T.mean(1)
    c = (mid * area[:, None]).sum(0) / area.sum()
    d = mid - c
    vals, vecs = np.linalg.eigh((d * area[:, None]).T @ d)
    off = d @ vecs[:, 0]
    order = np.argsort(off)
    share = np.cumsum(area[order]) / area.sum()
    at = lambda q: off[order][min(int(np.searchsorted(share, q)), len(off) - 1)]  # noqa: E731
    relief = float(at(0.95) - at(0.05))
    grade = "coarse" if edge > COARSE_MM or guessed > 0.5 else "soft" if edge > FINE_MM or guessed > 0.25 else "fine"
    notes = []
    if edge > COARSE_MM:
        notes.append(f"the mesh's triangles here are {edge:.0f} mm: it shows a bulge or a hollow, not the hold's edges")
    elif edge > FINE_MM:
        notes.append(f"the mesh's triangles here are {edge:.0f} mm: edges and lips smaller than about {2 * edge:.0f} mm aren't in it")
    if guessed > 0.25:
        notes.append(f"{round(100 * guessed)}% of it is the mesher's guess at what no photo saw")
    if relief < max(4.0, edge):
        notes.append(f"nothing here stands more than {relief:.0f} mm out of the rock's face: little to hold")
    return {"edge_mm": round(edge, 1), "guessed": round(guessed, 2), "relief_mm": round(relief, 1), "faces": int(len(T)), "grade": grade, "notes": notes}


# ------------------------------------------------------------------------------------------------- columns through the rock
def columns(X, F, n: int, cell: float):
    """Where lines along z through a grid's points cross a mesh: for each crossing its column (ix * n + iy; the grid's
    points are at (i - n // 2) * cell on x and y), its z, and whether the surface faces up (+z) there."""
    np = _np()
    T = X[F]
    nz = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])[:, 2]
    x, y, z = T[:, :, 0], T[:, :, 1], T[:, :, 2]
    half = n // 2
    lo = np.ceil(np.stack([x.min(1), y.min(1)], 1) / cell + half).astype(np.int64)
    hi = np.floor(np.stack([x.max(1), y.max(1)], 1) / cell + half).astype(np.int64)
    lo, hi = np.maximum(lo, 0), np.minimum(hi, n - 1)
    span = (hi - lo + 1).max(1)
    den = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    ok = ((hi - lo + 1).min(1) > 0) & (np.abs(den) > 1e-9)
    cols, zs, fronts = [], [], []
    k = 1
    while ok.any():
        pick = np.flatnonzero(ok & (span <= k))
        ok[pick] = False
        step = max(1, 2_000_000 // (k * k))
        for a in range(0, len(pick), step):
            t = pick[a:a + step]
            ii = lo[t, 0][:, None] + np.arange(k)
            jj = lo[t, 1][:, None] + np.arange(k)
            px = ((ii - half) * cell)[:, :, None]
            py = ((jj - half) * cell)[:, None, :]
            x0, x1, x2, y0, y1, y2 = (v[t][:, None, None] for v in (x[:, 0], x[:, 1], x[:, 2], y[:, 0], y[:, 1], y[:, 2]))
            d = den[t][:, None, None]
            wa = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / d
            wb = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / d
            wc = 1 - wa - wb
            inside = (wa >= 0) & (wb >= 0) & (wc >= 0) & (ii <= hi[t, 0][:, None])[:, :, None] & (jj <= hi[t, 1][:, None])[:, None, :]
            ti, a_, b_ = np.nonzero(inside)
            zz = wa[ti, a_, b_] * z[t[ti], 0] + wb[ti, a_, b_] * z[t[ti], 1] + wc[ti, a_, b_] * z[t[ti], 2]
            cols.append(ii[ti, a_] * n + jj[ti, b_])
            zs.append(zz)
            fronts.append(nz[t[ti]] > 0)
        k *= 2
    if not cols:
        return np.zeros(0, np.int64), np.zeros(0), np.zeros(0, bool)
    return np.concatenate(cols), np.concatenate(zs), np.concatenate(fronts)


def surfaces(col, z, front, n: int, hollows: bool = True):
    """Columns' crossings as the solid under the surface: each column's top (the highest place a line coming down goes
    into the rock), and the hollows under it (where it comes out of the rock again and, further down, goes back in:
    under a lip, or in a pocket's roof).

    Returns:
        (H: n x n, NaN where a column crosses nothing; hollows: (column, z it starts at, z it ends at below), the
        highest first within a column; none unless `hollows`).
    """
    np = _np()
    H = np.full(n * n, np.nan)
    empty = (np.zeros(0, np.int64), np.zeros(0), np.zeros(0))
    if not len(col):
        return H.reshape(n, n), empty
    order = np.lexsort((-z, col))
    col, z, front = col[order], z[order], front[order]
    same = np.r_[False, (col[1:] == col[:-1]) & (front[1:] == front[:-1]) & (np.abs(z[1:] - z[:-1]) < 1e-5)]    # an edge two faces share, found twice
    col, z, front = col[~same], z[~same], front[~same]
    first = np.flatnonzero(np.r_[True, col[1:] != col[:-1]])
    rank = np.arange(len(col)) - np.repeat(first, np.diff(np.r_[first, len(col)]))
    inside = np.zeros(n * n, np.int64)          # how many surfaces a line coming down a column is inside of
    ev_col, ev_z, ev_in = [], [], []
    for r in range(min(int(rank.max()) + 1, 24)):
        s = np.flatnonzero(rank == r)
        c, was = col[s], inside[col[s]]
        f = front[s]
        now = np.where(f, was + 1, np.maximum(was - 1, 0))
        inside[c] = now
        change = (was == 0) != (now == 0)
        ev_col.append(c[change])
        ev_z.append(z[s][change])
        ev_in.append(f[change])
    ec, ez, ein = np.concatenate(ev_col), np.concatenate(ev_z), np.concatenate(ev_in)
    order = np.lexsort((-ez, ec))
    ec, ez, ein = ec[order], ez[order], ein[order]
    start = np.r_[True, ec[1:] != ec[:-1]]
    H[ec[start & ein]] = ez[start & ein]
    if not hollows:
        return H.reshape(n, n), empty
    out = np.flatnonzero(~ein[:-1] & ein[1:] & (ec[:-1] == ec[1:]))       # out of the rock, and back into it below
    return H.reshape(n, n), (ec[out], ez[out], ez[out + 1])


def _filled(H, mask):
    """H with its columns that crossed nothing given their nearest neighbour's height, and the share of `mask` that
    was so."""
    np = _np()
    from scipy import ndimage
    bad = np.isnan(H)
    if bad.all():
        raise ValueError("the mesh has nothing here")
    share = float((bad & mask).sum() / max(mask.sum(), 1))
    if bad.any():
        i, j = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
        H = H[i, j]
    return H, share


def _ball(r_cells: float):
    """A ball's footprint on the grid and how far below its top each of its points is."""
    np = _np()
    k = int(math.floor(r_cells))
    a = np.arange(-k, k + 1)
    d2 = a[:, None] ** 2 + a[None, :] ** 2
    fp = d2 <= r_cells * r_cells
    return fp, np.where(fp, np.sqrt(np.maximum(r_cells * r_cells - d2, 0)) - r_cells, 0.0)


def _rolled(H, r_mm: float, cell: float, under: bool):
    """A surface as a ball of radius r rolled along it leaves it: under it (`under`: every edge and peak rounded to r,
    nothing added) or over it (every hollow and inside corner opened to r, nothing taken off)."""
    from scipy import ndimage
    if r_mm < cell:
        return H
    fp, st = _ball(r_mm / cell)
    st = st * cell
    if under:
        return ndimage.grey_dilation(ndimage.grey_erosion(H, footprint=fp, structure=st, mode="nearest"), footprint=fp, structure=st, mode="nearest")
    return ndimage.grey_erosion(ndimage.grey_dilation(H, footprint=fp, structure=st, mode="nearest"), footprint=fp, structure=st, mode="nearest")


def _disc(r_cells: float):
    np = _np()
    k = int(math.ceil(r_cells))
    a = np.arange(-k, k + 1)
    return a[:, None] ** 2 + a[None, :] ** 2 <= r_cells * r_cells


# ------------------------------------------------------------------------------------------------- where it's fixed
def seat_of(bolt: dict, head: str) -> tuple[float, float]:
    """A bolt's head's place in a hold: how wide it's opened above the seat, and how far the head stands off the seat
    (a countersunk head's seat is the foot of its cone)."""
    if head == "countersunk":
        c = bolt["countersunk"]
        return c["across"] + 1.0, (c["across"] - bolt["hole"]) / 2 / math.tan(math.radians(c["angle"] / 2))
    return bolt["cap"]["recess"], bolt["cap"]["stand"]


def fixings(H, R: float, cell: float, bolt: dict, fixing: str = "auto", head: str = "cap") -> dict:
    """Where a hold's bolt and screws go, from its top surface (H: millimetres off its back, the grid's middle the
    hold's).

    A bolt goes where its head's recess is clear of the rim and the head has SEAT_MM under it, as near the middle as it
    can be with its head under the surface and the surface round it level. Its screw (to stop it turning) goes where
    the hold is thick enough for one and level, well off the bolt. A hold that needs it gets a second, on the bolt's
    other side: one that a climber can pull on further than SCREW_TWO_MM from its bolt (a big hold, or one whose bolt
    is off its middle), or whose one screw had to go near its bolt (SCREW_NEAR), where it turns the hold least. A hold
    nowhere thick enough for a bolt gets screws alone ("auto"), two or three.

    Returns:
        {"kind": "bolt" | "screws", "bolt": {"at": [x, y], "seat_mm", "proud_mm": how far the head stands out of the
        surface round it} or None, "screws": [{"at", "seat_mm"}], "notes": []}.
    """
    np = _np()
    from scipy import ndimage
    n = H.shape[0]
    a = (np.arange(n) - n // 2) * cell
    gx, gy = np.meshgrid(a, a, indexing="ij")
    rr = np.hypot(gx, gy)
    notes = []

    def around(r_mm):       # the lowest and highest the surface is within r of each point
        fp = _disc(r_mm / cell)
        return ndimage.minimum_filter(H, footprint=fp, mode="nearest"), ndimage.maximum_filter(H, footprint=fp, mode="nearest")

    got_bolt = None
    if fixing != "screws":
        wide, stand = seat_of(bolt, head)
        rc = wide / 2
        lo, hi = around(rc)
        ok = (rr <= min(R - rc - RIM_MM, LEVER * R)) & (lo >= SEAT_MM + 2)
        if not ok.any() and fixing == "bolt":       # asked for whatever: where it's thickest
            ok = rr <= max(R - rc - RIM_MM, cell)
            notes.append(f"it's thinner than a bolt's head wants under it ({SEAT_MM:.0f} mm): tighten it gently, or use screws")
        if ok.any():
            seat = np.maximum(np.minimum(lo - stand, lo - 2), np.minimum(SEAT_MM, lo - 1))
            seat = np.maximum(seat, 2.0)
            proud = np.maximum(seat + stand - lo, 0)
            cost = np.where(ok, 3 * proud + 0.3 * (hi - lo) + 0.25 * rr - (0 if fixing != "bolt" else 2 * np.minimum(lo, SEAT_MM)), np.inf)
            i, j = np.unravel_index(int(np.argmin(cost)), cost.shape)
            got_bolt = {"at": [float(gx[i, j]), float(gy[i, j])], "seat_mm": round(float(seat[i, j]), 1), "proud_mm": round(float(proud[i, j]), 1)}
            if proud[i, j] > 1:
                notes.append(f"its bolt's head stands {proud[i, j]:.0f} mm out of the surface round it: the hold is thin there")
        else:
            notes.append("too thin anywhere for a bolt's head: fixed with screws alone")
    rs = SCREW["head"] / 2
    lo, hi = around(rs + 1)
    ok = (rr <= R - rs - RIM_MM) & (lo >= SCREW_SEAT_MM)
    taken = []
    if got_bolt:
        ok &= np.hypot(gx - got_bolt["at"][0], gy - got_bolt["at"][1]) >= seat_of(bolt, head)[0] / 2 + rs + 4
        taken.append(got_bolt["at"])
    screws = []
    reach = R + (math.hypot(*got_bolt["at"]) if got_bolt else 0.0)       # the furthest a climber pulls from its bolt
    for k in range(2 if got_bolt else 2 if R < 60 else 3):
        here, across = ok, 0.0
        if got_bolt and k == 1:
            bx, by = got_bolt["at"]
            first = math.hypot(screws[0]["at"][0] - bx, screws[0]["at"][1] - by)
            if reach < SCREW_TWO_MM and first >= SCREW_NEAR * reach:
                break
            # the bolt's other side from the first, where there's room: the two then turn against each other
            turn = np.arctan2(gy - by, gx - bx) - math.atan2(screws[0]["at"][1] - by, screws[0]["at"][0] - bx)
            other = ok & (np.abs((turn + np.pi) % (2 * np.pi) - np.pi) >= math.radians(100))
            here = other if other.any() else ok
            across = 8 * (1 + np.cos(turn))       # best straight across the bolt
            if not here.any():
                notes.append("no room for the second screw a hold this size wants: it may turn under a hard pull")
        if not here.any():
            break
        far = np.min([np.hypot(gx - x, gy - y) for x, y in taken], axis=0) if taken else np.full_like(rr, R)
        cost = np.where(here, 0.5 * (hi - lo) + 0.2 * np.abs(rr - 0.55 * R) - 0.3 * np.minimum(far, R) + across, np.inf)
        i, j = np.unravel_index(int(np.argmin(cost)), cost.shape)
        at = [float(gx[i, j]), float(gy[i, j])]
        screws.append({"at": at, "seat_mm": round(float(min(lo[i, j], SCREW_GRIP_MM)) - (SCREW["head"] - SCREW["hole"]) / 2, 1)})
        taken.append(at)
        ok &= np.hypot(gx - at[0], gy - at[1]) >= max(0.6 * R, SCREW["head"] + 4)
    if not got_bolt and len(screws) < 2:
        notes.append("too thin for screws to hold it alone: glue it, or make it of something thicker" if not screws else
                     "room for one screw only: it can turn on it")
    elif got_bolt and not screws:
        notes.append("no room for a screw beside its bolt: it may turn")
    return {"kind": "bolt" if got_bolt else "screws", "bolt": got_bolt, "screws": screws, "notes": notes}


# ------------------------------------------------------------------------------------------------- the field's surface
_TETS = ((0, 1, 3, 7), (0, 1, 5, 7), (0, 2, 3, 7), (0, 2, 6, 7), (0, 4, 5, 7), (0, 4, 6, 7))     # a cube's six, round its 0-7 diagonal


def surface(f, cell: float, origin):
    """The surface where a field on a grid is zero (marching tetrahedra: each cube cut into the same six, so that
    neighbours' faces meet edge to edge), facing from above zero to below it: (V, F), V in the grid's units from
    `origin` (the grid's [0, 0, 0] point). Closed wherever the field is below zero all round the grid's edge."""
    np = _np()
    f = np.asarray(f, np.float64)
    f = np.where(np.abs(f) < 0.02 * cell, np.where(f < 0, -0.02, 0.02) * cell, f)       # no corner of a triangle on a grid point: none without area
    nx, ny, nz = f.shape
    pos = f > 0
    c = pos[:-1, :-1, :-1].astype(np.int8)
    for dx, dy, dz in ((1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)):
        c = c + pos[dx:nx - 1 + dx, dy:ny - 1 + dy, dz:nz - 1 + dz]
    ci, cj, ck = np.nonzero((c > 0) & (c < 8))
    flat = f.ravel()
    step = np.array([ny * nz, nz, 1], np.int64)
    base = ci * step[0] + cj * step[1] + ck
    corner = np.stack([base + (b & 1) * step[0] + ((b >> 1) & 1) * step[1] + ((b >> 2) & 1) for b in range(8)], 1)
    tris = []       # each triangle's three corners as pairs of grid points (the edge each is on), then what faces away
    for tet in _TETS:
        g = corner[:, tet]
        p = flat[g] > 0
        count = p.sum(1)
        for k, lone_is in ((1, True), (3, False)):       # one corner alone on its side: a triangle round it
            rows = np.flatnonzero(count == k)
            if len(rows):
                lone = np.argmax(p[rows] == lone_is, axis=1)
                rest = np.array([[b for b in range(4) if b != a] for a in range(4)])[lone]
                gl = g[rows, lone]
                e = np.stack([np.stack([gl, g[rows, rest[:, m]]], 1) for m in range(3)], 1)
                tris.append((e, g[rows], p[rows]))
        rows = np.flatnonzero(count == 2)           # two and two: a quad, as two triangles
        if len(rows):
            order = np.argsort(~p[rows], axis=1, kind="stable")        # the two above zero, then the two below
            i, j, k, m = (g[rows, order[:, a]] for a in range(4))
            ik, im, jm, jk = np.stack([i, k], 1), np.stack([i, m], 1), np.stack([j, m], 1), np.stack([j, k], 1)
            tris.append((np.stack([ik, im, jm], 1), g[rows], p[rows]))
            tris.append((np.stack([ik, jm, jk], 1), g[rows], p[rows]))
    if not tris:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    E = np.concatenate([t[0] for t in tris])
    G = np.concatenate([t[1] for t in tris])
    P = np.concatenate([t[2] for t in tris])
    E = np.sort(E, axis=2)
    key, inv = np.unique(E[:, :, 0].ravel() * flat.size + E[:, :, 1].ravel(), return_inverse=True)
    ga, gb = key // flat.size, key % flat.size
    t = (flat[ga] / (flat[ga] - flat[gb]))[:, None]

    def at(gi):
        return np.stack([gi // step[0], (gi // nz) % ny, gi % nz], 1).astype(np.float64)
    V = at(ga) * (1 - t) + at(gb) * t
    F = inv.reshape(-1, 3)
    # each triangle turned to face from its tetrahedron's corners above zero to those below
    Gp = at(G.ravel()).reshape(-1, 4, 3)
    inside = (Gp * P[:, :, None]).sum(1) / P.sum(1)[:, None]
    outside = (Gp * ~P[:, :, None]).sum(1) / (~P).sum(1)[:, None]
    nrm = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    turn = (nrm * (outside - inside)).sum(1) < 0
    F[turn] = F[turn][:, ::-1]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]
    return V * cell + np.asarray(origin, float), F


def watertight(F) -> bool:
    """Every edge in exactly two faces, once each way."""
    np = _np()
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if not len(F):
        return False
    big = int(F.max()) + 1
    way = np.concatenate([F[:, a] * big + F[:, (a + 1) % 3] for a in range(3)])
    back = np.concatenate([F[:, (a + 1) % 3] * big + F[:, a] for a in range(3)])
    u, counts = np.unique(way, return_counts=True)
    return bool((counts == 1).all() and len(u) == len(way) and np.array_equal(u, np.unique(back)))


def volume_mm3(V, F) -> float:
    np = _np()
    T = V[F]
    return float((T[:, 0] * np.cross(T[:, 1], T[:, 2])).sum() / 6)


def _biggest(V, F):
    """The mesh's biggest piece alone (by faces), its vertices renumbered."""
    np = _np()
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    m = len(V)
    A = coo_matrix((np.ones(2 * len(F), bool), (np.r_[F[:, 0], F[:, 1]], np.r_[F[:, 1], F[:, 2]])), shape=(m, m))
    k, label = connected_components(A, directed=False)
    if k > 1:
        F = F[label[F[:, 0]] == np.bincount(label[F[:, 0]]).argmax()]
    used, inv = np.unique(F, return_inverse=True)
    return V[used], inv.reshape(-1, 3)


def closed(F) -> bool:
    """Every edge in as many faces one way as the other: no open edge, though two sheets may meet along one."""
    np = _np()
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if not len(F):
        return False
    big = int(F.max()) + 1
    way = np.sort(np.concatenate([F[:, a] * big + F[:, (a + 1) % 3] for a in range(3)]))
    back = np.sort(np.concatenate([F[:, (a + 1) % 3] * big + F[:, a] for a in range(3)]))
    return bool(np.array_equal(way, back))


def simplified(V, F, error_mm: float = SIMPLIFY_MM, where: Path | None = None):
    """A solid made of fewer triangles where it's flat (glbpack.mjs --simplify, meshoptimizer), its surface moved by
    under error_mm; as it was where there's nothing here to do that with, or it wouldn't come out closed. Tried with
    less leave to move the surface where it comes out with two sheets meeting along an edge, and that taken (it's
    closed still) only if every try does."""
    import subprocess
    import tempfile
    np = _np()
    try:
        import glbpack
        run_it = glbpack.runtime()
    except ImportError:
        run_it = None
    if run_it is None or len(F) < 2000:
        return V, F
    lo = V.min(0)
    extent = float((V.max(0) - lo).max())
    whole, second = volume_mm3(V, F), None
    try:
        with tempfile.TemporaryDirectory(prefix="hold-", dir=where) as tmp:
            t = Path(tmp)
            np.asarray(V - lo, np.float32).tofile(t / "V.f32")
            np.asarray(F, np.uint32).tofile(t / "F.u32")
            P = np.fromfile(t / "V.f32", np.float32).reshape(-1, 3).astype(np.float64) + lo
            for error in (error_mm, 0.7 * error_mm, 0.4 * error_mm):
                r = subprocess.run([*run_it, "--simplify", str(t / "V.f32"), str(t / "F.u32"), str(t / "S.u32"), "12", f"{error / extent:.6f}"],
                                   capture_output=True, text=True, timeout=600)
                if r.returncode:
                    break
                S = np.fromfile(t / "S.u32", np.uint32).reshape(-1, 3).astype(np.int64)
                if not len(S):
                    break
                big = int(S.max()) + 1          # two faces left back to back on the same corners: nothing between them
                srt = np.sort(S, axis=1)
                _, inv, count = np.unique(srt[:, 0] * big * big + srt[:, 1] * big + srt[:, 2], return_inverse=True, return_counts=True)
                S = S[count[inv] == 1]
                used, F2 = np.unique(S, return_inverse=True)
                V2, F2 = P[used], F2.reshape(-1, 3)
                if not closed(F2) or volume_mm3(V2, F2) < 0.98 * whole:
                    continue
                if watertight(F2):
                    return V2, F2
                second = second or (V2, F2)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return second or (V, F)


# ------------------------------------------------------------------------------------------------- one hold
def solid(X, F, r_mm: float, opts: dict, where: Path | None = None) -> dict:
    """A hold's solid from the rock's mesh in its frame.

    Args:
        X: the mesh's vertices in millimetres from the hold's middle, in its frame (x right, y up the wall, z out).
        r_mm: the hold's reach: the solid is the rock within it, measured along the wall.
        opts: options()'s.

    Returns:
        {"V", "F": the solid (millimetres; its back on z = 0), "mm": [across, up, out], "volume_cm3", "watertight" (closed()),
        "missing": the share of it the mesh has no surface for (filled in from beside), "fix": fixings()'s,
        "cut_off": whether the rock fell further away within it than THICK_MAX_MM, "cell_mm", "notes": []}.

    Raises:
        ValueError: the mesh has nothing there.
    """
    np = _np()
    from scipy import ndimage
    how, R = opts["how"], float(r_mm)
    cell = max(CELL_MM, 2 * R / CELLS)
    pad = 3
    n = 2 * (int(math.ceil(R / cell)) + pad) + 1
    T = X[F]
    mid = T.mean(1)
    reach = R + 2 * pad * cell + np.sqrt(((T - mid[:, None]) ** 2).sum(2)).max(1)
    F = F[(np.hypot(mid[:, 0], mid[:, 1]) <= reach) & (np.abs(mid[:, 2]) <= 1.5 * R + 20)]
    H, hollows = surfaces(*columns(X, F, n, cell), n, hollows=how == "print")
    a = (np.arange(n) - n // 2) * cell
    gx, gy = np.meshgrid(a, a, indexing="ij")
    rr = np.hypot(gx, gy)
    foot = rr <= R
    H, missing = _filled(H, foot)
    notes = []
    if missing > 0.1:
        notes.append(f"the mesh has no surface for {round(100 * missing)}% of it: filled in from beside")
    base = float(np.percentile(H[foot], 1)) - FLOOR_MM
    cut_off = bool(H[foot].max() - base > THICK_MAX_MM)
    if cut_off:         # at a lip or an arete, say: the rock that falls away is left as flat back
        notes.append(f"the rock falls more than {THICK_MAX_MM:.0f} mm away within it (a lip, or a corner): left flat below that")
        base = float(H[foot].max()) - THICK_MAX_MM
    H = np.maximum(H - base, FLOOR_MM)
    if how == "wood":       # what a cutter reaches from above, smoothed: its roughness, then its edges, then its hollows
        if opts["smooth_mm"] > 0:
            s = opts["smooth_mm"] / 2 / cell
            w = ndimage.gaussian_filter(foot.astype(float), s, mode="constant")
            H = np.where(foot, ndimage.gaussian_filter(np.where(foot, H, 0.0), s, mode="constant") / np.maximum(w, 1e-6), H)
        low = np.where(rr <= R + 0.5 * cell, H, -1e4)
        low = _rolled(low, opts["edge_mm"], cell, under=True)
        low = _rolled(low, opts["tool_mm"] / 2, cell, under=False)
        H = np.clip(low, FLOOR_MM * 0.5, None)
    top = float(H[foot].max())
    zs = (np.arange(int(math.ceil(top / cell)) + 2 * pad) - pad) * cell
    f = (H[:, :, None] - zs[None, None, :]).astype(np.float32)
    if len(hollows[0]):
        col, z0, z1 = hollows
        z0, z1 = z0 - base, np.maximum(z1 - base, FLOOR_MM)        # the floor under a hollow stays whole
        z0 = np.minimum(z0, H.ravel()[col])
        keep = z0 - z1 >= cell
        col, z0, z1 = col[keep], z0[keep], z1[keep]
        first = np.flatnonzero(np.r_[True, col[1:] != col[:-1]]) if len(col) else np.zeros(0, np.int64)
        rank = np.arange(len(col)) - np.repeat(first, np.diff(np.r_[first, len(col)]))
        for r in range(int(rank.max()) + 1 if len(col) else 0):
            s = rank == r
            i, j = col[s] // n, col[s] % n
            f[i, j, :] = np.minimum(f[i, j, :], np.maximum(zs[None, :] - z0[s][:, None], z1[s][:, None] - zs[None, :]))
    side = (R - rr)[:, :, None].astype(np.float32)
    edge = opts["edge_mm"] if how == "print" else 0.0
    if edge >= cell:        # the rim, where the top meets the side, rounded
        both = (f < edge) & (side < edge)
        f = np.where(both, edge - np.hypot(edge - f, edge - side), np.minimum(f, side))
    else:
        f = np.minimum(f, side)
    blur = math.hypot(0.6, (opts["smooth_mm"] / 2 / cell) if how == "print" else 0.0)
    band = max(3.0, 2.5 * blur) * cell
    f = ndimage.gaussian_filter(np.clip(f, -band, band), blur, mode="nearest")
    f = np.minimum(f, zs[None, None, :])        # the back
    Htop = np.where(foot, np.minimum(H, top), 0.0)
    fix = fixings(Htop, R, cell, BOLTS[opts["bolt"]], opts["fixing"], opts["head"])
    Z = zs[None, None, :]
    if fix["bolt"]:
        b = BOLTS[opts["bolt"]]
        wide, stand = seat_of(b, opts["head"])
        d = np.hypot(gx - fix["bolt"]["at"][0], gy - fix["bolt"]["at"][1])[:, :, None]
        up = Z - fix["bolt"]["seat_mm"]
        if opts["head"] == "countersunk":       # a cone from the hole out to the head's width, then straight up
            cone = b["hole"] / 2 + np.clip(up, 0, stand) * (b["countersunk"]["across"] - b["hole"]) / 2 / stand
            f = np.minimum(f, -(np.where(up > stand, wide / 2, cone) - d))
        else:
            f = np.minimum(f, -np.maximum(b["hole"] / 2 - d, np.minimum(wide / 2 - d, up)))
    for s in fix["screws"]:
        d = np.hypot(gx - s["at"][0], gy - s["at"][1])[:, :, None]
        widen = (SCREW["head"] - SCREW["hole"]) / 2
        f = np.minimum(f, -(SCREW["hole"] / 2 + np.clip(Z - s["seat_mm"], 0, widen) - d))
    if how == "print" and R >= 2.5 * ARROW_MM[0]:       # an arrow in the back, pointing up the wall
        long, deep = ARROW_MM
        tip = R - RIM_MM - 1
        holes = ([fix["bolt"]["at"]] if fix["bolt"] else []) + [s["at"] for s in fix["screws"]]
        if all(math.hypot(x, y - (tip - long / 2)) > long + 12 for x, y in holes):
            inside = np.minimum(np.minimum(tip - gy - 2 * np.abs(gx), gy - (tip - long * 0.55)), 99.0)     # its head
            stem = np.minimum(np.minimum(1.5 - np.abs(gx), gy - (tip - long)), tip - long * 0.5 - gy)
            f = np.minimum(f, -np.minimum(np.maximum(inside, stem)[:, :, None], deep - Z))
    f[0, :, :] = f[-1, :, :] = f[:, 0, :] = f[:, -1, :] = f[:, :, 0] = f[:, :, -1] = -1.0
    V, T = surface(f, cell, (a[0], a[0], zs[0]))
    if not len(T):
        raise ValueError("the mesh has nothing here")
    V, T = _biggest(V, T)
    V, T = simplified(V, T, where=where)
    size = V.max(0) - V.min(0)
    return {"V": V, "F": T, "mm": [round(float(x), 1) for x in size], "volume_cm3": round(volume_mm3(V, T) / 1000, 1),
            "watertight": closed(T), "missing": round(missing, 2), "fix": fix, "cut_off": cut_off, "cell_mm": round(cell, 2),
            "notes": notes + fix["notes"]}


# ------------------------------------------------------------------------------------------------- a climb's holds
def make(V, F, holds: list[dict], metres_per_unit: float, opts: dict, chosen=None, up=(0.0, 1.0, 0.0), progress=None,
         solids: bool = True, where: Path | None = None) -> dict:
    """A climb's holds as solids, or (solids=False) only how well the mesh shows each.

    Args:
        V, F: the mesh (its own units). holds: all the climb's: [{id, p, r_m?, role?}]. chosen: the ids of those to
            make (None: all). opts: options()'s. progress: called with (done, of).

    Returns:
        {"walls": walls()'s, "holds": [{"id", "n": which of the climb's holds it is (from 1), "role", "radius_mm", "look": look()'s, "tilt": frame()'s, "wall": which
        wall it's cut for, "overhang_deg": how the wall its back wants leans, "at_mm": where its middle is on its wall
        ([right, up] from the lowest and leftmost of the wall's holds), "frame", and, with solids, solid()'s (without V
        and F where it failed: "error")}]}.

    Raises:
        ValueError: no holds, or no mesh near them.
    """
    np = _np()
    if not holds:
        raise ValueError("no holds")
    mm = metres_per_unit * 1000
    if opts.get("across_mm"):
        holds = [{**h, "r_m": opts["across_mm"] / 2000} for h in holds]
    V, F = near(V, F, holds, metres_per_unit)
    up = np.asarray(up, float) / np.linalg.norm(up)
    got = walls(V, F, holds, metres_per_unit, up, opts["tilt_max_deg"], opts.get("wall_deg"), own=opts["plane"] == "own")
    P = np.array([h["p"] for h in holds], float)
    along = P[-1] - P[0] if len(P) > 1 else None
    flat = np.zeros((len(holds), 2))
    for j, w in enumerate(got["walls"]):        # where each wall's holds are on it, from its lowest and leftmost
        mine = [i for i in range(len(holds)) if got["of"][i] == j]
        axes, _ = frame(w["n"], None, up, along=along)
        at = (P[mine] - P[mine].mean(0)) * mm @ axes[:2].T
        flat[mine] = at - at.min(0)
    keep = None if chosen is None else set(map(str, chosen))
    want = [i for i, h in enumerate(holds) if keep is None or str(h.get("id")) in keep]
    out = []
    for k, i in enumerate(want):
        h, r, wall = holds[i], radius_mm(holds[i]), got["walls"][got["of"][i]]
        fr, tilt = frame(wall["n"], got["local"][i], up, opts["tilt_max_deg"], along)
        X = (V - np.asarray(h["p"], float)) * mm @ fr.T
        one = {"id": str(h.get("id")), "n": i + 1, "role": h.get("role") or "hand", "radius_mm": round(r, 1), "look": look(X, F, r), "tilt": tilt,
               "wall": got["of"][i], "overhang_deg": round(_overhang(fr[2], up), 1), "at_mm": [round(float(x)) for x in flat[i]],
               "frame": [[float(x) for x in row] for row in fr]}
        if solids:
            if one["look"]["grade"] == "none":
                one["error"] = one["look"]["notes"][0]
            else:
                try:
                    one.update(solid(X, F, r, opts, where))
                except ValueError as e:
                    one["error"] = str(e)
        out.append(one)
        if progress:
            progress(k + 1, len(want))
    return {"walls": got["walls"], "holds": out}


# ------------------------------------------------------------------------------------------------- files
def write_stl(path: Path, V, F, name: str = "") -> None:
    """A binary STL, in millimetres."""
    np = _np()
    T = np.asarray(V, np.float32)[np.asarray(F)]
    nrm = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-20)
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = nrm, T
    with open(path, "wb") as fh:
        fh.write(f"BoulderMesh hold {name}, millimetres".encode("ascii", "replace")[:80].ljust(80, b" "))
        fh.write(struct.pack("<I", len(T)))
        fh.write(rec.tobytes())


def read_stl(path: Path):
    """A binary STL's triangles joined at their corners: (V, F)."""
    np = _np()
    raw = Path(path).read_bytes()
    k = struct.unpack("<I", raw[80:84])[0]
    rec = np.frombuffer(raw, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")], count=k, offset=84)
    V, inv = np.unique(rec["v"].reshape(-1, 3), axis=0, return_inverse=True)
    return V.astype(np.float64), inv.reshape(-1, 3)


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="A climb's holds as solids to print or machine, from a mesh's folder.")
    ap.add_argument("mesh")
    ap.add_argument("out")
    ap.add_argument("--set")
    ap.add_argument("--video")
    ap.add_argument("--holds", help="ids of the holds to make, with commas (all without)")
    ap.add_argument("--wood", action="store_true")
    for k in ("smooth", "edge", "tool", "wall", "across"):
        ap.add_argument(f"--{k}", type=float)
    ap.add_argument("--tilt-max", type=float)
    ap.add_argument("--bolt", default="3/8")
    ap.add_argument("--head", default="cap")
    ap.add_argument("--fixing", default="auto")
    ap.add_argument("--plane", default="climb")
    a = ap.parse_args(argv)
    import beta
    import gyms
    mesh_dir = Path(a.mesh)
    mpu = float(json.loads((mesh_dir / "scale.json").read_text())["metres_per_unit"])
    if a.set:
        one = next(s for s in beta.load_sets(mesh_dir) if s["id"] == a.set)
        holds = one.get("holds") or []
    else:
        record = beta.apply_edits(beta.load(mesh_dir), beta.load_edits(mesh_dir))
        one = next(v for v in record["videos"] if v.get("tag") == a.video)
        holds = [h for h in one.get("holds") or [] if not h.get("off")]
    holds = [{"id": str(h.get("id") if h.get("id") is not None else i), "p": h["p"], "r_m": h.get("r_m"), "role": h.get("role")} for i, h in enumerate(holds)]
    opts = options({"how": "wood" if a.wood else "print", "smooth_mm": a.smooth, "edge_mm": a.edge, "tool_mm": a.tool, "wall_deg": a.wall,
                    "tilt_max_deg": a.tilt_max, "across_mm": a.across, "bolt": a.bolt, "head": a.head, "fixing": a.fixing, "plane": a.plane})
    V, F = gyms.read_mesh(mesh_dir)
    got = make(V, F, holds, mpu, opts, chosen=a.holds.split(",") if a.holds else None,
               progress=lambda k, of: print(f"  {k} of {of}", file=sys.stderr, flush=True))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"walls: {got['walls']}")
    for i, h in enumerate(got["holds"]):
        if "V" in h:
            write_stl(out / f"{i + 1:02d}-{h['role']}-{h['id']}.stl", h.pop("V"), h.pop("F"), h["id"])
        print(json.dumps({k: v for k, v in h.items() if k != "frame"}))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main(sys.argv[1:]))
