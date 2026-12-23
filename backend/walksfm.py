"""Where a walk's frames really were: the phone's tracking, put right by what the frames themselves show.

The phone's tracking has a walk's frames within some centimetres and a degree or two of where they were, and says
nothing of how the lens bends the picture (a Pixel 6's by 15 px at its edges). That's near enough to draw scenery far off
behind a rock, but a splat fitted to such places of anything near, as indoors, is a smear: a room's drew its held-back
frames at 18 dB (Dec 22, 2026), and at 30 once its frames were placed by their own features.

So the frames' features are matched (COLMAP's SIFT, each frame with those the tracking has near it and looking much the
same way, and those next in time), and their places adjusted together with the points they share (bundle adjustment),
starting from the tracking's: nothing has to be found from scratch, as COLMAP's own mappers would (its global mapper took
21 minutes for a walk's 1,000 frames and lost 15% of them in a bare corridor; this takes a few). The points come from
tracks of matched features, each triangulated from the places as they stand (triangulate()), over rounds from loose to
tight as the places get better.

That holds frames to each other only as far as the tracking had them nearly right. Where it had a stretch of them
somewhere else altogether (after it lost its place for a moment, or drifted along a bare corridor), the stretch agrees
with itself and nothing moves it: so after the first round each frame is placed again from the points that frames taken
well before or after it see (crosscheck(), PnP), and those that come out elsewhere are put there. What comes back is in
the tracking's own world still: the adjusted places are moved as one onto the tracked ones after each round, so that its
scale, its level and its middle stay.

A placing can be kept (save()) and a later fit of the same frames started from it (load()): two placings of one walk
have most frames a millimetre or two apart and a few of them centimetres, and a frame more or fewer placed changes
which frames the fit is scored by: between them that moves its score as much as its settings do. And placing is a third
of the time a fit takes.

    python3 backend/walksfm.py <a job's folder: task.json, scenery/> <work dir>     # needs COLMAP 4 and pycolmap
"""
from __future__ import annotations

import collections
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
VERSION = 1             # raised when place() would place a walk's frames otherwise: a placing kept from before (save()) is
                        # then made again, not fitted from again (load())
NEAR = 30               # each frame is matched with this many of those the tracking has nearest and looking most its way,
NEXT = 8                # and with this many taken next after it
NEAR_M, NEAR_DEG = 5.0, 80.0    # none further off than this, or turned further from it
FEATURES = 8192         # SIFT features a frame, at most
MAX_IMAGE_ID = 2147483647       # COLMAP's pair_id is this times the smaller image id, plus the larger
MIN_TRACK = 3           # a point is seen by at least this many frames
MIN_ANGLE_DEG = 1.5     # and from directions at least this far apart
# rounds of (how far in pixels a frame may see a point from where it's drawn and still count, whether the lens's middle is
# adjusted too): loose while the places are the tracking's own, tight once they've been adjusted
ROUNDS = ((60.0, False), (8.0, True), (4.0, True))
TIED = 40               # a frame seeing fewer points than this isn't placed by them: found again (relocate()), or left out
LOOSE = 8               # and one seeing fewer than this isn't adjusted at all
PNP_PX = 6.0            # how near a frame found again must draw the points it's found by
CHECK_BLOCK, CHECK_MARGIN = 20, 10      # frames are checked this many at a time, against those taken this many or more before or after
MOVED_M, MOVED_DEG = 0.15, 4.0          # a frame the others' points put further than this from where it is, is put there
JOIN_PX = 16.0          # the round after a stretch of tracking was moved as one onto the rest (recheck()) is this loose
ITERATIONS = (30, 30, 30)               # of each round's adjustment, at most
OFF_M = 0.5             # a frame the tracking has further than this from where its points put it had lost its place
# how far through place() each part of it ends, for its progress (a share of its time, roughly, on a GPU others use too):
# the frames' features found, their pairs matched, the points tracked through them, and the rounds of adjustment (the
# first counts as FIRST_ROUND of the others: its places are the furthest off)
FOUND, MATCHED, TRACKED, ADJUSTED = 0.40, 0.65, 0.68, 0.98
FIRST_ROUND = 3


def colmap_bin() -> str | None:
    return os.environ.get("COLMAP4_BIN") or shutil.which("colmap4") or shutil.which("colmap")


def unavailable() -> str | None:
    """Why frames can't be placed here, or None if they can."""
    if not colmap_bin():
        return "COLMAP isn't installed"
    try:
        import pycolmap  # noqa: F401
        import scipy  # noqa: F401
    except ImportError as e:
        return f"{e.name} isn't installed"
    return None


def near_pairs(centres, looks, near: int = NEAR, nxt: int = NEXT) -> list[tuple[int, int]]:
    """Which frames to match: each with those the tracking has nearest and looking most the same way, and those next
    in time. centres, looks: where each was and which way it looked, in order of time."""
    import numpy as np
    C, D = np.asarray(centres, float), np.asarray(looks, float)
    n, pairs = len(C), set()
    for i in range(n):
        d = np.linalg.norm(C - C[i], axis=1)
        ang = np.degrees(np.arccos(np.clip(D @ D[i], -1, 1)))
        score = d + ang / 30.0          # a metre off counts as 30 degrees round
        score[(d > NEAR_M) | (ang > NEAR_DEG)] = np.inf
        score[i] = np.inf
        for j in np.argsort(score)[:near]:
            if np.isfinite(score[j]):
                pairs.add((min(i, int(j)), max(i, int(j))))
        for j in range(i + 1, min(n, i + 1 + nxt)):
            pairs.add((i, j))
    return sorted(pairs)


