#!/usr/bin/env python3
"""Every part of a mesh's videos as frames, placed by chaining from the frames it placed: to see whether the parts it
left out (pans off the rock, the ground, what's round it) can be tied to it, for its scenery (the user's Dec 3, 2026).

Unlike dense.py, frames are taken from the whole of each video (FPS a second), not only between placed frames of one
shot, and placed against the mesh's kept model with its cameras held (backend/incremental.py's add()), each matched
only with its own video's frames near it in time, new or placed, so a pan away from the rock is followed frame to
frame. Their cameras are put in the mesh's own coordinates and written as cameras.json's are, with each frame's angle
off the rock (between where it looks and the rock's middle), for bowl.py and splat.py to use too.

    python3 experiments/scenery/pans.py <mesh dir> <project dir> <work dir> [--fps 2] [--gpu]

Videos are the project's clips/ named by sources.json's upload: URLs. Writes <work dir>/pans/{cameras.json, photos/,
masks/, pans.json}.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "backend"), "/app/backend"]
import bowl  # noqa: E402
import incremental  # noqa: E402
import occlusion  # noqa: E402
import orientation  # noqa: E402
import pipeline  # noqa: E402
import reconstruction  # noqa: E402

NEAR_SECONDS = 6.0      # a new frame is matched with its video's frames within this of it
MOVED = 0.02            # the camera moved between two placed frames: by this share of the scene's radius, or
TURNED_DEG = 2.0        # turned by this much


def similarity(a, b):
    """The scale, rotation and shift taking points a onto b (Umeyama), and how far off they're left (RMS)."""
    ma, mb = a.mean(0), b.mean(0)
    A, B = a - ma, b - mb
    U, S, Vt = np.linalg.svd(B.T @ A / len(a))
    d = np.sign(np.linalg.det(U @ Vt))
    D = np.diag([1, 1, d])
    R = U @ D @ Vt
    s = np.trace(np.diag(S) @ D) / (A ** 2).sum() * len(a)
    t = mb - s * R @ ma
    return s, R, t, float(np.sqrt((((s * (R @ a.T).T + t) - b) ** 2).sum(1).mean()))


def quaternion(R) -> list[float]:
    w = np.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    if w > 1e-6:
        return [float(w), float((R[2, 1] - R[1, 2]) / (4 * w)), float((R[0, 2] - R[2, 0]) / (4 * w)), float((R[1, 0] - R[0, 1]) / (4 * w))]
    x = np.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2
    return [0.0, float(x), float(R[0, 1] / (2 * x)), float(R[0, 2] / (2 * x))]


