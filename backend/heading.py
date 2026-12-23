"""Which way a mesh faces: the compass bearing its own -Z axis points once it stands upright (+Y up, as the viewer
shows it), for placing meshes around each other (the viewer's Nearby). From the best there is of:

  edited    turned by hand in the viewer and saved
  skyline   the skyline in its photos against the horizon from elevation data (skyline.py): to about 10°, where
            distant mountains show; worked out in the background, and kept when the rest is worked out again
  compass   its placed photos whose camera recorded where it pointed (GPSImgDirection), against where the photo was
            placed: real data, though few photos have it (design.md, "Placing meshes together"); one photo's is often
            20-30° off, so the skyline comes first, unless STRONG_COMPASS photos agree. A reading kept from magnetic
            north is turned to true north by the declination there (declination.py); a camera's that are of the
            phone's top edge rather than its lens are read so (from_compass()); and photos that disagree by more
            than UNCLEAR degrees aren't counted at all
  text      Mountain Project saying which face a climb is on ("the north face", "faces west"), against where that
            climb's photos look from in the mesh: a guess, to start from, which any of the others replaces

  heading.json  {version, created, edited, skyline, compass, text}: each null or {deg, ...what it came from}; and
                skyline_note, how its skyline was last looked at (skyline.check()'s note). compass: {deg, photos,
                spread_deg, corrected: photos' readings turned from magnetic north, declination_deg: by how far (their
                mean), magnetic: some couldn't be (no place known for them), top_edge: photos read by the phone's top
                edge, detail}

A face that "faces north" points north, so its photos were taken from north of it, looking south.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from pathlib import Path

import declination

FILE = "heading.json"
VERSION = 3          # recomputed (all but an edit) when this changes
ORDER = ("edited", "skyline", "compass", "text")
STRONG_COMPASS = 3   # photos whose compasses agree (within 15°) for the compass to come before the skyline
UNCLEAR = 45.0       # degrees: photos' compasses that disagree by more (their spread) say nothing, and aren't counted
TOP_LEAST = 5        # photos of one camera, readable both ways, to tell that its readings are of the phone's top edge
TOP_CLEARER = 0.7    # and read so, they must agree this much better (their spread, as a share of the lens's)
APP_PHOTO = "cap_"   # how the apps name their photos (app/FORMAT.md): their readings are of the lens
_lock = threading.Lock()     # heading.json is written from more than one thread
GPS_IFD, IMG_DIRECTION, IMG_DIRECTION_REF = 0x8825, 17, 16
GPS_LAT_REF, GPS_LAT, GPS_LNG_REF, GPS_LNG, GPS_DATE = 1, 2, 3, 4, 29
EXIF_IFD, TAKEN, CHANGED = 0x8769, 0x9003, 306     # DateTimeOriginal, and DateTime in the first IFD
MAKE, MODEL = 271, 272
MIN_LEVEL = 0.3      # a camera looking more steeply up or down than this (its axis's horizontal share) says little
AT_IT = 0.7          # a photo looks at a point that's within 45° of where its lens points (the cosine of that)

BEARINGS = {"north": 0, "northeast": 45, "east": 90, "southeast": 135, "south": 180, "southwest": 225, "west": 270,
            "northwest": 315}
ABBREVIATIONS = {"N": 0, "NE": 45, "E": 90, "SE": 135, "S": 180, "SW": 225, "W": 270, "NW": 315}
_WORD = r"(north|south|east|west)(?:[- ]?(east|west))?"
_WORDS = [re.compile(rf"\b{_WORD}[- ]?(?:facing|face|side|wall|aspect|arete|arête|corner|prow)\b", re.I),
          re.compile(rf"\bfac(?:es|ing) (?:the )?{_WORD}\b", re.I)]
_ABBREVIATED = re.compile(r"\b(NE|NW|SE|SW|N|E|S|W)[- ]?(?:face|side|facing)\b")      # capitals only: "a N face"
_ELSEWHERE = re.compile(r"\b(descen|downclimb|down climb|walk[- ]?off|approach|hike|trail|parking)", re.I)


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((mesh_dir / FILE).read_text())
    except (OSError, ValueError):
        return None


def _save(mesh_dir: Path, record: dict) -> dict:
    tmp = mesh_dir / (FILE + ".partial")
    tmp.write_text(json.dumps(record))
    tmp.replace(mesh_dir / FILE)
    return record


def best(record: dict | None) -> dict | None:
    """The heading to use: {deg, source, detail}, from the first of ORDER there is; None if none. Photos' compasses
    that disagree by more than UNCLEAR aren't one."""
    compass = (record or {}).get("compass") or {}
    strong = compass.get("photos", 0) >= STRONG_COMPASS and compass.get("spread_deg", 180) <= 15
    unclear = compass.get("photos", 0) > 1 and compass.get("spread_deg", 0) > UNCLEAR
    for source in ("edited", "compass", "skyline", "text") if strong else ORDER:
        found = (record or {}).get(source)
        if found and not (source == "compass" and unclear):
            return {"deg": round(found["deg"] % 360, 1), "source": source, "detail": found.get("detail", "")}
    return None


