#!/usr/bin/env python3
"""What a machine hands back with a reconstruction it ran out of memory for (checkpoint.py): what goes, by what's done
and how fast its link is; unpacking it as the next machine's work/, at the same path or another; and the server
putting it in the job's input. And remote_job.py handing a job back so. Offline, no COLMAP.

    python3 tests/test_checkpoint.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="bouldermesh-checkpoint-"))
os.environ["DATA_DIR"] = str(TMP / "data")
sys.path.insert(0, str(ROOT / "backend"))
import checkpoint  # noqa: E402

MB = 2**20


def job_dir(name: str, dense: bool, dense_seconds: int | None = 1800) -> Path:
    """A job's folder as a machine has it partway: placed and levelled, and densified if dense."""
    job = TMP / name
    work = job / "work"
    (work / "finished").mkdir(parents=True)
    (work / "sparse" / "0").mkdir(parents=True)
    (work / "sparse" / "0" / "points3D.bin").write_bytes(b"p" * 1000)
    (work / "database.db").write_bytes(b"d" * 2000)
    (work / "level.json").write_text(json.dumps({"model": str(work / "sparse" / "0"), "report": None}))
    (work / "interrupted_sparse0").mkdir()
    (job / "masks").mkdir()
    (job / "masks" / "a.jpg.png").write_bytes(b"mask")
    steps = ["people", "features", "matching", "mapper", "level"]
    if dense:
        steps += ["undistort", "import", "dense"]
        (work / "dense" / "images").mkdir(parents=True)
        (work / "dense" / "images" / "a.jpg").write_bytes(b"u" * 500)
        (work / "scene_dense.ply").write_bytes(b"x" * 3000)
        (work / "scene_dense.mvs").write_bytes(b"m" * 100)
        (work / "depth0000.dmap").write_bytes(b"z" * 5000)
        (work / "scene_dense_mesh.ply").write_bytes(b"half")
        if dense_seconds:
            (work / checkpoint.DENSE_TIME).write_text(json.dumps({"seconds": dense_seconds}))
    for s in steps:
        (work / "finished" / s).touch()
    return job


def names(tar_path: Path) -> set[str]:
    with tarfile.open(tar_path) as tar:
        return {m.name for m in tar.getmembers() if m.isfile()}


said: list[str] = []
log = said.append

# nothing placed yet: nothing sent
job = TMP / "early"
(job / "work" / "finished").mkdir(parents=True)
(job / "work" / "finished" / "features").touch()
assert checkpoint.make(job / "work", job / "out", log) is None and not (job / "out").exists()

# placed, not densified: the placing and the masks; nothing that's begun after; what an interrupted run left out
job = job_dir("placed", dense=False)
path = checkpoint.make(job / "work", job / "out", log)
got = names(path)
assert {"work/database.db", "work/level.json", "work/sparse/0/points3D.bin", "work/finished/level", "masks/a.jpg.png",
        checkpoint.NOTE} <= got and not any("interrupted" in n for n in got), got

# densified, on a fast link: its point cloud and undistorted photos too, but not its depth maps or a half-made mesh
job = job_dir("dense-fast", dense=True)
path = checkpoint.make(job / "work", job / "out", log, {"up": 50e6, "down": 100e6})
got = names(path)
assert {"work/scene_dense.ply", "work/scene_dense.mvs", "work/dense/images/a.jpg", "work/finished/dense"} <= got, got
assert not any(n.endswith(".dmap") or "scene_dense_mesh" in n or n == "work/finished/mesh" for n in got), got
assert "sent" in said[-2], said[-2:]

# what's quicker to make again than to send isn't sent: a big cloud on a slow link, against a few minutes of densifying
ok, why = checkpoint.worth_sending(4 * 2**30, {"up": 2e6, "down": 10e6}, 30 * 60)
assert not ok and "about 43 min to send and fetch" in why and "making it again about 30 min" in why, why
assert checkpoint.worth_sending(4 * 2**30, {"up": 50e6, "down": 100e6}, 30 * 60)[0]
assert not checkpoint.worth_sending(4 * 2**30, None, 30 * 60)[0], "an unknown link is taken to be slow"
assert checkpoint.worth_sending(100 * MB, None, 30 * 60)[0]
assert checkpoint.worth_sending(4 * 2**30, None, None)[0], "how long it took unknown: sent"
real = checkpoint.worth_sending
checkpoint.worth_sending = lambda n, link, s: (False, "slow")
try:
    job = job_dir("dense-slow", dense=True)
    got = names(checkpoint.make(job / "work", job / "out", log))
finally:
    checkpoint.worth_sending = real
assert "work/database.db" in got and not any(n.startswith(("work/dense/", "work/scene")) for n in got), got
assert not {"work/finished/undistort", "work/finished/import", "work/finished/dense"} & got, "to be done again"

