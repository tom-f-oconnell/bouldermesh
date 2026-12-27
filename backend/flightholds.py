"""Close passes on particular holds, for a drone flight over a rock face (flightplan.py): the photos a fine model of a
hold needs, as near as the flight's settings let a drone go.

What a detailed hold needs is what the phone apps' close-ups are asked for (captureplan.NEED["detail"], from design.md's
"Would close-up photos of holds fix that?"): views from well apart (straight on, and round to its left, right, above and
below, about 20 degrees between neighbours, out to 40), and a ladder of distances back to the wider photos, each step at
most twice as far as the one before, since photos more than about that far apart in scale don't match each other and the
close ones would be left out of the model.

A drone can't do what a phone held at arm's length can. A DJI Mini 2 three metres from a hold gets about 1.1 mm of rock
a pixel, and it's kept further than that from the flat plane the wall is taken as (clear_m, in front of the relief_m the
real rock may stand out by). So the ~1 mm models a print wants are generally out of its reach, and plan() says so for
each group of holds: what it gets, what a model made from that would be, and how near it would have to go.

Holds near each other are photographed together: at these distances one picture is metres across, so a whole boulder
problem's holds are often one group, and the path is one fan of views rather than one for each hold.

No numpy, as the site runs without it.
"""
from __future__ import annotations

import math

import flightgeom as fg

VIEW_DEG = 20.0         # between neighbouring views of a hold (captureplan.NEED["detail"]["view_deg"])
SIDES_DEG = 40.0        # how far round to each side, above and below the views go (its sides_deg)
LADDER = 2.0            # each step of the ladder is at most this many times as far as the one before (its ladder)
STEP_SIDES_DEG = 20.0   # past the nearest step, a view this far to each side of straight on as well, to tie the steps
FILL = 0.5              # a group's holds take up this share of the nearest straight-on picture at most, each way
FURTHER = 1.04          # a view too near the rock or another hold is tried this many times as far, again and again,
FURTHEST = 3.0          # up to this many times as far as asked: past it the view is left out
SAME_M = 0.3            # two views of a group nearer each other than this are one (limits pushed them together)
IN_PICTURE = 0.95       # the share of a picture, from its middle, that every hold of its group must be within
DEFAULT_R_M = 0.075     # a hold's radius where none is marked (holdsolid's 75 mm)
# what a model made from photos this fine is like (design.md, "What that means for the app's close-ups of a set's holds"
# and "Where the mesh is too coarse"): the rock's own meshing works at a quarter of a photo's size and spaces points 2.5
# pixels apart, so 10 photo pixels a triangle's edge; a hold's region meshed at its photos' full size, 2.5
ROCK_PX, FULL_PX = 10.0, 2.5
FINE_MM, COARSE_MM = 3.0, 8.0   # holdsolid's: triangles up to the first show a hold's edges; past the second, only that it bulges
PRINT_MM = 1.0          # triangles this fine are what a print of a hold wants
PHONE_M = 0.15          # how near the phone apps' close-ups are taken (captureplan.NEED["detail"]["close_m"])


def views() -> list[tuple[float, float]]:
    """The directions a group's nearest photos are taken from: (degrees round to the right, degrees round above), from
    straight on, in the order they're flown (up from below, then across from the left, then on up)."""
    n = max(1, round(SIDES_DEG / VIEW_DEG))
    side = [VIEW_DEG * i for i in range(1, n + 1)]
    return ([(0.0, -a) for a in reversed(side)] + [(-a, 0.0) for a in reversed(side)] + [(0.0, 0.0)] + [(a, 0.0) for a in side]
            + [(0.0, a) for a in side])


def ladder(near_m: float, wide_m: float) -> list[float]:
    """The distances a group is photographed from: the nearest, and then steps out to the wider passes' distance, each
    the same number of times as far as the last and at most LADDER times."""
    if wide_m <= near_m * 1.001:
        return [near_m]
    n = max(1, math.ceil(math.log(wide_m / near_m) / math.log(LADDER) - 1e-9))
    return [near_m * (wide_m / near_m) ** (i / n) for i in range(n + 1)]


def detail(mm: float) -> str:
    """What a model made from photos of this many millimetres a pixel is like, in words, with its triangles' sizes."""
    def grade(edge: float) -> str:
        return ("fine enough to print" if edge <= PRINT_MM else "fine enough to show a hold's edges" if edge <= FINE_MM
                else "a hold's shape without its small edges" if edge <= COARSE_MM else "only that a hold bulges")
    rock, full = ROCK_PX * mm, FULL_PX * mm
    return (f"triangles of about {_mm(rock)} mm as the rock's own meshing makes them ({grade(rock)}), or {_mm(full)} mm "
            f"with the hold's region meshed at its photos' full size ({grade(full)})")


