"""A climber's whole body through a go on a climb, in 3D on the mesh: a see-through mannequin acting out the beta.

From beta.py's 2D keypoints (RTMPose, beta_poses.json) of each frame of the go, two a second, with SAM 3D Body (Meta,
SAM License) on the same frames as a guide to what the keypoints can't say: which joints are nearer the camera, which
way each elbow bends, and the fingers. Each frame:

- its own camera (video_camera()): rock pixels of the frame (not the climber's) taken through its homography to the
  placed photo it matched and cast onto the mesh, and the frame's pose from those (PnP, the focal length that fits);
- SAM 3D Body's body (Sam), given the box round the climber and that camera's focal length, used only where its
  keypoints in the frame agree with beta's (within SAM_AGREE of the climber's size);
- each keypoint's depth along its ray (solve()), so that bones keep the lengths a climber of their size has, the hands
  and feet beta.json has on holds are on the rock (and the hands kept() keeps on theirs while beta has none on, and
  those found() finds the body must have on to stay in balance, its frames solved again with them), nothing is
  inside the rock, joints keep to a body's limits (an elbow bends one way, as SAM's has it), limbs don't pass through
  each other, and it moves little from the frame before; a contacting foot's toe or heel point whose ray misses the
  rock is left free (a tracker's toes in the air);
- the hands (hands()): SAM's as the camera saw it, on the solved wrist, then on a hold turned and curled so that four
  fingertips touch the rock, within a wrist's limits (wrist_past()), its picture kept near SAM's;
- each foot on a hold: toe, heel, toe hook, heel hook or flat (feet()).

What's made of a mesh is FILE (its index: which goes, by key()) beside it and one GO_FILE per go, each frame with the
video's camera then (go_cameras()), for the viewer to look as the video does; and one SEEN_FILE per go, SAM's bodies
and the frames' cameras, for making it again on a CPU (rebuild()) after a change to what's done with them: make() does
that for a go given as `seen`, without its video or SAM. The go chosen of a
climb is one (goes_wanted()): a send if any, else the go that got furthest; with every=True, every shown go. Worked out
in the mannequin experiment (Dec 2-3, 2026): see design.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

VERSION = 4       # 2: each frame's camera (go_cameras()); 3: held limbs on the rock (HOLD_W), grips(); 4: steady(), go_size(), not_climbing().
                  # Not raised for steadied() and hooks only when clear (HOOK_FACING, HOOK_SHARE), Dec 6, 2026: ~95 GPU-hours
                  # to make every body again; they come with the goes whose times change, and go_size()'s far-off scales
                  # with the bodies whose size changes by SIZE_AGAIN
FILE = "body.json"
GO_FILE = "body-{key}.json"
SEEN_FILE = "sam-{key}.json.gz"     # what a go's frames showed (seen_record()), to make its body again on a CPU (rebuild())
SEEN_FIRST = "@@FIRST@@"         # the looking code's fingerprint (codestamp's "seen") of those kept before they said theirs (Dec 7-8, 2026)
SAM_NAME = "sam-3d-body"        # its weights' folder under the models cache, as the server hands them to machines
SAM_FILES = ("model.ckpt", "model_config.yaml", "assets/mhr_model.pt", "LICENSE")
SAM_CODE = os.environ.get("SAM3D_CODE", "/opt/sam-3d-body")    # its code (github.com/facebookresearch/sam-3d-body), in the image
# DINOv3's code, which SAM 3D Body builds its backbone from (torch.hub, from GitHub's main otherwise, fetched each job)
DINOV3_CODE = os.environ.get("DINOV3_CODE", "/opt/dinov3")
# before torch is first imported: what a Mac's GPU can't do yet is done on its CPU instead of stopping the job
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
SAM_AGREE = .08     # SAM's keypoints within this share of the climber's size in the frame of beta's, at the median
SAM_GPU_MB = 7000   # what SAM 3D Body (its DINOv3-H+ backbone) needs free on a GPU

# the solve's terms
KP_MIN = 0.3            # a keypoint scored this or more is seen
HIDDEN_BELOW = 0.5      # one scored under this (a knee half hidden) is behind what's seen well near it
HIDDEN_MIN = 0.05       # under this it isn't a keypoint at all
PRIOR_W = 1.5           # how much SAM's depths count, per joint
HOLD_W = 20             # how much a hand or foot on a hold being on the rock counts; BONE_W, a bone its length. 4 and 3 left
BONE_W = 6              # a tenth of held limbs 10 cm or more off the rock over 10 goes; 20 and 6, 1.1 cm (Dec 4, 2026)
SOLE_M = .015           # metres: how far off the rock the solve puts the nearest of a shoe's points on a hold (its sole)
FOOT_W = 4              # how much its toes' depth against the heel's counts: which way a foot points
FOOT_MISS = .06         # metres: a foot point's ray passing no nearer the rock than this misses it
ELBOW_BACK = .17        # how far (sine) a forearm may bend past straight, away from the elbow's inside
SPINE_TWIST = 50        # degrees the shoulders may turn from the hips
NEAR = .45              # metres from the rock the hips and neck stay within (1.1 over a top)
SQUASH = .6             # of two limbs' radii, how much may overlap
JOINTS = [0, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]     # Halpe26's, less the eyes and ears
RADIUS = {"torso": .1, "upper_arm": .045, "forearm": .038, "thigh": .065, "shank": .048, "head": .1}
LIMB_OF = {(5, 7): "upper_arm", (6, 8): "upper_arm", (7, 9): "forearm", (8, 10): "forearm", (11, 13): "thigh",
           (12, 14): "thigh", (13, 15): "shank", (14, 16): "shank"}
# limbs that mustn't pass through each other (those sharing a joint may touch)
APART = [(((13, 15), "shank"), ((14, 16), "shank")), (((11, 13), "thigh"), ((12, 14), "thigh")),
         (((11, 13), "thigh"), ((14, 16), "shank")), (((12, 14), "thigh"), ((13, 15), "shank")),
         (((7, 9), "forearm"), ((8, 10), "forearm")), (((5, 7), "upper_arm"), ((8, 10), "forearm")),
         (((6, 8), "upper_arm"), ((7, 9), "forearm"))]
APART += [((arm, ap), (leg, lp)) for arm, ap in (((7, 9), "forearm"), ((8, 10), "forearm"), ((5, 7), "upper_arm"), ((6, 8), "upper_arm"))
          for leg, lp in (((11, 13), "thigh"), ((12, 14), "thigh"), ((13, 15), "shank"), ((14, 16), "shank"))]
APART += [(((18, 19), "torso"), (leg, lp)) for leg, lp in (((13, 15), "shank"), ((14, 16), "shank"))]
APART += [(((18, 19), "torso"), (arm, "forearm")) for arm in ((7, 9), (8, 10))]
# the hands: SAM 3D Body's 21 points each (tip, 1st, 2nd, 3rd joint for the thumb, index, middle, ring and pinky, then
# the wrist), its MHR70 keypoints
SAM_HANDS = {"rh": list(range(21, 42)), "lh": list(range(42, 63))}
SAM_ARMS = {"l": [5, 7, 62, 63, 65], "r": [6, 8, 41, 64, 66]}     # shoulder, elbow, wrist, olecranon, cubital fossa
TO_MHR = {0: 0, 5: 5, 6: 6, 7: 7, 8: 8, 9: 62, 10: 41, 11: 9, 12: 10, 13: 11, 14: 12, 15: 13, 16: 14,
          20: 15, 22: 16, 24: 17, 21: 18, 23: 19, 25: 20, 18: 69}    # Halpe26 keypoint: MHR70's
FINGERS = [(4, 5, 6, 7), (8, 9, 10, 11), (12, 13, 14, 15), (16, 17, 18, 19)]     # index..pinky: tip, 1st, 2nd, 3rd joint
HAND_OF_FOREARM = .7     # a hand's length, of its forearm's
TIP_R, BONE_R = .008, .009      # metres: a fingertip's pad to its bone; a finger's thickness, half
TURN_W, CURL_W, WRIST_W = .6, .3, .1    # a hand's turn and a finger's curl, per radian; past a wrist's limits, per degree
HAND_SEEN_W = 2         # a hand's point moved across the picture, per hand length (perspective's left out: a hand is small)
WRIST = {"flex": (-70, 80), "side": (-25, 25), "turn": (-15, 170)}      # degrees
FOOT_ON, FOOT_CLEAR = .07, .03      # metres: a foot's end on the rock within FOOT_ON; clear of it by FOOT_CLEAR more
HOOK_FACING = -.7       # a foot with its toes on is toe hooking where the top of the foot faces the rock this much (cosine, or
                        # less): -0.3 until Dec 6, 2026 called 17% of Johnny can't lead's foot-frames toe hooks, on a face with none
HOOK_SHARE = .6         # a foot on a hold is hooking (grips()) where this share of its frames or more say so: else what most
HOOKS = ("toe hook", "heel hook")   # of the others say (an odd frame's fit is no hook)
SDF_WORKERS = 4     # threads for the rock's distance from many points at once, at most (fewer where fewer cores)


def key(go: dict, mpu: float | None, version: int = VERSION) -> str:
    """What a go's body is made of: its video and times, the mesh's scale, the full-size clips of it it has ([t0, t1,
    name]), and VERSION. One whose key changed (its times moved, as when beta is found again; clips came) is made
    again."""
    clips = [[round(c[0], 2), round(c[1], 2)] for c in go.get("clips") or []]
    return hashlib.sha1(json.dumps([go["url"], round(go["t0"], 2), round(go["t1"], 2), round(mpu or 0, 6), version]
                                   + ([clips] if clips else [])).encode()).hexdigest()[:12]


def stand_ins(go: dict, mpu: float | None) -> set[str]:
    """The keys an older body of the same go (same video, times and scale) may have: made under an earlier VERSION, or
    before its full-size clips came. Kept, and shown, until the go's body is made again."""
    bare = {k: v for k, v in go.items() if k != "clips"}
    return {key(g, mpu, v) for v in range(1, VERSION + 1) for g in (go, bare)} - {key(go, mpu)}


SIZE_AGAIN = .03    # a go's body is made again where the climber's size it was made with is off by more than this
SIZE_MIN, SIZE_MAX = .6, 1.5    # a climber's size in a video against their stature's, at most this far either way
VIDEO_SCALE_FAR = 1.4   # a video's own scale this many times the mesh's, or less than 1/this, says nothing of the climber's size:
                        # its estimate is wrong (one of Taylor's clips on Johnny can't lead: 0.31 m a unit against 0.67)


def go_size(scale: dict | None, go: dict) -> float | None:
    """A go's climber's size in its video against its stature's (solve()'s size), as the mesh's scale step measured
    them (scale.json's estimate for the video, of many frames, with each bone's direction to the camera allowed for);
    None where it has none, or its estimate is VIDEO_SCALE_FAR from the mesh's. solve()'s own measure, of bones against the rock behind them, comes out short where limbs
    point off the rock: 0.78 against the scale step's 0.93 on a steep roof (ngN8jSn0HF4), while within 10% elsewhere.

    Args:
        scale: the mesh's scale.json.
        go: with url, mpu and stature ([height, wingspan] cm).
    """
    e = next((e for e in (scale or {}).get("estimates") or [] if e.get("group") == go["url"]), None)
    per = e and (e.get("raw_metres_per_unit") or e.get("metres_per_unit"))
    if not per or not go.get("mpu") or not 1 / VIDEO_SCALE_FAR <= go["mpu"] / per <= VIDEO_SCALE_FAR:
        return None
    return round(go["mpu"] / per * (e.get("height_cm") or go["stature"][0]) / go["stature"][0], 3)


GRAB_BEFORE, GRAB_AFTER = 1.0, 1.5     # seconds about a hand's taking a hold looked at closely, at the video's full size


def grab_windows(go: dict, grips_: list[dict]) -> list[list[float]]:
    """The times about each hand's taking a hold in a go (its grips()), to have full-size clips of: [[t0, t1]]."""
    return [[max(go["t0"], g["t0"] - GRAB_BEFORE), min(go["t1"], g["t0"] + GRAB_AFTER)] for g in grips_
            if g.get("limb") in _HANDS and g["t0"] + GRAB_AFTER > go["t0"] and g["t0"] - GRAB_BEFORE < go["t1"]]


def goes_wanted(lines: dict | None, of: dict[str, list[str]], every: bool = False) -> list[dict]:
    """The goes to make bodies of, from betalines.py's record (lines.json: each video's goes, as betagoes.given() keeps
    them) and the climbs' videos (of: {climb id: [url]}): of each climb, one (a send if it has any, else the go that
    got furthest, then the longest), or with every, all its shown goes. A video of no climb counts as one climb of
    its own. Each is {url, t0, t1, sent, reach, climb}, a climb's first."""
    told = (lines or {}).get("holds") or {}
    climb_of: dict[str, str] = {}
    for cid, urls in of.items():
        for u in urls:
            climb_of.setdefault(u, cid)
    by: dict[str, list[dict]] = {}
    for url, h in told.items():
        for g in h.get("goes") or []:
            if g.get("shown") and g.get("t1", 0) > g.get("t0", 0):
                cid = climb_of.get(url, f"video:{url}")
                by.setdefault(cid, []).append({"url": url, "t0": float(g["t0"]), "t1": float(g["t1"]), "sent": bool(g.get("sent")),
                                               "reach": float(g.get("reach") or 0), "climb": cid})
    out = []
    for cid in sorted(by):
        gs = sorted(by[cid], key=lambda g: (not g["sent"], -g["reach"], -(g["t1"] - g["t0"]), g["url"], g["t0"]))
        out += gs if every else gs[:1]
    return out


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((mesh_dir / FILE).read_text())
    except (OSError, ValueError):
        return None


def load_go(mesh_dir: Path, k: str) -> dict | None:
    if not k.isalnum():
        return None
    try:
        return json.loads((mesh_dir / GO_FILE.format(key=k)).read_text())
    except (OSError, ValueError):
        return None


def write_json(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    os.replace(tmp, path)


# ---------------------------------------------------------------------------------------------- the rock
class Rock:
    """A mesh's triangles to cast rays at (beta.Mesh), its vertices' normals, and the signed distance of points from
    its nearest surface (+ outside, - inside)."""

    def __init__(self, mesh_dir: Path):
        import numpy as np
        from scipy.spatial import cKDTree
        import beta
        import cores
        self.mesh = beta.Mesh(*beta.geometry(mesh_dir))
        N = np.zeros_like(self.mesh.V)
        fn = np.cross(self.mesh.e1, self.mesh.e2)
        for k in range(3):
            np.add.at(N, self.mesh.F[:, k], fn)
        self.N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        self.V = self.mesh.V
        # its cells left as split (not shrunk to the points in them, nor split at medians): a nearest-vertex search from a
        # point a metre off a dense mesh is then ~10 times as quick, and from 3 m ~50 times (Johnny can't lead, 3.4M
        # vertices, Dec 4, 2026: the defaults made a body's fit of a frame a minute or two)
        self.tree = cKDTree(self.V, balanced_tree=False, compact_nodes=False)
        self.workers = min(SDF_WORKERS, cores.cpu_budget())

    def nearest(self, P):
        """The index of the vertex nearest each point of P."""
        return self.tree.query(P, workers=self.workers if len(P) >= 1000 else 1)[1]     # the solve's many guesses at once

    def sdf(self, P):
        import numpy as np
        P = np.atleast_2d(np.asarray(P, float))
        i = self.nearest(P)
        return np.einsum("ij,ij->i", P - self.V[i], self.N[i])

    def gaps(self, P):
        """Each point's signed distance, and how far it is from the nearest vertex: the first is small off the mesh's
        edge too, in the plane of its last faces; the second isn't."""
        import numpy as np
        P = np.atleast_2d(np.asarray(P, float))
        far, i = self.tree.query(P)
        return np.einsum("ij,ij->i", P - self.V[i], self.N[i]), far

    def normal(self, p):
        import numpy as np
        return self.N[self.nearest(np.atleast_2d(np.asarray(p, float)))[0]]


def _unit(v):
    import numpy as np
    return v / max(float(np.linalg.norm(v)), 1e-12)


def _quat(R) -> list[float]:
    import numpy as np
    w = np.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = np.copysign(np.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2, R[2, 1] - R[1, 2])
    y = np.copysign(np.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2, R[0, 2] - R[2, 0])
    z = np.copysign(np.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2, R[1, 0] - R[0, 1])
    return [float(w), float(x), float(y), float(z)]


def video_camera(rock: Rock, cam: dict, pose: dict, size: tuple[int, int]) -> dict | None:
    """A frame's own camera (cameras.json's form: q, t, lens; with err_px and inliers), from rock pixels of it (not the
    climber's) taken through its homography into the placed photo it matched (cam) and cast onto the mesh there; the
    focal length is whichever of a range reprojects them best. None where too few hit the rock. fits: the pose at each
    focal length of the range that had one, [f, score (lower better), q, t, err_px], for go_cameras() to keep to one."""
    import cv2
    import numpy as np
    W, H = size
    csize = (cam["lens"]["width"], cam["lens"]["height"])
    view = rock.mesh.view(cam, csize)
    Hm = np.asarray(pose["H"], float).reshape(3, 3)
    kp = np.asarray(pose["kp"], float)[np.asarray(pose["sc"]) >= .3]
    if not len(kp):
        return None
    lo, hi = kp.min(0), kp.max(0)
    pad = .25 * (hi - lo).max()
    obj, img = [], []
    for u in np.linspace(.03, .97, 36) * W:
        for v in np.linspace(.03, .97, 24) * H:
            if lo[0] - pad < u < hi[0] + pad and lo[1] - pad < v < hi[1] + pad:
                continue      # the climber, who isn't the rock
            q = Hm @ np.array([u, v, 1.0])
            uv = q[:2] / q[2]
            if not (0 <= uv[0] < csize[0] and 0 <= uv[1] < csize[1]):
                continue
            X, _ = view.hit(uv)
            if X is not None:
                obj.append(X)
                img.append((u, v))
    if len(obj) < 20:
        return None
    obj, img = np.asarray(obj, np.float64), np.asarray(img, np.float64)
    best, fits = None, []
    for f in np.geomspace(.5, 2.5, 13) * max(W, H):
        K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]])
        ok, rv, tv, inl = cv2.solvePnPRansac(obj, img, K, None, reprojectionError=6, iterationsCount=300)
        if not ok or inl is None or len(inl) < 15:
            continue
        proj, _ = cv2.projectPoints(obj[inl[:, 0]], rv, tv, K, None)
        err = float(np.median(np.linalg.norm(proj[:, 0] - img[inl[:, 0]], axis=1)))
        score = err / np.sqrt(len(inl) / len(obj))
        fits.append([float(f), float(score), _quat(cv2.Rodrigues(rv)[0]), [float(x) for x in tv.ravel()], round(err, 1)])
        if best is None or score < best[0]:
            best = (score, f, rv, tv, len(inl), err)
    if not best:
        return None
    _, f, rv, tv, n, err = best
    R, _ = cv2.Rodrigues(rv)
    return {"q": _quat(R), "t": [float(x) for x in tv.ravel()], "lens": {"model": 0, "width": W, "height": H, "params": [float(f), W / 2, H / 2]},
            "err_px": round(err, 1), "inliers": int(n), "fits": fits}


