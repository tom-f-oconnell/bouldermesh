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

# ---- a MoonBoard: no layout, its holds named by its grid ("F7"), a hold set at two sites one model at both
SITES = boards.grid("moonboard-masters-2019")
assert len(SITES) == 198 and SITES[0]["id"] == "A1" and SITES[-1]["id"] == "K18" and len(boards.grid("moonboard-mini-2020")) == 132
assert next(x for x in SITES if x["id"] == "F7")["y"] - next(x for x in SITES if x["id"] == "F6")["y"] == 220 and boards.grid("tb2-mirror-12x12") is None
site = {x["id"]: x for x in SITES}


def moon(names: list[str], tilt_deg: float = 2.0, panel_mid: str = "F", site: dict = site) -> dict:
    """A MoonBoard capture's record: its holds at these sites, on a panel whose grid is turned a little from its up."""
    rng = np.random.default_rng(len(names))
    a = math.radians(tilt_deg)
    u2, v2 = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])     # the board's x and y on the panel
    pu, pv, pn = RG[:, 0], RG[:, 1], RG[:, 2]
    o = np.array([0.3, -0.2, 1.1])          # the panel's middle, metres in the mesh's frame
    at0 = np.array([-0.05, -1.6])           # the grid's (0, 0) on the panel, metres
    holds = []
    for k, name in enumerate(names):
        x, y = site[name]["x"] / 1000 + rng.normal(0, 0.004), site[name]["y"] / 1000 + rng.normal(0, 0.004)
        q = at0 + x * u2 + y * v2
        base = o + q[0] * pu + q[1] * pv
        turn = float(rng.uniform(0, 360))
        bx, by = math.cos(math.radians(turn)) * (u2[0] * pu + u2[1] * pv) + math.sin(math.radians(turn)) * (v2[0] * pu + v2[1] * pv), None
        M = np.eye(4)
        M[:3, 0] = bx / MPU
        M[:3, 2] = pn / MPU
        M[:3, 1] = np.cross(pn, bx) / MPU
        M[:3, 3] = base / MPU
        holds.append({"id": f"m{k}", "panel": "pp", "lib": "twin" if name in ("C9", "H14") else f"l{k}", "matrix": M.T.ravel().tolist(),
                      "full": False, "seen": 0.5, "kind": "hold", "truth": name})
    mid_u = (at0[0] + (site[panel_mid + "1"]["x"] / 1000) * u2[0])
    grid = {"u0": mid_u - 1.2, "w": 48, "cell": 0.05}
    return {"metres_per_unit": MPU, "holds": holds, "panels": [{"id": "pp", "kind": "wall", "o": o.tolist(), "u": pu.tolist(), "v": pv.tolist(), "n": pn.tolist(), "grid": grid}]}


names = ["A3", "K18", "E18", "C9", "H14", "F7", "F6", "B12", "J13", "D5", "G16", "I2", "E10", "H8", "C15", "J17", "B4", "G11", "D13", "K6"]
for case, these, by in (("whole", names, "holds"), ("no outer columns", [x for x in names if x[0] not in "AK"], "panel")):
    r = moon(these)
    mg = boardholds.identify_grid(r, SITES, 11, 18, boards.MOON_PITCH_MM)
    assert mg["ok"] and mg["columns_by"] == by, (case, mg.get("why"), mg.get("columns_by"))
    said = {h["hold"]: h["id"] for h in mg["holds"]}
    truth = {h["id"]: h["truth"] for h in r["holds"]}
    assert said == truth, (case, {k: (said.get(k), v) for k, v in truth.items() if said.get(k) != v})
    assert mg["rms_mm"] < 12 and abs(mg["turn_deg"] + 2.0) < 0.6, (case, mg["rms_mm"], mg["turn_deg"])
    for h in mg["holds"]:
        C = np.array(h["shape_matrix"]).reshape(4, 4).T
        assert np.linalg.norm(C[:3, 3]) < 0.015 and abs(np.linalg.det(C[:3, :3]) - 1) < 0.02, (case, h["id"], C.round(3))
