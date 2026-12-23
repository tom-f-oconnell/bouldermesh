#!/usr/bin/env python3
"""Machines that connect to the server for work: the board's jobs and machines, and the whole way through, from a climb
waiting for a machine to its mesh coming back, with worker/bouldermesh_worker.py run against the board's port and a
stand-in for docker that runs remote_job.py here. Also a failing job, a stopped climb, a lost machine, a machine giving
a job back, and results that try to write outside their folder; and the server restarting mid-job, which the script
rides out, and whose climb takes up the job after. Offline; needs Pillow for the photos.

    python3 tests/test_pullwork.py
"""
from __future__ import annotations

import io
import json
import re
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="bouldermesh-pullwork-"))
os.environ["DATA_DIR"] = str(TMP / "data")
sys.path.insert(0, str(ROOT / "backend"))
import compute  # noqa: E402
import pullwork  # noqa: E402
from climbs.common import Cancelled, JobControl  # noqa: E402
from progress import Tracker  # noqa: E402

try:
    from PIL import Image
except ImportError:
    print("Pillow not installed: skipping the machines tests")
    sys.exit(0)

SCRIPT = ROOT / "worker" / "bouldermesh_worker.py"
SCRIPT_VERSION = int(re.search(r"^VERSION = (\d+)", SCRIPT.read_text(), re.M)[1])
ALL_TASKS = "reconstruct,beta,scale,filter"     # what the fake machines here take, without a GPU (the script's default: filter)
FAKE_DOCKER = f'''#!{sys.executable}
import json, os, signal, sys
args = sys.argv[1:]
state = os.environ["FAKE_DOCKER_DIR"]
with open(os.path.join(state, "calls"), "a") as f:
    f.write(" ".join(args) + "\\n")
if args[:1] == ["version"]:
    print("99.0"); sys.exit(0)
if args[:1] == ["info"]:
    fmt = args[-1]
    print("x86_64" if "Architecture" in fmt else str(64 * 2**30) if "MemTotal" in fmt else state); sys.exit(0)
if args[:2] == ["manifest", "inspect"]:
    size = int(os.environ.get("FAKE_IMAGE_BYTES", "1000"))
    named = json.loads(os.environ.get("FAKE_LAYERS", "{{}}")).get(args[-1])      # its layers by digest, where the test names them
    layers = [{{"digest": d, "size": n}} for d, n in named.items()] if named else [{{"size": size}}]
    print(json.dumps({{"Descriptor": {{"platform": {{"architecture": "amd64", "os": "linux"}}}}, "SchemaV2Manifest": {{"layers": layers}}}}))
    sys.exit(0)
if args[:2] == ["image", "rm"]:
    sys.exit(0)
if args[:2] == ["image", "inspect"]:
    sys.exit(0 if os.path.exists(os.path.join(state, "have-image")) or args[-1] in os.environ.get("FAKE_HAVE", "").split(",") else 1)
if args[:1] == ["pull"]:
    open(os.path.join(state, "have-image"), "w").close(); print("sha256:0123"); sys.exit(0)
if args[:2] == ["rm", "-f"]:
    pid = os.path.join(state, args[2] + ".pid")
    if os.path.exists(pid):
        try:
            os.kill(int(open(pid).read()), signal.SIGKILL)
        except ProcessLookupError:
            pass
    sys.exit(0)
if args[:1] == ["run"]:
    name = args[args.index("--name") + 1]
    mounts = dict(reversed(args[i + 1].rsplit(":", 1)) for i, a in enumerate(args) if a == "-v")
    open(os.path.join(state, name + ".pid"), "w").write(str(os.getpid()))
    os.environ["DATA_DIR"], os.environ["JOB"] = mounts["/data"], mounts["/job"]
    if os.environ.get("FAKE_JOB"):
        os.execvp("sh", ["sh", "-c", os.environ["FAKE_JOB"]])
    i = args.index("/app/backend/remote_job.py")
    os.execv(sys.executable, [sys.executable, "{ROOT}/backend/remote_job.py", mounts["/job"], *args[i + 2:]])
sys.exit("fake docker: " + " ".join(args))
'''
fake = TMP / "fake"
(fake / "bin").mkdir(parents=True)
(fake / "bin" / "docker").write_text(FAKE_DOCKER)
(fake / "bin" / "docker").chmod(0o755)
(fake / "bin" / "nvidia-smi").write_text(f"""#!{sys.executable}
import os, sys
if "-L" in sys.argv:
    print("GPU 0: a fake one"); sys.exit(0)
if len(sys.argv) == 1:      # its table, whose header names the CUDA version
    print("| NVIDIA-SMI 550.54.15    Driver Version: 550.54.15    CUDA Version: 12.4 |"); sys.exit(0)
if any(a.startswith("--query-gpu=name,memory.total") for a in sys.argv):    # bouldermesh_worker.gpu_report()
    print(os.environ.get("FAKE_GPU_INFO", "NVIDIA Fake 24G, 24576, 3000, 21576, 3, 550.54.15")); sys.exit(0)
print(open(os.environ["FAKE_GPU"]).read() if os.environ.get("FAKE_GPU") else "0, 0, 24576")
""")
(fake / "bin" / "nvidia-smi").chmod(0o755)
ENV = {**os.environ, "PATH": f"{fake / 'bin'}:{os.environ['PATH']}", "FAKE_DOCKER_DIR": str(fake), "BOULDERMESH_NEED_RAM_GB": "0"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(path: str, body=None, token: str | None = None, raw: bytes | None = None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(URL + path, data=data, method="POST" if data is not None else "GET",
                                 headers={**({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            out = r.read()
            return r.status, (json.loads(out) if r.headers.get("Content-Type") == "application/json" else out)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def worker(token: str, *extra: str, env: dict | None = None, timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", token, "--home", str(TMP / "home"),
                           "--gpu", "none", "--tasks", ALL_TASKS, *extra], env=env or ENV, capture_output=True, text=True, timeout=timeout)


def project(name: str) -> Path:
    p = TMP / name
    (p / "photos").mkdir(parents=True)
    (p / "masks").mkdir()
    (p / "masks" / "old.jpg.png").write_bytes(b"kept")
    for i in range(3):
        Image.new("RGB", (64, 48), (10 * i, 80, 120)).save(p / "photos" / f"p{i}.jpg")
    return p


class Seen(Tracker):
    def __init__(self):
        super().__init__([])
        self.keys = []

    def update(self, key, frac=0.0, detail=None):
        self.keys.append(key)


def in_thread(fn, *args, **kw) -> dict:
    """Run fn in a thread; what it returned or raised lands in the dict."""
    out: dict = {}

    def run():
        try:
            out["value"] = fn(*args, **kw)
        except BaseException as e:   # noqa: BLE001 - for the test to look at
            out["error"] = e

    out["thread"] = threading.Thread(target=run, daemon=True)
    out["thread"].start()
    return out


ctl = JobControl()
image = ["ghcr.io/me/bouldermesh:abc123"]
board = pullwork.Board(TMP / "data" / "compute" / "machines.sqlite", TMP / "data" / "compute" / "jobs", lambda: image[0], ctl)
port = free_port()
URL = f"http://127.0.0.1:{port}"
httpd = pullwork.serve(board, "127.0.0.1", port, lambda line: None)
assert httpd
pullwork.POLL = 0.3     # the wait for a machine to turn up, after a restart here

# --- machines and their tokens -----------------------------------------------------------------------------------------
hal = board.add("hal")
assert hal["token"].startswith("bmw_") and board.machine(hal["token"])["name"] == "hal" and board.machine("bmw_nope") is None
assert board.token(hal["id"]) == {"id": hal["id"], "name": "hal", "token": hal["token"]}, "kept, to show its command again"
assert oct((TMP / "data" / "compute" / "machines.sqlite").stat().st_mode)[-3:] == "600" and board.token("nope") is None
gone = board.add("gone")
board.revoke(gone["id"])
assert board.token(gone["id"])["token"] is None and not board.q("SELECT token FROM machines WHERE id=?", gone["id"], one=True)["token"]
try:
    board.add("  ")
    raise AssertionError("a machine needs a name")
except ValueError:
    pass
assert call("/worker/api/work", {"version": 1}, "bmw_nope")[0] == 401
assert call("/worker/api/work", {"version": 0}, hal["token"])[0] == 426, "too old a script"
status, page = call("/worker/")
assert status == 200 and b"bouldermesh_worker.py" in page
fetched_by: list = []
board.downloaded = fetched_by.append
assert call("/worker/bouldermesh_worker.py")[1] == SCRIPT.read_bytes()
assert len(fetched_by) == 1 and fetched_by[0]["ip"] == "127.0.0.1" and fetched_by[0]["ua"].startswith("Python-urllib"), fetched_by
board.downloaded = lambda info: None
assert not board.connected(), "a script too old doesn't count as there"
try:
    board.reconstruct(project("none") / "photos", TMP / "none" / "work", TMP / "out-none", print)
    raise AssertionError("no machine has asked for work")
except compute.ComputeUnavailable as e:
    assert "no machine" in str(e), e
assert not board.jobs and not list((TMP / "data" / "compute" / "jobs").glob("*")), "nothing left from it"
r = worker(hal["token"], "--check", "--cpus", "3")
assert r.returncode == 0 and "knows this token as 'hal'" in r.stdout, r.stdout + r.stderr
assert board.connected() and json.loads((TMP / "home" / "config.json").read_text())["cpus"] == 3, "the token and options are kept"
print("machines OK")

# --- a whole job: the climb waits, the machine takes it, runs it, and the mesh comes back -------------------------------
p = project("whole")
logged: list[str] = []
seen = Seen()
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out1", logged.append, True, True, seen)
r = worker(hal["token"], "--once")      # its token and --cpus 3 remembered from --check
got["thread"].join(60)
assert "value" in got, (got, r.stdout, r.stderr, logged)
mesh, demo = got["value"]
assert mesh.exists() and mesh.parent == TMP / "out1" and demo is True, (mesh, demo)    # no COLMAP here: the demo mesh
assert (p / "masks" / "old.jpg.png").read_bytes() == b"kept", "masks from before stay"
assert any("hal took it" in line for line in logged) and any("remote: running on" in line for line in logged), logged
assert any("pulling ghcr.io/me/bouldermesh:abc123" in line for line in logged) and any("finished in" in line for line in logged), logged
assert seen.keys, "progress followed"
calls = (fake / "calls").read_text()
run = next(line for line in calls.splitlines() if line.startswith("run "))
for want in ("--user", "--cap-drop ALL", "--cpus 3.0", "-e DATA_DIR=/data", "nice -n 10", "remote_job.py /job --internet"):
    assert want in run, (want, run)
assert "--gpus" not in run and "--gpu" not in run.split("remote_job.py")[1], "--gpu none"
assert "pull -q ghcr.io/me/bouldermesh:abc123" in calls, "an image it didn't have is pulled"
assert not board.jobs and not list((TMP / "data" / "compute" / "jobs").glob("*")) and not list((TMP / "home" / "jobs").glob("*"))
assert not list(p.glob("bm-remote-*")), "the folder results came back through is gone"
assert board.state()["machines"][0]["done"] == 1
print("a whole job OK")

# --- a job that fails says why --------------------------------------------------------------------------------------------
p = project("fails")
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out2", print)
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": "echo 'FALLBACK: plain_sift: placed again'; "
                                                         "echo 'FAILED: only 2 image(s) could be registered'; exit 1"})
got["thread"].join(30)
assert isinstance(got.get("error"), RuntimeError) and "only 2 image(s)" in str(got["error"]), (got, r.stdout)
assert "job: FALLBACK: plain_sift: placed again" in r.stdout, "a step's fallback is in the machine's own log too"
assert board.state()["machines"][0]["failed"] == 1
print("a failing job OK")

# --- a failing job's tools' kits (pipeline.failure_kit()): sent back with the failure, kept beside its project --------
p = project("kit")
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-kit", logged.append)
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": 'mkdir -p "$JOB/failed" && echo given > "$JOB/failed/1-InterfaceCOLMAP.tar" && '
                                                         "echo 'FAILED: InterfaceCOLMAP exited with code 1'; exit 1"})
got["thread"].join(30)
assert "InterfaceCOLMAP exited with code 1" in str(got.get("error")), (got, r.stdout)
(kit,) = (p / "failed").glob("*.tar")
with tarfile.open(kit) as t:
    assert t.getnames() == ["1-InterfaceCOLMAP.tar"] and t.extractfile("1-InterfaceCOLMAP.tar").read() == b"given\n"
assert any("kept to run again elsewhere" in line for line in logged), logged
print("a failing job's kits kept OK")

# --- a job handed back for a machine with more memory, with what it had done: queued again for one with that much, its
# input carrying what was done, which the next machine's run unpacks as its work/ (checkpoint.py) ----------------------
import checkpoint  # noqa: E402
p = project("handback")
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-hb", logged.append)
done = TMP / "hb-done"
(done / "work" / "finished").mkdir(parents=True)
(done / "work" / "finished" / "level").touch()
(done / "work" / "database.db").write_bytes(b"placed")
ck = TMP / "hb-checkpoint.tar"
checkpoint.make(done / "work", TMP / "hb-out", print)
shutil.move(str(TMP / "hb-out" / checkpoint.FILE), ck)
handing = (f'mkdir -p "$JOB/out" && cp {ck} "$JOB/out/{checkpoint.FILE}" && '
           "echo 'FAILED: ReconstructMesh was killed: handed back for a machine with more memory (needs_mem_gb=4)'; exit 1")
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": handing})
assert "sending what it had done" in r.stdout, r.stdout + r.stderr
for _ in range(50):
    if any("handed it back, as it ran out of memory" in line for line in logged):
        break
    time.sleep(0.1)
assert any("waiting for a machine with 4 GB of memory free, to carry on from what it had done" in line for line in logged), logged
(job,) = board.jobs.values()
assert job.state == "queued" and job.mem_gb == 4, job
with tarfile.open(job.input) as tar:
    names = tar.getnames()
assert checkpoint.FILE in names and "photos/p0.jpg" in names, names
low = {"version": SCRIPT_VERSION, "client": "test", "memory_gb": 2, "tasks": ALL_TASKS.split(",")}
assert "job" not in board.work(board.machine(hal["token"]), "127.0.0.1", low), "too little memory for it"
assert "job" not in board.work(board.machine(hal["token"]), "127.0.0.1", {k: v for k, v in low.items() if k != "memory_gb"}), "unsaid: none"
r = worker(hal["token"], "--once", env=ENV)     # the real remote_job.py: the demo mesh, from what was done
got["thread"].join(60)
assert "value" in got, (got, r.stdout, r.stderr, logged)
assert any("carrying on from what another machine had done" in line for line in logged), logged
print("handed back with what it had done OK")

# --- a job handed back for another machine, as its people couldn't be found on this one (pipeline.NeedsAnotherMachine):
# failed where there's no other, else queued again with what was done, for any machine but this; a second one handing
# it back fails it ----------------------------------------------------------------------------------------------------
other = (f'mkdir -p "$JOB/out" && cp {ck} "$JOB/out/{checkpoint.FILE}" && '
         "echo 'FAILED: people couldn'\"'\"'t be found in the photos: handed back for another machine (needs_other_machine=1)'; exit 1")
p = project("other-none")
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-other0", print)
board.asked = {k: v for k, v in board.asked.items() if k == board.machine(hal["token"])["id"]}
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": other})
got["thread"].join(30)
assert isinstance(got.get("error"), RuntimeError) and "needs_other_machine=1" in str(got["error"]), (got, r.stdout)
p = project("other")
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-other", logged.append)
me = board.machine(hal["token"])["id"]
board.asked["another"] = {**board.asked[me], "id": "another"}
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": other})
assert "sending what it had done" in r.stdout, r.stdout + r.stderr
for _ in range(50):
    if any("waiting for another, to carry on from what it had done" in line for line in logged):
        break
    time.sleep(0.1)
assert any("a step failed there that may not on another machine" in line for line in logged), logged
(job,) = [j for j in board.jobs.values() if j.state == "queued"]
assert job.not_on == [me], job
ask = {"version": SCRIPT_VERSION, "client": "test", "memory_gb": 64, "tasks": ALL_TASKS.split(",")}
assert "job" not in board.work(board.machine(hal["token"]), "127.0.0.1", ask), "not the machine that handed it back"
job.not_on = ["another"]        # as if this were the next machine: its handing it back too fails the job
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": other})
got["thread"].join(30)
assert isinstance(got.get("error"), RuntimeError) and "needs_other_machine=1" in str(got["error"]), (got, r.stdout, logged)
del board.asked["another"]
print("handed back for another machine OK")

# --- a job that dies at once, with no FAILED line (a crash, a Python that won't start): its machine's trouble. It goes
# to another machine where one could take it, and a machine that has never finished a job is rested after DIED_MOST --
crash = "echo 'Fatal Python error: init_fs_encoding'; echo '  <no Python frame>'; exit 1"
p = project("died")
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-died", logged.append)
board.asked["another"] = {**board.asked[me], "id": "another"}
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": crash})
for _ in range(50):
    if any("died at once on" in line for line in logged):
        break
    time.sleep(0.1)
assert any("died at once on" in line and "init_fs_encoding" in line and "waiting for another machine" in line for line in logged), (logged, r.stdout)
(job,) = [j for j in board.jobs.values() if j.state == "queued"]
assert job.not_on == [me] and board.died[me] == 1 and me not in board.rested, (job, board.died)
del board.asked["another"]      # no other left: it fails there as any job does
job.not_on = []
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": crash})
got["thread"].join(30)
assert isinstance(got.get("error"), RuntimeError) and "init_fs_encoding" in str(got["error"]), (got, r.stdout)
assert board.died[me] == 2 and me not in board.rested, "a machine that has finished jobs isn't rested"
m = dict(board.machine(hal["token"]), done=0)       # as one that never has: the third rests it
p = project("died3")
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-died3", print)
for _ in range(100):
    if any(j.state == "queued" for j in board.jobs.values()):
        break
    time.sleep(0.1)
took = board.work(m, "127.0.0.1", ask)
assert "job" in took, took
board.finish(m, took["job"]["id"], {"status": "failed", "error": "Fatal Python error | <no Python frame>"})
got["thread"].join(30)
assert me in board.rested and "died within" in board.rested[me][2], board.rested
assert "held back" in board.work(m, "127.0.0.1", ask).get("why", ""), "given nothing while rested"
assert "held" not in board.work(m, "127.0.0.1", {**ask, "version": SCRIPT_VERSION + 1}), "another script: tried again"
assert me not in board.rested and me not in board.died
print("jobs that die at once OK")

# --- a machine that gives jobs back: why it did is kept with the job and as its state, which is no longer "working";
# GAVE_BACK_MOST in a row with none finished between rest it and put it in trouble (told once, its diagnostics asked
# for), until it finishes a job; and a script that stops itself says why as it goes (atlas, Dec 18-23) -------------------
troubles: list = []
board.trouble = lambda m, why: troubles.append((m["name"], why))
p = project("back")
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-back", logged.append)
for _ in range(100):
    if any(j.state == "queued" for j in board.jobs.values()):
        break
    time.sleep(0.1)


def gives_back(report: dict, held: float = 0, said: dict | None = None) -> str:
    took = board.work(board.machine(hal["token"]), "127.0.0.1", said or ask)
    assert "job" in took, took
    board.jobs[took["job"]["id"]].taken -= held
    assert call(f"/worker/api/jobs/{took['job']['id']}/done", report, hal["token"])[0] == 200
    return took["job"]["id"]


now = lambda: board.current(me)     # noqa: E731
jid = gives_back({"status": "released", "why": "not enough room for the job,\n  so it's given back: /var/lib/docker has 9.0 GB free"})
for _ in range(50):
    if any("stopped before finishing" in line for line in logged):
        break
    time.sleep(0.1)
room = "not enough room for the job, so it's given back: /var/lib/docker has 9.0 GB free"
assert f"remote: hal stopped before finishing ({room}): waiting for another machine" in logged, logged
assert board.q("SELECT outcome, error FROM machine_jobs WHERE id=?", jid, one=True) == {"outcome": "released", "error": room}
assert now()["state"] == "idle" and now()["why"].startswith("gave back meshing (back) 0 s after taking it: not enough room"), now()
assert board.gave_back == {me: 1} and me not in board.rested and not troubles
gives_back({"status": "released"})          # a script that says no reason: counted where it had the job for seconds
assert board.gave_back == {me: 2} and now()["why"].endswith("0 s after taking it: it didn't say why (an older script)"), now()
gives_back({"status": "released"}, held=300)    # ... but not where it had it longer, as when its owner stopped it mid-job
assert board.gave_back == {me: 2} and now()["why"] == "gave back meshing (back) 300 s after taking it, without saying why", now()
gives_back({"status": "released", "why": "its script was stopped", "stopped": True})    # nor a stop it says is one
assert board.gave_back == {me: 2} and now()["why"].endswith("after taking it: its script was stopped"), now()
assert board.asks(board.machine(hal["token"])) == {} and not troubles and me not in board.rested
gives_back({"status": "released", "why": "Docker couldn't run it: no space left on device"}, held=700)     # the third: rested
assert me in board.rested and board.rested[me][1] == SCRIPT_VERSION, board.rested
assert board.rested[me][2] == ("it gave back its last 3 jobs, with none finished between: given no more for 30 min, or until its "
                               "script changes"), board.rested[me]
assert now()["state"] == "held back" and now()["why"] == board.rested[me][2], now()
assert troubles == [("hal", "the last of 3 jobs it gave back in a row, meshing (back) 12 min after taking it: Docker couldn't run it: "
                            "no space left on device")], troubles
row = {x["name"]: x for x in board.state()["machines"]}["hal"]
assert row["status"] == "held back" and row["trouble"]["why"] == troubles[0][1] and row["trouble"]["since"] > time.time() - 60, row
assert board.asks(board.machine(hal["token"])) == {"diagnostics": True}, "its diagnostics are asked for as it's told"
r = board.work(board.machine(hal["token"]), "127.0.0.1", ask)
assert "job" not in r and r["why"] == f"held back: {board.rested[me][2]}" and r["held"], r
board.rested[me] = (0.0, *board.rested[me][1:])     # the rest over: it's tried with one job, and rested at once if that comes back
gives_back({"status": "released", "why": "Docker couldn't run it: no space left on device"})
assert me in board.rested and "its last 4 jobs" in board.rested[me][2] and len(troubles) == 1, (board.rested, troubles)
since = board.q("SELECT trouble, trouble_at FROM machines WHERE id=?", me, one=True)
assert since["trouble"].startswith("the last of 4 jobs it gave back in a row, meshing (back) 0 s after") and \
    since["trouble_at"] == row["trouble"]["since"], "the same trouble, since it began"
gives_back({"status": "released", "why": "Docker couldn't run it"}, said={**ask, "version": SCRIPT_VERSION + 1})   # another script: tried
assert board.rested[me][1] == SCRIPT_VERSION + 1 and "its last 5 jobs" in board.rested[me][2] and len(troubles) == 1
board.q("UPDATE machines SET trouble_told=? WHERE id=?", time.time() - pullwork.TROUBLE_AGAIN - 1, me)
board.rested.pop(me)
gives_back({"status": "released", "why": "Docker couldn't run it"})
assert len(troubles) == 2 and troubles[1][1].startswith("the last of 6 jobs it gave back in a row"), "still so a day on: told again"
board.rested.pop(me)
board.q("UPDATE machines SET diag_asked=NULL WHERE id=?", me)
r = worker(hal["token"], "--once")      # a job finished: no longer in trouble, and counted from nothing again
got["thread"].join(60)
assert "value" in got, (got, r.stdout, r.stderr)
assert troubles[2:] == [("hal", None)] and not board.gave_back, (troubles, board.gave_back)
assert board.q("SELECT trouble, trouble_at, trouble_told FROM machines WHERE id=?", me, one=True) == {"trouble": None, "trouble_at": None, "trouble_told": None}
assert {x["name"]: x for x in board.state()["machines"]}["hal"]["trouble"] is None
# a script that stops itself says why with its goodbye: offline from then, for that reason, and in trouble
assert call("/worker/api/bye", {}, hal["token"])[0] == 200 and now()["state"] != "offline" and len(troubles) == 3, "stopped by its owner: nothing to say"
short = "not starting: /home/x/.bouldermesh-worker has 2.0 GB free, and jobs need about 6.0 GB there"
assert call("/worker/api/bye", {"why": short}, hal["token"])[0] == 200
assert now() == {"state": "offline", "why": f"its script stopped: {short}", "start": now()["start"]}, now()
assert troubles[3:] == [("hal", f"its script stopped: {short}")], troubles
assert {x["name"]: x for x in board.state()["machines"]}["hal"]["status"] == "not connected", "not waiting for work, though heard from just now"
assert call("/worker/api/bye", {"why": short}, hal["token"])[0] == 200 and len(troubles) == 4, "started again by its service, and stopped again: told once"
assert call("/worker/api/bye", {"why": ["not", "text"]}, hal["token"])[0] == 200 and len(troubles) == 4
board._trouble(board.machine(hal["token"]), None)
board.q("UPDATE machines SET diag_asked=NULL WHERE id=?", me)
assert troubles[4:] == [("hal", None)]
board.trouble = lambda m, why: None
board.work(board.machine(hal["token"]), "127.0.0.1", ask)
print("jobs given back OK")

# --- a project's jobs sent to a machine first (send_first()): kept from others while it's there and could take them,
# until it hands one back or PREFER_WAIT passes; and taken by it ahead of other work --------------------------------
board.project_of = lambda label: "firstproj" if label == "first" else None
board.send_first(me, ["firstproj"])
assert board.state()["machines"][0]["firsts"] == ["firstproj"] or any(m["firsts"] == ["firstproj"] for m in board.state()["machines"])
p = project("first")
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-first", print)
for _ in range(100):
    if any(j.state == "queued" for j in board.jobs.values()):
        break
    time.sleep(0.1)
(job,) = [j for j in board.jobs.values() if j.state == "queued"]
assert job.prefer == me, job
board.seen[me] = time.time()
other_ask = {**board.asked[me], "id": "another"}
assert not board._could(job, other_ask), "kept for the machine it's sent to first"
assert board._could(job, board.asked[me]), "which takes it"
board.seen[me] = 0
assert board._could(job, other_ask), "that machine away: any"
board.seen[me] = time.time()
job.queued_at = time.time() - pullwork.PREFER_WAIT - 1
assert board._could(job, other_ask), "waited too long for it: any"
job.queued_at = time.time()
job.not_on = [me]
assert board._could(job, other_ask), "handed back by it: any"
job.not_on = []
board.send_first(me, [])
assert job.prefer is None and board._could(job, other_ask), "sent first no more"
board.send_first(me, ["firstproj"])
assert job.prefer == me, "jobs already waiting are sent too"
r = worker(hal["token"], "--once", env=ENV)
got["thread"].join(60)
assert "value" in got, (got, r.stdout, r.stderr)
board.send_first(me, [])
board.project_of = None
print("sent first OK")

# --- a climb stopped here stops the job there -----------------------------------------------------------------------------
p = project("stopped")
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out3", logged.append)
proc = subprocess.Popen([sys.executable, str(SCRIPT), "--home", str(TMP / "home"), "--once"], env={**ENV, "FAKE_JOB": "exec sleep 60"},
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
t0 = time.time()
while not any("running on" in line for line in logged) and time.time() - t0 < 30:
    time.sleep(0.2)
ctl.stop()
got["thread"].join(10)
assert isinstance(got.get("error"), Cancelled), got
out, _ = proc.communicate(timeout=30)
assert "no longer wanted" in out and time.time() - t0 < 40, out
assert any(line.startswith("rm -f bmw-") for line in (fake / "calls").read_text().splitlines()), "its container is ended"
ctl.begin()
print("stopping OK")

# --- a machine that goes quiet; one that gives a job back; one restarting; one revoked ------------------------------------
pullwork.QUIET = 1.5
p = project("quiet")
ip = "203.0.113.9"
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out4", print)
time.sleep(0.5)
m = board.machine(hal["token"])
job = board.work(m, ip, {"client": "test"})["job"]
got["thread"].join(10)
assert isinstance(got.get("error"), compute.ComputeUnavailable) and "lost hal" in str(got["error"]), got
assert call(f"/worker/api/jobs/{job['id']}/log", {"lines": ["late"]}, hal["token"])[1].get("gone"), "and it hears it's gone"
pullwork.QUIET = 900

other = board.add("other")
o = board.machine(other["token"])
logged = []
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out5", logged.append)
time.sleep(0.5)
job = board.work(m, ip, {"client": "test", "gpu": True, "gpu_free_mb": 24576})["job"]
assert board.work(m, ip, {})["job"]["id"] == job["id"], "a machine that lost track of its job gets it again"
assert "wait" in board.work(o, ip, {}), "and no one else does"
status, part = call(f"/worker/api/jobs/{job['id']}/input?offset=0", token=hal["token"])
assert status == 200 and tarfile.open(fileobj=io.BytesIO(part)).getnames()[0] in ("photos", "masks")
assert call(f"/worker/api/jobs/{job['id']}/input?offset=0", token=other["token"])[0] == 409, "not another's"
assert call(f"/worker/api/jobs/{job['id']}/output?offset=5&size=10", token=hal["token"], raw=b"x")[1]["received"] == 0, "parts in order"
assert call(f"/worker/api/jobs/{job['id']}/done", {"status": "ok"}, hal["token"])[0] == 400, "not ok before the results have come"
assert call(f"/worker/api/jobs/{job['id']}/done", {"status": "released"}, hal["token"])[0] == 200
job2 = board.work(o, ip, {})["job"]
assert job2["id"] == job["id"], "a job given back goes to the next machine"
board.revoke(other["id"])
assert call("/worker/api/work", {"version": 1}, other["token"])[0] == 403
assert board.work(m, ip, {})["job"]["id"] == job["id"], "a revoked machine's job goes to another"
# results that would write outside out/ and masks/ are refused
evil = TMP / "evil.tar"
with tarfile.open(evil, "w") as tar:
    data = b"#!/bin/sh\n"
    info = tarfile.TarInfo("out/../../escaped.sh")
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
blob = evil.read_bytes()
assert call(f"/worker/api/jobs/{job['id']}/output?offset=0&size={len(blob)}", token=hal["token"], raw=blob)[1]["received"] == len(blob)
with board.cond:     # a result kept whole, other lines cut (The Crack's 53 grouped textures' names were cut short)
    board.report(m, job["id"], ["x" * 3000, '@@result {"mesh": "mesh.glb", "demo": false, "files": [' + ", ".join(f'"f{i}.png"' for i in range(500)) + "]}"])
    kept = board.jobs[job["id"]].lines[-2:]
assert len(kept[0]) == 2000 and kept[1].endswith('"f499.png"]}') and len(kept[1]) > 4000, [len(x) for x in kept]
board.report(m, job["id"], ["@@cpu 12.5 900"])      # the processor time its job took (remote_job.py), and its peak memory
assert board.q("SELECT cpu_seconds, peak_mb FROM machine_jobs WHERE id=?", job["id"], one=True) == {"cpu_seconds": 12.5, "peak_mb": 900}
assert call(f"/worker/api/jobs/{job['id']}/done", {"status": "ok"}, hal["token"])[0] == 200
got["thread"].join(10)
assert isinstance(got.get("error"), ValueError) and "shouldn't" in str(got["error"]), got
assert not (TMP / "escaped.sh").exists() and not list(p.glob("bm-remote-*"))
assert any("hal (GPU) took it" in line for line in logged) and any("stopped before finishing" in line for line in logged), logged
assert any("other was revoked" in line for line in logged), logged
print("quiet, given back, revoked and bad results OK")

# --- other jobs: finding beta, or size, from a mesh's files, and what they made coming back ---------------------------------
src = TMP / "task-in"
src.mkdir()
(src / "cameras.json").write_text('[{"name": "a.jpg"}]')
logged = []
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: m1", logged.append)
time.sleep(0.5)
assert "wait" in board.work(board.machine(hal["token"]), ip, {"version": 1}), "a script too old for it isn't given it"
made = 'mkdir -p "$JOB/out" && cp "$JOB/mesh/cameras.json" "$JOB/out/beta.json" && grep -q test "$JOB/task.json" && echo \'@@result {"mesh": "", "files": ["beta.json"]}\''
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": made})
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr, logged)
result, back = got["value"]
assert result["files"] == ["beta.json"] and (back / "out" / "beta.json").read_text() == '[{"name": "a.jpg"}]', result
shutil.rmtree(back)
run = [line for line in (fake / "calls").read_text().splitlines() if line.startswith("run ")][-1]
assert "remote_job.py /job --task beta" in run, run
assert not board.jobs and not list((TMP / "data" / "compute" / "jobs").glob("*"))
# in its image, without Docker (--in-image, as on vast.ai): the job run here, as a process
app = TMP / "app" / "backend"
app.mkdir(parents=True)
(app / "remote_job.py").write_text("import os, subprocess, sys\nos.environ['JOB'] = sys.argv[1]\n"
                                   "sys.exit(subprocess.call(['sh', '-c', os.environ['FAKE_JOB']]))\n")
docker_calls = (fake / "calls").read_text()
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: in image", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", "--in-image", "ghcr.io/me/bouldermesh:other", env={**ENV, "FAKE_JOB": made, "BOULDERMESH_APP": str(TMP / "app")})
assert "jobs waiting are for another image" in r.stdout + r.stderr and "value" not in got, r.stdout + r.stderr
r = worker(hal["token"], "--once", "--in-image", image[0], env={**ENV, "FAKE_JOB": made + ' && test "$DATA_DIR" = "' + str(TMP / "home" / "data") + '"',
                                                                  "BOULDERMESH_APP": str(TMP / "app")})
