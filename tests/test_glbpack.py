#!/usr/bin/env python3
"""Packed copies of meshes for the viewer (glbpack.py), on a small GLB built here as OpenMVS writes them: two textures,
the second's geometry in a data URI, and stray pieces. Offline; needs node or deno, and numpy."""
from __future__ import annotations

import base64
import json
import os
import pathlib
import shutil
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import glbpack  # noqa: E402
import meshclean  # noqa: E402

try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping")
    sys.exit(0)
if not glbpack.available():
    print("neither node nor deno is installed: skipping (the viewer then gets meshes as they are)")
    sys.exit(0)


def grid(nx: int, ny: int, x0: float = 0.0, seam: bool = False):
    """A wavy sheet of 2 * nx * ny triangles; with seam, its vertices doubled down the middle, as along a texture seam."""
    P, I, index = [], [], {}

    def vertex(i, j, side=0):
        key = (i, j, side if seam and i == nx // 2 else 0)
        if key not in index:
            index[key] = len(P)
            P.append((x0 + i, float(j), 0.3 * np.sin(i / 3) * np.cos(j / 4)))
        return index[key]
    for i in range(nx):
        for j in range(ny):
            a, b, c, d = vertex(i, j, 1), vertex(i + 1, j), vertex(i, j + 1, 1), vertex(i + 1, j + 1)
            I += [(a, b, c), (b, d, c)]
    return np.array(P, "<f4"), np.array(I, "<u4")


def join(*parts):
    Ps, Is, off = [], [], 0
    for P, I in parts:
        Ps.append(P)
        Is.append(I + off)
        off += len(P)
    return np.vstack(Ps), np.vstack(Is).astype("<u4")


def write_glb(path: pathlib.Path, parts: list[tuple], extensions: list[str] = ()) -> None:
    """Primitives with texture coordinates, the first in the BIN chunk and the others in data URIs."""
    j = {"asset": {"version": "2.0", "generator": "OpenMVS"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "buffers": [], "bufferViews": [], "accessors": [], "extensionsUsed": ["KHR_materials_unlit", *extensions],
         "images": [{"uri": f"tex_{k}.png"} for k in range(len(parts))], "textures": [{"source": k} for k in range(len(parts))],
         "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": k}}} for k in range(len(parts))], "meshes": [{"primitives": []}]}
    first = b""
    for k, (P, I) in enumerate(parts):
        uv = ((P[:, :2] - P[:, :2].min(0)) / np.ptp(P[:, :2], 0).max()).astype("<f4")
        blob, views = bytearray(), []
        for data, target in ((P, 34962), (uv, 34962), (I, 34963)):
            views.append((len(blob), data.nbytes, target))
            blob += data.tobytes()
        if k:
            j["buffers"].append({"byteLength": len(blob), "uri": "data:application/octet-stream;base64," + base64.b64encode(bytes(blob)).decode()})
        else:
            j["buffers"].append({"byteLength": len(blob)})
            first = bytes(blob)
        view = len(j["bufferViews"])
        j["bufferViews"] += [{"buffer": k, "byteOffset": off, "byteLength": n, "target": t} for off, n, t in views]
        acc = len(j["accessors"])
        j["accessors"] += [{"bufferView": view, "componentType": 5126, "count": len(P), "type": "VEC3", "min": P.min(0).tolist(), "max": P.max(0).tolist()},
                           {"bufferView": view + 1, "componentType": 5126, "count": len(P), "type": "VEC2"},
                           {"bufferView": view + 2, "componentType": 5125, "count": I.size, "type": "SCALAR"}]
        j["meshes"][0]["primitives"].append({"attributes": {"POSITION": acc, "TEXCOORD_0": acc + 1}, "indices": acc + 2, "material": k})
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    first += b"\0" * (-len(first) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(first)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(first), 0x004E4942) + first)


rock = grid(60, 40, seam=True)              # 4800 faces
rock_b = grid(20, 40, x0=60.0)              # 1600 more, touching it, in the second texture
stray = grid(2, 2, x0=300.0)                # 8 faces, hidden
scene = [join(rock, stray), rock_b]
FACES = 4808 + 1600

