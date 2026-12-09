#!/usr/bin/env python3
"""What the phone apps are given of a mesh (captureplan.py), and what a mesh learns from the photos they take
(phonedata.py): offline, on a made-up rock."""
from __future__ import annotations

import json
import math
import os
import pathlib
import struct
import sys
import shutil
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-capture-"))
os.environ["DATA_DIR"] = str(tmp)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
import beta  # noqa: E402
import captureplan  # noqa: E402
from capture_fixture import camera, cameras, wall  # noqa: E402
import orientation  # noqa: E402
import phonedata  # noqa: E402
import scale  # noqa: E402

rng = np.random.default_rng(7)


# --- a wall of rock: part of a cylinder 2 units in radius and 3 tall, facing +Z, open at its sides and top -------------
V, F = wall()
C, N, area = captureplan.geometry(V, F)
assert float((N * C * [1, 0, 1]).sum(axis=1).min()) > 0, "its faces face outward"
cams = cameras()
best, views = captureplan.coverage(C, N, cams)
front = np.abs(np.arctan2(C[:, 0], C[:, 2])) < 0.4
assert np.isfinite(best[front]).all() and views[front].min() >= 2, "what faces the cameras is seen, from more than one direction"
# 4 units off, 3000 pixels of focal length: about 1.3 thousandths of a unit a pixel, more where it's seen at a slant
assert 0.0011 < float(np.median(best[front])) < 0.0018, float(np.median(best[front]))
behind = [camera("back.jpg", [0, 1.5, -6], [0, 1.5, 0])]
assert not np.isfinite(captureplan.coverage(C, N, behind)[0]).any(), "nothing is seen from behind: its faces face away"
print("coverage OK")

holds = [{"p": [0.0, 1.0, 2.0], "role": "start", "from": "video", "climbs": ["c1"]},
         {"p": [0.02, 1.0, 2.0], "role": "start", "from": "marked", "climbs": [], "sets": ["s1"], "ids": ["0a0b0c0d"], "r_m": 0.12},  # the same hold, in a set of beta too
         {"p": [0.5, 2.2, 1.936], "role": "finish", "from": "video", "climbs": ["c1"]}]
plan, guide = captureplan.build(V, F, cams, holds, [{"id": "c1", "name": "Alpha", "grade": "V2", "view": None}], 1.2,
                                sets=[{"id": "s1", "name": "The line", "climb": "c1"}, {"id": "s2", "name": "Empty", "climb": None}])
T = plan["targets"]
kinds = {k: [t for t in T if t["kind"] == k] for k in ("patch", "hold", "edge", "view")}
assert len(kinds["hold"]) == 2 and all(t["prio"] == 3 and t["climbs"] == ["c1"] for t in kinds["hold"]), kinds["hold"]
assert all(t["have_gsd"] and t["have_views"] >= 2 for t in kinds["hold"]), kinds["hold"]
assert kinds["edge"] and all(t["out"][1] > -0.4 for t in kinds["edge"]), "its open sides and top are edges, its foot isn't"
near = [t for t in kinds["patch"] if t["prio"] == 2]
assert near and all(min(np.linalg.norm(np.array(t["p"]) - np.array(h["p"])) for h in holds) * 1.2 < 1.5 for t in near), "by a hold"
assert any(t["prio"] == 1 for t in kinds["patch"]), "the rest is rock all the same"
assert plan["frame"]["metres_per_unit"] == 1.2 and not plan["frame"]["scale_guessed"] and plan["need"]["hold"]["gsd_mm"] < plan["need"]["patch"]["gsd_mm"]
# where to photograph it from again: a few of the places its photos were taken, that between them show what they all saw
assert plan["need"]["hold"]["ladder"] == 2.0 and plan["bridge"] == {"within_m": 1.0, "deg": 20.0} and plan["v"] == 5
# its sets of beta, each with its holds among the targets; and what a capture for one of them asks of its holds
assert [t["sets"] for t in kinds["hold"]] == [["s1"], []] and plan["sets"] == [
    {"id": "s1", "name": "The line", "climb": "c1", "targets": [kinds["hold"][0]["id"]]}, {"id": "s2", "name": "Empty", "climb": None, "targets": []}], plan["sets"]
assert plan["need"]["detail"] == {"close_m": 0.15, "views": 6, "view_deg": 20.0, "ladder": 2.0, "sides_deg": 40.0, "ties": 3}
assert plan["need"]["texture"] == {"gsd_mm": 2.0, "views": 1, "facing_deg": 35.0} and plan["roles"]["start"] == "#19d23c" and set(plan["roles"]) == set(beta.ROLES)
# a hold says which holds of the sets it is (their ids outlast a plan) and how far round it is wanted in detail
assert [(t["holds"], t["detail_m"]) for t in kinds["hold"]] == [(["0a0b0c0d"], 0.12), ([], captureplan.HOLD_DETAIL_M)], kinds["hold"]
views = kinds["view"]
assert 1 <= len(views) <= captureplan.BRIDGE_MOST and all(v["from"].startswith("cap_") and v["prio"] == 2 for v in views), views
at = {c["name"]: phonedata._centre(c) for c in cams}
assert all(np.allclose(v["p"], at[v["from"]], atol=1e-4) and abs(np.linalg.norm(v["n"]) - 1) < 1e-3 and v["n"][2] < -0.8 for v in views), "where it stood, the way it looked"
assert abs(views[0]["r"] * 1.2 - 1.0) < 1e-3, "within a metre"
found = captureplan.viewpoints(C, N, area, cams, 0.0, 1.2)
assert found[0]["share"] > 0.5 and sum(v["share"] for v in found) <= 1.001 and all(a["share"] >= b["share"] for a, b in zip(found, found[1:])), found
other = next(c["name"] for c in cams if c["name"] != found[0]["name"])
assert captureplan.viewpoints(C, N, area, cams, 0.0, 1.2, rank={other: 50.0, found[0]["name"]: 1.0})[0]["name"] == other, "the better tied of two is asked for"
assert captureplan.viewpoints(C, N, area, cams, -5.0, 1.2) == [], "none from where nobody could stand: 7.8 m up"
assert captureplan.viewpoints(C, N, area, cams, -5.0, 1.2, guessed=True) == found, "unless its size is a guess: then from as high as most photos were taken"
assert captureplan.viewpoints(C, N, area, [camera("far.jpg", [0, 1.5, 30], [0, 1.5, 0])], 0.0, 1.2) == [], "nor from 34 m off"
magic, nv, nf, npatch = struct.unpack("<4sIII", guide[:16])
assert magic == b"BMG1" and (nv, nf) == (len(V), len(F)) and npatch == len(kinds["patch"])
assert len(guide) == 16 + nv * 12 + nf * 12 + nf * 2 + nf * 4 + nf
patch_of = np.frombuffer(guide, "<u2", nf, 16 + nv * 12 + nf * 12)
assert set(patch_of.tolist()) - {65535} == set(range(npatch)), "every patch has faces"
guessed, _ = captureplan.build(V, F, cams, [], [], None)
assert guessed["frame"]["scale_guessed"] and abs(guessed["frame"]["metres_per_unit"] * guessed["frame"]["size"] - captureplan.GUESS_ACROSS_M) < 1e-3
assert all(t["prio"] == 2 for t in guessed["targets"] if t["kind"] == "patch" and t["have_views"]), "no holds: what was seen matters"
big_v, big_f = captureplan.decimate(np.repeat(V, 1, axis=0), np.concatenate([F] * 1), 200)
assert len(big_f) <= 200 and big_f.max() < len(big_v)
print("plans and guides OK")

