"""How long each mesh took to make, kept with it (timings.json in its folder), to compare machines, pipelines and
settings: on the mesh's details, and summed up on the admin page.

From what any run has, wherever it ran: the progress tracker's steps (progress.py), which say how long each step took,
harvest steps too when the same job harvested; and the job log's line for each tool the pipeline ran ("-- ran N s,
using up to X GB of memory, Y s of CPU", diagnostics.Usage.summary()), relayed from the machine that ran it, which adds
CPU time and memory. Meshes made before this was kept get it from their project's log (backfill()), marked "from_log".
"""
from __future__ import annotations

import glbjson
import json
import re
import statistics
from pathlib import Path

FILE = "timings.json"
RAN = re.compile(r"^-- ran (\d+) s, using (?:up to ([\d.]+) GB of memory, )?(\d+) s of CPU")
WAITED = re.compile(r"^remote: (.+?) (?:\(GPU\) )?took it after (\d+) s")
RUNNING_ON = re.compile(r"^remote: running on (.+?)( with its GPU)?$")
OVER_SSH = re.compile(r"^remote: (EC2 \S+|\S+)( \(GPU\))?, job [0-9a-f]+$")     # compute.run_remote()'s
HANDED = re.compile(r"^remote: (?:(taking up)|.+ ready for the machines that connect here,) job ([0-9a-f]+)")     # pullwork's
FINISHED = re.compile(r"^remote: .+ finished in \d+ min$")
SAVED = re.compile(r"\bMesh (?:'[^']*' )?saved: \d+ vertices, (\d+) faces")      # OpenMVS 2.3's, and its develop branch's
SAYS = re.compile(r"^(?:== |-- ran |remote: |VGGT: placed )|registered \d+/\d+ images|\bMesh (?:'[^']*' )?saved: ")     # what's read here (gist())
PLACED = re.compile(r"registered (\d+)/(\d+) images")
VGGT = re.compile(r"^VGGT: placed them in (\d+) s")
START = ("== Finding people to ignore", "== COLMAP: feature extraction")
WORKER = re.compile(r"remote \d+|next: .*|this server( \d+)?")     # this server's workers' names (server.Worker)
BANDS = ((0, 20), (20, 40), (40, 80), (80, None))       # photos in, for comparing like with like


def parse_log(text: str) -> dict:
    """What a reconstruction's part of a job log says of its run: each tool run ({step, seconds, cpu, peak_gb}), how
    many photos went in and were placed, how long VGGT took to place them (if it did), and for a job another machine
    took, which one, whether with its GPU, and how long the job waited for it (one reached over SSH says no wait)."""
    out: dict = {"tools": [], "photos_in": None, "placed": None, "vggt_seconds": None, "machine": None, "gpu": None,
                 "waited": None}
    step = None
    for line in text.splitlines():
        if line.startswith("== "):
            step = line[3:].strip()
        elif m := RAN.match(line):
            out["tools"].append({"step": step, "seconds": int(m[1]), "cpu": int(m[3]),
                                 **({"peak_gb": float(m[2])} if m[2] else {})})
        elif m := PLACED.search(line):
            out["placed"], out["photos_in"] = int(m[1]), int(m[2])
        elif m := VGGT.match(line):
            out["vggt_seconds"] = int(m[1]) + sum(t["seconds"] for t in out["tools"] if (t["step"] or "").startswith("VGGT"))
        elif m := WAITED.match(line):
            out["machine"], out["waited"] = m[1], int(m[2])
        elif m := RUNNING_ON.match(line):
            out["gpu"] = bool(m[2])
        elif m := OVER_SSH.match(line):
            out["machine"], out["gpu"] = m[1], bool(m[2])
    if out["vggt_seconds"] is not None:     # with its rounds of COLMAP points from what it placed
        rounds = [t["seconds"] for t in out["tools"] if "points from those placements" in (t["step"] or "")]
        out["vggt_seconds"] += sum(rounds)
    return out


