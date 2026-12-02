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


BIGGEST = lineup.BIGGEST
size_of, best_fit = lineup.size_of, lineup.best_fit      # the site's own now (backend/boardlineup.py)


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
