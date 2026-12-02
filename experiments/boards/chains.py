"""Follow lined-up frames on in time, frame by frame, into the stretches the plain line-up gave up on: where the camera
came closer than a lattice can be placed in, or turned to graze the board.

    python3 chains.py <mirror table.json> <spray table.json> <video> <its pilot folder> [--fps 6] [--jobs 8]

video.py looks at a frame every couple of seconds and lines each up from nothing. Here every lined-up frame next to
one that wasn't is a start: the video's own frames are taken from it onward (or back), FPS a second, and each is lined
up from the one before. How the picture moved between the two is found first (flow(): corners tracked across, and
the homography most of them agree on), which carries the board's place over; then the holds' spots, at the size the
holds now are, put it right (lineup.close()). A frame the spots can't put right is carried by the picture's movement
alone for CARRY_MOST frames, uncounted, and the chain ends if none after it can be put right.

Writes <folder>/chains.json: as video.py's frames.json, every frame one that was followed in and put right by its
holds' spots, with `seed` (the frame it was followed from) and `steps` (how many frames on).
"""
from __future__ import annotations

import json
import multiprocessing
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

import layout as layout_mod
import lineup
import photos
import video as video_mod

FPS = 6.0           # frames a second a chain looks at
WINDOW = 4.0        # seconds of frames taken from the video at a time
CHAIN_MOST = 24.0   # seconds a chain goes on from its start at most
CARRY_MOST = 4      # frames in a row carried by the picture's movement alone before a chain ends
FLOW_WIDE = 960     # the width the picture's movement is found at
FLOW_LEAST = 25     # corners that must agree on it
_layouts: dict = {}


def window(video: Path, start: float, seconds: float, fps: float, folder: Path, frame: float = 1 / 30) -> list[tuple[float, Path]]:
    """The video's frames from `start` for `seconds`, fps a second, as (time, file): each when it's really from
    (video.sampled_at())."""
    for old in folder.glob("*.jpg"):
        old.unlink()
    subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", str(video), "-t", f"{seconds:.3f}", "-vf", f"fps={fps}",
                    "-q:v", "3", str(folder / "%04d.jpg")], check=False, timeout=600)
    return [(video_mod.sampled_at(i, 1 / fps, max(0.0, start), frame), f) for i, f in enumerate(sorted(folder.glob("*.jpg")))]


