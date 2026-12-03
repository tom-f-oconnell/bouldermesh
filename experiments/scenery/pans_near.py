#!/usr/bin/env python3
"""pans.py's cameras with "near" (as dense.py's have), for heldout.py --extra: the placed frame of the same video
nearest it in time, so a new frame is used only where that frame is, and none leaks from a held-out stretch.

    python3 experiments/scenery/pans_near.py <mesh dir> <project dir> <work dir>   # writes <work dir>/pans/cameras-near.json
"""
import json
import sys
from pathlib import Path

mesh, project, work = (Path(x) for x in sys.argv[1:4])
placed = {c["name"] for c in json.loads((mesh / "cameras.json").read_text())}
by_video: dict[str, list[tuple[float, str]]] = {}
for f in json.loads((project / "sources.json").read_text())["files"]:
    url = f.get("url") or ""
    if url.startswith("upload:") and f.get("t") is not None and f["file"] in placed:
        by_video.setdefault(url.rsplit("/", 1)[-1], []).append((float(f["t"]), f["file"]))
cams = json.loads((work / "pans" / "cameras.json").read_text())
out = []
for c in cams:
    near = by_video.get(c["video"])
    if near:
        out.append({**c, "near": min(near, key=lambda x: abs(x[0] - c["t_video"]))[1]})
(work / "pans" / "cameras-near.json").write_text(json.dumps(out))
print(f"{len(out)} of {len(cams)} new frames given the placed frame nearest them in time")
