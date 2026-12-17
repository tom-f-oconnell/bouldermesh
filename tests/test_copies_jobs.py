#!/usr/bin/env python3
"""Meshes' copies and pictures made on machines (server.copies_machine()): the same copies as here, only what's wanted
sent, and done here instead when no machine takes it, one fails, or what comes back isn't right. In-process: the
machine is a stub running remote_job.py here; needs node, numpy and Pillow.

    python3 tests/test_copies_jobs.py
"""
from __future__ import annotations

import json
import time
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-copies-"))
os.environ["DATA_DIR"] = str(tmp / "data")

import compute  # noqa: E402
import glbpack  # noqa: E402
import pullwork  # noqa: E402
import server  # noqa: E402

if not glbpack.available():
    print("no node or deno: skipping")
    sys.exit(0)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

text = (ROOT / "tests" / "test_repack_jobs.py").read_text()
import struct  # noqa: E402, F401
exec(text[text.index("def write_glb"):text.index("def mesh(")])
server.init_db()


def mesh(mid: str) -> pathlib.Path:
    d = server.MESHES / mid
    d.mkdir(parents=True)
    write_glb(d / "mesh.glb", 8)        # noqa: F821
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", mid, mid, "mesh.glb", "project:p", 1.0, write=True)
    return d


sent, mode, sames = [], {"do": "work"}, {}


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None, mem_gb=0.0):
    sent.append((kind, sorted(files), args, label, version, take_within, getattr(pullwork._prio, "value", None)))
    sames[kind] = same
    if mode["do"] == "late" and not mode.get("offered"):      # taken the second time it's offered
        mode["offered"] = True
        raise pullwork.NotTaken("no machine took it")
    if mode["do"] == "away":
        raise pullwork.NotTaken("no machine took it")
    if mode["do"] == "fail":
        raise compute.job_failed(glbpack.LACKED)
    job = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    for n, f in files.items():
        (job / n).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, job / n)
    (job / "task.json").write_text(json.dumps(args))
    if kind == "thumb":
        (job / "out").mkdir()
        size = (10, 10) if mode["do"] == "small" else server.thumbs_mod.SIZE
        Image.new("RGB", size).save(job / "out" / "large.jpg", "JPEG")
        Image.new("RGB", server.thumbs_mod.SMALL).save(job / "out" / "small.jpg", "JPEG")
        return {}, job
    r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(job), "--task", kind], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    full = job / "out" / "full.glb"
    if mode["do"] == "cut" and full.exists():
        full.write_bytes(full.read_bytes()[:-5])
    if mode["do"] == "other":
        made = json.loads((job / "out" / "made.json").read_text())
        (job / "out" / "made.json").write_text(json.dumps({**made, "source_faces": 5}))
    if mode["do"] == "link" and full.exists():
        full.unlink()
        full.symlink_to("/etc/passwd")
    if mode["do"] == "changed":
        os.utime(mode["glb"], (1, 1))
    return {}, job


server.MACHINES.task, server.MACHINES.able, server.offloading = task, (lambda kind: 1), (lambda: True)
server.settings().update({"viewer.preview_faces": 30})
here, real = [], glbpack.make
glbpack.make = lambda *a, **k: here.append(1) or real(*a, **k)
read = lambda d: {str(f.relative_to(d)): f.read_bytes() for p in ("packed", "smaller") for f in sorted((d / p).iterdir()) if f.suffix != ".json"}  # noqa: E731

