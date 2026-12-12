#!/usr/bin/env python3
"""Gyms as the server keeps them: a gym capture put in its gym when its record arrives, its mesh looked over once made
(make_gym()), the holds its gym's library doesn't know all round kept as a set of beta, and what the site and the apps
are told of gyms (/api/gyms…). On made-up walls (gym_fixture.py), with no meshing."""
from __future__ import annotations

import json
import math
import os
import pathlib
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-gymserver-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import beta  # noqa: E402
import gyms  # noqa: E402
import holdlib  # noqa: E402
import holdtypes  # noqa: E402
import phonedata  # noqa: E402
import server  # noqa: E402

holdtypes.COARSE_PER_CM2 = 0.0      # the made-up holds' models are coarse: the check's tested in test_holdtypes and test_board_holds
from gym_fixture import below, front, wall, write_mesh  # noqa: E402

server.init_db()
HERE = (34.1601, -118.1353)
green = Image.new("RGB", (1080, 1920), (30, 160, 60))


def capture(pid: str, mid: str, w: dict, cams: list[dict], record: dict, at=HERE, created: float = 1.0) -> None:
    """A gym capture as the server has it once meshed: its project (photos with where the phone was, its record) and
    its mesh (mesh.glb, cameras.json)."""
    pdir = server.PROJECTS / pid
    (pdir / "photos").mkdir(parents=True)
    k = w["metres_per_unit"]
    for cam in cams:        # the phone's world: the mesh's, in metres, moved a little
        p = [float(x) for x in phonedata._centre(cam) * k + [1.0, 0.2, -3.0]]
        exif = Image.Exif()
        exif.get_ifd(phonedata.EXIF_IFD)[phonedata.USER_COMMENT] = b"ASCII\0\0\0" + phonedata.MARK + json.dumps({"v": 1, "ar": {"s": "a", "p": p}}).encode()
        green.save(pdir / "photos" / cam["name"], exif=exif, quality=60)
    fr = w["frame"]
    marked = [{"id": f"g{i + 1}", "s": "a", "p": [float(x) for x in fr["o"] + h["at"][0] * fr["u"] + h["at"][1] * fr["v"] + 0.02 * fr["n"] + [1.0, 0.2, -3.0]]}
              for i, h in enumerate(w["placed"])]
    (pdir / server.CAPTURE_FILE).write_text(json.dumps({"v": 9, "shots": [], "marked": marked, "place": {"lat": at[0], "lng": at[1], "acc_m": 20.0, "n": 5}, **record}))
    server.q("INSERT INTO projects(id,name,created,kind,status,mesh_id) VALUES(?,?,?,?,?,?)", pid, f"capture {pid}", created, "user", "done", mid, write=True)
    write_mesh(server.MESHES / mid, w)
    (server.MESHES / mid / "cameras.json").write_text(json.dumps(cams))
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, f"capture {pid}", "mesh.glb", f"project:{pid}", created, write=True)


def log_of(pid: str) -> str:
    return (server.PROJECTS / pid / "job.log").read_text() if (server.PROJECTS / pid / "job.log").exists() else server.q("SELECT log FROM projects WHERE id=?", pid, one=True)["log"]


# ---- a gym climb's capture, photographed all round: its gym, its holds, its library ---------------------------------------
spots = [{"seed": s, "at": at, "turn_deg": 40.0 * s} for s, at in zip(range(5), ((0.4, 0.5), (1.0, 0.5), (1.6, 0.5), (0.7, 1.1), (1.3, 1.1)))]
w1 = wall(spots, size=(2.0, 1.6), seed=1, noise_m=0.0015)
capture("aaaa00000001", "bbbb00000001", w1, front(w1), {"gym": {"name": "green", "holds": []}, "mode": "orbit"})
assert server.gym_capture({"gym": {"name": "green"}}) and server.gym_capture({"mode": "holds"}) and not server.gym_capture({"mode": "orbit"}) and not server.gym_capture(None)
assert server.project_gym("aaaa00000001", put=False) is None
g = server.project_gym("aaaa00000001")
assert g and g["name"] == f"Gym {g['id']}" and f"gym: a capture of Gym {g['id']}" in log_of("aaaa00000001"), g
assert server.project_has_area({"id": "aaaa00000001", "kind": "user"}).startswith("it's a gym capture"), "a gym capture isn't put in a crag near it"
assert server.make_gym("bbbb00000001") is True
rec = gyms.record(server.MESHES / "bbbb00000001")
assert rec["gym"] == g["id"] and len(rec["holds"]) == 5 and abs(rec["metres_per_unit"] - w1["metres_per_unit"]) < 1e-3, "sized by the phone's places, with no scale found yet"
assert sorted(h["marked"] for h in rec["holds"]) == ["g1", "g2", "g3", "g4", "g5"] and all(h["new"] and h["full"] for h in rec["holds"])
assert all(h["colour"]["name"] == "green" for h in rec["holds"]), rec["holds"][0]["colour"]
assert "5 hold(s) on them: 0 the library knew, 5 new to it" in log_of("aaaa00000001"), log_of("aaaa00000001")
assert server.make_gym("bbbb00000001") is False, "looked over already"
assert not [s for s in beta.load_sets(server.MESHES / "bbbb00000001") if (s.get("from") or {}).get("gym")], "all known all round: nothing to ask for"
assert gyms.get(server.GYMS, g["id"])["captures"][0]["mesh"] == "bbbb00000001"

# a gym's mesh is inside: its skyline isn't looked at, and a facing one gave it before is taken away
import heading  # noqa: E402
heading.set_skyline(server.MESHES / "bbbb00000001", {"deg": 120.0}, {"version": server.skyline_mod.VERSION, "at": 1.0, "why": "found"})
server.q("UPDATE meshes SET lat=?, lng=? WHERE id=?", *HERE, "bbbb00000001", write=True)
assert server.skyline_wanted("bbbb00000001"), "a gym's mesh given a skyline before is looked at again, to take it away"
server.skyline_mesh("bbbb00000001")
sky = heading.load(server.MESHES / "bbbb00000001")
assert sky["skyline"] is None and sky["skyline_note"]["why"] == server.SKYLINE_INSIDE, sky
assert not server.skyline_wanted("bbbb00000001")
# ---- the same holds set again, seen from below, 150 m off by its fix; and a hold the library has never seen ---------------------
north = lambda m: (HERE[0] + m / 111_195.0, HERE[1])  # noqa: E731
again = [{"seed": s, "at": at, "turn_deg": 100.0 + 70.0 * s} for s, at in zip((3, 1, 4, 30), ((0.4, 0.7), (1.0, 0.7), (1.6, 0.7), (1.0, 1.2)))]
w2 = wall(again, size=(2.0, 1.6), seed=2, noise_m=0.0015, overhang_deg=30.0, yaw_deg=-20.0, metres_per_unit=1.4, floor=False)
capture("aaaa00000002", "bbbb00000002", w2, below(w2), {"gym": {"name": "green", "holds": []}, "mode": "orbit"}, at=north(150), created=2.0)
assert server.project_gym("aaaa00000002")["id"] == g["id"], "within a quarter of a mile: the same gym"
assert server.make_gym("bbbb00000002") is True
rec2 = gyms.record(server.MESHES / "bbbb00000002")
known = [h for h in rec2["holds"] if not h["new"]]
assert len(rec2["holds"]) == 4 and len(known) == 3 and all(h["filled"] and h["full"] for h in known), rec2["holds"]
(new,) = [h for h in rec2["holds"] if h["new"]]
assert not new["full"] and new["marked"] == "g4"
(ask,) = [s for s in beta.load_sets(server.MESHES / "bbbb00000002") if (s.get("from") or {}).get("gym") == g["id"]]
assert ask["name"] == beta.GYM_SET_NAME and len(ask["holds"]) == 1 and np.allclose(ask["holds"][0]["p"], new["p"], atol=1e-4) and ask["holds"][0]["role"] == "hand", ask
assert "1 hold the library doesn't know all round" in log_of("aaaa00000002") and "3 known better from the library" in log_of("aaaa00000002"), log_of("aaaa00000002")
lib = holdlib.Library(server.GYMS / g["id"])
assert len(lib.holds) == 6 and sum(e["full"] for e in lib.holds) == 5
# where the apps ask for closeups of a hold: only for someone signed in, of the hold its library doesn't know all round
asks = [h["capture"] for h in server.gym_view(g["id"], None, capture=True)["library"] if h.get("capture")]
assert asks == [{"mesh": "bbbb00000002", "name": "capture aaaa00000002", "set": ask["id"], "hold": ask["holds"][0]["id"]}], asks
assert not any(h.get("capture") for h in server.gym_view(g["id"], None)["library"])
plan = server.capture_plan("bbbb00000002")
(t,) = [t for t in plan["targets"] if ask["holds"][0]["id"] in (t.get("holds") or [])]
assert t["sides"] == ["above"], "seen from below: what it hasn't seen of it is its top, so only that side's asked for, besides straight on"
assert not any(x.get("sides") for x in server.capture_plan("bbbb00000001")["targets"]), "nothing the library wants of it"
assert plan["gym"] is True, "a gym capture's mesh: captures adding to it by its plan are gym captures, with no scenery"

