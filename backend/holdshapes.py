"""Holds of one shape across gyms, and what each shape is called.

A gym's library (holdlib.py) already makes one entry of a shape however often it's set there. Gyms buy the same holds
from the same makers, so the same shape turns up in other gyms' libraries too. group() lays each library hold on the
other gyms' holds about its size (holdlib.align(), the same test a gym's library uses to find a hold again) and joins
those that agree into shapes. What an editor says a hold is (a maker's product, or a name typed) is then said of
every hold of its shape, in every gym.

Kept in <data>/gyms/shapes.json, beside the gyms' index:

    pairs   {"<gym>:<hold>|<gym>:<hold>": {v: [model_v, model_v], same: bool, score}}: each pair tried, kept so a pair
            is tried again only once either hold's model has been made again
    shapes  [[member, ...]]: holds of one shape in more than one gym ("<gym>:<hold>")
    names   {member: {product (holdmakers.py's id) or none, maker, name, by, at}}: what an editor said that hold is
    maybe   {member: {model_v, catalogue (when the catalogue it was matched to was made), top: [{product, score}]}}:
            holdmakers.match()'s guesses

Left and right-handed versions of a shape are two shapes here too (no turn makes one the other).
"""
from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path

import holdlib

VERSION = 1
FILE = "shapes.json"
SEEN_LEAST = 0.6        # a library hold is matched with other gyms' once this share of it is known (its model's `seen`):
                        # half-seen models agree with too much, and miss what they'd match once seen. A guess: the first
                        # real holds (Nov 30) were 50-65% seen from one capture
_lock = threading.RLock()


def member(gid: str, hid: str) -> str:
    return f"{gid}:{hid}"


def load(root: Path) -> dict:
    try:
        rec = json.loads((Path(root) / FILE).read_text())
        if isinstance(rec, dict) and rec.get("v") == VERSION:
            return {k: rec.get(k) or ({} if k != "shapes" else []) for k in ("pairs", "shapes", "names", "maybe")} | {"v": VERSION}
    except (OSError, ValueError):
        pass
    return {"v": VERSION, "pairs": {}, "shapes": [], "names": {}, "maybe": {}}


def save(root: Path, rec: dict) -> None:
    with _lock:
        Path(root).mkdir(parents=True, exist_ok=True)
        tmp = Path(root) / (FILE + ".tmp")
        tmp.write_text(json.dumps(rec))
        tmp.replace(Path(root) / FILE)


def _near(a: dict, b: dict) -> float | None:
    """How unlike two library entries are in size (holdlib.Library.find()'s test), or None if too unlike to try."""
    if a.get("kind") != b.get("kind"):
        return None
    big, small = max(a["r_m"], b["r_m"], 1e-6), max(min(a["r_m"], b["r_m"]), 1e-6)
    tall, low = max(a["h_m"], b["h_m"]), min(a["h_m"], b["h_m"])
    if big / small > holdlib.SIZE_RATIO or (tall / max(low, 1e-6) > holdlib.HEIGHT_RATIO and tall - low > holdlib.HEIGHT_SLACK):
        return None
    return math.log(big / small) + 0.5 * math.log(max(tall, 1e-6) / max(low, 1e-6))


