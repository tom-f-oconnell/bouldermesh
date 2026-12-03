#!/usr/bin/env python3
"""How much more of what's round a mesh its backdrop sees with pans.py's frames: bowl.py's picture made three ways,
from the photos it uses now (thinned to bowl.MAX_PHOTOS), from all it placed, and from those and the new frames, each
with how much of what's round the rock was seen.

    python3 experiments/scenery/pans_bowl.py <mesh dir> <project dir> <work dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "backend"), "/app/backend"]
import bowl  # noqa: E402


def main() -> None:
    mesh, project, work = (Path(x) for x in sys.argv[1:4])
    new = json.loads((work / "pans" / "cameras.json").read_text())
    old = json.loads((mesh / "cameras.json").read_text())
    photos, masks = work / "bowl-photos", work / "bowl-masks"
    for d in (photos, masks):
        d.mkdir(parents=True, exist_ok=True)
    for f in [*(project / "photos").iterdir(), *(work / "pans" / "photos").iterdir()]:
        if not (photos / f.name).exists():
            (photos / f.name).symlink_to(f.resolve())
    for f in [*(project / "masks").glob("*.png"), *(work / "pans" / "masks").glob("*.png")]:
        if not (masks / f.name).exists():
            (masks / f.name).symlink_to(f.resolve())
    out = {}
    for label, cams, most in (("now", old, bowl.MAX_PHOTOS), ("all placed", old, 10 ** 6), ("with new frames", old + new, 10 ** 6)):
        d = work / "bowl" / label.replace(" ", "-")
        d.mkdir(parents=True, exist_ok=True)
        for f in mesh.iterdir():
            if f.name != "cameras.json" and not (d / f.name).exists():
                (d / f.name).symlink_to(f.resolve())
        (d / "cameras.json").write_text(json.dumps(cams))
        bowl.MAX_PHOTOS = most
        (d / "out").mkdir(exist_ok=True)
        rec = bowl.make(d, photos, masks, d / "out", log=lambda s: None)
        out[label] = {"cameras": len(cams), "used": len(rec.get("used", [])), "left_out": len(rec.get("left_out", {})), "seen": rec.get("seen")}
        print(label, out[label], flush=True)
    (work / "bowl" / "summary.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