def off_rock(c: dict, middle) -> float:
    """How far (degrees) a camera looks from the rock's middle."""
    R = bowl.rotation(c["q"]); o = -R.T @ np.asarray(c["t"], float)
    look, to = R[2], middle - o
    return float(np.degrees(np.arccos(np.clip(look @ to / (np.linalg.norm(to) + 1e-12), -1, 1))))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mesh_dir", type=Path)
    ap.add_argument("project", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--gpu", action="store_true")
    a = ap.parse_args()
    out = a.work / "pans"
    (out / "photos").mkdir(parents=True, exist_ok=True)
    (out / "masks").mkdir(exist_ok=True)
    log = lambda s: print(s, flush=True)  # noqa: E731
    cams = {c["name"]: c for c in json.loads((a.mesh_dir / "cameras.json").read_text()) if c.get("lens")}
    files = json.loads((a.project / "sources.json").read_text())["files"]
    middle = bowl.mesh_points(a.mesh_dir).mean(0)
    lens = next(c["lens"] for n, c in cams.items() if n.startswith("vid_"))
    when: dict[str, tuple[str, float]] = {}      # every frame, old and new: (its video, its time)
    for f in files:
        url = f.get("url") or ""
        if url.startswith("upload:") and f.get("t") is not None:
            when[f["file"]] = (url.rsplit("/", 1)[-1], float(f["t"]))
    videos = sorted({v for v, _ in when.values()})
    new: dict[str, tuple[str, float]] = {}
    t0 = time.time()
    for v in videos:
        path = a.project / "clips" / v
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                   capture_output=True, text=True, check=True).stdout.strip())
        have = sorted(t for vv, t in when.values() if vv == v)
        tag = Path(v).stem.replace("_-_", "").replace("_", "")[:10]
        k = 0
        while (t := (k + 0.5) / a.fps) < dur:
            k += 1
            if have and min(abs(t - h) for h in have) < 0.5 / a.fps:
                continue
            name = f"pn_{tag}_{round(t * 1000):07d}.jpg"
            new[name] = (v, t)
        got = {n for n in (out / "photos").glob(f"pn_{tag}_*.jpg")}
        if len(got) < sum(1 for vv, _ in new.values() if vv == v):
            # all of a video's frames in one pass: the frame nearest each time
            tmp = out / f"tmp_{tag}"
            tmp.mkdir(exist_ok=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", f"fps={a.fps},scale={lens['width']}:{lens['height']}",
                            "-q:v", "2", str(tmp / "%06d.jpg")], check=True, timeout=1800)
            for f in sorted(tmp.iterdir()):
                t = (int(f.stem) - 0.5) / a.fps
                name = f"pn_{tag}_{round(t * 1000):07d}.jpg"
                if name in new:
                    f.rename(out / "photos" / name)
                else:
                    f.unlink()
            tmp.rmdir()
    log(f"{len(videos)} videos; {sum(1 for n in when if n in cams)} of their frames placed before; {len(new)} new frames taken "
        f"({round(time.time() - t0)} s)")

    images, masks = a.work / "images", a.work / "masks"
    for d in (images, masks):
        d.mkdir(parents=True, exist_ok=True)
    for f in [*(a.project / "photos").iterdir(), *(out / "photos").iterdir()]:
        if not (images / f.name).exists():
            (images / f.name).symlink_to(f.resolve())
    occlusion.write_masks(out / "photos", out / "masks", lambda f: f"{f.name}.png", log, None, gpu=a.gpu)
    occlusion.release()
    for f in [*(a.project / "masks").glob("*.png"), *(out / "masks").glob("*.png")]:
        if not (masks / f.name).exists():
            (masks / f.name).symlink_to(f.resolve())
    unpacked = a.work / "kept"
    if not (unpacked / "0").exists() and reconstruction.unpack(a.mesh_dir, unpacked) is None:
        raise SystemExit("the mesh kept no reconstruction")
    work = a.work / "colmap"
    work.mkdir(exist_ok=True)
    every = {**when, **new}

    def run(cmd: list[str]) -> None:
        if "matches_importer" in cmd:       # each new frame with its own video's frames near it in time only
            pairs = work / "new-pairs.txt"
            lines = pairs.read_text().splitlines()
            kept = []
            for ln in lines:
                x, y = ln.split()
                if x in every and y in every and every[x][0] == every[y][0] and abs(every[x][1] - every[y][1]) <= NEAR_SECONDS:
                    kept.append(ln)
            log(f"matching {len(kept)} pairs of the {len(lines)} every photo would make")
            pairs.write_text("\n".join(kept) + "\n")
        if not a.gpu:       # the mesh's extraction was on a GPU; here there's none
            cmd = [("0" if i and cmd[i - 1].endswith(".use_gpu") else c) for i, c in enumerate(cmd)]
        pipeline._run(cmd, work, log)
    due = incremental.resolve_due
    incremental.resolve_due = lambda *args, **kw: {**due(*args, **kw), "due": False}
    t1 = time.time()
    record = incremental.add(a.mesh_dir, unpacked, images, masks, work, log, pipeline.COLMAP, run, a.gpu, threads=12)
    seconds = round(time.time() - t1)
    models = sorted((work / "sparse").glob("*/images.bin"))
    if not models:
        raise SystemExit("nothing was placed")
    model = orientation.read_cameras(models[0].parent)
    in_model = {c["name"]: c for c in model}
    both = [n for n in cams if n in in_model]
    A = np.array([-bowl.rotation(in_model[n]["q"]).T @ np.asarray(in_model[n]["t"], float) for n in both])
    B = np.array([-bowl.rotation(cams[n]["q"]).T @ np.asarray(cams[n]["t"], float) for n in both])
    s, R, t, rms = similarity(A, B)
    radius = bowl.shape(bowl.mesh_points(a.mesh_dir), B)["scene"]
    log(f"the model's coordinates to the mesh's by {len(both)} shared cameras: scale {s:.4f}, {rms / radius:.2%} of the scene's radius off")
    placed = []
    for name in sorted(new):
        c = in_model.get(name)
        if not c or not c.get("lens"):
            continue
        Rc = bowl.rotation(c["q"]) @ R.T
        o = s * R @ (-bowl.rotation(c["q"]).T @ np.asarray(c["t"], float)) + t
        cam = {"name": name, "q": quaternion(Rc), "t": (-Rc @ o).tolist(), "seen": c.get("seen"), "lens": c["lens"],
               "video": new[name][0], "t_video": new[name][1]}
        cam["off_rock_deg"] = round(off_rock(cam, middle), 1)
        placed.append(cam)
    (out / "cameras.json").write_text(json.dumps(placed))
    offs_before = [off_rock(c, middle) for n, c in cams.items()]
    offs_new = [c["off_rock_deg"] for c in placed]
    hist = lambda xs: {f"{lo}-{hi}": sum(lo <= x < hi for x in xs) for lo, hi in ((0, 15), (15, 30), (30, 45), (45, 90), (90, 181))}  # noqa: E731
    summary = {"videos": len(videos), "taken": len(new), "placed": len(placed), "seconds": seconds,
               "fit_rms_of_radius": round(rms / radius, 5), "off_rock_before": hist(offs_before), "off_rock_new": hist(offs_new),
               "by_video": {v: [sum(1 for x in new.values() if x[0] == v), sum(1 for c in placed if c["video"] == v)] for v in videos},
               "add": {k: record.get(k) for k in ("kind", "added", "placed", "why", "seconds")}}
    (out / "pans.json").write_text(json.dumps(summary, indent=1))
    print("@@" + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
