"""Gyms: which gym a capture is of, and what its captures say of the gym's walls and holds.

A gym has no page to be found by, so it's known by where it is: a gym capture (one taken with the app as a gym
climb's, or to add holds) within RADIUS_M of a gym already known is of that gym, and one further from them all starts
a new one there (assign()). A phone's fix indoors is tens of metres off at worst, well inside that; a capture's is the
middle one of its photos' own (fix_of()), and an editor can move a capture put in the wrong gym (move()).

Each gym has a folder, <data>/gyms/<gym>/, with its hold library (holdlib.py: library.json, holds/) and its walls
(gymwall.py: walls.json). A training board's holds aren't in its gym's library: they're set nowhere else in a gym,
and every gym's board of a kind has the same ones, so each board has one library, shared by every gym (board_dir(),
<data>/boards/libraries/<family>/). index.json beside the folders lists the gyms: [{id, name, lat, lng, created, captures:
[{project, mesh, lat, lng, at}], seen (who may see it: seen_by()), demo (a made-up one, with no captures: demogym.py)}].

run() looks a capture's mesh over once it's made: its wall's panels, the holds on them, each hold's colour from its
photos, and which library hold each is, adding those that are new. A bump isn't a hold if it's on a floor and its phone
didn't mark it, or if it has no sides (holdlib.Hold.flat: a swell of the wall), unless it's marked or on a board. What
it found is kept with the mesh, as RECORD:

    v, gym, mesh, project, made, metres_per_unit
    panels     [gymwall's panel, in the mesh's frame scaled to metres]
    holds      [{id, panel, at: [u, v] (metres, on its panel), p (the mesh's coordinates), r_m, h_m, seen, colour: {lab,
               rgb, name}, lib (the library hold it is), new (it's a new one), full (the library knows that hold all
               round), turn_deg, shift, score (how its library model lies on it: holdlib.align()), matrix (the library
               model's coordinates to the mesh's, 16 numbers, column by column), filled (the library's model knows
               more of it than this capture saw), marked (the capture's own name for it, if its phone found it), phone
               (what the phone made of it, held against the bump: told()), board (for one on a board, in a capture
               said to be of one: {family, lib, new, full, filled, turn_deg, shift, score, matrix, holes}, of its
               board's library (shared by every gym), and lib null: a board's holds are used nowhere else in a gym, so
               they're kept out of its library)}]
    unmodelled [{id, p}]: holds the phone marked where the mesh has no bump
    ties       {mesh: {scale, rot, shift}}: other meshes of the gym this one is tied to (theirs to its coordinates)
    lent       [panel]: panels only other captures of its wall saw, which its holds were cut from too (a hold's `panel`
               may be one of these); wall_from_others: how many of its own panels they knew more bare wall of
    notes      what was left out, and why
"""
from __future__ import annotations

import json
import math
import secrets
import threading
import time
from pathlib import Path

import gymwall
import holdlib
import tnuts as tnuts_mod

VERSION = 4             # 2: a close-up's wall is a panel (gymwall.least_area()), and a hold's `phone`; 3: T-nuts and holds' holes (tnuts.py); 4: the wall without its holds (WALL_GLB)
INDEX = "index.json"
RECORD = "gymholds.json"
WALL_GLB = "gymwall.glb"   # beside a mesh: the mesh as looked over with its holds' faces left out, for the viewer to put the
WALL_FACES = 400_000       # library's models in their places on (simplified to about this many faces), plain grey
BOARD_STRAY = 0.5       # of the holds on a board's face, at most this share may be at none of its grid's sites, for its sites to be
                        # found (boardholds.identify_grid()): the TB1 capture of close-ups added to another had 48% between them
LOOK_FACES = 1_500_000  # a mesh with more faces is looked over on a simplified copy of about this many, its holds' pieces
                        # then cut from all of them (holdlib.refine()): one of 8M faces took 3.5 GB whole (Dec 7), on a server of 4; as 1.5M, 1.0 GB
LEAN_BYTES = 120        # what read_mesh(lean=True) holds at most, a face (8M faces: about 0.9 GB with the GLB read whole)
RADIUS_M = 402.0        # a quarter of a mile: gym captures this near a gym are of it (the admin page's gyms.radius_m)
SEEN_LEAST = 0.35       # a hold with less of it seen than this is looked for in the library, but isn't added to it (nor, in a capture taken
                        # to add holds, one its phone didn't mark that isn't known all round: holdlib.FULL)
MARK_M = 0.08           # a hold the phone marked is the bump within this of it (or within the bump's own reach)
LOCATE_PHOTOS = 10      # photos of a capture placed against another's mesh, at most, to tie the two
LOCATE_LEAST = 4        # and how many have to be placed
FIX_WORST_M = 50.0      # a photo's own fix that says it's good to this counts towards where its capture was taken,
FIX_LEAST = 3           # which this many of them say, before the record's own `place` is asked
SEEN = ("owner", "editors", "all")      # who may see a gym and its captures: the site's owner alone, editors too, or anyone
REFIX_M = 100.0         # a capture put in a gym by a fix this far from what its record now says is put again
BOARD_DEG = 5.0         # a panel within this of a board's main panel's angle,
BOARD_OFF_M = 0.06      # and this near its plane, is more of the board (a board found as two panels)
KICK_M = 0.35           # a wall panel whose top is within this of the board's bottom, below its width, is its kickboard
KICK_SEEN = 2           # a shape on a board's kickboard, which has no grid, is an entry of its library if seen this many times
KICK_STEP = 0.25        # (the two held together in steps this wide along the board: its bottom isn't one height all along)
BOARD_SAMPLE = 40       # a capture not said to be a board is one of its gym's boards if, of this many of its holds on what
BOARD_MATCH = 12        # would be the board (the best seen), this many are in that board's library,
BOARD_SHARE = 0.3       # and this share of them (a board's holds are set nowhere else in its gym). The TB1 wall capture: 16 of 40 in
                        # the board library its other capture made (that saw part of it); another gym's wall: 1 of 10

_lock = threading.RLock()