# ---- a capture taken to add holds, far away: another gym; its holds lie on a floor -----------------------------------------
w3 = wall([{"seed": 30, "at": (0.5, 0.5), "turn_deg": 15.0}], size=(1.0, 1.0), seed=3, noise_m=0.0015, overhang_deg=-90.0, floor=False)
capture("aaaa00000003", "bbbb00000003", w3, front(w3), {"mode": "holds"}, at=north(2500), created=3.0)
g3 = server.project_gym("aaaa00000003")
assert g3["id"] != g["id"]
assert server.make_gym("bbbb00000003") is True
rec3 = gyms.record(server.MESHES / "bbbb00000003")
sent = json.loads((ROOT / "app" / "shared" / "src" / "jvmTest" / "resources" / "app" / "capture.json").read_text())      # a record as the apps write one
assert server.gym_capture(sent) and sent["v"] == 11 and {"sweep", "cells"} <= set(sent["gym"]) and {"all", "others", "library"} <= set(sent["gym"]) and {"lab", "lib", "sides", "sides_of", "sides_out", "views", "front", "front_from", "gsd_mm"} <= set(sent["gym"]["holds"][0]), sent["gym"]
assert rec3["floors"] and len(rec3["holds"]) == 1 and rec3["holds"][0]["full"] and [p["kind"] for p in rec3["panels"]] == ["floor"], rec3["panels"]
assert beta.capture_set_name({"mode": "holds"}) == beta.HOLDS_SET_NAME and beta.capture_set_name({"gym": {"name": "yellow"}}) == "Yellow climb (gym)"

# a capture that's no gym's; and one nothing places
(server.PROJECTS / "aaaa00000004" / "photos").mkdir(parents=True)
(server.PROJECTS / "aaaa00000004" / server.CAPTURE_FILE).write_text(json.dumps({"mode": "orbit", "shots": [], "place": {"lat": HERE[0], "lng": HERE[1]}}))
server.q("INSERT INTO projects(id,name,created,kind,status) VALUES(?,?,?,?,?)", "aaaa00000004", "a rock", 4.0, "user", "new", write=True)
assert server.project_gym("aaaa00000004") is None and len(gyms.load(server.GYMS)) == 2
(server.PROJECTS / "aaaa00000005" / "photos").mkdir(parents=True)
(server.PROJECTS / "aaaa00000005" / server.CAPTURE_FILE).write_text(json.dumps({"mode": "holds", "shots": []}))
server.q("INSERT INTO projects(id,name,created,kind,status) VALUES(?,?,?,?,?)", "aaaa00000005", "holds", 5.0, "user", "new", write=True)
assert server.project_gym("aaaa00000005") is None and "nothing says where it was taken" in log_of("aaaa00000005")
# hold closeups of a gym climb's mesh (a capture adding to it, not itself a gym capture): of its gym
(server.PROJECTS / "aaaa00000006" / "photos").mkdir(parents=True)
(server.PROJECTS / "aaaa00000006" / server.CAPTURE_FILE).write_text(json.dumps({"mode": "plan", "mesh": "bbbb00000002", "shots": []}))
server.q("INSERT INTO projects(id,name,created,kind,status) VALUES(?,?,?,?,?)", "aaaa00000006", "closeups", 6.0, "user", "new", write=True)
assert server.project_gym("aaaa00000006")["id"] == g["id"] and "the gym of the mesh it adds to" in log_of("aaaa00000006")

# ---- another set on the first capture's wall, tied to it (as a capture adding to its mesh is): one stretch of wall ----------------
w4 = wall([{"seed": 41, "at": (0.5, 0.8), "turn_deg": 10.0}, {"seed": 0, "at": (1.4, 0.9), "turn_deg": 200.0}], size=(2.0, 1.6), seed=4, noise_m=0.0015)
capture("aaaa00000007", "bbbb00000007", w4, front(w4), {"gym": {"name": "green", "holds": []}, "mode": "orbit"}, created=7.0)
(server.MESHES / "bbbb00000007" / "frame.json").write_text(json.dumps({"v": 1, "of": "bbbb00000001", "how": "cameras", "status": "tied", "scale": 1.0,
                                                                     "rot": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "shift": [0, 0, 0]}))
assert server.make_gym("bbbb00000007") is True
rec7 = gyms.record(server.MESHES / "bbbb00000007")
assert list(rec7["ties"]) == ["bbbb00000001"] and len(rec7["holds"]) == 2 and sorted(h["new"] for h in rec7["holds"]) == [False, True], rec7["holds"]
assert "its wall is one stretch with 1 other capture's" in log_of("aaaa00000007"), log_of("aaaa00000007")
stretch = next(sec for sec in json.loads((server.GYMS / g["id"] / "walls.json").read_text())["sections"] if len(sec["meshes"]) == 2)
assert {m["mesh"] for m in stretch["meshes"]} == {"bbbb00000001", "bbbb00000007"} and max(p["seen"] for p in stretch["panels"]) == 2
server.gym_forget("bbbb00000007")     # (its gym's thread isn't running yet: done at once, below, by hand)
waiting = []
while not server._gyms_wanted.empty():      # behind what else the captures asked for (a board look at each), which isn't wanted here
    waiting.append(server._gyms_wanted.get_nowait())
    server._gyms_wanted.task_done()
assert ("forget", g["id"], "bbbb00000007") in waiting, waiting
server._gym_job(("forget", g["id"], "bbbb00000007"))
server.q("DELETE FROM meshes WHERE id=?", "bbbb00000007", write=True)
server.q("UPDATE projects SET mesh_id=NULL WHERE id=?", "aaaa00000007", write=True)
gyms.drop(server.GYMS, "aaaa00000007")
assert len(holdlib.Library(server.GYMS / g["id"]).holds) == 6 and len(json.loads((server.GYMS / g["id"] / "walls.json").read_text())["sections"]) == 2

# ---- a new gym's uploader is asked once whether it's a public one; until then, and if not, it's its uploaders' and editors' ------
asked = server.gym_ask("aaaa00000003")
assert asked == {"id": g3["id"], "name": g3["name"], "ask": True, "public": False} and server.gym_ask("aaaa00000004") is None
assert server.capture_status(["aaaa00000003"], None)["aaaa00000003"]["gym"]["ask"], "the apps are told with each upload's status"
server.q("UPDATE projects SET user_id='someone' WHERE id='aaaa00000002'", write=True)
assert not server.gym_ask("aaaa00000001")["ask"], "not of a gym others have captured at too"
server.q("UPDATE projects SET user_id=NULL WHERE id='aaaa00000002'", write=True)
assert server.answer_gym("aaaa00000003", True, {"name": "Ada"}) == {"id": g3["id"], "name": g3["name"], "ask": False, "public": True}
assert gyms.seen_by(gyms.get(server.GYMS, g3["id"])) == "all" and "is a public gym" in log_of("aaaa00000003")
try:
    server.answer_gym("aaaa00000003", False, None)
    raise AssertionError("asked twice")
except ValueError:
    pass
assert server.answer_gym("aaaa00000001", False, None)["public"] is False and gyms.seen_by(gyms.get(server.GYMS, g["id"])) == "editors"
all_gyms = gyms.load(server.GYMS)       # as they were, for what follows
for one in all_gyms:
    one.pop("seen", None)
gyms._save(server.GYMS, all_gyms)

