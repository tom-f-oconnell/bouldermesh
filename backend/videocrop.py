"""Uploaded videos cropped around the climber, where they're small in the frame: a lead climb filmed from the ground,
say (Taylor on Johnny can't lead, Dec 5, 2026: the climber a sixth of the frame's height), compared with the view
following the video's camera.

The crop is a window of the video's own shape at one size through the whole video, so the player's box stays as it is,
its middle following the climber found by beta (beta_poses.json, two frames a second) smoothly: gaps filled in
between, a second's smoothing, then nudged so the climber stays inside, and smoothed again. videostream.py makes the
cropped renditions beside the whole ones; the viewer plays them, and following the video's camera narrows the view
to the window's part of the frame (bodyLook()).

    plan(frames, w, h)  the crop for a video of w x h (as shown) from beta's frames of it, or None where it's not worth it
    filter(p, w, h)     ffmpeg's crop filter for that plan
"""
from __future__ import annotations

import hashlib
import json
import math

VERSION = 1
KP_MIN = 0.3            # keypoints scored below this aren't counted in the climber's box
MAIN_SHARE = 0.6        # frames of someone picked as the climber less than this share as often as the one picked most are left out
LEAST_KP = 5            # a frame with fewer than this counted has no box
LEAST_FRAMES = 6        # a video with fewer frames with a box isn't cropped
MARGIN = 1.8            # the window this many times the climber's box (its 90th percentile, height or width)
WORTH = 0.6             # cropped only where the window is at most this share of the frame (a 1.7x zoom or more)
SMALLEST = 0.25         # nor narrower than this share of it (4x)
LEAST_PX = 240          # nor than this many of the source's pixels on its short side (no blurrier than that)
STEP = 0.5              # seconds between the plan's keys
SMOOTH_S = 1.0          # the centre's smoothing (a Gaussian's sigma, seconds)
POSE_HEIGHT = 720       # beta's frames are scaled to this height at most (beta.frames_from())


def _boxes(frames: list[dict], w: int, h: int) -> list[tuple[float, float, float, float, float]]:
    """Each frame's climber as (t, x0, y0, x1, y1), as shares of the frame's width and height."""
    ph = min(POSE_HEIGHT, h)
    pw = 2 * round(w * ph / h / 2)
    count = {}
    for f in frames:
        count[f.get("who")] = count.get(f.get("who"), 0) + 1
    # beta's pick of the climber can stray to someone else for a while (TS_Climb_-_3 on Johnny: the belayer for 27 s
    # of 76): those seen far less than whoever was seen most are left out
    most = max(count.values(), default=0)
    out = []
    for f in frames:
        if count[f.get("who")] < MAIN_SHARE * most:
            continue
        pts = [p for p, s in zip(f.get("kp") or [], f.get("sc") or []) if s >= KP_MIN and p]
        if len(pts) < LEAST_KP:
            continue
        xs, ys = [p[0] / pw for p in pts], [p[1] / ph for p in pts]
        out.append((float(f["t"]), min(xs), min(ys), max(xs), max(ys)))
    return sorted(out)


def _smooth(ts: list[float], vs: list[float], sigma: float) -> list[float]:
    out = []
    for t in ts:
        ws = [math.exp(-0.5 * ((u - t) / sigma) ** 2) for u in ts]
        out.append(sum(w * v for w, v in zip(ws, vs)) / sum(ws))
    return out


def plan(frames: list[dict], w: int, h: int) -> dict | None:
    """The crop of a w x h video (as shown) from beta's frames of it (beta_poses.json's {t, kp, sc}), or None where the
    climber's big enough in the frame already (or too seldom found): {v, f, keys: [[t, cx, cy]]}, f the window's
    share of the frame's width and height, the keys its middle every STEP seconds as shares of them, from the first
    frame with the climber to the last (held before and after)."""
    bs = _boxes(frames, w, h)
    if len(bs) < LEAST_FRAMES:
        return None
    need = sorted(max(b[3] - b[1], b[4] - b[2]) for b in bs)
    f = max(need[min(len(need) - 1, int(0.9 * len(need)))] * MARGIN, SMALLEST, LEAST_PX / min(w, h))
    if f > WORTH:
        return None
    lo, hi = f / 2, 1 - f / 2
    t0, t1 = bs[0][0], bs[-1][0]
    ts = [t0 + STEP * i for i in range(int((t1 - t0) / STEP) + 1)]

    def at(t, k):   # the boxes' middles, between frames in a straight line
        j = next((i for i, b in enumerate(bs) if b[0] >= t), len(bs) - 1)
        a, b = bs[max(0, j - 1)], bs[j]
        m = lambda x: (x[k] + x[k + 2]) / 2
        if b[0] <= a[0] or t >= b[0]:
            return m(b)
        u = max(0.0, (t - a[0]) / (b[0] - a[0]))
        return m(a) * (1 - u) + m(b) * u

    def box(t):     # the frame's box nearest t
        return min(bs, key=lambda b: abs(b[0] - t))

    cx = _smooth(ts, [at(t, 1) for t in ts], SMOOTH_S)
    cy = _smooth(ts, [at(t, 2) for t in ts], SMOOTH_S)
    for c, k in ((cx, 1), (cy, 2)):     # the climber kept inside: the window moved as little as that takes
        for i, t in enumerate(ts):
            b = box(t)
            if abs(b[0] - t) <= STEP:
                c[i] = min(max(c[i], b[k + 2] - f / 2 + 0.02), b[k] + f / 2 - 0.02)
    cx, cy = _smooth(ts, cx, SMOOTH_S / 2), _smooth(ts, cy, SMOOTH_S / 2)
    keys = [[round(t, 2), round(min(max(x, lo), hi), 4), round(min(max(y, lo), hi), 4)] for t, x, y in zip(ts, cx, cy)]
    return {"v": VERSION, "f": round(f, 4), "keys": keys}


def size(p: dict, w: int, h: int) -> tuple[int, int]:
    """The window's size in the source's pixels (even)."""
    return 2 * max(1, round(p["f"] * w / 2)), 2 * max(1, round(p["f"] * h / 2))


def _expr(keys: list[list[float]], k: int, full: int, win: int) -> str:
    """A key's coordinate k (1: x, 2: y) as the window's left or top edge in pixels, in a straight line between keys,
    as an ffmpeg expression of t."""
    px = [min(max(x[k] * full - win / 2, 0), full - win) for x in keys]
    ts = [x[0] for x in keys]
    terms = [f"lt(t,{ts[0]})*{px[0]:.1f}", f"gte(t,{ts[-1]})*{px[-1]:.1f}"]
    for i in range(len(ts) - 1):
        slope = (px[i + 1] - px[i]) / (ts[i + 1] - ts[i])
        terms.append(f"gte(t,{ts[i]})*lt(t,{ts[i + 1]})*({px[i]:.1f}+(t-{ts[i]})*{slope:.3f})")
    return "+".join(terms)


def filter(p: dict, w: int, h: int) -> str:
    """ffmpeg's crop filter for plan p of a w x h video (as shown: after its rotation)."""
    cw, ch = size(p, w, h)
    return f"crop=w={cw}:h={ch}:x='{_expr(p['keys'], 1, w, cw)}':y='{_expr(p['keys'], 2, h, ch)}'"


def stamp(p: dict | None) -> str | None:
    """A short digest of a plan, so that renditions made from another one are made again."""
    return hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()[:12] if p else None
