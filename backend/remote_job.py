#!/usr/bin/env python3
"""One reconstruction on a compute node (compute.py, pullwork.py): a job directory's photos/ and masks/ in, and its
task.json's {mapper} if an area sent one (meshopts.py), its out/ (the mesh, its textures, cameras.json, orientation.json)
and new masks out; with kept/ and task.json's unplaced_ok, an add that places none of its photos sends back the masks
alone, and its result says so ("unplaced": the add's record). Or, with --task, another job on a
mesh/ (its files) and the photos placed in it: finding its beta (beta.py), from videos/ (its videos, as youtube's
cache keeps them), or its size (scale.py), with task.json's {climbs, videos, known}; what that makes goes in out/.
Or filtering a harvest's photos/ for those of other rocks (relevance.py): with more/ (anchors from its boulder's other
harvests), cache.sqlite (what the server's cache knows of them) and task.json's {methods, more, prior, matcher}; out/
gets relevance.json (its report, nothing moved) and cache.sqlite, with what it worked out; with task.json's
{diversity, order} too, diversity.json: the viewpoint check (diversity.assess_unique()) of the photos it kept, in order.
Or fitting a capture's scenery (splat.py fit_capture()): mesh/, photos/ (the capture's photos the mesh placed), masks/,
scenery/ (its frames) and task.json (splat.capture_task()); out/ gets the splat, its small copy, scene.json and the
panorama (a capture of the scenery alone: scenery/, task.json and, from a fit before, kept/scene-placing.npz, where its frames
were placed then; out/ gets that too when they're placed now). Or packing a mesh's textures tighter (texrepack.py): mesh/ (its mesh.glb and textures) and task.json's {slow};
out/ gets the new mesh.glb, the textures packed again and texrepack.json. Or making a mesh's copies for viewing
(glbpack.py): mesh/ (its GLB, the textures whose JPEG copies are wanted, and old copies to look at) and task.json {glb,
preview, middle, keep, look, textures}; out/ gets the copies, made.json and smaller/. Or drawing its picture (thumbs.py)
from the site: task.json {url}; out/ gets large.jpg and small.jpg. Or painting its backdrop (bowl.py): mesh/ (its GLB,
cameras.json, and its cleanup and size if it has them), photos/ (those it placed) and masks/; out/ gets scene-bowl.webp
and bowl.json, or bowl.json alone, saying why it has none. Or texturing it again, keeping its shape (textureagain.py):
mesh/ (its mesh.glb and its kept reconstruction), photos/ (those it placed) and masks/; out/ gets the new GLB, its
textures and texture.json, how it was textured. Or the climber's body through goes on its climbs (body.py): mesh/ (its
files), videos/ (the goes' videos) and task.json's {goes, videos (each url's file)}, with SAM 3D Body's weights in the
models cache (the worker script fetches them from the server); out/ gets body.json and a body-<key>.json for each go.
Or timing TextureMesh for a test (texturetest_task()): scene/ (an OpenMVS scene, its mesh and the photos it names) and
task.json; out/ gets its whole log and the time each of its stages ended. Or embedding hold makers' shop pictures
(holdmakers.py): photos/ and task.json {todo: [[product, image file]]}, or gym library holds' crops as they are
(whole: true, todo: [[hold, crop file]]); out/ gets pieces.npz. Or finding a mesh's
stray pieces (meshclean.py), for one too big for the server's memory: mesh/ (its mesh.glb, and for a hand edit, its
cleanup and edit.bin, a bit for each face, or stroke.json, the line drawn on a simplified copy) and task.json {op: clean,
cut, hide or show}; out/ gets cleanup.json and cleanup_faces.bin. Or looking a gym capture's mesh over (gyms.look()),
for one too big for the server's memory: mesh/ (its mesh.glb, and its cleanup; in mesh/gymlook/, prior.npz and details/,
its holds meshed again in full detail, as PLYs) and task.json (gyms.look_task()); out/ gets look.json and look.npz.
Or taking its photos' own light out of its textures, for the viewer's Sun mode (delight.py): mesh/ (its GLB, its
textures' copies in smaller/, cameras.json, its cleanup, and of its tiles and baked copies that have textures of their
own, the GLBs in tiles/ and packed/) and task.json {glb, images, atlases}; out/ gets each texture with its light taken
out (g<n>.jpg), their smaller copies (g<n>-<side>.jpg) and delit.json.

usage: remote_job.py <job dir> [--task beta|scale|filter|splat|repack|pack|thumb|bowl|texture|body|texturetest|makers|bake|clean|gymlook|delight]
       [--internet] [--gpu]

Prints the pipeline's log, with its progress as "@@progress <step> <fraction> <detail as JSON>" lines
and the result as "@@result <JSON>", which the server reads back.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checkpoint  # noqa: E402
import meshopts  # noqa: E402
import pipeline  # noqa: E402
from progress import Tracker  # noqa: E402


class PrintedTracker(Tracker):
    """A tracker that prints its progress for the server to follow."""

    def update(self, key: str, frac: float = 0.0, detail: str | None = None, upto: float | None = None) -> None:
        super().update(key, frac, detail, upto=upto)
        print(f"@@progress {key} {frac:.4f} {json.dumps(detail) if detail is not None else ''}".rstrip(), flush=True)
        s = self._step(key)
        if s is not None and s["state"] == "running":     # when it began and last moved on here, for a server restarted since
            print(f"@@times {key} {s.get('started', 0):.1f} {s.get('frac_at', 0):.1f} {s.get('upto', 0):.4f}", flush=True)


# what each task makes in its mesh's folder, which goes back
MADE = {"beta": re.compile(r"beta\.json|beta_poses\.json|beta_[0-9a-f]{8}\.(?:jpg|seen\.json\.gz)"),
        "scale": re.compile(r"scale\.json|poses\.json|scale_people\.json|objects\.json"),
        "splat": re.compile(r"scene\.splat|scene-small\.splat|scene\.json|scene-pano\.webp|scene-back\.webp|scene-cameras\.json|scene-placing\.npz"),
        "repack": re.compile(r"mesh\.glb|.+-tight\.png|texrepack\.json|scene_dense_mesh_texture_g[0-9a-f]+-\d+\.png|faces-order\.bin"),
        "bowl": re.compile(r"scene-bowl\.webp|bowl\.json"),
        "clean": re.compile(r"cleanup\.json|cleanup_faces\.bin"),
        "detail": re.compile(r"details\.json|[A-Za-z0-9_-]{1,20}\.ply")}


def abtest_task(job: Path, gpu: bool, log) -> int:
    """Mesh the same photos with each COLMAP named in task.json's "order" ("3.9.1", "4.2.1"), one after the other on
    this machine, into out/<version>/ (the mesh, its records and timings) and out/summary.json: for each, how long it
    took, its tools' times by step, photos placed, faces, and its model's check. Meshes nothing for the site."""
    import time
    import timings
    args = json.loads((job / "task.json").read_text())
    summary = {"order": args["order"], "runs": {}}
    for version in args["order"]:
        log(f"@@abtest {version}: starting")
        out, lines = job / "out" / version, []
        t0 = time.time()
        said = lambda line, lines=lines: (lines.append(line), log(line))  # noqa: E731
        run = {"version": version}
        try:
            with pipeline.use_colmap(version), meshopts.using(args.get("mapper")):
                pipeline.reconstruct(job / "photos", job / f"work-{version}", out, said, gpu, internet=True,
                                     tracker=PrintedTracker(pipeline.steps()))
        except Exception as e:  # noqa: BLE001 - the other is still made
            run["failed"] = f"{type(e).__name__}: {e}"
        run["seconds"] = round(time.time() - t0)
        rec = timings.record("\n".join(lines), None, t0, time.time(), "here", None, False)
        run.update(tools_seconds=rec["tools_seconds"], cpu_seconds=rec["cpu_seconds"], placed=rec["placed"], photos_in=rec["photos_in"],
                   faces=timings.face_count(out), steps=[(t["step"], t["seconds"]) for t in rec["tools"]])
        for name in ("check.json", "pipeline.json", "fallbacks.json", "mapper.json"):
            try:
                run[name.split(".")[0]] = json.loads((out / name).read_text())
            except (OSError, ValueError):
                pass
        if out.is_dir():
            (out / "job.log").write_text("\n".join(lines) + "\n")
        summary["runs"][version] = run
        shutil.rmtree(job / f"work-{version}", ignore_errors=True)
    (job / "out").mkdir(parents=True, exist_ok=True)
    (job / "out" / "summary.json").write_text(json.dumps(summary, indent=1))
    print("@@result " + json.dumps({"mesh": "", "abtest": True}), flush=True)     # "mesh" is what makes it a result (compute.follow())
    return 0


def splat_task(job: Path, log) -> int:
    """Fit a capture's scenery (splat.fit_capture()) into out/. One of the scenery alone says how far it's got in its
    own steps (splat.walk_parts(): its frames placed, read, and fitted), for its project's card."""
    import time
    import gputurn
    import splat
    only = bool(json.loads((job / "task.json").read_text()).get("splat_only"))
    tracker = PrintedTracker(splat.walk_parts() if only else [("splat", "Fit the scenery", 1)])
    if not only:
        tracker.update("splat", 0.0)
    last: dict = {}

    def progress(part: str, frac: float = 0.0, detail: str | None = None, upto: float | None = None) -> None:
        key, now = splat.WALK_PARTS[part][0], time.time()
        if last.get("key") == key and upto is None and frac < 1 and now - last["at"] < 1:      # not each of a thousand frames
            return
        last.update(key=key, at=now)
        tracker.update(key, frac, detail, upto=upto)

    def said(line: str) -> None:
        log(line)
        if _step(line):
            tracker.update("splat", _step(line))
    try:
        with gputurn.turn("splat", said):
            record = splat.fit_capture(job, job / "out", said, progress=progress)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    made = sorted(f.name for f in (job / "out").iterdir() if f.is_file() and MADE["splat"].fullmatch(f.name))
    print("@@result " + json.dumps({"mesh": "", "files": made, "splats": record.get("splats")}), flush=True)
    return 0


