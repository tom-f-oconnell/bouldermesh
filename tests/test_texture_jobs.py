#!/usr/bin/env python3
"""Texturing meshes again on machines (server.run_texture_remote() and around it): what a machine is sent (the mesh's
GLB, its kept reconstruction, the photos that placed and their masks), what comes back checked and put in place, the
ways it's refused (faces in another order, a texture that isn't a picture, a mesh that changed meanwhile), waiting when
no machine takes it, the order of those asked for by name and those of a tier, the same done here where this server
meshes too, the queue kept over a restart, and the admin page's action and state. Then the machine's side
(remote_job.py --task texture) with the tools stubbed, and without them. In-process: the machine is a stub, and COLMAP and OpenMVS aren't run. Needs numpy and Pillow.

    python3 tests/test_texture_jobs.py
"""
from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-texture-")
os.environ["DATA_DIR"] = tmp

try:
    import numpy as np
    from PIL import Image
except ImportError:
    print("numpy or Pillow not installed: skipping")
    sys.exit(0)
import compute  # noqa: E402
import meshclean  # noqa: E402
import meshinputs  # noqa: E402
import pipeline  # noqa: E402
import pullwork  # noqa: E402
import reconstruction  # noqa: E402
import server  # noqa: E402
import texrepack  # noqa: E402
import textureagain  # noqa: E402

server.init_db()
q = server.q
packs: list[str] = []
server.queue_pack = lambda mid, urgent=False: packs.append(mid)
server.maybe_repack = lambda mid: None
TEX = "scene_dense_mesh_texture_0.png"
SQUARE = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]


def write_glb(path: pathlib.Path, P, F, uris=(TEX,)) -> None:
    """A GLB of positions P and triangles F, as one primitive, its images in files beside it."""
    P, F = np.asarray(P, "<f4"), np.asarray(F, "<u4")
    pb, fb = P.tobytes(), F.tobytes()
    j = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(pb) + len(fb)}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pb)}, {"buffer": 0, "byteOffset": len(pb), "byteLength": len(fb)}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3"},
                       {"bufferView": 1, "componentType": 5125, "count": F.size, "type": "SCALAR"}],
         "images": [{"uri": u} for u in uris],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}]}
    js = json.dumps(j).encode()
    js += b" " * (-len(js) % 4)
    body = pb + fb
    body += b"\0" * (-len(body) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(body)))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        f.write(struct.pack("<II", len(body), 0x004E4942) + body)


def picture(path: pathlib.Path, shade: int) -> None:
    Image.fromarray(np.full((16, 16, 3), shade, np.uint8)).save(path)


def keep(mesh_dir: pathlib.Path, names: list[str]) -> None:
    """A kept reconstruction that placed these photos: its model's images.bin as COLMAP writes one, and its build.json."""
    images = struct.pack("<Q", len(names))
    for i, n in enumerate(names):
        images += struct.pack("<i4d3di", i + 1, 1, 0, 0, 0, 0, 0, 0, 1) + n.encode() + b"\0" + struct.pack("<Q", 2) + struct.pack("<ddq", 1, 2, -1) * 2
    with tarfile.open(mesh_dir / reconstruction.FILE, "w:gz") as tar:
        for name, data in (("model/cameras.bin", b"\0" * 8), ("model/images.bin", images), ("build.json", b"{}")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def mesh(mid: str, pid: str = "p1", placed=("a.jpg", "b.jpg")) -> pathlib.Path:
    d = server.MESHES / mid
    d.mkdir(parents=True)
    # split along the shared edge, as TextureMesh leaves a seam: 6 vertices for the square's 2 faces
    write_glb(d / "mesh.glb", [SQUARE[0], SQUARE[1], SQUARE[2], SQUARE[1], SQUARE[3], SQUARE[2]], [[0, 1, 2], [3, 4, 5]])
    picture(d / TEX, 40)
    if placed:
        keep(d, list(placed))
    (d / meshinputs.FILE).write_text(json.dumps({"format": 1, "kind": "climb", "project": pid, "texture": {"version": 1}}))
    q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, f"Mesh {mid[:2]}", "mesh.glb", f"project:{pid}", 1.0, write=True)
    return d


photos, masks = server.PROJECTS / "p1" / "photos", server.PROJECTS / "p1" / "masks"
photos.mkdir(parents=True)
masks.mkdir()
for n in ("a.jpg", "b.jpg", "c.jpg"):      # c.jpg wasn't placed
    picture(photos / n, 90)
picture(masks / "a.jpg.png", 255)
assert reconstruction.placed(server.MESHES) is None, "none kept"
(server.MESHES / reconstruction.FILE).parent.mkdir(parents=True, exist_ok=True)
(server.MESHES / reconstruction.FILE).write_bytes(gzip.compress(b"not a tar"))
try:
    reconstruction.placed(server.MESHES)
    raise AssertionError("one that can't be read")
except RuntimeError as e:
    assert "can't be read" in str(e), e
(server.MESHES / reconstruction.FILE).unlink()