def _run(cmd: list, log: Log, each: Callable[[str], None] | None = None) -> None:
    """Run a COLMAP command; each line it prints goes to `each` as it comes (how far it's got)."""
    t = time.time()
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    last: collections.deque = collections.deque(maxlen=30)
    for line in proc.stdout:
        last.append(line)
        if each:
            each(line)
    code = proc.wait()
    if code:
        raise RuntimeError(f"{cmd[1]} failed ({code}): {''.join(last)[-600:].strip()}")
    log(f"frames' places: {cmd[1]} took {time.time() - t:.0f} s")


def match(images: Path, names: list[str], K, size, pairs: list[tuple[int, int]], db: Path, log: Log, use_gpu: bool = True,
          progress: Callable[..., None] | None = None) -> None:
    """The frames' features, and their matches over these pairs, into a COLMAP database. progress(frac, detail, upto):
    how far that is through place(), by COLMAP's own count of the frames and blocks of pairs it's done."""
    import cores
    said = progress or (lambda *a, **k: None)

    def found(line: str) -> None:
        m = re.search(r"Processed file \[(\d+)/(\d+)\]", line)
        if m:
            said(FOUND * int(m[1]) / max(1, int(m[2])), f"finding what each frame shows: frame {m[1]}/{m[2]}")

    def matched(line: str) -> None:
        m = re.search(r"Processing block \[(\d+)/(\d+)\]", line)
        if m:       # said as a block of pairs begins: nothing more till the next
            k, n = int(m[1]), max(1, int(m[2]))
            said(FOUND + (MATCHED - FOUND) * (k - 1) / n, f"matching frames that saw the same things: pair {len(pairs) * (k - 1) // n}/{len(pairs)}",
                 FOUND + (MATCHED - FOUND) * k / n)
    colmap, work, threads = colmap_bin(), db.parent, str(cores.cpu_budget())     # COLMAP's own count is the machine's, whatever a container's quota
    (work / "names.txt").write_text("".join(n + "\n" for n in names))
    (work / "pairs.txt").write_text("".join(f"{names[a]} {names[b]}\n" for a, b in pairs))
    extract = [colmap, "feature_extractor", "--database_path", db, "--image_path", images, "--image_list_path", work / "names.txt",
               "--ImageReader.single_camera", "1", "--ImageReader.camera_model", "OPENCV",
               "--ImageReader.camera_params", f"{K[0][0]},{K[1][1]},{K[0][2]},{K[1][2]},0,0,0,0",
               "--FeatureExtraction.max_image_size", str(max(size)), "--SiftExtraction.max_num_features", str(FEATURES),
               "--FeatureExtraction.num_threads", threads]
    matching = [colmap, "matches_importer", "--database_path", db, "--match_list_path", work / "pairs.txt", "--match_type", "pairs",
                "--FeatureMatching.num_threads", threads]
    for cmd, flag, each in ((extract, "--FeatureExtraction.use_gpu", found), (matching, "--FeatureMatching.use_gpu", matched)):
        try:
            _run(cmd + [flag, "1" if use_gpu else "0"], log, each)
        except RuntimeError as e:
            if not use_gpu:
                raise
            log(f"frames' places: {cmd[1]} failed on the GPU ({str(e)[-200:]}): on the CPU")
            if cmd is extract:
                db.unlink(missing_ok=True)
            _run(cmd + [flag, "0"], log, each)


def read_db(db: Path, names: list[str]):
    """A COLMAP database's features and verified matches: each frame's keypoints (n, 2), in names' order, and
    [(frame, frame, the indices of their matched keypoints (m, 2))]."""
    import numpy as np
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        ids = {i: n for i, n in con.execute("SELECT image_id, name FROM images")}
        at = {n: k for k, n in enumerate(names)}
        kps = [np.zeros((0, 2), np.float32)] * len(names)
        for i, rows, cols, data in con.execute("SELECT image_id, rows, cols, data FROM keypoints"):
            if ids.get(i) in at and data:
                kps[at[ids[i]]] = np.frombuffer(data, np.float32).reshape(rows, cols)[:, :2].copy()
        pairs = []
        for pid, rows, data, config in con.execute("SELECT pair_id, rows, data, config FROM two_view_geometries WHERE rows > 0"):
            b = pid % MAX_IMAGE_ID
            a = (pid - b) // MAX_IMAGE_ID
            if config in (0, 1, 7) or ids.get(a) not in at or ids.get(b) not in at:     # undefined, degenerate, a watermark
                continue
            pairs.append((at[ids[a]], at[ids[b]], np.frombuffer(data, np.uint32).reshape(rows, 2).astype(np.int64)))
    finally:
        con.close()
    return kps, pairs


