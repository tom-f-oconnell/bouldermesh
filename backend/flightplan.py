"""A drone flight planned over a rock face from one photo of it: what to photograph, from where, and how it's split into
batteries. The page (app/flyer's flight.html) edits a flight's document; plan() turns that into waypoints, the same way each
time, so that what was approved can be told from what the document gives now (its key).

What a flight covers, each as passes of shots:

  face      all the rock the photo shows, in columns up and down it. Where the rock runs off the photo's top or bottom it's
            followed on: down to its foot, and up to the settings' ceiling, in shots marked "beyond", which are only to be
            flown while the drone's own picture still shows rock. A height, or a place in the photo and a margin past it,
            stops it sooner. To the left and right it stops at the outline's sides unless asked to follow the rock on
            (by side_m at most), or to stop at a place in the photo or so many metres from its middle
  around    a boulder, all the way round it and over it (flightaround.py), instead of the face's columns
  line      nearer, along each climb's line, from several directions at once (LINE_VIEWS)
  hold      nearest, round holds marked on it (flightholds.py)
  scenery   away from the rock, for the splat of what's around it (flightscenery.py)

Every shot of the rock goes through flightgeom.safe(), and every place is in front of one plane, so the straight way from
any to any other is as far from the rock as its ends are. Round a boulder there's no such plane: nothing may come within
that distance of its footprint (but over it, as high as the photos from above it are taken), and where the straight way
from one place to the next, or to or from the start, would, places to go by are put in round its corners (_Round).

Which way a shot is "beyond" what the photo shows: "up" above its top, "left" or "right" past its sides, or past the
outline's side where the rock is followed on that way. One that's both above and to a side is "up": no rock there says
only that this column has reached the rock's top, and whether the rock has run out to that side is judged by the shots
at heights the photo shows. So that no rock at a "left" shot lets every later "left" one be left out, the columns the
photo shows are flown first, then those to the left going outwards, then those to the right; and a column with "up"
shots is always flown upwards, so those come last in it.

A flight can also follow a climber (flightfollow.py): the plan's "follow", with or without any passes.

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

VERSION = 2             # goes up when the same document gives a different plan, so that what was approved is asked again
FILE_VERSION = 2        # of the file a flying app reads (to_fly()): 2 has the wall, the photo, the rules' box, and which way "only_while_rock" is
MOST_SHOTS = 4000       # in one plan: some eight batteries' work
MOST_LINES, MOST_POINTS, MOST_HOLDS = 60, 400, 200
AWAY_GUESS = 12.0       # metres to the wall, to draw a plan with before its size is said
SETTLE_S = 1.0          # stopping and steadying at each shot
CLOSED = 0.005          # an outline nearer than this share of the photo to its edge runs off it
CELLS = 300             # places on the face looked at to say how much of it is covered
SEEN_LEAST = 3          # photos a place needs to count as covered
EDGE_ON = 65.0          # degrees off square on past which a photo of a place doesn't count
DEGREE_M = 111320.0     # metres in a degree of latitude
NEAR_M = 2.0            # nearer the rock than this, a plan says what that takes of whoever flies it
SIDE_M = 0.05           # places to go by round a boulder are this much further out than they need be
ROUND = 12              # corners of the way round a boulder
BOX_M = 2.0             # added round every planned place, for the box a flying app keeps the drone in
OFF_M = 0.005           # how much nearer than asked a place may be before it's taken as too near (rounding, mostly)

# setting: (default, least, most)
NUMBERS = {
    "face_away_m": (8.0, 2.0, 40.0),
    "line_away_m": (5.0, 1.0, 30.0),
    "hold_away_m": (3.0, 0.5, 20.0),
    "clear_m": (3.0, 0.5, 20.0),        # the least distance ever from the rock; under NEAR_M the plan warns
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
    "side_m": (15.0, 0.0, 60.0),        # how far past the outline's sides "rock" follows it
}
# following a climber: (default, least, most). No nearer than 4 m: that's a person, whatever clear_m is
FOLLOW = {"turn": (30.0, -80.0, 80.0), "up": (10.0, -15.0, 60.0), "away_m": (6.0, 4.0, 40.0)}
CHOICES = {"drone": ("mini2", tuple(fg.DRONES)), "line_views": ("few", ("few", "more", "most")), "face_views": (1, (1, 3))}
CAMERA = {"hfov": (66.0, 5.0, 130.0), "pitch": (0.0, -60.0, 60.0), "roll": (0.0, -45.0, 45.0), "turn": (0.0, -70.0, 70.0),
          "lean": (0.0, -60.0, 45.0), "eye_m": (fg.EYE_M, -30.0, 200.0)}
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


def _side(v, what: str) -> dict:
    kind = (v or {"kind": "photo"}).get("kind") if isinstance(v, (dict, type(None))) else None
    if kind in ("photo", "rock"):
        return {"kind": kind}
    if kind == "point":
        return {"kind": "point", "at": _point(v.get("at"), what), "margin_m": _num(v.get("margin_m", 1.0), f"{what}'s margin", 0.0, 100.0)}
    if kind == "distance":
        return {"kind": "distance", "m": _num(v.get("m"), f"{what}'s distance", 0.0, 500.0)}
    raise ValueError(f"{what} isn't one of the photo's edge, as far as the rock goes, a place or a distance")


def _boulder(v) -> dict | None:
    if v is None:
        return None
    if not isinstance(v, dict):
        raise ValueError("the boulder isn't an object")
    foot = v.get("footprint")
    if foot is not None:
        if not isinstance(foot, (list, tuple)) or not 3 <= len(foot) <= MOST_POINTS or not all(isinstance(p, (list, tuple)) and len(p) == 2 for p in foot):
            raise ValueError(f"the boulder's footprint needs 3 to {MOST_POINTS} places")
        foot = [[round(_num(x, "the boulder's footprint", -1000.0, 1000.0), 3) for x in p] for p in foot]
    return {"depth_m": None if v.get("depth_m") is None else _num(v["depth_m"], "the boulder's depth", 0.3, 200.0),
            "over": bool(v.get("over", True)), "footprint": foot}


def _follow(v) -> dict | None:
    if v is None:
        return None
    if not isinstance(v, dict) or not isinstance(v.get("line"), (str, type(None))):
        raise ValueError("what to follow isn't an object, or its line isn't a line's id")
    return {"line": v.get("line") and v["line"][:40], **{k: _num(v.get(k, d), f"following's {k}", lo, hi) for k, (d, lo, hi) in FOLLOW.items()}}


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
    out["left"], out["right"] = _side(doc.get("left"), "the left side"), _side(doc.get("right"), "the right side")
    out["boulder"], out["follow"] = _boulder(doc.get("boulder")), _follow(doc.get("follow"))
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
        self.o0, self.o1 = min(p[0] for p in self.poly), max(p[0] for p in self.poly)       # the outline's own sides
        self.h1 = max(p[1] for p in self.poly)
        self.outline = [(p[0], p[1]) for p in self.poly]
        self.ceiling = s["high_m"] / self.cos
        self.margin = s["margin_m"]
        self.most = self._place(doc["top"], 1, math.inf)
        self.least = self._place(doc["bottom"], -1, -math.inf)
        self.all_up, self.all_down = doc["top"]["kind"] == "rock", doc["bottom"]["kind"] == "rock"
        self.sides = {"left": doc["left"]["kind"], "right": doc["right"]["kind"]}
        self.s0, self.s1 = self._bound(doc["left"], -1, s["side_m"]), self._bound(doc["right"], 1, s["side_m"])     # what's covered
        if self.s1 - self.s0 < 1e-3 and (self.sides["left"], self.sides["right"]) != ("photo", "photo"):
            raise ValueError("the left side you set is to the right of the right side")
        self._wide = False

    def only_outline(self):
        """For a boulder flown all the way round: what's covered is what the outline shows, no more to any side or up."""
        self.s0, self.s1, self.most, self.all_up = self.o0, self.o1, min(self.most, self.h1), False
        self.sides = {"left": "photo", "right": "photo"}

    def _bound(self, side: dict, way: int, most: float) -> float:
        """Where along the wall covering stops to the left (way -1) or the right."""
        edge, name = (self.o0, "left") if way < 0 else (self.o1, "right")
        if side["kind"] == "rock":
            return edge + way * most
        if side["kind"] == "point":
            hit = self.wall.at(side["at"])
            if hit is None:
                raise ValueError(f"the {name} side is marked where the photo doesn't look at the wall")
            return hit[0] + way * side["margin_m"]
        if side["kind"] == "distance":
            hit = self.wall.at((0.5, 0.5))
            if hit is None:
                raise ValueError(f"the photo's middle doesn't look at the wall, so there's nothing to measure the {name} side from")
            return hit[0] + way * side["m"]
        return edge

    def beyond(self, s: float, h: float) -> str | None:
        """Which way a place on the wall is past what the photo shows of it: "up", "left", "right" or None. Above and
        to a side is "up" (the module's docstring says why)."""
        seen = self.wall.photo(s, h)
        if seen is not None and seen[1] < 0 or seen is None and (h > self.h1 or self.o0 <= s <= self.o1):
            return "up"
        if s < self.o0 - 1e-6 and (seen is None or seen[0] < 0 or self.sides["left"] == "rock"):
            return "left"
        if s > self.o1 + 1e-6 and (seen is None or seen[0] > 1 or self.sides["right"] == "rock"):
            return "right"
        return ("left" if seen[0] < 0 else "right" if seen[0] > 1 else None) if seen else "up"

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
        """From how far up to how far up to go at s along the wall, and whether the rock goes on above the photo there.
        Past the outline's sides nothing says how high the rock is, so it's as the whole outline is: from its lowest to
        its highest."""
        if self.o0 - 1e-9 <= s <= self.o1 + 1e-9:
            # just inside the outline's ends, where a corner would leave no height to cover
            return self._inside(min(max(s, self.o0 + 1e-3), self.o1 - 1e-3))
        if self._wide is False:
            got = [c for c in (self._inside(x) for x in spread(self.o0 + 1e-3, self.o1 - 1e-3, max((self.o1 - self.o0) / 40, 1e-3))) if c]
            self._wide = (min(c[0] for c in got), max(c[1] for c in got), any(c[2] for c in got)) if got else None
        return self._wide

    def _inside(self, s: float) -> tuple[float, float, bool] | None:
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


