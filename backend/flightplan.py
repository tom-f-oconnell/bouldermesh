"""A drone flight planned over a rock face from one photo of it: what to photograph, from where, and how it's split into
batteries. The page (frontend/flight.html) edits a flight's document; plan() turns that into waypoints, the same way each
time, so that what was approved can be told from what the document gives now (its key).

What a flight covers, each as passes of shots:

  face      all the rock the photo shows, in columns up and down it. Where the rock runs off the photo's top or bottom it's
            followed on: down to its foot, and up to the settings' ceiling, in shots marked "beyond", which are only to be
            flown while the drone's own picture still shows rock. A height, or a place in the photo and a margin past it,
            stops it sooner
  line      nearer, along each climb's line, from several directions at once (LINE_VIEWS)
  hold      nearest, round holds marked on it (flightholds.py)
  scenery   away from the rock, for the splat of what's around it (flightscenery.py)

Every shot of the rock goes through flightgeom.safe(), and every place is in front of one plane, so the straight way from
any to any other is as far from the rock as its ends are.

This only plans. Nothing here flies: places are in metres from the wall's foot, for an app that lines the drone up with
the wall first. Latitudes and longitudes in the file to download are from the photographer's phone, metres out, and
aren't to be flown to near rock.
"""
from __future__ import annotations

import hashlib
import json
import math

import flightgeom as fg
import flightholds
import flightscenery

VERSION = 1             # goes up when the same document gives a different plan, so that what was approved is asked again
MOST_SHOTS = 4000       # in one plan: some eight batteries' work
MOST_LINES, MOST_POINTS, MOST_HOLDS = 60, 400, 200
AWAY_GUESS = 12.0       # metres to the wall, to draw a plan with before its size is said
SETTLE_S = 1.0          # stopping and steadying at each shot
CLOSED = 0.005          # an outline nearer than this share of the photo to its edge runs off it
CELLS = 300             # places on the face looked at to say how much of it is covered
SEEN_LEAST = 3          # photos a place needs to count as covered
EDGE_ON = 65.0          # degrees off square on past which a photo of a place doesn't count
DEGREE_M = 111320.0     # metres in a degree of latitude

# setting: (default, least, most)
NUMBERS = {
    "face_away_m": (8.0, 2.0, 40.0),
    "line_away_m": (5.0, 1.5, 30.0),
    "hold_away_m": (3.0, 1.5, 20.0),
    "clear_m": (3.0, 1.5, 20.0),        # the least distance ever from the rock
    "relief_m": (1.0, 0.0, 10.0),       # how far rock may stand out from the plane the wall is taken as
    "low_m": (2.0, 1.0, 20.0),
    "high_m": (60.0, 3.0, 120.0),       # 120 m (400 ft) above the ground is the usual legal ceiling
    "overlap": (80.0, 50.0, 95.0),
    "side": (70.0, 40.0, 95.0),
    "margin_m": (1.0, 0.0, 10.0),
    "speed_ms": (1.5, 0.3, 5.0),
    "battery_min": (18.0, 4.0, 40.0),
    "hold_mm": (0.5, 0.05, 5.0),
    "scenery_out_m": (12.0, 4.0, 40.0),
}
CHOICES = {"drone": ("mini2", tuple(fg.DRONES)), "line_views": ("few", ("few", "more", "most")), "face_views": (1, (1, 3))}
CAMERA = {"hfov": (66.0, 5.0, 130.0), "pitch": (0.0, -60.0, 60.0), "roll": (0.0, -45.0, 45.0), "turn": (0.0, -70.0, 70.0),
          "lean": (0.0, -60.0, 45.0), "eye_m": (fg.EYE_M, -30.0, 100.0)}
FACE_TURNS = {1: (0.0,), 3: (0.0, -25.0, 25.0)}
# from its right by the first, from above by the second (degrees): a gimbal looks up 20 at most
LINE_VIEWS = {
    "few": ((0, 0), (-30, 0), (30, 0), (0, 25), (0, -15)),
    "more": tuple((t, u) for t in (-35, 0, 35) for u in (-15, 0, 25)),
    "most": tuple((t, u) for t in (-50, -25, 0, 25, 50) for u in (-15, 0, 25)),
}


# ---- the document ----------------------------------------------------------------------------------------------------

def _num(v, what: str, least: float = -math.inf, most: float = math.inf) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what} isn't a number")
    return min(max(float(v), least), most)


