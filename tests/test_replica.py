#!/usr/bin/env python3
"""Replicas of climbs on a gym's walls (replica.py): a made-up climb of holds of known shape on a leaning rock face,
set in a made-up gym whose library has those shapes among others. Offline, a minute or so."""
from __future__ import annotations

import math
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping")
    sys.exit(0)
import grip  # noqa: E402
import gripshapes as gs  # noqa: E402
import replica  # noqa: E402

SHAPES = {
    "crimp8": gs.ledge(8, 90), "edge14": gs.ledge(14, 90), "edge20": gs.ledge(20, 100), "incut20": gs.ledge(20, 100, 20),
    "slope20": gs.ledge(20, 100, -20), "edge30": gs.ledge(30, 100), "ledge45": gs.ledge(45, 120), "jug": gs.jug(),
    "mono": gs.pocket(20, 25, 25, body=90), "two": gs.pocket(40, 25, 25, body=100), "rail40": gs.block(40, 120, 40),
    "rail60": gs.block(60, 140, 50), "dome": gs.dome(), "dome60": gs.dome(60, 30), "short20": gs.ledge(20, 45),
}

# ------------------------------------------------------------------------------------------ the assignment, by itself
rng = np.random.default_rng(3)
for n, m in ((1, 1), (3, 3), (4, 9), (7, 7)):
    for _ in range(20):
        cost = rng.random((n, m))
        got = replica._assign(cost)
        assert len(set(got.tolist())) == n, "a column each"
        import itertools
        best = min(sum(cost[i, c] for i, c in enumerate(cols)) for cols in itertools.permutations(range(m), n)) if m <= 7 or n <= 4 else None
        if best is not None:
            assert abs(cost[np.arange(n), got].sum() - best) < 1e-9, (n, m)


# ------------------------------------------------------------------------------------------------------- a made-up climb
def rock(placed: list[dict], lean_deg: float, yaw_deg: float, units: float = 0.5, size=(2.4, 3.2), noise_mm: float = 0.0, seed: int = 0, bend=None):
    """A rock face `size` metres, leaning `lean_deg` over and facing `yaw_deg` round, with holds on it: [{"shape", "at":
    (x, y) metres from its bottom left, "turn": degrees}], meshed in triangles of a few millimetres round the holds (as
    a mesh fine enough to show them would be) and of 20 cm elsewhere. With bend (how far up, metres; degrees), the face
    above there leans back by that much more: a lip. Returns (V, F in the mesh's units, the holds' middles there)."""
    big, small = 200.0, 200.0 / 60
    nx, ny = int(size[0] * 1000 / big), int(size[1] * 1000 / big)
    at = np.array([o["at"] for o in placed]) * 1000
    Vs, Fs, n = [], [], 0
    for i in range(nx):
        for j in range(ny):
            mid = np.array([(i + 0.5) * big, (j + 0.5) * big])
            k = 60 if (np.abs(at - mid).max(1) < 2.2 * big).any() else 1
            g = np.arange(k + 1) * (big / k)
            X, Y = np.meshgrid(i * big + g, j * big + g, indexing="ij")
            a, b = np.meshgrid(np.arange(k), np.arange(k), indexing="ij")
            c0, c1, c2, c3 = (a * (k + 1) + b).ravel(), ((a + 1) * (k + 1) + b).ravel(), ((a + 1) * (k + 1) + b + 1).ravel(), (a * (k + 1) + b + 1).ravel()
            Vs.append(np.c_[X.ravel(), Y.ravel(), np.zeros(X.size)])
            Fs.append(np.vstack([np.c_[c0, c1, c2], np.c_[c0, c2, c3]]) + n)
            n += X.size
    for one in placed:
        V, F = gs.finer(*SHAPES[one["shape"]], small)
        Vs.append(gs.turn(V, one.get("turn", 0)) + [one["at"][0] * 1000, one["at"][1] * 1000, 0])
        Fs.append(np.asarray(F) + n)
        n += len(V)
    V, F = np.vstack(Vs), np.vstack(Fs)
    if noise_mm:
        V = gs.rough(V, noise_mm, seed)
    R = replica._yaw(yaw_deg) @ gs.tilt(lean_deg)

    def to(P):
        P = np.array(P, float).reshape(-1, 3)
        if bend:
            up = P[:, 1] > bend[0] * 1000
            P[up] = (P[up] - [0, bend[0] * 1000, 0]) @ gs.tilt(-bend[1]).T + [0, bend[0] * 1000, 0]
        return (P @ R.T + [7000.0, 400.0, -3000.0]) / 1000 / units
    return to(V), F, [to([o["at"][0] * 1000, o["at"][1] * 1000, 0])[0] for o in placed]


