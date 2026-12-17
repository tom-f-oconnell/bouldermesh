#!/usr/bin/env python3
"""Baked viewing copies (copybake.py), on a small GLB of two textures whose every face is its own texture patch, its
corners a little apart from its neighbours' (as OpenMVS leaves patches' edges): simplified as one surface, given a texture
of its own coloured from the mesh's. And which copies are baked (stalled()). Offline; needs node, xatlas and scipy."""
from __future__ import annotations

import json
import pathlib
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import copybake  # noqa: E402
import glbpack  # noqa: E402

if not copybake.available():
    print(f"skipping: {copybake.LACKED}")
    sys.exit(0)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

# which copies are baked: those over STALLED times their target, not baked already as BAKE has it now
rec = {"preview_target": 150_000, "middle_target": 500_000, "preview": {"faces": 2_800_000}, "middle": {"faces": 600_000}}
assert copybake.stalled(rec) == {"preview": 150_000}, copybake.stalled(rec)
rec["middle"]["faces"] = 2_800_000
assert copybake.stalled(rec) == {"preview": 150_000, "middle": 500_000}
rec["preview"]["baked"] = {"version": copybake.BAKE}
assert copybake.stalled(rec) == {"middle": 500_000} and copybake.stalled(None) == {} and copybake.stalled({"preview_target": 10}) == {}
rec["preview"] = {"faces": 150_000, "baked": {"version": copybake.BAKE - 1}}       # baked before BAKE was raised: again
assert copybake.stalled(rec) == {"preview": 150_000, "middle": 500_000}, copybake.stalled(rec)
assert copybake.texture_name(pathlib.Path("/m/mesh.glb"), "preview") == "mesh.preview.baked.jpg"
print("stalled copies OK")

# a layout of a part a few millimetres across (as one of Epitaph's tiles, 40k faces in 7 mm): xatlas left every face
# out as too small, and made no image, until parts were laid out at a size of about 1
g = np.stack(np.meshgrid(np.arange(120), np.arange(120)), -1).reshape(-1, 2).astype("f8")
Vt = np.c_[g, np.sin(g[:, :1] / 7) * 3] * 5e-5      # 6 mm across
q = (np.arange(119)[:, None] * 120 + np.arange(119)[None, :]).ravel()
Ft = np.r_[np.c_[q, q + 1, q + 120], np.c_[q + 1, q + 121, q + 120]].astype(np.int64)
Va, UVa, Fa, of = copybake._atlas(Vt, Ft, 512)
assert len(Fa) == len(Ft) and UVa.min() >= 0 and UVa.max() <= 1 and np.array_equal(Va, Vt[of]), (len(Fa), UVa.min(), UVa.max())
print("tiny parts laid out OK")

# a rock of float32 positions (as GLBs have them) with a few faces of bad depths millions out, laid out by the source's
# pixels (as bake() does): taken from a corner that far, its rock fell on a few points and xatlas corrupted its heap
# (Green Wall Boulder, Dec 16); each of its faces gets a layout of its own
far = np.array([[-1.1e6, -3.5e5, -5.4e6], [-1.1e6 + 9, -3.5e5, -5.4e6], [-1.1e6, -3.5e5 + 9, -5.4e6]])
Vf = np.r_[Vt * 2e4, far].astype(np.float32)        # the rock 1.2 m across
Ff = np.r_[Ft, [[len(Vt), len(Vt) + 1, len(Vt) + 2]]]
Va, UVa, Fa, of = copybake._atlas(Vf, Ff, 512, np.full(len(Ff), 50.0))
rock = Fa[(of[Fa] < len(Vt)).all(axis=1)]
e1, e2 = UVa[rock[:, 1]] - UVa[rock[:, 0]], UVa[rock[:, 2]] - UVa[rock[:, 0]]
texels = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2 * 512 ** 2
assert len(Fa) == len(Ff) and UVa.min() >= 0 and UVa.max() <= 1 and np.array_equal(Va, Vf[of]), (len(Fa), UVa.min(), UVa.max())
assert len(rock) == len(Ft) and texels.min() > 0.5, f"the rock's faces laid out on {texels.min():.3f} texels at the least"
print("far vertices laid out OK")


def patches(nx: int, ny: int, x0: float, rng):
    """A wavy sheet, every triangle with corners of its own, each moved by up to 1/50 of an edge."""
    P, I, U = [], [], []
    h = lambda x, y: 0.05 * np.sin(x / 9) * np.cos(y / 12)  # noqa: E731
    for i in range(nx):
        for j in range(ny):
            for tri in (((i, j), (i + 1, j), (i, j + 1)), ((i + 1, j), (i + 1, j + 1), (i, j + 1))):
                I.append([len(P), len(P) + 1, len(P) + 2])
                for x, y in tri:
                    P.append((x0 + x + rng.uniform(-.02, .02), y + rng.uniform(-.02, .02), h(x0 + x, y)))
                    U.append(((i + .5) / nx, (j + .5) / ny))
    return np.array(P, "<f4"), np.array(U, "<f4"), np.array(I, "<u4")


