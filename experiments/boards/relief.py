"""Each hold shape's relief, from the heights mvs.py reads off stretches of video: every hold seen is cut out of them,
turned to its shape's own way up (a mirror image flipped back), and the cuts of one shape laid over each other.

    python3 relief.py <mirror table.json> <spray table.json> <out folder> <mvs run> [<mvs run> ...]

A board has each shape several times, turned different ways, and the same shapes are on every copy of the board. So
a shape's cuts come from different holds, different stretches and different boards, and that's also the check: two cuts
of one shape that share no hold agree only as far as what they show is the shape and not noise (agree()). Nothing here
is taken on trust from one look.

Writes <out>/shapes.npz (for each shape seen: `<shape>` its relief in mm, a cell a millimetre, SIDE across, the hold's
middle in the middle and its top up; `<shape>.c` its colours; `<shape>.n` how many cuts each cell is the median of),
shapes.json (what each is made of, how its cuts agree, and how two halves of its holds do once fused) and sheet.jpg
to look at.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

import layout as layout_mod
import mvs

SIDE = 240          # a cut is this many mm across
FOOT_MM = 60.0      # within this of a hold's middle is where it must have been seen
SEEN_LEAST = 0.7    # this share of that must have heights for a cut to be used,
POINTS_LEAST = 0.45  # and this share of its cells points of their own
TALL_MM = 3.0       # a cell this high is hold, not panel
SLIDE_MM = 24       # a cut may be this far off its place (the board's build, the line-up, the stretch's fit),
TURN_DEG = 3.0      # and this far off its turn, and is slid and turned to fit (register()),
TURN_STEP = 3.0     # trying turns this far apart: a hold's own bolts set its turn, so little is allowed, as a rounded
                    # hold's relief says little of its turn and a wide search fits noise (two cuts of the same hold
                    # came out 3 degrees apart on average when 9 were allowed)
FINE_MM = 6         # relief finer than this is "fine" (agree())
PAIRS_MOST = 60     # pairs of a kind compared for one shape (checks())
PANEL_FAR = 12.0    # a stretch is left out if a fifth of its panel is further than this from flat: its plane was laid wrong
NEAR_MM = 85.0      # how far from a cut's middle its own hold can reach: further out are other holds
FIT_MOST = 15.0     # a stretch is used if its model lies this near where the line-ups put its points, in mm at the median,
PANEL_MOST = 2.0    # and its panel between holds is flat to this many mm


def to_cells(lay: dict, hold: dict) -> np.ndarray:
    """The 2 x 3 matrix from a cut's pixel (across, down) to the cell (across, down) of heights laid out as lay says
    ({"x0", "y0": the board's mm at the first cell, "mm": a cell}) that the hold puts it on.

    A hold turned by `turn` has its top that many degrees clockwise from straight up the board as you face it, and a
    mirror image is its shape flipped left to right before being turned.
    """
    a = np.radians(hold["turn"])
    flip = -1.0 if hold["mirrored"] else 1.0
    half, mm = SIDE / 2, lay["mm"]
    # a cut's pixel (i across, j down) is (u, v) mm from the hold's middle in its own frame, which is on the board at
    # the hold's place plus (u, v) turned clockwise: [x, y] = [[cos, sin], [-sin, cos]] [flip u, v]
    A = np.array([[np.cos(a) * flip, np.sin(a)], [-np.sin(a) * flip, np.cos(a)]])
    uv = np.array([[1.0, 0.0, -half + 0.5], [0.0, -1.0, half - 0.5]])        # (i, j, 1) to (u, v)
    xy = A @ uv + np.array([[0, 0, hold["x"]], [0, 0, hold["y"]]])           # to the board's mm
    return np.array([[1 / mm, 0], [0, -1 / mm]]) @ xy + np.array([[0, 0, -lay["x0"] / mm], [0, 0, lay["y0"] / mm]])


def own(h: np.ndarray, grow_mm: int = 5) -> np.ndarray:
    """Which cells of a cut are the hold itself, not its neighbours (a cut is wider than the holds are apart) nor the
    panel's grain: what's over TALL_MM once smoothed, within NEAR_MM of the middle, and joined to what's over it
    nearest the middle; its holes filled, and grown a little to take in its foot."""
    jj, ii = np.mgrid[:SIDE, :SIDE]
    far = np.hypot(ii - SIDE / 2 + 0.5, jj - SIDE / 2 + 0.5)
    tall = ((cv2.GaussianBlur(np.nan_to_num(h, nan=0.0).astype(np.float32), (0, 0), 1.5) > TALL_MM) & (far < NEAR_MM)).astype(np.uint8)
    n, labels = cv2.connectedComponents(tall, connectivity=8)
    if n < 2:
        return np.zeros(h.shape, bool)
    d = np.where(tall > 0, far, np.inf)
    if d.min() > 45:
        return np.zeros(h.shape, bool)
    mine = (labels == labels[np.unravel_index(np.argmin(d), d.shape)]).astype(np.uint8)
    mine = cv2.morphologyEx(mine, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    outside = mine.copy()
    cv2.floodFill(outside, np.zeros((SIDE + 2, SIDE + 2), np.uint8), (0, 0), 2)      # what the corner reaches isn't a hole
    mine = (outside != 2).astype(np.uint8)
    if not grow_mm:
        return mine.astype(bool)
    k = 2 * grow_mm + 1
    return cv2.dilate(mine, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)


def cut(height: np.ndarray, colour: np.ndarray | None, lay: dict, hold: dict, count: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray | None] | None:
    """A hold cut out of a stretch's heights, in its shape's own frame: SIDE mm across, a cell a mm, the hold's top up
    and a mirror-image hold flipped back to its shape (to_cells()). None if too little of it was seen: by its heights,
    and, where the stretch says how many points fell in each cell (`count`), by those, as heights are filled in across
    gaps."""
    half, M = SIDE / 2, to_cells(lay, hold)
    ok = np.isfinite(height)
    flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    w = cv2.warpAffine(ok.astype(np.float32), M.astype(np.float32), (SIDE, SIDE), flags=flags)
    h = cv2.warpAffine(np.where(ok, height, 0).astype(np.float32), M.astype(np.float32), (SIDE, SIDE), flags=flags)
    out = np.where(w > 0.98, h / np.maximum(w, 1e-6), np.nan).astype(np.float32)
    jj, ii = np.mgrid[:SIDE, :SIDE]
    foot = np.hypot(ii - half + 0.5, jj - half + 0.5) < FOOT_MM
    if np.isfinite(out[foot]).mean() < SEEN_LEAST:
        return None
    if count is not None and cv2.warpAffine((count > 0).astype(np.float32), M.astype(np.float32), (SIDE, SIDE), flags=flags)[foot].mean() < POINTS_LEAST:
        return None
    # the panel round this hold is its zero: a stretch's panel, dark and plain, is only flat to a millimetre or
    # three, and a hold's height is wanted from the panel it sits on. The panel is the low quarter of what's round it.
    ring = (np.hypot(ii - half + 0.5, jj - half + 0.5) > FOOT_MM) & np.isfinite(out)
    if ring.sum() > 2000:
        out = out - np.percentile(out[ring], 25)
    c = cv2.warpAffine(colour, M.astype(np.float32), (SIDE, SIDE), flags=flags) if colour is not None else None
    return out, c


def turned(h: np.ndarray, dx: float, dy: float, deg: float) -> np.ndarray:
    """A cut turned by deg about its middle (counter-clockwise as it's drawn) and slid by (dx, dy) cells, its cells of
    no height kept apart from the rest."""
    M = cv2.getRotationMatrix2D((SIDE / 2 - 0.5, SIDE / 2 - 0.5), deg, 1.0)
    M[:, 2] += (dx, dy)
    ok = np.isfinite(h).astype(np.float32)
    w = cv2.warpAffine(ok, M, (SIDE, SIDE), flags=cv2.INTER_LINEAR)
    v = cv2.warpAffine(np.where(ok > 0, h, 0).astype(np.float32), M, (SIDE, SIDE), flags=cv2.INTER_LINEAR)
    return np.where(w > 0.98, v / np.maximum(w, 1e-6), np.nan).astype(np.float32)


def register(a: np.ndarray, b: np.ndarray, most: int = SLIDE_MM, turn: float = TURN_DEG) -> tuple[int, int, float]:
    """How cut b is best turned and slid to lie on cut a: (dx, dy, degrees). A hold is a few mm from where its layout
    says (the board's build, the line-up, the stretch's fit to the board) and a degree or two off its turn, which is
    more than the detail its relief has. Their heights near the middle (the hold, not the others round it) are laid
    over each other at every slide within `most` cells at once, for each of a few turns, and the best taken."""
    jj, ii = np.mgrid[:SIDE, :SIDE]
    middle = np.hypot(ii - SIDE / 2 + 0.5, jj - SIDE / 2 + 0.5) < NEAR_MM
    fa = np.where(np.isfinite(a) & middle, np.clip(a, 0, 60), 0).astype(np.float32)
    Fa = np.fft.rfft2(fa)
    best = (-1.0, 0, 0, 0.0)
    for deg in np.arange(-turn, turn + 0.01, TURN_STEP):
        bb = turned(b, 0, 0, deg) if deg else b
        fb = np.where(np.isfinite(bb) & middle, np.clip(bb, 0, 60), 0).astype(np.float32)
        corr = np.fft.irfft2(Fa * np.conj(np.fft.rfft2(fb)), s=fa.shape)       # corr[dy, dx]: b moved by (dx, dy), wrapped
        near = np.concatenate([np.arange(0, most + 1), np.arange(SIDE - most, SIDE)])
        part = corr[np.ix_(near, near)] / (np.linalg.norm(fa) * np.linalg.norm(fb) + 1e-9)
        k = np.unravel_index(np.argmax(part), part.shape)
        if part[k] > best[0]:
            dy, dx = (int(near[k[0]]), int(near[k[1]]))
            best = (float(part[k]), dx - SIDE if dx > most else dx, dy - SIDE if dy > most else dy, float(deg))
    return best[1], best[2], best[3]


def agree(a: np.ndarray, b: np.ndarray) -> dict | None:
    """How well two cuts of one shape agree once one is laid on the other (register()), where either says the hold
    itself is (own()): {"r": their heights' correlation there, "mm": the median difference, "iou": how much of the
    hold's outline they share, "fine": the correlation of what each has finer than FINE_MM (its heights less
    themselves smoothed), inside the hold, or None if there's too little inside; "cells"; "moved": the slide and turn
    it took}."""
    dx, dy, deg = register(a, b)
    b = turned(b, dx, dy, deg)
    both = np.isfinite(a) & np.isfinite(b)
    oa, ob = own(a, 0), own(b, 0)
    hold = both & (own(a) | own(b))
    if hold.sum() < 800 or a[hold].std() < 1e-6 or b[hold].std() < 1e-6:
        return None
    r = float(np.corrcoef(a[hold], b[hold])[0, 1])
    ta, tb = oa & both, ob & both
    # and of what's finer than the hold's own bulk: each less itself smoothed over FINE_MM, well inside the hold
    inner = cv2.erode((oa & ob & both).astype(np.uint8), np.ones((2 * FINE_MM + 1, 2 * FINE_MM + 1), np.uint8)) > 0
    fine = None
    if inner.sum() >= 300:
        fa, fb = (np.nan_to_num(x, nan=0.0).astype(np.float32) for x in (a, b))
        da, db = fa - cv2.GaussianBlur(fa, (0, 0), FINE_MM), fb - cv2.GaussianBlur(fb, (0, 0), FINE_MM)
        if da[inner].std() > 1e-6 and db[inner].std() > 1e-6:
            fine = round(float(np.corrcoef(da[inner], db[inner])[0, 1]), 3)
    return {"r": round(r, 3), "mm": round(float(np.median(np.abs(a[hold] - b[hold]))), 2), "fine": fine,
            "iou": round(float((ta & tb).sum() / max(1, (ta | tb).sum())), 3), "cells": int(hold.sum()), "moved": [dx, dy, deg]}


def gather(runs: list[Path], layouts: dict) -> dict[str, list[dict]]:
    """Every hold seen in these runs, cut out, by shape: {"h", "c", "run", "hold" (its ID), "at" (col, row), "board" (the
    video: one physical board, near enough)}."""
    out: dict[str, list[dict]] = {}
    for run in runs:
        if not (run / "lay.json").exists():
            continue
        lay = json.loads((run / "lay.json").read_text())
        if lay.get("fit_mm", 0) > FIT_MOST or lay.get("panel_mm", 0) > PANEL_MOST or lay.get("panel_most", 0) > PANEL_FAR:
            continue        # laid on the board too loosely to say which hold is which, or on the wrong plane
        height, colour = np.load(run / "height.npy"), cv2.imread(str(run / "ortho.jpg"))
        count = np.load(run / "count.npy") if (run / "count.npy").exists() else None
        for hold in layouts[(lay["layout"], "12x16" if lay["size"] == "12x16" else "12x12")]:
            got = cut(height, colour, lay, hold, count)
            if got:
                out.setdefault(hold["shape"], []).append({"h": got[0], "c": got[1], "run": run.name, "hold": hold["id"], "at": (hold["col"], hold["row"]),
                                                          "board": f"{lay['video']}/{lay['layout']}", "wood": hold["wood"]})
    return out


def fuse(cuts: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A shape's cuts as one relief: each laid on the one most of which was seen (register()), then the median of
    them cell by cell; its colours likewise; and how many cuts each cell had."""
    cuts = sorted(cuts, key=lambda c: -int(np.isfinite(c["h"]).sum()))
    first = cuts[0]["h"]
    hs, cs = [first], [cuts[0]["c"]]
    for c in cuts[1:]:
        dx, dy, deg = register(first, c["h"])
        hs.append(turned(c["h"], dx, dy, deg))
        if c["c"] is not None:
            M = cv2.getRotationMatrix2D((SIDE / 2 - 0.5, SIDE / 2 - 0.5), deg, 1.0)
            M[:, 2] += (dx, dy)
            cs.append(cv2.warpAffine(c["c"], M, (SIDE, SIDE), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
        else:
            cs.append(None)
    stack = np.stack(hs)
    n = np.isfinite(stack).sum(0)
    with np.errstate(all="ignore"):
        h = np.nanmedian(stack, axis=0).astype(np.float32)
    h[n < max(1, len(cuts) // 3)] = np.nan       # a cell few of the cuts reach is their edges, not the shape
    colours = [c for c in cs if c is not None]
    col = np.median(np.stack(colours), axis=0).astype(np.uint8) if colours else np.zeros((SIDE, SIDE, 3), np.uint8)
    return h, col, n


def checks(cuts: list[dict]) -> dict:
    """How a shape's cuts agree, pair by pair: the same hold in two stretches ("again"), two holds of one board
    ("other"), and holds of two boards ("elsewhere": other copies of the shape, in another gym's light). A shape with
    many cuts is judged by PAIRS_MOST of each kind, taken evenly."""
    out = {"again": [], "other": [], "elsewhere": []}
    for i in range(len(cuts)):
        for j in range(i + 1, len(cuts)):
            a, b = cuts[i], cuts[j]
            same = a["board"] == b["board"] and a["at"] == b["at"]
            if same and a["run"] == b["run"]:
                continue
            kind = "again" if same else "other" if a["board"] == b["board"] else "elsewhere"
            if len(out[kind]) >= PAIRS_MOST:
                continue
            got = agree(a["h"], b["h"])
            if got:
                out[kind].append(got)
    return out


def halves(cuts: list[dict]) -> dict | None:
    """How well a shape's relief holds up: its cuts split in two by which hold they're of (so the halves share no
    hold), each half fused, and the two reliefs compared (agree()). None with fewer than two holds a half."""
    by: dict[tuple, list[dict]] = {}
    for c in cuts:
        by.setdefault((c["board"], c["at"]), []).append(c)
    holds = sorted(by, key=str)
    if len(holds) < 4:
        return None
    a = [c for k in holds[0::2] for c in by[k]]
    b = [c for k in holds[1::2] for c in by[k]]
    got = agree(fuse(a)[0], fuse(b)[0])
    return {**got, "holds": [len(holds[0::2]), len(holds[1::2])]} if got else None


def sheet(shapes: dict, path: Path, across: int = 12) -> None:
    """Every shape's relief lit from one side over its colours, its name and how many cuts it's of."""
    tiles = []
    for name in sorted(shapes, key=lambda s: (len(s), s)):
        h, c, n = shapes[name]
        tile = np.vstack([mvs.lit(h), c])
        cv2.putText(tile, f"{name} x{int(n.max())}", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 220, 0), 2, cv2.LINE_AA)
        tiles.append(tile)
    if not tiles:
        return
    blank = np.zeros_like(tiles[0])
    rows = [np.hstack((tiles[i:i + across] + [blank] * across)[:across]) for i in range(0, len(tiles), across)]
    cv2.imwrite(str(path), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88])


if __name__ == "__main__":
    tables, out, runs = {"mirror": sys.argv[1], "spray": sys.argv[2]}, Path(sys.argv[3]), [Path(a) for a in sys.argv[4:]]
    out.mkdir(parents=True, exist_ok=True)
    layouts = {(name, size): layout_mod.load(Path(t), size) for name, t in tables.items() for size in ("12x12", "12x16")}
    cuts = gather(runs, layouts)
    shapes, rec, save = {}, {}, {}
    for name, cs in cuts.items():
        h, c, n = fuse(cs)
        shapes[name] = (h, c, n)
        save[name], save[name + ".c"], save[name + ".n"] = h, c, n.astype(np.uint8)
        hold = h[own(h) & np.isfinite(h) & (h > TALL_MM)]
        rec[name] = {"cuts": len(cs), "holds": len({(c["board"], c["at"]) for c in cs}), "boards": len({c["board"] for c in cs}), "wood": cs[0]["wood"],
                     "tall_mm": round(float(np.percentile(hold, 98)), 1) if len(hold) > 200 else 0.0, "area_cm2": round(len(hold) / 100, 1), **checks(cs),
                     "halves": halves(cs)}
    np.savez_compressed(out / "shapes.npz", **save)
    (out / "shapes.json").write_text(json.dumps(rec, indent=1))
    sheet(shapes, out / "sheet.jpg")
    other = [p for r in rec.values() for p in r["other"]]
    again = [p for r in rec.values() for p in r["again"]]
    elsewhere = [p for r in rec.values() for p in r["elsewhere"]]
    print(f"{len(shapes)} shapes from {sum(len(c) for c in cuts.values())} cuts of {len(runs)} stretches")
    split = [r["halves"] for r in rec.values() if r["halves"]]
    for label, pairs in (("the same hold in two stretches", again), ("two holds of one shape on one board", other),
                         ("two holds of one shape on two boards", elsewhere), ("a shape's holds split in two, each half fused", split)):
        if pairs:
            fine = [p["fine"] for p in pairs if p.get("fine") is not None]
            print(f"  {label}: {len(pairs)} pairs; heights' correlation {np.median([p['r'] for p in pairs]):.2f}, "
                  f"{np.median([p['mm'] for p in pairs]):.1f} mm apart, outlines share {np.median([p['iou'] for p in pairs]):.2f}, "
                  f"what's finer than {FINE_MM} mm {np.median(fine) if fine else float('nan'):.2f} (medians)")
