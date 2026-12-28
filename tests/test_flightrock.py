#!/usr/bin/env python3
"""Tests for flights planned on a mesh: backend/flightrock.py (every place and way kept clear of it), and the flying app's
planner.py and rocks.py with a made-up boulderme.sh. The mesh: a wall that leans, turned, on the ground, with a block
standing out in front of part of it that a flat wall knows nothing of. Its pictures are drawn here by casting rays at
planes; the page's own drawing (rock.js) is tried by app/ci/flyer-planner.mjs.

    python3 tests/test_flightrock.py
"""
from __future__ import annotations

import http.server
import io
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

import numpy as np
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "app/flyer/src/main/python")]

import flightgeom as fg  # noqa: E402
import flightplan  # noqa: E402
import flightrock as fr  # noqa: E402

MPU, LEAN, TURN = 0.5, 10.0, 35.0       # metres a unit; the wall overhangs by this and is turned by this
ALONG = np.array([math.cos(math.radians(TURN)), 0, math.sin(math.radians(TURN))])
OUT = np.cross(ALONG, [0, 1.0, 0])      # level, out from the wall
UP = np.array([0, math.cos(math.radians(LEAN)), 0]) + math.sin(math.radians(LEAN)) * OUT
FOOT = np.array([3.0, -2.0, 5.0])


def at(s, h, off=0.0):                  # metres along the wall, up it and out from it
    return FOOT + (s * ALONG + h * UP + off * OUT) / MPU


def quad(a, b, c, d):
    return [(a, b, c), (a, c, d)]


T = quad(at(-12, 0), at(12, 0), at(12, 14), at(-12, 14))
T += quad(*(FOOT + (s * ALONG + o * OUT) / MPU for s, o in ((-15, -1), (15, -1), (15, 25), (-15, 25))))
block = [at(s, h, o) for s in (-3, 3) for h in (4, 7) for o in (0.05, 5)]       # 5 m out: past where a flat wall's flight would be
for a, b, c, d in ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (1, 3, 7, 5)):
    T += quad(block[a], block[b], block[c], block[d])
T = np.array(T)
# every face the way round that faces the front or up
n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
flip = n @ (OUT + [0, 0.5, 0]) < 0
T[flip] = T[flip][:, ::-1]
V, F = T.reshape(-1, 3).astype(np.float32), np.arange(3 * len(T)).reshape(-1, 3)


def off(P):
    """The true distance of places (mesh units) from the triangles, in metres."""
    P = np.asarray(P, float).reshape(-1, 3)
    best = np.full(len(P), np.inf)
    for a, b, c in T:
        n = np.cross(b - a, c - a)
        n = n / np.linalg.norm(n)
        q = P - ((P - a) @ n)[:, None] * n
        inside = np.all([np.cross(y - x, q - x) @ n >= 0 for x, y in ((a, b), (b, c), (c, a))], axis=0)
        d = np.where(inside, np.abs((P - a) @ n), np.inf)
        for x, y in ((a, b), (b, c), (c, a)):
            t = np.clip((P - x) @ (y - x) / ((y - x) @ (y - x)), 0, 1)
            d = np.minimum(d, np.linalg.norm(P - x - t[:, None] * (y - x), axis=1))
        best = np.minimum(best, d)
    return best * MPU


def far(cam, w, h):
    """How far ahead the rock is at each pixel, metres."""
    t = math.tan(math.radians(cam["hfov"] / 2))
    x, y = np.meshgrid((np.arange(w) + 0.5) / w * 2 - 1, 1 - (np.arange(h) + 0.5) / h * 2)
    D = np.array(cam["ahead"]) + x[..., None] * t * np.array(cam["right"]) + y[..., None] * t * cam["h"] / cam["w"] * np.array(cam["up"])
    best = np.full(D.shape[:2], np.inf)
    for a, b, c in T:
        n = np.cross(b - a, c - a)
        z = ((a - np.array(cam["eye"])) @ n) / np.where(np.abs(D @ n) < 1e-12, np.nan, D @ n)
        q = np.array(cam["eye"]) + D * z[..., None]
        hit = np.all([np.cross(yy - xx, q - xx) @ n >= 0 for xx, yy in ((a, b), (b, c), (c, a))], axis=0) & (z > 0)
        best = np.where(hit & (z < best), z, best)
    return np.where(np.isfinite(best), best * MPU, 0)


