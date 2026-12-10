"""Jobs run without Docker, from tools installed beside the worker script: on an Apple Silicon Mac, where a container
gets no GPU (Docker Desktop passes Metal to none), so the tools the machines' image holds are built for macOS
(deploy/macos/build-tools.sh, by .github/workflows/macos-tools.yml) into one folder that works wherever it's put.

That folder's tools.json says what it is and how a job finds what's in it:

    {"version": 1, "platform": "macos-arm64", "path": ["bin", "python/bin"],
     "env": {"COLMAP4_BIN": "bin/colmap4", "OPENMVS_BIN": "bin", ...}, "built": {...}}

`path` and `env`'s values are relative to the folder; env() makes them a job's environment.

A machine's worker script run with --native says what it is ("macos-arm64") and which versions of the tools it has as
it asks for work (pullwork.Board.work()). The server tells it where to fetch the version this build's jobs need
(offered()), and with each job, the jobs' code to run it with: the server's own backend/, packed, which the script
fetches from the server when it hasn't that one (pullwork.pack_code()). So only the tools are fetched from elsewhere,
and a Mac's code is this build's without an image to pull.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

# The tools' version: raised with any change to what deploy/macos/build-tools.sh builds that jobs depend on (a tool's
# version or patches, a Python package they import), so that a Mac fetches the new build before taking jobs whose
# code needs it. The build stamps it into tools.json, and names its release by it (macos-tools-v<N>).
MAC_TOOLS = 2
# The oldest version this build's jobs still run with, for a Mac that can't fetch MAC_TOOLS's (deployed before its
# build was published, or its link down): it carries on with what it has, from this version on, less the kinds of job
# its script knows need a newer (the worker's NATIVE_FROM: bodies need 2). Raise it to MAC_TOOLS when a change to the
# jobs' code needs the new build for the kinds an older one did; then publish before deploying, or Macs wait.
MAC_TOOLS_OLDEST = 1
PLATFORM = "macos-arm64"
FILE = "tools.json"
PACKED = "bouldermesh-tools-{platform}-v{version}.tar.gz"     # the build's name, with its SHA-256 in <name>.sha256 beside it
GHCR = re.compile(r"ghcr\.io/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/[A-Za-z0-9_./-]+)?(?:[:@].*)?")


def offered(image: str | None, where: str | None = None) -> dict:
    """The tools this site has for machines that run jobs without Docker, by platform, as a machine is told of them:
    {"macos-arm64": {"version": MAC_TOOLS, "url": the packed build's}}.

    The build is a release of the GitHub repository whose registry the machines' image is in (ghcr.io/<owner>/<repo>:
    release macos-tools-v<N>, as .github/workflows/macos-tools.yml publishes it), unless where (the server's
    BOULDERMESH_MAC_TOOLS_URL) gives another place, with {version} in it. Nothing for an image kept anywhere else with
    no such place given: no one's told to fetch tools that may not be there. Publish a version's release before a
    build that needs it is deployed.
    """
    name = PACKED.format(platform=PLATFORM, version=MAC_TOOLS)
    if where:
        url = where.replace("{version}", str(MAC_TOOLS))
    else:
        got = GHCR.fullmatch(image or "")
        if not got:
            return {}
        url = f"https://github.com/{got[1]}/{got[2]}/releases/download/macos-tools-v{MAC_TOOLS}/{name}"
    return {PLATFORM: {"version": MAC_TOOLS, "url": url, "oldest": MAC_TOOLS_OLDEST}}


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
