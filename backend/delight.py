"""A mesh's photos' own light taken out of its textures, so that the viewer's Sun mode can light them afresh (its
"Relit", frontend/sun.js): the sun and shade the photos were taken in are in the textures, and under a sun that moves
they're lit twice, a shadow staying where the camera saw it. No texture is changed: what's made is a second picture
of each texture image the viewer shows, the same but for its light (each pixel as it would be in full light), kept
beside the mesh's copies, which only Sun mode's Relit draws.

How: the mesh is drawn from a few views (its photos' cameras, and rings round it), and a single-image model
(Marigold-IID-Lighting) says what light each view's surface was in. Its levels are right and its edges soft, so where
its shading changes fast (the edge of a shadow) the view's own steps are taken as the light's, and the whole put
together again from its steps. The light's colour is read off where a cast shadow crosses a flat face, and carried to
other shade by how dark it is and which way it faces; only light bluer than the sun's is corrected (a warmer shade,
lit off the ground, can't be told from warmer rock). All that is worked out over the mesh's textures at a size that
bounds the work (the survey: sizes()). Then every texture the viewer shows, at the size it shows it, has each of its
texels' light read from the views where that texel is on the mesh (picture()): the mesh's own images, and the
textures its tiles (tiles.py) and baked copies (copybake.py) have of their own. A texel brighter than a view made of
where it is, at a shadow's edge, is in more light than the view could tell (finer()): the lit lip of a dark crack
kept as bright as the rock beside it, where it was a rim of white before. design.md, "The photos' light taken out",
has what was tried and what's left of the shadows.

No OpenGL (the machines' image has none): the mesh is drawn by torch, each face's pixels found among those of its
bounding box, the nearest kept. The model is run by its UNet and VAE alone (diffusers), with the embedding of its
empty prompt kept here (PROMPT), so that neither its text encoder nor transformers is needed.

  packed/delit/delit.json       {version, key (what it was made from: server.delit_source()), made, views, seconds,
                                images: {a texture image's name as its GLBs have it: {file, size, smaller: {side: file}}}}
  packed/delit/g<n>.jpg         a texture with its light taken out, at the texture's own size, or texcopies.py's
                                copy of it at 2048 a side where it's larger; BASE of its brightness in full light, as sRGB
  packed/delit/g<n>-<side>.jpg  the same at each smaller size the viewer shows the texture (texcopies.py's sides)

    python3 delight.py MESH_DIR OUT_DIR      (a mesh's folder as the server keeps it; for trying it out)
"""
from __future__ import annotations

import base64
import json
import math
import subprocess
import time
from pathlib import Path
from typing import Callable

VERSION = 1
DIR = "delit"                   # in glbpack.DIR, beside the mesh's copies (backups leave it out, as they do those)
RECORD = "delit.json"
BASE = 0.5                      # a delit picture's share of its texture's brightness in full light: what full light makes brighter than white still fits (sun.js's BASE)
HI = math.log(16.0)             # a texel is raised 16 times at most
QUALITY = 90                    # its JPEGs', as the textures' copies' (texcopies.py)
TEXELS = 9_000_000              # texels the light is worked out over, of all a mesh's images together (the survey)
SIDE_MOST = 2048                # a delit picture's side at most: what the viewer shows of a texture, but for the sharpest of the largest
SIDE_LEAST = 16
SIDES = (256, 512, 1024)        # the smaller sizes the viewer shows a texture at (texcopies.SHRINK_SIDES under SIDE_MOST)
AT_ONCE = 6_000_000             # texels whose light is read from the views together
IMAGES_MOST = 120               # a mesh with more texture images than this has none made
FACES_MOST = 12_000_000         # nor one with more faces
COLOUR_SIDE = 2048              # the textures' copies (texcopies.py) the views are drawn from, and the delit pictures made of
VIEW_PX = 1536                  # a view's longer side
VIEWS_MOST = 24
MODEL = "prs-eth/marigold-iid-lighting-v1-1"        # CreativeML Open RAIL++-M
MODEL_AT = "08c3930bb641abf786ba44ce92547507ebefbc16"      # the commit of it tried (Dec 2026)
MODEL_SIDE, MODEL_STEPS = 768, 4
GPU_MB = 6000                   # what it needs of a GPU: torch held 4.8 GB for a mesh of 1.9M faces, 5.3 for one of 7.6M
PROMPT = Path(__file__).with_name("delight_prompt.json")       # the model's empty prompt, embedded (2 x 1024 float16)
LACKED = "this machine's image hasn't diffusers or torch, which taking the light out of textures needs"
NO_GPU = "taking the light out of textures needs a GPU, and this machine's isn't to be had"
GPU_FULL = "this machine's GPU ran out of memory as the light was taken out of textures (others use it too)"
LUM = (0.2126, 0.7152, 0.0722)
DARK = 2e-3                     # a texture's luminance (linear) counted as no less than this, where its log is taken
FACES = (-0.6, 0.0, 0.6)        # which way a surface faces, by how far up its normal points: down, sideways, up

Log = Callable[[str], None]


def available() -> bool:
    import importlib.util
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "diffusers", "cv2", "scipy", "numpy", "PIL"))


def files(rec: dict) -> list[str]:
    """Every picture a record names: each image's, and its smaller copies."""
    out = []
    for i in (rec.get("images") or {}).values():
        out += [str(i.get("file")), *(str(f) for f in (i.get("smaller") or {}).values())]
    return out


def record(mesh_dir: Path) -> dict | None:
    """What a mesh's kept delit pictures were made from and when (delit.json), if it has them whole."""
    d = mesh_dir / "packed" / DIR
    try:
        rec = json.loads((d / RECORD).read_text())
    except (OSError, ValueError):
        return None
    if rec.get("version") != VERSION or not all((d / f).is_file() for f in files(rec)):
        return None
    return rec


def sizes(images: dict[str, list[int]], budget: int = TEXELS, most: int = SIDE_MOST) -> dict[str, list[int]]:
    """The size each texture image is surveyed at ({name: [w, h]}), given the images' own: all smaller by the same
    share, so that together they're within the budget and none is over `most` a side."""
    total = sum(w * h for w, h in images.values()) or 1
    s = min(1.0, math.sqrt(budget / total), *(most / max(w, h) for w, h in images.values()))
    return {n: [max(SIDE_LEAST, round(w * s)), max(SIDE_LEAST, round(h * s))] for n, (w, h) in images.items()}


def smaller(w: int, h: int) -> dict[int, list[int]]:
    """The smaller sizes a picture of w x h is also kept at ({side: [w, h]}), as texcopies.shrink_texture() sizes a
    texture's copies: the viewer shows a texture at those, and its delit picture with it."""
    size = max(w, h)
    return {side: [max(1, round(w * side / size)), max(1, round(h * side / size))] for side in SIDES if side < size}


# ---- pictures: small helpers on numpy arrays ------------------------------------------------------------------------

def smooth_fill(img, hit):
    """Values (h, w, c) carried smoothly into pixels that have none (pull-push with linear upsampling)."""
    import cv2
    import numpy as np
    x = np.where(hit[..., None], img, 0).astype(np.float32)
    w = hit.astype(np.float32)
    levels = []
    while min(w.shape) > 1:
        levels.append((x, w))
        h2, w2 = (w.shape[0] + 1) // 2, (w.shape[1] + 1) // 2
        xs = cv2.resize(x, (w2, h2), interpolation=cv2.INTER_AREA).reshape(h2, w2, -1)
        ws = cv2.resize(w, (w2, h2), interpolation=cv2.INTER_AREA)
        x = np.where(ws[..., None] > 1e-6, xs / np.maximum(ws[..., None], 1e-6), 0).astype(np.float32)
        w = (ws > 1e-6).astype(np.float32)
    for y, wy in reversed(levels):
        up = cv2.resize(x, (y.shape[1], y.shape[0]), interpolation=cv2.INTER_LINEAR).reshape(y.shape)
        x = np.where(wy[..., None] > 0, y, up)
    return x


def blur(x, sigma: float, v=None):
    """A Gaussian mean of x (h, w), over valid pixels only if v (h, w, 0 or 1) is given."""
    import cv2
    import numpy as np
    if v is None:
        return cv2.GaussianBlur(x, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)
    n = np.maximum(cv2.GaussianBlur(v, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE), 1e-6)
    return cv2.GaussianBlur(x * v, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE) / n


