#!/usr/bin/env python3
"""Drone flights over a rock face: the plan (flightplan.py) on made-up photos of walls whose size is known, and flights as
the server keeps them (/api/flights…): made from a photo, changed, approved, changed again. Nothing is flown."""
from __future__ import annotations

import io
import json
import math
import os
import pathlib
import random
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-flights-"))
os.environ["DATA_DIR"], os.environ["TERRAIN_OFFLINE"] = str(tmp), "1"
os.environ["EDIT_TOKEN"] = "secret"
os.environ.pop("READ_ONLY", None)

import flightgeom as fg  # noqa: E402
import flightplan as fp  # noqa: E402

ASPECT, MINI = 4 / 3, fg.DRONES["mini2"]


def fails(f, *a) -> str:
    try:
        f(*a)
    except ValueError as e:
        return str(e)
    raise AssertionError(f"{f.__name__} took {a}")


def made(**doc) -> dict:
    return fp.plan(fp.clean({"scale": {"kind": "away", "m": 15}, "camera": {"hfov": 67}, **doc}), ASPECT, "photo")


def shots(plan: dict, kind: str | None = None) -> list[dict]:
    return [q for p in plan["passes"] if kind in (None, p["kind"]) for q in p["shots"]]


# ---- the camera and the wall: there and back
rng = random.Random(1)
for _ in range(500):
    camera = fg.Camera(rng.uniform(0.6, 1.8), rng.uniform(35, 90), rng.uniform(-10, 35), rng.uniform(-8, 8))
    wall = fg.Wall(camera, rng.uniform(3, 40), None, rng.uniform(-40, 40), rng.uniform(-25, 25))
    at, off = (rng.random(), rng.random()), rng.uniform(0, 1)
    hit = wall.at(at, off)
    if hit:
        assert math.dist(wall.photo(*hit, off), at) < 1e-6
    p = wall.flight(2, 5, 3)
    assert abs(wall.off(p) - 3) < 1e-9 and math.dist(wall.on(p), (2, 5)) < 1e-9
print("camera and wall OK")

# ---- a known length gives the distance, whatever the camera's tilt and the wall's lean
for _ in range(100):
    c = {"hfov": 67, "pitch": rng.uniform(0, 25), "turn": rng.uniform(-30, 30), "lean": rng.uniform(-15, 15)}
    away, foot = rng.uniform(4, 40), rng.choice([None, [0.5, 0.97]])
    true = fg.Wall(fg.Camera(ASPECT, c["hfov"], c["pitch"]), away, foot, c["turn"], c["lean"])
    pts = [[0.4, 0.8], [0.45, 0.3]]
    metres = math.dist(*(true.at(p) for p in pts))
    got = fp.wall_of(fp.clean({"camera": c, "foot": foot, "scale": {"kind": "length", "pts": pts, "m": metres}}), ASPECT)
    assert abs(got.away - away) < 1e-4 * away, (got.away, away)
print("size from a known length OK")

# ---- all of the face, checked by looking through each photo: every place on it is in three photos at least
square = [[0.2, 0.9], [0.2, 0.2], [0.8, 0.2], [0.8, 0.9]]
one = made(outline=square)
assert not one["problems"] and one["stats"]["covered"] == 1.0 and not one["wall"]["open_top"], one["stats"]
wall = fp.wall_of(fp.clean({"scale": {"kind": "away", "m": 15}, "camera": {"hfov": 67}}), ASPECT)
for i in range(21):
    for j in range(21):
        s, h = wall.at((0.2 + 0.6 * i / 20, 0.2 + 0.7 * j / 20))
        if h >= 0:
            assert sum(fg.sees(q, MINI, wall.flight(s, h)) for q in shots(one)) >= 3, (s, h)
            assert sum(fg.sees(q, MINI, wall.flight(s, h, 1.0)) for q in shots(one)) >= 3, "nor rock standing out by relief_m"
print("the whole face OK")