sent: list[dict] = []
machine = {"mode": "work"}


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None, mem_gb=0.0, hold=False):
    """A machine that connects here, as a stub: what textureagain.collect() would send back of the mesh it was sent."""
    sent.append({"kind": kind, "files": sorted(files), "args": args, "label": label, "version": version, "same": same, "mem_gb": mem_gb,
                 "prio": getattr(pullwork._prio, "value", pullwork.PRIO_OWNER)})
    if machine["mode"] == "away":
        raise compute.ComputeUnavailable("no machine has asked this server for work in the last 3 minutes")
    if machine["mode"] == "lacks":
        raise RuntimeError(textureagain.LACKED)
    if machine["mode"] == "fail":
        raise RuntimeError("TextureMesh exited with 134")
    assert all(pathlib.Path(f).is_file() for f in files.values()), "every file sent is there"
    log("remote: hal-2 (GPU) took it after 3 s")
    if machine["mode"] == "unchanged":      # textureagain.Unchanged there: nothing sent back but that
        out = pathlib.Path(tempfile.mkdtemp(dir=tmp)) / "out"
        out.mkdir()
        return {"mesh": "", "files": [], "unchanged": "its texture would be made as it was already"}, out.parent
    tracker.update("texture", 0.0, "starting")
    tracker.update("texture", 0.5, "texture")
    st = server._texture_again_state[label.rsplit(" ", 1)[1]]
    assert (st["status"], st["step"], st["frac"], st["machine"]) == ("running", "texture", 0.5, "hal-2"), st
    out = pathlib.Path(tempfile.mkdtemp(dir=tmp)) / "out"
    out.mkdir()
    faces = [[1, 3, 2], [0, 1, 2]] if machine["mode"] in ("swapped", "moved") else [[0, 1, 2], [1, 3, 2]]
    corners = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0.5]] if machine["mode"] == "moved" else SQUARE
    write_glb(out / textureagain.GLB, corners, faces, uris=(TEX, "other.png") if machine["mode"] == "extra" else (TEX,))
    if machine["mode"] == "notpicture":
        (out / TEX).write_bytes(b"<svg onload=alert(1)>")
    else:
        picture(out / TEX, 200)
    if machine["mode"] != "norecord":
        (out / textureagain.TEXTURE_FILE).write_text(json.dumps({"version": pipeline.TEXTURE_VERSION, "masked": True, "sharp": [2, 2]}))
    if machine["mode"] in ("changed", "reshaped"):   # its textures were packed tighter meanwhile, or its shape changed
        glb = files["mesh/mesh.glb"]
        machine["changes"] = machine.get("changes", 0) + 1
        if machine["mode"] == "reshaped":
            write_glb(glb, SQUARE, [[0, 1, 2], [1, 3, 2]] + [[0, 3, 2]] * machine["changes"])
        else:       # the same shape, written anew
            glb.write_bytes(glb.read_bytes())
        os.utime(glb, ns=(machine["changes"], machine["changes"]))
    return {"mesh": "", "files": sorted(f.name for f in out.iterdir())}, out.parent


server.MACHINES.task = task
server.MACHINES.connected = lambda: True
server._local_meshing, server._executor = False, server.MACHINES      # this server meshes nothing itself
assert server.offloading()

# ---- one asked for by name: sent its GLB, kept reconstruction, placed photos and their masks; what's back put in place
d = mesh("aaaaaaaaaaaa")
old_glb, stamp = (d / "mesh.glb").read_bytes(), texrepack.stamp(d / "mesh.glb")
assert "queued 1 mesh(es) to be textured again on the machines" in server.admin_texture_again({"ids": "aaaaaaaaaaaa"})["result"]
assert "queued 0" in server.admin_texture_again({"ids": "aaaaaaaaaaaa aaaaaaaaaaaa"})["result"], "queued once"
assert server._textures.get_nowait()[::2] == (0, "aaaaaaaaaaaa") and server._textures.empty()
st = server._texture_again_state["aaaaaaaaaaaa"]
assert (st["status"], st["where"], st["low"]) == ("queued", "machine", False), st
asked = lambda: json.loads((server.DATA / server.TEXTURE_ASKED).read_text())  # noqa: E731
assert [a["mid"] for a in asked()] == ["aaaaaaaaaaaa"], "kept for a restart"
assert server.run_texture_remote("aaaaaaaaaaaa") is False
s = sent[-1]
assert s["files"] == ["masks/a.jpg.png", "mesh/mesh.glb", f"mesh/{reconstruction.FILE}", "photos/a.jpg", "photos/b.jpg"], s["files"]
assert (s["kind"], s["label"], s["version"]) == ("texture", "texture again: aaaaaaaaaaaa", server.TEXTURE_SCRIPT), s
assert s["args"] == {"version": pipeline.TEXTURE_VERSION, "mesh": stamp} and s["same"]["rules"] == pipeline.TEXTURE_VERSION and s["same"]["fingerprint"]
assert s["prio"] == pullwork.PRIO_OWNER, "asked for by name: as the owner's own work"
assert (st["status"], st["frac"], st["machine"], st["error"]) == ("done", 1.0, "hal-2", None) and st["finished"], st
assert textureagain.same_faces(d / "texture-before" / "mesh.glb", d / "mesh.glb") is None and (d / "mesh.glb").read_bytes() != old_glb
assert (d / "texture-before" / "mesh.glb").read_bytes() == old_glb
assert Image.open(d / TEX).getpixel((0, 0)) == (200, 200, 200) and Image.open(d / "texture-before" / TEX).getpixel((0, 0)) == (40, 40, 40)
assert meshinputs.load(d)["texture"] == {"version": pipeline.TEXTURE_VERSION, "masked": True, "sharp": [2, 2]} and packs == ["aaaaaaaaaaaa"]
log = (d / "texture-again.log").read_text()
assert "on a machine: 2 placed photos" in log and "hal-2 (GPU) took it" in log and "kept in texture-before/" in log, log
assert s["mem_gb"] == textureagain.mem_gb(2) == textureagain.GB_BASE and textureagain.mem_gb(25_664_896) > 50
print("textured again on a machine OK")

