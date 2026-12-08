"""How hard a climber's body works to hold each frame of a go, worked out from its body (body.py's GO_FILE) once that's
made: a check after the solve, which changes nothing of the body.

Each frame is taken as standing still (a go's frames are two a second: too few to tell how fast anything speeds up),
the body as fifteen stiff parts of usual weights (SEGMENTS) joined at its joints, held by the rock only at the hands
and feet the frame has on holds:

- the force at each of those (forces()) is the split that balances the body's weight, about every axis, for the least
  work at its joints (each joint's torque against how strong it is, squared and added up; a hand's pull against a
  grip's). A hand can be pulled any way (a hold's shape isn't in the mesh: any may be a jug); a foot is pushed off the
  rock, held up by an edge, or dragged by friction (FRICTION), and only a hooking foot is pulled;
- its balance (bal) is what's left over: the weight, or its turning, that no such forces hold up, in body weights.
  Over BAL_OK the body can't stay on as it is: a contact is missing (a hand beta didn't find, a knee, the ground), or
  it's moving (a jump, a swing, a fall). Its muscles aren't told then;
- each joint's torque (the muscles' on the part beyond it, which the rock's forces and that part's weight leave to them)
  is shared among the muscles that turn it that way (activations()), each as a share of what a trained adult's can do
  (STRENGTH, for someone 1.75 m and 70 kg, scaled by height: by weight too, which cancels with the body's own).

It's rough, and says so wherever it's shown: which muscles work and which side, and one move against another, not
how near anyone is to their limit. Finger strength is most of climbing and depends on the hold's shape, which nothing
here sees; muscles tensed against each other don't show in a torque; and the body's joints are good to several
centimetres.

What's made is one FILE per go in its mesh's folder, {version, of (the body it's made from: stamp()), ok (BAL_OK), frames:
[{t, bal, f: {limb: its force, body weights}, act: {muscle: 0-1}}], mean, peak (each muscle's over the frames in
balance), off (the share of frames with contacts that aren't in balance)}. Cheap to make again: a second or so a go,
on a CPU, from the body's file and the mesh.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

VERSION = 1
FILE = "effort/{key}.json"       # in a mesh's folder (a folder of its own: a mesh's loose files go to machines as jobs' inputs)
BAL_OK = .25            # a frame's balance over this (body weights; turning as weight at BAL_ARM): it can't stay on as it is
BAL_ARM = .3            # of the climber's height: the arm a turning left over is weighed at
BAL_SURE = 300.0        # how much being out of balance counts against the joints' work: in telling whether it can balance,
BAL_W = 10.0            # and in the split of the forces, where a body a few cm from where it's solved needn't be held up by
                        # forces of several body weights (the hardest-working muscle over a trained adult's most in 42% of
                        # frames with 60 here, 22% with 10: 6 goes, Dec 7, 2026)
FRICTION = .8           # a foot's grip along the rock, of how hard it's pushed onto it
GRIP = .9               # body weights one hand's fingers can hang (a trained climber's, on a good hold)
EDGE_TILT = .7          # a foothold's top holds a foot up, and as far off straight up as this (the tangent: 35 degrees), sloping
                        # away or cut in: the mesh doesn't show which
ROOF = .5               # but not on rock facing down more steeply than this (its normal's part downward): nothing to stand on
HAND_REACH_M = .09      # a hand without fingers (no SAM): its hold this far past the wrist
UP = (0.0, 1.0, 0.0)    # a mesh's up

# Each part's share of the body's weight and where its centre is, from its first joint toward its second (de Leva
# 1996's adjustments of Zatsiorsky's, men's; the trunk split a third at the pelvis). Joints are Halpe26's (body.JOINTS);
# "lumbar", "lh" and so on are points worked out here (points()).
SEGMENTS = {
    "head": (17, 18, .0694, .45), "chest": (19, 18, .30, .62), "pelvis": (19, 18, .1346, .08),
    "l_upperarm": (5, 7, .0271, .577), "l_forearm": (7, 9, .0162, .457), "l_hand": (9, "lh", .0061, .5),
    "r_upperarm": (6, 8, .0271, .577), "r_forearm": (8, 10, .0162, .457), "r_hand": (10, "rh", .0061, .5),
    "l_thigh": (11, 13, .1416, .4095), "l_shank": (13, 15, .0433, .4459), "l_foot": (24, 20, .0137, .44),
    "r_thigh": (12, 14, .1416, .4095), "r_shank": (14, 16, .0433, .4459), "r_foot": (25, 21, .0137, .44),
}
_ARM = {"l": ["l_upperarm", "l_forearm", "l_hand"], "r": ["r_upperarm", "r_forearm", "r_hand"]}
_LEG = {"l": ["l_thigh", "l_shank", "l_foot"], "r": ["r_thigh", "r_shank", "r_foot"]}
# Each joint the muscles hold: where it is, the parts beyond it (whose weight, and whose hands' and feet's forces, its
# muscles carry), and how strong it is for the split of the forces (the middle of its STRENGTH's ways, N m)
JOINTS = {
    **{f"{s}_shoulder": (j, _ARM[s], [f"{s}h"], 90.0) for s, j in (("l", 5), ("r", 6))},
    **{f"{s}_elbow": (j, _ARM[s][1:], [f"{s}h"], 70.0) for s, j in (("l", 7), ("r", 8))},
    **{f"{s}_hip": (j, _LEG[s], [f"{s}f"], 170.0) for s, j in (("l", 11), ("r", 12))},
    **{f"{s}_knee": (j, _LEG[s][1:], [f"{s}f"], 175.0) for s, j in (("l", 13), ("r", 14))},
    **{f"{s}_ankle": (j, _LEG[s][2:], [f"{s}f"], 100.0) for s, j in (("l", 15), ("r", 16))},
    "lumbar": ("lumbar", ["chest", "head", *_ARM["l"], *_ARM["r"]], ["lh", "rh"], 190.0),
}
# The most a trained adult's muscles turn each joint each way, N m, for someone REF_M tall and REF_KG: rough middles of
# what's measured of the peak with the joint held still (isometric), which vary by half as much again between people
STRENGTH = {
    "elbow_flex": 80.0, "elbow_ext": 60.0, "shoulder_down": 110.0, "shoulder_up": 70.0, "shoulder_fwd": 90.0,
    "shoulder_back": 80.0, "trunk_flex": 160.0, "trunk_ext": 240.0, "trunk_side": 150.0, "trunk_twist": 100.0,
    "hip_flex": 150.0, "hip_ext": 220.0, "hip_abd": 130.0, "hip_add": 140.0, "knee_ext": 230.0, "knee_flex": 120.0,
    "ankle_down": 150.0, "ankle_up": 45.0,
}
REF_M, REF_KG, G_N = 1.75, 70.0, 9.81
SIDES = ("l", "r")
# the muscles told, as the viewer draws them (frontend/index.html, musclePose()): each side's, then the middle's
MUSCLES = [f"{s}_{m}" for s in SIDES for m in ("forearm", "biceps", "triceps", "delt", "pec", "lat", "upback", "oblique", "glute",
                                               "hipflex", "quad", "ham", "adductor", "calf", "shin")] + ["abs", "erector"]


def _unit(v):
    import numpy as np
    return v / max(float(np.linalg.norm(v)), 1e-12)


def _across(v, axis):
    """v without its part along the unit vector axis."""
    return v - (v @ axis) * axis


def _cross_of(r):
    """The matrix that crosses r with what it's given: M @ f = r x f."""
    import numpy as np
    return np.array([[0.0, -r[2], r[1]], [r[2], 0.0, -r[0]], [-r[1], r[0], 0.0]])


