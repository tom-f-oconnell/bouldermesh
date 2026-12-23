"""Gaussian splats of the scene around a mesh: the ground, trees and rocks its photos also show, for the viewer to draw
behind the mesh (its *Scene* background), where the mesh shows only the boulder.

A splat is fitted, with gsplat on a CUDA GPU, to the photos a reconstruction placed: their cameras (cameras.json, in the
mesh's own frame), the photos themselves, and their people masks, so that passers-by aren't learnt. It starts from the
mesh's vertices and a shell of points around the scene for what's far off. Each photo gets a colour correction of its
own while fitting, as web photos are taken in all kinds of light, and the splat keeps the neutral colours. Blobs seen
by fewer than MIN_VIEWS photos, or nearly transparent, are dropped, so that the viewer's plain sky and ground show where
the photos didn't look rather than smears; so are those over the rock, which the mesh shows, and smears by the cameras. The result is scene.splat (32 bytes a blob: position, scale, colour,
rotation), which three.js viewers read.

A capture from the phone apps can bring frames of its own for this (its scenery: app/FORMAT.md), walked round the rock
and from the turn on the spot. capture_task() places them in the mesh's coordinates by the capture's own photos that
the mesh placed (each spell of tracking tied by those cameras: frames.tie()), and fit_capture() fits the splat to
those frames and those photos only, all the capture's own (so the splat is as free to show as they are), refining
each frame's pose a little as it goes, and stitches the turn's frames into a panorama of what's far off
(panorama()). Done on a machine that connects to the server (remote_job.py --task splat), as it needs a GPU.

The site's owner can also capture the scenery alone, with no photos of a rock and no mesh (the apps' "Splat only"):
splat_only_task() places its frames where the phone's tracking had them, and fit_capture() fits them the same way,
leaving nothing out as the rock's, as the splat is all there is to see.

Off unless SPLATS=1, as it needs CUDA builds of torch and gsplat, which the image doesn't have (its torch is the CPU
one), and meshes placed from few photos give poor splats: design.md, "Scenes around meshes". By hand:

    python3 backend/splat.py data/meshes/<id> data/projects/<project>/photos [--steps 7000]
"""
from __future__ import annotations

import argparse
import glbjson
import json
import math
import os
import time
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
FILE = "scene.splat"
SMALL_FILE = "scene-small.splat"   # the most visible SMALL_SPLATS of it, for phones
PANO_FILE = "scene-pano.webp"      # what's far off, all round: an equirectangular picture with transparency (panorama())
RECORD = "scene.json"
SMALL_SPLATS = 150_000
PANO_W = 4096           # the panorama's width; its height is half that
PANO_LOWEST_DEG = -8.0  # below this, a turn's frames see the ground near by, which the splat and the drawn ground show
PANO_VERSION = 3        # raised when panorama() would come out otherwise: captures' older ones are fitted again (3: the
                        # rock left out by its mesh's own outline, not its box, which turns on the spot stood inside)
ROCK_MASK_W = 512       # the rock's outline from a frame's place is found on a panorama this wide, then scaled up
PANO_FEATHER_DEG = 6.0  # a frame counts less towards the rock's outline as seen from where it was taken, over this far
PANO_BANDS = 6          # levels of detail blended apart (multiband): the coarsest mixed over ~2^6 pixels round a seam
PANO_SHARP = 8          # the finest detail comes from the frame weighted most: weights to this power, so seams are sharp
PANO_GAINS = (0.5, 2.0) # how far a frame's brightness may be evened out with the rest's
REFINE_FROM = 1000      # steps before frames' poses start being refined
SHIFT_PENALTY = 10.0    # how much a frame's shift (as a share of the scene's radius) is held back, against its turn's 0.01
MIN_VIEWS = 3           # a blob fewer photos saw is a guess
MIN_OPACITY = 0.02
MAX_SPLATS = 400_000    # about 13 MB
MAX_SIDE = 1000         # photos are fitted at most this many pixels across
SHELL = 5.0             # far points start on a sphere this many times the scene's radius out
FIT_VERSION = 3         # raised when a capture's fit would come out otherwise: older ones are fitted again (2: frames
                        # get SCENERY_SHARE of the steps, every HOLD_EVERY-th walk frame scores the fit, loose spells left out;
                        # 3: people masked in the walk's frames too, as they were only in the capture's photos)
SCENERY_SHARE = 0.7     # of the steps, on the capture's own frames of its scenery rather than its photos of the rock (whose
                        # part of the splat is dropped): with views drawn evenly, the Crack's 173 frames among 907 photos had 16%
                        # (Dec 6, 2026: 70% fitted its held-back frames 1 dB better)
HOLD_EVERY = 8          # every this-many-th walk frame is held back from the fit, to score it by (the record's "quality"); none taken by hand
HELD_STEPS = 200        # steps lining a held-back frame up, and its colours, on the fitted splat before it's scored
# how much less a walk's frame smeared by the phone's turning (its blur_px, in the picture as stored) counts in the fit
# (blur_weight()): one over from_px is drawn (from_px / its smear) ** power as often as a sharp one, but never under
# least (1: as often, as every fit has it: less drew frames held back worse, or no better, experiments/scenery/README.md);
# over drop_px (None: never) it's left out. "coarse": over from_px, compared with what's drawn only as finely as it shows
# (coarseness()). A job's task.json may have others ("blur"), and its record says which it had
BLUR = {"from_px": 8.0, "power": 2.0, "least": 1.0, "drop_px": None, "coarse": False}
NEAR_PHOTOS = 30        # a loosely tied spell is tied again by this many of its photos taken nearest in time to its frames
TIE_LOOSE = 0.03        # a spell tied to the mesh this far off (rms, in shares of the rock box's diagonal) is left out: the
                        # Crack's first, 1.35 off on a box 13 wide, put a ghost of the rock in its panorama


def enabled() -> bool:
    return os.environ.get("SPLATS") == "1"


def unavailable() -> str | None:
    """Why splats can't be fitted here, or None if they can."""
    try:
        import torch
    except ImportError:
        return "torch isn't installed"
    try:
        import gsplat  # noqa: F401
    except ImportError:
        return "gsplat isn't installed (pip install gsplat, with a CUDA build of torch)"
    if not torch.cuda.is_available():
        return "there's no CUDA GPU (or torch was built without CUDA)"
    return None


def source(mesh_dir: Path) -> str | None:
    """What a mesh's splat was fitted from: "walk" (frames of a capture's scenery walk, perhaps with others), "turn" (a
    capture's turn on the spot and photos of the rock, with no walk) or "photos" (the mesh's photos alone, or nothing
    says). None without a splat. A walk's frames are known by their names (app/FORMAT.md)."""
    if not (mesh_dir / FILE).exists():
        return None
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
        names = list(rec.get("nudges") or {}) if rec.get("sources") == "capture" else []
    except (OSError, ValueError, AttributeError):
        names = []
    return "walk" if any(n.startswith("scn_") for n in names) else "turn" if names else "photos"


def rock_plan(box) -> dict | None:
    """Where the rock is on the ground, from its box (lo, hi): its middle (x, z) and the radius round that of its box's
    corners, for the viewer's clear space round it (the mesh's own copies differ in what strays they have)."""
    if box is None:
        return None
    lo, hi = (list(map(float, b)) for b in box)
    return {"centre": [round((lo[0] + hi[0]) / 2, 5), round((lo[2] + hi[2]) / 2, 5)],
            "radius": round(math.hypot(hi[0] - lo[0], hi[2] - lo[2]) / 2, 5)}


def quality(mesh_dir: Path) -> dict:
    """What the viewer is told of a mesh's splat from its RECORD: {psnr: how well it drew its held-back frames (None if
    it has none), rock: rock_plan()'s, subject: a splat-only capture's (splat_only_task()), else None}."""
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
    except (OSError, ValueError):
        return {"psnr": None, "rock": None, "subject": None}
    q = rec.get("quality") if isinstance(rec, dict) else None
    return {"psnr": q.get("psnr") if isinstance(q, dict) else None, "rock": rec.get("rock") if isinstance(rec, dict) else None,
            "subject": rec.get("subject") if isinstance(rec, dict) and isinstance(rec.get("subject"), dict) else None}