moon_pool = boardholds.pool([{**mg, "gym": "g2", "project": "p2", "mesh": "m2", "variant": "moonboard-masters-2019"}])
assert "moonboard-masters-2019 C9" in moon_pool and moon_pool["moonboard-masters-2019 C9"]["best"]["lib"] == moon_pool["moonboard-masters-2019 H14"]["best"]["lib"]
# a Kilter Board Original: its own grid (18 by 18 on a 12x12), named by us in the same way
KILTER = boards.grid("kilter-original-12x12")
assert len(KILTER) == 324 and KILTER[-1]["id"] == "R18" and len(boards.grid("kilter-original-16x12")) == 432 and boards.grid("kilter-homewall-7x10-mainline") is None
kname = ["A1", "R18", "A18", "R2", "I9", "J9", "C14", "P5", "F17", "M11", "D3", "Q15", "G8", "K13", "B10", "O7", "H16", "L4", "E12", "N18"]
kg = boardholds.identify_grid(moon(kname, -1.5, "I", {x["id"]: x for x in KILTER}), KILTER, 18, 18, boards.grid_pitch("kilter-original-12x12"))
assert kg["ok"] and sorted(h["id"] for h in kg["holds"]) == sorted(kname) and kg["columns_by"] == "holds", kg.get("why")
assert all(h["id"] == t for h, t in ((h, next(x["truth"] for x in moon(kname, -1.5, "I", {x["id"]: x for x in KILTER})["holds"] if x["id"] == h["hold"])) for h in kg["holds"]))
assert not boardholds.identify_grid(moon(["A1", "K1"] + [f"F{r}" for r in range(1, 19)] + ["F18"]), SITES, 11, 12, 200.0)["ok"], "more rows than a Mini has"
# a Tension Board 1 seen only up to its 12th row: which row is which said by where its kickboard meets it, not by its
# top holds; and a few holds round it on the same wall (another of the gym's walls) left out
TB1 = boards.grid("tb1-full")
assert len(TB1) == 198 and boards.has_kickboard("tb1-full") and not boards.has_kickboard("tb1-short")
assert [x["id"] for x in boards.grid("tb1-short-narrow")][:2] == ["B.5 1", "C.5 1"] and len(boards.grid("tb1-short")) == 165
tname = ["A1", "K1", "F1", "C2", "H3", "E4", "J5", "B6", "G7", "D8", "I9", "F10", "A11", "K12", "E12", "C10", "H8", "J2", "B3", "G5"]
tsite = {x["id"]: x for x in TB1}
tr = moon(tname, 1.0, "F", tsite)
a0 = np.array([-0.05, -1.6])        # moon()'s grid (0, 0) on its panel
pp = tr["panels"][0]
pu, pv, pn = (np.array(pp[k]) for k in ("u", "v", "n"))
kn = math.cos(math.radians(35)) * pn - math.sin(math.radians(35)) * pv
tr["panels"].append({"id": "kb", "kind": "wall", "o": pp["o"], "u": pp["u"], "v": pp["v"], "n": (kn / np.linalg.norm(kn)).tolist(),
                     "outline": [[a0[0] - 1.1, a0[1] - 0.45], [a0[0] + 1.1, a0[1] - 0.45], [a0[0] + 1.1, a0[1] - 0.03], [a0[0] - 1.1, a0[1] - 0.03]]})
for k, (x, y) in enumerate(((2.4, 0.5), (2.5, 1.1))):     # two holds of the gym's own, off to the right on the same wall
    M = np.array(tr["holds"][0]["matrix"]).reshape(4, 4).T
    M[:3, 3] = (np.array(pp["o"]) + (a0[0] + x) * pu + (a0[1] + y) * pv) / MPU
    tr["holds"].append({**tr["holds"][0], "id": f"stray{k}", "matrix": M.T.ravel().tolist(), "truth": None})
tg = boardholds.identify_grid(tr, TB1, 11, 18, boards.grid_pitch("tb1-full"), kick=True)
said, truth = {h["hold"]: h["id"] for h in tg["holds"]}, {h["id"]: h["truth"] for h in tr["holds"] if h["truth"]}
assert tg["ok"] and tg["rows_by"] == "kickboard" and said == truth, (tg.get("why"), {k: (said.get(k), v) for k, v in truth.items() if said.get(k) != v})
by_top = boardholds.identify_grid(tr, TB1, 11, 18, boards.grid_pitch("tb1-full"))
assert by_top["rows_by"] == "top" and {h["id"] for h in by_top["holds"]} >= {"A7", "K18"}, "without it, its top holds would be the 18th row"
# its sites between the grid's (the middle of each four, the half rows printed down its side): holds there are named too,
# with nearly as many holds there (18) as at the grid's own (20): every hold says where both sets are, and the grid's own
# is the set more of them are at
TBB = boards.grid_between("tb1-full")
assert len(TBB) == 170 and TBB[0]["id"] == "A.5 1.5" and TBB[-1]["id"] == "J.5 17.5" and not {x["id"] for x in TBB} & set(tsite)
assert [x["id"] for x in boards.grid_between("tb1-short-narrow")][:2] == ["C1.5", "D1.5"] and boards.grid_between("moonboard-masters-2019") == []
bname = ["A.5 1.5", "J.5 1.5", "C.5 2.5", "E.5 3.5", "G.5 4.5", "I.5 5.5", "B.5 6.5", "D.5 7.5", "F.5 8.5", "H.5 9.5", "J.5 10.5", "A.5 11.5",
         "C.5 9.5", "E.5 6.5", "G.5 2.5", "I.5 8.5", "F.5 4.5", "B.5 3.5"]