solid = fr.Solid.of(V, F, MPU)
rng = np.random.default_rng(1)
P = rng.uniform(V.min(0) - 6, V.max(0) + 6, (2000, 3))
true, said = off(P), solid.near(P)
assert (said <= true + 0.02).all(), f"never told further than it is: {(said - true).max():.3f}"
assert (said >= true - 0.65).all(), f"nor much nearer: {(true - said).max():.3f}"
for least in (1.0, 3.0):
    assert ((solid.near(P, least) >= least) <= (true >= least - 0.02)).all()
with tempfile.TemporaryDirectory() as d:
    solid.save(pathlib.Path(d) / "s.npz")
    assert (fr.Solid.load(pathlib.Path(d) / "s.npz").near(P) == said).all()
for bad in ((V, F[:0]), (V * np.nan, F)):
    try:
        fr.Solid.of(*bad, MPU)
        raise AssertionError("nothing to plan on")
    except ValueError:
        pass
print("a mesh's distances OK")

LINE = [at(-2 + 0.4 * h, h, 0.05 if not 4 <= h <= 7 else 5.05).tolist() for h in np.linspace(1, 12, 23)]
HOLDS = [{"id": 7, "p": at(6, 5, 0.02).tolist(), "role": "hand"}, {"id": 8, "p": at(6, 5, -4).tolist(), "role": "foot"}]
cam = fr.stand(solid, LINE + [HOLDS[0]["p"]])
assert np.dot(cam["ahead"], -OUT) > 0.9 and abs(np.dot(cam["ahead"], cam["right"])) < 1e-9, "square in front of it, not behind"
seen = far(cam, 300, 400)
part, where, notes = fr.document(solid, cam, seen, [{"name": "The line", "p": LINE}], HOLDS, 90.0, (34.0, -116.0))
assert part["lines"] and all(0 <= x <= 1 for line in part["lines"] for p in line["pts"] for x in p) and part["place"]
assert [h["id"] for h in part["holds"]] == ["7"] and any("1 of 2 holds" in n for n in notes), "a hold behind the rock is left out"
assert 13 < part["top"]["m"] < 14.5, part["top"]
print("a flight's document from a mesh OK")


def check(part, over, name):
    doc = flightplan.clean({**part, **over})
    aspect = cam["w"] / cam["h"]
    made = flightplan.plan(doc, aspect, "x", (solid, where))
    assert not made["problems"], (name, made["problems"])
    placed = fr.Placed(solid, where, flightplan.wall_of(doc, aspect))
    shots = [q for p in made["passes"] for q in p["shots"]]
    least = doc["settings"]["clear_m"]
    stops = {f["from"] for f in made["flights"]}
    way = [made["start"]]
    for i, q in enumerate(shots):       # and home and back between batteries
        way += ([made["start"]] if i in stops and i else []) + [q]
    A = np.array([[q["x"], q["y"], q["z"]] for q in way + [made["start"]]])
    dense = np.concatenate([np.linspace(a, b, max(2, int(np.linalg.norm(b - a) / 0.25))) for a, b in zip(A, A[1:])])
    d = off(placed.mesh(dense))
    assert d.min() >= least - 0.1, f"{name}: a way comes within {d.min():.2f} m of the mesh, not {least}"
    assert abs(made["stats"]["nearest_m"] - off(placed.mesh(A[1:-1])).min()) < 0.3
    lo, hi = fg.DRONES["mini2"]["tilt"]
    assert all(doc["settings"]["low_m"] - 1e-3 <= q["z"] <= doc["settings"]["high_m"] and lo <= q["tilt"] <= hi for q in shots)
    views = placed.views(made, fg.DRONES["mini2"])
    assert 1 <= len(views) <= fr.MOST_VIEWS and math.dist([views[0][k] for k in "xyz"], [made["start"][k] for k in "xyz"]) < 1e-3
    for v in views:                     # each looks at rock from where it says
        q = placed.mesh([[v["x"], v["y"], v["z"]]])[0]
        assert np.allclose(q, v["camera"]["eye"]) and abs(np.dot(np.cross(v["camera"]["right"], v["camera"]["up"]), v["camera"]["ahead"])) > 0.999
    return made, doc