def tracks(kps: list, pairs: list, least: int = MIN_TRACK) -> dict:
    """Matched features joined into tracks, each a point seen by `least` frames or more, and by none twice (such a
    track has a wrong match in it). {track, frame, xy}: for each sighting, which track, which frame, and where in it."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    offs = np.concatenate([[0], np.cumsum([len(k) for k in kps])])
    if not pairs:
        return {"track": np.zeros(0, np.int64), "frame": np.zeros(0, np.int64), "xy": np.zeros((0, 2)), "n": 0}
    a = np.concatenate([offs[i] + m[:, 0] for i, _, m in pairs])
    b = np.concatenate([offs[j] + m[:, 1] for _, j, m in pairs])
    N = int(offs[-1])
    _, label = connected_components(coo_matrix((np.ones(len(a), bool), (a, b)), shape=(N, N)), directed=False)
    used = np.unique(np.concatenate([a, b]))
    lab = label[used].astype(np.int64)
    frame = np.searchsorted(offs, used, side="right") - 1
    order = np.argsort(lab, kind="stable")
    used, lab, frame = used[order], lab[order], frame[order]
    # a track's size, and whether it has a frame twice
    uniq, start, count = np.unique(lab, return_index=True, return_counts=True)
    key = lab * len(kps) + frame
    twice = np.zeros(len(uniq), bool)
    ku, kc = np.unique(key, return_counts=True)
    twice[np.searchsorted(uniq, np.unique(ku[kc > 1] // len(kps)))] = True
    good = (count >= least) & ~twice
    keep = np.repeat(good, count)
    track = np.repeat(np.cumsum(good) - 1, count)[keep]
    used, frame = used[keep], frame[keep]
    xy = np.concatenate(kps)[used].astype(float) if len(used) else np.zeros((0, 2))
    return {"track": track, "frame": frame, "xy": xy, "n": int(good.sum())}


def _rays(xy, K, dist):
    """Where each sighting looks, in its camera's own frame (unit vectors), the lens's bend taken out."""
    import cv2
    import numpy as np
    p = cv2.undistortPoints(np.asarray(xy, np.float64).reshape(-1, 1, 2), np.asarray(K, float), np.asarray(dist, float)).reshape(-1, 2)
    d = np.concatenate([p, np.ones((len(p), 1))], axis=1)
    return d / np.linalg.norm(d, axis=1, keepdims=True)


def _project(X, R, C, K, dist):
    """Where points (one a sighting) are drawn in their sightings' frames (R world to camera, C where each was): pixels,
    and how far in front of the camera."""
    import numpy as np
    Xc = np.einsum("nij,nj->ni", R, X - C)
    z = Xc[:, 2]
    x, y = Xc[:, 0] / np.where(z > 1e-9, z, 1e-9), Xc[:, 1] / np.where(z > 1e-9, z, 1e-9)
    k1, k2, p1, p2 = dist
    r2 = x * x + y * y
    radial = 1 + k1 * r2 + k2 * r2 * r2
    xd = x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
    yd = y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
    return np.stack([K[0][0] * xd + K[0][2], K[1][1] * yd + K[1][2]], axis=1), z


def _sums(t, values, n: int):
    """Rows of values (m, ...) added up by their track t (m): (n, ...). As np.add.at does, many times faster."""
    import numpy as np
    flat = values.reshape(len(values), -1)
    out = np.stack([np.bincount(t, weights=flat[:, k], minlength=n) for k in range(flat.shape[1])], axis=1)
    return out.reshape((n,) + values.shape[1:])


def triangulate(obs: dict, R, C, K, dist, max_px: float, placed=None, min_deg: float = MIN_ANGLE_DEG) -> dict:
    """Each track's point, from the frames' places as they stand: the point nearest all its sightings' lines of sight,
    found again without those that see it over max_px from where it'd be drawn, until they settle. R (n, 3, 3) world
    to camera, C (n, 3); placed: which frames' places count (all, if None).

    Returns:
        {X (tracks, 3), ok: which tracks have a point (MIN_TRACK sightings within max_px, from directions min_deg apart),
        inlier: which sightings count, err: each sighting's distance in pixels from where its point is drawn}.
    """
    import numpy as np
    t, f, n = obs["track"], obs["frame"], obs["n"]
    d = np.einsum("nji,nj->ni", R[f], _rays(obs["xy"], K, dist))      # lines of sight in the world
    o = C[f]
    M = np.eye(3)[None] - d[:, :, None] * d[:, None, :]
    Mo = np.einsum("nij,nj->ni", M, o)
    inlier = np.ones(len(t), bool) if placed is None else np.asarray(placed, bool)[f].copy()
    usable = inlier.copy()
    X = np.zeros((n, 3))
    err = np.full(len(t), np.inf)
    for _ in range(4):
        A, b = _sums(t[inlier], M[inlier], n), _sums(t[inlier], Mo[inlier], n)
        count = np.bincount(t[inlier], minlength=n)
        solvable = (count >= 2) & (np.abs(np.linalg.det(A)) > 1e-12)
        X[solvable] = np.linalg.solve(A[solvable], b[solvable][:, :, None])[:, :, 0]
        px, z = _project(X[t], R[f], C[f], K, dist)
        err = np.where(z > 0, np.linalg.norm(px - obs["xy"], axis=1), np.inf)
        new = usable & solvable[t] & (err < max_px)
        if (new == inlier).all():
            break
        inlier = new
    count = np.bincount(t[inlier], minlength=n)
    # from directions far enough apart: the sightings' lines of sight don't all but agree
    mean = _sums(t[inlier], d[inlier], n)
    spread = np.linalg.norm(mean, axis=1) / np.maximum(count, 1)
    ok = (count >= MIN_TRACK) & (spread < math.cos(math.radians(min_deg / 2))) & (np.linalg.norm(X, axis=1) < 1e4)
    inlier &= ok[t]
    return {"X": X, "ok": ok, "inlier": inlier, "err": err}


def write_model(path: Path, names: list[str], R, C, K, dist, size, obs: dict, tri: dict, placed) -> None:
    """A COLMAP text model of the frames placed, with the points and the sightings of them that count."""
    import numpy as np
    path.mkdir(parents=True, exist_ok=True)
    (path / "cameras.txt").write_text(f"1 OPENCV {size[0]} {size[1]} {K[0][0]:.6f} {K[1][1]:.6f} {K[0][2]:.6f} {K[1][2]:.6f} "
                                      + " ".join(f"{x:.8f}" for x in dist) + "\n")
    keep = tri["inlier"]
    t, f, xy = obs["track"][keep], obs["frame"][keep], obs["xy"][keep]
    order = np.lexsort((t, f))
    t, f, xy = t[order], f[order], xy[order]
    first = np.searchsorted(f, np.arange(len(names)))
    last = np.searchsorted(f, np.arange(len(names)), side="right")
    idx = np.arange(len(f)) - first[f]          # each sighting's number among its frame's
    with open(path / "images.txt", "w") as out:
        for i, name in enumerate(names):
            if not placed[i] or last[i] == first[i]:
                continue
            q = _quat(R[i])
            tv = -R[i] @ C[i]
            out.write(f"{i + 1} {q[0]:.12f} {q[1]:.12f} {q[2]:.12f} {q[3]:.12f} {tv[0]:.9f} {tv[1]:.9f} {tv[2]:.9f} 1 {name}\n")
            s = slice(first[i], last[i])
            out.write(" ".join(f"{x:.2f} {y:.2f} {p}" for (x, y), p in zip(xy[s], t[s] + 1)) + "\n")
    by = np.argsort(t, kind="stable")
    t2, f2, i2 = t[by], f[by], idx[by]
    start = np.searchsorted(t2, np.arange(obs["n"]))
    end = np.searchsorted(t2, np.arange(obs["n"]), side="right")
    X = tri["X"]
    with open(path / "points3D.txt", "w") as out:
        for k in np.flatnonzero(tri["ok"]):
            s = slice(start[k], end[k])
            out.write(f"{k + 1} {X[k, 0]:.9f} {X[k, 1]:.9f} {X[k, 2]:.9f} 128 128 128 0 "
                      + " ".join(f"{a + 1} {b}" for a, b in zip(f2[s], i2[s])) + "\n")


def _quat(R) -> list[float]:
    """COLMAP's quaternion (w, x, y, z) of a rotation matrix."""
    import numpy as np
    K = np.array([[R[0][0] - R[1][1] - R[2][2], 0, 0, 0], [R[0][1] + R[1][0], R[1][1] - R[0][0] - R[2][2], 0, 0],
                  [R[0][2] + R[2][0], R[1][2] + R[2][1], R[2][2] - R[0][0] - R[1][1], 0],
                  [R[2][1] - R[1][2], R[0][2] - R[2][0], R[1][0] - R[0][1], R[0][0] + R[1][1] + R[2][2]]]) / 3
    w, v = np.linalg.eigh(K)
    q = v[[3, 0, 1, 2], np.argmax(w)]
    return list(q if q[0] >= 0 else -q)


def adjust(model: Path, R, C, X, principal: bool, use_gpu: bool = True, iterations: int = 30):
    """Bundle adjustment of a model written by write_model(): the frames' places, the lens and the points together, with
    sightings far from where they're drawn counting little (a Cauchy loss: the tracks have some wrong matches).

    Returns:
        (R, C, K, dist, X) as adjusted: R, C and X the arrays given, changed for the frames and points in the model.
    """
    import numpy as np
    import pycolmap
    import cores
    rec = pycolmap.Reconstruction(str(model))
    opts = pycolmap.BundleAdjustmentOptions()
    opts.refine_focal_length = opts.refine_extra_params = True
    opts.refine_principal_point = principal
    opts.ceres.loss_function_type = pycolmap.LossFunctionType.CAUCHY
    opts.ceres.loss_function_scale = 2.0
    opts.ceres.use_gpu = use_gpu
    try:
        opts.ceres.solver_options.max_num_iterations = iterations
        opts.ceres.solver_options.num_threads = cores.cpu_budget()      # a container's quota, where it has one: 48 threads on 6 cores took twice as long
    except (AttributeError, TypeError):
        pass
    try:        # its own report of each round would go to the job's log, a dozen lines a time
        opts.print_summary = False
        pycolmap.logging.minloglevel = pycolmap.logging.Level.WARNING.value
    except (AttributeError, TypeError):
        pass
    pycolmap.bundle_adjustment(rec, opts)
    R, C, X = R.copy(), C.copy(), X.copy()
    for im in rec.images.values():
        cw = im.cam_from_world() if callable(im.cam_from_world) else im.cam_from_world
        R[im.image_id - 1] = cw.rotation.matrix()
        C[im.image_id - 1] = im.projection_center()
    for pid, p in rec.points3D.items():
        X[pid - 1] = p.xyz
    P = list(rec.cameras.values())[0].params
    return R, C, [[P[0], 0, P[2]], [0, P[1], P[3]], [0, 0, 1]], [float(x) for x in P[4:8]], X


def relocate(i: int, obs: dict, tri: dict, K, dist):
    """A frame found again from the points its features are tracked to (PnP with RANSAC): (R, C, how many points it
    then sees within PNP_PX), or None with too few."""
    import cv2
    import numpy as np
    mine = (obs["frame"] == i) & tri["ok"][obs["track"]]
    if mine.sum() < TIED:
        return None
    ok, rvec, tvec, inl = cv2.solvePnPRansac(tri["X"][obs["track"][mine]], obs["xy"][mine], np.asarray(K, float), np.asarray(dist, float),
                                             iterationsCount=2000, reprojectionError=PNP_PX, confidence=0.999, flags=cv2.SOLVEPNP_EPNP)
    if not ok or inl is None or len(inl) < TIED:
        return None
    X, xy = tri["X"][obs["track"][mine]][inl[:, 0]], obs["xy"][mine][inl[:, 0]]
    rvec, tvec = cv2.solvePnPRefineLM(X, xy, np.asarray(K, float), np.asarray(dist, float), rvec, tvec)
    R = cv2.Rodrigues(rvec)[0]
    return R, -R.T @ tvec.reshape(3), len(inl)


def crosscheck(obs: dict, R, C, K, dist, placed, tied, frames, px: float = 4.0) -> dict:
    """Frames placed again from the points that others see (PnP): frames that count as rightly placed (tied: which are of
    the stretches of tracking tied together so far), and that the tracking's own mistakes can't be shared with. For one of
    the tied themselves, that's those taken CHECK_MARGIN frames or more before or after it: its own neighbours agree with
    it wherever the tracking had them all, so they're no check on it. For a frame of another stretch (what came after
    the tracking lost its place for a moment), all of them: the tracking has it somewhere else from every one of them
    alike, the frame taken just before it too, and those are the ones it shares most with.

    Returns:
        {frame: (R, C, the points it's placed by)} for those of `frames` that share enough points with the others.
    """
    import numpy as np
    tied = np.asarray(tied, bool)
    others = tied & np.asarray(placed, bool)
    frames = np.asarray(frames, int)
    out = {}
    own = frames[tied[frames]]
    for b0 in range(0, len(own), CHECK_BLOCK):
        block = own[b0:b0 + CHECK_BLOCK]
        rest = others.copy()
        rest[max(0, block[0] - CHECK_MARGIN):block[-1] + 1 + CHECK_MARGIN] = False
        if rest.sum() < 3:
            continue
        tri = triangulate(obs, R, C, K, dist, px, rest)
        for i in map(int, block):
            got = relocate(i, obs, tri, K, dist)
            if got:
                out[i] = got
    apart = frames[~tied[frames]]
    if len(apart) and others.sum() >= 3:
        tri = triangulate(obs, R, C, K, dist, px, others)
        for i in map(int, apart):
            got = relocate(i, obs, tri, K, dist)
            if got:
                out[i] = got
    return out


def _apart(Ra, Ca, Rb, Cb) -> tuple[float, float]:
    """How far apart two places of a camera are: metres, and degrees of turn."""
    import numpy as np
    return float(np.linalg.norm(Ca - Cb)), float(np.degrees(np.arccos(np.clip((np.trace(Ra @ Rb.T) - 1) / 2, -1, 1))))


def _as_one(R, C, got: dict):
    """How a stretch of tracking sits in the others' world, by its frames that were placed from the others' points
    (crosscheck()'s): the turn and shift (Rg, tg: a frame at C, turned R, goes to Rg C + tg, turned R Rg') that most of
    them agree on to within MOVED_M, averaged over those that do, and how many they are. None unless 3 of them, and a
    third of them all, agree: then nothing says where the stretch is."""
    import numpy as np
    mine = sorted(got)
    if len(mine) < 3:
        return None
    Cm, Cg = C[mine], np.array([got[i][1] for i in mine])
    best = None
    for i in mine:
        Rg = got[i][0].T @ R[i]
        off = np.linalg.norm(Cm @ Rg.T + (got[i][1] - Rg @ C[i]) - Cg, axis=1)
        agree = off < MOVED_M
        key = (int(agree.sum()), -float(np.median(off)))
        if best is None or key > best[0]:
            best = (key, agree)
    agree = best[1]
    if agree.sum() < max(3, math.ceil(len(mine) / 3)):
        return None
    # their turns averaged (the rotation nearest their sum), then the shift that leaves their places nearest
    U, _, Vt = np.linalg.svd(sum(got[i][0].T @ R[i] for i, a in zip(mine, agree) if a))
    Rg = U @ np.diag([1.0, 1.0, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    return Rg, (Cg[agree] - Cm[agree] @ Rg.T).mean(axis=0), int(agree.sum())


def recheck(obs: dict, R, C, K, dist, placed, stretch, log: Log) -> tuple[set, dict]:
    """Frames put where the others' points have them (crosscheck()), where that's elsewhere: R, C and placed are changed
    in place.

    A stretch of tracking other than the longest (what came after the tracking lost its place for a moment: it's all
    somewhere else by the same turn and shift, and holds together, so the adjustment leaves it there) is first moved as
    one, by what its frames that could be checked agree on (_as_one()), so that those which couldn't go with them. The
    stretch taken nearest in time to those tied so far goes first, and once it's tied its frames are among those the
    next is checked against: what came after a second blink may share points with nothing but what came after the
    first. A stretch that can't be tied is left out, but for its frames that could be placed each by itself: the rest
    are wherever the tracking had them, and a splat fitted to them too draws the room twice.

    Returns:
        (the frames moved, {checked, moved, stretches: {stretch: metres moved}, untied: {stretch: frames left out}}).
    """
    import numpy as np
    main = np.bincount(stretch[placed]).argmax() if placed.any() else 0
    tied = stretch == main
    moved, note = set(), {"checked": 0, "stretches": {}, "untied": {}}

    def put(got: dict) -> None:
        note["checked"] += len(got)
        for i, g in got.items():
            m, deg = _apart(R[i], C[i], g[0], g[1])
            if not placed[i] or m > MOVED_M or deg > MOVED_DEG:
                R[i], C[i] = g[0], g[1]
                placed[i] = True
                moved.add(i)

    put(crosscheck(obs, R, C, K, dist, placed, tied, np.flatnonzero(tied)))
    left = [int(s_) for s_ in np.unique(stretch) if s_ != main]
    last: dict = {}
    while left:
        at = np.flatnonzero(tied)
        left.sort(key=lambda s_: int(np.abs(np.flatnonzero(stretch == s_)[:, None] - at[None]).min()))
        for s_ in left:
            where = np.flatnonzero(stretch == s_)
            last[s_] = got = crosscheck(obs, R, C, K, dist, placed, tied, where)
            how = _as_one(R, C, got)
            if how is None:
                continue
            Rg, tg, _ = how
            before = C[where].copy()
            C[where] = C[where] @ Rg.T + tg
            R[where] = R[where] @ Rg.T
            note["stretches"][s_] = round(float(np.median(np.linalg.norm(C[where] - before, axis=1))), 3)
            moved.update(int(i) for i in where)
            put(got)
            tied = tied | (stretch == s_)
            left.remove(s_)
            break
        else:
            break
    for s_ in left:
        put(last.get(s_, {}))
        out = np.array([i for i in np.flatnonzero(stretch == s_) if i not in last.get(s_, {})], int)
        note["untied"][s_] = int(placed[out].sum())
        placed[out] = False
    note["moved"] = len(moved)
    log(f"frames' places: {note['checked']} of {len(R)} frames checked against points the others see; {len(moved)} were elsewhere and are put there"
        + "".join(f"; the stretch after the tracking's blink {k} moved {v:.2f} m as one" for k, v in note["stretches"].items())
        + "".join(f"; {v} frames after the tracking's blink {k} share too little with the rest to be tied to it, and are left out"
                  for k, v in note["untied"].items() if v))
    return moved, note


def _similarity(X, Y):
    """The scale, turn and shift taking points X onto Y, by least squares (Umeyama)."""
    import numpy as np
    mx, my = X.mean(0), Y.mean(0)
    Xc, Yc = X - mx, Y - my
    U, S, Vt = np.linalg.svd(Yc.T @ Xc / len(X))
    D = np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))])
    Rm = U @ D @ Vt
    s = (S * np.diag(D)).sum() / (Xc ** 2).sum() * len(X)
    return s, Rm, my - s * Rm @ mx