server.offloading = lambda: False
ref = mesh("aaaaaaaaaaaa")
assert server.pack_mesh("aaaaaaaaaaaa") and len(here) == 1 and not sent
want, rec0 = read(ref), glbpack.record(ref / "mesh.glb")
server.offloading = lambda: True
d = mesh("bbbbbbbbbbbb")
assert server.pack_mesh("bbbbbbbbbbbb", urgent=True) and len(here) == 1, "not here"
assert read(d) == want, "the same bytes, textures' copies and all"
rec = glbpack.record(d / "mesh.glb")
assert {k: rec[k] for k in ("full", "preview", "textures")} == {k: rec0[k] for k in ("full", "preview", "textures")}
assert sent[-1][1] == ["mesh/mesh.glb", "mesh/tex_0.png"] and sent[-1][3:] == ("copies: bbbbbbbbbbbb", server.COPIES_SCRIPT, 60, pullwork.PRIO_OWNER), sent[-1]
assert not server.pack_mesh("bbbbbbbbbbbb"), "nothing to make"
# only a copy of another size: no texture is sent, and the every-face copy stays the very same file
ino = (d / "packed" / "mesh.full.glb").stat().st_ino
server.settings().update({"viewer.preview_faces": 40})
assert server.pack_mesh("bbbbbbbbbbbb") and sent[-1][1] == ["mesh/mesh.glb"] and "full" in sent[-1][2]["keep"] and sent[-1][-2:] == (600, pullwork.PRIO_BACKFILL)
assert (d / "packed" / "mesh.full.glb").stat().st_ino == ino and glbpack.made_for(glbpack.record(d / "mesh.glb"), 40)
server.settings().update({"viewer.preview_faces": 30})
for n, do in enumerate(("away", "fail", "cut", "other", "link")):
    mode["do"], mid = do, f"cccccccccc{n:02d}"
    e = mesh(mid)
    mode["glb"], before = e / "mesh.glb", len(here)
    assert server.pack_mesh(mid) and len(here) == before + 1 and read(e) == want, do
# too big to make here: offered to machines again, however long it takes, not made here (where it would fail)
mode["do"], mid = "late", "dddddddddd06"
e = mesh(mid)
mode["glb"], before, offers = e / "mesh.glb", len(here), len(sent)
was_big, server.meshclean.too_big = server.meshclean.too_big, lambda path: "8.0M faces would need ~2.5 GB"
try:
    assert server.pack_mesh(mid) and len(here) == before and len(sent) == offers + 2 and read(e) == want
finally:
    server.meshclean.too_big = was_big
# its GLB changed while a machine made its copies (its textures packed tighter): not made of what was sent, nor here
# of the textures it had then, but queued again (pack_worker()); then made of it as it is
mode["do"], mid = "changed", "cccccccccc05"
e = mesh(mid)
mode["glb"], before = e / "mesh.glb", len(here)
try:
    server.pack_mesh(mid)
    raise AssertionError("made of a GLB that changed")
except server.PackChanged:
    pass
assert len(here) == before and not glbpack.record(e / "mesh.glb")
assert server.pack_mesh(mid) and read(e) == want, "made once it stayed as it was"
# too big to make here now, with no machine to take it (at a start, before they're back): not remembered as failed,
# but queued again after a wait (pack_worker())
server.offloading = lambda: False
mid = "cccccccccc07"
e = mesh(mid)
was_room, server.meshclean.check_room = server.meshclean.check_room, lambda path: (_ for _ in ()).throw(MemoryError("mesh.glb is too big to read here"))
was_wait, server.PACK_ROOM_WAIT = server.PACK_ROOM_WAIT, 0.3
try:
    server.queue_pack(mid)
    worker = threading.Thread(target=server.pack_worker, daemon=True)
    worker.start()
    for _ in range(100):
        if mid not in server._packing and mid not in server._pack_now:
            break
        time.sleep(0.05)
    assert mid not in server._pack_failed and not glbpack.record(e / "mesh.glb"), "not failed: waited for"
    server.meshclean.check_room = was_room
    for _ in range(200):
        if glbpack.record(e / "mesh.glb"):
            break
        time.sleep(0.05)
    assert glbpack.record(e / "mesh.glb") and read(e) == want, "made once there was room"
finally:
    server.meshclean.check_room, server.PACK_ROOM_WAIT = was_room, was_wait
# a texture gone (renamed by packing them tighter) while it was made here: the same
mid = "cccccccccc06"
e = mesh(mid)
tex = next(e.glob("*.png"))
real_shrink = server.shrink_texture
server.shrink_texture = lambda f: tex.rename(e / "gone.png") or real_shrink(f)
try:
    server.pack_mesh(mid)
    raise AssertionError("made of a texture that's gone")
except server.PackChanged:
    pass
