"""A stretch of a video where the camera moves past a board, as a surface: its frames placed by COLMAP and made a dense
cloud by OpenMVS (both in the app's image), laid on the board by the frames' line-ups, and read as heights over the
board's plane.

    python3 mvs.py <mirror table.json> <spray table.json> <video> <pilot folder of that video> <out folder>
                   --start 750.4 --seconds 17.6 [--fps 4] [--level 1] [--threads 16]
    python3 mvs.py <mirror table.json> <spray table.json> <video> <pilot folder of that video>      # the stretches worth it

The line-up alone gives each frame a homography: where the board's plane is in it. That places every hold, but says
nothing of how far a hold stands out of the plane. A camera that moves does: the same holds seen from places apart.
So the frames of a stretch (the pilot folder says where the video's lined-up frames are, video.py and chains.py) go
through what the site meshes rock with, at the frames' full size rather than the quarter the site's dense step takes,
with people and whatever doesn't move with the camera (titles, logos) masked out of them.

COLMAP's model has no scale and no board. Both come from the line-ups: every point of the model seen in lined-up
frames is, by each, somewhere on the board (exactly so only for points in the plane, and the holds' are a little off it
either way), and the similarity that takes the model's points to those places is fitted. Then the panel between holds,
which the layout says where to find, is made flat and zero, and what's left is each hold's height in millimetres.

Writes into <out>: images/, masks/, the COLMAP and OpenMVS files, and
    height.npy   heights over the board in mm, a cell a millimetre (two where a frame's pixels are bigger), NaN where no
                 points fell near; count.npy, how many fell in each cell
    ortho.jpg    the cloud's colours over the same cells
    lay.json     {layout, size, x0, y0 (the board's mm at the first cell), mm (a cell), scale, frames, lined, points, ...}
    look.jpg     the heights lit from one side beside the colours, with the holds' IDs
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial import cKDTree

import layout as layout_mod
import lineup
import photos
import video as video_mod

ROOT = Path(__file__).resolve().parents[2]
IMAGE = os.environ.get("BOARDS_IMAGE", "bouldermesh:gpu")
MVS, MVS_CUDA = "/usr/local/bin/OpenMVS", "/usr/local/bin/OpenMVS-cuda"
# the app's own arguments (backend/pipeline.py MVS24_DENSIFY, MVS24_MESH), at the frames' own size
DENSIFY = ["--estimate-roi", "0", "--crop-to-roi", "0", "--fusion-filter", "1", "--number-views-fuse", "3",
           "--postprocess-dmaps", "7", "--geometric-iters", "1"]
STILL_SD, STILL_EDGE = 5.0, 14.0    # grey levels: a pixel that changes less than this through a stretch, on an edge this strong, doesn't move with the camera
CELL_MM = 1.0           # a cell of the heights, unless a frame's pixels are bigger: then 2 mm (run())
MARGIN_MM = 150.0       # how far past the outermost holds the heights go
PANEL_MM = 120.0        # further than this from every hold's middle is panel
CELL_LEAST = 1          # points in a cell for it to have a height (mended() takes the specks that lets in back out)
SPECK_MM = 6.0          # a cell this far from the median of those round it is a speck
GAP_SHARE = 0.32        # a cell with no height is filled from those round it if this share of them have one
STRETCH_GAP = 1.5       # seconds without a lined-up frame that end a stretch
STRETCH_S = 4.0         # a stretch lasts this long at least,
STRETCH_MM = 250.0      # with the camera moving this far in it,
STRETCH_MOST_S = 30.0   # and this long at most is taken of one


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def take_frames(video: Path, start: float, seconds: float, fps: float, folder: Path) -> list[tuple[float, Path]]:
    """The stretch's frames, fps a second, as (time, file): kept if they're already there."""
    folder.mkdir(parents=True, exist_ok=True)
    if not list(folder.glob("*.jpg")):
        subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video), "-t", f"{seconds:.3f}", "-vf", f"fps={fps}",
                        "-q:v", "2", str(folder / "%04d.jpg")], check=True, timeout=3600)
    tick = video_mod.frame_seconds(video)
    return [(video_mod.sampled_at(i, 1 / fps, start, tick), f) for i, f in enumerate(sorted(folder.glob("*.jpg")))]


def still(files: list[Path], wide: int = 960) -> np.ndarray:
    """What doesn't move with the camera through these frames (a title, a logo, a bar of text laid over the video): a
    bool array the size of a frame, true there. A pixel is that if it hardly changes from frame to frame while it sits
    on an edge, which nothing in a scene the camera moves past does; then grown, to take in the letters' insides."""
    first = cv2.imread(str(files[0]))
    high = int(round(first.shape[0] * wide / first.shape[1]))
    stack = np.stack([cv2.resize(cv2.cvtColor(cv2.imread(str(f)), cv2.COLOR_BGR2GRAY), (wide, high), interpolation=cv2.INTER_AREA).astype(np.float32)
                      for f in files[:: max(1, len(files) // 40)]])
    sd = stack.std(0)
    gx, gy = cv2.Sobel(stack.mean(0), cv2.CV_32F, 1, 0), cv2.Sobel(stack.mean(0), cv2.CV_32F, 0, 1)
    fixed = ((sd < STILL_SD) & (np.hypot(gx, gy) > STILL_EDGE)).astype(np.uint8)
    fixed = cv2.morphologyEx(fixed, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    fixed = cv2.dilate(fixed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    return cv2.resize(fixed, (first.shape[1], first.shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)


def write_masks(files: list[Path], name_for, out: Path) -> float:
    """A mask for each frame, 0 where there are people (the site's own finder, backend/occlusion.py), text laid over
    the video (its backend/textmask.py) or something else that doesn't move with the camera (still()), 255 elsewhere.
    The share masked, over all of them."""
    sys.path.insert(0, str(ROOT / "backend"))
    import occlusion
    import textmask
    out.mkdir(parents=True, exist_ok=True)
    fixed, share = still(files), []
    for f in files:
        dest = out / name_for(f)
        if dest.exists():
            share.append(float((cv2.imread(str(dest), cv2.IMREAD_GRAYSCALE) == 0).mean()))
            continue
        masked = occlusion.person_mask(f, lambda *_: None, grow=0.012) | fixed
        text = textmask.text_mask(f)
        if text is not None:
            masked |= text
        cv2.imwrite(str(dest), np.where(masked, 0, 255).astype(np.uint8))
        share.append(float(masked.mean()))
    return float(np.mean(share))


def docker(run: Path, script: str, threads: int, name: str, gpu: bool = True, hours: float = 6) -> bool:
    """A shell script in the app's image, in the run's folder, as this user; whether it worked."""
    cmd = ["docker", "run", "--rm", "--name", name, "--user", f"{os.getuid()}:{os.getgid()}", "--cpus", str(threads), "--memory", "48g",
           "--memory-swap", "48g", "--pids-limit", "512", "-e", "HOME=/w/home", *(["--device", "nvidia.com/gpu=all"] if gpu else []),
           "-v", f"{run.resolve()}:/w", "-w", "/w", "--entrypoint", "bash", IMAGE, "-c", "mkdir -p /w/home; set -e; " + script]
    try:
        got = subprocess.run(cmd, capture_output=True, text=True, timeout=hours * 3600)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "stop", name], capture_output=True)
        return False
    (run / f"{name}.log").write_text(got.stdout[-20000:] + "\n---\n" + got.stderr[-20000:])
    return got.returncode == 0


def place(run: Path, threads: int, name: str) -> bool:
    """COLMAP on the run's frames, as one camera, each matched with every other; then its photos undistorted and its
    model written as text."""
    if (run / "dense" / "sparse_txt" / "images.txt").exists():
        return True
    script = (
        "rm -rf db.db sparse dense; mkdir -p sparse; "
        "colmap feature_extractor --database_path db.db --image_path images --ImageReader.single_camera 1 --ImageReader.camera_model SIMPLE_RADIAL "
        "--ImageReader.mask_path masks --SiftExtraction.use_gpu 1 --SiftExtraction.max_image_size 3840 --SiftExtraction.max_num_features 10000 > extract.out 2>&1; "
        # every frame with every other: a stretch is a few dozen frames, and the widest angles are between its ends,
        # which the mapper needs to start from on a scene that is nearly all one plane
        "colmap exhaustive_matcher --database_path db.db --SiftMatching.use_gpu 1 > match.out 2>&1; "
        f"colmap mapper --database_path db.db --image_path images --output_path sparse --Mapper.num_threads {threads} "
        "--Mapper.init_min_tri_angle 4 --Mapper.ba_refine_principal_point 0 "
        # the whole model is adjusted when it has grown by a third, not a tenth: a stretch is one short pass of a camera
        "--Mapper.ba_global_images_ratio 1.3 --Mapper.ba_global_points_ratio 1.3 --Mapper.ba_global_max_num_iterations 30 > mapper.out 2>&1; "
        "best=$(for d in sparse/*/; do echo \"$(colmap model_analyzer --path $d 2>&1 | grep -oP 'Registered images: \\K[0-9]+') $d\"; done | sort -rn | head -1 | cut -d' ' -f2); "
        "colmap image_undistorter --image_path images --input_path $best --output_path dense --output_type COLMAP --max_image_size 3840 > undistort.out 2>&1; "
        "mkdir -p dense/sparse_txt; colmap model_converter --input_path dense/sparse --output_path dense/sparse_txt --output_type TXT > convert.out 2>&1")
    return docker(run, script, threads, name) and (run / "dense" / "sparse_txt" / "images.txt").exists()


def densify(run: Path, level: int, threads: int, name: str) -> bool:
    """OpenMVS's dense cloud of the run's undistorted frames, at this many halvings of their size, with its CUDA build
    if that works and its CPU build if not."""
    if (run / "scene_dense.ply").exists():
        return True
    args = (f"scene.mvs -w /w --resolution-level {level} --min-resolution 640 --max-resolution 8192 --mask-path /w/dense/images "
            f"--ignore-mask-label 0 {' '.join(DENSIFY)} --max-threads {threads} --remove-dmaps 1")
    script = (f"{MVS}/InterfaceCOLMAP -i dense -o scene.mvs --image-folder /w/dense/images -w /w > import.out 2>&1; "
              f"({MVS_CUDA}/DensifyPointCloud {args} --cuda-device -1 > dense.out 2>&1 || {MVS}/DensifyPointCloud {args} > dense-cpu.out 2>&1)")
    return docker(run, script, threads, name) and (run / "scene_dense.ply").exists()


# ---------------------------------------------------------------- the model, read

def read_model(folder: Path) -> tuple[dict, dict, dict]:
    """COLMAP's text model: cameras {id: (wide, high, fx, fy, cx, cy)} (undistorted, so pinhole), images {name: {"R",
    "t", "camera", "xy": pixels, "ids": the point each is of, or -1}}, points {id: xyz}."""
    cams, images, points = {}, {}, {}
    for line in (folder / "cameras.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            p = line.split()
            par = [float(x) for x in p[4:]]
            cams[int(p[0])] = (int(p[2]), int(p[3]), par[0], par[1] if p[1] == "PINHOLE" else par[0], *(par[2:4] if p[1] == "PINHOLE" else par[1:3]))
    lines = [x for x in (folder / "images.txt").read_text().splitlines() if not x.startswith("#")]
    for head, obs in zip(lines[0::2], lines[1::2]):
        p = head.split()
        qw, qx, qy, qz = (float(x) for x in p[1:5])
        R = np.array([[1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                      [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                      [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])
        o = np.array(obs.split(), float).reshape(-1, 3) if obs.strip() else np.zeros((0, 3))
        images[p[9]] = {"R": R, "t": np.array([float(x) for x in p[5:8]]), "camera": int(p[8]), "xy": o[:, :2], "ids": o[:, 2].astype(np.int64)}
    for line in (folder / "points3D.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            p = line.split()
            points[int(p[0])] = np.array([float(x) for x in p[1:4]])
    return cams, images, points


def read_ply(path: Path) -> tuple[np.ndarray, np.ndarray | None]:
    """A binary PLY's points, and their colours (RGB) if it has them. OpenMVS's cloud ends each point with lists (the
    views it was seen in, and their weights), so its points aren't all one length: where each starts is walked first."""
    kind = {"float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8", "uchar": "u1", "uint8": "u1", "char": "i1", "int8": "i1", "int": "<i4",
            "int32": "<i4", "uint": "<u4", "uint32": "<u4", "short": "<i2", "int16": "<i2", "ushort": "<u2", "uint16": "<u2"}
    with open(path, "rb") as f:
        fixed, lists, n, at_vertex = [], [], 0, False
        while True:
            line = f.readline().decode("ascii", "replace").strip()
            if line.startswith("element vertex"):
                n, at_vertex = int(line.split()[-1]), True
            elif line.startswith("element"):
                at_vertex = False
            elif line.startswith("property") and at_vertex:
                p = line.split()
                if p[1] == "list":
                    lists.append((np.dtype(kind[p[2]]), np.dtype(kind[p[3]]).itemsize))
                elif lists:
                    raise ValueError(f"{path.name}: a point's plain values after its lists aren't read")
                else:
                    fixed.append((p[2], kind[p[1]]))
            elif line == "end_header":
                break
        dtype = np.dtype(fixed)
        if not lists:
            data = np.frombuffer(f.read(n * dtype.itemsize), dtype=dtype, count=n)
        else:
            raw = f.read()
            buf, starts, off, size = memoryview(raw), np.empty(n, np.int64), 0, dtype.itemsize
            counts = [(c.itemsize, {1: "B", 2: "<H", 4: "<I"}[c.itemsize], item) for c, item in lists]
            import struct
            for i in range(n):
                starts[i] = off
                off += size
                for csize, fmt, item in counts:
                    off += csize + item * (buf[off] if csize == 1 else struct.unpack_from(fmt, buf, off)[0])
            data = np.frombuffer(np.frombuffer(raw, np.uint8)[starts[:, None] + np.arange(size)].tobytes(), dtype=dtype, count=n)
    names = dtype.names
    xyz = np.c_[data["x"], data["y"], data["z"]].astype(np.float64)
    rgb = np.c_[data["red"], data["green"], data["blue"]] if "red" in names else None
    return xyz, rgb


def similarity(P: np.ndarray, Q: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """The scale, rotation and shift that take points P nearest to Q (Umeyama's), in any number of dimensions: Q ~ s R P + t."""
    mp, mq = P.mean(0), Q.mean(0)
    A, B = P - mp, Q - mq
    U, S, Vt = np.linalg.svd(B.T @ A / len(P))
    D = np.eye(P.shape[1])
    D[-1, -1] = np.sign(np.linalg.det(U @ Vt))
    R = U @ D @ Vt
    s = float(np.trace(np.diag(S) @ D) / A.var(0).sum())
    return s, R, mq - s * R @ mp


def board_frame(images: dict, points: dict, H: dict[str, np.ndarray]) -> dict | None:
    """The similarity from COLMAP's model to the board's frame (x to the right, y up, z out of the board, mm), from the
    frames lined up (H by image name, board mm to that image's pixels).

    Returns:
        {"s", "R" (3 x 3), "t": board = s R X + t, "points": how many it was fitted to, "mm": the median distance
        between where the fit puts them on the board and where the line-ups do}, or None if too few points say.
    """
    seen: dict[int, list] = {}
    for name, Hi in H.items():
        im = images.get(name)
        if im is None:
            continue
        ok = im["ids"] >= 0
        on = lineup.apply(np.linalg.inv(Hi), im["xy"][ok])
        for pid, b in zip(im["ids"][ok], on):
            seen.setdefault(int(pid), []).append(b)
    ids = [p for p, v in seen.items() if len(v) >= 3 and p in points]
    if len(ids) < 50:
        return None
    X = np.array([points[p] for p in ids])
    B = np.array([np.median(seen[p], axis=0) for p in ids])
    spread = np.array([np.median(np.linalg.norm(np.array(seen[p]) - np.median(seen[p], axis=0), axis=1)) for p in ids])
    centres = np.array([-im["R"].T @ im["t"] for n, im in images.items() if n in H])
    rng = np.random.default_rng(0)
    i, j = rng.integers(0, len(ids), 4000), rng.integers(0, len(ids), 4000)
    far = np.linalg.norm(X[i] - X[j], axis=1) > 1e-9
    s0 = float(np.median(np.linalg.norm(B[i] - B[j], axis=1)[far] / np.linalg.norm(X[i] - X[j], axis=1)[far]))
    # the board's plane in the model: the plane most points are within 15 mm of
    best, tol = None, 15.0 / s0
    for _ in range(600):
        a, b, c = X[rng.choice(len(X), 3, replace=False)]
        n = np.cross(b - a, c - a)
        if np.linalg.norm(n) < 1e-12:
            continue
        n = n / np.linalg.norm(n)
        inl = np.abs((X - a) @ n) < tol
        if best is None or inl.sum() > best[0]:
            best = (int(inl.sum()), inl)
    inl = best[1]
    X0 = X[inl].mean(0)
    n = np.linalg.svd(X[inl] - X0)[2][-1]
    if (centres.mean(0) - X0) @ n < 0:      # out of the board is towards the cameras
        n = -n
    e1 = np.cross([0.0, 1.0, 0.0], n) if abs(n[1]) < 0.9 else np.cross([1.0, 0.0, 0.0], n)
    e1 = e1 / np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    use = inl & (spread < np.median(spread[inl]) * 2)
    P2 = np.c_[(X - X0) @ e1, (X - X0) @ e2]
    for _ in range(4):      # fitted in the plane, twice over without the points that sit worst
        s, R2, t2 = similarity(P2[use], B[use])
        res = np.linalg.norm((s * (R2 @ P2.T).T + t2) - B, axis=1)
        use = inl & (res < max(8.0, 2.5 * np.median(res[use])))
    if np.linalg.det(R2) < 0:
        return None
    R = np.vstack([R2 @ np.vstack([e1, e2]), n])
    t = np.r_[t2, 0.0] - s * R @ X0      # board = s R (X - X0) + (t2, 0)
    return {"s": s, "R": R, "t": t, "points": int(use.sum()), "mm": float(np.median(res[use])), "scale_first": s0}


def heights(xyz: np.ndarray, rgb: np.ndarray | None, holds: list[dict], mm: float = CELL_MM) -> dict:
    """Points in the board's frame as heights over it: the panel between holds made flat and zero, then each cell's
    median height and mean colour.

    Returns:
        {"height": float32 (rows from the top of the board down), "colour": uint8 BGR, "count", "x0", "y0": the board's
        mm at the first cell's middle (its top left), "tilt": what was taken off (a, b, c of z = a x + b y + c), "panel_mm":
        how far the panel's points are from flat after that, at the median (of those the fit kept), "panel_most": the
        same for four in five of all of them, which is large where the plane itself was laid wrong}.
    """
    hx, hy = np.array([h["x"] for h in holds]), np.array([h["y"] for h in holds])
    x0, x1, y0, y1 = hx.min() - MARGIN_MM, hx.max() + MARGIN_MM, hy.min() - MARGIN_MM, hy.max() + MARGIN_MM
    keep = (xyz[:, 0] >= x0) & (xyz[:, 0] < x1) & (xyz[:, 1] >= y0) & (xyz[:, 1] < y1) & (np.abs(xyz[:, 2]) < 400)
    xyz, rgb = xyz[keep], (rgb[keep] if rgb is not None else None)
    away = cKDTree(np.c_[hx, hy]).query(xyz[:, :2])[0] > PANEL_MM
    inside = (xyz[:, 0] > hx.min()) & (xyz[:, 0] < hx.max()) & (xyz[:, 1] > hy.min()) & (xyz[:, 1] < hy.max())
    panel = away & inside
    tilt = np.zeros(3)
    if panel.sum() > 500:
        A = np.c_[xyz[panel, :2], np.ones(panel.sum())]
        z = xyz[panel, 2]
        ok = np.abs(z - np.median(z)) < 60
        for _ in range(5):
            tilt = np.linalg.lstsq(A[ok], z[ok], rcond=None)[0]
            r = z - A @ tilt
            ok = np.abs(r) < max(3.0, 2.0 * np.median(np.abs(r[ok])))
        panel_mm, panel_most = float(np.median(np.abs(r[ok]))), float(np.percentile(np.abs(r), 80))
    else:
        panel_mm = panel_most = float("nan")
    z = xyz[:, 2] - (np.c_[xyz[:, :2], np.ones(len(xyz))] @ tilt)
    wide, high = int(np.ceil((x1 - x0) / mm)), int(np.ceil((y1 - y0) / mm))
    col = np.clip(((xyz[:, 0] - x0) / mm).astype(np.int64), 0, wide - 1)
    row = np.clip(((y1 - xyz[:, 1]) / mm).astype(np.int64), 0, high - 1)
    cell = row * wide + col
    order = np.lexsort((z, cell))
    cell, z = cell[order], z[order]
    first = np.r_[0, np.nonzero(np.diff(cell))[0] + 1]
    count = np.diff(np.r_[first, len(cell)])
    med = z[first + count // 2]
    H = np.full(wide * high, np.nan, np.float32)
    N = np.zeros(wide * high, np.int32)
    H[cell[first]] = np.where(count >= CELL_LEAST, med, np.nan)
    N[cell[first]] = count
    H = mended(H.reshape(high, wide)).ravel()
    colour = np.zeros((wide * high, 3), np.uint8)
    if rgb is not None:
        sums = np.zeros((wide * high, 3))
        np.add.at(sums, cell, rgb[order][:, ::-1].astype(np.float64))
        colour = (sums / np.maximum(N, 1)[:, None]).astype(np.uint8)
        has = (N > 0).reshape(high, wide).astype(np.float32)      # a cell no point fell in takes the colour of those round it
        for size in (5, 11):
            share = cv2.blur(has, (size, size))
            mean = cv2.blur(colour.reshape(high, wide, 3).astype(np.float32) * has[..., None], (size, size)) / np.maximum(share, 1e-6)[..., None]
            gap = (has == 0) & (share > 0)
            colour = np.where(gap[..., None], mean, colour.reshape(high, wide, 3)).astype(np.uint8).reshape(-1, 3)
            has = np.maximum(has, gap.astype(np.float32))
    return {"height": H.reshape(high, wide), "colour": colour.reshape(high, wide, 3), "count": N.reshape(high, wide),
            "x0": float(x0 + mm / 2), "y0": float(y1 - mm / 2), "mm": mm, "tilt": tilt.tolist(), "panel_mm": panel_mm, "panel_most": panel_most}


def mended(height: np.ndarray) -> np.ndarray:
    """Heights with their specks taken out, their gaps filled and their grain smoothed: a cell further than SPECK_MM
    from the median of those round it (5 x 5) takes that median; a cell with no height takes the mean of those round
    it that have one, if a third do, three times over, so a gap a few cells wide closes from its edges; then every
    cell with nearly all its surroundings takes their median."""
    ok = np.isfinite(height)
    if not ok.any():
        return height
    low = float(np.nanmin(height)) - 1.0
    filled = np.where(ok, height, low).astype(np.float32)     # those with none sort to the bottom
    near = cv2.blur(ok.astype(np.float32), (5, 5)) * 25        # how many of the 25 round a cell have a height
    # the median of the 25 with the empties at the bottom: a little under the median of those with a height, by no
    # more than the few empties allowed below
    med = cv2.medianBlur(filled, 5)
    out = height.copy()
    speck = ok & (near >= 18) & (np.abs(height - med) > SPECK_MM)
    out[speck] = med[speck]
    for _ in range(3):
        ok = np.isfinite(out)
        share = cv2.blur(ok.astype(np.float32), (5, 5))
        mean = cv2.blur(np.where(ok, out, 0).astype(np.float32), (5, 5)) / np.maximum(share, 1e-6)
        gap = ~ok & (share >= GAP_SHARE)
        if not gap.any():
            break
        out[gap] = mean[gap]
    # a point's depth is a few mm out either way, which a cell of one or two points keeps: each cell whose
    # surroundings are nearly all there takes their median, so the heights are good to about three cells across
    ok = np.isfinite(out)
    whole = cv2.blur(ok.astype(np.float32), (5, 5)) >= 0.8
    smooth = cv2.medianBlur(np.where(ok, out, float(np.nanmin(out)) - 1.0).astype(np.float32), 5)
    out[ok & whole] = smooth[ok & whole]
    return out


def lit(height: np.ndarray, top_mm: float = 60.0) -> np.ndarray:
    """Heights as a picture lit from the upper left, with what has no height in dark blue."""
    h = np.nan_to_num(height, nan=0.0)
    gy, gx = np.gradient(cv2.GaussianBlur(h, (0, 0), 1.0))
    shade = np.clip(0.55 + 0.5 * (-gx - gy) / np.sqrt(gx * gx + gy * gy + 1.0) + 0.25 * np.clip(h / top_mm, 0, 1), 0, 1)
    out = cv2.cvtColor((shade * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    out[np.isnan(height)] = (70, 30, 20)
    return out


def look(got: dict, holds: list[dict], path: Path) -> None:
    """The heights lit from one side beside the cloud's colours, the holds' IDs on both: only where anything was seen."""
    seen = np.argwhere(got["count"] > 0)
    if not len(seen):
        return
    (r0, c0), (r1, c1) = seen.min(0), seen.max(0) + 1
    a, b = lit(got["height"])[r0:r1, c0:c1].copy(), got["colour"][r0:r1, c0:c1].copy()
    for h in holds:
        c, r = int((h["x"] - got["x0"]) / got["mm"]) - c0, int((got["y0"] - h["y"]) / got["mm"]) - r0
        if 0 <= r < a.shape[0] and 0 <= c < a.shape[1]:
            for im in (a, b):
                cv2.putText(im, h["id"], (c - 18, r + int(60 / got["mm"])), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 2, cv2.LINE_AA)
    cv2.imwrite(str(path), np.hstack([a, b]), [cv2.IMWRITE_JPEG_QUALITY, 88])


def line_up(run: Path, times: dict[str, float], records: list[dict], layouts: dict) -> tuple[dict[str, np.ndarray], tuple[str, str]]:
    """Each undistorted frame's own line-up, from the nearest in time of the video's lined-up frames (made for the
    cache's 1080p copy: its homography is made bigger by the two sizes' ratio, then put right by the holds' spots)."""
    near = [r for r in records if min(times.values()) - 1.0 <= r["t"] <= max(times.values()) + 1.0]
    if not near:
        return {}, ("", "")
    tally: dict[tuple[str, str], int] = {}
    for r in near:
        tally[(r["layout"], r["size"])] = tally.get((r["layout"], r["size"]), 0) + 1
    layout = max(tally, key=lambda k: sum(n for kk, n in tally.items() if kk[0] == k[0]))[0]
    near = [r for r in near if r["layout"] == layout]
    size = max({r["size"] for r in near}, key=lambda s: sum(r["size"] == s for r in near))
    out = {}
    for name, t in times.items():
        im = cv2.imread(str(run / "dense" / "images" / name))
        if im is None:
            continue
        for r in sorted(near, key=lambda r: abs(r["t"] - t))[:4]:
            k = im.shape[1] / r["wh"][0]
            got = lineup.close(im, layouts[(r["layout"], r["size"])], np.diag([k, k, 1.0]) @ np.array(r["H"]), bool(r.get("dark")))
            if got:
                out[name] = got["H"]
                break
    return out, (layout, size)


def lined(folder: Path, video: Path) -> list[dict]:
    """A video's lined-up frames of real boards, from its pilot folder: video.py's and chains.py's, by time."""
    records = [f for f in video_mod.timed(json.loads((folder / "frames.json").read_text()), video)["frames"] if f.get("ok") and not lineup.flat(f["H"])]
    if (folder / "chains.json").exists():
        records += json.loads((folder / "chains.json").read_text())["frames"]
    return sorted(records, key=lambda r: r["t"])


def stretches(records: list[dict], least_s: float = STRETCH_S, least_mm: float = STRETCH_MM) -> list[dict]:
    """Where in a video the camera moves past a board: runs of lined-up frames of one layout with no gap over
    STRETCH_GAP seconds, that last and in which the camera's place changes by enough to see the holds stand out.
    {"start", "seconds", "layout", "frames", "moved_mm": the camera's travel, without its wildest tenth either way}."""
    runs, cur = [], []
    for r in records:
        if cur and (r["t"] - cur[-1]["t"] > STRETCH_GAP or r["layout"] != cur[-1]["layout"]):
            runs.append(cur)
            cur = []
        cur.append(r)
    if cur:
        runs.append(cur)
    out = []
    for run_ in runs:
        C = np.array([r["C"] for r in run_])
        moved = float(np.linalg.norm(np.percentile(C, 90, axis=0) - np.percentile(C, 10, axis=0))) if len(C) >= 8 else 0.0
        seconds = run_[-1]["t"] - run_[0]["t"]
        if seconds >= least_s and moved >= least_mm:
            out.append({"start": round(run_[0]["t"] - 0.3, 2), "seconds": round(min(seconds + 0.6, STRETCH_MOST_S), 2), "layout": run_[0]["layout"],
                        "frames": len(run_), "moved_mm": round(moved)})
    return out


def run(tables: dict[str, str], video: Path, folder: Path, out: Path, start: float, seconds: float, fps: float = 4.0, level: int = 1,
        threads: int = 16) -> dict | None:
    out.mkdir(parents=True, exist_ok=True)
    name = "boards-mvs-" + out.name.replace("_", "-")
    layouts = {(n, size): layout_mod.load(Path(t), size) for n, t in tables.items() for size in photos.SIZES}
    frames = take_frames(video, start, seconds, fps, out / "images")
    log(f"{len(frames)} frames from {start:.1f} s")
    share = write_masks([f for _, f in frames], lambda f: f.name + ".png", out / "masks")
    log(f"masked {share:.0%} of them (people, text, and what doesn't move with the camera)")
    if not place(out, threads, name + "-place"):
        log("COLMAP placed nothing: see the .out files")
        return None
    cams, images, points = read_model(out / "dense" / "sparse_txt")
    log(f"COLMAP placed {len(images)} of {len(frames)} frames, {len(points)} points")
    undistorted = sorted((out / "dense" / "images").glob("*.jpg"))
    write_masks(undistorted, lambda f: f"{f.stem}.mask.png", out / "dense" / "images")
    if not densify(out, level, threads, name + "-dense"):
        log("OpenMVS made no cloud: see dense.out")
        return None
    records = lined(folder, video)
    times = {f.name: t for t, f in frames if f.name in images}
    H, (layout, size) = line_up(out, times, records, layouts)
    log(f"{len(H)} of {len(times)} placed frames lined up with the {layout} {size}")
    fit = board_frame(images, points, H) if len(H) >= 3 else None
    if not fit:
        log("the model couldn't be laid on the board")
        return None
    log(f"laid on the board from {fit['points']} points, {fit['mm']:.1f} mm from where the line-ups put them at the median; a model unit is {fit['s']:.1f} mm")
    xyz, rgb = read_ply(out / "scene_dense.ply")
    xyz = fit["s"] * (fit["R"] @ xyz.T).T + fit["t"]
    holds = layouts[(layout, "12x16" if size == "12x16" else "12x12")]
    centres = np.array([fit["s"] * fit["R"] @ (-im["R"].T @ im["t"]) + fit["t"] for im in images.values()])
    cam = cams[next(iter(cams))]
    pixel_mm = float(np.median(centres[:, 2])) / cam[2] * 2 ** level      # a pixel of the depth maps, on the board
    got = heights(xyz, rgb, holds, CELL_MM if pixel_mm <= 0.75 else 2.0)
    np.save(out / "height.npy", got["height"])
    np.save(out / "count.npy", np.minimum(got["count"], 255).astype(np.uint8))
    cv2.imwrite(str(out / "ortho.jpg"), got["colour"], [cv2.IMWRITE_JPEG_QUALITY, 92])
    look(got, holds, out / "look.jpg")
    rec = {"video": video.stem, "start": start, "seconds": seconds, "fps": fps, "level": level, "layout": layout, "size": size, "x0": got["x0"], "y0": got["y0"],
           "mm": got["mm"], "scale": fit["s"], "fit_points": fit["points"], "fit_mm": fit["mm"], "frames": len(frames), "placed": len(images), "lined": len(H),
           "points": int(len(xyz)), "cells": int(np.isfinite(got["height"]).sum()), "tilt": got["tilt"], "panel_mm": got["panel_mm"], "panel_most": got["panel_most"],
           "camera_span_mm": np.ptp(centres, axis=0).round(0).tolist(), "camera_mm": np.median(centres, axis=0).round(0).tolist(),
           "wh": list(cam[:2]), "f": cam[2], "pixel_mm": round(pixel_mm, 3)}
    (out / "lay.json").write_text(json.dumps(rec, indent=1))
    log(f"{rec['points']} points, heights for {rec['cells'] * got['mm'] ** 2 / 1e6:.2f} m2 of the board in cells of {got['mm']:g} mm; "
        f"the panel is flat to {got['panel_mm']:.1f} mm at the median")
    return rec


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and not sys.argv[i - 1].startswith("--")]
    opt = {sys.argv[i][2:]: sys.argv[i + 1] for i, a in enumerate(sys.argv) if a.startswith("--")}
    if "start" not in opt:      # only say where the camera moves past a board
        for s_ in stretches(lined(Path(args[3]), Path(args[2]))):
            print(json.dumps(s_))
        sys.exit(0)
    rec = run({"mirror": args[0], "spray": args[1]}, Path(args[2]), Path(args[3]), Path(args[4]), float(opt["start"]), float(opt["seconds"]),
              float(opt.get("fps", 4)), int(opt.get("level", 1)), int(opt.get("threads", 16)))
    sys.exit(0 if rec else 1)