# ---- how far up and down
top = wall.at((0.5, 0.2))[1]
assert abs(one["wall"]["top"] - (top + 1)) < 0.01, "to the outline's top, and its margin"
low = made(outline=square, top={"kind": "height", "m": 5})
assert low["wall"]["top"] == 5 and len(shots(low)) < len(shots(one)) and low["stats"]["highest_m"] <= 5
spot = made(outline=square, top={"kind": "point", "at": [0.5, 0.5], "margin_m": 2}, bottom={"kind": "point", "at": [0.5, 0.7], "margin_m": 0.5})
assert abs(spot["wall"]["top"] - (wall.at((0.5, 0.5))[1] + 2)) < 0.01
assert abs(spot["wall"]["bottom"] - max(0, wall.at((0.5, 0.7))[1] - 0.5)) < 0.01
assert spot["limits"]["top_line"] and one["limits"]["top_line"] is None
open_ = [[0.2, 1], [0.2, 0], [0.8, 0], [0.8, 1]]
on = made(outline=open_, settings={"high_m": 30})
assert on["wall"]["open_top"] and on["wall"]["top"] == 30 and on["wall"]["bottom"] == 0
assert any(q.get("beyond") for q in shots(on)) and any("goes on above the photo" in w for w in on["warnings"])
for q in shots(on):
    assert bool(q.get("beyond")) == (q["photo"][1] < 0), "beyond: just those looking above the photo's top"
capped = made(outline=open_, top={"kind": "height", "m": 12})
assert capped["wall"]["top"] == 12, "a height past the photo's top is followed to"
print("limits OK")

# ---- a line: nearer, all along it, from each direction
line = {"id": "l", "name": "The Arête", "pts": [[0.4, 0.85], [0.5, 0.5], [0.45, 0.25]]}
for views, n in (("few", 5), ("more", 9), ("most", 15)):
    got = made(face=False, lines=[line], settings={"line_views": views})
    mine = shots(got, "line")
    for t in range(1, 10):      # places along it
        a, b = (line["pts"][0], line["pts"][1]) if t < 5 else (line["pts"][1], line["pts"][2])
        p = wall.flight(*wall.at([a[0] + (b[0] - a[0]) * (t % 5) / 5, a[1] + (b[1] - a[1]) * (t % 5) / 5]))
        if p[2] < 0.5:
            continue
        seen = [q for q in mine if fg.sees(q, MINI, p)]
        assert len(seen) >= 3 * n - 4, (views, t, len(seen))
        turns = [fg.aim((q["x"], q["y"], q["z"]), p)[0] for q in seen]
        assert max(turns) - min(turns) > 55, "from well round to each side"
off = made(face=False, lines=[{**line, "on": False}])
assert off["problems"] and not off["passes"], "a line switched off isn't flown, and leaves nothing"
half = made(face=False, lines=[line], top={"kind": "height", "m": 4})
assert max(q["at"][1] for q in shots(half)) <= 4.001
print("lines OK")

# ---- the limits hold for any wall, whatever is asked, on the way between places too
n = 0
for i in range(150):
    st = {"face_away_m": rng.uniform(2, 15), "line_away_m": rng.uniform(1.5, 8), "hold_away_m": rng.uniform(1.5, 5), "clear_m": rng.uniform(1.5, 5),
          "relief_m": rng.uniform(0, 3), "low_m": rng.uniform(1, 4), "high_m": rng.uniform(5, 40), "line_views": rng.choice(["few", "most"]),
          "face_views": rng.choice([1, 3])}
    doc = {"scale": {"kind": "away", "m": rng.uniform(6, 25)}, "outline": rng.choice([square, open_]), "lines": [line], "scenery": True, "settings": st,
           "holds": [{"at": [0.45, 0.5], "out_m": rng.uniform(-0.5, 1)}, {"at": [0.55, 0.6]}],
           "camera": {"hfov": 67, "pitch": rng.uniform(0, 20), "turn": rng.uniform(-30, 30), "lean": rng.uniform(-30, 30)}}
    doc = fp.clean(doc)
    got = fp.plan(doc, ASPECT, "photo")
    wall = fp.wall_of(doc, ASPECT)
    for w in got["warnings"] + got["problems"]:      # the page turns "3 m" to feet, a length at a time (units.js)
        assert not re.search(r"\d (to|and) [\d.]+ m\b", w), w
    path = [(q["x"], q["y"], q["z"]) for q in ([got["start"]] if got["start"] else []) + shots(got)]
    for a, b in zip(path, path[1:]):
        for k in (0, 0.5, 1):
            p = tuple(x + (y - x) * k for x, y in zip(a, b))
            assert wall.off(p) >= st["clear_m"] + st["relief_m"] - 0.005 and st["low_m"] - 0.005 <= p[2] <= st["high_m"] + 0.005, (i, p)
    assert all(MINI["tilt"][0] <= q["tilt"] <= MINI["tilt"][1] for q in shots(got))
    if got["flights"]:
        assert got["flights"][0]["from"] == 0 and got["flights"][-1]["to"] == len(shots(got)) - 1
        assert all(b["from"] == a["to"] + 1 for a, b in zip(got["flights"], got["flights"][1:]))
        assert max(f["minutes"] for f in got["flights"]) <= 18.01
    n += len(shots(got))
