#!/usr/bin/env python3
"""A big mesh's stray pieces worked out on a machine (server.run_clean(), remote_job.py --task clean): its first cleanup,
and a hand edit kept over a restart until a machine applies it, refused while one waits, dropped if the cleanup changed
meanwhile. Offline: the machine is remote_job.clean_task() run here on what it would be sent."""
import contextlib
import io
import json
import os
import pathlib
import shutil
import struct
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-clean-"))
import os  # noqa: E402

os.environ["DATA_DIR"] = str(tmp)

import compute  # noqa: E402
import meshclean  # noqa: E402
import pullwork  # noqa: E402
import remote_job  # noqa: E402
import server  # noqa: E402

server.init_db()


def sheet(nx: int, ny: int, x0: float):
    P = np.array([(x0 + i, j, 0.0) for i in range(nx + 1) for j in range(ny + 1)], "<f4")
    at = lambda i, j: i * (ny + 1) + j  # noqa: E731
    I = np.array([t for i in range(nx) for j in range(ny)
                  for t in ((at(i, j), at(i + 1, j), at(i, j + 1)), (at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)))], "<u4")
    return P, I


def write_glb(path: pathlib.Path, parts) -> None:
    Ps, Is, off = [], [], 0
    for P, I in parts:
        Ps.append(P)
        Is.append(I + off)
        off += len(P)
    P, I = np.vstack(Ps), np.vstack(Is).astype("<u4")
    blob = P.tobytes() + I.tobytes()
    j = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(blob)}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": P.nbytes}, {"buffer": 0, "byteOffset": P.nbytes, "byteLength": I.nbytes}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3"},
                       {"bufferView": 1, "componentType": 5125, "count": I.size, "type": "SCALAR"}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}], "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + blob)


MID = "c1ea00000001"
d = server.MESHES / MID
d.mkdir(parents=True)
write_glb(d / "mesh.glb", [sheet(20, 20, 0), sheet(1, 1, 100)])     # the rock (800 faces), and a speck (2)
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", MID, "A Rock", "mesh.glb", "project:p0000000000c", 1.0, write=True)
assert "clean" in pullwork.LASTING and "clean" in pullwork.CPU_TASKS and remote_job.MADE["clean"].fullmatch("cleanup_faces.bin")

sent = []


def task(kind, files, args, label, log, version=None, same=None, mem_gb=0.0, **kw):
    """A machine: remote_job.clean_task() on what it was sent, in a job folder of its own."""
    sent.append({"kind": kind, "files": sorted(files), "args": args, "version": version, "same": same, "mem_gb": mem_gb,
                 "prio": getattr(pullwork._prio, "value", pullwork.PRIO_OWNER)})
    job = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    for key, f in files.items():
        (job / key).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, job / key)
    (job / "task.json").write_text(json.dumps(args))
    said, meshclean.too_big = meshclean.too_big, real_too_big     # a machine with the memory for it
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            ok = remote_job.clean_task(job, log) == 0
    finally:
        meshclean.too_big = said
    if not ok:
        raise compute.job_failed([line for line in out.getvalue().splitlines() if line.startswith("FAILED")][-1])
    return {"made": 0}, job


real_too_big = meshclean.too_big
server.MACHINES.task = task
meshclean.too_big = lambda path: "800 faces would need ~9 GB, and 3 GB is free"    # as The Crack V4's, here

# ---- its first cleanup: queued for a machine, not worked out here; put in place once back
server.clean_mesh(MID, print)
assert meshclean.load(d) is None and server._cleans.get_nowait() == MID and server._clean_busy == {MID}
# its file changed while the machine worked but not its shape (its textures packed tighter, say): what came back fits
machine_task = task


def changing(shape):
    def run(*a, **kw):
        got = machine_task(*a, **kw)
        if shape:       # another shape: a speck more
            write_glb(d / "mesh.glb", [sheet(20, 20, 0), sheet(1, 1, 100), sheet(1, 1, 200)])
        os.utime(d / "mesh.glb", ns=(5, 5))
        return got
    return run


