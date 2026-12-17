"""Offline tests of the pipeline's control flow and progress parsing, with COLMAP/OpenMVS stubbed out.

Run: python3 tests/test_pipeline.py
"""
import json, os, pathlib, struct, sys, tempfile, time, types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
os.environ["VGGT_FALLBACK"] = "0"      # VGGT stays out of it, whatever this machine has, unless a test stands it in
import occlusion
import pipeline
import pullwork
from climbs.common import Cancelled
from progress import Tracker

# most of these tests' photos are stand-ins of a byte, which no model can read, and a reconstruction whose people can't
# be found fails (it went on without masks before): in those the people finder finds none
_write_masks = occlusion.write_masks


def write_masks(images, out, *a, **k):
    photos = [f for f in images.iterdir() if f.is_file()] if images.is_dir() else []
    return _write_masks(images, out, *a, **k) if any(f.stat().st_size > 16 for f in photos) else {}


occlusion.available, occlusion.write_masks = (lambda: True), write_masks

# the incremental mapper's tests below run as on a machine with no COLMAP 4, whatever this one has; the global
# mapper's own tests (near the end) stand it in
pipeline.COLMAP4 = None

# ---- progress, from lines as COLMAP and OpenMVS print them
t = Tracker(pipeline.steps() if pipeline.real_pipeline_ready() else [(k, k, 1) for k in
            ("features", "matching", "mapper", "undistort", "dense", "mesh", "texture")])
frac = lambda key: next(s["frac"] for s in t.snapshot()["steps"] if s["key"] == key)
detail = lambda key: next(s["detail"] for s in t.snapshot()["steps"] if s["key"] == key)

w = pipeline._phases(t, "features", (r"Processed file \[(\d+)/(\d+)\]", 0, 1))
w("I20261030 07:44:04.486254   105 feature_extraction.cc:254] Processed file [18/72]")
assert frac("features") == 0.25, frac("features")
w("  Name:            yt_05c6e817_001.jpg")
assert frac("features") == 0.25, "other lines must not move it"

w = pipeline._matching(t)
w("I20261030 07:44:25.833164   107 feature_matching.cc:231] Matching block [1/2, 1/2]")
assert frac("matching") == 0 and detail("matching") == "block 1 of 4", (frac("matching"), detail("matching"))
w("I20261030 07:48:14.438452   107 feature_matching.cc:231] Matching block [2/2, 1/2]")
assert frac("matching") == 0.5, frac("matching")
w("I20261120 21:15:16.901552   266 pairing.cc:214] Processing block [2/2, 2/2]")     # COLMAP 4.2.1's
assert frac("matching") == 0.75, frac("matching")
w = pipeline._matching(t)
w("I20261204 15:28:44.044898   209 pairing.cc:430] Processing block [3/30]")      # matches_importer's (nearpairs.py)
assert detail("matching") == "block 3 of 30", detail("matching")      # (the bar never goes back)

w = pipeline._mapper(t, 72)
w("Registering image #47 (18)")
assert frac("mapper") == 0.25 and "18 of 72" in detail("mapper"), detail("mapper")
w("Registering image #39 (3)")   # a new model starts over: the bar stays put
assert frac("mapper") == 0.25, frac("mapper")
w("I20261120 21:15:36.754166   322 incremental_pipeline.cc:620] Registering image #6 (num_reg_frames=36)")     # COLMAP 4.2.1's
assert frac("mapper") == 0.5, frac("mapper")

w = pipeline._geometric(t)
w("Estimated depth-maps 16 (50.00%, 2s, ETA 1m)...")
assert abs(frac("dense") - 0.225) < 1e-6, frac("dense")
w("Geometric-consistent estimated depth-maps 33 (100.00%, 9s, ETA 0ms)...")
assert abs(frac("dense") - 0.65) < 1e-6, frac("dense")
w("Geometric-consistent estimated depth-maps 1 (10.00%, 1s, ETA 9s)...")      # the second pass
assert abs(frac("dense") - 0.67) < 1e-6, frac("dense")
w("Fused depth-maps 33 (100.00%, 2s)")
assert frac("dense") == 1, frac("dense")
t1 = Tracker([("dense", "dense", 1)])
w = pipeline._geometric(t1, passes=1)       # GEOMETRIC_ITERS: one pass is the whole of that phase
w("Geometric-consistent estimated depth-maps 33 (50.00%, 9s, ETA 9s)...")
assert abs(t1.snapshot()["steps"][0]["frac"] - 0.65) < 1e-6, t1.snapshot()
assert pipeline.MVS24_DENSIFY[-2:] == ["--geometric-iters", "1"], pipeline.MVS24_DENSIFY
# no region of interest guessed, so nothing of the rock is cropped (as in 2.3)
assert pipeline.MVS24_DENSIFY[:4] == ["--estimate-roi", "0", "--crop-to-roi", "0"], pipeline.MVS24_DENSIFY
assert pipeline.MVS24_MESH[:2] == ["--crop-to-roi", "0"], pipeline.MVS24_MESH

w = pipeline._phases(t, "mesh", (r"Points inserted \d+ \(([\d.]+)%", 0, 0.5), (r"Points weighted \d+ \(([\d.]+)%", 0.5, 0.9))
w("Points inserted 600000 (50.00%, 3s, ETA 3s)...")
assert frac("mesh") == 0.25, frac("mesh")
w = pipeline._phases(t, "texture", (r"Assigning the best view .*completed", 0.3, 0.6))
w("18:47:25 [App     ] Assigning the best view to each face completed: 139254 faces (8s500ms)")
assert frac("texture") == 0.6, frac("texture")
# the image's patched TextureMesh at verbosity 3: a count for each long stage, packing's weighed by the work left
tt = Tracker([("texture", "Texture", 1)])
ft = lambda: tt.snapshot()["steps"][0]["frac"]
w = pipeline._phases(tt, "texture", *pipeline.TEXTURE_PHASES)
w("\tview labeling optimized (1h2m)")
assert ft() == 0.3, ft()
w("Leveled patch borders 300 (30.00%, 1m, ETA 2m)...")
assert abs(ft() - (0.5 + 0.12 * 0.3)) < 1e-9, ft()
w("Packed patches 500000 (50.00%, 1h, ETA 1h)...")
assert abs(ft() - (0.66 + 0.26 * 0.75)) < 1e-9, ft()
assert ["--verbosity", "3"] == pipeline.texture_args(pathlib.Path("/nonexistent"), pathlib.Path("/nonexistent"), [])[-2:]
_none = pathlib.Path("/nonexistent")
assert "--patch-packing-heuristic" not in pipeline.texture_args(_none, _none, [], faces=pipeline.FAST_PACK_FACES - 1)
_big = pipeline.texture_args(_none, _none, [], faces=pipeline.FAST_PACK_FACES)
assert _big[_big.index("--patch-packing-heuristic") + 1] == "300", "big meshes: the quickest packing, repacked by xatlas after"
assert os.environ.get("OPENMVS_THREADS_FILE") == pipeline.THREADS_FILE
print("progress parsing OK")


# ---- a mapper abort falls back on the models it finished
class Stop(Exception):
    pass


def model(sparse: pathlib.Path, name: str, n: int) -> None:
    d = sparse / name
    d.mkdir(parents=True)
    (d / "images.bin").write_bytes(struct.pack("<Q", n))


def run_with_mapper(attempts: list, tmp: pathlib.Path, n: int = 8) -> tuple[list[str], list[list[str]]]:
    """reconstruct_colmap_openmvs(), with each mapper attempt leaving models {name: n} behind.

    An attempt fails if it says "abort": True. Stops at levelling the model, raising Stop with the
    model it was given.
    """
    images, work, logged, seen = tmp / "images", tmp / "work", [], []
    images.mkdir()
    for i in range(n):
        (images / f"{i}.jpg").write_bytes(b"x")
    attempts = list(attempts)

    def fake_run(cmd, cwd, log, watch=None):
        if cmd[1] == "mapper":
            seen.append(cmd)
            attempt = attempts.pop(0)
            for name, n in attempt["models"].items():
                model(work / "sparse", name, n)
            if attempt.get("abort"):
                raise RuntimeError("colmap exited with -6")
        if cmd[1] == "model_orientation_aligner":
            raise Stop(cmd[cmd.index("--input_path") + 1])
    run, pipeline._run, pipeline.COLMAP = pipeline._run, fake_run, "colmap"
    try:
        pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, False)
    finally:
        pipeline._run = run
    return logged, seen


def stops_at(attempts: list, n: int = 8) -> str:
    with tempfile.TemporaryDirectory() as td:
        try:
            run_with_mapper(attempts, pathlib.Path(td), n)
        except Stop as e:
            return str(e)
    raise AssertionError("should have carried on to levelling the model")


ABORT = {"abort": True}
# a retry succeeds: its model is used, and each attempt had its own seed
with tempfile.TemporaryDirectory() as td:
    try:
        run_with_mapper([{**ABORT, "models": {"0": 5}}, {"models": {"0": 30}}], pathlib.Path(td))
        raise AssertionError("should have carried on")
    except Stop as e:
        assert str(e).endswith("sparse/0"), e
assert stops_at([{**ABORT, "models": {"0": 25}}, {"models": {"0": 3}}]).endswith("aborted0-0"), \
    "a larger model from an aborted attempt should win"