# ---- one whose texturing failed when it was made: only its untextured mesh.ply, sent as it is, and textured for the
# first time; the mesh's file named anew, the PLY kept in texture-before/, a cleanup worked out as for a new mesh
d = mesh("baaaaaaaaaa1")
(d / "mesh.glb").unlink()
(d / TEX).unlink()
textureagain.write_ply(d / "mesh.ply", SQUARE, [[0, 1, 2], [1, 3, 2]])
ply = (d / "mesh.ply").read_bytes()
q("UPDATE meshes SET filename='mesh.ply' WHERE id='baaaaaaaaaa1'", write=True)
assert textureagain.source(d) == d / "mesh.ply" and textureagain.faces_count(d / "mesh.ply") == 2
cleaned = []
server.clean_mesh = lambda mid, log: cleaned.append(mid)
server.queue_texture_again("baaaaaaaaaa1")
server._textures.get_nowait()
assert server.run_texture_remote("baaaaaaaaaa1") is False, server._texture_again_state["baaaaaaaaaa1"]
s = sent[-1]
assert "mesh/mesh.ply" in s["files"] and "mesh/mesh.glb" not in s["files"], s["files"]
assert server._texture_again_state["baaaaaaaaaa1"]["status"] == "done", server._texture_again_state["baaaaaaaaaa1"]
assert (d / "mesh.glb").is_file() and not (d / "mesh.ply").exists() and (d / "texture-before" / "mesh.ply").read_bytes() == ply
assert q("SELECT filename FROM meshes WHERE id='baaaaaaaaaa1'", one=True)["filename"] == "mesh.glb" and cleaned == ["baaaaaaaaaa1"]
assert json.loads((d / "texture-before" / "info.json").read_text())["untextured"] is True
assert "had no texture, and has one now" in (d / "texture-again.log").read_text()
assert packs[-1] == "baaaaaaaaaa1"
del packs[1:]
# one that came back with other faces than its PLY's is refused
d = mesh("baaaaaaaaaa2")
(d / "mesh.glb").unlink()
textureagain.write_ply(d / "mesh.ply", SQUARE, [[0, 1, 2]])
q("UPDATE meshes SET filename='mesh.ply' WHERE id='baaaaaaaaaa2'", write=True)
server.queue_texture_again("baaaaaaaaaa2")
server._textures.get_nowait()
assert server.run_texture_remote("baaaaaaaaaa2") is False
st = server._texture_again_state["baaaaaaaaaa2"]
assert st["status"] == "failed" and "untextured mesh had 1" in st["error"] and (d / "mesh.ply").is_file() and not (d / "mesh.glb").exists(), st
server.texture_asked_drop("baaaaaaaaaa1")
server.texture_asked_drop("baaaaaaaaaa2")
assert packs == ["aaaaaaaaaaaa"]
# a try that failed on a machine is in its log twice, the machine's line and this server's: one try, not two
log_before = (d / "texture-again.log").read_text() if (d / "texture-again.log").exists() else None
(d / "texture-again.log").write_text("== texture again\nFAILED: ToolFailed: TextureMesh exited with code 1\n"
                                     "FAILED: RuntimeError: ToolFailed: TextureMesh exited with code 1\n")
assert server.texture_tries_failed("baaaaaaaaaa2") == 1 < server.UNTEXTURED_TRIES
with open(d / "texture-again.log", "a") as f:
    f.write("== texture again\nFAILED: RuntimeError: no machine\n")
assert server.texture_tries_failed("baaaaaaaaaa2") == 2 and server.texture_tries_failed("nosuchmesh00") == 0
if log_before is None:
    (d / "texture-again.log").unlink()
else:
    (d / "texture-again.log").write_text(log_before)
print("an untextured mesh textured OK")

# ---- what comes back that isn't the mesh textured again: refused, the mesh left as it was
for mode, why in (("moved", "aren't the mesh's own"), ("notpicture", "isn't a picture"), ("extra", "isn't a mesh and its textures"),
                  ("norecord", "can't be read"), ("reshaped", "its mesh changed"), ("fail", "TextureMesh exited")):
    mid = f"b{len(sent):011d}"
    d = mesh(mid)
    before = (d / "mesh.glb").read_bytes()
    machine["mode"] = mode
    for _ in range(server.TEXTURE_CHANGED_TRIES if mode == "reshaped" else 0):      # textured again from it as it is now
        assert server.run_texture_remote(mid) is True, (mode, server._texture_again_state[mid], (d / "texture-again.log").read_text()[-400:])
        assert server._texture_again_state[mid]["status"] == "queued" and "textured again from it as it is now" in (d / "texture-again.log").read_text()
    assert server.run_texture_remote(mid) is False, mode
    st = server._texture_again_state[mid]
    assert st["status"] == "failed" and why in st["error"], (mode, st)
    assert not (d / "texture-before").exists() and Image.open(d / TEX).getpixel((0, 0)) == (40, 40, 40), mode
    assert mode == "reshaped" or (d / "mesh.glb").read_bytes() == before, mode
    assert meshinputs.load(d)["texture"] == {"version": 1} and "FAILED" in (d / "texture-again.log").read_text(), mode
assert packs == ["aaaaaaaaaaaa"], "nothing else changed"
# its textures being packed tighter on a machine: waits for that, nothing sent
mid = "c00000000001"
d = mesh(mid)
n = len(sent)
server._repack_busy.add(mid)
server._repack_state[mid] = {"status": "running"}
assert server.run_texture_remote(mid) is True and len(sent) == n and "being packed tighter" in (d / "texture-again.log").read_text()
server._repack_busy.discard(mid)
# only its textures changed meanwhile (packed tighter): what came back still fits, and is put in place
mid = f"b{len(sent):011d}"
d = mesh(mid)
machine["mode"] = "changed"
assert server.run_texture_remote(mid) is False and server._texture_again_state[mid]["status"] == "done", server._texture_again_state[mid]
assert "but not its shape: what came back still fits" in (d / "texture-again.log").read_text()
del packs[1:]
machine["mode"] = "work"
print("refusing what isn't it OK")

