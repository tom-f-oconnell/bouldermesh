"""A big mesh as a tree of tiles, for the viewer to load each part of it only as finely as the view needs: the whole of it
coarse at the root, the part in view fine, and never more than fits (the viewer's chooseTiles()). Its copies (glbpack.py)
are each all of the mesh at one detail; The Crack V4's every face (25.7M) crashed a laptop's browser, Dec 2026.

The leaves are the mesh's own faces, split by place into parts of at most LEAF_FACES, with their own texture coordinates
and images: the textures grouped by place (texrepack.regroup()), which the viewer loads at the size the view needs. Each
tile above them is its children together, simplified to about NODE_FACES (four children each, so each level up is a
quarter as fine), with a texture of its own baked from the mesh's (as copybake.py's copies are).

Tiles side by side join without cracks whatever their levels: every tile keeps its outline's vertices (those of its
faces' edges that its neighbours' faces share) where the mesh has them, and its neighbours, at any level, have the same.

  tiles/tiles.json          the tree: {version, root, extent, nodes: [{id, children, box: [min, max], error, faces,
                            bytes, images (a leaf's: the mesh's, beside it) or texture (its own, in tiles/) and side
                            (that texture's), normals}]}
                            error: how far, in the mesh's units, a tile's faces may be from the mesh's (0 for a leaf);
                            normals: the share of its faces' area facing each of NORMAL_DIRS, for the viewer to leave
                            tiles turned away from the view coarse
  tiles/t<id>.glb           the tile, compressed as glbpack.py's copies are
  tiles/t<id>.jpg           its texture, if it isn't a leaf
  tiles/t<id>.faces.bin     for each of its faces a face of the mesh's (uint32s), for its stray pieces' labels
"""
from __future__ import annotations

import json
import shutil
import struct
import tempfile
import time
from pathlib import Path
from typing import Callable

import copybake
import glbpack
import meshclean

Log = Callable[[str], None]
TILES = 3                   # how tiles are made: tiles.json's "version", to make them again when it changes (2: 40k
                            # faces, Dec 5, 2026; 3: textures shared by the source's pixels, as copybake's, Dec 13)
DIR = "tiles"
RECORD = "tiles.json"
# Tiles of 40k faces with 512 textures let a phone with 256 MB for detail show every face of what's in view, zoomed in on
# a 2M-face mesh, as 150k and 1024 didn't; 10k and 256 took 560 requests to 165 for little more (Dec 5, 2026)
LEAF_FACES = 40_000         # a leaf's faces at most: about 0.2 MB compressed
NODE_FACES = 40_000         # each tile above the leaves, simplified to about this
FANOUT = 4                  # children of each tile above the leaves
ROOT_SIDE = 2048            # the root's texture's side
NODE_SIDE = 512             # every other baked tile's
LEAST = 2 * LEAF_FACES      # a mesh with fewer faces than this isn't tiled: its copies do as well
# the directions a tile's faces' area is told by (its "normals"): the 6 faces, 12 edges and 8 corners of a cube, from its
# middle, the nearest of them to each face's normal
NORMAL_DIRS = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]


def available() -> bool:
    return copybake.available()


def wanted(src: Path) -> bool:
    """Whether a mesh is to be tiled: it has LEAST faces or more, its textures grouped by place (a leaf's images)."""
    import texrepack
    try:
        rec = texrepack.packed(src.parent)
        return meshclean.faces_in(src) >= LEAST and bool(rec and rec.get("grouped"))
    except (OSError, ValueError, KeyError):
        return False


def mem_gb(src: Path) -> float:
    """About the memory making src's tiles takes at most, in GB (as baking its copies, and its faces' middles)."""
    return round(copybake.mem_gb(src) + meshclean.faces_in(src) * 40 / 1e9, 1)


def _split(C, idx, leaf_faces: int, fanout: int):
    """idx's faces (C: their middles) split by place: halved at the median of their longest side until each part has at
    most leaf_faces, two halvings to a level. Returns (nodes, order): nodes [{lo, hi, children, depth}] (lo:hi a range of
    order, leaves in order), the root first."""
    import numpy as np
    order = idx.copy()
    nodes = []

    def halves(lo, hi, times):
        parts = [(lo, hi)]
        for _ in range(times):
            more = []
            for a, b in parts:
                if b - a <= leaf_faces:
                    more.append((a, b))
                    continue
                c = C[order[a:b]]
                axis = int(np.argmax(c.max(axis=0) - c.min(axis=0)))
                k = (b - a) // 2
                part = np.argpartition(c[:, axis], k, kind="introselect")
                order[a:b] = order[a:b][part]
                more += [(a, a + k), (a + k, b)]
            parts = more
        return parts

    stack = [(0, len(order), None, 0)]
    while stack:
        lo, hi, parent, depth = stack.pop()
        me = len(nodes)
        nodes.append({"lo": lo, "hi": hi, "children": [], "depth": depth})
        if parent is not None:
            nodes[parent]["children"].append(me)
        if hi - lo > leaf_faces:
            times = max(1, (fanout - 1).bit_length())
            for a, b in reversed(halves(lo, hi, times)):
                stack.append((a, b, me, depth + 1))
    for n in nodes:
        n["children"].sort(key=lambda c: nodes[c]["lo"])
    return nodes, order