def integrate(gx, gy, anchor=None, scale: float = 60.0):
    """The picture whose steps from pixel to pixel are nearest those given (least squares). gx[i, j] is the step
    from (i, j) to (i, j + 1), gy[i, j] to (i + 1, j); each one's last column or row isn't used. With an anchor
    (h, w) it's also held to that picture's levels, over lengths beyond `scale` pixels; without, it's known only up
    to a constant, set to a mean of 0."""
    import numpy as np
    from scipy.fft import dctn, idctn
    h, w = gx.shape
    div = np.zeros((h, w), np.float64)
    div[:, :-1] += gx[:, :-1]
    div[:, 1:] -= gx[:, :-1]
    div[:-1, :] += gy[:-1, :]
    div[1:, :] -= gy[:-1, :]
    lam = (2 * np.cos(np.pi * np.arange(h) / h) - 2)[:, None] + (2 * np.cos(np.pi * np.arange(w) / w) - 2)[None, :]
    if anchor is None:
        lam[0, 0] = 1
        f = dctn(div, type=2, norm="ortho") / lam
        f[0, 0] = 0
    else:
        hold = 1.0 / scale ** 2
        f = (hold * dctn(anchor.astype(np.float64), type=2, norm="ortho") - dctn(div, type=2, norm="ortho")) / (hold - lam)
    return idctn(f, type=2, norm="ortho").astype(np.float32)


def steps(x):
    """A picture's steps to the right and down, as integrate() takes them."""
    import numpy as np
    gx, gy = np.zeros_like(x), np.zeros_like(x)
    gx[:, :-1] = x[:, 1:] - x[:, :-1]
    gy[:-1, :] = x[1:, :] - x[:-1, :]
    return gx, gy


def both(m):
    """A mask (or a weight) of pixels as one of steps: the lesser of each step's two ends."""
    import numpy as np
    mx, my = np.zeros_like(m), np.zeros_like(m)
    mx[:, :-1] = np.minimum(m[:, 1:], m[:, :-1])
    my[:-1, :] = np.minimum(m[1:, :], m[:-1, :])
    return mx, my


def to_linear(a):
    """sRGB (0-255) as linear light (0-1)."""
    import numpy as np
    a = np.asarray(a, np.float32) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(x):
    """Linear light (0-1, more is cut off) as sRGB (0-255, uint8)."""
    import numpy as np
    x = np.clip(x, 0, 1)
    return (np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255 + 0.5).astype(np.uint8)


# ---- drawing the mesh without OpenGL ---------------------------------------------------------------------------------