CAM_SMOOTH = 1.0    # seconds each side of a frame whose cameras' median go_cameras() gives it (single frames' wrong poses left out)


def _go_fits(vcams: dict) -> dict:
    """Each frame's fit ([f, score, q, t, err_px], video_camera()'s fits) at one focal length for the go, the one that
    fits its frames best together; a frame's own best where the go's fits it much worse (a zoom). Each frame's own
    best often differs by a step of the range, which moves its camera along its axis with the zoom: by metres a frame,
    a wide lens's flipping between two (ngN8jSn0HF4, from a tripod: its bones' lengths off by 28%)."""
    keys = sorted(vcams, key=float)
    best = {k: min(c.get("fits") or [[c["lens"]["params"][0], 1.0, c["q"], c["t"], c["err_px"]]], key=lambda x: x[1]) for k, c in vcams.items()}
    focals = sorted({round(x[0], 3) for c in vcams.values() for x in c.get("fits") or []})

    def at(c, f):
        return next((x for x in c.get("fits") or [] if round(x[0], 3) == f), None)
    # each focal length's worth for the go: its fit's score against each frame's best (a frame it has none of: 3 times)
    f_go = min(focals, key=lambda f: sum((x[1] / max(best[k][1], 1e-9)) if (x := at(vcams[k], f)) else 3 for k in keys)) if focals else None
    out = {}
    for k in keys:
        b = best[k]
        x = at(vcams[k], f_go) if f_go is not None else None
        out[k] = x if x and x[4] <= max(2 * b[4], b[4] + 1) else b
    return out


def steady(vcams: dict) -> dict:
    """Each frame's own camera (video_camera()'s) at the go's focal length (_go_fits()), for the solve to see the
    climber through cameras that agree with each other."""
    out = {}
    for k, x in _go_fits(vcams).items():
        c = vcams[k]
        W, H = c["lens"]["width"], c["lens"]["height"]
        out[k] = {**c, "q": x[2], "t": x[3], "err_px": x[4], "lens": {**c["lens"], "params": [x[0], W / 2, H / 2]}}
    return out


def go_cameras(vcams: dict) -> dict:
    """Each frame's camera as the viewer looks from it (the video's view of the go), by str(round(t, 2)): {eye, dir,
    fov (vertical, degrees), aspect}, in the mesh's units: at one focal length for the go (_go_fits()), each the median
    of those within CAM_SMOOTH of it."""
    import numpy as np
    import beta
    if not vcams:
        return {}
    keys = sorted(vcams, key=float)
    poses = {}
    for k, x in _go_fits(vcams).items():
        c = vcams[k]
        R = np.asarray(beta._rotation(x[2]))
        poses[k] = (-R.T @ np.asarray(x[3]), R.T @ np.array([0.0, 0, 1]), x[0], c["lens"]["width"], c["lens"]["height"])
    out, rd = {}, lambda p: [round(float(v), 4) for v in p]
    for k in keys:
        near = [poses[j] for j in keys if abs(float(j) - float(k)) <= CAM_SMOOTH + 1e-6]
        eye = np.median([p[0] for p in near], axis=0)
        d = np.median([p[1] for p in near], axis=0)
        d /= max(np.linalg.norm(d), 1e-9)
        f, W, H = float(np.median([p[2] for p in near])), poses[k][3], poses[k][4]
        out[k] = {"eye": rd(eye), "dir": rd(d), "fov": round(float(np.degrees(2 * np.arctan(H / 2 / f))), 2), "aspect": round(W / H, 4)}
    return out


# ---------------------------------------------------------------------------------------------- SAM 3D Body
# SAM's code at the image's commit (b5c765a), where it says CUDA whatever device its model is on (its estimator and its
# model move each frame "to cuda" in eight places), and moves a frame's numbers as they are, 64-bit ones too, which a
# Mac's GPU has none of: what a copy has changed to run on another device (anywhere())
ANYWHERE = {"sam_3d_body/sam_3d_body_estimator.py": [('recursive_to(batch, "cuda")', "recursive_to(batch, self.device)", 1)],
            "sam_3d_body/models/meta_arch/sam3d_body.py": [
                (".cuda()", ".to(next(self.parameters()).device)", 5),
                ('recursive_to(batch_lhand, "cuda")', "recursive_to(batch_lhand, next(self.parameters()).device)", 1),
                ('recursive_to(batch_rhand, "cuda")', "recursive_to(batch_rhand, next(self.parameters()).device)", 1)],
            # MHR, the body model (TorchScript), multiplies by sparse matrices, which a Mac's GPU has no kernels for: it
            # failed there in model_parameters_to_joint_parameters() (taytay, Dec 9, 2026). On a Mac it runs on the CPU,
            # the rest on the GPU; it's small beside the backbone
            "sam_3d_body/models/heads/mhr_head.py": [
                ("""        curr_skinned_verts, curr_skel_state = self.mhr(
            shape_params, model_params, expr_params
        )
""", """        if shape_params.device.type == "mps":
            curr_skinned_verts, curr_skel_state = (t.to(shape_params.device) for t in self.mhr.cpu()(
                shape_params.cpu(), model_params.cpu(), None if expr_params is None else expr_params.cpu()))
        else:
            curr_skinned_verts, curr_skel_state = self.mhr(
                shape_params, model_params, expr_params
            )
""", 1)],
            "sam_3d_body/utils/dist.py": [
                ("            return x.to(target)",
                 '            return (x.float() if x.dtype == torch.float64 and str(target).startswith("mps") else x).to(target)', 1)]}
# what a copy of it changes on every device, CUDA too, to wait on the GPU less: indexing with masks, Python lists and
# tensors made on the CPU each made it wait for all queued work (~2,300 waits a full-size frame's pass, ~540 a frame's
# body). Where others share a GPU each wait costs ms: on hal's busy 3090 a frame took 1.2 s, 4.8 s with its hand decoder,
# and 0.5 s and 1.9 s with these, its outputs as near the code's own as two runs of that are to each other (Dec 10,
# 2026: 16 full-size frames of a go). With unitquat_to_euler() and quicker() for what isn't in SAM's code
_ON = '''

_ON = {}


def on(t, like):
    """t (a CPU tensor of indices, or a mask) as indices on like's device, kept: indexing with it waits on nothing."""
    key = (t.dtype, tuple(t.flatten().tolist()), like.device)
    got = _ON.get(key)
    if got is None:
        got = _ON[key] = (t.nonzero().flatten() if t.dtype == torch.bool else t).to(like.device)
    return got
'''
QUICKER = {
    "sam_3d_body/models/modules/mhr_utils.py": [
        ("def compact_cont_to_model_params_body(body_pose_cont):", _ON.lstrip("\n") + "\n\ndef compact_cont_to_model_params_body(body_pose_cont):", 1),
        ("    body_pose_params[..., all_param_3dof_rot_idxs.flatten()] = body_params_3dofs\n",
         "    body_pose_params[..., on(all_param_3dof_rot_idxs.flatten(), body_pose_params)] = body_params_3dofs\n", 1),
        ("    body_pose_params[..., all_param_1dof_rot_idxs] = body_params_1dofs\n",
         "    body_pose_params[..., on(all_param_1dof_rot_idxs, body_pose_params)] = body_params_1dofs\n", 1),
        ("torch.zeros(*hand_cont.shape[:-1], 27).to(hand_cont)",
         "torch.zeros(*hand_cont.shape[:-1], 27, dtype=hand_cont.dtype, device=hand_cont.device)", 1),
        ("torch.zeros(*hand_model_params.shape[:-1], 54).to(hand_model_params)",
         "torch.zeros(*hand_model_params.shape[:-1], 54, dtype=hand_model_params.dtype, device=hand_model_params.device)", 1),
        ("torch.zeros(*body_pose_cont.shape[:-1], 133).to(body_pose_cont)",
         "torch.zeros(*body_pose_cont.shape[:-1], 133, dtype=body_pose_cont.dtype, device=body_pose_cont.device)", 1),
        ("    body_pose_params[..., all_param_1dof_trans_idxs] = body_params_trans\n",
         "    body_pose_params[..., on(all_param_1dof_trans_idxs, body_pose_params)] = body_params_trans\n", 1)],
    "sam_3d_body/models/heads/mhr_head.py": [
        ("\nimport torch\n", "\nimport torch\n" + _ON, 1),
        ("pred_pose_euler[:, mhr_param_hand_mask] = 0", "pred_pose_euler[:, on(mhr_param_hand_mask, pred_pose_euler)] = 0", 1),
        ('"faces": self.faces.cpu().numpy(),',
         '"faces": self.__dict__["_faces_np"] if "_faces_np" in self.__dict__ else self.__dict__.setdefault("_faces_np", self.faces.cpu().numpy()),', 1)],
    "sam_3d_body/models/decoders/prompt_encoder.py": [
        ("""        assert points.min() >= 0 and points.max() <= 1
        point_embedding = self.pe_layer._pe_encoding(points.to(torch.float))
        point_embedding[labels == -2] = 0.0  # invalid points
        point_embedding[labels == -2] += self.invalid_point_embed.weight
        point_embedding[labels == -1] = 0.0
        point_embedding[labels == -1] += self.not_a_point_embed.weight
        for i in range(self.num_body_joints):
            point_embedding[labels == i] += self.point_embeddings[i].weight
""", """        point_embedding = self.pe_layer._pe_encoding(points.to(torch.float))
        point_embedding = torch.where((labels == -2)[..., None], self.invalid_point_embed.weight.to(point_embedding.dtype), point_embedding)
        point_embedding = torch.where((labels == -1)[..., None], self.not_a_point_embed.weight.to(point_embedding.dtype), point_embedding)
        joint = (labels >= 0) & (labels < self.num_body_joints) & (labels == labels.round())
        weights = torch.cat([e.weight for e in self.point_embeddings]).to(point_embedding.dtype)
        point_embedding = torch.where(joint[..., None], point_embedding + weights[labels.clamp(0, self.num_body_joints - 1).long()], point_embedding)
""", 1)],
    "sam_3d_body/models/meta_arch/sam3d_body.py": [
        ("            self.hand_batch_idx = []\n            self.body_batch_idx = list(range(batch_size * num_person))\n",
         "            self.hand_batch_idx = torch.zeros(0, dtype=torch.long, device=batch[\"img\"].device)\n"
         "            self.body_batch_idx = torch.arange(batch_size * num_person, device=batch[\"img\"].device)\n", 1),
        ("            self.hand_batch_idx = list(range(batch_size * num_person))\n            self.body_batch_idx = []\n",
         "            self.hand_batch_idx = torch.arange(batch_size * num_person, device=batch[\"img\"].device)\n"
         "            self.body_batch_idx = torch.zeros(0, dtype=torch.long, device=batch[\"img\"].device)\n", 1),
        ("        self.hand_batch_idx = []\n        self.body_batch_idx = list(range(batch_size * num_person))\n",
         "        self.hand_batch_idx = torch.zeros(0, dtype=torch.long, device=batch[\"img\"].device)\n"
         "        self.body_batch_idx = torch.arange(batch_size * num_person, device=batch[\"img\"].device)\n", 1),
        ('keypoints_prompt = torch.zeros((batch_size * num_person, 1, 3)).to(batch["img"])',
         'keypoints_prompt = torch.zeros((batch_size * num_person, 1, 3), dtype=batch["img"].dtype, device=batch["img"].device)', 1)]}
SAM_SAMPLE = "notebook/images/dancing.jpg"      # SAM's own sample picture, in its code
SAM_CHECK = Path(__file__).with_name("samcheck.json")   # where a CUDA GPU put that picture's joints (Sam.check())
SAM_CHECK_M = .03       # the median a device's may be off those by, in metres, for its bodies to be kept
# what a Mac's GPU runs SAM's backbone in (SAM_MPS_DTYPES: several, tried in turn): float32, as it has no bfloat16, the
# model's own. Not float16 unasked, the nearest in size: it tops out near 65,000, where bfloat16 has float32's range,
# and one sample picture's joints (check()) wouldn't show a frame that overflows; nor has it been run anywhere yet
MPS_DTYPES = tuple(t for t in os.environ.get("SAM_MPS_DTYPES", "float32").split(",") if t in ("float16", "float32", "bfloat16"))


def anywhere(code: str, device: str = "mps") -> str:
    """A copy of SAM's code that waits on the GPU less (QUICKER) and, off CUDA, runs on its model's device, whichever
    that is (ANYWHERE), in a temporary folder.

    Raises:
        RuntimeError: the code isn't the commit QUICKER and ANYWHERE were written for.
    """
    copy = Path(tempfile.mkdtemp(prefix="sam-anywhere-")) / "sam-3d-body"
    shutil.copytree(code, copy, ignore=shutil.ignore_patterns("assets", "notebook", ".git", "__pycache__"))
    for name, changes in [*QUICKER.items(), *(() if device.startswith("cuda") else ANYWHERE.items())]:
        text = (copy / name).read_text()
        for old, new, count in changes:
            if text.count(old) != count:
                raise RuntimeError(f"SAM 3D Body's {name} isn't the code this was written for: {old.strip()!r} is in it "
                                   f"{text.count(old)} times, not {count}")
            text = text.replace(old, new)
        (copy / name).write_text(text)
    return str(copy)


