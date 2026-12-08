#!/usr/bin/env python3
"""body.py's choices that need no GPU, video or mesh: which goes of a mesh's climbs get bodies, what makes a go's body
be made again, what each foot on a hold is doing, and a wrist's limits. Offline."""
from __future__ import annotations

import pathlib
import tempfile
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


# --- grips(): where each hold was held, whether a thumb pinched it, how a foot was on -----------------------------
class Fin:
    """A fin of rock 4 cm thick across x = 0 (a pinch's two sides)."""

    def sdf(self, P):
        return np.abs(np.atleast_2d(np.asarray(P, float))[:, 0]) - .02

    def normal(self, p):
        return np.array([np.sign(p[0]) or 1.0, 0.0, 0.0])


def hand_on(thumb_x):
    G = np.zeros((21, 3))
    G[:, 0] = .2
    for n, tip in enumerate((4, 8, 12, 16)):
        G[tip] = [.02 + body.TIP_R, .01 * n, 0.0]
    G[0] = [thumb_x, 0.0, 0.0]
    return G.tolist()


Xf = {str(i): [.3, 0.0, 0.0] for i in body.JOINTS}
kp = [[0.0, 0.0]] * 26
kp[7], kp[9] = [0.0, 0.0], [100.0, 0.0]
pose = {"kp": kp, "sc": [1.0] * 26}
frs = [{"t": t, "X": Xf, "contact": ["lh"], "hands": {"lh": hand_on(-.02 - body.TIP_R)}, "foot": {}} for t in (1.0, 1.5, 2.0)]
got = body.grips(Fin(), frs, {"lh": [(1.0, 2.0, [0, 0, 0], 7)], "rh": []}, {t: pose for t in (1.0, 1.5, 2.0)}, 1.0)
assert len(got) == 1 and got[0]["hold"] == 7 and got[0]["touched"] == 3 and got[0]["thumb"] == "pinch", got
assert abs(got[0]["at"][0]) < 1e-6 and got[0]["px"] == 70, ("a pinch's hold: between the fingers and the thumb", got)
frs = [{**fr, "hands": {"lh": hand_on(.3)}} for fr in frs]
got = body.grips(Fin(), frs, {"lh": [(1.0, 2.0, None, 7)]}, {t: pose for t in (1.0, 1.5, 2.0)}, 1.0)
assert got[0]["thumb"] == "no" and abs(got[0]["at"][0] - (.02 + body.TIP_R)) < 1e-6, ("the fingers' alone", got)
small = {**pose, "kp": [[0.0, 0.0]] * 7 + [[0.0, 0.0], [0.0, 0.0], [20.0, 0.0]] + [[0.0, 0.0]] * 16}
assert body.grips(Fin(), frs, {"lh": [(1.0, 2.0, None, 7)]}, {t: small for t in (1.0, 1.5, 2.0)}, 1.0)[0]["thumb"] == "unknown", \
    "a hand 14 px long: SAM's thumb is its guess"
frs = [{**fr, "fit": {"lh": {"turn": t}}} for fr, t in zip(frs, (5.0, 40.0, 10.0))]
assert body.grips(Fin(), frs, {"lh": [(1.0, 2.0, None, 7)]}, {}, 1.0)[0]["turn"] == 10.0, "the median of its frames' turns"
print("grips OK")

