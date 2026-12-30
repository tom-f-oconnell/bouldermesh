#!/usr/bin/env python3
"""Climbers' bodies as the server has them made (server.py's body queue, body.py): which goes it asks a machine for, at
what priority, what it takes back of what comes, what it keeps as its climbs' lines move, and what the viewer is given.
The machine is a stand-in that writes what remote_job.py --task body would; no GPU, video or SAM 3D Body. Offline.

    python3 tests/test_body_jobs.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-body-"))
os.environ["DATA_DIR"] = str(tmp / "data")

import numpy as np  # noqa: E402

import body  # noqa: E402
import pullwork  # noqa: E402
import server  # noqa: E402

server.init_db()
q = server.q
MID, PID = "bbbbbbbbbbbb", "p1"
A, B = "https://www.youtube.com/watch?v=aaaaaaaaaaa", "https://www.youtube.com/watch?v=bbbbbbbbbbb"
d = server.MESHES / MID
d.mkdir(parents=True)
(server.PROJECTS / PID / "photos").mkdir(parents=True)
q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", MID, "Mesh", "mesh.glb", f"project:{PID}", 1.0,
  server.MESH_RULES, write=True)
(d / "mesh.glb").write_bytes(b"glb")
(d / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": 0.5}))
(d / "beta.json").write_text(json.dumps({"status": "done", "videos": [{"url": A, "status": "done", "holds": []}, {"url": B, "status": "done", "holds": []}]}))


def lines(goes_a, goes_b):
    (d / "lines.json").write_text(json.dumps({"key": "k", "lines": {}, "zones": {}, "holds": {A: {"goes": goes_a}, B: {"goes": goes_b}}}))


lines([{"t0": 1.25, "t1": 9.25, "sent": True, "shown": True, "reach": 4}, {"t0": 20.25, "t1": 30.25, "sent": False, "shown": True, "reach": 2}],
      [{"t0": 2.25, "t1": 5.25, "sent": False, "shown": True, "reach": 1}])
video = tmp / "v.mp4"
video.write_bytes(b"video")
server.youtube_mod.cached = lambda url: video if url in (A, B) else None
server.offloading = lambda: True
assert server.body_ready() and "weights" in server.body_ready() and not server.queue_body(MID), "no weights: none queued"
for n in body.SAM_FILES:
    (server.MODELS / body.SAM_NAME / n).parent.mkdir(parents=True, exist_ok=True)
    (server.MODELS / body.SAM_NAME / n).write_bytes(b"x")
assert server.body_ready() is None

sent, mode, sames = [], {"fail": set()}, []


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None, hold=False):
    sent.append((kind, sorted(files), args, getattr(pullwork._prio, "value", None), version))
    sames.append(same)
    back = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    out = back / "out"
    out.mkdir()
    made, failed = {}, {}
    for go in args["goes"]:
        assert go["mpu"] == 0.5 and len(go["stature"]) == 2
        # a go made again from what its frames showed is sent that, not its video (as body.make() takes a `seen` go)
        assert f"mesh/{body.SEEN_FILE.format(key=go['key'])}" in files if go.get("seen") else args["videos"][go["url"]]
        if go["t0"] in mode["fail"]:
            failed[go["key"]] = "ValueError: no"
            continue
        rec = {"version": body.VERSION, "url": go["url"], "t0": go["t0"], "t1": go["t1"], "sent": go["sent"], "climb": go["climb"], "mpu": 0.5,
               "frames": [{"t": go["t0"], "X": {}, "hands": {}, "contact": [], "foot": {}}], "key": go["key"]} | mode.get("stamp", {})
        (out / body.GO_FILE.format(key=go["key"])).write_text(json.dumps(rec))
        if not go.get("seen"):
            body.write_seen(out / body.SEEN_FILE.format(key=go["key"]), {"version": 1, "frames": {str(go["t0"]): {"sam": None, "cam": None}}})
        made[go["key"]] = {k: rec[k] for k in ("url", "t0", "t1", "sent", "climb")} | {"frames": 1} | mode.get("index", {})
    (out / body.FILE).write_text(json.dumps({"version": body.VERSION, "goes": made, "failed": failed}))
    return {}, back


server.MACHINES.task = task
# a climb's one go (a mesh of no climb: its videos one nameless climb's): A's send
assert [(g["url"], g["t0"]) for g in server.body_wanted(MID)] == [(A, 1.25)]
# paused on the admin page: none queued, and one queued before is let go of by the worker; queued again as it's unpaused
server.settings().update({"bodies.paused": True})
server.apply_settings()
assert "paused" in server.body_ready() and not server.queue_body(MID)
server.settings().update({"bodies.paused": False})
calls = []
was_existing, server.body_existing = server.body_existing, lambda wait=240: calls.append(wait)
server.apply_settings()
time.sleep(0.2)
server.body_existing = was_existing
assert calls == [0], calls
assert server.queue_body(MID) and not server.queue_body(MID), "queued once"
server._bodies.get_nowait()
assert server.run_body(MID) is False
kind, files, args, prio, version = sent[-1]
assert kind == "body" and prio == server.PRIO_BODY and version == server.BODY_SCRIPT
assert sames[-1]["rules"] == body.VERSION and sames[-1]["fingerprint"], "kept over a restart, for it to be taken up after"
assert "mesh/mesh.glb" in files and any(f.startswith("videos/") for f in files) and not any("photos/" in f for f in files)
rec = body.load(d)
assert [g["t0"] for g in rec["goes"].values()] == [1.25] and not rec["failed"]
assert server.body_wanted(MID) == [], "made: not asked for again"
k1 = next(iter(rec["goes"]))
assert (d / body.GO_FILE.format(key=k1)).is_file()
older = {**rec, "goes": {k1: {kk: v for kk, v in rec["goes"][k1].items() if kk != "version"}}}     # made before versions were kept
body.write_json(d / body.FILE, older)
assert [g["t0"] for g in server.body_wanted(MID)] == [1.25], "made under an older body.py: made again"
assert [g["key"] for g in server.body_shown(MID, False)["goes"]] == [k1], "and still shown meanwhile"
body.write_json(d / body.FILE, rec)
print("a climb's one go made OK")

# made by older code (codestamp): made again only with bodies.again_old, and not once it failed to be
import codestamp  # noqa: E402
stamped = {**rec, "goes": {k1: {**rec["goes"][k1], "code": "0123456789ab"}}}
body.write_json(d / body.FILE, stamped)
assert server.body_wanted(MID) == [] and server.old_bodies(MID) == [], "off: left as it is"
server.settings().update({"bodies.again_old": True})
assert [g["t0"] for g in server.body_wanted(MID)] == [1.25] and [g["key"] for g in server.old_bodies(MID)] == [k1]
body.write_json(d / body.FILE, {**stamped, "failed": {k1: "no"}})
assert server.body_wanted(MID) == [], "failed again: not asked again"
body.write_json(d / body.FILE, {**stamped, "goes": {k1: {**rec["goes"][k1], "code": codestamp.of("body")}}})
assert server.body_wanted(MID) == [] and server.old_bodies(MID) == [], "today's"
was_windows = server.VOLUNTEERS.clip_windows
body.write_json(d / body.FILE, stamped)
assert [g["t0"] for g in server.body_wanted(MID)] == [1.25]
try:        # full-size clips of it on their way, asked lately: it waits for them, its older body shown meanwhile
    server.VOLUNTEERS.clip_windows = lambda vid, since=0: [(1.0, 2.0)] if since < time.time() - 3600 else []
    assert server.body_wanted(MID) == [], "clips coming: waits"
    server.VOLUNTEERS.clip_windows = lambda vid, since=0: [(30.0, 40.0)]
    assert [g["t0"] for g in server.body_wanted(MID)] == [1.25], "clips coming of other times: made"
    server.VOLUNTEERS.clip_windows = lambda vid, since=0: []
    assert [g["t0"] for g in server.body_wanted(MID)] == [1.25], "asked longer ago than CLIPS_HOLD_H: made"
    server.VOLUNTEERS.clip_windows = lambda vid, since=0: [(1.0, 2.0)]
    body.write_json(d / body.FILE, {**stamped, "goes": {}})
    assert [g["t0"] for g in server.body_wanted(MID)] == [1.25], "no body of its video to show: made"
finally:
    server.VOLUNTEERS.clip_windows = was_windows
server._body_again.update(todo=None, at=0.0)
body.write_json(d / body.FILE, stamped)
assert [g["key"] for g in server.bodies_to_make(MID)] == [k1]
real_queue = server.queue_body
queued = []
server.queue_body = lambda mid, **kw: queued.append(mid) or True
did = server.body_again_step()
assert did["queued"] >= 1 and MID in queued, did
server.queue_body = real_queue
server.settings().update({"bodies.again_old": False})
assert server.bodies_to_make(MID) == [], "off: older code's are left as they are"
body.write_json(d / body.FILE, {**rec, "goes": {}})
assert [g["key"] for g in server.bodies_to_make(MID)] == [k1], "none made: to make, wherever its video is"
server._body_again.update(todo=None, at=0.0)
body.write_json(d / body.FILE, rec)
print("bodies by older code OK")

# what the viewer's given: the goes, then one's frames
shown = server.body_shown(MID, False)
assert [g["key"] for g in shown["goes"]] == [k1] and shown["goes"][0]["url"] == A
print("shown OK")

# every go asked for (the admin page's button): the rest, after all other work; one failing is said, not asked again
server._body_busy.discard(MID)
mode["fail"] = {2.25}
r = server.admin_body_every({})
assert "2 goes" in r["result"], r
server._bodies.get_nowait()
assert server.run_body(MID) is False and sent[-1][3] == server.PRIO_BODY_EVERY
rec = body.load(d)
assert sorted(g["t0"] for g in rec["goes"].values()) == [1.25, 20.25] and rec["every"] is True and len(rec["failed"]) == 1
assert server.body_wanted(MID) == []
print("every go OK")

# a version of a mesh taking over from one whose every go was asked for: asked of it too, and queued; its bodies are
# made again against its own rock, not carried
OLD, NEW, PLAIN = "0ld0ld0ld0ld", "n3wn3wn3wn3w", "p1a1np1a1np1"
for m in (OLD, NEW, PLAIN):
    q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", m, "Mesh", "mesh.glb", f"project:{PID}", 2.0,
      server.MESH_RULES, write=True)
    (server.MESHES / m).mkdir()
    for f in ("mesh.glb", "scale.json", "beta.json", "lines.json"):
        (server.MESHES / m / f).write_bytes((d / f).read_bytes())
body.write_json(server.MESHES / OLD / body.FILE, rec)
server.supersede(OLD, NEW)
got = body.load(server.MESHES / NEW)
assert got["every"] is True and got["goes"] == {} and got["version"] == body.VERSION, got
assert NEW in server._body_busy and server._bodies.get_nowait()[2] == NEW, "its bodies queued"
assert len(server.body_wanted(NEW)) == 3, "every shown go's"
server._body_busy.discard(NEW)
assert not server.carry_body_every(OLD, NEW), "asked already"
server.supersede(NEW, PLAIN)
assert body.load(server.MESHES / PLAIN)["every"] is True and server._bodies.get_nowait()[2] == PLAIN, "carried on"
server._body_busy.discard(PLAIN)
server.supersede(PLAIN, OLD)
assert server._bodies.empty()
assert body.load(server.MESHES / OLD) == rec, "its own record kept as it is"
body.write_json(server.MESHES / PLAIN / body.FILE, {"version": body.VERSION, "goes": {}})
(server.MESHES / NEW / body.FILE).unlink()
assert not server.carry_body_every(PLAIN, NEW) and not (server.MESHES / NEW / body.FILE).exists(), "not asked of the one before: not of it"
q("DELETE FROM meshes WHERE id IN (?,?,?)", OLD, NEW, PLAIN, write=True)
print("every go carried to a new version OK")

# beta being found again: its lines can't say which goes are wanted, so no body is let go of meanwhile (until Dec 4,
# 2026 all were deleted, as each mesh's lines were made again)
had = body.load(d)["goes"]
lines([{"t0": 1.75, "t1": 9.25, "sent": True, "shown": True, "reach": 4}], [])
server._again["videos"][MID] = {"0pnI_r3BosM"}
server.body_tidy(MID)
server._again["videos"].pop(MID)
assert body.load(d)["goes"] == had and len(list(d.glob("body-*.json"))) == 2
print("kept while beta's found again OK")

# the climb's lines moved its go (beta found again): the body of the go it overlaps is kept and shown until the new
# one's made; the other's set aside (not shown, its file kept: shown again if a go wants it); the new one wanted
server.body_tidy(MID)
rec = body.load(d)
k2 = next(k for k, g in had.items() if g["t0"] == 20.25)
assert [g["t0"] for g in rec["goes"].values()] == [1.25] and list(rec["retired"]) == [k2] and len(list(d.glob("body-*.json"))) == 2
assert [g["t0"] for g in server.body_wanted(MID)] == [1.75]
assert [g["key"] for g in server.body_shown(MID, False)["goes"]] == [k1]
assert "set aside" in (d / "body.log").read_text()
lines([{"t0": 50.0, "t1": 60.0, "sent": True, "shown": True, "reach": 4}], [])
server.body_tidy(MID)
rec = body.load(d)
assert rec["goes"] == {} and sorted(rec["retired"]) == sorted([k1, k2]) and len(list(d.glob("body-*.json"))) == 2, "overlapping no go: set aside"
lines([{"t0": 15.0, "t1": 25.0, "sent": True, "shown": True, "reach": 4}], [])
server.body_tidy(MID)
assert list(body.load(d)["goes"]) == [k2] and list(body.load(d)["retired"]) == [k1], "wanted again: shown again"
rec = body.load(d)
rec["retired"][k1]["retired"] -= (server.BODY_RETIRED_DAYS + 1) * 86400
body.write_json(d / body.FILE, rec)
server.body_tidy(MID)
assert body.load(d)["retired"] == {} and [f.name for f in d.glob("body-*.json")] == [body.GO_FILE.format(key=k2)], "long unwanted: deleted"
assert [f.name for f in d.glob("sam-*.json.gz")] == [body.SEEN_FILE.format(key=k2)], "and what its frames showed"
body.write_json(d / body.FILE, {**body.load(d), "goes": {}})
(d / body.GO_FILE.format(key=k2)).unlink()
lines([{"t0": 1.75, "t1": 9.25, "sent": True, "shown": True, "reach": 4}], [])
# one that's moved before: of the bodies set aside of the same part of the video only the one made last is shown, with
# those of its other parts; and a start does so for a mesh from before it did (regrip_existing())
kept, a = body.load(d), {"url": A, "version": body.VERSION, "gripped": body.GRIPS, "grips": []}
moved = {"a" * 12: {**a, "t0": 1.0, "t1": 9.25, "made": 5}, "b" * 12: {**a, "t0": 2.0, "t1": 9.5, "made": 9},
         "c" * 12: {**a, "t0": 1.5, "t1": 8.5, "made": 7}, "e" * 12: {**a, "t0": 0.0, "t1": 2.5, "made": 1}}
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {}, "retired": {k: {**g, "retired": time.time()} for k, g in moved.items()}})
server.body_tidy(MID)
assert sorted(body.load(d)["goes"]) == ["b" * 12, "e" * 12] and sorted(body.load(d)["retired"]) == ["a" * 12, "c" * 12], body.load(d)
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": moved})
waits, server.REGRIP_WAITS = server.REGRIP_WAITS, (0,)
start = threading.Thread(target=server.regrip_existing)     # at a low priority of its own
start.start()
start.join(60)
server.REGRIP_WAITS = waits
assert sorted(body.load(d)["goes"]) == ["b" * 12, "e" * 12] and sorted(body.load(d)["retired"]) == ["a" * 12, "c" * 12], body.load(d)
body.write_json(d / body.FILE, kept)
print("lines moved OK")

# an older body (body.py's VERSION raised since): kept and shown until the go's made again, then let go
go = server.body_goes(MID)[0][0]
old = body.key(go, 0.5, body.VERSION - 1)
body.write_json(d / body.FILE, {**body.load(d), "goes": {old: {"url": A, "t0": 1.75, "t1": 9.25, "version": body.VERSION - 1}}})
(d / body.GO_FILE.format(key=old)).write_text("{}")
server.body_tidy(MID)
assert list(body.load(d)["goes"]) == [old] and (d / body.GO_FILE.format(key=old)).is_file()
assert [g["key"] for g in server.body_shown(MID, False)["goes"]] == [old]
assert [g["key"] for g in server.body_wanted(MID)] == [go["key"]]
body.write_json(d / body.FILE, {**body.load(d), "goes": {**body.load(d)["goes"], go["key"]: {"url": A, "t0": 1.75, "t1": 9.25, "version": body.VERSION}}})
(d / body.GO_FILE.format(key=go["key"])).write_text("{}")
server.body_tidy(MID)
assert list(body.load(d)["goes"]) == [go["key"]] and not (d / body.GO_FILE.format(key=old)).is_file()
body.write_json(d / body.FILE, {**body.load(d), "goes": {}})
(d / body.GO_FILE.format(key=go["key"])).unlink()
print("older body kept until made again OK")

# the scale step measured the climber (body.go_size()): goes carry it; a body made with a size off by more than
# SIZE_AGAIN made again in place, one near it not
scale_file = d / "scale.json"
plain = scale_file.read_text()
scale_file.write_text(json.dumps({"status": "done", "metres_per_unit": 0.5, "estimates": [{"group": A, "metres_per_unit": 0.6, "height_cm": 174.0, "n": 50}]}))
go = server.body_goes(MID)[0][0]
assert abs(go["size"] - 0.5 / 0.6 * 174 / go["stature"][0]) < 1e-3, go
assert body.go_size({"estimates": [{"group": "elsewhere", "metres_per_unit": 0.6}]}, go) is None
for size, again in ((go["size"] * 1.01, False), (go["size"] * 1.2, True)):
    body.write_json(d / body.FILE, {**body.load(d), "goes": {go["key"]: {"url": A, "t0": 1.75, "t1": 9.25, "version": body.VERSION, "size": size}}})
    assert bool(server.body_wanted(MID)) == again, size
(d / body.GO_FILE.format(key=go["key"])).write_text(json.dumps({"size": go["size"] * 0.8}))     # made before sizes were kept
body.write_json(d / body.FILE, {**body.load(d), "goes": {go["key"]: {"url": A, "t0": 1.75, "t1": 9.25, "version": body.VERSION}}})
assert [g["key"] for g in server.body_wanted(MID)] == [go["key"]], "its file's size"
scale_file.write_text(plain)
body.write_json(d / body.FILE, {**body.load(d), "goes": {}})
(d / body.GO_FILE.format(key=go["key"])).unlink()
print("climber's size from the scale step OK")

# close-ups of holds being touched asked for at their full size, video by video
asked = []
real_want = server.want_full_windows
server.want_full_windows = lambda vid, windows, purpose, ref: asked.append((vid, windows, purpose, ref)) or True
assert server.want_closeups(MID, {"videos": [{"url": "https://www.youtube.com/watch?v=0pnI_r3BosM", "closeups": [{"t0": 8.0, "t1": 13.0}]},
                                             {"url": "https://www.youtube.com/watch?v=37bK8iEmizE"}]}) == 1
assert asked == [("0pnI_r3BosM", [[8.0, 13.0]], "closeups", MID)], asked
server.want_full_windows = real_want
assert server.fullclips.kept(server.FULL_VIDEOS, "0pnI_r3BosM") == [(8.0, 13.0)], "kept for holds' detail"
was = (d / "beta.json").read_bytes()
(d / "beta.json").write_text(json.dumps({"videos": [{"url": "https://www.youtube.com/watch?v=37bK8iEmizE", "closeups": [{"t0": 2.0, "t1": 5.0}]}]}))
assert server.keep_closeups_existing() >= 1 and server.fullclips.kept(server.FULL_VIDEOS, "37bK8iEmizE") == [(2.0, 5.0)]
(d / "beta.json").write_bytes(was)
print("close-ups asked for OK")

# bodies wait for beta being found again: running, queued to look again, or still to queue for it
assert server.beta_coming(MID, {"status": "running"}) and server.beta_coming(MID, {"status": "queued", "again": ["u"]})
assert not server.beta_coming(MID, {"status": "queued"}) and not server.beta_coming(MID, {"status": "done"})
server._again["videos"][MID] = {"0pnI_r3BosM"}
assert server.beta_coming(MID, {"status": "done"}) and server.body_goes(MID)[0] == []
server._again["videos"].pop(MID)
print("bodies wait for beta OK")

# opened: to the front of the queue, ahead of new meshes', once; its place further back is skipped after
server._body_busy.clear()
while not server._bodies.empty():
    server._bodies.get_nowait()
assert server.queue_body(MID)       # further back, as catching up
server._bodies.put((0, 0.0, "ffffffffffff"))     # a new mesh's
server._body_busy.add("ffffffffffff")
server.body_bump(MID)
server.body_bump(MID)
assert server._bodies.qsize() == 3 and server._bodies.queue[0][2] == MID and server._bodies.queue[0][0] == -1, server._bodies.queue
ran = []
real_run, real_wanted = server.run_body, server.body_wanted
server.run_body = lambda mid: ran.append(mid) or False
server.body_wanted = lambda mid, every=None: []     # made: nothing more wanted
done = threading.Event()
real_ended = server.BODY_WORK.ended
server.BODY_WORK.ended = lambda ok: (len(ran) == 2 and done.set())
threading.Thread(target=server.body_worker, daemon=True).start()
assert done.wait(10) and ran == [MID, "ffffffffffff"], ran
deadline = time.time() + 5
while not server._bodies.empty() and time.time() < deadline:
    time.sleep(0.05)
time.sleep(0.2)
assert ran == [MID, "ffffffffffff"] and MID not in server._body_bumped, ran
server.run_body, server.body_wanted, server.BODY_WORK.ended = real_run, real_wanted, real_ended
print("opened first OK")

# what came back that isn't as body.py makes it now is refused
back = tmp / "bad"
(back).mkdir()
(back / body.FILE).write_text(json.dumps({"version": body.VERSION - 1, "goes": {}}))
try:
    server.take_body(back, MID, [])
    raise AssertionError("took an old version's")
except RuntimeError:
    pass
# a body job's result line, as machines' images up to acd4a7c's print it (no "mesh"), is its result, not a failure's
import compute
said = []
assert compute.follow('@@result {"made": 1, "failed": 0}', None, said.append) == {"made": 1, "failed": 0}, said
assert compute.follow('@@result {"mesh": "", "made": 1, "failed": 0}', None, said.append)["made"] == 1
assert compute.follow('@@result {"other": 1}', None, said.append) is None and said == ['@@result {"other": 1}']
print("result line OK")

# a hold's grips, from the bodies' index, on the beta it's shown with
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {"k1": {"url": A, "grips": [
    {"limb": "lh", "hold": 3, "at": [1, 2, 3], "thumb": "pinch"}, {"limb": "rh", "hold": 3, "at": [3, 2, 1], "thumb": "unknown"},
    {"limb": "lf", "hold": 4, "at": None, "how": "toe"}]}}})
rec = server.held_by_bodies(MID, {"videos": [{"url": A, "holds": [{"id": 3, "p": [0, 0, 0]}, {"id": 4}, {"id": 5}]}, {"url": B, "holds": [{"id": 3}]}]})
h3, h4, h5 = rec["videos"][0]["holds"]
assert h3["grip"] == {"at": [2.0, 2.0, 2.0], "n": 2, "thumb": {"pinch": 1, "unknown": 1}}, h3
assert h4["grip"] == {"at": None, "n": 1, "how": {"toe": 1}} and "grip" not in h5 and "grip" not in rec["videos"][1]["holds"][0]
# grips with times go to the hold their limb held then, whatever id the body kept (the holds grouped again since);
# one whose limb held nothing then is no hold's, and one far from its hold is counted but not placed
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {"k1": {"url": A, "grips": [
    {"limb": "rf", "hold": 13, "t0": 56.75, "t1": 58.75, "at": [0.1, 0, 0], "how": "toe"},
    {"limb": "lh", "hold": 12, "t0": 60.25, "t1": 60.75, "at": [5, 5, 5]},
    {"limb": "rf", "hold": 3, "t0": 60.5, "t1": 61.0, "at": [9, 9, 9], "how": "toe"}]}}})
rec = server.held_by_bodies(MID, {"videos": [{"url": A, "grouped": [3, 0.5, 0.3, "x"], "holds": [
    {"id": 12, "p": [0, 0, 0], "contacts": [{"limb": "rf", "t0": 56.75, "t1": 58.75}, {"limb": "rf", "t0": 60.25, "t1": 61.25}]},
    {"id": 13, "p": [5, 5, 5], "contacts": [{"limb": "lf", "t0": 58.25, "t1": 58.75}]}]}]})
h12, h13 = rec["videos"][0]["holds"]
assert h12["grip"] == {"at": [0.1, 0.0, 0.0], "n": 2, "how": {"toe": 2}} and "grip" not in h13, (h12, h13)
print("grips on holds OK")

# regrip(): bodies made before their feet's soles counted get where their feet touched told again, from the bodies
# themselves: only the mesh's record changes, one with no foot on a hold is only marked, and none is done twice
grid = np.array([[x / 10, 0.0, z / 10] for x in range(-5, 45) for z in range(-5, 5)])
tris = np.array([[a, a + 1, a + 10] for x in range(49) for a in range(10 * x, 10 * x + 9)])
reads, real_read = [], server.beta_mod.geometry_or_copy
server.beta_mod.geometry_or_copy = lambda p: reads.append(p) or (grid, tris, None)
foot = {"limb": "lf", "hold": 4, "t0": 1.0, "t1": 1.5, "frames": 2, "touched": 0, "at": None, "how": "toe"}
hand = {"limb": "lh", "hold": 3, "t0": 1.0, "t1": 1.5, "at": [1, 2, 3]}
body.write_json(d / body.GO_FILE.format(key="k1"), {"version": body.VERSION, "url": A, "mpu": 1.0, "grips": [foot], "frames": [
    {"t": t, "X": {str(i): [.1 * i, .016 if i in (20, 22) else .2, 0.0] for i in body.JOINTS}, "contact": ["lf"]} for t in (1.0, 1.5)]})
goes = {"k1": {"url": A, "version": body.VERSION, "grips": [foot, hand]}, "k2": {"url": B, "version": body.VERSION, "grips": [hand]},
        "k3": {"url": B, "version": body.VERSION, "grips": [foot], "gripped": body.GRIPS}, "k4": {"url": B, "version": body.VERSION - 1, "grips": [foot]}}
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": goes, "every": True})
as_was = (d / body.GO_FILE.format(key="k1")).read_bytes()
assert server.regrip(MID) == 2 and server.regrip(MID) == 0 and len(reads) == 1
now = json.loads((d / body.FILE).read_text())
assert now["every"] and now["goes"]["k1"] == {**goes["k1"], "gripped": body.GRIPS, "grips": [{**foot, "touched": 2, "at": [2.1, .016, 0.0]}, hand]}, now
assert now["goes"]["k2"] == {**goes["k2"], "gripped": body.GRIPS} and now["goes"]["k3"] == goes["k3"] and now["goes"]["k4"] == goes["k4"]
assert (d / body.GO_FILE.format(key="k1")).read_bytes() == as_was
# at a start, one there was no memory to read, claimed by other reads, is tried again, and one that fails otherwise isn't
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": goes, "every": True})


def refused(p):
    reads.append(p)
    if len(reads) < 4:
        raise MemoryError("2.2 GB of it claimed by reads just begun")
    return grid, tris, None


server.beta_mod.geometry_or_copy, server.REGRIP_WAITS, nice = refused, (0,) * 5, os.getpriority(os.PRIO_PROCESS, 0)
again = threading.Thread(target=server.regrip_existing)     # at a low priority of its own
again.start()
again.join(60)
assert len(reads) == 4 and json.loads((d / body.FILE).read_text())["goes"] == now["goes"], reads
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": goes, "every": True})
server.beta_mod.geometry_or_copy = lambda p: reads.append(p) or 1 / 0
again = threading.Thread(target=server.regrip_existing)
again.start()
again.join(60)
assert len(reads) == 5 and json.loads((d / body.FILE).read_text())["goes"] == goes and os.getpriority(os.PRIO_PROCESS, 0) == nice
body.write_json(d / body.FILE, now)
server.beta_mod.geometry_or_copy = real_read
(d / body.GO_FILE.format(key="k1")).unlink()
print("feet's touching told again OK")

# beta then bodies, mesh by mesh: a mesh's bodies go ahead of other meshes' beta being found again (both backfill); one
# someone's looking at goes ahead of all backfill, its videos to look at again queued at once, ahead of every mesh
assert pullwork.PRIO_BACKFILL - 1 < server.PRIO_BODY < pullwork.PRIO_BACKFILL < server.PRIO_BODY_EVERY
server._looked.clear()
assert not server.looking(MID)
seen_again = []
real_queue_again, real_body_bump = server.queue_again, server.body_bump
server.queue_again = lambda mid, ahead=False, every=False: seen_again.append((mid, ahead)) or 2
server.body_bump = lambda mid: None
server._again.update(todo=["aaaaaaaaaaaa", MID], videos={MID: {"x"}, "aaaaaaaaaaaa": {"y"}})
server.mesh_opened(MID)
assert server.looking(MID) and seen_again == [(MID, True)] and server._again["todo"] == ["aaaaaaaaaaaa"] and MID not in server._again["videos"]
server.queue_again, server.body_bump = real_queue_again, real_body_bump
server._again.update(todo=None, videos={})
server._body_busy.clear()
while not server._bodies.empty():
    server._bodies.get_nowait()
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {}})
assert server.queue_body(MID) and server._bodies.queue[0][0] == -1, "looked at: its bodies first"
server._bodies.get_nowait()
assert server.run_body(MID) is False and sent[-1][3] == pullwork.PRIO_OWNER
server._looked.clear()
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {}})
server._body_busy.clear()
assert server.queue_body(MID) and server._bodies.queue[0][0] == 1
server._bodies.get_nowait()
assert server.run_body(MID) is False and sent[-1][3] == server.PRIO_BODY
print("beta and bodies interleaved, looked at first OK")

# goes that failed for a reason since fixed (BODY_FIXED) are let go of at the start, to be tried again; the rest stay failed
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {}, "failed": {"k1": "TypeError: '_Arriving' object is not subscriptable", "k2": "ValueError: no"}})
server.body_unfail(MID)
assert body.load(d)["failed"] == {"k2": "ValueError: no"} and "since fixed" in (d / "body.log").read_text()
print("failures since fixed tried again OK")

# beta found again: a go's times (and so its key) stay as they were, but the body's made again in place where the
# poses it was made from changed. One made before poses were kept with bodies: where beta finished after it, of this code
import codestamp  # noqa: E402
lines([{"t0": 1.25, "t1": 9.25, "sent": True, "shown": True, "reach": 4}], [])
server._body_busy.clear()
server._body_failed.clear()
poses = {A: [{"t": 1.25, "kp": [[1.0, 2.0]]}]}
(d / "beta_poses.json").write_text(json.dumps(poses))
beta_done = {"status": "done", "finished": time.time() - 100, "videos": [{"url": A, "status": "done", "holds": [], "code": codestamp.of("found")},
                                                                      {"url": B, "status": "done", "holds": []}]}
(d / "beta.json").write_text(json.dumps(beta_done))
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {}})
assert server.run_body(MID) is False
made = body.load(d)["goes"]
(k,) = made
assert made[k]["poses"] == server.poses_hash(MID, A) and server.body_wanted(MID) == [], "made: its poses kept with it"
(d / "beta.json").write_text(json.dumps({**beta_done, "finished": time.time() + 1}))
assert server.body_wanted(MID) == [] and server.bodies_to_make(MID) == [], "found again, the same poses: left as it is"
time.sleep(0.01)
(d / "beta_poses.json").write_text(json.dumps({A: [{"t": 1.25, "kp": [[1.5, 2.0]]}]}))
assert [g["key"] for g in server.body_wanted(MID)] == [k] and [g["key"] for g in server.bodies_to_make(MID)] == [k], "other poses"
assert server.beta_old(MID, json.loads((d / "beta.json").read_text())).get(A) == ["body"], "the owner's told it's old"
aside = set((d / server.BODY_SET_ASIDE).glob("*")) if (d / server.BODY_SET_ASIDE).is_dir() else set()
assert server.run_body(MID) is False and server.body_wanted(MID) == [] and body.load(d)["goes"][k]["poses"] == server.poses_hash(MID, A)
kept = set((d / server.BODY_SET_ASIDE).glob(f"body-{k}.*.json")) - aside
assert len(kept) == 1 and (d / body.GO_FILE.format(key=k)).is_file(), "the body it replaces set aside, not deleted"
new = set((d / server.BODY_SET_ASIDE).glob(f"sam-{k}.*.json.gz")) - aside
assert len(new) == 1 and body.load_seen(d / body.SEEN_FILE.format(key=k)), "what its frames showed beside it, the one it replaces set aside too"
legacy = {k: {kk: v for kk, v in body.load(d)["goes"][k].items() if kk != "poses"}}
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": legacy})
(d / "beta.json").write_text(json.dumps(beta_done))
assert server.body_wanted(MID) == [], "made before poses were kept, after beta finished"
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {k: {**legacy[k], "made": time.time() - 1000}}})
assert [g["key"] for g in server.body_wanted(MID)] == [k], "made before poses were kept, before beta finished"
(d / "beta.json").write_text(json.dumps({**beta_done, "videos": [{**beta_done["videos"][0], "code": "older"}, beta_done["videos"][1]]}))
assert server.body_wanted(MID) == [], "its video's beta by older code: found again later, not made again now"
(d / "beta.json").write_text(json.dumps({**beta_done, "status": "running"}))
assert server.bodies_refound(MID, body.load(d)["goes"]) == set(), "beta being found: wait for it"
(k_old,) = kept
os.utime(k_old, (1.0, 1.0))
server.body_tidy(MID)
assert k_old.is_file(), "kept by when it was set aside, not made"
print("bodies made again where beta's found again OK")

# a body by older code is made again from what its frames showed when it was made (its SEEN_FILE), on a machine but
# without its video or SAM: where that's of the poses beta has of the video now, by looking code as now's
(d / "beta.json").write_text(json.dumps(beta_done))
server._body_busy.clear()
server._body_failed.clear()
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {}})
assert server.run_body(MID) is False and not sent[-1][2]["goes"][0].get("seen") and any(f.startswith("videos/") for f in sent[-1][1]), "the first time: its video"
(k,) = body.load(d)["goes"]
seen_file = d / body.SEEN_FILE.format(key=k)
assert server.body_wanted(MID) == [] and seen_file.is_file()
was_seen, was_cached = (seen_file.stat().st_mtime_ns, seen_file.read_bytes()), server.youtube_mod.cached
server.settings().update({"bodies.again_old": True})     # the stand-in's bodies say no code: older code's
go = server.body_goes(MID)[0]
assert server.bodies_seen(MID, go) == {k} and [g["key"] for g in server.body_wanted(MID)] == [k]
server.youtube_mod.cached = lambda url: None        # its video sent to the backup since
assert [g["key"] for g in server.body_wanted(MID)] == [k] and [g["key"] for g in server.bodies_to_make(MID)] == [k], "wanted without its video"
asked, real_ask, real_in, real_queue = [], server.ask_back, server.video_in_backup, server.queue_body
server.ask_back, server.video_in_backup, server.queue_body = lambda u, room: asked.append(u) or 1, lambda u: True, lambda mid, **kw: True
server._body_again.update(todo=None, at=0.0)
assert server.body_again_step()["queued"] == 1 and asked == [], "queued, its video not asked back from the backup"
server.queue_body = real_queue
aside = set((d / server.BODY_SET_ASIDE).glob("*"))
mode.update(stamp={"code": codestamp.of("body")}, index={"seen": body.SEEN_FIRST})
assert server.run_body(MID) is False
kind, files, args, prio, version = sent[-1]
assert args["goes"][0]["seen"] is True and args["videos"] == {} and not any(f.startswith(("videos/", "clips/")) for f in files), (files, args)
assert f"mesh/{seen_file.name}" in files and "made again from what their frames showed" in (d / "body.log").read_text()
now = body.load(d)["goes"][k]
assert codestamp.current("body", now["code"]) and now["seen"] == body.SEEN_FIRST and not body.load(d)["failed"] and server.body_wanted(MID) == []
assert (seen_file.stat().st_mtime_ns, seen_file.read_bytes()) == was_seen, "what its frames showed stays as it was"
new = set((d / server.BODY_SET_ASIDE).glob("*")) - aside
assert [f.name.split(".")[0] for f in new] == [f"body-{k}"], "the body it replaces set aside; what its frames showed isn't"
# not from it: looked at by other code than now's, or beta's poses of it found again; then only with its video here
old_code = {**now, "code": "0123456789ab"}
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {k: {**old_code, "seen": "0123456789ab"}}})
assert server.bodies_seen(MID, go) == set() and server.body_wanted(MID) == [] and [g["key"] for g in server.bodies_to_make(MID)] == [k]
server._body_again.update(todo=None, at=0.0)
server.queue_body = lambda mid, **kw: False
assert server.body_again_step()["asked"] == 1 and asked == [A], "its video asked back"
server.ask_back, server.video_in_backup, server.queue_body = real_ask, real_in, real_queue
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {k: {**old_code, "poses": "0123456789ab"}}})
assert server.bodies_seen(MID, go) == set(), "made from other poses than beta has now"
body.write_json(d / body.FILE, {"version": body.VERSION, "goes": {k: {kk: v for kk, v in old_code.items() if kk != "seen"}}})
assert server.bodies_seen(MID, go) == {k}, "kept before what's kept said its looking code: the first's, as now's"
seen_file.rename(seen_file.with_suffix(".away"))
assert server.bodies_seen(MID, go) == set(), "nothing kept of what its frames showed"
seen_file.with_suffix(".away").rename(seen_file)
# it can't be made from it on the machine: not failed, and made with its video and SAM next
mode["fail"] = {1.25}
assert server.run_body(MID) is False and sent[-1][2]["goes"][0]["seen"] is True
left = body.load(d)
assert not left["failed"] and left["goes"][k]["no_seen"] == "ValueError: no" and left["goes"][k]["code"] == "0123456789ab", left
assert server.bodies_seen(MID, go) == set() and server.body_wanted(MID) == [] and seen_file.is_file()
assert (d / "body.log").read_text().rstrip().endswith("made 0 of 1; 1 not from what their frames showed (ValueError: no): with their videos and SAM next")
mode["fail"] = set()
server.youtube_mod.cached = was_cached
assert [g["key"] for g in server.body_wanted(MID)] == [k]
aside = set((d / server.BODY_SET_ASIDE).glob("*"))
assert server.run_body(MID) is False and not sent[-1][2]["goes"][0].get("seen") and any(f.startswith("videos/") for f in sent[-1][1])
now = body.load(d)["goes"][k]
assert "no_seen" not in now and codestamp.current("body", now["code"]) and server.body_wanted(MID) == []
assert sorted(f.name.split(".")[0] for f in set((d / server.BODY_SET_ASIDE).glob("*")) - aside) == [f"body-{k}", f"sam-{k}"], "looked at again: both replaced"
mode.pop("stamp"), mode.pop("index")
server.settings().update({"bodies.again_old": False})
print("bodies made again from what their frames showed OK")

# how hard a go's body works (effort.py): made when the viewer first asks, in the background; said where it can't be
# (the stand-in's body has no joints); made again once its body is; gone with a body no go wants
import effort  # noqa: E402


def effort_of(key):
    got = server.effort_shown(MID, key)
    for _ in range(200):
        if not got.get("pending"):
            break
        time.sleep(0.05)
        got = server.effort_shown(MID, key)
    return got


server.beta_mod.geometry_or_copy = lambda mesh_dir: ([[-9.0, 0, -9], [9, 0, -9], [0, 0, 9]], [[0, 2, 1]], None)
assert server.effort_shown(MID, k) == {"pending": True} and server.effort_shown(MID, "0" * 12) == {"none": True}
assert effort_of(k) == {"none": True} and not server._effort_busy and server.effort_shown(MID, k) == {"none": True}, "not tried over and over"
X = {19: [0, .95, 0], 18: [0, 1.48, 0], 17: [0, 1.72, 0]}
for sd, js in ((1, (5, 7, 9, 11, 13, 15, 20, 22, 24)), (-1, (6, 8, 10, 12, 14, 16, 21, 23, 25))):
    X |= dict(zip(js, ([.19 * sd, 1.44, 0], [.21 * sd, 1.14, 0], [.22 * sd, .88, 0], [.09 * sd, .95, 0], [.1 * sd, .5, 0], [.1 * sd, .08, 0],
                       [.1 * sd, 0, .17], [.14 * sd, 0, .14], [.1 * sd, 0, -.06])))
stand = {"version": body.VERSION, "url": A, "t0": 1.25, "t1": 2.25, "mpu": 0.5, "height_cm": 175.0, "size": 1.0, "key": k,
         "frames": [{"t": t, "X": {str(j): [c / 0.5 for c in p] for j, p in X.items()}, "contact": ["lf", "rf"], "foot": {"lf": "flat", "rf": "flat"}}
                    for t in (1.25, 1.75)]}
body.write_json(d / body.GO_FILE.format(key=k), stand)
got = effort_of(k)
assert [f["t"] for f in got["frames"]] == [1.25, 1.75] and got["frames"][0]["bal"] < .05 and got["off"] == 0 and "of" not in got, got
assert abs(got["frames"][0]["f"]["lf"][1] - .5) < .1 and got["ok"] == effort.BAL_OK and set(got["mean"]) == set(effort.MUSCLES)
assert "mesh/effort" not in " ".join(server.mesh_inputs(MID, PID, [])), "not sent to machines with a mesh's files"
(d / effort.FILE.format(key="0" * 12)).write_text("{}")
(d / "beta.json").write_text(json.dumps(beta_done))
server.body_tidy(MID)
assert sorted(f.stem for f in d.glob(effort.FILE.format(key="*"))) == [k], "a go's that's gone: its effort too"
print("effort OK")

# a job kept over a restart that a machine is on or has done, of goes all still wanted with others besides: taken up
# with its own goes, the others after it, rather than dropped as made from something else
import io, tarfile, types  # noqa: E401, E402
def kept_job(goes):
    path = pathlib.Path(tempfile.mkdtemp(dir=tmp)) / "in.tar"
    with tarfile.open(path, "w") as tar:
        data = json.dumps({"goes": goes, "videos": {}}).encode()
        info = tarfile.TarInfo("task.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return types.SimpleNamespace(input=path)
g1, g2, g3 = ({"url": A, "t0": t, "t1": t + 5, "key": f"k{t}", "mpu": 0.5, "stature": [174.0, 176.0]} for t in (1.0, 2.0, 3.0))
was_kept, asked = server.MACHINES.kept, []
try:
    server.MACHINES.kept = lambda task, label: asked.append((task, label)) or [kept_job([g2, g1])]
    assert server.kept_goes(MID, [g1, g2, g3]) == [g2, g1], "its own goes, in its own order"
    assert asked == [("body", f"bodies: {MID}")], asked
    assert server.kept_goes(MID, [g1, g2]) is None, "the same goes: taken up as it is"
    assert server.kept_goes(MID, [g1, {**g2, "t1": 9.0}, g3]) is None, "one of its goes changed: dropped"
    server.MACHINES.kept = lambda task, label: [types.SimpleNamespace(input=pathlib.Path(tmp) / "nonesuch.tar")]
    assert server.kept_goes(MID, [g1, g2, g3]) is None
finally:
    server.MACHINES.kept = was_kept
print("a kept job of fewer goes OK")

print("ALL BODY JOB TESTS PASSED")
