#!/usr/bin/env python3
"""What a hand gets from a patch of surface (grip.py), on holds of known shape (gripshapes.py): how deep, how wide,
how they lean and which way they're pulled; that a record turned is the record of the hold turned; and that a hold in a
rough mesh, turned, on a leaning wall, is nearest its own model. Offline, half a minute or so."""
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

I = np.eye(3)
D = grip.directions()
assert D.shape == (162, 3) and np.allclose(np.linalg.norm(D, axis=1), 1) and np.allclose(D[grip.opposite()], -D)
DOWN = int(np.argmax(D @ [0, -1, 0]))
assert np.allclose(D[DOWN], [0, -1, 0]), "the ways along the axes are among the directions"


def made(shape, **kw):
    return grip.patch(*shape, [0, 0, 0], I, 1.0, wall=True, **kw)


# ---------------------------------------------------------------------------------------- samples: every bit of area once
for shape in (gs.ledge(20, 100), gs.block(), gs.dome(), gs.pocket()):
    V, F = shape
    area = 0.5 * np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1).sum()
    P, N, A = grip.samples(V, F, 2.5)
    assert abs(A.sum() - area) < 1e-6 * area and np.allclose(np.linalg.norm(N, axis=1), 1)
    middle = np.array([V[:, 0].mean(), V[:, 1].mean(), max(5.0, V[:, 2].mean() / 2)])
    assert A[((P - middle) * N).sum(1) > 0].sum() > 0.9 * area, "the shapes' faces look outwards"

# ------------------------------------------------------------------------------------------------- how deep: an edge's top
# a strip d deep under a disc of radius r covers this share of it
strip = lambda d, r: 1.0 if d >= 2 * r else (2 / math.pi) * (math.asin(d / (2 * r)) + (d / (2 * r)) * math.sqrt(1 - (d / (2 * r)) ** 2))  # noqa: E731
for depth in (4, 8, 12, 20, 30, 45):
    rec = made(gs.ledge(depth, 100))
    for si, rho in enumerate(grip.SCALES_MM[:3]):
        assert abs(rec["fit"][DOWN, si] - strip(depth, rho)) < 0.07, (depth, rho, rec["fit"][DOWN], strip(depth, rho))
    about = grip.summary(rec)
    assert abs(about["depth_mm"] - depth) <= max(1.5, 0.08 * depth) and about["way"] == "down" and abs(about["lean_deg"]) < 4, (depth, about)
    assert about["kind"] == ("crimp" if depth <= 8 else "ledge" if depth >= 45 else "edge"), (depth, about)
    assert 3 <= about["fingers"] <= 5, about
assert grip.summary(made(gs.ledge(20, 45)))["fingers"] == 2

# ------------------------------------------------------------------------------- which way it leans, and which way it's pulled
for lean in (-25, -10, 10, 25):
    about = grip.summary(made(gs.ledge(20, 100, lean)))
    assert abs(about["lean_deg"] - lean) < 4 and abs(about["depth_mm"] - 20) < 3, (lean, about)
assert grip.summary(made(gs.jug()))["kind"] == "jug"
V, F = gs.ledge(20, 100)
assert "undercling" in grip.summary(made((gs.turn(V, 180), F)))["way"]
assert grip.summary(made((gs.turn(V, 90), F)))["way"] == "to the right"        # its top faces left: pulled to the right
assert grip.summary(made((gs.turn(V, -90), F)))["way"] == "to the left"

# ------------------------------------------------------------------------------------- pockets: how many fingers, and too few
one, two, three = (grip.summary(made(gs.pocket(w, 25, 25))) for w in (20, 40, 60))
assert (one["fingers"], two["fingers"], three["fingers"]) == (1, 2, 3) and one["kind"] == two["kind"] == "pocket", (one, two, three)
slot = made(gs.pocket(12, 25, 25))          # too narrow for a finger: only its rim holds anything
assert slot["fit"][DOWN, 1] < 0.5 * made(gs.pocket(20, 25, 25))["fit"][DOWN, 1], slot["fit"][DOWN]

# --------------------------------------------------------------------------------------------------- pinches, and slopers
rail = made(gs.block(40, 120, 40))
assert grip.summary(rail)["kind"] == "pinch" and rail["pinch"].max() > 0.9
assert made(gs.block(150, 120, 40))["pinch"].max() < 0.5, "too wide for a hand"
assert made(gs.pocket(60, 60, 30))["pinch"].max() < 0.5, "the two sides of a hole face each other: nothing to pinch"
dome = made(gs.dome())
assert grip.summary(dome)["kind"] == "sloper" and dome["fit"][DOWN, 1] < 0.1

