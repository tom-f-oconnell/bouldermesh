"""Finer meshes of the holds beta marks, from the photos their rock's mesh was made of: a test (README.md has what it found).

For a mesh copied off the server (ROOT/src/<mesh>: its photos, people masks, cameras.json, beta.json, scale.json and the
packed mesh unpacked by unpack.mjs), hand holds near each other are taken as one region, and each region is meshed by
itself from windows cut out of the photos that see it, by the app's OpenMVS steps:

  now      the windows shrunk as the app's dense step shrinks whole photos (app_scale()): what the app resolves today
  full     the windows at the photos' own size
  x2       the windows enlarged twice (the mesh step spaces its points 2.5 pixels apart)
  fused    as x2, a video's frames each replaced by many of its neighbours in time laid over it (fuse.py writes
           ROOT/fused/<mesh>/<region>/<frame>.png, at twice the window's size)
  vggt     VGGT's depth for the same windows, fitted to the rock's mesh a window at a time (vggt_fuse.py)
  vggtw    the same from windows 3.5 radii wide (`wide`: built here, not meshed by OpenMVS), so that VGGT sees more rock

Each is made three times: from all of a region's photos, and from two halves with no photo in common. How finely a
variant resolves the rock is read from its halves (score.py): the shortest wavelength of relief at which the two agree.

    holddetail.py prepare <mesh>...                 regions.json: the regions and the photos that see each
    holddetail.py build <variant> <mesh>...         the windows and a COLMAP model of them, a folder a run
    holddetail.py run <variant> <mesh>... [--jobs N --threads T]     OpenMVS on each, in the app's image
    holddetail.py appscale <mesh>                   what size the app's dense step works at (reads a real run's depth maps)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(os.environ.get("HOLDDETAIL", "/data/tom/bm-holddetail-1201"))
IMAGE = os.environ.get("HOLDDETAIL_IMAGE", "bouldermesh:gpu")
MVS = "/usr/local/bin/OpenMVS"
# the app's own arguments (backend/pipeline.py MVS24_DENSIFY, MVS24_MESH), less the whole photos' shrinking
DENSIFY = ["--estimate-roi", "0", "--crop-to-roi", "0", "--fusion-filter", "1", "--number-views-fuse", "3",
           "--postprocess-dmaps", "7", "--geometric-iters", "1"]
MESH = ["--crop-to-roi", "0", "--min-point-distance", "2.5"]

HOLD_R_M = 0.075        # beta.HOLD_R_M: how far round its point a hold reaches
LINK_M = 0.12           # hand holds this near each other are one region
R_MOST_M = 0.20         # a region's radius, at most
REACH = 1.6             # a window shows this many radii round the region's middle
FACING_DEG = 75.0       # a photo further round than this from the region's normal doesn't see it
SEEN_SHARE = 0.6        # of the region's surface a photo must see, past the rock and past people
PER_SOURCE = int(os.environ.get("HOLDDETAIL_PER_SOURCE", 6))        # frames of one video used for a region, at most
VIEWS_MOST = 24
VIEWS_LEAST = 8
COARSEST = 3.0          # photos whose pixels are over this many times the best photo's aren't used
REGIONS = 8             # regions a mesh
VARIANTS = {"now": None, "full": 1.0, "x2": 2.0, "fused": 2.0, "wide": 1.0}
WIDE = 3.5              # the `wide` windows' reach, in radii: more of the rock round a hold, for VGGT to go by (vggtw)


# ---------------------------------------------------------------- a mesh's files

def rot(q) -> np.ndarray:
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def lens(model: int, par: list[float]):
    """COLMAP's lens as (fx, fy, cx, cy, [k1, k2, p1, p2]), or None for a model not handled here."""
    if model == 0 and len(par) >= 3:
        return par[0], par[0], par[1], par[2], [0, 0, 0, 0]
    if model == 1 and len(par) >= 4:
        return par[0], par[1], par[2], par[3], [0, 0, 0, 0]
    if model == 2 and len(par) >= 4:
        return par[0], par[0], par[1], par[2], [par[3], 0, 0, 0]
    if model == 3 and len(par) >= 5:
        return par[0], par[0], par[1], par[2], [par[3], par[4], 0, 0]
    if model == 4 and len(par) >= 8:
        return par[0], par[1], par[2], par[3], list(par[4:8])
    return None


