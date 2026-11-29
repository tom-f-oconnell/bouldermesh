#!/usr/bin/env python3
"""What a mesh packed again for viewing changes besides (server.mesh_versions()): its files' addresses, when any copy of
it did, but its picture only when the copy that shows did. In-process, with pack records written by hand; offline.

    python3 tests/test_pack_versions.py
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="bouldermesh-versions-"))

import glbpack  # noqa: E402
import server  # noqa: E402
import thumbs  # noqa: E402

server.init_db()
MID = "aaaaaaaaaaaa"
d = server.MESHES / MID
(d / glbpack.DIR).mkdir(parents=True)
(d / "mesh.glb").write_bytes(b"glTF, as far as this goes")
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", MID, "Dish", "mesh.glb", "project:p", 1.0, write=True)


def packed(made: float, **more) -> None:
    (d / glbpack.DIR / "mesh.json").write_text(json.dumps({"version": glbpack.VERSION, "source": glbpack.stamp(d / "mesh.glb"), "made": made,
                                                           "source_faces": 10, "full": {"bytes": 1, "faces": 10}, **more}))


versions = lambda: server.mesh_versions(MID, "full", "mesh.glb")  # noqa: E731
packed(100.5)
first = versions()
st = (d / "mesh.glb").stat()
was = hashlib.sha1(f"full|{st.st_size}.{st.st_mtime_ns}|-|-|-|100.5".encode()).hexdigest()[:12]
assert first == (was, was), "as it's been worked out all along: a deploy changes no mesh's version, and redraws no picture"
assert server.mesh_version(MID, "full", "mesh.glb") == first[0]
packed(200.5, pictured=100.5)       # a copy its picture doesn't show made again
assert versions()[0] != first[0] and versions()[1] == first[1], versions()
packed(300.5)                       # the one it does
assert versions()[0] == versions()[1] != first[1], versions()
(d / glbpack.DIR / "mesh.json").unlink()
assert versions()[0] == versions()[1], "not packed"

# how far packing has got counts, and queues, only meshes whose file is here: an old version's may be in the backup
glbpack.available, packs = (lambda: True), []
server.queue_pack = lambda mid, urgent=False: packs.append(mid)
for mid in ("bbbbbbbbbbbb", "cccccccccccc"):
    (server.MESHES / mid).mkdir()
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, "x", "mesh.glb", "project:p", 1.0, write=True)
(server.MESHES / "bbbbbbbbbbbb" / "mesh.glb").write_bytes(b"glTF")
p = server.pack_progress()
assert sorted(packs) == ["aaaaaaaaaaaa", "bbbbbbbbbbbb"], packs
assert (p["total"], p["left"]) == (2, 2), p

# the picture: not queued while its version is as it was drawn, queued once it isn't
thumbs.available, queued = (lambda: True), []
server.queue_thumb = lambda mid, urgent=False: queued.append(mid)
packed(100.5)
(d / thumbs.DIR).mkdir()
(d / thumbs.DIR / thumbs.LARGE).write_bytes(b"jpeg")
thumbs.save(d, {"key": thumbs.key(versions()[1], d, None), "v": "x", "mode": "full"})
row = lambda: {"id": MID, "filename": "mesh.glb", "texture": "full", "pack": {"full": 1}, "replaced_by": None}  # noqa: E731
assert server.thumb_info(row(), versions()[1]) and not queued
packed(200.5, pictured=100.5)
assert server.thumb_info(row(), versions()[1]) and not queued, "a phone's copy made again: the picture stays"
packed(300.5)
server.thumb_info(row(), versions()[1])
assert queued == [MID], "its preview made again: drawn again"
print("ALL PACK VERSION TESTS PASSED")
