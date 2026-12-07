"""The faces of a mesh a stroke drawn in the viewer chooses, worked out here from the mesh's own faces, for a stroke drawn
on a simplified copy of it (a preview, or a phone's middle copy). A copy with every face can be too big for a browser
(The Crack V4's 25.7M faces), and a simplified one's faces don't stand for all of those they were made from, so the
viewer sends the stroke itself, with the view it was drawn in, in place of the faces it chose.

This chooses as the viewer's chooseFaces() (index.html) does on a copy with every face: for a cut, every face its line
crosses on the screen, at any depth, and which side of the line those near it are on; for an area, every face whose
middle is inside it, hidden ones to show or shown ones to hide, and when hiding, only those of the nearest surface
there unless what's behind is wanted too. Which surface is nearest is told by the copy's depth, as the viewer drew it:
the mesh's own faces' middles tell it worse (Johnny's 4M faces, Dec 6: 6% of the faces wrong either way, where the
copy's were 0.5%, as many surfaces lie a few percent behind others; the copy's error, for being simplified, mattered
less than that).

A stroke, as the viewer sends it (parse() reads it):
    points      [[x, y], ...]: the line, in CSS pixels of the view, from its top left
    width, height: the view's size, in the same pixels
    near        the camera's near plane, in the view's units
    matrix      16 numbers, column-major: the camera's projection and view times the world matrix of the GLB's scene
    depth       for an area hidden without what's behind: {x, y, w, h, data}, the copy's distance from the camera at
                each pixel of that part of the view (Infinity: nothing there), float32, row by row, gzipped, in base64
"""
from __future__ import annotations

import base64
import math
import zlib

CELL = 32               # the viewer's strokeGrid() cells, in pixels
CHUNK = 4_000_000       # faces worked on at once, to keep memory down on big meshes
MOST_POINTS = 50_000
MOST_PIXELS = 16384
NEAR_SHARE, NEAR_PLUS = 1.015, .003     # a face this little behind the nearest surface is on it (the viewer's)


def parse(raw) -> dict:
    """A stroke as the viewer sends it, checked, with numpy arrays.

    Raises:
        ValueError: it isn't one.
    """
    import numpy as np
    if not isinstance(raw, dict):
        raise ValueError("stroke: the line drawn, and the view")
    try:
        points = np.asarray(raw["points"], np.float64)
        W, H = int(raw["width"]), int(raw["height"])
        near = float(raw["near"])
        matrix = np.asarray(raw["matrix"], np.float64)
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError("stroke: points, width, height, near and matrix") from e
    if points.ndim != 2 or points.shape[1] != 2 or not 2 <= len(points) <= MOST_POINTS or not np.isfinite(points).all():
        raise ValueError(f"stroke: points, 2 to {MOST_POINTS} of [x, y]")
    if not (0 < W <= MOST_PIXELS and 0 < H <= MOST_PIXELS) or not math.isfinite(near) or near < 0:
        raise ValueError("stroke: the view's size, or its near plane, isn't one")
    if matrix.shape != (16,) or not np.isfinite(matrix).all():
        raise ValueError("stroke: matrix, 16 numbers")
    out = {"points": points, "width": W, "height": H, "near": near, "matrix": matrix.reshape(4, 4).T, "depth": None}
    d = raw.get("depth")
    if d:
        try:
            x, y, w, h = (int(d[k]) for k in ("x", "y", "w", "h"))
            data = zlib.decompressobj(wbits=31).decompress(base64.b64decode(d["data"], validate=True), 4 * W * H + 1)
        except (KeyError, TypeError, ValueError, zlib.error) as e:
            raise ValueError("stroke: depth, {x, y, w, h, data}") from e
        if not (0 <= x and 0 <= y and 0 < w and 0 < h and x + w <= W and y + h <= H) or len(data) != 4 * w * h:
            raise ValueError("stroke: depth doesn't fit the view")
        out["depth"] = (x, y, np.frombuffer(data, "<f4").reshape(h, w))
    return out