def _onto(R, C, R0, C0, placed, stretch, found: set):
    """The places moved as one (scaled, turned and shifted) back onto the tracking's own world: by the frames that kept
    their place in it (of the longest stretch, and not found again elsewhere). Returns (R, C, the scale)."""
    import numpy as np
    main = np.bincount(stretch[placed]).argmax() if placed.any() else 0
    tracked = placed & (stretch == main)
    for i in found:
        tracked[i] = False
    if tracked.sum() < 3:
        return R, C, 1.0
    s, Rm, tm = _similarity(C[tracked], C0[tracked])
    for _ in range(5):
        off = np.linalg.norm(s * C[tracked] @ Rm.T + tm - C0[tracked], axis=1)
        near = off < max(2 * np.median(off), 0.02)
        if near.sum() < 3:
            break
        s, Rm, tm = _similarity(C[tracked][near], C0[tracked][near])
    return R @ Rm.T, s * C @ Rm.T + tm, float(s)


def place(images: Path, views: list[dict], work: Path, log: Log = print, use_gpu: bool = True, db: Path | None = None,
          progress: Callable[..., None] | None = None) -> dict:
    """A walk's frames placed by their own features, starting from where the tracking had them.

    Args:
        images: the folder of the frames. views: one a frame, in order of time: {name, viewmat (4x4, world to camera, as
            the tracking had it), K (3x3), size (w, h), stretch (which stretch of unbroken tracking it's of: 0 or absent,
            the first)}, all of one camera. work: a folder to work in.
        db: a COLMAP database of their features and matches made before, to use rather than make one (a trial's).
        progress: told how far it's got, as progress(frac, detail, upto): 0 to 1 of its time, roughly (FOUND...), what
            it's doing, and where it'll be when it next says, where that's a while off (a round of adjustment).

    Returns:
        {placed: {name: viewmat} as adjusted, in the same world; K, dist: the lens as adjusted (OpenCV's k1, k2, p1,
        p2); points (n, 3) and colours (n, 3; 0 to 1): the points the frames share, to start a splat from; left: the
        frames not placed; stats; made: when (a time)}.

    Raises:
        RuntimeError: it can't be done here (unavailable()), or too few frames share enough to go on.
    """
    import numpy as np
    why = unavailable()
    if why:
        raise RuntimeError(f"the frames can't be placed by their features: {why}")
    t0 = time.time()
    work.mkdir(parents=True, exist_ok=True)
    names = [v["name"] for v in views]
    n = len(names)
    vm = np.array([v["viewmat"] for v in views], float)
    R, t = vm[:, :3, :3].copy(), vm[:, :3, 3]
    C = -np.einsum("nji,nj->ni", R, t)
    R0, C0 = R.copy(), C.copy()
    stretch = np.array([int(v.get("stretch") or 0) for v in views])
    K, size = [list(map(float, r)) for r in views[0]["K"]], [int(x) for x in views[0]["size"]]
    dist = [0.0, 0.0, 0.0, 0.0]
    said = progress or (lambda *a, **k: None)
    if db is None:
        db = work / "frames.db"
        db.unlink(missing_ok=True)
        pairs = near_pairs(C, R[:, 2, :])
        log(f"frames' places: matching {len(pairs)} pairs of {n} frames, each with those the tracking has near it")
        said(0.0, f"finding what each frame shows: frame 0/{n}")
        match(images, names, K, size, pairs, db, log, use_gpu, said)
    said(MATCHED, "following the points the frames share", TRACKED)
    kps, matched = read_db(db, names)
    obs = tracks(kps, matched)
    del kps, matched
    if obs["n"] < 100:
        raise RuntimeError(f"the frames share only {obs['n']} points: too few to place them by")
    log(f"frames' places: {obs['n']} points tracked through {len(obs['track'])} sightings")
    placed = np.ones(n, bool)
    found = set()
    stats = {"rounds": []}
    rounds = [(px, principal, its) for (px, principal), its in zip(ROUNDS, ITERATIONS)]
    k = -1
    while k + 1 < len(rounds):
        k += 1
        max_px, principal, iterations = rounds[k]
        # the first round is the longest (FIRST_ROUND): the rest share what's left of the rounds' part alike
        spans = [FIRST_ROUND] + [1] * (len(rounds) - 1)
        at = lambda j: TRACKED + (ADJUSTED - TRACKED) * sum(spans[:j]) / sum(spans)  # noqa: E731
        said(at(k), f"adjusting where the frames were: round {k + 1}/{len(rounds)}", at(k + 1))
        tried = set()
        for _ in range(3):
            tri = triangulate(obs, R, C, K, dist, max_px, placed)
            seen = np.bincount(obs["frame"][tri["inlier"]], minlength=n)
            # frames the points don't hold: found again from them (once the points are worth finding a frame by), if
            # they share enough; one that sees next to none is left out of this round
            changed = False
            for i in map(int, np.flatnonzero(seen < TIED)):
                got = relocate(i, obs, tri, K, dist) if k and i not in tried else None
                tried.add(i)
                if got:
                    R[i], C[i] = got[0], got[1]
                    placed[i] = changed = True
                    found.add(i)
                elif placed[i] and seen[i] < LOOSE:
                    placed[i] = False
                    changed = True
            if not changed:
                break
        else:
            tri = triangulate(obs, R, C, K, dist, max_px, placed)
        if placed.sum() < 3 or tri["ok"].sum() < 50:
            raise RuntimeError(f"only {int(placed.sum())} frames share {int(tri['ok'].sum())} points: too few to place them by")
        model = work / f"round{k}"
        shutil.rmtree(model, ignore_errors=True)
        write_model(model, names, R, C, K, dist, size, obs, tri, placed)
        t1 = time.time()
        R, C, K, dist, X = adjust(model, R, C, tri["X"], principal, use_gpu, iterations)
        R, C, scale = _onto(R, C, R0, C0, placed, stretch, found)     # the adjustment is free to shrink or shift the lot
        stats["scale"] = round(stats.get("scale", 1.0) * scale, 5)
        if k == 0:
            moved, stats["check"] = recheck(obs, R, C, K, dist, placed, stretch, log)
            found |= moved
            if stats["check"]["stretches"]:     # a stretch moved as one is only about where it belongs: a looser round
                rounds.insert(1, (JOIN_PX, False, ITERATIONS[0]))       # next, for the points it shares with the rest to draw it in
        after = triangulate(obs, R, C, K, dist, max_px, placed)
        e = after["err"][after["inlier"]]
        stats["rounds"].append({"max_px": max_px, "points": int(tri["ok"].sum()), "sightings": int(tri["inlier"].sum()), "frames": int(placed.sum()),
                                "px_median": round(float(np.median(e)), 3) if len(e) else None, "seconds": round(time.time() - t1, 1)})
        log(f"frames' places: round {k + 1} of {len(rounds)}: {int(placed.sum())} frames and {int(tri['ok'].sum())} points adjusted in "
            f"{time.time() - t1:.0f} s; sightings then a median {np.median(e) if len(e) else float('nan'):.2f} px from where they're drawn")
    said(ADJUSTED, "the points' colours")
    tri = triangulate(obs, R, C, K, dist, ROUNDS[-1][0], placed)
    seen = np.bincount(obs["frame"][tri["inlier"]], minlength=n)
    placed &= seen >= TIED
    X = tri["X"]
    off = np.linalg.norm(C - C0, axis=1)
    turned = np.degrees(np.arccos(np.clip((np.einsum("nij,nij->n", R, R0) - 1) / 2, -1, 1)))
    out = {}
    for i in np.flatnonzero(placed):
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = R[i], -R[i] @ C[i]
        out[names[i]] = m.tolist()
    ok = tri["ok"]
    colours = _colours(images, names, obs, tri, ok)
    stats.update(frames=n, placed=int(placed.sum()), found_again=sorted(names[i] for i in found if placed[i]), points=int(ok.sum()),
                 off_m_median=round(float(np.median(off[placed])), 4), off_m_most=round(float(off[placed].max()), 3),
                 turned_deg_median=round(float(np.median(turned[placed])), 3), lost=int((off[placed] > OFF_M).sum()),
                 seen_median=int(np.median(seen[placed])), seconds=round(time.time() - t0, 1),
                 lens={"fx": round(K[0][0], 3), "fy": round(K[1][1], 3), "cx": round(K[0][2], 3), "cy": round(K[1][2], 3), "dist": [round(x, 6) for x in dist]})
    log(f"frames' places: {stats['placed']} of {n} frames placed by {stats['points']} points in {stats['seconds']:.0f} s; the tracking had them a "
        f"median {stats['off_m_median'] * 100:.1f} cm and {stats['turned_deg_median']:.2f} degrees from there"
        + (f"; {len(stats['found_again'])} it had lost found again" if stats["found_again"] else ""))
    return {"placed": out, "K": K, "dist": dist, "points": X[ok].astype(np.float32), "colours": colours,
            "left": [names[i] for i in np.flatnonzero(~placed)], "stats": stats, "made": time.time()}