def _shoot(face: Face, drone: dict, st: dict, s: float, h: float, turn: float, up: float, away: float) -> dict | None:
    wall = face.wall
    target = wall.flight(s, h)
    shot, _ = fg.safe(fg.look_from(target, turn, up, away + st["relief_m"], wall.lean), target, wall, drone, st)
    if shot is None:
        return None
    shot["at"] = [s, h]
    past = face.beyond(s, h)
    if past:
        shot["beyond"] = past
    return shot


def _same(a: dict, b: dict) -> bool:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) < 0.25 and abs(a["tilt"] - b["tilt"]) < 4 and abs(a["turn"] - b["turn"]) < 4


def face_passes(face: Face, wall: fg.Wall, drone: dict, st: dict) -> tuple[list[dict], int]:
    """The whole face in columns, up one and down the next: those the photo shows first, then those past its left going
    outwards, then those past its right, and upwards wherever a column goes on above the photo (the module's docstring
    says why); and how many views no safe place has."""
    (fx, fy), away, passes, lost = fg.field(drone), st["face_away_m"], [], 0
    across, up = 2 * fx * away * (1 - st["side"] / 100), 2 * fy * away * (1 - st["overlap"] / 100)
    columns = spread(face.s0, face.s1, across)
    if len(columns) > MOST_SHOTS:
        raise ValueError("the wall comes out far too wide to fly: outline the part to cover, or check its size")
    for turn in FACE_TURNS[st["face_views"]]:
        groups, n = {None: [], "left": [], "right": []}, 0
        for s in columns:
            got = face.column(s)
            if got is None:
                continue
            column = []
            for h in spread(got[0], got[1], up, 0.5 * fy * away):
                shot = _shoot(face, drone, st, s, h, turn, 0, away)
                lost += shot is None
                if shot and not (column and _same(column[-1], shot)):
                    column.append(shot)
            n += len(column)
            if n > MOST_SHOTS:
                raise ValueError(f"covering all of it takes more than {MOST_SHOTS} photos: outline less of it, stop lower, or fly further from it")
            ways = {q.get("beyond") for q in column}
            groups["left" if "left" in ways else "right" if "right" in ways else None].append(column)
        shots, rising = [], True
        for column in groups[None] + groups["left"][::-1] + groups["right"]:
            rising = rising or any(q.get("beyond") == "up" for q in column)
            shots += [q for i, q in enumerate(column if rising else column[::-1]) if i or not (shots and _same(shots[-1], q))]
            rising = not rising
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
            shot = _shoot(face, drone, st, s, h, turn, up, away)
            lost += shot is None
            if shot and not (strand and _same(strand[-1], shot)):
                strand.append(shot)
        if shots and strand and _leg(shots[-1], strand[-1]) < _leg(shots[-1], strand[0]):
            strand.reverse()
        shots += strand
    return ({"kind": "line", "name": line["name"] or "A line", "of": line["id"], "shots": shots} if shots else None), lost


