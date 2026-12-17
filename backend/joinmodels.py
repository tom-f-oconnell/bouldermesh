"""Models the mapper made apart, of one boulder, joined into one before the mesh is made.

The mapper leaves a boulder's photos as more than one model in two ways, and each has its join here. Both were worked
out on Vanishing Point (experiments/vpjoin, Dec 9, 2026), whose photos came out each way on different runs:

**Models that share photos** (merge_shared()). COLMAP's mapper may place a photo in a second model without joining the
two: an upload's walk came out as models of 324 and 68 photos with 20 in both. The two bend apart (moved rigidly
together, the shared photos' points stayed 1% of a photo off), so they're merged with COLMAP's own model_merger, which
joins the shared photos' tracks, and the whole is bundle-adjusted: each photo's points then fit as well as they did in
its own model, and the model's check of itself passes.

**Models with no photo in common, across a gap in distance** (join_pair()). COLMAP's matches tie photos only across
about a 3x gap in distance, so a boulder photographed close up and from afar comes out as two models: the close-ups in
one, the whole face in the other. The largest model (A) and the other (B) are joined where the photos allow:

1. A rough similarity between the two, from the database's matches between their photos: a 3D point taken in each
   model at every matched pixel (depth from the photo's own triangulated points nearby), and the similarity most of
   those pairs agree on (rough()).
   Photos the mapper placed in both models are ties as they are (shared_ties()), and with enough of them nothing
   more is looked for.
2. Else, for each photo of one model that sees the other's rock by that similarity, the other model's photos warped into its
   view as one picture (mosaic()), which closes the gap in distance, and that picture matched with the photo itself by
   ALIKED keypoints and LightGlue (Matcher: learned, and far better than SIFT across lighting and cameras, but no
   better across distance, hence the mosaic). The photo is then placed in the other model from the matches, each a
   pixel of the photo and a 3D point of the other model: a tie.
3. The similarity fitted to the ties and, where a dense cloud of B can be had, to A's points lying on B's surface
   (fit()): the ties pin it along the rock's face to a few pixels, the surface across it to millimetres, and neither
   alone is enough (ties alone left the surfaces 2 cm apart on Vanishing Point; the surface alone slides along a flat
   face).
4. What that came to judged (judge()): enough photos with enough ties, close to where they're expected, the fit
   steady when any one photo's ties are left out, and the surfaces together. Only then are the two written as one
   model (merge()), B moved rigidly into A's frame; else they're left apart, as before.

pipeline.reconstruct_colmap_openmvs() runs join() after the photos are placed, wherever the mapper made more than one
model; what happened goes beside the mesh as join.json. Both need pycolmap; the second also torch, torchvision and
the weights (fetched the first time). Where something is missing that join is skipped, and says so.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Callable

VERSION = 1
RECORD = "join.json"
ASIDE = "joined-from"       # in work/: the models a joined one was made from, as the mapper left them
JOINED = "joined"           # in sparse/: the joined model

PAIR_BASE = 2147483647      # COLMAP's pair id: PAIR_BASE * the lower image id + the higher
WATERMARK = 7               # its two-view configuration for an overlay's matches (pipeline.WATERMARK)

MODEL_LEAST = 6             # a model of fewer photos than this isn't tried
MODELS_MOST = 4             # how many other models are tried, largest first
PAIRS_LEAST = 30            # 3D pairs agreeing on the rough similarity for it to be tried
ROUGH_REACH = 0.05          # ... agreeing to within this share of A's size
SEEN_LEAST = 0.15           # of the other model's points in a photo's view for a mosaic of it to be made
TARGETS = 8                 # photos a mosaic is made for, each way, a round
ROUNDS = 2                  # mosaics made again from the similarity the first round's ties give, for photos it didn't place
TIES_LEAST = 30             # ties for a photo to count as placed
SPREAD_LEAST = 0.01         # ... spread over this share of its longer side (standard deviation)
FAR_MOST, TURN_MOST = 0.25, 20.0    # ... and placed within this share of its distance to the rock, and degrees, of where expected
SHARED_LEAST = 5            # photos both models place for COLMAP's own merge of them to be tried (merge_shared())
MERGE_TOLERANCE = 0.0625    # ... its tolerance of a point's reprojection as it merges, as a share of the longest photo (256 px
                            # of 4080: at its own 64, a third of Vanishing Point's points were dropped before the adjustment)
MERGE_ERROR_MOST = 1.3      # ... after which each photo's points must fit within this many times what they did before (median)
MERGE_POINTS_LEAST = 0.8    # ... with this share of the two models' points left at least
SHARED_MOST = 12            # photos both models place that are taken as ties (those with most points)
SHARED_ENOUGH = 4           # ... and with this many of them agreeing, no mosaics are made
PHOTOS_LEAST = 2            # photos with ties for a join, with the surface
PHOTOS_LEAST_ALONE = 3      # ... and without it
TURN_AGREE = 3.0            # degrees between the turns two tied photos give the models, for them to agree
TIE_ERROR_MOST = 0.005      # a photo's ties off by a median of this share of its longer side at most (10 px of a 1920 px
                            # frame: Vanishing Point's good join left its frames' ties 4-5 px off)
SURFACE_REACH = 0.012       # A's points within this share of B's size of B's cloud are on its surface (6 cm of 5 m)
SURFACE_SCALE = 0.0012      # the surface's residuals weighed against this share of B's size (6 mm of 5 m)
SURFACE_LEAST = 300         # of A's sampled points on B's surface for the surface to count
SURFACE_OFF_MOST = 0.005    # their median distance off it at most, as a share of B's size (Vanishing Point's good join: 0.22%)
SHIFT_MOST = 0.01           # the rock moves this share of B's size at most when any one photo's ties are left out (Vanishing
                            # Point's three tied frames: 0.3-0.7%, 1-2 cm, along the face, which the surface doesn't hold)
SAMPLE = 12000              # of A's points, for the surface and for what a similarity moves

Log = Callable[[str], None]


def enabled() -> bool:
    """Whether the step is on (JOIN_MODELS=0 turns it off)."""
    return os.environ.get("JOIN_MODELS", "1") != "0"


def _missing(names: tuple[str, ...]) -> str | None:
    for name in names:
        try:
            __import__(name)
        except Exception as e:      # noqa: BLE001 - a broken install fails in its own way
            return f"{name} isn't here ({type(e).__name__})"
    return None


def available() -> str | None:
    """Why models can't be joined here at all (a library both joins need is missing), or None where they can."""
    return _missing(("numpy", "scipy", "cv2", "pycolmap"))


def matcher_available() -> str | None:
    """Why models with no photo in common can't be joined here (the matcher's libraries), or None where they can."""
    return _missing(("torch", "torchvision"))


def could_join(models: dict | None, record: dict | None, tie_least: int = 15, tied_least: int = 2) -> int:
    """How many of a mesh's other models might be joined to the one it's made from, if it were made again: those of
    MODEL_LEAST photos or more that it doesn't place, tied_least of them sharing tie_least verified matches with photos
    it does (so that rough() has something to go on). None where the join has been tried on it (its join.json, at this
    VERSION, unless it was skipped for want of something on that machine): what it couldn't join then, it can't now.

    Args:
        models: the mesh's models.json (pipeline.write_models()).
        record: its join.json, if it has one.
    """
    if not models or not isinstance(models.get("left"), dict):
        return 0
    if record and (record.get("version") or 0) >= VERSION and not record.get("skipped"):
        return 0
    main = next((m for m in models.get("models") or [] if m.get("name") == models.get("main")), None)
    if main is None:
        return 0
    placed, n = set(main["photos"]), 0
    for m in models["models"]:
        if m is main:
            continue
        out = [x for x in m.get("photos") or [] if x not in placed]
        if len(out) >= MODEL_LEAST and sum(int((models["left"].get(x) or {}).get("inliers") or 0) >= tie_least for x in out) >= tied_least:
            n += 1
    return n


# --------------------------------------------------------------------------
# Similarities and models
# --------------------------------------------------------------------------