for name, over in {"the line": {}, "most angles": {"settings": {**part["settings"], "line_views": "most"}}, "near": {"settings": {"clear_m": 1.0, "relief_m": 0, "line_away_m": 1.5}},
                   "the face": {"face": True, "settings": {"relief_m": 0}}}.items():
    made, doc = check(part, over, name)
    if name == "the face":
        flat = flightplan.plan(doc, cam["w"] / cam["h"], "x")
        placed = fr.Placed(solid, where, flightplan.wall_of(doc, cam["w"] / cam["h"]))
        near = off(placed.mesh([[q["x"], q["y"], q["z"]] for p in flat["passes"] for q in p["shots"]])).min()
        assert near < 3.0, "the block is in the way of a plan that takes the wall as flat, or this tests nothing"
        assert any("moved off it" in w for w in made["warnings"])
print("every place and way clear of the mesh OK")

# ---- a wall that was scouted: nothing goes where the scouting flight didn't see there was nothing --------------------
size = 0.36 / MPU
low = V.min(0) - 1.0
grid = np.stack(np.meshgrid(*(np.arange(math.ceil(n / size)) for n in V.max(0) + 1.0 - low), indexing="ij"), -1)
mid = (grid.reshape(-1, 3) + 0.5) * size + low
s_, h_, o_ = ((mid - FOOT) @ ALONG) * MPU, ((mid - FOOT) @ [0, 1.0, 0]) * MPU, ((mid - FOOT) @ OUT) * MPU
known = (np.abs(s_) < 9) & (h_ > 0.5) & (h_ < 13.5) & (o_ < 13) & (off(mid) > 0.3) & (o_ > h_ * math.tan(math.radians(LEAN)))
known &= ~((s_ > 5) & (s_ < 6) & (o_ > 6) & (o_ < 7))        # a tree nobody saw through
flown = known & (o_ > 11) & (o_ < 12)
cells = (known.astype(np.uint8) + flown).reshape(grid.shape[:3])
rough = fr.Solid.of(V, F, MPU).scouted(cells, low, size)
with tempfile.TemporaryDirectory() as d:
    rough.save(pathlib.Path(d) / "solid.npz")
    rough = fr.Solid.load(pathlib.Path(d) / "solid.npz")
assert (rough.empty == cells).all() and fr.Solid.of(V, F, MPU).empty is None
part2, where2, notes = fr.document(rough, cam, seen, [], [])
assert any("scouting" in x for x in notes) and part2["settings"]["face_away_m"] <= 8.0
for least in (3.0, 1.0):
    doc = flightplan.clean({**part2, "settings": {**part2["settings"], "clear_m": least}})
    made = flightplan.plan(doc, cam["w"] / cam["h"], "x", (rough, where2))
    assert not made["problems"] and made["stats"]["shots"] > 10, (made["problems"], made["warnings"])
    placed = fr.Placed(rough, where2, flightplan.wall_of(doc, cam["w"] / cam["h"]))
    A = np.array([[q["x"], q["y"], q["z"]] for q in [made["start"], *(q for p in made["passes"] for q in p["shots"]), made["start"]]])
    dense = placed.mesh(np.concatenate([np.linspace(a, b, max(2, int(np.linalg.norm(b - a) / 0.1))) for a, b in zip(A, A[1:])]))
    assert off(dense).min() >= least, off(dense).min()
    at_ = np.floor((dense - low) / size).astype(int)
    assert (cells[tuple(at_.T)] > 0).all(), "a way goes where nothing's known"
