"""Texture a mesh again, keeping its shape: from the cameras its reconstruction kept (reconstruction.py), its project's
photos and people masks, and the mesh itself, without placing the photos, densifying or meshing again. About a minute
or two, against ten or more for a whole rebuild; for when how meshes are textured changes, or texturing went wrong.

Each step is the pipeline's own (pipeline.py), from the photos' undistortion on:

  1. the kept model (cameras placed and levelled, as the mesh was made from) out of reconstruction.tar.gz;
  2. COLMAP's image_undistorter on the project's photos, the people masks (with their bodies as the pose model found
     them taken out too, where it has: limbmask.py) moved as the photos were, and the text in them masked too
     (textmask.py), as are the sky (skymask.py) and videos' bars (barmask.py); the undistorted photos then made again
     sharper (undistort.py);
  3. OpenMVS's InterfaceCOLMAP, for a scene of those cameras;
  4. the mesh's faces, read back from its GLB in the same order (its vertices welded again where TextureMesh split them
     along texture seams), as a PLY;
  5. OpenMVS's TextureMesh, as the pipeline runs it.

The new GLB must have the same faces in the same places as the old one. A mesh whose texture is one image keeps their
order too. One whose atlas is split into several images doesn't: TextureMesh orders faces by image, and which face
goes in which changes with the texturing. face_order() matches each new face to its old one by its corners, and the
mesh's cleanup (meshclean.reorder(), the one thing kept by faces' numbers) is put in the new order as it's installed.
Where more faces moved than face_order() allows, but the shape is the same (match(): each face left within SHAPE_MOST
of the mesh's size of one of the other's), each new face takes its nearest old face's piece: a cleanup that's all as
cleanup found it is worked out again, and hand edits are carried so, the mesh as it was kept in CARRIED until they're
kept (keep_carried()) or it's put back (put_back()). Where the shape isn't the same, nothing is changed and NotSame
says so.

It runs where the mesh is (texture_again(), then install()), or on a machine that's sent the mesh's GLB, its kept
reconstruction and its placed photos (remote_job.py --task texture): there collect() gathers what goes back, and
the server checks that (checked()) before install().
"""
from __future__ import annotations

import diagnostics
import glbjson
import json
import re
import shutil
import struct
import time
from pathlib import Path
from typing import Any, Callable, NamedTuple

import barmask
import limbmask
import meshclean
import occlusion
import orientation
import pipeline
import reconstruction
import skymask
import textmask

Log = Callable[[str], None]
GLB = "scene_dense_mesh_texture.glb"
TEXTURE_FILE = "texture.json"   # in work/: how it was textured again (pipeline.texture_record()), for the mesh's record
MATCH_FILE = "match.npz"        # in work/: the match() made where it was textured, sent back with it (sent_match())
TEXTURES = re.compile(r"scene_dense_mesh_texture_\w+\.(?:png|jpe?g)")     # a textured mesh's images, beside its GLB
LACKED = "COLMAP and OpenMVS aren't here"   # why a machine can't texture (available()): not the mesh's failure
MAX_SIDE = 2 * pipeline.MAX_TEXTURE     # the largest texture taken from elsewhere: none is made over pipeline.MAX_TEXTURE


def available() -> bool:
    """Whether the tools texturing needs are here: the slim image machines without a GPU run has neither."""
    return bool(pipeline.COLMAP and pipeline._mvs("InterfaceCOLMAP") and pipeline._mvs("TextureMesh"))


class NotSame(RuntimeError):
    """The mesh textured again doesn't have the old one's faces in the same order and places."""


class Unchanged(RuntimeError):
    """Texturing again would make the mesh's texture as it was made already (same_way()): not done."""


SAME_WAY = ("version", "masked", "text", "sky", "limbs", "max_size", "every", "sharp", "fit")   # pipeline.texture_record()'s


