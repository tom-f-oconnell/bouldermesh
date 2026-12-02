"""Tests of texturing a mesh again (textureagain.py): reading its faces back from a GLB as TextureMesh writes one (split
along seams), the PLY made of them, the check that the new mesh's faces are the old one's, and putting it in place.
The tools themselves (COLMAP, OpenMVS) aren't run.

Run: python3 tests/test_textureagain.py
"""
import json, pathlib, struct, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import numpy as np
import textureagain


def glb(path, P, F):
    """A minimal GLB of positions P and triangles F, as one primitive."""
    P, F = np.asarray(P, "<f4"), np.asarray(F, "<u4")
    pb, fb = P.tobytes(), F.tobytes()
    j = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(pb) + len(fb)}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pb)}, {"buffer": 0, "byteOffset": len(pb), "byteLength": len(fb)}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3"},
                       {"bufferView": 1, "componentType": 5125, "count": F.size, "type": "SCALAR"}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}]}
    js = json.dumps(j).encode()
    js += b" " * (-len(js) % 4)
    body = pb + fb
    body += b"\0" * (-len(body) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(body)))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        f.write(struct.pack("<II", len(body), 0x004E4942) + body)


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    # two triangles sharing an edge, split along it as at a texture seam: 6 vertices, welded back to 4
    P = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
    glb(d / "old.glb", P, [[0, 1, 2], [3, 4, 5]])
    V, F = textureagain.faces_of(d / "old.glb")
    assert len(V) == 4 and F.shape == (2, 3) and len({tuple(V[i]) for i in F.ravel()}) == 4, (V, F)
    assert (V[F[0]] == np.array(P[:3], "f4")).all() and (V[F[1]] == np.array(P[3:], "f4")).all(), "each face's corners kept in order"

    # mended for TextureMesh: a strip of 2 x 10 squares, its copies of the vertices down x = 5 a hair apart, as in the
    # GLBs OpenMVS writes, is one surface again; a face's own corners are never joined, however close
    Q, T = [], []
    for side, xs in ((0, range(0, 6)), (1, range(5, 11))):
        base = len(Q)
        Q += [[x + (1e-5 if side and x == 5 else 0), y, 0] for x in xs for y in range(3)]
        T += [[base + 3 * i + j, base + 3 * (i + 1) + j, base + 3 * i + j + 1] for i in range(len(xs) - 1) for j in range(2)]
        T += [[base + 3 * (i + 1) + j, base + 3 * (i + 1) + j + 1, base + 3 * i + j + 1] for i in range(len(xs) - 1) for j in range(2)]
    tiny = len(Q)
    Q += [[0, 3, 0], [0.01, 3, 0], [0, 3.01, 0]]      # a face smaller than the stitching distance, on its own
    T += [[tiny, tiny + 1, tiny + 2]]
    glb(d / "cracked.glb", Q, T)
    V, F = textureagain.faces_of(d / "cracked.glb", mend=False)
    assert len(V) == 39, "unmended, the copies stay apart"
    V, F = textureagain.faces_of(d / "cracked.glb")
    assert len(V) == 36 and len(F) == len(T) and len(set(F[-1].tolist())) == 3, (len(V), F[-1])
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    _, n = np.unique(E, axis=0, return_counts=True)
    assert (n <= 2).all() and (n == 2).sum() == 48, ((n == 2).sum(), "a 10 x 2 grid of squares has 48 inner edges")
    assert np.allclose(V[F], np.array(Q, "f4")[np.array(T)], atol=1e-4), "faces in their order, where they were"
    # two faces meeting only at a corner (a bowtie, on which TextureMesh stops): each gets a copy of it
    glb(d / "bowtie.glb", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]], [[0, 1, 2], [0, 3, 4]])
    V, F = textureagain.faces_of(d / "bowtie.glb")
    assert len(V) == 6 and F[0, 0] != F[1, 0] and (V[F[0, 0]] == V[F[1, 0]]).all(), (V, F)
    # three faces brought together on one edge by stitching, which TextureMesh can't take either: left apart
    glb(d / "three.glb", [[0, 0, 0], [0, 1, 0], [1, 0, 0], [1e-5, 0, 0], [0, 1, 0], [-1, 0, 0], [0, 1e-5, 0], [1e-5, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [3, 4, 5], [6, 7, 8]])
    V, F = textureagain.faces_of(d / "three.glb")
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    assert np.unique(E, axis=0, return_counts=True)[1].max() <= 2, F

    V, F = textureagain.faces_of(d / "old.glb")
    textureagain.write_ply(d / "mesh.ply", V, F)
    head, body = (d / "mesh.ply").read_bytes().split(b"end_header\n", 1)
    assert b"element vertex 4" in head and b"element face 2" in head and len(body) == 4 * 12 + 2 * 13

    # the same faces in the same order, split differently (as a new atlas would): the same; reordered or moved: not
    glb(d / "new.glb", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], [[0, 1, 2], [1, 3, 2]])
    assert textureagain.same_faces(d / "old.glb", d / "new.glb") is None
    glb(d / "swapped.glb", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], [[1, 3, 2], [0, 1, 2]])
    assert "order or places" in textureagain.same_faces(d / "old.glb", d / "swapped.glb")
    glb(d / "fewer.glb", [[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]])
    assert textureagain.same_faces(d / "old.glb", d / "fewer.glb") == "1 faces, where the mesh had 2"

    # which old face each new one is: none needed in the same order; a shuffle found, by exact corners and by nearness;
    # doubled faces told apart; a face that isn't the mesh's, a corner turned, or a face too few: not the same
    assert textureagain.face_order(d / "old.glb", d / "new.glb") is None
    assert textureagain.face_order(d / "old.glb", d / "swapped.glb").tolist() == [1, 0]
    rng = np.random.default_rng(3)
    n = 3000
    base = rng.random((n, 3, 3)).astype("f4") * 10
    base[7] = base[11]          # a doubled face
    glb(d / "many.glb", base.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
    perm = rng.permutation(n)
    moved = base[perm].copy()
    moved[:40] += rng.uniform(-1e-4, 1e-4, (40, 3, 3)).astype("f4")      # a hair apart, as a stitched crack leaves them
    big = next(i for i in range(40, n) if perm[i] not in (7, 11) and np.linalg.norm(moved[i] - moved[i][[1, 2, 0]], axis=1).min() > 1)
    moved[big, 0] += 0.02       # a corner of a big face moved further, by a chain of stitched joins: past tol, but its own
    glb(d / "shuffled.glb", moved.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
    order = textureagain.face_order(d / "many.glb", d / "shuffled.glb")
    assert len(np.unique(order)) == n and np.abs(base[order] - moved).max() < 0.03 and order[big] == perm[big], "each new face is the old one it was"
    assert all(order[i] == perm[i] for i in range(n) if perm[i] not in (7, 11)) and {order[i] for i in range(n) if perm[i] in (7, 11)} == {7, 11}
    for bad, why in ((lambda c: c[5].__iadd__(0.5), "aren't the mesh's own"), (lambda c: c.__setitem__(5, c[5][[1, 2, 0]]), "aren't the mesh's own")):
        c = moved.copy()
        bad(c)
        glb(d / "bad.glb", c.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
        try:
            textureagain.face_order(d / "many.glb", d / "bad.glb")
            raise AssertionError("not the same faces")
        except textureagain.NotSame as e:
            assert why in str(e), e
    # the one face left, a sliver whose corner moved past a quarter of its shortest edge but a few tol: its own
    c = moved.copy()
    k = next(i for i in range(40, n) if perm[i] not in (7, 11))
    c[k] = [[0, 0, 0], [5, 0, 0], [5, 1e-4, 0]]
    sliver = base.copy()
    sliver[perm[k]] = c[k]
    c[k, 2, 1] += 0.004
    glb(d / "sliver-old.glb", sliver.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
    glb(d / "sliver.glb", c.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
    assert textureagain.face_order(d / "sliver-old.glb", d / "sliver.glb")[k] == perm[k]
    c[k, 2, 1] += 0.5
    glb(d / "sliver.glb", c.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
    try:
        textureagain.face_order(d / "sliver-old.glb", d / "sliver.glb")
        raise AssertionError("too far")
    except textureagain.NotSame as e:
        assert "the one left is" in str(e), e
    try:
        textureagain.face_order(d / "old.glb", d / "fewer.glb")
        raise AssertionError("fewer faces")
    except textureagain.NotSame as e:
        assert "1 faces, where the mesh had 2" in str(e), e

    # put in place: mesh.glb and the textures replaced, shrunk copies dropped, the old ones kept in texture-before/
    mesh = d / "mesh"
    (mesh / "smaller").mkdir(parents=True)
    (mesh / "mesh.glb").write_bytes((d / "old.glb").read_bytes())
    (mesh / "scene_dense_mesh_texture_0.png").write_bytes(b"old texture")
    (mesh / "smaller" / "scene_dense_mesh_texture_0-2048.jpg").write_bytes(b"old shrunk")
    work = d / "work"
    work.mkdir()
    (work / textureagain.GLB).write_bytes((d / "new.glb").read_bytes())
    (work / "scene_dense_mesh_texture_0.png").write_bytes(b"new texture")
    textureagain.install(mesh, work / textureagain.GLB, lambda s: None)
    assert (mesh / "mesh.glb").read_bytes() == (d / "new.glb").read_bytes()
    assert (mesh / "scene_dense_mesh_texture_0.png").read_bytes() == b"new texture"
    assert not (mesh / "smaller" / "scene_dense_mesh_texture_0-2048.jpg").exists(), "made again from the new texture"
    assert (mesh / "texture-before" / "mesh.glb").read_bytes() == (d / "old.glb").read_bytes()
    assert (mesh / "texture-before" / "scene_dense_mesh_texture_0.png").read_bytes() == b"old texture"

    # what it needs: a GLB, and its kept reconstruction
    try:
        textureagain.texture_again(d / "nothing", d, None, d / "w2", print)
        raise AssertionError("no mesh.glb")
    except RuntimeError as e:
        assert "GLB" in str(e)
    try:
        textureagain.texture_again(mesh, d, None, d / "w3", print)
        raise AssertionError("no reconstruction kept")
    except RuntimeError as e:
        assert "reconstruction wasn't kept" in str(e)
# how far it is, from the tools' own counts, as a fraction of the whole
seen = []
w = textureagain._watch("undistort", lambda step, f: seen.append((step, round(f, 3))))
w("I20261116 Undistorting image [5/10]")
w("unrelated line")
t = textureagain._watch("texture", lambda step, f: seen.append((step, round(f, 3))))
t("Initialized views 18 (100.00%, 463ms)")
t("08:51:37 [ScnTextr] Generating texture atlas and image completed: 312 patches")
assert seen == [("undistort", 0.175), ("texture", 0.658), ("texture", 0.944)], seen
print("ALL TEXTURE AGAIN TESTS PASSED")