# ---- a gym nobody named is called what OpenStreetMap calls the climbing gym there (asked of nothing here) -----------------
assert {x["id"] for x in server.gyms_to_name()} == {g["id"], g3["id"]}
places = []
def fake(lat, lng, agent):      # noqa: E302
    places.append((lat, lng))
    if len(places) == 1:
        raise OSError("full")
    return {"name": "The Arch", "osm": "way/42", "m": 31}
assert server.name_gyms(fake, apart_s=0) == 1 and len(places) == 2, "one couldn't be asked about: tried again next time"
named = next(x for x in gyms.load(server.GYMS) if x.get("osm"))
assert named["name"] == "The Arch" and not named.get("named") and gyms.has_name(named) and [x["id"] for x in server.gyms_to_name()] == [next(i for i in (g["id"], g3["id"]) if i != named["id"])]
assert server.gym_view(named["id"], None)["osm"] == "way/42" and server.gym_summary(named, None)["named"]
gyms.rename(server.GYMS, named["id"], f"Gym {named['id']}")     # by hand, back to what the rest of this expects
all_gyms = gyms.load(server.GYMS)
for one in all_gyms:
    one.pop("named", None), one.pop("osm", None), one.pop("osm_asked", None)
gyms._save(server.GYMS, all_gyms)

# ---- what the site and the apps are told -----------------------------------------------------------------------------------
view = server.gym_view(g["id"], None)
assert view["captures"][0]["mesh"] == "bbbb00000001" and view["captures"][1]["wanted"] == 1 and view["holds"] == 6 and view["full"] == 5, view["captures"]
assert len(view["library"]) == 6 and view["library"][0]["glb"].startswith(f"/gyms/{g['id']}/holds/") and len(view["library"][0]["sightings"]) == 2
assert all(h["grip"] and "mm" in h["grip"] for h in view["library"]), "each hold, as a hand finds it (grip.py), measured as its mesh was looked over: " + str(view["library"][0]["grip"])
assert not any("pulled" in h["grip"] for h in view["library"]), "nothing of which way it's pulled: a library hold goes on at any turn"
assert server.gym_grip(g["id"], "00000000") is None and server.gym_grip(g["id"], view["library"][0]["id"]) == view["library"][0]["grip"]
assert len(view["sections"]) == 2 and all(any(p["kind"] == "wall" for p in s["panels"]) for s in view["sections"]), "two walls, tied by nothing"
assert server.gym_view(g["id"], {"aaaa00000001", "aaaa00000002", "aaaa00000006"}) is None, "nothing of it for someone who may see none of its captures"
part = server.gym_view(g["id"], {"aaaa00000002"})
assert len(part["captures"]) == 2 and len(part["library"]) == 5, "a capture waiting to be approved, and the hold only it has seen, aren't shown"
real = server.replica_mod.library_holes
server.replica_mod.library_holes = lambda records: {view["library"][0]["id"]: [{"p": [0.0, 0.01, 0.02], "d_mm": 5.5, "bolt": False}],
                                                    view["library"][1]["id"]: [{"p": [0.0, 0.0, 0.02], "d_mm": 9, "bolt": True}]}
try:
    told = {h["id"]: h["holes"] for h in server.gym_view(g["id"], None)["library"]}
    assert told[view["library"][0]["id"]] == {"found": 1, "bolts": 0}, "a set screw's hole alone: no bolt"
    assert told[view["library"][1]["id"]] == {"found": 1, "bolts": 1}
finally:
    server.replica_mod.library_holes = real
mg = server.mesh_gym("bbbb00000002")
assert mg["gym"]["id"] == g["id"] and len(mg["holds"]) == 4 and all(h["glb"] and len(h["matrix"]) == 16 for h in mg["holds"]) and server.mesh_gym("bbbb0000ffff") is None

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def get(path: str, raw: bool = False):
    with urllib.request.urlopen(B + path) as r:
        body = r.read()
        return (body, dict(r.headers)) if raw else json.loads(body)


def post(path: str, body: dict):
    req = urllib.request.Request(B + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


listed = get("/api/gyms")["gyms"]
assert {x["id"] for x in listed} == {g["id"], g3["id"]} and next(x for x in listed if x["id"] == g["id"])["captures"] == 3
assert "lat" in listed[0] and listed[0]["shown"] == "editors", "an editor is told where a gym is, and who sees it"
assert not {"lat", "shown"} & set(server.gym_summary(gyms.get(server.GYMS, g["id"]), set())), "nobody else is, of a gym that isn't everyone's"
near = get(f"/api/gyms/near?lat={north(300)[0]}&lng={HERE[1]}")
assert near["gym"]["id"] == g["id"] and near["radius_m"] == 402.0 and near["gym"]["library"] == f"/api/gyms/{g['id']}/library" and 200 < near["gym"]["m"] < 300
assert get(f"/api/gyms/near?lat={north(1200)[0]}&lng={HERE[1]}")["gym"] is None
server.EDIT_TOKEN = "s3cret"       # a site with a token: which gym a place is in isn't told to someone not signed in
try:
    get(f"/api/gyms/near?lat={HERE[0]}&lng={HERE[1]}")
    raise AssertionError("told to anyone")
except urllib.error.HTTPError as e:
    assert e.code == 401, e.code
assert get("/api/gyms")["gyms"] == [], "nor that there's one, until its owner says it's everyone's"
for one in gyms.load(server.GYMS):
    gyms.set_seen(server.GYMS, one["id"], "all")
told = get("/api/gyms")["gyms"][0]
assert "lat" in told and "shown" not in told, "everyone's gym is on the gyms' map: its place is told"
server.EDIT_TOKEN = None
assert {"id", "name", "holds", "full", "library"} <= set(near["gym"]), "what the apps' NearGym reads (app/shared HoldLibrary.kt)"
pack = get(near["gym"]["library"])
assert {"v", "gym", "name", "holds"} <= set(pack) and set(pack["holds"][0]) == {"id", "kind", "r_m", "h_m", "full", "labs"}, "and their LibraryPack"
assert pack["gym"] == g["id"] and len(pack["holds"]) == 6 and all(h["labs"] and h["r_m"] > 0 for h in pack["holds"]) and sum(h["full"] for h in pack["holds"]) == 5
body, headers = get(view["library"][0]["glb"], raw=True)
assert body[:4] == b"glTF" and "max-age=31536000" in headers["Cache-Control"] and headers["Content-Type"] == "model/gltf-binary", headers
seen = get("/api/meshes/bbbb00000002/gym")
assert seen["gym"]["id"] == g["id"] and not seen["editor"] and not any("state" in h for h in seen["holds"])
ed = server.mesh_gym("bbbb00000002", True)
assert ed["editor"] and all(h["state"] == "shown" for h in ed["holds"] if h.get("glb")), "an editor's: what's said of each"
wglb, headers = get(seen["wall"], raw=True)       # the wall without its holds, for Holds in the viewer
assert wglb[:4] == b"glTF" and headers["Content-Type"] == "model/gltf-binary"
import struct  # noqa: E402
doc = json.loads(wglb[20:20 + struct.unpack("<I", wglb[12:16])[0]])
mesh_faces = gyms.mesh_faces(server.MESHES / "bbbb00000002")
assert 0 < doc["accessors"][doc["meshes"][0]["primitives"][0]["indices"]]["count"] // 3 < mesh_faces, "fewer faces: its holds' left out"
for missing in ("/api/meshes/bbbb0000ffff/gym", "/api/gyms/00000000", "/gyms/00000000/holds/00000000.glb"):
    try:
        get(missing)
        raise AssertionError(missing)
    except urllib.error.HTTPError as e:
        assert e.code == 404, (missing, e.code)
# a gym's address is the site's page (with it in the right side, in a frame of its own page, which only this site may frame)
# ---- holds sorted into types; an editor's marks: hidden, deleted, a type, a volume fixed; the photos a hold is seen in ---------------
lib_view = get(f"/api/gyms/{g['id']}")
assert lib_view["editor"] and [t for t, _ in lib_view["types"]] == list(holdtypes.TYPES) and all(h["type"] in holdtypes.TYPES and h["type"] == h["type_auto"] and h["state"] == "shown" for h in lib_view["library"])
print("types:", sorted((h["type"], h["type_why"], h["grip"]) for h in lib_view["library"]))
a, b, c = (h["id"] for h in lib_view["library"][:3])
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [a, b], "state": "hidden"})["marked"] == 2
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [b], "state": "deleted", "type": "pocket"})["marked"] == 1
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [c], "type": "volume", "fixed": True})["marked"] == 1
states = {h["id"]: h for h in get(f"/api/gyms/{g['id']}")["library"]}
assert (states[a]["state"], states[b]["state"], states[c]["state"]) == ("hidden", "deleted", "shown") and states[b]["type"] == "pocket" and states[b]["typed"]
assert states[c]["type"] == "volume" and states[c]["fixed"] is True and states[c]["type_auto"] != "volume"
for_all = server.gym_view(g["id"], set())
assert {a, b}.isdisjoint(h["id"] for h in for_all["library"]) and len(for_all["library"]) == 4 and for_all["holds"] == 4 and not for_all["editor"] and "state" not in for_all["library"][0]
assert get(f"/api/gyms/{g['id']}")["holds"] == 5, "an editor's count has the hidden, not the deleted"
assert b not in {h["id"] for h in get(near["gym"]["library"])["holds"]} and a in {h["id"] for h in get(near["gym"]["library"])["holds"]}, "the apps' pack: without the deleted"
assert all(h["glb"] is None for h in server.mesh_gym("bbbb00000001")["holds"] if h["lib"] == b), "nor is its model drawn in the viewer"
import replica  # noqa: E402
assert {a, b}.isdisjoint(x["id"] for x in replica.library(server.GYMS / g["id"])), "nor does the setter use what's hidden or deleted"
for bad in ({"ids": [a], "state": "gone"}, {"ids": [a], "type": "bucket"}, {"ids": ["00000000"], "state": "hidden"}):
    try:
        post(f"/api/gyms/{g['id']}/holds", bad)
        raise AssertionError(bad)
    except urllib.error.HTTPError as e:
        assert e.code in (400, 404), e.code
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [a, b, c], "state": "shown", "type": "auto", "fixed": None})["marked"] == 3 and holdtypes.marks(server.GYMS / g["id"]) == {}
seen_in = get(f"/api/gyms/{g['id']}/holds/{a}/photos")["sightings"]
assert seen_in and all(s["photos"] and s["mesh"].startswith("bbbb") for s in seen_in), seen_in
first = seen_in[0]["photos"][0]
assert 0 <= first["x"] <= 1 and 0 <= first["y"] <= 1 and 0 < first["r"] <= 0.5 and get(first["url"], raw=True)[1]["Content-Type"] == "image/jpeg", first
from PIL import Image  # noqa: E402
import io  # noqa: E402
for k in ("view", "thumb"):
    body, head = get(first[k], raw=True)
    assert head["Content-Type"] == "image/jpeg" and max(Image.open(io.BytesIO(body)).size) <= (server.VIEW_PX if k == "view" else server.THUMB_PX), (k, head)
