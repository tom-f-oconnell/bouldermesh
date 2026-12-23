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
splat_only_task() sets its frames out where the phone's tracking had them, and fit_capture() has them placed properly
by their own features from there (walksfm.py) and fitted at their full detail (fit_walk()), leaving nothing out as the
rock's, as the splat is all there is to see; with each blob that was only ever seen from one side marked so, for the
viewer to leave out from behind (a room's walls, seen from outside it).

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
import shutil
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
VIEWS_MOST = 1500       # of a walk's frames taken by themselves, fit_views() is given this many at most (task_views()): each
                        # is held in memory, 2 MB of it. The apps took 1,000 at most by themselves until Dec 23, 2026
HOLD_EVERY = 8          # every this-many-th walk frame is held back from the fit, to score it by (the record's "quality"); none taken by hand
HELD_STEPS = 200        # steps lining a held-back frame up, and its colours, on the fitted splat before it's scored
# how much less a walk's frame smeared by the phone's turning (its blur_px, in the picture as stored) counts in the fit
# (blur_weight()): one over from_px is drawn (from_px / its smear) ** power as often as a sharp one, but never under
# least (1: as often, as a fit behind a mesh has it: less drew frames held back worse, or no better, experiments/scenery/README.md);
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
    it has none), rock: rock_plan()'s, subject: a splat-only capture's (splat_only_task()), else None; and of one fitted
    by fit_walk(), facing: whether its blobs say which side they were seen from (write()), far: whether some are marked
    as its outskirts, view: where a visitor's view of it starts, {eye, target} in its own coordinates, pieces: what it
    glimpsed beyond its room that its file tells apart ([{n, blobs, share, middle, box, eye}]), back: whether it has a
    backdrop (BACK_FILE)}."""
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
    except (OSError, ValueError):
        rec = None
    if not isinstance(rec, dict):
        return {"psnr": None, "rock": None, "subject": None, "facing": False, "far": False, "view": None, "pieces": [], "back": False}
    q, view = rec.get("quality"), rec.get("view")
    ok = isinstance(view, dict) and all(isinstance(view.get(k), list) and len(view[k]) == 3 and all(isinstance(x, (int, float)) for x in view[k])
                                        for k in ("eye", "target"))
    return {"psnr": q.get("psnr") if isinstance(q, dict) else None, "rock": rec.get("rock"),
            "subject": rec.get("subject") if isinstance(rec.get("subject"), dict) else None,
            "facing": bool(isinstance(rec.get("facing"), dict) and rec["facing"].get("one_sided")),
            "far": bool(isinstance(rec.get("facing"), dict) and rec["facing"].get("far")),
            "view": {"eye": view["eye"], "target": view["target"]} if ok else None,
            "pieces": [p for p in rec.get("pieces") or [] if isinstance(p, dict) and isinstance(p.get("n"), int) and 0 < p["n"] < 64
                       and all(isinstance(p.get(k), list) and len(p[k]) == 3 for k in ("middle", "eye"))] if isinstance(rec.get("pieces"), list) else [],
            "back": isinstance(rec.get("back"), dict) and (mesh_dir / BACK_FILE).is_file()}


def held_quality(scores: dict[str, float]) -> dict:
    """A fit's record of how it drew its held-back frames (each frame's PSNR, by name): {psnr: their median, which is
    what says whether a splat is fit to show (one bad frame doesn't sink it); mean: their average, which is what to
    compare two fits of the same frames by; held: how many; each}.

    Two fits of a room alike in everything, scored by the same 69 frames, had medians 0.35 dB apart and averages 0.00
    apart (another two: 0.04 and 0.04): a frame's own score moves by 0.6 dB between such fits, and the median is
    whichever frames happen to be in the middle (Dec 23, 2026)."""
    each = list(scores.values())
    each.sort()
    mid = len(each) // 2
    median = each[mid] if len(each) % 2 else (each[mid - 1] + each[mid]) / 2
    return {"psnr": round(float(median), 2), "mean": round(float(sum(each) / len(each)), 2), "held": len(each),
            "each": {k: round(float(x), 2) for k, x in scores.items()}}


def outdated(mesh_dir: Path) -> bool:
    """Whether a capture's fitted scenery was fitted before FIT_VERSION (one of the scenery alone, before WALK_VERSION)
    or stitched before PANO_VERSION."""
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(rec, dict) or rec.get("sources") != "capture":
        return False
    pano = rec.get("pano")
    old_pano = isinstance(pano, dict) and (mesh_dir / PANO_FILE).exists() and (pano.get("version") or 1) < PANO_VERSION
    if rec.get("splat_only"):
        return old_pano or (rec.get("walk_version") or 0) < WALK_VERSION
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
        record["quality"] = held_quality(scores)
        log(f"splat: its {len(scores)} held-back frames drawn at {record['quality']['psnr']} dB (median; {record['quality']['mean']} on average)")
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
    capture_task() gives them, but where the phone's tracking had them, for fit_walk() to place properly from there by
    their own features (each with "stretch", how many times the tracking had blinked before it: after a blink it may have
    the frames somewhere else). In that tracking's world (metres, +Y up), turned level by the turn on the spot's down
    where the spell has one, and moved so that the walk's middle is at x = z = 0 and the ground at y = 0.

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
        blink = f.get("blink") if isinstance(f.get("blink"), dict) else {}
        views.append({"name": f["name"], "folder": "scenery", "kind": f["kind"], "refine": True, "blur_px": f.get("blur_px"), **({"hand": True} if f.get("hand") else {}),
                      "stretch": int(blink.get("n") or 0) if isinstance(blink.get("n"), (int, float)) else 0,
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


def task_views(job: Path, task: dict, max_side: int = MAX_SIDE, log: Log | None = None) -> list[dict]:
    """capture_task()'s views, read from a job's folders and shrunk to fit: as views() gives them, but each image as bytes
    (a walk may have 1,000), and with hand, whether the frame was asked for by hand, blur_px, how much the phone's turning
    smeared it, and scale, how far it was shrunk. Of a walk's frames taken by themselves, VIEWS_MOST at most, spread
    evenly through it: all of them are held in memory at once."""
    import cv2
    import numpy as np
    out = []
    walk = [k for k, v in enumerate(task["views"]) if v.get("kind") == "walk" and not v.get("hand")]
    left_out = set(walk) - {walk[k * len(walk) // VIEWS_MOST] for k in range(VIEWS_MOST)} if len(walk) > VIEWS_MOST else set()
    if left_out and log:
        log(f"splat: {VIEWS_MOST} of its walk's {len(walk)} frames fitted, spread evenly through it: more aren't held in memory at once")
    for k, v in enumerate(task["views"]):
        if k in left_out:
            continue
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


def fit_capture(job: Path, out_dir: Path, log: Log = print, steps: int = 15000, max_side: int = MAX_SIDE, progress=None) -> dict:
    """Fit a capture's scenery as capture_task() (or splat_only_task()) set it out in job/task.json, with the job's scenery/ and photos/, into
    out_dir: the splat (FILE and SMALL_FILE), its RECORD, and the panorama of the turn's frames (PANO_FILE) if it had some.
    progress: told how far a capture of the scenery alone's fit has got (fit_walk()'s).
    The task's "blur", if it has one, is how smeared frames count: those of BLUR's settings that aren't to be as the fit
    has them (BLUR; a walk's own, WALK_BLUR). A capture of the scenery alone is
    fitted by fit_walk(), from its frames as their own features place them; or, where they can't be placed so (too few
    points shared, or no COLMAP here), as the rest are: where the phone's tracking had them, which its record then says
    ("unplaced": why).

    Raises:
        RuntimeError: it can't be done here, or there are too few views.
    """
    why = unavailable()
    if why:
        raise RuntimeError(f"can't fit a splat: {why}")
    import numpy as np
    task = json.loads((job / "task.json").read_text())
    unplaced = None
    if task.get("splat_only"):
        try:
            return fit_walk(job, task, out_dir, log, progress=progress)
        except Unplaced as e:
            unplaced = str(e)
            log(f"splat: its frames couldn't be placed by their own features ({e}): fitted where the phone's tracking had them")
    data = task_views(job, task, max_side, log)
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
        extra.update(splat_only=True, subject=task.get("subject"), spell=task.get("spell"), level=task.get("level"), blinks=task.get("blinks"),
                     walk_version=WALK_VERSION, unplaced=unplaced)      # not to be tried again at every start: it would come out the same
    pano = [v for v in data if v["kind"] == "pano"]
    if pano:
        try:
            extra["pano"] = panorama(job, task, out_dir / PANO_FILE)
        except Exception as e:      # a backdrop without its far part is still one
            log(f"splat: the panorama failed: {type(e).__name__}: {e}")
    return fit_views(data, centres, points, centre, radius, box, log, steps, out_dir / FILE, extra, task.get("blur"))


# ---- a walk's own fit: its frames placed by their own features (walksfm.py), then fitted as 3DGS usually is -----------
CAMERAS_FILE = "scene-cameras.json"     # where a walk's frames were, as fit_walk() placed them
BACK_FILE = "scene-back.webp"           # what's round a walk as a blur: what its viewer draws behind its blobs (backdrop())
PLACING_FILE = "scene-placing.npz"      # and all that placing them made (walksfm.save()): a later fit of them, given it in its
                                        # job's folder, starts from the same places and points, and is scored by the same frames
PLACING_SENT = f"kept/{PLACING_FILE}"   # where in a job's folder: under kept/, which the machines' script lets a job hold (its
                                        # INPUTS), as it doesn't the name alone: sent by its name, the first fit given one died
                                        # at once on every machine (Dec 23, 2026)
WALK_VERSION = 5        # raised when a capture of the scenery alone would come out otherwise: older ones are fitted again
                        # (3: smeared frames count less, WALK_BLUR; 4: what's beyond its room is in pieces, and it has a backdrop)
WALK_SIDE = 1600        # its frames are fitted at most this many pixels across
WALK_STEPS = (7000, 90_000)     # at least and at most: 30 a frame fitted, between them (the most was 30,000 until Dec 23, 2026,
                                # when the apps' walks stopped at 1,000 frames: a longer one's frames would each have been
                                # looked at less often the longer it was)
FRAMES_IN_MEMORY_MB = 6000      # a walk's frames, as the fit reads them, are held in memory up to this much (1,000 of them at
                                # 900x1600 are 5,500 MB); a longer walk's are kept in a file in the job's folder and read from
                                # there as they're wanted (FRAMES_FILE), so that what a fit holds doesn't grow with its walk
FRAMES_FILE = "frames.npy"
FIT_SHARE = 0.98        # of fit_walk()'s fitting, for its progress: its steps; the rest is scoring it and writing it (7 s
                        # of 454, for 120 frames)
MASKS_SHARE = 0.8       # and of reading a walk's frames (walk_frames()): finding the people in them; the rest is reading
                        # them (0.13 s a frame and 0.03)
# The steps of fitting a capture of the scenery alone, as its project's card shows them: what fit_walk() calls each part
# of itself, and that step's (key, label, weight: its share of the time, roughly). The last's key is the one step a
# capture's scenery behind a mesh is fitted in (remote_job.py's), which is what a machine's older image says of both
WALK_PARTS = {"place": ("splat_place", "Place its frames", 5), "read": ("splat_read", "Read its frames", 1), "fit": ("splat", "Fit its splat", 9)}
# and about how long each takes, in seconds a frame sent (the fit's: a step, 30 a frame fitted), until enough fits have
# been timed to go by (the server's step_runs): a room's 993 frames on an RTX 3090 that other work shared, Dec 2026
WALK_PACE = {"splat_place": 1.0, "splat_read": 0.12, "splat": 0.06}


def walk_parts() -> list[tuple[str, str, float]]:
    """The steps of a capture of the scenery alone's fit, for a tracker (WALK_PARTS)."""
    return list(WALK_PARTS.values())


