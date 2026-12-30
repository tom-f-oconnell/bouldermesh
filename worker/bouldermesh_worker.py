#!/usr/bin/env python3
"""Lend this machine to a BoulderMesh server for reconstructions, when the server can't reach it.

BoulderMesh makes 3D models of boulders from photos. A small server can't reconstruct them itself, and one machine
that can may be behind a firewall the server can't get through. This script asks the server for a climb to mesh, fetches
its photos over HTTPS, runs the reconstruction in the server's own Docker image (with the GPU, if there is one), sends
its log as it goes, and then the mesh. Run it with the server's address:

    python3 bouldermesh_worker.py --server https://boulders.example.com --check

The first time, it makes this machine's token, asks your name (optional, for whoever runs the server), and registers
the token with the server, which gives it climbs once whoever runs it approves the machine. A token from the server's
admin page works too (--token), at once.

Python 3.9 or newer and Docker (with NVIDIA's container toolkit, for a GPU), which whoever runs it may use. The server
and token are remembered (in ~/.bouldermesh-worker), so after the first time it's only `python3 bouldermesh_worker.py`.
Jobs' photos and results, and the models they download, go there too, or under --data, such as on a bigger disk. It
checks there's room for a couple of climbs there, and for the image in Docker's storage, before starting either, and
stops saying what's short rather than filling a disk partway through a job. For an image, only the layers that the
images it pulled before don't already hold count: a server's next build mostly differs by a few MB. Each job's folder
is deleted after it, and an image it pulled once it pulls a newer one. A job's folder left by a run that was killed, or
whose computer went off, is deleted as the script next starts, once it's a week old.
Stop it with Ctrl-C: the climb it was on goes back to the server, for this or another machine.

It keeps a record of its time in usage.jsonl in ~/.bouldermesh-worker (each job, and each change between working, waiting
for climbs and held back), and says once an hour how the hour went.

A machine without an NVIDIA GPU only filters harvests' photos, finds beta and makes meshes' copies and pictures by default (--tasks), which need no GPU, a
few GB of memory and disk, and a slim CPU image (2.9 GB, for x86-64 and ARM64): meshing on a CPU alone takes hours a climb.
On x86-64 it packs big meshes' textures tighter too, which takes one core for up to half an hour, and 2 GB of memory.
Nor does one whose GPU has less memory in all than any job needs (3.9 GB); one with less than meshing needs (7.4 GB) takes
the rest.

It takes no climbs while others keep the GPU busy (over 50% as a median over 3 minutes, until it's quiet again for 5;
--busy-gpu-util), while its GPU doesn't answer (nvidia-smi failing, as after a driver update before a restart), or
while less than 24 GB of memory is free (--need-ram-gb; 4 GB for filtering and beta alone), and only those whose GPU memory fits in
what's free; it tells the server why, which keeps a record of how often each machine works, waits or is held back. A
climb it has started, it finishes. Its CPU use is held down by --nice and --cpus.

On an Apple Silicon Mac, --native runs jobs without Docker, where a container gets no GPU: from tools it fetches once
(COLMAP, OpenMVS, Python and what else jobs use, built for Macs: 640 MB to fetch, 2.1 GB unpacked under
~/.bouldermesh-worker/tools, from where the server says, checked against the SHA-256 published beside them), and the
jobs' code from the server
itself, the same as the server's Docker image holds. A climb's depth maps are then made on the Mac's GPU (Metal), and
the rest on its CPU; it takes every kind of job but those that need an NVIDIA GPU (a capture's scenery), and climbers'
bodies on its own GPU where it has 16 GB of memory. No container holds such a job, as Docker's does. In its place each runs under a profile of macOS's own
sandbox, which keeps it from reading or changing this account's files (but its own folder, the models' cache and the
tools), from signalling other programs and from sending Apple events; it's still a program of this account's
otherwise, so run it for a server you trust. --docker goes back to Docker.

More than one can run on a machine, each with its own --home (and so its own token) and the same --data
(deploy/bouldermesh-worker@.service). Their jobs' GPU steps then take turns, by a lock file in --data, so that two never
run the GPU out of memory together: a job waits for the other's step to finish, its CPU steps going on meanwhile. Nor
does one hold back for another's use of the GPU.

On Debian or Ubuntu, `python3 bouldermesh_worker.py --setup` installs what's missing of Docker and, for an NVIDIA GPU
with its driver, NVIDIA's container toolkit, and lets you use Docker, asking before each step. It never installs a GPU
driver, and asks before restarting Docker, which stops containers running then.

At a terminal, --check ends by offering to start it by itself from then on, whenever the computer starts, as a systemd
service of your own (~/.config/systemd/user/bouldermesh-worker.service), running a copy of the script in
~/.bouldermesh-worker. Then `journalctl --user -u bouldermesh-worker -f` shows what it's doing, and
`systemctl --user disable --now bouldermesh-worker` stops it for good. On a Mac, it's a launchd agent of your own instead
(~/Library/LaunchAgents/org.bouldermesh.worker.plist), which starts whenever you log in, as Docker Desktop does:
`tail -f ~/Library/Logs/bouldermesh-worker.log` shows what it's doing, and `launchctl bootout gui/$(id -u)/org.bouldermesh.worker`
stops it (delete the file too, for good). Options that aren't remembered (--nice, --need-gb, --docker-arg and
--no-auto-update), and DOCKER_* and BOULDERMESH_* variables, are in that file alone: --check with others offers to change
them there, and keeps those it isn't given.

When the server has a newer version of this script, it says so when the script asks for a climb, and the script replaces
itself with that (checked against what the server said of it) and starts again, between one job and the next, never
during one; --no-auto-update stops that.

With an NVIDIA GPU, it tells the server what nvidia-smi says of it (each card's name, memory, use and driver, and the
CUDA version) as it starts, before taking any job. Whoever runs the server can also ask it for diagnostics, to see why
it's stuck: what it's doing and since when, nvidia-smi's view again, Docker's version and this script's containers and
images, free room and memory, how much each of its own folders takes, its last 150 lines of log, and its service's
journal if it runs as one. That's all it ever sends: the server can't name a command for it to run. --no-diagnostics
turns that off (remembered).

When it gives a job back for another machine, or stops itself (no room, Docker not answering, an error it didn't
expect), it tells the server why, in the words it logs here, so that whoever runs the server can see what's wrong
without this machine's log. Stopped with Ctrl-C or by its service, it says only that it was stopped.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import queue
import re
import secrets
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import platform
from collections import deque
from pathlib import Path

# The script's version, which the server compares with the one it serves to tell a running copy to update itself. Keep
# it alone on its line, with nothing after the number: scripts before 8 find it in the newer one only as that.
# 2: takes task.json for a reconstruction; 3: updates itself when the server says to;
# 4: holds back while others keep its GPU busy or its memory is short, and says so;
# 5: says goodbye when it stops, so that the server knows at once it's gone;
# 6: updates itself when downloaded into another git repository's folder, and says why if not;
# 7: keeps a record of its time (usage.jsonl), and says once an hour how the hour went;
# 8: its version alone on its line, as updating needs (with a comment after it, the server never offered an update)
# 9: says the name it asks for is shown on the site's public leaderboard;
# 10: measures its jobs' share of the GPU's use, and says which GPU it has, for the leaderboard's compute
# 11: --setup installs Docker and NVIDIA's container toolkit where they're missing; says what's wrong with Docker at once
# 12: filters a harvest's photos for those of other rocks (remote_job.py --task filter), sent its photos, the anchors from
#     other harvests (more/) and what the server's cache knows of them (cache.sqlite)
# 13: --tasks, and without a GPU, filtering alone by default
# 14: without a GPU, finds beta too (the pose model runs on the CPU), in the slim image
# 15: rides out the server being away mid-job (a restart): the job carries on, its log kept and sent once it's back
# 16: a GPU with too little memory for any job is left out, and the CPU works instead
# 17: --check offers to start it by itself whenever the computer starts, as a systemd service of the user's own
# 18: fits a capture's scenery (remote_job.py --task splat), with a GPU
# 19: takes only the jobs its GPU's memory in all could hold; reads that memory before it first asks, which a start
#     followed so closely as to ask before it had, and was given a job of any size; waits for the GPU's driver at boot
# 20: tells the server what nvidia-smi says of its GPU (name, memory, driver, CUDA) as it starts; sends
#     diagnostics when the server asks (--no-diagnostics: never)
# 24: says what each job is (meshing, finding beta or size, filtering, scenery) and of which project or mesh, with its link
# 26: on a Mac, --check offers to start it by itself as a launchd agent; checks the room on Docker Desktop's disk
# 27: takes a scenery job's frames (scenery/), which before it refused as something a job shouldn't hold
# 29: takes a mesh's kept reconstruction and features (kept/), for adding photos to its model (incremental.py)
# 30: does A/B tests of meshing (remote_job.py --task abtest), with a GPU
# 31: sends an A/B test's results even if it exits non-zero after them (not what lost them: compute.follow() didn't
#     take their result line as one)
# 32: with memory short for a climb (NEED_RAM_GB, now 12), takes filtering, beta and size jobs still (LIGHT_TASKS)
# 34: packs a mesh's textures tighter (remote_job.py --task repack), on the CPU, with a GPU or (on x86-64) without
# 35: makes meshes' copies for viewing and draws their pictures (--task pack, thumb), on the CPU, with a GPU or without
# 36: paints a mesh's backdrop from its placed photos (--task bowl), on the CPU, with a GPU or without
# 37: textures a mesh again from its kept cameras and placed photos, keeping its shape (--task texture): on the CPU, but
#     only on machines with a GPU, as the slim image the others run has no COLMAP or OpenMVS
# 39: holds back, saying why, while its GPU doesn't answer (as after a driver update before a restart), and tells the
#     server, which tells the site's owner; no longer says others keep its GPU busy when it has no samples to go by
# 40: takes the climber's body through goes (--task body), on machines with a GPU, fetching the model it needs (SAM 3D
#     Body's weights, 2.8 GB) from the server the first time, into the models cache
# 41: fits a splat of what's round an upload's own mesh from its own photos (--task splat, given splat.own_task())
# 42: a download cut short partway keeps what came and carries on from there, rather than stopping the script (which
#     restarted and took the same job again, for ever, on a link too slow for a part to come whole)
# 43: says the memory it has free as it asks for work, so that a climb killed for memory on another machine is given
#     only to one with more; one it hands back for a machine with more memory, it sends what it had done with
#     (checkpoint.py), for that one to carry on from; it notes how fast its link to the server is, telling the server,
#     and its reconstructions, which weigh that against making again what they've done
# 44: times TextureMesh on a test's inputs (--task texturetest: scene/, and openmvs/ for a build of its own), on the
#     CPU, on machines with a GPU or (on x86-64, in the server's own image, which has OpenMVS) without
# 45: embeds hold makers' shop pictures for the catalogue (--task makers), on a GPU if it has one, else the CPU
# 46: takes a body job's full-size clips of hands on holds (clips/), which 45 refused as something a job shouldn't hold
# 49: makes big meshes' tiles, for the viewer to load each part only as finely as the view needs (--task tiles), on x86-64
# 50: --skip-tasks: every kind of job it would take but those, so that kinds added later are taken too
# 51: meshes a board's holds again at their photos' full size (--task detail), on machines with a GPU
# 52: --native: jobs without Docker on an Apple Silicon Mac, from tools it fetches and the server's own job code
# 61: looks gym captures' meshes over that are too big for the server's memory (--task gymlook), on any machine
# 65: --check offers to change the settings that only its service's file holds (--nice, --docker-arg, DOCKER_HOST...), where
#     it said a restart was enough; a run by hand is refused while the service waits to start again too, and a service
#     that was enabled but couldn't be started then is remembered
# 64: takes the photos' own light out of a mesh's textures, for the viewer's Sun mode (--task delight), on machines with
#     a GPU: its model (Marigold-IID-Lighting, 1.9 GB) comes from Hugging Face the first time, into the models cache, and
#     only a machine with room for it beyond what its other jobs are kept takes that kind
# 63: a job that fails sends back what its failed tools were given and their logs (the job's failed/), for the server to keep
# 62: asks for work only once awake a few minutes after sleeping, not in the minute a sleeping Mac wakes every 15; a Mac
#     on mains power is kept from sleeping while a job runs (caffeinate -s)
# 59: a Mac that can't fetch the tools the server names (not published yet) says so and carries on with those it has,
#     trying again every half hour, where it stopped asking for work meanwhile
# 58: a Mac without Docker takes climbers' bodies too, on its own GPU, once it has version 2 of the tools and 16 GB of memory
# 57: a tools folder that can't be on PATH (a URL given to --native, a ':' in it) is refused, and one remembered is
#     forgotten; a job's Python is the tools' own, never the account's; a job that dies without saying why sends its last lines
# 56: an Apple Silicon Mac set up anew runs jobs without Docker (--native) unasked; --setup there says there's nothing to install
# 53: a Mac's jobs without Docker are fenced off from the account's files by macOS's sandbox, with a home of their own
VERSION = 65
TOOLS_RETRY = 30 * 60       # seconds between tries to fetch tools that couldn't be fetched (not published yet)
SLEPT_LEAST = 60            # seconds the wall clock ran on past the awake clock that say the machine slept (SleepWatch)
AWAKE_FIRST = 180           # seconds awake after a sleep before it asks for work again
TAIL_LINES, TAIL_CHARS = 6, 900     # of a job that dies without a "FAILED:" line: what's sent as why (stream())
SCRIPT_PATH = "/worker/bouldermesh_worker.py"     # where the server serves it
LINK_FILE = "link.json"     # in its settings folder, and given each job: {up, down}, bytes a second to and from the server
RATE_LEAST = 16 * 2**20     # bytes a transfer must be for its rate to count (note_rate())
AGENT = "bouldermesh-worker"
TASKS = ("reconstruct", "beta", "scale", "filter", "splat", "abtest", "repack", "pack", "thumb", "bowl", "texture", "body",
         "texturetest", "makers", "bake", "clean", "tiles", "detail", "gymlook", "delight")  # remote_job.py's: meshing a climb, finding
                                                    # its beta, finding its size, filtering a harvest's photos, fitting a
                                                    # capture's scenery, meshing photos with two COLMAPs to compare them,
                                                    # packing a mesh's textures tighter, making its copies for viewing,
                                                    # drawing its picture, painting its backdrop, texturing it again,
                                                    # the climber's body through goes, timing TextureMesh for a test,
                                                    # embedding hold makers' shop pictures, baking viewing copies
                                                    # that stalled (47 on; it gives way to any other work),
                                                    # finding a big mesh's stray pieces (48 on), a board's
                                                    # holds in full detail (51 on), looking a big gym
                                                    # capture's mesh over (61 on), taking the photos'
                                                    # own light out of a mesh's textures (64 on)
# the least GPU memory the server reckons each kind of job may need (pullwork.gpu_need_mb(task, 0)), in MB: a GPU with
# less than that in all is never given one, so it doesn't take it; with less than any, it works on the CPU instead
GPU_LEAST_MB = {"reconstruct": 7600, "beta": 4000, "scale": 4000, "filter": 4000, "splat": 8000, "abtest": 7600, "repack": 0, "pack": 0, "thumb": 0, "bowl": 0,
                "texture": 0, "body": 7000, "texturetest": 0, "makers": 0, "bake": 0, "clean": 0, "tiles": 0, "detail": 4000, "gymlook": 0,
                "delight": 6000}
SMALL_GPU_MB = min(v for v in GPU_LEAST_MB.values() if v)
GPU_LEAST_CAP = {"splat": 7.5}     # the oldest GPUs each kind of job runs on (CUDA compute capability): gsplat is built
                                    # for 7.5 on (the Dockerfile's TORCH_CUDA_ARCH_LIST), so not a GTX 1080's 6.1
BOOT_GRACE = 300            # seconds after the computer starts in which a GPU's driver that doesn't answer yet is waited for
# what a machine without a GPU takes, unless --tasks says otherwise: packing textures and baking copies need xatlas, which the ARM64 image
# hasn't (no wheel of it for ARM64); texturing a mesh again needs COLMAP and OpenMVS, which the slim image hasn't. A
# texture test runs in the server's own image (x86-64 only), which has OpenMVS, and goes only to the machine it names
CPU_TASKS = ("filter", "beta", "pack", "thumb", "bowl", "makers", "clean", "gymlook") + (("repack", "texturetest", "bake", "tiles") if platform.machine().lower() in ("x86_64", "amd64") else ())
# what a machine that runs jobs without Docker takes (--native: an Apple Silicon Mac), unless --tasks says otherwise:
# all but what needs CUDA (a capture's scenery, a board's holds in full detail, textures' own light) and the other COLMAP (meshing photos
# with two to compare them), which it never takes. Climbers' bodies (SAM 3D Body, on the Mac's own GPU) it takes from
# the version of the tools that has SAM's code (NATIVE_FROM), with NATIVE_BODY_GB of memory in all: the model is 2.8
# GB of weights, in memory the GPU shares with everything else
NATIVE_NEVER = ("splat", "abtest", "detail", "delight")
NATIVE_FROM = {"body": 2}
NATIVE_BODY_GB = 16
NATIVE_TASKS = tuple(t for t in TASKS if t not in NATIVE_NEVER)
NATIVE = False              # --native: jobs run here, so the memory free for them is this machine's own (mem_available_gb())
TOOLS_FILE = "tools.json"   # in a tools folder: its version and platform, and how a job finds what's in it (the server's
                            # backend/native.py)
TOOLS_GB = 6.0              # room the tools need while fetched and unpacked (the pack, and the folder it becomes)
CODE_ID = re.compile(r"[0-9a-f]{64}")      # the jobs' code as the server packs it: its SHA-256


def native_platform() -> str:
    """This machine, as the builds of the tools for running jobs without Docker name theirs: macos-arm64 for an Apple
    Silicon Mac, the only one built so far (the server says if it has none for another)."""
    machine = platform.machine().lower()
    return f"{ {'darwin': 'macos'}.get(sys.platform, sys.platform)}-{ {'aarch64': 'arm64', 'amd64': 'x86_64'}.get(machine, machine)}"


def tools_here(root: Path, plat: str) -> dict[int, Path]:
    """The tools for running jobs without Docker that are under root, whole, for this kind of machine: {version: folder}.
    A folder for each version, <platform>-v<N>, as fetched (Worker.fetch_tools() renames it to that once it's all
    there); or root itself, where it's a tools folder (one built here, by deploy/macos/build-tools.sh)."""
    out: dict[int, Path] = {}
    for d in [root, *sorted(root.glob(f"{plat}-v*"))] if root.is_dir() else []:
        try:
            rec = json.loads((d / TOOLS_FILE).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and isinstance(rec.get("version"), int) and rec.get("platform") == plat \
                and (d == root or d.name == f"{plat}-v{rec['version']}"):
            out.setdefault(rec["version"], d)
    return out


def bad_tools_dir(where: str | None) -> str | None:
    """What's wrong with a folder given to --native for the tools, if anything: None for none given, or one that will
    do. A folder with PATH's separator in it can't be put on PATH, so a job would run with another Python, the
    account's own, which the fence then keeps from its own files; and --native https://<site> (the server's address
    where --server was meant) makes such a folder, as it did on the first Mac tried (Dec 9, 2026)."""
    if not where:
        return None
    if "://" in where:
        return f"{where} is an address, not a folder: the server goes after --server, and --native needs nothing after it"
    full = str(Path(where).expanduser().resolve())
    if os.pathsep in full:
        return f"{full} has '{os.pathsep}' in it, so it can't be on PATH for jobs to find the tools in"
    return None


def tools_python(tools: Path) -> str | None:
    """The tools' own python3, which a job without Docker runs with: only in the folders its tools.json lists, never
    one of the account's that is on PATH (which can't read its own files inside the fence)."""
    rec = json.loads((tools / TOOLS_FILE).read_text())
    return shutil.which("python3", path=os.pathsep.join(str(tools / p) for p in rec.get("path") or []))


def tools_env(tools: Path, base: dict) -> dict:
    """A job's environment with a tools folder's own in it, over base: its folders first on PATH, and the variables
    the jobs' code finds each tool by, as its tools.json lists them, relative to the folder."""
    rec = json.loads((tools / TOOLS_FILE).read_text())
    front = [str(tools / p) for p in rec.get("path") or []]
    out = dict(base)
    out["PATH"] = os.pathsep.join(front + [p for p in out.get("PATH", "").split(os.pathsep) if p and p not in front])
    out.update({str(k): str(tools / str(v)) for k, v in (rec.get("env") or {}).items()})
    return out


def unpack_within(tar_path: Path, dest: Path, top: str | None = None, links: bool = False) -> None:
    """Unpack a tar fetched for running jobs without Docker (the jobs' code, the tools) into dest: only files and
    folders, all under top if given, and with links, links to what's inside it; nothing that would land outside dest."""
    with tarfile.open(tar_path) as tar:
        members = [t for t in tar.getmembers() if Path(t.name).parts or not t.isdir()]     # not "." itself
        for t in members:
            parts = Path(t.name).parts
            fine = t.isfile() or t.isdir() or links and (t.issym() or t.islnk())
            if fine and (t.issym() or t.islnk()):
                to = os.path.normpath(os.path.join(os.path.dirname(t.name) if t.issym() else "", t.linkname))
                fine = not os.path.isabs(t.linkname) and to.split(os.sep)[0] != ".."
            if not fine or not parts or ".." in parts or Path(t.name).is_absolute() or top and parts[0] != top:
                raise RuntimeError(f"the pack holds something it shouldn't: {t.name!r}")
        tar.extractall(dest, members=members, **({"filter": "tar" if links else "data"} if hasattr(tarfile, "data_filter") else {}))


SANDBOX_EXEC = "/usr/bin/sandbox-exec"      # macOS's own: runs a command under a Seatbelt profile


def fence_profile(read: list, write: list) -> str:
    """The Seatbelt profile a job without Docker runs under on a Mac (sandbox-exec), in place of a container's walls:
    it may write only under the folders in write (its own, the models' cache) and macOS's per-user temporary folders,
    read nothing under /Users or /Volumes but those and the folders in read (the tools, the jobs' code), signal only
    its own processes, and send no Apple events. So a job's code can't read or change the account's files, this
    script's token among them. Everything else is as for any program of the account's (the network, the GPU, other
    services it can ask things of), which a container would wall off too: a fence, not a container."""
    def paths(folders) -> str:
        return " ".join('(subpath "%s")' % os.path.realpath(str(f)).replace("\\", "\\\\").replace('"', '\\"') for f in folders)
    return "\n".join((
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        f'(allow file-write* {paths(write)} (subpath "/private/var/folders") (subpath "/private/tmp") (subpath "/dev"))',
        '(deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath "/private/var/root"))',
        f"(allow file-read-data {paths([*read, *write])})",
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny appleevent-send)"))


def fenced(cmd: list[str], read: list, write: list) -> list[str]:
    """cmd, run under fence_profile()."""
    return [SANDBOX_EXEC, "-p", fence_profile(read, write), *cmd]


def mac_total_gb() -> float | None:
    """All of a Mac's memory, in GB (sysctl hw.memsize); None if it won't say."""
    try:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=30).stdout) / GB
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def native_tasks(tasks: tuple[str, ...], tools: int, memory_gb: float | None) -> tuple[str, ...]:
    """Of the kinds of job a machine without Docker takes (tasks), those it can do now: with the newest version of the
    tools it has (tools; 0 for none) and its memory in all. Bodies need NATIVE_FROM's version and NATIVE_BODY_GB."""
    return tuple(t for t in tasks if NATIVE_FROM.get(t, 0) <= tools
                 and (t != "body" or (memory_gb or 0) >= NATIVE_BODY_GB - .5))


