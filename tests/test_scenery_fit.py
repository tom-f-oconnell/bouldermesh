#!/usr/bin/env python3
"""A capture's scenery fitted for one of its meshes other than the one its project shows, asked for on the admin page
(server.admin_scenery_fit()): ahead of the scenery queue, and at PRIO_NEXT on the machines, kept over a restart; and
every fit a job its machine is taken up from after one; whose goes first, and what's sent or asked for while one is
being fitted. Offline: the fit and the machines are stubbed."""
import contextlib
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-sceneryfit-"))
os.environ["DATA_DIR"] = str(tmp)

import server  # noqa: E402

server.init_db()
PID, SHOWN, OTHER = "p0000000000a", "aaaaaaaaaaa1", "bbbbbbbbbbb2"
server.q("INSERT INTO projects(id,name,created,status,mesh_id) VALUES(?,?,?,?,?)", PID, "A Rock (capture)", 1.0, "done", SHOWN, write=True)
for mid in (SHOWN, OTHER):
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, "A Rock", "mesh.glb", f"project:{PID}", 1.0, write=True)
    (server.MESHES / mid).mkdir(parents=True)
    (server.MESHES / mid / "cameras.json").write_text("{}")
(server.PROJECTS / PID / "scenery").mkdir(parents=True)

# not yet: its scenery hasn't all come
try:
    server.admin_scenery_fit({"mesh": OTHER})
    raise AssertionError("refused before the scenery has come")
except ValueError as e:
    assert "scenery" in str(e), e
(server.PROJECTS / PID / "scenery" / server.SCENERY_DONE).write_text("{}")
try:
    server.admin_scenery_fit({"mesh": "cccccccccccc"})
    raise AssertionError("no such mesh")
except ValueError:
    pass

# another capture queued first, in the ordinary way
server.queue_scenery("p0000000000b")
got = server.admin_scenery_fit({"mesh": f"https://boulderme.sh/m/{OTHER}"})
assert OTHER in got["result"], got
first = server._sceneries.get()
assert first[0] == 0 and first[2] == PID, ("ahead of the queue", first)
assert server._sceneries.get()[2] == "p0000000000b"
server._scenery_busy.clear()

# a restart: the fit asked for is queued again first, for the mesh asked for, as soon
assert server.sceneries_left() == 1
first = server._sceneries.get()
assert first[0] == 0 and first[2] == PID and server.scenery_asked(PID) == (OTHER, server.PRIO_NEXT), first

# fitted for the mesh asked for, not the one its project shows, at PRIO_NEXT
asked = {}
server.splat_mod.capture_task = lambda mesh, proj: (asked.setdefault("mesh", mesh.name), {"ties": {}, "placed": 1, "frames": 1, "views": []})[1]
server.mesh_inputs = lambda mid, pid, photos: {}


@contextlib.contextmanager
def priority(p):
    asked["prio"] = p
    yield


server.pullwork.priority = priority
back = tmp / "back"
back.mkdir()
server.MACHINES.task = lambda kind, files, args, label, log, **kw: (asked.setdefault("label", label), asked.setdefault("same", kw.get("same")), (None, back))[2]
server.take_made = lambda back, mid, kind: (asked.setdefault("into", mid), ["scene.splat"])[1]
assert server.run_scenery(PID) is False
same = asked.pop("same")
assert same["rules"] == server.SCENERY_VERSION and same["fingerprint"] and "splat" in server.pullwork.LASTING, same
assert asked == {"mesh": OTHER, "prio": server.PRIO_NEXT, "label": f"scenery: {OTHER}", "into": OTHER}, asked
tried = json.loads((server.PROJECTS / PID / "scenery" / server.SCENERY_TRIED).read_text())
assert tried["mesh"] == OTHER, tried
assert f"for mesh {OTHER}, asked for" in (server.PROJECTS / PID / "job.log").read_text()