def walk_guess(frames: int) -> dict[str, float]:
    """About how many seconds each of walk_parts() takes for this many frames (WALK_PACE): a first guess, on a fast GPU."""
    steps = min(max(30 * (frames * 7 // 8), WALK_STEPS[0]), WALK_STEPS[1])      # an eighth are held back, or not placed
    return {key: round(WALK_PACE[key] * (steps if key == "splat" else frames)) for key, _, _ in walk_parts()}
WALK_SPLATS = 1_000_000         # about 32 MB
# BLUR, as a walk's own fit has it unless its task says: a frame smeared over 3 px is compared only as finely as it shows,
# so that it doesn't smear what sharper ones show, and is drawn less often by how smeared it is ((3 / its smear) squared),
# down to a tenth as often as a sharp one. A room's 69 held-back frames were drawn 0.22 dB better so on average (24.75 dB
# for 24.53, in each of two fits from the same placing, where fits alike are under 0.05 apart), its close-ups a little
# crisper and nothing holed (Dec 23, 2026: a third of its frames were smeared, to 46 px). Before its frames were placed
# by their features, counting them less drew it worse
WALK_BLUR = {"from_px": 3.0, "least": 0.1, "coarse": True}
WALK_SMALL = 600_000            # its copy for phones (SMALL_FILE): it's all there is to see, so more than a rock's surroundings get.
                                # The most visible of what REFILL split leave holes where the rest were: of a room's 826,000,
                                # 400,000 drew its held-back frames at 22.4 dB, 600,000 at 24.0 (as 400,000 of an unsplit fit's
                                # 426,000 did), all of them at 24.6
SSIM_SHARE = 0.2        # of what the fit goes by: how unlike in structure what's drawn and the frame are (1 - SSIM), beside
                        # how far apart their colours
WALK_DEBUG = False      # more of each thousandth step in the log: how faint, wide and long its blobs are
REFILL = (4, 0.4, 0.5, 2000, WALK_SPLATS)   # what the haze dropped at SETTLE leaves of the budget goes to where detail is missing, as
                        # 3D Gaussian splatting's own densification finds it: in this many rounds (0: none), over this share (the
                        # third) of the steps left, each splits in two at most this share (the second) of the blobs, those whose
                        # places on the frames the fit pulls at hardest (the summed size of each pixel's pull, AbsGS's), counted
                        # over the steps since the last round (before the first, this many: the fourth), up to this many blobs
                        # in all (the fifth). A room's 69 held-back frames: 0.5 dB better on average (24.53 for 24.01 with
                        # none, the same placing), a tree's needles sharper close up, and twice the blobs kept (825,000, 26 MB)
SETTLE = (0.7, 0.05)    # from this share of its steps on, the fit is of the blobs it will keep alone: those fainter than this, and
                        # the rest it would drop in the end, go there and then, and what's left is fitted on without them. A fit
                        # leans on a haze of faint blobs otherwise (four in ten of a room's were under 0.02), that the file
                        # then lacks, and that drifts apart into mist from anywhere no frame was taken
NEEDLE = (6.0, 0.02)    # a blob longer than this many times its middle width is held back, with this weight: such needles
                        # fit one frame's edge and stick out as streaks from anywhere else
SEEN_DOWN = 2           # frames are drawn this many times smaller to find which blobs each saw (survey())
SEEN_BEHIND = (1.08, 0.02)      # a blob further than what a frame sees there by this factor and this many metres is behind it
FLAT = 0.0025           # a blob is flat when its least width squared is under this share of its three squared: the page's
                        # shader's test too (splatFacing() in index.html), so that both take the same blobs' own facing
ONE_SIDE = 0.97         # a flat blob is one-sided when this share of the frames that saw it were on one side of it
ONE_SPREAD = 0.45       # one that isn't flat, when the directions it was seen from average this long (1: all from one
                        # direction; 0.5: from all over a half)
SPECK = (0.04, 0.08, 4)         # a blob under this wide (m), with fewer than this many round it (in the 27 cells this wide
                                # that it's in the middle of), is a speck in the air
HUGE = 0.5              # a blob wider than this share of the walk's radius is a smear
OUTSKIRTS = (1.2, 0.9, 0.25)    # a walk that has this share (the second) of its blobs within this far (m, on the plan) of where its
                        # frames were taken is of a room, or somewhere as closed in: the rest is what it glimpsed through a door
                        # or a window, or in a mirror (a lit room's windows at night are mirrors). Those, and the blobs that
                        # under this share (the third) of the frames that saw the median blob saw (its corners, and what a
                        # frame or two caught in passing), are marked in the file (write()'s far) for the viewer to leave out
                        # from outside the walk, where they're a litter of dark smears round the room
LOOSE = (0.3, 2.5)      # and so are (of its outskirts) the blobs loosely held along the lines they were seen by (coverage()): by
                        # over this many cm a pixel, and over this many times what the median blob not of the outskirts already
                        # is, so that a walk of few frames, all of whose blobs are loose, keeps most of them. Seen from a narrow
                        # spread of places (a median 17 degrees for the rest's 42), they're big and could be anywhere along
                        # those lines: from within the walk a plain wall filled in, from outside the smears round the room. A
                        # room's were 9% of its blobs and 48% of what's drawn (Dec 23, 2026); its needles and its biggest
                        # blobs are mostly among them (59% and 84% by what they draw), and the rest of those are its table
                        # edges and picture frames, so shape is no rule of its own
ROOM = (0.5, 0.2, 0.1, 3, 0.6, 0.2, 0.5)    # a closed-in walk's own room, on the plan (room()): where its blobs are well covered
                        # (their depth held to under the first, in cm a pixel: coverage(); and over the second opaque: this
                        # many, the fourth, or more of them in a cell this wide, the third, in m) and where its frames were
                        # taken (within the last, in m), with gaps up to twice the fifth closed and what that encloses filled
                        # in, grown by the sixth. A room's blobs are held 10 times tighter than what it glimpsed through a
                        # doorway or in a mirror (a median 0.12 cm a pixel for 1.8 to 3.8, Dec 23, 2026); a blob's own
                        # coverage is no rule to hide it by from within the walk, though: that holes plain walls, which few
                        # frames looked at (from outside it is one: LOOSE)
PIECE = (0.25, 0.05, 0.4, 50, 500, 0.0005, 63)      # what's beyond that room, in pieces (glimpsed()): its blobs over the second
                        # opaque, joined where they're within a cell this wide (the first, in m) of each other. A piece counts
                        # when a quarter of it is this far (the third, in m) or more beyond the room's edge: less is the
                        # room's own wall, where the edge fell short of it. The pieces of at least the fourth's blobs, and of
                        # the fifth's or this share (the sixth) of all that's drawn, are told apart in the file (write()'s
                        # piece), up to this many (the last), for the viewer to leave out those the owner hides: the room
                        # through a doorway (34,000 blobs) and a mirror's reflection (900) were a room's two, the same in
                        # each of two fits, with four more of 430 blobs between them; a fit cut short had 36 more of a blob or
                        # two each, huge ones, which no list is for
BACK = (256, 9.0, 384)  # a walk's backdrop (backdrop()): this wide (and half as high), blurred by this many degrees (a Gaussian's
                        # sigma), from six views this many pixels square
BACK_EYES = 12          # from each of this many of its frames' places, spread out (spread_out())
NEAR = ((0.15, 0.35), (0.3, 0.8))       # what's right by a view is a smear across it (a curtain it has backed into, a lampshade): the
                        # viewer fades a blob out as the view nears it, from the second distance (m) to the first: the first
                        # pair where the view is on the walk, whose frames saw what was near them; the second where it's
OFF_WALK = (0.4, 0.9)   # this far (the second) or more from the nearest frame's place; between the two, between (bubble()).
                        # The page's NEAR_M and OFF_WALK_M
BY_CAMERA = 0.1         # one nearer than this (m) to where a frame was taken is a smear on its lens: nobody holds a phone that
                        # near anything (the 0.1 of the radius that fit_views() drops would take the furniture a room's walk passes)


class Unplaced(RuntimeError):
    """A walk's frames couldn't be placed by their own features."""


def _ago(seconds: float) -> str:
    """A length of time in words, roughly: "40 minutes", "5 hours", "12 days"."""
    for unit, length in (("day", 86400), ("hour", 3600)):
        if seconds >= 2 * length:
            return f"{seconds / length:.0f} {unit}s"
    return f"{max(seconds, 0) / 60:.0f} minutes"


def walk_placing(job: Path, views: list[dict], out_dir: Path, log: Log = print, progress=None) -> tuple[dict, bool]:
    """Where a walk's frames are, for fit_walk(): (what walksfm.place() makes of them, whether it's a fit before's).
    progress: walksfm.place()'s, told nothing where they aren't placed again.

    With a placing in the job's folder (PLACING_SENT; or by its name alone, as a trial by hand has it) that's of these
    very frames (walksfm.load()), that: they aren't placed again. Else they're placed now, and the placing is kept in
    out_dir as PLACING_FILE, to go back with what's fitted.

    Raises:
        Unplaced: they couldn't be placed by their features.
    """
    import walksfm
    kept = next((p for p in (job / PLACING_SENT, job / PLACING_FILE) if p.is_file()), None)
    if kept:
        try:
            placed = walksfm.load(kept, views)
            log(f"splat: its frames are fitted from where they were placed {_ago(time.time() - placed['made'])} ago ({len(placed['placed'])} of "
                f"{len(views)}, by {len(placed['points'])} points): not placed again")
            return placed, True
        except ValueError as e:
            log(f"splat: where its frames were placed before isn't used ({e}): they're placed again")
    try:
        placed = walksfm.place(job / "scenery", views, job / "sfm", log, progress=progress)
    except RuntimeError as e:
        raise Unplaced(str(e)) from e
    out_dir.mkdir(parents=True, exist_ok=True)
    walksfm.save(out_dir / PLACING_FILE, placed, views)
    return placed, False


def walk_frames(job: Path, views: list[dict], placed: dict, max_side: int = WALK_SIDE, progress=None) -> dict:
    """A walk's frames as walksfm.place() placed them, read for fit_walk(): each with the lens's bend taken out (by the
    lens as place() adjusted it), shrunk to fit max_side, with its people masked (job's masks/, else the masker's).
    More of them than FRAMES_IN_MEMORY_MB are kept in a file in the job's folder (FRAMES_FILE, there only while it's
    open here), not in memory. progress(frac, detail): told how far it's got.

    Returns:
        {views: the task's own dict of each frame placed, in order; frames: (n, H, W, 4) bytes, a frame's colours and
        then 255 where it counts (not a person, nor past the edge of the picture as straightened); K: of the shrunk
        frames; viewmats (n, 4, 4): world to camera, as placed}.

    Raises:
        RuntimeError: its frames are too many to hold in memory, and the job's disk hasn't room for them.
    """
    import cv2
    import numpy as np
    import cores
    views = [v for v in views if v["name"] in placed["placed"]]
    W0, H0 = (int(x) for x in views[0]["size"])
    K0, dist = np.asarray(placed["K"], float), np.asarray(placed["dist"], float)
    scale = min(1.0, max_side / max(W0, H0))
    W, H = round(W0 * scale), round(H0 * scale)
    map1, map2 = cv2.initUndistortRectifyMap(K0, dist, None, K0, (W0, H0), cv2.CV_16SC2)
    edge = cv2.remap(np.full((H0, W0), 255, np.uint8), map1, map2, cv2.INTER_NEAREST)
    said = progress or (lambda *a, **k: None)
    masks = {}
    for k, v in enumerate(views):      # the people masker isn't one for threads
        mask = job / "masks" / f"{v['name']}.png"
        m = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION) if mask.is_file() else _walk_mask(job / v["folder"] / v["name"])
        if m is not None and (m <= 127).any():      # only where there's someone; packed, as a walk has thousands: 2 MB each as they are
            masks[v["name"]] = np.packbits(cv2.resize(m, (W0, H0), interpolation=cv2.INTER_NEAREST) > 127)
        said(MASKS_SHARE * (k + 1) / len(views), f"finding the people in its frames: frame {k + 1}/{len(views)}")
    mb = len(views) * H * W * 4 / 2 ** 20
    if mb > FRAMES_IN_MEMORY_MB:
        free = shutil.disk_usage(job).free / 2 ** 20
        if free < mb + 2000:
            raise RuntimeError(f"its {len(views)} frames need {mb / 1024:.0f} GB on this machine's disk to be fitted from, which has {free / 1024:.0f} GB free")
        frames = np.lib.format.open_memmap(job / FRAMES_FILE, mode="w+", dtype=np.uint8, shape=(len(views), H, W, 4))
        (job / FRAMES_FILE).unlink()      # it's there for as long as it's open here: gone with this process, however that ends
    else:
        frames = np.zeros((len(views), H, W, 4), np.uint8)

    def read(k: int) -> None:
        v = views[k]
        img = cv2.imread(str(job / v["folder"] / v["name"]), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if img is None:
            return
        if (img.shape[1], img.shape[0]) != (W0, H0):
            img = cv2.resize(img, (W0, H0), interpolation=cv2.INTER_AREA)
        valid = edge
        if v["name"] in masks:
            m = np.unpackbits(masks[v["name"]])[:H0 * W0].reshape(H0, W0) * 255
            valid = np.minimum(edge, cv2.remap(m, map1, map2, cv2.INTER_NEAREST))
        frames[k, :, :, :3] = cv2.resize(cv2.remap(img, map1, map2, cv2.INTER_LINEAR), (W, H), interpolation=cv2.INTER_AREA)[:, :, ::-1]
        frames[k, :, :, 3] = cv2.resize(valid, (W, H), interpolation=cv2.INTER_NEAREST)
    for k, _ in enumerate(cores.each(read, range(len(views)), min(8, cores.cpu_budget()))):
        said(MASKS_SHARE + (1 - MASKS_SHARE) * (k + 1) / len(views), f"reading its frames: frame {k + 1}/{len(views)}")
    return {"views": views, "frames": frames, "K": np.diag([W / W0, H / H0, 1.0]) @ K0,
            "viewmats": np.array([placed["placed"][v["name"]] for v in views], float)}


def thin_axes(quats, scales):
    """Each blob's thinnest axis, in the world, and whether the blob is flat (FLAT). Torch tensors."""
    import torch
    q = torch.nn.functional.normalize(quats, dim=1)
    w, x, y, z = q.unbind(dim=1)
    R = torch.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
                     2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                     2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], dim=1).reshape(-1, 3, 3)
    thin = R[torch.arange(len(q), device=q.device), :, scales.argmin(dim=1)]
    return thin, scales.min(dim=1).values ** 2 < FLAT * (scales ** 2).sum(dim=1)


def survey(blobs: tuple, viewmats, K, size: tuple[int, int], down: int = SEEN_DOWN) -> tuple:
    """Which blobs frames really saw, and from where. blobs: (means, quats, scales, opacities, colors), as gsplat draws
    them; viewmats (n, 4, 4) and K: the frames', of size (w, h). All torch tensors on the GPU.

    A frame saw a blob that's drawn in it and isn't behind what the frame sees there (SEEN_BEHIND, by the depth drawn at
    the blob's middle): one in a cupboard isn't seen by frames of its door.

    Returns:
        (seen: how many frames saw each blob; dirs: the sum of the directions (unit vectors, blob to camera) they saw
        it from; front: how many of them were on its thinnest axis's side (thin_axes()); each: how many blobs each frame
        saw; near: how far the nearest frame that saw each blob was, in m, inf where none did).
    """
    import torch
    from gsplat import rasterization
    means, quats, scales, _, _ = blobs
    w, h = size[0] // down, size[1] // down
    Kd = K.clone()
    Kd[:2] /= down
    n, dev = len(means), means.device
    seen = torch.zeros(n, dtype=torch.int32, device=dev)
    front = torch.zeros(n, dtype=torch.int32, device=dev)
    dirs = torch.zeros((n, 3), device=dev)
    near = torch.full((n,), float("inf"), device=dev)
    thin, _ = thin_axes(quats, scales)
    each = []
    with torch.no_grad():
        for vm in viewmats:
            drawn, alphas, info = rasterization(*blobs, vm[None], Kd[None], w, h, packed=False, render_mode="RGB+ED")
            depth, alpha = drawn[0, ..., 3], alphas[0, ..., 0]
            xy, z = info["means2d"][0], info["depths"][0]
            px, py = xy[:, 0].round().long(), xy[:, 1].round().long()
            inside = (info["radii"][0].reshape(n, -1) > 0).all(dim=1) & (px >= 0) & (px < w) & (py >= 0) & (py < h) & (z > 0)
            px, py = px.clamp(0, w - 1), py.clamp(0, h - 1)
            saw = inside & (alpha[py, px] > 0.3) & (z <= depth[py, px] * SEEN_BEHIND[0] + SEEN_BEHIND[1])
            to = (-vm[:3, :3].T @ vm[:3, 3])[None] - means[saw]
            d = torch.nn.functional.normalize(to, dim=1)
            seen[saw] += 1
            dirs[saw] += d
            near[saw] = torch.minimum(near[saw], to.norm(dim=1))
            front[saw] += ((d * thin[saw]).sum(dim=1) > 0).int()
            each.append(int(saw.sum()))
    return seen, dirs, front, each, near


def octa(d):
    """Directions' 6-bit codes (0 to 63): each one's cell, of 8 by 8, on an octahedron unfolded flat with y the axis
    folded, as the page's shader unfolds it (splatFacing() in index.html; unocta() here). A torch tensor (n, 3)."""
    import torch
    p = d / d.abs().sum(dim=1, keepdim=True).clamp(min=1e-9)
    u, v, low = p[:, 0], p[:, 2], p[:, 1] < 0
    sign = lambda t: torch.where(t >= 0, 1.0, -1.0)  # noqa: E731
    u, v = torch.where(low, (1 - v.abs()) * sign(u), u), torch.where(low, (1 - u.abs()) * sign(v), v)
    return ((u + 1) * 4).floor().clamp(0, 7).long() * 8 + ((v + 1) * 4).floor().clamp(0, 7).long()


def unocta(code):
    """The direction each of octa()'s codes stands for: the middle of its cell, by the shader's own sums."""
    import torch
    oc = (torch.stack([(code >> 3).float(), (code & 7).float()], dim=1) + 0.5) / 4 - 1
    d = torch.stack([oc[:, 0], 1 - oc[:, 0].abs() - oc[:, 1].abs(), oc[:, 1]], dim=1)
    fold = (-d[:, 1]).clamp(min=0)
    d[:, 0] += torch.where(d[:, 0] >= 0, -fold, fold)
    d[:, 2] += torch.where(d[:, 2] >= 0, -fold, fold)
    return torch.nn.functional.normalize(d, dim=1)


def sides(seen, dirs, front, quats, scales):
    """Which blobs were only ever seen from one side, by survey()'s counts, and which side: -1 for a blob seen from both
    (or by under MIN_VIEWS frames), else octa()'s code of the side it was seen from. A flat blob (thin_axes()) is
    one-sided when ONE_SIDE of the frames that saw it were on one side of it, and its side is its own thin axis, that
    way round (a wall's blob faces into the room exactly, however slantwise it was seen); another, when the directions
    it was seen from average ONE_SPREAD long or more, and its side is where they average."""
    import torch
    thin, flat = thin_axes(quats, scales)
    n = seen.clamp(min=1).float()
    share = front.float() / n
    one_flat = flat & (torch.maximum(share, 1 - share) >= ONE_SIDE)
    one = (seen >= MIN_VIEWS) & (one_flat | (~flat & (dirs.norm(dim=1) / n >= ONE_SPREAD)))
    side = torch.where(one_flat[:, None], thin * torch.where(share >= 0.5, 1.0, -1.0)[:, None], torch.nn.functional.normalize(dirs, dim=1))
    return torch.where(one, octa(side), torch.full_like(seen, -1, dtype=torch.long))


def bubble(off_m: float = 0.0) -> tuple[float, float]:
    """The bubble round a view within which blobs fade out (NEAR): from..to in metres, by how far the view is from the
    nearest of the walk's frames' places (OFF_WALK)."""
    t = min(1.0, max(0.0, (off_m - OFF_WALK[0]) / (OFF_WALK[1] - OFF_WALK[0])))
    t = t * t * (3 - 2 * t)
    return NEAR[0][0] + (NEAR[1][0] - NEAR[0][0]) * t, NEAR[0][1] + (NEAR[1][1] - NEAR[0][1]) * t


def shown(means, quats, scales, facing, eye, far=None, outside: float = 0.0, near: tuple[float, float] | None = None,
          piece=None, hidden=()):
    """How much of each blob a viewer at eye is shown (0 to 1), by sides()'s facing, as the page's shader has it
    (splatFacing() in index.html): a one-sided blob fades out from behind; one of the walk's outskirts (far, as write()
    has it) by how far outside the walk the viewer is (outside, 0 to 1); one right by the viewer, within near (a
    bubble()), by how near; and none of a piece beyond the walk's room (piece, as write() has it) that's hidden (those
    numbers). For drawing a splat here as the viewer would."""
    import torch
    thin, flat = thin_axes(quats, scales)
    side = unocta(facing.clamp(min=0))
    to_eye = torch.nn.functional.normalize(eye[None] - means, dim=1)
    own = thin * torch.where((thin * side).sum(dim=1) < 0, -1.0, 1.0)[:, None]
    t = torch.where(flat, ((own * to_eye).sum(dim=1) + 0.16) / 0.16, ((side * to_eye).sum(dim=1) + 0.53) / 0.16).clamp(0, 1)
    t = torch.where(facing >= 0, t * t * (3 - 2 * t), torch.ones_like(t))
    if near:
        n = (((eye[None] - means).norm(dim=1) - near[0]) / (near[1] - near[0])).clamp(0, 1)
        t = t * n * n * (3 - 2 * n)
    if piece is not None and len(hidden):
        t = t * (~torch.isin(piece, torch.as_tensor(sorted(hidden), device=piece.device))).to(t.dtype)
    return t if far is None or not outside else t * torch.where(far, 1.0 - outside, 1.0)


def coverage(seen, dirs, near, focal: float):
    """How loosely each blob is held along the lines it was seen by, in centimetres a pixel: what a pixel spans at the
    nearest frame that saw it (near, in m, over the frames' focal length in pixels), over how widely the directions it
    was seen from spread (in radians, from the length of their mean: dirs / seen). A blob seen close up from all round
    is held to a millimetre; one glimpsed along one line could be anywhere on it. survey()'s counts, as numpy arrays;
    inf for a blob no frame saw."""
    import numpy as np
    spread = np.sqrt(np.clip(2 * (1 - np.linalg.norm(dirs, axis=1) / np.maximum(seen, 1)), 0, None))
    return np.where(np.asarray(seen) > 0, 100 * np.asarray(near, np.float64) / focal / np.maximum(spread, 1e-3), np.inf)


def loosely_held(slack, far, how: tuple = LOOSE):
    """Which blobs are loosely held (LOOSE): their coverage() over LOOSE's first, and over its second times the median of
    the blobs that aren't of the outskirts already (far). Numpy arrays; a blob no frame saw (inf) is."""
    import numpy as np
    slack, far = np.asarray(slack, np.float64), np.asarray(far, bool)
    held = slack[~far & np.isfinite(slack)]
    return slack > max(how[0], how[1] * (float(np.median(held)) if len(held) else 0.0))


def room(plan, good, walked, how: tuple = ROOM):
    """A closed-in walk's own room on the plan (ROOM): the cells that hold well covered blobs, and those round where
    its frames were taken, with the gaps between them closed and what they enclose filled in; of that, the one piece
    the walk is in, grown a little. What's outside it is what the walk only glimpsed: through a doorway or a window, or
    in a mirror (glimpsed()). The plan reaches 15 m beyond the walk; a blob further off counts as at its edge.

    Args:
        plan: (n, 2) each blob's x and z. good: which of them are well covered (coverage(), and opaque enough).
        walked: (m, 2) where the frames were taken.

    Returns:
        (inside: whether each blob is within the room; beyond: how far outside it each of the others is, in m: 0 within).
    """
    import cv2
    import numpy as np
    _, _, cell, least, close, grow, walk = how
    plan, walked = np.asarray(plan, np.float64), np.asarray(walked, np.float64)
    lo = walked.min(axis=0) - 15.0
    dims = np.ceil((walked.max(axis=0) + 15.0 - lo) / cell).astype(int) + 1
    ij = np.clip(np.floor((plan - lo) / cell).astype(int), 0, dims - 1)
    count = np.zeros((dims[1], dims[0]), np.int32)
    g = ij[np.asarray(good, bool)]
    np.add.at(count, (g[:, 1], g[:, 0]), 1)
    grid = (count >= least).astype(np.uint8)
    at = np.clip(np.floor((walked - lo) / cell).astype(int), 0, dims - 1)
    for a, b in np.unique(at, axis=0):
        cv2.circle(grid, (int(a), int(b)), max(1, round(walk / cell)), 1, -1)
    disc = lambda m: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * round(m / cell) + 1,) * 2)  # noqa: E731
    grid = cv2.morphologyEx(grid, cv2.MORPH_CLOSE, disc(close))
    flood = np.pad(grid, 1)     # what the plan's edge can't reach is enclosed
    cv2.floodFill(flood, None, (0, 0), 2)
    grid = (flood[1:-1, 1:-1] != 2).astype(np.uint8)
    n, lab = cv2.connectedComponents(grid, connectivity=8)
    mine = np.bincount(lab[at[:, 1], at[:, 0]], minlength=n)
    mine[0] = 0
    grid = cv2.dilate((lab == int(mine.argmax())).astype(np.uint8), disc(grow))
    off = cv2.distanceTransform(1 - grid, cv2.DIST_L2, 5) * cell
    inside = grid[ij[:, 1], ij[:, 0]].astype(bool)
    return inside, np.where(inside, 0.0, off[ij[:, 1], ij[:, 0]])


