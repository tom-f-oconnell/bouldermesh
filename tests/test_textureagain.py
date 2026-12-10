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
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3",
                        "min": P.min(axis=0).tolist(), "max": P.max(axis=0).tolist()},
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

    # shape_match() of a GLB too big for both meshes to be read here (meshclean.room()): without a cleanup, as many
    # faces in the same box will do, as nothing is to be carried; with one, refused
    import meshclean
    sm = d / "sm"
    sm.mkdir()
    (sm / "mesh.glb").write_bytes((d / "many.glb").read_bytes())
    right = textureagain.shape_match(sm, d / "shuffled.glb")
    assert right.order is not None, "it fits: matched"
    meshclean.READ_MOST = 1000
    try:
        got = textureagain.shape_match(sm, d / "shuffled.glb")
        assert got.order is None and not got.near
        for other, why in (("old.glb", "2 faces"), ("bad.glb", "bounds")):
            if other == "bad.glb":
                c = moved.copy()
                c[5] += 5.0
                glb(d / "bad.glb", c.reshape(-1, 3), np.arange(3 * n).reshape(n, 3))
            try:
                textureagain.shape_match(sm, d / other)
                raise AssertionError(other)
            except textureagain.NotSame as e:
                assert why in str(e), e
        (sm / meshclean.JSON_FILE).write_text(json.dumps({"hidden": []}))
        try:
            textureagain.shape_match(sm, d / "shuffled.glb")
            raise AssertionError("too big here, with a cleanup")
        except textureagain.NotSame as e:
            assert "too big to match" in str(e), e
        # with a match a machine made of the same mesh (sent_match()): taken where it fits
        textureagain.save_match(d / "m.npz", right)
        got = textureagain.shape_match(sm, d / "shuffled.glb", d / "m.npz")
        assert got.order is not None and (got.order == right.order).all() and got.near == right.near, "the machine's match"
        try:
            textureagain.shape_match(sm, d / "shuffled.glb", d / "none.npz")
            raise AssertionError("none came")
        except textureagain.NotSame as e:
            assert "no match came" in str(e), e
        textureagain.save_match(d / "short.npz", textureagain.Match(np.asarray(right.order)[:-1]))
        textureagain.save_match(d / "far.npz", textureagain.Match(np.asarray(right.order) + 10 ** 6))
        for bad in ("short.npz", "far.npz"):
            try:
                textureagain.shape_match(sm, d / "shuffled.glb", d / bad)
                raise AssertionError(bad)
            except textureagain.NotSame as e:
                assert "doesn't fit" in str(e), (bad, e)
        try:
            textureagain.shape_match(sm, d / "bad.glb", d / "m.npz")
            raise AssertionError("moved")
        except textureagain.NotSame as e:
            assert "bounds" in str(e), e
        assert textureagain._primitive_faces(d / "shuffled.glb") == meshclean._geometry(*meshclean._read_glb(d / "shuffled.glb", check=False))[2]
    finally:
        meshclean.READ_MOST = None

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

    # more faces moved than face_order() allows (as on two meshes of 3.7M and 5.6M faces, Dec 1), the shape the same:
    # each matched to its nearest old one; a corner moved off the surface: the shape changed
    import meshclean
    k = 20
    grid = [[x, y, 0] for y in range(k + 1) for x in range(k + 1)]
    v = lambda x, y: y * (k + 1) + x  # noqa: E731
    F = [f for y in range(k) for x in range(k) for f in ([v(x, y), v(x + 1, y), v(x, y + 1)], [v(x + 1, y), v(x + 1, y + 1), v(x, y + 1)])]
    n0 = len(grid)
    P = np.array(grid + [[30, 30, 5], [31, 30, 5], [30, 31, 5], [31, 31, 5]], "f4")    # and a speck apart from it
    F = np.array(F + [[n0, n0 + 1, n0 + 2], [n0 + 1, n0 + 3, n0 + 2]])
    speck = np.arange(len(F)) >= len(F) - 2
    glb(d / "sheet.glb", P, F)
    permf = rng.permutation(len(F))
    moved_p = P.copy()
    low = P[:, 1] <= 3      # a fifth of its faces moved, by stitching say
    moved_p[low] += rng.uniform(-0.005, 0.005, (int(low.sum()), 3)).astype("f4")
    glb(d / "sheet-moved.glb", moved_p, F[permf])
    most, textureagain.MOVED_MOST = textureagain.MOVED_MOST, 5
    m = textureagain.match(d / "sheet.glb", d / "sheet-moved.glb")
    assert m.near > 5 and (m.order == permf).all() and 0 < m.moved < textureagain.SHAPE_MOST, m[1:]
    turned = F[permf].copy()
    turned[3] = turned[3][[1, 2, 0]]
    glb(d / "sheet-turned.glb", moved_p, turned)
    assert (textureagain.match(d / "sheet.glb", d / "sheet-turned.glb").order == permf).all(), "a face's corners turned: the same face"
    off = moved_p.copy()
    off[v(5, 5), 2] += 0.5
    glb(d / "sheet-off.glb", off, F[permf])
    try:
        textureagain.match(d / "sheet.glb", d / "sheet-off.glb")
        raise AssertionError("the shape changed")
    except textureagain.NotSame as e:
        assert "the shape changed" in str(e), e
    textureagain.MOVED_MOST = most

    # put in place so: a cleanup as cleanup found it worked out again; one edited by hand carried to the nearest faces,
    # the mesh as it was kept to put back, or keep
    textureagain.MOVED_MOST = 5
    m = textureagain.match(d / "sheet.glb", d / "sheet-moved.glb")
    textureagain.MOVED_MOST = most
    for hand in (False, True, "keep"):
        mesh = d / f"carry-{hand}"
        mesh.mkdir()
        (mesh / "mesh.glb").write_bytes((d / "sheet.glb").read_bytes())
        (mesh / "scene_dense_mesh_texture_0.png").write_bytes(b"old texture")
        meshclean.clean(mesh, lambda s: None)
        assert meshclean.load(mesh)["removed"], "the speck hidden"
        if hand:
            meshclean.set_removed(mesh, [])
        was = (mesh / meshclean.JSON_FILE).read_bytes(), (mesh / meshclean.FACES_FILE).read_bytes()
        work = d / f"carry-work-{hand}"
        work.mkdir()
        (work / textureagain.GLB).write_bytes((d / "sheet-moved.glb").read_bytes())
        (work / "scene_dense_mesh_texture_0.png").write_bytes(b"new texture")
        said = []
        assert textureagain.install(mesh, work / textureagain.GLB, said.append, m) == bool(hand)
        rec = meshclean.load(mesh)
        labels = meshclean._read_labels(mesh, rec)
        hidden = np.isin(labels, rec["removed"])
        assert (mesh / "mesh.glb").read_bytes() == (d / "sheet-moved.glb").read_bytes() and len(labels) == len(F)
        assert len(np.unique(labels[~speck[permf]])) == 1 and set(labels[speck[permf]]) != set(labels[~speck[permf]]), "pieces where they were"
        if not hand:
            assert (hidden == speck[permf]).all() and not textureagain.carried(mesh) and "worked out again" in said[-1], said
            continue
        assert not hidden.any() and meshclean.summary(rec)["edited"] and "carried" in said[-1], said
        assert textureagain.carried(mesh)["near"] == m.near
        if hand == "keep":
            textureagain.keep_carried(mesh)
            assert not textureagain.carried(mesh) and (mesh / "mesh.glb").read_bytes() == (d / "sheet-moved.glb").read_bytes()
            continue
        textureagain.put_back(mesh, said.append)
        assert (mesh / "mesh.glb").read_bytes() == (d / "sheet.glb").read_bytes() and not textureagain.carried(mesh)
        assert ((mesh / meshclean.JSON_FILE).read_bytes(), (mesh / meshclean.FACES_FILE).read_bytes()) == was
        assert (mesh / "scene_dense_mesh_texture_0.png").read_bytes() == b"old texture"
        try:
            textureagain.put_back(mesh, said.append)
            raise AssertionError("nothing to put back")
        except ValueError:
            pass

    # what it needs: a GLB, and its kept reconstruction
    try:
        textureagain.texture_again(d / "nothing", d, None, d / "w2", print)
        raise AssertionError("no mesh.glb")
    except RuntimeError as e:
        assert "no mesh file" in str(e)
    try:
        textureagain.texture_again(mesh, d, None, d / "w3", print)
        raise AssertionError("no reconstruction kept")
    except RuntimeError as e:
        assert "reconstruction wasn't kept" in str(e)