def _leg(a: dict, b: dict) -> float:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))


def _at(q: dict) -> tuple[float, float, float]:
    return q["x"], q["y"], q["z"]


def _to_segment(p, a, b) -> float:
    """How far a level place is from the straight way between two others."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    k = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / max(dx * dx + dy * dy, 1e-18)
    k = min(max(k, 0.0), 1.0)
    return math.hypot(p[0] - a[0] - k * dx, p[1] - a[1] - k * dy)


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


class _Round:
    """A boulder's footprint (level, in the flight frame) as what nothing may come near: how far a place is from it,
    whether the straight way between two is clear of it, and a way round it where that isn't."""

    def __init__(self, footprint, least: float):
        """least: how near it anything may come, level (clear_m + relief_m).

        Raises:
            ValueError: the footprint isn't places round something.
        """
        try:
            pts = sorted({(float(p[0]), float(p[1])) for p in footprint})
        except (TypeError, ValueError, IndexError):
            raise ValueError("the boulder's footprint isn't a list of places") from None
        hull = []
        for run in (pts, pts[::-1]):        # the convex shape round them, anticlockwise from above
            part = []
            for p in run:
                while len(part) >= 2 and _cross(part[-2], part[-1], p) <= 1e-12:
                    part.pop()
                part.append(p)
            hull += part[:-1]
        if len(hull) < 3 or not all(math.isfinite(x) for p in hull for x in p):
            raise ValueError("the boulder's footprint has no size")
        self.poly, self.least, self.over, self.top = hull, least, None, None      # over: the height from which it may be flown over
        self.mid = (sum(p[0] for p in hull) / len(hull), sum(p[1] for p in hull) / len(hull))
        self.edges = []     # each: outwards from it (nx, ny), and how far out it is itself
        for a, b in zip(hull, hull[1:] + hull[:1]):
            n = math.dist(a, b)
            nx, ny = (b[1] - a[1]) / n, (a[0] - b[0]) / n
            self.edges.append((nx, ny, nx * a[0] + ny * a[1]))
        # places to go round it by: the corners of a shape with ROUND flat sides, each a little more than `least` out
        sides = []
        for k in range(ROUND):
            ux, uy = math.cos(2 * math.pi * k / ROUND), math.sin(2 * math.pi * k / ROUND)
            sides.append((ux, uy, max(ux * p[0] + uy * p[1] for p in hull) + least + SIDE_M))
        self.ring = []
        for (a, b, c), (d, e, g) in zip(sides, sides[1:] + sides[:1]):
            det = a * e - b * d
            self.ring.append(((c * e - b * g) / det, (a * g - c * d) / det))
        self.along = [0.0]
        for a, b in zip(self.ring, self.ring[1:] + self.ring[:1]):
            self.along.append(self.along[-1] + math.dist(a, b))

    def off(self, p) -> float:
        """How far a place is from the footprint, level; 0 over it."""
        if all(nx * p[0] + ny * p[1] <= c for nx, ny, c in self.edges):
            return 0.0
        return min(_to_segment(p, a, b) for a, b in zip(self.poly, self.poly[1:] + self.poly[:1]))

    def far(self, a, b) -> bool:
        """Whether the straight way between two places keeps `least` from the footprint, seen from above."""
        need = self.least - OFF_M
        for nx, ny, c in self.edges:        # both past one of its sides by that much: so is all between
            if nx * a[0] + ny * a[1] - c >= need and nx * b[0] + ny * b[1] - c >= need:
                return True
        if self.off(a) < need or self.off(b) < need:
            return False
        for p, q in zip(self.poly, self.poly[1:] + self.poly[:1]):
            if _cross(a, b, p) * _cross(a, b, q) < 0 and _cross(p, q, a) * _cross(p, q, b) < 0:
                return False
            if min(_to_segment(p, a, b), _to_segment(q, a, b)) < need:      # both ends are far: a corner of it is the nearest
                return False
        return True

    def clear(self, a, b) -> bool:
        """Whether the straight way between two places (x, y, z) is allowed: far from the footprint, or all of it as
        high as it's flown over."""
        return self.over is not None and min(a[2], b[2]) >= self.over - OFF_M or self.far(a, b)

    def out(self, p) -> tuple[float, float, float]:
        """The place at p's height straight out from the footprint's middle through p where it's far enough from it."""
        dx, dy = p[0] - self.mid[0], p[1] - self.mid[1]
        n = math.hypot(dx, dy)
        dx, dy = (dx / n, dy / n) if n > 1e-6 else (0.0, 1.0)
        low, high = 0.0, max(math.dist(self.mid, q) for q in self.ring) + 1.0
        for _ in range(40):
            mid = (low + high) / 2
            if self.off((self.mid[0] + dx * mid, self.mid[1] + dy * mid)) < self.least + SIDE_M:
                low = mid
            else:
                high = mid
        return self.mid[0] + dx * high, self.mid[1] + dy * high, p[2]

    def way(self, a, b) -> list[tuple[float, float, float]] | None:
        """Places to go by from a to b (x, y, z) so that every leg is clear; [] where the straight way is; None where
        none was found."""
        if self.clear(a, b):
            return []
        a2, b2 = (self.out(p) if self.off(p) < self.least - OFF_M else p for p in (a, b))     # from over it: straight out first
        mids = []
        if not self.far(a2, b2):
            n, best = len(self.ring), None
            near = [[(i, math.dist(p[:2], q)) for i, q in enumerate(self.ring) if self.far(p, q)] for p in (a2, b2)]
            for i, d in near[0]:
                for j, e in near[1]:
                    on = (self.along[j] - self.along[i]) % self.along[-1]
                    for length, step in ((on, 1), (self.along[-1] - on, -1)):
                        if best is None or d + length + e < best[0]:
                            best = (d + length + e, i, j, step)
            if best is None:
                return None
            _, i, j, step = best
            mids = [self.ring[i]]
            while i != j:
                i = (i + step) % n
                mids.append(self.ring[i])
        level = [a2[:2], *mids, b2[:2]]
        gone, total = 0.0, sum(math.dist(p, q) for p, q in zip(level, level[1:]))
        path = [a2] if a2 is not a else []
        for p, q in zip(level, level[1:-1]):
            gone += math.dist(p, q)
            path.append((q[0], q[1], a2[2] + (b2[2] - a2[2]) * gone / max(total, 1e-9)))
        path += [b2] if b2 is not b else []
        legs = [a, *path, b]
        return path if all(self.clear(p, q) for p, q in zip(legs, legs[1:])) else None


