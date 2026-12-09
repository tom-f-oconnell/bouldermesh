#!/usr/bin/env python3
"""Finding a mesh's beta on a machine (server.remote_beta()) where its videos come at different times: a job kept over a
restart is taken up though a video came since it was sent, which is looked at next; one not here is waited for. The
machine and the videos are stubs; offline.

    python3 tests/test_kept_beta.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-keptbeta-"))
os.environ["DATA_DIR"] = str(tmp)

import server  # noqa: E402

server.init_db()
MID, d = "aaaaaaaaaaaa", server.MESHES / "aaaaaaaaaaaa"
d.mkdir(parents=True)
(server.DATA / "compute").mkdir(parents=True, exist_ok=True)
(server.PROJECTS / "p" / "photos").mkdir(parents=True)
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", MID, "Dish", "mesh.glb", "project:p", 1.0, write=True)
A, B, C = (f"https://www.youtube.com/watch?v={x * 11}" for x in "abc")
here = {A: tmp / "a.mp4"}
for f in (tmp / "a.mp4", tmp / "b.mp4"):
    f.write_bytes(b"video")
server.youtube_mod.cached = lambda u: here.get(u)
server.beta_mod.videos = lambda mesh_dir: {u: {"frames": []} for u in (A, B, C)}
cuts: list[list[str]] = []
server.jobctl.run = lambda cmd, timeout=None: (cuts.append(cmd), pathlib.Path(cmd[-1]).write_bytes(b"cut"))[1]
sent, meanwhile, told, prios = [], [], [], []


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None, hold=False):
    """A machine: does the videos it was sent (the first job's, if it was kept), while others may come."""
    sent.append((sorted(n for n in files if n.startswith("videos/")), same["fingerprint"]))
    prios.append(getattr(server.pullwork._prio, "value", None))
    told.append((args, {n: pathlib.Path(f).read_bytes() for n, f in files.items() if n.startswith("videos/")}))
    for u in meanwhile:
        here[u] = tmp / "b.mp4"
    meanwhile.clear()
    back = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (back / "out").mkdir()
    before = json.loads((d / "beta.json").read_text()) if (d / "beta.json").exists() else {}
    did = [v for v in before.get("videos", [])] + [{"url": A if not before.get("videos") else B, "status": "done", "holds": []}]
    (back / "out" / "beta.json").write_text(json.dumps({"status": "queued", "resume": True, "videos": did, "waiting_videos": [u for u in (A, B, C) if u not in {v["url"] for v in did}]}))
    return {}, back


server.MACHINES.task = task
said: list[str] = []
(d / "beta.json").write_text(json.dumps({"status": "queued", "videos": []}))
meanwhile.append(B)
server._beta_wake.event()
server.remote_beta(MID, "p", said.append)       # B came while the machine did A: no Refused, so it isn't waited for, but next
rec = server.beta_mod.load(d)
assert rec["status"] == "queued" and rec["resume"] and rec["waiting_videos"] == [B] and [v["url"] for v in rec["videos"]] == [A], rec
assert any("1 video came since it was sent" in line for line in said), said
assert server.beta_ready(MID), "ready to be taken at once"
try:
    server.remote_beta(MID, "p", said.append)   # then B; C, not here, is for volunteers to fetch, as ever
    raise AssertionError("C waited for")
except server.youtube_mod.Refused:
    pass
assert [v["url"] for v in server.beta_mod.load(d)["videos"]] == [A, B]
assert sent[0][0] == [f"videos/{'a' * 11}.mp4"] and sent[1][0] == [f"videos/{'b' * 11}.mp4"] and sent[0][1] == sent[1][1], \
    "whatever its videos, the same job: one kept over a restart is taken up"

# ---- how much of each video is looked through: the admin page's minutes, which the machine is told, and its videos
# are cut to (and a moment more, so that it can tell one that goes on); one looked at from further in is sent whole
assert server.beta_seconds() == server.beta_mod.MAX_SECONDS == 1800 and told[0][0] == {"seconds": 1800.0}, told[0][0]
assert cuts[0][cuts[0].index("-t") + 1] == "1802" and told[0][1] == {f"videos/{'a' * 11}.mp4": b"cut"}
server.settings().update({"beta.minutes": 10})
assert server.beta_seconds() == 600.0
for bad in (0, 601, 2.5, "ten"):
    try:
        server.settings().update({"beta.minutes": bad})
        raise AssertionError(f"{bad!r} minutes taken")
    except ValueError:
        pass
(d / "beta.json").write_text(json.dumps({"status": "queued", "videos": []}))
server.beta_mod.videos = lambda mesh_dir: {A: {"frames": []}, B: {"frames": [], "times": {"late.jpg": 2000.0, "later.jpg": 2100.0}}}
cuts.clear()
server.remote_beta(MID, "p", said.append)
args, files = told[-1]
assert args == {"seconds": 600.0} and sent[-1][1] != sent[0][1], "told the minutes; a job kept from before they changed isn't taken up as this one"
assert files == {f"videos/{'a' * 11}.mp4": b"cut", f"videos/{'b' * 11}.mp4": b"video"}, "B's placed frames are 33 min in: sent whole"
assert len(cuts) == 1 and cuts[0][cuts[0].index("-t") + 1] == "602"

# ---- found here, not on a machine: run_beta() gives find() the same minutes, and each video's look gets them
asked: list[dict] = []


def analyse(url, *a, **k):
    asked.append({"url": url, **k})
    return {"holds": [{"p": [0, 0, 0]}], "reference": None, "poses": [], "with_climber": 1, "frames": 1, "placed_frames": 1}


server.offloading = lambda: False
server.need_back = lambda *a, **k: None
server.queue_scale = server.want_lines = lambda mid: None
server.beta_mod.Mesh.load, server.beta_mod._pose_model, server.beta_mod.analyse_video = (lambda _: None), (lambda _: None), analyse
here[B] = tmp / "b.mp4"
server.beta_mod.videos = lambda mesh_dir: {A: {"tag": "aa", "title": None, "uploader": None, "frames": {}},
                                           B: {"tag": "bb", "title": None, "uploader": None, "frames": {}, "times": {"late.jpg": 2000.0}}}
(d / "beta.json").write_text(json.dumps({"status": "queued", "videos": []}))
server.run_beta(MID)
rec = server.beta_mod.load(d)
assert rec["status"] == "done" and [v["status"] for v in rec["videos"]] == ["done", "done"], (rec["status"], (d / "beta.log").read_text()[-300:])
assert [(k["url"], k["seconds"], k["begin"]) for k in asked] == [(A, 600.0, 0.0), (B, 600.0, 1990.0)], asked

# a mesh's first beta goes first; looking its videos again is backfill, beside bodies, unless someone's looking at it
(d / "beta.json").write_text(json.dumps({"status": "queued", "videos": []}))
server.remote_beta(MID, "p", said.append)
assert prios[-1] == server.pullwork.PRIO_OWNER
(d / "beta.json").write_text(json.dumps({"status": "queued", "resume": True, "again": [A], "videos": [{"url": A, "status": "done"}]}))
server.remote_beta(MID, "p", said.append)
assert prios[-1] == server.pullwork.PRIO_BACKFILL
server._looked[MID] = server.time.time()
(d / "beta.json").write_text(json.dumps({"status": "queued", "resume": True, "again": [A], "videos": [{"url": A, "status": "done"}]}))
server.remote_beta(MID, "p", said.append)
assert prios[-1] == server.pullwork.PRIO_OWNER
print("beta's priority OK")

# ---- every video done, yet left queued (its job lost with its machine): done, not taken again twice a second for days
server.offloading = lambda: True
(d / "beta.json").write_text(json.dumps({"status": "queued", "resume": True, "videos": [{"url": A, "status": "done"}, {"url": B, "status": "no holds found"}]}))
server.run_beta(MID)
assert server.beta_mod.load(d)["status"] == "done", (d / "beta.log").read_text()[-300:]
# and one left queued with nothing written waits before it's taken again
(d / "beta.json").write_text(json.dumps({"status": "queued", "videos": []}))
before = server.beta_written(MID)
server.beta_not_again(MID, before)
assert not server.beta_ready(MID) and server.beta_mod.load(d)["machine_wait"] > server.time.time() + 500
print("nothing left to find OK")
print("ALL KEPT BETA TESTS PASSED")
