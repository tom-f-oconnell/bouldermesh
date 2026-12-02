"""Line every picture of a folder up with each layout and size of a board, and say which fits: a line a picture.

    python3 photos.py <mirror table.json> <spray table.json> <folder of pictures> <folder for overlays>
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2

import layout as layout_mod
import lineup

SIZES = ("12x12", "10x12", "12x8", "10x8", "12x16")


EXTRA_LEAST = 0.4       # a bigger board is the one in the picture if this share of the wooden holds it adds have a spot
EXTRA_FEW = 6           # of at least this many of them in the picture: fewer say nothing of it
BIGGEST = "12x16"


def size_of(holds: list[dict], r: dict) -> str:
    """Which size of board a picture lined up with the biggest's layout shows. Every smaller board's holds are on the
    biggest too, so its layout fits a picture of any of them: the size is the smallest that has every part of the
    board (layout.SIZES' crops) whose wooden holds are in the picture and mostly have spots."""
    matched = set(r["match"].values())
    there: dict[str, bool] = {}
    for crop in layout_mod.SIZES[BIGGEST]:
        mine = [i for i, h in enumerate(holds) if h["crop"] == crop and h["wood"] != bool(r.get("dark")) and r["in_view"][i]]
        there[crop] = len(mine) >= EXTRA_FEW and sum(i in matched for i in mine) >= EXTRA_LEAST * len(mine)
    for size in sorted(layout_mod.SIZES, key=lambda s: len(layout_mod.SIZES[s])):
        if all(crop in layout_mod.SIZES[size] for crop, yes in there.items() if yes):
            return size
    return BIGGEST


def best_fit(im, layouts: dict[tuple[str, str], list[dict]]) -> tuple[tuple[str, str] | None, dict]:
    """The layout and size a picture fits best. The picture is lined up with each layout's biggest board, its size told
    from which parts of that have spots (size_of()), and lined up again with that size's own holds, so that the holds
    a smaller board hasn't got aren't asked for. Between layouts, the one whose place for the board stands furthest above
    its next best: the wrong layout's best place is no better than chance (128 against 12, on one frame)."""
    found = lineup.lattices(im) + lineup.lattices(im, dark=True)       # by its wooden holds, and by its plastic ones
    best_key, best = None, {"ok": False, "why": "no layout fits", "spots": 0}
    for name in sorted({k[0] for k in layouts}):
        big = lineup.lineup(im, layouts[(name, BIGGEST)], found, gates=False)
        if not big.get("ok"):
            if not best.get("ok") and big.get("spots", 0) >= best.get("spots", 0):
                best = big
            continue
        key = (name, size_of(layouts[(name, BIGGEST)], big))
        r = lineup.lineup(im, layouts[key], found)
        if r.get("ok") and (not best.get("ok") or r["score"] - r["second"] > best["score"] - best["second"]):
            best_key, best = key, r
        elif not best.get("ok") and r.get("spots", 0) >= best.get("spots", 0):
            best = r
    return best_key, best


if __name__ == "__main__":
    tables = {"mirror": Path(sys.argv[1]), "spray": Path(sys.argv[2])}
    layouts = {(name, size): layout_mod.load(t, size) for name, t in tables.items() for size in SIZES}
    out = Path(sys.argv[4])
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, f in enumerate(sorted(p for p in Path(sys.argv[3]).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))):
        im = cv2.imread(str(f))
        if im is None:
            continue
        t0 = time.time()
        key, r = best_fit(im, layouts)
        row = {"n": i, "file": f.name, "ok": bool(r.get("ok")), "seconds": round(time.time() - t0, 1),
               **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if k in ("why", "spots", "matched", "wood_in_view", "holds_in_view", "mm_median", "mm_90", "score", "second", "share")}}
        print(json.dumps(row), flush=True)
        if r.get("ok"):
            p = lineup.pose(r["H"], im.shape[1], im.shape[0])
            row.update(size=key[1], layout=key[0], wh=[im.shape[1], im.shape[0]], H=r["H"].tolist(), f=p["f"], assumed=p["assumed"], C=p["C"])
            cv2.imwrite(str(out / f"{i:02d}-{f.stem}.jpg"), lineup.overlay(im, layouts[key], r), [cv2.IMWRITE_JPEG_QUALITY, 85])
        rows.append(row)
    # as video.py's frames.json, for coverage.py: each picture a frame of its own
    (out / "frames.json").write_text(json.dumps({"video": Path(sys.argv[3]).name, "photos": True, "frames": rows}))
    print(sum(r["ok"] for r in rows), "of", len(rows), "lined up")
