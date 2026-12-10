"""Hiding the stray pieces of a mesh, as a step that can be edited or deleted.

Reconstructions come with small fragments around the rock, and sheets of giant triangles that are
often distant scenery. A mesh's own files are never changed: this finds its connected pieces, decides
which to hide, and keeps that beside it, for the viewer to apply and for a cleaned download to be
made on request.

  cleanup.json        the pieces, which are hidden, and the rule used
  cleanup_faces.bin   the piece of every face, in the order of the GLB's primitives (put in a new order with the GLB's
                      faces when texturing again brings them back in another: reorder())
  cleanup.undo/       the cleanup as it was before each of the last UNDO_KEEP changes, to undo them, with who made each
                      (changes_by()), where said
  cleanup.history/    the cleanup as it was before each change through the site, by a key the server's log of
                      changes gives it (keep()), for the owner to put back (restore()); never pruned
  mesh.cleaned.glb    made when a cleaned download is asked for

Pieces can also be made by hand, in the viewer: a cut splits the pieces it crosses along its line, and a
chosen area of faces becomes a piece of its own, hidden or shown.

design.md has the measurements behind the rule.
"""
from __future__ import annotations

import base64
import glbjson
import contextlib
import copy
import importlib.util
import json
import shutil
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
MESH_FILE = "mesh.glb"
JSON_FILE = "cleanup.json"
FACES_FILE = "cleanup_faces.bin"
CLEANED_FILE = "mesh.cleaned.glb"
UNDO_DIR = "cleanup.undo"
UNDO_KEEP = 20
HISTORY_DIR = "cleanup.history"
MIN_SHARE = 0.01     # hide pieces with fewer faces than this share of the main piece's
MAX_SPARSER = 5.0    # hide pieces with this many times fewer faces per area than the main piece
MIN_CUT_PIECE = 100  # faces: smaller bits a cut leaves of a piece stay part of it, rather than becoming pieces of their own
MEND = 1             # MENDED_FILE says [MEND, the GLB's size and time] once mend() has looked at the mesh as it is
MENDED_FILE = "cleanup-mended.json"     # (apart from the cleanup, so that one with nothing to mend is left as it was)
MEND_MOST = 20       # faces: the most a piece the rule hid may have for mend() to show it as part of the surface it's in
MEND_NEAR = 0.05     # a corner this share of the median edge from a shown one is in the same place, for mend()
MEND_SHARE = 0.5     # and a piece whose corners are this share or more so is part of that surface
on_too_big: Callable[[Path, str], None] | None = None     # told of each GLB check_room() refuses as over READ_MOST: the path, and why
BYTES_PER_FACE = 300  # what finding a mesh's pieces needs at its peak, measured, besides the GLB read whole
READ_MOST: int | None = None  # bytes: the most one read may need (room()), whatever's free; the server sets it, machines don't
CLAIM_OVER = 200 * 2**20     # bytes: a read needing this much or more is claimed (room()) for CLAIM_FOR seconds
CLAIM_FOR = 120
_claims: list[tuple[float, int]] = []     # (until, bytes) of the reads room() let through lately
_claims_lock = threading.Lock()
_DTYPES = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}
_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def available() -> bool:
    return importlib.util.find_spec("numpy") is not None


def mesh_file(mesh_dir: Path) -> Path | None:
    """A mesh's GLB: mesh.glb for a reconstruction, or the only one there under whatever name it was uploaded."""
    if (mesh_dir / MESH_FILE).exists():
        return mesh_dir / MESH_FILE
    found = [p for p in mesh_dir.glob("*.glb") if p.name != CLEANED_FILE]
    return found[0] if len(found) == 1 else None


def _read_glb(path: Path, check: bool = True) -> tuple[dict, list[bytes]]:
    """A GLB's JSON and its buffers: the BIN chunk, or for split textures also embedded data URIs.

    Args:
        check: whether to ask check_room() first; a caller that needs less than finding its pieces does asks its own.

    Raises:
        MemoryError: it's too big to read and work on with the memory free here (check_room()), checked before reading it.
    """
    if check:
        check_room(Path(path))
    with open(path, "rb") as f:
        magic, _, _ = struct.unpack("<III", f.read(12))
        if magic != 0x46546C67:
            raise ValueError("not a GLB file")
        n, _ = struct.unpack("<II", f.read(8))
        if READ_MOST is not None and n > glbjson.WHOLE_MOST:    # its buffers in its JSON (glbjson.py): read whole, GBs
            raise MemoryError(f"{Path(path).name}'s JSON is {n / 2**20:.0f} MB, its buffers in it: not read here")
        j = json.loads(f.read(n))
        head = f.read(8)
        bin_chunk = f.read(struct.unpack("<II", head)[0]) if len(head) == 8 else b""
    bufs = []
    for b in j.get("buffers", []):
        uri = b.get("uri")
        if uri and not uri.startswith("data:"):
            raise ValueError("buffers in separate files aren't supported")
        bufs.append(base64.b64decode(uri.split(",", 1)[1]) if uri else bin_chunk)
    return j, bufs