print(f"limits hold on {n:,} photos of 150 walls OK")

many = made(face=False, holds=[{"id": f"h{i}", "at": [0.2 + 0.15 * i, 0.3 + 0.12 * i]} for i in range(5)])
assert len(many["passes"]) > 2 and sum("The phone app's close-ups" in w for w in many["warnings"]) == 1, "said once, not for every hold"
print("holds OK")

# ---- what's refused, and what stops an approval
assert made(scale=None)["problems"], "no size, no approval"
assert not fp.plan(fp.clean({}), ASPECT, "p")["key"] == fp.plan(fp.clean({"face": False}), ASPECT, "p")["key"]
for bad in ([], {"outline": [[0, 0], [1, 1]]}, {"lines": [{"pts": [[0, float("nan")], [1, 1]]}]}, {"top": {"kind": "sky"}}, {"scale": {"kind": "away"}},
            {"settings": {"drone": "mavic"}}, {"settings": {"clear_m": True}}, {"camera": {"pitch": "up"}}, {"lines": "x"}, {"holds": [1]}):
    fails(fp.clean, bad)
assert fp.clean({"settings": {"clear_m": 0.1, "high_m": 900}})["settings"]["clear_m"] == 1.5
assert fp.clean({"settings": {"high_m": 900}})["settings"]["high_m"] == 120
huge = made(outline=square, scale={"kind": "away", "m": 500}, settings={"high_m": 120, "face_away_m": 2})
assert huge["problems"] and not huge["passes"], "far too much is said to be, quickly"
print("refusals OK")

# ---- the server ----------------------------------------------------------------------------------------------------
from PIL import Image  # noqa: E402

import server  # noqa: E402

server.init_db()
httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
server._started.set()
BASE = f"http://127.0.0.1:{httpd.server_address[1]}"


def ask(method: str, path: str, body=None, token: str | None = "secret", raw=None, ctype: str = "application/json"):
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": ctype, **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(r, timeout=30) as f:
            code, got, kind = f.status, f.read(), f.headers.get("Content-Type") or ""
    except urllib.error.HTTPError as e:
        code, got, kind = e.code, e.read(), e.headers.get("Content-Type") or ""
    return code, json.loads(got) if "json" in kind else got


def send(jpeg: bytes, name: str = "Test wall", token: str | None = "secret"):
    body = (f'--b\r\nContent-Disposition: form-data; name="name"\r\n\r\n{name}\r\n--b\r\nContent-Disposition: form-data; name="photo"; filename="a.jpg"\r\n'
            'Content-Type: image/jpeg\r\n\r\n').encode() + jpeg + b"\r\n--b--\r\n"
    return ask("POST", "/api/flights", token=token, raw=body, ctype="multipart/form-data; boundary=b")


exif = Image.Exif()
exif[0x0112] = 6                                    # stored on its side: shown it's 600 x 800
exif.get_ifd(0x8769)[0xA405] = 26
gps = exif.get_ifd(0x8825)
gps[1], gps[2], gps[3], gps[4], gps[16], gps[17] = "N", (34.0, 0.0, 36.0), "W", (116.0, 9.0, 0.0), "T", 90.0
buf = io.BytesIO()
Image.new("RGB", (800, 600), (150, 120, 90)).save(buf, "JPEG", exif=exif)
for path in ("/api/flights", "/api/flights/0123456789ab"):
    assert ask("GET", path, token=None)[0] == 401
