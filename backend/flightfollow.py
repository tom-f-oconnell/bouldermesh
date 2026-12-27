"""Where a drone keeps to while it follows a climber up a line (flightplan.py puts it in a plan as its "follow"): for
every place the climber may be, the one place the drone should be, looking at them.

The user sets a turn (from the climber's right, as someone facing the wall has it), how far above the climber (degrees
above level, whatever the wall's lean) and a distance. With a line, that's worked out for places along it no more than
STEP_M of the climber's way apart, bottom to top: the rail. A flying app finds the climber in its picture, takes the
rail's place nearest where they are, and moves along the rail only, never off it. With no line, the climber may be
anywhere on a sheet of the wall (the outline's box), and place() gives the same answer for any spot on it.

What a place keeps, in this order, each by the smallest change from what was asked:

  - the gimbal can show the climber: no more than its highest tilt (less GIMBAL_SPARE) below them, and no more than
    MOST_UP above them. A drone right above a climber is in the way of their rope and their belayer's sight, and one
    under them is where they fall: at MOST_UP and away_m of 4 it's still 2 m to the side
  - between low_m and high_m up: the height above the climber gives way first, then it goes further off
  - relief_m + clear_m in front of the wall's plane: the turn is brought towards square on first, then it goes
    further out
  - never nearer the climber than away_m (4 m or more, whatever's set for the rock), with SPARE_M over

Each of these moves the place smoothly as the climber moves, so the rail has no jumps; where the turn bends sharply
(as the wall's distance starts to bind), more places are put in until no step moves the drone, its turn or its tilt by
more than a little. Where what was asked can't be had, a warning says for how much of the line and why.

The climber is taken as BODY_OUT_M in front of the wall's plane. Nothing here has been flown, and nothing here knows of
the rope, the belayer, other climbers or trees: a warning says so.

No numpy, as the site runs without it.
"""
from __future__ import annotations

import math

import flightgeom as fg

STEP_M = 0.5                # the most of the climber's way between neighbouring places of the rail (the contract's)
LEAST_AWAY_M = 4.0          # the nearest a drone may ever be set to a person
MOST_AWAY_M = 30.0          # past this a Mini 2's picture of a climber is a few dozen pixels high
MOST_TURN = 85.0            # degrees to either side: at 90 the drone would be in the wall
MOST_UP = 60.0              # degrees above the climber at most: higher is over their head and their rope
GIMBAL_SPARE = 2.0          # degrees inside the gimbal's limits the rail keeps, for the app to hold the climber mid picture
BODY_OUT_M = 0.3            # the middle of a climber's body, in front of the wall's plane
SPARE_M = 0.05              # further than away_m the rail keeps, so the straight way between its places is no nearer
MOST_MOVE_M = 0.6           # the drone moves no more than this between neighbouring places of the rail
MOST_SWING = 4.0            # nor turns or tilts by more than this many degrees
LEAST_STEP_M = 0.002        # places aren't put nearer together than this of the climber's way
MOST_PLACES = 20000         # a rail longer than this isn't one line
OFF_ASKED = 2.0             # degrees off what was asked that count as not having it
SHEET_CELLS = 12            # places each way on the sheet that are tried, for its warnings and bounds


def spec_of(spec) -> tuple[dict, list[str]]:
    """What's asked of a follow, within what may be asked: ({"line", "turn", "up", "away_m"}, warnings).

    Raises:
        ValueError: with a plain sentence, where it isn't numbers.
    """
    if not isinstance(spec, dict):
        raise ValueError("how to follow the climber isn't said")
    got, warnings = {"line": spec.get("line")}, []
    for name, default, least, most, what, unit in (
            ("turn", 30.0, -MOST_TURN, MOST_TURN, "turn", "°"), ("up", 10.0, -90.0, 90.0, "angle above the climber", "°"),
            ("away_m", 6.0, LEAST_AWAY_M, MOST_AWAY_M, "distance from the climber", " m")):
        v = spec.get(name, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"the follow's {what} isn't a number")
        got[name] = min(max(float(v), least), most)
        if got[name] != float(v):
            why = " (a drone is never set nearer a person)" if name == "away_m" and v < least else ""
            warnings.append(f"The {what} asked for, {v:g}{unit}, is taken as {got[name]:g}{unit}{why}.")
    return got, warnings


