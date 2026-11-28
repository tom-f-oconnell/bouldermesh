#!/usr/bin/env python3
"""Packing a mesh's textures tighter (texrepack.py), on a small GLB built here: a texture of scattered patches, one a
single patch fills, and a primitive with none. Offline; needs xatlas, numpy and Pillow.

Run: python3 tests/test_texrepack.py
"""
from __future__ import annotations

import json
import pathlib
import struct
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
        assert t0["pixels_of_two_patches"] == 0 and t0["middles_off"] == 0 and t0["patches"] == 36, t0
        assert t1["kept"] and t1["now"] == [64, 64], "a texture that's no smaller packed is kept as it was"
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
print("ALL TEXTURE REPACKING TESTS PASSED")