class Camera:
    """A pinhole camera: X_cam = R X + t, looking along +Z, x right, y down (COLMAP's)."""

    def __init__(self, R, t, f: float, cx: float, cy: float, w: int, h: int, name: str = ""):
        import numpy as np
        self.R, self.t, self.f, self.cx, self.cy, self.w, self.h, self.name = np.asarray(R, np.float64), np.asarray(t, np.float64), f, cx, cy, int(w), int(h), name

    @classmethod
    def of(cls, rec: dict) -> "Camera":
        """One of cameras.json's: its lens's distortion is left out (it's a place to look from, no more)."""
        import numpy as np
        p, w, x, y, z = rec["lens"]["params"], *rec["q"]
        f, cx, cy = (p[0], p[1], p[2]) if rec["lens"]["model"] in (0, 2, 3) else (0.5 * (p[0] + p[1]), p[2], p[3])
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]], np.float64)
        return cls(R, rec["t"], f, cx, cy, rec["lens"]["width"], rec["lens"]["height"], rec.get("name", ""))

    @classmethod
    def placed(cls, cameras: list[dict] | None) -> "list[Camera]":
        """cameras.json's cameras that can be looked from: those kept with their lens. The first meshes' (before Nov
        2026) have only where each photo was, and are looked at from the rings round them alone."""
        got = []
        for rec in cameras or []:
            try:
                cam = cls.of(rec)
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if cam.R.shape == (3, 3) and cam.t.shape == (3,) and cam.f > 0 and cam.w > 0 and cam.h > 0:
                got.append(cam)
        return got

    @classmethod
    def look(cls, eye, target, fov: float, side: int, name: str = "") -> "Camera":
        import numpy as np
        eye, target = np.asarray(eye, np.float64), np.asarray(target, np.float64)
        z = target - eye
        z /= np.linalg.norm(z)
        x = np.cross(z, (0.0, 1.0, 0.0))
        x /= np.linalg.norm(x)
        R = np.stack([x, np.cross(z, x), z])
        return cls(R, -R @ eye, 0.5 * side / math.tan(math.radians(fov) / 2), side / 2, side / 2, side, side, name)

    def scaled(self, longest: int, grain: int = 16) -> "Camera":
        """It with its longer side `longest` pixels, and both sides whole numbers of `grain` (cut at the right and bottom)."""
        s = longest / max(self.w, self.h)
        w, h = max(grain, round(self.w * s) // grain * grain), max(grain, round(self.h * s) // grain * grain)
        return Camera(self.R, self.t, self.f * s, self.cx * s, self.cy * s, w, h, self.name)

    @property
    def centre(self):
        return -self.R.T @ self.t


def raster(xy, F, w: int, h: int, d=None, ids=None, room: int = 4_000_000):
    """Which face covers each pixel's centre: (h, w) int64, -1 where none does.

    Args:
        xy: (n, 2) the vertices' places in pixels (a pixel's centre is at its number and a half).
        F: (m, 3) int64 faces.
        d: (n,) the vertices' depths, in whatever goes evenly across the picture (for a camera, -1 / z): the face
            nearest (least) at a pixel is kept. None: any one that covers it (a texture's layout, where none overlap).
        ids: (m,) what to call each face, if not its number.
        room: the most pixels looked at at once.
    """
    import torch
    dev, big, low = xy.device, torch.iinfo(torch.int64).max, (1 << 31) - 1
    out = torch.full((h * w,), big, dtype=torch.int64, device=dev)
    a, b, c = xy[F[:, 0]], xy[F[:, 1]], xy[F[:, 2]]
    lo, hi = torch.minimum(torch.minimum(a, b), c), torch.maximum(torch.maximum(a, b), c)
    x0, x1 = torch.ceil(lo[:, 0] - 0.5).clamp_(0, w).long(), torch.floor(hi[:, 0] - 0.5).clamp_(-1, w - 1).long()
    y0, y1 = torch.ceil(lo[:, 1] - 0.5).clamp_(0, h).long(), torch.floor(hi[:, 1] - 0.5).clamp_(-1, h - 1).long()
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    keep = torch.nonzero((x1 >= x0) & (y1 >= y0) & (area.abs() > 1e-12) & torch.isfinite(area))[:, 0]
    if len(keep):
        a, b, c, x0, x1, y0, y1, area = a[keep], b[keep], c[keep], x0[keep], x1[keep], y0[keep], y1[keep], area[keep]
        name = keep if ids is None else ids[keep]
        if d is not None:
            dv = d[F[keep]].double()
            d0 = dv.min()
            dv = (dv - d0) / (dv.max() - d0).clamp_min(1e-30)
        # faces by the size of their boxes, in powers of two each way, so that each lot's boxes are looked at as one block
        kx = torch.ceil(torch.log2((x1 - x0 + 1).float())).long()
        ky = torch.ceil(torch.log2((y1 - y0 + 1).float())).long()
        order = torch.argsort(kx * 64 + ky)
        kinds, counts = torch.unique_consecutive((kx * 64 + ky)[order], return_counts=True)
        at = 0
        for kind, count in zip(kinds.tolist(), counts.tolist()):
            W, H = 1 << (kind // 64), 1 << (kind % 64)
            ox, oy = torch.arange(W, device=dev)[None, None, :], torch.arange(H, device=dev)[None, :, None]
            each = max(1, room // (W * H))
            for i in range(at, at + count, each):
                s = order[i:min(i + each, at + count)]
                px, py = x0[s, None, None] + ox, y0[s, None, None] + oy
                X, Y = px.float() + 0.5, py.float() + 0.5
                ax, ay, ar = a[s, 0, None, None], a[s, 1, None, None], area[s, None, None]
                l1 = ((X - ax) * (c[s, 1, None, None] - ay) - (Y - ay) * (c[s, 0, None, None] - ax)) / ar
                l2 = ((b[s, 0, None, None] - ax) * (Y - ay) - (b[s, 1, None, None] - ay) * (X - ax)) / ar
                inside = (l1 >= -1e-5) & (l2 >= -1e-5) & (l1 + l2 <= 1 + 1e-5) & (px <= x1[s, None, None]) & (py <= y1[s, None, None])
                key = name[s, None, None].expand_as(inside)[inside]
                if d is not None:
                    z = dv[s, 0, None, None] + l1 * (dv[s, 1, None, None] - dv[s, 0, None, None]) + l2 * (dv[s, 2, None, None] - dv[s, 0, None, None])
                    key = ((z[inside].clamp_(0, 1) * low).long() << 31) | key
                out.scatter_reduce_(0, (py * w + px)[inside], key, "amin", include_self=True)
            at += count
    return torch.where(out == big, torch.full_like(out, -1), out & low).view(h, w)


def _weights(xy, tri, xs, ys):
    """Each pixel's place in its face (corners xy[tri], (k, 3)): the weights of its three corners, (k, 3)."""
    import torch
    a, b, c = xy[tri[:, 0]], xy[tri[:, 1]], xy[tri[:, 2]]
    X, Y = xs.float() + 0.5, ys.float() + 0.5
    ar = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    ar = torch.where(ar.abs() > 1e-12, ar, torch.full_like(ar, 1e-12))
    l1 = (((X - a[:, 0]) * (c[:, 1] - a[:, 1]) - (Y - a[:, 1]) * (c[:, 0] - a[:, 0])) / ar).clamp(0, 1)
    l2 = (((b[:, 0] - a[:, 0]) * (Y - a[:, 1]) - (b[:, 1] - a[:, 1]) * (X - a[:, 0])) / ar).clamp(0, 1)
    l0 = (1 - l1 - l2).clamp(0, 1)
    l = torch.stack([l0, l1, l2], 1)
    return l / l.sum(1, keepdim=True).clamp_min(1e-9)


class Mesh:
    """A mesh's faces as one, on the device: positions P (n, 3), texture coordinates U (n, 2), faces F (m, 3), each
    face's image (which, an index into images), and normals N (n, 3) smooth across its texture patches' edges
    (OpenMVS splits a vertex wherever its texture coordinates do). host: the same as numpy, with the faces its
    cleanup hides, as its copies are made of them (copybake.py), and for each face whether it's blank: no photo saw
    it, so TextureMesh points it at one pixel of its empty grey (pipeline.py's --empty-color), and it has no area in
    its image. Those are no photograph and have no light to take out: 1.6% of Unnamed V0's faces, round its edges."""

    def __init__(self, src: Path, hidden=None, dev: str | None = None):
        """hidden: a bool for each of src's faces, True for one the viewer doesn't show (a stray piece its cleanup hides)."""
        import numpy as np
        import torch

        import copybake
        self.dev = dev or ("cuda" if torch.cuda.is_available() else "cpu")
        P, U, F, which, self.images = copybake._read(src)
        e1, e2 = U[F[:, 1]] - U[F[:, 0]], U[F[:, 2]] - U[F[:, 0]]
        self.host = (P, U, F, which, np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) < 1e-12)
        if hidden is not None and len(hidden) == len(F) and not hidden.all():
            F, which = F[~hidden], which[~hidden]
        self.P, self.U = torch.from_numpy(np.ascontiguousarray(P)).to(self.dev), torch.from_numpy(np.ascontiguousarray(U)).to(self.dev)
        self.F, self.which = torch.from_numpy(F).to(self.dev), torch.from_numpy(which.astype(np.int64)).to(self.dev)
        _, inv = torch.unique(self.P, dim=0, return_inverse=True)
        a = self.P[self.F[:, 0]]
        self.fn = torch.linalg.cross(self.P[self.F[:, 1]] - a, self.P[self.F[:, 2]] - a)       # each face's normal, its length twice its area
        N = torch.zeros(int(inv.max()) + 1, 3, device=self.dev)
        for k in range(3):
            N.index_add_(0, inv[self.F[:, k]], self.fn)
        self.N = (N / N.norm(dim=1, keepdim=True).clamp_min(1e-20))[inv]
        self.area = float(self.fn.norm(dim=1).sum()) / 2
        used = self.P[torch.unique(self.F)]
        lo, hi = used.min(0).values, used.max(0).values
        self.centre, self.radius = ((lo + hi) / 2).cpu().numpy().astype(np.float64), float((hi - lo).norm()) / 2
        self.levels = None

    def textures(self, files: dict[str, Path], side: int = COLOUR_SIDE) -> None:
        """Its images read (each from the file given for its name), at `side` at most, with all their smaller
        sizes: one long row of pixels, and where each image's each size starts in it."""
        import numpy as np
        import torch
        import torch.nn.functional as TF
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None       # our own files
        rows, table, at = [], [], 0
        for name in self.images:
            with Image.open(files[name]) as im:
                im = im.convert("RGB")
                if max(im.size) > side:
                    s = side / max(im.size)
                    im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
                x = torch.from_numpy(np.asarray(im).copy()).to(self.dev).permute(2, 0, 1)[None].float()
            mine = []
            while True:
                h, w = x.shape[2:]
                mine.append((at, w, h))
                rows.append(x[0].permute(1, 2, 0).reshape(-1, 3).round().clamp(0, 255).to(torch.uint8))
                at += w * h
                if min(w, h) < 2:
                    break
                x = TF.avg_pool2d(x, 2, ceil_mode=True, count_include_pad=False)
            table.append(mine)
        deep = max(len(m) for m in table)
        self.levels = torch.tensor([m + [m[-1]] * (deep - len(m)) for m in table], dtype=torch.int64, device=self.dev)    # (images, sizes, 3)
        self.pixels = torch.cat(rows)

    def picture(self, t: int):
        """Image t as read (textures()), linear: (h, w, 3) on the device."""
        import torch
        at, w, h = (int(v) for v in self.levels[t, 0])
        x = self.pixels[at:at + w * h].reshape(h, w, 3).float() / 255
        return torch.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)

    def _colour(self, t, level, uv):
        """The textures' colours (k, 3 float, 0-255) at uv of image t's size `level`, between its four nearest pixels."""
        import torch
        at, w, h = self.levels[t, level].unbind(1)
        x, y = uv[:, 0] * w - 0.5, uv[:, 1] * h - 0.5
        x0, y0 = torch.minimum(x.floor().clamp_min(0).long(), (w - 2).clamp_min(0)), torch.minimum(y.floor().clamp_min(0).long(), (h - 2).clamp_min(0))
        x1, y1 = torch.minimum(x0 + 1, w - 1), torch.minimum(y0 + 1, h - 1)
        fx, fy = (x - x0).clamp(0, 1)[:, None], (y - y0).clamp(0, 1)[:, None]
        got = lambda yy, xx: self.pixels[at + yy * w + xx].float()  # noqa: E731
        return (got(y0, x0) * (1 - fx) + got(y0, x1) * fx) * (1 - fy) + (got(y1, x0) * (1 - fx) + got(y1, x1) * fx) * fy

    def render(self, cam: Camera, colour: bool = True) -> dict:
        """The mesh from a camera, as numpy: {hit (h, w) bool, front (h, w) bool: its outer side is what shows, z (h, w)
        the depth along the view (0 where nothing), and with colour: color (h, w, 3) float 0-255, nrm (h, w, 3)}."""
        import numpy as np
        import torch
        dev, w, h = self.dev, cam.w, cam.h
        R, t = torch.tensor(cam.R, dtype=torch.float32, device=dev), torch.tensor(cam.t, dtype=torch.float32, device=dev)
        C = self.P @ R.T + t
        near = 0.002 * self.radius
        zc = C[:, 2].clamp_min(near)
        xy = cam.f * C[:, :2] / zc[:, None] + torch.tensor([cam.cx, cam.cy], dtype=torch.float32, device=dev)
        ok = torch.nonzero((C[:, 2][self.F] > near).all(1))[:, 0]
        face = raster(xy, self.F[ok], w, h, -1.0 / zc, ok)
        ys, xs = torch.nonzero(face >= 0, as_tuple=True)
        f = face[ys, xs]
        tri = self.F[f]
        l = _weights(xy, tri, xs, ys) / zc[tri]
        z = 1.0 / l.sum(1).clamp_min(1e-20)
        l = l * z[:, None]        # the corners' weights as they are on the surface, not on the screen
        eye = torch.tensor(cam.centre, dtype=torch.float32, device=dev)
        out = {"hit": np.zeros((h, w), bool), "front": np.zeros((h, w), bool), "z": np.zeros((h, w), np.float32)}
        ys_, xs_ = ys.cpu().numpy(), xs.cpu().numpy()
        out["hit"][ys_, xs_] = True
        out["front"][ys_, xs_] = ((self.fn[f] * (eye - self.P[tri[:, 0]])).sum(1) > 0).cpu().numpy()
        out["z"][ys_, xs_] = z.cpu().numpy()
        if colour:
            out["nrm"] = np.zeros((h, w, 3), np.float32)
            out["nrm"][ys_, xs_] = (self.N[tri] * l[..., None]).sum(1).cpu().numpy()
            uv3 = self.U[tri]
            uv, img = (uv3 * l[..., None]).sum(1), self.which[f]
            # how many of the texture's pixels a pixel here covers, for which of its sizes to read
            a, b, c = xy[tri[:, 0]], xy[tri[:, 1]], xy[tri[:, 2]]
            on_screen = ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])).abs().clamp_min(1e-9)
            e1, e2 = uv3[:, 1] - uv3[:, 0], uv3[:, 2] - uv3[:, 0]
            size = self.levels[img, 0]
            in_texture = (e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).abs() * size[:, 1] * size[:, 2]
            level = (0.5 * torch.log2((in_texture / on_screen).clamp_min(1.0))).clamp(0, self.levels.shape[1] - 1)
            l0 = level.floor().long()
            share = (level - l0)[:, None]
            col = self._colour(img, l0, uv) * (1 - share) + self._colour(img, (l0 + 1).clamp_max(self.levels.shape[1] - 1), uv) * share
            out["color"] = np.zeros((h, w, 3), np.float32)
            out["color"][ys_, xs_] = col.cpu().numpy()
        return out

    def layout(self, t: int, w: int, h: int):
        """Image t's own layout at w x h: for each of its pixels that a face covers, where on the mesh it is:
        (ys, xs: numpy int32, positions (k, 3), normals (k, 3))."""
        import torch
        mine = torch.nonzero(self.which == t)[:, 0]
        xy = self.U * torch.tensor([w, h], dtype=torch.float32, device=self.dev)
        face = raster(xy, self.F[mine], w, h, None, mine)
        ys, xs = torch.nonzero(face >= 0, as_tuple=True)
        tri = self.F[face[ys, xs]]
        l = _weights(xy, tri, xs, ys)[..., None]
        N = (self.N[tri] * l).sum(1)
        return ys.cpu().numpy().astype("int32"), xs.cpu().numpy().astype("int32"), (self.P[tri] * l).sum(1), N / N.norm(dim=1, keepdim=True).clamp_min(1e-9)

    def blanks(self, t: int, w: int, h: int):
        """The pixels of image t, at w x h, that its blank faces are drawn with (ys, xs: numpy): the four round where
        each points, and those beside them."""
        import numpy as np
        _, U, F, which, blank = self.host
        uv = np.unique(U[F[blank & (which == t), 0]], axis=0)
        x, y, d = np.floor(uv[:, 0] * w - 0.5).astype(np.int64), np.floor(uv[:, 1] * h - 0.5).astype(np.int64), np.arange(-1, 3)
        ys, xs = np.broadcast_arrays(np.clip(y[:, None, None] + d[:, None], 0, h - 1), np.clip(x[:, None, None] + d[None, :], 0, w - 1))
        return ys.ravel(), xs.ravel()


