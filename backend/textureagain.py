"""Texture a mesh again, keeping its shape: from the cameras its reconstruction kept (reconstruction.py), its project's
photos and people masks, and the mesh itself, without placing the photos, densifying or meshing again. About a minute
or two, against ten or more for a whole rebuild; for when how meshes are textured changes, or texturing went wrong.

Each step is the pipeline's own (pipeline.py), from the photos' undistortion on:

  1. the kept model (cameras placed and levelled, as the mesh was made from) out of reconstruction.tar.gz;
  2. COLMAP's image_undistorter on the project's photos, the people masks moved as the photos were, and the text in
     them masked too (textmask.py); the undistorted photos then made again sharper (undistort.py);
  3. OpenMVS's InterfaceCOLMAP, for a scene of those cameras;
  4. the mesh's faces, read back from its GLB in the same order (its vertices welded again where TextureMesh split them
     along texture seams), as a PLY;
  5. OpenMVS's TextureMesh, as the pipeline runs it.

The new GLB must have the same faces in the same places as the old one. A mesh whose texture is one image keeps their
order too. One whose atlas is split into several images doesn't: TextureMesh orders faces by image, and which face
goes in which changes with the texturing. face_order() matches each new face to its old one by its corners, and the
mesh's cleanup (meshclean.reorder(), the one thing kept by faces' numbers) is put in the new order as it's installed.
Where the faces aren't the old ones, nothing is changed and NotSame says so.

It runs where the mesh is (texture_again(), then install()), or on a machine that's sent the mesh's GLB, its kept
reconstruction and its placed photos (remote_job.py --task texture): there collect() gathers what goes back, and
the server checks that (checked()) before install().
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Callable

import meshclean
import occlusion
import orientation
import pipeline
import reconstruction
import textmask

Log = Callable[[str], None]
GLB = "scene_dense_mesh_texture.glb"
TEXTURE_FILE = "texture.json"   # in work/: how it was textured again (pipeline.texture_record()), for the mesh's record
TEXTURES = re.compile(r"scene_dense_mesh_texture_\w+\.(?:png|jpe?g)")     # a textured mesh's images, beside its GLB
LACKED = "COLMAP and OpenMVS aren't here"   # why a machine can't texture (available()): not the mesh's failure
MAX_SIDE = 2 * pipeline.MAX_TEXTURE     # the largest texture taken from elsewhere: none is made over pipeline.MAX_TEXTURE


def available() -> bool:
    """Whether the tools texturing needs are here: the slim image machines without a GPU run has neither."""
    return bool(pipeline.COLMAP and pipeline._mvs("InterfaceCOLMAP") and pipeline._mvs("TextureMesh"))


class NotSame(RuntimeError):
    """The mesh textured again doesn't have the old one's faces in the same order and places."""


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
        m = re.search(r"Initialized views \d+ \(([\d.]+)%", line)
        if m:
            return progress(step, lo + (hi - lo) * 0.4 * float(m[1]) / 100)
        if "Assigning the best view" in line:
            return progress(step, lo + (hi - lo) * 0.6)
        if "Generating texture atlas" in line:
            return progress(step, lo + (hi - lo) * 0.95)
    return on


def texture_again(mesh_dir: Path, photos: Path, masks: Path | None, work: Path, log: Log, use_gpu: bool = False,
                  progress: Progress | None = None) -> Path:
    """Texture mesh_dir's mesh.glb again in work/ (made empty first), from its kept reconstruction, the project's photos
    and its people masks (<photo name>.png, or None); the new GLB, its textures beside it. Raises RuntimeError if what's
    needed isn't there or a step fails, NotSame if the faces didn't stay as they were. progress(step, fraction): how far
    it is, from 0 to 1 of the whole."""
    say = progress or (lambda step, frac: None)
    say("cameras", 0.0)
    old = mesh_dir / "mesh.glb"
    if not old.is_file():
        raise RuntimeError("only a mesh made as a GLB can be textured again")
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
                   "--output_path", str(dense), "--output_type", "COLMAP"], work, log, _watch("undistort", progress))
    mask_args = []
    say("masks", STEPS["masks"][0])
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
    say("import", STEPS["import"][0])
    pipeline._run([pipeline._mvs("InterfaceCOLMAP"), "-i", str(dense), "-o", "scene.mvs", "--image-folder", str(dense / "images"),
                   "-w", str(work)], work, log)

    verts, faces = faces_of(old)
    write_ply(work / "mesh.ply", verts, faces)
    log(f"the mesh: {len(faces)} faces, {len(verts)} vertices")
    args = pipeline.texture_args(work, dense / "images", mask_args, log)
    say("sharpen", STEPS["sharpen"][0])
    pipeline.sharper_photos(work, photos, model, dense, args, log)
    say("texture", STEPS["texture"][0])
    pipeline._run([pipeline._mvs("TextureMesh"), "scene.mvs", "-m", "mesh.ply", "-o", "scene_dense_mesh_texture.mvs",
                   "-w", str(work), *args], work, log, _watch("texture", progress))
    new = work / GLB
    if not new.is_file():
        raise RuntimeError("TextureMesh made no GLB")
    (work / TEXTURE_FILE).write_text(json.dumps(pipeline.texture_record(dense / "images", mask_args)))
    say("check", 0.98)
    face_order(old, new)      # the same faces, in whatever order (the server matches them again as it takes them)
    return new


def collect(new: Path, out: Path) -> list[str]:
    """Copy a mesh textured again (texture_again()'s GLB), its textures and how it was textured (TEXTURE_FILE) into
    out/, for a machine to send back; their names."""
    out.mkdir(parents=True, exist_ok=True)
    made = [new, *(f for f in sorted(new.parent.iterdir()) if f.is_file() and (TEXTURES.fullmatch(f.name) or f.name == TEXTURE_FILE))]
    for f in made:
        shutil.copyfile(f, out / f.name)
    return [f.name for f in made]


def checked(mesh_dir: Path, out: Path) -> Path:
    """What a machine sent back of a mesh textured again there (collect()'s out/), looked at before it's put in place
    (install()); the new GLB.

    Raises:
        RuntimeError: its GLB or record isn't there, the GLB's images aren't the textures beside it, or one isn't a
            picture a texture could be.
        NotSame: its faces aren't the mesh's own, in the same places (face_order()).

    Returns:
        (the new GLB, face_order()'s: None for its faces in the same order, else which old face each new one is).
    """
    from PIL import Image
    new = out / GLB
    if not new.is_file():
        raise RuntimeError("what came back has no mesh")
    try:
        record = json.loads((out / TEXTURE_FILE).read_text())
        uris = [i.get("uri") for i in meshclean._read_glb(new)[0].get("images", [])]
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
    return new, face_order(mesh_dir / "mesh.glb", new)


def install(mesh_dir: Path, new: Path, log: Log, order=None) -> None:
    """Put a mesh textured again (texture_again()) in place of the mesh's own: mesh.glb and its textures, the old ones
    kept in texture-before/ (the last ones only, with the cleanup's faces as they were). With order (face_order()'s),
    its faces came back in another order, and its cleanup is put in that order (meshclean.reorder())."""
    before = mesh_dir / "texture-before"
    if before.exists():
        shutil.rmtree(before)
    before.mkdir()
    for f in [mesh_dir / "mesh.glb", mesh_dir / meshclean.FACES_FILE, *mesh_dir.glob("scene_dense_mesh_texture_*")]:
        if f.is_file():
            shutil.copy2(f, before / f.name)
    for f in [*mesh_dir.glob("scene_dense_mesh_texture_*"), *(mesh_dir / "smaller").glob("scene_dense_mesh_texture_*")]:
        f.unlink()      # the shrunk copies too (shrink_texture() makes only those missing)
    for f in new.parent.glob("scene_dense_mesh_texture_*"):
        if f.suffix.lower() in (".png", ".jpg", ".jpeg"):
            shutil.copyfile(f, mesh_dir / f.name)
    tmp = mesh_dir / "mesh.glb.new"
    shutil.copyfile(new, tmp)
    staged = meshclean.reorder_staged(mesh_dir, order) if order is not None else None    # written before the swap
    tmp.replace(mesh_dir / "mesh.glb")
    if staged:
        meshclean.reorder_finish(mesh_dir, staged, _primitive_faces(mesh_dir / "mesh.glb"), order)
    (before / "info.json").write_text(json.dumps({"why": "textured again (textureagain.py)", "reordered": order is not None}))
    log("textured again: the mesh's texture replaced, the old one kept in texture-before/"
        + ("; its faces came back in another order, and its cleanup was put in that order" if order is not None else ""))


def _primitive_faces(glb: Path) -> list[dict]:
    """A GLB's primitives and their faces, as meshclean's record keeps them."""
    j, bufs = meshclean._read_glb(glb)
    return meshclean._geometry(j, bufs)[2]