def mac_free_gb() -> float | None:
    """Memory a job could have on a Mac, as vm_stat counts it: pages free, inactive, speculative and purgeable (what
    macOS gives up without swapping); None if vm_stat won't say."""
    try:
        text = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=30).stdout
        page = int(re.search(r"page size of (\d+) bytes", text)[1])
        pages = sum(int(re.search(rf"^Pages {k}:\s+(\d+)\.", text, re.M)[1]) for k in ("free", "inactive", "speculative", "purgeable"))
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None
    return pages * page / GB


def skipping(tasks: tuple[str, ...], skip: str | None) -> tuple[str, ...]:
    """The kinds of job it takes (tasks) but those --skip-tasks names (skip, comma-separated)."""
    left = set((skip or "").replace(" ", "").split(","))
    return tuple(t for t in tasks if t not in left)


INPUTS = ("photos", "masks", "mesh", "videos", "more", "scenery", "cache.sqlite", "task.json", "kept",   # what a job's folder may hold
          "checkpoint.tar",     # (what a machine that handed it back had done: 43 on)
          "scene", "openmvs",   # (a texture test's inputs, and a TextureMesh build to time: 44 on)
          "clips")              # (a body job's full-size clips: 46 on)
SEND_EVERY = 5              # seconds between reports of a job's log, which also tell the server it's alive
AWAY_MAX = 3600             # seconds a job carries on with the server out of reach (as it restarts) before it's given up
AWAY_EVERY = 60             # the most seconds between tries to reach it again meanwhile
KEPT_LINES = 20000          # a job's log kept meanwhile: the first line and the latest, beyond this
AWAY_CODES = (502, 503, 504, 520, 521, 522, 523, 524)   # the server, or the way there (Cloudflare), is away
GPU_LOCK = "gpu.lock"       # under --data: jobs' GPU steps take turns by it (backend/gputurn.py), however many workers run
APP = os.environ.get("BOULDERMESH_APP", "/app")    # where the image keeps BoulderMesh, for --in-image (a test's own)
JOB_ID = re.compile(r"[0-9a-f]{12}")
MODEL_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")     # a model the server hands out (a job's "models"), and its files'
MODEL_FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}){0,3}")
GB = 2**30                  # as df -h counts them
CLIMB_GB = 3.0              # a climb's job folder at its biggest: its photos, COLMAP's and OpenMVS's work, its results
CLIMBS_AHEAD = 2            # room for this many climbs before taking one
MODELS_GB = 8.3             # the models jobs download the first time they need them (VGGT's weights are 4.7 GB of it, SAM
                            # 3D Body's 2.8, from the server)
LIGHT_MODEL_GB = 1.9        # and Marigold-IID-Lighting's, which only taking the photos' light out of textures needs: room
                            # for it is asked of that kind of job alone (light_short()), not of all as MODELS_GB is
LIGHT_MODEL = ("huggingface", "models--prs-eth--marigold-iid-lighting-v1-1", "snapshots")   # where it is in the models cache
IMAGE_TIMES = 4             # an image takes about this many times its download (compressed layers, kept, and unpacked)
IMAGE_GUESS_GB = 18         # what to allow for an image whose size the registry won't say (the GPU build's is about 16)
IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,254}")
TURNED_AWAY = 3             # the exit status when the server won't take this script: starting again won't help,
                            # so systemd units leave it stopped (RestartPreventExitStatus)
BUSY_GPU_UTIL = 50          # others' GPU use (%), as a median, over which it takes no climbs
# memory free (MemAvailable) a climb may need at its peak; the variable, as the flag. It was 24, from CPU SIFT on hal-2
# and hal-3 running a thread for each of 48 cores within a quota of 6 (24.5 GB); since the server's image gives each
# step only the threads of the cores it's given (pipeline.cpu_budget()), and feature extraction only those the memory
# free can take, the rest of a climb stayed under 12 GB in all but 3 of 489 (Nov 24)
NEED_RAM_GB = float(os.environ.get("BOULDERMESH_NEED_RAM_GB", "12"))
LIGHT_RAM_GB = 4            # and without meshing: filtering's CLIP model and its matching
LIGHT_TASKS = ("filter", "beta", "scale", "repack", "pack", "thumb", "bowl", "makers")   # what it still takes while memory is short for a climb (memory_short())
LIGHT_GB = 2.0              # room for a job's folder and CLIP's weights, without meshing
# seconds between GPU samples, over which others' use makes it hold back, and over which it must be quiet again to stop
FAULT_AFTER = 3         # nvidia-smi failing this many times running (GPU_EVERY apart) means the GPU doesn't answer
GPU_EVERY, BUSY_WINDOW, QUIET_WINDOW = (float(x) for x in os.environ.get("BOULDERMESH_GPU_WINDOWS", "5,180,300").split(","))
SHARE_EVERY = 15            # seconds between looks at which of the GPU's processes are a job's, for its share of the GPU's use


STARTED = time.time()
RECENT: deque = deque(maxlen=300)   # this script's own last lines, for the diagnostics the server may ask for


def log(msg: str) -> None:
    global _logged
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    RECENT.append(line)
    print(line, flush=True)
    _logged += 1
    if _logged % 500 == 0 and as_agent():
        trim_agent_log()


_logged = 0


GPU_FIELDS = ("name", "memory.total", "memory.used", "memory.free", "utilization.gpu", "driver_version")


def _num(text: str) -> float | None:
    """A number nvidia-smi gave, or None for one it couldn't ("[N/A]", "[Not Supported]")."""
    try:
        return float(text)
    except ValueError:
        return None


def gpu_report() -> dict | None:
    """What nvidia-smi says of this machine's GPUs, for the server to know as it joins, before giving it a job: each
    card's name, memory (total, used and free, MB), utilization and driver, and the CUDA version its driver supports;
    with its raw output and any error, so that a card it can't read is seen as that. None without nvidia-smi."""
    if not shutil.which("nvidia-smi"):
        return None
    out: dict = {"gpus": [], "cuda": None, "error": None}
    try:
        r = subprocess.run(["nvidia-smi", f"--query-gpu={','.join(GPU_FIELDS)}", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=30)
        out.update(rc=r.returncode, raw=r.stdout.strip()[:600], error=r.stderr.strip()[:300] or None)
        for line in r.stdout.splitlines():
            vals = [v.strip() for v in line.split(",")]
            if len(vals) == len(GPU_FIELDS):
                name, total, used, free, util, driver = vals
                out["gpus"].append({"name": name[:80], "total_mb": _num(total), "used_mb": _num(used), "free_mb": _num(free),
                                    "util": _num(util), "driver": driver[:40]})
        m = re.search(r"CUDA Version:\s*([\d.]+)", subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=30).stdout)
        out["cuda"] = m[1] if m else None
    except (OSError, subprocess.SubprocessError) as e:
        out["error"] = f"{type(e).__name__}: {e}"[:300]
    if not out["gpus"] and not out["error"]:
        out["error"] = "nvidia-smi gave no GPU it could read"
    return out


def gpu_summary(info: dict | None) -> str:
    """gpu_report() in a line, as the log and the admin page say it."""
    if not info:
        return "no nvidia-smi"
    cards = [f"{g['name']}, {g['total_mb'] / 1024:.1f} GB" if g.get("total_mb") else f"{g['name']}, memory unreadable"
             for g in info.get("gpus") or []]
    driver = next((g["driver"] for g in info.get("gpus") or [] if g.get("driver")), None)
    return ("; ".join(cards) or "no GPU read") + (f", driver {driver}" if driver else "") + (f", CUDA {info['cuda']}" if info.get("cuda") else "") \
        + (f" (nvidia-smi: {info['error']})" if info.get("error") else "")


def cgroup_of(pid: int) -> str:
    """A process's cgroups (/proc/<pid>/cgroup), which name the container it's in, or "" if it can't be read."""
    try:
        return Path(f"/proc/{pid}/cgroup").read_text()
    except OSError:
        return ""