# --- the same plan and guide, as the apps' own tests read them (app/shared/src/jvmTest) ---------------------------------
# kept in the repository: if these no longer match, the format changed, and the apps have to change with it (app/FORMAT.md)
FIXTURES = ROOT / "app" / "shared" / "src" / "jvmTest" / "resources"
sent = {**plan, "made": 0, "key": "0123456789ab", "mesh": "ca" * 6, "name": "A Wall", "lat": 34.0, "lng": -116.0, "heading_deg": None,
        "guide_url": f"/api/capture/guide/{'ca' * 6}.bin?v={plan['guide']['sha1']}"}
if "--write-fixtures" in sys.argv:
    (FIXTURES / "server").mkdir(parents=True, exist_ok=True)
    (FIXTURES / "server" / "plan.json").write_text(json.dumps(sent, indent=1, sort_keys=True) + "\n")
    (FIXTURES / "server" / "guide.bin").write_bytes(guide)
assert json.loads((FIXTURES / "server" / "plan.json").read_text()) == json.loads(json.dumps(sent)) and (FIXTURES / "server" / "guide.bin").read_bytes() == guide, \
    "a plan or guide isn't what the apps' tests have: if the format was meant to change, run this with --write-fixtures and change the apps"
# and what the apps write, as their tests check they still do: a photo's readings and a capture's record
theirs = phonedata.parse((FIXTURES / "app" / "shot.txt").read_text())
assert theirs["v"] == 1 and theirs["ar"] == {"s": "a", "p": [1.0, 2.0, 3.0], "q": [1.0, 0.0, 0.0, 0.0], "track": "normal", "span": None, "paused": None}, theirs
assert theirs["gps"]["acc"] == 3.0 and theirs["down_src"] == "ar" and theirs["k"]["fx"] == 3000.0 and theirs["q"]["ok"] is True, theirs
assert phonedata.down(theirs) and abs(phonedata.down(theirs)[1] - 0.98 / math.hypot(0.98, 0.2)) < 1e-9
sent_record = json.loads((FIXTURES / "app" / "capture.json").read_text())
assert sent_record["mesh"] == "ca" * 6 and sent_record["shots"][0]["name"] == "cap_k1_001.jpg" and sent_record["shots"][0]["blob"] == theirs, sent_record
# a gym climb's holds, found by their colour, go in a set named after it
assert beta.capture_set_name(sent_record) == "Yellow climb (gym)" and beta.capture_set_name({"gym": None}) == beta.CAPTURE_SET_NAME
assert any(m["id"] == "g1" for m in sent_record["marked"]) and sent_record["gym"]["holds"][0]["r_m"] == 0.06, sent_record["gym"]
print("what the apps read and write OK")

# --- a photo's readings, in its own file --------------------------------------------------------------------------------
photos = tmp / "photos"
photos.mkdir()


def save(name: str, blob: dict | None, code: bytes = b"ASCII\0\0\0") -> pathlib.Path:
    exif = Image.Exif()
    if blob is not None:
        exif.get_ifd(phonedata.EXIF_IFD)[phonedata.USER_COMMENT] = code + phonedata.MARK + json.dumps(blob).encode()
    Image.new("RGB", (64, 48), (90, 90, 90)).save(photos / name, exif=exif)
    return photos / name


p = save("cap_000.jpg", {"v": 1, "down": [0.0, 0.98, 0.2], "ar": {"s": "a", "p": [1, 2, 3]}})
assert phonedata.read(p)["ar"]["p"] == [1, 2, 3] and phonedata.read(save("plain.jpg", None)) is None
assert phonedata.parse("BMSH1:{\"down\": [0, 1, 0]}\0\0") == {"down": [0, 1, 0]} and phonedata.parse(b"BMSH1:not json") is None
assert phonedata.parse(b"UNICODE\0" + 'BMSH1:{"down": [0, 1, 0]}'.encode("utf-16-le")) == {"down": [0, 1, 0]}, "a comment written two bytes a character"
r = orientation.reading(p)
assert r["from"] == "app" and abs(np.linalg.norm(r["down"]) - 1) < 1e-9 and abs(r["pitch"] + math.degrees(math.asin(0.2 / math.hypot(0.98, 0.2)))) < 0.01, r
assert phonedata.down({"down": [0, 0, 0]}) is None and phonedata.down({"down": "x"}) is None and orientation.reading(photos / "plain.jpg") is None
print("readings in photos OK")

# --- how big: the phone's own places against the model's ---------------------------------------------------------------
true_scale, turn = 1.3, 0.7
Ry = np.array([[math.cos(turn), 0, math.sin(turn)], [0, 1, 0], [-math.sin(turn), 0, math.cos(turn)]])
ring = [camera(f"cap_{i:03d}.jpg", [5 * math.sin(a), 1.2 + 0.3 * math.sin(3 * a), 5 * math.cos(a)], [0, 1.5, 0]) for i, a in enumerate(np.linspace(-1.2, 1.2, 14))]
blobs = {}
for i, cam in enumerate(ring):
    c = phonedata._centre(cam)
    blobs[cam["name"]] = {"t": 1000.0 + 12 * i, "ar": {"s": "one", "p": list(true_scale * Ry @ c + [3, 0.1, -2] + rng.normal(0, 0.01, 3)), "track": "normal"}}