def place(wall: fg.Wall, climber, spec: dict, s: dict, drone: dict) -> tuple[dict, set[str]]:
    """Where the drone is and looks while the climber is at a place (flight frame).

    Args:
        spec: from spec_of().
        s: the plan's settings (clear_m, relief_m, low_m, high_m are used).

    Returns:
        ({x, y, z, turn, tilt, climber: [x, y, z]}, which limits moved it off what was asked: of "gimbal", "above",
        "low", "high", "rock").
    """
    least = s["clear_m"] + s["relief_m"]
    k, m = math.cos(math.radians(wall.lean)), math.sin(math.radians(wall.lean))
    lo, hi = drone["tilt"]
    e_lo, e_hi = math.radians(-(hi - GIMBAL_SPARE)), math.radians(min(-(lo + GIMBAL_SPARE), MOST_UP))
    why: set[str] = set()
    e, r = math.radians(spec["up"]), spec["away_m"] + SPARE_M
    if e > e_hi:
        e, _ = e_hi, why.add("above")
    elif e < e_lo:
        e, _ = e_lo, why.add("gimbal")
    z = climber[2] + r * math.sin(e)
    zt = min(max(z, s["low_m"]), s["high_m"])
    if abs(zt - z) > 1e-9:
        why.add("low" if zt > z else "high")
        rise = (zt - climber[2]) / r
        if rise > math.sin(e_hi):
            e, r = e_hi, (zt - climber[2]) / math.sin(e_hi)
        elif rise < math.sin(e_lo):
            e, r = e_lo, (zt - climber[2]) / math.sin(e_lo)
        else:
            e = math.asin(rise)
    a, push = math.radians(spec["turn"]), 0.0
    need = least + 1e-6 - (wall.off(climber) - r * math.sin(e) * m)      # how far out square on the drone must be
    reach = r * math.cos(e) * k                                         # how far out it is at no turn at all
    if reach * math.cos(a) < need:
        why.add("rock")
        if need <= reach:
            a = math.copysign(math.acos(need / reach), a)
        else:
            a, push = 0.0, (need - reach) / k
    p = (climber[0] + r * math.sin(a) * math.cos(e), climber[1] + r * math.cos(a) * math.cos(e) + push,
         climber[2] + r * math.sin(e))
    turn, tilt = fg.aim(p, climber)
    return {"x": p[0], "y": p[1], "z": p[2], "turn": turn, "tilt": min(max(tilt, lo), hi),
            "climber": [climber[0], climber[1], climber[2]]}, why


def seen_from(q: dict) -> tuple[float, float]:
    """The turn and the angle above (degrees) a rail's place has its climber from."""
    c = q["climber"]
    dx, dy, dz = q["x"] - c[0], q["y"] - c[1], q["z"] - c[2]
    return math.degrees(math.atan2(dx, dy)), math.degrees(math.atan2(dz, math.hypot(dx, dy)))


def _jump(a: dict, b: dict) -> bool:
    return (math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) > MOST_MOVE_M
            or abs(a["turn"] - b["turn"]) > MOST_SWING or abs(a["tilt"] - b["tilt"]) > MOST_SWING)


WHY = {"low": "it flies no lower than {low_m:g} m", "high": "it flies no higher than {high_m:g} m",
       "rock": "it keeps {least:g} m from the rock", "above": f"it's never more than {MOST_UP:.0f}° above a climber",
       "gimbal": "its camera looks up only so far"}


def _off_asked(spec: dict, q: dict) -> tuple[float, float]:
    turn, up = seen_from(q)
    return abs(turn - spec["turn"]), abs(up - spec["up"])


def _because(reasons: set[str], s: dict) -> str:
    said = [WHY[r].format(low_m=s["low_m"], high_m=s["high_m"], least=s["clear_m"] + s["relief_m"])
            for r in ("low", "high", "rock", "above", "gimbal") if r in reasons]
    return ", and ".join(said) if said else "of the limits"


