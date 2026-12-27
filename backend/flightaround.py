"""Passes of a drone flight that go all the way round a boulder (flightplan.py adds them when the flight's document has
a "boulder"), in place of the columns that cover a face from in front.

The photo shows one side of the boulder. The rest is taken from what's said of it: as wide as its outline in the photo,
as deep as the user says (or as deep as it's wide), standing behind the plane the photo's wall is taken as; or the
footprint of a mesh of it, where there is one. Either way it's made a convex shape on the ground, the footprint, and the
boulder is taken to fill it up to its highest point in the photo. Nothing may come nearer than relief_m + clear_m to
that footprint, unless it's that far above the top. THE FAR SIDE'S SHAPE IS A GUESS when it's from width and depth: a
warning says so, and whoever flies it has to walk round the boulder first.

What's flown:

  rings     round the footprint at one distance out, each at one height, a photo every so far along the rock as the
            settings' side overlap asks and no more than TURN_STEP round a corner; heights as the overlap asks, the
            lowest no lower than low_m (it looks down at the boulder's foot). Rings are flown in turn about, one
            clockwise and the next back, so that the way from one to the next is straight up
  from above ("over"): one more ring higher than the top, nearer in and looking down by OVER_TILT, then photos
            straight down across the top

A ring's places are joined by straight legs, which cut the corners of the path they're on: the ring is put further out
until every leg, the one closing it too, is as clear as its ends should be. Between the last ring and the one above,
the drone first climbs where it is (a photo is taken there too) and only then comes in over the boulder, as the straight
way would pass too near its top edge.

Nothing here has been flown. No numpy, as the site runs without it.
"""
from __future__ import annotations

import math

import flightgeom as fg

TURN_STEP = 20.0            # degrees round a corner between neighbouring photos: about as far apart as photos still match
OVER_TILT = -50.0           # the tilt of the ring that looks down at the top's edge (the contract's -45 to -60)
LEAST_RINGS_OVER_M = 1.0    # a boulder taller than this gets two heights at least, for something to measure depth from
LEAST_ROUND = 8             # the fewest photos in a ring, however small the boulder
UP_SPARE = 5.0              # degrees short of the gimbal's highest tilt that a ring under the top looks up at most
LEAST_SIZE_M = 0.05         # an outline or footprint smaller than this isn't a boulder
OFF_OUTLINE_M = 1.0         # a given footprint whose sides are further than this from the outline's gets a warning
MOST_PUSHES = 40            # times a ring is put further out for its legs before giving up (it never comes near that)
SPARE_M = 0.01              # how much clearer than needed legs are made, so that rounding can't bring them under


# ---- shapes on the ground --------------------------------------------------------------------------------------------