def glimpsed(pos, weight, solid, beyond, how: tuple = PIECE):
    """What a closed-in walk only glimpsed, in pieces (PIECE): the blobs beyond its room (room()'s beyond, over 0), joined
    where they're within a cell of each other, by the blobs that aren't faint (a faint one is of the piece in its cell, or
    in one next to it: of none, a piece hidden would leave its haze). The room through a doorway is one piece, a
    mirror's reflection another: for the owner to hide or keep each
    whole, as how well each was covered doesn't tell which is worth keeping. A piece counts when a quarter of it reaches
    well beyond the room's edge; one that doesn't is the room's own wall, where the edge fell short of it.

    Args:
        pos: (n, 3) the blobs. weight: how much of what's drawn each is. solid: which aren't faint.

    Returns:
        (label: each blob's piece, numbered from 1: first those big enough to be told apart in the file, then the
        rest, each lot by how much of what's drawn it holds, the most first; 0 for a blob within the room or of no
        piece that counts. told: how many of the first are told apart).
    """
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    cell, _, reach, least, blobs, share, most = how
    pos, weight, beyond = np.asarray(pos, np.float64), np.asarray(weight, np.float64), np.asarray(beyond, np.float64)
    label = np.zeros(len(pos), np.int64)
    idx = np.nonzero(beyond > 0)[0]
    firm = np.asarray(solid, bool)[idx]
    if not firm.any():
        return label, 0
    ijk = np.floor((pos[idx] - pos[idx].min(axis=0)) / cell).astype(np.int64) + 1     # from 1: a cell's neighbours aren't below 0
    dims = ijk.max(axis=0) + 2
    key = (ijk[:, 0] * dims[1] + ijk[:, 1]) * dims[2] + ijk[:, 2]
    cells = np.unique(key[firm])
    steps = sorted(((dx * dims[1] + dy) * dims[2] + dz for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)), key=abs)
    pairs = []
    for d in steps:     # each cell with the 13 of its 26 neighbours that come after it
        if d > 0:
            at = np.minimum(np.searchsorted(cells, cells + d), len(cells) - 1)
            hit = cells[at] == cells + d
            pairs.append(np.stack([np.nonzero(hit)[0], at[hit]], axis=1))
    e = np.concatenate(pairs)
    n, of_cell = connected_components(coo_matrix((np.ones(len(e), np.int8), (e[:, 0], e[:, 1])), shape=(len(cells),) * 2), directed=False)
    of = np.full(len(idx), -1)
    for d in steps:     # each blob's own cell's piece, or else that of a cell next to it
        at = np.minimum(np.searchsorted(cells, key + d), len(cells) - 1)
        of = np.where((of < 0) & (cells[at] == key + d), of_cell[at], of)
    total, found = float(weight.sum()) or 1.0, []
    for c in np.unique(of[of >= 0]):
        m = of == c
        if np.percentile(beyond[idx[m]], 75) >= reach:
            drawn = float(weight[idx[m]].sum())
            found.append((not (int(m.sum()) >= least and (int(m.sum()) >= blobs or drawn / total >= share)), -drawn, m))
    found.sort(key=lambda f: f[:2])
    for k, (_, _, m) in enumerate(found, start=1):
        label[idx[m]] = k
    return label, min(sum(1 for f in found if not f[0]), most)