def points(X: dict, hands: dict | None = None) -> dict:
    """A frame's joints (metres) with the points worked out from them: each hand's hold (its fingertips' middle, or
    HAND_REACH_M past the wrist with no fingers), each foot's toes, and the lumbar joint."""
    import numpy as np
    P = {int(k): np.asarray(v, float) for k, v in X.items()}
    for h, (w, e) in (("lh", (9, 7)), ("rh", (10, 8))):
        F = (hands or {}).get(h)
        P[h] = np.mean([F[i] for i in (4, 8, 12, 16)], axis=0) if F is not None and len(F) >= 17 else P[w] + HAND_REACH_M * _unit(P[w] - P[e])
    for f, (big, small) in (("lf", (20, 22)), ("rf", (21, 23))):
        P[f] = (P[big] + P[small]) / 2
    P["lumbar"] = P[19] + .15 * (P[18] - P[19])
    return P


def _trunk(P: dict):
    """The trunk's own up, right (the climber's) and front, as unit vectors."""
    import numpy as np
    up = _unit(P[18] - P[19])
    right = _unit(_across(P[6] - P[5], up))
    return up, right, np.cross(up, right)


def weights(P: dict) -> dict:
    """Each part's (share of the body's weight, centre), by SEGMENTS."""
    return {n: (share, P[a] + at * (P[b] - P[a])) for n, (a, b, share, at) in SEGMENTS.items()}