PLACED = [
    {"shape": "jug", "at": (0.9, 0.5), "turn": 0, "role": "start"},
    {"shape": "edge20", "at": (1.35, 0.62), "turn": 0, "role": "start"},
    {"shape": "two", "at": (1.1, 1.1), "turn": 0, "role": "hand"},
    {"shape": "incut20", "at": (1.5, 1.45), "turn": 90, "role": "hand"},
    {"shape": "rail40", "at": (0.95, 1.8), "turn": 0, "role": "hand"},
    {"shape": "crimp8", "at": (1.4, 2.15), "turn": 0, "role": "hand"},
    {"shape": "dome", "at": (0.8, 2.5), "turn": 0, "role": "hand"},
    {"shape": "ledge45", "at": (1.2, 2.9), "turn": 0, "role": "finish"},
    {"shape": "short20", "at": (1.0, 0.15), "turn": 0, "role": "foot"},
]
V, F, mids = rock(PLACED, lean_deg=20, yaw_deg=40)
holds = [{"id": f"h{i}", "p": list(p), "role": o["role"]} for i, (o, p) in enumerate(zip(PLACED, mids))]
cl = replica.climb(V, F, holds, 0.5)
assert len(cl["holds"]) == len(PLACED) and not any(h["unseen"] for h in cl["holds"])
assert all(grip.coarseness(h["rec"]["edge_mm"]) == 0 for h in cl["holds"]), [h["rec"]["edge_mm"] for h in cl["holds"]]
for h in cl["holds"]:
    assert abs(h["overhang_deg"] - 20) < 3, h["overhang_deg"]
assert abs(math.degrees(math.atan2(cl["facing"][0], cl["facing"][2])) - 40) < 3, cl["facing"]
kinds = [h["summary"]["kind"] for h in cl["holds"]]
assert kinds[0] == "jug" and kinds[4] == "pinch" and kinds[5] == "crimp" and kinds[2] == "pocket", kinds
assert abs(cl["holds"][1]["summary"]["depth_mm"] - 20) < 3, cl["holds"][1]["summary"]
# a 20 mm edge with a level top on rock leaning 20 degrees over: its top faces 20 degrees away from that face
assert abs(cl["holds"][1]["summary"]["lean_deg"] + 20) < 6, cl["holds"][1]["summary"]

# ------------------------------------------------------------------------------------------------------- a made-up gym
library = [replica.library_hold(name, *shape, mm_per_unit=1.0, count=2) for name, shape in SHAPES.items()]
by_name = {h["id"]: h for h in library}
assert by_name["jug"]["summary"]["kind"] == "jug" and by_name["rail40"]["summary"]["kind"] == "pinch", (by_name["jug"]["summary"], by_name["rail40"]["summary"])
assert set(by_name["edge20"]["recs"]) == set(grip.COARSE_MM)


def wall(pid: str, lean: float, yaw: float, o, w: float = 4.0, h: float = 4.0):
    R = replica._yaw(yaw) @ gs.tilt(lean)
    return replica.panel(pid, o, R[:, 0], R[:, 1], R[:, 2], np.ones((int(h / 0.05), int(w / 0.05)), bool))