def same_way(old: dict | None, new: dict, images: Path) -> bool:
    """Whether a mesh textured as its record says (old: its inputs.json's "texture") would be textured as new says,
    from the undistorted photos in images/ with their masks: the same pipeline.texture_record() but for bars, where
    old has none and no photo has any (barmask.SHARES beside images/). Vanishing Point Boulder's (Dec 10, 2026): a
    tier's quick look at its videos' first and last frames saw bars in one photo, and 67 min on hal-2 found none, to
    make the texture it had again."""
    if not old or any(old.get(k) != new.get(k) for k in SAME_WAY):
        return False
    if old.get("bars") == new.get("bars"):
        return True
    if old.get("bars"):
        return False
    try:
        shares = json.loads((images.parent / barmask.SHARES).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(shares, dict) and not any(v for v in shares.values())


class Match(NamedTuple):
    """Which old face each face of a mesh textured again is (match())."""
    order: Any = None       # face_order()'s: None for the same order, else which old face each new one is
    near: int = 0           # faces matched by nearness alone, several perhaps to one old face: 0 where each is its own
    moved: float = 0.0      # the farthest any of those moved, as a share of the mesh's size


SHAPE_MOST = 1e-3   # share of the mesh's size (its bounding box's longest side) a face may move, for its shape to be the same (match())
NEAR_MOST = 0.25    # share of its faces that may be matched by nearness alone (match())
CARRIED = "texture-carried"     # a mesh's files as they were before its hand edits were carried by nearness (install())
CARRIED_FILES = ("mesh.glb", meshclean.JSON_FILE, meshclean.FACES_FILE, "inputs.json", "texrepack.json")


UNTEXTURED = "mesh.ply"     # a mesh whose texturing failed when it was made (pipeline's "keeping untextured mesh"): TextureMesh's own input
GB_PER_MFACE = 2.0      # memory TextureMesh takes for each million faces (The Crack V4: 47-49 GB for 25.7M, Dec 4), and
GB_BASE = 2.0           # this much besides (mem_gb())


def source(mesh_dir: Path) -> Path | None:
    """The mesh file a mesh is textured again from: its mesh.glb, or where its texturing failed when it was made, the
    untextured PLY it kept (UNTEXTURED); None if it has neither."""
    for name in ("mesh.glb", UNTEXTURED):
        if (mesh_dir / name).is_file():
            return mesh_dir / name
    return None


def _bounds(glb: Path):
    """A GLB's box, (lowest, highest) corner, from its positions' min and max as its JSON gives them; None if not all do."""
    import numpy as np
    j = glb_json(glb)
    lo, hi = [], []
    for m in j.get("meshes", []):
        for p in m.get("primitives", []):
            a = j["accessors"][p["attributes"]["POSITION"]]
            if "min" not in a or "max" not in a:
                return None
            lo.append(a["min"])
            hi.append(a["max"])
    return (np.min(lo, axis=0), np.max(hi, axis=0)) if lo else None


def faces_count(path: Path) -> int:
    """How many faces a mesh file (a GLB, or a PLY) has, from its header."""
    if path.suffix.lower() == ".ply":
        n = pipeline.ply_faces(path)
        if n is None:
            raise ValueError(f"{path.name}'s header can't be read")
        return n
    return meshclean.faces_in(path)


def mem_gb(faces: int) -> float:
    """The memory a machine must have free to texture a mesh of this many faces (pullwork's mem_gb)."""
    return round(GB_BASE + GB_PER_MFACE * faces / 1e6, 1)


STITCH = 0.15      # border vertices closer than this share of the median edge are one: see faces_of()


def faces_of(glb: Path, mend: bool = True):
    """A GLB's triangles as (welded vertex positions, faces into them), faces in the file's order, vertices split along
    texture seams joined again.

    With mend, also made fit for TextureMesh, which stops with std::out_of_range on what's left otherwise (Spots of
    Time, Alphane and Exodia all did, Nov 28): the GLB's copies of a vertex can be a hair apart (up to about a tenth of
    an edge), leaving cracks, which are stitched (_stitched()), and where faces then meet at a single corner, each fan
    of them gets a copy of it (_fans_apart()). Faces stay as they were, in the same order.
    """
    import numpy as np
    j, bufs = meshclean._read_glb(glb)
    P, I, _ = meshclean._geometry(j, bufs)
    P = np.asarray(P, dtype=np.float32)
    uniq, weld = np.unique(P, axis=0, return_inverse=True)
    V, F = uniq, weld.ravel()[I].astype(np.int64)
    if mend and len(F):
        V, F = _fans_apart(*_stitched(V, F))
    return V, F


def _edges(F, nv: int):
    """Each face's edges as one number each (lower vertex * nv + higher), three a face, in face order."""
    import numpy as np
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    return E[:, 0] * nv + E[:, 1], E


def _stitched(V, F):
    """Cracks closed: vertices on the border (on an edge of a single face) within STITCH of the median edge of another
    border vertex are joined, unless that would bring two corners of a face together, and joins that leave an edge of
    more than two faces are undone. Returns (vertices, faces)."""
    import numpy as np
    nv = len(V)
    key, E = _edges(F, nv)
    _, inv, count = np.unique(key, return_inverse=True, return_counts=True)
    border = np.unique(E[count[inv] == 1].ravel())
    if len(border) < 2:
        return V, F
    gap = STITCH * float(np.median(np.linalg.norm(V[F[:, 1]] - V[F[:, 0]], axis=1)))
    Q = V[border].astype(np.float64)
    cell = np.floor(Q / gap).astype(np.int64)
    span = cell.max(0) - cell.min(0) + 3
    code = lambda c: ((c[:, 0] - cell[:, 0].min() + 1) * span[1] + c[:, 1] - cell[:, 1].min() + 1) * span[2] + c[:, 2] - cell[:, 2].min() + 1  # noqa: E731
    mine = code(cell)
    order = np.argsort(mine, kind="stable")
    sorted_codes = mine[order]
    pairs = []
    for dx in (-1, 0, 1):          # the border vertices in the 27 cells round each one
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                there = code(cell + [dx, dy, dz])
                lo, hi = np.searchsorted(sorted_codes, there, "left"), np.searchsorted(sorted_codes, there, "right")
                n = hi - lo
                a = np.repeat(np.arange(len(Q)), n)
                b = order[np.repeat(lo, n) + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)]
                keep = a < b
                pairs.append(np.c_[a[keep], b[keep]])
    pairs = np.unique(np.vstack(pairs), axis=0)
    d = np.linalg.norm(Q[pairs[:, 0]] - Q[pairs[:, 1]], axis=1)
    close = d <= gap
    pairs = pairs[close][np.argsort(d[close], kind="stable")]       # nearest first
    on = np.zeros(nv, bool)
    on[border] = True
    faces_at: dict[int, set] = {}
    for f in np.flatnonzero(on[F].any(axis=1)):
        for v in F[f]:
            if on[v]:
                faces_at.setdefault(int(v), set()).add(int(f))
    parent = np.arange(nv)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, k in pairs:
        ra, rb = find(border[i]), find(border[k])
        if ra == rb or faces_at[ra] & faces_at[rb]:
            continue
        lo_, hi_ = min(ra, rb), max(ra, rb)
        parent[hi_] = lo_
        faces_at[lo_] = faces_at[lo_] | faces_at.pop(hi_)
    roots = np.array([find(x) for x in range(nv)])
    for _ in range(5):              # joins that left an edge of more than two faces, split again
        key, E = _edges(roots[F], nv)
        _, inv, count = np.unique(key, return_inverse=True, return_counts=True)
        bad = np.unique(E[count[inv] > 2].ravel())
        if not len(bad):
            break
        split = np.isin(roots, bad)
        roots[split] = np.flatnonzero(split)
    used, new = np.unique(roots, return_inverse=True)
    return V[used], new.ravel()[F]


def _fans_apart(V, F):
    """A vertex where faces meet only at it (a bowtie: more than two border edges there) given a copy for each fan of
    faces round it beyond the first. Returns (vertices, faces)."""
    import numpy as np
    nv = len(V)
    key, E = _edges(F, nv)
    _, inv, count = np.unique(key, return_inverse=True, return_counts=True)
    odd = np.bincount(E[count[inv] == 1].ravel(), minlength=nv) > 2
    if not odd.any():
        return V, F
    F = F.copy()
    around: dict[int, list] = {}
    for f in np.flatnonzero(odd[F].any(axis=1)):
        for v in F[f]:
            if odd[v]:
                around.setdefault(int(v), []).append(int(f))
    extra = []
    for v, fs in around.items():
        fan = {f: f for f in fs}

        def find(x):
            while fan[x] != x:
                x = fan[x]
            return x
        by_other: dict[int, list] = {}
        for f in fs:
            for u in F[f]:
                if u != v:
                    by_other.setdefault(int(u), []).append(f)
        for group in by_other.values():     # faces round v that share another corner are in one fan
            for g in group[1:]:
                fan[find(g)] = find(group[0])
        fans: dict[int, list] = {}
        for f in fs:
            fans.setdefault(find(f), []).append(f)
        for faces in list(fans.values())[1:]:
            copy = nv + len(extra)
            extra.append(V[v])
            for f in faces:
                F[f][F[f] == v] = copy
    return np.vstack([V, np.array(extra, V.dtype)]), F