def source(name: str) -> str:
    """A video's tag for its frames (yt_<tag>_NNN.jpg); a still's own name."""
    parts = name.split("_")
    return parts[1] if name[:3] in ("yt_", "vid") and len(parts) >= 3 else name


class Mesh:
    """A mesh copied off the server: its surface, cameras and holds, in its own units (mpu metres each)."""

    def __init__(self, mesh_id: str):
        import open3d as o3d
        self.id, self.dir = mesh_id, ROOT / "src" / mesh_id
        self.V = np.fromfile(self.dir / "mesh.xyz.f32", np.float32).reshape(-1, 3).astype(np.float64)
        self.F = np.fromfile(self.dir / "mesh.faces.u32", np.uint32).reshape(-1, 3).astype(np.int64)
        self.mpu = float(json.loads((self.dir / "scale.json").read_text())["metres_per_unit"])
        self.beta = json.loads((self.dir / "beta.json").read_text())
        self.cams = []
        for c in json.loads((self.dir / "cameras.json").read_text()):
            L = c.get("lens") or {}
            got = lens(L.get("model"), L.get("params") or [])
            if not got or not (self.dir / "photos" / c["name"]).exists():
                continue
            fx, fy, cx, cy, dist = got
            R, t = rot(c["q"]), np.asarray(c["t"], float)
            self.cams.append({"name": c["name"], "q": c["q"], "t": t, "R": R, "c": -R.T @ t, "fx": fx, "fy": fy, "cx": cx, "cy": cy,
                              "dist": dist, "w": int(L["width"]), "h": int(L["height"]), "source": source(c["name"])})
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(o3d.core.Tensor(self.V.astype(np.float32)), o3d.core.Tensor(self.F.astype(np.uint32)))
        tri = self.V[self.F]
        self.centroid = tri.mean(1)
        cr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        self.area = np.linalg.norm(cr, axis=1) / 2
        self.normal = cr / np.maximum(np.linalg.norm(cr, axis=1, keepdims=True), 1e-20)
        from scipy.spatial import cKDTree
        self.tree = cKDTree(self.centroid)

    def faces_near(self, p, r) -> np.ndarray:
        return np.asarray(self.tree.query_ball_point(p, r), dtype=np.int64)

    def sample(self, p, r, n: int, rng) -> tuple[np.ndarray, np.ndarray]:
        """n points on the surface within r of p (by area), and their faces' normals."""
        f = self.faces_near(p, r)
        if not len(f):
            return np.zeros((0, 3)), np.zeros((0, 3))
        pick = rng.choice(f, size=n, p=self.area[f] / self.area[f].sum())
        a, b = rng.random(n), rng.random(n)
        flip = a + b > 1
        a[flip], b[flip] = 1 - a[flip], 1 - b[flip]
        tri = self.V[self.F[pick]]
        return tri[:, 0] + a[:, None] * (tri[:, 1] - tri[:, 0]) + b[:, None] * (tri[:, 2] - tri[:, 0]), self.normal[pick]

    def visible(self, c, X) -> np.ndarray:
        """Whether each of X is seen from c past the rock itself."""
        import open3d as o3d
        d = X - c
        dist = np.linalg.norm(d, axis=1)
        rays = np.hstack([np.repeat(c[None], len(X), 0), d / dist[:, None]]).astype(np.float32)
        t = self.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        return t >= dist * (1 - 0.015) - 1e-4