def record(log_text: str, progress: dict | None, started: float, ended: float, where: str, version: str | None,
           remote: bool, mesh_keys: set[str] | None = None, resumed: bool = False) -> dict:
    """A mesh's timings, as run_reconstruct() keeps them when it saves the mesh.

    Args:
        log_text: the job log from when this reconstruction began.
        progress: the job's tracker snapshot, whose steps say how long each took (harvest steps too, if this job
            harvested first).
        started, ended: when the reconstruction began, and when its mesh was saved.
        where: what made it: "this server", or the machine's name.
        mesh_keys: the reconstruction's own steps (pipeline.steps()), to tell them from a harvest's before them.
        resumed: it carried on after an interruption: log_text is from when it first began, so its tools' times are all
            there, and how long it took from start to finish ("wall") is left out, as it wasn't at work all that time.
    """
    parsed = parse_log(log_text)
    steps = [{"key": s["key"], "label": s["label"], "seconds": s["seconds"], **({"runs": s["runs"]} if s.get("runs") else {}),
              **({"part": "mesh" if s["key"] in mesh_keys else "harvest"} if mesh_keys is not None else {})}
             for s in (progress or {}).get("steps", []) if s.get("seconds") is not None]
    harvest = harvest_seconds((progress or {}).get("steps", []), mesh_keys, started) if mesh_keys is not None else None
    tools = parsed.pop("tools")
    return {"version": version, "where": parsed.pop("machine") or where, "remote": remote, "started": round(started, 1),
            "ended": round(ended, 1), "wall": None if resumed else round(ended - started, 1), "tools_seconds": sum(t["seconds"] for t in tools),
            "cpu_seconds": sum(t["cpu"] for t in tools), "peak_gb": max((t.get("peak_gb", 0) for t in tools), default=0) or None,
            "harvest_seconds": harvest, **({"resumed": True} if resumed else {}), **parsed, "steps": steps, "tools": tools}


def harvest_seconds(steps: list[dict], mesh_keys: set[str], until: float) -> float | None:
    """How long a harvest took by its tracker's steps, None if it had none: the time any of them ran, counted once where
    two ran side by side (the videos, beside the photos), and none after `until`, when the reconstruction began: its last
    step is ended only by the first of the reconstruction's, which may have waited hours for a machine."""
    spans = sorted((s["started"], min(s["started"] + s["seconds"], until)) for s in steps
                   if s["key"] not in mesh_keys and s.get("seconds") is not None and s.get("started") is not None)
    total, end = 0.0, float("-inf")
    for a, b in spans:
        total += max(0.0, b - max(a, end))
        end = max(end, b)
    return round(total, 1) if spans else None


# the placing steps, as the progress tracker names them, and the job log's headings of the tools each runs
PLACING = {"features": ("COLMAP: feature extraction",), "matching": ("COLMAP: matching",),
           "mapper": ("COLMAP: sparse reconstruction", "COLMAP 4: sparse reconstruction"), "rest": ("COLMAP: placing the rest",)}


def repair_placing(rec: dict) -> bool:
    """Mend a record whose photos were placed twice (GPU SIFT's, then the CPU's) before the tracker counted each run of
    a step apart (progress.Tracker): each placing step's seconds then ran from its first start to its last end, the
    steps between them included (one mesh's features: 4,527 s, of which its tools ran 408). Each is made its tools' own
    seconds from the log (tools), a run for each time its first tool heading came again; "runs_from_tools" says so.
    Not one that carried on after an interruption, whose steps are the last stretch's alone. Returns whether it changed
    anything."""
    tools = rec.get("tools") or []
    if sum((t.get("step") or "").startswith(PLACING["features"]) for t in tools) < 2 or rec.get("runs_from_tools") or rec.get("resumed"):
        return False
    runs: dict[str, list[float]] = {}
    last = None
    for t in tools:
        key = next((k for k, heads in PLACING.items() if (t.get("step") or "").startswith(heads)), None)
        if key is None:
            last = None
            continue
        if key != last:
            runs.setdefault(key, []).append(0.0)
        runs[key][-1] += t["seconds"]
        last = key
    for s in rec.get("steps") or []:
        if s.get("key") in runs:
            s["seconds"], s["runs"] = round(sum(runs[s["key"]]), 1), runs[s["key"]]
    rec["runs_from_tools"] = True
    return True