class GpuWatch:
    """The GPU's use (nvidia-smi), sampled every GPU_EVERY seconds on a thread of its own, each sample marked by whether
    a job of this script's was running then (or had just ended), so that others' use can be told from its own."""

    def __init__(self, first: tuple | None = None):
        self.samples: deque = deque(maxlen=int(QUIET_WINDOW / GPU_EVERY) + 10)     # (time, util %, used MB, total MB, ours)
        self.running, self.ours_until = False, 0.0
        self.name = self.gpu_name()
        self.lock = threading.Lock()
        self.job: dict | None = None    # the job running: {container, id (its full id, once known), busy (s), last}
        self.fault: str | None = None   # what nvidia-smi says, once it has failed FAULT_AFTER times running; None while it answers
        self.failed = 0
        first = first or self.sample()      # before asking for work, which says what's free
        if first:
            self.samples.append((time.time(), *first, False))
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def gpu_name() -> str | None:
        """The first GPU's name ("NVIDIA GeForce RTX 3090"), for the leaderboard to weigh its time by."""
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=30)
            return r.stdout.splitlines()[0].strip()[:80] or None
        except (OSError, subprocess.SubprocessError, IndexError):
            return None

    @staticmethod
    def compute_capability() -> float | None:
        """The first GPU's CUDA compute capability (6.1 for a GTX 1080), or None if nvidia-smi doesn't say."""
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"], capture_output=True,
                               text=True, timeout=30)
            return float(r.stdout.splitlines()[0].strip())
        except (OSError, subprocess.SubprocessError, IndexError, ValueError):
            return None

    def job_start(self, container: str | None) -> None:
        """A job's container starts: its share of the GPU's use is measured from now (job_end())."""
        with self.lock:
            self.job = {"container": container, "id": None, "busy": 0.0, "last": time.time()}

    def job_end(self) -> dict | None:
        """The job's GPU use: {name, busy_seconds}: the GPU's utilization while it ran, times the job's share of the
        memory the processes using the GPU held (all of it when only the job's were), summed over the samples."""
        with self.lock:
            job, self.job = self.job, None
        return {"name": self.name, "busy_seconds": round(job["busy"], 1)} if job else None

    def _job_share(self, util: float) -> None:
        """Add the running job's part of this sample: the GPU's utilization times the job's share, its processes found
        by their cgroup (the container's id) among those nvidia-smi says use the GPU. That share is looked at again every
        SHARE_EVERY seconds, only while a job runs: one more nvidia-smi call then."""
        with self.lock:
            job = self.job
        if not job:
            return
        now = time.time()
        dt, job["last"] = min(now - job["last"], 3 * GPU_EVERY), now
        if now - job.get("share_at", 0) < SHARE_EVERY:
            with self.lock:
                job["busy"] += util / 100 * job.get("share", 0.0) * dt
            return
        job["share_at"] = now
        if job["container"] is None:    # --in-image: this container's GPU is the job's alone
            with self.lock:
                job["share"] = 1.0
                job["busy"] += util / 100 * dt
            return
        if not job["id"]:
            r = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", job["container"]], capture_output=True, text=True, timeout=30)
            job["id"] = r.stdout.strip() if r.returncode == 0 else None
        if not job["id"]:
            return
        try:
            r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=30)
            apps = [(int(p), float(mb)) for p, mb in (line.split(",") for line in r.stdout.splitlines() if line.strip())]
        except (OSError, subprocess.SubprocessError, ValueError):
            return
        mine = sum(mb for pid, mb in apps if job["id"] in cgroup_of(pid))
        total = sum(mb for _, mb in apps)
        job["share"] = mine / total if mine and total else 0.0
        with self.lock:
            job["busy"] += util / 100 * job["share"] * dt

    @staticmethod
    def sample(out: str | None = None) -> tuple[float | None, float, float] | None:
        """The first GPU's (utilization %, memory used MB, memory total MB), or None if nvidia-smi can't say its memory;
        its utilization None where it says "[N/A]", as some drivers do. From out, nvidia-smi's output, if given."""
        if out is None:
            r = quiet(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"])
            out = r.stdout if r and r.returncode == 0 else ""
        for line in out.splitlines():      # the first GPU's, after any warning printed before it
            fields = [f.strip() for f in line.split(",")]
            if len(fields) != 3:
                continue
            try:
                used, total = float(fields[1]), float(fields[2])
            except ValueError:
                continue
            try:
                util = float(fields[0])
            except ValueError:
                util = None
            return util, used, total
        return None

    def _loop(self) -> None:
        while True:
            time.sleep(GPU_EVERY)
            s = self.sample()
            self.failed = 0 if s else self.failed + 1
            if s:
                self.fault = None
            elif self.failed >= FAULT_AFTER and not self.fault:
                self.fault = self.fault_text()
            if s:
                if not self.running and self.siblings():
                    self.ours_until = max(self.ours_until, time.time() + 2 * GPU_EVERY)
                self.samples.append((time.time(), *s, self.running or time.time() < self.ours_until))
                try:
                    if s[0] is not None:
                        self._job_share(s[0])
                except (OSError, subprocess.SubprocessError):
                    pass

    @staticmethod
    def fault_text() -> str:
        """What nvidia-smi says when it can't read the GPU: its first line (as "Failed to initialize NVML: Driver/library
        version mismatch"), or that it said nothing."""
        r = quiet(["nvidia-smi", "-L"])
        said = [line.strip() for line in ((r.stdout or "") + (r.stderr or "")).splitlines() if line.strip()] if r else []
        return said[0][:200] if said else "nvidia-smi gave no answer"

    @staticmethod
    def siblings() -> bool:
        """Whether a job of another worker on this machine is running (a container named bmw-): its use of the GPU is
        not others' to hold back for, as its GPU steps and this one's take turns (GPU_LOCK)."""
        r = quiet(["docker", "ps", "-q", "--filter", "name=^bmw-"])
        return bool(r and r.returncode == 0 and r.stdout.strip())

    def ours(self, running: bool) -> None:
        """Mark a job of this script's as running, or ended (its use lingers in the samples for a little)."""
        self.running = running
        if not running:
            self.ours_until = time.time() + 2 * GPU_EVERY

    def others(self, seconds: float) -> list[float]:
        """Others' utilization in the samples of the last seconds, while no job of this script's ran."""
        cut = time.time() - seconds
        return [s[1] for s in list(self.samples) if s[0] >= cut and not s[4] and s[1] is not None]

    def free_mb(self) -> float | None:
        """GPU memory free in the last sample without a job of this script's; or, with none (after a long one), now."""
        mine = [s for s in list(self.samples) if not s[4]]
        if mine:
            return mine[-1][3] - mine[-1][2]
        now = None if self.running else self.sample()
        return now[2] - now[1] if now else None

    def total_mb(self) -> float | None:
        """All the GPU's memory, as its last sample had it."""
        last = list(self.samples)[-1:]
        return last[0][3] if last else None


def mem_available_gb() -> float | None:
    """Memory free for a job (MemAvailable), or where /proc/meminfo isn't there (a Mac), all that Docker's virtual
    machine has (docker_memory_gb()), or with --native, what the Mac itself could give (mac_free_gb()); or None."""
    if NATIVE and sys.platform == "darwin":
        return mac_free_gb()
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024 / GB
    except (OSError, ValueError, IndexError):
        pass
    return docker_memory_gb()


class Usage:
    """This machine's time for the server, kept as it goes: each job (its task, how long, how it ended) and each change
    between working, waiting for a climb and held back, as JSON lines in usage.jsonl in its folder; and once an hour, a
    line of how the hour went, there and in its log."""

    NAMES = {"working": "working", "idle": "waiting for climbs", "held": "held back"}

    def __init__(self, folder: Path):
        self.path = folder / "usage.jsonl"
        self.state, self.since, self.hour_start = None, time.time(), time.time()
        self.spent: dict[str, float] = {}
        self.jobs: list[str] = []

    def write(self, rec: dict) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > 5 * 2**20:     # the newest 5-10 MB kept
                self.path.replace(self.path.with_name(self.path.name + ".1"))
            with open(self.path, "a") as f:
                f.write(json.dumps({"t": round(time.time(), 1), **rec}) + "\n")
        except OSError:
            pass

    def to(self, state: str, why: str | None = None) -> None:
        """Now in this state ("working", "idle" or "held")."""
        now = time.time()
        if self.state:
            self.spent[self.state] = self.spent.get(self.state, 0.0) + now - self.since
        if state != self.state:
            self.write({"event": "state", "state": state, **({"why": why} if why else {})})
        self.state, self.since = state, now
        self.tick()

    def job(self, jid: str, task: str, seconds: float, outcome: str) -> None:
        self.write({"event": "job", "id": jid, "task": task, "seconds": round(seconds, 1), "outcome": outcome})
        self.jobs.append(outcome)

    def tick(self) -> None:
        """Once an hour has passed since the last: say how it went, and start the next."""
        now = time.time()
        if now - self.hour_start < 3600:
            return
        if self.state:
            self.spent[self.state] = self.spent.get(self.state, 0.0) + now - self.since
            self.since = now
        minutes = {k: round(v / 60) for k, v in self.spent.items()}
        ended = {o: self.jobs.count(o) for o in dict.fromkeys(self.jobs)}
        self.write({"event": "hour", "minutes": minutes, "jobs": ended})
        log(f"the last hour: " + ", ".join(f"{self.NAMES.get(k, k)} {v} min" for k, v in minutes.items())
            + (f"; jobs: {', '.join(f'{n} {o}' for o, n in ended.items())}" if ended else "; no jobs"))
        self.spent, self.jobs, self.hour_start = {}, [], now


class Gone(Exception):
    """The server no longer wants this job: it was stopped there, or the server restarted."""


class NotHere(Exception):
    """This machine can't do a job now, through no fault of the job's: it goes back for another machine."""


DOCKER_FAILED = 125     # docker run's own exit status when it couldn't start the container (its other codes are the job's)


# -- setting this machine up: Docker, and NVIDIA's container toolkit for its GPU (--setup) -------------------------
NVIDIA_REPO = "https://nvidia.github.io/libnvidia-container"
NVIDIA_KEYRING = "/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg"
INSTALL_DOCS = ("Docker: https://docs.docker.com/engine/install/ and, for an NVIDIA GPU, NVIDIA's container toolkit: "
                "https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html")


def os_release() -> dict:
    """/etc/os-release's fields, or {} where there's none (as on macOS)."""
    try:
        lines = Path("/etc/os-release").read_text().splitlines()
    except OSError:
        return {}
    return {k.strip(): v.strip().strip("\"'") for k, sep, v in (line.partition("=") for line in lines) if sep}


def quiet(cmd: list[str]) -> subprocess.CompletedProcess | None:
    """A command's output, or None if it couldn't be run."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None


def machine_state() -> dict:
    """What --setup, and starting, look at: the system; Docker (installed, and "ok", "denied" to this user or "stopped");
    whether this user is in the docker group; the containers running; an NVIDIA GPU (with a working driver, or only the
    hardware); and NVIDIA's container toolkit, and whether Docker has its runtime. And whether it runs as a systemd
    service, whose groups are those it had when its service manager started."""
    import getpass
    rel = os_release()
    ids = {rel.get("ID", "")} | set(rel.get("ID_LIKE", "").split())
    root = hasattr(os, "geteuid") and os.geteuid() == 0
    st = {"linux": sys.platform.startswith("linux"), "debian": bool(ids & {"debian", "ubuntu"}),
          "system": rel.get("PRETTY_NAME") or sys.platform, "root": root, "service": bool(os.environ.get("INVOCATION_ID")) or as_agent(),
          "user": os.environ.get("SUDO_USER") if root else getpass.getuser(),
          "docker": bool(shutil.which("docker")), "docker_state": None, "runtimes": [], "running": None, "in_group": False,
          "cdi": False, "cgroup": None, "gpu": False, "gpu_hardware": False,
          "toolkit": bool(shutil.which("nvidia-ctk") or shutil.which("nvidia-container-runtime-hook")),
          "have": {tool: bool(shutil.which(tool)) for tool in ("curl", "gpg")}}
    try:
        import grp
        group = grp.getgrnam("docker")
        import pwd
        st["in_group"] = bool(st["user"]) and (st["user"] in group.gr_mem or pwd.getpwnam(st["user"]).pw_gid == group.gr_gid)
    except (ImportError, KeyError):
        pass

    if st["docker"]:
        r = quiet(["docker", "info", "--format", "{{json .Runtimes}}"])
        if r and r.returncode == 0:
            st["docker_state"] = "ok"
            try:
                st["runtimes"] = sorted(json.loads(r.stdout or "{}"))
            except ValueError:
                pass
            ps = quiet(["docker", "ps", "-q"])
            st["running"] = len(ps.stdout.split()) if ps and ps.returncode == 0 else None
            st["cdi"], st["cgroup"] = cdi_ready(), cgroup_driver()
        else:
            st["docker_state"] = "denied" if r and "permission denied" in r.stderr.lower() else "stopped"
    smi = shutil.which("nvidia-smi") and quiet(["nvidia-smi", "-L"])
    st["gpu"] = bool(smi and smi.returncode == 0)
    st["gpu_hardware"] = st["gpu"] or nvidia_hardware()
    return st


def nvidia_hardware() -> bool:
    """Whether lspci finds an NVIDIA GPU, with or without its driver."""
    r = shutil.which("lspci") and quiet(["lspci"])
    return bool(r and re.search(r"(VGA|3D|Display).*NVIDIA", r.stdout, re.I))


def since_boot() -> float:
    """Seconds since the computer started (forever, where /proc/uptime doesn't say)."""
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return float("inf")


def gpu_fault_why(fault: str) -> str:
    """Why a machine whose GPU stopped answering is held back, from what nvidia-smi says, with what fixes it where
    that's known."""
    why = f"its GPU doesn't answer (nvidia-smi: {fault})"
    if "mismatch" in fault.lower():
        why += ("; the NVIDIA driver was updated while the old one is still loaded: restart the computer (or reload the "
                "nvidia kernel modules)")
    return why


def driver_answers(sleep=time.sleep) -> bool:
    """Whether an NVIDIA GPU's driver answers (nvidia-smi -L). While the computer started less than BOOT_GRACE ago, it
    waits for one that doesn't yet, if there's an NVIDIA GPU and its driver is installed: a service starting with the
    computer may come before the driver, and would otherwise work without the GPU until it's next started."""
    said = False
    while shutil.which("nvidia-smi"):
        r = quiet(["nvidia-smi", "-L"])
        if r and r.returncode == 0:
            return True
        if since_boot() > BOOT_GRACE or not nvidia_hardware():
            break
        if not said:
            log("the NVIDIA driver doesn't answer yet, as the computer has only just started: waiting for it")
            said = True
        sleep(10)
    if said:
        log("the NVIDIA driver didn't answer: working without the GPU")
    return False


def describe(st: dict) -> str:
    docker = ("not installed" if not st["docker"] else {"ok": "installed, and you can use it", "denied": "installed, but you can't "
              "use it yet", "stopped": "installed, but not running"}.get(st["docker_state"], "installed"))
    gpu = ("an NVIDIA GPU, with its driver" if st["gpu"] else "an NVIDIA GPU, but no driver for it" if st["gpu_hardware"]
           else "no NVIDIA GPU")
    toolkit = ("" if not st["gpu"] else "; NVIDIA's container toolkit: " + ("installed" if st["toolkit"] else "not installed")
               + (", and Docker has its runtime" if "nvidia" in st["runtimes"] else ""))
    return f"{st['system']}; Docker: {docker}; {gpu}{toolkit}"


def setup_steps(st: dict) -> tuple[list[dict], list[str]]:
    """What --setup would do on a machine in state st (machine_state()), for Debian, Ubuntu and their kin: steps, each
    {"why", "commands", "warn" (if any)}, in order, and notes on what it won't do. Every install asks apt's own question
    (no -y), and no step installs a GPU driver, which needs a reboot and can clash with a CUDA already there."""
    sudo = "" if st["root"] else "sudo "
    steps, notes = [], []
    if not st["docker"]:
        steps.append({"why": "Install Docker: Debian's or Ubuntu's own package of it (docker.io), which every release has",
                      "commands": [f"{sudo}apt-get update", f"{sudo}apt-get install docker.io"]})
    elif st["docker_state"] == "stopped":
        steps.append({"why": "Start Docker, and from now on with the machine", "commands": [f"{sudo}systemctl enable --now docker"]})
    if not st["root"] and not st["in_group"]:
        steps.append({"why": f"Let {st['user']} use Docker (the docker group), as jobs run in it as you",
                      "warn": "anyone who can use Docker can make themselves root on this machine, so this gives your "
                              "account that. It takes effect when you next log in (or in a shell started by newgrp docker).",
                      "commands": [f"{sudo}usermod -aG docker {st['user']}"]})
    elif st["docker_state"] == "denied":
        notes.append("You're in the docker group, but this login began before you were: log in again (or run newgrp docker), "
                     "and Docker will let you in.")
    if st["gpu"]:
        if not st["toolkit"]:
            missing = [pkg for tool, pkg in (("curl", "curl"), ("gpg", "gnupg")) if not st["have"][tool]]
            steps.append({"why": "Install NVIDIA's container toolkit, from NVIDIA's own repository, so that Docker can give jobs the GPU",
                          "commands": ([f"{sudo}apt-get install {' '.join(missing)}"] if missing else []) + [
                              f"curl -fsSL {NVIDIA_REPO}/gpgkey | {sudo}gpg --dearmor -o {NVIDIA_KEYRING}",
                              f"curl -fsSL {NVIDIA_REPO}/stable/deb/nvidia-container-toolkit.list | sed 's#deb https://#deb "
                              f"[signed-by={NVIDIA_KEYRING}] https://#g' | {sudo}tee /etc/apt/sources.list.d/nvidia-container-toolkit.list",
                              f"{sudo}apt-get update", f"{sudo}apt-get install nvidia-container-toolkit"]})
        if not st["toolkit"] or "nvidia" not in st["runtimes"] or not st.get("cdi"):
            running = st["running"] if st["docker"] else 0      # a Docker installed just now has none
            only_cdi = st["toolkit"] and "nvidia" in st["runtimes"]
            steps.append({"why": ("Let Docker give jobs the GPU as a CDI device: " + GPUS_LOSS) if only_cdi else
                                 "Give Docker NVIDIA's runtime, and the GPU as a CDI device (which a job keeps when systemd reloads)",
                          "commands": [f"{sudo}nvidia-ctk runtime configure --runtime=docker --cdi.enabled"]})
            steps.append({"why": "Restart Docker, for that to take effect",
                          "warn": None if running == 0 else
                          (f"this stops the {running} container(s) running now; those set to restart come back by themselves, "
                           "the rest don't. Say no to do it yourself later (sudo systemctl restart docker)." if running else
                           "this stops any containers running now; those set to restart come back by themselves, the rest don't. "
                           "Say no to do it yourself later (sudo systemctl restart docker)."),
                          "commands": [f"{sudo}systemctl restart docker"]})
            steps.append({"why": "Check a container can use the GPU (this fetches Ubuntu's image, about 30 MB)",
                          "commands": [f"nvidia-ctk cdi list | grep -q {CDI_DEVICE} || {sudo}nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml",
                                       f"{sudo}docker run --rm --device {CDI_DEVICE} ubuntu nvidia-smi -L"]})
    elif st["gpu_hardware"]:
        notes.append("This machine has an NVIDIA GPU, but no driver for it (nvidia-smi doesn't work), which --setup leaves to you, "
                     "as it needs a reboot and can clash with a CUDA you have: on Ubuntu, sudo ubuntu-drivers install, then "
                     "reboot, and run --setup again. Until then, jobs run on the CPU, several times slower.")
    else:
        notes.append("There's no NVIDIA GPU here, so jobs run on the CPU, several times slower than with one.")
    return steps, notes


def run_steps(steps: list[dict], ask=input, run=None, say=print) -> bool:
    """Show each step's commands and run them if the answer is yes, stopping at a no or a failure; whether all ran."""
    run = run or (lambda cmd: subprocess.run(["bash", "-o", "pipefail", "-c", cmd]).returncode)
    for i, step in enumerate(steps, 1):
        say(f"\n{i} of {len(steps)}: {step['why']}." + (f"\n  Note: {step['warn']}" if step.get("warn") else ""))
        for cmd in step["commands"]:
            say(f"    {cmd}")
        if ask("Run that? [y/N] ").strip().lower() not in ("y", "yes"):
            say("Stopped there. Run --setup again for the rest.")
            return False
        for cmd in step["commands"]:
            code = run(cmd)
            if code:
                say(f"That failed (exit status {code}): {cmd}\nNothing after it ran.")
                return False
    return True


def setup() -> int:
    """--setup: installs what's missing of Docker and NVIDIA's container toolkit, and lets this user use Docker, asking
    before each step. Never from a self-update or a service: only when its user asks, at a terminal."""
    st = machine_state()
    print(f"This machine: {describe(st)}.")
    if native_platform() == "macos-arm64":
        print("Nothing to install: on an Apple Silicon Mac, jobs run without Docker, with tools the script fetches itself "
              "the first time it's run (--docker, with Docker Desktop, OrbStack or Colima running, has it use Docker "
              "instead: it then only filters photos and finds beta, as Docker can't use a Mac's GPU).")
        return 0
    if sys.platform == "darwin":
        print("--setup installs only on Debian and Ubuntu. On a Mac, install Docker Desktop "
              "(https://docs.docker.com/desktop/setup/install/mac-install/), OrbStack or Colima, start it, and give it at least "
              "4 GB of memory (Docker Desktop: Settings, Resources). A Mac only filters photos and finds beta: Docker can't use its GPU. "
              "Then --check offers to start this script by itself whenever you log in.")
        return 1
    if not st["linux"] or not st["debian"]:
        print(f"--setup installs only on Debian, Ubuntu and systems based on them. Here, install them yourself: {INSTALL_DOCS}")
        return 1
    steps, notes = setup_steps(st)
    for note in notes:
        print(note)
    if not steps:
        print("Nothing to install or change.")
        return 0
    if not sys.stdin.isatty():
        print("--setup asks before each step, so it needs to be run at a terminal.")
        return 1
    print("Each step shows its commands first, and runs them only if you say so; sudo asks for your password.")
    if not run_steps(steps):
        return 1
    print(f"\nDone. This machine now: {describe(machine_state())}.")
    if any("usermod" in cmd for step in steps for cmd in step["commands"]):
        print("Log in again (or run newgrp docker) before starting the worker, for the docker group to take effect.")
    print(f"Then: python3 {Path(sys.argv[0]).name} --server https://<the site> --check")
    return 0


CDI_DEVICE = "nvidia.com/gpu=all"
# Why CDI is preferred to --gpus: said by --setup, and when a worker starts with --gpus under systemd's cgroup driver
GPUS_LOSS = ("with --gpus, a running job can lose the GPU whenever systemd reloads its units (a package upgrade, a snap "
             "refresh), as the GPU is added to its container behind Docker's back; given as a CDI device it stays")


def cdi_ready() -> bool:
    """Whether Docker here can give a container the GPU as a CDI device: Docker has CDI on, and NVIDIA's toolkit lists
    the device for every GPU."""
    r = quiet(["docker", "info", "--format", "{{json .CDISpecDirs}}"])
    try:
        if not (r and r.returncode == 0 and json.loads(r.stdout or "null")):
            return False
    except ValueError:
        return False
    r = shutil.which("nvidia-ctk") and quiet(["nvidia-ctk", "cdi", "list"])
    return bool(r and r.returncode == 0 and CDI_DEVICE in r.stdout)


def cgroup_driver() -> str | None:
    """Docker's cgroup driver ("systemd" or "cgroupfs"), or None if it doesn't say."""
    r = quiet(["docker", "info", "--format", "{{.CgroupDriver}}"])
    return r.stdout.strip() or None if r and r.returncode == 0 else None


def docker_problem(st: dict, gpu: str) -> str | None:
    """Why jobs can't run in Docker here (with the GPU, as --gpu asks), or None."""
    if not st["docker"]:
        return "Docker isn't installed"
    if st["docker_state"] == "denied":
        if st["in_group"] and st.get("service"):
            return ("you can't use Docker yet: your account's services started before you joined the docker group, and "
                    "get it only when they start again: restart the computer")
        return "you can't use Docker" + (" yet: log in again (or run newgrp docker), as you joined the docker group since"
                                         if st["in_group"] else " (you aren't in the docker group)")
    if st["docker_state"] != "ok":
        return "Docker isn't running"
    if gpu in ("auto", "all") and st["gpu"] and not st["toolkit"]:
        return ("this machine has an NVIDIA GPU, but Docker can't give it to jobs, as NVIDIA's container toolkit isn't "
                "installed (or run with --gpu none, for the CPU only)")
    return None


# -- starting by itself whenever the computer starts, as a systemd service of this user's own (offered by --check) --
UNIT = "bouldermesh-worker"     # the service's name, this user's or the system's (deploy/bouldermesh-worker.service)
NICE = 10                       # --nice's default
CARRIED = re.compile(r"PATH|(DOCKER|BOULDERMESH)_\w+")     # what of --check's environment the service runs with too


def autostart_state() -> dict:
    """What --check looks at before offering to start by itself: whether systemd runs this user's own services here
    (not root's, nor in WSL, whose Linux doesn't start with Windows), whether this user's or the system's service is
    enabled already (as systemctl is-enabled says: "enabled", "disabled", "not-found"...), and whether this user's
    services run with no one logged in (lingering), and so start with the computer."""
    import getpass
    linux = sys.platform.startswith("linux")
    try:
        wsl = linux and "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        wsl = False
    r = quiet(["systemctl", "--user", "show-environment"]) if linux and shutil.which("systemctl") else None
    systemd, user = bool(r and r.returncode == 0), getpass.getuser()
    launchd = sys.platform == "darwin" and bool(shutil.which("launchctl"))

    def said(cmd: list[str]) -> str:
        r = quiet(cmd) if systemd else None
        return r.stdout.strip() if r else ""
    return {"systemd": systemd, "root": hasattr(os, "geteuid") and os.geteuid() == 0, "wsl": wsl, "user": user,
            "user_unit": said(["systemctl", "--user", "is-enabled", UNIT]), "system_unit": said(["systemctl", "is-enabled", UNIT]),
            "linger": said(["loginctl", "show-user", user, "-p", "Linger", "--value"]) == "yes",
            "launchd": launchd, "agent": bool(launchd and agent_props())}


def autostart_offer(st: dict) -> tuple[bool, str | None]:
    """Whether --check offers to start by itself, on a machine as autostart_state() describes it, and if not, what it
    says instead (None: nothing, as where systemd doesn't run this user's services, nor launchd on a Mac)."""
    if st.get("launchd"):
        if st.get("agent"):
            return False, (f"It starts by itself already, whenever you log in, as your {AGENT} agent: tail -f {AGENT_LOG} "
                           f"shows what it's doing, and launchctl kickstart -k {agent_target()} has it take up settings "
                           "changed here (a climb it's on goes back to the server).")
        return not st["root"], None
    if st["system_unit"] == "enabled":
        return False, f"It starts by itself already, as the system's {UNIT} service: journalctl -u {UNIT} -f shows what it's doing."
    if st["user_unit"] == "enabled":
        return False, (f"It starts by itself already, as your {UNIT} service"
                       + ("" if st["linger"] else f", once you log in (sudo loginctl enable-linger {st['user']} starts it with the computer)")
                       + f": journalctl --user -u {UNIT} -f shows what it's doing, and systemctl --user restart {UNIT} has "
                       "it take up settings changed here (a climb it's on goes back to the server).")
    return st["systemd"] and not st["root"] and not st["wsl"], None


def unit_word(arg: str, dollars: bool = True) -> str:
    """arg as one word of a systemd unit's setting: its specifiers (%) escaped, and its variables ($), which ExecStart
    expands (dollars) but Environment doesn't, and quoted if it has a space, quote or backslash."""
    arg = arg.replace("%", "%%")
    if dollars:
        arg = arg.replace("$", "$$")
    if not arg or re.search(r"[\s\"'\\;]", arg):
        arg = '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return arg


WORD = re.compile(r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\\.|[^\s"'\\])+""")     # one word of a unit's setting, as it's written there


def read_word(raw: str, dollars: bool = True) -> str:
    """unit_word() undone: what a word of a unit's setting says (near enough, for one written by hand, to tell which
    option or variable it is)."""
    quoted = re.fullmatch(r"([\"'])(.*)\1", raw)
    word = re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], quoted[2] if quoted else raw).replace("%%", "%")
    return word.replace("$$", "$") if dollars else word


def service_options(args) -> dict[str, list[str]]:
    """The options this run was given that aren't remembered (config.json has the rest), each with its values ("" for
    one that takes none): a service has them only in its own file."""
    given = {"--nice": [] if args.nice is None else [str(args.nice)],
             "--need-gb": [] if args.need_gb is None else [f"{args.need_gb:g}"],
             "--docker-arg": list(args.docker_arg), "--no-auto-update": [""] if args.no_auto_update else []}
    return {name: values for name, values in given.items() if values}


def option_words(name: str, values: list[str]) -> list[str]:
    """An option as a command has it, once for each of its values."""
    return [w for v in values for w in ([name] if name == "--no-auto-update" else [f"{name}={v}"] if name == "--docker-arg" else [name, v])]


def service_args(args) -> list[str]:
    """The options of this run that aren't remembered, for the service to run with."""
    home = Path(args.home).expanduser().resolve()
    out = [] if home == Path("~/.bouldermesh-worker").expanduser().resolve() else ["--home", str(home)]
    return out + [w for name, values in service_options(args).items() for w in option_words(name, values)]


def service_unit(server: str, argv: list[str], env: dict) -> str:
    """The text of this user's service that runs argv (Python, this script's copy, and service_args()) with env (what
    of --check's environment CARRIED names), whenever this user's services run: from login, or with lingering, from
    the computer's start."""
    return f"""# Written by bouldermesh_worker.py --check. systemctl --user disable --now {UNIT} stops it for good.
[Unit]
Description=BoulderMesh: work for {server.replace('%', '%%')}

[Service]
ExecStart={' '.join(unit_word(a) for a in argv)}
""" + "".join(f"Environment={unit_word(f'{k}={v}', dollars=False)}\n" for k, v in sorted(env.items())) + """Restart=always
RestartSec=60
# 3: the server won't take this script, as too old, and it couldn't update itself: starting again won't help
RestartPreventExitStatus=3
# a job's container is ended by the script when it stops, which takes a few seconds
TimeoutStopSec=60

[Install]
WantedBy=default.target
"""


def same_unit(path: Path, text: str) -> bool:
    """Whether the service at path is the one text describes: the same but for its PATH, which is whatever shell ran
    --check last (the commands it finds are the system's either way)."""
    def norm(t: str) -> list[str]:
        return [l for l in t.splitlines() if not re.match(r'Environment="?PATH=', l)]
    try:
        return norm(path.read_text()) == norm(text)
    except OSError:
        return False


def changed_options(words: list[str], args, read=str, write=str) -> tuple[list[str], list[str]]:
    """A service's options (words, which read() and write() take from and to how its file has them) with those this run
    was given in place of its own, and what that changes, to say. Those this run wasn't given stay."""
    said = []
    for name, new in service_options(args).items():
        old, rest, left = [], [], iter(words)
        for w in left:
            plain = read(w)
            if plain == name:
                old.append("" if name == "--no-auto-update" else read(next(left, "")))
            elif plain.startswith(name + "="):
                old.append(plain[len(name) + 1:])
            else:
                rest.append(w)
        if (old or ([str(NICE)] if name == "--nice" else [])) != new:
            words = rest + [write(w) for w in option_words(name, new)]
            said.append(" ".join(option_words(name, new)) + f" ({'now ' + ' '.join(option_words(name, old)) if old else 'not there now'})")
    return words, said


def changed_unit(text: str, args, env: dict, script: str, over: str = "") -> tuple[str, list[str]] | None:
    """A systemd service's file (text) with the options and variables (env) this run was given in place of its own, and
    what that changes, to say (variables by name alone, as one may hold a password). Every other line and word stays as
    it is, since someone may have changed them by hand. None if it can't tell that this would do: the file doesn't plainly
    run script, or over, the drop-ins read after it (systemctl --user edit), sets the same."""
    lines = text.split("\n")
    runs, sets = ({i: line.partition("=")[2] for i, line in enumerate(lines) if re.match(rf"\s*{key}\s*=", line)}
                  for key in ("ExecStart", "Environment"))
    # (left over by WORD: a quote that isn't closed, or the backslash of a line that carries on in the next)
    if len(runs) != 1 or any(WORD.sub("", value).strip() for value in [*runs.values(), *sets.values()]) or re.search(r"(?m)^\s*ExecStart\s*=", over):
        return None
    (run, command), = runs.items()
    words = WORD.findall(command)
    if script not in map(read_word, words):
        return None
    own = [read_word(w) for w in words].index(script) + 1
    options, said = changed_options(words[own:], args, read_word, unit_word)
    if said:
        lines[run] = "ExecStart=" + " ".join(words[:own] + options)
    sets, added = {i: WORD.findall(value) for i, value in sets.items()}, []
    for k, v in sorted(env.items()):
        at = [(i, j) for i, there in sets.items() for j, w in enumerate(there) if read_word(w, dollars=False).startswith(k + "=")]
        if at and read_word(sets[at[-1][0]][at[-1][1]], dollars=False) == f"{k}={v}":     # the last one counts
            continue
        if k + "=" in over:
            return None
        word = unit_word(f"{k}={v}", dollars=False)
        for i, j in at:
            sets[i][j] = word
            lines[i] = "Environment=" + " ".join(sets[i])
        added += [] if at else [f"Environment={word}"]
        said.append(f"{k} ({'another value there now' if at else 'not there now'})")
    lines[run + 1:run + 1] = added
    return "\n".join(lines), said


def service_running(unit: str = UNIT, wait: float = 8.0, look=None) -> bool:
    """Whether this user's service is still running wait seconds after it started, never having stopped: a start that
    fails, as without Docker, ends within a second or two, and waits RestartSec before trying again."""
    def props() -> dict:
        r = quiet(["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "SubState", "-p", "NRestarts"])
        return dict(line.partition("=")[::2] for line in (r.stdout if r else "").splitlines())
    look = look or props
    end = time.time() + wait
    while True:
        p = look()
        if p.get("ActiveState") != "active" or p.get("SubState") != "running" or p.get("NRestarts", "0") != "0":
            return False
        if time.time() >= end:
            return True
        time.sleep(0.5)


def run_code(cmd: list[str]) -> int:
    """Run a command, what it says shown, and return its exit status (127 if it couldn't be run)."""
    try:
        return subprocess.run(cmd).returncode
    except OSError:
        return 127


def short(path: Path) -> str:
    """A path to show, with ~ for the home folder."""
    return "~" + str(path)[len(str(Path.home())):] if path.is_relative_to(Path.home()) else str(path)


def install_service(args, st: dict, ask=input, run=None, say=print, unit_dir: Path | None = None,
                    running=service_running) -> bool:
    """Asks whether to start by itself whenever the computer starts, and if so, copies this script into its settings'
    folder (where it can update itself), writes this user's systemd service to run that, starts it, and lets this
    user's services run with no one logged in (loginctl enable-linger, which may ask for a password). Whether it's
    running."""
    run = run or run_code
    if st.get("launchd"):
        return install_agent(args, st, ask, run, say, unit_dir, running)
    home, me = Path(args.home).expanduser().resolve(), Path(__file__).resolve()
    copy = home / "bouldermesh_worker.py"
    unit = (unit_dir or Path("~/.config/systemd/user").expanduser()) / f"{UNIT}.service"
    text = service_unit(args.server, [sys.executable or "/usr/bin/python3", str(copy)] + service_args(args),
                        {k: v for k, v in os.environ.items() if CARRIED.fullmatch(k)})
    if same_unit(unit, text):       # Y would write what's there: nothing to ask
        enabled = st.get("user_unit") == "enabled"
        say(f"\nIts service is installed already ({short(unit)}), as this would install it"
            + ("." if enabled else f", but not enabled, so it doesn't start by itself: systemctl --user enable --now {UNIT}"))
        return enabled and running()
    say(f"\nIt can start by itself from now on, whenever this computer starts, as a service of your own ({short(unit)}), "
        f"running {'this script' if copy == me else 'a copy of this script, ' + short(copy)}, which updates itself.")
    if ask("Start it by itself? [Y/n] ").strip().lower() not in ("", "y", "yes"):
        say(f"Then run it with python3 {Path(sys.argv[0]).name} (and --check asks this again).")
        return False
    if copy != me:
        shutil.copy2(me, copy)
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(text)
    say(f"Wrote {short(unit)}" + (f", and copied this script to {short(copy)}, the one that runs from now on" if copy != me else ""))
    save_conf(home, {**load_conf(home), "service": UNIT})      # first, as one whose start fails may be enabled all the same
    for cmd in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", UNIT]):
        say("    " + " ".join(cmd))
        code = run(cmd)
        if code:
            say(f"That failed (exit status {code}).")
            return False
    if not st["linger"]:
        say("So that it runs with no one logged in, and starts with the computer (this may ask for your password):\n"
            "    loginctl enable-linger")
        if run(["loginctl", "enable-linger"]):
            say(f"That failed, so it runs only while you're logged in, until: sudo loginctl enable-linger {st['user']}")
    if not running():
        r = quiet(["journalctl", "--user", "-u", UNIT, "-n", "15", "--no-pager", "-o", "cat"])
        said = r.stdout.rstrip() if r and r.stdout.strip() else f"(systemctl --user status {UNIT} says why)"
        say(f"\nBut it stopped, saying:\n{said}\nIt tries again every minute; journalctl --user -u {UNIT} -f shows how it goes.")
        return False
    say(f"\nIt's running, and starts by itself from now on: journalctl --user -u {UNIT} -f shows what it's doing, and "
        f"systemctl --user disable --now {UNIT} stops it for good.")
    return True


# -- the same on a Mac: a launchd agent of this user's own, which runs from when they log in ----------------------------
AGENT = "org.bouldermesh.worker"                    # its label, and its file's name in ~/Library/LaunchAgents
AGENT_LOG = "~/Library/Logs/bouldermesh-worker.log"     # what it says, where Console.app finds it too
AGENT_LOG_MOST = 20 * 2**20     # bytes: past this, the log starts again, the one before kept as .old


def agent_target() -> str:
    return f"gui/{os.getuid()}/{AGENT}"


def agent_props(out: str | None = None) -> dict:
    """launchctl print's view of this user's agent, as systemctl show's names have it (ActiveState, SubState and
    NRestarts), for service_running(); {} if it isn't loaded. From out, launchctl print's output, if given."""
    if out is None:
        r = quiet(["launchctl", "print", agent_target()])
        if not r or r.returncode:
            return {}
        out = r.stdout
    state = re.search(r"^\s*state = (\S+)", out, re.M)
    runs = re.search(r"^\s*runs = (\d+)", out, re.M)
    ended = re.search(r"^\s*last exit code = (-?\d+)", out, re.M)
    running = bool(state and state[1] == "running")
    # "spawn scheduled", or ended other than as asked to: launchd starts it again within a minute (agent_plist())
    waiting = not running and bool(state and state[1] == "spawn" or ended and ended[1] != "0")
    return {"ActiveState": "active" if running else "activating" if waiting else "inactive", "SubState": state[1] if state else "",
            "NRestarts": str(max(0, int(runs[1]) - 1)) if runs else "0"}


def agent_plist(argv: list[str], env: dict, log_path: str) -> bytes:
    """This user's launchd agent that runs argv with env, from when they log in, and again a minute after it ends
    other than as asked to (an exit status of 0: Ctrl-C, or launchctl's stopping it), with what it says in log_path."""
    import plistlib
    return plistlib.dumps({"Label": AGENT, "ProgramArguments": argv, "EnvironmentVariables": dict(sorted(env.items())),
                           "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 60,
                           "ExitTimeOut": 60, "ProcessType": "Background",
                           "StandardOutPath": log_path, "StandardErrorPath": log_path})


def same_agent(path: Path, data: bytes) -> bool:
    """Whether the agent at path is the one data describes, but for its PATH (as same_unit())."""
    import plistlib
    try:
        a, b = plistlib.loads(path.read_bytes()), plistlib.loads(data)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False
    for p in (a, b):
        p.get("EnvironmentVariables", {}).pop("PATH", None)
    return a == b


def install_agent(args, st: dict, ask, run, say, agent_dir: Path | None, running) -> bool:
    """install_service() on a Mac: asks, copies this script into its settings' folder, writes this user's launchd
    agent to run that, and loads it, which starts it. Whether it's running."""
    home, me = Path(args.home).expanduser().resolve(), Path(__file__).resolve()
    copy = home / "bouldermesh_worker.py"
    path = (agent_dir or Path("~/Library/LaunchAgents").expanduser()) / f"{AGENT}.plist"
    log_path = Path(AGENT_LOG).expanduser()
    if running is service_running:
        running = lambda: service_running(look=agent_props)    # noqa: E731
    data = agent_plist([sys.executable or "/usr/bin/python3", str(copy)] + service_args(args),
                       {k: v for k, v in os.environ.items() if CARRIED.fullmatch(k)}, str(log_path))
    stop = f"launchctl bootout {agent_target()} stops it, and deleting {short(path)} as well stops it for good."
    if same_agent(path, data) and st.get("agent"):
        say(f"\nIts agent is installed and loaded already ({short(path)}), as this would install it.")
        return running()
    say(f"\nIt can start by itself from now on, whenever you log in to this Mac, as an agent of your own ({short(path)}), "
        f"running {'this script' if copy == me else 'a copy of this script, ' + short(copy)}, which updates itself.")
    if ask("Start it by itself? [Y/n] ").strip().lower() not in ("", "y", "yes"):
        say(f"Then run it with python3 {Path(sys.argv[0]).name} (and --check asks this again).")
        return False
    if copy != me:
        shutil.copy2(me, copy)
    path.parent.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    say(f"Wrote {short(path)}" + (f", and copied this script to {short(copy)}, the one that runs from now on" if copy != me else ""))
    save_conf(home, {**load_conf(home), "service": UNIT})      # first, as one that can't be loaded now is at the next login
    if st.get("agent"):     # loaded as it was before: unloaded first, as bootstrap won't load it twice
        run(["launchctl", "bootout", agent_target()])
    for cmd in (["launchctl", "enable", agent_target()], ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)]):
        say("    " + " ".join(cmd))
        code = run(cmd)
        if code:
            say(f"That failed (exit status {code}).")
            return False
    if not running():
        try:
            said = "\n".join(log_path.read_text(errors="replace").splitlines()[-15:]) or "(nothing)"
        except OSError:
            said = f"(launchctl print {agent_target()} says why)"
        say(f"\nBut it stopped, saying:\n{said}\nIt tries again every minute; tail -f {AGENT_LOG} shows how it goes.")
        return False
    say(f"\nIt's running, and starts by itself whenever you log in: tail -f {AGENT_LOG} shows what it's doing. {stop}")
    return True


def changed_agent(data: bytes, args, env: dict, script: str) -> tuple[bytes, list[str]] | None:
    """changed_unit() for a Mac's agent (data, its file)."""
    import plistlib
    from xml.parsers.expat import ExpatError
    try:
        p = plistlib.loads(data)
    except (ValueError, ExpatError):
        return None
    argv = p.get("ProgramArguments") or [] if isinstance(p, dict) else []
    if script not in argv:
        return None
    own = argv.index(script) + 1
    options, said = changed_options(argv[own:], args)
    p["ProgramArguments"], has = argv[:own] + options, p.setdefault("EnvironmentVariables", {})
    for k, v in sorted(env.items()):
        if has.get(k) != v:
            said.append(f"{k} ({'another value there now' if k in has else 'not there now'})")
            has[k] = v
    return plistlib.dumps(p, sort_keys=False), said


def update_service(args, st: dict, ask=None, run=run_code, say=print, unit_dir: Path | None = None) -> None:
    """Where it starts by itself already, puts what this run was given that only the service's own file holds
    (service_options(), and the variables CARRIED names) in that file, which starting it again then takes up: says how
    the file differs from this run, and changes it if the answer is yes, or with no one to ask (ask None), leaves it. A
    Mac's agent is loaded again too, as launchctl kickstart keeps to the file as it was loaded. It also remembers
    there's a service, which a script before 65 didn't when starting it failed."""
    mac, home = bool(st.get("launchd")), Path(args.home).expanduser().resolve()
    path = (unit_dir or Path("~/Library/LaunchAgents" if mac else "~/.config/systemd/user").expanduser()) / (f"{AGENT}.plist" if mac else f"{UNIT}.service")
    script = str(home / "bouldermesh_worker.py")
    env = {k: v for k, v in os.environ.items() if CARRIED.fullmatch(k) and k not in ("PATH", "BOULDERMESH_WORKER_HOME")}
    try:
        found = changed_agent(path.read_bytes(), args, env, script) if mac else changed_unit(
            path.read_text(), args, env, script, "\n".join(f.read_text() for f in path.with_name(path.name + ".d").glob("*.conf")))
    except (OSError, ValueError):
        found = None
    if not found:       # changed by hand past telling, or another settings folder's
        given = [w for name, values in service_options(args).items() for w in option_words(name, values)] + sorted(env)
        if given:
            say(f"\nIts service's file ({short(path)}) is left as it is, as it was changed by hand in a way this script can't "
                f"follow, or is for other settings than {short(home)}'s: if it should run with {' '.join(given)}, put that there yourself.")
        return
    if load_conf(home).get("service") != UNIT:
        save_conf(home, {**load_conf(home), "service": UNIT})
    new, said = found
    if not said:
        return
    say(f"\nIts service takes these from its own file ({short(path)}), which has them otherwise than this run:\n" + "\n".join(f"    {s}" for s in said))
    if not ask:
        say("They're left as they are there: run --check at a terminal to change them.")
        return
    if ask("Change them there, and nothing else" + (", and start it again (a climb it's on goes back to the server)" if mac else "")
           + "? [Y/n] ").strip().lower() not in ("", "y", "yes"):
        say("Then the service keeps its own.")
        return
    (path.write_bytes if mac else path.write_text)(new)
    say(f"Changed them in {short(path)}.")
    if mac:
        run(["launchctl", "bootout", agent_target()])
    cmd = ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)] if mac else ["systemctl", "--user", "daemon-reload"]
    say("    " + " ".join(cmd))
    if code := run(cmd):
        say(f"That failed (exit status {code}).")