SD = {"edited": 5.0, "skyline": 5.0, "text": 50.0}     # degrees a heading from each source is taken to be good to
COMPASS_SD = (5.0, 25.0)     # ... and from photos' compasses: at best (several agreeing), and from one photo alone


def sd(record: dict | None) -> float | None:
    """About how far off best()'s heading may be, in degrees (one standard deviation), for showing what follows from it
    as uncertain (the viewer's Sun mode); None with no heading. Rough, from how the sources compared on the meshes that
    have two (Dec 20, 2026): skylines and several photos' compasses within 2-4 degrees of each other, guidebook text 40-55
    from either. Photos' compasses: their spread over the root of their number, but no better than COMPASS_SD's first, as
    what throws a phone's compass off throws all of its photos' off together."""
    found = best(record)
    if not found:
        return None
    if found["source"] != "compass":
        return SD[found["source"]]
    compass = record["compass"]
    photos = compass.get("photos", 1)
    if photos < 2:
        return COMPASS_SD[1]
    return round(min(max(compass.get("spread_deg", 0.0) / photos ** 0.5, COMPASS_SD[0] if photos >= STRONG_COMPASS else 12.0), COMPASS_SD[1]), 1)


def _bearing(x: float, z: float) -> float:
    """The compass bearing, in the mesh's own frame, of a horizontal direction: its -Z axis as north, +X as east."""
    return math.degrees(math.atan2(x, -z)) % 360


def _mean(degrees: list[float]) -> tuple[float, float]:
    """The circular mean of some bearings, and their spread (circular standard deviation), in degrees."""
    s, c = sum(math.sin(math.radians(d)) for d in degrees), sum(math.cos(math.radians(d)) for d in degrees)
    r = min(1.0, math.hypot(s, c) / len(degrees))
    return math.degrees(math.atan2(s, c)) % 360, abs(math.degrees(math.sqrt(-2 * math.log(r)))) if r > 1e-9 else 180.0


def face_named(text: str) -> tuple[float, str] | None:
    """The face of its rock a climb's text says it's on, as a compass bearing, and the words that say so; None if it
    names none, or only in a sentence about getting there or off."""
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text or ""):
        if _ELSEWHERE.search(sentence):
            continue
        for pattern in _WORDS:
            m = pattern.search(sentence)
            if m:
                word = (m[1] + (m[2] or "")).lower()
                if word in BEARINGS:
                    return BEARINGS[word], m[0]
        m = _ABBREVIATED.search(sentence)
        if m:
            return ABBREVIATIONS[m[1]], m[0]
    return None


