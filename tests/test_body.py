#!/usr/bin/env python3
"""body.py's choices that need no GPU, video or mesh: which goes of a mesh's climbs get bodies, what makes a go's body
be made again, what each foot on a hold is doing, and a wrist's limits. Offline."""
from __future__ import annotations

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import body  # noqa: E402

A, B, C = "https://www.youtube.com/watch?v=aaaaaaaaaaa", "https://www.youtube.com/watch?v=bbbbbbbbbbb", "https://www.youtube.com/watch?v=ccccccccccc"
lines = {"holds": {
    A: {"goes": [{"t0": 1.25, "t1": 20.25, "sent": False, "shown": True, "reach": 3.0},
                 {"t0": 30.25, "t1": 45.75, "sent": True, "shown": True, "reach": 4.1},
                 {"t0": 50.25, "t1": 52.25, "sent": False, "shown": False, "reach": 0.4}]},
    B: {"goes": [{"t0": 0.25, "t1": 9.75, "sent": False, "shown": True, "reach": 2.0},
                 {"t0": 12.25, "t1": 30.25, "sent": False, "shown": True, "reach": 2.5}]},
    C: {"goes": [{"t0": 3.25, "t1": 8.25, "sent": False, "shown": True, "reach": 1.0}]}}}
of = {"climb1": [A, B], "climb2": [B]}      # B is of both: counted with the first; C of none: a climb of its own
one = body.goes_wanted(lines, of)
assert [(g["climb"], g["url"], g["t0"]) for g in one] == [("climb1", A, 30.25), (f"video:{C}", C, 3.25)], one
every = body.goes_wanted(lines, of, every=True)
assert len(every) == 5 and not any(g["t0"] == 50.25 for g in every), "every shown go, never one not shown"
assert body.goes_wanted({"holds": {B: lines["holds"][B]}}, {"c": [B]})[0]["t0"] == 12.25, "no send: the go that got furthest"
assert body.goes_wanted(None, of) == []
print("goes chosen OK")

go = one[0]
k = body.key(go, 0.01)
assert k == body.key(dict(go), 0.01) and len(k) == 12 and k.isalnum()
assert body.key({**go, "t1": 46.25}, 0.01) != k and body.key(go, 0.02) != k, "times or scale moved: made again"
print("keys OK")


class FlatRock:
    """A floor at y = 0, rock below it (y up), for feet(): signed distance is y."""

    def sdf(self, P):
        return np.atleast_2d(np.asarray(P, float))[:, 1]

    def normal(self, p):
        return np.array([0.0, 1.0, 0.0])


rock, m = FlatRock(), 1.0
up = lambda y: np.array([0.0, y, 0.0])  # noqa: E731
# toes on the floor, heel lifted: "toe"; the knee above the ankle
X = {20: np.array([.2, .01, 0]), 22: np.array([.2, .01, .05]), 24: np.array([0, .15, 0]), 15: np.array([0, .2, 0]), 13: up(.6)}
assert body.feet(rock, X, ["lf"], m) == {"lf": "toe"}
# heel on, toes clear, the ankle above the knee (hanging): a heel hook; below it: a heel down
X = {20: np.array([.2, .2, 0]), 22: np.array([.2, .2, .05]), 24: np.array([0, .01, 0]), 15: np.array([0, .3, 0]), 13: up(.1)}
assert body.feet(rock, X, ["lf"], m) == {"lf": "heel hook"}
X[13] = up(.8)
assert body.feet(rock, X, ["lf"], m) == {"lf": "heel"}
# toes on with the top of the foot (its ankle side) facing into the rock: a toe hook; both feet so with no hand on: a bat hang
X = {20: np.array([.2, .01, 0]), 22: np.array([.2, .01, .05]), 24: np.array([0, .03, 0]), 15: np.array([0, -.05, 0]), 13: up(-.4),
     21: np.array([.2, .01, .2]), 23: np.array([.2, .01, .25]), 25: np.array([0, .03, .2]), 16: np.array([0, -.05, .2]), 14: up(-.4)}
assert body.feet(rock, X, ["lf", "rf"], m) == {"lf": "toe hook", "rf": "toe hook", "both": "bat hang"}
assert body.feet(rock, X, ["lf", "rf", "lh"], m)["both"] == "double toe hook"
assert body.feet(rock, X, ["lh"], m) == {}, "a foot not on a hold isn't said"
print("feet OK")

assert body.wrist_past(0, 0, None, False) == {"flex": 0.0, "side": 0.0, "turn": 0.0}
assert body.wrist_past(100, -40, 80, False) == {"flex": 20.0, "side": 15.0, "turn": 0.0}
assert body.wrist_past(0, 0, -80, True)["turn"] == 0.0, "a right hand's natural turn is the left's mirrored"
assert body.wrist_past(0, 0, 80, True)["turn"] == 65.0 and body.wrist_past(0, 0, -80, False)["turn"] == 65.0
print("wrists OK")
print("ALL BODY TESTS PASSED")
