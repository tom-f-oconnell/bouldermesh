#!/usr/bin/env python3
"""The photos' own light taken out of a mesh's textures, for the viewer's Sun mode (delight.py), on a made-up scene
whose light is known: level ground in two texture images, photographed with bands of blue-ish shadow slanting across
both, and beside each a strip no photo saw, one of them a stray piece its cleanup hides. Its small parts; the whole
of it on the scene, with a stand-in for the model (the shade raised to the lit ground's level and colour, the lit
left alone, no rim along the shadows' edges, what no photo saw left as it is), for the mesh's own images and for
another texture of its surface (a baked copy's or a tile's); the job as the server sends it to a machine and takes
its pictures back (remote_job.py's task run in its place), what it refuses, and what's said when it fails; the
routes; and the viewer's choice of which size of each picture to hold (frontend/sun.js, with node if it's there).
Offline; needs torch, OpenCV, scipy and Pillow, not the model nor a GPU.

    python3 tests/test_delight.py
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-delight-"))
os.environ["DATA_DIR"] = str(tmp / "data")

try:
    import cv2
    import numpy as np
    import torch
    from PIL import Image
    from scipy.spatial import cKDTree
    from scipy.spatial.transform import Rotation
except ImportError as e:
    print(f"SKIPPED: needs torch, OpenCV, scipy and Pillow ({e})")
    sys.exit(0)

import copybake  # noqa: E402
import delight  # noqa: E402
import glbpack  # noqa: E402
import pullwork  # noqa: E402
import remote_job  # noqa: E402
import texcopies  # noqa: E402
import tiles  # noqa: E402

W, H, PAD = 512, 384, 32        # an image: 3 m x 2.25 m of ground in its top 384 rows, and under it what no face uses
WIDE, DEEP = 3.0, 2.25
BLANK = (102, 400)              # the pixel (x, y) the strips' faces point at: under ground that's in a shadow
SHADE = np.array([0.21, 0.25, 0.31])       # of full light, what a shadow has of each channel: the sky's, bluer
SIDE = 512                      # the other texture's


def sheet(x0, z0, wide, deep, nx, nz, y=0.0):
    """Level ground facing up: positions, each vertex's place in it (0-1 both ways), faces."""
    a, b = np.meshgrid(np.linspace(0, 1, nx + 1), np.linspace(0, 1, nz + 1), indexing="ij")
    P = np.stack([x0 + a * wide, y + 0 * a, z0 + b * deep], -1).reshape(-1, 3)
    i = np.arange((nx + 1) * (nz + 1)).reshape(nx + 1, nz + 1)
    F = np.concatenate([np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:]], -1).reshape(-1, 3), np.stack([i[:-1, :-1], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 3)])
    return P, np.stack([a, b], -1).reshape(-1, 2), F


def part(k):
    """Image k's faces: its ground, and the strip beyond its far edge that no photo saw, all of it pointed at one pixel."""
    P, at, F = sheet(WIDE * k, 0.0, WIDE, DEEP, 30, 24)
    Ps, ats, Fs = sheet(WIDE * k, DEEP, WIDE, 0.1, 30, 1)
    U = np.concatenate([at * [1.0, H / (H + PAD)], 0 * ats + [(BLANK[0] + 0.5) / W, (BLANK[1] + 0.5) / (H + PAD)]])
    return np.concatenate([P, Ps]).astype("<f4"), U.astype("<f4"), np.concatenate([F, Fs + len(P)]).astype("<u4")


def write_glb(path, parts, names):
    """A GLB of one primitive for each of parts (positions, texture coordinates, faces), each with its image."""
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "buffers": [], "bufferViews": [], "accessors": [],
         "images": [{"uri": n} for n in names], "textures": [{"source": k} for k in range(len(parts))],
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


def rock(x, z):
    """The ground's own colour (linear) at x, z: brown-grey, mottled over decimetres and grained over centimetres."""
    m = 1 + 0.12 * np.sin(x * 5.1 + 1.0) * np.cos(z * 4.3) + 0.06 * np.sin(x * 37.0) * np.sin(z * 41.0 + 0.5)
    return np.stack([0.40 * m, 0.34 * m, 0.28 * m], -1)


def shaded(x, z):
    """Whether the photographs had x, z in a shadow: bands of it slant across both images."""
    return ((x + 0.6 * z) % 1.6) < 0.7


def photographed(x, z):
    return rock(x, z) * np.where(shaded(x, z)[..., None], SHADE, 1.0)


class Fake:
    """In the model's place: a view's shading as its own brightness, smoothed: right in its levels and soft at its
    edges, as the model's is."""

    def shading(self, rgb, seed=0):
        return cv2.GaussianBlur(delight.to_linear(rgb), (0, 0), 5)


def told(pixels, x, z, mask=None):
    """How a delit picture's pixels (uint8) compare with the ground's own colour at their places (x, z): the median of
    the ratio per channel in the lit and in the shade (away from the shadows' edges), and the ratio's range along them."""
    ratio = delight.to_linear(pixels) / delight.BASE / rock(x, z)
    s = shaded(x, z).astype(np.uint8)
    edge = cv2.dilate(s, np.ones((9, 9), np.uint8)) != cv2.erode(s, np.ones((9, 9), np.uint8))
    ok = ~edge if mask is None else ~edge & mask
    along = ratio[edge if mask is None else edge & mask].mean(-1)
    return {"lit": np.median(ratio[ok & (s == 0)], 0), "shade": np.median(ratio[ok & (s == 1)], 0), "edge": np.percentile(along, [1, 99])}


def well(got, what):
    """A delit picture's ground as it should be (told()'s): the lit left as it was, the shade raised to it in level and
    colour (photographed, its blue was 1.48 times its red, against the lit's; 1.03 to 1.06 once raised, and 1.43 with
    the light's colour left in), and no rim along the shadows' edges (their brightest, 1.46 times the ground's own
    colour; 1.87 where a texel brighter than its view isn't given more light, finer())."""
    assert (got["lit"] > 0.9).all() and (got["lit"] < 1.2).all(), (what, got)
    assert (np.abs(got["shade"] / got["lit"] - 1) < 0.12).all(), (what, got)
    assert got["shade"][2] / got["shade"][0] < 1.15 * got["lit"][2] / got["lit"][0], (what, got)
    assert got["edge"][0] > 0.4 and got["edge"][1] < 1.65, (what, got)


