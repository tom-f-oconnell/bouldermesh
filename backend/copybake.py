"""Viewing copies with a texture of their own ("baked"), for meshes whose simplified copies (glbpack.py) stop far short of
the faces wanted. A copy made the usual way keeps the mesh's own textures, so the simplifier has to keep every texture
patch's edge; on a mesh in many small patches (a big capture's 25.7M faces) those edges are most of it, and its preview
and middle copies stopped at 2.8M faces of the 150k and 500k wanted (The Crack V4, Dec 4, 2026). Ignoring the textures,
the same mesh simplifies to 150k faces within 0.06% of its size.

So here the mesh is simplified as one surface, its patches' edges joined where OpenMVS left them a little apart (within
WELD_SHARE of the median edge), and the copy is given a new texture: laid out by xatlas (in chunks of CHUNK_FACES, which
takes seconds where all at once took over half an hour for 580k faces), each of its pixels coloured from the mesh's own
textures at the nearest of its faces. Only copies that stalled are made so (stalled()), on machines only, as a job that
gives way to any other work there (remote_job.py --task bake; pullwork.YIELDING).

  packed/<stem>.<lod>.glb         the copy, as glbpack.py's (meshoptimizer's compression), its one image:
  <stem>.<lod>.baked.jpg          its texture, SIDES[lod] pixels a side, beside the mesh (where its address leads: the
                                  server serves a mesh's files from its folder only)
  packed/<stem>.<lod>.faces.bin   for each of its faces a face of the mesh's it shares a corner with, as glbpack.py's

Holds marked on the mesh are kept closer to the source as in glbpack.mjs (keepHolds()), and a cleanup's cut too.
"""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

import glbpack
import meshclean

Log = Callable[[str], None]
BAKE = 2                            # how copies are baked: a record's "baked" says which, to make them again when it changes
                                    # (2: texture shared by the source's own pixels, not by area, Dec 13, 2026)
SIDES = {"preview": 2048, "middle": 4096}
ERRORS = {"preview": 0.01, "middle": 0.002}     # glbpack.mjs's PREVIEW_ERROR and MIDDLE_ERROR
STALLED = 1.5                       # a copy with more than this many times the faces wanted is baked
WELD_SHARE = 1 / 8                  # of the median edge: positions this close are one, closing patches' edges
CHUNK_FACES = 8000                  # faces of each part xatlas lays out on its own
GUTTER = 8                          # pixels each patch's colours are carried out past its edge, for mipmaps
FILL = 0.6                          # of a copy's image its layout is planned to cover (xatlas packs about so tightly)
LEAST_TEXELS = 4                    # each copy face's texels at the least, however few the source has there
NEAR = 8                            # source faces whose pixels per square metre a copy's face takes the median of
QUALITY = 88                        # its JPEG's
LACKED = "this machine's image hasn't xatlas, scipy or node"


def available() -> bool:
    import importlib.util
    return glbpack.available() and all(importlib.util.find_spec(m) for m in ("xatlas", "numpy", "PIL", "scipy"))


def texture_name(src: Path, lod: str) -> str:
    """A baked copy's texture, beside src: not a name texrepack.py's regions have (the viewer's REGION_URI)."""
    return f"{src.stem}.{lod}.baked.jpg"


def stalled(rec: dict | None) -> dict[str, int]:
    """The copies of a record (glbpack.record()) to bake, by lod: those made the usual way with over STALLED times the
    faces wanted, and those baked before BAKE was raised, to that many faces. (Those baked were never baked again before,
    whatever BAKE was: 7d38463's raise left the Crack's copies starved of texture, black triangles over the rock, Dec 15.)"""
    out = {}
    for lod, target in (("preview", (rec or {}).get("preview_target")), ("middle", (rec or {}).get("middle_target"))):
        got = (rec or {}).get(lod) or {}
        baked = got.get("baked")
        if target and (baked.get("version") != BAKE if baked else got.get("faces", 0) > STALLED * target):
            out[lod] = int(target)
    return out


