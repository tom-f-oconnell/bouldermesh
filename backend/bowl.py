"""A backdrop for a mesh from the photos it placed: the ground it stands on and what's round it, blurred, for the viewer
to draw behind the mesh (its *Scene* background) in place of a plain ground and sky.

The photos look at the rock, so what they show of its surroundings is slivers round the edges of each, in whatever
light and season each was taken, with pads and people on the ground. Stitched sharp that's seams and ghosts; blurred,
it's the colours of the place, where they are. So the picture is painted on a bowl round the rock: a flat ground at the
rock's foot out to a wall WALL scene radii off. Each point of the bowl takes its colour from the photos that saw it
(by where it lands in each, as cameras.json placed them), less what the mesh hides from a photo, what shows a person
(the project's masks), a photo's edges (logos, borders), the black bars or
corners some videos have, and ground seen at a grazing angle, where whatever stands on it
would smear. Photos lit unlike the rest, or that disagree with the rest where they overlap (a title card, a shot at
night), are left out; where photos overlap, those near the median count; vivid patches on the ground (pads) are taken
out. What no photo saw is filled from what's round it near by, and further off from its latitude's colours all the way
round; the ground is blurred evenly over itself, and the whole by BLUR_DEG.

It's kept as one equirectangular picture, FILE, as seen from the bowl's middle at the height the photos were taken from
(RECORD's "eye"): its pixel (i, j) of W by H is what's seen from there along (cos lat sin lon, sin lat, cos lat cos lon)
in the mesh's coordinates (+Y up), lon = (i + 0.5) / W * 2 pi - pi, lat = pi / 2 - (j + 0.5) / H * pi, as splat.py's
panorama. The viewer draws it on the bowl's own shape (RECORD's centre, ground and radius), so that the ground stays
under the rock as the view moves, which a picture at infinity wouldn't.

Needs only numpy, OpenCV and Pillow, and about half a minute of one core a mesh. By hand:

    python3 backend/bowl.py data/meshes/<id> data/projects/<project>/photos [--out <folder>]
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
VERSION = 2             # raised when the picture would come out otherwise: older ones are made again, where
                        # outdated() finds it would for theirs
FILE = "scene-bowl.webp"
RECORD = "bowl.json"
WIDTH = 768             # the picture's width, its height half that: about half a degree a pixel, as it's blurred anyway
BLUR_DEG = 2.5
GROUND_BLUR = 0.04      # how much the ground is blurred over itself, as a share of the bowl's radius
WALL = 2.5              # the wall's distance from the bowl's middle, in scene radii
TOP = 1.75              # how high the viewer's wall goes before it's closed over, in wall radii (60 degrees up from the middle)
MIN_PHOTOS = 5          # with fewer photos that saw anything round the rock, or with less than MIN_SEEN of what's
MIN_SEEN = 0.06         # looked at round a rock (BAND_DEG of latitude) seen, there's no picture
BAND_DEG = (-50.0, 25.0)
MAX_PHOTOS = 160        # more than this are thinned, evenly through their names (a video's frames in time order)
MAX_POINTS = 400_000    # of the mesh's vertices, for what it hides from each photo
DEPTH_W = 256           # the width of each photo's picture of how far off the mesh is
EDGES = (0.05, 0.06, 0.08)      # a photo's left and right, top, and bottom left out, as shares of its size
GRAZING_DEG = 10.0
BLACK = 16              # what's no lighter than this, in from a photo's edges, is no part of what it shows (bars, a fisheye's corners)
DIM = 40                # ground nothing lighter than this, that no photo saw, is taken from the rest of the ground instead
FRAME_W = 240           # the width a photo is looked at for that at
GAINS = (0.6, 1.7)      # a photo that would need brightening or darkening beyond these to match the rest is left out
APART = 1.8             # as is one this many times further from the rest, where they overlap, than photos mostly are
NEAR = 45.0             # of the photos that saw a spot, those within this of their median (0 to 255) are mixed
VIVID = 4.0             # a patch of ground this many deviations more colourful than the ground mostly is, is a pad


class Unusable(ValueError):
    """The mesh's photos can't give a picture: the message says why."""


def rotation(q):
    """World to camera, from COLMAP's quaternion w, x, y, z."""
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def pixels(lens: dict, pc):
    """Where points in a camera's own coordinates (..., 3) land in its photo, (u, v), how far off they are along its
    axis, and whether each could be in the photo at all, with COLMAP's camera models 0 to 4 (pinhole, with up to two
    radial terms); others as a pinhole.

    A lens's radial terms are fitted over the photo only: far outside it they can bend a point back into it, so
    those further off axis than the photo's corners, or where the bending has turned back, can't be in it.
    """
    import numpy as np
    p, model = lens["params"], lens["model"]
    z = pc[..., 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        x, y = pc[..., 0] / z, pc[..., 1] / z
    if model in (0, 2, 3):
        fx = fy = p[0]
        cx, cy = p[1], p[2]
        k1 = p[3] if model in (2, 3) else 0.0
        k2 = p[4] if model == 3 else 0.0
    else:
        fx, fy, cx, cy = p[:4]
        k1, k2 = (p[4], p[5]) if model == 4 else (0.0, 0.0)
    r2 = x * x + y * y
    f = 1 + k1 * r2 + k2 * r2 * r2
    corner = (max(cx, lens["width"] - cx) / fx) ** 2 + (max(cy, lens["height"] - cy) / fy) ** 2
    with np.errstate(invalid="ignore"):
        can = (z > 0) & (r2 < 2.25 * corner) & (1 + 3 * k1 * r2 + 5 * k2 * r2 * r2 > 0.1)
    return fx * x * f + cx, fy * y * f + cy, z, can


def mesh_points(mesh_dir: Path, most: int = MAX_POINTS, seed: int = 0):
    """The mesh's vertices, less those only of pieces its cleanup hides (which are mostly scraps of the surroundings,
    for the bowl to show), thinned to most at most."""
    import numpy as np
    import meshclean
    path = meshclean.mesh_file(mesh_dir)
    if not path:
        raise Unusable("it has no mesh to read")
    try:
        V, F, _ = meshclean._geometry(*meshclean._read_glb(path))
    except ValueError as e:
        raise Unusable(f"its mesh can't be read ({e})") from e
    V = np.asarray(V, np.float64)
    rec = meshclean.load(mesh_dir)
    try:
        if rec and rec.get("removed") and (mesh_dir / meshclean.FACES_FILE).exists():
            labels = meshclean._read_labels(mesh_dir, rec)
            if len(labels) == len(F):
                used = np.zeros(len(V), bool)
                used[F[~np.isin(labels, list(rec["removed"]))].ravel()] = True
                if used.any():
                    V = V[used]
    except (OSError, ValueError, KeyError):
        pass
    if len(V) > most:
        V = V[np.random.default_rng(seed).choice(len(V), most, replace=False)]
    return V


def shape(V, centres, metres_per_unit: float | None = None) -> dict:
    """The bowl for a mesh's vertices and its cameras' places: its middle (x, z), the ground's height, its wall's
    radius, the scene's radius, and the eye the picture is seen from.

    The ground is at the mesh's lowest (its 2nd percentile, as the viewer's is), unless that's well above where the
    photos were taken from, as with a mesh of only a rock's upper face: then it's a person's height below the
    cameras, by the mesh's size if that's known, or a fifth of the rock's radius.
    """
    import numpy as np
    c = np.median(V[:, [0, 2]], axis=0)
    rv = float(np.percentile(np.hypot(V[:, 0] - c[0], V[:, 2] - c[1]), 95)) or 1.0
    rc = float(np.percentile(np.hypot(centres[:, 0] - c[0], centres[:, 2] - c[1]), 75))
    scene = max(rv, min(rc, 3 * rv))
    stand = 1.4 / metres_per_unit if metres_per_unit else 0.2 * rv
    ground, by_cameras = float(np.percentile(V[:, 1], 2)), float(np.percentile(centres[:, 1], 15)) - stand
    if ground > by_cameras + stand:
        ground = by_cameras
    radius = WALL * scene
    height = float(np.clip(np.median(centres[:, 1]) - ground, 0.03 * radius, 0.4 * radius))
    return {"centre": [float(c[0]), float(c[1])], "ground": ground, "radius": radius, "scene": scene,
            "eye": [float(c[0]), ground + height, float(c[1])]}


def directions(width: int = WIDTH):
    """The way each pixel of the picture looks from the eye, (H, W, 3), and each row's latitude."""
    import numpy as np
    h = width // 2
    lon = (np.arange(width) + 0.5) / width * 2 * np.pi - np.pi
    lat = np.pi / 2 - (np.arange(h) + 0.5) / h * np.pi
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    return np.stack([np.cos(la) * np.sin(lo), np.sin(la), np.cos(la) * np.cos(lo)], axis=-1), lat


def bowl_points(o, d, bowl: dict):
    """Where rays from o along d (..., 3) meet the bowl, and whether that's its ground (else its wall)."""
    import numpy as np
    c, y0, R = bowl["centre"], bowl["ground"], bowl["radius"]
    with np.errstate(divide="ignore", invalid="ignore"):
        s_ground = np.where(d[..., 1] < -1e-9, (y0 - o[1]) / d[..., 1], np.inf)
        a = d[..., 0] ** 2 + d[..., 2] ** 2
        ox, oz = o[0] - c[0], o[2] - c[1]
        b = 2 * (ox * d[..., 0] + oz * d[..., 2])
        s_wall = np.where(a > 1e-12, (-b + np.sqrt(np.maximum(b * b - 4 * a * (ox * ox + oz * oz - R * R), 0))) / (2 * a), np.inf)
    s = np.minimum(s_ground, s_wall)
    return o + d * s[..., None], s_ground <= s_wall


def _blur(img, sigma: float):
    """A Gaussian blur that wraps round in longitude."""
    import cv2
    import numpy as np
    pad = int(min(img.shape[1], max(4, 3 * sigma)))
    wide = np.concatenate([img[:, -pad:], img, img[:, :pad]], axis=1)
    return cv2.GaussianBlur(wide, (0, 0), sigma)[:, pad:-pad]


def fill(rgb, seen):
    """A picture with what wasn't seen (seen: 0 to 1) filled from what's round it, from further off the bigger the gap."""
    import cv2
    import numpy as np
    levels = [(rgb * seen[..., None], seen.astype(np.float32))]
    while min(levels[-1][0].shape[:2]) > 2:
        c, a = levels[-1]
        size = (c.shape[1] // 2, c.shape[0] // 2)
        levels.append((cv2.resize(c, size, interpolation=cv2.INTER_AREA), cv2.resize(a, size, interpolation=cv2.INTER_AREA)))
    c, a = levels[-1]
    out = c / np.maximum(a, 1e-6)[..., None]
    for c, a in reversed(levels[:-1]):
        up = _blur(cv2.resize(out, (c.shape[1], c.shape[0]), interpolation=cv2.INTER_LINEAR), 1.5)
        t = np.clip(a, 0, 1)[..., None]
        out = c / np.maximum(a, 1e-6)[..., None] * t + up * (1 - t)
    return out


def _read(path: Path, lens: dict):
    """A photo in the pixels COLMAP placed it in (not turned by its EXIF Orientation), at half or a quarter of its
    size if it's big, as the picture made of it is far coarser; None if it can't be read."""
    import cv2
    side = max(lens["width"], lens["height"])
    reduce = cv2.IMREAD_REDUCED_COLOR_4 if side >= 2800 else cv2.IMREAD_REDUCED_COLOR_2 if side >= 1400 else cv2.IMREAD_COLOR
    return cv2.imread(str(path), reduce | cv2.IMREAD_IGNORE_ORIENTATION)


def framed(img):
    """Where a photo shows something, rather than the black round it: a video's bars, above and below or either side
    (whatever subtitles are on them), or a fisheye's corners. A bool (h, w) at FRAME_W wide, or None if it all does.

    A bar is the rows (or columns) in from an edge that are mostly black; corners are what's black and joined to a
    photo's corners, where at least 3 of them are.
    """
    import cv2
    import numpy as np
    h, w = max(8, round(img.shape[0] * FRAME_W / img.shape[1])), FRAME_W
    light = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA).max(axis=2)
    black = np.zeros((h, w), np.uint8)
    run = lambda line: int(np.argmin(np.append(line, False)))  # noqa: E731 - how many are black from its start
    rows = np.percentile(light, 75, axis=1) <= BLACK
    top, bottom = run(rows), run(rows[::-1])
    if top + bottom < h:
        black[:top], black[h - bottom:] = 1, 1
        cols = np.percentile(light[top:h - bottom], 75, axis=0) <= BLACK
        left, right = run(cols), run(cols[::-1])
        black[:, :left], black[:, w - right:] = 1, 1
    else:
        black[:] = 1
    dark = (light <= BLACK).astype(np.uint8)
    corners = [(1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2)]
    if sum(int(dark[y, x]) for x, y in corners) >= 3:
        _, pieces = cv2.connectedComponents(dark)
        black |= np.isin(pieces, [pieces[y, x] for x, y in corners if dark[y, x]]).astype(np.uint8)
    if black.mean() < 0.005:
        return None
    return cv2.dilate(black, np.ones((5, 5), np.uint8)) == 0


def outdated(record: dict, names: list[str], photos: Path, mesh_dir: Path) -> bool:
    """Whether a bowl of an older VERSION would come out otherwise now, quicker than making it again: version 1 took the
    black round a photo for what it showed, and could have nearly black ground no photo saw (_ground_below()), so only
    those with such photos or such ground would. One that there couldn't be, for too
    little seen, couldn't now either."""
    import cv2
    if record.get("version") != 1:
        return True
    if record.get("none"):
        return False
    made = cv2.imread(str(mesh_dir / FILE))
    if made is None or made[-1].max() < DIM + 5:
        return True
    for name in names:
        img = cv2.imread(str(photos / name), cv2.IMREAD_REDUCED_COLOR_8 | cv2.IMREAD_IGNORE_ORIENTATION)
        if img is not None and framed(img) is not None:
            return True
    return False


def keep(mesh_dir: Path, record: dict) -> None:
    """Note that a mesh's bowl is as it would be made now (outdated())."""
    _write(mesh_dir, {**record, "version": VERSION})


def _sample(cam: dict, photos: Path, masks: Path | None, V, X, D, on_ground, tolerance: float):
    """What a photo shows of the bowl's points X (seen from the eye along D): colours (H, W, 3, 0 to 255) and a weight
    for each (0 to 255; 0 where it doesn't show them), or None if it shows none.

    Weighted most at a photo's middle, and where it saw a point from much the same side as the eye does, as what
    isn't on the bowl's own surface is drawn least wrongly from there.
    """
    import cv2
    import numpy as np
    lens = cam["lens"]
    img = _read(photos / cam["name"], lens)
    if img is None:
        return None
    W, H = lens["width"], lens["height"]
    sx, sy = img.shape[1] / W, img.shape[0] / H
    R, t = rotation(cam["q"]), np.asarray(cam["t"], float)
    o = -R.T @ t
    u, v, z, can = pixels(lens, X @ R.T + t)
    with np.errstate(invalid="ignore"):
        inside = can & (u >= EDGES[0] * W) & (u < (1 - EDGES[0]) * W) & (v >= EDGES[1] * H) & (v < (1 - EDGES[2]) * H)
    if not inside.any():
        return None
    ray = X - o
    far = np.maximum(np.linalg.norm(ray, axis=-1), 1e-9)
    inside &= ~(on_ground & (-ray[..., 1] / far < math.sin(math.radians(GRAZING_DEG))))
    # how far off the mesh is in each direction from this photo, coarsely: what's nearer than the bowl hides it
    s = DEPTH_W / W
    dh = max(1, round(H * s))
    mu, mv, mz, ok = pixels(lens, V @ R.T + t)
    with np.errstate(invalid="ignore"):
        ok &= (mu >= 0) & (mu < W) & (mv >= 0) & (mv < H)
    depth = np.full(dh * DEPTH_W, 1e30, np.float32)
    if ok.any():
        at = np.minimum((mv[ok] * s).astype(np.int64), dh - 1) * DEPTH_W + np.minimum((mu[ok] * s).astype(np.int64), DEPTH_W - 1)
        np.minimum.at(depth, at, mz[ok].astype(np.float32))
    depth = cv2.erode(depth.reshape(dh, DEPTH_W), np.ones((5, 5), np.uint8))     # the nearest about: no pinholes, and a margin
    du = np.clip(np.nan_to_num(u * s), 0, DEPTH_W - 1).astype(np.int64)
    dv = np.clip(np.nan_to_num(v * s), 0, dh - 1).astype(np.int64)
    inside &= ~(depth[dv, du] < z - tolerance)
    if not inside.any():
        return None
    pu, pv = np.where(inside, u * sx, -1).astype(np.float32), np.where(inside, v * sy, -1).astype(np.float32)
    col = cv2.remap(img, pu, pv, cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT)
    m = cv2.imread(str(masks / f"{cam['name']}.png"), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION) if masks else None
    if m is not None:           # COLMAP's masks: black where a person is; with a margin round them
        m = cv2.erode(cv2.resize(m, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST),
                      np.ones((2 * max(2, img.shape[1] // 120) + 1,) * 2, np.uint8))
        inside &= cv2.remap(m, pu, pv, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT) > 127
    shows = framed(img)
    if shows is not None:
        shows = cv2.resize(shows.astype(np.uint8), (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
        inside &= cv2.remap(shows, pu, pv, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT) > 0
    edge = np.minimum(np.minimum(u, W - 1 - u) / (W / 2), np.minimum(v, H - 1 - v) / (H / 2))
    same_side = np.clip((ray / far[..., None] * D).sum(-1), 0, 1)
    weight = np.where(inside, np.clip(edge, 0, 1) ** 2 * same_side ** 4, 0)
    weight = np.where(weight > 0, np.maximum(np.round(weight * 255), 1), 0).astype(np.uint8)
    return col[..., ::-1], weight


def _median(C, Wt, gains=None, rows: int = 64):
    """Each spot's median colour over the photos that saw it (NaN where none did), a few rows at a time."""
    import numpy as np
    out = np.full(C.shape[1:], np.nan, np.float32)
    for r in range(0, C.shape[1], rows):
        part = C[:, r:r + rows].astype(np.float32)
        if gains is not None:
            part *= gains[:, None, None, :]
        seen = Wt[:, r:r + rows] > 0
        part[~seen] = np.inf            # sorted last, past the count
        part.sort(axis=0)
        n = seen.sum(axis=0)
        lo, hi = np.maximum(n - 1, 0) // 2, n // 2
        take = lambda k: np.take_along_axis(part, np.minimum(k, len(part) - 1)[None, ..., None], axis=0)[0]  # noqa: E731
        with np.errstate(invalid="ignore"):
            out[r:r + rows] = np.where((n > 0)[..., None], (take(lo) + take(hi)) / 2, np.nan)
    return out


def _rings(rgb, weight):
    """Each latitude's colour, averaged round by weight, with the latitudes nothing was seen at taken from those either
    side: the sky's colours above, the ground's below, whichever way one looks. Above the highest latitude seen, it's
    what the photos saw highest up, each way they looked (sky, or the trees' tops). (H, 3)."""
    import cv2
    import numpy as np
    total = weight.sum(axis=1)
    known = total >= 4
    if not known.any():
        return np.full((len(rgb), 3), 128, np.float32)
    mean = (rgb * weight[..., None]).sum(axis=1) / np.maximum(total, 1e-6)[:, None]
    rows = np.arange(len(rgb))
    rings = np.stack([np.interp(rows, rows[known], mean[known, k]) for k in range(3)], axis=1).astype(np.float32)
    first = int(rows[known][0])
    cols = np.flatnonzero((weight > 0).any(axis=0))
    if first > 0 and len(cols):
        tops = (weight[:, cols] > 0).argmax(axis=0)
        high = tops <= first + 0.1 * len(rgb)          # the ways the photos looked highest
        rings[:first] = np.mean([rgb[t:t + 4, c][weight[t:t + 4, c] > 0].mean(axis=0) for t, c in zip(tops[high], cols[high])], axis=0)
    return cv2.GaussianBlur(np.repeat(rings[:, None, :], 3, axis=1), (0, 0), 6.0, borderType=cv2.BORDER_REPLICATE)[:, 1, :]


def _ground_below(rings, rgb, weight, on_ground):
    """Each latitude's colour, with the ground below the lowest latitude seen from all the ground that was seen, where
    the lowest alone is nearly black: a scrap of shadow there would otherwise be all of the ground."""
    import numpy as np
    known = np.flatnonzero(weight.sum(axis=1) >= 4)
    w = weight * on_ground
    if not len(known) or known[-1] >= len(rings) - 1 or not w.any():
        return rings
    last, colour = int(known[-1]), (rgb * w[..., None]).sum(axis=(0, 1)) / w.sum()
    if rings[-1].max() >= DIM or colour.max() <= rings[-1].max():
        return rings
    out = rings.copy()
    start = max(0, last - round(0.06 * len(rings)))     # eased into over the rows above it
    t = np.clip((np.arange(len(rings)) - start) / max(1, last - start), 0, 1)[:, None]
    return (out * (1 - t) + colour * t).astype(np.float32)


def _even_ground(rgb, X, on_ground, bowl: dict, side: int = 192):
    """The picture with its ground blurred evenly over the ground itself (by GROUND_BLUR of the bowl's radius), not
    over the picture: a row of it near the horizon is a long way across the ground, so blurring the picture alone
    leaves the ground streaked outwards from under the eye."""
    import cv2
    import numpy as np
    c, R, eye = bowl["centre"], bowl["radius"], np.asarray(bowl["eye"], float)
    h, w = rgb.shape[:2]
    g = (np.arange(side) + 0.5) / side * 2 * R - R
    gx, gz = np.meshgrid(g, g, indexing="ij")
    far = np.maximum(np.hypot(gx, gz) / (0.999 * R), 1.0)          # what's past the wall's foot takes the foot's colour
    d = np.stack([gx / far, np.full(gx.shape, bowl["ground"] - eye[1]), gz / far], axis=-1)
    d /= np.linalg.norm(d, axis=-1, keepdims=True)
    px = ((np.arctan2(d[..., 0], d[..., 2]) + np.pi) / (2 * np.pi) * w - 0.5).astype(np.float32)
    py = ((np.pi / 2 - np.arcsin(d[..., 1])) / np.pi * h - 0.5).astype(np.float32)
    flat = cv2.GaussianBlur(cv2.remap(rgb.astype(np.float32), px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP), (0, 0), GROUND_BLUR * side / 2)
    at = lambda v: ((v + R) / (2 * R) * side - 0.5).astype(np.float32)  # noqa: E731
    again = cv2.remap(flat, at(X[..., 2] - c[1]), at(X[..., 0] - c[0]), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return np.where(on_ground[..., None], again, rgb)


def paint(cams: list[dict], photos: Path, masks: Path | None, V, bowl: dict, log: Log = print, width: int = WIDTH) -> dict:
    """The bowl's picture from the photos: {"rgb" (H, W, 3, 0 to 255, filled and blurred), "raw" (before that), "seen"
    (H, W: how many photos each spot's colour is from, 0 where none or taken out), "used", "left_out" ({name: why}),
    "share" (of what's round the rock seen), "pads" (the share of the ground seen that's taken out as one)}.

    Raises:
        Unusable: too few photos saw anything of the bowl.
    """
    import cv2
    import numpy as np
    D, lat = directions(width)
    X, on_ground = bowl_points(np.asarray(bowl["eye"], float), D, bowl)
    if len(cams) > MAX_PHOTOS:
        cams = [cams[round(i * (len(cams) - 1) / (MAX_PHOTOS - 1))] for i in range(MAX_PHOTOS)]
    names, C, Wt = [], [], []
    for cam in cams:
        got = _sample(cam, photos, masks, V, X, D, on_ground, 0.03 * bowl["scene"])
        if got is not None and int((got[1] > 0).sum()) >= 20:
            names.append(cam["name"])
            C.append(got[0])
            Wt.append(got[1])
    if len(names) < MIN_PHOTOS:
        raise Unusable(f"only {len(names)} of its photos show anything round the rock")
    C, Wt = np.stack(C), np.stack(Wt)
    left_out: dict[str, str] = {}

    # photos lit unlike the rest, then those unlike the rest where they overlap: against each spot's median, coarsely
    c, w = C[:, ::2, ::2], Wt[:, ::2, ::2]
    med = _median(c, w)
    many = (w > 0).sum(axis=0) >= 3
    gains = np.ones((len(names), 3), np.float32)
    keep = np.ones(len(names), bool)
    for i, name in enumerate(names):
        m = (w[i] > 0) & many
        if m.sum() < 12:
            continue
        gains[i] = (med[m].mean(axis=0) + 1) / (c[i][m].astype(np.float32).mean(axis=0) + 1)
        if not GAINS[0] <= float(gains[i].mean()) <= GAINS[1]:
            keep[i], left_out[name] = False, f"lit unlike the rest (by {1 / float(gains[i].mean()):.2f})"
    gains = np.clip(gains, *GAINS)
    C, Wt, gains, names = C[keep], Wt[keep], gains[keep], [n for n, k in zip(names, keep) if k]
    if len(names) >= MIN_PHOTOS:
        c, w = C[:, ::2, ::2], Wt[:, ::2, ::2]
        med = _median(c, w, gains)
        many = (w > 0).sum(axis=0) >= 3
        apart = np.full(len(names), np.nan, np.float32)
        for i in range(len(names)):
            m = (w[i] > 0) & many
            if m.sum() >= 12:
                apart[i] = float(np.abs(c[i][m].astype(np.float32) * gains[i] - med[m]).mean())
        if np.isfinite(apart).sum() >= 4:
            usual = float(np.nanmedian(apart))
            keep = ~(apart > max(APART * usual, 20.0))
            if keep.sum() >= MIN_PHOTOS:
                left_out.update({n: f"unlike the rest where they overlap ({a:.0f} against {usual:.0f} mostly)"
                                 for n, k, a in zip(names, keep, apart) if not k})
                C, Wt, gains, names = C[keep], Wt[keep], gains[keep], [n for n, k in zip(names, keep) if k]
    if len(names) < MIN_PHOTOS:
        raise Unusable(f"only {len(names)} of its photos that show anything round the rock are lit alike")

    # each spot from the photos near their median there, by their weights
    med = _median(C, Wt, gains)
    acc, wsum, seen = np.zeros(C.shape[1:], np.float32), np.zeros(C.shape[1:3], np.float32), np.zeros(C.shape[1:3], np.int32)
    for i in range(len(names)):
        col = C[i].astype(np.float32) * gains[i]
        with np.errstate(invalid="ignore"):
            near = (Wt[i] > 0) & (np.abs(col - med).max(axis=-1) < NEAR)
        wi = np.where(near, Wt[i].astype(np.float32), 0)
        acc += col * wi[..., None]
        wsum += wi
        seen += near
    raw = np.clip(acc / np.maximum(wsum, 1e-6)[..., None], 0, 255)
    got = wsum > 0

    # patches of ground unlike the ground mostly: far more colourful, or far lighter or darker. Pads, mostly
    pads = 0.0
    ground = got & on_ground
    if ground.sum() >= 200:
        lab = cv2.cvtColor(raw.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
        chroma, light = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128), lab[..., 0]
        odd = np.zeros(got.shape, bool)
        for value, least in ((chroma, 14.0), (light, 45.0)):
            usual = float(np.median(value[ground]))
            spread = 1.4826 * float(np.median(np.abs(value[ground] - usual)))
            odd |= (value > usual + max(VIVID * spread, least)) | ((value is light) & (value < usual - max(VIVID * spread, least)))
        odd &= ground
        if odd.any():
            odd = cv2.dilate(odd.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & on_ground
            pads = float((odd & got).sum() / max(1, ground.sum()))
            got &= ~odd
    seen = np.where(got, seen, 0)
    band = (lat > math.radians(BAND_DEG[0])) & (lat < math.radians(BAND_DEG[1]))
    share = float(got[band].mean())
    if share < MIN_SEEN:
        raise Unusable(f"its photos show only {share:.0%} of what's round the rock")

    # what wasn't seen: from what's round it near by, and further off from its latitude's colours all the way round;
    # what one photo alone saw counts for less, so that its outline doesn't show
    sure = np.clip((seen + 1) / 3.0, 0, 1) * got
    rings = _ground_below(_rings(raw, sure), raw, sure, on_ground)
    rings = np.broadcast_to(rings[:, None, :], raw.shape)
    sigma = BLUR_DEG / (360 / width)
    reach = np.clip(_blur(sure.astype(np.float32), 1.5 * sigma) * 1.6, 0, 1)[..., None]
    out = fill(raw, sure.astype(np.float32)) * reach + rings * (1 - reach)
    out = _blur(_even_ground(out, X, on_ground, bowl), sigma)
    log(f"bowl: {len(names)} photo(s) used" + (f", {len(left_out)} left out" if left_out else "")
        + f"; {share:.0%} of what's round the rock seen" + (f"; {pads:.0%} of the ground taken out as pads" if pads else ""))
    return {"rgb": np.clip(out, 0, 255).astype(np.uint8), "raw": raw.astype(np.uint8), "seen": seen, "used": names, "left_out": left_out,
            "pads": round(pads, 4), "share": round(share, 4)}


def make(mesh_dir: Path, photos: Path, masks: Path | None = None, out_dir: Path | None = None, log: Log = print,
         width: int = WIDTH) -> dict:
    """Make a mesh's bowl: FILE and RECORD in out_dir (the mesh's own folder by default). Returns RECORD's contents.

    Args:
        photos, masks: the project's photos and people masks (masks may be None, or lack some).
        width: the picture's.

    Raises:
        Unusable: there's nothing to make it from, or too little: RECORD isn't written (none() does that).
    """
    import numpy as np
    from PIL import Image
    t0 = time.time()
    out_dir = out_dir or mesh_dir
    try:
        cams = json.loads((mesh_dir / "cameras.json").read_text())
    except (OSError, ValueError) as e:
        raise Unusable("its photos' places weren't kept") from e
    cams = sorted((c for c in cams if c.get("lens") and (photos / c["name"]).is_file()), key=lambda c: c["name"])
    if len(cams) < MIN_PHOTOS:
        raise Unusable(f"only {len(cams)} of its placed photos are here")
    V = mesh_points(mesh_dir)
    centres = np.array([-rotation(c["q"]).T @ np.asarray(c["t"], float) for c in cams])
    try:
        mpu = float(json.loads((mesh_dir / "scale.json").read_text()).get("metres_per_unit") or 0) or None
    except (OSError, ValueError, TypeError, AttributeError):
        mpu = None
    bowl = shape(V, centres, mpu)
    got = paint(cams, photos, masks if masks and masks.is_dir() else None, V, bowl, log, width)
    tmp = out_dir / (FILE + ".partial")
    Image.fromarray(got["rgb"], "RGB").save(tmp, "WEBP", quality=82, method=4)
    tmp.replace(out_dir / FILE)
    record = {"version": VERSION, "made": time.time(), "seconds": round(time.time() - t0, 1),
              "width": got["rgb"].shape[1], "height": got["rgb"].shape[0], "blur_deg": BLUR_DEG, "top": TOP,
              **{k: bowl[k] for k in ("centre", "ground", "radius", "eye")},
              "photos": len(cams), "used": got["used"], "left_out": got["left_out"], "seen": got["share"], "pads": got["pads"]}
    _write(out_dir, record)
    return record


def none(mesh_dir: Path, why: str) -> dict:
    """Record that a mesh has no bowl and why, so that it isn't tried again until VERSION changes or it's asked for."""
    f = mesh_dir / FILE
    if f.exists():
        f.unlink()
    record = {"version": VERSION, "made": time.time(), "none": why}
    _write(mesh_dir, record)
    return record


def _write(folder: Path, record: dict) -> None:
    tmp = folder / (RECORD + ".partial")
    tmp.write_text(json.dumps(record))
    tmp.replace(folder / RECORD)


def load(mesh_dir: Path) -> dict | None:
    """A mesh's RECORD, or None if it has none."""
    try:
        record = json.loads((mesh_dir / RECORD).read_text())
        return record if isinstance(record, dict) else None
    except (OSError, ValueError):
        return None


def shown(mesh_dir: Path) -> dict | None:
    """What the viewer needs of a mesh's bowl, if it has one to draw: where it is, and the eye its picture is seen from."""
    record = load(mesh_dir)
    if not record or record.get("none") or not (mesh_dir / FILE).is_file():
        return None
    try:
        out = {"centre": [float(x) for x in record["centre"]], "ground": float(record["ground"]), "radius": float(record["radius"]),
               "eye": [float(x) for x in record["eye"]], "top": float(record.get("top") or TOP)}
    except (KeyError, TypeError, ValueError):
        return None
    numbers = [*out["centre"], out["ground"], out["radius"], *out["eye"], out["top"]]
    if len(out["centre"]) != 2 or len(out["eye"]) != 3 or not all(math.isfinite(x) for x in numbers) or out["radius"] <= 0 or out["top"] <= 0:
        return None
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mesh_dir", type=Path)
    ap.add_argument("photos", type=Path)
    ap.add_argument("--masks", type=Path, help="the project's masks/ (by default, beside photos/)")
    ap.add_argument("--out", type=Path, help="the folder to write it in (by default the mesh's)")
    a = ap.parse_args()
    masks = a.masks or (a.photos.parent / "masks")
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
    try:
        record = make(a.mesh_dir, a.photos, masks if masks.is_dir() else None, a.out)
    except Unusable as e:
        raise SystemExit(f"no bowl: {e}")
    print(json.dumps({k: v for k, v in record.items() if k not in ("used", "left_out")}))
    for name, why in record["left_out"].items():
        print(f"  left out: {name}: {why}")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
