"""Machines that connect to this server for work: reconstructions on machines the server can't reach.

compute.py reaches its machines over SSH, so they must be reachable from the server. A machine behind a firewall or
NAT, such as a lab's workstation reached only through the lab's VPN, isn't. It runs worker/bouldermesh_worker.py
instead, which makes its own token and registers it here (registration.py), or uses one from the admin page, and asks
this server for work over HTTPS: it fetches a climb's photos and
people masks, runs the same job on them in the same Docker image as an SSH machine would (remote_job.py), sends its log
as it goes, and then the mesh, its cameras and the masks. The climb's worker thread here waits for that as it would for
an SSH machine, and a climb no machine is there to take, or whose machine goes quiet, waits (ComputeUnavailable).

Files go in parts, under Cloudflare's 100 MB a request, and carry on after a dropped connection. Like volunteers.py,
it's served on a port of its own (WORKER_PORT) that answers only /worker/..., for the proxy in front to pass on.
Machines are kept in a database of their own, readable only by the server's user: their tokens' hashes, to know them by,
and for those made on the admin page the tokens themselves, so that it can show a machine's command again.

A machine that registered itself is provisional until approved, and gets no work meanwhile unless the admin page says
it may. Then it's given only reconstructions, and what it makes is held (in held/, beside the database) rather than
becoming a mesh: its climb waits, and takes the held mesh once the machine is approved, or is meshed again elsewhere if
it's turned down.

Meshing jobs outlast a restart here: each is kept in machine_jobs (its "spec", while "live") with the MESH_RULES and
inputs fingerprint (meshinputs.py) its climb was meshed under, and reloaded as the server starts, unclaimed. A machine
on one carries on (its script keeps its log while the server is away, and sends it after), and what it sends back is
kept. When the climb carries on after the restart and asks to mesh its project again (reconstruct()), it takes up that
job if the rules and fingerprint are still the same (_reattach()); otherwise the job is dropped, and its machine told
it's gone, and a new one made, as before. An unclaimed job isn't given out while queued, and goes after ORPHAN_AFTER.
The other jobs (filtering, beta, size) are kept only in memory: a restart ends them, and they run again after it, as
their callers ask again; a machine still running one is told it's gone.

A machine that runs jobs without Docker (the script's --native: an Apple Silicon Mac, native.py) says so as it asks
for work, with the versions it has of the tools jobs run with. It's told where to fetch the version this build needs
before it's given anything, then given only this build's jobs, each with the name of this server's own job code,
packed (pack_code()), which it fetches from here if it hasn't it.

A machine says which kinds of job it takes (worker script 13 on): one without a GPU only filters harvests' photos, by
default, and is given a CPU image to run them in (cpu_image): the slim worker one (2.9 GB, x86-64 and ARM64) where built.
A machine whose owner's work keeps its GPU busy, or whose memory is short, says it's held back, and gets no job; one
whose memory is short only for a climb says which kinds it takes meanwhile (short_tasks: filtering, beta and size,
script 32 on), and gets only those; one whose GPU hasn't memory free for the next job's (gpu_need_on()) is held back too, but one whose GPU is smaller than
any waiting job's need is idle, as nothing waiting is for it. A reconstruction's need is VGGT's, should COLMAP not
place its photos (2% of meshes, Nov 24), but a GPU too small for that in all (as disco's 8 GB GTX 1080, which placed as
the big ones did, Nov 24) takes it for MESH_GPU_MB: it hands the job back if VGGT is needed after all, as a big one
does whose memory others keep for 20 min then (pipeline.VGGT_WAIT), and the job then waits for a GPU with room, so
every mesh is made as it would be with VGGT. Each machine's state as it asks
(working, idle, held back, awaiting approval, or offline once it stops asking) is kept as it changes, in machine_states,
and logged, for the admin page's share of time in each.

A machine that can't run a job gives it back for another (finish(), "released"), and its script says why where it
knows to (the image has no room, Docker wouldn't start, the job's files wouldn't come); one whose script stops itself
says why as it goes (bye()). Both are kept with what was given back (machine_jobs.error, redolog) and as the machine's
state, which is no longer "working". A machine that gives back GAVE_BACK_MOST jobs in a row with none finished between
is rested (GAVE_BACK_REST, then tried with one job), and it, like one whose script stopped itself, is in trouble
(_trouble()): kept on its row for the admin page, told once to whoever runs the site, and its diagnostics asked for,
until it finishes a job. Before this a machine in that state looked busy: atlas took and gave back 4,595 jobs in five
days (Dec 18-23, 2026), about one a minute, its row saying "working" throughout and nothing saying why.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

import checkpoint
import compute
import dbconn
import redolog
import meshopts
import siftmem
import presence
import registration
import vggt_place
from volunteers import OffsetError, _client_ip, script_fetch

PART_MAX = 64 * 2**20       # the largest part of a file either way, under Cloudflare's 100 MB a request
WRITE_STEP = 2**20         # bytes written to a machine at a time, each within the handler's timeout
MAX_OUTPUT = 7 * 2**30      # what a job may send back: a mesh, its textures, cameras and masks; or what it had done
                            # where it's handed back (checkpoint.MAX)
CONNECTED = 120             # seconds since a machine last asked or reported for it to count as there
APPROVAL_WAIT = 90          # seconds a machine awaiting approval waits between asks: under CONNECTED, not to count as gone
QUIET = 15 * 60             # a job whose machine hasn't been heard from for this long is lost
POLL = 15                   # seconds a machine with nothing to do waits before asking again
WITHDRAWN = "withdrawn here before a machine took it"
LASTING = ("reconstruct", "abtest", "filter", "beta", "scale", "repack", "texture", "body", "texturetest",    # the kinds of job kept over a
           "makers", "pack", "bowl", "splat", "bake", "clean", "tiles", "detail", "gymlook")    # restart, for what asked: those a deploy otherwise waits for or loses (Dec 4, 2026)
                                                                # for them to take up again
ORPHAN_AFTER = 24 * 3600   # a meshing job kept over a restart that no climb takes up again in this long goes
AGE_FIRST = 1800            # a beta or size job queued this long goes ahead of meshing (not of filtering), so it isn't starved
GONE_AFTER = 600            # a machine not heard from for this long has left (presence.py), unless it said goodbye before
OTHER_GPU_MB = 4000         # finding a mesh's beta or size
MESH_GPU_MB = 4000          # a reconstruction on a GPU too small for VGGT: matching (pipeline.GPU_MIN_FREE_MB) is its most
GPU_INFO_MAX = 4000         # the most kept of what nvidia-smi said of a machine's GPU (gpu_info)
DIAG_MAX = 300_000          # the most kept of a machine's diagnostics
DIAG_PATIENCE = 86400       # an ask for diagnostics lapses after this long unanswered
SPLAT_GPU_MB = 8000         # fitting a capture's scenery (splat.fit_capture())
JOB_HOLDS = ("photos", "masks", "mesh", "videos", "more", "scenery", "cache.sqlite", "task.json", "kept", "checkpoint.tar", "scene", "openmvs",
             "clips")       # what the machines' script lets a job's folder hold (its INPUTS: tests/test_pullwork.py holds the two alike), by
                            # each file's first folder. A job given anything else dies at once on every machine, so it's refused here
STATES = ("working", "idle", "held back", "awaiting approval", "offline")
# whose work a job is, and so which goes first: what the site's owner asked for or started (areas' climbs too), then
# moderators', then what users added that's been approved, then meshes made again as theirs are old, then what users
# added that nobody has approved yet (meshed for them to see, when there's nothing else to do)
PRIO_OWNER, PRIO_MODERATOR, PRIO_USER, PRIO_BACKFILL, PRIO_UNAPPROVED = range(5)
PRIO_LAST = PRIO_UNAPPROVED + 1     # what waits for nothing else at all: embedding hold makers' shop pictures
PRIO_TEST = 2.5     # the site's A/B tests of meshing: after everyone's own work, before meshes made again as theirs are old
_prio = threading.local()


class priority:
    """Jobs this thread makes, within the block, are for whoever has this priority (PRIO_*)."""

    def __init__(self, prio: int):
        self.prio = prio

    def __enter__(self):
        self.was = getattr(_prio, "value", PRIO_OWNER)
        _prio.value = self.prio

    def __exit__(self, *exc):
        _prio.value = self.was
SEND_EVERY = 5              # seconds between a running job's reports, which are also how it's known to be alive
MAX_LINES = 5000            # lines in one report
STEPS_SAVE = 60             # s between keeping a lasting job's steps (Job.steps) while none starts
CLIENT_VERSION = 1          # the oldest script that speaks to this
SCRIPT = Path(__file__).resolve().parents[1] / "worker" / "bouldermesh_worker.py"
CODE_DIR = Path(__file__).resolve().parent     # the jobs' code, packed for machines that run them without Docker (pack_code())
TOP = ("out", "masks")      # what a job's results may hold
# the admin page's settings by default (machines.* there): whether a provisional machine gets work, and how many may register
RULES = {"provisional_work": False, "registrations_per_address": 5, "max_waiting": 30}


TASK_NAMES = {"reconstruct": "meshing", "abtest": "meshing tests", "filter": "filtering", "beta": "beta",
              "scale": "sizes", "splat": "scenery", "repack": "packing textures",
              "pack": "copies for viewing", "thumb": "pictures", "bowl": "backdrops",
              "texture": "texturing again", "body": "climbers' bodies", "texturetest": "texture tests",
              "makers": "hold makers' pictures", "bake": "baked copies", "clean": "stray pieces", "tiles": "tiles",
              "detail": "boards' holds in full detail", "gymlook": "gym look-overs",
              "delight": "textures' own light taken out"}     # each kind of job, as said to whoever reads why a machine waits
JOB_MODELS = {"body": ("sam-3d-body",)}     # the models (folders of the models dir) each kind of job is handed, once a machine
                                            # (worker script 40 on): SAM 3D Body's weights, which only approved machines get
BODY_GPU_MB = 7000     # SAM 3D Body's (body.SAM_GPU_MB)
DELIGHT_GPU_MB = 6000  # taking the photos' light out of a mesh's textures (delight.GPU_MB): no machine without a GPU does it
DRAIN_TASKS = ("filter",)    # what machines still take while paused: short, and a running harvest waits on it, here otherwise
# what a machine without a GPU takes by default, on x86-64 (the worker script's CPU_TASKS)
CPU_TASKS = ("filter", "beta", "pack", "thumb", "bowl", "repack", "texturetest", "makers", "bake", "clean", "tiles", "gymlook")
# what gives way to more urgent work (of a lower prio) a machine could take: dropped by it (its next report refused) and
# queued again, once that's waited YIELD_AFTER seconds. Slow, and wanted by no one waiting: baked viewing copies
# (copybake.py), queued last of all, but first once someone opens the mesh (server.mesh_opened())
YIELDING = ("bake",)
YIELD_AFTER = 30
RESULT_MOST = 1_000_000     # characters of a job's "@@result" line kept (report()): other lines keep 2000


class NotTaken(compute.ComputeUnavailable):
    """No machine took a job within its take_within (Board.task()), though some are there."""


MEM_FILE = "machine-memory.json"   # in a project: the memory a machine needs free to mesh it ({"gb"}), once one ran out
MEM_MORE = 1.5          # times the memory free on the machine that ran out, that the next must have
CHECKPOINT_VERSION = 43     # the oldest script that takes what another machine had done in a job's input
KITS_KEPT = 5     # failed tools' kits a project or mesh keeps (Board._keep_kit()), the newest
MEM_WINDOW = 2 * 86400  # how long ago a machine's memory free counts towards the most any has (most_memory())
OOM_SAID = "out-of-memory killer"   # in a tool's failure (diagnostics.describe_exit()): killed for memory


def mem_need(project: Path) -> float:
    """The memory a machine must have free to mesh this project (MEM_FILE), in GB; 0 for any."""
    try:
        return float(json.loads((project / MEM_FILE).read_text())["gb"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


@dataclass
class Job:
    id: str
    label: str
    input: Path
    size: int
    internet: bool
    image: str
    created: float = field(default_factory=time.time)
    state: str = "queued"           # queued | running | done | failed
    machine: str | None = None
    machine_name: str | None = None
    taken: float | None = None
    touched: float = 0.0            # when its machine last fetched, reported or sent
    lines: list[str] = field(default_factory=list)   # what its machine sent that the waiting thread hasn't followed yet
    out_size: int | None = None
    error: str | None = None
    task: str = "reconstruct"       # or one of remote_job.py's other tasks: "beta", "scale"
    version: int = 1                # the oldest script that does it
    gpu_mb: int = 0                 # the GPU memory it may need (gpu_need_mb())
    gpu_least: int = 0              # a reconstruction's on a GPU too small for gpu_mb, which hands it back if VGGT is
                                    # needed (MESH_GPU_MB); gpu_mb once handed back; 0: only gpu_mb
    owner: int = field(default_factory=threading.get_ident)   # the thread that made it, which waits for it; 0 for none
    same: dict | None = None        # a meshing job's {"rules", "fingerprint"}: kept over a restart while it has both
    result_line: str | None = None  # the "@@result" line its machine sent, kept for whoever takes it up after a restart
    prio: int = 0                   # whose work it is (PRIO_*): lower goes first, among jobs of its kind
    orphaned: float | None = None   # when it was reloaded after a restart, until a climb takes it up
    mem_gb: float = 0.0             # the memory a machine must have free to take it: more than one it was killed for
                                    # memory on had (MEM_FILE); 0: any
    machine_mem: float | None = None    # the memory its machine said it had free as it took it
    steps: dict[str, str] = field(default_factory=dict)  # each step's latest "@@progress"/"@@times" line, by both words:
                                    # a lasting job's, replayed to whoever takes it up after a restart (its machine sends
                                    # nothing of the steps it finished before then)
    steps_saved: float = 0.0
    on: str | None = None           # the machine (id) it must go to, as a test is (texture tests): None, any
    queued_at: float = 0.0          # when it was last queued (made, or given back by a machine lost or revoked): 0, created
    cpu_image: str | None = None    # the image it runs in on a machine without a GPU, where not cpu_image()'s choice
    not_on: list[str] = field(default_factory=list)   # machines (ids) that handed it back for another (HANDED_BACK_OTHER)
    prefer: str | None = None       # the machine (id) its project's jobs are sent to first (Board.send_first()): None, any

    @property
    def lasting(self) -> bool:
        """Whether it's kept over a restart, for its climb to take up again."""
        return bool(self.same and self.same.get("fingerprint") and self.same.get("rules") is not None)

    @property
    def output(self) -> Path:
        return self.input.with_name(f"{self.id}.out.tar")


