#!/usr/bin/env python3
"""An add that places none of its photos makes nothing (incremental.NothingPlaced, server.unplaced_add()): the mesh
added to stays its project's, what it was tried with becomes what that mesh was made from, so that the same photos
aren't tried again until more come, and a capture that added nothing to another project's mesh fails, saying why.
Offline: the pipeline is stubbed.

    python3 tests/test_unplaced_add.py
"""
from __future__ import annotations

import json
import os
import pathlib
import struct
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-unplaced-")
os.environ["DATA_DIR"] = tmp

import incremental  # noqa: E402
import meshinputs  # noqa: E402
import pipeline  # noqa: E402
import reconstruction  # noqa: E402
import server  # noqa: E402

try:
    server.init_db()
    now = time.time()
    pid, mid = "p" * 12, "m" * 12
    server.q("INSERT INTO projects(id,name,created,status,kind,mesh_id) VALUES(?,?,?,?,?,?)", pid, "P", now - 200, "done", "harvest", mid,
             write=True)
    server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mid, "M", "mesh.glb", f"project:{pid}",
             now - 100, server.MESH_RULES, write=True)
    d, photos = server.MESHES / mid, server.PROJECTS / pid / "photos"
    d.mkdir(parents=True)
    photos.mkdir(parents=True)
    for n in ("a.jpg", "b.jpg", "c.jpg", "d.jpg"):
        (photos / n).write_bytes(n.encode())
    (d / reconstruction.FILE).write_bytes(b"kept")
    (d / reconstruction.FEATURES_FILE).write_bytes(b"features")
    (d / "cameras.json").write_text(json.dumps([{"name": "a.jpg"}, {"name": "b.jpg"}]))
    files = meshinputs.photo_files(meshinputs.photos_in(photos))
    meshinputs.save(d, {"project": pid, "kind": "climb", "unknown": {}, "mesh": mid, "made": now - 100,
                        "photos": {**files, "files": {k: v for k, v in files["files"].items() if k in ("a.jpg", "b.jpg")}},
                        "pipeline": {"version": pipeline.PIPELINE_VERSION}, "limbs": {"v": 1}})
    rec = meshinputs.load(d)
    assert server._new_photos(rec, now - 100) == 2, "c and d are new to it"

    asked: list[dict] = []
    none_placed = {"kind": "add", "to": "kept", "added": 2, "placed": 0, "placed_now": 2, "left": 2, "old_lost": [],
                   "decision": {"due": False, "gate": None, "why": "none due", "measured": {}}, "seconds": {"all": 7.5}}

    def no_new(images, work, out_dir, log, use_gpu=False, internet=False, tracker=None, add_to=None, kept=None, carry=None,
               skip_unplaced=False):
        """As the pipeline does where none of the photos added to a mesh's model is placed."""
        asked.append({"add_to": add_to, "skip": skip_unplaced})
        raise incremental.NothingPlaced(dict(none_placed))
    pipeline.reconstruct = no_new

    # ---- its project's own mesh: it stays, and what it was tried with becomes what it was made from
    assert server.run_reconstruct(pid, internet=True) == mid
    assert asked == [{"add_to": d, "skip": True}], asked
    assert server.q("SELECT status, mesh_id FROM projects WHERE id=?", pid, one=True) == {"status": "done", "mesh_id": mid}
    assert server.q("SELECT COUNT(*) n FROM meshes", one=True)["n"] == 1, "no mesh made"
    log = server.read_log(pid)
    assert "none of the 2 photos added to mesh" in log and "stays as it was" in log and "FAILED" not in log, log
    rec = meshinputs.load(d)
    assert set(rec["photos"]["files"]) == {"a.jpg", "b.jpg", "c.jpg", "d.jpg"} and rec["unplaced"]["photos"] == 2, rec
    assert rec["pipeline"] == {"version": pipeline.PIPELINE_VERSION} and rec["mesh"] == mid and rec["limbs"] == {"v": 1}, "its own kept"
    assert rec["fingerprint"] and rec["fingerprint"] == server.inputs_fingerprint(server.inputs_record(pid)), "as the mesh made would have"
    tries = json.loads((d / incremental.UNPLACED_FILE).read_text())
    assert len(tries) == 1 and tries[0]["photos"] == ["c.jpg", "d.jpg"] and tries[0]["added"] == 2 and tries[0]["project"] == pid, tries
    assert server._new_photos(rec, now - 100) == 0, "the photos tried aren't new to it"
    lines: list[str] = []
    assert server.add_default(pid, server.inputs_record(pid), lines.append) is None, "nothing to add: not tried again"
    summary = server.adds_summary()
    assert summary["unplaced"] == 1 and summary["unplaced_photos"] == 2, summary
    print("its own mesh stays, the photos tried not new to it OK")

    # ---- a photo more: tried again, with those before
    (photos / "e.jpg").write_bytes(b"e")
    assert server._new_photos(meshinputs.load(d), now - 100) == 1
    assert server.add_default(pid, server.inputs_record(pid), lines.append) == mid
    none_placed["added"] = 3
    assert server.run_reconstruct(pid, internet=True) == mid
    tries = json.loads((d / incremental.UNPLACED_FILE).read_text())
    assert [t["photos"] for t in tries] == [["c.jpg", "d.jpg"], ["e.jpg"]] and tries[1]["added"] == 3, tries
    assert server.adds_summary()["unplaced_photos"] == 5
    print("tried again with a photo more OK")

    # ---- an area's rebuild, and meshing on its own, say so rather than that meshing failed
    (photos / "f.jpg").write_bytes(b"f")
    row = {"project_id": pid, "source_id": "s1", "redo_started": 0, "mesh_id": mid, "redo": "add", "was": "done"}
    got = server._rebuild("c1", row, print)
    assert got == {"status": "done", "mesh_id": mid, "changed": 0, "note": server.UNPLACED_NOTE}, got
    print("an area's rebuild OK")

    # ---- a capture taken to add to that mesh, none of whose photos are placed: it fails, saying why
    cap = "q" * 12
    server.q("INSERT INTO projects(id,name,created,status,kind) VALUES(?,?,?,?,?)", cap, "Capture", now, "new", "user", write=True)
    (server.PROJECTS / cap / "photos").mkdir(parents=True)
    for n in ("a.jpg", "b.jpg", "x.jpg"):
        (server.PROJECTS / cap / "photos" / n).write_bytes(n.encode())
    before = (d / meshinputs.FILE).read_text()
    none_placed["added"] = 1
    assert server.run_reconstruct(cap, internet=False, add_to=mid) is None
    assert server.q("SELECT status, mesh_id FROM projects WHERE id=?", cap, one=True) == {"status": "failed", "mesh_id": None}
    assert "none of its 1 photo could be placed with mesh" in server.last_failure(cap), server.last_failure(cap)
    assert (d / meshinputs.FILE).read_text() == before, "the mesh it adds to is another project's: what it was made from stays"
    assert len(json.loads((d / incremental.UNPLACED_FILE).read_text())) == 3
    print("a capture that added nothing fails OK")
    print("ALL UNPLACED ADD TESTS PASSED")
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
