#!/usr/bin/env python3
"""A capture of the scenery alone (the apps' Splat only, the site's owner's): its frames placed where the phone's tracking
had them (splat.splat_only_task()), fitted with nothing left out as a rock's, and listed as a mesh of its own that only
the owner sees. Offline: the fit and the machines are stubbed."""
from __future__ import annotations

import contextlib
import json
import math
import os
import pathlib
import struct
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-splatonly-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import accounts  # noqa: E402
import server  # noqa: E402
import splat  # noqa: E402

server.init_db()
with server._db_lock, server.db() as con:
    server.links_mod.init(con)
server.EDIT_TOKEN = "s3cret"


def account(name: str, role: str) -> tuple[str, dict]:
    got = server.ACCOUNTS.join(server.ACCOUNTS.invite(role)["code"], name)
    server.ACCOUNTS.accept(got["user"]["id"], accounts.TERMS_VERSION)
    return got["user"]["id"], {"Authorization": f"Bearer {got['token']}"}


_, SAM = account("Sam", "user")
_, EDITOR = account("Ed", "editor")
OWNER = {"Authorization": "Bearer s3cret"}
NOBODY: dict = {}

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def req(path: str, headers: dict, body: dict | None = None):
    r = urllib.request.Request(B + path, headers={**headers, **({"Content-Type": "application/json"} if body is not None else {})},
                               data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r) as resp:
            got = resp.read()
            return resp.status, json.loads(got) if "json" in resp.headers["Content-Type"] else got
    except urllib.error.HTTPError as e:
        return e.code, None


# ---- only the owner may start one
for who in (SAM, EDITOR):
    assert req("/api/projects", who, {"name": "Garden", "splat": True})[0] == 403
    assert req("/api/projects", who, {"name": "A rock"})[0] == 201, "but any other capture"
status, made = req("/api/projects", OWNER, {"name": "Garden", "splat": True})
assert status == 201 and made["splat"] is True and not made["into_climb"], made
PID = made["id"]
assert server.q("SELECT kind FROM projects WHERE id=?", PID, one=True)["kind"] == server.SPLAT_KIND

# ---- its record: the turn on the spot (down tilted 2° about x in the tracking's world), the middle tapped at (3, 0.1, -2),
# and the walk round it, 6 frames in the first spell of tracking and 2 in another after it lost its place; then 2 more in
# the first after it blinked (its world kept), one too soon after it to be used
TILT = math.radians(2.0)
DOWN = [0.0, -math.cos(TILT), math.sin(TILT)]
MIDDLE = np.array([3.0, 0.1, -2.0])


def frame(name: str, kind: str, spell: str, at, look) -> dict:
    """A frame at `at` looking along `look` (horizontally), its pose as the apps record it: ar.q camera to world, the
    camera's axes as OpenCV's (+Z ahead, +Y down)."""
    yaw = math.atan2(look[0], look[2])     # camera to world: a turn about +Y from looking along +Z, and +Y down for the camera
    turn = [math.cos(yaw / 2), 0.0, math.sin(yaw / 2), 0.0]
    flip = [0.0, 0.0, 0.0, 1.0]     # half a turn about +Z: the camera's +Y down, +X still right of +Z
    q = [turn[0] * flip[0] - turn[2] * flip[2], turn[0] * flip[1] + turn[2] * flip[3], turn[0] * flip[2] + turn[2] * flip[0],
         turn[0] * flip[3] - turn[2] * flip[1]]
    return {"name": name, "kind": kind, "t": 1.0, "ar": {"s": spell, "p": list(map(float, at)), "q": q},
            "k": {"fx": 1000.0, "fy": 1000.0, "cx": 640.0, "cy": 360.0, "w": 1280, "h": 720}}


scenery = [frame("pano_c_01.jpg", "pano", "ab", MIDDLE + [0, 1.5, 0], [0, 0, 1])]
for k in range(6):
    a = k * math.pi / 3
    at = MIDDLE + [5 * math.sin(a), 1.5, 5 * math.cos(a)]
    scenery.append(frame(f"scn_c_{k:03}.jpg", "walk", "ab", at, [math.sin(a), 0, math.cos(a)]))
scenery += [frame(f"scn_c_{k:03}.jpg", "walk", "ab.2", [40.0 + k, 1.5, 0.0], [0, 0, 1]) for k in (6, 7)]
for k, after_s in ((8, 0.5), (9, 3.0)):
    a = k * 0.4
    scenery.append({**frame(f"scn_c_{k:03}.jpg", "walk", "ab", MIDDLE + [5 * math.sin(a), 1.5, 5 * math.cos(a)], [math.sin(a), 0, math.cos(a)]),
                    "blink": {"n": 1, "after_s": after_s}})
scenery[-1]["hand"] = True       # asked for by hand, with Take
BLINK = {"t": 30.0, "s": "ab", "lost_s": 0.07, "moved_m": 0.47, "turned_deg": 1.0}
record = {"v": 14, "mode": "splat", "shots": [], "scenery": scenery, "place": {"lat": 34.2, "lng": -118.1},
          "levels": [{"s": "ab", "down": DOWN, "tilt_deg": 2.0}], "splat": {"centre": MIDDLE.tolist(), "rock_m": 2.8, "ring_m": 7.0, "s": "ab"},
          "blinks": [BLINK]}
USED = [f for f in scenery if f["ar"]["s"] == "ab" and f["name"] != "scn_c_008.jpg"]
assert req(f"/api/projects/{PID}/capture", OWNER, record)[0] == 200
(server.PROJECTS / PID / "scenery").mkdir()
for f in scenery:
    (server.PROJECTS / PID / "scenery" / f["name"]).write_bytes(b"\xff\xd8 a frame")
# tracked points: the ground round the middle (level, 0.1 m below where it was tapped), in the first spell, and a few in
# the second far off
L = np.asarray(splat._levelling(DOWN))
level_mid = L @ MIDDLE
pts = [(*(L.T @ [level_mid[0] + x, level_mid[1] - 0.1, level_mid[2] + z]), 1) for x in np.linspace(-6, 6, 13) for z in np.linspace(-6, 6, 13)]
pts += [(40.0, 0.0, 3.0, 2)] * 5
(server.PROJECTS / PID / "capture-points.bin").write_bytes(b"BMP1" + struct.pack("<I", len(pts)) + b"".join(struct.pack("<fffH", *p) for p in pts))