blobs[ring[4]["name"]]["ar"]["p"] = [9.0, 9.0, 9.0]      # tracking that jumped
blobs[ring[9]["name"]]["ar"]["track"] = "limited"        # and one it said not to trust
(est,) = phonedata.scale_estimates(ring, blobs)
assert abs(est["metres_per_unit"] / true_scale - 1) < 0.01 and est["n"] == 12 and est["of"] == 13 and est["sd"] < 0.03, est
assert phonedata.scale_estimates(ring[:3], blobs) == [], "too few"
still = {c["name"]: {"ar": {"s": "s", "p": [0.01 * i, 0, 0]}} for i, c in enumerate(ring)}
assert phonedata.scale_estimates(ring, still) == [], "taken from one spot: nothing to go by"
both = scale.combine([{"kind": "video", "metres_per_unit": 1.6, "sd": 0.12}, est])
assert abs(both["metres_per_unit"] / true_scale - 1) < 0.02 and both["method"] == "phone" and both["sd"] < 0.05, both
print("size from the phone's places OK")

# --- where: their GPS fixes, around it -----------------------------------------------------------------------------------
lat0, lng0, heading = 34.01, -116.16, 40.0
for cam in ring:
    c = phonedata._centre(cam) * true_scale
    h = math.radians(heading)
    east, north = c[0] * math.cos(h) - c[2] * math.sin(h), -c[0] * math.sin(h) - c[2] * math.cos(h)
    east, north = east + rng.normal(0, 1.0), north + rng.normal(0, 1.0)
    blobs[cam["name"]]["gps"] = {"lat": lat0 + math.degrees(north / phonedata.EARTH),
                                 "lng": lng0 + math.degrees(east / (phonedata.EARTH * math.cos(math.radians(lat0)))), "acc": 3.0}
blobs[ring[2]["name"]]["gps"]["lat"] += 0.001      # a fix 110 m off
where = phonedata.position(ring, blobs, true_scale)
off = math.hypot((where["lat"] - lat0) * 111320, (where["lng"] - lng0) * 111320 * math.cos(math.radians(lat0)))
assert off < 1.5 and where["n"] == 13 and where["heading_from"] == "gps", (off, where)
assert abs((where["heading_deg"] - heading + 180) % 360 - 180) < 12, where
close = {k: {**v, "gps": {**v["gps"], "lat": lat0, "lng": lng0}} for k, v in blobs.items()}
told = phonedata.position(ring, close, true_scale, north=heading)
assert told["heading_deg"] is None and told["heading_from"] == "given", "fixes all at one point say where, not which way"
assert phonedata.position(ring[:2], blobs, true_scale) is None
print("place from GPS OK")

# --- the server's: a mesh's plan made, kept, and made again when its holds change ------------------------------------------
import pipeline  # noqa: E402
import server  # noqa: E402

server.init_db()
mid = "ca" * 6
mdir = server.MESHES / mid
mdir.mkdir(parents=True)
pipeline.write_ply(mdir / "mesh.ply", [tuple(v) for v in V], [(120, 110, 100)] * len(V), [tuple(int(i) for i in f) for f in F])
(mdir / "cameras.json").write_text(json.dumps(cams))
server.q("INSERT INTO meshes(id,name,filename,source,created,lat,lng) VALUES(?,?,?,?,?,?,?)", mid, "A Wall", "mesh.ply", "project:x", 1.0,
         34.0, -116.0, write=True)
assert server.capture_plan("nosuchmesh00") is None
first = server.capture_plan(mid)
assert first["mesh"] == mid and first["name"] == "A Wall" and first["lat"] == 34.0 and first["guide_url"].endswith(first["guide"]["sha1"])
assert not [t for t in first["targets"] if t["kind"] == "hold"] and (mdir / "capture" / "guide.bin").exists()
made = (mdir / "capture" / "plan.json").stat().st_mtime_ns
assert server.capture_plan(mid)["made"] == first["made"] and (mdir / "capture" / "plan.json").stat().st_mtime_ns == made, "kept"
(mdir / "holds.json").write_text(json.dumps({"holds": [{"p": [0.0, 1.0, 2.0], "role": "start"}]}))
again = server.capture_plan(mid)
assert [t["role"] for t in again["targets"] if t["kind"] == "hold"] == ["start"] and again["made"] != first["made"], "made again with its hold"
# its cameras' own count of how well each is tied in chooses between views that show the same
assert [t["from"] for t in again["targets"] if t["kind"] == "view"] == ["cap_004.jpg"] and again["frame"]["scale_guessed"], "the one in the middle shows the most"
(mdir / "cameras.json").write_text(json.dumps([{**c, "seen": 4000 if c["name"] == "cap_001.jpg" else 40} for c in cams]))
ranked = server.capture_plan(mid)
assert [t["from"] for t in ranked["targets"] if t["kind"] == "view"][0] == "cap_001.jpg" and ranked["made"] != again["made"], "made again, from the best tied"
(mdir / "cameras.json").write_text(json.dumps(cams))
# its sets of beta are in its plan, each hold with the sets it's in, and the plan is made again when one changes
one = beta.new_set(mdir, name="Sit start", climb="c1")
beta.update_set(mdir, one["id"], {"holds": [{"p": [0.5, 2.2, 1.936], "role": "finish"}, {"p": [0.0, 1.0, 2.0], "role": "start"}]})
with_sets = server.capture_plan(mid)
assert [s["name"] for s in with_sets["sets"]] == ["Marked holds", "Sit start"] and len(with_sets["sets"][1]["targets"]) == 2, with_sets["sets"]
both = next(t for t in with_sets["targets"] if t["kind"] == "hold" and len(t["sets"]) == 2)
assert both["role"] == "start" and with_sets["made"] != ranked["made"], "the hold both sets have is one target, in both"
assert both["holds"] == [beta.hold_id([0.0, 1.0, 2.0])] and both["detail_m"] == beta.HOLD_R_M == captureplan.HOLD_DETAIL_M, both
beta.delete_set(mdir, one["id"])
print("the server's plans OK")
# what of the mesh its dense cloud measured, for the viewer's Coverage: by the guide's faces, from the cloud kept beside it
# (its points on the wall, fused from 4 photos, none in a patch of it), then from its support alone once the cloud has gone
import densecloud  # noqa: E402

assert server.capture_measured("nosuchmesh00") is None and server.capture_measured(mid) is None, "nothing kept to tell from"
grid_a, grid_y = np.meshgrid(np.arange(-1.0, 1.0, 0.005), np.arange(0.0, 3.0, 0.01), indexing="ij")
on = ~((grid_a > 0.2) & (grid_a < 0.6) & (grid_y > 1.0) & (grid_y < 2.0)).ravel()
pts = np.column_stack([2 * np.sin(grid_a.ravel()), grid_y.ravel(), 2 * np.cos(grid_a.ravel())])[on].astype(np.float32)
densecloud.save(mdir / densecloud.FILE, densecloud.Cloud(pts, np.full(len(pts), 4, np.uint8), np.tile(np.arange(4, dtype=np.uint32), len(pts)),
                                                         np.ones(4 * len(pts), np.float32), [c["name"] for c in cams[:4]]))