def walk_pieces(means, scales, opacity, counts: tuple, cams, viewmats, K, size: tuple[int, int]) -> tuple:
    """What a closed-in walk glimpsed beyond its own room, in pieces: its blobs' coverage(), the room() they make on the
    plan, and glimpsed()'s pieces of the rest. means, scales, opacity: the blobs kept; counts: survey()'s (seen, dirs,
    near) of them; cams (n, 3): where every frame was taken; viewmats, K, size (w, h): the frames it was fitted to.
    Torch tensors.

    Returns:
        (label: each blob's piece, as glimpsed() numbers them; pieces: of those the file tells apart, the first of
        them, [{n: its number, blobs, share: of all that's drawn, middle: of what's drawn of it, box: [least, most] that
        holds nearly all of it, eye: where the frame was that saw the most of it, for a view of it to start}]).
    """
    import numpy as np
    import torch
    seen, dirs, near = counts
    pos, solid = means.cpu().numpy(), opacity.cpu().numpy()
    slack = coverage(seen.cpu().numpy(), dirs.cpu().numpy(), near.cpu().numpy(), float(K[0, 0]))
    _, beyond = room(pos[:, [0, 2]], (slack < ROOM[0]) & (solid > ROOM[1]), cams[:, [0, 2]].cpu().numpy())
    drawn = solid * scales.prod(dim=1).pow(2 / 3).cpu().numpy()
    label, told = glimpsed(pos, drawn, solid > PIECE[1], beyond)
    towards, pieces = torch.nn.functional.normalize(dirs, dim=1), []
    for k in range(1, told + 1):
        m = np.nonzero(label == k)[0]
        some = torch.from_numpy(m[np.random.default_rng(0).permutation(len(m))[:4000]]).to(means.device)
        vm = viewmats[seen_from(means[some], towards[some], viewmats, K, size)]
        pieces.append({"n": k, "blobs": len(m), "share": round(float(drawn[m].sum() / drawn.sum()), 4),
                       "middle": [round(float(x), 3) for x in (pos[m] * drawn[m, None]).sum(axis=0) / drawn[m].sum()],
                       "box": [[round(float(x), 2) for x in np.percentile(pos[m], q, axis=0)] for q in (2, 98)],
                       "eye": [round(float(x), 3) for x in -vm[:3, :3].T @ vm[:3, 3]]})
    return torch.from_numpy(label).to(means.device), pieces


