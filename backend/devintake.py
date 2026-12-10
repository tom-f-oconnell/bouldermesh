"""Intake: a mesh made outside the queue, taken in as a project's mesh.

An experiment run on another machine (a join of two models tried offline, a new mapper, settings nothing here has yet)
can end in a mesh worth looking at in the viewer, or keeping. deploy/intake.py sends one here over SSH, as deploy/show.py
sends the Dev tab's pictures: whoever can sign in to the server may, nothing here listens to the internet, and there is
no token to keep or to leak.

Each intake is a folder, DEBUG/intake/<id>/:

    mesh/        the mesh's folder as the pipeline leaves one (pipeline.reconstruct()'s out_dir): mesh.glb with its
                 textures, and what was kept of its placing. Only mesh.glb and reconstruction.tar.gz (reconstruction.py:
                 its model, which says where its photos' cameras are) must be there; cameras.json and models.json are
                 made from the model where they aren't (fill()). Flat: files only.
    intake.json  {title, by, at, project, note}, written by intake.py once mesh/ is all there: the project (its id)
                 whose mesh this becomes
    status.json  written here: {id, state, updated, mesh, error}

Its state is "waiting" (its project has a job of its own going: looked at again once that ends), "queued", "running",
"done" (with `mesh`, the mesh it became), "refused" (with `error`: it can't be a mesh of that project, and nothing was
changed) or "failed" (taking it in went wrong: its project's log says how).

Taken in, it's the project's mesh as one the server made would be (server.run_reconstruct()'s taken): judged against the
project's mesh before, which it replaces or becomes an older version of; cleaned, packed, sized and its beta found. Its
record of what it was made from (inputs.json) says it was taken in, and from which intake. Every photo its cameras are of
must be among the project's: what's made from a mesh's cameras reads the photos there. mesh/ is removed once it's
taken in.

The server looks every few seconds (server.py's dev_intake_worker()); nothing here knows projects or meshes.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from pathlib import Path

import orientation
import reconstruction

INTAKE, STATUS, MESH = "intake.json", "status.json", "mesh"
ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,60}")      # as the Dev tab's (devshow.ID): in the order they were made
PROJECT = re.compile(r"[0-9a-f]{12}")
MESH_FILE = "mesh.glb"
MODELS_FILE = "models.json"     # pipeline.MODELS_FILE
ENDED = ("done", "refused", "failed")
LOOKED_MOST = 20        # intakes looked at in one pass, the oldest first


def _read(path: Path) -> dict | None:
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def read(root: Path, id_: str) -> dict | None:
    """An intake's record, or None where it isn't one (yet): no such folder, or intake.json isn't whole or names no project."""
    if not ID.fullmatch(id_):
        return None
    rec = _read(root / id_ / INTAKE)
    if not rec or not PROJECT.fullmatch(str(rec.get("project") or "")):
        return None
    return {"id": id_, "title": str(rec.get("title") or id_)[:200], "by": str(rec.get("by") or "")[:60], "at": rec.get("at"),
            "project": rec["project"], "note": str(rec.get("note") or "")[:1000]}


def status(root: Path, id_: str) -> dict | None:
    return _read(root / id_ / STATUS) if ID.fullmatch(id_) else None


def say(root: Path, id_: str, state: str, **more) -> dict:
    """Write an intake's status: its state, and whatever more there is to say (mesh, error)."""
    rec = {"id": id_, "state": state, "updated": time.time(), **{k: v for k, v in more.items() if v is not None}}
    tmp = root / id_ / (STATUS + ".partial")
    tmp.write_text(json.dumps(rec))
    tmp.replace(root / id_ / STATUS)
    return rec


def due(root: Path) -> list[dict]:
    """The intakes to look at, oldest first: whole, and neither queued, running nor ended."""
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        rec = read(root, d.name) if d.is_dir() else None
        if rec and (status(root, d.name) or {}).get("state") in (None, "waiting"):
            out.append(rec)
    return out[:LOOKED_MOST]


def unfinished(root: Path) -> list[dict]:
    """The intakes queued or running, with their status: what a restart finds cut short."""
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        rec = read(root, d.name) if d.is_dir() else None
        st = status(root, d.name) if rec else None
        if rec and st and st.get("state") in ("queued", "running"):
            out.append({**rec, "status": st})
    return out


def listing(root: Path, latest: int = 12) -> list[dict]:
    """The latest intakes, newest first, each with its status: what the admin page and intake.py show."""
    out = []
    for d in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
        rec = read(root, d.name) if d.is_dir() else None
        if rec:
            out.append({**rec, "status": status(root, d.name)})
        if len(out) >= latest:
            break
    return out


def placed(mesh: Path) -> list[str] | None:
    """The photos an intake's mesh places: its cameras.json's, or its kept model's; None where neither can be read."""
    try:
        cams = json.loads((mesh / orientation.CAMERAS_FILE).read_text())
        return sorted(c["name"] for c in cams)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    cams = _model_cameras(mesh)
    return sorted(c["name"] for c in cams) if cams else None


def _model_cameras(mesh: Path) -> list[dict] | None:
    if not (mesh / reconstruction.FILE).is_file():
        return None
    tmp = Path(tempfile.mkdtemp(prefix="intake-", dir=mesh.parent))
    try:
        if reconstruction.unpack(mesh, tmp) is None:
            return None
        return orientation.read_cameras(tmp / "model")
    except Exception:  # noqa: BLE001: a model that can't be read is no model
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def problem(mesh: Path, photos: set[str]) -> str | None:
    """Why an intake's mesh folder can't become a mesh of a project with these photos, or None: it must be flat, hold
    mesh.glb and a kept reconstruction that can be read, and place only photos the project has."""
    if not mesh.is_dir():
        return "it has no mesh folder"
    odd = sorted(p.name for p in mesh.iterdir() if not p.is_file() or p.is_symlink())
    if odd:
        return f"its mesh folder holds what isn't a plain file ({', '.join(odd[:3])})"
    if not (mesh / MESH_FILE).is_file():
        return f"it has no {MESH_FILE}"
    if not (mesh / reconstruction.FILE).is_file():
        return f"it has no {reconstruction.FILE}: where its photos' cameras are isn't known"
    names = placed(mesh)
    if not names:
        return "its cameras can't be read, from cameras.json or its kept model"
    missing = sorted(set(names) - photos)
    if missing:
        return (f"{len(missing)} of the {len(names)} photos it places aren't among its project's "
                f"({', '.join(missing[:3])}{'...' if len(missing) > 3 else ''})")
    return None


def fill(mesh: Path, photos: set[str]) -> list[str]:
    """Make what an intake's mesh folder lacks of what's read of every mesh, from its kept model: cameras.json (where
    its photos' cameras are), and models.json (pipeline.write_models()'s: one model, of the photos it places, and the
    project's others left out and tied to nothing). Returns the files it made."""
    made = []
    if not (mesh / orientation.CAMERAS_FILE).is_file():
        cams = _model_cameras(mesh)
        if cams:
            (mesh / orientation.CAMERAS_FILE).write_text(json.dumps(cams))
            made.append(orientation.CAMERAS_FILE)
    if not (mesh / MODELS_FILE).is_file():
        names = placed(mesh)
        if names:
            (mesh / MODELS_FILE).write_text(json.dumps({
                "models": [{"name": "0", "photos": names}], "main": "0",
                "left": {n: {"with": None, "inliers": 0} for n in sorted(photos - set(names))}}))
            made.append(MODELS_FILE)
    return made