class Sim:
    """A similarity: X -> s * R @ X + t."""

    def __init__(self, s, R, t):
        import numpy as np
        self.s, self.R, self.t = float(s), np.asarray(R, float), np.asarray(t, float)

    def __call__(self, X):
        return self.s * (self.R @ X.T).T + self.t

    def inv(self) -> "Sim":
        return Sim(1.0 / self.s, self.R.T, -(self.R.T @ self.t) / self.s)

    def view(self, R, t):
        """A camera (R, t: its world to it) of the frame this similarity maps to, as one of the frame it maps from: its
        rotation and translation there (points come out scaled, which a projection doesn't see)."""
        return R @ self.R, (R @ self.t + t) / self.s

    def json(self) -> dict:
        return {"s": self.s, "R": self.R.tolist(), "t": self.t.tolist()}


def umeyama(P, Q) -> Sim | None:
    """The similarity that best takes points P (n, 3) to Q, or None if they don't span enough to say."""
    import numpy as np
    mp, mq = P.mean(0), Q.mean(0)
    Pc, Qc = P - mp, Q - mq
    var = (Pc ** 2).sum() / len(P)
    if var <= 0:
        return None
    U, D, Vt = np.linalg.svd(Qc.T @ Pc / len(P))
    S = np.diag([1, 1, np.sign(np.linalg.det(U @ Vt)) or 1.0])
    R = U @ S @ Vt
    s = float((D * np.diag(S)).sum() / var)
    if not np.isfinite(s) or s <= 0:
        return None
    return Sim(s, R, mq - s * R @ mp)


def pose(im):
    """A pycolmap image's rotation and translation (world to camera)."""
    import numpy as np
    T = im.cam_from_world() if callable(im.cam_from_world) else im.cam_from_world
    return T.rotation.matrix(), np.asarray(T.translation, float)


class Model:
    """A COLMAP model: its placed photos by name, its size, and a 3D point at any pixel of a placed photo."""

    def __init__(self, path: Path):
        import numpy as np
        import pycolmap
        self.path = Path(path)
        self.rec = pycolmap.Reconstruction(str(path))
        self.by = {self.rec.image(i).name: self.rec.image(i) for i in self.rec.reg_image_ids()}
        self._d: dict = {}
        self._own: dict = {}
        pts = np.array([p.xyz for p in self.rec.points3D.values()]) if len(self.rec.points3D) else np.zeros((0, 3))
        self.points = pts
        self.size = float(np.linalg.norm(np.percentile(pts, 95, 0) - np.percentile(pts, 5, 0))) if len(pts) >= 20 else 0.0

    def camera(self, name):
        return self.rec.camera(self.by[name].camera_id)

    def long(self, name) -> int:
        cam = self.camera(name)
        return max(cam.width, cam.height)

    def own(self, name):
        """A photo's triangulated points: (their keypoints' numbers, pixels (n, 2), 3D points (n, 3))."""
        import numpy as np
        if name not in self._own:
            im = self.by[name]
            idx = [i for i, p in enumerate(im.points2D) if p.has_point3D()]
            xy = np.array([im.points2D[i].xy for i in idx]).reshape(-1, 2)
            X = np.array([self.rec.point3D(im.points2D[i].point3D_id).xyz for i in idx]).reshape(-1, 3)
            self._own[name] = (np.array(idx, int), xy, X)
        return self._own[name]

    def _depths(self, name):
        if name not in self._d:
            import numpy as np
            from scipy.spatial import cKDTree
            R, t = pose(self.by[name])
            _, xy, X = self.own(name)
            z = (R @ X.T).T[:, 2] + t[2] if len(X) else np.zeros(0)
            self._d[name] = (cKDTree(xy) if len(xy) >= 4 else None, z, R, t, self.camera(name))
        return self._d[name]

    def at(self, name, xy, radius: float = 160.0, k: int = 4, spread: float = 1.25):
        """3D points at pixels xy (n, 2) of a placed photo, and which of them could be had: depth from the k nearest
        triangulated points of the photo, all within radius px (of a 4000 px photo: scaled for others) and agreeing to
        within spread."""
        import numpy as np
        tree, z, R, t, cam = self._depths(name)
        xy = np.asarray(xy, float).reshape(-1, 2)
        if tree is None or not len(xy):
            return np.zeros((len(xy), 3)), np.zeros(len(xy), bool)
        d, j = tree.query(xy, k=k)
        zz = z[j]
        ok = (d[:, -1] < radius * max(cam.width, cam.height) / 4000) & (zz.max(1) / np.maximum(zz.min(1), 1e-12) < spread) & (zz.min(1) > 0)
        w = 1.0 / np.maximum(d, 1.0)
        depth = (zz * w).sum(1) / w.sum(1)
        n = np.array([cam.cam_from_img(p) for p in xy]).reshape(len(xy), -1)[:, :2]
        Xc = np.column_stack([n * depth[:, None], depth])
        return (R.T @ (Xc - t).T).T, ok

    def project(self, name, X, R=None, t=None):
        """Points of this model's frame (or of a camera R, t given in their place) in a photo: pixels (n, 2), far off
        for those behind it, and which are in front."""
        import numpy as np
        if R is None:
            R, t = pose(self.by[name])
        Xc = (R @ np.asarray(X, float).T).T + t
        front = Xc[:, 2] > 1e-9
        uv = np.full((len(Xc), 2), -1e9)
        if front.any():
            uv[front] = self.camera(name).img_from_cam(Xc[front])
        return uv, front

    def good(self, least: int = 4, error: float = 1.5):
        """Its well-seen points: in least photos or more, off by under error px."""
        import numpy as np
        P = np.array([p.xyz for p in self.rec.points3D.values() if p.track.length() >= least and p.error < error])
        return P.reshape(-1, 3)


def place(x2, X3, cam, max_error: float = 6.0):
    """A camera from pixels and 3D points (PnP): (rotation, centre, inliers, inlier mask), or None."""
    import numpy as np
    import pycolmap
    if len(x2) < 8:
        return None
    opt = pycolmap.AbsolutePoseEstimationOptions()
    opt.ransac.max_error = max_error
    try:
        r = pycolmap.estimate_and_refine_absolute_pose(np.asarray(x2, float), np.asarray(X3, float), cam, opt)
    except Exception:   # noqa: BLE001 - a camera it can't place is one not placed
        return None
    if not r:
        return None
    R = r["cam_from_world"].rotation.matrix()
    return R, -R.T @ np.asarray(r["cam_from_world"].translation, float), int(r["num_inliers"]), np.asarray(r["inlier_mask"], bool)


# --------------------------------------------------------------------------
# 1. A rough similarity from the database's matches
# --------------------------------------------------------------------------

def pairs(a: Model, b: Model, db: Path):
    """3D points of the two models at the pixels the database's verified matches pair between their photos: (points in
    B (n, 3), in A (n, 3), which image pair each is of (n,), how many image pairs had matches). Where both pixels are
    triangulated points the points are those; else each is taken at its pixel's depth (Model.at())."""
    import numpy as np
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        ids = {n: i for i, n in con.execute("SELECT image_id, name FROM images")}
        ia = {ids[n]: n for n in a.by if n in ids and n not in b.by}
        ib = {ids[n]: n for n in b.by if n in ids and n not in a.by}
        kp: dict = {}

        def keys(i):
            if i not in kp:
                row = con.execute("SELECT rows, cols, data FROM keypoints WHERE image_id=?", (i,)).fetchone()
                kp[i] = np.frombuffer(row[2], np.float32).reshape(row[0], row[1])[:, :2].astype(float) if row and row[0] else np.zeros((0, 2))
            return kp[i]

        XB, XA, of, n_pairs = [], [], [], 0
        for pair, rows, data, config in con.execute("SELECT pair_id, rows, data, config FROM two_view_geometries WHERE rows >= 8"):
            if config == WATERMARK or data is None:
                continue
            i, j = pair // PAIR_BASE, pair % PAIR_BASE
            m = np.frombuffer(data, np.uint32).reshape(-1, 2).astype(int)
            if i in ia and j in ib:
                pa, pb, ma, mb = ia[i], ib[j], m[:, 0], m[:, 1]
            elif j in ia and i in ib:
                pa, pb, ma, mb = ia[j], ib[i], m[:, 1], m[:, 0]
            else:
                continue
            ka, kb = keys(ids[pa]), keys(ids[pb])
            keep = (ma < len(ka)) & (mb < len(kb))
            ma, mb = ma[keep], mb[keep]
            Xa, oka = a.at(pa, ka[ma])
            Xb, okb = b.at(pb, kb[mb])
            for model, name, mm, X, ok in ((a, pa, ma, Xa, oka), (b, pb, mb, Xb, okb)):     # its own points where it has them
                idx, _, own = model.own(name)
                where = {int(k): n for n, k in enumerate(idx)}
                for n, k in enumerate(mm):
                    if int(k) in where:
                        X[n], ok[n] = own[where[int(k)]], True
            ok = oka & okb
            if ok.any():
                XB.append(Xb[ok]); XA.append(Xa[ok]); of.append(np.full(int(ok.sum()), n_pairs)); n_pairs += 1     # noqa: E702
    finally:
        con.close()
    if not XB:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0, int), 0
    return np.concatenate(XB), np.concatenate(XA), np.concatenate(of), n_pairs