panels = [wall("upright", 0, 0, [0, 0, 0]), wall("steep", 20, 0, [4.0, 0, 0]), wall("slab", -10, 90, [8.0, 0, 0])]
assert [p["overhang_deg"] for p in panels] == [0.0, 20.0, -10.0], [p["overhang_deg"] for p in panels]
gym = {"panels": panels, "library": library}

# ------------------------------------------------------------------------------------------------- set anywhere: free
plan = replica.plan(cl, gym, "free")
assert plan["found"] and len(plan["holds"]) == len(PLACED)
for o, h in zip(PLACED, plan["holds"]):
    assert h["panel"] == "steep", (o["shape"], h["panel"])                 # the wall as steep as the rock
    assert h["lib"] == o["shape"], (o["shape"], h["lib"], h["unlike"], h["others"])
    assert h["unlike"] < 0.06, (o["shape"], h["unlike"])
    turn = (h["turn_deg"] - o["turn"]) % 360
    same = (0, 180) if o["shape"] in ("rail40", "mono", "two") else (0,) if o["shape"] != "dome" else None    # a dome is the same at any turn
    assert same is None or min(min(abs(turn - s), 360 - abs(turn - s)) for s in same) <= 10, (o["shape"], h["turn_deg"])
    assert h["spacing_cm"] < 1.0 and abs(h["off_wall_cm"]) < 1.0 and abs(h["wall_deg"]) < 3, h
    # the gym's hold as it's put reads as the rock's does: as deep, and facing the same way
    assert abs(h["hold"]["depth_mm"] - h["rock"]["depth_mm"]) < 0.3 * h["rock"]["depth_mm"] + 3, (h["hold"], h["rock"])
    assert o["shape"] in ("dome", "rail40") or abs(h["hold"]["lean_deg"] - h["rock"]["lean_deg"]) < 12, (h["hold"], h["rock"])
# the holds are as far apart on the wall as on the rock, and the same way round
P = np.array([h["p"] for h in plan["holds"]])
X = np.array([h["x"] for h in cl["holds"]])
for i in range(len(P)):
    for j in range(i):
        assert abs(np.linalg.norm(P[i] - P[j]) - np.linalg.norm(X[i] - X[j])) < 0.02, (i, j)
assert P[7][1] - P[0][1] > 2.0, "the finish is above the start"
assert plan["totals"]["missing"] == 0 and plan["totals"]["spacing_cm"] < 1 and plan["totals"]["unlike"] < 0.05, plan["totals"]

# no more of a hold than the gym has: two climbs' worth of jugs asked of a library with one
once = [dict(h, count=1) for h in library]
two = [{"id": "a", "p": list(mids[0]), "role": "hand"}, {"id": "b", "p": list(mids[0] + np.array([0.0, 0.0, 0.0])), "role": "hand"}]
V2, F2, mids2 = rock([{"shape": "jug", "at": (0.8, 1.0)}, {"shape": "jug", "at": (1.6, 1.0)}], 20, 40)
cl2 = replica.climb(V2, F2, [{"id": "a", "p": list(mids2[0])}, {"id": "b", "p": list(mids2[1])}], 0.5)
got = replica.plan(cl2, {"panels": panels, "library": once}, "free")
assert sorted(h["lib"] == "jug" for h in got["holds"]) == [False, True], [h["lib"] for h in got["holds"]]
got = replica.plan(cl2, gym, "free")
assert [h["lib"] for h in got["holds"]] == ["jug", "jug"]