got["thread"].join(30)
assert "value" in got and got["value"][0]["files"] == ["beta.json"], (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
assert (fake / "calls").read_text() == docker_calls, "no Docker"
hal_now = board.machine(hal["token"])
assert hal_now["sent_bytes"] > 0 and hal_now["got_bytes"] > 0, "the bytes it was sent, and sent, counted (for vast.ai's prices)"
assert f"in {image[0]}, script" in board.machine(hal["token"])["client"], board.machine(hal["token"])["client"]
print("in its image OK")
# without Docker (--native, as on an Apple Silicon Mac): the tools fetched from where the server says, once, the jobs'
# code from the server itself, and the job run here with the tools' Python and environment
import functools  # noqa: E402
import hashlib  # noqa: E402
import http.server  # noqa: E402
import platform as platform_mod  # noqa: E402
machine = platform_mod.machine().lower()
KIND = f"{ {'darwin': 'macos'}.get(sys.platform, sys.platform)}-{ {'aarch64': 'arm64', 'amd64': 'x86_64'}.get(machine, machine)}"
built = TMP / "tools-built"
(built / "bin").mkdir(parents=True)
(built / "bin" / "python3").write_text(f'#!/bin/sh\nexport TOOLS_PYTHON=1\nexec {sys.executable} "$@"\n')
(built / "bin" / "python3").chmod(0o755)
(built / "bin" / "python").symlink_to("python3")
(built / "tools.json").write_text(json.dumps({"version": 2, "platform": KIND, "path": ["bin"], "env": {"COLMAP4_BIN": "bin/colmap4"}}))
served = TMP / "tools-served"
served.mkdir()
with tarfile.open(served / "tools.tar.gz", "w:gz") as tar:
    tar.add(built, arcname=".")      # as deploy/macos/build-tools.sh packs it
(served / "tools.tar.gz.sha256").write_text("0" * 64 + "\n")
tools_httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(served)))
threading.Thread(target=tools_httpd.serve_forever, daemon=True).start()
mac = ("--home", str(TMP / "mac"))      # a home of its own, as --native is remembered
pullwork.CODE_DIR, board._code = TMP / "app" / "backend", None      # the stand-in remote_job.py, as this server's job code
code_id = board.code()[0]
assert board.code()[1] == pullwork.pack_code(pullwork.CODE_DIR) and hashlib.sha256(board.code()[1]).hexdigest() == code_id, "packed the same each time"
with tarfile.open(fileobj=io.BytesIO(board.code()[1])) as tar:
    assert tar.getnames() == ["backend/remote_job.py"], tar.getnames()
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: native", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", *mac, "--native", env={**ENV, "FAKE_JOB": made})
assert "no tools for a machine like it" in r.stdout + r.stderr and "value" not in got, r.stdout + r.stderr
board.native = lambda: {KIND: {"version": 2, "url": f"http://127.0.0.1:{tools_httpd.server_address[1]}/tools.tar.gz"}}
r = worker(hal["token"], "--once", *mac, env={**ENV, "FAKE_JOB": made})
assert r.returncode and "isn't the file its .sha256 names" in r.stderr and "value" not in got, (r.stdout, r.stderr)
assert not list((TMP / "mac" / "tools").glob("*")), "nothing kept of a pack that isn't what was published"
assert board.q("SELECT trouble FROM machines WHERE id=?", hal["id"], one=True)["trouble"].startswith("its script stopped: what came from "), \
    "and the server hears why it stopped"
