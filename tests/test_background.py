#!/usr/bin/env python3
"""How far background work has got (background.py), as the admin page's Status tab shows it: passes over a list, queues'
batches (over restarts too), what the server's own queues have left, and that each thread server.py starts is either
followed by one of these or listed here with why not. Offline, in-process, with a clock of its own.

    python3 tests/test_background.py
"""
from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
import tempfile
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-background-"))
os.environ["DATA_DIR"] = str(tmp)

import background  # noqa: E402
import server  # noqa: E402

clock = [1_000_000.0]
background.time = types.SimpleNamespace(time=lambda: clock[0])
background._started = clock[0] - 10_000     # long since the start


def tick(seconds: float) -> None:
    clock[0] += seconds


def state() -> dict:
    background._state = None
    return background.state()


def row(label: str) -> dict | None:
    return next((r for r in state()["rows"] if r["label"] == label), None)


def finished(label: str) -> dict | None:
    return next((r for r in state()["finished"] if r["label"] == label), None)


own, background._queues = background._queues, {}      # the server's own, looked at below

# --- a pass: counted as it's worked through, with the time left from its pace; done, or stopped where it was left early
it = background.each("Headings", range(10))
for _ in range(5):
    next(it)
    tick(10)
r = row("Headings")
assert (r["status"], r["done"], r["of"], r["unit"]) == ("running", 4, 10, "mesh") and 60 <= r["eta"] <= 90, r
assert len(list(it)) == 5 and row("Headings") is None
f = finished("Headings")
assert f["state"] == "done" and f["done"] == 10 and f["ended"] - f["began"] >= 50, f
for x in background.each("Left early", [1, 2, 3], "video"):
    if x == 2:
        break
assert finished("Left early")["state"] == "stopped" and (finished("Left early")["done"], finished("Left early")["of"]) == (1, 3)
try:
    for x in background.each("Broke", [1, 2]):
        raise KeyError(x)
except KeyError:
    pass
assert finished("Broke")["state"] == "stopped", "one that failed isn't left showing as going"
assert list(background.each("None", [])) == [] and finished("None")["state"] == "done"
tick(25 * 3600)
assert not state()["finished"], "listed for a day"
# most of a pass skipped in an instant, then slow: the time left is from the pace lately
it = background.each("Skips", range(1000))
for _ in range(901):
    next(it)
for _ in range(20):
    tick(10)
    next(it)
assert 700 < row("Skips")["eta"] < 900, row("Skips")
it.close()
print("passes OK")

# --- a queue: its batch is what's ended and what's left since it was last empty
left = {"waiting": 0}
w = background.queue("pack", "Copies", lambda: left)
assert row("Copies") is None and finished("Copies") is None, "nothing asked for yet"
left.update(waiting=9, running=[{"name": "Dish", "frac": 0.5}])
r = row("Copies")
assert (r["status"], r["done"], r["of"], r["now"], r["eta"]) == ("running", 0, 10, ["Dish"], None) and abs(r["frac"] - 0.05) < 1e-9, r
for k in range(4):
    tick(20)
    left["waiting"] -= 1
    w.ended(ok=k != 1)
r = row("Copies")
assert (r["done"], r["failed"], r["of"]) == (4, 1, 10) and 100 <= r["eta"] <= 120, r
tick(400)
assert row("Copies")["eta"] > 1000, "one taking far longer than they did: more time left, not the same"
left.update(waiting=0, running=[], held=2, note="waiting: 2 for a machine")
r = row("Copies")
assert r["status"] == "waiting" and r["held"] == 2 and r["note"] and r["eta"] is None and r["of"] == 6, r
left.update(waiting=0, held=0, note=None)
w.ended()
f = finished("Copies")
assert row("Copies") is None and (f["done"], f["failed"]) == (5, 1), f
tick(60)
left["waiting"] = 1
assert row("Copies")["of"] == 6 and row("Copies")["done"] == 5, "more asked for at once: the same batch"
left["waiting"] = 0
w.ended()
tick(background.IDLE_ENDS + 1)
assert row("Copies") is None and finished("Copies")["done"] == 6
left["waiting"] = 3
assert (row("Copies")["done"], row("Copies")["of"]) == (0, 3), "asked for later: another batch"
left["waiting"] = 0
# with nobody looking, batches still end: the next one's count doesn't go on from weeks before
for _ in range(3):
    w.ended()
tick(3600)
left["waiting"] = 1
w.ended()
assert (row("Copies")["done"], row("Copies")["of"]) == (1, 2), row("Copies")
left["waiting"] = 0
print("queues OK")

