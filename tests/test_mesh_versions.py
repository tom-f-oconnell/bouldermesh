#!/usr/bin/env python3
"""A mesh's Versions (the viewer's button, for editors): every version, newest first, with its faces, photos placed and
what of it is in the backup; asking those back, which keeps them from being offloaded again for a while. Offline.

    python3 tests/test_mesh_versions.py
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
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-versions-")

import server  # noqa: E402

V1, V2, V3, OTHER = "b1" * 6, "b2" * 6, "b3" * 6, "b4" * 6


def call(url: str, method: str = "GET") -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method, data=b"{}" if method == "POST" else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main() -> None:
    server.init_db()
    now = time.time()
    for mid, created, by in ((V1, now - 30 * 86400, V3), (V2, now - 20 * 86400, V3), (V3, now - 10 * 86400, None),
                             (OTHER, now - 5 * 86400, None)):
        server.q("INSERT INTO meshes(id,name,filename,source,created,size,demo,replaced_by) VALUES(?,?,?,?,?,?,?,?)", mid, "Rock",
                 "mesh.glb", "project:p", created, 1, 0, by, write=True)
        (server.MESHES / mid).mkdir(parents=True)
        (server.MESHES / mid / server.meshclean.JSON_FILE).write_text(json.dumps({"faces": 1000 * (created // 86400 % 7 + 1)}))
    for f in ("mesh.glb", "scene_dense_mesh_texture_0.png"):     # V1's big files: in the backup
        server.q("INSERT INTO offloads(path,kind,ref,bytes,marked,done) VALUES(?,?,?,?,?,?)", f"meshes/{V1}/{f}", "older meshes", V1,
                 2**21, now, now, write=True)
    server.q("INSERT INTO offloads(path,kind,ref,bytes,marked,done,lost) VALUES(?,?,?,?,?,?,?)", f"meshes/{V2}/mesh.glb",
             "older meshes", V2, 2**21, now, now, now, write=True)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/api/meshes/"

    for mid in (V1, V3):
        st, got = call(base + f"{mid}/versions")
        assert st == 200, (st, got)
        vs = got["versions"]
        assert [v["id"] for v in vs] == [V3, V2, V1], vs
        assert vs[0]["current"] and not vs[1]["current"], vs
        assert all(v["faces"] for v in vs), vs
    by = {v["id"]: v for v in vs}
    assert by[V1]["away"]["files"] == 2 and by[V1]["away"]["bytes"] == 2 * 2**21 and not by[V1]["away"]["wanted"], by[V1]
    assert by[V2]["away"]["files"] == 0 and by[V2]["away"]["lost"] == 1, by[V2]
    assert not by[V3]["away"]["files"], by[V3]
    assert call(base + f"{OTHER}/versions")[1]["versions"][0]["id"] == OTHER
    assert call(base + "ffffffffffff/versions")[0] == 404

    st, got = call(base + f"{V1}/bring-back", "POST")
    assert st == 200 and got["bytes"] == 2 * 2**21 and got["away"]["wanted"] and got["away"]["kept_until"], (st, got)
    wanted = (server.DATA / server.offload_mod.WANTED).read_text()
    assert f"meshes/{V1}/mesh.glb" in wanted, wanted

    # back from the backup: its files aren't offloaded again while it's kept (KEPT_DAYS from asking)
    for f in ("mesh.glb", "scene_dense_mesh_texture_0.png"):
        (server.MESHES / V1 / f).write_bytes(b"x" * server.MESH_FILE_MIN)
    server.q("DELETE FROM offloads WHERE ref=?", V1, write=True)
    (server.MESHES / V2 / "mesh.glb").write_bytes(b"x" * server.MESH_FILE_MIN)
    paths = {p for p, kind, ref in server.offload_candidates() if kind == "older meshes"}
    assert f"meshes/{V2}/mesh.glb" in paths and not any(p.startswith(f"meshes/{V1}/") for p in paths), paths
    server.q("UPDATE meshes SET asked_back=? WHERE id=?", now - (server.KEPT_DAYS + 1) * 86400, V1, write=True)
    paths = {p for p, kind, ref in server.offload_candidates() if kind == "older meshes"}
    assert f"meshes/{V1}/mesh.glb" in paths, paths
    httpd.shutdown()
    print("ALL MESH VERSIONS TESTS PASSED")


if __name__ == "__main__":
    main()
