"""A board's hold shapes from gym captures of it: which of a capture's holds is which of the board's (identify()), and
each shape's best model among them (pool()).

A gym capture an editor has said is of a board (boards.Store.decide()) has had its holds cut out and put in its gym's
library of that board's holds (gyms.run(), holdlib.py; not the gym's own library, as a board's holds are set nowhere
else in a gym): each with what takes its library model to the mesh (`matrix`,
whose origin is the hold's place on the wall). Which of the board's holds each is comes from the board's layout:

    identify()  a few of the capture's photos lined up with the layout (boardlineup.lineup()) give, for each hold the
                mesh's cameras put in them, where on the board it is; those near a hold of the layout fit the
                similarity from the mesh to the board, and every hold is then the layout's hold nearest where that
                puts it. Each one's library model is then said in its shape's own frame (`shape_matrix`): the
                hold's turn undone, and a right-hand hold (an R) flipped to its left-hand shape
    identify_grid()  the same for a board whose holds are named by where they are on its grid (the MoonBoard's "F7":
                boards.grid()), with no layout: the grid fitted to the holds on the board's panel, its rows by the
                top one (every problem finishes there) and its columns by the outermost (else the panel's middle)
    pool()      every identified hold of every capture, by shape (a grid's: by the site, on that setup): the model that's best known (known all round, else
                the most seen) is the shape's, with how many holds of it were seen

A shape's frame is the board's, for a hold of it at turn 0: +X to the right as you face the board, +Y up it, +Z out
of it, in metres, the origin on the board at the hold's place in the layout.
"""
from __future__ import annotations

import math
from pathlib import Path

VERSION = 5             # captures identified by an older identify() are identified again (2: the TB1 by its grid; 3: its sites between the grid's; 4: bent to a bowed mesh; 5: rows moved by the kickboard only when it's surely a row off, KICK_SURE)
PHOTOS_MOST = 8         # photos lined up with the layout, at most: the ones that show most of the holds, spread out
SEEN_LEAST = 5          # a photo is tried only if the mesh's cameras put this many of the holds in it
MATCH_MM = 50.0         # a hold is the layout's hold within this of where it's put (the lattice's sites are 141 mm apart)
FIRST_MM = 70.0         # and within this from the photos alone, before the fit
PAIRS_LEAST = 6         # holds that have to agree with the layout for the fit to be made
SCALE_OFF = 0.25        # the fit's scale may differ from the mesh's own (metres_per_unit) by this share, at most


def board_rows(rec: dict) -> list[dict]:
    """A looked-over mesh's holds (gyms.RECORD's), each on the board as its board's library has it: a capture said to
    be of a board keeps its board's holds out of the gym's library (gyms.run()'s `board`)."""
    return [{**h, **{k: v for k, v in h["board"].items() if k != "family"}} if h.get("board") else h for h in rec.get("holds") or []]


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


def local(at, src, res, pitch: float):
    """How far off a board's rigid grid the holds round each of `at`'s points are: the mean of `res` ([n, 2], what
    each hold at a site is off it) weighted by how near its hold (`src`, [n, 2]) is, within a pitch and a half or so,
    and less where few are near (none: nothing). All in the board's millimetres."""
    import numpy as np
    at, src, res = np.atleast_2d(np.asarray(at, float)), np.asarray(src, float).reshape(-1, 2), np.asarray(res, float).reshape(-1, 2)
    if not len(src):
        return np.zeros_like(at)
    w = np.exp(-((at[:, None, :] - src[None, :, :]) ** 2).sum(axis=2) / (2 * (GRID_BEND_PITCHES * pitch) ** 2))
    return (w @ res) / (w.sum(axis=1, keepdims=True) + GRID_BEND_LEAST)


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
    holds = [h for h in board_rows(rec) if h.get("kind") != "volume" and h.get("p") and h.get("matrix")]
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


GRID_ROTATE_DEG = 4.0   # the grid's turn on its panel is looked for this far either way (the mesh's up is a few degrees off at worst)
GRID_MATCH_MM = 60.0    # a hold is the grid's site within this of where it's put
KICK_SURE = 0.75        # the rows named from the top hold are moved to the kickboard's only when it's this many pitches or more off
                        # the bottom row: nearer half a row it could be either (the TB1 at The Post: 0.57 from its stray top
                        # hold's naming, which was right; moved, every site was a row low)
