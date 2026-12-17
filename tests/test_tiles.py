#!/usr/bin/env python3
"""A mesh's tiles (tiles.py), on a small wavy sheet of two textures split into tiles of a few hundred faces: every face
in one leaf, its own; tiles above them simplified, with textures of their own; and no cracks where tiles of different
levels meet. Offline; needs node, xatlas and scipy."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import tiles  # noqa: E402

if not tiles.available():
    print("skipping: tiles need xatlas, scipy and node")
    sys.exit(0)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
NX, NY = 80, 40
FACES = NX * NY * 2


def sheet():
    """A wavy sheet of shared corners, its left three quarters one texture and the rest another: [(P, U, I), ...]."""
    parts = []
    for x0, x1 in ((0, 60), (60, NX)):
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(NY + 1), indexing="ij")
        P = np.c_[xs.ravel(), ys.ravel(), 2 * np.sin(xs.ravel() / 5) * np.cos(ys.ravel() / 7)].astype("<f4")
        U = np.c_[(xs.ravel() - x0) / (x1 - x0), ys.ravel() / NY].astype("<f4")
        at = lambda i, j: i * (NY + 1) + j  # noqa: E731
        I = []
        for i in range(x1 - x0):
            for j in range(NY):
                I += [[at(i, j), at(i + 1, j), at(i, j + 1)], [at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)]]
        parts.append((P, U, np.array(I, "<u4")))
    return parts


def faces_of(glb: pathlib.Path):
    """A GLB's faces as corner positions, (n, 3, 3), whatever its compression (via glbpack's reader in node)."""
    import subprocess
    r = subprocess.run(["node", "-e", f"""
      import('{ROOT}/backend/vendor/meshoptimizer/meshopt_decoder.mjs').then(async ({{ MeshoptDecoder: D }}) => {{
        await D.ready;
        const fs = await import('fs'), b = fs.readFileSync('{glb}');
        const jl = b.readUInt32LE(12), j = JSON.parse(b.subarray(20, 20 + jl)), bin = b.subarray(28 + jl);
        const view = i => {{
          const v = j.bufferViews[i], e = v.extensions?.EXT_meshopt_compression;
          if (!e) return bin.subarray(v.byteOffset || 0, (v.byteOffset || 0) + v.byteLength);
          const out = new Uint8Array(e.count * e.byteStride);
          D.decodeGltfBuffer(out, e.count, e.byteStride, bin.subarray(e.byteOffset || 0, (e.byteOffset || 0) + e.byteLength), e.mode, e.filter);
          return out;
        }};
        const out = [];
        for (const p of j.meshes[0].primitives) {{
          const pa = j.accessors[p.attributes.POSITION], ia = j.accessors[p.indices];
          const pv = view(pa.bufferView), iv = view(ia.bufferView);
          const stride = j.bufferViews[pa.bufferView].byteStride || 12;
          const T = ia.componentType === 5125 ? Uint32Array : Uint16Array;
          const idx = new T(iv.buffer, iv.byteOffset + (ia.byteOffset || 0), ia.count);
          const dv = new DataView(pv.buffer, pv.byteOffset + (pa.byteOffset || 0));
          const norm = pa.normalized, ct = pa.componentType;
          const read = (i, k) => ct === 5126 ? dv.getFloat32(i * stride + k * 4, true) : ct === 5123 ? dv.getUint16(i * stride + k * 2, true) / (norm ? 65535 : 1) : dv.getInt16(i * stride + k * 2, true) / (norm ? 32767 : 1);
          const node = j.nodes.find(n => n.mesh === 0) || {{}};
          const s = node.scale || [1, 1, 1], t = node.translation || [0, 0, 0];
          for (const i of idx) out.push(read(i, 0) * s[0] + t[0], read(i, 1) * s[1] + t[1], read(i, 2) * s[2] + t[2]);
        }}
        process.stdout.write(JSON.stringify(out));
      }});"""], capture_output=True, text=True, check=True)
    return np.array(json.loads(r.stdout)).reshape(-1, 3, 3)


def open_edges(faces) -> np.ndarray:
    """The edges of faces (as corner positions) only one face has, as their two ends."""
    q = np.round(faces.reshape(-1, 3) / 1e-3).astype(np.int64)
    _, vid = np.unique(q, axis=0, return_inverse=True)
    F = vid.ravel().reshape(-1, 3)
    E = np.sort(np.r_[F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]], axis=1)
    e, n = np.unique(E, axis=0, return_counts=True)
    ends = faces.reshape(-1, 3)
    pos = {}
    for k, v in enumerate(vid.ravel()):
        pos.setdefault(v, ends[k])
    return np.array([[pos[a], pos[b]] for a, b in e[n == 1]])


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    src = d / "mesh.glb"
    tiles._multi_glb(src, [(P, U, I, f"tex_{k}.png") for k, (P, U, I) in enumerate(sheet())])
    Image.new("RGB", (64, 64), (220, 30, 30)).save(d / "tex_0.png")
    Image.new("RGB", (64, 64), (30, 30, 220)).save(d / "tex_1.png")
    tiles.LEAF_FACES, tiles.NODE_FACES, tiles.NODE_SIDE, tiles.ROOT_SIDE = 400, 400, 128, 256
    lines = []
    rec = tiles.build(src, d, log=lines.append)
    saved = json.loads((d / "tiles" / "tiles.json").read_text())
    assert saved == json.loads(json.dumps(rec)) and rec["version"] == tiles.TILES and rec["faces"] == FACES
    nodes = {n["id"]: n for n in rec["nodes"]}
    leaves = [n for n in nodes.values() if not n["children"]]
    assert sum(n["faces"] for n in leaves) == FACES and all(n["faces"] <= 400 for n in leaves), [n["faces"] for n in leaves]
    seen = np.concatenate([np.frombuffer((d / "tiles" / f"t{n['id']}.faces.bin").read_bytes(), "<u4") for n in leaves])
    assert sorted(seen.tolist()) == list(range(FACES)), "every face in one leaf"
    assert all(n["error"] == 0 and n["images"] and set(n["images"]) <= {"tex_0.png", "tex_1.png"} for n in leaves)
    root = nodes[rec["root"]]
    assert root["faces"] <= 1.5 * 400 and root["texture"] == "t0.jpg" and (d / "tiles" / "t0.jpg").exists(), root
    assert all(1 < len(n["children"]) <= tiles.FANOUT for n in nodes.values() if n["children"])
    for n in nodes.values():
        for c in n["children"]:
            assert n["error"] >= nodes[c]["error"], "a parent no nearer the mesh than its children"
        assert abs(sum(n["normals"]) - 1) < 1e-3 and len(n["normals"]) == 26
        origin = np.frombuffer((d / "tiles" / f"t{n['id']}.faces.bin").read_bytes(), "<u4")
        assert len(origin) == n["faces"] and origin.max() < FACES
    px = np.asarray(Image.open(d / "tiles" / "t0.jpg").convert("RGB")).reshape(-1, 3).astype(int)
    assert ((px[:, 0] > 150) & (px[:, 2] < 90)).sum() > ((px[:, 2] > 150) & (px[:, 0] < 90)).sum() > 0, "its colours from the mesh's"
    print(f"{len(nodes)} tiles, {len(leaves)} leaves, root {root['faces']} faces, error {root['error']:.3f} OK")

    # tiles of different levels together: the root's first child as its own children's, the rest coarse. No crack:
    # every open edge is on the sheet's own edge
    first = nodes[root["children"][0]]
    shown = [c for c in first["children"]] + root["children"][1:]
    faces = np.concatenate([faces_of(d / "tiles" / f"t{i}.glb") for i in shown])
    ends = open_edges(faces)
    on_edge = lambda p: np.isclose(p[:, 0], 0, atol=1e-3) | np.isclose(p[:, 0], NX, atol=1e-3) | np.isclose(p[:, 1], 0, atol=1e-3) | np.isclose(p[:, 1], NY, atol=1e-3)  # noqa: E731
    inner = ~(on_edge(ends[:, 0]) & on_edge(ends[:, 1]))
    assert not inner.any(), f"{inner.sum()} open edges inside the sheet, of {len(ends)}: {ends[inner][:3]}"
    print(f"levels side by side: {len(shown)} tiles, no cracks OK")

# a speck of faces far smaller than welding's cells, as many as the sheet's half: the tiles above its leaves had no faces
# left once welded, and couldn't be laid out (8840fca8b681's 236k faces in 2.5 cm, from photos placed shrunk: "zero-size
# array to reduction operation minimum", Dec 2026). They're made of its own faces.
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    src = d / "mesh.glb"
    xs, ys = np.meshgrid(np.arange(41), np.arange(41), indexing="ij")
    Ps = np.c_[1000 + 1e-4 * xs.ravel(), 1e-4 * ys.ravel(), 1e-5 * np.sin(xs.ravel())].astype("<f4")
    Us = np.c_[xs.ravel() / 40, ys.ravel() / 40].astype("<f4")
    Is = np.array([[i * 41 + j, (i + 1) * 41 + j, i * 41 + j + 1] for i in range(40) for j in range(40)]
                  + [[(i + 1) * 41 + j, (i + 1) * 41 + j + 1, i * 41 + j + 1] for i in range(40) for j in range(40)], "<u4")
    parts = [(P, U, I, f"tex_{k}.png") for k, (P, U, I) in enumerate(sheet())] + [(Ps, Us, Is, "tex_0.png")]
    tiles._multi_glb(src, parts)
    Image.new("RGB", (64, 64), (220, 30, 30)).save(d / "tex_0.png")
    Image.new("RGB", (64, 64), (30, 30, 220)).save(d / "tex_1.png")
    rec = tiles.build(src, d, log=lambda line: None)
    nodes = {n["id"]: n for n in rec["nodes"]}
    leaves = [n for n in nodes.values() if not n["children"]]
    seen = np.concatenate([np.frombuffer((d / "tiles" / f"t{n['id']}.faces.bin").read_bytes(), "<u4") for n in leaves])
    assert sorted(seen.tolist()) == list(range(FACES + len(Is))), "every face in one leaf, the speck's too"
    specks = [n for n in nodes.values() if n["children"] and n["box"][0][0] >= 999]
    assert specks and all(n["faces"] > 0 and n["box"][1][0] - n["box"][0][0] < 0.01 for n in specks), specks
    for n in specks:
        origin = np.frombuffer((d / "tiles" / f"t{n['id']}.faces.bin").read_bytes(), "<u4")
        assert len(origin) == n["faces"] and origin.min() >= FACES, "of the speck's own faces"
    print(f"a speck finer than welding: {len(specks)} tiles above its leaves made of its own faces OK")
print("ALL TILES TESTS PASSED")
