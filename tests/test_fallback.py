#!/usr/bin/env python3
"""Meshes' files kept for while the app is away (fallback.py): for a mesh anyone may see, each address its viewer asks
for, kept as the site sends it to a visitor who isn't signed in (a link to the same file, or the same bytes); nothing of
meshes kept back, hidden or replaced; made again only when what it's made from changes; nothing queued, noted or made
by working it out; and AWAY said at a stop and taken back once a start has settled. Offline; tiles and packed copies
only where node, xatlas and scipy are.

    python3 tests/test_fallback.py
"""
from __future__ import annotations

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
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-fallback-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import fallback  # noqa: E402
import glbpack  # noqa: E402
import server  # noqa: E402
import tiles  # noqa: E402

server.init_db()
with server._db_lock, server.db() as con:
    server.links_mod.init(con)
server.EDIT_TOKEN = "s3cret"
FACES = 2 * 30 * 20


def sheet():
    """A wavy sheet in two parts, each with its own texture: [(P, U, I, image)]."""
    parts = []
    for k, (x0, x1) in enumerate(((0, 20), (20, 30))):
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(21), indexing="ij")
        P = np.c_[xs.ravel(), ys.ravel(), np.sin(xs.ravel() / 4)].astype("<f4")
        U = np.c_[(xs.ravel() - x0) / (x1 - x0), ys.ravel() / 20].astype("<f4")
        at = lambda i, j: i * 21 + j  # noqa: E731
        I = [[at(i, j), at(i + 1, j), at(i, j + 1)] for i in range(x1 - x0) for j in range(20)]
        I += [[at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)] for i in range(x1 - x0) for j in range(20)]
        parts.append((P, U, np.array(I, "<u4"), f"tex_{k}.png"))
    return parts


def mesh(n: int, source: str = "upload", **cols) -> str:
    """A textured mesh with a cleanup (and tiles and packed copies, where they can be made): its id."""
    mid = f"{0xf000 + n:012x}"
    d = server.MESHES / mid
    d.mkdir(parents=True)
    tiles._multi_glb(d / "mesh.glb", sheet())
    Image.new("RGB", (600, 300), (220, 30, 30)).save(d / "tex_0.png")
    Image.new("RGB", (64, 64), (30, 30, 220)).save(d / "tex_1.png")
    (d / server.meshclean.FACES_FILE).write_bytes((np.arange(FACES) % 3).astype("<u2").tobytes())
    (d / server.meshclean.JSON_FILE).write_text(json.dumps({"label_bytes": 2, "pieces": [{"id": 1, "removed": True}]}))
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, f"mesh {n}", "mesh.glb", source, n, write=True)
    for k, v in cols.items():
        server.q(f"UPDATE meshes SET {k}=? WHERE id=?", v, mid, write=True)
    return mid


TILED = tiles.available() and glbpack.available()
shown = mesh(1)
kept_back = mesh(2, source="project:00000000000a")      # an upload in no area: editors' alone
server.q("INSERT INTO projects(id,name,created,kind,status,mesh_id,user_id,approved) VALUES(?,?,?,?,?,?,?,?)",
         "00000000000a", "desk", 2, "user", "done", kept_back, None, 1, write=True)
failed = mesh(3, hidden="failed")
older = mesh(4, replaced_by=shown)
if TILED:
    tiles.LEAF_FACES, tiles.NODE_FACES, tiles.NODE_SIDE, tiles.ROOT_SIDE = 300, 300, 64, 128
    tiles.build(server.MESHES / shown / "mesh.glb", server.MESHES / shown, log=lambda line: None)
    glbpack.pack(server.MESHES / shown / "mesh.glb", log=lambda line: None)
assert server.withheld_meshes().get(kept_back), "the upload in no area should be kept back"

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def get(path: str) -> tuple[int, bytes, str]:
    """(status, body, Cache-Control) as a visitor who isn't signed in."""
    try:
        r = urllib.request.urlopen(B + path, timeout=30)
        return r.status, r.read(), r.headers.get("Cache-Control") or ""
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Cache-Control") or ""


# a texture's copy asked for once, as a viewer would: kept only once it's made (working it out makes none)
assert get(f"/meshes/{shown}/tex_0.png?max=256")[0] == 200
smaller = server.MESHES / shown / "smaller"
had = sorted(p.name for p in smaller.iterdir())
calls: list = []
was = server.queue_pack, server.mesh_fetched, server.offload_mod.want
server.queue_pack = lambda *a, **k: calls.append(("queue_pack", a))
server.mesh_fetched = lambda *a, **k: calls.append(("mesh_fetched", a))
server.offload_mod.want = lambda *a, **k: calls.append(("want", a)) or False

