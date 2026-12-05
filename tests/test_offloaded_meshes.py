#!/usr/bin/env python3
"""An older version whose big files were offloaded to the backup (offload_candidates()) is still shown from the packed
copies and texture copies that stayed: listed with them, served from them, its stray pieces asked back. Offline.

    python3 tests/test_offloaded_meshes.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-offloaded-")

import glbpack  # noqa: E402
import server  # noqa: E402

OLD, NEW = "a0" * 6, "a1" * 6
TEX = "scene_dense_mesh_texture_0.png"


def status(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main() -> None:
    server.init_db()
    now = time.time()
    for mid, created, by in ((OLD, now - 30 * 86400, NEW), (NEW, now - 20 * 86400, None)):
        server.q("INSERT INTO meshes(id,name,filename,source,created,size,demo,replaced_by) VALUES(?,?,?,?,?,?,?,?)", mid, mid,
                 "mesh.glb", "project:p", created, 1, 0, by, write=True)
    d = server.MESHES / OLD
    (d / glbpack.DIR).mkdir(parents=True)
    (d / "smaller").mkdir()
    for name, data in ((f"{glbpack.DIR}/mesh.full.glb", b"glTF full"), (f"{glbpack.DIR}/mesh.preview.glb", b"glTF preview"),
                       (f"{glbpack.DIR}/mesh.preview.faces.bin", (1).to_bytes(4, "little")),
                       ("smaller/scene_dense_mesh_texture_0-2048.jpg", b"jpg 2048"), ("smaller/scene_dense_mesh_texture_0-4096.jpg", b"jpg 4096")):
        (d / name).write_bytes(data)
    (d / glbpack.DIR / "mesh.json").write_text(json.dumps({
        "version": glbpack.VERSION, "source": [123, 456], "made": 1.0, "full": {"bytes": 9, "faces": 2},
        "preview": {"bytes": 12, "faces": 1}, "textures": {TEX: {"side": 4096, "bytes": {"2048": 8, "4096": 8, "8192": 8}}}}))
    (d / server.meshclean.JSON_FILE).write_text(json.dumps({"faces": 2, "label_bytes": 2, "pieces": [], "removed": [], "primitives": []}))
    for f in ("mesh.glb", TEX, server.meshclean.FACES_FILE):     # offloaded: in the backup, not here
        server.q("INSERT INTO offloads(path,kind,ref,bytes,marked,done) VALUES(?,?,?,?,?,?)", f"meshes/{OLD}/{f}", "older meshes", OLD,
                 2**21, now, now, write=True)

    r = {"id": OLD, "texture": "full", "filename": "mesh.glb"}
    info = server.pack_info(r)
    assert info and info["full"] == 9 and info["preview"] == 12 and info["texture"]["side"] == 4096, info
    assert OLD not in server._packing, "never packed again: its GLB isn't here"
    v = server.mesh_version(OLD, "full", "mesh.glb")
    server.q("DELETE FROM offloads WHERE path=?", f"meshes/{OLD}/mesh.glb", write=True)
    assert server.pack_info(r) is None and server.mesh_version(OLD, "full", "mesh.glb") != v, "only when it's in the backup"
    server._packing.pop(OLD, None)
    server.q("INSERT INTO offloads(path,kind,ref,bytes,marked,done) VALUES(?,?,?,?,?,?)", f"meshes/{OLD}/mesh.glb", "older meshes", OLD,
             2**21, now, now, write=True)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/meshes/{OLD}/"
    assert status(base + "mesh.glb?lod=preview") == (200, b"glTF preview")
    assert status(base + f"mesh.glb?lod=full&v={v}") == (200, b"glTF full")
    assert status(base + "mesh.glb")[0] == 404, "its own file is in the backup"
    assert status(base + f"{TEX}?max=2048") == (200, b"jpg 2048")
    assert status(base + f"{TEX}?max=8192") == (200, b"jpg 4096"), "the largest kept"
    assert status(base + f"{TEX}?max=256") == (200, b"jpg 2048"), "the smallest kept, where none is as small"
    st, body = status(base + f"{server.meshclean.FACES_FILE}?lod=preview")
    assert st == 404 and b"backup" in body, body
    assert server.q("SELECT wanted FROM offloads WHERE path=?", f"meshes/{OLD}/{server.meshclean.FACES_FILE}", one=True)["wanted"]
    (d / server.meshclean.FACES_FILE).write_bytes((0).to_bytes(2, "little") + (7).to_bytes(2, "little"))    # brought back
    server.q("DELETE FROM offloads WHERE path=?", f"meshes/{OLD}/{server.meshclean.FACES_FILE}", write=True)
    assert status(base + f"{server.meshclean.FACES_FILE}?lod=preview") == (200, (7).to_bytes(2, "little")), "in the preview's order"
    httpd.shutdown()

    # its stray pieces aren't offloaded again with its other big files
    (d / "mesh.glb").write_bytes(b"x" * server.MESH_FILE_MIN)
    (d / server.meshclean.FACES_FILE).write_bytes(b"x" * server.MESH_FILE_MIN)
    got = {c[0] for c in server.offload_candidates() if c[2] == OLD}
    assert got == {f"meshes/{OLD}/mesh.glb"}, got
    print("offloaded meshes OK")


if __name__ == "__main__":
    main()
