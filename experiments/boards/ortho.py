"""A board seen square on, from a video's lined-up frames: each frame laid flat on the board by its line-up, and the
median of them cell by cell, which a climber passing in front of the board drops out of.

    python3 ortho.py <mirror table.json> <spray table.json> <pilot folder> <out folder> [--layout mirror] [--mm 2] [--frames 60]

The pilot folder has a folder a video (video.py's frames.json and the frames it kept). One picture is made of each
video's frames of the layout asked for, as each video is of one board in one light; `plywood` in a name says the board
is on bare plywood. Then one of all of them: mostly the video's whose picture is sharpest, patched from the rest.

Writes <out>/<video>-<layout>.jpg and .npz (`seen`: frames a cell is the median of; `mm`: the smallest pixel any of
them saw it with), and <out>/<layout>.jpg with <layout>.json (which video each part is from, and the board's mm at
the first cell).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

import coverage
import layout as layout_mod
import lineup
import photos

MARGIN_MM = 150.0       # as mvs.py's: how far past the outermost holds a picture goes
SEEN_LEAST = 3          # frames a cell must be in for its median to be taken
APART_S = 3.0           # frames of one video this far apart at least, so that a climber isn't in the same place in all


def canvas(holds: list[dict], mm: float) -> tuple[float, float, int, int]:
    """(x0, y0, wide, high): the board's mm at the first cell's middle (its top left), and the cells across and down."""
    hx, hy = [h["x"] for h in holds], [h["y"] for h in holds]
    x0, x1, y0, y1 = min(hx) - MARGIN_MM, max(hx) + MARGIN_MM, min(hy) - MARGIN_MM, max(hy) + MARGIN_MM
    return x0 + mm / 2, y1 - mm / 2, int(np.ceil((x1 - x0) / mm)), int(np.ceil((y1 - y0) / mm))


def flat(im, H, x0: float, y0: float, wide: int, high: int, mm: float):
    """A frame laid on the board: the picture, and where it has any, for cells of mm from (x0, y0) across and down."""
    cell = np.array([[mm, 0, x0], [0, -mm, y0], [0, 0, 1.0]])       # a cell (across, down) to the board's mm
    M = np.asarray(H, float) @ cell
    out = cv2.warpPerspective(im, M, (wide, high), flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP)
    inside = cv2.warpPerspective(np.full(im.shape[:2], 255, np.uint8), M, (wide, high), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
    return out, inside


def pixel_mm(H, x0: float, y0: float, wide: int, high: int, mm: float, step: int = 16) -> np.ndarray:
    """How many mm of the board a pixel of a frame is, at each cell (worked out every `step` cells and spread)."""
    cols, rows = np.arange(0, wide + step, step), np.arange(0, high + step, step)
    gx, gy = np.meshgrid(x0 + cols * mm, y0 - rows * mm)
    p = lineup.apply(H, np.c_[gx.ravel(), gy.ravel()])
    q = lineup.apply(H, np.c_[gx.ravel() + 10.0, gy.ravel()])
    r = lineup.apply(H, np.c_[gx.ravel(), gy.ravel() + 10.0])
    a, b = q - p, r - p
    px = np.sqrt(np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])) / 10.0      # pixels a mm, from the area a 10 mm square takes
    small = (1.0 / np.maximum(px, 1e-6)).reshape(gx.shape).astype(np.float32)
    return cv2.resize(small, (len(cols) * step, len(rows) * step), interpolation=cv2.INTER_LINEAR)[:high, :wide]


def pick(frames: list[dict], holds_of, most: int) -> list[dict]:
    """The frames of a video to lay flat: the closest looks first, none within APART_S of one taken, `most` at most."""
    def closeness(fr: dict) -> float:
        seen, _, mm = coverage.looks(fr, holds_of(fr))
        return float(np.median(mm[seen])) if seen.any() else 99.0
    out: list[dict] = []
    for fr in sorted(frames, key=closeness):
        if all(abs(fr["t"] - o["t"]) >= APART_S for o in out):
            out.append(fr)
        if len(out) >= most:
            break
    return out


def one(folder: Path, frames: list[dict], holds: list[dict], mm: float) -> dict | None:
    """One video's picture of a board. {"picture", "seen", "mm"} or None if no cell was in enough frames."""
    x0, y0, wide, high = canvas(holds, mm)
    stack, inside, best = [], [], np.full((high, wide), np.inf, np.float32)
    for fr in frames:
        im = cv2.imread(str(folder / "frames" / fr["file"]))
        if im is None:
            continue
        a, b = flat(im, fr["H"], x0, y0, wide, high, mm)
        stack.append(a)
        inside.append(b)
        best = np.where(b, np.minimum(best, pixel_mm(fr["H"], x0, y0, wide, high, mm)), best)
    if len(stack) < SEEN_LEAST:
        return None
    seen = np.sum(inside, axis=0).astype(np.uint16)
    out = np.zeros((high, wide, 3), np.uint8)
    for r in range(0, high, 128):       # the median a strip at a time, as the whole stack as floats is gigabytes
        part = np.stack([s[r:r + 128] for s in stack]).astype(np.float32)
        part[~np.stack([i[r:r + 128] for i in inside])] = np.nan
        with np.errstate(all="ignore"):
            out[r:r + 128] = np.nan_to_num(np.nanmedian(part, axis=0), nan=0).astype(np.uint8)
    out[seen < SEEN_LEAST] = 0
    if not (seen >= SEEN_LEAST).any():
        return None
    return {"picture": out, "seen": seen, "mm": np.where(seen >= SEEN_LEAST, best, np.inf).astype(np.float32), "sharp": sharpness(out, seen >= SEEN_LEAST)}