# ---- its small parts ---------------------------------------------------------------------------------------------------
assert delight.sizes({"a": [4096, 2048], "b": [1024, 1024]}) == {"a": [2048, 1024], "b": [512, 512]}, "none over SIDE_MOST, all by the same share"
assert delight.sizes({"a": [1000, 500]}, budget=125_000) == {"a": [500, 250]} and delight.sizes({"a": [20, 4]}, budget=10) == {"a": [16, 16]}
assert delight.smaller(2048, 1314) == {256: [256, 164], 512: [512, 328], 1024: [1024, 657]}
assert delight.smaller(512, 416) == {256: [256, 208]} and delight.smaller(256, 100) == {} and delight.smaller(300, 300) == {256: [256, 256]}
assert set(delight.SIDES) | {delight.SIDE_MOST} == {s for s in texcopies.SHRINK_SIDES if s <= delight.SIDE_MOST}, "the sizes the viewer shows a texture at"
assert delight.COLOUR_SIDE == delight.SIDE_MOST == 2048 and delight.QUALITY == 90, "as the textures' copies the viewer shows (texcopies.py)"
assert pullwork.DELIGHT_GPU_MB == delight.GPU_MB and "delight" in pullwork.TASK_NAMES
worker = (ROOT / "worker" / "bouldermesh_worker.py").read_text()
assert f'"delight": {delight.GPU_MB}' in worker and '"delight"' in worker.split("NATIVE_NEVER", 1)[1].split("\n", 1)[0], "the machines' script: its GPU's room, and never without the image"
levels = np.arange(256, dtype=np.uint8)
assert (delight.to_srgb(delight.to_linear(levels)) == levels).all()
rng = np.random.default_rng(0)
bumpy = cv2.GaussianBlur(rng.normal(size=(40, 56)).astype(np.float32), (0, 0), 3)
assert np.abs(delight.integrate(*delight.steps(bumpy)) - (bumpy - bumpy.mean())).max() < 1e-4, "a picture from its own steps, but for its level"
assert np.abs(delight.integrate(*delight.steps(bumpy), bumpy, 60.0) - bumpy).max() < 1e-4, "held to a picture's levels"
r = delight.finer(torch.tensor([-1.0, 0.0, 0.25, 0.4, 0.6, 1.0]))
assert r[:3].tolist() == [0, 0, 0] and 0 < float(r[3]) < 0.4 and torch.allclose(r[4:], torch.tensor([0.6, 1.0])), r
q = delight.skyward(torch.tensor([[-0.1, 0.0, 0.2], [0.2, 0.0, -0.1], [0.0, 0.0, 0.0]]))
assert torch.allclose(q[0], torch.tensor([-0.1, 0.0, 0.2])) and not q[1:].any(), "only a light bluer than full light's is taken for the light's"
# gains: none in full light, the shade's whole depth, 16 times at the most, little where the photographs are all but black
light = torch.tensor([[0.0, 0, 0, 0, 0, -1.0], [-math.log(4), 0, 0, 0, 0, -2.0], [-5.0, 0, 0, 0, 0, -2.0], [-2.0, 0, 0, 0, 0, math.log(0.003)],
                      [-1.0, -0.1, 0.0, 0.2, 0, -1.0], [0.6, 0, 0, 0, 0, -1.0]])
g = delight.gains(light, 0.0)
assert torch.allclose(g[0], torch.zeros(3)) and torch.allclose(g[1], torch.full((3,), math.log(4))) and torch.allclose(g[2], torch.full((3,), delight.HI))
assert torch.allclose(g[3], torch.full((3,), math.log(2)), atol=1e-5) and torch.allclose(g[4], torch.tensor([1.1, 1.0, 0.8])), g
assert torch.allclose(g[5], torch.full((3,), math.log(0.6))), "what's brighter than full light is lowered a little at most"
# which face covers each pixel: a square of two faces, then a nearer face over part of it
xy = torch.tensor([[1.0, 1.0], [5.0, 1.0], [5.0, 5.0], [1.0, 5.0], [0.0, 0.0], [6.0, 0.0], [0.0, 6.0]])
face = delight.raster(xy, torch.tensor([[0, 1, 2], [0, 2, 3]]), 8, 6)
assert int((face >= 0).sum()) == 16 and (face[1:5, 1:5] >= 0).all() and int(face[1, 4]) == 0 and int(face[4, 1]) == 1, face
depth = torch.tensor([2.0, 2.0, 2.0, 2.0, 1.0, 1.0, 1.0])
face = delight.raster(xy, torch.tensor([[0, 1, 2], [0, 2, 3], [4, 5, 6]]), 8, 6, depth)
assert int(face[1, 1]) == 2 and int(face[4, 4]) in (0, 1) and int(face[0, 0]) == 2 and int(face[5, 7]) == -1, face
# a delit picture: BASE of each pixel under its gain; the margins take the gains nearest them, but for those left alone
flat = np.full((40, 60, 3), 0.2, np.float32)
ys, xs = (v.ravel() for v in np.mgrid[0:40, 0:30])
twice = np.full((len(ys), 3), math.log(2), np.float32)
d = delight.delit(flat, ys, xs, twice)
assert np.abs(d.astype(int) - int(delight.to_srgb(np.float32(0.2)))).max() <= 1, "0.5 of 0.2 raised twice, margins and all"
d = delight.delit(flat, ys, xs, twice, (np.array([5, 5, 6]), np.array([50, 51, 10])))
assert abs(int(d[5, 50, 0]) - int(delight.to_srgb(np.float32(0.1)))) <= 1 and d[5, 51, 0] == d[5, 50, 0], "left as it is"
assert abs(int(d[6, 10, 0]) - int(delight.to_srgb(np.float32(0.2)))) <= 1, "one a face covers keeps its gain"
(tmp / "small").mkdir()
entry = delight.save(tmp / "small", "g7", np.zeros((300, 600, 3), np.uint8))
assert entry == {"file": "g7.jpg", "size": [600, 300], "smaller": {"256": "g7-256.jpg", "512": "g7-512.jpg"}}, entry
assert Image.open(tmp / "small" / "g7-256.jpg").size == (256, 128) and Image.open(tmp / "small" / "g7.jpg").size == (600, 300)
assert delight.save(tmp / "small", "g8", np.zeros((300, 600, 3), np.uint8), small=False) == {"file": "g8.jpg", "size": [600, 300], "smaller": {}}
assert delight.files({"images": {"a": entry, "b": {"file": "g8.jpg", "smaller": {}}}}) == ["g7.jpg", "g7-256.jpg", "g7-512.jpg", "g8.jpg"]
print("its small parts OK")