def faces_in(path: Path) -> int:
    """How many triangles a GLB has, from its JSON alone."""
    with open(path, "rb") as f:
        if struct.unpack("<III", f.read(12))[0] != 0x46546C67:
            raise ValueError("not a GLB file")
        n, _ = struct.unpack("<II", f.read(8))
        j = glbjson.load(f, n)
    return sum(j["accessors"][p["indices"]]["count"] // 3 for _, _, p in _primitives(j) if "indices" in p)


def memory_free() -> int | None:
    """Bytes this process can still take: the system's available memory, or less if its cgroup is limited."""
    free = None
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                free = int(line.split()[1]) * 1024
    except OSError:
        pass
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if limit != "max":
            left = int(limit) - int(Path("/sys/fs/cgroup/memory.current").read_text())
            free = left if free is None else min(free, left)
    except (OSError, ValueError):
        pass
    return free


def room(need: int, faces: int, claim: bool = True) -> str | None:
    """Why a read needing `need` bytes (of a mesh of `faces` faces) can't be done here now, or None if it can: over
    READ_MOST, or over 0.8 of the memory free less what the reads let through in the last CLAIM_FOR seconds claimed.
    A big one let through is claimed in turn, so that two big reads don't each find room in the same free memory (Dec 8,
    2026: each step checked on its own, and the 3.7 GB server was killed again and again). The claim isn't given back
    when the read is done: the memory it took is then no longer free, so counting both errs on the side of room."""
    said = f"{faces / 1e6:.1f}M faces would need ~{need / 2**30:.1f} GB"
    if READ_MOST is not None and need > READ_MOST:
        return f"{said}, over the {READ_MOST / 2**30:.1f} GB any one read may take here"
    free = memory_free()
    if free is None:
        return None
    with _claims_lock:
        now = time.monotonic()
        _claims[:] = [c for c in _claims if c[0] > now]
        claimed = sum(b for _, b in _claims)
        if need > 0.8 * (free - claimed):
            return f"{said}, and {free / 2**30:.1f} GB is free" + (f", {claimed / 2**30:.1f} GB of it claimed by reads just begun" if claimed else "")
        if claim and need >= CLAIM_OVER:
            _claims.append((now + CLAIM_FOR, need))
    return None


def _need(path: Path) -> tuple[int, int]:
    """What finding a GLB's pieces needs at its peak, in bytes, and its faces."""
    faces = faces_in(path)
    return path.stat().st_size + faces * BYTES_PER_FACE, faces


def too_big(path: Path, claim: bool = False) -> str | None:
    """Why a GLB is too big to find its pieces here without running out of memory (room()), or None if it isn't.
    claim: as room()'s, for a caller about to read it (check_room()); a question of where to do a step claims nothing."""
    return room(*_need(path), claim)


_quiet = threading.local()


@contextlib.contextmanager
def quietly():
    """check_room() tells on_too_big of nothing in this thread meanwhile: for a caller with somewhere else to turn."""
    was = getattr(_quiet, "on", False)
    _quiet.on = True
    try:
        yield
    finally:
        _quiet.on = was


def check_room(path: Path) -> None:
    """Raise MemoryError if a GLB is too big to read and work on here (too_big()); telling on_too_big first if it's over
    READ_MOST, as it then always will be. One refused only for want of what's free now isn't told of: other reads just
    begun claim it all for a while, and 390 meshes of 0.1-3M faces were told of as too big in two days (Dec 10, 2026)."""
    need, faces = _need(path)
    if why := room(need, faces, True):
        if on_too_big and READ_MOST is not None and need > READ_MOST and not getattr(_quiet, "on", False):
            try:
                on_too_big(path, why)
            except Exception:  # noqa: BLE001 - only the telling is lost
                pass
        raise MemoryError(f"{path.name} is too big to read here: {why}")


def _accessor(j: dict, bufs: list[bytes], i: int):
    import numpy as np
    a = j["accessors"][i]
    if "bufferView" not in a or a["componentType"] not in _DTYPES:
        raise ValueError("compressed or unusual geometry isn't supported")
    v = j["bufferViews"][a["bufferView"]]
    dtype = np.dtype(_DTYPES[a["componentType"]])
    c = _COMPONENTS[a["type"]]
    if v.get("byteStride", dtype.itemsize * c) != dtype.itemsize * c:
        raise ValueError("interleaved geometry isn't supported")
    data = np.frombuffer(bufs[v.get("buffer", 0)], dtype, a["count"] * c, v.get("byteOffset", 0) + a.get("byteOffset", 0))
    return data.reshape(-1, c) if c > 1 else data


def _primitives(j: dict) -> list[tuple[int, int, dict]]:
    return [(mi, pi, p) for mi, m in enumerate(j.get("meshes", [])) for pi, p in enumerate(m["primitives"])]


def _geometry(j: dict, bufs: list[bytes]):
    """All primitives together: positions, triangles, and each primitive's face count."""
    import numpy as np
    Ps, Is, counts, offset = [], [], [], 0
    for mi, pi, p in _primitives(j):
        if p.get("mode", 4) != 4 or "indices" not in p:
            raise ValueError("only indexed triangles are supported")
        P = _accessor(j, bufs, p["attributes"]["POSITION"])
        I = _accessor(j, bufs, p["indices"]).reshape(-1, 3).astype(np.int64)
        Ps.append(P)
        Is.append(I + offset)
        counts.append({"mesh": mi, "primitive": pi, "faces": len(I)})
        offset += len(P)
    if not Ps:
        raise ValueError("no geometry")
    return np.vstack(Ps), np.vstack(Is), counts


def _components(F, nv: int):
    """The connected component of each of nv vertices, joined by the triangles F: its lowest vertex."""
    import numpy as np
    parent = np.arange(nv)
    a, b = np.r_[F[:, 0], F[:, 1]], np.r_[F[:, 1], F[:, 2]]
    while True:
        pa, pb = parent[a], parent[b]
        differ = pa != pb
        if not differ.any():
            return parent
        np.minimum.at(parent, np.maximum(pa, pb)[differ], np.minimum(pa, pb)[differ])
        while True:
            jumped = parent[parent]
            if (jumped == parent).all():
                break
            parent = jumped
        a, b = a[differ], b[differ]     # edges already within one component stay that way


def _welded(P, I):
    """Each face's corners as vertices welded where they're in the same place. Vertices are split along texture seams
    and between textures, so without this a single surface would count as hundreds of pieces."""
    import numpy as np
    _, weld = np.unique(P, axis=0, return_inverse=True)
    return weld.ravel()[I]


def _stats(P, I, labels, n: int, main_density: float | None = None) -> list[dict]:
    """What's known of each of n pieces: faces, surface, size, centre, and faces per area as a share of main_density's
    (by default piece 0's)."""
    import numpy as np
    Q = P.astype(np.float64)
    faces = np.bincount(labels, minlength=n)
    area = np.linalg.norm(np.cross(Q[I[:, 1]] - Q[I[:, 0]], Q[I[:, 2]] - Q[I[:, 0]]), axis=1) / 2
    areas = np.bincount(labels, weights=area, minlength=n)
    lo = np.full((n, 3), np.inf)
    hi = np.full((n, 3), -np.inf)
    for corner in range(3):
        np.minimum.at(lo, labels, Q[I[:, corner]])
        np.maximum.at(hi, labels, Q[I[:, corner]])
    if main_density is None:
        main_density = faces[0] / max(float(areas[0]), 1e-12)
    return [{"id": i, "faces": int(faces[i]), "area": round(float(areas[i]), 6),
             "size": [round(float(x), 4) for x in hi[i] - lo[i]],
             "center": [round(float(x), 4) for x in (hi[i] + lo[i]) / 2],
             "density": round(float(faces[i] / max(float(areas[i]), 1e-12) / main_density), 4)}
            for i in range(n)]


def analyse(path: Path):
    """The pieces of a GLB, most faces first, and the piece of each of its faces.

    Returns:
        (pieces, labels, primitive face counts).
    """
    import numpy as np
    j, bufs = _read_glb(path)
    P, I, counts = _geometry(j, bufs)
    F = _welded(P, I)
    roots = _components(F, int(F.max()) + 1)[F[:, 0]]
    _, raw, faces = np.unique(roots, return_inverse=True, return_counts=True)
    raw = raw.ravel()
    order = np.argsort(-faces, kind="stable")
    rank = np.empty(len(order), dtype=np.int64)
    rank[order] = np.arange(len(order))
    labels = rank[raw]
    return _stats(P, I, labels, len(faces)), labels, counts


def automatic(pieces: list[dict]) -> list[int]:
    """Which pieces the rule hides. Judged by faces, not surface: a sheet of giant triangles can have
    most of a mesh's surface and hardly any of its faces."""
    main = pieces[0]["faces"]
    return [p["id"] for p in pieces[1:] if p["faces"] < MIN_SHARE * main or p["density"] < 1 / MAX_SPARSER]


def _write_json(mesh_dir: Path, record: dict) -> None:
    tmp = mesh_dir / (JSON_FILE + ".partial")
    tmp.write_text(json.dumps(record))
    tmp.replace(mesh_dir / JSON_FILE)
    (mesh_dir / CLEANED_FILE).unlink(missing_ok=True)


def _write_labels(mesh_dir: Path, labels, pieces: int) -> int:
    """Write each face's piece, as 2 bytes each while there are few enough pieces, else 4; returns which. Left as it was
    if that's what it already says, so that the mesh's version (which goes by the file) stays."""
    import numpy as np
    dtype = np.dtype("<u2" if pieces <= 65536 else "<u4")
    data = np.asarray(labels).astype(dtype).tobytes()
    f = mesh_dir / FACES_FILE
    if not (f.exists() and f.stat().st_size == len(data) and f.read_bytes() == data):
        tmp = mesh_dir / (FACES_FILE + ".partial")
        tmp.write_bytes(data)
        tmp.replace(f)
    return dtype.itemsize


def _read_labels(mesh_dir: Path, record: dict):
    import numpy as np
    return np.frombuffer((mesh_dir / FACES_FILE).read_bytes(), {2: "<u2", 4: "<u4"}[record["label_bytes"]])


def load(mesh_dir: Path) -> dict | None:
    """A mesh's cleanup, {"deleted": True} if it was deleted, or None if it never had one."""
    try:
        return json.loads((mesh_dir / JSON_FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def clean(mesh_dir: Path, log: Log = print, force: bool = False) -> dict | None:
    """Work out a mesh's cleanup, unless it has one or had one deleted.

    Args:
        force: start again from the rule, losing any edits (which can be undone), or bring back a deleted cleanup.

    Returns:
        The cleanup, or None if there's no GLB here to work on, as with an untextured PLY.

    Raises:
        MemoryError: the mesh is too big for the memory free here (check_room()), checked before reading it.
    """
    if not force:
        existing = load(mesh_dir)
        if existing:
            return existing
    path = mesh_file(mesh_dir)
    if not path:
        return None
    pieces, labels, counts = analyse(path)
    if load(mesh_dir) is not None:
        _remember(mesh_dir)
    removed = automatic(pieces)
    record = {"created": time.time(), "rule": {"min_share": MIN_SHARE, "max_sparser": MAX_SPARSER}, "label_bytes": _write_labels(mesh_dir, labels, len(pieces)),
              "faces": int(len(labels)), "primitives": counts, "pieces": pieces, "automatic": removed, "removed": removed}
    _write_json(mesh_dir, record)
    s = summary(record)
    log(f"cleanup: hiding {s['hidden']} of {s['pieces']} pieces, {100 * s['hidden_faces'] / max(1, s['faces']):.2f}% of the faces; the mesh itself is unchanged")
    return record


def mend_due(mesh_dir: Path) -> bool:
    """Whether mend() has yet to look at a mesh's cleanup with its GLB as it is now."""
    record, path = load(mesh_dir), mesh_file(mesh_dir)
    if not record or record.get("deleted") or not path:
        return False
    return _mended(mesh_dir) != _mend_stamp(path)


def _mend_stamp(path: Path) -> list:
    st = path.stat()
    return [MEND, st.st_size, st.st_mtime_ns]


def _mended(mesh_dir: Path):
    try:
        return json.loads((mesh_dir / MENDED_FILE).read_text())
    except (OSError, ValueError):
        return None


def note_mended(mesh_dir: Path, path: Path) -> None:
    """Note that mend() has looked at a mesh's cleanup with its GLB (path) as it is now, as a machine's did."""
    (mesh_dir / MENDED_FILE).write_text(json.dumps(_mend_stamp(path)))


def mend(mesh_dir: Path, log: Log = print) -> int:
    """Show again the small pieces the rule hid (automatic, at most MEND_MOST faces) that the mesh as it is now joins to a
    shown piece, as part of it: its faces take that piece's label. A cleanup's pieces are found once, and the mesh's
    faces can come to be joined since, texturing again and grouping by place keeping each face but not always where its
    corners part; hidden still, each was a hole in the rock (23,959 of The Crack V4's 25,824 hidden pieces, a face or
    two each, Dec 5, 2026). Pieces left with no faces are dropped, the others numbered again in their order. Noted in
    MENDED_FILE (with the GLB's stamp), so it's done again only once the GLB changes. An editor's pieces (cut or hidden
    by hand) are left as they are.

    Returns:
        How many pieces were shown again.

    Raises:
        MemoryError: the mesh is too big for the memory free here (check_room()).
    """
    import numpy as np
    record, path = load(mesh_dir), mesh_file(mesh_dir)
    if not record or record.get("deleted") or not path:
        return 0
    stamp = _mend_stamp(path)
    if _mended(mesh_dir) == stamp:
        return 0
    check_room(path)
    P, I, _ = _geometry(*_read_glb(path))
    small = {p["id"] for p in record["pieces"] if p["faces"] <= MEND_MOST}
    candidates = set(record["removed"]) & set(record["automatic"]) & small
    moved = 0
    if candidates and len(I) == record["faces"]:
        labels = _read_labels(mesh_dir, record).astype(np.int64)
        F = _welded(P, I)
        comp = _components(F, int(F.max()) + 1)[F[:, 0]]
        hidden = np.isin(labels, record["removed"])
        # each component's shown piece with the most faces in it
        key = comp[~hidden] * (len(record["pieces"]) + 1) + labels[~hidden]
        u, c = np.unique(key, return_counts=True)
        uc, ul = u // (len(record["pieces"]) + 1), u % (len(record["pieces"]) + 1)
        o = np.lexsort((-c, uc))
        first = np.r_[True, uc[o][1:] != uc[o][:-1]]
        lookup = np.full(int(comp.max()) + 1, -1, np.int64)
        lookup[uc[o][first]] = ul[o][first]
        to = lookup[comp]
        movable = np.isin(labels, sorted(candidates)) & (to >= 0)
        # and those whose corners are where the shown surface's are, all but a hair (MEND_NEAR of its median edge), the
        # few faces the rule's exact join missed: 6 of Creature from the Black Lagoon's 12 left
        rest = np.isin(labels, sorted(candidates)) & ~movable
        if rest.any():      # (again, while more are: some are next to those shown again, not to what showed before)
            from scipy.spatial import cKDTree
            some = I[:: max(1, len(I) // 100_000)]
            gap = MEND_NEAR * float(np.median(np.linalg.norm(P[some[:, 0]].astype(float) - P[some[:, 1]], axis=1)))
            byp = np.flatnonzero(rest)
            byp = byp[np.argsort(labels[byp], kind="stable")]
            cuts = np.flatnonzero(np.r_[True, labels[byp][1:] != labels[byp][:-1], True])
            waiting = [byp[cuts[k]:cuts[k + 1]] for k in range(len(cuts) - 1)]
            shown_f = np.flatnonzero(~hidden)
            while waiting:
                faces_now = np.r_[shown_f, np.flatnonzero(movable)]
                tree, owner = cKDTree(P[I[faces_now].ravel()]), np.where(movable[faces_now], to[faces_now], labels[faces_now])
                still = []
                for f in waiting:
                    d, k = tree.query(P[I[f].ravel()].astype(float))
                    if (d <= gap).mean() >= MEND_SHARE:
                        to[f] = np.bincount(owner[k[d <= gap] // 3]).argmax()
                        movable[f] = True
                    else:
                        still.append(f)
                if len(still) == len(waiting):
                    break
                waiting = still
        shown_again = set(np.unique(labels[movable]).tolist())
        if movable.any():
            labels[movable] = to[movable]
            left = np.bincount(labels, minlength=len(record["pieces"]))
            keep = [p["id"] for p in record["pieces"] if left[p["id"]] > 0]
            new = np.full(len(record["pieces"]), -1, np.int64)
            new[keep] = np.arange(len(keep))
            labels = new[labels]
            renum = lambda ids: sorted(int(new[i]) for i in ids if new[i] >= 0)    # noqa: E731
            first_p = record["pieces"][0]
            main_density = record.get("main_density") or first_p["faces"] / max(first_p["area"], 1e-12)
            _remember(mesh_dir)
            record.update(pieces=_stats(P, I, labels, len(keep), main_density),
                          label_bytes=_write_labels(mesh_dir, labels, len(keep)), main_density=main_density,
                          removed=renum(record["removed"]), automatic=renum(record["automatic"]))
            _write_json(mesh_dir, record)
            moved = len(shown_again)
            log(f"cleanup: {moved} small pieces hidden by the rule are part of the surface now, shown again "
                f"({int(movable.sum())} faces)")
    note_mended(mesh_dir, path)
    return moved


def summary(record: dict | None) -> dict | None:
    """What the mesh list needs to know."""
    if not record:
        return None
    if record.get("deleted"):
        return {"deleted": True}
    hidden = set(record["removed"])
    return {"pieces": len(record["pieces"]), "hidden": len(hidden), "faces": record["faces"],
            "edited": set(record["automatic"]) != hidden or bool(record.get("edits")),
            "hidden_faces": sum(p["faces"] for p in record["pieces"] if p["id"] in hidden)}


def set_removed(mesh_dir: Path, removed: list[int]) -> dict:
    """Choose which pieces are hidden."""
    record = load(mesh_dir)
    if not record or record.get("deleted"):
        raise ValueError("this mesh has no cleanup to edit")
    ids = {p["id"] for p in record["pieces"]}
    wanted = sorted({int(x) for x in removed})
    if not set(wanted) <= ids:
        raise ValueError("no such piece")
    if len(wanted) == len(ids):
        raise ValueError("at least one piece has to stay")
    if wanted == record["removed"]:
        return record
    _remember(mesh_dir)
    record["removed"] = wanted
    _write_json(mesh_dir, record)
    return record


def _cut(F, labels, crossed, n: int, side=None):
    """Split the pieces a cut crosses where it crosses them.

    Within each piece the cut touches, faces are joined by the corners they share, except those the cut crosses and
    those sharing a corner with one (the vertices of different pieces are told apart, so earlier cuts stay cut). That
    ring around the crossed faces is needed because the viewer chooses them on its packed copy (glbpack.py), which rounds
    each primitive's positions on its own: a corner on the border of two textures can be in two places a hair apart
    there, with the line between them, and the faces either side of it, left uncut, would be joined through it here,
    where it's one corner. Each face of the ring and the crossed ones then goes with a part on the side of the line its
    middle was on, when the viewer said (side), through the faces next to it of that side if none of its corners is in
    one; otherwise (and for older viewers) with the biggest part any of its corners is in. A piece's biggest part keeps
    its id; other parts of MIN_CUT_PIECE faces or more become new pieces, and smaller ones stay with it. Those faces are
    then smoothed (_smooth()), so the edge left has no teeth of single faces.

    Args:
        side: for each face, +1 or -1 for which side of the line its middle was on in the viewer, or 0 if not said.

    Returns:
        (labels, [(new piece, the piece it came from), ...]).
    """
    import numpy as np
    touched = np.zeros(n, bool)
    touched[np.unique(labels[crossed])] = True
    T = np.flatnonzero(touched[labels])
    old = labels[T]
    _, node = np.unique((F[T] * n + old[:, None]).ravel(), return_inverse=True)
    node = node.reshape(-1, 3)
    nodes = int(node.max()) + 1
    near = np.zeros(nodes, bool)
    near[node[crossed[T]].ravel()] = True
    keep = ~near[node].any(axis=1)
    roots = _components(node[keep], nodes)
    root = roots[node[:, 0]]
    size = np.bincount(root[keep], minlength=nodes)
    band = np.flatnonzero(~keep)
    corners = roots[node[band]]
    biggest = corners[np.arange(len(band)), np.argmax(size[corners], axis=1)]
    if side is not None and len(band):
        s = np.asarray(side, np.int8)[T]
        leaning = np.sign(np.bincount(root[keep], weights=s[keep], minlength=nodes))   # each part's side, by its faces near the line
        bs = s[band]
        score = np.where((leaning[corners] == bs[:, None]) & (bs[:, None] != 0), size[corners], 0)
        got = score.max(axis=1) > 0
        chosen = np.where(got, corners[np.arange(len(band)), np.argmax(score, axis=1)], -1)
        for _ in range(64):     # on to faces of the same side next to those that have a part
            best = np.full((2, nodes), -1)
            done = np.flatnonzero(got & (bs != 0))
            key = size[chosen[done]] * nodes + chosen[done]
            for k in range(3):
                np.maximum.at(best, ((bs[done] > 0).astype(int), node[band[done], k]), key)
            todo = np.flatnonzero(~got & (bs != 0))
            if not len(todo):
                break
            found = best[(bs[todo] > 0).astype(int)[:, None], node[band[todo]]].max(axis=1)
            took = found >= 0
            if not took.any():
                break
            chosen[todo[took]] = found[took] % nodes
            got[todo[took]] = True
        biggest = np.where(got, chosen, biggest)
    root[band] = biggest
    parts, part, faces = np.unique(old * nodes + root, return_inverse=True, return_counts=True)
    part = part.ravel()
    piece = parts // nodes
    order = np.lexsort((-faces, piece))
    first = np.ones(len(order), bool)
    first[1:] = piece[order][1:] != piece[order][:-1]
    rest = order[~first]
    new = rest[faces[rest] >= MIN_CUT_PIECE]
    to = piece.copy()
    to[new] = n + np.arange(len(new))
    labels = labels.copy()
    labels[T] = _smooth(node, to[part], band, nodes)
    return labels, [(n + k, int(piece[i])) for k, i in enumerate(new)]


def _smooth(node, part, band, nodes: int, rounds: int = 20):
    """Each of the band's faces put in the part two or more of the faces across its edges are in, when it isn't, for a
    few rounds: the teeth and single faces along a cut's edge go to the side around them.

    Args:
        node: each face's corners. part: each face's part. band: the faces that may change.

    Returns:
        the parts, changed.
    """
    import numpy as np
    part = part.copy()
    if not len(band):
        return part
    on = np.zeros(nodes, bool)
    on[node[band].ravel()] = True
    sub = np.flatnonzero(on[node].any(axis=1))     # only the faces at the band's corners can be across its edges
    edges = np.sort(np.stack([node[sub][:, [0, 1]], node[sub][:, [1, 2]], node[sub][:, [2, 0]]], axis=1), axis=2)
    key = (edges[..., 0] * nodes + edges[..., 1]).ravel()
    o = np.argsort(key, kind="stable")
    same = key[o][1:] == key[o][:-1]
    a, b = o[:-1][same], o[1:][same]
    across = np.full(len(key), -1)
    across[a], across[b] = sub[b // 3], sub[a // 3]
    across = across.reshape(-1, 3)[np.searchsorted(sub, band)]
    first = np.full(len(part), len(part))
    for _ in range(rounds):
        r = np.where(across >= 0, part[across], -1)
        r0, r1, r2 = r[:, 0], r[:, 1], r[:, 2]
        most = np.where((r0 == r1) | (r0 == r2), r0, np.where(r1 == r2, r1, -1))
        flip = (most >= 0) & (most != part[band])
        if not flip.any():
            break
        first[band[flip]] = band[flip]      # of two faces next to each other that would change, only the first does
        flip &= (np.where(across >= 0, first[across], len(part)) >= band[:, None]).all(axis=1)
        first[band] = len(part)
        part[band[flip]] = most[flip]
    return part


def _carve(labels, chosen, n: int, hidden: set[int], hide: bool):
    """Hide (or show) chosen faces: a piece chosen whole is hidden (shown) as it is; the chosen faces of one chosen in
    part become a new piece, hidden (shown). Faces already so are left as they are.

    Returns:
        (labels, how many pieces were made, the hidden pieces).
    """
    import numpy as np
    is_hidden = np.zeros(n, bool)
    is_hidden[sorted(hidden)] = True
    chosen = chosen & (is_hidden[labels] != hide)
    if not chosen.any():
        return labels, 0, hidden
    total = np.bincount(labels, minlength=n)
    got = np.bincount(labels[chosen], minlength=n)
    whole = np.flatnonzero((got > 0) & (got == total))
    partly = np.flatnonzero((got > 0) & (got < total))
    to = np.arange(n + len(partly))
    to[partly] = n + np.arange(len(partly))
    labels = labels.copy()
    moved = chosen & np.isin(labels, partly)
    labels[moved] = to[labels[moved]]
    changed = set(whole.tolist()) | set(range(n, n + len(partly)))
    return labels, len(partly), (hidden | changed) if hide else (hidden - changed)


def edit(mesh_dir: Path, op: str, faces, side=None, stroke: dict | None = None) -> tuple[dict, int]:
    """Change a cleanup by hand, with faces chosen in the viewer, or by a stroke drawn there on a simplified copy.

    Args:
        op: "cut" (faces: those a cut crosses), "hide" or "show" (faces: an area to hide or show).
        faces: a bool for each of the mesh's faces, in the order of its GLB's primitives.
        side: for a cut, which side of its line each face near it was on (+1, -1, or 0 if not said), to cut along it.
        stroke: in place of faces and side, the line drawn and the view, as the viewer sends them (strokepick.py), with
            "behind" for an area hidden with what's behind it. How many faces it chose is put in its "chosen".

    Returns:
        (the cleanup, how many pieces were made). Nothing changes if nothing would, as when a cut doesn't go right
        across a piece.
    """
    import numpy as np
    record = load(mesh_dir)
    if not record or record.get("deleted"):
        raise ValueError("this mesh has no cleanup to edit")
    if op not in ("cut", "hide", "show"):
        raise ValueError("op: cut, hide or show")
    if stroke is not None:
        import strokepick
        drawn = strokepick.parse(stroke)
    else:
        faces = np.asarray(faces, bool)
        if len(faces) != record["faces"]:
            raise ValueError("the faces chosen don't match this mesh")
    labels = _read_labels(mesh_dir, record).astype(np.int64)
    n, hidden = len(record["pieces"]), set(record["removed"])
    j, bufs = _read_glb(mesh_file(mesh_dir))
    P, I, _ = _geometry(j, bufs)
    if stroke is not None:
        if len(I) != record["faces"]:
            raise ValueError("this cleanup doesn't match its mesh")
        faces, side = strokepick.choose(j, _primitives(j), P, I, labels, hidden, op, drawn, bool(stroke.get("behind")))
        stroke["chosen"] = int(faces.sum())
        if not stroke["chosen"]:
            raise ValueError("That line didn't cross the mesh" if op == "cut" else "No shown faces there" if op == "hide" else "No hidden faces there")
    if op == "cut":
        if side is not None and len(side) != len(faces):
            raise ValueError("the sides given don't match this mesh")
        labels, made = _cut(_welded(P, I), labels, faces, n, side) if faces.any() else (labels, [])
        hidden |= {new for new, came_from in made if came_from in hidden}
        made = len(made)
    else:
        labels, made, hidden = _carve(labels, faces, n, hidden, op == "hide")
    if not made and hidden == set(record["removed"]):
        return record, 0
    if len(hidden) == n + made:
        raise ValueError("at least one piece has to stay")
    _remember(mesh_dir)
    first = record["pieces"][0]
    main_density = record.get("main_density") or first["faces"] / max(first["area"], 1e-12)
    record.update(pieces=_stats(P, I, labels, n + made, main_density), label_bytes=_write_labels(mesh_dir, labels, n + made),
                  removed=sorted(hidden), main_density=main_density, edits=record.get("edits", 0) + 1)
    _write_json(mesh_dir, record)
    return record, made


def record_stamp(mesh_dir: Path) -> list | None:
    """What a cleanup is now (its files' sizes and times), to tell whether it changed since; None if it has none."""
    try:
        return [[f.stat().st_size, f.stat().st_mtime_ns] for f in (mesh_dir / JSON_FILE, mesh_dir / FACES_FILE)]
    except OSError:
        return None


def install(mesh_dir: Path, came: Path, faces: int) -> dict:
    """Put a cleanup worked out elsewhere (a machine's: its cleanup.json and labels in came/) in place of the mesh's,
    the one before kept to undo, once it's seen to fit the mesh (faces: how many its GLB has).

    Raises:
        ValueError: it doesn't fit the mesh, or can't be read.
    """
    try:
        record = json.loads((came / JSON_FILE).read_text())
        size = (came / FACES_FILE).stat().st_size
    except (OSError, ValueError) as e:
        raise ValueError(f"what came back can't be read ({type(e).__name__}: {e})") from e
    if (not isinstance(record, dict) or record.get("faces") != faces or record.get("label_bytes") not in (2, 4)
            or size != faces * record["label_bytes"] or not isinstance(record.get("pieces"), list) or not record["pieces"]
            or not set(record.get("removed") or []) <= {p.get("id") for p in record["pieces"]}):
        raise ValueError("what came back doesn't fit this mesh")
    if load(mesh_dir) is not None:
        _remember(mesh_dir)
    tmp = mesh_dir / (FACES_FILE + ".partial")
    shutil.copyfile(came / FACES_FILE, tmp)
    tmp.replace(mesh_dir / FACES_FILE)
    _write_json(mesh_dir, record)
    return record


_by = threading.local()


@contextlib.contextmanager
def changes_by(who: dict | None):
    """Changes made within (in this thread) are noted with their undo steps as who's ({"key", "name"}), for last_by()."""
    was, _by.who = getattr(_by, "who", None), who
    try:
        yield
    finally:
        _by.who = was


def last_by(mesh_dir: Path) -> dict | None:
    """Who made the change undo() would take back ({"key", "name"}, as changes_by() said); None if not said, or none."""
    steps = _undo_steps(mesh_dir)
    try:
        return json.loads((mesh_dir / UNDO_DIR / f"{steps[-1]}.by").read_text()) if steps else None
    except (OSError, ValueError):
        return None


def _undo_steps(mesh_dir: Path) -> list[int]:
    d = mesh_dir / UNDO_DIR
    return sorted(int(p.name[:-5]) for p in d.glob("*.json") if p.name[:-5].isdigit()) if d.is_dir() else []


def _remember(mesh_dir: Path) -> None:
    """Keep the cleanup as it is, before a change, to undo it; and only the last UNDO_KEEP of those."""
    record = load(mesh_dir)
    if record is None:
        return
    steps = _undo_steps(mesh_dir)
    name, d = str(steps[-1] + 1 if steps else 1), mesh_dir / UNDO_DIR
    by = getattr(_by, "who", None)
    if by:
        d.mkdir(exist_ok=True)
        (d / f"{name}.by").write_text(json.dumps(by))
    else:
        (d / f"{name}.by").unlink(missing_ok=True)
    _store(mesh_dir, record, d, name)
    for old in steps[:max(0, len(steps) + 1 - UNDO_KEEP)]:
        for suffix in (".json", ".labels.z", ".by"):
            (d / f"{old}{suffix}").unlink(missing_ok=True)


def _store(mesh_dir: Path, record: dict, d: Path, name: str) -> None:
    """Keep a cleanup (record, and its faces' pieces as they are now) in d, as name."""
    d.mkdir(exist_ok=True)
    labels = mesh_dir / FACES_FILE
    if not record.get("deleted") and labels.exists():
        (d / f"{name}.labels.z").write_bytes(zlib.compress(labels.read_bytes(), 1))
    (d / f"{name}.json").write_text(json.dumps(record))    # last: what says it's all there


def _put_back(mesh_dir: Path, d: Path, name: str) -> dict:
    """Make the cleanup the one kept in d as name (_store())."""
    record = json.loads((d / f"{name}.json").read_text())
    z = d / f"{name}.labels.z"
    if record.get("deleted"):
        (mesh_dir / FACES_FILE).unlink(missing_ok=True)
    else:
        import numpy as np
        if not z.exists():
            raise ValueError("that change can't be undone: what it changed wasn't kept")
        labels = np.frombuffer(zlib.decompress(z.read_bytes()), {2: "<u2", 4: "<u4"}[record["label_bytes"]])
        _write_labels(mesh_dir, labels, len(record["pieces"]))
    _write_json(mesh_dir, record)
    return record


def keep(mesh_dir: Path, key: str) -> bool:
    """Keep the cleanup as it is (before a change) in its history, as key, for restore(). False if it has none."""
    record = load(mesh_dir)
    if record is None:
        return False
    _store(mesh_dir, record, mesh_dir / HISTORY_DIR, key)
    return True


def forget(mesh_dir: Path, key: str) -> None:
    """Drop what keep() kept as key: the change it was kept for changed nothing."""
    for suffix in (".json", ".labels.z"):
        (mesh_dir / HISTORY_DIR / f"{key}{suffix}").unlink(missing_ok=True)


def restore(mesh_dir: Path, key: str) -> dict:
    """Put a cleanup back as keep() kept it as key, which can itself be undone. With no cleanup kept (the change made
    its first), the whole mesh shows again, as delete() has it."""
    if not (mesh_dir / HISTORY_DIR / f"{key}.json").exists():
        delete(mesh_dir)
        return load(mesh_dir)
    _remember(mesh_dir)
    return _put_back(mesh_dir, mesh_dir / HISTORY_DIR, key)


def undo_steps(mesh_dir: Path) -> int:
    """How many changes to a cleanup can be undone."""
    return len(_undo_steps(mesh_dir))


def undo(mesh_dir: Path) -> dict:
    """Put a cleanup back as it was before its last change."""
    steps = _undo_steps(mesh_dir)
    if not steps:
        raise ValueError("nothing to undo")
    d = mesh_dir / UNDO_DIR
    record = _put_back(mesh_dir, d, str(steps[-1]))
    (d / f"{steps[-1]}.json").unlink()
    (d / f"{steps[-1]}.labels.z").unlink(missing_ok=True)
    (d / f"{steps[-1]}.by").unlink(missing_ok=True)
    return record


def reorder_staged(mesh_dir: Path, order) -> Path | None:
    """The first half of reorder(): the cleanup's faces' pieces in a new order (order[i]: which face, of the order they're
    in now, is face i), written beside them but not in their place, for the GLB they fit to be put in place first (as
    texturing again does). None where there's no cleanup to put in order.

    Raises:
        ValueError: order isn't one of the mesh's faces each.
    """
    import numpy as np
    record = load(mesh_dir)
    if not record or record.get("deleted") or not (mesh_dir / FACES_FILE).exists():
        return None
    labels = _read_labels(mesh_dir, record)
    order = np.asarray(order, np.int64)
    if len(order) != len(labels) or len(order) != record["faces"] or (len(order) and (order.min() < 0 or order.max() >= len(labels))):
        raise ValueError("the new order of faces doesn't fit the cleanup")
    staged = mesh_dir / (FACES_FILE + ".reordered")
    staged.write_bytes(np.ascontiguousarray(labels[order]).tobytes())
    return staged


def reorder_finish(mesh_dir: Path, staged: Path, primitives: list[dict], order) -> None:
    """The second half of reorder(): the staged pieces put in place, with the GLB's primitives in the record; the
    cleanups kept to undo or put back (UNDO_DIR, HISTORY_DIR) put in the same order, so that they still fit; and the
    cleaned download, made on request, dropped."""
    import numpy as np
    staged.replace(mesh_dir / FACES_FILE)
    record = load(mesh_dir)
    record["primitives"] = primitives
    _write_json(mesh_dir, record)
    (mesh_dir / CLEANED_FILE).unlink(missing_ok=True)
    order = np.asarray(order, np.int64)
    for d in (mesh_dir / UNDO_DIR, mesh_dir / HISTORY_DIR):
        for z in sorted(d.glob("*.labels.z")) if d.is_dir() else []:
            rec_file = z.with_name(z.name[:-len(".labels.z")] + ".json")
            try:
                kept = json.loads(rec_file.read_text())
                labels = np.frombuffer(zlib.decompress(z.read_bytes()), {2: "<u2", 4: "<u4"}[kept["label_bytes"]])
            except (OSError, ValueError, KeyError, TypeError, zlib.error):
                continue
            if len(labels) != len(order):       # of another mesh's faces (an old cleanup's, before a remake): left
                continue
            tmp = z.with_name(z.name + ".partial")
            tmp.write_bytes(zlib.compress(np.ascontiguousarray(labels[order]).tobytes(), 1))
            tmp.replace(z)
            if isinstance(kept.get("primitives"), list):
                kept["primitives"] = primitives
                rec_file.write_text(json.dumps(kept))


def reorder(mesh_dir: Path, order, primitives: list[dict]) -> None:
    """Put a mesh's cleanup (its faces' pieces, and those kept to undo or put back) in a new order of its faces, as
    when texturing again brings them back in another (textureagain.face_order()): order[i] is which face, of the
    order they're in now, is face i. Nothing to do where it has no cleanup."""
    staged = reorder_staged(mesh_dir, order)
    if staged:
        reorder_finish(mesh_dir, staged, primitives, order)


def delete(mesh_dir: Path) -> None:
    """Remove the cleanup, which shows the whole mesh again, and remember that so it isn't redone."""
    _remember(mesh_dir)
    (mesh_dir / FACES_FILE).unlink(missing_ok=True)
    _write_json(mesh_dir, {"deleted": True, "created": time.time()})


def strip_textures(src: Path, dst: Path) -> Path:
    """A copy of a GLB with only its shape: the same meshes, primitives and faces in the same order,
    so its cleanup still fits, with one plain material, and no images or texture coordinates, so
    nothing of the photos it was textured from. Made again only if src is newer."""
    import numpy as np
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    j, bufs = _read_glb(src)
    blob, views, accessors = bytearray(), [], []

    def accessor(values, kind: str, component: int, target: int, bounds: bool = False) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": values.nbytes, "target": target})
        blob.extend(values.tobytes())
        a = {"bufferView": len(views) - 1, "componentType": component, "count": len(values), "type": kind}
        if bounds:
            a["min"], a["max"] = [float(x) for x in values.min(0)], [float(x) for x in values.max(0)]
        accessors.append(a)
        return len(accessors) - 1

    new = {k: copy.deepcopy(j[k]) for k in ("asset", "scene", "scenes", "nodes") if k in j}
    new["materials"] = [{"name": "untextured", "doubleSided": True,
                         "pbrMetallicRoughness": {"baseColorFactor": [0.72, 0.75, 0.8, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.9}}]
    new["meshes"] = []
    for m in j.get("meshes", []):
        prims = []
        for p in m["primitives"]:
            out = {"attributes": {}, "material": 0, "mode": p.get("mode", 4)}
            for name in ("POSITION", "NORMAL"):
                if name in p["attributes"]:
                    values = np.ascontiguousarray(_accessor(j, bufs, p["attributes"][name]), "<f4")
                    out["attributes"][name] = accessor(values, "VEC3", 5126, 34962, bounds=name == "POSITION")
            if "indices" in p:
                out["indices"] = accessor(np.ascontiguousarray(_accessor(j, bufs, p["indices"]), "<u4"), "SCALAR", 5125, 34963)
            prims.append(out)
        new["meshes"].append({"primitives": prims})
    blob.extend(b"\0" * (-len(blob) % 4))
    new["bufferViews"], new["accessors"], new["buffers"] = views, accessors, [{"byteLength": len(blob)}]
    text = json.dumps(new).encode()
    text += b" " * (-len(text) % 4)
    tmp = dst.with_suffix(".partial")
    with open(tmp, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    tmp.replace(dst)
    return dst


def write_cleaned(mesh_dir: Path) -> Path | None:
    """A GLB without the hidden pieces, using the same texture files; None if nothing is hidden."""
    import numpy as np
    record = load(mesh_dir)
    if not record or record.get("deleted") or not record["removed"]:
        return None
    out = mesh_dir / CLEANED_FILE
    if out.exists():    # any change to the cleanup deletes it
        return out
    j, bufs = _read_glb(mesh_file(mesh_dir))
    if j.get("skins") or j.get("animations"):
        raise ValueError("animated meshes aren't supported")
    labels = np.frombuffer((mesh_dir / FACES_FILE).read_bytes(), {2: "<u2", 4: "<u4"}[record["label_bytes"]])
    keep_piece = np.ones(len(record["pieces"]), bool)
    keep_piece[record["removed"]] = False
    keep = keep_piece[labels]

    new = copy.deepcopy(j)
    blob = bytearray()
    views, accessors = [], []

    def add(data: bytes, target: int | None = None) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            view["target"] = target
        blob.extend(data)
        views.append(view)
        return len(views) - 1

    def add_accessor(values, kind: str, component: int, target: int, bounds: bool = False) -> int:
        a = {"bufferView": add(values.tobytes(), target), "componentType": component, "count": len(values), "type": kind}
        if bounds:
            a["min"], a["max"] = [float(x) for x in values.min(0)], [float(x) for x in values.max(0)]
        accessors.append(a)
        return len(accessors) - 1

    start = 0
    for mi, mesh in enumerate(new["meshes"]):
        kept = []
        for pi, p in enumerate(mesh["primitives"]):
            I = _accessor(j, bufs, j["meshes"][mi]["primitives"][pi]["indices"]).reshape(-1, 3)
            mine = keep[start:start + len(I)]
            start += len(I)
            if not mine.any():
                continue
            used, remapped = np.unique(I[mine].ravel(), return_inverse=True)
            for name, i in list(p["attributes"].items()):
                old = j["accessors"][i]
                values = _accessor(j, bufs, i)[used]
                p["attributes"][name] = add_accessor(values, old["type"], old["componentType"], 34962, bounds=name == "POSITION")
            p["indices"] = add_accessor(remapped.ravel().astype("<u4"), "SCALAR", 5125, 34963)
            kept.append(p)
        mesh["primitives"] = kept
    used_meshes = {}
    meshes = []
    for mi, mesh in enumerate(new["meshes"]):
        if mesh["primitives"]:
            used_meshes[mi] = len(meshes)
            meshes.append(mesh)
    new["meshes"] = meshes
    for node in new.get("nodes", []):
        if "mesh" in node:
            if node["mesh"] in used_meshes:
                node["mesh"] = used_meshes[node["mesh"]]
            else:
                del node["mesh"]
    for image, old in zip(new.get("images", []), j.get("images", [])):   # images inside the file come too
        if "bufferView" in old:
            v = j["bufferViews"][old["bufferView"]]
            start = v.get("byteOffset", 0)
            image["bufferView"] = add(bufs[v.get("buffer", 0)][start:start + v["byteLength"]])
    new["bufferViews"], new["accessors"] = views, accessors
    blob.extend(b"\0" * (-len(blob) % 4))
    new["buffers"] = [{"byteLength": len(blob)}]
    text = json.dumps(new).encode()
    text += b" " * (-len(text) % 4)
    tmp = mesh_dir / (CLEANED_FILE + ".partial")
    with open(tmp, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    tmp.replace(out)
    return out
