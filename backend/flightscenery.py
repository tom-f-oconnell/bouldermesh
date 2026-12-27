"""Passes of a drone flight that photograph what's AROUND a rock face, for the "scenery" splat the viewer draws behind a
mesh (design.md, "Scenes around meshes"; backend/splat.py fits it). flightplan.py adds them to a plan when asked to.

What was measured on the site's splats, and what's made of it here:

  - More frames from where frames already were change nothing, and a splat is no better than a blur 20 degrees round
    from the nearest view used ("Splats of web photos, measured"). What a splat lacks is views from other places. So
    nothing here is a turn on one spot alone: the same fan of views is taken from every one of 6 to 16 places, spread
    along the wall, at two distances out from it and at up to three heights, so each direction is seen from many
    places metres apart. (A turn on one spot is what the site makes a flat panorama of, for what's too far to place.)
  - The apps' walk goes round twice, facing away and then facing the rock, 4 to 25 m out, and the viewer shows a
    splat best 3 to 12 m from the rock ("From the apps' own frames"). So the places are from as near the rock as may
    be flown (relief_m + clear_m) out to scenery_out_m, and each also looks back at the rock.
  - A phone's walk frames sit where the rock does because the phone's tracking ties them to the rock's photos. A drone
    has no such tracking: its scenery photos can only be placed by matching the rock's own. So from every place one
    view looks square at the face from about the distance the face's own passes do (a "tie", marked `tie: true`), with
    a view 45 degrees to each side of it that has rock and surroundings both, which hands over to the fan outwards.
  - The walk's frames are 8 to 20 degrees of turn apart, of a camera seeing about 60: neighbours share most of what
    they see. Here views at a place are 36 degrees apart with a camera seeing 72 across (half shared), in two rows,
    one near level and one at the ground (a third shared), so each matches its neighbours and the chain from the tie
    views round to straight out is unbroken.
  - The fit gives each photo a colour correction of its own, so the camera may set its own exposure for each view; the
    upper row looks a little down so that sky is under half of a picture.

It comes to roughly 80 to 250 photos, growing with the wall: 14 or 15 at each place, 6 places for a small boulder and
up to 16 for a long or tall wall. The walk takes 200 to 600 frames, but most of those are a step apart.

Every place flown is at least relief_m + clear_m in front of the wall's plane, between low_m and high_m up, and within
scenery_out_m of the face; places are in rows, so the legs between them are short and as clear of the rock as their
ends. Nothing is known of what's behind the photographer or to the sides (trees, wires), and these passes fly there:
the warnings say how big the block of air to check by eye is. Nothing here has been flown.

No numpy, as the site runs without it.
"""
from __future__ import annotations

import math

import flightgeom as fg

TURN_STEP = 36.0            # degrees between neighbouring views at a place: half of what the Mini 2's camera sees across
TILT_LEVEL = -8.0           # the upper row's tilt: a little down, so the horizon is in the picture's upper half
TILT_GROUND = -45.0         # the lower row's: the ground from a third of the height away out to the upper row's views
LINK_TURN = 45.0            # degrees off the tie view that the views with rock and surroundings both look
COLUMN_M = 4.0              # metres between places along the wall, where the wall is long enough for that
LEAST_SPAN_M = 6.0          # the places spread at least this far along the wall, past a small boulder's sides if need be
PAST_SIDES = 0.7            # but no further past them than this share of the distance from the rock: its tie view is then 35
                            # degrees off square on, about as far round as photos of a thing still match
LEAST_RISE_M = 3.0          # the highest places are at least this far above the lowest (a boulder lower than the lowest
                            # flying height would have them all at one height), where the ceiling allows
LEVEL_M = 9.0               # the highest places are at most this far above the lowest: scenery is looked at from the ground
LEVELS = ((1.5, 1), (6.0, 2))   # places are at one height where there's under 1.5 m to spread over, two under 6 m, else three
MOST_PLACES = 16            # the most places, of 15 photos each
LEAST_PLACES = 6            # and the fewest
WIDE_M = 8.0                # places further apart along the wall than this are too few for the ground near them: it says so
LEAST_APART_M = 1.0         # places nearer each other than this give the splat no second view


def _place(wall: fg.Wall, x: float, z: float, off: float) -> tuple[float, float, float]:
    """The place (flight frame) at x along the wall and z up that's `off` in front of its plane."""
    k, m = math.cos(math.radians(wall.lean)), math.sin(math.radians(wall.lean))
    return x, (off + z * m) / k, z


