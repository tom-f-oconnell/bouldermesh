"""A mesh's textures packed tighter, without a pixel of them changed.

OpenMVS's TextureMesh lays a mesh's texture out in a few images of up to pipeline.MAX_TEXTURE pixels a side, of patches
cut from the photos, each in a rectangle of its own: on the hardest climbs' meshes faces cover only 26-35% of those
images, the rest being the corners of irregular patches' rectangles and the borders round tens of thousands of
single-face ones. Here the same patches are placed again, closer, by xatlas (each at its own scale and the right way
up, in an image of at most MAX_SIDE a side, cropped to what's used), each moved by a whole number of pixels so its
pixels copy across exactly, with a border of `pad` pixels copied from round it in the old image, so that smooth
sampling at its edges finds the colours it did. Faces and vertices stay as they are, in the same order: only texture
coordinates and images change, so a mesh's cleanup, cuts, holds and lines all still fit it.

A texture is given a 1-pixel border, or 2 where with 1 more than BLEED of its corners would take some colour from a
neighbouring patch (one of many tiny patches, as Exodia's first); one that doesn't come out smaller is kept as it was.
Slow placement (xatlas's brute force) takes 5-20 minutes a mesh on one core, against under a minute, for 7-9 points
more: on Spots of Time, Alphane and Exodia (Nov 28) texture memory came to 65-74% of what it was, or 72-79% fast.

    python3 backend/texrepack.py <mesh.glb> <out dir> [--fast]

writes <out dir>/mesh.glb, its textures (those packed again as <name>-tight.png, the others as they were) and
texrepack.json, what was done. On the site, machines that connect to it do this (remote_job.py --task repack) for meshes
of at least viewer.repack_faces faces, and install() puts what they made in place of the mesh's own.
"""
from __future__ import annotations

import importlib.util
import glbjson
import json
import re
import shutil
import struct
import sys
import time
from pathlib import Path
from typing import Callable

import meshclean

Log = Callable[[str], None]
MAX_SIDE = 4096         # pipeline.MAX_TEXTURE: what phones take, and the largest of the server's JPEG copies
BLEED = 0.02            # the share of a texture's corners whose colour may change by over 10 (of 255) with a 1-pixel border:
                        # Spots of Time's first texture (0.95%) rendered the same close up; Exodia's (2.6%) gets 2
COVERED = 0.001         # the share of patches' own pixels that may show another's colour: xatlas lets patches share a pixel at
                        # their edges now and then (2,631 of 2.6M in one texture of a 4.5M-face mesh), nearly always in the same
                        # colour (0.008% off at most, of 18 textures)
SUFFIX = "-tight"       # new images get new names: textures are cached a day under their own, without the mesh's version
VERSION = 2             # how textures are packed, in the record beside a mesh packed (RECORD): 2 groups them by place (regroup())
RECORD = "texrepack.json"
REGION_SIDE = 2048      # about the most a grouped texture takes (regroup()): small enough for the viewer to load only those in view
REGION_FILL = 0.6       # of a region's REGION_SIDE square, the share its patches' own pixels (and a border round each) may
                        # have: packed, they took 1.5-1.75 times that (a 4-texture mesh, and a region of The Crack, Dec 4)
REGION_SLACK = 1.15     # a region may be this much over that, rather than be halved into two only half full
GROUP_PIXELS = 2 * REGION_SIDE ** 2     # a mesh's textures are grouped by place if they have more pixels than this (wants_group())
GROUP_PREFIX = "scene_dense_mesh_texture_g"     # grouped textures' names: <prefix><tag>-<n>.png, so that texturing again drops them
ORDER_FILE = "faces-order.bin"      # which of the mesh's faces each of a grouped one's is, as uint32s
LACKED = "this machine's image hasn't xatlas"      # what a machine that can't says (remote_job.py): not the mesh's failure


def available() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("xatlas", "numpy", "PIL"))


def header(glb: Path) -> dict:
    """A GLB's JSON, read alone (not its data)."""
    with open(glb, "rb") as f:
        head = f.read(20)
        if len(head) < 20 or head[:4] != b"glTF":
            raise ValueError(f"{glb.name} isn't a GLB")
        n, kind = struct.unpack("<II", head[12:20])
        if kind != 0x4E4F534A:
            raise ValueError(f"{glb.name} doesn't start with its JSON")
        return glbjson.load(f, n)


def faces_in(glb: Path) -> int:
    """How many faces a GLB's triangles have, from its JSON."""
    j = header(glb)
    return sum(j["accessors"][p["indices"]]["count"] // 3 for m in j.get("meshes", []) for p in m.get("primitives", [])
               if "indices" in p and p.get("mode", 4) == 4)


def images_of(glb: Path) -> list[str]:
    return [i["uri"] for i in header(glb).get("images", []) if i.get("uri")]


def stamp(glb: Path) -> list[int]:
    s = glb.stat()
    return [s.st_size, s.st_mtime_ns]