class Spots:
    """Points of a mesh's surface whose light is wanted: where each is (P) and which way it faces (N), on the device,
    and how bright its texture is there (L: the log of its luminance, brightness()'s; None where that isn't to count)."""

    def __init__(self, dev: str, P, N, L=None):
        self.dev, self.P, self.N, self.L, self.n = dev, P, N, L, len(P)

    def project(self, cam: Camera, zmap, tol: float = 0.01, only=None):
        """Where each spot falls in a view and how much the view counts for it: (grid (1, n, 1, 2) in [-1, 1],
        weight (n,), the size of a pixel of the view there (n,)). only: of these spots alone (indices)."""
        import torch
        import torch.nn.functional as TF
        dev = self.dev
        P, N = (self.P, self.N) if only is None else (self.P[only], self.N[only])
        R, t = torch.tensor(cam.R, dtype=torch.float32, device=dev), torch.tensor(cam.t, dtype=torch.float32, device=dev)
        C = P @ R.T + t
        z = C[:, 2]
        gx = (cam.f * C[:, 0] / z.clamp_min(1e-9) + cam.cx) / cam.w * 2 - 1
        gy = (cam.f * C[:, 1] / z.clamp_min(1e-9) + cam.cy) / cam.h * 2 - 1
        inside = (z > 0) & (gx.abs() < 1) & (gy.abs() < 1)
        grid = torch.stack([gx, gy], 1)[None, :, None, :]
        zs = TF.grid_sample(torch.as_tensor(zmap, device=dev)[None, None], grid, mode="nearest", align_corners=False)[0, 0, :, 0]
        to = torch.tensor(cam.centre, dtype=torch.float32, device=dev) - P
        cos = (N * to).sum(1) / to.norm(dim=1).clamp_min(1e-9)
        seen = inside & (zs > 0) & ((zs - z).abs() < tol * z + 1e-4) & (cos > 0.15)
        edge = torch.minimum(1 - gx.abs(), 1 - gy.abs()).clamp(0, 0.08) / 0.08
        return grid, torch.where(seen, cos.clamp(0, 1) * edge, torch.zeros_like(cos)), z.clamp_min(1e-9) / cam.f

    def sample(self, img, grid):
        """An (h, w, c) picture's values at spots' places in it: (n, c)."""
        import torch
        import torch.nn.functional as TF
        t = torch.as_tensor(img, device=self.dev).permute(2, 0, 1)[None]
        return TF.grid_sample(t, grid, mode="bilinear", align_corners=False)[0, :, :, 0].T


class Texels(Spots):
    """Every pixel of a mesh's texture images that a face covers, at the sizes given, as spots; and which image's
    each is, and where in it (T, Y, X)."""

    def __init__(self, mesh: Mesh, sizes: dict[str, list[int]]):
        import numpy as np
        import torch
        P, N, L, T, Y, X = [], [], [], [], [], []
        self.names, self.shapes = list(mesh.images), {}
        for t, name in enumerate(self.names):
            w, h = sizes[name]
            ys, xs, p, n = mesh.layout(t, w, h)
            P.append(p)
            N.append(n)
            L.append(brightness(mesh.picture(t), w, h)[torch.from_numpy(ys).long().to(mesh.dev), torch.from_numpy(xs).long().to(mesh.dev)])
            T.append(np.full(len(ys), t, np.int32))
            Y.append(ys)
            X.append(xs)
            self.shapes[name] = (h, w)
        super().__init__(mesh.dev, torch.cat(P), torch.cat(N), torch.cat(L))
        self.T, self.Y, self.X = (np.concatenate(a) for a in (T, Y, X))


def brightness(picture, w: int | None = None, h: int | None = None):
    """How bright a texture is (picture: linear, (H, W, 3) on the device), at w x h where that's not its size: the
    log of its luminance, (h, w)."""
    import torch
    import torch.nn.functional as TF
    x = picture.permute(2, 0, 1)[None]
    H, W = picture.shape[:2]
    if w and h and (h, w) != (H, W):
        x = TF.interpolate(x, size=(h, w), mode="area") if h <= H and w <= W else TF.interpolate(x, size=(h, w), mode="bilinear", align_corners=False)
    return (x[0] * torch.tensor(LUM, device=x.device)[:, None, None]).sum(0).clamp_min(DARK).log()


def ring_views(mesh: Mesh, fov: float = 42.0) -> list[Camera]:
    """Cameras on rings round the mesh, looking at its middle."""
    import numpy as np
    out = []
    d = mesh.radius / math.sin(math.radians(fov) / 2) * 0.95
    for el in (8, 30, 55):
        for k in range(12 if el < 50 else 6):
            az, e = math.radians(k * (30 if el < 50 else 60) + (15 if el == 30 else 0)), math.radians(el)
            eye = mesh.centre + d * np.array([math.cos(e) * math.sin(az), math.sin(e), -math.cos(e) * math.cos(az)])
            out.append(Camera.look(eye, mesh.centre, fov, VIEW_PX, f"ring_{el}_{k}"))
    return out