def unitquat_to_euler(convention: str, quat, as_tuple: bool = False, degrees: bool = False, epsilon: float = 1e-7):
    """roma's (1.5, which SAM's code converts with) with torch.where in place of its masked writes, which each waited on
    the GPU (QUICKER): the same numbers."""
    import math
    import roma
    import torch
    from roma.euler import _elementary_basis_index
    assert len(convention) == 3
    pi, lamb = math.pi, math.pi / 2
    extrinsic = convention.islower()
    if not extrinsic:
        convention = convention.lower()[::-1]
    quat, batch_shape = roma.internal.flatten_batch_dims(quat, end_dim=-2)
    i, j, k = (_elementary_basis_index(c) for c in convention)
    assert i != j and j != k, "Consecutive axes should not be identical."
    symmetric = i == k
    if symmetric:
        k = 3 - i - j
    sign = (i - j) * (j - k) * (k - i) // 2
    if symmetric:
        a, b, c, d = quat[:, 3], quat[:, i], quat[:, j], quat[:, k] * sign
    else:
        a, b = quat[:, 3] - quat[:, j], quat[:, i] + quat[:, k] * sign
        c, d = quat[:, j] + quat[:, 3], quat[:, k] * sign - quat[:, i]
    first, third = (0, 2) if extrinsic else (2, 0)
    angles = [torch.empty(quat.shape[0], device=quat.device, dtype=quat.dtype) for _ in range(3)]
    angles[1] = 2 * torch.atan2(torch.hypot(c, d), torch.hypot(a, b))
    case1 = torch.abs(angles[1]) <= epsilon
    case2 = torch.abs(angles[1] - pi) <= epsilon
    half_sum, half_diff = torch.atan2(b, a), torch.atan2(d, c)
    angles[first] = half_sum - half_diff
    angles[third] = half_sum + half_diff
    angles[2] = torch.where(case1 | case2, torch.zeros_like(angles[2]), angles[2])
    angles[0] = torch.where(case1, 2 * half_sum, angles[0])
    angles[0] = torch.where(case2, 2 * (-1 if extrinsic else 1) * half_diff, angles[0])
    if not symmetric:
        angles[third] = angles[third] * sign
        angles[1] = angles[1] - lamb
    for n in range(3):
        x = angles[n]
        x = torch.where(x < -pi, x + 2 * pi, x)
        x = torch.where(x > pi, x - 2 * pi, x)
        angles[n] = roma.internal.unflatten_batch_dims(torch.rad2deg(x) if degrees else x, batch_shape)
    return tuple(angles) if as_tuple else torch.stack(angles, dim=-1)


def quicker(model) -> None:
    """What QUICKER changes of a loaded model, and of roma, rather than of SAM's code: its keypoints' indices as
    tensors on its device, not Python lists, and roma's unitquat_to_euler() as above."""
    import roma.euler
    import torch
    roma.euler.unitquat_to_euler = unitquat_to_euler
    dev = next(model.parameters()).device
    for name in ("keypoint_embedding_idxs", "keypoint_embedding_idxs_hand", "keypoint3d_embedding_idxs", "keypoint3d_embedding_idxs_hand"):
        if isinstance(getattr(model, name, None), list):
            setattr(model, name, torch.tensor(getattr(model, name), dtype=torch.long, device=dev))


def sam_device(device: str | None = None) -> str:
    """Where SAM 3D Body runs: the device asked for, else a CUDA GPU, else a Mac's (MPS; BODY_MPS=0 leaves that out).
    With neither it raises, as VGGT and splats do: on the CPU a frame took 82 s on 8 threads, where a GPU took 0.8 s
    (Dec 9, 2026, experiments/samspeed: hours a go)."""
    import torch
    if device:
        return device
    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(getattr(torch, "backends", None), "mps", None)
    if mps is not None and mps.is_available() and os.environ.get("BODY_MPS") != "0":
        return "mps"
    raise RuntimeError("no CUDA GPU is visible here for SAM 3D Body, nor a Mac's, and it runs on nothing else")


