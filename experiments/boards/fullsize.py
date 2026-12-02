"""What a video at its full size adds over the 1080p copy: the same moments of both, lined up, and how sharp holds are.

    python3 fullsize.py <mirror table.json> <spray table.json> <1080p video> <its pilot folder> <full-size video> <out folder> [--n 40]

The closest lined-up moments of the 1080p copy (its frames.json and chains.json) are taken from both files. Each
full-size frame is lined up from the 1080p frame's homography, made bigger by the two sizes' ratio, and put right by
its holds' spots (lineup.close()). Then, for each wooden hold well inside both frames, how wide its edge against the
panel is, in millimetres on the board: a pixel twice as small is only worth having if edges come out narrower, and a
frame that was blurred or squeezed by its encoding gains nothing from more pixels.

Writes <out>/fullsize.json and pairs of crops to look at, and prints what it found.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import coverage
import layout as layout_mod
import lineup
import photos
import video as video_mod

RAYS = 24           # directions out from a hold's middle along which its edge is looked for
REACH_MM = 110.0    # how far out a ray goes
CONTRAST = 25.0     # grey levels a hold must differ from the panel beside it for its edge to be measured


def frame_at(video: Path, t: float, out: Path) -> np.ndarray | None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "1", str(out)],
                   check=False, timeout=300)
    return cv2.imread(str(out))


def edge_mm(im, H, holds: list[dict], which: list[int]) -> dict[int, float]:
    """For each of these holds, how wide its edge against the panel is, in mm on the board, at the median of the rays
    that cross one: the step in lightness from hold to panel over the steepest slope along the ray."""
    grey = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    out = {}
    for i in which:
        h = holds[i]
        widths = []
        for k in range(RAYS):
            a = 2 * np.pi * k / RAYS
            mm = np.linspace(0.0, REACH_MM, 160)
            pts = lineup.apply(H, np.c_[h["x"] + mm * np.cos(a), h["y"] + mm * np.sin(a)])
            if (pts[:, 0] < 1).any() or (pts[:, 1] < 1).any() or (pts[:, 0] > im.shape[1] - 2).any() or (pts[:, 1] > im.shape[0] - 2).any():
                continue
            px_per_mm = float(np.linalg.norm(pts[-1] - pts[0])) / REACH_MM
            # sampled along the ray at about one a pixel, so that the slope is the picture's own
            n = max(8, int(round(REACH_MM * px_per_mm)))
            mm = np.linspace(0.0, REACH_MM, n)
            pts = lineup.apply(H, np.c_[h["x"] + mm * np.cos(a), h["y"] + mm * np.sin(a)]).astype(np.float32)
            prof = cv2.remap(grey, pts[:, 0].reshape(1, -1), pts[:, 1].reshape(1, -1), cv2.INTER_LINEAR).ravel()
            inner, outer = float(np.median(prof[: max(2, n // 6)])), float(np.median(prof[-max(2, n // 6):]))
            step = inner - outer
            if abs(step) < CONTRAST:
                continue
            slope = float(np.max(-np.sign(step) * np.diff(prof))) * px_per_mm       # grey levels a mm, at its steepest
            if slope > 0:
                widths.append(abs(step) / slope)
        if len(widths) >= RAYS // 4:
            out[i] = float(np.median(widths))
    return out


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and not sys.argv[i - 1].startswith("--")]
    n = int(next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--n"), 40))
    tables = {"mirror": args[0], "spray": args[1]}
    small_video, folder, full_video, out = Path(args[2]), Path(args[3]), Path(args[4]), Path(args[5])
    out.mkdir(parents=True, exist_ok=True)
    layouts = {(name, size): layout_mod.load(Path(t), size) for name, t in tables.items() for size in photos.SIZES}
    frames = [f for f in video_mod.timed(json.loads((folder / "frames.json").read_text()), small_video)["frames"] if f.get("ok") and not lineup.flat(f["H"])]
    tick = video_mod.frame_seconds(small_video)
    if (folder / "chains.json").exists():
        frames += json.loads((folder / "chains.json").read_text())["frames"]

    def closeness(fr: dict) -> float:
        seen, _, mm = coverage.looks(fr, layouts[(fr["layout"], fr["size"])])
        return float(np.median(mm[seen])) if seen.any() else 99.0
    frames.sort(key=closeness)
    picked, last = [], -99.0
    for fr in frames:       # the closest, and no two within two seconds of each other
        if all(abs(fr["t"] - p["t"]) > 2.0 for p in picked):
            picked.append(fr)
        if len(picked) >= n:
            break
    rows = []
    for k, fr in enumerate(picked):
        holds = layouts[(fr["layout"], fr["size"])]
        # the frame it was lined up at, found again among those either side of its time: the one its holds fit best
        tries = []
        for step in (0, 1, -1, 2, -2, 3, -3):
            a = frame_at(small_video, fr["t"] + step * tick, out / "a.jpg")
            ra = lineup.close(a, holds, np.array(fr["H"]), bool(fr.get("dark"))) if a is not None else None
            if ra:
                tries.append((ra["mm_median"] - ra["matched"], step, a, ra))
            if ra and ra["matched"] >= fr["matched"]:
                break
        if not tries:
            continue
        _, step, a, ra = min(tries, key=lambda x: x[0])
        b = frame_at(full_video, fr["t"] + step * tick, out / "b.jpg")
        if b is None:
            continue
        ratio = b.shape[1] / a.shape[1]
        rb = lineup.close(b, holds, np.diag([ratio, ratio, 1.0]) @ ra["H"], bool(fr.get("dark")))
        if not rb:
            rows.append({"t": fr["t"], "ratio": ratio, "full": False})
            continue
        xy = np.array([[h["x"], h["y"]] for h in holds], float)
        pa = lineup.apply(ra["H"], xy)
        well = [i for i, h in enumerate(holds) if h["wood"] and 0.08 * a.shape[1] < pa[i, 0] < 0.92 * a.shape[1] and 0.08 * a.shape[0] < pa[i, 1] < 0.92 * a.shape[0]]
        ea, eb = edge_mm(a, ra["H"], holds, well), edge_mm(b, rb["H"], holds, well)
        both = sorted(set(ea) & set(eb))
        fa = {**fr, "H": ra["H"].tolist()}
        fb = {**fr, "H": rb["H"].tolist(), "wh": [b.shape[1], b.shape[0]], "f": fr["f"] * ratio}
        row = {"t": fr["t"], "ratio": round(ratio, 3), "full": True, "size": [b.shape[1], b.shape[0]], "mm_px_small": round(closeness(fa), 3),
               "mm_px_full": round(closeness(fb), 3), "holds": len(both),
               "edge_small": round(float(np.median([ea[i] for i in both])), 2) if both else None,
               "edge_full": round(float(np.median([eb[i] for i in both])), 2) if both else None}
        rows.append(row)
        print(json.dumps(row), flush=True)
        if both and k < 6:      # a pair of crops of one hold, the 1080p one enlarged to the full-size one's pixels
            i = both[len(both) // 2]
            ca, cb = pa[i], lineup.apply(rb["H"], xy[i:i + 1])[0]
            r = int(lineup.hold_px(ra["H"], a.shape[1], a.shape[0]) * 0.9)
            crop_a = a[max(0, int(ca[1]) - r):int(ca[1]) + r, max(0, int(ca[0]) - r):int(ca[0]) + r]
            rb_ = int(r * ratio)
            crop_b = b[max(0, int(cb[1]) - rb_):int(cb[1]) + rb_, max(0, int(cb[0]) - rb_):int(cb[0]) + rb_]
            if crop_a.size and crop_b.size:
                side = 600
                pair = np.hstack([cv2.resize(crop_a, (side, side), interpolation=cv2.INTER_CUBIC), cv2.resize(crop_b, (side, side), interpolation=cv2.INTER_CUBIC)])
                cv2.imwrite(str(out / f"pair-{k}-{holds[i]['id']}.jpg"), pair, [cv2.IMWRITE_JPEG_QUALITY, 92])
    (out / "fullsize.json").write_text(json.dumps(rows, indent=1))
    got = [r for r in rows if r.get("full") and r.get("edge_small")]
    if got:
        print(f"{len(got)} moments of {len(picked)} lined up at both sizes; the full size is {got[0]['size'][0]} x {got[0]['size'][1]}")
        print(f"  mm a pixel: {np.median([r['mm_px_small'] for r in got]):.2f} at 1080p, {np.median([r['mm_px_full'] for r in got]):.2f} at full size")
        print(f"  a hold's edge, mm on the board: {np.median([r['edge_small'] for r in got]):.1f} at 1080p, {np.median([r['edge_full'] for r in got]):.1f} at full size")
    else:
        print("nothing lined up at both sizes", len(rows), "tried")