# hand_fit(): how far the rock fit moved SAM's hand, a hand 5 cm above the floor brought down onto it
G0 = np.array([[.1 * (i % 5), .05, .02 * (i // 5)] for i in range(21)])
G0[20] = [0.0, .15, 0.0]
G1 = G0.copy()
G1[:20, 1] = body.TIP_R
fit = body.hand_fit(rock, G0, G1, np.array([0, 0, .5, .2, 0, 0, -.4]), m, np.array([-.3, .15, 0]), np.array([-.6, .4, 0]), False)
assert fit["tips"] == 4.2 and fit["after"] == 0.0 and abs(fit["turn"] - 28.6) < .1 and abs(fit["curl"] - 22.9) < .1, fit
print("hand fits OK")

# hands(): SAM's hand as the camera saw it, on the solved wrist; on a hold brought onto the rock keeping its picture
H0 = np.zeros((21, 3))
for k, f in enumerate(body.FINGERS):
    for j, i in enumerate(f):          # tip .. 3rd joint (the knuckle), fingers along +x, 4 cm above the floor
        H0[i] = [.17 - .03 * j, 0.0, .02 * k - .03]
H0[:4] = [[.06, 0, -.06], [.05, 0, -.05], [.03, 0, -.04], [.01, 0, -.03]]
Xh = {i: np.array([-.5, .3, 0.0]) for i in (5, 6)} | {i: np.array([-.25, .04, 0.0]) for i in (7, 8)} \
    | {i: np.array([0.0, .04, 0.0]) for i in (9, 10)}
down = np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])     # world to camera: looking down at the floor
side = np.eye(3)                                         # looking along z, the floor seen edge on
for cam_R in (down, side):
    sam = {"hands": {"lh": (H0 @ cam_R.T).tolist(), "rh": (H0 @ cam_R.T).tolist()}}
    free = body.hands(rock, {"X": Xh, "contact": []}, sam, cam_R, m, 1.0)
    assert np.allclose(free["lh"], H0 + [0, .04, 0]), "off the rock: SAM's hand as it was seen, on the wrist"
    fits = {}
    on = body.hands(rock, {"X": Xh, "contact": ["lh"]}, sam, cam_R, m, 1.0, fits)["lh"]
    d = on - free["lh"]
    moved = np.abs(d - (d @ cam_R[2])[:, None] * cam_R[2]).max()
    assert fits["lh"]["tips"] == 3.2 and 0 <= fits["lh"]["after"] < 3.2, ("nearer the rock, not inside it", fits)
    if cam_R is down:
        assert fits["lh"]["after"] < 1 and moved < .01, ("brought down along the camera's look: its picture kept", moved)
    else:
        was, body.HAND_SEEN_W = body.HAND_SEEN_W, 0
        d0 = body.hands(rock, {"X": Xh, "contact": ["lh"]}, sam, cam_R, m, 1.0)["lh"] - free["lh"]
        body.HAND_SEEN_W = was
        assert moved < np.abs(d0[:, :2]).max(), ("seen edge on: moved across its picture less than if free to", moved)
print("hands OK")

# kept(): with no hand on a hold, one seen staying by its hold is still on it; one seen by its next hold early isn't on that yet
kcam = {"q": [1.0, 0, 0, 0], "t": [0.0, 0, 0], "lens": {"model": 0, "width": 2000, "height": 2000, "params": [1000.0, 1000.0, 1000.0]}}
pA, pB = [0.0, 0.0, 3.0], [.6, 0.0, 3.0]        # holds 3 m off: at (1000, 1000) and (1200, 1000) in the frame


def kframe(t, lh, rh, sure=1.0):
    kp, sc = [[0.0, 0.0]] * 26, [1.0] * 26
    kp[9] = kp[7] = list(lh)
    kp[10] = kp[8] = list(rh)
    sc[9] = sure
    return {"t": t, "kp": kp, "sc": sc, "ref": "r", "H": [1.0, 0, 0, 0, 1, 0, 0, 0, 1]}


away = (300, 300)
kfr = [kframe(t, (1000, 1000), away) for t in (0.0, .5, 1.0)] \
    + [kframe(1.5, (1010, 1000), away), kframe(2.0, (1000, 990), away, sure=.1), kframe(2.5, (1020, 1000), away)] \
    + [kframe(3.0, (1400, 700), away), kframe(3.5, (1400, 700), (1190, 1000))] \
    + [kframe(t, (1400, 700), (1200, 1000)) for t in (4.0, 4.5, 5.0)]
was = {"lh": [(0.0, 1.0, pA, 1)], "rh": [(4.0, 5.0, pB, 2)], "lf": [(0.0, 5.0, None, None)], "rf": []}
for vcams, cams in (({}, {"r": kcam}), ({str(f["t"]): kcam for f in kfr}, {})):      # its placed photo's camera, or its own
    got = body.kept(was, kfr, cams, vcams, 1.0)
    assert got["lh"] == [(0.0, 2.5, pA, 1)], ("stays by its hold three frames more (one of them barely seen), then leaves", got)
    assert got["rh"] == was["rh"] and got["lf"] == was["lf"], ("by its next hold a frame early: not on it till beta says", got)
assert was["lh"] == [(0.0, 1.0, pA, 1)], "what it was given isn't changed"
far = [kframe(f["t"], away, away) if 1.0 < f["t"] < 4.0 else f for f in kfr]
assert body.kept(was, far, {"r": kcam}, {}, 1.0) == was, "hands seen elsewhere (a jump, a hold not found): left off"
back = {**was, "lh": [(0.0, 1.0, pA, 1), (3.0, 5.0, pA, 1)], "rh": []}
stay = [kframe(f["t"], (1000, 1000), away) for f in kfr]
assert body.kept(back, stay, {"r": kcam}, {}, 1.0)["lh"] == [(0.0, 5.0, pA, 1)], "by its hold till beta has it on again: one contact"
both = {**was, "rh": [(0.0, 5.0, pB, 2)]}
assert body.kept(both, kfr, {"r": kcam}, {}, 1.0) == both, "a hand on throughout: nothing to keep"
print("hands kept OK")

# --- full-size clips: where one begins in the video (it's cut from the keyframe before it), and grab windows ---------
import cv2  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)

    def look(i, w, h):
        rng = np.random.default_rng(i)
        small = (rng.random((9, 16)) * 255).astype(np.uint8)
        return cv2.cvtColor(cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)

    def write(path, frames, w, h):
        out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (w, h))
        for i in frames:
            out.write(look(i, w, h))
        out.release()

    write(td / "video.avi", range(100), 160, 90)          # 10 s at 10 a second
    write(td / "clip.avi", range(27, 70), 640, 360)       # asked from 3.5 s, cut from 2.7 s
    at = body.clip_start(td / "clip.avi", td / "video.avi", 3.5)
    assert at is not None and abs(at - 2.7) < .06, at
    write(td / "other.avi", range(500, 540), 640, 360)
    assert body.clip_start(td / "other.avi", td / "video.avi", 3.5) is None, "another video's frames aren't it"