def _point(v, what: str) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError(f"{what} isn't a point of the photo")
    return [round(_num(x, what, 0.0, 1.0), 5) for x in v]


def _points(v, what: str, least: int) -> list[list[float]]:
    if not isinstance(v, (list, tuple)) or not least <= len(v) <= MOST_POINTS:
        raise ValueError(f"{what} needs {least} to {MOST_POINTS} points")
    return [_point(p, what) for p in v]


def _several(v, what: str, most: int) -> list[dict]:
    if not isinstance(v, (list, tuple)) or len(v) > most or not all(isinstance(x, dict) for x in v):
        raise ValueError(f"{what} aren't a list of at most {most}")
    return list(v)


def _limit(v, what: str) -> dict:
    kind = (v or {"kind": "rock"}).get("kind") if isinstance(v, (dict, type(None))) else None
    if kind == "rock":
        return {"kind": "rock"}
    if kind == "height":
        return {"kind": "height", "m": _num(v.get("m"), f"{what}'s height", 0.0, 1000.0)}
    if kind == "point":
        return {"kind": "point", "at": _point(v.get("at"), what), "margin_m": _num(v.get("margin_m", 2.0), f"{what}'s margin", 0.0, 100.0)}
    raise ValueError(f"{what} isn't one of all the way, a height or a place")


def clean(doc) -> dict:
    """A flight's document with everything it may hold in it, defaults where it says nothing, and numbers kept within
    their bounds; anything else in it is left out.

    Raises:
        ValueError: something in it isn't what it should be, in words for the page.
    """
    if not isinstance(doc, dict):
        raise ValueError("a flight's document is an object")
    out = {"v": 1, "face": bool(doc.get("face", True)), "scenery": bool(doc.get("scenery", False))}
    out["outline"] = None if doc.get("outline") is None else _points(doc["outline"], "the wall's outline", 3)
    out["lines"] = [{"id": str(x.get("id") or f"l{i}")[:40], "name": str(x.get("name") or "")[:120], "pts": _points(x.get("pts"), "a line", 2),
                     "from": x.get("from") if x.get("from") in ("topo", "mesh") else "drawn", "on": bool(x.get("on", True))}
                    for i, x in enumerate(_several(doc.get("lines") or [], "lines", MOST_LINES))]
    out["holds"] = [{"id": str(x.get("id") or f"h{i}")[:40], "name": str(x.get("name") or "")[:120], "at": _point(x.get("at"), "a hold"),
                     "r_m": _num(x.get("r_m") or 0.12, "a hold's size", 0.02, 1.0), "role": str(x.get("role") or "")[:20],
                     "from": "beta" if x.get("from") == "beta" else "drawn", "out_m": _num(x.get("out_m") or 0.0, "how far a hold stands out", -10.0, 10.0),
                     "on": bool(x.get("on", True))}
                    for i, x in enumerate(_several(doc.get("holds") or [], "holds", MOST_HOLDS))]
    out["top"], out["bottom"] = _limit(doc.get("top"), "the top"), _limit(doc.get("bottom"), "the bottom")
    scale = doc.get("scale")
    if scale is None:
        out["scale"] = None
    elif isinstance(scale, dict) and scale.get("kind") == "away":
        out["scale"] = {"kind": "away", "m": _num(scale.get("m"), "the distance to the wall", 0.5, 500.0)}
    elif isinstance(scale, dict) and scale.get("kind") == "length":
        pts = _points(scale.get("pts"), "the known length", 2)[:2]
        if math.dist(*pts) < 0.005:
            raise ValueError("the known length's two points are on top of each other")
        out["scale"] = {"kind": "length", "pts": pts, "m": _num(scale.get("m"), "the known length", 0.05, 500.0)}
    else:
        raise ValueError("the wall's size is a distance to it or a known length")
    out["foot"] = None if doc.get("foot") is None else _point(doc["foot"], "the wall's foot")
    camera, settings, place = doc.get("camera") or {}, doc.get("settings") or {}, doc.get("place")
    if not isinstance(camera, dict) or not isinstance(settings, dict) or not isinstance(place, (dict, type(None))):
        raise ValueError("the camera, settings or place isn't an object")
    out["camera"] = {k: _num(camera.get(k, d), f"the camera's {k}", lo, hi) for k, (d, lo, hi) in CAMERA.items()}
    out["place"] = place and {"lat": _num(place.get("lat"), "the latitude", -90, 90), "lng": _num(place.get("lng"), "the longitude", -180, 180),
                              "bearing": _num(place.get("bearing"), "the bearing") % 360}
    out["settings"] = {k: _num(settings.get(k, d), k, lo, hi) for k, (d, lo, hi) in NUMBERS.items()}
    for k, (d, among) in CHOICES.items():
        out["settings"][k] = settings.get(k, d)
        if isinstance(out["settings"][k], bool) or out["settings"][k] not in among:
            raise ValueError(f"{k} isn't one of {', '.join(map(str, among))}")
    return out