def seen_from(pts, towards, viewmats, K, size: tuple[int, int], within_deg: float = 20.0) -> int:
    """Which frame (its place in viewmats) had the most of these blobs in it from about where each was seen: pts (m, 3),
    and towards, the way from each to where it was seen from, on average (unit vectors). Where a view of a piece of
    what a walk glimpsed starts (fit_walk()'s pieces). Torch tensors."""
    import torch
    W, H = size
    R, t = viewmats[:, :3, :3], viewmats[:, :3, 3]
    cam = torch.einsum("fij,mj->fmi", R, pts) + t[:, None]
    z = cam[..., 2].clamp(min=1e-6)
    u, v = K[0, 0] * cam[..., 0] / z + K[0, 2], K[1, 1] * cam[..., 1] / z + K[1, 2]
    to = torch.nn.functional.normalize(-torch.einsum("fji,fj->fi", R, t)[:, None] - pts[None], dim=-1)
    ok = (cam[..., 2] > 0.1) & (u >= 0) & (u < W) & (v >= 0) & (v < H) & ((to * towards[None]).sum(dim=-1) > math.cos(math.radians(within_deg)))
    return int(ok.sum(dim=1).argmax())


def spread_out(points, n: int):
    """n of these points (m, 3), or all of fewer, spread as far apart as they go: the one nearest their middle, then each
    time the one furthest from those taken. Their places among points, a torch tensor."""
    import torch
    taken = [int(torch.cdist(points.median(dim=0).values[None], points)[0].argmin())]
    least = torch.cdist(points[taken], points)[0]
    while len(taken) < min(n, len(points)):
        taken.append(int(least.argmax()))
        least = torch.minimum(least, torch.cdist(points[taken[-1:]], points)[0])
    return torch.tensor(taken, device=points.device)


def backdrop(blobs: tuple, facing, eyes, out: Path, how: tuple = BACK) -> dict:
    """What's round a walk as a blur, for its viewer to draw behind its blobs: where no frame looked (most of a room's
    ceiling, patches of its walls) there are none, and the page's own background shows through as holes, dark or
    white. All its blobs as the viewer shows them from each of eyes (some of its frames' places, spread out: from one
    alone, what stood by it is a dark shape that way from everywhere), every way at once, averaged; what's drawn from
    none of them filled by what's drawn on average; blurred (BACK), and saved to out as an equirectangular WebP laid out
    as panorama()'s is. blobs as gsplat draws them (means, quats, scales, opacities, colors), facing as sides() has
    it, eyes (m, 3): torch tensors on the GPU.

    Returns:
        {eyes: how many, size: [w, h], blur_deg}.
    """
    import torch
    from gsplat import rasterization
    from PIL import Image
    width, blur_deg, side = how
    height, F = width // 2, torch.nn.functional
    means, quats, scales, opacity, colors = blobs
    dev = means.device
    with torch.no_grad():
        K = torch.tensor([[side / 2, 0, side / 2], [0, side / 2, side / 2], [0, 0, 1]], dtype=torch.float32, device=dev)
        lat = (0.5 - (torch.arange(height, device=dev) + 0.5) / height) * math.pi
        lon = ((torch.arange(width, device=dev) + 0.5) / width - 0.5) * 2 * math.pi
        la, lo = torch.meshgrid(lat, lon, indexing="ij")
        d = torch.stack([torch.cos(la) * torch.sin(lo), torch.sin(la), torch.cos(la) * torch.cos(lo)], dim=-1)
        colour, cover = torch.zeros((height, width, 3), device=dev), torch.zeros((height, width, 1), device=dev)
        for eye in eyes:
            o = opacity * shown(means, quats, scales, facing, eye, near=bubble())
            # a cube's six views from there, each one's part of every way read from it
            for ahead, down in (((1, 0, 0), (0, -1, 0)), ((-1, 0, 0), (0, -1, 0)), ((0, 0, 1), (0, -1, 0)), ((0, 0, -1), (0, -1, 0)),
                                ((0, 1, 0), (0, 0, 1)), ((0, -1, 0), (0, 0, -1))):
                z, y = (torch.tensor(a, dtype=torch.float32, device=dev) for a in (ahead, down))
                R = torch.stack([torch.linalg.cross(y, z), y, z])      # the view's own axes: right, down, ahead
                vm = torch.eye(4, device=dev)
                vm[:3, :3], vm[:3, 3] = R, -R @ eye
                drawn, alpha, _ = rasterization(means, quats, scales, o, colors, vm[None], K[None], side, side, packed=False)
                c = d @ R.T
                there = ((c[..., 2] > 1e-6) & (c[..., 0].abs() <= c[..., 2]) & (c[..., 1].abs() <= c[..., 2]))[..., None]
                got = F.grid_sample(torch.cat([drawn[0], alpha[0]], dim=-1).permute(2, 0, 1)[None], (c[..., :2] / c[..., 2:].clamp(min=1e-6))[None],
                                    align_corners=False)[0].permute(1, 2, 0)
                colour += torch.where(there, got[..., :3], torch.zeros_like(got[..., :3]))
                cover += torch.where(there, got[..., 3:], torch.zeros_like(got[..., 3:]))
        # what few of them saw that way leans to what's drawn on average
        pano = (colour + 0.25 * colour.sum(dim=(0, 1)) / cover.sum().clamp(min=1e-6)) / (cover + 0.25)
        t = pano.permute(2, 0, 1)[None]
        for axis, pad, mode in ((3, lambda k: (k, k, 0, 0), "circular"), (2, lambda k: (0, 0, k, k), "replicate")):     # round and round, then up and down
            px = blur_deg / 360 * width
            k = int(px * 3)
            g = torch.exp(-((torch.arange(2 * k + 1, device=dev) - k) ** 2) / (2 * px * px))
            shape = [1, 1, 1, 1]
            shape[axis] = 2 * k + 1
            t = F.conv2d(F.pad(t, pad(k), mode=mode), (g / g.sum()).view(shape).repeat(3, 1, 1, 1), groups=3)
        picture = (t[0].permute(1, 2, 0).clamp(0, 1) * 255).round().byte().cpu().numpy()
    tmp = out.with_suffix(".partial.webp")
    Image.fromarray(picture, "RGB").save(tmp, "WEBP", lossless=True)      # small as it is, and drawn many times its size: no blocks
    tmp.replace(out)
    return {"eyes": len(eyes), "size": [width, height], "blur_deg": blur_deg}


def specks(means, widest, counted):
    """Which blobs are specks alone in the air (SPECK): small, with next to nothing round them. counted: the blobs that
    count as being round one (those otherwise kept). Torch tensors."""
    import torch
    most, cell_m, least = SPECK
    cell = torch.floor(means / cell_m).long()
    key = lambda c: ((c[:, 0] + 100_000) * 400_003 + (c[:, 1] + 100_000)) * 400_009 + (c[:, 2] + 100_000)  # noqa: E731
    keys, counts = torch.unique(key(cell[counted]), return_counts=True)
    around = torch.zeros(len(means), dtype=torch.long, device=means.device)
    if not len(keys):
        return widest < most
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                k = key(cell + torch.tensor([dx, dy, dz], device=means.device))
                at = torch.searchsorted(keys, k).clamp(max=len(keys) - 1)
                around += torch.where(keys[at] == k, counts[at], torch.zeros_like(at))
    return (widest < most) & (around < least)


def _ssim_window(dev):
    import torch
    g = torch.exp(-(torch.arange(11, device=dev) - 5.0) ** 2 / (2 * 1.5 ** 2))
    g = g / g.sum()
    return (g[:, None] * g[None, :])[None, None].repeat(3, 1, 1, 1)


def ssim(x, y, window):
    """The mean structural similarity of two pictures (H, W, 3), over 11-pixel Gaussian windows, as 3DGS has it."""
    import torch
    x, y = x.permute(2, 0, 1)[None], y.permute(2, 0, 1)[None]
    mu = lambda z: torch.nn.functional.conv2d(z, window, padding=5, groups=3)  # noqa: E731
    mx, my = mu(x), mu(y)
    sx, sy, sxy = mu(x * x) - mx * mx, mu(y * y) - my * my, mu(x * y) - mx * my
    return (((2 * mx * my + 1e-4) * (2 * sxy + 9e-4)) / ((mx * mx + my * my + 1e-4) * (sx + sy + 9e-4))).mean()