board.q("UPDATE machines SET diag_asked=NULL WHERE id=?", hal["id"])    # (asked for with that; diagnostics look at Docker, which isn't what's checked next)
(served / "tools.tar.gz.sha256").write_text(hashlib.sha256((served / "tools.tar.gz").read_bytes()).hexdigest() + "  tools.tar.gz\n")
there = TMP / "mac" / "tools" / f"{KIND}-v2"
native_job = (made + f' && test "$DATA_DIR" = "{TMP / "mac" / "data"}" && test "$COLMAP4_BIN" = "{there}/bin/colmap4" && test "$TOOLS_PYTHON" = 1'
              f' && test "$HOME" = "{TMP / "mac" / "data" / "home"}" && test -d "$TMPDIR" && test "$(dirname "$TMPDIR")" = "$(dirname "$JOB")"'
              f' && test "$BOULDERMESH_CPUS" = 3 && test "$(command -v python3)" = "{there}/bin/python3"'
              ' && test "$(pwd -P)" = "$(cd "$(dirname "$JOB")" && pwd -P)"')     # run in its own folder
r = worker(hal["token"], "--once", *mac, "--cpus", "3", env={**ENV, "FAKE_JOB": native_job})
got["thread"].join(30)
assert "value" in got and got["value"][0]["files"] == ["beta.json"], (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
assert (fake / "calls").read_text() == docker_calls, "no Docker"
assert (there / "bin" / "python").is_symlink() and os.access(there / "bin" / "python3", os.X_OK) and not list((TMP / "mac" / "tools").glob("*.part"))
assert (TMP / "mac" / "code" / code_id / "backend" / "remote_job.py").is_file() and "fetching the jobs' code" in r.stdout + r.stderr
assert f"without Docker ({KIND}, tools v2), script" in board.machine(hal["token"])["client"], board.machine(hal["token"])["client"]
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: native again", print)
time.sleep(0.5)
m = board.machine(hal["token"])
asks = {"version": SCRIPT_VERSION, "tasks": ["beta"], "native": {"platform": KIND, "tools": [2]}}
image[0] = "ghcr.io/me/bouldermesh:def456"      # a newer build's server: its jobs' code isn't what the waiting job was made for
assert "an earlier build's" in board.work(m, ip, asks).get("why", ""), "only this build's jobs, whose code it's given"
image[0] = "ghcr.io/me/bouldermesh:abc123"
assert board.work(m, ip, {**asks, "native": {"platform": KIND, "tools": [1]}}).get("tools", {}).get("version") == 2, "told to fetch the tools first"
assert "no tools" in board.work(m, ip, {**asks, "native": {"platform": "plan9-mips", "tools": [2]}}).get("why", "")
# one that couldn't fetch them (not published yet) is given a job the older tools it has can do, from the oldest this
# build's jobs run with; with none of those, it waits, and isn't told to fetch again until it stops saying so
was, board.native = board.native, lambda: {KIND: {**was()[KIND], "oldest": 1}}
old_tools = {**asks, "native": {"platform": KIND, "tools": [1], "unfetched": 2}}
took = board.work(m, ip, old_tools)
assert took.get("job", {}).get("native", {}).get("tools") == 1, took
with board.cond:        # as if it hadn't been taken, for the machine below
    j = board.jobs[took["job"]["id"]]
    j.state, j.machine, j.machine_name, j.taken = "queued", None, None, None
board.native = lambda: {KIND: {**was()[KIND], "oldest": 2}}
none = board.work(m, ip, old_tools)
assert "job" not in none and "tools" not in none and "couldn't fetch version 2" in none.get("why", ""), none
assert "tools" not in board.work(m, ip, {**asks, "native": {"platform": KIND, "tools": [], "unfetched": 2}})
board.native = was
r = worker(hal["token"], "--once", *mac, env={**ENV, "FAKE_JOB": native_job})
got["thread"].join(30)
assert "value" in got and "fetching the jobs' code" not in r.stdout + r.stderr and "fetching version" not in r.stdout + r.stderr, \
    (got, r.stdout, r.stderr)     # the tools and code are there already
shutil.rmtree(got["value"][1])
stale = TMP / "mac" / "code" / ("0" * 64)
stale.mkdir()
pullwork.CODE_DIR, board._code = TMP / "app2" / "backend", None      # the server's next build
shutil.copytree(TMP / "app" / "backend", pullwork.CODE_DIR)
(pullwork.CODE_DIR / "added.py").write_text("")
(pullwork.CODE_DIR / "__pycache__").mkdir()
(pullwork.CODE_DIR / "__pycache__" / "added.cpython-312.pyc").write_text("")
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: native, new code", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", *mac, env={**ENV, "FAKE_JOB": native_job})
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
assert [d.name for d in (TMP / "mac" / "code").iterdir()] == [board.code()[0]] != [code_id], "the earlier builds' code is deleted"
assert sorted(f.name for f in (TMP / "mac" / "code" / board.code()[0] / "backend").iterdir()) == ["added.py", "remote_job.py"]
status, _ = call(f"/worker/api/code/{code_id}", token=hal["token"])
assert status == 409, "only this server's own code, by its name"
r = worker(hal["token"], "--check", *mac, "--docker")      # and back to Docker
assert "Docker's images" in r.stdout + r.stderr and "native" not in json.loads((TMP / "mac" / "config.json").read_text())
tools_httpd.shutdown()
pullwork.CODE_DIR, board._code = ROOT / "backend", None
print("without Docker OK")
# texturing a mesh again (script 37 on): its GLB, kept reconstruction, placed photos and masks laid out for the job, the
# new GLB and its texture back; the CPU's alone, and kept over a restart for what asked for it to take up again
tex = project("texture-in")
(tex / "mesh.glb").write_bytes(b"glTF its mesh")
(tex / "reconstruction.tar.gz").write_bytes(b"its cameras")
files = {"mesh/mesh.glb": tex / "mesh.glb", "mesh/reconstruction.tar.gz": tex / "reconstruction.tar.gz",
         **{f"photos/p{i}.jpg": tex / "photos" / f"p{i}.jpg" for i in range(3)}, "masks/old.jpg.png": tex / "masks" / "old.jpg.png"}
tex_log = []
got = in_thread(board.task, "texture", files, {"version": 3, "mesh": [13, 1]}, "texture again: 0123456789ab", tex_log.append, version=37,
                same={"rules": 3, "fingerprint": "f1"})
time.sleep(0.5)
waiting = next(iter(board.jobs.values()))
assert (waiting.task, waiting.gpu_mb, waiting.lasting, waiting.version) == ("texture", 0, True, 37), waiting
assert "wait" in board.work(board.machine(hal["token"]), ip, {"version": 36}), "a script from before it isn't given it"
assert "wait" in board.work(board.machine(hal["token"]), ip, {"version": 37, "tasks": ["filter", "beta", "pack", "thumb", "bowl", "repack"]}), \
    "nor a machine without a GPU: the slim image it runs has no COLMAP or OpenMVS"
textured = ('test "$(cat "$JOB/mesh/reconstruction.tar.gz")" = "its cameras" && test -f "$JOB/photos/p2.jpg" && test -f "$JOB/masks/old.jpg.png" '
        '&& grep -q \'"version": 3\' "$JOB/task.json" && mkdir -p "$JOB/out" && cp "$JOB/mesh/mesh.glb" "$JOB/out/scene_dense_mesh_texture.glb" '
        '&& echo \'@@progress texture 0.4500 "texture"\' && echo \'@@result {"mesh": "", "files": ["scene_dense_mesh_texture.glb"]}\'')
r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", hal["token"], "--home", str(TMP / "home"), "--gpu", "none",
                    "--tasks", ALL_TASKS + ",texture", "--once"], env={**ENV, "FAKE_JOB": textured}, capture_output=True, text=True, timeout=120)
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr, tex_log)
result, back = got["value"]
assert result["files"] == ["scene_dense_mesh_texture.glb"] and (back / "out" / "scene_dense_mesh_texture.glb").read_bytes() == b"glTF its mesh"
shutil.rmtree(back)
run = [line for line in (fake / "calls").read_text().splitlines() if line.startswith("run ")][-1]
assert "remote_job.py /job --task texture" in run and "texture" in pullwork.LASTING and pullwork.TASK_NAMES["texture"], run
assert not board.jobs and not list((TMP / "data" / "compute" / "jobs").glob("*"))
print("other jobs OK")

# held (hold=True): what came back stays kept until released, so that a restart while it's put in place (the server
# killed as it took in a texture, Dec 8) takes it up again rather than have it made again; released, nothing's left
got = in_thread(board.task, "texture", files, {"version": 3, "mesh": [13, 1]}, "texture again: 0123456789ab", tex_log.append, version=37,
                same={"rules": 3, "fingerprint": "f1"}, hold=True)
time.sleep(0.5)
r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", hal["token"], "--home", str(TMP / "home"), "--gpu", "none",
                    "--tasks", ALL_TASKS + ",texture", "--once"], env={**ENV, "FAKE_JOB": textured}, capture_output=True, text=True, timeout=120)
got["thread"].join(30)
result, back = got["value"]
assert (back / "out" / "scene_dense_mesh_texture.glb").is_file() and list((TMP / "data" / "compute" / "jobs").glob("*.out.tar")), "kept"
after = pullwork.Board(board.db_path, board.files, lambda: image[0], ctl)     # the server restarted before it was put in place
kept = [j for j in after.jobs.values() if j.label == "texture again: 0123456789ab"]
assert len(kept) == 1 and kept[0].state == "done", [(j.label, j.state) for j in after.jobs.values()]
again_log = []
result2, back2 = after.task("texture", files, {"version": 3, "mesh": [13, 1]}, "texture again: 0123456789ab", again_log.append, version=37,
                           same={"rules": 3, "fingerprint": "f1"}, hold=True)
assert result2 == result and (back2 / "out" / "scene_dense_mesh_texture.glb").read_bytes() == b"glTF its mesh", "taken up, not made again"
assert any("taking up job" in line for line in again_log), again_log
after.release(back2)
board.release(back)
assert not back.exists() and not back2.exists() and not list((TMP / "data" / "compute" / "jobs").glob("*")), "all let go"
assert not [j for j in pullwork.Board(board.db_path, board.files, lambda: image[0], ctl).jobs.values()
            if j.label == "texture again: 0123456789ab"], "and not kept over another restart"
print("held results OK")

# a reconstruction held likewise (hold=True), till its caller has noted the mesh made (let_go(out_dir))
p = project("held-mesh")
HELD = {"rules": 3, "fingerprint": "cd" * 20}
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-kept-mesh", print, True, True, None, HELD, hold=True)
time.sleep(0.5)
ply = 'mkdir -p "$JOB/out" && echo ply > "$JOB/out/mesh.ply" && echo \'@@result {"mesh": "mesh.ply", "demo": false}\''
r = worker(hal["token"], "--once", "--tasks", "reconstruct", env={**ENV, "FAKE_JOB": ply})
got["thread"].join(30)
assert "value" in got and got["value"][0].name == "mesh.ply", (got, r.stdout, r.stderr)
after = pullwork.Board(board.db_path, board.files, lambda: image[0], ctl)     # killed before it was noted
assert [j.state for j in after.jobs.values() if j.label == p.name] == ["done"], [(j.label, j.state) for j in after.jobs.values()]
board.let_go(TMP / "out-kept-mesh")
assert not list((TMP / "data" / "compute" / "jobs").glob("*")), "let go: its results with it"
assert not [j for j in pullwork.Board(board.db_path, board.files, lambda: image[0], ctl).jobs.values() if j.label == p.name]
print("held reconstruction OK")

# --- --data: jobs and the models they download somewhere other than --home, remembered -----------------------------------
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: m2", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", "--data", str(TMP / "big-disk" / "bm"), env={**ENV, "FAKE_JOB": made})
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
run = [line for line in (fake / "calls").read_text().splitlines() if line.startswith("run ")][-1]
assert f"-v {TMP / 'big-disk' / 'bm' / 'data'}:/data" in run and f"{TMP / 'big-disk' / 'bm' / 'jobs'}/" in run, run
assert json.loads((TMP / "home" / "config.json").read_text())["data"] == str(TMP / "big-disk" / "bm"), "remembered"
assert not list((TMP / "big-disk" / "bm" / "jobs").iterdir()), "and the job's folder gone after"
print("--data OK")

# --- room: for jobs under --data (or --home), and for the image in Docker's storage, before either is used -------------------
fresh_home = ["--home", str(TMP / "home-room"), "--server", URL, "--token", hal["token"], "--gpu", "none"]
r = subprocess.run([sys.executable, str(SCRIPT), *fresh_home, "--need-gb", "1e9", "--check"], env=ENV, capture_output=True, text=True, timeout=60)
assert r.returncode and "isn't room for jobs" in r.stderr and "Give --data DIR" in r.stderr, r.stdout + r.stderr
r = subprocess.run([sys.executable, str(SCRIPT), *fresh_home, "--need-gb", "1e9", "--once", "--data", str(TMP / "small-disk")], env=ENV,
                   capture_output=True, text=True, timeout=60)