assert first["w"] > 0 and first["h"] > 0 and seen_in[0]["at"] and seen_in[0]["by"] is None, seen_in[0]
print("photos:", seen_in[0]["hold"], [(ph["name"], ph["x"], ph["y"], ph["r"]) for ph in seen_in[0]["photos"]])
assert [c["by"] for c in lib_view["captures"]] == [None] * len(lib_view["captures"]), "the site's own captures are from nobody"

# a library hold's model is made of every sighting it may take: the site's own and pre-approved accounts' at once, others'
# once an editor says (no notification either way); an editor can leave any out, or put it back as its account goes
assert all("up_deg" in h for h in lib_view["library"]) and all(s["merge"] == "auto" for h in lib_view["library"] for s in h["sightings"])
server.q("UPDATE projects SET user_id=? WHERE id=?", "nobody-approved", "aaaa00000002", write=True)
two = next(h for h in get(f"/api/gyms/{g['id']}")["library"] if len(h["sightings"]) == 2)
assert two["waiting"] == 1 and {s["project"]: s["merge"] for s in two["sightings"]} == {"aaaa00000001": "auto", "aaaa00000002": "waiting"}, two
entry = lambda: next(e for e in holdlib.Library(server.GYMS / g["id"]).holds if e["id"] == two["id"])  # noqa: E731


def run_next() -> None:
    """The gyms' thread's next job, but its joining of shapes across gyms (asked for after any model is made again)."""
    while (job := server._gyms_wanted.get()) == ("shapes",):
        server._shapes_due.clear()
        server._gyms_wanted.task_done()
    server._gym_job(job)
    server._gyms_wanted.task_done()


server._gym_job(("merge", g["id"], two["id"]))
assert entry()["merged"] == [f"bbbb00000001_{next(s['hold'] for s in two['sightings'] if s['mesh'] == 'bbbb00000001')}"], entry()["merged"]
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [two["id"]], "merge": {"project": "aaaa00000002", "ok": True}})["marked"] == 1
run_next()
assert len(entry()["merged"]) == 2 and entry()["model_of"][1][0].startswith("bbbb00000002"), entry()
said = {s["project"]: s for s in get(f"/api/gyms/{g['id']}/holds/{two['id']}/photos")["sightings"]}
assert said["aaaa00000002"]["merge"] == "approved" and said["aaaa00000002"]["merged"] is not None, said
assert "merge" not in server.hold_photos(g["id"], two["id"], set(), None)[0], "only editors are told"
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [two["id"]], "merge": {"project": "aaaa00000002", "ok": None}})["marked"] == 1
run_next()
assert len(entry()["merged"]) == 1 and holdtypes.marks(server.GYMS / g["id"]) == {}
for bad in ({"ids": [two["id"]], "merge": {"project": "x/y", "ok": True}}, {"ids": [two["id"]], "merge": {"project": "aaaa00000002", "ok": "yes"}}):
    try:
        post(f"/api/gyms/{g['id']}/holds", bad)
        raise AssertionError(bad)
    except urllib.error.HTTPError as e:
        assert e.code == 400, e.code
server.q("UPDATE projects SET user_id=NULL WHERE id=?", "aaaa00000002", write=True)
server._gym_job(("merge", g["id"], two["id"]))
assert len(entry()["merged"]) >= 1

# ---- whose hold: what an editor says (of its shape, in every gym); the makers' catalogue's guesses, editors' alone ----------
import holdmakers  # noqa: E402
import holdshapes  # noqa: E402
server.gym_shapes()     # no catalogue yet: shapes only (one gym's holds: none in another)
x = get(f"/api/gyms/{g['id']}")["library"][0]
assert x["shape"] == {"gyms": 0, "name": None} and x["maybe"] == [], x
holdmakers.save(server.HOLDMAKERS, {"v": 1, "fetched": {}, "products": {"t-1": {"id": "t-1", "maker": "Flathold", "name": "Ravage 030.01", "url": "https://shop.example/r",
                                                                                 "pieces": 2, "images": ["t-1_0.jpg"]}}})
(server.HOLDMAKERS / "images").mkdir(parents=True, exist_ok=True)
Image.new("RGB", (8, 8), "white").save(server.HOLDMAKERS / "images" / "t-1_0.jpg")
holdshapes.set_maybe(server.GYMS, {holdshapes.member(g["id"], x["id"]): {"model_v": 1, "catalogue": 1.0, "top": [{"product": "t-1", "score": 0.71}, {"product": "gone", "score": 0.5}]}})
x = next(h for h in get(f"/api/gyms/{g['id']}")["library"] if h["id"] == x["id"])
assert x["maybe"] == [{"id": "t-1", "maker": "Flathold", "name": "Ravage 030.01", "url": "https://shop.example/r", "pieces": 2, "weight_g": None, "image": "t-1_0.jpg", "score": 0.71}], x["maybe"]
assert "maybe" not in server.gym_view(g["id"], set())["library"][0], "only editors are told the guesses"
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [x["id"]], "maker": {"product": "t-1"}})["marked"] == 1
x = next(h for h in get(f"/api/gyms/{g['id']}")["library"] if h["id"] == x["id"])
assert x["shape"]["name"] == {"maker": "Flathold", "name": "Ravage 030.01", "url": "https://shop.example/r", "here": True, "product": "t-1"}, x["shape"]
anyone = next(h for h in server.gym_view(g["id"], set())["library"] if h["id"] == x["id"])
assert anyone["shape"]["name"] == {"maker": "Flathold", "name": "Ravage 030.01", "url": "https://shop.example/r", "here": True}, "what it is, everyone's"
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [x["id"]], "maker": {"maker": " Kilter ", "name": ""}})["marked"] == 1
assert next(h for h in get(f"/api/gyms/{g['id']}")["library"] if h["id"] == x["id"])["shape"]["name"]["maker"] == "Kilter"
assert post(f"/api/gyms/{g['id']}/holds", {"ids": [x["id"]], "maker": None})["marked"] == 1
assert next(h for h in get(f"/api/gyms/{g['id']}")["library"] if h["id"] == x["id"])["shape"]["name"] is None
for bad, code in (({"maker": "Kilter"}, 400), ({"maker": {"maker": "", "name": " "}}, 400), ({"maker": {"product": "nope"}}, 404)):
    try:
        post(f"/api/gyms/{g['id']}/holds", {"ids": [x["id"]], **bad})
        raise AssertionError(bad)
    except urllib.error.HTTPError as e:
        assert e.code == code, (bad, e.code)