def _mm(v: float) -> str:
    return f"{v:.0f}" if v >= 10 else f"{v:.1f}"


def _clean(holds: list[dict]) -> list[dict]:
    """The holds with a place, their numbers as numbers."""
    out = []
    for i, h in enumerate(holds or []):
        try:
            one = {"id": str(h.get("id") if h.get("id") is not None else f"h{i + 1}"), "s": float(h["s"]), "h": float(h["h"]),
                   "off": float(h.get("off") or 0.0), "r": float(h.get("r_m") or DEFAULT_R_M)}
        except (KeyError, TypeError, ValueError):
            continue
        if all(math.isfinite(one[k]) for k in ("s", "h", "off", "r")):
            one["name"] = str(h.get("name") or one["id"])
            out.append(one)
    return out


def nearest(s: dict, drone: dict, off: float = 0.0) -> float:
    """How far from a hold (one standing `off` metres out of the wall's plane) its nearest straight-on photo is taken:
    the further of what the settings allow (hold_away_m, and never less than clear_m, both in front of the relief_m the
    rock may stand out by, and clear_m from the hold itself) and what hold_mm asks."""
    allowed = s["relief_m"] + max(s["clear_m"], s["hold_away_m"]) - off
    return max(allowed, s["clear_m"], fg.away_for(drone, s["hold_mm"]))


def groups(holds: list[dict], wide: float, high: float) -> list[list[dict]]:
    """The holds (as _clean() gives them) in groups that each fit, with their radii, in a box this wide and high on the
    wall; in the order to fly them: from the lowest, each time to the nearest left."""
    left = sorted(holds, key=lambda h: (h["h"], h["s"]))
    out = []
    while left:
        seed = left.pop(0)
        box = [seed["s"] - seed["r"], seed["s"] + seed["r"], seed["h"] - seed["r"], seed["h"] + seed["r"]]
        group = [seed]
        for h in sorted(left, key=lambda h: math.hypot(h["s"] - seed["s"], h["h"] - seed["h"])):
            new = [min(box[0], h["s"] - h["r"]), max(box[1], h["s"] + h["r"]), min(box[2], h["h"] - h["r"]), max(box[3], h["h"] + h["r"])]
            if new[1] - new[0] <= wide and new[3] - new[2] <= high:
                box = new
                group.append(h)
                left.remove(h)
        out.append((((box[0] + box[1]) / 2, (box[2] + box[3]) / 2), group))
    ordered, at = [], None
    while out:
        i = 0 if at is None else min(range(len(out)), key=lambda j: math.dist(out[j][0], at))
        at, group = out.pop(i)
        ordered.append(group)
    return ordered


def _middle(group: list[dict]) -> tuple[float, float]:
    """The middle of a group's box on the wall."""
    return ((min(h["s"] - h["r"] for h in group) + max(h["s"] + h["r"] for h in group)) / 2,
            (min(h["h"] - h["r"] for h in group) + max(h["h"] + h["r"] for h in group)) / 2)


def _names(group: list[dict]) -> str:
    names = [h["name"] for h in group]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if len(names) <= 4 else \
        f"{names[0]}, {names[1]} and {len(names) - 2} more"