def group(root: Path, gyms: list[dict], skip: dict[str, set[str]] | None = None, log=None, stop=None) -> dict:
    """Join the gyms' library holds into shapes across gyms (see the module's doc), trying only pairs not tried since
    either's model was last made. Each hold is tried against the holdlib.TRY_MOST nearest in size in all the other gyms
    (so the work grows with the holds, not with the gyms squared; a shape among many of about its size can be missed).

    Args:
        gyms: the gyms (gyms.load()): demo ones are left out.
        skip: {gym: holds} left out (editors deleted them).
        stop: called between pairs; once it says True, what's been tried is kept and the rest left for the next call
            (the record's `partial` says so): for work that's waiting with a higher claim on the thread.

    Returns:
        the record, saved.
    """
    root = Path(root)
    libs = {}
    for g in gyms:
        if g.get("demo"):
            continue
        lib = holdlib.Library(root / g["id"])
        libs[g["id"]] = (lib, [e for e in lib.holds if e.get("instances") and e.get("r_m") and float(e.get("seen") or 0) >= SEEN_LEAST
                               and e["id"] not in (skip or {}).get(g["id"], set())])
    with _lock:
        rec = load(root)
    pairs, tried = rec["pairs"], 0
    keep: dict[str, dict] = {}
    every = [(gid, e) for gid in sorted(libs) for e in libs[gid][1]]
    partial = False
    for ga, a in every:
        if partial:
            break
        near = sorted(((d, gb, b) for gb, b in every if gb != ga and (d := _near(a, b)) is not None), key=lambda x: x[0])[:holdlib.TRY_MOST]
        for _, gb, b in near:
            (g1, e1), (g2, e2) = sorted(((ga, a), (gb, b)), key=lambda x: member(x[0], x[1]["id"]))
            k = f"{member(g1, e1['id'])}|{member(g2, e2['id'])}"
            v = [int(e1.get("model_v") or 0), int(e2.get("model_v") or 0)]
            if k in keep:
                continue
            old = pairs.get(k)
            if old and old.get("v") == v:
                keep[k] = old
                continue
            m1, m2 = libs[g1][0].map(e1["id"]), libs[g2][0].map(e2["id"])
            if m1 is None or m2 is None:
                continue
            if stop and stop():
                partial = True
                break
            pose = holdlib.align((m1["H"], m1["M"]), (m2["H"], m2["M"]), holdlib.SCORE_MOST / 2, (e1.get("rough_m") or 0.0, e2.get("rough_m") or 0.0))
            same = bool(pose and pose["score"] <= holdlib.SCORE_MOST and pose["iou"] >= holdlib.IOU_LEAST)
            keep[k] = {"v": v, "same": same, "score": pose["score"] if pose else None}
            tried += 1
    if partial:             # what wasn't reached yet stays as it was
        keep = {**{k: p for k, p in pairs.items() if k not in keep}, **keep}
    # union-find over the pairs that agree
    up: dict[str, str] = {}

    def top(x: str) -> str:
        while up.get(x, x) != x:
            up[x] = up.get(up[x], up[x])
            x = up[x]
        return x
    for k, p in keep.items():
        if p["same"]:
            a, b = k.split("|")
            up.setdefault(a, a)
            up.setdefault(b, b)
            up[top(a)] = top(b)
    shapes: dict[str, list[str]] = {}
    for x in up:
        shapes.setdefault(top(x), []).append(x)
    with _lock:
        rec = load(root)        # names and guesses may have been said meanwhile
        rec["pairs"], rec["shapes"] = keep, sorted(sorted(s) for s in shapes.values() if len(s) > 1)
        rec["partial"] = partial
        save(root, rec)
    if log and tried:
        log(f"hold shapes: {tried} pairs of holds in different gyms tried, {len(rec['shapes'])} shapes in more than one gym")
    return rec


def shape_of(rec: dict, m: str) -> list[str]:
    """The holds of a hold's shape in every gym, itself first."""
    for s in rec["shapes"]:
        if m in s:
            return [m] + [x for x in s if x != m]
    return [m]


def name_of(rec: dict, m: str) -> dict | None:
    """What a hold is called: what an editor said of it, else of another hold of its shape (the latest said)."""
    said = [rec["names"][x] for x in shape_of(rec, m) if x in rec["names"]]
    if m in rec["names"]:
        return {**rec["names"][m], "here": True}
    return max(said, key=lambda n: n.get("at") or 0, default=None)


def set_name(root: Path, m: str, said: dict | None, by: str | None, now: float | None = None) -> dict:
    """Say what a hold is ({product, maker, name}), or None to take back what was said of it. Returns the record."""
    with _lock:
        rec = load(root)
        if said is None:
            rec["names"].pop(m, None)
        else:
            rec["names"][m] = {**{k: said.get(k) for k in ("product", "maker", "name")}, "by": by, "at": now or time.time()}
        save(root, rec)
        return rec


def set_maybe(root: Path, got: dict[str, dict], replace: bool = False) -> None:
    """Keep holdmakers.rank()'s guesses for holds ({member: {model_v, catalogue, top}}); with replace, in place of all
    there were (those of holds gone go)."""
    with _lock:
        rec = load(root)
        if replace:
            rec["maybe"] = {}
        rec["maybe"].update(got)
        save(root, rec)
