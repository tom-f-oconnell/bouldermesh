"""A climber's whole body through a go on a climb, in 3D on the mesh: a see-through mannequin acting out the beta.

From beta.py's 2D keypoints (RTMPose, beta_poses.json) of each frame of the go, two a second, with SAM 3D Body (Meta,
SAM License) on the same frames as a guide to what the keypoints can't say: which joints are nearer the camera, which
way each elbow bends, and the fingers. Each frame:

- its own camera (video_camera()): rock pixels of the frame (not the climber's) taken through its homography to the
  placed photo it matched and cast onto the mesh, and the frame's pose from those (PnP, the focal length that fits);
- SAM 3D Body's body (Sam), given the box round the climber and that camera's focal length, used only where its
  keypoints in the frame agree with beta's (within SAM_AGREE of the climber's size);
- each keypoint's depth along its ray (solve()), so that bones keep the lengths a climber of their size has, the hands
  and feet beta.json has on holds are on the rock, nothing is inside the rock, joints keep to a body's limits (an
  elbow bends one way, as SAM's has it), limbs don't pass through each other, and it moves little from the frame
  before; a contacting foot's toe or heel point whose ray misses the rock is left free (a tracker's toes in the air);
- the hands (hands()): SAM's, carried by the solved forearm keeping SAM's wrist angles, then on a hold turned and
  curled so that four fingertips touch the rock, within a wrist's limits (wrist_past());
- each foot on a hold: toe, heel, toe hook, heel hook or flat (feet()).

What's made of a mesh is FILE (its index: which goes, by key()) beside it and one GO_FILE per go. The go chosen of a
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

VERSION = 1
FILE = "body.json"
GO_FILE = "body-{key}.json"
SAM_NAME = "sam-3d-body"        # its weights' folder under the models cache, as the server hands them to machines
SAM_FILES = ("model.ckpt", "model_config.yaml", "assets/mhr_model.pt", "LICENSE")
SAM_CODE = os.environ.get("SAM3D_CODE", "/opt/sam-3d-body")    # its code (github.com/facebookresearch/sam-3d-body), in the image
# DINOv3's code, which SAM 3D Body builds its backbone from (torch.hub, from GitHub's main otherwise, fetched each job)
DINOV3_CODE = os.environ.get("DINOV3_CODE", "/opt/dinov3")
SAM_AGREE = .08     # SAM's keypoints within this share of the climber's size in the frame of beta's, at the median
SAM_GPU_MB = 7000   # what SAM 3D Body (its DINOv3-H+ backbone) needs free on a GPU

# the solve's terms
KP_MIN = 0.3            # a keypoint scored this or more is seen
HIDDEN_BELOW = 0.5      # one scored under this (a knee half hidden) is behind what's seen well near it
HIDDEN_MIN = 0.05       # under this it isn't a keypoint at all
PRIOR_W = 1.5           # how much SAM's depths count, per joint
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
TIP_R, BONE_R = .008, .009      # metres: a fingertip's pad to its bone; a finger's thickness, half
TURN_W, CURL_W, WRIST_W = .6, .3, .1    # a hand's turn and a finger's curl, per radian; past a wrist's limits, per degree
WRIST = {"flex": (-70, 80), "side": (-25, 25), "turn": (-15, 170)}      # degrees
FOOT_ON, FOOT_CLEAR = .07, .03      # metres: a foot's end on the rock within FOOT_ON; clear of it by FOOT_CLEAR more


def key(go: dict, mpu: float | None) -> str:
    """What a go's body is made of: its video and times, the mesh's scale, and VERSION. One whose key changed (its
    times moved, as when beta is found again) is made again."""
    return hashlib.sha1(json.dumps([go["url"], round(go["t0"], 2), round(go["t1"], 2), round(mpu or 0, 6), VERSION]).encode()).hexdigest()[:12]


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
        self.mesh = beta.Mesh(*beta.geometry(mesh_dir))
        N = np.zeros_like(self.mesh.V)
        fn = np.cross(self.mesh.e1, self.mesh.e2)
        for k in range(3):
            np.add.at(N, self.mesh.F[:, k], fn)
        self.N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        self.V = self.mesh.V
        self.tree = cKDTree(self.V)

    def sdf(self, P):
        import numpy as np
        P = np.atleast_2d(np.asarray(P, float))
        _, i = self.tree.query(P)
        return np.einsum("ij,ij->i", P - self.V[i], self.N[i])

    def normal(self, p):
        return self.N[self.tree.query(p)[1]]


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
    focal length is whichever of a range reprojects them best. None where too few hit the rock."""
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
    best = None
    for f in np.geomspace(.5, 2.5, 13) * max(W, H):
        K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]])
        ok, rv, tv, inl = cv2.solvePnPRansac(obj, img, K, None, reprojectionError=6, iterationsCount=300)
        if not ok or inl is None or len(inl) < 15:
            continue
        proj, _ = cv2.projectPoints(obj[inl[:, 0]], rv, tv, K, None)
        err = float(np.median(np.linalg.norm(proj[:, 0] - img[inl[:, 0]], axis=1)))
        score = err / np.sqrt(len(inl) / len(obj))
        if best is None or score < best[0]:
            best = (score, f, rv, tv, len(inl), err)
    if not best:
        return None
    _, f, rv, tv, n, err = best
    R, _ = cv2.Rodrigues(rv)
    return {"q": _quat(R), "t": [float(x) for x in tv.ravel()], "lens": {"model": 0, "width": W, "height": H, "params": [float(f), W / 2, H / 2]},
            "err_px": round(err, 1), "inliers": int(n)}