# ---- its faces back in another order (a texture in several images): taken, its cleanup put in their order, and the
# cleanups kept to undo and put back too; texture-before/ keeps the old order's
d = mesh("a0000000000s")
picture(d / "scene_dense_mesh_texture_1.png", 41)       # several images, as such a mesh has
clean = {"created": 1.0, "faces": 2, "label_bytes": 2, "primitives": [{"mesh": 0, "primitive": 0, "faces": 2}],
         "pieces": [{"id": 0, "faces": 1, "area": 0.5}, {"id": 1, "faces": 1, "area": 0.5}], "automatic": [], "removed": [1], "edits": 1}
(d / "cleanup.json").write_text(json.dumps(clean))
(d / "cleanup_faces.bin").write_bytes(np.array([0, 1], "<u2").tobytes())
for sub_dir, name in (("cleanup.undo", "1"), ("cleanup.history", "abc")):
    (d / sub_dir).mkdir()
    (d / sub_dir / f"{name}.json").write_text(json.dumps({**clean, "removed": []}))
    (d / sub_dir / f"{name}.labels.z").write_bytes(zlib.compress(np.array([0, 0], "<u2").tobytes()))
(d / "cleanup.history" / "other.json").write_text(json.dumps({**clean, "faces": 3}))      # of another mesh's faces: left
(d / "cleanup.history" / "other.labels.z").write_bytes(zlib.compress(np.array([4, 5, 6], "<u2").tobytes()))
(d / "cleanup.undo" / "2.json").write_text(json.dumps(clean))
(d / "cleanup.undo" / "2.labels.z").write_bytes(zlib.compress(np.array([7, 8], "<u2").tobytes()))
(d / meshclean.CLEANED_FILE).write_bytes(b"the old cleaned download")
machine["mode"] = "swapped"
assert server.run_texture_remote("a0000000000s") is False
st = server._texture_again_state["a0000000000s"]
assert st["status"] == "done", st
assert np.frombuffer((d / "cleanup_faces.bin").read_bytes(), "<u2").tolist() == [1, 0], "the hidden face is hidden still, at its new number"
assert np.frombuffer((d / "texture-before" / "cleanup_faces.bin").read_bytes(), "<u2").tolist() == [0, 1]
unz = lambda f: np.frombuffer(zlib.decompress(f.read_bytes()), "<u2").tolist()  # noqa: E731
assert unz(d / "cleanup.undo" / "2.labels.z") == [8, 7] and unz(d / "cleanup.history" / "other.labels.z") == [4, 5, 6]
assert meshclean.load(d)["removed"] == [1] and meshclean.load(d)["primitives"] == [{"mesh": 0, "primitive": 0, "faces": 2}]
assert not (d / meshclean.CLEANED_FILE).exists() and not (d / "cleanup_faces.bin.reordered").exists()
assert "came back in another order" in (d / "texture-again.log").read_text()
assert textureagain.face_order(d / "texture-before" / "mesh.glb", d / "mesh.glb").tolist() == [1, 0]
# undone after: the cleanup as it was before its last edit, in the new order
assert meshclean.undo(d)["removed"] == [1] and np.frombuffer((d / "cleanup_faces.bin").read_bytes(), "<u2").tolist() == [8, 7]
machine["mode"] = "work"
print("faces in another order OK")

# ---- what can't be textured again, said before anything is sent
n = len(sent)
for mid, make, why in (("c00000000002", lambda d: (d / reconstruction.FILE).unlink(), "reconstruction wasn't kept"),
                       ("c00000000003", lambda d: (photos / "b.jpg").rename(photos / "gone.jpg"), "1 of its 2 placed photos aren't in its project (b.jpg)"),
                       ("c00000000004", lambda d: q("UPDATE meshes SET source='upload' WHERE id='c00000000004'", write=True), "made here from a project's photos")):
    d = mesh(mid)
    make(d)
    assert server.run_texture_remote(mid) is False and why in server._texture_again_state[mid]["error"], (mid, server._texture_again_state[mid])
    if (photos / "gone.jpg").exists():
        (photos / "gone.jpg").rename(photos / "b.jpg")
assert len(sent) == n, "none sent"
print("what can't be OK")

# ---- no machine, or one that hasn't the tools, or its photos in the backup: waits, to be tried again; one of many goes after meshing
d = mesh("dddddddddddd")
assert "queued 1" in server.admin_texture_again({"ids": "dddddddddddd", "low": True})["result"]
assert server._textures.get_nowait()[::2] == (1, "dddddddddddd")
real_need = server.need_back
for mode in ("away", "lacks", "backup"):
    machine["mode"] = mode
    if mode == "backup":
        def away(pids, what):
            raise server.PhotosAway(f"{what}: its photos are in the backup, and have been asked for back", ["projects/p1/photos"])
        server.need_back = away
    assert server.run_texture_remote("dddddddddddd") is True, mode
    st = server._texture_again_state["dddddddddddd"]
    assert st["status"] == "queued" and st["error"] and st["where"] == "machine", (mode, st)
    assert "dddddddddddd" in server._texturing_again and not (d / "texture-before").exists()
server.need_back = real_need
assert sent[-1]["prio"] == pullwork.PRIO_BACKFILL, "one of many: after meshing"
machine["mode"] = "work"
print("waiting OK")

# ---- the worker's thread: tried again later when it waits; ended, counted and forgotten when it's done; and one queued
# for a machine goes to this server's own jobs once it meshes too
timers: list[tuple] = []
jobs: list[dict] = []
ended: list[bool] = []


class Timer:
    def __init__(self, wait, fn):
        timers.append((wait, fn))

    def start(self):
        pass


class Once(Exception):
    pass