def write_ply(path: Path, verts, faces) -> None:
    """A binary PLY of these vertices and triangles, as ReconstructMesh writes one."""
    import numpy as np
    with open(path, "wb") as f:
        f.write(("ply\nformat binary_little_endian 1.0\n"
                 f"element vertex {len(verts)}\nproperty float x\nproperty float y\nproperty float z\n"
                 f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n").encode())
        f.write(np.asarray(verts, dtype="<f4").tobytes())
        rec = np.zeros(len(faces), dtype=[("n", "u1"), ("v", "<i4", (3,))])
        rec["n"], rec["v"] = 3, faces
        f.write(rec.tobytes())


def _corners(glb: Path):
    """Where each face's three corners are, as the file has them: faces in its order, nothing welded or stitched."""
    import numpy as np
    j, bufs = meshclean._read_glb(glb)
    P, I, _ = meshclean._geometry(j, bufs)
    return np.asarray(P, dtype=np.float32)[I]


def same_faces(old: Path, new: Path, tol: float = 1e-4) -> str | None:
    """Why new's faces aren't old's, in the same order and places; None if they are."""
    import numpy as np
    Co, Cn = _corners(old), _corners(new)
    if len(Co) != len(Cn):
        return f"{len(Cn)} faces, where the mesh had {len(Co)}"
    off = np.abs(Co - Cn).max() if len(Co) else 0.0
    scale = float(np.abs(Co).max()) or 1.0
    return None if off <= tol * scale else f"its faces aren't in the same order or places (up to {off:.3g} apart)"


LAST_MOST = 10          # times face_order()'s tol, how far the last face left may be from the last old one (_last())
MOVED_MOST = 200_000    # faces matched by nearness rather than exactly (face_order()): beyond this many, they aren't the same


def face_order(old: Path, new: Path, tol: float = 1e-4):
    """Which of old's faces each of new's is: None where they're in the same order (each within tol of the mesh's size,
    as same_faces()), else an array, new's face i being old's face order[i].

    Each face is known by its three corners, in their order. Most are where they were to the bit, and are matched by
    those; the rest, where faces_of()'s stitching moved a corner (Muerte por Asfixia: 5,900 of its 2.08M faces), to the
    nearest within tol of the mesh's size, or, for the few left (stitching joins in chains, which moved one corner of a
    big face 0.0042 there, against a tol of 0.0039), within a quarter of the face's shortest edge and nearer than any
    other. Faces in the same place (a doubled face) are told apart by their order.

    Raises:
        NotSame: a face of new's isn't one of old's, or old's aren't each matched once.
    """
    import numpy as np
    Co, Cn = _corners(old), _corners(new)
    if len(Co) != len(Cn):
        raise NotSame(f"not used: textured again, it has {len(Cn)} faces, where the mesh had {len(Co)}")
    n = len(Co)
    if not n:
        return None
    if float(np.abs(Co - Cn).max()) <= tol * (float(np.abs(Co).max()) or 1.0):
        return None
    limit = tol * (float(np.abs(Co).max()) or 1.0)
    order = _exact(Co, Cn)
    left_new, far = np.flatnonzero(order < 0), None
    if len(left_new):
        if len(left_new) > MOVED_MOST:
            raise NotSame(f"not used: textured again, {len(left_new)} of its {n} faces aren't where the mesh's are")
        taken = np.zeros(n, bool)
        taken[order[order >= 0]] = True
        left_old = np.flatnonzero(~taken)
        _nearest(Co, Cn, left_old, left_new, order, limit)
        _farther(Co, Cn, order)
        far = _last(Co, Cn, order, limit)
    if (order < 0).any() or len(np.unique(order)) != n:
        bad = int((order < 0).sum())
        raise NotSame(f"not used: textured again, {bad or 'some'} of its faces aren't the mesh's own"
                      + (f": {far}" if far else ""))
    return order


FARTHER_MOST = 2000     # faces left after _nearest() that _farther() looks at, each against all the old ones left


def _exact(Co, Cn):
    """Which old face each new one is, where its corners are where they were to the bit; -1 for the rest. Faces in the
    same place (a doubled face) are told apart by their order."""
    import numpy as np
    n = len(Co)
    ho, hn = _hashes(Co), _hashes(Cn)
    so, sn = np.argsort(ho, kind="stable"), np.argsort(hn, kind="stable")
    hos, hns = ho[so], hn[sn]
    # within a run of the same hash, the k-th new face to the k-th old one
    occ = np.arange(n) - np.searchsorted(hns, hns, "left")
    start, end = np.searchsorted(hos, hns, "left"), np.searchsorted(hos, hns, "right")
    order = np.full(n, -1, np.int64)
    ok = occ < end - start
    cand = so[np.where(ok, start + occ, 0)]
    ok &= (Co[cand] == Cn[sn]).all(axis=(1, 2))
    order[sn[ok]] = cand[ok]
    return order


def match(old: Path, new: Path, tol: float = 1e-4) -> Match:
    """Which old face each of new's is: face_order()'s, where it finds each; else, where the shape is the same, each new
    face's nearest old one (_near()).

    Raises:
        NotSame: the faces aren't as many, more than NEAR_MOST of them moved, or one of either isn't within SHAPE_MOST
            of the mesh's size of one of the other's.
    """
    try:
        return Match(face_order(old, new, tol))
    except NotSame as e:
        first = e
    Co, Cn = _corners(old), _corners(new)
    if len(Co) != len(Cn) or not len(Co):
        raise first
    try:
        order, near, moved = _near(Co, Cn)
    except NotSame as e:
        raise NotSame(f"{first}; nor by nearness: {str(e).removeprefix('not used: textured again, ')}") from e
    return Match(order, near, moved)


def _near(Co, Cn):
    """Each new face's old one: where its corners are to the bit, else the nearest old face left (by its corners, in
    whichever turn), within SHAPE_MOST of the mesh's size; and each old face left must have a new one as near, so that
    the new mesh covers the whole of the old. (which old face each new one is, how many were matched by nearness, the
    farthest any moved as a share of the size).

    Raises:
        NotSame: more than NEAR_MOST of the faces moved, or one of either has none of the other's near enough.
    """
    import numpy as np
    n = len(Co)
    pts = Co.reshape(-1, 3)
    size = float((pts.max(0) - pts.min(0)).max()) or 1.0
    shape = SHAPE_MOST * size
    order = _exact(Co, Cn)
    left_new = np.flatnonzero(order < 0)
    taken = np.zeros(n, bool)
    taken[order[order >= 0]] = True
    left_old = np.flatnonzero(~taken)
    if len(left_new) > NEAR_MOST * n:
        raise NotSame(f"not used: textured again, {len(left_new)} of its {n} faces moved, more than {NEAR_MOST:.0%}")
    worst = 0.0
    for A, a, B, b, out, what in ((Co, left_old, Cn, left_new, order, "of its faces aren't"),
                                  (Cn, left_new, Co, left_old, np.full(n, -1, np.int64), "of the mesh's faces have none of its")):
        far, off = _nearest_any(A, a, B, b, shape, out)
        if far:
            raise NotSame(f"not used: textured again, {far} {what} within {SHAPE_MOST:g} of the mesh's size ({shape:.3g}) "
                          f"of the other's: the shape changed ({off})")
        worst = max(worst, off)
    return order, int(len(left_new)), worst / size


def _nearest_any(A, a, B, b, most: float, out):
    """For each face b of B, the nearest face a of A (by their corners, in whichever turn, the farthest of the three),
    into out[b] where it's within most. (how many had none so near, the farthest that had: a distance, or where some
    had none, what the farthest of those was)."""
    import numpy as np
    if not len(b):
        return 0, 0.0
    cell = max(most, 1e-12)
    keys = np.floor(A[a].mean(1) / cell).astype(np.int64)
    grid: dict[tuple, list[int]] = {}
    for i, k in zip(a.tolist(), map(tuple, keys.tolist())):
        grid.setdefault(k, []).append(i)
    steps = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1)]
    turns = ([0, 1, 2], [1, 2, 0], [2, 0, 1])
    far, worst, worst_far = 0, 0.0, 0.0
    for i, k in zip(b.tolist(), map(tuple, np.floor(B[b].mean(1) / cell).astype(np.int64).tolist())):
        cands = [j for d in steps for j in grid.get((k[0] + d[0], k[1] + d[1], k[2] + d[2]), ())]
        if not cands:
            far += 1
            worst_far = np.inf
            continue
        C = A[cands]
        off = np.min([np.abs(C[:, t] - B[i]).max(axis=(1, 2)) for t in turns], axis=0)
        best = int(np.argmin(off))
        if off[best] <= most:
            out[i] = cands[best]
            worst = max(worst, float(off[best]))
        else:
            far += 1
            worst_far = max(worst_far, float(off[best]))
    if far:
        return far, ("some with none near at all" if worst_far == np.inf else f"the farthest {worst_far:.3g} away")
    return 0, worst


