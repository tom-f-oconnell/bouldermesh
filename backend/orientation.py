"""Which way is down in a model, and how that's known.

COLMAP's model_orientation_aligner assumes most photos were taken upright, so its estimate leans if
they all look up at one face. iPhones record the real direction of gravity in each photo's maker note,
so where a placed photo has one, it can level the model, and check that estimate.

  orientation.json    how a mesh was levelled, both directions in its own coordinates, and the check
  cameras.json        where its photos were placed, so that it can be checked again later

design.md has the measurements.
"""
from __future__ import annotations

import importlib.util
import json
import math
import struct
import time
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
FILE = "orientation.json"
CAMERAS_FILE = "cameras.json"
PHOTO_EXT = {".jpg", ".jpeg"}
MAX_DISAGREEMENT = 45.0  # degrees from the estimate past which a reading is more likely wrong than the estimate
AGREE_LEAST, AGREE_DEG = 5, 10.0  # placed photos whose readings all agree this well are believed over any estimate
# down in a photo's stored pixels, by its EXIF orientation, if it was taken the way up it's shown: COLMAP uses the pixels
# as stored, and its levelling takes every photo's down to be along its columns
UPRIGHT_DOWN = {3: (0.0, -1.0, 0.0), 6: (1.0, 0.0, 0.0), 8: (-1.0, 0.0, 0.0)}
EXIF_IFD, MAKER_NOTE, ORIENTATION = 0x8769, 0x927C, 0x0112


def available() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("numpy", "PIL"))


def apple_acceleration(note: bytes) -> list[float] | None:
    """The AccelerationVector in an iPhone's maker note: tag 8, three rationals, in units of g."""
    if not note.startswith(b"Apple iOS"):
        return None
    try:
        for i in range(struct.unpack(">H", note[14:16])[0]):
            tag, kind, count, offset = struct.unpack(">HHII", note[16 + i * 12:28 + i * 12])
            if tag == 8 and kind == 10 and count == 3:
                pairs = [struct.unpack(">ii", note[offset + k * 8:offset + k * 8 + 8]) for k in range(3)]
                return [a / b if b else 0.0 for a, b in pairs]
    except struct.error:
        pass
    return None


def down_in_image(v: list[float], tag: int | None) -> list[float] | None:
    """Gravity in a stored photo's axes: x along its rows, y down its columns, z the way the camera looks.

    The reading points up, and is in the phone's axes: +x to its left side, +y to its bottom, +z into
    its screen. A photo's pixels start as the sensor saw them, which is upright with the phone on its
    side, top to the left, where the phone's y and x are the image's x and y.

    Args:
        v: the reading.
        tag: the file's EXIF orientation. 3, 6 or 8 mean the pixels are still as the sensor saw them,
            which is what COLMAP uses. 1 or none on a photo taken any other way mean a website has
            turned its pixels upright since, so they're turned to match.

    Returns:
        A unit vector, or None if it can't be trusted: a mirrored file, a phone that was moving, or one
        pointing nearly straight up or down in a file that may have been turned.
    """
    if tag in (2, 4, 5, 7):
        return None
    size = math.sqrt(sum(x * x for x in v))
    if not 0.8 < size < 1.2:
        return None
    x, y, z = -v[1] / size, -v[0] / size, -v[2] / size
    if tag in (3, 6, 8):
        return [x, y, z]
    if math.hypot(x, y) < 0.35:
        return None
    for _ in range(4):      # a quarter turn at a time, until most of it is down the image
        if y >= abs(x):
            return [x, y, z]
        x, y = -y, x
    return None


def exif_orientation(path: Path) -> int | None:
    from PIL import Image
    try:
        with Image.open(path) as im:
            return im.getexif().get(ORIENTATION)
    except Exception:
        return None


def reading(path: Path) -> dict | None:
    """A photo's gravity reading, as BoulderMesh's apps record it with theirs (phonedata.py) or else an iPhone's own:
    "down" in image axes, and how far it looked up, in degrees. An app's also says where its down came from ("src":
    "turn", "ar" or "accel"), with a turn on the spot's how far off it likely is ("exp", degrees), and the spell of
    tracking it was taken in ("s"): a turn's down holds only in its spell's world."""
    from PIL import Image
    import phonedata
    blob = phonedata.read(path)
    down = phonedata.down(blob)
    if down:
        exp = blob.get("down_exp")
        return {"down": down, "pitch": math.degrees(math.asin(max(-1.0, min(1.0, -down[2])))), "from": "app", "src": blob.get("down_src"),
                "exp": float(exp) if isinstance(exp, (int, float)) and exp > 0 else None, "s": str((blob.get("ar") or {}).get("s") or "")}
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            if not len(exif):
                return None
            note = exif.get_ifd(EXIF_IFD).get(MAKER_NOTE)
            tag = exif.get(ORIENTATION)
    except Exception:
        return None
    v = apple_acceleration(bytes(note)) if note else None
    down = down_in_image(v, tag) if v else None
    if not down:
        return None
    return {"down": down, "pitch": math.degrees(math.asin(max(-1.0, min(1.0, -down[2]))))}