# photos just over the largest texture's side are undistorted to fit it; far larger ones only once texturing failed so
import diagnostics, pipeline
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)

    def lenses(*sizes):
        (d / "cameras.bin").write_bytes(struct.pack("<Q", len(sizes)) + b"".join(
            struct.pack("<iiQQ4d", i + 1, 2, w, h, 3000.0, w / 2, h / 2, 0.0) for i, (w, h) in enumerate(sizes)))
        return d
    held = ["--max_image_size", str(pipeline.FIT_SIDE)]
    assert pipeline.FIT_SIDE < pipeline.MAX_TEXTURE
    assert pipeline.undistort_fit(lenses((3072, 4080), (1920, 1080))) == held, "a Pixel's: 4108 px once undistorted"
    assert pipeline.undistort_fit(lenses((1920, 1080), (3024, 3600))) == [], "none near the limit"
    assert pipeline.undistort_fit(lenses((5712, 4284))) == [] and pipeline.undistort_fit(lenses((5712, 4284)), True) == held
    assert pipeline.undistort_fit(d / "nothing", True) == []

    # texturing that ends on a patch no texture fits is done again with the photos held; any other failure isn't
    calls, said = [], []

    def fake_prepare(mesh_dir, photos, masks, work, log, use_gpu=False, progress=None, fit=False):
        work.mkdir(parents=True, exist_ok=True)
        (work / "kept" / "model").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d / "cameras.bin", work / "kept" / "model" / "cameras.bin")
        calls.append(fit)
        return textureagain.Prepared("scene.mvs", "mesh.ply", ["--x"], [], None, fit)

    def fake_run(why):
        def run(cmd, cwd, log, watch=None):
            if why and not calls[-1]:
                log(f"19:14:29 [ScnTextr] error: {why}")
                raise diagnostics.ToolFailed(cmd[0], 1, None, 0)
            (cwd / textureagain.GLB).write_bytes(b"glb")
        return run
    import shutil
    kept = {n: getattr(o, n) for o, n in ((textureagain, "prepare"), (textureagain, "shape_match"), (pipeline, "_run"),
                                           (pipeline, "_mvs"), (pipeline, "plain_glb"))}
    try:
        textureagain.prepare, textureagain.shape_match = fake_prepare, lambda mesh_dir, new: textureagain.Match()
        pipeline._mvs, pipeline.plain_glb = lambda name: name, lambda glb: None
        lenses((5712, 4284))
        pipeline._run = fake_run("the maximum texture size chosen cannot fit a patch: a patch of size 5500 x 4187 does not fit the texture")
        new = textureagain.texture_again(d / "m", d, None, d / "wf", said.append)
        assert calls == [False, True] and new == d / "wf" / textureagain.GLB, calls
        assert json.loads((d / "wf" / textureagain.TEXTURE_FILE).read_text())["fit"] == pipeline.FIT_SIDE
        assert any("held to" in line for line in said), said
        calls.clear()
        pipeline._run = fake_run("out of memory")
        try:
            textureagain.texture_again(d / "m", d, None, d / "wo", said.append)
            raise AssertionError("another failure")
        except diagnostics.ToolFailed:
            assert calls == [False]
        calls.clear()
        pipeline._run = fake_run(None)
        textureagain.texture_again(d / "m", d, None, d / "wk", said.append)
        assert calls == [False] and "fit" not in json.loads((d / "wk" / textureagain.TEXTURE_FILE).read_text())
    finally:
        textureagain.prepare, textureagain.shape_match = kept["prepare"], kept["shape_match"]
        pipeline._run, pipeline._mvs, pipeline.plain_glb = kept["_run"], kept["_mvs"], kept["plain_glb"]