def shared(a: Model, b: Model):
    """3D points of the two models at the same keypoints of the photos both place: (points in B, in A)."""
    import numpy as np
    XB, XA = [], []
    for n in sorted(set(a.by) & set(b.by)):
        ia, _, Xa = a.own(n)
        ib, _, Xb = b.own(n)
        both, ka, kb = np.intersect1d(ia, ib, return_indices=True)
        if len(both):
            XA.append(Xa[ka]); XB.append(Xb[kb])    # noqa: E702
    if not XB:
        return np.zeros((0, 3)), np.zeros((0, 3))
    return np.concatenate(XB), np.concatenate(XA)


def rough(a: Model, b: Model, db: Path, rounds: int = 3000, seed: int = 0) -> tuple[Sim | None, dict]:
    """The similarity (B's frame to A's) that most of pairs()'s 3D pairs, and those of the photos both place, agree on
    to within ROUGH_REACH of A's size, and what it stands on: {pairs, image_pairs, agree, shared}."""
    import numpy as np
    XB, XA, of, n_pairs = pairs(a, b, db)
    SB, SA = shared(a, b)
    said = {"pairs": int(len(XB)), "image_pairs": int(n_pairs), "shared": int(len(SB)), "agree": 0}
    if len(SB):
        XB, XA = np.concatenate([SB, XB]), np.concatenate([SA, XA])
    if len(XB) < PAIRS_LEAST or a.size <= 0 or b.size <= 0:
        return None, said
    rng = np.random.default_rng(seed)
    reach, best, best_n = ROUGH_REACH * a.size, None, 0
    for _ in range(rounds):
        pick = rng.choice(len(XB), 3, replace=False)
        sim = umeyama(XB[pick], XA[pick])
        if sim is None or not 0.02 < sim.s * b.size / a.size < 50:
            continue
        n = int((np.linalg.norm(sim(XB) - XA, axis=1) < reach).sum())
        if n > best_n:
            best, best_n = sim, n
    if best is None:
        return None, said
    for tighter in (1.0, 0.6, 0.6):
        inl = np.linalg.norm(best(XB) - XA, axis=1) < reach * tighter
        if inl.sum() < 4:
            break
        again = umeyama(XB[inl], XA[inl])
        if again is None:
            break
        best = again
    said["agree"] = int((np.linalg.norm(best(XB) - XA, axis=1) < reach * 0.6).sum())
    return (best if said["agree"] >= PAIRS_LEAST else None), said


# --------------------------------------------------------------------------
# 2. Mosaics, matched with the photos they're made for
# --------------------------------------------------------------------------