def key(doc: dict, photo: str) -> str:
    """What a plan is known by: the same for the same document (clean()'s) of the same photo (its hash)."""
    return hashlib.sha256(json.dumps([VERSION, photo, doc], sort_keys=True).encode()).hexdigest()[:24]


# ---- the wall --------------------------------------------------------------------------------------------------------

def wall_of(doc: dict, aspect: float) -> fg.Wall:
    """The plane a document's photo shows, at the distance it gives or the one that makes its known length right.

    Raises:
        ValueError: the photo doesn't look at the wall where its foot or the known length is marked.
    """
    c = doc["camera"]
    camera = fg.Camera(aspect, c["hfov"], c["pitch"], c["roll"])

    def at(away: float) -> fg.Wall:
        return fg.Wall(camera, away, doc["foot"], c["turn"], c["lean"], c["eye_m"])
    scale = doc["scale"] or {"kind": "away", "m": AWAY_GUESS}
    if scale["kind"] == "away":
        return at(scale["m"])
    away = AWAY_GUESS
    for _ in range(60):     # the length grows nearly as the distance does
        wall = at(away)
        a, b = (wall.at(p) for p in scale["pts"])
        if a is None or b is None:
            raise ValueError("the known length is marked where the photo doesn't look at the wall")
        grow = scale["m"] / max(math.dist(a, b), 1e-9)
        away *= grow
        if not 0.05 < away < 5000:
            break
        if abs(grow - 1) < 1e-9:
            return at(away)
    raise ValueError("the known length doesn't fit this wall: check its two points, and the camera's tilt and lean")


class Face:
    """The part of the wall to cover: the outline on the wall, and how far down and up to go at each place along it."""

    def __init__(self, doc: dict, wall: fg.Wall):
        self.wall, s = wall, doc["settings"]
        self.cos = math.cos(math.radians(wall.lean))
        corners = doc["outline"] or [[0, 0], [1, 0], [1, 1], [0, 1]]
        self.poly, self.lost = [], False      # (s, h, whether there it runs off the photo's top, or its bottom)
        for a, b in zip(corners, corners[1:] + corners[:1]):
            for i in range(8):      # in short steps, so that where some of an edge misses the wall the rest is kept
                p = [a[0] + (b[0] - a[0]) * i / 8, a[1] + (b[1] - a[1]) * i / 8]
                hit = wall.at(p)
                if hit is None:
                    self.lost = True
                    continue
                self.poly.append((*hit, p[1] <= CLOSED, p[1] >= 1 - CLOSED))
        if len(self.poly) < 3:
            raise ValueError("the photo hardly looks at the wall: check the camera's tilt and the wall's turn")
        self.s0, self.s1 = min(p[0] for p in self.poly), max(p[0] for p in self.poly)
        self.ceiling = s["high_m"] / self.cos
        self.margin = s["margin_m"]
        self.most = self._place(doc["top"], 1, math.inf)
        self.least = self._place(doc["bottom"], -1, -math.inf)
        self.all_up, self.all_down = doc["top"]["kind"] == "rock", doc["bottom"]["kind"] == "rock"

    def _place(self, limit: dict, way: int, none: float) -> float:
        if limit["kind"] == "height":
            return limit["m"] / self.cos
        if limit["kind"] == "point":
            hit = self.wall.at(limit["at"])
            if hit is None:
                raise ValueError(f"the {'top' if way > 0 else 'bottom'} is marked where the photo doesn't look at the wall")
            return hit[1] + way * limit["margin_m"]
        return none

    def clip(self, low: float, high: float) -> tuple[float, float] | None:
        """A stretch up the wall (h) kept within the limits, the ground and the ceiling; None if nothing's left."""
        low, high = max(low, self.least, 0.0), min(high, self.most, self.ceiling)
        return (low, high) if high > low else None

    def column(self, s: float) -> tuple[float, float, bool] | None:
        """From how far up to how far up to go at s along the wall, and whether the rock goes on above the photo there."""
        low = high = None
        for a, b in zip(self.poly, self.poly[1:] + self.poly[:1]):
            if a[0] == b[0] or not min(a[0], b[0]) <= s <= max(a[0], b[0]):
                continue
            h = a[1] + (b[1] - a[1]) * (s - a[0]) / (b[0] - a[0])
            if low is None or h < low[0]:
                low = (h, a[3] and b[3])
            if high is None or h > high[0]:
                high = (h, a[2] and b[2])
        if low is None or high is None:
            return None
        got = self.clip(-math.inf if low[1] else low[0] - self.margin, math.inf if high[1] else high[0] + self.margin)
        return (*got, high[1]) if got else None