go = {"t0": 2.0, "t1": 20.0}
assert body.grab_windows(go, [{"limb": "lh", "t0": 5.0}, {"limb": "lf", "t0": 6.0}, {"limb": "rh", "t0": 2.5}, {"limb": "rh", "t0": 30.0}]) == \
    [[4.0, 6.5], [2.0, 4.0]], "hands only, within the go"
print("full-size clips OK")

# someone beta followed for a while whose hips are far off the rock while others' are near it: not the climber
hips_at = lambda y: {19: up(y)}  # noqa: E731
frs = [{"t": t, "who": w} for t, w in ((1.0, 1), (2.0, 1), (3.0, 2), (4.0, 2), (5.0, 3))]
solved = {"frames": [{"t": 1.0, "X": hips_at(.3)}, {"t": 2.0, "X": hips_at(.4)}, {"t": 3.0, "X": hips_at(1.3)}, {"t": 4.0, "X": hips_at(1.2)},
                     {"t": 5.0, "X": None}]}
assert body.not_climbing(rock, solved, frs, 1.0) == {2}
far = {"frames": [{**f, "X": hips_at(1.2)} for f in solved["frames"]]}
assert body.not_climbing(rock, far, frs, 1.0) == set(), "nobody near the rock: no telling who's off it"
print("not the climber OK")
print("feet OK")

assert body.wrist_past(0, 0, None, False) == {"flex": 0.0, "side": 0.0, "turn": 0.0}
assert body.wrist_past(100, -40, 80, False) == {"flex": 20.0, "side": 15.0, "turn": 0.0}
assert body.wrist_past(0, 0, -80, True)["turn"] == 0.0, "a right hand's natural turn is the left's mirrored"
assert body.wrist_past(0, 0, 80, True)["turn"] == 65.0 and body.wrist_past(0, 0, -80, False)["turn"] == 65.0
print("wrists OK")

# a go's cameras: one focal length for the go, though a frame's own best is another (its camera then moved along its
# axis with the zoom), and a frame posed wrong alone left out
R0 = np.eye(3)      # looking along +z
def fit(f, score, eye):
    return [f, score, body._quat(R0), list(-R0 @ np.asarray(eye, float)), 1.5]
