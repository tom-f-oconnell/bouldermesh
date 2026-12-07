#!/usr/bin/env python3
"""How much the data folder holds, by what (server.py's measure_usage()), from one walk of it: each file counted once,
under the admin page's part it's in, and the photos and videos counted. Offline.

    python3 tests/test_usage.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-usage-"))
os.environ["DATA_DIR"] = str(tmp / "data")

import server  # noqa: E402

server.init_db()
base = server.measure_usage()["by"]     # the databases init_db() made: "other"


def put(rel: str, n: int) -> None:
    p = server.DATA / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)


put("projects/p1/photos/a.jpg", 100)
put("projects/p1/photos/sub/b.jpg", 10)
put("projects/p1/rejected/c.jpg", 20)
put("projects/p1/videos/v.mp4", 300)
put("projects/p1/masks/m.png", 4)
put("projects/p1/work/sparse/x.bin", 5)
put("projects/p1/sources.json", 6)     # a project's own files: other
put("cache/videos/y.webm", 1000)
put("cache/http/ab/page", 7)
put("cache/models/clip/w.bin", 8000)
put("cache/relevance.sqlite", 9)
put("cache/throttle/t", 1)
put("meshes/m1/mesh.glb", 50)
put("meshes/m1/tiles/0.bin", 2)
put("snapshots/s.backup", 3)
u = server.measure_usage()
by = {k: v - base.get(k, 0) for k, v in u["by"].items()}
assert by == {"photos": 110, "rejected photos": 20, "videos": 1300, "people masks": 4, "reconstructions' work": 5,
              "meshes": 52, "web cache": 7, "models": 8000, "other cache": 10, "other": 9}, by
assert u["total"] == sum(u["by"].values()) and list(u["by"])[:5] == list(server.USAGE_PARTS.values()), u
assert u["counts"]["photos"] == 2 and u["counts"]["rejected photos"] == 1 and u["counts"]["videos"] == 2 and u["counts"]["projects"] == 1, u["counts"]
print("ALL USAGE TESTS PASSED")