print("a scouted wall's flights kept to what was seen to be empty OK")

# ---- the app's planner and a made-up boulderme.sh -------------------------------------------------------------------
MID, CLIMB = "ab" * 6, "cd" * 6
glb_doc = json.dumps({"images": [{"uri": "skin 0.jpg"}]}).encode()
glb_doc += b" " * (-len(glb_doc) % 4)
GLB = b"glTF" + struct.pack("<II", 2, 20 + len(glb_doc)) + struct.pack("<I", len(glb_doc)) + b"JSON" + glb_doc
SITE = {
    "/api/climbs?q=the+climb": [{"id": CLIMB, "name": "The Climb", "n_links": 1, "grade": "V4 6B", "area_path": ["A", "B", "C"]}, {"id": "ef" * 6, "name": "No mesh"}],
    f"/api/climbs/{CLIMB}": {"name": "The Climb", "area_path": ["A", "B"], "lat": 34.0, "lng": -116.0, "meshes": [{"id": MID, "name": "m"}, {"id": "12" * 6, "hidden": 1}], "boulder": {"meshes": [{"id": MID}]}},
    f"/meshes/{MID}/mesh.glb?lod=full": GLB, f"/meshes/{MID}/skin%200.jpg?max=4096": b"\xff\xd8 a picture",
    f"/api/meshes/{MID}/cleanup": {"label_bytes": 1, "removed": [3]}, f"/meshes/{MID}/cleanup_faces.bin?lod=full": b"\0" * len(F),
    f"/meshes/{MID}/scale.json": {"metres_per_unit": MPU}, f"/api/meshes/{MID}/heading": {"heading": {"deg": 90}},
    f"/api/meshes/{MID}/lines": {"lines": [{"name": "The Climb", "climb": CLIMB, "p": LINE}, {"name": "nothing", "p": []}]},
    f"/api/meshes/{MID}/beta": {"sets": [], "found": {"videos": [{"tag": "v", "name": "Sam", "holds": [*HOLDS, {"id": 9, "p": [0, 0, 0], "off": 1}]}, {"tag": "w", "holds": []}]}},
}
asked = []


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        asked.append(self.path)
        got = SITE.get(self.path)
        body = got if isinstance(got, bytes) else json.dumps(got).encode()
        self.send_response(404 if got is None else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=site.serve_forever, daemon=True).start()

import planner  # noqa: E402
import rocks  # noqa: E402

rocks.SITE = f"http://127.0.0.1:{site.server_address[1]}"
os.environ["no_proxy"] = "127.0.0.1"
tmp = pathlib.Path(tempfile.mkdtemp())
url = planner.start(str(tmp / "flights"), "page", "units", 0, "rock", "decoder")
BASE, KEY = url.split("/flights")[0], url.split("k=")[1]


def ask(method, path, body=None):
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method, headers={"Cookie": f"planner={KEY}"})
    try:
        with urllib.request.urlopen(r, timeout=30) as f:
            code, got, kind = f.status, f.read(), f.headers["Content-Type"]
    except urllib.error.HTTPError as e:
        code, got, kind = e.code, e.read(), e.headers["Content-Type"]
    return code, json.loads(got) if "json" in kind else got


def pack(*parts):
    return b"".join(struct.pack("<I", len(p)) + p for p in parts)


assert ask("GET", "/static/rock.js") == (200, b"rock") and ask("GET", "/static/meshopt_decoder.mjs") == (200, b"decoder")
assert [c["name"] for c in ask("GET", "/api/find?q=the%20climb")[1]["climbs"]] == ["The Climb"], "only climbs with a mesh"
assert [m["id"] for m in ask("GET", f"/api/find/{CLIMB}")[1]["meshes"]] == [MID], "each once, no hidden one"
ask("POST", f"/api/rocks/{MID}/download", {"climb": CLIMB})
for _ in range(100):
    kept = ask("GET", "/api/rocks")[1]
    if not kept["doing"]:
        break
    time.sleep(0.05)
