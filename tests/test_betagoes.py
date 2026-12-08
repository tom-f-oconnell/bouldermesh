#!/usr/bin/env python3
"""Goes at a climb (betagoes.py): who was climbing, where each go began and how far it got, a climb's start and finish
from all its videos' goes, and each video's holds by that. On climbers made up here, as beta.py would keep them.
Offline: no video, mesh or pose model.

    python3 tests/test_betagoes.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping")
    sys.exit(0)
import beta  # noqa: E402
import betagoes as bg  # noqa: E402

PER_M = 1.0     # the mesh's units a metre: these are in metres


class Climber:
    """Someone followed through a video, as beta.py keeps them: where their centre, hands and feet were each half
    second (centre, tracks), and the holds they were still on (holds)."""

    def __init__(self, url: str):
        self.url, self.t = url, 0.0
        self.at: dict[str, list | None] = {limb: None for limb in beta.LIMBS}
        self.rows: list[tuple] = []         # (t, {limb: point or None}, the centre or None)
        self.held: list[list] = []          # [limb, t0, t1, point]
        self.open: dict[str, list] = {}

    def frame(self, centre=True):
        on = [p for p in self.at.values() if p is not None]
        mid = [float(x) for x in np.mean(on, axis=0)] if on else None
        self.rows.append((self.t, {limb: p for limb, p in self.at.items()}, mid if centre else None))
        for c in self.open.values():
            c[2] = self.t
        self.t += 0.5

    def take(self, limb: str, p, seconds: float = 2.0, centre=True) -> "Climber":
        """A hand or foot goes to p, and everything stays there for `seconds`."""
        self.at[limb] = list(p)
        self.open[limb] = [limb, self.t, self.t, list(p)]
        self.held.append(self.open[limb])
        for _ in range(int(seconds * 2)):
            self.frame(centre)
        return self

    def off(self, seconds: float = 0.0) -> "Climber":
        """Off the rock: nobody found for `seconds` (a cut away, the climber out of shot)."""
        self.at, self.open = {limb: None for limb in beta.LIMBS}, {}
        self.t += seconds
        return self

    def stand(self, p, seconds: float = 2.0) -> "Climber":
        """On the ground at p, hands at their sides: found, with nothing held."""
        self.open = {}
        self.at = {"lh": [p[0] - 0.2, p[1] + 0.8, p[2]], "rh": [p[0] + 0.2, p[1] + 0.8, p[2]], "lf": [p[0] - 0.1, p[1], p[2]], "rf": [p[0] + 0.1, p[1], p[2]]}
        for _ in range(int(seconds * 2)):
            self.frame()
        self.at = {limb: None for limb in beta.LIMBS}
        return self

    def climb(self, x: float, ys, seconds: float = 2.0, z: float = 0.0, feet: bool = True) -> "Climber":
        """Up the holds at heights ys on the line x: hands alternately, each foot following a metre below."""
        for k, y in enumerate(ys):
            hand = "lh" if k % 2 == 0 else "rh"
            if feet:
                self.at["lf" if k % 2 == 0 else "rf"] = [x + (0.15 if k % 2 else -0.15), y - 1.0, z]
                self.open.pop("lf" if k % 2 == 0 else "rf", None)
            self.take(hand, [x + (0.1 if k % 2 else -0.1), y, z], seconds)
        return self

    def video(self) -> dict:
        """Its beta.json entry: holds (contacts within 0.2 of each other are one), tracks and centre in one piece
        each stretch found."""
        holds: list[dict] = []
        for limb, t0, t1, p in self.held:
            if t1 - t0 < 0.5:       # two frames still, at least
                continue
            near = next((h for h in holds if np.linalg.norm(np.subtract(h["p"], p)) < 0.2), None)
            if near is None:
                near = {"id": len(holds), "role": "hand" if beta.LIMBS[limb][0] == "hand" else "foot", "p": p, "contacts": []}
                holds.append(near)
            near["contacts"].append({"limb": limb, "t0": t0, "t1": t1})

        def pieces(points):     # [(t, p)] cut where it isn't found for over a second
            out: list[list] = []
            for t, p in points:
                if not out or t - out[-1][-1][0] > 1.0:
                    out.append([])
                out[-1].append([t, *p])
            return out
        return {"url": self.url, "holds": holds, "centre": pieces([(t, c) for t, _, c in self.rows if c is not None]),
                "tracks": {limb: pieces([(t, at[limb]) for t, at, _ in self.rows if at[limb] is not None]) for limb in beta.LIMBS}}


def told(videos, line=None, far=1.75):
    return bg.climb(videos, {}, {}, PER_M, line, far if line is not None else None, 0.1)


def roles(one, video):
    """{role: the heights of its holds that aren't off}, from climb()'s entry for a video."""
    out: dict[str, list] = {}
    for k, h in enumerate(video["holds"]):
        if k not in one["off"]:
            out.setdefault(one["roles"][k], []).append(round(h["p"][1], 1))
    return {r: sorted(ys) for r, ys in out.items()}


YS = [1.0, 1.4, 1.9, 2.4, 2.9, 3.4, 3.9]       # a climb's hand holds, up x = 1
LINE = np.array([[1.0, y, 0.0] for y in np.linspace(0.6, 3.6, 31)])

# ---- how far along: by a line, on past its end by how far from it, and whether a point is the climb's
along = bg.Along(LINE)
assert abs(along.at([1.0, 2.0, 0]) - 1.4) < 1e-6 and abs(along.at([1.6, 2.0, 0]) - 1.4) < 1e-6, "by the nearest point of it"
assert abs(along.at([1.0, 0.1, 0]) + 0.5) < 1e-6, "before its start"
assert abs(along.at([1.0, 4.6, 0]) - 4.0) < 1e-6 and abs(along.at([1.6, 4.4, 0]) - 4.0) < 1e-6, "past its end: by how far from it, whichever way"
assert abs(along.at([2.0, 3.6, 0]) - 3.0) < 1e-6, "beside its end, not past it: as far as its end"
assert along.near([2.5, 2.0, 0], 1.75) and not along.near([3.0, 2.0, 0], 1.75) and along.near([1.5, 6.0, 0], 1.75), "past its end counts, up to its length"
assert not along.near([1.0, 7.0, 0], 1.75) and not along.near([1.0, -1.5, 0], 1.75)
up = bg.Along.up([[0, 1, 0], [2, 3, 5], [1, 2, 0]])
assert abs(up.at([9, 2.5, 9]) - 1.5) < 1e-6 and bg.Along.up([[0, 1, 0]]) is None and bg.Along.up([[0, 1, 0], [3, 1, 0]]) is None

# ---- a send: one go from the first holds to the last. Its start holds are those it began on (the second hand's too,
# taken before the first moved on), its finish holds each hand's furthest
send = Climber("send").climb(1.0, YS).video()
one = told([send], LINE)
assert one["by"] == "line" and one["forward"] > 0.9, one
assert abs(one["zone"]["start"] - 0.4) < 0.05 and abs(one["zone"]["finish"] - 3.3) < 0.05 and one["zone"]["videos"] == 1, one["zone"]
got = one["videos"]["send"]
assert [(g["sent"], g["shown"], g["ended"]) for g in got["goes"]] == [(True, True, "end")] and not got["off"], got
assert roles(got, send)["start"] == [1.0, 1.4] and roles(got, send)["finish"] == [3.4, 3.9], roles(got, send)
assert told([send])["by"] == "height" and roles(told([send])["videos"]["send"], send)["start"] == [1.0, 1.4], "with no line: by how high"

# ---- a go that starts partway has no start holds; one that stops short has no finish holds. What the climb's start
# and finish are comes from its other videos
partway = Climber("partway").climb(1.0, YS[3:]).video()
short = Climber("short").climb(1.0, YS[:4]).video()
both = told([send, partway, short], LINE)
assert both["zone"]["videos"] == 3 and abs(both["zone"]["start"] - 0.4) < 0.05 and abs(both["zone"]["finish"] - 3.3) < 0.05, both["zone"]
r = roles(both["videos"]["partway"], partway)
assert "start" not in r and r["finish"] == [3.4, 3.9], r
r = roles(both["videos"]["short"], short)
assert r["start"] == [1.0, 1.4] and "finish" not in r, r
assert [g["sent"] for u in ("send", "partway", "short") for g in both["videos"][u]["goes"]] == [True, False, False]
# alone, a video can't tell: its first and last holds are all there is to go by
assert roles(told([partway], LINE)["videos"]["partway"], partway)["start"] == [2.4, 2.9]
# a climb starts where the most of its videos' goes begin, not at the lowest one
low = Climber("low").climb(1.0, [0.2, 0.5] + YS).video()        # holds felt lower first, or a lower start of its own
most = told([send, Climber("s2").climb(1.0, YS).video(), low], LINE)
assert abs(most["zone"]["start"] - 0.4) < 0.05 and "start" not in roles(most["videos"]["low"], low), most["zone"]
# and finishes at the furthest any go got: one whose last hold is a move short of that still got there
higher = Climber("higher").climb(1.0, YS + [4.3]).video()
tops = told([send, higher, short], LINE)
assert abs(tops["zone"]["finish"] - 3.7) < 0.05 and "finish" in roles(tops["videos"]["send"], send) and "finish" in roles(tops["videos"]["higher"], higher)
far_higher = Climber("far").climb(1.0, YS + [4.4, 4.9, 5.4, 5.9, 6.4]).video()      # followed on up a slab the others' cameras lost them on
assert "finish" not in roles(told([send, far_higher], LINE)["videos"]["send"], send), "the highest holds found are the only finish"

# ---- several goes in one video: tries from the start that come back down, then the send. Only the send's holds show
tries = Climber("tries")
tries.climb(1.3, [1.0, 1.4, 1.9]).take("lh", [1.9, 2.3, 0])       # a try another way, to a hold the send doesn't use
tries.off().stand([1.0, 0.0, 0.3], 3).off(2)                       # down, standing about
tries.climb(1.0, YS)
v = tries.video()
one = told([v], LINE)["videos"]["tries"]
assert [(g["sent"], g["shown"], g["ended"]) for g in one["goes"]] == [(False, False, "down"), (True, True, "end")], one["goes"]
stray = next(k for k, h in enumerate(v["holds"]) if h["p"][0] == 1.9)
assert stray in one["off"] and roles(one, v)["start"] == [1.0, 1.4] and roles(one, v)["finish"] == [3.4, 3.9], roles(one, v)
assert stray in one["tries"] and set(one["tries"]) <= set(one["off"]), "a try's hold: off the send, but a real hold"
# of two sends in one video the last is the one shown, though the first has more holds: a send comes after the tries
twice = Climber("twice")
twice.climb(1.0, [1.0, 1.2, 1.4, 1.65, 1.9, 2.15, 2.4, 2.65, 2.9, 3.15, 3.4, 3.9]).off(5).stand([1.0, 0.0, 0.3], 3).off(2).climb(1.0, YS)
one = told([twice.video()], LINE)["videos"]["twice"]
assert [(g["sent"], g["shown"]) for g in one["goes"]] == [(True, False), (True, True)], one["goes"]
# but a go that got there and fell, seen on the ground at once, didn't send: the other is the send, and its finish
fell = Climber("fell")
fell.climb(1.0, [1.0, 1.2, 1.4, 1.65, 1.9, 2.15, 2.4, 2.65, 2.9, 3.15, 3.4, 3.9]).off().stand([1.0, 0.0, 0.3], 3).off(2).climb(1.0, YS)
one = told([fell.video()], LINE)["videos"]["fell"]
assert [(g["ended"], g["sent"], g["shown"]) for g in one["goes"]] == [("fell", False, False), ("end", True, True)], one["goes"]
# with no send in it, the holds of the go that got furthest show (a try no further isn't another set), none a finish
fails = Climber("fails")
fails.climb(1.0, YS[:4]).off().stand([1.0, 0.0, 0.3], 3).off(2).climb(1.0, YS[:5])
v = fails.video()
one = told([send, v], LINE)["videos"]["fails"]
assert [(g["sent"], g["shown"]) for g in one["goes"]] == [(False, False), (False, True)], one
assert roles(one, v)["start"] == [1.0, 1.4] and "finish" not in roles(one, v)
# and where no go got all the way, those that together do: one from the start, one from where it got to the finish
# (a try no further than the first between them isn't shown). Minutes apart, the last isn't carried on from the try
parts = Climber("parts")
parts.climb(1.0, YS[:4]).off().stand([1.0, 0.0, 0.3], 3).off(2).climb(1.0, YS[:3]).off().stand([1.0, 0.0, 0.3], 3).off(120)
parts.climb(1.0, YS[3:])
v = parts.video()
one = told([send, v], LINE)["videos"]["parts"]
assert [(g["sent"], g["shown"]) for g in one["goes"]] == [(False, True), (False, False), (False, True)], one["goes"]
assert roles(one, v)["start"] == [1.0, 1.4] and roles(one, v)["finish"] == [3.4, 3.9], roles(one, v)

# ---- a fall: the hold slapped for a moment on the way wasn't held, and the go got no further than the one before
fall = Climber("fall")
fall.climb(1.0, YS[:5]).take("rh", [1.1, YS[5], 0], 1.0)        # a lunge for the next: on it for two frames
fall.off().stand([1.0, 0.0, 0.3], 2)                            # and on the ground half a second later
v = fall.video()
one = told([send, v], LINE)["videos"]["fall"]
slapped = next(k for k, h in enumerate(v["holds"]) if abs(h["p"][1] - YS[5]) < 1e-6 and h["p"][0] > 1.05)
assert [(g["ended"], g["sent"]) for g in one["goes"]] == [("fell", False)] and slapped in one["off"], one
assert abs(one["goes"][0]["reach"] - (YS[4] - 0.6)) < 0.05, "as far as the last hold held"
seen = bg.followed(v, None, {}, PER_M)
assert [s["ended"] for s in bg.stretches(seen, PER_M)] == ["fell", "end"], "the climb, and standing after"
# a jump for the last hold that's caught: held for seconds, and no fall after
caught = Climber("caught").climb(1.0, YS[:5]).take("rh", [1.1, YS[5], 0], 3).video()
assert not told([caught], LINE)["videos"]["caught"]["off"]

# ---- the camera cuts away, or the climber is lost, partway up. Found again no further back, it's the same go
cut = Climber("cut")
cut.climb(1.0, YS[:3]).off(12).climb(1.0, YS[3:])
v = cut.video()
one = told([v], LINE)["videos"]["cut"]
assert len(one["goes"]) == 1 and one["goes"][0]["sent"] and roles(one, v)["start"] == [1.0, 1.4] and roles(one, v)["finish"] == [3.4, 3.9], one
# found again back at the start, it's another go; so is one found again so much further on than could be climbed since
again = Climber("again")
again.climb(1.0, YS[:4]).off(12).climb(1.0, YS)
assert [g["sent"] for g in told([again.video()], LINE)["videos"]["again"]["goes"]] == [False, True]
leap = Climber("leap")
leap.climb(1.0, YS[:3]).off(1.5).climb(1.0, [5.4, 5.9, 6.4])
assert len(told([send, leap.video()], LINE)["videos"]["leap"]["goes"]) == 2, "3.5 m on, 2 s later: someone else"
# the centre lost (the hips hidden, at a top-out) while hands and feet are followed: still the same go
blind = Climber("blind")
blind.climb(1.0, YS[:4])
for k, y in enumerate(YS[4:]):
    blind.at["lf" if k % 2 == 0 else "rf"] = [1.0, y - 1.0, 0]
    blind.take("lh" if k % 2 == 0 else "rh", [1.0, y, 0], centre=False)
one = told([blind.video()], LINE)["videos"]["blind"]
assert len(one["goes"]) == 1 and one["goes"][0]["sent"], one["goes"]

# ---- someone on the ground: a spotter's hands go up after the climber over feet that stay put, and aren't on a go
spotter = Climber("spotter")
spotter.at.update(lf=[0.9, 0.0, 0.5], rf=[1.1, 0.0, 0.5])
spotter.climb(1.0, [1.2, 1.5, 1.9, 2.2], feet=False)
v = spotter.video()
one = told([send, v], LINE)["videos"]["spotter"]
assert one["goes"] == [] and len(one["off"]) == len(v["holds"]), "none of its holds show"
seen = bg.followed(v, None, {}, PER_M)
assert bg.feet_went(seen, along, 0, 8) < 0.01 and bg.feet_went(bg.followed(send, None, {}, PER_M), along, 0, 14) > 1.5
nofeet = Climber("nofeet").climb(1.0, YS, feet=False).video()       # feet out of shot: no telling, so it's a go
assert bg.feet_went(bg.followed(nofeet, None, {}, PER_M), along, 0, 14) is None and told([nofeet], LINE)["videos"]["nofeet"]["goes"]
# someone standing, touching the rock in one place: nowhere near two hand holds apart
toucher = Climber("toucher")
toucher.at.update(lf=[0.9, 0.0, 0.5], rf=[1.1, 0.0, 0.5])
toucher.take("lh", [0.9, 1.5, 0], 6).take("rh", [1.1, 1.6, 0], 6)
assert told([send, toucher.video()], LINE)["videos"]["toucher"]["goes"] == []

# ---- holds off the climb: held on another line 3 m away, they aren't its, and nobody went anywhere on it
other = Climber("other").climb(4.0, YS).video()
one = told([send, other], LINE)["videos"]["other"]
assert one["goes"] == [] and len(one["off"]) == len(other["holds"])
# a ray past the rock: one hand hold metres past those either side of it isn't one
wild = Climber("wild")
wild.climb(1.0, YS[:3]).take("rh", [1.0, 6.5, 0], 1.0).climb(1.0, YS[3:])
v = wild.video()
one = told([send, v], LINE)["videos"]["wild"]
assert next(k for k, h in enumerate(v["holds"]) if h["p"][1] == 6.5) in one["off"] and abs(one["goes"][0]["reach"] - 3.3) < 0.05, one

# ---- what "how far along" is measured by: a line the hands go forward along, else how high, else nothing
back = told([send], LINE[::-1])
assert back["by"] == "height" and roles(back["videos"]["send"], send)["start"] == [1.0, 1.4], "a line the wrong way round isn't gone by"
across = [[x, 1.5, 0.0] for x in np.linspace(0, 4, 21)]
assert told([send], across)["by"] == "height", "nor one where the climb isn't"
sideways = Climber("sideways")
for k, x in enumerate([1.0, 1.5, 2.0, 2.5, 3.0]):
    sideways.at["lf" if k % 2 == 0 else "rf"] = [x, 0.5, 0]
    sideways.take("lh" if k % 2 == 0 else "rh", [x, 1.5 + 0.01 * (k % 2), 0])
trav = sideways.video()
assert told([trav]) is None, "a traverse with no line: no telling"
assert told([trav], across)["videos"]["sideways"]["goes"][0]["sent"], "with its line: along it"
parts = [bg.held(send, bg.followed(send, None, {}, PER_M), bg.stretches(bg.followed(send, None, {}, PER_M), PER_M))]
where = [[along.at(h["p"]) for h in send["holds"]]]
assert bg.forward(parts, where) > 0.9 and bg.forward(parts, [[-s for s in where[0]]]) < -0.9 and bg.forward([], []) == 0.0

# ---- who's at the rock: how tall a person comes out where they meet the mesh
cam = {"q": [1.0, 0.0, 0.0, 0.0], "t": [0.0, 0.0, 5.0], "lens": {"model": 0, "width": 1280, "height": 720, "params": [1000.0, 640.0, 360.0]}}
H = [1, 0, 0, 0, 1, 0, 0, 0, 1]
assert abs(bg.tall_m(cam, H, (640, 360), [[0, 0, 0]], 340, PER_M) - 1.7) < 1e-6, "340 px at 5 m with a 1000 px lens"
assert abs(bg.tall_m(cam, H, (640, 360), [[0, 0, 0], [0, 0, -2]], 340, PER_M) - 1.02) < 1e-6, "by the nearest point of them on the mesh"
assert abs(bg.tall_m(cam, [2, 0, 0, 0, 2, 0, 0, 0, 1], (320, 180), [[0, 0, 0]], 170, PER_M) - 1.7) < 1e-6, "through the homography's enlargement"
assert bg.tall_m({"q": cam["q"], "t": cam["t"]}, H, (640, 360), [[0, 0, 0]], 340, PER_M) is None and bg.tall_m(cam, None, (640, 360), [[0, 0, 0]], 340, PER_M) is None
many = lambda tall: {"tall": np.array(tall, float), "bad": np.zeros(len(tall), bool), "ok": np.ones(len(tall), bool)}  # noqa: E731
a, b = many([1.7, 1.8, 1.6, 1.7, 5.0, 0.4]), many([2.9, 3.0, 2.8, 3.1, 1.75])
assert abs(bg.at_rock([a, b, many([1.6, 1.7, 1.7, 1.8])]) - 1.7) < 0.11
assert a["bad"].tolist() == [False, False, False, False, True, True] and b["ok"].tolist() == [False, False, False, False, True], \
    "a head in front of the camera, a detection of nothing, and a video of someone nearer than the rock"
assert bg.at_rock([many([4.0, 4.1, 3.9, 4.0])]) == bg.TALL_M[1] and bg.at_rock([many([np.nan, np.nan])]) is None
# a person's height in a frame by their limbs, and close-ups: frames with someone taller than the frame aren't gone by
kp, sc = np.zeros((26, 2)), np.zeros(26)
for (i, j), length in {(5, 7): 50, (7, 9): 43, (11, 13): 72, (13, 15): 72, (18, 19): 104}.items():
    kp[j] = kp[i] + [0, length]
    sc[[i, j]] = 1.0
assert abs(bg.body_px(kp, sc) - 295) < 3 and bg.body_px(kp, np.zeros(26)) is None
close = [{"t": 0.25 + 0.5 * k, "kp": (kp * 4).tolist(), "sc": sc.tolist(), "ref": None, "H": None} for k in range(4)]
seen = bg.followed({"centre": [[[0.25 + 0.5 * k, 0, 0, 0] for k in range(4)]], "tracks": {}}, close, {}, PER_M)
assert seen["bad"].all() and not seen["ok"].any(), "over the frame's 720 tall"
# ---- what isn't climbing: a hand or foot hidden for a moment is still on its hold; holds on the ground, a hand held
# while standing on the ground, a lone shot of a hand, and a brief touch no other video bears out don't count
hid = Climber("hid")
hid.climb(1.0, YS[:3])
hid.at["lh"] = None             # the left hand (on YS[2]) behind an arete while the right goes on
hid.open.pop("lh", None)
hid.take("rh", [1.1, YS[3], 0], 3)
v = hid.video()
seen = bg.followed(v, None, {}, PER_M)
runs = bg.stretches(seen, PER_M)
on = next(k for k, h in enumerate(v["holds"]) if abs(h["p"][1] - YS[2]) < 1e-6)
kept = bg.carried(v, seen, runs, PER_M)
assert any(x[2] == "lh" and x[3] == on and x[1] - x[0] >= 2.0 for x in kept), kept
cutaway = Climber("cutaway").climb(1.0, YS[:3]).off(30)
cutaway.at["lh"] = None
cutaway.climb(4.0, YS[:2])
v = cutaway.video()
seen = bg.followed(v, None, {}, PER_M)
assert not bg.carried(v, seen, bg.stretches(seen, PER_M), PER_M), "not over a long gap, nor somewhere else"

ground = lambda P: np.asarray(P, float).reshape(-1, 3)[:, 1] < -0.5     # noqa: E731
climber = Climber("climber").climb(1.0, YS)
climber.at.update(lf=[0.9, -1.0, 0.0], rf=[1.1, -1.0, 0.0])          # then standing on the ground, a hand on a hold
climber.off(10).at.update(lf=[0.9, -1.0, 0.0], rf=[1.1, -1.0, 0.0])
climber.take("lh", [2.5, 0.8, 0], 4)
climber.take("rh", [2.6, -0.9, 0], 2)                                 # and one on the ground
v = climber.video()
ready = bg.prepare([v], {}, {}, PER_M, ground)
used = {x[3] for _, hs, fs in ready["parts"]["climber"] for x in hs + fs}
stood = next(k for k, h in enumerate(v["holds"]) if h["p"][0] == 2.5)
low = next(k for k, h in enumerate(v["holds"]) if h["p"][0] == 2.6)
assert stood not in used and low not in used and stood in ready["raw"]["climber"], (used, ready["raw"])
assert stood not in ready["every"]["climber"] and low not in ready["every"]["climber"]
assert all(k in used for k, h in enumerate(v["holds"]) if h["p"][0] in (0.9, 1.1) and h["p"][1] > 0.5), "the climb's are all kept"
seen = bg.followed(v, None, {}, PER_M)
rock = bg.feet_on_rock(seen, ground)
assert rock[:10].all() and not rock[-4:].any()

# a lone shot: a hand on a hold, no feet, a minute from any climbing in the video; one that joins up the climbing's
# holds from both sides counts
lone = Climber("lone").climb(1.0, YS)
lone.off(60).take("rh", [3.0, 2.0, 0], 3)
lone.off(60).take("rh", [1.3, 2.15, 0], 3)
v = lone.video()
used = {x[3] for _, hs, fs in bg.prepare([v], {}, {}, PER_M)["parts"]["lone"] for x in hs + fs}
alone = next(k for k, h in enumerate(v["holds"]) if h["p"][0] == 3.0)
between = next(k for k, h in enumerate(v["holds"]) if h["p"][0] == 1.3)
assert alone not in used and between in used, used
assert told([v], LINE)["videos"]["lone"]["goes"], "the climb is still told"
nofeet_ready = bg.prepare([nofeet], {}, {}, PER_M)
assert len({x[3] for _, hs, _ in nofeet_ready["parts"]["nofeet"] for x in hs}) == len(YS), "feet never on the rock: no telling"

# a brief touch: kept where another video held there, else not, where the others held enough to tell
brush = Climber("brush").climb(1.0, YS[:3]).take("rh", [1.6, 1.7, 0], 1.0).take("rh", [1.0, YS[1] + 0.02, 0], 1.0).climb(1.0, YS[3:])
v = brush.video()
ready = bg.prepare([send, v], {}, {}, PER_M)
used = {x[3] for _, hs, _ in ready["parts"]["brush"] for x in hs}
brushed = next(k for k, h in enumerate(v["holds"]) if h["p"][0] == 1.6)
assert brushed not in used and next(k for k, h in enumerate(v["holds"]) if abs(h["p"][1] - YS[1]) < 0.05) in used, used
assert brushed in {x[3] for _, hs, _ in bg.prepare([v], {}, {}, PER_M)["parts"]["brush"] for x in hs}, "alone, no telling"

# ---- hands off every hold for HANDS_OFF while followed (hanging on the rope) end a go there, "off"; a stretch's
# climbing after it is a go of its own
hang = Climber("hang").climb(1.0, YS[:4])
for k in range(16):     # 8 s of hands moving about, on nothing
    hang.at["lh"], hang.at["rh"] = [0.7 + 0.05 * (k % 5), 2.0, 0.0], [1.3 - 0.05 * (k % 5), 2.0, 0.0]
    hang.open.pop("lh", None)
    hang.open.pop("rh", None)
    hang.frame()
hang.climb(1.0, YS[3:])
v = hang.video()
ready = bg.prepare([v], {}, {}, PER_M)
where = [h["p"][1] for h in v["holds"]]
places = [h["p"] for h in v["holds"]]
gs = bg.goes(ready["parts"]["hang"], where, places, PER_M)
assert [g["ended"] for g in gs][:1] == ["off"] and len(gs) == 2 and gs[0]["t1"] < gs[1]["t0"] - bg.HANDS_OFF, gs
assert len(bg.goes(ready["parts"]["hang"], where, places, PER_M, seen_off=lambda t0, t1: False)) == 1, "hands not seen: no telling"
seen = {"t": np.arange(10) / 2, "ok": np.ones(10, bool), "idle": np.r_[np.zeros(4, bool), np.ones(6, bool)]}
assert bg.hands_seen(seen, 1.5, 5.0) and not bg.hands_seen(seen, -1, 2.0)

# ---- one climber's clips merged into one ascent: only their lowest go says where the climb starts
def go_at(begin, reach):
    return {"begin": begin, "reach": reach}
by = {"a": [go_at(1.0, 2.4)], "b": [go_at(2.4, 3.4)], "c": [go_at(2.4, 3.9)]}
assert abs(bg.zones(by, PER_M)["start"] - 2.4) < 1e-9, "two clips that began part way outvote the one from the start"
assert abs(bg.zones(by, PER_M, {"b": "a", "c": "a"})["start"] - 1.0) < 1e-9 and bg.zones(by, PER_M, {"b": "a", "c": "a"})["finish"] == 3.9

# ---- a couple of hand holds far from all the climb's others (a shot of somewhere else, placed here) are set aside
far = Climber("far").climb(1.0, YS).off(30).climb(9.0, [1.0, 1.4])
v = far.video()
away = bg.apart([v], bg.prepare([v], {}, {}, PER_M)["parts"], PER_M)
assert {round(v["holds"][k]["p"][0], 1) for k in away.get("far", ())} == {8.9, 9.1}, away
assert not bg.apart([send], bg.prepare([send], {}, {}, PER_M)["parts"], PER_M)
print("hands off, merged ascents, holds apart OK")

# ---- lost, then seen lower soon after (dropped()): a fall, most of which go out of view in a blur or to a cut, with
# the fallen often off the mesh, on a pad in front of it. Where they are is told from the camera by how tall they look


def sighted(where: list, px: list, eye=(0.0, 1.5, 10.0)) -> dict:
    """followed()'s arrays for someone at each of `where` (metres; None: not found), half a second apart, seen from eye."""
    n, E = len(where), np.asarray(eye, float)
    out = {"t": 0.5 * np.arange(n), "px": np.asarray(px, float), "bad": np.zeros(n, bool), "centre": np.full((n, 3), np.nan),
           "eye": np.tile(E, (n, 1)), "ray": np.full((n, 3), np.nan), "high": np.full(n, np.nan)}
    for i, P in enumerate(where):
        if P is not None:
            d = np.asarray(P, float) - E
            out["ray"][i], out["high"][i] = d / np.linalg.norm(d), bg.SEEN_TALL_M / np.linalg.norm(d)
    return out


up, pad = [0.0, 3.0, 0.0], [0.3, 0.9, 1.0]
assert bg.dropped(sighted([up, None, pad, pad], [100] * 4), 0, PER_M), "on the pad a second after"
assert not bg.dropped(sighted([up, None, up, up], [100] * 4), 0, PER_M), "found again where they were"
assert not bg.dropped(sighted([up, pad, pad], [100, 160, 160]), 0, PER_M), "someone nearer the camera: a spotter"
assert not bg.dropped(sighted([up, [0.3, -1.0, 1.0]], [100, 100]), 0, PER_M), "further down than a fall takes in 0.5 s"
assert not bg.dropped(sighted([up, None, pad, pad, None, None, up], [100] * 7), 0, PER_M), \
    "back up there 3 s later, with no cut: who was on the pad was someone else"
far = sighted([up, None, pad], [100] * 3)
far["high"][2] *= 0.5            # looking smaller, so further along the same way: not lower, from one camera
far["ray"][2] = far["ray"][0]
assert not bg.dropped(far, 0, PER_M), "only further away"
assert not bg.dropped({k: v for k, v in sighted([up, None, pad], [100] * 3).items() if k not in ("eye", "ray", "high")}, 0, PER_M), \
    "with no pose kept, by the mesh alone"
# someone who went out of the top of the frame (over the top) wasn't who's followed lower after: a spotter below
up = {"t": np.array([0.0, 0.5, 1.0, 1.5]), "hips": np.array([0.4, 0.1, np.nan, 0.8])}
assert bg.out_top(up, 2) and bg.out_top(up, 1) and not bg.out_top(up, 0) and not bg.out_top(up, 3)
assert not bg.out_top({"t": np.array([0.0, 2.0]), "hips": np.array([0.1, np.nan])}, 1), "hips found too long before"
assert not bg.out_top({"t": np.array([0.0])}, 0), "nothing to tell by"
print("seen lower after being lost OK")

# how often climbers fell from each hold: a fall is from the last hold taken, at the finish too; a go lost short of
# it says nothing of its last hold
spots = {"a": [{"p": [0, 0, 0]}, {"p": [0, 1, 0]}, {"p": [0, 2, 0]}, {"p": [0, 4, 0]}], "b": [{"p": [0.05, 1.0, 0]}, {"p": [0, 2.02, 0]}]}
gone = lambda held, last, ended, reach, sent=False: {"held": held, "last": last, "ended": ended, "reach": reach, "sent": sent}  # noqa: E731
kept = {"a": [gone([0, 1, 2], 2, "fell", 2.0), gone([0, 1, 2, 3], 3, "fell", 4.0), gone([0, 1], 1, "lost", 1.0)],
        "b": [gone([0, 1], 1, "fell", 2.0)]}
got = {tuple(round(x) for x in f["p"]): f for f in bg.falls([{"url": u, "holds": h} for u, h in spots.items()], kept, {"finish": 4.0 * PER_M}, PER_M)}
assert got[(0, 2, 0)]["fell"] == 2 and got[(0, 2, 0)]["went"] == 1 and got[(0, 2, 0)]["videos"] == 2, got
assert got[(0, 1, 0)] == {**got[(0, 1, 0)], "fell": 0, "went": 3, "videos": 2}, "lost at hold 1 says nothing of it"
assert got[(0, 4, 0)]["fell"] == 1 and got[(0, 4, 0)]["went"] == 0, "a fall from the last move"
assert bg.falls([], {}, None, PER_M) == []
print("falls from holds OK")
print("ALL BETAGOES TESTS PASSED")
