"""Starting a drone flight (flightplan.py) from one of a mesh's own photos, with what the mesh already knows filled in:
the camera, how far off and which way the wall stands, and where its climbs' lines and beta holds are in the photo.

A flight is planned over one photograph, with the wall taken as a flat plane in front of its camera (flightgeom.py). A
photo someone uploads says none of that, and its user has to. A mesh's placed photo says all of it: where it was taken
from and how it looked (cameras.json), how big the rock is (scale.py's metres a unit), and the rock's surface itself, to
fit the plane to. So start() gives the part of a flight's document that follows from those, and photos() says which of
a mesh's photos are worth starting from.

Two things differ between a placed photo and the photo as the page shows it, and both are allowed for. COLMAP placed
the pixels as the file stores them, while the kept copy is shown the way up its EXIF orientation says, so a phone's
portrait photo is a quarter turn from its camera's. And the lens bends the picture a little (its radial distortion)
and isn't centred exactly, while a flight's camera is a plain one looking through the photo's middle: the lines and
holds are put where they really are in the photo, and the plain camera is fitted to the real one's rays, so that what it
makes of a point in the photo is within a few centimetres of where the mesh has it.

The mesh's +Y is up, as every levelled mesh's is.

numpy is imported where it's used, as the site's own pages run without it.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import flightgeom as fg

VIDEO_FRAME = re.compile(r"(yt|vid)_[0-9a-f]+_\d+\.")   # a video's frames, as the harvest names them (pipeline.VIDEO_FRAME)
QUARTER_TURNS = {3: 2, 6: 1, 8: 3}      # EXIF orientation: quarter turns clockwise that show the stored pixels upright
FIT_AT = 0.35           # which way is across the photo is taken from the lens's rays this far either side of its middle,
FIT_GRID = 9            # and its field of view is fitted to the lens's rays through this many points each way, all over it
GRID = 28               # rays each way cast at the rock, to fit the wall's plane to
ROUND = 0.25            # ... over the box round the photo's lines and holds, made this share larger each way,
ROUND_LEAST = 0.05      # and this share of the photo at least
ALL = (0.08, 0.92)      # ... or, with none, over this much of the photo each way
LEAST_HITS = 20         # rays that must meet rock for a plane to be fitted
GROUND_COS = 0.8        # rock facing this nearly straight up is the ground, not the wall (scale.GROUND_COS)
TUKEY = 4.0             # points further than this many times the usual distance from the plane don't count in fitting it
MOST_TURN = 75.0        # degrees a wall may be turned from square on to the photo, or lean, and still be planned over
HIDDEN = 0.03           # a point this share of the rock's size behind what its ray meets first is hidden
STEPS = 80              # a line is looked at in this many steps, to find where it's hidden
SIMPLE = 0.004          # a line's points nearer than this share of the photo to the line without them are dropped
SHORT = 0.01            # a part of a line shorter than this share of the photo isn't kept
DEFAULT_R_M = 0.075     # a hold's radius where none is marked (holdsolid's 75 mm)
EARTH_M = 111320.0      # metres a degree of latitude
SHARP_MP = 12.0         # megapixels past which a photo counts as no better for being bigger


def turns(orientation: int | None) -> int:
    """Quarter turns clockwise that show a photo's stored pixels upright, by its EXIF orientation (mirrored ones, which
    no camera writes, are taken as not turned)."""
    return QUARTER_TURNS.get(orientation or 1, 0)


def shown(n: int, uv, size) -> tuple[float, float]:
    """Where a stored pixel is in the photo as shown, as fractions of it; n: turns()."""
    x, y = uv[0] / size[0], uv[1] / size[1]
    return ((x, y), (1 - y, x), (1 - x, 1 - y), (y, 1 - x))[n]


def stored(n: int, at, size) -> tuple[float, float]:
    """The stored pixel at a point of the photo as shown: shown()'s inverse."""
    x, y = ((at[0], at[1]), (at[1], 1 - at[0]), (1 - at[0], 1 - at[1]), (1 - at[1], at[0]))[n]
    return x * size[0], y * size[1]