def pick_views(mesh: Mesh, tex: Texels, cams: list[Camera], most: int = 16, px: int = VIEW_PX, low: int = 256, want: float = 2.0, log: Log = print) -> list[Camera]:
    """Views chosen greedily to cover the texels: each adds what it sees that isn't yet seen `want` times over. A
    view whose pixels are much bigger on the surface than the texels counts for less there."""
    import torch
    gen = torch.Generator(device=tex.dev).manual_seed(0)
    sub = torch.randperm(tex.n, device=tex.dev, generator=gen)[:min(tex.n, 300_000)]
    fine = 2.0 * math.sqrt(mesh.area / max(tex.n, 1))      # about two texels
    W, keep = [], []
    for cam in cams:
        small = cam.scaled(low)
        r = mesh.render(small, colour=False)
        hit, front = r["hit"], r["front"] & r["hit"]
        if hit.mean() < 0.15 or front.sum() < 0.8 * hit.sum():
            continue
        _, w, size = tex.project(small, r["z"], tol=0.03, only=sub)
        W.append(w * (fine / (size * max(small.w, small.h) / px)).clamp(0.1, 1.0))
        keep.append(cam)
    if not W:
        return []
    W = torch.stack(W)
    have = torch.zeros(W.shape[1], device=tex.dev)
    chosen: list[int] = []
    for _ in range(min(most, len(keep))):
        gain = (torch.clamp(have[None] + W, max=want) - have[None].clamp(max=want)).sum(1)
        gain[chosen] = -1
        k = int(gain.argmax())
        if gain[k] < 0.004 * W.shape[1]:
            break
        chosen.append(k)
        have = have + W[k]
    log(f"light: {len(chosen)} views chosen of {len(keep)} that show enough of it ({len(cams)} looked at); "
        f"{float((have > 0).float().mean()):.1%} of its texture seen, {float((have >= 1).float().mean()):.1%} well")
    return [keep[k] for k in chosen]


class Model:
    """Marigold-IID-Lighting's diffuse shading of a picture, by its UNet and VAE alone: the pipeline diffusers has
    for it wants its text encoder (and transformers), for a prompt that's always empty."""

    def __init__(self, cache: Path | None, dev: str, log: Log = print):
        import numpy as np
        import torch
        from diffusers import AutoencoderKL, DDIMScheduler, UNet2DConditionModel
        self.dev, self.type = dev, torch.float16 if dev == "cuda" else torch.float32
        log("light: loading Marigold-IID-Lighting (1.9 GB, downloaded the first time)")
        how = {"revision": MODEL_AT, **({"cache_dir": str(cache)} if cache else {})}
        whole = {"variant": "fp16", "torch_dtype": self.type, "low_cpu_mem_usage": False, **how}       # (loaded bit by bit only with accelerate, which isn't here)
        self.unet = UNet2DConditionModel.from_pretrained(MODEL, subfolder="unet", **whole).to(dev).eval()
        self.vae = AutoencoderKL.from_pretrained(MODEL, subfolder="vae", **whole).to(dev).eval()
        self.scheduler = DDIMScheduler.from_pretrained(MODEL, subfolder="scheduler", **how)
        kept = json.loads(PROMPT.read_text())
        self.prompt = torch.from_numpy(np.frombuffer(base64.b64decode(kept["data"]), kept["dtype"]).reshape(kept["shape"]).copy()).to(dev, self.type)[None]

    def shading(self, rgb, seed: int = 0):
        """A view's diffuse shading (h, w, 3 float32): linear, up to a scale. rgb: (h, w, 3) uint8, its sides whole
        numbers of 16 where its longer one is over MODEL_SIDE."""
        import torch
        import torch.nn.functional as TF
        h, w = rgb.shape[:2]
        x = torch.from_numpy(rgb).to(self.dev).permute(2, 0, 1)[None].float() / 127.5 - 1
        s = MODEL_SIDE / max(h, w)
        hs, ws = (max(8, round(h * s / 8) * 8), max(8, round(w * s / 8) * 8)) if s < 1 else (h // 8 * 8, w // 8 * 8)
        if (hs, ws) != (h, w):
            x = TF.interpolate(x, (hs, ws), mode="bilinear", antialias=True)
        with torch.no_grad():
            factor = self.vae.config.scaling_factor
            seen = self.vae.encode(x.to(self.type)).latent_dist.mode() * factor
            gen = torch.Generator(device=self.dev).manual_seed(seed)
            found = torch.randn((1, self.unet.config.out_channels, *seen.shape[2:]), generator=gen, device=self.dev, dtype=self.type)
            self.scheduler.set_timesteps(MODEL_STEPS, device=self.dev)
            for t in self.scheduler.timesteps:
                noise = self.unet(torch.cat([seen, found], 1), t, encoder_hidden_states=self.prompt, return_dict=False)[0]
                found = self.scheduler.step(noise, t, found, generator=gen).prev_sample
            # its targets are albedo, diffuse shading and what's left over, four channels each: the second is wanted
            out = self.vae.decode(found[:, 4:8] / factor, return_dict=False)[0].float().clamp(-1, 1) / 2 + 0.5
        if (hs, ws) != (h, w):
            out = TF.interpolate(out, (h, w), mode="bilinear").clamp(0, 1)
        return out[0].permute(1, 2, 0).cpu().numpy()


# ---- the light a view's surface is in --------------------------------------------------------------------------------

def view_shading(mesh: Mesh, cam: Camera, model, px: int = VIEW_PX, grain=(0.35, 5), edge=(0.025, 0.06), reach: float = 10.0,
                 hold: float = 60.0, turn=(0.06, 0.2), near: float = 3.0):
    """What light a view's surface is in: (the camera, its depths, a picture (h, w, 8), and what colour() needs to
    work the light's colour out). The picture's channels: the luminance's log shading; three for how much more or less
    of each channel the light has than its luminance (log; colour() fills them in); where that colour was read off the
    view; the log of how bright the view is thereabouts, as photographed; the log of how bright each pixel is; and how
    much the light steps there (0 to 1: within `near` pixels of where the model's shading changes fast), which the
    last two are for: finer().

    The model's shading is right in its levels and soft at its edges, and of the light's colour it says nothing
    that holds. So where its shading changes fast (the edge of a shadow), the steps of the view's own picture are
    taken as the light's: either side of such an edge the surface is taken to be the same. In luminance that's
    held to the model's levels a little way off. In colour it's done only where the surface doesn't turn (a shadow
    cast across a face, not the corner between two faces, which often differ: lichen, varnish), and the whole is
    put together again from its steps."""
    import cv2
    import numpy as np
    cam = cam.scaled(px)
    r = mesh.render(cam)
    hit = r["hit"] & r["front"]
    rgb = np.clip(smooth_fill(r["color"], hit), 0, 255).astype(np.uint8)
    lum = np.array(LUM, np.float32)
    sm = np.log(np.maximum(model.shading(rgb) @ lum, 1e-3)).astype(np.float32)
    lin = to_linear(rgb)
    L = np.log(np.maximum(lin @ lum, 1e-3)).astype(np.float32)
    v = hit.astype(np.float32)
    base = cv2.bilateralFilter(L, -1, grain[0], grain[1])
    soft = blur(sm, 2.0, v)
    g = np.hypot(cv2.Sobel(soft, cv2.CV_32F, 1, 0, ksize=3) / 8, cv2.Sobel(soft, cv2.CV_32F, 0, 1, ksize=3) / 8)
    step = np.clip((g - edge[0]) / (edge[1] - edge[0]), 0, 1)
    t = np.clip(2.5 * blur(step, reach), 0, 1) * v
    tx, ty = both(t)
    bx, by = steps(base)
    mx, my = steps(sm)
    s = integrate(tx * bx + (1 - tx) * mx, ty * by + (1 - ty) * my, sm, hold)
    # how much the surface turns about each pixel (0 flat, 0.25 for a corner of 60 degrees), and where it's one surface
    # (of the mesh's own bumps smoothed away first: its faces are rough at the scale of a pixel)
    n = np.where(hit[..., None], r["nrm"], 0).astype(np.float32)
    n = np.stack([blur(np.ascontiguousarray(n[..., c]), 0.6 * reach, v) for c in range(3)], -1)
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)
    mean = np.stack([blur(np.ascontiguousarray(n[..., c]), 1.4 * reach, v) for c in range(3)], -1)
    flat = np.clip((turn[1] - (1 - (mean ** 2).sum(-1))) / (turn[1] - turn[0]), 0, 1)
    flat = flat * flat * (3 - 2 * flat)
    z = r["z"]
    zx, zy = steps(z)
    px_, py_ = both(z)
    same = ((np.abs(zx) < 0.02 * px_) & (px_ > 0)).astype(np.float32), ((np.abs(zy) < 0.02 * py_) & (py_ > 0)).astype(np.float32)
    wx, wy = both(t * flat)
    wx, wy = wx * same[0], wy * same[1]
    seen = hit & (lin.min(-1) > 0.004)        # dark enough and a colour is only noise: taken from round about
    ch = smooth_fill(np.log(np.maximum(lin, 1e-4)) - L[..., None], seen)
    cs = [steps(cv2.bilateralFilter(np.ascontiguousarray(ch[..., c]), -1, 0.25, 5)) for c in range(3)]
    out = np.zeros(L.shape + (8,), np.float32)
    out[..., 0] = s
    out[..., 4] = np.clip(2 * blur(np.maximum(wx, wy), reach), 0, 1) * v
    out[..., 5] = np.log(np.maximum(blur(lin @ lum, 0.6 * reach, v), 1e-5))
    out[..., 6] = np.log(np.maximum(lin @ lum, DARK))
    out[..., 7] = np.clip(2.5 * blur(step, near), 0, 1) * v
    return cam, z, out, {"wx": wx, "wy": wy, "cs": cs, "up": n[..., 1].copy(), "hit": hit, "step": step}