with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    src = d / "mesh.glb"
    write_glb(src, scene)
    original = src.read_bytes()
    assert glbpack.image_files(src) == ["tex_0.png", "tex_1.png"]
    assert glbpack.record(src) is None and glbpack.path(src, "full") is None, "nothing packed yet"

    # --- the full copy: every face, in another order, which maps back to the mesh's own
    lines = []
    rec = glbpack.pack(src, lines.append, extra={"textures": {"tex_0.png": {"side": 2048}}}, preview_faces=1000)
    assert glbpack.made_for(rec, 1000) and not glbpack.made_for(rec, 1500) and not glbpack.made_for(rec, 0)
    assert src.read_bytes() == original, "the mesh's own file doesn't change"
    assert rec["full"]["faces"] == FACES == rec["source_faces"] and rec["textures"] == {"tex_0.png": {"side": 2048}}, rec
    assert rec["full"]["bytes"] < len(original) / 2, (rec["full"]["bytes"], len(original))
    assert "packed for viewing" in lines[0] and "preview of" in lines[0], lines
    assert glbpack.record(src) == rec and sorted(p.name for p in (d / glbpack.DIR).iterdir()) == [
        "mesh.full.faces.bin", "mesh.full.glb", "mesh.json", "mesh.preview.faces.bin", "mesh.preview.glb"]
    packed = glbpack.path(src, "full").read_bytes()
    n = struct.unpack("<I", packed[12:16])[0]
    j = json.loads(packed[20:20 + n])
    assert j["extensionsRequired"] == ["EXT_meshopt_compression"] and "KHR_materials_unlit" in j["extensionsUsed"], j["extensionsUsed"]
    assert j["asset"]["extras"]["bouldermesh"] == {"lod": "full", "faces": FACES} and j["asset"]["generator"] == "OpenMVS"
    assert j["images"] == [{"uri": "tex_0.png"}, {"uri": "tex_1.png"}], "the same texture files, beside it"
    prims = j["meshes"][0]["primitives"]
    assert [j["accessors"][p["indices"]]["count"] // 3 for p in prims] == [4808, 1600], "the same primitives and faces"
    uv = j["accessors"][prims[0]["attributes"]["TEXCOORD_0"]]
    assert (uv["componentType"], uv["normalized"]) == (5123, True), uv
    pos = j["accessors"][prims[0]["attributes"]["POSITION"]]
    assert pos["componentType"] == 5126 and abs(pos["max"][0] - 302) < 1e-2 and abs(pos["min"][0]) < 1e-3, "in the same coordinates"
    origin = np.frombuffer(glbpack.path(src, "full", faces=True).read_bytes(), "<u4")
    assert np.array_equal(np.sort(origin), np.arange(FACES)) and not np.array_equal(origin, np.arange(FACES)), "every face once, reordered"
    assert origin[:4808].max() < 4808 <= origin[4808:].min(), "each primitive's own"
    print("full copy OK")

    # --- the preview: fewer faces, each from the piece its source face is in
    prev = rec["preview"]
    assert 800 <= prev["faces"] <= 1200 and prev["bytes"] < rec["full"]["bytes"], prev
    porigin = np.frombuffer(glbpack.path(src, "preview", faces=True).read_bytes(), "<u4")
    assert len(porigin) == prev["faces"] and porigin.max() < FACES
    print("preview OK")

    # --- the cleanup, put in each copy's order
    cleanup = meshclean.clean(d, lambda line: None)
    assert cleanup["removed"] == [2], cleanup
    labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
    full = np.frombuffer(glbpack.labels(src, "full", d / meshclean.FACES_FILE, 2), "<u2")
    assert np.array_equal(full, labels[origin]) and (full == 2).sum() == 8
    pl = np.frombuffer(glbpack.labels(src, "preview", d / meshclean.FACES_FILE, 2), "<u2")
    assert len(pl) == prev["faces"] and set(pl.tolist()) <= {0, 1, 2} and (pl == 0).sum() > (pl == 1).sum() > (pl == 2).sum()
    (d / "small.bin").write_bytes(b"\0\0" * 10)
    try:
        glbpack.labels(src, "full", d / "small.bin", 2)
        raise AssertionError("a cleanup of another mesh")
    except ValueError as e:
        assert "doesn't fit" in str(e)
    print("cleanup OK")

    # --- out of date, then packed again; a mesh under twice the preview's size gets none, and its old one goes
    os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 10**9))
    assert glbpack.record(src) is None and glbpack.path(src, "full") is None and glbpack.labels(src, "full", d / meshclean.FACES_FILE, 2) is None
    rec = glbpack.pack(src, lambda line: None, preview_faces=FACES // 2 + 1)
    assert "preview" not in rec and glbpack.path(src, "preview") is None and not (d / glbpack.DIR / "mesh.preview.glb").exists()
    rec = glbpack.pack(src, lambda line: None, preview_faces=FACES // 2)
    assert 0.8 * FACES // 2 <= rec["preview"]["faces"] <= FACES // 2 and glbpack.path(src, "preview")
    rec = glbpack.pack(src, lambda line: None, preview_faces=0)
    assert "preview" not in rec and glbpack.made_for(rec, 0), "0: no previews"
    print("repacking OK")

    # --- the middle copy phones get, only for a mesh of at least twice its faces; one packed before middle copies were
    # made, or for another size of them, is packed again, unless it's too small to have one
    assert "middle" not in rec and glbpack.made_for(rec, 0) and glbpack.path(src, "middle") is None, "too small for one by default"
    lines = []
    rec = glbpack.pack(src, lines.append, preview_faces=1000, middle_faces=2000)
    mid = rec["middle"]
    assert 1600 <= mid["faces"] <= 2400 and rec["preview"]["faces"] < mid["faces"] and 0 < mid["error"] <= 0.002, mid
    assert mid["bytes"] < rec["full"]["bytes"] and "for phones" in lines[0], lines
    morigin = np.frombuffer(glbpack.path(src, "middle", faces=True).read_bytes(), "<u4")
    assert len(morigin) == mid["faces"] and morigin.max() < FACES
    ml = np.frombuffer(glbpack.labels(src, "middle", d / meshclean.FACES_FILE, 2), "<u2")
    assert len(ml) == mid["faces"] and set(ml.tolist()) <= {0, 1, 2}
    assert glbpack.made_for(rec, 1000, 2000) and not glbpack.made_for(rec, 1000, 3000) and not glbpack.made_for(rec, 1000)
    # read back on the server, where the GLB is too big to (beta.geometry_or_copy()): the copy's faces, and the GLB's each is
    MV, MF = glbpack.decoded(glbpack.path(src, "middle"))
    assert MF.shape == (mid["faces"], 3) and MF.max() < len(MV) and MV.shape[1] == 3
    import beta  # noqa: E402
    real_geometry = beta.geometry
    beta.geometry = lambda mesh_dir: (_ for _ in ()).throw(MemoryError("too big"))
    import bowl  # noqa: E402
    import skyline  # noqa: E402
    try:
        GV, GF, gorigin = beta.geometry_or_copy(d)
        # as the skyline and the backdrop read it, its cleanup's hidden faces left out by the GLB's faces they come from
        for got in (skyline.mesh_points(d), bowl.mesh_points(d)):
            assert len(got) and np.isin(got.astype(np.float32).view("V12"), MV.astype(np.float32).view("V12")).all()
        # and the apps' capture plan, its guide made of the copy (a 500 at every asking for a big mesh's before)
        import captureplan  # noqa: E402
        captureplan.make(d, [], [], None, "copy")
        cV, cF, _, _ = captureplan.read_guide((d / captureplan.DIR / captureplan.GUIDE_FILE).read_bytes())
        assert len(cF) and np.isin(cV.astype(np.float32).view("V12"), MV.astype(np.float32).view("V12")).all(), "the copy's corners"
        shutil.rmtree(d / captureplan.DIR)
    finally:
        beta.geometry = real_geometry
    assert GF.shape == MF.shape and np.array_equal(gorigin, morigin)
    print("middle copy read back OK")
    old = {k: v for k, v in rec.items() if k not in ("middle", "middle_target")}
    assert not glbpack.made_for(old, 1000, 2000) and glbpack.made_for(old, 1000, FACES // 2 + 1), "made before them: again if big enough"
    rec = glbpack.pack(src, lambda line: None, preview_faces=1000, middle_faces=FACES // 2 + 1)
    assert "middle" not in rec and glbpack.path(src, "middle") is None and not (d / glbpack.DIR / "mesh.middle.glb").exists()
    print("middle copy OK")

    # --- none of a simplified copy's faces crosses the cut of a mesh edited by hand, and each is on the side it was on; made
    # again when that changes, and not for pieces cleanup found by itself
    cd = d / "cutmesh"
    cd.mkdir()
    sheet = grid(60, 40)
    write_glb(cd / "mesh.glb", [sheet])
    nf = len(sheet[1].reshape(-1, 3))
    mids = sheet[0][sheet[1].reshape(-1, 3)].mean(1)
    lab = (mids[:, 0] + mids[:, 1] * 0.7 > 41.3).astype("<u2")
    cut = lambda **k: (cd / "cleanup.json").write_text(json.dumps({"edits": 1, "removed": [1], "label_bytes": 2, **k}))
    cut(edits=0)
    lab.tofile(cd / "cleanup_faces.bin")
    r0 = glbpack.pack(cd / "mesh.glb", lambda line: None, preview_faces=900, middle_faces=0)
    assert r0["cut"] is None and glbpack.made_for(glbpack.record(cd / "mesh.glb"), 900, 0)

    def wrong():        # of the preview's faces, how many aren't where the side they're taken for was
        o = np.fromfile(glbpack.path(cd / "mesh.glb", "preview", faces=True), "<u4")
        import subprocess
        (d / "corn.mjs").write_text(f"""import fs from 'node:fs';
import {{ MeshoptDecoder as D }} from '{(ROOT / "backend/vendor/meshoptimizer/meshopt_decoder.mjs").as_uri()}';
await D.ready; const b = fs.readFileSync(process.argv[2]), n = b.readUInt32LE(12), j = JSON.parse(b.toString('utf8', 20, 20 + n)), x = b.subarray(28 + n);
const g = i => {{ const a = j.accessors[i], e = j.bufferViews[a.bufferView].extensions.EXT_meshopt_compression, o = new Uint8Array(e.count * e.byteStride); D.decodeGltfBuffer(o, e.count, e.byteStride, new Uint8Array(x.buffer, x.byteOffset + e.byteOffset, e.byteLength), e.mode, e.filter); return o.buffer; }};
const p = j.meshes[0].primitives[0]; console.log(JSON.stringify([Array.from(new Float32Array(g(p.attributes.POSITION))), Array.from(new Uint32Array(g(p.indices)))]));""")
        P, F = json.loads(subprocess.run(["node", str(d / "corn.mjs"), str(glbpack.path(cd / "mesh.glb", "preview"))], capture_output=True, text=True, check=True).stdout)
        T = np.array(P).reshape(-1, 3)[np.array(F).reshape(-1, 3)]
        s = T[..., 0] + T[..., 1] * 0.7 - 41.3
        return int(((s.max(1) > 2.6) & (lab[o] == 0)).sum() + ((s.min(1) < -2.6) & (lab[o] == 1)).sum())
    before = wrong()
    cut()
    assert not glbpack.made_for(glbpack.record(cd / "mesh.glb"), 900, 0), "cut since: made again"
    full = (cd / "packed" / "mesh.full.glb").stat().st_ino
    r1 = glbpack.pack(cd / "mesh.glb", lambda line: None, preview_faces=900, middle_faces=0)
    assert before > 0 and wrong() == 0 and r1["cut"], (before, wrong())
    assert (cd / "packed" / "mesh.full.glb").stat().st_ino == full and glbpack.made_for(glbpack.record(cd / "mesh.glb"), 900, 0)
    cut(removed=[0])
    assert not glbpack.made_for(glbpack.record(cd / "mesh.glb"), 900, 0)
    print("cuts OK")

    # --- simplified copies don't part where one primitive's faces go on in another's, even with the copies of the
    # vertices there a hair apart, as OpenMVS writes them (they did: Exodia's preview was full of holes, Nov 28)
    import subprocess
    left, right = grid(30, 30), grid(30, 30, x0=30.0)
    shifted = right[0].copy()
    edge_l, edge_r = np.flatnonzero(left[0][:, 0] == 30.0), np.flatnonzero(shifted[:, 0] == 30.0)
    z_at = {float(left[0][v, 1]): left[0][v, 2] for v in edge_l}
    shifted[edge_r, 2] = [z_at[float(shifted[v, 1])] for v in edge_r]     # the same edge, but for x a hair over
    shifted[edge_r, 0] += 1e-5
    (d / "two").mkdir()
    write_glb(d / "two" / "mesh.glb", [left, (shifted, right[1])])
    rec2 = glbpack.pack(d / "two" / "mesh.glb", lambda line: None, preview_faces=700, middle_faces=0)
    assert rec2["preview"]["faces"] < 0.5 * 3600 and rec2["simplified"] == glbpack.SIMPLIFIED, rec2
    decoder = (ROOT / "backend" / "vendor" / "meshoptimizer" / "meshopt_decoder.mjs").as_uri()
    (d / "edge.mjs").write_text(f"""import fs from 'node:fs';
import {{ MeshoptDecoder as D }} from '{decoder}';
await D.ready;
const buf = fs.readFileSync(process.argv[2]), n = buf.readUInt32LE(12), json = JSON.parse(buf.toString('utf8', 20, 20 + n)), bin = buf.subarray(28 + n);
const get = i => {{ const a = json.accessors[i], e = json.bufferViews[a.bufferView].extensions.EXT_meshopt_compression, out = new Uint8Array(e.count * e.byteStride);
  D.decodeGltfBuffer(out, e.count, e.byteStride, new Uint8Array(bin.buffer, bin.byteOffset + e.byteOffset, e.byteLength), e.mode, e.filter); return out; }};
console.log(JSON.stringify(json.meshes[0].primitives.map(p => {{
  const P = new Float32Array(get(p.attributes.POSITION).buffer), I = new Uint32Array(get(p.indices).buffer), ys = new Set();
  for (const v of I) if (Math.abs(P[3 * v] - 30) < 1e-3) ys.add(Math.round(P[3 * v + 1] * 1000) / 1000);
  return [...ys].sort((a, b) => a - b);
}})));""")
    edges = json.loads(subprocess.run(["node", str(d / "edge.mjs"), str(glbpack.path(d / "two" / "mesh.glb", "preview"))],
                                      capture_output=True, text=True, check=True).stdout)
    assert edges[0] == edges[1] and 2 <= len(edges[0]) < 31, edges
    def as_before(src, how=None, **over):     # the record as it was kept before copies were simplified so, or otherwise
        f = src.parent / glbpack.DIR / f"{src.stem}.json"
        rec = {k: v for k, v in json.loads(f.read_text()).items() if k not in ("simplified", "primitives")} | over
        f.write_text(json.dumps(rec | ({"simplified": how} if how else {})))
        return glbpack.record(src)

    def files(src):
        return {f.name: (f.stat().st_ino, f.read_bytes()) for f in (src.parent / glbpack.DIR).iterdir() if f.suffix != ".json"}
    two, one = d / "two" / "mesh.glb", d / "one" / "mesh.glb"
    old = as_before(two)
    assert old["primitives"] == 2 and glbpack.lacking(old, 700, 0) == {"full", "preview"} and not glbpack.made_for(old, 700, 0), "parted: made again"
    assert glbpack.unsure(old, 700, 0) == {"full"}, "its every-face copy only if its grid is coarse"
    # only what lacks is made: the preview, the rest the very same files, and the picture, of the preview, drawn again
    was = files(two)
    rec = glbpack.pack(two, lambda line: None, preview_faces=700, middle_faces=0)
    now = files(two)
    assert {n for n in now if now[n][0] != was[n][0]} == {"mesh.preview.glb", "mesh.preview.faces.bin"}, sorted(now)
    assert rec["full"] == old["full"] and rec["made"] > old["made"] and "pictured" not in rec and glbpack.made_for(rec, 700, 0), rec
    # made all together, but squeezing faces (2 and 3): looked at, and left entirely as it was, with its version, if it has no
    # holes; made again if it has. The same if only its middle copy has
    for how in (2, 3):
        old = as_before(two, how=how)
        assert glbpack.lacking(old, 700, 0) == glbpack.unsure(old, 700, 0) == {"full", "preview"}, old
        was = files(two)
        rec = glbpack.pack(two, lambda line: None, preview_faces=700, middle_faces=0)
        assert files(two) == was and rec["made"] == old["made"] and rec["simplified"] == glbpack.SIMPLIFIED and "pictured" not in rec, rec
        assert rec["open"]["preview"] <= 1.02 * rec["open"]["source"] and {k: rec[k] for k in ("full", "preview")} == {k: old[k] for k in ("full", "preview")}, rec
    holed = [(P, np.delete(I.reshape(-1, 3), slice(200, 260), axis=0).ravel()) for P, I in (left, (shifted, right[1]))]
    (d / "holed").mkdir()
    write_glb(d / "holed" / "mesh.glb", holed)
    glbpack.pack(d / "holed" / "mesh.glb", lambda line: None, preview_faces=0, middle_faces=0)
    preview = d / "two" / glbpack.DIR / "mesh.preview.glb"
    preview.write_bytes(glbpack.path(d / "holed" / "mesh.glb", "full").read_bytes())
    old, was = as_before(two, how=3), files(two)
    rec = glbpack.pack(two, lambda line: None, preview_faces=700, middle_faces=0)
    now = files(two)
    assert rec["open"]["preview"] > 1.1 * rec["open"]["source"] and {n for n in now if now[n][0] != was[n][0]} == {"mesh.preview.glb", "mesh.preview.faces.bin"}, rec
    assert rec["made"] > old["made"] and "pictured" not in rec
    old = as_before(two, how=3, preview_target=600)
    assert glbpack.unsure(old, 700, 0) == {"full"}, "of another size: made again, whatever it's like"

    def look(src, lod="preview"):       # how long a copy's open edges are beside its source's, as glbpack.mjs tells
        r = subprocess.run([*glbpack.runtime(), str(src), str(d / "looked"), "700", "1400", "0", "0",
                            f"--check={lod}:{glbpack.path(src, lod)}"], capture_output=True, text=True, check=True)
        o = json.loads(r.stdout.strip().splitlines()[-1])["open"]
        return o[lod] / o["source"]
    (d / "looked").mkdir()

    # no face is squeezed closing the seams: where two primitives meet in vertices far closer together than most, as along
    # OpenMVS's tiny patches, joining those near each other one after another brought both ends of a face together, which
    # simplifying then dropped
    def strip(x0, n=24, m=900, gap=0.04):
        P = np.array([(x0 + i, j * gap, 0.2 * np.sin((x0 + i) / 3) * np.cos(j * gap)) for i in range(n + 1) for j in range(m + 1)], "f4")
        q = lambda i, j: i * (m + 1) + j  # noqa: E731
        return P, np.array([v for i in range(n) for j in range(m) for v in (q(i, j), q(i + 1, j), q(i, j + 1), q(i + 1, j), q(i + 1, j + 1), q(i, j + 1))], "u4")
    (d / "fine").mkdir()
    a, (Pb, Ib) = strip(0.0), strip(24.0)
    Pb[:901, 0] += 1e-4
    Pb[:901, 2] = a[0][-901:, 2]
    write_glb(d / "fine" / "mesh.glb", [a, (Pb, Ib)])
    rec = glbpack.pack(d / "fine" / "mesh.glb", lambda line: None, preview_faces=8000, middle_faces=0)
    assert rec["preview"]["faces"] <= 9000 and look(d / "fine" / "mesh.glb") <= 1.02, (rec, look(d / "fine" / "mesh.glb"))

    # one grid for all of a mesh whose own rounding is coarse: two primitives either side of 4096, beyond which positions
    # would be rounded to a quarter, short of it an eighth, meet at the same places; one that's fine enough isn't touched,
    # nor is one of a single primitive, whatever its rounding
    def far(x0, n=30):
        P, I = grid(n, 30, x0=x0)
        P = P.copy()
        P[:, 0] += 0.1
        return P, I
    (d / "far").mkdir()
    A, B = far(4070.0 - 30), far(4070.0)
    z_at = {float(y): z for x, y, z in A[0] if abs(x - 4070.1) < 0.01}
    for v in np.flatnonzero(np.abs(B[0][:, 0] - 4070.1) < 0.01):     # the same edge, as far as floats this far out tell
        B[0][v, 2] = z_at[float(B[0][v, 1])]
    write_glb(d / "far" / "mesh.glb", [A, B])
    rec = glbpack.pack(d / "far" / "mesh.glb", lambda line: None, preview_faces=700, middle_faces=0)
    assert rec["grid"] == 0.125 and rec["preview"], rec
    for lod in ("full", "preview"):
        out = subprocess.run(["node", "--input-type=module", "-e", (d / "edge.mjs").read_text().replace("process.argv[2]", "process.argv[1]").replace(
            "Math.abs(P[3 * v] - 30) < 1e-3) ys.add(Math.round(P[3 * v + 1] * 1000) / 1000)", "Math.abs(P[3 * v] - 4070.1) < 0.4) ys.add(P[3 * v] + '/' + Math.round(P[3 * v + 1]))")
            .replace("(a, b) => a - b", ""), str(glbpack.path(d / "far" / "mesh.glb", lod))], capture_output=True, text=True, check=True)
        e = json.loads(out.stdout)
        assert e[0] == e[1] and len(e[0]) >= 2 and {x.split("/")[0] for x in e[0]} == {"4070.125"}, (lod, sorted(set(e[0]) ^ set(e[1])), rec["grid"])
    old = as_before(d / "far" / "mesh.glb", how=3, grid=None)
    was = files(d / "far" / "mesh.glb")
    rec = glbpack.pack(d / "far" / "mesh.glb", lambda line: None, preview_faces=700, middle_faces=0)
    now = files(d / "far" / "mesh.glb")
    assert all(now[n][0] != was[n][0] for n in was) and rec["grid"] == 0.125, "made before it had one: all of them again"
    assert glbpack.record(two)["grid"] == 0 and glbpack.pack(d / "fine" / "mesh.glb", lambda line: None, preview_faces=8000, middle_faces=0)["grid"] == 0
    (d / "lone").mkdir()
    write_glb(d / "lone" / "mesh.glb", [B])      # (the one past 4096)
    assert glbpack.pack(d / "lone" / "mesh.glb", lambda line: None, preview_faces=700, middle_faces=0)["grid"] == 0

    # bad depths millions of units out (its cleanup hides them as stray pieces): left off the grid, which they made 2
    # units coarse, so that every copy failed its check (Green Wall Boulder, Dec 2026); the rest as exact as ever
    (d / "wild").mkdir()
    Pw, Iw = grid(10, 10)
    write_glb(d / "wild" / "mesh.glb", [rock, rock_b, ((Pw * 50000 + np.array([-1e6, 2e6, -5e6])).astype("<f4"), Iw)])
    rec = glbpack.pack(d / "wild" / "mesh.glb", lambda line: None, preview_faces=700, middle_faces=0)
    assert rec["full"]["faces"] == len(rock[1]) + len(rock_b[1]) + len(Iw) and rec["grid"] == 0, rec

    # a primitive near the middle, on the grid the others far out need: its corners are where that rounds them, further
    # than its own rounding would, which its check took for misplaced ("face 0 isn't where its source face 0 was": tiles
    # of 20843f1bf72a and 24334670a67c, Dec 2026); and a speck of faces far finer than the rest, each corner within the
    # seams' gap of all the others (8840fca8b681's, of photos placed shrunk: 600M pairs to close, too many to sort)
    (d / "middle").mkdir()
    speck = ((0.3 + 0.01 * np.random.default_rng(1).random((900, 3))).astype("<f4"), np.arange(900, dtype="<u4").reshape(-1, 3))
    parts = [A, B, grid(30, 30, x0=2000.0), grid(30, 30), speck]     # (the middle half way, so that none is far)
    write_glb(d / "middle" / "mesh.glb", parts)
    rec = glbpack.pack(d / "middle" / "mesh.glb", lambda line: None, preview_faces=700, middle_faces=0)
    assert rec["grid"] == 0.125 and rec["full"]["faces"] == sum(len(I) for _, I in parts) and rec["preview"], rec
    V, F = glbpack.decoded(glbpack.path(d / "middle" / "mesh.glb", "full"))
    corners = V[F]
    source = np.vstack([P[I] for P, I in parts])[np.frombuffer(glbpack.path(d / "middle" / "mesh.glb", "full", faces=True).read_bytes(), "<u4")]
    assert np.array_equal(np.sort(corners.reshape(-1, 9), axis=1), np.sort((np.floor(source / 0.125 + 0.5) * 0.125).reshape(-1, 9), axis=1)), \
        "every corner just where the grid rounds its source's"
    # ... and with its texture coordinates, as floats however they were packed (delight.py lays a copy's texture out by them)
    V2, F2, UV = glbpack.decoded(glbpack.path(d / "middle" / "mesh.glb", "full"), uvs=True)
    given = np.vstack([((P[:, :2] - P[:, :2].min(0)) / np.ptp(P[:, :2], 0).max())[I] for P, I in parts])      # write_glb()'s
    given = given[np.frombuffer(glbpack.path(d / "middle" / "mesh.glb", "full", faces=True).read_bytes(), "<u4")]
    assert np.array_equal(V2, V) and np.array_equal(F2, F) and UV.shape == (len(V), 2) and UV.dtype == np.float32
    assert all(np.abs(np.sort(UV[F][..., c], axis=1) - np.sort(given[..., c], axis=1)).max() < 1e-4 for c in range(2)), "each corner's, as its source's"

    # a mesh of one primitive has no other to part from: its copies are as they ever were, so made again only if they
    # were made the way those of several are
    (d / "one").mkdir()
    write_glb(one, [left])
    first = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=0)
    old = as_before(one)
    assert old["preview"] and old["primitives"] == 1 and glbpack.made_for(old, 700, 0) and not glbpack.made_for(old, 600, 0), old
    assert glbpack.made_for(as_before(one, how=3), 700, 0)
    assert glbpack.lacking(as_before(one, how=2), 700, 0) == {"preview"} and not glbpack.unsure(glbpack.record(one), 700, 0)
    # a middle copy wanted of it since: that alone is made, and the picture's version stays as it was
    old, was = as_before(one), files(one)
    assert glbpack.lacking(old, 700, 800) == {"middle"}
    rec = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=800)
    now = files(one)
    assert set(now) - set(was) == {"mesh.middle.glb", "mesh.middle.faces.bin"} and all(now[n] == was[n] for n in was), sorted(now)
    assert rec["pictured"] == old["made"] < rec["made"] and rec["preview"] == old["preview"] and rec["primitives"] == 1, rec
    # and again of another size: the picture's version is still the first's
    rec = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=900)
    assert rec["pictured"] == old["made"] and rec["middle_target"] == 900 and glbpack.made_for(rec, 700, 900), rec
    # a copy no longer wanted is dropped, and the rest left; a file that's gone is made again
    was = files(one)
    rec = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=0)
    now = files(one)
    assert "middle" not in rec and set(was) - set(now) == {"mesh.middle.glb", "mesh.middle.faces.bin"} and all(now[n] == was[n] for n in now), sorted(now)
    (d / "one" / glbpack.DIR / "mesh.full.faces.bin").unlink()
    rec = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=800)
    assert glbpack.path(one, "full", faces=True) and files(one)["mesh.preview.glb"] == was["mesh.preview.glb"] and rec["pictured"] == old["made"], rec
    # with the preview dropped, the picture shows every face: drawn again
    assert "pictured" not in glbpack.pack(one, lambda line: None, preview_faces=0, middle_faces=800)
    # nothing lacking: made afresh, as asked, the same as at first
    glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=0)
    rec = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=0)
    assert {k: rec[k] for k in ("full", "preview")} == {k: first[k] for k in ("full", "preview")} and "pictured" not in rec, rec
    assert files(one)["mesh.preview.glb"][1] == was["mesh.preview.glb"][1], "made again, the same bytes"
    print("only what changed is made again OK")

    # Node crashing partway is tried again, with what it left half made gone over; one that goes on crashing fails, and one
    # that fails by itself isn't tried again, nor one killed for its memory
    real, count = glbpack.runtime(), d / "count"
    crash = d / "crash.sh"
    crash.write_text(f"""#!/bin/sh
echo x >> {count}
n=$(wc -l < {count})
if [ $n -le $CRASHES ]; then echo half > "$2/full.glb"; case $HOW in exit) echo broken >&2; exit 3;; *) kill -$HOW $$;; esac; fi
exec {' '.join(real)} "$@"
""")
    crash.chmod(0o755)
    was_runtime, glbpack.runtime = glbpack.runtime, lambda: [str(crash)]
    for crashes, how, tries, fine in ((2, "SEGV", 3, True), (9, "SEGV", 3, False), (9, "exit", 1, False), (9, "KILL", 1, False)):
        count.write_text("")
        os.environ.update(CRASHES=str(crashes), HOW=how)
        shutil.rmtree(d / "one" / glbpack.DIR, ignore_errors=True)
        try:
            rec = glbpack.pack(one, lambda line: None, preview_faces=700, middle_faces=0)
            assert fine and rec["full"] == first["full"] and glbpack.path(one, "preview"), (how, rec)
        except RuntimeError as e:
            assert not fine and ("broken" if how == "exit" else "exit status -") in str(e), (how, e)
            assert glbpack.record(one) is None and not list((d / "one" / glbpack.DIR).glob(".*partial"))
        assert len(count.read_text().splitlines()) == tries, (how, count.read_text())
    glbpack.runtime = was_runtime
    print("crashes tried again OK")
    print("simplified across primitives OK")

    # --- a copy simplified for comparing two meshes: written where asked, with how far it moved the surface; a mesh
    # under twice as many faces is packed whole
    got = glbpack.simplified(src, d / "cmp" / "a.glb", 1000)
    assert 800 <= got["faces"] <= 1200 and got["source_faces"] == FACES and 0 < got["error"] < 0.01, got
    assert (d / "cmp" / "a.glb").is_file() and sorted(p.name for p in (d / "cmp").iterdir()) == ["a.glb"], "nothing else left"
    got = glbpack.simplified(src, d / "cmp" / "b.glb", FACES)
    assert got["faces"] == FACES and got["error"] == 0, got
    print("simplified OK")

    # --- the versions shown when the site doesn't show all textures: coloured per vertex, or untextured
    import retexture
    (d / "permitted").mkdir()
    retexture.write_coloured(src, d / "permitted" / "mesh.glb", lambda i, P: np.c_[P[:, :1] * 0 + 0.25, P[:, :1] * 0 + 0.5, P[:, :1] * 0 + 1.0])
    rec = glbpack.pack(d / "permitted" / "mesh.glb", lambda line: None)
    packed = glbpack.path(d / "permitted" / "mesh.glb", "full").read_bytes()
    j = json.loads(packed[20:20 + struct.unpack("<I", packed[12:16])[0]])
    colour = j["accessors"][j["meshes"][0]["primitives"][0]["attributes"]["COLOR_0"]]
    assert (colour["componentType"], colour["type"], colour["normalized"]) == (5123, "VEC4", True) and rec["full"]["faces"] == FACES, colour
    assert (d / "permitted" / glbpack.DIR / "mesh.json").exists() and not j.get("images"), "kept beside it, with no images"
    untextured = meshclean.strip_textures(src, d / "mesh.untextured.glb")
    assert glbpack.pack(untextured, lambda line: None)["full"]["faces"] == FACES and glbpack.path(untextured, "full")
    assert glbpack.path(src, "full"), "each version has its own"
    print("permitted and untextured versions OK")

    # --- what it won't pack, which leaves the mesh's own file to be sent
    write_glb(d / "draco.glb", [rock_b], extensions=["KHR_draco_mesh_compression"])
    try:
        glbpack.pack(d / "draco.glb", lambda line: None)
        raise AssertionError("a compressed GLB")
    except RuntimeError as e:
        assert "already compressed" in str(e), e
    assert glbpack.record(d / "draco.glb") is None and not list((d / glbpack.DIR).glob(".*partial"))
    print("refusals OK")
