"""Gyms: which gym a capture is of, and what its captures say of the gym's walls and holds.

A gym has no page to be found by, so it's known by where it is: a gym capture (one taken with the app as a gym
climb's, or to add holds) within RADIUS_M of a gym already known is of that gym, and one further from them all starts
a new one there (assign()). A phone's fix indoors is tens of metres off at worst, well inside that.

Each gym has a folder, <data>/gyms/<gym>/, with its hold library (holdlib.py: library.json, holds/) and its walls
(gymwall.py: walls.json); index.json beside the folders lists the gyms: [{id, name, lat, lng, created, captures:
[{project, mesh, lat, lng, at}]}].

run() looks a capture's mesh over once it's made: its wall's panels, the holds on them, each hold's colour from its
photos, and which library hold each is, adding those that are new. What it found is kept with the mesh, as RECORD:

    v, gym, mesh, project, made, metres_per_unit
    panels     [gymwall's panel, in the mesh's frame scaled to metres]
    holds      [{id, panel, at: [u, v] (metres, on its panel), p (the mesh's coordinates), r_m, h_m, seen, colour: {lab,
               rgb, name}, lib (the library hold it is), new (it's a new one), full (the library knows that hold all
               round), turn_deg, shift, score (how its library model lies on it: holdlib.align()), matrix (the library
               model's coordinates to the mesh's, 16 numbers, column by column), filled (the library's model knows
               more of it than this capture saw), marked (the capture's own name for it, if its phone found it)}]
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

VERSION = 1
INDEX = "index.json"
RECORD = "gymholds.json"
RADIUS_M = 402.0        # a quarter of a mile: gym captures this near a gym are of it (the admin page's gyms.radius_m)
SEEN_LEAST = 0.35       # a hold with less of it seen than this is looked for in the library, but isn't added to it
MARK_M = 0.08           # a hold the phone marked is the bump within this of it (or within the bump's own reach)
LOCATE_PHOTOS = 10      # photos of a capture placed against another's mesh, at most, to tie the two
LOCATE_LEAST = 4        # and how many have to be placed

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


# ---- a capture's mesh ---------------------------------------------------------------------------------------------------

def record(mesh_dir: Path) -> dict | None:
    """What run() kept of a mesh, or None if it hasn't been looked over."""
    try:
        rec = json.loads((Path(mesh_dir) / RECORD).read_text())
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def current(mesh_dir: Path) -> bool:
    """Whether a mesh has been looked over by this version of the code."""
    rec = record(mesh_dir)
    return bool(rec) and rec.get("v") == VERSION and rec.get("holdlib") == holdlib.VERSION


def read_mesh(mesh_dir: Path):
    """A mesh's vertices (its own units) and the faces its cleanup kept."""
    import numpy as np

    import meshclean
    import scale
    path = meshclean.mesh_file(Path(mesh_dir))
    if path is None:
        raise ValueError("it has no mesh file")
    j, bufs = meshclean._read_glb(path)
    P, I, _ = meshclean._geometry(j, bufs)
    kept = scale.kept_faces(Path(mesh_dir), len(I))
    return np.asarray(P, float), np.asarray(I if kept is None else I[kept], np.int64)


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


