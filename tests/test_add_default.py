#!/usr/bin/env python3
"""Photos added to a mesh by default, and what a remake keeps of the mesh before: which remakes add to the current
mesh's model (server.add_default()), a pool keeping the photos its mesh placed (hold_placed(), put_back_placed()), a
remake judged by the photos it keeps placed (lost_placed()), and a full solve giving way to the add when it loses the
mesh before's cameras (pipeline._resolve_or_add()). Offline: nothing is placed or meshed.

    python3 tests/test_add_default.py
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import struct
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-adddefault-")
os.environ["DATA_DIR"] = tmp

import incremental  # noqa: E402
import pipeline  # noqa: E402
import server  # noqa: E402

lines: list[str] = []
log = lines.append


def images_bin(names: list[str]) -> bytes:
    """COLMAP's images.bin of these photos, with no points."""
    return struct.pack("<Q", len(names)) + b"".join(struct.pack("<I7dI", i + 1, 1, 0, 0, 0, 0, 0, 5, 1) + n.encode() + b"\0" + struct.pack("<Q", 0)
                                                     for i, n in enumerate(names))


def model(d: pathlib.Path, names: list[str]) -> pathlib.Path:
    d.mkdir(parents=True)
    (d / "images.bin").write_bytes(images_bin(names))
    (d / "cameras.bin").write_bytes(struct.pack("<Q", 0))
    (d / "points3D.bin").write_bytes(struct.pack("<Q", 0))
    return d