# ---- the scene ---------------------------------------------------------------------------------------------------------
mesh = tmp / "mesh"
mesh.mkdir()
names = ["rock_0.png", "rock_1.png"]
write_glb(mesh / "mesh.glb", [part(0), part(1)], names)
u, v = (np.arange(W) + 0.5) / W, (np.arange(H) + 0.5) / H
places = {}
for k, name in enumerate(names):
    x, z = np.meshgrid(WIDE * k + u * WIDE, v * DEEP)
    places[name] = (x, z)
    pixels = np.full((H + PAD, W, 3), texcopies.GREY, np.uint8)
    pixels[:H] = delight.to_srgb(photographed(x, z))
    Image.fromarray(pixels).save(mesh / name)
assert shaded(*(a[H - 1, BLANK[0]] for a in places[names[0]])) and shaded(*(a[H - 1, 130] for a in places[names[0]])), "the strips' pixel is under a shadow"
# its photos' cameras, as cameras.json has them (COLMAP's: a quaternion, w first, and a lens); and its cleanup, which
# hides the second image's strip as a stray piece
eyes = [((1.5, 2.6, -1.4), (1.5, 0.0, 1.1)), ((4.5, 2.6, -1.4), (4.5, 0.0, 1.1)), ((3.0, 3.5, 4.5), (3.0, 0.0, 1.1))]
cameras = []
for k, (eye, target) in enumerate(eyes):
    c = delight.Camera.look(eye, target, 60.0, 1000, f"photo_{k}.jpg")
    x, y, z, w = Rotation.from_matrix(c.R).as_quat()
    cameras.append({"name": c.name, "q": [w, x, y, z], "t": c.t.tolist(), "seen": 100,
                    "lens": {"model": 0, "width": 1200, "height": 1000, "params": [c.f, 600.0, 500.0]}})
    read = delight.Camera.of(cameras[-1])
    assert np.abs(read.R - c.R).max() < 1e-9 and np.abs(read.centre - eye).max() < 1e-9 and (read.f, read.cx, read.cy, read.w, read.h) == (c.f, 600.0, 500.0, 1200, 1000)
# the first meshes' cameras.json says only where each photo was: such a camera isn't looked from, nor one that makes no sense
old_style = {"name": "photo_9.jpg", "q": [1.0, 0.0, 0.0, 0.0], "t": [0.0, 0.0, 0.0]}
senseless = {**old_style, "lens": {"model": 0, "width": 0, "height": 0, "params": [0.0, 0.0, 0.0]}}
assert [c.name for c in delight.Camera.placed(cameras + [old_style, senseless, {"lens": {}}, None])] == [c["name"] for c in cameras]
assert delight.Camera.placed(None) == [] and delight.Camera.placed([old_style]) == []
(mesh / "cameras.json").write_text(json.dumps(cameras + [old_style]))
ground_faces, strip_faces = 2 * 30 * 24, 2 * 30
labels = np.zeros(2 * (ground_faces + strip_faces), "<u2")
labels[-strip_faces:] = 3
labels.tofile(mesh / "cleanup_faces.bin")
(mesh / "cleanup.json").write_text(json.dumps({"label_bytes": 2, "faces": len(labels), "removed": [3]}))
hidden = delight.hidden_faces(mesh)
assert hidden.dtype == bool and hidden.sum() == strip_faces and hidden[-strip_faces:].all() and delight.hidden_faces(tmp) is None
copies = {n: texcopies.shrink_texture(mesh / n, (delight.COLOUR_SIDE,))[1][delight.COLOUR_SIDE] for n in names}     # as the server sends them
assert [c.name for c in copies.values()] == ["rock_0-512.jpg", "rock_1-512.jpg"]
for n in names:
    with Image.open(texcopies.shrink_texture(mesh / n, (256,))[1][256]) as im:
        assert list(im.size) == delight.smaller(W, H + PAD)[256], "a delit picture's smaller sizes are its texture's copies'"

# another texture of the same surface, as a baked copy or a tile has one: coarser faces a little off the mesh, both
# grounds and their strips in one image, coloured from the mesh as copybake.py colours its copies
P, U, F, which, images = copybake._read(mesh / "mesh.glb")
assert images == names and len(F) == len(labels)
Va, UVa, Fa, at = [], [], [], 0
for k in range(2):
    for z0, deep, nz, v0, tall in ((0.0, DEEP, 8, 0.02 + 0.47 * k, 0.40), (DEEP, 0.1, 1, 0.43 + 0.47 * k, 0.03)):
        p, a, f = sheet(WIDE * k, z0, WIDE, deep, 10, nz, 0.004)
        Va.append(p)
        UVa.append(a * [0.96, tall] + [0.02, v0])
        Fa.append(f + at)
        at += len(p)
Va, UVa, Fa = np.concatenate(Va).astype(np.float32), np.concatenate(UVa).astype(np.float32), np.concatenate(Fa).astype(np.uint32)
baked = copybake._bake(Va, UVa, Fa, SIDE, P, U, F, which, [mesh / n for n in images], cKDTree(P[F].mean(axis=1)))
strips = np.zeros((SIDE, SIDE), bool)       # the strips in it, but for their edges
for k in range(2):
    strips[round((0.43 + 0.47 * k) * SIDE) + 3:round((0.46 + 0.47 * k) * SIDE) - 3, round(0.02 * SIDE) + 3:round(0.98 * SIDE) - 3] = True
assert strips.sum() > 8000 and (baked[strips] == np.array(texcopies.GREY, np.uint8)).all(), "the strips, which no photo saw, are the empty grey in it"
Image.fromarray(baked).save(mesh / "copy.jpg", quality=copybake.QUALITY)
shutil.copy(mesh / "copy.jpg", mesh / "tile.jpg")
(mesh / "broken.jpg").write_bytes(b"not a picture")
(mesh / "copy.glb").write_bytes(b"glTF")       # (read through glbpack.decoded(), below: node isn't needed here)
asked_of = []