body, headers = get("/holdmakers/images/t-1_0.jpg", raw=True)
assert body[:2] == b"\xff\xd8" and headers["Cache-Control"].startswith("private"), headers
server.EDIT_TOKEN = "s3cret"       # the makers' pictures are theirs: editors' alone
try:
    get("/holdmakers/images/t-1_0.jpg")
    raise AssertionError("shown to anyone")
except urllib.error.HTTPError as e:
    assert e.code == 404, e.code
finally:
    server.EDIT_TOKEN = None
# the gym's holds matched against the catalogue (match_gym_holds()): crops embedded once each, guesses for all holds
mine = {holdshapes.member(gg["id"], e["id"]) for gg in gyms.load(server.GYMS) if not gg.get("demo")
        for e in holdlib.Library(server.GYMS / gg["id"]).holds if e.get("instances")}
E1 = np.zeros((1, 4), np.float32)
E1[0, 0] = 1.0
np.savez(server.HOLDMAKERS / holdmakers.PIECES, E=E1, product=np.array(["t-1"]), image=np.array(["t-1_0.jpg"]), model=np.array(holdmakers.TAG))
seen = []


def fake_embed(images, todo, net, log=print, done=None, whole=False):
    assert whole and net == "net"
    seen.extend(todo)
    return np.tile(E1, (len(todo), 1)), [k for k, _ in todo], [f for _, f in todo]


was = holdmakers.crops, holdmakers.embed_photos, server.holdmakers_net, server.offloading
holdmakers.crops = lambda pics: [Image.new("RGB", (holdmakers.CROP_SIDE,) * 2, "grey")] if pics else []
holdmakers.embed_photos, server.holdmakers_net, server.offloading = fake_embed, (lambda drop=False: None if drop else "net"), (lambda: False)
try:
    server.match_gym_holds()
    maybe = holdshapes.load(server.GYMS)["maybe"]
    assert set(maybe) == mine and all(m["top"] == [{"product": "t-1", "score": 1.0}] for m in maybe.values()), maybe
    assert {k for k, _ in seen} == mine and len(server._gym_hold_pieces()) == len(mine)
    seen.clear()
    server.match_gym_holds()
    assert seen == [], "embedded once, while their models stay the same"
    gone = next(iter(mine))
    holdshapes.set_maybe(server.GYMS, {gone: {"model_v": -5, "catalogue": 0, "top": []}})
    server.match_gym_holds()
    assert seen == [] and holdshapes.load(server.GYMS)["maybe"][gone]["top"], "ranked again (the catalogue or another hold changed), not embedded"
    (server.HOLDMAKERS / holdmakers.PIECES).unlink()
finally:
    holdmakers.crops, holdmakers.embed_photos, server.holdmakers_net, server.offloading = was

# a capture taken to add holds is left out of the Meshes tab's list (its holds are on its gym's page), but kept
rows = {r["id"]: r for r in server.mesh_list(True, None, {})}
assert rows["bbbb00000003"].get("gym_holds") and not rows["bbbb00000001"].get("gym_holds"), rows["bbbb00000003"]

page, headers = get(f"/gym/{g['id']}", raw=True)
assert b"<title>" in page and headers["Content-Type"].startswith("text/html") and headers["X-Frame-Options"] == "DENY"
assert get("/gyms", raw=True)[0] == page == get("/", raw=True)[0] == get(f"/gym/{g['id']}/replicas", raw=True)[0]
for inner, name in ((f"/in/gym/{g['id']}", "gym.html"), (f"/in/gym/{g['id']}/replicas", "replica.html")):
    body, headers = get(inner, raw=True)
    assert body == (server.FRONTEND / name).read_bytes() and headers["X-Frame-Options"] == "SAMEORIGIN", inner
assert post(f"/api/gyms/{g['id']}", {"name": "The Home Wall"})["name"] == "The Home Wall" and get(f"/api/gyms/{g['id']}")["name"] == "The Home Wall"


def gyms_idle(seconds: float) -> None:
    """Wait for the gyms' thread to have done all it was asked (its queue's unfinished_tasks: a job taken off the
    queue counts until it's done, as an empty queue and nothing marked running didn't, under load)."""
    deadline = time.time() + seconds
    while time.time() < deadline and (server._gyms_queued or server._gyms_wanted.unfinished_tasks):
        time.sleep(0.1)
    assert not server._gyms_wanted.unfinished_tasks, ("the gyms' thread didn't finish in time", server._gyms_wanted.unfinished_tasks,
                                                      list(server._gyms_wanted.queue), server._gym_now, server._gyms_queued)


# ---- looked over again from an empty library; a mesh deleted leaves its gym ---------------------------------------------------
threading.Thread(target=server.gym_worker, daemon=True).start()
assert "2 captures" in post(f"/api/gyms/{g['id']}/again", {})["result"]
gyms_idle(120)
lib = holdlib.Library(server.GYMS / g["id"])
assert len(lib.holds) == 6 and sum(e["full"] for e in lib.holds) == 5 and all(e["created"] > 100 for e in lib.holds), "made afresh, the same"
assert len(gyms.record(server.MESHES / "bbbb00000002")["holds"]) == 4
server.gym_forget("bbbb00000002")
gyms_idle(30)
lib = holdlib.Library(server.GYMS / g["id"])
assert len(lib.holds) == 5 and all(len(e["instances"]) == 1 for e in lib.holds), "the hold only it had seen goes with it"
# a capture put in the wrong gym by its fix is moved to one of its own: its holds leave this gym's library for that one's
view = get(f"/api/gyms/{g['id']}")
assert all(o["id"] != g["id"] and {"id", "name", "m"} <= set(o) for o in view["others"]), "an editor is told the other gyms it could go to"
before = len(holdlib.Library(server.GYMS / g["id"]).holds)
moved = post(f"/api/gyms/{g['id']}/move", {"project": "aaaa00000001", "to": "new"})
own = moved["gym"]["id"]
assert own != g["id"] and "looked over again" in moved["result"], moved
gyms_idle(120)
assert gyms.of_project(server.GYMS, "aaaa00000001")["id"] == own and gyms.record(server.MESHES / "bbbb00000001")["gym"] == own
theirs, left = holdlib.Library(server.GYMS / own), holdlib.Library(server.GYMS / g["id"])
assert len(theirs.holds) == before and all(i["mesh"] == "bbbb00000001" for e in theirs.holds for i in e["instances"]), (len(theirs.holds), before)
assert not any(i["mesh"] == "bbbb00000001" for e in left.holds for i in e["instances"]), "and none of its sightings stay behind"
assert g["id"] in [o["id"] for o in get(f"/api/gyms/{own}")["others"]] and len(get(f"/api/gyms/{own}")["others"]) == len(view["others"]) + 1
for bad, code in (({"project": "aaaa00000001", "to": "new"}, 404), ({"project": "aaaa00000001", "to": "nope"}, 400)):
    try:
        post(f"/api/gyms/{g['id']}/move", bad)
        raise AssertionError(bad)
    except urllib.error.HTTPError as e:
        assert e.code == code, (bad, e.code)
