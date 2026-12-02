"""A board's hold shapes from gym captures of it: which of a capture's holds is which of the board's (identify()), and
each shape's best model among them (pool()).

A gym capture an editor has said is of a board (boards.Store.decide()) has had its holds cut out and put in its gym's
library as any capture's are (gyms.run(), holdlib.py): each with what takes its library model to the mesh (`matrix`,
whose origin is the hold's place on the wall). Which of the board's holds each is comes from the board's layout:

    identify()  a few of the capture's photos lined up with the layout (boardlineup.lineup()) give, for each hold the
                mesh's cameras put in them, where on the board it is; those near a hold of the layout fit the
                similarity from the mesh to the board, and every hold is then the layout's hold nearest where that
                puts it. Each one's library model is then said in its shape's own frame (`shape_matrix`): the
                hold's turn undone, and a right-hand hold (an R) flipped to its left-hand shape
    pool()      every identified hold of every capture, by shape: the model that's best known (known all round, else
                the most seen) is the shape's, with how many holds of it were seen

A shape's frame is the board's, for a hold of it at turn 0: +X to the right as you face the board, +Y up it, +Z out
of it, in metres, the origin on the board at the hold's place in the layout.
"""
from __future__ import annotations

import math
from pathlib import Path

VERSION = 1             # captures identified by an older identify() are identified again
PHOTOS_MOST = 8         # photos lined up with the layout, at most: the ones that show most of the holds, spread out
SEEN_LEAST = 5          # a photo is tried only if the mesh's cameras put this many of the holds in it
MATCH_MM = 50.0         # a hold is the layout's hold within this of where it's put (the lattice's sites are 141 mm apart)
FIRST_MM = 70.0         # and within this from the photos alone, before the fit
PAIRS_LEAST = 6         # holds that have to agree with the layout for the fit to be made
SCALE_OFF = 0.25        # the fit's scale may differ from the mesh's own (metres_per_unit) by this share, at most


