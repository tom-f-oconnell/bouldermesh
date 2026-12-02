"""Line a photo or a video frame of a board up with its layout: which hold is where in the picture (the board pilot's,
experiments/boards, now also the site's: which gym captures are of a board, boardcaptures.py).

A Tension Board 2 is a dark panel with pale wooden holds and black plastic ones, all on one lattice (layout.py). The
wooden ones are found as spots paler and yellower than what's round them, at the size of a hold (spots(): the panel
looks black in one gym's photo and grey in the next, and each plastic hold's light cap is far brighter than any
wood, so brightness alone finds the caps); the lattice they sit on is grown from four of them that make a cell
(grow()); which cell of the board that was is found by sliding the grown pattern over the layout's pattern of wooden
holds until they agree (place()); and the picture's homography is fitted to the holds that matched (fit()). Nothing
is learned, and nothing is assumed of where the camera stood beyond the board's top being nearer the picture's top
than its bottom is.

Many boards are built on bare plywood instead: there the wooden holds hardly show and the black plastic ones do. So
the same is done the other way round as well (`dark`): spots darker than what's round them, held against the layout's
pattern of plastic holds. Whichever way places the board more clearly is the picture's.

    python3 experiments/boards/lineup.py <table.json> <picture> [<overlay out.jpg>] [--size 12x12]
"""
from __future__ import annotations

import math

import cv2
import numpy as np

PITCH_MM = 200.0        # a Tension Board's column and row (boards.PITCH_MM)

WORK = 1600             # the picture is looked at with its longer side this many pixels
SIGMAS = (5.0, 7.0, 10.0, 14.0, 20.0, 28.0, 40.0)   # sizes of spot looked for, in working pixels: about 0.7 of a hold's radius each
SPOT_LEAST = 3.5        # a spot stands out from what's round it by this many times how much the picture varies at its size
LATTICES = 3            # the sizes of spot whose lattices hold the most spots are held against the layout
SHARE_LEAST = 0.5       # a picture is lined up if this share of the wooden holds the fit puts in it have a spot,
MARGIN_LEAST = 0.2      # the fit beats every other slide and way round by this much a matched hold (place()'s scores),
MARGIN_FLOOR = 12.0     # and by at least this much: with a few holds matched, a wrong place can score nearly as well as the next
MM_MOST = 30.0          # and the spots are no further than this from their holds on the board, at the median
GROW_TOL = 0.22         # a spot belongs to the lattice within this of a whole place on it (in steps)
SEEDS = 40              # cells tried to grow the lattice from
SPOTS_MOST = 900        # the strongest spots of a picture that are looked at
ENOUGH = 0.7            # a grown lattice with this share of the spots on it isn't bettered by trying more cells
LEAST_SPOTS = 12        # fewer spots than this say nothing
MATCH_STEPS = 0.3       # a hold's spot is the nearest within this many lattice steps of where the fit puts the hold
# the lattice's short vectors, in (2 * column, 2 * row): what a grown lattice's own two steps may be on the board
SHORT = [(a, b) for a in range(-3, 4) for b in range(-3, 4) if (a + b) % 2 == 0 and 0 < a * a + b * b <= 10]


class _Near:
    """The nearest of some points, by brute force: what scipy's cKDTree gave here (a few hundred points at most),
    without scipy, which the server's image hasn't got."""

    def __init__(self, P):
        self.P = np.asarray(P, float).reshape(-1, 2)

    def query(self, x, k: int = 1):
        x = np.asarray(x, float)
        one = x.ndim == 1
        X = x.reshape(-1, 2)
        d = np.sqrt(((X[:, None, :] - self.P[None, :, :]) ** 2).sum(-1))
        if k == 1:
            idx = d.argmin(1)
            dist = d[np.arange(len(X)), idx]
        else:
            idx = np.argsort(d, 1)[:, :k]
            dist = np.take_along_axis(d, idx, 1)
        return (dist[0], idx[0]) if one else (dist, idx)


def sites(holds: list[dict]) -> dict[tuple[int, int], dict]:
    """The holds by their place on the lattice all of them sit on: (2 * column, 2 * row), whole numbers whose sum is
    even for every hold (the main grid's and the grid half a step off it both ways)."""
    return {(int(round(2 * h["col"])), int(round(2 * h["row"]))): h for h in holds}


