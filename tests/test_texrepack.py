#!/usr/bin/env python3
"""Packing a mesh's textures tighter (texrepack.py), on a small GLB built here: a texture of scattered patches, one a
single patch fills, and a primitive with none. Offline; needs xatlas, numpy and Pillow.

Run: python3 tests/test_texrepack.py
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import meshclean  # noqa: E402
import texrepack  # noqa: E402

if not texrepack.available():
    print("xatlas, numpy or Pillow not installed: skipping (meshes' textures are then kept as OpenMVS made them)")
    sys.exit(0)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402


def write_glb(path: pathlib.Path, prims: list[dict]) -> None:
    """Primitives of positions, texture coordinates (if any) and triangles, each with its own texture file if it has one."""
    blob, views, accessors, out, images = bytearray(), [], [], [], []

    def add(values, kind, component, target):
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": values.nbytes, "target": target})
        blob.extend(values.tobytes())
        a = {"bufferView": len(views) - 1, "componentType": component, "count": len(values), "type": kind}
        if kind == "VEC3":
            a["min"], a["max"] = [float(x) for x in values.min(0)], [float(x) for x in values.max(0)]
        accessors.append(a)
        return len(accessors) - 1
    for p in prims:
        q = {"attributes": {"POSITION": add(np.asarray(p["P"], "<f4"), "VEC3", 5126, 34962)},
             "indices": add(np.asarray(p["I"], "<u4").ravel(), "SCALAR", 5125, 34963)}
        if "uv" in p:
            q["attributes"]["TEXCOORD_0"] = add(np.asarray(p["uv"], "<f4"), "VEC2", 5126, 34962)
            images.append({"uri": p["image"]})
            q["material"] = len(images) - 1
        out.append(q)
    blob.extend(b"\0" * (-len(blob) % 4))
    j = {"asset": {"version": "2.0", "generator": "OpenMVS"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "meshes": [{"primitives": out}], "images": images, "samplers": [{"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071}],
         "textures": [{"source": k, "sampler": 0} for k in range(len(images))],
         "materials": [{"doubleSided": True, "extensions": {"KHR_materials_unlit": {}},
                        "pbrMetallicRoughness": {"baseColorTexture": {"index": k}, "metallicFactor": 0.0}} for k in range(len(images))],
         "extensionsUsed": ["KHR_materials_unlit"], "bufferViews": views, "accessors": accessors, "buffers": [{"byteLength": len(blob)}]}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


rng = np.random.default_rng(0)
S = 256
# texture 0: 36 patches of 2 x 2 squares (8 faces), 12 pixels a side, scattered 40 pixels apart: 5% of it used
P, uv, I = [], [], []
for a in range(6):
    for b in range(6):
        base = len(P)
        for i in range(3):
            for k in range(3):
                P.append((a * 3 + i, b * 3 + k, 0.1 * a))
                uv.append(((8 + 40 * a + 6 * i) / S, (8 + 40 * b + 6 * k) / S))
        for i in range(2):
            for k in range(2):
                v = base + 3 * i + k
                I += [(v, v + 3, v + 1), (v + 3, v + 4, v + 1)]
# texture 1: one patch filling it, which can't be packed smaller; and a primitive with no texture
full = {"P": [(0, 0, 5), (1, 0, 5), (0, 1, 5), (1, 1, 5)], "uv": [(0, 0), (1, 0), (0, 1), (1, 1)], "I": [(0, 1, 2), (1, 3, 2)], "image": "tex_1.png"}
bare = {"P": [(0, 0, 9), (1, 0, 9), (0, 1, 9)], "I": [(0, 1, 2)]}

with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    y, x = np.mgrid[0:S, 0:S]          # smooth, as photos mostly are, with a little noise: each pixel its own
    smooth = np.stack([128 + 100 * np.sin(x / (20 + 3 * c) + c) * np.cos(y / (25 + 3 * c)) for c in range(3)], -1)
    Image.fromarray(np.clip(smooth + rng.integers(-3, 4, (S, S, 3)), 0, 255).astype(np.uint8)).save(d / "tex_0.png")
    Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)).save(d / "tex_1.png")
    write_glb(d / "mesh.glb", [{"P": P, "uv": uv, "I": I, "image": "tex_0.png"}, full, bare])
    j0, b0 = meshclean._read_glb(d / "mesh.glb")
    P0, I0, _ = meshclean._geometry(j0, b0)

    for slow in (False, True):
        out = d / f"out-{slow}"
        lines = []
        rec = texrepack.repack(d / "mesh.glb", out, slow=slow, log=lines.append)
        t0, t1 = rec["textures"]
        # patches cut from far apart in the old texture, of different colours: with 1 pixel between them, their edges
        # would take each other's colours, so they get 2
        assert not t0["kept"] and t0["pad"] == 2 and t0["corners_off"] <= texrepack.BLEED and t0["now"][0] * t0["now"][1] < 0.25 * S * S, t0
        assert t0["covered_off"] == 0 and t0["middles_off"] == 0 and t0["patches"] == 36, t0
        assert t1["kept"] and t1["now"] == [64, 64], "a texture that's no smaller packed is kept as it was"
        # its shape alone unchanged: what was worked out on it meanwhile (a cleanup, texturing again) still fits
        assert texrepack.shape_stamp(out / "mesh.glb") == texrepack.shape_stamp(d / "mesh.glb") is not None
        assert len(rec["textures"]) == 2 and rec["share"] < 0.3 and len(lines) == 2, (rec, lines)
        assert sorted(p.name for p in out.iterdir()) == ["mesh.glb", "tex_0-tight.png", "tex_1.png", "texrepack.json"]
        assert json.loads((out / "texrepack.json").read_text()) == rec

        # the same faces and positions, in the same order; texture coordinates moved, by whole pixels
        j, bufs = meshclean._read_glb(out / "mesh.glb")
        P1, I1, _ = meshclean._geometry(j, bufs)
        assert np.array_equal(P0, P1) and np.array_equal(I0, I1)
        assert j["images"] == [{"uri": "tex_0-tight.png"}, {"uri": "tex_1.png"}] and j["samplers"] == j0["samplers"]
        assert len(j["buffers"]) == 1 and "uri" not in j["buffers"][0], "everything in the BIN chunk"
        prims = [p for _, _, p in meshclean._primitives(j)]
        new_uv = meshclean._accessor(j, bufs, prims[0]["attributes"]["TEXCOORD_0"]).astype(np.float64)
        img = np.asarray(Image.open(out / "tex_0-tight.png"))
        H, W = img.shape[:2]
        shift = new_uv * [W, H] - np.asarray(uv) * S
        assert np.allclose(shift, np.round(shift), atol=1e-3), "moved by whole pixels"
        # every pixel a face touches, the same colour in the same place on it
        old_img = np.asarray(Image.open(d / "tex_0.png"))
        T_old, move = np.asarray(uv)[np.asarray(I)] * S, np.round(shift).astype(int)[np.asarray(I)[:, 0]]
        for wa, wb in ((1 / 3, 1 / 3), (0.1, 0.1), (0.8, 0.1), (0.1, 0.8)):
            po = np.floor(T_old[:, 0] * (1 - wa - wb) + T_old[:, 1] * wa + T_old[:, 2] * wb).astype(int)
            pn = po + move
            assert (old_img[po[:, 1], po[:, 0]] == img[pn[:, 1], pn[:, 0]]).all()
        assert np.array_equal(meshclean._accessor(j, bufs, prims[1]["attributes"]["TEXCOORD_0"]),
                              np.asarray(full["uv"], "f4")), "the texture kept keeps its coordinates"
    print("repacking OK")

    # where neighbouring patches' colours are alike, as on most of a rock, 1 pixel between them does
    flat = Image.fromarray(np.clip(120 + rng.integers(-2, 3, (S, S, 3)), 0, 255).astype(np.uint8))
    (d / "flat").mkdir()
    flat.save(d / "flat" / "tex_0.png")
    Image.open(d / "tex_1.png").save(d / "flat" / "tex_1.png")
    (d / "flat" / "mesh.glb").write_bytes((d / "mesh.glb").read_bytes())
    t0 = texrepack.repack(d / "flat" / "mesh.glb", d / "flat-out", slow=False, log=lambda line: None)["textures"][0]
    assert t0["pad"] == 1 and t0["corners_off"] == 0, t0
    print("1-pixel borders OK")

    # the GLB it writes is one the viewer's packing takes
    import glbpack
    if glbpack.available():
        packed = glbpack.pack(out / "mesh.glb", lambda line: None, preview_faces=0)
        assert packed["full"]["faces"] == len(I0), packed
        print("packed for viewing OK")

    # on a machine (remote_job.py --task repack): mesh/ in; out/ the new mesh.glb, the texture packed again and the
    # record, not the texture kept as it was (the server has it)
    job = d / "job"
    (job / "mesh").mkdir(parents=True)
    for f in ("mesh.glb", "tex_0.png", "tex_1.png"):
        shutil.copy(d / f, job / "mesh" / f)
    (job / "task.json").write_text(json.dumps({"slow": False}))
    r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(job), "--task", "repack"], capture_output=True,
                       text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    assert sorted(f.name for f in (job / "out").iterdir()) == ["mesh.glb", "tex_0-tight.png", "texrepack.json"], list((job / "out").iterdir())
    assert "@@progress repack 1.0000" in r.stdout and '@@result {"mesh": "", "files": ["mesh.glb", "tex_0-tight.png", "texrepack.json"]' in r.stdout, r.stdout
    print("on a machine OK")

    # put in place (texrepack.install()): the old mesh and the texture replaced kept in texture-before/, that texture's
    # JPEG copies dropped (not the new one's, made since), and the record beside it, for the mesh.glb as it is now
    site = d / "site"
    (site / "smaller").mkdir(parents=True)
    for f in ("mesh.glb", "tex_0.png", "tex_1.png"):
        shutil.copy(d / f, site / f)
    for n in ("tex_0-2048.jpg", "tex_0-4096.jpg", "tex_1-2048.jpg", "tex_0-tight-2048.jpg"):
        (site / "smaller" / n).write_bytes(b"jpeg")
    assert texrepack.packed(site) is None and texrepack.faces_in(site / "mesh.glb") == len(I0)
    said = []
    rec = texrepack.install(site, job / "out", said.append)
    assert texrepack.packed(site) == json.loads(json.dumps(rec)) and rec["mesh"] == texrepack.stamp(site / "mesh.glb"), rec
    assert texrepack.images_of(site / "mesh.glb") == ["tex_0-tight.png", "tex_1.png"] and "1 replaced" in said[0], said
    assert (site / "mesh.glb").read_bytes() == (job / "out" / "mesh.glb").read_bytes()
    assert (site / "tex_0-tight.png").exists() and not (site / "tex_0.png").exists()
    assert sorted(f.name for f in (site / "texture-before").iterdir()) == ["info.json", "mesh.glb", "tex_0.png"]
    assert (site / "texture-before" / "mesh.glb").read_bytes() == (d / "mesh.glb").read_bytes()
    assert sorted(f.name for f in (site / "smaller").iterdir()) == ["tex_0-tight-2048.jpg", "tex_1-2048.jpg"], list((site / "smaller").iterdir())
    # textured again since (a new mesh.glb): not packed any more; and one packed by hand, before the record, is
    (site / "mesh.glb").write_bytes((d / "mesh.glb").read_bytes())
    assert texrepack.packed(site) is None
    (site / texrepack.RECORD).unlink()
    shutil.copy(job / "out" / "mesh.glb", site / "mesh.glb")
    assert texrepack.packed(site) == {"by_hand": True}
    # what comes back with another shape changes nothing
    (site / "mesh.glb").write_bytes((d / "mesh.glb").read_bytes())
    bad = d / "bad"
    shutil.copytree(job / "out", bad)
    write_glb(bad / "mesh.glb", [{"P": P, "uv": uv, "I": I[:-1], "image": "tex_0-tight.png"}, full, bare])
    try:
        texrepack.install(site, bad, said.append)
        raise AssertionError("another shape installed")
    except RuntimeError as e:
        assert "hasn't the mesh's own" in str(e), e
    assert (site / "mesh.glb").read_bytes() == (d / "mesh.glb").read_bytes() and not (site / texrepack.RECORD).exists()
    # none smaller: the mesh left as it was, its record kept so it isn't sent again
    kept = d / "kept-out"
    kept.mkdir()
    shutil.copy(d / "mesh.glb", kept / "mesh.glb")
    (kept / texrepack.RECORD).write_text(json.dumps({"share": 1.0, "textures": [{"kept": True}, {"kept": True}]}))
    before = (site / "mesh.glb").read_bytes()
    texrepack.install(site, kept, said.append)
    assert (site / "mesh.glb").read_bytes() == before and texrepack.packed(site)["share"] == 1.0 and "left as they were" in said[-1]
    print("putting it in place OK")

# --- grouped by place (texrepack.regroup()): two textures whose patches are each from all over a strip of rock, and a
# speck the cleanup hides; regions made small here, so that there are several
texrepack.REGION_SIDE, texrepack.GROUP_PIXELS = 64, 2 * 64 ** 2
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    S = 256
    prims = []
    for t in range(2):
        P, uv, I = [], [], []
        for n in range(40):         # patch n of texture t: a 2 x 1 strip of 4 faces, at x = 2 (2n + t) along the rock
            x0 = 2 * (2 * n + t)
            base = len(P)
            for i in range(3):
                for k in range(2):
                    P.append((x0 + i * 0.6, k, 0.05 * n))
                    uv.append(((4 + 25 * (n % 10) + 6 * i) / S, (4 + 25 * (n // 10) + 6 * k + 60 * t) / S))
            for i in range(2):
                v = base + 2 * i
                I += [(v, v + 2, v + 1), (v + 2, v + 3, v + 1)]
        if t == 1:                  # the speck, far off
            base = len(P)
            P += [(500, 500, 500), (500.5, 500, 500), (500, 500.5, 500)]
            uv += [(200.4 / S, 200.4 / S)] * 3      # of no size in the texture, as many tiny patches are
            I.append((base, base + 1, base + 2))
        prims.append({"P": P, "uv": uv, "I": I, "image": f"scene_dense_mesh_texture_{t}.png"})
        y, x = np.mgrid[0:S, 0:S]
        img = np.stack([128 + 90 * np.sin(x / (9 + 2 * c + t)) * np.cos(y / (11 + c)) for c in range(3)], -1)
        Image.fromarray(np.clip(img + rng.integers(-3, 4, (S, S, 3)), 0, 255).astype(np.uint8)).save(d / prims[-1]["image"])
    write_glb(d / "mesh.glb", prims)
    assert texrepack.wants_group(d / "mesh.glb"), "two textures of 256 pixels a side, over two regions of 64"
    j0, b0 = meshclean._read_glb(d / "mesh.glb")
    P0, I0, _ = meshclean._geometry(j0, b0)
    lines = []
    rec = texrepack.repack(d / "mesh.glb", d / "out", log=lines.append)
    assert rec["grouped"] >= 3 and rec["grouped"] == len(rec["textures"]) == len(lines), (rec["grouped"], lines)
    assert all(r["covered_off"] == 0 and r["middles_off"] == 0 for r in rec["textures"]), rec["textures"]
    assert all(max(r["now"]) <= 2 * texrepack.REGION_SIDE for r in rec["textures"]), "the patch of no size kept inside"
    j, bufs = meshclean._read_glb(d / "out" / "mesh.glb")
    P1, I1, counts = meshclean._geometry(j, bufs)
    assert texrepack.shape_stamp(d / "out" / "mesh.glb") != texrepack.shape_stamp(d / "mesh.glb"), "grouped: faces in another order"
    order = np.frombuffer((d / "out" / texrepack.ORDER_FILE).read_bytes(), "<u4").astype(np.int64)
    assert sorted(order) == list(range(len(I0))) and np.array_equal(P1[I1], P0[I0[order]]), "the same faces, in another order"
    assert [p["material"] for p in j["meshes"][0]["primitives"]] == list(range(rec["grouped"])) and len(j["buffers"]) == 1
    assert all(re.fullmatch(r"scene_dense_mesh_texture_g[0-9a-f]+-\d+\.png", i["uri"]) for i in j["images"]), j["images"]
    # each region a stretch of the rock: its faces' middles span at most about its share of the strip, from both textures
    xs = [P1[I1[sum(c["faces"] for c in counts[:k]):][:c["faces"]]].mean(1)[:, 0] for k, c in enumerate(counts)]
    spans = sorted(float(np.ptp(x[x < 400])) for x in xs)      # the speck left out
    assert spans[-1] < 0.6 * 160, spans
    assert sum(len(r["from"]) == 2 for r in rec["textures"]) >= 2, "regions take patches of both textures"
    # the colour at each face's middle, and near each corner, as it was
    def colours(jj, bb, folder, w):
        out = []
        for p in jj["meshes"][0]["primitives"]:
            t = jj["materials"][p["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            img = np.asarray(Image.open(folder / jj["images"][jj["textures"][t]["source"]]["uri"]).convert("RGB"))
            T = meshclean._accessor(jj, bb, p["attributes"]["TEXCOORD_0"]).astype(np.float64)[
                meshclean._accessor(jj, bb, p["indices"]).astype(np.int64).reshape(-1, 3)] * [img.shape[1], img.shape[0]]
            q = np.floor(T[:, 0] * (1 - w[0] - w[1]) + T[:, 1] * w[0] + T[:, 2] * w[1]).astype(int)
            out.append(img[q[:, 1], q[:, 0]])
        return np.concatenate(out)
    for w in ((0.3, 0.31), (0.12, 0.1), (0.75, 0.13), (0.1, 0.77)):     # not on a pixel's edge, where rounding could go either way
        assert np.array_equal(colours(j0, b0, d, w)[order], colours(j, bufs, d / "out", w)), w
    print("grouped by place OK")

    # on a machine, and put in place: its cleanup in the new order (the speck still hidden), the old textures and their
    # copies replaced, kept in texture-before/; packed() takes it as done, and an older record not
    job = d / "job"
    (job / "mesh").mkdir(parents=True)
    for f in ("mesh.glb", *(p["image"] for p in prims)):
        shutil.copy(d / f, job / "mesh" / f)
    r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'backend')!r}); import texrepack; "
                        f"texrepack.REGION_SIDE, texrepack.GROUP_PIXELS = 64, 2 * 64 ** 2; sys.argv = ['remote_job.py', {str(job)!r}, '--task', 'repack']; "
                        f"import runpy; runpy.run_path({str(ROOT / 'backend' / 'remote_job.py')!r}, run_name='__main__')"],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    back = sorted(f.name for f in (job / "out").iterdir())
    assert "faces-order.bin" in back and "mesh.glb" in back and sum(n.startswith("scene_dense_mesh_texture_g") for n in back) == rec["grouped"], back
    site = d / "site"
    (site / "smaller").mkdir(parents=True)
    for f in ("mesh.glb", *(p["image"] for p in prims)):
        shutil.copy(d / f, site / f)
    (site / "smaller" / "scene_dense_mesh_texture_0-2048.jpg").write_bytes(b"jpeg")
    meshclean.clean(site, lambda line: None)
    meshclean.set_removed(site, [int(meshclean._read_labels(site, meshclean.load(site))[-1])])     # hidden by hand
    rec0 = meshclean.load(site)
    speck = np.isin(meshclean._read_labels(site, rec0), rec0["removed"])
    assert speck.sum() == 1 and speck[-1], "the speck, the last face, hidden"
    (site / texrepack.RECORD).write_text(json.dumps({"version": 1, "mesh": texrepack.stamp(site / "mesh.glb"), "share": 1.0}))
    assert texrepack.packed(site) is None, "packed before grouping: to be grouped"
    said = []
    got = texrepack.install(site, job / "out", said.append)
    assert got["grouped"] and texrepack.packed(site) == json.loads(json.dumps(got)) and "grouped by place" in said[-1], said
    rec1 = meshclean.load(site)
    labels = meshclean._read_labels(site, rec1)
    order = np.frombuffer((job / "out" / texrepack.ORDER_FILE).read_bytes(), "<u4").astype(np.int64)
    assert np.array_equal(np.isin(labels, rec1["removed"]), speck[order]), "the speck hidden where it is now"
    assert rec1["primitives"] == texrepack._primitive_faces(site / "mesh.glb")
    assert not (site / "scene_dense_mesh_texture_0.png").exists() and not list((site / "smaller").iterdir())
    assert sorted(f.name for f in (site / "texture-before").iterdir()) == sorted(
        ["info.json", "mesh.glb", meshclean.FACES_FILE, *(p["image"] for p in prims)])
    print("grouped, on a machine and put in place OK")

# faces seen by no camera: OpenMVS puts all three corners at one corner of four pixels (4% of Y Crack's faces), which
# xatlas gave no room, so other patches' pixels covered their colour; set aside, in rows below the rest, each its own
S2 = 128
src = rng.integers(0, 256, (S2, S2, 3), dtype=np.uint8)
uv2, I2 = [], []
for a in range(4):
    for b in range(4):
        v = len(uv2)
        uv2 += [(4 + 30 * a, 4 + 30 * b), (14 + 30 * a, 4 + 30 * b), (4 + 30 * a, 14 + 30 * b), (14 + 30 * a, 14 + 30 * b)]
        I2 += [(v, v + 1, v + 2), (v + 1, v + 3, v + 2)]
for _ in range(40):
    v = len(uv2)
    uv2 += [(70.0, 1.0)] * 3
    I2.append((v, v + 1, v + 2))
uv2, I2 = np.asarray(uv2, float) / S2, np.asarray(I2)
new2, img2, checks2 = texrepack._packed(uv2, I2, src, 1, False)
px2 = new2 * [img2.shape[1], img2.shape[0]]
assert px2[64:, 1].min() > px2[:64, 1].max(), "below the rest"
assert len(np.unique(np.round(px2[64:]), axis=0)) == 40, "each its own"
assert checks2["middles_off"] == 0 and img2.shape[0] < S2 and img2.shape[1] < S2, (img2.shape, checks2)
assert np.allclose(texrepack._bilinear(src, uv2[64:] * S2), texrepack._bilinear(img2, px2[64:])), "their colour as it was"
print("faces of no size OK")

# a patch's pixels that another was put over, in another colour, are counted (never, before Dec 30, 2026); round a patch at its texture's very edge, past which there's
# nothing to copy, goes the edge's own colour, as sampling there found: it was left grey, which showed in its smooth edge
two = np.array([[[0, 0, 0], [90, 90, 90], [9, 9, 9], [0, 0, 0]]], np.uint8)
assert texrepack._covered(two, np.array([0, 1, 1, 2]), np.array([[0] * 3, [90] * 3, [50] * 3, [0] * 3], np.uint8)) == 0.25
uv3 = np.array([(0, 0), (10, 0), (0, 10), (10, 10), (S2, S2), (S2 - 10, S2), (S2, S2 - 10), (S2 - 10, S2 - 10)], float) / S2
I3 = np.array([(0, 1, 2), (1, 3, 2), (4, 5, 6), (5, 7, 6)])
one = texrepack._packed(uv3, I3, src, 2, False)
both = texrepack._place(uv3 * S2, I3, np.zeros(len(uv3), np.int64), [src], [0], 2, False)
for new3, img3, checks3 in (one, both):
    px3 = new3 * [img3.shape[1], img3.shape[0]]
    same = np.isclose(texrepack._bilinear(src, uv3 * S2), texrepack._bilinear(img3, px3)).all(1)
    assert same[:5].all() and checks3["covered_off"] == 0, (same, checks3)     # the corners at the edge
print("patches at a texture's edge OK")
print("ALL TEXTURE REPACKING TESTS PASSED")
