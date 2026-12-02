#!/usr/bin/env python3
"""Gym captures of a training board (boards.look(), Store.decide(), and the server's /api/boards/captures): a capture
whose photos are of a made-up Tension Board 2 is found to look like it, one of a plain wall isn't, and it's a board's
only once an editor says so; editors alone see the list and say it. Offline, with made-up layouts (boardfakes.py).

    python3 tests/test_board_captures.py
"""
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

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-boardcaps-"))
os.environ["DATA_DIR"] = str(tmp)
os.environ.update(YOUTUBE_OFFLINE="1", HARVEST_DDG="0")
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import boards  # noqa: E402
from boardfakes import camera, draw, table  # noqa: E402

LAYOUTS = boards.tension_layouts({"mirror": table(1), "spray": table(2)})
board = LAYOUTS["tb2-mirror-12x12"]


def photos(folder: pathlib.Path, n: int, plain: bool = False) -> list[pathlib.Path]:
    """n photos of the mirror 12x12 from a few places (or of a plain wall: blobs on grey), as a capture's."""
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    rng = np.random.default_rng(n)
    for i in range(n):
        if plain:
            im = np.full((900, 1200, 3), 120, np.uint8)
            for _ in range(150):
                c = (int(rng.integers(0, 1200)), int(rng.integers(0, 900)))
                cv2.circle(im, c, int(rng.integers(8, 30)), tuple(int(x) for x in rng.integers(0, 255, 3)), -1)
        else:
            _, _, _, H = camera(1200, 900, 1000.0 + 60 * i, (-800.0 + 400 * i, 700.0, 4800.0), 30.0)
            im = draw(board, H, 1200, 900, seed=i)
        out.append(folder / f"cap_{i:03d}.jpg")
        cv2.imwrite(str(out[-1]), im, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return out


# ---- look(): a board's capture, and a plain wall's
got = boards.look(photos(tmp / "a", 4), LAYOUTS)
assert got["variant"] == "tb2-mirror-12x12" and got["lined"] >= 3 and got["tried"] == 4 and got["mm"] is not None, got
plain = boards.look(photos(tmp / "b", 3, plain=True), LAYOUTS)
assert plain["variant"] is None and plain["lined"] == 0 and plain["tried"] == 3, plain
assert boards.look(photos(tmp / "a", 4), {})["variant"] is None, "nothing to look for: nothing found"
many = [tmp / "a" / f"cap_{i:03d}.jpg" for i in range(4)] * 5
assert boards.look(many, LAYOUTS, most=2)["tried"] == 2, "a few photos, spread through it"

# ---- what's said of it: a board's only once confirmed
store = boards.Store(tmp / "alone")
assert store.needs_look("p1")
store.looked("p1", "g1", got, now=10.0)
assert not store.needs_look("p1") and boards.board_of(store.captures()["p1"]) is None, "found isn't said"
for bad in (("p1", "maybe"), ("p1", "confirm", "nope"), ("p2", "confirm")):
    try:
        store.decide(*bad)
    except ValueError:
        continue
    raise AssertionError(bad)
assert boards.board_of(store.decide("p1", "confirm", by="ed")) == "tb2-mirror-12x12"
assert boards.board_of(store.decide("p1", "confirm", "tb2-spray-12x16", by="ed")) == "tb2-spray-12x16", "an editor may say which"
assert store.decide("p1", "reject", by="ed")["state"] == "rejected" and store.decide("p1", "clear")["state"] is None
assert boards.board_of(store.decide("p3", "confirm", "kilter-original-12x12", gym="g1")) == "kilter-original-12x12", "one never found, said by hand"
store.looked("p3", "g1", plain, now=20.0)
assert boards.board_of(store.captures()["p3"]) == "kilter-original-12x12", "looking again leaves what was said"
counts = {v["id"]: v["captures"] for b in boards.catalog(store, editor=True) for v in b["variants"]}
assert counts["kilter-original-12x12"] == 1 and counts["tb2-mirror-12x12"] == 0 and "captures" not in boards.catalog(store)[0]["variants"][0]

# ---- the server: a gym capture looked at on the gyms' thread's job, listed for editors, said by them
import gyms  # noqa: E402
import server  # noqa: E402

server.init_db()
server.BOARDS.keep_layouts(LAYOUTS, "made up")
for pid, plain_wall in (("aaaaaaaaaaaa", False), ("bbbbbbbbbbbb", True)):
    server.q("INSERT INTO projects(id,name,created,status) VALUES(?,?,?,?)", pid, f"Wall {pid[0]}", 1.0, "done", write=True)
    photos(server.PROJECTS / pid / "photos", 3, plain=plain_wall)
    gym = gyms.assign(server.GYMS, pid, 47.6, -122.3)
assert server.BOARDS.needs_look("aaaaaaaaaaaa")
server.want_board_look("aaaaaaaaaaaa")
job = server._gyms_wanted.get_nowait()
assert job == ("board", "aaaaaaaaaaaa")
server._gym_job(job)
assert server.BOARDS.captures()["aaaaaaaaaaaa"]["looked"]["variant"] == "tb2-mirror-12x12" and not server.BOARDS.needs_look("aaaaaaaaaaaa")
server.want_board_look("aaaaaaaaaaaa")
assert server._gyms_wanted.empty(), "not looked at twice"
server.board_look("bbbbbbbbbbbb")
assert server.BOARDS.captures()["bbbbbbbbbbbb"]["looked"]["variant"] is None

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
assert call("/api/boards/captures")[0] == 403, "a visitor isn't told"
assert call("/api/boards/captures/aaaaaaaaaaaa", "POST", {"decision": "confirm"})[0] == 401
code, got = call("/api/boards/captures", token="s3cret")
assert code == 200 and [c["project"] for c in got["captures"]] == ["aaaaaaaaaaaa"], got
c = got["captures"][0]
assert c["looked"]["label"] == "Tension Board 2: Mirror, 12 x 12" and c["state"] is None and c["gym"]["id"] == gym["id"]
assert len(call(f"/api/boards/captures?gym={gym['id']}", token="s3cret")[1]["captures"]) == 2, "a gym's: every capture looked at"
assert call("/api/boards/captures/cccccccccccc", "POST", {"decision": "confirm"}, "s3cret")[0] == 404
assert call("/api/boards/captures/bbbbbbbbbbbb", "POST", {"decision": "confirm"}, "s3cret")[0] == 400, "nothing found: say which"
code, got = call("/api/boards/captures/aaaaaaaaaaaa", "POST", {"decision": "confirm"}, "s3cret")
assert code == 200 and got["capture"]["state"] == "confirmed" and got["capture"]["label"] == "Tension Board 2: Mirror, 12 x 12"
code, got = call("/api/boards/captures/bbbbbbbbbbbb", "POST", {"decision": "reject"}, "s3cret")
assert code == 200 and got["capture"]["state"] == "rejected"
tb2 = next(b for b in call("/api/boards", token="s3cret")[1]["boards"] if b["id"] == "tb2")
assert next(v for v in tb2["variants"] if v["id"] == "tb2-mirror-12x12")["captures"] == 1
assert "captures" not in call("/api/boards")[1]["boards"][0]["variants"][0], "nor told how many"
view = call(f"/api/gyms/{gym['id']}", token="s3cret")[1]
said = {x["project"]: x["board"] for x in view["captures"]}
assert said["aaaaaaaaaaaa"] == {"looked": "tb2-mirror-12x12", "seen": True, "state": "confirmed", "variant": "tb2-mirror-12x12"}, said
assert said["bbbbbbbbbbbb"]["state"] == "rejected"
gyms.set_seen(server.GYMS, gym["id"], "all")
assert all("board" not in x for x in call(f"/api/gyms/{gym['id']}")[1]["captures"]), "a visitor isn't told"
print("ok")
