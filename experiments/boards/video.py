"""Line a video's frames up with a board's layout: which frames show the board, as which layout and size, from where.

    python3 video.py <mirror table.json> <spray table.json> <video> <out folder> [--every 2] [--jobs 8]

Frames are taken `every` seconds (further apart in a long video, to at most MOST frames), each lined up from the frame
before it where that holds (lineup.follow(): a tripod's video is the same view throughout) and from nothing otherwise
(photos.best_fit()). Writes <out>/frames.json: {video, seconds, every, timed (2: frames' times are sampled_at()'s; records
made before that have each frame's time a second or so early: timed() puts those right), size, frames: [{t, ok, layout, size, wh, H, f, assumed,
C, matched, wood_in_view, holds_in_view, mm_median, score, second, followed}]}, and a few overlays to look at.
"""
from __future__ import annotations

import json
import multiprocessing
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import layout as layout_mod
import lineup
import photos

MOST = 900          # frames looked at of one video
OVERLAYS = 6        # overlays kept of one video, spread through its lined-up frames
_layouts: dict = {}


def seconds(video: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, timeout=120).stdout.strip()
    return float(out or 0)


def frame_seconds(video: Path) -> float:
    """How long one of the video's own frames lasts."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, timeout=120).stdout.strip().split("/")
    try:
        return float(out[1]) / float(out[0]) if len(out) == 2 else 1 / float(out[0])
    except (ValueError, ZeroDivisionError, IndexError):
        return 1 / 30


def sampled_at(index: int, every: float, start: float = 0.0, frame: float = 1 / 30) -> float:
    """When the index-th frame (from 0) that ffmpeg's fps filter gives is from, taking one every `every` seconds from
    `start`: not the start of its stretch but the last frame before its middle (found by holding sampled frames
    against the video: 0 difference there, 30 grey levels a second either side)."""
    return start + (index + 0.5) * every - frame


def frames(video: Path, folder: Path, every: float) -> list[Path]:
    """The video's frames, one every `every` seconds, as JPEGs at its own size."""
    folder.mkdir(parents=True, exist_ok=True)
    if not any(folder.iterdir()):
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps=1/{every}", "-q:v", "2", str(folder / "%06d.jpg")],
                       check=True, timeout=7200)
    return sorted(folder.glob("*.jpg"))


def _load(tables: dict[str, str]) -> None:
    for name, t in tables.items():
        for size in photos.SIZES:
            _layouts[(name, size)] = layout_mod.load(Path(t), size)


def _run(args: tuple[list[str], int, float, float, dict[str, str]]) -> list[dict]:
    """A stretch of frames in a row, each followed from the one before where that holds."""
    files, first, every, frame, tables = args
    if not _layouts:
        _load(tables)
    out, before, key = [], None, None
    for i, f in enumerate(files):
        im = cv2.imread(f)
        row = {"t": round(sampled_at(first + i, every, 0.0, frame), 3), "file": Path(f).name, "ok": False}
        if im is None:
            out.append(row)
            continue
        r = lineup.follow(im, _layouts[key], before) if before else None
        if r is None:
            key, r = photos.best_fit(im, _layouts)
        if r.get("ok"):
            p = lineup.pose(r["H"], im.shape[1], im.shape[0])
            row.update(ok=True, layout=key[0], size=key[1], wh=[im.shape[1], im.shape[0]], H=np.asarray(r["H"]).tolist(), f=p["f"], assumed=p["assumed"], C=p["C"],
                       matched=r["matched"], wood_in_view=r["wood_in_view"], holds_in_view=r["holds_in_view"],
                       mm_median=round(r["mm_median"], 1), score=round(float(r["score"]), 1), second=round(float(r["second"]), 1),
                       followed=bool(r.get("followed")), dark=bool(r.get("dark")))
            before = r
        else:
            row["why"] = r.get("why")
            before = None
        out.append(row)
    return out


def timed(rec: dict, video: Path) -> dict:
    """A record with its frames' times put right, if it was made when they were taken for the start of each frame's
    stretch (a frame's index times `every`)."""
    if rec.get("timed") != 2:
        frame = frame_seconds(video)
        for i, f in enumerate(rec["frames"]):
            f["t"] = round(sampled_at(i, rec["every"], 0.0, frame), 3)
        rec["timed"] = 2
    return rec


def run(video: Path, out: Path, tables: dict[str, str], every: float = 2.0, jobs: int = 8) -> dict:
    total = seconds(video)
    every = max(every, total / MOST)
    files = [str(f) for f in frames(video, out / "frames", every)]
    n = max(1, min(jobs, len(files) // 20 or 1))
    cut = [round(i * len(files) / n) for i in range(n + 1)]
    frame = frame_seconds(video)
    work = [(files[cut[i]:cut[i + 1]], cut[i], every, frame, tables) for i in range(n)]
    with multiprocessing.Pool(n) as pool:
        rows = [r for part in pool.map(_run, work) for r in part]
    first = cv2.imread(files[0]) if files else None
    rec = {"video": video.name, "seconds": total, "every": every, "timed": 2, "size": [first.shape[1], first.shape[0]] if first is not None else None,
           "frames": rows}
    (out / "frames.json").write_text(json.dumps(rec))
    ok = [r for r in rows if r["ok"]]
    _load(tables)
    for r in ok[::max(1, len(ok) // OVERLAYS)][:OVERLAYS]:
        im = cv2.imread(str(out / "frames" / r["file"]))
        holds = _layouts[(r["layout"], r["size"])]
        res = {"ok": True, "H": np.array(r["H"]), "match": {}}
        cv2.imwrite(str(out / f"overlay-{r['file']}"), lineup.overlay(im, holds, res), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return rec


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opt = {sys.argv[i][2:]: sys.argv[i + 1] for i, a in enumerate(sys.argv) if a.startswith("--")}
    rec = run(Path(args[2]), Path(args[3]), {"mirror": args[0], "spray": args[1]}, float(opt.get("every", 2)), int(opt.get("jobs", 8)))
    ok = [r for r in rec["frames"] if r["ok"]]
    kinds: dict = {}
    for r in ok:
        kinds[(r["layout"], r["size"])] = kinds.get((r["layout"], r["size"]), 0) + 1
    print(f"{rec['video']}: {len(ok)} of {len(rec['frames'])} frames lined up ({rec['seconds']:.0f} s, one every {rec['every']:.1f} s); as {kinds}")