# ---- where its frames are placed
task = splat.splat_only_task(server.PROJECTS / PID)
assert task["splat_only"] and task["box"] is None and task["spell"] == "ab" and task["placed"] == 8 and task["frames"] == 11, task["ties"]
assert task["ties"]["ab.2"]["status"] == "left out" and task["ties"]["ab"] == {"status": "tracked", "frames": 9, "settling": 1}, task["ties"]
assert {v["name"] for v in task["views"]} == {f["name"] for f in USED}, "not the frame taken 0.5 s after the blink"
assert task["blinks"] == {"settle_s": splat.BLINK_SETTLE_S, "left_out": 1, "at": [BLINK]}, task["blinks"]
assert [v["name"] for v in task["views"] if v.get("hand")] == ["scn_c_009.jpg"], "the one taken by hand says so, so that the fit never holds it back"
assert {v["name"]: v["stretch"] for v in task["views"] if v["stretch"]} == {"scn_c_009.jpg": 1}, "the one after the blink: a stretch of its own to be placed by"
assert abs(task["level"]["tilt_deg"] - 2.0) < 1e-3, task["level"]
assert np.allclose(L @ DOWN, [0, -1, 0]) and np.allclose(L @ L.T, np.eye(3))
for v in task["views"]:
    vm = np.asarray(v["viewmat"])
    centre = -vm[:3, :3].T @ vm[:3, 3]
    f = next(x for x in scenery if x["name"] == v["name"])
    want = L @ np.asarray(f["ar"]["p"]) - (L @ MIDDLE) * [1, 0, 1]
    assert np.allclose(centre[[0, 2]], want[[0, 2]], atol=1e-6), (centre, want)
    assert np.allclose(vm[:3, :3] @ vm[:3, :3].T, np.eye(3)) and abs(np.linalg.det(vm[:3, :3]) - 1) < 1e-9
    # 5 m out from the middle, now at x = z = 0, about 1.5 m above the ground, now about y = 0 (the walk tilts 2° once
    # levelled), looking out level, its +Y down
    if v["kind"] == "walk":
        assert abs(math.hypot(centre[0], centre[2]) - 5) < 0.1 and abs(centre[1] - 1.5) < 0.5, centre
        ahead, down = vm[2, :3], vm[1, :3]
        assert ahead @ (np.array([centre[0], 0, centre[2]]) / math.hypot(centre[0], centre[2])) > 0.99 and abs(ahead[1]) < 0.04 and down[1] < -0.99, (v["name"], centre, ahead, down)
ground = [p[1] for p in task["points"]]
assert len(task["points"]) == 169 and np.allclose(ground, 0, atol=1e-5), "the ground at y = 0"
assert task["subject"] == {"rock_m": 2.8, "ring_m": 7.0, "tapped": True, "box": [[-2.8, 0.0, -2.8], [2.8, 2.8, 2.8]]}, task["subject"]
# the spell fitted is the one with the most frames that aren't too soon after a blink: here the second, 2 to the first's 1
other = tmp / "other"
(other / "scenery").mkdir(parents=True)
rec2 = {"mode": "splat", "scenery": [{**frame(f"x{k}.jpg", "walk", "x", [5.0, 1.5, k], [1, 0, 0]), **({"blink": {"n": 1, "after_s": 1.0}} if k else {})}
                                     for k in range(3)] + [frame(f"y{k}.jpg", "walk", "x.2", [5.0, 1.5, k], [1, 0, 0]) for k in range(2)]}
(other / "capture.json").write_text(json.dumps(rec2))
for f in rec2["scenery"]:
    (other / "scenery" / f["name"]).write_bytes(b"\xff\xd8 a frame")
t2 = splat.splat_only_task(other)
assert t2["spell"] == "x.2" and t2["placed"] == 2 and t2["blinks"] == {"settle_s": 2.0, "left_out": 0, "at": []}, (t2["spell"], t2["ties"])
assert t2["ties"]["x"] == {"status": "left out", "frames": 3, "why": t2["ties"]["x"]["why"]}

# ---- fitted once its frames have all come: at once, ahead of the scenery queue, as nothing is meshed first
server.queue_scenery("p0000000000b")
got, code = server.scenery_done(PID)
assert code == 200 and got["queued"], got
first = server._sceneries.get()
assert first[0] == 0 and first[2] == PID, first
server._sceneries.get()
assert req(f"/api/capture/status?ids={PID}", OWNER)[1][PID]["status"] == "queued"
asked = {}


@contextlib.contextmanager
def priority(p):
    asked["prio"] = p
    yield


server.pullwork.priority = priority
back = tmp / "back"
RECORD_MORE: dict = {}
PLACED_AT = [None]      # when the placing the mesh keeps was made


def machine(kind, files, args, label, log, **kw):
    # (a file the machines' script wouldn't let a job hold would die at once on every one of them: the board refuses it)
    assert all(name.split("/")[0] in server.pullwork.JOB_HOLDS for name in files), sorted(n for n in files if not n.startswith("scenery/"))
    assert kw["version"] == (server.SCENERY_KEPT_VERSION if splat.PLACING_SENT in files else server.SCENERY_VERSION), kw["version"]
    asked.update(kind=kind, files=sorted(files), label=label, box=args["box"])
    (back / "out").mkdir(parents=True, exist_ok=True)
    (back / "out" / splat.FILE).write_bytes(b"\0" * 320)
    more = dict(RECORD_MORE)
    if "at" in (more.get("placed") or {}):       # as fit_walk() does: placed again only where no placing came with the job
        given_placing = files.get(splat.PLACING_SENT)
        more["placed"] = {**more["placed"], "reused": given_placing is not None, **({"at": PLACED_AT[0]} if given_placing else {})}
        if given_placing is None:
            PLACED_AT[0] = more["placed"]["at"]
            (back / "out" / splat.PLACING_FILE).write_bytes(f"placed at {PLACED_AT[0]}".encode())
        else:
            asked["placing"] = (given_placing, pathlib.Path(given_placing).read_bytes())
    (back / "out" / splat.RECORD).write_text(json.dumps({"sources": "capture", "fit_version": splat.FIT_VERSION, "walk_version": splat.WALK_VERSION, "splat_only": True,
                                                          "subject": args["subject"], "quality": {"psnr": 12.0}, **more}))
    if RECORD_MORE:      # as fit_walk() leaves it: where its frames were, too; and something no fit makes, which stays behind
        (back / "out" / splat.CAMERAS_FILE).write_text(json.dumps({"size": [900, 1600], "K": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "frames": []}))
        (back / "out" / "notes.txt").write_text("not a splat's")
    if RECORD_MORE.get("back"):     # and its backdrop
        (back / "out" / splat.BACK_FILE).write_bytes(b"RIFF....WEBP")
    return None, back


server.MACHINES.task = machine
assert server.run_scenery(PID) is False
server._scenery_busy.clear()       # as the worker's thread does once it's done
assert asked == {"prio": server.pullwork.PRIO_OWNER, "kind": "splat", "files": sorted(f"scenery/{f['name']}" for f in USED),
                 "label": PID, "box": None}, asked
assert "1 frame taken within 2 s of its tracking blinking left out (1 blink)" in (server.PROJECTS / PID / "job.log").read_text()
proj = server.q("SELECT status, mesh_id FROM projects WHERE id=?", PID, one=True)
MID = proj["mesh_id"]
assert proj["status"] == "done" and MID and json.loads((server.MESHES / MID / splat.RECORD).read_text())["splat_only"], proj
row = server.q("SELECT * FROM meshes WHERE id=?", MID, one=True)
assert row["source"] == f"splat:{PID}" and row["filename"] == splat.FILE and row["name"] == "Garden" and row["lat"] == 34.2, row
status = req(f"/api/capture/status?ids={PID}", OWNER)[1][PID]
assert status["splat"] and status["status"] == "done" and status["mesh"] == MID, status
assert "FAILED" not in (server.PROJECTS / PID / "job.log").read_text()