assert r.returncode and "not starting" in r.stderr and "Give --data" not in r.stderr, "--data given: nothing to suggest"
r = subprocess.run([sys.executable, str(SCRIPT), *fresh_home, "--need-gb", "0", "--check"], env=ENV, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "room for jobs in" in r.stdout and "Docker's images:" in r.stdout, r.stdout + r.stderr
(fake / "have-image").unlink(missing_ok=True)
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: m3", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", env={**ENV, "FAKE_IMAGE_BYTES": str(10**15)})
assert r.returncode and "Docker keeps images in" in r.stderr and "docker image prune" in r.stderr, r.stdout + r.stderr
assert [j["state"] for j in board.state()["jobs"]] == ["queued"], "the job given back"
(TMP / "home" / "pulled.json").write_text(json.dumps(["ghcr.io/me/bouldermesh:older"]))
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": made})
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
assert "image rm ghcr.io/me/bouldermesh:older" in (fake / "calls").read_text(), "the image it pulled before is deleted"
assert json.loads((TMP / "home" / "pulled.json").read_text()) == ["ghcr.io/me/bouldermesh:abc123"]
assert board.q("SELECT trouble FROM machines WHERE id=?", hal["id"], one=True)["trouble"] is None, "over, with a job finished"
# only the layers that the images it pulled before don't already hold count: the next build, which shares its big ones,
# needs little room (a deploy's image asked room for all of itself, 24 GB for 2 MB of new layers, until Dec 23, 2026)
(fake / "have-image").unlink()
older, huge = "ghcr.io/me/bouldermesh:older", 10**15
layers = {older: {"sha256:base": huge, "sha256:was": 1000}, image[0]: {"sha256:base": huge, "sha256:now": 2000}}
(TMP / "home" / "pulled.json").write_text(json.dumps([older]))
assert json.loads((TMP / "home" / "layers.json").read_text()) == {image[0]: {"layer 0": 1000}}, "kept with the image it pulled"
(TMP / "home" / "layers.json").unlink()
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: m3 layers", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", env={**ENV, "FAKE_LAYERS": json.dumps(layers)})      # the older image is gone: all of it to pull
assert r.returncode and "needs about 3725290.3 GB (its layers, kept and unpacked)" in r.stderr, r.stdout + r.stderr
why = board.q("SELECT trouble FROM machines WHERE id=?", hal["id"], one=True)["trouble"]
assert why.startswith("its script stopped: not enough room for the job, so it's given back: Docker keeps images in "), why
assert board.current(hal["id"])["state"] == "offline" and board.current(hal["id"])["why"] == why, "the server has why it gave the job back and stopped"
assert not (TMP / "home" / "layers.json").exists()
r = worker(hal["token"], "--once", env={**ENV, "FAKE_LAYERS": json.dumps({**layers, image[0]: {"sha256:base": 1000, "sha256:now": huge}}),
                                        "FAKE_HAVE": older})        # here, but what's new is too big
assert r.returncode and "(the 931322.6 GB of its layers that aren't here yet, of 931322.6, kept and unpacked)" in r.stderr, r.stdout + r.stderr
assert json.loads((TMP / "home" / "layers.json").read_text()) == {older: layers[older]}, "the older image's layers, asked of its registry once"
r = worker(hal["token"], "--once", env={**ENV, "FAKE_LAYERS": json.dumps(layers), "FAKE_HAVE": older, "FAKE_JOB": made})
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
assert (fake / "calls").read_text().count(f"manifest inspect -v {older}") == 1, (fake / "calls").read_text()[-2000:]
assert json.loads((TMP / "home" / "layers.json").read_text()) == {image[0]: layers[image[0]]}, "the one it has now, for the next build's room"
assert json.loads((TMP / "home" / "pulled.json").read_text()) == [image[0]]
assert board.q("SELECT trouble FROM machines WHERE id=?", hal["id"], one=True)["trouble"] is None
board.q("UPDATE machines SET diag_asked=NULL WHERE id=?", hal["id"])
# Docker failing to start the container (exit 125, as on hal-2 with its disk full, Nov 15): given back, with Docker's
# own words, not failed
got = in_thread(board.task, "beta", {"mesh/cameras.json": src / "cameras.json"}, {"why": "test"}, "beta: m4", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": "echo 'docker: Error response from daemon: no space left on device.'; "
                                                         "echo \"Run 'docker run --help' for more information\"; exit 125"})
assert "Docker couldn't run it: docker: Error response from daemon: no space left on device." in r.stdout, r.stdout + r.stderr
gave = board.current(hal["id"])
assert gave["state"] == "idle" and gave["why"].startswith("gave back beta (beta: m4) ") and \
    gave["why"].endswith("after taking it: Docker couldn't run it: docker: Error response from daemon: no space left on device."), gave
assert [j["state"] for j in board.state()["jobs"]] == ["queued"], "Docker's own failure gives the job back"
r = worker(hal["token"], "--once", env={**ENV, "FAKE_JOB": made})
got["thread"].join(30)
assert "value" in got, (got, r.stdout, r.stderr)
shutil.rmtree(got["value"][1])
print("room OK")

# --- a machine that won't run the image asked for gives the job back, and stops -------------------------------------------
p = project("prefix")
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out6", print)
time.sleep(0.5)
r = worker(hal["token"], "--once", "--image-prefix", "ghcr.io/someone-else/")
assert r.returncode and "only runs images starting ghcr.io/someone-else/" in r.stderr, r.stderr
assert board.q("SELECT trouble FROM machines WHERE id=?", hal["id"], one=True)["trouble"] == \
    "its script stopped: the server asked for ghcr.io/me/bouldermesh:abc123, and this machine only runs images starting ghcr.io/someone-else/"
board._trouble(board.machine(hal["token"]), None)
board.q("UPDATE machines SET diag_asked=NULL WHERE id=?", hal["id"])
st = board.state()
assert [j["state"] for j in st["jobs"]] == ["queued"], st["jobs"]
ctl.stop()
got["thread"].join(10)
ctl.begin()
print("image prefix OK")

# --- a machine registering itself: no climbs until it's approved, or with the admin page's leave, meshing whose results wait --
rules = dict(pullwork.RULES)
board.rules = lambda: rules
news: list = []
board.registered = news.append
reg_home = TMP / "home-reg"


def registered_worker(*extra: str, ok: bool = True) -> str:
    r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--home", str(reg_home), "--gpu", "none", "--tasks", ALL_TASKS, *extra], env=ENV,
                       capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    assert (r.returncode == 0) is ok, r.stdout + r.stderr
    return r.stdout + r.stderr


out = registered_worker("--check", "--name", "lab  box")
assert "as 'lab-box'" in out and "waiting for approval; no climbs until then" in out, out
lab_token = json.loads((reg_home / "config.json").read_text())["token"]
lab = board.machine(lab_token)
assert lab_token.startswith("bmw_") and lab["status"] == "provisional" and [n["id"] for n in news] == [lab["id"]]
assert board.work(lab, ip, {"version": 2}) == {"wait": pullwork.APPROVAL_WAIT, "why": "waiting for approval by whoever runs this site", "provisional": True}
assert next(m for m in board.state()["machines"] if m["name"] == "lab-box")["status"] == "awaiting approval"
rules["provisional_work"] = True
board.jobs["b" * 12] = pullwork.Job(id="b" * 12, label="beta: x", input=TMP / "none.tar", size=1, internet=False, image=image[0],
                                    task="beta", version=2)
assert "wait" in board.work(lab, ip, {"version": 2}), "only meshing: not finding beta, or size"
del board.jobs["b" * 12]
p = project("held")
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-held", print)
r = registered_worker("--once")
got["thread"].join(60)
assert isinstance(got.get("error"), compute.ComputeUnavailable) and "waits for approval" in str(got["error"]), (got, r)
held = TMP / "data" / "compute" / "held"
assert (held / "held.tar").exists() and json.loads((held / "held.json").read_text())["machine"] == lab["id"]
assert not (TMP / "out-held").exists() and next(m for m in board.state()["machines"] if m["name"] == "lab-box")["held"] == 1
try:
    board.reconstruct(p / "photos", p / "work", TMP / "out-held", print)
    raise AssertionError("its machine still waits")
except compute.ComputeUnavailable as e:
    assert "waits for approval" in str(e) and not board.jobs, "at once, with no new job"
board.approve(lab["id"])
logged = []
mesh, demo = board.reconstruct(p / "photos", p / "work", TMP / "out-held", logged.append)
assert mesh.exists() and mesh.parent == TMP / "out-held" and not list(held.glob("*")), (mesh, list(held.glob("*")))
assert any("before it was approved" in line for line in logged), logged
(p / "photos" / "p0.jpg").write_bytes(b"other")      # held from other photos than the climb has now: not taken
(held / "held.json").write_text(json.dumps({"machine": lab["id"], "inputs": [], "result": {}}))
(held / "held.tar").write_bytes(b"x")
assert board._take_held(p, {"photos": p / "photos"}, print) is None and not list(held.glob("*"))
# turned down: what it made goes, and its token says so
nobody = board.register("bmw_" + "z" * 40, " \t ", "198.51.100.7")
assert nobody["name"] == "machine" and nobody["status"] == "provisional"
(held / "other.json").write_text(json.dumps({"machine": nobody["id"]}))
(held / "other.tar").write_bytes(b"x")
board.revoke(nobody["id"], "denied")
assert not list(held.glob("other.*"))
assert "turned down" in call("/worker/api/work", {"version": 2}, "bmw_" + "z" * 40)[1]["error"]
# the script forgets a token the server no longer takes, says so, and registers a new one as with none
for token, says in (("bmw_" + "z" * 40, "this machine was turned down by whoever runs this site"), ("bmw_" + "u" * 40, "unknown token")):
    r = worker(token, "--check")
    new = json.loads((TMP / "home" / "config.json").read_text())["token"]
    assert r.returncode == 0 and f"warning: {URL} no longer takes this machine's token ({says}" in r.stdout, r.stdout + r.stderr
    assert "Forgot it, and registering a new one" in r.stdout and "knows this token as" in r.stdout and "Traceback" not in r.stderr
    assert new != token and board.machine(new)["status"] == "provisional", (new, token)
r = worker("bmw_" + "u" * 40, "--once")
assert r.returncode == 0 and "no longer takes this machine's token" in r.stdout and "Traceback" not in r.stderr, r.stdout + r.stderr
r = subprocess.run([sys.executable, str(SCRIPT), "--home", str(TMP / "home"), "--forget-token"], env=ENV, capture_output=True, text=True,
                   timeout=60, stdin=subprocess.DEVNULL)
conf = json.loads((TMP / "home" / "config.json").read_text())
assert r.returncode == 0 and "forgot the token" in r.stdout and "token" not in conf and conf["server"] == URL, (r.stdout, conf)
out = subprocess.run([sys.executable, str(SCRIPT), "--home", str(TMP / "home"), "--register", "--name", "again", "--check"], env=ENV,
                     capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
again = json.loads((TMP / "home" / "config.json").read_text())["token"]
assert out.returncode == 0 and "as 'again'" in out.stdout and again != "bmw_" + "u" * 40, out.stdout + out.stderr
assert board.machine(again)["status"] == "provisional", "--register: a new token in place of the remembered one"
assert call("/worker/api/register", {"version": 2}, "short")[0] == 400
st, j = call("/worker/api/register", {"version": 2, "name": "x"}, lab_token)
assert st == 200 and j["name"] == "lab-box" and j["status"] == "approved", "registering again is harmless"
print("registering OK")

# --- remote_job.py's other jobs, here: what they make in the mesh's folder goes in out/, and nothing else -----------------
import contextlib  # noqa: E402

import beta  # noqa: E402
import remote_job  # noqa: E402
import scale  # noqa: E402
from climbs import youtube  # noqa: E402

job = TMP / "remote-job"
(job / "mesh").mkdir(parents=True)
(job / "photos").mkdir()
(job / "task.json").write_text(json.dumps({"climbs": [{"name": "Alpha"}], "videos": {}, "known": None}))
seen = {}
beta.find = lambda mesh, photos, log, report, seconds=None: [report("video 1 of 2: frame 1 of 8", beta.progress_at(0, 2, (0, 8), 5.0, 0.0)),
                                               (mesh / "beta.json").write_text("{}"), (mesh / "beta_0123abcd.jpg").write_bytes(b"j"),
                                       (mesh / "notes.html").write_text("x"), seen.update(via=youtube.via, cache=youtube.VIDEO_CACHE)]
scale.estimate = lambda mesh, photos, masks, climbs, videos, log, known=None: [(mesh / "scale.json").write_text("{}"),
                                                                              seen.update(climbs=climbs, masks=masks)]
printed = io.StringIO()
with contextlib.redirect_stdout(printed):
    assert remote_job.task(job, "beta", lambda line: None) == 0
    assert remote_job.task(job, "scale", lambda line: None) == 0
assert sorted(f.name for f in (job / "out").iterdir()) == ["beta.json", "beta_0123abcd.jpg", "scale.json"]
told = [ln for ln in printed.getvalue().splitlines() if ln.startswith("@@progress beta ")]
assert len(told) == 1 and json.loads(told[0].split(" ", 3)[3])["text"] == "video 1 of 2: frame 1 of 8", told
assert '"files": ["beta.json", "beta_0123abcd.jpg"]' in printed.getvalue() and '"files": ["scale.json"]' in printed.getvalue()
assert seen == {"via": "volunteers", "cache": job / "videos", "climbs": [{"name": "Alpha"}], "masks": None}, "never YouTube from there"
youtube.via = "volunteers_when_refused"
print("remote_job's other jobs OK")

# --- an area's settings for COLMAP's mapper go with its reconstructions, as task.json, only to scripts that take one ------
import meshopts  # noqa: E402

photos_only = {"photos": job / "photos"}
# a job's files are those the machines' script lets it hold (its INPUTS, by each one's first folder): anything else would
# die at once on every machine, so the board refuses it (a splat's kept placing, sent by its name alone, did: Dec 23, 2026)
script_holds = eval(re.search(r"^INPUTS = (\(.*?\))\s*#[^\n]*\nSEND_EVERY", SCRIPT.read_text(), re.S | re.M)[1])   # (a tuple of strings, with comments)
assert tuple(script_holds) == pullwork.JOB_HOLDS, (script_holds, pullwork.JOB_HOLDS)
for bad in ("scene-placing.npz", "notes/a.txt", "../photos/a.jpg", "/etc/passwd"):
    try:
        board._new_job("splat", {"scenery/a.jpg": photos_only["photos"], bad: photos_only["photos"]}, {}, "bad", image[0])
        raise SystemExit(f"a job given {bad!r} wasn't refused")
    except ValueError as e:
        assert repr(bad) in str(e) and "JOB_HOLDS" in str(e), e
plain = board._new_job("reconstruct", photos_only, {"internet": True}, "plain", image[0])
told = board._new_job("reconstruct", photos_only, {"internet": True, "mapper": {"retry_below": 0.6, "more": 2}}, "told", image[0])
with tarfile.open(plain.input) as t:
    assert "task.json" not in t.getnames() and plain.version == 1
with tarfile.open(told.input) as t:
    assert json.loads(t.extractfile("task.json").read())["mapper"] == {"retry_below": 0.6, "more": 2} and told.version == 2
for j in (plain, told):
    del board.jobs[j.id]
    j.input.unlink()
got = {}
real_reconstruct = remote_job.pipeline.reconstruct
remote_job.pipeline.reconstruct = lambda *a, **k: (got.update(mapper=meshopts.mapper()), (job / "out" / "mesh.glb", False))[1]
argv = sys.argv
try:
    for told_it, want in ((None, meshopts.MAPPER), ({"retry_below": 0.6, "more": 2}, {**meshopts.MAPPER, "retry_below": 0.6, "more": 2}),
                         ({"texture_every": 1}, {**meshopts.MAPPER, "texture_every": 1})):
        (job / "task.json").write_text(json.dumps({"mapper": told_it} if told_it else {}))
        sys.argv = ["remote_job.py", str(job), "--internet"]
        with contextlib.redirect_stdout(io.StringIO()):
            assert remote_job.main() == 0
        assert got["mapper"] == want, got
finally:
    remote_job.pipeline.reconstruct, sys.argv = real_reconstruct, argv
print("the mapper's settings OK")

# --- the script updating itself when the server serves a newer one: between jobs, never during one ---------------------
NEWER = """#!/usr/bin/env python3
VERSION = 99
import sys, pathlib
pathlib.Path(__file__).with_name("ran.json").write_text(__import__("json").dumps(sys.argv[1:]))
"""
newer = TMP / "served" / "bouldermesh_worker.py"
newer.parent.mkdir()
newer.write_text(NEWER)
served, pullwork.SCRIPT = pullwork.SCRIPT, newer
here = TMP / "wrun" / "bouldermesh_worker.py"       # a copy, outside a git checkout, as a machine has it
here.parent.mkdir()
shutil.copy2(SCRIPT, here)
args = ["--server", URL, "--token", hal["token"], "--home", str(TMP / "home"), "--gpu", "none"]
try:
    for extra in (["--check"], ["--once"], ["--once", "--no-auto-update"]):
        r = subprocess.run([sys.executable, str(here), *args, *extra], env=ENV, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0 and here.read_bytes() == SCRIPT.read_bytes(), r.stdout + r.stderr
        assert ("newer version of this script (99)" in r.stdout) == (extra != ["--check"]), r.stdout
    r = subprocess.run([sys.executable, str(here), *args, "--register"][:-1], env=ENV, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and f"updated itself from version {SCRIPT_VERSION} to 99" in r.stdout and here.read_text() == NEWER, r.stdout + r.stderr
    assert json.loads((here.parent / "ran.json").read_text()) == args, "started again with the same arguments"
    assert (TMP / "home" / "previous.py").read_bytes() == SCRIPT.read_bytes(), "the one before kept"
    assert not board.jobs or all(j.machine != hal["id"] for j in board.jobs.values()), "given no job meanwhile"
    r = subprocess.run([sys.executable, str(SCRIPT), *args, "--once"], env=ENV, capture_output=True, text=True, timeout=120)
    assert "it doesn't update itself (it's in a git checkout" in r.stdout and SCRIPT.read_bytes() != NEWER.encode(), r.stdout
    assert board.q("SELECT client FROM machines WHERE id=?", hal["id"], one=True)["client"].endswith(
        "; won't update itself: it's in a git checkout"), "and the server's told why"
    other = TMP / "their-repo" / "tools"     # downloaded into another repository's folder, untracked: it updates itself
    other.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(other.parent)], check=True)
    theirs = other / "bouldermesh_worker.py"
    shutil.copy2(SCRIPT, theirs)
    r = subprocess.run([sys.executable, str(theirs), *args], env=ENV, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and f"updated itself from version {SCRIPT_VERSION} to 99" in r.stdout and theirs.read_text() == NEWER, r.stdout + r.stderr
    # the real script, served: the server reads its version, and a copy as version 4 had it (a comment after its number,
    # and the stricter check of the one it downloads) takes it in place, and runs it
    import registration     # noqa: E402
    pullwork.SCRIPT = SCRIPT
    assert registration.served_script(SCRIPT)["version"] == SCRIPT_VERSION
    assert re.search(rb"^VERSION = (\d+)$", SCRIPT.read_bytes(), re.M), "alone on its line, as scripts before 8 read it"
    old = re.sub(r"^VERSION = \d+$", "VERSION = 4                 # as 4 had it", SCRIPT.read_text(), count=1, flags=re.M)
    assert old.count('rb"^VERSION = (\\d+)\\b"') == 1
    here.write_text(old.replace('rb"^VERSION = (\\d+)\\b"', 'rb"^VERSION = (\\d+)$"'))
    proc = subprocess.Popen([sys.executable, str(here), *args], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(300):
            if here.read_bytes() == SCRIPT.read_bytes():
                break
            time.sleep(0.1)
    finally:
        proc.terminate()
        out = proc.communicate(timeout=60)[0]
    assert here.read_bytes() == SCRIPT.read_bytes() and f"updated itself from version 4 to {SCRIPT_VERSION}" in out, out
finally:
    pullwork.SCRIPT = served
print("updating itself OK")

# --- holding back while its owner's work keeps its GPU busy, or its memory is short; and what the server keeps of it -----
box = board.add("gpu-box")
mb = lambda: board.machine(box["token"])     # noqa: E731
asks = {"version": SCRIPT_VERSION, "gpu": True}
r = board.work(mb(), "10.0.0.9", {**asks, "held": "others keep its GPU busy (85% over the last 3 min, over 50%)"})
assert r["held"] and "others keep its GPU busy" in r["why"] and board.current(box["id"])["state"] == "held back", r
assert board.held_why() is None, "hal, there too, isn't held back"
assert board.work(mb(), "10.0.0.9", asks) == {"wait": pullwork.POLL} and board.current(box["id"])["state"] == "idle"
many = TMP / "many"
(many / "photos").mkdir(parents=True)
for i in range(30):
    (many / "photos" / f"p{i}.jpg").write_bytes(b"x")
big = board._new_job("reconstruct", {"photos": many / "photos"}, {"internet": True}, "big", image[0])
assert big.gpu_mb == 6300 + 1000 + 100 * 20 == pullwork.gpu_need_mb("reconstruct", 30) and pullwork.gpu_need_mb("reconstruct", 1) == 7600
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 5000})
assert r["held"] and "its GPU has 4.9 GB free, and the next job may need 9.1 GB" in r["why"] and big.state == "queued", r
small = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 1500, "gpu_total_mb": 3072})     # a card no job fits on, however free: said as that
assert not small.get("held") and small["why"] == "nothing for it: only meshing is waiting, which may need 3.9 GB of GPU memory, more than its GPU has (3.0 GB in all)", small
assert board.current(box["id"])["state"] == "idle", "not held back: nothing waiting fits it, rather than its owner's use"
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 5000, "gpu_total_mb": 24576})
assert board.current(box["id"])["why"].startswith("its GPU has 4.9 GB"), "the same state: only the reason replaced"
# a script that watches its GPU but couldn't say its memory (16, asking as it started: given a 9.3 GB job on an 8 GB
# card) gets no new job; one that says only what it has in all is held to that
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": None, "gpu_total_mb": None})
assert r["held"] and "its GPU's memory isn't known yet" in r["why"] and big.state == "queued", r
# a GPU too small for VGGT in all (8 GB) meshes for less (MESH_GPU_MB), and hands the job back if VGGT is needed: it
# then waits for a GPU big enough, not counted as the machine's failure; a 24 GB card with 5 GB free still waits
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 7000, "gpu_total_mb": 8192})
assert r["job"]["id"] == big.id and big.gpu_least == pullwork.MESH_GPU_MB, r
failed_before = board.q("SELECT failed FROM machines WHERE id=?", box["id"])[0]["failed"]
board.finish(mb(), big.id, {"status": "failed", "error": "FAILED: its GPU has 8192 MB in all, and VGGT may need 9300 MB: "
                                                          "handed back for a bigger GPU (needs_gpu_mb=9300)"})