# --- a restart: the batch carries on, though what was queued isn't again at once; a file that can't be read starts anew
f = tmp / "background.json"
background.load(f)
left["waiting"] = 5
for _ in range(4):
    left["waiting"] -= 1
    tick(10)
    w.ended()
before = row("Copies")
background._save(force=True)
assert json.loads(f.read_text())["pack"]["done"] == before["done"]
background._queues = {}
background._started = clock[0]
left["waiting"] = 0         # as just after the start
background.load(f)
w = background.queue("pack", "Copies", lambda: left)
tick(300)
assert row("Copies") is None, "nothing queued again yet"
left["waiting"] = 1
assert (row("Copies")["done"], row("Copies")["of"]) == (before["done"], before["of"]), "the same batch, once it is"
f.write_text("[not json")
background._queues = {}
background.load(f)
w = background.queue("pack", "Copies", lambda: left)
assert row("Copies")["done"] == 0
# one that can't be counted says so, and the rest are still shown
background.queue("bad", "Bad", lambda: 1 / 0)
r = row("Bad")
assert r["status"] == "unknown" and "ZeroDivisionError" in r["note"] and row("Copies"), r
background._queues["bad"].ended()
print("restarts OK")

# --- the server's own: what each has left, from its own records
background._queues = own
server.init_db()
q, M = server.q, server.MESHES
server._stopping = True     # no workers take what's queued here
for mid in ("aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"):
    (M / mid).mkdir(parents=True)
    q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mid, f"Mesh {mid[0]}", "mesh.glb", "project:p", 1.0, server.MESH_RULES, write=True)
assert state()["rows"] == [], state()["rows"]
(M / "aaaaaaaaaaaa" / "beta.json").write_text(json.dumps({"status": "running", "videos": [], "at": {"frac": 0.25}}))
server._beta_now["aaaaaaaaaaaa"] = {"mid": "aaaaaaaaaaaa", "started": 1.0, "thread": 0}
(M / "bbbbbbbbbbbb" / "beta.json").write_text(json.dumps({"status": "queued", "videos": []}))
(M / "cccccccccccc" / "beta.json").write_text(json.dumps({"status": "queued", "videos": [], "waiting_videos": ["https://youtu.be/abcdefghijk"]}))
r = row("Beta")
assert (r["status"], r["of"], r["now"], r["held"]) == ("running", 3, ["Mesh a"], 1) and "1 for volunteers" in r["note"] and abs(r["frac"] - 0.25 / 3) < 1e-9, r
server._beta_now.clear()
server.want_lines("aaaaaaaaaaaa")
server._skyline_queued.add("aaaaaaaaaaaa")
server.queue_thumb("bbbbbbbbbbbb")
server._packing["cccccccccccc"] = 1
server._scenery_busy.add("p")
server.queue_job({"type": "texture-again", "mid": "aaaaaaaaaaaa"})
assert {r["key"]: r for r in state()["rows"]}["job:texture-again"]["status"] == "waiting"
server._texturing_again.update(("bbbbbbbbbbbb", "cccccccccccc"))      # and two for machines: one on one now, one waiting for one
server._texture_again_state.update({"bbbbbbbbbbbb": {"mid": "bbbbbbbbbbbb", "where": "machine", "status": "running", "frac": 0.6},
                                    "cccccccccccc": {"mid": "cccccccccccc", "where": "machine", "status": "waiting for a machine"}})
server.queue_job({"type": "reconstruct", "pid": "p"})
server.queue_job({"type": "newkind", "mid": "aaaaaaaaaaaa"})
server._repack_busy.update(("aaaaaaaaaaaa", "bbbbbbbbbbbb"))
server._bowl_busy.update(("aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"))
server._bowl_now["bbbbbbbbbbbb"] = 1.0
server._repack_state["aaaaaaaaaaaa"] = {"mid": "aaaaaaaaaaaa", "status": "running", "frac": 0.5}
(M / "bbbbbbbbbbbb" / "scale.json").write_text(json.dumps({"status": server.MACHINE_WAIT}))
got = {r["key"]: r for r in state()["rows"]}
assert {k: v["of"] for k, v in got.items()} == {"beta": 2, "lines": 1, "skyline": 1, "thumbs": 1, "pack": 1, "scenery": 1, "repack": 2, "bowls": 3,
                                                "job:texture-again": 3, "job:scale": 1, "job:newkind": 1}, {k: v["of"] for k, v in got.items()}