_COMP = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def shape_stamp(glb: Path) -> str | None:
    """A hash of a GLB's shape alone: each primitive's positions and faces, in order, read in pieces from its BIN chunk
    (its textures, texture coordinates and file aside). Repacking keeps it (as install() checks by their counts), so
    work on the shape done meanwhile (texturing again, a cleanup) still fits; regrouping puts faces in another order,
    and changes it. None where it can't be told (buffers outside the BIN chunk, or another layout)."""
    import hashlib
    import struct
    import numpy as np
    h = hashlib.sha1()
    with open(glb, "rb") as f:
        magic, _, _ = struct.unpack("<III", f.read(12))
        n, kind = struct.unpack("<II", f.read(8))
        if magic != 0x46546C67 or kind != 0x4E4F534A:
            return None
        j = glbjson.load(f, n)
        f.seek(20 + n)
        head = f.read(8)
        if len(head) < 8 or any(b.get("uri") for b in j.get("buffers", [])):
            return None
        at = 20 + n + 8
        for m in j.get("meshes", []):
            for p in m.get("primitives", []):
                for key in (p.get("attributes", {}).get("POSITION"), p.get("indices")):
                    if key is None:
                        return None
                    acc = j["accessors"][key]
                    view = j["bufferViews"][acc["bufferView"]]
                    elem = _COMP[acc["componentType"]] * _NCOMP[acc["type"]]
                    start, count = at + view.get("byteOffset", 0) + acc.get("byteOffset", 0), acc["count"]
                    stride = view.get("byteStride") or elem
                    h.update(f"{acc['componentType']}{acc['type']}{count}".encode())
                    if stride == elem:
                        f.seek(start)
                        left = count * elem
                        while left > 0:
                            got = f.read(min(left, 16 * 2**20))
                            if not got:
                                return None
                            h.update(got)
                            left -= len(got)
                    else:       # interleaved: its rows, read as a strided view of the file
                        mm = np.memmap(glb, np.uint8, "r", start, (count - 1) * stride + elem)
                        for i in range(0, count, 1 << 20):
                            rows = np.lib.stride_tricks.as_strided(mm[i * stride:], (min(1 << 20, count - i), elem), (stride, 1))
                            h.update(np.ascontiguousarray(rows).tobytes())
    return h.hexdigest()[:20]


def packed(mesh_dir: Path) -> dict | None:
    """Whether a mesh's textures have been packed tighter: install()'s record, if it's for its mesh.glb as it is now
    (texturing it again replaces that), or, for a mesh packed by hand before that record was kept (the 32 biggest, on
    Nov 28), its images being packed ones."""
    glb = mesh_dir / "mesh.glb"
    rec = None
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
        if rec.get("mesh") != stamp(glb):
            rec = None
    except (OSError, ValueError, AttributeError):
        rec = None
    try:
        if rec is None and any(Path(u).stem.endswith(SUFFIX) for u in images_of(glb)):
            rec = {"by_hand": True}
        if rec is not None and not rec.get("grouped") and rec.get("version", 1) < 2 and wants_group(glb):
            return None     # packed before textures were grouped by place, and they would be now
    except (OSError, ValueError, KeyError):
        return None
    return rec


def _groupable(j: dict) -> str | None:
    """Why a GLB's textures can't be grouped by place (regroup()): None if they can, being one mesh's primitives, each
    of indexed triangles with its own texture, image (a file beside it) and texture coordinates, and the same other
    attributes."""
    if len(j.get("meshes", [])) != 1 or sum(1 for n in j.get("nodes", []) if "mesh" in n) != 1:
        return "it hasn't one mesh"
    prims, names, images = j["meshes"][0]["primitives"], None, []
    for p in prims:
        if p.get("mode", 4) != 4 or "indices" not in p or "material" not in p or "TEXCOORD_0" not in p["attributes"]:
            return "a primitive isn't textured triangles"
        t = j["materials"][p["material"]].get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if t is None or t.get("texCoord", 0):
            return "a primitive hasn't a texture"
        image = j["images"][j["textures"][t["index"]]["source"]]
        if not image.get("uri") or image["uri"].startswith("data:") or "/" in image["uri"]:
            return "a texture isn't a file beside it"
        images.append(t["index"])
        if names is not None and set(p["attributes"]) != names:
            return "its primitives have different attributes"
        names = set(p["attributes"])
    if len(set(images)) != len(images):
        return "primitives share a texture"
    return None if prims else "it has no primitives"