# --------------------------------------------------------------------- a bare wall holds only pulls into it, and adds nothing
flat = grip.patch(*gs._quads([[(-300, -300, 0), (300, -300, 0), (300, 300, 0), (-300, 300, 0)]]), [0, 0, 0], I, 1.0)
assert np.allclose(flat["fit"], grip.bare([0, 0, 1])[:, None], atol=0.03) and np.allclose(flat["out"], [0, 0, 1])
assert grip.beyond(flat).max() < 0.03 and grip.summary(flat)["kind"] == "nothing to hold"

# ------------------------------------------------------------------- a record turned is the record of the hold turned
w = grip.pulls()
assert abs(w.sum() - 1) < 1e-9 and abs(grip.pulls("foot").sum() - 1) < 1e-9
library = {
    "crimp6": gs.ledge(6, 90), "crimp10": gs.ledge(10, 90), "edge15": gs.ledge(15, 90), "edge20": gs.ledge(20, 100),
    "incut20": gs.ledge(20, 100, 15), "slope20": gs.ledge(20, 100, -15), "edge30": gs.ledge(30, 100), "ledge45": gs.ledge(45, 120),
    "jug": gs.jug(), "mono": gs.pocket(20, 25, 25), "two": gs.pocket(40, 25, 25), "three": gs.pocket(60, 25, 30),
    "rail40": gs.block(40, 120, 40), "rail60": gs.block(60, 140, 50), "dome": gs.dome(), "dome60": gs.dome(60, 30), "short20": gs.ledge(20, 45),
}
recs = {k: made(v) for k, v in library.items()}
names = list(recs)
for name in ("edge20", "two", "rail40", "jug"):
    V, F = library[name]
    for deg in (10, 37, 90, 180):
        again = made((gs.turn(V, deg), F))
        assert grip.differ(again, grip.turned(recs[name], gs.spin(deg)), w) < 0.045, (name, deg)
    assert grip.differ(made((gs.turn(V, 37), F)), recs[name], w) > 0.2, "and not the record unturned"
assert np.allclose(grip.turned(recs["jug"], I)["fit"], recs["jug"]["fit"], atol=1e-6)
# different holds are further apart than a hold and itself turned back
apart = np.array([[grip.differ(recs[a], recs[b], w) for b in names] for a in names])
assert (apart[~np.eye(len(names), dtype=bool)] > 0.03).all(), apart.round(3).min()
assert apart[names.index("crimp6"), names.index("crimp10")] < apart[names.index("crimp6"), names.index("edge20")] < apart[names.index("crimp6"), names.index("jug")]


# ------------------------------------------------------------- the way up of a hold with one edge or face to grab
for name in ("edge20", "crimp10", "jug", "slope20", "incut20", "short20"):
    V, F = library[name]
    for deg in (0, 37, 90, -120, 180):
        up = grip.upright(made((gs.turn(V, deg), F)))
        assert up is not None and abs((up + deg + 180) % 360 - 180) < 8, (name, deg, up)
    back = grip.summary(grip.turned(made((gs.turn(V, 90), F)), grip.spun(grip.upright(made((gs.turn(V, 90), F))))))
    assert back["way"] == "down", (name, back)
assert grip.upright(recs["rail40"]) is None and grip.upright(recs["dome"]) is None, (grip.upright(recs["rail40"]), grip.upright(recs["dome"]))
assert grip.upright(recs["two"]) is None, "a pocket holds a pull up as well as down: no one way up"
assert grip.upright(flat) is None


# ------------------------------------------------- in a mesh as a boulder's, turned, on a leaning wall: nearest its own model
STACK = np.stack([grip.vector(recs[n]) for n in names])


def nearest(V, F, k: int):
    """The library hold (and how unlike) nearest a hold meshed with its wall round it, turned and leaning by k's."""
    deg, lean = (37 * k) % 360, [-10, 0, 15, 30][k % 4]
    R = gs.tilt(lean) @ gs.spin(deg)                    # the hold's own frame -> the world's
    frame = grip.frame_of([0, 1, 0], R @ [0, 0, 1.0])
    got = grip.patch(V @ R.T, F, [0, 0, 0], frame, 1.0, out=R @ [0, 0, 1.0])
    wall = frame @ gs.tilt(lean)                        # the library's holds on that wall, at every turn, in the patch's frame
    counts = (grip.pulls("hand", wall @ [0, 0, 1.0])[:, None] * grip.channels(got["edge_mm"])[None, :])[None]
    unlike = np.stack([replica._differ(grip.vector(got)[None], counts, replica._turned_stack(STACK, wall @ gs.spin(t)))[0] for t in range(0, 360, 10)])
    best = unlike.min(0)
    return names[int(best.argmin())], float(best.min()), got