def walk_keep(blobs: tuple, viewmats, K, size: tuple[int, int], cams, radius: float, faint: float = MIN_OPACITY) -> tuple:
    """Which of a walk's blobs are worth keeping, by what its frames saw of them (survey()): not one seen by under
    MIN_VIEWS frames, fainter than `faint`, wider than HUGE of the walk's radius, within BY_CAMERA of where a frame was
    taken (cams, (n, 3)), or a speck alone in the air (specks()). blobs as gsplat draws them; all torch tensors.

    Returns:
        (keep; how many each rule drops, {unseen, faint, by_camera, huge, specks}: the first two of them all, the rest of
        what those leave; survey()'s (seen, dirs, front, each, near)).
    """
    import torch
    means, _, scales, opacity, _ = blobs
    seen, dirs, front, each, near = survey(blobs, viewmats, K, size)
    by_cam = torch.cat([torch.cdist(means[i:i + 200_000], cams).min(dim=1).values for i in range(0, len(means), 200_000)])
    widest = scales.max(dim=1).values
    keep = (seen >= MIN_VIEWS) & (opacity >= faint)
    alone = specks(means, widest, keep)
    left = {"unseen": int((seen < MIN_VIEWS).sum()), "faint": int((opacity < faint).sum()), "by_camera": int((keep & (by_cam < BY_CAMERA)).sum()),
            "huge": int((keep & (widest > HUGE * radius)).sum()), "specks": int((keep & alone).sum())}
    return keep & (by_cam >= BY_CAMERA) & (widest <= HUGE * radius) & ~alone, left, (seen, dirs, front, each, near)


