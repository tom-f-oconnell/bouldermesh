"""A video's frames round a hold, laid over each other: for the `fused` variant of holddetail.py.

A mesh is made from at most 150 frames of each video, one picture each. The video has 24 to 60 a second of nearly the
same view, each with its own compression noise, and, where the camera is held in the hand, each sampling the rock a
little apart from the last. For each of a region's video frames whose video is here (ROOT/videos/<id>.*):

  when      the frame is found in its video: at 5 a second and small first, then to the frame, by least difference
  around    the frames within SPAN seconds of it are read at full size
  aligned   each to the placed frame, in a window round the region, by ECC (an affine fit of one to the other, which
            takes brightness changes), started from its neighbour's fit; those that fit badly (a climber in the way,
            a cut) are left out
  laid      each is drawn straight into the region's unbent window at twice its size, through its own fit (one
            resampling), matched in brightness to the placed frame, and the median taken over the frames

Writes ROOT/fused/<mesh>/<region>/<frame>.png (as holddetail.cut_window(..., 2.0) would give) and <frame>.json
{frames, used, moved_px: how far the window slid among those used (median, most), cc}.

    fuse.py <mesh>...
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import holddetail as hd

SPAN = 1.0          # seconds either side of the placed frame
CC_LEAST = 0.90     # ECC's correlation, at least, for a frame to be used
COARSE_FPS, COARSE_W = 5, 160
PAD = 48            # pixels round the window, for the fit


def probe(video: Path) -> tuple[int, int, float]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True).stdout.strip().split(",")
    num, den = out[2].split("/")
    return int(out[0]), int(out[1]), float(num) / float(den)


def read(video: Path, vf: str, w: int, h: int, pix: str, ss: float | None = None, t: float | None = None) -> np.ndarray:
    """Frames of a video through ffmpeg, as an array [n, h, w(, 3)]."""
    cmd = ["ffmpeg", "-loglevel", "error", "-threads", "4"] + (["-ss", f"{ss:.3f}"] if ss is not None else []) + ["-i", str(video)] \
        + (["-t", f"{t:.3f}"] if t is not None else []) + (["-vf", vf] if vf else []) + ["-f", "rawvideo", "-pix_fmt", pix, "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    ch = 3 if pix == "bgr24" else 1
    n = len(raw) // (w * h * ch)
    a = np.frombuffer(raw[:n * w * h * ch], np.uint8)
    return a.reshape(n, h, w, 3) if ch == 3 else a.reshape(n, h, w)


class Video:
    def __init__(self, path: Path):
        self.path = path
        self.w, self.h, self.fps = probe(path)
        self.ch = int(round(self.h * COARSE_W / self.w / 2) * 2)
        self.coarse = read(path, f"fps={COARSE_FPS},scale={COARSE_W}:{self.ch}", COARSE_W, self.ch, "gray").astype(np.float32)

    def when(self, photo: np.ndarray) -> float | None:
        """About when a placed frame was taken, seconds; None if its size isn't the video's."""
        if photo.shape[1] != self.w or photo.shape[0] != self.h:
            return None
        small = cv2.resize(cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY), (COARSE_W, self.ch), interpolation=cv2.INTER_AREA).astype(np.float32)
        d = np.abs(self.coarse - small).mean((1, 2))
        return float(np.argmin(d)) / COARSE_FPS

    def around(self, photo: np.ndarray, t: float) -> tuple[np.ndarray, int, float]:
        """The full frames within SPAN (and a coarse step) of t, which of them the placed frame is, and how unlike it is."""
        t0 = max(0.0, t - SPAN - 1.0 / COARSE_FPS)
        frames = read(self.path, "", self.w, self.h, "bgr24", ss=t0, t=2 * SPAN + 2.0 / COARSE_FPS)
        g = cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY).astype(np.float32)[::4, ::4]
        d = [float(np.abs(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)[::4, ::4] - g).mean()) for f in frames]
        k = int(np.argmin(d))
        lo, hi = max(0, k - int(SPAN * self.fps)), min(len(frames), k + int(SPAN * self.fps) + 1)
        return frames[lo:hi], k - lo, d[k]


def fit(ref: np.ndarray, other: np.ndarray, start: np.ndarray) -> tuple[np.ndarray, float] | None:
    """ECC's affine fit taking ref's pixels to other's, and its correlation."""
    try:
        cc, W = cv2.findTransformECC(ref, other, start.copy(), cv2.MOTION_AFFINE,
                                     (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-6), None, 5)
    except cv2.error:
        return None
    return W, float(cc)