def _ring(axis, n: int = 6) -> list:
    """n unit vectors across the unit vector axis, evenly round it."""
    import numpy as np
    t1 = _unit(np.cross(axis, [1.0, 0, 0]) if abs(axis[0]) < .9 else np.cross(axis, [0, 0, 1.0]))
    t2 = np.cross(axis, t1)
    return [np.cos(a) * t1 + np.sin(a) * t2 for a in np.arange(n) * 2 * np.pi / n]


def contacts(P: dict, contact: list[str], foot: dict | None, normal) -> list[tuple]:
    """Where the rock holds the body in a frame: each (limb, point, the forces it can give there as the columns of a
    matrix, whether those may only be added (a foot pushed) or taken away too (a hand, a hooking foot: pulled any way)).
    A foot flat on the rock is held at its toes and its heel. A foot not hooking is pushed off the rock's face, with
    friction's drag (FRICTION), or held up by a foothold's top (EDGE_TILT), unless the face is a roof (ROOF).

    Args:
        contact: the limbs on holds (lh, rh, lf, rf); foot: body.feet()'s labels of the feet that are.
        normal: gives the rock's outward normal (unit) at a point.
    """
    import numpy as np
    out, up = [], np.asarray(UP)
    for l in contact:
        if l in ("lh", "rh"):
            out.append((l, P[l], np.eye(3), False))
            continue
        how = (foot or {}).get(l) or "toe"
        heel = P[24 if l == "lf" else 25]
        if how in ("toe hook", "heel hook"):
            out.append((l, heel if how == "heel hook" else P[l], np.eye(3), False))
            continue
        for p in {"heel": [heel], "flat": [P[l], heel]}.get(how, [P[l]]):
            n = _unit(np.asarray(normal(p), float))
            ways = [n + FRICTION * w for w in _ring(n)]             # pushed off the face, dragged along it by friction
            if n @ up > -ROOF:      # a foothold's top: up, or as far off it as an edge slopes or is cut in
                ways += [up + EDGE_TILT * w for w in _ring(up)]
            out.append((l, p, np.array(ways).T, True))
    return out


def forces(P: dict, held: list[tuple], height: float) -> dict | None:
    """The split of the rock's forces on a body that balances its weight for the least work at its joints (the module's
    words). None with nothing holding it.

    Args:
        held: contacts()'s; height: the climber's, metres.

    Returns:
        {f: {limb: its force, body weights}, tau: {joint: the torque its muscles give the part beyond it, body weights
        x metres}, bal: what's left out of balance at best (with BAL_SURE; the forces and torques are BAL_W's)}.
    """
    import numpy as np
    from scipy.optimize import lsq_linear
    if not held:
        return None
    W = weights(P)
    down = -np.asarray(UP)
    com = sum(share * c for share, c in W.values())
    scale = height / REF_M / (REF_KG * G_N)       # N m for the reference climber, as body weights x metres for this one
    cols = np.cumsum([0] + [B.shape[1] for *_, B, _ in held])
    n = int(cols[-1])
    arm = BAL_ARM * height

    def over(limbs, of):
        """The matrix taking the forces' amounts to `of`(a contact's point, its forces) added over the limbs' contacts."""
        M = np.zeros((3, n))
        for k, (l, p, B, _) in enumerate(held):
            if limbs is None or l in limbs:
                M[:, cols[k]:cols[k + 1]] = of(p, B)
        return M

    total = over(None, lambda p, B: B)
    turn = over(None, lambda p, B: _cross_of(p - com) @ B)
    taus, work, rest = {}, [], []
    for name, (j, parts, limbs, strong) in JOINTS.items():
        at = P[j]
        T = -over(limbs, lambda p, B, at=at: _cross_of(p - at) @ B)
        t0 = -sum(np.cross(W[s][1] - at, W[s][0] * down) for s in parts)
        taus[name] = (T, t0)
        work.append(T / (strong * scale))
        rest.append(-t0 / (strong * scale))
    for k, (l, p, B, pushed) in enumerate(held):        # a hand's pull against a grip; a little against any force at all
        M = np.zeros((B.shape[1] if pushed else 3, n))
        M[:, cols[k]:cols[k + 1]] = .05 * np.eye(B.shape[1]) if pushed else B / GRIP
        work.append(M)
        rest.append(np.zeros(len(M)))
    work, rest = np.vstack(work), np.concatenate(rest)
    lo = np.concatenate([np.zeros(B.shape[1]) if pushed else np.full(3, -np.inf) for *_, B, pushed in held])
    left = lambda x: max(float(np.linalg.norm(total @ x + down)), float(np.linalg.norm(turn @ x)) / arm)  # noqa: E731

    def split(w):
        A = np.vstack([w * total, w / arm * turn, work])
        return lsq_linear(A, np.concatenate([w * -down, np.zeros(3), rest]), bounds=(lo, np.full(n, np.inf)), method="bvls").x
    bal = left(split(BAL_SURE))
    x = split(BAL_W)
    f: dict = {}
    for k, (l, p, B, _) in enumerate(held):
        f[l] = f.get(l, 0) + B @ x[cols[k]:cols[k + 1]]
    return {"f": f, "tau": {name: T @ x + t0 for name, (T, t0) in taus.items()}, "bal": bal}