assert got["repack"]["now"] == ["Mesh a"] and got["repack"]["frac"] == 0.25 and got["job:scale"]["held"] == 1, got["repack"]
assert got["job:texture-again"]["now"] == ["Mesh b"] and abs(got["job:texture-again"]["frac"] - 0.2) < 1e-9 and got["pack"]["unit"] == "mesh", got
assert "machines" in got["job:texture-again"]["note"] and server.TEXTURE_WORK is background._queues["job:texture-again"]
server._texturing_again.clear()
server._texture_again_state.clear()
assert got["bowls"]["now"] == ["Mesh b"] and got["bowls"]["label"] == "Backdrops from meshes' photos", got["bowls"]
json.dumps(state())
# jobs as they end: one only waiting to run again isn't counted; a kind never heard of gets a bar; those with cards don't
counts = lambda kind: (background._queues[f"job:{kind}"].done, background._queues[f"job:{kind}"].failed)  # noqa: E731
server.job_work_ended({"type": "scale", "mid": "bbbbbbbbbbbb"}, "ended")
assert counts("scale") == (0, 0), "waiting for a machine"
(M / "bbbbbbbbbbbb" / "scale.json").write_text(json.dumps({"status": "failed: no people"}))
server.job_work_ended({"type": "scale", "mid": "bbbbbbbbbbbb"}, "ended")
(M / "bbbbbbbbbbbb" / "scale.json").write_text(json.dumps({"status": "done"}))
server.job_work_ended({"type": "scale", "mid": "bbbbbbbbbbbb"}, "ended")
server.job_work_ended({"type": "scale", "mid": "bbbbbbbbbbbb"}, "stopped")
server.job_work_ended({"type": "scale", "mid": "bbbbbbbbbbbb"}, "waiting for the backup: x")
assert counts("scale") == (1, 1), counts("scale")
server.job_work_ended({"type": "newkind", "mid": "aaaaaaaaaaaa"}, "error: boom")
assert counts("newkind") == (0, 1) and row("Jobs: newkind")["of"] == 2
server.job_work_ended({"type": "reconstruct", "pid": "p"}, "ended")
assert "job:reconstruct" not in background._queues
# a record that can't be read costs a job's worker nothing, only the bar's count
was, server._run_job = server._run_job, lambda job, low: (M / "bbbbbbbbbbbb" / "scale.json").write_bytes(b'{"status": "\xa0"}')
server.run_job({"type": "scale", "mid": "bbbbbbbbbbbb"})
server._run_job = was
assert counts("scale") == (1, 1) and row("Meshes' sizes") is None, row("Meshes' sizes")
(M / "bbbbbbbbbbbb" / "scale.json").write_text(json.dumps({"status": "done"}))
assert server.admin_background({})["rows"], "what the page is given"
print("the server's queues OK")