def mem_gb(src: Path) -> float:
    """About the memory baking src's copies takes at most, in GB: 5.8 GB for 25.7M faces and 650 MB of PNGs."""
    return round(1.0 + meshclean.faces_in(src) * 200 / 1e9 + src.stat().st_size / 1e9, 1)


def _read(src: Path):
    """src's faces as one mesh: positions, texture coordinates, faces, each face's image, and the images' files."""
    import numpy as np
    j, bufs = meshclean._read_glb(src)
    Ps, Us, Fs, which, images, offset = [], [], [], [], [], 0
    for _, _, p in meshclean._primitives(j):
        P = meshclean._accessor(j, bufs, p["attributes"]["POSITION"])
        U = meshclean._accessor(j, bufs, p["attributes"]["TEXCOORD_0"])
        I = meshclean._accessor(j, bufs, p["indices"]).reshape(-1, 3).astype(np.int64)
        tex = j["materials"][p["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        uri = j["images"][j["textures"][tex]["source"]]["uri"]
        if uri not in images:
            images.append(uri)
        Ps.append(np.asarray(P, np.float32)); Us.append(np.asarray(U, np.float32)); Fs.append(I + offset)
        which.append(np.full(len(I), images.index(uri), np.int32))
        offset += len(P)
    return np.vstack(Ps), np.vstack(Us), np.vstack(Fs), np.concatenate(which), images


def _welded(P, F):
    """Positions within WELD_SHARE of the median edge as one: (positions, faces of them, which of F's faces those are,
    and for each of P's vertices its welded one). Faces that come to have two corners in one place are left out.

    Two grids of that size, the second offset by half a cell, join what either puts in one cell: one grid alone leaves
    apart the pairs a cell's side runs between, a third of them where corners are a fifth of a cell apart."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    some = F[:: max(1, len(F) // 200_000)]
    q = float(np.median(np.linalg.norm(P[some[:, 0]] - P[some[:, 1]], axis=1))) * WELD_SHARE or 1e-9
    cells = []
    for shift in (0.0, 0.5):
        _, c = np.unique(np.floor(P / q + shift).astype(np.int64), axis=0, return_inverse=True)
        cells.append(c.ravel())
    a, b = cells
    na = int(a.max()) + 1
    pairs = np.unique(a * (int(b.max()) + 1) + b)
    del cells
    ea, eb = pairs // (int(b.max()) + 1), pairs % (int(b.max()) + 1) + na
    n = na + int(b.max()) + 1
    _, comp = connected_components(coo_matrix((np.ones(len(pairs), np.int8), (ea, eb)), shape=(n, n)), directed=False)
    _, first, weld = np.unique(comp[a], return_index=True, return_inverse=True)
    weld = weld.ravel()
    W = weld[F]
    kept = np.nonzero((W[:, 0] != W[:, 1]) & (W[:, 1] != W[:, 2]) & (W[:, 0] != W[:, 2]))[0]
    return P[first], W[kept], kept, weld


def _simplify(V, W, want: int, error: float, lock, holds: dict | None, work: Path):
    """glbpack.mjs --simplify: W's faces simplified to about want; returns them and what it said."""
    import numpy as np
    (work / "V.f32").write_bytes(np.ascontiguousarray(V, np.float32).tobytes())
    (work / "F.u32").write_bytes(np.ascontiguousarray(W, np.uint32).tobytes())
    extra = []
    if lock is not None and lock.any():
        (work / "lock.u8").write_bytes(lock.astype(np.uint8).tobytes())
        extra.append(f"--lock={work / 'lock.u8'}")
    if holds:
        (work / "holds.json").write_text(json.dumps(holds))
        extra.append(f"--holds={work / 'holds.json'}")
    nice = ["nice", "-n", "15"] if shutil.which("nice") else []
    r = subprocess.run([*nice, *glbpack.runtime(), "--simplify", str(work / "V.f32"), str(work / "F.u32"), str(work / "S.u32"),
                        str(want), str(error), *extra], capture_output=True, text=True, timeout=3600)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or [f"exit status {r.returncode}"])[-1])
    return np.frombuffer((work / "S.u32").read_bytes(), np.uint32).reshape(-1, 3).astype(np.int64), json.loads(r.stdout.strip().splitlines()[-1])