try:
    server.init_db()
    now = time.time()
    pid, mid = "p" * 12, "a" * 12
    photos = server.PROJECTS / pid / "photos"
    photos.mkdir(parents=True)
    server.q("INSERT INTO projects(id,name,created,status,kind,mesh_id) VALUES(?,?,?,?,?,?)", pid, "P", now, "done", "boulder", mid, write=True)
    server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mid, "M", "mesh.glb", f"project:{pid}", now,
             server.MESH_RULES, write=True)
    d = server.MESHES / mid
    d.mkdir(parents=True)
    files = {f"{n}.jpg": [3, f"sha{n}"] for n in "abcd"}
    for n in files:
        (photos / n).write_bytes(b"jpg")

    def made(placed: str, pipeline_rec: dict | None = None, **more) -> None:
        (d / "cameras.json").write_text(json.dumps([{"name": f"{n}.jpg"} for n in placed]))
        (d / "inputs.json").write_text(json.dumps({"photos": {"files": files}, "pipeline": pipeline_rec or {"version": pipeline.PIPELINE_VERSION}, **more}))

    # ---- which remakes add to the current mesh's model
    made("abc")
    given = lambda extra="": {"photos": {"files": {**files, **{f"{n}.jpg": [3, f"sha{n}"] for n in extra}}}}  # noqa: E731
    assert server.add_default(pid, given(), log) is None, "no photo it wasn't made from: a rebuild places them all"
    assert server.add_default(pid, given("e"), log) == mid, "a new photo: added to its model"
    assert server.add_default(pid, None, log) is None
    lines.clear()
    changed = given("e")
    changed["photos"]["files"]["b.jpg"] = [3, "another"]
    assert server.add_default(pid, changed, log) is None and "b.jpg" in lines[-1], f"a photo it placed isn't the file it was: {lines}"
    gone = given("e")
    del gone["photos"]["files"]["c.jpg"]
    assert server.add_default(pid, gone, log) is None and "c.jpg" in lines[-1], "a photo it placed is gone"
    unplaced = given("e")
    del unplaced["photos"]["files"]["d.jpg"]
    assert server.add_default(pid, unplaced, log) == mid, "one it didn't place is gone: its cameras are all still of these photos"
    made("abc", {"version": pipeline.PIPELINE_VERSION - 1})
    assert server.add_default(pid, given("e"), log) is None and "older pipeline" in lines[-1]
    made("abc", collapsed={"n": 2})
    assert server.add_default(pid, given("e"), log) is None and "collapsed" in lines[-1]
    made("abc")
    (d / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": "global"}))
    assert server.add_default(pid, given("e"), log) is None and "global mapper" in lines[-1], "placed by the global mapper, unchecked"
    (d / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": "global", "consistent": {"first": {"ok": True}}}))
    assert server.add_default(pid, given("e"), log) == mid, "the global mapper's placing, checked"
    (d / pipeline.MAPPER_FILE).unlink()
    server.q("UPDATE meshes SET rules=? WHERE id=?", server.MESH_RULES - 1, mid, write=True)
    assert server.add_default(pid, given("e"), log) is None, "an old mesh: made again from scratch"
    server.q("UPDATE meshes SET rules=? WHERE id=?", server.MESH_RULES, mid, write=True)
    other = "b" * 12
    server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", other, "O", "mesh.glb", "project:x", now,
             server.MESH_RULES, write=True)
    (server.MESHES / other).mkdir()
    shutil.copy(d / "cameras.json", server.MESHES / other / "cameras.json")
    shutil.copy(d / "inputs.json", server.MESHES / other / "inputs.json")
    assert server.add_default(pid, given("e"), log, other) == other, "the mesh a capture was taken to add to, in place of the project's own"
    server.q("UPDATE meshes SET replaced_by=? WHERE id=?", mid, other, write=True)
    assert server.add_default(pid, given("e"), log, other) is None, "not one replaced since"
    print("which remakes add OK")

    # ---- a pool keeps the photos its mesh placed
    pdir = server.PROJECTS / pid
    sources = {"files": [{"file": f"{n}.jpg", "pooled_from": "h1", "url": f"u{n}"} for n in "abc"] + [{"file": "d.jpg"}]}
    (pdir / "sources.json").write_text(json.dumps(sources))
    made("abd")
    held = server.hold_placed(pdir, mid)
    assert sorted(held) == ["a.jpg", "b.jpg"], f"those its mesh placed that harvests gave it (d is its own): {held}"
    shutil.rmtree(photos)       # pooled again: the harvests have a, and a photo more, but not b now
    photos.mkdir()
    for n in "ae":
        (photos / f"{n}.jpg").write_bytes(b"jpg")
    (pdir / "sources.json").write_text(json.dumps({"files": [{"file": "a.jpg", "pooled_from": "h1"}, {"file": "e.jpg", "pooled_from": "h2"}]}))
    assert server.put_back_placed(pdir, held, log) == 1 and (photos / "b.jpg").is_file() and not (pdir / "placed-before").exists()
    back = {e["file"]: e for e in json.loads((pdir / "sources.json").read_text())["files"]}
    assert back["b.jpg"] == {"file": "b.jpg", "pooled_from": "h1", "url": "ub", "held": True} and "held" not in back["a.jpg"], back
    held = server.hold_placed(pdir, mid)
    (pdir / "sources.json").write_text(json.dumps({"files": [{"file": "a.jpg", "pooled_from": "h1"}, {"file": "b.jpg", "pooled_from": "h1"}]}))
    (photos / "b.jpg").unlink()      # pooled again, and then judged off-topic or a duplicate: not put back
    assert server.put_back_placed(pdir, held, log) == 0 and not (photos / "b.jpg").exists()
    server.q("UPDATE meshes SET rules=? WHERE id=?", server.MESH_RULES - 1, mid, write=True)
    assert server.hold_placed(pdir, mid) == {} and server.hold_placed(pdir, None) == {}, "nothing held for an old mesh, or none"
    server.q("UPDATE meshes SET rules=? WHERE id=?", server.MESH_RULES, mid, write=True)
    print("a pool keeping what its mesh placed OK")

    # ---- a remake judged by the photos it keeps placed
    new = "c" * 12
    (server.MESHES / new).mkdir()
    for n in "abcdefghij":
        (photos / f"{n}.jpg").write_bytes(b"jpg")

    def placed(mesh: str, names: str) -> None:
        (server.MESHES / mesh / "cameras.json").write_text(json.dumps([{"name": f"{n}.jpg"} for n in names]))

    placed(mid, "abcdefghij")
    placed(new, "abcdefghi" + "xyz")
    assert server.lost_placed(mid, new, photos) is None, "9 of 10: enough"
    placed(new, "abcdefgh" + "uvwxyz")
    assert server.lost_placed(mid, new, photos) == (8, 10), "8 of 10, however many more it places"
    (photos / "i.jpg").unlink()
    (photos / "j.jpg").unlink()
    assert server.lost_placed(mid, new, photos) is None, "the two it lacks weren't given to it"
    for n in "cdefgh":
        (photos / f"{n}.jpg").unlink()
    placed(new, "a")
    assert server.lost_placed(mid, new, photos) is None, "given under half of what the mesh before placed: another set of photos, not judged"
    # the mesh before's own cameras placed collapsed don't count for it (its record's names, with no kept model to read)
    for n in "abcdefghij":
        (photos / f"{n}.jpg").write_bytes(b"jpg")
    placed(new, "abcdefgh" + "uvwxyz")
    assert server.lost_placed(mid, new, photos) == (8, 10) and not server.mostly_collapsed(mid)
    rec_file = server.MESHES / mid / server.meshinputs.FILE
    rec = server.meshinputs.load(server.MESHES / mid) or {}
    rec_file.write_text(json.dumps({**rec, "collapsed": {"v": 2, "n": 2, "names": ["i.jpg", "j.jpg"]}}))
    assert server.misplaced_before(mid, new) == {"i.jpg", "j.jpg"}
    assert server.lost_placed(mid, new, photos) is None, "8 of the 8 it placed soundly"
    placed(new, "abcdefghi")
    assert server.fewer_placed(mid, new, photos) is None, "9 against its 8 placed soundly"
    placed(new, "abcdefg")
    assert server.fewer_placed(mid, new, photos) == (7, 8, 2), "7 against 8, its 2 collapsed left out of the count"
    # most of its photos placed collapsed: it's no measure of one made again (run_reconstruct()'s keep_better)
    rec_file.write_text(json.dumps({**rec, "collapsed": {"v": 2, "n": 5, "names": list("abcde")}}))
    assert server.mostly_collapsed(mid)
    rec_file.write_text(json.dumps(rec))
    print("judged by the photos kept placed OK")

    # ---- after an add past the growth gate: the full solve, or the add
    def work_with(solved: list[str], added: list[str], before: list[str]) -> pathlib.Path:
        work = pathlib.Path(tempfile.mkdtemp(dir=tmp))
        model(work / "kept" / "model", before)
        model(work / "sparse" / "0", solved)
        (work / "database.db").write_text("solved")
        (work / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": "full"}))
        model(work / pipeline.ADD_ASIDE / "sparse" / "0", added)
        (work / pipeline.ADD_ASIDE / "database.db").write_text("added")
        (work / pipeline.ADD_ASIDE / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": "add"}))
        (work / incremental.ADD_FILE).write_text(json.dumps({"kind": "resolve", "why": "grew"}))
        return work

    before = [f"{n}.jpg" for n in "abcdefghij"]
    work = work_with(before[:9] + ["n1.jpg", "n2.jpg"], before + ["n1.jpg"], before)
    got, n = pipeline._resolve_or_add(work, work / "sparse", work / "sparse" / "0", 11, log)
    assert n == 11 and got == work / "sparse" / "0" and not (work / pipeline.ADD_ASIDE).exists() and (work / "database.db").read_text() == "solved"
    assert json.loads((work / incremental.ADD_FILE).read_text())["kind"] == "resolve", "the full solve keeps 9 of its 10 cameras: kept"
    work = work_with(["a.jpg", "b.jpg"] + [f"n{i}.jpg" for i in range(30)], before + ["n1.jpg"], before)
    lines.clear()
    got, n = pipeline._resolve_or_add(work, work / "sparse", work / "sparse" / "0", 32, log)
    assert n == 11 and (work / "database.db").read_text() == "added" and json.loads((work / pipeline.MAPPER_FILE).read_text())["mapper"] == "add"
    assert (work / "resolved" / "database.db").read_text() == "solved" and not (work / pipeline.ADD_ASIDE).exists(), "the full solve set aside"
    rec = json.loads((work / incremental.ADD_FILE).read_text())
    assert rec["kind"] == "add" and rec["resolved"] == {"placed": 32, "placed_before": 2, "of": 10, "kept": "add"}, rec
    assert pipeline._was_added(work) and "only 2 of the 10" in lines[-1], lines
    print("the full solve or the add OK")

    # ---- the meshes that lack surface an older version had: listed while current, queued with that version to carry over
    import reconstruction  # noqa: E402
    server.LOST_LIST = pathlib.Path(tmp) / "lost.json"
    server.LOST_LIST.write_text(json.dumps({mid: {"before": other, "absent": 0.2}, other: {"before": "e" * 12, "absent": 0.1}, "f" * 12: {"before": mid, "absent": 0.3}}))
    assert server.lost_tier() == [{"mid": mid, "before": other, "absent": 0.2}], "not one replaced since, or gone"
    (d / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": "global"}))
    assert server.lost_tier() == [], "not one the global mapper placed unchecked: its photos are placed again"
    (d / pipeline.MAPPER_FILE).unlink()
    (d / reconstruction.FILE).write_bytes(b"kept")
    assert server.queue_kept([mid], "it lacks surface", carry=other) == {"queued": 1, "busy": 0, "unkept": 0}
    with server.jobs.mutex:
        job = [j for j in server.jobs.queue if j.get("type") == "from-cameras"][-1]
    assert job["mid"] == mid and job["carry"] == other and job["low"], job
    print("the lost-surface tier OK")

    # ---- pieces the rule hid that an older version showed: shown, as a change to the cleanup, once
    import meshclean  # noqa: E402
    pieces = [{"id": i, "faces": n, "area": 1.0, "density": 1.0} for i, n in enumerate((10, 5, 3, 2))]

    def cleanup(removed: list[int], automatic: list[int]) -> None:
        (d / meshclean.JSON_FILE).write_text(json.dumps({"created": now, "label_bytes": 2, "faces": 20, "primitives": [20], "pieces": pieces,
                                                         "automatic": automatic, "removed": removed}))
        (d / meshclean.FACES_FILE).write_bytes(struct.pack("<20H", *([0] * 10 + [1] * 5 + [2] * 3 + [3] * 2)))

    cleanup([1, 2, 3], [1, 2])      # 3 was hidden by hand
    lines.clear()
    assert server.show_pieces(mid, [1, 3, 9], "its older version showed them", log) == [1], "not one hidden by hand, or that isn't a piece"
    assert meshclean.load(d)["removed"] == [2, 3] and "1 piece the rule hid (5 faces) shown" in lines[-1], lines
    change = server.q("SELECT kind, mesh_id, what FROM changes ORDER BY id DESC LIMIT 1", one=True)
    assert change["kind"] == "cleanup" and change["mesh_id"] == mid and "shown" in change["what"], dict(change)
    assert server.show_pieces(mid, [1], "again", log) == [], "shown already"
    cleanup([1, 2, 3], [1, 2])
    server.SHOWN_BEFORE_LIST, server.SHOWN_BEFORE_DONE = pathlib.Path(tmp) / "shown.json", pathlib.Path(tmp) / "shown-done.json"
    server.SHOWN_BEFORE_LIST.write_text(json.dumps({mid: {"before": other, "faces": 20, "show": [2]}, other: {"before": "e" * 12, "faces": 20, "show": [1]},
                                                    "f" * 12: {"before": mid, "faces": 1, "show": [1]}}))
    assert server.show_before_existing() == 1 and meshclean.load(d)["removed"] == [1, 3]
    assert set(json.loads(server.SHOWN_BEFORE_DONE.read_text())) == {mid, other, "f" * 12}
    cleanup([1, 2, 3], [1, 2])      # hidden again by hand since: not shown a second time
    assert server.show_before_existing() == 0 and meshclean.load(d)["removed"] == [1, 2, 3]
    server.SHOWN_BEFORE_DONE.unlink()
    server.SHOWN_BEFORE_LIST.write_text(json.dumps({mid: {"before": other, "faces": 21, "show": [2]}}))
    assert server.show_before_existing() == 0 and meshclean.load(d)["removed"] == [1, 2, 3], "its cleanup isn't of the faces the list saw"
    print("pieces an older version showed OK")
    print("ALL ADD BY DEFAULT TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