GRID_BEND_PITCHES = 1.5 # a hold is moved by what the holds at sites within about this many pitches of it are off them
GRID_BEND_LEAST = 0.5   # as though this much of a hold there were on its site: one neighbour alone moves it by two thirds
GRID_BEND_TRIES = 4
GRID_STRAY = 0.1        # of the holds on its wall, at most this share may be round the board, not on it (TB1 at The Post: 5 of 145)


def _rigid2(a, b):
    """The turn R and shift t taking 2-D points a nearest to b (R a + t)."""
    import numpy as np
    ma, mb = a.mean(0), b.mean(0)
    U, _, Vt = np.linalg.svd((b - mb).T @ (a - ma))
    R = U @ np.diag([1.0, float(np.sign(np.linalg.det(U @ Vt)) or 1.0)]) @ Vt
    return R, mb - R @ ma


def _kickboard(rec: dict, pan: dict, B, R, t, o, u, v, n) -> float | None:
    """Where a board's kickboard meets it, in the board's frame (mm up from its bottom row's sites, as the grid's fit
    puts them): the top, under the board's holds, of a wall panel out of the board's plane, below its holds and across
    from under them (gyms.board_panels()'s rule), else None. Under its holds only: a kicker runs on under the walls
    beside a board, and is taller or lower there."""
    import numpy as np
    import gymwall
    import gyms
    lo, (x0, x1) = float(B[:, 1].min()), (float(B[:, 0].min()), float(B[:, 0].max()))
    best = None
    for p in rec.get("panels") or []:
        if p["id"] == pan["id"] or p.get("kind") not in (None, "wall") or not (p.get("grid") or p.get("outline")) or not p.get("n") \
                or math.degrees(math.acos(min(1.0, abs(float(np.dot(p["n"], n)))))) <= gyms.BOARD_DEG:
            continue
        if p.get("grid"):       # where it is, cell by cell (their corners): its outline alone is its hull
            g = p["grid"]
            ii, jj = np.nonzero(gymwall.Panel.of(p).mask)
            a = g["u0"] + (jj[:, None] + np.array([0, 1, 0, 1])).ravel() * g["cell"]
            b = g["v0"] + (ii[:, None] + np.array([0, 0, 1, 1])).ravel() * g["cell"]
        else:       # along its outline, every 2 cm
            ring = np.array(p["outline"], float)
            a, b = np.concatenate([np.linspace(c, d, int(np.linalg.norm(d - c) / 0.02) + 2) for c, d in zip(ring, np.roll(ring, -1, axis=0))]).T
        if not len(a):
            continue
        pts = np.array(p["o"]) + np.multiply.outer(a, np.array(p["u"])) + np.multiply.outer(b, np.array(p["v"]))
        q = np.c_[(pts - o) @ u, (pts - o) @ v] * 1000.0 @ R.T + t
        under = q[(q[:, 0] >= x0) & (q[:, 0] <= x1)]
        if not len(under):
            continue
        top, (b0, b1) = float(under[:, 1].max()), (float(q[:, 0].min()), float(q[:, 0].max()))
        if abs(top - lo) <= gyms.KICK_M * 1000.0 and min(x1, b1) - max(x0, b0) >= 0.5 * min(b1 - b0, x1 - x0) and (best is None or top > best):
            best = top
    return best