assert send(buf.getvalue(), token=None)[0] == 401
assert send(b"not a photo")[0] == 400 and not list((tmp / "flights").glob("*")), "nothing's left of what's refused"
code, v = send(buf.getvalue())
assert code == 201 and (v["w"], v["h"]) == (600, 800) and v["status"] == "draft", v
assert abs(v["doc"]["camera"]["hfov"] - 53.0) < 1 and v["doc"]["place"] == {"lat": 34.01, "lng": -116.15, "bearing": 90.0}, v["doc"]
fid, url = v["id"], f"/api/flights/{v['id']}"
code, jpeg = ask("GET", url + "/photo")
assert code == 200 and not Image.open(io.BytesIO(jpeg)).getexif(), "the kept photo says nothing of where it was"
assert ask("GET", url + "/photo", token=None)[0] == 401
assert ask("GET", "/flights", token=None)[0] == ask("GET", f"/flight/{fid}", token=None)[0] == 200
code, got = ask("POST", url + "/approve", {"key": v["plan"]["key"]})
assert code == 400 and "how big" in got["error"], "not without its size"

doc = {**v["doc"], "scale": {"kind": "away", "m": 15}, "outline": square, "lines": [line]}
code, v2 = ask("POST", url, {"doc": doc, "rev": 1})
assert code == 200 and v2["rev"] == 2 and not v2["plan"]["problems"], v2
code, got = ask("POST", url, {"doc": doc, "rev": 1})
assert code == 409 and got["view"]["rev"] == 2, "someone else saved meanwhile"
assert ask("POST", url, {"doc": {"lines": 3}, "rev": 2})[0] == 400
assert ask("GET", url + "/plan.json")[0] == 404, "nothing to fly until it's approved"
code, got = ask("POST", url + "/approve", {"key": v["plan"]["key"]})
assert code == 409, "only the plan that was looked at"
code, yes = ask("POST", url + "/approve", {"key": v2["plan"]["key"]})
assert code == 200 and yes["status"] == "approved" and yes["approved"]["by"], yes.get("approved")
code, plan = ask("GET", url + "/plan.json")
assert code == 200 and len(plan["waypoints"]) == plan["waypoints"][-1]["n"] + 1 == v2["plan"]["stats"]["shots"]
at = plan["start"]      # the photographer looked east: the drone starts east of them, facing east
assert at["heading"] == 90 and at["lng"] > -116.15 and abs(at["lat"] - 34.01) < 1e-6, at
assert abs((at["lng"] + 116.15) * 111320 * math.cos(math.radians(34.01)) - (15 - at["y"])) < 0.05

changed = {**doc, "top": {"kind": "height", "m": 5}}
code, v3 = ask("POST", url, {"doc": changed, "rev": 2})
assert v3["status"] == "draft" and ask("GET", url + "/plan.json")[0] == 404, "a change makes it a draft"
code, v4 = ask("POST", url, {"doc": doc, "rev": 3})
assert v4["status"] == "approved", "undone, it's the plan that was approved"
assert ask("GET", "/api/flights")[1]["flights"][0]["status"] == "approved"
assert ask("POST", url + "/unapprove", {})[1]["status"] == "draft"
assert ask("POST", url + "/rename", {"name": " <b>East face</b> "})[1]["name"] == "<b>East face</b>"
assert ask("POST", url + "/find", {"what": "face"})[1]["outline"] is None, "with no model to be had, it says so"
assert ask("POST", url + "/find", {"what": "lines"})[1] == {"lines": []}
assert ask("POST", url + "/find", {"what": "gold"})[0] == 400
assert ask("POST", "/api/flights", {"mesh": "https://boulderme.sh/m/0123456789ab"})[0] == 400

# ---- a flight from a mesh's own photo: its camera, size, a climb's drawn line and a set of beta's holds
import numpy as np  # noqa: E402

import beta  # noqa: E402
from capture_fixture import quat  # noqa: E402

mid, pid = "aaaa00000001", "bbbb00000001"
d, photos = server.MESHES / mid, server.PROJECTS / pid / "photos"
d.mkdir(parents=True)
photos.mkdir(parents=True)
k = 0.5         # metres a unit: a wall 20 units wide and 16 high on z = 0, facing +z, and the ground before it
grid = [(x, y, 0.0) for x in range(-10, 11) for y in range(17)] + [(x, 0.0, z) for x in range(-10, 11) for z in range(1, 31)]
cell = lambda o, n, i, j: (o + i * n + j, o + (i + 1) * n + j, o + (i + 1) * n + j + 1, o + i * n + j + 1)     # noqa: E731
quads = [cell(0, 17, i, j) for i in range(20) for j in range(16)] + [cell(357, 30, i, j) for i in range(20) for j in range(29)]
(d / "mesh.ply").write_text("ply\nformat ascii 1.0\n" + f"element vertex {len(grid)}\nproperty float x\nproperty float y\nproperty float z\n"
                            f"element face {2 * len(quads)}\nproperty list uchar int vertex_indices\nend_header\n"
                            + "".join(f"{x} {y} {z}\n" for x, y, z in grid) + "".join(f"3 {a} {b} {c}\n3 {a} {c} {e}\n" for a, b, c, e in quads))