def bowl_task(job: Path, log) -> int:
    """A mesh's backdrop from the photos it placed (bowl.make()) into out/: its picture and bowl.json, or bowl.json
    alone, saying why it has none."""
    import bowl
    tracker = PrintedTracker([("bowl", "Paint its backdrop", 1)])
    tracker.update("bowl", 0.0)
    out = job / "out"
    out.mkdir(exist_ok=True)
    try:
        record = bowl.make(job / "mesh", job / "photos", job / "masks" if (job / "masks").is_dir() else None, out, log)
    except bowl.Unusable as e:
        log(f"no backdrop: {e}")
        record = bowl.none(out, str(e))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    made = sorted(f.name for f in out.iterdir() if f.is_file() and MADE["bowl"].fullmatch(f.name))
    print("@@result " + json.dumps({"mesh": "", "files": made, "none": record.get("none"), "seen": record.get("seen")}), flush=True)
    return 0


def texture_task(job: Path, log) -> int:
    """Texture a mesh again, keeping its shape (textureagain.texture_again()), into out/: the new GLB, its textures and
    how it was textured. On the CPU: the few people masks its photos may lack are made there too, as on the server."""
    import textureagain
    tracker = PrintedTracker([("texture", "Texture it again", 1)])
    tracker.update("texture", 0.0, "starting")
    if not textureagain.available():
        print(f"FAILED: {textureagain.LACKED}", flush=True)
        return 1
    at = {"step": None, "frac": -1.0}

    def progress(step: str, frac: float) -> None:      # a line for each step, and each hundredth of the whole
        if step != at["step"] or frac - at["frac"] >= 0.01:
            at.update(step=step, frac=frac)
            tracker.update("texture", min(max(frac, 0.0), 1.0), step)
    args = json.loads((job / "task.json").read_text()) if (job / "task.json").exists() else {}
    try:
        new = textureagain.texture_again(job / "mesh", job / "photos", job / "masks" if (job / "masks").is_dir() else None,
                                         job / "work", log, progress=progress, was=args.get("if_changed"))
        made = textureagain.collect(new, job / "out")
    except textureagain.Unchanged as e:
        log(f"not textured again: {e}")
        print("@@result " + json.dumps({"mesh": "", "files": [], "unchanged": str(e)}), flush=True)
        return 0
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    finally:
        shutil.rmtree(job / "work", ignore_errors=True)
    print("@@result " + json.dumps({"mesh": "", "files": made}), flush=True)
    return 0


