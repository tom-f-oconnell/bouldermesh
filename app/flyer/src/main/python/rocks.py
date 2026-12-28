"""Climbs' meshes from boulderme.sh, kept on the phone so that flights are planned and flown on them without signal. Only
what anyone may see there is asked for, and nothing of the phone's or its flights' is sent: a climb's name as it's
searched for, and which mesh.

Each is a folder of its own:

  mesh.glb      the mesh, the site's middle-sized copy (the full one where it has no other)
  image<n>      its textures, in the GLB's order, made smaller where there are many
  labels        which piece each face is of, where an editor has hidden pieces
  solid.npz     its surface as flightrock.Solid, once the page has read it
  empty         only of a wall scouted with the drone (ScoutKeep.kt makes those folders): what was seen to be empty
  rock.json     {id, name, area, climbs, at, bytes, mpu: metres a unit, heading, place, images, hidden: [piece], label_bytes,
                lines: [{name, climb, p}], sets: [{id, name, holds: [{id, p, role, r_m}]}],
                scouted: only of a scouted one, {low, cell, n: empty's grid, hfov: the live video's, measured}}, written last
"""
from __future__ import annotations

import json
import math
import re
import shutil
import ssl
import struct
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

SITE = "https://boulderme.sh"
ROCK = "rock.json"
MOST_MB = 400               # of one mesh: more isn't a phone's to draw
_doing: dict[str, dict] = {}        # mesh id: {name, done, of, error}, of those being downloaded or that failed
_lock = threading.Lock()


class NoSignal(ValueError):
    pass


def _trust():
    """The certificates to trust: Python on Android doesn't look at the phone's own, so its usual list of them is used."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _open(path: str):
    try:
        return urlopen(Request(SITE + path, headers={"User-Agent": "bouldermesh-flyer"}), timeout=30, context=_trust())
    except HTTPError:
        raise
    except (URLError, OSError) as e:
        raise NoSignal(f"boulderme.sh can't be reached: is there signal? ({getattr(e, 'reason', e)})") from None


def _json(path: str, missing=None):
    try:
        with _open(path) as r:
            return json.load(r)
    except HTTPError as e:
        if e.code == 404:
            return missing
        raise ValueError(f"boulderme.sh answered {e.code}") from None


def _id(mid) -> str:
    if not isinstance(mid, str) or not re.fullmatch(r"[0-9a-f]{12}", mid):
        raise KeyError(mid)
    return mid


def search(words: str) -> list[dict]:
    """The climbs whose name has these words and that have a mesh: [{id, name, area, grade}]."""
    got = _json("/api/climbs?" + urlencode({"q": words.strip()[:100]}), [])
    return [{"id": c["id"], "name": c.get("name") or "A climb", "grade": (c.get("grade") or "").split(" ")[0], "area": ", ".join((c.get("area_path") or [])[-2:])}
            for c in got if (c.get("n_links") or 0) + (c.get("n_boulder") or 0) + (c.get("n_shared") or 0) > 0][:40]


def meshes_of(climb: str) -> list[dict]:
    """A climb's meshes, its own first: [{id, name}]."""
    got = _json(f"/api/climbs/{_id(climb)}")
    if not got:
        raise KeyError(climb)
    out: dict[str, dict] = {}
    for m in (got.get("meshes") or []) + ((got.get("boulder") or {}).get("meshes") or []):
        if not m.get("hidden") and not m.get("replaced_by"):
            out.setdefault(m["id"], {"id": m["id"], "name": m.get("name") or "A mesh", "climb": got.get("name"), "area": ", ".join((got.get("area_path") or [])[-2:]),
                                     "place": [m["lat"], m["lng"]] if m.get("lat") is not None and m.get("lng") is not None else
                                     [got["lat"], got["lng"]] if got.get("lat") is not None and got.get("lng") is not None else None})
    return list(out.values())


def listed(root: Path) -> dict:
    """{rocks: those kept, the last first, doing: {id: {name, done, of, error}}}."""
    out = []
    for f in root.glob(f"*/{ROCK}") if root.is_dir() else []:
        try:
            r = json.loads(f.read_text())
            out.append({**{k: r.get(k) for k in ("id", "name", "area", "at", "bytes", "climbs")}, "sized": bool(r.get("mpu")), "scouted": bool(r.get("scouted")), "ready": (f.parent / "solid.npz").is_file(),
                        "lines": [{"name": x["name"], "asked": x.get("climb") in r["climbs"]} for x in r["lines"]], "sets": [{"id": s["id"], "name": s["name"], "holds": len(s["holds"])} for s in r["sets"]]})
        except (OSError, ValueError, KeyError):
            continue
    with _lock:
        return {"rocks": sorted(out, key=lambda r: -(r["at"] or 0)), "doing": {k: dict(v) for k, v in _doing.items()}}


def load(root: Path, mid: str) -> dict:
    try:
        return json.loads((root / _id(mid) / ROCK).read_text())
    except (OSError, ValueError):
        raise KeyError(mid) from None


def file(root: Path, mid: str, name: str) -> bytes:
    if not re.fullmatch(r"mesh\.glb|labels|image\d{1,3}", name):
        raise KeyError(name)
    try:
        return (root / _id(mid) / name).read_bytes()
    except OSError:
        raise KeyError(name) from None


def delete(root: Path, mid: str) -> None:
    """Flights planned on it keep their own shape of it, but can't be approved anew without it."""
    shutil.rmtree(root / _id(mid), ignore_errors=True)
    with _lock:
        _doing.pop(mid, None)