def as_agent() -> bool:
    """Whether this run is the launchd agent's, which launchd says by its label."""
    return os.environ.get("XPC_SERVICE_NAME") == AGENT


def trim_agent_log() -> None:
    """Start the agent's log again once it's past AGENT_LOG_MOST, keeping the one before as .old. launchd appends to
    it, so cutting it to nothing is enough for what's written next to go at its start."""
    path = Path(AGENT_LOG).expanduser()
    try:
        if path.stat().st_size > AGENT_LOG_MOST:
            shutil.copyfile(path, path.with_name(path.name + ".old"))
            os.truncate(path, 0)
    except OSError:
        pass


# -- updating itself ------------------------------------------------------------------------------------------------
auto_update = True          # --no-auto-update turns it off


def tracked_by_git(me: Path) -> bool:
    """Whether this file is the one a git checkout of BoulderMesh has (a developer's, which git pull updates): one git
    tracks there. A copy downloaded into another repository's folder isn't; without git to ask, the repository's layout
    says (worker/ in a checkout)."""
    if not any((d / ".git").exists() for d in me.parents):
        return False
    try:
        return subprocess.run(["git", "-C", str(me.parent), "ls-files", "--error-unmatch", me.name],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return me.parent.name == "worker" and (me.parent.parent / ".git").exists()


def update_blocked(server: str) -> str | None:
    """Why this script can't update itself from the server, or None if it can: only when allowed, over HTTPS (or to
    this machine), where it may replace its own file, and not in a git checkout (as a developer's), which git updates."""
    from urllib.parse import urlparse
    u = urlparse(server)
    me = Path(__file__).resolve()
    if not auto_update:
        return "--no-auto-update"
    if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1", "::1"):
        return "only over HTTPS"
    if tracked_by_git(me):
        return "it's in a git checkout, which git pull updates"
    if not (os.access(me, os.W_OK) and os.access(me.parent, os.W_OK)):
        return f"it can't replace {me}"
    return None


def update_itself(server: str, info: dict | None, keep: Path) -> bool:
    """Replace this script with the newer one the server says it serves (info: {version, sha256}), checked against
    those, and run that in its place with the same arguments: at a moment when nothing's in progress, as only asking
    for work brings it. Returns False, having said why, if it didn't (so the caller carries on as it is); otherwise it
    doesn't return. The one before is kept in keep/previous.py."""
    import hashlib
    try:
        version, sha = int((info or {}).get("version") or 0), str((info or {}).get("sha256") or "")
        blocked = update_blocked(server)
        if blocked or version <= VERSION:
            log(f"the server has a newer script (version {version}), but this one can't update itself ({blocked or 'not newer'}): "
                f"download it again with curl -O {server.rstrip('/')}{SCRIPT_PATH}")
            return False
        req = urllib.request.Request(server.rstrip("/") + SCRIPT_PATH, headers={"User-Agent": f"{AGENT}/{VERSION}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read(2**21 + 1)
        found = re.search(rb"^VERSION = (\d+)\b", data, re.M)
        if len(data) > 2**21 or hashlib.sha256(data).hexdigest() != sha or not found or int(found[1]) != version:
            log(f"the newer script from {server} wasn't what the server said it would be: carrying on with this one")
            return False
        compile(data, SCRIPT_PATH, "exec")
        me = Path(__file__).resolve()
        keep.mkdir(parents=True, exist_ok=True)
        shutil.copy2(me, keep / "previous.py")
        tmp = me.with_name(me.name + ".new")
        tmp.write_bytes(data)
        os.chmod(tmp, os.stat(me).st_mode & 0o7777)
        os.replace(tmp, me)
    except Exception as e:      # whatever went wrong, the script as it is still runs
        log(f"couldn't update itself ({type(e).__name__}: {e}): carrying on with this one")
        return False
    log(f"updated itself from version {VERSION} to {version}, as {server} said to (the one before is in {keep / 'previous.py'}); "
        "starting it")
    argv = [sys.executable, str(me)] + [a for a in sys.argv[1:] if a != "--register"]     # registered: its token is remembered
    sys.stdout.flush()
    if os.name == "nt":     # Windows has no exec: run it, and end with it
        raise SystemExit(subprocess.call(argv))
    os.execv(sys.executable, argv)
    return True


def turned_away(server: str, e: urllib.error.HTTPError, keep: Path | None = None) -> SystemExit:
    """Says the server won't take this script, as too old (426), and what to do, rather than a traceback; returns the
    exit to raise. With keep (its folder), it first updates itself, if the server said how and it can (update_itself()),
    and then doesn't return. (A token it won't take is forgotten, and another registered: Worker.renew().)"""
    if keep and (getattr(e, "answer", None) or {}).get("update"):
        update_itself(server, e.answer["update"], keep)
    log(f"{server} says this script is too old. Download it again: curl -O {server}{SCRIPT_PATH}")
    return SystemExit(TURNED_AWAY)


class Server:
    def __init__(self, url: str, token: str):
        self.url, self.token = url.rstrip("/"), token

    def call(self, path: str, body: dict | bytes | None = None, raw: bool = False, tries: int = 8,
             patience: float | None = None):
        """JSON from the server (or bytes, if raw), trying again after a dropped connection or its being away. An HTTP
        error's JSON is raised as HTTPError with .answer set; Gone for a job the server no longer has.

        Args:
            tries: how many times to try, 30 s more apart each time (at most 120 s).
            patience: instead, try for up to this many seconds, backing off from 5 s to AWAY_EVERY apart, as through a
                restart of the server.
        """
        data, kind = (body, "application/octet-stream") if isinstance(body, bytes) else \
            (json.dumps(body).encode() if body is not None else None, "application/json")
        began, attempt = time.time(), 0

        def again(why: str | None = None) -> bool:     # whether to try again, after waiting a while
            wait = min(5 * 2 ** attempt, AWAY_EVERY) if patience is not None else min(30 * (attempt + 1), 120)
            if (time.time() - began + wait > patience) if patience is not None else attempt >= tries - 1:
                return False
            if why and (patience is None or attempt % 10 == 0):
                log(f"can't reach {self.url} ({why}); trying again")
            time.sleep(wait)
            return True

        while True:
            req = urllib.request.Request(self.url + path, data=data, method="POST" if data is not None else "GET",
                                         headers={"Authorization": f"Bearer {self.token}", "Content-Type": kind,
                                                  "User-Agent": f"bouldermesh-worker/{VERSION}"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    out = r.read()
                    return out if raw else json.loads(out or b"{}")
            except http.client.IncompleteRead as e:     # cut short: what came, for a caller that carries on from it
                if raw and e.partial:
                    return e.partial
                if not again(f"cut short after {len(e.partial or b'')} bytes"):
                    raise ConnectionError(f"the server's answer was cut short: {e!r}") from None
                attempt += 1
            except urllib.error.HTTPError as e:
                try:
                    e.answer = json.loads(e.read() or b"{}")
                except ValueError:
                    e.answer = {}
                if e.code == 409 and e.answer.get("gone"):
                    raise Gone(e.answer.get("error")) from None
                if e.code in AWAY_CODES and again():
                    attempt += 1
                    continue
                raise
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                if not again(str(e) or repr(e)):
                    raise
                attempt += 1


def register(server: str, name: str | None, patient: bool = False) -> tuple[str, str]:
    """Make a token, register it with the server under name (asked for, if not given and there's someone to ask), and
    return it and the name given. Exits saying why if the server won't have it; or, if patient, waits half an hour and
    tries again while the server is out of reach or has too many registrations (429, 503)."""
    if name is None and os.isatty(0):
        name = input("Your name or a nickname, shown to whoever runs the server and on its public leaderboard "
                     "(optional; Enter to leave it out): ")
    name = (name or "").strip()
    token = "bmw_" + secrets.token_urlsafe(32)
    while True:
        try:
            r = Server(server, token).call("/worker/api/register", {"name": name, "version": VERSION,
                                                                     "client": f"script {VERSION} on {socket.gethostname()}"}, tries=1)
            break
        except urllib.error.HTTPError as e:
            if not (patient and e.code in (429, 503)):
                raise SystemExit(f"the server wouldn't register this machine: {e.answer.get('error') or e}") from None
            log(f"the server won't register a new token now ({e.answer.get('error') or e}): trying again in 30 min")
        except (urllib.error.URLError, OSError) as e:
            if not patient:
                raise SystemExit(f"can't reach {server}: {e}") from None
            log(f"can't reach {server} to register a new token ({e}): trying again in 30 min")
        time.sleep(1800)
    log(f"registered with {server} as {r.get('name')!r}: it gives this machine climbs once whoever runs it approves it"
        + (" (meanwhile it may give it some, whose meshes wait for that approval)" if r.get("may_work") else ""))
    return token, name


def native_default(conf: dict, native: str | None, token: str | None, kind: str | None = None) -> bool:
    """Whether a machine that wasn't told how to run jobs runs them without Docker (as --native): an Apple Silicon Mac
    set up anew, where Docker gives jobs no GPU. Not one with a token already (remembered, or given), which has run
    with Docker: that isn't changed under its owner."""
    return (native is None and conf.get("native") is None and not conf.get("token") and not token
            and (kind or native_platform()) == "macos-arm64")


def load_conf(home) -> dict:
    try:
        return json.loads((Path(home).expanduser() / "config.json").read_text())
    except (FileNotFoundError, ValueError):
        return {}


def save_conf(home, conf: dict) -> None:
    path = Path(home).expanduser() / "config.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(conf))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def forget_token(home) -> bool:
    """Delete the remembered token; whether there was one."""
    conf = load_conf(home)
    had = conf.pop("token", None) is not None
    save_conf(home, conf)
    return had


def awake_clock() -> float:
    """Seconds this machine has been awake since some point, not counting time asleep: macOS's uptime clock (its
    monotonic one counts sleep), Linux's monotonic one."""
    if sys.platform == "darwin" and hasattr(time, "CLOCK_UPTIME_RAW"):
        return time.clock_gettime(time.CLOCK_UPTIME_RAW)
    return time.monotonic()


class SleepWatch:
    """Whether this machine slept lately, told by its wall clock running on past awake_clock(). A Mac asleep wakes for
    under a minute every 15 or so, its network up: taytay (a MacBook) took 16 climbers' bodies in those minutes overnight
    and slept again, and each was lost once the server hadn't heard from it for 15 min (Dec 11-13, 2026)."""

    def __init__(self, wall=time.time, awake=awake_clock):
        self.wall, self.awake = wall, awake
        self.gap = wall() - awake()
        self.woke: float | None = None      # awake() as it last woke

    def slept(self) -> float:
        """Seconds it slept since last asked, or 0, noting when it woke."""
        gap = self.wall() - self.awake()
        slept, self.gap = gap - self.gap, gap
        if slept < SLEPT_LEAST:
            return 0.0
        self.woke = self.awake()
        return slept

    def settling(self) -> float:
        """Seconds still to wait before asking for work: until it's been awake AWAKE_FIRST since it last woke."""
        return 0.0 if self.woke is None else max(0.0, AWAKE_FIRST - (self.awake() - self.woke))


def keep_awake() -> subprocess.Popen | None:
    """While a job runs on a Mac: kept from sleeping on mains power (caffeinate -s holds only then; on battery it sleeps
    as it would), ending with this script if it dies. None elsewhere."""
    if sys.platform != "darwin" or not shutil.which("caffeinate"):
        return None
    try:
        return subprocess.Popen(["caffeinate", "-s", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


class Worker:
    def __init__(self, args):
        self.args = args
        self.home = Path(args.data or args.home).expanduser().resolve()    # jobs/, and data/: the models jobs download
        self.settings = Path(args.home).expanduser().resolve()              # config.json, and pulled.json
        self.link = self.load_link()    # how fast its link to the server has been (note_rate())
        self.server = Server(args.server, args.token)
        self.in_image = getattr(args, "in_image", None)
        # --native: jobs run here without Docker, from the tools under self.tools_root; no NVIDIA GPU is given them
        self.native = native_platform() if getattr(args, "native", None) is not None else None
        self.tools_root = Path(args.native or self.settings / "tools").expanduser().resolve() if self.native else None
        self.tools = tools_here(self.tools_root, self.native) if self.native else {}
        self.total_gb: float | None = None      # a Mac's memory in all, once asked (tasks_now())
        self.unfetched: tuple[int, float] | None = None     # the tools' version it couldn't fetch, and when (TOOLS_RETRY)
        # a Mac's jobs are fenced off from the account's files (fence_profile()), unless BOULDERMESH_SANDBOX=0 says not
        self.fence = bool(self.native) and sys.platform == "darwin" and os.path.exists(SANDBOX_EXEC) \
            and os.environ.get("BOULDERMESH_SANDBOX") != "0"
        # --in-image: the GPU's docker arguments go unused, but say whether jobs get it
        self.gpu = [] if self.native else (["--gpus", "all"] if args.gpu != "none" and driver_answers() else []) if self.in_image \
            else self.gpu_args(args.gpu)
        self.gpu_info = gpu_report()            # sent with every ask, the first before any job
        self.doing = {"what": "starting", "since": time.time()}     # for diagnostics
        self.diag_busy = False
        if self.gpu_info:
            log(f"GPU, as nvidia-smi has it: {gpu_summary(self.gpu_info)}")
        if self.gpu[:1] == ["--gpus"] and not self.in_image and cgroup_driver() == "systemd":
            log(f"WARNING: jobs get the GPU by --gpus: {GPUS_LOSS}. --setup switches CDI on in Docker (it restarts Docker)")
        first, card = (GpuWatch.sample(), GpuWatch.gpu_name()) if self.gpu else (None, None)
        given = tuple(t for t in TASKS if t in (args.tasks or "").split(","))
        # small_gpu: a GPU there is, too small for any job: what it is, for the server to say
        cap = GpuWatch.compute_capability() if self.gpu else None
        self.gpu, self.tasks, self.small_gpu, said = self.fit_gpu(self.gpu, args.gpu, card, first[2] if first else None, given, cap)
        if self.native:
            never = [t for t in given if t in NATIVE_NEVER]
            said += [f"without Docker it can't do {', '.join(never)} (they need an NVIDIA GPU, or tools not built for it): "
                     "not taking those"] if never else []
            self.tasks = tuple(t for t in given if t not in NATIVE_NEVER) if given else NATIVE_TASKS
        self.tasks = skipping(self.tasks, getattr(args, "skip_tasks", None))
        for line in said:
            log(line)
        self.gpu_said = f"{card or 'its GPU'}, {first[2] / 1024:.1f} GB" if self.gpu and first else None    # for --check
        self.meshes = "reconstruct" in self.tasks    # what it needs room and memory for: a climb's, or less
        self.container: str | None = None
        self.watch = GpuWatch(first) if self.gpu and first else None
        self.gpu_busy = False
        (self.home / "data").mkdir(parents=True, exist_ok=True)

    @staticmethod
    def gpu_args(choice: str) -> list[str]:
        if choice == "none":
            return []
        if choice == "cdi":
            return ["--device", CDI_DEVICE]
        if choice == "all":
            return ["--gpus", "all"]
        if driver_answers():     # auto: as a CDI device where Docker has that (GPUS_LOSS)
            return ["--device", CDI_DEVICE] if cdi_ready() else ["--gpus", "all"]
        return []

    @staticmethod
    def fit_gpu(gpu: list[str], choice: str, card: str | None, total: float | None, given: tuple[str, ...],
                cap: float | None = None) -> tuple[list[str], tuple[str, ...], str | None, list[str]]:
        """What this machine can do with its GPU, by the GPU's memory in all (total, MB; None if nvidia-smi didn't say)
        and its compute capability (cap; None: not known, so not held against it): the GPU's docker arguments (none:
        the CPU instead), the kinds of job it takes (given, by --tasks, or those its GPU could ever do), the small GPU
        it left out, if any, for the server to say, and what to log."""
        card = card or "its GPU"
        if gpu and total is None and choice == "auto":
            return [], given or CPU_TASKS, None, [f"{card}: nvidia-smi doesn't say how much memory it has, so no job can be "
                                                  "fitted to it: working without it, on the CPU (--gpu all uses it anyway)"]
        if gpu and total is not None and total < SMALL_GPU_MB:
            small = f"{card} ({total / 1024:.1f} GB)"
            return [], given or CPU_TASKS, small, [f"{small} has less memory than any job needs ({SMALL_GPU_MB / 1024:.1f} GB): "
                                                   "working without it, on the CPU"]
        if not gpu:
            return [], given or CPU_TASKS, None, []
        old = [t for t in TASKS if cap is not None and cap < GPU_LEAST_CAP.get(t, 0)]
        fits = tuple(t for t in TASKS if (total is None or total >= GPU_LEAST_MB[t]) and t not in old)
        short = [t for t in (given or TASKS) if t not in fits and t not in old]
        but = ": the server won't give it those" if given else ": not taking those"
        said = [f"{card} ({total / 1024:.1f} GB in all) can't hold "
                + ", ".join(f"{t} ({GPU_LEAST_MB[t] / 1024:.1f} GB)" for t in short) + but] if short else []
        dropped = [t for t in old if t in (given or TASKS)]     # the server doesn't know its age: never taken
        said += [f"{card} (compute capability {cap:g}) is too old for "
                 + ", ".join(f"{t} ({GPU_LEAST_CAP[t]:g} on)" for t in dropped) + ": not taking those"] if dropped else []
        return gpu, tuple(t for t in given if t not in old) if given else fits, None, said

    # -- others using this machine -----------------------------------------------------------------------------------
    def memory_short(self) -> tuple[str, list[str]] | None:
        """Where memory is short for a climb (--need-ram-gb, NEED_RAM_GB) but not for a light job (LIGHT_RAM_GB): why,
        and the kinds of job it takes meanwhile (LIGHT_TASKS of those it takes). None otherwise."""
        need = self.args.need_ram_gb if self.args.need_ram_gb is not None else NEED_RAM_GB
        free, light = mem_available_gb(), [t for t in self.tasks if t in LIGHT_TASKS]
        if not self.meshes or not need or free is None or free >= need or free < LIGHT_RAM_GB or not light:
            return None
        return f"{free:.0f} GB of memory free, and a climb may need {need:g} GB", light

    def held_back(self) -> str | None:
        """Why this machine shouldn't take any job now, or None: too little memory free even for a light one (or for a
        climb, where it takes no light ones: memory_short()), or others keeping its GPU busy (a median over BUSY_WINDOW,
        and once over, quiet again over QUIET_WINDOW, so as not to flip back and forth). The GPU memory a job needs, the
        server checks against what's free (gpu_free_mb)."""
        need = self.args.need_ram_gb if self.args.need_ram_gb is not None else NEED_RAM_GB if self.meshes else LIGHT_RAM_GB
        free = mem_available_gb()
        if need and free is not None and free < need and not self.memory_short():
            return f"{free:.0f} GB of memory free, and {'a climb' if self.meshes else 'a job'} may need {need:g} GB"
        if self.watch and self.watch.fault:
            return gpu_fault_why(self.watch.fault)
        limit = self.args.busy_gpu_util if self.args.busy_gpu_util is not None else BUSY_GPU_UTIL
        if self.watch and limit:
            window = QUIET_WINDOW if self.gpu_busy else BUSY_WINDOW
            recent = self.watch.others(window)
            if len(recent) >= 3:
                self.gpu_busy = statistics.median(recent) > limit
            elif not recent:    # nothing to go by (its own job's samples, or none read): not still held for an old verdict
                self.gpu_busy = False
            if self.gpu_busy:
                span = f"{window / 60:.0f} min" if window >= 60 else f"{window:.0f} s"
                return (f"others keep its GPU busy ({statistics.median(recent):.0f}% over the last {span}, over {limit:g}%)"
                        if recent else "others kept its GPU busy")
        return None

    # -- room on disk --------------------------------------------------------------------------------------------------
    def light_here(self) -> bool:
        """Whether the model that takes the photos' light out of textures has been downloaded: its UNet, most of it."""
        try:
            return any((self.home / "data" / "cache" / "models").joinpath(*LIGHT_MODEL).glob("*/unet/*.safetensors"))
        except OSError:
            return False

    def data_need(self) -> tuple[float, float]:
        """The room jobs need under --data (or --home), in GB, and how much of MODELS_GB's models is there already."""
        have = max(0.0, tree_size(self.home / "data" / "cache" / "models") / GB - (LIGHT_MODEL_GB if self.light_here() else 0.0))
        return (self.args.need_gb if self.args.need_gb is not None else CLIMBS_AHEAD * CLIMB_GB + max(0.0, MODELS_GB - have)
                if self.meshes else LIGHT_GB), have

    def light_short(self) -> str | None:
        """Why it doesn't take the photos' light out of textures for now, though its GPU could: that job's model isn't
        here, and there isn't room to download it beyond what data_room() keeps for the rest. None if it does, or
        never would. Downloaded into that room, it would leave too little for any other job."""
        if "delight" not in self.tasks or self.light_here():
            return None
        try:
            free, need = free_gb(self.home), self.data_need()[0]
        except OSError as e:
            return f"the room in {self.home} can't be told ({e})"
        if free >= need + LIGHT_MODEL_GB:
            return None
        return (f"{self.home} has {free:.1f} GB free, and its model needs {LIGHT_MODEL_GB:g} GB there beyond the "
                f"{need:.1f} GB kept for other jobs")

    def data_room(self) -> str | None:
        """Why there isn't room under --data (or --home) for CLIMBS_AHEAD climbs and the models still to download,
        or None if there is."""
        need, have = self.data_need()
        free = free_gb(self.home)
        if free >= need:
            return None
        why = (f"{self.home} has {free:.1f} GB free, and jobs need about {need:.1f} GB there" + (
            f" (room for {CLIMBS_AHEAD} climbs at {CLIMB_GB:g} GB" + (f", and {MODELS_GB - have:.1f} GB of models to download the "
                                                                      f"first time" if have < MODELS_GB else "") + ")" if self.meshes else ""))
        if not self.args.data:
            why += (". Give --data DIR to put jobs and models on a disk with more room (it's remembered; this script's settings "
                    "stay where they are)")
        return why

    def clear_left(self) -> None:
        """Delete jobs' folders that a run of this script left behind: each job's goes as the job ends (do()), so a
        run killed mid-job, or whose computer went off, left its job's for good, GBs of it. Those named as a job's
        that nothing has put a file in or taken one from for LEFT_DAYS, which no job lasts: another copy of this
        script given the same --data may have a job in a newer one."""
        cut = time.time() - LEFT_DAYS * 86400
        try:
            kids = [d for d in (self.home / "jobs").iterdir() if JOB_ID.fullmatch(d.name) and d.is_dir() and not d.is_symlink()]
        except OSError:
            return
        for d in kids:
            try:
                newest = max(p.lstat().st_mtime for p in (d, *d.iterdir()))
            except OSError:
                continue
            if newest < cut:
                size = tree_size(d)
                shutil.rmtree(d, ignore_errors=True)
                log(f"deleted job {d.name}'s folder ({size / GB:.1f} GB), left {(time.time() - newest) / 86400:.0f} days ago by a "
                    "run of this script that stopped before it could")

    def layers_here(self) -> dict[str, int]:
        """The layers ({digest: compressed bytes}) of the images this script pulled before that are still here, which
        Docker neither downloads nor unpacks again for another image that has them. Each image's are kept as it's
        pulled (LAYERS_FILE, beside pulled.json); for one pulled by a script that kept none, its registry is asked
        once, if it still has it. A name that's moved to newer builds (latest...) says nothing of what's here."""
        known, found, here = self.layers_kept(), False, {}
        try:
            pulled = json.loads((self.settings / "pulled.json").read_text())
        except (FileNotFoundError, ValueError):
            pulled = []
        for old in pulled if isinstance(pulled, list) else []:
            if not isinstance(old, str) or old.rsplit(":", 1)[-1].startswith("latest") or not have_image(old):
                continue
            if not isinstance(known.get(old), dict):
                layers = image_layers(old)
                if not layers:
                    continue
                known[old], found = layers, True
            here.update(known[old])
        if found:
            (self.settings / LAYERS_FILE).write_text(json.dumps(known))
        return here

    def layers_kept(self) -> dict[str, dict[str, int]]:
        try:
            kept = json.loads((self.settings / LAYERS_FILE).read_text())
        except (FileNotFoundError, ValueError):
            return {}
        return {k: v for k, v in kept.items() if isinstance(v, dict)} if isinstance(kept, dict) else {}

    def image_room(self, image: str) -> str | None:
        """Why Docker's storage hasn't room to pull image, or None if it has (or can't be checked). Only its layers
        that aren't here yet count (layers_here()), with IMAGE_LEAST_GB at the least: a deploy's image is the one before
        with a few MB of layers changed, of 6 GB, and asking room for it whole (24 GB) has a machine with less free than
        that give back every job from a deploy on, though the pull needs 2 MB."""
        layers = image_layers(image)
        self.layers_asked = (image, layers)     # kept once it's pulled (prune_pulled())
        size = sum(layers.values()) if layers else 0
        if size:
            here = self.layers_here()
            new = sum(n for digest, n in layers.items() if digest not in here)
            need = max(new * IMAGE_TIMES / GB, IMAGE_LEAST_GB)
            what = ("its layers, kept and unpacked" if new == size else
                    f"the {new / GB:.1f} GB of its layers that aren't here yet, of {size / GB:.1f}, kept and unpacked") \
                + (f", or {IMAGE_LEAST_GB:g} GB at the least" if need == IMAGE_LEAST_GB else "")
        else:
            need, what = IMAGE_GUESS_GB, "a guess, as the registry did not say its size"
        for where, free in docker_free():
            if free < need:
                vm = where.startswith(DESKTOP_DISK)
                return (f"Docker keeps images in {where}, which has {free:.1f} GB free, and {image} needs about {need:.1f} GB "
                        f"({what}). Make room "
                        "there (docker system df shows what takes it; docker image prune -a deletes every image that no "
                        "container uses, where plain docker image prune deletes only those with no name), or " + (
                            "give Docker Desktop a bigger disk (Settings, Resources, Disk usage limit), or free some on this "
                            "computer's own disk, which that grows into" if vm else
                            "move Docker's storage (data-root in /etc/docker/daemon.json)"))
        return None

    def prune_pulled(self, keep: str) -> None:
        """Delete the images this script pulled before, now that it has pulled keep, unless a container still uses one."""
        state = self.settings / "pulled.json"
        try:
            pulled = json.loads(state.read_text())
        except (FileNotFoundError, ValueError):
            pulled = []
        left = [keep]
        for old in pulled:
            if old != keep and subprocess.run(["docker", "image", "rm", old], capture_output=True).returncode:
                left.append(old)    # in use, or gone already: tried again next time
        state.write_text(json.dumps(left))
        asked = getattr(self, "layers_asked", None)     # what the registry said of keep, as its room was checked
        known = {**self.layers_kept(), **({keep: asked[1]} if asked and asked[0] == keep and asked[1] else {})}
        (self.settings / LAYERS_FILE).write_text(json.dumps({k: v for k, v in known.items() if k in left}))

    def tasks_now(self) -> tuple[str, ...]:
        """The kinds of job it takes now: without Docker, those the tools it has so far can do (native_tasks()); with
        it, all but taking the light out of textures while there's no room for that job's model (light_short())."""
        if not self.native:
            return tuple(t for t in self.tasks if t != "delight") if self.light_short() else self.tasks
        if self.total_gb is None:
            self.total_gb = mac_total_gb() or 0.0
        return native_tasks(self.tasks, max(self.tools, default=0), self.total_gb)

    def unfetched_now(self) -> dict:
        """{"unfetched": the version of the tools it couldn't fetch}, for TOOLS_RETRY after it tried: the server then
        gives it jobs the tools it has can do, rather than telling it to fetch again. After that, nothing: it's told
        to fetch once more."""
        if self.unfetched and time.time() - self.unfetched[1] >= TOOLS_RETRY:
            self.unfetched = None
        return {"unfetched": self.unfetched[0]} if self.unfetched else {}

    def client(self) -> dict:
        if self.in_image:
            runs = f"in {self.in_image}"
        elif self.native:
            runs = f"without Docker ({self.native}, tools {', '.join(f'v{v}' for v in sorted(self.tools)) or 'not fetched yet'})"
        else:
            docker = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True)
            if docker.returncode:
                raise SystemExit(f"can't use Docker: {(docker.stderr or docker.stdout).strip()[-300:]}")
            runs = f"docker {docker.stdout.strip()}"
        blocked = update_blocked(self.server.url)
        return {"version": VERSION, "client": f"{socket.gethostname()}: {runs}, script {VERSION}"
                + ("" if self.tasks_now() == TASKS else f"; takes {', '.join(self.tasks_now())} only")
                + (f"; won't update itself: {blocked.split(',')[0]}" if blocked else "")
                + ("" if getattr(self.args, "diagnostics", None) is not False else "; sends no diagnostics"),
                "gpu": bool(self.gpu), "cpus": self.args.cpus, "gpu_name": self.watch.name if self.watch else None, "gpu_small": self.small_gpu,
                "tasks": list(self.tasks_now()), "gpu_info": self.gpu_info, **({"in_image": self.in_image} if self.in_image else {}),
                **({"native": self.native_now()} if self.native else {})}

    def native_now(self) -> dict:
        """What it tells the server of running without Docker: its platform, the tools here, and any it couldn't fetch
        (unfetched_now()). Asked afresh each time it asks for work: until script 60, the "unfetched" it was started
        with or last fetched under was told for good, so a Mac never tried again (Dec 9, 2026)."""
        return {"platform": self.native, "tools": sorted(self.tools), **self.unfetched_now()}

    # -- one job --------------------------------------------------------------------------------------------------------
    def give_back(self, api: str, why: BaseException, tries: int = 8) -> BaseException:
        """Give a job back to the server for another machine, saying why in the words this script logs (the error
        that stopped it here, which is returned, to raise), for whoever runs the server to see without this machine's
        log: one that gives back job after job is rested there, and they're told. A stop by its owner or its service
        (KeyboardInterrupt) says only that, and isn't counted against this machine."""
        stopped = isinstance(why, KeyboardInterrupt)
        said = "its script was stopped" if stopped else str(why) if isinstance(why, (NotHere, SystemExit)) else f"{type(why).__name__}: {why}"
        self.server.call(f"{api}/done", {"status": "released", "why": " ".join(said.split())[:WHY_MAX],
                                         **({"stopped": True} if stopped else {})}, tries=tries)
        return why

    def do(self, job: dict) -> None:
        jid, image, task = str(job.get("id") or ""), str(job.get("image") or ""), str(job.get("task") or "reconstruct")
        if not JOB_ID.fullmatch(jid) or not IMAGE.fullmatch(image) or task not in TASKS:
            raise RuntimeError(f"the server sent a job this script can't run: {job}")
        api = f"/worker/api/jobs/{jid}"
        if task not in self.tasks:      # a server too old to know what it takes
            raise self.give_back(api, NotHere(f"the server sent a job of a kind this machine doesn't take ({task}; it takes "
                                              f"{', '.join(self.tasks)})"))
        short = getattr(self, "short", None)
        if short and task not in short[1]:      # a server too old to know it's short of memory for a climb
            raise self.give_back(api, NotHere(f"the server sent a {task} job, and only {', '.join(short[1])} fit now: {short[0]}"))
        if self.in_image and image != self.in_image:    # a server too old to know (pullwork.Board.work())
            raise self.give_back(api, NotHere(f"the job is for {image}, and this machine runs only in {self.in_image}"))
        here = bool(self.in_image or self.native)      # run as a process of this script's, not in a container
        if self.args.image_prefix and not self.native and not image.startswith(self.args.image_prefix):
            raise self.give_back(api, SystemExit(f"the server asked for {image}, and this machine only runs images starting "
                                                 f"{self.args.image_prefix}"))
        nat = job.get("native") if isinstance(job.get("native"), dict) else {}
        tools = self.tools.get(nat.get("tools")) if self.native else None
        if self.native and not tools:      # a server too old to know it runs without Docker, or tools gone since it asked
            raise self.give_back(api, NotHere(f"the job needs version {nat.get('tools')} of the tools jobs run with, which "
                                              f"isn't in {self.tools_root}"))
        short = self.data_room() or (self.image_room(image) if not here and not have_image(image) else None)
        if short:
            raise self.give_back(api, SystemExit(f"not enough room for the job, so it's given back: {short}"))
        work = self.home / "jobs" / jid
        shutil.rmtree(work, ignore_errors=True)
        (work / "job").mkdir(parents=True)
        try:
            self.doing = {"what": f"fetching job {jid}'s photos", "since": time.time()}
            self.fetch(api, int(job["size"]), work / "input.tar")
            extract(work / "input.tar", work / "job")
            (work / "input.tar").unlink()
            if self.link:   # for a reconstruction handed back to weigh sending what it's done (checkpoint.py)
                (work / "job" / LINK_FILE).write_text(json.dumps(self.link))
            if job.get("models"):
                self.fetch_models(api, job["models"])
            app = self.fetch_code(nat.get("code")) if self.native else APP if self.in_image else "/app"
            if not here and not have_image(image):
                self.doing = {"what": f"pulling {image} for job {jid}", "since": time.time()}
                code, last = self.stream(api, ["docker", "pull", "-q", image], f"remote: pulling {image}")
                if code:
                    raise NotHere(f"couldn't pull {image}: {last}")
                self.prune_pulled(image)
            lock = self.home / GPU_LOCK     # shared by the workers on this machine whose --data is the same
            if self.gpu:
                lock.touch()
            # with --native, the tools' own Python, and a limit on cores the jobs' code keeps to itself (cores.py)
            env = {**os.environ, "DATA_DIR": str(self.home / "data"), **({"GPU_LOCK": str(lock)} if self.gpu else {})}
            if self.native:     # and a home and temporary folder of its own, as a container's are: nothing of the account's
                env = {**tools_env(tools, env), **({"BOULDERMESH_CPUS": f"{self.args.cpus:g}"} if self.args.cpus else {}),
                       "HOME": str(self.home / "data" / "home"), "TMPDIR": str(work / "tmp"), "PYTHONNOUSERSITE": "1",
                       # what torch can't do on a Mac's GPU yet, it does on the CPU instead of stopping the job
                       "PYTORCH_ENABLE_MPS_FALLBACK": "1"}
                for k in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
                    env.pop(k, None)
                (self.home / "data" / "home").mkdir(exist_ok=True)
                (work / "tmp").mkdir()
            python = tools_python(tools) if self.native else "python3"
            if not python:
                raise NotHere(f"the tools in {tools} have no python3")
            job_args = [python, f"{app}/backend/remote_job.py",
                        str(work / "job") if here else "/job", *(["--task", task] if task != "reconstruct" else []),
                        *(["--internet"] if job.get("internet") else []), *(["--gpu"] if self.gpu else [])]
            if self.fence:
                job_args = fenced(job_args, read=[tools, app], write=[work, self.home / "data"])
            job_args = ["nice", "-n", str(NICE if self.args.nice is None else self.args.nice), *job_args]
            if here:   # run here (in this container of the image, or without one): as its own process group, to stop it whole
                if self.watch:
                    self.watch.job_start(None)
                self.doing = {"what": f"running job {jid} ({task})", "since": time.time()}
                code, last = self.stream(api, job_args, f"remote: running on {socket.gethostname()}, "
                                         + (f"without Docker ({self.native}, tools v{nat.get('tools')}"
                                            f"{', fenced off from the account' if self.fence else ''})" if self.native else "in its image")
                                         + (" with its GPU" if self.gpu else ""), env=env,
                                         # in its own folder: inside the fence, asking where it is (os.getcwd(), as
                                         # Python's imports can) fails in a folder it may not read, this script's
                                         cwd=work if self.native else None)
            else:
                code, last = self.in_docker(api, jid, image, lock, job_args)
            used = {"gpu": self.watch.job_end()} if self.watch else {}
            if code == DOCKER_FAILED and not here:     # Docker couldn't start it (a full disk, the daemon
                raise NotHere(f"Docker couldn't run it: {self.docker_said or last}")    # restarting): this machine's trouble
            if code and task == "abtest" and self.result_seen:     # its summary written: what failed after is no loss
                log(f"job {jid} exited with {code} after its result: sending what it made")
                code = 0
            kept, sent_back = work / "job" / "out" / "checkpoint.tar", False
            if code and task == "reconstruct" and kept.is_file() and ("needs_mem_gb=" in (last or "") or "needs_other_machine=" in (last or "")):
                try:    # handed back for a machine with more memory: what it had done, for that one to carry on from
                    log(f"job {jid} ran out of memory here: sending what it had done, for a machine with more to carry on from")
                    sent_back = True
                    self.send(api, kept)
                except urllib.error.HTTPError as e:     # (a server before 43's limit, say): it starts again there
                    log(f"couldn't send what it had done ({e}): the next machine starts again")
            # (not with a job handed back for another machine: what's sent then is what it had done, for that one)
            handed = re.search(r"needs_(gpu_mb|mem_gb|other_machine)=", last or "")
            kits = sorted((work / "job" / "failed").glob("*.tar")) if code and not sent_back and not handed else []
            if kits:    # what its failed tools were given (pipeline.failure_kit()), kept by the server to run again elsewhere
                try:
                    with tarfile.open(work / "failed.tar", "w") as tar:
                        for k in kits:
                            tar.add(k, arcname=k.name)
                    self.send(api, work / "failed.tar")
                except (OSError, tarfile.TarError, urllib.error.URLError) as e:
                    log(f"couldn't send what its failed tools were given ({e})")
            if code:
                self.server.call(f"{api}/done", {"status": "failed", "error": last or f"the job exited with {code}", **used},
                                 patience=AWAY_MAX)
                log(f"job {jid} failed, {getattr(self, 'what', task)}: {last}")
                self.outcome = "failed"
                return
            with tarfile.open(work / "output.tar", "w") as tar:
                for part in ("out", "masks") if task == "reconstruct" else ("out",):
                    if (work / "job" / part).is_dir():
                        tar.add(work / "job" / part, arcname=part)
            self.send(api, work / "output.tar")
            self.server.call(f"{api}/done", {"status": "ok", **used}, patience=AWAY_MAX)
            log(f"job {jid} done, {getattr(self, 'what', task)}")
            self.outcome = "done"
        except Gone as e:
            log(f"job {jid} is no longer wanted ({e}): leaving it")
            self.outcome = "gone"
        except (KeyboardInterrupt, NotHere, OSError, http.client.HTTPException) as e:     # this machine's trouble (or
            # its link's), not the job's: someone else's to do
            self.outcome = "given back"
            try:
                self.give_back(api, e, tries=1)
            except Exception:  # noqa: S110 - giving it up anyway
                pass
            raise
        except (RuntimeError, tarfile.TarError, ValueError) as e:
            self.server.call(f"{api}/done", {"status": "failed", "error": f"on {socket.gethostname()}: {e}"})
            log(f"job {jid} failed here: {e}")
            self.outcome = "failed"
        finally:
            if self.watch:
                self.watch.job_end()
            self.stop_container()
            shutil.rmtree(work, ignore_errors=True)

    def in_docker(self, api: str, jid: str, image: str, lock: Path, job_args: list[str]) -> tuple[int, str]:
        """Run a job's command in its image, in a container of its own: its exit code and last line (stream())."""
        work = self.home / "jobs" / jid
        self.container = f"bmw-{jid}"
        cmd = ["docker", "run", "--rm", "--init", "--name", self.container, "--user", f"{os.getuid()}:{os.getgid()}",
               "-e", "HOME=/tmp", "-e", "DATA_DIR=/data", "-v", f"{self.home / 'data'}:/data", "-v", f"{work / 'job'}:/job",
               *(["-v", f"{lock}:/gpu.lock", "-e", "GPU_LOCK=/gpu.lock"] if self.gpu else []),
               "--security-opt", "no-new-privileges", "--cap-drop", "ALL", *self.gpu,
               *(["--cpus", str(self.args.cpus)] if self.args.cpus else []), *self.args.docker_arg, image, *job_args]
        if self.watch:
            self.watch.job_start(self.container)
        self.doing = {"what": f"running job {jid}", "since": time.time()}
        code, last = self.stream(api, cmd, f"remote: running on {socket.gethostname()}" + (" with its GPU" if self.gpu else ""))
        self.container = None
        return code, last

    def stop_container(self) -> None:
        if self.container:
            subprocess.run(["docker", "rm", "-f", self.container], capture_output=True)
            self.container = None

    def fetch_code(self, code) -> Path:
        """The jobs' code the server runs a job with ({"id": its pack's SHA-256, "size": bytes}), for --native: where
        it's unpacked (holding backend/), fetched from the server unless it's here already. The last one is deleted
        once a newer is here, as the server's changes with each build of it."""
        if not isinstance(code, dict) or not CODE_ID.fullmatch(str(code.get("id") or "")) or not isinstance(code.get("size"), int) \
                or not 0 < code["size"] < 2**30:
            raise RuntimeError(f"the server sent no code this script can run a job with: {code}")
        root = self.settings / "code"
        dest = root / code["id"]
        if (dest / "backend" / "remote_job.py").is_file():
            return dest
        import hashlib
        root.mkdir(parents=True, exist_ok=True)
        log(f"fetching the jobs' code from the server ({code['size'] / 1e6:.1f} MB): {code['id'][:12]}")
        self.doing = {"what": "fetching the jobs' code", "since": time.time()}
        pack, part = root / f"{code['id']}.tar.gz", root / f"{code['id']}.part"
        with open(pack, "wb") as f:
            while f.tell() < code["size"]:
                got = self.server.call(f"/worker/api/code/{code['id']}?offset={f.tell()}", raw=True, patience=AWAY_MAX)
                if not got:
                    raise RuntimeError("the server sent less of the jobs' code than it said")
                f.write(got)
        try:
            if hashlib.sha256(pack.read_bytes()).hexdigest() != code["id"]:
                raise RuntimeError("the jobs' code the server sent isn't what its name says")
            shutil.rmtree(part, ignore_errors=True)
            unpack_within(pack, part, top="backend")
            os.replace(part, dest)
        finally:
            pack.unlink(missing_ok=True)
        for old in root.iterdir():      # earlier builds'
            if old != dest and CODE_ID.fullmatch(old.name):
                shutil.rmtree(old, ignore_errors=True)
        return dest

    def fetch_tools(self, tools) -> None:
        """Fetch and unpack the tools jobs run with, for --native, as the server names them ({"version": N, "url":
        where their pack is, with its SHA-256 in <url>.sha256 beside it}), into the tools folder as <platform>-v<N>;
        earlier versions there are deleted after. Raises RuntimeError saying why if it can't."""
        import hashlib
        version, url = (tools.get("version"), str(tools.get("url") or "")) if isinstance(tools, dict) else (None, "")
        if not isinstance(version, int) or not re.fullmatch(r"[\x21-\x7e]{1,500}", url):
            raise RuntimeError(f"the server named no tools this script can fetch: {tools}")
        # over HTTPS, or from the server's own host (a test's): never a file of this machine's, or plain HTTP elsewhere
        if not url.startswith("https://") and urllib.parse.urlsplit(url).hostname != urllib.parse.urlsplit(self.server.url).hostname:
            raise RuntimeError(f"the server named tools at {url}, which isn't fetched over HTTPS")
        if (self.tools_root / TOOLS_FILE).is_file():    # a folder of tools itself, built here: not this script's to replace
            raise RuntimeError(f"{self.tools_root} holds version {', '.join(map(str, self.tools)) or '?'} of the tools, and the server's "
                               f"jobs need version {version}: build that there (deploy/macos/build-tools.sh), or give --native "
                               "another folder, to fetch them into")
        self.tools_root.mkdir(parents=True, exist_ok=True)
        free = free_gb(self.tools_root)
        if free < TOOLS_GB:
            raise RuntimeError(f"{self.tools_root} has {free:.1f} GB free, and the tools need about {TOOLS_GB:g} GB while they're unpacked")
        name = f"{self.native}-v{version}"
        pack, part, dest = self.tools_root / f"{name}.tar.gz.part", self.tools_root / f"{name}.part", self.tools_root / name
        self.doing = {"what": f"fetching version {version} of the tools jobs run with", "since": time.time()}

        def get(what: str, start: int = 0):
            req = urllib.request.Request(what, headers={"User-Agent": f"bouldermesh-worker/{VERSION}",
                                                        **({"Range": f"bytes={start}-"} if start else {})})
            return urllib.request.urlopen(req, timeout=300)

        try:
            with get(url + ".sha256") as r:
                want = r.read(4096).decode("ascii", "replace").split()[0].lower()
            if not CODE_ID.fullmatch(want):
                raise RuntimeError(f"{url}.sha256 holds no SHA-256")
            log(f"fetching version {version} of the tools jobs run with, once, from {url}")
            for attempt in range(8):    # carrying on from what's here after a dropped connection
                had = pack.stat().st_size if pack.is_file() else 0
                try:
                    with get(url, had) as r, open(pack, "ab" if had and r.status == 206 else "wb") as f:
                        size = f.tell() + int(r.headers.get("Content-Length") or 0)
                        self.doing.update(of=size)
                        while True:
                            got = r.read(2**20)
                            if not got:
                                break
                            f.write(got)
                            self.doing.update(done=f.tell())
                    if pack.stat().st_size >= size:
                        break
                except urllib.error.HTTPError as e:
                    if e.code != 416:   # (416: all of it was here already)
                        raise
                    break
                except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                    if attempt == 7:
                        raise
                    log(f"fetching the tools was cut short ({e or repr(e)}): carrying on in a minute")
                    time.sleep(60)
            digest = hashlib.sha256()
            with open(pack, "rb") as f:
                for block in iter(lambda: f.read(2**22), b""):
                    digest.update(block)
            if digest.hexdigest() != want:
                pack.unlink()
                raise RuntimeError(f"what came from {url} isn't the file its .sha256 names: deleted")
            log(f"unpacking the tools ({pack.stat().st_size / 1e9:.2f} GB) into {dest}")
            shutil.rmtree(part, ignore_errors=True)
            unpack_within(pack, part, links=True)
            if tools_here(part, self.native).get(version) != part:
                raise RuntimeError(f"what came from {url} isn't version {version} of the tools for {self.native}")
            shutil.rmtree(dest, ignore_errors=True)
            os.replace(part, dest)
            pack.unlink()
        except (urllib.error.URLError, OSError, http.client.HTTPException, tarfile.TarError, IndexError) as e:
            raise RuntimeError(f"couldn't fetch the tools from {url}: {e or repr(e)}") from None
        finally:
            shutil.rmtree(part, ignore_errors=True)
        self.tools = tools_here(self.tools_root, self.native)
        for v, old in self.tools.items():       # earlier versions, which no job of this server's needs now
            if v != version and old.parent == self.tools_root and old.name == f"{self.native}-v{v}":
                shutil.rmtree(old, ignore_errors=True)
        self.tools = tools_here(self.tools_root, self.native)
        log(f"the tools are in {dest}")

    def fetch_models(self, api: str, models: dict) -> None:
        """The model files a job needs that the server hands out ({name: [[file, bytes]]}), into the models cache, once:
        each in parts, carrying on from what's here after a dropped connection, and kept where it's all here."""
        for name, files in models.items():
            if not MODEL_NAME.fullmatch(str(name)) or not isinstance(files, list):
                raise RuntimeError(f"the server sent a model this script can't take: {name}")
            for rel, size in files:
                if not MODEL_FILE.fullmatch(str(rel)) or not isinstance(size, int) or size < 0:
                    raise RuntimeError(f"the server sent a model file this script can't take: {name}/{rel}")
                dest = self.home / "data" / "cache" / "models" / name / rel
                if dest.is_file() and dest.stat().st_size == size:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                part = dest.with_name(dest.name + ".part")
                if part.is_file() and part.stat().st_size > size:
                    part.unlink()
                log(f"fetching {name}'s {rel} from the server ({size / 1e9:.2f} GB), once: it's kept in the models cache")
                self.doing = {"what": f"fetching {name}'s {rel}", "since": time.time()}
                with open(part, "ab") as f:
                    while f.tell() < size:
                        self.doing.update(done=f.tell(), of=size)
                        got = self.server.call(f"/worker/api/models/{name}/{rel}?offset={f.tell()}", raw=True, patience=AWAY_MAX)
                        if not got:
                            raise RuntimeError(f"the server sent less of {name}/{rel} than it said")
                        f.write(got)
                os.replace(part, dest)

    def load_link(self) -> dict:
        try:
            got = json.loads((self.settings / LINK_FILE).read_text())
            return {k: float(got[k]) for k in ("up", "down") if isinstance(got.get(k), (int, float)) and got[k] > 0}
        except (OSError, ValueError, AttributeError):
            return {}

    def note_rate(self, way: str, nbytes: int, seconds: float) -> None:
        """How fast a transfer of the job's files went ("up" to the server, "down" from it), in bytes a second: kept, a
        running mean of the last few, in LINK_FILE, told the server as it asks for work, and given each reconstruction
        (job/LINK_FILE) to weigh sending what it's done against making it again (checkpoint.py). Only transfers of
        RATE_LEAST or more count, as small ones are mostly waiting."""
        if nbytes < RATE_LEAST or seconds <= 0:
            return
        rate = nbytes / seconds
        self.link[way] = rate if way not in self.link else 0.5 * self.link[way] + 0.5 * rate
        try:
            (self.settings / LINK_FILE).write_text(json.dumps(self.link))
        except OSError:
            pass

    def fetch(self, api: str, size: int, dest: Path) -> None:
        """The job's photos and masks, in parts, carrying on from what's here after a dropped connection."""
        log(f"fetching {size / 1e6:.0f} MB of photos")
        with open(dest, "ab") as f:
            start, had = time.time(), f.tell()
            while f.tell() < size:
                self.doing.update(done=f.tell(), of=size)
                part = self.server.call(f"{api}/input?offset={f.tell()}", raw=True, patience=AWAY_MAX)
                if not part:
                    raise RuntimeError("the server sent less than it said")
                f.write(part)
            self.note_rate("down", f.tell() - had, time.time() - start)

    def send(self, api: str, path: Path) -> None:
        """The results in parts, carrying on from what the server has after a dropped connection."""
        size, part = path.stat().st_size, 64 * 2**20
        log(f"sending {size / 1e6:.0f} MB of results")
        self.doing = {"what": "sending the results", "since": time.time()}
        sent = self.server.call(f"{api}/output", patience=AWAY_MAX).get("received", 0)
        start, had = time.time(), sent
        with open(path, "rb") as f:
            while sent < size:
                self.doing.update(done=sent, of=size)
                f.seek(sent)
                try:
                    sent = self.server.call(f"{api}/output?offset={sent}&size={size}", f.read(part), patience=AWAY_MAX)["received"]
                except urllib.error.HTTPError as e:
                    if e.code != 409 or "received" not in e.answer:
                        raise
                    sent = e.answer["received"]
        self.note_rate("up", sent - had, time.time() - start)

    def stream(self, api: str, cmd: list[str], first: str, env: dict | None = None, cwd: Path | None = None) -> tuple[int, str]:
        """Run a command, sending what it prints to the server every few seconds (and saying it's alive even when it
        prints nothing). Stops it if the server no longer wants the job. While the server is out of reach (as it
        restarts), the command carries on, and what it prints is kept (KEPT_LINES), and sent once the server is back,
        trying again ever less often (up to AWAY_EVERY apart). Once it's ended, its last lines must reach the server
        within AWAY_MAX.

        Returns:
            Its exit code, and the last line it printed that wasn't progress.
        """
        lines: queue.Queue = queue.Queue()
        group = env is not None     # --in-image: the job's own process group, to stop it whole
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, errors="replace",
                                env=env, start_new_session=group, cwd=cwd)

        def read():
            for line in proc.stdout:
                lines.put(line.rstrip("\n"))
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        pending, last, sent, ended = [first], "", 0.0, False
        tail: deque = deque(maxlen=TAIL_LINES)
        self.docker_said, self.result_seen = None, False
        away, wait = None, SEND_EVERY     # since when the server's been out of reach, and the wait before trying again
        try:
            while not ended:
                try:
                    line = lines.get(timeout=1)
                    if line is None:
                        ended = True
                    else:
                        pending.append(line)
                        last = line if line and not line.startswith("@@") else last
                        if line.strip() and not line.startswith("@@"):
                            tail.append(line.strip())
                        self.result_seen = self.result_seen or line.startswith("@@result ")
                        if line.startswith("docker: "):     # Docker's own complaint, before its "Run 'docker run --help'"
                            self.docker_said = line[:400]
                        if "FALLBACK:" in line:     # a step fell back to the CPU (pipeline.py, _fell_back()): said here too
                            log(f"job: {line[line.index('FALLBACK:'):][:400]}")
                except queue.Empty:
                    pass
                if ended or time.time() - sent >= wait or (len(pending) >= 500 and away is None):
                    try:
                        self.report(api, pending, patience=None)
                    except (urllib.error.URLError, OSError) as e:
                        if isinstance(e, urllib.error.HTTPError) and e.code not in AWAY_CODES:
                            raise
                        if away is None:
                            away = time.time()
                            log(f"can't reach {self.server.url} ({e}): the job carries on, and its log is kept to send once "
                                "the server's back")
                        sent, wait = time.time(), min(wait * 2, AWAY_EVERY)
                        if len(pending) > KEPT_LINES:
                            del pending[1:len(pending) - KEPT_LINES + 1]
                        continue
                    if away is not None:
                        log(f"reached {self.server.url} again after {time.time() - away:.0f} s: sent what the job printed meanwhile")
                    pending, sent, away, wait = [], time.time(), None, SEND_EVERY
            code = proc.wait()
            if pending:     # its last lines, and its result among them, whenever the server's back
                self.report(api, pending, patience=max(AWAY_MAX - (time.time() - away if away else 0), SEND_EVERY))
                if away is not None:
                    log(f"reached {self.server.url} again after {time.time() - away:.0f} s: sent what the job printed meanwhile")
            if code and "FAILED:" not in last and len(tail) > 1:
                # it died without saying why in a line of its own (a crash, a Python that can't start): its last
                # lines together, as the last alone can be "<no Python frame>"
                last = " | ".join(tail)[-TAIL_CHARS:]
            return code, last
        except BaseException:
            self.stop_container()
            if group:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
            proc.kill()
            raise

    def report(self, api: str, lines: list[str], patience: float | None) -> None:
        """Send lines of a job's log (taking them from the list as they're sent), in parts of at most 1000 (the server
        takes 5000), each tried once (patience None) or for up to patience seconds (Server.call())."""
        while True:     # those sent leave the list, so that a part that fails is sent again, and only it
            self.asked(self.server.call(f"{api}/log", {"lines": lines[:1000]}, tries=1, patience=patience))
            del lines[:1000]
            if not lines:
                return

    # -- diagnostics, when the server asks ---------------------------------------------------------------------------
    def asked(self, answer) -> None:
        """Any answer of the server's may ask for this machine's diagnostics: sent on a thread of their own, one at a
        time (or, with --no-diagnostics, that its owner turned them off)."""
        if not isinstance(answer, dict) or not answer.get("diagnostics") or self.diag_busy:
            return
        self.diag_busy = True

        def send():
            try:
                off = getattr(self.args, "diagnostics", None) is False
                body = {"declined": "its owner turned diagnostics off (--no-diagnostics)"} if off else {"report": self.diagnostics()}
                self.server.call("/worker/api/diagnostics", body, tries=2)
                log("the server asked for this machine's diagnostics: " + ("turned off here (--no-diagnostics)" if off else "sent"))
            except Exception as e:      # noqa: BLE001 - only the diagnostics are lost
                log(f"couldn't send the server this machine's diagnostics: {e}")
            finally:
                self.diag_busy = False
        threading.Thread(target=send, daemon=True).start()

    def own_folders(self) -> list[Path]:
        """The folders this script makes and fills: jobs' (deleted after each, unless one died), what jobs download
        and keep (the models among it, counted by themselves too), and its tools and code."""
        return [self.home / "jobs", self.home / "data", self.home / "data" / "cache" / "models", self.settings / "code",
                self.tools_root or self.settings / "tools"]

    def diagnostics(self) -> dict:
        """What this machine sends when the server asks: always this, never anything the server names. What it's
        doing and since when, nvidia-smi's view now and the last GPU samples, Docker's version and this script's
        containers and images, room and memory, how much each of this script's own folders takes (folder_sizes()),
        this script's last lines, and its service's journal if it runs as one."""
        def run(cmd: list[str], most: int = 6000) -> str:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                return (r.stdout + (f"\n[stderr] {r.stderr.strip()}" if r.stderr.strip() else ""))[-most:]
            except (OSError, subprocess.SubprocessError) as e:
                return f"{type(e).__name__}: {e}"
        room = {}
        try:
            room[str(self.home)] = round(free_gb(self.home), 1)
        except OSError:
            pass
        room.update((where, round(free, 1)) for where, free in docker_free())
        images = [l for l in run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}} {{.Size}} {{.CreatedSince}}"]).splitlines()
                  if "bouldermesh" in l]
        out = {"version": VERSION, "doing": {**self.doing, "for_s": round(time.time() - self.doing["since"])},
               "running_s": round(time.time() - STARTED), "python": sys.version.split()[0], "platform": platform.platform(),
               "gpu": gpu_report(), "gpu_samples": [list(x) for x in list(self.watch.samples)[-6:]] if self.watch else None,
               "docker": run(["docker", "version", "--format", "{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}"], 300),
               "containers": run(["docker", "ps", "-a", "--filter", "name=bmw-", "--format", "{{.Names}} {{.Status}} {{.Image}}"]),
               "images": images, "room_gb": room, "used_gb": folder_sizes(self.own_folders()), "memory_gb": mem_available_gb(),
               "load": list(os.getloadavg()) if hasattr(os, "getloadavg") else None, "log": list(RECENT)[-150:]}
        if self.container:
            out["job_tail"] = run(["docker", "logs", "--tail", "40", self.container], 8000)
        if os.environ.get("INVOCATION_ID"):     # under systemd: its earlier runs too, crashes and restarts
            out["journal"] = run(["journalctl", "--user", "-u", UNIT, "-n", "80", "--no-pager"], 12000)
        elif as_agent():                        # under launchd: the same, from its log
            out["journal"] = run(["tail", "-n", "80", str(Path(AGENT_LOG).expanduser())], 12000)
        return out

    # -- the loop -------------------------------------------------------------------------------------------------------
    def renew(self, e: urllib.error.HTTPError) -> None:
        """The server no longer takes this machine's token (401, 403): forget it, warn, and carry on as with none,
        registering a new one."""
        said = (getattr(e, "answer", None) or {}).get("error") or f"HTTP {e.code}"
        log(f"warning: {self.server.url} no longer takes this machine's token ({said}). Forgot it, and registering a new one, "
            "which waits for approval like any other.")
        forget_token(self.args.home)
        conf = load_conf(self.args.home)
        token, name = register(self.server.url, conf["name"] if "name" in conf else self.args.name, patient=True)
        save_conf(self.args.home, {**load_conf(self.args.home), "token": token, "name": name})
        self.server.token = token

    def run(self) -> None:
        client = self.client()
        if not self.args.check:
            self.clear_left()
        short = self.data_room()
        if self.args.check:
            for attempt in range(2):
                try:
                    r = self.server.call("/worker/api/work", {**client, "check": True}, tries=2)
                    break
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403) and not attempt:
                        self.renew(e)
                        continue
                    if e.code == 426:
                        raise turned_away(self.server.url, e) from None
                    raise SystemExit(f"the server said: {(getattr(e, 'answer', None) or {}).get('error') or e}") from None
                except (urllib.error.URLError, OSError) as e:
                    raise SystemExit(f"can't reach {self.server.url}: {e}") from None
            log(f"{self.server.url} knows this token as {r.get('name')!r}"
                + (": approved" if r.get("status") != "provisional" else
                   ", waiting for approval" + ("; it may get climbs meanwhile" if r.get("may_work") else "; no climbs until then")))
            if short:
                raise SystemExit(f"but there isn't room for jobs: {short}")
            log(f"room for jobs in {self.home}: {free_gb(self.home):.0f} GB free; " + (
                f"jobs run without Docker, with the tools in {self.tools_root}: "
                + (", ".join(f"version {v}" for v in sorted(self.tools)) or "none yet, fetched when it starts") if self.native else
                "Docker's images: " + (", ".join(f"{w} {free:.0f} GB free" for w, free in docker_free()) or "not known")))
            log(f"it takes {', '.join(self.tasks_now())}, " + (f"with its GPU ({self.gpu_said})" if self.gpu_said else
                                                         "with its GPU" if self.gpu else "on the CPU"))
            if self.light_short():
                log(f"it would take the photos' light out of textures too, with room for that job's model: {self.light_short()}")
            st = autostart_state()
            offer, note = autostart_offer(st)
            if st.get("agent") or st["user_unit"] == "enabled":
                update_service(self.args, st, ask=input if sys.stdin.isatty() else None)
            if note:
                print(note)
            elif offer and sys.stdin.isatty():
                install_service(self.args, st)
            return
        if short:
            raise SystemExit(f"not starting: {short}")
        blocked = update_blocked(self.server.url)
        log(f"working for {self.server.url}: {client['client']}" + (", with the GPU" if self.gpu else "" if self.native else ", without a GPU")
            + ("" if self.tasks_now() == TASKS else f", taking {', '.join(self.tasks_now())} only")
            + (f", at most {self.args.cpus} cores" if self.args.cpus else "")
            + (f"; it doesn't update itself ({blocked})" if blocked else "; it updates itself when the server says to"))
        if self.light_short():
            log(f"not taking the photos' light out of textures until there's room for that job's model: {self.light_short()}")
        updates = not blocked and not self.args.once
        usage = Usage(Path(self.args.home).expanduser())
        sleep, said_sleep = SleepWatch(), 0.0
        while True:
            if (slept := sleep.slept()) and time.time() - said_sleep > 3600:     # said once an hour at most, not each waking in the night
                log(f"this machine slept {slept / 60:.0f} min: it asks for work once it's been awake {AWAKE_FIRST // 60} min")
                said_sleep = time.time()
            if (wait := sleep.settling()) and not self.args.once:
                time.sleep(min(wait, 15))
                continue
            held, self.short = self.held_back(), self.memory_short()
            if not self.native and "delight" in self.tasks:     # as its room is now: taken once there's room for its model
                client["tasks"] = list(self.tasks_now())
            asking = {**client, **({"native": self.native_now()} if self.native else {}), "updates": updates, "held": held,     # a GPU whose memory it can't read isn't measured: --gpu all, cdi
                      **({"short": self.short[0], "short_tasks": self.short[1]} if self.short and not held else {}),
                      **({"gpu_free_mb": self.watch.free_mb(), "gpu_total_mb": self.watch.total_mb()} if self.watch else {}),
                      **({"gpu_fault": self.watch.fault} if self.watch and self.watch.fault else {}),
                      "memory_gb": mem_available_gb(),    # a climb killed for memory elsewhere goes to one with more
                      **({"link": self.link} if self.link else {})}     # how fast it sends and fetches, bytes a second
            self.doing = {"what": "asking for work", "since": time.time()}
            try:
                r = self.server.call("/worker/api/work", asking)
                self.asked(r)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    self.renew(e)
                    continue
                if e.code == 426:
                    raise turned_away(self.server.url, e, Path(self.args.home).expanduser() if updates else None) from None
                log(f"the server said: {e.answer.get('error') or e}; asking again in 5 min")
                time.sleep(300)
                continue
            except (urllib.error.URLError, OSError) as e:
                log(f"can't reach {self.server.url} ({e}); asking again in 5 min")
                time.sleep(300)
                continue
            if "update" in r:       # between one job and the next: none is interrupted
                if not update_itself(self.server.url, r["update"], Path(self.args.home).expanduser()):
                    updates = False     # it carries on as it is, and the server gives it climbs again
                continue
            if self.native and "tools" in r and "job" not in r:     # the tools this server's jobs need aren't here yet
                version = r["tools"].get("version") if isinstance(r["tools"], dict) else None
                if self.unfetched and self.unfetched[0] == version:     # a server that doesn't heed "unfetched": not
                    time.sleep(max(15, min(float(r.get("wait") or 15), 300)))   # fetched again each time it asks
                    client = self.client()
                    continue
                try:
                    self.fetch_tools(r["tools"])
                    self.unfetched = None
                except RuntimeError as e:
                    if self.args.once:
                        raise SystemExit(str(e)) from None
                    # nothing here is changed by a fetch that fails: the tools it has stay, and their jobs go on
                    self.unfetched = (version if isinstance(version, int) else 0, time.time())
                    log(f"{e}; trying again in {TOOLS_RETRY // 60} min" + (", and carrying on meanwhile with the tools here "
                        f"(version {max(self.tools)}), if the server's jobs run with them" if self.tools else ""))
                client = self.client()
                continue
            if r.get("newer") and r["newer"] != getattr(self, "newer", None):
                log(f"the server has a newer version of this script ({r['newer']}): curl -O {self.server.url}{SCRIPT_PATH}")
                self.newer = r["newer"]
            usage.to("working" if "job" in r else "held" if r.get("held") else "idle", r.get("why"))
            if "job" in r:
                said = r["job"].get("what") or r["job"].get("task") or "a job"
                self.what = said + (f" ({r['job']['url']})" if r["job"].get("url") else "")
                log(f"job {r['job'].get('id')}, {self.what}: {r['job'].get('size', 0) / 1e6:.0f} MB of photos, in {r['job'].get('image')}")
                began, self.outcome = time.time(), "stopped"
                awake = keep_awake()
                try:
                    if self.watch:
                        self.watch.ours(True)
                    self.do(r["job"])
                except urllib.error.HTTPError as e:
                    if e.code in (401, 403):       # its token stopped working partway through: the job went back
                        self.renew(e)
                        continue
                    if e.code == 426:
                        raise turned_away(self.server.url, e, Path(self.args.home).expanduser() if updates else None) from None
                    log(f"the server said: {(getattr(e, 'answer', None) or {}).get('error') or e}")
                except (NotHere, OSError, http.client.HTTPException) as e:
                    log(f"couldn't do it here ({e or repr(e)}): gave it back; asking again in 5 min")
                    if not self.args.once:
                        time.sleep(300)
                finally:
                    if awake:
                        awake.terminate()
                    if self.watch:
                        self.watch.ours(False)
                    usage.job(str(r["job"].get("id")), str(r["job"].get("task") or "reconstruct"), time.time() - began, self.outcome)
            elif self.args.once:
                log(f"nothing to do{': ' + r['why'] if r.get('why') else ''}")
            else:
                kind = re.sub(r"[\d.]+", "#", r.get("why") or "")     # said once, not again for each new figure
                if r.get("why") and kind != getattr(self, "why", None):
                    log(f"no climbs for now: {r['why']}")
                self.why = kind
                time.sleep(max(5, min(float(r.get("wait") or 15), 300)))
            if self.args.once:
                for _ in range(60):     # diagnostics it was asked for go before it stops
                    if not self.diag_busy:
                        break
                    time.sleep(0.5)
                return


def free_gb(path: Path) -> float:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / GB


def tree_size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def have_image(image: str) -> bool:
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0


IMAGE_LEAST_GB = 1.0        # the least room asked of Docker's storage for an image, however little of it isn't here yet
LAYERS_FILE = "layers.json"     # beside pulled.json: each image this script pulled and still has, with its layers
WHY_MAX = 600               # the most said to the server of why a job was given back, or why this script stopped
LEFT_DAYS = 7               # a job's folder untouched this long was left by a run that died (clear_left()): no job lasts it


def image_layers(image: str) -> dict[str, int] | None:
    """An image's layers for this machine as its registry lists them, {digest: compressed bytes}, which is what
    pulling it downloads where none is here yet (docker manifest inspect); None if it won't say."""
    try:
        r = subprocess.run(["docker", "manifest", "inspect", "-v", image], capture_output=True, text=True, timeout=120)
        found = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    for m in found if isinstance(found, list) else [found] if found else []:
        platform = (m.get("Descriptor") or {}).get("platform") or {}
        layers = (m.get("SchemaV2Manifest") or m.get("OCIManifest") or {}).get("layers") or []
        if layers and platform.get("os", "linux") == "linux" and platform.get("architecture", "amd64") == docker_arch():
            # (a layer the registry names no digest for is counted by its place, as one that's never here already)
            return {str(layer.get("digest") or f"layer {i}"): int(layer.get("size") or 0) for i, layer in enumerate(layers)}
    return None


def folder_sizes(folders: list[Path], wait: float = 8.0) -> dict[str, float]:
    """How much each of these folders takes (GB), for diagnostics: which of this script's own (jobs left behind, what
    jobs download, its tools and code) fills a disk that's short of room. Only the folders named, each as a whole and
    of 10 MB or more: nothing of what else is beside them, which with --data is its owner's. Stops counting after wait
    seconds, leaving out what it hadn't finished."""
    until, out = time.time() + wait, {}
    for folder in dict.fromkeys(folders):
        total = 0
        for at, _, files in os.walk(folder):
            if time.time() > until:
                return out
            for f in files:
                try:
                    total += os.lstat(os.path.join(at, f)).st_size
                except OSError:
                    pass
        if total >= 10 * 2**20:
            out[str(folder)] = round(total / GB, 2)
    return out


def docker_arch() -> str:
    """The architecture Docker runs images for here, as registries name it: amd64, or arm64 (an Apple Silicon Mac)."""
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.Architecture}}"], capture_output=True, text=True, timeout=60)
        arch = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        arch = ""
    arch = arch or __import__("platform").machine()
    return {"x86_64": "amd64", "aarch64": "arm64"}.get(arch, arch)


