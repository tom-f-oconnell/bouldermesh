#!/usr/bin/env python3
"""Checks a folder of BoulderMesh's tools for a Mac (deploy/macos/build-tools.sh) from what was built, not from what
the build was asked for: every tool starts, has what makes it fast (OpenMVS's OpenMP and Metal, a sparse solver in
COLMAP's Ceres, torch's MPS), is the patched one, and loads nothing from outside the folder but macOS's own libraries.

    <tools>/python/bin/python3 deploy/macos/verify_tools.py <tools folder> <repository> [--moved]

Run by the folder's own Python, so that its packages are the ones checked. Prints a line for each check, writes them
to <tools folder>/verified.json, and exits with 1 if any failed. --moved: the folder isn't where it was built (a
build's second check, of its packed copy somewhere else), so verified.json is left as the build wrote it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

OURS = ("@executable_path/", "@loader_path/", "@rpath/")
SYSTEM = ("/usr/lib/", "/System/Library/")
MVS_TOOLS = ("InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "TextureMesh")
checks: list[dict] = []


def check(name: str, ok: bool | None, detail: str = "") -> bool:
    """Record a check: ok True or False, or None for something only reported."""
    checks.append({"check": name, "ok": ok, "detail": detail})
    print(f"{'ok  ' if ok else 'note' if ok is None else 'FAIL'}  {name}{': ' + detail if detail else ''}", flush=True)
    return bool(ok)


def run(cmd: list[str], env: dict | None = None, timeout: float = 300) -> tuple[int, str]:
    """A command's exit code and everything it printed, run in a folder of its own (OpenMVS's tools write logs)."""
    with tempfile.TemporaryDirectory() as td:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, cwd=td, env=env)
        except (OSError, subprocess.SubprocessError) as e:
            return -1, f"{type(e).__name__}: {e}"
    return p.returncode, p.stdout + p.stderr


def outside(otool: str) -> list[str]:
    """The libraries an `otool -L` listing names that are neither in the folder nor macOS's own."""
    names = [line.split(" (")[0].strip() for line in otool.splitlines()[1:] if line.startswith(("\t", " "))]
    return [n for n in names if n and not n.startswith(OURS + SYSTEM)]