assert post(f"/api/gyms/{own}/move", {"project": "aaaa00000001", "to": g["id"]})["gym"]["id"] == g["id"], "and back"
gyms_idle(120)
# a capture put in its gym by its record's `place` (an older app's: the average of the way there) is put again by its photos'
# own fixes, here 1.5 km on: a gym of its own, its mesh looked over again for it. One whose fixes agree is left
assert server.gym_refix("aaaa00000001", "bbbb00000001") is False, "no photo of its record has a fix: nothing better is known"
rec1 = json.loads((server.PROJECTS / "aaaa00000001" / server.CAPTURE_FILE).read_text())
rec1["shots"] = [{"name": f"p{i}.jpg", "kept": True, "blob": {"gps": {"lat": north(1500 + 5 * i)[0], "lng": HERE[1], "acc": 13.0}}} for i in range(6)]
(server.PROJECTS / "aaaa00000001" / server.CAPTURE_FILE).write_text(json.dumps(rec1))
assert server.gym_refix("aaaa00000001", "bbbb00000001") is True
real = gyms.of_project(server.GYMS, "aaaa00000001")
assert real["id"] not in (g["id"], own) and abs(gyms.metres(real["lat"], real["lng"], *north(1512))) < 5, real
assert "by its photos' own fixes, 15" in log_of("aaaa00000001") and f"a capture of {real['name']} now" in log_of("aaaa00000001"), log_of("aaaa00000001")[-300:]
gyms_idle(120)
assert gyms.record(server.MESHES / "bbbb00000001")["gym"] == real["id"] and len(holdlib.Library(server.GYMS / real["id"]).holds) == before
assert server.gym_refix("aaaa00000001", "bbbb00000001") is False, "put right once"
# a mesh whose model failed its own check gives the gym nothing: its bumps may not be there
(server.MESHES / "bbbb00000001" / "check.json").write_text(json.dumps({"v": 3, "ok": False, "failed": ["split"], "why": "58% of its cameras agree as one group"}))
assert server.make_gym("bbbb00000001", force=True) is True
bad = gyms.record(server.MESHES / "bbbb00000001")
assert bad["holds"] == [] and bad["panels"] == [] and "failed its check (split)" in bad["notes"][0] and gyms.current(server.MESHES / "bbbb00000001"), bad["notes"]
assert holdlib.Library(server.GYMS / real["id"]).holds == [] and "gym: its model failed its check (split)" in log_of("aaaa00000001")
(server.MESHES / "bbbb00000001" / "check.json").write_text(json.dumps({"v": 3, "ok": True, "failed": []}))
assert server.make_gym("bbbb00000001", force=True) is True and len(holdlib.Library(server.GYMS / real["id"]).holds) == before, "and passing it again, all of it"
assert gyms.fix_of(rec1)[2] == "photos" and server.project_gym("aaaa00000001")["id"] == real["id"]
server.delete_project("aaaa00000003")
assert gyms.of_project(server.GYMS, "aaaa00000003") is None
httpd.shutdown()
# a gym capture with no tapping (the apps' Sweep): a section of wall framed, nothing marked; its holds are found in the mesh
w12 = wall([{"seed": s, "at": at, "turn_deg": 25.0 * s} for s, at in zip((5, 6, 7), ((0.5, 0.5), (1.2, 0.6), (0.8, 1.2)))], size=(1.8, 1.6), seed=12, noise_m=0.0015)
capture("aaaa00000012", "bbbb00000012", w12, front(w12), {"mode": "orbit", "marked": [], "gym": {"name": "any", "rgb": "", "tolerance": 0.0, "finder": "none", "tapped": [],
        "holds": [], "colour_blobs": 0, "model_blobs": 0, "sweep": "wall", "cells": {"n": 20, "done": 20, "cell_m": 0.4}}}, at=north(5000), created=12.0)
g12 = server.project_gym("aaaa00000012")
assert g12 and server.make_gym("bbbb00000012") is True
rec12 = gyms.record(server.MESHES / "bbbb00000012")
assert len(rec12["holds"]) == 3 and not any(h.get("marked") for h in rec12["holds"]), rec12["holds"]
assert len(holdlib.Library(server.GYMS / g12["id"]).holds) == 3
assert not [s for s in beta.load_sets(server.MESHES / "bbbb00000012") if s.get("name") == beta.capture_set_name({"gym": {"name": "any"}})], "nothing marked: no set of it"
# said to be a board: its holds on the board leave the gym's library for the gym's library of that board's holds; unsaid, back
server.BOARDS.decide("aaaa00000012", "confirm", "tb1-full", by="ed")
assert server.capture_board("aaaa00000012") == {"id": "tb1", "name": "Tension Board 1", "variant": "tb1-full"}
assert server.make_gym("bbbb00000012", force=True) is True
rec12 = gyms.record(server.MESHES / "bbbb00000012")
assert all(h["lib"] is None and h["board"]["family"] == "tb1" and h["board"]["lib"] for h in rec12["holds"]), rec12["holds"][0]
assert holdlib.Library(server.GYMS / g12["id"]).holds == [] and len(holdlib.Library(gyms.board_dir(server.BOARD_LIBS, "tb1")).holds) == 3
assert "3 of them on the Tension Board 1" in log_of("aaaa00000012") and gyms.wanted(rec12) == [], "a board's holds aren't asked for for the gym's library"
shown = server.mesh_gym("bbbb00000012")["holds"]
assert all(h["board"] == "tb1" and h["lib"] for h in shown) and all(h["glb"] is None or f"/boards/tb1/holds/{h['lib']}.glb" in h["glb"] for h in shown)
unnamed = server.board_shapes(lambda g: True).get("tb1") or {}
assert len(unnamed) == 3 and all(x["shape"] is None and x["best"]["gym"] == g12["id"] for x in unnamed.values()), "no layout: its library's models, unnamed"
assert not server.board_shapes(lambda g: False), "of gyms someone may see"
view = server.board_shapes_view("tb1", lambda g: True)
assert [x["mesh"] for x in view["meshes"]] == ["bbbb00000012"], view["meshes"]
assert len(view["shapes"]) == 3 and all(f"/boards/tb1/holds/{x['best']['lib']}.glb" in (x["best"]["glb"] or "") for x in view["shapes"]), view["shapes"][0]
# the gym's page: a board's captures alone aren't a wall of the gym's, but one of its boards
gv = server.gym_view(g12["id"], None)
assert not any("bbbb00000012" in sec["meshes"] for sec in gv["sections"]), gv["sections"]
assert gv["boards"] == [{"id": "tb1", "name": "Tension Board 1", "variants": ["Full wall"], "captures": ["bbbb00000012"], "library": True}], gv["boards"]
server.BOARDS.decide("aaaa00000012", "clear")
assert server.capture_board("aaaa00000012") is None and server.make_gym("bbbb00000012", force=True) is True
gv = server.gym_view(g12["id"], None)
assert gv["boards"] == [] and any("bbbb00000012" in sec["meshes"] for sec in gv["sections"]), "no longer a board's: a wall again"
assert len(holdlib.Library(server.GYMS / g12["id"]).holds) == 3 and holdlib.Library(gyms.board_dir(server.BOARD_LIBS, "tb1")).holds == []
# a capture not said to be a board, of holds in a board's library (shared by every gym): it's that board, by itself,
# even at another gym; one of other holds isn't
server.BOARDS.decide("aaaa00000012", "confirm", "tb1-full", by="ed")
assert server.make_gym("bbbb00000012", force=True) is True
was_match, gyms.BOARD_MATCH = gyms.BOARD_MATCH, 2        # 3 holds here, where a real board has hundreds
try:
    capture("aaaa00000013", "bbbb00000013", w12, front(w12), {"mode": "orbit", "gym": {"name": "any", "holds": []}}, at=north(9000), created=13.0)
    assert server.project_gym("aaaa00000013")["id"] != g12["id"] and server.gym_boards(server.project_gym("aaaa00000013")["id"], "aaaa00000013")[0]["variant"] == "tb1-full"
    assert server.make_gym("bbbb00000013") is True
    rec13 = gyms.record(server.MESHES / "bbbb00000013")
    assert rec13["board_found"]["matched"] == 3 and all(h.get("board") for h in rec13["holds"]), rec13.get("board_found")
    assert server.capture_board("aaaa00000013") == {"id": "tb1", "name": "Tension Board 1", "variant": "tb1-full"} and "board: it's the Tension Board 1: Full wall" in log_of("aaaa00000013")
    assert len(holdlib.Library(gyms.board_dir(server.BOARD_LIBS, "tb1")).holds) == 3, "the same holds, one library for both gyms"
    capture("aaaa00000014", "bbbb00000014", w1, front(w1), {"mode": "orbit", "gym": {"name": "any", "holds": []}}, at=north(12000), created=14.0)
    assert server.make_gym("bbbb00000014") is True
    assert "board_found" not in gyms.record(server.MESHES / "bbbb00000014") and server.capture_board("aaaa00000014") is None
    assert "0 of 5 of its holds on what would be a board are in the Tension Board 1's library" in log_of("aaaa00000014"), log_of("aaaa00000014")
