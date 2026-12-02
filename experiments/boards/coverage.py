"""From which directions, and how closely, each hold shape of a board was seen in lined-up pictures and frames.

    python3 coverage.py <mirror table.json> <spray table.json> <out folder> <frames.json>... [--skip file,file]

--skip leaves out pictures by their file names: the makers' own drawings of a layout line up as photos do, and aren't any.

A hold seen in a lined-up frame is seen from a known direction: the camera's place (lineup.pose()) against the hold's
own, turned back by how the hold is turned on the board, and mirrored for a shape's mirror image. So every hold of a
shape, on every board and layout it's on, in every gym, adds to one record of that shape. Directions are counted in
25 bins: square on (within 20 degrees of straight out of the board), and three rings further round (20 to 40, 40 to 60,
60 to 80 degrees) of eight sectors each, sector 0 being from the hold's own right as it faces N, 2 from above it. For
each bin the closest look is kept, as millimetres of the hold a pixel (the camera's distance over its focal length).

Not known here: whether something stood in front of a hold (a climber, another hold), so what's counted as seen is an
upper bound; and a frame whose focal length had to be assumed (a board seen nearly square on) has its distance, and so
its millimetres a pixel, only roughly.

Writes coverage.json, coverage.png (a row a shape, a column a bin) and prints a summary.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

import layout as layout_mod
import lineup
import photos

RINGS = (20.0, 40.0, 60.0, 80.0)        # degrees from straight out of the board
SECTORS = 8
BINS = 1 + (len(RINGS) - 1) * SECTORS
LEVELS = (4.0, 2.0, 1.0, 0.5)           # millimetres a pixel: how close a look is
EDGE = 0.02                             # a hold this near the picture's edge (a share of its size) isn't counted


def bin_of(theta: np.ndarray, phi: np.ndarray) -> np.ndarray:
    """Each direction's bin (-1 beyond the last ring): 0 square on, then 1 + 8 * (ring - 1) + sector."""
    ring = np.searchsorted(np.array(RINGS), theta, side="right")
    sector = np.floor(((phi % 360) + 180 / SECTORS) / (360 / SECTORS)).astype(int) % SECTORS
    return np.where(ring == 0, 0, np.where(ring >= len(RINGS), -1, 1 + (ring - 1) * SECTORS + sector))