class Sam:
    """SAM 3D Body, loaded once: its weights from weights_dir (SAM_FILES), its code from SAM_CODE, as a copy that waits
    on the GPU less and, off CUDA, runs on another device (anywhere()); on a Mac's GPU with its backbone in
    the first of MPS_DTYPES that loads and puts its sample picture's joints where a CUDA GPU does (check()), so that a
    device it can't run on, or runs wrongly on, fails the job before any go is looked at."""

    def __init__(self, weights_dir: Path, device: str = "cuda", log=None, dtypes: tuple | None = None):
        self.device, self.dtype, self.checked = device, None, None
        dtypes = dtypes or (MPS_DTYPES if device == "mps" else None)
        code = anywhere(SAM_CODE, device)
        if code not in sys.path:
            sys.path.insert(0, code)
        import gc
        import torch
        import sam_3d_body.build_models as build
        from sam_3d_body import SAM3DBodyEstimator, load_sam_3d_body
        hub_load, get_config = torch.hub.load, build.get_config

        def local(repo, model, *args, **kwargs):     # DINOv3 from the image's copy, at the commit pinned there
            if repo == "facebookresearch/dinov3" and Path(DINOV3_CODE, "hubconf.py").is_file():
                repo, kwargs["source"] = DINOV3_CODE, "local"
            return hub_load(repo, model, *args, **kwargs)

        def load(dtype: str | None, device: str = device):
            def config(path):       # its backbone's numbers, where they aren't to be the model's own
                cfg = get_config(path)
                cfg.defrost()
                cfg.TRAIN.USE_FP16, cfg.TRAIN.FP16_TYPE = dtype != "float32", "float16" if dtype == "float32" else dtype
                cfg.freeze()
                return cfg
            torch.hub.load, build.get_config = local, config if dtype else get_config
            try:
                model, cfg = load_sam_3d_body(str(weights_dir / "model.ckpt"), device=device, mhr_path=str(weights_dir / "assets" / "mhr_model.pt"))
            finally:
                torch.hub.load, build.get_config = hub_load, get_config
            quicker(model)
            return SAM3DBodyEstimator(sam_3d_body_model=model, model_cfg=cfg)
        if not dtypes:
            self.est = load(None)
            return
        # a Mac whose GPU won't run it at all runs it on its CPU, in float32: 5 s a frame on 8 of a Threadripper 3960X's
        # threads, where the model's own bfloat16 took 82 s there (Dec 9, 2026), and 1.6 mm off a CUDA GPU's joints
        tries = [(device, d) for d in dtypes] + ([("cpu", "float32")] if device == "mps" and os.environ.get("BODY_MPS_CPU") != "0" else [])
        failed = []
        for where, dtype in tries:
            try:
                self.est, self.dtype, self.device = load(dtype, where), dtype, where
                self.checked = self.check()
                break
            except Exception as e:  # noqa: BLE001 - the next kind of number is tried
                text = str(e)     # a TorchScript error's own reason is at its end, after its traceback
                failed.append(f"{where}, {dtype}: {type(e).__name__}: " + (text if len(text) <= 1200 else f"{text[:300]} ... {text[-800:]}"))
                if log:
                    log(f"body: SAM 3D Body won't run on {failed[-1]}")
                self.est = None
                gc.collect()
                if where == "mps":
                    torch.mps.empty_cache()
        if self.est is None:
            raise RuntimeError(f"SAM 3D Body doesn't run on this machine's {device}: " + "; ".join(failed))
        if log and self.checked:
            log(f"body: SAM 3D Body on {self.device}, its backbone in {self.dtype}: its sample's joints a median "
                f"{self.checked['median_mm']:.1f} mm from a CUDA GPU's ({self.checked['max_mm']:.1f} mm at most), "
                f"a frame in {self.checked['seconds']:.1f} s, {self.checked['full_seconds']:.1f} s with its hand decoder")

    def sample(self, kind: str = "body") -> tuple[list, float]:
        """SAM's body in its own sample picture, the box all of it: its 3D keypoints (metres, as it gives them) and
        the seconds it took."""
        import cv2
        import numpy as np
        rgb = cv2.cvtColor(cv2.imread(str(Path(SAM_CODE, SAM_SAMPLE))), cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        t = time.time()
        res = self.est.process_one_image(rgb, bboxes=np.array([0, 0, w, h], np.float32), cam_int=None, inference_type=kind)
        if not res:
            raise RuntimeError("SAM 3D Body found no body in its own sample picture")
        return np.asarray(res[0]["pred_keypoints_3d"], float).tolist(), time.time() - t

    def check(self) -> dict | None:
        """Whether this device puts the sample picture's joints where a CUDA GPU did (SAM_CHECK): how far off they
        are, and a frame's seconds (the second, as the first has its start-up in it), with its hand decoder too. None
        where the code here has no sample picture, or there's nothing to hold it to.

        Raises:
            RuntimeError: their median is over SAM_CHECK_M off, or a joint isn't a number.
        """
        import numpy as np
        if not Path(SAM_CODE, SAM_SAMPLE).is_file() or not SAM_CHECK.is_file():
            return None
        want = np.asarray(json.loads(SAM_CHECK.read_text())["kp3"], float)
        self.sample()
        got, seconds = self.sample()
        _, full = self.sample("full")
        off = np.linalg.norm(np.asarray(got, float) - want, axis=1)
        if not np.isfinite(off).all() or float(np.median(off)) > SAM_CHECK_M:
            raise RuntimeError(f"its sample's joints are a median {float(np.nanmedian(off)) * 1000:.0f} mm from a CUDA GPU's "
                               f"(over {SAM_CHECK_M * 1000:.0f} mm, or not numbers)")
        return {"median_mm": float(np.median(off)) * 1000, "max_mm": float(off.max()) * 1000, "seconds": seconds, "full_seconds": full}

    def frame(self, rgb, pose: dict, focal: float | None, closely: bool = False) -> dict | None:
        """SAM's body in a frame (rgb, as beta looked at it), given beta's keypoints there (pose: kp, sc) for the box round
        the climber and how well it agrees, and the frame's focal length: {prior: {halpe id: [x, y, z less the hips']},
        only where it agrees; hands: {lh, rh: 21 points}; arm: {l, r: shoulder, elbow, wrist, olecranon, fossa}; gap;
        kp3, kp2: all its MHR70 keypoints, in 3D and in the frame's pixels}, all in the camera's frame, metres. None where it found no body. closely: with its hand decoder too, on crops of
        the hands (for a full-size frame, where they're big enough to see)."""
        import numpy as np
        import torch
        kp, sc = np.asarray(pose["kp"], float), np.asarray(pose["sc"], float)
        good = kp[sc >= .2]
        if len(good) < 6:
            return None
        lo, hi = good.min(0), good.max(0)
        pad = .15 * (hi - lo).max()
        h, w = rgb.shape[:2]
        box = np.array([max(0, lo[0] - pad), max(0, lo[1] - pad), min(w, hi[0] + pad), min(h, hi[1] + pad)], np.float32)
        K = None
        if focal:
            K = torch.tensor([[[focal, 0, w / 2], [0, focal, h / 2], [0, 0, 1]]], dtype=torch.float32)
        # its body decoder alone: the full one's hand decoder changed none of what's kept here (Dec 3, 2026: 24 frames
        # within the 0.1 mm they're rounded to) and took 3.5 times as long
        res = self.est.process_one_image(rgb, bboxes=box, cam_int=K, inference_type="full" if closely else "body")
        if not res:
            return None
        r = res[0]
        k3 = np.asarray(r["pred_keypoints_3d"]) + np.asarray(r["pred_cam_t"])
        k2 = np.asarray(r["pred_keypoints_2d"])
        both = [i for i in TO_MHR if sc[i] >= .3]
        gap = float(np.median([np.linalg.norm(k2[TO_MHR[i]] - kp[i]) for i in both])) / (hi - lo).max() if len(both) >= 6 else 1.0
        hips = k3[[9, 10]].mean(0)
        rd = lambda p: [round(float(c), 4) for c in p]  # noqa: E731
        return {"prior": {str(i): rd(k3[m] - hips) for i, m in TO_MHR.items()} if gap <= SAM_AGREE else None,
                "hands": {hand: [rd(k3[i]) for i in idx] for hand, idx in SAM_HANDS.items()},
                "arm": {side: [rd(k3[i]) for i in idx] for side, idx in SAM_ARMS.items()}, "gap": round(gap, 3),
                "kp3": [rd(p) for p in k3], "kp2": [[round(float(c), 1) for c in p] for p in k2]}


# ---------------------------------------------------------------------------------------------- the solve
def bones(h_cm: float, span_cm: float) -> dict:
    """Each bone's length in metres, for a climber h_cm tall with a span_cm wingspan (scale.SEGMENTS's shares, and
    usual ones for the rest)."""
    import numpy as np
    import scale
    h, s = h_cm / 100, span_cm / 100
    seg = {n: share * (s if arm else h) for n, (_, share, arm) in scale.SEGMENTS.items()}
    shoulder, hip = .23 * h, .12 * h
    B = {(5, 7): seg["upper_arm"], (6, 8): seg["upper_arm"], (7, 9): seg["forearm"], (8, 10): seg["forearm"],
         (11, 13): seg["thigh"], (12, 14): seg["thigh"], (13, 15): seg["shank"], (14, 16): seg["shank"],
         (18, 19): seg["torso"], (5, 6): shoulder, (11, 12): hip, (18, 5): shoulder / 2, (18, 6): shoulder / 2,
         (19, 11): hip / 2, (19, 12): hip / 2, (18, 17): .17 * h, (18, 0): .1 * h, (0, 17): .09 * h,
         (5, 11): float(np.hypot(seg["torso"], (shoulder - hip) / 2)), (6, 12): float(np.hypot(seg["torso"], (shoulder - hip) / 2))}
    for an, toe, small, heel in ((15, 20, 22, 24), (16, 21, 23, 25)):     # each foot a rigid triangle on its ankle
        B.update({(an, toe): .125 * h, (an, small): .11 * h, (an, heel): .05 * h, (toe, heel): .14 * h,
                  (small, heel): .125 * h, (toe, small): .045 * h})
    return B


def _carry(u, v):
    """The least turn taking direction u onto v."""
    import numpy as np
    w, c = np.cross(u, v), u @ v
    if c < -.999:
        return -np.eye(3)
    K = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def _inside(sh, el, a):
    """The way the elbow's inside faces, square to the upper arm sh-el, from SAM's arm a (shoulder, elbow, wrist,
    olecranon, fossa) carried onto it."""
    su, u = _unit(a[1] - a[0]), _unit(el - sh)
    d = a[4] - a[3]
    d = d - (d @ su) * su
    d = _carry(su, u) @ d
    return _unit(d - (d @ u) * u)


def _units(v):
    """_unit() of each vector along the last axis."""
    import numpy as np
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _dots(a, b):
    import numpy as np
    return np.einsum("...i,...i->...", a, b)


def _degs(a, b):
    import numpy as np
    return np.degrees(np.arccos(np.clip(_dots(_units(a), _units(b)), -1, 1)))


def seg_gaps(p, q, a, b):
    """The least distance between the segments p-q and a-b, of each along the leading axes."""
    import numpy as np
    d1, d2, r = q - p, b - a, p - a
    A, E, F = _dots(d1, d1), _dots(d2, d2), _dots(d2, r)
    C, Bb = _dots(d1, r), _dots(d1, d2)
    den = A * E - Bb * Bb
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(den > 1e-12, np.clip((Bb * F - C * E) / den, 0, 1), 0.0)
        t = np.where(E > 1e-12, (Bb * s + F) / E, 0.0)
        s = np.where(t < 0, np.where(A > 1e-12, np.clip(-C / A, 0, 1), 0.0),
                     np.where(t > 1, np.where(A > 1e-12, np.clip((Bb - C) / A, 0, 1), 0.0), s))
    t = np.clip(t, 0, 1)
    return np.linalg.norm((p + s[..., None] * d1) - (a + t[..., None] * d2), axis=-1)


_LIMB_A = [a for (a, b) in LIMB_OF for _ in range(9)]
_LIMB_B = [b for (a, b) in LIMB_OF for _ in range(9)]
_TORSO = [(a, b, t) for t in (.2, .5, .8) for a, b in ((5, 11), (6, 12), (18, 19))]
_JOINTS_BIG, _JOINTS_SMALL = [13, 14, 7, 8, 11, 12, 5, 6], [9, 10, 15, 16, 20, 21, 22, 23, 24, 25]
_HANDS, _FEET = {"lh": 9, "rh": 10}, {"lf": (20, 22, 24, 15), "rf": (21, 23, 25, 16)}
_LIMB = {"lh": (5, 7, 9), "rh": (6, 8, 10), "lf": (11, 13, 15, 20), "rf": (12, 14, 16, 21)}      # each limb's joints, from the trunk out
_POOL: dict = {}


def _pool():
    """Threads for a frame's other starts, made once in each process (solve() runs in forked ones, which a parent's
    threads aren't in)."""
    import concurrent.futures
    if os.getpid() not in _POOL:
        _POOL.clear()
        _POOL[os.getpid()] = concurrent.futures.ThreadPoolExecutor(3)
    return _POOL[os.getpid()]


def _least_squares(F, x0, lb, ub, **kw):
    """scipy's least_squares of the residuals F gives for many guesses at once (F: (k, n) -> (k, terms)), with their
    Jacobian by forward differences as scipy works them out (2-point: its steps, and their turning back at bounds),
    in one call of F for all the steps rather than one each."""
    import numpy as np
    from scipy.optimize import least_squares
    step = np.finfo(float).eps ** .5
    lb, ub = np.broadcast_to(np.asarray(lb, float), np.shape(x0)), np.broadcast_to(np.asarray(ub, float), np.shape(x0))

    def jac(x):
        h = step * np.where(x >= 0, 1.0, -1.0) * np.maximum(1.0, np.abs(x))
        lower, upper = x - lb, ub - x
        fits = np.abs(h) <= np.maximum(lower, upper)
        h = np.where(((x + h < lb) | (x + h > ub)) & fits, -h, h)
        h = np.where(~fits, np.where(upper >= lower, upper, -lower), h)
        X = x + np.diag(h)
        f = F(np.vstack([x[None], X]))
        return ((f[1:] - f[0]) / (np.diag(X) - x)[:, None]).T
    return least_squares(lambda x: F(x[None])[0], x0, jac=jac, bounds=(lb, ub), **kw)


class _Fit:
    """One frame's least squares in solve(): its residuals for many guesses at once (each row of X, a guess: the
    depths along the seen joints' rays, then the unseen joints' points), and their Jacobian by forward differences
    as scipy works them out (2-point, its steps and their turning back at bounds), in one call of those for all the
    steps rather than one each."""

    def __init__(self, rock, O, d, obs, free, B, m, k, contact, near_m, prior, fwd, arm, feet_up, behind, w_t, prev):
        import numpy as np
        self.rock, self.O, self.m, self.near_m, self.fwd, self.feet_up, self.w_t = rock, O, m, near_m, fwd, feet_up, w_t
        self.obs, self.free = np.array(obs, int), np.array(free, int)
        self.D = np.array([d[i] for i in obs]).reshape(len(obs), 3)
        self.BA, self.BB = np.array([a for a, b in B], int), np.array([b for a, b in B], int)
        self.BL = np.array(list(B.values()), float)
        self.hand = [i for l, i in _HANDS.items() if contact[l]]
        self.foot = [list(pts[:3]) for l, pts in _FEET.items() if contact[l]]
        self.radii = np.array([RADIUS[p] for p in LIMB_OF.values() for _ in range(9)] + [.012] * 12 + [RADIUS["torso"] * .8] * 9
                              + [RADIUS["head"]] + [.05] * 8 + [.01] * 10)
        self.LA, self.LB, self.LT = np.array(_LIMB_A), np.array(_LIMB_B), np.array(np.linspace(.08, .92, 9).tolist() * len(LIMB_OF))
        self.TA, self.TB = np.array([a for a, b, t in _TORSO]), np.array([b for a, b, t in _TORSO])
        self.TT = np.array([t for a, b, t in _TORSO])
        self.FT = np.linspace(0, 1, 6)
        # SAM's depths for all but the hands and feet on holds, which the rock places: SAM's pulled them off it
        held = {i for l, i in _HANDS.items() if contact[l]} | {i for l, pts in _FEET.items() if contact[l] for i in pts}
        self.prior_i = [i for i in JOINTS if prior and str(i) in prior and i not in held]
        self.prior_v = np.array([prior[str(i)][2] * k for i in self.prior_i]) if prior else np.zeros(0)
        self.prior_f = [(toe, heel) for toe, heel in ((20, 24), (21, 25)) if prior and str(toe) in prior and str(heel) in prior]
        self.prior_fv = np.array([(prior[str(t)][2] - prior[str(h)][2]) * k for t, h in self.prior_f]) if prior else np.zeros(0)
        self.AA, self.AB = np.array([a for ((a, b), _), _ in APART]), np.array([b for ((a, b), _), _ in APART])
        self.AC, self.AE = np.array([c for _, ((c, e), _) in APART]), np.array([e for _, ((c, e), _) in APART])
        self.AR = np.array([SQUASH * (RADIUS[pa] + RADIUS[pc]) for (_, pa), (_, pc) in APART])
        self.behind = [(i, list(js)) for i, js in behind.items()]
        self.prev = np.array([prev.get(i, np.zeros(3)) for i in range(26)]) if prev is not None else None
        self.arm = None
        if arm:     # _inside()'s parts that are SAM's alone: its upper arm's way, and the elbow's inside square to it
            self.arm = {}
            for sd, a in arm.items():
                su = _unit(a[1] - a[0])
                dd = a[4] - a[3]
                self.arm[sd] = (su, dd - (dd @ su) * su)

    def points(self, X):
        """Each guess's joints, (len(X), 26, 3) by Halpe26's numbers (the eyes and ears zero)."""
        import numpy as np
        P = np.zeros((len(X), 26, 3))
        no = len(self.obs)
        P[:, self.obs] = self.O + self.D * X[:, :no, None]
        if len(self.free):
            P[:, self.free] = X[:, no:].reshape(len(X), len(self.free), 3)
        return P

    def inside(self, P, sd, sh, el):
        """_inside() for each guess."""
        import numpy as np
        su, d0 = self.arm[sd]
        u = _units(P[:, el] - P[:, sh])
        w, c = np.cross(su, u), u @ su
        wd = np.cross(w, d0)
        with np.errstate(divide="ignore", invalid="ignore"):
            turned = d0 + wd + np.cross(w, wd) / (1 + c)[:, None]
        turned = np.where((c < -.999)[:, None], -d0, turned)
        return _units(turned - _dots(turned, u)[:, None] * u)

    def posture(self, P):
        """solve()'s posture terms for each guess, (len(P), 20): soft limits a body keeps to, each a penalty past its
        limit (always a term: least squares wants as many each time): the spine's twist, the head's tilt and facing;
        hips not folded shut, a thigh not far behind the body, the knee facing no further than about 110 deg from
        forward; knees bent forwards; a foot's line within 70 deg of its knee's facing, never behind the body, between
        toes up and pointed; no elbow behind the back nor bent backwards; and unless the feet are above the hips, the
        head above the hips."""
        import numpy as np
        m, mx = self.m, np.maximum
        L = _units(P[:, 11] - P[:, 12])
        sp = P[:, 18] - P[:, 19]
        U = _units(sp - _dots(sp, L)[:, None] * L)
        F = _units(np.cross(L, U))
        sw = P[:, 5] - P[:, 6]
        Ls = sw - _dots(sw, U)[:, None] * U
        Fs = _units(np.cross(_units(Ls), U))
        out = [3 * mx(0.0, _degs(Ls, L - _dots(L, U)[:, None] * U) - SPINE_TWIST) / SPINE_TWIST]
        for hip, knee, ankle, heel, toe, small in ((11, 13, 15, 24, 20, 22), (12, 14, 16, 25, 21, 23)):
            th, sh = P[:, knee] - P[:, hip], P[:, ankle] - P[:, knee]
            out.append(3 * mx(0.0, 35 - _degs(U, th)) / 35)
            out.append(3 * mx(0.0, -_dots(_units(th), F) - .57))
            line = P[:, ankle] - P[:, hip]
            mid = P[:, hip] + (_dots(th, line) / mx(_dots(line, line), 1e-9))[:, None] * line
            kf = P[:, knee] - mid
            bent = np.linalg.norm(kf, axis=-1) > .03 * m
            out.append(np.where(bent, 3 * mx(0.0, -_dots(_units(kf), F) - .35), 3 * mx(0.0, -_dots(kf, F) / m - .03)))
            foot = (.65 * P[:, toe] + .35 * P[:, small]) - P[:, heel]
            ush = _units(sh)
            across = foot - _dots(foot, ush)[:, None] * ush
            out.append(np.where(bent, 3 * mx(0.0, _degs(across, kf) - 70) / 70, 0.0))
            out.append(4 * mx(0.0, -_dots(_units(foot), F) - .3))
            flex = _degs(-sh, foot)
            out.append(3 * (mx(0.0, 55 - flex) + mx(0.0, flex - 155)) / 55)
        for sh_, el in ((5, 7), (6, 8)):
            out.append(3 * mx(0.0, -_dots(_units(P[:, el] - P[:, sh_]), Fs) - .57))
        for sd, (sh_, el, wr) in (("l", (5, 7, 9)), ("r", (6, 8, 10))):
            out.append(6 * mx(0.0, -_dots(_units(P[:, wr] - P[:, el]), self.inside(P, sd, sh_, el)) - ELBOW_BACK)
                       if self.arm else np.zeros(len(P)))
        out.append(2 * mx(0.0, _degs(U, P[:, 17] - P[:, 18]) - 70) / 70)
        fc = P[:, 0] - P[:, 18]
        face = fc - _dots(fc, U)[:, None] * U
        out.append(np.where(np.linalg.norm(face, axis=-1) > .02 * m, 2 * mx(0.0, _degs(face, Fs) - 100) / 100, 0.0))
        out.append(2 * mx(0.0, (P[:, 19, 1] - P[:, 18, 1]) / m) if not self.feet_up else np.zeros(len(P)))
        return np.stack(out, axis=1)

    def gaps(self, P):
        """How far each pair of APART's limbs is, (len(P), len(APART))."""
        return seg_gaps(P[:, self.AA], P[:, self.AB], P[:, self.AC], P[:, self.AE])

    def residuals(self, X):
        """solve()'s residuals of each guess, (len(X), terms)."""
        import numpy as np
        m, mx, n = self.m, np.maximum, len(X)
        P = self.points(X)
        r = [BONE_W * (np.linalg.norm(P[:, self.BA] - P[:, self.BB], axis=-1) - self.BL) / m]
        tip = .65 * P[:, [20, 21]] + .35 * P[:, [22, 23]]
        heel = P[:, [24, 25]]
        samples = np.concatenate([
            P[:, self.LA] + self.LT[:, None] * (P[:, self.LB] - P[:, self.LA]),      # along each limb
            (heel[:, :, None] + self.FT[:, None] * (tip - heel)[:, :, None]).reshape(n, 12, 3),     # the shoes
            P[:, self.TA] + self.TT[:, None] * (P[:, self.TB] - P[:, self.TA]),      # the torso
            (P[:, 17] * .5 + P[:, 18] * .5)[:, None], P[:, _JOINTS_BIG], P[:, _JOINTS_SMALL]], axis=1)
        feet = [P[:, pts] for pts in self.foot]
        ask = np.concatenate([P[:, self.hand], *feet, samples, P[:, [11, 12, 18, 19]]], axis=1)
        sd = self.rock.sdf(ask.reshape(-1, 3)).reshape(n, -1)
        nh, nf, ns = len(self.hand), 3 * len(self.foot), len(samples[0])
        r.append(HOLD_W * (sd[:, :nh] / m - .04))     # on a hold: the wrist a palm off the rock's nearest surface
        if nf:      # a shoe's heel or toes a sole off it
            r.append(HOLD_W * (sd[:, nh:nh + nf].reshape(n, -1, 3).min(axis=2) / m - SOLE_M))
        r.append(10 * mx(0, self.radii * m - sd[:, nh + nf:nh + nf + ns]) / m)      # nothing inside the rock
        r.append(2 * mx(0, sd[:, nh + nf + ns:] / m - self.near_m))
        r.append(self.posture(P))
        if self.prior_i:      # SAM's depths: how much nearer or further than the hips each joint is, along the camera's axis
            r.append(PRIOR_W * (_dots(P[:, self.prior_i] - P[:, 19:20], self.fwd) / m - self.prior_v))
        if self.prior_f:
            r.append(FOOT_W * (_dots(P[:, [t for t, h in self.prior_f]] - P[:, [h for t, h in self.prior_f]], self.fwd) / m - self.prior_fv))
        r.append(20 * mx(0.0, self.AR * m - self.gaps(P)) / m)
        for i, js in self.behind:
            near = np.min(np.linalg.norm(P[:, js] - self.O, axis=-1), axis=1)
            r.append((3 * mx(0.0, near + .05 * m - np.linalg.norm(P[:, i] - self.O, axis=-1)) / m)[:, None])
        if self.w_t:
            r.append((self.w_t * (P[:, JOINTS] - self.prev[JOINTS]) / m).reshape(n, -1))
        return np.concatenate([z.reshape(n, -1) for z in r], axis=1)

    def solve(self, x0, lb, ub):
        return _least_squares(self.residuals, x0, lb, ub, x_scale=self.m, max_nfev=200)

    def bent(self, x):
        """How far past a body's limits the guess x is: its posture's terms squared, and its limbs through each other."""
        import numpy as np
        P = self.points(x[None])
        return float(np.sum(np.square(self.posture(P)))) + float(np.sum(np.maximum(0.0, self.AR * self.m - self.gaps(P)[0]) / self.m))


def solve(rock: Rock, cams: dict, frames: list[dict], vcams: dict, sams: dict, contacts: dict, mpu: float,
          stature: tuple[float, float], log=print, sizing: list[dict] | None = None, size: float | None = None,
          had: dict | None = None) -> dict:
    """The body's joints in the mesh's frame, frame by frame (each keypoint's depth along its ray, see the module).

    Args:
        cams: cameras.json's, by name; frames: beta_poses.json's frames of the go; vcams: each frame's own camera
            (video_camera()), by str(round(t, 2)); sams: Sam.frame()'s, the same way.
        contacts: each limb's (lh, rh, lf, rf) times on holds, [(t0, t1)].
        stature: the climber's height and wingspan, cm.
        sizing: the frames to measure the climber's size in the video from (all the video's), if not the go's.
        size: the climber's size in the video against the stature's, where known better than from those (the mesh's
            scale step's measure of them: go_size()).
        had: what this gave of the same frames with other contacts (and this size): a frame with the same limbs on
            holds as then is kept as it was, not fitted again. The others are fitted as any frame is, from the frame
            before: from where they were then came out no better (Dec 7, 2026, 78 frames: as many in balance, found
            feet further from the rock, and a few not moved at all).

    Returns:
        {size: the climber's size in the video against the stature's, frames: [{t, X: {joint: [x, y, z]}, contact,
        dropped}]}, X None where too little was seen; raw: the frames before steadied(), for had.
    """
    from types import SimpleNamespace
    import numpy as np
    import beta
    h_cm, span_cm = stature
    m = 1 / mpu      # a metre, in mesh units
    B = {k: L * m for k, L in bones(h_cm, span_cm).items()}
    on = lambda l, t: any(a - .3 <= t <= b + .3 for a, b, *_ in contacts.get(l, ()))  # noqa: E731
    views, seen_rays = {}, {}

    def rays(f):
        """Each seen joint's ray from the frame's camera, and how far along it the rock is; with the camera's origin
        and turn. Kept for the frame (sizing and the solve both ask), without the view, which is big."""
        key = (f["t"], f.get("ref"))
        if key not in seen_rays:
            got = rays_of(f)
            seen_rays[key] = (SimpleNamespace(origin=got[0].origin, R=got[0].R), *got[1:]) if got else None
        return seen_rays[key]

    def rays_of(f):
        own = vcams.get(str(round(f["t"], 2)))
        if own:     # from the frame's own camera: no homography, which moves what's off the rock's plane
            cam, Hm, k = own, np.eye(3), f"t{f['t']}"
        else:
            ref, H = f.get("ref"), f.get("H")
            if ref not in cams or not H:
                return None
            cam, Hm, k = cams[ref], np.asarray(H, float).reshape(3, 3), ref
        size = (cam["lens"]["width"], cam["lens"]["height"])
        if k not in views:
            if own:
                views.clear()
            views[k] = rock.mesh.view(cam, size)
        view = views[k]
        kp, sc = np.asarray(f["kp"], float), np.asarray(f["sc"], float)
        d, s = {}, {}
        for i in JOINTS:
            if sc[i] < HIDDEN_MIN:
                continue
            q = Hm @ np.array([kp[i][0], kp[i][1], 1.0])
            uv = q[:2] / q[2]
            x, y = beta.normalized(cam, size, uv)
            di = view.R.T @ np.array([x, y, 1.0])
            d[i] = di / np.linalg.norm(di)
            X, _ = view.hit(uv)
            s[i] = float(np.linalg.norm(X - view.origin)) if X is not None else None
        return view, d, s

    # the climber's size in the video: each long bone with both ends on the rock behind them, while a hand or foot is on
    # a hold, against the bone's usual length
    ratios = []
    for f in () if size else sizing or frames:
        if not any(on(l, f["t"]) for l in contacts):
            continue
        got = rays(f)
        if not got:
            continue
        _, d, s = got
        conf = np.asarray(f["sc"]) >= KP_MIN
        for (a, b) in LIMB_OF:
            if conf[a] and conf[b] and a in d and b in d and s[a] and s[b] and abs(s[a] - s[b]) < .25 * m:
                ratios.append(np.linalg.norm(d[a] * s[a] - d[b] * s[b]) / B[(a, b)])
    k = size if size else float(np.median(ratios)) if len(ratios) >= 10 else 1.0
    k = float(np.clip(k, SIZE_MIN, SIZE_MAX))
    B = {kk: L * k for kk, L in B.items()}
    CHAIN = {13: (11, 15), 14: (12, 16), 15: (13, 20, 22, 24), 16: (14, 21, 23, 25), 7: (5, 9), 8: (6, 10), 9: (7,), 10: (8,),
             20: (15, 22, 24), 21: (16, 23, 25), 22: (15, 20, 24), 23: (16, 21, 25), 24: (15, 20, 22), 25: (16, 21, 23)}
    FOOT = {15, 16, 20, 21, 22, 23, 24, 25}      # feet overlap each other (crossed, or both hooked): not each other's cover
    ROOT = {13: 11, 15: 11, 20: 11, 22: 11, 24: 11, 14: 12, 16: 12, 21: 12, 23: 12, 25: 12, 7: 5, 9: 5, 8: 6, 10: 6}
    feet = _FEET
    prev, prev_t, result = None, None, []
    before = {fr["t"]: fr for fr in (had or {}).get("raw") or [] if fr.get("X") is not None}
    for f in frames:
        contact = {l: on(l, f["t"]) for l in ("lh", "rh", "lf", "rf")}
        old = before.get(f["t"])
        if old is not None and old["contact"] == [l for l in contact if contact[l]]:
            result.append(old)
            prev, prev_t = old["X"], f["t"]
            continue
        got = rays(f) if f.get("ref") in cams and f.get("H") else None
        if not got:
            result.append({"t": f["t"], "X": None})
            continue
        view, d, s = got
        O = view.origin
        # a foot on a hold whose toes or heel the tracker is unsure of, and whose ray passes nowhere near the rock (near the
        # foot's other points' depths: further on it may meet another face behind): that point is left free
        around = float(np.median([s[i] for i in d if s[i]] or [10 * m]))
        dropped = []
        for l, pts in feet.items():
            if on(l, f["t"]):
                for i in pts[:3]:
                    if i in d and f["sc"][i] < HIDDEN_BELOW:
                        foot_at = float(np.median([s[j] for j in pts if j != i and j in d and s[j]] or [around]))
                        along = O + np.linspace(foot_at - .4 * m, foot_at + .4 * m, 80)[:, None] * d[i]
                        if np.linalg.norm(along - rock.V[rock.nearest(along)], axis=1).min() > FOOT_MISS * m:
                            del d[i]
                            dropped.append(i)
        sc_f, kp_f = np.asarray(f["sc"], float), np.asarray(f["kp"], float)
        seen = {i for i in d if sc_f[i] >= KP_MIN}
        if len(seen) < 8:
            result.append({"t": f["t"], "X": None})
            continue
        hidden = [i for i in d if sc_f[i] < HIDDEN_BELOW]
        body = np.linalg.norm(kp_f[[5, 6]].mean(0) - kp_f[[11, 12]].mean(0)) if min(sc_f[[5, 6, 11, 12]]) >= KP_MIN else 100.0
        # what hides each: the confidently seen joints near it in the frame (not its own limb's), which it is behind
        behind = {i: [j for j in seen if sc_f[j] >= HIDDEN_BELOW and j not in CHAIN.get(i, ()) and not (i in FOOT and j in FOOT)
                      and np.linalg.norm(kp_f[j] - kp_f[i]) < .6 * body] for i in hidden}
        behind = {i: js or ([ROOT[i]] if ROOT.get(i) in seen else []) for i, js in behind.items()}
        behind = {i: js for i, js in behind.items() if js}
        free = [i for i in JOINTS if i not in d]
        obs = [i for i in JOINTS if i in d]
        hits = [s[i] for i in obs if s[i]]
        far = float(np.median(hits)) if hits else 10 * m
        lo = np.full(len(obs), .3 * m)
        hi = np.array([(s[i] - .01 * m) if s[i] else far + 1 * m for i in obs])     # no further than the rock behind
        hi = np.maximum(hi, lo + .01 * m)    # (the rock nearer than lo along a ray: a camera at it; least squares wants lo < hi)
        t_init = np.array([(prev[i] - O) @ d[i] for i in obs]) if prev is not None else np.array([(s[i] or far) - .25 * m for i in obs])
        t_init = np.clip(t_init, lo + 1e-6, hi - 1e-6)
        P0 = {i: (prev[i] if prev is not None else None) for i in free}
        for i in free:
            if P0[i] is None:
                nb = [O + d[j] * t_init[obs.index(j)] for (a, b) in B for j in ((b,) if a == i else (a,) if b == i else ()) if j in seen]
                P0[i] = np.mean(nb, axis=0) if nb else O + np.mean([d[j] for j in obs], axis=0) * far * .9
        x0 = np.concatenate([t_init, *[P0[i] for i in free]])
        gap = 0 if prev_t is None else f["t"] - prev_t
        w_t = .4 if 0 < gap <= 1.5 else 0.0
        guess = {i: O + d[i] * t_init[obs.index(i)] for i in obs}
        ends = [guess.get(i) if i in guess else P0.get(i) for l, i in (("lh", 9), ("rh", 10), ("lf", 15), ("rf", 16)) if contact[l]]
        on_top = any(rock.normal(p)[1] > .7 for p in ends if p is not None)     # mantling: over the top, not near the face
        near_m = 1.1 if on_top else NEAR
        sam = sams.get(str(round(f["t"], 2))) or {}
        prior = sam.get("prior")
        fwd = view.R.T @ np.array([0.0, 0.0, 1.0])
        arm = sam.get("arm") if sam.get("gap", 1) <= SAM_AGREE else None
        arm = {sd: [np.asarray(q) @ view.R for q in pts] for sd, pts in arm.items()} if arm else None
        feet_up = prev is not None and (prev[15][1] + prev[16][1]) / 2 > prev[19][1]

        def points(x):
            P = {i: O + d[i] * x[n] for n, i in enumerate(obs)}
            for n, i in enumerate(free):
                P[i] = x[len(obs) + 3 * n: len(obs) + 3 * n + 3]
            return P

        fit = _Fit(rock, O, d, obs, free, B, m, k, contact, near_m, prior, fwd, arm, feet_up, behind, w_t, prev)
        lb = np.concatenate([lo, np.full(3 * len(free), -np.inf)])
        ub = np.concatenate([hi, np.full(3 * len(free), np.inf)])
        sol = fit.solve(x0, lb, ub)
        bent = fit.bent(sol.x)
        if bent > .02 or prev is None:
            # past a body's limits from the frame before: also from flat (the hips' depth), with the upper body further off
            # (over a top), from SAM's body, and with each forearm bent backwards mirrored in depth about its elbow
            hip_t = float(np.median([t_init[obs.index(i)] for i in (11, 12, 19) if i in obs] or [np.median(t_init)]))
            upper = {0, 5, 6, 7, 8, 9, 10, 17, 18}
            starts = [np.array([hip_t + (lift if i in upper else 0) for i in obs]) for lift in (0.0, .35 * m)]
            if prior:
                starts.append(np.array([hip_t + prior[str(i)][2] * k * m / max(d[i] @ fwd, .3) if str(i) in prior else hip_t for i in obs]))
            # each start on its own, at once (threads: the work is numpy's and the k-d tree's, which let go of the GIL)
            for other in _pool().map(lambda t2: fit.solve(np.concatenate([np.clip(t2, lo + 1e-6, hi - 1e-6), x0[len(obs):]]), lb, ub), starts):
                if other.cost < sol.cost:
                    sol = other
            Ps, flip = points(sol.x), sol.x[:len(obs)].copy()
            for sd, (sh_, el, wr) in (("l", (5, 7, 9)), ("r", (6, 8, 10))):
                if arm and el in obs and wr in obs and -(_unit(Ps[wr] - Ps[el]) @ _inside(Ps[sh_], Ps[el], arm[sd])) > ELBOW_BACK:
                    flip[obs.index(wr)] = 2 * flip[obs.index(el)] - flip[obs.index(wr)]
            if not np.array_equal(flip, sol.x[:len(obs)]):
                other = fit.solve(np.concatenate([np.clip(flip, lo + 1e-6, hi - 1e-6), sol.x[len(obs):]]), lb, ub)
                if other.cost < sol.cost:
                    sol = other
        P = points(sol.x)
        result.append({"t": f["t"], "X": {i: P[i] for i in JOINTS}, "contact": [l for l in contact if contact[l]], "view_R": view.R,
                       "cost": round(float(sol.cost), 3), "dropped": dropped})
        prev, prev_t = P, f["t"]
    return {"size": k, "frames": steadied(result, m), "raw": result}


JUMP_M = .6         # metres the hips move from one frame to the next, both ways, where the frames either side agree: a wrong fit
SQUEEZED = .4       # shoulders closer than this share of the go's usual: a body collapsed to a speck (both made from their neighbours)
NEIGHBOUR_S = 1.5   # seconds to a frame's neighbours, at most, for them to stand for it


def steadied(frames: list[dict], m: float) -> list[dict]:
    """solve()'s frames with those that came out wrong made again from the frames either side (halfway between them, at
    its time), or left out (X None) where there's no frame each side to make it from: a body whose shoulders are
    squeezed together (SQUEEZED), or whose hips jump JUMP_M away and back while the frames either side agree (Johnny
    can't lead, Dec 6, 2026: a body 3-4 m inside the rock for one frame; 53 of 281 steps of a go over 0.6 m). Marked
    mended. m: a metre, in mesh units."""
    import numpy as np
    fit = [i for i, f in enumerate(frames) if f.get("X")]
    if len(fit) < 3:
        return frames
    X = {i: frames[i]["X"] for i in fit}
    hips = {i: (np.asarray(X[i][11]) + np.asarray(X[i][12])) / 2 for i in fit}
    width = {i: float(np.linalg.norm(np.asarray(X[i][5]) - np.asarray(X[i][6]))) for i in fit}
    usual = float(np.median(list(width.values())))
    bad = set()
    for n, i in enumerate(fit):
        if width[i] < SQUEEZED * usual:
            bad.add(i)
            continue
        if 0 < n < len(fit) - 1:
            a, b = fit[n - 1], fit[n + 1]
            near = frames[i]["t"] - frames[a]["t"] <= NEIGHBOUR_S and frames[b]["t"] - frames[i]["t"] <= NEIGHBOUR_S
            if near and min(np.linalg.norm(hips[i] - hips[a]), np.linalg.norm(hips[i] - hips[b])) > JUMP_M * m \
                    and np.linalg.norm(hips[a] - hips[b]) <= JUMP_M * m:
                bad.add(i)
    out = list(frames)
    good = [i for i in fit if i not in bad]
    for i in bad:
        a = max((j for j in good if j < i), default=None)
        b = min((j for j in good if j > i), default=None)
        if a is None or b is None or frames[b]["t"] - frames[a]["t"] > 2 * NEIGHBOUR_S:
            out[i] = {**frames[i], "X": None, "mended": True}
            continue
        w = (frames[i]["t"] - frames[a]["t"]) / max(frames[b]["t"] - frames[a]["t"], 1e-9)
        out[i] = {**frames[i], "X": {j: (1 - w) * np.asarray(X[a][j]) + w * np.asarray(X[b][j]) for j in X[a]}, "mended": True}
    return out


# ---------------------------------------------------------------------------------------------- hands and feet
def wrist_past(flex, side, turn, right: bool) -> dict:
    """How far past each of a wrist's limits (WRIST), degrees (0 within); the turn's sign made the same for both hands,
    as SAM 3D Body's own arms have it (its left hands turn about +80, its right about -80)."""
    if turn is not None and right:
        turn = -turn
    return {k: 0.0 if v is None else max(0.0, WRIST[k][0] - v, v - WRIST[k][1]) for k, v in (("flex", flex), ("side", side), ("turn", turn))}


def _hand_pose(F, x):
    """The hand F turned about its wrist by x[:3] (a rotation vector) and each finger curled at its knuckle by x[3 + k]
    (radians, + toward the palm)."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    W = F[20]
    palm = _unit(np.cross(F[FINGERS[0][3]] - W, F[FINGERS[3][3]] - W))
    palm = palm * (np.sign(np.mean([(F[f[0]] - F[f[3]]) @ palm for f in FINGERS])) or 1)
    G = F.copy()
    for n, f in enumerate(FINGERS):
        base = F[f[3]]
        R = Rotation.from_rotvec(_unit(np.cross(F[f[2]] - base, palm)) * x[3 + n]).as_matrix()
        for j in f[:3]:
            G[j] = base + R @ (F[j] - base)
    return W + (G - W) @ Rotation.from_rotvec(x[:3]).as_matrix().T


def _palm_normals(F):
    """Out of the palm of each hand F[k]: square to the knuckles' line and the hand's, on the side the fingers curl
    toward."""
    import numpy as np
    W = F[:, 20]
    n = _units(np.cross(F[:, 7] - W, F[:, 19] - W))
    curl = np.mean([_dots(F[:, t] - F[:, k], n) for t, k in ((4, 7), (8, 11), (12, 15), (16, 19))], axis=0)
    return np.where((curl >= 0)[:, None], n, -n)


def _wrists_past(F, elbow, shoulder, right: bool):
    """wrist_past() of each hand F[k] on one arm (elbow, shoulder), (k, 3): of its flex (+ toward the palm), side (in
    the palm's plane) and turn (the palm about the forearm from the elbow's inside, + the way the forearm pronates; none
    for a straight arm) at its wrist F[k, 20], degrees."""
    import numpy as np
    W = F[:, 20]
    a = _units(W - elbow)
    pn = _palm_normals(F)
    pn = _units(pn - _dots(pn, a)[:, None] * a)
    lat = np.cross(a, pn)
    h = _units(F[:, 15] - W)
    flex = np.degrees(np.arctan2(_dots(h, pn), _dots(h, a)))
    side = np.degrees(np.arctan2(_dots(h, lat), _dots(h, a)))
    up = shoulder - elbow
    up = up - _dots(up, a)[:, None] * a
    fo = _units(up)
    turn = np.degrees(np.arctan2(_dots(np.cross(fo, pn), a), _dots(fo, pn)))
    turn = -turn if right else turn
    bent = np.degrees(np.arccos(np.clip(_dots(_unit(elbow - shoulder), a), -1, 1))) > 20     # else no turn to tell
    past = lambda v, k: np.maximum(0.0, np.maximum(WRIST[k][0] - v, v - WRIST[k][1]))  # noqa: E731
    return np.stack([past(flex, "flex"), past(side, "side"), np.where(bent, past(turn, "turn"), 0.0)], axis=1)


def _hand_poses(F, X):
    """_hand_pose() of the hand F for each x of X, (len(X), 21, 3)."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    W = F[20]
    palm = _unit(np.cross(F[FINGERS[0][3]] - W, F[FINGERS[3][3]] - W))
    palm = palm * (np.sign(np.mean([(F[f[0]] - F[f[3]]) @ palm for f in FINGERS])) or 1)
    G = np.repeat(F[None], len(X), axis=0)
    for n, f in enumerate(FINGERS):
        base = F[f[3]]
        R = Rotation.from_rotvec(_unit(np.cross(F[f[2]] - base, palm))[None] * X[:, 3 + n, None]).as_matrix()
        G[:, list(f[:3])] = base + np.einsum("kij,pj->kpi", R, F[list(f[:3])] - base)
    return W + np.einsum("kpj,kij->kpi", G - W, Rotation.from_rotvec(X[:, :3]).as_matrix())


def hands(rock: Rock, fr: dict, sam: dict | None, cam_R, m: float, size: float, fits: dict | None = None) -> dict:
    """Each hand's 21 points in the mesh's frame: SAM's hand as the camera saw it (turned as SAM had it in the frame),
    moved onto the solved wrist; then, for a hand on a hold, turned about the wrist and its fingers curled so that the
    four fingertips touch the rock with nothing inside it, within the wrist's limits, and its picture stays near SAM's
    (HAND_SEEN_W). {} without SAM's hands there.

    Until Dec 7, 2026 SAM's hand was carried by the turn taking SAM's forearm onto the solved one, and fitted to the
    rock freely: of 57 hands 80 px long or more whose points RTMPose's hand model was sure of, the shown hand's points
    agreed with its (within a fifth of the hand's length, wrist on wrist) in 16%, SAM's own in 88%, this way in 63%
    (fingertips a median 1.1 cm off the rock, 0.4 before).

    cam_R: the frame's camera's turn (world to camera), what SAM's points are turned back by.
    fits: filled with how far each hand on a hold was moved to touch the rock (hand_fit()), how much SAM's hand
    disagreed with the rock there."""
    import numpy as np
    if not sam or not sam.get("hands"):
        return {}
    X = fr["X"]
    look = np.asarray(cam_R)[2]
    out = {}
    for hand, (s, e, w) in (("lh", (5, 7, 9)), ("rh", (6, 8, 10))):
        F = np.asarray(sam["hands"][hand]) @ cam_R
        G = np.array([X[w] + (p - F[-1]) * m * size for p in F])
        if hand in fr["contact"]:
            tips = [f[0] for f in FINGERS]
            L = max(1.6 * float(np.linalg.norm(G[20] - G[[3, 7, 11, 15]].mean(0))), 1e-6)

            def residuals(x, G=G, hand=hand, sh=X[s], el=X[e], L=L):
                H = _hand_poses(G, x)
                sd = rock.sdf(np.concatenate([H[:, tips], H[:, :20]], axis=1).reshape(-1, 3)).reshape(len(x), -1)
                d = H - G
                seen = (d - (d @ look)[..., None] * look) / L     # moved across the picture, in hand lengths
                return np.concatenate([8 * (sd[:, :len(tips)] / m - TIP_R), 20 * np.maximum(0, BONE_R - sd[:, len(tips):] / m),
                                       TURN_W * x[:, :3], CURL_W * x[:, 3:], WRIST_W * _wrists_past(H, el, sh, hand == "rh"),
                                       HAND_SEEN_W * seen.reshape(len(x), -1)], axis=1)
            best = None
            for start in ([0.0] * 7, [0, 0, 0, .6, .6, .6, .6]):
                sol = _least_squares(residuals, np.asarray(start, float), [-np.pi] * 3 + [-.5] * 4, [np.pi] * 3 + [2.2] * 4)
                if best is None or sol.cost < best.cost:
                    best = sol
            before = G
            G = _hand_pose(G, best.x)
            if fits is not None:
                fits[hand] = hand_fit(rock, before, G, best.x, m, X[e], X[s], hand == "rh")
        out[hand] = G
    return out


def hand_fit(rock: Rock, before, after, x, m: float, elbow, shoulder, right: bool) -> dict:
    """How far hands() moved a hand on a hold from SAM's to touch the rock: turn (degrees about the wrist), curl (the
    most any finger's was changed, degrees), tips (cm: the median of its four fingertips' distances from the rock before,
    + outside, - inside; after, the same once fitted) and past (degrees past the wrist's limits, all three added, after).
    Big ones mean SAM's hand and the rock didn't agree."""
    import numpy as np
    tips = [f[0] for f in FINGERS]
    d0 = rock.sdf(np.asarray(before)[tips]) / m - TIP_R
    d1 = rock.sdf(np.asarray(after)[tips]) / m - TIP_R
    past = _wrists_past(np.asarray(after)[None], elbow, shoulder, right)[0]
    return {"turn": round(float(np.degrees(np.linalg.norm(x[:3]))), 1), "curl": round(float(np.degrees(np.abs(x[3:]).max())), 1),
            "tips": round(float(np.median(d0)) * 100, 1), "after": round(float(np.median(d1)) * 100, 1),
            "past": round(float(past.sum()), 1)}


def feet(rock: Rock, X: dict, contact: list[str], m: float) -> dict:
    """What each foot on a hold is doing: "toe hook" (toes on the rock, the top of the foot facing it), "heel hook" (the
    heel on, the toes clear, the ankle above the knee), "heel" (the same, the ankle below the knee), "toe" (the toes
    on, the heel clear) or "flat"; "?" where none fits. Both feet toe hooking: "both" is "bat hang" with no hand on,
    else "double toe hook"."""
    out = {}
    for l, (heel, toe, small, ankle, knee) in {"lf": (24, 20, 22, 15, 13), "rf": (25, 21, 23, 16, 14)}.items():
        if l not in contact:
            continue
        h = float(rock.sdf(X[heel])[0]) / m
        t = float(min(rock.sdf(X[toe])[0], rock.sdf(X[small])[0])) / m
        axis = _unit((X[toe] + X[small]) / 2 - X[heel])
        top = X[ankle] - X[heel]
        top = _unit(top - (top @ axis) * axis)
        if t < FOOT_ON and top @ rock.normal((X[toe] + X[small]) / 2) < HOOK_FACING:
            out[l] = "toe hook"
        elif h < FOOT_ON and t > h + FOOT_CLEAR:
            out[l] = "heel hook" if X[ankle][1] > X[knee][1] else "heel"
        elif t < FOOT_ON and h > t + FOOT_CLEAR:
            out[l] = "toe"
        elif max(h, t) < FOOT_ON:
            out[l] = "flat"
        else:
            out[l] = "?"
    if out.get("lf") == out.get("rf") == "toe hook":
        out["both"] = "bat hang" if not ({"lh", "rh"} & set(contact)) else "double toe hook"
    return out


TOUCH_M = .015          # a fingertip's pad, a thumb's or a shoe's sole (SOLE_M under its point) this near the rock touches it
GRIPS = 2               # how grips() tells touching, kept with a go ("gripped"): 1, or none kept, had no sole under a shoe's
                        # points, which the solve puts right at that limit: 28% of feet's contacts touched in no frame
PINCH_FACING = -.3      # a thumb on the rock whose surface faces the fingers' surfaces this much (cosine, or less) pinches
PINCH_SHARE = .4        # of a grip's frames with fingers on, this many pinching: it's a pinch
HAND_PX_SURE = 40       # a hand this many pixels long in the frame or more: SAM's thumb is seen, not its guess


def grips(rock: Rock, frames: list[dict], contacts: dict, poses: dict, mpu: float) -> list[dict]:
    """How each hold was held in a go, from its body's frames (finish()'s, with hands and feet): each contact of
    contacts_of() that has frames, {limb, hold (beta's id), t0, t1, frames, at: where on the rock it was held (the
    median over its frames of the middle of the fingertips that touch the rock, midway to the thumb in a frame where it
    pinches, or of the shoe's points that do), touched: how
    many of its frames had any touching}; a hand's also thumb ("pinch": the thumb on the rock facing the fingers across
    it, in PINCH_SHARE of the frames or more; "no"; "unknown": its hand under HAND_PX_SURE pixels long in the video,
    where SAM's thumb is its guess), px (that length) and turn (the median of its frames' hand_fit() turns, degrees:
    how far SAM's hand was from fitting the rock); a foot's also how (feet()'s commonest for it). poses: beta's
    frames by t, for how big a hand is in them (times a frame's big: its hands seen in a full-size clip that much bigger)."""
    import numpy as np
    m, out = 1 / mpu, []
    tips, thumb = [f[0] for f in FINGERS], 0
    for limb, spans in contacts.items():
        for a, b, *rest in spans:
            p, hid = (rest + [None, None])[:2]
            frs = [fr for fr in frames if a - .3 <= fr["t"] <= b + .3 and limb in fr["contact"]]
            if not frs:
                continue
            at, pinch, fingers, px, turns = [], 0, 0, [], []
            for fr in frs:
                if limb in _HANDS:
                    turn = ((fr.get("fit") or {}).get(limb) or {}).get("turn")
                    if turn is not None:
                        turns.append(turn)
                    G = (fr.get("hands") or {}).get(limb)
                    if G is None:
                        continue
                    G = np.asarray(G)
                    sd = rock.sdf(G[tips + [thumb]]) / m - TIP_R
                    on = sd[:4] < TOUCH_M
                    if on.any():
                        fingers += 1
                        mid = G[tips][on].mean(0)
                        if sd[4] < TOUCH_M:
                            nf = _unit(np.mean([rock.normal(q) for q in G[tips][on]], axis=0))
                            if float(rock.normal(G[thumb]) @ nf) <= PINCH_FACING:
                                pinch += 1
                                mid = (mid + G[thumb]) / 2      # a pinch's hold is between the fingers and the thumb
                        at.append(mid)
                    pose = poses.get(round(fr["t"], 2))
                    e, w = (7, 9) if limb == "lh" else (8, 10)
                    if pose and min(pose["sc"][e], pose["sc"][w]) >= KP_MIN:
                        forearm = float(np.linalg.norm(np.subtract(pose["kp"][w], pose["kp"][e])))
                        px.append(HAND_OF_FOREARM * (fr.get("big") or 1.0) * forearm)
                else:
                    X = {int(k): np.asarray(v) for k, v in fr["X"].items()} if isinstance(next(iter(fr["X"])), str) else fr["X"]
                    pts = np.array([X[i] for i in _FEET[limb][:3]])
                    on = rock.sdf(pts) / m - SOLE_M < TOUCH_M
                    if on.any():
                        at.append(pts[on].mean(0))
            one = {"limb": limb, "hold": hid, "t0": round(a, 2), "t1": round(b, 2), "frames": len(frs), "touched": len(at),
                   "at": [round(float(c), 4) for c in np.median(at, axis=0)] if at else None}
            if limb in _HANDS:
                size = float(np.median(px)) if px else None
                one["px"] = round(size) if size else None
                if turns:
                    one["turn"] = round(float(np.median(turns)), 1)
                one["thumb"] = ("unknown" if not size or size < HAND_PX_SURE or not fingers
                                else "pinch" if pinch >= PINCH_SHARE * fingers else "no")
            else:
                hows = [(fr.get("foot") or {}).get(limb) for fr in frs]
                hows = [h for h in hows if h and h != "?"]
                hooked = [h for h in hows if h in HOOKS]
                if len(hooked) < HOOK_SHARE * len(hows):
                    hows = [h for h in hows if h not in HOOKS] or ["toe"]
                one["how"] = max(set(hows), key=hows.count) if hows else None
            out.append(one)
    return out



class Skin(Rock):
    """A mesh's vertices and normals alone, for Rock.sdf(): without its triangles to cast rays at, which take the most
    memory. V, F: beta.geometry_or_copy()'s."""

    def __init__(self, V, F):
        import numpy as np
        from scipy.spatial import cKDTree
        fn, N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), np.zeros((len(V), 3))
        for k in range(3):
            for c in range(3):
                N[:, c] += np.bincount(F[:, k], fn[:, c], len(V))
        self.N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        self.V, self.workers = V, 1
        self.tree = cKDTree(V, balanced_tree=False, compact_nodes=False)