server.shrink_texture = real_shrink
server.offloading = lambda: True
mode["do"] = "work"
assert server.MACHINES.able and not list((tmp / "data" / "compute").glob("bm-remote-*"))
server.MACHINES.able = lambda kind: 0
before, n = len(here), len(sent)
f = mesh("dddddddddddd")
assert server.pack_mesh("dddddddddddd") and len(here) == before + 1 and len(sent) == n, "no machine that can: not asked"
server.MACHINES.able = lambda kind: 1
# textures' copies from before they were filled: those alone made again, on a machine or here, and the picture's version with them
glbpack._primitives = lambda src, at: 2
for able in (1, 0):
    server.MACHINES.able = lambda kind, able=able: able
    f = server.MESHES / "bbbbbbbbbbbb" / "packed" / "mesh.json"
    glbpack.pack(d / "mesh.glb", lambda line: None, extra={"textures": rec["textures"]}, preview_faces=30)
    old = {k: v for k, v in json.loads(f.read_text()).items() if k not in ("filled", "pictured")} | {"primitives": 2}
    f.write_text(json.dumps(old))
    jpg = next((d / "smaller").glob("*.jpg"))
    jpg.write_bytes(b"\xff\xd8\xffold")
    ino = (d / "packed" / "mesh.full.glb").stat().st_ino
    assert glbpack.record(d / "mesh.glb")["unfilled"] and not glbpack.made_for(glbpack.record(d / "mesh.glb"), 30)
    assert server.pack_mesh("bbbbbbbbbbbb")
    r = glbpack.record(d / "mesh.glb")
    assert glbpack.made_for(r, 30) and r["made"] == old["made"] and r["pictured"] > old["made"] and len(jpg.read_bytes()) > 100, (able, r)
    assert (d / "packed" / "mesh.full.glb").stat().st_ino == ino, "no copy of its shape made again"
server.MACHINES.able = lambda kind: 1

# a machine of an older image, which says nothing of filling: its copies aren't taken, and nothing of them is put in place
real_task, made_old = server.MACHINES.task, []
def older(*a, **k):  # noqa: E302
    ev, back = real_task(*a, **k)
    f = back / "out" / "made.json"
    f.write_text(json.dumps({k: v for k, v in json.loads(f.read_text()).items() if k != "did"}))
    made_old.append(back)
    return ev, back
server.MACHINES.task = older  # noqa: E305
f = server.MESHES / "bbbbbbbbbbbb" / "packed" / "mesh.json"
f.write_text(json.dumps({k: v for k, v in json.loads(f.read_text()).items() if k != "filled"} | {"primitives": 2}))
jpg = next((d / "smaller").glob("*.jpg"))
jpg.write_bytes(b"\xff\xd8\xffold")
src = d / "mesh.glb"
try:
    server.pack_away("bbbbbbbbbbbb", src, [x for x in d.glob("*.png")], False, 30)
    raise AssertionError("an older image's copies taken")
except RuntimeError as e:
    assert "too old" in str(e), e
assert made_old and not made_old[0].exists() and jpg.read_bytes() == b"\xff\xd8\xffold"
server.MACHINES.task = real_task
assert server.pack_mesh("bbbbbbbbbbbb") and glbpack.made_for(glbpack.record(src), 30)
print("copies OK")

# here, one at a time, whatever the threads
server.MACHINES.able, now, most = (lambda kind: 0), [0], [0]
lock = threading.Lock()


def counted(*a, **k):
    with lock:
        now[0] += 1
        most[0] = max(most[0], now[0])
    try:
        return real(*a, **k)
    finally:
        with lock:
            now[0] -= 1


glbpack.make = counted
ts = [threading.Thread(target=server.pack_mesh, args=(mesh(f"eeeeeeeeee{i:02d}").name,)) for i in range(4)]
[t.start() for t in ts], [t.join() for t in ts]
assert most[0] == 1, most
server.MACHINES.able = lambda kind: 1
# pictures: from the public site, taken only if they're what was asked for, else drawn here
drawn = []


class Here:
    def draw(self, url, out, size=None):
        drawn.append(url)
        Image.new("RGB", server.thumbs_mod.SIZE).save(out, "JPEG")
        return 1.0


server._renderer["r"] = Here()
for site, do, local in (("https://x.example", "work", 0), ("https://x.example", "small", 1), ("https://x.example", "fail", 1), (None, "work", 1), ("http://x.example", "work", 1)):
    server.SITE_URL, mode["do"], drawn[:] = site, do, []
    server.thumbs_mod.save(d, {})
    assert server.draw_thumb("bbbbbbbbbbbb") and len(drawn) == local, (site, do, drawn)
    assert (d / "thumb" / "large.jpg").is_file() and (d / "thumb" / "small.jpg").is_file() and server.thumbs_mod.load(d)["key"]
    if not local:   # (the last of its kind: drawing it made visitors' list, which queued unpacked meshes' copies)
        last = [x for x in sent if x[0] == "thumb"][-1]
        assert last[1] == [] and last[2]["url"].startswith("https://x.example/m/bbbbbbbbbbbb?thumb="), last