def flow(before, after, H) -> np.ndarray | None:
    """How the picture moved from one frame to the next, as a homography in the frames' own pixels, from corners on the
    board (the part of the frame H puts holds in) tracked across. None if too few agree."""
    high, wide = before.shape[:2]
    k = FLOW_WIDE / wide
    a = cv2.cvtColor(cv2.resize(before, (FLOW_WIDE, int(round(high * k)))), cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(cv2.resize(after, (FLOW_WIDE, int(round(high * k)))), cv2.COLOR_BGR2GRAY)
    corners = cv2.goodFeaturesToTrack(a, 800, 0.01, 7)
    if corners is None or len(corners) < FLOW_LEAST:
        return None
    moved, found, _ = cv2.calcOpticalFlowPyrLK(a, b, corners, None, winSize=(25, 25), maxLevel=4)
    back, found2, _ = cv2.calcOpticalFlowPyrLK(b, a, moved, None, winSize=(25, 25), maxLevel=4)
    good = (found.ravel() == 1) & (found2.ravel() == 1) & (np.linalg.norm((back - corners).reshape(-1, 2), axis=1) < 1.5)
    if good.sum() < FLOW_LEAST:
        return None
    Hs, inl = cv2.findHomography(corners[good], moved[good], cv2.RANSAC, 2.5)
    if Hs is None or inl.sum() < FLOW_LEAST or inl.sum() < 0.35 * good.sum():
        return None
    S = np.diag([k, k, 1.0])
    return np.linalg.inv(S) @ Hs @ S


def chain(args: tuple) -> list[dict]:
    """One chain: from a lined-up frame onward (direction 1) or back (-1), until `until` or it can't be followed."""
    video, folder, seed, direction, until, fps, tables, frame = args
    if not _layouts:
        for name, t in tables.items():
            for size in photos.SIZES:
                _layouts[(name, size)] = layout_mod.load(Path(t), size)
    holds = _layouts[(seed["layout"], seed["size"])]
    before = cv2.imread(str(Path(folder) / "frames" / seed["file"]))
    if before is None:
        return []
    H, f, dark = np.array(seed["H"]), (None if seed.get("assumed") else seed["f"]), bool(seed.get("dark"))
    out, carried, steps = [], 0, 0
    span = min(CHAIN_MOST, abs(until - seed["t"]))
    with tempfile.TemporaryDirectory(prefix="chain-", dir=str(Path(folder))) as tmp:
        done = 0.0
        while done < span - 1e-6 and carried <= CARRY_MOST:
            take = min(WINDOW, span - done)
            if direction > 0:       # from just after the start's own frame, or up to just before it
                frames = window(Path(video), seed["t"] + frame + done, take, fps, Path(tmp), frame)
            else:
                frames = window(Path(video), seed["t"] - done - take, take, fps, Path(tmp), frame)[::-1]
            if not frames:
                break
            for t, path in frames:
                im = cv2.imread(str(path))
                if im is None or im.shape != before.shape:
                    carried = CARRY_MOST + 1
                    break
                move = flow(before, im, H)
                if move is None:
                    carried = CARRY_MOST + 1
                    break
                steps += 1
                carriedH = move @ H
                r = lineup.close(im, holds, carriedH, dark)
                if r:
                    H, carried = r["H"], 0
                    p = lineup.pose(H, im.shape[1], im.shape[0], f)
                    out.append({"t": round(float(t), 3), "file": f"{seed['file']}{'+' if direction > 0 else '-'}{steps}", "ok": True, "layout": seed["layout"],
                                "size": seed["size"], "wh": [im.shape[1], im.shape[0]], "H": H.tolist(), "f": p["f"], "assumed": p["assumed"], "C": p["C"],
                                "matched": r["matched"], "wood_in_view": r["wood_in_view"], "holds_in_view": r["holds_in_view"],
                                "mm_median": round(r["mm_median"], 1), "dark": dark, "seed": seed["file"], "steps": steps * direction})
                else:
                    H, carried = carriedH, carried + 1
                    if carried > CARRY_MOST:
                        break
                before = im
            done += take
    return out


def starts(rec: dict) -> list[tuple[dict, int, float]]:
    """Where chains start: each lined-up frame (a real board's) beside one that wasn't, with which way to go and how far:
    to the next lined-up frame that way, or the video's end."""
    frames = rec["frames"]
    good = [bool(f.get("ok")) and not lineup.flat(f["H"]) for f in frames]
    out = []
    for i, f in enumerate(frames):
        if not good[i]:
            continue
        for direction in (1, -1):
            j = i + direction
            if 0 <= j < len(frames) and not good[j]:
                while 0 <= j < len(frames) and not good[j]:
                    j += direction
                until = frames[j]["t"] if 0 <= j < len(frames) else (rec["seconds"] if direction > 0 else 0.0)
                out.append((f, direction, until))
    return out


def run(video: Path, folder: Path, tables: dict[str, str], fps: float = FPS, jobs: int = 8) -> dict:
    rec = video_mod.timed(json.loads((folder / "frames.json").read_text()), video)
    frame = video_mod.frame_seconds(video)
    work = [(str(video), str(folder), f, d, until, fps, tables, frame) for f, d, until in starts(rec)]
    with multiprocessing.Pool(max(1, min(jobs, len(work) or 1))) as pool:
        got = [fr for part in pool.map(chain, work, chunksize=1) for fr in part]
    out = {"video": rec["video"], "followed": True, "fps": fps, "chains": len(work), "frames": got}
    (folder / "chains.json").write_text(json.dumps(out))
    return out


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and not sys.argv[i - 1].startswith("--")]
    opt = {sys.argv[i][2:]: sys.argv[i + 1] for i, a in enumerate(sys.argv) if a.startswith("--")}
    out = run(Path(args[2]), Path(args[3]), {"mirror": args[0], "spray": args[1]}, float(opt.get("fps", FPS)), int(opt.get("jobs", 8)))
    print(f"{out['video']}: {out['chains']} chains, {len(out['frames'])} frames followed in and put right by their holds")