def regrip(rock: Rock, go: dict, held: list[dict]) -> list[dict]:
    """A made go's grips() (held, as its mesh's FILE keeps them) with its feet's told again as they're told now (GRIPS),
    from its body as it was made (go, load_go()'s): where each touched the rock, and in how many frames. Its hands',
    and what each foot was doing, stay as they are."""
    out = []
    for g in held:
        if g.get("limb") in _FEET and g.get("t0") is not None and g.get("t1") is not None:
            now = grips(rock, go["frames"], {g["limb"]: [(g["t0"], g["t1"], None, g.get("hold"))]}, {}, go["mpu"])
            g = {**g, "touched": now[0]["touched"], "at": now[0]["at"]} if now else g
        out.append(g)
    return out


# ---------------------------------------------------------------------------------------------- a go
def contacts_of(video: dict) -> dict:
    """Each limb's times on holds in a video of beta.json, with the hold's place and id: {lh, rh, lf, rf: [(t0, t1, p,
    id)]}."""
    out: dict = {l: [] for l in ("lh", "rh", "lf", "rf")}
    for h in video.get("holds") or []:
        if h.get("off"):
            continue
        for c in h.get("contacts") or []:
            if c.get("limb") in out:
                out[c["limb"]].append((float(c["t0"]), float(c["t1"]), h.get("p"), h.get("id")))
    return out