def metres(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """How far apart two places are, over the ground."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(a)))


def load(root: Path) -> list[dict]:
    """The gyms (index.json under root, the data folder's gyms/)."""
    try:
        rec = json.loads((Path(root) / INDEX).read_text())
        return rec["gyms"] if isinstance(rec.get("gyms"), list) else []
    except (OSError, ValueError, KeyError, AttributeError):
        return []


def _save(root: Path, all_gyms: list[dict]) -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / (INDEX + ".tmp")
    tmp.write_text(json.dumps({"v": VERSION, "gyms": all_gyms}))
    tmp.replace(root / INDEX)


def folder(root: Path, gid: str) -> Path:
    return Path(root) / gid


def get(root: Path, gid: str) -> dict | None:
    return next((g for g in load(root) if g["id"] == gid), None)


def of_project(root: Path, project: str) -> dict | None:
    """The gym a capture (its project) is of, if it's been put in one."""
    return next((g for g in load(root) if any(c["project"] == project for c in g.get("captures") or [])), None)


def of_mesh(root: Path, mesh: str) -> dict | None:
    return next((g for g in load(root) if any(c.get("mesh") == mesh for c in g.get("captures") or [])), None)


def near(root: Path, lat: float, lng: float, radius_m: float = RADIUS_M) -> dict | None:
    """The gym nearest a place, if one is within radius_m: with `m`, how far."""
    best = None
    for g in load(root):
        d = metres(lat, lng, g["lat"], g["lng"])
        if d <= radius_m and (best is None or d < best["m"]):
            best = {**g, "m": round(d, 1)}
    return best


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2


def assign(root: Path, project: str, lat: float | None, lng: float | None, radius_m: float = RADIUS_M, name: str | None = None,
           like: str | None = None, now: float | None = None) -> dict | None:
    """Put a gym capture in its gym: the one it's in already; else the nearest within radius_m of where it was taken;
    else a new one there. A gym is where the middle one of its captures was taken, so one poor fix doesn't move it.

    Args:
        project: the capture's project.
        lat, lng: where it was taken; None if nothing says.
        like: a project that's of the same wall (the capture adds to its mesh): its gym is this one's, wherever the
            fixes say.
        name: what to call a gym made now, if anything said ("Gym 3fa9c1d2", after its id, otherwise: not after where
            it is, as a wall at someone's home is a gym too, and a gym's name is shown to everyone).

    Returns:
        The gym, or None where nothing says where the capture was taken and it adds to nothing.
    """
    with _lock:
        all_gyms = load(root)
        mine = next((g for g in all_gyms if any(c["project"] == project for c in g["captures"])), None)
        if mine is not None:
            return mine
        mine = next((g for g in all_gyms if like and any(c["project"] == like for c in g["captures"])), None)
        if mine is None and lat is not None and lng is not None:
            close = [(metres(lat, lng, g["lat"], g["lng"]), g) for g in all_gyms]
            close = [c for c in close if c[0] <= radius_m]
            mine = min(close, key=lambda c: c[0])[1] if close else None
            if mine is None:
                given = " ".join(str(name or "").split())[:80]
                gid = secrets.token_hex(4)
                mine = {"id": gid, "name": given or f"Gym {gid}", "named": bool(given),
                        "lat": round(lat, 6), "lng": round(lng, 6), "created": now or time.time(), "captures": []}
                all_gyms.append(mine)
        if mine is None:
            return None
        mine["captures"].append({"project": project, "mesh": None, "lat": lat, "lng": lng, "at": now or time.time()})
        _place(mine)
        _save(root, all_gyms)
        return mine


def _place(gym: dict) -> None:
    """Put a gym where the middle one of its captures was taken (where it was, if none of them says)."""
    fixes = [(c["lat"], c["lng"]) for c in gym["captures"] if c.get("lat") is not None and c.get("lng") is not None]
    if fixes:
        gym["lat"], gym["lng"] = round(_median([f[0] for f in fixes]), 6), round(_median([f[1] for f in fixes]), 6)


def note_mesh(root: Path, project: str, mesh: str | None) -> None:
    """Keep which mesh a capture's project has now (None: none)."""
    with _lock:
        all_gyms = load(root)
        for g in all_gyms:
            for c in g["captures"]:
                if c["project"] == project and c.get("mesh") != mesh:
                    c["mesh"] = mesh
                    _save(root, all_gyms)
                    return


def rename(root: Path, gid: str, name: str) -> dict | None:
    with _lock:
        all_gyms = load(root)
        g = next((g for g in all_gyms if g["id"] == gid), None)
        name = " ".join(str(name).split())[:80]
        if g is None or not name:
            return None
        g["name"], g["named"] = name, True
        _save(root, all_gyms)
        return g


def seen_by(gym: dict) -> str:
    """Who may see a gym and its captures (SEEN): "editors" unless the site's owner said otherwise."""
    return gym.get("seen") if gym.get("seen") in SEEN else "editors"


def set_seen(root: Path, gid: str, seen: str) -> dict | None:
    """Keep who may see a gym (seen_by()). Returns it, or None for no such gym or choice."""
    with _lock:
        all_gyms = load(root)
        g = next((g for g in all_gyms if g["id"] == gid), None)
        if g is None or seen not in SEEN:
            return None
        g["seen"] = seen
        _save(root, all_gyms)
        return g


def set_asked(root: Path, gid: str, public: bool, by: str | None = None, now: float | None = None) -> dict | None:
    """Keep what a gym's first uploader said when asked whether it's a public one: everyone's ("all") if so, else its
    uploaders' and editors' ("editors"); and that it was asked, so nobody is again for a capture taken there. Returns it."""
    with _lock:
        all_gyms = load(root)
        g = next((g for g in all_gyms if g["id"] == gid), None)
        if g is None:
            return None
        g["seen"] = "all" if public else "editors"
        g["asked"] = {"public": bool(public), "by": by, "at": now or time.time()}
        _save(root, all_gyms)
        return g


def set_osm(root: Path, gid: str, found: dict | None, now: float | None = None) -> dict | None:
    """Keep what OpenStreetMap calls a gym (gymnames.lookup()'s answer, or None for nothing found): its name too, unless
    someone named it by hand; and when it was asked, either way. Returns it."""
    with _lock:
        all_gyms = load(root)
        g = next((g for g in all_gyms if g["id"] == gid), None)
        if g is None:
            return None
        g["osm_asked"] = now or time.time()
        if found:
            g["osm"] = {k: found.get(k) for k in ("name", "osm", "m")}
            if not g.get("named"):
                g["name"] = found["name"]
        _save(root, all_gyms)
        return g


def has_name(gym: dict) -> bool:
    """Whether a gym has a name of its own: one given by hand, or OpenStreetMap's; not "Gym <its id>"."""
    return bool(gym.get("named") or (gym.get("osm") and gym.get("name") == gym["osm"].get("name")))


def drop(root: Path, project: str) -> None:
    """Take a capture out of its gym (its project is gone). A gym left with none stays, with its library."""
    with _lock:
        all_gyms = load(root)
        for g in all_gyms:
            kept = [c for c in g["captures"] if c["project"] != project]
            if len(kept) != len(g["captures"]):
                g["captures"] = kept
                _place(g)
                _save(root, all_gyms)
                return


def fix_of(rec: dict) -> tuple[float, float, str] | None:
    """Where a capture's record says it was taken.

    The middle one of its photos' own fixes (those good to FIX_WORST_M); failing FIX_LEAST of those, its `place`. Not
    `place` first: that's the app's average of the fixes since it was opened, and until the apps of record v 10 it
    didn't notice the phone moving on. The first real gym captures' places were 0.9 to 1.2 km from where their photos'
    fixes put them (which agreed to 20 m), each "good to a metre": the average of the way there.

    Returns:
        (lat, lng, "photos" or "place"), or None if neither says.
    """
    def ok(lat, lng) -> bool:
        return all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lat, lng)) and abs(lat) <= 90 and abs(lng) <= 180 \
            and not (abs(lat) < 1e-6 and abs(lng) < 1e-6)
    fixes = []
    for s in (rec.get("shots") or []) if isinstance(rec, dict) else []:
        g = ((s.get("blob") or {}).get("gps") or {}) if isinstance(s, dict) else {}
        acc = g.get("acc")
        if ok(g.get("lat"), g.get("lng")) and (not isinstance(acc, (int, float)) or 0 <= acc <= FIX_WORST_M):
            fixes.append((float(g["lat"]), float(g["lng"])))
    if len(fixes) >= FIX_LEAST:
        return _median([f[0] for f in fixes]), _median([f[1] for f in fixes]), "photos"
    place = rec.get("place") if isinstance(rec, dict) and isinstance(rec.get("place"), dict) else {}
    return (float(place["lat"]), float(place["lng"]), "place") if ok(place.get("lat"), place.get("lng")) else None


def refix(root: Path, project: str, lat: float, lng: float, radius_m: float = RADIUS_M, now: float | None = None) -> tuple[dict, dict] | None:
    """Put right where a capture was taken, and with it which gym it's of.

    It stays in its gym if that's still within radius_m of where its other captures put it. Otherwise it joins the
    nearest other gym within radius_m; failing one, it stays if it's its gym's only capture (the gym moves with it),
    and starts a new gym if not. A gym nobody named that's left with no capture goes from the list (its folder stays).

    Returns:
        (the gym it was in, the gym it's in now) if those differ, else None.
    """
    with _lock:
        all_gyms = load(root)
        old = next((g for g in all_gyms if any(c["project"] == project for c in g["captures"])), None)
        if old is None:
            return None
        mine = next(c for c in old["captures"] if c["project"] == project)
        mine["lat"], mine["lng"] = lat, lng
        rest = {**old, "captures": [c for c in old["captures"] if c is not mine]}
        _place(rest)
        stays = bool(rest["captures"]) and metres(lat, lng, rest["lat"], rest["lng"]) <= radius_m
        close = [] if stays else [c for c in ((metres(lat, lng, g["lat"], g["lng"]), g) for g in all_gyms if g is not old) if c[0] <= radius_m]
        if stays or (not close and not rest["captures"]):
            _place(old)
            _save(root, all_gyms)
            return None
        if close:
            new = min(close, key=lambda c: c[0])[1]
        else:
            gid = secrets.token_hex(4)
            new = {"id": gid, "name": f"Gym {gid}", "named": False, "lat": round(lat, 6), "lng": round(lng, 6), "created": now or time.time(), "captures": []}
            all_gyms.append(new)
        old["captures"] = rest["captures"]
        new["captures"].append(mine)
        _place(old)
        _place(new)
        _save(root, [g for g in all_gyms if g["captures"] or g.get("named")])
        return old, new