print("pictures OK")

# a copy that stalled is baked on a machine (copybake.py), and put in place of it, its texture's sizes in the list
import copybake  # noqa: E402
if copybake.available():
    mode["do"] = "work"
    d = mesh("cccccccccccc")
    assert server.pack_mesh("cccccccccccc")
    assert glbpack.record(d / "mesh.glb")["preview"]["faces"] > 1.5 * 30, "it stalls at its textures' patches"
    assert server.bake_wanted("cccccccccccc")[1] == {"preview": 30}
    sent.clear()
    server._bake_failed.clear()
    assert server.run_bake("cccccccccccc") is False, "done, not to try again"
    kind, names, args, label, version, _, prio = [x for x in sent if x[0] == "bake"][-1]
    assert "mesh/mesh.glb" in names and args["wants"] == {"preview": 30} and version == server.BAKE_SCRIPT, sent[-1]
    assert prio == pullwork.PRIO_LAST
    assert "bake" in pullwork.LASTING and sames["bake"]["fingerprint"] and sames["bake"]["rules"], "taken up after a restart"
    rec = glbpack.record(d / "mesh.glb")
    assert rec["preview"]["baked"]["texture"] == "mesh.preview.baked.jpg" and (d / "mesh.preview.baked.jpg").is_file()
    assert rec["preview"]["faces"] <= 45 and glbpack.made_for(rec, 30) and server.bake_wanted("cccccccccccc") is None, rec["preview"]
    info = server.pack_info({"id": "cccccccccccc", "texture": "full", "filename": "mesh.glb"})
    assert info["baked"]["preview"]["side"] == copybake.SIDES["preview"] and info["baked"]["preview"]["bytes"] and info["regions"] == 0, info
    assert "middle" not in info["baked"] and glbpack.path(d / "mesh.glb", "preview", True).stat().st_size == 4 * rec["preview"]["faces"]
    kept = server.offline_mesh("cccccccccccc", "mesh.glb", "project:p")      # what a phone keeps to show it with no signal
    assert [t["url"] for t in kept["textures"]] == ["/meshes/cccccccccccc/mesh.preview.baked.jpg?max=2048"] and kept["textures"][0]["bytes"], kept
    assert "lod=preview" in kept["glb"]["url"]
    print("baked copies OK")
else:
    print(f"baked copies: skipped ({copybake.LACKED})")