def _farther(Co, Cn, order) -> None:
    """Match the new faces _nearest() left (into order) to the old ones left: each to the nearest, where that's within
    a quarter of the old face's shortest edge and every other is at least twice as far."""
    import numpy as np
    left_new = np.flatnonzero(order < 0)
    if not len(left_new) or len(left_new) > FARTHER_MOST:
        return
    taken = np.zeros(len(Co), bool)
    taken[order[order >= 0]] = True
    left_old = np.flatnonzero(~taken)
    if not len(left_old):
        return
    for i in left_new:
        off = np.abs(Co[left_old] - Cn[i]).max(axis=(1, 2))
        k = np.argsort(off)[:2]
        j = int(left_old[k[0]])
        edges = np.linalg.norm(Co[j] - Co[j][[1, 2, 0]], axis=1)
        if off[k[0]] <= 0.25 * float(edges.min()) and (len(k) < 2 or off[k[1]] >= 2 * off[k[0]]):
            order[i] = j
            left_old = left_old[left_old != j]
            if not len(left_old):
                return


def _last(Co, Cn, order, limit: float) -> str | None:
    """Match the one new face _farther() left (into order) to the one old face left, where that's all that's left of
    either: within LAST_MOST times limit, and nearer as it is than with its corners turned. For one moved further than
    _farther() allows, as a sliver's corner moved by stitching would be (The Big Slamm: 1 of its 2.99M faces, Dec 1,
    why not known). Otherwise how far it was, for NotSame to say."""
    import numpy as np
    left_new = np.flatnonzero(order < 0)
    if len(left_new) != 1:
        return None
    taken = np.zeros(len(Co), bool)
    taken[order[order >= 0]] = True
    left_old = np.flatnonzero(~taken)
    if len(left_old) != 1:
        return None
    i, j = int(left_new[0]), int(left_old[0])
    off = float(np.abs(Co[j] - Cn[i]).max())
    turned = min(float(np.abs(Co[j][r] - Cn[i]).max()) for r in ([1, 2, 0], [2, 0, 1]))
    if off <= LAST_MOST * limit and off < turned:
        order[i] = j
        return None
    edges = np.linalg.norm(Co[j] - Co[j][[1, 2, 0]], axis=1)
    return f"the one left is {off:.3g} from the one old face left (edges {edges.min():.3g} to {edges.max():.3g}, tol {limit:.3g})"


def _hashes(C):
    """A 64-bit number for each face's nine coordinates, as their bits."""
    import numpy as np
    bits = np.ascontiguousarray(C, dtype="<f4").reshape(len(C), 9).view("<u4").astype(np.uint64)
    h = np.full(len(C), np.uint64(1469598103934665603))
    with np.errstate(over="ignore"):
        for k in range(9):
            h = (h ^ bits[:, k]) * np.uint64(1099511628211)
            h ^= h >> np.uint64(29)
    return h


