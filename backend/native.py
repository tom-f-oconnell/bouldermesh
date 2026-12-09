"""Jobs run without Docker, from tools installed beside the worker script: on an Apple Silicon Mac, where a container
gets no GPU (Docker Desktop passes Metal to none), so the tools the machines' image holds are built for macOS
(deploy/macos/build-tools.sh, by .github/workflows/macos-tools.yml) into one folder that works wherever it's put.

That folder's tools.json says what it is and how a job finds what's in it:

    {"version": 1, "platform": "macos-arm64", "path": ["bin", "python/bin"],
     "env": {"COLMAP4_BIN": "bin/colmap4", "OPENMVS_BIN": "bin", ...}, "built": {...}}

`path` and `env`'s values are relative to the folder; env() makes them a job's environment.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# The tools' version: raised with any change to what deploy/macos/build-tools.sh builds that jobs depend on (a tool's
# version or patches, a Python package they import), so that a Mac fetches the new build before taking jobs whose
# code needs it. The build stamps it into tools.json, and names its release by it (macos-tools-v<N>).
MAC_TOOLS = 1
PLATFORM = "macos-arm64"
FILE = "tools.json"


def read(tools: Path) -> dict | None:
    """A tools folder's tools.json, or None where it has none that can be read."""
    try:
        rec = json.loads((Path(tools) / FILE).read_text())
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get("version"), int) else None


def env(tools: Path, base: dict | None = None) -> dict:
    """A job's environment with a tools folder's own in it: its folders first on PATH, and the variables the backend
    finds each tool by (pipeline.py's COLMAP4_BIN and OPENMVS_BIN, thumbs.py's PLAYWRIGHT_CORE), over base (this
    process's own, if not given).

    Raises:
        ValueError: the folder has no tools.json.
    """
    tools = Path(tools).resolve()
    rec = read(tools)
    if rec is None:
        raise ValueError(f"{tools} has no {FILE}: not a tools folder")
    out = dict(os.environ if base is None else base)
    front = [str(tools / p) for p in rec.get("path") or []]
    out["PATH"] = os.pathsep.join([*front, *(p for p in out.get("PATH", "").split(os.pathsep) if p and p not in front)])
    for key, rel in (rec.get("env") or {}).items():
        out[str(key)] = str(tools / rel)
    return out
