#!/usr/bin/env python3
"""Areas of meshes editors mark as bad (marks.py, the viewer's Mark bad tool): kept as the mesh's own faces from any copy
they were drawn on, with why and a picture, given back in another copy's order, listed for the admin page and ticked
off there. Offline.

    python3 tests/test_marks.py
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import pathlib
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-marks-")

import numpy as np  # noqa: E402

import glbpack  # noqa: E402
import marks  # noqa: E402
import server  # noqa: E402

MID = "b0" * 6
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 100


def bits(chosen, count: int) -> str:
    b = np.zeros(count, bool)
    b[list(chosen)] = True
    return base64.b64encode(gzip.compress(np.packbits(b, bitorder="little").tobytes())).decode()


def unbits(text: str, count: int) -> list[int]:
    return np.flatnonzero(np.unpackbits(np.frombuffer(gzip.decompress(base64.b64decode(text)), np.uint8), bitorder="little")[:count]).tolist()


def call(base: str, method: str, path: str, body=None):
    r = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r) as got:
            return got.status, json.load(got)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def main() -> None:
    server.init_db()
    server.q("INSERT INTO meshes(id,name,filename,source,created,size,demo) VALUES(?,?,?,?,?,?,?)", MID, MID, "mesh.glb", "upload", 1.0, 1, 0,
             write=True)
    d = server.MESHES / MID
    (d / glbpack.DIR).mkdir(parents=True)
    (d / "mesh.glb").write_bytes(b"glTF")
    # a preview of 4 faces simplified from the mesh's 10: each from the mesh's face it came from
    (d / glbpack.DIR / "mesh.preview.faces.bin").write_bytes(np.array([0, 3, 7, 9], "<u4").tobytes())
    (d / glbpack.DIR / "mesh.preview.glb").write_bytes(b"glTF preview")
    (d / glbpack.DIR / "mesh.json").write_text(json.dumps({"version": glbpack.VERSION, "source": glbpack.stamp(d / "mesh.glb"), "made": 1.0,
                                                          "full": {"bytes": 4, "faces": 10}, "preview": {"bytes": 12, "faces": 4}}))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    cam = {"eye": [1, 2, 3], "target": [0, 0, 0]}

    # on the preview: faces 1 and 2 of it, the mesh's 3 and 7
    st, rec = call(base, "POST", f"/api/meshes/{MID}/marks", {"lod": "preview", "count": 4, "faces": bits([1, 2], 4), "kind": "seam",
                                                             "note": "a seam​ across the crimp", "camera": cam,
                                                             "image": "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()})
    assert st == 201 and rec["faces"] == 2 and rec["kind"] == "seam" and rec["note"] == "a seam across the crimp", rec
    assert marks.faces(server.MARKS, MID, rec["id"]).tolist() == [3, 7]
    assert marks.image(server.MARKS, MID, rec["id"]).read_bytes() == JPEG
    # on the mesh's own file, no reason given
    st, own = call(base, "POST", f"/api/meshes/{MID}/marks", {"count": 10, "faces": bits([7, 8], 10), "camera": cam})
    assert st == 201 and own["kind"] is None and own["note"] == "" and not own["image"], own
    for bad, why in (({"count": 4, "faces": bits([], 4), "lod": "preview"}, "no faces"), ({"count": 4, "faces": bits([0], 4), "lod": "huge"}, "lod"),
                     ({"count": 5, "faces": bits([0], 5), "lod": "preview"}, "copy"), ({"count": 10, "faces": bits([0], 10), "kind": "ugly"}, "kind"),
                     ({"count": 10, "faces": bits([0], 10), "image": base64.b64encode(b"GIF89a").decode()}, "JPEG")):
        st, got = call(base, "POST", f"/api/meshes/{MID}/marks", bad)
        assert st == 400 and why in got["error"], (bad, got)

    # given back in a copy's order, to light it up: in the preview, the faces that came from its faces
    st, got = call(base, "GET", f"/api/meshes/{MID}/marks/{own['id']}?lod=preview&count=4")
    assert st == 200 and unbits(got["bits"], 4) == [2] and got["camera"] == {"eye": [1.0, 2.0, 3.0], "target": [0.0, 0.0, 0.0]}, got
    st, got = call(base, "GET", f"/api/meshes/{MID}/marks/{rec['id']}?count=10")
    assert unbits(got["bits"], 10) == [3, 7], got
    st, got = call(base, "GET", f"/api/meshes/{MID}/marks/{rec['id']}")
    assert st == 200 and got["bits"] is None
    assert call(base, "GET", f"/api/meshes/{MID}/marks/abcdef123456")[0] == 404
    assert [m["id"] for m in call(base, "GET", f"/api/meshes/{MID}/marks")[1]["marks"]] == [own["id"], rec["id"]], "newest first"

    # editors only, where the site has an editing token
    server.EDIT_TOKEN = "secret"
    try:
        assert call(base, "GET", f"/api/meshes/{MID}/marks")[0] == 403
        assert call(base, "POST", f"/api/meshes/{MID}/marks", {"count": 10, "faces": bits([1], 10)})[0] in (401, 403)
    finally:
        server.EDIT_TOKEN = ""
    httpd.shutdown()

    # the admin page: listed, ticked off, and back
    s = marks.state(server.MARKS)
    assert s["open"] == 2 and [m["id"] for m in s["recent"]] == [own["id"], rec["id"]], s
    s = server.admin_mark_resolve({"mesh": MID, "id": rec["id"], "done": True})["marks"]
    assert s["open"] == 1 and s["recent"][1]["resolved"]["by"] == "the admin page", s
    assert server.admin_mark_resolve({"mesh": MID, "id": rec["id"], "done": False})["marks"]["open"] == 2
    for bad in ({"mesh": "../x", "id": rec["id"]}, {"mesh": MID, "id": "nope"}):
        try:
            server.admin_mark_resolve(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert marks.image(server.MARKS, "..", rec["id"]) is None
    print("marked areas OK")


if __name__ == "__main__":
    main()