def _nearest(Co, Cn, left_old, left_new, order, limit: float) -> None:
    """Match the new faces left_new to the old ones left_old (into order) whose corners are each within limit of
    theirs, the nearest first; one with none is left at -1."""
    import numpy as np
    if not len(left_old):
        return
    cell = max(limit, 1e-12) * 2
    key = lambda c: tuple(np.floor(c / cell).astype(np.int64))  # noqa: E731
    grid: dict[tuple, list[int]] = {}
    for i in left_old:
        grid.setdefault(key(Co[i].mean(0)), []).append(int(i))
    free = set(int(i) for i in left_old)
    steps = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)]
    for i in left_new:
        k = key(Cn[i].mean(0))
        cands = [j for d in steps for j in grid.get((k[0] + d[0], k[1] + d[1], k[2] + d[2]), ()) if j in free]
        if not cands:
            continue
        off = np.abs(Co[cands] - Cn[i]).max(axis=(1, 2))
        best = int(np.argmin(off))
        if off[best] <= limit:
            order[i] = cands[best]
            free.discard(cands[best])


Progress = Callable[[str, float], None]
STEPS = {"undistort": (0.05, 0.3), "masks": (0.3, 0.35), "import": (0.35, 0.4), "sharpen": (0.4, 0.45),
         "texture": (0.45, 0.97)}   # each step's share


def _watch(step: str, progress: Progress | None):
    """A tool's output lines to progress(step, fraction of the whole), from its own counts where it gives them."""
    import re
    lo, hi = STEPS[step]

    def on(line: str) -> None:
        if not progress:
            return
        m = re.search(r"Undistorting image \[(\d+)/(\d+)\]", line)
        if m:
            return progress(step, lo + (hi - lo) * int(m[1]) / max(int(m[2]), 1))
        for rx, a, b, *weigh in pipeline.TEXTURE_PHASES:
            m = re.search(rx, line)
            if m:
                within = float(m[1]) / 100 if m.groups() else 1.0
                within = pipeline._packed(within) if weigh == ["packed"] else within
                return progress(step, lo + (hi - lo) * (a + (b - a) * within))
    return on


class Prepared(NamedTuple):
    """What prepare() made in its work/: TextureMesh's scene and mesh there, its arguments after its input, output and
    work folder, and for the mesh's record how it was masked."""
    scene: str
    mesh: str
    args: list[str]
    mask_args: list[str]
    limbs: int | None
    fit: bool = False     # its photos held to pipeline.FIT_SIDE whatever their size (prepare()'s fit)


def texture_again(mesh_dir: Path, photos: Path, masks: Path | None, work: Path, log: Log, use_gpu: bool = False,
                  progress: Progress | None = None, was: dict | None = None) -> Path:
    """Texture mesh_dir's mesh.glb again in work/ (made empty first), from its kept reconstruction, the project's photos
    and its people masks (<photo name>.png, or None), with its people's bodies taken out too where mesh_dir has their
    poses (limbmask.FILE); the new GLB, its textures beside it. Raises RuntimeError if what's
    needed isn't there or a step fails, NotSame if the faces didn't stay as they were. progress(step, fraction): how far
    it is, from 0 to 1 of the whole. was: how its texture was made (its inputs.json's "texture"), to raise Unchanged,
    before TextureMesh, where it would be made so again (same_way()): for a tier's, asked for by what a quick look
    said its masks would gain."""
    dense, no_fit = work / "dense", []

    def noting(line: str) -> None:
        if pipeline.NO_FIT in line:
            no_fit.append(line)
        log(line)
    for fit in (False, True):
        p = prepare(mesh_dir, photos, masks, work, log, use_gpu, progress, fit)
        if was and not fit and source(mesh_dir).suffix.lower() == ".glb":
            now = pipeline.texture_record(dense / "images", p.mask_args, p.limbs if p.mask_args else None, p.fit)
            if same_way(was, now, dense / "images"):
                raise Unchanged("its texture would be made as it was already: the same photos, masks and settings")
        if progress:
            progress("texture", STEPS["texture"][0])
        try:
            pipeline._run([pipeline._mvs("TextureMesh"), p.scene, "-m", p.mesh, "-o", "scene_dense_mesh_texture.mvs",
                           "-w", str(work), *p.args], work, noting, _watch("texture", progress))
            break
        except diagnostics.ToolFailed:
            if fit or not no_fit or not pipeline.undistort_fit(work / "kept" / "model", always=True):
                raise
            log(f"texture: a patch as large as one of its photos fits no texture of {pipeline.MAX_TEXTURE} px: textured again "
                f"from its photos held to {pipeline.FIT_SIDE} px a side")
    new = work / GLB
    if not new.is_file():
        raise RuntimeError("TextureMesh made no GLB")
    pipeline.plain_glb(new)
    (work / TEXTURE_FILE).write_text(json.dumps(pipeline.texture_record(dense / "images", p.mask_args, p.limbs if p.mask_args else None, p.fit)))
    if progress:
        progress("check", 0.98)
    m = shape_match(mesh_dir, new)     # the same faces, in whatever order, or the same shape (the server matches them again as it takes them)
    save_match(work / MATCH_FILE, m)
    return new


def save_match(path: Path, m: Match) -> None:
    """A match() kept, for a server that can't read the mesh whole to match it itself (sent_match())."""
    import numpy as np
    order = np.zeros(0, "<u4") if m.order is None else np.asarray(m.order, "<u4")
    np.savez_compressed(path, order=order, reordered=np.array(m.order is not None), near=np.array(int(m.near)), moved=np.array(float(m.moved)))