def identify_grid(rec: dict, sites: list[dict], columns: int, rows: int, pitch: float, kick: bool = False, stray: float = GRID_STRAY,
                  between: list[dict] | None = None) -> dict:
    """Which of a gym capture's holds is at which site of a board's grid (boards.grid()), from its holds alone.

    The board is the panel most of the holds are on (gyms.RECORD's panels: v up it, u to the right). The holds' places
    on it are held against an even grid of `pitch`, turned a few degrees each way, its offset the one most of them sit
    nearest (a circular mean; with `between`, of both sets together, the grid's own then the set more holds are at), and holds round it on the same wall left out where they'd span more than the board does;
    which row is which is said by its kickboard where it has one (`kick`: its bottom row is where the kickboard meets
    it), else by the highest holds, on the top row; and which column by the outermost holds where they span the board,
    else by the panel's middle being the middle column. Then the grid is
    fitted to the sites so named, and every hold on the panel is the site nearest where that puts it.

    Args:
        stray: of the holds on its wall, at most this share may be round the board, not on it.
        between: the board's sites between its grid's (boards.grid_between()): a hold at none of the grid's is the
            one of these nearest where the fit puts it. They're taken to be in the middle of each four of the grid's
            (the TB1's). The fit is to the holds at the grid's own, which more of the holds must be at than at these:
            else the grid is put a half pitch off both ways.

    Returns:
        as identify()'s, each hold's `id` and `shape` its site's name, its shape_matrix taking its library model to the
        board at its site (the turn it's set at, as no layout says it), and `grid` True; and `columns_by` ("holds" or
        "panel"), and `rows_by` ("kickboard" or "top"); and `to_board`, the mesh's metres to the board's (its grid's
        x and y, metres, and out from it), 16 numbers, row by row: the rigid fit, which `rms_mm` is of. On top of it each hold is
        moved by what the holds round it are off their sites (local(): a mesh that bows puts its far holds centimetres
        off a rigid grid), and its site told from there: `bend`, each hold at a site as [x, y (mm, where to_board puts
        it), dx, dy (to its site)], for local(), and `bent_mm`, how far off their sites they are then.
    """
    import numpy as np
    mpu = float(rec.get("metres_per_unit") or 0)
    holds = [h for h in board_rows(rec) if h.get("kind") != "volume" and h.get("matrix")]
    panels = {p["id"]: p for p in rec.get("panels") or []}
    base = {"lined": 0, "tried": 0, "holds": [], "of": len(holds)}
    on = [h["panel"] for h in holds if h.get("panel") in panels]
    if not holds or mpu <= 0 or not on:
        return {**base, "ok": False, "why": "no holds were found on its mesh's walls, or its size isn't known"}
    pan = panels[max(set(on), key=on.count)]
    if pan.get("kind") not in (None, "wall"):
        return {**base, "ok": False, "why": "most of its holds aren't on a wall"}
    o, u, v, n = (np.array(pan[k], float) for k in ("o", "u", "v", "n"))
    # and the holds on any panel in its plane: a board is often found as two panels, side by side
    import gyms
    same = {k for k, p in panels.items() if p.get("n") and math.degrees(math.acos(min(1.0, abs(float(np.dot(p["n"], n)))))) <= gyms.BOARD_DEG}
    P = np.array([np.array(h["matrix"], float)[12:15] for h in holds]) * mpu
    near = np.abs((P - o) @ n) <= gyms.BOARD_OFF_M
    mine = [h for h, k in zip(holds, near) if h.get("panel") == pan["id"] or (k and h.get("panel") in same)]
    P = P[[k for k, h in enumerate(holds) if h.get("panel") == pan["id"] or (near[k] and h.get("panel") in same)]]
    uv = np.c_[(P - o) @ u, (P - o) @ v] * 1000.0
    best = None
    for deg in np.arange(-GRID_ROTATE_DEG, GRID_ROTATE_DEG + 1e-9, 0.25):
        a = math.radians(deg)
        q = uv @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
        # with sites between the grid's, both sets are a pitch apart along the diagonals: every hold says where they are
        d = np.c_[q[:, 0] + q[:, 1], q[:, 0] - q[:, 1]] if between else q
        ang = d / pitch * 2 * math.pi
        off = np.array([math.atan2(np.sin(ang[:, k]).mean(), np.cos(ang[:, k]).mean()) for k in (0, 1)]) / (2 * math.pi) * pitch
        if between:
            off = np.array([off[0] + off[1], off[0] - off[1]]) / 2
        r = q - off
        miss = np.abs(r - np.round(r / pitch) * pitch)
        miss, own = np.hypot(miss[:, 0], miss[:, 1]), np.ones(len(q), bool)
        if between:     # which set is the grid's own: the one more of the holds are at
            r = q - off - pitch / 2
            other = np.abs(r - np.round(r / pitch) * pitch)
            other = np.hypot(other[:, 0], other[:, 1])
            if (other < miss).sum() > (miss < other).sum():
                off, miss, other = off + pitch / 2, other, miss
            own, miss = miss <= other, np.minimum(miss, other)
        score = float(np.median(miss))
        if best is None or score < best[0]:
            best = (score, deg, q, off, own)
    _, deg, q, off, own = best
    ci, ri = np.round((q - off) / pitch).astype(int).T
    if ci.max() - ci.min() + 1 > columns or ri.max() - ri.min() + 1 > rows + 1:
        # more than the board's span: what's found round it on the same wall left out, the board being where most are
        c_lo = max(range(ci.min(), max(ci.min(), ci.max() - columns + 1) + 1), key=lambda c: int(((ci >= c) & (ci < c + columns)).sum()))
        r_lo = max(range(ri.min(), max(ri.min(), ri.max() - rows + 1) + 1), key=lambda c: int(((ri >= c) & (ri < c + rows)).sum()))
        inside = (ci >= c_lo) & (ci < c_lo + columns) & (ri >= r_lo) & (ri < r_lo + rows)
        if inside.sum() < max(PAIRS_LEAST, (1 - stray) * len(ci)):
            return {**base, "ok": False, "why": f"its holds span {ci.max() - ci.min() + 1} columns and {ri.max() - ri.min() + 1} rows, more than the board has"}
        mine, uv, q, ci, ri, own = [h for h, k in zip(mine, inside) if k], uv[inside], q[inside], ci[inside], ri[inside], own[inside]
    if not own.any():
        return {**base, "ok": False, "why": "none of its holds sit on the board's grid"}
    ci, ri = ci[own], ri[own]      # which column and row is which, from the holds at the grid's own sites
    if ci.max() - ci.min() + 1 == columns:
        c0, columns_by = ci.min(), "holds"
    else:       # the panel's middle is the board's
        g = pan.get("grid") or {}
        mid_u = (g.get("u0", 0.0) + g.get("w", 0) * g.get("cell", 0.0) / 2) * 1000.0
        a = math.radians(deg)
        mid = np.array([mid_u, 0.0]) @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
        c0, columns_by = int(round((mid[0] - off[0]) / pitch)) - columns // 2, "panel"
        c0 = min(max(c0, ci.max() - columns + 1), ci.min())
    by = {(s["col"], s["row"]): s for s in sites}
    xy = np.array([[s["x"], s["y"]] for s in sites], float)
    down = 0        # rows the top hold is below the top row: said by the kickboard, where there is one
    for _ in range(2):
        first = {int(k): by.get((int(c - c0), int(r - ri.max() + rows - down))) for k, c, r in zip(np.nonzero(own)[0], ci, ri)}
        pairs = [(k, s) for k, s in first.items() if s]
        if len(pairs) < PAIRS_LEAST:
            return {**base, "ok": False, "why": f"only {len(pairs)} of its holds sit on the board's grid"}
        R, t = _rigid2(uv[[k for k, _ in pairs]], np.array([[s["x"], s["y"]] for _, s in pairs]))
        for _ in range(2):
            B = uv @ R.T + t
            matched = _nearest(B, xy, GRID_MATCH_MM)
            if len(matched) < PAIRS_LEAST:
                return {**base, "ok": False, "why": f"only {len(matched)} of its holds are near the grid's sites once it's fitted"}
            R, t = _rigid2(uv[list(matched)], xy[[j for j, _ in matched.values()]])
        B = uv @ R.T + t
        matched = _nearest(B, xy, GRID_MATCH_MM)
        fold = _kickboard(rec, pan, B, R, t, o, u, v, n) if kick else None
        if fold is None or abs(fold) < KICK_SURE * pitch or down:
            break
        down += int(round(fold / pitch))       # the bottom row is the one at the kickboard's top
    rows_by = "kickboard" if kick and fold is not None else "top"
    rms = float(np.sqrt(np.mean([d ** 2 for _, d in matched.values()])))
    # a mesh that bows puts its far holds centimetres off a rigid grid: each hold is moved by what the holds round it are
    # off their sites, and the sites told again from that, a few times as holds further out come within reach
    every = sites + list(between or [])
    exy = np.array([[s["x"], s["y"]] for s in every], float)
    pairs = {k: j for k, (j, _) in matched.items()}
    for _ in range(GRID_BEND_TRIES):
        ks = sorted(pairs)
        src, res = B[ks], exy[[pairs[k] for k in ks]] - B[ks]
        Bc = B + local(B, src, res, pitch)
        got = _nearest(Bc, xy, GRID_MATCH_MM)
        rest = [k for k in range(len(mine)) if k not in got]
        also = _nearest(Bc[rest], exy[len(sites):], GRID_MATCH_MM) if rest and between else {}
        new = {**{k: j for k, (j, _) in got.items()}, **{rest[i]: len(sites) + j for i, (j, _) in also.items()}}
        if len(new) < PAIRS_LEAST or new == pairs:
            break
        pairs = new
    ks = sorted(pairs)
    src, res = B[ks], exy[[pairs[k] for k in ks]] - B[ks]
    bend = local(B, src, res, pitch)
    off = {k: float(np.linalg.norm(B[k] + bend[k] - exy[pairs[k]])) for k in ks}
    bx, byy = R[0, 0] * u + R[0, 1] * v, R[1, 0] * u + R[1, 1] * v
    to_board = np.eye(4)        # mesh metres to the board's, its origin where the grid's (0, 0) is
    to_board[:3, :3] = np.array([bx, byy, n])
    to_board[:3, 3] = -to_board[:3, :3] @ o + [t[0] / 1000.0, t[1] / 1000.0, 0.0]
    out = []
    for k in sorted(ks, key=lambda k: (pairs[k] >= len(sites), k)):
        h, site, d = mine[k], every[pairs[k]], off[k]
        A = np.array(h["matrix"], float).reshape(4, 4).T
        M = to_board @ np.diag([mpu, mpu, mpu, 1.0]) @ A
        M[:3, 3] -= [(site["x"] - bend[k][0]) / 1000.0, (site["y"] - bend[k][1]) / 1000.0, 0.0]
        out.append({"hold": h["id"], "lib": h.get("lib"), "id": site["id"], "shape": site["id"], "mirrored": False, "turn": None, "grid": True,
                    "off_mm": round(d, 1), "shape_matrix": [round(float(x), 6) for x in M.T.ravel()], "full": bool(h.get("full")),
                    "seen": float(h.get("seen") or 0)})
    return {**base, "ok": True, "holds": out, "rms_mm": round(rms, 1), "scale": 1.0, "columns_by": columns_by, "rows_by": rows_by, "turn_deg": round(float(deg), 2),
            "to_board": [round(float(x), 6) for x in to_board.ravel()], "bent_mm": round(float(np.sqrt(np.mean([d ** 2 for d in off.values()]))), 1),
            "bend": [[round(float(x), 1) for x in (*a, *b)] for a, b in zip(src, res)]}


def pool(identified: list[dict]) -> dict[str, dict]:
    """The board's shapes from captures' identify()s, each with its gym and project ({gym, project, mesh, variant,
    holds}); a grid's holds by their site on their setup ("masters-2019 F7": the same hold on every board of it):
    {shape: {holds (how many holds of it were seen, in all), captures, best: the hold whose library model is best
    known (known all round, then the most seen) with its gym and project}}."""
    out: dict[str, dict] = {}
    for cap in identified:
        for h in cap.get("holds") or []:
            if not h.get("lib"):
                continue
            name = f"{cap.get('variant')} {h['shape']}" if h.get("grid") else h["shape"]
            got = out.setdefault(name, {"shape": h["shape"], "variant": cap.get("variant") if h.get("grid") else None, "holds": 0, "captures": set(), "best": None})
            got["holds"] += 1
            got["captures"].add(cap["project"])
            mine = {**h, "gym": cap["gym"], "project": cap["project"], "mesh": cap.get("mesh")}
            if got["best"] is None or (h["full"], h["seen"]) > (got["best"]["full"], got["best"]["seen"]):
                got["best"] = mine
    for got in out.values():
        got["captures"] = len(got["captures"])
    return out
