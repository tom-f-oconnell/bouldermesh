#!/usr/bin/env python3
"""Mesh timings (backend/timings.py): what a job log says of a reconstruction's tools, wherever it ran; the progress
tracker's step times; a mesh's own run in its project's log, for meshes made before timings were kept, or by a machine
before a restart or its approval; and the admin page's medians. Offline.

    python3 tests/test_timings.py
"""
from __future__ import annotations

import json
import shutil
import struct
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import progress  # noqa: E402
import timings  # noqa: E402
import steptimes  # noqa: E402
from steptimes import step_left  # noqa: E402

progress_left = lambda step: step_left(step)[1]  # noqa: E731

REMOTE = """remote: 25 MB ready for the machines that connect here, job c5b71fca3a12
remote: hal-2 (GPU) took it after 166 s
remote: running on hal with its GPU
== Finding people to ignore
-- ran 4 s, using 9 s of CPU
== COLMAP: feature extraction (internet-collection settings)
I1110 23:01:02 feature_extraction.cc:250] Processed file [1/39]
-- ran 45 s, using up to 18.7 GB of memory, 800 s of CPU
== COLMAP: matching
-- ran 5 s, using up to 0.3 GB of memory, 7 s of CPU
== COLMAP: sparse reconstruction (mapper)
-- ran 17 s, using up to 0.1 GB of memory, 18 s of CPU
-- ran 21 s, using up to 0.1 GB of memory, 22 s of CPU
== VGGT: placing the photos, as COLMAP's mapper placed only 4
VGGT: placing 9 photos linked by verified matches, on the GPU
VGGT: placed them in 64 s
== COLMAP: points from those placements, round 1 of 3 (up to 8° and 150 px off)
-- ran 3 s, using up to 0.1 GB of memory, 5 s of CPU
-- ran 10 s, using up to 0.1 GB of memory, 95 s of CPU
VGGT and COLMAP placed 9 photos
registered 9/39 images in the largest model
== OpenMVS: densify
-- ran 17 s, using up to 0.3 GB of memory, 319 s of CPU
== OpenMVS: texture mesh
23:00:08 [App     ] Mesh saved: 44517 vertices, 88883 faces (130ms)
-- ran 6 s, using up to 0.4 GB of memory, 99 s of CPU
remote: hal-2 finished in 5 min
cleanup: hiding 1 of 2 pieces, 0.57% of the faces; the mesh itself is unchanged
"""

# a machine reached over SSH says its address, or the kind of EC2 instance it is, and no wait
SSH = """remote: 10.0.0.7 (GPU), job 0a1b2c3d4e5f
remote: sent 31 MB in 4 s
== COLMAP: feature extraction (internet-collection settings)
-- ran 40 s, using up to 9.0 GB of memory, 300 s of CPU
registered 20/22 images in the largest model
== OpenMVS: texture mesh
08:36:45 [Mesh    ] Mesh 'scene_dense_mesh_texture.glb' saved: 716 vertices, 1431 faces (4s319ms)
-- ran 5 s, using up to 0.4 GB of memory, 9 s of CPU
remote: results back in 2 s
"""


def glb(d: Path, faces: int) -> None:
    """A mesh's folder, with a mesh.glb whose header says it has this many faces."""
    d.mkdir(parents=True, exist_ok=True)
    head = json.dumps({"accessors": [{"count": faces * 3}], "meshes": [{"primitives": [{"indices": 0}]}]}).encode()
    head += b" " * (-len(head) % 4)
    (d / "mesh.glb").write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(head)) + struct.pack("<II", len(head), 0x4E4F534A) + head)