# ---- the owner's alone: in their list, tagged so, its splat shown whatever its score; nowhere for anyone else. Its files
# go with their key (its row's, as the viewer's splat loader sends no token) or to the owner: not by its id alone
for who, headers in {"nobody": NOBODY, "sam": SAM, "editor": EDITOR, "owner": OWNER}.items():
    with server._mesh_list_lock:
        server._mesh_lists_kept.clear()
    listed = {m["id"]: m for m in req("/api/meshes", headers)[1]}
    assert (MID in listed) == (who == "owner"), who
    assert MID not in {m["id"] for m in req("/api/capture/meshes", headers)[1]}, (who, "nothing for the apps to add to")
    assert req(f"/meshes/{MID}/{splat.FILE}", headers)[0] == (200 if who == "owner" else 404), (who, "its splat, by its id alone")
    assert req(f"/meshes/{MID}/{splat.FILE}?k={'0' * 24}", headers)[0] == (200 if who == "owner" else 404), (who, "nor by a key that isn't its own")
    geo = {f["properties"]["id"] for f in req("/api/geojson", headers)[1]["features"]}
    assert (MID in geo) == (who == "owner"), (who, "the map")
m = listed[MID]
assert m["splat_only"]["key"] == server.splat_key(MID, None) and "by_link" not in m
assert req(f"/meshes/{MID}/{splat.FILE}?k={m['splat_only']['key']}&v={m['v']}", NOBODY)[0] == 200, "as the owner's page fetches it"
assert m["kept_to"] == "owner" and m["splat"] is True and m["splat_only"]["box"] == task["subject"]["box"] and m["splat_only"]["psnr"] == 12.0, m
assert m["splat_only"]["facing"] is False and m["splat_only"]["far"] is False and m["splat_only"]["view"] is None, "one fitted where the tracking had its frames: no sides, no view of its own"
assert m["splat_only"]["walk"] is False and not (server.MESHES / MID / splat.CAMERAS_FILE).exists()
assert not m["old"] and m["pack"] is None and m["thumb"] is None and m["texture"] == "full", m
assert MID not in {x["id"] for x in server.labels_view()["meshes"]}

# ---- fitted again as asked for on the admin page, its smeared frames counting otherwise: into the same splat, ahead of all
got = server.admin_scenery_fit({"mesh": MID, "blur": {"coarse": True}})
assert MID in got["result"] and server.scenery_asked(PID) == (MID, server.PRIO_NEXT), got
server._sceneries.get()
given, plain = {}, machine


def again(kind, files, args, label, log, **kw):
    given.update(args)
    return plain(kind, files, args, label, log, **kw)


server.MACHINES.task = again
asked.clear()
# only what was said goes with it: the rest is as a walk's own fit has it (splat.WALK_BLUR), not as one behind a mesh does
assert server.run_scenery(PID) is False and asked["prio"] == server.PRIO_NEXT and given["blur"] == {"coarse": True}, (asked, given.get("blur"))
assert server.q("SELECT mesh_id FROM projects WHERE id=?", PID, one=True)["mesh_id"] == MID
assert [r["mesh"] for r in server.splat_fits()] == [MID, MID] and server.splat_fits()[0]["psnr"] == 12.0
# the fit it took the place of is kept beside it (one made again may come out worse), and isn't served
aside = server.MESHES / MID / server.SPLAT_SET_ASIDE
kept = sorted(aside.iterdir())
assert len(kept) == 1 and sorted(f.name for f in kept[0].iterdir()) == sorted([splat.FILE, splat.RECORD]), kept
assert f"the fit before it is kept {server.SPLAT_REPLACED_DAYS} days, in its folder's {server.SPLAT_SET_ASIDE}/{kept[0].name}" in (server.PROJECTS / PID / "job.log").read_text()
assert req(f"/meshes/{MID}/{server.SPLAT_SET_ASIDE}/{kept[0].name}/{splat.FILE}", OWNER)[0] == 404
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink()        # as the worker's thread does

# ---- fitted from its frames as their own features place them (splat.fit_walk()): the list says where a visitor's view of
# it starts, that its blobs say which side they were seen from, which are of its outskirts, that it has a backdrop, and
# what it glimpsed beyond its room, in pieces
PIECES = [{"n": 1, "blobs": 900, "share": 0.04, "middle": [3.2, 1.5, 0.8], "box": [[2.4, 0.3, 0.4], [5.9, 2.4, 4.1]], "eye": [0.6, 2.0, 2.8]},
          {"n": 2, "blobs": 80, "share": 0.006, "middle": [-4.0, 2.1, 1.0], "box": [[-5.0, 0.8, -0.1], [-3.5, 2.5, 2.0]], "eye": [-2.6, 2.2, -1.2]}]
RECORD_MORE.update(facing={"one_sided": 7, "far": 2}, view={"eye": [1.0, 1.5, -2.0], "target": [0.0, 1.0, 0.5], "frame": "scn_c_003.jpg"}, placed={"placed": 8},
                   pieces=PIECES, back={"eyes": 12, "size": [256, 128], "blur_deg": 9.0})
server.queue_scenery(PID, MID, server.PRIO_NEXT)
server._sceneries.get()
assert server.run_scenery(PID) is False
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink()
with server._mesh_list_lock:
    server._mesh_lists_kept.clear()
m = {x["id"]: x for x in req("/api/meshes", OWNER)[1]}[MID]
assert m["splat_only"]["facing"] is True and m["splat_only"]["view"] == {"eye": [1.0, 1.5, -2.0], "target": [0.0, 1.0, 0.5]}, m["splat_only"]
assert m["splat_only"]["far"] is True
assert m["splat_only"]["walk"] is True and (server.MESHES / MID / splat.CAMERAS_FILE).is_file() and not (server.MESHES / MID / "notes.txt").exists()
assert m["splat_only"]["back"] is True and m["splat_only"]["pieces"] == [{**p, "hidden": False} for p in PIECES], m["splat_only"]
# where its frames were, and its backdrop: its owner's alone, as the rest of what's kept with it (with its key, as its splat)
for name in (splat.CAMERAS_FILE, splat.BACK_FILE):
    assert req(f"/meshes/{MID}/{name}", OWNER)[0] == 200 and req(f"/meshes/{MID}/{name}", NOBODY)[0] == 404, name
    assert req(f"/meshes/{MID}/{name}?k={m['splat_only']['key']}", NOBODY)[0] == 200, name