def laid_out(copy, timeout=600, uvs=False):
    asked_of.append((pathlib.Path(copy).name, uvs))
    if pathlib.Path(copy).name == "torn.glb":
        raise RuntimeError("Unexpected end of file")
    return (Va, Fa, UVa) if uvs else (Va, Fa)


glbpack.decoded = laid_out
whole = delight.view_shading
delight.view_shading = lambda m, cam, model, **how: whole(m, cam, model, **{"px": 768, **how})       # (a quarter of the pixels: the scene has no finer detail)

# the faces no photo saw, with those the cleanup hides (its copies are made of them all), and the pixels they're drawn with
scene = delight.Mesh(mesh / "mesh.glb", hidden, "cpu")
assert len(scene.F) == len(F) - strip_faces and len(scene.host[2]) == len(F)
assert scene.host[4].sum() == 2 * strip_faces and not scene.host[4][:ground_faces].any(), "the strips' faces are blank: no area in their image"
by, bx = scene.blanks(0, W, H + PAD)
assert len(by) == 16 and set(by.tolist()) == {399, 400, 401, 402} and set(bx.tolist()) == {101, 102, 103, 104}
# what a view makes of a spot brighter than it has there, where its light steps: that much more light, and less of the shade's colour
cam = delight.Camera.look((1.5, 2.5, -1.5), (1.5, 0.0, 1.1), 60.0, 256)
seen = scene.render(cam, colour=False)
assert seen["hit"].mean() > 0.3 and (seen["front"] == seen["hit"]).all()
picture = np.zeros((cam.h, cam.w, 8), np.float32)
picture[..., 0], picture[..., 1:4], picture[..., 6], picture[..., 7] = -1.0, 0.3, -2.0, 1.0
xs3 = torch.linspace(0.5, 2.5, 300)
spots = delight.Spots("cpu", torch.stack([xs3, torch.zeros(300), torch.full((300,), 1.0)], 1), torch.tensor([[0.0, 1.0, 0.0]]).repeat(300, 1),
                      torch.tensor([-2.0, -1.0, -3.0]).repeat(100))
light, weight, _ = delight.fuse(spots, [(cam, seen["z"], picture, None)], [0.0], full=0.0, log=lambda line: None)
assert (weight > 0.2).all(), "the view sees them all"
as_bright, brighter, darker = light[0::3], light[1::3], light[2::3]
assert torch.allclose(as_bright[:, 0], torch.full((100,), -1.0), atol=1e-4) and torch.allclose(darker[:, 0], torch.full((100,), -1.0), atol=1e-4)
assert torch.allclose(brighter[:, 0], torch.zeros(100), atol=1e-4), "brighter by 1 than the view has it there: in that much more light"
assert torch.allclose(as_bright[:, 1:4], torch.full((100, 3), 0.3), atol=1e-4) and brighter[:, 1:4].abs().max() < 1e-4, "and in full light, none of the shade's colour"
picture[..., 7] = 0.0
light, _, _ = delight.fuse(spots, [(cam, seen["z"], picture, None)], [0.0], full=0.0, log=lambda line: None)
assert torch.allclose(light[:, 0], torch.full((300,), -1.0), atol=1e-4), "away from where the light steps, a view's light is taken as it is"
del scene, spots

out, said = tmp / "site" / "packed" / delight.DIR, []
began = time.time()
rec = delight.run(mesh / "mesh.glb", out, copies, cameras + [old_style], hidden, [
    {"image": "copy.jpg", "glb": mesh / "copy.glb", "picture": mesh / "copy.jpg", "smaller": True},
    {"image": "tile.jpg", "glb": mesh / "copy.glb", "picture": mesh / "tile.jpg"},
    {"image": "broken.jpg", "glb": mesh / "copy.glb", "picture": mesh / "broken.jpg"},
    {"image": "torn.jpg", "glb": mesh / "torn.glb", "picture": mesh / "tile.jpg"}], log=said.append, model=Fake(), views_most=6, dev="cpu")
took = time.time() - began
assert list(rec["images"]) == [*names, "copy.jpg", "tile.jpg"] and any("broken.jpg: its texture can't be read" in line for line in said), (list(rec["images"]), said)
assert any("torn.jpg: its copy can't be read (RuntimeError: Unexpected end of file)" in line for line in said), "a copy that can't be read costs only its own picture"
assert any(f"({len(cameras) + 30} looked at)" in line for line in said), "its photos' cameras are looked from, and the rings round it"
assert any(f"1 of its {len(cameras) + 1} photos' cameras can't be looked from" in line for line in said), "but for one kept without its lens"
assert rec["version"] == delight.VERSION and rec["views"] >= 2 and rec["coloured"] and rec["device"] == "cpu" and rec["faces"] == len(F) - strip_faces, rec
assert rec["unseen"] < 0.01 and rec["texels"] == 2 * W * H, "every pixel of the ground is surveyed, and seen"
assert rec["images"][names[0]] == {"file": "g0.jpg", "size": [W, H + PAD], "smaller": {"256": "g0-256.jpg"}}, rec["images"][names[0]]
assert rec["images"]["copy.jpg"] == {"file": "g2.jpg", "size": [SIDE, SIDE], "smaller": {"256": "g2-256.jpg"}}, "a baked copy's is kept at its smaller sizes too"
assert rec["images"]["tile.jpg"] == {"file": "g3.jpg", "size": [SIDE, SIDE], "smaller": {}}, "a tile's is shown at one size"
assert asked_of == [("copy.glb", True)] * 2 + [("torn.glb", True)], "each texture's layout read from its copy, with its texture coordinates"
for f in delight.files(rec):
    assert (out / f).read_bytes()[:3] == b"\xff\xd8\xff", f
with Image.open(out / "g0-256.jpg") as im:
    assert list(im.size) == [256, 208]