assert big.state == "queued" and big.gpu_mb == big.gpu_least == 9300 and big.machine is None, big
assert board.q("SELECT failed FROM machines WHERE id=?", box["id"])[0]["failed"] == failed_before
assert board.q("SELECT outcome FROM machine_jobs WHERE id=?", big.id)[0]["outcome"] == "handed back"
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": None, "gpu_total_mb": 8192})
assert not r.get("held") and "may need 9.1 GB of GPU memory, more than its GPU has (8.0 GB in all)" in r["why"] and big.state == "queued", r
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 12000})
assert r["job"]["id"] == big.id and board.current(box["id"]) == {**board.current(box["id"]), "state": "working", "why": "big"}
del board.jobs[big.id]
big.input.unlink()
# own photos of 24 MP: GPU SIFT needs about 8.6 GB for them (siftmem.py), so an 8 GB card isn't given them (on disco
# it left 64 of 78 out, Dec 2026); a big one with the room is
from PIL import Image
phone = TMP / "phone"
(phone / "photos").mkdir(parents=True)
Image.new("RGB", (5712, 4284)).save(phone / "photos" / "IMG_1.jpg")
own = board._new_job("reconstruct", {"photos": phone / "photos"}, {"internet": False}, "phone", image[0])
assert own.gpu_least == own.gpu_mb >= 8600 and own.gpu_least == pullwork.siftmem.need_mb([phone / "photos" / "IMG_1.jpg"], False), own
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 8037, "gpu_total_mb": 8192})
assert "job" not in r and own.state == "queued", r
r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 12000, "gpu_total_mb": 24576})
assert r["job"]["id"] == own.id, r
del board.jobs[own.id]
own.input.unlink()
# whose work goes first: a job made later for the owner is taken before one waiting that an account added and nobody
# approved; approving that one moves it ahead of a mesh being made again because it's old
with pullwork.priority(pullwork.PRIO_UNAPPROVED):
    added = board._new_job("reconstruct", {"photos": many / "photos"}, {"internet": True}, "added-by-ana", image[0])
with pullwork.priority(pullwork.PRIO_BACKFILL):
    again = board._new_job("reconstruct", {"photos": many / "photos"}, {"internet": True}, "old-again", image[0])
mine = board._new_job("reconstruct", {"photos": many / "photos"}, {"internet": True}, "the-owners", image[0])
assert (added.prio, again.prio, mine.prio) == (4, 3, 0) and board.reprioritise("added-by-ana", pullwork.PRIO_USER) == 1 and added.prio == 2
took = []
for _ in range(3):
    r = board.work(mb(), "10.0.0.9", {**asks, "gpu_free_mb": 12000})
    took.append(board.jobs[r["job"]["id"]].label)
    del board.jobs[r["job"]["id"]]
assert took == ["the-owners", "added-by-ana", "old-again"], took
for j in (added, again, mine):
    j.input.unlink()
# gone quiet: offline from CONNECTED after it was last heard from, by the sweep or when it asks again
board.q("UPDATE machines SET last_seen=? WHERE id=?", time.time() - 600, box["id"])
board.seen[box["id"]] = time.time() - 600
board.sweep()
assert board.current(box["id"])["state"] == "offline" and abs(board.current(box["id"])["start"] - (time.time() - 600 + pullwork.CONNECTED)) < 5
assert board.work(mb(), "10.0.0.9", asks) == {"wait": pullwork.POLL} and board.current(box["id"])["state"] == "idle"
states = [c["state"] for c in board.changes(200) if c["name"] == "gpu-box"]
assert states[0] == "idle" and "offline" in states and states.count("held back") == 3, states   # around the idles of cards too small
# its shares of a day: as recorded, with an open record of one gone quiet counted as offline
quiet = board.add("quiet-box")
now = time.time()
for state, start, end in (("working", now - 4 * 3600, now - 3 * 3600), ("idle", now - 3 * 3600, now - 3600), ("held back", now - 3600, None)):
    board.q("INSERT INTO machine_states VALUES(?,?,?,?,?)", quiet["id"], state, None, start, end)
board.q("UPDATE machines SET last_seen=? WHERE id=?", now - 1800 - pullwork.CONNECTED, quiet["id"])
sh = board.shares(quiet["id"], now - 86400)
assert sh["hours"] == 4.0 and sh["working"] == 0.25 and sh["idle"] == 0.5 and sh["held back"] == 0.125 and sh["offline"] == 0.125, sh
assert board.shares(quiet["id"], now - 2 * 3600)["idle"] == 0.5, "only since"
st = {m["name"]: m for m in board.state()["machines"]}
assert st["quiet-box"]["day"] == sh and st["gpu-box"]["now"]["state"] == "idle" and "changes" in board.state()
# the script: holding back while others keep its GPU busy, and taking climbs again once it's quiet
gpu_file = TMP / "gpu.csv"
gpu_file.write_text("90, 3000, 24576")
genv = {**ENV, "FAKE_GPU": str(gpu_file), "BOULDERMESH_GPU_WINDOWS": "0.1,0.6,1.2"}
proc = subprocess.Popen([sys.executable, str(SCRIPT), "--server", URL, "--token", box["token"], "--home", str(TMP / "gbox"), "--gpu", "all"],
                        env=genv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
pullwork.POLL, poll = 0.3, pullwork.POLL
try:
    def wait_state(state, why_has="", seconds=30):
        for _ in range(int(seconds * 10)):
            c = board.current(box["id"])
            if c and c["state"] == state and why_has in (c["why"] or ""):
                return c
            time.sleep(0.1)
        raise AssertionError(f"not {state}: {board.current(box['id'])}")
    wait_state("held back", "others keep its GPU busy")
    gpu_file.write_text("3, 3000, 24576")
    wait_state("idle")
finally:
    proc.terminate()
    out = proc.communicate(timeout=30)[0]
    pullwork.POLL = poll
assert "no climbs for now: held back: others keep its GPU busy" in out and out.count("others keep its GPU busy") == 1, out
r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", box["token"], "--home", str(TMP / "gbox"), "--once",
                    "--need-ram-gb", "1e6"], env=genv, capture_output=True, text=True, timeout=60)
c = board.current(box["id"])
assert c["state"] == "idle" and "taking only beta, bowl, filter, makers, pack, repack, scale, thumb for now (" in c["why"] and "a climb may need 1e+06 GB" in c["why"], (c, r.stdout)
r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", box["token"], "--home", str(TMP / "gbox-meshing"), "--once",
                    "--need-ram-gb", "1e6", "--tasks", "reconstruct"], env=genv, capture_output=True, text=True, timeout=60)
assert "GB of memory free, and a climb may need 1e+06 GB" in r.stdout and board.current(box["id"])["state"] == "held back", r.stdout
board.work(board.machine(box["token"]), "10.0.0.5", {"version": SCRIPT_VERSION, "held": "taking all again"})    # as it was
print("holding back OK")

# --- memory short for a climb, not for a light job (script 32 on): only filtering, beta and size meanwhile ------------
lean = board.add("lean-box")
ml = lambda: board.machine(lean["token"])  # noqa: E731
pj = project("lean-mesh")
climb = board._new_job("reconstruct", {"photos": pj / "photos"}, {}, "lean climb", image[0])
asks = {"version": SCRIPT_VERSION, "gpu": True, "gpu_free_mb": 20000, "gpu_total_mb": 24576, "short": "18 GB of memory free, and a climb may need 24 GB",
        "short_tasks": ["filter", "beta", "scale"], "tasks": ["reconstruct", "beta", "scale", "filter"]}
got = board.work(ml(), "10.0.0.9", asks)
assert "job" not in got and "taking only beta, filter, scale for now (18 GB of memory free" in got["why"], got
light = board._new_job("beta", {"photos": pj / "photos"}, {}, "lean beta", image[0])
got = board.work(ml(), "10.0.0.9", asks)
assert got["job"]["id"] == light.id and got["job"]["task"] == "beta", got
assert board.takes[lean["id"]] == {"reconstruct", "beta", "scale", "filter"}, "it still takes climbs, once memory's free"
board._drop(light)
got = board.work(ml(), "10.0.0.9", {k: v for k, v in asks.items() if k not in ("short", "short_tasks")})
assert got["job"]["id"] == climb.id, got
board._drop(climb)
print("light jobs while memory is short for a climb OK")

# --- a climb killed for memory on one machine: its next try only for a machine with more memory free (Dec 3, 2026: a
# capture's ReconstructMesh on disco, 30 GB) ------------------------------------------------------------------------
roomy = board.add("roomy-box")
mr = lambda: board.machine(roomy["token"])  # noqa: E731
pm = project("big-capture")
ran_out = board._new_job("reconstruct", {"photos": pm / "photos"}, {}, "big capture", image[0])
want = {k: v for k, v in asks.items() if k not in ("short", "short_tasks")}
board.work(mr(), "10.0.0.8", {**want, "memory_gb": 150})    # heard from: the most memory free lately
board._drop(ran_out)
said = []
ran_out.machine, ran_out.machine_name, ran_out.machine_mem = lean["id"], "lean-box", 28.0
board._note_oom(pm, ran_out, said.append)
assert pullwork.mem_need(pm) == 42.0 and "42 GB of memory free (lean-box had 28 GB)" in said[0], (pullwork.mem_need(pm), said)
again = board._new_job("reconstruct", {"photos": pm / "photos"}, {}, "big capture", image[0], mem_gb=pullwork.mem_need(pm))
got = board.work(ml(), "10.0.0.9", {**want, "memory_gb": 28})
assert "job" not in got, got
got = board.work(mr(), "10.0.0.8", {**want, "memory_gb": 150, "link": {"up": 12e6, "down": 40e6}})
assert got["job"]["id"] == again.id, got
assert "took it after 0 s (its link here lately: 40.0 MB/s down, 12.0 MB/s up)" in again.lines[-1], again.lines
row = board.q("SELECT up_bps, down_bps, mem_gb FROM machines WHERE id=?", roomy["id"], one=True)
assert row == {"up_bps": 12e6, "down_bps": 40e6, "mem_gb": 150}, row
assert board.most_memory() >= 150, "(the scripts run here say what this machine has)"
board._drop(again)
# no machine with more: left to any, as before
(pm / pullwork.MEM_FILE).unlink()
ran_out.machine_mem = 200.0
board._note_oom(pm, ran_out, said.append)
assert pullwork.mem_need(pm) == 0.0, "none has more than it had"
print("a climb killed for memory goes to a machine with more OK")

# --- a machine kept for some kinds of job only, and a test for one machine alone, in the image it names for the CPU ------
tester = board.add("EC2 r6i.4xlarge")
other = board.add("other-box")
mt, mo = (lambda: board.machine(tester["token"])), (lambda: board.machine(other["token"]))  # noqa: E731
board.reserve(tester["id"], ["texturetest"])
try:
    board.reserve(tester["id"], ["nonsense"])
    raise AssertionError("only kinds of job there are")
