#!/usr/bin/env python3
"""Packing meshes' textures tighter on machines (server.run_repack() and around it): which meshes are packed by
themselves (viewer.repack_faces), the job sent and what comes back put in place, waiting when no machine takes it,
a failure not tried again by itself until the mesh changes, and the admin page's action. In-process: the machine is a
stub that runs remote_job.py --task repack here. Needs xatlas, numpy and Pillow.

    python3 tests/test_repack_jobs.py
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-repack-")
os.environ["DATA_DIR"] = tmp

import compute  # noqa: E402
import pullwork  # noqa: E402
import server  # noqa: E402
import texrepack  # noqa: E402

if not texrepack.available():
    print("xatlas, numpy or Pillow not installed: skipping")
    sys.exit(0)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

server.init_db()
q = server.q
packs: list[str] = []
server.queue_pack = lambda mid, urgent=False: packs.append(mid)


def write_glb(path: pathlib.Path, n: int) -> None:
    """A GLB of n x n (at most 8) patches of 2 faces each, scattered over a 256-pixel texture (tex_0.png beside it)."""
    P, uv, I = [], [], []
    for a in range(n):
        for b in range(n):
            base = len(P)
            P += [(a, b, 0), (a + 1, b, 0), (a, b + 1, 0), (a + 1, b + 1, 0)]
            uv += [((8 + 30 * a + dx) / 256, (8 + 30 * b + dy) / 256) for dx, dy in ((0, 0), (10, 0), (0, 10), (10, 10))]
            I += [(base, base + 1, base + 2), (base + 1, base + 3, base + 2)]
    blob = bytearray()
    views, accessors = [], []
    for values, kind, comp, target in ((np.asarray(P, "<f4"), "VEC3", 5126, 34962), (np.asarray(uv, "<f4"), "VEC2", 5126, 34962),
                                       (np.asarray(I, "<u4").ravel(), "SCALAR", 5125, 34963)):
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": values.nbytes, "target": target})
        blob += values.tobytes()
        a = {"bufferView": len(views) - 1, "componentType": comp, "count": len(values), "type": kind}
        if kind == "VEC3":
            a["min"], a["max"] = values.min(0).tolist(), values.max(0).tolist()
        accessors.append(a)
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
         "images": [{"uri": "tex_0.png"}], "samplers": [{}], "textures": [{"source": 0, "sampler": 0}],
         "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}], "bufferViews": views, "accessors": accessors,
         "buffers": [{"byteLength": len(blob)}]}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    y, x = np.mgrid[0:256, 0:256]
    Image.fromarray(np.stack([(x + c * 40) % 256 for c in range(3)], -1).astype(np.uint8)).save(path.parent / "tex_0.png")


def mesh(mid: str, n: int, source: str = "project:p1") -> pathlib.Path:
    d = server.MESHES / mid
    d.mkdir(parents=True)
    write_glb(d / "mesh.glb", n)
    q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, f"Mesh {mid}", "mesh.glb", source, 1.0, write=True)
    return d


sent: list[tuple] = []
prios: list = []
machine = {"mode": "work"}


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None):
    """A machine that connects here, as a stub: the job's files laid out and remote_job.py run on them."""
    sent.append((kind, sorted(files), args, label, version, same))
    prios.append(getattr(pullwork._prio, "value", None))
    if machine["mode"] == "lacks":
        raise RuntimeError(f"FAILED: {texrepack.LACKED}, which packs textures")
    if machine["mode"] == "away":
        raise compute.ComputeUnavailable("no machine has asked this server for work in the last 3 minutes")
    job = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    for name, src in files.items():
        (job / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, job / name)
    (job / "task.json").write_text(json.dumps({**args, "slow": False}))
    r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(job), "--task", kind], capture_output=True, text=True, timeout=600)
    if machine["mode"] == "fail" or r.returncode:
        raise RuntimeError("the job failed: FAILED: xatlas went wrong" + ("" if machine["mode"] == "fail" else r.stdout[-2000:] + r.stderr[-2000:]))
    for line in r.stdout.splitlines():
        compute.follow(line, tracker, log) if tracker else None
    return {}, job


server.MACHINES.task = task
server.MACHINES.connected = lambda: True
server.settings().update({"viewer.repack_faces": 100})

big, small, upload = mesh("aaaaaaaaaaaa", 8), mesh("bbbbbbbbbbbb", 3), mesh("cccccccccccc", 8, "upload")
todo, done = server.repack_candidates(100)
assert todo == ["aaaaaaaaaaaa"] and done == 0, "only meshes made here of at least the setting's faces (128 and 18 faces)"

# a new mesh this big: queued, sent with its GLB and textures, put in place, its copies packed again
server.maybe_repack("bbbbbbbbbbbb")
assert server._repacks.empty(), "too small"
server.maybe_repack("aaaaaaaaaaaa")
assert server._repacks.get_nowait()[-1] == "aaaaaaaaaaaa" and server._repack_state["aaaaaaaaaaaa"]["status"] == "queued"
stamp0 = texrepack.stamp(big / "mesh.glb")
assert not server.run_repack("aaaaaaaaaaaa")
kind, files, args, label, version, same = sent[-1]
assert (kind, files, label, version) == ("repack", ["mesh/mesh.glb", "mesh/tex_0.png"], "textures: aaaaaaaaaaaa", server.REPACK_SCRIPT), sent[-1]
assert args == {"slow": True, "mesh": stamp0}, args
assert same["rules"] == texrepack.VERSION
assert prios[-1] == pullwork.PRIO_BACKFILL, "too few pixels to be grouped: with other backfill"
st = server._repack_state["aaaaaaaaaaaa"]
assert st["status"] == "done" and st["frac"] == 1.0 and st["share"] < 0.5, st
assert texrepack.images_of(big / "mesh.glb") == ["tex_0-tight.png"] and texrepack.packed(big) and not packs
assert "packed tighter" in (big / "texrepack.log").read_text()
server.repack_ended("aaaaaaaaaaaa")
assert packs == ["aaaaaaaaaaaa"] and "aaaaaaaaaaaa" not in server._repack_busy, "its copies once it's done"
assert server.repack_candidates(100) == ([], 1), "packed now"
assert not server.run_repack("aaaaaaaaaaaa") and len(sent) == 1, "packed already: not sent again"
print("packing a new mesh OK")

