"""In the machines' image: the dense and mesh steps (no texturing) from a mesh's kept cameras, as the pipeline runs them,
optionally with only some of its cameras (those whose photo names start with one of --keep's prefixes).

    python3 run_kept.py <photos> <work> <folder with reconstruction.tar.gz> [--keep IMG,cap_x] [--names file]
"""
import argparse, json, shutil, sys, tarfile
from pathlib import Path
sys.path.insert(0, "/app/backend")
import pipeline

a = argparse.ArgumentParser()
a.add_argument("photos"); a.add_argument("work"); a.add_argument("kept")
a.add_argument("--keep", default=""); a.add_argument("--names", default="")
a = a.parse_args()
work, kept = Path(a.work), Path(a.kept)
work.mkdir(parents=True, exist_ok=True)
log = lambda s: print(s, flush=True)
want = None
if a.names:
    want = set(Path(a.names).read_text().split())
if a.keep or want is not None:      # the kept model with only some cameras
    import pycolmap
    sub = work / "kept-subset"
    if not (sub / "reconstruction.tar.gz").exists():
        un = work / "kept-all"
        shutil.rmtree(un, ignore_errors=True)
        un.mkdir(parents=True)
        with tarfile.open(kept / "reconstruction.tar.gz", "r:gz") as tar:
            tar.extractall(un, filter="data")
        rec = pycolmap.Reconstruction(str(un / "model"))
        prefixes = tuple(p for p in a.keep.split(",") if p)
        drop = [i for i in rec.reg_image_ids() if not ((prefixes and rec.image(i).name.startswith(prefixes)) or (want is not None and rec.image(i).name in want))]
        for i in drop:
            rec.deregister_frame(rec.image(i).frame_id)
        gone = [p for p, pt in rec.points3D.items() if pt.track.length() < 2]
        for p in gone:
            rec.delete_point3D(p)
        log(f"subset: {len(drop)} cameras dropped, {rec.num_reg_images()} kept; {len(gone)} points left with under 2 views dropped, {rec.num_points3D()} kept")
        rec.write(str(un / "model"))
        sub.mkdir(parents=True, exist_ok=True)
        with tarfile.open(sub / "reconstruction.tar.gz", "w:gz") as tar:
            for f in sorted(un.iterdir()):
                tar.add(f, arcname=f.name)
    kept = sub
real = pipeline._mvs
pipeline._mvs = lambda name: None if name == "TextureMesh" else real(name)     # no texturing
try:
    pipeline.reconstruct_colmap_openmvs(Path(a.photos), work / "work", work / "out", log, True, internet=False, kept=kept)
except Exception as e:      # whatever it does without a textured mesh: the cloud and mesh are in work/
    log(f"ended: {type(e).__name__}: {e}")
for f in ("scene_dense.ply", "scene_dense_mesh.ply"):
    p = work / "work" / f
    log(f"{f}: {p.stat().st_size if p.exists() else 'missing'}")