def _colours(images: Path, names: list[str], obs: dict, tri: dict, ok):
    """Each point's colour (0 to 1), from one frame that sees it, read at half size."""
    import cv2
    import numpy as np
    first = np.full(obs["n"], -1)
    idx = np.flatnonzero(tri["inlier"])
    first[obs["track"][idx[::-1]]] = idx[::-1]       # each track's first sighting that counts
    first = first[ok]
    col = np.full((len(first), 3), 0.5, np.float32)
    f = obs["frame"][first]
    for i in np.unique(f):
        img = cv2.imread(str(images / names[i]), cv2.IMREAD_REDUCED_COLOR_2 | cv2.IMREAD_IGNORE_ORIENTATION)
        if img is None:
            continue
        mine = np.flatnonzero(f == i)
        xy = (obs["xy"][first[mine]] / 2).astype(int)
        x, y = np.clip(xy[:, 0], 0, img.shape[1] - 1), np.clip(xy[:, 1], 0, img.shape[0] - 1)
        col[mine] = img[y, x, ::-1] / 255.0
    return col


KEPT = ("version", "made", "names", "tracked", "stretch", "lens", "size", "placed", "viewmats", "K", "dist", "points", "colours", "stats")


def save(path: Path, got: dict, views: list[dict]) -> None:
    """Keep a placing (what place() returned of these views) in one file (.npz), with what it was made from: the frames
    in order, where the tracking had each, their stretches and the lens as the phone gave it. load() reads it."""
    import numpy as np
    names = [v["name"] for v in views]
    at = got["placed"]
    part = path.with_name(path.name + ".part.npz")
    np.savez_compressed(
        part, version=VERSION, made=float(got.get("made") or time.time()), names=np.array(names), tracked=np.array([v["viewmat"] for v in views], float),
        stretch=np.array([int(v.get("stretch") or 0) for v in views]), lens=np.array(views[0]["K"], float), size=np.array(views[0]["size"], int),
        placed=np.array([n in at for n in names]), viewmats=np.array([at[n] if n in at else np.eye(4) for n in names], float),
        K=np.array(got["K"], float), dist=np.array(got["dist"], float), points=np.asarray(got["points"], np.float32),
        colours=np.asarray(got["colours"], np.float32), stats=json.dumps(got["stats"]))
    os.replace(part, path)


