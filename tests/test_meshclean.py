#!/usr/bin/env python3
"""Hiding a mesh's stray pieces, on small GLBs built here, laid out as OpenMVS writes them. Offline."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import pathlib
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import meshclean  # noqa: E402

try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping (the app then shows meshes whole)")
    sys.exit(0)


def grid(nx: int, ny: int, x0: float = 0.0, spacing: float = 1.0, split_seam: bool = False):
    """A flat sheet of 2 * nx * ny triangles. With split_seam, its vertices are doubled down the middle, as along a texture seam."""
    P, I = [], []
    index = {}

    def vertex(i, j, side=0):
        key = (i, j, side if split_seam and i == nx // 2 else 0)
        if key not in index:
            index[key] = len(P)
            P.append((x0 + i * spacing, j * spacing, 0.0))
        return index[key]

    for i in range(nx):
        for j in range(ny):
            right = 1
            a, b = vertex(i, j, right), vertex(i + 1, j, 0)
            c, d = vertex(i, j + 1, right), vertex(i + 1, j + 1, 0)
            I += [(a, b, c), (b, d, c)]
    return np.array(P, "<f4"), np.array(I, "<u4")


def glb(path: pathlib.Path, parts: list[tuple], data_uri_for_second: bool = True, node: dict | None = None) -> None:
    """Writes primitives, the first in the BIN chunk and any others in a data URI, as OpenMVS does for split textures.
    node: the mesh's node's transform, if not none."""
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, **(node or {})}], "buffers": [], "bufferViews": [], "accessors": [],
         "images": [{"uri": f"tex_{k}.png"} for k in range(len(parts))], "textures": [{"source": k} for k in range(len(parts))],
         "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": k}}} for k in range(len(parts))],
         "meshes": [{"primitives": []}]}
    chunks = []
    for k, (P, I) in enumerate(parts):
        uv = P[:, :2].astype("<f4") / max(1.0, float(P.max()))
        blob = bytearray()
        views = []
        for data, target in ((P, 34962), (uv, 34962), (I, 34963)):
            views.append((len(blob), data.nbytes, target))
            blob += data.tobytes()
        b = k if data_uri_for_second else 0
        if data_uri_for_second and k:
            j["buffers"].append({"byteLength": len(blob), "uri": "data:application/octet-stream;base64," + base64.b64encode(bytes(blob)).decode()})
        else:
            j["buffers"].append({"byteLength": len(blob)})
            chunks.append(bytes(blob))
        base_view = len(j["bufferViews"])
        for off, n, target in views:
            j["bufferViews"].append({"buffer": b, "byteOffset": off, "byteLength": n, "target": target})
        base_acc = len(j["accessors"])
        j["accessors"] += [{"bufferView": base_view, "componentType": 5126, "count": len(P), "type": "VEC3", "min": [float(x) for x in P.min(0)], "max": [float(x) for x in P.max(0)]},
                           {"bufferView": base_view + 1, "componentType": 5126, "count": len(P), "type": "VEC2"},
                           {"bufferView": base_view + 2, "componentType": 5125, "count": I.size, "type": "SCALAR"}]
        j["meshes"][0]["primitives"].append({"attributes": {"POSITION": base_acc, "TEXCOORD_0": base_acc + 1}, "indices": base_acc + 2, "material": k})
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    bin_ = chunks[0] + b"\0" * (-len(chunks[0]) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(bin_)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text)
        f.write(struct.pack("<II", len(bin_), 0x004E4942) + bin_)


def shift(part, dx: float):
    P, I = part
    P = P.copy()
    P[:, 0] += dx
    return P, I


def join(*parts):
    Ps, Is, off = [], [], 0
    for P, I in parts:
        Ps.append(P)
        Is.append(I + off)
        off += len(P)
    return np.vstack(Ps), np.vstack(Is).astype("<u4")


# the rock: dense and with a texture seam down its middle, and in two textures
main_a = grid(40, 40, split_seam=True)                        # 3200 faces
main_b = grid(10, 40, x0=40.0)                                # 800 more, touching it: the same piece, in the second texture
big_second = grid(30, 20, x0=100.0)                           # 1200 faces, just as dense: real rock in two pieces, kept
tiny = grid(2, 2, x0=300.0)                                   # 8 faces, under 1%
sheet = grid(10, 10, x0=500.0, spacing=50.0)                  # 200 faces (5%), but 2500x sparser, with most of the surface
borderline = grid(5, 4, x0=1100.0, spacing=2.0)               # 40 faces: exactly 1% of 4000, and 4x sparser: stays
scene = [join(main_a, big_second, tiny), join(main_b, sheet, borderline)]

with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    glb(d / "mesh.glb", scene)
    before = hashlib.sha1((d / "mesh.glb").read_bytes()).hexdigest()

    # --- finding pieces, across seams and textures
    pieces, labels, counts = meshclean.analyse(d / "mesh.glb")
    assert [p["faces"] for p in pieces] == [4000, 1200, 200, 40, 8], [p["faces"] for p in pieces]
    assert counts == [{"mesh": 0, "primitive": 0, "faces": 3200 + 1200 + 8}, {"mesh": 0, "primitive": 1, "faces": 800 + 200 + 40}], counts
    assert len(labels) == 5448 and labels[0] == 0 and labels[3200] == 1 and labels[4400] == 4, labels[[0, 3200, 4400]]
    assert labels[4408] == 0 and labels[5208] == 2 and labels[5408] == 3, labels[[4408, 5208, 5408]]
    assert pieces[1]["density"] == 1.0 and pieces[2]["density"] < 0.001 and pieces[2]["area"] > 100 * pieces[0]["area"], pieces[2]
    assert abs(pieces[3]["density"] - 0.25) < 1e-6, pieces[3]
    assert pieces[2]["size"] == [500.0, 500.0, 0.0] and pieces[0]["center"][0] == 25.0, pieces[0]
    print("pieces OK")

    # --- the rule
    assert meshclean.automatic(pieces) == [2, 4], "a sparse sheet and a tiny piece go; real second piece and borderline one stay"
    single = [{"id": 0, "faces": 10, "density": 1.0}]
    assert meshclean.automatic(single) == []
    print("rule OK")

    # --- the step: nothing changes the mesh itself
    logged = []
    rec = meshclean.clean(d, logged.append)
    assert rec["removed"] == [2, 4] == rec["automatic"] and rec["label_bytes"] == 2, rec
    assert "hiding 2 of 5 pieces" in logged[0] and "unchanged" in logged[0], logged
    assert (d / meshclean.FACES_FILE).stat().st_size == 2 * 5448
    assert np.array_equal(np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2"), labels)
    s = meshclean.summary(rec)
    assert (s["pieces"], s["hidden"], s["hidden_faces"], s["faces"], s["edited"]) == (5, 2, 208, 5448, False), s
    assert meshclean.clean(d, logged.append) == rec and len(logged) == 1, "already done: not redone"

    # --- a mesh too big for the memory free here isn't read at all, and nothing is written
    assert meshclean.faces_in(d / "mesh.glb") == 5448
    with tempfile.TemporaryDirectory() as td2:
        d2 = pathlib.Path(td2)
        (d2 / "mesh.glb").write_bytes((d / "mesh.glb").read_bytes())
        free = meshclean.memory_free
        meshclean.memory_free = lambda: 1_000_000
        told = []
        meshclean.on_too_big = lambda path, why: told.append(path)
        try:
            meshclean.clean(d2, logged.append)
            raise AssertionError("cleaned a mesh too big for the memory free")
        except MemoryError as e:
            assert "faces would need" in str(e), e
        finally:
            meshclean.memory_free = free
            meshclean.on_too_big = None
        assert told == [], "refused only for want of what's free now: not told of"
        meshclean.on_too_big = lambda path, why: told.append(path)
        meshclean.READ_MOST = 100_000
        try:
            for quiet in (True, False):
                try:
                    with meshclean.quietly() if quiet else contextlib.nullcontext():
                        meshclean.check_room(d2 / "mesh.glb")
                    raise AssertionError("read a mesh over READ_MOST")
                except MemoryError as e:
                    assert "any one read may take" in str(e), e
                assert told == ([] if quiet else [d2 / "mesh.glb"]), "over READ_MOST, the server is told, unless the step has a copy to turn to"
        finally:
            meshclean.READ_MOST = None
            meshclean.on_too_big = None
        assert meshclean.load(d2) is None and not (d2 / meshclean.FACES_FILE).exists()
        assert meshclean.clean(d2, logged.append)["faces"] == 5448, "with the memory free, it's cleaned"

    # --- click-to-restore edits, kept across reloads, and undone by running the rule again
    rec = meshclean.set_removed(d, [4, 2, 3, 3])
    assert rec["removed"] == [2, 3, 4] and meshclean.load(d)["removed"] == [2, 3, 4] and meshclean.summary(rec)["edited"], rec["removed"]
    assert meshclean.set_removed(d, [])["removed"] == []
    for bad, why in (([99], "no such piece"), ([0, 1, 2, 3, 4], "at least one")):
        try:
            meshclean.set_removed(d, bad)
            raise AssertionError(bad)
        except ValueError as e:
            assert why in str(e), e
    assert meshclean.clean(d, logged.append) ["removed"] == [], "edits aren't overwritten by a later run"
    assert meshclean.write_cleaned(d) is None, "nothing hidden: the original is what to download"
    assert meshclean.clean(d, logged.append, force=True)["removed"] == [2, 4]

    # --- the cleaned download
    out = meshclean.write_cleaned(d)
    assert out.name == meshclean.CLEANED_FILE
    p2, l2, c2 = meshclean.analyse(out)
    assert [p["faces"] for p in p2] == [4000, 1200, 40], [p["faces"] for p in p2]
    assert c2 == [{"mesh": 0, "primitive": 0, "faces": 4400}, {"mesh": 0, "primitive": 1, "faces": 840}], c2
    j2, b2 = meshclean._read_glb(out)
    assert [i["uri"] for i in j2["images"]] == ["tex_0.png", "tex_1.png"] and len(j2["buffers"]) == 1, j2["images"]
    first = j2["meshes"][0]["primitives"][0]
    assert j2["accessors"][first["attributes"]["POSITION"]]["count"] < len(scene[0][0]), "unused vertices are dropped"
    pos = j2["accessors"][j2["meshes"][0]["primitives"][1]["attributes"]["POSITION"]]
    assert pos["max"][0] == 1110.0 and pos["min"][0] == 40.0, pos
    uv = meshclean._accessor(j2, b2, first["attributes"]["TEXCOORD_0"])
    P2 = meshclean._accessor(j2, b2, first["attributes"]["POSITION"])
    assert np.allclose(uv, P2[:, :2] / float(scene[0][0].max())), "each kept vertex keeps its texture coordinates"
    assert meshclean.write_cleaned(d) == out
    rec = meshclean.set_removed(d, [4])
    assert not out.exists(), "an edit invalidates it"
    assert [p["faces"] for p in meshclean.analyse(meshclean.write_cleaned(d))[0]] == [4000, 1200, 200, 40]
    # a whole texture's worth of pieces can go
    meshclean.set_removed(d, [1, 4])
    assert meshclean.analyse(meshclean.write_cleaned(d))[2][0]["faces"] == 3200
    print("cleaned download OK")

    # --- deleting it: gone, the mesh whole again, and not brought back by the next pass
    meshclean.delete(d)
    assert meshclean.load(d) == {"deleted": True, "created": meshclean.load(d)["created"]}
    assert not (d / meshclean.FACES_FILE).exists() and not (d / meshclean.CLEANED_FILE).exists()
    assert meshclean.summary(meshclean.load(d)) == {"deleted": True}
    assert meshclean.clean(d, logged.append).get("deleted"), "a deleted cleanup stays deleted"
    assert meshclean.write_cleaned(d) is None
    try:
        meshclean.set_removed(d, [1])
        raise AssertionError("nothing to edit")
    except ValueError:
        pass
    assert meshclean.clean(d, logged.append, force=True)["removed"] == [2, 4], "...until asked for"
    assert hashlib.sha1((d / "mesh.glb").read_bytes()).hexdigest() == before, "the mesh itself never changes"
    print("delete OK")

# --- edits by hand: cuts, areas hidden or shown, and undoing them
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    glb(d / "mesh.glb", [join(grid(40, 40, split_seam=True), grid(2, 2, x0=300.0))])   # 3200 faces in 40 columns, and 8 apart
    rec = meshclean.clean(d, lambda s: None)
    assert [p["faces"] for p in rec["pieces"]] == [3200, 8] and rec["removed"] == [1] and meshclean.undo_steps(d) == 0, rec
    n = rec["faces"]
    face = lambda i, j: [(i * 40 + j) * 2, (i * 40 + j) * 2 + 1]  # noqa: E731     the two faces of column i, row j
    labels = lambda: np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")  # noqa: E731

    def chosen(cells):
        out = np.zeros(n, bool)
        out[[f for i, j in cells for f in face(i, j)]] = True
        return out

    # a cut right across, down column 20: its faces go with the bigger side, which keeps the piece's id
    rec, made = meshclean.edit(d, "cut", chosen((20, j) for j in range(40)))
    assert made == 1 and [p["faces"] for p in rec["pieces"]] == [1680, 8, 1520] and rec["removed"] == [1], rec["pieces"]
    assert rec["pieces"][2]["center"][0] == 30.5 and rec["edits"] == 1 and meshclean.summary(rec)["edited"], rec["pieces"][2]
    assert (labels()[face(20, 5)] == 0).all() and (labels()[face(21, 5)] == 2).all() and meshclean.undo_steps(d) == 1
    assert rec["pieces"][2]["density"] == 1.0, "as dense as the mesh was"
    # one that stops short splits nothing, and changes nothing
    rec2, made = meshclean.edit(d, "cut", chosen((5, j) for j in range(30)))
    assert made == 0 and rec2 == rec and meshclean.undo_steps(d) == 1
    # across the left part only: the right one, already cut off, isn't joined back through the corners they share
    rec, made = meshclean.edit(d, "cut", chosen((i, 10) for i in range(21)))
    assert made == 1 and [p["faces"] for p in rec["pieces"]] == [1260, 8, 1520, 420], [p["faces"] for p in rec["pieces"]]
    # bits under MIN_CUT_PIECE faces stay with their piece
    rec2, made = meshclean.edit(d, "cut", chosen([(i, j) for i in (30, 31, 32) for j in (30, 31, 32) if (i, j) != (31, 31)]))
    assert made == 0 and meshclean.undo_steps(d) == 2, "a ring around 2 faces: they stay"
    # a hidden piece's parts stay hidden
    meshclean.set_removed(d, [1, 2])
    rec, made = meshclean.edit(d, "cut", chosen((25, j) for j in range(40)))
    assert made == 1 and rec["removed"] == [1, 2, 4] and [p["faces"] for p in rec["pieces"]] == [1260, 8, 1200, 420, 320], rec
    meshclean.set_removed(d, [1])
    # an area hidden: the part of a piece chosen becomes a piece of its own, a piece chosen whole is hidden as it is
    meshclean.set_removed(d, [])
    rec, made = meshclean.edit(d, "hide", chosen((i, j) for i in range(5) for j in range(40)) | (np.arange(n) >= 3200))
    assert made == 2 and rec["removed"] == [1, 5, 6] and [p["faces"] for p in rec["pieces"]] == [960, 8, 1200, 320, 320, 300, 100], rec
    assert set(labels()[face(0, 39)]) == {5} and set(labels()[face(0, 0)]) == {6} and set(labels()[face(5, 0)]) == {3}
    # and shown: hidden faces chosen become pieces that show, and those already showing are left as they are
    rec, made = meshclean.edit(d, "show", chosen((i, j) for i in range(2) for j in range(40)) | chosen([(39, 39)]))
    assert made == 2 and rec["removed"] == [1, 5, 6] and [p["faces"] for p in rec["pieces"]][5:] == [180, 60, 120, 40], rec["pieces"]
    rec, made = meshclean.edit(d, "show", np.arange(n) >= 3200)
    assert made == 0 and rec["removed"] == [5, 6], "a whole piece shown as it is"
    for bad, why in ((np.ones(n, bool), "at least one"), (np.ones(n - 1, bool), "don't match")):
        try:
            meshclean.edit(d, "hide", bad)
            raise AssertionError(why)
        except ValueError as e:
            assert why in str(e), e
    assert meshclean.undo_steps(d) == 9 and meshclean.summary(meshclean.load(d))["hidden_faces"] == 240
    out = meshclean.write_cleaned(d)
    assert sum(p["faces"] for p in meshclean.analyse(out)[0]) == n - 240, "the cleaned download leaves out what's hidden"
    print("edits OK")

    # --- undo: each change back in turn, to the cleanup as the rule made it
    states = []

    def keep():
        states.append((meshclean.load(d), labels().copy() if (d / meshclean.FACES_FILE).exists() else None))

    keep()
    meshclean.set_removed(d, [5])
    keep()
    meshclean.delete(d)
    keep()
    meshclean.clean(d, lambda s: None, force=True)
    assert meshclean.undo_steps(d) == 12
    for want, want_labels in reversed(states):
        got = meshclean.undo(d)
        assert got == want == meshclean.load(d), (got, want)
        if want.get("deleted"):
            assert not (d / meshclean.FACES_FILE).exists()
        else:
            assert np.array_equal(labels(), want_labels)
    while meshclean.undo_steps(d):
        rec = meshclean.undo(d)
    assert [p["faces"] for p in rec["pieces"]] == [3200, 8] and rec["removed"] == [1] and "edits" not in rec, rec
    assert len(labels()) == n and set(labels().tolist()) == {0, 1}
    try:
        meshclean.undo(d)
        raise AssertionError("nothing left to undo")
    except ValueError as e:
        assert "nothing to undo" in str(e)
    for k in range(meshclean.UNDO_KEEP + 5):
        meshclean.set_removed(d, [1] if k % 2 else [])
    assert meshclean.undo_steps(d) == meshclean.UNDO_KEEP and len(list((d / meshclean.UNDO_DIR).iterdir())) == 2 * meshclean.UNDO_KEEP
    print("undo OK")

    # --- kept in its history by a key, for the owner to put back: never pruned, and putting back can be undone
    meshclean.set_removed(d, [])
    then, then_labels = meshclean.load(d), labels().copy()
    assert meshclean.keep(d, "k1")
    meshclean.edit(d, "cut", (np.arange(n) % 7) == 0)
    meshclean.set_removed(d, [1])
    for k in range(meshclean.UNDO_KEEP + 2):
        meshclean.set_removed(d, [1] if k % 2 else [])
    now = meshclean.load(d)
    assert meshclean.restore(d, "k1") == then == meshclean.load(d) and np.array_equal(labels(), then_labels)
    assert meshclean.undo(d) == now, "putting back is undone as any change"
    meshclean.keep(d, "k2")
    meshclean.forget(d, "k2")
    assert not list((d / meshclean.HISTORY_DIR).glob("k2*"))
    print("history OK")
    assert meshclean._write_labels(d, np.arange(70000) % 70000, 70000) == 4, "past 65,536 pieces: 4 bytes each"

# --- a cut across the border of two textures, chosen on a copy whose corners there are a little apart (glbpack rounds
# each primitive's positions on its own): (20, 10) is a hair above the line for column 19's copy and below it for column
# 20's, so the faces either side of it there are left uncut, and they're joined through it once it's welded
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    glb(d / "mesh.glb", [grid(20, 40), grid(20, 40, x0=20.0)])
    assert [p["faces"] for p in meshclean.clean(d, lambda s: None)["pieces"]] == [3200], "one piece across both textures"
    face = lambda i, j, k: (i % 20 * 40 + j) * 2 + k + (1600 if i >= 20 else 0)  # noqa: E731    k: the first or second of the cell

    chosen = np.zeros(3200, bool)
    chosen[[face(i, 10, k) for i in range(40) for k in (0, 1) if (i, k) != (19, 1)]] = True   # all of row 10 but one,
    chosen[face(19, 9, 1)] = True                                                              # and one below it
    rec, made = meshclean.edit(d, "cut", chosen)
    assert made == 1, "the faces around the corner are cut too, so it doesn't join the two sides"
    labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
    assert {int(labels[face(i, j, k)]) for i in range(40) for j in range(9) for k in (0, 1)} == {1}, "below the line"
    assert {int(labels[face(i, j, k)]) for i in range(40) for j in range(12, 40) for k in (0, 1)} == {0}, "above it"
    print("cut across textures OK")

# --- a slanting cut, with the side of its line each face near it was on: the edge follows the line, without teeth,
# where without the sides the faces around it go with
# whichever side is biggest at their corners
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    glb(d / "mesh.glb", [grid(40, 40)])
    meshclean.clean(d, lambda s: None)
    ij = np.array([(i, j, k) for i in range(40) for j in range(40) for k in (0, 1)], float)
    off = lambda x, y: x - 10 - 0.5 * y  # noqa: E731     how far right of the line x = 10 + y / 2
    corners = np.stack([off(ij[:, 0] + dx, ij[:, 1] + dy) for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1))], 1)
    corners = np.where(ij[:, 2:] == 0, corners[:, [0, 1, 2]], corners[:, [1, 3, 2]])
    middle = corners.mean(1)
    crossed = (corners.min(1) < 0) & (corners.max(1) > 0)
    side = np.where(np.abs(middle) < 4, np.sign(middle), 0).astype(np.int8)
    wrong = {}
    for name, given in (("without", None), ("with", side)):
        rec, made = meshclean.edit(d, "cut", crossed, given)
        assert made == 1, name
        labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
        right = int(np.bincount(labels[middle > 3]).argmax())
        wrong[name] = int(((labels == right) != (middle > 0)).sum())
        meshclean.undo(d)
    assert wrong["with"] == 0 and wrong["without"] >= 20, wrong
    tooth = np.array([[0, 1, 2], [1, 3, 2], [0, 5, 1], [2, 6, 0]])
    assert meshclean._smooth(tooth, np.array([0, 1, 0, 0]), np.array([0]), 7)[0] == 0, "one edge's face in another part: stays"
    assert meshclean._smooth(tooth, np.array([0, 1, 1, 1]), np.array([0]), 7)[0] == 1, "a face with two of its edges' faces in another part goes with them"
    print("slanting cut OK")

# --- what it can't work on
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    assert meshclean.clean(d) is None and meshclean.load(d) is None and meshclean.summary(None) is None, "no GLB, as with an untextured PLY"
    (d / "mesh.glb").write_bytes(b"ply\nnot a glb at all")
    try:
        meshclean.clean(d)
        raise AssertionError("not a GLB")
    except ValueError as e:
        assert "not a GLB" in str(e), e
    assert meshclean.load(d) is None, "a failure leaves nothing behind"
    glb(d / "mesh.glb", [grid(3, 3)])
    assert meshclean.clean(d, lambda s: None)["removed"] == [], "one piece: nothing to hide"
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    glb(d / "my boulder.glb", [join(grid(20, 20), grid(1, 1, x0=100.0))])   # an upload, under its own name
    assert meshclean.mesh_file(d).name == "my boulder.glb"
    assert meshclean.clean(d, lambda s: None)["removed"] == [1]
    assert meshclean.write_cleaned(d).name == meshclean.CLEANED_FILE
    assert meshclean.mesh_file(d).name == "my boulder.glb", "its own cleaned copy doesn't confuse it"
    glb(d / "another.glb", [grid(2, 2)])
    assert meshclean.mesh_file(d) is None, "which one? don't guess"
print("edge cases OK")

# --- mending: small pieces hidden by the rule that the mesh as it is now has in its surface are shown again
def holed(lift_a: float):
    """A sheet with two of its faces apart, each on corners of its own: a lifted lift_a (joined once 0, as texturing
    again can leave one), b a hair off (1e-4 of an edge); and a face floating far off, a real stray piece."""
    P, I = grid(40, 40)
    own = []
    for f, dz in ((410, lift_a), (1210, 1e-4)):
        corners = P[I[f]].copy()
        corners[:, 2] += dz
        own.append((corners, np.arange(3, dtype="<u4")[None]))
    keep = np.setdiff1d(np.arange(len(I)), [410, 1210])
    far = (np.array([[200, 0, 0], [201, 0, 0], [200, 1, 0]], "<f4"), np.arange(3, dtype="<u4")[None])
    return join((P, I[keep]), *own, far)
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    glb(d / "mesh.glb", [holed(0.3)])
    rec = meshclean.clean(d, lambda s: None)
    assert len(rec["pieces"]) == 4 and rec["removed"] == [1, 2, 3], rec["removed"]
    assert meshclean.mend_due(d)
    assert meshclean.mend(d, lambda s: None) == 1, "the hair-off face only: a is still lifted"
    rec = meshclean.load(d)
    assert len(rec["pieces"]) == 3 and rec["pieces"][0]["faces"] == 3199 and len(rec["removed"]) == 2, rec
    assert not meshclean.mend_due(d) and meshclean.mend(d) == 0, "looked at once for this GLB"
    glb(d / "mesh.glb", [holed(0.0)])       # textured again: a's corners where the sheet's are
    assert meshclean.mend_due(d)
    assert meshclean.mend(d, lambda s: None) == 1
    rec = meshclean.load(d)
    labels = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
    assert len(rec["pieces"]) == 2 and rec["pieces"][0]["faces"] == 3200 and rec["removed"] == [1], rec
    assert (labels[:-1] == 0).all() and labels[-1] == 1, "the far face stays hidden, as piece 1 now"
    assert meshclean.undo_steps(d) == 2, "each mend can be undone"
print("mend OK")

# --- strokes drawn on a simplified copy: the mesh's own faces chosen on the server (strokepick.py), as the viewer would
import strokepick  # noqa: E402

VW = VH = 400


def view_matrix(eye=(20.0, 20.0, 50.0), fov=60.0, near=0.1, far=1000.0):
    """A camera at eye looking down -z, as three.js's projection times its view, column-major (as Matrix4.elements)."""
    f = 1 / np.tan(np.radians(fov) / 2)
    proj = np.array([[f, 0, 0, 0], [0, f, 0, 0], [0, 0, -(far + near) / (far - near), -2 * far * near / (far - near)], [0, 0, -1, 0]])
    view = np.eye(4)
    view[:3, 3] = -np.asarray(eye)
    return list((proj @ view).T.ravel())