def looks(frame: dict, holds: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For a lined-up frame: which holds are in it, the bin each is seen from (in its shape's own frame), and the
    millimetres a pixel."""
    xy = np.array([[h["x"], h["y"]] for h in holds], float)
    turn = np.array([h["turn"] for h in holds])
    mirrored = np.array([h["mirrored"] for h in holds])
    wide, high = frame["wh"]
    proj = lineup.apply(np.array(frame["H"]), xy)
    inside = (proj[:, 0] > EDGE * wide) & (proj[:, 0] < (1 - EDGE) * wide) & (proj[:, 1] > EDGE * high) & (proj[:, 1] < (1 - EDGE) * high)
    d = np.array(frame["C"])[None, :] - np.c_[xy, np.zeros(len(xy))]
    dist = np.linalg.norm(d, axis=1)
    theta = np.degrees(np.arccos(np.clip(d[:, 2] / dist, -1, 1)))
    phi = np.degrees(np.arctan2(d[:, 1], d[:, 0])) + turn      # the hold turned clockwise by `turn`: the direction, the other way
    phi = np.where(mirrored, 180 - phi, phi)
    return inside & (d[:, 2] > 0), bin_of(theta, phi), dist / frame["f"]


def gather(records: list[dict], layouts: dict) -> dict:
    """Every shape's closest look from each bin, over all the frames: {shape: {"best": [mm a pixel or None] * BINS,
    "sources": [how many videos or photos looked from each bin], "holds": how many holds of it the 12 x 12 has}}."""
    shapes: dict[str, dict] = {}
    for rec in records:
        for fr in rec["frames"]:
            if not fr.get("ok") or lineup.flat(fr["H"]):      # not a board, but a picture of one on a screen
                continue
            holds = layouts[(fr["layout"], fr["size"])]
            seen, bins, mm = looks(fr, holds)
            src = f"{rec['video']}/{fr['file']}" if rec.get("photos") else rec["video"]
            for i in np.nonzero(seen & (bins >= 0))[0]:
                s = shapes.setdefault(holds[i]["shape"], {"best": [None] * BINS, "by": [set() for _ in range(BINS)]})
                b = int(bins[i])
                if s["best"][b] is None or mm[i] < s["best"][b]:
                    s["best"][b] = float(mm[i])
                s["by"][b].add(src)
    return {k: {"best": v["best"], "sources": [len(x) for x in v["by"]]} for k, v in shapes.items()}


def picture(shapes: dict, all_shapes: list[str], path: Path) -> None:
    """A row a shape, a column a bin: the darker the blue, the closer the closest look; grey where there was none."""
    cell, left, top = 22, 70, 46
    img = np.full((top + cell * len(all_shapes) + 34, left + cell * BINS + 10, 3), 255, np.uint8)
    blues = {4.0: (245, 225, 200), 2.0: (235, 190, 140), 1.0: (215, 140, 70), 0.5: (150, 70, 20)}      # BGR, pale to dark
    for b in range(BINS):
        label = "on" if b == 0 else f"{(b - 1) % SECTORS}"
        cv2.putText(img, label, (left + b * cell + 4, top - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (60, 60, 60), 1, cv2.LINE_AA)
    for r, name in enumerate(RINGS[1:]):
        x = left + (1 + r * SECTORS) * cell
        cv2.putText(img, f"{RINGS[r]:.0f}-{name:.0f} deg round", (x, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (60, 60, 60), 1, cv2.LINE_AA)
        cv2.line(img, (x - 1, 20), (x - 1, img.shape[0] - 10), (120, 120, 120), 1)
    y = top + cell * len(all_shapes) + 22
    cv2.putText(img, "closest look, mm a pixel:", (6, y), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (30, 30, 30), 1, cv2.LINE_AA)
    x = 180
    for label, colour in (("none", (225, 225, 225)), ("over 4", (250, 240, 230)), ("4", blues[4.0]), ("2", blues[2.0]), ("1", blues[1.0]), ("0.5", blues[0.5])):
        cv2.rectangle(img, (x, y - 13), (x + 16, y + 3), colour, -1)
        cv2.putText(img, label, (x + 20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (30, 30, 30), 1, cv2.LINE_AA)
        x += 34 + 8 * len(label)
    for row, shape in enumerate(all_shapes):
        y = top + row * cell
        cv2.putText(img, shape, (6, y + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (30, 30, 30), 1, cv2.LINE_AA)
        best = (shapes.get(shape) or {}).get("best") or [None] * BINS
        for b in range(BINS):
            colour = (225, 225, 225)
            if best[b] is not None:
                colour = (250, 240, 230)
                for level in LEVELS:
                    if best[b] <= level:
                        colour = blues[level]
            cv2.rectangle(img, (left + b * cell + 1, y + 1), (left + (b + 1) * cell - 1, y + cell - 1), colour, -1)
    cv2.imwrite(str(path), img)


if __name__ == "__main__":
    tables = {"mirror": Path(sys.argv[1]), "spray": Path(sys.argv[2])}
    layouts = {(name, size): layout_mod.load(t, size) for name, t in tables.items() for size in photos.SIZES}
    out = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    skip = set(next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--skip"), "").split(","))
    files = [a for i, a in enumerate(sys.argv[4:], 4) if a != "--skip" and sys.argv[i - 1] != "--skip"]
    records = [json.loads(Path(f).read_text()) for f in files]
    for rec in records:
        rec["frames"] = [f for f in rec["frames"] if f.get("file") not in skip]
    shapes = gather(records, layouts)
    board = layouts[("mirror", "12x12")]
    all_shapes = sorted({h["shape"] for h in board}, key=lambda s: (not s[:1].isdigit(), int("".join(c for c in s if c.isdigit()) or 0), s))
    (out / "coverage.json").write_text(json.dumps({"bins": BINS, "rings": RINGS, "sectors": SECTORS, "shapes": shapes}, indent=0))
    picture(shapes, all_shapes, out / "coverage.png")
    frames = sum(len(r["frames"]) for r in records)
    ok = sum(1 for r in records for f in r["frames"] if f.get("ok") and not lineup.flat(f["H"]))
    print(f"{ok} of {frames} frames and pictures lined up, from {len(records)} videos and folders")
    print(f"the 12 x 12 has {len(all_shapes)} shapes; a row below is how many of each shape's {BINS} directions were looked from, at a closeness or closer")
    for level in LEVELS + (None,):
        n = [sum(1 for b in (shapes.get(s) or {"best": []})["best"] if b is not None and (level is None or b <= level)) for s in all_shapes]
        label = f"{level:g} mm a pixel or closer" if level else "at any distance"
        print(f"  {label:28} median {int(np.median(n)):2d}, fewest {min(n):2d}, most {max(n):2d}; shapes with none: {sum(1 for x in n if x == 0)}; with 9 or more: {sum(1 for x in n if x >= 9)}")