def project(cam, X) -> tuple[np.ndarray, np.ndarray]:
    """X in the photo without its lens's bend (COLMAP's pixels), and its depth."""
    Y = X @ cam["R"].T + cam["t"]
    z = Y[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        uv = np.stack([cam["fx"] * Y[:, 0] / z + cam["cx"], cam["fy"] * Y[:, 1] / z + cam["cy"]], 1)
    return uv, z


def bent(cam, uv) -> np.ndarray:
    """Where the unbent photo's pixels uv are in the photo as taken (COLMAP's pixels)."""
    x, y = (uv[:, 0] - cam["cx"]) / cam["fx"], (uv[:, 1] - cam["cy"]) / cam["fy"]
    k1, k2, p1, p2 = cam["dist"]
    r2 = x * x + y * y
    rad = 1 + k1 * r2 + k2 * r2 * r2
    xd = x * rad + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
    yd = y * rad + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
    return np.stack([cam["fx"] * xd + cam["cx"], cam["fy"] * yd + cam["cy"]], 1)


_masks: dict = {}


def mask_of(m: Mesh, name: str):
    """A photo's people mask (0 where a person is), or None."""
    key = (m.id, name)
    if key not in _masks:
        f = m.dir / "masks" / f"{name}.png"
        _masks[key] = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE) if f.exists() else None
        if len(_masks) > 400:
            _masks.pop(next(iter(_masks)))
    return _masks[key]


# ---------------------------------------------------------------- regions and the photos that see them

def hand_holds(beta: dict) -> list[dict]:
    out = []
    for v in beta.get("videos") or []:
        for h in v.get("holds") or []:
            if h.get("p") and (h.get("role") in ("start", "finish", "hand")
                               or any((c.get("limb") or "").endswith("h") for c in h.get("contacts") or [])):
                out.append({"p": np.asarray(h["p"], float), "tag": v.get("tag")})
    return out


