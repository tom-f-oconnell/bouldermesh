"""In the machines' image: DensifyPointCloud as the pipeline runs it, in an existing work/ (scene.mvs, dense/), with extra
arguments. python3 densify.py <work> [extra args...]"""
import sys
from pathlib import Path
sys.path.insert(0, "/app/backend")
import pipeline
work = Path(sys.argv[1])
log = lambda s: print(s, flush=True)
densify = ["scene.mvs", "-w", str(work), "--resolution-level", "2", "--ignore-mask-label", "0", *pipeline.mvs_threads(),
           "--mask-path", str(work / "dense" / "images"), *pipeline._mvs24(pipeline.MVS24_DENSIFY), *sys.argv[2:]]
pipeline._densify(densify, work, log, pipeline.Tracker([]), True)
