"""Finding things in the one photo a drone flight is planned from: the rock face's outline, and climbing "topo" lines
already drawn over it (as in guidebooks and on Mountain Project), so that nobody has to draw them again.

  face(photo, models)   the rock's outline, from the same segmenter the skyline check uses (skyline.Segmenter: ADE20K
                        classes on a 512 x 512 grid). The biggest patch of rock-like classes, its holes filled (a climber
                        on the wall is still wall), walked round its edge and thinned to a few dozen corners. Where
                        the rock runs off the photo the outline lies exactly on that edge (0 or 1), which is how the
                        planner knows the rock goes on.
  lines(photo)          coloured lines drawn over the photo, best first. A drawn line is unlike rock in four ways at
                        once: strongly coloured, thin, of one width and one colour, and long. Anything missing one of
                        them is left out; a missed line costs a tap (trace()), a rope taken for one costs a wrong plan.
  trace(photo, at)      the drawn line under a tap, of any colour: whatever is the tapped stroke's colour, unlike the
                        rock around it, and thin, followed from the tap across dashes' gaps.

All three work on a reduced copy (WORK pixels the long way), with numpy and Pillow only. A stroke is found as a patch
of its colour's pixels, walked end to end (breadth first, twice) and centred; where another stroke branches off or
crosses, both are cut there, and then ends that face each other across a short gap (a dash's gap, a crossing, a number
drawn over the line) are joined, straightest first. Points come out as fractions of the photo, from the line's lower
end to its upper, about SIMPLIFY of the photo's height from the stroke's middle at most.
"""
from __future__ import annotations

import math
from pathlib import Path

WORK = 1100             # pixels the long way of the copy that lines are looked for in (a 4000 px photo's 10 px line: 3)
MOST_LINES = 8          # lines() gives this many at most
NEAR = 0.015            # trace(): a tap this share of the photo's longer side from a stroke still means that stroke
SIMPLIFY = 0.003        # a line's points keep within this share of the photo's height of the stroke's middle
THICK = 0.008           # half the widest stroke followed, as a share of the copy's longer side; wider patches aren't lines
CHROMA = 80             # lines(): a drawn colour's brightest channel is this far (of 255) above its dullest, at least
SATURATION = 0.45       # ... and this share of the brightest
UNLIKE = 50             # lines(): a stroke's colour is at least this far (RGB) from the rock around it
UNLIKE_TAP = 35         # trace(): the same, for the stroke a tap is on (white on pale limestone is not far)
STANDS_OUT = 2.5        # trace(): ... and this many times further than the rock's own texture is from itself nearby
EVEN_TAP = 0.33         # trace(): a traced line's width varies by less than this share (it may be any colour, so stricter)
SMOOTH = 3.5            # a line's straight stretches are this many of its widths long on average (rock's marks wander)
LONG_TAP = 0.04         # trace(): and it's at least this share of the photo's height long
HUE_HALF = 20           # degrees of hue each way that count as one drawn colour
LONG = 0.12             # lines(): a line is at least this share of the photo's height long
INK = 0.3               # ... and drawn (not gap) over at least this share of its length
EVEN = 0.35             # ... and its width varies by less than this share of itself (foliage and lichen don't)
ONE_COLOUR = 25         # ... and its parts' colours are within this (RGB) of each other
THINNEST = 1.8          # ... and it's this many pixels of the copy wide at least (a far-off rope is thinner)
REACH = 0.04            # ends are joined across gaps up to this share of the copy's diagonal
STRAIGHT = 35.0         # degrees a join may turn from the way each end points
MOST_PIECES = 2500      # patches looked at, biggest first (a photo full of specks is not full of lines)
MOST_INK = 0.06         # lines(): a colour over more than this share of the photo is texture, not drawing

ROCK = {34, 16, 68, 0, 13, 46, 94}     # ADE20K (0-based): rock, mountain, hill, wall, earth, sand, land: what cliffs come out as
ON_ROCK = {12}                          # person: a climber or belayer in front of the rock doesn't end it
GRID = 256              # face(): cells each way the outline is walked on
LEAST_ROCK = 0.08       # face(): the main patch of rock covers at least this share of the photo, or there's no face
MOST_CORNERS = 40       # face(): the outline has this many points at most


