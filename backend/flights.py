"""Drone flights kept (flightplan.py plans them; app/flyer's planner.py serves their page, on the phone): each a folder of its own

  photo.jpg     the photo it's planned on, upright, with nothing stored in it (where it was taken is in the document)
  solid.npz     only for a flight planned on a mesh (flightrock.py): the mesh, as what its places are kept clear of
  views/<key>/  only for one: pictures of the mesh from near the places of the plan with that key, drawn by the page as it's
                approved, that the drone finds where it is by: <n>.jpg, and <n>.far, how far ahead each pixel of it is
  flight.json   {id, name, rev, created, updated, w, h, photo: its hash, doc: what the page edits, from: the mesh and photo it
                came from, solid: only for one planned on a mesh, where the flight is in it (flightrock.document()'s), approved: {at, by, key, plan: the plan as approved, the file to download} or null}

An approval is of one plan: it holds only while the document still gives the plan with that key, so any change makes the
flight a draft again, and undoing the change makes it approved again.
"""
from __future__ import annotations

import functools
import hashlib
import io
import json
import math
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

import flightgeom
import flightplan

VIEW_FAR = (640, 360)       # the size of the picture of distances in a view
SOLID = "solid.npz"

FLIGHT, PHOTO = "flight.json", "photo.jpg"
MOST_SIDE = 4096            # pixels: the kept photo's longer side
MOST_PIXELS = 120_000_000   # in a photo sent: more is refused before it's read
F35_GUESS = 26.0            # mm: a phone's main camera, where a photo doesn't say its own
EXIF_IFD, F35, ORIENTATION = 0x8769, 0xA405, 0x0112
_lock = threading.Lock()    # one flight changed at a time


class Changed(Exception):
    """What was sent isn't of the flight as it's kept now; `view` is that."""

    def __init__(self, why: str, view: dict):
        super().__init__(why)
        self.view = view


def _folder(root: Path, fid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", fid):
        raise KeyError(fid)
    return root / fid


def load(root: Path, fid: str) -> dict:
    """A flight as kept.

    Raises:
        KeyError: there's none.
    """
    try:
        return json.loads((_folder(root, fid) / FLIGHT).read_text())
    except (OSError, ValueError):
        raise KeyError(fid) from None


def _save(root: Path, flight: dict) -> None:
    f = _folder(root, flight["id"]) / FLIGHT
    tmp = f.with_suffix(".partial")
    tmp.write_text(json.dumps(flight))
    tmp.replace(f)


@functools.lru_cache(maxsize=2)
def _solid(path: str):
    import flightrock
    return flightrock.Solid.load(path)


def _made(root: Path, flight: dict) -> dict:
    mesh = (_solid(str(_folder(root, flight["id"]) / SOLID)), flight["solid"]) if flight.get("solid") else None
    return flightplan.plan(flight["doc"], flight["w"] / flight["h"], flight["photo"], mesh)


def view(root: Path, flight: dict) -> dict:
    """A flight as the page takes it, with its plan as its document gives it now."""
    made = _made(root, flight)
    yes = flight.get("approved")
    return {**{k: flight.get(k) for k in ("id", "name", "rev", "created", "updated", "w", "h", "doc", "from")}, "plan": made,
            "status": "approved" if yes and yes["key"] == made["key"] else "draft",
            "approved": {k: yes[k] for k in ("at", "by", "key")} if yes and yes["key"] == made["key"] else None}


def listed(root: Path) -> list[dict]:
    """Every flight, the last changed first."""
    out = []
    for f in root.glob(f"*/{FLIGHT}") if root.is_dir() else []:
        try:
            one = json.loads(f.read_text())
            now = flightplan.key(one["doc"], one["photo"])
            out.append({**{k: one.get(k) for k in ("id", "name", "created", "updated")}, "status": "approved" if (one.get("approved") or {}).get("key") == now else "draft",
                        "shots": (one.get("sums") or {}).get("shots"), "minutes": (one.get("sums") or {}).get("minutes")})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda x: -(x["updated"] or 0))


def field_of_view(f35: float, w: int, h: int) -> float:
    """How far across a photo sees, in degrees, from its lens's 35 mm equivalent."""
    return math.degrees(2 * math.atan(flightgeom.FULL_FRAME / 2 / f35 * w / math.hypot(w, h)))