def _photo(cam: dict, photos_dir: Path | None) -> tuple[tuple[int, int], int]:
    """A placed photo's size as stored and its quarter turns: from its file, or else as its lens was kept (not turned)."""
    lens = cam.get("lens") or {}
    size = (int(lens.get("width") or 0), int(lens.get("height") or 0))
    path = Path(photos_dir) / cam["name"] if photos_dir else None
    if path is not None and path.is_file():
        try:
            from PIL import Image
            with Image.open(path) as im:
                return im.size, turns(im.getexif().get(0x0112))
        except Exception:
            pass
    if not size[0] or not size[1]:
        raise ValueError("the photo's size isn't known")
    return size, 0


def pose(cam: dict, size, n: int) -> dict:
    """The plain camera nearest a placed photo's, as the photo is shown: {centre, right, up, ahead (in the mesh's
    coordinates), hfov, pitch, roll (degrees), aspect}. It looks where the real lens's ray through the photo's middle
    goes, and its field of view is fitted to the lens's rays all over the photo, which takes in a lens that's off centre
    and most of what its distortion does."""
    import numpy as np
    import beta

    def ray(x: float, y: float):
        return np.asarray(beta.camera_ray(cam, size, stored(n, (x, y), size))[1], float)

    centre = np.asarray(beta.camera_ray(cam, size, (size[0] / 2, size[1] / 2))[0], float)
    ahead = ray(0.5, 0.5)
    flat = [r / (r @ ahead) - ahead for r in (ray(0.5 - FIT_AT, 0.5), ray(0.5 + FIT_AT, 0.5))]
    across = flat[1] - flat[0]
    right = across / np.linalg.norm(across)
    up = np.cross(right, ahead)     # the mesh's frame is right-handed: right, down, ahead
    aspect = (size[0] / size[1]) if n % 2 == 0 else (size[1] / size[0])
    # the tangent of half its width: the one that puts the photo's points, all over it, nearest where the lens has them
    top = bottom = 0.0
    for i in range(FIT_GRID):
        for j in range(FIT_GRID):
            x, y = (i + 0.5) / FIT_GRID, (j + 0.5) / FIT_GRID
            r = ray(x, y)
            q = r / (r @ ahead) - ahead
            a, b = 2 * x - 1, (1 - 2 * y) / aspect
            top, bottom = top + float(q @ right) * a + float(q @ up) * b, bottom + a * a + b * b
    tx = top / bottom
    return {"centre": centre, "right": right, "up": up, "ahead": ahead, "aspect": aspect,
            "hfov": math.degrees(2 * math.atan(tx)), "pitch": math.degrees(math.asin(max(-1.0, min(1.0, float(ahead[1]))))),
            "roll": math.degrees(math.atan2(-float(right[1]), float(up[1])))}


def _frame(p: dict):
    """The rows of the turn from the mesh's coordinates to the flight's camera frame (X right, Y up, Z level ahead)."""
    import numpy as np
    z = np.array([p["ahead"][0], 0.0, p["ahead"][2]])
    if np.linalg.norm(z) < 0.05:
        raise ValueError("the photo looks straight up or down, so there's no wall in front of it to plan over")
    z = z / np.linalg.norm(z)
    y = np.array([0.0, 1.0, 0.0])
    return np.array([np.cross(z, y), y, z])     # right of ahead, in the mesh's right-handed frame


def _plane(P, weights=None):
    """The plane nearest some points: its unit normal and a point on it."""
    import numpy as np
    w = np.ones(len(P)) if weights is None else weights
    mid = (P * w[:, None]).sum(0) / w.sum()
    n = np.linalg.svd((P - mid) * np.sqrt(w)[:, None], full_matrices=False)[2][2]
    return n, mid


