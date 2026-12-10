"""In the machines' image: the pipeline's steps from undistorting on (dense cloud, mesh, texture), from the joined model
packed by merge.py.   Usage: run_joined.py <photos> <work> <out> <folder with reconstruction.tar.gz>"""
import sys, time
from pathlib import Path
sys.path.insert(0, "/app/backend")
import pipeline

t = time.time()
log = lambda s: print(f"[{time.time() - t:6.0f}s] {s}", flush=True)
out = pipeline.reconstruct_colmap_openmvs(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), log, True, internet=True, kept=Path(sys.argv[4]))
log(f"made {out}")