# a hold whose model is part a mesher's guess is passed over for one as good that was seen, and said where it's used
part = {c: dict(r, guessed=0.4) for c, r in by_name["jug"]["recs"].items()}
twin = dict(by_name["jug"], id="jug half seen", recs=part, rec=part[grip.COARSE_MM[0]], guessed=0.4)
got = replica.plan(cl2, {"panels": panels, "library": [twin] + library}, "free")
assert [h["lib"] for h in got["holds"]] == ["jug", "jug"] and got["totals"]["guessed"] == 0, [h["lib"] for h in got["holds"]]
got = replica.plan(cl2, {"panels": panels, "library": [twin]}, "free")
assert got["totals"]["guessed"] == 2 and all(h["guessed"] == 0.4 and "40% of it not seen" in h["hold"]["text"] for h in got["holds"]), got["holds"]
assert "2 of the gym's holds part guessed" in replica.text(got)
# a model from photos: one evenly meshed is all seen, and one with triangles too long for its size to show a shape is all guess
assert replica.library_hold("seen", *gs.finer(*SHAPES["edge20"], 3), mm_per_unit=1.0, captured=True)["guessed"] == 0
speck = replica.library_hold("speck", *SHAPES["rail40"], mm_per_unit=1.0, captured=True)        # a dozen triangles 40 to 130 mm long
assert speck["guessed"] == 1 and speck["summary"]["text"] == "too little of it seen to say", speck["summary"]
assert by_name["edge20"]["guessed"] == 0, "a made shape's big faces are what it is"

# a gym with no wall as steep sets it on the nearest, and says how far off that is
flat = replica.plan(cl, {"panels": panels[:1], "library": library}, "free")
assert flat["found"] and all(h["panel"] == "upright" for h in flat["holds"])
assert abs(flat["totals"]["wall_deg"] + 20) < 3, flat["totals"]
# the holds are matched as gravity has them: the rock's level-topped edge wants one whose top is level on this wall too
edge = flat["holds"][1]
assert abs(edge["hold"]["lean_deg"] - edge["rock"]["lean_deg"]) < 12 or edge["lib"] in ("incut20", "edge20", "edge14"), edge

# a climb over a lip (the rock leans 40 degrees further back above 1.6 m), set on one flat wall: put there whole, its top
# holds would stand well off the wall, so it's unrolled onto it, and the holds stay about as far apart as the rock's
Vb, Fb, midb = rock(PLACED, lean_deg=10, yaw_deg=40, bend=(1.6, 40))
clb = replica.climb(Vb, Fb, [{"id": f"h{i}", "p": list(p), "role": o["role"]} for i, (o, p) in enumerate(zip(PLACED, midb))], 0.5)
assert abs(clb["holds"][0]["overhang_deg"] - 10) < 3 and abs(clb["holds"][7]["overhang_deg"] + 30) < 3, [h["overhang_deg"] for h in clb["holds"]]
lip = replica.plan(clb, {"panels": panels[:1], "library": library}, "free")
assert lip["found"] and max(abs(h["off_wall_cm"]) for h in lip["holds"]) > 15, [h["off_wall_cm"] for h in lip["holds"]]
assert lip["totals"]["spacing_cm"] < 4, lip["totals"]
Pb, Xb = np.array([h["p"] for h in lip["holds"]]), np.array([h["x"] for h in clb["holds"]])
worst = max(abs(np.linalg.norm(Pb[i] - Pb[j]) - np.linalg.norm(Xb[i] - Xb[j])) for i in range(len(Pb)) for j in range(i) if np.linalg.norm(Xb[i] - Xb[j]) < 1.2)
assert worst < 0.08, worst
assert Pb[7][1] > Pb[5][1] > Pb[2][1] > Pb[0][1], "and the same way up"

# a hold the mesh doesn't show is still placed, and said to be unseen; one described is matched as described
far = [dict(h) for h in holds]
far[5] = {"id": "h5", "p": list(np.array(mids[5]) + np.array(cl["holds"][5]["n"]) * 0.25 / 0.5), "role": "hand"}     # 25 cm off the rock
far[2] = {**far[2], "given": {"shape": "ledge", "depth": 45, "width": 120}}
cl3 = replica.climb(V, F, far, 0.5)
assert cl3["holds"][5]["unseen"] and cl3["holds"][5]["rec"] is None and cl3["holds"][2]["given"]
plan3 = replica.plan(cl3, gym, "free")
assert plan3["holds"][5]["unseen"] and plan3["holds"][5]["unlike"] is None and plan3["totals"]["unseen"] == 1
assert plan3["holds"][2]["lib"] in ("ledge45", "jug"), plan3["holds"][2]["lib"]