def fit_plane(P):
    """A plane fitted to points of a rock's surface so that what stands out of it or falls behind (a roof, a boulder in
    front, a corner) doesn't pull it: points far from it, against how far the rest are, count for less and then nothing.

    Returns:
        Its unit normal, a point on it, and the usual distance of the points from it.
    """
    import numpy as np
    n, mid = _plane(P)
    spread = 0.0
    for _ in range(12):
        r = (P - mid) @ n
        r = r - np.median(r)
        spread = max(1.4826 * float(np.median(np.abs(r))), 1e-6)
        w = np.clip(1 - (r / (TUKEY * spread)) ** 2, 0.0, None) ** 2
        if (w > 0).sum() < 3:
            break
        n, mid = _plane(P, w)
    return n, mid, spread


def _simplify(pts: list, tol: float) -> list:
    """A line with the points it hardly needs dropped (Douglas-Peucker)."""
    if len(pts) < 3:
        return pts
    (ax, ay), (bx, by) = pts[0], pts[-1]
    long = math.hypot(bx - ax, by - ay)
    far, at = -1.0, 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        d = abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / long if long > 1e-12 else math.hypot(px - ax, py - ay)
        if d > far:
            far, at = d, i
    if far <= tol:
        return [pts[0], pts[-1]]
    return _simplify(pts[:at + 1], tol)[:-1] + _simplify(pts[at:], tol)


def _load(mesh_dir: Path):
    import beta
    V, F = beta.geometry_or_copy(Path(mesh_dir))[:2]
    return beta.Mesh(V, F)


def _cameras(mesh_dir: Path) -> list[dict]:
    try:
        cams = json.loads((Path(mesh_dir) / "cameras.json").read_text())
    except (OSError, ValueError):
        return []
    return [c for c in cams if isinstance(c, dict) and c.get("name") and c.get("q") and c.get("t")] if isinstance(cams, list) else []


class _Seen:
    """Where the mesh's points are in a placed photo as it's shown, and whether the rock hides them."""

    def __init__(self, mesh, cam: dict, size, n: int):
        self.view, self.mesh, self.cam, self.size, self.n = mesh.view(cam, size), mesh, cam, size, n

    def at(self, X, slack: float = 0.0) -> tuple[float, float] | None:
        """A point's place in the photo; None if it's behind the camera, outside the frame, or hidden."""
        import beta
        uv = beta.project(self.cam, self.size, X)
        if uv is None or not (0 <= uv[0] <= self.size[0] and 0 <= uv[1] <= self.size[1]):
            return None
        _, first = self.view.hit(uv)
        if first is not None and first < beta.depth(self.cam, X) - max(HIDDEN * self.mesh.size, slack):
            return None
        return shown(self.n, uv, self.size)


def _parts(seen: _Seen, p: list) -> tuple[list[list], bool]:
    """A line's parts that show in the photo, each as its points there, and whether any of it doesn't."""
    import numpy as np
    P = np.asarray(p, float).reshape(-1, 3)
    if len(P) < 2:
        return [], False
    lengths = np.linalg.norm(np.diff(P, axis=0), axis=1)
    total = float(lengths.sum()) or 1.0
    dense = [P[0]]
    for a, b, long in zip(P[:-1], P[1:], lengths):
        k = max(1, math.ceil(STEPS * long / total))
        dense += [a + (b - a) * (i / k) for i in range(1, k + 1)]
    parts, run, cut = [], [], False
    for X in dense:
        at = seen.at(X)
        if at is None:
            cut = True
            if run:
                parts.append(run)
            run = []
        else:
            run.append(at)
    if run:
        parts.append(run)
    kept = []
    for run in parts:
        run = _simplify(run, SIMPLE)
        if len(run) >= 2 and sum(math.dist(a, b) for a, b in zip(run, run[1:])) >= SHORT:
            kept.append([[round(x, 4), round(y, 4)] for x, y in run])
    return kept, cut


