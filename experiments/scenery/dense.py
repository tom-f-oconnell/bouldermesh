#!/usr/bin/env python3
"""Denser frames for a mesh's scenery, from the shots its placed frames already tie to it.

Between two placed frames of one shot of a video, where the camera moved between them, more frames are taken (FPS a
second) and placed against the mesh's kept model with its cameras held (backend/incremental.py's add(), as a new photo
of the climb would be), each matched only with the frames near it in its video rather than with every photo. Their
cameras are then put in the mesh's own coordinates, by the placed frames the model and the mesh share, and written as
cameras.json's are, with the frames and their people masks beside them: what splat.py needs to fit from them too.

Needs the machines' image (COLMAP, pycolmap, torch), the mesh's kept model and features, its project's photos, masks
and sources.json, and the video:

    python3 experiments/scenery/dense.py <mesh dir> <project dir> <video> <work dir> [--fps 2] [--most 160]

Writes <work dir>/dense/{cameras.json, photos/, masks/, dense.json}.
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

NEAR_SECONDS = 12.0     # a new frame is matched with its video's frames within this of it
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mesh_dir", type=Path)
    ap.add_argument("project", type=Path)
    ap.add_argument("video", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--most", type=int, default=160)
    a = ap.parse_args()
    out = a.work / "dense"
    (out / "photos").mkdir(parents=True, exist_ok=True)
    (out / "masks").mkdir(exist_ok=True)
    log = lambda s: print(s, flush=True)  # noqa: E731
    cams = {c["name"]: c for c in json.loads((a.mesh_dir / "cameras.json").read_text()) if c.get("lens")}
    stem = a.video.stem
    src = [f for f in json.loads((a.project / "sources.json").read_text())["files"] if stem in (f.get("url") or "") and f.get("t") is not None]
    times = {f["file"]: float(f["t"]) for f in src}
    shot = {f["file"]: f.get("shot") for f in src}
    placed = sorted((n for n in times if n in cams), key=times.get)
    centres = {n: -bowl.rotation(cams[n]["q"]).T @ np.asarray(cams[n]["t"], float) for n in placed}
    radius = bowl.shape(bowl.mesh_points(a.mesh_dir), np.array(list(centres.values())))["scene"]

    # the gaps between placed frames of one shot across which the camera moved, and the times of new frames in them
    want: list[tuple[float, str]] = []
    gaps = moving = 0
    for x, y in zip(placed, placed[1:]):
        if shot[x] is None or shot[x] != shot[y] or times[y] - times[x] > 30:
            continue
        gaps += 1
        Ra, Rb = bowl.rotation(cams[x]["q"]), bowl.rotation(cams[y]["q"])
        turned = np.degrees(np.arccos(np.clip((np.trace(Ra @ Rb.T) - 1) / 2, -1, 1)))
        if np.linalg.norm(centres[x] - centres[y]) < MOVED * radius and turned < TURNED_DEG:
            continue
        moving += 1
        n = int((times[y] - times[x]) * a.fps)
        want += [(times[x] + (times[y] - times[x]) * k / (n + 1), x) for k in range(1, n + 1)]
    log(f"{len(placed)} placed frames of this video; {gaps} gaps within a shot, the camera moved across {moving}: {len(want)} new frames wanted")
    if len(want) > a.most:
        want = [want[round(i * (len(want) - 1) / (a.most - 1))] for i in range(a.most)]
    like = next(iter(placed))
    lens = cams[like]["lens"]
    new, near = {}, {}
    for t, after in want:
        name = f"dn_{stem[:8]}_{round(t * 1000):08d}.jpg"
        if not (out / "photos" / name).exists():
            subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(a.video), "-frames:v", "1", "-vf",
                            f"scale={lens['width']}:{lens['height']}", "-q:v", "2", str(out / "photos" / name)], check=True, timeout=120)
        new[name], near[name] = t, after
    log(f"{len(new)} frames taken")

    # everything COLMAP is to see: the project's photos and the new frames, and their masks
    images, masks = a.work / "images", a.work / "masks"
    for d in (images, masks):
        d.mkdir(parents=True, exist_ok=True)
    for f in [*(a.project / "photos").iterdir(), *(out / "photos").iterdir()]:
        if not (images / f.name).exists():
            (images / f.name).symlink_to(f.resolve())
    occlusion.write_masks(out / "photos", out / "masks", lambda f: f"{f.name}.png", log, None, gpu=True)
    occlusion.release()
    for f in [*(a.project / "masks").glob("*.png"), *(out / "masks").glob("*.png")]:
        if not (masks / f.name).exists():
            (masks / f.name).symlink_to(f.resolve())

    unpacked = a.work / "kept"
    if reconstruction.unpack(a.mesh_dir, unpacked) is None:
        raise SystemExit("the mesh kept no reconstruction")
    work = a.work / "colmap"
    work.mkdir(exist_ok=True)
    all_times = {**times, **new}

    def run(cmd: list[str]) -> None:
        if "matches_importer" in cmd:       # each new frame with its video's frames near it in time only
            pairs = work / "new-pairs.txt"
            kept = [ln for ln in pairs.read_text().splitlines()
                    if all(n in all_times for n in ln.split()) and abs(all_times[ln.split()[0]] - all_times[ln.split()[1]]) <= NEAR_SECONDS]
            log(f"matching {len(kept)} pairs of the {len(pairs.read_text().splitlines())} every photo would make")
            pairs.write_text("\n".join(kept) + "\n")
        pipeline._run(cmd, work, log)
    # the gates that send a mesh to be solved again in full are for meshes, not scenery: the placing is used as it is
    due = incremental.resolve_due
    incremental.resolve_due = lambda *args, **kw: {**due(*args, **kw), "due": False}
    t0 = time.time()
    record = incremental.add(a.mesh_dir, unpacked, images, masks, work, log, pipeline.COLMAP, run, True)
    seconds = round(time.time() - t0)
    models = sorted((work / "sparse").glob("*/images.bin"))
    if not models:
        raise SystemExit("nothing was placed")
    model = orientation.read_cameras(models[0].parent)
    in_model = {c["name"]: c for c in model}
    both = [n for n in cams if n in in_model]
    A = np.array([-bowl.rotation(in_model[n]["q"]).T @ np.asarray(in_model[n]["t"], float) for n in both])
    B = np.array([-bowl.rotation(cams[n]["q"]).T @ np.asarray(cams[n]["t"], float) for n in both])
    s, R, t, rms = similarity(A, B)
    log(f"the model's coordinates to the mesh's by {len(both)} shared cameras: scale {s:.4f}, {rms / radius:.2%} of the scene's radius off")
    dense = []
    for name in sorted(new):
        c = in_model.get(name)
        if not c or not c.get("lens"):
            continue
        Rc = bowl.rotation(c["q"]) @ R.T
        o = s * R @ (-bowl.rotation(c["q"]).T @ np.asarray(c["t"], float)) + t
        dense.append({"name": name, "q": quaternion(Rc), "t": (-Rc @ o).tolist(), "seen": c.get("seen"), "lens": c["lens"], "t_video": new[name], "near": near[name]})
    (out / "cameras.json").write_text(json.dumps(dense))
    summary = {"wanted": len(want), "taken": len(new), "placed": len(dense), "seconds": seconds, "fit_rms_of_radius": round(rms / radius, 5),
               "add": {k: record.get(k) for k in ("kind", "added", "placed", "why", "seconds")}}
    (out / "dense.json").write_text(json.dumps(summary, indent=1))
    print("@@" + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