except ValueError:
    pass
cpu_asks = {"version": SCRIPT_VERSION, "gpu": False, "tasks": ["filter", "beta", "texturetest"], "memory_gb": 120}
climb = board._new_job("beta", {"photos": pj / "photos"}, {}, "some beta", image[0])
got = board.work(mt(), "10.0.0.7", cpu_asks)
assert "job" not in got and "kept for texture tests" in got["why"], got
assert board.takes[tester["id"]] == {"texturetest"}, "counted for its kind alone (able())"
test = board._new_job("texturetest", {"scene": pj / "photos"}, {"scene": "s.mvs"}, "texture test: t1", image[0],
                      on=tester["id"], cpu_image="ghcr.io/me/bouldermesh:abc123-server")
got = board.work(mo(), "10.0.0.6", cpu_asks)
assert got["job"]["id"] == climb.id, "not the test, which is for its machine alone"
got = board.work(mt(), "10.0.0.7", cpu_asks)
assert got["job"]["id"] == test.id and got["job"]["image"] == "ghcr.io/me/bouldermesh:abc123-server", got
mine = [m for m in board.state()["machines"] if m["id"] == tester["id"]][0]
assert mine["reserve"] == ["texturetest"] and mine["mem_gb"] == 120, mine
board._drop(test)
board._drop(climb)
board.reserve(tester["id"], None)
climb = board._new_job("beta", {"photos": pj / "photos"}, {}, "some beta", image[0])
assert board.work(mt(), "10.0.0.7", cpu_asks)["job"]["id"] == climb.id, "any work again"
board._drop(climb)
board.revoke(tester["id"])
board.revoke(other["id"])
print("machines kept for tests, and tests for one machine OK")

# --- a GPU's details as nvidia-smi has them, sent as the script starts (script 20 on), and diagnostics when asked ----------
card = board.add("card-box")
mc = lambda: board.machine(card["token"])     # noqa: E731
info = {"gpus": [{"name": "NVIDIA GeForce RTX 2070", "total_mb": 8192.0, "used_mb": 800.0, "free_mb": 7392.0, "util": None,
                  "driver": "550.54"}], "cuda": "12.4", "error": None}
r = board.work(mc(), "10.0.0.7", {"version": SCRIPT_VERSION, "gpu": True, "gpu_free_mb": 7392, "gpu_total_mb": 8192, "gpu_info": info})
assert json.loads(board.q("SELECT gpu_info FROM machines WHERE id=?", card["id"], one=True)["gpu_info"])["cuda"] == "12.4"
board.work(mc(), "10.0.0.7", {"version": SCRIPT_VERSION, "gpu": True, "gpu_free_mb": 7392})
assert json.loads(board.q("SELECT gpu_info FROM machines WHERE id=?", card["id"], one=True)["gpu_info"])["cuda"] == "12.4", "kept"
st = {m["name"]: m for m in board.state()["machines"]}
assert st["card-box"]["gpu_info"]["gpus"][0]["name"] == "NVIDIA GeForce RTX 2070", st["card-box"]
# diagnostics: asked on the admin page, asked for with every answer until they come, then not
assert board.asks(mc()) == {}
assert board.ask_diagnostics(card["id"])["name"] == "card-box" and board.asks(mc()) == {"diagnostics": True}
assert board.ask_diagnostics("nope") is None
board.diagnostics(mc(), {"report": {"version": 19, "doing": {"what": "asking for work", "since": 1, "for_s": 3}}})
assert board.asks(mc()) == {} and board.diagnostics_of(card["id"])["report"]["doing"]["what"] == "asking for work"
board.ask_diagnostics(card["id"])
board.diagnostics(mc(), {"declined": "its owner turned diagnostics off (--no-diagnostics)"})
assert board.diagnostics_of(card["id"])["report"] == {"declined": "its owner turned diagnostics off (--no-diagnostics)"}
# the script: says what nvidia-smi has of its GPU as it starts, sends its diagnostics when asked, and none with --no-diagnostics
board.ask_diagnostics(box["id"])
denv = {**ENV, "FAKE_GPU": str(gpu_file), "FAKE_GPU_INFO": "NVIDIA GeForce RTX 2070, 8192, 800, 7392, [N/A], 550.54"}
(TMP / "gbox" / "data" / "models").mkdir(parents=True, exist_ok=True)
(TMP / "gbox" / "data" / "models" / "weights.bin").write_bytes(b"\0" * (12 * 2**20))
(TMP / "gbox" / "holiday").mkdir(exist_ok=True)     # its owner's, beside the script's own (as --data on a shared disk has)
(TMP / "gbox" / "holiday" / "film.bin").write_bytes(b"\0" * (12 * 2**20))
gpu_file.write_text("[N/A], 800, 8192")     # a card whose utilization nvidia-smi can't give: its memory still read
then = time.time() - 8 * 86400      # a job's folder left by a run that died goes as the script starts, once it's a week old
left, fresh, other = (TMP / "gbox" / "jobs" / n for n in ("0123456789ab", "ba9876543210", "notes"))
for d in (left, fresh, other):
    (d / "job").mkdir(parents=True)
    (d / "job" / "photo.jpg").write_bytes(b"x" * 1000)
for p in (left / "job", left, other / "job", other):
    os.utime(p, (then, then))
r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", box["token"], "--home", str(TMP / "gbox"), "--once",
                    "--gpu", "all"], env=denv, capture_output=True, text=True, timeout=120)
assert not left.exists() and fresh.exists() and other.exists(), "only a folder named as a job's, and a week untouched"
assert "deleted job 0123456789ab's folder (0.0 GB), left 8 days ago by a run of this script that stopped before it could" in r.stdout, r.stdout
shutil.rmtree(fresh)
shutil.rmtree(other)
assert "GPU, as nvidia-smi has it: NVIDIA GeForce RTX 2070, 8.0 GB, driver 550.54, CUDA 12.4" in r.stdout, r.stdout
assert "the server asked for this machine's diagnostics: sent" in r.stdout, r.stdout
d = board.diagnostics_of(box["id"])
assert d["report"]["version"] == SCRIPT_VERSION and d["report"]["gpu"]["gpus"][0]["util"] is None and d["report"]["log"], d["report"]
assert d["report"]["doing"]["what"] == "asking for work" and d["gpu_info"]["gpus"][0]["total_mb"] == 8192.0, d
assert d["report"]["used_gb"] == {str(TMP / "gbox" / "data"): 0.01}, "its own folders of 10 MB and more, in GB: nothing of what's beside them"
assert "isn't known yet" not in (board.current(box["id"])["why"] or ""), "its memory was read"
board.ask_diagnostics(box["id"])
r = subprocess.run([sys.executable, str(SCRIPT), "--server", URL, "--token", box["token"], "--home", str(TMP / "gbox"), "--once",
                    "--gpu", "all", "--no-diagnostics"], env=denv, capture_output=True, text=True, timeout=120)
assert "turned off here (--no-diagnostics)" in r.stdout and "declined" in board.diagnostics_of(box["id"])["report"], r.stdout
assert board.q("SELECT client FROM machines WHERE id=?", box["id"], one=True)["client"].endswith("; sends no diagnostics")
assert json.loads((TMP / "gbox" / "config.json").read_text())["diagnostics"] is False, "remembered"
# what a job is, for its machine's log: the board's describe(), given to the machine with the job
said = []
board.describe = lambda task, label: said.append((task, label)) or {"what": f"meshing {label}", "url": "https://x.example/m/abc", "else": "no"}
dj = board._new_job("reconstruct", {"photos": many / "photos"}, {"internet": True}, "described", image[0])
r = board.work(mc(), "10.0.0.7", {"version": SCRIPT_VERSION, "gpu": True, "gpu_free_mb": 24576})
assert r["job"]["what"] == "meshing described" and r["job"]["url"] == "https://x.example/m/abc" and "else" not in r["job"], r
assert said == [("reconstruct", "described")]
board.describe = lambda task, label: 1 / 0      # its words are lost, not the job
board.jobs[dj.id].state = "queued"
r = board.work(mc(), "10.0.0.7", {"version": SCRIPT_VERSION, "gpu": True, "gpu_free_mb": 24576})
assert r["job"]["id"] == dj.id and "what" not in r["job"], r
board.describe = lambda task, label: {}
del board.jobs[dj.id]
dj.input.unlink()
print("GPU details and diagnostics OK")

# --- machines joining and leaving (presence.py): told when one starts being heard from or stops, not as it's held back,
# and each at most once in an hour, so that one dropping out and back in tells where it ended up
import presence  # noqa: E402

came: list = []
board.came_went = lambda m, state, why: came.append((m["name"], state, why))
board.q("UPDATE machines SET told=CASE WHEN active_at>? THEN 'here' ELSE 'gone' END, told_at=NULL", time.time() - pullwork.GONE_AFTER)
board.presence()
came.clear()
pat = board.add("pat")
r = worker(pat["token"], "--check", "--home", str(TMP / "pat"))
board.presence()
assert came == [], "a token's check isn't joining"
r = worker(pat["token"], "--once", "--home", str(TMP / "pat"), "--need-ram-gb", "1e6")       # it asks, held back, and stops
assert board.q("SELECT bye_at FROM machines WHERE id=?", pat["id"], one=True)["bye_at"], "it said goodbye" + r.stdout + r.stderr
board.q("UPDATE machines SET bye_at=NULL WHERE id=?", pat["id"])
board.presence()
assert came == [("pat", "here", "")], came
board.q("UPDATE machines SET bye_at=?, told_at=told_at-3600 WHERE id=?", time.time(), pat["id"])
board.presence()
assert len(came) == 1, "a goodbye just said may be a restart"
board.q("UPDATE machines SET told_at=told_at+3600, active_at=?, bye_at=? WHERE id=?", time.time() - 300, time.time() - 200, pat["id"])
board.presence()
assert len(came) == 1, "stopped, but not told again within the hour"
board.q("UPDATE machines SET told_at=told_at-3600 WHERE id=?", pat["id"])
board.presence()
assert came[-1] == ("pat", "gone", "it said goodbye"), came
board.q("UPDATE machines SET bye_at=NULL, active_at=?, told_at=told_at-3600 WHERE id=?", time.time() - pullwork.GONE_AFTER - 60, pat["id"])
board.presence()
assert len(came) == 2, "gone, and still gone: nothing new"
board.q("UPDATE machines SET active_at=?, told_at=told_at-3600 WHERE id=?", time.time(), pat["id"])
board.presence()
assert came[-1] == ("pat", "here", "") and len(came) == 3
board.q("UPDATE machines SET active_at=?, told_at=told_at-3600 WHERE id=?", time.time() - pullwork.GONE_AFTER - 60, pat["id"])
board.presence()
assert came[-1][1] == "gone" and came[-1][2].startswith("not heard from since"), came
print("joining and leaving OK")

# --- how each machine's time goes: every job kept with its outcome, why one waits, the hour's line, and the script's own --
said = []
board.log = said.append
jobs = board.jobs_since(0)
assert jobs and any(j["outcome"] == "done" and j["machine"] == "hal" and j["taken"] and j["ended"] >= j["taken"] for j in jobs), jobs
assert all(j["task"] in ("reconstruct", "beta", "scale", "texture", "texturetest") for j in jobs) and any(j["outcome"] in ("gone", "released", "failed") for j in jobs)
idle_box = board.add("idle-box")
board.idle_why = lambda: "Fontainebleau is harvesting La Marie-Rose; 5 climb(s) harvested, waiting for the rest of their boulder's"
r = board.work(board.machine(idle_box["token"]), "10.0.0.7", {"version": SCRIPT_VERSION})
assert r["why"].startswith("nothing for it: Fontainebleau is harvesting") and board.current(idle_box["id"])["why"].startswith("Fontainebleau"), r
board.idle_why = lambda: 1 / 0
assert board.work(board.machine(idle_box["token"]), "10.0.0.7", {"version": SCRIPT_VERSION})["why"].startswith("nothing for it: (couldn't say why")
board.idle_why = lambda: None
board.hourly(force=True)
assert "machines: idle-box in the last hour: idle <1 min; no jobs" in said, said
said.clear()
board.hourly()
assert not said, "not again within the hour"
# the script's record: its jobs and states, and once an hour a line of how it went
lines = [json.loads(x) for x in (TMP / "home" / "usage.jsonl").read_text().splitlines()]
assert any(x["event"] == "job" and x["outcome"] == "done" and x["task"] == "reconstruct" and x["seconds"] >= 0 for x in lines), lines[-5:]
assert any(x["event"] == "state" and x["state"] in ("idle", "working") for x in lines)
sys.path.insert(0, str(SCRIPT.parent))
import bouldermesh_worker as bw  # noqa: E402
# what a pack fetched for running jobs without Docker may hold: nothing that lands outside its folder
def packed(name: str, kind: bytes = tarfile.REGTYPE, link: str = "") -> Path:
    out = TMP / "pack-test.tar"
    with tarfile.open(out, "w") as tar:
        info = tarfile.TarInfo(name)
        info.type, info.linkname = kind, link
        tar.addfile(info, io.BytesIO(b"") if kind == tarfile.REGTYPE else None)
    return out
for bad in (("../out.py",), ("/etc/out",), ("frontend/x.py",), ("backend/x", tarfile.SYMTYPE, "y"), ("backend/dev", tarfile.CHRTYPE)):
    try:
        bw.unpack_within(packed(*bad), TMP / "unpacked", top="backend")
        raise AssertionError(f"unpacked {bad}")
    except RuntimeError as e:
        assert "something it shouldn't" in str(e), e
for bad in (("bin/x", tarfile.SYMTYPE, "../../x"), ("bin/x", tarfile.SYMTYPE, "/bin/sh"), ("x", tarfile.LNKTYPE, "../y"), ("../x",)):
    try:
        bw.unpack_within(packed(*bad), TMP / "unpacked", links=True)
        raise AssertionError(f"unpacked {bad}")
    except RuntimeError as e:
        assert "something it shouldn't" in str(e), e
assert not (TMP / "unpacked").exists() or not list((TMP / "unpacked").iterdir())
bw.unpack_within(packed("lib/x", tarfile.SYMTYPE, "../bin/y"), TMP / "unpacked", links=True)      # a link within it is fine
assert (TMP / "unpacked" / "lib" / "x").is_symlink()
assert bw.native_platform() == KIND and "splat" not in bw.NATIVE_TASKS and "reconstruct" in bw.NATIVE_TASKS
# climbers' bodies only from the tools that have SAM's code, on a Mac with the memory for its model
assert "body" in bw.native_tasks(bw.NATIVE_TASKS, 2, 16.0) and "body" in bw.native_tasks(bw.NATIVE_TASKS, 3, 64.0)
assert "body" not in bw.native_tasks(bw.NATIVE_TASKS, 1, 64.0) and "body" not in bw.native_tasks(bw.NATIVE_TASKS, 2, 8.0)
assert "body" not in bw.native_tasks(bw.NATIVE_TASKS, 0, None) and "reconstruct" in bw.native_tasks(bw.NATIVE_TASKS, 0, None)
# the fence a Mac's job runs under: writes only under its own folders, nothing read of the account's but what it's given
fence = bw.fenced(["python3", "x.py"], read=[TMP / "its tools"], write=[TMP / 'a "job"'])
assert fence[:2] == [bw.SANDBOX_EXEC, "-p"] and fence[3:] == ["python3", "x.py"], fence
lines = fence[2].splitlines()
real = os.path.realpath(TMP)
assert lines[:3] == ["(version 1)", "(allow default)", "(deny file-write*)"] and f'(subpath "{real}/a \\"job\\"")' in lines[3], lines
assert lines[4] == '(deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath "/private/var/root"))', lines
assert lines[5] == f'(allow file-read-data (subpath "{real}/its tools") (subpath "{real}/a \\"job\\""))', lines[5]
assert lines.index("(deny signal)") < lines.index("(allow signal (target same-sandbox))") and "(deny appleevent-send)" in lines
VM_STAT = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:    1000.\nPages active:   9.\n"
           "Pages inactive:   2000.\nPages speculative:   500.\nPages purgeable:   596.\n")
real_run = bw.subprocess.run
bw.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, VM_STAT, "")
try:
    assert abs(bw.mac_free_gb() - 4096 * 16384 / 2**30) < 1e-9, bw.mac_free_gb()
finally:
    bw.subprocess.run = real_run
print("packs for jobs without Docker OK")
u = bw.Usage(TMP / "usage-test")
(TMP / "usage-test").mkdir()
u.to("idle", "nothing for it")
u.to("working")
u.job("abc", "reconstruct", 120.0, "done")
printed = io.StringIO()
with contextlib.redirect_stdout(printed):
    u.hour_start -= 3601
    u.to("idle")