finally:
    gyms.BOARD_MATCH = was_match
# a capture added to another (merge_capture(): made with all its photos too): its holds are both's in the libraries, and
# the one it adds to, looked over again, gives none of its own (one hold from the same photos isn't two sightings)
capture("aaaa00000015", "bbbb00000015", w12, front(w12), {"mode": "orbit", "mesh": "bbbb00000012", "gym": {"name": "any", "holds": []}}, at=north(5000), created=15.0)
(server.PROJECTS / "aaaa00000015" / server.MERGED_FILE).write_text(json.dumps({"mesh": "bbbb00000012", "project": "aaaa00000012", "photos": [], "at": 15.0}))
assert server.project_gym("aaaa00000015")["id"] == g12["id"] and server.merged_projects("aaaa00000015") == ["aaaa00000012"]
server.BOARDS.decide("aaaa00000015", "confirm", "tb1-full", by="ed")
assert server.make_gym("bbbb00000015") is True
gyms_idle(120)
rec12 = gyms.record(server.MESHES / "bbbb00000012")
assert rec12["spoken_for"] == "bbbb00000015" and not any(h["board"]["lib"] for h in rec12["holds"]), rec12.get("spoken_for")
assert "mesh bbbb00000015 was made with all of its photos" in log_of("aaaa00000012")
had = {i["mesh"] for e in holdlib.Library(gyms.board_dir(server.BOARD_LIBS, "tb1")).holds for i in e["instances"]}
assert "bbbb00000015" in had and "bbbb00000012" not in had, had
assert server.gym_spoken_for("aaaa00000015", gyms.get(server.GYMS, g12["id"])) is None
# a gym's captures of one board meshed all together (want_board_joint()): those no other was meshed with, once the newest
# is BOARD_JOINT_WAIT old; that mesh then speaks for every one of them
capture("aaaa00000016", "bbbb00000016", w12, front(w12), {"mode": "orbit", "gym": {"name": "any", "holds": []}}, at=north(5000), created=16.0)
assert server.project_gym("aaaa00000016")["id"] == g12["id"]
server.BOARDS.decide("aaaa00000016", "confirm", "tb1-full", by="ed")
assert server.make_gym("bbbb00000016") is True
assert server.want_board_joint(g12["id"], "tb1-full", now=16.0 + 60) is None, "too soon after the newest"
server._joints_due["at"] = 0
due = server.board_joints_due()     # for the projects' list: when (the list said only "done" meanwhile, Dec 11)
assert set(due) == {"aaaa00000015", "aaaa00000016"} and due["aaaa00000016"] == {"at": 16.0 + server.BOARD_JOINT_WAIT, "joint": None, "new": 2}, due
joint = server.want_board_joint(g12["id"], "tb1-full", now=16.0 + server.BOARD_JOINT_WAIT + 1)
assert joint and server.board_joint_of(g12["id"], "tb1-full") == joint and server.capture_board(joint)["variant"] == "tb1-full"
jrec = json.loads((server.PROJECTS / joint / server.CAPTURE_FILE).read_text())
assert jrec["mesh"] == "bbbb00000016" and jrec["also"] == ["bbbb00000015"], jrec
assert server.q("SELECT status FROM projects WHERE id=?", joint, one=True)["status"] == "queued"
assert server.want_board_joint(g12["id"], "tb1-full", now=1e12) is None, "being meshed"
assert server.merge_capture(joint, lambda s: None) == "bbbb00000016"
assert set(server.merged_projects(joint)) == {"aaaa00000012", "aaaa00000015", "aaaa00000016"}
assert sorted(p.name for p in (server.PROJECTS / joint / "photos").iterdir()) == sorted(c["name"] for c in front(w12))
write_mesh(server.MESHES / "bbbb00000017", w12)
(server.MESHES / "bbbb00000017" / "cameras.json").write_text(json.dumps(front(w12)))
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", "bbbb00000017", "joint", "mesh.glb", f"project:{joint}", 17.0, write=True)
server.q("UPDATE projects SET status='done', mesh_id=? WHERE id=?", "bbbb00000017", joint, write=True)
assert server.make_gym("bbbb00000017") is True
gyms_idle(120)
for x in ("bbbb00000012", "bbbb00000015", "bbbb00000016"):
    assert gyms.record(server.MESHES / x).get("spoken_for") == "bbbb00000017", (x, gyms.record(server.MESHES / x).get("spoken_for"))
had = {i["mesh"] for e in holdlib.Library(gyms.board_dir(server.BOARD_LIBS, "tb1")).holds for i in e["instances"]}
assert {"bbbb00000012", "bbbb00000015", "bbbb00000016"}.isdisjoint(had) and "bbbb00000017" in had, had
assert server.want_board_joint(g12["id"], "tb1-full", now=1e12) is None, "it has them all"
assert not server.board_joints_due(), "none waiting: it was asked again once the joint was queued"
told = {m["mesh"]: m["joint"] for m in server.board_shapes_view("tb1", lambda gid: True)["meshes"]}
assert told.get("bbbb00000017") is True and not any(v for k, v in told.items() if k != "bbbb00000017"), told
assert server.board_detail_holds("bbbb00000016") is None, "spoken for: its holds are the joint mesh's to mesh in detail"
import holddetail  # noqa: E402
dd = server.MESHES / "bbbb00000017" / server.DETAIL_DIR
dd.mkdir()
holddetail.write_ply(dd / "F7.ply", np.array([[0.0, 0.0, 0.0], [0.01, 0.0, 0.0], [0.0, 0.01, 0.0]]), np.array([[0, 1, 2]]))
(dd / "details.json").write_text(json.dumps({"mesh": "bbbb00000016", "holds": [{"id": "F7", "p": [0.0, 0.0, 0.0], "status": "tied"}]}))
assert server.board_details("bbbb00000017") is None, "another mesh's"
(dd / "details.json").write_text(json.dumps({"mesh": "bbbb00000017", "holds": [{"id": "F7", "p": [0.0, 0.0, 0.0], "status": "tied"},
                                                                                {"id": "F8", "p": [1.0, 0.0, 0.0], "status": "untied"}]}))
got = server.board_details("bbbb00000017")
assert len(got) == 1 and got[0]["F"].shape == (1, 3) and got[0]["p"] == [0.0, 0.0, 0.0], got
server.gym_forget("bbbb00000017")
gyms_idle(120)
assert gyms.record(server.MESHES / "bbbb00000015").get("spoken_for") is None and gyms.record(server.MESHES / "bbbb00000012").get("spoken_for") == "bbbb00000015"
# it gone, the one it added to gives its holds again
server.gym_forget("bbbb00000015")
gyms_idle(120)
assert not gyms.record(server.MESHES / "bbbb00000012").get("spoken_for")
had = {i["mesh"] for e in holdlib.Library(gyms.board_dir(server.BOARD_LIBS, "tb1")).holds for i in e["instances"]}
assert "bbbb00000012" in had and "bbbb00000015" not in had, had
# which panels are the board: the one most holds are on, one in its plane, and a kickboard below it; not a wall beside it or the floor
import gymwall  # noqa: E402
lean = math.radians(40.0)
nb = np.array([0.0, -math.sin(lean), math.cos(lean)])
ub, vb = np.array([1.0, 0.0, 0.0]), np.cross(nb, np.array([1.0, 0.0, 0.0]))
full = np.ones((20, 50), bool)
pan = [gymwall.Panel(np.array([0.0, 1.5, 0.0]), nb, full, -1.25, -0.5, 2.5, u=ub, v=vb),                                        # the board, 2.5 m by 1 m
       gymwall.Panel(np.array([0.0, 1.5, 0.0]) + vb * 1.3 + nb * 0.02, nb, full, -1.25, -0.5, 2.5, u=ub, v=vb),                    # more of it, above
       gymwall.Panel(np.array([0.0, 1.5, 0.0]) - 0.5 * vb - np.array([0.0, 0.25, 0.0]), np.array([0.0, 0.0, 1.0]), np.ones((8, 50), bool), -1.25, -0.2, 1.0),  # its kickboard
       gymwall.Panel(np.array([2.5, 1.5, 0.0]), np.array([-1.0, 0.0, 0.0]), full, -1.25, -0.5, 2.5),                              # a wall beside it
       gymwall.Panel(np.array([0.0, 0.0, 1.5]), np.array([0.0, 1.0, 0.0]), full, -1.25, -0.5, 2.5)]                               # the floor
