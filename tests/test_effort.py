"""Offline tests of effort.py: a body's balance on its holds, the forces at them, and which muscles hold it, in poses
whose answers are known (standing, hanging, a plank, a dip, a lock-off, a front lever).
    ./venv/bin/python tests/test_effort.py"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))
import body  # noqa: E402
import effort  # noqa: E402

H = 1.75
UP = np.array([0.0, 1.0, 0.0])
floor = lambda p: UP  # noqa: E731


def standing(moved: dict | None = None) -> dict:
    """Someone 1.75 m standing on the floor (y up) facing +z, their left at +x, arms by their sides; joints in `moved`
    put elsewhere."""
    X = {19: [0, .95, 0], 18: [0, 1.48, 0], 17: [0, 1.72, 0], 0: [0, 1.62, .1]}
    for s, (sh, el, wr, hip, knee, ankle, toe, small, heel) in ((1, (5, 7, 9, 11, 13, 15, 20, 22, 24)), (-1, (6, 8, 10, 12, 14, 16, 21, 23, 25))):
        X |= {sh: [.19 * s, 1.44, 0], el: [.21 * s, 1.14, 0], wr: [.22 * s, .88, 0], hip: [.09 * s, .95, 0], knee: [.1 * s, .5, 0],
              ankle: [.1 * s, .08, 0], toe: [.1 * s, .0, .17], small: [.14 * s, .0, .14], heel: [.1 * s, .0, -.06]}
    X |= moved or {}
    return {k: np.array(v, float) for k, v in X.items()}


def com(X) -> np.ndarray:
    return sum(share * c for share, c in effort.weights(effort.points(X)).values())


def shifted(X, joints, by) -> dict:
    return {k: v + (np.asarray(by, float) if k in joints else 0) for k, v in X.items()}


act = lambda got, m: got.get("act", {}).get(m, 0.0)  # noqa: E731

# standing flat on the floor: in balance, its weight on its feet, nothing working hard
got = effort.frame(effort.points(standing()), ["lf", "rf"], {"lf": "flat", "rf": "flat"}, floor, H)
assert got["bal"] < .03, got
assert abs(got["f"]["lf"][1] + got["f"]["rf"][1] - 1) < .02 and abs(got["f"]["lf"][1] - .5) < .1, got["f"]
assert max(got["act"].values(), default=0) < .2, got["act"]
# with nothing holding it: all its weight left over; its muscles untold
assert effort.frame(effort.points(standing()), [], None, floor, H) == {"bal": 1.0}
print("standing OK")

# on tiptoe, the weight over the toes: the calves hold it, not the shins
ARMS, LEGS = (5, 6, 7, 8, 9, 10), (11, 12, 13, 14, 15, 16, 20, 21, 22, 23, 24, 25)
X = standing()
for _ in range(3):      # leaning forward from the ankles
    X = shifted(X, set(X) - set(LEGS[4:]), [0, 0, (X[20][2] + X[22][2]) / 2 - com(X)[2]])
got = effort.frame(effort.points(X), ["lf", "rf"], {"lf": "toe", "rf": "toe"}, floor, H)
assert got["bal"] < .05 and act(got, "l_calf") > .1 and act(got, "r_calf") > .1 and act(got, "l_shin") == 0, got
print("tiptoe OK")

# a squat, knees forward over flat feet and hips back: the quads and glutes
X = standing()
X |= {13: np.array([.1, .45, .3]), 14: np.array([-.1, .45, .3]), 11: np.array([.09, .5, -.12]), 12: np.array([-.09, .5, -.12]), 19: np.array([0, .5, -.12])}
X = shifted(X, {18, 17, 0, *ARMS}, [0, -.45, .12])       # the trunk upright over the hips, leaning forward a little
X = shifted(X, {18, 17, 0, 5, 6, 7, 8, 9, 10}, [0, -.05, .18])
got = effort.frame(effort.points(X), ["lf", "rf"], {"lf": "flat", "rf": "flat"}, floor, H)
assert got["bal"] < effort.BAL_OK, got
assert act(got, "l_quad") > .15 and act(got, "l_quad") > 1.5 * act(got, "l_ham") and act(got, "l_glute") > .05, got["act"]
print("squat OK")

# hanging straight-armed from two holds overhead, feet off: the forearms hold half its weight each, the arms little else
X = standing({7: [.19, 1.74, 0], 8: [-.19, 1.74, 0], 9: [.19, 2.0, 0], 10: [-.19, 2.0, 0]})
X = shifted(X, set(X) - {9, 10, 7, 8}, [0, 0, -com(X)[2]])
roof = lambda p: -UP  # noqa: E731
got = effort.frame(effort.points(X), ["lh", "rh"], None, roof, H)
assert got["bal"] < .05 and abs(got["f"]["lh"][1] - .5) < .05, got
assert abs(act(got, "l_forearm") - .5 / effort.GRIP) < .06 and act(got, "l_biceps") < .15 and act(got, "l_lat") < .2, got["act"]
# beta has only its feet on (on a roof, where a foot can't hold weight): it can't stay on, and its muscles aren't told
off = effort.frame(effort.points(X), ["lf", "rf"], {"lf": "toe", "rf": "toe"}, roof, H)
assert off["bal"] > effort.BAL_OK and "act" not in off, off
# the feet hooked over an edge there: they hold it (a bat hang)
hung = effort.frame(effort.points(X), ["lf", "rf"], {"lf": "toe hook", "rf": "toe hook", "both": "bat hang"}, roof, H)
assert "f" in hung and abs(hung["f"]["lf"][1] + hung["f"]["rf"][1] - 1) < .2, hung
print("hanging OK")

# a dip: pressing down on two holds by the hips, elbows bent behind: the triceps, and no grip (the palms are pushed)
X = standing({7: [.21, 1.2, -.2], 8: [-.21, 1.2, -.2], 9: [.21, .98, -.05], 10: [-.21, .98, -.05]})
got = effort.frame(effort.points(X), ["lh", "rh"], None, floor, H)
assert got["bal"] < effort.BAL_OK and act(got, "l_triceps") > .2 and act(got, "l_biceps") == 0, got
assert act(got, "l_forearm") < .4, ("pressed more than hung from: less grip than hanging", got["act"])
print("dip OK")

# a lock-off, the elbows in front of the hands: the biceps
X = standing({7: [.19, 1.5, .25], 8: [-.19, 1.5, .25], 9: [.19, 1.72, .02], 10: [-.19, 1.72, .02]})
got = effort.frame(effort.points(X), ["lh", "rh"], None, roof, H)
assert got["bal"] < effort.BAL_OK and act(got, "l_biceps") > .3 and act(got, "l_triceps") == 0 and act(got, "r_biceps") > .3, got
print("lock-off OK")

# arms held out in front, standing: the deltoids hold them up
X = standing({7: [.19, 1.44, .3], 8: [-.19, 1.44, .3], 9: [.19, 1.44, .56], 10: [-.19, 1.44, .56]})
got = effort.frame(effort.points(X), ["lf", "rf"], {"lf": "flat", "rf": "flat"}, floor, H)
assert got["bal"] < .1 and act(got, "l_delt") > .08 and act(got, "l_lat") == 0, got


def lying(face: int) -> dict:
    """Someone lying level along z, head toward +z, a metre up, arms straight toward the floor (face -1: face down)
    or the sky (+1: face up)."""
    X = {19: [0, 1, 0], 18: [0, 1, .53], 17: [0, 1, .77], 0: [0, 1 + .1 * face, .67]}
    for s, (sh, el, wr, hip, knee, ankle, toe, small, heel) in ((1, (5, 7, 9, 11, 13, 15, 20, 22, 24)), (-1, (6, 8, 10, 12, 14, 16, 21, 23, 25))):
        x = -s * face       # face up with the head toward +z, the left is at -x
        X |= {sh: [.19 * x, 1, .49], el: [.19 * x, 1 + .3 * face, .49], wr: [.19 * x, 1 + .56 * face, .49], hip: [.09 * x, 1, 0],
              knee: [.1 * x, 1, -.45], ankle: [.1 * x, 1, -.87], toe: [.1 * x, 1 + .17 * face, -.95], small: [.14 * x, 1 + .14 * face, -.95],
              heel: [.1 * x, 1 - .06 * face, -.95]}
    return {k: np.array(v, float) for k, v in X.items()}


# a plank, face down on hands and toes: the abs and hip flexors keep it from sagging, not the back
got = effort.frame(effort.points(lying(-1)), ["lh", "rh", "lf", "rf"], {"lf": "toe", "rf": "toe"}, floor, H)
assert got["bal"] < .1 and act(got, "abs") > .15 and act(got, "erector") == 0 and act(got, "l_hipflex") > .05, got
# face up on hands and heels: the back and glutes
got = effort.frame(effort.points(lying(1)), ["lh", "rh", "lf", "rf"], {"lf": "heel", "rf": "heel"}, lambda p: UP, H)
assert "act" not in got or act(got, "abs") == 0, got
X = lying(1)
for j in (7, 8, 9, 10):     # the arms down to the floor behind it
    X[j] = X[j] * [1, -1, 1] + [0, 2, 0]
got = effort.frame(effort.points(X), ["lh", "rh", "lf", "rf"], {"lf": "heel", "rf": "heel"}, floor, H)
assert got["bal"] < .1 and act(got, "erector") > .1 and act(got, "abs") == 0 and act(got, "l_glute") > .05, got
# hands wide in each: face down the chest presses them (not the upper back), face up the upper back
for face, works, rests in ((-1, "pec", "upback"), (1, "upback", "pec")):
    X = lying(face)
    for sh, el, wr in ((5, 7, 9), (6, 8, 10)):
        X[wr] = X[sh] + [np.sign(X[sh][0]) * .4, -.4, 0]
        X[el] = (X[sh] + X[wr]) / 2
    got = effort.frame(effort.points(X), ["lh", "rh", "lf", "rf"], dict.fromkeys(("lf", "rf"), "toe" if face < 0 else "heel"), floor, H)
    assert got["bal"] < .1 and min(act(got, f"l_{works}"), act(got, f"r_{works}")) > .05 and act(got, f"l_{rests}") == 0, (face, got)
print("planks OK")

# standing on one leg, the weight over it: that hip's glutes keep the pelvis level, its adductors don't
for s, foot, others in (("l", "lf", (12, 14, 16, 21, 23, 25)), ("r", "rf", (11, 13, 15, 20, 22, 24))):
    X = standing()
    for _ in range(3):
        X = shifted(X, set(X) - ({20, 22, 24} if s == "l" else {21, 23, 25}), [X[20 if s == "l" else 21][0] - com(X)[0], 0, 0])
    got = effort.frame(effort.points(X), [foot], {foot: "flat"}, floor, H)
    o = "r" if s == "l" else "l"
    assert got["bal"] < .05 and act(got, f"{s}_glute") > .1 and act(got, f"{s}_adductor") == 0 and act(got, f"{s}_glute") > 3 * act(got, f"{o}_glute"), (s, got)
# leaning the trunk to its left: the right side's obliques hold it up
X = shifted(standing(), {18, 17, 0, *ARMS}, [.25, 0, 0])
got = effort.frame(effort.points(X), ["lf", "rf"], {"lf": "flat", "rf": "flat"}, floor, H)
assert act(got, "r_oblique") > .05 and act(got, "r_oblique") > 3 * act(got, "l_oblique"), got
print("one leg and leaning OK")

# a front lever: hanging level, face up, from straight arms over its middle: the lats and the abs, hard
X = lying(1)
for _ in range(3):
    z = com(X)[2]
    for s, (sh, el, wr) in ((1, (5, 7, 9)), (-1, (6, 8, 10))):
        X[wr] = np.array([X[sh][0], 1.5, z])
        X[el] = (X[sh] + X[wr]) / 2
got = effort.frame(effort.points(X), ["lh", "rh"], None, roof, H)
assert got["bal"] < .1 and act(got, "l_lat") > .5 and act(got, "abs") > .4 and act(got, "l_delt") == 0 and act(got, "erector") == 0, got
assert act(got, "l_triceps") > .3 and act(got, "l_biceps") == 0, ("straight arms that the load would fold: the triceps keep them straight", got["act"])
print("front lever OK")

# on a wall (its face toward -z), feet on edges and hands on holds above: in balance, the feet pushed up and off
# the wall, the hands pulled into it
wall = lambda p: np.array([0.0, 0, -1.0])  # noqa: E731
X = {19: [0, .9, 0], 18: [0, 1.42, .12], 17: [0, 1.65, .15], 0: [0, 1.56, .22]}
for s, (sh, el, wr, hip, knee, ankle, toe, small, heel) in ((1, (5, 7, 9, 11, 13, 15, 20, 22, 24)), (-1, (6, 8, 10, 12, 14, 16, 21, 23, 25))):
    X |= {sh: [.19 * s, 1.38, .12], el: [.19 * s, 1.62, .3], wr: [.19 * s, 1.85, .45], hip: [.09 * s, .9, 0], knee: [.14 * s, .75, .36],
          ankle: [.12 * s, .45, .42], toe: [.12 * s, .42, .5], small: [.16 * s, .42, .5], heel: [.12 * s, .4, .36]}
X = {k: np.array(v, float) for k, v in X.items()}
got = effort.frame(effort.points(X), ["lh", "rh", "lf", "rf"], {"lf": "toe", "rf": "toe"}, wall, H)
assert got["bal"] < .05, got
feet, hands = np.add(got["f"]["lf"], got["f"]["rf"]), np.add(got["f"]["lh"], got["f"]["rh"])
assert feet[1] > .3 and feet[2] < 0 and hands[2] > 0 and abs(feet[1] + hands[1] - 1) < .03, (feet, hands)
one = effort.frame(effort.points(X), ["lh", "lf", "rf"], {"lf": "toe", "rf": "toe"}, wall, H)
assert one["bal"] < effort.BAL_OK and act(one, "l_forearm") > act(got, "l_forearm"), "a hand let go: the other holds more"
print("on a wall OK")

# the rock's normals near a body, and a go's effort kept beside its body and made again when the body is
V = np.array([[-5, 0, -5], [5, 0, -5], [5, 0, 5], [-5, 0, 5], [0, 9, 0]], float)
F = np.array([[0, 2, 1], [0, 3, 2]])
F2 = np.vstack([F, [[4, 0, 1]]])        # and a big wall, from far above
assert np.allclose(effort.Ground(V, F).normal([.3, .5, .2]), UP)
near = effort.Faces(V, F2).near([[-4.6, 0, -4.6]], .5)
assert len(near.N) == 2 and np.allclose(near.normal([-4.6, .1, -4.6]), UP), "only the faces by the holds are gone through"
assert np.allclose(effort.Faces(V, F2).near([[80.0, 0, 0]], .5).normal([80.0, 0, 0]), UP), "no rock near: up"
mpu = 2.0       # the mesh's units are 2 m: the body's joints are kept in them
go = {"version": body.VERSION, "url": "v", "mpu": mpu, "height_cm": 175.0, "size": 1.0,
      "frames": [{"t": t, "X": {str(k): (v / mpu).tolist() for k, v in standing().items()}, "contact": c, "foot": dict.fromkeys(c, "flat")}
                 for t, c in ((1.0, ["lf", "rf"]), (1.5, ["lf", "rf"]), (2.0, []))]}
made = effort.of_go(go, effort.Faces(V / mpu, F))
assert [e["bal"] < .03 for e in made["frames"]] == [True, True, False] and made["off"] == 0 and made["ok"] == effort.BAL_OK, made
assert set(made["mean"]) == set(effort.MUSCLES) and max(made["peak"].values()) < .2, made["mean"]
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    import beta  # noqa: E402
    beta.geometry_or_copy = lambda mesh_dir: (V / mpu, F, None)
    body.write_json(d / body.GO_FILE.format(key="abc123abc123"), go)
    assert effort.load(d, "abc123abc123") is None and effort.make(d, log=lambda *a: None) == ["abc123abc123"]
    kept = effort.load(d, "abc123abc123")
    assert kept["version"] == effort.VERSION and len(kept["frames"]) == 3 and kept["frames"][0]["f"]["lf"][1] > .4, kept
    assert effort.make(d) == [], "made already, of the body as it is"
    body.write_json(d / body.GO_FILE.format(key="abc123abc123"), {**go, "frames": go["frames"][:2]})
    assert effort.load(d, "abc123abc123") is None, "its body made again: its effort isn't of it"
    assert effort.make(d, ["abc123abc123", "nosuchgo0000"]) == ["abc123abc123"] and len(effort.load(d, "abc123abc123")["frames"]) == 2
    assert json.loads((d / effort.FILE.format(key="abc123abc123")).read_text())["of"] == effort.stamp(d, "abc123abc123")
print("kept and made again OK")

print("ALL EFFORT TESTS PASSED")