vcams = {}
for i in range(9):
    t, dz = .25 + .5 * i, (1.0 if i in (2, 5) else 0.0)     # frames 2 and 5 best at the longer focal length, further back
    fits = [fit(900, 1.1, [0, 0, .1]), fit(1000, 1.0 + .2 * dz, [3.0 if i == 7 else 0, 0, 0]),     # frame 7's wrong alone
            fit(1100, 1.0 if dz else 1.3, [0, 0, -.5])]
    best = min(fits, key=lambda x: x[1])
    vcams[str(round(t, 2))] = {"q": best[2], "t": best[3], "lens": {"width": 1280, "height": 720, "params": [best[0], 640, 360]}, "err_px": 1.5, "fits": fits}
views = body.go_cameras(vcams)
assert len(views) == 9 and all(v["eye"] == [0, 0, 0] for v in views.values()), views
assert all(abs(v["fov"] - np.degrees(2 * np.arctan(360 / 1000))) < .01 and v["dir"] == [0, 0, 1] for v in views.values())
assert body.go_cameras({}) == {}
print("go cameras OK")
# the batched forms the solve uses: segments' gaps against sampling them, and least squares with the Jacobian worked
# out for all steps at once against scipy's own (2-point, steps turned back at bounds)
rng = np.random.default_rng(3)
p, q, a, b = (rng.normal(0, 1, (200, 3)) for _ in range(4))
q[:20] = p[:20]     # some a point
ts = np.linspace(0, 1, 401)
for k in range(200):
    on1, on2 = p[k] + ts[:, None] * (q[k] - p[k]), a[k] + ts[:, None] * (b[k] - a[k])
    brute = np.linalg.norm(on1[:, None] - on2[None], axis=-1).min()
    assert -1e-9 <= brute - body.seg_gaps(p[k], q[k], a[k], b[k]) < 1e-2, k
from scipy.optimize import least_squares  # noqa: E402
target = np.array([.3, -2.0, 5.0])
F = lambda X: np.concatenate([np.sin(X) - target, .1 * X ** 2, np.abs(X[:, :1] - X[:, 1:2])], axis=1)  # noqa: E731
lb, ub = np.array([-1, -3, 0.0]), np.array([1, 3, 1.0])
for x0 in ([0, 0, .5], [1, -3, 1], [.9, 2.9, .999999999]):    # the last two at and by bounds
    ours = body._least_squares(F, np.array(x0, float), lb, ub)
    theirs = least_squares(lambda x: F(x[None])[0], np.array(x0, float), bounds=(lb, ub))
    assert np.allclose(ours.x, theirs.x, atol=1e-7) and ours.nfev == theirs.nfev, (x0, ours.x, theirs.x)
print("batched solve parts OK")

# --- frames that came out wrong made from those either side (steadied()); a video's own scale far off isn't its climber's size
def frame_at(t, x, squeeze=1.0):
    X = {j: np.array([x, 1.0, 0.0]) for j in body.JOINTS}
    X[5], X[6] = np.array([x - .2 * squeeze, 1.5, 0.0]), np.array([x + .2 * squeeze, 1.5, 0.0])
    X[11], X[12] = np.array([x - .15, 1.0, 0.0]), np.array([x + .15, 1.0, 0.0])
    return {"t": t, "X": X, "contact": []}
frames = [frame_at(t / 2, t * .05) for t in range(8)]
frames[3] = frame_at(1.5, 3.0)          # the hips 3 m off for one frame
frames[5] = frame_at(2.5, .25, .1)      # shoulders squeezed together
out = body.steadied(frames, 1.0)
assert [bool(f.get("mended")) for f in out] == [False, False, False, True, False, True, False, False]
assert np.allclose(out[3]["X"][11], (frames[2]["X"][11] + frames[4]["X"][11]) / 2), "halfway between its neighbours"
assert out[0] is frames[0] and body.steadied(frames[:2], 1.0) == frames[:2]
scale = {"estimates": [{"group": "v", "metres_per_unit": .3, "height_cm": 170}]}
assert body.go_size(scale, {"url": "v", "mpu": .67, "stature": [170, 172]}) is None, "2.2 times the mesh's: not the climber"
assert body.go_size(scale, {"url": "v", "mpu": .33, "stature": [170, 172]}) == 1.1
print("steadied frames, sizes OK")

print("ALL BODY TESTS PASSED")