def _poses(mesh_dir: Path) -> list[dict]:
    """Each placed photo's name, centre, viewing axis and the way the top of its picture points, in the mesh's own
    coordinates (cameras.json)."""
    import numpy as np
    try:
        cams = json.loads((mesh_dir / "cameras.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for cam in cams:
        w, x, y, z = cam["q"]
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                      [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                      [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
        out.append({"name": cam["name"], "centre": -R.T @ np.asarray(cam["t"], float), "axis": R.T @ np.array([0.0, 0.0, 1.0]),
                    "top": R.T @ np.array([0.0, -1.0, 0.0])})
    return out


def _degrees(value, ref) -> float | None:
    """A latitude or longitude as EXIF keeps it (degrees, minutes, seconds, and the side of the equator or meridian)."""
    try:
        d = float(value[0]) + float(value[1]) / 60 + float(value[2]) / 3600
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return None
    return -d if str(ref).strip().upper()[:1] in ("S", "W") else d


def _year(*stamps) -> float | None:
    """The year, with its fraction, of the first of some EXIF dates ("2025:08:30 ...") that reads as one."""
    for stamp in stamps:
        m = re.match(r"\s*((?:19|20)\d\d)[:\-/](\d\d)[:\-/](\d\d)", str(stamp or ""))
        if m and 1 <= int(m[2]) <= 12:
            return int(m[1]) + (int(m[2]) - 1) / 12 + (int(m[3]) - 1) / 365
    return None


def _photo_direction(path: Path) -> dict | None:
    """Where a photo's camera pointed (GPSImgDirection): {deg, magnetic: from magnetic rather than true north, place:
    (lat, lng) of its own fix or None, year: when it was taken or None, camera: its make and model, upright: stored
    taller than wide}. None if it kept none. A reading of exactly 0 isn't one: phones that don't know write it (a
    Blackview's five photos of L'Entre Toit, all 0)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            exif = im.getexif()
            gps = exif.get_ifd(GPS_IFD)
            if IMG_DIRECTION not in gps or float(gps[IMG_DIRECTION]) == 0:
                return None
            lat, lng = _degrees(gps.get(GPS_LAT), gps.get(GPS_LAT_REF)), _degrees(gps.get(GPS_LNG), gps.get(GPS_LNG_REF))
            there = lat is not None and lng is not None and (lat or lng) and abs(lat) <= 90 and abs(lng) <= 180
            return {"deg": float(gps[IMG_DIRECTION]) % 360, "place": (lat, lng) if there else None,
                    "magnetic": str(gps.get(IMG_DIRECTION_REF, "T")).strip().upper().startswith("M"),
                    "camera": f"{exif.get(MAKE) or ''} {exif.get(MODEL) or ''}".strip(), "upright": im.size[0] < im.size[1],
                    "year": _year(gps.get(GPS_DATE), exif.get_ifd(EXIF_IFD).get(TAKEN), exif.get(CHANGED))}
    except Exception:
        return None


def _compass_detail(photos: int, spread: float, corrected: int, by: float | None, left: int, top: int = 0) -> str:
    """How a compass heading is told to people."""
    turned = f"{'' if corrected == photos else f'{corrected} '}read from magnetic north, {abs(by):.0f}° " \
             f"{'east' if by >= 0 else 'west'} of true north there" if corrected else ""
    kept = f"{'' if left == photos else f'{left} '}from magnetic north, as where it is isn't known" if left else ""
    edge = f"{'' if top == photos else f'{top} '}kept as where the phone's top edge pointed" if top else ""
    notes = "; ".join(filter(None, (turned, kept, edge)))
    return f"the compass readings of {photos} of its photo{'s' if photos > 1 else ''}" \
        + (f", within {spread:.0f}°" if photos > 1 else "") + (f" ({notes})" if notes else "")


def from_compass(mesh_dir: Path, photos_dir: Path | None, place: tuple[float, float] | None = None) -> dict | None:
    """The heading its placed photos' compass readings give, or None if none has one.

    A reading is taken as where the lens pointed, as iPhones' cameras and the apps keep it. A Pixel's own camera keeps
    where the phone's top edge pointed instead, which is behind the photographer in a photo looking up (442 photos of
    Vanishing Point read by the lens were spread over 95-112°, and by the top edge 9-12°). So where a camera's
    photos here, TOP_LEAST or more readable both ways, agree clearly better (TOP_CLEARER) read by the top of the
    picture, they're read so: those stored upright, with their top tipped enough to have a bearing. Which side of a
    picture taken on its side was the phone's top isn't known, so those are left out.

    Args:
        place: where the mesh is (lat, lng), for the declination of a reading from magnetic north whose photo kept
            no fix of its own; None if not known, when such a reading is used as it is.
    """
    if photos_dir is None or not photos_dir.is_dir():
        return None
    cameras, known = {}, {}
    for pose in _poses(mesh_dir):
        read = _photo_direction(photos_dir / pose["name"])
        if read is None:
            continue
        deg, at, turn = read["deg"], read["place"] or place, None
        if read["magnetic"] and at:
            key = (round(at[0], 1), round(at[1], 1), None if read["year"] is None else round(read["year"]))
            if key not in known:
                known[key] = declination.declination(at[0], at[1], read["year"])
            turn = known[key]
            deg += turn
        a, top = pose["axis"], pose["top"]
        cameras.setdefault(None if pose["name"].startswith(APP_PHOTO) else read["camera"], []).append({
            "lens": (deg - _bearing(a[0], a[2])) % 360 if math.hypot(a[0], a[2]) >= MIN_LEVEL else None,
            "top": (deg - _bearing(top[0], top[2])) % 360 if read["upright"] and math.hypot(top[0], top[2]) >= MIN_LEVEL else None,
            "turn": turn, "left": read["magnetic"] and not at})
    used, edge = [], 0
    for camera, reads in cameras.items():
        lens, top = [r for r in reads if r["lens"] is not None], [r for r in reads if r["top"] is not None]
        if camera is not None and min(len(lens), len(top)) >= TOP_LEAST \
                and _mean([r["top"] for r in top])[1] <= TOP_CLEARER * _mean([r["lens"] for r in lens])[1]:
            used += [(r["top"], r) for r in top]
            edge += len(top)
        else:
            used += [(r["lens"], r) for r in lens]
    if not used:
        return None
    deg, spread = _mean([u[0] for u in used])
    turns, left = [r["turn"] for _, r in used if r["turn"] is not None], sum(1 for _, r in used if r["left"])
    by = sum(turns) / len(turns) if turns else None
    return {"deg": deg, "photos": len(used), "spread_deg": round(spread, 1), "magnetic": left > 0, "corrected": len(turns),
            "declination_deg": None if by is None else round(by, 1), "top_edge": edge,
            "detail": _compass_detail(len(used), spread, len(turns), by, left, edge)}


def _photos_there(mesh_dir: Path, photos_dir: Path | None) -> bool:
    """Whether any of its placed photos can be read: a project's are away while offloaded (offload.py)."""
    if photos_dir is None or not photos_dir.is_dir():
        return False
    try:
        names = [cam["name"] for cam in json.loads((mesh_dir / "cameras.json").read_text())]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return any((photos_dir / name).is_file() for name in names)


def _kept(compass: dict, place: tuple[float, float] | None) -> dict:
    """A compass heading from before, kept while its photos are away. One photo's reading from magnetic north is
    turned to true north here; with several, which of them were magnetic isn't kept, so they stay as they are."""
    if compass.get("magnetic") and "corrected" not in compass and compass.get("photos") == 1 and place:
        by = declination.declination(place[0], place[1])
        return {**compass, "deg": (compass["deg"] + by) % 360, "magnetic": False, "corrected": 1,
                "declination_deg": round(by, 1), "detail": _compass_detail(1, 0.0, 1, by, 0)}
    return {"corrected": 0, "declination_deg": None, **compass}


def _looked_from(poses: list[dict]):
    """Which way, horizontally, a set of photos look at the rock from: from the point nearest all their axes towards
    them. A photo that doesn't look at that point (it's behind the photo, or off to its side) is counted by its own
    view instead, back along it: a camera turned where it stands, or moved along its own view (a video that zooms or
    walks in), has that point at or among its photos, not on the rock. None if they don't say."""
    import numpy as np
    if not poses:
        return None
    A, b = np.zeros((3, 3)), np.zeros(3)
    axes = [p["axis"] / np.linalg.norm(p["axis"]) for p in poses]
    for p, d in zip(poses, axes):
        P = np.eye(3) - np.outer(d, d)
        A += P
        b += P @ p["centre"]
    target = np.linalg.lstsq(A, b, rcond=None)[0] if len(poses) > 1 else poses[0]["centre"] + poses[0]["axis"]
    v = np.zeros(3)
    for p, d in zip(poses, axes):
        to = target - p["centre"]
        far = np.linalg.norm(to)
        h = (-to if far > 1e-9 and to @ d >= AT_IT * far else -d) * np.array([1.0, 0.0, 1.0])
        n = np.linalg.norm(h)
        if n > 1e-9:
            v += h / n
    return None if np.linalg.norm(v) < 0.2 * len(poses) else (float(v[0]), float(v[2]))


def from_text(mesh_dir: Path, climbs: list[dict]) -> dict | None:
    """The heading Mountain Project's text gives: each climb that names its face (climbs: {id, name, text, own}, own
    for a climb whose mesh this is, made from its photos alone), against where it's seen from in the mesh: its view
    (views.json) on a boulder's mesh, or on its own mesh, where all the photos look from. None if none does."""
    import viewpoints
    views = (viewpoints.load(mesh_dir) or {}).get("climbs") or {}
    poses = None
    found = []
    for c in climbs:
        named = face_named(c.get("text") or "")
        if not named:
            continue
        view = views.get(c["id"])
        if view:
            side = (view["eye"][0] - view["target"][0], view["eye"][2] - view["target"][2])
        elif c.get("own"):
            poses = _poses(mesh_dir) if poses is None else poses
            side = _looked_from(poses)
        else:
            side = None
        if side is None or math.hypot(*side) < 1e-9:
            continue
        found.append({"id": c["id"], "name": c["name"], "words": named[1], "faces": named[0],
                      "deg": (named[0] - _bearing(*side)) % 360})
    if not found:
        return None
    deg, spread = _mean([f["deg"] for f in found])
    names = ", ".join(f"{f['name']} ({f['words']})" for f in found[:3]) + (f" and {len(found) - 3} more" if len(found) > 3 else "")
    return {"deg": deg, "climbs": found, "spread_deg": round(spread, 1),
            "detail": f"Mountain Project's text: {names}" + (f", within {spread:.0f}°" if len(found) > 1 else "")}


def compute(mesh_dir: Path, photos_dir: Path | None, climbs: list[dict], place: tuple[float, float] | None = None) -> dict:
    """Work its heading out again from its photos and its climbs' text, keeping an edit and the skyline's, and its
    photos' compasses' where the photos are away (place: where it is, as from_compass() takes it); the record."""
    compass, text = from_compass(mesh_dir, photos_dir, place), from_text(mesh_dir, climbs)
    with _lock:
        old = load(mesh_dir) or {}
        if compass is None and old.get("compass") and not _photos_there(mesh_dir, photos_dir):
            compass = _kept(old["compass"], place)
        return _save(mesh_dir, {"version": VERSION, "created": time.time(), "edited": old.get("edited"),
                                "skyline": old.get("skyline"), "skyline_note": old.get("skyline_note"),
                                "compass": compass, "text": text})


def set_skyline(mesh_dir: Path, found: dict | None, note: dict) -> dict:
    """Keep what the skyline gave (skyline.check()): its heading or None, and how it went."""
    with _lock:
        record = load(mesh_dir) or {"version": 0, "created": time.time(), "edited": None, "compass": None, "text": None}
        record.update(skyline=found, skyline_note=note)
        return _save(mesh_dir, record)


def current(mesh_dir: Path) -> bool:
    return (load(mesh_dir) or {}).get("version") == VERSION


def set_edited(mesh_dir: Path, deg: float | None) -> dict:
    """Turn it by hand (deg, a compass bearing for its -Z axis), or with None go back to what's worked out."""
    if deg is not None and not (isinstance(deg, (int, float)) and not isinstance(deg, bool) and math.isfinite(deg)):
        raise ValueError("deg: a number of degrees, or null")
    with _lock:
        record = load(mesh_dir) or {"version": 0, "created": time.time(), "compass": None, "text": None}
        record["edited"] = None if deg is None else {"deg": float(deg) % 360, "at": time.time(), "detail": "turned by hand"}
        return _save(mesh_dir, record)


def restore_edited(mesh_dir: Path, edited: dict | None) -> dict:
    """Put back a turn by hand as it was (a record's "edited", or None for what's worked out), as when a change is undone."""
    with _lock:
        record = load(mesh_dir) or {"version": 0, "created": time.time(), "compass": None, "text": None}
        record["edited"] = edited
        return _save(mesh_dir, record)