# ---- the passes ------------------------------------------------------------------------------------------------------

def spread(low: float, high: float, step: float, inset: float = 0.0) -> list[float]:
    """Places from low to high, evenly, no further apart than step, the first and last `inset` in from the ends."""
    inset = min(inset, (high - low) / 2)
    low, high = low + inset, high - inset
    n = max(1, math.ceil((high - low) / step - 1e-9))
    return [low + (high - low) * i / n for i in range(n + 1)] if high - low > 1e-6 else [(low + high) / 2]


def _shoot(wall: fg.Wall, drone: dict, st: dict, s: float, h: float, turn: float, up: float, away: float) -> dict | None:
    target = wall.flight(s, h)
    shot, _ = fg.safe(fg.look_from(target, turn, up, away + st["relief_m"], wall.lean), target, wall, drone, st)
    if shot is None:
        return None
    shot["at"] = [s, h]
    seen = wall.photo(s, h)
    if seen is None or seen[1] < 0:
        shot["beyond"] = True
    return shot


def _same(a: dict, b: dict) -> bool:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) < 0.25 and abs(a["tilt"] - b["tilt"]) < 4 and abs(a["turn"] - b["turn"]) < 4


def face_passes(face: Face, wall: fg.Wall, drone: dict, st: dict) -> tuple[list[dict], int]:
    """The whole face in columns, up one and down the next; and how many views no safe place has."""
    (fx, fy), away, passes, lost = fg.field(drone), st["face_away_m"], [], 0
    across, up = 2 * fx * away * (1 - st["side"] / 100), 2 * fy * away * (1 - st["overlap"] / 100)
    columns = spread(face.s0, face.s1, across)
    if len(columns) > MOST_SHOTS:
        raise ValueError("the wall comes out far too wide to fly: outline the part to cover, or check its size")
    for turn in FACE_TURNS[st["face_views"]]:
        shots, rising = [], True
        for s in columns:
            # just inside the outline's ends, where a corner would leave no height to cover
            got = face.column(min(max(s, face.s0 + 1e-3), face.s1 - 1e-3))
            if got is None:
                continue
            rows = spread(got[0], got[1], up, 0.5 * fy * away)
            for h in rows if rising else rows[::-1]:
                shot = _shoot(wall, drone, st, s, h, turn, 0, away)
                lost += shot is None
                if shot and not (shots and _same(shots[-1], shot)):
                    shots.append(shot)
            rising = not rising
            if len(shots) > MOST_SHOTS:
                raise ValueError(f"covering all of it takes more than {MOST_SHOTS} photos: outline less of it, stop lower, or fly further from it")
        if shots:
            name = "The whole face" if not turn else f"The whole face, from the {'right' if turn > 0 else 'left'}"
            passes.append({"kind": "face", "name": name, "of": None, "shots": shots})
    return passes, lost


def along(pts: list[tuple[float, float]], step: float, past: float) -> list[tuple[float, float]]:
    """Places along a line no further apart than step, carried on straight past its ends by `past`."""
    pts = [p for i, p in enumerate(pts) if not i or math.dist(p, pts[i - 1]) > 1e-6]
    if len(pts) < 2:
        return pts

    def on(a, b):
        k = past / math.dist(a, b)
        return b[0] + (b[0] - a[0]) * k, b[1] + (b[1] - a[1]) * k
    if past:
        pts = [on(pts[1], pts[0]), *pts, on(pts[-2], pts[-1])]
    ends = [0.0]
    for a, b in zip(pts, pts[1:]):
        ends.append(ends[-1] + math.dist(a, b))
    out, i = [], 0
    for want in spread(0.0, ends[-1], step):
        while i < len(pts) - 2 and ends[i + 1] < want:
            i += 1
        k = (want - ends[i]) / (ends[i + 1] - ends[i])
        out.append((pts[i][0] + (pts[i + 1][0] - pts[i][0]) * k, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * k))
    return out