CAMERA_PARAMS = {0: 3, 1: 4, 2: 4, 3: 5, 4: 8, 5: 8, 6: 12, 7: 5, 8: 4, 9: 5, 10: 12}   # COLMAP camera model id: parameters


def read_lenses(model: Path) -> dict[int, dict]:
    """A COLMAP model's cameras.bin, by camera id: its model id (2 is SIMPLE_RADIAL: f, cx, cy, k),
    image size and parameters, in pixels of the photo it was found for."""
    out = {}
    path = model / "cameras.bin"
    if not path.exists():
        return out
    with open(path, "rb") as f:
        for _ in range(struct.unpack("<Q", f.read(8))[0]):
            cam_id, model_id = struct.unpack("<ii", f.read(8))
            width, height = struct.unpack("<QQ", f.read(16))
            params = struct.unpack(f"<{CAMERA_PARAMS[model_id]}d", f.read(8 * CAMERA_PARAMS[model_id]))
            out[cam_id] = {"model": model_id, "width": width, "height": height, "params": list(params)}
    return out


def read_cameras(model: Path) -> list[dict]:
    """The placed photos of a COLMAP model, from its images.bin: name, rotation and translation
    (world to camera), the lens it was taken with, where cameras.bin has it, and how many of its
    features became points of the model ("seen": how well it's tied to the others)."""
    out, lenses = [], read_lenses(model)
    with open(model / "images.bin", "rb") as f:
        for _ in range(struct.unpack("<Q", f.read(8))[0]):
            f.read(4)
            q = struct.unpack("<4d", f.read(32))
            t = struct.unpack("<3d", f.read(24))
            cam_id = struct.unpack("<i", f.read(4))[0]
            name = b""
            while (c := f.read(1)) != b"\0":
                name += c
            features = f.read(24 * struct.unpack("<Q", f.read(8))[0])     # x, y, and the point each became (-1: none)
            seen = sum(1 for _, _, point in struct.iter_unpack("<ddq", features) if point != -1)
            out.append({"name": name.decode(), "q": list(q), "t": list(t), "seen": seen, **({"lens": lenses[cam_id]} if cam_id in lenses else {})})
    return out


def _matrix(q):
    """World to camera, from a quaternion w, x, y, z."""
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def _angle(a, b) -> float:
    import numpy as np
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b), -1.0, 1.0))))


def level_quaternion(down) -> tuple[float, float, float, float]:
    """The shortest rotation (w, x, y, z) that takes this direction to -Y, which is down in a levelled model."""
    import numpy as np
    d = np.asarray(down, float)
    d = d / np.linalg.norm(d)
    target = np.array([0.0, -1.0, 0.0])
    axis = np.cross(d, target)
    w = 1.0 + float(d @ target)
    if w < 1e-9:    # exactly upside down: any axis across it will do
        return (0.0, 1.0, 0.0, 0.0)
    q = np.array([w, *axis])
    return tuple(float(x) for x in q / np.linalg.norm(q))


def _rotate(q, v):
    import numpy as np
    return _matrix(q) @ np.asarray(v, float)


