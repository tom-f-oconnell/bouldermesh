#!/usr/bin/env python3
"""A mesh made outside the queue, taken in as a project's mesh (devintake.py; server.dev_intake_step(), run_intake(),
run_reconstruct()'s taken): checked against its project, queued, its folder's files become the mesh's, what it lacks
of a mesh's records made from its model, and judged against the mesh before like any other. Offline: nothing is built.

    python3 tests/test_intake.py
"""
from __future__ import annotations

import json
import os
import pathlib
import struct
import sys
import tempfile
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-intake-")
os.environ["DATA_DIR"] = tmp

import devintake  # noqa: E402
import meshinputs  # noqa: E402
import pipeline  # noqa: E402
import reconstruction  # noqa: E402
import server  # noqa: E402


def glb(path: pathlib.Path, n: int = 12, lift: float = 0.3) -> None:
    """A bumpy sheet of n x n vertices: a mesh with relief, as a rock's has."""
    g = np.linspace(0, 1, n, dtype=np.float32)
    x, y = np.meshgrid(g, g)
    P = np.column_stack([x.ravel(), y.ravel(), (lift * np.sin(7 * x) * np.cos(5 * y)).ravel()]).astype(np.float32)
    I = np.array([[j * n + i, j * n + i + 1, (j + 1) * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i]
                  for j in range(n - 1) for i in range(n - 1)], np.uint32).ravel()
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
         "buffers": [{"byteLength": P.nbytes + I.nbytes}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": P.nbytes}, {"buffer": 0, "byteOffset": P.nbytes, "byteLength": I.nbytes}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3", "min": P.min(0).tolist(), "max": P.max(0).tolist()},
                       {"bufferView": 1, "componentType": 5125, "count": int(I.size), "type": "SCALAR"}]}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    bin_ = P.tobytes() + I.tobytes()
    bin_ += b"\0" * (-len(bin_) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + len(bin_)))
        f.write(struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(bin_), b"BIN\0") + bin_)