def _hinge(tau, first, second, spare):
    """A hinge joint's torque about the axis that folds it (the part from the joint along `second` toward the part
    before it, which came along `first`): + folding, - straightening. Straight, it has no axis of its own: spare's
    then (the way it would fold)."""
    import numpy as np
    k = np.cross(first, second)
    if np.linalg.norm(k) < .15:
        k = spare
    return float(tau @ _unit(k))


def activations(P: dict, got: dict, height: float) -> dict:
    """How hard each group of muscles works (MUSCLES), 0-1 and over, from forces()'s torques and forces: each joint's
    torque taken apart by the ways it turns (an elbow or knee folds or straightens; a shoulder's arm is pulled down or
    raised, forward or back; a hip's thigh raised or driven back, out or in; the trunk bent forward, back, aside or
    twisted) and set against STRENGTH; a forearm by its hand's pull, less what only presses on the palm."""
    import numpy as np
    S = {k: v * height / REF_M / (REF_KG * G_N) for k, v in STRENGTH.items()}
    up, right, front = _trunk(P)
    tau, f, act = got["tau"], got["f"], {}
    pos = lambda v: max(0.0, float(v))  # noqa: E731
    for s, (sh, el, wr, hand, hip, knee, ankle, foot) in (("l", (5, 7, 9, "lh", 11, 13, 15, "lf")), ("r", (6, 8, 10, "rh", 12, 14, 16, "rf"))):
        out = -right if s == "l" else right       # away from the body's middle, on this side
        u, v = _unit(P[el] - P[sh]), _unit(P[wr] - P[el])
        # elbow: folding is the biceps', straightening the triceps'
        fold = _hinge(tau[f"{s}_elbow"], u, v, np.cross(u, _across(front, u)))
        act[f"{s}_biceps"], act[f"{s}_triceps"] = pos(fold) / S["elbow_flex"], pos(-fold) / S["elbow_ext"]
        # shoulder: the way its torque moves the elbow, down (the lats') or up (the deltoid's) by the trunk's own up,
        # and forward (the chest's) or back (the upper back's) across that; an arm straight up can only come down, one
        # straight down only be raised
        t = tau[f"{s}_shoulder"]
        move = np.cross(_across(t, u), u)
        rise = _across(up, u)
        if np.linalg.norm(rise) < .35:
            lift, sweep = -np.sign(u @ up) * float(np.linalg.norm(move)), 0.0
        else:
            rise = _unit(rise)
            lift = float(move @ rise)
            rest = move - lift * rise
            way = rest @ front if abs(rest @ front) > 1e-9 else -(rest @ out)
            sweep = float(np.sign(way) * np.linalg.norm(rest))
        act[f"{s}_delt"] = pos(lift) / S["shoulder_up"]
        act[f"{s}_lat"] = pos(-lift) / S["shoulder_down"] + .5 * pos(-sweep) / S["shoulder_back"]
        act[f"{s}_pec"] = pos(sweep) / S["shoulder_fwd"]
        act[f"{s}_upback"] = pos(-sweep) / S["shoulder_back"]
        # forearm: the fingers hold the hand's pull, not what pushes the palm back along the forearm
        if hand in f:
            push = min(0.0, float(f[hand] @ v))
            act[f"{s}_forearm"] = float(np.linalg.norm(f[hand] - push * v)) / GRIP
        # hip: about the pelvis's side-to-side axis the thigh is raised (hip flexors) or driven back (glutes, with the
        # hamstrings); about the axis across that and the thigh it's taken out (glutes) or in (adductors)
        th, shin = _unit(P[knee] - P[hip]), _unit(P[ankle] - P[knee])
        side = _across(right, th)
        side = _unit(side) if np.linalg.norm(side) > .15 else _unit(np.cross(th, front))
        t = tau[f"{s}_hip"]
        raise_, away = float(t @ side), float(t @ np.cross(side, th)) * (1 if s == "l" else -1)
        act[f"{s}_hipflex"] = pos(raise_) / S["hip_flex"]
        act[f"{s}_glute"] = pos(-raise_) / S["hip_ext"] + pos(away) / S["hip_abd"]
        act[f"{s}_adductor"] = pos(-away) / S["hip_add"]
        # knee: folding is the hamstrings', straightening the quads'
        fold = _hinge(tau[f"{s}_knee"], th, shin, -_unit(_across(side, shin)))
        act[f"{s}_quad"] = pos(-fold) / S["knee_ext"]
        act[f"{s}_ham"] = max(pos(fold) / S["knee_flex"], .5 * pos(-raise_) / S["hip_ext"])
        # ankle: the toes drawn up is the shin's, pointed down the calf's
        fold = _hinge(tau[f"{s}_ankle"], shin, _unit(P[foot] - P[ankle]), side)
        act[f"{s}_shin"], act[f"{s}_calf"] = pos(fold) / S["ankle_up"], pos(-fold) / S["ankle_down"]
    # the trunk, on the pelvis: bent back is the back's, forward the abs'; aside, that side's obliques; twisted, both
    t = tau["lumbar"]
    back, aside, twist = float(t @ right), float(t @ front), abs(float(t @ up))
    act["erector"], act["abs"] = pos(back) / S["trunk_ext"], pos(-back) / S["trunk_flex"]
    act["r_oblique"] = pos(aside) / S["trunk_side"] + .5 * twist / S["trunk_twist"]
    act["l_oblique"] = pos(-aside) / S["trunk_side"] + .5 * twist / S["trunk_twist"]
    return act