def sharpness(picture: np.ndarray, ok: np.ndarray) -> float:
    """How sharp a board's picture came out, where it has any: how much its second differences vary. A camera on a
    tripod gives a sharp median; one that moved gives each hold from many sides at once, smeared, however close it was."""
    grey = cv2.GaussianBlur(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 1.0)
    inner = cv2.erode(ok.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    return float(cv2.Laplacian(grey, cv2.CV_32F)[inner].std()) if inner.any() else 0.0


def together(parts: dict[str, dict]) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """One picture of several videos': the video whose own picture is sharpest, for how much of the board it saw,
    gives every cell it saw, the next fills what that left, and so on: a board is mostly one video's, in one light, and
    patched from the rest. (The video that came closest isn't the one: on the pilot's that was a camera that moved,
    whose median smears every hold.) Returns the picture, which video each cell is from (an index into the names, -1
    for none), and the names."""
    names = list(parts)
    mm = np.stack([parts[n]["mm"] for n in names])
    order = sorted(range(len(names)), key=lambda i: -parts[names[i]]["sharp"] * float(np.isfinite(mm[i]).mean()))
    high, wide = mm.shape[1:]
    out, src = np.zeros((high, wide, 3), np.uint8), np.full((high, wide), -1, np.int16)
    for i in order:
        take = (src < 0) & np.isfinite(mm[i])
        out[take], src[take] = parts[names[i]]["picture"][take], i
    return out, src, names


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and not sys.argv[i - 1].startswith("--")]
    opt = {sys.argv[i][2:]: sys.argv[i + 1] for i, a in enumerate(sys.argv) if a.startswith("--")}
    tables, pilot, out = {"mirror": args[0], "spray": args[1]}, Path(args[2]), Path(args[3])
    layout, mm, most = opt.get("layout", "mirror"), float(opt.get("mm", 2)), int(opt.get("frames", 60))
    out.mkdir(parents=True, exist_ok=True)
    layouts = {(name, size): layout_mod.load(Path(t), size) for name, t in tables.items() for size in photos.SIZES}
    holds = layouts[(layout, "12x12")]
    parts: dict[str, dict] = {}
    for folder in sorted(p for p in pilot.iterdir() if (p / "frames.json").exists()):
        made = sorted(out.glob(f"{folder.name}-{layout}*.npz"))
        if made and "again" not in opt:      # made before: read back, to join them again
            for z in made:
                saved = np.load(z)
                parts[z.stem] = {"picture": cv2.imread(str(z.with_suffix(".jpg"))), "seen": saved["seen"], "mm": saved["mm"],
                                 "sharp": float(saved["sharp"]) if "sharp" in saved.files else sharpness(cv2.imread(str(z.with_suffix(".jpg"))), saved["seen"] >= SEEN_LEAST)}
            continue
        rec = json.loads((folder / "frames.json").read_text())
        frames = [f for f in rec["frames"] if f.get("ok") and f["layout"] == layout and f["size"] != "12x16" and not lineup.flat(f["H"])]
        for plywood in (False, True):
            mine = pick([f for f in frames if bool(f.get("dark")) == plywood], lambda fr: layouts[(fr["layout"], fr["size"])], most)
            got = one(folder, mine, holds, mm) if len(mine) >= SEEN_LEAST else None
            if not got:
                continue
            name = f"{folder.name}-{layout}" + ("-plywood" if plywood else "")
            cv2.imwrite(str(out / f"{name}.jpg"), got["picture"], [cv2.IMWRITE_JPEG_QUALITY, 90])
            np.savez_compressed(out / f"{name}.npz", seen=got["seen"], mm=got["mm"], sharp=got["sharp"])
            parts[name] = got
            ok = got["seen"] >= SEEN_LEAST
            print(f"{name}: {len(mine)} frames, {ok.mean():.0%} of the board, pixels of {np.median(got['mm'][ok]):.1f} mm at the median, sharpness {got['sharp']:.2f}", flush=True)
    painted = {n: p for n, p in parts.items() if not n.endswith("-plywood")}
    if painted:
        pic, src, names = together(painted)
        x0, y0, wide, high = canvas(holds, mm)
        cv2.imwrite(str(out / f"{layout}.jpg"), pic, [cv2.IMWRITE_JPEG_QUALITY, 92])
        (out / f"{layout}.json").write_text(json.dumps({"layout": layout, "mm": mm, "x0": x0, "y0": y0, "videos": {
            n: round(float((src == i).mean()), 4) for i, n in enumerate(names)}, "seen": round(float((src >= 0).mean()), 4)}, indent=1))
        print(f"{layout}: {(src >= 0).mean():.0%} of the board from {sum((src == i).any() for i in range(len(names)))} videos")