try:
    server.init_db()
    now = time.time()
    root = server.DEBUG / "intake"
    photos = ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]

    def project(pid: str, mesh: str | None = None, placed: list[str] | None = None) -> None:
        server.q("INSERT INTO projects(id,name,created,status,kind,mesh_id) VALUES(?,?,?,?,?,?)", pid, f"Boulder {pid}", now - 200, "done",
                 "harvest", mesh, write=True)
        d = server.PROJECTS / pid / "photos"
        d.mkdir(parents=True)
        for n in photos:
            (d / n).write_bytes(b"jpg " + n.encode())
        if mesh:
            server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mesh, mesh, "mesh.glb", f"project:{pid}",
                     now - 100, server.MESH_RULES, write=True)
            m = server.MESHES / mesh
            m.mkdir(parents=True)
            glb(m / "mesh.glb")
            (m / "cameras.json").write_text(json.dumps([{"name": n} for n in placed or []]))
            meshinputs.save(m, {"project": pid, "kind": "climb", "unknown": {}, "photos": meshinputs.photo_files(meshinputs.photos_in(d))})

    def intake(id_: str, pid: str, placed: list[str] | None, cameras: bool = True, model: bool = True, whole: bool = True) -> pathlib.Path:
        """An intake as intake.py leaves one: mesh/ first, intake.json last."""
        d = root / id_ / devintake.MESH
        d.mkdir(parents=True)
        glb(d / "mesh.glb", 14)
        (d / "scene_dense_mesh_texture_diffuse00.png").write_bytes(b"png")
        (d / pipeline.PIPELINE_FILE).write_text(json.dumps({"version": pipeline.PIPELINE_VERSION, "colmap": "COLMAP 4.2.1"}))
        if model:
            (d / reconstruction.FILE).write_bytes(b"kept model")
        if cameras and placed is not None:
            (d / "cameras.json").write_text(json.dumps([{"name": n} for n in placed]))
        if whole:
            (root / id_ / devintake.INTAKE).write_text(json.dumps({"title": "Joined offline", "by": "test", "at": now, "project": pid,
                                                                   "note": "two models as one"}))
        return d

    def state(id_: str) -> dict:
        return devintake.status(root, id_) or {}

    def run_all() -> int:
        n = 0
        while (job := server.take_job(False) or server.take_job(True)) is not None:
            server.run_job(job)
            n += 1
        return n

    pipeline.reconstruct = lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing is built for an intake"))
    model_cams: dict[str, list[dict] | None] = {}
    devintake._model_cameras = lambda mesh: model_cams.get(mesh.parent.name)

    # not whole yet (no intake.json): not looked at; an id that isn't one: neither
    project("aaaaaaaaaaaa", "old1", ["a.jpg", "b.jpg"])
    intake("20261209-000001-not-whole", "aaaaaaaaaaaa", photos[:3], whole=False)
    (root / "new-thing").mkdir()
    assert server.dev_intake_step() == 0 and not state("20261209-000001-not-whole")
    print("an intake still being sent is left alone OK")

    # refused, with nothing changed: no such project; a photo its project hasn't; no kept reconstruction; a folder in it
    intake("20261209-000002-no-project", "ffffffffffff", photos[:3])
    intake("20261209-000003-strange-photo", "aaaaaaaaaaaa", ["a.jpg", "zzz.jpg"])
    intake("20261209-000004-no-model", "aaaaaaaaaaaa", photos[:3], model=False)
    (intake("20261209-000005-folder", "aaaaaaaaaaaa", photos[:3]) / "sub").mkdir()
    assert server.dev_intake_step() == 0
    assert state("20261209-000002-no-project")["state"] == "refused" and "no project" in state("20261209-000002-no-project")["error"]
    assert "zzz.jpg" in state("20261209-000003-strange-photo")["error"] and "1 of the 2" in state("20261209-000003-strange-photo")["error"]
    assert reconstruction.FILE in state("20261209-000004-no-model")["error"]
    assert "plain file" in state("20261209-000005-folder")["error"]
    assert server.q("SELECT status, mesh_id FROM projects WHERE id='aaaaaaaaaaaa'", one=True) == {"status": "done", "mesh_id": "old1"}
    assert server.dev_intake_step() == 0, "a refused one isn't looked at again"
    print("intakes that can't be their project's mesh are refused, saying why OK")

    # its project busy: it waits, then is queued once that ends
    good = intake("20261209-000006-joined", "aaaaaaaaaaaa", photos[:3])
    server.q("UPDATE projects SET status='running' WHERE id='aaaaaaaaaaaa'", write=True)
    assert server.dev_intake_step() == 0 and state("20261209-000006-joined")["state"] == "waiting"
    server.q("UPDATE projects SET status='done' WHERE id='aaaaaaaaaaaa'", write=True)
    assert server.dev_intake_step() == 1 and state("20261209-000006-joined")["state"] == "queued"
    assert server.q("SELECT status FROM projects WHERE id='aaaaaaaaaaaa'", one=True)["status"] == "queued"
    assert json.loads(server.q("SELECT job FROM projects WHERE id='aaaaaaaaaaaa'", one=True)["job"]) == \
        {"type": "intake", "pid": "aaaaaaaaaaaa", "intake": "20261209-000006-joined"}, "kept over a restart"
    assert server.dev_intake_step() == 0, "queued once"

    # taken in: it places more than the mesh before, so it replaces it; its files are the mesh's; models.json made
    assert run_all() >= 1
    st = state("20261209-000006-joined")
    new = st["mesh"]
    assert st["state"] == "done" and st["current"] == new and "error" not in st, st
    p = server.q("SELECT status, mesh_id FROM projects WHERE id='aaaaaaaaaaaa'", one=True)
    assert p == {"status": "done", "mesh_id": new}, p
    assert server.q("SELECT replaced_by FROM meshes WHERE id='old1'", one=True)["replaced_by"] == new
    row = server.q("SELECT filename, source, rules FROM meshes WHERE id=?", new, one=True)
    assert row == {"filename": "mesh.glb", "source": "project:aaaaaaaaaaaa", "rules": server.MESH_RULES}, row
    d = server.MESHES / new
    assert (d / "scene_dense_mesh_texture_diffuse00.png").read_bytes() == b"png" and (d / reconstruction.FILE).read_bytes() == b"kept model"
    assert [c["name"] for c in json.loads((d / "cameras.json").read_text())] == photos[:3]
    models = json.loads((d / pipeline.MODELS_FILE).read_text())
    assert models["models"] == [{"name": "0", "photos": photos[:3]}] and models["main"] == "0" and list(models["left"]) == ["d.jpg"], models
    rec = meshinputs.load(d)
    assert rec["taken"] == "20261209-000006-joined" and rec["mesh"] == new and rec["pipeline"]["version"] == pipeline.PIPELINE_VERSION, rec
    assert set(rec["photos"]["files"]) == set(photos)
    assert not good.exists() and (root / "20261209-000006-joined" / devintake.INTAKE).exists(), "its folder goes, its record stays"
    log = server.read_log("aaaaaaaaaaaa")
    assert "a mesh made outside the queue is to be taken in as its mesh: Joined offline (test): two models as one" in log
    assert "taken in: 6 files" in log and f"{pipeline.MODELS_FILE} made from its kept model" in log and "this replaces mesh old1" in log, log
    print("taken in as its project's mesh, replacing the one before OK")

    # one that places fewer photos than the mesh before: kept as an older version, said in its status
    project("bbbbbbbbbbbb", "old2", ["a.jpg", "b.jpg", "c.jpg"])
    intake("20261209-000007-fewer", "bbbbbbbbbbbb", ["a.jpg", "b.jpg"])
    assert server.dev_intake_step() == 1 and run_all() >= 1
    st = state("20261209-000007-fewer")
    assert st["state"] == "done" and st["current"] == "old2" and "older version" in st["error"], st
    assert server.q("SELECT mesh_id FROM projects WHERE id='bbbbbbbbbbbb'", one=True)["mesh_id"] == "old2"
    assert server.q("SELECT replaced_by FROM meshes WHERE id=?", st["mesh"], one=True)["replaced_by"] == "old2"
    print("one that places fewer photos is kept as an older version OK")

    # with no cameras.json: made from its kept model; a project with no mesh yet takes it as its first
    project("cccccccccccc")
    model_cams["20261209-000008-bare"] = [{"name": "a.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 0]}, {"name": "d.jpg", "q": [1, 0, 0, 0], "t": [1, 0, 0]}]
    intake("20261209-000008-bare", "cccccccccccc", None, cameras=False)
    assert server.dev_intake_step() == 1 and run_all() >= 1
    st = state("20261209-000008-bare")
    assert st["state"] == "done" and st["current"] == st["mesh"], st
    d = server.MESHES / st["mesh"]
    assert [c["name"] for c in json.loads((d / "cameras.json").read_text())] == ["a.jpg", "d.jpg"]
    assert "cameras.json, models.json made from its kept model" in server.read_log("cccccccccccc")
    print("cameras.json and models.json are made from its model where it has none OK")

    # a mesh file that doesn't hang together: failed, its project as it was; and a job asked again after it ended does nothing
    project("dddddddddddd", "old4", ["a.jpg"])
    bad = intake("20261209-000009-cut-short", "dddddddddddd", photos[:2])
    (bad / "mesh.glb").write_bytes((bad / "mesh.glb").read_bytes()[:200])
    assert server.dev_intake_step() == 1 and run_all() >= 1
    st = state("20261209-000009-cut-short")
    assert st["state"] == "failed" and "incomplete" in st["error"], st
    assert server.q("SELECT status, mesh_id FROM projects WHERE id='dddddddddddd'", one=True) == {"status": "done", "mesh_id": "old4"}
    server.run_intake({"type": "intake", "pid": "dddddddddddd", "intake": "20261209-000009-cut-short"})
    assert state("20261209-000009-cut-short")["state"] == "failed"
    print("a broken mesh file fails the intake and leaves its project as it was OK")

    got = devintake.listing(root)
    assert [x["id"][-6:] for x in got[:2]] == ["-short", "8-bare"] and got[0]["status"]["state"] == "failed", got[:2]
    assert devintake.read(root, "../x") is None and devintake.read(root, "20261209-000001-not-whole") is None
    print("ALL PASSED")
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