KEPT_M = .2         # a hand whose point's line from the camera stays within this of the hold it was last on, while no
                    # hand is on any: still on that hold (the lines of hands beta has on holds pass a median 3 cm
                    # from them, 95% within 10 cm: 13,664 frames of 118 goes, Dec 7, 2026)


def _hand_ray(f: dict, limb: str, cams: dict, vcams: dict):
    """The line from a frame's camera through a hand's point in it (beta's: past the wrist along the forearm), as its
    origin and direction in the mesh's frame; None where the wrist or elbow isn't a keypoint or the frame has no
    camera. Through the frame's own camera where it has one, else its placed photo's and the homography to it."""
    import numpy as np
    import beta
    _, a, b = beta.LIMBS[limb]
    if min(f["sc"][a], f["sc"][b]) < HIDDEN_MIN:
        return None
    kp = np.asarray(f["kp"], float)
    return _ray(f, kp[a] + beta.HAND_REACH * (kp[a] - kp[b]), cams, vcams)


def _ray(f: dict, uv, cams: dict, vcams: dict):
    """The line from a frame's camera through a point of it, as its origin and direction in the mesh's frame; None
    where the frame has no camera. Through the frame's own camera where it has one, else its placed photo's and the
    homography to it."""
    import numpy as np
    import beta
    cam = vcams.get(str(round(f["t"], 2)))
    if not cam:
        cam = cams.get(f.get("ref"))
        if not cam or not f.get("H"):
            return None
        q = np.asarray(f["H"], float).reshape(3, 3) @ np.array([uv[0], uv[1], 1.0])
        uv = q[:2] / q[2]
    R = np.asarray(beta._rotation(cam["q"]))
    x, y = beta.normalized(cam, (cam["lens"]["width"], cam["lens"]["height"]), uv)
    return -R.T @ np.asarray(cam["t"], float), _unit(R.T @ np.array([x, y, 1.0]))


def _off_line(p, ray) -> float:
    """How far the point p is from a ray (origin, direction), in the mesh's units; inf behind its origin."""
    import numpy as np
    v = np.asarray(p, float) - ray[0]
    along = float(v @ ray[1])
    return float(np.linalg.norm(v - along * ray[1])) if along > 0 else float("inf")


def kept(contacts: dict, frames: list[dict], cams: dict, vcams: dict, mpu: float) -> dict:
    """contacts (contacts_of()'s) with hands kept on their holds through the times beta has no hand on any, between a
    go's first and last hand contacts: a climber on steep rock is held by a hand, and beta drops one that's hidden at
    the chest or whose point wanders (its contacts() and on_body()). Each such run of frames: a hand's contact before
    it goes on, frame by frame, while the line from the camera through the hand's point stays within KEPT_M of its
    hold. A hand seen elsewhere is left off (a move to a hold beta didn't find, a jump, a fall): there's nothing to say
    where it is; nor does a hand's next contact begin any earlier for being seen by that hold (the owner, Dec 7, 2026:
    a hand nearing a hold isn't on it yet). What's added is joined with the same hold's contact it carries on from or
    runs into; contacts itself is left as it was.

    Args:
        frames: beta's frames of the go ({t, kp, sc, ref, H}); cams, vcams: as solve()'s.
    """
    import beta
    out = {l: [tuple(s) for s in spans] for l, spans in contacts.items()}
    frames, step = sorted(frames, key=lambda f: f["t"]), 1 / beta.FPS + 1e-6
    on = lambda l, t: any(a - .3 <= t <= b + .3 for a, b, *_ in out.get(l, ()))  # noqa: E731
    held = [any(on(l, f["t"]) for l in _HANDS) for f in frames]
    first, last = (held.index(True), len(held) - 1 - held[::-1].index(True)) if any(held) else (0, -1)
    i = first
    while i <= last:
        if held[i]:
            i += 1
            continue
        j = i
        while not held[j + 1]:
            j += 1
        run = frames[i:j + 1]
        for l in _HANDS:
            spans = out.get(l) or []
            near = lambda f, p: (ray := _hand_ray(f, l, cams, vcams)) is not None and _off_line(p, ray) * mpu <= KEPT_M  # noqa: E731,B023
            before = max((n for n, s in enumerate(spans) if s[1] + .3 < run[0]["t"] and s[2] is not None), key=lambda n: spans[n][1], default=None)
            till = None
            if before is not None:
                for f in run:
                    if not near(f, spans[before][2]):
                        break
                    till = f["t"]
            if till is not None:
                new = (run[0]["t"], till, *spans[before][2:])
                for n, s in enumerate(spans):     # joined with the same hold's contact it carries on from or runs into
                    if s[2:] == new[2:] and (0 <= new[0] - s[1] <= step or 0 <= s[0] - new[1] <= step):
                        new = (min(s[0], new[0]), max(s[1], new[1]), *new[2:])
                        spans[n] = None
                spans = [s for s in spans if s is not None] + [new]
            out[l] = sorted(spans, key=lambda s: s[0])
        i = j + 1
    return out


FOUND_STILL_M = .1      # a hand or foot seen within this of where it was the frame before or after, across its ray: still
FOUND_NEAR_M = .1       # and whose ray passes this near the rock, where its limb reaches from the shoulder or hip as solved
FOUND_REACH = 1.1       # (its limb's length, this many times): by the rock
FOUND_GAIN = .1         # of the body's weight: a contact's added only where the body's this much nearer balance with it
FOUND_STEPS = 48        # points of a ray tried, along where its limb reaches
FOUND_BRIDGE = 2        # frames in balance without a limb, between two it's found in, that it's on in too