rock = kept["rocks"][0]
assert rock["name"] == "The Climb" and rock["sized"] and not rock["ready"] and rock["lines"] == [{"name": "The Climb", "asked": True}], kept
assert [(s["id"], s["holds"]) for s in rock["sets"]] == [("video-v", 2)], rock["sets"]
assert ask("GET", f"/api/rocks/{MID}/mesh.glb") == (200, GLB) and ask("GET", f"/api/rocks/{MID}/labels")[0] == 200 and ask("GET", f"/api/rocks/{MID}/rock.json")[0] == 404
site.shutdown()     # no signal from here on
site.server_close()
n_asked = len(asked)
code, got = ask("GET", "/api/find?q=x")
assert code == 400 and "signal" in got["error"], got
want = {"lines": [0], "set": "video-v"}
assert ask("POST", f"/api/rocks/{MID}/stand", want)[0] == 400, "not before its shape is read"
shape = struct.pack("<III", 0x4D474B52, len(V), len(F)) + V.astype("<f4").tobytes() + F.astype("<u4").tobytes()
assert ask("POST", f"/api/rocks/{MID}/shape", shape[:-4])[0] == 400
assert ask("POST", f"/api/rocks/{MID}/shape", shape)[1]["rocks"][0]["ready"]
assert ask("POST", f"/api/rocks/{MID}/stand", {"lines": [5]})[0] == 400
code, cam = ask("POST", f"/api/rocks/{MID}/stand", want)
assert code == 200, cam
buf = io.BytesIO()
Image.new("RGB", (cam["w"], cam["h"]), (150, 120, 90)).save(buf, "JPEG")
depth = (far(cam, 300, 400 if cam["h"] > cam["w"] else 225) * 1000).astype("<u2")
code, v = ask("POST", f"/api/rocks/{MID}/flight", pack(json.dumps({**want, "cam": cam, "fw": 300, "fh": len(depth)}).encode(), buf.getvalue(), depth.tobytes()))
assert code == 201 and v["name"] == "The Climb" and v["from"]["mesh"] == MID and not v["plan"]["problems"], v
u, fid = f"/api/flights/{v['id']}", v["id"]
code, v2 = ask("POST", u, {"doc": {**v["doc"], "scale": {"kind": "away", "m": 99}, "camera": {"lean": 0}, "face": True}, "rev": v["rev"]})
assert code == 200 and v2["doc"]["face"] and all(v2["doc"][k] == v["doc"][k] for k in ("scale", "camera")), "where it is in the mesh isn't the page's to change"
code, got = ask("POST", u + "/approve", {"key": v2["plan"]["key"]})
assert code == 400 and "drawn" in got["error"], "not without the pictures it's flown by"
code, asked_for = ask("GET", u + "/views")
assert asked_for["key"] == v2["plan"]["key"] and asked_for["views"]
one = pack(buf.getvalue(), b"\1\2" * (640 * 360))
assert ask("POST", f"{u}/views/{'0' * 24}/0", one)[0] == 400 and ask("POST", f"{u}/views/{asked_for['key']}/0", pack(b"\xff\xd8", b"short"))[0] == 400
for i in range(len(asked_for["views"])):
    assert ask("POST", f"{u}/views/{asked_for['key']}/{i}", one)[0] == 200
assert ask("POST", u + "/approve", {"key": v2["plan"]["key"]})[1]["status"] == "approved"
plan = json.loads((tmp / "flights" / fid / "plan.json").read_text())
assert len(plan["views"]) == len(asked_for["views"]) and all((tmp / "flights" / fid / x[k]).is_file() for x in plan["views"] for k in ("picture", "far"))
assert {"x", "y", "z", "turn", "tilt", "w", "h", "dw", "dh", "hfov"} <= set(plan["views"][0])
assert ask("DELETE", f"/api/rocks/{MID}")[1]["rocks"] == [] and ask("GET", u)[1]["status"] == "approved", "a flight outlives the mesh it was planned on"
assert len(asked) == n_asked
print("downloading, planning without signal, approving OK")
print("ALL FLIGHTROCK TESTS PASSED")
os._exit(0)