def hull(points) -> list[tuple[float, float]]:
    """The convex shape round some points on the ground, anticlockwise as seen from above in the flight frame."""
    pts = sorted(set((float(p[0]), float(p[1])) for p in points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 1e-12:
                out.pop()
            out.append(p)
        return out
    lower, upper = half(pts), half(reversed(pts))
    return lower[:-1] + upper[:-1]


def _to_segment(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n < 1e-18 else min(max(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n, 0.0), 1.0)
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _inside(shape, p) -> bool:
    n = len(shape)
    return all((shape[(i + 1) % n][0] - shape[i][0]) * (p[1] - shape[i][1])
               - (shape[(i + 1) % n][1] - shape[i][1]) * (p[0] - shape[i][0]) >= 0 for i in range(n))


def outside(shape, p) -> float:
    """How far a place on the ground (x, y) is from a convex footprint; 0 inside it."""
    if _inside(shape, p):
        return 0.0
    n = len(shape)
    return min(_to_segment(p, shape[i], shape[(i + 1) % n]) for i in range(n))


def _crosses(a, b, c, d) -> bool:
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def leg_outside(shape, a, b) -> float:
    """How near a straight leg between two places on the ground comes to a convex footprint; 0 if it goes through it."""
    n = len(shape)
    if _inside(shape, a) or _inside(shape, b):
        return 0.0
    best = math.inf
    for i in range(n):
        c, d = shape[i], shape[(i + 1) % n]
        if _crosses(a, b, c, d):
            return 0.0
        best = min(best, _to_segment(a, c, d), _to_segment(b, c, d), _to_segment(c, a, b), _to_segment(d, a, b))
    return best


def clear(p, shape, top_z: float, s: dict) -> bool:
    """Whether a place (flight frame) keeps a boulder's limits: relief_m + clear_m out from its footprint or that far
    above its top, and between low_m and high_m up."""
    least = s["clear_m"] + s["relief_m"]
    if not s["low_m"] - 1e-6 <= p[2] <= s["high_m"] + 1e-6:
        return False
    return p[2] >= top_z + least - 1e-6 or outside(shape, (p[0], p[1])) >= least - 1e-6


# ---- a ring ----------------------------------------------------------------------------------------------------------

def _round(shape, out_m: float, along_m: float) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Places on the path `out_m` out from a convex footprint, anticlockwise, each with the footprint's point nearest
    it: no further apart than along_m as measured on the footprint, nor than TURN_STEP round its corners."""
    n = len(shape)
    pieces = []         # ("side", a, b, normal, share) or ("corner", at, from angle, angle turned, share)
    normals = []
    for i in range(n):
        a, b = shape[i], shape[(i + 1) % n]
        length = math.dist(a, b)
        normals.append(((b[1] - a[1]) / length, -(b[0] - a[0]) / length))
    for i in range(n):
        a, b = shape[i], shape[(i + 1) % n]
        pieces.append(("side", a, b, normals[i], math.dist(a, b) / along_m))
        a0 = math.atan2(normals[i][1], normals[i][0])
        a1 = math.atan2(normals[(i + 1) % n][1], normals[(i + 1) % n][0])
        turned = (a1 - a0) % (2 * math.pi)
        pieces.append(("corner", b, a0, turned, math.degrees(turned) / TURN_STEP))
    whole = sum(p[4] for p in pieces)
    count = max(math.ceil(whole - 1e-9), LEAST_ROUND)
    places, done, k = [], 0.0, 0
    for j in range(count):
        want = (j + 0.5) * whole / count
        while k < len(pieces) - 1 and done + pieces[k][4] < want:
            done += pieces[k][4]
            k += 1
        piece = pieces[k]
        t = 0.0 if piece[4] <= 0 else min(max((want - done) / piece[4], 0.0), 1.0)
        if piece[0] == "side":
            _, a, b, nrm, _ = piece
            on = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        else:
            _, on, a0, turned, _ = piece
            ang = a0 + turned * t
            nrm = (math.cos(ang), math.sin(ang))
        places.append(((on[0] + nrm[0] * out_m, on[1] + nrm[1] * out_m), on))
    return places


def ring(shape, out_m: float, least_m: float, along_m: float) -> tuple[list, float]:
    """A ring's places and what each looks at, on the ground: `out_m` out from the footprint, or as much further as it
    takes for every straight leg between neighbours (the closing one too) to stay least_m from it.

    Returns:
        ([((x, y) of the place, (x, y) on the footprint), ...] starting nearest the photographer's side, metres out).
    """
    out = max(out_m, least_m)
    for _ in range(MOST_PUSHES):
        places = _round(shape, out, along_m)
        n = len(places)
        nearest = min(leg_outside(shape, places[i][0], places[(i + 1) % n][0]) for i in range(n))
        if nearest >= least_m + SPARE_M / 2:
            break
        out += least_m + SPARE_M - nearest
    else:
        raise ValueError("no way round the boulder keeps its legs clear of it")
    first = max(range(len(places)), key=lambda i: places[i][0][1])
    return places[first:] + places[:first], out


def _shot(p, target, drone: dict) -> dict:
    turn, tilt = fg.aim(p, target)
    lo, hi = drone["tilt"]
    return {"x": p[0], "y": p[1], "z": p[2], "turn": turn, "tilt": min(max(tilt, lo), hi),
            "target": [target[0], target[1], target[2]]}


def _spread(low: float, high: float, step: float) -> list[float]:
    """Places from low to high no more than a step apart; the middle alone where one picture takes it all in."""
    if high - low <= step:
        return [(low + high) / 2]
    n = math.ceil((high - low) / step - 1e-9)
    return [low + (high - low) * i / n for i in range(n + 1)]


# ---- the passes ------------------------------------------------------------------------------------------------------

def footprint(wall: fg.Wall, outline, boulder: dict, s: dict) -> tuple[list[tuple[float, float]], float, float, bool]:
    """A boulder's convex footprint (flight frame), the heights of its foot and top, and whether its far side is a guess.

    Raises:
        ValueError: with a plain sentence, where the outline, depth or footprint can't be a boulder's.
    """
    if not isinstance(boulder, dict):
        raise ValueError("the boulder isn't said")
    try:
        pts = [(float(p[0]), float(p[1])) for p in outline]
    except (TypeError, ValueError, IndexError):
        raise ValueError("the boulder's outline isn't a list of places on the wall") from None
    if len(pts) < 2 or not all(math.isfinite(v) for p in pts for v in p):
        raise ValueError("the boulder's outline needs at least two places on the wall")
    s0, s1 = min(p[0] for p in pts), max(p[0] for p in pts)
    h0, h1 = min(p[1] for p in pts), max(p[1] for p in pts)
    if s1 - s0 < LEAST_SIZE_M or h1 - h0 < LEAST_SIZE_M:
        raise ValueError("the boulder's outline has no width or no height")
    k, m = math.cos(math.radians(wall.lean)), math.sin(math.radians(wall.lean))
    top, foot = h1 * k, max(h0 * k, 0.0)
    given = boulder.get("footprint")
    if given is not None:
        try:
            ground = [(float(p[0]), float(p[1])) for p in given]
        except (TypeError, ValueError, IndexError):
            raise ValueError("the boulder's footprint isn't a list of places on the ground") from None
        if not all(math.isfinite(v) for p in ground for v in p):
            raise ValueError("the boulder's footprint has a place that isn't a number")
        shape = hull(ground)
        if len(shape) < 3 or max(p[0] for p in shape) - min(p[0] for p in shape) < LEAST_SIZE_M \
                or max(p[1] for p in shape) - min(p[1] for p in shape) < LEAST_SIZE_M:
            raise ValueError("the boulder's footprint has no size")
        return shape, foot, top, False
    depth = boulder.get("depth_m")
    if depth is None:
        depth = s1 - s0
    if isinstance(depth, bool) or not isinstance(depth, (int, float)) or not math.isfinite(depth) or depth < LEAST_SIZE_M:
        raise ValueError("the boulder's depth isn't a length")
    # The side in the photo is on the wall's plane, which leans: the footprint takes in where that is at every height.
    front, back = max(h0 * m, h1 * m, 0.0), min(h0 * m, h1 * m, 0.0) - float(depth)
    return [(s0, back), (s1, back), (s1, front), (s0, front)], foot, top, True


def passes(wall: fg.Wall, outline, boulder: dict, s: dict, drone: dict) -> tuple[list[dict], list[str], list[list[float]]]:
    """The passes that photograph a boulder from all the way round, and from above if asked.

    Args:
        wall: the plane the photo's side of the boulder is taken as.
        outline: [(s, h), ...]: the boulder's edge on the wall, metres.
        boulder: {"depth_m": metres or None (as deep as it's wide), "over": bool, "footprint": [[x, y], ...] or None
            (flight frame: a mesh's own, used in place of width and depth)}.
        s: the plan's settings, all of them (face_away_m, clear_m, relief_m, low_m, high_m, overlap, side are used).
        drone: a flightgeom.DRONES entry.

    Returns:
        (passes of kind "around", lowest ring first; warnings; the convex footprint nothing may come within
        relief_m + clear_m of unless that far above the top). Shots have "target": [x, y, z] and no "at"; one with
        "via": true is taken only because the drone has to pass there. No passes, and a warning why, where the settings
        leave nowhere to fly.

    Raises:
        ValueError: with a plain sentence, where what's said of the boulder can't be one.
    """
    shape, foot, top, guess = footprint(wall, outline, boulder, s)
    ground = [[p[0], p[1]] for p in shape]
    least = s["clear_m"] + s["relief_m"]
    away = max(s["face_away_m"], s["clear_m"])
    lo_tilt, hi_tilt = drone["tilt"]
    fx, fy = fg.field(drone)
    warnings = []
    xs, ys = [p[0] for p in shape], [p[1] for p in shape]
    if guess:
        warnings.append(
            f"The far side of the boulder isn't in the photo, so its shape is a guess: it's taken as {max(xs) - min(xs):.1f} m "
            f"wide, {max(ys) - min(ys):.1f} m deep and nowhere higher than the {top:.1f} m the photo shows. Walk round it "
            f"before flying: if it's deeper, wider or higher behind, or something stands within "
            f"{s['relief_m'] + away + s['clear_m']:.0f} m of it, change the depth or don't fly it.")
    else:
        warnings.append(f"The boulder's shape on the ground is its mesh's, and its top is taken as the {top:.1f} m the photo "
                        f"shows: if the mesh doesn't reach all the way round, or it's higher behind, don't fly this.")
        s0, s1 = min(p[0] for p in outline), max(p[0] for p in outline)
        if abs(min(xs) - s0) > OFF_OUTLINE_M or abs(max(xs) - s1) > OFF_OUTLINE_M:
            warnings.append(f"The mesh's footprint is {min(xs):.1f} m to {max(xs):.1f} m along the wall but the outline in the photo "
                            f"is {s0:.1f} m to {s1:.1f} m: one of them is out of place. Check the scale and the outline.")
    if s["high_m"] < s["low_m"]:
        return [], warnings + ["Nothing is flown round the boulder: the highest flying height is under the lowest."], ground

    places, out = ring(shape, s["relief_m"] + away, least, 2 * fx * away * (1 - s["side"] / 100))
    # Heights: what each ring looks at, and where it flies to look at it (no lower than low_m, no higher than high_m).
    rise = max(top - foot, LEAST_SIZE_M)
    step = 2 * fy * away * (1 - s["overlap"] / 100)
    count = max(math.ceil(rise / step - 1e-9), 2 if rise > LEAST_RINGS_OVER_M else 1)
    levels: list[list[float]] = []      # [height flown at, the heights looked at from there]
    for i in range(count):
        looked = foot + (i + 0.5) * rise / count
        z = min(max(looked, s["low_m"]), s["high_m"])
        if levels and abs(levels[-1][0] - z) < 1e-6:
            levels[-1].append(looked)
        else:
            levels.append([z, looked])
    made, last = [], None
    highest_look = s["high_m"] + out * fg.tan(hi_tilt - UP_SPARE)
    for j, (z, *looked) in enumerate(levels):
        at = min(sum(looked) / len(looked), highest_look)
        order = places if j % 2 == 0 else places[::-1]       # there, then back a ring up: straight up between the two
        shots = [_shot((p[0], p[1], z), (on[0], on[1], at), drone) for p, on in order]
        made.append({"kind": "around", "name": f"Round the boulder, {z:.1f} m up", "of": None, "shots": shots})
        last = shots[-1]
    if top - s["high_m"] > out * fy:
        warnings.append(f"The boulder's top, {top:.1f} m up, is above the highest flying height ({s['high_m']:.0f} m): its "
                        f"upper part is photographed from below only, or not at all.")

    if boulder.get("over"):
        if top + least > s["high_m"] + 1e-9:
            warnings.append(f"Nothing is flown above the boulder: that needs {top + least:.1f} m, {least:.1f} m clear of its "
                            f"top, and the highest flying height is {s['high_m']:.0f} m.")
        else:
            # A ring nearer in and higher, looking down at the top's edge. It's over the limit's height, so it may be
            # nearer the footprint than the rings below; the drone climbs to it where the last ring ended.
            up = min(max(away * math.sin(math.radians(-OVER_TILT)), least), s["high_m"] - top)
            z = max(top + up, s["low_m"])
            near = (z - top) / fg.tan(-OVER_TILT)
            slant = math.hypot(z - top, near)
            over, _ = ring(shape, near, 0.0, 2 * fx * slant * (1 - s["side"] / 100))
            shots = []
            if last is not None:
                via = (last["x"], last["y"], z)
                on = min((q for _, q in places), key=lambda q: math.dist(q, via[:2]))
                shots.append({**_shot(via, (on[0], on[1], top), drone), "via": True})
                first = min(range(len(over)), key=lambda i: math.dist(over[i][0], via[:2]))
                over = over[first:] + over[:first]
            shots += [_shot((p[0], p[1], z), (on[0], on[1], top), drone) for p, on in over]
            made.append({"kind": "around", "name": "Round the boulder, looking down", "of": None, "shots": shots})
            # Straight down across the top, in rows, from as far above it as the rings are out from its sides.
            zt = max(min(top + out, s["high_m"]), top + least, s["low_m"])
            above = zt - top
            rows = _spread(min(ys), max(ys), 2 * fy * above * (1 - s["overlap"] / 100))
            columns = _spread(min(xs), max(xs), 2 * fx * above * (1 - s["side"] / 100))
            end = shots[-1]
            if abs(end["y"] - rows[0]) > abs(end["y"] - rows[-1]):
                rows.reverse()
            if abs(end["x"] - columns[0]) > abs(end["x"] - columns[-1]):
                columns.reverse()
            down = []
            for i, y in enumerate(rows):
                for x in (columns if i % 2 == 0 else columns[::-1]):
                    down.append({"x": x, "y": y, "z": zt, "turn": 0.0, "tilt": max(-90.0, lo_tilt), "target": [x, y, top]})
            made.append({"kind": "around", "name": "Over the boulder's top", "of": None, "shots": down})

    every = [q for p in made for q in p["shots"]]
    behind = sum(1 for q in every if -wall.from_photographer((q["x"], q["y"], q["z"]))[1] > 0)
    block = (f"The flight goes all the way round the boulder, {out:.1f} m out from where it's taken to be, from "
             f"{min(q['z'] for q in every):.1f} m to {max(q['z'] for q in every):.1f} m up: {len(every)} photos. The photo "
             f"shows none of the air behind the boulder or beside it")
    if behind:
        block += f", and {behind} of the places are behind where the photo was taken from"
    block += (f". Before flying, walk the whole ring and a {max(s['clear_m'], 1.0):.0f} m margin each side of it and look up "
              f"for trees, branches and wires.")
    if not drone.get("obstacle_sensing"):
        block += f" The {drone['name']} doesn't sense what's in its way."
    warnings.append(block)
    return made, warnings, ground