# another fit, another kept, each as it was (the first two knew nothing of sides, and had no frames' places); for a month
# from when it was replaced, and only while there's a fit in its place
kept = sorted(aside.iterdir())
assert len(kept) == 2 and not any("facing" in json.loads((k / splat.RECORD).read_text()) or (k / splat.CAMERAS_FILE).exists() for k in kept), kept
assert "facing" in json.loads((server.MESHES / MID / splat.RECORD).read_text())
assert server.splat_set_aside(tmp / "nowhere") is None and server.splat_set_aside(aside) is None
last = server.splat_set_aside(server.MESHES / MID, now=time.time() + (server.SPLAT_REPLACED_DAYS + 1) * 86400)
assert [k.name for k in aside.iterdir()] == [last] and (aside / last / splat.CAMERAS_FILE).is_file(), list(aside.iterdir())
assert (aside / last / splat.BACK_FILE).is_file(), "its backdrop is of the fit, and kept with it"
assert json.loads((aside / last / splat.RECORD).read_text()) == json.loads((server.MESHES / MID / splat.RECORD).read_text())
assert splat.quality(tmp / "nowhere") == {"psnr": None, "rock": None, "subject": None, "facing": False, "far": False, "view": None, "pieces": [], "back": False}
(tmp / "odd").mkdir()
(tmp / "odd" / splat.RECORD).write_text(json.dumps({"view": {"eye": [1, 2], "target": "x"}, "facing": {"one_sided": 0}}))
assert splat.quality(tmp / "odd")["view"] is None and splat.quality(tmp / "odd")["facing"] is False

# ---- where its frames were placed is kept with it (splat.PLACING_FILE), and goes with the next fit of them, which isn't
# to place them again: fits of the same places are scored alike. Unless that's asked for. It's served to nobody
RECORD_MORE["placed"] = {"placed": 8, "at": 1798000000.5}
EACH = {f"scn_c_{k:03d}.jpg": 20 + 0.25 * k for k in range(12)}       # how it drew each frame held back
RECORD_MORE["quality"] = {"psnr": 21.38, "mean": 21.38, "held": 12, "each": EACH}
log_before = len((server.PROJECTS / PID / "job.log").read_text())


def fit(**body):
    """Asked for on the admin page and done; what was said of the asking."""
    asked.clear()
    said = server.admin_scenery_fit({"mesh": MID, **body})["result"]
    server._sceneries.get()
    assert server.run_scenery(PID) is False
    return said


assert "placed again" not in fit()
placing = server.MESHES / MID / splat.PLACING_FILE
assert splat.PLACING_SENT not in asked["files"] and "placing" not in asked, "none kept yet: placed for this fit"
assert placing.read_bytes() == b"placed at 1798000000.5" and server.splat_fits()[0]["placing"] == {"at": 1798000000.5, "reused": False}
assert "its frames placed for it" in (server.PROJECTS / PID / "job.log").read_text()[log_before:]
assert server.splat_fits()[0]["mean"] == 21.38 and "each" not in server.splat_fits()[0] and "vs" not in server.splat_fits()[0], "the fit before it said nothing of each frame"
assert not server.scenery_place(PID)
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink()
RECORD_MORE["placed"] = {"placed": 8, "at": 1798000999.0}       # what a placing made now would say: it isn't
RECORD_MORE["quality"] = {"psnr": 21.6, "mean": 21.58, "held": 12, "each": {k: x + (0.1 if n % 2 else 0.3) for n, (k, x) in enumerate(EACH.items())}}
log_before = len((server.PROJECTS / PID / "job.log").read_text())
assert "placed again" not in fit(blur={"least": 1.0})
assert splat.PLACING_SENT in asked["files"] and asked["placing"] == (placing, b"placed at 1798000000.5"), asked
assert splat.PLACING_FILE not in asked["files"], "by its name alone the machines refuse the job: it goes under kept/"
assert placing.read_bytes() == b"placed at 1798000000.5", "as it was: nothing came back in its place"
assert server.splat_fits()[0]["placing"] == {"at": 1798000000.5, "reused": True} and server.splat_fits()[0]["asked"] == {"least": 1.0}
# scored by the same frames as the fit before, of the same places: how much better it drew them, frame for frame
assert server.splat_fits()[0]["vs"] == {"mean": 0.2, "se": 0.03, "frames": 12, "same_places": True}, server.splat_fits()[0]
assert "its frames where the fit before had them" in (server.PROJECTS / PID / "job.log").read_text()[log_before:]
assert json.loads((server.MESHES / MID / splat.RECORD).read_text())["placed"] == {"placed": 8, "at": 1798000000.5, "reused": True}
assert server.fits_apart({"each": EACH}, None) is None and server.fits_apart({"each": EACH}, {"psnr": 20.0}) is None
assert server.fits_apart({"each": EACH}, {"each": dict(list(EACH.items())[:9])}) is None, "too few frames in common to say"
assert server.fits_apart({"each": EACH}, {"each": {**EACH, "another.jpg": 3.0}}) == {"mean": 0.0, "se": 0.0, "frames": 12, "same_places": False}
# the fit set aside keeps the placing it was of
newest = max((d for d in aside.iterdir()), key=lambda d: d.stat().st_mtime)
assert (newest / splat.PLACING_FILE).read_bytes() == b"placed at 1798000000.5", sorted(f.name for f in newest.iterdir())
for who in (OWNER, EDITOR, NOBODY):
    assert req(f"/meshes/{MID}/{splat.PLACING_FILE}", who)[0] == 404
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink()
# asked to place them again: nothing goes with it, and what it makes is kept in the old one's place; over a restart too
said = server.admin_scenery_fit({"mesh": MID, "place": True})["result"]
assert "its frames placed again" in said and server.scenery_place(PID), said
server._sceneries.get()
server._scenery_busy.clear()
assert server.sceneries_left() == 1 and server._sceneries.get()[2] == PID and server.scenery_place(PID), "kept over the restart"
asked.clear()
assert server.run_scenery(PID) is False
assert splat.PLACING_SENT not in asked["files"] and "placing" not in asked, asked
assert placing.read_bytes() == b"placed at 1798000999.0" and server.splat_fits()[0]["placing"] == {"at": 1798000999.0, "reused": False}
assert server.splat_fits()[0]["vs"] == {"mean": 0.0, "se": 0.0, "frames": 12, "same_places": False}, "against the fit before still, but not of the same places"
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink()
assert not server.scenery_place(PID)
# and the next, not asked for (a start that finds it fitted under an older WALK_VERSION), is of those places
asked.clear()
server._scenery_busy.clear()
server.queue_scenery(PID)
server._sceneries_again.get()
assert server.run_scenery(PID) is False and asked["placing"] == (placing, b"placed at 1798000999.0"), asked
server._scenery_busy.clear()

# ---- its fit's steps, for its project's card: its frames placed (not where the fit before's placing goes with it), read
# and fitted, as the machine says them (remote_job.py's "@@progress"); how long each takes from splat.py's guess, until
# there are fits to tell from; its card and the apps told it's being fitted meanwhile, in words of its own; and each
# step's time kept by its frames, as the machine's that ran it: the last one's too, which ends once its job is gone
seen: dict = {}
real_running, real_jobs_now = server.MACHINES.running, server.MACHINES.jobs_now