def fit_walk(job: Path, task: dict, out_dir: Path, log: Log = print, steps: int | None = None, max_side: int = WALK_SIDE, progress=None) -> dict:
    """Fit a capture of the scenery alone (splat_only_task()'s task, in a job's folder) from its frames as their own
    features place them (walksfm.place(): the phone's tracking has them centimetres and a degree or two off, and knows
    nothing of the lens's bend, which smears whatever is near, as most of a room is), the way 3D Gaussian splatting is
    usually fitted: blobs start at the points the frames share, with their colours; what's drawn is compared with a
    frame by colour and by structure (SSIM_SHARE); blobs are moved to where they're needed, up to WALK_SPLATS of them
    (gsplat's MCMC strategy), by steps that shrink as it goes; needles are held back (NEEDLE).

    The placing is kept beside what's fitted (PLACING_FILE). With one in the job's folder, of these same frames (a fit
    before this one's, walksfm.load()), the frames aren't placed again: it starts from the same places and points and
    holds the same frames back, so that the two fits' scores differ by their settings and not by where their frames
    were put (placings of a room's walk differed by a millimetre or two a frame, a few frames by centimetres; and
    placing was 23 of a fit's 57 minutes). The record's "placed" says when they were placed and whether for this fit.

    The last part of it (SETTLE) is of the blobs it keeps alone: by which blobs the frames really saw (walk_keep()), one
    seen by under MIN_VIEWS, faint, huge, right by a camera, or a speck alone in the air is dropped there, and the rest
    are fitted on without them, so that the file is what was fitted. What that frees of the budget goes to where the
    frames ask for more detail (REFILL): the blobs pulled at hardest are split in two, in rounds. In the end the same
    dropping again (the few that have become so since), and a blob only ever seen from one side (sides()) is marked so in the file (write()'s facing),
    for the viewer to leave it out from behind, so that a room's walls and ceiling don't hide it from outside. The
    record's "view" is where a visitor starts: the sharp frame that saw the most; its "quality", how the file draws the
    frames held back, as the viewer shows it from where each was taken.

    What a closed-in walk glimpsed beyond its own room (through a doorway, in a mirror) is found in pieces
    (walk_pieces()): all of it marked as its outskirts, and the bigger pieces told apart in the file (write()'s piece)
    and listed in the record's "pieces", for its owner to hide the ones not worth showing. Its loosely held blobs are of
    its outskirts as well (loosely_held()): what fills in a plain wall from within is a smear from outside. And where no frame looked
    there are no blobs, so it leaves a blur of what's round the walk for the viewer to draw behind them (backdrop(),
    BACK_FILE; the record's "back").

    progress(part, frac, detail, upto) is told how far it's got, in each of its parts in turn: "place" (its frames placed:
    walksfm.place()'s own; never said where a fit before's placing is used), "read" (its frames read, and the people in
    them found: walk_frames()'s) and "fit" (its steps, FIT_SHARE of it, then its scoring and writing).

    Raises:
        Unplaced: its frames couldn't be placed by their features. RuntimeError: too few of them could be read.
    """
    import numpy as np
    import torch
    from gsplat import rasterization
    from gsplat.strategy import MCMCStrategy
    from gsplat.strategy.ops import remove, split
    t0, dev = time.time(), "cuda"
    F = torch.nn.functional
    how = blur_settings({**WALK_BLUR, **(task.get("blur") or {})})
    views = [v for v in task["views"] if v["folder"] == "scenery"]
    if len({tuple(v["size"]) for v in views}) != 1:
        raise Unplaced("its frames aren't all of one size")
    said = progress or (lambda *a, **k: None)
    placed, reused = walk_placing(job, views, out_dir, log, lambda *a, **k: said("place", *a, **k))
    placing_s = 0.0 if reused else placed["stats"]["seconds"]
    said("read", 0.0, "finding the people in its frames")
    data = walk_frames(job, views, placed, max_side, lambda *a, **k: said("read", *a, **k))
    views, frames = data["views"], torch.from_numpy(data["frames"])
    n, (H, W) = len(views), frames.shape[1:3]
    if n < MIN_VIEWS:
        raise RuntimeError(f"only {n} of its frames could be placed: at least {MIN_VIEWS} are needed")
    K = torch.tensor(data["K"], dtype=torch.float32, device=dev)
    vms = torch.tensor(data["viewmats"], dtype=torch.float32, device=dev)
    centres = np.array([-vm[:3, :3].T @ vm[:3, 3] for vm in data["viewmats"]])
    centre = np.median(centres, axis=0)
    radius = float(np.percentile(np.linalg.norm(centres - centre, axis=1), 95)) or 1.0

    def image(i: int):
        f = frames[i].to(dev)
        return f[..., :3].float() / 255, f[..., 3:] > 127

    # held back and weighted as fit_views() has them, but only sharp ones are held back: it's scored by what it could draw.
    # Which are sharp enough for that is as WALK_BLUR has it whatever the task says, so that fits of the same places
    # with other settings are scored by the same frames
    weights = np.array([blur_weight(v.get("blur_px"), how) for v in views])
    smeared = [i for i, v in enumerate(views) if isinstance(v.get("blur_px"), (int, float)) and v["blur_px"] > how["from_px"]]
    walks = [i for i, v in enumerate(views) if v.get("kind") == "walk" and not v.get("hand") and not (v.get("blur_px") or 0) > min(WALK_BLUR["from_px"], BLUR["from_px"])]
    held = walks[HOLD_EVERY // 2::HOLD_EVERY] if len(walks) >= 2 * HOLD_EVERY else []
    train = [i for i in range(n) if i not in set(held) and weights[i] > 0]
    if len(train) < MIN_VIEWS:
        weights[:] = 1.0
        train = [i for i in range(n) if i not in set(held)]
    smeared = [i for i in smeared if i not in set(held)]
    squares = [coarseness(v.get("blur_px"), W / v["size"][0], how) for v in views]
    steps = steps or int(min(max(30 * len(train), WALK_STEPS[0]), WALK_STEPS[1]))
    log(f"splat: {n} frames at {W}x{H}, {len(held)} of them held back to score it by; {steps} steps")

    pts, cols = np.asarray(placed["points"], np.float32), np.asarray(placed["colours"], np.float32)
    near = np.linalg.norm(pts - centre, axis=1) < 12 * radius
    means = torch.tensor(pts[near], device=dev)
    gap = torch.cat([torch.cdist(means[i:i + 512], means).topk(4, largest=False).values[:, 1:].mean(dim=1) for i in range(0, len(means), 512)])
    params = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(means),
        "scales": torch.nn.Parameter(torch.log((gap * 0.1).clamp(min=1e-4))[:, None].repeat(1, 3)),      # MCMC's start: small and solid
        "quats": torch.nn.Parameter(F.normalize(torch.rand((len(means), 4), device=dev), dim=1)),
        "opacities": torch.nn.Parameter(torch.zeros(len(means), device=dev)),
        "colors": torch.nn.Parameter(torch.logit(torch.tensor(cols[near], device=dev).clamp(0.02, 0.98))),
    })
    lrs = {"means": 1.6e-4 * radius, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "colors": 2.5e-3}
    optimizers = {k: torch.optim.Adam([{"params": params[k], "lr": lr, "name": k}], eps=1e-15) for k, lr in lrs.items()}
    sched = torch.optim.lr_scheduler.ExponentialLR(optimizers["means"], gamma=0.01 ** (1.0 / steps))
    settle_at = int(steps * SETTLE[0])
    strategy = MCMCStrategy(cap_max=WALK_SPLATS, refine_start_iter=500, refine_stop_iter=settle_at, refine_every=100)
    strategy.check_sanity(params, optimizers)
    state = strategy.initialize_state()
    looks = torch.nn.Parameter(torch.zeros((n, 3, 4), device=dev))      # each frame's own colours, as the light changes over a walk
    look_opt = torch.optim.Adam([looks], lr=1e-3)
    window, eye3 = _ssim_window(dev), torch.eye(3, device=dev)

    def render(vm, **kw):
        return rasterization(params["means"], params["quats"], torch.exp(params["scales"]), torch.sigmoid(params["opacities"]),
                             torch.sigmoid(params["colors"]), vm[None], K[None], W, H, packed=False, **kw)

    def refill() -> int:
        """Splits the blobs the fit pulls at hardest in two (pull, pulls), as many as REFILL allows and the budget has
        room for; how many."""
        nonlocal pull, pulls
        n_now = len(params["means"])
        n = min(int(REFILL[1] * n_now), REFILL[4] - n_now)
        if n > 0 and pull is not None and len(pull) == n_now:
            mean = torch.where(pulls >= MIN_VIEWS, pull / pulls.clamp(min=1), torch.zeros_like(pull))
            n = min(n, int((mean > 0).sum()))
            if n > 0:
                mask = torch.zeros(n_now, dtype=torch.bool, device=dev)
                mask[mean.topk(n).indices] = True
                split(params, optimizers, {}, mask, revised_opacity=True)
        else:
            n = 0
        pull = pulls = None
        return n

    rng = np.random.default_rng(0)
    upto = np.cumsum(weights[train])
    cams = torch.tensor(centres, dtype=torch.float32, device=dev)
    total, settled, split_n = 0, {}, 0
    rounds = {settle_at + int(k * (steps - settle_at) * REFILL[2] / REFILL[0]) for k in range(REFILL[0])}
    pull = pulls = None         # how hard the fit pulls at each blob's place on the frames that see it (summed), and how many did
    told = 0.0
    # (a fit has all the blobs it's given, WALK_SPLATS, for most of its steps: said, as a round million reads as a fault)
    given = lambda n: " (all a fit is given)" if n >= WALK_SPLATS else ""
    said("fit", 0.0, f"step 0 of {steps}")
    for step in range(steps):
        if time.time() - told >= 2:     # how far it's got, every couple of seconds
            told = time.time()
            said("fit", FIT_SHARE * step / steps, f"step {step} of {steps}, {len(params['means']):,} blobs" + given(len(params['means'])))
        if step == settle_at:       # from here on, only what will be kept
            with torch.no_grad():
                now = (params["means"], F.normalize(params["quats"], dim=1), torch.exp(params["scales"]), torch.sigmoid(params["opacities"]),
                       torch.sigmoid(params["colors"]))
                # the fainter than SETTLE's go, but never more than three in four: a fit that has become all haze keeps its best
                faint = min(SETTLE[1], float(torch.quantile(now[3][::max(1, len(now[3]) // 500_000)], 0.75)))
                keep, settled, _ = walk_keep(now, vms[train], K, (W, H), cams, radius, faint)
            total = len(keep)
            remove(params, optimizers, {}, ~keep)
            if pull is not None and len(pull) == total:
                pull, pulls = pull[keep], pulls[keep]
            del now, keep
            torch.cuda.empty_cache()
            log(f"splat: step {step} of {steps}: {len(params['means'])} of {total} blobs kept, and fitted on without the rest"
                + (f" (the fainter than {faint:.3f}: most were under {SETTLE[1]})" if faint < SETTLE[1] else ""))
        if step in rounds:      # the budget the haze had goes to where detail is missing
            with torch.no_grad():
                got = refill()
            split_n += got
            if got:
                log(f"splat: step {step} of {steps}: {got} blobs split in two where the frames ask for more, {len(params['means'])} now")
        settling = step >= settle_at
        tracking = bool(rounds) and settle_at - REFILL[3] <= step < max(rounds)
        i = train[min(int(np.searchsorted(upto, rng.random() * upto[-1], side="right")), len(train) - 1)]
        gt, m = image(i)
        colors, alphas, info = render(vms[i], absgrad=True) if tracking else render(vms[i])
        if tracking:
            info["means2d"].retain_grad()
        rgb = colors[0] + (1 - alphas[0]) * torch.rand(3, device=dev)     # a random background: only what the frames show becomes opaque
        rgb = rgb @ (eye3 + looks[i, :, :3]).T + looks[i, :, 3]
        if squares[i] > 1:      # a smeared one, compared only as finely as it shows, if asked
            pool = lambda x: F.avg_pool2d(x.permute(2, 0, 1)[None], squares[i])[0]  # noqa: E731
            loss = torch.abs(pool((rgb - gt) * m)).sum() / (pool(m.float()).sum() * 3 + 1)
        else:
            loss = (1 - SSIM_SHARE) * (torch.abs(rgb - gt) * m).sum() / (m.sum() * 3 + 1) + SSIM_SHARE * (1 - ssim(rgb * m, gt * m, window))
        sc = torch.exp(params["scales"])
        # MCMC's own: nothing opaque or big without cause. Once settling, what's kept may be as opaque as it takes
        parts = {"the frame": loss, "opacity": 0.0 if settling else 0.01 * torch.sigmoid(params["opacities"]).mean(), "size": 0.01 * sc.mean(),
                 "needles": NEEDLE[1] * (sc.max(dim=1).values / sc.median(dim=1).values.clamp(min=1e-9) - NEEDLE[0]).clamp(min=0).mean()}
        loss = sum(parts.values())
        loss.backward()
        if tracking:
            with torch.no_grad():
                g = info["means2d"].absgrad[0].norm(dim=-1)
                vis = (info["radii"][0] > 0).reshape(len(g), -1).all(dim=1)
                if pull is None or len(pull) > len(g):
                    pull, pulls = torch.zeros_like(g), torch.zeros_like(g)
                elif len(pull) < len(g):        # MCMC's new blobs come last
                    pad = torch.zeros(len(g) - len(pull), device=dev)
                    pull, pulls = torch.cat([pull, pad]), torch.cat([pulls, pad])
                pull[vis] += g[vis]
                pulls[vis] += 1
        if not settling:
            strategy.step_post_backward(params, optimizers, state, step, info, lr=sched.get_last_lr()[0])
        for opt in [*optimizers.values(), look_opt]:
            opt.step()
            opt.zero_grad(set_to_none=True)
        sched.step()
        if step % 1000 == 0 or step == steps - 1:
            log(f"splat: step {step + 1} of {steps}, {len(params['means'])} blobs{given(len(params['means']))}, loss {loss.item():.4f} ("
                + ", ".join(f"{k} {float(v.detach() if torch.is_tensor(v) else v):.4f}" for k, v in parts.items()) + ")")
            if WALK_DEBUG:
                with torch.no_grad():
                    o, w = torch.sigmoid(params["opacities"]), sc.max(dim=1).values
                    r = w / sc.median(dim=1).values.clamp(min=1e-9)
                    log(f"splat:   opacity median {float(o.median()):.4f}, {float((o < 0.005).float().mean()):.3f} under 0.005, {float((o < 0.05).float().mean()):.3f} under 0.05; "
                        f"widest median {float(w.median()):.4f} m, max {float(w.max()):.2f} m; ratio median {float(r.median()):.1f}, {float((r > 6).float().mean()):.3f} over 6, "
                        f"{float((r > 100).float().mean()):.4f} over 100, max {float(r.max()):.0f}; nan {int(torch.isnan(params['means']).any(dim=1).sum())}")
    fitted = time.time()
    said("fit", FIT_SHARE, "scoring it by the frames it held back, and writing it", 1.0)

    for p in params.values():
        p.grad = None

    with torch.no_grad():
        total = total or len(params["means"])
        opacity, scales, means = torch.sigmoid(params["opacities"]), torch.exp(params["scales"]), params["means"]
        quats = F.normalize(params["quats"], dim=1)
        look = looks[train].mean(dim=0)       # the walk's own light, on average: the colours the file keeps
        colors = (torch.sigmoid(params["colors"]) @ (eye3 + look[:, :3]).T + look[:, 3]).clamp(0, 1)
        blobs = (means, quats, scales, opacity, colors)
        keep, left, (seen, dirs, front, each, near) = walk_keep(blobs, vms[train], K, (W, H), cams, radius)
        left = {k: v + settled.get(k, 0) for k, v in left.items()}
        facing = sides(seen, dirs, front, quats, scales)
        weight = opacity * scales.prod(dim=1).pow(1 / 3)        # the most visible first, for SMALL_FILE
        order = torch.argsort(torch.where(keep, weight, torch.full_like(weight, -1)), descending=True)[:int(keep.sum())]
        # the walk's outskirts, where it's closed in: the few blobs far from where any frame was taken, or that few saw
        plan = torch.cat([torch.cdist(means[i:i + 200_000][:, [0, 2]], cams[:, [0, 2]]).min(dim=1).values for i in range(0, len(means), 200_000)])
        far = plan > OUTSKIRTS[0]
        closed = float((~far[order]).float().mean()) >= OUTSKIRTS[1]
        if not closed:
            far = torch.zeros_like(far)
        else:
            far |= seen < OUTSKIRTS[2] * float(seen[order].float().median())
        facing, far = facing[order].clone(), far[order].clone()         # of the blobs kept, as the rest is from here on
        # and what it glimpsed beyond its own room, in pieces (glimpsed()): all of it its outskirts, and the pieces big
        # enough told apart in the file, each with where a view of it starts: the frame that saw the most of it
        piece, pieces, loose = torch.zeros(len(order), dtype=torch.long, device=dev), [], 0
        if closed:
            # its loosely held blobs are of its outskirts too (LOOSE): the smears round a room seen from outside
            slack = coverage(seen[order].cpu().numpy(), dirs[order].cpu().numpy(), near[order].cpu().numpy(), float(K[0, 0]))
            more = torch.from_numpy(loosely_held(slack, far.cpu().numpy())).to(dev) & ~far
            loose = int(more.sum())
            far |= more
            label, pieces = walk_pieces(means[order], scales[order], opacity[order], (seen[order], dirs[order], near[order]), cams, vms[train], K, (W, H))
            far |= label > 0
            piece = torch.where(label <= len(pieces), label, torch.zeros_like(label))
            facing[piece > 0] = -1      # where its side would be kept, a piece's blob says which piece
        args = [x[order].cpu().numpy() for x in (means, scales, quats, colors, opacity)] + [facing.cpu().numpy(), far.cpu().numpy()]
        of_piece = piece.cpu().numpy() if closed else None     # (where there are outskirts: none of them a piece, too)
        # scored on the frames held back, as the file's blobs draw them from where each was taken (one-sided blobs left
        # out from behind and those right by the view faded, as the viewer has them), each in its own light: the colours drawn are fitted to the frame's as
        # a whole (as the fit learns each of its frames' "looks"), in one go. They aren't lined up first as score_held()
        # does: they were placed along with the rest
        kept, scores = tuple(x[order] for x in blobs), {}
        for i in held:
            gt, m = image(i)
            faced = kept[3] * shown(kept[0], kept[1], kept[2], facing, cams[i], near=bubble())
            drawn, alphas, _ = rasterization(kept[0], kept[1], kept[2], faced, kept[4], vms[i][None], K[None], W, H, packed=False)
            rgb = drawn[0] + (1 - alphas[0]) * 0.5
            x = torch.cat([rgb, torch.ones_like(rgb[..., :1])], dim=-1)
            xs, ys = x[m[..., 0]], gt[m[..., 0]]
            if len(xs) < 1000:
                continue
            fitted_look = torch.linalg.solve(xs.T @ xs + 1e-6 * torch.eye(4, device=dev), xs.T @ ys)
            mse = float((((x @ fitted_look).clamp(0, 1) - gt) ** 2 * m).sum() / (m.sum() * 3 + 1))
            scores[views[i]["name"]] = -10 * math.log10(max(mse, 1e-10))
        out_dir.mkdir(parents=True, exist_ok=True)
        write(out_dir / FILE, *args, piece=of_piece)
        write(out_dir / SMALL_FILE, *(a[:WALK_SMALL] for a in args), piece=None if of_piece is None else of_piece[:WALK_SMALL])
        back = None
        try:
            back = backdrop(kept, facing, cams[spread_out(cams, BACK_EYES)], out_dir / BACK_FILE)
        except Exception as e:      # a splat without its backdrop is still one
            log(f"splat: its backdrop failed: {type(e).__name__}: {e}")
        # where a visitor starts: where the sharp frame that saw the most was, looking at what it looked at
        best = max((k for k, i in enumerate(train) if not (views[i].get("blur_px") or 0) > 4), key=lambda k: each[k], default=0)
        vm = data["viewmats"][train[best]]
        drawn, _, _ = rasterization(*(x[order] for x in blobs), vms[train[best]][None], K[None], W, H, packed=False, render_mode="ED")
        ahead = float(drawn[0, H // 2 - 20:H // 2 + 20, W // 2 - 20:W // 2 + 20, 0].median())
        start = centres[train[best]]
        view_ = {"eye": [round(float(x), 3) for x in start], "target": [round(float(x), 3) for x in start + vm[2, :3] * (ahead if ahead > 0.2 else 2.0)],
                 "frame": views[train[best]]["name"]}
    # where each frame was, as its features placed it, in the order they were taken: for a view to follow the walk by, and
    # for drawing the splat as a frame saw it
    (out_dir / CAMERAS_FILE).write_text(json.dumps({"size": [W, H], "K": [[round(float(x), 2) for x in row] for row in data["K"]], "frames": [
        {"name": v["name"], "eye": [round(float(x), 4) for x in centres[i]], "ahead": [round(float(x), 4) for x in data["viewmats"][i][2][:3]],
         "down": [round(float(x), 4) for x in data["viewmats"][i][1][:3]], **({"blur_px": round(float(v["blur_px"]), 1)} if isinstance(v.get("blur_px"), (int, float)) else {})}
        for i, v in enumerate(views)]}))
    stats = placed["stats"]
    record = {"splats": len(order), "dropped": total + split_n - len(order), "left_out": left, "photos": n, "steps": steps, "seconds": round(time.time() - t0),
              "fit_seconds": round(fitted - t0 - placing_s), "created": time.time(), "centre": [float(x) for x in centre], "radius": radius,
              "gpu_mb": round(torch.cuda.max_memory_allocated() / 2 ** 20),      # the most of the GPU's memory it held: what a machine needs for one like it
              "split": split_n,      # blobs split in two after the settle, where detail was missing (REFILL)
              "small": min(len(order), WALK_SMALL), "size": [W, H], "sources": "capture", "ties": task.get("ties"), "frames": task.get("frames"),
              "splat_only": True, "subject": task.get("subject"), "spell": task.get("spell"), "level": task.get("level"), "blinks": task.get("blinks"),
              "facing": {"one_sided": int((args[5] >= 0).sum()), "far": int(args[6].sum()), "loose": loose}, "view": view_,
              # what it glimpsed beyond its room, the pieces the file tells apart ({n, blobs, share: of all that's drawn,
              # middle, box, eye: where a view of it starts}), and its backdrop (backdrop()'s, or None)
              "pieces": pieces, "back": back,
              # "at": when its frames were placed, and "reused": whether that was for a fit before this one (PLACING_FILE):
              # fits with the same "at" are of the same places, and scored by the same frames. "seconds": what placing took then
              "placed": {**{k: stats.get(k) for k in ("frames", "placed", "points", "off_m_median", "off_m_most", "turned_deg_median", "seconds", "lens", "check")},
                         "found_again": len(stats.get("found_again") or []), "left": placed["left"], "at": placed["made"], "reused": reused}}
    if scores:
        record["quality"] = held_quality(scores)
        log(f"splat: {len(scores)} of its held-back frames drawn at {record['quality']['psnr']} dB (median; {record['quality']['mean']} on average)")
    if smeared:
        record["blur"] = {**how, "smeared": len(smeared), "left_out": sum(1 for i in smeared if not weights[i]),
                          "px_max": round(max(views[i]["blur_px"] for i in smeared), 1)}
    pano = [v for v in views if v["kind"] == "pano"]
    if pano:
        try:
            record["pano"] = panorama(job, task, out_dir / PANO_FILE)
        except Exception as e:      # a backdrop without its far part is still one
            log(f"splat: the panorama failed: {type(e).__name__}: {e}")
    record.update(rock=None, fit_version=FIT_VERSION, walk_version=WALK_VERSION)
    (out_dir / RECORD).write_text(json.dumps(record))
    log(f"splat: {record['splats']} blobs kept of {total}" + (f" and the {split_n} split from them since" if split_n else "")
        + f" ({left['unseen']} seen by under {MIN_VIEWS} frames, {left['faint']} faint, {left['by_camera']} by a camera, "
        f"{left['huge']} huge, {left['specks']} specks in the air), {record['facing']['one_sided']} of them only seen from one side, "
        f"{record['facing']['far']} of its outskirts" + (f", {loose} of those loosely held" if loose else "") + (f", {sum(p['blobs'] for p in pieces)} in {len(pieces)} "
        f"piece{'s' if len(pieces) != 1 else ''} beyond its room ({', '.join(str(p['blobs']) for p in pieces)})" if pieces else "")
        + f"; in {record['seconds']} s")
    return record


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


ROW = [("pos", "<f4", 3), ("scale", "<f4", 3), ("rgba", "u1", 4), ("rot", "u1", 4)]


def write(path: Path, means, scales, quats, colors, opacity, facing=None, far=None, piece=None) -> None:
    """The .splat layout: per blob, position and scale (float32 x 3 each), colour and opacity (uint8 x 4), and rotation
    as a quaternion w, x, y, z mapped to 0-255 (ROW).

    facing: for each blob -1, or the 6-bit code (octa()) of the one side it was ever seen from (sides()). It's kept in
    the lowest bits of the blob's colour, where a viewer that knows nothing of it shows a shade's difference at most:
    opacity's lowest bit says whether the blob has one (so with facing given, every blob's opacity gives that bit up),
    and the two lowest bits of red, green and blue hold the code, its highest two first. A blob with one is at least 7
    of 255 opaque, so that no viewer drops it as invisible (the page's drops those under 5). read_facing() reads it back.

    far: for each blob, whether it's of the walk's outskirts (OUTSKIRTS: far from where any frame was taken, or seen by
    few; LOOSE: or loosely held; and what's beyond its room), in opacity's next bit (so with far given every blob's opacity gives up its two lowest bits, and is at least 8
    of 255). read_far() reads it back.

    piece: for each blob 0, or the number (1 to 63) of the piece of what the walk glimpsed beyond its room that it's of
    (glimpsed()), for the viewer to leave out the pieces its owner hides. Kept where a facing's code would be, by the
    blobs that are far and have no facing: those alone can be of a piece (with piece given, each of them gives up its
    colours' two lowest bits, whether it's of one or not). read_piece() reads it back."""
    import numpy as np
    n = len(means)
    rows = np.zeros(n, dtype=ROW)
    rows["pos"], rows["scale"] = means, scales
    rows["rgba"] = np.clip(np.concatenate([colors, opacity[:, None]], axis=1) * 255, 0, 255).round()
    rows["rot"] = np.clip(quats * 128 + 128, 0, 255).round()
    rgba = rows["rgba"]
    one = np.asarray(facing) >= 0 if facing is not None else np.zeros(n, bool)
    if facing is not None:
        code = np.where(one, np.asarray(facing), 0).astype(np.uint8)
        rgba[:, 3] = np.where(one, np.maximum(rgba[:, 3], 6) | 1, rgba[:, 3] & 0xFE)
        for channel, shift in ((0, 4), (1, 2), (2, 0)):
            rgba[:, channel] = np.where(one, (rgba[:, channel] & 0xFC) | ((code >> shift) & 3), rgba[:, channel])
    if far is not None:
        rgba[:, 3] = (np.maximum(rgba[:, 3], 8) & 0xFC) | one.astype(np.uint8) | (np.asarray(far, bool).astype(np.uint8) << 1)
    if piece is not None and far is not None:
        of, number = np.asarray(far, bool) & ~one, np.clip(np.asarray(piece), 0, 63).astype(np.uint8)
        for channel, shift in ((0, 4), (1, 2), (2, 0)):
            rgba[:, channel] = np.where(of, (rgba[:, channel] & 0xFC) | ((number >> shift) & 3), rgba[:, channel])
    tmp = path.with_suffix(".partial")
    tmp.write_bytes(rows.tobytes())
    tmp.replace(path)


def read_facing(path: Path):
    """Each blob's facing from a .splat written with it (write()): -1, or its side's code."""
    import numpy as np
    rgba = np.fromfile(path, dtype=ROW)["rgba"].astype(np.int64)
    return np.where(rgba[:, 3] & 1, ((rgba[:, 0] & 3) << 4) | ((rgba[:, 1] & 3) << 2) | (rgba[:, 2] & 3), -1)


def read_far(path: Path):
    """Which blobs of a .splat written with far (write()) are of the walk's outskirts."""
    import numpy as np
    return (np.fromfile(path, dtype=ROW)["rgba"][:, 3] & 2) > 0


def read_piece(path: Path):
    """Each blob's piece from a .splat written with them (write()): 0, or its piece's number."""
    import numpy as np
    rgba = np.fromfile(path, dtype=ROW)["rgba"].astype(np.int64)
    return np.where((rgba[:, 3] & 3) == 2, ((rgba[:, 0] & 3) << 4) | ((rgba[:, 1] & 3) << 2) | (rgba[:, 2] & 3), 0)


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
