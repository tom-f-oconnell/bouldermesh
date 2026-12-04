"""How each video's climber measures against the rocks they climb, learned across every mesh they're in, to size
meshes by them better (scale.py).

A video's estimate of its mesh's size (scale.people_estimates()) takes its climber to have usual proportions, and
their stated height or 174 cm. Each climber is off from that in a way of their own: their height where it isn't
stated, but as much where it is (their proportions, how they're filmed, how the pose model sees them): over Dec 2's
meshes, climbers in 8 or more of them were each off from the other estimates of the same rocks by a robust sd of
7.4% where their height was unknown and 5.9% where it was stated.

So each climber gets a factor: how far their videos' estimates sit from the rest of the same meshes' (other
climbers', standing people's, Mountain Project's...), the median of that, shrunk toward none by n / (n + SHRINK) for
n meshes, and only once they're in MIN_MESHES, and those agree (SPREAD). A mesh's own videos never count toward the factor used on it (each
mesh's is learned without it), so a mesh's size isn't pulled toward what it was already. The others' estimates are
corrected by their own climbers' factors before a climber's are measured against them, PASSES times, so that the
factors settle together.

Factors are learned from the estimates as scale.json keeps them (each video's `raw_metres_per_unit` where corrected
before), so correcting needs no pose model or machine: only scale.combine() again.
"""
from __future__ import annotations

import math
import re
import statistics

REF_KINDS = ("video", "photos", "standing", "stated", "phone", "object")   # what a climber's estimates are measured against
MIN_OTHERS = 2       # a mesh's estimates besides a climber's own that it takes to say how far off theirs are
MIN_MESHES = 5       # meshes besides the one corrected that a climber has to be in for a factor
SHRINK = 4           # a climber in n other meshes gets n / (n + SHRINK) of their median
PASSES = 3
MOST = 0.25          # the largest factor, as a log: one further off is a mix-up of who's who, not a climber
SPREAD = 0.15        # the most a climber's meshes may scatter (_spread() of their logs) for a factor: theirs being off by
                     # one amount in some videos and another in others is the method failing there, or several people


def key_of(climber: str | None, channel_url: str | None, url: str) -> str:
    """Who a video's climber is, as far as is known: the climber it or the admin page names, else its channel, else
    the video alone."""
    words = re.findall(r"[a-z0-9]+", (climber or "").lower())
    return "climber:" + " ".join(words) if words else f"channel:{channel_url}" if channel_url else f"video:{url}"


def raw(e: dict) -> float:
    """An estimate's metres per unit before any climber's factor."""
    return e.get("raw_metres_per_unit") or e["metres_per_unit"]


def residuals(meshes: dict[str, list[dict]], keys: dict[str, str], factors: dict[str, dict[str, float]] | None = None) -> dict[str, dict[str, float]]:
    """How far each climber's estimate of each mesh is from the rest of that mesh's, as a log ratio.

    Args:
        meshes: each mesh's estimates (scale.json's), by mesh id.
        keys: each video's climber (key_of()), by url.
        factors: factors()'s (each climber's, per mesh), to correct the others' by first.

    Returns:
        {climber: {mesh id: log(theirs) - median(log(the others'))}}. Where a climber has several videos in one mesh,
        their median.
    """
    factors = factors or {}
    out: dict[str, dict[str, float]] = {}
    for mid, ests in meshes.items():
        logs = []
        for e in ests:
            if e.get("kind") not in REF_KINDS or not e.get("metres_per_unit"):
                continue
            k = keys.get(e["group"]) if e["kind"] == "video" else None
            logs.append((k, math.log(raw(e)) - (factors.get(k, {}).get(mid, (0.0, 0))[0] if k else 0.0)))
        mine: dict[str, list[float]] = {}
        for e in ests:
            k = keys.get(e.get("group")) if e.get("kind") == "video" and e.get("metres_per_unit") else None
            if not k:
                continue
            others = [v for kk, v in logs if kk != k]
            if len(others) >= MIN_OTHERS:
                mine.setdefault(k, []).append(math.log(raw(e)) - statistics.median(others))
        for k, rs in mine.items():
            out.setdefault(k, {})[mid] = statistics.median(rs)
    return out


def factors(meshes: dict[str, list[dict]], keys: dict[str, str]) -> dict[str, dict[str, tuple[float, int]]]:
    """Each climber's log factor for each mesh they're in, learned without that mesh (see the module's docstring).

    Returns:
        {climber: {mesh id: (log factor, meshes it's learned from)}}, a climber's estimate of that mesh to be divided
        by exp(factor); only where they're in MIN_MESHES other meshes that say how far off they are.
    """
    got: dict[str, dict[str, tuple[float, int]]] = {}
    for _ in range(PASSES):
        res = residuals(meshes, keys, got)
        new: dict[str, dict[str, tuple[float, int]]] = {}
        for k, by in res.items():
            if len(by) - 1 < MIN_MESHES:
                continue
            mine = {}
            for mid in _meshes_of(meshes, keys, k):
                rest = [r for m, r in by.items() if m != mid]
                if len(rest) >= MIN_MESHES and _spread(rest) <= SPREAD:
                    f = statistics.median(rest) * len(rest) / (len(rest) + SHRINK)
                    mine[mid] = (max(-MOST, min(MOST, f)), len(rest))
            if mine:
                new[k] = mine
        got = new
    return got