def to_px(x, y, eye=(20.0, 20.0, 50.0), z=0.0, fov=60.0):
    f, w = 1 / np.tan(np.radians(fov) / 2), eye[2] - z
    return [(f * (x - eye[0]) / w + 1) / 2 * VW, (1 - f * (y - eye[1]) / w) / 2 * VH]


def stroke(points, depth=None, **kw):
    s = {"points": [to_px(x, y, **kw) for x, y in points], "width": VW, "height": VH, "near": 0.1, "matrix": view_matrix()}
    if depth is not None:
        x0, y0, a = depth
        s["depth"] = {"x": x0, "y": y0, "w": a.shape[1], "h": a.shape[0],
                      "data": base64.b64encode(__import__("gzip").compress(a.astype("<f4").tobytes())).decode()}
    return s


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    front, back = grid(40, 40), grid(40, 40)
    back[0][:, 2] = -10.0       # a sheet behind, 10 further from the camera
    glb(d / "mesh.glb", [front, back])
    rec = meshclean.clean(d, lambda s: None)
    meshclean.set_removed(d, [])
    n = rec["faces"]
    cx = np.r_[front[0][front[1]].mean(axis=1)[:, 0], back[0][back[1]].mean(axis=1)[:, 0]]
    box = [(10, -1), (20, -1), (20, 41), (10, 41)]      # around columns 10 to 19
    # hidden with what's behind: every face whose middle is inside, front and back (smaller, further away)
    s = stroke(box)
    s["behind"] = True
    rec, made = meshclean.edit(d, "hide", None, stroke=s)
    lab = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
    hid = np.isin(lab, rec["removed"])
    assert s["chosen"] == 800 + int(hid[3200:].sum()) and hid[:3200].sum() == 800, s["chosen"]
    assert (hid[:3200] == ((cx[:3200] > 10) & (cx[:3200] < 20))).all()
    bx = cx[3200:][hid[3200:]]
    assert hid[3200:].sum() > 800 and bx.min() > 8 and bx.max() < 22, "further away, more of the back sheet is inside"
    meshclean.undo(d)
    # the nearest surface only: the copy's depth says where the front sheet is, where its own middles are too sparse
    w_front = 50.0
    s = stroke(box, depth=(0, 0, np.full((VH, VW), w_front)))
    rec, made = meshclean.edit(d, "hide", None, stroke=s)
    lab = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
    hid = np.isin(lab, rec["removed"])
    assert s["chosen"] == 800 and hid[:3200].sum() == 800 and not hid[3200:].any(), s["chosen"]
    # and shown again: hidden faces inside, at any depth
    s = stroke([(14, -1), (16, -1), (16, 41), (14, 41)])
    rec, made = meshclean.edit(d, "show", None, stroke=s)
    assert s["chosen"] == 160, s["chosen"]
    # a cut down the middle of column 20, through both sheets: each split along the line
    meshclean.undo(d)
    meshclean.undo(d)
    s = stroke([(20.5, -2), (20.5, 42)])
    rec, made = meshclean.edit(d, "cut", None, stroke=s)
    lab = np.frombuffer((d / meshclean.FACES_FILE).read_bytes(), "<u2")
    assert made == 2 and len(rec["pieces"]) == 4, rec["pieces"]
    front_l = set(lab[:3200][cx[:3200] < 20].tolist())
    front_r = set(lab[:3200][cx[:3200] > 21].tolist())
    assert len(front_l) == 1 and len(front_r) == 1 and front_l != front_r, (front_l, front_r)
    for bad, why in (([(0, -5), (1, -5)], "didn't cross"), ([(-20, -20), (-10, -20), (-10, -10)], "No shown faces")):
        try:
            meshclean.edit(d, "cut" if len(bad) == 2 else "hide", None, stroke={**stroke(bad), "behind": True})
            raise AssertionError(why)
        except ValueError as e:
            assert why in str(e), e
    try:
        strokepick.parse({**stroke(box), "matrix": [1] * 15})
        raise AssertionError("matrix")
    except ValueError as e:
        assert "matrix" in str(e)