def stepping(kind, files, args, label, log, **kw):
    tracker = kw["tracker"]
    server._scenery_now.add(PID)         # as the worker's thread has it while one is fitted
    seen["before"] = json.loads(server.q("SELECT progress FROM projects WHERE id=?", PID, one=True)["progress"])
    seen["waiting"] = next(p for p in req("/api/projects", OWNER)[1] if p["id"] == PID)
    job = {"id": "j1", "task": "splat", "label": PID, "state": "running", "machine": "hal-3", "created": time.time(), "taken": time.time(),
           "owner": 1, "lasting": True, "drop_at": None}
    server.MACHINES.running = lambda: [job]
    server.MACHINES.jobs_now = lambda: [{"id": "j1", "project": PID, "task": "splat", "state": "running", "machine": "hal-3", "machine_id": "m1", "prefer": None,
                                         "minutes": 2.0, "kept": False, "drop_at": None}]
    for line in ([] if splat.PLACING_SENT in files else ['@@progress splat_place 0.2000 "finding what each frame shows: frame 2/8"']) + [
            '@@progress splat_read 0.5000 "finding the people in its frames: frame 4/8"', '@@progress splat 0.2500 "step 60 of 240, 1000 blobs"']:
        assert server.compute.follow(line, tracker, log) is None
        time.sleep(0.06)
    seen["row"] = next(p for p in req("/api/projects", OWNER)[1] if p["id"] == PID)
    seen["detail"] = req(f"/api/projects/{PID}", OWNER)[1]
    seen["app"] = req(f"/api/capture/status?ids={PID}", OWNER)[1][PID]
    server.MACHINES.running, server.MACHINES.jobs_now = real_running, real_jobs_now      # its job is gone by the time its last step ends
    return machine(kind, files, args, label, log, **kw)


def steps_of(progress: dict) -> dict:
    return {st["key"]: st for st in progress["steps"]}


server.MACHINES.task = stepping
frames_fitted = len(asked["files"]) - 1       # the fit before's: its frames, and the placing that went with them
runs_before = server.q("SELECT COUNT(*) AS n FROM step_runs WHERE project_id=?", PID, one=True)["n"]
try:
    fit(place=True)         # placed again: all three steps
finally:
    server._scenery_now.clear()
    server._scenery_busy.clear()       # as the worker's thread does once it's done
    server.MACHINES.running, server.MACHINES.jobs_now = real_running, real_jobs_now
guess = splat.walk_guess(frames_fitted)
before = steps_of(seen["before"])
assert list(before) == ["splat_place", "splat_read", "splat"] and all(st["state"] == "pending" for st in before.values()), before
assert {k: st["typical"] for k, st in before.items()} == {k: float(v) for k, v in guess.items()} and seen["before"]["where"] == "machine", (before, guess)
assert all(st["units"] == frames_fitted for st in before.values()), "told by its frames, not its project's photos (it has none)"
assert seen["waiting"]["fitting"] == "running" and seen["row"]["fitting"] == "running" and seen["detail"]["fitting"] == "running"
assert seen["detail"]["frames"] == len(list((server.PROJECTS / PID / "scenery").glob("*.jpg"))) and not seen["detail"]["photos"]
assert seen["app"]["status"] == "running" and seen["app"]["mesh"] == MID, seen["app"]
assert seen["app"]["fit"]["step"] == "Fit its splat" and seen["app"]["fit"]["percent"] == round(100 * (5 + 1 + 0.25 * 9) / 15, 1), seen["app"]["fit"]
assert 0.7 * guess["splat"] < seen["app"]["fit"]["left_s"] <= guess["splat"], "its time left, for the apps: the step it's on, by splat.py's guess"
mid_fit = steps_of(seen["detail"]["progress"])
assert [st["state"] for st in mid_fit.values()] == ["done", "done", "running"], mid_fit
assert mid_fit["splat"]["frac"] == 0.25 and mid_fit["splat"]["detail"] == "step 60 of 240, 1000 blobs" and mid_fit["splat"]["typical"] == guess["splat"]
assert mid_fit["splat_place"]["seconds"] > 0 and mid_fit["splat"]["where"] == "machine" and "typical" not in mid_fit["splat_place"]
after = json.loads(server.q("SELECT progress FROM projects WHERE id=?", PID, one=True)["progress"])
assert after["overall"] == 100 and [st["state"] for st in after["steps"]] == ["done"] * 3, after
runs = server.q("SELECT step, kind, machine, units FROM step_runs WHERE project_id=? ORDER BY rowid", PID)[runs_before:]
assert sorted((r["step"], r["kind"], r["machine"], r["units"]) for r in runs) == sorted((k, "splat", "hal-3", frames_fitted) for k in before), [dict(r) for r in runs]
gone = next(p for p in req("/api/projects", OWNER)[1] if p["id"] == PID)
assert not gone.get("fitting") and "fitting" not in req(f"/api/projects/{PID}", OWNER)[1] and req(f"/api/capture/status?ids={PID}", OWNER)[1][PID]["status"] == "done"
assert "fit" not in req(f"/api/capture/status?ids={PID}", OWNER)[1][PID]
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink(missing_ok=True)
# one whose frames stay where the fit before had them: nothing is placed, and that step isn't counted among its steps
try:
    fit()
finally:
    server._scenery_now.clear()
    server._scenery_busy.clear()       # as the worker's thread does once it's done
    server.MACHINES.running, server.MACHINES.jobs_now = real_running, real_jobs_now
assert splat.PLACING_SENT in asked["files"]
assert [st["state"] for st in seen["before"]["steps"]] == ["skipped", "pending", "pending"] and "typical" not in seen["before"]["steps"][0], seen["before"]
assert "where the fit before had them" in seen["before"]["steps"][0]["detail"]
assert [st["state"] for st in seen["detail"]["progress"]["steps"]] == ["skipped", "done", "running"], seen["detail"]["progress"]
assert seen["detail"]["progress"]["overall"] == round(100 * (1 + 0.25 * 9) / 10, 1), "of the steps it runs"
after = json.loads(server.q("SELECT progress FROM projects WHERE id=?", PID, one=True)["progress"])
assert [st["state"] for st in after["steps"]] == ["skipped", "done", "done"] and after["overall"] == 100, after
assert len(server.q("SELECT 1 FROM step_runs WHERE project_id=?", PID)) == runs_before + 5, "no time kept for a step that wasn't run"
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink(missing_ok=True)
# waiting its turn (or for a machine with a GPU to be there): said so, with the splat it has still shown
server._scenery_busy.add(PID)
waits = next(p for p in req("/api/projects", OWNER)[1] if p["id"] == PID)
assert waits["fitting"] == "queued" and waits["status"] == "done" and req(f"/api/capture/status?ids={PID}", OWNER)[1][PID]["status"] == "queued"
server._scenery_busy.clear()
# a machine that fails at it: the step it was on failed, the rest not run; the splat it had stays, and its project done
def failing(kind, files, args, label, log, **kw):
    server.compute.follow('@@progress splat_read 0.5000 "finding the people in its frames: frame 4/8"', kw["tracker"], log)
    raise RuntimeError("CUDA out of memory")