def load(path: Path, views: list[dict]) -> dict:
    """A placing save() kept, as place() returned it, where it's of these very views as place() would place them now.

    Raises:
        ValueError: it can't be read, was placed before VERSION, or is of other frames than these: others by name or in
            another order, or the same with the tracking, its stretches or the lens read otherwise since. It says which.
    """
    import numpy as np
    try:
        with np.load(path, allow_pickle=False) as z:
            got = {k: z[k] for k in KEPT}
        version, made, stats = int(got["version"]), float(got["made"]), json.loads(str(got["stats"]))
    except Exception as e:  # noqa: BLE001 - whatever a file that isn't one of these fails by
        raise ValueError(f"it can't be read ({type(e).__name__}: {e})") from e
    if version != VERSION:
        raise ValueError(f"frames are placed otherwise now (as {VERSION}, these as {version})")
    names = [v["name"] for v in views]
    if [str(x) for x in got["names"]] != names:
        raise ValueError(f"it's of other frames ({len(got['names'])} then, {len(names)} now)")
    n = len(names)
    shapes = {"tracked": (n, 4, 4), "viewmats": (n, 4, 4), "placed": (n,), "stretch": (n,), "lens": (3, 3), "size": (2,), "K": (3, 3), "dist": (4,)}
    if (any(got[k].shape != shape for k, shape in shapes.items()) or got["points"].ndim != 2 or got["points"].shape[1] != 3
            or got["colours"].shape != got["points"].shape or not isinstance(stats, dict)):
        raise ValueError("it isn't whole")
    if not n or not np.allclose(got["tracked"], np.array([v["viewmat"] for v in views], float), rtol=0, atol=1e-6):
        raise ValueError("the tracking has its frames elsewhere now")
    if (got["stretch"] != np.array([int(v.get("stretch") or 0) for v in views])).any():
        raise ValueError("its stretches of tracking are counted otherwise now")
    if not np.allclose(got["lens"], np.array(views[0]["K"], float), rtol=0, atol=1e-3) or (got["size"] != np.array(views[0]["size"], int)).any():
        raise ValueError("its lens is read otherwise now")
    if not (np.isfinite(got["viewmats"]).all() and np.isfinite(got["K"]).all() and np.isfinite(got["dist"]).all() and np.isfinite(got["points"]).all()):
        raise ValueError("it isn't whole")
    placed = got["placed"].astype(bool)
    return {"placed": {names[i]: got["viewmats"][i].tolist() for i in np.flatnonzero(placed)}, "K": got["K"].tolist(), "dist": got["dist"].tolist(),
            "points": got["points"].astype(np.float32), "colours": got["colours"].astype(np.float32),
            "left": [names[i] for i in np.flatnonzero(~placed)], "stats": stats, "made": made}


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--db", type=Path, help="a COLMAP database of the frames' features and matches made before")
    a = ap.parse_args()
    task = json.loads((a.job / "task.json").read_text())
    views = [v for v in task["views"] if v.get("folder") == "scenery"]
    got = place(a.job / "scenery", views, a.work, db=a.db)
    (a.work / "placed.json").write_text(json.dumps({k: got[k] for k in ("placed", "K", "dist", "left", "stats")}))
    save(a.work / "placing.npz", got, views)
    print(json.dumps(got["stats"], indent=1))


if __name__ == "__main__":
    main()