turn = np.diag([1.0, -1.0, -1.0])       # upright, looking along -z from 24 units off and 4 up
cam = {"name": "a.jpg", "q": quat(turn), "t": [float(x) for x in -turn @ np.array([0.0, 4.0, 24.0])],
       "lens": {"model": 0, "width": 800, "height": 600, "params": [700.0, 400.0, 300.0]}}
(d / "cameras.json").write_text(json.dumps([cam]))
Image.new("RGB", (800, 600), (120, 110, 100)).save(photos / "a.jpg")
(d / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": k}))
server.q("INSERT INTO projects(id,name,created,kind,status,mesh_id) VALUES(?,?,?,?,?,?)", pid, "p", 1.0, "user", "done", mid, write=True)
server.q("INSERT INTO meshes(id,name,filename,source,created,lat,lng) VALUES(?,?,?,?,?,?,?)", mid, "Flat Rock", "mesh.ply", f"project:{pid}", 1.0, 34.0, -116.0, write=True)
server.q("INSERT INTO climbs(id,source,source_id,name,grade,area_path) VALUES('cc','test','cc','Straight Up','V2','[]')", write=True)
server.q("INSERT INTO mesh_links(mesh_id,climb_id,note,created) VALUES(?,'cc',NULL,1)", mid, write=True)
server.draw_line(mid, "cc", [[1.0, 1.0, 0.0], [1.0, 5.0, 0.0], [2.0, 9.0, 0.0]], "Tom")
import time  # noqa: E402
server.make_lines(mid)
beta.save_sets(d, [{"id": "s1", "name": "Mine", "climb": "cc", "holds": [{"id": 1, "p": [1.0, 5.0, 0.0], "role": "hand", "r_m": 0.1}]}])
code, got = ask("GET", f"/api/flights/mesh/{mid}")
assert code == 200 and [x["name"] for x in got["photos"]] == ["a.jpg"] and got["sets"] == [{"id": "s1", "name": "Mine", "climb": "cc", "holds": 1}], got
code, got = ask("POST", "/api/flights", {"mesh": f"https://boulderme.sh/m/{mid}", "photo": "a.jpg", "set": "s1"})
assert code == 201 and got["from"] == {"mesh": mid, "photo": "a.jpg"} and not got["plan"]["problems"], got
assert abs(got["doc"]["scale"]["m"] - 12) < 0.05 and abs(got["doc"]["camera"]["eye_m"] - 2) < 0.05, got["doc"]
wall = fp.wall_of(got["doc"], got["w"] / got["h"])
assert math.dist(wall.at(got["doc"]["holds"][0]["at"]), (0.5, 2.5)) < 0.05, "the hold, 1 unit right and 5 up, at half a metre a unit"
assert len(got["doc"]["lines"]) == 1 and math.dist(wall.at(got["doc"]["lines"][0]["pts"][-1]), (1.0, 4.5)) < 0.05
assert {p["kind"] for p in got["plan"]["passes"]} == {"face", "line", "hold"}
assert ask("POST", "/api/flights", {"mesh": mid, "photo": "../a.jpg"})[0] in (201, 400) and ask("POST", "/api/flights", {"mesh": mid, "photo": "b.jpg"})[0] == 400
for one in ask("GET", "/api/flights")[1]["flights"]:
    if one["id"] != fid:
        assert ask("DELETE", f"/api/flights/{one['id']}")[0] == 200
print("a flight from a mesh OK")

assert ask("DELETE", url, token=None)[0] == 401 and ask("DELETE", url)[0] == 200
assert ask("GET", url)[0] == 404 and ask("DELETE", url)[0] == 404 and not list((tmp / "flights").glob("*"))
print("the server's flights OK")
httpd.shutdown()
print("ALL FLIGHT TESTS PASSED")
os._exit(0)