def _normals(V, F) -> list[float]:
    """The share of F's area facing each of NORMAL_DIRS."""
    import numpy as np
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    area = np.linalg.norm(n, axis=1)
    dirs = np.array(NORMAL_DIRS, np.float64)
    dirs /= np.linalg.norm(dirs, axis=1)[:, None]
    near = np.argmax(n @ dirs.T, axis=1)
    got = np.bincount(near, weights=area, minlength=len(dirs))
    return [round(float(x), 4) for x in got / max(got.sum(), 1e-20)]


def _unwelded(P, F, f, hidden: bytes | None):
    """Faces f of the mesh (P, F), as build() takes a tile's welded faces, for a tile above the leaves with none left once
    welded: each was smaller than welding's cells (8840fca8b681's speck of 236k faces in 2.5 cm, from photos placed shrunk
    to it, Dec 2026). Returns (positions, faces of them, lock: its outline, on_cut: where faces hidden and shown meet, or
    None, of_face: for each position a face of the mesh's it's a corner of)."""
    import numpy as np
    u, inv = np.unique(F[f], return_inverse=True)
    inv = inv.reshape(-1, 3)
    outside = np.ones(len(F), bool)
    outside[f] = False
    shared = np.zeros(len(P), bool)
    shared[F[outside].ravel()] = True
    on_cut = None
    if hidden is not None:
        h = np.frombuffer(hidden, np.uint8).astype(bool)
        seen = np.zeros(len(P), np.uint8)
        np.bitwise_or.at(seen, F[h].ravel(), 2)
        np.bitwise_or.at(seen, F[~h].ravel(), 1)
        on_cut = (seen == 3)[u]
    of_face = np.empty(len(u), np.int64)
    of_face[inv.ravel()] = np.repeat(f, 3)
    return P[u], inv, shared[u], on_cut, of_face


def _multi_glb(path: Path, parts: list) -> None:
    """A GLB of one primitive for each of parts [(positions, texture coordinates, faces, image)]: its texture that image,
    beside the mesh."""
    import numpy as np
    j = {"asset": {"version": "2.0", "generator": "BoulderMesh tiles.py"}, "scene": 0, "scenes": [{"nodes": [0]}],
         "nodes": [{"mesh": 0}], "meshes": [{"primitives": []}], "materials": [], "textures": [], "images": [],
         "extensionsUsed": ["KHR_materials_unlit"], "buffers": [], "bufferViews": [], "accessors": []}
    blob = bytearray()
    for V, UV, F, image in parts:
        pos, tc, ind = np.ascontiguousarray(V, "<f4"), np.ascontiguousarray(UV, "<f4"), np.ascontiguousarray(F, "<u4").ravel()
        view, acc, k = len(j["bufferViews"]), len(j["accessors"]), len(j["images"])
        for data, target in ((pos, 34962), (tc, 34962), (ind, 34963)):
            j["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": data.nbytes, "target": target})
            blob += data.tobytes()
        j["accessors"] += [{"bufferView": view, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
                           {"bufferView": view + 1, "componentType": 5126, "count": len(tc), "type": "VEC2"},
                           {"bufferView": view + 2, "componentType": 5125, "count": len(ind), "type": "SCALAR"}]
        j["images"].append({"uri": image})
        j["textures"].append({"source": k})
        j["materials"].append({"pbrMetallicRoughness": {"baseColorTexture": {"index": k}, "metallicFactor": 0},
                               "extensions": {"KHR_materials_unlit": {}}})
        j["meshes"][0]["primitives"].append({"attributes": {"POSITION": acc, "TEXCOORD_0": acc + 1}, "indices": acc + 2, "material": k})
    j["buffers"].append({"byteLength": len(blob)})
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A)
                     + bytes(text) + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