def batteries(shots: list[dict], start: dict, drone: dict, st: dict, round_: _Round | None = None) -> tuple[list[dict], float, list[tuple[int, dict]], int]:
    """The shots in order, split so that each battery's include getting there from the start and back to it; and how
    far is flown in all, in metres. Each stops for every photo, no sooner after the last than the camera can take one.

    Args:
        round_: a boulder not to be flown through. Where the straight way from one shot to the next, or to or from the
            start, isn't clear of it, places to go by are put in between as shots of their own ("via": true).

    Returns:
        (the batteries, each {from, to, minutes} with from and to places in the list that follows; metres flown; what's
        flown in order, each (which of `shots` it's on the way to, or back from, and the shot or place to go by); how
        many legs no clear way was found for).
    """
    speed, home_of, stuck = st["speed_ms"], {}, 0

    def by(a: dict, b: dict) -> list[dict]:
        nonlocal stuck
        got = round_.way(_at(a), _at(b)) if round_ else []
        if got is None:
            stuck, got = stuck + 1, []
        out = []
        for p in got:
            turn, _ = fg.aim(p, (*round_.mid, p[2]))
            out.append({"x": p[0], "y": p[1], "z": p[2], "turn": turn, "tilt": 0.0, "target": [round_.mid[0], round_.mid[1], p[2]], "via": True})
        return out

    def go(a: dict, vias: list[dict], b: dict) -> tuple[float, float]:
        """Seconds and metres from a to b by these."""
        stops = [a, *vias, b]
        legs = [_leg(p, q) for p, q in zip(stops, stops[1:])]
        return sum(max(leg / speed + SETTLE_S, drone["shot_s"]) for leg in legs), sum(legs)

    def home(i: int) -> tuple[list[dict], float, float]:
        """The places to go by from shot i back to the start, the seconds that takes, and the metres."""
        if i not in home_of:
            vias = by(shots[i], start)
            stops = [shots[i], *vias, start]
            metres = sum(_leg(p, q) for p, q in zip(stops, stops[1:]))
            home_of[i] = (vias, metres / speed + SETTLE_S * len(vias), metres)
        return home_of[i]

    flights, flown, length, first, spent, at = [], [], 0.0, 0, 0.0, None
    for i, shot in enumerate(shots):
        vias = by(shots[at], shot) if at is not None else [{**v} for v in home(i)[0][::-1]]
        takes, leg = go(shots[at] if at is not None else start, vias, shot)
        if at is not None and (spent + takes + home(i)[1]) / 60 > st["battery_min"]:
            back, seconds, metres = home(at)
            flown += [(at, v) for v in back]
            flights.append({"from": first, "to": len(flown) - 1, "minutes": (spent + seconds) / 60})
            length, first, spent = length + metres, len(flown), 0.0
            vias = [{**v} for v in home(i)[0][::-1]]
            takes, leg = go(start, vias, shot)
        flown += [(i, v) for v in vias] + [(i, shot)]
        length, spent, at = length + leg, spent + takes, i
    if shots:
        back, seconds, metres = home(at)
        flown += [(at, v) for v in back]
        flights.append({"from": first, "to": len(flown) - 1, "minutes": (spent + seconds) / 60})
        length += metres
    return flights, length, flown, stuck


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