tmp = Path(tempfile.mkdtemp(prefix="bouldermesh-timings-"))
try:
    # a job another machine ran, which VGGT placed
    p = timings.parse_log(REMOTE)
    assert (p["machine"], p["gpu"], p["waited"], p["photos_in"], p["placed"]) == ("hal-2", True, 166, 39, 9), p
    assert p["vggt_seconds"] == 64 + 3 + 10, "its own time and its rounds of points"
    assert [t["step"] for t in p["tools"]][:2] == ["Finding people to ignore", "COLMAP: feature extraction (internet-collection settings)"]
    assert p["tools"][1] == {"step": "COLMAP: feature extraction (internet-collection settings)", "seconds": 45, "cpu": 800, "peak_gb": 18.7}
    assert p["tools"][0] == {"step": "Finding people to ignore", "seconds": 4, "cpu": 9}, "no memory when too short to see"

    # the tracker's steps: when each began, and for how long it ran
    t = progress.Tracker([("download", "Download photos", 1), ("video", "YouTube", 1, True), ("features", "Find features", 1),
                          ("mapper", "Place cameras", 1)])
    t.update("download", 0.5)
    t.update("video", 0.1)
    time.sleep(0.2)
    t.update("features", 0.2)      # ends the download, not the video alongside it
    t.end("video")
    t.finish()
    steps = {s["key"]: s for s in t.snapshot()["steps"]}
    assert steps["download"]["seconds"] >= 0.2 and "started" in steps["features"] and "seconds" in steps["video"], steps
    assert "started" not in steps["mapper"] and "seconds" not in steps["mapper"], "never ran"

    # photos placed twice (GPU SIFT's, then the CPU's): each step counts its own runs, not the span from its first start
    # to its last end, which held the other steps between; while running again, how long since this run began
    t2 = progress.Tracker([("features", "Find features", 1), ("mapper", "Place cameras", 1), ("dense", "Densify", 1)])
    t2.update("features")
    time.sleep(0.1)
    t2.update("mapper")
    time.sleep(0.3)
    t2.update("features")       # placed again
    snap = {s["key"]: s for s in t2.snapshot()["steps"]}
    assert snap["features"]["run_started"] > snap["features"]["started"] + 0.35, snap["features"]
    assert progress_left(snap["features"]) < 0.1, "going since this run began"
    time.sleep(0.1)
    t2.update("mapper")
    time.sleep(0.1)
    t2.update("dense")
    t2.finish()
    snap = {s["key"]: s for s in t2.snapshot()["steps"]}
    assert 0.15 < snap["features"]["seconds"] < 0.35 and len(snap["features"]["runs"]) == 2, snap["features"]
    assert 0.35 < snap["mapper"]["seconds"] < 0.55 and "runs" not in snap["dense"], snap
    assert timings.record("", t2.snapshot(), 0, 1, "x", None, False)["steps"][0]["runs"] == snap["features"]["runs"]
    # records kept before that: mended from their tools' own times, once
    twice = {"steps": [{"key": "features", "seconds": 4527.3}, {"key": "matching", "seconds": 4876.9}, {"key": "dense", "seconds": 20}],
             "tools": [{"step": "COLMAP: feature extraction (x)", "seconds": 10}, {"step": "COLMAP: matching", "seconds": 380},
                       {"step": "COLMAP: sparse reconstruction (mapper)", "seconds": 3703},
                       {"step": "COLMAP: feature extraction (x)", "seconds": 398}, {"step": "COLMAP: matching", "seconds": 364},
                       {"step": "OpenMVS: densify", "seconds": 20}]}
    assert timings.repair_placing(twice) and not timings.repair_placing(twice), "once"
    assert [(s["key"], s["seconds"], s.get("runs")) for s in twice["steps"]] == [
        ("features", 408, [10, 398]), ("matching", 744, [380, 364]), ("dense", 20, None)], twice["steps"]
    assert not timings.repair_placing({"steps": [], "tools": [{"step": "COLMAP: feature extraction (x)", "seconds": 1}]}), "placed once"

    # a mesh's record: where it was made, what its tools took, and its steps' times
    rec = timings.record(REMOTE, t.snapshot(), 1000.0, 1400.0, "this server", "abc1234", True)
    assert rec["where"] == "hal-2" and rec["remote"] and rec["wall"] == 400 and rec["version"] == "abc1234"
    assert rec["tools_seconds"] == 4 + 45 + 5 + 17 + 21 + 3 + 10 + 17 + 6 and rec["cpu_seconds"] == 9 + 800 + 7 + 18 + 22 + 5 + 95 + 319 + 99
    assert rec["peak_gb"] == 18.7 and [s["key"] for s in rec["steps"]] == ["download", "video", "features"], rec["steps"]
    local = timings.record("== COLMAP: feature extraction\n-- ran 30 s, using 60 s of CPU\nregistered 30/31 images\n", None, 0, 90,
                           "this server", None, False)
    assert local["where"] == "this server" and local["vggt_seconds"] is None and local["waited"] is None and local["peak_gb"] is None
    timings.save(tmp, rec)
    assert timings.load(tmp) == json.loads(json.dumps(rec)) and timings.load(tmp / "nonesuch") is None

    # its harvest's time: the videos fetched beside the photos count once, and its last step, which only the
    # reconstruction's first ends, no longer than until that began (a wait for a machine comes after)
    keys = {"features", "mapper"}
    step = lambda key, a, b: {"key": key, "label": key, "state": "done", "started": a, "seconds": b - a}  # noqa: E731
    ran = {"steps": [step("find", 100, 160), step("download", 160, 700), step("video", 110, 720), step("diversity", 730, 4000),
                     step("features", 4000, 4100)]}
    got = timings.record(REMOTE, ran, 740.0, 5000.0, "this server", None, True, keys)
    assert got["harvest_seconds"] == 620 + 10 and got["wall"] == 4260 and "resumed" not in got, got["harvest_seconds"]
    assert timings.record(REMOTE, {"steps": ran["steps"][-1:]}, 740.0, 5000.0, "x", None, True, keys)["harvest_seconds"] is None
    # carried on after an interruption: all its tools' time, but not how long from start to finish
    got = timings.record("== COLMAP: matching\n-- ran 50 s, using 9 s of CPU\n-- carrying on\n" + REMOTE, ran, 740.0, 5000.0, "x", None, True, keys, True)
    assert got["resumed"] and got["wall"] is None and got["tools_seconds"] == 128 + 50, got["tools_seconds"]
    assert timings.summarize([got])[0]["wall_minutes"] is None

    # an old log, of a failed run and then one that saved a mesh: the last, with what the machine said first
    old = "harvest for 'x'\n== COLMAP: feature extraction (x)\n-- ran 99 s, using 9 s of CPU\nFAILED: too few\n-- trying again\n" + REMOTE
    run = timings.last_run(old)
    assert run.startswith("remote: 25 MB ready") and "-- ran 99 s" not in run and "finished in 5 min" in run, run
    assert timings.last_run("== COLMAP: feature extraction\n-- ran 3 s, using 1 s of CPU\nFAILED: x\n") is None, "no mesh saved"
    projects, meshes = tmp / "projects", tmp / "meshes"
    (projects / "p1").mkdir(parents=True)
    (projects / "p1" / "job.log").write_text(old)
    for mid in ("m1", "m2", "m3"):
        glb(meshes / mid, 88883)
    timings.save(meshes / "m3", {"already": True})
    rows = [{"id": "m1", "source": "project:p1", "created": 5000.0}, {"id": "m2", "source": "upload", "created": 1.0},
            {"id": "m3", "source": "project:p1", "created": 1.0}]
    assert timings.backfill(rows, projects, meshes) == 1 and timings.load(meshes / "m3") == {"already": True}
    back = timings.load(meshes / "m1")
    assert back["from_log"] and back["where"] == "hal-2" and back["ended"] == 5000 and back["wall"] is None and back["placed"] == 9
    assert timings.backfill(rows, projects, meshes) == 0, "once"

    # a mesh whose log goes on to a later run, of a mesh deleted since or one that failed: its own run's; and none for one
    # whose run isn't there, rather than another's
    (projects / "p2").mkdir()
    (projects / "p2" / "job.log").write_text(REMOTE + "done\n-- rebuilding\n" + SSH + "done\n== COLMAP: feature extraction (x)\n-- ran 7 s, using 1 s of CPU\n")
    glb(meshes / "older", 88883)
    glb(meshes / "other", 555)
    glb(meshes / "ssh", 1431)
    rows = [{"id": m, "source": "project:p2", "created": 9.0} for m in ("older", "other", "ssh")]
    assert timings.backfill(rows, projects, meshes) == 2 and timings.load(meshes / "other") is None
    its = timings.load(meshes / "older")
    assert (its["where"], its["placed"], its["tools_seconds"], its["faces"]) == ("hal-2", 9, 128, 88883), its
    its = timings.load(meshes / "ssh")
    assert (its["where"], its["remote"], its["gpu"], its["waited"]) == ("10.0.0.7", True, True, None), its
    assert (its["placed"], its["tools_seconds"], its["from_log"]) == (20, 45, True), its
    got = timings.record(SSH.replace("10.0.0.7 (GPU)", "EC2 g4dn.2xlarge"), None, 0, 90, "remote 1", None, True)
    assert got["where"] == "EC2 g4dn.2xlarge" and got["gpu"] is False and not timings.unseen(got), got

    # a mesh taken once its machine was approved, whose log since says nothing of its making: what the machine did is
    # further back, before others' lines; as it is for one a restart cut in two, from where its job was handed out
    held = REMOTE.split("cleanup: ")[0] + "waiting for a machine to mesh it on: meshed on hal-2, which waits for approval\n"
    since = "remote: taking what hal-2 made before it was approved\ndone\n"
    some = timings.record(since, None, 50.0, 60.0, "remote 1", "abc1234", True)
    some["faces"] = 88883
    assert timings.unseen(some) and some["tools_seconds"] == 0, "nothing of it in what was logged since"
    assert not timings.look_back({**some, "faces": 12}, held + since) and not timings.look_back({**some, "faces": None}, held + since)
    assert timings.look_back(some, held + SSH + since) and not timings.unseen(some), some
    assert (some["where"], some["tools_seconds"], some["photos_in"], some["wall"], some["started"]) == ("hal-2", 128, 39, None, 50.0), some
    a, b = REMOTE.split("== OpenMVS: densify\n")
    up = "remote: taking up job c5b71fca3a12 from before the restart (running on hal-2)\n"
    cut = "== COLMAP: feature extraction (x)\n-- ran 99 s, using 9 s of CPU\nremote: disco finished in 4 min\n" + a + "-- rebuilding\n"
    some = timings.record(up + "== OpenMVS: densify\n" + b, None, 50.0, 60.0, "next: A Climb", None, True)
    some["faces"] = 88883
    assert timings.unseen(some) and some["tools_seconds"] == 23, some
    assert timings.look_back(some, cut + up + "-- rebuilding\n" + up + "== OpenMVS: densify\n" + b), some
    assert (some["where"], some["waited"], some["tools_seconds"], some["resumed"]) == ("hal-2", 166, 128, True), some
    assert not timings.unseen(timings.record("", None, 0, 1, "this server", None, False)), "made here"
    (tmp / "a.log").write_text(cut + "a line it doesn't read\n")
    assert timings.gist(tmp / "a.log") == "".join(x for x in cut.splitlines(True) if x.startswith(("==", "-- ran", "remote", "VGGT: placed", "registered"))
                                                 or " saved: " in x) and timings.gist(tmp / "none") == ""
    print("a mesh's own run in its log OK")

    # the admin page's medians, by what made them and how many photos went in
    recs = [rec, {**rec, "tools_seconds": 300, "ended": 2000}, local, {**local, "photos_in": 85}, back]
    rows = timings.summarize(recs)
    assert [(r["where"], r["photos"], r["n"]) for r in rows] == [("hal-2", "20-40", 3), ("this server", "20-40", 1),
                                                                 ("this server", "80+", 1)], rows
    assert rows[0]["vggt"] == 3 and rows[0]["waited"] == 166 and rows[0]["wall_minutes"] == round(400 / 60, 1) and rows[0]["from_log"] == 1
    assert [r["n"] for r in timings.summarize(recs, since=1500)] == [2], "only those since"
    # a mesh's size from its GLB's header, and the summary's medians of it and of photos placed
    gl = json.dumps({"accessors": [{"count": 30}, {"count": 9}], "meshes": [{"primitives": [{"indices": 0}, {"indices": 1}]}]}).encode()
    gl += b" " * (-len(gl) % 4)
    (tmp / "sized").mkdir()
    (tmp / "sized" / "mesh.glb").write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(gl)) + struct.pack("<II", len(gl), 0x4E4F534A) + gl)
    assert timings.face_count(tmp / "sized") == 13 and timings.face_count(tmp / "nonesuch") is None
    rows = timings.summarize([{**rec, "faces": 100, "placed": 10}, {**rec, "faces": 300, "placed": 20}])
    assert rows[0]["faces"] == 200 and rows[0]["placed"] == 15, rows
    print("sizes OK")

    # a step's time left counts down from when it last moved on, rather than growing while its tool says nothing
    now = 10_000.0
    tex = {"state": "running", "started": now - 17 * 60, "frac": 0.6, "frac_at": now - 60}
    left, going = step_left(tex, now)
    assert going == 17 * 60 and abs(left - (16 * 60 * 0.4 / 0.6 - 60)) < 1e-6, left
    later, _ = step_left(tex, now + 300)
    assert abs(later - (left - 300)) < 1e-6, "counting down"
    assert step_left(tex, now + 3600)[0] is None, "later than its pace said, and no usual time"
    assert step_left({**tex, "typical": 2 * 3600}, now + 3600)[0] == 2 * 3600 - (17 * 60 + 3600), "then its usual time"
    steady = {"state": "running", "started": now - 600, "frac": 0.5, "frac_at": now - 5}
    assert abs(step_left(steady, now)[0] - (595 - 5)) < 1e-6
    assert step_left({"state": "running", "started": now - 600, "frac": 0.5}, now)[0] == 600, "an old snapshot: its pace to now"
    # a change held back by the 0.5 s between saves is saved once that's up, not lost; and a machine's step times taken up
    saved = []
    t3 = progress.Tracker([("texture", "Texture", 1)], save=saved.append)
    t3.update("texture", 0.3)
    t3.update("texture", 0.6)
    assert json.loads(saved[-1])["steps"][0]["frac"] == 0.3
    time.sleep(0.8)
    assert json.loads(saved[-1])["steps"][0]["frac"] == 0.6, "the last of a burst saved"
    t3.times("texture", 1000.0, 1500.0)
    st = t3.snapshot()["steps"][0]
    assert st["started"] == 1000.0 and st["frac_at"] > 1500.0, st
    t4 = progress.Tracker([("texture", "Texture", 1)])
    t4.update("texture", 0.3)
    t4.times("texture", 1000.0, time.time() + 5)
    assert t4.snapshot()["steps"][0]["frac_at"] > time.time(), "a later frac_at from the machine kept"
    import compute  # noqa: E402
    t5 = progress.Tracker([("texture", "Texture", 1)])
    for line in ("@@progress texture 0.6000", "@@times texture 1234.5 1300.0"):
        assert compute.follow(line, t5, lambda m: (_ for _ in ()).throw(AssertionError(m))) is None
    assert t5.snapshot()["steps"][0]["started"] == 1234.5
    # where its next report will be, for the page's bar between a tool's silent milestones
    import pipeline  # noqa: E402
    t6 = progress.Tracker([("texture", "Texture", 1)])
    watch = pipeline._phases(t6, "texture", (r"Initialized views \d+ \(([\d.]+)%", 0, 0.05),
                             (r"Assigning the best view .*completed", 0.05, 0.6), (r"Generating texture atlas .*completed", 0.6, 0.97))
    watch("Initialized views 10 (50.00%, 26s, ETA 18s)...")
    st = t6.snapshot()["steps"][0]
    assert st["frac"] == 0.025 and st["upto"] == 0.05, st
    watch("Initialized views 185 (100%, 56s667ms)")
    assert t6.snapshot()["steps"][0]["upto"] == 0.6, "views done: the next report is the faces' views'"
    watch("15:40:23 [ScnTextr] Assigning the best view to each face completed: 4058811 faces, 283400 patches (17m656ms)")
    st = t6.snapshot()["steps"][0]
    assert st["frac"] == 0.6 and st["upto"] == 0.97, st
    watch("08:52:33 [ScnTextr] Generating texture atlas and image completed: 88995 patches")
    assert "upto" not in t6.snapshot()["steps"][0], "the last phase ended: nothing to come"
    t7 = progress.Tracker([("texture", "Texture", 1)])
    for line in ("@@progress texture 0.6000", "@@times texture 1234.5 1300.0 0.9700"):
        compute.follow(line, t7, print)
    assert t7.snapshot()["steps"][0]["upto"] == 0.97
    compute.follow("@@times texture 1234.5 1300.0", t7, print)       # an older machine's
    print("time left OK")

    # ---- a step's first guess (expect(): its "typical" till it ends), and one that won't be run (skip()): left out of the
    # whole's percent, and run after all if it's reported on
    t8 = progress.Tracker([("splat_place", "Place its frames", 5), ("splat_read", "Read its frames", 1), ("splat", "Fit its splat", 9)], save=saved.append)
    for key, seconds in (("splat_place", 993), ("splat_read", 119.4), ("splat", 1562), ("nothing", 5)):
        t8.expect(key, seconds)
    snap = t8.snapshot()
    assert [st.get("typical") for st in snap["steps"]] == [993.0, 119.4, 1562.0] and snap["overall"] == 0, snap
    assert steptimes.job_left(snap) == 993 + 119.4 + 1562, "a job's time left from its guesses alone"
    before = len(saved)
    t8.skip("splat_place", "not needed")
    assert len(saved) == before + 1 and json.loads(saved[-1])["steps"][0]["state"] == "skipped", "said at once"
    assert json.loads(saved[-1])["steps"][0]["detail"] == "not needed"
    t8.update("splat_read", 0.5, "finding the people in its frames: frame 400/800")
    snap = t8.snapshot()
    assert [st["state"] for st in snap["steps"]] == ["skipped", "running", "pending"] and snap["overall"] == 5.0, snap
    assert "typical" not in snap["steps"][0] and snap["steps"][1]["typical"] == 119.4
    t8.update("splat", 0.25, "step 5000 of 20000, 800000 blobs")
    snap = t8.snapshot()
    assert [st["state"] for st in snap["steps"]] == ["skipped", "done", "running"] and "typical" not in snap["steps"][1], snap
    assert snap["steps"][1]["seconds"] is not None and snap["overall"] == 32.5, snap
    t8.finish()
    assert [st["state"] for st in t8.snapshot()["steps"]] == ["skipped", "done", "done"] and t8.snapshot()["overall"] == 100
    t9 = progress.Tracker([("splat_place", "Place its frames", 5), ("splat", "Fit its splat", 9)])
    t9.skip("splat_place")
    t9.update("splat_place", 0.1, "finding what each frame shows: frame 10/100")      # placed again after all
    assert [st["state"] for st in t9.snapshot()["steps"]] == ["running", "pending"]
    t9.update("splat", 0.1)
    t9.skip("splat_place")      # one that ran isn't skipped
    assert [st["state"] for st in t9.snapshot()["steps"]] == ["done", "running"]
    print("a tracker's guesses and skipped steps OK")
    print("ALL TIMINGS TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