def start(mesh_dir: Path, photos_dir: Path | None, photo: str, lines: list[dict], holds: list[dict], metres_per_unit: float,
          heading_deg: float | None = None, place=None, mesh=None) -> tuple[dict, list[str]]:
    """The part of a flight's document that one of a mesh's placed photos gives.

    Args:
        photos_dir: where the mesh's photos are kept (the photo's size and EXIF orientation are read from its file).
        photo: its name, as cameras.json has it.
        lines: the mesh's climbs' lines ([{climb, name, grade, p: [[x, y, z], ...]}], server.mesh_lines()'s).
        holds: beta holds ([{id, p, role, r_m, ...}], server.replica_holds()'s).
        metres_per_unit: the mesh's size (scale.py).
        heading_deg: the compass bearing the mesh's -Z points (heading.py), if known; place: where the mesh is, (lat,
            lng) or {lat, lng}, taken as its middle.
        mesh: the mesh as a beta.Mesh, if the caller has it read already.

    Returns:
        ({lines, holds, scale, camera, foot, place}, notes for whoever starts the flight). foot is None: the wall's
        foot is the ground under the rock, camera.eye_m below the camera.

    Raises:
        ValueError: the photo isn't one placed in the mesh, the mesh's size isn't known, or no wall can be fitted in
            front of it (it sees too little rock, or looks along the wall or straight up or down).
    """
    import numpy as np
    import beta
    if not metres_per_unit or metres_per_unit <= 0:
        raise ValueError("the mesh's size isn't known, so no distances can be said from its photo")
    cam = next((c for c in _cameras(mesh_dir) if c["name"] == photo), None)
    if cam is None:
        raise ValueError("that photo isn't one placed in the mesh")
    size, n = _photo(cam, photos_dir)
    mesh = mesh or _load(mesh_dir)
    mpu, notes = float(metres_per_unit), []
    if beta.lens(cam, size)[4]:
        notes.append("This photo's lens wasn't kept with the mesh, so its field of view is a guess: check the lines against the photo.")
    eye = pose(cam, size, n)
    T = _frame(eye)
    seen = _Seen(mesh, cam, size, n)

    def metres(X):      # a point of the mesh in the flight's camera frame
        return (T @ (np.asarray(X, float) - eye["centre"])) * mpu

    out_lines, hidden_lines, k = [], [], 0
    for one in lines or []:
        parts, cut = _parts(seen, one.get("p") or [])
        name = str(one.get("name") or "Line")
        if not parts:
            hidden_lines.append(name)
            continue
        k += 1
        for i, pts in enumerate(parts):
            out_lines.append({"id": f"m{k}" + ("abcdefghijklmnopqrstuvwxyz"[i % 26] if len(parts) > 1 else ""), "name": name, "pts": pts,
                              "from": "mesh", "on": True, **({"climb": one["climb"]} if one.get("climb") else {})})
        if cut:
            notes.append(f"{name}: part of its line is behind the rock or outside this photo, and is left out.")
    if hidden_lines:
        notes.append("Not in this photo at all: " + ", ".join(hidden_lines) + ".")
    marked = []
    for i, h in enumerate(holds or []):
        r = float(h.get("r_m") or DEFAULT_R_M)
        at = seen.at(h["p"], r / mpu)
        if at is not None:
            marked.append((h, i, r, at))
    if len(marked) < len(holds or []):
        notes.append(f"{len(holds) - len(marked)} of {len(holds)} holds are behind the rock or outside this photo, and are left out.")

    # the wall: a plane fitted to the rock this photo sees round its lines and holds
    pts = [p for line in out_lines for p in line["pts"]] + [list(m[3]) for m in marked]
    if pts:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        mx, my = max(ROUND * (max(xs) - min(xs)), ROUND_LEAST), max(ROUND * (max(ys) - min(ys)), ROUND_LEAST)
        box = (max(0.0, min(xs) - mx), min(1.0, max(xs) + mx), max(0.0, min(ys) - my), min(1.0, max(ys) + my))
    else:
        box = (*ALL, *ALL)
    rock = []
    for i in range(GRID):
        for j in range(GRID):
            at = (box[0] + (box[1] - box[0]) * (i + 0.5) / GRID, box[2] + (box[3] - box[2]) * (j + 0.5) / GRID)
            X, _, facing = seen.view.hit(stored(n, at, size), normal=True)
            if X is not None and abs(float(facing[1])) < GROUND_COS:
                rock.append(metres(X))
    if len(rock) < LEAST_HITS:
        raise ValueError("this photo sees too little of the rock round its lines and holds to say where the wall stands")
    normal, on, spread = fit_plane(np.array(rock))
    if normal @ on > 0:     # towards the camera, which is at the origin
        normal = -normal
    turn = math.degrees(math.atan2(float(normal[0]), -float(normal[2])))
    lean = math.degrees(math.asin(max(-1.0, min(1.0, -float(normal[1])))))
    if abs(turn) > MOST_TURN or abs(lean) > MOST_TURN:
        raise ValueError("this photo looks along the rock rather than at it (or the rock there is a roof or a ledge), so no wall "
                         "can be planned over from it: start from a photo that faces the rock")
    eye_m = (float(eye["centre"][1]) - mesh.ground) * mpu
    if eye_m < 0.2:
        notes.append("This photo was taken from at or below the lowest rock of the mesh, so heights above the ground are unsure.")
    away = float(normal @ on + normal[1] * eye_m) / float(normal[2])
    if not away > 0.3:
        raise ValueError("the wall this photo sees doesn't come down to the ground in front of it")
    if spread > 0.5:
        notes.append(f"The rock here isn't flat: it's usually {spread:.1f} m in front of or behind the plane fitted to it, so "
                     f"allow for that in how far the rock may stand out.")
    out_holds = []
    for h, i, r, at in marked:
        role = h.get("role") or "hand"
        out_holds.append({"id": str(h.get("id") if h.get("id") is not None else f"h{i + 1}"), "name": str(h.get("name") or f"{role} {i + 1}"),
                          "at": [round(at[0], 4), round(at[1], 4)], "r_m": round(r, 3), "role": role, "from": "beta",
                          "out_m": round(float(normal @ (metres(h["p"]) - on)), 3), "on": True})
    doc = {"lines": out_lines, "holds": out_holds, "scale": {"kind": "away", "m": round(away, 3)}, "foot": None,
           "camera": {"hfov": round(eye["hfov"], 3), "pitch": round(eye["pitch"], 3), "roll": round(eye["roll"], 3),
                      "turn": round(turn, 2), "lean": round(lean, 2), "eye_m": round(eye_m, 3)},
           "place": _place(eye, mesh, mpu, heading_deg, place)}
    if place is not None and doc["place"] is None:
        notes.append("Which way the mesh faces isn't known, so the photographer's place and bearing aren't filled in.")
    return doc, notes