def machos(tools: Path) -> list[Path]:
    """The folder's own programs and libraries: bin/ and lib/'s, and pycolmap's in the Python."""
    found = [f for d in ("bin", "lib") for f in sorted((tools / d).rglob("*")) if f.is_file() and not f.is_symlink()]
    found += sorted((tools / "python").rglob("site-packages/pycolmap/**/*.so")) + sorted((tools / "python").rglob("site-packages/pycolmap/**/*.dylib"))
    return [f for f in found if "Mach-O" in run(["file", "-b", str(f)])[1]]


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        print(__doc__)
        return 2
    tools, repo = Path(args[0]).resolve(), Path(args[1]).resolve()
    sys.path.insert(0, str(repo / "backend"))
    import native
    rec = native.read(tools)
    if not check("tools.json", rec is not None and rec.get("version") == native.MAC_TOOLS and rec.get("platform") == native.PLATFORM,
                 f"version {rec and rec.get('version')}, and backend/native.py's MAC_TOOLS is {native.MAC_TOOLS}"):
        return 1
    env, built = native.env(tools), rec.get("built") or {}
    check("run by the folder's Python", tools in Path(sys.executable).resolve().parents, sys.executable)

    # ---- one folder: Apple Silicon's, signed, with no library found outside it
    files = machos(tools)
    wrong = [f.name for f in files if "arm64" not in run(["lipo", "-archs", str(f)])[1].split()]
    check("built for Apple Silicon", bool(files) and not wrong, f"{len(files)} programs and libraries" + (f"; not: {', '.join(wrong[:8])}" if wrong else ""))
    strays = {f.name: outside(run(["otool", "-L", str(f)])[1]) for f in files}
    strays = {k: v for k, v in strays.items() if v}
    check("no library found outside the folder", not strays, "; ".join(f"{k} loads {', '.join(v[:3])}" for k, v in list(strays.items())[:6]))
    unsigned = [f.name for f in files if run(["codesign", "--verify", str(f)])[0] != 0]
    check("signed", not unsigned, ", ".join(unsigned[:8]))

    # ---- COLMAP
    colmap = str(tools / "bin" / "colmap4")
    code, out = run([colmap, "-h"], env)
    first = out.strip().splitlines()[0] if out.strip() else ""
    check("COLMAP starts", f"COLMAP {built.get('colmap', '?')}" in out, first[:120] or f"exit {code}")
    check("COLMAP has the global mapper", "GlobalMapper.min_model_size" in run([colmap, "global_mapper", "-h"], env)[1])
    check("COLMAP has the commands the pipeline runs", all(c in out for c in ("mapper", "image_registrator", "bundle_adjuster", "image_undistorter")))
    check("COLMAP is the patched one", b"BENCH_BA" in Path(colmap).read_bytes(), "its solves say which solver they used (BENCH_BA)")
    sparse = [k for k in ("suitesparse", "accelerate_sparse") if built.get(f"ceres_{k}")]
    check("Ceres has a sparse solver", bool(sparse), f"Ceres {built.get('ceres')}: {', '.join(sparse) or 'neither SuiteSparse nor Accelerate: large solves would be dense'}")
    libs = run(["otool", "-L", colmap])[1]
    check("COLMAP loads", None, ", ".join(sorted({Path(line.split(" (")[0].strip()).name.split(".")[0] for line in libs.splitlines()[1:]
                                                    if any(k in line.lower() for k in ("cholmod", "ceres", "omp", "accelerate", "openblas", "spqr"))})))
    check("COLMAP has OpenMP", "omp" in libs.lower(), "its feature extraction and matching use every core")

    # ---- OpenMVS
    helps = {t: run([str(tools / "bin" / t), "--help"], env)[1] for t in MVS_TOOLS}
    for t in MVS_TOOLS:
        check(f"{t} starts", "--working-folder" in helps[t] or "Generic options" in helps[t], (helps[t].strip().splitlines() or ["nothing printed"])[0][:120])
    check("OpenMVS is develop", "--max-edge-scale" in helps["ReconstructMesh"] and "--ignore-mask-label" in helps["TextureMesh"])
    dense = run(["otool", "-L", str(tools / "bin" / "DensifyPointCloud")])[1]
    check("OpenMVS has OpenMP", "omp" in dense.lower(), "without it every step runs on one core")
    check("OpenMVS has Metal", "--gpu-device" in helps["DensifyPointCloud"] and "Metal.framework" in dense, "depth maps on the Mac's GPU (--gpu-device)")
    check("TextureMesh is the patched one", b"OPENMVS_THREADS_FILE" in (tools / "bin" / "TextureMesh").read_bytes())

    # ---- Python's packages
    try:
        import cv2
        import numpy
        import onnxruntime
        import open_clip  # noqa: F401
        import PIL
        import pycolmap
        import rtmlib  # noqa: F401
        import scipy
        import torch
        import torchvision
        import vggt.models.vggt  # noqa: F401
        import xatlas  # noqa: F401
        check("Python's packages import", True, f"numpy {numpy.__version__}, scipy {scipy.__version__}, OpenCV {cv2.__version__}, Pillow {PIL.__version__}, "
              f"torch {torch.__version__}, torchvision {torchvision.__version__}, onnxruntime {onnxruntime.__version__}, pycolmap {pycolmap.__version__}")
    except Exception as e:  # noqa: BLE001 - whatever stops an import fails the build
        check("Python's packages import", False, f"{type(e).__name__}: {e}")
        return finish(tools)
    check("numpy is the image's line", numpy.__version__ == built.get("numpy"), numpy.__version__)
    check("pycolmap is the same COLMAP", pycolmap.__version__.startswith(str(built.get("colmap"))), pycolmap.__version__)
    check("torch has MPS", torch.backends.mps.is_built(), "built with the Mac's GPU backend")
    here = torch.backends.mps.is_available()
    if here:
        try:
            x = torch.ones(512, 512, device="mps")
            here = float((x @ x).sum().cpu()) == 512.0 ** 3
        except Exception as e:  # noqa: BLE001
            check("torch runs on this Mac's GPU", False, f"{type(e).__name__}: {e}")
            here = None
    if here is not None:
        check("torch runs on this Mac's GPU", True if here else None, "a matrix product on MPS" if here else "MPS isn't available on this machine (a virtual one's GPU often isn't)")
    check("onnxruntime's providers", None, ", ".join(onnxruntime.get_available_providers()))
    import contextlib
    import io
    blas = io.StringIO()
    with contextlib.redirect_stdout(blas):
        numpy.show_config()
    check("numpy's linear algebra", None, next((k for k in ("accelerate", "openblas", "mkl") if k in blas.getvalue().lower()), "not said"))

    # ---- node, Chromium, ffmpeg, as the backend finds them
    os.environ.update({k: v for k, v in env.items() if k in ("PATH", "PLAYWRIGHT_CORE", "PLAYWRIGHT_BROWSERS_PATH", "COLMAP4_BIN", "OPENMVS_BIN")})
    code, out = run(["node", "--version"], env)
    check("node starts", code == 0, out.strip()[:40])
    import glbpack
    import thumbs
    check("meshes' copies can be made", glbpack.available(), "glbpack.py finds node")
    check("meshes' pictures can be drawn", thumbs.available(), "thumbs.py finds node and playwright-core")
    js = ("const {chromium} = require(process.env.PLAYWRIGHT_CORE); (async () => { const b = await chromium.launch(); const p = await b.newPage(); "
          "const gl = await p.evaluate(() => { const c = document.createElement('canvas'); const g = c.getContext('webgl2'); "
          "if (!g) return null; const i = g.getExtension('WEBGL_debug_renderer_info'); return i ? g.getParameter(i.UNMASKED_RENDERER_WEBGL) : 'WebGL 2'; }); "
          "console.log('webgl=' + gl); await b.close(); })().catch(e => { console.error(String(e)); process.exit(1); });")
    code, out = run(["node", "-e", js], env, timeout=120)
    check("Chromium starts, with WebGL", code == 0 and "webgl=" in out and "webgl=null" not in out, out.strip().splitlines()[-1][:160] if out.strip() else f"exit {code}")
    for t in ("ffmpeg", "ffprobe"):
        code, out = run([t, "-version"], env)
        check(f"{t} starts", code == 0 and str(tools) in (subprocess.run(["which", t], capture_output=True, text=True, env=env).stdout), out.splitlines()[0][:80] if out else f"exit {code}")
    import pipeline
    found = pipeline.tools_available()
    check("the pipeline finds its tools here", pipeline.real_pipeline_ready() and all(str(tools) in str(v) for v in found.values() if v),
          ", ".join(f"{k}: {v}" for k, v in found.items()))
    check("the pipeline sees Metal depth maps", pipeline.mvs_metal(), "DensifyPointCloud is given --gpu-device")
    return finish(tools)


def finish(tools: Path) -> int:
    failed = [c["check"] for c in checks if c["ok"] is False]
    if "--moved" not in sys.argv:
        (tools / "verified.json").write_text(json.dumps({"checks": checks, "failed": failed}, indent=1))
    print(f"\n{len(checks) - len(failed)} of {len(checks)} checks passed" + (f"; FAILED: {', '.join(failed)}" if failed else ""), flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):      # a GitHub run's own page
        word = {True: "ok", False: "**FAILED**", None: "note"}
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"### The tools, checked{' where they were unpacked' if '--moved' in sys.argv else ' as built'}\n\n| check | | |\n|---|---|---|\n"
                    + "".join(f"| {c['check']} | {word[c['ok']]} | {str(c['detail']).replace('|', '/')} |\n" for c in checks) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
