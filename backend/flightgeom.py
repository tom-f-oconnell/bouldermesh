"""The geometry drone flights over a rock face are planned in (flightplan.py and what it draws on): the camera a photo
was taken with, the wall in front of it, and what a drone's camera sees from a place.

A photo gives directions, not distances, so the wall is taken as a flat plane standing in front of the camera, which may
be turned and may lean, at a distance the user gives (or a known length on it gives). Real rock stands out from that
plane and falls back behind it: `relief_m` says by how much it may stand out, and every distance from the rock is
counted from there, not from the plane.

The frames, all in metres:

  photo       (x, y): fractions of the photo's width and height, from its top left, as it's shown
  camera      X to the photographer's right, Y up, Z level and straight ahead; the camera is at the origin
  wall        (s, h): along the wall to the right, and up it, from its foot straight ahead of the camera
  flight      (x, y, z): to the right along the wall, out from it towards the photographer, and up from its foot: what a
              plan's waypoints are in. A turn of 0 faces the wall square on, positive to its right (clockwise from
              above); a tilt is the gimbal's, 0 level, below 0 looking down

No numpy, as the site runs without it.
"""
from __future__ import annotations

import math

FULL_FRAME = 43.2666        # mm: the diagonal a "35 mm equivalent" focal length is of
EYE_M = 1.6                 # a photographer's camera, above the ground they stand on
MOST_AWAY = 80.0            # degrees off straight ahead that a ray may meet the wall at, before it's taken as missing it

# What each drone can do, from its maker's specifications: its camera's 35 mm equivalent, the photo's pixels, the gimbal's
# tilt, metres a second of wind it holds in, minutes a battery lasts in still air, seconds between photos.
DRONES = {
    "mini2": {"name": "DJI Mini 2", "f35": 24.0, "width": 4000, "height": 3000, "tilt": (-90.0, 20.0), "minutes": 31.0,
              "shot_s": 2.0, "obstacle_sensing": False, "sdk": "Mobile SDK v4"},
}


def tan(deg: float) -> float:
    return math.tan(math.radians(deg))


def dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def add(a, b, k: float = 1.0) -> tuple[float, float, float]:
    """a + k b."""
    return a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2]


def unit(a) -> tuple[float, float, float]:
    n = math.sqrt(dot(a, a))
    return a[0] / n, a[1] / n, a[2] / n


def field(drone: dict) -> tuple[float, float]:
    """Half the width and half the height of what a drone's camera sees a metre away, in metres."""
    diag = math.hypot(drone["width"], drone["height"])
    half = FULL_FRAME / 2 / drone["f35"]
    return half * drone["width"] / diag, half * drone["height"] / diag


def mm_per_px(drone: dict, away_m: float) -> float:
    """How much rock a pixel covers, square on from this far, in millimetres."""
    return 2000.0 * field(drone)[0] * away_m / drone["width"]


def away_for(drone: dict, mm: float) -> float:
    """How far from the rock a pixel covers this many millimetres."""
    return mm / mm_per_px(drone, 1.0)


class Camera:
    """The camera a photo was taken with: rays through its points, in the camera frame."""

    def __init__(self, aspect: float, hfov_deg: float, pitch_deg: float = 0.0, roll_deg: float = 0.0):
        """aspect: the photo's width over its height. pitch: how far it looked up; roll: how far it was turned
        clockwise, as whoever held it saw it."""
        self.tx = tan(hfov_deg / 2)
        self.ty = self.tx / aspect
        p, r = math.radians(pitch_deg), math.radians(roll_deg)
        self.right = (math.cos(r), -math.sin(r) * math.cos(p), math.sin(r) * math.sin(p))
        self.up = (math.sin(r), math.cos(r) * math.cos(p), -math.cos(r) * math.sin(p))
        self.ahead = (0.0, math.sin(p), math.cos(p))

    def ray(self, at) -> tuple[float, float, float]:
        """The direction through a point of the photo (fractions of it), 1 long along the way the camera looked."""
        x, y = (2 * at[0] - 1) * self.tx, (1 - 2 * at[1]) * self.ty
        return add(add(self.ahead, self.right, x), self.up, y)

    def see(self, p) -> tuple[float, float] | None:
        """Where a point (camera frame) is in the photo, maybe outside it; None behind the camera."""
        z = dot(p, self.ahead)
        if z <= 1e-9:
            return None
        return (dot(p, self.right) / z / self.tx + 1) / 2, (1 - dot(p, self.up) / z / self.ty) / 2