trb = moon(tname + bname, 1.0, "F", {**tsite, **{x["id"]: x for x in TBB}})
trb["panels"].append(tr["panels"][-1])
tgb = boardholds.identify_grid(trb, TB1, 11, 18, boards.grid_pitch("tb1-full"), kick=True, between=TBB)
said_b, truth_b = {h["hold"]: h["id"] for h in tgb["holds"]}, {h["id"]: h["truth"] for h in trb["holds"]}
assert tgb["ok"] and tgb["rows_by"] == "kickboard" and said_b == truth_b, (tgb.get("why"), {k: (said_b.get(k), v) for k, v in truth_b.items() if said_b.get(k) != v})
assert {h["hold"]: h["id"] for h in boardholds.identify_grid(tr, TB1, 11, 18, boards.grid_pitch("tb1-full"), kick=True, between=TBB)["holds"]} == truth
# a mesh that bows: its holds drift up to 11 cm off an even grid towards one corner, further than a hold may be from its
# site; each is moved by what the holds round it are off theirs, and all are named
every = {**tsite, **{x["id"]: x for x in TBB}}
bowed = {k: {**x, "x": x["x"] + 110.0 * ((x["x"] + 1016) / 2032) * (1 - x["y"] / 3454) ** 2, "y": x["y"] - 75.0 * ((x["x"] + 1016) / 2032) ** 2 * (1 - x["y"] / 3454)}
         for k, x in every.items()}
wname = [x["id"] for x in TB1 if (x["col"] + x["row"]) % 2 == 0] + [x["id"] for x in TBB if (x["col"] + x["row"]) % 3 == 0]
trw = moon(wname, 1.0, "F", bowed)
trw["panels"].append(tr["panels"][-1])
tgw_ = boardholds.identify_grid(trw, TB1, 11, 18, boards.grid_pitch("tb1-full"), kick=True, between=TBB)
said_w, truth_w = {h["hold"]: h["id"] for h in tgw_["holds"]}, {h["id"]: h["truth"] for h in trw["holds"]}
assert tgw_["ok"] and said_w == truth_w, (tgw_.get("why"), len(said_w), len(truth_w), {k: (said_w.get(k), v) for k, v in truth_w.items() if said_w.get(k) != v})
assert tgw_["rms_mm"] > 20 > 8 > tgw_["bent_mm"], (tgw_["rms_mm"], tgw_["bent_mm"])
flat_pull = boardholds.local([[0.0, 0.0]], np.zeros((0, 2)), np.zeros((0, 2)), 203.2)
assert not flat_pull.any() and abs(boardholds.local([[0.0, 0.0]], [[10.0, 0.0]], [[30.0, 0.0]], 203.2)[0, 0] - 20.0) < 0.1, "one neighbour alone moves it by two thirds"
# a kicker that runs on under the walls beside the board, taller there: it's the board's kickboard where it's under its holds
import gymwall  # noqa: E402
cell = gymwall.CELL
wide_mask = np.zeros((int(round(0.9 / cell)), int(round(9.2 / cell))), bool)
wide_mask[:int(round(0.42 / cell))] = True
wide_mask[:, int(round(7.1 / cell)):] = True        # from 3 m right of the board's left side, 48 cm taller
wide = gymwall.Panel(np.array(pp["o"]), kn / np.linalg.norm(kn), wide_mask, a0[0] - 4.1, a0[1] - 0.45, 5.0, u=pu, v=pv).record()
assert wide["outline"] and max(y for _, y in wide["outline"]) > a0[1] + 0.4, "its hull's top is well over the board's bottom row"
tw = {**tr, "panels": tr["panels"][:-1] + [{**wide, "id": "kb", "kind": "wall", "u": pp["u"], "v": pp["v"]}]}
tgw = boardholds.identify_grid(tw, TB1, 11, 18, boards.grid_pitch("tb1-full"), kick=True)
assert tgw["ok"] and tgw["rows_by"] == "kickboard" and {h["hold"]: h["id"] for h in tgw["holds"]} == truth, (tgw.get("why"), tgw.get("rows_by"))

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