def check(model: Path, images: Path) -> dict:
    """Compare a levelled model's down, which is -Y, with the readings of its placed photos.

    COLMAP levels a model by taking each photo's down to be along its stored pixels' columns. Photos whose EXIF says
    they're shown turned (a phone's own files, as a browser uploads them) are down along their rows instead, so the
    estimate here takes each photo's down from its orientation tag: where any is turned, it isn't COLMAP's -Y.

    Returns:
        The report for orientation.json, before any change to the model. If "iphone" has status "used",
        level_quaternion(report["iphone"]["down"]) is the correction to apply; else, if report["estimate"]["turned"],
        level_quaternion(report["estimate"]["down"]) is.
    """
    import numpy as np
    cameras = read_cameras(model)
    turned = 0
    edges = []
    for c in cameras:
        tag = exif_orientation(images / c["name"]) if images.is_dir() else None
        turned += tag in UPRIGHT_DOWN
        edges.append(_matrix(c["q"]).T @ np.asarray(UPRIGHT_DOWN.get(tag, (0.0, 1.0, 0.0))))
    edges = np.array(edges) if edges else np.zeros((0, 3))
    down = np.array([0.0, -1.0, 0.0])
    if turned:
        down = np.median(edges, axis=0) if len(edges) >= 3 else edges.mean(axis=0)
        down = down / np.linalg.norm(down)
    agree = float(np.median(np.degrees(np.arccos(np.clip(edges @ down, -1, 1))))) if len(edges) else None
    placed = {c["name"] for c in cameras}
    readings, kept = [], 0
    for p in sorted(images.iterdir()) if images.is_dir() else []:
        if p.suffix.lower() not in PHOTO_EXT or p.name.startswith("yt_"):
            continue
        r = reading(p)
        if not r:
            continue
        kept += 1
        if p.name in placed:
            c = next(c for c in cameras if c["name"] == p.name)
            d = _matrix(c["q"]).T @ np.asarray(r["down"])
            readings.append({"photo": p.name, "pitch_deg": round(r["pitch"], 1), "down": d, "src": r.get("src"), "exp": r.get("exp"), "s": r.get("s")})
    report = {"created": time.time(), "method": "photos", "placed": len(cameras), "cameras_kept": True,
              "estimate": {"down": [float(x) for x in down], "photos_agree_deg": None if agree is None else round(agree, 1),
                           "turned": turned, "off_colmap_deg": round(_angle(down, [0.0, -1.0, 0.0]), 1)},
              "iphone": {"status": "no_readings", "kept_with_readings": kept, "placed_with_readings": len(readings)}}
    if not readings:
        return report
    turns = _by_turns(readings)
    if turns:
        mean, used = turns
        report["iphone"]["turns"] = used
        ds = np.array([r["down"] for r in readings if r.get("src") == "turn"])
    else:
        ds = np.array([r["down"] for r in readings])
        mean = np.median(ds, axis=0) if len(ds) >= 3 else ds.mean(axis=0)
    mean = mean / np.linalg.norm(mean)
    off = _angle(mean, down)
    spread = max(_angle(d, mean) for d in ds)
    report["iphone"].update({
        "down": [float(x) for x in mean], "off_estimate_deg": round(off, 1),
        "readings_agree_deg": round(spread, 1),
        "readings": [{"photo": r["photo"], "pitch_deg": r["pitch_deg"], "off_estimate_deg": round(_angle(r["down"], down), 1)} for r in readings]})
    agreed = len(ds) >= AGREE_LEAST and spread <= AGREE_DEG
    report["iphone"]["status"] = "used" if off <= MAX_DISAGREEMENT or agreed else "rejected"
    return report


TURN_LEAST = 3          # placed photos whose down a turn on the spot set right, for those alone to level the mesh
TURN_EXP_LEAST = 0.05   # degrees: no turn is counted as surer than this
TURN_EXP_UNKNOWN = 0.3  # and one that didn't say, as this


def _by_turns(readings: list[dict]):
    """Down from the placed photos whose down a turn on the spot found (src "turn"), when there are TURN_LEAST of
    them: those of each spell of tracking (each its own world, with its own turn) taken together by their median, and
    the spells weighed by how many photos each has over its turn's likely error squared. A later visit's turn (a
    capture carried on) thereby outweighs a worse earlier one. Returns (down, [{s, photos, expected_deg}]) or None.
    """
    import numpy as np
    turn = [r for r in readings if r.get("src") == "turn"]
    if len(turn) < TURN_LEAST:
        return None
    total, used = np.zeros(3), []
    for s in sorted({r.get("s") or "" for r in turn}):
        mine = [r for r in turn if (r.get("s") or "") == s]
        med = np.median(np.array([r["down"] for r in mine]), axis=0)
        exps = sorted(r["exp"] for r in mine if r.get("exp"))
        exp = max(TURN_EXP_LEAST, exps[len(exps) // 2] if exps else TURN_EXP_UNKNOWN)
        total += med / np.linalg.norm(med) * len(mine) / exp ** 2
        used.append({"s": s, "photos": len(mine), "expected_deg": round(exp, 2)})
    return total / np.linalg.norm(total), used


def after_levelling(report: dict, q, method: str = "iphone") -> dict:
    """The report once the model has been turned by q, so that both directions are in the mesh's coordinates.

    Args:
        method: what it was levelled by: "iphone" (the readings) or "photos" (the estimate).
    """
    report["method"] = method
    report["estimate"]["down"] = [float(x) for x in _rotate(q, report["estimate"]["down"])]
    if "down" in report["iphone"]:
        report["iphone"]["down"] = [float(x) for x in _rotate(q, report["iphone"]["down"])]
    return report


def no_cameras(images: Path) -> dict:
    """The report for a mesh whose cameras weren't kept: its readings can't be related to it."""
    kept = 0
    if images.is_dir():
        kept = sum(1 for p in images.iterdir() if p.suffix.lower() in PHOTO_EXT and not p.name.startswith("yt_") and reading(p))
    return {"created": time.time(), "method": "photos", "cameras_kept": False, "estimate": {"down": [0.0, -1.0, 0.0], "photos_agree_deg": None},
            "iphone": {"status": "no_cameras", "kept_with_readings": kept}}


def save(mesh_dir: Path, report: dict, model: Path | None = None) -> None:
    """Keep a mesh's report, and its cameras if there's a model to take them from."""
    mesh_dir.mkdir(parents=True, exist_ok=True)
    if model is not None:
        (mesh_dir / CAMERAS_FILE).write_text(json.dumps(read_cameras(model)))
    tmp = mesh_dir / (FILE + ".partial")
    tmp.write_text(json.dumps(report))
    tmp.replace(mesh_dir / FILE)


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((mesh_dir / FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None
