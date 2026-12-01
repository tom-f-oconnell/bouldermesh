"""Where the ground is by a mesh made from one of the apps' captures, whose photos often show only part of the rock: the
mesh then ends well above the ground, and the viewer's person for scale, stood at the mesh's foot, would float.

The phone's tracking finds points on whatever it sees as it moves, the ground included (capture-points.bin, app/FORMAT.md),
in metres, with +Y up. Those near the mesh (tied to it by the photos both placed: frames.tie()) are looked through for the
flattest, lowest broad surface: a plane at most TILT from level with points over many cells of it, hardly any below it and
far fewer at levels just above it. It has to come out the same from each half of the points and from a wider ring of them.
Where any of that fails, there's no ground found, and the viewer does as it does without one.

  ground.json   {version, cameras, status: "found" or "not found", why, plane: [a, b, c] (y = a x + b z + c in the mesh's
                coordinates), middle: [x, z], reach (how far from it the plane is good), gap_m (how far the mesh's foot
                is above it), tilt_deg, cells, ratio, below}
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

FILE = "ground.json"
VERSION = 1
NEAR_M, WIDE_M = 1.0, 1.5     # how far round the mesh points are looked at, and the wider ring that has to agree
CELL_M, THICK_M = 0.15, 0.05
LEAST_POINTS, LEAST_CELLS = 100, 30
TILT = 10.0                   # degrees
RATIO = 1.5                   # times as many cells on it as at the levels 0.2 to 0.5 m above
BELOW = 0.025                 # the most of the points that may be well below it
AGREE_M = 0.12                # halves of the points, and the wider ring
EYES_M = (0.5, 2.3)           # how far above it the phone mostly was


def stamp(mesh_dir: Path) -> str:
    """What a mesh's coordinates are by: its cameras, which are written anew when it's turned or levelled again."""
    return hashlib.sha1((mesh_dir / "cameras.json").read_bytes()).hexdigest()[:16]


def plane(P) -> dict | None:
    """The broad, low, nearly level surface in points (metres, +Y up), or None: {n, o (a point of it), cells, ratio, below,
    tilt}. From each level in turn, a plane fitted to what's within THICK_M of it."""
    import numpy as np
    if len(P) < LEAST_POINTS:
        return None
    _, cid = np.unique(np.floor(P[:, [0, 2]] / CELL_M).astype(int), axis=0, return_inverse=True)
    cid = cid.ravel()
    cells = lambda m: len(np.unique(cid[m]))  # noqa: E731
    best = None
    for y in np.arange(P[:, 1].min(), P[:, 1].max(), THICK_M):
        n, o = np.array([0.0, 1.0, 0.0]), np.array([0.0, y, 0.0])
        if cells(np.abs(P[:, 1] - y) < THICK_M) < LEAST_CELLS / 2:
            continue
        for _ in range(6):
            on = np.abs((P - o) @ n) < THICK_M
            if on.sum() < 10:
                break
            o = P[on].mean(axis=0)
            n = np.linalg.eigh(np.cov((P[on] - o).T))[1][:, 0]
            n = n * (1.0 if n[1] >= 0 else -1.0)
        if n[1] < math.cos(math.radians(TILT)):
            continue
        d = (P - o) @ n
        score = cells(np.abs(d) < THICK_M) - 2 * cells(d < -0.15)
        if best is None or score > best[0]:
            best = (score, n, o, d)
    if best is None:
        return None
    _, n, o, d = best
    on = cells(np.abs(d) < THICK_M)
    above = float(np.median([cells(np.abs(d - k) < THICK_M) for k in (0.2, 0.3, 0.4, 0.5)]))
    return {"n": n, "o": o, "cells": on, "ratio": round(on / max(1.0, above), 2), "below": round(float((d < -0.15).mean()), 4),
            "tilt": round(math.degrees(math.acos(min(1.0, float(n[1])))), 1)}


def height(p: dict, x: float, z: float) -> float:
    return float(p["o"][1] - (p["n"][0] * (x - p["o"][0]) + p["n"][2] * (z - p["o"][2])) / p["n"][1])