def plan(doc: dict, aspect: float, photo: str, mesh: tuple | None = None) -> dict:
    """The plan a document (clean()'s) gives.

    Args:
        aspect: the photo's width over its height. photo: its hash.
        mesh: for a flight planned on a mesh, its flightrock.Solid and where the flight is in it (flightrock.document()'s):
            every place, and the way between, is kept clear_m from the mesh itself, not only from a flat wall.

    Returns:
        {key, problems, warnings, passes, wall, limits, flights, stats, start, photographer, follow}: problems each stop
        it being approved. One that can't be worked out at all has problems and no passes.
    """
    st, problems, warnings = doc["settings"], [], []
    out = {"key": key(doc, photo), "problems": problems, "warnings": warnings, "passes": [], "wall": None, "limits": None, "flights": [],
           "stats": None, "start": None, "photographer": None, "follow": None}
    drone = fg.DRONES[st["drone"]]
    if doc["scale"] is None:
        problems.append("Say how big the wall is first: how far away it was, or a known length on it. Until then this is drawn as if it were "
                        f"{AWAY_GUESS:.0f} m away.")
    lines, holds = [x for x in doc["lines"] if x["on"]], [x for x in doc["holds"] if x["on"]]
    if not (doc["face"] or lines or holds or doc["scenery"] or doc["follow"]):
        problems.append("There's nothing to photograph: choose the whole face, a line, a hold or the surroundings, or a climber to follow.")
    if st["high_m"] <= st["low_m"]:
        problems.append("The highest it may fly is no higher than the lowest.")
    least = st["clear_m"] + st["relief_m"]
    try:
        wall = wall_of(doc, aspect)
        face = Face(doc, wall)
        if doc["face"] and doc["boulder"]:
            face.only_outline()
        passes, box, round_ = _passes(doc, face, wall, drone, st, lines, holds, warnings)
        follow = _following(doc, face, wall, drone, st, warnings, round_)
        placed = None
        if mesh:
            import flightrock
            placed = flightrock.Placed(*mesh, wall)
            placed.round = round_
            moved, dropped = placed.back_off(passes, drone, st)
            passes = [p for p in passes if p["shots"]]
            if moved:
                warnings.append(f"{moved:,} of its places were nearer the rock or the ground, as the mesh has them, than {st['clear_m']:g} m: they're moved off it.")
            if dropped:
                warnings.append(f"{dropped:,} photos have no place clear of the rock or the ground to be taken from: they're left out."
                                + (" Allowing it nearer the rock, or scouting again from further back, may let it take more." if mesh[0].empty is not None else ""))
            if follow and any(placed.off(_at(p)) < st["clear_m"] - 0.02 for p in follow.get("rail") or []):
                raise ValueError(f"following the climber as asked would take the drone within {st['clear_m']:g} m of the rock or the ground, as the mesh has "
                                 "them: follow from further away, or higher")
    except ValueError as e:
        problems.append(str(e)[:1].upper() + str(e)[1:] + ".")
        return out
    shots = [q for p in passes for q in p["shots"]]
    if not shots and not follow and not problems:
        problems.append("No photo can be taken within these limits: check the heights, and how near the rock it may go.")
    if len(shots) > MOST_SHOTS:
        problems.append(f"That's {len(shots):,} photos, more than the {MOST_SHOTS:,} one plan may have: cover less of it, or make two flights.")
        passes, shots = [], []
    # how near the rock each is: in front of the wall's plane, or round a boulder from its footprint (those over it aside)
    planed = [q for p in passes if p["kind"] != "around" or not round_ for q in p["shots"]]
    nears = [wall.off(_at(q)) for q in planed] if not round_ else [d for d in (round_.off(_at(q)) for q in shots) if d >= least - OFF_M]
    near = min(nears, default=None)
    if any(wall.off(_at(q)) < least - 1e-3 for q in planed) or any(not st["low_m"] - 1e-3 <= q["z"] <= st["high_m"] + 1e-3 for q in shots):
        raise AssertionError("a planned place is outside the limits")       # a mistake here, never to be shown as a plan
    ahead = max(st["face_away_m"] + st["relief_m"], least)
    z = min(max(fg.EYE_M, st["low_m"]), st["high_m"])
    start = {"x": 0.0, "y": ahead + max(0.0, z * fg.tan(wall.lean)), "z": z, "turn": 0.0, "tilt": 0.0}
    while wall.off(_at(start)) < least or round_ and round_.off(_at(start)) < least:       # off a wall that overhangs, or a boulder that stands out
        start["y"] += 0.25
    if placed:
        start = placed.start(start, box, shots, drone, st)
        if placed.off(_at(start)) < st["clear_m"]:
            problems.append(f"No place to start from is {st['clear_m']:g} m clear of the rock and the ground.")
    flights, length, flown, stuck = batteries(shots, start, drone, st, placed or round_)
    if stuck and placed:
        problems.append(f"{stuck} of the ways between its places pass within {st['clear_m']:g} m of the rock or the ground, and no way round was found: cover less "
                        "of it, or from further away.")
    elif stuck:
        problems.append("The straight way between some of its places passes too near the boulder, and no way round was found: check the boulder's "
                        "footprint and how near the rock it may go.")
    if len(flown) > len(shots):       # places to go by round a boulder: each with the pass of the shot it's on the way to or from
        owner = []
        for p in passes:
            owner += [p] * len(p["shots"])
            p["shots"] = []
        for i, q in flown:
            owner[i]["shots"].append(q)
        shots = [q for _, q in flown]
    if placed and shots:        # as the mesh has it, not the flat wall
        near = placed.nearest([_at(q) for q in shots])
    if len(shots) and st["battery_min"] > 0.7 * drone["minutes"]:
        warnings.append(f"{st['battery_min']:.0f} minutes a battery is most of the {drone['minutes']:.0f} the {drone['name']} has in still air: leave more to come back on.")
    longest = max((f["minutes"] for f in flights), default=0)
    if longest > st["battery_min"] + 0.01:
        problems.append("Even one photo there and back takes more than a battery: check the wall's size.")
    past = {q.get("beyond") for q in shots} - {None}
    if placed:
        past = set()        # the mesh goes on past its picture, and every place was checked against it
    if "up" in past and doc["top"]["kind"] == "rock":
        warnings.append(f"The rock goes on above the photo, so columns carry on up to {st['high_m']:.0f} m. Those photos are only to be taken while the drone still "
                        "sees rock. If you know about how high it is, set a height: the count and the time will be nearer the truth.")
    followed = [w for w in ("left", "right") if w in past and doc[w]["kind"] == "rock" and not placed]
    if followed:
        warnings.append(f"The rock is followed on to the {' and to the '.join(followed)}, up to {st['side_m']:.0f} m past {'the outline' if doc['outline'] else 'the photo'}. "
                        "Those photos are only to be taken while the drone still sees rock: once it doesn't, the rest that way are left out. If you know "
                        "how far it goes, set a distance: the count and the time will be nearer the truth.")
    if "up" in past and doc["top"]["kind"] != "rock" or any(w in past and doc[w]["kind"] != "rock" for w in ("left", "right")):
        ways = [("above", "up" in past and doc["top"]["kind"] != "rock"), ("to the left of", "left" in past and doc["left"]["kind"] != "rock"),
                ("to the right of", "right" in past and doc["right"]["kind"] != "rock")]
        warnings.append(f"Some of it is {' and '.join(w for w, yes in ways if yes)} what the photo shows, so nothing there is known of but that you asked "
                        "for it: look before flying it.")
    if st["clear_m"] < NEAR_M and (shots or follow):
        warnings.append(f"This lets the drone come within {st['clear_m']:g} m of the rock"
                        + (f" (the nearest it's planned to is {near - (0 if placed else st['relief_m']):.1f} m)" if near is not None else "")
                        + f". The {drone['name']} senses nothing ahead of it and its GPS is out by a metre or more, so nearer than {NEAR_M:g} m is only "
                          "for flying with the app's vision holding the distance and a hand on the sticks.")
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
    seen = [q for p in passes if p["kind"] != "scenery" for q in p["shots"] if not q.get("via")]
    out["stats"] = {"shots": len(shots), "minutes": sum(f["minutes"] for f in flights), "batteries": len(flights), "length_m": length if shots else 0.0,
                    "highest_m": max((q["z"] for q in shots), default=None), "lowest_m": min((q["z"] for q in shots), default=None),
                    "nearest_m": near - (0 if placed else st["relief_m"]) if near is not None else None,
                    "face_mm": mm(st["face_away_m"]) if kinds & {"face", "around"} else None, "line_mm": mm(st["line_away_m"]) if "line" in kinds else None,
                    "hold_mm": max((p["mm_px"] for p in passes if p["kind"] == "hold"), default=None),
                    "covered": covered(face, wall, seen, drone) if kinds & {"face", "around"} else None,
                    "beyond": sum(1 for q in shots if q.get("beyond"))}
    for q in shots:
        if q.get("at"):
            at = wall.photo(*q["at"])
            q["photo"] = at and [at[0], at[1]]
        elif q.get("target") and not q.get("via") and wall.off(q["target"]) >= -st["relief_m"] - 0.01:       # not round its back
            at = wall.camera.see(fg.add(fg.add(fg.add(wall.origin, wall.along, q["target"][0]), wall.out, q["target"][1]), (0.0, 1.0, 0.0), q["target"][2]))
            q["photo"] = at and [at[0], at[1]]
    out.update(passes=passes, flights=flights, start=start, follow=follow)
    corners = [wall.photo(s, h) for s, h in ((box["s0"], box["top"]), (box["s1"], box["top"]), (box["s1"], box["bottom"]), (box["s0"], box["bottom"]))]
    out["wall"] = {**box, "open_top": any(p[2] for p in face.poly), "open_left": face.sides["left"] == "rock", "open_right": face.sides["right"] == "rock",
                   "lean": wall.lean, "turn": wall.turn, "away": wall.away, "photo_box": corners,
                   "around": [list(p) for p in round_.poly] if round_ else None, "around_top": round_.top if round_ else None}
    out["limits"] = {"top_line": _across(face, wall, face.most), "bottom_line": _across(face, wall, face.least),
                     "left_line": _upright(face, wall, box, face.s0) if doc["left"]["kind"] != "photo" else None,
                     "right_line": _upright(face, wall, box, face.s1) if doc["right"]["kind"] != "photo" else None}
    keyed = out["key"]
    got = _rounded(out)
    got["key"] = keyed
    return got