# ---------------------------------------------------------------------------------------------- SAM 3D Body
class Sam:
    """SAM 3D Body, loaded once: its weights from weights_dir (SAM_FILES), its code from SAM_CODE."""

    def __init__(self, weights_dir: Path, device: str = "cuda"):
        if SAM_CODE not in sys.path:
            sys.path.insert(0, SAM_CODE)
        import torch
        from sam_3d_body import SAM3DBodyEstimator, load_sam_3d_body
        hub_load = torch.hub.load

        def local(repo, model, *args, **kwargs):     # DINOv3 from the image's copy, at the commit pinned there
            if repo == "facebookresearch/dinov3" and Path(DINOV3_CODE, "hubconf.py").is_file():
                repo, kwargs["source"] = DINOV3_CODE, "local"
            return hub_load(repo, model, *args, **kwargs)
        torch.hub.load = local
        try:
            model, cfg = load_sam_3d_body(str(weights_dir / "model.ckpt"), device=device, mhr_path=str(weights_dir / "assets" / "mhr_model.pt"))
        finally:
            torch.hub.load = hub_load
        self.est = SAM3DBodyEstimator(sam_3d_body_model=model, model_cfg=cfg)

    def frame(self, rgb, pose: dict, focal: float | None) -> dict | None:
        """SAM's body in a frame (rgb, as beta looked at it), given beta's keypoints there (pose: kp, sc) for the box round
        the climber and how well it agrees, and the frame's focal length: {prior: {halpe id: [x, y, z less the hips']},
        only where it agrees; hands: {lh, rh: 21 points}; arm: {l, r: shoulder, elbow, wrist, olecranon, fossa}; gap},
        all in the camera's frame, metres. None where it found no body."""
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
        res = self.est.process_one_image(rgb, bboxes=box, cam_int=K)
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
                "arm": {side: [rd(k3[i]) for i in idx] for side, idx in SAM_ARMS.items()}, "gap": round(gap, 3)}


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


def seg_gap(p, q, a, b) -> float:
    """The least distance between the segments p-q and a-b."""
    import numpy as np
    d1, d2, r = q - p, b - a, p - a
    A, E, F = d1 @ d1, d2 @ d2, d2 @ r
    C, Bb = d1 @ r, d1 @ d2
    den = A * E - Bb * Bb
    s = np.clip((Bb * F - C * E) / den, 0, 1) if den > 1e-12 else 0.0
    t = (Bb * s + F) / E if E > 1e-12 else 0.0
    if t < 0:
        t, s = 0.0, np.clip(-C / A, 0, 1) if A > 1e-12 else 0.0
    elif t > 1:
        t, s = 1.0, np.clip((Bb - C) / A, 0, 1) if A > 1e-12 else 0.0
    return float(np.linalg.norm((p + s * d1) - (a + t * d2)))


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


