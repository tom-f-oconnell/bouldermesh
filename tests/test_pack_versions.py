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
tok = server.mesh_tokens(MID)
assert tok["v"] == versions()[0] and tok["tv"] == server.pack_info({"id": MID, "texture": "full", "filename": "mesh.glb"})["tv"], tok
packed(400.5)                       # its copies baked again: both tokens new, as the list's will be once made again
assert server.mesh_tokens(MID)["v"] != tok["v"] and server.mesh_tokens(MID)["tv"] != tok["tv"]
assert server.mesh_tokens("ffffffffffff") is None
packed(300.5)
print("tokens a viewer checks the list's by OK")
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
# a picture is drawn for visitors' eyes only: not queued or drawn for a mesh they can't see, but once they can
(d / "thumb.json").unlink(missing_ok=True)
server._mesh_rows.clear()
drew = []
server.draw_away = lambda mid, query, out, urgent: drew.append(mid)
server._renderer["r"] = type("R", (), {"draw": lambda self, url, out, *a: (_ for _ in ()).throw(RuntimeError("drawn"))})()
server.thumbs_mod.available = lambda: True


def listed(**k):
    queued.clear()
    server.mesh_files_fields({**row(), "source": "project:p", "hidden": None, **k})
    return list(queued)


server.q("UPDATE meshes SET hidden='flat' WHERE id=?", MID, write=True)
assert listed(hidden="flat") == [] and not server.draw_thumb(MID, urgent=True) and not drew and "failed" not in server.thumbs_mod.load(d)
server.q("UPDATE meshes SET hidden=NULL WHERE id=?", MID, write=True)
assert listed() == [MID], "queued as soon as it's shown, not when what's kept of its row is old"
server._mesh_rows.clear()
waits, server.unapproved_meshes = server.unapproved_meshes, lambda: {MID: ("someone", "p1")}
assert listed(awaits_approval=True) == [] and not server.draw_thumb(MID) and not drew
server.unapproved_meshes = waits
assert listed() == [MID] and not server.draw_thumb(MID) and drew == [MID]
print("only meshes visitors see have pictures drawn OK")

# a row kept past MESH_ROW_TTL whose folder hasn't changed is listed as kept, and read again in the background
import time  # noqa: E402

server._mesh_rows.clear()
first = {**row(), "source": "project:p", "hidden": None}
server.mesh_files_fields(first)
key, _, fields = server._mesh_rows[MID]
assert "beta_sets" in fields, "kept with the rest"
server._mesh_rows[MID] = (key, time.time() - server.MESH_ROW_TTL - 1, {**fields, "marked": -1})
old = {**row(), "source": "project:p", "hidden": None}
server.mesh_files_fields(old)
assert old["marked"] == -1, "the kept row, not waited for"
for _ in range(500):
    if server._mesh_rows[MID][2]["marked"] != -1 and not server._rows_due:
        break
    time.sleep(0.01)
assert server._mesh_rows[MID][2]["marked"] == first["marked"] and server._mesh_rows[MID][1] > time.time() - 60, "read again"
again = {**row(), "source": "project:p", "hidden": None}
server.mesh_files_fields(again)
assert again["marked"] == first["marked"] and not server._rows_due
print("rows past their time listed while read again OK")
print("ALL PACK VERSION TESTS PASSED")