def from_face(wall: fg.Wall, box: dict, p) -> float:
    """How far a place (flight frame) is from the nearest of the face, taken as its box on the wall's plane."""
    s, h = wall.on(p)
    return math.hypot(wall.off(p), max(box["s0"] - s, 0.0, s - box["s1"]), max(box["bottom"] - h, 0.0, h - box["top"]))


def _turn(deg: float) -> float:
    """A turn as -180 to 180."""
    return (deg + 180.0) % 360.0 - 180.0


def _furthest(wall: fg.Wall, box: dict, x: float, z: float, least: float, most: float) -> float | None:
    """The furthest in front of the plane (from `least`) that a place at x and z is still within `most` of the face;
    None where even `least` is too far."""
    if from_face(wall, box, _place(wall, x, z, least)) > most - 1e-6:
        return None
    lo, hi = least, max(least, most)
    for _ in range(30):
        mid = (lo + hi) / 2
        if from_face(wall, box, _place(wall, x, z, mid)) > most - 1e-6:
            hi = mid
        else:
            lo = mid
    return lo


def _views(wall: fg.Wall, box: dict, p, s: dict, drone: dict) -> list[dict]:
    """The photos taken at one place, in the order that turns the drone least: back at the rock, then out from it."""
    lo, hi = drone["tilt"]
    level, ground = min(max(TILT_LEVEL, lo), hi), min(max(TILT_GROUND, lo), hi)
    here = {"x": p[0], "y": p[1], "z": p[2]}
    on = wall.on(p)
    target = wall.flight(min(max(on[0], box["s0"]), box["s1"]), min(max(on[1], box["bottom"]), box["top"]))
    tie, moved = fg.safe(p, target, wall, drone, s)
    if tie is None or moved:        # a steep overhang is square on from below only: look at it level instead
        k = math.cos(math.radians(wall.lean))
        target = wall.flight(target[0], min(max(p[2] / k, box["bottom"]), box["top"]))
        tie, moved = fg.safe(p, target, wall, drone, s)
    if tie is None or moved:
        tie = None
    shots = []
    tilt = (tie["tilt"] + level) / 2 if tie else level      # between the two, so it shares enough with both on a wall that leans
    shots.append({**here, "turn": _turn((tie["turn"] if tie else 0.0) - LINK_TURN), "tilt": tilt})
    if tie:
        shots.append({**tie, "tie": True})
    shots.append({**here, "turn": _turn((tie["turn"] if tie else 0.0) + LINK_TURN), "tilt": tilt})
    fan = [90.0 + TURN_STEP * i for i in range(int(round(180.0 / TURN_STEP)) + 1)]      # along it, out, along it the other way
    shots += [{**here, "turn": _turn(t), "tilt": level} for t in fan]
    shots += [{**here, "turn": _turn(t), "tilt": ground} for t in reversed(fan)]
    return shots