def move(root: Path, project: str, to: str | None = None, now: float | None = None) -> tuple[dict, dict] | None:
    """Put a capture in another gym, or in a new one of its own.

    For where the fixes put it in the wrong one: two walls within the radius of each other are one gym to assign(), and
    nothing here can tell them apart. Both gyms are then where the middle one of their captures was taken, so the next
    capture goes by where they've settled; a gym left with no capture stays, with its library (as drop() leaves it).

    Args:
        to: the gym to put it in; None for a new one where it was taken (where its old gym is, if nothing says).

    Returns:
        (the gym it was in, the gym it's in now), or None if it's in no gym, `to` isn't one, or it's there already.
    """
    with _lock:
        all_gyms = load(root)
        old = next((g for g in all_gyms if any(c["project"] == project for c in g["captures"])), None)
        new = next((g for g in all_gyms if g["id"] == to), None) if to else None
        if old is None or (to and (new is None or new is old)):
            return None
        mine = next(c for c in old["captures"] if c["project"] == project)
        if new is None:
            gid = secrets.token_hex(4)
            at = (mine["lat"], mine["lng"]) if mine.get("lat") is not None and mine.get("lng") is not None else (old["lat"], old["lng"])
            new = {"id": gid, "name": f"Gym {gid}", "named": False, "lat": round(at[0], 6), "lng": round(at[1], 6), "created": now or time.time(), "captures": []}
            all_gyms.append(new)
        old["captures"] = [c for c in old["captures"] if c is not mine]
        new["captures"].append(mine)
        _place(old)
        _place(new)
        _save(root, all_gyms)
        return old, new


# ---- a capture's mesh ---------------------------------------------------------------------------------------------------

def record(mesh_dir: Path) -> dict | None:
    """What run() kept of a mesh, or None if it hasn't been looked over."""
    try:
        rec = json.loads((Path(mesh_dir) / RECORD).read_text())
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def current(mesh_dir: Path) -> bool:
    """Whether a mesh has been looked over by this version of the code: one kept before holdlib.once() with a hold cut
    twice isn't (holdlib.doubles()), as the others would come out the same."""
    rec = record(mesh_dir)
    return bool(rec) and rec.get("v") == VERSION and rec.get("holdlib") == holdlib.VERSION and (bool(rec.get("once")) or not holdlib.doubles(rec))


def read_mesh(mesh_dir: Path, lean: bool = False):
    """A mesh's vertices (its own units) and the faces its cleanup kept.

    Args:
        lean: only to be read, not looked over whole: checked against the memory free for that (LEAN_BYTES), not for
            what finding its pieces takes (meshclean.check_room()).

    Raises:
        MemoryError: too big to read here.
    """
    import numpy as np

    import meshclean
    import scale
    path = meshclean.mesh_file(Path(mesh_dir))
    if path is None:
        raise ValueError("it has no mesh file")
    if lean:
        faces = meshclean.faces_in(path)
        if why := meshclean.room(path.stat().st_size + faces * LEAN_BYTES, faces):
            raise MemoryError(f"{path.name} is too big to read here: {why}")
    j, bufs = meshclean._read_glb(path, check=not lean)
    P, I, _ = meshclean._geometry(j, bufs)
    del j, bufs
    kept = scale.kept_faces(Path(mesh_dir), len(I))
    return np.asarray(P, float), np.asarray(I if kept is None else I[kept], np.int64)


def mesh_faces(mesh_dir: Path) -> int:
    """How many faces a mesh's file has (cleanup's left out or not)."""
    import meshclean
    path = meshclean.mesh_file(Path(mesh_dir))
    return meshclean.faces_in(path) if path else 0


def simplify(V, F, want: int, where: Path | None = None):
    """(V, F) simplified to about `want` faces (glbpack.mjs --simplify), its unused vertices left out; as it is where
    it has no more, or there's nothing here to simplify it with."""
    import subprocess
    import tempfile

    import numpy as np

    import glbpack
    run_it = glbpack.runtime()
    if len(F) <= want or run_it is None:
        return V, F
    with tempfile.TemporaryDirectory(prefix="wall-", dir=where) as tmp:
        t = Path(tmp)
        np.asarray(V, np.float32).tofile(t / "V.f32")
        np.asarray(F, np.uint32).tofile(t / "F.u32")
        r = subprocess.run([*run_it, "--simplify", str(t / "V.f32"), str(t / "F.u32"), str(t / "S.u32"), str(int(want)), "0.01"],
                           capture_output=True, text=True, timeout=3600)
        if r.returncode:
            return V, F
        S = np.fromfile(t / "S.u32", np.uint32).reshape(-1, 3).astype(np.int64)
        P = np.fromfile(t / "V.f32", np.float32).reshape(-1, 3)
    used, F2 = np.unique(S, return_inverse=True)
    return P[used], F2.reshape(-1, 3)


def wall_of(V, F, holds: list, mesh_dir: Path | None = None):
    """The mesh (V, F, its own units) without its holds' faces (each hold's `faces`, into F), simplified (WALL_FACES):
    (V, F) as float32 and int32, or None with nothing left."""
    import numpy as np
    out = np.ones(len(F), bool)
    for h in holds:
        if h.faces is not None and len(h.faces):
            out[np.asarray(h.faces)] = False
    if not out.any():
        return None
    used, inv = np.unique(np.asarray(F)[out].ravel(), return_inverse=True)
    Vw, Fw = simplify(np.asarray(V)[used], inv.reshape(-1, 3), WALL_FACES, mesh_dir)
    return np.asarray(Vw, np.float32), np.asarray(Fw, np.int32)


def simplified(mesh_dir: Path, want: int, log=None):
    """A copy of a mesh (read_mesh()'s) simplified to about `want` faces (glbpack.mjs --simplify, meshoptimizer), its
    unused vertices left out: (V, F). Its holds are where the mesh's are, a fraction of a millimetre off."""
    import subprocess
    import tempfile

    import numpy as np

    import glbpack
    run_it = glbpack.runtime()
    if run_it is None:
        raise RuntimeError(glbpack.LACKED)
    with tempfile.TemporaryDirectory(prefix="look-", dir=mesh_dir) as tmp:
        t = Path(tmp)
        V, F = read_mesh(mesh_dir, lean=True)
        had = len(F)
        V.astype(np.float32).tofile(t / "V.f32")
        F.astype(np.uint32).tofile(t / "F.u32")
        del V, F        # held apart from the simplifier's own, which takes about 150 bytes a face
        r = subprocess.run([*run_it, "--simplify", str(t / "V.f32"), str(t / "F.u32"), str(t / "S.u32"), str(int(want)), "0.01"],
                           capture_output=True, text=True, timeout=3600)
        if r.returncode:
            raise RuntimeError(f"simplifying it failed: {(r.stderr or r.stdout).strip()[-300:]}")
        S = np.fromfile(t / "S.u32", np.uint32).reshape(-1, 3).astype(np.int64)
        P = np.fromfile(t / "V.f32", np.float32).reshape(-1, 3)
    used, F2 = np.unique(S, return_inverse=True)
    if log:
        log(f"gym: its {had:,} faces too many to look over whole here: looked over as {len(S):,}, its holds' models then cut from all of them")
    return P[used].astype(float), F2.reshape(-1, 3)