(out / delight.RECORD).write_text(json.dumps(rec))
assert delight.record(tmp / "site") == rec
os.rename(out / "g3.jpg", out / "g3.away")
assert delight.record(tmp / "site") is None, "kept only whole"
os.rename(out / "g3.away", out / "g3.jpg")
(out / delight.RECORD).write_text(json.dumps({**rec, "version": delight.VERSION + 1}))
assert delight.record(tmp / "site") is None, "and only as made now"
for k, name in enumerate(names):
    with Image.open(out / rec["images"][name]["file"]) as im:
        pixels = np.asarray(im.convert("RGB"))
    with Image.open(copies[name]) as im:
        shown = np.asarray(im.convert("RGB"))
    before = told(delight.to_srgb(delight.BASE * delight.to_linear(shown[:H])), *places[name])
    assert (before["shade"] / before["lit"] < 0.35).all(), "as photographed, the shade has a quarter of the light"
    well(told(pixels[:H], *places[name]), name)
    # under the ground, where no face is: the gains nearest (a shadow's, there), but for where the strips' faces point
    raised = delight.to_linear(pixels[H:]).mean(-1) / delight.BASE / delight.to_linear(shown[H:]).mean(-1)
    assert abs(raised[BLANK[1] - H, BLANK[0]] - 1) < 0.15 and raised[BLANK[1] - H, 130] > 2.5, (name, raised[BLANK[1] - H, BLANK[0]], raised[BLANK[1] - H, 130])
# the other texture: its ground as the mesh's own, and what's the empty grey in it left so
uu, vv = np.meshgrid((np.arange(SIDE) + 0.5) / SIDE, (np.arange(SIDE) + 0.5) / SIDE)
for name in ("copy.jpg", "tile.jpg"):
    with Image.open(out / rec["images"][name]["file"]) as im:
        pixels = np.asarray(im.convert("RGB"))
    for k in range(2):
        rows = slice(round((0.02 + 0.47 * k) * SIDE) + 3, round((0.42 + 0.47 * k) * SIDE) - 3)
        cols = slice(round(0.02 * SIDE) + 3, round(0.98 * SIDE) - 3)
        x, z = WIDE * k + (uu[rows, cols] - 0.02) / 0.96 * WIDE, (vv[rows, cols] - 0.02 - 0.47 * k) / 0.40 * DEEP
        well(told(pixels[rows, cols], x, z), f"{name}, ground {k}")
    empty = int(delight.to_srgb(np.float32(delight.BASE) * delight.to_linear(np.uint8(128))))
    off = np.abs(pixels[strips].astype(int) - empty)      # (raised with the shadows beside them, they were 30 off and more)
    assert np.percentile(off, 99) <= 8 and off.max() <= 18, (name, "what no photo saw has no light to take out", np.percentile(off, 99), off.max())
print(f"the scene OK ({took:.0f} s for its four textures by {rec['views']} views)")

# a mesh's folder as the server keeps it, tried by hand (delight.py MESH_DIR OUT_DIR): its own images' alone
rec = delight.local(mesh, tmp / "by-hand", log=lambda line: None, model=Fake(), views_most=2, dev="cpu")
assert list(rec["images"]) == names and rec["views"] == 2 and delight.files(rec) == ["g0.jpg", "g0-256.jpg", "g1.jpg", "g1-256.jpg"], rec
assert rec["faces"] == len(F) - strip_faces, "less what its cleanup hides"
# an image none of whose faces is shown (its cleanup hides them all) has no picture; the rest have theirs
bare, said = tmp / "bare", []
shutil.copytree(mesh, bare, ignore=shutil.ignore_patterns("copy.*", "tile.*", "broken.*"))
all_of_one = labels.copy()
all_of_one[ground_faces + strip_faces:] = 3
all_of_one.tofile(bare / "cleanup_faces.bin")
rec = delight.local(bare, tmp / "bare-out", log=said.append, model=Fake(), views_most=2, dev="cpu")
assert list(rec["images"]) == names[:1] and rec["faces"] == ground_faces + strip_faces, rec
assert any(f"{names[1]}: no face covers any of it" in line for line in said), said
print("by hand OK")

# ---- the server: the job it sends a machine, what it takes back, and what the viewer is told ---------------------------
import compute  # noqa: E402
import server  # noqa: E402

server.init_db()
q = server.q
for mid, source in (("bbbb00000001", "project:p1"), ("bbbb00000002", "upload"), ("bbbb00000003", "project:p3"), ("bbbb00000004", "project:p4")):
    shutil.copytree(mesh, server.MESHES / mid, ignore=shutil.ignore_patterns("smaller", "copy.*", "tile.*", "broken.*"))
    q("INSERT INTO meshes(id,name,filename,source,created,rules,lat,lng) VALUES(?,?,?,?,?,?,?,?)", mid, mid, "mesh.glb", source, 1.0, server.MESH_RULES,
      37.33, -118.58, write=True)
one, src = "bbbb00000001", server.MESHES / "bbbb00000001" / "mesh.glb"
assert server.settings().get("viewer.relit") == "off" and not server.delit_offered(False) and not server.delit_offered(True), "offered to nobody until it's set"
server.settings().update({"viewer.relit": "editors"})
assert server.delit_offered(True) and not server.delit_offered(False)
server.settings().update({"viewer.relit": "all"})
assert server.delit_offered(True) and server.delit_offered(False)
assert server.texture_mode(one) == "full", "the test's meshes show their own textures"
assert server.delit_source("bbbb00000002") == {"why": "which way is down isn't known for an uploaded mesh"} and "why" in server.delit_source("ffff")
most = delight.IMAGES_MOST, delight.FACES_MOST
delight.IMAGES_MOST = 1
assert server.delit_source(one)["why"] == "it's too big for this yet (2 texture images)"
delight.IMAGES_MOST, delight.FACES_MOST = most[0], 1000
assert "too big" in server.delit_source(one)["why"] and "faces" in server.delit_source(one)["why"]
delight.FACES_MOST = most[1]
found = server.delit_source(one)
hid = server.delit_hidden(src.parent)
assert len(hid) == 12 and set(found) == {"src", "key"} and found["key"] == [delight.VERSION, *glbpack.stamp(src), 0, 0, hid], found
# (which faces its cleanup hides is part of what they're made of: the views are of the rest)
four = server.MESHES / "bbbb00000004"
cleanup = json.loads((four / "cleanup.json").read_text())
assert server.delit_hidden(four) and server.delit_source("bbbb00000004")["key"][-1] == server.delit_hidden(four)
(four / "cleanup.json").write_text(json.dumps({**cleanup, "removed": []}))
assert server.delit_hidden(four) == "" and server.delit_source("bbbb00000004")["key"][-1] == "", "none hidden"
(four / "cleanup.json").write_text(json.dumps({**cleanup, "removed": [0, 3]}))
assert server.delit_hidden(four) not in ("", hid) and server.delit_hidden(tmp) == ""
assert not (src.parent / "smaller").exists(), "nothing is made until a job is"
job = server.delit_source(one, job=True)
assert job["args"] == {"glb": "mesh.glb", "images": {n: f"smaller/{pathlib.Path(n).stem}-512.jpg" for n in names}, "atlases": [], "mesh": one}, job["args"]
assert sorted(job["files"]) == ["mesh/cameras.json", "mesh/cleanup.json", "mesh/cleanup_faces.bin", "mesh/mesh.glb", "mesh/smaller/rock_0-512.jpg",
                                "mesh/smaller/rock_1-512.jpg"] and job["mem_gb"] == 5.5, job