server.MACHINES.task = failing
fit()
server._scenery_busy.clear()
after = json.loads(server.q("SELECT progress FROM projects WHERE id=?", PID, one=True)["progress"])
assert [st["state"] for st in after["steps"]] == ["skipped", "failed", "skipped"], after
assert server.q("SELECT status FROM projects WHERE id=?", PID, one=True)["status"] == "done" and "CUDA out of memory" in (server.PROJECTS / PID / "job.log").read_text()
(server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink(missing_ok=True)
# what its card's tag and the machines' log call its job: the fit of a splat, not of a mesh's scenery
assert seen["row"]["work"] == [{"task": "splat", "what": server.SPLAT_ONLY_JOB, "state": "running", "machine": "hal-3", "minutes": 2.0}], seen["row"]["work"]
assert server.describe_job("splat", PID)["what"] == "fitting the splat of Garden" and server.describe_job("splat", f"scenery: {MID}")["what"].startswith(server.JOB_KINDS["splat"])
server.MACHINES.task = again

# ---- a restart: fitted as fit_walk() fits now, so not again; one fitted under an older WALK_VERSION, or by a machine
# whose image knew nothing of it, again; never for FIT_VERSION, which is of the fits behind meshes
server._scenery_busy.clear()
assert server.sceneries_left() == 0
rec = json.loads((server.MESHES / MID / splat.RECORD).read_text())
(server.MESHES / MID / splat.RECORD).write_text(json.dumps({**rec, "fit_version": splat.FIT_VERSION - 1}))
assert server.sceneries_left() == 0
(server.MESHES / MID / splat.RECORD).write_text(json.dumps({**rec, "walk_version": splat.WALK_VERSION - 1}))
assert server.sceneries_left() == 1 and server._sceneries_again.get()[2] == PID
server._scenery_busy.clear()
(server.MESHES / MID / splat.RECORD).write_text(json.dumps({k: v for k, v in rec.items() if k != "walk_version"}))
assert server.sceneries_left() == 1 and server._sceneries_again.get()[2] == PID
(server.MESHES / MID / splat.RECORD).write_text(json.dumps(rec))
server._scenery_busy.clear()

# ---- shared by its link, as only the site's owner may say: anyone given the link then gets its row (not where it was
# captured, nor its project), its splat and its walk by their key, and its page and embed name it. It stays out of
# everyone's lists and map, and its frames, record and project stay the owner's. Stopped, the key given out is dead
def owners() -> dict:
    with server._mesh_list_lock:
        server._mesh_lists_kept.clear()
    return {x["id"]: x for x in req("/api/meshes", OWNER)[1]}[MID]


def headers_of(path: str) -> dict:
    with urllib.request.urlopen(B + path) as resp:
        return dict(resp.headers)


def kept_closed(key: str) -> None:
    """What sharing never opens to anyone else: its record, its frames' placing, its frames, its project, its photos' list."""
    frame = next(f.name for f in (server.PROJECTS / PID / "scenery").iterdir() if f.suffix == ".jpg")
    for path in (f"/meshes/{MID}/{splat.RECORD}?k={key}", f"/meshes/{MID}/{splat.PLACING_FILE}?k={key}", f"/meshes/{MID}/heading.json?k={key}",
                 f"/photos/{PID}/{frame}", f"/api/projects/{PID}", f"/api/projects/{PID}/export", f"/api/meshes/{MID}/photos", f"/api/meshes/{MID}/versions",
                 f"/meshes/{MID}/{server.SPLAT_SET_ASIDE}/{next(aside.iterdir()).name}/{splat.FILE}?k={key}"):
        for who in (NOBODY, SAM):
            assert req(path, who)[0] in (401, 403, 404), (path, req(path, who)[0])
    for who in (NOBODY, SAM, EDITOR):
        with server._mesh_list_lock:
            server._mesh_lists_kept.clear()
        assert MID not in {x["id"] for x in req("/api/meshes", who)[1]} and MID not in {f["properties"]["id"] for f in req("/api/geojson", who)[1]["features"]}
        assert MID not in json.dumps(req("/api/climbs?meshes=1", who)[1])


k0 = owners()["splat_only"]["key"]
assert k0 == server.splat_key(MID, None) and server.by_link_meshes() == {} and server.by_link_row(MID) is None
assert req(f"/api/links/m/{MID}", NOBODY) == (200, {"id": MID, "rows": None}), "kept from them: the page waits for a list that hasn't it"
assert "<title>A mesh" in req(f"/m/{MID}", NOBODY)[1].decode() and "Garden" not in req(f"/m/{MID}", NOBODY)[1].decode()
kept_closed(k0)
assert req(f"/api/meshes/{MID}/tokens", NOBODY)[0] == 404 and req(f"/api/meshes/{MID}/tokens", OWNER)[0] == 200
for who in (NOBODY, SAM, EDITOR):
    assert req(f"/api/meshes/{MID}/by-link", who, {"on": True})[0] in (401, 403), "the owner's alone to say"
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": "yes"})[0] == 400 and req("/api/meshes/abcdef012345/by-link", OWNER, {"on": True})[0] == 400
assert server.by_link_meshes() == {}
log_before = len((server.PROJECTS / PID / "job.log").read_text())
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": True}) == (200, {"by_link": True})
mark = server.by_link_meshes()[MID]
assert "shared by its link" in (server.PROJECTS / PID / "job.log").read_text()[log_before:]
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": True}) == (200, {"by_link": True}) and server.by_link_meshes()[MID] == mark, "said twice: as it was"
for who in (NOBODY, SAM, EDITOR):
    got = req(f"/api/links/m/{MID}", who)[1]
    assert got["id"] == MID and len(got["rows"]) == 1, (who, got)
row = got["rows"][0]
assert row["id"] == MID and row["name"] == "Garden" and row["by_link"] is True and row["splat"] is True and row["filename"] == splat.FILE, row
assert row["lat"] is None and row["lng"] is None and row["source"] == "splat:" and PID not in json.dumps(row) and "34.2" not in json.dumps(row), row
assert "kept_to" not in row and row["climbs"] == [] and row["uploads"] == [] and row["splat_only"]["walk"] is True and row["splat_only"]["view"], row
k1 = row["splat_only"]["key"]
mine = owners()
assert k1 == server.splat_key(MID, mark) != k0 and mine["splat_only"]["key"] == k1, "the owner's page fetches by the same"
assert mine["by_link"] is True and mine["kept_to"] == "owner" and mine["lat"] == 34.2 and mine["source"] == f"splat:{PID}", mine
for name in (splat.FILE, splat.CAMERAS_FILE):
    assert req(f"/meshes/{MID}/{name}?k={k1}&v={row['v']}", NOBODY)[0] == 200, name
    assert req(f"/meshes/{MID}/{name}?k={k0}", NOBODY)[0] == 404 and req(f"/meshes/{MID}/{name}", NOBODY)[0] == 404, (name, "not by the key from before, nor none")
    assert "private" in headers_of(f"/meshes/{MID}/{name}?k={k1}&v={row['v']}")["Cache-Control"], "kept by their browser alone"
    assert "private" in headers_of(f"/meshes/{MID}/{name}?k={k1}")["Cache-Control"]
kept_closed(k1)
assert req(f"/api/meshes/{MID}/tokens", NOBODY) == (200, {"v": row["v"], "tv": None}), "for its viewer to see that it was fitted again"
page, embed = req(f"/m/{MID}", NOBODY)[1].decode(), req(f"/embed/m/{MID}", NOBODY)[1].decode()
assert "<title>Garden" in page and 'name="robots" content="noindex"' in page and 'rel="canonical"' not in page and "og:image" not in page, page[:900]
assert 'aria-label="View Garden in 3D"' in embed and f'href="/m/{MID}"' in embed and 'name="robots" content="noindex"' in embed
assert "34.2" not in page + embed and PID not in page + embed
# fitted again: still shared, by the same key (its files' version is what changes)
assert server.by_link_row(MID) == server.by_link_row(MID)
# stopped: nothing for anyone else again, the key given out dead, and the owner's as it was before
log_before = len((server.PROJECTS / PID / "job.log").read_text())
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": False}) == (200, {"by_link": False}) and server.by_link_meshes() == {}
assert "no longer shared by its link" in (server.PROJECTS / PID / "job.log").read_text()[log_before:]
assert req(f"/api/links/m/{MID}", NOBODY) == (200, {"id": MID, "rows": None}) and server.by_link_row(MID) is None
for name in (splat.FILE, splat.CAMERAS_FILE):
    assert req(f"/meshes/{MID}/{name}?k={k1}", NOBODY)[0] == 404 and req(f"/meshes/{MID}/{name}?k={k1}", OWNER)[0] == 200, name
assert "<title>A mesh" in req(f"/m/{MID}", NOBODY)[1].decode() and "Garden" not in req(f"/embed/m/{MID}", NOBODY)[1].decode()
assert req(f"/api/meshes/{MID}/tokens", NOBODY)[0] == 404
mine = owners()
assert "by_link" not in mine and mine["splat_only"]["key"] == k0
kept_closed(k1)
# shared again: by another key, so that what was given out before stays dead
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": True})[0] == 200
k2 = req(f"/api/links/m/{MID}", NOBODY)[1]["rows"][0]["splat_only"]["key"]
assert k2 not in (k0, k1) and req(f"/meshes/{MID}/{splat.FILE}?k={k2}", NOBODY)[0] == 200 and req(f"/meshes/{MID}/{splat.FILE}?k={k1}", NOBODY)[0] == 404
# its capture deleted by its account, or its splat hidden: not shared
server.q("UPDATE projects SET deleted_at=? WHERE id=?", time.time(), PID, write=True)
assert server.by_link_meshes() == {} and req(f"/api/links/m/{MID}", NOBODY)[1]["rows"] is None and req(f"/meshes/{MID}/{splat.FILE}?k={k2}", NOBODY)[0] == 404
server.q("UPDATE projects SET deleted_at=NULL WHERE id=?", PID, write=True)
assert req(f"/api/links/m/{MID}", NOBODY)[1]["rows"] and req(f"/meshes/{MID}/{splat.FILE}?k={k2}", NOBODY)[0] == 200
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": False})[0] == 200

# ---- what it glimpsed beyond its room, piece by piece: hidden or shown as only the site's owner says, for everyone who's
# shown it (those given its link too); kept by where each piece is, as a fit made again numbers them afresh
shown = lambda: [(p["n"], p["hidden"]) for p in owners()["splat_only"]["pieces"]]  # noqa: E731
assert shown() == [(1, False), (2, False)] and not (server.MESHES / MID / server.PIECES_HIDDEN_FILE).exists()
for who in (NOBODY, SAM, EDITOR):
    assert req(f"/api/meshes/{MID}/pieces", who, {"n": 2, "hidden": True})[0] in (401, 403), "the owner's alone to say"
for body in ({"n": "2", "hidden": True}, {"n": 2, "hidden": "yes"}, {"n": True, "hidden": True}, {"n": 3, "hidden": True}, {"hidden": True}):
    assert req(f"/api/meshes/{MID}/pieces", OWNER, body)[0] == 400, body
assert req("/api/meshes/abcdef012345/pieces", OWNER, {"n": 1, "hidden": True})[0] == 400 and shown() == [(1, False), (2, False)]
log_before = len((server.PROJECTS / PID / "job.log").read_text())
code, got = req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 2, "hidden": True})
assert code == 200 and [(p["n"], p["hidden"]) for p in got["pieces"]] == [(1, False), (2, True)] and shown() == [(1, False), (2, True)], got
assert "piece 2 of what it glimpsed beyond its room hidden by its owner" in (server.PROJECTS / PID / "job.log").read_text()[log_before:]
assert json.loads((server.MESHES / MID / server.PIECES_HIDDEN_FILE).read_text()) == [PIECES[1]["middle"]]
assert req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 2, "hidden": True})[0] == 200 and len(json.loads((server.MESHES / MID / server.PIECES_HIDDEN_FILE).read_text())) == 1, "said twice: as it was"
assert req(f"/meshes/{MID}/{server.PIECES_HIDDEN_FILE}?k={owners()['splat_only']['key']}", NOBODY)[0] == 404, "the choice itself isn't a file of its viewer's"
# to those given its link: the same, and no more of it than before
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": True})[0] == 200
row = req(f"/api/links/m/{MID}", NOBODY)[1]["rows"][0]
assert [(p["n"], p["hidden"]) for p in row["splat_only"]["pieces"]] == [(1, False), (2, True)] and row["splat_only"]["back"] is True, row["splat_only"]
assert req(f"/meshes/{MID}/{splat.BACK_FILE}?k={row['splat_only']['key']}", NOBODY)[0] == 200 and req(f"/api/meshes/{MID}/pieces", NOBODY, {"n": 2, "hidden": False})[0] in (401, 403)
assert req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 1, "hidden": True})[0] == 200
assert [(p["n"], p["hidden"]) for p in req(f"/api/links/m/{MID}", NOBODY)[1]["rows"][0]["splat_only"]["pieces"]] == [(1, True), (2, True)], "at once, for them too"
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": False})[0] == 200
assert req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 1, "hidden": False})[0] == 200 and shown() == [(1, False), (2, True)]
# fitted again: its pieces numbered the other way round and a little elsewhere; the one hidden still is
rec = json.loads((server.MESHES / MID / splat.RECORD).read_text())
moved = [{**PIECES[1], "n": 1, "middle": [-3.7, 2.2, 1.3]}, {**PIECES[0], "n": 2, "middle": [3.5, 1.4, 0.6]}]