def start(root: Path, mid: str, climb: str | None) -> None:
    """Start downloading a mesh; listed() tells how it goes."""
    _id(mid)
    with _lock:
        if mid in _doing and not _doing[mid]["error"]:
            return
        _doing[mid] = {"name": "", "done": 0, "of": 0, "error": None}

    def run():
        try:
            download(root, mid, climb)
            with _lock:
                _doing.pop(mid, None)
        except Exception as e:  # noqa: BLE001 - the page says what went wrong
            print(f"rocks: {mid}: {type(e).__name__}: {e}", flush=True)
            shutil.rmtree(root / f"{mid}.partial", ignore_errors=True)
            with _lock:
                _doing[mid]["error"] = str(e) if isinstance(e, ValueError) else f"it failed ({type(e).__name__}: {e})"
    threading.Thread(target=run, daemon=True, name=f"rock {mid}").start()


def _images(glb: Path) -> list[str]:
    """The files a GLB's textures are in."""
    with open(glb, "rb") as f:
        head = f.read(20)
        if head[:4] != b"glTF":
            raise ValueError("what came isn't a mesh")
        doc = json.loads(f.read(struct.unpack("<I", head[12:16])[0]))
    out = []
    for im in doc.get("images") or []:
        uri = im.get("uri")
        if not uri or uri.startswith("data:") or "/" in uri or ".." in uri:
            raise ValueError("this mesh's textures aren't kept as this app reads them")
        out.append(uri)
    return out


def _sets(beta: dict | None) -> list[dict]:
    """A mesh's beta as sets of holds: those made by people, then each video's."""
    out = []
    for one in (beta or {}).get("sets") or []:
        out.append((f"set-{one.get('id')}", one.get("name") or "A set", one.get("holds") or []))
    for one in ((beta or {}).get("found") or {}).get("videos") or []:
        out.append((f"video-{one.get('tag')}", f"{one.get('name') or 'A climber'}'s beta", [h for h in one.get("holds") or [] if not h.get("off")]))
    got = [{"id": sid, "name": f"{name} ({len(holds)} holds)", "holds": [{"id": h.get("id"), "p": h["p"], "role": h.get("role"), "r_m": h.get("r_m")}
                                                                             for h in holds if h.get("p")]} for sid, name, holds in out]
    return [s for s in got if s["holds"]]


def download(root: Path, mid: str, climb: str | None = None) -> dict:
    """Fetch a mesh and what's known of it; its rock.json.

    Raises:
        ValueError: it can't be had, in words for the page (NoSignal: the site can't be reached).
    """
    about = next((m for m in meshes_of(climb) if m["id"] == mid), None) if climb else None
    about = about or {"name": "A mesh", "climb": None, "area": "", "place": None}
    with _lock:
        said = _doing.setdefault(mid, {"name": "", "done": 0, "of": 0, "error": None})
        said["name"] = about["climb"] or about["name"]
    d = root / f"{_id(mid)}.partial"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)

    def fetch(path: str, name: str) -> int:
        n = 0
        with _open(path) as r, open(d / name, "wb") as f:
            size = r.headers.get("Content-Length")
            said["of"] += int(size) if size else 0
            while part := r.read(1 << 18):
                f.write(part)
                n += len(part)
                said["done"] += len(part)
                if said["done"] > MOST_MB * 1e6:
                    raise ValueError(f"it's over {MOST_MB} MB, more than this app takes")
        if size and n != int(size):
            raise NoSignal("the download was cut off: try again")
        return n
    total = 0
    for lod in ("middle", "full"):
        try:
            total += fetch(f"/meshes/{mid}/mesh.glb?lod={lod}", "mesh.glb")
            break
        except HTTPError as e:
            if e.code != 404 or lod == "full":
                raise ValueError("boulderme.sh has no copy of this mesh" if e.code == 404 else f"boulderme.sh answered {e.code}") from None
    uris = _images(d / "mesh.glb")
    side = 4096 if len(uris) == 1 else 2048 if len(uris) <= 4 else 1024
    try:
        for n, uri in enumerate(uris):
            total += fetch(f"/meshes/{mid}/{quote(uri)}?max={side}", f"image{n}")
        clean = _json(f"/api/meshes/{mid}/cleanup") or {}
        hidden = [int(n) for n in clean.get("removed") or []]
        if hidden:
            total += fetch(f"/meshes/{mid}/cleanup_faces.bin?lod={lod}", "labels")
    except HTTPError as e:
        raise ValueError(f"boulderme.sh answered {e.code} for part of this mesh") from None
    size = (_json(f"/meshes/{mid}/scale.json") or {}).get("metres_per_unit")
    heading = ((_json(f"/api/meshes/{mid}/heading") or {}).get("heading") or {}).get("deg")
    rock = {"id": mid, "name": about["climb"] or about["name"], "area": about["area"], "at": time.time(), "bytes": total,
            "climbs": [climb] if climb else [], "mpu": size if isinstance(size, (int, float)) and math.isfinite(size) and size > 0 else None, "heading": heading,
            "place": about["place"], "images": [f"image{n}" for n in range(len(uris))], "hidden": hidden, "label_bytes": clean.get("label_bytes") or 2,
            "lines": [{"name": x.get("name") or "Line", "climb": x.get("climb"), "p": x["p"]} for x in (_json(f"/api/meshes/{mid}/lines") or {}).get("lines") or [] if len(x.get("p") or []) > 1],
            "sets": _sets(_json(f"/api/meshes/{mid}/beta"))}
    (d / ROCK).write_text(json.dumps(rock))
    shutil.rmtree(root / mid, ignore_errors=True)
    d.rename(root / mid)
    return rock