server.MACHINES.task = changing(False)
assert server.run_clean(MID) is False and meshclean.load(d) is not None
assert "but not its shape: what came back still fits" in (d / "cleanup.log").read_text()
for f in (meshclean.JSON_FILE, meshclean.FACES_FILE):
    (d / f).unlink()
# its shape changed: worked out again from it as it is now
server.MACHINES.task = changing(True)
assert server.run_clean(MID) is True and meshclean.load(d) is None
assert "worked out again from it as it is now" in (d / "cleanup.log").read_text()
server.MACHINES.task = task
write_glb(d / "mesh.glb", [sheet(20, 20, 0), sheet(1, 1, 100)])
del sent[:]
assert server.run_clean(MID) is False
s = sent[-1]
assert (s["kind"], s["files"], s["args"]["op"], s["version"]) == ("clean", ["mesh/mesh.glb"], "clean", server.CLEAN_SCRIPT), s
assert s["prio"] == pullwork.PRIO_BACKFILL and s["same"]["fingerprint"] and s["mem_gb"] >= 1, s
rec = meshclean.load(d)
assert [p["faces"] for p in rec["pieces"]] == [800, 2] and rec["removed"] == [1], rec
assert "done: hiding 1 of 2 pieces" in (d / "cleanup.log").read_text()
assert server.run_clean(MID) is False and len(sent) == 1, "found already: not sent again"
server._clean_busy.clear()
print("first cleanup on a machine OK")

# ---- a hand edit: kept, refused while it waits, answered as pending, then applied by a machine
labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
area = np.zeros(len(labels), bool)
area[:100] = True       # a hundred of the rock's faces to hide
got = server.clean_edit_far(None, MID, d, "hide", area)
assert got["pending"] == "hide" and server.clean_pending(d)["op"] == "hide", got
assert server.cleanup_answer(MID, meshclean.load(d))["pending"] == "hide"
try:
    server.clean_edit_far(None, MID, d, "show", area)
    raise AssertionError("one at a time")
except ValueError as e:
    assert "still being worked out" in str(e)
# a restart: queued again from what's kept
server._clean_busy.clear()
while not server._cleans.empty():
    server._cleans.get_nowait()
assert server.cleans_left() == 1 and server._cleans.get_nowait() == MID
undo = meshclean.undo_steps(d)
assert server.run_clean(MID) is False
s = sent[-1]
assert s["args"]["op"] == "hide" and "mesh/edit.bin" in s["files"] and f"mesh/{meshclean.JSON_FILE}" in s["files"] and s["prio"] == pullwork.PRIO_OWNER, s
rec = meshclean.load(d)
labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
assert len(rec["pieces"]) == 3 and set(labels[:100]) == {2} and 2 in rec["removed"], rec
assert server.clean_pending(d) is None and not (d / server.CLEAN_PENDING_BITS).exists()
assert meshclean.undo_steps(d) == undo + 1, "undone as any edit"
assert "pending" not in server.cleanup_answer(MID, rec)
print("a hand edit on a machine OK")