def plan(wall: fg.Wall, box: dict, s: dict, drone: dict) -> tuple[list[dict], list[str]]:
    """The passes that photograph what's around a rock face, for its scenery splat: roughly 80 to 250 photos, growing
    with the wall (14 or 15 from each of 6 to 16 places).

    Args:
        wall: the plane the face is taken as.
        box: {"s0", "s1", "bottom", "top"}: the face on the wall, in metres.
        s: the plan's settings, all of them (clear_m, relief_m, low_m, high_m and scenery_out_m are used).
        drone: a flightgeom.DRONES entry.

    Returns:
        (passes, warnings): a pass of kind "scenery" for each height flown at, lowest first, each a row of places
        taken there and back in turn; its shots have no "at", and "tie": true where one looks square at the face. No
        passes, and a warning why, where the settings leave nowhere to fly.
    """
    least, out = s["clear_m"] + s["relief_m"], s["scenery_out_m"]
    k = math.cos(math.radians(wall.lean))
    if s["high_m"] < s["low_m"]:
        return [], ["No scenery passes: the highest flying height is under the lowest."]
    z_low = min(max(box["bottom"] * k, s["low_m"]), s["high_m"])
    z_high = min(max(box["top"] * k, z_low + LEAST_RISE_M), z_low + LEVEL_M, s["high_m"])
    levels = next((n for under, n in LEVELS if z_high - z_low < under), 3)
    if levels == 3 and (box["s1"] - box["s0"]) / (MOST_PLACES // 3 - 1) > WIDE_M:
        levels = 2          # a long wall: more places along it, rather than a third height
    heights = [z_low + (z_high - z_low) * i / max(levels - 1, 1) for i in range(levels)]

    # Along the wall: the face's own width, and past a small boulder's sides as far as the distance allowed lets it.
    width = box["s1"] - box["s0"]
    past = min(max(0.0, (LEAST_SPAN_M - width) / 2), PAST_SIDES * least)
    while past > 0.05 and any(_furthest(wall, box, x, z, least, out) is None
                              for x in (box["s0"] - past, box["s1"] + past) for z in heights):
        past *= 0.8
    past = past if past > 0.05 else 0.0
    xa, xb = box["s0"] - past, box["s1"] + past
    columns = min(max(math.ceil((xb - xa) / COLUMN_M) + 1, math.ceil(LEAST_PLACES / levels), 3), MOST_PLACES // levels)
    if (xb - xa) / (columns - 1) < LEAST_APART_M:
        columns = max(2, int((xb - xa) / LEAST_APART_M) + 1)

    passes, places, ties, near_far = [], [], 0, [least, least]
    for j, z in enumerate(heights):
        shots = []
        order = range(columns) if j % 2 == 0 else range(columns - 1, -1, -1)       # there, then back a level up
        for i in order:
            x = xa + (xb - xa) * i / (columns - 1)
            far = _furthest(wall, box, x, z, least, out)
            if far is None:
                continue
            # Near and far by turns along the rock, a zigzag, and the same at each height, so going up is a short leg.
            off = far if i % 2 and far - least >= LEAST_APART_M else least
            p = _place(wall, x, z, off)
            views = _views(wall, box, p, s, drone)
            ties += sum(1 for v in views if v.get("tie"))
            places.append(p)
            near_far[1] = max(near_far[1], off)
            shots += views
        if shots:
            passes.append({"kind": "scenery", "name": f"Around the rock, {z:.0f} m up", "of": None, "shots": shots})

    if len(places) < 3:
        return [], [f"No scenery passes: nowhere to take them from that's both {least:.1f} m clear of the rock and within "
                    f"{out:.0f} m of the face. Raise the scenery's distance out."]
    warnings = []
    ys = [p[1] for p in places]
    behind = [-wall.from_photographer(p)[1] for p in places]
    n_behind = sum(1 for b in behind if b > 0)
    block = (f"The scenery passes fly in a block of air {xb - xa:.0f} m along the rock, from {min(ys):.0f} m to {max(ys):.0f} m "
             f"out from its foot and {heights[0]:.0f} m to {heights[-1]:.0f} m up, straight from place to place: "
             f"{len(places)} places, {sum(len(p['shots']) for p in passes)} photos. The photo shows none of that air")
    if n_behind:
        block += (f", and {n_behind} of the places are behind where it was taken from, up to {max(behind):.0f} m behind"
                  f" (what's there, trees above all, nobody has looked at)")
    block += (f". Before flying, walk the whole block and a {s['clear_m']:.0f} m margin round it and look up for trees, "
              f"branches and wires.")
    if not drone.get("obstacle_sensing"):
        block += f" The {drone['name']} doesn't sense what's in its way."
    warnings.append(block)
    if near_far[1] - near_far[0] < LEAST_APART_M:
        warnings.append(f"The scenery's places are all {least:.1f} m from the rock, as {out:.0f} m out leaves no room for "
                        f"a second row: what's around will have less depth to it. Raise the scenery's distance out.")
    spread = max(xb - xa, heights[-1] - heights[0], near_far[1] - near_far[0])
    if spread < 3 * LEAST_APART_M:
        warnings.append(f"The scenery's places are within {spread:.1f} m of each other, too close for things far off to "
                        f"get a place: allow it further out, or a higher flying height.")
    if (xb - xa) / (columns - 1) > WIDE_M:
        warnings.append(f"The rock is long for one scenery flight: its places are {(xb - xa) / (columns - 1):.0f} m apart along "
                        f"it, so the ground near the rock is seen from few of them. Plan it as shorter stretches for more.")
    if not ties:
        warnings.append("No scenery photo looks square at the rock from within the flying heights, so the scenery may "
                        "not line up with the rock's model: let it fly at the face's own height.")
    return passes, warnings