def line_pass(line: dict, face: Face, wall: fg.Wall, drone: dict, st: dict) -> tuple[dict | None, int]:
    """One climb's line, up it and down it again from each direction in turn; and how many views no safe place has."""
    away, lost, shots = st["line_away_m"], 0, []
    pts = [hit for hit in (wall.at(p) for p in line["pts"]) if hit]
    if len(pts) < 2:
        return None, 0
    step = 2 * fg.field(drone)[1] * away * (1 - st["overlap"] / 100)
    if sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) / step * len(LINE_VIEWS[st["line_views"]]) > MOST_SHOTS:
        raise ValueError(f"a line takes more than {MOST_SHOTS} photos: check the wall's size, or fly further from it")
    places = [p for p in along(pts, step, st["margin_m"]) if max(face.least, 0) - 1e-6 <= p[1] <= min(face.most, face.ceiling) + 1e-6]
    for turn, up in sorted(LINE_VIEWS[st["line_views"]]):
        strand = []
        for s, h in places:
            shot = _shoot(wall, drone, st, s, h, turn, up, away)
            lost += shot is None
            if shot and not (strand and _same(strand[-1], shot)):
                strand.append(shot)
        if shots and strand and _leg(shots[-1], strand[-1]) < _leg(shots[-1], strand[0]):
            strand.reverse()
        shots += strand
    return ({"kind": "line", "name": line["name"] or "A line", "of": line["id"], "shots": shots} if shots else None), lost


def _leg(a: dict, b: dict) -> float:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))


def batteries(shots: list[dict], start: dict, drone: dict, st: dict) -> tuple[list[dict], float]:
    """The shots in order, split so that each battery's include getting there from the start and back to it; and how
    far is flown in all, in metres. Each stops for every photo, no sooner after the last than the camera can take one."""
    flights, length, first, spent, at = [], 0.0, 0, 0.0, start
    for i, shot in enumerate(shots):
        leg = _leg(at, shot)
        takes = max(leg / st["speed_ms"] + SETTLE_S, drone["shot_s"])
        if i > first and (spent + takes + _leg(shot, start) / st["speed_ms"]) / 60 > st["battery_min"]:
            home = _leg(at, start)
            flights.append({"from": first, "to": i - 1, "minutes": (spent + home / st["speed_ms"]) / 60})
            leg = _leg(start, shot)
            length, first, spent = length + home, i, 0.0
            takes = max(leg / st["speed_ms"] + SETTLE_S, drone["shot_s"])
        length, spent, at = length + leg, spent + takes, shot
    if shots:
        home = _leg(at, start)
        flights.append({"from": first, "to": len(shots) - 1, "minutes": (spent + home / st["speed_ms"]) / 60})
        length += home
    return flights, length


def covered(face: Face, wall: fg.Wall, shots: list[dict], drone: dict) -> float | None:
    """The share of the face (as the photo and the limits have it) that SEEN_LEAST photos see, none too edge on."""
    n = max(4, round(math.sqrt(CELLS)))
    spots = []
    for i in range(n):
        s = face.s0 + (face.s1 - face.s0) * (i + 0.5) / n
        got = face.column(s)
        if got:
            spots += [wall.flight(s, got[0] + (got[1] - got[0]) * (j + 0.5) / n) for j in range(n)]
    if not spots:
        return None
    fx, fy = fg.field(drone)
    m, k = math.sin(math.radians(wall.lean)), math.cos(math.radians(wall.lean))
    normal, least = (0.0, k, -m), math.cos(math.radians(EDGE_ON))
    looks = [((q["x"], q["y"], q["z"]), *fg.looking(q["turn"], q["tilt"])) for q in shots]
    good = 0
    for p in spots:
        seen = 0
        for c, right, up, ahead in looks:
            d = (p[0] - c[0], p[1] - c[1], p[2] - c[2])
            z = fg.dot(d, ahead)
            if z > 0 and abs(fg.dot(d, right)) <= fx * z and abs(fg.dot(d, up)) <= fy * z and -fg.dot(d, normal) >= least * math.sqrt(fg.dot(d, d)):
                seen += 1
                if seen == SEEN_LEAST:
                    good += 1
                    break
    return good / len(spots)