assert all(pathlib.Path(f).is_file() for f in job["files"].values()), "its textures' copies were made for it"
# with a baked copy and tiles, their textures are the job's too, each with the copy it's laid out on
packed = src.parent / glbpack.DIR
packed.mkdir()
shutil.copy(mesh / "copy.jpg", src.parent / "mesh.preview.baked.jpg")
(packed / "mesh.preview.glb").write_bytes(b"glTF")
(packed / "mesh.json").write_text(json.dumps({"version": glbpack.VERSION, "source": glbpack.stamp(src), "simplified": glbpack.SIMPLIFIED, "primitives": 2,
                                              "preview": {"baked": {"version": copybake.BAKE, "side": SIDE, "texture": "mesh.preview.baked.jpg"}}}))
(src.parent / tiles.DIR).mkdir()
shutil.copy(mesh / "copy.jpg", src.parent / tiles.DIR / "t0.jpg")
(src.parent / tiles.DIR / "t0.glb").write_bytes(b"glTF")
(src.parent / tiles.DIR / tiles.RECORD).write_text(json.dumps({"version": tiles.TILES, "mesh": glbpack.stamp(src),
                                                               "nodes": [{"id": 0, "texture": "t0.jpg"}, {"id": 1}, {"id": 2, "texture": "t2.jpg"}]}))
job = server.delit_source(one, job=True)
assert job["key"] == [delight.VERSION, *glbpack.stamp(src), *glbpack.stamp(src.parent / tiles.DIR / tiles.RECORD), *glbpack.stamp(packed / "mesh.preview.glb"), hid]
assert job["args"]["atlases"] == [{"image": "t0.jpg", "glb": "tiles/t0.glb", "picture": "tiles/t0.jpg", "smaller": False},
                                  {"image": "mesh.preview.baked.jpg", "glb": "packed/mesh.preview.glb", "picture": "mesh.preview.baked.jpg", "smaller": True}], \
    (job["args"]["atlases"], "a tile whose texture isn't there is left out")
assert {"mesh/tiles/t0.jpg", "mesh/tiles/t0.glb", "mesh/mesh.preview.baked.jpg", "mesh/packed/mesh.preview.glb"} <= set(job["files"])

assert server.delit_state("bbbb00000002") == {"state": "none", "why": "which way is down isn't known for an uploaded mesh"}
assert server.delit_state(one, ask=False) == {"state": "none", "why": "not made yet"} and not server._delit_queued, "a probe starts nothing"
assert server.delit_state(one) == {"state": "making", "progress": None, "ahead": 0} and list(server._delit_queued) == [one]
assert server.delit_state(one)["state"] == "making" and server._delits.qsize() == 1, "asked for twice: queued once"
most, server.DELIT_MOST_WAITING = server.DELIT_MOST_WAITING, 1
assert "too many" in server.delit_state("bbbb00000003")["why"] and list(server._delit_queued) == [one], "no more than so many wait"
server.DELIT_MOST_WAITING = most
assert server.delit_progress() == {"waiting": 1, "able": 0, "now": None}

# a machine in its place: remote_job.py's task, on the job's files as they'd arrive
asked, fails = [], []
side_most, delight.SIDE_MOST = delight.SIDE_MOST, 256      # (so that the copies' textures are over the most a picture is kept at)


def arrived(folder, files, args):
    """A job's files as they'd arrive on a machine, in folder."""
    for name, path in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, folder / name)
    (folder / "task.json").write_text(json.dumps(args))
    return folder


def machine(task, files, args, label, log, tracker=None, version=None, take_within=None, mem_gb=None):
    asked.append({"task": task, "version": version, "mem_gb": mem_gb, "take_within": take_within, "label": label,
                  "prio": getattr(pullwork._prio, "value", None)})
    server.jobctl.check()       # (as pullwork.Board does each second it waits on a machine)
    if fails:
        raise fails.pop(0)
    folder = arrived(tmp / f"job-{len(asked)}", files, args)
    tracker.update("light", 0.5)
    assert server.delit_state(args["mesh"]) == {"state": "making", "progress": 0.5, "ahead": 0}, "whoever waits is told how far it's got"
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = remote_job.delight_task(folder, True, lambda line: None, model=Fake(), dev="cpu")
    lines = printed.getvalue().splitlines()
    assert status == 0, lines[-3:]
    result = json.loads(next(line for line in lines if line.startswith("@@result "))[9:])
    assert result["files"] == sorted(f.name for f in (folder / "out").iterdir()) and delight.RECORD in result["files"], result
    return result, folder


server.offloading = lambda: True
server.MACHINES.able = lambda task: 1 if task == "delight" else 0
server.MACHINES.task = machine
threading.Thread(target=server.delit_worker, daemon=True).start()
for _ in range(900):
    state = server.delit_state(one)
    if state["state"] != "making":
        break
    time.sleep(0.2)
delight.SIDE_MOST = side_most
assert state["state"] == "ready", state
assert asked == [{"task": "delight", "version": server.DELIGHT_SCRIPT, "mem_gb": 5.5, "take_within": server.DELIT_TAKE_WITHIN,
                  "label": f"textures' own light: {one}", "prio": pullwork.PRIO_USER}], asked
kept = delight.record(src.parent)
assert kept and kept["key"] == job["key"] and state["v"] == kept["made"] and not (packed / (delight.DIR + ".new")).exists()
assert state["images"] == {names[0]: [[256, "g0-256.jpg"], [512, "g0.jpg"]], names[1]: [[256, "g1-256.jpg"], [512, "g1.jpg"]],
                           "t0.jpg": [[256, "g2.jpg"]], "mesh.preview.baked.jpg": [[256, "g3.jpg"]]}, \
    (state["images"], "each size smallest first; a texture over the most a picture is kept at has it at a whole share of its size")
with Image.open(packed / delight.DIR / "g2.jpg") as im:
    assert im.size == (256, 256)