def face_count(mesh_dir: Path) -> int | None:
    """How many triangles a mesh's mesh.glb has, from its header alone (its primitives' index counts); None without one."""
    import struct
    f = Path(mesh_dir) / "mesh.glb"
    try:
        with open(f, "rb") as fh:
            magic, _, _ = struct.unpack("<4sII", fh.read(12))
            length, kind = struct.unpack("<II", fh.read(8))
            if magic != b"glTF" or kind != 0x4E4F534A:
                return None
            j = glbjson.load(fh, length)
    except (OSError, ValueError, struct.error):
        return None
    acc = j.get("accessors") or []
    n = sum(acc[p["indices"]]["count"] for m in j.get("meshes") or [] for p in m.get("primitives") or []
            if p.get("indices") is not None and p.get("mode", 4) == 4)
    return n // 3 or None


def save(mesh_dir: Path, rec: dict) -> None:
    (Path(mesh_dir) / FILE).write_text(json.dumps(rec, indent=1))


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((Path(mesh_dir) / FILE).read_text())
    except (OSError, ValueError):
        return None


def gist(log: Path) -> str:
    """The lines of a job log that say how long its runs took, without the rest, which can be tens of MB; "" if there's none."""
    try:
        with open(log, errors="replace") as f:
            return "".join(line for line in f if SAYS.search(line))
    except OSError:
        return ""


def last_run(log_text: str, faces: int | None = None) -> str | None:
    """The part of a job log of its last reconstruction that saved a mesh, of this many faces if given (as many as its GLB
    has: a mesh's own run, whatever was made or tried after it), with what a machine that took it said first, and the
    tool's line after; or None. A machine's job is all in it, from being handed out, over restarts of the server."""
    lines = log_text.splitlines()
    end = max((i for i, line in enumerate(lines) if (m := SAVED.search(line)) and faces in (None, int(m[1]))), default=None)
    if end is None:
        return None
    head = _handed_out(lines, end)
    if head is None:
        start = max((i for i in range(end + 1) if lines[i].startswith(START)), default=None)
        if start is None:
            return None
        if lines[start].startswith(START[1]):
            before = max((i for i in range(start) if lines[i].startswith("== ")), default=None)
            if before is not None and lines[before].startswith(START[0]):
                start = before
        head = max((i for i in range(max(0, start - 10), start) if lines[i].startswith("remote: ")), default=start)
        while head < start and head > 0 and lines[head - 1].startswith("remote: "):
            head -= 1
    tail = end + 1
    while tail < min(len(lines), end + 40) and not lines[tail].startswith("== ") \
            and not HANDED.match(lines[tail]) and not OVER_SSH.match(lines[tail]):
        tail += 1
    return "\n".join(lines[head:tail])


def _handed_out(lines: list[str], end: int) -> int | None:
    """Where the machine's job that line `end` of a log is of was handed out, before any restarts of the server that took
    it up again; None if it isn't of one."""
    job = None
    for i in range(end, -1, -1):
        if job is None and FINISHED.match(lines[i]):
            return None     # another, before this was made here
        m = HANDED.match(lines[i])
        if m and job in (None, m[2]):
            if not m[1]:
                return i
            job = m[2]
    return None