def read_photo(data: bytes, tmp: Path) -> tuple[bytes, int, int, dict]:
    """A photo sent, as it's kept: upright, as a JPEG with nothing stored in it; its size; and what it said of its
    camera: {camera: {hfov, pitch?, roll?}, place?: {lat, lng, bearing}}.

    Args:
        tmp: a file to put it in while its readings are read.

    Raises:
        ValueError: it isn't a photo that can be read, in words for the page.
    """
    from PIL import Image, ImageOps

    import heading
    import orientation
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MOST_PIXELS:
            raise ValueError("that photo is too big")
        exif = im.getexif()
        tag, f35 = exif.get(ORIENTATION), exif.get_ifd(EXIF_IFD).get(F35)
        upright = ImageOps.exif_transpose(im).convert("RGB")
    except ValueError:
        raise
    except Exception:
        raise ValueError("that isn't a photo this can read: send a JPEG or PNG") from None
    w, h = upright.size
    if min(w, h) < 200:
        raise ValueError("that photo is too small to plan on")
    try:
        f35 = float(f35 or 0)
    except (TypeError, ValueError):
        f35 = 0.0
    said: dict = {"camera": {"hfov": round(field_of_view(f35 if 8 <= f35 <= 600 else F35_GUESS, w, h), 2)}}
    tmp.write_bytes(data)
    try:
        got = orientation.reading(tmp)
        if got:
            x, y = got["down"][:2]
            x, y = {6: (-y, x), 8: (y, -x), 3: (-x, -y)}.get(tag, (x, y))       # as shown, not as stored
            if y > 0:
                said["camera"].update(pitch=round(got["pitch"], 2), roll=round(math.degrees(math.atan2(x, y)), 2))
        faced = heading._photo_direction(tmp)
        if faced and faced["place"]:
            lat, lng = faced["place"]
            deg = faced["deg"]
            if faced["magnetic"]:
                import declination
                deg += declination.declination(lat, lng, faced["year"])
            said["place"] = {"lat": lat, "lng": lng, "bearing": round(deg % 360, 1)}
    except Exception as e:  # noqa: BLE001 - readings are a help: the page has them all to fill in
        print(f"flights: reading a photo's own notes: {type(e).__name__}: {e}", flush=True)
    finally:
        tmp.unlink(missing_ok=True)
    if max(w, h) > MOST_SIDE:
        upright.thumbnail((MOST_SIDE, MOST_SIDE))
    out = io.BytesIO()
    icc = upright.info.get("icc_profile")
    upright.save(out, "JPEG", quality=92, **({"icc_profile": icc} if icc else {}))
    return out.getvalue(), *upright.size, said


def create(root: Path, data: bytes, name: str = "", part: dict | None = None, source: dict | None = None, solid=None, where: dict | None = None) -> dict:
    """A new flight on a photo.

    Args:
        part: what of its document is known already (flightmesh.start()'s), in place of what the photo says itself.
        source: the mesh and photo it's from.
        solid, where: for one planned on a mesh, its flightrock.Solid and where the flight is in it.

    Returns:
        Its view.

    Raises:
        ValueError: as read_photo(), or part isn't a document's.
    """
    fid = secrets.token_hex(6)
    d = _folder(root, fid)
    d.mkdir(parents=True)
    try:
        jpeg, w, h, said = read_photo(data, d / "sent.partial")
        doc = flightplan.clean({**said, **(part or {})})
        (d / PHOTO).write_bytes(jpeg)
        now = time.time()
        flight = {"id": fid, "name": (name or "").strip()[:120] or "A flight", "rev": 1, "created": now, "updated": now, "w": w, "h": h,
                  "photo": hashlib.sha256(jpeg).hexdigest()[:24], "doc": doc, "from": source, "approved": None}
        if solid is not None:
            solid.save(d / SOLID)
            flight["solid"] = where
        return _kept(root, flight)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise


def _kept(root: Path, flight: dict) -> dict:
    """Keep a flight as it is now, with its plan's sums for the list; its view."""
    got = view(root, flight)
    flight["sums"] = {k: (got["plan"]["stats"] or {}).get(k) for k in ("shots", "minutes")}
    _save(root, flight)
    return got