for k, (name, shape) in enumerate(library.items()):
    V, F = gs.finer(*gs.on_wall(*shape, 400, 10), 3.4)
    who, unlike, got = nearest(V, F, k)
    assert who == name and unlike < 0.07, (name, who, unlike)
    assert abs(got["edge_mm"] - 3.4) < 1.5 and grip.coarseness(got["edge_mm"]) == 0
# with a mesh's roughness, it's the hold or one much like it
like = {"crimp6": ("crimp10",), "crimp10": ("crimp6", "edge15"), "edge15": ("crimp10", "edge20", "short20"), "edge20": ("edge15", "edge30", "short20"),
        "incut20": ("edge20",), "slope20": ("edge20", "edge15"), "edge30": ("edge20", "ledge45"), "ledge45": ("edge30",), "jug": ("ledge45",),
        "mono": ("two",), "two": ("mono", "three"), "three": ("two",), "rail40": ("rail60",), "rail60": ("rail40",), "dome": ("dome60",),
        "dome60": ("dome",), "short20": ("edge15", "edge20")}
right = 0
for k, (name, shape) in enumerate(library.items()):
    V, F = gs.finer(*gs.on_wall(*shape, 400, 10), 5)
    who, unlike, _ = nearest(gs.rough(V, 0.5, seed=k), F, k)
    assert who == name or who in like[name], (name, who, unlike)
    right += who == name
assert right >= 10, right

# -------------------------------------------------------- a coarse mesh: the library's holds made as coarse are nearer to it
assert [grip.coarseness(e) for e in (1, 3, 5, 8, 12, 30)] == [0, 0, 5, 10, 10, 20]
nearer = 0
for name in ("edge20", "two", "ledge45", "crimp10", "dome"):
    shape = library[name]
    rock = grip.patch(*gs.coarse(*shape, 10, 150), [0, 0, 0], I, 1.0, out=[0, 0, 1])
    assert grip.coarseness(rock["edge_mm"]) == 10, rock["edge_mm"]
    c = grip.channels(rock["edge_mm"])
    nearer += grip.differ(rock, made(shape, blur_mm=10), w, c) < grip.differ(rock, recs[name], w, c)
assert nearer >= 4, nearer
assert grip.channels(15)[0] < grip.channels(0)[0] and abs(grip.channels(15).sum() - 1) < 1e-9

# ------------------------------------------------ what a mesher bridged over, where no photo saw: how much, and said
V, F = gs.finer(*gs.ledge(20, 100), 3)
area = lambda V, F: 0.5 * np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1).sum()  # noqa: E731
low = np.array([[-50.0, -20, 25], [50.0, -20, 25], [0, -80.0, 0], [-60, 40.0, 0], [60, 40.0, 0]])    # long triangles from its lip to the wall
Vb = np.vstack([V, low])
for tris, said in (([[0, 2, 1]], "% of it not seen"), ([[0, 2, 1], [0, 1, 4], [0, 4, 3]], "too little of it seen to say")):
    Fb = np.vstack([F, np.array(tris) + len(V)])
    rec = made((Vb, Fb), guess=True)
    share = (area(Vb, Fb) - area(V, F)) / area(Vb, Fb)
    assert abs(rec["guessed"] - share) < 0.02 and (share >= grip.GUESS_MOST) == (len(tris) > 1), (rec["guessed"], share)
    about = grip.summary(rec)
    assert said in about["text"] and abs(about["guessed"] - share) < 0.03, about
    assert grip.turned(rec, gs.spin(30))["guessed"] == rec["guessed"]
    assert made((Vb, Fb))["guessed"] == 0 and "seen" not in grip.summary(made((Vb, Fb)))["text"], "only a mesh from photos is asked"
assert made((V, F), guess=True)["guessed"] == 0 and made(gs.finer(*gs.dome(), 6), guess=True)["guessed"] == 0
bridged = rec

# ---------------------------------------------------------------------------------------------------------------- files
with tempfile.TemporaryDirectory() as tmp:
    path = pathlib.Path(tmp) / "a.npz"
    grip.save(path, {0.0: recs["jug"], 5.0: recs["two"], 10.0: bridged}, stamp=np.array([1.0, 2.0]))
    got, more = grip.load(path)
    assert got["10.0"]["guessed"] == bridged["guessed"] > 0.5 and got["0.0"]["guessed"] == 0
    assert set(got) == {"0.0", "5.0", "10.0"} and np.allclose(got["0.0"]["fit"], recs["jug"]["fit"]) and list(more["stamp"]) == [1.0, 2.0]
    assert got["5.0"]["samples"] == recs["two"]["samples"] and abs(got["5.0"]["edge_mm"] - recs["two"]["edge_mm"]) < 1e-9
    assert grip.summary(got["0.0"]) == grip.summary(recs["jug"])
    assert grip.load(pathlib.Path(tmp) / "none.npz") is None

print("ok")