def _packed(plain: Path, work: Path):
    """plain compressed as glbpack.py's copies are: (its file, the order of its faces as they came)."""
    import numpy as np
    out = work / "packed"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    glbpack.make(plain, out, 0, 0, set(), {})
    return out / "full.glb", np.frombuffer((out / "full.faces.bin").read_bytes(), "<u4").astype(np.int64)


def current(src: Path) -> dict | None:
    """src's tiles' record (tiles/tiles.json beside it), if they're made as they would be now, of src as it is."""
    try:
        rec = json.loads((src.parent / DIR / RECORD).read_text())
    except (OSError, ValueError):
        return None
    try:
        return rec if rec.get("version") == TILES and rec.get("mesh") == glbpack.stamp(src) else None
    except OSError:
        return None


def build(src: Path, out: Path, hidden: bytes | None = None, log: Log = print, should_stop: Callable[[], bool] | None = None,
          progress: Callable[[float], None] | None = None, stamp: list | None = None) -> dict:
    """src's tiles, into out/tiles/ (tiles.json and each tile's files); returns tiles.json's record.

    Args:
        stamp: glbpack.stamp() of the mesh they're for, kept as the record's "mesh" (current()); src's own if not given.
        hidden: glbpack.hidden_faces()'s, a byte a face: no tile's simplified face is on both sides of a cut.
        should_stop: asked between tiles; True stops it (raises InterruptedError).
        progress: told the share of tiles made, after each.
    """
    import numpy as np
    from PIL import Image
    from scipy.spatial import cKDTree
    began = time.time()
    P, U, F, which, images = copybake._read(src)
    if hidden is not None and len(hidden) != len(F):
        raise ValueError("the hidden faces aren't this mesh's")
    C = P[F].mean(axis=1)
    nodes, order = _split(C, np.arange(len(F)), LEAF_FACES, FANOUT)
    leaves = [i for i, n in enumerate(nodes) if not n["children"]]
    rank = np.empty(len(F), np.int64)           # each face's leaf, in the leaves' order (a tile's are a range of them)
    for k, i in enumerate(sorted(leaves, key=lambda i: nodes[i]["lo"])):
        rank[order[nodes[i]["lo"]:nodes[i]["hi"]]] = k
        nodes[i]["rank"] = k
    for i in sorted(range(len(nodes)), key=lambda i: -nodes[i]["depth"]):     # each tile's range of leaves
        n = nodes[i]
        if n["children"]:
            n["rank"] = min(nodes[c]["rank"] for c in n["children"])
            n["ranks"] = max(nodes[c].get("ranks", nodes[c]["rank"] + 1) for c in n["children"])
        else:
            n["ranks"] = n["rank"] + 1
    V, W, kept, _ = copybake._welded(P, F)
    leafW = rank[kept]
    big = np.iinfo(np.int64).max
    vmin, vmax = np.full(len(V), big), np.full(len(V), -1)
    np.minimum.at(vmin, W.ravel(), np.repeat(leafW, 3))
    np.maximum.at(vmax, W.ravel(), np.repeat(leafW, 3))
    cut = None
    if hidden is not None:      # vertices with faces hidden and shown both, as copybake.bake()'s
        h = np.frombuffer(hidden, np.uint8)[kept].astype(bool)
        seen = np.zeros(len(V), np.uint8)
        np.bitwise_or.at(seen, W[h].ravel(), 2)
        np.bitwise_or.at(seen, W[~h].ravel(), 1)
        cut = seen == 3
    corner = np.zeros(len(V), np.int64)     # for each welded vertex, a face of the mesh's it's a corner of
    corner[W.ravel()] = np.repeat(kept, 3)
    byleaf = np.argsort(leafW, kind="stable")
    starts = np.searchsorted(leafW[byleaf], np.arange(len(leaves) + 1))
    tree = cKDTree(C)
    density = copybake._density(P, U, F, which, [src.parent / x for x in images])
    del C
    extent = float((P.max(axis=0) - P.min(axis=0)).max())
    log(f"tiles: {len(F):,} faces read, welded and split into {len(leaves)} leaves of {len(nodes)} tiles "
        f"in {time.time() - began:.0f} s")
    (out / DIR).mkdir(parents=True, exist_ok=True)
    tdir = out / DIR
    made: dict[int, np.ndarray] = {}        # each tile's faces (of V), for its parent, while it's still to be made
    record = []
    done = 0
    for i in sorted(range(len(nodes)), key=lambda i: (-nodes[i]["depth"], nodes[i]["lo"])):
        if should_stop and should_stop():
            raise InterruptedError("stopped")
        n, t = nodes[i], time.time()
        name = f"t{i}"
        with tempfile.TemporaryDirectory(prefix="bm-tiles-", dir=out) as td:
            work = Path(td)
            if not n["children"]:
                mine = order[n["lo"]:n["hi"]]
                own = W[byleaf[starts[n["rank"]]:starts[n["rank"] + 1]]]     # its welded faces, for its parent
                parts, faces_of = [], []
                for k in np.unique(which[mine]):
                    f = mine[which[mine] == k]
                    u, inv = np.unique(F[f], return_inverse=True)
                    parts.append((P[u], U[u], inv.reshape(-1, 3), images[k]))
                    faces_of.append(f)
                _multi_glb(work / "plain.glb", parts)
                glb, packed_order = _packed(work / "plain.glb", work)
                origin = np.concatenate(faces_of)[packed_order]
                box = [P[np.unique(F[mine])].min(axis=0), P[np.unique(F[mine])].max(axis=0)]
                entry = {"images": [p[3] for p in parts], "error": 0.0, "faces": int(len(mine)), "normals": _normals(P, F[mine])}
                made[i] = own
            else:
                inside = np.concatenate([made.pop(c) for c in n["children"]])
                if len(inside):
                    u, inv = np.unique(inside, return_inverse=True)
                    Vc, Wc = V[u], inv.reshape(-1, 3)
                    lock = ~((vmin[u] >= n["rank"]) & (vmax[u] < n["ranks"]))      # its outline: shared with faces outside it
                    on_cut, of_face = (None if cut is None else cut[u]), corner[u]
                else:
                    Vc, Wc, lock, on_cut, of_face = _unwelded(P, F, order[n["lo"]:n["hi"]], hidden)
                if on_cut is not None:
                    lock |= on_cut
                if len(Wc) > NODE_FACES:
                    S, said = copybake._simplify(Vc, Wc, NODE_FACES, 1.0, lock, None, work)
                    scale = float((Vc.max(axis=0) - Vc.min(axis=0)).max())
                    own_error = float(said["error"]) * scale
                else:
                    S, own_error = Wc, 0.0
                side = ROOT_SIDE if i == 0 else NODE_SIDE
                Va, UVa, Fa, of = copybake._atlas(Vc, S, side, copybake._source_pixels(Vc, S, tree, density))
                pixels = copybake._bake(Va, UVa, Fa, side, P, U, F, which, [src.parent / x for x in images], tree)
                Image.fromarray(pixels).save(tdir / f"{name}.jpg", quality=copybake.QUALITY)
                del pixels
                copybake._plain_glb(work / "plain.glb", Va, UVa, Fa, f"{name}.jpg")
                glb, packed_order = _packed(work / "plain.glb", work)
                corners = of[Fa[packed_order]]
                pick = corners[:, 0].copy()
                if on_cut is not None:     # a corner not on the cut, if it has one, for which side it's on
                    for k in (1, 2):
                        other = on_cut[pick] & ~on_cut[corners[:, k]]
                        pick[other] = corners[other, k]
                origin = of_face[pick]
                box = [Vc.min(axis=0), Vc.max(axis=0)]
                kids = max(next(e for e in record if e["id"] == c)["error"] for c in n["children"])
                entry = {"texture": f"{name}.jpg", "side": side, "error": round(own_error + kids, 6), "faces": int(len(Fa)), "normals": _normals(Vc, S)}
                made[i] = u[S] if len(inside) else inside
            shutil.move(str(glb), str(tdir / f"{name}.glb"))
            (tdir / f"{name}.faces.bin").write_bytes(origin.astype("<u4").tobytes())
        record.append({"id": i, "children": n["children"], "box": [[round(float(x), 5) for x in b] for b in box],
                       "bytes": (tdir / f"{name}.glb").stat().st_size, **entry})
        done += 1
        if progress:
            progress(done / len(nodes))
        if done % 20 == 0 or n["children"] and time.time() - t > 60:
            log(f"tiles: {done} of {len(nodes)} made ({time.time() - began:.0f} s)")
    record.sort(key=lambda e: e["id"])
    rec = {"version": TILES, "mesh": stamp if stamp is not None else glbpack.stamp(src), "root": 0, "extent": round(extent, 5), "faces": int(len(F)), "leaf_faces": LEAF_FACES,
           "node_faces": NODE_FACES, "nodes": record, "seconds": round(time.time() - began, 1)}
    (tdir / RECORD).write_text(json.dumps(rec, separators=(",", ":")))
    log(f"tiles: {len(nodes)} tiles ({len(leaves)} leaves) made in {time.time() - began:.0f} s, "
        f"{sum(e['bytes'] for e in record) / 1e6:.0f} MB")
    return rec