fake = lambda i: type("H", (), {"panel": i})()  # noqa: E731
assert gyms.board_panels(pan, [fake(0)] * 5 + [fake(1)] * 2 + [fake(3)] * 3 + [fake(4)]) == {0, 1, 2}
assert gyms.board_panels(pan, [fake(4)]) == set() and gyms.board_panels(pan, []) == set()
# where the holds being captured are in each photo, by the phone's tracking (w first in its turns): beside the people masks, for the mesher
p9 = server.PROJECTS / "aaaa00000009"
(p9 / "photos").mkdir(parents=True)
(p9 / "photos" / "a.jpg").write_bytes(b"x")
cap9 = {"mode": "holds", "marked": [{"id": "g1", "s": "s1", "p": [0.2, 0.0, 2.0]}, {"id": "g2", "s": "s2", "p": [0.0, 0.0, 2.0]}],
        "gym": {"holds": [{"id": "g1", "r_m": 0.1}]}}
blob9 = {"ar": {"s": "s1", "p": [0.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0]}, "k": {"fx": 1000.0, "fy": 1000.0, "cx": 540.0, "cy": 960.0}}
assert phonedata.hold_discs(cap9, {"a.jpg": blob9}) == {"a.jpg": [[640.0, 960.0, 350.0]]}, "only of the photo's own spell of tracking"
half = math.sqrt(0.5)
turned = {**blob9, "ar": {**blob9["ar"], "q": [half, 0.0, half, 0.0]}}       # turned to look along +x
assert phonedata.hold_discs({**cap9, "marked": [{"id": "g1", "s": "s1", "p": [2.0, 0.0, -0.2]}]}, {"a.jpg": turned}) == {"a.jpg": [[640.0, 960.0, 350.0]]}
assert phonedata.hold_discs({**cap9, "mode": "orbit"}, {"a.jpg": blob9}) == {} and phonedata.hold_discs(cap9, {"a.jpg": {"ar": {"q": [1]}}}) == {}
(p9 / server.CAPTURE_FILE).write_text(json.dumps(cap9))
was_blobs, phonedata.blobs = phonedata.blobs, lambda photos, names: {n: blob9 for n in names}
try:
    said = []
    server.mark_holds("aaaa00000009", said.append)
    server.mark_holds("aaaa00000009", said.append)
    phonedata.blobs = lambda photos, names: {}
    (server.PROJECTS / "aaaa00000010" / "photos").mkdir(parents=True)
    (server.PROJECTS / "aaaa00000010" / server.CAPTURE_FILE).write_text(json.dumps(cap9))
    server.mark_holds("aaaa00000010", said.append)
    (server.PROJECTS / "aaaa00000011" / "photos").mkdir(parents=True)
    (server.PROJECTS / "aaaa00000011" / server.CAPTURE_FILE).write_text(json.dumps({**cap9, "mode": "orbit"}))
    server.mark_holds("aaaa00000011", said.append)
finally:
    phonedata.blobs = was_blobs
assert json.loads((server.PROJECTS / "aaaa00000010" / "masks" / "holds.json").read_text()) == {}, "said even where none is found"
assert not (server.PROJECTS / "aaaa00000011" / "masks").exists(), "only of a capture of holds"
assert json.loads((p9 / "masks" / "holds.json").read_text()) == {"a.jpg": [[640.0, 960.0, 350.0]]} and len(said) == 1, said

# ---- a capture too big to look over on the server: its walls and holds on a machine (run_gym_look(), remote_job.py
# --task gymlook), the rest of its look-over here once they've come
import contextlib  # noqa: E402
import io  # noqa: E402
import shutil  # noqa: E402

import meshclean  # noqa: E402
import remote_job  # noqa: E402

w20 = wall(spots, size=(2.0, 1.6), seed=20, noise_m=0.0015)
capture("aaaa00000020", "bbbb00000020", w20, front(w20), {"gym": {"name": "green", "holds": []}, "mode": "orbit"})
assert server.project_gym("aaaa00000020")
sent = []


def machine(kind, files, args, label, log, version=None, same=None, mem_gb=0.0, **kw):
    """A machine: remote_job.gymlook_task() on what it was sent, in a job folder of its own."""
    sent.append({"kind": kind, "files": sorted(files), "label": label, "version": version, "mem_gb": mem_gb, "same": same})
    job = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    for key, f in files.items():
        (job / key).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, job / key)
    (job / "task.json").write_text(json.dumps(args))
    was = meshclean.READ_MOST
    meshclean.READ_MOST = None      # a machine's: no ceiling
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            assert remote_job.gymlook_task(job, log) == 0
    finally:
        meshclean.READ_MOST = was
    return {}, job


was_task, was_most, was_look = server.MACHINES.task, meshclean.READ_MOST, gyms.LOOK_FACES
server.MACHINES.task, meshclean.READ_MOST, gyms.LOOK_FACES = machine, 2**40, gyms.mesh_faces(server.MESHES / "bbbb00000020") // 4
try:
    assert server.make_gym("bbbb00000020") is False, "not here: asked of a machine"
    assert server._gymlooks.get_nowait() == "bbbb00000020" and "too many to look over on the server: on a machine" in log_of("aaaa00000020")
    assert server.make_gym("bbbb00000020") is False and server._gymlooks.empty(), "asked once"
    assert server.run_gym_look("bbbb00000020", *server._gymlook_wanted["bbbb00000020"]) is False
    assert sent[-1]["kind"] == "gymlook" and sent[-1]["version"] == server.GYMLOOK_SCRIPT and sent[-1]["mem_gb"] > 1 and sent[-1]["same"]
    assert "mesh/mesh.glb" in sent[-1]["files"] and f"mesh/{gyms.LOOK_DIR}/prior.npz" in sent[-1]["files"], sent[-1]["files"]
    sys.path.insert(0, str(ROOT / "worker"))
    import bouldermesh_worker  # noqa: E402
    assert all(pathlib.Path(f).parts[0] in bouldermesh_worker.INPUTS for f in sent[-1]["files"]), "only what the worker script takes"
    assert (server.MESHES / "bbbb00000020" / gyms.LOOK_DIR / gyms.LOOK_JSON).is_file() and "looked over on a machine" in log_of("aaaa00000020")
    server._gymlook_wanted.pop("bbbb00000020")
    assert server.make_gym("bbbb00000020", force=True) is True
    rec20 = gyms.record(server.MESHES / "bbbb00000020")
    assert len(rec20["holds"]) == 5 and all(h["colour"]["name"] == "green" for h in rec20["holds"]), rec20["holds"]
    n = len(sent)
    os.utime(server.MESHES / "bbbb00000020" / "mesh.glb", ns=(5, 5))     # its mesh changed: what came back is of the mesh before
    assert server.make_gym("bbbb00000020", force=True) is False and server._gymlooks.get_nowait() == "bbbb00000020" and len(sent) == n
    server._gymlook_wanted.pop("bbbb00000020")
    meshclean.READ_MOST = None      # a machine's own server, or a test's: looked over where it is
    assert not server.gym_look_far("bbbb00000020") and server.make_gym("bbbb00000020", force=True) is True and len(sent) == n
    keep = ("id", "at", "p", "r_m", "h_m", "seen", "open", "marked", "colour", "full")      # (not new: the first made them)
    here20 = gyms.record(server.MESHES / "bbbb00000020")
    a20, b20 = [{k: h.get(k) for k in keep} for h in here20["holds"]], [{k: h.get(k) for k in keep} for h in rec20["holds"]]
    assert a20 == b20, ("the same as looked over here", [(x, y) for x, y in zip(a20, b20) if x != y])
finally:
    server.MACHINES.task, meshclean.READ_MOST, gyms.LOOK_FACES = was_task, was_most, was_look
print("looked over on a machine OK")

print("ok")