# ---- the plan --------------------------------------------------------------------------------------------------------

def _rounded(v, places: int = 3):
    if isinstance(v, float):
        return round(v, places)
    if isinstance(v, dict):
        return {k: _rounded(x, places) for k, x in v.items()}
    return [_rounded(x, places) for x in v] if isinstance(v, (list, tuple)) else v


def plan(doc: dict, aspect: float, photo: str) -> dict:
    """The plan a document (clean()'s) gives.

    Args:
        aspect: the photo's width over its height. photo: its hash.

    Returns:
        {key, problems, warnings, passes, wall, limits, flights, stats, start, photographer}: problems each stop it
        being approved. One that can't be worked out at all has problems and no passes.
    """
    st, problems, warnings = doc["settings"], [], []
    out = {"key": key(doc, photo), "problems": problems, "warnings": warnings, "passes": [], "wall": None, "limits": None, "flights": [],
           "stats": None, "start": None, "photographer": None}
    drone = fg.DRONES[st["drone"]]
    if doc["scale"] is None:
        problems.append("Say how big the wall is first: how far away it was, or a known length on it. Until then this is drawn as if it were "
                        f"{AWAY_GUESS:.0f} m away.")
    lines, holds = [x for x in doc["lines"] if x["on"]], [x for x in doc["holds"] if x["on"]]
    if not (doc["face"] or lines or holds or doc["scenery"]):
        problems.append("There's nothing to photograph: choose the whole face, a line, a hold or the surroundings.")
    if st["high_m"] <= st["low_m"]:
        problems.append("The highest it may fly is no higher than the lowest.")
    try:
        wall = wall_of(doc, aspect)
        face = Face(doc, wall)
        passes, box = _passes(doc, face, wall, drone, st, lines, holds, warnings)
    except ValueError as e:
        problems.append(str(e)[:1].upper() + str(e)[1:] + ".")
        return out
    shots = [q for p in passes for q in p["shots"]]
    if not shots and not problems:
        problems.append("No photo can be taken within these limits: check the heights, and how near the rock it may go.")
    if len(shots) > MOST_SHOTS:
        problems.append(f"That's {len(shots):,} photos, more than the {MOST_SHOTS:,} one plan may have: cover less of it, or make two flights.")
        passes, shots = [], []
    least = st["clear_m"] + st["relief_m"]
    near = min((wall.off((q["x"], q["y"], q["z"])) for q in shots), default=None)
    if near is not None and near < least - 1e-3 or any(not st["low_m"] - 1e-3 <= q["z"] <= st["high_m"] + 1e-3 for q in shots):
        raise AssertionError("a planned place is outside the limits")       # a mistake here, never to be shown as a plan
    ahead = max(st["face_away_m"] + st["relief_m"], least)
    z = min(max(fg.EYE_M, st["low_m"]), st["high_m"])
    start = {"x": 0.0, "y": ahead + max(0.0, z * fg.tan(wall.lean)), "z": z, "turn": 0.0, "tilt": 0.0}
    while wall.off((start["x"], start["y"], start["z"])) < least:       # off a wall that overhangs
        start["y"] += 0.25
    flights, length = batteries(shots, start, drone, st)
    if len(shots) and st["battery_min"] > 0.7 * drone["minutes"]:
        warnings.append(f"{st['battery_min']:.0f} minutes a battery is most of the {drone['minutes']:.0f} the {drone['name']} has in still air: leave more to come back on.")
    longest = max((f["minutes"] for f in flights), default=0)
    if longest > st["battery_min"] + 0.01:
        problems.append("Even one photo there and back takes more than a battery: check the wall's size.")
    if any(q.get("beyond") for q in shots) and doc["top"]["kind"] == "rock":
        warnings.append(f"The rock goes on above the photo, so columns carry on up to {st['high_m']:.0f} m. Those photos are only to be taken while the drone still "
                        "sees rock. If you know about how high it is, set a height: the count and the time will be nearer the truth.")
    if any(q.get("beyond") for q in shots) and doc["top"]["kind"] != "rock":
        warnings.append("Some of it is above what the photo shows, so nothing there is known of but that you asked for it: look before flying it.")
    if not drone["obstacle_sensing"]:
        warnings.append(f"The {drone['name']} can't sense anything in front of it, and GPS alone drifts by a metre or two. Trees, ledges, ropes and wires between it "
                        "and the wall aren't in this plan.")
    far = [abs(p[0]) for p in face.poly]
    if doc["face"] and doc["outline"] is None:
        warnings.append("All of the photo is taken as rock: outline the wall to leave out sky, trees and ground.")
    if face.lost and doc["face"] and max(far) > 0:
        warnings.append("Part of what's outlined isn't on the wall as it's turned and leaning, so it's left out.")
    mm = lambda away: fg.mm_per_px(drone, away + st["relief_m"])      # noqa: E731 - of rock on the plane: nearer rock is finer
    kinds = {p["kind"] for p in passes}
    out["photographer"] = {"x": -wall.origin[0] * wall.along[0] - wall.origin[2] * wall.along[2],
                           "y": -wall.origin[0] * wall.out[0] - wall.origin[2] * wall.out[2], "z": -wall.origin[1]}
    seen = [q for p in passes if p["kind"] != "scenery" for q in p["shots"]]
    out["stats"] = {"shots": len(shots), "minutes": sum(f["minutes"] for f in flights), "batteries": len(flights), "length_m": length if shots else 0.0,
                    "highest_m": max((q["z"] for q in shots), default=None), "lowest_m": min((q["z"] for q in shots), default=None),
                    "nearest_m": near - st["relief_m"] if near is not None else None,
                    "face_mm": mm(st["face_away_m"]) if "face" in kinds else None, "line_mm": mm(st["line_away_m"]) if "line" in kinds else None,
                    "hold_mm": max((p["mm_px"] for p in passes if p["kind"] == "hold"), default=None),
                    "covered": covered(face, wall, seen, drone) if "face" in kinds else None,
                    "beyond": sum(1 for q in shots if q.get("beyond"))}
    for q in shots:
        if q.get("at"):
            at = wall.photo(*q["at"])
            q["photo"] = at and [at[0], at[1]]
    out.update(passes=passes, flights=flights, start=start)
    corners = [wall.photo(s, h) for s, h in ((box["s0"], box["top"]), (box["s1"], box["top"]), (box["s1"], box["bottom"]), (box["s0"], box["bottom"]))]
    out["wall"] = {**box, "open_top": any(p[2] for p in face.poly), "lean": wall.lean, "turn": wall.turn, "away": wall.away, "photo_box": corners}
    out["limits"] = {"top_line": _across(face, wall, face.most), "bottom_line": _across(face, wall, face.least)}
    keyed = out["key"]
    got = _rounded(out)
    got["key"] = keyed
    return got