got = server.capture_measured(mid)
blob = got.read_bytes()
gV, gF, _, _ = captureplan.read_guide((mdir / "capture" / "guide.bin").read_bytes())
assert got == mdir / "capture" / "measured.bin" and blob[:4] == b"BMM1" and struct.unpack("<I", blob[4:8])[0] == len(gF) == len(blob) - 8
tenths = np.frombuffer(blob, np.uint8, offset=8)
mids = gV[gF].mean(axis=1)
at_a, at_y = np.arctan2(mids[:, 0], mids[:, 2]), mids[:, 1]
inside = (at_a > 0.33) & (at_a < 0.47) & (at_y > 1.3) & (at_y < 1.7)
outside = (at_a < 0.0) | (at_a > 0.8) | (at_y < 0.7) | (at_y > 2.3)
assert inside.sum() >= 2 and (tenths[inside] == 0).all(), "no points there: the mesh's surface in the patch is a guess"
assert (tenths[outside] == 40).all(), f"4 photos' points everywhere else: {np.unique(tenths[outside])}"
assert (mdir / densecloud.SUPPORT).is_file(), "the cloud's support, kept for when the cloud is offloaded"
made = got.stat().st_mtime_ns
assert server.capture_measured(mid).stat().st_mtime_ns == made, "kept"
(mdir / densecloud.FILE).unlink()
assert server.capture_measured(mid).read_bytes() == blob and got.stat().st_mtime_ns == made, "still there with the cloud gone"
(mdir / "capture" / "measured.json").unlink()
assert server.capture_measured(mid).read_bytes() == blob, "and made again from the support alone"
print("what the dense cloud measured OK")
# what the viewer fetches of a mesh, for the apps to keep for viewing it with no signal
off = server.offline_bundle(mid)
urls = [f["url"] for f in off["files"]]
assert urls[0] == f"/m/{mid}" and any(u.startswith("/static/app.") and u.endswith(".js") for u in urls), urls
assert "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js" in urls and any(u.endswith("/loaders/GLTFLoader.js") for u in urls), urls
assert all(f.get("lib") for f in off["files"] if f["url"].startswith("https://")) and "/api/meshes" in urls and f"/api/meshes/{mid}/cleanup" in urls
whole = next(f for f in off["files"] if f["url"] == f"/meshes/{mid}/mesh.ply?v={off['v']}")
assert whole["bytes"] == (mdir / "mesh.ply").stat().st_size and off["bytes"] == {"plain": whole["bytes"], "textured": whole["bytes"]}, off["bytes"]
assert f"/api/meshes/{mid}/beta" in urls, "its beta, to show with no signal"
assert not {"/api/projects", "/api/jobs"} & set(urls), "what's slow, and not the viewer's"
assert server.offline_bundle("0" * 12) is None
print("what the viewer fetches OK")
# whether a phone's copy of a mesh is as the server has it: its plan's key, which changes with its holds; a rebuild's mesh
plan_now = server.capture_plan(mid)
assert server.capture_fresh([mid], None) == {mid: {"key": plan_now["key"]}}, "as the phone's plan has it"
time.sleep(0.01)
beta.delete_set(mdir, beta.new_set(mdir, name="Gone again")["id"])
assert server.capture_fresh([mid], None)[mid]["key"] != plan_now["key"], "its beta changed: the phone's copy is older"
assert server.capture_fresh([mid], None)[mid]["key"] == server.capture_plan(mid)["key"], "and getting it again catches up"
new_mid = "cb" * 6
(server.MESHES / new_mid).mkdir()
(server.MESHES / new_mid / "cameras.json").write_text(json.dumps(cams))
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", new_mid, "A Wall again", "mesh.ply", "project:y", 2.0, write=True)
server.q("UPDATE meshes SET replaced_by=? WHERE id=?", new_mid, mid, write=True)
got = server.capture_fresh([mid, "0" * 12, "x"], None)
assert got == {mid: {"newer": new_mid, "newer_name": "A Wall again"}, "0" * 12: {"gone": True}, "x": {"gone": True}}, got
server.q("UPDATE meshes SET replaced_by=NULL WHERE id=?", mid, write=True)
server.q("DELETE FROM meshes WHERE id=?", new_mid, write=True)
shutil.rmtree(server.MESHES / new_mid)
print("whether a phone's copy is current OK")

# --- the server's: the meshes a capture can add to, and a capture meshed together with the photos of the one it adds to ----
(row,) = server.capture_meshes()
assert row["id"] == mid and row["name"] == "A Wall" and row["holds"] == 1 and row["climbs"] == [], row
server.q("INSERT INTO climbs(id,source,source_id,name,grade,created) VALUES('c1','test','1','Alpha','V2',1.0)", write=True)
server.link_mesh(mid, "c1", None)
assert server.capture_meshes()[0]["climbs"] == ["Alpha V2"]
theirs, mine = "aa" * 6, "bb" * 6
for pid, names in ((theirs, ["mp_1.jpg", "yt_abc_0001.jpg", "notes.txt"]), (mine, ["cap_k1_001.jpg", "cap_k1_002.jpg", "cap_k1_003.jpg"])):
    (server.PROJECTS / pid / "photos").mkdir(parents=True)
    for n in names:
        if n.endswith(".jpg"):
            Image.new("RGB", (32, 24), (80, 80, 80)).save(server.PROJECTS / pid / "photos" / n)
        else:
            (server.PROJECTS / pid / "photos" / n).write_text("not a photo")
    server.q("INSERT INTO projects(id,name,created,kind) VALUES(?,?,?,'user')", pid, pid, 1.0, write=True)