def sent_match(mesh_dir: Path, new: Path, path: Path, why: str) -> Match:
    """The match() a machine made of a mesh textured again there, against the same mesh.glb as this one's (the
    server checks that it hasn't changed since), for a mesh too big to read whole here (why: meshclean.room()'s):
    taken where it fits, for as many faces as both have, each new face one of the old ones; the new mesh's bounds
    must be the old one's, within SHAPE_MOST of its size. Vanishing Point Boulder's 35M faces, textured again on
    hal-2 in 67 min, were thrown away for want of it (Dec 10, 2026).

    Raises:
        NotSame: none was sent, or it doesn't fit.
    """
    import numpy as np
    old = mesh_dir / "mesh.glb"
    if not path.is_file():
        raise NotSame(f"not used: too big to match to the mesh's faces here, to carry its cleanup, and no match came with it ({why})")
    try:
        with np.load(path) as z:
            order, reordered, near, moved = z["order"], bool(z["reordered"]), int(z["near"]), float(z["moved"])
    except (OSError, ValueError, KeyError) as e:
        raise NotSame(f"not used: the match that came with it can't be read ({type(e).__name__}: {e})") from e
    had, faces = meshclean.faces_in(old), meshclean.faces_in(new)
    if had != faces:
        raise NotSame(f"not used: textured again, it has {faces} faces, where the mesh had {had}")
    if reordered and (len(order) != faces or (faces and int(order.max()) >= had)):
        raise NotSame("not used: the match that came with it doesn't fit the mesh's faces")
    if not reordered and near:
        raise NotSame("not used: the match that came with it says faces moved, but not where to")
    if not 0 <= near <= NEAR_MOST * faces or not 0 <= moved <= SHAPE_MOST:
        raise NotSame(f"not used: the match that came with it moved {near} faces, by {moved:.3g} of its size")
    box_old, box_new = _bounds(old), _bounds(new)
    if box_old is None or box_new is None:
        raise NotSame(f"not used: too big to match here ({why}), and its bounds aren't given")
    size = float(np.max(box_old[1] - box_old[0]))
    off = float(np.abs(np.r_[box_new[0] - box_old[0], box_new[1] - box_old[1]]).max())
    if off > SHAPE_MOST * size:
        raise NotSame(f"not used: textured again, its bounds are {off:.3g} from the mesh's, over {SHAPE_MOST:g} of its size")
    return Match(order.astype(np.int64) if reordered else None, near, moved)


UNTEXTURED_OFF = 0.01   # share of an untextured mesh's faces its first texture may have more or fewer of (shape_match())


def shape_match(mesh_dir: Path, new: Path, sent: Path | None = None) -> Match:
    """match() of a mesh textured again against its own mesh.glb; for one that had only its untextured PLY (source()),
    which has no cleanup or hand edits to carry, only that it has as many faces, within UNTEXTURED_OFF. A GLB too big
    for both to be read whole here (meshclean.room()) is matched so only if it has no cleanup either, and its bounds
    are the mesh's, within SHAPE_MOST of its size; or, with sent (MATCH_FILE: one a machine made), so (sent_match()).

    Raises:
        NotSame: as match(), or for a PLY, it hasn't as many faces; or too big to match here, with a cleanup.
    """
    old = source(mesh_dir)
    if old is None or old.suffix.lower() == ".glb":
        old, faces = mesh_dir / "mesh.glb", meshclean.faces_in(new)
        # both meshes read whole: on Dec 8, 2026 Vanishing Point Boulder's (28M faces) would have run the 3.7 GB server out
        # of memory at every restart, its result held to be checked again after each (pullwork's hold)
        why = meshclean.room(old.stat().st_size + new.stat().st_size + 2 * faces * meshclean.BYTES_PER_FACE, faces)
        if not why:
            return match(old, new)
        if sent is not None:
            return sent_match(mesh_dir, new, sent, why)
        if meshclean.load(mesh_dir) is not None:
            raise NotSame(f"not used: too big to match to the mesh's faces here, to carry its cleanup ({why})")
        # no cleanup or hand edits to carry, so its faces' order needn't be known: as many, in the same box, as a PLY's
        had, box_old, box_new = meshclean.faces_in(old), _bounds(old), _bounds(new)
        if abs(faces - had) > UNTEXTURED_OFF * had:
            raise NotSame(f"not used: textured again, it has {faces} faces, where the mesh had {had}")
        if box_old is None or box_new is None:
            raise NotSame(f"not used: too big to match here ({why}), and its bounds aren't given")
        import numpy as np
        size = float(np.max(box_old[1] - box_old[0]))
        off = float(np.abs(np.r_[box_new[0] - box_old[0], box_new[1] - box_old[1]]).max())
        if off > SHAPE_MOST * size:
            raise NotSame(f"not used: textured again, its bounds are {off:.3g} from the mesh's, over {SHAPE_MOST:g} of its size")
        return Match()
    had, got = faces_count(old), meshclean.faces_in(new)
    if not had or abs(got - had) > UNTEXTURED_OFF * had:
        raise NotSame(f"not used: textured, it has {got} faces, where the untextured mesh had {had}")
    return Match()


def prepare(mesh_dir: Path, photos: Path, masks: Path | None, work: Path, log: Log, use_gpu: bool = False,
            progress: Progress | None = None, fit: bool = False) -> Prepared:
    """Every step of texture_again() before TextureMesh, in work/ (made empty first): the scene and mesh it textures,
    and its arguments; also for timing TextureMesh alone on any mesh (remote_job.py's texture tests). fit: its photos
    held to pipeline.FIT_SIDE whatever their size (pipeline.undistort_fit()'s always). Raises as texture_again() does."""
    say = progress or (lambda step, frac: None)
    say("cameras", 0.0)
    old = source(mesh_dir)
    if old is None:
        raise RuntimeError("it has no mesh file (mesh.glb, or the untextured mesh.ply) to texture")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    if reconstruction.unpack(mesh_dir, work / "kept") is None:
        raise RuntimeError("its reconstruction wasn't kept, so its cameras aren't known")
    model, dense = work / "kept" / "model", work / "dense"
    wanted = {c["name"] for c in orientation.read_cameras(model)}
    missing = sorted(n for n in wanted if not (photos / n).is_file())
    if missing:
        raise RuntimeError(f"{len(missing)} of its {len(wanted)} placed photos aren't in its project "
                           f"({', '.join(missing[:3])}{'...' if len(missing) > 3 else ''})")

    log(f"== texture again: {len(wanted)} placed photos")
    say("undistort", STEPS["undistort"][0])
    pipeline._run([pipeline.COLMAP, "image_undistorter", "--image_path", str(photos), "--input_path", str(model),
                   "--output_path", str(dense), "--output_type", "COLMAP", *pipeline.undistort_fit(model, fit)], work, log,
                  _watch("undistort", progress))
    mask_args, limbs = [], None
    say("masks", STEPS["masks"][0])
    if masks and masks.is_dir() and (mesh_dir / limbmask.FILE).exists():
        try:        # climbers' limbs, feet and hands, which the people masker misses, taken out too
            n = limbmask.combine(masks, mesh_dir / limbmask.FILE, work / "masks-limbs")
            masks, limbs = work / "masks-limbs", limbmask.VERSION
            log(f"limbs: {n} photos' masks take more of their people in")
        except Exception as e:      # noqa: BLE001 - textured with the masker's alone
            log(f"limbs: failed ({type(e).__name__}: {e}); textured with the people masks as they are")
    if masks and masks.is_dir():
        name_for = lambda f: f"{f.stem}.mask.png"  # noqa: E731
        try:
            left = occlusion.warp_masks(masks, orientation.read_cameras(model), orientation.read_cameras(dense / "sparse"),
                                        dense / "images", name_for, log)
            if left:
                with pipeline._gpu_turn("occlusion", log, use_gpu):
                    occlusion.write_masks(dense / "images", dense / "images", name_for, log, gpu=use_gpu)
            mask_args = ["--ignore-mask-label", "0"]
        except Exception as e:      # noqa: BLE001 - as the pipeline: textured without them
            log(f"occlusion: failed ({type(e).__name__}: {e}); texturing without the people masks")
    mask_args = textmask.for_texturing(dense / "images", mask_args, log)
    mask_args = skymask.for_texturing(dense / "images", mask_args, log)
    mask_args = barmask.for_texturing(dense / "images", mask_args, log)
    say("import", STEPS["import"][0])
    pipeline.import_scene(dense, work, log)     # tidied and tried again where it can't take a camera (613617c81fe7, Dec 2)

    if old.suffix.lower() == ".ply":    # TextureMesh's own input when it was made, as it was
        shutil.copyfile(old, work / "mesh.ply")
        n = faces_count(old)
        log(f"the mesh: {n} faces, untextured until now")
    else:
        verts, faces = faces_of(old)
        write_ply(work / "mesh.ply", verts, faces)
        n = len(faces)
        log(f"the mesh: {n} faces, {len(verts)} vertices")
    args = pipeline.texture_args(work, dense / "images", mask_args, log, n)
    say("sharpen", STEPS["sharpen"][0])
    pipeline.sharper_photos(work, photos, model, dense, args, log)
    return Prepared("scene.mvs", "mesh.ply", args, mask_args, limbs, fit)


