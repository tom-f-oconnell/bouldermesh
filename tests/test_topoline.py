#!/usr/bin/env python3
"""Finding the rock's outline and drawn topo lines in a flight's photo (topoline.py), on made-up photos whose truth
is known: textured rock under sky, with a tree, a climber in a red jacket and a rope as things not to take for lines;
solid, dashed, dotted, crossing and white lines drawn over it. The segmenter is a stand-in; nothing is fetched."""
import math
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
import topoline  # noqa: E402

W, H = 1600, 1200


def curve(x0, y0, x1, y1, bend, n=60):
    """A gently bent line from (x0, y0) up to (x1, y1), in pixels."""
    t = np.linspace(0, 1, n)
    nx, ny = -(y1 - y0), x1 - x0
    k = bend * np.sin(math.pi * t) / math.hypot(nx, ny)
    return np.stack([x0 + (x1 - x0) * t + nx * k, y0 + (y1 - y0) * t + ny * k], 1)


def stroke(d, pts, colour, width, dash=None, s=1.0):
    """Draw a polyline, solid or as (drawn, gap) dashes; round ends."""
    pts = np.asarray(pts) * s
    width = round(width * s)
    seg = np.hypot(*np.diff(pts, axis=0).T)
    along = np.concatenate([[0], np.cumsum(seg)])

    def at(a):
        return np.stack([np.interp(a, along, pts[:, 0]), np.interp(a, along, pts[:, 1])], 1)

    spans = [(0, along[-1])] if dash is None else [(a, min(a + dash[0] * s, along[-1])) for a in np.arange(0, along[-1], sum(dash) * s)]
    for a, b in spans:
        p = [tuple(q) for q in at(np.linspace(a, b, max(2, int((b - a) / 3))))]
        d.line(p, fill=colour, width=width, joint="curve")
        for q in (p[0], p[-1]):
            d.ellipse([q[0] - width / 2, q[1] - width / 2, q[0] + width / 2, q[1] + width / 2], fill=colour)