def solve(rock: Rock, cams: dict, frames: list[dict], vcams: dict, sams: dict, contacts: dict, mpu: float,
          stature: tuple[float, float], log=print, sizing: list[dict] | None = None) -> dict:
    """The body's joints in the mesh's frame, frame by frame (each keypoint's depth along its ray, see the module).

    Args:
        cams: cameras.json's, by name; frames: beta_poses.json's frames of the go; vcams: each frame's own camera
            (video_camera()), by str(round(t, 2)); sams: Sam.frame()'s, the same way.
        contacts: each limb's (lh, rh, lf, rf) times on holds, [(t0, t1)].
        stature: the climber's height and wingspan, cm.
        sizing: the frames to measure the climber's size in the video from (all the video's), if not the go's.

    Returns:
        {size: the climber's size in the video against the stature's, frames: [{t, X: {joint: [x, y, z]}, contact,
        dropped}]}, X None where too little was seen.
    """
    import numpy as np
    from scipy.optimize import least_squares
    import beta
    h_cm, span_cm = stature
    m = 1 / mpu      # a metre, in mesh units
    B = {k: L * m for k, L in bones(h_cm, span_cm).items()}
    on = lambda l, t: any(a - .3 <= t <= b + .3 for a, b in contacts.get(l, ()))  # noqa: E731
    views = {}

    def rays(f):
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
    for f in sizing or frames:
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
    k = float(np.median(ratios)) if len(ratios) >= 10 else 1.0
    k = float(np.clip(k, .6, 1.5))
    B = {kk: L * k for kk, L in B.items()}
    CHAIN = {13: (11, 15), 14: (12, 16), 15: (13, 20, 22, 24), 16: (14, 21, 23, 25), 7: (5, 9), 8: (6, 10), 9: (7,), 10: (8,),
             20: (15, 22, 24), 21: (16, 23, 25), 22: (15, 20, 24), 23: (16, 21, 25), 24: (15, 20, 22), 25: (16, 21, 23)}
    FOOT = {15, 16, 20, 21, 22, 23, 24, 25}      # feet overlap each other (crossed, or both hooked): not each other's cover
    ROOT = {13: 11, 15: 11, 20: 11, 22: 11, 24: 11, 14: 12, 16: 12, 21: 12, 23: 12, 25: 12, 7: 5, 9: 5, 8: 6, 10: 6}
    hands, feet = {"lh": 9, "rh": 10}, {"lf": (20, 22, 24, 15), "rf": (21, 23, 25, 16)}
    prev, prev_t, result = None, None, []
    for f in frames:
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
                        if rock.tree.query(along)[0].min() > FOOT_MISS * m:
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
        contact = {l: on(l, f["t"]) for l in ("lh", "rh", "lf", "rf")}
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

        def deg(a, b):
            return float(np.degrees(np.arccos(np.clip(_unit(a) @ _unit(b), -1, 1))))

        def posture(P):
            """Soft limits a body keeps to, each a penalty past its limit (always a term: least squares wants as many each
            time): the spine's twist, the head's tilt and facing; hips not folded shut, a thigh not far behind the body,
            the knee facing no further than about 110 deg from forward; knees bent forwards; a foot's line within 70 deg
            of its knee's facing, never behind the body, between toes up and pointed; no elbow behind the back nor bent
            backwards; and unless the feet are above the hips, the head above the hips."""
            L = _unit(P[11] - P[12])
            U = _unit((P[18] - P[19]) - ((P[18] - P[19]) @ L) * L)
            F = _unit(np.cross(L, U))
            Ls = (P[5] - P[6]) - ((P[5] - P[6]) @ U) * U
            Fs = _unit(np.cross(_unit(Ls), U))
            out = [3 * max(0.0, deg(Ls, L - (L @ U) * U) - SPINE_TWIST) / SPINE_TWIST]
            for hip, knee, ankle, heel, toe, small in ((11, 13, 15, 24, 20, 22), (12, 14, 16, 25, 21, 23)):
                th, sh = P[knee] - P[hip], P[ankle] - P[knee]
                out.append(3 * max(0.0, 35 - deg(U, th)) / 35)
                out.append(3 * max(0.0, -(_unit(th) @ F) - .57))
                line = P[ankle] - P[hip]
                mid = P[hip] + (th @ line) / max(line @ line, 1e-9) * line
                kf = P[knee] - mid
                bent = np.linalg.norm(kf) > .03 * m
                out.append(3 * max(0.0, -(kf @ F) / m - .03) if not bent else 3 * max(0.0, -(_unit(kf) @ F) - .35))
                foot = (.65 * P[toe] + .35 * P[small]) - P[heel]
                across = foot - (foot @ _unit(sh)) * _unit(sh)
                out.append(3 * max(0.0, deg(across, kf) - 70) / 70 if bent else 0.0)
                out.append(4 * max(0.0, -(_unit(foot) @ F) - .3))
                flex = deg(-sh, foot)
                out.append(3 * (max(0.0, 55 - flex) + max(0.0, flex - 155)) / 55)
            for sh_, el in ((5, 7), (6, 8)):
                out.append(3 * max(0.0, -(_unit(P[el] - P[sh_]) @ Fs) - .57))
            for sd, (sh_, el, wr) in (("l", (5, 7, 9)), ("r", (6, 8, 10))):
                out.append(6 * max(0.0, -(_unit(P[wr] - P[el]) @ _inside(P[sh_], P[el], arm[sd])) - ELBOW_BACK) if arm else 0.0)
            hd = P[17] - P[18]
            out.append(2 * max(0.0, deg(U, hd) - 70) / 70)
            face = (P[0] - P[18]) - ((P[0] - P[18]) @ U) * U
            out.append(2 * max(0.0, deg(face, Fs) - 100) / 100 if np.linalg.norm(face) > .02 * m else 0.0)
            out.append(2 * max(0.0, (P[19][1] - P[18][1]) / m) if not feet_up else 0.0)
            return out

        def crossed(P):
            return sum(max(0.0, SQUASH * (RADIUS[pa] + RADIUS[pc]) * m - seg_gap(P[a], P[b], P[c], P[e])) / m
                       for ((a, b), pa), ((c, e), pc) in APART)

        def residuals(x):
            P = points(x)
            r = [3 * (np.linalg.norm(P[a] - P[b]) - L) / m for (a, b), L in B.items()]
            for l, i in hands.items():      # on a hold: the wrist a palm off the rock's nearest surface
                if contact[l]:
                    r.append(4 * (rock.sdf(P[i])[0] / m - .04))
            for l, pts in feet.items():     # a shoe's heel or toes a sole off it
                if contact[l]:
                    r.append(4 * (float(np.min(rock.sdf(np.array([P[i] for i in pts[:3]])))) / m - .015))
            samples, radii = [], []      # nothing inside the rock: points along each limb, the shoes, the torso, the head
            for (a, b), part in LIMB_OF.items():
                for t in np.linspace(.08, .92, 9):
                    samples.append(P[a] + t * (P[b] - P[a]))
                    radii.append(RADIUS[part])
            for heel, toe, small in ((24, 20, 22), (25, 21, 23)):
                tip = .65 * P[toe] + .35 * P[small]
                for t in np.linspace(0, 1, 6):
                    samples.append(P[heel] + t * (tip - P[heel]))
                    radii.append(.012)
            for t in (.2, .5, .8):
                for a, b in ((5, 11), (6, 12), (18, 19)):
                    samples.append(P[a] + t * (P[b] - P[a]))
                    radii.append(RADIUS["torso"] * .8)
            samples.append(P[17] * .5 + P[18] * .5)
            radii.append(RADIUS["head"])
            for i in (13, 14, 7, 8, 11, 12, 5, 6):
                samples.append(P[i])
                radii.append(.05)
            for i in (9, 10, 15, 16, 20, 21, 22, 23, 24, 25):
                samples.append(P[i])
                radii.append(.01)
            r.extend(10 * np.maximum(0, np.array(radii) * m - rock.sdf(np.array(samples))) / m)
            near = rock.sdf(np.array([P[i] for i in (11, 12, 18, 19)]))
            r.extend(2 * np.maximum(0, near / m - near_m))
            r.extend(posture(P))
            if prior:      # SAM's depths: how much nearer or further than the hips each joint is, along the camera's axis
                for i in JOINTS:
                    if str(i) in prior:
                        r.append(PRIOR_W * ((P[i] - P[19]) @ fwd / m - prior[str(i)][2] * k))
                for toe, heel in ((20, 24), (21, 25)):
                    if str(toe) in prior and str(heel) in prior:
                        r.append(FOOT_W * ((P[toe] - P[heel]) @ fwd / m - (prior[str(toe)][2] - prior[str(heel)][2]) * k))
            for ((a, b), pa), ((c, e), pc) in APART:
                r.append(20 * max(0.0, SQUASH * (RADIUS[pa] + RADIUS[pc]) * m - seg_gap(P[a], P[b], P[c], P[e])) / m)
            for i, js in behind.items():
                r.append(3 * max(0.0, min(np.linalg.norm(P[j] - O) for j in js) + .05 * m - np.linalg.norm(P[i] - O)) / m)
            if w_t:
                r.extend((w_t * (P[i] - prev[i]) / m).tolist() for i in JOINTS)
            return np.concatenate([np.atleast_1d(np.asarray(z, float)).ravel() for z in r])

        lb = np.concatenate([lo, np.full(3 * len(free), -np.inf)])
        ub = np.concatenate([hi, np.full(3 * len(free), np.inf)])
        sol = least_squares(residuals, x0, bounds=(lb, ub), x_scale=m, max_nfev=200)
        bent = float(np.sum(np.square(posture(points(sol.x))))) + crossed(points(sol.x))
        if bent > .02 or prev is None:
            # past a body's limits from the frame before: also from flat (the hips' depth), with the upper body further off
            # (over a top), from SAM's body, and with each forearm bent backwards mirrored in depth about its elbow
            hip_t = float(np.median([t_init[obs.index(i)] for i in (11, 12, 19) if i in obs] or [np.median(t_init)]))
            upper = {0, 5, 6, 7, 8, 9, 10, 17, 18}
            starts = [np.array([hip_t + (lift if i in upper else 0) for i in obs]) for lift in (0.0, .35 * m)]
            if prior:
                starts.append(np.array([hip_t + prior[str(i)][2] * k * m / max(d[i] @ fwd, .3) if str(i) in prior else hip_t for i in obs]))
            for t2 in starts:
                other = least_squares(residuals, np.concatenate([np.clip(t2, lo + 1e-6, hi - 1e-6), x0[len(obs):]]), bounds=(lb, ub),
                                      x_scale=m, max_nfev=200)
                if other.cost < sol.cost:
                    sol = other
            Ps, flip = points(sol.x), sol.x[:len(obs)].copy()
            for sd, (sh_, el, wr) in (("l", (5, 7, 9)), ("r", (6, 8, 10))):
                if arm and el in obs and wr in obs and -(_unit(Ps[wr] - Ps[el]) @ _inside(Ps[sh_], Ps[el], arm[sd])) > ELBOW_BACK:
                    flip[obs.index(wr)] = 2 * flip[obs.index(el)] - flip[obs.index(wr)]
            if not np.array_equal(flip, sol.x[:len(obs)]):
                other = least_squares(residuals, np.concatenate([np.clip(flip, lo + 1e-6, hi - 1e-6), sol.x[len(obs):]]), bounds=(lb, ub),
                                      x_scale=m, max_nfev=200)
                if other.cost < sol.cost:
                    sol = other
        P = points(sol.x)
        result.append({"t": f["t"], "X": {i: P[i] for i in JOINTS}, "contact": [l for l in contact if contact[l]], "view_R": view.R,
                       "cost": round(float(sol.cost), 3), "dropped": dropped})
        prev, prev_t = P, f["t"]
    return {"size": k, "frames": result}