def change(root: Path, fid: str, doc, rev) -> dict:
    """A flight's document as the page has it now.

    Raises:
        KeyError: no such flight. ValueError: it isn't a document. Changed: it was changed since revision `rev`.
    """
    doc = flightplan.clean(doc)
    with _lock:
        flight = load(root, fid)
        if rev != flight["rev"]:
            raise Changed("this flight was changed somewhere else since", view(root, flight))
        if flight.get("solid"):     # where its picture was drawn from isn't the page's to change: it's what places the flight in the mesh
            doc = {**doc, **{k: flight["doc"][k] for k in ("scale", "camera", "foot")}}
        flight.update(doc=doc, rev=flight["rev"] + 1, updated=time.time())
        return _kept(root, flight)


def rename(root: Path, fid: str, name) -> dict:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("a flight needs a name")
    with _lock:
        flight = load(root, fid)
        flight["name"] = name.strip()[:120]
        return _kept(root, flight)


def views(root: Path, fid: str) -> tuple[str, list[dict]]:
    """Where the page is to draw a flight's mesh from: its plan's key and flightrock.Placed.views(). None for one planned on a photo."""
    import flightrock
    flight = load(root, fid)
    made = _made(root, flight)
    if not flight.get("solid") or made["problems"]:
        return made["key"], []
    wall = flightplan.wall_of(flight["doc"], flight["w"] / flight["h"])
    return made["key"], flightrock.Placed(_solid(str(_folder(root, fid) / SOLID)), flight["solid"], wall).views(made, flightgeom.DRONES[flight["doc"]["settings"]["drone"]])


def keep_view(root: Path, fid: str, key: str, n: int, jpeg: bytes, far: bytes) -> None:
    """Keep a view the page drew.

    Raises:
        KeyError: no such flight. ValueError: it isn't one of that plan's.
    """
    flight = load(root, fid)
    if not flight.get("solid") or key != flightplan.key(flight["doc"], flight["photo"]) or not 0 <= n < 100 or jpeg[:2] != b"\xff\xd8" \
            or len(far) != 2 * VIEW_FAR[0] * VIEW_FAR[1]:
        raise ValueError("that isn't a view of this flight's plan as it is now")
    d = _folder(root, fid) / "views" / key
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{n}.jpg").write_bytes(jpeg)
    (d / f"{n}.far").write_bytes(far)


def approve(root: Path, fid: str, key, by: str | None) -> dict:
    """Approve the plan with that key, as whoever approves it saw it, and keep the file it's flown from.

    Raises:
        KeyError: no such flight. Changed: its plan isn't that one now. ValueError: the plan has problems.
    """
    with _lock:
        flight = load(root, fid)
        got = view(root, flight)
        if key != got["plan"]["key"]:
            raise Changed("the plan has changed since it was shown: look at it again", got)
        if got["plan"]["problems"]:
            raise ValueError("it can't be approved yet: " + got["plan"]["problems"][0])
        said = {"at": time.time(), "by": by, "key": key}
        plan = flightplan.to_fly(flight, flight["doc"], got["plan"], said, flight["w"] / flight["h"])
        if flight.get("solid"):
            if flight["solid"].get("live_hfov"):
                plan["live_hfov"] = flight["solid"]["live_hfov"]
            _, asked = views(root, fid)
            d = _folder(root, fid) / "views"
            if not all((d / key / f"{n}.{kind}").is_file() for n in range(len(asked)) for kind in ("jpg", "far")):
                raise ValueError("the mesh hasn't been drawn for the drone to find its place by: approve it again")
            plan["views"] = [{**{k: v[k] for k in ("x", "y", "z", "turn", "tilt")}, **{k: v["camera"][k] for k in ("w", "h", "hfov")},
                              "dw": VIEW_FAR[0], "dh": VIEW_FAR[1], "picture": f"views/{key}/{n}.jpg", "far": f"views/{key}/{n}.far"} for n, v in enumerate(asked)]
            for old in d.iterdir():
                if old.name != key:
                    shutil.rmtree(old, ignore_errors=True)
        flight["approved"] = {**said, "plan": plan}
        return _kept(root, flight)


def unapprove(root: Path, fid: str) -> dict:
    with _lock:
        flight = load(root, fid)
        flight["approved"] = None
        return _kept(root, flight)


def approved_plan(root: Path, fid: str) -> dict | None:
    """The file to fly from, while the flight is still what was approved; else None."""
    flight = load(root, fid)
    yes = flight.get("approved")
    return yes["plan"] if yes and yes["key"] == flightplan.key(flight["doc"], flight["photo"]) else None


def delete(root: Path, fid: str) -> None:
    with _lock:
        load(root, fid)
        shutil.rmtree(_folder(root, fid))