def frame(P: dict, contact: list[str], foot: dict | None, normal, height: float) -> dict:
    """One frame's effort: {bal, f, act} (the module's FILE's), from its points (points()'s, metres). With nothing
    holding it, {bal: 1.0}: all its weight's left over. Out of balance (over BAL_OK), its muscles aren't told."""
    got = forces(P, contacts(P, contact, foot, normal), height)
    if not got:
        return {"bal": 1.0}
    out = {"bal": round(got["bal"], 3), "f": {l: [round(float(c), 3) for c in v] for l, v in got["f"].items()}}
    if got["bal"] <= BAL_OK:
        out["act"] = {m: round(min(a, 2.0), 3) for m, a in activations(P, got, height).items() if a >= .02}
    return out


NORMAL_M = .06          # the rock's normal at a hold: its faces' within this of the point, together (a hold's own face)
NEAR_M = .2             # a go's holds' normals are looked for among the faces this near any of them (up, with none)


class Ground:
    """The rock's outward normal at a point: its triangles' near there, the bigger counting more."""

    def __init__(self, V, F, metres: float = 1.0):
        """V, F: a mesh's vertices and the triangles to go by; metres: a unit of V's (points are asked in metres)."""
        import numpy as np
        from scipy.spatial import cKDTree
        V, F = np.asarray(V), np.asarray(F)
        a, b, c = (V[F[:, k]].astype(float) * metres for k in range(3))
        self.N = np.cross(b - a, c - a)
        self.tree = cKDTree((a + b + c) / 3) if len(F) else None

    def normal(self, p):
        import numpy as np
        if self.tree is None:
            return np.asarray(UP)
        p = np.asarray(p, float)
        n = self.N[self.tree.query_ball_point(p, max(NORMAL_M, 1.5 * self.tree.query(p)[0]))].sum(axis=0)
        size = float(np.linalg.norm(n))
        return n / size if size > 1e-12 else np.asarray(UP)