def refitted(record: dict) -> None:
    """Its record as another fit leaves it: moved into its folder, as a fit's files are (which is how its row is seen to be old)."""
    (tmp / "record.json").write_text(json.dumps(record))
    (tmp / "record.json").replace(server.MESHES / MID / splat.RECORD)


refitted({**rec, "pieces": moved})
assert shown() == [(1, True), (2, False)], "by where it is, not by its number"
assert req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 2, "hidden": True})[0] == 200 and shown() == [(1, True), (2, True)]
assert req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 1, "hidden": False})[0] == 200 and shown() == [(1, False), (2, True)]
assert json.loads((server.MESHES / MID / server.PIECES_HIDDEN_FILE).read_text()) == [[3.5, 1.4, 0.6]], "the one shown again forgotten, as it was known before too"
# one that a fit hasn't: nothing of that fit hidden for it, and hidden again in a fit that has it again
refitted({**rec, "pieces": moved[:1]})
assert shown() == [(1, False)]
refitted({**rec, "pieces": []})
assert shown() == [] and req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 1, "hidden": True})[0] == 400
refitted({**rec, "pieces": PIECES})
assert shown() == [(1, True), (2, False)]
assert req(f"/api/meshes/{MID}/pieces", OWNER, {"n": 1, "hidden": False})[0] == 200 and shown() == [(1, False), (2, False)]
refitted(rec)

