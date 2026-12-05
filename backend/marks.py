"""Areas of meshes editors mark as bad (a texture seam, a hole, a blur), kept for review and fixing.

An editor draws round the area in the viewer's editor (its Mark bad tool) and may say why. Each mark is kept in
DATA_DIR/marks/<mesh>/<mark>.json, with what the view looked like as it was drawn (<mark>.jpg) and the mesh's own faces
inside it (<mark>.faces: little-endian uint32 face indices, in the mesh's own order, not a packed copy's), so it
outlives the copy it was drawn on. The admin page's Site tab lists them, newest first, to be ticked off once dealt with.
Nothing of the mesh changes.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path

import feedback

KINDS = {"seam": "Texture seam", "blur": "Blurry texture", "texture": "Wrong texture (a person, the sky, other rock)",
         "hole": "Hole", "surface": "Wrong or bumpy surface", "other": "Something else"}
NOTE = 2000             # characters of the reason given
IMAGE_BYTES = 2 * 2**20     # the largest picture of the view taken
REQUEST_BYTES = 4 * 2**20   # the largest request: the picture in base64, and a bit for each face of a big copy, gzipped
ID = re.compile(r"[0-9a-f]{6,32}")


def _dir(root: Path, mid: str) -> Path:
    if not ID.fullmatch(mid):
        raise ValueError("not a mesh's id")
    return root / mid


def add(root: Path, mid: str, faces, kind: str, note: str, camera: dict | None, image: bytes | None, by: str,
        lod: str | None) -> dict:
    """Keep a mark of these faces of the mesh (a numpy array of its own face indices), returning its record.

    Args:
        kind: one of KINDS, or empty.
        note: why it's bad, as typed (cleaned here), or empty.
        camera: {eye, target}, in the mesh's own coordinates, as the viewer's lookFrom() takes them.
        image: the view as it was drawn, as a JPEG.
        by: who marked it.
        lod: the copy it was drawn on (glbpack.LODS), or None for the mesh's own file.
    """
    import numpy as np
    if kind and kind not in KINDS:
        raise ValueError(f"kind: one of {', '.join(KINDS)}")
    if not len(faces):
        raise ValueError("no faces of the mesh inside that line")
    if image is not None and (len(image) > IMAGE_BYTES or image[:3] != b"\xff\xd8\xff"):
        raise ValueError(f"image: a JPEG of at most {IMAGE_BYTES // 2**20} MB")
    if camera is not None:
        try:
            camera = {k: [float(x) for x in camera[k]][:3] for k in ("eye", "target")}
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError("camera: {eye, target}, three numbers each") from e
    d = _dir(root, mid)
    d.mkdir(parents=True, exist_ok=True)
    mark = secrets.token_hex(6)
    faces = np.unique(np.asarray(faces, "<u4"))
    (d / f"{mark}.faces").write_bytes(faces.tobytes())
    if image is not None:
        (d / f"{mark}.jpg").write_bytes(image)
    rec = {"id": mark, "mesh": mid, "time": time.time(), "by": by, "kind": kind or None, "note": feedback.clean(note or "", lines=True)[:NOTE],
           "faces": int(faces.size), "lod": lod, "camera": camera, "image": image is not None, "resolved": None}
    (d / f"{mark}.json").write_text(json.dumps(rec))
    return rec


def load(root: Path, mid: str, mark: str) -> dict | None:
    if not ID.fullmatch(mark):
        return None
    try:
        return json.loads((_dir(root, mid) / f"{mark}.json").read_text())
    except (OSError, ValueError):
        return None


def faces(root: Path, mid: str, mark: str):
    """A mark's faces, as the mesh's own face indices (numpy), or None."""
    import numpy as np
    try:
        return np.frombuffer((_dir(root, mid) / f"{mark}.faces").read_bytes(), "<u4") if ID.fullmatch(mark) else None
    except OSError:
        return None


def image(root: Path, mid: str, mark: str) -> Path | None:
    """The picture of the view a mark was drawn on, if it has one."""
    if not ID.fullmatch(mid) or not ID.fullmatch(mark):
        return None
    f = root / mid / f"{mark}.jpg"
    return f if f.is_file() else None


def resolve(root: Path, mid: str, mark: str, done: bool, by: str) -> dict:
    """Tick a mark off as dealt with (done), or put it back on the list."""
    rec = load(root, mid, mark)
    if not rec:
        raise ValueError("no such mark")
    rec["resolved"] = {"time": time.time(), "by": by} if done else None
    (root / mid / f"{mark}.json").write_text(json.dumps(rec))
    return rec


def listing(root: Path, mid: str | None = None, limit: int = 300) -> list[dict]:
    """Marks, newest first: of one mesh, or of all."""
    out = []
    dirs = [root / mid] if mid else (sorted(root.iterdir()) if root.is_dir() else [])
    for d in dirs:
        for f in d.glob("*.json") if d.is_dir() else ():
            try:
                out.append(json.loads(f.read_text()))
            except (OSError, ValueError):
                pass
    return sorted(out, key=lambda r: -r.get("time", 0))[:limit]


def state(root: Path) -> dict:
    """For the admin page: the marks, and how many aren't dealt with yet."""
    every = listing(root)
    return {"recent": every, "open": sum(1 for r in every if not r.get("resolved")), "kinds": KINDS}