def work_size(im) -> tuple[np.ndarray, float]:
    h, w = im.shape[:2]
    s = WORK / max(h, w)
    return (cv2.resize(im, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else im), min(s, 1.0)


def spots(im, sigma: float, dark: bool = False, fine: bool = False) -> np.ndarray:
    """Spots paler and yellower than what's round them (or, with dark, darker than it), about 1.4 sigma in radius:
    [[x, y, how much it stands out]] in the picture's own pixels (im at its working size), the strongest first. fine:
    their middles to a finer copy's pixel, for holds seen close, where a pixel of the usual copy is 6 mm of board."""
    shrink = max(1, int(sigma // (12 if fine else 5)))    # big spots are looked for in a smaller copy: the same answer, much sooner
    if shrink > 1:
        im = cv2.resize(im, (im.shape[1] // shrink, im.shape[0] // shrink), interpolation=cv2.INTER_AREA)
        sigma = sigma / shrink
    lab = cv2.cvtColor(im, cv2.COLOR_BGR2LAB).astype(np.float32)
    total = np.zeros(im.shape[:2], np.float32)
    for ch in ((-lab[:, :, 0],) if dark else (lab[:, :, 0], lab[:, :, 2])):     # lightness, and yellow against blue
        d = cv2.GaussianBlur(ch, (0, 0), sigma) - cv2.GaussianBlur(ch, (0, 0), 2 * sigma)
        total += (2.0 if dark else 1.0) * d / (1.4826 * float(np.median(np.abs(d - np.median(d)))) + 1e-3)
    k = int(2 * round(1.5 * sigma) + 1)
    peak = (total == cv2.dilate(total, np.ones((k, k), np.uint8))) & (total > SPOT_LEAST)
    ys, xs = np.nonzero(peak)
    out = []
    r = int(round(1.5 * sigma))
    for x, y in zip(xs, ys):        # the middle of what stands out round each peak, not the peak's own pixel
        x0, y0 = max(0, x - r), max(0, y - r)
        w = np.clip(total[y0:y + r + 1, x0:x + r + 1] - total[y, x] / 2, 0, None)
        gy, gx = np.mgrid[y0:y0 + w.shape[0], x0:x0 + w.shape[1]]
        out.append((float((gx * w).sum() / w.sum() + 0.5) * shrink - 0.5, float((gy * w).sum() / w.sum() + 0.5) * shrink - 0.5, float(total[y, x])))
    out.sort(key=lambda t: -t[2])
    return np.array(out[:SPOTS_MOST], float).reshape(-1, 3)


def _homography(src, dst):
    """Least squares, from lattice places to the picture; an affine map while there are few."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    if len(src) < 10:
        A = np.c_[src, np.ones(len(src))]
        sol, *_ = np.linalg.lstsq(A, dst, rcond=None)
        return np.array([[sol[0, 0], sol[1, 0], sol[2, 0]], [sol[0, 1], sol[1, 1], sol[2, 1]], [0, 0, 1.0]])
    H, _ = cv2.findHomography(src, dst, 0)
    return H


def apply(H, pts):
    pts = np.asarray(pts, float).reshape(-1, 2)
    q = np.c_[pts, np.ones(len(pts))] @ np.asarray(H).T
    return q[:, :2] / q[:, 2:3]


def grow(P: np.ndarray, rng: np.random.Generator) -> tuple[dict[tuple[int, int], int], np.ndarray | None]:
    """The lattice most of the spots sit on: {(u, v): the spot's index}, in steps of the lattice's own (whichever two it
    found), and the homography from those steps to the picture. Grown outward from four spots that make a cell, a
    neighbour at a time, the fit made again as spots join."""
    n = len(P)
    if n < LEAST_SPOTS:
        return {}, None
    tree = _Near(P)
    _, near = tree.query(P, k=min(7, n))
    best: tuple[dict, np.ndarray | None] = ({}, None)
    for seed in rng.permutation(n)[:SEEDS]:
        p = P[seed]
        found = None
        for i in range(1, near.shape[1]):
            for j in range(i + 1, near.shape[1]):
                a, b = P[near[seed, i]], P[near[seed, j]]
                va, vb = a - p, b - p
                la, lb = np.linalg.norm(va), np.linalg.norm(vb)
                if not 0.5 < la / max(lb, 1e-9) < 2 or abs(float(va @ vb)) / max(la * lb, 1e-9) > 0.77:
                    continue
                dist, k = tree.query(a + b - p)
                if dist < 0.3 * min(la, lb) and k not in (seed, near[seed, i], near[seed, j]):
                    found = (near[seed, i], near[seed, j], k)
                    break
            if found:
                break
        if not found:
            continue
        at = {(0, 0): int(seed), (1, 0): int(found[0]), (0, 1): int(found[1]), (1, 1): int(found[2])}
        H = None
        for _ in range(80):
            keys = list(at)
            H = _homography(np.array(keys, float), P[[at[k] for k in keys]])
            if H is None or abs(np.linalg.det(H)) < 1e-12:
                break
            uv = apply(np.linalg.inv(H), P)
            whole = np.round(uv)
            off = np.abs(uv - whole).max(axis=1)
            taken, have = set(at.values()), np.array(keys)
            new: dict[tuple[int, int], tuple[float, int]] = {}
            for i in np.nonzero(off < GROW_TOL)[0]:
                key = (int(whole[i, 0]), int(whole[i, 1]))
                if int(i) in taken or key in at or np.abs(have - whole[i]).max(axis=1).min() > 2:
                    continue
                if key not in new or off[i] < new[key][0]:
                    new[key] = (float(off[i]), int(i))
            if not new:
                break
            at.update({k: v[1] for k, v in new.items()})
        if H is not None and len(at) > len(best[0]):
            best = (at, H)
            if len(at) >= ENOUGH * n:
                break
    return best


def bases() -> list[np.ndarray]:
    """What a grown lattice's two steps may be on the board, as matrices [step of u | step of v] in (2 * column, 2 * row):
    two short vectors of the lattice that span all of it."""
    return [np.array([[a[0], b[0]], [a[1], b[1]]]) for a in SHORT for b in SHORT if abs(a[0] * b[1] - a[1] * b[0]) == 2]


def place(at: dict[tuple[int, int], int], H: np.ndarray, holds: list[dict], centre, weight: np.ndarray | None = None,
          wood: bool = True) -> dict | None:
    """Which hold each spot of a grown lattice is: the board's own steps the lattice's two were, and how far it's slid,
    such that the most spots land on wooden holds (plastic ones, if not wood) and the fewest on the others or bare board.

    Args:
        at, H: grow()'s lattice.
        holds: the layout.
        centre: the picture's middle, where the lattice's steps are measured.
        weight: how much each spot counts, by its index (1 each if None): a faint spot may be chalk on a plastic hold.

    Returns:
        {"match": {the spot's index: the hold's}, "score": spots on wooden holds less those elsewhere, "second": the best
        score of any other way round, "on": how many landed on wooden holds}, or None if the lattice can't be the
        board's any way up.
    """
    site = sites(holds)
    amin, bmin = min(a for a, _ in site), min(b for _, b in site)
    wa, wb = max(a for a, _ in site) - amin + 1, max(b for _, b in site) - bmin + 1
    nodes = np.array(list(at))
    pad = int(np.abs(nodes).max() * 3 + 4)
    W = -np.ones((wa + 2 * pad, wb + 2 * pad), np.float32)
    index = -np.ones(W.shape, np.int32)
    wt = np.ones(len(nodes), np.float32) if weight is None else np.asarray([weight[at[tuple(n)]] for n in nodes], np.float32)
    for i, h in enumerate(holds):
        a, b = int(round(2 * h["col"])) - amin + pad, int(round(2 * h["row"])) - bmin + pad
        W[a, b] = 1 if h["wood"] == wood else -1
        index[a, b] = i if h["wood"] == wood else -1
    # the lattice's steps as the picture has them at its middle, to leave out ways round a camera couldn't see
    mid = apply(np.linalg.inv(H), [centre])[0]
    J = np.array([apply(H, [mid + d])[0] - apply(H, [mid])[0] for d in ((1, 0), (0, 1))]).T      # picture steps for a step of u, of v
    best, second = None, -10**9
    for M in bases():
        Jb = J @ np.linalg.inv(M)                   # picture steps for a step along the board's columns, and up its rows
        if Jb[1, 1] > -0.5 * abs(Jb[0, 1]) or np.linalg.det(Jb) > 0:    # the board's up is up the picture, seen from in front
            continue
        S = nodes @ M.T
        lo = S.min(axis=0)
        S0 = S - lo
        span = S0.max(axis=0)
        if span[0] >= wa + pad or span[1] >= wb + pad:
            continue
        ta = np.arange(0, W.shape[0] - span[0])
        tb = np.arange(0, W.shape[1] - span[1])
        if not len(ta) or not len(tb):
            continue
        score = np.zeros((len(ta), len(tb)), np.float32)
        for (sa, sb), w in zip(S0, wt):
            score += w * W[sa:sa + len(ta), sb:sb + len(tb)]
        i, j = np.unravel_index(np.argmax(score), score.shape)
        top = float(score[i, j])
        if best is None or top > best["score"]:
            if best is not None:
                second = max(second, best["score"])
            rest = score.copy()
            rest[i, j] = -10**6
            second = max(second, float(rest.max()))
            cells = S0 + (ta[i], tb[j])
            hold = index[cells[:, 0], cells[:, 1]]
            best = {"score": top, "match": {at[tuple(node)]: int(h) for node, h in zip(nodes, hold) if h >= 0},
                    "on": int((hold >= 0).sum()), "M": M}
        else:
            second = max(second, top)
    if best:
        best["second"] = second
    return best


def fit(P: np.ndarray, match: dict[int, int], holds: list[dict], wood: bool = True, least: int = 8) -> dict | None:
    """The homography from the board (mm) to the picture from matched spots, then again with every wooden hold (plastic,
    if not wood) whose spot is where that puts it. Returns {"H", "match", "mm": each matched spot's distance from its
    hold, on the board}. least: the fewest matched holds it's made from (8, or fewer where the camera's place is
    already nearly known: close()).""" 
    xy = np.array([[h["x"], h["y"]] for h in holds], float)
    wood = np.array([h["wood"] == wood for h in holds])
    tree = _Near(P)
    H = None
    for _ in range(3):
        if len(match) < least:
            return None
        spots_i, holds_i = np.array(list(match.keys())), np.array(list(match.values()))
        H, inl = cv2.findHomography(xy[holds_i], P[spots_i], cv2.RANSAC, 6.0)
        if H is None:
            return None
        proj = apply(H, xy)
        step = np.linalg.norm(apply(H, xy + (PITCH_MM / 2, 0)) - proj, axis=1)   # half a column, in pixels, at each hold
        dist, idx = tree.query(proj)
        ok = wood & (dist < MATCH_STEPS * step)
        new: dict[int, int] = {}
        for h in np.nonzero(ok)[0]:
            s = int(idx[h])
            if s not in new or dist[h] < dist[new[s]]:
                new[s] = int(h)
        if new == match:
            break
        match = new
    spots_i, holds_i = np.array(list(match.keys())), np.array(list(match.values()))
    back = apply(np.linalg.inv(H), P[spots_i])
    return {"H": H, "match": match, "mm": np.linalg.norm(back - xy[holds_i], axis=1)}


def lattices(im, seed: int = 0, dark: bool = False) -> list[dict]:
    """The lattices a picture's spots sit on, for the sizes of spot that have the most on one (LATTICES of them, the
    fullest first): whatever layout it's then held against. Each is {"sigma", "dark" (its spots are the dark ones: the
    plastic holds of a board on bare plywood), "P" (the spots, at the working size), "weight" (how much each counts: 1
    for those standing out as the strongest do, less for faint ones), "at", "H" (grow()'s), "scale", "shape" (the
    working picture's)}."""
    small, s = work_size(im)
    out = []
    for sigma in SIGMAS:
        P3 = spots(small, sigma, dark)
        if len(P3) < LEAST_SPOTS:
            continue
        at, Hg = grow(P3[:, :2], np.random.default_rng(seed))
        strong = float(np.percentile(P3[:, 2], 75))
        out.append({"sigma": sigma, "dark": dark, "P": P3[:, :2], "weight": np.clip(P3[:, 2] / strong, 0, 1) ** 2, "at": at, "H": Hg,
                    "scale": s, "shape": small.shape[:2]})
    return sorted(out, key=lambda lat: -len(lat["at"]))[:LATTICES]


def lineup(im, holds: list[dict], found: list[dict] | None = None, gates: bool = True) -> dict:
    """Line a picture up with a layout.

    Args:
        im: the picture.
        holds: the layout (layout.load()).
        found: lattices() of the picture, if it's held against several layouts: of its pale spots, its dark ones, or
            both together (the clearer wins). Its pale ones if None.
        gates: whether a fit that matches too few of the layout's holds is refused (not when the layout is a bigger
            board's than the picture may show).

    Returns:
        {"ok", "why" (when not), "H" (board mm to the picture's own pixels), "spots", "dark" (it was lined up by its
        plastic holds, not its wooden ones), "matched" (holds of that kind with a spot), "wood_in_view" (holds of that
        kind the fit puts inside the picture), "share" (of those, matched), "mm_median", "mm_90" (matched spots'
        distances from their holds, on the board), "score", "second", "sigma"}.
    """
    found = lattices(im) if found is None else found
    best: dict = {"ok": False, "why": "too few bright spots to be a board's wooden holds", "spots": 0}
    xy = np.array([[h["x"], h["y"]] for h in holds], float)
    for lat in found:
        P, s, (high, wide) = lat["P"], lat["scale"], lat["shape"]
        wood = np.array([h["wood"] != lat["dark"] for h in holds])      # the holds this lattice's spots are of
        fail = None
        if len(lat["at"]) < LEAST_SPOTS:
            fail = "the spots don't sit on one lattice"
        else:
            placed = place(lat["at"], lat["H"], holds, (wide / 2, high / 2), lat["weight"], not lat["dark"])
            got = fit(P, placed["match"], holds, not lat["dark"]) if placed and placed["on"] >= LEAST_SPOTS else None
            if not got:
                fail = "the lattice found isn't this board's"
        if fail:
            if not best.get("ok") and len(P) > best.get("spots", 0):
                best = {"ok": False, "why": fail, "spots": len(P)}
            continue
        proj = apply(got["H"], xy)
        inside = (proj[:, 0] >= 0) & (proj[:, 0] < wide) & (proj[:, 1] >= 0) & (proj[:, 1] < high)
        res = {"ok": True, "H": np.diag([1 / s, 1 / s, 1.0]) @ got["H"], "spots": len(P), "matched": len(got["match"]),
               "wood_in_view": int((inside & wood).sum()), "holds_in_view": int(inside.sum()), "mm_median": float(np.median(got["mm"])),
               "mm_90": float(np.percentile(got["mm"], 90)), "score": placed["score"], "second": placed["second"], "sigma": lat["sigma"],
               "dark": lat["dark"], "match": got["match"], "P": P / s, "in_view": inside}
        res["share"] = res["matched"] / max(1, res["wood_in_view"])
        # of the sizes of spot tried, the one whose spots say most clearly where the board is: small spots take in chalk
        # and the plastic holds' light caps, which land anywhere
        if not best.get("ok") or res["score"] - res["second"] > best["score"] - best["second"]:
            best = res
    if not gates:
        return best
    if best.get("ok") and (best["share"] < SHARE_LEAST or best["matched"] < LEAST_SPOTS):
        best = {**best, "ok": False, "why": f"only {best['matched']} of the {best['wood_in_view']} holds it puts in the picture have a spot"}
    elif best.get("ok") and (best["score"] <= 0 or best["score"] - best["second"] < max(MARGIN_FLOOR, MARGIN_LEAST * best["matched"])):
        best = {**best, "ok": False, "why": "the spots fit this layout hardly better one way than another"}
    elif best.get("ok") and best["mm_median"] > MM_MOST:
        best = {**best, "ok": False, "why": f"its holds' spots are {best['mm_median']:.0f} mm from where the layout has them, at the median"}
    return best


def follow(im, holds: list[dict], before: dict) -> dict | None:
    """Line a picture up from where the frame before it was (its lineup()): the same camera, or one that moved a little.
    Each wooden hold's spot is looked for where the frame before had the hold. None if that doesn't hold up."""
    small, s = work_size(im)
    high, wide = small.shape[:2]
    dark = bool(before.get("dark"))
    P3 = spots(small, before["sigma"], dark)
    if len(P3) < LEAST_SPOTS:
        return None
    P = P3[:, :2]
    xy = np.array([[h["x"], h["y"]] for h in holds], float)
    wood = np.array([h["wood"] != dark for h in holds])
    H0 = np.diag([s, s, 1.0]) @ before["H"]
    proj = apply(H0, xy)
    step = np.linalg.norm(apply(H0, xy + (PITCH_MM / 2, 0)) - proj, axis=1)
    dist, idx = _Near(P).query(proj)
    match: dict[int, int] = {}
    for h in np.nonzero(wood & (dist < MATCH_STEPS * step))[0]:
        if int(idx[h]) not in match or dist[h] < dist[match[int(idx[h])]]:
            match[int(idx[h])] = int(h)
    got = fit(P, match, holds, not dark)
    if not got:
        return None
    proj = apply(got["H"], xy)
    inside = (proj[:, 0] >= 0) & (proj[:, 0] < wide) & (proj[:, 1] >= 0) & (proj[:, 1] < high)
    res = {"ok": True, "H": np.diag([1 / s, 1 / s, 1.0]) @ got["H"], "spots": len(P), "matched": len(got["match"]),
           "wood_in_view": int((inside & wood).sum()), "holds_in_view": int(inside.sum()), "mm_median": float(np.median(got["mm"])),
           "mm_90": float(np.percentile(got["mm"], 90)), "score": before["score"], "second": before["second"], "sigma": before["sigma"],
           "dark": dark, "match": got["match"], "P": P / s, "in_view": inside, "followed": True}
    res["share"] = res["matched"] / max(1, res["wood_in_view"])
    if res["share"] < max(SHARE_LEAST, 0.8 * before["share"]) or res["matched"] < LEAST_SPOTS or res["mm_median"] > MM_MOST:
        return None
    return res


CLOSE_LEAST = 5         # holds with spots that will do for a frame followed in from a wider one (close())
CLOSE_SHARE = 0.5       # of the holds of the kind followed that the fit puts well inside the frame, this share have spots


def hold_px(H, wide: int, high: int) -> float:
    """How many pixels 100 mm of the board is, at the middle of a picture lined up by H."""
    mid = apply(np.linalg.inv(H), [(wide / 2, high / 2)])[0]
    return float(np.linalg.norm(apply(H, [mid + (100.0, 0.0)])[0] - apply(H, [mid])[0]))


def close(im, holds: list[dict], H0, dark: bool = False) -> dict | None:
    """Line a frame up from nearly where it is: H0, the homography of the frame before it carried over by how the
    picture moved between the two (chains.py). The spots looked for are the size the holds are there, however close
    the camera has come, and a handful will do, as only how far the fit is off is in question, not which part of the
    board this is. None if too few holds have a spot where H0 puts them, or they don't fit.

    Returns:
        As lineup()'s, without scores: {"H", "matched", "wood_in_view" (holds of the kind followed that are well inside
        the frame), "share", "holds_in_view", "mm_median", "sigma", "dark"}.
    """
    small, s = work_size(im)
    high, wide = small.shape[:2]
    H0 = np.diag([s, s, 1.0]) @ np.asarray(H0, float)
    px = hold_px(H0, wide, high)
    if not np.isfinite(px) or px < 4:
        return None
    sigma = float(np.clip(0.45 * px / 1.4, SIGMAS[0], 120.0))      # a hold is about 90 mm across, a spot 2.8 sigma
    P3 = spots(small, sigma, dark, fine=True)
    if len(P3) < CLOSE_LEAST:
        return None
    P = P3[:, :2]
    xy = np.array([[h["x"], h["y"]] for h in holds], float)
    kind = np.array([h["wood"] != dark for h in holds])
    proj = apply(H0, xy)
    step = np.linalg.norm(apply(H0, xy + (PITCH_MM / 2, 0)) - proj, axis=1)
    dist, idx = _Near(P).query(proj)
    whole = (proj[:, 0] > 0.45 * px) & (proj[:, 0] < wide - 0.45 * px) & (proj[:, 1] > 0.45 * px) & (proj[:, 1] < high - 0.45 * px)
    match: dict[int, int] = {}
    for h in np.nonzero(kind & whole & (dist < MATCH_STEPS * step))[0]:    # a hold cut off by the frame's edge has its spot's middle elsewhere
        if int(idx[h]) not in match or dist[h] < dist[match[int(idx[h])]]:
            match[int(idx[h])] = int(h)
    got = fit(P, match, holds, not dark, least=CLOSE_LEAST)
    if not got:
        return None
    proj = apply(got["H"], xy)
    edge = 0.05 * min(wide, high)
    inside = (proj[:, 0] >= 0) & (proj[:, 0] < wide) & (proj[:, 1] >= 0) & (proj[:, 1] < high)
    well = (proj[:, 0] >= edge) & (proj[:, 0] < wide - edge) & (proj[:, 1] >= edge) & (proj[:, 1] < high - edge)
    res = {"ok": True, "H": np.diag([1 / s, 1 / s, 1.0]) @ got["H"], "matched": len(got["match"]), "wood_in_view": int((well & kind).sum()),
           "holds_in_view": int(inside.sum()), "mm_median": float(np.median(got["mm"])), "sigma": sigma, "dark": dark,
           "match": got["match"], "in_view": inside}
    res["share"] = res["matched"] / max(1, res["wood_in_view"])
    # how far the fit moved the holds from where they were carried to: a fit of a handful of spots can swing
    moved = float(np.median(np.linalg.norm(proj[inside] - apply(H0, xy[inside]), axis=1) / np.maximum(step[inside], 1e-6))) if inside.any() else 9.0
    if res["matched"] < CLOSE_LEAST or res["share"] < CLOSE_SHARE or res["mm_median"] > MM_MOST or moved > MATCH_STEPS:
        return None
    return res


FLAT = 0.05         # a board seen with less perspective than this across it isn't a board but a picture of one
BOARD_MM = 3600.0   # about a board's size, for that


def flat(H) -> bool:
    """Whether what a homography lines up is flat on the screen: the makers' app's picture of the board, shown in a
    video beside the climbing, or a drawing of a layout. Those line up as a board does, perfectly, and show no hold.
    A real board is always seen with some perspective: its far side smaller than its near one (0.26 to 1.1 over its
    width in the pilot's videos, against 0.003 at most for the app's picture)."""
    H = np.asarray(H, float)
    return float(np.hypot(H[2, 0], H[2, 1]) / abs(H[2, 2])) * BOARD_MM < FLAT


def pose(H, wide: int, high: int, f: float | None = None) -> dict:
    """Where the camera stood, from a picture's homography, taking its lens to look down the picture's middle with
    square pixels. With f, that's its focal length in pixels (a frame followed in from a wider one of the same camera:
    a handful of holds say little of the lens), and only where it stood is worked out.

    Returns:
        {"f": the focal length in pixels, "assumed": whether it couldn't be told from the picture (a board seen nearly
        square on says nothing of it) and a phone's main lens was taken, "C": the camera's place in the board's frame, mm
        (x to the right and y up the board as you face it, z out of it towards you), "R": board to camera}.
    """
    G = np.array([[1, 0, -wide / 2], [0, 1, -high / 2], [0, 0, 1.0]]) @ np.asarray(H, float)
    g1, g2, g3 = G[:, 0], G[:, 1], G[:, 2]
    a = np.array([g1[0] * g2[0] + g1[1] * g2[1], g1[0] ** 2 + g1[1] ** 2 - g2[0] ** 2 - g2[1] ** 2])
    b = np.array([-g1[2] * g2[2], g2[2] ** 2 - g1[2] ** 2])
    u = float(a @ b) / max(float(a @ a), 1e-30)
    long_side = max(wide, high)
    assumed = not (u > 0 and 0.3 * long_side < u ** -0.5 < 6 * long_side) or float(np.hypot(*b)) < 1e-9 * float(np.hypot(*a))
    if f is not None:
        assumed = False
    else:
        f = 0.8 * long_side if assumed else u ** -0.5
    Ki = np.diag([1 / f, 1 / f, 1.0])
    r1, r2, t = Ki @ g1, Ki @ g2, Ki @ g3
    lam = (np.linalg.norm(r1) + np.linalg.norm(r2)) / 2
    if t[2] < 0:
        lam = -lam
    r1, r2, t = r1 / lam, r2 / lam, t / lam
    U, _, Vt = np.linalg.svd(np.c_[r1, r2, np.cross(r1, r2)])
    R = U @ Vt
    return {"f": float(f), "assumed": bool(assumed), "C": (-R.T @ t).tolist(), "R": R.tolist()}


def overlay(im, holds: list[dict], res: dict, labels: bool = False):
    """The picture with each hold's place drawn: a ring on wooden holds (cyan where its spot was found, blue where not), a
    magenta one on plastic holds (the other way round where it was lined up by its plastic holds: res["dark"])."""
    out = im.copy()
    if not res.get("ok"):
        cv2.putText(out, res.get("why", "not lined up"), (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3, cv2.LINE_AA)
        return out
    xy = np.array([[h["x"], h["y"]] for h in holds], float)
    proj = apply(res["H"], xy)
    step = np.linalg.norm(apply(res["H"], xy + (PITCH_MM / 2, 0)) - proj, axis=1)
    found = set(res["match"].values())
    thick = max(1, int(round(max(im.shape[:2]) / 900)))
    for i, h in enumerate(holds):
        colour = ((255, 255, 0) if i in found else (255, 120, 0)) if h["wood"] != bool(res.get("dark")) else (255, 0, 255)
        c = (int(round(proj[i, 0])), int(round(proj[i, 1])))
        cv2.circle(out, c, max(3, int(step[i] * 0.45)), colour, thick, cv2.LINE_AA)
        if labels:
            cv2.putText(out, h["id"], (c[0] + 4, c[1] - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.35 * thick, colour, 1, cv2.LINE_AA)
    return out



# the sizes of a Tension Board 2, each by the parts of the biggest it has (Tension's "Crop Size"; boards.TB2_CROPS)
SIZES = {"10x8": ("10x8",), "12x8": ("10x8", "12x8 Expansion"), "10x12": ("10x8", "10x12 Expansion"),
         "12x12": ("10x8", "12x8 Expansion", "10x12 Expansion", "12x12 Expansion"),
         "12x16": ("10x8", "12x8 Expansion", "10x12 Expansion", "12x12 Expansion", "12x16 Expansion")}
BIGGEST = "12x16"
EXTRA_LEAST = 0.4       # a bigger board is the one in the picture if this share of the wooden holds it adds have a spot
EXTRA_FEW = 6           # of at least this many of them in the picture: fewer say nothing of it


def size_of(holds: list[dict], r: dict) -> str:
    """Which size of board a picture lined up with the biggest's layout shows. Every smaller board's holds are on the
    biggest too, so its layout fits a picture of any of them: the size is the smallest that has every part of the
    board (SIZES' crops) whose wooden holds are in the picture and mostly have spots."""
    matched = set(r["match"].values())
    there: dict[str, bool] = {}
    for crop in SIZES[BIGGEST]:
        mine = [i for i, h in enumerate(holds) if h["crop"] == crop and h["wood"] != bool(r.get("dark")) and r["in_view"][i]]
        there[crop] = len(mine) >= EXTRA_FEW and sum(i in matched for i in mine) >= EXTRA_LEAST * len(mine)
    for size in sorted(SIZES, key=lambda s: len(SIZES[s])):
        if all(crop in SIZES[size] for crop, yes in there.items() if yes):
            return size
    return BIGGEST


def best_fit(im, layouts: dict[tuple[str, str], list[dict]]) -> tuple[tuple[str, str] | None, dict]:
    """The layout and size a picture fits best, of layouts by (name, size), each name with its BIGGEST. The picture is
    lined up with each layout's biggest board, its size told from which parts of that have spots (size_of()), and
    lined up again with that size's own holds, so that the holds a smaller board hasn't got aren't asked for. Between
    layouts, the one whose place for the board stands furthest above its next best: the wrong layout's best place is
    no better than chance (128 against 12, on one frame)."""
    found = lattices(im) + lattices(im, dark=True)       # by its wooden holds, and by its plastic ones
    best_key, best = None, {"ok": False, "why": "no layout fits", "spots": 0}
    for name in sorted({k[0] for k in layouts if (k[0], BIGGEST) in layouts}):
        big = lineup(im, layouts[(name, BIGGEST)], found, gates=False)
        if not big.get("ok"):
            if not best.get("ok") and big.get("spots", 0) >= best.get("spots", 0):
                best = big
            continue
        key = (name, size_of(layouts[(name, BIGGEST)], big))
        r = lineup(im, layouts[key], found) if key in layouts else {"ok": False, "why": f"no {key[1]} layout"}
        if r.get("ok") and (not best.get("ok") or r["score"] - r["second"] > best["score"] - best["second"]):
            best_key, best = key, r
        elif not best.get("ok") and r.get("spots", 0) >= best.get("spots", 0):
            best = r
    return best_key, best