(server.PROJECTS / theirs / "masks").mkdir()
(server.PROJECTS / theirs / "masks" / "mp_1.jpg.png").write_bytes(b"mask")
(server.PROJECTS / theirs / "sources.json").write_text(json.dumps({"files": [{"file": "mp_1.jpg", "source": "mountainproject", "url": "https://example.org/1"}]}))
server.q("UPDATE meshes SET source=? WHERE id=?", f"project:{theirs}", mid, write=True)
said = []
assert server.merge_capture(mine, said.append) is None and not said, "no record: not a capture"
(server.PROJECTS / mine / server.CAPTURE_FILE).write_text(json.dumps({"mesh": "0123456789ab", "shots": []}))
assert server.merge_capture(mine, said.append) is None and "on their own" in said[-1], "a mesh that's gone: meshed on its own"
(server.PROJECTS / mine / server.CAPTURE_FILE).write_text(json.dumps({"mesh": mid, "shots": []}))
assert server.merge_capture(mine, said.append) == mid, said
now = sorted(f.name for f in (server.PROJECTS / mine / "photos").iterdir())
assert now == ["cap_k1_001.jpg", "cap_k1_002.jpg", "cap_k1_003.jpg", "mp_1.jpg", "yt_abc_0001.jpg"], now
assert (server.PROJECTS / mine / "masks" / "mp_1.jpg.png").read_bytes() == b"mask"
merged = json.loads((server.PROJECTS / mine / server.MERGED_FILE).read_text())
assert merged["mesh"] == mid and merged["project"] == theirs and merged["photos"] == ["mp_1.jpg", "yt_abc_0001.jpg"], merged
came = {f["file"]: f for f in json.loads((server.PROJECTS / mine / "sources.json").read_text())["files"]}
assert came["mp_1.jpg"]["url"] == "https://example.org/1" and came["yt_abc_0001.jpg"]["source"] == "youtube", came
assert "3 photos taken with the app" in said[-1] and "2 photos of that mesh's" in said[-1], said[-1]
Image.new("RGB", (32, 24), (80, 80, 80)).save(server.PROJECTS / theirs / "photos" / "mp_2.jpg")
assert server.merge_capture(mine, said.append) == mid and "1 joined just now" in said[-1], said[-1]
assert json.loads((server.PROJECTS / mine / server.MERGED_FILE).read_text())["photos"] == ["mp_1.jpg", "mp_2.jpg", "yt_abc_0001.jpg"]
new_mid = "cb" * 6
(server.MESHES / new_mid).mkdir()
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", new_mid, "A Wall (capture)", "mesh.ply", f"project:{mine}", 2.0, write=True)
server.link_capture(new_mid, mid, said.append)
(link,) = server.q("SELECT climb_id, note FROM mesh_links WHERE mesh_id=?", new_mid)
assert link["climb_id"] == "c1" and link["note"] == f"{server.CAPTURE_LINK} {mid}", link
assert server.q("SELECT lat, lng FROM meshes WHERE id=?", new_mid, one=True) == {"lat": 34.0, "lng": -116.0}, "where the mesh it adds to is, until its photos say"
assert server.q("SELECT replaced_by FROM meshes WHERE id=?", mid, one=True)["replaced_by"] is None, "the mesh added to stays"
# how the app found which way is down goes into the mesh's orientation report
assert server.keep_capture_level(new_mid, theirs) is None, "no record: not a capture"
orientation.save(server.MESHES / new_mid, {"method": "iphone", "iphone": {"status": "used"}})
(server.PROJECTS / mine / server.CAPTURE_FILE).write_text(json.dumps({
    "mesh": mid, "shots": [{"kept": True}, {"kept": False}, {"kept": True}], "down_agree_deg": 0.2345,
    "level": {"down": [0.01, -0.9999, 0.0], "tilt_deg": 0.5731, "offset": [0, 0.1, 0.2], "offset_deg": 1.31, "spread_deg": 0.1249, "sectors": 12, "samples": 300}}))
kept = server.keep_capture_level(new_mid, mine, said.append)
old_turn = {"tilt_deg": 0.57, "offset_deg": 1.31, "spread_deg": 0.12, "expected_deg": None, "axis_tilt_deg": None, "limit_deg": None, "sectors": 12, "s": None}
assert kept == {"photos": 2, "device": None, "app": None, "turn": old_turn, "turns": [old_turn], "down_agree_deg": 0.23}, kept
assert orientation.load(server.MESHES / new_mid)["capture"] == kept and "12 directions agree to 0.12°" in said[-1], said[-1]
# a record of v 6: a turn in each of two spells (a capture carried on), the surer taken as "turn"
lv = {"down": [0.0, -1.0, 0.0], "offset": [0, 0, 0], "offset_deg": 1.0, "sectors": 12, "samples": 300}
(server.PROJECTS / mine / server.CAPTURE_FILE).write_text(json.dumps({"mesh": mid, "shots": [], "levels": [
    {**lv, "tilt_deg": 0.4, "spread_deg": 1.2, "expected_deg": 0.48, "s": "a1"}, {**lv, "tilt_deg": 0.3, "spread_deg": 0.3, "expected_deg": 0.12, "s": "a1.2"}]}))
kept = server.keep_capture_level(new_mid, mine, said.append)
assert kept["turn"]["s"] == "a1.2" and [t["s"] for t in kept["turns"]] == ["a1", "a1.2"] and "likely within 0.12°" in said[-1] and "2 turns" in said[-1], said[-1]
(server.PROJECTS / mine / server.CAPTURE_FILE).write_text(json.dumps({"mesh": mid, "shots": []}))
assert server.keep_capture_level(new_mid, mine, said.append)["turn"] is None and "no turn on the spot" in said[-1]
# and the points its tracking found are kept beside its record
points = b"BMP1" + struct.pack("<I", 2) + struct.pack("<fffH", 1.0, 2.0, 3.0, 1) + struct.pack("<fffH", -4.0, 0.5, 0.25, 2)
assert server.save_capture_points(mine, points) == ({"kept": 2}, 200) and (server.PROJECTS / mine / server.CAPTURE_POINTS_FILE).read_bytes() == points
assert server.save_capture_points(mine, points[:-3])[1] == 400 and server.save_capture_points(mine, b"nope")[1] == 400
assert server.save_capture_points("0000", points)[1] == 404
# --- the capture's mesh tied to the one it adds to: one's coordinates in the other's, from the cameras they share ---------
import frames  # noqa: E402
from capture_fixture import quat  # noqa: E402


def moved(cam: dict, s: float, R, t) -> dict:
    """The same camera in coordinates x' = s R x + t."""
    Rc = frames._rotation(cam["q"]) @ R.T
    return {**cam, "q": quat(Rc), "t": list(-Rc @ (s * R @ phonedata._centre(cam) + t))}


turn = 0.4
R_true = np.array([[math.cos(turn), 0, math.sin(turn)], [0, 1, 0], [-math.sin(turn), 0, math.cos(turn)]]) @ \
    np.array([[1, 0, 0], [0, math.cos(0.12), -math.sin(0.12)], [0, math.sin(0.12), math.cos(0.12)]])       # turned, and tipped 6.9 degrees