# a big mesh's tiles are made on a machine (tiles.py), put in place, in the list, and served with their stray pieces'
# labels; the mesh's version changes with them
import tiles as tiles_mod  # noqa: E402
if tiles_mod.available():
    from http.server import ThreadingHTTPServer
    import urllib.request
    mode["do"] = "work"
    d = mesh("eeeeeeeeeeee")
    assert server.pack_mesh("eeeeeeeeeeee")
    was, tiles_mod.wanted = tiles_mod.wanted, (lambda src: True)      # (its textures aren't grouped by place here)
    v0 = server.mesh_version("eeeeeeeeeeee", "full", "mesh.glb")
    assert server.tiles_wanted("eeeeeeeeeeee") == d / "mesh.glb"
    sent.clear()
    assert server.run_tiles("eeeeeeeeeeee") is False, "done, not to try again"
    kind, names, args, label, version, _, prio = sent[-1]
    assert kind == "tiles" and "mesh/mesh.glb" in names and version == server.TILES_SCRIPT and prio == server.PRIO_GROUPING, sent[-1]
    assert "tiles" in pullwork.LASTING and sames["tiles"]["fingerprint"], "taken up after a restart"
    rec = tiles_mod.current(d / "mesh.glb")
    assert rec and rec["nodes"] and server.tiles_wanted("eeeeeeeeeeee") is None, rec     # (one tile: test_tiles.py has more)
    assert server.mesh_version("eeeeeeeeeeee", "full", "mesh.glb") != v0, "its tiles come under a new version"
    info = server.pack_info({"id": "eeeeeeeeeeee", "texture": "full", "filename": "mesh.glb"})
    assert info["tiles"]["tiles"] == len(rec["nodes"]) and info["tiles"]["bytes"] > 0, info
    assert "tiles" not in server.pack_info({"id": "bbbbbbbbbbbb", "texture": "full", "filename": "mesh.glb"})
    # its stray pieces, as labelled faces: each tile's in its own order
    labels = np.arange(128, dtype="<u2") % 3
    (d / server.meshclean.FACES_FILE).write_bytes(labels.tobytes())
    (d / server.meshclean.JSON_FILE).write_text(json.dumps({"faces": 128, "label_bytes": 2, "pieces": [], "removed": [2], "automatic": [2], "primitives": []}))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/meshes/eeeeeeeeeeee/tiles/"
    got = json.loads(urllib.request.urlopen(url + "tiles.json").read())
    assert got["nodes"] == rec["nodes"]
    leaf = next(n for n in rec["nodes"] if not n["children"])
    origin = np.frombuffer((d / "tiles" / f"t{leaf['id']}.faces.bin").read_bytes(), "<u4")
    assert urllib.request.urlopen(url + f"t{leaf['id']}.labels").read() == labels[origin].tobytes()
    # asked for by the cleanup's stamp, kept for good only while that's the cleanup's (a change made since: not)
    stamp = server.cleanup_stamp(d)
    with urllib.request.urlopen(url + f"t{leaf['id']}.labels?c={stamp}") as r:
        assert "immutable" in r.headers["Cache-Control"] and r.read() == labels[origin].tobytes()
    with urllib.request.urlopen(url + f"t{leaf['id']}.labels?c=0123456789ab") as r:
        assert r.headers["Cache-Control"] == "no-cache", r.headers["Cache-Control"]
    assert urllib.request.urlopen(url + f"t{leaf['id']}.glb").read()[:4] == b"glTF"
    # a kept-back mesh's (a gym's capture, an upload of no area): served as its GLB is, without the page's token, kept
    # only by the browser that asked (private, not Cloudflare), for good where asked for by its stamp, as the page keeps
    # them on the device (refused before, every one had no tiles: Dec 10)
    real = server.withheld_meshes
    server.withheld_meshes = lambda: {"eeeeeeeeeeee": ("someone", "owner")}
    try:
        with urllib.request.urlopen(url + "tiles.json") as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "private, no-cache", r.headers["Cache-Control"]
        with urllib.request.urlopen(url + f"t{leaf['id']}.labels?c={stamp}") as r:
            cc = r.headers["Cache-Control"]
            assert cc.startswith("private,") and "immutable" in cc and "no-store" not in cc, cc
    finally:
        server.withheld_meshes = real
    for bad in ("../mesh.glb", "t0.json", "x.glb", "t0.jpg"):
        try:
            urllib.request.urlopen(url + bad)
            raise AssertionError(f"{bad} was served")
        except urllib.error.HTTPError as e:
            assert e.code in (400, 404), (bad, e.code)
    httpd.shutdown()
    # the mesh changed: tiles not current, wanted again
    os.utime(d / "mesh.glb", (5, 5))
    assert tiles_mod.current(d / "mesh.glb") is None and server.tiles_wanted("eeeeeeeeeeee") and not (server.pack_info({"id": "eeeeeeeeeeee", "texture": "full", "filename": "mesh.glb"}) or {}).get("tiles")
    tiles_mod.wanted = was
    print("tiles OK")
else:
    print("tiles: skipped")

# a machine takes no names but plain ones, nor pictures of anything but a site
for kind, args in (("pack", {"glb": "../x.glb", "textures": [], "look": {}, "keep": [], "preview": 0, "middle": 0}), ("thumb", {"url": "file:///etc/passwd"})):
    job = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (job / "mesh").mkdir()
    (job / "task.json").write_text(json.dumps(args))
    r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(job), "--task", kind], capture_output=True, text=True)
    assert r.returncode == 1 and "FAILED" in r.stdout, r
d1, d2 = (ROOT / f for f in ("Dockerfile", "deploy/worker-cpu.Dockerfile"))
assert all("playwright-core-1.48.2" in f.read_text() and "nodejs" in f.read_text() for f in (d1, d2)) and "THUMBS=0" not in (ROOT / "deploy/build.sh").read_text()
print("ALL COPIES JOB TESTS PASSED")