def drain() -> None:
    """The gyms' thread's work asked for, done here: a mesh to look over again (none here is a capture's, so nothing
    comes of it), or another job."""
    while not server._gyms_wanted.empty():
        j = server._gyms_wanted.get_nowait()
        if isinstance(j, tuple):
            server._gym_job(j)
        else:
            server._gyms_queued.discard(j)
            assert server.make_gym(j) is False


assert call(f"/api/boards/captures/{pid}", "POST", {"decision": "clear"}, "s3cret")[0] == 200
drain()
assert server.BOARDS.holds_of(pid) is None and tb2("s3cret")["models"] == 0, "unsaid: its holds are no board's"

# a MoonBoard's capture, confirmed by hand: its holds named by the grid, a hold set twice one model twice
mpid, mmid = "cccccccccccc", "dddddddddddd"
server.q("INSERT INTO projects(id,name,created,status,mesh_id) VALUES(?,?,?,?,?)", mpid, "The Moon", 1.0, "done", mmid, write=True)
(server.MESHES / mmid).mkdir(parents=True)
(server.MESHES / mmid / gyms.RECORD).write_text(json.dumps(moon(names)))
gyms.assign(server.GYMS, mpid, 47.6, -122.3)
assert call(f"/api/boards/captures/{mpid}", "POST", {"decision": "confirm", "variant": "moonboard-masters-2019"}, "s3cret")[0] == 200
drain()
assert server.BOARDS.holds_of(mpid)["ok"] and next(b for b in call("/api/boards", token="s3cret")[1]["boards"] if b["id"] == "moonboard")["models"] == len(names)
view = call("/api/boards/shapes?family=moonboard", token="s3cret")[1]
c9 = next(x for x in view["shapes"] if x["shape"] == "C9")
assert view["of"] == 198 and c9["label"] == "Masters 2019" and c9["twins"] == ["H14"] and len(view["shapes"]) == len(names), view["of"]

# ---- a board's page (/api/boards/<family>, editors'): its library's holds, each with where on the board it was found
# set, sorted, hidden and deleted as a gym's are; a deleted hold's sites are no longer counted as having a model
import holdlib  # noqa: E402
import holdtypes  # noqa: E402

assert call(f"/api/boards/captures/{mpid}", "POST", {"decision": "clear"}, "s3cret")[0] == 200
drain()
hpid, hmid = "eeeeeeeeeeee", "ffffffffffff"
hex_of = lambda lib: "000000ff" if lib == "twin" else f"{int(lib[1:]):08x}"  # noqa: E731
hrec = moon(names)
for h in hrec["holds"]:
    h["lib"], h["p"] = hex_of(h["lib"]), h["matrix"][12:15]
server.q("INSERT INTO projects(id,name,created,status,mesh_id) VALUES(?,?,?,?,?)", hpid, "The Moon again", 1.0, "done", hmid, write=True)
server.q("INSERT INTO meshes(id,name,created,source) VALUES(?,?,?,?)", hmid, "The Moon again", 1.0, f"project:{hpid}", write=True)
(server.MESHES / hmid).mkdir(parents=True)
(server.MESHES / hmid / gyms.RECORD).write_text(json.dumps(hrec))
gyms.assign(server.GYMS, hpid, 47.6, -122.3)
bdir = gyms.board_dir(server.BOARD_LIBS, "moonboard")
lib = holdlib.Library(bdir)
lib.holds = [{"id": lid, "kind": "hold", "r_m": 0.04, "h_m": 0.03, "seen": 0.5, "full": False, "count": 1, "faces": 100, "model_v": 1,
              "instances": [{"mesh": hmid, "hold": h["id"], "project": hpid, "seen": 0.5} for h in hrec["holds"] if h["lib"] == lid]}
             for lid in sorted({h["lib"] for h in hrec["holds"]})]