def _upright(face: Face, wall: fg.Wall, box: dict, s: float) -> list | None:
    """A limit to one side, as a line up the photo where the face is; None where the photo doesn't show it."""
    pts = [wall.photo(s, box["bottom"] + (box["top"] - box["bottom"]) * i / 20) for i in range(21)]
    return [list(p) for p in pts if p] or None


def _following(doc: dict, face: Face, wall: fg.Wall, drone: dict, st: dict, warnings: list[str], round_: _Round | None) -> dict | None:
    """The plan's "follow" (flightfollow.py), for a document that asks for a climber to be followed.

    Raises:
        ValueError: its line isn't there to follow, or following it would take the drone outside the limits.
    """
    spec, pts = doc["follow"], None
    if spec is None:
        return None
    if spec["line"] is not None:
        line = next((x for x in doc["lines"] if x["id"] == spec["line"]), None)
        if line is None:
            raise ValueError("the line to follow a climber up isn't one of this flight's lines any more: choose another, or none")
        pts = [hit for hit in (wall.at(p) for p in line["pts"]) if hit]
        if len(pts) < 2:
            raise ValueError("the line to follow a climber up is where the photo doesn't look at the wall")
        if pts[0][1] > pts[-1][1]:
            pts.reverse()
    import flightfollow
    got, said = flightfollow.follow(wall, face.outline, pts, spec, st, drone)
    if got and pts:
        got["name"] = line["name"] or "a line"
    warnings += said
    least = st["clear_m"] + st["relief_m"]
    for p in (got or {}).get("rail") or []:
        if wall.off(_at(p)) < least - OFF_M or not st["low_m"] - OFF_M <= p["z"] <= st["high_m"] + OFF_M:
            raise ValueError("following the climber as asked would take the drone nearer the rock, lower or higher than the limits allow")
        if round_ and round_.off(_at(p)) < least - OFF_M:
            raise ValueError("following the climber as asked would take the drone nearer the boulder's sides than the limits allow: follow from "
                             "further away or more square on, or plan it as a flight of its own")
    return got