def tie_by_photos(pack_file: Path, photos: Path, cams: list[dict], most: int = LOCATE_PHOTOS) -> dict | None:
    """How another mesh's coordinates sit in this one's, by placing some of this one's photos against the other's locate
    pack (locate.py: as the apps line a mesh up) and seeing where this one has them. Two captures of one stretch of wall
    share the wall, whatever holds are on it. None if fewer than LOCATE_LEAST can be placed, or they disagree.

    Args:
        pack_file: the other mesh's pack (.bin). photos: this one's photos' folder. cams: its cameras.json.
    """
    import cv2

    import locate
    pack = locate.load_pack(pack_file)
    usable = [c for c in cams if (Path(photos) / c["name"]).is_file()]
    step = max(1, len(usable) // most)
    placed = []
    for cam in usable[::step][:most]:
        grey = cv2.imread(str(Path(photos) / cam["name"]), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
        lens = holdlib.cameras([cam])
        if grey is None or not lens or lens[0]["fx"] <= 0:
            continue
        k = max(1.0, max(grey.shape) / 1600)     # as big as the apps' frames, about
        if k > 1.2:
            grey = cv2.resize(grey, (round(grey.shape[1] / k), round(grey.shape[0] / k)), interpolation=cv2.INTER_AREA)
        else:
            k = 1.0
        got = locate.place(pack, grey, {"fx": lens[0]["fx"] / k, "fy": lens[0]["fy"] / k, "cx": lens[0]["cx"] / k, "cy": lens[0]["cy"] / k})
        if got:
            placed.append({"name": cam["name"], "R": got["R"], "t": got["t"]})
    return gymwall.tie_by_located(placed, cams) if len(placed) >= LOCATE_LEAST else None


def prior_panels(records: list[dict], ties: dict[str, dict] | None, metres_per_unit: float) -> list[gymwall.Panel]:
    """What other captures know of a capture's wall: the panels of the section of the first mesh it's tied to, in its
    own frame (metres), from the walls those captures make by themselves.

    Args:
        records: what run() kept of the gym's other meshes (not this one's own).
        ties: {mesh: the similarity taking that mesh's units to this one's}.
        metres_per_unit: this mesh's size.
    """
    if not ties:
        return []
    for sec in walls_of(records)["sections"]:
        for m in sec["meshes"]:
            t = ties.get(m["mesh"])
            if t is not None:       # the section's metres -> that mesh's units -> this one's units -> its metres
                here = gymwall.compose(gymwall.similarity(metres_per_unit), gymwall.compose(t, gymwall.inverse({"scale": m["scale"], "rot": m["rot"], "shift": m["shift"]})))
                return [gymwall.moved(gymwall.Panel.of(p), here) for p in sec["panels"]]
    return []


OFF_SHARE = 0.1     # a mesh with more of its photos than this not where the phone's tracking has them isn't taken from


def untracked(check: dict | None) -> bool:
    """Whether a mesh's tracking check (check.json's "phone") has too many of its photos elsewhere for its walls and
    holds to be believed. A few of many can be the tracking's own jump (3 of 65 in one capture)."""
    phone = (check or {}).get("phone") or {}
    return len(phone.get("off") or {}) > OFF_SHARE * (phone.get("photos") or 0)


def board_dir(root: Path, family: str) -> Path:
    """Where a training board's library of holds is, under the boards' libraries' folder (shared by every gym: a
    board's holds are the same in each)."""
    return Path(root) / family


def board_libraries(root: Path | None) -> list[Path]:
    """The boards' libraries' folders, those there are."""
    return sorted(x for x in Path(root).iterdir() if x.is_dir()) if root and Path(root).is_dir() else []


def board_sites(board: dict | None, panels: list, holds: list, metres_per_unit: float, log=None) -> dict[str, str] | None:
    """Which of a capture's holds on a board is at which site of its grid (boardholds.identify_grid(), on where each was
    cut, before any is matched to the library), the TB1's sites between its grid's among them (boards.grid_between():
    "F.5 7.5"): {hold id: site ("F7"), or None for one on the board's face at no site (bumps between its sites, holds
    round it)}, a site one hold's at most; holds on its kickboard, which has no grid,
    aren't in it, but for those beyond the board's own columns (a kickboard runs on under the walls beside a board):
    None; every hold at none where there are BOARD_SAMPLE or more and they couldn't be put on it. None where the
    board has no grid, or too few holds are on it to tell: then nothing is said of sites."""
    import boards as boards_mod
    sites = boards_mod.grid(board.get("variant") or "") if board else None
    if not sites or not holds:
        return None
    vid = board["variant"]
    got = _grid_fit(vid, sites, panels, holds, metres_per_unit)
    if not got.get("ok"):
        if len(holds) < BOARD_SAMPLE:      # too few to fit a grid to: nothing's said of them
            return None
        if log:
            log(f"gym: its holds weren't put on the board's grid ({got.get('why')}): none of them is new to its library")
        return {h.id: None for h in holds}
    main, flat = board_face(panels, holds)
    # sites named from the top holds, not its kickboard, may be a row or more off another capture's: only which holds
    # are at a site is taken from them ("?"), not which entry is tried first
    named = got.get("rows_by") == "kickboard" or not boards_mod.has_kickboard(vid)
    sited = {x["hold"]: x["id"] if named else "?" for x in got["holds"]}
    # a hold on the board's face that's at no site is None; one off it (its kickboard's: no grid there) isn't said of
    out = {h.id: sited.get(h.id) for h in holds if h.panel in flat}
    across = {h.id: float(h.p @ panels[main].u) for h in holds}
    span = [across[i] for i in sited if i in across]
    if span:
        lo, hi = min(span) - boards_mod.grid_pitch(vid) / 1000, max(span) + boards_mod.grid_pitch(vid) / 1000
        out.update({h.id: None for h in holds if h.panel not in flat and not lo <= across[h.id] <= hi})
    if log:
        log(f"gym: {len(sited)} of its {len(out)} holds on the board's face are at sites of its grid ({got.get('rms_mm')} mm off it): "
            "only those may be new to the board's library")
    return out


def _grid_fit(vid: str, sites: list[dict], panels: list, holds: list, metres_per_unit: float) -> dict:
    """A board's grid fitted to a capture's holds on it (boardholds.identify_grid()'s answer)."""
    import boardholds
    import boards as boards_mod
    rec = {"metres_per_unit": metres_per_unit, "panels": [p.record() for p in panels],
           "holds": [{"id": h.id, "panel": panels[h.panel].id, "kind": h.kind,
                      "matrix": holdlib.matrix(panels[h.panel], h.spot or h.at, None, metres_per_unit, h.lift)} for h in holds]}
    return boardholds.identify_grid(rec, sites, max(x["col"] for x in sites) + 1, max(x["row"] for x in sites), boards_mod.grid_pitch(vid),
                                    kick=boards_mod.has_kickboard(vid), stray=BOARD_STRAY, between=boards_mod.grid_between(vid))


def board_seeds(board: dict | None, panels: list, holds: list, metres_per_unit: float) -> dict[int, "object"] | None:
    """Where a board's grid has a hold each, on each panel of its face: {panel index: [n, 2] (u, v) on it}, every site
    of the grid as fitted to the holds cut so far (on its panels: board_panels()) and its sites between them
    (boards.grid_between()), for the bumps that are two holds or more to be parted by (holdlib.cut()'s seeds). A grid a row off (its rows named from the top holds, not its kickboard) has the same sites but for a row. None with no grid, or one that couldn't be fitted, or where no bump
    of the face has two sites on it.
    """
    import numpy as np
    import boards as boards_mod
    sites = boards_mod.grid(board.get("variant") or "") if board else None
    on = board_panels(panels, holds) if sites and holds else set()
    mine = [h for h in holds if h.panel in on]
    if not mine:
        return None
    got = _grid_fit(board["variant"], sites, panels, mine, metres_per_unit)
    if not got.get("ok") or not got.get("to_board"):
        return None
    back = np.linalg.inv(np.array(got["to_board"], float).reshape(4, 4))
    spots = sites + boards_mod.grid_between(board["variant"])
    xy = np.array([[x["x"], x["y"]] for x in spots], float)
    if got.get("bend"):     # where the fit, bent to a mesh that bows, has each site: where a hold there would be put, less what it'd be moved
        import boardholds
        bend, pitch = np.array(got["bend"], float), boards_mod.grid_pitch(board["variant"])
        at = xy - boardholds.local(xy, bend[:, :2], bend[:, 2:], pitch)
        xy = xy - boardholds.local(at, bend[:, :2], bend[:, 2:], pitch)
    P = (np.c_[xy / 1000.0, np.zeros(len(xy)), np.ones(len(xy))] @ back.T)[:, :3]
    _, flat = board_face(panels, mine)
    seeds = {k: np.stack(panels[k].coords(P)[:2], axis=1) for k in flat}
    r = int(round(holdlib.SEED_M / holdlib.CELL))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = yy * yy + xx * xx <= r * r

    def sites_on(h) -> int:
        H, half = np.pad(np.asarray(h.H), r), h.H.shape[0] // 2
        j, i = (np.round((seeds[h.panel] - np.asarray(h.at[:2])) / holdlib.CELL).astype(np.int64) + half).T
        return sum(1 for a, b in zip(i.tolist(), j.tolist()) if 0 <= a < h.H.shape[0] and 0 <= b < h.H.shape[1]
                   and (H[a:a + 2 * r + 1, b:b + 2 * r + 1][disc] >= holdlib.PEAK_MIN).any())

    return seeds if any(h.panel in flat and sites_on(h) >= 2 for h in mine) else None


def board_face(panels: list, holds: list) -> tuple[int, set[int]]:
    """Of the panels a board's holds are on (board_panels()), its face: (the panel most of them are on, the panels within
    BOARD_DEG of that one's angle). The rest is its kickboard."""
    main = max({h.panel for h in holds}, key=lambda k: sum(1 for h in holds if h.panel == k))
    return main, {h.panel for h in holds if math.degrees(math.acos(min(1.0, abs(float(panels[h.panel].n @ panels[main].n))))) <= BOARD_DEG}


def board_panels(panels: list, holds: list) -> set[int]:
    """Which of a capture's panels are the board, in a capture said to be of one: the wall panel most holds are on, any
    lying in its plane (BOARD_DEG, BOARD_OFF_M), and a kickboard: a wall panel whose top is just below its bottom
    (KICK_M: the middle of how far, step by step along it), with half its own width under the board, or under half
    the board's (a kicker runs on under the walls beside a board). The rest (the gym's walls round it, the floor) are
    the gym's."""
    import numpy as np
    walls = [i for i, p in enumerate(panels) if p.kind == "wall"]
    counts = {i: sum(1 for h in holds if h.panel == i) for i in walls}
    if not walls or not max(counts.values()):
        return set()
    main = panels[max(walls, key=lambda i: counts[i])]
    out = {i for i in walls if math.degrees(math.acos(min(1.0, abs(float(panels[i].n @ main.n))))) <= BOARD_DEG
           and abs(float(main.n @ (panels[i].o - main.o))) <= BOARD_OFF_M}

    def cells(p):
        ii, jj = np.nonzero(p.mask)
        return p.o + (p.u0 + (jj[:, None] + 0.5) * gymwall.CELL) * p.u + (p.v0 + (ii[:, None] + 0.5) * gymwall.CELL) * p.v

    on = np.concatenate([cells(panels[i]) for i in out]) if out else np.zeros((0, 3))
    if not len(on):
        return out
    up, across = main.up, main.u

    def edge(c, most: bool) -> dict[int, float]:
        """Cells' lowest (or highest) by step along the board."""
        got: dict[int, float] = {}
        for k, y in zip(np.floor(c @ across / KICK_STEP).astype(int).tolist(), (c @ up).tolist()):
            got[k] = max(got.get(k, y), y) if most else min(got.get(k, y), y)
        return got

    bottom = edge(on, False)
    for i in walls:
        if i in out:
            continue
        c = cells(panels[i])
        if not len(c):
            continue
        top = edge(c, True)
        under = [abs(top[k] - bottom[k]) for k in top if k in bottom]
        if under and len(under) >= 0.5 * min(len(top), len(bottom)) and float(np.median(under)) <= KICK_M:
            out.add(i)
    return out


def run(mesh_dir: Path, gym_dir: Path, gym: str, mesh: str, project: str | None, metres_per_unit: float, cams: list[dict],
        photos: Path | None = None, marked: list[dict] | None = None, floors: bool = False, ties: dict[str, dict] | None = None,
        log=None, now: float | None = None, replaces: list[str] | None = None, prior: list[gymwall.Panel] | None = None, untrusted: str | None = None,
        may_merge=None, board: dict | None = None, boards: list[dict] | None = None, boards_dir: Path | None = None,
        spoken_for: str | None = None, details: list[dict] | None = None, looked: dict | None = None) -> dict:
    """Look a gym capture's mesh over: its panels, its holds, and which library holds they are. The library takes those
    that are new to it (seen well enough: SEEN_LEAST; in a capture taken to add holds, one its phone didn't mark only
    if it's known all round), and what the mesh gave it before is left out first, so a mesh looked over again changes
    nothing: its holds are the entries they were.

    Args:
        mesh_dir: the mesh's folder. gym_dir: its gym's. metres_per_unit: its size (the phone's tracking's).
        cams: its cameras.json. photos: its photos' folder, for the holds' colours.
        marked: the holds its phone found or had marked, [{id, p}] in the mesh's coordinates.
        floors: holds lying on a floor count (a capture taken to add holds): those its phone marked.
        ties: other meshes of the gym it's tied to (kept with what's found, for the gym's walls).
        replaces: older meshes of the same capture: what they gave the library goes, as this one's holds are theirs.
        untrusted: why the mesh isn't to be believed, if it isn't (its model check failed): then nothing of it is
            taken as wall or hold, only kept as looked over, with that as its note.
        prior: what other captures know of its wall (prior_panels()): its holds are cut with that too (bare wall they
            saw is wall here; a panel only they saw is one here), so a hold isn't missed for the wall round it being
            hidden, in this set, under others.
        may_merge: which sightings library models may be made of (holdlib.Library's); None: any.
        board: the training board it's said to be of ({id: its family, name, variant}): its holds on the board (board_panels())
            go in that board's library (board_dir() in boards_dir, shared by every gym), not the gym's. On a board
            whose holds are on a grid (boards.grid(): the TB1), only one at a site of it may be a new entry, at most
            one a site, and one at a site is the entry seen there before (board_sites()). On its kickboard, which has
            no grid, a shape is an entry once seen KICK_SEEN times, or marked. Its holds off the board (the
            walls beside it, seen in passing) may be sightings of the gym's library's entries, never new ones.
            Whatever it's said to be, what it gave any library before is left out first, so one no longer said to be
            a board gives its holds back.
        boards: with no board said, the gym's boards it may be ({id, name, ...}): it's the first whose library has most
            of its holds on what would be the board (BOARD_SAMPLE, BOARD_MATCH, BOARD_SHARE), and it's then that board's
            as if said, kept as the record's `board_found` ({id, name, matched, of}, with what else `boards` gave).
        spoken_for: another mesh made with every photo of this one (a capture added to it, or its board's photos
            together: server.gym_spoken_for()), whose holds are this one's in the libraries: none of this one's go in.
        details: holds of it meshed again at their photos' full size (holddetail.run(): a board's, server.board_detail()),
            each {p: where (the mesh's units, as its record's holds' p), V, F (metres, the mesh's frame)}: the hold
            there has its piece cut again from that (holdlib.refine()), for its library model.
        looked: its panels and holds as look() found them with these arguments elsewhere (a machine's: load_look()),
            for a mesh too big to read here; else look() finds them here.

    Returns:
        What's kept as RECORD.
    """
    import numpy as np
    say = log or (lambda s: None)
    t0 = time.time()
    if looked is None:
        looked = look(mesh_dir, metres_per_unit, cams, floors, prior, untrusted, board, details, log)
    own, panels, holds, notes = looked["own"], looked["panels"], looked["holds"], list(looked["notes"])
    lent = panels[len(own):]
    cs = holdlib.cameras(cams, metres_per_unit)
    if photos is not None and cs and holds:
        try:
            holdlib.paint(holds, panels, cs, Path(photos), log=log)
        except Exception as e:  # noqa: BLE001 - colours are a nicety
            notes.append(f"colouring its holds failed ({type(e).__name__}: {e})")
    found_nuts, holes = [], {}
    if photos is not None and cs and own:
        try:
            found_nuts, holes = tnuts_mod.find(panels, holds, cs, Path(photos), own=len(own), log=log)
        except Exception as e:  # noqa: BLE001 - the setter does without
            notes.append(f"finding T-nuts and holds' holes failed ({type(e).__name__}: {e})")
    # the capture's own holds: each the bump it's on, the nearest first
    name_of: dict[str, str] = {}
    left = [m for m in marked or [] if isinstance(m.get("p"), (list, tuple)) and len(m["p"]) == 3]
    pairs = sorted(((float(np.linalg.norm(np.asarray(m["p"], float) * metres_per_unit - (h.p + panels[h.panel].n * h.h_m / 2))), k, h.id)
                    for k, m in enumerate(left) for h in holds), key=lambda x: x[0])
    taken: set[int] = set()
    by_id = {h.id: h for h in holds}
    phone: dict[str, dict] = {}     # what the phone made of each hold it marked, held against the bump (told())
    for d, k, hid in pairs:
        if k in taken or hid in name_of or d > max(MARK_M, 1.5 * by_id[hid].r_m):
            continue
        name_of[hid] = str(left[k].get("id") or f"m{k}")
        taken.add(k)
        phone[hid] = told(left[k], d, panels[by_id[hid].panel].n)
    lib = holdlib.Library(gym_dir, may_merge)
    blibs = {d.name: holdlib.Library(d) for d in board_libraries(boards_dir)}       # an editor's word on a gym's sightings is the gym's library's
    if board and board["id"] not in blibs:
        blibs[board["id"]] = holdlib.Library(board_dir(boards_dir, board["id"]))
    for was in [mesh] + list(replaces or []):
        for x in [lib, *blibs.values()]:
            x.forget(was)
    found_board = None
    if not board and boards and holds:
        maybe = board_panels(panels, holds)
        sample = sorted((h for h in holds if h.panel in maybe and h.r_m > 0), key=lambda h: -h.seen)[:BOARD_SAMPLE]
        for b in boards:
            blib = blibs.get(b["id"])
            if not blib or not sample:
                continue
            n = sum(1 for h in sample if blib.find(h, seen_only=True))
            say(f"gym: {n} of {len(sample)} of its holds on what would be a board are in the {b.get('name') or b['id']}'s library")
            if n >= BOARD_MATCH and n >= BOARD_SHARE * len(sample):
                board = b
                found_board = {**b, "matched": n, "of": len(sample)}
                break
    on_board = board_panels(panels, holds) if board and holds else set()
    # not every bump is a hold: on a floor only what the phone marked is (a mat has folds, and things lie on it), and a
    # swell with no sides is the wall itself (holdlib.Hold.flat), unless it's marked or on a board
    floor_bumps = [h for h in holds if h.id not in name_of and panels[h.panel].kind == "floor"]
    swells = [h for h in holds if h.id not in name_of and panels[h.panel].kind != "floor" and h.panel not in on_board and h.flat]
    if floor_bumps or swells:
        gone = {h.id for h in floor_bumps + swells}
        holds = [h for h in holds if h.id not in gone]
        notes.append(f"{len(gone)} bump(s) left out as no hold: {len(swells)} with no sides (a swell of the wall itself), "
                     f"{len(floor_bumps)} on a floor that its phone didn't mark")
    site_of = board_sites(board, panels, [h for h in holds if h.panel in on_board], metres_per_unit, say) if on_board else None
    import boards as boards_mod
    rows = []
    for h in sorted(holds, key=lambda h: -h.seen):      # the best seen first: of two of one shape, it's the model
        pan = panels[h.panel]
        row = {"id": h.id, "panel": pan.id, "at": [round(h.at[0], 4), round(h.at[1], 4)],
               "p": [round(float(x), 5) for x in (h.p + pan.n * h.h_m / 2) / metres_per_unit], "r_m": round(h.r_m, 4), "h_m": round(h.h_m, 4),
               "seen": round(h.seen, 3), "open": round(h.open, 3), "kind": h.kind, "marked": name_of.get(h.id), **({"phone": phone[h.id]} if h.id in phone else {}),
               "colour": {"lab": h.lab, "rgb": holdlib.lab_to_hex(h.lab), "name": holdlib.colour_name(h.lab)} if h.lab else None}
        into = blibs[board["id"]] if h.panel in on_board else lib
        # a capture taken to add holds frames those its phone marked: a bump beside them is cut off by the capture's
        # edge as often as not, and is an entry of its own only if it's known all round
        whole = not floors or h.id in name_of or h.panel in on_board or h.seen >= holdlib.FULL
        site = site_of.get(h.id) if site_of is not None and h.panel in on_board else None
        off_site = site_of is not None and h.panel in on_board and h.id in site_of and site is None
        site = None if site == "?" else site
        # a capture of a board is for its board: what's on the walls beside it, seen in passing, may be a sighting of
        # an entry of the gym's but never a new one
        aside = bool(board) and h.panel not in on_board
        took = None if spoken_for else into.take(h, mesh, project, now, add=h.seen >= SEEN_LEAST and whole and not off_site and not aside, site=site,
                                                 mirror=boards_mod.mirror_site(board.get("variant") or "", site) if site and board else None,
                                                 mirrors=bool(board) and h.panel in on_board and boards_mod.mirrored_board(board.get("variant") or ""))
        got: dict = {"lib": None, "new": False, "full": False, "filled": False}
        if took:
            entry = next(e for e in into.holds if e["id"] == took["lib"])
            pose = took["pose"]
            got = {"lib": took["lib"], "new": took["new"], "full": bool(entry.get("full")), "filled": took["filled"],
                   "turn_deg": pose["turn_deg"] if pose else 0.0, "shift": pose["shift"] if pose else [0.0, 0.0], "score": pose["score"] if pose else None,
                   **({"mirrored": True} if pose and pose.get("mirrored") else {}),
                   "matrix": holdlib.matrix(pan, h.at, pose, metres_per_unit, h.lift)}
            if holes.get(h.id):     # in the library model's own coordinates, for the setter to bolt it on by
                got["holes"] = tnuts_mod.in_model(holes[h.id], h, pan, got["matrix"], metres_per_unit)
        if h.panel in on_board:
            row.update(lib=None, new=False, full=False, filled=False, board={"family": board["id"], **got, **({"site": site} if site else {})})
        else:
            row.update(got)
        rows.append(row)
    alone = 0
    if board and on_board:
        # a kickboard has no grid to say which of its bumps are holds, and a low one of the mesh's own making is as much a
        # foot as a foot is: a shape there is an entry once it's seen KICK_SEEN times (there, on the face, or in another
        # capture), or its phone marked it
        blib, panel_of = blibs[board["id"]], {h.id: h.panel for h in holds}
        face = board_face(panels, [h for h in holds if h.panel in on_board])[1]
        for row in rows:
            b = row.get("board")
            if not b or not b.get("lib") or panel_of[row["id"]] in face or row["id"] in name_of:
                continue
            if sum(not i.get("copy") for i in next(e for e in blib.holds if e["id"] == b["lib"])["instances"]) < KICK_SEEN:
                blib.leave(b["lib"], mesh, row["id"])
                row["board"] = {"family": board["id"], "lib": None, "new": False, "full": False, "filled": False, "once": True}
                alone += 1
    for fam, x in [(None, lib), *blibs.items()]:
        x.settle()      # the entries the mesh (or an older version of it) gave a sighting to before, and doesn't now
        for e in x.holds:       # an entry's `full` may have changed since a row was written: the last word
            for row in rows:
                at = row if fam is None else row.get("board") if (row.get("board") or {}).get("family") == fam else None
                if at and at["lib"] == e["id"]:
                    at["full"] = bool(e.get("full"))
        x.prune()
        x.save()
    rows.sort(key=lambda r: int(r["id"][1:]))
    rec = {"v": VERSION, "holdlib": holdlib.VERSION, "code": holdlib.CODE, **({"looked": {"far": True, "code": looked.get("code")}} if looked.get("far") else {}),
           "once": True, "gym": gym, "mesh": mesh, "project": project, "made": now or time.time(),
           "metres_per_unit": metres_per_unit, "floors": bool(floors), "panels": [p.record() for p in own], "holds": rows,
           # the panels only other captures of the wall saw, as lent to this one to cut its holds from (not its own: not put in the gym's walls again)
           "lent": [p.record() for p in lent], "wall_from_others": sum(1 for a, b in zip(own, panels) if int(b.mask.sum()) > int(a.mask.sum())),
           "tnuts": [{**t, "panel": own[t["panel"]].id, "p": [round(float(x), 5) for x in np.asarray(t["p"]) / metres_per_unit]} for t in found_nuts],
           "unmodelled": [{"id": str(m.get("id") or f"m{k}"), "p": [round(float(x), 5) for x in m["p"]]} for k, m in enumerate(left) if k not in taken],
           "ties": ties or {}, "notes": notes, "seconds": round(time.time() - t0, 1), **({"board_found": found_board} if found_board else {}),
           "untrusted": bool(untrusted), **({"spoken_for": spoken_for} if spoken_for else {})}
    wall_file = Path(mesh_dir) / WALL_GLB
    if looked.get("wall") is not None:
        holdlib.write_glb(wall_file, *looked["wall"], rgb="#c8c4bc", per_vertex=False)
    else:
        wall_file.unlink(missing_ok=True)
    tmp = Path(mesh_dir) / (RECORD + ".tmp")
    tmp.write_text(json.dumps(rec))
    tmp.replace(Path(mesh_dir) / RECORD)
    gyms = [r for r in rows if not r.get("board")]
    known = sum(1 for r in gyms if r["lib"] and not r["new"])
    say(f"gym: {len(own)} panel(s) of wall" + (f" ({', '.join(f'{p.overhang_deg:+.0f}°' for p in own if p.kind == 'wall')} past vertical)" if own else "")
        + (f", with {rec['wall_from_others']} of them known further from other captures and {len(lent)} only from those" if prior and (lent or rec["wall_from_others"]) else "")
        + f", {len(gyms)} hold(s) on them: {known} the library knew, {sum(1 for r in gyms if r['new'])} new to it, "
        f"{sum(1 for r in gyms if not r['lib'])} seen too little to tell; {sum(1 for r in gyms if r['filled'])} known better from the library than from this capture"
        + (f"; {len(rec['unmodelled'])} of the {len(left)} the phone marked have no bump in the mesh" if rec["unmodelled"] else ""))
    on = [r["board"] for r in rows if r.get("board")]
    if board:
        say(f"gym: {len(on)} of them on the {board.get('name') or board['id']} (its panel(s) {', '.join(own[i].id if i < len(own) else 'lent' for i in sorted(on_board)) or 'not found'}), "
            f"kept in its library (every gym's), not the gym's: {sum(1 for b in on if b['lib'] and not b['new'])} it knew, "
            f"{sum(1 for b in on if b['new'])} new to it, {sum(1 for b in on if not b['lib'])} seen too little to tell")
        if alone:
            say(f"gym: {alone} of those on its kickboard are of shapes seen only once: not kept in its library, as a kickboard has no grid to say what's a hold")
        if gyms:
            say(f"gym: the {len(gyms)} on the walls beside the board aren't new to the gym's library from a capture of a board ({known} it knew)")
    for r in rows:      # how well the phone had each hold it photographed from its sides: the capture's own check of itself
        ph = r.get("phone") or {}
        if ph.get("sides_of"):
            say(f"gym: the phone had {r['marked']} {ph['off_m'] * 100:.0f} cm from its bump ({r['id']})"
                + (f", facing {ph['front_off_deg']:.0f}° off its wall (by {'the wall round it' if ph.get('front_from') == 'wall' else 'its first close photo'})" if ph.get("front_off_deg") is not None else "")
                + f"; sides photographed: {', '.join(ph.get('sides') or []) or 'none'} of {', '.join(ph['sides_of'])}"
                + (f" ({', '.join(ph['sides_out'])} left out on the phone)" if ph.get("sides_out") else "")
                + (f"; in {ph['views']} photos" if ph.get("views") is not None else ""))
    return rec


def look(mesh_dir: Path, metres_per_unit: float, cams: list[dict], floors: bool = False, prior: list[gymwall.Panel] | None = None,
         untrusted: str | None = None, board: dict | None = None, details: list[dict] | None = None, log=None) -> dict:
    """What of run()'s look over a capture reads its mesh: its panels (prior's lent to them) and the holds cut from them,
    each its piece of every face the mesh has (and of details'). The arguments are run()'s.

    Returns:
        {own: its own panels, panels: those with prior's (own's, then those lent), holds, notes, wall: wall_of()'s}.
    """
    import numpy as np
    say = log or (lambda s: None)
    whole = mesh_faces(mesh_dir) <= LOOK_FACES
    V, F = read_mesh(mesh_dir) if whole else simplified(mesh_dir, LOOK_FACES, say)
    Vm = V * metres_per_unit
    cs = holdlib.cameras(cams, metres_per_unit)
    eyes = np.array([c["c"] for c in cs]) if cs else None
    if untrusted:       # a mesh not to be believed: nothing of it becomes wall or hold, and what an older version of it gave goes
        own, owner, panels, lent, holds, notes = [], None, [], [], [], [untrusted]
    else:
        own, owner = gymwall.panels(Vm, F, eyes=eyes)
        panels, lent = gymwall.with_prior(own, prior) if prior else (own, [])

    def cut(seeds=None) -> tuple[list, list[str]]:
        holds, notes = holdlib.cut(Vm, F, panels, owner, cs or None, floors, seeds=seeds) if panels else ([], [])
        if lent:        # a bump on a panel only other captures saw, that's one of its own panels' already: once
            mine = [h for h in holds if h.panel < len(own)]
            holds = mine + [h for h in holds if h.panel >= len(own) and all(float(np.linalg.norm(h.p - o.p)) > max(h.r_m, o.r_m) for o in mine)]
            holds.sort(key=lambda h: -h.area)
            for i, h in enumerate(holds):
                h.id = f"h{i + 1}"
        return holdlib.once(holds, panels), notes

    if not untrusted:
        holds, notes = cut()
        # a board's holds are a grid's pitch apart: a bump with two of its sites on it is two holds, cut again as two
        seeds = board_seeds(board, panels, holds, metres_per_unit) if board else None
        if seeds:
            holds, notes = cut(seeds)
            for n in notes:
                if "parted" in n:
                    say(f"gym: {n}")
        if not own:
            notes.append("no flat panel of wall found in it")
    wall = wall_of(V, F, holds, mesh_dir) if not untrusted and holds else None     # before refine(): the faces are this V, F's
    if not whole and holds:     # each hold's own piece, for its model, of every face the capture has
        del V, Vm, F, owner
        Vf, Ff = read_mesh(mesh_dir, lean=True)
        Vf *= metres_per_unit
        holdlib.refine(holds, panels, Vf, Ff, cs or None, keep=bool(details))
        del Vf, Ff
    if details and holds:       # and those meshed again at full size, of those faces
        n = 0
        for d in details:
            at = np.asarray(d["p"], float) * metres_per_unit
            near = [h for h in holds if h.cut is not None and float(np.linalg.norm(h.p - at)) <= h.r_m + h.h_m]
            if near:
                h = min(near, key=lambda h: float(np.linalg.norm(h.p - at)))
                was = (h.V, h.F, h.S, h.faces, h.seen, h.open)
                if holdlib.refine([h], panels, d["V"], d["F"], cs or None, keep=True):
                    if len(h.F) <= len(was[1]):     # its photos at full size gave less than the mesh had: as it was
                        h.V, h.F, h.S, h.faces, h.seen, h.open = was
                    else:
                        n += 1
        notes.append(f"{n} of its holds' pieces cut from their own meshes, made at their photos' full size (of {len(details)}; the rest "
                     "had as many faces in the mesh)")
        say(f"gym: {notes[-1]}")
        for h in holds:
            h.cut = None
    return {"own": own, "panels": panels, "holds": holds, "notes": notes, "wall": wall}


LOOK_DIR = "gymlook"    # beside a mesh: look()'s finds made on a machine (save_look()), for run()'s looked
LOOK_JSON, LOOK_NPZ = "look.json", "look.npz"
_PANEL_ARRAYS, _HOLD_ARRAYS = ("mask", "faces"), ("H", "M", "V", "F", "S", "faces")


def _pack_panels(panels: list, tag: str, arrays: dict) -> list[dict]:
    """Panels as JSON, every number as it is (not record()'s, rounded), their arrays put in arrays by name."""
    import numpy as np
    out = []
    for i, pan in enumerate(panels):
        for a in _PANEL_ARRAYS:
            if getattr(pan, a) is not None:
                arrays[f"{tag}{i}.{a}"] = np.asarray(getattr(pan, a))
        out.append({"id": pan.id, "o": pan.o.tolist(), "n": pan.n.tolist(), "u": pan.u.tolist(), "v": pan.v.tolist(), "up": pan.up.tolist(),
                    "u0": pan.u0, "v0": pan.v0, "area": pan.area, "seen": pan.seen, "rough": pan.rough})
    return out


def _unpack_panels(recs: list[dict], tag: str, arrays) -> list:
    out = []
    for i, r in enumerate(recs):
        faces = arrays[f"{tag}{i}.faces"] if f"{tag}{i}.faces" in arrays else None
        out.append(gymwall.Panel(r["o"], r["n"], arrays[f"{tag}{i}.mask"], r["u0"], r["v0"], r["area"], r["up"], r["id"], r["seen"],
                                 r["u"], r["v"], faces=faces, rough=r["rough"]))
    return out


def pack_look(looked: dict, out: Path, key: str | None = None) -> None:
    """Keep what look() found in out/ (LOOK_JSON and LOOK_NPZ, its arrays: no pickles, for what came from a machine),
    with key, what it was found from (look_key())."""
    import numpy as np
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    arrays: dict = {}
    holds = []
    for i, h in enumerate(looked["holds"]):
        for a in _HOLD_ARRAYS:
            if getattr(h, a) is not None:
                arrays[f"h{i}.{a}"] = np.asarray(getattr(h, a))
        holds.append({"id": h.id, "panel": h.panel, "at": list(h.at), "p": h.p.tolist(), "seen": h.seen, "rough": h.rough, "lift": h.lift,
                      "open": h.open, "spot": list(h.spot) if h.spot is not None else None})
    if looked.get("wall") is not None:
        arrays["wall.V"], arrays["wall.F"] = looked["wall"]
    rec = {"v": VERSION, "holdlib": holdlib.VERSION, "code": holdlib.CODE, "key": key, "own": _pack_panels(looked["own"], "o", arrays),
           "panels": _pack_panels(looked["panels"], "p", arrays), "holds": holds, "notes": list(looked["notes"])}
    with open(out / LOOK_NPZ, "wb") as f:
        np.savez(f, **arrays)
    (out / LOOK_JSON).write_text(json.dumps(rec))


def load_look(where: Path, key: str | None = None) -> dict | None:
    """What pack_look() kept in where/, as look() returns it; None if there's none, or it's of another key or version.

    Raises:
        ValueError: it isn't whole.
    """
    import numpy as np
    where = Path(where)
    try:
        rec = json.loads((where / LOOK_JSON).read_text())
    except (OSError, ValueError):
        return None
    if rec.get("v") != VERSION or rec.get("holdlib") != holdlib.VERSION or (key is not None and rec.get("key") != key):
        return None
    try:
        with np.load(where / LOOK_NPZ, allow_pickle=False) as z:
            arrays = {k: z[k] for k in z.files}
        holds = []
        for i, r in enumerate(rec["holds"]):
            g = lambda a: arrays.get(f"h{i}.{a}")  # noqa: E731
            h = holdlib.Hold(r["id"], r["panel"], r["at"], r["p"], g("H"), g("M"), g("V"), g("F"), r["seen"], g("faces"), r["rough"],
                             r["lift"], r["open"])
            h.S, h.spot = g("S"), tuple(r["spot"]) if r.get("spot") is not None else None
            holds.append(h)
        own, panels = _unpack_panels(rec["own"], "o", arrays), _unpack_panels(rec["panels"], "p", arrays)
    except (OSError, KeyError, TypeError, ValueError, IndexError) as e:
        raise ValueError(f"what came back of its look isn't whole ({type(e).__name__}: {e})") from e
    if any(not 0 <= h.panel < len(panels) for h in holds) or len(own) > len(panels):
        raise ValueError("what came back of its look names panels it hasn't")
    wall = (arrays["wall.V"], arrays["wall.F"]) if "wall.V" in arrays and "wall.F" in arrays else None
    if wall is not None and (wall[0].ndim != 2 or wall[0].shape[1] != 3 or wall[1].ndim != 2 or wall[1].shape[1] != 3
                             or (len(wall[1]) and not 0 <= int(wall[1].min()) <= int(wall[1].max()) < len(wall[0]))):
        raise ValueError("what came back of its look has a wall that isn't one")
    return {"own": own, "panels": panels, "holds": holds, "notes": rec["notes"], "code": rec.get("code"), "far": True, "wall": wall}


def look_key(mesh_dir: Path, task: dict) -> str:
    """What a look() is found from, for a machine's to be known as of the mesh as it is (load_look()): the mesh's GLB and
    cleanup as they are now, its details' files, the code's versions, and the task's arguments (look_task())."""
    import hashlib

    import meshclean
    glb = meshclean.mesh_file(Path(mesh_dir))
    st = glb.stat() if glb else None
    stamp = [VERSION, holdlib.VERSION, LOOK_FACES, [st.st_size, st.st_mtime_ns] if st else None, meshclean.record_stamp(Path(mesh_dir)), task]
    return hashlib.sha1(json.dumps(stamp, sort_keys=True, default=str).encode()).hexdigest()[:16]


def look_task(metres_per_unit: float, cams: list[dict], floors: bool = False, prior: list | None = None, untrusted: str | None = None,
              board: dict | None = None, details: list[dict] | None = None) -> tuple[dict, dict]:
    """look()'s arguments for a machine: (task.json's, with prior's panels and details' places, and the arrays of those,
    for prior.npz). details: each {p, file}, the file a PLY its machine is sent as details/<its name> (look_from_task())."""
    import numpy as np
    arrays: dict = {}
    task = {"metres_per_unit": metres_per_unit, "cams": cams, "floors": bool(floors), "prior": _pack_panels(prior or [], "q", arrays),
            "untrusted": untrusted, "board": board, "details": [{"p": d["p"], "file": Path(d["file"]).name} for d in details or []]}
    if not arrays:
        arrays["none"] = np.zeros(0)
    return task, arrays


def look_from_task(job: Path, log=None) -> dict:
    """look() on a machine, of job/mesh/ by job/task.json and its prior.npz (look_task()), details from its details/: both
    in job/mesh/LOOK_DIR, as the worker script takes only what's in the folders it knows."""
    import numpy as np

    import holddetail
    job = Path(job)
    task = json.loads((job / "task.json").read_text())
    sent = job / "mesh" / LOOK_DIR
    with np.load(sent / "prior.npz", allow_pickle=False) as z:
        arrays = {k: z[k] for k in z.files}
    prior = _unpack_panels(task.get("prior") or [], "q", arrays)
    details = []
    for d in task.get("details") or []:
        V, F = holddetail.read_ply(sent / "details" / Path(d["file"]).name)
        if len(F):
            details.append({"p": d["p"], "V": V, "F": F})
    return look(job / "mesh", task["metres_per_unit"], task["cams"], task.get("floors", False), prior or None, task.get("untrusted"),
                task.get("board"), details or None, log)


def told(mark: dict, off_m: float, normal) -> dict:
    """What a phone made of a hold as it photographed it, held against the hold's bump in the mesh.

    Args:
        mark: the hold as the phone had it, in the mesh's coordinates ({id, p, front, front_from, sides, sides_of,
            sides_out, views, gsd_mm}: all but id and p only from apps that keep them, the record's v 10).
        off_m: how far its point is from the bump's middle.
        normal: which way the bump's panel faces.

    Returns:
        {off_m, front_off_deg (how far from square to its wall the phone took it to face, which its sides were told
        by; None if the phone didn't say), front_from, sides, sides_of, sides_out, views, gsd_mm}, those kept.
    """
    import numpy as np
    out: dict = {"off_m": round(float(off_m), 3)}
    front = mark.get("front")
    if front is not None:
        out["front_off_deg"] = round(math.degrees(math.acos(float(np.clip(np.asarray(front, float) @ np.asarray(normal, float), -1.0, 1.0)))), 1)
    out.update({k: mark[k] for k in ("front_from", "sides", "sides_of", "sides_out", "views", "gsd_mm") if mark.get(k) is not None})
    return out


def wanted(rec: dict) -> list[dict]:
    """The holds of a looked-over mesh that the library doesn't know all round: those to photograph close up from every
    side (not a board's: those are its board library's). Each {id, p (the mesh's coordinates), r_m, lib}."""
    if rec.get("spoken_for"):      # that mesh's holds are its own: asked of that one
        return []
    return [{"id": r["id"], "p": r["p"], "r_m": r["r_m"], "lib": r["lib"]} for r in rec.get("holds") or []
            if not r.get("full") and r.get("kind") != "volume" and not r.get("board")]


def walls_of(records: list[dict]) -> dict:
    """A gym's walls, from what run() kept of each of its meshes, oldest first (gymwall.merge()): each mesh's own panels,
    those tied to one another in one section."""
    walls = {"v": gymwall.VERSION, "sections": []}
    for rec in sorted(records, key=lambda r: r.get("made") or 0):
        found = [gymwall.Panel.of(p) for p in rec.get("panels") or []]
        if found:
            gymwall.merge(walls, rec["mesh"], found, rec["metres_per_unit"], rec.get("ties") or {})
    return walls


def rebuild_walls(gym_dir: Path, records: list[dict]) -> dict:
    """A gym's walls (walls_of()), written to its folder."""
    walls = walls_of(records)
    walls["updated"] = time.time()
    gymwall.save(gym_dir, walls)
    return walls


def set_now(gym_dir: Path, records: list[dict]) -> list[dict]:
    """What's set on a gym's walls now, as far as its captures say: the holds of the latest capture of each section, in
    the section's frame (metres): [{section, mesh, hold, lib, panel (the mesh's own panel), p, turn_deg, r_m, h_m,
    matrix (the library model's coordinates to the section's), and for a board's hold, board (its family) and
    board_lib (its board library's entry, whose model the matrix is of; lib is then None)}]."""
    import numpy as np
    walls = gymwall.load(gym_dir)
    by_mesh = {r["mesh"]: r for r in records}
    out = []
    for s in walls["sections"]:
        here = [m for m in s["meshes"] if m["mesh"] in by_mesh]
        if not here:
            continue
        last = max(here, key=lambda m: by_mesh[m["mesh"]].get("made") or 0)
        rec = by_mesh[last["mesh"]]
        to = {"scale": last["scale"], "rot": last["rot"], "shift": last["shift"]}
        R = np.asarray(to["rot"], float)
        for h in rec.get("holds") or []:
            m, b = None, h.get("board") or {}
            if h.get("matrix") or b.get("matrix"):
                M = np.asarray(h.get("matrix") or b["matrix"], float).reshape(4, 4).T
                T = np.eye(4)
                T[:3, :3], T[:3, 3] = to["scale"] * R, np.asarray(to["shift"], float)
                m = [round(float(x), 6) for x in (T @ M).T.ravel()]
            out.append({"section": s["id"], "mesh": rec["mesh"], "hold": h["id"], "lib": h.get("lib"), "panel": h["panel"],
                        "p": [round(float(x), 4) for x in gymwall.apply(to, h["p"])], "turn_deg": h.get("turn_deg", b.get("turn_deg")), "r_m": h["r_m"], "h_m": h["h_m"], "matrix": m,
                        **({"board": b["family"], "board_lib": b.get("lib")} if b else {})})
    return out