class Faces:
    """A mesh's triangles, to take those near a go's holds from (near()): read once for all its goes."""

    def __init__(self, V, F):
        import numpy as np
        self.V, self.F, self._cells = np.asarray(V, float), np.asarray(F), {}

    @staticmethod
    def _cell(Q, reach: float):
        import numpy as np
        return (np.floor(Q / reach).astype(np.int64) * np.array([73856093, 19349663, 83492791])).sum(axis=1)

    def near(self, points, reach: float, metres: float = 1.0) -> Ground:
        """The Ground of the triangles within about `reach` of any of the points (both in the mesh's units; those
        whose first corner is in a cell of that size about one, or next to it)."""
        import itertools
        import numpy as np
        if reach not in self._cells:        # a mesh's goes share their mpu, so their reach
            self._cells = {reach: self._cell(self.V[self.F[:, 0]], reach)}
        points = np.unique(np.floor(np.atleast_2d(np.asarray(points, float)) / reach), axis=0) * reach + reach / 2
        about = np.unique(np.concatenate([self._cell(points + np.array(o) * reach, reach) for o in itertools.product((-1, 0, 1), repeat=3)]))
        return Ground(self.V, self.F[np.isin(self._cells[reach], about)], metres)


def of_go(go: dict, faces: Faces) -> dict:
    """A go's effort (the module's FILE's, less version and of), from its body's record and its mesh's triangles (in
    the mesh's own units: the body's mpu makes them metres)."""
    import numpy as np
    mpu = float(go["mpu"])
    height = float(go.get("height_cm") or REF_M * 100) / 100 * float(go.get("size") or 1.0)
    todo = []
    for fr in go.get("frames") or []:
        X = {k: np.asarray(p, float) * mpu for k, p in fr["X"].items()}
        hands = {h: np.asarray(G, float) * mpu for h, G in (fr.get("hands") or {}).items()}
        todo.append((fr, points(X, hands)))
    holds = [P[j] for fr, P in todo for l in fr.get("contact") or [] for j in ((l,) if l[1] == "h" else (l, 24 if l == "lf" else 25))]
    ground = faces.near(np.array(holds) / mpu, NEAR_M / mpu, mpu) if holds else Ground(np.zeros((0, 3)), np.zeros((0, 3), int))
    out = [{"t": fr["t"], **frame(P, fr.get("contact") or [], fr.get("foot"), ground.normal, height)} for fr, P in todo]
    told = [e["act"] for e in out if "act" in e]
    held = [e for e in out if "f" in e]
    return {"ok": BAL_OK, "frames": out,
            "mean": {m: round(float(np.mean([a.get(m, 0.0) for a in told])), 3) for m in MUSCLES} if told else {},
            "peak": {m: round(float(np.percentile([a.get(m, 0.0) for a in told], 95)), 3) for m in MUSCLES} if told else {},
            "off": round(1 - len(told) / len(held), 3) if held else None}


def stamp(mesh_dir: Path, key: str) -> str | None:
    """What says a go's body is as it was when its effort was made: when its file was written, and how long it is."""
    import body
    try:
        st = (mesh_dir / body.GO_FILE.format(key=key)).stat()
    except OSError:
        return None
    return f"{st.st_mtime_ns}:{st.st_size}"


def load(mesh_dir: Path, key: str) -> dict | None:
    """A go's effort as kept, if it's of its body as that is now and made as it's made now; else None."""
    if not key.isalnum():
        return None
    try:
        kept = json.loads((mesh_dir / FILE.format(key=key)).read_text())
    except (OSError, ValueError):
        return None
    return kept if kept.get("version") == VERSION and kept.get("of") == stamp(mesh_dir, key) else None


def make(mesh_dir: Path, keys: list[str] | None = None, log=print) -> list[str]:
    """Make the effort of a mesh's goes' bodies (keys; all it has, by default) that have none of their body as it is,
    and keep each (FILE), in the keys' order. The mesh is read once, and only if any is to be made. Returns the keys
    made."""
    import beta
    import body
    if keys is None:
        head, tail = body.GO_FILE.split("{key}")
        keys = sorted(f.name[len(head):-len(tail)] for f in mesh_dir.glob(body.GO_FILE.format(key="*")))
    todo = [k for k in keys if k.isalnum() and stamp(mesh_dir, k) and load(mesh_dir, k) is None]
    if not todo:
        return []
    V, F, _ = beta.geometry_or_copy(mesh_dir)
    faces, made = Faces(V, F), []
    for k in todo:
        of = stamp(mesh_dir, k)
        go = body.load_go(mesh_dir, k)
        if not go or not go.get("mpu") or not isinstance(go.get("frames"), list):
            continue
        try:
            got = of_go(go, faces)
        except (KeyError, ValueError, IndexError, TypeError) as e:     # a body from before something this needs: none
            log(f"effort: {mesh_dir.name} {k}: {type(e).__name__}: {e}")
            continue
        path = mesh_dir / FILE.format(key=k)
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"version": VERSION, "of": of, **got}, separators=(",", ":")))
        os.replace(tmp, path)
        made.append(k)
    return made