lib.save()
assert call(f"/api/boards/captures/{hpid}", "POST", {"decision": "confirm", "variant": "moonboard-masters-2019"}, "s3cret")[0] == 200
drain()
models = lambda: next(b for b in call("/api/boards", token="s3cret")[1]["boards"] if b["id"] == "moonboard")["models"]  # noqa: E731
assert models() == len(names)
assert call("/api/boards/moonboard")[0] == 403 and call("/api/boards/nope", token="s3cret")[0] == 404
code, page = call("/api/boards/moonboard", token="s3cret")
assert code == 200 and page["name"] == "MoonBoard" and len(page["library"]) == len(names) - 1 and page["names"] == {hmid: "The Moon again"}, (code, page)
twin = next(h for h in page["library"] if h["id"] == "000000ff")
assert [x["site"] for x in twin["sites"]] == ["C9", "H14"] and twin["sites"][0]["label"] == "Masters 2019" and len(twin["sightings"]) == 2
assert twin["gyms"] == [{"id": gym["id"], "name": gym["name"]}] and twin["state"] == "shown" and twin["type"] == "unsorted" and twin["glb"].startswith("/boards/moonboard/holds/000000ff.glb")
assert [x["mesh"] for x in page["meshes"]] == [hmid] and page["captures"][-1]["ok"]
code, got = call("/api/boards/moonboard/holds/000000ff/photos", token="s3cret")
assert code == 200 and [s["mesh"] for s in got["sightings"]] == [hmid, hmid], got
one = hex_of("l0")
assert call("/api/boards/moonboard/holds", "POST", {"ids": [one], "state": "hidden"})[0] in (401, 403)
assert call("/api/boards/moonboard/holds", "POST", {"ids": ["12345678"], "state": "hidden"}, "s3cret")[0] == 404
assert call("/api/boards/moonboard/holds", "POST", {"ids": [one], "type": "nope"}, "s3cret")[0] == 400
assert call("/api/boards/moonboard/holds", "POST", {"ids": [one], "state": "hidden", "type": "jug"}, "s3cret") == (200, {"marked": 1})
assert call("/api/boards/moonboard/holds", "POST", {"ids": ["000000ff"], "state": "deleted"}, "s3cret")[0] == 200
page = call("/api/boards/moonboard", token="s3cret")[1]
assert all(m["joint"] is False for m in page["meshes"]), "no capture meshed with the others here"
st = {h["id"]: (h["state"], h["type"], h["typed"]) for h in page["library"]}
assert st[one] == ("hidden", "jug", True) and st["000000ff"][0] == "deleted", st
said = holdtypes.marks(bdir)[one]
assert {k: said[k] for k in ("state", "type")} == {"state": "hidden", "type": "jug"} and said["state_at"] > 0 and said["state_by"]["role"] == "owner", said
assert st[one] and next(h for h in page["library"] if h["id"] == one)["state_said"]["at"] == said["state_at"]
assert holdtypes.history(bdir, one)[-1]["said"] == {"state": "hidden", "type": "jug"}, "kept, and who said it"
assert models() == len(names) - 2, "a deleted hold's two sites have no model now"
assert call("/api/boards/moonboard/holds", "POST", {"ids": ["000000ff"], "state": "shown"}, "s3cret")[0] == 200 and models() == len(names)
# bad: several at once (deleted with it), why said after; editors see who said so; restoring takes it off
two = [one, hex_of("l1")]
assert call("/api/boards/moonboard/holds", "POST", {"ids": two, "bad": {"reasons": ["nope"]}}, "s3cret")[0] == 400
assert call("/api/boards/moonboard/holds", "POST", {"ids": two, "bad": True}, "s3cret") == (200, {"marked": 2})
assert call("/api/boards/moonboard/holds", "POST", {"ids": two, "bad": {"reasons": ["wall", "rough"], "note": " a bump "}}, "s3cret")[0] == 200
page = call("/api/boards/moonboard", token="s3cret")[1]
said = {h["id"]: h for h in page["library"]}
assert all(said[h]["state"] == "hidden" and said[h]["bad"]["reasons"] == ["wall", "rough"] and said[h]["bad"]["note"] == "a bump" for h in two), said[one]
assert said[one]["bad"]["by"]["role"] == "owner" and said[one]["bad"]["was"] == "hidden" and "snapshot" not in said[one]["bad"] and dict(page["bad_reasons"])["wall"]
kept = holdtypes.marks(bdir)[one]["bad"]["snapshot"]
assert kept["faces"] == 100 and kept["holdlib"] == holdlib.VERSION and kept["of"][0]["mesh"] == hmid, kept
assert call("/api/boards/moonboard/holds", "POST", {"ids": [one], "state": "shown"}, "s3cret")[0] == 200
assert "bad" not in holdtypes.marks(bdir).get(one, {}) and holdtypes.marks(bdir)[two[1]]["bad"]
log = [json.loads(x) for x in (bdir / holdtypes.BAD_LOG).read_text().splitlines()]
assert [x.get("bad") or x.get("cleared") for x in log] == [two, two, [one]] and log[1]["reasons"] == ["wall", "rough"], log
# a hold's models before its present one are kept, and shown to editors alone: the latest holdlib.WAS_KEPT
lib = holdlib.Library(bdir)
e = next(x for x in lib.holds if x["id"] == one)
H, M = np.full((9, 9), 0.02, np.float32), np.ones((9, 9), bool)
V, F = np.array([[0, 0, 0], [0.01, 0, 0], [0, 0.01, 0.01]], np.float32), np.array([[0, 1, 2]], np.int32)
for k in range(holdlib.WAS_KEPT + 2):
    lib._keep_model(e, H, M, V, F, None, 0.5 + k / 100, {"mesh": hmid})