def run_worker(n: int) -> None:
    """texture_again_worker() over the n meshes queued, then stopped."""
    real = server._textures
    left = [n]

    class Q:
        def get(self):
            if not left[0]:
                raise Once
            left[0] -= 1
            return real.get_nowait()

        def put(self, item):
            real.put(item)
    server._textures = Q()
    try:
        server.texture_again_worker()
    except Once:
        pass
    finally:
        server._textures = real


real_timer, real_queue_job, real_ended = server.threading.Timer, server.queue_job, server.TEXTURE_WORK.ended
server.threading.Timer, server.queue_job, server.TEXTURE_WORK.ended = Timer, jobs.append, lambda ok=True: ended.append(ok)
try:
    machine["mode"] = "away"
    server._textures.put((1, 0.0, "dddddddddddd"))
    run_worker(1)
    assert len(timers) == 1 and timers[0][0] == server.TEXTURE_WAIT and not ended and "dddddddddddd" in server._texturing_again
    assert {a["mid"]: a["low"] for a in asked()} == {"aaaaaaaaaaaa": False, "dddddddddddd": True}
    machine["mode"] = "work"
    timers[0][1]()      # the wait over: queued again, as one of many still
    assert server._textures.queue[0][::2] == (1, "dddddddddddd")
    server._texturing_again.discard("aaaaaaaaaaaa")     # (run by hand above, without the worker's end)
    run_worker(1)
    assert ended == [True] and "dddddddddddd" not in server._texturing_again and asked() == [], (ended, asked())
    assert (d / "texture-before").is_dir() and meshinputs.load(d)["texture"]["version"] == pipeline.TEXTURE_VERSION
    machine["mode"] = "moved"
    e = mesh("eeeeeeeeeeee")
    server.queue_texture_again("eeeeeeeeeeee")
    run_worker(1)
    assert ended == [True, False] and "eeeeeeeeeeee" not in server._texturing_again, "failed: counted so, and not tried again by itself"
    machine["mode"] = "work"
    # thrown away as too big to match here, before machines sent their match: queued again once at a start
    with open(e / "texture-again.log", "a") as h:
        h.write("FAILED: NotSame: " + server.UNMATCHED + "35.2M faces would need ~21.3 GB)\n")
    server._texturing_again.discard("eeeeeeeeeeee")
    assert server.unmatched_again() == 1 and "eeeeeeeeeeee" in server._texturing_again
    assert server._textures.get_nowait()[2] == "eeeeeeeeeeee"
    server._texturing_again.discard("eeeeeeeeeeee")
    assert server.unmatched_again() == 0, "once: its log says so"
    # a tier's, only if its texture would be made otherwise: the machine's told how it was made, and says it would be so again
    meshinputs.save(e, {**meshinputs.load(e), "texture": {"version": pipeline.TEXTURE_VERSION, "masked": True, "limbs": 1}})
    server.queue_texture_again("eeeeeeeeeeee", low=True, if_changed=True)
    assert [a["if_changed"] for a in asked() if a["mid"] == "eeeeeeeeeeee"] == [True]
    machine["mode"], n = "unchanged", len(ended)
    run_worker(1)
    assert sent[-1]["args"]["if_changed"] == {"version": pipeline.TEXTURE_VERSION, "masked": True, "limbs": 1}
    st = server._texture_again_state["eeeeeeeeeeee"]
    assert ended[n:] == [True] and st["status"] == "done" and "as it was" in st["note"] and "eeeeeeeeeeee" not in server._texturing_again
    assert "not textured again: its texture would be made as it was already" in (e / "texture-again.log").read_text()
    # asked for by name meanwhile: textured whatever
    server.queue_texture_again("eeeeeeeeeeee", low=True, if_changed=True)
    server.queue_texture_again("eeeeeeeeeeee")
    assert not server._texture_again_state["eeeeeeeeeeee"]["if_changed"]
    machine["mode"] = "work"
    run_worker(1)
    assert "if_changed" not in sent[-1]["args"] and server._texture_again_state["eeeeeeeeeeee"]["status"] == "done"
    # dropped before a machine took it: the worker passes it by, and it may be asked for again
    server.queue_texture_again("eeeeeeeeeeee", low=True, if_changed=True)
    n, m = len(sent), len(ended)
    assert server.texture_again_drop("eeeeeeeeeeee") == "dropped" and asked() == []
    assert server.texture_again_drop("eeeeeeeeeeee") == "not queued to be textured again"
    run_worker(1)
    assert len(sent) == n and ended[m:] == [] and server._texture_again_state["eeeeeeeeeeee"]["status"] == "dropped"
    assert (e / "texture-again.log").read_text().rstrip().endswith("dropped by the owner before a machine took it")
    assert server.texture_again_counts()["dropped"] == 1
    server.queue_texture_again("eeeeeeeeeeee", low=True)
    server._texture_again_state["eeeeeeeeeeee"]["machine"] = "hal-2"
    assert "hal-2 is texturing it now" in server.admin_texture_again_drop({"ids": "eeeeeeeeeeee"})["result"]
    run_worker(1)
    assert len(sent) == n + 1 and server._texture_again_state["eeeeeeeeeeee"]["status"] == "done"
    # those asked for by name before a tier's, whenever they were asked for
    f, g = mesh("ffffffffffff"), mesh("f00000000002")
    server.queue_texture_again("ffffffffffff", low=True)
    server.queue_texture_again("f00000000002")
    assert [server._textures.get_nowait()[2] for _ in range(2)] == ["f00000000002", "ffffffffffff"]
    # this server meshes too, now: its own job, as before
    server._local_meshing = True
    server._textures.put((1, 0.0, "ffffffffffff"))
    n = len(sent)
    run_worker(1)
    assert jobs == [{"type": "texture-again", "mid": "ffffffffffff"}] and len(sent) == n and server._texture_again_state["ffffffffffff"]["where"] == "here"
    for mid in ("ffffffffffff", "f00000000002"):
        server.texture_asked_drop(mid)
    h = mesh("f00000000003")
    assert "to be textured again here" in server.admin_texture_again({"ids": "f00000000003"})["result"]
    assert jobs[-1] == {"type": "texture-again", "mid": "f00000000003"} and server._textures.empty()
    assert server._texture_again_state["f00000000003"]["where"] == "here"
    server.texture_asked_drop("f00000000003")
    server._local_meshing = False