def in_tracking(P, V, cams) -> tuple[dict | None, str, dict]:
    """The ground among tracked points P by a mesh's points V, with the phone's places cams, all in the tracking's metres.
    Returns the plane (None if there's none to trust), why not, and what was measured."""
    import numpy as np
    lo, hi, mid = np.percentile(V, 2, axis=0), np.percentile(V, 98, axis=0), np.median(V, axis=0)
    ring = lambda r: P[((P[:, [0, 2]] > lo[[0, 2]] - r) & (P[:, [0, 2]] < hi[[0, 2]] + r)).all(axis=1)]  # noqa: E731
    near = ring(NEAR_M)
    got = plane(near)
    if got is None:
        return None, "too few tracked points by it, or none of them level", {}
    y = height(got, mid[0], mid[2])
    found = {"cells": got["cells"], "ratio": got["ratio"], "below": got["below"], "tilt_deg": got["tilt"], "gap_m": round(float(lo[1]) - y, 2)}
    if got["cells"] < LEAST_CELLS:
        return None, f"only {got['cells']} cells of it seen", found
    if got["ratio"] < RATIO:
        return None, "nothing stands out as the ground", found
    if got["below"] > BELOW:
        return None, "there's too much below it", found
    eyes = float(np.median(cams[:, 1])) - y
    if not EYES_M[0] <= eyes <= EYES_M[1]:
        return None, f"the phone was mostly {eyes:.1f} m above it", found
    for other in (near[::2], near[1::2], ring(WIDE_M)):
        again = plane(other)
        if again is None or abs(height(again, mid[0], mid[2]) - y) > AGREE_M:
            return None, "parts of the points disagree on it", found
    return got, "", found


def find(mesh_dir: Path, project_dir: Path, V) -> dict | None:
    """Find the ground by a mesh, V being points of what's shown of it (in its own coordinates). None where it isn't of a
    capture with tracked points, so that there's nothing to look in; else the record (see above), not saved."""
    import frames
    import numpy as np
    import splat
    try:
        rec = json.loads((project_dir / "capture.json").read_text())
        cams = json.loads((mesh_dir / "cameras.json").read_text())
        base = rec["shots"][0]["blob"]["ar"]["s"].split(".")[0]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    pts = splat.read_points(project_dir / "capture-points.bin")
    if not pts or not len(V):
        return None
    placed, spells = {c["name"] for c in cams}, {}
    for s in rec.get("shots") or []:
        ar = (s.get("blob") or {}).get("ar")
        if s.get("kept") and ar and s.get("name") in placed:
            R = np.asarray(splat.rotation(splat._conj(ar["q"])))
            spells.setdefault(ar["s"], []).append({"name": s["name"], "q": splat._conj(ar["q"]), "t": list(-R @ np.asarray(ar["p"], float)), "p": ar["p"]})
    out = {"version": VERSION, "cameras": stamp(mesh_dir), "status": "not found", "why": "none of its spells of tracking could be tied to it"}
    for s, shots in sorted(spells.items(), key=lambda kv: -len(kv[1])):     # the spell with the most photos that has one
        tie = frames.tie(shots, cams)
        if tie["status"] != "tied":
            continue
        P = np.array([p[:3] for p in pts if splat._spell_name(base, p[3]) == s], float).reshape(-1, 3)
        if not len(P):
            continue
        R, shift, k = np.asarray(tie["rot"], float), np.asarray(tie["shift"], float), tie["scale"]
        T = (np.asarray(V, float) - shift) @ R / k
        got, why, found = in_tracking(P, T, np.array([c["p"] for c in shots], float))
        out.update(why=why, **found)
        if got:
            n, o, mid = R @ got["n"], k * R @ got["o"] + shift, np.median(np.asarray(V, float), axis=0)
            spread = float(np.linalg.norm((np.percentile(T, 98, axis=0) - np.percentile(T, 2, axis=0))[[0, 2]])) / 2
            out.update(status="found", plane=[float(-n[0] / n[1]), float(-n[2] / n[1]), float(o[1] + (n[0] * o[0] + n[2] * o[2]) / n[1])],
                       middle=[float(mid[0]), float(mid[2])], reach=float(k * (spread + WIDE_M)))
            break
    return out


def save(mesh_dir: Path, record: dict) -> None:
    tmp = mesh_dir / (FILE + ".partial")
    tmp.write_text(json.dumps(record))
    tmp.replace(mesh_dir / FILE)


def load(mesh_dir: Path) -> dict | None:
    """A mesh's record, if it's of this version and of the mesh's coordinates as they are."""
    try:
        rec = json.loads((mesh_dir / FILE).read_text())
        return rec if rec["version"] == VERSION and rec["cameras"] == stamp(mesh_dir) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def shown(mesh_dir: Path) -> dict | None:
    """What the viewer is told: {plane, middle, reach, gap_m}, or None where no ground was found."""
    rec = load(mesh_dir)
    return {k: rec[k] for k in ("plane", "middle", "reach", "gap_m")} if rec and rec["status"] == "found" else None