def _density(P, U, F, which, images: list[Path]):
    """For each of F's faces, the pixels of its image it has per unit of its area."""
    import numpy as np
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    wh = np.zeros(len(images))
    for k, path in enumerate(images):
        with Image.open(path) as im:      # its header only
            wh[k] = im.size[0] * im.size[1]
    out = np.empty(len(F), np.float32)
    for lo in range(0, len(F), 2_000_000):
        f = F[lo:lo + 2_000_000]
        a = np.linalg.norm(np.cross(P[f[:, 1]] - P[f[:, 0]], P[f[:, 2]] - P[f[:, 0]]), axis=1)
        u1, u2 = U[f[:, 1]] - U[f[:, 0]], U[f[:, 2]] - U[f[:, 0]]
        out[lo:lo + 2_000_000] = np.abs(u1[:, 0] * u2[:, 1] - u1[:, 1] * u2[:, 0]) * wh[which[lo:lo + 2_000_000]] / np.maximum(a, 1e-12)
    return out


def _source_pixels(V, S, tree, density):
    """For each of faces S (of positions V), about how many pixels the source has of it: its area by the median pixels
    per area of the NEAR source faces nearest its middle (tree: a cKDTree of the source's faces' middles)."""
    import numpy as np
    _, near = tree.query(V[S].mean(axis=1), k=NEAR, workers=-1)
    area = np.linalg.norm(np.cross(V[S[:, 1]] - V[S[:, 0]], V[S[:, 2]] - V[S[:, 0]]), axis=1) / 2
    return np.median(density[near], axis=1) * area


def _shares(pixels, areas, budget: float):
    """Texels for faces of areas the source has pixels of, adding to budget: by area times the square root of the
    source's pixels per area, and as many as the source has at most (LEAST_TEXELS at the least, or a quarter of an even
    share where that's less: a tile's 40k faces have about 4 each).

    By area alone, the big faces the photos saw least took most of the image; by the source's pixels alone, parts the
    photos saw from close took it from parts seen well enough, which came out softer than by area; the square root
    between them did as well as the better of the two on each (The Crack's and Distortion's copies and tiles, Dec 13)."""
    import numpy as np
    least = min(LEAST_TEXELS, budget / max(len(pixels), 1) / 4)
    hi = np.maximum(pixels, least)
    if hi.sum() <= budget:
        return hi * (budget / hi.sum())
    w = np.sqrt(np.maximum(areas, 0) * np.maximum(pixels, 0))
    lo_c, hi_c = 0.0, budget / max(float(w.sum()), 1e-30)
    while np.clip(hi_c * w, least, hi).sum() < budget:
        hi_c *= 2
    for _ in range(60):
        c = (lo_c + hi_c) / 2
        lo_c, hi_c = (lo_c, c) if np.clip(c * w, least, hi).sum() > budget else (c, hi_c)
    return np.clip(lo_c * w, least, hi)