def _across(face: Face, wall: fg.Wall, h: float) -> list | None:
    """A limit, as a line across the photo where the face is; None where there's none."""
    if not math.isfinite(h):
        return None
    pts = [wall.photo(face.s0 + (face.s1 - face.s0) * i / 20, h) for i in range(21)]
    return [list(p) for p in pts if p] or None


def _passes(doc: dict, face: Face, wall: fg.Wall, drone: dict, st: dict, lines: list[dict], holds: list[dict],
            warnings: list[str]) -> tuple[list[dict], dict]:
    """Every pass, in the order they're flown (wide ones first, so that there's something of it all if the rest isn't
    flown), and the box on the wall they're of."""
    passes, lost, marks = [], 0, []
    if doc["face"]:
        got, n = face_passes(face, wall, drone, st)
        passes, lost = passes + got, lost + n
    for line in lines:
        got, n = line_pass(line, face, wall, drone, st)
        lost += n
        if got:
            passes.append(got)
        else:
            warnings.append(f"Nothing of {line['name'] or 'a line'} is between the top and bottom you set, or no safe place sees it: it's left out.")
    marked = []
    for hold in holds:
        hit = wall.at(hold["at"], hold["out_m"])
        if hit is None:
            warnings.append(f"{hold['name'] or 'A hold'} is where the photo doesn't look at the wall: it's left out.")
            continue
        marked.append({"id": hold["id"], "name": hold["name"] or hold["role"] or "a hold", "s": hit[0], "h": hit[1], "off": hold["out_m"], "r_m": hold["r_m"]})
    if marked:
        got, said = flightholds.plan(wall, marked, st, drone)
        # what each group gets is a paragraph: with several, the coarsest's stands for all
        told = [x for x in said if "mm a pixel, from" in x]        # one for each pass, in their order
        if len(told) == len(got) > 1:
            worst = max(range(len(got)), key=lambda i: got[i]["mm_px"])
            said = [told[worst], f"The other {len(got) - 1} of {len(got)} groups of holds get {min(p['mm_px'] for p in got):.1f} to "
                                 f"{got[worst]['mm_px']:.1f} mm a pixel."] + [x for x in said if x not in told]
        passes, warnings[:] = passes + got, warnings + said
    for p in passes:
        marks += [q["at"] for q in p["shots"] if q.get("at")]
    if doc["face"] or not marks:
        columns = [c for c in (face.column(s) for s in spread(face.s0 + 1e-3, face.s1 - 1e-3, max((face.s1 - face.s0) / 40, 1e-3))) if c]
        if not columns:
            raise ValueError("nothing is left between the top and the bottom you set")
        marks += [(face.s0, min(c[0] for c in columns)), (face.s1, max(c[1] for c in columns))]
    box = {"s0": min(m[0] for m in marks), "s1": max(m[0] for m in marks), "bottom": min(m[1] for m in marks), "top": max(m[1] for m in marks)}
    if doc["scenery"]:
        got, said = flightscenery.plan(wall, box, st, drone)
        passes, warnings[:] = passes + got, warnings + said
    if lost:
        warnings.append(f"{lost:,} views have no safe place to be taken from (too low, too high, or further up than the gimbal looks): they're left out.")
    return passes, box