def skyward(q, soft: float = 0.06):
    """The light's colour (..., 3, a tensor) kept only where it's bluer than full light's, as the sky's is in a shadow.
    A warmer light in the shade (thrown up from sunlit ground, say) can't be told from warmer rock, so it's left."""
    t = ((q[..., 2:3] - q[..., 0:1]) / soft).clamp(0, 1)
    return q * t * t * (3 - 2 * t)


def colour_curve(light, ref, up, least: int = 20000, log: Log = print):
    """How the light's colour goes with its level, over the mesh, for surfaces facing down, sideways and up (the
    sky lights those facing up, the ground those facing down): for each channel, the median of what was read off
    at cast shadows, by the luminance's shading (log, 0 = full light). Below the darkest level there's enough of,
    it stays as it is there. Returns (levels (b,), curves (3, b, 3)), or None with too little to go on."""
    import numpy as np
    import torch
    ok = light[:, 4] > 0.3
    if int(ok.sum()) < least:
        log(f"light: its colour is left as it is ({int(ok.sum()):,} texels at cast shadows is too few to read it from)")
        return None
    d = (light[ok, 0] - ref).cpu().numpy()
    q = light[ok, 1:4].cpu().numpy()
    u = up[ok].cpu().numpy()
    edges = np.arange(-4.0, 0.41, 0.2)
    mids = (edges[:-1] + edges[1:]) / 2
    which = np.digitize(d, edges) - 1

    def one(sel, least):
        curve = np.full((len(mids), 3), np.nan)
        for b in range(len(mids)):
            m = sel & (which == b)
            if m.sum() >= least / 40:
                curve[b] = np.median(q[m], 0)
        have = np.nonzero(~np.isnan(curve[:, 0]))[0]
        if len(have) < 3 or sel.sum() < least:
            return None
        for c in range(3):
            curve[:, c] = np.interp(np.arange(len(mids)), have, curve[have, c])      # ends held, gaps bridged
        curve = (curve + np.roll(curve, 1, 0) + np.roll(curve, -1, 0))[1:-1] / 3
        curve -= curve[np.argmin(np.abs(mids[1:-1]))]
        return skyward(torch.from_numpy(curve)).numpy().astype(np.float32)

    whole = one(np.ones(len(d), bool), least)
    if whole is None:
        log("light: its colour is left as it is (cast shadows at too few levels to read it from)")
        return None
    curves = []
    for k, name in enumerate(("down", "sideways", "up")):
        got = one((u < -0.3) if k == 0 else (u > 0.3) if k == 2 else (np.abs(u) <= 0.3), least / 2)
        curves.append(whole if got is None else got)
        log(f"light: its colour by level, on what faces {name}{'' if got is not None else ' (as on the whole)'} (log, R G B): "
            + "  ".join(f"{m:+.1f}: {a:+.2f} {b:+.2f} {c:+.2f}" for m, (a, b, c) in list(zip(mids[1:-1], curves[-1]))[::3]))
    return mids[1:-1].astype(np.float32), np.stack(curves)


def by_level(curve, level, up):
    """The light's colour (h, w, 3) a curve gives pixels at their levels, facing as they do."""
    import numpy as np
    mids, vals = curve
    u = np.clip(up, FACES[0], FACES[-1])
    out = np.zeros(level.shape + (3,), np.float32)
    for k, centre in enumerate(FACES):
        w = np.clip(1 - np.abs(u - centre) / (FACES[1] - FACES[0]), 0, 1)
        for c in range(3):
            out[..., c] += w * np.interp(level, mids, vals[k][:, c]).astype(np.float32)
    return out


def colour(view, shift: float, ref: float, curve=None, full: float = -0.3, least: float = 0.005, speck: int = 7):
    """A view's picture with the light's colour worked out: read off the view at cast shadows, and everywhere else
    going with the light's level as the mesh's curves have it, if there are any yet (so the shaded side of a
    corner gets the colour of the light that cast shadows are in). What's in full light, or nearly, has full
    light's colour by definition, so the picture is put on those pixels' level, each part by the nearest of them:
    a shadow's colour is then what its own edge says of it. (Specks that look lit, narrower than `speck` pixels
    each way, don't count: one in the middle of a shadow would take the shadow's colour for full light's.)"""
    import cv2
    import numpy as np
    cam, z, pic, more = view
    hit = more["hit"]
    level = pic[..., 0] + float(shift) - float(ref)
    f = np.zeros(level.shape + (3,), np.float32) if curve is None else by_level(curve, level, more["up"])
    out = pic.copy()
    for c in range(3):
        fx, fy = steps(f[..., c])
        out[..., 1 + c] = integrate(more["wx"] * more["cs"][c][0] + (1 - more["wx"]) * fx, more["wy"] * more["cs"][c][1] + (1 - more["wy"]) * fy)
    lit = hit & (level > full)
    lit = cv2.morphologyEx(lit.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * speck + 1, 2 * speck + 1))) > 0
    off = out[..., 1:4] - f
    if lit.sum() >= least * max(hit.sum(), 1):
        m = lit.astype(np.float32)
        soft = np.stack([blur(np.ascontiguousarray(off[..., c]), 4.0, m) for c in range(3)], -1)
        out[..., 1:4] -= np.where(lit[..., None], off, smooth_fill(soft, lit))
    else:       # nothing of it in full light: its middle level is taken for full light's, and it says nothing of the curve
        out[..., 1:4] -= np.median(off[hit], 0) if hit.any() else 0
        if curve is None:
            out[..., 4] = 0
    return cam, z, out, more


def finer(r, least: float = 0.25, full: float = 0.6):
    """How much more light (log) a texel is in than a view made of where it is, given how much brighter it is than
    the view there (r, log): all of a clear difference, none of a slight one (the rock's grain, which the views
    leave alone too), and none for a texel that's darker. A view's pixel that mixes a lit texel with shaded ones
    gives them all the light between; the lit one then showed raised with the shade, a rim of white along a crack's
    lip. A darker texel may be dark rock (a pit, a fleck of lichen) as easily as shade, so it keeps the view's."""
    r = r.clamp_min(0)
    t = ((r - least) / (full - least)).clamp(0, 1)
    return r * t * t * (3 - 2 * t)


def fuse(spots: Spots, views: list, shift=None, rounds: int = 3, full: float | None = None, log: Log = print):
    """Views' findings merged per spot: each view's shading is put on the others' level (a shift each, worked out
    here unless given), then all its pictures are averaged, counting a view less the further its shading is from
    the rest's. A spot brighter than a view has it, where the view's light steps, is in more light than the view's
    (finer()), and with the light counted as full given (the luminance's log shading), that much less of the
    shade's colour. Returns (light (n, 6), weight (n,), shifts)."""
    import torch
    dev, nc = spots.dev, 6
    if shift is not None:
        rounds, shift = 1, list(shift)
    else:
        shift = [0.0] * len(views)

    def seen(k):
        grid, w, _ = spots.project(views[k][0], views[k][1])
        s = spots.sample(views[k][2], grid)
        s[:, 0] += shift[k]
        if spots.L is not None:
            up = s[:, 7] * finer(spots.L - s[:, 6])
            if full is not None:
                deep = full - s[:, 0]
                s[:, 1:4] *= torch.where(deep > 1e-3, 1 - up / deep.clamp_min(1e-3), torch.ones_like(up)).clamp(0, 1)[:, None]
            s[:, 0] += up
        return s[:, :6], w
    m = None
    for it in range(rounds + 1):
        sw, sv = torch.zeros(spots.n, device=dev), torch.zeros(spots.n, nc, device=dev)
        for k in range(len(views)):
            s, w = seen(k)
            if m is not None and it == rounds:
                w = w * torch.exp(-((s - m)[:, 0].abs() / 0.25) ** 2)
            sw += w
            sv += w[:, None] * s
        m = sv / sw.clamp_min(1e-6)[:, None]
        if it < rounds and rounds > 1:
            for k in range(len(views)):
                s, w = seen(k)
                ok = (w > 0.2) & (sw > w + 0.2)        # seen by others too
                if int(ok.sum()) >= 100:
                    shift[k] += float((m[ok, 0] - s[ok, 0]).median())
            mean = sum(shift) / len(shift)
            shift = [s - mean for s in shift]
    if rounds > 1:
        log("light: the views' levels, each against the rest (log): " + " ".join(f"{s:+.2f}" for s in shift))
    return m, sw, shift