def look_back(rec: dict, log_text: str) -> bool:
    """Fill in a record whose log was read only from after its machine had done some or all of the work (unseen()), from
    that machine's run further back in the log (last_run()): its tools' times, the machine, and what it said. When it
    began and ended stay as they were, and the time between, which wasn't the run's, is left out. Whether it was found."""
    run = last_run(log_text, rec["faces"]) if rec.get("faces") else None
    got = record(run, None, 0.0, 0.0, rec["where"], None, rec["remote"], resumed=True) if run else None
    if not got or not got["tools"]:
        return False
    rec.update({k: v for k, v in got.items() if k not in ("version", "started", "ended", "harvest_seconds", "steps")})
    return True


def unseen(rec: dict) -> bool:
    """Whether a record of another machine's work lacks what that did, or some of it: it has no tools' times, or it's under
    the name of this server's worker that waited for it, as no line said which machine took it."""
    return bool(rec.get("remote")) and (not rec.get("tools") or bool(WORKER.fullmatch(rec.get("where") or "")))


def backfill(meshes: list[dict], projects: Path, meshes_dir: Path, version: str | None = None) -> int:
    """Timings for meshes made before they were kept, from their project's job log: its last run that saved a mesh of as
    many faces as this one has. None for a mesh with no such run there, as where the log is of another made since.
    Approximate: only the tools' times, with no wait or transfer, and when it ended taken as the mesh's creation.

    Args:
        meshes: rows with id, source ("project:<id>") and created.

    Returns:
        How many got timings.
    """
    n = 0
    for m in meshes:
        mdir = meshes_dir / m["id"]
        if not mdir.is_dir() or (mdir / FILE).exists() or not (m.get("source") or "").startswith("project:"):
            continue
        faces = face_count(mdir)
        run = last_run(gist(projects / m["source"].split(":", 1)[1] / "job.log"), faces) if faces else None
        if not run:
            continue
        rec = record(run, None, m["created"], m["created"], "this server", version, parse_log(run)["machine"] is not None)
        rec.update(started=None, wall=None, from_log=True, faces=faces)
        save(mdir, rec)
        n += 1
    return n


def band(photos: int | None) -> str | None:
    for lo, hi in BANDS:
        if photos is not None and photos >= lo and (hi is None or photos < hi):
            return f"{lo}-{hi}" if hi else f"{lo}+"
    return None


def summarize(recs: list[dict], since: float | None = None) -> list[dict]:
    """Medians for the admin page, by what made them and how many photos went in: [{where, photos, n, minutes (the
    tools' time), cpu_minutes, wall_minutes (from starting to the mesh saved, with any wait and transfer), waited
    (seconds, for a machine), vggt (how many VGGT placed), vggt_seconds, placed (photos), faces}], those since `since`
    only if given."""
    groups: dict[tuple, list[dict]] = {}
    for r in recs:
        if since and (r.get("ended") or 0) < since:
            continue
        groups.setdefault((r.get("where") or "?", band(r.get("photos_in")) or "?"), []).append(r)
    med = lambda xs: round(statistics.median(xs), 1) if xs else None  # noqa: E731
    out = []
    order = {band(lo): i for i, (lo, _) in enumerate(BANDS)}
    for (where, photos), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], order.get(kv[0][1], len(order)))):
        out.append({"where": where, "photos": photos, "n": len(rs),
                    "minutes": med([r["tools_seconds"] / 60 for r in rs]),
                    "cpu_minutes": med([r["cpu_seconds"] / 60 for r in rs]),
                    "wall_minutes": med([r["wall"] / 60 for r in rs if r.get("wall") is not None]),
                    "waited": med([r["waited"] for r in rs if r.get("waited") is not None]),
                    "vggt": sum(r.get("vggt_seconds") is not None for r in rs),
                    "vggt_seconds": med([r["vggt_seconds"] for r in rs if r.get("vggt_seconds") is not None]),
                    "placed": med([r["placed"] for r in rs if r.get("placed") is not None]),
                    "faces": med([r["faces"] for r in rs if r.get("faces")]),
                    "from_log": sum(bool(r.get("from_log")) for r in rs)})
    return out