s_true, t_true = 1.7, np.array([3.0, -0.5, 2.0])
theirs_cams = cams + [camera("only_old.jpg", [1, 1, 6], [0, 1.5, 0])]
mine_cams = [moved(c, s_true, R_true, t_true) for c in cams] + [camera("cap_k1_001.jpg", [0, 1, 9], [0, 1.5, 0])]
mine_cams[2] = {**mine_cams[2], "t": [9.0, 9.0, 9.0]}      # a photo one of the two placed wrongly
found = frames.tie(theirs_cams, mine_cams)
assert found["status"] == "tied" and found["shared"] == 8 and found["of_shared"] == 9, found
assert abs(found["scale"] - s_true) < 1e-5 and np.allclose(found["rot"], R_true, atol=1e-6) and np.allclose(found["shift"], t_true, atol=1e-4), found
assert abs(found["tilt_deg"] - math.degrees(0.12)) < 0.01 and found["rms"] < 1e-4 and found["rot_deg"] > 20, found
assert np.allclose(frames.apply(found, [1, 2, 3]), s_true * R_true @ [1, 2, 3] + t_true, atol=1e-4) and np.allclose(frames.back(found, frames.apply(found, [1, 2, 3])), [1, 2, 3], atol=1e-5)
line = [camera(f"l{i}.jpg", [i, 1.5, 6], [0, 1.5, 0]) for i in range(5)]      # cameras in a line say the turn all the same, by how they look
inline = frames.tie(line, [moved(c, s_true, R_true, t_true) for c in line])
assert np.allclose(inline["rot"], R_true, atol=1e-6) and abs(inline["scale"] - s_true) < 1e-5, inline
assert frames.tie(cams[:3], mine_cams)["status"] == "untied"
(server.MESHES / new_mid / "cameras.json").write_text(json.dumps(mine_cams))
beta.save_holds(mdir, [{"p": [0.0, 1.0, 2.0], "role": "start"}, {"p": [0.5, 2.2, 1.936], "role": "finish"}])
(mdir / "views.json").write_text(json.dumps({"climbs": {"c1": {"eye": [0, 1.5, 6], "target": [0, 1.5, 2], "photos": 3}}, "created": 1.0}))
server.link_capture(new_mid, mid, said.append)
tied = frames.load(server.MESHES / new_mid)
assert tied["of"] == mid and tied["how"] == "cameras" and tied["v"] == 1 and tied["status"] == "tied" and abs(tied["scale"] - s_true) < 1e-5, tied
assert tied["carried"] == ["1 set of beta (2 holds)", "the views of 1 climb"] and "tied to mesh" in said[-1] and "6.88° from this one's" in said[-1], said[-1]
carried = server.beta_mod.load_holds(server.MESHES / new_mid)["holds"]
assert [h["id"] for h in carried] == [beta.hold_id([0.0, 1.0, 2.0]), beta.hold_id([0.5, 2.2, 1.936])], "a hold carried to another mesh is the same hold"
assert [h["role"] for h in carried] == ["start", "finish"] and np.allclose(carried[0]["p"], s_true * R_true @ [0.0, 1.0, 2.0] + t_true, atol=1e-4), carried
assert np.allclose(json.loads((server.MESHES / new_mid / "views.json").read_text())["climbs"]["c1"]["eye"], s_true * R_true @ [0, 1.5, 6] + t_true, atol=1e-4)
row = server.q("SELECT adds_to, preferred FROM meshes WHERE id=?", new_mid, one=True)
assert row == {"adds_to": mid, "preferred": None} and server.mesh_tie(new_mid)["tilt_deg"] == tied["tilt_deg"], row
server.beta_mod.save_holds(server.MESHES / new_mid, [{"p": [1.0, 1.0, 1.0], "role": "hand"}])
server.tie_capture(new_mid, mid)
assert server.beta_mod.load_holds(server.MESHES / new_mid)["holds"][0]["role"] == "hand", "holds it has of its own are left alone"
# which of the two its climbs show first is chosen, and can be chosen back
assert server.prefer_mesh(mid) and server.q("SELECT preferred FROM meshes WHERE id=?", mid, one=True)["preferred"] > 0 and not server.prefer_mesh("0000")
assert server.prefer_mesh(mid, False) and server.q("SELECT preferred FROM meshes WHERE id=?", mid, one=True)["preferred"] is None
print("captures' meshes tied to the mesh they add to OK")

# --- what took a project's photos -----------------------------------------------------------------------------------------
assert server.note_device(mine, "Google Pixel 8", "android 0.1.0") == "Google Pixel 8"
assert server.q("SELECT device, app FROM projects WHERE id=?", mine, one=True) == {"device": "Google Pixel 8", "app": "android 0.1.0"}
exif = Image.Exif()
exif[0x010F], exif[0x0110] = "Apple", "iPhone 15 Pro"
Image.new("RGB", (32, 24), (80, 80, 80)).save(server.PROJECTS / theirs / "photos" / "upload_1.jpg", exif=exif)
plain = server.PROJECTS / theirs / "photos" / "mp_1.jpg"
assert server.note_device(theirs, photos=[plain]) is None, "a photo that doesn't say"
assert server.note_device(theirs, photos=[plain, server.PROJECTS / theirs / "photos" / "upload_1.jpg"]) == "Apple iPhone 15 Pro"
assert server.note_device(mine, photos=[server.PROJECTS / theirs / "photos" / "upload_1.jpg"]) == "Google Pixel 8", "what an app's record said stays"
(server.PROJECTS / theirs / "photos" / "upload_1.jpg").unlink()
print("what took the photos OK")
print("captures meshed with the mesh they add to OK")

# --- the server's: a mesh put where its app photos' fixes say ---------------------------------------------------------------
assert server.place_from_phone(new_mid) is None, "no size found yet: nothing to go by"
scale.save(server.MESHES / new_mid, {"status": "done", "metres_per_unit": 1.2, "phone": {"photos": 9, "position": {"lat": 34.0001, "lng": -116.0002, "acc_m": 9.0, "n": 9}}})
assert server.place_from_phone(new_mid) is None, "fixes that only say to within 9 m don't move it"
scale.save(server.MESHES / new_mid, {"status": "done", "metres_per_unit": 1.2, "phone": {"photos": 9, "position": {"lat": 34.0001, "lng": -116.0002, "acc_m": 1.4, "n": 9}}})
put = server.place_from_phone(new_mid, said.append)
assert put["was"] == [34.0, -116.0] and 20 < put["moved_m"] < 24 and "21 m from" in said[-1].replace("22 m", "21 m"), (put, said[-1])
assert server.q("SELECT lat, lng FROM meshes WHERE id=?", new_mid, one=True) == {"lat": 34.0001, "lng": -116.0002}
assert scale.load(server.MESHES / new_mid)["phone"]["placed"]["was"] == [34.0, -116.0] and server.place_from_phone(new_mid) is None, "once"
print("placed by its app photos OK")