def found(rock: Rock, solved: dict, frames: list[dict], cams: dict, vcams: dict, mpu: float, height: float) -> dict:
    """The contacts a go's body is missing, by its balance: {limb: [(t0, t1, place, None)]}, to add to those it was
    solved with. Between the go's first and last contacts, a frame whose body can't stay on the holds it has
    (effort.forces(): over effort.BAL_OK of its weight is held by nothing) is held by something beta didn't find: a
    hold it took for none, a foot on the ground, a hand on the top. It's a limb seen by the rock (its point in the
    frame, beta.limb_points(), on a ray that passes within FOUND_NEAR_M of the rock where the limb reaches from its
    shoulder or hip as solved; a hand on its own body, beta.on_body(), is not) and staying there (FOUND_STILL_M, from the
    frame before or after): the one that leaves the body in balance (of several, one that's on that place the frame
    before or after, then the one leaving it nearest balance), if the body's nearer balance with it by FOUND_GAIN at
    least; then the next, while it's still out of balance. A limb moving, away from the rock or not seen is left off (a
    jump, a swing and a fall are out of balance too), as is one by rock the mesh hasn't got: those frames stay out of
    balance. A limb found either side of a frame or two (FOUND_BRIDGE) where it's seen at the same place is on in those
    too, so that it isn't on and off as the body's balance comes and goes; no further, as a foot hanging still in front
    of the rock passes for one by it.

    The other hand is on without being needed: one hand holds a hanging body, so the balance never asks for the second
    of a hang on two. Where a hand's on (beta's, kept, or found as above), the other seen still by the rock, by the same
    tests, is on too. An arm at rest doesn't pass for one: it hangs by the hip or is shaken (on_body(), moving).

    Measured Dec 7, 2026 on 48 goes (5,619 frames between their contacts, 24% of them out of balance), by eye on three
    frames each of some 70 limbs that would put a frame in balance: of those seen still with their ray within 10 cm of
    the rock, all 16 but 3 hidden hands (drawn on the trunk: on_body()) were on it; of those seen moving, 2 or 3 of 8.
    Where a still limb's ray was further from the rock it was mostly on rock too, but rock or ground the mesh hasn't
    got (7 of 8 at over 20 cm). The other hand (Dec 8, 2026, the same goes): of 2,896 frames with one hand off while the
    other's on, 147 see it still by the rock (of the rest, half have it on the body or unsure, on_body(), a fifth don't
    see it, and the others see it moving or not by the mesh); by eye, of 28 stretches of those 147, 21 were on the rock,
    7 unclear and none seen off it, the 10 with the wrist below its shoulder (mantles, low starts) as the 18 above.

    Args:
        solved: solve()'s, of the contacts as they are; frames, cams, vcams: as solve() takes them; height: the climber's
            as solved (stature x size), metres.
    """
    import numpy as np
    import beta
    import effort
    m = 1 / mpu
    poses = {round(f["t"], 2): f for f in frames}
    frames = [fr for fr in solved["frames"] if fr.get("X") is not None]
    held = [bool(fr["contact"]) for fr in frames]
    if not any(held):
        return {}
    first, last = held.index(True), len(held) - 1 - held[::-1].index(True)
    normal = lambda p: rock.normal(np.asarray(p, float) * m)  # noqa: E731
    places: dict = {}

    def balance(fr, contact):
        P = effort.points({i: np.asarray(p, float) * mpu for i, p in fr["X"].items()})
        got = effort.forces(P, effort.contacts(P, contact, feet(rock, fr["X"], contact, m), normal), height)
        return got["bal"] if got else 1.0

    def place(i, l):
        """Where a frame sees a limb by the rock: (the keypoint it's seen by, the point, its ray), or None."""
        if (i, l) not in places:
            f, X, got = poses.get(round(frames[i]["t"], 2)), frames[i]["X"], None
            kp, sc = (np.asarray(f["kp"], float), np.asarray(f["sc"], float)) if f else (None, None)
            uv = beta.limb_points(kp, sc)[l] if f else None
            ray = _ray(f, np.asarray(uv), cams, vcams) if uv is not None and not beta.on_body(kp, sc, l) else None
            if ray is not None:
                kind, a, b = beta.LIMBS[l]
                j = a if kind == "hand" or sc[b] < KP_MIN else b
                chain = _LIMB[l][:_LIMB[l].index(j) + 1]
                bone = [float(np.linalg.norm(np.asarray(X[c]) - np.asarray(X[d]))) for c, d in zip(chain, chain[1:])]
                reach = FOUND_REACH * (sum(bone) + (beta.HAND_REACH * bone[-1] if kind == "hand" else 0))
                root = np.asarray(X[chain[0]], float) - ray[0]
                along = float(root @ ray[1])
                off = float(np.linalg.norm(root - along * ray[1]))
                if off < reach:     # the stretch of the ray its limb reaches: the first of it by the rock, then on to the nearest
                    half = float(np.sqrt(reach ** 2 - off ** 2))
                    pts = ray[0] + np.linspace(max(along - half, 0), along + half, FOUND_STEPS)[:, None] * ray[1]
                    sd, far = rock.gaps(pts)
                    by = np.nonzero((sd <= FOUND_NEAR_M * m) & (far <= 3 * FOUND_NEAR_M * m))[0]
                    if len(by):
                        k = int(by[0])
                        while k + 1 < len(pts) and abs(sd[k + 1]) < abs(sd[k]):
                            k += 1
                        got = (j, pts[k], ray)
            places[i, l] = got
        return places[i, l]

    def beside(i, n, l):
        """Whether frames i and n, next to each other, see the limb at the same place by the rock."""
        if not 0 <= n < len(frames) or abs(frames[n]["t"] - frames[i]["t"]) > 1.01:
            return False
        a, b = place(i, l), place(n, l)
        return a is not None and b is not None and a[0] == b[0] and max(_off_line(b[1], a[2]), _off_line(a[1], b[2])) * mpu <= FOUND_STILL_M

    add: dict = {}
    for i in range(first, last + 1):
        fr = frames[i]
        on = list(fr["contact"])
        bal = balance(fr, on)
        while bal > effort.BAL_OK:
            cands = [l for l in _LIMB if l not in on and (beside(i, i - 1, l) or beside(i, i + 1, l))]
            if not cands:
                break
            with_ = {l: balance(fr, on + [l]) for l in cands}
            carried = lambda l: any(0 <= n < len(frames) and (l in frames[n]["contact"] or (n, l) in add) and beside(i, n, l)  # noqa: E731,B023
                                    for n in (i - 1, i + 1))
            l = min(cands, key=lambda l: (with_[l] > effort.BAL_OK, not carried(l), with_[l]))
            if with_[l] > bal - FOUND_GAIN:
                break
            bal = with_[l]
            on.append(l)
            add[(i, l)] = True
    # the other hand: one hand holds a hanging body, so its balance never asks for the second. It's on where the first
    # is (beta's, kept or found above) and it's seen still by the rock as a found limb is
    for i in range(first, last + 1):
        on = frames[i]["contact"]
        for l, o in (("lh", "rh"), ("rh", "lh")):
            if l not in on and (i, l) not in add and (o in on or (i, o) in add) and (beside(i, i - 1, l) or beside(i, i + 1, l)):
                add[(i, l)] = True
    for l in _LIMB:     # found either side of a frame or two where it's seen at the same place: on between them too
        at = sorted(i for i, x in add if x == l)
        for a, b in zip(at, at[1:]):
            if 1 < b - a <= FOUND_BRIDGE + 1 and all(beside(n, n + 1, l) and l not in frames[n + 1]["contact"] for n in range(a, b - 1)) \
                    and beside(b - 1, b, l):
                add.update({(n, l): True for n in range(a + 1, b)})
    out: dict = {}
    for l in _LIMB:
        run: list = []
        for i in [*sorted(i for i, x in add if x == l), None]:
            if run and (i is None or i != run[-1] + 1 or frames[i]["t"] - frames[run[-1]]["t"] > 1.01):
                at = np.median([place(n, l)[1] for n in run], axis=0)
                out.setdefault(l, []).append((frames[run[0]]["t"], frames[run[-1]]["t"], [float(c) for c in at], None))
                run = []
            if i is not None:
                run.append(i)
    return out


def _camera_forked(cam: dict, pose: dict, size: tuple[int, int]) -> dict | None:
    return video_camera(_FORKED["rock"], cam, pose, size)


def observe(rock: Rock, sam: "Sam | None", mesh_dir: Path, video: Path, go: dict, tmp: Path, progress=None, pool=None,
            stream=None) -> dict:
    """What a go's frames show, for solve(): beta's poses of it, each frame's own camera (video_camera()) and SAM's body
    (Sam.frame()), by str(round(t, 2)). The part on the GPU. pool: processes forked with _FORKED's rock, to find the
    frames' cameras in while SAM looks at them, rather than each before its SAM. stream: a queue to put it on as it's
    found, for a solve to follow SAM frame by frame (_Arriving): ("start", what's known first), ("cams", every frame's
    camera) once all are, ("sam", key, SAM's body or None) each frame, then ("end",). In two parts, which make() calls
    apart: _prepare() before SAM is loaded, then _look()."""
    try:
        return _look(rock, sam, _prepare(rock, mesh_dir, video, go, tmp, pool, stream), progress, stream)
    finally:
        if stream is not None:
            stream.put(("end",))


def _prepare(rock: Rock, mesh_dir: Path, video: Path, go: dict, tmp: Path, pool, stream) -> dict:
    """observe()'s first part, which needs no GPU: the go's frames cut from the video into tmp, their cameras asked
    of the pool."""
    import cv2
    import numpy as np
    import beta
    seen = _known(mesh_dir, go)
    frames, cams = seen["frames"], seen["cams"]
    begin = max(0.0, float(np.floor(go["t0"] * beta.FPS)) / beta.FPS)     # on beta's grid of frames: (i + 0.5) / FPS
    if stream is not None:
        stream.put(("start", seen))
    tmp.mkdir(parents=True, exist_ok=True)
    todo, size = [], None     # each frame: its file, beta's pose of it, and its camera (to come, from the pool)
    for t, path in beta.frames_from(video, tmp, begin, go["t1"] - begin + 1 / beta.FPS):
        f = min(frames, key=lambda x: abs(x["t"] - t))
        if abs(f["t"] - t) > .5 / beta.FPS or f.get("ref") not in cams or not f.get("H"):
            path.unlink(missing_ok=True)
            continue
        if size is None:
            img = cv2.imread(str(path))
            size = (img.shape[1], img.shape[0]) if img is not None else None
        todo.append((path, f, pool.apply_async(_camera_forked, (cams[f["ref"]], f, size)) if pool and size else None))
    big = {}
    if go.get("_clips") and size:
        try:
            big = _big_frames(video, go, [f for _, f, _ in todo], seen["contacts"], size, tmp)
        except Exception as e:  # noqa: BLE001 - the go is made from the video as it is
            print(f"body: {go['url']}: its full-size clips not used: {type(e).__name__}: {e}", flush=True)
    return {"seen": seen, "todo": todo, "tmp": tmp, "big": big}


def _known(mesh_dir: Path, go: dict) -> dict:
    """What the mesh's own files say of a go, for finish(): beta's poses of it (frames), of its whole video (sizing),
    its contacts, and the mesh's cameras."""
    import beta
    rec = beta.load(mesh_dir) or {}
    v = next((x for x in rec.get("videos") or [] if x.get("url") == go["url"]), None)
    if not v:
        raise ValueError("its video isn't in the mesh's beta")
    poses = json.loads((mesh_dir / beta.POSES_FILE).read_text()).get(go["url"]) or []
    frames = [f for f in poses if go["t0"] - 1e-6 <= f["t"] <= go["t1"] + 1e-6]
    if not frames:
        raise ValueError("beta has no poses of the climber in it")
    cams = {c["name"]: c for c in json.loads((mesh_dir / "cameras.json").read_text())}
    return {"frames": frames, "cams": cams, "contacts": contacts_of(v), "sizing": poses}


def _frames_at(video: Path, times, width: int = 64):
    """Small grey frames of video at each time (seconds), for matching one video against another; None where none."""
    import cv2
    import numpy as np
    cap, out = cv2.VideoCapture(str(video)), []
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
            ok, img = cap.read()
            if not ok:
                out.append(None)
                continue
            g = cv2.cvtColor(cv2.resize(img, (width, max(1, round(width * img.shape[0] / img.shape[1])))), cv2.COLOR_BGR2GRAY)
            g = g.astype(np.float32)
            out.append((g - g.mean()) / (g.std() + 1e-6))
    finally:
        cap.release()
    return out


CLIP_EARLY = 6.0    # seconds a full-size clip may start before the time it was asked from (at a keyframe)


def clip_start(clip: Path, video: Path, t0: float) -> float | None:
    """Where in video a full-size clip of it asked from t0 begins, seconds: where its first seconds look most like the
    video's, from CLIP_EARLY before t0 to t0 + 1 (a cut at a keyframe begins before it; how far isn't kept). None if
    nowhere looks alike."""
    import numpy as np
    ts = np.arange(0.0, 2.01, .25)
    mine = _frames_at(clip, ts)
    if sum(x is not None for x in mine) < 4:
        return None
    grid = np.arange(t0 - CLIP_EARLY, t0 + 1.0 + 2.01, .05)
    theirs = dict(zip(np.round(grid, 2), _frames_at(video, grid)))
    best, at = None, None
    for o in np.arange(t0 - CLIP_EARLY, t0 + 1.0 + 1e-6, .05):
        d = [float(np.mean(np.abs(a - theirs.get(round(o + t, 2))))) for a, t in zip(mine, ts)
             if a is not None and theirs.get(round(o + t, 2)) is not None and theirs[round(o + t, 2)].shape == a.shape]
        if len(d) >= 4 and (best is None or np.mean(d) < best):
            best, at = float(np.mean(d)), float(o)
    return at if best is not None and best < CLIP_MATCH else None


CLIP_MATCH = .5     # clip_start(): a clip's frames this far from the video's on average (each normalised) are of it


def _big_frames(video: Path, go: dict, frames: list[dict], contacts: dict, size: tuple[int, int], tmp: Path) -> dict:
    """The go's frames about a hand's taking a hold (grab_windows()) that its full-size clips (go's _clips: [(t0, t1,
    path)]) have, cut from them: {str(round(t, 2)): (path, scale)}, scale their width over the video's."""
    import cv2
    grabs = [[a - GRAB_BEFORE, a + GRAB_AFTER] for limb in _HANDS for a, *_ in contacts.get(limb, ())]
    out = {}
    for c0, c1, path in go["_clips"]:
        want = [f for f in frames if c0 <= f["t"] <= c1 and any(a <= f["t"] <= b for a, b in grabs)]
        if not want or not Path(path).is_file():
            continue
        start = clip_start(Path(path), video, c0)
        if start is None:
            continue
        cap = cv2.VideoCapture(str(path))
        try:
            for f in want:
                cap.set(cv2.CAP_PROP_POS_MSEC, (f["t"] - start) * 1000)
                ok, img = cap.read()
                if not ok or img.shape[1] <= size[0] * 1.2:
                    continue
                k = str(round(f["t"], 2))
                dest = tmp / f"big-{k}.png"
                cv2.imwrite(str(dest), img)
                out[k] = (dest, img.shape[1] / size[0])
        finally:
            cap.release()
    return out