class Wall:
    """The plane a rock face is taken as, in front of a photo's camera."""

    def __init__(self, camera: Camera, away_m: float, foot=None, turn_deg: float = 0.0, lean_deg: float = 0.0,
                 eye_m: float = EYE_M):
        """away_m: level distance to the wall's foot straight ahead. foot: a point of the photo where the wall meets the
        ground, if one is seen; else the foot is eye_m below the camera. turn_deg: how much further off its right side
        is than its left (0: square on). lean_deg: how far it overhangs (below 0: a slab)."""
        self.camera, self.away, self.turn, self.lean = camera, away_m, turn_deg, lean_deg
        c, s = math.cos(math.radians(turn_deg)), math.sin(math.radians(turn_deg))
        self.along, self.out = (c, 0.0, s), (s, 0.0, -c)     # along the wall; level, out from it to the camera's side
        self.origin = (0.0, -eye_m, away_m)
        k, m = math.cos(math.radians(lean_deg)), math.sin(math.radians(lean_deg))
        if foot is not None:
            self.up, self.normal = (0.0, 1.0, 0.0), self.out      # its foot is on the hinge, so found on the wall upright
            hit = self.at(foot)
            if hit is None:
                raise ValueError("the wall's foot was marked where the photo doesn't look at the wall")
            self.origin = (0.0, -eye_m + hit[1], away_m)
        self.up = add((0.0, k, 0.0), self.out, m)
        self.normal = add((0.0, -m, 0.0), self.out, k)

    def at(self, point, off: float = 0.0) -> tuple[float, float] | None:
        """Where on the wall (s, h) a point of the photo is, or square behind where, for something standing `off` metres
        out from it; None if that ray misses it."""
        d = self.camera.ray(point)
        across = dot(d, self.normal)
        if -across < math.sqrt(dot(d, d)) * math.cos(math.radians(MOST_AWAY)):
            return None
        k = (dot(self.origin, self.normal) + off) / across
        if k <= 0:
            return None
        hit = add((d[0] * k, d[1] * k, d[2] * k), self.origin, -1.0)
        return dot(hit, self.along), dot(hit, self.up)

    def photo(self, s: float, h: float, off: float = 0.0) -> tuple[float, float] | None:
        """Where in the photo a place on the wall is (off metres out from it)."""
        return self.camera.see(add(add(add(self.origin, self.along, s), self.up, h), self.normal, off))

    def flight(self, s: float, h: float, off: float = 0.0) -> tuple[float, float, float]:
        """A place on the wall, `off` metres square out from it, in the flight frame."""
        k, m = math.cos(math.radians(self.lean)), math.sin(math.radians(self.lean))
        return s, h * m + off * k, h * k - off * m

    def off(self, p) -> float:
        """How far in front of the plane a place in the flight frame is."""
        k, m = math.cos(math.radians(self.lean)), math.sin(math.radians(self.lean))
        return p[1] * k - p[2] * m

    def on(self, p) -> tuple[float, float]:
        """The place on the wall (s, h) square behind a place in the flight frame."""
        k, m = math.cos(math.radians(self.lean)), math.sin(math.radians(self.lean))
        return p[0], p[1] * m + p[2] * k

    def from_photographer(self, p) -> tuple[float, float]:
        """A place in the flight frame as level metres from the camera: to its right, and ahead."""
        q = add(add(self.origin, self.along, p[0]), self.out, p[1])
        return q[0], q[2]


def aim(p, target) -> tuple[float, float]:
    """The turn and tilt (degrees) that point a camera at p at a target, both in the flight frame."""
    dx, dy, dz = target[0] - p[0], target[1] - p[1], target[2] - p[2]
    return math.degrees(math.atan2(dx, -dy)), math.degrees(math.atan2(dz, math.hypot(dx, dy)))


def looking(turn_deg: float, tilt_deg: float) -> tuple[tuple, tuple, tuple]:
    """The axes (right, up, ahead) in the flight frame of a camera turned and tilted so."""
    a, e = math.radians(turn_deg), math.radians(tilt_deg)
    ahead = (math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))
    right = (math.cos(a), math.sin(a), 0.0)
    up = (-math.sin(a) * math.sin(e), math.cos(a) * math.sin(e), math.cos(e))
    return right, up, ahead


def sees(shot: dict, drone: dict, p, margin: float = 1.0) -> bool:
    """Whether a point (flight frame) is in a shot's picture ({x, y, z, turn, tilt}); margin: the share of it that counts."""
    right, up, ahead = looking(shot["turn"], shot["tilt"])
    d = add(p, (shot["x"], shot["y"], shot["z"]), -1.0)
    z = dot(d, ahead)
    fx, fy = field(drone)
    return z > 0 and abs(dot(d, right)) <= fx * z * margin and abs(dot(d, up)) <= fy * z * margin


def look_from(target, turn_deg: float, up_deg: float, away_m: float, lean_deg: float = 0.0) -> tuple[float, float, float]:
    """The place `away_m` from a target (flight frame) from which it's seen from its right by turn_deg (as someone facing
    the wall has it) and from above by up_deg, both from square on to a wall that leans lean_deg."""
    a, e = math.radians(turn_deg), math.radians(up_deg - lean_deg)
    return (target[0] + away_m * math.sin(a) * math.cos(e), target[1] + away_m * math.cos(a) * math.cos(e),
            target[2] + away_m * math.sin(e))


def safe(p, target, wall: Wall, drone: dict, s: dict) -> tuple[dict | None, bool]:
    """A shot from p at a target, moved where it must be to keep the settings' limits: at least clear_m in front of how
    far the rock may stand out (relief_m), between low_m and high_m up, and the gimbal within its tilt.

    Args:
        s: the plan's settings (flightplan.SETTINGS): clear_m, relief_m, low_m, high_m.

    Returns:
        ({x, y, z, turn, tilt}, whether it was moved), or (None, True) where no such place still has the target well
        inside the picture.
    """
    least, was, moved = s["clear_m"] + s["relief_m"], p, False
    for _ in range(4):      # each of these can undo the other on a wall that leans
        z = min(max(p[2], s["low_m"]), s["high_m"])
        p = (p[0], p[1], z)
        short = least - wall.off(p)
        if short > 1e-9:
            p = (p[0], p[1] + (short + 1e-6) / math.cos(math.radians(wall.lean)), p[2])
    moved = math.dist(p, was) > 1e-3
    if wall.off(p) < least - 1e-6 or not s["low_m"] - 1e-6 <= p[2] <= s["high_m"] + 1e-6:
        return None, True
    turn, tilt = aim(p, target)
    lo, hi = drone["tilt"]
    shot = {"x": p[0], "y": p[1], "z": p[2], "turn": turn, "tilt": min(max(tilt, lo), hi)}
    if not sees(shot, drone, target, 0.7):
        return None, True
    return shot, moved
