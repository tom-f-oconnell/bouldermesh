#!/usr/bin/env python3
"""Texture tests (server.queue_texture_test() and remote_job.py --task texturetest): a test set and a build of
TextureMesh sent to the one machine picked, in the image named for machines without a GPU; what comes back kept as the
run's summary (time, peak memory, each stage's end); a TextureMesh that fails; ending its machine when asked; a test
from a mesh, its scene made on the machine and kept as a set on the system disk, then used while the mesh is as it
was; the admin page's state and the requests it refuses. In-process: the machine is a stub that runs remote_job.py's task here,
and TextureMesh is a stand-in script sent as the build.

    python3 tests/test_texture_tests.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-texturetests-"))
os.environ["DATA_DIR"] = str(tmp)

import pullwork  # noqa: E402
import remote_job  # noqa: E402
import server  # noqa: E402

server.init_db()

FAKE_TEXTUREMESH = f'''#!{sys.executable}
import os, sys
args = sys.argv[1:]
print("11:20:12 [App     ] OpenMVS x64 v9.9.9 (stand-in)")
print("11:20:12 [App     ] Command line: TextureMesh " + " ".join(args))
print("libs: " + ("sent" if "openmvs/lib" in os.environ.get("LD_LIBRARY_PATH", "") else "none"))
for i in range(1, 4):
    print(f"Initialized views {{i}} ({{i * 33.3:.1f}}%, 1s)", flush=True)
print("Initialized views 3 (100%, 1s)")
print("11:20:15 [ScnTextr] Assigning the best view to each face completed: 10 faces, 2 patches (1s)")
if os.environ.get("FAIL_TEXTUREMESH"):
    sys.exit(3)
open("textured.glb", "wb").write(b"glTF")
open("textured0.png", "wb").write(b"png")
print("11:20:16 [App     ] Texture mesh completed (4s)")
'''


def make_set(name: str) -> pathlib.Path:
    d = tmp / "texturetests" / "sets" / name
    (d / "dense" / "images").mkdir(parents=True)
    (d / "scene_dense.mvs").write_bytes(b"mvs")
    (d / "scene_dense_mesh.ply").write_bytes(b"ply")
    (d / "dense" / "images" / "a.jpg").write_bytes(b"jpg")
    (d / "set.json").write_text(json.dumps({"scene": "scene_dense.mvs", "mesh": "scene_dense_mesh.ply", "faces": 10,
                                            "args": ["--export-type", "glb", "--max-threads", "6"], "note": "a test"}))
    return d


def make_build(name: str) -> pathlib.Path:
    d = tmp / "texturetests" / "builds" / name
    (d / "bin").mkdir(parents=True)
    (d / "lib").mkdir()
    (d / "bin" / "TextureMesh").write_text(FAKE_TEXTUREMESH)
    (d / "build.json").write_text(json.dumps({"note": "develop"}))
    return d


class StubMachines:
    """The machines that connect here, with one machine that runs each job here at once."""

    def __init__(self, board: pullwork.Board):
        self.board, self.calls = board, []
        self.q, self.reserve = board.q, board.reserve

    def state(self) -> dict:
        return {"jobs": []}

    def task(self, kind, files, args, label, log, **kw):
        self.calls.append({"kind": kind, "files": sorted(files), "args": args, "label": label, **kw})
        job = pathlib.Path(tempfile.mkdtemp(prefix="job-", dir=tmp))
        for name, src in files.items():
            if pathlib.Path(src).is_dir():
                shutil.copytree(src, job / name)
            else:
                (job / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, job / name)
        (job / "task.json").write_text(json.dumps(args))
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = remote_job.texturetest_task(job, lambda line: print(line, flush=True))
        assert code == 0, printed.getvalue()
        self.printed = printed.getvalue()
        result = json.loads(next(ln for ln in self.printed.splitlines() if ln.startswith("@@result "))[9:])
        back = pathlib.Path(tempfile.mkdtemp(prefix="back-", dir=tmp))
        shutil.move(str(job / "out"), str(back / "out"))
        shutil.rmtree(job)
        return result, back


board = pullwork.Board(tmp / "compute" / "machines.sqlite", tmp / "compute" / "jobs", lambda: "img:abc", None)
stub = StubMachines(board)
server.MACHINES = server._executor = stub
server.OWN_IMAGE = "ghcr.io/me/bouldermesh:abc123"
ended: list = []
server.end_fleet_machine = lambda mid: (ended.append(mid), f"ended {mid}")[1]
ec2 = board.add("EC2 r6i.4xlarge")
make_set("crack")
make_build("develop")


def wait_for(d: pathlib.Path) -> dict:
    for _ in range(200):
        if (d / "summary.json").exists():
            return json.loads((d / "summary.json").read_text())
        time.sleep(0.05)
    raise AssertionError(f"{d.name} didn't end: {(d / 'job.log').read_text() if (d / 'job.log').exists() else ''}")


# --- the image's TextureMesh: none here, so the machine says so (the slim image has none) ---------------------------
real = remote_job.pipeline._mvs
remote_job.pipeline._mvs = lambda name: None
summ = wait_for(server.queue_texture_test({"set": "crack", "machine": ec2["id"]}))
remote_job.pipeline._mvs = real
assert "no TextureMesh here" in summ["failed"], summ
shutil.rmtree(tmp / "texturetests" / "runs")
stub.calls.clear()
print("no TextureMesh OK")

# --- a build sent with the test: its log, stages, time and memory back, on the machine picked, in the server's image ---
d = server.queue_texture_test({"set": "crack", "machine": ec2["id"], "build": "develop", "threads": 12,
                               "args": "--patch-packing-heuristic 100 --max-threads 2", "keep": True, "end_after": True})
summ = wait_for(d)
call = stub.calls[-1]
assert call["kind"] == "texturetest" and call["on"] == ec2["id"] and call["cpu_image"] == "ghcr.io/me/bouldermesh:abc123", call
assert call["files"] == ["openmvs", "scene"] and call["label"] == f"texture test: {d.name}", call
assert call["same"] == {"rules": server.TEXTEST_SCRIPT, "fingerprint": d.name}, "kept over a restart, for this run"
assert call["args"]["args"] == ["--export-type", "glb", "--max-threads", "6", "--patch-packing-heuristic", "100", "--max-threads", "2"]
assert "--max-threads 12 --verbosity 3" in stub.printed and stub.printed.count("--max-threads") == 2, "its own thread count alone"
assert "libs: sent" in stub.printed, "the build's own libraries"
assert not summ.get("failed") and summ["code"] == 0 and summ["threads"] == 12 and summ["build"] == "sent", summ
assert summ["version"].endswith("OpenMVS x64 v9.9.9 (stand-in)"), summ
lines = [s[1] for s in summ["stages"]]
assert any("Initialized views 3 (100%" in ln for ln in lines) and any("Assigning the best view" in ln for ln in lines), lines
assert not any("33.3%" in ln for ln in lines), "progress short of a stage's end isn't a stage"
log = (d / "out" / "texture.log").read_text()
assert "Initialized views 1 (33.3%" in log and log.splitlines()[0].split()[0].replace(".", "").isdigit(), log
assert (d / "out" / "textured.glb").read_bytes() == b"glTF" and (d / "out" / "textured0.png").exists(), "kept, as asked"
assert ended == [ec2["id"]] and "ended " + ec2["id"] in (d / "job.log").read_text(), "its machine ended after it"
print("a build sent OK")

# --- TextureMesh failing: kept as failed, with its log ---------------------------------------------------------------
os.environ["FAIL_TEXTUREMESH"] = "1"
d = server.queue_texture_test({"set": "crack", "machine": ec2["id"], "build": "develop"})
summ = wait_for(d)
del os.environ["FAIL_TEXTUREMESH"]
assert summ["failed"] == "TextureMesh ended with 3" and (d / "out" / "texture.log").exists(), summ
assert not (d / "out" / "textured.glb").exists() and len(ended) == 1, "not kept, and its machine left running"
print("a failing TextureMesh OK")

# --- from a mesh: its scene made on the machine (textureagain.prepare(), a stand-in here), kept as a set ---------------
import textureagain  # noqa: E402
MID = "abcdef123456"
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", MID, "The Crack", "mesh.glb", "project:p1", 1.0, write=True)
(server.MESHES / MID).mkdir(parents=True)
(server.MESHES / MID / "mesh.glb").write_bytes(b"glTF mesh")
(tmp / "photo.jpg").write_bytes(b"jpg")
server.texture_again_files = lambda mid, pid: {"mesh/mesh.glb": server.MESHES / mid / "mesh.glb", "photos/a.jpg": tmp / "photo.jpg"}
server.need_back = lambda pids, why: None
server.TEXTEST_SYSTEM_SETS = tmp / "system-sets"
server.TEXTEST_SYSTEM_SETS.mkdir()
prepared = []


def fake_prepare(mesh_dir, photos, masks, work, log, use_gpu=False, progress=None):
    prepared.append(sorted(p.name for p in photos.iterdir()))
    (work / "dense" / "images").mkdir(parents=True)
    (work / "scene.mvs").write_bytes(b"mvs")
    (work / "mesh.ply").write_bytes(b"ply")
    (work / "dense" / "images" / "a.jpg").write_bytes(b"undistorted")
    (work / "texture-views.txt").write_text("a.jpg\n")
    (work / "kept").mkdir()
    return textureagain.Prepared("scene.mvs", "mesh.ply", ["--export-type", "glb", "--views-file", "texture-views.txt",
                                                           "--max-threads", "8", "--verbosity", "3"], [], None)


textureagain.prepare = fake_prepare
d = server.queue_texture_test({"mesh": f"https://boulderme.sh/m/{MID}", "cache": True, "machine": ec2["id"], "build": "develop",
                               "args": "--patch-packing-heuristic 300"})
summ = wait_for(d)
assert not summ.get("failed") and prepared == [["a.jpg"]], (summ, (d / "job.log").read_text())
call = stub.calls[-1]
assert call["files"] == ["mesh/mesh.glb", "openmvs", "photos/a.jpg"] and call["args"]["from_mesh"] and call["args"]["cache"], call
assert "TextureMesh scene.mvs -m mesh.ply" in stub.printed and "--views-file texture-views.txt" in stub.printed, stub.printed
assert "--patch-packing-heuristic 300" in stub.printed and stub.printed.count("--max-threads") == 2, "the test's own threads alone (its command, and as TextureMesh says it)"
assert summ["cached"] == f"mesh-{MID}" and summ["prepare_seconds"] is not None, summ
kept = server.TEXTEST_SYSTEM_SETS / f"mesh-{MID}"
spec = json.loads((kept / "set.json").read_text())
assert (kept / "scene.mvs").exists() and (kept / "mesh.ply").exists() and (kept / "dense" / "images" / "a.jpg").exists(), list(kept.rglob("*"))
assert (kept / "texture-views.txt").exists() and not (kept / "kept").exists(), "what a set needs, and no more"
assert spec["args"] == ["--export-type", "glb", "--views-file", "texture-views.txt"] and spec["mesh_id"] == MID, spec
assert "The Crack" in spec["note"] and spec["stamp"] == server.texrepack.stamp(server.MESHES / MID / "mesh.glb"), spec
st = server.texture_tests_state()
assert {s["name"]: s["system"] for s in st["sets"]} == {"crack": False, f"mesh-{MID}": True}, st["sets"]
assert st["runs"][0]["mesh"] == MID and st["runs"][0]["cached"] == f"mesh-{MID}", st["runs"][0]
# its next test uses the set kept, while the mesh is as it was
d = server.queue_texture_test({"mesh": MID, "machine": ec2["id"], "build": "develop"})
summ = wait_for(d)
assert stub.calls[-1]["files"] == ["openmvs", "scene"] and len(prepared) == 1 and not summ.get("failed"), (stub.calls[-1], summ)
assert json.loads((d / "request.json").read_text())["set"] == f"mesh-{MID}" and f"-mesh-{MID}" in d.name
# once the mesh changes, its scene is made again
time.sleep(0.01)
(server.MESHES / MID / "mesh.glb").write_bytes(b"glTF mesh, textured again")
d = server.queue_texture_test({"mesh": MID, "machine": ec2["id"], "build": "develop"})
summ = wait_for(d)
assert len(prepared) == 2 and stub.calls[-1]["files"] == ["mesh/mesh.glb", "openmvs", "photos/a.jpg"] and "cached" not in summ, summ
try:
    server.queue_texture_test({"mesh": "fedcba654321", "machine": ec2["id"]})
    raise AssertionError("no such mesh")
except ValueError as e:
    assert "no mesh" in str(e), e
for r in (tmp / "texturetests" / "runs").glob(f"*-mesh-{MID}*"):     # the runs below are the set's alone
    shutil.rmtree(r)
shutil.rmtree(kept)
print("from a mesh, kept as a set OK")

# --- what's refused, and the admin page's state ---------------------------------------------------------------------
for bad, said in (({"set": "nope", "machine": ec2["id"]}, "no texture test set"), ({"set": "crack"}, "pick a machine"),
                  ({"set": "crack", "machine": ec2["id"], "build": "nope"}, "no TextureMesh build"),
                  ({"set": "crack", "machine": ec2["id"], "args": "'open"}, "its arguments"),
                  ({"set": "../crack", "machine": ec2["id"]}, "no texture test set")):
    try:
        server.queue_texture_test(bad)
        raise AssertionError(f"accepted {bad}")
    except ValueError as e:
        assert said in str(e), (bad, e)
st = server.texture_tests_state()
assert [s["name"] for s in st["sets"]] == ["crack"] and st["sets"][0]["bytes"] == 3 + 3 + 3 + len((tmp / "texturetests" / "sets" / "crack" / "set.json").read_text())
assert st["builds"] == [{"name": "develop", "note": "develop"}], st["builds"]
assert [r["state"] for r in st["runs"]] == ["failed", "done"] and st["runs"][1]["seconds"] is not None, st["runs"]
assert server.admin_machine_reserve({"id": ec2["id"], "tasks": ["texturetest"]})["result"].endswith("kept for texture tests only")
assert pullwork.reserved(board.q("SELECT * FROM machines WHERE id=?", ec2["id"], one=True)) == {"texturetest"}
assert server.admin_machine_reserve({"id": ec2["id"], "tasks": None})["result"].endswith("takes any work again")
server._executor = None
try:
    server.queue_texture_test({"set": "crack", "machine": ec2["id"]})
    raise AssertionError("only with machines that connect here")
except ValueError as e:
    assert "machines that connect here" in str(e), e
print("refusals and the admin page's state OK")
shutil.rmtree(tmp, ignore_errors=True)
print("ALL TEXTURE TESTS TESTS PASSED")