# with settings of its own for smeared frames, which its machine is given, a restart keeps, and its score is noted with
for bad in ({"least": 2}, {"from_px": 0}, {"soft": 1}, {"power": True}, {"coarse": 1}, "least"):
    try:
        server.admin_scenery_fit({"mesh": OTHER, "blur": bad})
        raise AssertionError(f"taken: {bad}")
    except ValueError:
        pass
server._scenery_busy.clear()
got = server.admin_scenery_fit({"mesh": OTHER, "blur": {"least": 0.3, "drop_px": 30}, "place": True})
assert "least 0.3, drop_px 30" in got["result"], got
assert "placed again" not in got["result"] and not server.scenery_place(PID), "placing frames again is of a Splat only's alone"
server._sceneries.get()
server._scenery_busy.clear()
assert server.sceneries_left() == 1 and server._sceneries.get()[2] == PID
WANT = {"least": 0.3, "drop_px": 30}     # what was said alone: the rest is as the fit itself has it
assert server.scenery_blur(PID) == {"blur": WANT}, "kept over the restart"
given = {}
plain = server.MACHINES.task


def fits(kind, files, args, label, log, **kw):
    given.update(args)
    (server.MESHES / OTHER / server.splat_mod.RECORD).write_text(json.dumps({"sources": "capture", "fit_version": server.splat_mod.FIT_VERSION, "photos": 40,
        "splats": 9, "seconds": 5, "quality": {"psnr": 19.5, "held": 4}, "blur": {**server.splat_mod.blur_settings(args["blur"]), "smeared": 7, "left_out": 2, "px_max": 41.0}}))
    return None, back


server.MACHINES.task = fits
assert server.run_scenery(PID) is False
server.MACHINES.task = plain
(server.MESHES / OTHER / server.splat_mod.RECORD).unlink()
assert given["blur"] == WANT, given
row = server.splat_fits()[0]
assert (row["mesh"], row["name"], row["psnr"], row["views"], row["asked"], row["blur"]["left_out"]) == (OTHER, "A Rock", 19.5, 40, WANT, 2), row
assert "placing" not in row and row["blur"]["from_px"] == 8.0 and row["blur"]["least"] == 0.3, "one behind a mesh: its frames are where the mesh's photos put them"
assert "drawn at 19.5 dB; 7 frames smeared over 8 px (to 41), 2 left out" in (server.PROJECTS / PID / "job.log").read_text()

# once done (the worker's thread), it's forgotten: the next is for the mesh its project shows again, at its own priority
server._sceneries.put((0, 0, PID))
server.threading.Thread(target=server.scenery_worker, args=(server._sceneries,), daemon=True).start()
for _ in range(100):
    if PID not in server._scenery_busy:
        break
    server.time.sleep(0.05)
assert server.scenery_asked(PID) is None and not (server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).exists()
asked.clear()
server.run_scenery(PID)
assert asked["mesh"] == SHOWN and asked["prio"] != server.PRIO_NEXT, asked