def docker_memory_gb() -> float | None:
    """All the memory Docker's own virtual machine has, where it runs in one (Docker Desktop, OrbStack, Colima on a Mac
    or Windows), as jobs can use no more than that; None if it won't say."""
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], capture_output=True, text=True, timeout=60)
        return int(r.stdout.strip()) / GB if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


# Docker Desktop's virtual machine's disk, a sparse file (macOS's, then Linux's), which jobs' images fill
DESKTOP_DISK = "Docker Desktop's disk"
DESKTOP_RAW = ("~/Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw", "~/.docker/desktop/vms/0/data/Docker.raw")


def docker_free() -> list[tuple[str, float]]:
    """Where Docker keeps images here, and the room left there (GB): docker_storage()'s folders; or, where Docker runs
    in Docker Desktop's virtual machine (as on a Mac), whose folders this computer doesn't have, its disk
    (desktop_disk_free()). Empty if neither can be read (another virtual machine's, as OrbStack's or Colima's)."""
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.OperatingSystem}}"], capture_output=True, text=True, timeout=60)
        desktop = r.returncode == 0 and "Docker Desktop" in r.stdout
    except (OSError, subprocess.SubprocessError):
        desktop = False
    if desktop:
        for raw in DESKTOP_RAW:
            free = desktop_disk_free(Path(raw).expanduser())
            if free is not None:
                return [(f"{DESKTOP_DISK} ({raw})", free)]
        return []
    out = []
    for where in docker_storage():
        try:
            out.append((str(where), free_gb(where)))
        except OSError:
            pass
    return out