def collect(new: Path, out: Path) -> list[str]:
    """Copy a mesh textured again (texture_again()'s GLB), its textures and how it was textured (TEXTURE_FILE) into
    out/, for a machine to send back; their names."""
    out.mkdir(parents=True, exist_ok=True)
    made = [new, *(f for f in sorted(new.parent.iterdir()) if f.is_file() and (TEXTURES.fullmatch(f.name) or f.name in (TEXTURE_FILE, MATCH_FILE)))]
    for f in made:
        shutil.copyfile(f, out / f.name)
    return [f.name for f in made]


def glb_json(path: Path) -> dict:
    """A GLB's JSON alone, without reading its geometry: the server can't hold that of a big mesh (Vanishing Point
    Boulder's 28M faces, Dec 8), as checked() once read it."""
    with open(path, "rb") as f:
        magic, _, _ = struct.unpack("<III", f.read(12))
        if magic != 0x46546C67:
            raise ValueError("not a GLB file")
        n, _ = struct.unpack("<II", f.read(8))
        return glbjson.load(f, n)


def checked(mesh_dir: Path, out: Path) -> Path:
    """What a machine sent back of a mesh textured again there (collect()'s out/), looked at before it's put in place
    (install()); the new GLB.

    Raises:
        RuntimeError: its GLB or record isn't there, the GLB's images aren't the textures beside it, or one isn't a
            picture a texture could be.
        NotSame: its faces aren't the mesh's own, in the same places, nor its shape the same (match()).

    Returns:
        (the new GLB, match()'s).
    """
    from PIL import Image
    new = out / GLB
    if not new.is_file():
        raise RuntimeError("what came back has no mesh")
    try:
        record = json.loads((out / TEXTURE_FILE).read_text())
        uris = [i.get("uri") for i in glb_json(new).get("images", [])]
    except (OSError, ValueError, AttributeError, TypeError) as e:
        raise RuntimeError(f"what came back can't be read ({type(e).__name__}: {e})") from e
    if not isinstance(record, dict) or not isinstance(record.get("version"), int) or len(json.dumps(record)) > 4096:
        raise RuntimeError("what came back doesn't say how it was textured")
    there = sorted(f.name for f in out.iterdir() if f.is_file() and TEXTURES.fullmatch(f.name))
    if not uris or sorted(str(u) for u in uris) != there:
        raise RuntimeError(f"what came back isn't a mesh and its textures (its images: {uris}; beside it: {there})")
    for name in there:
        try:
            with Image.open(out / name) as im:
                if im.format not in ("PNG", "JPEG") or not 1 <= im.width <= MAX_SIDE or not 1 <= im.height <= MAX_SIDE:
                    raise ValueError(f"a {im.format} of {im.width} by {im.height}")
                im.verify()
        except Exception as e:  # noqa: BLE001 - whatever Pillow makes of it
            raise RuntimeError(f"a texture that came back isn't a picture a texture could be ({name}: {e})") from e
    return new, shape_match(mesh_dir, new, out / MATCH_FILE)


