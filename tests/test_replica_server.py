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


assert b"Climbs set in a gym" in get(f"/gym/{gid}/replicas", raw=True) and b"Climbs set in a gym" in get(f"/gym/{gid}/replicas/0123abcd", raw=True)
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

print("ok")
