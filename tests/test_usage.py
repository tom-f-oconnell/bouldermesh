#!/usr/bin/env python3
"""How much the data folder holds, by what (server.py's measure_usage()), from one walk of it: each file counted once,
under the admin page's part it's in, and the photos and videos counted. Offline.

    python3 tests/test_usage.py
"""
from __future__ import annotations

import os
import pathlib
import shutil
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
put("cache/videos-full/z.mp4", 2000)
put("cache/http-kept/cd/photo.jpg", 11)
put("compute/jobs/j.in.tar", 400)
put("texturetests/runs/r/job.log", 12)
put("cache/relevance.sqlite", 9)
put("cache/throttle/t", 1)
put("meshes/m1/mesh.glb", 50)
put("meshes/m1/tiles/0.bin", 2)
put("snapshots/s.backup", 3)
u = server.measure_usage()
by = {k: v - base.get(k, 0) for k, v in u["by"].items()}
assert by == {"photos": 110, "rejected photos": 20, "videos": 1300, "people masks": 4, "reconstructions' work": 5,
              "meshes": 52, "full-size videos": 2000, "web cache": 7, "kept web photos": 11, "models": 8000, "jobs' inputs": 400,
              "texture tests": 12, "other cache": 10, "other": 9}, by
assert u["total"] == sum(u["by"].values()) and list(u["by"])[:5] == list(server.USAGE_PARTS.values()), u
assert u["counts"]["photos"] == 2 and u["counts"]["rejected photos"] == 1 and u["counts"]["videos"] == 2 and u["counts"]["projects"] == 1, u["counts"]
assert u["system"] is None, "nothing on another disk"
# folders mounted from another disk (the public server's system disk): counted apart, under a cap of their own
real = server.other_disks
server.other_disks = lambda: {"compute/jobs": shutil.disk_usage(tmp), "cache/models": shutil.disk_usage(tmp)}
try:
    u = server.measure_usage()
    assert u["system"]["by"] == {"models": 8000, "jobs' inputs": 400} and u["system"]["total"] == 8400, u["system"]
    assert u["system"]["mounts"] == ["cache/models", "compute/jobs"] and "models" not in {k for k, v in u["by"].items() if v}, u
    assert u["total"] == sum(u["by"].values()) and u["by"]["jobs' inputs"] == 0
    assert not server.full()
    server.settings().update({"storage.system_cap_gb": 8000 / 2**30})
    assert "system disk is out of room" in server.full(), server.full()
    assert server.system_room()["left"] == -400
    told = []
    real_send = server.NOTIFIER.send
    server.NOTIFIER.send = lambda title, message, **kw: told.append(title) or True
    try:
        server.check_system_room(); server.check_system_room()
        assert told == ["BoulderMesh's system disk is out of room"], told
    finally:
        server.NOTIFIER.send = real_send
    server.settings().update({"storage.system_cap_gb": 0.0})
    assert not server.full() and server.system_room() == {}
    assert server.other_floor() == 15 * 2**30, "the system disk's floor: 15 GB unless set"
    server.settings().update({"storage.system_floor_gb": 100000})     # more than the disk has free: areas wait
    assert "GB kept free there" in server.full(), server.full()
    server.settings().update({"storage.system_floor_gb": 15.0})
finally:
    server.other_disks = real
print("ALL USAGE TESTS PASSED")