def outdated(mesh_dir: Path) -> bool:
    """Whether a capture's fitted scenery was fitted before FIT_VERSION or stitched before PANO_VERSION."""
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(rec, dict) or rec.get("sources") != "capture":
        return False
    pano = rec.get("pano")
    old_pano = isinstance(pano, dict) and (mesh_dir / PANO_FILE).exists() and (pano.get("version") or 1) < PANO_VERSION
    return old_pano or (rec.get("fit_version") or 1) < FIT_VERSION


def rotation(q) -> "list[list[float]]":
    """World to camera, from COLMAP's quaternion w, x, y, z."""
    w, x, y, z = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]


def intrinsics(lens: dict, scale: float):
    """A camera matrix, and OpenCV distortion coefficients, for COLMAP's lens models, scaled to the fitting size."""
    import numpy as np
    p, model = lens["params"], lens["model"]
    if model in (0, 2, 3):          # SIMPLE_PINHOLE, SIMPLE_RADIAL, RADIAL: f, cx, cy[, k1[, k2]]
        fx = fy = p[0]
        cx, cy = p[1], p[2]
        dist = [p[3] if len(p) > 3 else 0.0, p[4] if len(p) > 4 else 0.0, 0.0, 0.0]
    elif model in (1, 4):           # PINHOLE, OPENCV: fx, fy, cx, cy[, k1, k2, p1, p2]
        fx, fy, cx, cy = p[:4]
        dist = list(p[4:8]) + [0.0] * (4 - len(p[4:8]))
    else:
        raise ValueError(f"COLMAP lens model {model} isn't supported")
    K = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], float)
    return K, np.array(dist, float), np.diag([scale, scale, 1.0]) @ K