# ------------------------------------------------------------------------------------------------ as set: a spray wall
steep = panels[1]
frame = np.stack([steep["u"], steep["v"], steep["n"]], 1)
there, rng = [], np.random.default_rng(5)
for i, o in enumerate(PLACED):                 # the climb's own holds, somewhere on the steep wall, a little out of place
    at = np.array(o["at"]) + [1.1, 0.3] + rng.normal(0, 0.015, 2)
    there.append(replica.instance(f"s{i}", o["shape"], steep["o"] + at[0] * steep["u"] + at[1] * steep["v"], frame @ gs.spin(o["turn"])))
names = list(SHAPES)
for k in range(60):                            # and a wall's worth of others
    at = rng.uniform([0.2, 0.2], [3.8, 3.8])
    p = panels[k % 2]
    there.append(replica.instance(f"x{k}", names[k % len(names)], p["o"] + at[0] * p["u"] + at[1] * p["v"],
                                  np.stack([p["u"], p["v"], p["n"]], 1) @ gs.spin(float(rng.uniform(0, 360)))))
spray = {"panels": panels, "library": library, "set": there}
plan4 = replica.plan(cl, spray, "as set")
assert plan4["found"] and plan4["totals"]["missing"] == 0, plan4["totals"]
assert [h["set"] for h in plan4["holds"]] == [f"s{i}" for i in range(len(PLACED))], [h["set"] for h in plan4["holds"]]
assert plan4["totals"]["spacing_cm"] < 4, plan4["totals"]
# with one of them taken off the wall, that hold is missing (or stood in for by one near enough), the rest as before
plan5 = replica.plan(cl, {**spray, "set": [s for s in there if s["id"] != "s4"]}, "as set")
assert [h.get("set") for i, h in enumerate(plan5["holds"]) if i != 4] == [f"s{i}" for i in range(len(PLACED)) if i != 4]
assert plan5["holds"][4].get("missing") or plan5["holds"][4]["set"].startswith("x")
try:
    replica.plan(cl, gym, "as set")
    raise AssertionError("nothing set should be an error")
except ValueError:
    pass

# ---------------------------------------------------------------------------------------------- plans kept, and read
with tempfile.TemporaryDirectory() as tmp:
    gym_dir = pathlib.Path(tmp)
    kept = replica.keep(gym_dir, {**plan, "mesh": "0123456789ab", "set": "abcd"})
    assert kept["id"] and replica.kept(gym_dir, kept["id"])["holds"][0]["lib"] == plan["holds"][0]["lib"]
    assert [p["id"] for p in replica.listed(gym_dir)] == [kept["id"]] and "holds" not in replica.listed(gym_dir)[0]
    assert replica.kept(gym_dir, "nope") is None and replica.kept(gym_dir, "../x") is None

# holes in a captured hold's model count as guessed, in its record too (so its summary says so), and a whole one's doesn't change
_V, _F = np.array([[-0.05, -0.05, 0.03], [0.05, -0.05, 0.03], [0.05, 0.05, 0.03], [-0.05, 0.05, 0.03]]), np.array([[0, 1, 2], [0, 2, 3]])
_a, _b = (replica.library_hold("x", _V, _F, 0.06, missing=m) for m in (0.0, 0.4))
assert _a["guessed"] == 0.0 and abs(_b["guessed"] - 0.4) < 1e-9 and abs(_b["rec"]["guessed"] - 0.4) < 1e-9 and "not seen" in _b["summary"]["text"], _b["summary"]