def _atlas(V, F, side: int, pixels=None):
    """A texture layout for faces F of positions V, by xatlas in parts of about CHUNK_FACES (split by halving the
    longest side): (positions, texture coordinates 0-1, faces of them, each new vertex's vertex of V).

    pixels: _source_pixels()'s, for each part a share of the image by the source's own pixels of it rather than by
    area. A copy's biggest faces are mostly where the photos saw least (far ground, the backs of things): by area they
    took most of the image, more than the source has there, and left 67-93% of the faces of The Crack's and
    Distortion's copies under half a texel (Dec 13, 2026). Laid out so (tiles' too), square, in an image of side x
    side."""
    import numpy as np
    import xatlas
    # laid out at a size of about 1: xatlas leaves out faces under its own least area, so a part of a few millimetres
    # (Epitaph's, of 40k faces in 7 mm) had none left, and no image. Its layout is the same at any scale.
    u0 = np.unique(F)
    lo, size = V[u0].min(axis=0), float(np.ptp(V[u0], axis=0).max()) or 1.0
    # in float64, and each part about its own middle below: a mesh's far vertices (bad depths, as Green Wall Boulder's
    # 61k at up to 5e6) put lo so far off that its rock, in float32, fell on a few points, and xatlas corrupted its heap
    # laying them out ("malloc(): invalid next size", Dec 16, 2026)
    V0, V = V, (V.astype(np.float64) - lo) / size
    centre = V[F].mean(axis=1)
    parts = [np.arange(len(F))]
    while max(len(p) for p in parts) > CHUNK_FACES:
        parts.sort(key=len)
        big = parts.pop()
        c = centre[big]
        o = np.argsort(c[:, int(np.argmax(np.ptp(c, axis=0)))], kind="stable")
        parts += [big[o[: len(o) // 2]], big[o[len(o) // 2:]]]
    areas = np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 2
    want = None if pixels is None else _shares(pixels, areas, FILL * side * side)
    a, used = xatlas.Atlas(), []
    for p in parts:
        u, inv = np.unique(F[p], return_inverse=True)
        used.append(u)
        grow = 1.0 if want is None else float(np.sqrt(want[p].sum() / max(areas[p].sum(), 1e-20)))   # its texels a side
        a.add_mesh((V[u] - V[u].mean(axis=0)) * grow, inv.reshape(-1, 3).astype(np.uint32))
    if want is None:
        area = float(areas.sum())
        po = xatlas.PackOptions()
        po.padding = 2
        po.bilinear = True
        po.texels_per_unit = float(side * np.sqrt(FILL / max(area, 1e-12)))    # about side x side once packed
        a.generate(xatlas.ChartOptions(), po, verbose=False)
        if a.atlas_count != 1:
            raise RuntimeError(f"xatlas made {a.atlas_count} images of the layout, not one")
    else:
        tpu = 1.0
        for _ in range(30):     # into one square image of side, a little smaller each time it doesn't fit
            po = xatlas.PackOptions()
            po.padding = 2
            po.bilinear = True
            po.resolution = side
            po.texels_per_unit = tpu
            a.generate(xatlas.ChartOptions(), po, verbose=False)
            if a.atlas_count == 1:
                break
            tpu *= 0.93
        else:
            raise RuntimeError(f"xatlas made {a.atlas_count} images of the layout, not one")
    Vs, UVs, Fs, of, n = [], [], [], [], 0
    V = V0
    for k, u in enumerate(used):
        vmap, idx, uv = a.get_mesh(k)
        Vs.append(V[u[vmap]]); UVs.append(uv); Fs.append(idx.reshape(-1, 3).astype(np.int64) + n); of.append(u[vmap])
        n += len(vmap)
    return np.vstack(Vs), np.vstack(UVs).astype(np.float32), np.vstack(Fs), np.concatenate(of)


def _bake(Va, UVa, Fa, side: int, P, U, F, which, images: list[Path], tree):
    """The texture of faces Fa (positions Va, texture coordinates UVa), side x side: each pixel of a face coloured from
    the source (P, U, F, which image, images) at its nearest face (tree: a cKDTree of F's centres)."""
    import numpy as np
    from PIL import Image, ImageDraw
    Image.MAX_IMAGE_PIXELS = None
    ids = Image.new("I", (side, side), -1)
    draw = ImageDraw.Draw(ids)
    px = UVa.astype(np.float64) * side
    for k, (a, b, c) in enumerate(Fa):
        draw.polygon([tuple(px[a]), tuple(px[b]), tuple(px[c])], fill=k)
    ids = np.asarray(ids, np.int64)
    ys, xs = np.nonzero(ids >= 0)
    f = ids[ys, xs]
    q = np.c_[xs + 0.5, ys + 0.5]
    A, B, C = px[Fa[f, 0]], px[Fa[f, 1]], px[Fa[f, 2]]
    l1, l2 = _bary2(B - A, C - A, q - A)
    X = Va[Fa[f, 0]] * (1 - l1 - l2)[:, None] + Va[Fa[f, 1]] * l1[:, None] + Va[Fa[f, 2]] * l2[:, None]
    del A, B, C, q
    _, near = tree.query(X, k=1, workers=-1)
    a, b, c = P[F[near, 0]], P[F[near, 1]], P[F[near, 2]]
    m1, m2 = _bary3(a, b - a, c - a, X)
    uv = U[F[near, 0]] * (1 - m1 - m2)[:, None] + U[F[near, 1]] * m1[:, None] + U[F[near, 2]] * m2[:, None]
    img = which[near]
    out = np.zeros((side, side, 3), np.uint8)
    for k, path in enumerate(images):
        sel = np.nonzero(img == k)[0]
        if not len(sel):
            continue
        with Image.open(path) as im:
            tex = np.asarray(im.convert("RGB"))
        h, w = tex.shape[:2]
        x, y = uv[sel, 0] * w - 0.5, uv[sel, 1] * h - 0.5
        x0, y0 = np.clip(np.floor(x).astype(np.int64), 0, w - 2), np.clip(np.floor(y).astype(np.int64), 0, h - 2)
        fx, fy = np.clip(x - x0, 0, 1)[:, None], np.clip(y - y0, 0, 1)[:, None]
        col = (tex[y0, x0] * (1 - fx) * (1 - fy) + tex[y0, x0 + 1] * fx * (1 - fy) + tex[y0 + 1, x0] * (1 - fx) * fy
               + tex[y0 + 1, x0 + 1] * fx * fy)
        out[ys[sel], xs[sel]] = np.clip(col.round(), 0, 255).astype(np.uint8)
        del tex
    filled = ids >= 0
    for _ in range(GUTTER):     # each empty pixel beside coloured ones takes their mean
        acc, n = np.zeros((side, side, 3), np.float32), np.zeros((side, side), np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            had = np.roll(filled, (dy, dx), (0, 1))
            acc += np.roll(out, (dy, dx), (0, 1)) * had[..., None]
            n += had
        new = ~filled & (n > 0)
        out[new] = (acc[new] / n[new, None]).astype(np.uint8)
        filled |= new
    return out


def _bary2(e0, e1, d):
    """Barycentric coordinates (of the second and third corners) of 2D points, clamped into their triangles."""
    import numpy as np
    den = e0[:, 0] * e1[:, 1] - e1[:, 0] * e0[:, 1]
    den = np.where(den == 0, 1e-12, den)
    return _clamped((d[:, 0] * e1[:, 1] - e1[:, 0] * d[:, 1]) / den, (e0[:, 0] * d[:, 1] - d[:, 0] * e0[:, 1]) / den)


def _bary3(a, e0, e1, X):
    """Those of the nearest point of each triangle (corner a, edges e0 and e1) to X's, clamped into it."""
    import numpy as np
    d = X - a
    d00, d01, d11 = (e0 * e0).sum(1), (e0 * e1).sum(1), (e1 * e1).sum(1)
    d20, d21 = (d * e0).sum(1), (d * e1).sum(1)
    den = d00 * d11 - d01 * d01
    den = np.where(den == 0, 1e-20, den)
    return _clamped((d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den)


def _clamped(l1, l2):
    import numpy as np
    l1, l2 = np.clip(l1, 0, 1), np.clip(l2, 0, 1)
    s = l1 + l2
    over = s > 1
    l1[over] /= s[over]
    l2[over] /= s[over]
    return l1, l2


def _plain_glb(path: Path, V, UV, F, image: str) -> None:
    """A GLB of one primitive: positions, texture coordinates and faces, its texture the image beside it."""
    import numpy as np
    pos, tc, ind = np.ascontiguousarray(V, "<f4"), np.ascontiguousarray(UV, "<f4"), np.ascontiguousarray(F, "<u4").ravel()
    blob = pos.tobytes() + tc.tobytes() + ind.tobytes()
    j = {"asset": {"version": "2.0", "generator": "BoulderMesh copybake.py"}, "scene": 0, "scenes": [{"nodes": [0]}],
         "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
         "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0}}],
         "extensionsUsed": ["KHR_materials_unlit"], "textures": [{"source": 0}], "images": [{"uri": image}],
         "buffers": [{"byteLength": len(blob)}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes, "target": 34962},
                         {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": tc.nbytes, "target": 34962},
                         {"buffer": 0, "byteOffset": pos.nbytes + tc.nbytes, "byteLength": ind.nbytes, "target": 34963}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
                       {"bufferView": 1, "componentType": 5126, "count": len(tc), "type": "VEC2"},
                       {"bufferView": 2, "componentType": 5125, "count": len(ind), "type": "SCALAR"}]}
    j["materials"][0]["extensions"] = {"KHR_materials_unlit": {}}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A)
                     + text + struct.pack("<II", len(blob), 0x004E4942) + blob)


def bake(src: Path, out: Path, wants: dict[str, int], holds: dict | None = None, hidden: bytes | None = None,
         log: Log = print) -> dict:
    """Bake src's copies of wants ({lod: faces}) into out/: <lod>.glb, <lod>.faces.bin and texture_name(); returns
    {lod: {"bytes", "faces", "error", "held", "baked": {"version", "side", "texture", "seconds"}}}.

    Args:
        holds: glbpack.holds_of()'s, kept closer.
        hidden: glbpack.hidden_faces()'s, a byte a face: no copy's face is on both sides of a cut.
    """
    import numpy as np
    from PIL import Image
    from scipy.spatial import cKDTree
    began = time.time()
    P, U, F, which, images = _read(src)
    if hidden is not None and len(hidden) != len(F):
        raise ValueError("the hidden faces aren't this mesh's")
    V, W, kept, weld = _welded(P, F)
    lock = None
    if hidden is not None:      # vertices with faces hidden and shown both
        h = np.frombuffer(hidden, np.uint8)[kept].astype(bool)
        seen = np.zeros(len(V), np.uint8)
        np.bitwise_or.at(seen, W[h].ravel(), 2)
        np.bitwise_or.at(seen, W[~h].ravel(), 1)
        lock = seen == 3
    corner = np.zeros(len(V), np.int64)     # for each welded vertex, a source face it's a corner of
    corner[W.ravel()] = np.repeat(kept, 3)
    tree = cKDTree(P[F].mean(axis=1))
    density = _density(P, U, F, which, [src.parent / u for u in images])
    log(f"baked copies: {len(F)} faces read and welded to {len(W)} in {time.time() - began:.0f} s")
    made = {}
    out.mkdir(parents=True, exist_ok=True)
    for lod, want in wants.items():
        t = time.time()
        with tempfile.TemporaryDirectory(prefix="bm-bake-", dir=out) as td:
            work = Path(td)
            S, said = _simplify(V, W, want, ERRORS[lod], lock, holds, work)
            Va, UVa, Fa, of = _atlas(V, S, SIDES[lod], _source_pixels(V, S, tree, density))
            pixels = _bake(Va, UVa, Fa, SIDES[lod], P, U, F, which, [src.parent / u for u in images], tree)
            name = texture_name(src, lod)
            Image.fromarray(pixels).save(out / name, quality=QUALITY)
            _plain_glb(work / "plain.glb", Va, UVa, Fa, name)
            (work / "packed").mkdir()
            glbpack.make(work / "plain.glb", work / "packed", 0, 0, set(), {})     # compressed as the copy of every face is
            order = np.frombuffer((work / "packed" / "full.faces.bin").read_bytes(), "<u4")
            corners = of[Fa[order]]
            pick = corners[:, 0].copy()
            if lock is not None:    # a corner not on the cut, if it has one, for which side it's on
                for k in (1, 2):
                    other = lock[pick] & ~lock[corners[:, k]]
                    pick[other] = corners[other, k]
            origin = corner[pick]
            shutil.move(str(work / "packed" / "full.glb"), str(out / f"{lod}.glb"))
            (out / f"{lod}.faces.bin").write_bytes(origin.astype("<u4").tobytes())
        made[lod] = {"bytes": (out / f"{lod}.glb").stat().st_size, "faces": int(len(Fa)), "error": said["error"],
                     **({"held": said["held"]} if said.get("held") else {}),
                     "baked": {"version": BAKE, "side": SIDES[lod], "texture": name, "seconds": round(time.time() - t, 1)}}
        log(f"baked copies: {lod} of {len(Fa)} faces and a {SIDES[lod]}-pixel texture in {time.time() - t:.0f} s")
        del pixels
    return made