assert "the last hour: waiting for climbs 0 min, working 0 min; jobs: 1 done" in printed.getvalue(), printed.getvalue()
events = [json.loads(x)["event"] for x in (TMP / "usage-test" / "usage.jsonl").read_text().splitlines()]
assert events == ["state", "state", "job", "state", "hour"], events
print("usage records OK")

# --- meshing first: a reconstruction is handed out before a beta or size job queued earlier ----------------------------
order_box = board.add("order-box")
older = board._new_job("beta", {"photos": job / "photos"}, {"videos": []}, "beta first", image[0])
newer = board._new_job("reconstruct", {"photos": job / "photos"}, {"internet": True}, "mesh second", image[0])
r = board.work(board.machine(order_box["token"]), "10.0.0.8", {"version": SCRIPT_VERSION})
assert r["job"]["id"] == newer.id and r["job"]["task"] == "reconstruct", r
r = board.work(board.machine(board.add("order-box-2")["token"]), "10.0.0.8", {"version": SCRIPT_VERSION})
assert r["job"]["id"] == older.id, "then the beta job"
for j in (older, newer):
    board.jobs.pop(j.id, None)
    j.input.unlink(missing_ok=True)
print("meshing first OK")

# --- ageing: a beta job that has waited AGE_FIRST goes ahead of meshing queued before it, but not of filtering ----------
aged = board._new_job("scale", {"photos": job / "photos"}, {}, "size aged", image[0])
mesh = board._new_job("reconstruct", {"photos": job / "photos"}, {"internet": True}, "mesh", image[0])
filt = board._new_job("filter", {"photos": job / "photos"}, {"methods": None}, "filter", image[0], version=12)
young = board._new_job("beta", {"photos": job / "photos"}, {}, "beta young", image[0])
mesh.created = time.time() - pullwork.AGE_FIRST - 200
aged.created = time.time() - pullwork.AGE_FIRST - 100
taken = [board.work(board.machine(board.add(f"age-box-{i}")["token"]), "10.0.0.8", {"version": SCRIPT_VERSION})["job"]["id"]
         for i in range(4)]
assert taken == [filt.id, aged.id, mesh.id, young.id], taken
for j in (aged, mesh, filt, young):
    board.jobs.pop(j.id, None)
    j.input.unlink(missing_ok=True)
print("ageing OK")

# --- a harvest's filtering: only to scripts that do it (version 12), before meshing; given up if none takes it in time ----
mesh_job = board._new_job("reconstruct", {"photos": job / "photos"}, {"internet": True}, "mesh", image[0])
filter_job = board._new_job("filter", {"photos": job / "photos"}, {"methods": None}, "filter", image[0], version=12)
assert filter_job.version == 12 and mesh_job.version == 1
old_box = board.add("old-box")
r = board.work(board.machine(old_box["token"]), "10.0.0.9", {"version": 11, "client": "old-box: docker 29, script 11"})
assert r["job"]["id"] == mesh_job.id, "a script that doesn't filter gets the mesh"
assert not board.can(99) and board.can(11), "none with a script that new in touch"
new_box = board.add("new-box")
r = board.work(board.machine(new_box["token"]), "10.0.0.9", {"version": 12, "client": "new-box: docker 29, script 12"})
assert r["job"]["id"] == filter_job.id and r["job"]["task"] == "filter", "one that does takes it"
assert board.can(12)
for j in (mesh_job, filter_job):
    board.jobs.pop(j.id, None)
    j.input.unlink(missing_ok=True)
t0 = time.time()
try:
    board.task("filter", {"photos": job / "photos"}, {"methods": None}, "nobody", lambda s: None, version=99, take_within=1.0)
    raise AssertionError("taken by nobody")
except compute.ComputeUnavailable as e:
    assert "no machine took it within" in str(e) and time.time() - t0 < 30, e
assert not [j for j in board.running() if j["label"] == "nobody"], "and it's gone from the board"
print("filtering on machines OK")

# --- a machine without a GPU takes only the kinds of job it says (the script's default: filtering), in the server's CPU
# image; none of them before it's approved
board.cpu_image = lambda name: name.removesuffix("-gpu")
mesh_job = board._new_job("reconstruct", {"photos": job / "photos"}, {"internet": True}, "mesh", image[0] + "-gpu")
filter_job = board._new_job("filter", {"photos": job / "photos"}, {"methods": None}, "cpu filter", image[0] + "-gpu", version=12)
asks = {"version": SCRIPT_VERSION, "client": "cpu-box: docker 29, script 13; takes filter only", "tasks": ["filter"]}
cpu_box = board.add("cpu-box")
r = board.work(board.machine(cpu_box["token"]), "10.0.0.10", asks)
assert r["job"]["id"] == filter_job.id and r["job"]["image"] == image[0], r
assert "job" not in board.work(board.machine(board.add("cpu-box-2")["token"]), "10.0.0.10", asks), "not the mesh"
r = board.work(board.machine(board.add("gpu-box")["token"]), "10.0.0.11", {"version": SCRIPT_VERSION, "gpu": True, "gpu_free_mb": 24576})
assert r["job"]["id"] == mesh_job.id and r["job"]["image"] == image[0] + "-gpu", "the GPU build, with a GPU"
lent = board.add("lent-box")
board.q("UPDATE machines SET status='provisional' WHERE id=?", lent["id"])
r = board.work(board.machine(lent["token"]), "10.0.0.12", asks)
assert r["provisional"] and "only approved machines filter photos" in r["why"], r
for j in (mesh_job, filter_job):
    board.jobs.pop(j.id, None)
    j.input.unlink(missing_ok=True)
# from script 14 on, one without a GPU finds beta too, in the CPU image; a provisional one doesn't count as able to
beta_job = board._new_job("beta", {"mesh": job / "photos"}, {}, "cpu beta", image[0] + "-gpu")
asks14 = {**asks, "client": "cpu-box: docker 29, script 14", "tasks": ["filter", "beta"]}
beta_box = board.add("cpu-box-3")
able_before = board.able("beta"), board.able("filter")
r = board.work(board.machine(beta_box["token"]), "10.0.0.13", asks14)
assert r["job"]["id"] == beta_job.id and r["job"]["image"] == image[0], r
assert (board.able("beta"), board.able("filter")) == (able_before[0] + 1, able_before[1] + 1), "counted as able to"
assert board.able("reconstruct") < board.able("filter"), "the CPU boxes don't count for meshing"
# after a restart a machine still on its job hasn't said what it takes: it counts for what it said before the restart
# (test_able_restart.py), or if it never did, for what its job is, and that alone
said = board.takes.pop(beta_box["id"])
assert (board.able("beta"), board.able("filter")) == (able_before[0] + 1, able_before[1] + 1), "as it said before"
kept = board._takes_kept.pop(beta_box["id"])
assert (board.able("beta"), board.able("filter")) == (able_before[0] + 1, able_before[1]), "by the beta job it's on"
board.takes[beta_box["id"]], board._takes_kept[beta_box["id"]] = said, kept
board.jobs.pop(beta_job.id, None)
beta_job.input.unlink(missing_ok=True)
board.cpu_image = lambda name: name
print("machines without a GPU OK")

# --- paused, as before a restart: no new job given out, though one is waiting ------------------------------------------
waiting_job = board._new_job("reconstruct", {"photos": job / "photos"}, {"internet": True}, "paused", image[0])
board.paused = "the server is about to restart, for a new version"
r = board.work(board.machine(order_box["token"]), "10.0.0.8", {"version": SCRIPT_VERSION})
assert "job" not in r and r["why"].endswith("about to restart, for a new version") and waiting_job.state == "queued", r
assert [j["label"] for j in board.running() if j["state"] == "queued"] == ["paused"]
short = board._new_job("filter", {}, {}, "filter: paused", image[0])     # a harvest's filtering still goes out
r = board.work(board.machine(order_box["token"]), "10.0.0.8", {"version": SCRIPT_VERSION})
assert r["job"]["id"] == short.id and waiting_job.state == "queued", r
board.jobs.pop(short.id, None)
short.input.unlink(missing_ok=True)
board.paused = None
assert board.work(board.machine(order_box["token"]), "10.0.0.8", {"version": SCRIPT_VERSION})["job"]["id"] == waiting_job.id
board.jobs.pop(waiting_job.id, None)
waiting_job.input.unlink(missing_ok=True)
print("paused OK")

# --- a job's share of the GPU's use, as the script measures it (from version 10): the GPU's utilization times the job's
# share of the memory the processes using it hold, its processes found by their container; the GPU's name with each ask
import importlib.util  # noqa: E402
import types  # noqa: E402
spec = importlib.util.spec_from_file_location("bouldermesh_worker_gpu", SCRIPT)
wmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wmod)
assert wmod.GPU_LEAST_MB == {t: pullwork.gpu_need_mb(t, 0) for t in wmod.TASKS}, "what the script reckons its GPU can hold, as the server does"
calls: list = []


def fake_run(cmd, **kw):
    calls.append(cmd[:2])
    if cmd[:2] == ["docker", "inspect"]:
        return types.SimpleNamespace(returncode=0, stdout="abc123def\n")
    return types.SimpleNamespace(returncode=0, stdout="111, 3000\n222, 1000\n")


wmod.subprocess = types.SimpleNamespace(run=fake_run, SubprocessError=Exception)
wmod.cgroup_of = lambda pid: "0::/system.slice/docker-abc123def.scope" if pid == 111 else "0::/user.slice"
watch = wmod.GpuWatch.__new__(wmod.GpuWatch)
watch.lock, watch.job, watch.name = threading.Lock(), None, "NVIDIA GeForce RTX 3090"
watch.job_start("bmw-abc")
watch.job["last"] = time.time() - 10
watch._job_share(80.0)                      # 80% busy for 10 s, three quarters of it the job's
watch.job["last"] = time.time() - 5
watch._job_share(40.0)                      # within SHARE_EVERY: the share as it was
used = watch.job_end()
assert used["name"] == "NVIDIA GeForce RTX 3090" and abs(used["busy_seconds"] - (6.0 + 1.5)) < 0.2, used
assert calls.count(["nvidia-smi", "--query-compute-apps=pid,used_memory"]) == 1 and watch.job_end() is None
pat2 = board.add("pat2")
board.work(board.machine(pat2["token"]), "127.0.0.1", {"version": pullwork.CLIENT_VERSION, "gpu_name": "NVIDIA GeForce RTX 4090", "gpu": True})
assert board.q("SELECT gpu_name FROM machines WHERE id=?", pat2["id"], one=True)["gpu_name"] == "NVIDIA GeForce RTX 4090"
print("a job's share of the GPU OK")

# --- revoked and turned-down machines that never finished a job are forgotten after a day, with their record
old, worked = board.add("old-box"), board.add("worked-box")
board.q("UPDATE machines SET created=? WHERE id IN (?,?)", time.time() - 2 * 86400, old["id"], worked["id"])
board.q("INSERT INTO machine_jobs(id, task, machine_id, outcome) VALUES('j-old', 'reconstruct', ?, 'failed')", old["id"])
board.q("INSERT INTO machine_jobs(id, task, machine_id, outcome) VALUES('j-worked', 'reconstruct', ?, 'done')", worked["id"])
board.q("INSERT INTO machine_states(machine_id, state, start) VALUES(?, 'idle', ?)", old["id"], time.time() - 86400)
for m in (old, worked):
    board.revoke(m["id"])
assert board.forget_gone() == 1, "the one that never finished a job"
assert not board.q("SELECT * FROM machines WHERE id=?", old["id"]) and not board.q("SELECT * FROM machine_jobs WHERE machine_id=?", old["id"])
assert not board.q("SELECT * FROM machine_states WHERE machine_id=?", old["id"]) and board.q("SELECT * FROM machines WHERE id=?", worked["id"])
assert board.q("SELECT * FROM machines WHERE id=?", pat2["id"]), "one not revoked stays"
print("forgetting gone machines OK")

# --- the server restarting mid-job: the script carries on, keeping its log, and sends it and the mesh once the server's
# back; the job was kept, and the climb, carrying on after, takes up what came while nothing waited for it. One kept
# that was made under other rules, or from other inputs, is dropped instead, and one waiting isn't given out meanwhile
board.rules, board.registered = lambda: pullwork.RULES, lambda m: None
SAME = {"rules": 7, "fingerprint": "ab" * 20}
p = project("restart")
flag = TMP / "outage-over"
logged = []
board._touch(board.machine(hal["token"]))     # in touch, as it asks for work
got = in_thread(board.reconstruct, p / "photos", p / "work", TMP / "out-restart", logged.append, True, True, None, SAME)
time.sleep(0.5)
p2 = project("waiting-one")
waiting = board._new_job("reconstruct", {"photos": p2 / "photos"}, {}, "waiting-one", image[0], same=SAME)
waiting.owner = -1      # a climb waiting for it: none takes it before the restart
plain = board._new_job("beta", {}, {}, "beta: not kept", image[0])
plain.owner = -1
ab = board._new_job("abtest", {"photos": p2 / "photos"}, {}, "A/B test: kept", image[0], same={"rules": 3, "fingerprint": "p|3.9.1,4.2.1|{}"})
ab.prio = pullwork.PRIO_TEST
board._save(ab)
ab.owner = -1       # an A/B test is kept over a restart too (pullwork.LASTING)
flt = board._new_job("filter", {"photos": p2 / "photos"}, {}, "filter: kept", image[0], same={"rules": [1, 1], "fingerprint": "f"})
flt.owner = -1      # and filtering, beta and size jobs made with what they're taken up by
job_sh = ('echo "@@progress features 1.0000"; echo "@@times features 100.0 160.0 1.0000"; echo "@@progress mapper 0.5000"; '
          'echo before; while [ ! -e "$FLAG" ]; do sleep 0.2; done; echo during the outage; mkdir -p "$JOB/out"; '
          'echo ply > "$JOB/out/mesh.ply"; echo \'@@result {"mesh": "mesh.ply", "demo": false}\'')
