#!/usr/bin/env python3
"""One real reconstruction with a folder of BoulderMesh's tools for a Mac, as a worker would run it: a job folder of
photos through backend/remote_job.py, with the folder's tools on its path (native.env()).

    python3 deploy/macos/smoke.py <tools folder> <repository> <photos folder> [--out <folder>] [--metal 0|1] [--fenced]

Fails unless a real mesh comes out (not the demo one made where COLMAP or OpenMVS is missing). Prints the job's log,
then how long each step took, which steps fell back from the GPU, and what the mesh is; --out keeps the job's folder
(its out/ has the mesh), and smoke.json there says the same. --metal 0 keeps depth maps off the GPU (MVS_METAL=0), 1
asks for it (the default: a failure there falls back to the CPU, and is listed). --fenced runs the job under the
worker script's sandbox profile (fence_profile()), as a Mac's worker does.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PHOTO = (".jpg", ".jpeg", ".png")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tools", type=Path)
    ap.add_argument("repo", type=Path)
    ap.add_argument("photos", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--metal", choices=("0", "1"), default="1")
    ap.add_argument("--fenced", action="store_true", help="under the worker script's sandbox profile, as a Mac's worker runs jobs")
    ap.add_argument("--allow-demo", action="store_true", help="for testing this script where the tools aren't real")
    a = ap.parse_args()
    sys.path.insert(0, str(a.repo.resolve() / "backend"))
    import native
    env = native.env(a.tools)
    job = (a.out or Path(tempfile.mkdtemp(prefix="smoke-"))).resolve()
    if job.exists() and any(job.iterdir()):
        print(f"smoke: {job} has files in it: give --out a folder that's empty, or isn't there yet", flush=True)
        return 2
    (job / "photos").mkdir(parents=True)
    photos = sorted(f for f in a.photos.iterdir() if f.is_file() and f.suffix.lower() in PHOTO)
    for f in photos:
        shutil.copy(f, job / "photos" / f.name)
    print(f"smoke: {len(photos)} photos from {a.photos}, in {job}", flush=True)
    # a home and temporary folder of the job's own, as the worker script gives it
    env.update({"DATA_DIR": str(job / "data"), "MVS_METAL": a.metal, "VGGT_FALLBACK": "0", "HOME": str(job / "data" / "home"),
                "TMPDIR": str(job / "tmp"), "PYTHONNOUSERSITE": "1"})
    (job / "data" / "home").mkdir(parents=True)
    (job / "tmp").mkdir()
    cmd = [sys.executable, str(a.repo.resolve() / "backend" / "remote_job.py"), str(job)]
    if a.fenced:
        sys.path.insert(0, str(a.repo.resolve() / "worker"))
        import bouldermesh_worker
        cmd = bouldermesh_worker.fenced(cmd, read=[a.tools.resolve(), a.repo.resolve() / "backend"], write=[job])
    steps, order, result, last, t0, gave_up = {}, [], None, None, time.time(), []
    # in its own folder, as the worker script runs it: where this was started is a folder the fence may not let it read
    proc = subprocess.Popen(cmd, env=env, cwd=job, text=True, errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for line in proc.stdout:
        line = line.rstrip("\n")
        now = time.time()
        if line.startswith("@@progress "):
            key = line.split()[1]
            if key != last:
                if last:
                    steps[last] = steps.get(last, 0) + now - since
                last, since = key, now
                if key not in order:
                    order.append(key)
            continue
        if line.startswith("@@result "):
            result = json.loads(line[len("@@result "):])
        if " failed (" in line or ": not masked for texturing (" in line:     # a step the pipeline went on without
            gave_up.append(line.strip()[:300])
        print(line, flush=True)
    code = proc.wait()
    if last:
        steps[last] = steps.get(last, 0) + time.time() - since
    out = job / "out"
    read = lambda name: json.loads((out / name).read_text()) if (out / name).is_file() else None  # noqa: E731
    mesh = out / result["mesh"] if result and result.get("mesh") else None
    summary = {"photos": len(photos), "seconds": round(time.time() - t0, 1), "exit": code, "result": result, "metal": a.metal,
               "steps": {k: round(steps[k], 1) for k in order}, "fallbacks": read("fallbacks.json"), "gave_up": gave_up,
               "pipeline": read("pipeline.json"),
               "mesh_bytes": mesh.stat().st_size if mesh and mesh.is_file() else None,
               "files": sorted(f.name for f in out.iterdir()) if out.is_dir() else []}
    (job / "smoke.json").write_text(json.dumps(summary, indent=1))
    print("\nsmoke: " + json.dumps({k: summary[k] for k in ("photos", "seconds", "exit", "result", "steps", "mesh_bytes", "files")}, indent=1), flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):      # a GitHub run's own page
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"### A mesh from {len(photos)} photos, depth maps {'on the GPU (Metal)' if a.metal == '1' else 'on the CPU'}"
                    f"{', fenced' if a.fenced else ''}\n\n```json\n"
                    + json.dumps({k: summary[k] for k in ("seconds", "exit", "result", "steps", "fallbacks", "gave_up", "mesh_bytes")}, indent=1) + "\n```\n\n")
    for f in summary["fallbacks"] or []:
        print(f"smoke: fell back: {f}", flush=True)
    problems = []
    if code or not result:
        problems.append(f"the job exited with {code}" + ("" if result else " and gave no result"))
    elif result.get("demo") and not a.allow_demo:
        problems.append("it made the demo mesh: the pipeline didn't find COLMAP or OpenMVS")
    elif not summary["mesh_bytes"]:
        problems.append("it named a mesh that isn't there")
    elif not result["mesh"].endswith(".glb"):
        problems.append(f"the mesh was left untextured ({result['mesh']})")
    problems += [f"a step gave up: {line}" for line in gave_up]
    if not a.out:
        shutil.rmtree(job, ignore_errors=True)
    for p in problems:
        print(f"smoke: FAILED: {p}", flush=True)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
