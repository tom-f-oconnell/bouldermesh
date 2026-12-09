"""T-nuts in a gym's walls, and the bolt holes in its holds, found in a capture's photos.

A T-nut is a threaded sleeve set into the wall's plywood from behind: from in front, a dark round hole about 10 mm
across (the sleeve's bore), often in a lighter metal ring, on a light painted wall. A hold is bolted onto one through
a hole of its own, as wide or wider (a bolt's head sits in a recess), and screwed down through smaller holes for
set screws. Both show in a phone's photos as small dark round spots.

Each photo's dark round spots are found at several sizes (a difference of Gaussians, as SIFT's, keeping only spots
that are round: an edge or a seam between sheets of wall isn't one). Each spot's ray from its camera is followed to
what it meets first: a hold's piece of the mesh (a hole in the hold, in the hold's own frame) or a panel of bare wall
(a T-nut, in the panel's u, v). How big a spot is in the photo and how far away it is say how big it is in
millimetres, which leaves out what's too small or too big to be either. Spots from different photos within a few
millimetres of one another are one; one is kept if at least VIEWS_LEAST photos found it, and at least SHARE_LEAST of
those near and square enough on to have seen it did. Dirt, chalk, a route's tag's letters can be dark round spots too,
but are rarely seen as such from several sides at one place.

A hold with its bolt in shows little of its hole as dark: the bolt head's hex socket, no wider than a set screw's
hole. What tells them apart is round it (ringed()): the head's light metal rim, then the dark recess it sits in,
then the hold. A hole is a bolt's if enough of the photos that found it saw that ring, or if it's dark and wide (an
empty bolt hole).

What's unsure: the sizes (BOLT_MM and the T-nut's) and the ring's contrasts (RING_*) are guesses from common hardware
and one real capture; a spot under a hold's edge, seen past it, may be put on the wall behind; holes on a hold's
underside are seldom photographed.
"""
from __future__ import annotations

import math

VERSION = 1
SIGMAS = (1.0, 1.4, 2.0, 2.8, 4.0, 5.6, 8.0, 11.0)   # sizes of spot looked for, pixels (ACROSS of them is one's width)
GROW = 1.6              # a spot is darker than the ring round it out to GROW times its size
ACROSS = 2 * math.sqrt(4 * math.log(GROW) / (1 - GROW ** -2))   # a dark disc this many sigmas across is darkest against
                        # its ring at sigma (where its middle's two blurs differ most): 3.5
DARK_LEAST = 0.10       # by at least this share of the brightness of what it's on
ROUND_MOST = 4.0        # a spot whose curvature one way is more than this times the other's is an edge, not a spot
SPOTS_MOST = 4000       # the darkest spots of a photo kept
NEAR_M = 0.05           # a ray this near a hold's pieces' bounds is tried against its faces
WALL_MM = (7.5, 22.0)   # a T-nut's hole is this wide (one is 10 to 12 mm; dirt a few)
HOLE_MM = (3.0, 30.0)   # and a hole in a hold, its bolt's or a set screw's
BOLT_MM = 9.0           # a dark hole in a hold this wide is an empty bolt hole (a set screw's is 3-5 mm, and a bolt's head's
                        # hex socket, all that's dark of a bolted one, 4-6 mm: that's told by its ring, ringed())
RING_OUT = 4.0          # a spot's surroundings are looked at out to this many times its radius
RING_LIGHT = 0.12       # a bolt head's rim is lighter than its socket by this share of the hold's surface round it,
RING_DARK = 0.10        # and the recess round the head darker than the rim by this share,
RING_UNDER = 0.06       # and darker than the surface round it by this share
RING_ROUND = 0.7        # and the rim is lighter than the socket and the recess at this share of the way round (chalk's
                        # speckle, light and dark grains, isn't: it's a ring at only some angles)