def _spread(x: list[float]) -> float:
    """A robust sd: the interquartile range's, which (unlike the median absolute deviation) sees two clusters."""
    q1, _, q3 = statistics.quantiles(x, n=4)
    return (q3 - q1) / 1.349


def _meshes_of(meshes: dict[str, list[dict]], keys: dict[str, str], k: str) -> list[str]:
    return [mid for mid, ests in meshes.items() if any(e.get("kind") == "video" and keys.get(e.get("group")) == k for e in ests)]


def corrected(ests: list[dict], mid: str, keys: dict[str, str], learned: dict[str, dict[str, tuple[float, int]]]) -> list[dict]:
    """A mesh's estimates with each video's divided by its climber's factor for this mesh, where one is learned: the
    value before kept as raw_metres_per_unit, and {key, factor, meshes} as its `climber`. Any factor from before is
    taken off first."""
    out = []
    for e in ests:
        if e.get("kind") != "video":
            out.append(e)
            continue
        before = raw(e)
        e = {k: v for k, v in e.items() if k not in ("raw_metres_per_unit", "climber")}
        e["metres_per_unit"] = before
        k = keys.get(e.get("group"))
        f, n = learned.get(k, {}).get(mid, (0.0, 0)) if k else (0.0, 0)
        if f:
            e.update(raw_metres_per_unit=before, metres_per_unit=before / math.exp(f),
                     climber={"key": k, "factor": round(math.exp(f), 4), "meshes": n})
        out.append(e)
    return out


# How sure a climber's height from the rocks is (measured Dec 4 on the live meshes' climbers whose height their videos
# state): one mesh's is off by a log sd of about 0.087, two's 0.055, three or four's 0.042, five or more's 0.033, so
# sqrt(HEIGHT_FLOOR^2 + HEIGHT_ONE^2 / n). With fewer than HEIGHT_MESHES it says less than a guess of the usual height
# does (scale.HEIGHT_CM, sd scale.HEIGHT_SD_CM), and isn't given; with more it's drawn toward that by how sure each is.
HEIGHT_ONE, HEIGHT_FLOOR, HEIGHT_MESHES = 0.08, 0.03, 3


def heights(meshes: dict[str, list[dict]], keys: dict[str, str], learned: dict[str, dict[str, tuple[float, int]]] | None = None) -> dict[str, dict]:
    """Each climber's height as the rocks they climb say: in each mesh, the height their video took them to be (stated or
    usual) times how far its estimate sits from the mesh's others' (those corrected by their own climbers' factors,
    learned), the median over a mesh's videos, then over meshes, drawn toward the usual height (see HEIGHT_ONE). A mesh
    whose others are too few says nothing; one further off than MOST is a mix-up of who's who.

    Returns:
        {climber: {"cm": height, "meshes": how many said, "pm": its sd, cm}}, for those in HEIGHT_MESHES or more.
    """
    import scale
    learned = learned or {}
    by: dict[str, dict[str, list[float]]] = {}
    for mid, ests in meshes.items():
        logs = []
        for e in ests:
            if e.get("kind") not in REF_KINDS or not e.get("metres_per_unit"):
                continue
            k = keys.get(e["group"]) if e["kind"] == "video" else None
            logs.append((k, math.log(raw(e)) - (learned.get(k, {}).get(mid, (0.0, 0))[0] if k else 0.0)))
        for e in ests:
            k = keys.get(e.get("group")) if e.get("kind") == "video" and e.get("metres_per_unit") and e.get("height_cm") else None
            others = [v for kk, v in logs if kk != k] if k else []
            if len(others) < MIN_OTHERS:
                continue
            r = math.log(raw(e)) - statistics.median(others)
            if abs(r) <= MOST:
                by.setdefault(k, {}).setdefault(mid, []).append(math.log(e["height_cm"]) - r)
    out = {}
    prior, prior_sd = math.log(scale.HEIGHT_CM), scale.HEIGHT_SD_CM / scale.HEIGHT_CM
    for k, ms in by.items():
        n = len(ms)
        if n < HEIGHT_MESHES:
            continue
        sd = math.hypot(HEIGHT_FLOOR, HEIGHT_ONE / math.sqrt(n))
        w = prior_sd ** 2 / (prior_sd ** 2 + sd ** 2)
        mid_log = statistics.median([statistics.median(v) for v in ms.values()])
        cm = math.exp(prior + w * (mid_log - prior))
        out[k] = {"cm": round(cm, 1), "meshes": n, "pm": round(cm * math.sqrt(w) * sd, 1)}
    return out
