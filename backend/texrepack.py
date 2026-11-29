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
SUFFIX = "-tight"       # new images get new names: textures are cached a day under their own, without the mesh's version
VERSION = 1             # how textures are packed, in the record beside a mesh packed (RECORD)
RECORD = "texrepack.json"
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
        return json.loads(f.read(n))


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


def packed(mesh_dir: Path) -> dict | None:
    """Whether a mesh's textures have been packed tighter: install()'s record, if it's for its mesh.glb as it is now
    (texturing it again replaces that), or, for a mesh packed by hand before that record was kept (the 32 biggest, on
    Nov 28), its images being packed ones."""
    glb = mesh_dir / "mesh.glb"
    try:
        rec = json.loads((mesh_dir / RECORD).read_text())
        if rec.get("mesh") == stamp(glb):
            return rec
    except (OSError, ValueError, AttributeError):
        pass
    try:
        return {"by_hand": True} if any(Path(u).stem.endswith(SUFFIX) for u in images_of(glb)) else None
    except (OSError, ValueError, KeyError):
        return None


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
    if any(not t.get("kept") for t in rec.get("textures", [])):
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
    a = xatlas.Atlas()
    a.add_uv_mesh(old.astype(np.float32), I.astype(np.uint32))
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
    if len(vmap) != len(uv) or (vmap != np.arange(len(uv))).any() or (idx.reshape(-1, 3) != I).any():
        raise RuntimeError("xatlas changed the mesh's vertices or faces")
    roots = meshclean._components(I, len(uv))
    _, patch = np.unique(roots, return_inverse=True)
    patch = patch.ravel()
    n = patch.max() + 1
    lo_old = np.full((n, 2), np.inf)
    np.minimum.at(lo_old, patch, old)
    lo_new = np.full((n, 2), np.inf)
    np.minimum.at(lo_new, patch, nuv.astype(np.float64) * [a.width, a.height])
    move = np.round(lo_new - lo_old).astype(np.int64)     # whole pixels, so pixels copy across exactly
    new = old + move[patch]
    W, H = int(np.ceil(new[:, 0].max())) + pad + 1, int(np.ceil(new[:, 1].max())) + pad + 1     # cropped to what's used
    ch, y, x = _footprint(old, I, patch, w, h)
    dst = np.full((H, W, 3), 128, np.uint8)
    owner = np.full((H, W), -1, np.int64)
    clash = 0
    for ring in range(pad, -1, -1):     # the widest border first: each patch's own pixels last, over others' borders
        offs = [(dx, dy) for dx in range(-ring, ring + 1) for dy in range(-ring, ring + 1) if max(abs(dx), abs(dy)) == ring]
        for dx, dy in offs:
            sx, sy = np.clip(x + dx, 0, w - 1), np.clip(y + dy, 0, h - 1)
            tx, ty = sx + move[ch, 0], sy + move[ch, 1]
            ok = (tx >= 0) & (ty >= 0) & (tx < W) & (ty < H)
            dst[ty[ok], tx[ok]] = src[sy[ok], sx[ok]]
            if ring == 0:
                o = owner[ty[ok], tx[ok]]
                clash += int(((o >= 0) & (o != ch[ok])).sum())
                owner[ty[ok], tx[ok]] = ch[ok]
    middles = np.abs(_bilinear(src, old[I].mean(1)) - _bilinear(dst, new[I].mean(1))).max(1)
    corners = np.abs(_bilinear(src, old) - _bilinear(dst, new)).max(1)
    checks = {"patches": int(n), "pixels_of_two_patches": clash, "middles_off": round(float((middles > 0.5).mean()), 6),
              "corners_off": round(float((corners > 10).mean()), 6)}
    return new / [W, H], dst, checks


def repack(src: Path, out: Path, slow: bool = True, log: Log = print) -> dict:
    """src (a GLB, its textures beside it) with its textures packed tighter, written to out/ as mesh.glb and its
    textures. Returns what was done: each texture's size before and after, its border, and the checks.

    Raises:
        RuntimeError: if a texture's pixels didn't come out where they were (nothing is written then).
    """
    import numpy as np
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    started = time.time()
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
            if checks["pixels_of_two_patches"] or checks["middles_off"] > BLEED:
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