with tempfile.TemporaryDirectory() as td:     # a node's transform is the mesh's place in the scene, as the viewer has it
    d = pathlib.Path(td)
    glb(d / "mesh.glb", [grid(40, 40)], node={"translation": [100.0, 0.0, 0.0]})
    meshclean.clean(d, lambda s: None)
    s = stroke([(110, -1), (120, -1), (120, 41), (110, 41)], eye=(120.0, 20.0, 50.0))
    s["matrix"] = view_matrix(eye=(120.0, 20.0, 50.0))
    s["behind"] = True
    meshclean.edit(d, "hide", None, stroke=s)
    assert s["chosen"] == 800, s["chosen"]
    m = strokepick.node_matrices({"nodes": [{"children": [1], "scale": [2, 2, 2]}, {"mesh": 0, "rotation": [0, 0, 0.7071068, 0.7071068]}],
                                  "scenes": [{"nodes": [0]}]})[0]
    assert np.allclose(m @ [1, 0, 0, 1], [0, 2, 0, 1], atol=1e-6), m

# the line's faces and sides as the viewer's own code finds them (index.html's crossed() and sideOf(), run in node)
import shutil as _sh  # noqa: E402
import subprocess  # noqa: E402

if _sh.which("node"):
    html = (ROOT / "frontend" / "index.html").read_text()
    start, end = html.index("const CELL = 32;"), html.index("// How far the nearest shown surface is")
    rng = np.random.default_rng(1)
    for trial in range(6):
        k = 400
        tri = rng.uniform(0, VW, (k, 2))[:, None, :] + rng.normal(0, [3, 6, 30, 3, 80, 6][trial], (k, 3, 2))
        pts = np.cumsum(rng.normal(0, 25, (12, 2)), axis=0) + [VW / 2, VH / 2]
        pts = np.round(pts, 1)
        js = (html[start:end].replace("renderer.domElement.clientWidth", str(VW)).replace("renderer.domElement.clientHeight", str(VH))
              + f"\nconst T = {json.dumps(tri.reshape(k, 6).tolist())}, L = strokeGrid({json.dumps(pts.tolist())});"
              "\nconsole.log(JSON.stringify(T.map(t => [crossed(L, ...t) ? 1 : 0, sideOf(L, ...t)])));")
        theirs = np.array(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout))
        line = strokepick._Line(pts, VW, VH)
        cols = [tri[:, c // 2, c % 2] for c in range(6)]
        ours_c, ours_s = line.crossed(*cols), line.side(*cols)
        assert (ours_c == theirs[:, 0]).all(), (trial, np.flatnonzero(ours_c != theirs[:, 0]))
        assert (ours_s == theirs[:, 1]).all(), (trial, np.flatnonzero(ours_s != theirs[:, 1]), ours_s[ours_s != theirs[:, 1]], theirs[ours_s != theirs[:, 1], 1])
        assert theirs[:, 0].sum() and (theirs[:, 1] != 0).sum(), "some crossed, some sided"
    print("strokes match the viewer's")
print("strokes OK")

# --- connected components match a known implementation, on awkward shapes
try:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
except ImportError:
    coo_matrix = None
rng = np.random.default_rng(0)
for nv, nf in ((50, 12), (2000, 800), (5000, 6000), (40000, 30000)):
    F = rng.integers(0, nv, (nf, 3))
    roots = meshclean._components(F, nv)
    assert (roots[F[:, 0]] == roots[F[:, 1]]).all() and (roots[F[:, 1]] == roots[F[:, 2]]).all()
    if coo_matrix is not None:
        g = coo_matrix((np.ones(nf * 2), (np.r_[F[:, 0], F[:, 1]], np.r_[F[:, 1], F[:, 2]])), shape=(nv, nv))
        n, theirs = connected_components(g, directed=False)
        assert len(np.unique(roots)) == n, (len(np.unique(roots)), n)
        pairs = np.unique(np.c_[roots, theirs], axis=0)
        assert len(pairs) == n, "the same grouping"
chain = np.c_[np.arange(0, 3000), np.arange(1, 3001), np.arange(1, 3001)]     # a long thin strip, the slowest shape to resolve
assert len(np.unique(meshclean._components(chain, 3001))) == 1
print("components OK")
# room(): a ceiling on any one read, and big reads let through claimed for a while, so two don't share the same free memory
GB = 2**30
free, now = meshclean.memory_free, [1000.0]
mono = meshclean.time.monotonic
meshclean.memory_free = lambda: 3 * GB
meshclean.time.monotonic = lambda: now[0]
try:
    meshclean.READ_MOST = 1 * GB
    assert "over the 1.0 GB" in meshclean.room(int(1.5 * GB), 4_000_000), "over the ceiling, with 3 GB free"
    assert meshclean.room(int(0.5 * GB), 1_000_000, claim=False) is None and not meshclean._claims, "a question claims nothing"
    assert meshclean.room(int(0.9 * GB), 2_000_000) is None and len(meshclean._claims) == 1
    assert meshclean.room(int(0.9 * GB), 2_000_000) is None, "3 GB less 0.9 still fits another"
    why = meshclean.room(1 * GB, 2_000_000)     # 0.8 of (3 GB less the 1.8 claimed) is under 1 GB
    assert why and "claimed by reads just begun" in why, why
    assert meshclean.room(10 * 2**20, 1000) is None and len(meshclean._claims) == 2, "small reads go, unclaimed"
    now[0] += meshclean.CLAIM_FOR + 1
    assert meshclean.room(int(0.9 * GB), 2_000_000) is None, "claims lapse"
    meshclean.READ_MOST = None
    assert meshclean.room(int(1.5 * GB), 4_000_000) is None, "no ceiling on a machine"
finally:
    meshclean.memory_free, meshclean.time.monotonic, meshclean.READ_MOST = free, mono, None
    meshclean._claims.clear()
print("room OK")
print("ALL MESH CLEANUP TESTS PASSED")