def repack_task(job: Path, log) -> int:
    """Pack a mesh's textures tighter (texrepack.repack()) into out/: the textures it keeps as they were aren't sent
    back, as the server has them."""
    import texrepack
    args = json.loads((job / "task.json").read_text()) if (job / "task.json").exists() else {}
    tracker = PrintedTracker([("repack", "Pack its textures tighter", 1)])
    tracker.update("repack", 0.0)
    if not texrepack.available():
        print(f"FAILED: {texrepack.LACKED}, which packs textures", flush=True)
        return 1
    glb = job / "mesh" / "mesh.glb"
    total = max(1, len(texrepack.images_of(glb)))

    def said(line: str) -> None:
        log(line)
        m = re.match(r"texture (\d+):", line)
        if m:
            tracker.update("repack", min(1.0, (int(m[1]) + 1) / total))
        m = re.match(r"region (\d+) of (\d+):", line)
        if m:
            tracker.update("repack", min(1.0, (int(m[1]) + 1) / int(m[2])))
    try:
        rec = texrepack.repack(glb, job / "out", slow=bool(args.get("slow", True)), log=said)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    made = []
    for f in sorted((job / "out").iterdir()):
        if f.is_file() and MADE["repack"].fullmatch(f.name):
            made.append(f.name)
        elif f.is_file():
            f.unlink()
    print("@@result " + json.dumps({"mesh": "", "files": made, "share": rec["share"]}), flush=True)
    return 0


def body_task(job: Path, log) -> int:
    """The climber's body through each go task.json names (body.py), into out/."""
    import body
    from climbs.common import CACHE_DIR
    args = json.loads((job / "task.json").read_text())
    weights = CACHE_DIR.parent / "models" / body.SAM_NAME
    missing = [n for n in body.SAM_FILES if not (weights / n).is_file()]
    if missing:
        print(f"FAILED: SAM 3D Body's weights aren't in the models cache ({', '.join(missing)}): the worker script fetches them", flush=True)
        return 1
    videos = {u: job / "videos" / Path(n).name for u, n in (args.get("videos") or {}).items()}
    tracker = PrintedTracker([("body", "The climber's body", 1)])
    try:
        record = body.make(job / "mesh", videos, args.get("goes") or [], job / "out", weights, log,
                           report=lambda frac: tracker.update("body", frac), clips=job / "clips")
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    print("@@result " + json.dumps({"mesh": "", "made": len(record["goes"]), "failed": len(record["failed"])}), flush=True)
    return 0