# ---------------------------------------------------------------------------------------------- hands and feet
def palm_normal(F):
    """Out of the palm: square to the knuckles' line and the hand's, on the side the fingers curl toward."""
    import numpy as np
    W = F[20]
    n = _unit(np.cross(F[7] - W, F[19] - W))
    curl = np.mean([(F[t] - F[k]) @ n for t, k in ((4, 7), (8, 11), (12, 15), (16, 19))])
    return n if curl >= 0 else -n


def wrist_angles(F, elbow, shoulder):
    """flex (+ toward the palm), side (in the palm's plane) and turn (the palm about the forearm from the elbow's inside,
    + the way the forearm pronates; None for a straight arm) of the hand F at its wrist F[20], degrees."""
    import numpy as np
    W = F[20]
    a = _unit(W - elbow)
    pn = palm_normal(F)
    pn = _unit(pn - (pn @ a) * a)
    lat = np.cross(a, pn)
    h = _unit(F[15] - W)
    flex = float(np.degrees(np.arctan2(h @ pn, h @ a)))
    side = float(np.degrees(np.arctan2(h @ lat, h @ a)))
    up = shoulder - elbow
    up = up - (up @ a) * a
    turn = None
    if np.degrees(np.arccos(np.clip(_unit(elbow - shoulder) @ a, -1, 1))) > 20:
        fo = _unit(up)
        turn = float(np.degrees(np.arctan2(np.cross(fo, pn) @ a, fo @ pn)))
    return flex, side, turn