proc = subprocess.Popen([sys.executable, str(SCRIPT), "--server", URL, "--token", hal["token"], "--home", str(TMP / "home"), "--gpu", "none",
                         "--tasks", "reconstruct", "--image-prefix", "ghcr.io/me/", "--once"], env={**ENV, "FAKE_JOB": job_sh, "FLAG": str(flag)},
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
t0 = time.time()
while not any(line == "before" for line in logged) and time.time() - t0 < 60:
    time.sleep(0.2)
assert any(line == "before" for line in logged), (logged, proc.kill(), proc.communicate()[0])
kept_id = next(j.id for j in board.jobs.values() if j.label == "restart")
httpd.shutdown()        # the server stops, as for a restart: the climb's thread here ends with it
httpd.server_close()
flag.touch()            # and the job finishes while it's away
time.sleep(3)
old_board = board
board = pullwork.Board(TMP / "data" / "compute" / "machines.sqlite", TMP / "data" / "compute" / "jobs", lambda: image[0], ctl)
assert {j.label: (j.state, j.owner) for j in board.jobs.values()} == {"restart": ("running", 0), "waiting-one": ("queued", 0),
                                                                      "A/B test: kept": ("queued", 0), "filter: kept": ("queued", 0)}, board.jobs
assert next(j for j in board.jobs.values() if j.task == "abtest").prio == pullwork.PRIO_TEST, "a priority between two kept whole"
board._drop(next(j for j in board.jobs.values() if j.task == "abtest"))
board._drop(next(j for j in board.jobs.values() if j.task == "filter"))
assert board.jobs[kept_id].input.exists() and not plain.input.exists(), "a kept job's photos stay; another's go"
assert "wait" in board.work(board.machine(order_box["token"]), "10.0.0.8", {"version": SCRIPT_VERSION}), "nothing to take it up: not given out"
shown = {j["project"]: j for j in board.state()["jobs"]}
assert shown["waiting-one"]["kept"] and shown["waiting-one"]["drop_at"] > time.time() + pullwork.ORPHAN_AFTER - 60, shown
now = time.time()
assert board.jobs_now(now) == [{**j, "minutes": round((now - (board.jobs[j["id"]].taken or board.jobs[j["id"]].created)) / 60, 1)}
                               for j in board.state()["jobs"]], "the jobs alone, as the whole state has them"
first = board.jobs[kept_id].orphaned
again = pullwork.Board(TMP / "data" / "compute" / "machines.sqlite", TMP / "data" / "compute" / "jobs", lambda: image[0], ctl)
assert again.jobs[kept_id].orphaned == first, "another restart doesn't put off dropping it"
del again
httpd = pullwork.serve(board, "127.0.0.1", port, lambda line: None)
assert httpd
out, _ = proc.communicate(timeout=120)
assert proc.returncode == 0 and f"job {kept_id} done" in out, out
assert "the job carries on, and its log is kept" in out and "reached" in out and "again after" in out, out
assert board.jobs[kept_id].state == "done" and board.jobs[kept_id].output.exists(), "what came while nothing waited, kept"
logged = []
from progress import Tracker
tracker = Tracker([("features", "Find features", 1), ("mapper", "Place cameras", 1), ("mesh", "Build mesh", 1)])
mesh, demo = board.reconstruct(p / "photos", p / "work", TMP / "out-restart2", logged.append, tracker=tracker, same=SAME)
# the steps it finished before the restart, which its machine doesn't send again, are shown done after it
steps = {st["key"]: st for st in tracker.snapshot()["steps"]}
assert steps["features"]["frac"] == 1 and steps["features"].get("started") == 100 and steps["mapper"]["frac"] >= 0.5, steps
assert mesh.read_text() == "ply\n" and demo is False, mesh
assert any(f"taking up job {kept_id}" in line for line in logged) and "during the outage" in logged, logged
assert kept_id not in board.jobs and not list(p.glob("bm-remote-*"))
assert board.q("SELECT live, outcome FROM machine_jobs WHERE id=?", kept_id, one=True) == {"live": 0, "outcome": "done"}
# the one waiting, under other inputs now: dropped, and a new one made, which goes to a machine as usual
logged = []
got2 = in_thread(board.reconstruct, p2 / "photos", p2 / "work", TMP / "out-restart3", logged.append, same={**SAME, "fingerprint": "cd" * 20})
time.sleep(0.5)
assert waiting.id not in board.jobs and any(f"dropping job {waiting.id}" in line and "made from changed" in line for line in logged), logged
assert board.q("SELECT live, outcome FROM machine_jobs WHERE id=?", waiting.id, one=True) == {"live": 0, "outcome": "gone"}
fresh_job = next(j for j in board.jobs.values() if j.label == "waiting-one")
assert fresh_job.id != waiting.id and fresh_job.lasting
ctl.stop()
got2["thread"].join(10)
ctl.begin()
assert isinstance(got2.get("error"), Cancelled) and not board.jobs, got2
# one still waiting, taken up at once after the restart, when no machine has asked again yet: it waits for them rather
# than being dropped (Honey Badger's was, a second after the start, Nov 28)
p3 = project("taken-up-early")
early = board._new_job("reconstruct", {"photos": p3 / "photos"}, {}, "taken-up-early", image[0], same=SAME)
early.owner = -1
board = pullwork.Board(TMP / "data" / "compute" / "machines.sqlite", TMP / "data" / "compute" / "jobs", lambda: image[0], ctl)
assert not board.connected() and board.jobs[early.id].owner == 0
logged = []
poll, pullwork.POLL = pullwork.POLL, 1.5
got3 = in_thread(board.reconstruct, p3 / "photos", p3 / "work", TMP / "out-early", logged.append, same=SAME)
time.sleep(2.5)
assert got3["thread"].is_alive() and early.id in board.jobs and board.jobs[early.id].owner not in (0, -1), (
    got3, logged, {k: (j.state, j.owner, j.same) for k, j in board.jobs.items()}, early.id)
got3["thread"].join(10)
pullwork.POLL = poll
assert isinstance(got3.get("error"), compute.ComputeUnavailable) and early.id not in board.jobs, "nor for good, with none to do it"
# one whose fingerprint was worked out another way: known by the files it was sent, if its rules are the same
for rules, taken in ((7, True), (8, False)):
    old_way = board._new_job("reconstruct", {"photos": p2 / "photos"}, {}, "old-way", image[0], same={"rules": rules, "fingerprint": "old"})
    old_way.owner, looked = 0, []
    board.refingerprint = lambda j, looked=looked: looked.append(j.id) or SAME["fingerprint"]
    logged = []
    mine = board._reattach("reconstruct", "old-way", SAME, logged.append)
    assert (mine is old_way) == taken and looked == ([old_way.id] if taken else []), (rules, mine, logged)
    assert (old_way.same == SAME) if taken else any("MESH_RULES changed" in line for line in logged)
    board._drop(old_way) if taken else None
board.refingerprint = lambda j: "something else"
old_way = board._new_job("reconstruct", {"photos": p2 / "photos"}, {}, "old-way", image[0], same={**SAME, "fingerprint": "old"})
old_way.owner = 0
assert board._reattach("reconstruct", "old-way", SAME, logged.append) is None and old_way.id not in board.jobs, "really another's: dropped"
board.refingerprint = lambda j: None
# what its fingerprint is of (parts) doesn't count in taking one up, but says what changed when one is dropped
was = {"args": {"goes": [{"key": "a", "stature": [174, 176], "climb": "c1"}], "videos": {"u": "x.mp4"}}, "files": {"videos/x.mp4": None}}
now = {"args": {"goes": [{"key": "a", "stature": [163, 168], "climb": "c1"}], "videos": {"u": "x.webm"}}, "files": {"videos/x.webm": None}}
said = pullwork.changed_parts(was, now)
assert said == ('args.goes[0].stature: [174, 176] -> [163, 168]; args.videos.u: "x.mp4" -> "x.webm"; '
                'files.videos/x.mp4: gone (was null); files.videos/x.webm: added null'), said
assert pullwork.changed_parts(None, now) is None and pullwork.changed_parts(was, was) is None
assert pullwork.changed_parts({"args": [1, 2]}, {"args": [1, 2, 3]}) == "args: [1, 2] -> [1, 2, 3]"
g1, g2 = {"url": "a", "t0": 1}, {"url": "b", "t0": 2}
assert pullwork.changed_parts({"goes": [g1]}, {"goes": [g1, g2]}) == 'goes: added {"url": "b", "t0": 2}', "a go added: which"
assert pullwork.changed_parts({"goes": [g1, g2]}, {"goes": [g2]}) == 'goes: gone (was {"url": "a", "t0": 1})'
same_parts = board._new_job("reconstruct", {"photos": p2 / "photos"}, {}, "parted", image[0], same={**SAME, "parts": was})
same_parts.owner = 0
assert board._reattach("reconstruct", "parted", {**SAME, "parts": now}, logged.append) is same_parts, "parts alone: taken up"
board._drop(same_parts)
moved = board._new_job("reconstruct", {"photos": p2 / "photos"}, {}, "parted", image[0], same={**SAME, "parts": was})
moved.owner, logged = 0, []
assert board._reattach("reconstruct", "parted", {**SAME, "fingerprint": "ef" * 20, "parts": now}, logged.append) is None
assert any(f"dropping job {moved.id}" in line and "made from changed: args.goes[0].stature: [174, 176] -> [163, 168]" in line
           for line in logged), logged
# kept ones a machine is on or has done are listed, for their climb to see what they're of
listed = board._new_job("body", {"photos": p2 / "photos"}, {}, "bodies: m1", image[0], same=SAME)
listed.owner = 0
assert board.kept("body", "bodies: m1") == [], "waiting: nothing to keep"
listed.state = "running"
assert board.kept("body", "bodies: m1") == [listed] and board.kept("body", "bodies: m2") == []
listed.owner = 5
assert board.kept("body", "bodies: m1") == [], "taken up already"
board._drop(listed)
# and kept ones nothing takes up go after ORPHAN_AFTER
orphan = board._new_job("reconstruct", {"photos": p / "photos"}, {}, "forgotten", image[0], same=SAME)
orphan.owner, orphan.orphaned = 0, time.time() - pullwork.ORPHAN_AFTER - 1
board.sweep()
assert not board.jobs and not orphan.input.exists()
print("a restart mid-job OK")

# a machine that reports on a job it's running is working, though it was taken for offline (it asks for nothing until the
# job ends, as after a restart mid-job: atlas showed offline for hours on Nov 19 while it meshed)
m = board.machine(hal["token"])
job = board._new_job("reconstruct", {"photos": p / "photos"}, {}, "still going", image[0])
job.state, job.machine, job.machine_name = "running", m["id"], "hal"
board._state(m, "offline")
board._touch(m)
assert board.current(m["id"])["state"] == "working" and board.current(m["id"])["why"] == "still going", board.current(m["id"])
board._touch(m)
assert board.q("SELECT count(*) n FROM machine_states WHERE machine_id=? AND end IS NULL", m["id"], one=True)["n"] == 1
board._drop(job)
print("a machine heard from about its job OK")

# a machine whose GPU stopped answering (a driver updated before a restart, hal Dec 3): told once, and once it's back
told, board.gpu_fault = [], lambda m, fault: told.append((m["id"], fault))
fault = "Failed to initialize NVML: Driver/library version mismatch"
for _ in range(2):
    assert board.work(m, ip, {"client": "test", "held": "its GPU doesn't answer", "gpu_fault": fault}).get("held")
assert told == [(m["id"], fault)], told
# nor again after the server restarts (Dec 4: three restarts in an hour told disco's and atlas's each time)
again = pullwork.Board(board.db_path, board.files, lambda: image[0], ctl, gpu_fault=lambda m, fault: told.append((m["id"], fault)))
again.work(m, ip, {"client": "test", "held": "its GPU doesn't answer", "gpu_fault": fault})
assert told == [(m["id"], fault)], told
board.work(m, ip, {"client": "test", "held": "others keep its GPU busy"})
board.work(m, ip, {"client": "test", "held": "others keep its GPU busy"})
assert told == [(m["id"], fault), (m["id"], None)], told
assert not pullwork.Board(board.db_path, board.files, lambda: image[0], ctl)._faults
board.gpu_fault = lambda m, fault: None
print("a GPU not answering told once OK")

# a model a kind of job needs (SAM 3D Body's weights, for bodies): told of with the job, handed out in parts to approved
# machines only, and nothing outside its folder
models = TMP / "models"
(models / "sam-3d-body" / "assets").mkdir(parents=True)
(models / "sam-3d-body" / "model.ckpt").write_bytes(b"w" * 1000)
(models / "sam-3d-body" / "assets" / "mhr_model.pt").write_bytes(b"m" * 10)
(models / "secret.txt").write_text("not a model")
board.models = models
assert board.model_files("sam-3d-body") == [["assets/mhr_model.pt", 10], ["model.ckpt", 1000]]
assert board.model_part(m, "sam-3d-body", "model.ckpt", 990) == b"w" * 10
for name, rel in (("sam-3d-body", "../secret.txt"), ("sam-3d-body", "nothing"), ("other", "model.ckpt")):
    try:
        board.model_part(m, name, rel, 0)
        raise AssertionError(f"handed out {name}/{rel}")
    except LookupError:
        pass
assert not pullwork.registration.provisional(m)
board.models = None
print("models handed to machines OK")

# a mesh made again from its cameras as they were: its kept reconstruction goes as kept/, and task.json says to take them
k = TMP / "kept-cameras"
(k / "photos").mkdir(parents=True)
(k / "photos" / "a.jpg").write_bytes(b"jpg")
(k / "kept").mkdir()
(k / "kept" / "reconstruction.tar.gz").write_bytes(b"tar")
cams = board._new_job("reconstruct", {"photos": k / "photos", "kept": k / "kept"}, {"internet": True, "kept_cameras": True}, "kept", image[0], 29)
with tarfile.open(cams.input) as tar:
    assert "kept/reconstruction.tar.gz" in tar.getnames() and json.load(tar.extractfile("task.json"))["kept_cameras"] is True
assert cams.version == 29
board._drop(cams)
# an add whose caller takes nothing made where none of its photos is placed: task.json says so (not for kept cameras)
sent: list[dict] = []
real_run = board._run


def sent_only(kind, files, args, *a, **kw):
    sent.append(args)
    raise compute.ComputeUnavailable("not sent anywhere")


board._run = sent_only
for how, skip in (({"add_to": k / "kept"}, True), ({"add_to": k / "kept"}, False), ({"kept": k / "kept"}, True)):
    try:
        board.reconstruct(k / "photos", k / "work", TMP / "out-unplaced", print, skip_unplaced=skip, **how)
    except compute.ComputeUnavailable:
        pass
board._run = real_run
assert [a.get("unplaced_ok") for a in sent] == [True, None, None] and sent[2].get("kept_cameras"), sent
print("kept cameras sent OK")
# --- a big answer (a part of a job's input) goes a little at a time: the socket's timeout is for each write whole, and
# 64 MB at once timed out on a link to hal's machines at 260 kB/s (Dec 3, 2026)
writes: list[int] = []
h = object.__new__(pullwork.handler_for(None, lambda line: None))
h.request_version, h.requestline, h.command, h.path, h._headers_buffer = "HTTP/1.1", "GET / HTTP/1.1", "GET", "/", []
h.client_address = ("127.0.0.1", 1)
h.wfile = type("W", (), {"write": lambda self, b: writes.append(len(b))})()
h.send(200, b"x" * (5 * pullwork.WRITE_STEP + 7), "application/octet-stream")
assert max(writes) <= pullwork.WRITE_STEP and sum(writes) > 5 * pullwork.WRITE_STEP + 7, writes
assert "body" in pullwork.LASTING, "a body job is kept over a restart, for its mesh to take up again"
assert {"makers", "pack", "bowl"} <= set(pullwork.LASTING), "those a deploy waited for or lost (Dec 4, 2026): kept over a restart"
print("big answers in steps OK")

# --- a baked copy (YIELDING) gives way to other work its machine could take that has waited, and is queued again ----------
y = TMP / "yield-in"
y.mkdir()
(y / "mesh.glb").write_bytes(b"glTF")
with pullwork.priority(pullwork.PRIO_LAST):
    bake = board._new_job("bake", {"mesh/mesh.glb": y / "mesh.glb"}, {"wants": {"preview": 10}}, "baked copies: y", image[0], 47)
m = board.machine(hal["token"])
asks = {"version": 47, "client": "test", "tasks": ["beta", "bake"]}
assert board.work(m, ip, asks)["job"]["id"] == bake.id and bake.gpu_mb == 0
board.report(m, bake.id, ["baking"])
other = board._new_job("filter", {"mesh/mesh.glb": y / "mesh.glb"}, {}, "filter: y", image[0])
pullwork_after, pullwork.YIELD_AFTER = pullwork.YIELD_AFTER, 0
board.report(m, bake.id, ["still baking"]), "work it doesn't take (filtering) is no reason to stop"
beta = board._new_job("beta", {"mesh/mesh.glb": y / "mesh.glb"}, {}, "beta: y", image[0])
try:
    board.report(m, bake.id, ["baking more"])
    raise AssertionError("it should have given way")
except LookupError as e:
    assert "gave way" in str(e), e
assert bake.state == "queued" and bake.machine is None and any("left it for beta" in line for line in bake.lines), bake
assert board.work(m, ip, asks)["job"]["id"] == beta.id, "the work it gave way to, before it"
board.report(m, beta.id, ["beta"])
board._drop(beta)
beta = board._new_job("beta", {"mesh/mesh.glb": y / "mesh.glb"}, {}, "beta: y2", image[0])     # (PRIO_OWNER: this thread's default)
beta.prio = pullwork.PRIO_BACKFILL
assert board.reprioritise("baked copies: y", pullwork.PRIO_OWNER) == 1
other_machine_job = board.work(m, ip, asks)["job"]
assert other_machine_job["id"] == bake.id, "someone opened its mesh: first"
board.report(m, bake.id, ["baking, ahead of backfill"]), "and it gives way to nothing less urgent"
pullwork.YIELD_AFTER = pullwork_after
for j in (bake, other, beta):
    board._drop(j)
print("baked copies give way OK")

# --- a part of a job's results is written without the board's lock: the Jobs tab and other machines don't wait on the
# disk (Dec 7, 2026: a slow disk held them for seconds)
sender = board.add("part-box")
sm = board.machine(sender["token"])
pj = board._new_job("reconstruct", {"photos": many / "photos"}, {"internet": True}, "parts", image[0])
pj.state, pj.machine, pj.machine_name = "running", sm["id"], "part-box"
real_open, writing, go_on = pullwork.open if hasattr(pullwork, "open") else open, threading.Event(), threading.Event()


class SlowFile:
    def __init__(self, f):
        self.f = f

    def write(self, b):
        writing.set()
        go_on.wait(10)
        return self.f.write(b)

    def close(self):
        self.f.close()


pullwork.open = lambda *a, **kw: SlowFile(real_open(*a, **kw))
try:
    sent = in_thread(board.part, sm, pj.id, 0, 10, b"a" * 6)
    assert writing.wait(10)
    t0 = time.monotonic()
    assert any(j["id"] == pj.id for j in board.running()) and time.monotonic() - t0 < 1, "the board waited on the write"
    later = in_thread(board.part, sm, pj.id, 6, 10, b"b" * 4)     # the job's next part waits for this one
    time.sleep(0.3)
    assert "value" not in later and "error" not in later, later
    go_on.set()
    sent["thread"].join(10)
    later["thread"].join(10)
    assert sent.get("value") == 6 and later.get("value") == 10, (sent, later)
finally:
    del pullwork.open
assert pj.output.read_bytes() == b"a" * 6 + b"b" * 4
board._drop(pj)
assert pj.id not in board._part_locks
print("results' parts written without the board's lock OK")

print("ALL MACHINES TESTS PASSED")