def seen(src: Model, dst: Model, to_dst: Sim) -> list[tuple[str, float]]:
    """dst's photos by how much of src's points each has in view under the similarity (src's frame to dst's): [(photo,
    share)], most first, those of SEEN_LEAST or more."""
    import numpy as np
    pts = src.points[:: max(1, len(src.points) // 4000)]
    moved = to_dst(pts)
    out = []
    for n in dst.by:
        cam = dst.camera(n)
        uv, front = dst.project(n, moved)
        share = float((front & (uv[:, 0] >= 0) & (uv[:, 0] < cam.width) & (uv[:, 1] >= 0) & (uv[:, 1] < cam.height)).mean())
        if share >= SEEN_LEAST:
            out.append((n, share))
    return sorted(out, key=lambda x: (-x[1], x[0]))


def _read_small(path: Path, shrink: int):
    """A photo read at 1/shrink of its size (1, 2, 4 or 8: the JPEG decoder's own), and the shrink it came at."""
    import cv2
    flag = {1: cv2.IMREAD_COLOR, 2: cv2.IMREAD_REDUCED_COLOR_2, 4: cv2.IMREAD_REDUCED_COLOR_4, 8: cv2.IMREAD_REDUCED_COLOR_8}[shrink]
    return cv2.imread(str(path), flag)


def mosaic(src: Model, dst: Model, name: str, to_dst: Sim, images: Path):
    """src's photos warped into the view of dst's photo `name` under the similarity (src's frame to dst's), as one
    picture: each by the homography its own triangulated points give (one plane, so only within their hull), the one
    with most to say winning each pixel.

    Returns:
        (picture (h, w, 3), which source each pixel is of (h, w; -1 none), {source number: (its name, homography from
        the picture back to it)}, the photo's camera as src's frame has it (R, t)), or None where nothing of src's shows
        in it at no more than about its own scale.
    """
    import cv2
    import numpy as np
    cam = dst.camera(name)
    W, H = cam.width, cam.height
    Rv, tv = to_dst.view(*pose(dst.by[name]))
    forward = Rv.T @ np.array([0, 0, 1.0])
    canvas = np.zeros((H, W, 3), np.uint8)
    weight = np.zeros((H, W), np.float32)
    index = np.full((H, W), -1, np.int32)
    back: dict = {}
    for ci, c in enumerate(sorted(src.by)):
        _, xy, X = src.own(c)
        if len(xy) < 30:
            continue
        Rc, _ = pose(src.by[c])
        if (Rc.T @ np.array([0, 0, 1.0])) @ forward < np.cos(np.radians(75)):      # its rock doesn't face this camera
            continue
        q, front = dst.project(name, X, Rv, tv)
        if not front.all():
            continue
        if not ((q[:, 0] > -W * .2) & (q[:, 0] < W * 1.2) & (q[:, 1] > -H * .2) & (q[:, 1] < H * 1.2)).mean() > 0.5:
            continue
        Hm, inl = cv2.findHomography(xy.astype(np.float32), q.astype(np.float32), cv2.RANSAC, 2.0)
        if Hm is None or inl is None or inl.sum() < 0.5 * len(xy) or abs(Hm[2, 2]) < 1e-12:
            continue
        scale = float(np.sqrt(abs(np.linalg.det(Hm[:2, :2] / Hm[2, 2]))))      # picture px per source px
        if not 1e-4 < scale < 1.5:      # magnified much, it would only be blur: the other way round is for that
            continue
        scam = src.camera(c)
        shrink = max(s for s in (1, 2, 4, 8) if s <= max(1.0, 0.5 / scale))        # to about twice the picture's scale
        img = _read_small(images / c, shrink)
        if img is None:
            continue
        k = max(1, int(round(0.5 / (scale * shrink))))
        small = cv2.resize(img, (max(8, img.shape[1] // k), max(8, img.shape[0] // k)), interpolation=cv2.INTER_AREA) if k > 1 else img
        S = np.diag([scam.width / small.shape[1], scam.height / small.shape[0], 1.0])        # small px -> source px
        A = Hm @ S
        warped = cv2.warpPerspective(small, A, (W, H), flags=cv2.INTER_LINEAR)
        hull = cv2.convexHull((xy[inl.ravel() > 0] @ np.diag([small.shape[1] / scam.width, small.shape[0] / scam.height])).astype(np.float32))
        inside = np.zeros(small.shape[:2], np.uint8)
        cv2.fillConvexPoly(inside, hull.astype(np.int32), 255)
        feather = cv2.distanceTransform(inside, cv2.DIST_L2, 3)
        if feather.max() <= 0:
            continue
        wgt = cv2.warpPerspective(feather / feather.max(), A, (W, H), flags=cv2.INTER_LINEAR)
        win = wgt > weight
        if not win.any():
            continue
        canvas[win] = warped[win]
        weight[win] = wgt[win]
        index[win] = ci
        back[ci] = (c, np.linalg.inv(Hm))
    back = {ci: v for ci, v in back.items() if (index == ci).any()}
    if not back:
        return None
    return canvas, index, back, (Rv, tv)


def mosaic_points(src: Model, index, back: dict, px):
    """src's 3D points at pixels px (n, 2) of a mosaic, and which could be had."""
    import numpy as np
    H, W = index.shape
    px = np.asarray(px, float).reshape(-1, 2)
    at = index[np.clip(np.round(px[:, 1]).astype(int), 0, H - 1), np.clip(np.round(px[:, 0]).astype(int), 0, W - 1)]
    X, has = np.zeros((len(px), 3)), np.zeros(len(px), bool)
    for ci in np.unique(at[at >= 0]):
        sel = np.nonzero(at == ci)[0]
        name, Hb = back[int(ci)]
        q = (Hb @ np.column_stack([px[sel], np.ones(len(sel))]).T).T
        X[sel], has[sel] = src.at(name, q[:, :2] / q[:, 2:3])
    return X, has


class Matcher:
    """ALIKED keypoints and LightGlue matches between a mosaic and the photo it was made for, on the GPU where there's
    one to use. The weights are fetched the first time (about 50 MB), into the models cache."""

    def __init__(self, log: Log, gpu: bool = True, turn: Callable[[], object] | None = None):
        import contextlib
        import torch
        from vendor.lightglue import ALIKED, LightGlue
        try:
            from climbs.common import CACHE_DIR
            torch.hub.set_dir(str(CACHE_DIR.parent / "models"))
        except Exception:   # noqa: BLE001 - torch's own cache then
            pass
        self.device = "cuda" if gpu and torch.cuda.is_available() else "cpu"
        self.side = 1600        # the longest side a picture is looked at with: more where the GPU has the room
        if self.device == "cuda":
            try:
                free = torch.cuda.mem_get_info()[0] / 2 ** 20
            except Exception:   # noqa: BLE001 - can't tell: as if little
                free = 0
            if free < 2500:
                log(f"join: only {free:.0f} MB of GPU memory free: matching on the CPU")
                self.device = "cpu"
            else:
                self.side = 3200 if free >= 9000 else 2400 if free >= 5000 else 1600
        self.turn = turn if turn and self.device == "cuda" else contextlib.nullcontext     # held only while the GPU is used
        log(f"join: loading ALIKED and LightGlue (a 50 MB download the first time), on the {'GPU' if self.device == 'cuda' else 'CPU'}")
        self.extractor = ALIKED(max_num_keypoints=8192, detection_threshold=0.01).eval().to(self.device)
        self.matcher = LightGlue(features="aliked").eval().to(self.device)

    def _features(self, bgr, scale: float):
        import cv2
        from vendor.lightglue import numpy_image_to_torch
        k = min(scale, self.side / max(bgr.shape[:2]))
        img = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA) if abs(k - 1) > 1e-6 else bgr
        try:
            f = self.extractor.extract(numpy_image_to_torch(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).to(self.device), resize=None)
        except RuntimeError as e:       # the GPU ran out (it's shared): once more at half the size
            if "out of memory" not in str(e).lower() or self.side <= 1024:
                raise
            import torch
            torch.cuda.empty_cache()
            self.side = max(1024, self.side // 2)
            return self._features(bgr, scale)
        return f, k

    def match(self, picture, has, photo):
        """Matches between a mosaic (has: where it has anything) and its photo, twice over: against the whole photo,
        and against the photo near where the mosaic lies, both magnified as far as the mosaic needs to be 1024 px.

        Returns:
            [(pixels in the mosaic (n, 2), pixels in the photo (n, 2))], one for each way.
        """
        import numpy as np
        import torch
        from vendor.lightglue import rbd
        ys, xs = np.nonzero(has)
        x0, x1 = max(0, xs.min() - 8), min(picture.shape[1], xs.max() + 8)
        y0, y1 = max(0, ys.min() - 8), min(picture.shape[0], ys.max() + 8)
        crop = picture[y0:y1, x0:x1]
        up = max(1.0, 1024 / max(crop.shape[:2]))
        out = []
        for pad in (None, 250 * max(photo.shape[:2]) // 4000):
            if pad is None:
                rx0, ry0, sub, rs = 0, 0, photo, 1.0
            else:
                rx0, ry0 = max(0, x0 - pad), max(0, y0 - pad)
                sub, rs = photo[ry0:min(photo.shape[0], y1 + pad), rx0:min(photo.shape[1], x1 + pad)], up
            if min(sub.shape[:2]) < 16 or min(crop.shape[:2]) < 16:
                continue
            with self.turn(), torch.no_grad():
                fm, km_scale = self._features(crop, up)
                fr, kr_scale = self._features(sub, rs)
                km = fm["keypoints"][0].cpu().numpy() / km_scale + [x0, y0]
                ki = np.clip(np.round(km).astype(int), 0, [picture.shape[1] - 1, picture.shape[0] - 1])
                keep = torch.from_numpy(has[ki[:, 1], ki[:, 0]]).to(self.device)
                fm = {k: (v[:, keep] if v.ndim >= 2 and v.shape[1] == keep.shape[0] else v) for k, v in fm.items()}
                if fm["keypoints"].shape[1] < 8 or fr["keypoints"].shape[1] < 8:
                    continue
                m = rbd(self.matcher({"image0": fm, "image1": fr}))["matches"].cpu().numpy()
            km = fm["keypoints"][0].cpu().numpy() / km_scale + [x0, y0]
            kr = fr["keypoints"][0].cpu().numpy() / kr_scale + [rx0, ry0]
            out.append((km[m[:, 0]], kr[m[:, 1]]))
        return out


def tie_photo(src: Model, dst: Model, name: str, to_dst: Sim, images: Path, matcher) -> tuple[dict | None, str]:
    """dst's photo `name` placed in src from a mosaic of src's photos in its view: its ties, and what was found in words.

    Returns:
        ({photo, pixels (n, 2) in it, points (n, 3) of src's frame, inliers, of (matches), R, C (the camera it was placed
        as, in src's frame), own, other (3D points of its own model and of src at the pixels its own has depth for)}, or
        None if it couldn't be placed where the similarity expects it; a note for the log).
    """
    import cv2
    import numpy as np
    made = mosaic(src, dst, name, to_dst, images)
    if made is None:
        return None, "nothing of the other model's to show in it"
    picture, index, back, (Rv, tv) = made
    has = index >= 0
    if has.mean() < 0.01:
        return None, f"a mosaic of {len(back)} photo(s) over under 1% of it"
    photo = cv2.imread(str(images / name))
    if photo is None or photo.shape[:2] != picture.shape[:2]:
        return None, "the photo isn't the size its camera says"
    cam, long = dst.camera(name), dst.long(name)
    Cv = -Rv.T @ tv
    best, notes = None, []
    for km, kr in matcher.match(picture, has, photo):
        X, ok = mosaic_points(src, index, back, km)
        kr, X = kr[ok], X[ok]
        r = place(kr, X, cam, 6.0 * long / 4000) if len(kr) >= 8 else None
        if not r or r[2] < 12:
            notes.append(f"{len(kr)} matches, {r[2] if r else 0} fitting one camera")
            continue
        far = float(np.median(np.linalg.norm(X - Cv, axis=1)))
        turn = float(np.degrees(np.arccos(np.clip((np.trace(r[0].T @ Rv) - 1) / 2, -1, 1))))
        spread = float(np.linalg.norm(kr[r[3]].std(0)))
        off = float(np.linalg.norm(r[1] - Cv) / max(far, 1e-12))
        sane = off < FAR_MOST and turn < TURN_MOST and spread >= SPREAD_LEAST * long
        notes.append(f"{len(kr)} matches, {r[2]} fitting one camera {off:.0%} of its distance and {turn:.0f} degrees from expected"
                     + ("" if sane else ": not believed"))
        if sane and r[2] >= TIES_LEAST and (best is None or r[2] > best["inliers"]):
            own, has_own = dst.at(name, kr[r[3]])       # the same pixels' points in the photo's own model
            best = {"photo": name, "pixels": kr[r[3]], "points": X[r[3]], "inliers": r[2], "of": int(len(kr)), "R": r[0], "C": r[1],
                    "own": own[has_own], "other": X[r[3]][has_own]}
    return best, f"mosaic of {len(back)} photo(s) over {has.mean():.0%} of it; " + "; ".join(notes or ["too few keypoints"])


def shared_ties(a: Model, b: Model, seed: int = 0) -> list[dict]:
    """The photos both models place, as ties: the mapper may put a photo in a second model without joining the two
    (Vanishing Point's upload, placed again on Dec 9, came out as models of 324 and 68 photos with 20 in both). Each is
    its pixels with points in A and those points, against its camera in B; the SHARED_MOST with most points."""
    import numpy as np
    rng = np.random.default_rng(seed)
    out = []
    for n in sorted(set(a.by) & set(b.by)):
        ia, xy, Xa = a.own(n)
        ib, _, Xb = b.own(n)
        if len(xy) < TIES_LEAST:
            continue
        pick = rng.permutation(len(xy))[:600]
        _, ka, kb = np.intersect1d(ia, ib, return_indices=True)
        Ra, ta = pose(a.by[n])
        out.append({"in": "b", "photo": n, "pixels": xy[pick], "points": Xa[pick], "inliers": int(len(xy)), "of": int(len(xy)), "R": Ra,
                    "C": -Ra.T @ ta, "own": Xb[kb], "other": Xa[ka], "shared": True})
    return sorted(out, key=lambda t: -t["inliers"])[:SHARED_MOST]


# --------------------------------------------------------------------------
# 3. The similarity fitted to the ties and the surface
# --------------------------------------------------------------------------

def thin(cloud, cell: float):
    """A cloud's points averaged within cells of this size."""
    import numpy as np
    key = np.floor(cloud / cell).astype(np.int64)
    key -= key.min(0)
    span = key.max(0) + 1
    flat = (key[:, 0] * span[1] + key[:, 1]) * span[2] + key[:, 2]
    _, inv, counts = np.unique(flat, return_inverse=True, return_counts=True)
    out = np.zeros((len(counts), 3))
    np.add.at(out, inv, cloud)
    return out / counts[:, None]


class Fit:
    """The similarity (B's frame to A's) from ties and, with a cloud of B's, from A's points on B's surface.

    Args:
        a, b: the models.
        ties: [{"in": "a" or "b" (whose photo), photo, pixels (n, 2), points (n, 3) of the other model's frame}].
        start: where to begin.
        cloud: B's dense points (n, 3) in its frame, or None for the ties alone.
    """

    def __init__(self, a: Model, b: Model, ties: list[dict], start: Sim, cloud=None, seed: int = 0):
        import numpy as np
        from scipy.spatial import cKDTree
        self.a, self.b, self.ties, self.start = a, b, ties, start
        P = a.good()
        if len(P) < 2000:
            P = a.points
        self.P = P[np.random.default_rng(seed).permutation(len(P))[:SAMPLE]]
        self.unit = a.size or 1.0
        self.cloud = thin(np.asarray(cloud, float), SURFACE_REACH * b.size / 6) if cloud is not None and len(cloud) and b.size > 0 else None
        self.tree = cKDTree(self.cloud) if self.cloud is not None and len(self.cloud) >= 100 else None
        self._cams = {(t["in"], t["photo"]): ((a if t["in"] == "a" else b), *pose((a if t["in"] == "a" else b).by[t["photo"]])) for t in ties}

    def sim(self, p) -> Sim:
        import numpy as np
        from scipy.spatial.transform import Rotation
        return Sim(self.start.s * np.exp(p[0]), Rotation.from_rotvec(p[1:4]).as_matrix() @ self.start.R, self.start.t + np.asarray(p[4:7]) * self.unit)

    def tie_errors(self, p, tie: dict):
        """A tie's pixels off where its points land under the similarity: (n, 2), as shares of its photo's longer side."""
        model, R, t = self._cams[(tie["in"], tie["photo"])]
        sim = self.sim(p)
        X = sim(tie["points"]) if tie["in"] == "a" else sim.inv()(tie["points"])
        uv, _ = model.project(tie["photo"], X, R, t)
        return (uv - tie["pixels"]) / model.long(tie["photo"])

    def planes(self, p):
        """A's sampled points on B's surface under the similarity: (which, the plane each lies by: a point and normal)."""
        import numpy as np
        if self.tree is None:
            return np.zeros(0, int), np.zeros((0, 3)), np.zeros((0, 3))
        Q = self.sim(p).inv()(self.P)
        dd, j = self.tree.query(Q, k=12)
        near = dd[:, 0] < SURFACE_REACH * self.b.size
        nb = self.cloud[j[near]]
        c = nb.mean(1)
        _, S, Vt = np.linalg.svd(nb - c[:, None, :], full_matrices=False)
        flat = S[:, 2] / np.maximum(S[:, 1], 1e-12) < 0.3
        return np.flatnonzero(near)[flat], c[flat], Vt[:, 2, :][flat]

    def surface(self, p, planes):
        """A's points off B's surface along its normals, as shares of B's size."""
        idx, c, nrm = planes
        return ((self.sim(p).inv()(self.P[idx]) - c) * nrm).sum(1) / self.b.size

    def run(self, ties: list[dict] | None = None, surface: bool = True, rounds: int = 12, start=None):
        """The fit's parameters (sim() makes them a similarity), from these ties (all by default) and the surface, each
        photo's ties weighing as much as another's however many it has; from `start` (parameters) if given."""
        import numpy as np
        from scipy.optimize import least_squares
        ties = self.ties if ties is None else ties
        p = np.zeros(7) if start is None else np.array(start, float)
        each = np.mean([len(t["pixels"]) for t in ties])
        for _ in range(rounds):
            planes = self.planes(p) if surface else (np.zeros(0, int), None, None)
            n_ties = each * len(ties) * 2
            k = np.sqrt(n_ties / max(len(planes[0]), 1)) if len(planes[0]) else 0.0    # the two kinds weigh alike in all

            def res(q, planes=planes, k=k):
                out = [self.tie_errors(q, t).ravel() / (3.0 / 4000) * np.sqrt(each / len(t["pixels"])) for t in ties]
                if len(planes[0]):
                    out.append(k * self.surface(q, planes) / SURFACE_SCALE)
                return np.concatenate(out)
            r = least_squares(res, p, loss="soft_l1", f_scale=2.0, x_scale=[0.01] * 7)
            step, p = np.abs(r.x - p).max(), r.x
            if step < 1e-5 or not len(planes[0]):
                break
        return p

    def moved(self, p, q) -> float:
        """How far apart two fits put A's points in B's frame (median), as a share of B's size."""
        import numpy as np
        return float(np.median(np.linalg.norm(self.sim(p).inv()(self.P) - self.sim(q).inv()(self.P), axis=1)) / max(self.b.size, 1e-12))


def judge(fit: Fit, p, ties: list[dict]) -> tuple[str | None, dict]:
    """Whether a fit is good enough to join the models by: why not (None if it is), and its measures: {photos, ties,
    tie_error: {photo: median share of its longer side}, surface: {points, off (median share of B's size)} or None,
    held_out: {photo: {shift, tie_error}}}."""
    import numpy as np
    said: dict = {"photos": len(ties), "ties": int(sum(len(t["pixels"]) for t in ties)),
                  "tie_error": {t["photo"]: float(np.median(np.linalg.norm(fit.tie_errors(p, t), axis=1))) for t in ties}}
    planes = fit.planes(p)
    on = len(planes[0]) >= SURFACE_LEAST
    said["surface"] = {"points": int(len(planes[0])), "off": float(np.median(np.abs(fit.surface(p, planes))))} if len(planes[0]) else None
    if len(ties) < (PHOTOS_LEAST if on else PHOTOS_LEAST_ALONE):
        return (f"only {len(ties)} photo(s) could be tied to the other model, and it takes {PHOTOS_LEAST if on else PHOTOS_LEAST_ALONE}"
                + ("" if on else " where the two don't share enough surface to check by")), said
    worst = max(said["tie_error"].values())
    if worst > TIE_ERROR_MOST:
        return f"a photo's ties are off by {worst:.2%} of its size (over {TIE_ERROR_MOST:.2%})", said
    if on and said["surface"]["off"] > SURFACE_OFF_MOST:
        return f"the two surfaces are {said['surface']['off']:.2%} of the scene's size apart (over {SURFACE_OFF_MOST:.2%})", said
    said["held_out"] = {}
    for t in ties:
        q = fit.run([x for x in ties if x is not t], surface=on, start=p)
        said["held_out"][t["photo"]] = {"shift": fit.moved(p, q), "tie_error": float(np.median(np.linalg.norm(fit.tie_errors(q, t), axis=1)))}
    shift = max(h["shift"] for h in said["held_out"].values())
    if shift > SHIFT_MOST:
        return f"it isn't steady: without one photo's ties the rock moves {shift:.2%} of the scene's size (over {SHIFT_MOST:.2%})", said
    return None, said


def turn_of(tie: dict, a: Model, b: Model):
    """The rotation (B's frame to A's) one tied photo gives: its camera in its own model against the one it was placed
    as in the other."""
    own, _ = pose((a if tie["in"] == "a" else b).by[tie["photo"]])
    return own.T @ tie["R"] if tie["in"] == "a" else tie["R"].T @ own


def agreeing(ties: list[dict], a: Model, b: Model) -> list[dict]:
    """The tied photos that agree with the rest on how the models are turned (within TURN_AGREE of most of the others):
    a photo weakly placed in its own model ties well and still says something else. Of two that disagree neither is
    kept, as nothing says which is right."""
    import numpy as np
    if len(ties) < 2:
        return list(ties)
    R = [turn_of(t, a, b) for t in ties]
    ang = np.array([[np.degrees(np.arccos(np.clip((np.trace(x.T @ y) - 1) / 2, -1, 1))) for y in R] for x in R])
    return [t for i, t in enumerate(ties) if np.median(np.delete(ang[i], i)) <= TURN_AGREE]


def start_from(ties: list[dict], a: Model, b: Model) -> Sim | None:
    """The similarity (B's frame to A's) from the tied photos' 3D pairs: at each tie's pixel, the point of the photo's
    own model and the other model's. Rough in depth, but it needs no start, and one photo's are enough for a scale."""
    import numpy as np
    XB = np.concatenate([t["other"] if t["in"] == "a" else t["own"] for t in ties]) if ties else np.zeros((0, 3))
    XA = np.concatenate([t["own"] if t["in"] == "a" else t["other"] for t in ties]) if ties else np.zeros((0, 3))
    if len(XB) < 12:
        return None
    keep, sim = np.ones(len(XB), bool), None
    for _ in range(4):
        got = umeyama(XB[keep], XA[keep])
        if got is None:
            break
        sim = got
        d = np.linalg.norm(sim(XB) - XA, axis=1)
        keep = d <= max(2.5 * np.median(d[keep]), 1e-12)
        if keep.sum() < 12:
            break
    return sim


# --------------------------------------------------------------------------
# 4. Two models written as one
# --------------------------------------------------------------------------

def _lines(path: Path) -> list[str]:
    return [l for l in path.read_text().split("\n") if not l.startswith("#")]


def moved_points(lines: list[str], drop: set[int], shift: int) -> tuple[list[str], int]:
    """B's points (rows of its points3D.txt) as the joined model has them: numbered `shift` past A's, without their
    observations in B's photos that are left out (`drop`), and without the points seen in none but those. OpenMVS's
    InterfaceCOLMAP refuses a whole model at a point no photo sees, exiting 1 without a word: every tie join of a model
    sharing photos with the largest failed so (22ee93ced2a3, 4c88ec6f3e00 and fe94f2a870ae, Dec 11-17, 2026).

    Returns:
        (the rows kept, how many points were left out).
    """
    rows, unseen = [], 0
    for l in lines:
        if l:
            f = l.split()
            track = [(f[j], f[j + 1]) for j in range(8, len(f) - 1, 2) if int(f[j]) not in drop]
            if not track:
                unseen += 1
                continue
            rows.append(" ".join([str(int(f[0]) + shift)] + f[1:8] + [x for pair in track for x in pair]))
    return rows, unseen


def merge(a_path: Path, b_path: Path, sim: Sim, out: Path, db: Path | None, tmp: Path) -> dict:
    """Model B moved into A's frame by the similarity and both written to `out` as one model: B's points numbered past
    A's, its copy of any photo A places too left out (and its points seen in no other: moved_points()), and each camera
    both use given a number of its own for B's photos (each model refined that lens for itself), in the database too,
    so that the two agree.

    Returns:
        {photos, points, cameras_cloned: {B's camera: its new number}, dropped (photos of B's that A places), unseen
        (B's points seen only in those, left out)}.
    """
    import numpy as np
    import pycolmap
    A, B = pycolmap.Reconstruction(str(a_path)), pycolmap.Reconstruction(str(b_path))
    B.transform(pycolmap.Sim3d(sim.s, pycolmap.Rotation3d(sim.R), sim.t))
    shutil.rmtree(tmp, ignore_errors=True)
    for tag, rec in (("a", A), ("b", B)):
        (tmp / tag).mkdir(parents=True)
        rec.write_text(str(tmp / tag))
    (tmp / "ab").mkdir()
    in_a = {A.image(i).name for i in A.reg_image_ids()}
    drop = {i for i in B.images if B.image(i).name in in_a}
    used_b = {B.image(i).camera_id for i in B.reg_image_ids() if i not in drop}
    top = max([*A.cameras, *B.cameras])
    if db is not None:
        con = sqlite3.connect(db)
        try:
            top = max(top, *(r[0] or 0 for r in (con.execute("SELECT MAX(camera_id) FROM cameras").fetchone(),
                                                 con.execute("SELECT MAX(rig_id) FROM rigs").fetchone())))
        except sqlite3.Error:
            pass
        finally:
            con.close()
    clone = {c: top + 1 + n for n, c in enumerate(sorted(c for c in used_b if c in A.cameras))}
    cams = [l for l in _lines(tmp / "a" / "cameras.txt") if l]
    for l in _lines(tmp / "b" / "cameras.txt"):
        if l:
            f = l.split()
            c = int(f[0])
            if c in used_b and (c in clone or c not in A.cameras):
                f[0] = str(clone.get(c, c))
                cams.append(" ".join(f))
    (tmp / "ab" / "cameras.txt").write_text("\n".join(cams) + "\n")
    shift = max(A.points3D) + 1 if len(A.points3D) else 1
    la, lb = _lines(tmp / "a" / "images.txt"), _lines(tmp / "b" / "images.txt")
    for l in (la, lb):
        while l and l[-1] == "":
            l.pop()
    if len(la) % 2:
        la.append("")
    imgs = list(la)
    for k in range(0, len(lb), 2):
        f = lb[k].split(" ", 9)
        if int(f[0]) in drop:
            continue
        f[8] = str(clone.get(int(f[8]), int(f[8])))
        imgs.append(" ".join(f))
        p = (lb[k + 1] if k + 1 < len(lb) else "").split()
        for j in range(2, len(p), 3):
            if p[j] != "-1":
                p[j] = str(int(p[j]) + shift)
        imgs.append(" ".join(p))
    (tmp / "ab" / "images.txt").write_text("\n".join(imgs) + "\n")
    moved, unseen = moved_points(_lines(tmp / "b" / "points3D.txt"), drop, shift)
    pts = [l for l in _lines(tmp / "a" / "points3D.txt") if l] + moved
    (tmp / "ab" / "points3D.txt").write_text("\n".join(pts) + "\n")
    both = pycolmap.Reconstruction(str(tmp / "ab"))
    want = {A.image(i).name: A.image(i).projection_center() for i in A.reg_image_ids()}
    want.update({B.image(i).name: B.image(i).projection_center() for i in B.reg_image_ids() if i not in drop})
    got = {both.image(i).name: both.image(i).projection_center() for i in both.reg_image_ids()}
    if set(got) != set(want) or max(np.linalg.norm(got[n] - want[n]) for n in want) > 1e-6 * max(1.0, max(np.linalg.norm(v) for v in want.values())):
        raise RuntimeError("the joined model's cameras aren't where the two models' were")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    both.write_binary(str(out))
    if clone and db is not None:
        moved = {c: [i for i in B.reg_image_ids() if i not in drop and B.image(i).camera_id == c] for c in clone}
        con = sqlite3.connect(db)
        try:
            with con:
                for c, new in clone.items():
                    row = con.execute("SELECT model, width, height, params, prior_focal_length FROM cameras WHERE camera_id=?", (c,)).fetchone()
                    if not row:
                        continue
                    con.execute("INSERT INTO cameras (camera_id, model, width, height, params, prior_focal_length) VALUES (?,?,?,?,?,?)", (new, *row))
                    con.execute("INSERT INTO rigs (rig_id, ref_sensor_id, ref_sensor_type) VALUES (?,?,0)", (new, new))
                    for i in moved[c]:
                        con.execute("UPDATE images SET camera_id=? WHERE image_id=?", (new, i))
                        con.execute("UPDATE frames SET rig_id=? WHERE frame_id IN (SELECT frame_id FROM frame_data WHERE data_id=?)", (new, i))
                        con.execute("UPDATE frame_data SET sensor_id=? WHERE data_id=?", (new, i))
        finally:
            con.close()
    shutil.rmtree(tmp, ignore_errors=True)
    return {"photos": both.num_reg_images(), "points": both.num_points3D(), "cameras_cloned": {str(k): v for k, v in clone.items()},
            "dropped": sorted(B.image(i).name for i in drop), "unseen": unseen}


def photo_errors(rec) -> tuple[float, int]:
    """How far a model's photos' own points land from their pixels (the median over photos of each's median, px), and
    how many photos see under 15 of its points."""
    import numpy as np
    errs, few = [], 0
    for i in rec.reg_image_ids():
        im = rec.image(i)
        pts = [p for p in im.points2D if p.has_point3D()]
        if len(pts) < 15:
            few += 1
            continue
        pts = pts[:: max(1, len(pts) // 300)]
        R, t = pose(im)
        Xc = (R @ np.array([rec.point3D(p.point3D_id).xyz for p in pts]).T).T + t
        ok = Xc[:, 2] > 1e-9
        if ok.sum() >= 5:
            errs.append(float(np.median(np.linalg.norm(rec.camera(im.camera_id).img_from_cam(Xc[ok]) - np.array([p.xy for p in pts])[ok], axis=1))))
    return (float(np.median(errs)) if errs else float("nan")), few


def merge_shared(a_path: Path, b_path: Path, db: Path, out: Path, colmap: str, run: Callable[[list[str]], object],
                 threads: int = 1) -> tuple[bool, dict]:
    """Two models that share photos merged by COLMAP's model_merger (the shared photos' tracks joined) and
    bundle-adjusted whole, into `out`; kept only if every photo of both is in it, MERGE_POINTS_LEAST of their points are
    left, each photo's points fit within MERGE_ERROR_MOST of what they did, no more photos are left with few points,
    and the model's check of itself (modelcheck.py) passes or A's own didn't.

    Returns:
        (whether it's good, {photos, points, error (px, after), error_before, few, check, why (not good)}).
    """
    import pycolmap
    import incremental
    import modelcheck
    A, B = pycolmap.Reconstruction(str(a_path)), pycolmap.Reconstruction(str(b_path))
    names = {r.image(i).name for r in (A, B) for i in r.reg_image_ids()}
    (ea, fa), (eb, fb) = photo_errors(A), photo_errors(B)
    longest = max(max(c.width, c.height) for r in (A, B) for c in r.cameras.values())
    said: dict = {"error_before": [ea, eb]}
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    run([colmap, "model_merger", "--input_path1", str(b_path), "--input_path2", str(a_path), "--output_path", str(out),
         "--max_reproj_error", str(max(64, round(MERGE_TOLERANCE * longest)))])
    rec = pycolmap.Reconstruction(str(out))
    if {rec.image(i).name for i in rec.reg_image_ids()} != names:       # it writes the second model alone where it can't merge
        said["why"] = "COLMAP couldn't merge the two by the photos they share"
        return False, said
    ba = incremental._ba(incremental._options(max(1, threads)))
    pycolmap.bundle_adjustment(rec, ba)
    pycolmap.ObservationManager(rec).filter_all_points3D(4.0, 1.5)
    rec.write_binary(str(out))
    error, few = photo_errors(rec)
    said.update(photos=rec.num_reg_images(), points=rec.num_points3D(), error=error, few=few)
    if rec.num_points3D() < MERGE_POINTS_LEAST * (A.num_points3D() + B.num_points3D()):
        said["why"] = f"only {rec.num_points3D()} of the two models' {A.num_points3D() + B.num_points3D()} points are left"
    elif not error <= MERGE_ERROR_MOST * max(ea, eb):
        said["why"] = f"its photos' points are {error:.2f} px off, against {max(ea, eb):.2f} px in the models apart"
    elif few > fa + fb + 2:
        said["why"] = f"{few} photos are left seeing under 15 of its points ({fa + fb} before)"
    else:
        check = modelcheck.check(out, db)
        said["check"] = {"ok": check["ok"], "why": check["why"]}
        if not check["ok"] and modelcheck.check(a_path, db)["ok"]:
            said["why"] = f"merged, the model fails its own check ({check['why']})"
    return "why" not in said, said


# --------------------------------------------------------------------------
# The step
# --------------------------------------------------------------------------

def tie_models(a: Model, b: Model, start: Sim, images: Path, matcher, log: Log) -> tuple[list[dict], Sim]:
    """The ties between two models: the photos both place (shared_ties()), and unless SHARED_ENOUGH of those agree,
    from mosaics both ways, over ROUNDS rounds, the second from the similarity the first's ties give (start_from()).
    Returns (ties as Fit takes them, the similarity they were last sought from)."""
    sim, ties = start, {("b", t["photo"]): t for t in shared_ties(a, b)}
    if ties:
        agree = agreeing(list(ties.values()), a, b)
        log(f"join: {len(ties)} photo(s) are placed in both models, {len(agree)} of them agreeing on how the two are turned")
        sim = start_from(agree, a, b) or sim
        if len(agree) >= SHARED_ENOUGH:
            return list(ties.values()), sim
    for rnd in range(ROUNDS):
        found = 0
        for tag, src, dst, to_dst in (("b", a, b, sim.inv()), ("a", b, a, sim)):
            todo = [(n, share) for n, share in seen(src, dst, to_dst) if (tag, n) not in ties and n not in src.by][:TARGETS]
            for n, share in todo:
                tie, note = tie_photo(src, dst, n, to_dst, images, matcher)
                log(f"join: {n} sees {share:.0%} of the other model's points: {note}" + (f": tied by {tie['inliers']}" if tie else ""))
                if tie:
                    ties[(tag, n)] = {"in": tag, **tie}
                    found += 1
        if not ties or rnd + 1 == ROUNDS or not found:
            break
        sim = start_from(agreeing(list(ties.values()), a, b) or list(ties.values()), a, b) or sim
    return list(ties.values()), sim


def join_pair(a_path: Path, b_path: Path, db: Path, images: Path, matcher, cloud_of: Callable[[Path], object] | None,
              log: Log) -> tuple[Sim | None, dict]:
    """The similarity to join model B to model A by, or None where they can't be joined, and what was found:
    {rough, placed: [{photo, in, ties}], fit (judge()'s measures), why (not joined)}."""
    a, b = Model(a_path), Model(b_path)
    said: dict = {"photos": len(b.by)}
    start, said["rough"] = rough(a, b, db)
    if start is None:
        said["why"] = (f"the photos' matches don't say how the two lie: {said['rough']['pairs']} matched pixel(s) with a 3D point in both, "
                       f"{said['rough']['agree']} agreeing (it takes {PAIRS_LEAST})")
        return None, said
    log(f"join: {said['rough']['agree']} of {said['rough']['pairs'] + said['rough']['shared']} 3D pairs agree on how the two lie "
        f"(scale {start.s:.3f}): looking for ties")
    ties, sim = tie_models(a, b, start, images, matcher, log)
    said["placed"] = [{"photo": t["photo"], "in": t["in"], "ties": int(t["inliers"]), **({"shared": True} if t.get("shared") else {})} for t in ties]
    if not ties:
        said["why"] = "no photo of either could be tied to the other model"
        return None, said
    agree = agreeing(ties, a, b)
    if len(agree) < len(ties):
        log(f"join: {len(ties) - len(agree)} of the {len(ties)} tied photos turn the models another way than the rest: left out")
    said["agree"] = [t["photo"] for t in agree]
    if not agree:
        said["why"] = "the tied photos don't agree on how the models are turned"
        return None, said
    ties, sim = agree, start_from(agree, a, b) or sim
    cloud = None
    if cloud_of is not None and len(ties) >= PHOTOS_LEAST:
        try:
            cloud = cloud_of(b_path)
        except Exception as e:      # noqa: BLE001 - the ties alone then, held to more
            log(f"join: the smaller model's dense cloud couldn't be made ({type(e).__name__}: {e}): judged by its ties alone")
    import numpy as np
    fit = Fit(a, b, ties, sim, cloud)
    p = fit.run(start=fit.run(surface=False))       # the surface only once the ties have brought the two near
    # a photo whose ties stay far off whatever is fitted (its own camera is off in its model) is left out, once
    errs = {id(t): float(np.median(np.linalg.norm(fit.tie_errors(p, t), axis=1))) for t in ties}
    typical = float(np.median(list(errs.values())))
    keep = [t for t in ties if errs[id(t)] <= max(TIE_ERROR_MOST, 3 * typical)]
    if 0 < len(keep) < len(ties):
        log(f"join: {len(ties) - len(keep)} photo(s)' ties stay far off whatever is fitted: left out")
        ties = keep
        fit = Fit(a, b, ties, sim, cloud)
        p = fit.run(start=fit.run(surface=False))
    why, said["fit"] = judge(fit, p, ties)
    final = fit.sim(p)
    said["scale"] = final.s
    if why:
        said["why"] = why
        return None, said
    said["similarity"] = final.json()
    return final, said


def join(sparse: Path, db: Path, images: Path, work: Path, log: Log, cloud_of: Callable[[Path], object] | None = None,
         gpu: bool = True, turn: Callable[[], object] | None = None, colmap: str | None = None,
         run: Callable[[list[str]], object] | None = None, threads: int = 1) -> dict:
    """Join to the largest model in sparse/ each other one that can be (MODEL_LEAST photos or more, MODELS_MOST of
    them, largest first; each against what's joined so far), leaving sparse/joined in place of those joined (set aside
    in work/joined-from) and the rest as they were. One sharing SHARED_LEAST photos with it is merged by COLMAP and
    adjusted (merge_shared()); else, or if that's no good, it's tied across the gap and moved rigidly (join_pair()),
    unless the largest places every photo of it already: merge() would add none of its photos, nor so its points.

    Args:
        cloud_of: gives a model's dense points (n, 3) in its own frame, or None if it can't: for the surfaces' fit.
        turn: makes a context manager to hold while the matcher uses the GPU, if any.
        colmap, run: COLMAP's binary and what runs a command of it, for merge_shared(); without them it isn't tried.
        threads: for the bundle adjustment.

    Returns:
        What happened, also written to work/join.json: {version, seconds, models: [{name, photos, joined, how
        ("shared" or "ties"), why, ...}], joined: [names], skipped (why nothing was tried)}.
    """
    began = time.time()
    record: dict = {"version": VERSION, "models": [], "joined": []}

    def done() -> dict:
        record["seconds"] = round(time.time() - began, 1)
        (work / RECORD).write_text(json.dumps(record, indent=1))
        return record

    restore(sparse, work)
    sizes = []
    for m in sorted(sparse.iterdir()) if sparse.exists() else []:
        if (m / "images.bin").exists():
            with open(m / "images.bin", "rb") as f:
                sizes.append((int.from_bytes(f.read(8), "little"), m))
    sizes.sort(key=lambda x: (-x[0], x[1].name))
    others = [(n, m) for n, m in sizes[1:] if n >= MODEL_LEAST][:MODELS_MOST]
    if not others:
        record["skipped"] = "one model only" if len(sizes) < 2 else f"no other model of {MODEL_LEAST} photos or more"
        return done()
    why = available()
    if why:
        record["skipped"] = why
        log(f"join: the mapper made {len(sizes)} models, which can't be joined here: {why}")
        return done()
    main = sizes[0][1]
    log(f"join: the mapper made {len(sizes)} models: trying to join {', '.join(str(n) for n, _ in others)} photo(s) to the largest's {sizes[0][0]}")
    matcher: list = []      # loaded when first needed

    def swap(m: Path, merged: Path) -> None:
        """The merged model in place of main and m, which are set aside."""
        nonlocal main
        aside = work / ASIDE
        aside.mkdir(exist_ok=True)
        for src in (main, m):
            if src.name != JOINED:
                src.rename(aside / src.name)
            else:
                shutil.rmtree(src)
        merged.rename(sparse / JOINED)
        main = sparse / JOINED

    for n, m in others:
        entry: dict = {"name": m.name, "photos": n, "joined": False}
        record["models"].append(entry)
        try:
            ours, theirs = _names(main), _names(m)
            both = len(ours & theirs)
            if both >= SHARED_LEAST and colmap and run:
                log(f"join: the model of {n} photos shares {both} with the largest: merging them by those, and adjusting the whole")
                good, said = merge_shared(main, m, db, work / "join-merged", colmap, run, threads)
                entry["shared"] = {"photos": both, **said}
                if good:
                    swap(m, work / "join-merged")
                    entry.update(joined=True, how="shared")
                    record["joined"].append(m.name)
                    log(f"join: the model of {n} photos merged with the largest by the {both} photos they share: its photos' points are "
                        f"{said['error']:.2f} px off after adjusting ({max(said['error_before']):.2f} before, apart); now {said['photos']} photos "
                        "in one model")
                    continue
                log(f"join: merging by the shared photos was no good ({said['why']})"
                    + (": trying to tie the two as they are" if theirs - ours else ""))
                shutil.rmtree(work / "join-merged", ignore_errors=True)
            if not theirs - ours:
                entry["why"] = "the largest places every photo of it already: tied as it is, it would add none"
                log(f"join: the model of {n} photos is left apart: {entry['why']}")
                continue
            why = matcher_available()
            if why:
                entry["why"] = f"the matcher can't run here: {why}"
                log(f"join: the model of {n} photos is left apart: {entry['why']}")
                continue
            if not matcher:
                matcher.append(Matcher(log, gpu, turn))
            sim, said = join_pair(main, m, db, images, matcher[0], cloud_of, log)
            entry.update(said)
            if sim is None:
                log(f"join: the model of {n} photos is left apart: {said.get('why')}")
                continue
            merged = merge(main, m, sim, work / "join-merged", db, work / "join-tmp")
            swap(m, work / "join-merged")
            entry.update(joined=True, how="ties", merged=merged)
            record["joined"].append(m.name)
            fit = said["fit"]
            log(f"join: the model of {n} photos joined to the largest: {fit['photos']} photo(s) tied by {fit['ties']} points, off a median "
                f"{max(fit['tie_error'].values()):.2%} of the photo's size at worst"
                + (f"; {fit['surface']['points']} of the largest's points lie {fit['surface']['off']:.2%} of the scene's size off the other's "
                   "surface" if fit.get("surface") else "") + f"; now {merged['photos']} photos in one model")
        except Exception as e:      # noqa: BLE001 - whatever goes wrong, the models are as they were
            entry["why"] = f"{type(e).__name__}: {e}"
            log(f"join: the model of {n} photos is left apart: joining it failed ({type(e).__name__}: {e})")
            shutil.rmtree(work / "join-merged", ignore_errors=True)
    return done()


def _names(model: Path) -> set[str]:
    """The photos a model places, from its images.bin (orientation.read_cameras())."""
    import orientation
    return {c["name"] for c in orientation.read_cameras(model)}


def restore(sparse: Path, work: Path) -> None:
    """Put back the models an interrupted join had set aside, and drop the joined one made of them: the step starts
    over from what the mapper made."""
    aside = work / ASIDE
    if aside.is_dir():
        if (sparse / JOINED).is_dir():      # else the mapper has run again since, and what's aside is a run before's
            shutil.rmtree(sparse / JOINED)
            for m in sorted(aside.iterdir()):
                if not (sparse / m.name).exists():
                    m.rename(sparse / m.name)
        shutil.rmtree(aside, ignore_errors=True)
    shutil.rmtree(work / "join-merged", ignore_errors=True)
    shutil.rmtree(work / "join-tmp", ignore_errors=True)