def lit_from(P, values, most: int = 400_000):
    """What unseen() gives spots no view saw: (a cKDTree of some of the points P (n, 3, numpy), those points' light)."""
    import numpy as np
    from scipy.spatial import cKDTree
    sub = np.random.default_rng(0).permutation(len(P))[:most]
    return cKDTree(P[sub]), values[sub]


def unseen(spots: Spots, light, sw, source, k: int = 8):
    """Spots no view saw given the light of the nearest points of source (lit_from()'s), a few of them by distance:
    (the light, how many spots that was)."""
    import numpy as np
    import torch
    tree, vals = source
    q = torch.nonzero(sw <= 0.05)[:, 0]
    if not len(q) or not tree.n:
        return light, 0
    d, j = tree.query(spots.P[q].cpu().numpy(), k=min(k, tree.n), workers=-1)
    d, j = d.reshape(len(q), -1), j.reshape(len(q), -1)
    w = 1.0 / np.maximum(d, 1e-9) ** 2
    filled = (vals[j] * w[..., None]).sum(1) / w.sum(1, keepdims=True)
    out = light.clone()
    out[q] = torch.from_numpy(filled.astype(np.float32)).to(spots.dev)
    return out, len(q)


def fill_unseen(tex: Texels, light, sw, log: Log = print):
    """Texels no view saw take the light of the nearest that were seen."""
    seen = (sw > 0.05)
    if bool(seen.all()) or not bool(seen.any()):
        return light
    out, n = unseen(tex, light, sw, lit_from(tex.P[seen].cpu().numpy(), light[seen].cpu().numpy()))
    log(f"light: {n / tex.n:.1%} of its texture no view saw: given the light of what's nearest")
    return out


def reference(light, sw, q: float = 0.9) -> float:
    """The light counted as full: a high quantile of the luminance's shading over well-seen texels."""
    import torch
    sub = light[sw > 0.5, 0]
    if not len(sub):
        sub = light[:, 0]
    gen = torch.Generator(device=sub.device).manual_seed(0)
    return float(torch.quantile(sub[torch.randperm(len(sub), device=sub.device, generator=gen)[:2_000_000]], q))


def gains(light, ref: float, black: float = 0.0015, tint: float = 1.0):
    """Texels' log gains per channel (n, 3): what takes each from the light it was photographed in to full light.
    What's all but black thereabouts in the photographs is raised less: there's nothing there but noise to raise."""
    import torch
    top = (light[:, 5].exp() / black).clamp(1.5, math.exp(HI)).log()
    return (torch.minimum(ref - light[:, 0], top)[:, None] - skyward(light[:, 1:4]).clamp(-tint, tint)).clamp(math.log(0.6), HI)


def where(V, UV, F, w: int, h: int, mesh: Mesh, tree):
    """Where on the mesh each pixel is of another texture of its surface (a tile's, or a baked copy's: faces F of
    positions V and texture coordinates UV), laid out at w x h: (ys, xs (numpy int32), positions (k, 3), normals
    (k, 3), on the device, and blank (k, numpy bool): on a face no photo saw), for the pixels a face covers. A
    pixel's place on its own face is brought to the mesh's nearest face (tree: a cKDTree of the centres of all its
    faces, mesh.host's, as copybake._bake() colours its copies: a pixel that's blank here has the empty grey there),
    at that face's nearest point: a copy is a little off the mesh, and the views are of the mesh. (One whose nearest
    is a face the cleanup hides is on a piece the viewer hides too: no view sees it, and what it gets is no matter.)"""
    import numpy as np
    import torch

    import copybake
    dev = mesh.dev
    xy = torch.from_numpy(np.ascontiguousarray(UV, np.float32)).to(dev) * torch.tensor([w, h], dtype=torch.float32, device=dev)
    Ft = torch.from_numpy(np.ascontiguousarray(F).astype(np.int64)).to(dev)
    face = raster(xy, Ft, w, h)
    ys, xs = torch.nonzero(face >= 0, as_tuple=True)
    if not len(ys):
        return np.zeros(0, np.int32), np.zeros(0, np.int32), torch.zeros(0, 3, device=dev), torch.zeros(0, 3, device=dev), np.zeros(0, bool)
    tri = Ft[face[ys, xs]]
    X = (torch.from_numpy(np.ascontiguousarray(V, np.float32)).to(dev)[tri] * _weights(xy, tri, xs, ys)[..., None]).sum(1).cpu().numpy()
    P, _, Fm, _, blank = mesh.host
    _, at = tree.query(X, k=1, workers=-1)
    a, b, c = (P[Fm[at, k]].astype(np.float64) for k in range(3))
    m1, m2 = copybake._bary3(a, b - a, c - a, X.astype(np.float64))
    on = torch.from_numpy((a + m1[:, None] * (b - a) + m2[:, None] * (c - a)).astype(np.float32)).to(dev)
    l = torch.from_numpy(np.stack([1 - m1 - m2, m1, m2], 1).astype(np.float32)).to(dev)
    N = (mesh.N[torch.from_numpy(Fm[at].astype(np.int64)).to(dev)] * l[..., None]).sum(1)
    return ys.cpu().numpy().astype(np.int32), xs.cpu().numpy().astype(np.int32), on, N / N.norm(dim=1, keepdim=True).clamp_min(1e-9), blank[at]


def delit(picture, ys, xs, gain, left=None):
    """A texture with its light taken out, as its picture's pixels (h, w, 3 uint8, sRGB): BASE of each pixel under
    its gain. picture: the texture, linear (h, w, 3 numpy); gain: the log gains (k, 3) of its pixels (ys, xs) that
    a face covers. The rest (the margins round its patches, which a patch's edge is drawn with a little of) take the
    gains nearest them, but for those of them in left (ys, xs: Mesh.blanks()), which stay as they are."""
    import numpy as np
    h, w = picture.shape[:2]
    g, has = np.zeros((h, w, 3), np.float32), np.zeros((h, w), bool)
    g[ys, xs] = gain
    has[ys, xs] = True
    if has.any() and not has.all():
        g = smooth_fill(g, has)
    if left is not None and len(left[0]):
        g[left[0], left[1]] = np.where(has[left[0], left[1], None], g[left[0], left[1]], 0)
    return to_srgb(BASE * picture * np.exp(g))


def save(out: Path, stem: str, pixels, small: bool = True) -> dict:
    """A delit picture written, with its smaller copies (made as texcopies.shrink_texture() makes a texture's, so
    that each is its texture's copy of that size but for the light): its entry in the record."""
    from PIL import Image
    im = Image.fromarray(pixels)
    im.save(out / f"{stem}.jpg", "JPEG", quality=QUALITY)
    entry = {"file": f"{stem}.jpg", "size": [im.width, im.height], "smaller": {}}
    for side, size in (smaller(im.width, im.height) if small else {}).items():
        im.resize(tuple(size), Image.LANCZOS, reducing_gap=3.0).save(out / f"{stem}-{side}.jpg", "JPEG", quality=QUALITY)
        entry["smaller"][str(side)] = f"{stem}-{side}.jpg"
    return entry