RING_VOTES = 0.4        # a hole is a bolt's if this share of the photos that found it (and two at least) saw its ring
SAME_MM = 7.0           # spots this near one another (or 0.45 of their size, if more) are one
VIEWS_LEAST = 2         # photos that have to find one
SHARE_LEAST = 0.3       # of those near and square enough on to have seen it
SEEN_DEG = 65.0         # a photo sees a spot from within this of square on to its surface
SPOT_PX_LEAST = 4.5     # and near enough that a T-nut is this many pixels across in it
TNUT_MM = 10.0          # a T-nut's hole, for that


SPOTS_CACHE = None      # a folder for each photo's spots() (Path), kept by the server: a gym made again (each capture
                        # added, or asked for) finds them again in every photo of every capture, 1-2 s each


def _spots_key() -> str:
    """What spots() finds depends on: its code and the constants it reads."""
    import hashlib
    import inspect
    made = (inspect.getsource(spots), SIGMAS, GROW, DARK_LEAST, ROUND_MOST, ACROSS, SPOTS_MOST)
    return hashlib.sha1(repr(made).encode()).hexdigest()[:12]


def photo_spots(path):
    """spots() of a photo, in grey, with its size: (S, (h, w)), from SPOTS_CACHE where it was found before (the same
    file, size and time, and code); None where the photo can't be read."""
    np = _np()
    import hashlib
    from pathlib import Path
    path = Path(path)
    kept = None
    try:
        st = path.stat()
        if SPOTS_CACHE is not None:
            name = hashlib.sha1(f"{_spots_key()}|{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:24]
            kept = Path(SPOTS_CACHE) / f"{name}.npz"
            with np.load(kept) as z:
                return z["S"], tuple(int(x) for x in z["shape"])
    except (OSError, ValueError, KeyError):
        pass
    from PIL import Image
    try:
        with Image.open(path) as im:
            gray = np.asarray(im.convert("L"))
    except (OSError, ValueError):
        return None
    S = spots(gray)
    if kept is not None:
        try:
            kept.parent.mkdir(parents=True, exist_ok=True)
            tmp = kept.with_suffix(".tmp.npz")
            np.savez(tmp, S=S, shape=np.asarray(gray.shape[:2]))
            tmp.replace(kept)
        except OSError:
            pass
    return S, gray.shape[:2]


def _np():
    import numpy as np
    return np


def spots(gray, sigmas=SIGMAS, most: int = SPOTS_MOST):
    """A photo's dark round spots: [k, 4] (x, y, sigma in pixels, darkness: the share of the ring round it the spot
    is darker by), the darkest first.

    Args:
        gray: the photo, [h, w], any brightness scale.
    """
    np = _np()
    import cv2
    img = np.asarray(gray, np.float32)
    out = []
    darks = []
    for si, s in enumerate(sigmas):
        inner = cv2.GaussianBlur(img, (0, 0), s)
        ring = cv2.GaussianBlur(img, (0, 0), s * GROW)
        round_it = cv2.GaussianBlur(img, (0, 0), s * GROW * 2.5)       # what it's on, round it: a dark patch's own noise isn't a spot
        dark = (ring - inner) / np.maximum(round_it, 8.0)
        darks.append(dark)
        peak = (dark >= DARK_LEAST) & (dark >= cv2.dilate(dark, np.ones((3, 3), np.uint8)))
        ys, xs = np.nonzero(peak)
        if not len(xs):
            continue
        # round, not an edge: the Hessian of the blurred photo, its eigenvalues' ratio (SIFT's test)
        dxx = cv2.Sobel(inner, cv2.CV_32F, 2, 0, ksize=3)[ys, xs]
        dyy = cv2.Sobel(inner, cv2.CV_32F, 0, 2, ksize=3)[ys, xs]
        dxy = cv2.Sobel(inner, cv2.CV_32F, 1, 1, ksize=3)[ys, xs]
        tr, det = dxx + dyy, dxx * dyy - dxy * dxy
        r = ROUND_MOST
        ok = (det > 0) & (tr * tr * r < (r + 1) ** 2 * det)
        out.append(np.stack([xs[ok], ys[ok], np.full(int(ok.sum()), si), dark[ys[ok], xs[ok]]], 1))
    if not out:
        return np.zeros((0, 4))
    S = np.concatenate(out).astype(float)
    S = S[np.argsort(-S[:, 3])]
    # its size between the sizes tried: a parabola through the darkness at its own and the next sizes, in log sigma
    xi, yi, si = S[:, 0].astype(int), S[:, 1].astype(int), S[:, 2].astype(int)
    lo, hi = np.maximum(si - 1, 0), np.minimum(si + 1, len(sigmas) - 1)
    stack = np.stack(darks)
    a, b, c = stack[lo, yi, xi], stack[si, yi, xi], stack[hi, yi, xi]
    curve = a - 2 * b + c
    shift = np.where((lo < si) & (hi > si) & (curve < -1e-6), np.clip(0.5 * (a - c) / np.where(curve < -1e-6, curve, -1.0), -0.5, 0.5), 0.0)
    logs = np.log(np.asarray(sigmas, float))
    step = np.diff(logs).mean() if len(sigmas) > 1 else 0.0
    S[:, 2] = np.exp(logs[si] + shift * step)
    # one spot at each place: the darkest of those within its size, at whatever scale
    keep = []
    taken = np.zeros(len(S), bool)
    try:    # only those near each kept one looked at: every spot was, for each, ~6 s a photo (gym tests timed out, Dec 8)
        from scipy.spatial import cKDTree
        tree, reach = cKDTree(S[:, :2]), 0.6 * ACROSS * float(S[:, 2].max()) * 1.001 + 1e-6
    except ImportError:
        tree = None
    for i in range(len(S)):
        if taken[i]:
            continue
        keep.append(i)
        if len(keep) >= most:
            break
        j = np.asarray(tree.query_ball_point(S[i, :2], reach), np.int64) if tree is not None else slice(None)
        near = np.hypot(S[j, 0] - S[i, 0], S[j, 1] - S[i, 1]) < 0.6 * ACROSS * np.maximum(S[j, 2], S[i, 2])     # within its edge
        taken[j] |= near
    return S[keep]


def ringed(gray, x: float, y: float, r0: float) -> float:
    """Whether a dark spot (at x, y, r0 pixels across its middle) is a bolt's head in its recess: going out from its
    middle, dark (the head's hex socket), light (the head's metal rim, or its washer), dark again (the recess's
    shadow), then the hold's own surface, lighter. A set screw's hole is dark, then the surface. Each ring is the mean
    of 24 points round it, so a slant (an ellipse) blurs but doesn't hide it; and the rim has to be lighter than the
    socket and the recess most of the way round, which chalk's speckle isn't.

    Returns:
        How wide the recess is, pixels (0: not a bolt's head).
    """
    np = _np()
    steps = np.arange(0.0, RING_OUT + 1e-9, 0.2)
    a = np.linspace(0, 2 * math.pi, 24, endpoint=False)
    xs = np.rint(x + np.multiply.outer(steps * r0, np.cos(a))).astype(np.int64)
    ys = np.rint(y + np.multiply.outer(steps * r0, np.sin(a))).astype(np.int64)
    if xs.min() < 0 or ys.min() < 0 or xs.max() >= gray.shape[1] or ys.max() >= gray.shape[0]:
        return 0.0
    seen = np.asarray(gray, np.float32)[ys, xs]
    prof = seen.mean(1)
    surface = float(np.median(prof[steps >= RING_OUT - 0.8]))
    centre = float(prof[:2].mean())
    if surface <= 8:
        return 0.0
    rim = np.flatnonzero((steps >= 0.3) & (steps <= 2.4))
    i = int(rim[np.argmax(prof[rim])])
    after = np.flatnonzero((steps > steps[i]) & (steps <= steps[i] + 1.8))
    if not len(after):
        return 0.0
    j = int(after[np.argmin(prof[after])])
    peak, trough = float(prof[i]), float(prof[j])
    if peak - centre < RING_LIGHT * surface or peak - trough < RING_DARK * surface or surface - trough < RING_UNDER * surface:
        return 0.0
    if ((seen[i] > seen[j]) & (seen[i] > seen[:2].mean(0))).mean() < RING_ROUND:
        return 0.0
    out = np.flatnonzero((steps > steps[j]) & (prof >= trough + 0.6 * (surface - trough)))
    return 2 * float(steps[out[0]]) * r0 if len(out) else 0.0


def _rays(cam: dict, S):
    """Spots' rays from a camera (holdlib.cameras()'s): unit directions [k, 3] in the mesh's frame."""
    np = _np()
    x = (S[:, 0] - cam["cx"]) / cam["fx"]
    y = (S[:, 1] - cam["cy"]) / cam["fy"]
    d = np.stack([x, y, np.ones_like(x)], 1) @ cam["R"]       # camera -> world: R.T @ each
    return d / np.linalg.norm(d, axis=1, keepdims=True)


class _Piece:
    """A hold's piece of the mesh (V, F in the mesh's frame, metres), ready for rays from a camera to be followed to it."""

    def __init__(self, hold, V, F):
        np = _np()
        self.hold, self.V, self.F = hold, V, F
        self.a = V[F[:, 0]]
        self.e1, self.e2 = V[F[:, 1]] - self.a, V[F[:, 2]] - self.a
        self.mid = V.mean(0) if len(V) else np.zeros(3)
        self.rad = float(np.linalg.norm(V - self.mid, axis=1).max()) if len(V) else 0.0
        self.cen = (self.a + V[F[:, 1]] + V[F[:, 2]]) / 3
        self.reach = np.maximum(np.linalg.norm(self.e1, axis=1), np.linalg.norm(self.e2, axis=1))     # a face is within this of its middle
        self.seen_by = None

    def looked_from(self, cam: dict) -> None:
        """Where each face's middle is in a camera's photo, and how far round it the face may reach (pixels)."""
        np = _np()
        x = (self.cen - cam["c"]) @ cam["R"].T
        z = np.where(x[:, 2] > 0.01, x[:, 2], np.nan)
        self.px = np.stack([cam["fx"] * x[:, 0] / z + cam["cx"], cam["fy"] * x[:, 1] / z + cam["cy"]], 1)
        self.rpx = cam["fx"] * self.reach / z + 1.5
        self.seen_by = cam["name"]
        # the faces by BIN-pixel squares of the photo, to try only those near a pixel; the few reaching further always
        ok = np.isfinite(self.rpx)
        small = np.flatnonzero(ok & (self.rpx <= self.BIN))
        self.big = np.flatnonzero(ok & (self.rpx > self.BIN))
        keys = np.floor(self.px[small] / self.BIN).astype(np.int64)
        key = keys[:, 0] * 100003 + keys[:, 1]
        order = np.argsort(key, kind="stable")
        uniq, first = np.unique(key[order], return_index=True)
        ends = np.r_[first[1:], len(order)]
        self.bins = {int(u): small[order[a:b]] for u, a, b in zip(uniq, first, ends)}

    BIN = 16.0

    def _near(self, x: float, y: float):
        np = _np()
        cx, cy = int(math.floor(x / self.BIN)), int(math.floor(y / self.BIN))
        got = [self.bins.get((cx + i) * 100003 + cy + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
        f = np.concatenate([g for g in got if g is not None] + [self.big])
        return f[np.hypot(self.px[f, 0] - x, self.px[f, 1] - y) < self.rpx[f]]

    def hits(self, cam: dict, P2):
        """How far along the rays through pixels P2 [k, 2] from the camera (looked_from() it first) each first meets
        a face: [k] (inf where none). Only faces whose middles are near the pixel are tried."""
        np = _np()
        o = cam["c"]
        D = _rays(cam, P2)
        out = np.full(len(P2), np.inf)
        pairs = [self._near(float(P2[k, 0]), float(P2[k, 1])) for k in range(len(P2))]
        ray = np.repeat(np.arange(len(P2)), [len(f) for f in pairs])
        if not len(ray):
            return out
        f = np.concatenate(pairs)
        a, e1, e2, d = self.a[f], self.e1[f], self.e2[f], D[ray]
        p = np.cross(d, e2)
        det = (e1 * p).sum(1)
        ok = np.abs(det) > 1e-12
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s_ = o - a
        u = (s_ * p).sum(1) * inv
        q = np.cross(s_, e1)
        v = (q * d).sum(1) * inv
        t = (q * e2).sum(1) * inv
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4)
        np.minimum.at(out, ray[hit], t[hit])
        return out


def _footprint(hold, du, dv):
    """Whether points (du, dv) metres from a hold's origin on its panel are under it (its map's footprint and a cell
    round it)."""
    np = _np()
    import holdlib
    n = hold.H.shape[0]
    j = np.round(np.asarray(du) / holdlib.CELL).astype(np.int64) + n // 2
    i = np.round(np.asarray(dv) / holdlib.CELL).astype(np.int64) + n // 2
    out = np.zeros(np.shape(du), bool)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            ii, jj = i + di, j + dj
            ok = (ii >= 0) & (ii < n) & (jj >= 0) & (jj < n)
            out[ok] |= hold.H[ii[ok], jj[ok]] > holdlib.H_MIN
    return out


def _cluster(P, D, cams, strength):
    """Spots that are one: those within SAME_MM (or 0.45 of their size) of the strongest of them, greedily. Returns
    [(indices, middle [dims], size mm, photos)]."""
    np = _np()
    order = np.argsort(-strength)
    taken = np.zeros(len(P), bool)
    out = []
    for i in order:
        if taken[i]:
            continue
        reach = max(SAME_MM, 0.45 * D[i]) / 1000
        mine = np.flatnonzero(~taken & (np.linalg.norm(P - P[i], axis=1) < reach))
        taken[mine] = True
        strong = mine[strength[mine] >= 0.6 * strength[mine].max()]        # its size by its clearest sightings, not specks in it
        out.append((mine, np.median(P[mine], axis=0), float(np.median(D[strong])), len(set(cams[mine].tolist()))))
    return out


def find(panels: list, holds: list, cams: list[dict], photos, own: int | None = None, log=None) -> tuple[list[dict], dict]:
    """A capture's T-nuts and its holds' holes.

    Args:
        panels: gymwall.Panels of the capture (metres). own: how many of them are its own (the rest lent by other
            captures: holds are cut from them, but T-nuts are found only on its own).
        holds: holdlib.Holds cut from them.
        cams: holdlib.cameras()'s. photos: the photos' folder.

    Returns:
        (T-nuts [{panel (index), at: [u, v], p: [x, y, z] (the mesh's frame, metres), d_mm, views, of}], holes
        {hold id: [{p: [x, y, z] in the hold's own frame (its V's), d_mm, views, of, bolt}]}), "views" being how many
        photos found it and "of" how many could have.
    """
    np = _np()
    from pathlib import Path

    from PIL import Image
    own = len(panels) if own is None else own
    walls = [k for k, p in enumerate(panels[:own]) if p.kind != "floor"]
    usable = [c for c in cams if c["fx"] > 0 and c["w"] > 0 and c.get("name")]
    pieces = []        # each hold's piece, in the mesh's frame
    for h in holds:
        pan = panels[h.panel]
        if len(h.V) and len(h.F):
            pieces.append(_Piece(h, pan.point(h.V[:, 0] + h.at[0], h.V[:, 1] + h.at[1], h.V[:, 2]), np.asarray(h.F)))
    wall_spots, hold_spots = [], {h.id: [] for h in holds}
    for ci, cam in enumerate(usable):
        got = photo_spots(Path(photos) / cam["name"])
        if got is None:
            continue
        S, (gh, gw) = got
        if abs(gw - cam["w"]) > 2 or abs(gh - cam["h"]) > 2:
            continue
        gray = None     # read only if a spot's ring is to be looked at (ringed())
        if not len(S):
            continue
        d = _rays(cam, S)
        c = cam["c"]
        best = np.full(len(S), np.inf)
        which = np.full(len(S), -1)
        for k in walls:
            p = panels[k]
            dn = d @ p.n
            t = ((p.o - c) @ p.n) / np.where(np.abs(dn) > 1e-9, dn, 1e-9)
            u, v, _ = p.coords(c + t[:, None] * d)
            ok = (dn < -0.2) & (t > 0.05) & (t < best) & p.contains(u, v)
            best[ok], which[ok] = t[ok], k
        on_hold = np.full(len(S), np.inf)
        hold_of = np.full(len(S), -1)
        for hi, pc in enumerate(pieces):
            off = pc.mid - c
            along = d @ off
            miss = np.linalg.norm(off[None] - along[:, None] * d, axis=1)
            near = np.flatnonzero((along > 0) & (miss < pc.rad + NEAR_M) & (along - pc.rad < np.minimum(best, on_hold)))
            if not len(near):
                continue
            pc.looked_from(cam)
            t = pc.hits(cam, S[near, :2])
            closer = t < on_hold[near]
            on_hold[near[closer]], hold_of[near[closer]] = t[closer], hi
        size_px = ACROSS * S[:, 2]
        held = (hold_of >= 0) & (on_hold <= best)
        for k in np.flatnonzero(held):
            pc = pieces[hold_of[k]]
            h = pc.hold
            pan = panels[h.panel]
            # the ring it's darker than is all on the hold: not its edge against the wall or what's behind it
            ring = ACROSS / 2 * GROW * S[k, 2]
            round_px = np.array([[S[k, 0] + ring * math.cos(a), S[k, 1] + ring * math.sin(a)] for a in np.linspace(0, 2 * math.pi, 8, endpoint=False)])
            if not np.isfinite(pc.hits(cam, round_px)).all():
                continue
            lu, lv, lz = pan.coords(c + on_hold[k] * d[k])
            dm = size_px[k] * on_hold[k] / cam["fx"] * 1000 / math.sqrt(max(0.3, float(-(d[k] @ pan.n))))
            if HOLE_MM[0] <= dm <= HOLE_MM[1]:
                if gray is None:
                    with Image.open(Path(photos) / cam["name"]) as im:
                        gray = np.asarray(im.convert("L"))
                rim = ringed(gray, S[k, 0], S[k, 1], size_px[k] / 2)
                hold_spots[h.id].append((lu - h.at[0], lv - h.at[1], lz, dm, ci, S[k, 3], float(rim > 0)))
        walled = np.flatnonzero(~held & (which >= 0))
        if not len(walled):
            continue
        U, Vv, D = np.zeros(len(walled)), np.zeros(len(walled)), np.zeros(len(walled))
        for j, k in enumerate(walled):
            p = panels[which[k]]
            U[j], Vv[j], _ = p.coords(c + best[k] * d[k])
            D[j] = size_px[k] * best[k] / cam["fx"] * 1000 / math.sqrt(max(0.3, float(-(d[k] @ p.n))))
        under = np.zeros(len(walled), bool)     # the wall under a hold, seen past its edge: not to be believed
        for h in holds:
            near = np.flatnonzero((which[walled] == h.panel) & (np.abs(U - h.at[0]) < 0.6) & (np.abs(Vv - h.at[1]) < 0.6))
            if len(near):
                under[near] |= _footprint(h, U[near] - h.at[0], Vv[near] - h.at[1])
        for j in np.flatnonzero(~under & (D >= WALL_MM[0]) & (D <= WALL_MM[1])):
            k = walled[j]
            wall_spots.append((int(which[k]), float(U[j]), float(Vv[j]), float(D[j]), ci, S[k, 3]))
    tnuts = []
    for k in walls:
        mine = [s for s in wall_spots if s[0] == k]
        if not mine:
            continue
        A = np.array([s[1:] for s in mine])
        P = A[:, :2]
        for idx, (u, v), dm, views in _cluster(P, A[:, 2], A[:, 3].astype(int), A[:, 4]):
            if views < VIEWS_LEAST:
                continue
            pt = panels[k].point(u, v)
            of = _could_see(pt, panels[k].n, usable)
            if views < SHARE_LEAST * of:
                continue
            tnuts.append({"panel": k, "at": [round(float(u), 4), round(float(v), 4)], "p": [round(float(x), 4) for x in pt],
                          "d_mm": round(dm, 1), "views": views, "of": of})
    holes = {}
    for h in holds:
        mine = hold_spots[h.id]
        if not mine:
            continue
        A = np.array(mine)
        pan = panels[h.panel]
        got = []
        for idx, q, dm, views in _cluster(A[:, :3], A[:, 3], A[:, 4].astype(int), A[:, 5]):
            if views < VIEWS_LEAST:
                continue
            of = _could_see(pan.point(q[0] + h.at[0], q[1] + h.at[1], q[2]), None, usable)
            if views < SHARE_LEAST * of:
                continue
            ringed_in = len(set(A[idx][A[idx, 6] > 0, 4].astype(int).tolist()))      # photos that saw a bolt head's ring there
            bolt = dm >= BOLT_MM or ringed_in >= max(2, RING_VOTES * views)
            got.append({"p": [round(float(x), 4) for x in q], "d_mm": round(dm, 1), "views": views, "of": of, "ringed": ringed_in, "bolt": bolt})
        if got:
            holes[h.id] = got
    if log:
        log(f"gym: {len(tnuts)} T-nut(s) found in the walls' photos, and {sum(len(v) for v in holes.values())} hole(s) in "
            f"{len(holes)} of {len(holds)} hold(s) ({sum(1 for v in holes.values() for x in v if x['bolt'])} of them a bolt's)")
    return tnuts, holes


def _could_see(p, n, cams: list[dict]) -> int:
    """How many photos are near enough, and (n given) square enough on, to have found a T-nut-sized spot at p."""
    np = _np()
    k = 0
    for cam in cams:
        d = np.asarray(p, float) - cam["c"]
        far = float(np.linalg.norm(d))
        if far < 0.05 or cam["fx"] * TNUT_MM / 1000 / far < SPOT_PX_LEAST:
            continue
        if n is not None and -(d @ n) / far < math.cos(math.radians(SEEN_DEG)):
            continue
        x = cam["R"] @ d
        if x[2] <= 0.05:
            continue
        u, v = cam["fx"] * x[0] / x[2] + cam["cx"], cam["fy"] * x[1] / x[2] + cam["cy"]
        if 0 <= u < cam["w"] and 0 <= v < cam["h"]:
            k += 1
    return k


def in_model(holes: list[dict], hold, pan, matrix: list[float], metres_per_unit: float) -> list[dict]:
    """A hold's holes (find()'s, in its own frame on its panel) in its library model's coordinates (metres), by the
    matrix that takes the model's to the mesh's (holdlib.matrix())."""
    np = _np()
    M = np.asarray(matrix, float).reshape(4, 4).T
    back = np.linalg.inv(M)
    out = []
    for x in holes:
        w = pan.point(x["p"][0] + hold.at[0], x["p"][1] + hold.at[1], x["p"][2]) / metres_per_unit
        q = back @ np.r_[w, 1.0]
        out.append({**x, "p": [round(float(c), 4) for c in q[:3]]})
    return out


def merged(points: list[dict], same_m: float = 0.012, key: str = "p") -> list[dict]:
    """Points found in several captures (T-nuts in a section's frame, or holes in a library model's) as one each:
    those within same_m of each other averaged, weighted by the photos that found them; views added up."""
    np = _np()
    if not points:
        return []
    P = np.array([x[key] for x in points], float)
    w = np.array([max(1, x.get("views") or 1) for x in points], float)
    taken = np.zeros(len(P), bool)
    out = []
    for i in np.argsort(-w):
        if taken[i]:
            continue
        mine = np.flatnonzero(~taken & (np.linalg.norm(P - P[i], axis=1) < same_m))
        taken[mine] = True
        mid = (P[mine] * w[mine, None]).sum(0) / w[mine].sum()
        first = points[int(i)]
        out.append({**first, key: [round(float(c), 4) for c in mid], "views": int(w[mine].sum()), "captures": len(mine),
                    "d_mm": round(float(np.median([points[j].get("d_mm") or 0 for j in mine])), 1)})
    return out