def _place(eye: dict, mesh, mpu: float, heading_deg: float | None, place) -> dict | None:
    """Where a photo was taken and the true bearing it looked, from where the mesh is (taken as the middle of it) and
    the bearing its -Z points (heading.py; +X is a quarter turn clockwise of that)."""
    if heading_deg is None or place is None:
        return None
    try:
        lat, lng = (float(place["lat"]), float(place["lng"])) if isinstance(place, dict) else (float(place[0]), float(place[1]))
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    mid = (mesh.V.min(axis=0) + mesh.V.max(axis=0)) / 2
    dx, dz = (float(eye["centre"][0] - mid[0]) * mpu, float(eye["centre"][2] - mid[2]) * mpu)
    c, s = math.cos(math.radians(heading_deg)), math.sin(math.radians(heading_deg))
    north, east = -dz * c - dx * s, -dz * s + dx * c
    bearing = (heading_deg + math.degrees(math.atan2(float(eye["ahead"][0]), -float(eye["ahead"][2])))) % 360
    return {"lat": round(lat + north / EARTH_M, 7), "lng": round(lng + east / (EARTH_M * max(math.cos(math.radians(lat)), 1e-6)), 7),
            "bearing": round(bearing, 1)}


def photos(mesh_dir: Path, photos_dir: Path | None, lines: list[dict], sets: list[dict]) -> list[dict]:
    """A mesh's placed photos, the best to start a flight from first.

    A photo is better the more of the climbs' lines and the sets' holds are in its frame, the bigger they are in it,
    the more squarely it faces them, and the more pixels it has; a video's frames come after every still. Quick: no
    rays are cast, so rock in the way isn't known here (start() cuts what's hidden).

    Args:
        lines: server.mesh_lines()'s; sets: the mesh's sets of beta ([{id, name, climb, holds: [{p, ...}]}]).

    Returns:
        [{name, lines: how many are mostly in it, holds: how many are in it, score, video: whether it's a video's frame,
        w, h: its pixels as placed}], those with a file in photos_dir only (where one is given).
    """
    import numpy as np
    import beta
    tracks = []
    for one in lines or []:
        P = np.asarray(one.get("p") or [], float).reshape(-1, 3)
        if len(P) >= 2:
            along = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
            tracks.append(np.column_stack([np.interp(np.linspace(0, along[-1], 20), along, P[:, k]) for k in range(3)]))
    marks = {}
    for one in sets or []:
        for h in one.get("holds") or []:
            if isinstance(h.get("p"), (list, tuple)) and len(h["p"]) == 3:
                marks[tuple(round(float(v), 4) for v in h["p"])] = np.asarray(h["p"], float)
    marks = list(marks.values())
    every = np.array([p for t in tracks for p in t] + marks).reshape(-1, 3)
    normal = None
    if len(every) >= 3:
        s, vt = np.linalg.svd(every - every.mean(0), full_matrices=False)[1:]
        if s[1] > 1e-9 * max(s[0], 1e-12):
            normal = vt[2]
    out = []
    for cam in _cameras(mesh_dir):
        lens = cam.get("lens") or {}
        size = (int(lens.get("width") or 0), int(lens.get("height") or 0))
        if photos_dir is not None and not (Path(photos_dir) / cam["name"]).is_file():
            continue
        if not size[0] or not size[1]:
            continue

        def inside(X):
            uv = beta.project(cam, size, X)
            return uv if uv is not None and 0 <= uv[0] <= size[0] and 0 <= uv[1] <= size[1] else None

        got, n_lines, n_holds = [], 0, 0
        for t in tracks:
            here = [uv for uv in map(inside, t) if uv is not None]
            got += here
            n_lines += len(here) * 2 >= len(t)
        for p in marks:
            uv = inside(p)
            if uv is not None:
                got.append(uv)
                n_holds += 1
        share = len(got) / len(every) if len(every) else 1.0
        big = 1.0
        if len(got) >= 2:
            xs, ys = [g[0] for g in got], [g[1] for g in got]
            big = min(1.0, max((max(xs) - min(xs)) / size[0], (max(ys) - min(ys)) / size[1]))
        axis = beta._rotation(cam["q"])[2]
        square = abs(float(axis @ normal)) if normal is not None else 1.0
        sharp = min(1.0, math.sqrt(size[0] * size[1] / 1e6 / SHARP_MP))
        score = share * (0.4 + 0.6 * big) * (0.4 + 0.6 * square) * (0.5 + 0.5 * sharp)
        out.append({"name": cam["name"], "lines": int(n_lines), "holds": int(n_holds), "score": round(float(score), 4),
                    "video": bool(VIDEO_FRAME.match(cam["name"])), "w": size[0], "h": size[1]})
    out.sort(key=lambda o: (o["video"], -o["score"], o["name"]))
    return out