def wrist_past(flex, side, turn, right: bool) -> dict:
    """How far past each of a wrist's limits (WRIST), degrees (0 within); the turn's sign made the same for both hands,
    as SAM 3D Body's own arms have it (its left hands turn about +80, its right about -80)."""
    if turn is not None and right:
        turn = -turn
    return {k: 0.0 if v is None else max(0.0, WRIST[k][0] - v, v - WRIST[k][1]) for k, v in (("flex", flex), ("side", side), ("turn", turn))}


def _frame3(a, b):
    import numpy as np
    a = _unit(a)
    b = _unit(b - (b @ a) * a)
    return np.stack([a, b, np.cross(a, b)], axis=1)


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


def hands(rock: Rock, fr: dict, sam: dict | None, cam_R, m: float, size: float) -> dict:
    """Each hand's 21 points in the mesh's frame: SAM's hand carried by the turn that takes SAM's forearm and its elbow's
    inside onto the solved forearm and its inside (the shoulder's side where the arm is bent, else SAM's inside carried
    over), which keeps SAM's angles at the wrist; then, for a hand on a hold, turned about the wrist and its fingers
    curled so that the four fingertips touch the rock with nothing inside it, within the wrist's limits. {} without
    SAM's arms there."""
    import numpy as np
    from scipy.optimize import least_squares
    if not sam or not sam.get("arm") or not sam.get("hands"):
        return {}
    X = fr["X"]
    out = {}
    for hand, side, (s, e, w) in (("lh", "l", (5, 7, 9)), ("rh", "r", (6, 8, 10))):
        sh, el, wr, ol, fo = [np.asarray(p) @ cam_R for p in sam["arm"][side]]
        F = np.asarray(sam["hands"][hand]) @ cam_R
        a_s, b_s = _unit(wr - el), fo - ol
        a_l = _unit(X[w] - X[e])
        bent = np.degrees(np.arccos(np.clip(_unit(X[e] - X[s]) @ a_l, -1, 1)))
        b_l = X[s] - X[e] if bent > 20 else _carry(a_s, a_l) @ b_s
        T = _frame3(a_l, b_l) @ _frame3(a_s, b_s).T
        G = np.array([X[w] + T @ (p - F[-1]) * m * size for p in F])
        if hand in fr["contact"]:
            tips = [f[0] for f in FINGERS]

            def residuals(x, G=G, hand=hand, sh=X[s], el=X[e]):
                H = _hand_pose(G, x)
                return np.concatenate([8 * (rock.sdf(H[tips]) / m - TIP_R), 20 * np.maximum(0, BONE_R - rock.sdf(H[:20]) / m),
                                       TURN_W * x[:3], CURL_W * x[3:],
                                       WRIST_W * np.array(list(wrist_past(*wrist_angles(H, el, sh), hand == "rh").values()))])
            best = None
            for start in ([0.0] * 7, [0, 0, 0, .6, .6, .6, .6]):
                sol = least_squares(residuals, np.asarray(start, float), bounds=([-np.pi] * 3 + [-.5] * 4, [np.pi] * 3 + [2.2] * 4))
                if best is None or sol.cost < best.cost:
                    best = sol
            G = _hand_pose(G, best.x)
        out[hand] = G
    return out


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
        if t < FOOT_ON and top @ rock.normal((X[toe] + X[small]) / 2) < -.3:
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