# every attempt aborts: the best of what they finished is used
assert stops_at([{**ABORT, "models": {"0": 3}}, {**ABORT, "models": {"0": 20}}, {**ABORT, "models": {"0": 7}}]).endswith("aborted1-0")
# only too-small models
with tempfile.TemporaryDirectory() as td:
    try:
        run_with_mapper([{**ABORT, "models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
        raise AssertionError("too small a model should fail")
    except RuntimeError as e:
        assert "only 2 image(s)" in str(e), e
# ending with too little gets another seed too, because the mapper can throw away a model it had grown
assert stops_at([{"models": {"0": 3}}, {"models": {"0": 23}}]).endswith("sparse/0")
assert stops_at([{"models": {"0": 2}}, {"models": {"0": 1}}, {"models": {"0": 9}}]).endswith("sparse/0")
assert stops_at([{"models": {"0": 9}}]).endswith("sparse/0"), "enough first time shouldn't try again"


def mapper_command() -> list[str]:
    """The mapper's command line, as reconstruct_colmap_openmvs() runs it."""
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / "images").mkdir()

        def fake_run(cmd, cwd, log, watch=None):
            if cmd[1] == "mapper":
                raise Stop(cmd)
        saved = pipeline._run, pipeline.COLMAP
        pipeline._run, pipeline.COLMAP = fake_run, "colmap"
        try:
            pipeline.reconstruct_colmap_openmvs(pathlib.Path(td) / "images", pathlib.Path(td) / "work", pathlib.Path(td) / "out",
                                                lambda s: None, False)
        except Stop as e:
            return e.args[0]
        finally:
            pipeline._run, pipeline.COLMAP = saved
    raise AssertionError("no mapper run")


cmd = mapper_command()     # models after the first are kept down to what a mesh needs, not COLMAP's own least of 10
assert cmd[cmd.index("--Mapper.min_model_size") + 1] == str(pipeline.MIN_REGISTERED) == "6", cmd
with tempfile.TemporaryDirectory() as td:
    try:
        run_with_mapper([{"models": {"0": 2}}, {"models": {"0": 3}}, {"models": {}}], pathlib.Path(td))
        raise AssertionError("too small a model should fail")
    except RuntimeError as e:
        assert "only 3 image(s)" in str(e), e
print("mapper abort OK")

# placing many fewer than it was given, an area can have another seed tried too (more seeds, under retry_below of the
# photos), and the model placing most is kept; by default none is (meshopts.MAPPER)
import meshopts  # noqa: E402

assert stops_at([{"models": {"0": 13}}], 20).endswith("sparse/0"), "no more seeds by default"
with meshopts.using({"retry_below": 0.75, "more": 1}):
    assert stops_at([{"models": {"0": 13}}, {"models": {"0": 19}}], 20).endswith("sparse/0"), "13 of 20: another seed, which placed 19"
    assert stops_at([{"models": {"0": 13}}, {"models": {"0": 9}}], 20).endswith("aborted0-0"), "the first placed more: it's kept"
    assert stops_at([{"models": {"0": 13}}, {**ABORT, "models": {"0": 4}}], 20).endswith("aborted0-0"), "an abort then isn't a failure"
    assert stops_at([{"models": {"0": 16}}], 20).endswith("sparse/0"), "16 of 20 is enough"
with meshopts.using({"retry_below": 0, "more": 3}):
    assert stops_at([{"models": {"0": 13}}], 20).endswith("sparse/0"), "off"
with meshopts.using({"retry_below": 0.9, "more": 2}):
    assert stops_at([{"models": {"0": 13}}, {"models": {"0": 17}}, {"models": {"0": 15}}], 20).endswith("aborted1-0"), \
        "two more seeds under 90%, the best of three kept"
assert meshopts.given() is None, "only inside using()"
print("mapper's other seeds OK")


# ---- the photos the mapper left out, tried again against its finished model: those placed join it; failing keeps it
def place_rest(placed_after=None, fails=None):
    """The mapper places 6 of 10; image_registrator then places placed_after in all (or fails, if fails is the step).
    Returns what was logged, the tools run after the mapper, and the model levelling was given."""
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        images, work, logged, ran = tmp / "images", tmp / "work", [], []
        images.mkdir()
        for i in range(10):
            (images / f"{i}.jpg").write_bytes(b"x")

        def fake_run(cmd, cwd, log, watch=None):
            name = cmd[1]
            if name in ("image_registrator", "bundle_adjuster"):
                ran.append(name)
                if name == fails:
                    raise RuntimeError("colmap exited with 1")
                if name == "image_registrator" and placed_after:
                    (pathlib.Path(cmd[cmd.index("--output_path") + 1]) / "images.bin").write_bytes(struct.pack("<Q", placed_after))
                    assert cmd[cmd.index("--input_path") + 1].endswith("sparse/0") and "--Mapper.abs_pose_min_num_inliers" in cmd, cmd
            if name == "mapper":
                model(work / "sparse", "0", 6)
            if name == "model_orientation_aligner":
                given = cmd[cmd.index("--input_path") + 1]
                raise Stop(given, vggt_place_count(pathlib.Path(given)), (work / "mapper_0").is_dir())
        saved = pipeline._run, pipeline.COLMAP
        pipeline._run, pipeline.COLMAP = fake_run, "colmap"
        try:
            with meshopts.using({"retry_below": 0, "more": 0}):
                pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, False)
            raise AssertionError("didn't reach levelling")
        except Stop as e:
            return logged, ran, e.args
        finally:
            pipeline._run, pipeline.COLMAP = saved


def vggt_place_count(m):
    return pipeline.vggt_place.count(m, "images")


logged, ran, (given, n, kept) = place_rest(placed_after=9)
assert ran == ["image_registrator", "bundle_adjuster"] and given.endswith("sparse/0") and n == 9 and kept, (ran, given, n, kept)
assert any("placed 3 more of them" in s for s in logged) and any("registered 9/10 images" in s for s in logged), logged
logged, ran, (given, n, kept) = place_rest(placed_after=6)
assert ran == ["image_registrator"] and n == 6 and not kept and any("none of them could be placed" in s for s in logged), (ran, logged)
logged, ran, (given, n, kept) = place_rest(fails="image_registrator")
assert n == 6 and not kept and any("placing the rest failed" in s for s in logged), logged
print("placing the rest OK")


# ---- when the mapper places too few, VGGT's placements (refined by COLMAP) are another model to choose from
def with_vggt(why=None, placed=None, fails=None):
    """vggt_place standing in: unavailable for why, or placing that many photos as sparse/vggt, or raising fails."""
    calls = []

    def place(colmap, db, images, out, work, log, run):
        calls.append((db, images, out, work))
        if fails:
            raise fails
        model(out.parent, out.name, placed)
        return placed
    v = pipeline.vggt_place
    saved = v.unavailable, v.place, v.too_small, v.capacity
    v.unavailable, v.place, v.too_small, v.capacity = (lambda: why), place, (lambda n: None), (lambda: ("cuda", 20))
    return calls, saved


def restore(saved):
    v = pipeline.vggt_place
    v.unavailable, v.place, v.too_small, v.capacity = saved


calls, saved = with_vggt(placed=12)
try:
    assert stops_at([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS).endswith("sparse/vggt")
    db, images, out, work = calls[0]
    assert db.name == "database.db" and out == work.parent / "sparse" / "vggt" and work.name == "vggt", calls
    calls.clear()
    assert stops_at([{"models": {"0": 9}}]).endswith("sparse/0") and not calls, "enough placed: no VGGT"
finally:
    restore(saved)
calls, saved = with_vggt(placed=4)          # VGGT's model is too small as well: fails as before
try:
    with tempfile.TemporaryDirectory() as td:
        try:
            run_with_mapper([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
            raise AssertionError("too small a model should fail")
        except RuntimeError as e:
            assert "only 4 image(s)" in str(e), e
finally:
    restore(saved)
crash = pipeline.vggt_place.RoundFailed({"round": 1, "of": 3, "angle": 8, "px": 150, "points_before": 0, "photos": 10,
                                         "why": "colmap crashed with SIGABRT (signal 6)"})
for why, fails, said in (("no CUDA GPU is visible", None, "but not here: no CUDA GPU is visible"),
                         (None, RuntimeError("only 1 photo(s) share verified matches"), "placing them with VGGT failed: only 1"),
                         (None, crash, "FALLBACK: vggt_round: round 1 of VGGT's placing failed (colmap crashed")):
    calls, saved = with_vggt(why=why, fails=fails)
    try:
        with tempfile.TemporaryDirectory() as td:
            try:
                run_with_mapper([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
                raise AssertionError("too small a model should fail")
            except RuntimeError as e:
                assert "only 2 image(s)" in str(e), e
            fell = pathlib.Path(td) / "work" / pipeline.FALLBACKS_FILE
            if fails is crash:      # a round that failed is recorded with what it was, beside the mesh's other fallbacks
                got = json.loads(fell.read_text())
                assert [(f["step"], f["round"], f["angle"]) for f in got] == [("vggt_round", 1, 8)] and said[10:] in f"FALLBACK: {got[0]['step']}: {got[0]['why']}"[10:], got
    finally:
        restore(saved)
calls, saved = with_vggt(fails=Cancelled())     # stopping the job stops it, rather than being taken for a failure
try:
    with tempfile.TemporaryDirectory() as td:
        try:
            run_with_mapper([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
            raise AssertionError("should have been stopped")
        except Cancelled:
            pass
finally:
    restore(saved)
# a GPU too small for VGGT hands the job back when VGGT is needed (remote_job.py's HAND_BACK), with the GPU it needs in
# its error for the server (pullwork.HANDED_BACK); VGGT not needed, the job goes on as before; without HAND_BACK,
# without VGGT, recorded so (below)
calls, saved = with_vggt(placed=12)
pipeline.vggt_place.too_small = lambda n: "its GPU has 8192 MB in all, and VGGT may need 9300 MB"
try:
    pipeline.HAND_BACK = True
    with tempfile.TemporaryDirectory() as td:
        try:
            run_with_mapper([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
            raise AssertionError("should have been handed back")
        except pipeline.NeedsBiggerGPU as e:
            assert not calls and pullwork.HANDED_BACK.search(f"FAILED: {e}")[1] == str(e.need_mb) and e.need_mb >= 7600, e
    assert stops_at([{"models": {"0": 9}}]).endswith("sparse/0"), "enough placed: no VGGT, so nothing handed back"
finally:
    pipeline.HAND_BACK = False
    restore(saved)


def short_of_memory(e="only 7149 MB of GPU memory is free, and it needs 7600"):
    def capacity():
        raise pipeline.vggt_place.Unavailable(e)
    return capacity


# a big GPU whose memory others keep: waited for (VGGT_WAIT), then handed back too, or without HAND_BACK (the server's
# own meshing) the mesh is made without VGGT and recorded so (VGGT_SKIPPED, its pipeline record's vggt_skipped: the
# admin page's tier); VGGT turned off on purpose isn't recorded
wait = pipeline.VGGT_WAIT
for hand_back in (True, False):
    calls, saved = with_vggt(placed=12)
    pipeline.vggt_place.capacity, pipeline.VGGT_WAIT, pipeline.HAND_BACK = short_of_memory(), 0, hand_back
    try:
        with tempfile.TemporaryDirectory() as td:
            try:
                run_with_mapper([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
                raise AssertionError("too small a model should fail, or the job be handed back")
            except pipeline.NeedsBiggerGPU as e:
                assert hand_back and "only 7149 MB" in str(e) and not calls, e
            except RuntimeError as e:
                assert not hand_back and "only 2 image(s)" in str(e) and not calls, e
                work = pathlib.Path(td) / "work"
                got = json.loads((work / pipeline.FALLBACKS_FILE).read_text())
                assert [f["step"] for f in got] == [pipeline.VGGT_SKIPPED] and "only 7149 MB" in got[0]["why"], got
                rec = pipeline.write_record(work, pathlib.Path(td) / "out", None)
                assert "only 7149 MB" in pipeline.vggt_tier(rec), rec
    finally:
        pipeline.HAND_BACK, pipeline.VGGT_WAIT = False, wait
        restore(saved)
calls, saved = with_vggt(why="VGGT_FALLBACK=0")
try:
    with tempfile.TemporaryDirectory() as td:
        try:
            run_with_mapper([{"models": {"0": 2}}] * pipeline.MAPPER_ATTEMPTS, pathlib.Path(td))
        except RuntimeError:
            pass
        assert not (pathlib.Path(td) / "work" / pipeline.FALLBACKS_FILE).exists(), "turned off: not recorded"
finally:
    restore(saved)
assert pipeline.vggt_tier({"vggt_skipped": None}) is None and pipeline.vggt_tier(None) is None
assert pipeline.vggt_place.need_mb(30) == pullwork.gpu_need_mb("reconstruct", 30), "the same need, both sides"
print("VGGT placing OK")


# ---- people masks reach every step that can use them, and only cost the masking if they fail
def commands_with(write_masks, setup=None, check=None) -> tuple[list[list[str]], list[str]]:
    """The commands a reconstruction runs. setup(tmp) runs before it, and check(tmp) after."""
    with tempfile.TemporaryDirectory() as td:
        tmp, cmds, logged = pathlib.Path(td), [], []
        images, work = tmp / "images", tmp / "work"
        images.mkdir()
        for i in range(8):
            (images / f"{i}.jpg").write_bytes(b"x")
        if setup:
            setup(tmp)

        def fake_run(cmd, cwd, log, watch=None):
            cmds.append(cmd)
            if cmd[1] == "mapper":
                model(work / "sparse", "0", 8)
            if cmd[1] == "image_undistorter":
                (work / "dense" / "images").mkdir(parents=True)
            if "DensifyPointCloud" in cmd[0]:
                (work / "scene_dense.ply").write_bytes(b"ply")
            if "ReconstructMesh" in cmd[0]:
                (work / "scene_dense_mesh.ply").write_bytes(b"ply")
        saved = pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available, occlusion.write_masks
        pipeline._run, pipeline.COLMAP, pipeline._mvs = fake_run, "colmap", lambda name: name
        occlusion.available, occlusion.write_masks = (lambda: True), write_masks
        try:
            pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, False)
        finally:
            pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available, occlusion.write_masks = saved
        if check:
            check(tmp)
        return cmds, logged


def by_tool(cmds, name):
    return next(c for c in cmds if name in c[:2])


cmds, _ = commands_with(lambda *a, **k: {})
assert "--ImageReader.mask_path" in by_tool(cmds, "feature_extractor"), cmds
for tool in ("DensifyPointCloud", "TextureMesh"):
    c = by_tool(cmds, tool)
    assert c[c.index("--ignore-mask-label") + 1] == "0", c
assert "--mask-path" in by_tool(cmds, "DensifyPointCloud")
mask_dir = by_tool(cmds, "feature_extractor")[by_tool(cmds, "feature_extractor").index("--ImageReader.mask_path") + 1]
assert mask_dir.endswith("/masks") and "/work/" not in mask_dir, "kept next to the photos, as work/ is deleted"


def legacy(tmp):    # masks from before they were kept, in work/
    (tmp / "work" / "masks").mkdir(parents=True)
    (tmp / "work" / "masks" / "0.jpg.png").write_bytes(b"m")


def moved(tmp):
    assert (tmp / "masks" / "0.jpg.png").read_bytes() == b"m" and not (tmp / "work" / "masks").exists()


commands_with(lambda *a, **k: {}, setup=legacy, check=moved)


def failing(*a, **k):
    raise OSError("no network")


try:    # people that can't be found fail the job: a mesh made without masks has them in its surface for good
    commands_with(failing)
    raise AssertionError("a reconstruction went on without people masks")
except RuntimeError as e:
    assert "people couldn't be found" in str(e) and "no network" in str(e), e
    assert isinstance(e, pipeline.NeedsAnotherMachine) and "needs_other_machine=1" in str(e), "for another machine to try"
with tempfile.TemporaryDirectory() as td:       # and so does a machine with no people finder at all
    (pathlib.Path(td) / "images").mkdir()
    was, occlusion.available = occlusion.available, lambda: False
    try:
        pipeline.reconstruct_colmap_openmvs(pathlib.Path(td) / "images", pathlib.Path(td) / "work", pathlib.Path(td) / "out", lambda s: None, False)
        raise AssertionError("a reconstruction went on with no people finder")
    except pipeline.NeedsAnotherMachine as e:
        assert "no torch" in str(e), e
    finally:
        occlusion.available = was

# the undistorted photos' masks are the first ones moved (occlusion.warp_masks()): people are looked for again only in
# the photos that couldn't be, or in all of them if moving fails (as here above, where the stub undistorts nothing)
looks = []
for left, want in (([], 1), (["3.jpg"], 2)):
    looks.clear()
    saved_warp, occlusion.warp_masks = occlusion.warp_masks, (lambda *a, _left=left, **k: list(_left))
    saved_read, pipeline.orientation.read_cameras = pipeline.orientation.read_cameras, (lambda m: [])
    try:
        cmds, logged = commands_with(lambda images, *a, **k: looks.append(images.name) or {})
    finally:
        occlusion.warp_masks, pipeline.orientation.read_cameras = saved_warp, saved_read
    assert len(looks) == want and looks[0] == "images", (left, looks)
    assert "--ignore-mask-label" in by_tool(cmds, "DensifyPointCloud") and "--mask-path" in by_tool(cmds, "DensifyPointCloud"), cmds
    assert any("had no mask to move" in l for l in logged) == bool(left), logged
print("people masks OK")

# ---- masks are only made for photos without an up-to-date one, and say how much of each is people
try:
    import numpy as np
    import cv2  # noqa: F401
except ImportError:
    print("numpy or OpenCV not installed: skipping the mask files test")
else:
    with tempfile.TemporaryDirectory() as td:
        images, out, looked = pathlib.Path(td) / "photos", pathlib.Path(td) / "masks", []
        images.mkdir()
        for i in range(3):
            (images / f"{i}.jpg").write_bytes(b"x")

        def fake_read(path, log):
            looked.append(path.name)
            return np.zeros((3, 4, 4)), (4, 4)

        def fake_found(xs, log):
            m = np.zeros((4, 4), bool)
            m[:2, :1] = True     # an eighth of it
            return [m] * len(xs)
        saved = occlusion._load, occlusion._read, occlusion._found, occlusion._full
        occlusion._load, occlusion._read, occlusion._found = (lambda log: None), fake_read, fake_found
        occlusion._full = lambda found, size, grow=0.02: found
        try:
            shares = _write_masks(images, out, lambda f: f"{f.name}.png", print)
            assert sorted(looked) == ["0.jpg", "1.jpg", "2.jpg"] and shares == {f"{i}.jpg": 0.125 for i in range(3)}, (looked, shares)
            assert json.loads((out / occlusion.SHARES).read_text()) == shares
            looked.clear()
            assert _write_masks(images, out, lambda f: f"{f.name}.png", print) == shares and looked == [], looked
            future = time.time() + 5
            os.utime(images / "1.jpg", (future, future))     # changed since its mask was made
            (images / "3.jpg").write_bytes(b"x")
            _write_masks(images, out, lambda f: f"{f.name}.png", print)
            assert sorted(looked) == ["1.jpg", "3.jpg"], looked
            # nothing near a hold being captured is a person, elsewhere in the photo still is; and its mask is made again
            looked.clear()
            (out / occlusion.HOLDS).write_text(json.dumps({"2.jpg": [[0, 0, 1]]}))
            os.utime(out / occlusion.HOLDS, (future, future))
            shares = _write_masks(images, out, lambda f: f"{f.name}.png", print)
            assert "2.jpg" in looked and "0.jpg" not in looked and shares["2.jpg"] == 0.0 and shares["0.jpg"] == 0.125, (looked, shares)
            (out / occlusion.HOLDS).write_text(json.dumps({"2.jpg": [[3, 3, 1]]}))
            os.utime(out / occlusion.HOLDS, (future + 5, future + 5))
            assert _write_masks(images, out, lambda f: f"{f.name}.png", print)["2.jpg"] == 0.125
            # on a GPU, photos of one size go through the model together, GPU_BATCH at most
            batches, many = [], pathlib.Path(td) / "many"
            many.mkdir()
            for i in range(11):
                (many / f"{i:02}.jpg").write_bytes(b"x")
            occlusion._read = lambda path, log: (np.zeros((3, 4, 6 if path.name == "09.jpg" else 4)), (4, 4))
            occlusion._found = lambda xs, log: batches.append(len(xs)) or fake_found(xs, log)
            was, occlusion._where = occlusion._where, "cuda"
            try:
                assert len(_write_masks(many, pathlib.Path(td) / "many-masks", lambda f: f"{f.name}.png", print)) == 11
            finally:
                occlusion._where = was
            assert batches == [8, 1, 1, 1], batches
        finally:
            occlusion._load, occlusion._read, occlusion._found, occlusion._full = saved

        # the masks of undistorted photos, moved from the first ones as the undistorter moved the photos
        import cv2
        first, und = pathlib.Path(td) / "first", pathlib.Path(td) / "und"
        first.mkdir()
        m = np.full((40, 60), 255, np.uint8)
        m[10:20, 30:40] = 0                             # a person
        for name in ("a.jpg", "b.jpg", "small.jpg"):
            cv2.imwrite(str(first / f"{name}.png"), m)
        lens = lambda model, w, h, *params: {"model": model, "width": w, "height": h, "params": list(params)}  # noqa: E731
        placed = [{"name": "a.jpg", "lens": lens(2, 60, 40, 50.0, 30.0, 20.0, 0.0)},           # no distortion
                  {"name": "b.jpg", "lens": lens(2, 60, 40, 50.0, 30.0, 20.0, 0.0)},
                  {"name": "small.jpg", "lens": lens(2, 30, 20, 25.0, 15.0, 10.0, 0.0)},       # not its mask's size
                  {"name": "none.jpg", "lens": lens(2, 60, 40, 50.0, 30.0, 20.0, 0.0)},        # no first mask
                  {"name": "odd.jpg", "lens": lens(9, 60, 40, 50.0, 30.0, 20.0, 0.0, 0, 0)}]   # a lens model it doesn't know
        cv2.imwrite(str(first / "odd.jpg.png"), m)
        flat = [{"name": "a.jpg", "lens": lens(1, 60, 40, 50.0, 50.0, 30.0, 20.0)},            # the same view
                {"name": "b.jpg", "lens": lens(1, 70, 40, 50.0, 50.0, 35.0, 20.0)}]            # 5 pixels more to the left
        flat += [{"name": c["name"], "lens": lens(1, 60, 40, 50.0, 50.0, 30.0, 20.0)} for c in placed[2:]]
        left = occlusion.warp_masks(first, placed, flat, und, lambda f: f"{f.stem}.mask.png", print)
        assert left == ["small.jpg", "none.jpg", "odd.jpg"], left
        a, b = (cv2.imread(str(und / f"{n}.mask.png"), cv2.IMREAD_GRAYSCALE) for n in ("a", "b"))
        assert (a == m).all(), "an undistorted lens the same as the photo's leaves the mask as it was"
        assert b.shape == (40, 70) and (b[10:20, 35:45] == 0).all() and (b == 0).sum() == 100, "moved with the lens's centre"
        assert (b[:, :5] == 255).all() and (b[:, 65:] == 255).all(), "outside the photo: nobody"
        shares = json.loads((und / occlusion.SHARES).read_text())
        assert set(shares) == {"a.jpg", "b.jpg"} and abs(shares["a.jpg"] - 100 / 2400) < 1e-9, shares
    print("mask files OK")


# ---- the GPU is used if it's there and has room, and failing on it only costs the time
def gpu_run(cuda, free, internet=True, fails=(), raises=None) -> tuple[list[list[str]], list[str]]:
    with tempfile.TemporaryDirectory() as td:
        tmp, cmds, logged = pathlib.Path(td), [], []
        images, work = tmp / "images", tmp / "work"
        images.mkdir()
        for i in range(8):
            (images / f"{i}.jpg").write_bytes(b"x")

        def fake_run(cmd, cwd, log, watch=None):
            cmds.append(cmd)
            if cmd[1] == "exhaustive_matcher" and "1" == cmd[-1] and raises:
                raise raises
            if cmd[1] in fails and cmd[-1] == "1":
                raise RuntimeError("colmap exited with -6")
            if cmd[1] == "mapper":
                raise Stop()
        saved = pipeline._run, pipeline.COLMAP, pipeline.colmap_has_cuda, pipeline.gpu_free_mb, occlusion.available
        pipeline._run, pipeline.COLMAP = fake_run, "colmap"
        pipeline.colmap_has_cuda, pipeline.gpu_free_mb, occlusion.available = (lambda: cuda), (lambda: free), (lambda: True)
        try:
            pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, True, internet=internet)
        except Stop:
            pass
        finally:
            pipeline._run, pipeline.COLMAP, pipeline.colmap_has_cuda, pipeline.gpu_free_mb, occlusion.available = saved
        return cmds, logged


def flags(cmds, tool, flag):
    return [c[c.index(flag) + 1] for c in cmds if c[1] == tool]


MATCH, EXTRACT = "--FeatureMatching.use_gpu", "--FeatureExtraction.use_gpu"
pipeline.GPU_SIFT = False       # the internet settings' own SIFT first; GPU_SIFT (on by default) below
cmds, logged = gpu_run(True, 17000)
assert flags(cmds, "exhaustive_matcher", MATCH) == ["1"], cmds
assert flags(cmds, "feature_extractor", EXTRACT) == ["0"], "COLMAP's GPU SIFT can't do the internet settings"
assert any("exhaustive_matcher: using the GPU (17000 MB" in l for l in logged), logged
cmds, _ = gpu_run(True, 17000, internet=False)
assert flags(cmds, "feature_extractor", EXTRACT) == ["1"] and flags(cmds, "exhaustive_matcher", MATCH) == ["1"], cmds
for cuda, free, why in ((False, 17000, "without CUDA"), (True, None, "no GPU visible"), (True, 228, "only 228 MB")):
    cmds, logged = gpu_run(cuda, free)
    assert flags(cmds, "exhaustive_matcher", MATCH) == ["0"], cmds
    assert any(why in l for l in logged if "exhaustive_matcher" in l), logged
assert pipeline.gpu_choice(False)[0] is False
cmds, logged = gpu_run(True, 17000, fails=("exhaustive_matcher",))   # out of memory partway: carries on, then on to the mapper
assert flags(cmds, "exhaustive_matcher", MATCH) == ["1", "0"] and any(c[1] == "mapper" for c in cmds), cmds
# depth maps: OpenMVS's CUDA build where the image has one and a GPU has room, else (or if it fails) the CPU build
def dense_cmds(free, fails=False, cuda_dir=True):
    with tempfile.TemporaryDirectory() as td:
        tmp, cmds, logged = pathlib.Path(td), [], []
        images, work, cudabin = tmp / "images", tmp / "work", tmp / "mvs-cuda"
        images.mkdir()
        cudabin.mkdir()
        (cudabin / "DensifyPointCloud").write_bytes(b"")
        for i in range(8):
            (images / f"{i}.jpg").write_bytes(b"x")

        def fake_run(cmd, cwd, log, watch=None):
            cmds.append(cmd)
            if cmd[1] == "mapper":
                model(work / "sparse", "0", 8)
            if cmd[1] == "image_undistorter":
                (work / "dense" / "images").mkdir(parents=True)
            if cmd[0].endswith("DensifyPointCloud") and "--cuda-device" in cmd and fails:
                raise RuntimeError("DensifyPointCloud exited with -6")
            if "DensifyPointCloud" in cmd[0]:
                (work / "scene_dense.ply").write_bytes(b"ply")
            if "ReconstructMesh" in cmd[0]:
                (work / "scene_dense_mesh.ply").write_bytes(b"ply")
        saved = pipeline._run, pipeline.COLMAP, pipeline._mvs, pipeline.gpu_free_mb, occlusion.available, pipeline._MVS_CUDA_DIR
        pipeline._run, pipeline.COLMAP, pipeline._mvs = fake_run, "colmap", lambda name: name
        pipeline.gpu_free_mb, occlusion.available = (lambda: free), (lambda: True)
        pipeline._MVS_CUDA_DIR = str(cudabin) if cuda_dir else str(tmp / "none")
        try:
            pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, True)
        finally:
            pipeline._run, pipeline.COLMAP, pipeline._mvs, pipeline.gpu_free_mb, occlusion.available, pipeline._MVS_CUDA_DIR = saved
        return [c for c in cmds if c[0].endswith("DensifyPointCloud")], [c[0] for c in cmds if "Mesh" in c[0]], logged


saved_version = pipeline.mvs_version
runs, others, dlog = dense_cmds(17000)
assert len(runs) == 1 and runs[0][0].endswith("mvs-cuda/DensifyPointCloud") and runs[0][-2:] == ["--cuda-device", "-1"], runs
assert others == ["ReconstructMesh", "TextureMesh"], "the other steps stay with the CPU build"
assert any("DensifyPointCloud: using the GPU (17000 MB" in l for l in dlog), dlog
for free, why in ((None, "no GPU visible"), (500, "only 500 MB")):
    runs, _, dlog = dense_cmds(free)
    assert [r[0] for r in runs] == ["DensifyPointCloud"] and "--cuda-device" not in runs[0], runs
    assert any(why in l for l in dlog), dlog
pipeline.mvs_version = lambda: (2, 4)
runs, _, dlog = dense_cmds(17000, fails=True)
assert runs[1].count("--fusion-filter") == 1, "the CPU fallback is given 2.4's values too, once"
pipeline.mvs_version = saved_version
assert [r[0].rsplit("/", 2)[-2:] for r in runs] == [["mvs-cuda", "DensifyPointCloud"], ["DensifyPointCloud"]], runs
assert any("GPU run failed" in l for l in dlog), dlog
runs, _, dlog = dense_cmds(17000, cuda_dir=False)
assert [r[0] for r in runs] == ["DensifyPointCloud"] and not any("DensifyPointCloud: using" in l for l in dlog), "an image with no CUDA build: as before"

# a Mac's OpenMVS, whose one build has Metal: its GPU by --gpu-device, the CPU if that fails or MVS_METAL=0 says so
saved_metal = pipeline.mvs_metal
pipeline.mvs_metal = lambda: True
try:
    runs, _, dlog = dense_cmds(None, cuda_dir=False)
    assert [r[0] for r in runs] == ["DensifyPointCloud"] and runs[0][-2:] == ["--gpu-device", "-1"], runs
    assert any("using the GPU (Metal)" in l for l in dlog), dlog
    os.environ["MVS_METAL"] = "0"
    runs, _, dlog = dense_cmds(None, cuda_dir=False)
    assert len(runs) == 1 and runs[0][-2:] == ["--gpu-device", "cpu"] and any("MVS_METAL=0" in l for l in dlog), (runs, dlog)
    del os.environ["MVS_METAL"]
    with tempfile.TemporaryDirectory() as td:
        made, dlog = [], []

        def fake(cmd, cwd, log, watch=None):
            made.append(cmd)
            if cmd[-2:] == ["--gpu-device", "-1"]:
                raise RuntimeError("DensifyPointCloud exited with -6")
        saved_run, saved_mvs = pipeline._run, pipeline._mvs
        pipeline._run, pipeline._mvs = fake, lambda name: name
        try:
            pipeline._densify(["scene.mvs"], pathlib.Path(td), dlog.append, Tracker([("dense", "dense", 1)]), True)
        finally:
            pipeline._run, pipeline._mvs = saved_run, saved_mvs
        assert [c[-2:] for c in made] == [["--gpu-device", "-1"], ["--gpu-device", "cpu"]], made
        assert any("GPU run failed" in l for l in dlog) and (pathlib.Path(td) / pipeline.FALLBACKS_FILE).exists(), dlog
finally:
    os.environ.pop("MVS_METAL", None)
    pipeline.mvs_metal = saved_metal
assert pipeline.mvs_metal() is False, "not on Linux, whatever its build takes"

# OpenMVS's develop: --gpu-device for 2.4.0's --cuda-device, lids kept (--max-edge-scale 0), no packing heuristic, and
# the Y-up turn in its GLBs' node taken back out
saved_dev = pipeline.mvs_develop
pipeline.mvs_develop = lambda: True
runs, _, _ = dense_cmds(17000)
assert runs[0][-2:] == ["--gpu-device", "-1"], runs
assert "--patch-packing-heuristic" not in pipeline.texture_args(_none, _none, [], faces=pipeline.FAST_PACK_FACES)
# and no tower of made-up points in a scene whose cameras lie along a line: its scene_dense.mvs is one ReconstructMesh
# refuses (MVS_DEV_DENSIFY); hold close-ups are densified alike
assert runs[0].count("--tower-mode") == 1 and runs[0][runs[0].index("--tower-mode") + 1] == "0", runs
import holddetail  # noqa: E402
assert holddetail._mvs_args("MVS24_DENSIFY")[-2:] == ["--tower-mode", "0"] and "--tower-mode" not in holddetail._mvs_args("MVS24_MESH")
pipeline.mvs_develop = lambda: False
assert "--tower-mode" not in dense_cmds(17000)[0][0], "2.4.0 as it was"
pipeline.mvs_develop = saved_dev
import struct  # noqa: E402
_gj = json.dumps({"asset": {"version": "2.0"}, "nodes": [{"matrix": [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1], "mesh": 0}],
                  "buffers": [{"byteLength": 4}]}).encode()
_gj += b" " * (-len(_gj) % 4)
_gb = pathlib.Path(tempfile.mkdtemp()) / "t.glb"
_gb.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(_gj) + 4) + struct.pack("<II", len(_gj), 0x4E4F534A) + _gj
                + struct.pack("<II", 4, 0x004E4942) + b"\1\2\3\4")
assert pipeline.plain_glb(_gb) and pipeline.glb_problem(_gb) is None and not pipeline.plain_glb(_gb)
_n = struct.unpack("<I", _gb.read_bytes()[12:16])[0]
assert json.loads(_gb.read_bytes()[20:20 + _n])["nodes"] == [{"mesh": 0}] and _gb.read_bytes().endswith(b"\1\2\3\4")
print("OpenMVS develop's arguments and GLBs OK")
# OpenMVS 2.4 is given 2.3's own fusion and meshing values; 2.3, which has no --fusion-filter, is given none
saved_version = pipeline.mvs_version
try:
    for version, want in (((2, 4), True), ((2, 3), False), (None, False)):
        pipeline.mvs_version = lambda _v=version: _v
        runs, _, _ = dense_cmds(17000)
        assert ("--fusion-filter" in runs[0]) == want and ("--number-views-fuse" in runs[0]) == want, (version, runs)
        mesh_cmds, _ = commands_with(lambda *a, **k: {})
        mesh = by_tool(mesh_cmds, "ReconstructMesh")
        assert ("--min-point-distance" in mesh) == want, (version, mesh)
finally:
    pipeline.mvs_version = saved_version
print("depth maps' device OK")

# ---- a hold capture's photos that OpenMVS pairs with none are given neighbours, and its depth maps made again
import math  # noqa: E402
import struct  # noqa: E402

import neighbours  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    assert neighbours.lone(pathlib.Path(td), 3) == []
    (pathlib.Path(td) / "DensifyPointCloud-1.log").write_text(
        "12:00:00 [ScnDense] Reference image   0 paired with 2 views\n12:00:00 [ScnDense] Reference image   2 paired with 0 views\n"
        "12:00:00 [ScnDense] Reference image   1 paired with 0 views\n")
    (pathlib.Path(td) / "DensifyPointCloud-2.log").write_text("12:00:00 [ScnDense] Reference image   1 paired with 1 views\n")
    assert neighbours.lone(pathlib.Path(td), 4) == [2, 3], "3 isn't mentioned"


def write_model(d, cams):
    """cams: [(image id, name, centre, point ids)]; the points are near the origin, and nothing is turned."""
    d.mkdir(parents=True, exist_ok=True)
    b = struct.pack("<Q", len(cams))
    for iid, name, c, ids in cams:
        b += struct.pack("<I4d3di", iid, 1, 0, 0, 0, *(-x for x in c), 1) + name.encode() + b"\0" + struct.pack("<Q", len(ids) + 1)
        b += b"".join(struct.pack("<ddq", 0, 0, i) for i in [*ids, -1])
    (d / "images.bin").write_bytes(b)
    b = struct.pack("<Q", 40)
    for i in range(40):     # with tracks of differing lengths, to be stepped over
        b += struct.pack("<Q3d3BdQ", i, 0.01 * (i % 5), 0.01 * (i // 5), 0, 9, 9, 9, 0.5, i % 3) + struct.pack("<ii", 1, 2) * (i % 3)
    (d / "points3D.bin").write_bytes(b)


def at(deg):
    return 2 * math.sin(math.radians(deg)), 0, -2 * math.cos(math.radians(deg))


def lone_run(marked, scene_has=None, fails=False, pairs=0, points=120):
    with tempfile.TemporaryDirectory() as td:
        tmp, logged, runs = pathlib.Path(td), [], []
        images, work, dense = tmp / "photos", tmp / "work", tmp / "work" / "dense"
        (tmp / "masks").mkdir()
        images.mkdir()
        for i in range(6):
            (images / f"{i}.jpg").write_bytes(b"x")
        if marked:
            (tmp / "masks" / "holds.json").write_text("{}")
        # ids the other way round from the scene's order, which is what counts
        cams = [(9, "0.jpg", at(40), range(40)), (8, "1.jpg", at(0), range(40)), (7, "2.jpg", at(38.5), range(40)),
                (6, "3.jpg", at(-44), range(40)), (5, "4.jpg", at(20), range(30)), (4, "5.jpg", at(10), range(5))]

        def fake_run(cmd, cwd, log, watch=None):
            if cmd[1] == "mapper":
                model(work / "sparse", "0", 6)
            if cmd[1] == "image_undistorter":
                (dense / "images").mkdir(parents=True)
                write_model(dense / "sparse", cams)
            if "InterfaceCOLMAP" in cmd[0]:
                (work / "scene.mvs").write_bytes(b"".join(f"/w/images/{n}\0".encode() for n in scene_has or [c[1] for c in cams]))
            if "DensifyPointCloud" in cmd[0]:
                forced = "--view-neighbors-file" in cmd
                runs.append((work / neighbours.FILE).read_text() if forced else None)
                assert not list(work.glob("depth*.dmap")), "the depth maps made before are out of the way"
                if forced and fails:
                    raise RuntimeError("DensifyPointCloud exited with -6")
                (work / "depth0001.dmap").write_bytes(b"d")
                (work / "scene_dense.mvs").write_text("forced" if forced else "alone")
                (work / "scene_dense.ply").write_bytes(b"ply\nelement vertex %d\nend_header\n" % (points if forced else 100))
                (work / f"DensifyPointCloud-{len(runs)}.log").write_text("".join(     # where it says this, not on its output
                    f"12:00:00 [ScnDense] Reference image   {k} paired with {pairs if k in (0, 5) and not forced else 3} views\n"
                    for k in range(6)))
            if "ReconstructMesh" in cmd[0]:
                runs.append((work / "scene_dense.mvs").read_text())
                assert neighbours.ply_points(work / "scene_dense.ply") == (points if runs[-1] == "forced" else 100), "the cloud that goes with it"
                (work / "scene_dense_mesh.ply").write_bytes(b"ply")
        saved = pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available
        pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available = fake_run, "colmap", (lambda name: name), (lambda: True)
        try:
            pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, False)
        finally:
            pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available = saved
        return runs, logged, json.loads((tmp / "out" / pipeline.PIPELINE_FILE).read_text())["neighbours_given"]


# 0: 20 degrees from 4 (30 points), 40 from 1 (40 of them, worth 25): 2 is too near, 3 too far; 5 shares too few with any
runs, llog, given = lone_run(True)
assert runs == [None, "0 4 1\n", "forced"] and given == 1, runs
assert any("paired 2 of 6 photos with none; 1 of those" in l and "0.jpg with 4.jpg, 1.jpg" in l for l in llog), llog
assert lone_run(False)[0::2] == ([None, "alone"], 0), "no other mesh is touched"
assert lone_run(True, pairs=2)[0] == [None, "alone"], "nor one whose photos are all paired"
runs, llog, given = lone_run(True, fails=True)
assert runs == [None, "0 4 1\n", "alone"] and given == 0 and any("keeping what was made without" in l for l in llog), (runs, given)
assert lone_run(True, scene_has=["1.jpg", "0.jpg", "2.jpg", "3.jpg", "4.jpg", "5.jpg"])[0][1] == "0 4 2 1 3\n"
runs, llog, given = lone_run(True, points=90)
assert runs[-1] == "alone" and given == 0 and any("fewer points with them (90, 100 without)" in l for l in llog), (runs, llog)
assert lone_run(True, scene_has=["0.jpg", "1.jpg"])[0] == [None, "alone"], "a scene without them all: left alone"
print("lone photos' neighbours OK")

# GPU_SIFT (on unless GPU_SIFT=0): internet photos' features as plain SIFT on the GPU; with no GPU, or if it fails, the CPU's
pipeline.GPU_SIFT = True
try:
    sift_cmds, sift_logged = gpu_run(True, 17000)
    extract = next(c for c in sift_cmds if c[1] == "feature_extractor")
    assert flags(sift_cmds, "feature_extractor", EXTRACT) == ["1"] and "--SiftExtraction.estimate_affine_shape" not in extract, sift_cmds
    sift_cmds, sift_logged = gpu_run(True, 228)
    extract = next(c for c in sift_cmds if c[1] == "feature_extractor")
    assert flags(sift_cmds, "feature_extractor", EXTRACT) == ["0"] and "--SiftExtraction.estimate_affine_shape" in extract, sift_cmds
    sift_cmds, sift_logged = gpu_run(True, 17000, fails=("feature_extractor",))
    first, second = [c for c in sift_cmds if c[1] == "feature_extractor"]
    assert "--SiftExtraction.domain_size_pooling" not in first and "--SiftExtraction.domain_size_pooling" in second and second[-1] == "0", sift_cmds
    assert any("starting again on the CPU" in l for l in sift_logged), sift_logged
    assert any(l.startswith("FALLBACK: feature_extractor: GPU SIFT failed") for l in sift_logged), sift_logged
    # photos the GPU left out without failing (out of memory: COLMAP 4.2.1 carries on): tried again on the GPU; still left
    # out, the CPU's SIFT from the start
    real_extracted = pipeline.extracted
    try:
        counts = iter([2, 8])
        pipeline.extracted = lambda db: next(counts, 8)
        sift_cmds, sift_logged = gpu_run(True, 17000)
        assert flags(sift_cmds, "feature_extractor", EXTRACT) == ["1", "1"], sift_cmds
        assert any("6 photo(s) left out on the GPU: trying them again (1 of 2)" in l for l in sift_logged), sift_logged
        pipeline.extracted = lambda db: 2
        sift_cmds, sift_logged = gpu_run(True, 17000)
        assert flags(sift_cmds, "feature_extractor", EXTRACT) == ["1", "1", "1", "0"], sift_cmds
        assert any("6 of 8 photos still left out on the GPU" in l for l in sift_logged), sift_logged
    finally:
        pipeline.extracted = real_extracted
finally:
    pipeline.GPU_SIFT = False
gpu_cmd, cpu_cmd = [c for c in cmds if c[1] == "exhaustive_matcher"]
assert gpu_cmd[gpu_cmd.index("--TwoViewGeometry.min_num_inliers") + 1] == "12", gpu_cmd
assert "--TwoViewGeometry.min_num_inliers" not in cpu_cmd, "its lower minimum is only for the GPU's matcher"
assert any("GPU run failed" in l for l in logged), logged
try:
    gpu_run(True, 17000, raises=Cancelled())
    raise AssertionError("stopping a job mustn't turn into a CPU run")
except Cancelled:
    pass

saved = pipeline.subprocess.run
pipeline.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="6518\n17610\n")
assert pipeline.gpu_free_mb() == 17610
pipeline.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=9, stdout="")
assert pipeline.gpu_free_mb() is None, "nvidia-smi fails when a container has no GPU"
pipeline.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("nvidia-smi"))
assert pipeline.gpu_free_mb() is None
pipeline.subprocess.run = saved
print("gpu OK")


# ---- GPU SIFT's placing judged, and placed again from the CPU's SIFT when it falls short
assert pipeline._plain_sift_short({"placed": 60, "matched": 100, "ok": True, "why": ""}).startswith("its model places 60 of the 100")
assert pipeline._plain_sift_short({"placed": 70, "matched": 100, "ok": True, "why": ""}) is None, "70% is enough"
assert pipeline._plain_sift_short({"placed": 90, "matched": 100, "ok": False, "why": "pairs"}) == "its model fails its own check (pairs)"
assert pipeline._plain_sift_short({"placed": 90, "matched": None, "ok": None, "why": None}) is None, "what can't be told isn't held against it"
assert pipeline._plain_sift_short({"placed": 0, "matched": 50, "ok": False, "why": "it made no model"}) == "it made no model"
B = pipeline.plain_sift_better
assert B({"placed": 90, "ok": False}, {"placed": 80, "ok": True}) and B({"placed": 50, "ok": True}, {"placed": 60, "ok": None})
assert not B({"placed": 90, "ok": True}, {"placed": 80, "ok": True}) and not B({"placed": 50, "ok": True}, {"placed": 60, "ok": False})
assert B({"placed": 21, "ok": False}, {"placed": 44, "ok": False}), "both failing: the one placing more"
assert not B({"placed": 44, "ok": False}, {"placed": 21, "ok": False})


def sift_fallback(gpu_ok: bool, interrupt_cpu: bool = False, gpu_n: int = 12, cpu_n: int = 12):
    """A job of 12 photos from the internet, GPU SIFT on, whose GPU-SIFT model's check says gpu_ok and the CPU's passes;
    stopped at levelling. Returns the commands, the log, mapper.json, fallbacks.json and what's set aside."""
    with tempfile.TemporaryDirectory() as td:
        tmp, cmds, logged = pathlib.Path(td), [], []
        images, work = tmp / "images", tmp / "work"
        images.mkdir()
        for i in range(12):
            (images / f"{i}.jpg").write_bytes(b"x")
        state = {"stop_cpu": interrupt_cpu}

        def fake_run(cmd, cwd, log, watch=None):
            cmds.append(cmd)
            if cmd[1] == "feature_extractor":
                (work / "database.db").write_bytes(b"gpu" if cmd[-1] == "1" else b"cpu")
            if cmd[1] == "mapper":
                if state["stop_cpu"] and (work / "database.db").read_bytes() == b"cpu":
                    state["stop_cpu"] = False
                    raise Cancelled()
                model(work / "sparse", "0", gpu_n if (work / "database.db").read_bytes() == b"gpu" else cpu_n)
            if cmd[1] == "model_orientation_aligner":
                raise Stop()

        def summary(model_dir, registered, db, log):
            gpu = db.read_bytes() == b"gpu"
            return {"placed": registered, "matched": 12, "ok": gpu_ok if gpu else True, "why": "pairs" if gpu and not gpu_ok else None}
        saved = (pipeline._run, pipeline.COLMAP, pipeline.colmap_has_cuda, pipeline.gpu_free_mb, occlusion.available,
                 pipeline.placing_summary, pipeline.GPU_SIFT)
        pipeline._run, pipeline.COLMAP, pipeline.colmap_has_cuda, pipeline.gpu_free_mb = fake_run, "colmap", (lambda: True), (lambda: 17000)
        occlusion.available, pipeline.placing_summary, pipeline.GPU_SIFT = (lambda: True), summary, True
        try:
            for _ in range(2):      # an interrupted job is run again on the same work/
                try:
                    pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, True, internet=True)
                except (Stop, Cancelled) as e:
                    if isinstance(e, Stop):
                        break
        finally:
            (pipeline._run, pipeline.COLMAP, pipeline.colmap_has_cuda, pipeline.gpu_free_mb, occlusion.available,
             pipeline.placing_summary, pipeline.GPU_SIFT) = saved
        read = lambda f: json.loads(f.read_text()) if f.exists() else None  # noqa: E731
        sift_fallback.db = (work / "database.db").read_bytes()
        return (cmds, logged, read(work / pipeline.MAPPER_FILE), read(work / pipeline.FALLBACKS_FILE),
                sorted(p.name for p in (work / pipeline.PLAIN_SIFT_ASIDE).iterdir()) if (work / pipeline.PLAIN_SIFT_ASIDE).exists() else [])


cmds, logged, how, fell, aside = sift_fallback(gpu_ok=True)
assert flags(cmds, "feature_extractor", EXTRACT) == ["1"] and not fell and not aside and "plain_sift_rejected" not in how, (cmds, fell)
assert any(l.startswith("GPU SIFT: placed 12 of 12 with matches, check passed") for l in logged), logged
for interrupted in (False, True):
    cmds, logged, how, fell, aside = sift_fallback(gpu_ok=False, interrupt_cpu=interrupted)
    extracts = [c for c in cmds if c[1] == "feature_extractor"]
    assert [c[-1] for c in extracts] == ["1", "0"] and "--SiftExtraction.estimate_affine_shape" in extracts[1], extracts
    assert "database.db" in aside and "sparse" in aside and pipeline.EXTRACT_FILE in aside, aside
    r = how["plain_sift_rejected"]
    assert r["why"] == "its model fails its own check (pairs)" and r["gpu"]["ok"] is False and r["cpu"]["ok"] is True and r["better"], r
    assert len(fell) == 1 and fell[0]["step"] == "plain_sift" and fell[0]["better"] and fell[0]["cpu"]["placed"] == 12, fell
    said = [l for l in logged if l.startswith("FALLBACK: plain_sift:")]
    assert len(said) == 1 and "the CPU's did better" in said[0] and "check failed" in said[0], logged
# the CPU's placing no better (fewer photos, as in 29 of 84 fallbacks to Nov 17): the GPU's is put back and kept
cmds, logged, how, fell, aside = sift_fallback(gpu_ok=True, gpu_n=8, cpu_n=7)
r = how["plain_sift_rejected"]
assert r["why"].startswith("its model places 8 of the 12") and r["better"] is False and r["kept"] == "gpu", r
assert sift_fallback.db == b"gpu" and fell[0]["kept"] == "gpu", "the GPU's database and model are the ones meshed"
assert any("the CPU's did no better, so the GPU's is kept" in l for l in logged), logged
print("GPU SIFT's fallback to the CPU's OK")


# ---- lenses that can't be real: the photos placed again with each lens's middle held, kept where that's better
H = pipeline.lenses_held_better
refined = {"placed": 8, "odd": 4, "failed": [], "pairs": 30, "pair_med_deg": 2.0}
assert H(refined, {"placed": 8, "odd": 0, "failed": [], "pairs": 30, "pair_med_deg": 2.9}) and H(refined, {"placed": 8, "odd": 1})
assert not H(refined, {"placed": 7, "odd": 0}), "under 90% of the photos"
assert not H(refined, {"placed": 8, "odd": 0, "failed": ["split"]}) and H({**refined, "failed": ["split"]}, {"placed": 8, "odd": 0, "failed": ["split"]})
assert not H(refined, {"placed": 8, "odd": 4}) and not H(refined, None) and not H(refined, {"placed": 0, "odd": 0})
# f2953ac5ee23's photos (Dec 14): held, 33.6 degrees from its pairs, the refined 1.8, failing only for its lenses
assert not H({"placed": 35, "odd": 21, "failed": [], "pairs": 187, "pair_med_deg": 1.84},
             {"placed": 35, "odd": 1, "failed": ["pairs"], "pairs": 187, "pair_med_deg": 33.56})
assert not H({**refined, "failed": ["pairs"]}, {"placed": 8, "odd": 0, "failed": ["pairs"], "pairs": 30, "pair_med_deg": 9.0}), "further from its pairs"
assert H(refined, {"placed": 8, "odd": 0, "failed": [], "pairs": 12, "pair_med_deg": 9.0}), "too few pairs to say"
assert pipeline.lenses_tier({}, {"placed": 8, "odd_lenses": 4}) and not pipeline.lenses_tier({"lenses": {"kept": "refined"}}, {"placed": 8, "odd_lenses": 4})
assert not pipeline.lenses_tier({}, {"placed": 10, "odd_lenses": 2}) and not pipeline.lenses_tier({}, None)


def lens_fallback(held_n: int, odd: int = 4, interrupt: bool = False):
    """A job of 12 photos from the internet whose placing with the middles refined has `odd` of its 12 lenses that
    can't be real, and with them held, none, placing held_n; stopped at levelling. Returns the mapper commands' middles
    flags, the log, mapper.json, fallbacks.json, what's left in work/ and the record kept."""
    with tempfile.TemporaryDirectory() as td:
        tmp, cmds, logged = pathlib.Path(td), [], []
        images, work = tmp / "images", tmp / "work"
        images.mkdir()
        for i in range(12):
            (images / f"{i}.jpg").write_bytes(b"x")
        state = {"stop": interrupt}

        def fake_run(cmd, cwd, log, watch=None):
            cmds.append(cmd)
            if cmd[1] == "mapper":
                held = cmd[cmd.index("--Mapper.ba_refine_principal_point") + 1] == "0"
                if held and state["stop"]:
                    state["stop"] = False
                    raise Cancelled()
                model(work / "sparse", "0", held_n if held else 12)
                (work / "sparse" / "0" / "held").write_text("1" if held else "0")
            if cmd[1] == "model_orientation_aligner":
                raise Stop()
        saved = (pipeline._run, pipeline.COLMAP, occlusion.available, pipeline.placing_summary, pipeline.GPU_SIFT, pipeline.odd_lenses)
        pipeline._run, pipeline.COLMAP, occlusion.available, pipeline.GPU_SIFT = fake_run, "colmap", (lambda: True), False
        pipeline.placing_summary = lambda m, n, db, log: {"placed": n if m else 0, "matched": 12, "ok": True, "why": None}
        pipeline.odd_lenses = lambda m: (0 if (m / "held").read_text() == "1" else odd, 12)
        try:
            for _ in range(2):
                try:
                    pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, False, internet=True)
                except (Stop, Cancelled) as e:
                    if isinstance(e, Stop):
                        break
        finally:
            (pipeline._run, pipeline.COLMAP, occlusion.available, pipeline.placing_summary, pipeline.GPU_SIFT, pipeline.odd_lenses) = saved
        read = lambda f: json.loads(f.read_text()) if f.exists() else None  # noqa: E731
        return (flags(cmds, "mapper", "--Mapper.ba_refine_principal_point"), logged, read(work / pipeline.MAPPER_FILE),
                read(work / pipeline.FALLBACKS_FILE), (work / "sparse" / "0" / "held").read_text(), pipeline.lenses_record(work))


middles, logged, how, fell, which, record = lens_fallback(12, odd=2)
assert middles == ["1"] and which == "0" and not fell and "lenses" not in how and record == {"kept": "refined"}, (middles, fell, record)
for interrupted in (False, True):
    middles, logged, how, fell, which, record = lens_fallback(12, interrupt=interrupted)
    assert middles == ["1", "0"] + (["0"] if interrupted else []) and which == "1", (middles, which, logged)
    assert how["lenses"]["kept"] == "held" and how["lenses"]["refined"]["odd"] == 4 and how["lenses"]["held"]["odd"] == 0, how
    assert record["kept"] == "held" and fell[0]["step"] == "lenses" and "held is kept" in fell[0]["why"], fell
    assert pipeline.refine_middles(pathlib.Path(td := tempfile.mkdtemp()), True) and not pipeline.refine_middles(pathlib.Path(td), False)
# held places too few: the refined placing is put back, and later mappers refine the middles again
middles, logged, how, fell, which, record = lens_fallback(9)
assert middles == ["1", "0"] and which == "0" and record["kept"] == "refined" and how["lenses"]["held"]["placed"] == 9, (middles, how)
assert any("refined is kept" in l for l in logged), logged
print("lenses held OK")


# ---- levelling: a reading it believes turns the model and is kept; anything else keeps the estimate
def levelled(status, fails=False):
    """_level_from_readings() with a model of 8 placed photos, whose check says this."""
    logged, cmds = [], []
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        model = tmp / "aligned"
        model.mkdir()

        def fake_run(cmd, cwd, log, watch=None):
            cmds.append(cmd)
            if fails:
                raise RuntimeError("colmap exited with 1")
        phone = {"status": status, "kept_with_readings": 1, "placed_with_readings": 1}
        if status in ("used", "rejected"):
            phone.update(down=[0.0, -0.8, 0.6], off_estimate_deg=11.5, readings=[{"photo": "a.jpg"}], readings_agree_deg=0.0)
        fake = {"placed": 8, "method": "photos", "estimate": {"down": [0.0, -1.0, 0.0]}, "iphone": phone}
        saved = pipeline._run, pipeline.COLMAP, pipeline.orientation.check, pipeline.orientation.available
        pipeline._run, pipeline.COLMAP = fake_run, "colmap"
        pipeline.orientation.check, pipeline.orientation.available = (lambda m, i: fake), (lambda: True)
        try:
            report = pipeline._level_from_readings(model, tmp, tmp, logged.append)
            transform = (tmp / "gravity.txt").read_text() if (tmp / "gravity.txt").exists() else None
        finally:
            pipeline._run, pipeline.COLMAP, pipeline.orientation.check, pipeline.orientation.available = saved
        return report, cmds, transform, logged


report, cmds, transform, logged = levelled("used")
assert [c[1] for c in cmds] == ["model_transformer"] and transform.startswith("1 ") and transform.strip().endswith("0 0 0"), (cmds, transform)
assert report["method"] == "iphone" and abs(report["iphone"]["down"][1] + 1) < 1e-9, report
assert abs(report["estimate"]["down"][1] + 1) > 0.01, "the estimate moves with the model, to compare in the mesh's coordinates"
assert any("11.5 degrees away" in line for line in logged), logged
report, cmds, _, logged = levelled("rejected")
assert not cmds and report["method"] == "photos" and any("too far to believe" in line for line in logged), (cmds, logged)
report, cmds, _, logged = levelled("no_readings")
assert not cmds and report["method"] == "photos" and any("none of the 8 placed" in line for line in logged), (cmds, logged)
report, cmds, _, logged = levelled("used", fails=True)
assert report is None and any("keeping the estimate" in line for line in logged), logged
with tempfile.TemporaryDirectory() as td:
    assert pipeline._level_from_readings(pathlib.Path(td) / "sparse0", pathlib.Path(td), pathlib.Path(td), print) is None, "levelling failed: nothing to check"
print("levelling OK")

cmds, _ = commands_with(lambda *a, **k: {})
c = by_tool(cmds, "TextureMesh")
assert c[c.index("--max-texture-size") + 1] == str(pipeline.MAX_TEXTURE) == "4096", c
print("texture size OK")


# ---- an interrupted job carries on from the last step it finished
def run_until(tmp, stop_at=None, faces=None, placed=8, points=None, dense=True):
    """reconstruct_colmap_openmvs() on the same work/, raising Stop at a tool as a restart would. Returns the tools it ran.

    Args:
        faces: the faces ReconstructMesh's mesh says it has; without, a file with no header.
        placed: how many photos the mapper places.
        points: how many points the undistorted model has; without, no points3D.bin.
        dense: whether DensifyPointCloud writes a point cloud.
    """
    images, work, tools = tmp / "images", tmp / "work", []
    images.mkdir(exist_ok=True)
    for i in range(8):
        (images / f"{i}.jpg").write_bytes(b"x")

    def fake_run(cmd, cwd, log, watch=None):
        name = cmd[1] if cmd[0] == "colmap" else cmd[0]
        tools.append(name)
        if name == stop_at:
            if name == "mapper":
                model(work / "sparse", "half", 3)    # what a killed mapper leaves
            raise Stop()
        if name == "mapper":
            model(work / "sparse", "0", placed)
        if name == "model_orientation_aligner":
            (work / "aligned").mkdir(exist_ok=True)
            (work / "aligned" / "images.bin").write_bytes(struct.pack("<Q", 0))
        if name == "image_undistorter":
            (work / "dense" / "images").mkdir(parents=True, exist_ok=True)
            if points is not None:
                (work / "dense" / "sparse").mkdir(parents=True, exist_ok=True)
                (work / "dense" / "sparse" / "points3D.bin").write_bytes(struct.pack("<Q", points))
        if name == "DensifyPointCloud" and dense:
            (work / "scene_dense.ply").write_bytes(b"ply")
        if name == "ReconstructMesh":
            (work / "scene_dense_mesh.ply").write_bytes(b"ply" if faces is None else
                                                        f"ply\nformat ascii 1.0\nelement vertex 6\nelement face {faces}\nend_header\n".encode())
            (work / "scene_dense_mesh.ply").chmod(0o600)     # as OpenMVS leaves it
    saved = pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available, occlusion.write_masks, pipeline.orientation.check
    pipeline._run, pipeline.COLMAP, pipeline._mvs = fake_run, "colmap", lambda name: name
    occlusion.available, occlusion.write_masks = (lambda: True), (lambda *a, **k: {})
    pipeline.orientation.check = lambda m, i: {"placed": 8, "method": "photos", "marker": "kept", "estimate": {"down": [0, -1, 0]}, "iphone": {"status": "no_readings"}}
    try:
        pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", lambda s: None, False)
    except Stop:
        pass
    finally:
        pipeline._run, pipeline.COLMAP, pipeline._mvs, occlusion.available, occlusion.write_masks, pipeline.orientation.check = saved
    return tools


ALL = ["feature_extractor", "exhaustive_matcher", "mapper", "model_orientation_aligner", "model_transformer", "image_undistorter",
       "InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "TextureMesh"]
for stop in ALL[:2] + ALL[5:]:
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        first = run_until(tmp, stop)
        assert first == ALL[:ALL.index(stop) + 1], (stop, first)
        second = run_until(tmp)
        assert second == ALL[ALL.index(stop):], (stop, second)
        assert run_until(tmp)[:1] == ["TextureMesh"] or (tmp / "out" / "mesh.ply").exists()
with tempfile.TemporaryDirectory() as td:   # the mapper starts over, without trusting what it left
    tmp = pathlib.Path(td)
    assert run_until(tmp, "mapper")[-1] == "mapper"
    assert run_until(tmp)[0] == "mapper"
    assert (tmp / "work" / "interrupted_sparse0" / "half").is_dir() and not (tmp / "work" / "sparse" / "half").exists()
    assert (tmp / "work" / "sparse" / "0").is_dir()
    assert json.loads((tmp / "out" / "orientation.json").read_text())["marker"] == "kept"
with tempfile.TemporaryDirectory() as td:   # levelling isn't done twice, and its report survives to reach the mesh
    tmp = pathlib.Path(td)
    run_until(tmp, "DensifyPointCloud")
    assert "model_orientation_aligner" not in run_until(tmp)
    assert json.loads((tmp / "out" / "orientation.json").read_text())["marker"] == "kept"
print("resuming OK")

# a mesh with too few faces isn't one: the reconstruction fails, saying why, rather than saving it
for n in (0, pipeline.MIN_FACES - 1):
    with tempfile.TemporaryDirectory() as td:
        try:
            run_until(pathlib.Path(td), faces=n)
            raise AssertionError("an empty mesh should fail")
        except RuntimeError as e:
            assert f"only {n} face(s)" in str(e), e
            assert not (pathlib.Path(td) / "out").exists(), "nothing saved"
with tempfile.TemporaryDirectory() as td:
    assert run_until(pathlib.Path(td), faces=50_000)[-1] == "TextureMesh"
    assert (pathlib.Path(td) / "out" / "mesh.ply").stat().st_mode & 0o044 == 0o044, "the untextured mesh readable by all, as the rest"
assert pipeline.ply_faces(pathlib.Path("/nonexistent")) is None
print("empty meshes OK")

# a mesh from VGGT's placements says so, and one from the mapper's doesn't
for placed, vggt in ((2, True), (8, False)):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)

        def place(colmap, db, images, out, work, log, run):
            model(out.parent, out.name, 7)
            work.mkdir(parents=True, exist_ok=True)
            (work / "placed.json").write_text(json.dumps({"by": "vggt", "photos": 7}))
            return 7
        _, saved = with_vggt()
        pipeline.vggt_place.place = place
        try:
            assert run_until(tmp, faces=50_000, placed=placed)[-1] == "TextureMesh"
        finally:
            restore(saved)
        assert (tmp / "out" / "placement.json").exists() is vggt, (placed, vggt)
print("placement record OK")

# --- every model the mapper made is recorded beside the mesh, largest first, with the photos each placed
def images_bin(path: pathlib.Path, names: list[str]) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with open(path / "images.bin", "wb") as f:
        f.write(struct.pack("<Q", len(names)))
        for i, n in enumerate(names):
            f.write(struct.pack("<i", i + 1) + struct.pack("<4d", 1, 0, 0, 0) + struct.pack("<3d", 0, 0, 0) + struct.pack("<i", 1))
            f.write(n.encode() + b"\0" + struct.pack("<Q", 0))


def colmap_db(path: pathlib.Path, names: list[str], pairs: dict[tuple[str, str], tuple[int, int]]) -> None:
    """A COLMAP database with just what best_ties() reads: images, and each pair's two-view geometry (its inliers and
    configuration), its id made as COLMAP makes it, from the lower image id."""
    import sqlite3
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE images (image_id INTEGER PRIMARY KEY, name TEXT, camera_id INTEGER)")
    con.execute("CREATE TABLE two_view_geometries (pair_id INTEGER PRIMARY KEY, rows INTEGER, cols INTEGER, data BLOB, config INTEGER)")
    ids = {n: i + 1 for i, n in enumerate(names)}
    con.executemany("INSERT INTO images VALUES (?, ?, 1)", [(i, n) for n, i in ids.items()])
    for (a, b), (inliers, config) in pairs.items():
        lo, hi = sorted((ids[a], ids[b]))
        con.execute("INSERT INTO two_view_geometries VALUES (?, ?, 2, ?, ?)", (lo * pipeline.PAIR_BASE + hi, inliers, b"x" * 8, config))
    con.commit()
    con.close()


with tempfile.TemporaryDirectory() as d:
    sparse = pathlib.Path(d) / "sparse"
    images_bin(sparse / "0", ["a1.jpg", "a2.jpg", "b1.jpg", "b2.jpg", "b3.jpg"])
    images_bin(sparse / "1", ["c1.jpg", "c2.jpg", "c3.jpg", "c4.jpg", "c5.jpg", "c6.jpg"])
    images_bin(sparse / "2", ["d1.jpg", "d2.jpg"])      # too few to count
    (sparse / "3").mkdir()                               # empty
    got = pipeline.write_models(sparse, pathlib.Path(d) / "out")      # (the work folder, in a run)
    assert [(m["name"], len(m["photos"])) for m in got["models"]] == [("1", 6), ("0", 5)] and "left" not in got, got
    assert json.loads((pathlib.Path(d) / "out" / pipeline.MODELS_FILE).read_text())["models"][1]["photos"][:2] == ["a1.jpg", "a2.jpg"]
    assert pipeline.load_models(pathlib.Path(d) / "out") == got and pipeline.load_models(pathlib.Path(d)) is None

    # with the database and the model the mesh is made from: each photo it doesn't place, with the placed photo it shares
    # most verified matches with, in either order of their ids; an overlay's matches (a watermark) aren't the scene's
    db = pathlib.Path(d) / "database.db"
    names = ["c1.jpg", "a1.jpg", "c2.jpg", "c3.jpg", "c4.jpg", "c5.jpg", "c6.jpg", "a2.jpg", "b1.jpg", "b2.jpg", "b3.jpg", "d1.jpg",
             "d2.jpg", "e1.jpg"]
    colmap_db(db, names, {("a1.jpg", "c1.jpg"): (40, 2), ("c2.jpg", "a1.jpg"): (17, 3), ("a2.jpg", "c3.jpg"): (90, 7),
                          ("a2.jpg", "c4.jpg"): (12, 2), ("a2.jpg", "c5.jpg"): (0, 1), ("a1.jpg", "d1.jpg"): (30, 2),
                          ("a1.jpg", "a2.jpg"): (300, 2), ("e1.jpg", "d1.jpg"): (50, 2)})
    got = pipeline.write_models(sparse, pathlib.Path(d) / "out", db, sparse / "1")
    assert got["main"] == "1", got
    left = {n: (v["with"], v["inliers"]) for n, v in got["left"].items()}
    assert left == {"a1.jpg": ("c1.jpg", 40), "a2.jpg": ("c4.jpg", 12), "b1.jpg": (None, 0), "b2.jpg": (None, 0), "b3.jpg": (None, 0),
                    "d1.jpg": (None, 0), "d2.jpg": (None, 0), "e1.jpg": (None, 0)}, left
    assert json.loads((pathlib.Path(d) / "out" / pipeline.MODELS_FILE).read_text()) == got
    # a main model smaller than those worth recording is recorded all the same, as the one the mesh is made from
    assert [m["name"] for m in pipeline.write_models(sparse, pathlib.Path(d) / "out", db, sparse / "2")["models"]] == ["1", "0", "2"]
    # an unreadable database only costs the ties
    (pathlib.Path(d) / "bad.db").write_text("not a database")
    got = pipeline.write_models(sparse, pathlib.Path(d) / "out", pathlib.Path(d) / "bad.db", sparse / "1")
    assert "left" not in got and len(got["models"]) == 2, got
print("models recorded OK")


# ---- COLMAP 4's global mapper places the cameras, its untied cameras are taken out, and today's mapper is the fallback
def model_bin(path: pathlib.Path, seen: dict[str, int]) -> None:
    """A 3.9.1 binary model whose photos see that many of its points each (orientation.read_cameras()'s "seen")."""
    path.mkdir(parents=True, exist_ok=True)
    with open(path / "images.bin", "wb") as f:
        f.write(struct.pack("<Q", len(seen)))
        for i, (name, k) in enumerate(seen.items()):
            f.write(struct.pack("<i4d3di", i + 1, 1, 0, 0, 0, 0, 0, 0, 1) + name.encode() + b"\0" + struct.pack("<Q", k + 2))
            f.write(b"".join(struct.pack("<ddq", 1.0, 2.0, j) for j in range(k)) + struct.pack("<ddq", 0, 0, -1) * 2)


def global_run(tmp: pathlib.Path, models: dict | None = None, fails: str | None = None, mapper: str = "global",
               colmap4: str | None = "colmap4", n: int = 10, interrupt: str | None = None, gpu: bool = False,
               solves: tuple[str, ...] = (), gpu_fails: bool = False):
    """reconstruct_colmap_openmvs() up to levelling, with the global mapper making `models` ({name: {photo: points
    seen}}) and the incremental one, if it runs, a model of 7. fails: the step that fails ("colmap4 global_mapper",
    "colmap4 model_converter", "image_deleter"); interrupt: the one a restart stops at. gpu: a CUDA COLMAP 4 and a GPU
    with room, for the global mapper alone; solves: its BENCH_ lines; gpu_fails: it fails when asked to use the GPU.
    Returns the commands, what was logged, the model levelling was given, and mapper.json."""
    images, work, cmds, logged = tmp / "images", tmp / "work", [], []
    images.mkdir(exist_ok=True)
    for i in range(n):
        (images / f"{i}.jpg").write_bytes(b"x")
    models = models if models is not None else {"0": {f"{i}.jpg": (300 if i < 7 else 3) for i in range(9)}, "1": {"9.jpg": 40}}

    def fake_run(cmd, cwd, log, watch=None):
        what = f"{cmd[0]} {cmd[1]}" if cmd[0] == "colmap4" else cmd[1]
        cmds.append(cmd)
        if what == "feature_extractor":
            (work / "database.db").write_bytes(b"3.9.1's")
        if what == fails:
            raise RuntimeError(f"{what} exited with 1")
        if what == interrupt:
            raise Stop("interrupted")
        if what == "colmap4 global_mapper":
            if gpu_fails and cmd[cmd.index("--GlobalMapper.gp_use_gpu") + 1] == "1":
                raise RuntimeError("colmap4 exited with -6 (CUDA out of memory)")
            if watch:
                for line in ("=== Reconstructing component 1 / 2 with 9 images ===", "=== Running global positioning ===",
                             *solves):
                    watch(line)
            for name in models:
                d = pathlib.Path(cmd[cmd.index("--output_path") + 1]) / name
                d.mkdir(parents=True)
                (d / "images.bin").write_bytes(b"COLMAP 4's")
        if what == "model_converter" and cmd[cmd.index("--output_type") + 1] == "BIN":     # 3.9.1's, from 4's text
            out = pathlib.Path(cmd[cmd.index("--output_path") + 1])
            model_bin(out, models[out.name])
        if what == "image_deleter":
            drop = set(pathlib.Path(cmd[cmd.index("--image_names_path") + 1]).read_text().split())
            src = pathlib.Path(cmd[cmd.index("--input_path") + 1])
            kept = {c["name"]: c["seen"] for c in pipeline.orientation.read_cameras(src) if c["name"] not in drop}
            model_bin(pathlib.Path(cmd[cmd.index("--output_path") + 1]), kept)
        if what == "mapper":
            model(work / "sparse", "0", 7)
        if what == "model_orientation_aligner":
            raise Stop(cmd[cmd.index("--input_path") + 1])
    saved = pipeline._run, pipeline.COLMAP, pipeline.COLMAP4, pipeline.MAPPER, pipeline.colmap4_has_cuda, pipeline.colmap_has_cuda, pipeline.gpu_free_mb
    pipeline._run, pipeline.COLMAP, pipeline.COLMAP4, pipeline.MAPPER = fake_run, "colmap", colmap4, mapper
    pipeline.colmap4_has_cuda, pipeline.colmap_has_cuda, pipeline.gpu_free_mb = (lambda: gpu), (lambda: False), (lambda: 8000 if gpu else None)
    given = None
    try:
        with meshopts.using({"retry_below": 0, "more": 0}):
            pipeline.reconstruct_colmap_openmvs(images, work, tmp / "out", logged.append, gpu, internet=True,
                                                tracker=Tracker([("mapper", "Place cameras", 1)]))
    except Stop as e:
        given = e.args[0]
    finally:
        (pipeline._run, pipeline.COLMAP, pipeline.COLMAP4, pipeline.MAPPER, pipeline.colmap4_has_cuda, pipeline.colmap_has_cuda,
         pipeline.gpu_free_mb) = saved
    record = json.loads((work / pipeline.MAPPER_FILE).read_text()) if (work / pipeline.MAPPER_FILE).exists() else None
    return cmds, logged, given, record


def names_of(cmds):
    return [f"{c[0]} {c[1]}" if c[0] == "colmap4" else c[1] for c in cmds]


with tempfile.TemporaryDirectory() as td:
    tmp = pathlib.Path(td)
    cmds, logged, given, record = global_run(tmp)
    ran = names_of(cmds)
    i = ran.index("colmap4 global_mapper")
    assert ran[i:i + 7] == ["colmap4 global_mapper", "colmap4 model_converter", "model_converter", "colmap4 model_converter",
                            "model_converter", "image_deleter", "image_registrator"], ran
    assert "mapper" not in ran, "the incremental mapper doesn't run"
    g = cmds[i]
    assert g[g.index("--database_path") + 1].endswith("work/global.db") and (tmp / "work" / "database.db").exists(), g
    assert (tmp / "work" / "global.db").exists(), "on a copy of the database"
    for flag, value in (("--GlobalMapper.min_model_size", "6"), ("--GlobalMapper.ba_refine_principal_point", "1"),
                        ("--GlobalMapper.min_num_matches", "20"), ("--GlobalMapper.gp_use_gpu", "0"),   # no GPU here
                        ("--GlobalMapper.ba_ceres_use_gpu", "0"), ("--GlobalMapper.random_seed", "0")):
        assert g[g.index(flag) + 1] == value, (flag, g)
    conv4, conv3 = cmds[i + 1], cmds[i + 2]
    assert conv4[conv4.index("--output_type") + 1] == "TXT" and conv3[conv3.index("--input_path") + 1] == conv4[conv4.index("--output_path") + 1]
    assert conv3[conv3.index("--output_path") + 1].endswith("work/sparse/0"), conv3
    # the untied cameras: those of the largest model seeing fewer than 15 of its points, taken out of it, then tried again
    deleter = cmds[ran.index("image_deleter")]
    assert (tmp / "work" / "untied.txt").read_text().split() == ["7.jpg", "8.jpg"], "7 and 8 see 3 points each"
    assert deleter[deleter.index("--input_path") + 1].endswith("work/sparse/0"), deleter
    assert (tmp / "work" / "global_untied_0" / "images.bin").exists(), "the model as the global mapper left it, kept"
    reg = cmds[ran.index("image_registrator")]
    assert reg[reg.index("--input_path") + 1].endswith("work/sparse/0") and "--Mapper.abs_pose_min_num_inliers" in reg, reg
    assert sorted(c["name"] for c in pipeline.orientation.read_cameras(tmp / "work" / "sparse" / "0")) == [f"{i}.jpg" for i in range(7)]
    assert given.endswith("sparse/0"), given
    assert record["mapper"] == "global" and record["untied"] == ["7.jpg", "8.jpg"] and record["placed"] == 7, record
    assert record["models"] == 2 and record["untied_least"] == 15 and "--GlobalMapper.gp_use_gpu" in record["args"], record
    assert isinstance(record["seconds"], float), record
    assert any("took out 2 of its 9 cameras" in l for l in logged) and any("7 of 10 photos placed" in l for l in logged), logged
    # the step, when interrupted after the global mapper, carries on without running it again
with tempfile.TemporaryDirectory() as td:
    tmp = pathlib.Path(td)
    global_run(tmp, interrupt="colmap4 model_converter")
    again = names_of(global_run(tmp)[0])
    assert "colmap4 global_mapper" not in again and "colmap4 model_converter" in again, again
    assert global_run(tmp)[3]["mapper"] == "global"
# no cameras to take out: none are
with tempfile.TemporaryDirectory() as td:
    cmds, logged, given, record = global_run(pathlib.Path(td), models={"0": {f"{i}.jpg": 100 for i in range(10)}})
    assert "image_deleter" not in names_of(cmds) and "image_registrator" not in names_of(cmds) and record["untied"] == [], names_of(cmds)
    assert record["device"] == "cpu" and record["device_why"] == "USE_GPU=0", record
print("global mapper OK")

# on the GPU where its COLMAP 4 has CUDA and there's room, each solve's device counted; a GPU failure goes again on the CPU
GPU_SOLVES = ("BENCH_GP images=82 device=cuda solver=SPARSE_SCHUR sparse=CUDA_SPARSE",
              "BENCH_BA images=82 residuals=90000 device=cuda solver=SPARSE_SCHUR dense=CUDA sparse=CUDA_SPARSE threads=6",
              "BENCH_BA images=12 residuals=900 device=cpu solver=DENSE_SCHUR dense=EIGEN sparse=SUITE_SPARSE threads=6")
with tempfile.TemporaryDirectory() as td:
    cmds, logged, given, record = global_run(pathlib.Path(td), gpu=True, solves=GPU_SOLVES)
    g = [c for c in cmds if c[:2] == ["colmap4", "global_mapper"]]
    assert len(g) == 1 and g[0][g[0].index("--GlobalMapper.gp_use_gpu") + 1] == "1", g
    assert g[0][g[0].index("--GlobalMapper.ba_ceres_use_gpu") + 1] == "1", g
    assert record["device"] == "gpu" and record["solves"] == {"cuda": 2, "cpu": 1, "cpu_large": 0}, record
    assert record["args"][record["args"].index("--GlobalMapper.gp_use_gpu") + 1] == "1", record
    assert any("solving on the GPU" in l for l in logged) and not any("WARNING" in l for l in logged), logged
with tempfile.TemporaryDirectory() as td:
    cmds, logged, given, record = global_run(pathlib.Path(td), gpu=True, gpu_fails=True)
    g = [c[c.index("--GlobalMapper.gp_use_gpu") + 1] for c in cmds if c[:2] == ["colmap4", "global_mapper"]]
    assert g == ["1", "0"] and record["device"] == "gpu+cpu" and record["mapper"] == "global", (g, record)
    assert record["args"][record["args"].index("--GlobalMapper.gp_use_gpu") + 1] == "0", record
    assert any("GPU run failed" in l for l in logged), logged
# the GPU chosen, but a large solve on the CPU: said loudly
with tempfile.TemporaryDirectory() as td:
    cmds, logged, given, record = global_run(pathlib.Path(td), gpu=True, solves=(GPU_SOLVES[0].replace("cuda", "cpu"),))
    assert record["solves"]["cpu_large"] == 1 and any(l.startswith("WARNING") and "cuDSS" in l for l in logged), logged
print("global mapper on the GPU OK")

# today's incremental mapper, with VGGT after it, wherever the global mapper can't be had or doesn't give enough
for case, kwargs, said in (
        ("no COLMAP 4", {"colmap4": None}, "no COLMAP 4"),
        ("it fails", {"fails": "colmap4 global_mapper"}, "the global mapper failed"),
        ("its models can't be converted", {"fails": "colmap4 model_converter"}, "couldn't be converted"),
        ("too few placed", {"models": {"0": {f"{i}.jpg": 200 for i in range(4)}}}, "places only 4 of 10"),
        ("too few left tied", {"models": {"0": {f"{i}.jpg": (200 if i < 4 else 2) for i in range(9)}}}, "places only 4 of 10 photos that see 15"),
        ("the untied can't be taken out", {"fails": "image_deleter"}, "couldn't be taken out")):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        cmds, logged, given, record = global_run(tmp, **kwargs)
        ran = names_of(cmds)
        assert ran.count("mapper") == 1 and given.endswith("sparse/0"), (case, ran, given)
        assert record["mapper"] == "incremental" and said in record["why"], (case, record)
        assert any("incremental mapper instead" in l and said in l for l in logged), (case, logged)
        sparse = sorted(p.name for p in (tmp / "work" / "sparse").iterdir())
        assert sparse == ["0"], (case, sparse)
        if case in ("too few placed", "too few left tied", "the untied can't be taken out"):     # its converted models, set aside
            assert any(p.name.startswith("global_sparse") for p in (tmp / "work").iterdir()), case
# MAPPER=incremental: exactly today's commands, with COLMAP 4 there or not
def without(td: str, cmds: list[list[str]]) -> list[list[str]]:
    """Commands with their run's temporary folder taken out, to compare two runs'."""
    return [[a.replace(td, "<tmp>") for a in c] for c in cmds]


with tempfile.TemporaryDirectory() as td:
    cmds, logged, given, record = global_run(pathlib.Path(td), mapper="incremental")
    chosen = without(td, cmds), given.replace(td, "<tmp>")
with tempfile.TemporaryDirectory() as td:
    cmds_today, _, given_today, _ = global_run(pathlib.Path(td), colmap4=None)
    today = without(td, cmds_today), given_today.replace(td, "<tmp>")
assert chosen == today, (chosen, today)
assert "colmap4" not in {c[0] for c in chosen[0]} and record["why"] == "the mapper chosen is 'incremental'", record
assert not any("incremental mapper instead" in l for l in logged), "nothing to explain when it was asked for"
print("mapper fallback OK")

# progress through the global mapper's phases, part by part; mapper.json goes beside the mesh, and into build.json
t = Tracker([("mapper", "Place cameras", 1)])
w = pipeline._global(t)
for line, want in (("=== Running rotation averaging ===", 0.05), ("=== Reconstructing component 2 / 2 with 30 images ===", 0.05),
                   ("=== Running iterative bundle adjustment ===", 0.75)):
    w(line)
    got = next(s["frac"] for s in t.snapshot()["steps"] if s["key"] == "mapper")
    assert abs(got - want) < 1e-9, (line, got)
assert "part 2 of 2" in next(s["detail"] for s in t.snapshot()["steps"] if s["key"] == "mapper")
with tempfile.TemporaryDirectory() as td:
    tmp = pathlib.Path(td)
    (tmp / "work").mkdir()
    (tmp / "work" / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": "global", "untied": ["7.jpg"]}))
    kept = []
    saved = pipeline.reconstruction.keep
    pipeline.reconstruction.keep = lambda *a, **k: kept.append(a)
    try:
        run_until(tmp, faces=50_000)
    finally:
        pipeline.reconstruction.keep = saved
    # run_until's mapper (the incremental one: no COLMAP 4 here) rewrote it, and it reached the mesh
    beside = json.loads((tmp / "out" / pipeline.MAPPER_FILE).read_text())
    assert beside["mapper"] == "incremental" and kept[0][-1] == beside, (beside, kept)
print("mapper record OK")

# --- texture from every second photo, where OpenMVS can be told which (2.4 on) and the site says so ---------------------
with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    (td / "images").mkdir()
    for i in range(25):
        (td / "images" / f"yt_ab12cd34_{i:03d}.jpg").write_bytes(b"x")
        (td / "images" / f"yt_ab12cd34_{i:03d}.jpg.mask.png").write_bytes(b"x")
    for n in ("mp_1.jpg", "ddg_2.jpg", "vid_99ff00aa_000.jpg", "vid_99ff00aa_001.jpg", "vid_99ff00aa_002.jpg"):
        (td / "images" / n).write_bytes(b"x")       # stills, all kept; another video, thinned on its own
    (td / "images" / occlusion.SHARES).write_text("{}")      # the masks' record, beside them: not a photo
    real = pipeline._mvs24
    said = []
    try:
        pipeline._mvs24 = lambda args: list(args)       # OpenMVS 2.4
        assert pipeline.texture_views(td, td / "images", said.append) == ["--views-file", "texture-views.txt"]
        kept = (td / "texture-views.txt").read_text().split()
        assert kept == sorted(["ddg_2.jpg", "mp_1.jpg", "vid_99ff00aa_000.jpg", "vid_99ff00aa_002.jpg"]
                              + [f"yt_ab12cd34_{i:03d}.jpg" for i in range(0, 25, 2)]), kept
        assert "from 17 of 30 photos (every still, and 15 of 28 video frames" in said[0], said
        dev = pipeline.mvs_develop
        pipeline.mvs_develop = lambda: True             # develop: every photo (thinned frames left blurred patches)
        try:
            assert pipeline.texture_views(td, td / "images") == []
        finally:
            pipeline.mvs_develop = dev
        meshopts.set_site({"texture_every": 1})         # the admin page's box unticked: every photo, and jobs elsewhere are told
        assert pipeline.texture_views(td, td / "images") == [] and meshopts.given() == {"texture_every": 1}
        with meshopts.using({"more": 2}):
            assert meshopts.given() == {"texture_every": 1, "more": 2} and meshopts.mapper()["texture_every"] == 1
        meshopts.set_site({"texture_every": 2})         # the default again: nothing to tell
        assert meshopts.given() is None and meshopts.mapper()["texture_every"] == 2
        for f in [f for f in (td / "images").glob("yt_*") if not f.name.endswith(".mask.png")][2:]:
            f.unlink()
        assert pipeline.texture_views(td, td / "images") == [], "too few photos to leave any out"
        for i in range(12):
            (td / "images" / f"still_{i}.jpg").write_bytes(b"x")
        assert pipeline.texture_views(td, td / "images") != [], "enough photos, a video thinned"
        for f in (td / "images").glob("*_*_*.jpg"):
            f.unlink()
        assert pipeline.texture_views(td, td / "images") == [], "stills only: every one used"
        pipeline._mvs24 = lambda args: []               # OpenMVS 2.3 has no --views-file
        assert pipeline.texture_views(td, td / "images") == []
    finally:
        pipeline._mvs24 = real
        meshopts.set_site({})
print("texture views OK")

# --- a model OpenMVS can't import (a camera it can't read): said, tidied to what it can, and tried again ----------------
with tempfile.TemporaryDirectory() as td:
    sparse = pathlib.Path(td) / "dense" / "sparse"
    sparse.mkdir(parents=True)
    for n in ("cameras", "images", "points3D"):
        (sparse / f"{n}.bin").write_bytes(b"x")
    TXT = {"cameras.txt": "# c\n1 PINHOLE 100 80 90 90 50 40\n2 SIMPLE_RADIAL 100 80 90 50 40 0.01\n3 PINHOLE 100 80 90 90 50 40\n",
           "images.txt": "# i\n1 1 0 0 0 0 0 0 1 a.jpg\n10 10 0\n2 1 0 0 0 0 0 0 2 b.jpg\n11 11 1\n3 1 0 0 0 0 0 0 1 c.jpg\n12 12 2\n",
           "points3D.txt": "# p\n0 1 2 3 9 9 9 0.5 1 0 2 0\n1 1 2 3 9 9 9 0.5 1 1 2 1 3 0\n2 1 2 3 9 9 9 0.5 2 2 3 1\n"}
    seen = []

    def fake_run(cmd, cwd, log, watch=None):
        seen.append(cmd)
        out = pathlib.Path(cmd[cmd.index("--output_path") + 1])
        for name, text in TXT.items():
            (out / name).write_text(text)
    real, pipeline._run = pipeline._run, fake_run
    said = []
    try:
        assert pipeline.openmvs_ready_model(sparse, said.append) is True
    finally:
        pipeline._run = real
    assert seen and seen[0][1] == "model_converter", seen
    assert any("1 with a camera OpenMVS can't take: b.jpg" in l for l in said), said
    assert sorted(p.name for p in (sparse / "binary").iterdir()) == ["cameras.bin", "images.bin", "points3D.bin"] and not list(sparse.glob("*.bin"))
    cams = (sparse / "cameras.txt").read_text().split("\n")
    assert [c.split()[0] for c in cams if c] == ["1", "3"], cams
    imgs = [l for l in (sparse / "images.txt").read_text().splitlines() if l]
    assert [l.split()[9] for l in imgs[::2]] == ["a.jpg", "c.jpg"], imgs
    pts = [l.split() for l in (sparse / "points3D.txt").read_text().splitlines() if l]
    assert [p[0] for p in pts] == ["1"] and pts[0][8:] == ["1", "1", "3", "0"], pts      # b's observations gone; points seen once dropped
    # a model with nothing OpenMVS can't take: left as it is
    TXT["cameras.txt"] = "1 PINHOLE 100 80 90 90 50 40\n2 PINHOLE 100 80 90 90 50 40\n3 PINHOLE 100 80 90 90 50 40\n"
    pipeline._run = fake_run
    try:
        assert pipeline.openmvs_ready_model(sparse, said.append) is False
    finally:
        pipeline._run = real
print("a model OpenMVS can't import, tidied OK")


# --- only consistent cameras go on: a global placing that fails its check placed again by the incremental mapper (the
# one with more consistent cameras kept), then the cameras outside the largest agreeing group dropped
def consistent(first: dict, again: dict | None, mapper: str = "global"):
    with tempfile.TemporaryDirectory() as td:
        work = pathlib.Path(td)
        sparse = work / "sparse"
        model(sparse, "0", first["placed"])
        (sparse / "0" / "who").write_text("global")
        (work / pipeline.MAPPER_FILE).write_text(json.dumps({"mapper": mapper}))
        calls, logged = [], []

        def judge(m, db):
            j = first if (m / "who").read_text() == "global" else again
            return {"why": "model check: ...", "share": None, "failed": [], **j}

        def incremental(db, images, sp, w, log, tracker, n, least, internet, why):
            calls.append(("incremental", why))
            model(sp, "0", again["placed"])
            (sp / "0" / "who").write_text("incremental")
            return {"mapper": "incremental", "why": why}

        def fake_run(cmd, cwd, log, watch=None):
            calls.append(tuple(cmd[:2]))
            out = pathlib.Path(cmd[cmd.index("--output_path") + 1])
            (out / "who").write_text("dropped")
        saved = pipeline._judge_placing, pipeline._incremental_mapper, pipeline._run
        pipeline._judge_placing, pipeline._incremental_mapper, pipeline._run = judge, incremental, fake_run
        try:
            m, r = pipeline._keep_consistent(work / "db", work / "images", sparse, work, logged.append, Tracker([]), sparse / "0",
                                             first["placed"], first["placed"], 6, True)
        finally:
            pipeline._judge_placing, pipeline._incremental_mapper, pipeline._run = saved
        how = json.loads((work / pipeline.MAPPER_FILE).read_text())
        fell = json.loads((work / pipeline.FALLBACKS_FILE).read_text()) if (work / pipeline.FALLBACKS_FILE).exists() else []
        return r, how, fell, calls, logged, (work / "before_consistent_0" / "who").read_text() if (work / "before_consistent_0").exists() else None


SPLIT = {"ok": False, "failed": ["split"], "placed": 179, "keep": 82, "out": [f"x{i}.jpg" for i in range(97)]}
GOOD = {"ok": True, "failed": [], "placed": 160, "keep": 158, "out": ["a.jpg", "b.jpg"]}
r, how, fell, calls, logged, before = consistent(SPLIT, GOOD)
assert calls[0][0] == "incremental" and "failed its check (split)" in calls[0][1], calls
assert how["mapper"] == "incremental" and how["replaced_global"] == {"mapper": "global"} and how["consistent"]["kept"] == "incremental", how
assert before is None and r == 160 and "dropped" not in how["consistent"], ("an incremental placing is left whole", before, r, how)
assert fell[0]["step"] == "global_mapper_check" and fell[0]["kept"] == "incremental", fell
WORSE = {"ok": True, "failed": [], "placed": 40, "keep": 40, "out": []}
r, how, fell, calls, logged, before = consistent(SPLIT, WORSE)
assert how["mapper"] == "global" and how["consistent"]["kept"] == "global" and before == "global" and r == 179 - 97, (how, r)
assert any("the global mapper's is kept" in l for l in logged), logged
r, how, fell, calls, logged, before = consistent({**GOOD, "out": []}, None)
assert not calls and r == 160 and "dropped" not in how["consistent"], "a sound placing: nothing done"
r, how, fell, calls, logged, before = consistent(SPLIT, None, mapper="incremental")
assert not calls and r == 179 and before is None and "dropped" not in how["consistent"], "the incremental mapper's own: left whole"
print("only consistent cameras kept OK")

# cameras placed collapsed, from any mapper: dropped, their photos placed again against the rest; any collapsing again left out
looks, dropped, rest = [], [], []
saved = pipeline._collapsed, pipeline._drop_cameras, pipeline._place_rest
pipeline._drop_cameras = lambda model, names, work, log, what: dropped.append((what, names)) or True
pipeline._place_rest = lambda db, model, work, log, tracker, placed, n: rest.append(placed) or (model, placed + 70)
import modelcheck  # noqa: E402
saved_judge, saved_read = pipeline._disagreeing, modelcheck.read_model
modelcheck.read_model = lambda model: ({f"yt_a_{i:03d}.jpg": {} for i in range(40)} | {"v1.jpg": {}, "v2.jpg": {}}, [], 0.0)
pipeline._disagreeing = lambda db, model, names, untrusted: [n for n in names if n.endswith(("_001.jpg", "_002.jpg"))]
try:
    for found, case in ((([f"yt_a_{i:03d}.jpg" for i in range(72)], []), "block"), ((["v1.jpg", "v2.jpg"], ["v2.jpg"]), "again"), (([], []), "none")):
        pipeline._collapsed = lambda model, log, found=list(found): found.pop(0) if found else []
        dropped.clear(), rest.clear()
        record, said = {}, []
        m, r = pipeline._replace_collapsed(pathlib.Path("db"), pathlib.Path("sparse/0"), pathlib.Path("w"), said.append, Tracker([]),
                                           151, 183, 6, record)
        if case == "none":
            assert (r, dropped, rest, record) == (151, [], [], {}), "none: nothing done"
        elif case == "block":   # 40 of the 72 placed again, 2 of those off the model's turns: left out
            assert [w for w, _ in dropped] == ["collapsed", "placed_again_off"] and dropped[1][1] == ["yt_a_001.jpg", "yt_a_002.jpg"], dropped
            assert rest == [79] and r == 149 - 2 and len(record["placed_again"]) == 38 and "collapsed_again" not in record, (rest, r, record)
            assert "dropped 72 camera(s) placed collapsed" in said[0] and "38 of them placed again in agreement" in said[-1], said
        else:
            assert [w for w, _ in dropped] == ["collapsed", "collapsed_again"] and record["collapsed_again"] == ["v2.jpg"] and r == 218, (dropped, r)
            assert record["placed_again"] == ["v1.jpg", "v2.jpg"]
finally:
    pipeline._collapsed, pipeline._drop_cameras, pipeline._place_rest = saved
    pipeline._disagreeing, modelcheck.read_model = saved_judge, saved_read
print("collapsed cameras placed again OK")

# --- which mapper: MAPPER where the image sets it, else the site's choice (the admin page's mesh.mapper), sent with jobs
saved_mapper = pipeline.MAPPER
try:
    pipeline.MAPPER = ""
    meshopts.set_site({})
    assert pipeline.mapper_method() == "incremental" and meshopts.given() is None, "the default"
    meshopts.set_site({"method": "incremental"})
    assert pipeline.mapper_method() == "incremental" and meshopts.given() == {"method": "incremental"}, "sent even as the default"
    assert pipeline._global_mapper(pathlib.Path("db"), pathlib.Path("i"), pathlib.Path("s"), pathlib.Path("w"), print, Tracker([]), 10, 6,
                                   True) == (None, "the mapper chosen is 'incremental'")
    assert "method" not in meshopts.placing(), "not compared with what meshes were made from: their mapper.json says"
    meshopts.set_site({"method": "global"})
    assert pipeline.mapper_method() == "global"
    pipeline.MAPPER = "incremental"
    assert pipeline.mapper_method() == "incremental", "the image's own MAPPER wins"
finally:
    pipeline.MAPPER = saved_mapper
    meshopts.set_site({})
print("the site's choice of mapper OK")

# ---- a mesh made again from another's cameras as they were (kept): nothing placed or levelled, its model undistorted
import io  # noqa: E402
import shutil  # noqa: E402
import tarfile  # noqa: E402


def kept_mesh(where: pathlib.Path, names: list[str]) -> pathlib.Path:
    """A mesh folder whose kept reconstruction places these photos (no points), placed by the incremental mapper from the
    CPU's SIFT as judged better."""
    where.mkdir(parents=True)
    images = struct.pack("<Q", len(names)) + b"".join(
        struct.pack("<I7dI", i + 1, 1, 0, 0, 0, 0, 0, 5, 1) + n.encode() + b"\0" + struct.pack("<Q", 0) for i, n in enumerate(names))
    parts = {"model/images.bin": images, "model/cameras.bin": struct.pack("<Q", 0), "model/points3D.bin": struct.pack("<Q", 0),
             "pairs.db": b"", "build.json": json.dumps({"extract": {"device": "cpu"}, "mapper": {
                 "mapper": "incremental", "why": "the mapper chosen", "plain_sift_rejected": {"kept": "cpu"}}}).encode()}
    with tarfile.open(where / pipeline.reconstruction.FILE, "w:gz") as tar:
        for name, data in parts.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return where


with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    images, work, out, said, ran = td / "photos", td / "work", td / "out", [], []
    images.mkdir()
    for n in ("a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg", "f.jpg", "new.jpg"):
        (images / n).write_bytes(b"x")
    mesh = kept_mesh(td / "mesh", ["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg", "f.jpg"])

    def stop_at_undistort(cmd, cwd, log, watch=None):
        ran.append(cmd[1] if len(cmd) > 1 else cmd[0])
        if "image_undistorter" in cmd:
            raise Stop(cmd[cmd.index("--input_path") + 1])
    saved = pipeline._run, pipeline.COLMAP, pipeline._upright, pipeline.occlusion.available
    pipeline._run, pipeline.COLMAP = stop_at_undistort, "colmap"
    pipeline._upright = lambda *a, **k: (_ for _ in ()).throw(AssertionError("levelled again"))
    pipeline.occlusion.available = lambda: True
    try:
        try:
            pipeline.reconstruct_colmap_openmvs(images, work, out, said.append, False, internet=True, kept=mesh)
            raise AssertionError("should have gone on to undistorting")
        except Stop as e:
            assert str(e) == str(work / "sparse" / "0"), e
        assert ran == ["image_undistorter"], f"nothing placed: {ran}"
        assert all(pipeline._finished(work, s) for s in pipeline.KEPT_STEPS)
        how = json.loads((work / pipeline.MAPPER_FILE).read_text())
        assert how["cameras"] == "kept" and how["mapper"] == "incremental" and how["plain_sift_rejected"] == {"kept": "cpu"}, how
        assert json.loads((work / pipeline.EXTRACT_FILE).read_text()) == {"device": "cpu"}
        assert any("6 photos' cameras taken as they were, of the 7 here" in s for s in said), said
        # one of the photos its cameras are of gone: it can't be
        (images / "f.jpg").unlink()
        shutil.rmtree(work)
        try:
            pipeline.reconstruct_colmap_openmvs(images, work, out, said.append, False, internet=True, kept=mesh)
            raise AssertionError("a photo it placed is missing")
        except RuntimeError as e:
            assert "1 of the 6 photos its cameras are of aren't here (f.jpg)" in str(e), e
        try:
            pipeline._use_kept(td / "nothing", images, work, said.append, Tracker([]))
            raise AssertionError("no kept reconstruction")
        except RuntimeError as e:
            assert "kept no reconstruction" in str(e)
    finally:
        pipeline._run, pipeline.COLMAP, pipeline._upright, pipeline.occlusion.available = saved
print("made again from kept cameras OK")
# ---- photos done side by side come back in their order, with no more than twice the threads started ahead
import threading
import cores
started, most_ahead, handed = [], [0], []


def slow(i):
    started.append(i)
    most_ahead[0] = max(most_ahead[0], len(started) - len(handed))
    time.sleep(0.01 * (5 - i % 5))
    return i * i, threading.get_ident()


got = []
for r, ident in cores.each(slow, range(20), 3):
    handed.append(r)
    got.append(r)
assert got == [i * i for i in range(20)] and most_ahead[0] <= 7, (got, most_ahead)
assert [r for r, _ in cores.each(slow, range(4), 1)] == [0, 1, 4, 9]
assert cores.photo_threads(0.001, most=3) <= 3 and cores.photo_threads(1e6) == 1, "the memory free bounds it"
# a Mac's memory free, from vm_stat (no /proc there), and a limit on cores given where no container holds a job to it
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               65536.
Pages active:                            400000.
Pages inactive:                          131072.
Pages speculative:                        32768.
Pages wired down:                        150000.
Pages purgeable:                          32768.
"Translation faults":                 123456789.
"""
assert cores.mac_free_gb(VM_STAT) == 4.0, cores.mac_free_gb(VM_STAT)
assert cores.mac_free_gb("no such thing") is None
os.environ["BOULDERMESH_CPUS"] = "1.5"
try:
    assert cores.cpu_budget() == min(2, cores.cpu_budget.__wrapped__()), "a limit given rounds up, and never adds cores"
    os.environ["BOULDERMESH_CPUS"] = "many"
    assert cores.cpu_budget() == cores.cpu_budget.__wrapped__(), "one that isn't a number is no limit"
finally:
    del os.environ["BOULDERMESH_CPUS"]
print("photos side by side OK")
# ---- threads: one a core the container is given, and for feature extraction, no more than the memory free can take
saved = pipeline.cpu_budget, pipeline.memory_free_gb
try:
    pipeline.cpu_budget, pipeline.memory_free_gb = (lambda: 6), (lambda: 164.0)
    assert pipeline.extract_threads()[0] == 6 and pipeline.mvs_threads() == ["--max-threads", "6"], "a quota of 6 of 48"
    pipeline.cpu_budget, pipeline.memory_free_gb = (lambda: 32), (lambda: 18.0)
    n, why = pipeline.extract_threads()
    assert n == int((18 - pipeline.EXTRACT_RESERVE_GB) / pipeline.EXTRACT_GB_PER_THREAD) and "18 GB of memory is free" in why, (n, why)
    pipeline.memory_free_gb = lambda: 1.0
    assert pipeline.extract_threads()[0] == 1, "at least one"
    pipeline.memory_free_gb = lambda: None
    assert pipeline.extract_threads()[0] == 32, "memory not known: the cores"
    assert "--max-threads" in pipeline.texture_args(pathlib.Path("/nonexistent"), pathlib.Path("/nonexistent"), [])
    pipeline.cpu_budget = lambda: 6
    for step, opt in pipeline.COLMAP_THREADS.items():
        assert pipeline.colmap_threads([pipeline.COLMAP, step, "--x", "1"]) == [pipeline.COLMAP, step, "--x", "1", opt, "6"], step
    given = [pipeline.COLMAP, "mapper", "--Mapper.num_threads", "2"]
    assert pipeline.colmap_threads(given) == given, "a count already given is kept"
    assert pipeline.colmap_threads([pipeline.COLMAP, "model_converter"]) == [pipeline.COLMAP, "model_converter"]
    assert pipeline.colmap_threads(["DensifyPointCloud", "mapper"]) == ["DensifyPointCloud", "mapper"], "COLMAP's only"
finally:
    pipeline.cpu_budget, pipeline.memory_free_gb = saved
assert pipeline.OPTIONS_391["--FeatureExtraction.num_threads"] == "--SiftExtraction.num_threads", "3.9.1's spelling, for A/B tests"
assert 1 <= pipeline.cpu_budget() <= (os.cpu_count() or 1) and (pipeline.memory_free_gb() or 1) > 0
print("threads OK")

# ---- a GLB cut short, as TextureMesh's was when hal's disk filled as it wrote: its first bytes, then its header again


def glb(json_text: bytes, binary: bytes) -> bytes:
    j = json_text + b" " * (-len(json_text) % 4)
    b = binary + b"\0" * (-len(binary) % 4)
    return (b"glTF" + struct.pack("<II", 2, 12 + 8 + len(j) + 8 + len(b)) + struct.pack("<I", len(j)) + b"JSON" + j
            + struct.pack("<I", len(b)) + b"BIN\0" + b)


with tempfile.TemporaryDirectory() as td:
    good = glb(b'{"asset":{"version":"2.0"}}', b"\1" * 1000)
    cases = {"good": good, "short": good[:600], "header again": good[:500] + good[:20], "not glb": b"ply\n" + b"x" * 40}
    got = {}
    for name, data in cases.items():
        f = pathlib.Path(td) / f"{name}.glb"
        f.write_bytes(data)
        got[name] = pipeline.glb_problem(f)
    assert got["good"] is None, got
    assert "header says 1,056 bytes, and the file has 600" in got["short"] and "the file has 520" in got["header again"], got
    assert got["not glb"] == "not a binary glTF", got
print("incomplete GLBs found OK")
# ---- no points to build from: said as too few, not as OpenMVS's crash (InterfaceCOLMAP's map::at, ReconstructMesh's
# "cannot load point-cloud file"), which machines' failures were counted as until Dec 2, 2026
for kw, ran, why in (({"points": 0}, "image_undistorter", "placing found none"), ({"points": 5, "dense": False}, "DensifyPointCloud",
                                                                                    "densifying found none")):
    with tempfile.TemporaryDirectory() as td:
        try:
            run_until(pathlib.Path(td), **kw)
            raise AssertionError("went on")
        except RuntimeError as e:
            assert "too few points" in str(e) and why in str(e), e
print("no points OK")

# ---- import_scene(), as both meshing and texturing again use it: once more after tidying, only where tidying changed something
for tidied, want in ((True, 2), (False, 1)):
    runs, saved = [], (pipeline._run, pipeline.openmvs_ready_model, pipeline._mvs)
    def fake_import(cmd, cwd, log, watch=None):
        runs.append(cmd)
        if len(runs) == 1:
            raise RuntimeError("InterfaceCOLMAP crashed with SIGABRT (signal 6)")
    pipeline._run, pipeline.openmvs_ready_model, pipeline._mvs = fake_import, (lambda sparse, log: tidied), (lambda name: name)
    try:
        pipeline.import_scene(pathlib.Path("/dense"), pathlib.Path("/work"), lambda s: None)
        assert tidied
    except RuntimeError:
        assert not tidied
    finally:
        pipeline._run, pipeline.openmvs_ready_model, pipeline._mvs = saved
    assert len(runs) == want, runs
print("import tried again OK")

# ---- photos GPU SIFT left out without failing (Johnny can't lead, Dec 2026: 71 of 78): again on the GPU, then on the CPU
for gives, want_device, want_runs in (((78,), "gpu", []), ((7, 78), "gpu", ["1"]), ((7, 20, 30), "gpu+cpu", ["1", "1", "0"])):
    runs, counts, fell = [], list(gives), []
    saved = pipeline._run, pipeline.extracted, pipeline._fell_back
    pipeline._run = lambda cmd, cwd, log, watch=None: runs.append(cmd[-1])
    pipeline.extracted = lambda db: counts.pop(0) if len(counts) > 1 else counts[0]
    pipeline._fell_back = lambda work, step, why, log, **more: fell.append(step)
    try:
        got = pipeline._extract_left_out(["colmap", "feature_extractor"], pathlib.Path("/db"), 78, "gpu", pathlib.Path("/work"), lambda s: None)
    finally:
        pipeline._run, pipeline.extracted, pipeline._fell_back = saved
    assert (got, runs) == (want_device, want_runs), (gives, got, runs)
    assert fell == (["feature_extractor"] if want_device == "gpu+cpu" else []), fell
assert pipeline._extract_left_out([], pathlib.Path("/db"), 78, "cpu", pathlib.Path("/work"), lambda s: None) == "cpu"
print("photos left out on the GPU OK")

# ---- CPU SIFT killed for memory: again with half the threads, as long as it's for memory
import diagnostics
for fails, oom, want in ((0, True, ["16"]), (2, True, ["16", "8", "4"]), (1, False, None), (9, True, None)):
    runs = []
    def killed(cmd, cwd, log, watch=None, fails=fails, oom=oom):
        runs.append(cmd[cmd.index("--FeatureExtraction.num_threads") + 1])
        if len(runs) <= fails:
            raise diagnostics.ToolFailed("colmap4", -9, None, 1 if oom else 0)
    saved = pipeline._run
    pipeline._run = killed
    try:
        pipeline._extract_on_cpu(["colmap", "feature_extractor", "--FeatureExtraction.num_threads", "16"], 16, pathlib.Path("/w"), lambda s: None)
        assert want is not None and runs == want, (fails, oom, runs)
    except diagnostics.ToolFailed:
        assert want is None, (fails, oom, runs)
    finally:
        pipeline._run = saved
# ReconstructMesh killed for memory: on the machine with the most lately (or where what it came to says that one would
# run out too), again with its points twice as far apart; on a smaller one, handed back for a bigger one; where what
# others have isn't known, failed as before
def mesh_runs(fails, oom=True, here=120.0, most=128.0, peak=20.0, cmd=("ReconstructMesh", "scene_dense.mvs", "--min-point-distance", "2.5")):
    runs = []
    def killed(cmd, cwd, log, watch=None):
        runs.append(list(cmd))
        if len(runs) <= fails:
            e = diagnostics.ToolFailed("ReconstructMesh", -9, None, 1 if oom else 0)
            e.peak_gb = peak
            raise e
    saved = (pipeline._run, pipeline.MOST_MEMORY_GB, pipeline.MEMORY_HERE_GB)
    pipeline._run, pipeline.MOST_MEMORY_GB, pipeline.MEMORY_HERE_GB = killed, most, here
    try:
        pipeline._reconstruct_mesh(list(cmd), pathlib.Path("/w"), lambda s: None)
        return "made", runs
    except pipeline.NeedsMoreMemory as e:
        return f"handed back {e.need_gb:.0f}", runs
    except diagnostics.ToolFailed:
        return "failed", runs
    finally:
        pipeline._run, pipeline.MOST_MEMORY_GB, pipeline.MEMORY_HERE_GB = saved
dist = lambda runs: [r[r.index("--min-point-distance") + 1] for r in runs]  # noqa: E731
got, runs = mesh_runs(0)
assert got == "made" and dist(runs) == ["2.5"], (got, runs)
got, runs = mesh_runs(2)
assert got == "made" and dist(runs) == ["2.5", "5", "10"], "the biggest: coarser"
assert mesh_runs(3)[0] == "failed" and mesh_runs(1, oom=False)[0] == "failed"
got, runs = mesh_runs(1, here=28.0, peak=26.0)
assert got == "handed back 42" and len(runs) == 1, ("a smaller one: handed back, not coarser", got, runs)
assert mesh_runs(1, here=28.0, peak=26.0, most=90.0)[0] == "handed back 42"
got, runs = mesh_runs(1, here=28.0, peak=130.0)
assert got == "made" and dist(runs) == ["2.5", "5"], "it'd run out on the biggest too: coarser here"
assert mesh_runs(1, most=None)[0] == "failed" and mesh_runs(1, here=None)[0] == "failed", "unknown: as before"
got, runs = mesh_runs(1, cmd=("ReconstructMesh", "scene_dense.mvs"))     # OpenMVS 2.3, given none: its own 1.5, doubled
assert got == "made" and runs[1][-2:] == ["--min-point-distance", "3"], runs
assert pipeline.bigger_elsewhere(diagnostics.ToolFailed("DensifyPointCloud", -9, None, 0)) is None, "not for memory"
print("ReconstructMesh's memory OK")
# a thread's memory for 24 MP photos, as Johnny can't lead's took (1.5 GB each)
with tempfile.TemporaryDirectory() as td:
    from PIL import Image
    Image.new("RGB", (5712, 4284)).save(pathlib.Path(td) / "big.jpg")
    Image.new("RGB", (2000, 1500)).save(pathlib.Path(td) / "small.jpg")
    gb = pipeline.extract_gb_each(sorted(pathlib.Path(td).iterdir()))
    assert 1.3 < gb < 1.6, gb
    assert abs(pipeline.extract_gb_each([pathlib.Path(td) / "small.jpg"]) - (pipeline.EXTRACT_GB_PER_THREAD + 3e6 * 16 / 1e9)) < 1e-9
print("CPU SIFT's memory OK")

# ---- own photos too big for the GPU free: their features found on the CPU at once, not left out by GPU SIFT
import siftmem
with tempfile.TemporaryDirectory() as td:
    from PIL import Image
    Image.new("RGB", (5712, 4284)).save(pathlib.Path(td) / "a.jpg")
    assert 8500 < siftmem.need_mb([pathlib.Path(td) / "a.jpg"], False) < 9000, "8,240 MiB measured, and room"
    assert 5000 < siftmem.need_mb([pathlib.Path(td) / "a.jpg"], True) < 5500, "4,834 MiB measured at 2,400 px"
    said, saved = [], pipeline.gpu_free_mb
    for free, want in ((8037, False), (13000, True), (None, True)):
        pipeline.gpu_free_mb = lambda free=free: free
        try:
            assert pipeline._sift_room(pathlib.Path(td), said.append) == want, free
        finally:
            pipeline.gpu_free_mb = saved
    assert len(said) == 1 and "8037 MB is free: on the CPU" in said[0], said
print("GPU SIFT's room OK")

# a failed tool's kit (failure_kit()): what it was given and its logs, as a machine's job keeps it to send back
import tarfile  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    (tmp / "work" / "dense" / "sparse").mkdir(parents=True)
    (tmp / "work" / "dense" / "images").mkdir()
    (tmp / "work" / "dense" / "sparse" / "points3D.bin").write_bytes(b"p" * 1000)
    (tmp / "work" / "dense" / "images" / "a.jpg").write_bytes(b"j" * 1000)
    (tmp / "work" / "InterfaceCOLMAP-1.log").write_text("said\n")
    (tmp / "work" / "big.bin").write_bytes(b"b" * 3000)
    said, was = [], (pipeline.KIT_DIR, pipeline.KIT_FILE_MB, pipeline.KIT_MOST, pipeline.KIT_MB)
    try:
        pipeline.KIT_DIR, pipeline.KIT_FILE_MB, pipeline.KIT_MOST = None, 2000 / 2**20, 2
        assert pipeline.failure_kit(["InterfaceCOLMAP", "-i", "dense"], tmp / "work", 1, said.append) is None, "only where a job keeps them"
        pipeline.KIT_DIR = tmp / "failed"
        cmd = ["/usr/bin/InterfaceCOLMAP", "-i", str(tmp / "work" / "dense"), "-o", "scene.mvs", "-w", str(tmp / "work")]
        kit = pipeline.failure_kit(cmd, tmp / "work", 1, said.append)
        with tarfile.open(kit) as t:
            names = t.getnames()
            about = json.loads(t.extractfile("kit.json").read())
        assert names[0] == "kit.json" and names[1].endswith("InterfaceCOLMAP-1.log") and any(n.endswith("sparse/points3D.bin") for n in names), names
        assert not any(n.endswith(("a.jpg", "big.bin")) for n in names), "photos are the server's, and a file over the most is listed only"
        assert about["cmd"] == cmd and about["code"] == 1 and len(about["files"]) == 4 and len(about["kept"]) == 2, about
        assert said and "2 of 4 files" in said[-1], said
        pipeline.failure_kit(cmd, tmp / "work", 1, said.append)
        assert pipeline.failure_kit(cmd, tmp / "work", 1, said.append) is None and len(list((tmp / "failed").glob("*.tar"))) <= 2, "KIT_MOST at most"
        # with room for one more file than its logs, what's in the folder it was given beats a smaller one beside it
        # (fe94f2a870ae's kit kept models set aside in work/, not dense/sparse's, Dec 17)
        (tmp / "work" / "aside.bin").write_bytes(b"s" * 500)
        pipeline.KIT_DIR, pipeline.KIT_MB = tmp / "failed-2", 1200 / 2**20
        with tarfile.open(pipeline.failure_kit(cmd, tmp / "work", 1, said.append)) as t:
            names = t.getnames()
        assert len(names) == 3 and names[2].endswith("sparse/points3D.bin"), names
    finally:
        pipeline.KIT_DIR, pipeline.KIT_FILE_MB, pipeline.KIT_MOST, pipeline.KIT_MB = was
print("failed tools' kits OK")
print("ALL PIPELINE TESTS PASSED")