def changed_parts(was, now, most: int = 6) -> str | None:
    """What differs between two jobs' parts (their same's "parts": what their fingerprint is of, as server.py's
    machine_identity() keeps it), for the log of a job dropped after a restart: "goes[1].stature: [174, 176] ->
    [163, 168]; files: + videos/x.mp4", the first `most`. None where either has none (made before they were kept)."""
    if not isinstance(was, dict) or not isinstance(now, dict):
        return None
    out: list[str] = []
    short = lambda v: (s if len(s := json.dumps(v, default=str)) <= 80 else s[:77] + "...")    # noqa: E731

    def walk(a, b, path: str) -> None:
        if a == b or len(out) > most:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b), key=str):
                if k not in a:
                    out.append(f"{path}{'.' if path else ''}{k}: added {short(b[k])}")
                elif k not in b:
                    out.append(f"{path}{'.' if path else ''}{k}: gone (was {short(a[k])})")
                else:
                    walk(a[k], b[k], f"{path}{'.' if path else ''}{k}")
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and any(isinstance(x, (dict, list)) for x in a):
            for i, (x, y) in enumerate(zip(a, b)):
                walk(x, y, f"{path}[{i}]")
        elif isinstance(a, list) and isinstance(b, list) and any(isinstance(x, (dict, list)) for x in a + b):
            seen = [json.dumps(x, sort_keys=True, default=str) for x in a]      # of another length: which came or went
            came = [json.dumps(y, sort_keys=True, default=str) for y in b]
            out.extend(f"{path}: added {short(y)}" for y, j in zip(b, came) if j not in seen)
            out.extend(f"{path}: gone (was {short(x)})" for x, j in zip(a, seen) if j not in came)
        else:
            out.append(f"{path}: {short(a)} -> {short(b)}")
    walk(was, now, "")
    if not out:
        return None
    return "; ".join(out[:most]) + (f"; and {len(out) - most} more" if len(out) > most else "")