# no machine: waits, to be tried again; a failure: not tried again by itself until its mesh changes
n = len(sent)
server._texturing_again.add("bbbbbbbbbbbb")      # its textures to be made anew: waits for that, nothing sent
assert server.run_repack("bbbbbbbbbbbb") is True and len(sent) == n and server._repack_state["bbbbbbbbbbbb"]["status"] == "waiting for its texturing"
assert server.run_repack("bbbbbbbbbbbb") is True and (small / "texrepack.log").read_text().count("waiting while it's textured again") == 1
# one of a tier's, which may wait days for a machine: not waited for until a machine has it
server._texture_again_state["bbbbbbbbbbbb"] = {"low": True, "status": "waiting for a machine"}
assert not server.texturing_soon("bbbbbbbbbbbb")
server._texture_again_state["bbbbbbbbbbbb"].update(machine="hal-2")
assert server.texturing_soon("bbbbbbbbbbbb")
server._texture_again_state.pop("bbbbbbbbbbbb")
server._texturing_again.discard("bbbbbbbbbbbb")
assert not server.texturing_soon("bbbbbbbbbbbb")
machine["mode"] = "away"
assert server.run_repack("bbbbbbbbbbbb") is True and server._repack_state["bbbbbbbbbbbb"]["status"] == "queued"
assert not (small / "texture-before").exists()
machine["mode"] = "lacks"     # a machine whose image can't: not the mesh's failure, so for another, or that one later
assert server.run_repack("bbbbbbbbbbbb") is True and server._repack_state["bbbbbbbbbbbb"]["status"] == "queued"
assert "bbbbbbbbbbbb" not in server._repack_failed and "hasn't what packs textures" in server._repack_state["bbbbbbbbbbbb"]["error"]
machine["mode"] = "fail"
assert server.run_repack("bbbbbbbbbbbb") is False and server._repack_state["bbbbbbbbbbbb"]["status"] == "failed"
assert "FAILED" in (small / "texrepack.log").read_text() and texrepack.images_of(small / "mesh.glb") == ["tex_0.png"]
assert server.repack_candidates(10) == ([], 1), "failed as it is: left alone"
write_glb(small / "mesh.glb", 4)     # textured again, say
assert server.repack_candidates(10)[0] == ["bbbbbbbbbbbb"], "changed since: tried again"
print("waiting and failing OK")

# the admin page: any mesh with a GLB, whatever its size or source; what it shows
machine["mode"] = "work"
try:
    server.admin_repack({"ids": "cccccccccccc nothere12345"})
    raise AssertionError("a mesh that isn't there queued")
except ValueError as e:
    assert "nothere12345" in str(e), e
server._repack_failed["cccccccccccc"] = [1, 2]
assert "queued 1 mesh" in server.admin_repack({"ids": "cccccccccccc, cccccccccccc"})["result"]
assert "cccccccccccc" not in server._repack_failed and server._repack_state["cccccccccccc"]["why"] == "asked for"
while not server._repacks.empty():
    server._repacks.get_nowait()
assert not server.run_repack("cccccccccccc") and texrepack.packed(upload)
server._repack_busy.clear()
p = server.repack_progress()
assert p["faces"] == 100 and p["packed"] == 1 and p["busy"] == 0 and [r["mid"] for r in p["recent"]][:1] == ["cccccccccccc"], p
server.settings().update({"viewer.repack_faces": 10})
p = server.repack_progress()
assert p["busy"] == 1 and server._repacks.get_nowait()[-1] == "bbbbbbbbbbbb", "lowered: the rest queued"
print("the admin page OK")

# meshes whose textures are to be grouped by place go first, the biggest first, and their jobs before other backfill
while not server._repacks.empty():
    server._repacks.get_nowait()
server._repack_busy.clear()
server._repack_rank.update({"aaaaaaaaaaaa": (1, -5_000_000), "bbbbbbbbbbbb": (0, -2_000_000), "cccccccccccc": (0, -9_000_000)})
for mid in ("aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"):
    server.queue_repack(mid, "test")
assert [server._repacks.get_nowait()[-1] for _ in range(3)] == ["cccccccccccc", "bbbbbbbbbbbb", "aaaaaaaaaaaa"]
assert pullwork.PRIO_TEST < server.PRIO_GROUPING < server.PRIO_BODY < pullwork.PRIO_BACKFILL
server._repack_failed.clear()
server.run_repack("bbbbbbbbbbbb")
assert prios[-1] == server.PRIO_GROUPING, prios
server.repack_ended("bbbbbbbbbbbb")
assert "bbbbbbbbbbbb" not in server._repack_rank, "worked out again next time"
print("grouping first OK")
print("ALL REPACK JOB TESTS PASSED")