def rock(s=1.0, seed=3):
    """Textured grey-brown rock under a blue sky, a tree, a climber in a red jacket on an orange rope."""
    rng = np.random.default_rng(seed)
    w, h = round(W * s), round(H * s)
    im = np.zeros((h, w, 3), np.float32)
    for cells, amp in ((6, 30), (24, 18), (96, 12), (300, 10)):
        layer = rng.normal(0, 1, (max(2, cells * h // w), cells, 1)) * np.array([1.0, 0.92, 0.8])
        lay = np.stack([np.asarray(Image.fromarray(layer[..., c].astype(np.float32)).resize((w, h), Image.BICUBIC)) for c in range(3)], 2)
        im += amp * lay
    im += np.array([150, 138, 120])
    sky = (np.arange(h)[:, None] < (0.12 + 0.05 * np.sin(np.arange(w)[None] / w * 7)) * h)
    im[sky] = (120, 170, 235)
    out = Image.fromarray(np.clip(im, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(out)
    for _ in range(900):        # a tree: leaves of many greens, bottom right
        x, y = rng.normal(0.88 * w, 0.05 * w), rng.normal(0.8 * h, 0.09 * h)
        r = rng.uniform(4, 12) * s
        d.ellipse([x - r, y - r, x + r, y + r], fill=(int(rng.uniform(20, 70)), int(rng.uniform(90, 190)), int(rng.uniform(10, 60))))
    cx, cy = 0.62 * w, 0.55 * h         # the climber, and the rope from the ground up past them to an anchor
    rope = curve(0.6 * W, 0.98 * H, 0.63 * W, 0.2 * H, 12)
    stroke(d, rope, (215, 120, 40), 2, s=s)
    d.ellipse([cx - 22 * s, cy - 34 * s, cx + 22 * s, cy + 34 * s], fill=(205, 30, 35))
    d.ellipse([cx - 12 * s, cy - 58 * s, cx + 12 * s, cy - 36 * s], fill=(225, 185, 150))
    d.rectangle([cx - 20 * s, cy + 30 * s, cx + 20 * s, cy + 90 * s], fill=(40, 60, 150))
    return out, d


TRUTH = {
    "red": (curve(300, 1100, 520, 250, 90), (230, 20, 30), None),
    "blue": (curve(180, 760, 800, 420, -40), (25, 70, 240), None),             # crosses the red one
    "yellow": (curve(900, 1120, 1050, 300, -70), (250, 225, 20), (26, 18)),    # dashed
    "green": (curve(1250, 600, 1420, 210, 30), (20, 235, 60), (9, 14)),        # dotted
    "white": (curve(1150, 1150, 1300, 700, 50), (255, 255, 255), None),
    "white dashed": (curve(100, 600, 250, 220, -30), (255, 255, 255), (24, 16)),
    "black": (curve(700, 1150, 760, 800, 25), (0, 0, 0), None),
}


def drawn(names, s=1.0, width=7):
    im, d = rock(s)
    for n in names:
        pts, colour, dash = TRUTH[n]
        stroke(d, pts, colour, width, dash, s)
    return im


def apart(found, truth):
    """Mean distance in pixels (of the W x H photo) from the found line to the truth, and from the truth to the found."""
    def dense(p):
        p = np.asarray(p, float)
        seg = np.hypot(*np.diff(p, axis=0).T)
        along = np.concatenate([[0], np.cumsum(seg)])
        a = np.linspace(0, along[-1], max(2, int(along[-1] / 2)))
        return np.stack([np.interp(a, along, p[:, 0]), np.interp(a, along, p[:, 1])], 1)
    f, t = dense(np.asarray(found) * [W, H]), dense(truth)
    d = np.hypot(f[:, None, 0] - t[None, :, 0], f[:, None, 1] - t[None, :, 1])
    return float(d.min(1).mean()), float(d.min(0).mean())


def which(line):
    """The truth a found line is nearest, and how far apart they are."""
    return min(((n, *apart(line["pts"], TRUTH[n][0])) for n in TRUTH), key=lambda r: r[1] + r[2])


with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)

    # ---- nothing drawn: nothing found, though there's a red jacket, an orange rope and a tree
    bare = td / "bare.jpg"
    rock()[0].save(bare, quality=88)
    assert topoline.lines(bare) == [], topoline.lines(bare)
    print("a photo with a climber, a rope and a tree but no lines gives none OK")

    # ---- coloured lines: solid, crossing, dashed, dotted; white and black are left for trace()
    full = td / "full.jpg"
    drawn(list(TRUTH)).save(full, quality=88)
    t0 = time.time()
    got = topoline.lines(full)
    took = time.time() - t0
    names = {}
    for ln in got:
        n, a, b = which(ln)
        assert a < 4 and b < 6, (n, a, b)
        assert n not in names, f"{n} found twice"
        names[n] = ln
        assert ln["pts"][0][1] > ln["pts"][-1][1], "from the lower end to the upper"
        assert all(0 <= x <= 1 and 0 <= y <= 1 for x, y in ln["pts"])
        assert len(ln["pts"]) <= 60, len(ln["pts"])
    assert set(names) == {"red", "blue", "yellow", "green"}, sorted(names)
    r, g, b = (int(names["red"]["colour"][i:i + 2], 16) for i in (1, 3, 5))
    assert r > 180 and g < 90 and b < 90, names["red"]["colour"]
    print(f"solid, crossing, dashed and dotted coloured lines found within 4 px of the truth, in {took:.2f} s OK")

    # ---- trace: every line, from a tap on it or a little off it
    for n, (pts, colour, dash) in TRUTH.items():
        for k, off in ((0.3, 0), (0.88, 9)):
            p = pts[int(k * len(pts))]
            if dash:        # tap on a dash, not in a gap: the nearest drawn point
                im = np.asarray(Image.open(full).convert("RGB"), int)
                ys, xs = np.mgrid[-30:31, -30:31]
                near = np.abs(im[int(p[1]) + ys, int(p[0]) + xs] - colour).sum(2) < 120
                j = np.hypot(ys, xs)[near].argmin()
                p = (p[0] + xs[near][j], p[1] + ys[near][j])
            res = topoline.trace(full, [(p[0] + off) / W, (p[1] + off * 0.5) / H])
            assert res["line"], (n, k, off, res)
            a, b = apart(res["line"]["pts"], pts)
            assert a < 4 and b < 6, (n, k, off, a, b)
    print("trace follows each line (white, black and dashed too) from a tap on or near it OK")
    res = topoline.trace(full, [0.5, 0.62])
    assert res["line"] is None and res["note"], res
    res = topoline.trace(full, [0.5, 0.03])
    assert res["line"] is None, res
    assert topoline.trace(full, [3, 3])["line"] is None and topoline.trace(full, None)["line"] is None
    rng, wrong = np.random.default_rng(5), 0
    for _ in range(20):         # taps anywhere: a line only where one is (or the rope: a tap on it means it)
        at = [float(rng.uniform(0.02, 0.98)), float(rng.uniform(0.2, 0.98))]
        res = topoline.trace(full, at)
        if res["line"]:
            n, a, b = which(res["line"])
            near_rope = abs(at[0] - (0.6 + 0.03 * (0.98 - at[1]) / 0.78)) < 0.03
            wrong += not (a < 4 or near_rope)
    assert wrong <= 2, wrong
    print(f"a tap on bare rock, on sky or outside the photo gives no line and says why; {wrong} of 20 random taps leaked OK")

    # ---- a full-size photo, in time
    big = td / "big.jpg"
    drawn(list(TRUTH), s=2.5, width=7).save(big, quality=88)
    t0 = time.time()
    got = topoline.lines(big)
    t1 = time.time()
    res = topoline.trace(big, [TRUTH["white"][0][20][0] / W, TRUTH["white"][0][20][1] / H])
    t2 = time.time()
    assert {which(ln)[0] for ln in got} == {"red", "blue", "yellow", "green"} and len(got) == 4, [which(ln) for ln in got]
    assert all(which(ln)[1] < 4 for ln in got)
    assert res["line"] and apart(res["line"]["pts"], TRUTH["white"][0])[0] < 4
    assert t1 - t0 < 4 and t2 - t1 < 4, (t1 - t0, t2 - t1)
    print(f"a 4000 x 3000 photo: lines in {t1 - t0:.2f} s, trace in {t2 - t1:.2f} s OK")

    # ---- the face, with a stand-in for the segmenter
    class Seg:
        """Sky is what's blue, a person what's red, the tree a box; the rest is ADE20K's rock or mountain."""
        def __init__(self, shape=None, only=False):
            self.shape, self.only = shape, only

        def labels(self, im):
            a = np.asarray(im.resize((512, 512)), int)
            lab = np.full((512, 512), 34, np.uint8)
            lab[256:] = 16
            if self.only:               # rock wherever the shape says, and nothing else looked at
                lab[~self.shape] = 2
                return lab
            lab[(a[..., 2] > a[..., 0] + 40) & (a[..., 2] > 200)] = 2
            lab[310:, 400:] = 4         # the tree, as one patch to the photo's right and bottom edges
            lab[(a[..., 0] > a[..., 1] + 100)] = 12
            if self.shape is not None:
                lab[~self.shape] = 2
            return lab

    out = topoline.face(bare, td, Seg())
    poly = out["outline"]
    assert poly and 6 <= len(poly) <= 40, out
    assert not topoline._crosses(poly)
    ys = [y for x, y in poly]
    assert min(ys) > 0.05, "sky above: the outline stops below the photo's top"
    assert max(ys) == 1.0 and min(x for x, y in poly) == 0.0 and max(x for x, y in poly) == 1.0, "rock runs off three sides"

    def inside(p, x, y):
        n, c = len(p), False
        for i in range(n):
            (x0, y0), (x1, y1) = p[i], p[(i + 1) % n]
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                c = not c
        return c
    assert inside(poly, 0.3, 0.5) and inside(poly, 0.62, 0.55), "the climber is on the rock, not a hole in it"
    assert not inside(poly, 0.5, 0.04) and not inside(poly, 0.88, 0.8), "sky and the tree are out"
    print(f"the face's outline: {len(poly)} points, on the photo's edge where rock runs off, climber in, tree and sky out OK")

    yy, xx = np.mgrid[0:512, 0:512]
    out = topoline.face(bare, td, Seg(np.hypot(xx - 256, yy - 300) < 150))
    poly = out["outline"]
    assert poly and all(0 < x < 1 and 0 < y < 1 for x, y in poly) and not topoline._crosses(poly), out
    area = abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))) / 2
    assert abs(area - math.pi * (150 / 512) ** 2) < 0.02, area
    out = topoline.face(bare, td, Seg(np.hypot(xx - 256, yy - 300) < 350, only=True))
    assert min(y for x, y in out["outline"]) == 0.0, "rock to the top edge: on it exactly"
    print("a boulder in the middle touches no edge; a wall past the top edge is outlined on it OK")
    out = topoline.face(bare, td, Seg(np.hypot(xx - 256, yy - 300) < 30))
    assert out["outline"] is None and out["note"], out
    print("too little rock: no outline, and a note OK")

print("ALL TOPOLINE TESTS PASSED")