finally:
    server.threading.Timer, server.queue_job, server.TEXTURE_WORK.ended = real_timer, real_queue_job, real_ended
print("the worker's thread OK")

# ---- here, where this server meshes too (run_texture_again(), its job): the same checks and the same putting in place
def textured_here(mesh_dir, photos_dir, masks_dir, work, log, use_gpu=False, progress=None, was=None):
    """As textureagain.texture_again(), without the tools: the new GLB, its texture and its record in work/."""
    assert (photos_dir, masks_dir) == (photos, masks)
    work.mkdir(parents=True)
    progress("texture", 0.5)
    write_glb(work / textureagain.GLB, SQUARE, [[0, 1, 2], [1, 3, 2]])
    picture(work / TEX, 120)
    (work / textureagain.TEXTURE_FILE).write_text(json.dumps({"version": pipeline.TEXTURE_VERSION, "masked": True, "sharp": [2, 2]}))
    return work / textureagain.GLB


real_again = textureagain.texture_again
textureagain.texture_again = textured_here
server._local_meshing = True
try:
    here = mesh("abcabcabcabc")
    server.queue_job, was = jobs.append, server.queue_job
    try:
        assert server.queue_texture_again("abcabcabcabc") and jobs[-1] == {"type": "texture-again", "mid": "abcabcabcabc"}
    finally:
        server.queue_job = was
    assert [a["mid"] for a in asked()] == ["abcabcabcabc"], "kept for a restart, as a machine's is"
    server.run_texture_again("abcabcabcabc")
    st = server._texture_again_state["abcabcabcabc"]
    assert (st["status"], st["where"], st["frac"]) == ("done", "here", 1.0) and asked() == [] and "abcabcabcabc" not in server._texturing_again, st
    assert Image.open(here / TEX).getpixel((0, 0)) == (120, 120, 120) and (here / "texture-before" / "mesh.glb").is_file()
    assert meshinputs.load(here)["texture"]["sharp"] == [2, 2] and packs[-1] == "abcabcabcabc" and not (server.DATA / "work" / "texture-abcabcabcabc").exists()
    mesh("abcabcabcab2")
    q("UPDATE meshes SET source='upload' WHERE id='abcabcabcab2'", write=True)
    server.run_texture_again("abcabcabcab2")
    assert server._texture_again_state["abcabcabcab2"]["status"] == "failed" and "project's photos" in server._texture_again_state["abcabcabcab2"]["error"]
finally:
    textureagain.texture_again = real_again
    server._local_meshing = False
print("textured again here OK")

# ---- a restart: those still waiting, or being textured, are queued again, in their order; one that's gone isn't
server._texturing_again.clear()
server._texture_again_state.clear()
(server.DATA / server.TEXTURE_ASKED).write_text(json.dumps([{"mid": "ffffffffffff", "low": True, "queued": 5.0}, {"mid": "f00000000002", "low": False, "queued": 9.0},
                                                            {"mid": "9999deadbeef", "low": True, "queued": 1.0}, {"mid": "../etc", "low": 1}, "junk"]))
assert server.texture_again_existing() == 2
assert [server._textures.get_nowait()[2] for _ in range(2)] == ["f00000000002", "ffffffffffff"] and server._textures.empty()
assert server._texture_again_state["ffffffffffff"]["queued"] == 5.0 and server._texture_again_state["ffffffffffff"]["low"] is True
assert sorted(a["mid"] for a in asked()) == ["f00000000002", "ffffffffffff"], asked()
(server.DATA / server.TEXTURE_ASKED).unlink()
assert server.texture_again_existing() == 0, "none kept"
# one of a tier's that a newer mesh replaced meanwhile is left as it is; one asked for by name is textured all the same
n = len(sent)
for mid, low, went in (("ffffffffffff", True, False), ("f00000000002", False, True)):
    q("UPDATE meshes SET replaced_by='aaaaaaaaaaaa' WHERE id=?", mid, write=True)
    server._texture_again_state[mid]["low"] = low
    assert server.run_texture_remote(mid) is False and server._texture_again_state[mid]["status"] == "done"
    assert (server.MESHES / mid / "texture-before").exists() == went and ("note" in server._texture_again_state[mid]) != went, mid
assert len(sent) == n + 1
print("a restart OK")

# ---- meshes left untextured as made: queued at a restart ahead of a tier's (one of a tier's already raised), unless
# replaced or failed UNTEXTURED_TRIES times; and queued as soon as they're made
server._texturing_again.clear()
server._texture_again_state.clear()
while not server._textures.empty():
    server._textures.get_nowait()
for mid in ("0e0e0e0e0e01", "0e0e0e0e0e02", "0e0e0e0e0e03", "0e0e0e0e0e04"):
    d = mesh(mid)
    (d / "mesh.glb").unlink()
    textureagain.write_ply(d / "mesh.ply", SQUARE, [[0, 1, 2], [1, 3, 2]])
    q("UPDATE meshes SET filename='mesh.ply' WHERE id=?", mid, write=True)