for _ in range(50):
    if not server._delit_now:
        break
    time.sleep(0.1)
assert server.delit_progress() == {"waiting": 0, "able": 1, "now": None}
assert not (tmp / "job-1").exists(), "what came back is cleared away"

# a machine whose GPU runs out of memory part-way hands the job back for another, as one with no GPU or an image without the model's code does


class Full:
    def shading(self, rgb, seed=0):
        raise type("OutOfMemoryError", (RuntimeError,), {})("CUDA out of memory. Tried to allocate 2.00 GiB")


found = server.delit_source(one, job=True)
printed = io.StringIO()
with contextlib.redirect_stdout(printed):
    status = remote_job.delight_task(arrived(tmp / "job-full", found["files"], found["args"]), True, lambda line: None, model=Full(), dev="cpu")
last = printed.getvalue().splitlines()[-1]
assert status == 1 and last == f"FAILED: {delight.GPU_FULL}: handed back for another machine (needs_other_machine=1)", last
assert pullwork.HANDED_BACK_OTHER.search(last) and "FAILED:" in last, "the board gives it to another machine, and doesn't hold it against this one"

# what's refused of what comes back, the pictures it has kept each time


def back(change):
    """What a machine sent back for the first mesh, changed: its out/ folder."""
    folder = tmp / f"back-{change.__name__}"
    shutil.copytree(packed / delight.DIR, folder)
    made = json.loads((folder / delight.RECORD).read_text())
    change(folder, made)
    (folder / delight.RECORD).write_text(json.dumps(made))
    return folder


def older(folder, made):
    made["version"] = delight.VERSION - 1


def stranger(folder, made):
    made["images"]["someone-elses.jpg"] = made["images"]["t0.jpg"]


def lacking(folder, made):
    del made["images"][names[1]]


def none_own(folder, made):
    del made["images"][names[0]], made["images"][names[1]]


def no_size(folder, made):
    del made["images"][names[0]]["size"]


def odd_side(folder, made):
    made["images"]["t0.jpg"]["smaller"] = {"half": "g2.jpg"}


def misnamed(folder, made):
    made["images"]["t0.jpg"]["file"] = "../../mesh.glb"


def no_picture(folder, made):
    (folder / "g1.jpg").write_bytes(b"<html>")


for change, why in ((older, "as delight.py makes them now"), (stranger, "isn't the pictures asked for"), (none_own, "isn't the pictures asked for"),
                    (no_size, "doesn't say each picture's size and file"), (odd_side, "doesn't say each picture's size and file"),
                    (misnamed, "isn't named as one"), (no_picture, "isn't a JPEG")):
    try:
        server.take_delit(one, found, back(change))
        raise AssertionError(f"taken: {change.__name__}")
    except RuntimeError as e:
        assert why in str(e), (change.__name__, e)
    assert delight.record(src.parent) == kept and src.is_file(), change.__name__
    assert server.delit_state(one)["state"] == "ready", "and the viewer's still told of those it has"
# an image of its own that none of its shown faces is drawn with comes back with no picture: the rest are taken
got = server.take_delit(one, found, back(lacking))
state = server.delit_state(one)
assert list(got["images"]) == [names[0], "t0.jpg", "mesh.preview.baked.jpg"] and list(state["images"]) == list(got["images"]) and state["v"] == got["made"], state
assert sorted(f.name for f in (packed / delight.DIR).iterdir()) == ["delit.json", "g0-256.jpg", "g0.jpg", "g2.jpg", "g3.jpg"]
kept = delight.record(src.parent)
# a kept record that doesn't say a picture's size (none is taken so) isn't told to the viewer, where it failed every ask
good = (packed / delight.DIR / delight.RECORD).read_text()
(packed / delight.DIR / delight.RECORD).write_text(json.dumps({**kept, "images": {names[0]: {"file": "g0.jpg"}}}))
assert server.delit_state(one, ask=False) == {"state": "none", "why": "not made yet"}
(packed / delight.DIR / delight.RECORD).write_text(good)
assert server.delit_state(one, ask=False) == state
whole_back = back(lambda folder, made: None)
os.utime(src, ns=(1, 1_700_000_000_000_000_000))
try:
    server.take_delit(one, found, whole_back)
    raise AssertionError("taken for a mesh that changed meanwhile")
except RuntimeError as e:
    assert "changed meanwhile" in str(e), e
# its mesh changed: the pictures it has aren't its own any more, and are made again when asked for
assert delight.record(src.parent) == kept and server.delit_state(one, ask=False) == {"state": "none", "why": "not made yet"}

# what's said when it can't be done: no machine (asked of them again in a while), a machine that can't (the same), and
# a mesh it fails on, or a passing trouble that can't be told from that (again when asked for, but ever less often)
two = "bbbb00000003"


def later(mid):
    """... a mesh's wait before it's tried again is over."""
    failed = server._delit_failed[mid]
    server._delit_failed[mid] = (*failed[:2], time.time() - 1, failed[3])


def settled(mid):
    for _ in range(300):
        state = server.delit_state(mid)
        if state["state"] != "making" and not server._delit_now:       # (and its thread done with it: what it notes last is looked at below)
            return state
        time.sleep(0.1)
    raise AssertionError(f"still making: {state}")


server.MACHINES.able = lambda task: 0
state = settled(two)
assert state == {"state": "failed", "why": "no machine with a GPU could take it just now: try again in a few minutes"} and len(asked) == 1, state
assert server.delit_state(two) == state and not server._delit_queued, "not asked of them again at once"
assert 0 < server._delit_failed[two][2] - time.time() <= server.DELIT_RETRY
later(two)
server.MACHINES.able = lambda task: 1
fails.append(compute.ComputeUnavailable("none took it"))
assert settled(two)["why"].startswith("no machine with a GPU could take it just now") and len(asked) == 2
for n, why in enumerate((delight.NO_GPU, delight.LACKED, delight.GPU_FULL), 3):
    later(two)
    fails.append(RuntimeError(f"{why}: handed back for another machine (needs_other_machine=1)"))
    state = settled(two)
    assert state["why"] == "the machine that took it couldn't make them: try again in a few minutes" and len(asked) == n, (why, state)
    assert 0 < server._delit_failed[two][2] - time.time() <= server.DELIT_RETRY and server._delit_failed[two][3] == 0, "nothing wrong with the mesh"
