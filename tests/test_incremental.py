#!/usr/bin/env python3
"""Adding photos to a mesh's kept model (backend/incremental.py): the gates that call for a full re-solve instead, with
what each measured; photos linked and joined to a model; the pipeline's side of an add (pipeline._add_photos()),
which leaves work/ as placing every photo would have, or as if nothing had been tried; and an add that places none of
its photos making nothing (incremental.NothingPlaced), on a machine or here. Offline: COLMAP and pycolmap
stand in. The add itself, through pycolmap, is tried in the machines' image (README, "Adding photos to a model").

    python3 tests/test_incremental.py
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import incremental  # noqa: E402
import pipeline  # noqa: E402
from progress import Tracker  # noqa: E402

# ---- the gates
due = incremental.resolve_due
d = due(40, 40, 3, 3, 0, 43, {"ok": True}, {"ok": True})
assert not d["due"] and d["gate"] is None and d["measured"]["growth"] == 0.075 and d["measured"]["placed_share"] == 1.0, d
assert due(40, 40, 25, 21, 0, 61, None, None)["gate"] == "growth", "grown by more than half since the last full solve"
assert due(40, 60, 10, 4, 0, 44, None, None)["gate"] == "placed_share", "under half of 6 or more linked new photos placed"
assert not due(40, 60, 5, 1, 0, 41, None, None)["due"], "too few tried to judge by"
assert due(40, 60, 2, 2, 11, 42, None, None)["gate"] == "joined", "new photos joined but left out"
assert not due(100, 150, 2, 2, 5, 102, None, None)["due"], "under a tenth of those placed"
assert due(40, 60, 2, 2, 0, 42, {"ok": False, "why": "x"}, {"ok": True})["gate"] == "check", "passed before, fails now"
assert not due(40, 60, 2, 2, 0, 42, {"ok": False, "why": "x"}, {"ok": False})["due"], "failed before as well"
print("gates OK")

# ---- photos linked and joined to a model
ids = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}
link = {1: {2: 50}, 2: {1: 50, 3: 30}, 3: {2: 30}, 4: {5: 40}, 5: {4: 40}}
assert incremental.linked_to(["b", "c", "d"], {"a"}, ids, link) == ["b"]
assert incremental.joined(["b", "c", "d"], {"a"}, ids, link) == ["b", "c"], "through another photo"
print("links OK")

# ---- the pipeline's side: an add, a re-solve, or none to be had
with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    images, mesh = td / "photos", td / "mesh"
    images.mkdir()
    mesh.mkdir()
    real_add, real_unpack = incremental.add, pipeline.reconstruction.unpack

    def unpack(mesh_dir, dest):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "build.json").write_text(json.dumps({"extract": {"args": [], "device": "gpu"}, "mapper": {"mapper": "incremental"}}))
        return {}
    pipeline.reconstruction.unpack = unpack
    try:
        for outcome in ("add", "resolve", "unavailable", "failed", "none"):
            work = td / f"work-{outcome}"
            (work / "sparse").mkdir(parents=True)

            def add(kept, unpacked, images_, masks, work_, log, colmap, run, gpu, threads=0):
                (work_ / "database.db").write_bytes(b"db")
                (work_ / "sparse" / "0").mkdir(parents=True, exist_ok=True)
                if outcome == "resolve":
                    raise incremental.Resolve({"kind": "resolve", "why": "grown", "decision": {"gate": "growth"}})
                if outcome == "unavailable":
                    raise incremental.Unavailable("no pycolmap")
                if outcome == "failed":
                    raise ValueError("Check failed")
                if outcome == "none":
                    return {"kind": "none", "why": "no photos it doesn't have"}
                return {"kind": "add", "added": 3, "placed": 2, "decision": {"due": False, "gate": None}}
            incremental.add = add
            said = []
            got = pipeline._add_photos(mesh, images, None, work, said.append, Tracker([("add", "add", 1)]), False)
            rec = json.loads((work / incremental.ADD_FILE).read_text()) if (work / incremental.ADD_FILE).exists() else None
            if outcome == "add":
                assert got["kind"] == "add" and rec["kind"] == "add", (got, rec)
                assert all(pipeline._finished(work, s) for s in ("features", "matching", "mapper", "rest", "sift-judged"))
                assert json.loads((work / pipeline.MAPPER_FILE).read_text())["mapper"] == "add"
                assert json.loads((work / pipeline.EXTRACT_FILE).read_text())["device"] == "gpu", "as the mesh's features were made"
                assert (work / "database.db").exists() and (work / "sparse" / "0").is_dir()
            else:
                assert got is None and not pipeline._finished(work, "features"), outcome
                assert not (work / "database.db").exists() and not any((work / "sparse").iterdir()), "as if nothing was tried"
                assert (rec or {}).get("kind") == {"resolve": "resolve", "unavailable": "unavailable", "failed": "failed"}.get(outcome), (outcome, rec)
                assert any("placing every photo" in s or "FULL RE-SOLVE" in s for s in said), said

        # an add that places none of its photos makes nothing, where its caller takes that (skip_unplaced)
        for placed, skip in ((0, True), (2, True), (0, False)):
            work, out = td / f"work-skip-{placed}-{skip}", td / f"out-skip-{placed}-{skip}"
            (work / "sparse").mkdir(parents=True)
            pipeline._finish(work, "people")

            def add(kept, unpacked, images_, masks, work_, log, colmap, run, gpu, threads=0):
                (work_ / "database.db").write_bytes(b"db")
                (work_ / "sparse" / "0").mkdir(parents=True, exist_ok=True)
                return {"kind": "add", "added": 3, "placed": placed, "old_lost": [], "decision": {"due": False, "gate": None}}
            incremental.add = add
            said = []
            try:
                pipeline.reconstruct_colmap_openmvs(images, work, out, said.append, False, add_to=mesh, skip_unplaced=skip)
                raise AssertionError("placed no camera at all: it can't make a mesh")
            except incremental.NothingPlaced as e:
                assert placed == 0 and skip, (placed, skip)
                assert e.record["added"] == 3 and e.record["placed"] == 0 and not out.exists(), e.record
                assert any("none of the 3 photo(s) added to its model could be placed" in s for s in said), said
            except RuntimeError as e:   # the stand-in model places nothing, so making the mesh goes no further
                assert (placed, skip) != (0, True) and "could be registered" in str(e), (placed, skip, e)
        assert pipeline._placed_none(work) is not None, "the add's record says none placed"
        (work / incremental.ADD_FILE).write_text(json.dumps({"kind": "add", "added": 3, "placed": 0, "resolved": {"kept": "add"}}))
        assert pipeline._placed_none(work)["resolved"] == {"kept": "add"}, "the full solve a gate asked for set aside: the add's model"
        for rec in ({"kind": "resolve", "added": 3, "placed": 0}, {"kind": "none", "added": 0}, {"kind": "add", "added": 3, "placed": 1}):
            (work / incremental.ADD_FILE).write_text(json.dumps(rec))
            assert pipeline._placed_none(work) is None, rec
        (work / incremental.ADD_FILE).unlink()
        assert pipeline._placed_none(work) is None
    finally:
        incremental.add, pipeline.reconstruction.unpack = real_add, real_unpack
print("the pipeline's side OK")

# ---- a machine's add that placed nothing, taken back on the server: its masks, and no mesh
with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    back, project, out = td / "back", td / "project", td / "meshes" / "m"
    (back / "masks").mkdir(parents=True)
    (back / "masks" / "c.jpg.png").write_bytes(b"png")
    project.mkdir()
    import compute  # noqa: E402
    try:
        compute.take_results(back, out, project, {"mesh": "", "unplaced": {"kind": "add", "added": 1, "placed": 0}})
        raise AssertionError("nothing made: it says so")
    except incremental.NothingPlaced as e:
        assert e.record["added"] == 1 and (project / "masks" / "c.jpg.png").is_file() and not out.exists()
    try:
        compute.take_results(back, out, project, {"mesh": ""})
        raise AssertionError("no mesh named, nor nothing placed")
    except RuntimeError as e:
        assert not isinstance(e, incremental.NothingPlaced) and "didn't send back" in str(e), e
print("taken back from a machine OK")

# ---- on the machine (remote_job.py): told by task.json, and its result says nothing was made
import contextlib  # noqa: E402
import io  # noqa: E402

import remote_job  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    job = pathlib.Path(td) / "job"
    (job / "photos").mkdir(parents=True)
    (job / "kept").mkdir()
    given_skip: list[bool] = []

    def none_placed(images, work, out_dir, log, use_gpu=False, internet=False, tracker=None, add_to=None, kept=None, carry=None,
                    skip_unplaced=False):
        given_skip.append(skip_unplaced)
        assert add_to == job / "kept" and kept is None
        if skip_unplaced:
            raise incremental.NothingPlaced({"kind": "add", "added": 2, "placed": 0})
        raise RuntimeError("made again, as before")
    real = (pipeline.reconstruct, sys.argv)
    pipeline.reconstruct, sys.argv = none_placed, ["remote_job.py", str(job)]
    try:
        for task, code in (({"unplaced_ok": True}, 0), ({}, 1)):
            (job / "task.json").write_text(json.dumps(task))
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                assert remote_job.main() == code, task
            last = printed.getvalue().strip().splitlines()[-1]
            if code == 0:
                assert json.loads(last[len("@@result "):]) == {"mesh": "", "unplaced": {"kind": "add", "added": 2, "placed": 0}}, last
            else:
                assert last == "FAILED: made again, as before", last
        assert given_skip == [True, False], given_skip
    finally:
        pipeline.reconstruct, sys.argv = real
print("on the machine OK")
print("ALL INCREMENTAL TESTS PASSED")