# --- holds marked on the mesh: the rock around them kept closer to the source than the rest
def faces_near(src, lod, centre, reach):
    """How many of a copy's faces come from source faces with a corner within reach of centre."""
    P, I = rough
    near = np.linalg.norm(P - centre, axis=1) <= reach
    origin = np.frombuffer(glbpack.path(src, lod, faces=True).read_bytes(), "<u4")
    return int(near[I[origin]].any(axis=1).sum())


def bumpy(nx, ny, x0=0.0):
    """A sheet as grid()'s, with fine bumps all over: the detail a simplified copy smooths away."""
    P, I = grid(nx, ny, x0)
    P[:, 2] += 0.08 * np.sin(P[:, 0] * 2.1) * np.cos(P[:, 1] * 1.7)
    return P, I


for parts in (1, 2):
    rough = bumpy(80, 60) if parts == 1 else join(bumpy(40, 60), bumpy(40, 60, x0=40.0))
    with tempfile.TemporaryDirectory() as td:
        d = pathlib.Path(td)
        src = d / "mesh.glb"
        P, I = rough
        write_glb(src, [rough] if parts == 1 else [bumpy(40, 60), bumpy(40, 60, x0=40.0)])
        hold = [20.0, 30.0, float(P[np.argmin(np.linalg.norm(P[:, :2] - [20, 30], axis=1)), 2])]
        rec = glbpack.pack(src, lambda line: None, preview_faces=600)
        assert rec.get("holds") is None and not rec.get("held"), "no holds marked: made as before"
        before = faces_near(src, "preview", hold, 4.0)
        (d / "scale.json").write_text(json.dumps({"metres_per_unit": 0.1}))
        (d / "betasets.json").write_text(json.dumps({"sets": [{"id": "a1", "holds": [{"id": "h1", "p": hold, "role": "hand", "r_m": 0.15}]}]}))
        want = glbpack.holds_of(src)
        assert want == {"holds": [[*[round(x, 6) for x in hold], 2.0]], "error": 0.02}, want
        rec2 = glbpack.record(src)
        assert rec2.get("holds_now") and not glbpack.made_for(rec2, 600), "holds marked since: its simplified copies are made again"
        assert glbpack.lacking(rec2, 600) == {"preview"}, glbpack.lacking(rec2, 600)
        full = glbpack.path(src, "full").read_bytes()
        rec = glbpack.pack(src, lambda line: None, preview_faces=600)
        assert rec["holds"] == glbpack.holds_token(want) and glbpack.made_for(glbpack.record(src), 600)
        assert glbpack.path(src, "full").read_bytes() == full, "the copy of every face is kept as it was"
        after = faces_near(src, "preview", hold, 4.0)
        assert rec["held"]["preview"] > 0 and after >= 2 * before, (parts, before, after, rec["held"])
        assert rec["preview"]["faces"] < 1.5 * 600, "holds' surroundings keep at most half as many again"
        (d / "betasets.json").write_text(json.dumps({"sets": []}))
        assert glbpack.holds_of(src) is None and glbpack.record(src).get("holds_now") is None and "holds_now" in glbpack.record(src), "taken away: made again"
print("holds kept closer OK")
print("ALL GLB PACKING TESTS PASSED")