d = mesh("0e0e0e0e0e05", placed=())     # a PLY without a reconstruction kept (no TextureMesh where it was made): not one
(d / "mesh.glb").unlink()
textureagain.write_ply(d / "mesh.ply", SQUARE, [[0, 1, 2], [1, 3, 2]])
q("UPDATE meshes SET filename='mesh.ply' WHERE id='0e0e0e0e0e05'", write=True)
assert not server.untextured("0e0e0e0e0e05")
(server.MESHES / "0e0e0e0e0e03" / "texture-again.log").write_text("-- one\nFAILED: x\n-- two\nFAILED: y\n")
q("UPDATE meshes SET replaced_by='aaaaaaaaaaaa' WHERE id='0e0e0e0e0e04'", write=True)
q("UPDATE meshes SET replaced_by='aaaaaaaaaaaa' WHERE id='baaaaaaaaaa2'", write=True)     # left untextured above
raised = []
server.MACHINES.reprioritise = lambda label, prio: raised.append((label, prio)) or 1
assert server.queue_texture_again("0e0e0e0e0e02", low=True)
assert server.untextured("0e0e0e0e0e01") and not server.untextured("0e0e0e0e0e04") and not server.untextured("aaaaaaaaaaaa")
assert server.untextured_existing() == 2
assert server._texture_again_state["0e0e0e0e0e01"]["low"] is False and server._texture_again_state["0e0e0e0e0e02"]["low"] is False
assert raised == [("texture again: 0e0e0e0e0e02", pullwork.PRIO_OWNER)], raised
assert "0e0e0e0e0e03" not in server._texturing_again and "0e0e0e0e0e04" not in server._texturing_again
assert sorted(a["mid"] for a in asked()) == ["0e0e0e0e0e01", "0e0e0e0e0e02"] and not any(a["low"] for a in asked()), asked()
assert server.untextured_existing() == 0, "already queued as they should be"
for mid in ("0e0e0e0e0e01", "0e0e0e0e0e02"):
    server.texture_asked_drop(mid)
while not server._textures.empty():
    server._textures.get_nowait()
assert "queue_texture_again(mid)" in open(server.__file__).read().split("            if untextured(mid):", 1)[1][:200]
print("untextured meshes queued OK")

# ---- climbers' limbs the people masks missed: checked once per poses, queued to be textured again once, sent along
import limbmask  # noqa: E402

lm = mesh("1a1a1a1a1a1a", "p1")
Image.fromarray(np.full((100, 200), 255, np.uint8)).save(masks / "b.jpg.png")      # a mask half the photo's size
person = {"kp": [[0, 0]] * 26, "sc": [0.0] * 26}
for i, xy in ((11, (200, 60)), (12, (220, 60)), (13, (200, 120)), (14, (220, 120)), (15, (200, 180)), (16, (220, 180)), (20, (190, 195)), (24, (205, 185))):
    person["kp"] = person["kp"][:i] + [list(xy)] + person["kp"][i + 1:]
    person["sc"] = person["sc"][:i] + [0.9] + person["sc"][i + 1:]
(lm / limbmask.FILE).write_text(json.dumps({"photos": {"b.jpg": {"size": [400, 200], "people": [person]}, "c.jpg": {"size": [400, 200], "people": [person]}}}))
(lm / "cameras.json").write_text(json.dumps([{"name": "a.jpg"}, {"name": "b.jpg"}]))
body = limbmask.skeleton([person], (400, 200), (200, 100))
assert body[90, 100] and body[30, 105] and not body[10, 10], "legs and feet, at the mask's size"
server._texturing_again.discard("1a1a1a1a1a1a")
assert server.limbs_check("1a1a1a1a1a1a") == 1, "b.jpg alone: c.jpg wasn't placed, a.jpg has nobody"
assert "1a1a1a1a1a1a" in server._texturing_again
got = meshinputs.load(lm)["limbs"]
assert got["adds"] == 1 and got["asked"] == limbmask.VERSION, got
server._texturing_again.discard("1a1a1a1a1a1a")
assert server.limbs_check("1a1a1a1a1a1a") == 1 and "1a1a1a1a1a1a" not in server._texturing_again, "asked once"
assert "1a1a1a1a1a1a" in server.mesh_tiers(fresh=True)["ids"]["texture"], "counted till it's textured so"
meshinputs.save(lm, {**meshinputs.load(lm), "texture": {"version": pipeline.TEXTURE_VERSION, "limbs": limbmask.VERSION}})
assert "1a1a1a1a1a1a" not in server.mesh_tiers(fresh=True)["ids"]["texture"]
assert f"mesh/{limbmask.FILE}" in server.texture_again_files("1a1a1a1a1a1a", "p1")
out = server.DATA / "limbs-out"
assert limbmask.combine(masks, lm / limbmask.FILE, out) == 1
new = np.asarray(Image.open(out / "b.jpg.png"))
assert new[90, 100] == 0 and new[10, 10] == 255 and (out / "a.jpg.png").exists(), "masked more where the body is, the rest as it was"
print("climbers' limbs OK")

# ---- what the admin page shows: those on now first, then the latest ended, then those queued; and how many of each
server._texture_again_state.clear()
server._texturing_again.clear()
now = 1000.0
for i in range(40):
    server._texture_again_state[f"q{i:011d}"] = {"mid": f"q{i:011d}", "status": "queued", "where": "machine", "low": True, "queued": now + i}
server._texture_again_state.update({
    "r00000000001": {"mid": "r00000000001", "status": "running", "where": "machine", "machine": "hal-2", "queued": now, "started": now + 1},
    "w00000000001": {"mid": "w00000000001", "status": "waiting for a machine", "where": "machine", "queued": now},
    "d00000000001": {"mid": "d00000000001", "status": "done", "where": "machine", "queued": now, "finished": now + 50},
    "x00000000001": {"mid": "x00000000001", "status": "failed", "where": "machine", "queued": now, "finished": now + 60, "error": "NotSame: ..."},
    "n00000000001": {"mid": "n00000000001", "status": "queued", "where": "machine", "low": False, "queued": now + 99}})