def node_matrices(j: dict) -> dict:
    """The world matrix (4x4, numpy) of each of a GLB's meshes, by its index: of the first node of its scene to use it."""
    import numpy as np
    out = {}
    nodes = j.get("nodes") or []

    def local(n: dict):
        if "matrix" in n:
            return np.asarray(n["matrix"], np.float64).reshape(4, 4).T
        x, y, z, w = n.get("rotation") or (0, 0, 0, 1)
        m = np.eye(4)
        m[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                              [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                              [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * np.asarray(n.get("scale") or (1, 1, 1))
        m[:3, 3] = n.get("translation") or (0, 0, 0)
        return m

    def walk(i: int, parent) -> None:
        m = parent @ local(nodes[i])
        if "mesh" in nodes[i]:
            out.setdefault(nodes[i]["mesh"], m)
        for c in nodes[i].get("children") or []:
            walk(c, m)
    scenes = j.get("scenes") or [{"nodes": list(range(len(nodes)))}]
    for i in scenes[j.get("scene", 0)].get("nodes") or []:
        walk(i, np.eye(4))
    return out


def project(j: dict, prims: list, P, stroke: dict):
    """Each vertex on the screen (X, Y, in pixels) and how far in front of the camera (Z), as the viewer has them.

    Args:
        prims: the GLB's primitives, as meshclean._primitives() gives them, in the order of P's vertices.
    """
    import numpy as np
    W, H, M = stroke["width"], stroke["height"], stroke["matrix"]
    X, Y, Z = (np.empty(len(P), np.float32) for _ in range(3))
    mats, start = node_matrices(j), 0
    for mi, _, p in prims:
        n = j["accessors"][p["attributes"]["POSITION"]]["count"]
        A = M @ mats.get(mi, np.eye(4))
        for s in range(start, start + n, CHUNK):
            e = min(start + n, s + CHUNK)
            Q = P[s:e].astype(np.float64)
            w = Q @ A[3, :3] + A[3, 3]
            Z[s:e] = w
            with np.errstate(divide="ignore", invalid="ignore"):
                X[s:e] = ((Q @ A[0, :3] + A[0, 3]) / w + 1) / 2 * W
                Y[s:e] = (1 - (Q @ A[1, :3] + A[1, 3]) / w) / 2 * H
        start += n
    return X, Y, Z


def area_mask(points, W: int, H: int):
    """The pixels inside a line drawn round an area, closed: each one's middle, by the non-zero rule (a canvas's fill)."""
    import numpy as np
    mask = np.zeros((H, W), bool)
    a, b = points, np.roll(points, -1, axis=0)
    y0, y1 = a[:, 1], b[:, 1]
    for r in range(max(0, int(math.floor(points[:, 1].min()))), min(H, int(math.ceil(points[:, 1].max())) + 1)):
        yc = r + .5
        up, down = (y0 <= yc) & (y1 > yc), (y1 <= yc) & (y0 > yc)
        e = up | down
        if not e.any():
            continue
        xs = a[e, 0] + (yc - y0[e]) / (y1[e] - y0[e]) * (b[e, 0] - a[e, 0])
        o = np.argsort(xs, kind="stable")
        xs, wind = xs[o], np.cumsum(np.where(up[e], 1, -1)[o])
        for k in np.flatnonzero(wind[:-1] != 0):
            lo, hi = max(0, int(math.ceil(xs[k] - .5))), min(W, int(math.ceil(xs[k + 1] - .5)))
            if hi > lo:
                mask[r, lo:hi] = True
    return mask


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _segs_cross(px, py, qx, qy, ax, ay, bx, by):
    return (((_orient(px, py, qx, qy, ax, ay) > 0) != (_orient(px, py, qx, qy, bx, by) > 0))
            & ((_orient(ax, ay, bx, by, px, py) > 0) != (_orient(ax, ay, bx, by, qx, qy) > 0)))


def _in_triangle(px, py, ax, ay, bx, by, cx, cy):
    d1, d2, d3 = _orient(ax, ay, bx, by, px, py), _orient(bx, by, cx, cy, px, py), _orient(cx, cy, ax, ay, px, py)
    return ~(((d1 < 0) | (d2 < 0) | (d3 < 0)) & ((d1 > 0) | (d2 > 0) | (d3 > 0)))


class _Line:
    """A cut's line, by the screen's cells it passes through (as the viewer's strokeGrid())."""

    def __init__(self, points, W: int, H: int):
        import numpy as np
        self.segs = np.hstack([points[:-1], points[1:]])
        self.gw, self.gh = int(math.ceil(W / CELL)) + 1, int(math.ceil(H / CELL)) + 1
        self.cells = set()
        for px, py, qx, qy in self.segs:
            for cx in range(int(math.floor(min(px, qx) / CELL)), int(math.floor(max(px, qx) / CELL)) + 1):
                for cy in range(int(math.floor(min(py, qy) / CELL)), int(math.floor(max(py, qy) / CELL)) + 1):
                    self.cells.add((cx, cy))
        self.away = np.full((self.gh, self.gw), 255, np.int32)    # how many cells away the line is, up to 8
        for cx, cy in self.cells:
            xs, ys = slice(max(0, cx - 8), min(self.gw, cx + 9)), slice(max(0, cy - 8), min(self.gh, cy + 9))
            if xs.start < xs.stop and ys.start < ys.stop:
                gx, gy = np.meshgrid(np.arange(xs.start, xs.stop), np.arange(ys.start, ys.stop))
                self.away[ys, xs] = np.minimum(self.away[ys, xs], np.maximum(abs(gx - cx), abs(gy - cy)))
        cs = np.array(sorted(self.cells))       # the cells as a grid, summed, to tell quickly which faces' boxes meet one
        self.c0 = cs.min(axis=0)
        grid = np.zeros(tuple(cs.max(axis=0) - self.c0 + 1)[::-1], np.int32)
        grid[cs[:, 1] - self.c0[1], cs[:, 0] - self.c0[0]] = 1
        self.sum = np.pad(grid.cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    def near(self, x0, y0, x1, y1):
        """Which boxes (on the screen) are in a cell the line passes through."""
        import numpy as np
        gh, gw = self.sum.shape[0] - 1, self.sum.shape[1] - 1
        gx0 = np.clip(np.floor(x0 / CELL) - self.c0[0], 0, gw).astype(np.int64)
        gx1 = np.clip(np.floor(x1 / CELL) - self.c0[0] + 1, 0, gw).astype(np.int64)
        gy0 = np.clip(np.floor(y0 / CELL) - self.c0[1], 0, gh).astype(np.int64)
        gy1 = np.clip(np.floor(y1 / CELL) - self.c0[1] + 1, 0, gh).astype(np.int64)
        s = self.sum
        return (gx1 > gx0) & (gy1 > gy0) & (s[gy1, gx1] - s[gy0, gx1] - s[gy1, gx0] + s[gy0, gx0] > 0)

    def crossed(self, ax, ay, bx, by, cx, cy):
        """Which faces (on the screen) the line meets (the viewer's crossed())."""
        import numpy as np
        x0, x1 = np.minimum(np.minimum(ax, bx), cx), np.maximum(np.maximum(ax, bx), cx)
        y0, y1 = np.minimum(np.minimum(ay, by), cy), np.maximum(np.maximum(ay, by), cy)
        out = np.zeros(len(ax), bool)
        cand = np.flatnonzero((x1 - x0 <= 1e5) & (y1 - y0 <= 1e5) & self.near(x0, y0, x1, y1))
        if not len(cand):
            return out
        ax, ay, bx, by, cx, cy = (v[cand].astype(np.float64) for v in (ax, ay, bx, by, cx, cy))
        x0, x1, y0, y1 = x0[cand], x1[cand], y0[cand], y1[cand]
        hit = np.zeros(len(cand), bool)
        for px, py, qx, qy in self.segs:
            k = np.flatnonzero(~hit & (max(px, qx) >= x0) & (min(px, qx) <= x1) & (max(py, qy) >= y0) & (min(py, qy) <= y1))
            if not len(k):
                continue
            a = (ax[k], ay[k], bx[k], by[k], cx[k], cy[k])
            hit[k] = (_in_triangle(px, py, *a) | _in_triangle(qx, qy, *a) | _segs_cross(px, py, qx, qy, a[0], a[1], a[2], a[3])
                      | _segs_cross(px, py, qx, qy, a[2], a[3], a[4], a[5]) | _segs_cross(px, py, qx, qy, a[4], a[5], a[0], a[1]))
        out[cand] = hit
        return out

    def side(self, ax, ay, bx, by, cx, cy):
        """Which side of the line each face's middle is on, for faces near it (the viewer's sideOf()): 1 left, -1 right,
        0 too far to say."""
        import numpy as np
        out = np.zeros(len(ax), np.int8)
        mx, my = (ax + bx + cx) / 3, (ay + by + cy) / 3
        with np.errstate(invalid="ignore"):
            gx, gy = np.floor(mx / CELL), np.floor(my / CELL)
            ok = (gx >= 0) & (gy >= 0) & (gx < self.gw) & (gy < self.gh)
        i = np.flatnonzero(ok)
        away = self.away[gy[i].astype(np.int64), gx[i].astype(np.int64)]
        size = np.maximum(np.maximum(np.maximum(ax[i], bx[i]), cx[i]) - np.minimum(np.minimum(ax[i], bx[i]), cx[i]),
                          np.maximum(np.maximum(ay[i], by[i]), cy[i]) - np.minimum(np.minimum(ay[i], by[i]), cy[i]))
        reach = np.minimum(200, 8 + 3 * size.astype(np.float64))
        keep = (away <= 7) & ((away - 1) * CELL <= reach)
        i, reach = i[keep], reach[keep]
        if not len(i):
            return out
        mx, my = mx[i].astype(np.float64), my[i].astype(np.float64)
        best, k, end = np.full(len(i), np.inf), np.full(len(i), -1), np.zeros(len(i), np.int64)
        for s, (px, py, qx, qy) in enumerate(self.segs):
            dx, dy = qx - px, qy - py
            L = dx * dx + dy * dy
            t = np.clip(((mx - px) * dx + (my - py) * dy) / L, 0, 1) if L else np.zeros(len(i))
            d = np.hypot(px + t * dx - mx, py + t * dy - my)
            better = d < best
            best[better], k[better], end[better] = d[better], s, np.where(t[better] == 0, -1, np.where(t[better] == 1, 1, 0))
        got = (k >= 0) & (best <= reach)
        i, mx, my, k, end = i[got], mx[got], my[got], k[got], end[got]
        S = self.segs

        def side_of(seg):     # y down: < 0 is left
            return np.where(_orient(S[seg, 0], S[seg, 1], S[seg, 2], S[seg, 3], mx, my) < 0, 1, -1)
        j = k + end
        bend = (end != 0) & (j >= 0) & (j < len(S))
        res = side_of(k)
        i0, i1 = np.where(end < 0, j, k), np.where(end < 0, k, j)
        i0, i1 = np.clip(i0, 0, len(S) - 1), np.clip(i1, 0, len(S) - 1)
        left_turn = _orient(S[i0, 0], S[i0, 1], S[i1, 0], S[i1, 1], S[i1, 2], S[i1, 3]) < 0
        s0, s1 = side_of(i0), side_of(i1)
        turned = np.where(left_turn, np.where((s0 > 0) & (s1 > 0), 1, -1), np.where((s0 < 0) & (s1 < 0), -1, 1))
        out[i] = np.where(bend, turned, res)
        return out


def _nearest(depth):
    """Each pixel's nearest of it and those around it (the viewer's nearestAt())."""
    import numpy as np
    p = np.pad(depth, 1, constant_values=np.inf)
    h, w = depth.shape
    return np.min([p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)], axis=0)


def choose(j: dict, prims: list, P, F, labels, hidden: set, op: str, stroke: dict, behind: bool = False):
    """The faces a stroke chooses (see the top of this file), as a bool for each of the mesh's faces, and for a cut, the
    side of its line each face near it is on (int8: 1 left, -1 right, 0 neither), else None.

    Args:
        prims: the GLB's primitives (meshclean._primitives()). P, F: its positions and faces (meshclean._geometry()).
        labels: each face's piece. hidden: the pieces hidden. behind: when hiding, take what's behind the nearest surface too.
    """
    import numpy as np
    W, H, near = stroke["width"], stroke["height"], stroke["near"]
    X, Y, Z = project(j, prims, P, stroke)
    n = len(F)
    chosen = np.zeros(n, bool)
    side = np.zeros(n, np.int8) if op == "cut" else None
    line = _Line(stroke["points"], W, H) if op == "cut" else None
    mask = None if op == "cut" else area_mask(stroke["points"], W, H)
    is_hidden = np.zeros(int(labels.max()) + 1 if len(labels) else 1, bool)
    is_hidden[[h for h in hidden if h < len(is_hidden)]] = True

    def faces(s: int, e: int):
        f = F[s:e]
        z = Z[f]
        ok = (z > near).all(axis=1)
        return f, ok, z

    def middles(f, ok, z):
        """Of the faces wanted, each one's pixel (flat index) and distance, where it's in the area."""
        x, y = X[f].mean(axis=1, dtype=np.float64), Y[f].mean(axis=1, dtype=np.float64)
        with np.errstate(invalid="ignore"):
            px, py = np.floor(x), np.floor(y)
            on = ok & (px >= 0) & (py >= 0) & (px < W) & (py < H)
        i = np.flatnonzero(on)
        pix = py[i].astype(np.int64) * W + px[i].astype(np.int64)
        inside = mask.ravel()[pix]
        return i[inside], pix[inside], z[i[inside]].mean(axis=1, dtype=np.float64)

    if op == "hide" and not behind:     # the nearest shown surface at each pixel, as the copy has it
        if stroke["depth"] is None:
            raise ValueError("stroke: depth, to hide only the nearest surface")
        x0, y0, copy = stroke["depth"]
        nearest = np.full((H, W), np.inf)
        nearest[y0:y0 + copy.shape[0], x0:x0 + copy.shape[1]] = _nearest(copy.astype(np.float64))
        limit = (nearest * NEAR_SHARE + NEAR_PLUS).ravel()
    for s in range(0, n, CHUNK):
        e = min(n, s + CHUNK)
        f, ok, z = faces(s, e)
        if op == "cut":
            k = np.flatnonzero(ok)
            fx, fy = X[f[k]], Y[f[k]]
            args = (fx[:, 0], fy[:, 0], fx[:, 1], fy[:, 1], fx[:, 2], fy[:, 2])
            chosen[s + k] = line.crossed(*args)
            side[s + k] = line.side(*args)
            continue
        ok &= is_hidden[labels[s:e]] == (op == "show")
        i, pix, d = middles(f, ok, z)
        if op == "hide" and not behind:
            i = i[d <= limit[pix]]
        chosen[s + i] = True
    return chosen, side