print("photos held to fit a texture OK")
# how far it is, from the tools' own counts, as a fraction of the whole
seen = []
w = textureagain._watch("undistort", lambda step, f: seen.append((step, round(f, 3))))
w("I20261116 Undistorting image [5/10]")
w("unrelated line")
t = textureagain._watch("texture", lambda step, f: seen.append((step, round(f, 3))))
t("Initialized views 18 (100.00%, 463ms)")
t("08:51:37 [ScnTextr] Generating texture atlas and image completed: 312 patches")
t("Leveled patch borders 500 (50.00%, 1h, ETA 1h)...")    # the image's patched TextureMesh's stages, at verbosity 3
t("Packed patches 500 (50.00%, 1h, ETA 1h)...")             # placements quicken as fewer patches are left: weighed
assert seen == [("undistort", 0.175), ("texture", 0.476), ("texture", 0.954), ("texture", 0.741), ("texture", 0.895)], seen
print("ALL TEXTURE AGAIN TESTS PASSED")


# ---- same_way(): a tier's re-texture that would make the texture as it was made, stopped before TextureMesh
def _same_way_case():
    import json as _json
    import tempfile as _tempfile
    import pathlib as _pathlib
    import barmask as _barmask
    d = _pathlib.Path(_tempfile.mkdtemp())
    (d / "images").mkdir()
    was = {"version": 3, "masked": True, "text": True, "sky": True, "max_size": 4096, "every": 2, "sharp": [378, 378], "limbs": 1}
    now = {**was, "bars": _barmask.VERSION}
    assert not textureagain.same_way(was, now, d / "images"), "bars looked for, but no record of what was found"
    (d / _barmask.SHARES).write_text(_json.dumps({"a.jpg": 0.0, "b.jpg": 0.0}))
    assert textureagain.same_way(was, now, d / "images"), "no bars in any photo: as it was"
    (d / _barmask.SHARES).write_text(_json.dumps({"a.jpg": 0.0, "b.jpg": 0.2}))
    assert not textureagain.same_way(was, now, d / "images"), "bars in one photo: masked now"
    assert textureagain.same_way(now, now, d / "images")
    assert not textureagain.same_way({**was, "limbs": None}, now, d / "images"), "limbs masked now, not then"
    assert not textureagain.same_way({**now, "sharp": [300, 378]}, now, d / "images")
    assert not textureagain.same_way(None, now, d / "images") and not textureagain.same_way({}, now, d / "images")
    print("same_way OK")


_same_way_case()