assert server.DELIT_AGAIN == (600, 3600, 86400)
for times, wait in enumerate((*server.DELIT_AGAIN, server.DELIT_AGAIN[-1]), 1):
    later(two)
    fails.append(RuntimeError("no view of it shows enough of its surface from outside"))
    state = settled(two)
    assert state == {"state": "failed", "why": "they couldn't be made (no view of it shows enough of its surface from outside)"}, state
    until, running = server._delit_failed[two][2:]
    assert running == times and wait - 30 < until - time.time() <= wait, (times, until - time.time())
    assert server.delit_state(two) == state and not server._delit_queued and len(asked) == 5 + times, "not tried over and over"
# ... or at once when its mesh changes. A job stopped by hand on the first worker meanwhile, whose control the threads given
# none share, isn't this thread's to be stopped by: it ended the thread, and every mesh asked for after waited for good
os.utime(server.MESHES / two / "mesh.glb", ns=(1, 1_700_000_000_000_000_000))
server.shared_control.stop()
try:
    state = settled(two)
finally:
    server.shared_control.begin()
assert state["state"] == "ready" and list(state["images"]) == names and len(asked) == 10 and two not in server._delit_failed, state
print("the server OK")

# the routes: how a mesh's stand, and each picture; neither for whom it isn't offered to
from http.server import ThreadingHTTPServer  # noqa: E402

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{httpd.server_address[1]}/api/meshes/{two}"
got = json.loads(urllib.request.urlopen(f"{url}/delit").read())
assert got == state, got
with urllib.request.urlopen(f"{url}/delit/g0-256.jpg?v={state['v']}") as r:
    assert r.headers["Content-Type"] == "image/jpeg" and r.read() == (server.MESHES / two / glbpack.DIR / delight.DIR / "g0-256.jpg").read_bytes()
server.sun_mesh(two)        # (Sun mode says whether Relit is offered once it has the mesh's sun)
got = json.loads(urllib.request.urlopen(f"{url}/sun").read())
assert got["state"] == "ready" and got["relit"] is True, got
for bad in ("/delit/delit.json", "/delit/g0-25.jpg", "/delit/g9.jpg", "/delit/..%2F..%2Fmesh.glb"):
    try:
        urllib.request.urlopen(url + bad)
        raise AssertionError(f"served: {bad}")
    except urllib.error.HTTPError as e:
        assert e.code == 404, (bad, e.code)
# made of its own textures: where those aren't shown as they are, neither are the pictures it has already
server.settings().update({"site.textures": "none"})
assert json.loads(urllib.request.urlopen(f"{url}/delit").read()) == {"state": "none", "why": "its photos' colours aren't shown as they are here"}
try:
    urllib.request.urlopen(f"{url}/delit/g0-256.jpg?v={state['v']}")
    raise AssertionError("served with textures hidden")
except urllib.error.HTTPError as e:
    assert e.code == 403, e.code
server.settings().update({"site.textures": "all"})
assert json.loads(urllib.request.urlopen(f"{url}/delit").read()) == state
server.settings().update({"viewer.relit": "off"})
for path in ("/delit", "/delit/g0-256.jpg"):
    try:
        urllib.request.urlopen(url + path)
        raise AssertionError(f"served to whom it isn't offered: {path}")
    except urllib.error.HTTPError as e:
        assert e.code == 404, (path, e.code)
assert json.loads(urllib.request.urlopen(f"{url}/sun").read())["relit"] is False
httpd.shutdown()
print("the routes OK")

# ---- the viewer's side: which size of each picture it holds (frontend/sun.js) ------------------------------------------
node = shutil.which("node")
if not node:
    print("SKIPPED the viewer's side: needs node")
else:
    shutil.copy(ROOT / "frontend" / "sun.js", tmp / "sun.mjs")
    kept_at = {"a": [[256, "a-256"], [512, "a-512"], [1024, "a-1024"], [2048, "a"]], "b": [[256, "b-256"], [400, "b"]], "c": []}
    cases = [[{"a": 2048, "b": 400}, None], [{"a": 1024, "b": 256}, None], [{"a": 2574, "b": 100, "c": 512, "d": 512}, None], [{"a": 2048, "b": 400}, 3e6],
             [{"a": 2048, "b": 400}, 0], [{"a": 2048}, 2048 ** 2 * 16 / 3], [{"a": 2048}, 2048 ** 2 * 16 / 3 - 1]]
    (tmp / "plan.mjs").write_text(f"""
import {{ BASE, delitPlan }} from '{tmp / "sun.mjs"}';
const out = {{ base: BASE, plans: [] }};
for (const [shown, room] of {json.dumps(cases)}) {{
  const p = delitPlan({json.dumps(kept_at)}, shown, room === null ? Infinity : room);
  out.plans.push({{ plan: p.plan, bytes: p.bytes, ceiling: Number.isFinite(p.ceiling) ? p.ceiling : null }});
}}
console.log(JSON.stringify(out));
""")
    got = json.loads(subprocess.run([node, str(tmp / "plan.mjs")], capture_output=True, text=True, check=True, timeout=120).stdout)
    assert got["base"] == delight.BASE, "sun.js's BASE is delight.py's"
    full, plans = lambda side: side ** 2 * 16 / 3, got["plans"]  # noqa: E731
    assert plans[0] == {"plan": {"a": [2048, "a"], "b": [400, "b"]}, "bytes": full(2048) + full(400), "ceiling": None}, plans[0]
    assert plans[1]["plan"] == {"a": [1024, "a-1024"], "b": [256, "b-256"]}, "no bigger than its texture as drawn"
    assert plans[2]["plan"] == {"a": [2048, "a"], "b": [256, "b-256"]}, "its largest under a bigger texture, its smallest under a smaller; none for one with none"
    assert plans[3] == {"plan": {"a": [512, "a-512"], "b": [400, "b"]}, "bytes": full(512) + full(400), "ceiling": 512}, "kept to a side at which they all fit"
    assert plans[4]["plan"] == {"a": [256, "a-256"], "b": [256, "b-256"]} and plans[4]["ceiling"] == 256, "its smallest, whatever the room"
    assert plans[5]["plan"] == {"a": [2048, "a"]} and plans[6]["plan"] == {"a": [1024, "a-1024"]}
    print("the viewer's side OK")

shutil.rmtree(tmp, ignore_errors=True)
print("ALL DELIGHT TESTS PASSED")