# a panorama stitched before splat.PANO_VERSION, or a fit before FIT_VERSION: the capture is fitted again at the start;
# one done now isn't
assert server.sceneries_left() == 0
outdated = lambda mid: server.splat_mod.outdated(server.MESHES / mid)  # noqa: E731
(server.MESHES / SHOWN / server.splat_mod.PANO_FILE).write_bytes(b"webp")
now = {"sources": "capture", "fit_version": server.splat_mod.FIT_VERSION}
(server.MESHES / SHOWN / server.splat_mod.RECORD).write_text(json.dumps({**now, "pano": {"frames": 3}}))
assert outdated(SHOWN) and not outdated(OTHER)
assert server.sceneries_left() == 1
(server.MESHES / SHOWN / server.splat_mod.RECORD).write_text(json.dumps({**now, "pano": {"frames": 3, "version": server.splat_mod.PANO_VERSION}}))
assert not outdated(SHOWN) and server.sceneries_left() == 0
(server.MESHES / SHOWN / server.splat_mod.RECORD).write_text(json.dumps({"sources": "capture", "pano": {"frames": 3, "version": server.splat_mod.PANO_VERSION}}))
assert outdated(SHOWN) and server.sceneries_left() == 1, "fitted before FIT_VERSION"
(server.MESHES / SHOWN / server.splat_mod.RECORD).write_text(json.dumps({"pano": {"frames": 3, "version": server.splat_mod.PANO_VERSION}}))
assert not outdated(SHOWN), "a splat of a mesh's own photos isn't a capture's to fit again"
# a poor splat (its held-back frames drawn under viewer.splat_min_psnr) isn't listed, but its score is, for the owner
(server.MESHES / SHOWN / server.splat_mod.FILE).write_bytes(b"x" * 32)
(server.MESHES / SHOWN / server.splat_mod.RECORD).write_text(json.dumps({**now, "nudges": {"scn_a_001.jpg": [0] * 6}, "quality": {"psnr": 17.5},
                                                                         "rock": {"centre": [0, 0], "radius": 2.0}}))
assert server.splat_poor(SHOWN) == 17.5 and not server.scene_parts(SHOWN, "full")[0]
server.settings().update({"viewer.splat_min_psnr": 0})
assert server.splat_poor(SHOWN) is None and server.scene_parts(SHOWN, "full")[0], "0: all shown"
# ---- one no machine could take is tried again in a minute while this server has just started (machines with nothing to
# do haven't asked it for work yet), and when it was asked for ahead of the queue; else in half an hour
began = server.PROCESS_BEGAN
assert server.scenery_again_in(1, began + 30) == 60 and server.scenery_again_in(1, began + server.SCENERY_START - 1) == 60
assert server.scenery_again_in(1, began + server.SCENERY_START + 1) == server.SCENERY_WAIT == 1800
assert server.scenery_again_in(0, began + 86400) == 60

# ---- whose goes first: a walk just sent, before all that are fitted again, one of which waits for a machine meanwhile
server._scenery_busy.clear(), server._sceneries_again.queue.clear()
server.threading.Thread(target=server.scenery_worker, args=(server._sceneries_again,), daemon=True).start()
held = {n: server.threading.Event() for n in range(1, 9)}   # each capture's fits wait on a machine till let go
fitted: list[int] = []      # the captures (by number) whose fits began, as they did
ended: list[int] = []
pid_of, mesh_of = (lambda n: f"p00000000c{n:02}"), (lambda n: f"cccccccccc{n:02}")


def on_machine(kind, files, args, label, log, **kw):
    n = int(label[-2:])
    fitted.append(n)
    assert held[n].wait(20), f"{label} was never let go"
    server.jobctl.check()
    ended.append(n)
    return None, back


def until(what, seconds: float = 5.0) -> bool:
    end = server.time.time() + seconds
    while not what() and server.time.time() < end:
        server.time.sleep(0.02)
    return bool(what())


def walk(n: int, tried: bool = False) -> None:
    """A capture whose walk has all come and whose mesh is made, its scenery fitted before (tried) or not."""
    server.q("INSERT INTO projects(id,name,created,status,mesh_id) VALUES(?,?,?,?,?)", pid_of(n), f"Rock {n} (capture)", 1.0, "done", mesh_of(n), write=True)
    (server.MESHES / mesh_of(n)).mkdir()
    (server.MESHES / mesh_of(n) / "cameras.json").write_text("{}")
    d = server.PROJECTS / pid_of(n) / "scenery"
    d.mkdir(parents=True)
    (d / "scn_a_000.jpg").write_bytes(b"\xff\xd8")
    if tried:
        (d / server.SCENERY_DONE).write_text(json.dumps({"at": 100.0, "frames": 1}))
        (d / server.SCENERY_TRIED).write_text(json.dumps({"mesh": mesh_of(n), "at": 200.0}))