# --- holds marked on the phone: a set of beta on the capture's mesh, and on the mesh it added to ---------------------------
yaw = 1.1
R_ar = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
s_ar, t_ar = 0.8, np.array([-2.0, 0.3, 5.0])      # the phone's world: metres, turned and shifted from the capture mesh's
ar = lambda x: [float(v) for v in s_ar * R_ar @ np.asarray(x, float) + t_ar]  # noqa: E731
truly = [moved(c, s_true, R_true, t_true) for c in cams]
for c in truly[:2] + truly[3:]:     # each photo with where the phone was (but the one the mesh misplaced, mine_cams[2])
    Image.new("RGB", (32, 24), (80, 80, 80)).save(server.PROJECTS / mine / "photos" / c["name"], exif=(lambda e: (e.get_ifd(phonedata.EXIF_IFD).__setitem__(
        phonedata.USER_COMMENT, b"ASCII\0\0\0" + phonedata.MARK + json.dumps({"v": 1, "ar": {"s": "a", "p": ar(phonedata._centre(c))}}).encode()), e)[1])(Image.Exif()))
hold_new = frames.apply(found, [0.3, 1.1, 1.98])
(server.PROJECTS / mine / server.CAPTURE_FILE).write_text(json.dumps({"mesh": mid, "shots": [], "marked": [
    {"id": "p1", "s": "a", "p": ar(hold_new), "m": [0.3, 1.1, 1.98]}, {"id": "p2", "s": "a.2", "p": [0, 0, 0]}]}))
assert server.phone_holds(new_mid, theirs) is None, "no record: nothing marked"
got = server.phone_holds(new_mid, mine, said.append, mid)
assert got["placed"] == 1 and got["of"] == 2 and [x["mesh"] for x in got["sets"]] == [new_mid, mid], got
assert "1 of the 2 holds marked on the phone" in said[-1] and "1 left out" in said[-1], said[-1]
ours = next(x for x in beta.load_sets(server.MESHES / new_mid) if x["name"] == beta.CAPTURE_SET_NAME)
assert ours["from"] == {"capture": mine} and ours["owner"] is None and ours["holds"][0]["role"] == "hand", ours
assert np.allclose(ours["holds"][0]["p"], hold_new, atol=1e-3), (ours["holds"], hold_new)
there = next(x for x in beta.load_sets(mdir) if x["name"] == beta.CAPTURE_SET_NAME)
assert np.allclose(there["holds"][0]["p"], [0.3, 1.1, 1.98], atol=1e-3), "and on the mesh it added to, where it is there"
beta.update_set(server.MESHES / new_mid, ours["id"], {"holds": [{**ours["holds"][0], "role": "start"}]})
again = server.phone_holds(new_mid, mine, None, mid)
assert [x["set"] for x in again["sets"]] == [ours["id"], there["id"]] and sum(x["name"] == beta.CAPTURE_SET_NAME for x in beta.load_sets(mdir)) == 1
assert beta.load_sets(server.MESHES / new_mid)[-1]["holds"][0]["role"] == "start", "asked again: the set as its owner left it"
beta.delete_set(mdir, there["id"])
print("holds marked on the phone OK")

# --- whose its photos are: a capture's, under the licence its record gives, credited as it says ---------------------------
import policy  # noqa: E402
import provenance  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    pdir, mdir2 = pathlib.Path(tmp) / "p", pathlib.Path(tmp) / "m"
    pdir.mkdir(), mdir2.mkdir()
    (mdir2 / "cameras.json").write_text(json.dumps([{"name": "cap_001.jpg"}, {"name": "mine.jpg"}, {"name": "mountainproject_1.jpg"}]))
    (pdir / "capture.json").write_text(json.dumps({"licence": "CC-BY-4.0", "credit": "A. Climber", "shots": [{"name": "cap_001.jpg"}, {"name": "cap_002.jpg"}]}))
    got = {x["file"]: x for x in provenance.save(mdir2, pdir)["photos"]}
    assert got["cap_001.jpg"] == {"file": "cap_001.jpg", "source": "upload", "license": "CC-BY-4.0", "credit": "A. Climber"}, got
    assert got["mine.jpg"]["license"] == "the user's own photo" and "credit" not in got["mine.jpg"] and got["mountainproject_1.jpg"]["license"] is None
    assert policy.permitted(got["cap_001.jpg"]) and not policy.permitted(got["mountainproject_1.jpg"])
    up = next(x for x in provenance.summary(provenance.load(mdir2))["sources"] if x["source"] == "upload")
    assert up["credits"] == ["A. Climber"] and up["licenses"] == {"CC-BY-4.0": 1, "the user's own photo": 1}, up
    (pdir / "capture.json").write_text(json.dumps({"shots": [{"name": "cap_001.jpg"}]}))
    assert provenance.captured(pdir) == {}, "a record from before captures said: as any upload"
print("a capture's licence OK")

# --- a rebuilt mesh takes over its older version's sets of beta, at the same spots of the rock ----------------------------
old_v, new_v, own_v = "ab" * 6, "cd" * 6, "ef" * 6
for one, cs in ((old_v, cams), (new_v, [moved(c, s_true, R_true, t_true) for c in cams]), (own_v, [moved(c, s_true, R_true, t_true) for c in cams])):
    (server.MESHES / one).mkdir()
    (server.MESHES / one / "cameras.json").write_text(json.dumps(cs))
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", one, "gym2 (capture)", "mesh.ply", "project:rb", 5.0, write=True)
made = beta.new_set(server.MESHES / old_v, name="Beta", owner="u1")
beta.save_sets(server.MESHES / old_v, [{**made, "holds": [{"id": "h1", "p": [0.0, 1.0, 2.0], "role": "start"}]}])
server.supersede(old_v, new_v)
got = beta.load_sets(server.MESHES / new_v)
assert [(one["id"], one["name"], one["owner"], one["from"]) for one in got] == [(made["id"], "Beta", "u1", {"mesh": old_v, "set": made["id"]})], got
assert got[0]["holds"][0]["id"] == "h1" and np.allclose(got[0]["holds"][0]["p"], s_true * R_true @ [0.0, 1.0, 2.0] + t_true, atol=1e-4), got
beta.save_sets(server.MESHES / new_v, [])
server.make_current(old_v), server.make_current(new_v)
assert beta.load_sets(server.MESHES / new_v) == [], "sets deleted from the newer version aren't brought back"
# meshes rebuilt before sets were carried over get them at startup, unless they have a record of their own
server.q("UPDATE meshes SET replaced_by=? WHERE id=?", own_v, old_v, write=True)
assert server.carry_sets_existing() == 1 and beta.load_sets(server.MESHES / own_v)[0]["holds"][0]["id"] == "h1"
assert server.carry_sets_existing() == 0, "once"
print("a rebuilt mesh's sets of beta OK")