# over MAX: densifying's output left out, or with a placing alone over it, nothing
saved = checkpoint.MAX
checkpoint.MAX = 4000
try:
    job = job_dir("dense-big", dense=True)
    got = names(checkpoint.make(job / "work", job / "out", log, {"up": 50e6}))
    assert "work/database.db" in got and "work/scene_dense.ply" not in got, got
    checkpoint.MAX = 1000
    job = job_dir("placing-big", dense=False)
    assert checkpoint.make(job / "work", job / "out", log) is None
finally:
    checkpoint.MAX = saved
print("what's sent OK")

# the next machine: at the same path, all of it as it was sent
src = job_dir("same-src", dense=True)
path = checkpoint.make(src / "work", src / "out", log, {"up": 50e6})
dest = TMP / "same-dest"
dest.mkdir()
os.replace(path, dest / checkpoint.FILE)
note_work = str(src / "work")
shutil.rmtree(src / "work")
assert checkpoint.restore(dest, src / "work", log)
assert (src / "work" / "scene_dense.ply").exists() and (src / "work" / "finished" / "dense").exists()
assert not (dest / checkpoint.FILE).exists() and (dest / "masks" / "a.jpg.png").read_bytes() == b"mask"
assert json.loads((src / "work" / "level.json").read_text())["model"] == note_work + "/sparse/0"
assert "and its dense point cloud" in said[-1], said[-1]
# at another path: paths the steps recorded made its own, and the cloud, which names its photos by path, dropped
src = job_dir("other-src", dense=True)
path = checkpoint.make(src / "work", src / "out", log, {"up": 50e6})
dest = TMP / "other-dest"
dest.mkdir()
os.replace(path, dest / checkpoint.FILE)
assert checkpoint.restore(dest, dest / "work", log)
assert json.loads((dest / "work" / "level.json").read_text())["model"] == str(dest / "work" / "sparse" / "0")
assert (dest / "work" / "database.db").exists() and (dest / "work" / "finished" / "level").exists()
assert not (dest / "work" / "scene_dense.ply").exists() and not (dest / "work" / "dense").exists()
assert not (dest / "work" / "finished" / "dense").exists() and not (dest / "work" / "finished" / "undistort").exists()
assert not checkpoint.restore(TMP / "nothing-here", TMP / "nothing-here" / "work", log), "none: nothing done"
print("carrying on from it OK")

# the server: put in the job's input, in place of one it had
inp = TMP / "input.tar"
with tarfile.open(inp, "w") as tar:
    for n, data in (("photos/a.jpg", b"jpeg"), ("task.json", b"{}"), (checkpoint.FILE, b"old")):
        f = TMP / "member"
        f.write_bytes(data)
        tar.add(f, arcname=n)
src = job_dir("attach-src", dense=False)
out = checkpoint.make(src / "work", src / "out", log)
size = checkpoint.attach(out, inp)
assert size == inp.stat().st_size
with tarfile.open(inp) as tar:
    assert [m.name for m in tar.getmembers()] == ["photos/a.jpg", "task.json", checkpoint.FILE]
    assert tar.extractfile(checkpoint.FILE).read() == out.read_bytes()
    assert tar.extractfile("photos/a.jpg").read() == b"jpeg"
not_one = TMP / "not-one.tar"
with tarfile.open(not_one, "w") as tar:
    tar.add(TMP / "member", arcname="out/mesh.glb")
assert checkpoint.attach(not_one, inp) is None
print("put in the job's input OK")

# remote_job.py: a tool killed for memory where a machine with more has been about: what's done written, and the job
# handed back saying how much memory it needs; with none bigger, failed as before, nothing written
import diagnostics  # noqa: E402
import pipeline  # noqa: E402
import remote_job  # noqa: E402

job = job_dir("remote", dense=False)
(job / "photos").mkdir()
(job / "task.json").write_text(json.dumps({"most_memory_gb": 128.0}))
(job / "link.json").write_text(json.dumps({"up": 50e6}))


def killed(*a, **k):
    e = diagnostics.ToolFailed("DensifyPointCloud", -9, None, 2)
    e.peak_gb = 25.0
    raise e


real = (pipeline.reconstruct, pipeline.memory_free_gb, sys.argv)
pipeline.reconstruct = killed
try:
    import contextlib
    import io
    for free, want in ((28.0, "needs_mem_gb=42"), (127.0, None)):
        pipeline.memory_free_gb = lambda free=free: free
        sys.argv = ["remote_job.py", str(job)]
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            assert remote_job.main() == 1
        last = printed.getvalue().strip().splitlines()[-1]
        assert last.startswith("FAILED: ") and ((want in last) if want else "needs_mem_gb" not in last), last
        assert (job / "out" / checkpoint.FILE).exists() == bool(want), want
        (job / "out" / checkpoint.FILE).unlink(missing_ok=True)
finally:
    pipeline.reconstruct, pipeline.memory_free_gb, sys.argv = real
print("handed back from remote_job.py OK")
print("ALL CHECKPOINT TESTS PASSED")