def _across(face: Face, wall: fg.Wall, h: float) -> list | None:
    """A limit, as a line across the photo where the face is; None where there's none."""
    if not math.isfinite(h):
        return None
    pts = [wall.photo(face.s0 + (face.s1 - face.s0) * i / 20, h) for i in range(21)]
    return [list(p) for p in pts if p] or None


def _passes(doc: dict, face: Face, wall: fg.Wall, drone: dict, st: dict, lines: list[dict], holds: list[dict],
            warnings: list[str]) -> tuple[list[dict], dict, _Round | None]:
    """Every pass, in the order they're flown (wide ones first, so that there's something of it all if the rest isn't
    flown), the box on the wall they're of, and the boulder they go round if they do."""
    passes, lost, marks, round_ = [], 0, [], None
    if doc["face"] and doc["boulder"]:
        import flightaround
        got, said, footprint = flightaround.passes(wall, face.outline, doc["boulder"], st, drone)
        round_ = _Round(footprint, st["clear_m"] + st["relief_m"])
        # those nearer its footprint than anything may come are over it: no lower than its top and clear_m more
        over = [q["z"] for p in got for q in p["shots"] if round_.off(_at(q)) < round_.least - OFF_M]
        top = max(wall.flight(s, h)[2] for s, h in face.outline)
        if over and min(over) < top + st["clear_m"] - OFF_M or any(not st["low_m"] - OFF_M <= q["z"] <= st["high_m"] + OFF_M for p in got for q in p["shots"]):
            raise ValueError("the way round the boulder comes out nearer it, lower or higher than the limits allow")
        round_.over, round_.top = min(over, default=None), round(top, 3)
        passes, warnings[:] = passes + [p for p in got if p["shots"]], warnings + said
    elif doc["face"]:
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
        marks += [q["at"] if q.get("at") else wall.on(q["target"]) for q in p["shots"] if q.get("at") or q.get("target")]
    if doc["face"] or not marks:
        columns = [c for c in (face.column(s) for s in spread(face.s0 + 1e-3, face.s1 - 1e-3, max((face.s1 - face.s0) / 40, 1e-3))) if c]
        if not columns:
            raise ValueError("nothing is left between the top and the bottom you set")
        marks += [(face.s0, min(c[0] for c in columns)), (face.s1, max(c[1] for c in columns))]
    box = {"s0": min(m[0] for m in marks), "s1": max(m[0] for m in marks), "bottom": min(m[1] for m in marks), "top": max(m[1] for m in marks)}
    if doc["scenery"]:
        got, said = flightscenery.plan(wall, box, st, drone)
        passes, warnings[:] = passes + got, warnings + said
    if round_:      # a line's, a hold's or the surroundings' places are kept from the wall's plane: from the boulder's sides too
        n = 0
        for p in passes:
            if p["kind"] != "around":
                kept = [q for q in p["shots"] if round_.off(_at(q)) >= round_.least - OFF_M]
                n, p["shots"] = n + len(p["shots"]) - len(kept), kept
        passes = [p for p in passes if p["shots"]]
        if n:
            warnings.append(f"{n:,} photos would be taken from nearer the boulder's sides than anything may come: they're left out.")
    if lost:
        warnings.append(f"{lost:,} views have no safe place to be taken from (too low, too high, or further up than the gimbal looks): they're left out.")
    return passes, box, round_