def _look(rock: Rock, sam: "Sam | None", ready: dict, progress, stream) -> dict:
    """observe()'s second part: SAM through the frames _prepare() cut (deleting them), each frame's camera had; where a
    full-size clip has a frame, SAM's hands (and arms, to carry them) from that."""
    import cv2
    import numpy as np
    seen, todo = ready["seen"], ready["todo"]
    frames, cams = seen["frames"], seen["cams"]
    vcams, sams, n = {}, {}, 0
    told = stream is None
    for path, f, vc in todo:
        img = cv2.imread(str(path))
        path.unlink(missing_ok=True)
        if img is None:
            continue
        k = str(round(f["t"], 2))
        vc = vc.get() if vc else video_camera(rock, cams[f["ref"]], f, (img.shape[1], img.shape[0]))
        if vc:
            vcams[k] = vc
        if not told and all(x[2] is not None and x[2].ready() for x in todo):     # the solve sizes the climber from them first
            stream.put(("cams", _all_cameras(todo, vcams)))
            told = True
        got = sam.frame(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), f, vc["lens"]["params"][0] if vc else None) if sam else None
        big = (ready.get("big") or {}).get(k)
        if got and big and sam:     # its hands from the full-size frame, where they're big enough to see
            hi, s = cv2.imread(str(big[0])), big[1]
            Path(big[0]).unlink(missing_ok=True)
            more = sam.frame(cv2.cvtColor(hi, cv2.COLOR_BGR2RGB), {**f, "kp": (np.asarray(f["kp"], float) * s).tolist()},
                             vc["lens"]["params"][0] * s if vc else None, closely=True) if hi is not None else None
            if more:
                got = {**got, "hands": more["hands"], "arm": more["arm"], "big": round(s, 3)}
        if got:
            sams[k] = got
        if stream is not None:
            stream.put(("sam", k, got))
        n += 1
        if progress:
            progress(n / len(frames))
    for d in ready["tmp"].glob("cut*"):
        shutil.rmtree(d, ignore_errors=True)
    if not told:
        stream.put(("cams", vcams))
    return {**seen, "vcams": vcams, "sams": sams}


def _all_cameras(todo: list, have: dict) -> dict:
    """Every frame's own camera, those still to be had from observe()'s pool (all ready) too."""
    out = dict(have)
    for _, f, vc in todo:
        k = str(round(f["t"], 2))
        if k not in out and vc is not None and vc.successful() and vc.get():
            out[k] = vc.get()
    return out


class _Arriving:
    """SAM's bodies of a go's frames as observe() puts them on its stream, for solve() to follow it frame by frame: a
    frame's (get()) waits until it, or a later frame's, or the end, has come."""

    def __init__(self, q):
        self.q, self.got, self.at, self.ended, self.start, self.cams = q, {}, -1.0, False, None, None

    def _next(self) -> None:
        msg = self.q.get()
        if msg[0] == "start":
            self.start = msg[1]
        elif msg[0] == "cams":
            self.cams = msg[1]
        elif msg[0] == "sam":
            self.at = float(msg[1])
            if msg[2]:
                self.got[msg[1]] = msg[2]
        else:
            self.ended = True

    def until(self, what: str):
        """The start's or the cameras' message, once come; None if the stream ended without it."""
        while getattr(self, what) is None and not self.ended:
            self._next()
        return getattr(self, what)

    def get(self, k: str, default=None):
        while k not in self.got and not self.ended and float(k) > self.at:
            self._next()
        return self.got.get(k, default)

    def values(self):
        while not self.ended:
            self._next()
        return self.got.values()


NOT_CLIMBING_M = .9     # someone beta followed whose hips the solve puts this far off the rock (the median of their
CLIMBING_M = .6         # frames), in a go where someone else's are within CLIMBING_M of it, isn't the climber: beta
                        # followed a spotter below for 20 s of one (FynFMqt5fzA, the climber in shot all along; Dec 4, 2026)


def not_climbing(rock: Rock, solved: dict, frames: list[dict], mpu: float) -> set:
    """Who of the people beta followed through a go (its frames' who) isn't its climber, by how far off the rock the
    solve puts their hips (NOT_CLIMBING_M, CLIMBING_M)."""
    import numpy as np
    who = {round(f["t"], 2): f.get("who") for f in frames}
    hips: dict = {}
    for fr in solved["frames"]:
        if fr["X"] is not None:
            hips.setdefault(who.get(round(fr["t"], 2)), []).append(float(rock.sdf(fr["X"][19])[0]) * mpu)
    off = {w: float(np.median(h)) for w, h in hips.items() if w is not None}
    if not any(d <= CLIMBING_M for d in off.values()):
        return set()
    return {w for w, d in off.items() if d > NOT_CLIMBING_M}


def plural_frames(frames: list[dict], whos: set) -> str:
    n = sum(1 for f in frames if f.get("who") in whos)
    return f"{n} frame{'' if n == 1 else 's'}"


def finish(rock: Rock, mesh_dir: Path, go: dict, seen: dict, log=print) -> dict:
    """A go's body (its GO_FILE's record), from what observe() found: the solve, its hands and its feet. The part on the
    CPU. go is goes_wanted()'s, with mpu (the mesh's metres a unit) and stature ([height, wingspan] cm) if its video
    says."""
    import numpy as np
    import beta
    mpu = go.get("mpu")
    if not mpu and (mesh_dir / "scale.json").is_file():
        mpu = json.loads((mesh_dir / "scale.json").read_text()).get("metres_per_unit")
    if not mpu:
        raise ValueError("the mesh has no size")
    stature = tuple(go.get("stature") or ())
    if len(stature) != 2:
        import scale
        h, span, _ = scale.stature(None)
        stature = (h, span)
    vcams, sams = steady(seen["vcams"]), seen["sams"]
    contacts = kept(seen["contacts"], seen["frames"], seen["cams"], vcams, mpu)
    solved = solve(rock, seen["cams"], seen["frames"], vcams, sams, contacts, mpu, stature, log, seen.get("sizing"), go.get("size"))
    others, frames = not_climbing(rock, solved, seen["frames"], mpu), seen["frames"]
    if others:      # beta followed someone else for a while (a spotter): made again without them
        log(f"body: {go['url']}: {plural_frames(seen['frames'], others)} of someone other than the climber left out")
        frames = [f for f in seen["frames"] if f.get("who") not in others]
        solved = solve(rock, seen["cams"], frames, vcams, sams, contacts,
                       mpu, stature, log, [f for f in seen.get("sizing") or [] if f.get("who") not in others] or None, go.get("size"))
    # what its balance says it's missing (found()): its frames with those solved again, the limbs found on the rock
    more = found(rock, solved, frames, seen["cams"], vcams, mpu, stature[0] / 100 * solved["size"])
    if more:
        both = {l: sorted([*contacts.get(l, ()), *more.get(l, ())], key=lambda c: c[0]) for l in _LIMB}
        solved = solve(rock, seen["cams"], frames, vcams, sams, both, mpu, stature, log, None, solved["size"], had=solved)
    was_found = lambda l, t: any(a - .3 <= t <= b + .3 for a, b, *_ in more.get(l, ())) \
        and not any(a - .3 <= t <= b + .3 for a, b, *_ in contacts.get(l, ()))  # noqa: E731
    m, out = 1 / mpu, []
    rd = lambda p: [round(float(c), 4) for c in p]  # noqa: E731
    views = go_cameras(vcams)
    for fr in solved["frames"]:
        if fr["X"] is None:
            continue
        k = str(round(fr["t"], 2))
        vc = vcams.get(k)
        fits: dict = {}
        hs = hands(rock, fr, sams.get(k), np.asarray(beta._rotation(vc["q"])) if vc else fr["view_R"], m, solved["size"], fits)
        out.append({"t": round(fr["t"], 2), "X": {str(i): rd(p) for i, p in fr["X"].items()},
                    "hands": {h: [rd(p) for p in G] for h, G in hs.items()}, "contact": fr["contact"],
                    "foot": feet(rock, fr["X"], fr["contact"], m)} | ({"cam": views[k]} if k in views else {})
                   | ({"fit": fits} if fits else {})
                   | ({"found": lost} if (lost := [l for l in fr["contact"] if was_found(l, fr["t"])]) else {})
                   | ({"big": sams.get(k)["big"]} if (sams.get(k) or {}).get("big") else {}))
    held = grips(rock, out, contacts, {round(f["t"], 2): f for f in seen["frames"]}, mpu)
    log(f"body: {go['url']} {go['t0']:.2f}-{go['t1']:.2f} s: {len(out)} of {len(seen['frames'])} frames, "
        f"{len(vcams)} with their own camera, {sum(1 for s in sams.values() if s.get('prior'))} with SAM's body; "
        f"the climber {solved['size']:.2f} of {stature[0]:.0f} cm"
        + (f"; a hand or foot found by its balance in {sum(1 for o in out if o.get('found'))}" if more else ""))
    import codestamp
    return {"version": VERSION, "code": codestamp.of("body"), "url": go["url"], "t0": go["t0"], "t1": go["t1"], "sent": go.get("sent", False), "climb": go.get("climb"),
            "mpu": mpu, "size": round(solved["size"], 3), "height_cm": stature[0], "span_cm": stature[1], "fps": beta.FPS, "frames": out,
            "grips": held, "gripped": GRIPS, "_seen": seen_record(seen)}


def looking() -> tuple:
    """What a go's SEEN_FILE comes of: the looking at its frames, and SAM. Named here for codestamp's "seen" fingerprint
    alone (its ALSO), which tells a record kept by code that looked otherwise from one this code would keep
    (seen_record()'s code)."""
    return observe, Sam


def seen_record(seen: dict) -> dict:
    """What a go's frames showed (observe()'s) that's costly to find again, for SEEN_FILE: each frame's SAM 3D Body
    (Sam.frame(), None where it found none) and own camera (video_camera(), before steady()), by str(round(t, 2)); and
    the fingerprint of the code that looked (looking()), as this code's when made again from one it would keep.
    With the mesh's own files (beta's poses and contacts, its cameras) it's all finish() needs (rebuild())."""
    import codestamp
    keys = [str(round(f["t"], 2)) for f in seen["frames"]]
    return {"version": 1, "code": codestamp.also("seen"), "frames": {k: {"sam": seen["sams"].get(k), "cam": seen["vcams"].get(k)} for k in keys}}


def write_seen(path: Path, record: dict) -> None:
    import gzip
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wt", compresslevel=6) as f:
        json.dump(record, f, separators=(",", ":"))
    os.replace(tmp, path)


def load_seen(path: Path) -> dict | None:
    import gzip
    try:
        with gzip.open(path, "rt") as f:
            return json.load(f)
    except (OSError, ValueError, EOFError):
        return None


def rebuild(rock: Rock, mesh_dir: Path, go: dict, record: dict, log=print) -> dict:
    """A go's body made again from what its frames showed (SEEN_FILE's record) and the mesh's files, on the CPU: for a
    change to the solve, the hands or the feet, without SAM or the video. go as finish() takes it.

    Raises:
        ValueError: the record isn't of every frame beta has of the go now (its poses were found again since).
    """
    seen = _known(mesh_dir, go)
    frames = (record or {}).get("frames") or {}
    missing = sum(1 for f in seen["frames"] if str(round(f["t"], 2)) not in frames)
    if missing:
        raise ValueError(f"what its frames showed isn't of the frames beta has of it now ({missing} of {len(seen['frames'])} aren't in it)")
    seen["vcams"] = {k: f["cam"] for k, f in frames.items() if f.get("cam")}
    seen["sams"] = {k: f["sam"] for k, f in frames.items() if f.get("sam")}
    return {**finish(rock, mesh_dir, go, seen, log), "_seen": record}


_FORKED: dict = {}      # what solving processes share with the one that forked them: the rock, the mesh's folder, the log


def _finish_streamed(go: dict, q) -> tuple[dict, list[str]]:
    """finish() of a go as observe() streams it (q), in a process forked with _FORKED's: what it made, and its log."""
    stream = _Arriving(q)
    seen = stream.until("start")
    vcams = stream.until("cams")
    if seen is None or vcams is None:
        stream.values()
        raise ValueError("its frames weren't looked at")
    lines: list[str] = []
    return finish(_FORKED["rock"], _FORKED["mesh_dir"], go, {**seen, "vcams": vcams, "sams": stream}, lines.append), lines


def _rebuild_forked(go: dict) -> tuple[dict, list[str]]:
    """rebuild() of a go from its SEEN_FILE in the mesh's folder, in a process forked with _FORKED's: what it made, and
    its log."""
    record = load_seen(_FORKED["mesh_dir"] / SEEN_FILE.format(key=go["key"]))
    if not record:
        raise ValueError("what its frames showed isn't with the mesh, or can't be read")
    lines = [f"body: {go['url']} {go['t0']:.2f}-{go['t1']:.2f} s: made again from what its frames showed, without its video or SAM"]
    return rebuild(_FORKED["rock"], _FORKED["mesh_dir"], go, record, lines.append), lines


def make(mesh_dir: Path, videos: dict[str, Path], goes: list[dict], out: Path, weights: Path | None, log=print, report=None,
         device: str | None = None, procs: int | None = None, clips: Path | None = None) -> dict:
    """Bodies of goes (goes_wanted()'s, each with its key) into out/: a GO_FILE each, and FILE, what was made and what
    failed. Every frame of them on the GPU, in one turn of it (observe()), and the solves on the CPU, procs at once
    (finish()), each following its go's frames as SAM gets through them. videos: each go's video file, by url. weights:
    SAM 3D Body's (SAM_FILES); without them the bodies have no SAM to guide them (as a test's). clips: where a go's
    full-size clips (its clips: [t0, t1, name]) are, for its hands about each hold's taking. A go given as `seen` is
    made again from its SEEN_FILE in mesh_dir instead (rebuild()): no video of it is needed, no SEEN_FILE of it is
    written, and SAM isn't loaded if every go is one. FILE says of each go made the looking code its SEEN_FILE is of
    (seen)."""
    import multiprocessing
    import cores
    out.mkdir(parents=True, exist_ok=True)
    rock = Rock(mesh_dir)
    goes = [{**g, "_clips": [(c0, c1, clips / name) for c0, c1, name in g.get("clips") or []]} if clips else g for g in goes]
    made, failed = {}, {}
    say = lambda go, e: (log(f"body: {go['url']} {go['t0']:.2f}-{go['t1']:.2f} s FAILED: {type(e).__name__}: {e}"),  # noqa: E731
                         failed.__setitem__(go["key"], f"{type(e).__name__}: {e}"[:300]))
    tmp = Path(tempfile.mkdtemp(prefix="body-"))
    _FORKED.update(rock=rock, mesh_dir=mesh_dir)
    ctx = multiprocessing.get_context("fork")
    procs = max(1, min(len(goes), procs or min(4, cores.cpu_budget())))
    try:
        # all forked now, before SAM starts CUDA here, which a forked process mustn't inherit
        with ctx.Pool(max(1, min(8, cores.cpu_budget() - 1))) as cams, ctx.Manager() as manager, ctx.Pool(procs) as solves:
            running, prepared = [], {}
            for go in goes:     # each go's frames cut, and their cameras begun, while SAM loads (or waits for the GPU)
                if go.get("seen"):
                    running.append((go, solves.apply_async(_rebuild_forked, (go,))))
                    continue
                q = manager.Queue()
                running.append((go, solves.apply_async(_finish_streamed, (go, q))))
                try:
                    if not videos.get(go["url"]):
                        raise ValueError("its video wasn't sent")
                    prepared[go["key"]] = (q, _prepare(rock, mesh_dir, videos[go["url"]], go, tmp / go["key"], cams, q))
                except Exception as e:  # noqa: BLE001 - said, and the other goes still made
                    say(go, e)
                    q.put(("end",))

            def look_all(sam):
                for n, go in enumerate(goes):
                    if go["key"] not in prepared:
                        continue
                    q, ready = prepared[go["key"]]
                    try:
                        _look(rock, sam, ready, lambda f, n=n: report and report(.5 * (n + f) / len(goes)), q)
                    except Exception as e:  # noqa: BLE001 - said, and the other goes still made
                        if "CUDA" in str(e) or "MPS" in str(e) or type(e).__name__ == "OutOfMemoryError":
                            raise       # this machine's GPU, not the go: the job fails, and isn't kept as the go's failing
                        say(go, e)
                    finally:
                        q.put(("end",))
            if weights and prepared:
                import gputurn
                where = sam_device(device)      # before the wait for a turn of a GPU there may be none of
                with gputurn.turn("SAM 3D Body", log):
                    sam = Sam(weights, where, log)
                    look_all(sam)
                    del sam
            else:
                look_all(None)
            for done, (go, res) in enumerate(running, 1):
                try:
                    got, lines = res.get()
                    if go["key"] in failed:
                        continue
                    for line in lines:
                        log(line)
                    seen = got.pop("_seen", None)
                    write_json(out / GO_FILE.format(key=go["key"]), {**got, "key": go["key"]})
                    if seen and not go.get("seen"):     # one it was made again from stays as it is, where it is
                        write_seen(out / SEEN_FILE.format(key=go["key"]), seen)
                    made[go["key"]] = {k: got[k] for k in ("url", "t0", "t1", "sent", "climb")} | {"frames": len(got["frames"])} \
                        | ({"seen": seen.get("code") or SEEN_FIRST} if seen else {})
                except Exception as e:  # noqa: BLE001
                    if go["key"] not in failed:
                        say(go, e)
                if report:
                    report(.5 + .5 * done / len(running))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    record = {"version": VERSION, "goes": made, "failed": failed, "made": time.time()}
    write_json(out / FILE, record)
    return record