def views(mesh_dir: Path, photos: Path, masks: Path | None, max_side: int = MAX_SIDE) -> list[dict]:
    """The placed photos, undistorted and shrunk: {name, image (H, W, 3 floats 0-1), valid (H, W), K, viewmat}."""
    import cv2
    import numpy as np
    out = []
    for c in json.loads((mesh_dir / "cameras.json").read_text()):
        # as COLMAP placed it: in the stored pixels, not turned by its EXIF Orientation as OpenCV would by default
        img = cv2.imread(str(photos / c["name"]), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        lens = c.get("lens")
        if img is None or not lens:
            continue
        if (img.shape[1], img.shape[0]) != (lens["width"], lens["height"]):
            img = cv2.resize(img, (lens["width"], lens["height"]), interpolation=cv2.INTER_AREA)
        scale = min(1.0, max_side / max(img.shape[:2]))
        K, dist, Ks = intrinsics(lens, scale)
        if np.any(dist):
            img = cv2.undistort(img, K, dist)
        valid = np.ones(img.shape[:2], np.uint8)
        m = cv2.imread(str(masks / f"{c['name']}.png"), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION) if masks else None
        if m is not None:           # COLMAP's masks: black where a person is
            valid = (cv2.resize(m, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST) > 127).astype(np.uint8)
            if np.any(dist):
                valid = cv2.undistort(valid, K, dist)
        size = (round(img.shape[1] * scale), round(img.shape[0] * scale))
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
        valid = cv2.resize(valid, size, interpolation=cv2.INTER_NEAREST)
        viewmat = np.eye(4)
        viewmat[:3, :3], viewmat[:3, 3] = rotation(c["q"]), c["t"]
        out.append({"name": c["name"], "image": np.ascontiguousarray(img[:, :, ::-1], dtype=np.float32) / 255, "valid": valid.astype(bool),
                    "K": Ks, "viewmat": viewmat})
    return out


def mesh_points(path: Path, most: int = 2_000_000):
    """A mesh's vertices, every k-th of them where it has more than `most`: read from the file in place, so that a mesh
    too big to load whole here (meshclean.check_room(), as on the server) still gives where the rock is."""
    import struct
    import numpy as np
    import meshclean
    with open(path, "rb") as f:
        magic, _, _ = struct.unpack("<III", f.read(12))
        n, _ = struct.unpack("<II", f.read(8))
        if meshclean.READ_MOST is not None and n > glbjson.WHOLE_MOST:    # its buffers in its JSON (glbjson.py)
            raise MemoryError(f"{Path(path).name}'s JSON is {n / 2**20:.0f} MB, its buffers in it: not read here")
        j = json.loads(f.read(n))
        head = f.read(8)
    bin_at = 20 + n + 8
    found = []
    for _, _, p in meshclean._primitives(j):
        at = p.get("attributes", {}).get("POSITION")
        a = j["accessors"][at] if at is not None else None
        v = a and "bufferView" in a and j["bufferViews"][a["bufferView"]]
        if not (magic == 0x46546C67 and len(head) == 8 and struct.unpack("<II", head)[1] == 0x004E4942 and v and a["componentType"] == 5126
                and a["type"] == "VEC3" and v.get("buffer", 0) == 0 and "uri" not in j["buffers"][0] and v.get("byteStride", 12) == 12):
            return np.asarray(meshclean._geometry(*meshclean._read_glb(path))[0], float)     # compressed or unusual: read it whole
        found.append((bin_at + v.get("byteOffset", 0) + a.get("byteOffset", 0), a["count"]))
    if not found:
        raise ValueError("no geometry")
    step = max(1, sum(c for _, c in found) // most)
    return np.concatenate([np.asarray(np.memmap(path, np.float32, "r", at, (c, 3))[::step], float) for at, c in found])


def rock_box(mesh_dir: Path):
    """Where the rock is, which the mesh shows: its vertices' 5th to 95th percentiles, with a margin (as the viewer frames
    it), so that strays far off don't count. None without a mesh."""
    import numpy as np
    import meshclean
    path = meshclean.mesh_file(mesh_dir)
    if not path:
        return None
    V = mesh_points(path)
    lo, hi = np.percentile(V, 5, axis=0), np.percentile(V, 95, axis=0)
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def starting_points(mesh_dir: Path, cams: list[dict], n_mesh: int = 60_000, n_shell: int = 30_000, seed: int = 0):
    """Where blobs start: the mesh's vertices, and a shell around the cameras and the mesh for what's far off. Also the
    scene's centre and radius."""
    import numpy as np
    import meshclean
    rng = np.random.default_rng(seed)
    centres = np.array([-np.array(rotation(v["q"])).T @ np.array(v["t"]) for v in cams])
    pts = [centres]
    path = meshclean.mesh_file(mesh_dir)
    if path:
        V = mesh_points(path)
        pts.append(V[rng.choice(len(V), min(n_mesh, len(V)), replace=False)])
    allp = np.concatenate(pts)
    centre = np.median(allp, axis=0)
    radius = float(np.percentile(np.linalg.norm(allp - centre, axis=1), 95)) or 1.0
    d = rng.normal(size=(n_shell, 3))
    shell = centre + d / np.linalg.norm(d, axis=1, keepdims=True) * radius * SHELL * rng.uniform(0.8, 1.2, (n_shell, 1))
    return np.concatenate(pts[1:] + [shell]) if len(pts) > 1 else shell, centre, radius


def fit(mesh_dir: Path, photos: Path, masks: Path | None, log: Log = print, steps: int = 7000, max_side: int = MAX_SIDE,
        out: Path | None = None) -> dict:
    """Fit a splat to a mesh's placed photos and save it as out (mesh_dir/scene.splat), with what it is in scene.json.

    Raises:
        RuntimeError: it can't be done here (unavailable()), or there are too few photos to go on.
    """
    why = unavailable()
    if why:
        raise RuntimeError(f"can't fit a splat: {why}")
    import numpy as np
    cams = json.loads((mesh_dir / "cameras.json").read_text())
    data = views(mesh_dir, photos, masks, max_side)
    points, centre, radius = starting_points(mesh_dir, cams)
    centres = np.array([-np.array(rotation(v["q"])).T @ np.array(v["t"]) for v in cams])
    return fit_views(data, centres, points, centre, radius, rock_box(mesh_dir), log, steps, out or mesh_dir / FILE)


def blur_settings(given: dict | None) -> dict:
    """BLUR with what's given in place of its own.

    Raises:
        ValueError: something given isn't one of its settings, or can't be what it is.
    """
    got = {**BLUR, **(given or {})}
    if unknown := sorted(set(got) - set(BLUR)):
        raise ValueError(f"no such setting of smeared frames: {', '.join(unknown)} (there are {', '.join(BLUR)})")
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)  # noqa: E731
    for k, ok, what in (("from_px", lambda x: number(x) and x > 0, "over 0"), ("power", lambda x: number(x) and 0 <= x <= 20, "0 to 20"),
                        ("least", lambda x: number(x) and 0 <= x <= 1, "0 to 1"), ("drop_px", lambda x: x is None or number(x) and x > 0, "over 0, or none"),
                        ("coarse", lambda x: isinstance(x, bool), "true or false")):
        if not ok(got[k]):
            raise ValueError(f"{k} is {what}, not {got[k]!r}")
    return got


def blur_weight(px: float | None, how: dict) -> float:
    """How often a frame smeared px pixels is drawn in the fit, as a share of how often a sharp one is (how: blur_settings())."""
    if not isinstance(px, (int, float)) or px <= how["from_px"]:
        return 1.0
    if how["drop_px"] is not None and px > how["drop_px"]:
        return 0.0
    return max(how["least"], (how["from_px"] / px) ** how["power"])


def coarseness(px: float | None, scale: float, how: dict) -> int:
    """How many pixels across the squares are that a frame and what's drawn of it are averaged over before they're compared
    (1: as they are): half its smear, as fitted at `scale` of its size, for one over from_px with "coarse"."""
    if not how["coarse"] or not isinstance(px, (int, float)) or px <= how["from_px"]:
        return 1
    return min(32, max(1, round(px * scale / 2)))


def fit_views(data: list[dict], centres, points, centre, radius: float, box, log: Log = print, steps: int = 7000, out: Path | None = None,
              extra: dict | None = None, blur: dict | None = None) -> dict:
    """Fit a splat to views (views()' dicts; one with "refine" has its pose refined as it goes, by a small turn and shift
    of its own) from blobs starting at points, and write it as out, with what it is in out's folder's RECORD; also
    SMALL_FILE beside it, its most visible SMALL_SPLATS. centres: where the cameras are, round which blobs are dropped.
    blur: how smeared frames count, where not as BLUR has it.

    Raises:
        RuntimeError: too few views to go on.
    """
    import numpy as np
    import torch
    from gsplat import rasterization
    from gsplat.strategy import DefaultStrategy
    t0, dev = time.time(), "cuda"
    how = blur_settings(blur)
    if len(data) < MIN_VIEWS:
        raise RuntimeError(f"only {len(data)} placed photo(s) could be read: at least {MIN_VIEWS} are needed")
    log(f"splat: {len(data)} views, {steps} steps")
    n = len(points)
    means = torch.tensor(np.asarray(points), dtype=torch.float32, device=dev)
    near = torch.cat([torch.cdist(means[i:i + 512], means).topk(4, largest=False).values[:, 1:].mean(dim=1)
                      for i in range(0, n, 512)])        # each blob starts as wide as the gap to its 3 nearest
    params = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(means),
        "scales": torch.nn.Parameter(torch.log(near.clamp(min=radius * 1e-4))[:, None].repeat(1, 3)),
        "quats": torch.nn.Parameter(torch.tensor([[1.0, 0, 0, 0]], device=dev).repeat(n, 1)),
        "opacities": torch.nn.Parameter(torch.full((n,), math.log(0.1 / 0.9), device=dev)),
        "colors": torch.nn.Parameter(torch.zeros((n, 3), device=dev)),
    })
    lrs = {"means": 1.6e-4 * radius, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "colors": 2.5e-3}
    optimizers = {k: torch.optim.Adam([{"params": params[k], "lr": lr, "name": k}], eps=1e-15) for k, lr in lrs.items()}
    strategy = DefaultStrategy(refine_start_iter=500, refine_stop_iter=int(steps * 0.7), refine_every=100,
                               reset_every=3000, verbose=False)
    strategy.check_sanity(params, optimizers)
    state = strategy.initialize_state(scene_scale=radius)
    # each photo's own colour correction, as web photos are taken in every light (and a phone's frames as the light
    # changes over a walk): a 3x3 matrix and an offset
    looks = torch.nn.Parameter(torch.zeros((len(data), 3, 4), device=dev))
    look_opt = torch.optim.Adam([looks], lr=1e-3)
    # a frame placed by the phone's tracking: a small turn (axis times angle) and shift of its own, learnt as it goes
    nudges = torch.nn.Parameter(torch.zeros((len(data), 6), device=dev))
    nudge_opt = torch.optim.Adam([{"params": [nudges], "lr": 1e-4}])
    refined = torch.tensor([bool(v.get("refine")) for v in data], device=dev)
    # every HOLD_EVERY-th walk frame held back, to score the fit by (never one taken by hand: somebody wanted what it
    # shows; nor a smeared one, which no good splat would match, by BLUR's own from_px whatever `blur` says, so that a
    # capture's fits are scored by the same frames); the rest drawn SCENERY_SHARE from the frames
    weights = np.array([blur_weight(v.get("blur_px"), how) for v in data])
    smeared = [i for i, v in enumerate(data) if isinstance(v.get("blur_px"), (int, float)) and v["blur_px"] > how["from_px"]]
    walks = [i for i, v in enumerate(data) if v.get("kind") == "walk" and not v.get("hand") and not (v.get("blur_px") or 0) > BLUR["from_px"]]
    held = set(walks[HOLD_EVERY // 2::HOLD_EVERY]) if len(walks) >= 2 * HOLD_EVERY else set()
    train = [i for i in range(len(data)) if i not in held and weights[i] > 0]
    if len(train) < MIN_VIEWS:      # all smeared: better than nothing
        weights[:] = 1.0
        train = [i for i in range(len(data)) if i not in held]
    frames_ = [i for i in train if data[i].get("refine")]
    photos_ = [i for i in train if not data[i].get("refine")]
    # kept as bytes, a quarter of the room: a walk's 1,000 frames would be 7 GB of the GPU's memory as floats
    bytes_ = [torch.tensor(v["image"] if v["image"].dtype == np.uint8 else np.rint(v["image"] * 255).astype(np.uint8), device=dev) for v in data]

    def image(i: int):
        return bytes_[i].float() / 255
    valid = [torch.tensor(v["valid"], device=dev) for v in data]
    Ks = [torch.tensor(v["K"], dtype=torch.float32, device=dev) for v in data]
    viewmats = [torch.tensor(v["viewmat"], dtype=torch.float32, device=dev) for v in data]
    rng = np.random.default_rng(0)

    def nudged(i: int):
        if not bool(refined[i]):
            return viewmats[i]
        w, t = nudges[i, :3], nudges[i, 3:] * radius
        angle = torch.linalg.norm(w) + 1e-12
        k = w / angle
        Kx = torch.zeros((3, 3), device=dev)
        Kx[0, 1], Kx[0, 2], Kx[1, 0], Kx[1, 2], Kx[2, 0], Kx[2, 1] = -k[2], k[1], k[2], -k[0], -k[1], k[0]
        R = torch.eye(3, device=dev) + torch.sin(angle) * Kx + (1 - torch.cos(angle)) * (Kx @ Kx)
        T = torch.eye(4, device=dev)
        T[:3, :3], T[:3, 3] = R, t
        return T @ viewmats[i]

    def render(i: int, mode: str = "RGB"):
        h, w = bytes_[i].shape[:2]
        return rasterization(params["means"], params["quats"], torch.exp(params["scales"]), torch.sigmoid(params["opacities"]),
                             torch.sigmoid(params["colors"]), nudged(i)[None], Ks[i][None], w, h,
                             packed=False, render_mode=mode)

    if smeared := [i for i in smeared if i not in held]:
        log(f"splat: {len(smeared)} of its frames smeared over {how['from_px']:g} px: {sum(1 for i in smeared if not weights[i])} left out, the rest drawn "
            f"{min((weights[i] for i in smeared if weights[i]), default=0):.2g} to {max(weights[i] for i in smeared):.2g} times as often as a sharp one"
            + (", and compared coarsely" if how["coarse"] else ""))
    ups_to = {id(p): np.cumsum(weights[p]) for p in (frames_, photos_, train) if p and not (weights[p] == 1).all()}

    def pick() -> int:
        if frames_ and photos_:
            pool = frames_ if rng.random() < SCENERY_SHARE else photos_
        else:
            pool = train
        upto = ups_to.get(id(pool))
        if upto is None:        # all alike
            return pool[int(rng.integers(len(pool)))]
        return pool[min(int(np.searchsorted(upto, rng.random() * upto[-1], side="right")), len(pool) - 1)]

    squares = [coarseness(v.get("blur_px"), v.get("scale", 1.0), how) for v in data]

    def off(i: int, rgb, m):
        """How far what's drawn of a view is from it, a pixel's colour on average; coarsely for a smeared one, if asked."""
        k = squares[i]
        if k == 1:
            return (torch.abs(rgb - image(i)) * m).sum() / (m.sum() * 3 + 1)
        pool = lambda x: torch.nn.functional.avg_pool2d(x.permute(2, 0, 1)[None], k)[0]  # noqa: E731
        share = pool(m.float())
        return torch.abs(pool((rgb - image(i)) * m)).sum() / (share.sum() * 3 + 1)

    for step in range(steps):
        i = pick()
        colors, alphas, info = render(i)
        strategy.step_pre_backward(params, optimizers, state, step, info)
        bg = torch.rand(3, device=dev)     # a random background each step: only what the photos show becomes opaque
        rgb = colors[0] + (1 - alphas[0]) * bg
        rgb = rgb @ (torch.eye(3, device=dev) + looks[i, :, :3]).T + looks[i, :, 3]
        m = valid[i][..., None]
        loss = off(i, rgb, m)
        if bool(refined[i]):        # a frame's own nudge stays small unless the photos really want it; its shift more so,
            # as where a frame was is what the tracking knows best, and what's far off says little of it
            loss = loss + 1e-2 * (nudges[i, :3] ** 2).sum() + SHIFT_PENALTY * (nudges[i, 3:] ** 2).sum()
        loss.backward()
        strategy.step_post_backward(params, optimizers, state, step, info, packed=False)
        for opt in [*optimizers.values(), look_opt] + ([nudge_opt] if step >= REFINE_FROM else []):
            opt.step()
            opt.zero_grad(set_to_none=True)
        if step < REFINE_FROM:
            nudge_opt.zero_grad(set_to_none=True)
        if step % 1000 == 0 or step == steps - 1:
            log(f"splat: step {step + 1} of {steps}, {len(params['means'])} blobs, loss {loss.item():.4f}")

    with torch.no_grad():
        seen = torch.zeros(len(params["means"]), dtype=torch.int32, device=dev)
        residual = []
        for i in train:
            colors, alphas, info = render(i)
            seen += (info["radii"][0].reshape(len(seen), -1) > 0).any(dim=1).int()
            rgb = (colors[0] + (1 - alphas[0]) * 0.5) @ (torch.eye(3, device=dev) + looks[i, :, :3]).T + looks[i, :, 3]
            m = valid[i][..., None]
            residual.append(float((torch.abs(rgb - image(i)) * m).sum() / (m.sum() * 3 + 1)))
        opacity = torch.sigmoid(params["opacities"])
        scales = torch.exp(params["scales"])
        means = params["means"]
        keep = (seen >= MIN_VIEWS) & (opacity >= MIN_OPACITY)
        # what's behind and around the rock only: the mesh shows the rock, and blobs over it would hide it. Blobs right by
        # where photos were taken, and big ones near the scene, are mostly smears that only fit a photo or two.
        if box:
            lo, hi = (torch.tensor(b, dtype=torch.float32, device=dev) for b in box)
            keep &= ~((means >= lo) & (means <= hi)).all(dim=1)
        cams = torch.tensor(np.asarray(centres), dtype=torch.float32, device=dev)
        keep &= torch.cat([torch.cdist(means[i:i + 200_000], cams).min(dim=1).values      # in parts: 3M blobs by 1,658 cameras was 18 GB
                           for i in range(0, len(means), 200_000)]) > 0.1 * radius
        far = torch.linalg.norm(means - torch.tensor(centre, dtype=torch.float32, device=dev), dim=1) > 2 * radius
        keep &= far | (scales.max(dim=1).values < 0.3 * radius)
        weight = opacity * scales.prod(dim=1).pow(1 / 3)        # the most visible first, for the cap
        order = torch.argsort(torch.where(keep, weight, torch.full_like(weight, -1)), descending=True)
        order = order[:min(int(keep.sum()), MAX_SPLATS)]
        out = out or Path(FILE)
        args = (means[order].cpu().numpy(), scales[order].cpu().numpy(), torch.nn.functional.normalize(params["quats"][order], dim=1).cpu().numpy(),
                torch.sigmoid(params["colors"][order]).cpu().numpy(), opacity[order].cpu().numpy())
        write(out, *args)
        write(out.parent / SMALL_FILE, *(a[:SMALL_SPLATS] for a in args))
        moved = [(float(torch.linalg.norm(nudges[i, :3])) * 180 / math.pi, float(torch.linalg.norm(nudges[i, 3:])) * radius)
                 for i in range(len(data)) if bool(refined[i]) and i not in held]
    record = {"splats": len(order), "dropped": len(seen) - len(order), "photos": len(data), "steps": steps,
              "seconds": round(time.time() - t0), "created": time.time(), "centre": [float(x) for x in centre], "radius": radius,
              "small": min(len(order), SMALL_SPLATS)}
    if moved:       # how far the frames placed by the tracking had to be moved, and how well each kind of view is fitted
        deg, shift = sorted(m[0] for m in moved), sorted(m[1] for m in moved)
        record["refined"] = {"views": len(moved), "deg_median": round(deg[len(deg) // 2], 3), "deg_max": round(deg[-1], 3),
                             "shift_median": round(shift[len(shift) // 2], 5), "shift_max": round(shift[-1], 5)}
        fixed = [r for r, i in zip(residual, train) if not data[i].get("refine")]
        free = [r for r, i in zip(residual, train) if data[i].get("refine")]
        record["residual"] = {"fixed": round(float(np.median(fixed)), 4) if fixed else None, "refined": round(float(np.median(free)), 4)}
        # each frame's own nudge (a turn, axis times radians, then a shift in the scene's units), to see where it went
        record["nudges"] = {v["name"]: [round(float(x), 6) for x in nudges[i, :3].tolist()] + [round(float(x) * radius, 6) for x in nudges[i, 3:].tolist()]
                            for i, v in enumerate(data) if v.get("refine") and i not in held}
    if held:
        scores = score_held(sorted(held), render_with=lambda i, vm: rasterization(
            params["means"], params["quats"], torch.exp(params["scales"]), torch.sigmoid(params["opacities"]), torch.sigmoid(params["colors"]),
            vm[None], Ks[i][None], bytes_[i].shape[1], bytes_[i].shape[0], packed=False), viewmats=viewmats, images={i: image(i) for i in held}, valid=valid,
            radius=radius, names=[v["name"] for v in data])
        record["quality"] = {"psnr": round(float(np.median(list(scores.values()))), 2), "held": len(scores),
                             "each": {k: round(x, 2) for k, x in scores.items()}}
        log(f"splat: its {len(scores)} held-back frames drawn at {record['quality']['psnr']} dB (median)")
    if smeared:
        record["blur"] = {**how, "smeared": len(smeared), "left_out": sum(1 for i in smeared if not weights[i]),
                          "px_max": round(max(data[i]["blur_px"] for i in smeared), 1)}
    record["rock"] = rock_plan(box)
    record["fit_version"] = FIT_VERSION
    record.update(extra or {})
    (out.parent / RECORD).write_text(json.dumps(record))
    log(f"splat: {record['splats']} blobs kept ({record['dropped']} over the rock, by a camera, or seen by too few photos), "
        f"in {record['seconds']} s")
    return record


def score_held(held: list[int], render_with, viewmats, images, valid, radius: float, names: list[str], look_at=None) -> dict[str, float]:
    """Each held-back frame's PSNR (dB) as the fitted splat draws it, once its pose (a small turn and shift) and colours
    are lined up on it for HELD_STEPS (as the fit does for the frames it's given): {name: dB}. The splat isn't changed.
    look_at: called with each one's name, drawing, picture and mask, to score it other ways (experiments/scenery/smeared.py)."""
    import torch
    dev = viewmats[0].device
    out = {}
    for i in held:
        nudge = torch.zeros(6, device=dev, requires_grad=True)
        look = torch.zeros((3, 4), device=dev, requires_grad=True)
        opt = torch.optim.Adam([nudge, look], lr=1e-3)

        def view():
            w, t = nudge[:3], nudge[3:] * radius
            angle = torch.linalg.norm(w) + 1e-12
            k = w / angle
            Kx = torch.zeros((3, 3), device=dev)
            Kx[0, 1], Kx[0, 2], Kx[1, 0], Kx[1, 2], Kx[2, 0], Kx[2, 1] = -k[2], k[1], k[2], -k[0], -k[1], k[0]
            T = torch.eye(4, device=dev)
            T[:3, :3], T[:3, 3] = torch.eye(3, device=dev) + torch.sin(angle) * Kx + (1 - torch.cos(angle)) * (Kx @ Kx), t
            colors, alphas, _ = render_with(i, T @ viewmats[i])
            return (colors[0] + (1 - alphas[0]) * 0.5) @ (torch.eye(3, device=dev) + look[:, :3]).T + look[:, 3]

        m = valid[i][..., None]
        for _ in range(HELD_STEPS):
            loss = (torch.abs(view() - images[i]) * m).sum() / (m.sum() * 3 + 1)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        with torch.no_grad():
            drawn = view().clamp(0, 1)
            mse = float((((drawn - images[i]) ** 2) * m).sum() / (m.sum() * 3 + 1))
            if look_at:
                look_at(names[i], drawn, images[i], m)
        out[names[i]] = -10 * math.log10(max(mse, 1e-10))
    return out


# ---- a capture's scenery ------------------------------------------------------------------------------------------
def _conj(q) -> list[float]:
    return [q[0], -q[1], -q[2], -q[3]]


def _spell_name(base: str, k: int) -> str:
    """The `ar.s` of a capture's k-th spell of tracking (1 the first), as the apps name them."""
    return base if k <= 1 else f"{base}.{k}"


def read_points(path: Path) -> list[tuple[float, float, float, int]]:
    """A capture's tracked points file (app/FORMAT.md): (x, y, z, spell), in its tracking's world."""
    import struct
    try:
        data = path.read_bytes()
    except OSError:
        return []
    if data[:4] != b"BMP1" or len(data) < 8:
        return []
    n = struct.unpack_from("<I", data, 4)[0]
    out = []
    for k in range(min(n, (len(data) - 8) // 14)):
        x, y, z, spell = struct.unpack_from("<fffH", data, 8 + 14 * k)
        out.append((x, y, z, spell))
    return out


def capture_task(mesh_dir: Path, project_dir: Path) -> dict:
    """What a machine needs to fit a capture's scenery (fit_capture()): its frames and the capture's own photos that the
    mesh placed, each as {name, folder, K, viewmat, refine, kind}, in the mesh's coordinates; points to start blobs at
    (the mesh's own, and the tracked points of each spell that's tied); the rock's box; and how each spell was tied.

    A spell of tracking is tied to the mesh by its photos the mesh placed (frames.tie(): the turn from their rotations,
    scale and shift from where they are); a spell with too few of those can't be, and its frames are left out.

    Raises:
        ValueError: the capture has no frames of its scenery, or none of its spells could be tied.
    """
    import numpy as np
    import frames as frames_mod
    rec = json.loads((project_dir / "capture.json").read_text())
    scenery = [f for f in rec.get("scenery") or [] if (project_dir / "scenery" / f["name"]).is_file()]
    if not scenery:
        raise ValueError("the capture has no frames of its scenery here")
    cams = json.loads((mesh_dir / "cameras.json").read_text())
    by_name = {c["name"]: c for c in cams}
    # the capture's photos the mesh placed, as the tracking had them: in cameras.json's terms (world to camera)
    tracked: dict[str, list[dict]] = {}
    for shot in rec.get("shots") or []:
        ar = (shot.get("blob") or {}).get("ar")
        if not shot.get("kept") or not ar or shot["name"] not in by_name:
            continue
        R = np.asarray(rotation(_conj(ar["q"])))
        tracked.setdefault(ar["s"], []).append({"name": shot["name"], "q": _conj(ar["q"]), "t": list(-R @ np.asarray(ar["p"], float)),
                                                "at": (shot.get("blob") or {}).get("t")})
    ties = {s: frames_mod.tie(cs, cams) for s, cs in tracked.items()}
    box = rock_box(mesh_dir)
    if box is not None:     # a spell tied loosely (its tracking drifted or jumped) would put its frames in the wrong places
        size = float(math.dist(box[0], box[1])) or 1.0
        for s, t in list(ties.items()):
            if t["status"] != "tied" or t["rms"] <= TIE_LOOSE * size:
                continue
            # tied again by its photos taken nearest in time to its frames, before the tracking drifted far
            when = sorted(f["t"] for f in scenery if f["ar"]["s"] == s and isinstance(f.get("t"), (int, float)))
            timed = [c for c in tracked[s] if isinstance(c["at"], (int, float))]
            near = None
            if when and len(timed) >= NEAR_PHOTOS:
                mid = when[len(when) // 2]
                near = frames_mod.tie(sorted(timed, key=lambda c: abs(c["at"] - mid))[:NEAR_PHOTOS], cams)
            if near and near["status"] == "tied" and near["rms"] <= TIE_LOOSE * size:
                ties[s] = {**near, "near": True}
            else:
                t.update(status="loose", why=f"tied {t['rms']:.3g} off, over {TIE_LOOSE:g} of the rock's size ({size:.3g})")
    tied = {s: t for s, t in ties.items() if t["status"] == "tied"}
    if not tied:        # all loose: better placed roughly than not at all (its score says how it came out)
        tied = {s: t for s, t in ties.items() if t["status"] == "loose"}
    if not tied:
        raise ValueError("none of the capture's spells of tracking could be tied to its mesh: " +
                         "; ".join(f"{s}: {t.get('why')}" for s, t in ties.items()) if ties else "none of its photos were placed")
    views = []
    for f in scenery:
        tie = tied.get(f["ar"]["s"])
        if tie is None:
            continue
        s, Rt, t = tie["scale"], np.asarray(tie["rot"], float), np.asarray(tie["shift"], float)
        Rcw = np.asarray(rotation(_conj(f["ar"]["q"])))                 # world to camera, in the tracking's world
        c = s * Rt @ np.asarray(f["ar"]["p"], float) + t      # where it was, in the mesh's
        R = Rcw @ Rt.T
        k = f["k"]
        views.append({"name": f["name"], "folder": "scenery", "kind": f["kind"], "refine": True, "blur_px": f.get("blur_px"), **({"hand": True} if f.get("hand") else {}),
                      "K": [[k["fx"], 0, k["cx"]], [0, k["fy"], k["cy"]], [0, 0, 1]], "size": [k["w"], k["h"]],
                      "viewmat": [list(map(float, R[0])) + [float(-(R @ c)[0])], list(map(float, R[1])) + [float(-(R @ c)[1])],
                                  list(map(float, R[2])) + [float(-(R @ c)[2])], [0.0, 0.0, 0.0, 1.0]]})
    # and the capture's own photos the mesh placed, as it placed them: these hold the rock's part where the mesh has it
    for spell, cs in tracked.items():
        for c in cs:
            cam = by_name[c["name"]]
            K, dist, _ = intrinsics(cam["lens"], 1.0)
            vm = np.eye(4)
            vm[:3, :3], vm[:3, 3] = np.asarray(rotation(cam["q"])), cam["t"]
            views.append({"name": c["name"], "folder": "photos", "kind": "photo", "refine": False, "K": K.tolist(), "dist": dist.tolist(),
                          "size": [cam["lens"]["width"], cam["lens"]["height"]], "viewmat": vm.tolist()})
    base = rec.get("shots", [{}])[0].get("blob", {}).get("ar", {}).get("s", "a").split(".")[0] if rec.get("shots") else "a"
    pts = []
    for x, y, z, spell in read_points(project_dir / "capture-points.bin"):
        tie = tied.get(_spell_name(base, spell))
        if tie:
            pts.append((tie["scale"] * np.asarray(tie["rot"], float) @ np.array([x, y, z]) + np.asarray(tie["shift"], float)).tolist())
    return {"views": views, "points": pts, "box": [list(map(float, b)) for b in box] if box else None,
            "ties": {s: {k: t.get(k) for k in ("status", "why", "scale", "shared", "of_shared", "rms", "rot_deg", "near")} for s, t in ties.items()},
            "frames": len(scenery), "placed": sum(1 for v in views if v["kind"] != "photo")}


# ---- a capture of the scenery alone ------------------------------------------------------------------------------
SUBJECT_ROCK_M = 2.0    # how far the walk's middle reaches, where the record doesn't say (the apps' CaptureFlow.ORBIT_ROCK_M)
GROUND_POINTS = 50      # tracked points round the walk needed to say where the ground is; with fewer, it's PHONE_HEIGHT_M
PHONE_HEIGHT_M = 1.4    # below the frames
BLINK_SETTLE_S = 2.0    # frames taken sooner than this after the tracking blinked are left out (the apps' CaptureSession's)


def _settling(f: dict) -> bool:
    """Whether a capture of the scenery alone's frame was taken too soon after its spell of tracking blinked to be used:
    the phone kept its world, but places in it may have jumped (the record's blinks say how far it seemed to)."""
    b = f.get("blink")
    return isinstance(b, dict) and isinstance(b.get("after_s"), (int, float)) and b["after_s"] < BLINK_SETTLE_S


def _spell_number(s: str) -> int:
    """A spell of tracking's number (1 the first) from its name as the apps give it ("a", "a.2")."""
    tail = s.rsplit(".", 1)[1] if "." in s else ""
    return int(tail) if tail.isdigit() else 1


def _levelling(down) -> "list[list[float]]":
    """The least turn taking `down` (a direction in the tracking's world) to straight down, -Y."""
    import numpy as np
    d = np.asarray(down, float)
    d = d / (np.linalg.norm(d) or 1.0)
    want = np.array([0.0, -1.0, 0.0])
    axis, c = np.cross(d, want), float(np.clip(d @ want, -1.0, 1.0))
    s = float(np.linalg.norm(axis))
    if s < 1e-9:
        return np.eye(3).tolist() if c > 0 else np.diag([1.0, -1.0, -1.0]).tolist()
    k = axis / s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return (np.eye(3) + s * K + (1 - c) * (K @ K)).tolist()


def splat_only_task(project_dir: Path) -> dict:
    """What a machine needs to fit a capture of the scenery alone (its record's mode "splat": the turn on the spot, and a
    walk round a middle tapped on the phone, with no photos of a rock and no mesh), for fit_capture(): its frames as
    capture_task() gives them, but where the phone's tracking had them, as nothing else can place them. In that
    tracking's world (metres, +Y up), turned level by the turn on the spot's down where the spell has one, and moved so
    that the walk's middle is at x = z = 0 and the ground at y = 0.

    Only the spell of tracking with the most frames is used: another's world is somewhere else, and with no photos of a
    rock there's nothing to tie it by. Nor its frames taken within BLINK_SETTLE_S of its tracking blinking (_settling()),
    which may be placed a little off; blinks: {settle_s, left_out, at: the record's blinks of that spell}. Nothing is left
    out as the rock's (its box is None): the splat is all there is to see. subject: the walk's middle and how far it
    reaches, {rock_m, ring_m, box}, for the viewer to frame it by.

    Raises:
        ValueError: the capture has no frames of its scenery here.
    """
    import numpy as np
    rec = json.loads((project_dir / "capture.json").read_text())
    scenery = [f for f in rec.get("scenery") or [] if (project_dir / "scenery" / f["name"]).is_file() and (f.get("ar") or {}).get("s")]
    if not scenery:
        raise ValueError("the capture has no frames of its scenery here")
    counts: dict[str, int] = {}
    for f in scenery:
        counts[f["ar"]["s"]] = counts.get(f["ar"]["s"], 0) + 1
    usable = [f for f in scenery if not _settling(f)]
    if not usable:
        raise ValueError("its frames were all taken just after its tracking blinked")
    fits: dict[str, int] = {}
    for f in usable:
        fits[f["ar"]["s"]] = fits.get(f["ar"]["s"], 0) + 1
    spell = min(fits, key=lambda s: (-fits[s], _spell_number(s)))      # the most frames used; of equals, the first
    use = [f for f in usable if f["ar"]["s"] == spell]
    settling = counts[spell] - len(use)
    level = next((lv for lv in rec.get("levels") or [] if isinstance(lv, dict) and lv.get("s") == spell and lv.get("down")), None)
    L = np.asarray(_levelling(level["down"]) if level else np.eye(3), float)
    said = rec.get("splat") if isinstance(rec.get("splat"), dict) else {}
    walked = np.array([L @ np.asarray(f["ar"]["p"], float) for f in use if f.get("kind") == "walk"] or
                      [L @ np.asarray(f["ar"]["p"], float) for f in use])
    tapped = said.get("centre") if said.get("s") in (None, spell) else None
    middle = L @ np.asarray(tapped, float) if isinstance(tapped, list) and len(tapped) == 3 else np.median(walked, axis=0)
    rock_m = float(said.get("rock_m") or 0) or SUBJECT_ROCK_M
    ring_m = float(said.get("ring_m") or 0) or rock_m * 2.5
    pts = [L @ np.array([x, y, z]) for x, y, z, s in read_points(project_dir / "capture-points.bin") if s == _spell_number(spell)]
    near = [p[1] for p in pts if math.hypot(p[0] - middle[0], p[2] - middle[2]) <= ring_m * 1.5]
    ground = float(np.percentile(near, 5)) if len(near) >= GROUND_POINTS else float(np.median(walked[:, 1])) - PHONE_HEIGHT_M
    shift = np.array([middle[0], ground, middle[2]])
    views = []
    for f in use:
        R = np.asarray(rotation(_conj(f["ar"]["q"]))) @ L.T      # world to camera, in the levelled world
        c = L @ np.asarray(f["ar"]["p"], float) - shift
        k = f["k"]
        vm = np.eye(4)
        vm[:3, :3], vm[:3, 3] = R, -R @ c
        views.append({"name": f["name"], "folder": "scenery", "kind": f["kind"], "refine": True, "blur_px": f.get("blur_px"), **({"hand": True} if f.get("hand") else {}),
                      "K": [[k["fx"], 0, k["cx"]], [0, k["fy"], k["cy"]], [0, 0, 1]], "size": [k["w"], k["h"]], "viewmat": vm.tolist()})
    ties = {s: {"status": "tracked", "frames": n, **({"settling": settling} if settling else {})} if s == spell else
            {"status": "left out", "frames": n, "why": "another spell of tracking: with no photos of a rock, nothing ties it to the one used"}
            for s, n in counts.items()}
    return {"views": views, "points": [(p - shift).tolist() for p in pts], "box": None, "ties": ties, "frames": len(scenery),
            "placed": len(views), "splat_only": True, "spell": spell,
            "blinks": {"settle_s": BLINK_SETTLE_S, "left_out": settling,
                       "at": [b for b in rec.get("blinks") or [] if isinstance(b, dict) and b.get("s") == spell]},
            "level": {"tilt_deg": round(math.degrees(math.acos(float(np.clip(np.trace(L) / 2 - 0.5, -1, 1)))), 3)} if level else None,
            "subject": {"rock_m": round(rock_m, 3), "ring_m": round(ring_m, 3), "tapped": tapped is not None,
                        "box": [[-rock_m, 0.0, -rock_m], [rock_m, max(rock_m, 1.0), rock_m]]}}


def _walk_mask(path: Path):
    """A walk frame's people mask, as the project's masks are (0 where a person is, 255 elsewhere), by the masker the
    pipeline uses (occlusion.py); None where it isn't installed (a test's)."""
    import numpy as np
    import occlusion
    if not occlusion.available():
        return None
    return np.where(occlusion.person_mask(path, lambda s: None), 0, 255).astype(np.uint8)


def task_views(job: Path, task: dict, max_side: int = MAX_SIDE) -> list[dict]:
    """capture_task()'s views, read from a job's folders and shrunk to fit: as views() gives them, but each image as bytes
    (a walk may have 1,000), and with hand, whether the frame was asked for by hand, blur_px, how much the phone's turning
    smeared it, and scale, how far it was shrunk."""
    import cv2
    import numpy as np
    out = []
    for v in task["views"]:
        img = cv2.imread(str(job / v["folder"] / v["name"]), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if img is None:
            continue
        w, h = v["size"]
        if (img.shape[1], img.shape[0]) != (w, h):
            img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
        K = np.asarray(v["K"], float)
        dist = np.asarray(v.get("dist") or [0, 0, 0, 0], float)
        if np.any(dist):
            img = cv2.undistort(img, K, dist)
        valid = np.ones(img.shape[:2], np.uint8)
        mask = job / "masks" / f"{v['name']}.png"
        m = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION) if mask.is_file() else None
        if m is None and v["folder"] == "scenery":      # a walk's frames have no masks of their own: the people in them
            m = _walk_mask(job / v["folder"] / v["name"])
        if m is not None:
            valid = (cv2.resize(m, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST) > 127).astype(np.uint8)
        scale = min(1.0, max_side / max(img.shape[:2]))
        size = (round(img.shape[1] * scale), round(img.shape[0] * scale))
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
        valid = cv2.resize(valid, size, interpolation=cv2.INTER_NEAREST)
        out.append({"name": v["name"], "kind": v["kind"], "refine": v["refine"], "hand": bool(v.get("hand")), "blur_px": v.get("blur_px"), "scale": scale, "image": np.ascontiguousarray(img[:, :, ::-1]),
                    "valid": valid.astype(bool), "K": np.diag([scale, scale, 1.0]) @ K, "viewmat": np.asarray(v["viewmat"], float)})
    return out


def fit_capture(job: Path, out_dir: Path, log: Log = print, steps: int = 15000, max_side: int = MAX_SIDE) -> dict:
    """Fit a capture's scenery as capture_task() (or splat_only_task()) set it out in job/task.json, with the job's scenery/ and photos/, into
    out_dir: the splat (FILE and SMALL_FILE), its RECORD, and the panorama of the turn's frames (PANO_FILE) if it had some.
    The task's "blur", if it has one, is how smeared frames count (BLUR's settings).

    Raises:
        RuntimeError: it can't be done here, or there are too few views.
    """
    why = unavailable()
    if why:
        raise RuntimeError(f"can't fit a splat: {why}")
    import numpy as np
    task = json.loads((job / "task.json").read_text())
    data = task_views(job, task, max_side)
    centres = np.array([-v["viewmat"][:3, :3].T @ v["viewmat"][:3, 3] for v in data])
    mesh_dir = job / "mesh"
    points, centre, radius = starting_points(mesh_dir, [{"q": [1, 0, 0, 0], "t": list(-c)} for c in centres])
    if task.get("points"):      # where the tracking found the world: blobs start on the ground and the trees too
        tracked = np.asarray(task["points"], float)
        points = np.concatenate([points, tracked[np.random.default_rng(1).permutation(len(tracked))[:40_000]]])
    box = tuple(np.asarray(b, float) for b in task["box"]) if task.get("box") else None if task.get("splat_only") else rock_box(mesh_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    extra = {"sources": "capture", "ties": task.get("ties"), "frames": task.get("frames")}
    if task.get("splat_only"):      # the scenery alone: nothing was left out as the rock's, and the viewer frames its middle
        extra.update(splat_only=True, subject=task.get("subject"), spell=task.get("spell"), level=task.get("level"), blinks=task.get("blinks"))
    pano = [v for v in data if v["kind"] == "pano"]
    if pano:
        try:
            extra["pano"] = panorama(job, task, out_dir / PANO_FILE)
        except Exception as e:      # a backdrop without its far part is still one
            log(f"splat: the panorama failed: {type(e).__name__}: {e}")
    return fit_views(data, centres, points, centre, radius, box, log, steps, out_dir / FILE, extra, task.get("blur"))


def panorama(job: Path, task: dict, out: Path, width: int = PANO_W) -> dict:
    """Stitch the frames of the turn on the spot (capture_task()'s views of kind "pano") into an equirectangular picture
    of what's far off, by which way each looked alone (what's far off is the same from a step or two apart), transparent
    where none looked. In the mesh's coordinates, +Y up: the pixel (i, j) of a W by H picture looks along (cos(lat)
    sin(lon), sin(lat), cos(lat) cos(lon)), lon = (i + 0.5) / W * 2 pi - pi, lat = pi / 2 - (j + 0.5) / H * pi. Saved as
    WebP with transparency. Returns what it covers.

    What's near is left out, as on a picture of what's far off it would be painted on the sky: the rock (rays through
    its box, task["box"], from where each frame was taken) and the ground near by (below PANO_LOWEST_DEG).

    A capture may turn on more than one spot, metres apart (as the Crack's, either side of the rock), so where one turn's
    frames hand over to another's, at the rock's outline as each saw it, things near by don't line up, and frames taken
    a moment apart differ in brightness. So that's no hard line: each frame counts less towards the rock's outline
    (PANO_FEATHER_DEG), frames' brightness is evened out where they overlap (gains()), and the frames are blended by
    levels of detail (blend()): broad colour over a wide seam, fine detail from the one frame weighted most there."""
    import cv2
    import numpy as np
    from PIL import Image
    import meshclean
    H = width // 2
    lon = (np.arange(width) + 0.5) / width * 2 * np.pi - np.pi
    lat = np.pi / 2 - (np.arange(H) + 0.5) / H * np.pi
    box = [np.asarray(b, float) for b in task["box"]] if task.get("box") else None
    feather = PANO_FEATHER_DEG / 360 * width
    rock_pts = None     # the mesh's points within the rock's box: the rock's outline from where each frame was taken
    mesh_path = meshclean.mesh_file(job / "mesh") if (job / "mesh").is_dir() else None
    if mesh_path and box is not None:
        P = mesh_points(mesh_path, 600_000)
        P = P[((P >= box[0]) & (P <= box[1])).all(axis=1)]
        rock_pts = P[np.random.default_rng(0).permutation(len(P))[:300_000]] if len(P) else None

    def outline(o):
        """Where the rock is, seen from o, on the whole W by H picture: its points' directions, on a ROCK_MASK_W grid,
        closed up (points far apart near by), then scaled up."""
        w, h = ROCK_MASK_W, ROCK_MASK_W // 2
        d = rock_pts - o
        r = np.linalg.norm(d, axis=1)
        d = d[r > 1e-6] / r[r > 1e-6, None]
        i = ((np.arctan2(d[:, 0], d[:, 2]) + np.pi) / (2 * np.pi) * w).astype(int) % w
        j = np.clip(((np.pi / 2 - np.arcsin(np.clip(d[:, 1], -1, 1))) / np.pi * h).astype(int), 0, h - 1)
        m = np.zeros((h, w), np.uint8)
        m[j, i] = 1
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        m = cv2.morphologyEx(np.concatenate([m[:, -8:], m, m[:, :8]], axis=1), cv2.MORPH_CLOSE, k, iterations=2)[:, 8:-8]
        return cv2.resize(m, (width, H), interpolation=cv2.INTER_NEAREST).astype(bool)
    frames = []     # (first row, its picture (rows, W, 3) RGB uint8, its weight (rows, W), its weight without the feathering)
    for v in task["views"]:
        if v["kind"] != "pano":
            continue
        img = cv2.imread(str(job / v["folder"] / v["name"]), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if img is None:
            continue
        K = np.asarray(v["K"], float)
        sx, sy = img.shape[1] / v["size"][0], img.shape[0] / v["size"][1]
        R = np.asarray(v["viewmat"], float)[:3, :3]
        # only the rows and columns this frame could reach: its view's directions' latitudes, and all longitudes
        fwd = R.T @ np.array([0.0, 0.0, 1.0])
        half = math.atan(max(v["size"]) / 2 / min(K[0, 0], K[1, 1])) * 1.05
        flat = math.asin(max(-1.0, min(1.0, fwd[1])))
        rows = np.flatnonzero((lat > flat - half) & (lat < flat + half) & (lat > math.radians(PANO_LOWEST_DEG)))
        if not len(rows):
            continue
        la, lo = np.meshgrid(lat[rows], lon, indexing="ij")
        d = np.stack([np.cos(la) * np.sin(lo), np.sin(la), np.cos(la) * np.cos(lo)], axis=-1)
        c = d @ R.T
        z = c[..., 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            u = (K[0, 0] * c[..., 0] / z + K[0, 2]) * sx
            w = (K[1, 1] * c[..., 1] / z + K[1, 2]) * sy
        inside = (z > 0) & (u >= 0) & (u < img.shape[1] - 1) & (w >= 0) & (w < img.shape[0] - 1)
        rock = np.zeros_like(inside)
        if rock_pts is not None:     # the rock itself, from here: its outline, from its mesh
            vm = np.asarray(v["viewmat"], float)
            rock = outline(-vm[:3, :3].T @ vm[:3, 3])[rows]
        elif box is not None:     # or rays through its box (slabs), which stood all round a turn inside it
            vm = np.asarray(v["viewmat"], float)
            o = -vm[:3, :3].T @ vm[:3, 3]
            with np.errstate(divide="ignore", invalid="ignore"):
                t1, t2 = (box[0] - o) / d, (box[1] - o) / d
            near_t = np.nanmax(np.minimum(t1, t2), axis=-1)
            far_t = np.nanmin(np.maximum(t1, t2), axis=-1)
            rock = (far_t >= np.maximum(near_t, 0)) & (far_t > 0)
        ok = inside & ~rock
        if not ok.any():
            continue
        sample = cv2.remap(img, np.where(inside, u, -1).astype(np.float32), np.where(inside, w, -1).astype(np.float32), cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_CONSTANT)
        # weighted most at the frame's middle, nothing at its edge
        edge = np.minimum(np.minimum(u, img.shape[1] - 1 - u) / (img.shape[1] / 2), np.minimum(w, img.shape[0] - 1 - w) / (img.shape[0] / 2))
        hard = np.where(ok, np.clip(edge, 0, 1) ** 2, 0).astype(np.float32)
        weight = hard
        if rock.any():      # and less towards the rock's outline, round the picture's wrap too; never quite nothing,
            pad = min(width // 4, int(feather * 2) + 1)     # so that where only this frame looked, it's still there
            wrapped = np.concatenate([rock[:, -pad:], rock, rock[:, :pad]], axis=1)
            dist = cv2.distanceTransform((~wrapped).astype(np.uint8), cv2.DIST_L2, 5)[:, pad:-pad]
            weight = hard * np.maximum(np.clip(dist / feather, 0, 1) ** 2, 1e-3).astype(np.float32)
        frames.append((int(rows[0]), sample[..., ::-1].copy(), weight, hard))
    if not frames:
        raise ValueError("no frame of the turn could be read")
    top = min(f[0] for f in frames)
    bottom = max(f[0] + len(f[1]) for f in frames)

    def placed(f, a):
        """A frame's own rows of something, within the band from top to bottom of the picture."""
        full = np.zeros((bottom - top,) + a.shape[1:], a.dtype)
        full[f[0] - top:f[0] - top + len(a)] = a
        return full

    gain = gains([(placed(f, f[1]), placed(f, f[2])) for f in frames])
    rgb = blend([(placed(f, f[1]), placed(f, f[2]), g) for f, g in zip(frames, gain)])
    wsum = np.zeros((H, width), np.float32)
    for f in frames:
        wsum[f[0]:f[0] + len(f[3])] += f[3]
    alpha = np.clip(wsum / 0.25, 0, 1) * 255         # opaque where frames overlapped well, fading out at the band's edges
    picture = np.zeros((H, width, 4), np.uint8)
    picture[top:bottom, :, :3] = np.clip(rgb, 0, 255).round().astype(np.uint8)
    picture[..., :3] *= (wsum > 0)[..., None]
    picture[..., 3] = alpha.astype(np.uint8)
    tmp = out.with_suffix(".partial.webp")
    Image.fromarray(picture, "RGBA").save(tmp, "WEBP", quality=80)
    tmp.replace(out)
    covered = wsum > 0
    rows = np.flatnonzero(covered.any(axis=1))
    return {"frames": len(frames), "width": width, "height": H, "covered": round(float(covered.mean()), 4),
            "lat_deg": [round(float(math.degrees(lat[rows[-1]])), 1), round(float(math.degrees(lat[rows[0]])), 1)],
            "gains": [round(float(g), 3) for g in gain], "version": PANO_VERSION}


def gains(frames: list) -> list[float]:
    """How much to brighten or darken each frame, (picture, weight), so that frames agree where they overlap (as
    OpenCV's GainCompensator, on brightness): least squares over each overlapping pair's mean brightness, held towards 1,
    then scaled so the median frame is unchanged, and kept within PANO_GAINS."""
    import numpy as np
    n = len(frames)
    step = max(1, frames[0][0].shape[1] // 1024)     # a picture 1024 wide is plenty for means
    lum = [p[::step, ::step].mean(axis=-1, dtype=np.float32) / 128 for p, _ in frames]
    seen = [w[::step, ::step] > 0.05 for _, w in frames]
    most = max(1, seen[0].size // 20)       # an overlap of a twentieth of the band counts fully
    A = np.eye(n) * 0.05
    b = np.full(n, 0.05)
    for i in range(n):
        for j in range(i + 1, n):
            both = seen[i] & seen[j]
            k = int(both.sum())
            if k < 50:
                continue
            share = min(k / most, 1.0)
            a, c = float(lum[i][both].mean()), float(lum[j][both].mean())
            A[i, i] += share * a * a
            A[j, j] += share * c * c
            A[i, j] -= share * a * c
            A[j, i] -= share * a * c
    g = np.linalg.solve(A, b)
    g = g / np.median(g)
    return [float(x) for x in np.clip(g, *PANO_GAINS)]


def blend(frames: list):
    """Frames, (picture (rows, W, 3) uint8, weight (rows, W), gain), each spread over the whole band, blended by levels of
    detail (a Laplacian pyramid each, PANO_BANDS deep): each level a mix of the frames by their weights to the power
    PANO_SHARP, smoothed as much as that level is, so fine detail comes from one frame and colour changes slowly across
    a seam. The picture wraps round at its left and right. Pixels no frame weighs are left black."""
    import cv2
    import numpy as np
    width = frames[0][0].shape[1]
    pad = min(width // 4, 2 ** PANO_BANDS * 4)

    def wrap(a):
        return np.concatenate([a[:, -pad:], a, a[:, :pad]], axis=1)

    total = sum(w.astype(np.float64) ** PANO_SHARP for _, w, _ in frames)
    total[total == 0] = 1
    bands = sums = None
    for picture, w, g in frames:
        share = wrap((w.astype(np.float64) ** PANO_SHARP / total).astype(np.float32))
        G, M = [wrap(picture.astype(np.float32) * np.float32(g))], [share]
        for _ in range(PANO_BANDS):
            G.append(cv2.pyrDown(G[-1]))
            M.append(cv2.pyrDown(M[-1]))
        L = [G[k] - cv2.pyrUp(G[k + 1], dstsize=G[k].shape[1::-1]) for k in range(PANO_BANDS)] + [G[-1]]
        mine = [band * m[..., None] for band, m in zip(L, M)]
        if bands is None:
            bands, sums = mine, M
        else:
            bands = [a + c for a, c in zip(bands, mine)]
            sums = [a + c for a, c in zip(sums, M)]
    # each level over the share of it that's anything, so that where no frame looked doesn't darken what's beside it
    bands = [band / np.maximum(s, 1e-6)[..., None] for band, s in zip(bands, sums)]
    out = bands[-1]
    for k in range(PANO_BANDS - 1, -1, -1):
        out = cv2.pyrUp(out, dstsize=bands[k].shape[1::-1]) + bands[k]
    return out[:, pad:-pad]


def write(path: Path, means, scales, quats, colors, opacity) -> None:
    """The .splat layout: per blob, position and scale (float32 x 3 each), colour and opacity (uint8 x 4), and rotation
    as a quaternion w, x, y, z mapped to 0-255."""
    import numpy as np
    n = len(means)
    rows = np.zeros(n, dtype=[("pos", "<f4", 3), ("scale", "<f4", 3), ("rgba", "u1", 4), ("rot", "u1", 4)])
    rows["pos"], rows["scale"] = means, scales
    rows["rgba"] = np.clip(np.concatenate([colors, opacity[:, None]], axis=1) * 255, 0, 255).round()
    rows["rot"] = np.clip(quats * 128 + 128, 0, 255).round()
    tmp = path.with_suffix(".partial")
    tmp.write_bytes(rows.tobytes())
    tmp.replace(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mesh_dir", type=Path)
    ap.add_argument("photos", type=Path)
    ap.add_argument("--masks", type=Path, help="the project's masks/ (by default, beside photos/)")
    ap.add_argument("--steps", type=int, default=7000)
    ap.add_argument("--max-side", type=int, default=MAX_SIDE)
    ap.add_argument("--out", type=Path, help=f"where to write it (by default the mesh's {FILE})")
    a = ap.parse_args()
    masks = a.masks or (a.photos.parent / "masks")
    fit(a.mesh_dir, a.photos, masks if masks.is_dir() else None, steps=a.steps, max_side=a.max_side, out=a.out)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