def plan(wall: fg.Wall, holds: list[dict], s: dict, drone: dict) -> tuple[list[dict], list[str]]:
    """The close passes on a flight's holds.

    Args:
        wall: the wall they're on.
        holds: [{id, name, s, h: where on the wall, off: metres the hold stands out of its plane, r_m}].
        s: the flight's settings, all of them (flightplan.SETTINGS).
        drone: one of flightgeom.DRONES.

    Returns:
        (passes, warnings): a pass for each group of holds near each other ({kind: "hold", name, of: its first hold's
        id, holds: all their ids, mm_px: what the worst served of them gets in its nearest straight-on photo, away_m:
        how far that's taken from, shots}), nearest views first and then its ladder outwards; and for each group what it
        gets said plainly, with any views that couldn't be flown.
    """
    holds = _clean(holds)
    if not holds:
        return [], []
    fx, fy = fg.field(drone)
    points = [wall.flight(h["s"], h["h"], h["off"]) for h in holds]
    least = s["clear_m"] + s["relief_m"]
    wide_m = max(s["face_away_m"], s["line_away_m"])
    tightest = nearest(s, drone, max(max(h["off"] for h in holds), 0.0))
    passes, warnings = [], []
    for group in groups(holds, 2 * fx * tightest * FILL, 2 * fy * tightest * FILL):
        mid = _middle(group)
        off = max(max(h["off"] for h in group), 0.0)
        target = wall.flight(mid[0], mid[1], off)
        mine = [wall.flight(h["s"], h["h"], h["off"]) for h in group]
        near = nearest(s, drone, off)
        steps = ladder(near, max(near, s["relief_m"] + wide_m - off))
        shots, lost, front = [], 0, None
        for i, away in enumerate(steps):
            ways = views() if i == 0 else [(-STEP_SIDES_DEG, 0.0), (0.0, 0.0), (STEP_SIDES_DEG, 0.0)]
            if i % 2:       # back across the way it came
                ways = ways[::-1]
            for way in ways:
                shot = _shot(wall, drone, s, target, way, away, least, points, mine)
                if shot is None:
                    lost += 1
                    continue
                if any(math.dist((shot["x"], shot["y"], shot["z"]), (o["x"], o["y"], o["z"])) < SAME_M for o in shots):
                    continue
                if i == 0 and way == (0.0, 0.0):
                    front = shot
                shots.append({**shot, "at": [mid[0], mid[1]]})
        name = _names(group)
        if not shots:
            warnings.append(f"{name}: no place within the flight's limits (at least {s['clear_m']:g} m from the rock, between "
                            f"{s['low_m']:g} m and {s['high_m']:g} m up) has {'it' if len(group) == 1 else 'them'} in the picture, so "
                            f"{'it has' if len(group) == 1 else 'they have'} no close pass.")
            continue
        by = front or min(shots, key=lambda o: math.dist((o["x"], o["y"], o["z"]), target))
        far = max(math.dist((by["x"], by["y"], by["z"]), p) for p in mine)
        far = round(far, 2)
        mm = round(fg.mm_per_px(drone, far), 2)
        passes.append({"kind": "hold", "name": name, "of": group[0]["id"], "holds": [h["id"] for h in group],
                       "mm_px": mm, "away_m": far, "shots": shots})
        warnings.append(_said(name, len(group), mm, far, s, drone, off))
        if lost:
            warnings.append(f"{name}: {lost} of the views asked for can't be flown within the flight's limits (too low, too "
                            f"high, or the gimbal can't look that way) and are left out.")
    return passes, warnings


def _shot(wall: fg.Wall, drone: dict, s: dict, target, way, away: float, least: float, points, mine) -> dict | None:
    """A photo of a group's middle from a direction and distance, further off if that's too near the rock or any hold,
    moved to keep the flight's limits (flightgeom.safe()); None if no such place has every hold of the group in it."""
    k = 1.0
    while True:
        p = fg.look_from(target, way[0], way[1], away * k, wall.lean)
        if wall.off(p) >= least - 1e-9 and all(math.dist(p, q) >= s["clear_m"] - 1e-9 for q in points):
            break
        k *= FURTHER
        if k > FURTHEST:
            return None
    shot, _ = fg.safe(p, target, wall, drone, s)
    if shot is None:
        return None
    at = (shot["x"], shot["y"], shot["z"])
    if any(math.dist(at, q) < s["clear_m"] - 1e-6 for q in points) or not all(fg.sees(shot, drone, q, IN_PICTURE) for q in mine):
        return None
    return shot


def _said(name: str, count: int, mm: float, far: float, s: dict, drone: dict, off: float) -> str:
    """What a group's photos are, said plainly: millimetres a pixel, the model that makes, and what was asked."""
    want = s["hold_mm"]
    got = f"{name}: {mm:.1f} mm a pixel, from {far:.1f} m at the nearest; a model from that has {detail(mm)}."
    if mm <= want * 1.05:
        return got
    need, printing = fg.away_for(drone, want), fg.away_for(drone, PRINT_MM / FULL_PX)
    kept = s["clear_m"] + max(0.0, s["relief_m"] - off)
    why = (f"{s['clear_m']:g} m from rock that may stand out {s['relief_m']:g} m from the wall's plane" if s["relief_m"] > off
           else f"{s['clear_m']:g} m from the rock, which the hold is the nearest of")
    return (f"{got} That isn't the {want:g} mm a pixel asked for: the {drone['name']} would have to be {need:.1f} m from "
            f"{'the hold' if count == 1 else 'the holds'} for it ({printing:.1f} m for triangles of {PRINT_MM:g} mm, to print), and "
            f"it's kept {kept:.1f} m away ({why}). The phone app's close-ups of a set's holds, taken from {PHONE_M * 100:.0f} cm, "
            f"are the way to get that.")