# ------------------------------------------------------------------------------------------------------------ the photo
def _open(photo: Path, side: int):
    """The photo as shown (turned by its EXIF), no more than `side` pixels the long way, as an RGB image."""
    from PIL import Image, ImageOps
    im = Image.open(photo)
    try:
        im.draft("RGB", (side, side))       # a JPEG is read at a half, quarter or eighth: most of the time saved
    except Exception:
        pass
    im = ImageOps.exif_transpose(im).convert("RGB")
    k = side / max(im.size)
    if k < 1:
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BILINEAR)
    return im


def _around(im, widest: int):
    """The photo with everything narrower than about `widest` pixels taken out: what the rock around a stroke looks like."""
    from PIL import Image, ImageFilter
    k = max(1, round(widest / 3))
    small = im.resize((max(1, im.width // k), max(1, im.height // k)), Image.BOX).filter(ImageFilter.MedianFilter(7))
    return small.resize(im.size, Image.BILINEAR)


def _boxed(a, r: int):
    """The sum of `a` over the (2r + 1) square round each pixel (zeros beyond the edge)."""
    import numpy as np
    h, w = a.shape
    c = np.zeros((h + 2 * r + 1, w + 2 * r + 1), np.int32)
    c[r + 1:r + 1 + h, r + 1:r + 1 + w] = a
    c = c.cumsum(0).cumsum(1)
    k = 2 * r + 1
    return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]


def _thin(mask, r: int):
    """`mask` without its patches wider than about 2r: strokes stay, jackets and sky go."""
    solid = _boxed(mask, r) == (2 * r + 1) ** 2         # middles of whatever a (2r + 1) square fits in
    return mask & (_boxed(solid, r + 1) == 0)


# ---------------------------------------------------------------------------------------------------------- patches
def _label(mask, diagonal: bool = True):
    """Connected patches of a mask: (labels, count), 0 where the mask is off. Row by row over runs of pixels, so
    plain Python keeps up; `diagonal` joins pixels that only touch at a corner."""
    import numpy as np
    h, w = mask.shape
    pad = np.zeros((h, w + 2), np.int8)
    pad[:, 1:-1] = mask
    d = np.diff(pad, axis=1)
    rs, cs = np.nonzero(d == 1)
    ce = np.nonzero(d == -1)[1]
    n = len(rs)
    if not n:
        return np.zeros((h, w), np.int32), 0
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = np.searchsorted(rs, np.arange(h + 1)).tolist()
    a, b, k = cs.tolist(), ce.tolist(), 1 if diagonal else 0
    for y in range(1, h):
        i, i1, j, j1 = first[y - 1], first[y], first[y], first[y + 1]
        while i < i1 and j < j1:
            if a[i] < b[j] + k and a[j] < b[i] + k:
                p, q = find(i), find(j)
                if p != q:
                    parent[q] = p
            if b[i] < b[j]:
                i += 1
            else:
                j += 1
    roots = np.array([find(i) for i in range(n)])
    uniq, ids = np.unique(roots, return_inverse=True)
    ids = ids.astype(np.int64) + 1
    delta = np.zeros(h * (w + 1) + 1, np.int64)
    np.add.at(delta, rs * (w + 1) + cs, ids)
    np.add.at(delta, rs * (w + 1) + ce, -ids)
    lab = np.cumsum(delta)[:-1].reshape(h, w + 1)[:, :w].astype(np.int32)
    return lab, len(uniq)


def _patches(mask, most: int = MOST_PIECES, diagonal: bool = True) -> list:
    """The mask's patches as (ys, xs) pixel arrays, biggest first, `most` of them at most."""
    import numpy as np
    lab, n = _label(mask, diagonal)
    if not n:
        return []
    flat = np.flatnonzero(lab)
    ids = lab.ravel()[flat]
    order = np.argsort(ids, kind="stable")
    flat, counts = flat[order], np.bincount(ids)[1:]
    ends = np.cumsum(counts)
    w = mask.shape[1]
    out = []
    for i in np.argsort(-counts)[:most]:
        f = flat[ends[i] - counts[i]:ends[i]]
        out.append((f // w, f % w))
    return out


def _sweep(inside: bytearray, w: int, starts: list[int]):
    """Breadth first over a patch from `starts`: (pixels in the order reached, each one's steps from the start, which
    start it was reached from, the pixel it was reached by)."""
    dist, root, prev = [-1] * len(inside), [0] * len(inside), [0] * len(inside)
    for i, s in enumerate(starts):
        dist[s], root[s], prev[s] = 0, i, s
    q, head = list(starts), 0
    steps = (-1, 1, -w, w, -w - 1, -w + 1, w - 1, w + 1)
    while head < len(q):
        p = q[head]
        head += 1
        d = dist[p] + 1
        for o in steps:
            n = p + o
            if inside[n] and dist[n] < 0:
                dist[n], root[n], prev[n] = d, root[p], p
                q.append(n)
    return q, dist, root, prev


def _strokes(ys, xs, widest: int, out: list, depth: int = 0) -> None:
    """One patch as strokes, added to `out`: each {"pts": its middle from end to end (x, y), "w": width, "ws": widths
    along it, "n": pixels, "dot": True for a blob too small to point anywhere}. A patch that branches (lines crossing,
    an arrowhead) is cut where it does, and each branch is a stroke of its own."""
    import numpy as np
    n = len(ys)
    if n < 3:
        return
    y0, x0 = int(ys.min()), int(xs.min())
    h, w = int(ys.max()) - y0 + 3, int(xs.max()) - x0 + 3
    if max(h, w) - 2 <= 4 or n <= 8:
        out.append({"pts": np.array([[xs.mean(), ys.mean()]]), "w": math.sqrt(n), "ws": [math.sqrt(n)], "n": n, "dot": True})
        return
    grid = np.zeros((h, w), np.uint8)
    grid[ys - y0 + 1, xs - x0 + 1] = 1
    inside = bytearray(grid.tobytes())
    one = int((ys[0] - y0 + 1) * w + xs[0] - x0 + 1)
    far = _sweep(inside, w, [one])[0][-1]
    q, _, _, prev = _sweep(inside, w, [far])
    path = [q[-1]]
    while path[-1] != far:
        path.append(prev[path[-1]])
    q, dist, root, _ = _sweep(inside, w, path)
    q = np.array(q)
    dq, rq = np.array(dist)[q], np.array(root)[q]
    width = min(n / len(path), 2.0 * widest)
    lim = int(math.ceil(width)) + 1
    cuts = []
    off = dq > lim
    if depth < 6 and int(off.sum()) >= max(8, 3 * lim):
        rest = np.zeros((h, w), bool)
        rest.ravel()[q[off]] = True
        for bys, bxs in _patches(rest, 12):
            f = bys * w + bxs
            bd = np.array(dist)[f]
            if len(f) < max(8, 3 * lim) or bd.max() < 2 * lim + 2:
                continue                    # a bump or an arrowhead's barb, not another stroke
            cuts.append(root[int(f[int(bd.argmin())])])
            # the branch with its foot, so that it reaches the stroke it leaves
            _strokes(bys + y0 - 1, bxs + x0 - 1, widest, out, depth + 1)
    main = ~off
    qy, qx, rq = (q // w)[main] + y0 - 1, (q % w)[main] + x0 - 1, rq[main]
    bounds, at = [], 0
    for c in sorted(cuts):
        bounds.append((at, c - lim))
        at = c + lim + 1
    bounds.append((at, len(path)))
    step = 2
    for i0, i1 in bounds:
        if i1 - i0 < 2:
            continue
        sel = (rq >= i0) & (rq < i1)
        if int(sel.sum()) < 3:
            continue
        b = (rq[sel] - i0) // step
        cnt = np.bincount(b).astype(float)
        ok = cnt > 0
        cx, cy = np.bincount(b, qx[sel])[ok] / cnt[ok], np.bincount(b, qy[sel])[ok] / cnt[ok]
        pts = np.stack([cx, cy], 1)
        if len(pts) > 4:                    # steadied: a path along a stroke's edge leaves its bins a little skewed
            sm = pts.copy()
            sm[1:-1] = (pts[:-2] + pts[1:-1] + pts[2:]) / 3
            pts = sm
        seg = np.hypot(*np.diff(pts, axis=0).T) if len(pts) > 1 else np.zeros(0)
        length = float(seg.sum())
        area = int(sel.sum())
        if len(pts) < 3 or length < 3:
            out.append({"pts": np.array([[qx[sel].mean(), qy[sel].mean()]]), "w": math.sqrt(area), "ws": [math.sqrt(area)],
                        "n": area, "dot": True})
            continue
        wide = area / (length + area / max(length, 1.0))        # the ends are round: about a width longer than its middle
        k = max(1, len(cnt) // 12)                              # widths over a dozen stretches, the ends left out
        m = (len(cnt) // k) * k
        ws = (cnt[:m].reshape(-1, k).sum(1) / (k * step))[1:-1].tolist() if m >= 4 * k else [wide]
        out.append({"pts": pts, "w": wide, "ws": ws or [wide], "n": area, "dot": False, "len": length})


def _pieces(mask, rgb, widest: int, most: int = MOST_PIECES) -> list:
    """Every stroke in a mask (see _strokes), each with its colour."""
    import numpy as np
    out: list = []
    for ys, xs in _patches(mask, most):
        k = len(out)
        _strokes(ys, xs, widest, out)
        col = rgb[ys, xs].mean(0)
        for p in out[k:]:
            p["col"] = col
    for p in out:
        p.setdefault("len", 0.0)
        p["w"] = float(p["w"])
        if "col" not in p:
            p["col"] = np.zeros(3)
    return out


# ------------------------------------------------------------------------------------------------------------- joins
def _heading(pts, end: int, span: float):
    """The way a stroke points out of one end (0: its first point, 1: its last), over its last `span` pixels."""
    import numpy as np
    p = pts if end else pts[::-1]
    tip = p[-1]
    d = np.hypot(*(p - tip).T)
    back = p[int(np.argmax(d >= span))] if (d >= span).any() else p[0]
    v = tip - back
    n = float(np.hypot(*v))
    return v / n if n > 1e-6 else None


def _angle(u, v) -> float:
    """Degrees between two unit vectors (0 when either isn't known)."""
    if u is None or v is None:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, float(u[0] * v[0] + u[1] * v[1])))))


def _chains(pieces: list, reach: float) -> list:
    """Strokes joined end to end into lines: each a list of (piece index, reversed?). Ends are joined when they face each
    other across a gap no longer than a few of the shorter stroke's lengths (and `reach` at most), alike in width, the
    straightest and nearest first; each end once."""
    import numpy as np
    n = len(pieces)
    if not n:
        return []
    tips = np.array([p["pts"][0] for p in pieces] + [p["pts"][-1] for p in pieces])      # end e of piece i: i + e * n
    heads: list = []
    for e in (0, 1):
        for p in pieces:
            heads.append(None if p["dot"] else _heading(p["pts"], e, max(6.0, 4 * p["w"])))
    cand = []
    block = 400
    for s in range(0, 2 * n, block):
        d = np.hypot(tips[s:s + block, None, 0] - tips[None, :, 0], tips[s:s + block, None, 1] - tips[None, :, 1])
        ii, jj = np.nonzero(d <= reach)
        for i, j in zip((ii + s).tolist(), jj.tolist()):
            a, b = i % n, j % n
            if a >= b:
                continue
            A, B, gap = pieces[a], pieces[b], float(d[i - s, j])
            w = max(A["w"], B["w"])
            if w > 2.3 * min(A["w"], B["w"]) + 1 or float(np.abs(A["col"] - B["col"]).max()) > ONE_COLOUR * 1.5:
                continue
            short = min(max(A["len"], 2 * A["w"]), max(B["len"], 2 * B["w"]))
            if gap > max(3 * w, 2.5 * short + 2 * w):
                continue
            g = (tips[j] - tips[i]) / gap if gap > 1e-6 else None
            turn = STRAIGHT * (1.7 if gap <= 2.5 * w else 1.0)
            ta, tb = _angle(heads[i], g), _angle(heads[j], None if g is None else -g)
            if ta > turn or tb > turn:
                continue
            if heads[i] is not None and heads[j] is not None and _angle(heads[i], -heads[j]) > 1.5 * STRAIGHT:
                continue
            cand.append((gap * (1 + (ta + tb) / 30.0) + 0.02 * abs(A["w"] - B["w"]), i, j))
    cand.sort()
    link: dict[int, int] = {}
    group = list(range(n))

    def find(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for _, i, j in cand:
        if i in link or j in link or find(i % n) == find(j % n):
            continue
        g = tips[j] - tips[i]
        gn = float(np.hypot(*g))
        g = g / gn if gn > 1e-6 else None
        # a dot points nowhere until it's joined once; then it goes on the way it was reached
        if _angle(heads[i], g) > STRAIGHT * 1.7 or _angle(heads[j], None if g is None else -g) > STRAIGHT * 1.7:
            continue
        link[i], link[j] = j, i
        group[find(i % n)] = find(j % n)
        for e, v in ((i, g), (j, None if g is None else -g)):
            if pieces[e % n]["dot"] and v is not None:
                heads[(e + n) % (2 * n)] = -v       # its other end: straight on
    chains, seen = [], set()
    for a in range(n):
        if a in seen:
            continue
        # walk back to a free end, then forward
        e, piece = 0, a
        for _ in range(n + 1):
            if piece + e * n not in link:
                break
            o = link[piece + e * n]
            piece, e = o % n, 1 - o // n            # arrive at one end, leave by the other
        chain, e = [], 1 - e
        for _ in range(n + 1):                      # leave by end e: reversed when that's the first point
            seen.add(piece)
            chain.append((piece, e == 0))
            if piece + e * n not in link:
                break
            o = link[piece + e * n]
            piece, e = o % n, 1 - o // n
        chains.append(chain)
    return chains


def _line(pieces: list, chain: list) -> dict:
    """A chain as one line, in the copy's pixels: its points, and what it takes to judge it."""
    import numpy as np
    pts = np.concatenate([pieces[i]["pts"][::-1] if rev else pieces[i]["pts"] for i, rev in chain])
    length = float(np.hypot(*np.diff(pts, axis=0).T).sum()) if len(pts) > 1 else 0.0
    ink = sum(max(pieces[i]["len"], pieces[i]["w"]) for i, _ in chain)
    ws = np.array([w for i, _ in chain for w in pieces[i]["ws"]])
    wt = np.array([pieces[i]["n"] for i, _ in chain], float)
    cols = np.array([pieces[i]["col"] for i, _ in chain])
    col = (cols * wt[:, None]).sum(0) / wt.sum()
    med = float(np.median(ws))
    return {"pts": pts, "len": length, "ink": ink / max(length, 1.0), "w": med,
            "uneven": float(np.mean(np.abs(ws - med))) / max(med, 0.5) if len(ws) > 2 else 0.0,
            "spread": float(np.sqrt((((cols - col) ** 2).sum(1) * wt).sum() / wt.sum())), "col": col, "parts": len(chain)}


def _fewer(pts, eps: float):
    """A polyline's points that matter, none of the others further than `eps` from it (Ramer, Douglas and Peucker)."""
    import numpy as np
    pts = np.asarray(pts, float)
    keep = np.zeros(len(pts), bool)
    keep[0] = keep[-1] = True
    todo = [(0, len(pts) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        v = pts[b] - pts[a]
        rel = pts[a + 1:b] - pts[a]
        n = float(np.hypot(*v))
        d = np.abs(rel[:, 0] * v[1] - rel[:, 1] * v[0]) / n if n > 1e-9 else np.hypot(rel[:, 0], rel[:, 1])
        k = int(d.argmax())
        if d[k] > eps:
            keep[a + 1 + k] = True
            todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return pts[keep]


def _wanders(line: dict) -> bool:
    """Whether a line turns as often as a mark in the rock or a branch does, not in the long strokes a hand draws."""
    return line["len"] < SMOOTH * line["w"] * (len(_fewer(line["pts"], max(1.5, 0.5 * line["w"]))) - 1)


def _given(line: dict, size) -> dict:
    """A line as it's handed back: fractions of the photo from its lower end to its upper, and its colour."""
    w, h = size
    pts = line["pts"]
    if pts[0][1] < pts[-1][1]:
        pts = pts[::-1]
    pts = _fewer(pts, max(0.75, SIMPLIFY * h))
    r, g, b = (int(min(255, max(0, round(float(c))))) for c in line["col"])
    return {"pts": [[round(min(1.0, max(0.0, (float(x) + 0.5) / w)), 5), round(min(1.0, max(0.0, (float(y) + 0.5) / h)), 5)]
                    for x, y in pts],
            "colour": f"#{r:02x}{g:02x}{b:02x}"}


# --------------------------------------------------------------------------------------------------------------- lines
def lines(photo: Path) -> list[dict]:
    """Coloured lines drawn over a photo: [{"pts": [[x, y], ...], "colour": "#rrggbb"}], best (longest, evenest) first,
    MOST_LINES at most. White, black and grey lines aren't looked for (cracks, veins and snow are those): trace() them."""
    import numpy as np
    im = _open(photo, WORK)
    rgb = np.asarray(im, np.float32)
    h, w = rgb.shape[:2]
    r = max(3, round(THICK * max(h, w)))
    hi, lo = rgb.max(2), rgb.min(2)
    chroma = hi - lo
    cand = (chroma >= CHROMA) & (chroma >= SATURATION * hi)
    if not cand.any():
        return []
    cand &= np.sqrt(((rgb - np.asarray(_around(im, 2 * r), np.float32)) ** 2).sum(2)) >= UNLIKE
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    hue = np.degrees(np.arctan2(math.sqrt(3) * (G - B), 2 * R - G - B)) % 360
    hist = np.bincount((hue[cand] // 10).astype(int), minlength=36)[:36].astype(float)
    smooth = hist + 0.5 * (np.roll(hist, 1) + np.roll(hist, -1))
    peaks = []
    for k in np.argsort(-smooth):
        if smooth[k] < max(40.0, 1e-4 * h * w):
            break
        if all(min(abs(k - p), 36 - abs(k - p)) >= 4 for p in peaks):
            peaks.append(int(k))
    found = []
    for k in peaks[:6]:
        mid = (np.arctan2((np.sin(np.radians(hue)) * cand)[np.abs((hue - k * 10 - 5 + 180) % 360 - 180) <= 15].sum(),
                          (np.cos(np.radians(hue)) * cand)[np.abs((hue - k * 10 - 5 + 180) % 360 - 180) <= 15].sum()))
        mask = _thin(cand & (np.abs((hue - math.degrees(mid) + 180) % 360 - 180) <= HUE_HALF), r)
        if not mask.any() or mask.mean() > MOST_INK:
            continue
        pieces = _pieces(mask, rgb, r)
        for chain in _chains(pieces, REACH * math.hypot(h, w)):
            ln = _line(pieces, chain)
            if (ln["len"] >= LONG * h and ln["ink"] >= INK and ln["w"] >= THINNEST and ln["uneven"] <= EVEN
                    and ln["spread"] <= ONE_COLOUR and not _wanders(ln)):
                ln["score"] = ln["len"] * (1.2 - ln["uneven"]) * min(1.0, 0.4 + ln["ink"])
                found.append(ln)
    found.sort(key=lambda ln: -ln["score"])
    return [_given(ln, (w, h)) for ln in found[:MOST_LINES]]


def trace(photo: Path, at) -> dict:
    """The drawn line under a tap (or within NEAR of it): {"line": {"pts", "colour"} | None, "note": why not}. Any
    colour: the stroke's is read at the tap, and only pixels nearer that colour than the rock around them are followed."""
    import numpy as np
    im = _open(photo, WORK)
    rgb = np.asarray(im, np.float32)
    h, w = rgb.shape[:2]
    r = max(3, round(THICK * max(h, w)))
    around = np.asarray(_around(im, 2 * r), np.float32)
    try:
        tx, ty = float(at[0]) * w - 0.5, float(at[1]) * h - 0.5
    except (TypeError, ValueError, IndexError):
        return {"line": None, "note": "no place given"}
    if not (-1 <= tx <= w and -1 <= ty <= h):
        return {"line": None, "note": "that's outside the photo"}
    rad = max(4, round(NEAR * max(h, w)))
    x0, x1, y0, y1 = max(0, int(tx) - rad), min(w, int(tx) + rad + 1), max(0, int(ty) - rad), min(h, int(ty) + rad + 1)
    if x0 >= x1 or y0 >= y1:
        return {"line": None, "note": "that's outside the photo"}
    yy, xx = np.mgrid[y0:y1, x0:x1]
    far = np.hypot(xx - tx, yy - ty)
    unlike = np.sqrt(((rgb[y0:y1, x0:x1] - around[y0:y1, x0:x1]) ** 2).sum(2))
    worth = np.where(far <= rad, unlike * (1 - 0.5 * far / rad), 0)
    k = int(worth.argmax())
    sy, sx = y0 + k // (x1 - x0), x0 + k % (x1 - x0)
    big = 6 * rad
    usual = np.sqrt(((rgb[max(0, sy - big):sy + big:3, max(0, sx - big):sx + big:3]
                      - around[max(0, sy - big):sy + big:3, max(0, sx - big):sx + big:3]) ** 2).sum(2))
    if unlike.ravel()[k] < max(UNLIKE_TAP, STANDS_OUT * float(np.median(usual))):
        return {"line": None, "note": "no drawn line there: nothing stands out from the rock"}
    win = rgb[max(0, sy - 2):sy + 3, max(0, sx - 2):sx + 3].reshape(-1, 3)
    col = np.median(win[np.sqrt(((win - rgb[sy, sx]) ** 2).sum(1)) < 40], axis=0)
    apart = float(np.sqrt(((col - around[sy, sx]) ** 2).sum()))
    to_col = np.sqrt(((rgb - col) ** 2).sum(2))
    mask = (to_col < min(70.0, max(25.0, 0.45 * apart))) & (to_col < 0.8 * np.sqrt(((rgb - around) ** 2).sum(2)))
    mask = _thin(mask, r)
    if not mask[max(0, sy - 2):sy + 3, max(0, sx - 2):sx + 3].any():
        return {"line": None, "note": "what's there is too wide to be a drawn line"}
    pieces = _pieces(mask, rgb, r)
    if not pieces:
        return {"line": None, "note": "no drawn line there"}
    chains = _chains(pieces, REACH * math.hypot(h, w))
    best, nearest = None, 1e9
    for chain in chains:
        for i, _ in chain:
            d = float(np.hypot(pieces[i]["pts"][:, 0] - sx, pieces[i]["pts"][:, 1] - sy).min())
            if d < nearest:
                best, nearest = chain, d
    if best is None or nearest > rad:
        return {"line": None, "note": "no drawn line there"}
    ln = _line(pieces, best)
    if ln["len"] < LONG_TAP * h:
        return {"line": None, "note": "only a speck there, not a line"}
    if ln["uneven"] > EVEN_TAP or ln["w"] < 1.0:
        return {"line": None, "note": "what's there isn't of one width, as a drawn line is"}
    if _wanders(ln):
        return {"line": None, "note": "what's there wanders as a mark in the rock does, not as a drawn line"}
    return {"line": _given(ln, (w, h)), "note": ""}


# ---------------------------------------------------------------------------------------------------------------- face
def _edge(cells) -> list[tuple[int, int]]:
    """The corners round one patch of cells without holes, walked with the patch on the right: (x, y) on the grid's
    lines, so a patch reaching the grid's edge gives corners exactly on it."""
    import numpy as np
    h, w = cells.shape
    pad = np.zeros((h + 2, w + 2), bool)
    pad[1:-1, 1:-1] = cells
    ys, xs = np.nonzero(cells)
    k = int(np.lexsort((xs, ys))[0])
    sx, sy = int(xs[k]), int(ys[k])
    ahead = (((0, 0), (0, -1)), ((-1, 0), (0, 0)), ((-1, -1), (-1, 0)), ((0, -1), (-1, -1)))    # right- and left-hand cell
    move = ((1, 0), (0, 1), (-1, 0), (0, -1))
    x, y, d, out = sx, sy, 0, [(sx, sy)]        # the first cell's own corner, which the walk ends at
    for _ in range(8 * h * w + 8):
        (rx, ry), (lx, ly) = ahead[d]
        if not pad[y + ry + 1, x + rx + 1]:
            d, turned = (d + 1) % 4, True
        elif pad[y + ly + 1, x + lx + 1]:
            d, turned = (d - 1) % 4, True
        else:
            turned = False
        if turned:
            out.append((x, y))
            (rx, ry) = ahead[d][0]
            if not pad[y + ry + 1, x + rx + 1]:         # a one-cell spike: turn again
                d = (d + 1) % 4
        x, y = x + move[d][0], y + move[d][1]
        if (x, y) == (sx, sy):
            break
    return out


def _crosses(p) -> bool:
    """Whether a closed outline crosses itself."""
    n = len(p)

    def side(a, b, c) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(n):
        a, b = p[i], p[(i + 1) % n]
        for j in range(i + 2, n):
            if (j + 1) % n == i:
                continue
            c, d = p[j], p[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def _outline(cells) -> list[list[float]] | None:
    """A patch's edge as a few dozen corners, in fractions of the grid. Corners where the edge meets or leaves the
    grid's edge are always kept, so the outline stays on the photo's edge wherever the rock runs off it."""
    import numpy as np
    h, w = cells.shape
    ring = _edge(cells)
    if len(ring) < 4:
        return None
    pts = np.array(ring, float)
    on = (pts[:, 0] == 0) | (pts[:, 0] == w) | (pts[:, 1] == 0) | (pts[:, 1] == h)
    n = len(pts)
    runs = []       # stretches of the ring along the grid's edge
    for i in range(n):
        if on[i] and on[(i + 1) % n] and (pts[i, 0] == pts[(i + 1) % n, 0] or pts[i, 1] == pts[(i + 1) % n, 1]):
            runs.append((i, (i + 1) % n, float(np.hypot(*(pts[i] - pts[(i + 1) % n])))))
    best = None
    for eps in (1.5, 2.0, 2.7, 3.6, 5.0, 7.0, 10.0, 14.0, 20.0):
        fixed = sorted({i for a, b, d in runs if d >= 2 * eps for i in (a, b)})
        if len(fixed) < 2:
            far = int(np.hypot(*(pts - pts[0]).T).argmax())
            fixed = sorted({0, far})
        out = []
        for a, b in zip(fixed, fixed[1:] + [fixed[0] + n]):
            part = pts[np.arange(a, b + 1) % n]
            out += _fewer(part, eps).tolist()[:-1]
        best = out
        if len(out) <= MOST_CORNERS and not _crosses(out):
            break
    else:
        if best is None or _crosses(best):
            return None
    return [[round(x / w, 5), round(y / h, 5)] for x, y in best]


def face(photo: Path, models: Path, segmenter=None) -> dict:
    """The rock face's outline in a photo: {"outline": [[x, y], ...] | None, "note": str}, fractions of the photo,
    clockwise as shown, on the photo's edge (exactly 0 or 1) wherever the rock goes on past it. `segmenter` is anything
    with skyline.Segmenter's labels(); one is made (its model downloaded the first time, to `models`) when not given."""
    import numpy as np
    from PIL import Image, ImageFilter
    if segmenter is None:
        import skyline
        try:
            segmenter = skyline.Segmenter(models)
        except Exception as e:      # no model and no network, or no onnxruntime
            return {"outline": None, "note": f"the rock finder isn't available ({e})"}
    lab = np.asarray(segmenter.labels(_open(photo, 1024)))
    rock = np.isin(lab, list(ROCK | ON_ROCK))
    if np.isin(lab, list(ROCK)).mean() < LEAST_ROCK:
        return {"outline": None, "note": "no rock face found in this photo"}
    soft = Image.fromarray(rock.astype(np.uint8) * 255).resize((GRID, GRID), Image.BOX).filter(ImageFilter.GaussianBlur(1.5))
    cells = np.asarray(soft) >= 128
    patches = _patches(cells, 1, diagonal=False)
    if not patches or len(patches[0][0]) < LEAST_ROCK * GRID * GRID:
        return {"outline": None, "note": "no rock face found in this photo"}
    main = np.zeros((GRID, GRID), bool)
    main[patches[0]] = True
    # holes filled: whatever isn't rock and can't be reached from the photo's edge
    outside = np.zeros((GRID + 2, GRID + 2), bool)
    outside[1:-1, 1:-1] = main
    lab2, _ = _label(~outside, diagonal=True)
    main = lab2[1:-1, 1:-1] != lab2[0, 0]
    outline = _outline(main)
    if outline is None or len(outline) < 3:
        return {"outline": None, "note": "the rock's edge is too tangled to outline"}
    share = float(main.mean())
    return {"outline": outline, "note": "all of the photo is rock" if share > 0.97 else ""}
