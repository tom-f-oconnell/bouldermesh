#!/usr/bin/env python3
"""Climbs set in a gym, as the server does it: a gym made from a made-up capture (gym_fixture.py, as test_gym_server.py
does), a made-up rock with a set of beta, and plans asked for, made and read (/api/gyms/<gym>/replicas…), both with any
hold anywhere and with only the holds on the wall. No meshing. A minute or two."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-replicaserver-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import beta  # noqa: E402
import phonedata  # noqa: E402
import replica  # noqa: E402
import server  # noqa: E402
import holdtypes  # noqa: E402

holdtypes.COARSE_PER_CM2 = 0.0      # the made-up holds' models are coarse: the check's tested in test_holdtypes and test_board_holds
from gym_fixture import front, wall, write_mesh  # noqa: E402

server.init_db()
green = Image.new("RGB", (1080, 1920), (30, 160, 60))

# ---- a gym: one capture of a wall leaning 15 degrees over, with eight holds photographed all round -------------------------
spots = [{"seed": s, "at": at, "turn_deg": 40.0 * s} for s, at in
         zip(range(8), ((0.4, 0.4), (1.0, 0.45), (1.6, 0.5), (0.7, 0.95), (1.3, 1.0), (0.45, 1.4), (1.05, 1.5), (1.6, 1.35)))]
w = wall(spots, size=(2.0, 1.9), seed=1, noise_m=0.001)
pid, mid, k = "aaaa00000001", "bbbb00000001", w["metres_per_unit"]
pdir, cams = server.PROJECTS / pid, front(w)
(pdir / "photos").mkdir(parents=True)
for cam in cams:
    exif = Image.Exif()
    at = [float(x) for x in phonedata._centre(cam) * k]
    exif.get_ifd(phonedata.EXIF_IFD)[phonedata.USER_COMMENT] = b"ASCII\0\0\0" + phonedata.MARK + json.dumps({"v": 1, "ar": {"s": "a", "p": at}}).encode()
    green.save(pdir / "photos" / cam["name"], exif=exif, quality=60)
(pdir / server.CAPTURE_FILE).write_text(json.dumps({"v": 9, "shots": [], "marked": [], "place": {"lat": 34.1601, "lng": -118.1353, "acc_m": 20.0, "n": 5},
                                                    "gym": {"name": "green", "holds": []}, "mode": "orbit"}))
server.q("INSERT INTO projects(id,name,created,kind,status,mesh_id) VALUES(?,?,?,?,?,?)", pid, "a gym capture", 1.0, "user", "done", mid, write=True)
write_mesh(server.MESHES / mid, w)
(server.MESHES / mid / "cameras.json").write_text(json.dumps(cams))
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, "a gym capture", "mesh.glb", f"project:{pid}", 1.0, write=True)
gym = server.project_gym(pid)
assert gym and server.make_gym(mid) is True
gid = gym["id"]
record = server.gyms_mod.record(server.MESHES / mid)
assert len(record["holds"]) == 8 and all(h["lib"] for h in record["holds"]), [h.get("lib") for h in record["holds"]]

# ---- the gym as the setter reads it ------------------------------------------------------------------------------------
g = replica.gym(server.GYMS, gid, server.MESHES)
walls = [p for p in g["panels"] if p["kind"] == "wall"]
assert len(walls) == 1 and abs(walls[0]["overhang_deg"] - 15) < 2, [(p["kind"], p["overhang_deg"]) for p in g["panels"]]
assert len(g["library"]) == 8 and len(g["set"]) == 8 and {s["lib"] for s in g["set"]} == {h["id"] for h in g["library"]}
assert all(abs(float(s["R"][:, 2] @ walls[0]["n"]) - 1) < 0.02 for s in g["set"]), "each set hold's model faces out of its wall"
assert sorted(p.name for p in (server.GYMS / gid / replica.GRIPS).glob("*.npz")) == sorted(f"{h['id']}.npz" for h in g["library"])
stamps = {p.name: p.stat().st_mtime_ns for p in (server.GYMS / gid / replica.GRIPS).glob("*.npz")}
again = replica.gym(server.GYMS, gid, server.MESHES)
assert {p.name: p.stat().st_mtime_ns for p in (server.GYMS / gid / replica.GRIPS).glob("*.npz")} == stamps, "the holds' records are kept, not made again"
assert np.allclose(again["library"][0]["rec"]["fit"], g["library"][0]["rec"]["fit"])

# ---- a rock: five of the same shapes on a face leaning 15 degrees over, facing another way, in other units ----------------
ROCK = "cccc00000001"
on_rock = [dict(spots[i], at=(spots[i]["at"][0] + 0.3, spots[i]["at"][1] + 0.6)) for i in (0, 3, 4, 6, 7)]
r = wall(on_rock, size=(2.6, 2.8), seed=7, noise_m=0.001, overhang_deg=15.0, yaw_deg=-70.0, metres_per_unit=0.61, floor=False, shift=(-4.0, 1.0, 6.0))
write_mesh(server.MESHES / ROCK, r)
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", ROCK, "a rock", "mesh.glb", "test", 2.0, write=True)
fr = r["frame"]
holds = [{"id": f"h{i}", "p": [float(x) for x in (fr["o"] + h["at"][0] * fr["u"] + h["at"][1] * fr["v"] + 0.01 * fr["n"]) / 0.61], "role": "hand"} for i, h in enumerate(on_rock)]
beta.save_sets(server.MESHES / ROCK, [{"id": "set1", "name": "The Made-up Traverse", "climb": None, "author": None, "created": 1.0, "updated": 1.0, "from": None, "holds": holds}])
try:
    server.want_replica(gid, {"mesh": ROCK, "set": "set1"}, None)
    server.make_replica(server._replicas_wanted.get_nowait())           # as replica_worker() would
    left = server.replica_mod.listed(server.GYMS / gid)[0]
    assert left["status"] == "failed" and "size isn't known" in left["error"], left
finally:
    (server.MESHES / ROCK / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": 0.61, "low": 0.58, "high": 0.64, "method": "phone"}))
for bad in ({"mesh": "nope", "set": "set1"}, {"mesh": ROCK}, {"mesh": ROCK, "set": "set1", "video": "abcd1234"}, {"mesh": ROCK, "set": "set1", "mode": "loose"}):
    try:
        server.want_replica(gid, bad, None)
        raise AssertionError(bad)
    except ValueError:
        pass

# ---- asked for and read, as the page does ---------------------------------------------------------------------------------
httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def get(path: str, raw: bool = False):
    with urllib.request.urlopen(B + path) as resp:
        return resp.read() if raw else json.loads(resp.read())


def post(path: str, body: dict):
    req = urllib.request.Request(B + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


assert b"Climbs set in a gym" in get(f"/in/gym/{gid}/replicas", raw=True) and b"Climbs set in a gym" in get(f"/in/gym/{gid}/replicas/0123abcd", raw=True)
stub = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", "mode": "as set"})
assert stub["status"] == "queued" and get(f"/api/gyms/{gid}/replicas/{stub['id']}")["status"] == "queued"
done = server.make_replica(server._replicas_wanted.get_nowait())        # as replica_worker() would
plan = get(f"/api/gyms/{gid}/replicas/{stub['id']}")
assert plan["status"] == "done" and plan["found"] and plan["name"] == "The Made-up Traverse" and plan["scale"]["low"] == 0.58, {k: v for k, v in plan.items() if k != "holds"}
# each of the rock's holds is stood in for by its own shape where it's set on the wall: the five were put as they are there
by_hold = {h["id"]: h for h in record["holds"]}
gf = w["frame"]
spot = lambda i: min(record["holds"], key=lambda h: np.linalg.norm(np.array(h["p"]) - (gf["o"] + spots[i]["at"][0] * gf["u"] + spots[i]["at"][1] * gf["v"]) / k))  # noqa: E731
want = [spot(i)["id"] for i in (0, 3, 4, 6, 7)]
got = [h.get("set") for h in plan["holds"]]
assert got == want, (got, want)
assert plan["totals"]["missing"] == 0 and plan["totals"]["spacing_cm"] < 3 and abs(plan["totals"]["wall_deg"]) < 3, plan["totals"]
assert all(h["unlike"] < 0.12 for h in plan["holds"]), [h["unlike"] for h in plan["holds"]]
assert len(plan["on_wall"]) == 8 and {o["id"] for o in plan["on_wall"]} == set(by_hold)

stub2 = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1"})
server.make_replica(server._replicas_wanted.get_nowait())
free = get(f"/api/gyms/{gid}/replicas/{stub2['id']}")
assert free["status"] == "done" and free["found"] and free["mode"] == "free" and "on_wall" not in free
assert free["totals"]["spacing_cm"] < 2 and abs(free["totals"]["wall_deg"]) < 3 and free["totals"]["unlike"] < 0.1, free["totals"]
assert len({h["lib"] for h in free["holds"]}) == 5, "no hold of the library twice: the gym has one of each"
libs = [spot(i)["lib"] for i in (0, 3, 4, 6, 7)]
assert sum(h["lib"] == want_lib for h, want_lib in zip(free["holds"], libs)) >= 3, ([h["lib"] for h in free["holds"]], libs)
P = np.array([h["p"] for h in free["holds"]])
X = np.array([[a["at"][0], a["at"][1]] for a in on_rock])
for i in range(5):
    for j in range(i):
        assert abs(np.linalg.norm(P[i] - P[j]) - np.linalg.norm(X[i] - X[j])) < 0.03, (i, j)

listed = get(f"/api/gyms/{gid}/replicas")["replicas"]
assert [x["id"] for x in listed[:2]] == [stub2["id"], stub["id"]] and listed[0]["holds_n"] == 5 and "holds" not in listed[0], [x["id"] for x in listed]
for path in (f"/api/gyms/{gid}/replicas/ffffffff", "/api/gyms/00000000/replicas"):
    try:
        get(path)
        raise AssertionError(path)
    except urllib.error.HTTPError as e:
        assert e.code == 404
try:
    post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK})
    raise AssertionError("an ask with neither a set nor a video")
except urllib.error.HTTPError as e:
    assert e.code == 400 and "set" in json.loads(e.read())["error"]

# ---- a hold described by hand: read back, kept where it is, matched as described, forgotten ------------------------------
import describe  # noqa: E402
D = f"/api/meshes/{ROCK}/described"
assert b"Describe a climb's holds" in get(f"/describe/{ROCK}", raw=True)
view = get(D + "?set=set1")
assert len(view["holds"]) == 5 and not any(h["given"] for h in view["holds"]) and view["holds"][0]["at"] is None, view
rock_cams = front(r)
(server.MESHES / ROCK / "cameras.json").write_text(json.dumps(rock_cams))
view = get(D + "?set=set1")
for a, x in zip(view["holds"], on_rock):        # as seen from in front: the right way round
    for b, y in zip(view["holds"], on_rock):
        assert abs((a["at"][0] - b["at"][0]) - (x["at"][0] - y["at"][0])) < 0.25 and abs((a["at"][1] - b["at"][1]) - 0.966 * (x["at"][1] - y["at"][1])) < 0.1, (a, b)
hid = view["holds"][2]["id"]
pocket = {"shape": "pocket", "width": 40, "height": 25, "depth": 25}
tried = post(D, {"set": "set1", "hold": hid, "given": pocket, "try": True})
assert tried["text"].startswith("pocket") and "2 fingers" in tried["text"] and abs(tried["overhang_deg"] - 15) < 4, tried
left_ledge = post(D, {"set": "set1", "hold": hid, "given": {"shape": "ledge", "turn_deg": -90}, "try": True})
assert "to the left" in left_ledge["text"], left_ledge
assert not (server.MESHES / ROCK / describe.FILE).exists(), "a try keeps nothing"
view = post(D, {"set": "set1", "hold": hid, "given": pocket})
assert view["holds"][2]["given"] == {**pocket, "turn_deg": 0.0} and sum(bool(h["given"]) for h in view["holds"]) == 1, view
view = post(D, {"set": "set1", "hold": hid, "given": {**pocket, "width": 60}})
assert len(describe.load(server.MESHES / ROCK)) == 1 and view["holds"][2]["given"]["width"] == 60
for bad in ({"shape": "cube"}, {"shape": ["ledge"]}, {"shape": "ledge", "depth": 0}, {"shape": "ledge", "depth": None}, {"shape": "ledge", "depth": float("nan")},
            {"shape": "dome", "radius": 50, "height": 80}, "ledge"):
    try:
        describe.checked(bad)
        raise AssertionError(bad)
    except ValueError:
        pass
for shape, measures in describe.SHAPES.items():     # at its least and its most, every shape can be read
    for k in (0, 1):
        given = {"shape": shape, **{name: m[k] for name, m in measures.items()}}
        assert post(D, {"set": "set1", "hold": hid, "given": given, "try": True})["text"], given
for body in ({"set": "set1", "hold": "nope", "given": pocket}, {"hold": hid, "given": pocket}, {"set": "set1", "hold": hid, "try": True}):
    try:
        post(D, body)
        raise AssertionError(body)
    except urllib.error.HTTPError as e:
        assert e.code == 400, body
# another set's hold 3 cm away is the same hold; one 20 cm away isn't
p = holds[2]["p"]
both = [{"id": "a", "p": [p[0], p[1] + 0.03 / 0.61, p[2]]}, {"id": "b", "p": [p[0], p[1] + 0.2 / 0.61, p[2]]}]
assert [bool(h.get("given")) for h in describe.apply(both, describe.load(server.MESHES / ROCK))] == [True, False]
assert replica.climb_of(server.MESHES / ROCK, "set1")[0]["holds"][2]["given"], "from a shell too"
stub3 = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1"})
server.make_replica(server._replicas_wanted.get_nowait())
told = get(f"/api/gyms/{gid}/replicas/{stub3['id']}")
assert [h["given"] for h in told["holds"]] == [False, False, True, False, False] and told["holds"][2]["rock"]["kind"] in ("edge", "pocket"), told["holds"][2]
# only editors may see or change them, on a site with a token
server.EDIT_TOKEN = "secret"
try:
    for ask in (lambda: get(D + "?set=set1"), lambda: post(D, {"set": "set1", "hold": hid, "given": None})):
        try:
            ask()
            raise AssertionError("not an editor")
        except urllib.error.HTTPError as e:
            assert e.code == 401
finally:
    server.EDIT_TOKEN = ""
# a rebuilt mesh takes it over, at the same spot in its own coordinates
NEW = "cccc00000002"
(server.MESHES / NEW).mkdir()
(server.MESHES / NEW / "cameras.json").write_text(json.dumps([{**c, "t": [2 * x for x in c["t"]]} for c in rock_cams]))    # twice the units
assert describe.FILE in server.carry_edits_between(ROCK, NEW)
one = next(iter(describe.load(server.MESHES / NEW).values()))
assert np.allclose(one["p"], 2 * np.array(p), atol=1e-3) and abs(one["near"] - 2 * describe.NEAR_M / 0.61) < 1e-3 and one["given"]["width"] == 60, one
assert not any(h["given"] for h in post(D, {"set": "set1", "hold": hid, "given": None})["holds"]) and not describe.load(server.MESHES / ROCK)

# ---- only some of the climb's holds (a crux), and who sees a plan ------------------------------------------------------
some = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", "holds": ["h1", "h3"]})
assert some["holds_chosen"] == ["h1", "h3"] and some["shared"] is False and not some["tnuts"]
server.make_replica(server._replicas_wanted.get_nowait())
got = get(f"/api/gyms/{gid}/replicas/{some['id']}")
assert got["status"] == "done" and [h["id"] for h in got["holds"]] == ["h1", "h3"] and got["name"].endswith("2 of its holds"), (got["name"], got.get("error"))
assert got["mine"], "an editor's own, with no account: an editor may share it"
every = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", "holds": [h["id"] for h in holds]})
assert every["holds_chosen"] is None, "all of them chosen is all of them"
server._replicas_wanted.get_nowait()
for bad in ({"holds": ["nope"]}, {"holds": []}, {"holds": "h1"}):
    try:
        post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", **bad})
        raise AssertionError(bad)
    except urllib.error.HTTPError as e:
        assert e.code == 400, bad
assert post(f"/api/gyms/{gid}/replicas/{some['id']}/share", {"shared": True})["shared"] is True
assert get(f"/api/gyms/{gid}/replicas/{some['id']}")["shared"] is True
mine, theirs = {"id": 7, "name": "me"}, {"id": 8, "name": "them"}
plan_of = lambda **kw: {"owner": 7, "shared": False, **kw}  # noqa: E731
assert server.replica_seen(plan_of(), mine, False) and not server.replica_seen(plan_of(), theirs, False) and not server.replica_seen(plan_of(), None, False)
assert server.replica_seen(plan_of(), theirs, True), "editors see all"
assert server.replica_seen(plan_of(shared=True), None, False), "shared: anyone who may see the gym"
assert not server.replica_seen({}, mine, False), "one from before sharing: editors' alone"
# the green photos have no dark spots: no T-nuts, no holes; the gym's page says so, and setting on T-nuts is refused
assert record["tnuts"] == [] and not any(h.get("holes") for h in record["holds"]), record["tnuts"]
view = get(f"/api/gyms/{gid}")
assert all(sec["tnuts"] == 0 and all(p["tnuts"] == [] for p in sec["panels"]) for sec in view["sections"]) and view["library"][0]["holes"] == {"found": 0, "bolts": 0}
nuts = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", "tnuts": True})
server.make_replica(server._replicas_wanted.get_nowait())
nuts = get(f"/api/gyms/{gid}/replicas/{nuts['id']}")
assert nuts["status"] == "failed" and "T-nuts" in nuts["error"], nuts

# a plan a restart left unmade is made when the worker starts
left = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", "mode": "as set"})
server._replicas_wanted.get_nowait()
threading.Thread(target=server.replica_worker, daemon=True).start()
import time  # noqa: E402
for _ in range(240):
    if get(f"/api/gyms/{gid}/replicas/{left['id']}")["status"] == "done":
        break
    time.sleep(0.5)
assert get(f"/api/gyms/{gid}/replicas/{left['id']}")["status"] == "done"

# ---- the same wall said to be a board: its holds are its board library's, and a climb is set on them as they are ---------
try:
    server.want_replica(gid, {"mesh": ROCK, "set": "set1", "mode": "board", "board": "tb1"}, None)
    raise AssertionError("no TB1 here yet")
except ValueError as e:
    assert "no such board" in str(e)
server.BOARDS.decide(pid, "confirm", "tb1-full", by="ed", gym=gid)
assert server.make_gym(mid, force=True) is True
assert all(h["board"]["lib"] for h in server.gyms_mod.record(server.MESHES / mid)["holds"]) and server.board_gyms(lambda g: True) == {"tb1": [gid]}
blib = server.gyms_mod.board_dir(server.BOARD_LIBS, "tb1")
assert len(list((blib / replica.GRIPS).glob("*.npz"))) == len(server.holdlib.Library(blib).holds), "its holds measured as the capture was looked over"
# each called by its place on the board, as identifying it would (the made-up holds aren't on a TB1's grid: said here)
server.BOARDS.keep_holds(pid, {"v": 2, "ok": True, "project": pid, "gym": gid, "mesh": mid, "variant": "tb1-full",
                               "holds": [{"hold": h["id"], "id": f"F{i + 1}"} for i, h in enumerate(record["holds"])]})
bg = replica.board_gym(server.GYMS, gid, server.MESHES, "tb1", server.BOARD_LIBS)
assert len(bg["set"]) == 8 and {s["lib"] for s in bg["set"]} == {h["id"] for h in bg["library"]} and bg["board"] == "tb1"
assert next(b for b in get("/api/boards")["boards"] if b["id"] == "tb1")["gyms"] == [gid], "where it can be set (editors: here, with no token, anyone)"
on = post(f"/api/gyms/{gid}/replicas", {"mesh": ROCK, "set": "set1", "mode": "board", "board": "tb1"})
for _ in range(240):
    if get(f"/api/gyms/{gid}/replicas/{on['id']}")["status"] in ("done", "failed"):
        break
    time.sleep(0.5)
on = get(f"/api/gyms/{gid}/replicas/{on['id']}")
assert on["status"] == "done" and on["found"] and on["mode"] == "board" and on["board"] == "tb1", {k: v for k, v in on.items() if k != "holds"}
assert [h.get("set") for h in on["holds"]] == want and on["totals"]["missing"] == 0, [h.get("set") for h in on["holds"]]
assert len(on["on_wall"]) == 8 and {o["lib"] for o in on["on_wall"]} <= {e["id"] for e in on["board_library"]}
assert all(e["glb"].startswith("/boards/tb1/holds/") for e in on["board_library"])
called = {h["id"]: f"F{i + 1}" for i, h in enumerate(record["holds"])}
assert [h.get("site") for h in on["holds"]] == [called[x] for x in want] and all(o["site"] == called[o["id"]] for o in on["on_wall"])

print("ok")