def write_glb(path: pathlib.Path, parts) -> None:
    j = {"asset": {"version": "2.0", "generator": "OpenMVS"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "buffers": [], "bufferViews": [], "accessors": [], "images": [{"uri": f"tex_{k}.png"} for k in range(len(parts))],
         "textures": [{"source": k} for k in range(len(parts))],
         "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": k}}} for k in range(len(parts))], "meshes": [{"primitives": []}]}
    blob = bytearray()
    for k, (P, U, I) in enumerate(parts):
        view = len(j["bufferViews"])
        for data, target in ((P, 34962), (U, 34962), (I, 34963)):
            j["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": data.nbytes, "target": target})
            blob += data.tobytes()
        acc = len(j["accessors"])
        j["accessors"] += [{"bufferView": view, "componentType": 5126, "count": len(P), "type": "VEC3", "min": P.min(0).tolist(), "max": P.max(0).tolist()},
                           {"bufferView": view + 1, "componentType": 5126, "count": len(P), "type": "VEC2"},
                           {"bufferView": view + 2, "componentType": 5125, "count": I.size, "type": "SCALAR"}]
        j["meshes"][0]["primitives"].append({"attributes": {"POSITION": acc, "TEXCOORD_0": acc + 1}, "indices": acc + 2, "material": k})
    j["buffers"].append({"byteLength": len(blob)})
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A) + bytes(text)
                     + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


rng = np.random.default_rng(1)
red, blue = patches(60, 40, 0.0, rng), patches(20, 40, 60.0, rng)       # 4800 + 1600 faces
FACES = 6400
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    src = d / "mesh.glb"
    write_glb(src, [red, blue])
    Image.new("RGB", (64, 64), (220, 30, 30)).save(d / "tex_0.png")
    Image.new("RGB", (64, 64), (30, 30, 220)).save(d / "tex_1.png")
    # the usual copy keeps every patch's edge: it hardly simplifies
    (d / "usual").mkdir()
    usual = glbpack.make(src, d / "usual", 500, 0, set(), {})
    assert usual["preview"]["faces"] > 1.5 * 500, usual["preview"]
    hidden = np.zeros(FACES, np.uint8)
    hidden[4800:] = 1       # the blue part cut off
    lines = []
    made = copybake.bake(src, d / "out", {"preview": 500}, hidden=hidden.tobytes(), log=lines.append)
    info = made["preview"]
    assert info["faces"] <= 1.5 * 500 and info["baked"]["version"] == copybake.BAKE and info["baked"]["texture"] == "mesh.preview.baked.jpg", info
    glb = d / "out" / "preview.glb"
    assert glb.stat().st_size == info["bytes"] and glbpack._header(glb)["images"] == [{"uri": "mesh.preview.baked.jpg"}], glbpack._header(glb)
    origin = np.frombuffer((d / "out" / "preview.faces.bin").read_bytes(), "<u4")
    assert len(origin) == info["faces"] and origin.max() < FACES
    share = (origin >= 4800).mean()
    assert 0.1 < share < 0.4, f"faces from the blue part: {share:.0%} (a quarter of the area)"
    px = np.asarray(Image.open(d / "out" / "mesh.preview.baked.jpg").convert("RGB")).reshape(-1, 3).astype(int)
    assert Image.open(d / "out" / "mesh.preview.baked.jpg").size == (copybake.SIDES["preview"],) * 2
    reds, blues = ((px[:, 0] > 150) & (px[:, 2] < 90)).sum(), ((px[:, 2] > 150) & (px[:, 0] < 90)).sum()
    assert reds > 2 * blues > 0, (reds, blues)
    assert not ((px[:, 0] > 100) & (px[:, 2] > 100)).sum() > 0.01 * len(px), "no purple: each pixel from one part"
    assert any("read and welded" in line for line in lines), lines
    print(f"baked: {FACES} faces to {info['faces']}, {reds} red and {blues} blue pixels OK")

    # holds keep their rock closer: more faces near one
    held = copybake.bake(src, d / "held", {"preview": 500}, holds={"holds": [[30.0, 20.0, 0.0, 3.0]], "error": 0.002})
    assert held["preview"].get("held", 0) > 0, held
    print("holds kept OK")
print("ALL COPYBAKE TESTS PASSED")