# ---- the file to download --------------------------------------------------------------------------------------------

def to_fly(flight: dict, doc: dict, made: dict, approved: dict, aspect: float) -> dict:
    """An approved plan as the file a flying app follows: its waypoints in one list, the rules that go with them, and
    how to line the drone up with the wall."""
    wall, st, place = wall_of(doc, aspect), doc["settings"], doc["place"]
    drone, points = fg.DRONES[st["drone"]], []

    def world(q: dict) -> dict:
        if not place:
            return {}
        right, ahead = wall.from_photographer((q["x"], q["y"], q["z"]))
        b = math.radians(place["bearing"])
        east, north = right * math.cos(b) + ahead * math.sin(b), ahead * math.cos(b) - right * math.sin(b)
        return {"lat": round(place["lat"] + north / DEGREE_M, 7), "lng": round(place["lng"] + east / (DEGREE_M * math.cos(math.radians(place["lat"]))), 7),
                "heading": round((place["bearing"] - wall.turn + q["turn"]) % 360, 1)}
    battery = {i: n for n, f in enumerate(made["flights"]) for i in range(f["from"], f["to"] + 1)}
    for p in made["passes"]:
        for q in p["shots"]:
            points.append({"n": len(points), "battery": battery.get(len(points), 0), "kind": p["kind"], "name": p["name"],
                           **{k: q[k] for k in ("x", "y", "z", "turn", "tilt")}, **({"only_while_rock": True} if q.get("beyond") else {}), **world(q)})
    return {
        "format": "bouldermesh-flight", "version": VERSION, "flight": flight["id"], "name": flight["name"], "key": made["key"], "approved": approved,
        "drone": drone["name"], "units": "metres and degrees",
        "frame": "x: right along the wall, facing it; y: out from the wall; z: up from the wall's foot. turn 0 faces the wall square on, positive clockwise "
                 "from above; tilt is the gimbal's, 0 level, below 0 down.",
        "start": {**made["start"], **world(made["start"])},
        "line_up": "Fly by hand to the start: square on to the wall, that far out from its foot straight ahead of where the photo was taken. Zero the "
                   "position, height and heading there, and check them against the photo before flying the rest. lat, lng and heading come from the "
                   "phone that took the photo and can be many metres out: to find the wall by, not to fly near it by.",
        "rules": {"nearest_plane_m": st["clear_m"] + st["relief_m"], "lowest_m": st["low_m"], "highest_m": st["high_m"], "speed_ms": st["speed_ms"],
                  "battery_min": st["battery_min"],
                  "only_while_rock": "Fly these in order up each column, only while the live picture still shows rock ahead; else go on to the next column.",
                  "stop": "Stop and hover on any stick input, lost video or link, a height or drift outside these limits, or a low battery."},
        "batteries": made["flights"], "waypoints": points,
    }
