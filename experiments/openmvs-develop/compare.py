"""Mesh one project's photos with the image's OpenMVS, then again from the same undistorted photos and cameras with
develop's, and say how each step went. Runs in the site's GPU image (run.sh starts it):

    compare.py <job> [--internet] [--dev-only]

<job> has photos/ (and masks/, as the server sends them); writes <job>/work-ours, work-dev, out-ours, out-dev and
summary.json. COLMAP runs once (in work-ours): work-dev starts as a copy of it with OpenMVS's steps undone, so only
OpenMVS differs. Develop's tools are the wrappers bundle.sh makes, in /develop/cpu and /develop/cuda.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

DEVELOP = {"OPENMVS_BIN": "/develop/cpu", "OPENMVS_CUDA_BIN": "/develop/cuda"}
OPENMVS_STEPS = ("import", "dense", "mesh")      # pipeline._finish() names of the steps develop makes again
# in work/, what OpenMVS's steps (and the pipeline's around them) write: left out of work-dev
OPENMVS_MADE = ("scene*", "*.dmap", "*.log", "neighbours.txt", "dense-time.json", "texture-views.txt", "threads")


def run(job: Path, which: str, internet: bool) -> dict:
    """One pass, in a process of its own: pipeline reads OPENMVS_BIN when it's imported."""
    sys.path.insert(0, "/app/backend")
    import pipeline
    import timings
    lines = []

    def log(line):
        lines.append(line)
        print(f"[{which}] {line}", flush=True)
    t0 = time.time()
    out = {"which": which}
    try:
        pipeline.reconstruct(job / "photos", job / f"work-{which}", job / f"out-{which}", log, True, internet=internet)
    except Exception as e:  # noqa: BLE001 - the summary says so
        out["failed"] = f"{type(e).__name__}: {e}"
    rec = timings.record("\n".join(lines), None, t0, time.time(), "here", None, False)
    out.update(seconds=round(time.time() - t0), steps=[(t["step"], t["seconds"]) for t in rec["tools"]],
               faces=timings.face_count(job / f"out-{which}"))
    ply = job / f"work-{which}" / "scene_dense.ply"
    out["points"] = _ply_count(ply, b"vertex") if ply.exists() else None
    (job / f"out-{which}" / "job.log").write_text("\n".join(lines) + "\n")
    return out


def _ply_count(path: Path, element: bytes) -> int | None:
    with open(path, "rb") as f:
        for line in f:
            if line.startswith(b"element " + element):
                return int(line.split()[2])
            if line.startswith(b"end_header"):
                return None
    return None


def undo_openmvs(job: Path) -> None:
    """work-dev: work-ours as it was before OpenMVS's first step: its undistorted photos, placing and records."""
    import fnmatch
    src, dst = job / "work-ours", job / "work-dev"
    shutil.rmtree(dst, ignore_errors=True)

    def made_by_openmvs(folder, names):
        if Path(folder) != src:
            return []
        return [n for n in names if any(fnmatch.fnmatch(n, p) for p in OPENMVS_MADE)]
    shutil.copytree(src, dst, symlinks=True, ignore=made_by_openmvs)
    for step in OPENMVS_STEPS:
        (dst / "finished" / step).unlink(missing_ok=True)


def main():
    job = Path(sys.argv[1])
    internet = "--internet" in sys.argv
    if len(sys.argv) > 2 and sys.argv[2] in ("ours", "dev"):
        print("@@result " + json.dumps(run(job, sys.argv[2], internet)), flush=True)
        return
    results = {}
    if "--dev-only" in sys.argv:   # work-ours as it was: develop's pass made again (as after a fix to its tools)
        results = {"ours": json.loads((job / "summary.json").read_text())["ours"]}
    for which in [w for w in ("ours", "dev") if w not in results]:
        if which == "dev":
            undo_openmvs(job)
        env = {**os.environ, **(DEVELOP if which == "dev" else {})}
        p = subprocess.run([sys.executable, __file__, str(job), which, *(["--internet"] if internet else [])], env=env,
                           stdout=subprocess.PIPE, text=True)
        for line in p.stdout.splitlines():
            if line.startswith("@@result "):
                results[which] = json.loads(line[9:])
            else:
                print(line, flush=True)
    (job / "summary.json").write_text(json.dumps(results, indent=1))
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