def regions(m: Mesh) -> list[dict]:
    """Hand holds within LINK_M of each other (chained) as one region: its middle on the rock, radius and normal."""
    import open3d as o3d
    from scipy.spatial import cKDTree
    holds = hand_holds(m.beta)
    if not holds:
        return []
    P = np.array([h["p"] for h in holds])
    parent = list(range(len(P)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, j in cKDTree(P).query_pairs(LINK_M / m.mpu):
        parent[find(i)] = find(j)
    groups: dict = {}
    for i in range(len(P)):
        groups.setdefault(find(i), []).append(i)
    out = []
    for members in groups.values():
        mid = P[members].mean(0)
        on = m.scene.compute_closest_points(o3d.core.Tensor(mid[None].astype(np.float32)))["points"].numpy()[0].astype(float)
        if np.linalg.norm(on - mid) * m.mpu > 0.15:
            continue
        r_m = float(min(max(np.linalg.norm(P[members] - on, axis=1).max() * m.mpu + HOLD_R_M, HOLD_R_M), R_MOST_M))
        f = m.faces_near(on, r_m / m.mpu)
        if len(f) < 10:
            continue
        n = (m.normal[f] * m.area[f, None]).sum(0)
        n /= np.linalg.norm(n) or 1.0
        out.append({"p": on, "r_m": r_m, "n": n, "holds": len(members), "videos": len({holds[i]["tag"] for i in members})})
    return out


def views(m: Mesh, reg: dict, rng) -> list[dict]:
    """The photos that see a region: in frame, from its own side, past the rock and past people, pixels fine enough."""
    p, r = reg["p"], reg["r_m"] / m.mpu
    X, N = m.sample(p, r, 80, rng)
    if len(X) < 20:
        return []
    out = []
    for cam in m.cams:
        d = cam["c"] - p
        dist = float(np.linalg.norm(d))
        if float(reg["n"] @ d) / dist < math.cos(math.radians(FACING_DEG)):
            continue
        uv, z = project(cam, np.vstack([p[None], X]))
        if z.min() <= 0:
            continue
        px = bent(cam, uv)
        rad = cam["fx"] * r / z[0]
        if not (rad <= px[0, 0] <= cam["w"] - rad and rad <= px[0, 1] <= cam["h"] - rad):
            continue        # the region itself must be whole in the frame
        seen = m.visible(cam["c"], X) & (np.einsum("ij,ij->i", N, cam["c"] - X) > 0)
        mk = mask_of(m, cam["name"])
        if mk is not None:
            ij = np.round(px[1:] - 0.5).astype(int)
            ok = (ij[:, 0] >= 0) & (ij[:, 0] < mk.shape[1]) & (ij[:, 1] >= 0) & (ij[:, 1] < mk.shape[0])
            person = np.zeros(len(X), bool)
            person[ok] = mk[ij[ok, 1], ij[ok, 0]] == 0
            seen &= ~person
        if seen.mean() < SEEN_SHARE:
            continue
        out.append({"name": cam["name"], "source": cam["source"], "gsd_mm": dist * m.mpu / cam["fx"] * 1000,
                    "dir": (d / dist).tolist(), "seen": round(float(seen.mean()), 2)})
    if not out:
        return []
    best = min(v["gsd_mm"] for v in out)
    out = sorted((v for v in out if v["gsd_mm"] <= COARSEST * best), key=lambda v: (v["source"], v["name"]))
    kept, by = [], {}
    for v in out:
        by.setdefault(v["source"], []).append(v)
    for vs in by.values():      # a video's frames: evenly through those that see it
        idx = np.unique(np.linspace(0, len(vs) - 1, min(PER_SOURCE, len(vs))).round().astype(int))
        kept += [vs[i] for i in idx]
    kept = sorted(kept, key=lambda v: v["gsd_mm"])[:VIEWS_MOST]
    return sorted(kept, key=lambda v: (v["source"], v["name"]))


def halves(vs: list[dict]) -> tuple[list[str], list[str], str]:
    """A region's photos in two halves with no source in common (a video's frames all go one way, so the halves differ
    in where they stand, the day and the light, not only in noise); or every other photo, where its sources can't be
    split with four photos and two sources on each side."""
    by: dict = {}
    for v in vs:
        by.setdefault(v["source"], []).append(v["name"])
    a, b, sa, sb = [], [], 0, 0
    for names in sorted(by.values(), key=lambda n: (-len(n), n[0])):
        if len(a) <= len(b):
            a, sa = a + names, sa + 1
        else:
            b, sb = b + names, sb + 1
    if min(len(a), len(b)) >= 4 and min(sa, sb) >= 2:
        return sorted(a), sorted(b), "sources"
    return [v["name"] for v in vs[0::2]], [v["name"] for v in vs[1::2]], "photos"


def spread_deg(vs: list[dict]) -> float:
    D = np.array([v["dir"] for v in vs])
    return float(np.degrees(np.arccos(np.clip((D @ D.T).min(), -1, 1)))) if len(D) > 1 else 0.0


def prepare(mesh_id: str, count: int = REGIONS) -> dict:
    m, rng = Mesh(mesh_id), np.random.default_rng(1)
    regs = regions(m)
    for g in regs:
        g["views"] = views(m, g, rng)
        g["spread_deg"] = round(spread_deg(g["views"]), 1)
        g["best_mm"] = round(min((v["gsd_mm"] for v in g["views"]), default=0.0), 3)
        f = m.faces_near(g["p"], g["r_m"] / m.mpu)
        e = m.V[m.F[f]]
        g["live_edge_mm"] = round(float(np.median(np.linalg.norm(e - np.roll(e, 1, axis=1), axis=2))) * m.mpu * 1000, 2)
    usable = [g for g in regs if len(g["views"]) >= VIEWS_LEAST and g["spread_deg"] >= 10]
    usable.sort(key=lambda g: (-g["videos"], -g["holds"], g["best_mm"]))
    chosen = []
    for g in usable:        # the most used holds, no two regions overlapping
        if all(np.linalg.norm(g["p"] - c["p"]) * m.mpu > g["r_m"] + c["r_m"] for c in chosen):
            chosen.append(g)
        if len(chosen) >= count:
            break
    for k, g in enumerate(chosen):
        g["id"] = f"r{k:02d}"
        g["a"], g["b"], g["split"] = halves(g["views"])
        g["c"], g["d"] = [v["name"] for v in g["views"][0::2]], [v["name"] for v in g["views"][1::2]]     # every other photo
    rec = {"mesh": mesh_id, "mpu": m.mpu, "hand_holds": len(hand_holds(m.beta)), "regions_all": len(regs), "usable": len(usable),
           "all_live_edge_mm": [g["live_edge_mm"] for g in regs], "all_best_mm": [g["best_mm"] for g in regs],
           "all_views": [len(g["views"]) for g in regs],
           "regions": [{**g, "p": g["p"].tolist(), "n": g["n"].tolist()} for g in chosen]}
    (ROOT / "runs" / mesh_id).mkdir(parents=True, exist_ok=True)
    (ROOT / "runs" / mesh_id / "regions.json").write_text(json.dumps(rec))
    return rec


# ---------------------------------------------------------------- windows

def app_scale(w: int, h: int, level: int = 2, least: int = 640) -> float:
    """The size the app's dense step works a whole photo at, of its own: OpenMVS's --resolution-level 2, which it
    lowers until the photo's longer side is at least --min-resolution (640) pixels (`appscale` checks this on a run)."""
    while level > 0 and (max(w, h) >> level) < least:
        level -= 1
    return 1.0 / (1 << level)


def window(cam, p, r, pad: int = 24, mult: int = 4) -> tuple[int, int, int, int] | None:
    """The unbent photo's pixels round a region (REACH radii, padded): x0, y0, width, height, sides multiples of mult."""
    uv, z = project(cam, p[None])
    rad = cam["fx"] * REACH * r / z[0] + pad
    x0, y0 = int(math.floor(uv[0, 0] - rad)), int(math.floor(uv[0, 1] - rad))
    side = int(math.ceil(2 * rad / mult)) * mult
    return x0, y0, side, side


def cut_window(cam, img, win, s: float, mask=None):
    """A window of a photo, unbent, at s times its size: (picture, mask or None, COLMAP PINHOLE [fx, fy, cx, cy]).
    Pixels are OpenCV's here (a pixel's middle at whole numbers) and COLMAP's in what's returned (at halves)."""
    x0, y0, w, h = win
    K = np.array([[cam["fx"], 0, cam["cx"] - 0.5], [0, cam["fy"], cam["cy"] - 0.5], [0, 0, 1]])
    dist = np.array(cam["dist"], float)
    up = max(s, 1.0)
    Kn = np.array([[up * cam["fx"], 0, up * (cam["cx"] - 0.5 - x0) + (up - 1) / 2],
                   [0, up * cam["fy"], up * (cam["cy"] - 0.5 - y0) + (up - 1) / 2], [0, 0, 1]])
    size = (int(round(w * up)), int(round(h * up)))
    m1, m2 = cv2.initUndistortRectifyMap(K, dist, None, Kn, size, cv2.CV_32FC1)
    out = cv2.remap(img, m1, m2, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    inside = (m1 >= 0) & (m1 <= img.shape[1] - 1) & (m2 >= 0) & (m2 <= img.shape[0] - 1)
    mk = np.where(inside, 255, 0).astype(np.uint8)
    if mask is not None:
        mk = np.minimum(mk, cv2.remap(mask, m1, m2, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0))
    if s < 1:
        size = (int(round(w * s)), int(round(h * s)))
        out = cv2.resize(out, size, interpolation=cv2.INTER_AREA)
        mk = np.where(cv2.resize(mk, size, interpolation=cv2.INTER_AREA) >= 250, 255, 0).astype(np.uint8)
        Kn = np.array([[s * cam["fx"], 0, s * (cam["cx"] - 0.5 - x0) + (s - 1) / 2],
                       [0, s * cam["fy"], s * (cam["cy"] - 0.5 - y0) + (s - 1) / 2], [0, 0, 1]])
    return out, mk, [Kn[0, 0], Kn[1, 1], Kn[0, 2] + 0.5, Kn[1, 2] + 0.5]


def write_model(run: Path, m: Mesh, reg: dict, shots: list[dict], seed: int) -> int:
    """A COLMAP model of a run's windows (dense/sparse/*.txt): their cameras as placed, and points on the rock's own
    mesh round the region, each with the windows that see it (OpenMVS chooses each window's neighbours and where to
    start looking from a model's points). Returns how many points."""
    rng = np.random.default_rng(seed)
    p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
    X, N = m.sample(p, 2.0 * r, 4000, rng)
    seen = np.zeros((len(shots), len(X)), bool)
    where = np.zeros((len(shots), len(X), 2))
    for i, s in enumerate(shots):
        cam = s["cam"]
        Y = X @ cam["R"].T + cam["t"]
        fx, fy, cx, cy = s["K"]
        with np.errstate(divide="ignore", invalid="ignore"):
            u, v = fx * Y[:, 0] / Y[:, 2] + cx, fy * Y[:, 1] / Y[:, 2] + cy
        ok = (Y[:, 2] > 0) & (u >= 2) & (u < s["w"] - 2) & (v >= 2) & (v < s["h"] - 2)
        ok &= np.einsum("ij,ij->i", N, cam["c"] - X) > 0
        ok[ok] &= m.visible(cam["c"], X[ok])
        ij = np.stack([np.clip(np.round(u - 0.5), 0, s["w"] - 1), np.clip(np.round(v - 0.5), 0, s["h"] - 1)], 1).astype(int)
        ok &= s["mask"][ij[:, 1], ij[:, 0]] > 0
        seen[i], where[i] = ok, np.stack([u, v], 1)
    keep = np.where(seen.sum(0) >= 2)[0]
    sparse = run / "dense" / "sparse"
    sparse.mkdir(parents=True, exist_ok=True)
    with open(sparse / "cameras.txt", "w") as f:
        for i, s in enumerate(shots, 1):
            f.write(f"{i} PINHOLE {s['w']} {s['h']} {s['K'][0]:.6f} {s['K'][1]:.6f} {s['K'][2]:.6f} {s['K'][3]:.6f}\n")
    obs = [[] for _ in shots]
    with open(sparse / "points3D.txt", "w") as f:
        for n, k in enumerate(keep, 1):
            track = []
            for i in np.where(seen[:, k])[0]:
                track.append(f"{i + 1} {len(obs[i])}")
                obs[i].append(f"{where[i, k, 0]:.3f} {where[i, k, 1]:.3f} {n}")
            f.write(f"{n} {X[k, 0]:.7f} {X[k, 1]:.7f} {X[k, 2]:.7f} 128 128 128 0.5 {' '.join(track)}\n")
    with open(sparse / "images.txt", "w") as f:
        for i, s in enumerate(shots, 1):
            q, t = s["cam"]["q"], s["cam"]["t"]
            f.write(f"{i} {q[0]:.10f} {q[1]:.10f} {q[2]:.10f} {q[3]:.10f} {t[0]:.8f} {t[1]:.8f} {t[2]:.8f} {i} {s['file']}\n")
            f.write(" ".join(obs[i - 1]) + "\n")
    return len(keep)


def build_run(m: Mesh, reg: dict, variant: str, part: str, names: list[str], whole: bool = False) -> dict:
    run = ROOT / "runs" / m.id / reg["id"] / f"{variant}-{part}"
    images = run / "dense" / "images"
    images.mkdir(parents=True, exist_ok=True)
    for old in images.iterdir():        # an earlier build's windows, which may be other photos'
        old.unlink()
    p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
    cams = {c["name"]: c for c in m.cams}
    shots = []
    for name in names:
        cam = cams[name]
        s = VARIANTS[variant] or app_scale(cam["w"], cam["h"])
        img, mask = cv2.imread(str(m.dir / "photos" / name)), mask_of(m, name)
        win = (0, 0, cam["w"] // 4 * 4, cam["h"] // 4 * 4) if whole else window(cam, p, r * (WIDE / REACH if variant == "wide" else 1.0))
        pic = mk = K = None
        if variant == "fused":
            fz = ROOT / "fused" / m.id / reg["id"] / f"{name}.png"
            if fz.exists():         # made at twice this window's size, already unbent
                pic = cv2.imread(str(fz))
                _, mk, K = cut_window(cam, img, win, 2.0, mask)
                if pic.shape[:2] != mk.shape[:2]:
                    pic = None
        if pic is None:
            pic, mk, K = cut_window(cam, img, win, s, mask)
        stem = Path(name).stem
        cv2.imwrite(str(images / f"{stem}.png"), pic)
        cv2.imwrite(str(images / f"{stem}.mask.png"), mk)
        shots.append({"cam": cam, "K": K, "w": pic.shape[1], "h": pic.shape[0], "file": f"{stem}.png", "mask": mk, "name": name, "scale": s})
    points = write_model(run, m, reg, shots, seed={"all": 1, "a": 2, "b": 3, "c": 4, "d": 5}.get(part, 6))
    rec = {"variant": variant, "part": part, "views": len(shots), "points": points,
           "shots": [{"name": s["name"], "file": s["file"], "K": s["K"], "w": s["w"], "h": s["h"], "scale": s["scale"]} for s in shots]}
    (run / "run.json").write_text(json.dumps(rec))
    return rec


PARTS = ("all", "a", "b")       # every photo; two halves with no source in common; (c, d: every other photo)


def build(mesh_id: str, variant: str, only: str | None = None, parts=PARTS) -> None:
    m = Mesh(mesh_id)
    rec = json.loads((ROOT / "runs" / mesh_id / "regions.json").read_text())
    for reg in rec["regions"]:
        if only and reg["id"] != only:
            continue
        for part in parts:
            names = [v["name"] for v in reg["views"]] if part == "all" else reg[part]
            r = build_run(m, reg, variant, part, names)
            print(mesh_id, reg["id"], variant, part, r["views"], "windows", r["points"], "points", flush=True)


# ---------------------------------------------------------------- OpenMVS, in the app's image

def openmvs(run: Path, threads: int, name: str, level: int = 0, keep_dmaps: bool = False) -> dict:
    """InterfaceCOLMAP, DensifyPointCloud and ReconstructMesh on a run's folder; {ok, seconds: {dense, mesh}, why}."""
    t = ["--max-threads", str(threads)]
    steps = [("import", f"{MVS}/InterfaceCOLMAP -i dense -o scene.mvs --image-folder /w/dense/images -w /w"),
             ("dense", f"{MVS}/DensifyPointCloud scene.mvs -w /w --resolution-level {level} --min-resolution {640 if level else 16} "
                       f"--max-resolution 8192 --mask-path /w/dense/images --ignore-mask-label 0 {' '.join(DENSIFY + t)}"
                       + ("" if keep_dmaps else " --remove-dmaps 1")),
             ("mesh", f"{MVS}/ReconstructMesh scene_dense.mvs -w /w {' '.join(MESH + t)}")]
    script = " ".join(f"s=$(date +%s.%N); {cmd} > {key}.out 2>&1; e=$?; echo {key} $s $(date +%s.%N) $e >> times.txt; [ $e = 0 ] || exit 1;" for key, cmd in steps)
    (run / "times.txt").unlink(missing_ok=True)
    cmd = ["docker", "run", "--rm", "--name", name, "--user", f"{os.getuid()}:{os.getgid()}", "--cpus", str(threads),
           "--memory", "8g", "--memory-swap", "8g", "--pids-limit", "512", "-v", f"{run}:/w", "-w", "/w",
           "--entrypoint", "sh", IMAGE, "-c", script]
    try:
        got = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "stop", name], capture_output=True)
        return {"ok": False, "why": "over an hour"}
    secs = {}
    for line in (run / "times.txt").read_text().split("\n") if (run / "times.txt").exists() else []:
        if line.strip():
            k, a, b, e = line.split()
            secs[k] = round(float(b) - float(a), 2)
    ok = got.returncode == 0 and (run / "scene_dense_mesh.ply").exists()
    rec = {"ok": ok, "seconds": secs, "why": None if ok else (got.stderr.strip()[-300:] or "a step failed, or no mesh was written")}
    (run / "done.json").write_text(json.dumps(rec))
    return rec


def run_all(mesh_ids: list[str], variant: str, jobs: int, threads: int, again: bool = False, parts=PARTS) -> None:
    todo = []
    for mid in mesh_ids:
        for reg in json.loads((ROOT / "runs" / mid / "regions.json").read_text())["regions"]:
            for part in parts:
                run = ROOT / "runs" / mid / reg["id"] / f"{variant}-{part}"
                if (run / "run.json").exists() and (again or not (run / "done.json").exists()):
                    todo.append(run)
    print(len(todo), "runs", flush=True)

    def one(k_run):
        k, run = k_run
        t0 = time.time()
        rec = openmvs(run, threads, f"bmhd-{os.getpid()}-{k}")
        print(run.relative_to(ROOT / "runs"), "ok" if rec["ok"] else f"FAILED: {rec['why']}", rec["seconds"], f"{time.time() - t0:.0f}s", flush=True)
    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(one, enumerate(todo)))


def dmap_sizes(run: Path) -> list[tuple[int, int, int, int]]:
    """(photo width, height, depth map width, height) of a run's kept depth maps."""
    out = []
    for f in sorted(run.glob("depth*.dmap")):
        b = f.read_bytes()[:20]
        out.append(tuple(int(x) for x in np.frombuffer(b[4:20], np.uint32)))
    return out


def appscale(mesh_id: str) -> None:
    """Runs the app's dense step (level 2) on eight whole photos of a region and prints its depth maps' sizes."""
    m = Mesh(mesh_id)
    reg = json.loads((ROOT / "runs" / mesh_id / "regions.json").read_text())["regions"][0]
    names = [v["name"] for v in reg["views"]][:8]
    run = ROOT / "runs" / mesh_id / reg["id"] / "whole-all"
    VARIANTS["whole"] = 1.0
    build_run(m, reg, "whole", "all", names, whole=True)
    rec = openmvs(run, 8, f"bmhd-{os.getpid()}-whole", level=2, keep_dmaps=True)
    print(rec)
    for a, b in zip(dmap_sizes(run), names):
        print(b, "photo", a[0], "x", a[1], "depth map", a[2], "x", a[3], "expected", app_scale(a[0], a[1]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["prepare", "build", "run", "appscale"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--only")
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--parts", default=",".join(PARTS))
    a = ap.parse_args()
    if a.step == "prepare":
        for mid in a.args:
            r = prepare(mid)
            print(mid, r["hand_holds"], "hand holds,", r["regions_all"], "regions,", r["usable"], "usable;", "chosen:",
                  [(g["id"], len(g["views"]), g["best_mm"], g["spread_deg"], round(g["r_m"], 3), g["live_edge_mm"]) for g in r["regions"]], flush=True)
    elif a.step == "build":
        for mid in a.args[1:]:
            build(mid, a.args[0], a.only, a.parts.split(","))
    elif a.step == "run":
        run_all(a.args[1:], a.args[0], a.jobs, a.threads, a.again, a.parts.split(","))
    elif a.step == "appscale":
        appscale(a.args[0])