# ---------------------------------------------------------------------------------------------- a go
def contacts_of(video: dict) -> dict:
    """Each limb's times on holds in a video of beta.json: {lh, rh, lf, rf: [(t0, t1)]}."""
    out: dict = {l: [] for l in ("lh", "rh", "lf", "rf")}
    for h in video.get("holds") or []:
        if h.get("off"):
            continue
        for c in h.get("contacts") or []:
            if c.get("limb") in out:
                out[c["limb"]].append((float(c["t0"]), float(c["t1"])))
    return out


def observe(rock: Rock, sam: "Sam | None", mesh_dir: Path, video: Path, go: dict, tmp: Path, progress=None) -> dict:
    """What a go's frames show, for solve(): beta's poses of it, each frame's own camera (video_camera()) and SAM's body
    (Sam.frame()), by str(round(t, 2)). The part on the GPU."""
    import cv2
    import numpy as np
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
    vcams, sams, n = {}, {}, 0
    begin = max(0.0, float(np.floor(go["t0"] * beta.FPS)) / beta.FPS)     # on beta's grid of frames: (i + 0.5) / FPS
    for t, path in beta.frames_from(video, tmp, begin, go["t1"] - begin + 1 / beta.FPS):
        f = min(frames, key=lambda x: abs(x["t"] - t))
        img = cv2.imread(str(path))
        path.unlink(missing_ok=True)
        if abs(f["t"] - t) > .5 / beta.FPS or img is None or f.get("ref") not in cams or not f.get("H"):
            continue
        k = str(round(f["t"], 2))
        vc = video_camera(rock, cams[f["ref"]], f, (img.shape[1], img.shape[0]))
        if vc:
            vcams[k] = vc
        if sam:
            got = sam.frame(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), f, vc["lens"]["params"][0] if vc else None)
            if got:
                sams[k] = got
        n += 1
        if progress:
            progress(n / len(frames))
    for d in tmp.glob("cut*"):
        shutil.rmtree(d, ignore_errors=True)
    return {"frames": frames, "cams": cams, "vcams": vcams, "sams": sams, "contacts": contacts_of(v), "sizing": poses}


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
    vcams, sams = seen["vcams"], seen["sams"]
    solved = solve(rock, seen["cams"], seen["frames"], vcams, sams, seen["contacts"], mpu, stature, log, seen.get("sizing"))
    m, out = 1 / mpu, []
    rd = lambda p: [round(float(c), 4) for c in p]  # noqa: E731
    for fr in solved["frames"]:
        if fr["X"] is None:
            continue
        k = str(round(fr["t"], 2))
        vc = vcams.get(k)
        hs = hands(rock, fr, sams.get(k), np.asarray(beta._rotation(vc["q"])) if vc else fr["view_R"], m, solved["size"])
        out.append({"t": round(fr["t"], 2), "X": {str(i): rd(p) for i, p in fr["X"].items()},
                    "hands": {h: [rd(p) for p in G] for h, G in hs.items()}, "contact": fr["contact"],
                    "foot": feet(rock, fr["X"], fr["contact"], m)})
    log(f"body: {go['url']} {go['t0']:.2f}-{go['t1']:.2f} s: {len(out)} of {len(seen['frames'])} frames, "
        f"{len(vcams)} with their own camera, {sum(1 for s in sams.values() if s.get('prior'))} with SAM's body; "
        f"the climber {solved['size']:.2f} of {stature[0]:.0f} cm")
    return {"version": VERSION, "url": go["url"], "t0": go["t0"], "t1": go["t1"], "sent": go.get("sent", False), "climb": go.get("climb"),
            "mpu": mpu, "size": round(solved["size"], 3), "height_cm": stature[0], "span_cm": stature[1], "fps": beta.FPS, "frames": out}