def fuse_one(m: hd.Mesh, reg: dict, cam: dict, photo: np.ndarray, frames: np.ndarray, at: int) -> tuple[np.ndarray, dict]:
    p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
    x0, y0, w, h = hd.window(cam, p, r)
    K = np.array([[cam["fx"], 0, cam["cx"] - 0.5], [0, cam["fy"], cam["cy"] - 0.5], [0, 0, 1]])
    Kn = np.array([[2 * cam["fx"], 0, 2 * (cam["cx"] - 0.5 - x0) + 0.5], [0, 2 * cam["fy"], 2 * (cam["cy"] - 0.5 - y0) + 0.5], [0, 0, 1]])
    m1, m2 = cv2.initUndistortRectifyMap(K, np.array(cam["dist"], float), None, Kn, (2 * w, 2 * h), cv2.CV_32FC1)
    # the window in the frame as taken, padded: the fit is made there
    bx0, by0 = max(0, int(np.floor(m1.min())) - PAD), max(0, int(np.floor(m2.min())) - PAD)
    bx1, by1 = min(photo.shape[1], int(np.ceil(m1.max())) + PAD), min(photo.shape[0], int(np.ceil(m2.max())) + PAD)
    grey = lambda f: cv2.cvtColor(f[by0:by1, bx0:bx1], cv2.COLOR_BGR2GRAY).astype(np.float32)        # noqa: E731
    ref = grey(frames[at])
    eye = np.eye(2, 3, dtype=np.float32)
    fits: dict[int, tuple[np.ndarray, float]] = {at: (eye, 1.0)}
    for order in (range(at + 1, len(frames)), range(at - 1, -1, -1)):
        last = eye
        for k in order:
            got = fit(ref, grey(frames[k]), last)
            if got is None or got[1] < CC_LEAST:
                break           # a cut, or someone in the way: nothing beyond it in time either
            fits[k] = got
            last = got[0]
    base = cv2.remap(frames[at], m1, m2, cv2.INTER_LANCZOS4).astype(np.float32)
    mean0, sd0 = base.mean(), base.std() + 1e-6
    stack, moved = [], []
    u, v = m1 - bx0, m2 - by0
    for k, (W, cc) in sorted(fits.items()):
        xk = W[0, 0] * u + W[0, 1] * v + W[0, 2] + bx0
        yk = W[1, 0] * u + W[1, 1] * v + W[1, 2] + by0
        one = cv2.remap(frames[k], xk.astype(np.float32), yk.astype(np.float32), cv2.INTER_LANCZOS4).astype(np.float32)
        stack.append((one - one.mean()) * (sd0 / (one.std() + 1e-6)) + mean0)
        moved.append(float(np.hypot(W[0, 2] + (W[0, 0] - 1) * u.mean() + W[0, 1] * v.mean(), W[1, 2] + W[1, 0] * u.mean() + (W[1, 1] - 1) * v.mean())))
    out = np.clip(np.median(np.stack(stack), 0), 0, 255).astype(np.uint8)
    return out, {"frames": len(frames), "used": len(stack), "moved_px": [round(float(np.median(moved)), 2), round(float(max(moved)), 2)],
                 "cc": round(float(np.mean([c for _, c in fits.values()])), 4)}


def fuse(mesh_id: str) -> None:
    m = hd.Mesh(mesh_id)
    rec = json.loads((hd.ROOT / "runs" / mesh_id / "regions.json").read_text())
    urls = {x["file"]: x["url"].split("v=")[-1][:11] for x in json.loads((m.dir / "sources.json").read_text())["files"] if x.get("url")}
    cams = {c["name"]: c for c in m.cams}
    wanted: dict[str, list[dict]] = {}
    for reg in rec["regions"]:
        for v in reg["views"]:
            wanted.setdefault(v["name"], []).append(reg)
    videos: dict[str, Video | None] = {}
    for name in sorted(wanted):
        vid = urls.get(name)
        files = sorted((hd.ROOT / "videos").glob(f"{vid}.*")) if vid else []
        if not files:
            continue
        if vid not in videos:
            videos[vid] = Video(files[0])
        video, photo = videos[vid], cv2.imread(str(m.dir / "photos" / name))
        t = video.when(photo)
        if t is None:
            print(name, "isn't the video's size", flush=True)
            continue
        frames, at, unlike = video.around(photo, t)
        if unlike > 6:
            print(name, f"not found in {vid} (nearest frame differs by {unlike:.1f})", flush=True)
            continue
        for reg in wanted[name]:
            out, info = fuse_one(m, reg, cams[name], photo, frames, at)
            d = hd.ROOT / "fused" / mesh_id / reg["id"]
            d.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(d / f"{name}.png"), out)
            (d / f"{name}.json").write_text(json.dumps({**info, "video": vid, "t": round(t, 2), "unlike": round(unlike, 2)}))
            print(mesh_id, reg["id"], name, vid, f"t={t:.1f}s", info, flush=True)


if __name__ == "__main__":
    for mid in sys.argv[1:]:
        fuse(mid)