# --- and editors' changes to its beta and lines: at the same spots, however the new one's holds are numbered
old_e, new_e, far_e = "a1" * 6, "a2" * 6, "a3" * 6
there = lambda p: (s_true * R_true @ p + t_true).tolist()  # noqa: E731
hp = [[0.0, 1.0, 2.0], [0.0, 2.0, 2.0], [0.5, 3.0, 2.0]]
for one, cs in ((old_e, cams), (new_e, [moved(c, s_true, R_true, t_true) for c in cams]), (far_e, [])):
    (server.MESHES / one).mkdir()
    (server.MESHES / one / "cameras.json").write_text(json.dumps(cs))
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", one, "gym3 (capture)", "mesh.ply", "project:rc", 6.0, write=True)
de, dn, df = (server.MESHES / x for x in (old_e, new_e, far_e))
beta.save(de, {"status": "done", "videos": [{"url": "u", "tag": "0123abcd", "holds": [{"id": i, "p": p, "role": "hand"} for i, p in enumerate(hp)]},
                                           {"url": "w", "tag": "4567abcd", "holds": [{"id": 0, "p": hp[0], "role": "hand"}]}]})
beta.edit_video(de, "0123abcd", {"name": "Ana"}), beta.edit_video(de, "4567abcd", {"hidden": True})
beta.edit_video(de, "0123abcd", {"hold": {"id": 0, "role": "foot"}}), beta.edit_video(de, "0123abcd", {"hold": {"id": 2, "drop": True}})
beta.edit_video(de, "0123abcd", {"hold": {"id": 0, "role": "start"}})
assert len(beta.load_edits(de)["0123abcd"]["holds"]) == 2, "a hold changed again: one change"
server.betalines.draw(de, "c1", hp[:2], "Ed")
(de / server.LINES_HIDDEN_FILE).write_text('["c2"]')
server.supersede(old_e, new_e)
beta.save(dn, {"status": "done", "videos": [{"url": "u", "tag": "0123abcd", "holds": [
    {"id": i, "p": (np.array(there(p)) + 0.01).tolist(), "role": "hand"} for i, p in enumerate([hp[2], [0.0, -1.0, 2.0], hp[0], hp[1]])]}, {"url": "w", "tag": "4567abcd", "holds": []}]})
got = beta.apply_edits(beta.load(dn), beta.load_edits(dn), True)["videos"]
assert got[0]["label"] == "Ana" and got[1]["hidden"], got
assert [(h["role"], bool(h.get("dropped"))) for h in got[0]["holds"]] == [("hand", True), ("hand", False), ("start", False), ("hand", False)], got[0]
beta.edit_video(dn, "0123abcd", {"hold": {"id": 2, "reset": True}})
assert [c.get("drop") for c in beta.load_edits(dn)["0123abcd"]["holds"].values()] == [True], "a carried change is undone by its hold"
dl = server.betalines.load_drawn(dn)["c1"]
assert dl["by"] == "Ed" and np.allclose(dl["p"], [there(p) for p in hp[:2]], atol=1e-4) and server.hidden_lines(new_e) == {"c2"}
server.betalines.draw(dn, "c1", None)
server.make_current(old_e), server.make_current(new_e)
assert server.betalines.load_drawn(dn) == {}, "one taken away from the newer version isn't brought back"
server.supersede(old_e, far_e)
assert not (df / server.betalines.DRAWN_FILE).exists() and server.hidden_lines(far_e) == {"c2"}, "untied: only what isn't at a place"
assert {t: sorted(set(e) - {"by", "at"}) for t, e in beta.load_edits(df).items()} == {"0123abcd": ["name"], "4567abcd": ["hidden"]}
print("a rebuilt mesh's changes to beta and lines OK")
# --- where a model's cameras are against the phone's tracking ----------------------------------------------------------
def quat(R):
    w = np.sqrt(max(0.0, 1 + np.trace(R))) / 2
    return [float(w), *(float(x) for x in np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]) / (4 * w))]


def turned(axis, deg):
    k, a = np.asarray(axis, float) / np.linalg.norm(axis), np.radians(deg)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


def tracked_case(spoil):
    """Twelve photos in an arc: placed as they were tracked, less a centimetre, but those spoil() moves in the model."""
    cams, blobs = [], {}
    world, shift = turned([1, 2, 3], 70), np.array([5.0, -2, 1])        # the model: turned, shifted and half the size
    for k in range(12):
        p, R = np.array([0.1 * k, 0.02 * (k % 3), 0.3 * np.sin(k / 4)]), turned([0, 1, 0], 4 * k)
        blobs[f"{k}.jpg"] = {"ar": {"s": "a", "p": [float(x) for x in p], "q": quat(R), "track": "normal"}}
        p, R = spoil(k, p + rng.normal(0, 0.003, 3), R)
        c, M = 0.5 * world @ p + shift, (world @ R).T
        cams.append({"name": f"{k}.jpg", "q": quat(M), "t": [float(x) for x in -M @ c]})
    return phonedata.tracked(cams, blobs)


fine = tracked_case(lambda k, p, R: (p, R))
assert fine == {"photos": 12, "agree": 12, "sessions": 1, "off": {}}, fine
block = tracked_case(lambda k, p, R: (turned([0, 1, 0], 30) @ p, turned([0, 1, 0], 30) @ R) if k >= 8 else (p, R))
assert sorted(block["off"]) == ["10.jpg", "11.jpg", "8.jpg", "9.jpg"] and all(abs(d - 30) < 3 for _, d in block["off"].values()), block
far = tracked_case(lambda k, p, R: (p + [0, 0.4, 0], R) if k == 5 else (p, R))
assert list(far["off"]) == ["5.jpg"] and 0.35 < far["off"]["5.jpg"][0] < 0.45 and far["agree"] == 11, far
none = tracked_case(lambda k, p, R: (rng.normal(0, 1, 3), turned(rng.normal(0, 1, 3), 100)))
assert none["agree"] < 6, none
assert phonedata.tracked([{"name": "x.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 0]}], {}) is None, "no phone's photos"
print("cameras against the phone's tracking OK")
print("ALL CAPTURE TESTS PASSED")
