"""Tests of reading a GLB's JSON without the buffers TextureMesh puts in it (glbjson.py), and of putting those in its
BIN chunk instead (pipeline.plain_glb()).

Run: python3 tests/test_glbjson.py
"""
import base64
import io
import json
import pathlib
import struct
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import numpy as np  # noqa: E402

import glbjson  # noqa: E402
import meshclean  # noqa: E402
import pipeline  # noqa: E402
import textureagain  # noqa: E402
import texrepack  # noqa: E402

# a JSON with data URIs, read in pieces of any size (a URI's start cut by a piece's end too): all but their data kept
j = {"accessors": [{"count": 3, "min": [0, 0, 0]}], "images": [{"uri": "a.png"}],
     "buffers": [{"byteLength": 5}, {"byteLength": 300, "uri": "data:application/octet-stream;base64," + base64.b64encode(b"x" * 300).decode()},
                 {"byteLength": 3, "uri": "data:application/octet-stream;base64,QUJD"}]}
b = json.dumps(j).encode()
whole, piece = glbjson.WHOLE_MOST, glbjson._PIECE
try:
    glbjson.WHOLE_MOST = 10
    for glbjson._PIECE in (3, 7, 50, 1000):
        g = glbjson.load(io.BytesIO(b), len(b))
        assert g["accessors"] == j["accessors"] and g["images"] == j["images"], g
        assert [x.get("uri") for x in g["buffers"]] == [None, glbjson.STRIPPED, glbjson.STRIPPED] and glbjson.stripped(g)
finally:
    glbjson.WHOLE_MOST, glbjson._PIECE = whole, piece
assert glbjson.load(io.BytesIO(b), len(b)) == j and not glbjson.stripped(j), "small: read whole"
print("load OK")

# a GLB as develop's TextureMesh writes one: its second primitive's buffer in its JSON, and its node turned
d = pathlib.Path(tempfile.mkdtemp())
P1, P2 = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], "<f4"), np.array([[2, 0, 0], [3, 0, 0], [2, 1, 0]], "<f4")
F = np.array([0, 1, 2], "<u4")
b0, b1 = P1.tobytes() + F.tobytes(), P2.tobytes() + F.tobytes()
j = {"asset": {"version": "2.0"}, "nodes": [{"mesh": 0, "rotation": [0, 0, 0, 1]}],
     "buffers": [{"byteLength": len(b0)}, {"byteLength": len(b1), "uri": "data:application/octet-stream;base64," + base64.b64encode(b1).decode()}],
     "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 12},
                     {"buffer": 1, "byteOffset": 0, "byteLength": 36}, {"buffer": 1, "byteOffset": 36, "byteLength": 12}],
     "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
                   {"bufferView": 1, "componentType": 5125, "count": 3, "type": "SCALAR"},
                   {"bufferView": 2, "componentType": 5126, "count": 3, "type": "VEC3", "min": [2, 0, 0], "max": [3, 1, 0]},
                   {"bufferView": 3, "componentType": 5125, "count": 3, "type": "SCALAR"}],
     "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}, {"attributes": {"POSITION": 2}, "indices": 3}]}]}
t = json.dumps(j).encode()
t += b" " * (-len(t) % 4)
glb = d / "m.glb"
glb.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(t) + len(b0)) + struct.pack("<II", len(t), 0x4E4F534A) + t
                + struct.pack("<II", len(b0), 0x004E4942) + b0)
# the server's readers of its JSON alone, with that JSON taken as big: no buffer's data read
glbjson.WHOLE_MOST = 10
try:
    assert meshclean.faces_in(glb) == 2 and texrepack.faces_in(glb) == 2 and glbjson.stripped(textureagain.glb_json(glb))
    meshclean.READ_MOST = 2**30
    try:
        meshclean._read_glb(glb, check=False)
        raise AssertionError("read whole on the server")
    except MemoryError as e:
        assert "buffers in it" in str(e), e
    finally:
        meshclean.READ_MOST = None
finally:
    glbjson.WHOLE_MOST = whole
before = meshclean._geometry(*meshclean._read_glb(glb, check=False))
assert pipeline.plain_glb(glb), "its buffer put in its BIN chunk, its turn taken out"
n = struct.unpack("<I", glb.read_bytes()[12:16])[0]
after_j = json.loads(glb.read_bytes()[20:20 + n])
assert len(after_j["buffers"]) == 1 and "uri" not in after_j["buffers"][0] and "rotation" not in after_j["nodes"][0], after_j
after = meshclean._geometry(*meshclean._read_glb(glb, check=False))
assert all(np.array_equal(np.asarray(x), np.asarray(y)) for x, y in zip(before[:2], after[:2])), "the same points and faces"
assert not pipeline.plain_glb(glb), "nothing left to do"
print("plain_glb OK")
print("ALL GLB JSON TESTS PASSED")