# ---- the file to download --------------------------------------------------------------------------------------------

def to_fly(flight: dict, doc: dict, made: dict, approved: dict, aspect: float) -> dict:
    """An approved plan as the file a flying app follows (FILE_VERSION): its waypoints in one list, the rules that go
    with them, the wall and the photo it was planned on, and how to line the drone up with the wall."""
    wall, st, place = wall_of(doc, aspect), doc["settings"], doc["place"]
    drone, points, c = fg.DRONES[st["drone"]], [], doc["camera"]

    def world(q: dict) -> dict:
        if not place:
            return {}
        right, ahead = wall.from_photographer((q["x"], q["y"], q["z"]))
        b = math.radians(place["bearing"])
        east, north = right * math.cos(b) + ahead * math.sin(b), ahead * math.cos(b) - right * math.sin(b)
        return {"lat": round(place["lat"] + north / DEGREE_M, 7), "lng": round(place["lng"] + east / (DEGREE_M * math.cos(math.radians(place["lat"]))), 7),
                "heading": round((place["bearing"] - wall.turn + q["turn"]) % 360, 1)}

    def while_rock(kind: str, q: dict) -> dict:
        way = "up" if q.get("beyond") is True else q.get("beyond")      # true: a plan from before there were ways
        return {"only_while_rock": way} if way == "up" or way and kind == "face" else {}
    battery = {i: n for n, f in enumerate(made["flights"]) for i in range(f["from"], f["to"] + 1)}
    for p in made["passes"]:
        for q in p["shots"]:
            points.append({"n": len(points), "battery": battery.get(len(points), 0), "kind": p["kind"], "name": p["name"],
                           **{k: q[k] for k in ("x", "y", "z", "turn", "tilt")}, **while_rock(p["kind"], q), **({"via": True} if q.get("via") else {}),
                           **world(q)})
    follow = made.get("follow")
    places = [made["start"], *points, *((follow or {}).get("rail") or [])]
    box = {"x0": min(q["x"] for q in places) - BOX_M, "x1": max(q["x"] for q in places) + BOX_M,
           "y0": min(q["y"] for q in places) - BOX_M, "y1": max(q["y"] for q in places) + BOX_M}
    return {
        "format": "bouldermesh-flight", "version": FILE_VERSION, "flight": flight["id"], "name": flight["name"], "key": made["key"], "approved": approved,
        "drone": drone["name"], "units": "metres and degrees",
        "frame": "x: right along the wall, facing it; y: out from the wall towards the photographer; z: up from the wall's foot. turn 0 faces the wall "
                 "square on, positive clockwise from above; tilt is the gimbal's, 0 level, below 0 down.",
        "camera": {"f35": drone["f35"], "width": drone["width"], "height": drone["height"]},
        "photo": {"w": flight["w"], "h": flight["h"], "hfov": c["hfov"], "pitch": c["pitch"], "roll": c["roll"]},
        "wall": _rounded({"origin": wall.origin, "along": wall.along, "up": wall.up, "normal": wall.normal, "lean": wall.lean, "turn": wall.turn,
                          "away": wall.away}, 6),
        "face": _rounded(Face(doc, wall).outline) if doc["outline"] else None,
        "photographer": made["photographer"],
        "start": {**made["start"], **world(made["start"])},
        "line_up": "Fly by hand to the start: square on to the wall, that far out from its foot straight ahead of where the photo was taken. Zero the "
                   "position, height and heading there, and check them against the photo before flying the rest. lat, lng and heading come from the "
                   "phone that took the photo and can be many metres out: to find the wall by, not to fly near it by.",
        "rules": {"nearest_plane_m": st["clear_m"] + st["relief_m"], "clear_m": st["clear_m"], "relief_m": st["relief_m"], "lowest_m": st["low_m"],
                  "highest_m": st["high_m"], "speed_ms": st["speed_ms"], "battery_min": st["battery_min"], "box": _rounded(box),
                  "around": (made.get("wall") or {}).get("around"), "around_top_m": (made.get("wall") or {}).get("around_top"),
                  "only_while_rock": "Only while the live picture still shows rock ahead. \"up\": once it doesn't, the rest of that column (the run of "
                                     "waypoints of one battery, kind and name with the same x) is left out. \"left\", \"right\": once it doesn't, every "
                                     "later waypoint marked that way is.",
                  "stop": "Stop and hover on any stick input, lost video or link, a height or drift outside these limits, or a low battery."},
        "batteries": made["flights"], "waypoints": points, "follow": follow,
    }