# --- every thread server.py starts: followed by background.py, or here with why it needn't be. A new one that works
# through meshes should use background.each() or a background.queue(); any other goes in this list
NOT_FOLLOWED = {
    "again_worker": "goes on for as long as the server does: the admin page's beta bar says how far looking again has got",
    "NOTIFIER.send": "sends one notification", "NOTIFIER.follow": "listens for replies", "RANGES.run": "fetches Cloudflare's addresses",
    "worker": "runs jobs and areas' climbs: run_job() counts the jobs' kinds", "abtest_worker": "A/B tests have a list of their own (Meshing tab)",
    "repack_existing": "only queues", "bowl_existing": "only queues", "skyline_existing_meshes": "only queues", "holds_worker": "watches held-up videos, every few minutes",
    "contribution_pump": "queues held uploads", "site_health_loop": "sends the daily summary", "reap_machines": "ends idle machines",
    "download_ahead_worker": "fetches climbs' pages ahead as turns allow: nothing is worked out again", "snapshot_worker": "copies the database",
    "watch_usage": "measures the data (Room for data)", "watch_restores": "takes what the backup sends (Backups)", "drain_watch": "a deploy's wait",
    "stall_watch": "watches for jobs that hang", "startup_links": "names new climbs' links, in seconds", "visitors_mesh_list": "makes the list of meshes once",
    "_remake_mesh_list": "makes the list of meshes once", "match_area": "one upload's area", "stop_when_idle": "stops the server",
    "tell_back_up": "says it's up", "start_work": "the start itself, which the log follows", "dump_threads_now": "writes the threads' dump", "startup_records": "runs the four passes, each followed",
    "climb_additions": "one look at the uploads waiting to join their climbs: each has its own card's progress",
    "gym_names_worker": "asks OpenStreetMap what a gym or two are called, an hour apart: each is a line in the log",
    "dev_asks_worker": "looks at what the owner's tools asked of volunteers, every few seconds: each ask has its own status file",
    "boards_worker": "steps boards' jobs, every half minute: each has its own card under Jobs", "boards_step": "one step of them, at once when one is started",
    "go": "starts one project's next job", "make": "measures one pair of meshes",
    "mesh_opened": "puts an opened mesh's beta and bodies first, in a moment",
    "fallback_worker": "keeps meshes' files for deploys up to date every few minutes: a line in the log when any changed",
    "bake_existing": "only queues", "tiles_existing": "only queues", "body_existing": "only queues",
    "keep_closeups_existing": "reads each mesh's beta record once, in seconds: says how many videos' close-ups it kept",
    "mend_existing": "goes on for as long as the server does (every MEND_EVERY): each mesh it mends is a line in the log",
    "resume_texture_tests": "takes up the texture tests a restart cut into", "run_texture_test": "one texture test: the Dev tab follows it",
    "self._count": "one of the admin page's counts", "warm_projects": "works out the projects' list once",
    "slow_watch": "looks at slow requests while they last", "_steps_left_again": "works out the projects' steps left once",
    "board_joint_worker": "only queues, every BOARD_JOINT_EVERY: joint meshes are reconstruct jobs, details DETAIL_WORK",
    "dev_intake_worker": "looks at what the owner's tools sent to be taken in, every few seconds: each has its own status file",
    "effort_run": "makes the effort a viewer asked for, a mesh at a time (as mesh_opened)",
    "memreport.watch": "watches the server's memory: jumps and running short are written down",
    "show_before_existing": "once, over the handful of meshes in shown_before.json: each changed is a line in the log",
    "refresh_rows": "reads again the listed meshes' rows found old, each in well under a second, as lists find them",
    "run": "a function's own thread: old_by_data(), remesh_untied() and inputs_check() follow themselves; match_area() is one upload",
}
text = (ROOT / "backend" / "server.py").read_text()
tree = ast.parse(text)
sources = {n.name: ast.get_source_segment(text, n) for n in tree.body if isinstance(n, ast.FunctionDef)}
targets = set()
for n in ast.walk(tree):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "Thread":
        for k in n.keywords:
            if k.arg == "target" and not isinstance(k.value, ast.Lambda):
                targets.add(ast.unparse(k.value))
followed = lambda name: "background.each(" in sources.get(name, "") or "_WORK.ended(" in sources.get(name, "")  # noqa: E731
volunteers = (ROOT / "backend" / "volunteers.py").read_text()
loose = {t for t in targets if not followed(t) and t not in NOT_FOLLOWED and not (t in ("VOLUNTEERS.recompare", "VOLUNTEERS.resume_checks") and "background.each(" in volunteers)
         and not (t == "clip_sweep" and followed("clip_sweep_once"))}
assert not loose, f"started in server.py with nothing on the Status tab saying how far they've got: {sorted(loose)}"
gone = {t for t in NOT_FOLLOWED if t not in targets}
assert not gone, f"no longer started: {sorted(gone)}"
for name in ("old_by_data", "remesh_untied", "inputs_check", "clip_sweep_once", "match_all_areas", "inputs_existing_meshes", "pipeline_existing_meshes",
             "roi_existing_meshes", "collapsed_existing_meshes"):
    assert followed(name), name
print(f"threads OK: {len(targets)} looked at")
# reads take no lock (q()): one goes on while the database's lock is held, a write waits for it
import threading as _th  # noqa: E402
import time  # noqa: E402
held, let_go = _th.Event(), _th.Event()
_th.Thread(target=lambda: (server._db_lock.acquire(), held.set(), let_go.wait(), server._db_lock.release()), daemon=True).start()
held.wait()
t0 = time.time()
assert server.q("SELECT 1 AS x", one=True) == {"x": 1} and time.time() - t0 < 1, "a read waited for the lock"
wrote = _th.Thread(target=lambda: server.q("CREATE TABLE IF NOT EXISTS lock_test(x)", write=True), daemon=True)
wrote.start()
wrote.join(0.3)
assert wrote.is_alive(), "a write didn't wait for the lock"
let_go.set()
wrote.join(5)
assert not wrote.is_alive()
print("reads without the lock OK")

print("ALL BACKGROUND TESTS PASSED")
