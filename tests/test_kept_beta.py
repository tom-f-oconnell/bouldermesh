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
server.jobctl.run = lambda cmd, timeout=None: pathlib.Path(cmd[-1]).write_bytes(b"cut")
sent, meanwhile = [], []


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None):
    """A machine: does the videos it was sent (the first job's, if it was kept), while others may come."""
    sent.append((sorted(n for n in files if n.startswith("videos/")), same["fingerprint"]))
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
print("ALL KEPT BETA TESTS PASSED")