def _similarity(src, dst):
    """The scale s, rotation R and shift t that take src's points nearest to dst's (s R x + t), by Umeyama's method."""
    import numpy as np
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    d = np.ones(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        d[2] = -1
    R = U @ np.diag(d) @ Vt
    s = float((S * d).sum() / (a ** 2).sum(1).mean())
    return s, R, md - s * R @ ms


def _nearest(B, xy, most: float) -> dict[int, tuple[int, float]]:
    """Each of B's points that has one of xy's within `most`, one to one, nearest pairs first: {i: (j, distance)}."""
    import numpy as np
    d = np.linalg.norm(B[:, None, :] - xy[None, :, :], axis=2)
    out, used = {}, set()
    for i, j in sorted(zip(*np.nonzero(d <= most)), key=lambda ij: d[ij]):
        if i not in out and j not in used:
            out[int(i)] = (int(j), float(d[i, j]))
            used.add(j)
    return out


def identify(rec: dict, cams: list[dict], photos: Path, layout: list[dict], most: int = PHOTOS_MOST) -> dict:
    """Which of a gym capture's holds is which of a board's.

    Args:
        rec: the capture's mesh's record of its holds (gyms.RECORD): its holds and metres_per_unit.
        cams: the mesh's cameras (its cameras.json), named as its photos are.
        photos: the capture's photos.
        layout: the board's layout (boards.Store.layout()).

    Returns:
        {ok, why (when not), lined (photos that lined up), tried, holds: [{hold (the record's id), lib (its library
        entry), id (the layout's), shape, mirrored, turn, off_mm (how far from the layout's place the fit put it),
        shape_matrix (16 numbers, column by column: the library model's coordinates to its shape's frame), full, seen}],
        of (the record's holds), rms_mm (the fit's, over the holds it was made from), scale (the fit's metres a mesh
        unit over the mesh's own)}
    """
    import cv2
    import numpy as np

    import boardlineup
    import holdlib
    mpu = float(rec.get("metres_per_unit") or 0)
    holds = [h for h in rec.get("holds") or [] if h.get("kind") != "volume" and h.get("p") and h.get("matrix")]
    if not holds or mpu <= 0:
        return {"ok": False, "why": "no holds were found on its mesh, or its size isn't known", "lined": 0, "tried": 0, "holds": [], "of": len(holds)}
    # where each is on the wall, in metres in the mesh's frame: its library model's origin (`p` is halfway up it)
    P = np.array([np.array(h["matrix"], float)[12:15] for h in holds]) * mpu
    xy = np.array([[h["x"], h["y"]] for h in layout], float)    # mm, on the board
    cm = [c for c in holdlib.cameras(cams, mpu) if c["fx"] > 0 and c["w"] > 0]

    def project(cam):
        x = (P - cam["c"]) @ cam["R"].T
        z = np.maximum(x[:, 2], 1e-9)
        u, v = cam["fx"] * x[:, 0] / z + cam["cx"], cam["fy"] * x[:, 1] / z + cam["cy"]
        return np.c_[u, v], (x[:, 2] > 0.05) & (u >= 0) & (u < cam["w"]) & (v >= 0) & (v < cam["h"])

    seen = sorted(((int(project(c)[1].sum()), i) for i, c in enumerate(cm)), reverse=True)
    good = sorted(i for n, i in seen if n >= SEEN_LEAST)
    if len(good) > most:
        good = [good[round(k * (len(good) - 1) / (most - 1))] for k in range(most)] if most > 1 else good[:1]
    votes: dict[int, list] = {}
    lined = tried = 0
    for i in good:
        cam = cm[i]
        f = Path(photos) / str(cam["name"])
        im = cv2.imread(str(f)) if f.is_file() else None
        if im is None:
            continue
        tried += 1
        r = boardlineup.lineup(im, layout)
        if not r.get("ok"):
            continue
        lined += 1
        uv, inside = project(cam)
        uv = uv * [im.shape[1] / cam["w"], im.shape[0] / cam["h"]]
        on_board = boardlineup.apply(np.linalg.inv(r["H"]), uv[inside])
        for k, b in zip(np.nonzero(inside)[0], on_board):
            votes.setdefault(int(k), []).append(b)
    base = {"lined": lined, "tried": tried, "holds": [], "of": len(holds)}
    if not lined:
        return {**base, "ok": False, "why": f"none of the {tried} photos tried lined up with the board's layout"}
    first = np.array([np.median(votes[k], axis=0) if k in votes else [1e9, 1e9] for k in range(len(holds))])
    pairs = _nearest(first, xy, FIRST_MM)
    if len(pairs) < PAIRS_LEAST:
        return {**base, "ok": False, "why": f"only {len(pairs)} of its holds are where the photos put the layout's"}
    src = list(pairs)
    for _ in range(3):      # fitted, those far from where it puts them left out, and fitted again
        s, R, t = _similarity(P[src], np.c_[xy[[pairs[k][0] for k in src]], np.zeros(len(src))])
        off = np.linalg.norm((s * P[src] @ R.T + t)[:, :2] - xy[[pairs[k][0] for k in src]], axis=1)
        keep = [k for k, o in zip(src, off) if o <= MATCH_MM]
        if len(keep) == len(src) or len(keep) < PAIRS_LEAST:
            break
        src = keep
    rms = float(np.sqrt(np.mean(off ** 2)))
    scale = s / 1000.0      # mm a metre: 1000 if the mesh's size is right
    if abs(scale - 1) > SCALE_OFF:
        return {**base, "ok": False, "why": f"the board fits its mesh only at {scale:.2f} times the mesh's own size", "rms_mm": rms, "scale": scale}
    if np.median([(s * R @ c["c"] + t)[2] for c in cm]) < 0:
        return {**base, "ok": False, "why": "the board fits its mesh only seen from behind", "rms_mm": rms, "scale": scale}
    B = s * P @ R.T + t
    matched = _nearest(B[:, :2], xy, MATCH_MM)
    to_board = np.eye(4)
    to_board[:3, :3], to_board[:3, 3] = s * R / 1000.0, t / 1000.0      # mesh metres to board metres
    out = []
    for k, (j, d) in sorted(matched.items()):
        h, lay = holds[k], layout[j]
        A = np.array(h["matrix"], float).reshape(4, 4).T                 # library model to mesh units
        M = to_board @ np.diag([mpu, mpu, mpu, 1.0]) @ A
        M[:3, 3] -= [lay["x"] / 1000.0, lay["y"] / 1000.0, 0.0]
        a = math.radians(lay["turn"])       # the turn undone: it's clockwise as you face the board
        Rz = np.array([[math.cos(a), -math.sin(a), 0, 0], [math.sin(a), math.cos(a), 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]])
        F = np.diag([-1.0 if lay["mirrored"] else 1.0, 1, 1, 1])
        C = F @ Rz @ M
        out.append({"hold": h["id"], "lib": h.get("lib"), "id": lay["id"], "shape": lay["shape"], "mirrored": lay["mirrored"], "turn": lay["turn"],
                    "off_mm": round(d, 1), "shape_matrix": [round(float(x), 6) for x in C.T.ravel()], "full": bool(h.get("full")),
                    "seen": float(h.get("seen") or 0)})
    return {**base, "ok": True, "holds": out, "rms_mm": round(rms, 1), "scale": round(scale, 3)}


def pool(identified: list[dict]) -> dict[str, dict]:
    """The board's shapes from captures' identify()s, each with its gym and project ({gym, project, mesh, holds}):
    {shape: {holds (how many holds of it were seen, in all), captures, best: the hold whose library model is best
    known (known all round, then the most seen) with its gym and project}}."""
    out: dict[str, dict] = {}
    for cap in identified:
        for h in cap.get("holds") or []:
            if not h.get("lib"):
                continue
            got = out.setdefault(h["shape"], {"shape": h["shape"], "holds": 0, "captures": set(), "best": None})
            got["holds"] += 1
            got["captures"].add(cap["project"])
            mine = {**h, "gym": cap["gym"], "project": cap["project"], "mesh": cap.get("mesh")}
            if got["best"] is None or (h["full"], h["seen"]) > (got["best"]["full"], got["best"]["seen"]):
                got["best"] = mine
    for got in out.values():
        got["captures"] = len(got["captures"])
    return out