def run(mesh_dir: Path, gym_dir: Path, gym: str, mesh: str, project: str | None, metres_per_unit: float, cams: list[dict],
        photos: Path | None = None, marked: list[dict] | None = None, floors: bool = False, ties: dict[str, dict] | None = None,
        log=None, now: float | None = None, replaces: list[str] | None = None, prior: list[gymwall.Panel] | None = None) -> dict:
    """Look a gym capture's mesh over: its panels, its holds, and which library holds they are. The library takes those
    that are new to it (seen well enough: SEEN_LEAST), and what the mesh gave it before is left out first, so a mesh
    looked over again changes nothing: its holds are the entries they were.

    Args:
        mesh_dir: the mesh's folder. gym_dir: its gym's. metres_per_unit: its size (the phone's tracking's).
        cams: its cameras.json. photos: its photos' folder, for the holds' colours.
        marked: the holds its phone found or had marked, [{id, p}] in the mesh's coordinates.
        floors: holds lying on a floor count (a capture taken to add holds).
        ties: other meshes of the gym it's tied to (kept with what's found, for the gym's walls).
        replaces: older meshes of the same capture: what they gave the library goes, as this one's holds are theirs.
        prior: what other captures know of its wall (prior_panels()): its holds are cut with that too (bare wall they
            saw is wall here; a panel only they saw is one here), so a hold isn't missed for the wall round it being
            hidden, in this set, under others.

    Returns:
        What's kept as RECORD.
    """
    import numpy as np
    say = log or (lambda s: None)
    t0 = time.time()
    V, F = read_mesh(mesh_dir)
    Vm = V * metres_per_unit
    cs = holdlib.cameras(cams, metres_per_unit)
    eyes = np.array([c["c"] for c in cs]) if cs else None
    own, owner = gymwall.panels(Vm, F, eyes=eyes)
    panels, lent = gymwall.with_prior(own, prior) if prior else (own, [])
    holds, notes = holdlib.cut(Vm, F, panels, owner, cs or None, floors) if panels else ([], [])
    if not own:
        notes.append("no flat panel of wall found in it")
    if lent:        # a bump on a panel only other captures saw, that's one of its own panels' already: once
        mine = [h for h in holds if h.panel < len(own)]
        holds = mine + [h for h in holds if h.panel >= len(own) and all(float(np.linalg.norm(h.p - o.p)) > max(h.r_m, o.r_m) for o in mine)]
        holds.sort(key=lambda h: -h.area)
        for i, h in enumerate(holds):
            h.id = f"h{i + 1}"
    if photos is not None and cs and holds:
        try:
            holdlib.paint(holds, panels, cs, Path(photos), log=log)
        except Exception as e:  # noqa: BLE001 - colours are a nicety
            notes.append(f"colouring its holds failed ({type(e).__name__}: {e})")
    # the capture's own holds: each the bump it's on, the nearest first
    name_of: dict[str, str] = {}
    left = [m for m in marked or [] if isinstance(m.get("p"), (list, tuple)) and len(m["p"]) == 3]
    pairs = sorted(((float(np.linalg.norm(np.asarray(m["p"], float) * metres_per_unit - (h.p + panels[h.panel].n * h.h_m / 2))), k, h.id)
                    for k, m in enumerate(left) for h in holds), key=lambda x: x[0])
    taken: set[int] = set()
    by_id = {h.id: h for h in holds}
    for d, k, hid in pairs:
        if k in taken or hid in name_of or d > max(MARK_M, 1.5 * by_id[hid].r_m):
            continue
        name_of[hid] = str(left[k].get("id") or f"m{k}")
        taken.add(k)
    lib = holdlib.Library(gym_dir)
    for was in [mesh] + list(replaces or []):
        lib.forget(was)
    rows = []
    for h in sorted(holds, key=lambda h: -h.seen):      # the best seen first: of two of one shape, it's the model
        pan = panels[h.panel]
        row = {"id": h.id, "panel": pan.id, "at": [round(h.at[0], 4), round(h.at[1], 4)],
               "p": [round(float(x), 5) for x in (h.p + pan.n * h.h_m / 2) / metres_per_unit], "r_m": round(h.r_m, 4), "h_m": round(h.h_m, 4),
               "seen": round(h.seen, 3), "kind": h.kind, "marked": name_of.get(h.id),
               "colour": {"lab": h.lab, "rgb": holdlib.lab_to_hex(h.lab), "name": holdlib.colour_name(h.lab)} if h.lab else None}
        took = lib.take(h, mesh, project, now, add=h.seen >= SEEN_LEAST)
        if took:
            entry = next(e for e in lib.holds if e["id"] == took["lib"])
            pose = took["pose"]
            row.update(lib=took["lib"], new=took["new"], full=bool(entry.get("full")), filled=took["filled"],
                       turn_deg=pose["turn_deg"] if pose else 0.0, shift=pose["shift"] if pose else [0.0, 0.0], score=pose["score"] if pose else None,
                       matrix=holdlib.matrix(pan, h.at, pose, metres_per_unit, h.lift))
        else:
            row.update(lib=None, new=False, full=False, filled=False)
        rows.append(row)
    for e in lib.holds:     # an entry's `full` may have changed since a row was written: the last word
        for row in rows:
            if row["lib"] == e["id"]:
                row["full"] = bool(e.get("full"))
    lib.prune()
    lib.save()
    rows.sort(key=lambda r: int(r["id"][1:]))
    rec = {"v": VERSION, "holdlib": holdlib.VERSION, "gym": gym, "mesh": mesh, "project": project, "made": now or time.time(),
           "metres_per_unit": metres_per_unit, "floors": bool(floors), "panels": [p.record() for p in own], "holds": rows,
           # the panels only other captures of the wall saw, as lent to this one to cut its holds from (not its own: not put in the gym's walls again)
           "lent": [p.record() for p in lent], "wall_from_others": sum(1 for a, b in zip(own, panels) if int(b.mask.sum()) > int(a.mask.sum())),
           "unmodelled": [{"id": str(m.get("id") or f"m{k}"), "p": [round(float(x), 5) for x in m["p"]]} for k, m in enumerate(left) if k not in taken],
           "ties": ties or {}, "notes": notes, "seconds": round(time.time() - t0, 1)}
    tmp = Path(mesh_dir) / (RECORD + ".tmp")
    tmp.write_text(json.dumps(rec))
    tmp.replace(Path(mesh_dir) / RECORD)
    known = sum(1 for r in rows if r["lib"] and not r["new"])
    say(f"gym: {len(own)} panel(s) of wall" + (f" ({', '.join(f'{p.overhang_deg:+.0f}°' for p in own if p.kind == 'wall')} past vertical)" if own else "")
        + (f", with {rec['wall_from_others']} of them known further from other captures and {len(lent)} only from those" if prior and (lent or rec["wall_from_others"]) else "")
        + f", {len(rows)} hold(s) on them: {known} the library knew, {sum(1 for r in rows if r['new'])} new to it, "
        f"{sum(1 for r in rows if not r['lib'])} seen too little to tell; {sum(1 for r in rows if r['filled'])} known better from the library than from this capture"
        + (f"; {len(rec['unmodelled'])} of the {len(left)} the phone marked have no bump in the mesh" if rec["unmodelled"] else ""))
    return rec


def wanted(rec: dict) -> list[dict]:
    """The holds of a looked-over mesh that the library doesn't know all round: those to photograph close up from every
    side. Each {id, p (the mesh's coordinates), r_m, lib}."""
    return [{"id": r["id"], "p": r["p"], "r_m": r["r_m"], "lib": r["lib"]} for r in rec.get("holds") or [] if not r.get("full") and r.get("kind") != "volume"]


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
    matrix (the library model's coordinates to the section's)}]."""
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
            m = None
            if h.get("matrix"):
                M = np.asarray(h["matrix"], float).reshape(4, 4).T
                T = np.eye(4)
                T[:3, :3], T[:3, 3] = to["scale"] * R, np.asarray(to["shift"], float)
                m = [round(float(x), 6) for x in (T @ M).T.ravel()]
            out.append({"section": s["id"], "mesh": rec["mesh"], "hold": h["id"], "lib": h.get("lib"), "panel": h["panel"],
                        "p": [round(float(x), 4) for x in gymwall.apply(to, h["p"])], "turn_deg": h.get("turn_deg"), "r_m": h["r_m"], "h_m": h["h_m"], "matrix": m})
    return out