def _names(names) -> list[str]:
    """Plain file names only."""
    if any(not isinstance(n, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._ -]*", n) for n in names):
        raise ValueError("a file's name isn't one")
    return list(names)


def pack_task(job: Path, log) -> int:
    """Make a mesh's copies for viewing, and its textures', into out/."""
    import glbpack
    import texcopies
    args, mesh, out = json.loads((job / "task.json").read_text()), job / "mesh", job / "out"
    if not glbpack.available():
        print(f"FAILED: {glbpack.LACKED}", flush=True)
        return 1
    try:
        out.mkdir(exist_ok=True)
        for name in _names(args["textures"]):
            texcopies.shrink_texture(mesh / name)
        if (mesh / "smaller").is_dir():
            shutil.move(str(mesh / "smaller"), str(out / "smaller"))
        look = {lod: mesh / _names([f])[0] for lod, f in args["look"].items() if lod in glbpack.LODS}
        made = glbpack.make(mesh / _names([args["glb"]])[0], out, int(args["preview"]), int(args["middle"]), set(args["keep"]), look,
                            hidden=mesh / "hidden.bin" if (mesh / "hidden.bin").is_file() else None, holds=args.get("holds"))
        made["did"] = ["filled", "holds", *(["cut"] if (mesh / "hidden.bin").is_file() else [])]     # an older image does none of them
        (out / "made.json").write_text(json.dumps(made))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    print("@@result " + json.dumps({"mesh": "", "files": sorted(f.name for f in out.iterdir())}), flush=True)
    return 0


def bake_task(job: Path, log) -> int:
    """Bake a mesh's copies that stalled (copybake.py) into out/: <lod>.glb, <lod>.faces.bin, their textures and made.json."""
    import copybake
    args, mesh, out = json.loads((job / "task.json").read_text()), job / "mesh", job / "out"
    if not copybake.available():
        print(f"FAILED: {copybake.LACKED}", flush=True)
        return 1
    try:
        hidden = mesh / "hidden.bin"
        wants = {lod: int(n) for lod, n in args["wants"].items() if lod in copybake.SIDES}
        made = copybake.bake(mesh / _names([args["glb"]])[0], out, wants, holds=args.get("holds"),
                             hidden=hidden.read_bytes() if hidden.is_file() else None, log=log)
        (out / "made.json").write_text(json.dumps(made))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    print("@@result " + json.dumps({"mesh": "", "files": sorted(f.name for f in out.iterdir())}), flush=True)
    return 0


def detail_task(job: Path, gpu: bool, log) -> int:
    """Mesh each of a board's holds again at its photos' full size, from those that see it nearest (holddetail.run(),
    without the solid to print), from a mesh's kept reconstruction: task.json's holds ({id, p, r_m}) and mpu, mesh/
    its mesh.glb and reconstruction, photos/ its placed photos. Into out/: details.json and <id>.ply for each tied."""
    import holddetail

    import gyms
    import reconstruction
    args = json.loads((job / "task.json").read_text())
    holds = args.get("holds") or []
    tracker = PrintedTracker([("detail", "Mesh each hold at full size", 1)])
    tracker.update("detail", 0.0, f"{len(holds)} holds")
    if not (pipeline._mvs("DensifyPointCloud") and pipeline._mvs("ReconstructMesh")):
        print("FAILED: this machine has no OpenMVS", flush=True)
        return 1
    done = [0]

    def tool(cmd: list[str], cwd) -> None:
        exe = (pipeline._mvs_cuda(cmd[0]) if gpu else None) or pipeline._mvs(cmd[0]) or cmd[0]
        pipeline._run([exe, *cmd[1:]], Path(cwd), lambda s: None)

    def said(line: str) -> None:
        log(line)
        if line.startswith("detail "):
            done[0] += 1
            tracker.update("detail", min(1.0, done[0] / max(1, len(holds))), line[:80])
    try:
        if reconstruction.unpack(job / "mesh", job / "kept") is None:
            raise RuntimeError("no kept reconstruction was sent")
        V, F = gyms.read_mesh(job / "mesh")
        (job / "out").mkdir(exist_ok=True)
        rec = holddetail.run(job / "kept" / "model", job / "photos", (V, F), holds, job / "out", job / "work", float(args["mpu"]), said, tool,
                             split=bool(args.get("split")), solid=False)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    finally:
        shutil.rmtree(job / "work", ignore_errors=True)
        shutil.rmtree(job / "kept", ignore_errors=True)
    made = sorted(f.name for f in (job / "out").iterdir() if f.is_file() and MADE["detail"].fullmatch(f.name))
    for f in (job / "out").iterdir():
        if f.is_file() and f.name not in made:
            f.unlink()
    print("@@result " + json.dumps({"mesh": "", "files": made, "tied": sum(1 for h in rec["holds"] if h.get("status") != "untied")}), flush=True)
    return 0


def tiles_task(job: Path, log) -> int:
    """Make a mesh's tiles (tiles.py) into out/: tiles.json and each tile's files, side by side."""
    import tiles
    args, mesh, out = json.loads((job / "task.json").read_text()), job / "mesh", job / "out"
    if not tiles.available():
        print(f"FAILED: {copybake_lacked()}", flush=True)
        return 1
    tracker = PrintedTracker([("tiles", "Make its tiles", 1)])
    tracker.update("tiles", 0.0)
    try:
        hidden = mesh / "hidden.bin"
        work = job / "work"
        tiles.build(mesh / _names([args["glb"]])[0], work, hidden=hidden.read_bytes() if hidden.is_file() else None, log=log,
                    progress=lambda f: tracker.update("tiles", f), stamp=args.get("stamp"))
        out.mkdir(exist_ok=True)
        for f in (work / tiles.DIR).iterdir():
            f.replace(out / f.name)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    print("@@result " + json.dumps({"mesh": "", "files": sorted(f.name for f in out.iterdir())}), flush=True)
    return 0


def copybake_lacked() -> str:
    import copybake
    return copybake.LACKED


def clean_task(job: Path, log) -> int:
    """Find a mesh's stray pieces (meshclean.clean()), or change its cleanup by a hand edit (meshclean.edit(), task.json's
    op, the faces chosen in mesh/edit.bin, and a cut's sides after them), or mend it (op "mend": meshclean.mend(), out/
    empty where nothing was), into out/: cleanup.json and cleanup_faces.bin."""
    import numpy as np

    import meshclean
    args = json.loads((job / "task.json").read_text()) if (job / "task.json").exists() else {}
    op = args.get("op") or "clean"
    tracker = PrintedTracker([("clean", "Find its stray pieces", 1)])
    tracker.update("clean", 0.0, op)
    mesh, made = job / "mesh", 0
    try:
        if op == "clean":
            for name in (meshclean.JSON_FILE, meshclean.FACES_FILE):
                (mesh / name).unlink(missing_ok=True)
            meshclean.clean(mesh, log, force=True)
        elif op == "mend":      # the small pieces hidden by the rule that are part of the surface now
            mended = meshclean.mend(mesh, log)
            if not mended:      # nothing to put in place: the server notes it looked
                (job / "out").mkdir(exist_ok=True)
                tracker.update("clean", 1.0, op)
                print("@@result " + json.dumps({"mesh": "", "files": [], "mended": 0}), flush=True)
                return 0
        else:
            record = meshclean.load(mesh)
            if not record:
                raise ValueError("no cleanup was sent to edit")
            if (mesh / "stroke.json").is_file():     # drawn on a simplified copy: its faces chosen here (strokepick.py)
                _, made = meshclean.edit(mesh, op, None, stroke=json.loads((mesh / "stroke.json").read_text()))
            else:
                bits, size = np.frombuffer((mesh / "edit.bin").read_bytes(), np.uint8), (record["faces"] + 7) // 8
                got = [np.unpackbits(bits[k * size:(k + 1) * size], bitorder="little")[:record["faces"]].astype(bool)
                       for k in range(min(3, len(bits) // size))]
                side = got[1].astype(np.int8) - got[2] if len(got) == 3 else None   # a cut's sides, after its faces
                _, made = meshclean.edit(mesh, op, got[0], side)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    (job / "out").mkdir(exist_ok=True)
    files = [meshclean.JSON_FILE, meshclean.FACES_FILE]
    for name in files:
        shutil.copy(mesh / name, job / "out" / name)
    tracker.update("clean", 1.0, op)
    print("@@result " + json.dumps({"mesh": "", "files": files, "made": made, **({"mended": mended} if op == "mend" else {})}), flush=True)
    return 0


def thumb_task(job: Path, log) -> int:
    """Draw a mesh's picture from the site's own page, into out/."""
    import thumbs
    args = json.loads((job / "task.json").read_text())
    if not thumbs.available() or not str(args.get("url")).startswith("https://"):
        print(f"FAILED: {thumbs.LACKED}", flush=True)
        return 1
    (job / "out").mkdir(exist_ok=True)
    r = thumbs.Renderer(10)
    try:
        took = r.draw(args["url"], job / "out" / thumbs.LARGE)
        thumbs.shrink(job / "out" / thumbs.LARGE, job / "out" / thumbs.SMALL_FILE)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    finally:
        r.close()
    print("@@result " + json.dumps({"mesh": "", "files": [thumbs.LARGE, thumbs.SMALL_FILE], "seconds": took}), flush=True)
    return 0


def _step(line: str) -> float:
    """How far a splat's fitting is, from its log line ("splat: step 3001 of 15000, ..."); 0 if it doesn't say."""
    m = re.search(r"step (\d+) of (\d+)", line)
    return int(m[1]) / int(m[2]) if m else 0.0


def filter_task(job: Path, log) -> int:
    """Filter a harvest's photos as the server would (relevance.filter_photos()), reporting only: the server moves those
    rejected. Its cache is the one sent, so that pairs known there aren't matched again, and what's new goes back."""
    from climbs import relevance
    args = json.loads((job / "task.json").read_text())
    relevance.CACHE_FILE = job / "cache.sqlite"
    if args.get("matcher") in relevance.MATCHERS:
        relevance.MATCHER = args["matcher"]
    photos = sorted(p for p in (job / "photos").iterdir() if p.is_file())
    more = [job / m for m in args.get("more") or [] if (job / m).is_file()]
    tracker = PrintedTracker([("filter", "Filter off-topic photos", 1)] +
                             ([("diversity", "Check viewpoint diversity", 1)] if args.get("diversity") else []))
    try:
        report = relevance.filter_photos(photos, None, log, methods=args.get("methods"), more_anchors=more,
                                         progress=lambda f=0.0, d=None: tracker.update("filter", f, d), prior=args.get("prior"),
                                         unsure=args.get("unsure"), footage=args.get("footage"))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    (job / "out").mkdir(exist_ok=True)
    (job / "out" / "relevance.json").write_text(json.dumps(report))
    if args.get("diversity"):
        diversity_task(job, [n for n in args.get("order") or [] if n in set(report["kept"])],
                       lambda f=0.0, d=None: tracker.update("diversity", f, d), log)
    if relevance.CACHE_FILE.is_file():
        shutil.copy(relevance.CACHE_FILE, job / "out" / "cache.sqlite")
    print("@@result " + json.dumps({"mesh": "", "files": sorted(f.name for f in (job / "out").iterdir())}), flush=True)
    return 0


def diversity_task(job: Path, kept: list[str], progress, log) -> None:
    """The viewpoint check of a harvest's photos kept, in the server's order, into out/diversity.json with this
    OpenCV's version, which the server uses only if its own is the same. Nothing written if it fails, or without
    OpenCV: the server then checks them itself."""
    from climbs import diversity
    try:
        import cv2
        report = diversity.assess_unique([job / "photos" / n for n in kept], log, progress=progress)
    except Exception as e:  # noqa: BLE001 - the server checks them instead
        log(f"diversity check failed here, for the server to do: {type(e).__name__}: {e}")
        return
    if (report.get("view_graph") or {}).get("available"):
        (job / "out" / "diversity.json").write_text(json.dumps({"opencv": cv2.__version__, "report": report}))


TEST_SAY_EVERY = 60     # seconds between a texture test's progress lines sent to the server (all go in its texture.log)
_PROGRESS = re.compile(r"\(\s*([\d.]+)%")


def makers_task(job: Path, gpu: bool, log) -> int:
    """The pieces of hold makers' shop pictures, embedded (holdmakers.embed_photos()) into out/pieces.npz: on the GPU,
    in its turn, where there is one, else the CPU. The model's weights come from Hugging Face the first time, into the
    models cache."""
    import os
    import gputurn
    import holdmakers
    import numpy as np
    import torch
    task = json.loads((job / "task.json").read_text())
    todo, whole = [(str(p), str(f)) for p, f in task["todo"]], bool(task.get("whole"))
    tracker = PrintedTracker([("makers", "Embed the gym holds' pictures" if whole else "Embed the shops' pictures", 1)])
    tracker.update("makers", 0.0, f"{len(todo)} pictures")
    out = job / "out"
    out.mkdir(exist_ok=True)
    device = "cuda" if gpu and torch.cuda.is_available() else "cpu"
    try:
        net = holdmakers.model(Path(os.environ.get("DATA_DIR", "/data")) / "cache" / "models", log, device)
        E, prod, img = [], [], []

        def done(e, p, i):
            E.append(e)
            prod.extend(p)
            img.extend(i)
            tracker.update("makers", len(set(img)) / max(1, len(todo)))
        with gputurn.turn("embedding the shops' pictures", log) if device == "cuda" else contextlib.nullcontext():
            holdmakers.embed_photos(job / "photos", todo, net, log, done=done, whole=whole)
        np.savez(out / "pieces.npz", E=np.concatenate(E).astype(np.float32) if E else np.zeros((0, 0), np.float32),
                 product=np.array(prod), image=np.array(img), model=np.array(holdmakers.TAG))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    tracker.update("makers", 1.0)
    print("@@result " + json.dumps({"mesh": "", "files": ["pieces.npz"], "pieces": len(prod), "photos": len(set(img)), "device": device}), flush=True)
    return 0


def texturetest_task(job: Path, log) -> int:
    """Time TextureMesh on a test's inputs (the server's texture tests), as a mesh is textured but with nothing kept for
    the site. scene/ holds the OpenMVS scene, its mesh and the photos the scene names (by paths relative to it); or,
    with "from_mesh", mesh/, photos/ and masks/ as texturing a mesh again has them, from which that scene is made here
    first (textureagain.prepare()). openmvs/, if sent, a build of TextureMesh to time in place of the image's
    (bin/TextureMesh and its lib/).

    task.json: {"scene", "mesh": their names in scene/, "args": TextureMesh's arguments after -w (as the mesh was
    textured with; from a mesh, more after those texturing it again gives), "threads": its --max-threads (none: every
    core here), "keep": whether the textured GLB and its textures come back too, "cache": from a mesh, whether the scene
    made comes back too, in out/set/ (its scene, mesh, photos and set.json), for the server to keep as a set}.

    out/ gets texture.log (all it printed, each line after the seconds since it started), stages.json ([seconds, line]
    for each line that isn't a stage's progress short of its end) and, with keep, the GLB and textures. Only the stages'
    lines and a progress line a minute go to the server as it runs.
    """
    import os
    import subprocess
    import time
    import diagnostics
    args = json.loads((job / "task.json").read_text())
    scene_dir, out = job / "scene", job / "out"
    out.mkdir(exist_ok=True)
    scene, mesh, set_args, prepared = args.get("scene"), args.get("mesh"), [], None
    if args.get("from_mesh"):
        import textureagain
        log("== its scene, as texturing it again makes it")
        t0 = time.time()
        try:
            scene_dir = job / "work"
            p = textureagain.prepare(job / "mesh", job / "photos", job / "masks" if (job / "masks").is_dir() else None,
                                     scene_dir, log)
            scene, mesh, set_args = p.scene, p.mesh, _without(p.args, ("--max-threads", "--verbosity"))
        except Exception as e:
            print(f"FAILED: making its scene: {type(e).__name__}: {e}", flush=True)
            return 1
        prepared = round(time.time() - t0, 1)
        log(f"its scene made in {prepared:.0f} s")
    built = job / "openmvs" / "bin" / "TextureMesh"
    tool = str(built) if built.exists() else pipeline._mvs("TextureMesh")
    if not tool:
        print("FAILED: no TextureMesh here (the slim image has none: a test runs in the server's own image)", flush=True)
        return 1
    env = dict(os.environ)
    if built.exists():
        built.chmod(0o755)
        env["LD_LIBRARY_PATH"] = ":".join(p for p in (str(job / "openmvs" / "lib"), env.get("LD_LIBRARY_PATH")) if p)
    threads = int(args.get("threads") or 0) or (len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1)
    given = [*set_args, *(str(a) for a in args.get("args") or [])]
    for flag in ("--max-threads", "--verbosity", "-w", "-o"):     # set here
        while flag in given:
            i = given.index(flag)
            del given[i:i + 2]
    cmd = [tool, scene, "-m", mesh, "-o", "textured.mvs", "-w", str(scene_dir), *given,
           "--max-threads", str(threads), "--verbosity", "3"]
    tracker = PrintedTracker([("texture", "Time TextureMesh", 1)])
    tracker.update("texture", 0.0, "starting")
    watch = pipeline._phases(tracker, "texture", *pipeline.TEXTURE_PHASES)
    log("$ " + " ".join(cmd))
    t0, said, stages = time.time(), 0.0, []
    proc = subprocess.Popen(cmd, cwd=scene_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    running = diagnostics.ToolWatch(proc.pid)
    try:
        with open(out / "texture.log", "w") as full:
            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                at = time.time() - t0
                full.write(f"{at:9.1f} {line}\n")
                m = _PROGRESS.search(line)
                if m and float(m[1]) < 100:      # a stage's progress, short of its end
                    watch(line)
                    if at - said >= TEST_SAY_EVERY:
                        said = at
                        log(line)
                    continue
                stages.append([round(at, 1), line])
                watch(line)
                log(line)
        code = proc.wait()
    finally:
        running.stop()
    seconds = time.time() - t0
    log(running.summary())
    (out / "stages.json").write_text(json.dumps(stages, indent=0))
    made = ["texture.log", "stages.json"]
    if code == 0 and args.get("keep"):
        for f in sorted(scene_dir.iterdir()):
            if f.is_file() and f.name.startswith("textured") and f.suffix.lower() in (".glb", ".png", ".jpg", ".jpeg"):
                shutil.move(str(f), out / f.name)
                made.append(f.name)
    if prepared is not None and args.get("cache"):
        made += _scene_set(scene_dir, scene, mesh, set_args, out / "set", stages)
    version = next((ln for _, ln in stages if "OpenMVS" in ln and " v" in ln), None)
    result = {"mesh": "", "files": made, "seconds": round(seconds, 1), "code": code, "threads": threads,
              "peak_gb": round(running.peak / diagnostics.GB, 2), "cpu_seconds": round(running.cpu),
              "build": "sent" if built.exists() else "image", "version": version,
              **({"prepare_seconds": prepared, "set_args": set_args} if prepared is not None else {})}
    if code != 0:       # what it printed comes back all the same, with what it got to
        log(f"TextureMesh ended with {code}")
    print("@@result " + json.dumps(result), flush=True)
    return 0


def _without(args: list[str], flags: tuple[str, ...]) -> list[str]:
    """Arguments without these flags and the value after each."""
    out, i = [], 0
    while i < len(args):
        if args[i] in flags:
            i += 2
            continue
        out.append(args[i])
        i += 1
    return out


SET_KEEPS = ("dense/images", "texture-views.txt")     # of a scene made from a mesh, what a set needs besides it and its mesh


def _scene_set(work: Path, scene: str, mesh: str, set_args: list[str], dest: Path, stages: list) -> list[str]:
    """A texture test's scene made from a mesh, as a set (server.py's TEXTESTS): moved into dest/ with set.json {scene,
    mesh, args (texturing it again's, without its threads and how much it says), faces, views}. Its files' names in out/."""
    import re as re_
    dest.mkdir(parents=True, exist_ok=True)
    for name in (scene, mesh, *SET_KEEPS):
        if (work / name).exists():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(work / name), str(dest / name))
    said = " ".join(ln for _, ln in stages)
    faces = re_.search(r"(\d+) faces", said)
    views = re_.search(r"Initialized views (\d+) \(100", said)
    (dest / "set.json").write_text(json.dumps({"scene": scene, "mesh": mesh, "args": set_args, "faces": int(faces[1]) if faces else None,
                                               "views": int(views[1]) if views else None}, indent=1))
    return [str(f.relative_to(dest.parent)) for f in sorted(dest.rglob("*")) if f.is_file()]


def task(job: Path, kind: str, log) -> int:
    """Find a mesh's beta or size, as the server would, and put what that made in out/."""
    from climbs import youtube
    youtube.VIDEO_CACHE, youtube.via = job / "videos", "volunteers"    # only the videos sent: never YouTube from here
    mesh, photos = job / "mesh", job / "photos"
    try:
        if kind == "beta":
            import beta
            tracker = PrintedTracker([("beta", "Find its beta", 1)])
            try:    # how much of each video to look through, as the server's admin page has it (none sent: beta's own)
                told = json.loads((job / "task.json").read_text()) if (job / "task.json").exists() else {}
                beta.find(mesh, photos, log, report=lambda text, at: tracker.update("beta", at["frac"], {**at, "text": text}),
                          seconds=told.get("seconds") if isinstance(told.get("seconds"), (int, float)) else None)
            except youtube.Refused as e:    # the videos sent are done: beta.json says which are still to come
                log(f"beta: {e}: the videos sent are done")
        else:
            import scale
            args = json.loads((job / "task.json").read_text())
            scale.estimate(mesh, photos, job / "masks" if (job / "masks").is_dir() else None, args.get("climbs") or [],
                           args.get("videos") or {}, log, known=args.get("known"))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    (job / "out").mkdir(exist_ok=True)
    made = sorted(f.name for f in mesh.iterdir() if f.is_file() and MADE[kind].fullmatch(f.name))
    for name in made:
        shutil.copy(mesh / name, job / "out" / name)
    print("@@result " + json.dumps({"mesh": "", "files": made}), flush=True)
    return 0


def gymlook_task(job: Path, log) -> int:
    """Look a gym capture's mesh over (gyms.look_from_task()), into out/: look.json and look.npz."""
    import gyms
    args = json.loads((job / "task.json").read_text())
    tracker = PrintedTracker([("gymlook", "Look its walls and holds over", 1)])
    tracker.update("gymlook", 0.0)
    try:
        looked = gyms.look_from_task(job, log)
        gyms.pack_look(looked, job / "out", args.get("key"))
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    tracker.update("gymlook", 1.0)
    print("@@result " + json.dumps({"mesh": "", "files": [gyms.LOOK_JSON, gyms.LOOK_NPZ], "panels": len(looked["own"]), "holds": len(looked["holds"])}), flush=True)
    return 0


def delight_task(job: Path, gpu: bool, log, model=None, dev: str | None = None) -> int:
    """Take a mesh's photos' own light out of its textures (delight.run()), into out/: g<n>.jpg, each texture with its
    light taken out, their smaller copies, and delit.json. On the GPU, in its turn; the model's weights come from
    Hugging Face the first time (1.9 GB), into the models cache. model, dev: a test's stand-in for the model and
    where it works, which needs neither the model nor a GPU."""
    import os

    import delight
    import gputurn
    args, mesh, out = json.loads((job / "task.json").read_text()), job / "mesh", job / "out"
    if model is None:
        if not delight.available():
            print(f"FAILED: {delight.LACKED}: handed back for another machine (needs_other_machine=1)", flush=True)
            return 1
        import torch
        if not (gpu and torch.cuda.is_available()):
            print(f"FAILED: {delight.NO_GPU}: handed back for another machine (needs_other_machine=1)", flush=True)
            return 1
    tracker = PrintedTracker([("light", "Take the photos' light out of its textures", 1)])
    tracker.update("light", 0.0)

    def inside(rel) -> Path:    # one of the job's files, by its path in mesh/
        return mesh.joinpath(*_names(str(rel).split("/")))
    try:
        images = {str(n): inside(f) for n, f in args["images"].items()}
        atlases = [{"image": str(a["image"]), "glb": inside(a["glb"]), "picture": inside(a["picture"]), "smaller": bool(a.get("smaller"))}
                   for a in args.get("atlases") or []]
        cameras = json.loads((mesh / "cameras.json").read_text()) if (mesh / "cameras.json").is_file() else None
        with gputurn.turn("taking the photos' light out of textures", log):
            rec = delight.run(inside(args["glb"]), out, images, cameras, delight.hidden_faces(mesh), atlases,
                              Path(os.environ.get("DATA_DIR", "/data")) / "cache" / "models" / "huggingface", log,
                              lambda share: tracker.update("light", share), model=model, dev=dev)
    except Exception as e:
        if type(e).__name__ == "OutOfMemoryError" or ("CUDA" in str(e) and "out of memory" in str(e)):     # others' use of its GPU grew as it ran
            print(f"FAILED: {delight.GPU_FULL}: handed back for another machine (needs_other_machine=1)", flush=True)
        else:
            print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        return 1
    print("@@result " + json.dumps({"mesh": "", "files": sorted(f.name for f in out.iterdir()), "views": rec["views"]}), flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", type=Path)
    ap.add_argument("--task", choices=("beta", "scale", "filter", "splat", "abtest", "repack", "pack", "thumb", "bowl", "texture", "body",
                                       "texturetest", "makers", "bake", "clean", "tiles", "detail", "gymlook", "delight"))
    ap.add_argument("--internet", action="store_true")
    ap.add_argument("--gpu", action="store_true")
    a = ap.parse_args()
    log = lambda line: print(line, flush=True)  # noqa: E731
    pipeline.KIT_DIR = a.job / "failed"     # a failed tool's kit, sent back by the worker script (pipeline.failure_kit())
    if a.task == "filter":
        return filter_task(a.job, log)
    if a.task == "splat":
        return splat_task(a.job, log)
    if a.task == "abtest":
        return abtest_task(a.job, a.gpu, log)
    if a.task == "repack":
        return repack_task(a.job, log)
    if a.task == "bowl":
        return bowl_task(a.job, log)
    if a.task == "texture":
        return texture_task(a.job, log)
    if a.task == "body":
        return body_task(a.job, log)
    if a.task == "texturetest":
        return texturetest_task(a.job, log)
    if a.task == "makers":
        return makers_task(a.job, a.gpu, log)
    if a.task == "bake":
        return bake_task(a.job, log)
    if a.task == "clean":
        return clean_task(a.job, log)
    if a.task == "tiles":
        return tiles_task(a.job, log)
    if a.task == "gymlook":
        return gymlook_task(a.job, log)
    if a.task == "detail":
        return detail_task(a.job, a.gpu, log)
    if a.task == "delight":
        return delight_task(a.job, a.gpu, log)
    if a.task in ("pack", "thumb"):
        return (pack_task if a.task == "pack" else thumb_task)(a.job, log)
    if a.task:
        return task(a.job, a.task, log)
    try:
        pipeline.HAND_BACK = a.gpu     # this GPU too small for VGGT, when it's needed: for a bigger one (pullwork.py)
        given = json.loads((a.job / "task.json").read_text()) if (a.job / "task.json").exists() else {}
        # for a tool killed for memory: whether a machine with more has been about (pipeline.bigger_elsewhere())
        pipeline.MOST_MEMORY_GB = given.get("most_memory_gb") if isinstance(given.get("most_memory_gb"), (int, float)) else None
        pipeline.MEMORY_HERE_GB = pipeline.memory_free_gb()
        checkpoint.restore(a.job, a.job / "work", log)     # what a machine that handed it back had done
        with meshopts.using(given.get("mapper")):    # an area's settings for the mapper, if it sent any
            kept = a.job / "kept"       # a mesh's kept reconstruction (and features): its model, to add photos to,
            cameras = kept.is_dir() and bool(given.get("kept_cameras"))     # or whose cameras are taken as they were
            try:
                mesh, demo = pipeline.reconstruct(a.job / "photos", a.job / "work", a.job / "out", log, a.gpu, internet=a.internet,
                                                  tracker=PrintedTracker(pipeline.steps()),
                                                  add_to=kept if kept.is_dir() and not cameras else None, kept=kept if cameras else None,
                                                  carry=given.get("carry") if isinstance(given.get("carry"), list) else None,
                                                  skip_unplaced=given.get("unplaced_ok") is True)
            except pipeline.incremental.NothingPlaced as e:    # nothing made: the mesh added to is what it would be
                print("@@result " + json.dumps({"mesh": "", "unplaced": e.record}), flush=True)    # the new photos' masks go back
                return 0
            except Exception as e:  # killed for memory: for a machine with more, with what's done, where one's been about
                other = isinstance(e, pipeline.NeedsAnotherMachine)     # or a step that may work on another machine
                need = e.need_gb if isinstance(e, pipeline.NeedsMoreMemory) else None if other else pipeline.bigger_elsewhere(e)
                if not need and not other:
                    raise
                try:    # how fast this machine's link to the server has been, as its script measured (script 43 on)
                    link = json.loads((a.job / "link.json").read_text())
                except (OSError, ValueError):
                    link = None
                checkpoint.make(a.job / "work", a.job / "out", log, link)
                raise (e if other or isinstance(e, pipeline.NeedsMoreMemory) else pipeline.NeedsMoreMemory(str(e), need)) from e
    except Exception as e:
        print(f"FAILED: {e}", flush=True)
        return 1
    print("@@result " + json.dumps({"mesh": mesh.name, "demo": demo}), flush=True)
    return 0


def cpu_used() -> tuple[float, float]:
    """Processor seconds this job has taken, over all cores, its own and its tools' (the processes it waited for); and
    the most memory (MB) it or any one of them held at once."""
    import resource
    own, kids = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    unit = 1 if sys.platform == "darwin" else 1024      # ru_maxrss: bytes on macOS, KB on Linux
    return (own.ru_utime + own.ru_stime + kids.ru_utime + kids.ru_stime,
            max(own.ru_maxrss, kids.ru_maxrss) * unit / 2**20)


if __name__ == "__main__":
    code = main()
    print("@@cpu {:.1f} {:.0f}".format(*cpu_used()), flush=True)    # kept with the job (pullwork.Board.report()): the
    # leaderboard's processor time, and what jobs of each kind use of a machine, to size those rented for them
    sys.exit(code)