def install(mesh_dir: Path, new: Path, log: Log, order=None) -> bool:
    """Put a mesh textured again (texture_again()) in place of the mesh's own: mesh.glb and its textures, the old ones
    kept in texture-before/ (the last ones only, with the cleanup's faces as they were; for a mesh that had only its
    untextured PLY, that PLY, moved there: the caller names the mesh's file anew). With order (match()'s, or
    face_order()'s), its faces came back in another order, and its cleanup is put in that order (meshclean.reorder()).
    Where some were matched only by nearness, a cleanup as cleanup found it is worked out again (meshclean.clean()),
    and one edited by hand is carried by nearness, the mesh as it was kept in CARRIED (the first such only) to put back
    (put_back()). Whether hand edits were carried so."""
    m = order if isinstance(order, Match) else Match(order)
    record = meshclean.load(mesh_dir)
    summary = meshclean.summary(record) if record and not record.get("deleted") else None
    carry = bool(m.near and summary and summary["edited"])
    if carry and not (mesh_dir / CARRIED / "mesh.glb").is_file():
        _keep(mesh_dir)
    before = mesh_dir / "texture-before"
    if before.exists():
        shutil.rmtree(before)
    before.mkdir()
    untextured = mesh_dir / UNTEXTURED if not (mesh_dir / "mesh.glb").is_file() else None
    for f in [mesh_dir / "mesh.glb", mesh_dir / meshclean.FACES_FILE, *mesh_dir.glob("scene_dense_mesh_texture_*")]:
        if f.is_file():
            shutil.copy2(f, before / f.name)
    if untextured and untextured.is_file():     # moved, not copied: it can be most of a GB
        untextured.replace(before / untextured.name)
    for f in [*mesh_dir.glob("scene_dense_mesh_texture_*"), *(mesh_dir / "smaller").glob("scene_dense_mesh_texture_*")]:
        f.unlink()      # the shrunk copies too (shrink_texture() makes only those missing)
    for f in new.parent.glob("scene_dense_mesh_texture_*"):
        if f.suffix.lower() in (".png", ".jpg", ".jpeg"):
            shutil.copyfile(f, mesh_dir / f.name)
    tmp = mesh_dir / "mesh.glb.new"
    shutil.copyfile(new, tmp)
    staged = meshclean.reorder_staged(mesh_dir, m.order) if m.order is not None else None    # written before the swap
    tmp.replace(mesh_dir / "mesh.glb")
    if staged:
        meshclean.reorder_finish(mesh_dir, staged, _primitive_faces(mesh_dir / "mesh.glb"), m.order)
    if m.near and summary and not carry:
        if meshclean.too_big(mesh_dir / "mesh.glb"):     # too big to work out here: its pieces carried to the nearest faces
            log("too big to work its cleanup out again here: its pieces carried to the nearest faces instead")
        else:
            meshclean.clean(mesh_dir, log, force=True)
    (before / "info.json").write_text(json.dumps({"why": "textured again (textureagain.py)", "reordered": m.order is not None,
                                                  "near": m.near, "moved": m.moved, "carried": carry, "untextured": bool(untextured)}))
    log(("textured: the mesh had no texture, and has one now; its untextured mesh.ply kept in texture-before/" if untextured else
         "textured again: the mesh's texture replaced, the old one kept in texture-before/")
        + ("; its faces came back in another order, and its cleanup was put in that order" if m.order is not None and not m.near else "")
        + (f"; {m.near:,} of its faces had moved (by {m.moved:.2g} of its size at most), the shape the same: "
           + ("its hand edits carried to the nearest faces, the mesh as it was kept in texture-carried/ to put back" if carry
              else "its cleanup worked out again" if summary else "it had no cleanup") if m.near else ""))
    return carry


def _keep(mesh_dir: Path) -> None:
    """Copy what putting a mesh back (put_back()) needs into CARRIED: its GLB, textures, cleanup (with what's kept
    to undo or put back), inputs and textures' packing record."""
    kept = mesh_dir / CARRIED
    if kept.exists():
        shutil.rmtree(kept)
    tmp = mesh_dir / (CARRIED + ".partial")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    for f in [*(mesh_dir / n for n in CARRIED_FILES), *mesh_dir.glob("scene_dense_mesh_texture_*")]:
        if f.is_file():
            shutil.copy2(f, tmp / f.name)
    for d in (meshclean.UNDO_DIR, meshclean.HISTORY_DIR):
        if (mesh_dir / d).is_dir():
            shutil.copytree(mesh_dir / d, tmp / d)
    tmp.rename(kept)


def carried(mesh_dir: Path) -> dict | None:
    """Whether a mesh's hand edits were carried by nearness to a new texture, not yet kept or put back: {near, moved,
    at}, or None."""
    kept = mesh_dir / CARRIED
    if not (kept / "mesh.glb").is_file():
        return None
    try:
        info = json.loads((mesh_dir / "texture-before" / "info.json").read_text())
    except (OSError, ValueError):
        info = {}
    return {"near": info.get("near"), "moved": info.get("moved"), "at": kept.stat().st_mtime}


def keep_carried(mesh_dir: Path) -> None:
    """Keep a mesh's hand edits as they were carried (install()): what was kept to put back is deleted."""
    if not carried(mesh_dir):
        raise ValueError("it has nothing kept to put back")
    shutil.rmtree(mesh_dir / CARRIED)


def put_back(mesh_dir: Path, log: Log) -> None:
    """Put a mesh whose hand edits were carried by nearness (install()) back as it was before: its GLB, textures,
    cleanup (and what's kept to undo it or put it back), inputs and textures' packing record. Hand edits made since are
    lost with them."""
    kept = mesh_dir / CARRIED
    if not carried(mesh_dir):
        raise ValueError("it has nothing kept to put back")
    for f in [*mesh_dir.glob("scene_dense_mesh_texture_*"), *(mesh_dir / "smaller").glob("scene_dense_mesh_texture_*")]:
        f.unlink()
    for n in CARRIED_FILES[1:]:
        if (kept / n).is_file():
            shutil.copyfile(kept / n, mesh_dir / n)
        else:
            (mesh_dir / n).unlink(missing_ok=True)
    for f in kept.glob("scene_dense_mesh_texture_*"):
        shutil.copyfile(f, mesh_dir / f.name)
    for d in (meshclean.UNDO_DIR, meshclean.HISTORY_DIR):
        if (mesh_dir / d).exists():
            shutil.rmtree(mesh_dir / d)
        if (kept / d).is_dir():
            shutil.copytree(kept / d, mesh_dir / d)
    (mesh_dir / meshclean.CLEANED_FILE).unlink(missing_ok=True)
    tmp = mesh_dir / "mesh.glb.new"
    shutil.copyfile(kept / "mesh.glb", tmp)
    tmp.replace(mesh_dir / "mesh.glb")
    shutil.rmtree(kept)
    log(f"-- {time.strftime('%Y-%m-%d %H:%M')}: put back as it was before it was textured again, with its hand edits as they were")


def _primitive_faces(glb: Path) -> list[dict]:
    """A GLB's primitives and their faces, as meshclean's record keeps them: from its JSON alone, as a server can't read
    a big mesh's geometry (meshclean._geometry()'s counts)."""
    j = glb_json(glb)
    out = []
    for mi, pi, p in meshclean._primitives(j):
        if p.get("mode", 4) != 4 or "indices" not in p:
            raise ValueError("only indexed triangles are supported")
        out.append({"mesh": mi, "primitive": pi, "faces": j["accessors"][p["indices"]]["count"] // 3})
    return out