def follow(wall: fg.Wall, outline, line_points_sh, spec: dict, s: dict, drone: dict) -> tuple[dict, list[str]]:
    """A plan's "follow": the rail for a climber on a line, or the sheet they may be on where there's no line.

    Args:
        wall: the plane the face is taken as.
        outline: [(s, h), ...]: the face's edge on the wall, metres (its box is the sheet; not used with a line).
        line_points_sh: [(s, h), ...] on the wall, bottom to top, or None.
        spec: {"line": id or None, "turn", "up", "away_m"} as the flight's document has it.
        s: the plan's settings, all of them.
        drone: a flightgeom.DRONES entry.

    Returns:
        ({"line", "name", "turn", "up", "away_m", "rail": [{x, y, z, turn, tilt, climber: [x, y, z]}, ...],
          "length_m"}, warnings) with a line; without one "rail" is None and there's "sheet": {s0, s1, h0, h1} and
        "box": {x0, x1, y0, y1, z0, z1}, which the drone's places for that sheet are within.

    Raises:
        ValueError: with a plain sentence, where the line, outline, spec or settings can't give one.
    """
    asked, warnings = spec_of(spec)
    if s["high_m"] < s["low_m"]:
        raise ValueError("the highest flying height is under the lowest, so there's nowhere to follow from")
    out = {"line": asked["line"] if line_points_sh is not None else None, "name": str(spec.get("name") or ""),
           "turn": asked["turn"], "up": asked["up"], "away_m": asked["away_m"]}

    def at(sh) -> tuple[dict, set[str]]:
        return place(wall, wall.flight(sh[0], sh[1], BODY_OUT_M), asked, s, drone)

    def points(what, least: int) -> list[tuple[float, float]]:
        try:
            pts = [(float(p[0]), float(p[1])) for p in what]
        except (TypeError, ValueError, IndexError):
            raise ValueError("the places on the wall aren't a list of (along, up) in metres") from None
        if len(pts) < least or not all(math.isfinite(v) for p in pts for v in p):
            raise ValueError(f"it takes at least {least} places on the wall")
        return pts

    tell = (f"Following a climber: the {drone['name']} doesn't sense what's in its way, and the plan knows nothing of the "
            f"rope, the belayer, other climbers, or trees. Agree it with the climber, keep a hand on the sticks, and stop "
            f"if it drifts nearer than {asked['away_m']:g} m.")
    if line_points_sh is None:
        pts = points(outline, 2)
        sheet = {"s0": min(p[0] for p in pts), "s1": max(p[0] for p in pts),
                 "h0": min(p[1] for p in pts), "h1": max(p[1] for p in pts)}
        tried, off = [], 0
        for i in range(SHEET_CELLS + 1):
            for j in range(SHEET_CELLS + 1):
                q, why = at((sheet["s0"] + (sheet["s1"] - sheet["s0"]) * i / SHEET_CELLS,
                             sheet["h0"] + (sheet["h1"] - sheet["h0"]) * j / SHEET_CELLS))
                tried.append((q, why))
                off += max(_off_asked(asked, q)) > OFF_ASKED
        box = {f"{axis}{n}": pick(q[axis] for q, _ in tried) for axis in "xyz" for n, pick in ((0, min), (1, max))}
        if off:
            reasons = set().union(*(why for q, why in tried if max(_off_asked(asked, q)) > OFF_ASKED))
            warnings.append(
                f"The drone can't be {asked['turn']:g}° round and {asked['up']:g}° above the climber over about "
                f"{100 * off / len(tried):.0f}% of the face (it's up to {max(_off_asked(asked, q)[0] for q, _ in tried):.0f}° off "
                f"in turn and {max(_off_asked(asked, q)[1] for q, _ in tried):.0f}° in height there): {_because(reasons, s)}.")
        warnings.append(tell)
        return {**out, "rail": None, "sheet": sheet, "box": box}, warnings

    pts = points(line_points_sh, 2)
    length = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    if length < 0.05:
        raise ValueError("the line to follow has no length")
    way = []            # (metres along the line, (s, h))
    done = 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        d = math.dist(a, b)
        n = max(math.ceil(d / STEP_M - 1e-9), 1)
        for j in range(n if i < len(pts) - 2 else n + 1):
            way.append((done + d * j / n, (a[0] + (b[0] - a[0]) * j / n, a[1] + (b[1] - a[1]) * j / n)))
        done += d
    rail = [(t, sh, *at(sh)) for t, sh in way]
    # More places wherever a step would move the drone, its turn or its tilt by more than a little.
    i = 0
    while i < len(rail) - 1:
        a, b = rail[i], rail[i + 1]
        if _jump(a[2], b[2]) and b[0] - a[0] > LEAST_STEP_M:
            if len(rail) >= MOST_PLACES:
                raise ValueError("the line to follow is too long or too tangled for one rail")
            sh = ((a[1][0] + b[1][0]) / 2, (a[1][1] + b[1][1]) / 2)
            rail.insert(i + 1, ((a[0] + b[0]) / 2, sh, *at(sh)))
        else:
            i += 1
    # How much of the line doesn't have what was asked, and why.
    off_m, reasons, worst = 0.0, set(), [0.0, 0.0]
    for i, (t, _, q, why) in enumerate(rail):
        turn_off, up_off = _off_asked(asked, q)
        if max(turn_off, up_off) > OFF_ASKED:
            before = t - rail[i - 1][0] if i else 0.0
            after = rail[i + 1][0] - t if i < len(rail) - 1 else 0.0
            off_m += (before + after) / 2
            reasons |= why
            worst = [max(worst[0], turn_off), max(worst[1], up_off)]
    if off_m > 0:
        warnings.append(
            f"The drone can't be {asked['turn']:g}° round and {asked['up']:g}° above the climber for {off_m:.1f} m of the "
            f"line's {length:.1f} m (it's up to {worst[0]:.0f}° off in turn and {worst[1]:.0f}° in height there): "
            f"{_because(reasons, s)}.")
    furthest = max(math.dist((q["x"], q["y"], q["z"]), q["climber"]) for _, _, q, _ in rail)
    if furthest > asked["away_m"] + 1.0:
        warnings.append(f"For part of the line the drone is up to {furthest:.1f} m from the climber, not {asked['away_m']:g} m: "
                        f"that's as near as the flying heights and the rock's distance let it be.")
    warnings.append(tell)
    return {**out, "rail": [q for _, _, q, _ in rail], "length_m": length}, warnings