# ---- a cut with the sides of its line, its bits after the faces': applied on the machine with them
labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
across = np.zeros(len(labels), bool)
across[np.flatnonzero(labels == 0)[::50]] = True
side = np.where(np.arange(len(labels)) % 2, 1, -1).astype(np.int8)
server.clean_edit_far(None, MID, d, "cut", across, side)
assert (d / server.CLEAN_PENDING_BITS).stat().st_size == 3 * ((len(labels) + 7) // 8), "faces, then left, then right"
seen = []
real_edit = meshclean.edit
meshclean.edit = lambda *a: seen.append(a[3]) or real_edit(*a)
assert server.run_clean(MID) is False
meshclean.edit = real_edit
assert len(seen) == 1 and np.array_equal(seen[0], side), "the machine had the sides"
assert server.clean_pending(d) is None
print("a cut's sides on a machine OK")

# ---- the cleanup changed while it waited: dropped, said in its log, the cleanup as it was
server.clean_edit_far(None, MID, d, "show", area)
meshclean.set_removed(d, [1])
before = meshclean.load(d)
assert server.run_clean(MID) is False
assert meshclean.load(d) == before and server.clean_pending(d) is None
assert "its cleanup changed meanwhile" in (d / "cleanup.log").read_text()
print("a stale hand edit dropped OK")

# ---- a stroke drawn on a simplified copy: kept as it was drawn, its faces chosen on the machine (strokepick.py)
meshclean.set_removed(d, [1])
f = 1 / np.tan(np.radians(30))
proj = np.array([[f, 0, 0, 0], [0, f, 0, 0], [0, 0, -1.0002, -0.20002], [0, 0, -1, 0]])
view = np.eye(4)
view[:3, 3] = [-10, -10, -30]
px = lambda x, y: [(f * (x - 10) / 30 + 1) / 2 * 300, (1 - f * (y - 10) / 30) / 2 * 300]  # noqa: E731
drawn = {"points": [px(-1, -1), px(5, -1), px(5, 21), px(-1, 21)], "width": 300, "height": 300, "near": 0.1,
         "matrix": list((proj @ view).T.ravel())}
stroke = server.drawn_stroke({"op": "hide", "stroke": drawn, "behind": True})
got = server.clean_edit_far(None, MID, d, "hide", None, None, "", stroke)
assert got["pending"] == "hide" and (d / server.CLEAN_PENDING_STROKE).is_file() and server.clean_pending(d)
assert server.run_clean(MID) is False
assert "mesh/stroke.json" in sent[-1]["files"] and "mesh/edit.bin" not in sent[-1]["files"], sent[-1]
rec = meshclean.load(d)
labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
assert (np.isin(labels[:200], rec["removed"])).all() and not np.isin(labels[200:800], rec["removed"]).any(), "columns 0 to 4 hidden"
assert server.clean_pending(d) is None and not (d / server.CLEAN_PENDING_STROKE).exists()
# one that chooses nothing fails on the machine: no longer pending, and the editor told why, until the next edit
far_off = {**drawn, "points": [px(50, 50), px(60, 50), px(60, 60)]}
server.clean_edit_far(None, MID, d, "hide", None, None, "", server.drawn_stroke({"op": "hide", "stroke": far_off, "behind": True}))
try:
    server.run_clean(MID)
    raise AssertionError("failed")
except RuntimeError:
    pass
assert server.clean_pending(d) is None and server.cleanup_answer(MID, meshclean.load(d))["failed"] == "No shown faces there"
assert "FAILED" in (d / "cleanup.log").read_text().splitlines()[-1]
server.clean_edit_far(None, MID, d, "show", None, None, "", server.drawn_stroke({"op": "show", "stroke": drawn}))
assert "failed" not in server.cleanup_answer(MID, meshclean.load(d))
assert server.run_clean(MID) is False
for bad in ({"op": "move", "stroke": drawn}, {"op": "hide", "stroke": {**drawn, "points": [[1, 2]]}, "behind": True},
            {"op": "hide", "stroke": drawn}):
    try:
        server.drawn_stroke(bad)
        raise AssertionError(bad)
    except ValueError:
        pass
before = meshclean.load(d)
print("a stroke on a machine OK")

# ---- what doesn't fit the mesh is refused
bad = tmp / "bad"
bad.mkdir()
(bad / meshclean.JSON_FILE).write_text(json.dumps({**before, "faces": 5}))
(bad / meshclean.FACES_FILE).write_bytes(b"\0" * 10)
try:
    meshclean.install(d, bad, meshclean.faces_in(d / "mesh.glb"))
    raise AssertionError("refused")
except ValueError as e:
    assert "doesn't fit" in str(e)
assert meshclean.load(d) == before

# ---- small enough: worked out here, as before
meshclean.too_big = real_too_big
d2 = server.MESHES / "c1ea00000002"
d2.mkdir()
write_glb(d2 / "mesh.glb", [sheet(5, 5, 0)])
n = len(sent)
server.clean_mesh("c1ea00000002", print)
assert meshclean.load(d2) and len(sent) == n
print("ALL CLEAN REMOTE TESTS PASSED")
