"""The app's own pipeline once, as it meshes a capture, in an image of the app: run.py <set folder>

Reads <set>/photos; writes <set>/out (the mesh's folder), <set>/work and <set>/run.log.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app/backend")
import meshmetrics  # noqa: E402
import pipeline  # noqa: E402

here = Path(sys.argv[1])
out = here / "out"
out.mkdir(exist_ok=True)
log = open(here / "run.log", "a")


def say(line: str) -> None:
    log.write(line.rstrip("\n") + "\n"); log.flush()


began = time.time()
mesh, demo = pipeline.reconstruct(here / "photos", here / "work", out, say, True, internet=False)
(out / "metrics.json").write_text(json.dumps(meshmetrics.compute(out)))
(here / "done.json").write_text(json.dumps({"mesh": mesh.name, "demo": demo, "seconds": round(time.time() - began, 1)}))
print(f"{here.name}: {mesh.name} in {time.time() - began:.0f} s", flush=True)