def run(src: Path, out: Path, images: dict[str, Path], cameras: list[dict] | None = None, hidden=None, atlases: list[dict] | None = None,
        cache: Path | None = None, log: Log = print, progress: Callable[[float], None] | None = None, model=None,
        views_most: int = VIEWS_MOST, dev: str | None = None) -> dict:
    """The delit pictures of src's texture images, into out/: g<n>.jpg for each with its smaller copies, and
    delit.json; returns its record.

    Args:
        images: for each of src's images by name, its picture as the viewer shows it at most (texcopies.py's copy at
            COLOUR_SIDE): the views are drawn from it, and its delit picture is that with its light taken out.
        cameras: cameras.json's, to look from as its photos did.
        hidden: a bool for each of src's faces, True for one its cleanup hides.
        atlases: other textures of its surface to make delit pictures of: [{"image": the texture's name as its GLB
            has it, "glb": the packed GLB whose faces it's laid out on (a Path), "picture": the texture's own file (a
            Path), "smaller": whether the viewer shows it at smaller sizes too (a baked copy's; not a tile's)}].
        cache: where the model's weights are kept (a Hugging Face cache folder).
        progress: told the share done.
        model: what gives a view's shading (Model's shading()), if not Marigold: a test's.

    Raises:
        RuntimeError: no view shows enough of it, or it has no texture to speak of.
    """
    import numpy as np
    import torch
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None       # our own files
    began = time.time()
    said = progress or (lambda share: None)
    mesh = Mesh(src, hidden, dev)
    if set(mesh.images) - set(images):
        raise RuntimeError(f"its images' copies weren't all given ({', '.join(sorted(set(mesh.images) - set(images)))[:200]})")
    mesh.textures({n: Path(images[n]) for n in mesh.images})
    own = {n: [int(mesh.levels[t, 0, 1]), int(mesh.levels[t, 0, 2])] for t, n in enumerate(mesh.images)}
    tex = Texels(mesh, sizes(own))
    if tex.n < 1000:
        raise RuntimeError("its faces cover next to none of its texture")
    log(f"light: {len(mesh.F):,} faces, {tex.n:,} texels surveyed in {len(mesh.images)} images ({time.time() - began:.0f} s)")
    cams = Camera.placed(cameras)
    if len(cams) < len(cameras or []):
        log(f"light: {len(cameras) - len(cams)} of its {len(cameras)} photos' cameras can't be looked from (kept without their lens, as the first meshes' were)")
    if len(cams) > 90:
        cams = [cams[i] for i in np.linspace(0, len(cams) - 1, 90).round().astype(int)]
    chosen = pick_views(mesh, tex, cams + ring_views(mesh), views_most, log=log)
    if not chosen:
        raise RuntimeError("no view of it shows enough of its surface from outside")
    said(0.1)
    picked = time.time()
    model = model or Model(cache, mesh.dev, log)
    views = []
    for k, cam in enumerate(chosen):
        views.append(view_shading(mesh, cam, model))
        said(0.1 + 0.5 * (k + 1) / len(chosen))
    del model
    if mesh.dev == "cuda":
        torch.cuda.empty_cache()
    shaded = time.time()
    light, sw, shift = fuse(tex, views, log=log)
    ref = reference(light, sw)
    views = [colour(view, shift[k], ref) for k, view in enumerate(views)]
    light, sw, _ = fuse(tex, views, shift, full=ref, log=log)
    curve = colour_curve(light, ref, tex.N[:, 1], log=log)
    if curve:
        views = [colour(view, shift[k], ref, curve) for k, view in enumerate(views)]
        light, sw, _ = fuse(tex, views, shift, full=ref, log=log)
    none = float((sw <= 0.05).float().mean())
    light = fill_unseen(tex, light, sw, log=log)
    source = lit_from(tex.P.cpu().numpy(), light.cpu().numpy())      # for what no view saw of the textures below
    texels = tex.n
    del light, sw, tex
    said(0.7)
    surveyed = time.time()

    # every texture the viewer shows: the mesh's own images as given, then its copies' own
    todo = [{"name": n, "own": t, "small": True} for t, n in enumerate(mesh.images)]
    tree = None
    for a in atlases or []:
        try:
            with Image.open(a["picture"]) as im:
                k = max(1, math.ceil(max(im.size) / SIDE_MOST))
                size = [max(1, im.width // k), max(1, im.height // k)]
        except (OSError, ValueError, KeyError, TypeError):
            log(f"light: {a.get('image')}: its texture can't be read, so it's left as its photos have it")
            continue
        todo.append({"name": a["image"], "glb": Path(a["glb"]), "file": Path(a["picture"]), "size": size, "small": bool(a.get("smaller"))})
    out.mkdir(parents=True, exist_ok=True)
    record, at = {}, 0
    while at < len(todo):
        lot, count = [], 0
        while at < len(todo) and (not lot or count < AT_ONCE):
            j = todo[at]
            at += 1
            if "own" in j:
                pic = mesh.picture(j["own"])
                h, w = pic.shape[:2]
                ys, xs, P, N = mesh.layout(j["own"], w, h)
                grey, left = None, mesh.blanks(j["own"], w, h)
            else:
                import glbpack
                if tree is None:
                    from scipy.spatial import cKDTree
                    Pm, _, Fm = mesh.host[:3]
                    tree = cKDTree(Pm[Fm].mean(axis=1))
                w, h = j["size"]
                try:
                    with Image.open(j["file"]) as im:
                        rgb = np.asarray(im.convert("RGB"))
                    V, Fa, UV = glbpack.decoded(j["glb"], uvs=True)
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:     # (half there, or node couldn't read it)
                    log(f"light: {j['name']}: its copy can't be read ({type(e).__name__}: {str(e)[:120]}), so it's left as its photos have it")
                    continue
                pic = torch.from_numpy(to_linear(rgb)).to(mesh.dev)
                del rgb
                if tuple(pic.shape[:2]) != (h, w):       # over SIDE_MOST: each pixel the mean of a square of its own
                    pic = torch.nn.functional.interpolate(pic.permute(2, 0, 1)[None], size=(h, w), mode="area")[0].permute(1, 2, 0)
                ys, xs, P, N, grey = where(V, UV, Fa, w, h, mesh, tree)
                left = None
            if not len(ys):
                log(f"light: {j['name']}: no face covers any of it, so it has none taken out")
                continue
            L = brightness(pic)[torch.from_numpy(ys).long().to(mesh.dev), torch.from_numpy(xs).long().to(mesh.dev)]
            lot.append({**j, "ys": ys, "xs": xs, "P": P, "N": N, "L": L, "pic": pic.cpu().numpy(), "grey": grey, "left": left})
            count += len(ys)
            del pic
        if not lot:
            continue
        spots = Spots(mesh.dev, *(torch.cat([j[k] for j in lot]) for k in "PNL"))
        got, sw, _ = fuse(spots, views, shift, full=ref, log=log)
        got, _ = unseen(spots, got, sw, source)
        gain = gains(got, ref).cpu().numpy()
        del spots, got, sw
        start = 0
        for j in lot:
            n = len(j["ys"])
            mine = gain[start:start + n]
            if j["grey"] is not None:       # a copy's pixels on faces no photo saw: the empty grey, left as it is
                mine[j["grey"]] = 0         # (raised with the shade round them, they were a rim of pale yellow along a copy's edges)
            record[j["name"]] = save(out, f"g{len(record)}", delit(j["pic"], j["ys"], j["xs"], mine, j["left"]), j["small"])
            start += n
        said(0.7 + 0.3 * at / len(todo))
    rec = {"version": VERSION, "images": record, "views": len(chosen), "full": round(ref, 3), "unseen": round(none, 4),
           "coloured": curve is not None, "faces": int(len(mesh.F)), "texels": texels, "device": mesh.dev,
           "seconds": {"views": round(picked - began, 1), "shading": round(shaded - picked, 1), "survey": round(surveyed - shaded, 1),
                       "pictures": round(time.time() - surveyed, 1)}}
    (out / RECORD).write_text(json.dumps(rec))
    log(f"light: taken out of {len(record)} textures by {len(chosen)} views in {time.time() - began:.0f} s "
        f"(choosing them {picked - began:.0f} s, their shading {shaded - picked:.0f} s, the pictures {time.time() - surveyed:.0f} s)")
    said(1.0)
    return rec


def hidden_faces(mesh_dir: Path):
    """A bool for each of a mesh's faces, True for those of stray pieces its cleanup hides; None if it hides none."""
    import numpy as np
    try:
        c = json.loads((mesh_dir / "cleanup.json").read_text())
        if not c.get("removed"):
            return None
        return np.isin(np.fromfile(mesh_dir / "cleanup_faces.bin", f"<u{int(c.get('label_bytes') or 2)}"), c["removed"])
    except (OSError, ValueError):
        return None


def local(mesh_dir: Path, out: Path, log: Log = print, **how) -> dict:
    """A mesh's delit pictures from its folder as the server keeps it (its textures' copies made beside them if they
    aren't): its own images' only, not its tiles' or baked copies'."""
    import glbpack
    import texcopies
    src = mesh_dir / "mesh.glb"
    images = {n: texcopies.shrink_texture(mesh_dir / n, (COLOUR_SIDE,))[1][COLOUR_SIDE] for n in glbpack.image_files(src)}
    try:
        cameras = json.loads((mesh_dir / "cameras.json").read_text())
    except (OSError, ValueError):
        cameras = None
    return run(src, out, images, cameras, hidden_faces(mesh_dir), log=log, **how)


if __name__ == "__main__":
    import sys
    print(json.dumps(local(Path(sys.argv[1]), Path(sys.argv[2]))))