# ------------------------------------------------------------------------------------------------- on T-nuts
# the steep wall's T-nuts every 20 cm: each hold is moved so that a bolt hole of its (one 3 cm right of the middle, for
# one shape; the middle for those whose holes weren't found) is over one, none taking two, and the spacing barely suffers
grid = np.array([(u, v) for u in np.arange(0.07, 4.0, 0.2) for v in np.arange(0.11, 4.0, 0.2)])
nutty = [dict(p, tnuts=grid if p["id"] == "steep" else np.zeros((0, 2))) for p in panels]
bolted = [dict(h, bolts=np.array([[0.03, 0.0, 0.02]]) if h["id"] == "jug" else None) for h in library]
on = replica.plan(cl, {"panels": nutty, "library": bolted}, "free", tnuts=True)
assert on["found"] and on["tnuts_on"] and on["totals"]["no_tnut"] == 0, on["totals"]
assert all(h["panel"] == "steep" for h in on["holds"]) and len({tuple(h["tnut"]) for h in on["holds"]}) == len(on["holds"])
for h in on["holds"]:
    bolt = np.array([0.03, 0.0]) if h["lib"] == "jug" else np.zeros(2)
    c, s_ = math.cos(math.radians(h["turn_deg"])), math.sin(math.radians(h["turn_deg"]))
    over = np.array(h["at"]) + np.array([[c, -s_], [s_, c]]) @ bolt
    assert np.linalg.norm(over - np.array(h["tnut"])) < 0.002, (h["lib"], over, h["tnut"])
    assert h["moved_cm"] <= 15 and h["bolt_found"] == (h["lib"] == "jug"), h
assert on["totals"]["spacing_cm"] < 12 and set(on["tnuts"]) == {"steep"}, on["totals"]
# T-nuts every 5 cm: hardly moved at all
dense = np.array([(u, v) for u in np.arange(0.0, 4.0, 0.05) for v in np.arange(0.0, 4.0, 0.05)])
on2 = replica.plan(cl, {"panels": [dict(p, tnuts=dense) for p in panels], "library": library}, "free", tnuts=True)
assert on2["totals"]["moved_cm"] < 4 and on2["totals"]["spacing_cm"] < 3, on2["totals"]
# too few T-nuts: those with none near are said to have none, and left where wanted
few = [dict(p, tnuts=np.array([[1.0, 1.0], [1.2, 1.4]]) if p["id"] == "steep" else np.zeros((0, 2))) for p in panels]
on3 = replica.plan(cl, {"panels": few, "library": library}, "free", tnuts=True)
assert on3["totals"]["no_tnut"] >= len(PLACED) - 2 and sum(1 for h in on3["holds"] if h["tnut"]) <= 2, on3["totals"]
try:
    replica.plan(cl, gym, "free", tnuts=True)
    raise AssertionError("no T-nuts known should be an error")
except ValueError:
    pass
# found holes as one across captures, and a hold's bolts from them
holes = replica.library_holes([{"holds": [{"lib": "L", "holes": [{"p": [0.01, 0.0, 0.03], "d_mm": 9, "views": 3, "bolt": True}, {"p": [0.05, 0.0, 0.01], "d_mm": 4, "views": 2, "bolt": False}]}]},
                               {"holds": [{"lib": "L", "holes": [{"p": [0.012, 0.002, 0.03], "d_mm": 10, "views": 2, "bolt": True}]}]}])
assert len(holes["L"]) == 2 and holes["L"][0]["views"] == 5 and holes["L"][0]["captures"] == 2, holes
assert replica.bolts_of(holes["L"], 0.05).shape == (1, 3)
assert replica.bolts_of([{"p": [0.0, 0.01, 0.02], "d_mm": 5.5, "bolt": False}], 0.05) is None, "a set screw's: the middle is the better guess"
assert replica.bolts_of([{"p": [0.2, 0.0, 0.02], "d_mm": 9, "bolt": True}], 0.05) is None, "not the hold's"

print("ok")