class Board:
    """The machines that connect here, and the reconstructions waiting for them.

    Args:
        db_path: its database of machines.
        files: where jobs' photos wait to be fetched and their results come in.
        image: the Docker image a job runs, asked for each job (the admin page's, or this server's own build).
        jobctl: the waiting thread's job control, to stop waiting when its climb is stopped.
        rules: the admin page's settings, as RULES.
        registered: called with a new machine's row when one registers itself.
        log: for each machine's state as it changes.
        came_went: called with (a machine's row, "here" or "gone", why) when it starts being heard from or stops, not
            as it's busy or held back (presence.py).
        gpu_fault: called with (a machine's row, what nvidia-smi says) once when its worker says its GPU stopped answering,
            and with None once it answers again.
        models: the folder of the models handed to machines for their jobs (JOB_MODELS), a folder each.
        native: the tools this site has for machines that run jobs without Docker (the worker script's --native), by
            platform: {"macos-arm64": {"version": 1, "url": where the build is}} (native.offered()).
    """

    def __init__(self, db_path: Path, files: Path, image: Callable[[], str], jobctl, rules: Callable[[], dict] = lambda: RULES,
                 registered: Callable[[dict], None] = lambda m: None, log: Callable[[str], None] = print,
                 came_went: Callable[[dict, str, str], None] = lambda m, state, why: None,
                 downloaded: Callable[[dict], None] = lambda info: None,
                 idle_why: Callable[[], str | None] = lambda: None, cpu_image: Callable[[str], str] = lambda image: image,
                 describe: Callable[[str, str], dict] = lambda task, label: {},
                 gpu_fault: Callable[[dict, str | None], None] = lambda m, fault: None, models: Path | None = None,
                 native: Callable[[], dict] = lambda: {},
                 trouble: Callable[[dict, str | None], None] = lambda m, why: None):
        self.db_path, self.files, self.image, self.jobctl = db_path, files, image, jobctl
        self.native = native            # the tools for machines that run jobs without Docker, by platform
        self._code: tuple[str, bytes] | None = None     # this server's job code, packed once (code())
        self.cpu_image = cpu_image      # the image to run a job in on a machine without a GPU, for the one it was made with
        self.refingerprint: Callable[[Job], str | None] = lambda job: None     # a kept job's fingerprint, from the files it was sent
        self.describe = describe        # a job's {what, url} for its machine's log: what it does, of which project or mesh
        self.rules, self.registered, self.came_went, self.idle_why = rules, registered, came_went, idle_why
        self.downloaded = downloaded
        self.models = models        # the models handed to machines for their jobs (JOB_MODELS): a folder each
        self.gpu_fault = gpu_fault      # told once when a machine's GPU stops answering (what nvidia-smi says), and None once it does again
        self._faults: dict[str, str] = {}   # each machine's GPU fault last told, by id (kept in machines.gpu_fault)
        self.trouble = trouble          # told when a machine can't do its work (_trouble(): why), and None once it finishes a job again
        self.gave_back: dict[str, int] = {}     # by machine: jobs it gave back (_gave_back()), since one it finished
        self._said: dict[str, tuple[str, float]] = {}   # each machine's reason for its state last logged, and when
        self.paused: str | None = None      # why no new job is given out (the server about to restart), but DRAIN_TASKS; those running go on
        self.parked: dict[str, str] = {}    # machines given no new job, by id, with why (an EC2 machine to end once its job is done)
        self._hour = int(time.time() // 3600)
        self.log = lambda line: log(line) if log is not print else print(line, flush=True)
        self.held = db_path.parent / "held"     # what provisional machines made, for climbs to take once they're approved
        self.jobs: dict[str, Job] = {}
        self.cond = threading.Condition(threading.RLock())
        self.seen: dict[str, float] = {}
        self.takes: dict[str, set[str] | None] = {}     # what each machine last said it takes (None: all), for able()
        self._part_locks: dict[str, threading.Lock] = {}    # by job: held while a part of its results is written (part())
        self.ran: dict[str, tuple[str, float]] = {}   # by label: the machine and minutes of its last job done (redone())
        self._held: dict[str, "Job"] = {}     # by the folder task(hold=True) gave: its done job, kept till release()
        self._takes_kept: dict[str, set[str] | None] = {}   # as it said before this server started (machines.takes)
        self.asked: dict[str, dict] = {}    # what each machine last said as it asked for work (_could()), for YIELDING
        self.died: dict[str, int] = {}      # by machine: jobs that died at once on it (DIED_WITHIN), since one it finished
        self.rested: dict[str, tuple[float, int, str]] = {}   # by machine: until when it's given nothing, the script
                                            # it had, and why: DIED_MOST jobs died at once on it
        self.project_of: Callable[[str], str | None] | None = None    # the project a job's label is of, for send_first()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS machines(id TEXT PRIMARY KEY, name TEXT, token_hash TEXT UNIQUE, created REAL,
                  revoked REAL, last_seen REAL, last_ip TEXT, client TEXT, gpu INTEGER, cpus REAL, done INTEGER DEFAULT 0,
                  failed INTEGER DEFAULT 0, token TEXT);
                CREATE TABLE IF NOT EXISTS machine_states(machine_id TEXT, state TEXT, why TEXT, start REAL, end REAL);
                CREATE INDEX IF NOT EXISTS machine_states_by ON machine_states(machine_id, start);
                CREATE TABLE IF NOT EXISTS machine_jobs(id TEXT PRIMARY KEY, task TEXT, label TEXT, machine_id TEXT, machine TEXT,
                  created REAL, taken REAL, ended REAL, outcome TEXT, error TEXT);
                CREATE INDEX IF NOT EXISTS machine_jobs_by ON machine_jobs(created);
            """)
            if "token" not in {r[1] for r in con.execute("PRAGMA table_info(machines)")}:   # kept since 2026-11-10
                con.execute("ALTER TABLE machines ADD COLUMN token TEXT")
            # the GPU a machine has (its script's GpuWatch, from version 10), and each job's share of its use, in seconds
            if "gpu_name" not in {r[1] for r in con.execute("PRAGMA table_info(machines)")}:
                con.execute("ALTER TABLE machines ADD COLUMN gpu_name TEXT")
            # cpu_seconds, peak_mb: the processor time its job said it took, and the most memory one of its processes held
            # (remote_job.py's "@@cpu" line, from Dec 9 2026's image)
            for col, kind in (("gpu_busy", "REAL"), ("gpu_name", "TEXT"), ("cpu_seconds", "REAL"), ("peak_mb", "REAL")):
                if col not in {r[1] for r in con.execute("PRAGMA table_info(machine_jobs)")}:
                    con.execute(f"ALTER TABLE machine_jobs ADD COLUMN {col} {kind}")
            for col, kind in (("live", "INTEGER"), ("spec", "TEXT")):     # meshing jobs kept over a restart (_save())
                if col not in {r[1] for r in con.execute("PRAGMA table_info(machine_jobs)")}:
                    con.execute(f"ALTER TABLE machine_jobs ADD COLUMN {col} {kind}")
            # what nvidia-smi says of its GPU (script 20 on, with each ask), and the diagnostics asked of it and sent
            # and the bytes of jobs' photos sent to it and of results it sent, for hosts that charge by the GB (vast.ai)
            # and the most memory it's said it had free lately, and when (script 43 on: most_memory()), and how fast its
            # link to here has been, bytes a second each way, as it measures its jobs' transfers (script 43 on), and the
            # GPU fault last told of (kept so that a restart doesn't tell it again), and the only kinds of job it's kept for
            # (reserve(): a JSON list; NULL, any), and what it last said it takes (self.takes: a JSON list, or null for all),
            # and the projects whose jobs it's sent first (send_first(): a JSON list of their ids; NULL, none)
            for col, kind in (("gpu_info", "TEXT"), ("diag", "TEXT"), ("diag_at", "REAL"), ("diag_asked", "REAL"),
                              ("sent_bytes", "INTEGER DEFAULT 0"), ("got_bytes", "INTEGER DEFAULT 0"), ("mem_gb", "REAL"), ("mem_at", "REAL"),
                              ("up_bps", "REAL"), ("down_bps", "REAL"), ("gpu_fault", "TEXT"), ("reserve", "TEXT"), ("takes", "TEXT"),
                              ("firsts", "TEXT"),
                              # and why it can't do its work, since when, and when that was last told (_trouble())
                              ("trouble", "TEXT"), ("trouble_at", "REAL"), ("trouble_told", "REAL")):
                if col not in {r[1] for r in con.execute("PRAGMA table_info(machines)")}:
                    con.execute(f"ALTER TABLE machines ADD COLUMN {col} {kind}")
            registration.migrate(con, "machines")
            presence.migrate(con, "machines", GONE_AFTER)
            self._faults = {r[0]: r[1] for r in con.execute("SELECT id, gpu_fault FROM machines WHERE gpu_fault IS NOT NULL")}
            for i, t in con.execute("SELECT id, takes FROM machines WHERE takes IS NOT NULL AND revoked IS NULL"):
                try:
                    t = json.loads(t)
                    self._takes_kept[i] = None if t is None else {str(x) for x in t}
                except (TypeError, ValueError):
                    pass
        os.chmod(db_path, 0o600)
        self._reload()

    # -- meshing jobs kept over a restart -------------------------------------------------------------------------------
    def _save(self, j: Job) -> None:
        """Keep a lasting job as it is now, to reload after a restart (_reload())."""
        if not j.lasting:
            return
        spec = {"input": str(j.input), "size": j.size, "internet": j.internet, "image": j.image, "state": j.state,
                "machine": j.machine, "machine_name": j.machine_name, "taken": j.taken, "out_size": j.out_size, "error": j.error,
                "version": j.version, "gpu_mb": j.gpu_mb, "gpu_least": j.gpu_least, "same": j.same, "result_line": j.result_line, "prio": j.prio,
                "orphaned": j.orphaned, "mem_gb": j.mem_gb, "steps": j.steps, "on": j.on, "cpu_image": j.cpu_image,
                "queued_at": j.queued_at, "not_on": j.not_on, "prefer": j.prefer}
        j.steps_saved = time.time()
        self.q("UPDATE machine_jobs SET live=1, spec=? WHERE id=?", json.dumps(spec), j.id)

    def reprioritise(self, label: str, prio: int) -> int:
        """Give the waiting jobs whose label has this in it another priority (what a user added was approved). Returns how many."""
        with self.cond:
            mine = [j for j in self.jobs.values() if j.state == "queued" and label in j.label]
            for j in mine:
                j.prio = prio
                self._save(j)
        return len(mine)

    def withdraw(self, label: str) -> int:
        """End the jobs of this label that no machine has taken yet, as failed (WITHDRAWN): the thread waiting for each
        hears at once. Returns how many."""
        with self.cond:
            mine = [j for j in self.jobs.values() if j.state == "queued" and j.label == label]
            for j in mine:
                j.state, j.error = "failed", WITHDRAWN
                self._save(j)
            self.cond.notify_all()
        for j in mine:
            self._ended(j, "gone", WITHDRAWN)
        return len(mine)

    def _settle(self, j: Job) -> None:
        self.q("UPDATE machine_jobs SET live=0 WHERE id=?", j.id)

    def _reload(self) -> None:
        """After a restart: the lasting jobs from before it, unclaimed, that are still waiting, running or done but not
        taken; and every other job's files gone, as those jobs ended with it."""
        now, keep = time.time(), set()
        self.q("UPDATE machine_jobs SET ended=?, outcome='gone' WHERE outcome IS NULL AND COALESCE(live, 0)=0", now)
        for r in self.q("SELECT id, task, label, created, spec FROM machine_jobs WHERE live=1"):
            try:
                s = json.loads(r["spec"])
                j = Job(id=r["id"], label=r["label"], input=Path(s["input"]), size=int(s["size"]), internet=bool(s["internet"]),
                        image=s["image"], created=r["created"] or now, state=s["state"], machine=s.get("machine"),
                        machine_name=s.get("machine_name"), taken=s.get("taken"), touched=now, out_size=s.get("out_size"),
                        error=s.get("error"), task=r["task"], version=int(s.get("version") or 1), gpu_mb=int(s.get("gpu_mb") or 0),
                        gpu_least=int(s.get("gpu_least") or 0), owner=0, same=s.get("same"), result_line=s.get("result_line"), orphaned=s.get("orphaned") or now, prio=float(s.get("prio") or 0),
                        mem_gb=float(s.get("mem_gb") or 0), steps=dict(s.get("steps") or {}), on=s.get("on"),
                        cpu_image=s.get("cpu_image"), queued_at=float(s.get("queued_at") or 0),
                        not_on=[str(x) for x in s.get("not_on") or []], prefer=s.get("prefer"))
            except (TypeError, ValueError, KeyError):
                self.q("UPDATE machine_jobs SET live=0, outcome=COALESCE(outcome, 'gone'), ended=COALESCE(ended, ?) WHERE id=?", now, r["id"])
                continue
            if j.out_size is not None and not j.output.exists():
                j.out_size = None
            ok = j.lasting and j.input.parent == self.files and (
                j.input.exists() if j.state in ("queued", "running") else
                j.out_size is not None and j.output.stat().st_size == j.out_size if j.state == "done" else j.state == "failed")
            if not ok:
                self._settle(j)
                self._ended(j, "gone")
                continue
            self.jobs[j.id] = j
            self._save(j)     # with when it was first orphaned, so ORPHAN_AFTER counts from then, not from each restart
            keep |= {j.input.name, j.output.name}
        for f in self.files.iterdir() if self.files.is_dir() else []:   # what the jobs that ended with the restart left
            if f.name not in keep:
                shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
        if self.jobs:
            self.log(f"machines: kept over the restart, for their climbs to take up again: "
                     + ", ".join(f"{j.label} ({j.state}{' on ' + j.machine_name if j.machine_name else ''})" for j in self.jobs.values()))

    def _drop(self, j: Job) -> None:
        """End a job no one will take up: its machine hears it's gone the next time it reports."""
        with self.cond:
            self.jobs.pop(j.id, None)
        self._ended(j, "gone")
        self._settle(j)
        j.input.unlink(missing_ok=True)
        j.output.unlink(missing_ok=True)

    def _reattach(self, kind: str, label: str, same: dict, log) -> Job | None:
        """The job kept over a restart for this project, taken up by this thread, if it was made under the same
        MESH_RULES and inputs fingerprint as same's (or its own files give that fingerprint now: refingerprint, as how
        it's worked out may have changed since); any other kept for it is dropped (_drop())."""
        but = lambda s: {k: v for k, v in (s or {}).items() if k not in ("fingerprint", "parts")}  # noqa: E731
        ident = lambda s: {k: v for k, v in (s or {}).items() if k != "parts"}     # noqa: E731 - parts only say what changed
        with self.cond:
            unsure = [j for j in self.jobs.values() if j.owner == 0 and j.task == kind and j.label == label and j.lasting
                      and ident(j.same) != ident(same) and same.get("fingerprint") and but(j.same) == but(same)]
        again = {j.id for j in unsure if self.refingerprint(j) == same["fingerprint"]}      # (reads its files, so not under the lock)
        with self.cond:
            old = sorted((j for j in self.jobs.values() if j.owner == 0 and j.task == kind and j.label == label),
                         key=lambda j: j.created, reverse=True)
            mine = None
            for j in old:
                if mine is None and j.lasting and same.get("fingerprint") and (ident(j.same) == ident(same) or j.id in again):
                    mine = j
            if mine:
                mine.owner, mine.orphaned, mine.same = threading.get_ident(), None, dict(same)
                if mine.state == "queued":
                    mine.image = self.image() or mine.image     # it hasn't started: in this build's image
                mine.lines[:0] = [f"remote: taking up job {mine.id} from before the restart ({mine.state}"
                                  + (f" on {mine.machine_name}" if mine.state == "running" else "") + ")"] \
                    + [line for line in mine.steps.values() if line not in mine.lines] \
                    + ([mine.result_line] if mine.result_line and mine.result_line not in mine.lines else [])
        for j in old:
            if j is not mine:
                why = ("MESH_RULES changed" if (j.same or {}).get("rules") != same.get("rules") else
                       "what it's made from can't be told now" if not same.get("fingerprint") else "what it's made from changed")
                if why.endswith("changed") and (said := changed_parts((j.same or {}).get("parts"), same.get("parts"))):
                    why += f": {said}"
                log(f"remote: dropping job {j.id} from before the restart: {why}")
                self._drop(j)
        return mine

    def db(self) -> sqlite3.Connection:
        con = dbconn.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        return con

    def q(self, sql: str, *args, one: bool = False) -> list[dict] | dict | None:
        """Run a statement: its rows. A SELECT runs on a connection kept from an earlier one (dbconn.reading())."""
        with dbconn.reading(self.db_path, sqlite3.Row) if dbconn.READ_SQL.match(sql) else self.db() as con:
            rows = [dict(r) for r in con.execute(sql, args).fetchall()]
        return (rows[0] if rows else None) if one else rows

    # -- machines -------------------------------------------------------------------------------------------------
    def add(self, name: str) -> dict:
        """A new machine: {id, name, token}. The token is shown this once; only its hash is kept."""
        name = (name or "").strip()[:80]
        if not name:
            raise ValueError("give the machine a name")
        name = registration.unique_name(name, (r["name"] for r in self.q("SELECT name FROM machines")))
        mid, token = secrets.token_hex(4), "bmw_" + secrets.token_urlsafe(32)
        self.q("INSERT INTO machines(id,name,token_hash,created,token,status,approved) VALUES(?,?,?,?,?,?,?)", mid, name,
               registration.token_hash(token), time.time(), token, "approved", time.time())
        return {"id": mid, "name": name, "token": token}

    def register(self, token: str, name, ip: str, client: str = "") -> dict:
        """A machine's script registering the token it made: provisional until approved (registration.register()).
        The new machine goes to registered()."""
        rules = {**RULES, **self.rules()}
        before = self.machine(token)
        m = registration.register(self.q, "machines", token, name, ip, "machine", rules["registrations_per_address"],
                                  rules["max_waiting"], {"client": str(client)[:120]})
        if not before:
            self.registered(m)
        return m

    def approve(self, mid: str) -> dict | None:
        """A provisional machine approved: it gets work, and its climbs take what it made. None for one unknown or revoked."""
        return registration.approve(self.q, "machines", mid)

    def get(self, mid: str) -> dict | None:
        return self.q("SELECT * FROM machines WHERE id=?", mid, one=True)

    def token(self, mid: str) -> dict | None:
        """A machine's name and token, to show its command again: None for one unknown, and token None for one revoked,
        or added before tokens were kept."""
        m = self.q("SELECT id, name, token, revoked FROM machines WHERE id=?", mid, one=True)
        return m and {"id": m["id"], "name": m["name"], "token": None if m["revoked"] else m["token"]}

    def forget_gone(self, now: float | None = None) -> int:
        """Forget machines revoked or denied that never finished a job and registered over a day ago (registrations from
        an address are counted for a day by their rows), with their record of states and jobs; those that finished one
        stay, for the leaderboard and the record. How many went."""
        now = now or time.time()
        gone = [r["id"] for r in self.q("SELECT id FROM machines WHERE revoked IS NOT NULL AND COALESCE(done, 0)=0 AND "
                                        "created<? AND id NOT IN (SELECT machine_id FROM machine_jobs WHERE outcome='done' "
                                        "AND machine_id IS NOT NULL)", now - 86400)]
        for mid in gone:
            for table, column in (("machine_states", "machine_id"), ("machine_jobs", "machine_id"), ("machines", "id")):
                self.q(f"DELETE FROM {table} WHERE {column}=?", mid)
        return len(gone)

    def discard(self, mid: str) -> None:
        """Forget a machine just added that never connected, as when what was to run it couldn't be started."""
        if not self.q("SELECT 1 FROM machine_jobs WHERE machine_id=? LIMIT 1", mid):
            for table, column in (("machine_states", "machine_id"), ("machines", "id")):
                self.q(f"DELETE FROM {table} WHERE {column}=?", mid)
        else:
            self.revoke(mid)

    def reserve(self, mid: str, tasks: list[str] | None) -> dict:
        """Keep a machine for these kinds of job only (TASK_NAMES' keys), as for tests on a machine started for them, or
        with None for any again. A job it's on goes on. Returns its row."""
        if tasks is not None:
            tasks = sorted({str(t) for t in tasks})
            unknown = [t for t in tasks if t not in TASK_NAMES]
            if unknown:
                raise ValueError(f"no such kind of job: {', '.join(unknown)}")
        m = self.q("SELECT * FROM machines WHERE id=? AND revoked IS NULL", mid, one=True)
        if not m:
            raise ValueError("no such machine")
        self.q("UPDATE machines SET reserve=? WHERE id=?", json.dumps(tasks) if tasks is not None else None, mid)
        return {**m, "reserve": json.dumps(tasks) if tasks is not None else None}

    def send_first(self, mid: str, projects: list[str]) -> dict:
        """Send these projects' jobs to a machine first, as to try a new machine on chosen climbs: others take one only
        while it isn't there, couldn't take it, handed it back, or hasn't taken it within PREFER_WAIT (_waits_for()).
        An empty list sends none. Jobs already waiting are sent too. Returns its row."""
        m = self.q("SELECT * FROM machines WHERE id=? AND revoked IS NULL", mid, one=True)
        if not m:
            raise ValueError("no such machine")
        projects = list(dict.fromkeys(str(p) for p in projects if p))
        firsts = json.dumps(projects) if projects else None
        with self.db() as con:      # a project goes to one machine first: the last given it
            for r in con.execute("SELECT id, firsts FROM machines WHERE firsts IS NOT NULL AND id!=?", (mid,)).fetchall():
                kept = [p for p in _json(r[1]) or [] if p not in projects]
                con.execute("UPDATE machines SET firsts=? WHERE id=?", (json.dumps(kept) if kept else None, r[0]))
            con.execute("UPDATE machines SET firsts=? WHERE id=?", (firsts, mid))
        with self.cond:
            queued = [j for j in self.jobs.values() if j.state == "queued"]
        for j in queued:
            prefer = self._preferred(j.label)
            with self.cond:
                if j.prefer != prefer:
                    j.prefer = prefer
                    self._save(j)
        with self.cond:
            self.cond.notify_all()
        return {**m, "firsts": firsts}

    def _preferred(self, label: str) -> str | None:
        """The machine a job of this label is sent first (send_first()), if any."""
        if not self.project_of:
            return None
        try:
            pid = self.project_of(label)
        except Exception as e:  # noqa: BLE001 - it goes to any machine
            print(f"machines: which project {label!r} is of couldn't be told ({type(e).__name__}: {e})", flush=True)
            return None
        if not pid:
            return None
        return next((r["id"] for r in self.q("SELECT id, firsts FROM machines WHERE firsts IS NOT NULL AND revoked IS NULL")
                     if pid in (_json(r["firsts"]) or [])), None)

    def _waits_for(self, j: Job, mid: str) -> bool:
        """Whether a job is kept from this machine for the one it's sent first (Job.prefer): while that one is there,
        hasn't handed it back or been rested, could take it as it last asked, and PREFER_WAIT hasn't passed."""
        p = j.prefer
        if not p or p == mid or p in j.not_on or p in self.rested:
            return False
        now = time.time()
        if now - (j.queued_at or j.created) > PREFER_WAIT or self.seen.get(p, 0) <= now - CONNECTED:
            return False
        a = self.asked.get(p)
        return bool(a) and self._could_take(j, a)

    def revoke(self, mid: str, status: str | None = None) -> None:
        """Its token stops working at once, and what it was doing goes to another machine; what it made and is held
        goes. status "denied" for one never approved."""
        self.q("UPDATE machines SET revoked=?, token=NULL, status=COALESCE(?, status) WHERE id=?", time.time(), status, mid)
        for f in self.held.glob("*.json") if self.held.is_dir() else []:
            try:
                if json.loads(f.read_text()).get("machine") == mid:
                    f.with_suffix(".tar").unlink(missing_ok=True)
                    f.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        with self.cond:
            self.seen.pop(mid, None)
            for j in self.jobs.values():
                if j.machine == mid and j.state == "running":
                    self._requeue(j, f"remote: {j.machine_name} was revoked: waiting for another machine")

    def machine(self, token: str) -> dict | None:
        return self.q("SELECT * FROM machines WHERE token_hash=?", registration.token_hash(token), one=True)

    # -- what each machine is doing, as it changes --------------------------------------------------------------------
    def _state(self, m: dict, state: str, why: str | None = None) -> None:
        """Record a machine's state, if it changed (a new reason for the same state only replaces the reason), and log
        the change. A machine not heard from for more than CONNECTED was offline from then until now."""
        now = time.time()
        with self.cond:
            cur = self.q("SELECT rowid, state, start FROM machine_states WHERE machine_id=? AND end IS NULL ORDER BY start DESC LIMIT 1",
                         m["id"], one=True)
            last = m.get("last_seen")
            if cur and cur["state"] != "offline" and last and now - last > CONNECTED:     # it stopped asking a while
                self.q("UPDATE machine_states SET end=? WHERE rowid=?", last + CONNECTED, cur["rowid"])
                self.q("INSERT INTO machine_states VALUES(?,?,?,?,?)", m["id"], "offline", None, last + CONNECTED, None)
                cur = {"rowid": None, "state": "offline"}
            if cur and cur["state"] == state:
                if cur["rowid"]:
                    self.q("UPDATE machine_states SET why=? WHERE rowid=?", why, cur["rowid"])
                kind, (said, at) = re.sub(r"[\d.]+", "#", why or ""), self._said.get(m["id"], ("", 0.0))
                if why and kind != said and now - at > 600:
                    self._said[m["id"]] = (kind, now)
                    self.log(f"machines: {m['name']} still {state}: {why}")
                return
            self._said[m["id"]] = (re.sub(r"[\d.]+", "#", why or ""), now)
            self.q("UPDATE machine_states SET end=? WHERE machine_id=? AND end IS NULL", now, m["id"])
            self.q("INSERT INTO machine_states VALUES(?,?,?,?,?)", m["id"], state, why, now, None)
        self.log(f"machines: {m['name']} {state}" + (f": {why}" if why else ""))

    def sweep(self) -> None:
        """Mark machines that stopped asking as offline, from when they were last heard from (CONNECTED after it); and drop
        jobs kept over a restart that nothing took up in ORPHAN_AFTER."""
        now = time.time()
        with self.cond:
            stale = [j for j in self.jobs.values() if j.owner == 0 and j.orphaned and now - j.orphaned > ORPHAN_AFTER]
        for j in stale:     # kept over a restart, and no climb took it up
            self.log(f"machines: dropping {j.task} {j.label}, kept over a restart: nothing took it up in {ORPHAN_AFTER // 3600} h")
            if j.state == "done":       # its machine's work, finished: nothing came back for it
                redolog.note(j.task, j.label, f"kept over a restart, done, but nothing took it up in {ORPHAN_AFTER // 3600} h", j.machine_name)
            self._drop(j)
        for r in self.q("SELECT s.rowid, s.machine_id, m.name, m.last_seen FROM machine_states s JOIN machines m ON m.id=s.machine_id "
                        "WHERE s.end IS NULL AND s.state!='offline' AND COALESCE(m.last_seen, 0) < ?", now - CONNECTED):
            with self.cond:
                if self.seen.get(r["machine_id"], 0) > now - CONNECTED:
                    continue
                at = (r["last_seen"] or now) + CONNECTED
                self.q("UPDATE machine_states SET end=? WHERE rowid=?", at, r["rowid"])
                self.q("INSERT INTO machine_states VALUES(?,?,?,?,?)", r["machine_id"], "offline", None, at, None)
            self.log(f"machines: {r['name']} offline (not heard from since {time.strftime('%H:%M', time.localtime(r['last_seen'] or now))})")

    def shares(self, mid: str, since: float) -> dict:
        """The share of the time since `since` a machine spent in each state, {state: fraction}, with "hours", how much of
        it was recorded (from its first record on)."""
        took = self.spent(mid, since)
        total = sum(took.values())
        return {"hours": round(total / 3600, 1), **{k: round(v / total, 3) for k, v in took.items()}} if total else {"hours": 0}

    def spent(self, mid: str, since: float) -> dict[str, float]:
        """The seconds since `since` a machine spent in each state, as recorded; an open record of a machine since gone
        quiet counts as offline from CONNECTED after it was last heard from."""
        now = time.time()
        last = (self.q("SELECT last_seen FROM machines WHERE id=?", mid, one=True) or {}).get("last_seen") or 0
        took: dict[str, float] = {}
        for r in self.q("SELECT state, start, end FROM machine_states WHERE machine_id=? AND (end IS NULL OR end>?)", mid, since):
            start, end = max(r["start"], since), r["end"] or now
            if r["end"] is None and r["state"] != "offline" and now - last > CONNECTED:
                took["offline"] = took.get("offline", 0) + max(0.0, end - max(start, last + CONNECTED))
                end = max(start, last + CONNECTED)
            took[r["state"]] = took.get(r["state"], 0) + max(0.0, end - start)
        return took

    def changes(self, limit: int = 30) -> list[dict]:
        """The latest state changes, of all machines, newest first."""
        return self.q("SELECT s.machine_id AS machine, m.name, s.state, s.why, s.start FROM machine_states s "
                      "LEFT JOIN machines m ON m.id=s.machine_id ORDER BY s.start DESC LIMIT ?", limit)

    def current(self, mid: str) -> dict | None:
        return self.q("SELECT state, why, start FROM machine_states WHERE machine_id=? AND end IS NULL ORDER BY start DESC LIMIT 1",
                      mid, one=True)

    def held_why(self) -> str | None:
        """Why the machines there now aren't taking a job: each one's reason, if none of them is idle or working; None
        otherwise (or with none there)."""
        cut = time.time() - CONNECTED
        with self.cond:
            there = [mid for mid, t in self.seen.items() if t > cut]
        states = [(self.q("SELECT name FROM machines WHERE id=?", mid, one=True) or {}, self.current(mid)) for mid in there]
        if not states or any(not c or c["state"] != "held back" for _, c in states):
            return None
        return "; ".join(f"{m.get('name')} is held back ({c['why']})" for m, c in states)

    def waiting_for(self, gpu: bool, reserve: set[str] | None, machines: set[str], settled: float = 0.0) -> int:
        """How many queued jobs a new machine could take: one with a GPU or not, kept for reserve's kinds (None: any),
        that is these machines again (a spot instance AWS took back, started again: the jobs named for them count).
        Jobs for any machine count once queued settled seconds, so that one the machines here take at once doesn't."""
        now = time.time()
        with self.cond:
            return sum(1 for j in self.jobs.values() if j.state == "queued" and j.owner != 0
                       and (j.on in machines if j.on else now - (j.queued_at or j.created) >= settled)
                       and (reserve is None or j.task in reserve) and (gpu or j.task in CPU_TASKS)
                       and (not self.paused or j.task in DRAIN_TASKS))

    def repin(self, old: set[str], new: str) -> int:
        """Jobs waiting for one of these machines (Job.on) wait for this one instead: a spot instance's replacement."""
        n = 0
        with self.cond:
            for j in self.jobs.values():
                if j.on in old and j.state == "queued":
                    j.on = new
                    j.lines.append(f"remote: now for machine {new}, which took over from the one it was for")
                    self._save(j)
                    n += 1
            self.cond.notify_all()
        return n

    def busy(self, mid: str) -> bool:
        """Whether a machine has a job running."""
        with self.cond:
            return any(j.machine == mid and j.state == "running" for j in self.jobs.values())

    def connected(self) -> bool:
        """Whether a machine has asked for work or reported lately."""
        cut = time.time() - CONNECTED
        with self.cond:
            return any(t > cut for t in self.seen.values())

    def able(self, task: str) -> int:
        """How many machines in touch lately take this task: as they last said when asking for work, or, for one that
        hasn't asked since this server started (it's been on a job kept over the restart since), by the job it's on
        being of this task. Until Nov 29, 2026 those weren't counted until they next asked, so after a restart only as
        much beta was found at once as there were idle machines, while those jobs ran: half an hour, for some."""
        cut = time.time() - CONNECTED
        with self.cond:
            there = {i for i, t in self.seen.items() if t > cut}
            on = {j.machine for j in self.jobs.values() if j.state == "running" and j.task == task}
            said = sum(1 for i in there if i in self.takes and (self.takes[i] is None or task in self.takes[i]))
            # one on a job kept over the restart: as it said before it (Dec 7, 2026: without that, every machine busy
            # with bodies after a restart, meshes' copies were made here, and the jobs kept for them waited 24 h)
            kept = sum(1 for i in there - set(self.takes) if i in self._takes_kept and (self._takes_kept[i] is None or task in self._takes_kept[i]))
            return said + kept + len((there - set(self.takes) - set(self._takes_kept)) & on)

    def can(self, version: int) -> bool:
        """Whether a machine whose script is this version or newer (as it last said, "script N") has been in touch lately."""
        cut = time.time() - CONNECTED
        with self.cond:
            ids = [i for i, t in self.seen.items() if t > cut]
        for r in self.q(f"SELECT client FROM machines WHERE revoked IS NULL AND id IN ({','.join('?' * len(ids))})", *ids) if ids else []:
            m = re.search(r"script (\d+)", r["client"] or "")
            if m and int(m[1]) >= version:
                return True
        return False

    def _touch(self, m: dict, ip: str | None = None, client: dict | None = None) -> None:
        """A machine was heard from: asking for work (client), or about a job; a token's check doesn't count as being here."""
        now = time.time()
        with self.cond:
            self.seen[m["id"]] = now
        active = None if (client or {}).get("check") else now
        if client is not None:
            info = client.get("gpu_info")
            info = json.dumps(info)[:GPU_INFO_MAX] if isinstance(info, dict) else None
            self.q("UPDATE machines SET last_seen=?, active_at=COALESCE(?, active_at), last_ip=?, client=?, gpu=?, cpus=?, "
                   "gpu_name=COALESCE(?, gpu_name), gpu_info=COALESCE(?, gpu_info) WHERE id=?", now, active, ip,
                   str(client.get("client") or "")[:120], int(bool(client.get("gpu"))), _number(client.get("cpus")),
                   str(client["gpu_name"])[:80] if client.get("gpu_name") else None, info, m["id"])
            link = client.get("link") if isinstance(client.get("link"), dict) else {}
            up, down = _number(link.get("up")), _number(link.get("down"))
            if up or down:
                self.q("UPDATE machines SET up_bps=COALESCE(?, up_bps), down_bps=COALESCE(?, down_bps) WHERE id=?", up, down, m["id"])
            mem = _number(client.get("memory_gb"))
            if mem is not None:     # the most it's had free over MEM_WINDOW, as near as asks tell (most_memory())
                self.q("UPDATE machines SET mem_gb=?, mem_at=? WHERE id=? AND (mem_gb IS NULL OR mem_gb<=? OR mem_at<?)",
                       mem, now, m["id"], mem, now - MEM_WINDOW)
        else:
            self.q("UPDATE machines SET last_seen=?, active_at=? WHERE id=?", now, now, m["id"])
            # about a job it's running: working, if it was taken for offline (it asks nothing until the job ends, as after
            # this server restarted mid-job)
            with self.cond:
                doing = next((j for j in self.jobs.values() if j.machine == m["id"] and j.state == "running"), None)
            cur = self.current(m["id"]) if doing else None
            if doing and (not cur or cur["state"] != "working"):
                self._state({**m, "last_seen": now}, "working", doing.label)

    def bye(self, m: dict, why: str | None = None) -> None:
        """A machine's script stopped: it's gone, at once, for telling of it (presence.py). It still counts as there
        for CONNECTED, as one run again at once (--once, or restarted) takes the next job without waiting. why: what
        its script said as it stopped itself (scripts since Dec 23, 2026: no room to start, Docker not answering, an
        error it didn't expect; nothing when its owner stopped it): then it's offline from now, with that for the
        reason, and in trouble (_trouble()), as a service that starts it again each minute only stops again."""
        self.q("UPDATE machines SET bye_at=? WHERE id=?", time.time(), m["id"])
        why = _words(why)
        if why:
            self._state(m, "offline", f"its script stopped: {why}")
            self._trouble(m, f"its script stopped: {why}")

    def presence(self) -> list:
        """Tell of machines that came or went since (presence.sweep())."""
        return presence.sweep(self.q, "machines", lambda m: GONE_AFTER, self.came_went)

    # -- the machine's side ---------------------------------------------------------------------------------------
    def work(self, m: dict, ip: str, client: dict) -> dict:
        """What a machine asking for work is to do: {"job": ...}, the job it had if it lost track of it (it starts
        again), or the oldest waiting; or {"wait": seconds}. With "check" in client, only says whose token it is."""
        self._touch(m, ip, client)
        waiting = registration.provisional(m)
        allowed = not waiting or {**RULES, **self.rules()}["provisional_work"]
        if client.get("check"):
            return {"name": m["name"], "wait": POLL, "status": "provisional" if waiting else "approved", "may_work": allowed}
        if not allowed:
            self._state(m, "awaiting approval")
            return {"wait": APPROVAL_WAIT, "why": "waiting for approval by whoever runs this site", "provisional": True}
        tasks = client.get("tasks")     # what it takes (worker script 13 on): all, before; without a GPU, filtering alone
        tasks = {str(t) for t in tasks} if isinstance(tasks, list) else None
        with self.cond:     # a provisional machine takes only meshing, if anything
            self.takes[m["id"]] = ({"reconstruct"} & (tasks or {"reconstruct"})) if waiting else tasks
            if not waiting and reserved(m) is not None:     # kept for some kinds only: not counted for the others (able())
                self.takes[m["id"]] = reserved(m) & (tasks if tasks is not None else reserved(m))
            takes, before = self.takes[m["id"]], self._takes_kept.get(m["id"], ())
            self._takes_kept[m["id"]] = takes
        if takes != before:
            self.q("UPDATE machines SET takes=? WHERE id=?", json.dumps(None if takes is None else sorted(takes)), m["id"])
        if waiting and tasks is not None and "reconstruct" not in tasks:   # only meshing waits for approval, held
            self._state(m, "awaiting approval")
            return {"wait": APPROVAL_WAIT, "why": "waiting for approval by whoever runs this site: only approved machines filter photos, "
                                        "find beta or find sizes", "provisional": True}
        # one that runs jobs without Docker (worker script 52 on, --native): what it is, and the tools' versions it has
        native = client.get("native") if isinstance(client.get("native"), dict) else None
        if native:
            kind = str(native.get("platform") or "")[:40]
            tools = (self.native() or {}).get(kind)
            if not tools:
                why = f"this site has no tools for a machine like it ({kind}) to run jobs with, without Docker"
                self._state(m, "idle", why)
                return {"wait": APPROVAL_WAIT, "why": f"nothing for it: {why}"}
            has = native.get("tools") if isinstance(native.get("tools"), list) else []
            if tools["version"] not in has:    # it fetches them, and asks again
                # but one that says it couldn't (worker script 59 on: "unfetched", as where a version is deployed before
                # its build is published) carries on with the newest it has that this build's jobs still run with
                # (native.py's MAC_TOOLS_OLDEST), or waits, asking again; it tries the fetch again every half hour
                older = max((v for v in has if isinstance(v, int) and int(tools.get("oldest") or tools["version"]) <= v < tools["version"]),
                            default=None)
                if native.get("unfetched") != tools["version"]:
                    self._state(m, "idle", f"fetching the tools jobs run with (version {tools['version']})")
                    return {"wait": POLL, "why": f"it needs version {tools['version']} of the tools jobs run with", "tools": tools}
                if older is None:
                    why = f"it couldn't fetch version {tools['version']} of the tools jobs run with (not published yet?), and has none they'd run with"
                    self._state(m, "idle", why)
                    return {"wait": POLL * 4, "why": f"nothing for it: {why}"}
                tools = {**tools, "version": older}
        fault = str(client.get("gpu_fault") or "")[:200] or None     # worker script 39 on
        if fault != self._faults.get(m["id"]) and (fault or m["id"] in self._faults):
            if fault:
                self._faults[m["id"]] = fault
            else:
                self._faults.pop(m["id"], None)
            with self.db() as con:
                con.execute("UPDATE machines SET gpu_fault=? WHERE id=?", (fault, m["id"]))
            self.gpu_fault(m, fault)
        rest = self.rested.get(m["id"])
        if rest and (time.time() >= rest[0] or int(_number(client.get("version")) or 1) != rest[1]):
            self.rested.pop(m["id"], None)      # an hour on, or with another script, which may have put it right
            self.died.pop(m["id"], None)
            rest = None
        if rest:
            self._state(m, "held back", rest[2])
            return {"wait": POLL * 4, "why": f"held back: {rest[2]}", "held": True}
        parked = self.parked.get(m["id"])
        if parked and not self.busy(m["id"]):
            self._state(m, "held back", parked)
            return {"wait": POLL, "why": f"held back: {parked}", "held": True}
        held = str(client.get("held") or "")[:400]
        if held:    # its owner's work, or memory short: as its script says
            self._state(m, "held back", held)
            return {"wait": POLL, "why": f"held back: {held}", "held": True}
        short = client.get("short_tasks")     # memory short for a climb (worker script 32 on): only these meanwhile
        short = {str(t) for t in short} if isinstance(short, list) else None
        free = _number(client.get("gpu_free_mb")) if client.get("gpu") else None
        if client.get("gpu") and free is None:      # then no more than it has in all
            free = _number(client.get("gpu_total_mb"))
        # its script watches its GPU, but couldn't say what it has: as one asking at once as it starts (scripts before
        # 19), or nvidia-smi not saying. Given no new job then, rather than one of any size
        unknown = client.get("gpu") and free is None and "gpu_free_mb" in client
        now = time.time()
        with self.cond:
            mine = next((j for j in self.jobs.values() if j.machine == m["id"] and j.state == "running"), None)
            if mine:
                mine.lines.append(f"remote: {m['name']} started the job again")
                mine.out_size, mine.steps = None, {}
                mine.output.unlink(missing_ok=True)
                self._save(mine)
            elif unknown:
                why = "its GPU's memory isn't known yet (nvidia-smi didn't say)"
                self._state(m, "held back", why)
                return {"wait": POLL, "why": f"held back: {why}", "held": True}
            else:
                in_image = client.get("in_image")     # a machine that's itself a container of one image (vast.ai's)
                kept_for = reserved(m)
                asked = {"id": m["id"], "version": int(_number(client.get("version")) or 1), "in_image": in_image,
                         "native": self.image() if native else None,     # only jobs of this build, whose code it's given
                         "kept_for": kept_for, "waiting": waiting, "tasks": tasks, "short": short,
                         "memory_gb": _number(client.get("memory_gb")) or 0, "free": free, "total": _number(client.get("gpu_total_mb"))}
                self.asked[m["id"]] = asked
                could = [j for j in self.jobs.values() if self._could(j, asked)]
                if self.paused and not could:
                    self._state(m, "idle", self.paused)
                    return {"wait": POLL, "why": f"nothing for it: {self.paused}"}
                # a harvest's filtering first (short, and the server waits for it), then meshing, then beta and size;
                # but beta and size that have waited AGE_FIRST go ahead of meshing
                def rank(j):
                    aged = j.task in ("beta", "scale") and now - j.created > AGE_FIRST
                    return j.prefer != m["id"], j.task != "filter", j.prio, 0 if aged else 1 if j.task == "reconstruct" else 2, j.created
                total = _number(client.get("gpu_total_mb"))
                mine = min((j for j in could if free is None or gpu_need_on(j, total) <= free), key=rank, default=None)
                if not mine and could:      # none fits in the GPU memory free there now
                    least = min(gpu_need_on(j, total) for j in could)
                    if total is not None and total < least:     # nothing for it: not its owner's use, as held back is
                        kinds = " and ".join(sorted({TASK_NAMES.get(j.task, j.task) for j in could}))
                        kinds += " is" if len({j.task for j in could}) == 1 else " are"
                        why = (f"only {kinds} waiting, which may need {least / 1024:.1f} GB of GPU memory, "
                               f"more than its GPU has ({total / 1024:.1f} GB in all)")
                        self._state(m, "idle", why)
                        return {"wait": POLL, "why": f"nothing for it: {why}"}
                    why = f"its GPU has {free / 1024:.1f} GB free, and the next job may need {least / 1024:.1f} GB"
                    self._state(m, "held back", why)
                    return {"wait": POLL, "why": f"held back: {why}", "held": True}
                if not mine and native and any(j.state == "queued" and j.image != asked["native"] for j in self.jobs.values()):
                    why = "it runs this build's jobs, and those waiting are an earlier build's"
                    self._state(m, "idle", why)
                    return {"wait": POLL, "why": f"nothing for it: {why}"}
                if not mine and in_image and any(j.state == "queued" and j.image != in_image for j in self.jobs.values()):
                    why = f"it runs only in {in_image}, and the jobs waiting are for another image"
                    self._state(m, "idle", why)
                    return {"wait": POLL, "why": f"nothing for it: {why}"}
                if not mine:
                    try:
                        why = self.idle_why()
                    except Exception as e:      # only the reason is lost
                        why = f"(couldn't say why: {type(e).__name__})"
                    if kept_for is not None:
                        why = f"kept for {' and '.join(TASK_NAMES.get(t, t) for t in sorted(kept_for)) or 'nothing'}" + (f"; {why}" if why else "")
                    if short is not None:
                        why = f"taking only {', '.join(sorted(short))} for now ({str(client.get('short') or '')[:150]})" + (f"; {why}" if why else "")
                    self._state(m, "idle", why)
                    return {"wait": POLL, **({"why": f"nothing for it: {why}"} if why else {})}
                gpu = " (GPU)" if client.get("gpu") else ""
                mine.state, mine.machine, mine.machine_name, mine.taken = "running", m["id"], m["name"], now
                mine.machine_mem, mine.steps = _number(client.get("memory_gb")), {}
                link = client.get("link") if isinstance(client.get("link"), dict) else {}
                rates = [f"{_number(link.get(k)) / 1e6:.1f} MB/s {k}" for k in ("down", "up") if _number(link.get(k))]
                mine.lines.append(f"remote: {m['name']}{gpu} took it after {now - mine.created:.0f} s"
                                  + (f" (its link here lately: {', '.join(rates)})" if rates else ""))
                self._save(mine)
            mine.touched = now
            self.cond.notify_all()
            self.q("UPDATE machine_jobs SET machine_id=?, machine=?, taken=?, outcome=NULL WHERE id=?", m["id"], m["name"], now, mine.id)
            self._state(m, "working", mine.label)
            try:
                said = {k: str(v)[:300] for k, v in (self.describe(mine.task, mine.label) or {}).items() if k in ("what", "url") and v}
            except Exception:  # noqa: BLE001 - only the log's words are lost
                said = {}
            models = {name: self.model_files(name) for name in JOB_MODELS.get(mine.task, ())}
            if native:      # the code to run it with, which it fetches if it hasn't it (code_part())
                code = self.code()
                said["native"] = {"code": {"id": code[0], "size": len(code[1])}, "tools": tools["version"]}
            return {"job": {"id": mine.id, "image": mine.image if client.get("gpu") else mine.cpu_image or self.cpu_image(mine.image),
                            "internet": mine.internet, "size": mine.size, "part": PART_MAX, "task": mine.task, **said,
                            **({"models": models} if models else {})}}

    def _could(self, j: Job, a: dict) -> bool:
        """Whether a machine that asked for work saying a (work()'s) could take this job, but for its GPU's memory."""
        return (j.state == "queued" and j.version <= a["version"] and j.owner != 0
                and (not j.on or j.on == a["id"]) and (a["kept_for"] is None or j.task in a["kept_for"])
                and (not a["in_image"] or j.image == a["in_image"]) and (not a.get("native") or j.image == a["native"])
                and (not a["waiting"] or j.task == "reconstruct") and (a["tasks"] is None or j.task in a["tasks"])
                and (a["short"] is None or j.task in a["short"])
                and (not j.mem_gb or a["memory_gb"] >= j.mem_gb) and a["id"] not in j.not_on
                and (not self.paused or j.task in DRAIN_TASKS)     # paused: only short jobs, as a harvest's filtering
                and not self._waits_for(j, a["id"]))

    def _give_way(self, j: Job) -> bool:
        """Whether a YIELDING job is to give way to another more urgent (of a lower prio) its machine could take (as it
        last asked for work), which has waited YIELD_AFTER seconds: queued again, if so."""
        a = self.asked.get(j.machine or "")
        if j.task not in YIELDING or not a:
            return False
        now = time.time()
        other = next((o for o in self.jobs.values() if o.task not in YIELDING and o.prio < j.prio and now - (o.queued_at or o.created) >= YIELD_AFTER
                      and self._could(o, a) and (a["free"] is None or gpu_need_on(o, a["total"]) <= a["free"])), None)
        if not other:
            return False
        self._ended(j, "gave way")
        self._requeue(j, f"remote: {j.machine_name} left it for {TASK_NAMES.get(other.task, other.task)} that was waiting: "
                         "waiting for a machine with nothing else to do")
        return True

    def _mine(self, m: dict, job_id: str) -> Job:
        j = self.jobs.get(job_id)
        if not j or j.machine != m["id"] or j.state != "running":
            raise LookupError("that job isn't yours now: it was stopped, or given to another machine")
        return j

    def model_files(self, name: str) -> list[list]:
        """A model's files (JOB_MODELS) as a machine is told of them: [[path in its folder, bytes]], sorted."""
        d = (self.models / name) if self.models else None
        if not d or not d.is_dir():
            return []
        return sorted([str(f.relative_to(d)), f.stat().st_size] for f in d.rglob("*") if f.is_file() and not f.name.startswith("."))

    def code(self) -> tuple[str, bytes]:
        """This server's job code (CODE_DIR), packed for machines that run jobs without Docker: its SHA-256, which
        names it, and the pack itself (pack_code()). Made once: the code a running server has doesn't change."""
        with self.cond:
            if self._code is None:
                blob = pack_code(CODE_DIR)
                self._code = hashlib.sha256(blob).hexdigest(), blob
            return self._code

    def code_part(self, m: dict, name: str, offset: int) -> bytes:
        """A part of the job code's pack, from offset: only this server's own (code()), by its name."""
        have, blob = self.code()
        if name != have:
            raise LookupError("that isn't this server's code now: ask for work again")
        if not 0 <= offset <= len(blob):
            raise ValueError(f"offset {offset} is outside the {len(blob)} bytes")
        self._touch(m)
        return blob[offset:offset + PART_MAX]

    def model_part(self, m: dict, name: str, rel: str, offset: int) -> bytes:
        """A part of a model's file, from offset, for an approved machine whose kinds of job need it."""
        if registration.provisional(m):
            raise LookupError("models are for approved machines")
        if name not in {n for names in JOB_MODELS.values() for n in names} or rel not in {f for f, _ in self.model_files(name)}:
            raise LookupError("no such model file")
        path = self.models / name / rel
        size = path.stat().st_size
        if not 0 <= offset <= size:
            raise ValueError(f"offset {offset} is outside the {size} bytes")
        self._touch(m)
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read(PART_MAX)
        self.q("UPDATE machines SET sent_bytes=COALESCE(sent_bytes, 0)+? WHERE id=?", len(data), m["id"])
        return data

    def input(self, m: dict, job_id: str, offset: int) -> bytes:
        """A part of a job's photos and masks (a tar), from offset."""
        with self.cond:
            j = self._mine(m, job_id)
            j.touched = time.time()
        self._touch(m)
        if not 0 <= offset <= j.size:
            raise ValueError(f"offset {offset} is outside the {j.size} bytes")
        try:
            with open(j.input, "rb") as f:
                f.seek(offset)
                data = f.read(PART_MAX)
        except FileNotFoundError:   # the climb was stopped meanwhile
            raise LookupError("that job isn't yours now: it was stopped, or given to another machine") from None
        self.q("UPDATE machines SET sent_bytes=COALESCE(sent_bytes, 0)+? WHERE id=?", len(data), m["id"])
        return data

    def report(self, m: dict, job_id: str, lines: list) -> dict:
        """Lines a job printed, which the climb's log follows; also how a machine says it's still at it."""
        if not isinstance(lines, list) or len(lines) > MAX_LINES:
            raise ValueError(f"a list of at most {MAX_LINES} lines")
        with self.cond:
            j = self._mine(m, job_id)
            if self._give_way(j):
                raise LookupError("that job isn't yours now: it gave way to other work waiting")
            # a line of up to 2000 characters, but a result whole: one naming every file of a job's out/ (a mesh's
            # textures grouped by place, 53 of them for The Crack V4) was cut short, so its job "ended without a mesh"
            new = [str(line)[:RESULT_MOST if str(line).startswith("@@result ") else 2000] for line in lines]
            j.lines.extend(new)
            j.touched = time.time()
            self.cond.notify_all()
            got = next((line for line in reversed(new) if line.startswith("@@result ")), None)
            if got and j.lasting:   # for whoever takes it up, should the server restart before it's collected
                j.result_line = got
            fresh = False
            for line in new:
                if line.startswith(("@@progress ", "@@times ")):
                    key = " ".join(line.split(" ", 2)[:2])
                    fresh |= key not in j.steps
                    j.steps[key] = line
            if j.lasting and (got or fresh or (j.steps and time.time() - j.steps_saved > STEPS_SAVE)):
                self._save(j)
        said = next((line.split()[1:3] for line in reversed(new) if line.startswith("@@cpu ")), None)
        cpu = _number(said[0]) if said else None
        if cpu is not None:
            peak = _number(said[1]) if len(said) > 1 else None
            self.q("UPDATE machine_jobs SET cpu_seconds=?, peak_mb=? WHERE id=?", max(0.0, cpu), peak, job_id)
        self._touch(m)
        return {"ok": True}

    def asks(self, m: dict) -> dict:
        """What the server asks of a machine with any answer: its diagnostics, while asked for and not yet sent."""
        asked = m.get("diag_asked")
        return {"diagnostics": True} if asked and asked > time.time() - DIAG_PATIENCE and (m.get("diag_at") or 0) < asked else {}

    def ask_diagnostics(self, mid: str) -> dict | None:
        """Ask a machine for its diagnostics (the admin page): it sends them with its next contact, within POLL
        seconds while it waits for work, or with its next lines of a job's log."""
        m = self.get(mid)
        if not m or m["revoked"]:
            return None
        self.q("UPDATE machines SET diag_asked=? WHERE id=?", time.time(), mid)
        return m

    def diagnostics(self, m: dict, body: dict) -> dict:
        """A machine's diagnostics, as its script sends them when asked (its fixed set: bouldermesh_worker.py's
        Worker.diagnostics()), or that its owner turned them off; kept, the last only, to show on the admin page."""
        report = body.get("report") if isinstance(body.get("report"), dict) else {"declined": str(body.get("declined") or "sent nothing")[:200]}
        self.q("UPDATE machines SET diag=?, diag_at=? WHERE id=?", json.dumps(report)[:DIAG_MAX], time.time(), m["id"])
        self._touch(m)
        return {"ok": True}

    def diagnostics_of(self, mid: str) -> dict | None:
        """The last diagnostics a machine sent, and when they were asked for and came."""
        m = self.get(mid)
        if not m:
            return None
        try:
            report = json.loads(m.get("diag") or "null")
        except ValueError:
            report = {"unreadable": (m.get("diag") or "")[:2000]}
        return {"name": m["name"], "asked": m.get("diag_asked"), "at": m.get("diag_at"), "report": report,
                "gpu_info": _json(m.get("gpu_info"))}

    def received(self, m: dict, job_id: str) -> int:
        with self.cond:
            j = self._mine(m, job_id)
            return j.output.stat().st_size if j.out_size is not None and j.output.exists() else 0

    def part(self, m: dict, job_id: str, offset: int, size: int, body: bytes) -> int:
        """Add a part of a job's results (a tar of out/ and masks/) at offset, of size bytes in all; how much has come.

        Raises:
            LookupError: not this machine's job now.
            ValueError: too big, or more than size.
            OffsetError: not where the file has got to.
        """
        with self.cond:
            self._mine(m, job_id)
            lock = self._part_locks.setdefault(job_id, threading.Lock())
        with lock:      # a job's parts one at a time; the board's lock only while it's checked, not while it's written
            with self.cond:
                j = self._mine(m, job_id)
                if not 0 < size <= MAX_OUTPUT:
                    raise ValueError(f"results of up to {MAX_OUTPUT // 2**30} GB")
                if j.out_size is not None and j.out_size != size:
                    raise ValueError("that's another file than the one being sent")
                have = j.output.stat().st_size if j.out_size is not None and j.output.exists() else 0
                if offset != have:
                    raise OffsetError(have)
                if have + len(body) > size:
                    raise ValueError("more than the size it was started with")
                if j.out_size is None:
                    j.output.unlink(missing_ok=True)
                    j.out_size = size
                    self._save(j)
                # opened here: should the job be taken from it meanwhile, its file let go of, this writes to that and
                # not to a new one in its place, which the next machine's results would follow
                out = open(j.output, "ab")
            try:
                # up to PART_MAX: written under the board's lock, it held every machine and the Jobs tab for seconds
                # while the disk was slow (Dec 7, 2026)
                out.write(body)
            finally:
                out.close()
            with self.cond:
                j.touched = time.time()
        self._touch(m)
        self.q("UPDATE machines SET got_bytes=COALESCE(got_bytes, 0)+? WHERE id=?", len(body), m["id"])
        return have + len(body)

    def finish(self, m: dict, job_id: str, report: dict) -> dict:
        """How a job ended: {"status": "ok"} once its results have all come, "failed" with "error" (its last line),
        or "released" when the machine stopped before finishing, for another machine to take it."""
        status = report.get("status")
        more = HANDED_BACK_MEM.search(str(report.get("error") or "")) if status not in ("ok", "released") else None
        if more:
            return self._handed_back_mem(m, job_id, float(more[1]), str(report.get("error")))
        if status not in ("ok", "released") and HANDED_BACK_OTHER.search(str(report.get("error") or "")):
            with self.cond:     # for another machine, while few have handed it back and there's another to take it
                j = self._mine(m, job_id)
                other = len(j.not_on) + 1 < OTHER_MOST and any(
                    mid != m["id"] and mid not in j.not_on and j.version <= a["version"] and (a["tasks"] is None or j.task in a["tasks"])
                    for mid, a in self.asked.items())
            if other:
                return self._handed_back_mem(m, job_id, 0.0, str(report.get("error")), other=True)
        if status not in ("ok", "released"):
            again = self._died_at_once(m, job_id, str(report.get("error") or ""))
            if again:
                return again
        elif status == "ok":
            self.died.pop(m["id"], None)
            self.gave_back.pop(m["id"], None)
        with self.cond:
            j = self._mine(m, job_id)
            if status == "released":
                why, held = _words(report.get("why")), (time.time() - j.taken if j.taken else None)
                task, label = j.task, j.label
                self._ended(j, "released", why)
                self._requeue(j, f"remote: {j.machine_name} stopped before finishing{f' ({why})' if why else ''}: "
                                 "waiting for another machine")
                self._gave_back(m, task, label, held, why, bool(report.get("stopped")))
                return {"ok": True}
            back = HANDED_BACK.search(str(report.get("error") or "")) if status != "ok" and j.task == "reconstruct" else None
            if back:        # VGGT needed after all, and its GPU too small for it, or short of memory: for one with room
                j.gpu_mb = j.gpu_least = max(j.gpu_mb, int(back[1]))
                self._ended(j, "handed back", str(report.get("error"))[:1000])
                self._requeue(j, f"remote: {j.machine_name} handed it back, as VGGT couldn't run there: waiting for a "
                                 f"machine with {j.gpu_mb / 1024:.1f} GB of GPU memory free")
                return {"ok": True}
            if status == "ok":
                if j.out_size is None or not j.output.exists() or j.output.stat().st_size != j.out_size:
                    raise ValueError("the results haven't all come: send the rest first")
                j.state = "done"
            else:
                j.state, j.error = "failed", str(report.get("error") or "failed on the machine")[:1000]
            self.cond.notify_all()
            self._ended(j, j.state, j.error)
            self._save(j)
            gpu = report.get("gpu") if isinstance(report.get("gpu"), dict) else {}
            busy = _number(gpu.get("busy_seconds"))
            if busy is not None:    # its share of the machine's GPU while it ran (the script's GpuWatch, from version 10)
                self.q("UPDATE machine_jobs SET gpu_busy=?, gpu_name=? WHERE id=?", max(0.0, busy), str(gpu.get("name") or "")[:80] or None, j.id)
        col = "done" if status == "ok" else "failed"
        self.q(f"UPDATE machines SET {col}={col}+1 WHERE id=?", m["id"])
        if status == "ok":
            self._trouble(m, None)
        return {"ok": True}

    def _gave_back(self, m: dict, task: str, label: str, held: float | None, why: str | None, stopped: bool = False) -> None:
        """A machine gave a job back, held seconds after taking it: it isn't working on it now, whatever it last asked
        (its state said "working" until it next asked, for days where each job went back within seconds). Unless its
        owner or its service stopped its script (stopped), or a script that says no reason (one from before Dec 23,
        2026) held it longer than GAVE_BACK_WITHIN, which is taken for the same, it's counted against the machine:
        GAVE_BACK_MOST in a row with none finished between and it's given nothing for GAVE_BACK_REST, or until its
        script changes, and is in trouble (_trouble()). The count stays until it finishes a job, so the first it gives
        back after a rest rests it again: one a rest, not one a minute."""
        took = "" if held is None else f" {held:.0f} s after taking it" if held < 600 else f" {held / 60:.0f} min after taking it"
        said = f"gave back {TASK_NAMES.get(task, task)} ({label}){took}"
        if stopped:
            return self._state(m, "idle", f"{said}: its script was stopped")
        if not why and (held is None or held > GAVE_BACK_WITHIN):
            return self._state(m, "idle", f"{said}, without saying why")
        why = why or "it didn't say why (an older script)"
        with self.cond:
            n = self.gave_back[m["id"]] = self.gave_back.get(m["id"], 0) + 1
            rest = n >= GAVE_BACK_MOST and m["id"] not in self.rested
            if rest:
                rested = (f"it gave back its last {n} jobs, with none finished between: given no more for "
                          f"{GAVE_BACK_REST // 60} min, or until its script changes")
                script = (self.asked.get(m["id"]) or {}).get("version") or (re.search(r"script (\d+)", m.get("client") or "") or [0, 0])[1]
                self.rested[m["id"]] = (time.time() + GAVE_BACK_REST, int(script), rested)
        if not rest:
            return self._state(m, "idle", f"{said}: {why}")
        self.log(f"machines: {m['name']} rested: {rested}")
        self._state(m, "held back", rested)
        self._trouble(m, f"the last of {n} jobs it gave back in a row, {TASK_NAMES.get(task, task)} ({label}){took}: {why}")

    def _trouble(self, m: dict, why: str | None) -> None:
        """A machine can't do its work (why: it gives back job after job, or its script stopped itself), or with None
        has finished a job again. Kept on its row (trouble, and since when) for the admin page until then; told
        (self.trouble) as it starts, again only if it's still so TROUBLE_AGAIN later, and once as it ends; and its
        diagnostics are asked for as it's told (asks()), for its own log of the moment, which has the reason where
        its script is one that doesn't say (one from before Dec 23, 2026)."""
        now = time.time()
        row = self.q("SELECT trouble, trouble_told FROM machines WHERE id=?", m["id"], one=True)
        if row is None or (why is None and not row["trouble"]):
            return
        if why is None:
            self.q("UPDATE machines SET trouble=NULL, trouble_at=NULL, trouble_told=NULL WHERE id=?", m["id"])
            self.log(f"machines: {m['name']} finished a job again, after: {row['trouble']}")
            return self.trouble(m, None)
        self.q("UPDATE machines SET trouble=?, trouble_at=COALESCE(trouble_at, ?) WHERE id=?", why[:2 * WHY_MAX], now, m["id"])
        if row["trouble"] and now - (row["trouble_told"] or 0) < TROUBLE_AGAIN:
            return
        self.q("UPDATE machines SET trouble_told=?, diag_asked=? WHERE id=?", now, now, m["id"])
        self.log(f"machines: {m['name']} is in trouble: {why}")
        self.trouble(m, why)

    def _ended(self, j: Job, outcome: str, error: str | None = None) -> None:
        """Keep how a job ended (done, failed, released by its machine, or gone: stopped here, or its machine lost),
        and log it with how long it took on its machine and how long it waited for one."""
        now = time.time()
        self._part_locks.pop(j.id, None)
        self.q("UPDATE machine_jobs SET ended=?, outcome=?, error=? WHERE id=? AND outcome IS NULL", now, outcome, error, j.id)
        if j.taken:
            self.log(f"machines: {j.machine_name} {outcome} {j.task} {j.label} in {(now - j.taken) / 60:.1f} min, "
                     f"after waiting {j.taken - j.created:.0f} s for a machine")
            if outcome == "done":
                self.ran[j.label] = (j.machine_name, (now - j.taken) / 60)
                while len(self.ran) > 1000:
                    self.ran.pop(next(iter(self.ran)))
            elif outcome != "failed":   # its machine's time lost: lost, released, given way, handed back, stopped here
                redolog.note(j.task, j.label, f"{outcome}" + (f": {error}" if error else ""), j.machine_name, (now - j.taken) / 60)

    def kept(self, task: str, label: str) -> list[Job]:
        """The jobs of this task and label kept over a restart that nothing has taken up yet, and that a machine is on
        or has done: work that taking them up keeps (newest first)."""
        with self.cond:
            return sorted((j for j in self.jobs.values() if j.owner == 0 and j.task == task and j.label == label and j.lasting
                           and j.state in ("running", "done")), key=lambda j: j.created, reverse=True)

    def running(self) -> list[dict]:
        """The jobs machines are on now, and those waiting for one: {id, task, label, state, machine, created, taken,
        owner (the thread waiting for it; 0 for one kept over a restart that nothing has taken up yet), lasting (whether
        it's kept over a restart, for its climb to take up again: Job.lasting), drop_at (when one kept over a restart is
        dropped, if nothing takes it up)}."""
        with self.cond:
            return [{"id": j.id, "task": j.task, "label": j.label, "state": j.state, "machine": j.machine_name,
                     "created": j.created, "taken": j.taken, "owner": j.owner, "lasting": j.lasting,
                     "drop_at": j.orphaned + ORPHAN_AFTER if j.owner == 0 and j.orphaned else None}
                    for j in self.jobs.values() if j.state in ("queued", "running")]

    def typical(self, task: str) -> float | None:
        """How long, in seconds, a machine has taken over the last 20 jobs of this task it finished (the median)."""
        rows = self.q("SELECT ended - taken AS s FROM machine_jobs WHERE task=? AND outcome='done' AND taken IS NOT NULL "
                      "ORDER BY ended DESC LIMIT 20", task)
        took = sorted(r["s"] for r in rows if r["s"] and r["s"] > 0)
        return took[len(took) // 2] if took else None

    def jobs_since(self, since: float) -> list[dict]:
        """The jobs made since `since`, oldest first: {id, task, label, machine, created, taken, ended, outcome, error}."""
        return self.q("SELECT * FROM machine_jobs WHERE created>? ORDER BY created", since)

    def hourly(self, force: bool = False) -> None:
        """Once an hour (or now, with force): a line for each machine heard from in it, of its time in each state and
        the jobs it ended."""
        hour = int(time.time() // 3600)
        if hour == self._hour and not force:
            return
        self._hour, now = hour, time.time()
        for m in self.q("SELECT id, name FROM machines WHERE revoked IS NULL AND COALESCE(last_seen, 0) > ?", now - 3600):
            mins = {k: v / 60 for k, v in self.spent(m["id"], now - 3600).items() if v > 0}
            if not mins:
                continue
            ended = self.q("SELECT outcome, COUNT(*) n FROM machine_jobs WHERE machine_id=? AND ended>? GROUP BY outcome", m["id"], now - 3600)
            jobs = ", ".join(f"{r['n']} {r['outcome']}" for r in ended)
            self.log(f"machines: {m['name']} in the last hour: " + ", ".join(f"{k} {v:.0f} min" if v >= 1 else f"{k} <1 min"
                                                                                   for k, v in mins.items() if v > 0)
                     + (f"; jobs {jobs}" if ended else "; no jobs"))

    def _died_at_once(self, m: dict, job_id: str, error: str) -> dict | None:
        """A job that failed within DIED_WITHIN of being taken, without a line of its own to say why (no "FAILED:": a
        crash, or a Python that couldn't start): its machine's trouble, not the job's. It's queued again for another
        machine, where one that could take it has asked for work and DIED_OTHERS haven't had it die so already;
        None otherwise, for it to fail as any does. Either way it's counted against the machine, which is rested
        (given nothing for DIED_REST, or until its script changes) once DIED_MOST have died so with none finished
        between and none ever finished: one that fails all it takes would otherwise take every job of a kind as it came, as the first Mac
        without Docker did with five harvests' filtering in ten minutes (Dec 9, 2026)."""
        with self.cond:
            j = self._mine(m, job_id)
            if "FAILED:" in error or j.taken is None or time.time() - j.taken > DIED_WITHIN:
                return None
            n = self.died[m["id"]] = self.died.get(m["id"], 0) + 1
            # only a machine that has never finished a job: one that has is set up right, and jobs dying at once on
            # it are more likely a fault of this build's that every machine has, which would rest them all
            if n >= DIED_MOST and m["id"] not in self.rested and not (m.get("done") or 0):
                why = (f"its last {n} jobs died within {DIED_WITHIN // 60} min of starting, with none finished between "
                       f"(the last: {error[-300:].strip()}): given no more for {DIED_REST // 60} min, or until its script changes")
                self.rested[m["id"]] = (time.time() + DIED_REST, int((self.asked.get(m["id"]) or {}).get("version") or 0), why)
                print(f"machines: {m['name']} rested: {why}", flush=True)
            others = len(j.not_on) < DIED_OTHERS and any(
                mid != m["id"] and mid not in j.not_on and mid not in self.rested and self._could_take(j, a)
                for mid, a in self.asked.items())
            if not others:
                return None
            j.not_on.append(m["id"])
            self._ended(j, "handed back", error[:1000])
            self._requeue(j, f"remote: it died at once on {j.machine_name} ({error[-200:].strip()}): waiting for another machine")
        self.q("UPDATE machines SET failed=failed+1 WHERE id=?", m["id"])
        return {"ok": True}

    def _could_take(self, j: Job, a: dict) -> bool:
        """Whether a machine that last asked for work saying a could take this job once it's queued again."""
        return (j.version <= a["version"] and (a["tasks"] is None or j.task in a["tasks"])
                and (a["kept_for"] is None or j.task in a["kept_for"]) and (not j.on or j.on == a["id"])
                and (not a["in_image"] or j.image == a["in_image"]) and (not a.get("native") or j.image == a["native"])
                and (not j.mem_gb or a["memory_gb"] >= j.mem_gb))

    def _handed_back_mem(self, m: dict, job_id: str, need: float, error: str, other: bool = False) -> dict:
        """A reconstruction its machine handed back for one with need GB of memory free, as a tool was killed for memory
        there (pipeline.NeedsMoreMemory): queued again for such a machine, with what it had done (checkpoint.py), if
        that came whole, added to its input for that machine to carry on from. other: handed back instead for a
        machine other than this one, where a step failed that may not there (pipeline.NeedsAnotherMachine)."""
        with self.cond:
            j = self._mine(m, job_id)
            whole = j.out_size is not None and j.output.exists() and j.output.stat().st_size == j.out_size
        size = None
        if whole:       # (not under the lock: a few GB copied, while the job is still this machine's, which no one else takes)
            try:
                size = checkpoint.attach(j.output, j.input)
            except (OSError, tarfile.TarError) as e:
                j.lines.append(f"remote: what {m['name']} had done couldn't be kept ({type(e).__name__}: {e}): the next machine starts again")
        with self.cond:
            j = self._mine(m, job_id)
            if size:    # only for a script that takes it in a job's input
                j.size, j.version = size, max(j.version, CHECKPOINT_VERSION)
            j.mem_gb = max(j.mem_gb, need)
            if other:
                j.not_on.append(m["id"])
            self._ended(j, "handed back", error[:1000])
            self._requeue(j, f"remote: {j.machine_name} handed it back, as "
                             + ("a step failed there that may not on another machine: waiting for another" if other else
                                f"it ran out of memory: waiting for a machine with {j.mem_gb:.0f} GB of memory free")
                             + (", to carry on from what it had done" if size else ", to start again"))
        return {"ok": True}

    def _requeue(self, j: Job, note: str) -> None:
        j.state, j.machine, j.machine_name, j.taken, j.out_size, j.result_line = "queued", None, None, None, None, None
        j.queued_at = time.time()
        j.steps = {}
        j.output.unlink(missing_ok=True)
        j.lines.append(note)
        self._save(j)
        self.cond.notify_all()

    # -- the climb's side: what compute.RemoteExecutor does, for these machines ---------------------------------------
    def reconstruct(self, images: Path, work: Path, out_dir: Path, log, use_gpu: bool = True, internet: bool = False,
                    tracker=None, same: dict | None = None, add_to: Path | None = None, kept: Path | None = None,
                    hold: bool = False, carry: list[str] | None = None, skip_unplaced: bool = False) -> tuple[Path, bool]:
        """Reconstruct a project's photos on a machine that connects here: what pipeline.reconstruct does, there.

        Args:
            images: the project's photos/, next to its masks/, which go too and come back with new ones.
            add_to: a folder of a mesh's kept reconstruction and features, sent as kept/: the photos its model lacks are
                added to it there (pipeline.reconstruct()'s add_to), from a machine's script of version 29 on.
            kept: a folder of a mesh's kept reconstruction, sent as kept/ with "kept_cameras" in task.json: its cameras
                are taken as they were there (pipeline.reconstruct()'s kept), likewise.
            carry: the photos an older version of kept's mesh was made from, sent in task.json: densified alone there,
                and what that gives carried over (pipeline.reconstruct()'s carry), by a machine whose image has it.
            skip_unplaced: with add_to, sent as task.json's unplaced_ok: an add there that places none of its photos
                makes nothing (pipeline.reconstruct()'s skip_unplaced), and incremental.NothingPlaced is raised here, its
                masks taken. A machine whose image hasn't it makes the mesh again, as before.
            hold: as task()'s: its results stay kept, the job done over a restart, until let_go(out_dir), which the
                caller calls once it has noted the mesh made (a restart before then takes the job up again).
            same: {"rules": MESH_RULES, "fingerprint": its inputs' fingerprint (meshinputs.py), or None if unknown}: the
                job is kept over a restart, and one kept from before it for this project is taken up if made under
                the same (_reattach()), and dropped otherwise. Without it, nothing is kept or taken up.

        Returns:
            The mesh file and whether it's a demo, as pipeline.reconstruct does.

        Raises:
            compute.ComputeUnavailable: no machine has been in touch lately, or the one doing it went quiet.
            incremental.NothingPlaced: as above.
        """
        project = images.parent
        files = {part: project / part for part in ("photos", "masks") if (project / part).is_dir()}
        for given in (add_to, kept):
            if given is not None and given.is_dir():
                files["kept"] = given
        made = self._take_held(project, files, log)
        if made:
            result, tar = made
            back = Path(tempfile.mkdtemp(prefix="bm-remote-", dir=project))
            try:
                safe_extract(tar, back, TOP)
                mesh = compute.take_results(back, out_dir, project, result)
            finally:
                shutil.rmtree(back, ignore_errors=True)
                tar.unlink(missing_ok=True)
                tar.with_suffix(".json").unlink(missing_ok=True)
            return mesh, bool(result.get("demo"))
        mapper = meshopts.given()     # an area's settings for COLMAP's mapper, sent as task.json
        args = {"internet": internet, **({"mapper": mapper} if mapper else {}), **({"kept_cameras": True} if "kept" in files and kept else {}),
                **({"carry": list(carry)} if carry else {}),
                **({"unplaced_ok": True} if skip_unplaced and "kept" in files and not kept else {})}
        most = self.most_memory()
        if most:    # for its machine to tell whether it's the biggest, before it makes the mesh coarser to fit (pipeline.py)
            args["most_memory_gb"] = round(most, 1)
        result, back, job = self._run("reconstruct", files, args, project.name, project, log, tracker,
                                      version=29 if "kept" in files else None, same=same, hold=hold)
        held = hold and job.lasting
        m = self.get(job.machine or "")
        if registration.provisional(m):     # held until its machine is approved
            shutil.rmtree(back, ignore_errors=True)
            self.held.mkdir(parents=True, exist_ok=True)
            shutil.move(job.output, self.held / f"{project.name}.tar")     # jobs/ can be on another disk (the system disk)
            (self.held / f"{project.name}.json").write_text(json.dumps({"machine": m["id"], "name": m["name"], "inputs": _inputs(files),
                                                                       "result": result, "made": time.time()}))
            raise compute.ComputeUnavailable(f"meshed on {m['name']}, which waits for approval: once it's approved on the admin page, "
                                             "this climb takes that mesh")
        try:
            safe_extract(job.output, back, TOP)
            mesh = compute.take_results(back, out_dir, project, result)
        except BaseException:
            if held:
                self._let_go(job)
            raise
        finally:
            shutil.rmtree(back, ignore_errors=True)
            if not held:
                job.output.unlink(missing_ok=True)
        if held:
            with self.cond:
                self._held[str(out_dir)] = job
        return mesh, bool(result.get("demo"))

    def _take_held(self, project: Path, files: dict[str, Path], log) -> tuple[dict, Path] | None:
        """What a provisional machine made for this project, once it's approved: (its result, the tar of it). None
        if there's none, or it was made from other photos, or its machine was turned down (then it goes).

        Raises:
            compute.ComputeUnavailable: its machine still waits for approval.
        """
        note, tar = self.held / f"{project.name}.json", self.held / f"{project.name}.tar"
        try:
            held = json.loads(note.read_text())
        except (OSError, ValueError):
            return None
        m = self.get(held.get("machine") or "")
        if not tar.exists() or not m or m.get("revoked") or held.get("inputs") != _inputs(files):
            tar.unlink(missing_ok=True)
            note.unlink(missing_ok=True)
            return None
        if registration.provisional(m):
            raise compute.ComputeUnavailable(f"meshed on {m['name']}, which waits for approval: once it's approved on the admin page, "
                                             "this climb takes that mesh")
        log(f"remote: taking what {m['name']} made before it was approved")
        return held["result"], tar

    def task(self, kind: str, files: dict[str, Path], args: dict, label: str, log, tracker=None,
             version: int | None = None, take_within: float | None = None, same: dict | None = None,
             on: str | None = None, cpu_image: str | None = None, mem_gb: float = 0.0, hold: bool = False) -> tuple[dict, Path]:
        """Run another kind of job (remote_job.py's --task: "beta", "scale", "filter", "splat", "repack" or "texture") on
        a machine that connects here.

        Args:
            files: what to send, by the name it has in the job's folder there (a file, or a folder and all in it).
            args: given to the job as task.json.
            label: what the admin page calls it.
            version: the oldest machines' script that does it, if newer than task.json needs.
            take_within: seconds a machine has to take it, else it's given up (ComputeUnavailable), as when one
                that could do it here instead is better than waiting.
            same: as reconstruct()'s, for a job kept over a restart and taken up again after it (LASTING's kinds).
            on: the id of the only machine that may take it (a test's), else any.
            cpu_image: the image it runs in on a machine without a GPU, if not cpu_image()'s choice (which for the
                machines' image is the slim one, without COLMAP or OpenMVS).
            mem_gb: the memory, in GB, a machine must say it has free to take it; 0: any.
            hold: a lasting job's results are kept (it stays done, to take up again after a restart) until the caller
                has put them in place and calls release() with the folder: a restart before then (the server killed
                as it took them in) doesn't lose hours of a machine's work, as Vanishing Point Boulder's texture was.

        Returns:
            What the job said it made, and a new folder holding its out/, which is the caller's to delete (with
            release(), if hold).

        Raises:
            compute.ComputeUnavailable: no machine has been in touch lately, the one doing it went quiet, or none took
                it within take_within.
        """
        self.files.mkdir(parents=True, exist_ok=True)
        result, back, job = self._run(kind, files, args, label, self.files, log, tracker, version, take_within, same,
                                      on=on, cpu_image=cpu_image, mem_gb=mem_gb, hold=hold)
        held = hold and job.lasting
        try:
            safe_extract(job.output, back, ("out",))
        except BaseException:
            shutil.rmtree(back, ignore_errors=True)
            if held:
                self._let_go(job)
            raise
        finally:
            if not held:
                job.output.unlink(missing_ok=True)
        if held:
            with self.cond:
                self._held[str(back)] = job
        return result, back

    def release(self, back: Path) -> None:
        """Done with what task(hold=True) gave in back, put in place or not: the folder deleted, and its job's results with
        it, which are no longer kept to take up again after a restart."""
        shutil.rmtree(back, ignore_errors=True)
        self.let_go(back)

    def let_go(self, key: Path) -> None:
        """The job held for key (task()'s folder, or reconstruct()'s out_dir) is no longer kept to take up again after a
        restart, nor its results; nothing if none is."""
        with self.cond:
            job = self._held.pop(str(key), None)
        if job is not None:
            self._let_go(job)

    def _let_go(self, job: "Job") -> None:
        self._settle(job)
        job.output.unlink(missing_ok=True)

    def _keep_kit(self, job: "Job", near: Path, log) -> Path | None:
        """What a machine sent back with a failure (worker script 63 on): its failed tools' kits (pipeline.failure_kit(),
        what each was given and its logs), kept in near's failed/ folder, the newest KITS_KEPT, to run them again
        elsewhere. None if none came whole."""
        try:
            if job.out_size is None or not job.output.exists() or job.output.stat().st_size != job.out_size:
                return None
            d = near / "failed"
            d.mkdir(parents=True, exist_ok=True)
            kept = d / f"{time.strftime('%Y%m%d-%H%M%S')}-{job.id}.tar"
            shutil.move(job.output, kept)
            for old in sorted(d.glob("*.tar"))[:-KITS_KEPT]:
                old.unlink()
            log(f"remote: what its failed tools were given, and their logs, kept to run again elsewhere: {near.name}/failed/{kept.name}")
            return kept
        except OSError as e:
            log(f"remote: what its failed tools were given couldn't be kept ({type(e).__name__}: {e})")
            return None

    def _run(self, kind: str, files: dict[str, Path], args: dict, label: str, near: Path, log, tracker,
             version: int | None = None, take_within: float | None = None, same: dict | None = None,
             on: str | None = None, cpu_image: str | None = None, mem_gb: float = 0.0, hold: bool = False) -> tuple[dict, Path, "Job"]:
        """Hand a job to a machine and follow it until it's done: its result, a new folder in near for its results,
        and the job, whose output (a tar) is the caller's to unpack and delete. With same (reconstruct()'s), one kept
        from before a restart is taken up instead, if made under the same. With hold, one that's done stays kept over
        a restart (its caller lets go of it: task()'s release())."""
        from progress import Tracker
        tracker = tracker or Tracker([])
        job = self._reattach(kind, label, same, log) if same is not None else None
        until = time.time() + 3 * POLL     # as just after a restart here, before machines have asked again
        if job is None:
            while not self.connected():
                if time.time() > until:
                    raise compute.ComputeUnavailable(f"no machine has asked this server for work in the last {CONNECTED // 60} minutes")
                self.jobctl.check()
                time.sleep(1)
            image = self.image()
            if not image:
                raise compute.ComputeUnavailable("set the Docker image the machines run on the admin page")
            job = self._new_job(kind, files, args, label, image, version, same, mem_need(near) if kind == "reconstruct" else mem_gb,
                                on=on, cpu_image=cpu_image)
            log(f"remote: {job.size / 1e6:.0f} MB ready for the machines that connect here, job {job.id}"
                + (f", for one with {job.mem_gb:.0f} GB of memory free" + (", as it was killed for memory before" if kind == "reconstruct" else "")
                   if job.mem_gb else ""))
        result, last, said, said_at = None, "", None, 0.0
        try:
            while True:
                with self.cond:
                    if not job.lines and job.state in ("queued", "running"):
                        self.cond.wait(1.0)
                    lines, job.lines = job.lines, []
                    state, touched = job.state, job.touched
                for line in lines:
                    result = compute.follow(line, tracker, log) or result
                    if not line.startswith(("@@", "remote: ")):
                        last = line or last
                self.jobctl.check()
                if state == "queued" and time.time() - said_at > 30:
                    said_at, why = time.time(), self.held_why()
                    if why and why != said:
                        log(f"remote: waiting: {why}")
                    said = why
                if state == "queued" and not self.connected() and time.time() > until:     # (a job kept over a restart may be taken up at once)
                    raise compute.ComputeUnavailable(f"no machine has asked this server for work in the last {CONNECTED // 60} minutes")
                if state == "queued" and take_within is not None and time.time() - (job.queued_at or job.created) > take_within:
                    raise NotTaken(f"no machine took it within {take_within / 60:.0f} min")
                if state == "running" and time.time() - touched > QUIET:
                    raise compute.ComputeUnavailable(f"lost {job.machine_name}: not heard from in {QUIET // 60} minutes")
                if state == "failed":
                    self._keep_kit(job, near, log)
                    if kind == "reconstruct" and OOM_SAID in (job.error or last) and job.machine_mem:
                        self._note_oom(near, job, log)
                    raise compute.job_failed(job.error or last)
                if state == "done":
                    break
            if not result:
                raise compute.job_failed(last)
            log(f"remote: {job.machine_name} finished in {(time.time() - job.taken) / 60:.0f} min")
            return result, Path(tempfile.mkdtemp(prefix="bm-remote-", dir=near)), job
        except BaseException:
            job.output.unlink(missing_ok=True)
            raise
        finally:
            with self.cond:     # a machine still on it hears it's gone the next time it reports
                self.jobs.pop(job.id, None)
                if job.state not in ("done", "failed"):
                    why = sys.exc_info()[1]
                    self._ended(job, "gone", str(why)[:300] if why else None)
            if not (hold and job.state == "done" and job.lasting):
                self._settle(job)
            job.input.unlink(missing_ok=True)

    def most_memory(self, but: str | None = None) -> float | None:
        """The most memory free, in GB, that any machine (but this one) has said it had over MEM_WINDOW, or None if none
        has said (scripts before 43)."""
        r = self.q("SELECT MAX(mem_gb) AS gb FROM machines WHERE mem_at>? AND revoked IS NULL AND id!=?",
                   time.time() - MEM_WINDOW, but or "", one=True)
        return r["gb"] if r else None

    def _note_oom(self, near: Path, job: Job, log) -> None:
        """A reconstruction killed for memory: its project's next goes only to a machine with MEM_MORE times the memory
        its machine had free, or the most any machine heard from lately has, if none has that much (MEM_FILE)."""
        now = time.time()
        most = self.most_memory(but=job.machine) or 0.0
        need = max(mem_need(near), min(job.machine_mem * MEM_MORE, most))
        if need <= job.machine_mem:
            return      # no machine has more: as before, on any
        (near / MEM_FILE).write_text(json.dumps({"gb": round(need, 1), "killed_on": job.machine_name, "had": job.machine_mem, "at": now}))
        log(f"remote: its next try goes to a machine with {need:.0f} GB of memory free ({job.machine_name} had {job.machine_mem:.0f} GB)")

    def _new_job(self, kind: str, files: dict[str, Path], args: dict, label: str, image: str, version: int | None = None,
                 same: dict | None = None, mem_gb: float = 0.0, on: str | None = None, cpu_image: str | None = None) -> Job:
        refused = sorted(n for n in files if Path(n).is_absolute() or ".." in Path(n).parts or
                         not Path(n).parts or Path(n).parts[0] not in JOB_HOLDS)
        if refused:
            raise ValueError(f"a {kind} job can't be given {refused[0]!r}: the machines' script lets a job hold only {', '.join(JOB_HOLDS)} (pullwork.JOB_HOLDS)")
        jid = secrets.token_hex(6)
        self.files.mkdir(parents=True, exist_ok=True)
        path = self.files / f"{jid}.in.tar"
        with tarfile.open(path, "w") as tar:
            for name, src in files.items():
                tar.add(src, arcname=name)
            told = kind != "reconstruct" or bool(args.get("mapper") or args.get("kept_cameras"))
            if told:
                data = json.dumps(args).encode()
                info = tarfile.TarInfo("task.json")
                info.size, info.mtime = len(data), time.time()
                tar.addfile(info, io.BytesIO(data))
        # a reconstruction sent task.json only goes to scripts that take one (version 2)
        listed = list(files["photos"].iterdir()) if "photos" in files and files["photos"].is_dir() else []
        photos = len(listed)
        # GPU SIFT's need for these photos' size: a GPU without it leaves most of them out (siftmem.py)
        sift = siftmem.need_mb(listed, bool(args.get("internet"))) if kind == "reconstruct" and not args.get("kept_cameras") else 0
        job = Job(id=jid, label=label, input=path, size=path.stat().st_size, internet=bool(args.get("internet")), image=image,
                  task=kind, version=max(2 if told else 1, version or 1), gpu_mb=max(gpu_need_mb(kind, photos), sift),
                  gpu_least=max(MESH_GPU_MB, sift) if kind == "reconstruct" else 0,
                  same=dict(same) if same and kind in LASTING else None, prio=getattr(_prio, "value", PRIO_OWNER), mem_gb=mem_gb,
                  on=on, cpu_image=cpu_image, prefer=self._preferred(label))
        if job.prefer:
            job.lines.append(f"remote: sent first to machine {job.prefer}, as its project's jobs are")
        with self.cond:
            self.jobs[jid] = job
        self.q("INSERT OR REPLACE INTO machine_jobs(id, task, label, created) VALUES(?,?,?,?)", jid, kind, label, job.created)
        self._save(job)
        return job

    # -- for the admin page ---------------------------------------------------------------------------------------
    def jobs_now(self, now: float | None = None) -> list[dict]:
        """The jobs, as state() has them, without reading what every machine has done: for callers wanting no more."""
        now = time.time() if now is None else now
        with self.cond:
            return [{"id": j.id, "project": j.label, "task": j.task, "state": j.state, "machine": j.machine_name, "machine_id": j.machine,
                     "prefer": j.prefer,
                     "minutes": round((now - (j.taken or j.created)) / 60, 1),
                     "kept": bool(j.owner == 0 and j.orphaned), "drop_at": j.orphaned + ORPHAN_AFTER if j.owner == 0 and j.orphaned else None}
                    for j in self.jobs.values()]

    def state(self) -> dict:
        now = time.time()
        with self.cond:     # re-entrant: the jobs and who's been seen as of one moment
            jobs = self.jobs_now(now)
            seen = dict(self.seen)
        machines, rules = [], {**RULES, **self.rules()}
        held = {}
        for f in self.held.glob("*.json") if self.held.is_dir() else []:
            try:
                mid = json.loads(f.read_text()).get("machine")
                held[mid] = held.get(mid, 0) + 1
            except (OSError, ValueError):
                pass
        for m in self.q("SELECT * FROM machines ORDER BY created"):
            doing = next((j for j in jobs if j["state"] == "running" and j["machine_id"] == m["id"]), None)
            waiting = registration.provisional(m)
            if m["revoked"]:
                status = "denied" if m.get("status") == "denied" else "revoked"
            elif waiting and not rules["provisional_work"]:
                status = "awaiting approval"
            elif seen.get(m["id"], 0) > now - CONNECTED:
                cur = self.current(m["id"])
                # (heard from lately, yet offline: its script said why it stopped as it went, bye())
                status = "working" if doing else "held back" if cur and cur["state"] == "held back" else \
                    "not connected" if cur and cur["state"] == "offline" else "waiting for work"
            else:
                status = "not connected"
            machines.append({"id": m["id"], "name": m["name"], "status": status, "last_seen": m["last_seen"], "address": m["last_ip"],
                             "token_kept": bool(m["token"]), "gpu_info": _json(m.get("gpu_info")),
                             "diag_at": m.get("diag_at"), "diag_asked": m.get("diag_asked"),
                             "trouble": {"why": m["trouble"], "since": m.get("trouble_at")} if m.get("trouble") else None,
                             "client": m["client"], "gpu": bool(m["gpu"]), "cpus": m["cpus"], "done": m["done"], "failed": m["failed"],
                             "reserve": sorted(reserved(m)) if reserved(m) is not None else None, "firsts": _json(m.get("firsts")) or [],
                             "mem_gb": m.get("mem_gb") if (m.get("mem_at") or 0) > now - MEM_WINDOW else None,
                             "job": doing, "provisional": waiting, "held": held.get(m["id"], 0), "created": m["created"],
                             "now": self.current(m["id"]), "day": self.shares(m["id"], now - 86400),
                             "week": self.shares(m["id"], now - 7 * 86400)})
        return {"machines": machines, "jobs": jobs, "changes": self.changes(),
                "connected": sum(m["status"] in ("working", "waiting for work", "held back") for m in machines)}


def _inputs(files: dict[str, Path]) -> list:
    """What a reconstruction is made from, to know a held one is still what its climb would make: each file's name and size."""
    out = []
    for name, src in sorted(files.items()):
        for f in sorted(src.rglob("*")) if src.is_dir() else [src]:
            if f.is_file():
                out.append([name + "/" + str(f.relative_to(src)) if src.is_dir() else name, f.stat().st_size])
    return out


def gpu_need_mb(kind: str, photos: int) -> int:
    """The GPU memory a job may need: for a reconstruction, VGGT's (vggt_place.need_mb()), its largest use, should
    COLMAP not place the photos; for the others, OTHER_GPU_MB."""
    if kind == "splat":
        return SPLAT_GPU_MB
    if kind in ("repack", "pack", "thumb", "bowl", "texture", "texturetest", "makers", "bake", "clean", "tiles", "gymlook"):   # the CPU's alone (makers: a GPU's if free)
        return 0
    if kind == "body":
        return BODY_GPU_MB
    if kind == "delight":
        return DELIGHT_GPU_MB
    if kind not in ("reconstruct", "abtest"):
        return OTHER_GPU_MB
    return vggt_place.need_mb(photos)


def gpu_need_on(j: Job, total: float | None) -> int:
    """The GPU memory free a job needs on a machine whose GPU has `total` in all: its gpu_mb, but only gpu_least (a
    reconstruction's but VGGT's) on a GPU too small for VGGT, which hands the job back if VGGT is needed after all."""
    return j.gpu_least if j.gpu_least and total is not None and total < j.gpu_mb else j.gpu_mb


HANDED_BACK = re.compile(r"needs_gpu_mb=(\d+)")
DIED_WITHIN = 120   # seconds from a job's being taken within which its failing with no "FAILED:" line is its machine's trouble
DIED_OTHERS = 2     # machines a job may die at once on and still go to another
DIED_MOST = 3       # such deaths on a machine, with no job finished between, that rest it
DIED_REST = 60 * 60     # seconds it's then given nothing (or until its script's version changes)
GAVE_BACK_WITHIN = 120      # seconds from a job's being taken within which a script that doesn't say why it gave it
                            # back (one from before Dec 23, 2026) is taken to have been unable to run it, not stopped
GAVE_BACK_MOST = 3          # jobs a machine gives back in a row, with none finished between, that rest it
GAVE_BACK_REST = 30 * 60    # seconds it's then given nothing (or until its script's version changes), each time
WHY_MAX = 600               # the most kept of a machine's reason for giving a job back, or for stopping
TROUBLE_AGAIN = 86400       # a machine still in trouble this long after it was told of is told of again
PREFER_WAIT = 2 * 60 * 60   # seconds a job waits for the machine it's sent first (Board.send_first()) while that one is busy
HANDED_BACK_OTHER = re.compile(r"needs_other_machine=1")    # ... for a machine other than this one (pipeline.NeedsAnotherMachine)
OTHER_MOST = 2      # machines that may hand a job back so before it fails: two failing the same way is the job's own trouble
HANDED_BACK_MEM = re.compile(r"needs_mem_gb=(\d+)")     # ... for a machine with this much memory free (pipeline.NeedsMoreMemory)     # in a reconstruction's error: handed back for a GPU this big


def _json(text: str | None):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def reserved(m: dict) -> set[str] | None:
    """The only kinds of job a machine (its row) is kept for (Board.reserve()), or None for any."""
    got = _json(m.get("reserve"))
    return {str(t) for t in got} if isinstance(got, list) else None


def _words(v, most: int = WHY_MAX) -> str | None:
    """What a machine's script said in its own words (why it gave a job back, why it stopped), on one line and no
    longer than most; None for nothing, or anything but text."""
    return " ".join(v.split())[:most] or None if isinstance(v, str) else None


def _number(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def safe_extract(tar_path: Path, dest: Path, top: tuple[str, ...]) -> None:
    """Unpack a tar from elsewhere: only files and folders, all under the given top-level folders."""
    with tarfile.open(tar_path) as tar:
        members = tar.getmembers()
        for t in members:
            parts = Path(t.name).parts
            if not (t.isfile() or t.isdir()) or not parts or parts[0] not in top or ".." in parts or Path(t.name).is_absolute():
                raise ValueError(f"the results hold something they shouldn't: {t.name!r}")
        tar.extractall(dest, members=members, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))


# ------------------------------------------------------------------------------------------- serving it
PAGE = """BoulderMesh: machines lent for reconstructions connect here: the script makes a token and registers it.
The script: {base}/worker/bouldermesh_worker.py
"""


def pack_code(folder: Path) -> bytes:
    """The jobs' code in folder (backend/) as a gzipped tar, under backend/, for a machine that runs jobs without Docker
    to unpack and run remote_job.py from: every file but caches and hidden ones, in order and without times or owners,
    so that the same code always packs to the same bytes, and its SHA-256 names it."""
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for f in sorted(folder.rglob("*")):
            rel = f.relative_to(folder)
            if not f.is_file() or f.is_symlink() or any(p.startswith(".") or p == "__pycache__" for p in rel.parts) \
                    or f.suffix in (".pyc", ".orig", ".rej"):
                continue
            info = tarfile.TarInfo(f"backend/{rel.as_posix()}")
            info.size, info.mode = f.stat().st_size, 0o755 if os.access(f, os.X_OK) else 0o644
            with open(f, "rb") as fh:
                tar.addfile(info, fh)
    return out.getvalue()


def handler_for(board: Board, log: Callable[[str], None]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "BoulderMeshWorkers"
        sys_version = ""
        timeout = 120

        def log_message(self, fmt, *args):
            pass

        def send(self, code: int, body: bytes, kind: str = "application/json", headers: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            # a little at a time: the socket's timeout is for each write whole, and a part of a job's input (PART_MAX)
            # written at once timed out on a link slower than PART_MAX in that time (Dec 3, 2026: 260 kB/s to hal's)
            view = memoryview(body)
            for at in range(0, len(body), WRITE_STEP):
                self.wfile.write(view[at:at + WRITE_STEP])

        def json(self, obj, code: int = 200) -> None:
            self.send(code, json.dumps(obj).encode())

        def who(self) -> dict | None:
            auth = self.headers.get("Authorization", "")
            m = board.machine(auth[7:].strip()) if auth.startswith("Bearer ") else None
            if not m:
                self.json({"error": "unknown token: run the script without --token, and it makes one and registers it"}, 401)
                return None
            if m["revoked"]:
                self.json({"error": "this machine was turned down by whoever runs this site" if m.get("status") == "denied" else
                           "this token no longer works"}, 403)
                return None
            return m

        def body(self, most: int) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= most:
                raise ValueError(f"a request of at most {most // 2**20} MB")
            return self.rfile.read(n)

        def handle_errors(self, fn) -> None:
            try:
                fn()
            except OffsetError as e:
                self.json({"error": str(e), "received": e.have}, 409)
            except LookupError as e:
                self.json({"error": str(e), "gone": True}, 409)
            except ValueError as e:
                self.json({"error": str(e)}, 400)
            except Exception as e:
                log(f"machines: error on {urlparse(self.path).path}: {type(e).__name__}: {e}")
                self.json({"error": "the server failed at that: try again later"}, 500)

        def do_GET(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            base = f"https://{self.headers.get('X-Forwarded-Host') or self.headers.get('Host') or 'this-site'}"
            if u.path in ("/worker", "/worker/"):
                return self.send(200, PAGE.replace("{base}", base).encode(), "text/plain; charset=utf-8")
            if u.path == "/worker/bouldermesh_worker.py" and SCRIPT.exists():
                try:    # someone fetching the script (or a copy updating itself, which the server tells apart)
                    board.downloaded(script_fetch(self))
                except Exception as e:  # noqa: BLE001 - telling of it mustn't stop the download
                    log(f"machines: telling of a download failed: {type(e).__name__}: {e}")
                return self.send(200, SCRIPT.read_bytes(), "text/x-python; charset=utf-8",
                                 {"Content-Disposition": 'attachment; filename="bouldermesh_worker.py"'})
            got = re.fullmatch(r"/worker/api/models/([a-z0-9][a-z0-9-]{0,63})/([A-Za-z0-9_./-]{1,600})", u.path)
            if got:     # a model a job needs (JOB_MODELS), a part at a time
                who = self.who()
                if who:
                    self.handle_errors(lambda: self.send(200, board.model_part(who, got[1], got[2], int((qs.get("offset") or ["0"])[0] or 0)),
                                                         "application/octet-stream"))
                return
            got = re.fullmatch(r"/worker/api/code/([0-9a-f]{64})", u.path)
            if got:     # the jobs' code, for a machine that runs them without Docker
                who = self.who()
                if who:
                    self.handle_errors(lambda: self.send(200, board.code_part(who, got[1], int((qs.get("offset") or ["0"])[0] or 0)),
                                                         "application/octet-stream"))
                return
            m = re.fullmatch(r"/worker/api/jobs/([0-9a-f]{12})/(input|output)", u.path)
            if not m:
                return self.json({"error": "not found"}, 404)
            who = self.who()
            if not who:
                return

            def get():
                if m[2] == "input":
                    return self.send(200, board.input(who, m[1], int((qs.get("offset") or ["0"])[0] or 0)), "application/octet-stream")
                self.json({"received": board.received(who, m[1])})

            self.handle_errors(get)

        def register(self) -> None:
            """A script registering the token it made (the Authorization header's), with its name if it gave one."""
            auth = self.headers.get("Authorization", "")
            try:
                body = json.loads(self.body(2**16) or b"{}")
                if int(body.get("version") or 0) < CLIENT_VERSION:
                    return self.json(registration.too_old(SCRIPT, "/worker/"), 426)
                m = board.register(auth[7:].strip() if auth.startswith("Bearer ") else "", body.get("name"), _client_ip(self),
                                   str(body.get("client") or ""))
            except registration.Refused as e:
                return self.json({"error": str(e)}, e.code)
            except ValueError as e:
                return self.json({"error": str(e)}, 400)
            if m["revoked"]:
                return self.json({"error": "this token no longer works"}, 403)
            waiting = registration.provisional(m)
            log(f"machines: {m['name']} registered from {_client_ip(self)}" if waiting else f"machines: {m['name']} registered again")
            self.json({"id": m["id"], "name": m["name"], "status": "provisional" if waiting else "approved",
                       "may_work": not waiting or {**RULES, **board.rules()}["provisional_work"]})

        def do_POST(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            if u.path == "/worker/api/register":
                return self.register()
            who = self.who()
            if not who:
                return

            def post():
                if u.path == "/worker/api/bye":     # its script stopped
                    try:
                        said = json.loads(self.body(2**16) or b"{}")
                    except ValueError:
                        said = {}
                    why = _words(said.get("why")) if isinstance(said, dict) else None
                    board.bye(who, why)
                    log(f"machines: {who['name']} said goodbye" + (f": {why}" if why else ""))
                    return self.json({"ok": True})
                if u.path == "/worker/api/diagnostics":
                    out = board.diagnostics(who, json.loads(self.body(2 * DIAG_MAX) or b"{}"))
                    log(f"machines: {who['name']} sent its diagnostics")
                    return self.json(out)
                if u.path == "/worker/api/work":
                    body = json.loads(self.body(2**20) or b"{}")
                    if int(body.get("version") or 0) < CLIENT_VERSION:
                        return self.json(registration.too_old(SCRIPT, "/worker/"), 426)
                    news = registration.script_news(SCRIPT, body) if not body.get("check") else {}
                    if "update" in news:    # asked between jobs: it updates itself and asks again
                        log(f"machines: {who['name']} told to update its script to version {news['update']['version']}")
                        return self.json(news)
                    out = {**board.work(who, _client_ip(self), body), **news, **board.asks(who)}
                    if "job" in out:
                        log(f"machines: {who['name']} took job {out['job']['id']}")
                    return self.json(out)
                m = re.fullmatch(r"/worker/api/jobs/([0-9a-f]{12})/(log|output|done)", u.path)
                if not m:
                    return self.json({"error": "not found"}, 404)
                if m[2] == "log":
                    return self.json({**board.report(who, m[1], (json.loads(self.body(8 * 2**20) or b"{}")).get("lines") or []),
                                      **board.asks(who)})
                if m[2] == "output":
                    one = lambda k: (qs.get(k) or [""])[0]     # noqa: E731
                    got = board.part(who, m[1], int(one("offset") or -1), int(one("size") or 0), self.body(PART_MAX))
                    return self.json({"received": got})
                report = json.loads(self.body(2**20) or b"{}")
                out = board.finish(who, m[1], report)
                log(f"machines: {who['name']}: job {m[1]} {report.get('status')}" + (f": {report.get('error')}" if report.get("error") else "")
                    + (f": {_words(report.get('why'))}" if _words(report.get("why")) else ""))
                return self.json(out)

            self.handle_errors(post)

    return Handler


def serve(board: Board, host: str, port: int, log: Callable[[str], None] = print) -> ThreadingHTTPServer | None:
    """Serve machines on host:port in the background (None if it can't), only /worker/..."""
    try:
        httpd = ThreadingHTTPServer((host, port), handler_for(board, log))
    except OSError as e:
        log(f"machines: NOT served on {host}:{port}: {e}")
        return None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    log(f"machines: served on http://{host}:{port}/worker/")
    return httpd