# --- the first pass: the mesh anyone may see, and only it
n = server.fallback_pass()
assert n == {"made": 1, "dropped": 0, "late": 0}, n
assert server.FALLBACK.kept() == {shown}, server.FALLBACK.kept()
assert not calls, calls
assert sorted(p.name for p in smaller.iterdir()) == had, "working out what's kept made texture copies"
server.queue_pack, server.mesh_fetched, server.offload_mod.want = was

# --- each address: kept just as the site sends it to anyone, or not kept as the site doesn't
root = server.FALLBACK.m / shown
kept_files = {str(p.relative_to(root)) for p in root.rglob("*") if not p.is_dir() and p.name != fallback.SIG}
seen, public = set(), 0
for url in server.fallback_paths(shown, "mesh.glb", server.texture_mode(shown)):
    rel = fallback.place(url)[1]
    name, _, side = url.partition("?max=")
    if side and server.shrunk_texture(server.MESHES / shown / name.rsplit("/", 1)[1], int(side), make=False) is None:
        assert not (root / rel).exists(), f"{url}: kept before it was made"     # asking for it would make it
        continue
    code, body, cache = get(url)
    if code == 200 and "private" not in cache and "no-store" not in cache:
        public += 1
        f = root / rel
        assert f.exists(), f"{url}: sent to anyone, but not kept"
        assert f.read_bytes() == body, f"{url}: kept isn't what's sent"
        if f.is_symlink():
            target = (f.parent / os.readlink(f)).resolve()
            assert not os.path.isabs(os.readlink(f)) and target.is_relative_to(server.MESHES.resolve()), (url, os.readlink(f))
        seen.add(rel)
    else:
        assert not (root / rel).exists(), f"{url}: kept, but the site answers {code} ({cache})"
assert seen == kept_files, kept_files ^ seen
want = {"lm/mesh.glb", "lm/tex_0.png", "lm/tex_1.png", "lm256/tex_0.png", f"lm/{server.meshclean.FACES_FILE}"}
if TILED:
    want |= {"lm/tiles/tiles.json", "lfullm/mesh.glb", f"lfullm/{server.meshclean.FACES_FILE}"}     # a small mesh: its one copy
    labels = sorted(p for p in (root / "lm" / "tiles").iterdir() if p.suffix == ".labels")
    assert labels and all(not p.is_symlink() for p in labels), "tiles' labels are kept as bytes"
assert want <= kept_files, want - kept_files
assert "lm512/tex_0.png" not in kept_files, "a copy not made yet isn't kept"
print(f"kept as sent OK: {public} addresses ({'with' if TILED else 'without'} tiles and packed copies)")

# --- made again only when what it's made from changes; dropped once no one may see it
assert server.fallback_pass() == {"made": 0, "dropped": 0, "late": 0}
src = server.MESHES / shown / "mesh.glb"
os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 10**9))
assert server.fallback_pass()["made"] == 1
server.q("UPDATE meshes SET hidden='failed' WHERE id=?", shown, write=True)
assert server.fallback_pass() == {"made": 0, "dropped": 1, "late": 0}
assert server.FALLBACK.kept() == set() and not root.exists()
server.q("UPDATE meshes SET hidden=NULL WHERE id=?", shown, write=True)
print("kept again when changed OK")

# --- a stop: kept up to date for a moment, then AWAY; what it doesn't reach in time is dropped, not left out of date
server.FALLBACK_ON = True
server.fallback_pass()
os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 10**9))
was_until = server.FALLBACK_STOP_TIME
server.FALLBACK_STOP_TIME = -1
server.fallback_away()
assert server.FALLBACK.is_away() and server.FALLBACK.kept() == set(), "out of date at the stop: dropped"
server.FALLBACK_STOP_TIME = was_until
server._fallback_halt.clear()
server.fallback_pass()
server.fallback_away()
assert server.FALLBACK.is_away() and server.FALLBACK.kept() == {shown}
server.FALLBACK_SETTLE = 0
server.fallback_back()
assert not server.FALLBACK.is_away()
print("away and back OK")

# --- the addresses Caddy finds them by
assert fallback.place(f"/meshes/{shown}/tiles/t3.glb?v=abc") == (shown, "lm/tiles/t3.glb")
assert fallback.place(f"/meshes/{shown}/mesh.glb?lod=preview&v=1") == (shown, "lpreviewm/mesh.glb")
assert fallback.place(f"/meshes/{shown}/tex_0.png?max=256&t=x") == (shown, "lm256/tex_0.png")
for bad in (f"/meshes/{shown}/../x", f"/meshes/{shown}/.sig", f"/meshes/{shown}/mesh.glb?download=1", f"/meshes/{shown}/a?lod=../b"):
    assert fallback.place(bad) is None, bad
print("addresses OK")