lib.save()
v_now = e["model_v"]
assert [w["model_v"] for w in e["was"]] == list(range(v_now - holdlib.WAS_KEPT, v_now)) and e["was"][-1]["seen"] == round(0.5 + (holdlib.WAS_KEPT) / 100, 3)
assert not holdlib.was_path(bdir, one, v_now - holdlib.WAS_KEPT - 1).exists() and holdlib.was_path(bdir, one, v_now - 1).is_file()
h = next(x for x in call("/api/boards/moonboard", token="s3cret")[1]["library"] if x["id"] == one)
assert h["model"]["v"] == v_now and h["model"]["mesh"] == hmid and h["was"][0]["v"] == v_now - 1 and h["was"][0]["glb"].endswith(f"/{one}.v{v_now - 1}.glb"), h["was"][:2]
def fetch(path, token=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(B + path, headers={"Authorization": f"Bearer {token}"} if token else {})) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as err:
        return err.code, b""
assert fetch(h["was"][0]["glb"], "s3cret") == (200, holdlib.was_path(bdir, one, v_now - 1).read_bytes()) and fetch(h["was"][0]["glb"])[0] in (401, 403, 404)
# coarse models: the startup pass hides them as the coarse check, and the page tells them apart for an editor
lib = holdlib.Library(bdir)
for x in lib.holds:
    x.pop("coarse_v", None)
lib.save()      # (with the made-up models' density far over 1, nothing's hidden)
free = [x["id"] for x in holdlib.Library(bdir).holds if not (holdtypes.marks(bdir).get(x["id"]) or {}).get("state") and x.get("faces")]
assert free, "some hold to hide"
was_coarse, holdtypes.COARSE_PER_CM2 = holdtypes.COARSE_PER_CM2, 1e9
lib = holdlib.Library(bdir)
for x in lib.holds:
    x.pop("coarse_v", None)
    x["area_m2"] = x.get("area_m2") or 0.005       # (the made-up entries have none)
(bdir / holdlib.FILE).write_text(json.dumps({"v": holdlib.VERSION, "holds": lib.holds}))     # as before the check: the startup pass does it
server._gym_job(("coarse",))
page = {x["id"]: x for x in call("/api/boards/moonboard", token="s3cret")[1]["library"]}
assert all(page[i]["state"] == "hidden" and page[i]["state_said"]["rule"] and page[i]["coarse"] is not None for i in free if i in page), [page[i] for i in free if i in page][:1]
assert call("/api/boards/moonboard/holds", "POST", {"ids": free[:1], "state": "shown"}, "s3cret")[0] == 200 and holdtypes.marks(bdir)[free[0]].get("kept")
holdtypes.COARSE_PER_CM2 = was_coarse
# a board capture's mesh shown cut at the board's sides: its grid's holds kept, the gym's own beside it not
had_identified = server.BOARDS.identified
server.BOARDS.identified = lambda: [{**tg, "mesh": "cropme", "variant": "tb1-full"}]
crop = server.board_crop("cropme", MPU)
server.BOARDS.identified = had_identified
kept = lambda h: all(np.dot(c[:3], np.array(h["matrix"]).reshape(4, 4).T[:3, 3]) + c[3] >= 0 for c in crop)  # noqa: E731
assert crop and all(kept(h) for h in tr["holds"] if h["truth"]), "every hold on its grid kept"
assert not any(kept(h) for h in tr["holds"] if h["id"].startswith("stray")), "the gym's own holds a metre past its side cut off"
assert server.board_crop("nothere", MPU) is None
print("ok")