_FORKED: dict = {}      # what solving processes share with the one that forked them: the rock, the mesh's folder, the log


def _finish_forked(go: dict, seen: dict) -> tuple[dict, list[str]]:
    lines: list[str] = []
    return finish(_FORKED["rock"], _FORKED["mesh_dir"], go, seen, lines.append), lines


def make(mesh_dir: Path, videos: dict[str, Path], goes: list[dict], out: Path, weights: Path | None, log=print, report=None,
         device: str | None = None, procs: int | None = None) -> dict:
    """Bodies of goes (goes_wanted()'s, each with its key) into out/: a GO_FILE each, and FILE, what was made and what
    failed. First every frame of them on the GPU, in one turn of it (observe()), then the solves on the CPU, procs at
    once (finish()). videos: each go's video file, by url. weights: SAM 3D Body's (SAM_FILES); without them the bodies
    have no SAM to guide them (as a test's)."""
    import concurrent.futures
    import multiprocessing
    out.mkdir(parents=True, exist_ok=True)
    rock = Rock(mesh_dir)
    made, failed, seen = {}, {}, {}
    say = lambda go, e: (log(f"body: {go['url']} {go['t0']:.2f}-{go['t1']:.2f} s FAILED: {type(e).__name__}: {e}"),  # noqa: E731
                         failed.__setitem__(go["key"], f"{type(e).__name__}: {e}"[:300]))
    tmp = Path(tempfile.mkdtemp(prefix="body-"))
    try:
        def observe_all(sam):
            for n, go in enumerate(goes):
                try:
                    if not videos.get(go["url"]):
                        raise ValueError("its video wasn't sent")
                    seen[go["key"]] = observe(rock, sam, mesh_dir, videos[go["url"]], go, tmp,
                                              lambda f, n=n: report and report(.5 * (n + f) / len(goes)))
                except Exception as e:  # noqa: BLE001 - said, and the other goes still made
                    if "CUDA" in str(e) or type(e).__name__ == "OutOfMemoryError":
                        raise       # this machine's GPU, not the go: the job fails, and isn't kept as the go's failing
                    say(go, e)
        if weights:
            import gputurn
            import torch
            with gputurn.turn("SAM 3D Body", log):
                sam = Sam(weights, device or ("cuda" if torch.cuda.is_available() else "cpu"))
                observe_all(sam)
                del sam
        else:
            observe_all(None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    todo = [go for go in goes if go["key"] in seen]
    _FORKED.update(rock=rock, mesh_dir=mesh_dir)
    procs = max(1, min(len(todo), procs or min(4, os.cpu_count() or 1)))
    done = 0
    with concurrent.futures.ProcessPoolExecutor(procs, mp_context=multiprocessing.get_context("fork")) as pool:
        running = {pool.submit(_finish_forked, go, seen[go["key"]]): go for go in todo}
        for fut in concurrent.futures.as_completed(running):
            go = running[fut]
            try:
                got, lines = fut.result()
                for line in lines:
                    log(line)
                write_json(out / GO_FILE.format(key=go["key"]), {**got, "key": go["key"]})
                made[go["key"]] = {k: got[k] for k in ("url", "t0", "t1", "sent", "climb")} | {"frames": len(got["frames"])}
            except Exception as e:  # noqa: BLE001
                say(go, e)
            done += 1
            if report:
                report(.5 + .5 * done / len(todo))
    record = {"version": VERSION, "goes": made, "failed": failed, "made": time.time()}
    write_json(out / FILE, record)
    return record