server.MACHINES.task = on_machine
server.take_made = lambda back, mid, kind: ["scene.splat"]
walk(1, tried=True), walk(2, tried=True), walk(3)
server.queue_scenery(pid_of(1)), server.queue_scenery(pid_of(2))
assert until(lambda: fitted == [1]), fitted
held[3].set()
got, code = server.scenery_done(pid_of(3))
assert code == 200 and got == {"frames": 1, "queued": True}, got
assert until(lambda: ended == [3]), ("held up by one fitted again that waits for a machine", fitted, ended)
assert server._scenery_left()["waiting"] == 1 and server._scenery_left()["running"] == [{"name": "Rock 1 (capture)", "frac": 0.0}], server._scenery_left()
held[1].set(), held[2].set()
assert until(lambda: not server._scenery_busy) and fitted == [1, 3, 2], (fitted, "one at a time of those fitted again")

# more of a walk sent (the apps' Add more) while it's being fitted: fitted again after, with it; not where its app only
# says it's all here again, as its answer was lost
walk(4)
server.scenery_done(pid_of(4))
assert until(lambda: 4 in fitted), fitted
server.scenery_done(pid_of(4))
(server.PROJECTS / pid_of(4) / "scenery" / "scn_b_000.jpg").write_bytes(b"\xff\xd8")
assert server.scenery_done(pid_of(4))[0] == {"frames": 2, "queued": True}
server.scenery_done(pid_of(4))
held[4].set()
assert until(lambda: ended.count(4) == 2), ("the walk sent while its capture was being fitted", ended)
assert until(lambda: pid_of(4) not in server._scenery_busy) and ended.count(4) == 2 and not server.scenery_new(pid_of(4)), ended
# and one asked for on the admin page meanwhile, for another of its meshes
walk(5)
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mesh_of(6), "A Rock", "mesh.glb", f"project:{pid_of(5)}", 1.0, write=True)
(server.MESHES / mesh_of(6)).mkdir()
(server.MESHES / mesh_of(6) / "cameras.json").write_text("{}")
server.scenery_done(pid_of(5))
assert until(lambda: 5 in fitted), fitted
server.admin_scenery_fit({"mesh": mesh_of(6)})
held[5].set(), held[6].set()
assert until(lambda: ended[-2:] == [5, 6]), ("asked for while another of its fits was going", ended)
assert until(lambda: pid_of(5) not in server._scenery_busy) and server.scenery_asked(pid_of(5)) is None

# the server stopped between a fit and the one of what was sent during it: queued as it starts, as one just sent
walk(7)
held[7].set()
(server.PROJECTS / pid_of(7) / "scenery" / server.SCENERY_DONE).write_text(json.dumps({"at": server.time.time(), "frames": 1}))
real_task, server.MACHINES.task = server.MACHINES.task, lambda *a, **kw: (
    (server.PROJECTS / pid_of(7) / "scenery" / server.SCENERY_DONE).write_text(json.dumps({"at": server.time.time(), "frames": 2})), (None, back))[1]
assert server.run_scenery(pid_of(7)) is False
server.MACHINES.task = real_task
(server.MESHES / mesh_of(7) / server.splat_mod.RECORD).write_text(json.dumps(now))
before = len(fitted)
assert server.sceneries_left() >= 1 and until(lambda: 7 in fitted[before:]), "more of its scenery came than was fitted"
assert until(lambda: not server._scenery_busy) and server.sceneries_left() == 0, server._scenery_busy
# a job stopped on the server's first worker, whose job control threads given none share, doesn't end the scenery's
server.shared_control.stop()
walk(8)
held[8].set()
server.scenery_done(pid_of(8))
assert until(lambda: 8 in ended), "its thread ended with a job of the first worker's"
server.shared_control.begin()
print("ALL SCENERY FIT TESTS PASSED")
