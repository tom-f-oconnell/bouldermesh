"""Which pairs of a phone capture's photos to match, rather than every pair: those the phone's tracking says see the same
rock, and enough besides to tie together what it can't vouch for.

Matching every pair of The Crack V4's 907 photos (Dec 3, 2026) took 70 minutes on hal's 3090, mostly checking pairs that
share nothing: 9% had any matches that held up. Matching each photo with only its NEAREST nearest by where the phone
was and which way it looked (a metre counting as much as DEG degrees) was 8% of the pairs, and placed all 907, as well
as every pair did 876 (0.74 against 0.78 px of mean error; cameras within 0.16% of their spread of each other).

Places are only comparable within one spell of the tracking (`ar.s`: app/FORMAT.md), and even there a blink of it could
move them before the apps of Dec 3, 2026 started a spell at every blink. So besides the nearest:
  - each photo with the next SEQUENTIAL taken after it, in its spell, whatever the tracking says;
  - the capture's stops (photos taken from within STOP_M of each other, one after another: where the person stood),
    REPS photos of each, as far apart in which way they look as can be, matched with every other stop's REPS: what
    ties spells, and parts of one the tracking misplaced, together (by stop, 17% of The Crack's pairs placed it as well
    again);
  - a photo the phone didn't place (another camera's, a web photo, one taken while the tracking was lost), with every
    photo.

choose() returns None where there's too little to go by (fewer than LEAST placed photos: every pair is quick then), and
weak() says which photos ended up with few good matches: where over WEAK_SHARE of them did, again() matches those with
every photo. (Some photos are weak whatever is matched, blurred or of little: 17 of The Crack's with every pair, 21 with
its nearest.)
"""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import numpy as np

NEAREST = 40            # each placed photo's nearest by place and direction
METRE = 1.0             # a metre apart counts as much as DEG degrees apart in which way they look
DEG = 30.0
SEQUENTIAL = 5          # and the next this many it took, in its spell
STOP_M = 0.6            # photos taken one after another from within this (across the ground) are one stop
REPS = 2                # photos of each stop matched with every other stop's
LEAST = 60              # placed photos, below which every pair is matched (a few minutes at most)
GOOD_INLIERS = 50       # a pair this well matched is a good one; a photo with fewer than WEAK_PAIRS of them is weakly
WEAK_PAIRS = 5          # tied, and over WEAK_SHARE of the photos so, they're matched with every photo after all
WEAK_SHARE = 0.05
MAXID = 2147483647      # COLMAP's pair_id = id1 * MAXID + id2


def _forward(q) -> np.ndarray:
    """Which way a camera turned by q (w, x, y, z: image axes to world, as the apps record it) looks."""
    w, x, y, z = (float(v) for v in q)
    return np.array([2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)])


def placed(blobs: dict[str, dict]) -> dict[str, tuple[str, float, np.ndarray, np.ndarray]]:
    """The photos the phone placed: each one's spell, when it was taken, where, and which way it looked."""
    out = {}
    for n, b in blobs.items():
        ar = b.get("ar") or {}
        p, q = ar.get("p"), ar.get("q")
        if not (isinstance(p, list) and len(p) == 3 and isinstance(q, list) and len(q) == 4) or ar.get("track", "normal") != "normal":
            continue
        try:
            f = _forward(q)
            out[n] = (str(ar.get("s") or ""), float(b.get("t") or b.get("i") or 0), np.asarray(p, float), f / (np.linalg.norm(f) or 1))
        except (TypeError, ValueError):
            continue
    return out


def stops(order: list[str], at: dict) -> list[list[str]]:
    """The photos of one spell, in the order taken, as stops: a run of them from within STOP_M of where it began."""
    out: list[list[str]] = []
    mid = None
    for n in order:
        p = at[n][2]
        if out and mid is not None and math.hypot(p[0] - mid[0], p[2] - mid[2]) <= STOP_M:
            out[-1].append(n)
            k = len(out[-1])
            mid = mid + (p - mid) / k
        else:
            out.append([n]); mid = p.copy()
    return out


def _spread(stop: list[str], at: dict, k: int) -> list[str]:
    """k photos of a stop looking as differently as can be: the first, then each furthest from those chosen."""
    chosen = [stop[0]]
    while len(chosen) < min(k, len(stop)):
        chosen.append(max((n for n in stop if n not in chosen), key=lambda n: min(1 - float(at[n][3] @ at[c][3]) for c in chosen)))
    return chosen


def choose(names: list[str], blobs: dict[str, dict]) -> tuple[list[tuple[str, str]], dict] | None:
    """The pairs of these photos to match, and how they were chosen (for the log and the mapper's record); None to
    match every pair."""
    at = {n: v for n, v in placed(blobs).items() if n in set(names)}
    if len(at) < LEAST:
        return None
    pairs: set[tuple[str, str]] = set()

    def add(a: str, b: str) -> None:
        if a != b:
            pairs.add((a, b) if a < b else (b, a))

    spells: dict[str, list[str]] = {}
    for n in sorted(at, key=lambda n: (at[n][1], n)):
        spells.setdefault(at[n][0], []).append(n)
    all_stops: list[list[str]] = []
    for s, order in spells.items():
        ps = np.array([at[n][2] for n in order]); fs = np.array([at[n][3] for n in order])
        for i, n in enumerate(order):
            cost = np.linalg.norm(ps - ps[i], axis=1) / METRE + np.degrees(np.arccos(np.clip(fs @ fs[i], -1, 1))) / DEG
            cost[i] = np.inf
            for j in np.argsort(cost)[:NEAREST]:
                add(n, order[j])
            for m in order[i + 1:i + 1 + SEQUENTIAL]:
                add(n, m)
        all_stops += stops(order, at)
    reps = [_spread(st, at, REPS) for st in all_stops]
    for i, a in enumerate(reps):
        for b in reps[i + 1:]:
            for x in a:
                for y in b:
                    add(x, y)
    unplaced = [n for n in names if n not in at]
    for x in unplaced:
        for y in names:
            add(x, y)
    every = len(names) * (len(names) - 1) // 2
    return sorted(pairs), {"pairs": len(pairs), "of": every, "placed": len(at), "unplaced": len(unplaced),
                           "spells": len(spells), "stops": len(all_stops)}


def weak(db: Path) -> tuple[list[str], int]:
    """The photos with fewer than WEAK_PAIRS good pairs (GOOD_INLIERS inliers) in the database, and how many photos it has."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        names = {i: n for i, n in con.execute("SELECT image_id, name FROM images")}
        good = dict.fromkeys(names, 0)
        for pid, rows in con.execute("SELECT pair_id, rows FROM two_view_geometries WHERE rows >= ?", (GOOD_INLIERS,)):
            a, b = divmod(pid, MAXID)
            for x in (a, b):
                if x in good:
                    good[x] += 1
    finally:
        con.close()
    return sorted(names[i] for i, k in good.items() if k < WEAK_PAIRS), len(names)


def again(names: list[str], chosen: list[tuple[str, str]], weakest: list[str]) -> list[tuple[str, str]]:
    """The weakly tied photos' pairs with every photo, those already matched left out."""
    done = set(chosen)
    out = set()
    for x in weakest:
        for y in names:
            if x != y:
                pr = (x, y) if x < y else (y, x)
                if pr not in done:
                    out.add(pr)
    return sorted(out)
