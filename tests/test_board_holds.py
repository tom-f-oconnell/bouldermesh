#!/usr/bin/env python3
"""A board's hold shapes from a gym capture of it (boardholds.py, and the server's part): a made-up mesh of a made-up
Tension Board 2, its holds' library models each turned its own way, is lined up with the layout through its photos;
each hold is found to be the layout's hold it is, and its model said in its shape's frame, a right-hand hold flipped.
Then the server: confirmed, the capture's holds are identified on the gyms' thread, its shapes are counted for editors
alone, and unsaid, they're dropped. Offline, with made-up layouts (boardfakes.py).

    python3 tests/test_board_holds.py
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-boardholds-"))
os.environ["DATA_DIR"] = str(tmp)
os.environ.update(YOUTUBE_OFFLINE="1", HARVEST_DDG="0")
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import boardholds  # noqa: E402
import boards  # noqa: E402
from boardfakes import camera, draw, table  # noqa: E402

LAYOUTS = boards.tension_layouts({"mirror": table(1), "spray": table(2)})
layout = LAYOUTS["tb2-mirror-12x12"]
MPU = 0.13          # the mesh's metres a unit
rng = np.random.default_rng(5)
a, b = rng.normal(size=3), rng.normal(size=3)
Q, _ = np.linalg.qr(np.c_[a, b, np.cross(a, b)])
RG = Q if np.linalg.det(Q) > 0 else -Q          # the board's frame (metres) to the mesh's, turned and moved
TG = np.array([1.5, -2.0, 0.7])


def to_mesh(X) -> np.ndarray:
    return (np.asarray(X, float) @ RG.T + TG) / MPU


def rz(deg: float) -> np.ndarray:
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a), 0, 0], [math.sin(a), math.cos(a), 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]])


def quaternion(R) -> list[float]:
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = math.copysign(math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2, R[2, 1] - R[1, 2])
    y = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2, R[0, 2] - R[2, 0])
    z = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2, R[1, 0] - R[0, 1])
    return [w, x, y, z]


def capture(folder: pathlib.Path) -> tuple[dict, list[dict], dict]:
    """The mesh's record of its holds, its cameras, and each shape's own turn in the library (its model's up)."""
    folder.mkdir(parents=True, exist_ok=True)
    own = {}
    holds = []
    chosen = [h for h in layout if abs(h["x"]) < 1100 and 400 < h["y"] < 3100]
    for n, h in enumerate(chosen[::2]):
        own.setdefault(h["shape"], float(rng.uniform(0, 360)))
        G = np.eye(4)
        G[:3, :3], G[:3, 3] = RG / MPU, TG / MPU
        place = np.eye(4)
        place[:3, 3] = [h["x"] / 1000, h["y"] / 1000, 0.0]
        M = G @ place @ rz(-h["turn"]) @ rz(own[h["shape"]])        # the library model to the mesh: its own turn, then the hold's
        holds.append({"id": f"h{n}", "p": to_mesh([h["x"] / 1000, h["y"] / 1000, 0.015]).tolist(), "lib": f"l{h['shape']}{'R' if h['mirrored'] else ''}",
                      "matrix": M.T.ravel().tolist(), "full": n % 3 == 0, "seen": 0.4 + 0.01 * (n % 7), "kind": "hold", "truth": h["id"]})
    holds.append({"id": "vol", "p": to_mesh([0, 1.5, 0.1]).tolist(), "lib": "v", "matrix": np.eye(4).ravel().tolist(), "kind": "volume"})
    cams = []
    for i, at in enumerate([(-900.0, 900.0, 4200.0), (200.0, 600.0, 4600.0), (1100.0, 1000.0, 4000.0)]):
        K, R, t, H = camera(1200, 900, 1000.0, at, 30.0)
        cv2.imwrite(str(folder / f"cap_{i:03d}.jpg"), draw(layout, H, 1200, 900, seed=i), [cv2.IMWRITE_JPEG_QUALITY, 92])
        Rc = R @ RG.T
        tc = -Rc @ TG / MPU + t / (1000 * MPU)
        cams.append({"name": f"cap_{i:03d}.jpg", "q": quaternion(Rc), "t": tc.tolist(),
                     "lens": {"model": 1, "width": 1200, "height": 900, "params": [K[0, 0], K[1, 1], K[0, 2], K[1, 2]]}})
    return {"metres_per_unit": MPU, "holds": holds}, cams, own


rec, cams, own = capture(tmp / "photos")
got = boardholds.identify(rec, cams, tmp / "photos", layout)
assert got["ok"], got.get("why")
truth = {h["id"]: h["truth"] for h in rec["holds"] if h.get("truth")}
right = sum(truth[h["hold"]] == h["id"] for h in got["holds"])
assert got["of"] == len(truth) and right == len(got["holds"]) >= 0.95 * len(truth), (right, len(got["holds"]), len(truth))
assert got["lined"] >= 2 and got["rms_mm"] < 15 and abs(got["scale"] - 1) < 0.02, got
for h in got["holds"]:
    C = np.array(h["shape_matrix"]).reshape(4, 4).T
    want = np.diag([-1.0 if h["mirrored"] else 1.0, 1, 1, 1]) @ rz(own[h["shape"]])
    assert np.abs(C[:3, :3] - want[:3, :3]).max() < 0.03 and np.linalg.norm(C[:3, 3]) < 0.012, (h["id"], C.round(3), want.round(3))
assert any(h["mirrored"] for h in got["holds"]) and any(not h["mirrored"] for h in got["holds"])
assert not boardholds.identify(rec, cams, tmp / "nothing", layout)["ok"], "no photos: nothing said"
assert not boardholds.identify({**rec, "metres_per_unit": MPU * 1.6}, cams, tmp / "photos", layout)["ok"], "a mesh whose size is wrong"

pooled = boardholds.pool([{**got, "gym": "g1", "project": "p1", "mesh": "m1"}])
shape = max(pooled.values(), key=lambda s: s["holds"])
mine = [h for h in got["holds"] if h["shape"] == shape["shape"]]
assert shape["holds"] == len(mine) and shape["captures"] == 1 and shape["best"]["gym"] == "g1"
assert (shape["best"]["full"], shape["best"]["seen"]) == max((h["full"], h["seen"]) for h in mine), "the best known is the shape's"

# ---- the server: confirmed, identified on the gyms' thread; counted for editors alone; unsaid, dropped
import gyms  # noqa: E402
import server  # noqa: E402

server.init_db()
server.BOARDS.keep_layouts(LAYOUTS, "made up")
pid, mid = "aaaaaaaaaaaa", "bbbbbbbbbbbb"
server.q("INSERT INTO projects(id,name,created,status,mesh_id) VALUES(?,?,?,?,?)", pid, "The board", 1.0, "done", mid, write=True)
(server.MESHES / mid).mkdir(parents=True)
(server.MESHES / mid / gyms.RECORD).write_text(json.dumps(rec))
(server.MESHES / mid / "cameras.json").write_text(json.dumps(cams))
(server.PROJECTS / pid / "photos").mkdir(parents=True)
for f in (tmp / "photos").iterdir():
    (server.PROJECTS / pid / "photos" / f.name).write_bytes(f.read_bytes())
gym = gyms.assign(server.GYMS, pid, 47.6, -122.3)
server.BOARDS.decide(pid, "confirm", "tb2-mirror-12x12", by="ed")
server.want_board_holds(pid)
job = server._gyms_wanted.get_nowait()
assert job == ("board-holds", pid)
server._gym_job(job)
kept = server.BOARDS.holds_of(pid)
assert kept["ok"] and kept["v"] == boardholds.VERSION and kept["mesh"] == mid and len(kept["holds"]) == len(got["holds"])

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def call(path: str, method: str = "GET", body: dict | None = None, token: str | None = None):
    req = urllib.request.Request(B + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


server.EDIT_TOKEN = "s3cret"
tb2 = lambda token=None: next(b for b in call("/api/boards", token=token)[1]["boards"] if b["id"] == "tb2")  # noqa: E731
assert tb2("s3cret")["models"] == len(pooled) and tb2()["models"] == 0, "editors alone are told"
assert call("/api/boards/shapes?family=tb2")[0] == 403 and call("/api/boards/shapes?family=nope", token="s3cret")[0] == 404
code, view = call("/api/boards/shapes?family=tb2", token="s3cret")
assert code == 200 and len(view["shapes"]) == len(pooled) and view["of"] == len({h["shape"] for h in layout}) and view["captures"][0]["ok"]
top = view["shapes"][0]
assert top["holds"] == shape["holds"] and top["best"]["gym"]["id"] == gym["id"] and top["best"]["glb"] is None and len(top["best"]["shape_matrix"]) == 16
assert call(f"/api/boards/captures/{pid}", "POST", {"decision": "clear"}, "s3cret")[0] == 200
server._gym_job(server._gyms_wanted.get_nowait())
assert server.BOARDS.holds_of(pid) is None and tb2("s3cret")["models"] == 0, "unsaid: its holds are no board's"
print("ok")