def wants_group(glb: Path) -> bool:
    """Whether a GLB's textures are to be grouped by place (regroup()): it can be, and they're more than GROUP_PIXELS, from
    its JSON and its images' headers."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    j = header(glb)
    if _groupable(j):
        return False
    total = 0
    for u in images_of(glb):
        with Image.open(glb.parent / u) as im:
            total += im.size[0] * im.size[1]
    return total > GROUP_PIXELS


def _primitive_faces(glb: Path) -> list[dict]:
    """A GLB's primitives and their faces, as meshclean's record keeps them, from its JSON alone."""
    j = header(glb)
    return [{"mesh": mi, "primitive": pi, "faces": j["accessors"][p["indices"]]["count"] // 3}
            for mi, m in enumerate(j.get("meshes", [])) for pi, p in enumerate(m["primitives"])]


def _shapes(glb: Path) -> list[tuple]:
    """Each primitive's count of positions and of indices, in order: what repacking mustn't change."""
    j = header(glb)
    return [(j["accessors"][p["attributes"]["POSITION"]]["count"], j["accessors"][p["indices"]]["count"] if "indices" in p else None)
            for m in j.get("meshes", []) for p in m.get("primitives", [])]


def install(mesh_dir: Path, out: Path, log: Log) -> dict:
    """Put a mesh's textures packed tighter (repack()'s out/: its mesh.glb, the textures it packed again and its
    record) in place of the mesh's own, as texturing again does: the old mesh.glb and the textures replaced kept in
    texture-before/ (the last ones only), the replaced ones' JPEG copies dropped, mesh.glb last. A mesh none of whose
    textures came out smaller is left as it was. Either way its record goes beside it (packed()), which it returns.

    Raises:
        RuntimeError: what came back isn't the same shape, or a texture is missing (nothing is changed then).
    """
    rec = json.loads((out / RECORD).read_text())
    glb, new = mesh_dir / "mesh.glb", out / "mesh.glb"
    if rec.get("grouped"):
        _install_grouped(mesh_dir, out, rec, log)
    elif any(not t.get("kept") for t in rec.get("textures", [])):
        if _shapes(new) != _shapes(glb):
            raise RuntimeError("what came back hasn't the mesh's own primitives, positions and faces")
        uris = images_of(new)
        fresh = [u for u in uris if Path(u).stem.endswith(SUFFIX) and not (mesh_dir / u).exists()]
        missing = [u for u in uris if not (out / u if u in fresh else mesh_dir / u).is_file()]
        if missing:
            raise RuntimeError(f"textures missing: {', '.join(missing)}")
        replaced = sorted(set(images_of(glb)) - set(uris))
        before = mesh_dir / "texture-before"
        if before.exists():
            shutil.rmtree(before)
        before.mkdir()
        shutil.copy2(glb, before / "mesh.glb")
        for u in fresh:
            shutil.copyfile(out / u, mesh_dir / u)
        tmp = mesh_dir / "mesh.glb.new"
        shutil.copyfile(new, tmp)
        tmp.replace(glb)
        for u in replaced:      # kept in texture-before/; their JPEG copies (server.shrink_texture()) dropped
            if (mesh_dir / u).is_file():
                (mesh_dir / u).replace(before / u)
            copy = re.compile(re.escape(Path(u).stem) + r"-\d+\.jpg")
            for c in (mesh_dir / "smaller").iterdir() if (mesh_dir / "smaller").is_dir() else []:
                if copy.fullmatch(c.name):
                    c.unlink()
        (before / "info.json").write_text(json.dumps({"why": "textures packed tighter (texrepack.py)", "at": time.time(),
                                                      "replaced": replaced}))
        log(f"textures packed tighter: {len(replaced)} replaced, to {rec['share']:.0%} of their pixels; the old ones kept in texture-before/")
    else:
        log("none of its textures came out smaller packed again: left as they were")
    rec.update(version=VERSION, mesh=stamp(glb), installed=time.time())
    (mesh_dir / RECORD).write_text(json.dumps(rec, indent=1))
    return rec


def _install_grouped(mesh_dir: Path, out: Path, rec: dict, log: Log) -> None:
    """install() of textures grouped by place (regroup()): its faces are in another order, so its cleanup is put in
    that order too (meshclean.reorder_staged(), as texturing again does), and all its old textures are replaced. Read
    from the GLBs' JSON alone, so as not to hold a big mesh in the server's memory."""
    import numpy as np
    glb, new = mesh_dir / "mesh.glb", out / "mesh.glb"
    order = np.frombuffer((out / ORDER_FILE).read_bytes(), "<u4").astype(np.int64)
    n = faces_in(glb)
    if faces_in(new) != n or len(order) != n or (np.bincount(order, minlength=n) != 1).any():
        raise RuntimeError("what came back hasn't the mesh's own faces, each once")
    uris = images_of(new)
    if any(not (out / u).is_file() or (mesh_dir / u).exists() for u in uris):
        raise RuntimeError("its grouped textures are missing, or have the names of some there")
    replaced = sorted(set(images_of(glb)))
    before = mesh_dir / "texture-before"
    if before.exists():
        shutil.rmtree(before)
    before.mkdir()
    shutil.copy2(glb, before / "mesh.glb")
    if (mesh_dir / meshclean.FACES_FILE).is_file():
        shutil.copy2(mesh_dir / meshclean.FACES_FILE, before / meshclean.FACES_FILE)
    for u in uris:
        shutil.copyfile(out / u, mesh_dir / u)
    tmp = mesh_dir / "mesh.glb.new"
    shutil.copyfile(new, tmp)
    staged = meshclean.reorder_staged(mesh_dir, order)      # written before the swap
    tmp.replace(glb)
    if staged:
        meshclean.reorder_finish(mesh_dir, staged, _primitive_faces(glb), order)
    for u in replaced:
        if (mesh_dir / u).is_file():
            (mesh_dir / u).replace(before / u)
        copy = re.compile(re.escape(Path(u).stem) + r"-\d+\.jpg")
        for c in (mesh_dir / "smaller").iterdir() if (mesh_dir / "smaller").is_dir() else []:
            if copy.fullmatch(c.name):
                c.unlink()
    (before / "info.json").write_text(json.dumps({"why": "textures grouped by place (texrepack.py)", "at": time.time(),
                                                  "replaced": replaced, "reordered": True}))
    log(f"textures grouped by place: {len(replaced)} replaced by {len(uris)}, {rec['share']:.0%} of their pixels, its faces "
        f"and cleanup put in a new order; the old ones kept in texture-before/")


def _footprint(old, I, patch, w: int, h: int):
    """Each pixel some face of a patch touches, as arrays (patch, y, x): each face sampled on a lattice of at most half
    a pixel. old: each vertex's place in pixels."""
    import numpy as np
    A, B, C = old[I[:, 0]], old[I[:, 1]], old[I[:, 2]]
    fp = patch[I[:, 0]]
    longest = np.maximum.reduce([np.linalg.norm(B - A, axis=1), np.linalg.norm(C - B, axis=1), np.linalg.norm(A - C, axis=1)])
    steps = np.maximum(1, np.ceil(longest / 0.5)).astype(np.int64)
    keys = []
    for m in np.unique(steps):
        sel = np.flatnonzero(steps == m)
        ii, jj = np.meshgrid(np.arange(m + 1), np.arange(m + 1), indexing="ij")
        inside = ii + jj <= m
        a, b = ii[inside] / m, jj[inside] / m
        chunk = max(1, 4_000_000 // len(a))
        for s in range(0, len(sel), chunk):
            f = sel[s:s + chunk]
            P = A[f, None] * (1 - a - b)[None, :, None] + B[f, None] * a[None, :, None] + C[f, None] * b[None, :, None]
            x = np.clip(np.floor(P[..., 0]).astype(np.int64), 0, w - 1)
            y = np.clip(np.floor(P[..., 1]).astype(np.int64), 0, h - 1)
            keys.append(np.unique((fp[f][:, None] * (w * h) + y * w + x).ravel()))
    k = np.unique(np.concatenate(keys))
    t = k % (w * h)
    return k // (w * h), t // w, t % w


def _covered(dst, at, own) -> float:
    """The share of the patches' own pixels whose colour isn't theirs in the new image (over 10 off), as another patch
    was put over them: at, where each is in dst (y * width + x), and own, its colour in the old one."""
    import numpy as np
    return round(float((np.abs(dst.reshape(-1, 3)[at].astype(np.int16) - own).max(1) > 10).mean()), 6) if len(at) else 0.0


def _bilinear(img, p):
    """Colours sampled smoothly, as a graphics card does, at points p in pixels."""
    import numpy as np
    p = p - 0.5
    x0, y0 = np.floor(p[:, 0]).astype(np.int64), np.floor(p[:, 1]).astype(np.int64)
    fx, fy = (p[:, 0] - x0)[:, None], (p[:, 1] - y0)[:, None]
    h, w = img.shape[:2]

    def at(y, x):
        return img[np.clip(y, 0, h - 1), np.clip(x, 0, w - 1)].astype(np.float32)
    return at(y0, x0) * (1 - fx) * (1 - fy) + at(y0, x0 + 1) * fx * (1 - fy) + at(y0 + 1, x0) * (1 - fx) * fy + at(y0 + 1, x0 + 1) * fx * fy


def _packed(uv, I, src, pad: int, slow: bool):
    """One texture's patches placed again and its pixels copied: (new texture coordinates, new image, what was
    checked), or None if xatlas couldn't fit them in one image of MAX_SIDE."""
    import numpy as np
    import xatlas
    h, w = src.shape[:2]
    old = uv.astype(np.float64) * [w, h]
    roots = meshclean._components(I, len(uv))
    _, patch = np.unique(roots, return_inverse=True)
    patch = patch.ravel()
    n = patch.max() + 1
    lo_old = np.full((n, 2), np.inf)
    np.minimum.at(lo_old, patch, old)
    hi_old = np.full((n, 2), -np.inf)
    np.maximum.at(hi_old, patch, old)
    # patches of no size, set aside as _place() does: OpenMVS puts faces it had no view of at one corner of four
    # pixels, which xatlas gave no room, so other patches' pixels covered their colour (4% of Y Crack's faces, Dec 2026)
    dot = (hi_old - lo_old).max(1) < 0.01
    lo_new = np.zeros((n, 2))
    W = H = 0
    if not dot.all():
        faces = ~dot[patch[I[:, 0]]]
        used = np.unique(I[faces])
        local = np.full(len(old), -1, np.int64)
        local[used] = np.arange(len(used))
        a = xatlas.Atlas()
        a.add_uv_mesh(old[used].astype(np.float32), local[I[faces]].astype(np.uint32))
        po = xatlas.PackOptions()
        po.padding = pad
        po.texels_per_unit = 1.0            # each patch at its own scale, in pixels
        po.resolution = MAX_SIDE
        po.rotate_charts = po.rotate_charts_to_axis = False
        po.bilinear = True
        po.blockAlign = False
        po.bruteForce = slow
        a.generate(xatlas.ChartOptions(), po, verbose=False)
        if a.atlas_count != 1:
            return None
        vmap, idx, nuv = a.get_mesh(0)
        if len(vmap) != len(used) or (vmap != np.arange(len(used))).any() or (idx.reshape(-1, 3) != local[I[faces]]).any():
            raise RuntimeError("xatlas changed the mesh's vertices or faces")
        lo_new[~dot] = np.inf
        placed = nuv.astype(np.float64) * [a.width, a.height]
        np.minimum.at(lo_new, patch[used], placed)
        W, H = (np.ceil(placed.max(0)).astype(int) + pad + 1).tolist()      # what's used of its MAX_SIDE square
    cell = 2 * pad + 2
    across = max(1, (max(W, int(np.ceil(np.sqrt(dot.sum()))) * cell) - pad) // cell)      # as wide as the rest
    k = np.arange(int(dot.sum()))
    lo_new[dot] = np.stack([pad + (k % across) * cell, H + pad + (k // across) * cell], 1)
    move = np.round(lo_new - lo_old).astype(np.int64)     # whole pixels, so pixels copy across exactly
    new = old + move[patch]
    W, H = int(np.ceil(new[:, 0].max())) + pad + 1, int(np.ceil(new[:, 1].max())) + pad + 1     # cropped to what's used
    ch, y, x = _footprint(old, I, patch, w, h)
    dst = np.full((H, W, 3), 128, np.uint8)
    covered = 0.0
    for ring in range(pad, -1, -1):     # the widest border first: each patch's own pixels last, over others' borders
        offs = [(dx, dy) for dx in range(-ring, ring + 1) for dy in range(-ring, ring + 1) if max(abs(dx), abs(dy)) == ring]
        for dx, dy in offs:
            # past the old image's edge, the edge's own colour, as sampling there finds
            sx, sy = np.clip(x + dx, 0, w - 1), np.clip(y + dy, 0, h - 1)
            tx, ty = x + dx + move[ch, 0], y + dy + move[ch, 1]
            ok = (tx >= 0) & (ty >= 0) & (tx < W) & (ty < H)
            dst[ty[ok], tx[ok]] = src[sy[ok], sx[ok]]
            if ring == 0:
                covered = _covered(dst, ty[ok] * W + tx[ok], src[sy[ok], sx[ok]])
    middles = np.abs(_bilinear(src, old[I].mean(1)) - _bilinear(dst, new[I].mean(1))).max(1)
    corners = np.abs(_bilinear(src, old) - _bilinear(dst, new)).max(1)
    checks = {"patches": int(n), "covered_off": covered, "middles_off": round(float((middles > 0.5).mean()), 6),
              "corners_off": round(float((corners > 10).mean()), 6)}
    return new / [W, H], dst, checks


def _regions(centre, area, budget: float) -> list:
    """Patches parted into regions of at most budget (and REGION_SLACK) of area each (where one patch alone isn't more),
    by halving them across the longest side of where they are, at the share of their area that leaves the halves'
    regions about full: each region a list of the patches' indices."""
    import numpy as np
    done, todo = [], [np.arange(len(area))]
    while todo:
        idx = todo.pop()
        total = float(area[idx].sum())
        if total <= budget * REGION_SLACK or len(idx) == 1:
            done.append(idx)
            continue
        parts = max(2, int(np.ceil(total / (budget * REGION_SLACK))))
        c = centre[idx]
        o = idx[np.argsort(c[:, int(np.argmax(c.max(0) - c.min(0)))], kind="stable")]
        cut = int(np.clip(np.searchsorted(np.cumsum(area[o]), total * (parts // 2) / parts), 1, len(o) - 1))
        todo += [o[cut:], o[:cut]]
    return done


def _place(old, I, src_of, sources, offset, pad: int, slow: bool):
    """One region's patches, from several textures, placed in one image by xatlas and their pixels copied, as _packed()
    does for one texture's: (new texture coordinates, new image, checks). old: each vertex's place in pixels in a row of
    the textures side by side, each at its offset; src_of: each vertex's texture (an index into sources and offset)."""
    import numpy as np
    import xatlas
    _, patch = np.unique(meshclean._components(I, len(old)), return_inverse=True)
    patch = patch.ravel()
    n = patch.max() + 1
    lo_old = np.full((n, 2), np.inf)
    np.minimum.at(lo_old, patch, old)
    hi_old = np.full((n, 2), -np.inf)
    np.maximum.at(hi_old, patch, old)
    # patches of no size (all their corners at one point of the texture: 306 of a Crack region's 3,759) xatlas puts
    # outside its atlas, widening it 2.4 times: they're given a pixel each, in rows below it
    dot = (hi_old - lo_old).max(1) < 0.01
    lo_new = np.zeros((n, 2))
    W = H = 0
    if not dot.all():
        faces = ~dot[patch[I[:, 0]]]
        used = np.unique(I[faces])
        local = np.full(len(old), -1, np.int64)
        local[used] = np.arange(len(used))
        a = xatlas.Atlas()
        a.add_uv_mesh(old[used].astype(np.float32), local[I[faces]].astype(np.uint32))
        po = xatlas.PackOptions()
        po.padding = pad
        po.texels_per_unit = 1.0            # each patch at its own scale, in pixels
        po.resolution = 0                   # in one image, as big as they need
        po.rotate_charts = po.rotate_charts_to_axis = False
        po.bilinear = True
        po.blockAlign = False
        po.bruteForce = slow
        a.generate(xatlas.ChartOptions(), po, verbose=False)
        vmap, idx, nuv = a.get_mesh(0)
        if len(vmap) != len(used) or (vmap != np.arange(len(used))).any() or (idx.reshape(-1, 3) != local[I[faces]]).any():
            raise RuntimeError("xatlas changed the mesh's vertices or faces")
        lo_new[~dot] = np.inf
        np.minimum.at(lo_new, patch[used], nuv.astype(np.float64) * [a.width, a.height])
        W, H = a.width, a.height
    cell = 2 * pad + 2
    across = max(1, (max(W, 512) - pad) // cell)
    k = np.arange(int(dot.sum()))
    lo_new[dot] = np.stack([pad + (k % across) * cell, H + pad + (k // across) * cell], 1)
    move = np.round(lo_new - lo_old).astype(np.int64)
    new = old + move[patch]
    W, H = int(np.ceil(new[:, 0].max())) + pad + 1, int(np.ceil(new[:, 1].max())) + pad + 1
    psrc = np.zeros(n, np.int64)
    psrc[patch] = src_of
    width = int(np.ceil(old[:, 0].max())) + 2
    height = max(s.shape[0] for s in sources)
    ch, y, x = _footprint(old, I, patch, width, height)
    dst = np.full((H, W, 3), 128, np.uint8)
    own = []
    for ring in range(pad, -1, -1):
        offs = [(dx, dy) for dx in range(-ring, ring + 1) for dy in range(-ring, ring + 1) if max(abs(dx), abs(dy)) == ring]
        for k, src in enumerate(sources):
            mine = psrc[ch] == k
            if not mine.any():
                continue
            c, lx, ly = ch[mine], x[mine] - offset[k], y[mine]
            h, w = src.shape[:2]
            for dx, dy in offs:
                sx, sy = np.clip(lx + dx, 0, w - 1), np.clip(ly + dy, 0, h - 1)
                tx, ty = x[mine] + dx + move[c, 0], ly + dy + move[c, 1]
                ok = (tx >= 0) & (ty >= 0) & (tx < W) & (ty < H)
                dst[ty[ok], tx[ok]] = src[sy[ok], sx[ok]]
                if ring == 0:
                    own.append((ty[ok] * W + tx[ok], src[sy[ok], sx[ok]]))
    middles, corners = [], []
    fsrc = src_of[I[:, 0]]
    for k, src in enumerate(sources):
        f, v = I[fsrc == k], np.flatnonzero(src_of == k)
        shift = np.array([offset[k], 0.0])
        middles.append(np.abs(_bilinear(src, (old[f] - shift).mean(1)) - _bilinear(dst, new[f].mean(1))).max(1))
        corners.append(np.abs(_bilinear(src, old[v] - shift) - _bilinear(dst, new[v])).max(1))
    middles, corners = np.concatenate(middles), np.concatenate(corners)
    checks = {"patches": int(n), "covered_off": _covered(dst, *(np.concatenate(o) for o in zip(*own))),
              "middles_off": round(float((middles > 0.5).mean()), 6),
              "corners_off": round(float((corners > 10).mean()), 6)}
    return new / [W, H], dst, checks


def regroup(src: Path, out: Path, slow: bool = False, log: Log = print, j=None, bufs=None) -> dict:
    """src (a GLB, its textures beside it, _groupable()) with its patches parted by place into regions of about
    REGION_SIDE square of texture each, one primitive and texture to a region, packed tight, written to out/ as mesh.glb,
    its textures (GROUP_PREFIX...) and ORDER_FILE: which of src's faces each of its is (a face's corners and texture are
    as they were, its pixels copied across exactly, as repack() does). Textured by OpenMVS 2.4.0, each texture's patches
    are from all over the rock, so the viewer needs them all for any view; grouped, it can load only those of what's in view,
    and those far off smaller.

    Raises:
        RuntimeError: if a texture's pixels didn't come out where they were (nothing is written then).
    """
    import numpy as np
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    started = time.time()
    if j is None:
        j, bufs = meshclean._read_glb(src)
    why = _groupable(j)
    if why:
        raise RuntimeError(f"its textures can't be grouped: {why}")
    prims = j["meshes"][0]["primitives"]
    names = sorted(prims[0]["attributes"])
    first_tex = j["materials"][prims[0]["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    images, attrs, faces, charts_of = [], [], [], []
    centre, area, chart_src, offset = [], [], [], [0]
    for k, p in enumerate(prims):
        tex = j["materials"][p["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        uri = j["images"][j["textures"][tex]["source"]]["uri"]
        img = np.asarray(Image.open(src.parent / uri).convert("RGB"))
        images.append(img)
        h, w = img.shape[:2]
        offset.append(offset[-1] + w + 8)
        a = {n: meshclean._accessor(j, bufs, p["attributes"][n]) for n in names}
        I = meshclean._accessor(j, bufs, p["indices"]).astype(np.int64).reshape(-1, 3)
        attrs.append(a)
        faces.append(I)
        _, chart = np.unique(meshclean._components(I, len(a["POSITION"])), return_inverse=True)
        chart = chart.ravel()
        n = chart.max() + 1
        P = a["POSITION"].astype(np.float64)
        c = np.stack([np.bincount(chart, P[:, d], n) for d in range(3)], 1) / np.bincount(chart, minlength=n)[:, None]
        px = a["TEXCOORD_0"].astype(np.float64) * [w, h]
        lo, hi = np.full((n, 2), np.inf), np.full((n, 2), -np.inf)
        np.minimum.at(lo, chart, px)
        np.maximum.at(hi, chart, px)
        T = px[I]
        e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
        centre.append(c)
        area.append(np.bincount(chart[I[:, 0]], np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2, n) + 2 * (hi - lo).sum(1) + 4)
        chart_src.append(np.full(n, k))
        charts_of.append(chart)
    starts = np.cumsum([0] + [len(c) for c in centre])
    regions = _regions(np.vstack(centre), np.concatenate(area), REGION_FILL * REGION_SIDE ** 2)
    region_of = np.empty(starts[-1], np.int64)
    for r, idx in enumerate(regions):
        region_of[idx] = r
    face_start = np.cumsum([0] + [len(I) for I in faces])
    tag = f"{int(time.time()):x}"
    blob, views, accessors, new_prims, rows, order = bytearray(), [], [], [], [], []
    textures_out = []

    def accessor(values, kind: str, component: int, target: int | None, normalized=False, bounds=False) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": values.nbytes, **({"target": target} if target else {})})
        blob.extend(np.ascontiguousarray(values).tobytes())
        acc = {"bufferView": len(views) - 1, "componentType": component, "count": len(values), "type": kind}
        if normalized:
            acc["normalized"] = True
        if bounds:
            acc["min"], acc["max"] = [float(x) for x in values.min(0)], [float(x) for x in values.max(0)]
        accessors.append(acc)
        return len(accessors) - 1
    region_faces = [[] for _ in regions]
    for k, I in enumerate(faces):
        fr = region_of[starts[k] + charts_of[k][I[:, 0]]]
        for r in np.unique(fr):
            region_faces[r].append((k, np.flatnonzero(fr == r)))
    for r, parts in enumerate(region_faces):
        t0 = time.time()
        Is, olds, srcs, vals, nv = [], [], [], {n: [] for n in names}, 0
        for k, f in parts:
            I = faces[k][f]
            used, local = np.unique(I, return_inverse=True)
            h, w = images[k].shape[:2]
            Is.append(local.reshape(-1, 3) + nv)
            olds.append(attrs[k]["TEXCOORD_0"][used].astype(np.float64) * [w, h] + [offset[k], 0])
            srcs.append(np.full(len(used), k))
            for n in names:
                vals[n].append(attrs[k][n][used])
            nv += len(used)
            order.append(face_start[k] + f)
        I, old, src_of = np.vstack(Is), np.vstack(olds), np.concatenate(srcs)
        got = None
        for pad in (1, 2):
            got = _place(old, I, src_of, images, offset, pad, slow)
            if got[2]["corners_off"] <= BLEED:
                break
        uv, dst, checks = got
        if checks["covered_off"] > COVERED or checks["middles_off"] > BLEED:
            raise RuntimeError(f"region {r} didn't come out as it was: {checks}")
        name = f"{GROUP_PREFIX}{tag}-{r}.png"
        textures_out.append((name, dst))
        attributes = {}
        for n in names:
            a = j["accessors"][prims[0]["attributes"][n]]
            if n == "TEXCOORD_0":
                attributes[n] = accessor(uv.astype("<f4"), "VEC2", 5126, 34962)
            else:
                v = np.concatenate(vals[n])
                attributes[n] = accessor(v, a["type"], a["componentType"], 34962, a.get("normalized", False), n == "POSITION")
        new_prims.append({"attributes": attributes, "indices": accessor(I.astype("<u4").ravel(), "SCALAR", 5125, 34963),
                          "material": r, "mode": 4})
        rows.append({"texture": r, "image": name, "now": [dst.shape[1], dst.shape[0]], "faces": len(I), "from": [k for k, _ in parts],
                     "pad": pad, "seconds": round(time.time() - t0, 1), **checks})
        log(f"region {r} of {len(regions)}: {dst.shape[1]}x{dst.shape[0]}, {len(I):,} faces from {len(parts)} textures")
    order = np.concatenate(order)
    if len(order) != face_start[-1] or len(np.unique(order)) != len(order):
        raise RuntimeError("the regions' faces aren't the mesh's, each once")
    new = {k: v for k, v in j.items() if k not in ("accessors", "bufferViews", "buffers", "images", "textures", "materials", "meshes")}
    material = j["materials"][prims[0]["material"]]
    new["materials"] = [{**json.loads(json.dumps(material)), "pbrMetallicRoughness": {
        **material["pbrMetallicRoughness"], "baseColorTexture": {"index": r}}} for r in range(len(regions))]
    sampler = j["textures"][first_tex].get("sampler")
    new["textures"] = [{"source": r, **({"sampler": sampler} if sampler is not None else {})} for r in range(len(regions))]
    new["images"] = [{"uri": name} for name, _ in textures_out]
    new["meshes"] = [{**{k: v for k, v in j["meshes"][0].items() if k != "primitives"}, "primitives": new_prims}]
    blob.extend(b"\0" * (-len(blob) % 4))
    new["bufferViews"], new["buffers"], new["accessors"] = views, [{"byteLength": len(blob)}], accessors
    out.mkdir(parents=True, exist_ok=True)
    for name, dst in textures_out:
        Image.fromarray(dst).save(out / name)
    (out / ORDER_FILE).write_bytes(order.astype("<u4").tobytes())
    text = json.dumps(new).encode()
    text += b" " * (-len(text) % 4)
    tmp = (out / "mesh.glb").with_suffix(".partial")
    with open(tmp, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    tmp.replace(out / "mesh.glb")
    before = sum(i.shape[0] * i.shape[1] for i in images)
    after = sum(d.shape[0] * d.shape[1] for _, d in textures_out)
    record = {"source": src.name, "slow": slow, "grouped": len(regions), "order": ORDER_FILE, "pixels_before": before,
              "pixels_after": after, "share": round(after / before, 3) if before else 1.0, "seconds": round(time.time() - started),
              "textures": rows}
    (out / RECORD).write_text(json.dumps(record, indent=1))
    return record


def repack(src: Path, out: Path, slow: bool = True, log: Log = print) -> dict:
    """src (a GLB, its textures beside it) with its textures packed tighter, written to out/ as mesh.glb and its
    textures: grouped by place (regroup()) where wants_group() says, else each on its own. Returns what was done: each
    texture's size before and after, its border, and the checks.

    Raises:
        RuntimeError: if a texture's pixels didn't come out where they were (nothing is written then).
    """
    import numpy as np
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    started = time.time()
    if wants_group(src):
        return regroup(src, out, False, log)
    j, bufs = meshclean._read_glb(src)
    if any(i.get("bufferView") is not None for i in j.get("images", [])):
        raise RuntimeError("images inside the GLB aren't supported")
    replaced: dict[int, np.ndarray] = {}        # accessor: new texture coordinates
    renamed: dict[int, str] = {}                # image: its new file
    images, done = [], []
    prims = meshclean._primitives(j)

    def texture_of(p) -> int | None:
        if "material" not in p or "TEXCOORD_0" not in p["attributes"] or "indices" not in p:
            return None
        t = j["materials"][p["material"]].get("pbrMetallicRoughness", {}).get("baseColorTexture")
        return None if t is None or t.get("texCoord", 0) else t["index"]
    uses: dict[tuple, int] = {}          # how many primitives use each texture, image and set of texture coordinates
    for _, _, p in prims:
        t = texture_of(p)
        if t is not None:
            for key in (("t", t), ("i", j["textures"][t]["source"]), ("a", p["attributes"]["TEXCOORD_0"])):
                uses[key] = uses.get(key, 0) + 1
    for k, (mi, pi, p) in enumerate(prims):
        t = texture_of(p)
        if t is None:
            continue
        image, acc = j["textures"][t]["source"], p["attributes"]["TEXCOORD_0"]
        if max(uses[("t", t)], uses[("i", image)], uses[("a", acc)]) > 1:
            log(f"texture {k}: shared with another primitive, kept as it was")
            continue
        t0 = time.time()
        uri = j["images"][image]["uri"]
        pixels = np.asarray(Image.open(src.parent / uri).convert("RGB"))
        h, w = pixels.shape[:2]
        uv = meshclean._accessor(j, bufs, acc).astype(np.float64)
        I = meshclean._accessor(j, bufs, p["indices"]).astype(np.int64).reshape(-1, 3)
        got, pad = None, 1
        for pad in (1, 2):
            got = _packed(uv, I, pixels, pad, slow)
            if got is None or got[2]["corners_off"] <= BLEED:
                break
        row = {"texture": k, "image": uri, "was": [w, h], "seconds": None}
        if got is None or got[1].shape[0] * got[1].shape[1] >= w * h:
            row.update(now=[w, h], kept=True)
        else:
            new_uv, dst, checks = got
            if checks["covered_off"] > COVERED or checks["middles_off"] > BLEED:
                raise RuntimeError(f"texture {k} didn't come out as it was: {checks}")
            name = f"{Path(uri).stem}{SUFFIX}.png"
            images.append((name, dst))
            replaced[acc] = new_uv.astype("<f4")
            renamed[image] = name
            row.update(now=[dst.shape[1], dst.shape[0]], kept=False, pad=pad, **checks)
        row["seconds"] = round(time.time() - t0, 1)
        done.append(row)
        log(f"texture {k}: {w}x{h} -> {row['now'][0]}x{row['now'][1]}" + (" (kept)" if row["kept"] else f", border {pad}"))
    out.mkdir(parents=True, exist_ok=True)
    for name, dst in images:
        Image.fromarray(dst).save(out / name)
    for i, img in enumerate(j.get("images", [])):
        if i not in renamed and img.get("uri") and (src.parent / img["uri"]).is_file():
            shutil.copyfile(src.parent / img["uri"], out / img["uri"])
    _write(j, bufs, replaced, renamed, out / "mesh.glb")
    before = sum(r["was"][0] * r["was"][1] for r in done)
    after = sum(r["now"][0] * r["now"][1] for r in done)
    record = {"source": src.name, "slow": slow, "pixels_before": before, "pixels_after": after,
              "share": round(after / before, 3) if before else 1.0, "seconds": round(time.time() - started), "textures": done}
    (out / "texrepack.json").write_text(json.dumps(record, indent=1))
    return record


def _write(j: dict, bufs: list, replaced: dict, renamed: dict, dst: Path) -> None:
    """The GLB again with all its data in its BIN chunk, the accessors in `replaced` given new values (texture
    coordinates, as floats) and the images in `renamed` new files."""
    import copy
    import numpy as np
    new = copy.deepcopy(j)
    blob, views = bytearray(), []
    for i, a in enumerate(new.get("accessors", [])):
        values = replaced[i] if i in replaced else np.ascontiguousarray(meshclean._accessor(j, bufs, i))
        blob.extend(b"\0" * (-len(blob) % 4))
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": values.nbytes}
        target = j["bufferViews"][a["bufferView"]].get("target")
        if target:
            view["target"] = target
        views.append(view)
        blob.extend(values.tobytes())
        a.pop("byteOffset", None)
        a["bufferView"] = len(views) - 1
        if i in replaced:
            a.update(componentType=5126, count=len(values))
            a.pop("normalized", None)
            a["min"], a["max"] = [float(x) for x in values.min(0)], [float(x) for x in values.max(0)]
    blob.extend(b"\0" * (-len(blob) % 4))
    new["bufferViews"], new["buffers"] = views, [{"byteLength": len(blob)}]
    for i, name in renamed.items():
        new["images"][i]["uri"] = name
    text = json.dumps(new).encode()
    text += b" " * (-len(text) % 4)
    tmp = dst.with_suffix(".partial")
    with open(tmp, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    tmp.replace(dst)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: texrepack.py <mesh.glb> <out dir> [--fast]")
    rec = repack(Path(args[0]), Path(args[1]), slow="--fast" not in sys.argv)
    print(json.dumps({k: v for k, v in rec.items() if k != "textures"}))