def desktop_disk_free(raw: Path) -> float | None:
    """The room left on Docker Desktop's disk (GB): what its sparse file may grow by, up to the limit set in Docker
    Desktop (the file's size) from what it holds (its blocks), and no more than this computer's own disk has free;
    None if there's no such file."""
    try:
        st = os.stat(raw)
        return min(max(0, st.st_size - st.st_blocks * 512) / GB, free_gb(raw.parent))
    except OSError:
        return None


def docker_storage() -> list[Path]:
    """Where Docker keeps images here: its data root, and containerd's, which Docker's containerd image store uses."""
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.DockerRootDir}}"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    out = [Path(r.stdout.strip())] if r.returncode == 0 and r.stdout.strip() else []
    out += [Path("/var/lib/containerd")]
    seen, keep = set(), []
    for p in out:
        try:
            dev = os.stat(p).st_dev
        except OSError:
            continue
        if dev not in seen:
            seen.add(dev)
            keep.append(p)
    return keep


def extract(tar_path: Path, dest: Path) -> None:
    """Unpack what the job needs (photos, masks, a mesh, videos, a capture's scenery, its task.json, a mesh's kept
    reconstruction and features to add photos to, what another machine had done of it): only files and folders, under
    INPUTS."""
    with tarfile.open(tar_path) as tar:
        members = tar.getmembers()
        for t in members:
            parts = Path(t.name).parts
            if not (t.isfile() or t.isdir()) or not parts or parts[0] not in INPUTS or ".." in parts or Path(t.name).is_absolute():
                raise RuntimeError(f"the job holds something it shouldn't: {t.name!r}")
        tar.extractall(dest, members=members, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--server", help="the BoulderMesh site, such as https://boulders.example.com (remembered)")
    ap.add_argument("--token", help="a token from the server's admin page (remembered); without one, it makes its own the "
                    "first time, and registers it")
    ap.add_argument("--name", help="your name or a nickname for whoever runs the server, when registering (asked for if not given)")
    ap.add_argument("--forget-token", action="store_true", help="delete the remembered token, and stop: the next run makes and "
                    "registers a new one")
    ap.add_argument("--register", action="store_true", help="make a new token and register it, in place of the one remembered")
    ap.add_argument("--cpus", type=float, help="at most this many cores for a job (docker run --cpus; remembered)")
    ap.add_argument("--gpu", choices=("auto", "all", "cdi", "none"), help="give jobs the GPU: auto (if nvidia-smi finds one, "
                    "as a CDI device where Docker has CDI on, else --gpus all; the default), all (--gpus all), cdi (the CDI device "
                    "nvidia.com/gpu=all) or none (remembered)")
    ap.add_argument("--tasks", help="the kinds of job to take, comma-separated, of " + ", ".join(TASKS) + ": all of them with "
                    "a GPU, and filter alone without one, by default, as meshing on a CPU alone takes hours (remembered)")
    ap.add_argument("--skip-tasks", help="every kind of job it would take otherwise but these, comma-separated, such as beta, "
                    "in place of --tasks: kinds of job added to this script later are taken too (remembered)")
    ap.add_argument("--nice", type=int, help=f"run jobs at this niceness ({NICE})")
    ap.add_argument("--busy-gpu-util", type=float, help=f"take no climbs while others keep the GPU busier than this (%%, as a "
                    f"median over {BUSY_WINDOW / 60:g} min; {BUSY_GPU_UTIL} by default, 0 never; remembered)")
    ap.add_argument("--need-ram-gb", type=float, help=f"take no climbs while less memory than this is free (GB; {NEED_RAM_GB} by "
                    "default, 0 never; remembered)")
    ap.add_argument("--docker-arg", action="append", default=[], help="another option for docker run, such as --memory=64g "
                    "(repeat it for more)")
    ap.add_argument("--image-prefix", help="run only images whose names start with this, such as ghcr.io/you/bouldermesh: "
                    "(remembered)")
    ap.add_argument("--home", default=os.environ.get("BOULDERMESH_WORKER_HOME", "~/.bouldermesh-worker"),
                    help="where it keeps its settings, and unless --data says otherwise, its jobs and the models they download")
    ap.add_argument("--data", help="where jobs' photos and results, and the models they download, go: a few GB, such as on a "
                    "bigger disk (remembered; --home if not given)")
    ap.add_argument("--need-gb", type=float, help=f"the room jobs need under --data before it takes one, in GB (by default "
                    f"{CLIMBS_AHEAD * CLIMB_GB:g}, and {MODELS_GB:g} more until the models are downloaded)")
    ap.add_argument("--check", action="store_true", help="only check the server knows the token, and remember it, and that "
                    "there's room for jobs; then, at a terminal, offer to start it by itself whenever the computer starts, or "
                    "where it does already, to put settings it hasn't there in its service's file")
    ap.add_argument("--once", action="store_true", help="ask for one job, do it if there's one, and stop")
    ap.add_argument("--no-diagnostics", dest="diagnostics", action="store_false", default=None,
                    help="never send diagnostics when the server asks (remembered; --diagnostics sends them again)")
    ap.add_argument("--diagnostics", dest="diagnostics", action="store_true", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--no-auto-update", action="store_true", help="don't replace this script with a newer one when the server "
                    "has one (it says so instead)")
    ap.add_argument("--in-image", metavar="IMAGE", help="run jobs here, without Docker, as this machine is itself a container "
                    "of IMAGE (as a rented vast.ai one, which the server starts with this): only jobs in IMAGE are taken")
    ap.add_argument("--native", metavar="DIR", nargs="?", const="", help="run jobs here without Docker, on an Apple Silicon "
                    "Mac, with its GPU for depth maps: from tools fetched once into DIR (the tools folder under --home if "
                    "not given), and the jobs' code from the server. A job is fenced off from this account's files by "
                    "macOS's sandbox, not held in a container (remembered; --docker goes back)")
    ap.add_argument("--docker", action="store_true", help="run jobs in Docker again, after --native")
    ap.add_argument("--setup", action="store_true", help="install what's missing of Docker and NVIDIA's container toolkit, "
                    "on Debian or Ubuntu, asking before each step, and stop")
    args = ap.parse_args()
    if args.setup:
        raise SystemExit(setup())
    global auto_update
    auto_update = not args.no_auto_update
    home = Path(args.home).expanduser()
    home.mkdir(parents=True, exist_ok=True)
    os.chmod(home, 0o700)
    conf = load_conf(home)
    if args.forget_token:
        log(f"forgot the token remembered for {conf.get('server')}" if forget_token(home) else "no token was remembered")
        return
    if not args.check and conf.get("service") == UNIT and not os.environ.get("INVOCATION_ID") and not as_agent():
        up = {"active": "It's running already", "activating": "It's starting, or waiting to start again by itself",
              "deactivating": "It's still stopping"}
        if sys.platform == "darwin":
            if said := up.get(agent_props().get("ActiveState")):
                raise SystemExit(f"{said}, as your {AGENT} agent: tail -f {AGENT_LOG} shows what it's doing. "
                                 f"To run it here instead, launchctl bootout {agent_target()} first.")
        else:
            r = quiet(["systemctl", "--user", "is-active", UNIT])   # (its exit status is 0 only for active)
            if said := up.get(r.stdout.strip() if r else ""):       # the same token's, twice over
                raise SystemExit(f"{said}, as your {UNIT} service: journalctl --user -u {UNIT} -f shows what "
                                 f"it's doing. To run it here instead, systemctl --user stop {UNIT} first.")
    if args.register and args.token:
        ap.error("--register makes a new token, so not with --token")
    if args.server and args.server != conf.get("server") and not args.token or args.register:
        conf.pop("token", None)     # a token is the server's it was registered with
    if args.tasks is not None and args.skip_tasks is not None:
        ap.error("--tasks or --skip-tasks, not both")
    if args.tasks is not None:      # the one given replaces the other remembered
        conf.pop("skip_tasks", None)
    if args.skip_tasks is not None or args.tasks is None and conf.get("skip_tasks") is not None:
        conf.pop("tasks", None)     # (both remembered: a list kept for scripts before 50)
    if args.docker and args.native is not None or args.in_image and args.native is not None:
        ap.error("--native runs jobs without Docker or an image: not with --docker or --in-image")
    if bad_tools_dir(args.native):
        ap.error(bad_tools_dir(args.native))
    if bad_tools_dir(conf.get("native")):   # remembered from a script that took it: the tools are fetched again, where they go
        log(f"forgetting the tools folder remembered ({bad_tools_dir(conf['native'])}): they go in the settings folder instead")
        conf["native"] = ""
    if args.docker or args.in_image:
        conf.pop("native", None)
    elif native_default(conf, args.native, args.token):
        args.native = ""
        log("an Apple Silicon Mac: jobs run here without Docker, with its GPU for depth maps, each fenced off from this "
            "account's files by macOS's sandbox rather than held in a container (--docker has it use Docker instead)")
    for k in ("server", "token", "cpus", "gpu", "image_prefix", "data", "busy_gpu_util", "need_ram_gb", "tasks", "skip_tasks",
              "diagnostics", "native"):
        if getattr(args, k) is None:
            setattr(args, k, conf.get(k))
        else:
            conf[k] = getattr(args, k)
    args.gpu = args.gpu or "auto"
    global NATIVE
    NATIVE = args.native is not None
    problem = None if args.in_image or NATIVE else docker_problem(machine_state(), args.gpu)
    if problem:     # before registering a machine that can't work
        if problem.startswith("you can't use Docker yet"):     # nothing to install
            raise SystemExit(problem)
        if native_platform() == "macos-arm64":
            raise SystemExit(f"{problem}. --native runs jobs without Docker, and with this Mac's GPU for depth maps, which "
                             f"a container doesn't get; for Docker, see {INSTALL_DOCS}")
        raise SystemExit(f"{problem}. On Debian or Ubuntu, python3 {Path(sys.argv[0]).name} --setup can fix that; "
                         f"elsewhere, see {INSTALL_DOCS}")
    if args.data:
        args.data = conf["data"] = str(Path(args.data).expanduser().resolve())
        Path(args.data).mkdir(parents=True, exist_ok=True)
        os.chmod(args.data, 0o700)
    if not args.server:
        ap.error("--server is needed the first time")
    if not args.token:
        args.token, conf["name"] = register(args.server, args.name if args.name is not None else conf.get("name"))
        conf["token"] = args.token
    save_conf(home, conf)
    if as_agent():
        trim_agent_log()
    signal.signal(signal.SIGTERM, _stop)    # as Ctrl-C: the job goes back to the server
    worker, why = None, None
    try:
        worker = Worker(args)
        worker.run()
    except KeyboardInterrupt:
        log("stopped")
    except SystemExit as e:     # it stopped itself: what it says as it does (a number says nothing: turned away, --setup's)
        why = e.code if isinstance(e.code, str) else None
        raise
    except Exception as e:
        why = f"an error it didn't expect: {type(e).__name__}: {e}"
        raise
    finally:
        if not args.check:      # gone, as whoever runs the server is told (not when it updates itself: that carries on)
            for _ in range(40):     # diagnostics it was asked for go before it stops, as one that stops each time it
                if not (worker and worker.diag_busy):   # takes a job would otherwise never send them
                    break
                time.sleep(0.5)
            try:    # with why, where it stopped itself: a service starts it again in a minute, only to stop again
                Server(args.server, args.token).call("/worker/api/bye", {"why": " ".join(why.split())[:WHY_MAX]} if why else {}, tries=1)
            except Exception:  # noqa: S110 - stopping anyway
                pass


def _stop(*_) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    main()