rows = server.texture_again_state()
assert len(rows) == 30 and [r["mid"] for r in rows[:6]] == ["r00000000001", "w00000000001", "x00000000001", "d00000000001", "n00000000001", "q00000000000"], [r["mid"] for r in rows[:6]]
assert rows[4]["ahead"] is None, "not in this server's own queue"
c = server.texture_again_counts()
assert c == {"queued": 41, "waiting": 1, "running": 1, "done": 1, "failed": 1, "dropped": 0, "machines": True, "connected": True}, c
json.dumps(rows)
server._texture_again_state.clear()
# hand edits carried by nearness (textureagain.install()): listed, then kept, or put back with copies queued after
packs.clear()
for mid in ("cafe00000001", "cafe00000002"):
    d = mesh(mid, placed=())
    textureagain._keep(d)
    (d / "texture-before").mkdir(exist_ok=True)
    (d / "texture-before" / "info.json").write_text(json.dumps({"near": 7, "moved": 1e-4}))
    picture(d / TEX, 200)       # its new texture
assert {r["mid"]: r["near"] for r in server.texture_carried()} == {"cafe00000001": 7, "cafe00000002": 7}
try:
    server.admin_texture_keep({"ids": "aaaaaaaaaaaa"})
    raise AssertionError("nothing kept to put back")
except ValueError as e:
    assert "aaaaaaaaaaaa" in str(e), e
assert "kept 1" in server.admin_texture_keep({"ids": "cafe00000001"})["result"]
assert "put 1" in server.admin_texture_put_back({"ids": "cafe00000002"})["result"]
assert not server.texture_carried() and "cafe00000002" in packs and "put back" in (server.MESHES / "cafe00000002" / "texture-again.log").read_text()
from PIL import Image  # noqa: E402
with Image.open(server.MESHES / "cafe00000002" / TEX) as im:
    assert im.getpixel((0, 0))[0] == 40, "its old texture"
with Image.open(server.MESHES / "cafe00000001" / TEX) as im:
    assert im.getpixel((0, 0))[0] == 200, "kept as it was textured again"
print("the admin page OK")

# ---- the machine's side (remote_job.py --task texture): what it sends back, with the tools stubbed; and without them
import remote_job  # noqa: E402

job = pathlib.Path(tempfile.mkdtemp(dir=tmp))
shutil.copytree(server.MESHES / "ffffffffffff", job / "mesh")
logged: list[str] = []
real = (textureagain.available, textureagain.texture_again)


def textured(mesh_dir, photos_dir, masks_dir, work, log, use_gpu=False, progress=None, was=None):
    """As textureagain.texture_again(), without the tools: the GLB, its texture and its record in work/, and what else
    a run leaves there."""
    assert (mesh_dir, photos_dir, masks_dir, use_gpu) == (job / "mesh", job / "photos", None, False), "no masks sent: none looked for"
    work.mkdir()
    for i in range(300):
        progress("undistort", 0.05 + 0.25 * i / 300)
    progress("texture", 0.45)
    write_glb(work / textureagain.GLB, SQUARE, [[0, 1, 2], [1, 3, 2]])
    picture(work / TEX, 150)
    (work / "scene_dense_mesh_texture.mvs").write_bytes(b"its scene")
    (work / "scene.mvs").write_bytes(b"its scene")
    (work / textureagain.TEXTURE_FILE).write_text(json.dumps(pipeline.texture_record(work / "dense" / "images", [])))
    return work / textureagain.GLB


textureagain.available, textureagain.texture_again = lambda: True, textured
said = io.StringIO()
try:
    with contextlib.redirect_stdout(said):
        assert remote_job.texture_task(job, logged.append) == 0
finally:
    textureagain.available, textureagain.texture_again = real
printed = said.getvalue().splitlines()
made = [textureagain.GLB, TEX, textureagain.TEXTURE_FILE]
assert json.loads(printed[-1].removeprefix("@@result ")) == {"mesh": "", "files": made}, printed[-1]
assert sorted(f.name for f in (job / "out").iterdir()) == sorted(made) and not (job / "work").exists(), "only what goes back, and its work cleared"
steps = [p.split(" ", 3) for p in printed if p.startswith("@@progress texture ")]
assert 20 < len(steps) < 40 and steps[0][3] == '"starting"' and steps[-1][2:] == ["0.4500", '"texture"'], (len(steps), steps[-1])
read_glb = meshclean._read_glb
meshclean._read_glb = lambda path, check=True: (_ for _ in ()).throw(AssertionError("read whole: a big one's geometry is more than the server holds"))
try:     # an untextured one's (a PLY of 1 face, against 2 back): checked without reading the geometry back
    textureagain.checked(server.MESHES / "baaaaaaaaaa2", job / "out")
    raise AssertionError("taken")
except textureagain.NotSame as e:
    assert "untextured mesh had 1" in str(e), e
meshclean._read_glb = read_glb
assert textureagain.checked(server.MESHES / "ffffffffffff", job / "out") == (job / "out" / textureagain.GLB, textureagain.Match()), "what the server takes"
# as a job of its own, where the tools aren't (this computer, unless it has them): it says so, for another machine
if not textureagain.available():
    job2 = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(job2), "--task", "texture"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and [ln for ln in r.stdout.splitlines() if not ln.startswith("@@")][-1] == f"FAILED: {textureagain.LACKED}", (r.stdout, r.stderr)
    assert textureagain.LACKED in str(compute.job_failed([ln for ln in r.stdout.splitlines() if not ln.startswith("@@")][-1])), "as the server reads it"
print("the machine's side OK")
shutil.rmtree(tmp, ignore_errors=True)
print("ALL TEXTURE JOB TESTS PASSED")