# ---- what its owner rubs out of it by hand, spot by spot: balls in its own metres, all of them said at once, as only
# the site's owner says, for everyone who's shown it (those given its link too); no file of its viewer's
erased = lambda: owners()["splat_only"]["erased"]  # noqa: E731
assert erased() == [] and not (server.MESHES / MID / server.ERASED_FILE).exists()
SPOTS = [[0.5, 2.4, -1.25, 0.2], [1.0, 0.0, 0.0, 0.05]]
for who in (NOBODY, SAM, EDITOR):
    assert req(f"/api/meshes/{MID}/erased", who, {"spots": SPOTS})[0] in (401, 403), "the owner's alone to say"
for body in ({}, {"spots": "all"}, {"spots": [[0, 0, 0]]}, {"spots": [[0, 0, 0, 0.001]]}, {"spots": [[0, 0, 0, 9]]}, {"spots": [[0, 0, "0", 0.2]]},
             {"spots": [[0, True, 0, 0.2]]}, {"spots": [[0, 0, 1e9, 0.2]]}, {"spots": [[float("nan"), 0, 0, 0.2]]}, {"spots": [[0, 0, 0, float("inf")]]},
             {"spots": [SPOTS[0], None]}, {"spots": [[0, 0, 0, 0.2]] * (server.ERASED_MOST + 1)}):
    assert req(f"/api/meshes/{MID}/erased", OWNER, body)[0] == 400, str(body)[:80]
assert req("/api/meshes/abcdef012345/erased", OWNER, {"spots": SPOTS})[0] == 400 and erased() == []
assert not (server.MESHES / MID / server.ERASED_FILE).exists(), "nothing kept of what was refused"
code, got = req(f"/api/meshes/{MID}/erased", OWNER, {"spots": [[0.50004, 2.4, -1.25, 0.2], [1, 0, 0, 0.05]]})
assert code == 200 and got["erased"] == SPOTS and erased() == SPOTS, got
assert "2 spots of it rubbed out by its owner, for 0 before" in (server.PROJECTS / PID / "job.log").read_text()
assert req(f"/meshes/{MID}/{server.ERASED_FILE}?k={owners()['splat_only']['key']}", NOBODY)[0] == 404, "the spots themselves aren't a file of its viewer's"
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": True})[0] == 200
assert req(f"/api/links/m/{MID}", NOBODY)[1]["rows"][0]["splat_only"]["erased"] == SPOTS, "left out for those given its link too"
assert req(f"/api/meshes/{MID}/erased", NOBODY, {"spots": []})[0] in (401, 403)
assert req(f"/api/meshes/{MID}/erased", OWNER, {"spots": SPOTS[:1]})[0] == 200
assert req(f"/api/links/m/{MID}", NOBODY)[1]["rows"][0]["splat_only"]["erased"] == SPOTS[:1], "at once, for them too"
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": False})[0] == 200
# all of it shown again; and a file that isn't as it should be: what of it is
assert req(f"/api/meshes/{MID}/erased", OWNER, {"spots": []})[0] == 200 and erased() == [] and json.loads((server.MESHES / MID / server.ERASED_FILE).read_text()) == []
(server.MESHES / MID / server.ERASED_FILE).write_text(json.dumps([SPOTS[0], "junk", [0, 0, 0, 99], SPOTS[1]] + [[0, 0, 0, 1]] * 300))
assert server.erased_of(MID)[:2] == SPOTS and len(server.erased_of(MID)) == server.ERASED_MOST
(server.MESHES / MID / server.ERASED_FILE).write_text("{")
assert server.erased_of(MID) == []
assert req(f"/api/meshes/{MID}/erased", OWNER, {"spots": SPOTS})[0] == 200 and erased() == SPOTS

# ---- what its log says of who sees a fit: the owner alone, or anyone given its link while it's shared
for on, says, not_said in ((False, "seen by the owner alone, at", "shared by its link, at"), (True, "shared by its link, at", "seen by the owner alone")):
    assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": on})[0] == 200
    log_before = len((server.PROJECTS / PID / "job.log").read_text())
    fit()
    (server.PROJECTS / PID / "scenery" / server.SCENERY_ASKED).unlink()
    said = (server.PROJECTS / PID / "job.log").read_text()[log_before:]
    assert says in said and not_said not in said, said
assert req(f"/api/meshes/{MID}/by-link", OWNER, {"on": False})[0] == 200 and server.by_link_meshes() == {}
assert erased() == SPOTS, "what was rubbed out stays so through fits made again"
assert req(f"/api/meshes/{MID}/erased", OWNER, {"spots": []})[0] == 200 and erased() == []

# ---- one with no frames that can be placed: failed, said so to the app, and not tried again at the next start
status, made = req("/api/projects", OWNER, {"name": "Nothing", "splat": True})
BAD = made["id"]
assert req(f"/api/projects/{BAD}/capture", OWNER, {**record, "scenery": []})[0] == 200
(server.PROJECTS / BAD / "scenery").mkdir()
(server.PROJECTS / BAD / "scenery" / "scn_x_000.jpg").write_bytes(b"\xff\xd8")
assert server.scenery_done(BAD)[1] == 200
server._sceneries.get()
assert server.run_scenery(BAD) is False
server._scenery_busy.clear()
status = req(f"/api/capture/status?ids={BAD}", OWNER)[1][BAD]
assert status["status"] == "failed" and "no frames" in status["failure"], status
assert server.sceneries_left() == 0
print("ok")
