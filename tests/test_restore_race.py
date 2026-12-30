#!/usr/bin/env python3
"""A project's photos the backup sends back while the handshake is still unpacking them: nothing in the inbox is taken
until it's done (offload.WRITING), and what an earlier take left as <name>.part is mended from the backup's manifest
(offload.mend_parts()). Until Dec 2, 2026 such a photo was lost, and a machine's OpenMVS stopped for its missing mask.
Offline.

    python3 tests/test_restore_race.py
"""
from __future__ import annotations

import fcntl
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-restorerace-")
os.environ["DATA_DIR"] = tmp

import server  # noqa: E402

try:
    server.init_db()
    D, off = server.DATA, server.offload_mod
    path = "projects/abcdef123456/photos"
    (D / path).mkdir(parents=True)
    server.q("INSERT INTO offloads(path, kind, ref, bytes, marked, done, wanted) VALUES(?, 'photos', 'abcdef123456', 10, 1, 2, 3)",
             path, write=True)
    inbox = D / off.INBOX / path
    inbox.mkdir(parents=True)
    (inbox / "a.jpg").write_bytes(b"aaaa")
    (inbox / "b.jpg.part").write_bytes(b"bb")      # still being written
    (D / off.INBOX / off.WRITING).touch()
    assert off.take_restores(D, server.q, print) == [] and (inbox / "a.jpg").exists(), "nothing taken while it's writing"
    (inbox / "b.jpg.part").replace(inbox / "b.jpg")
    (D / off.INBOX / off.WRITING).unlink()
    assert off.take_restores(D, server.q, print) == [path]
    assert sorted(f.name for f in (D / path).iterdir()) == ["a.jpg", "b.jpg"]
    print("waits for the handshake OK")

    # a folder that came back without all its files (the sending cut short: in the middle of one, or after some): what came
    # is put back, and it's still wanted, so that all of it is sent again
    server.q("INSERT INTO offloads(path, kind, ref, bytes, marked, done, wanted) VALUES(?, 'photos', 'abcdef123456', 10, 1, 2, 3)",
             path, write=True)
    for n in ("a.jpg", "b.jpg", "e.jpg"):
        server.q("INSERT INTO offload_files(path, file, bytes, mtime) VALUES(?,?,4,1)", path, f"{path}/{n}", write=True)
    for came in (("a.jpg", "e.jpg.part"), ("a.jpg",)):
        inbox.mkdir(parents=True)
        for n in came:
            (inbox / n).write_bytes(b"aaaa")
        said = []
        assert off.take_restores(D, server.q, said.append) == [] and "without 1 of its files" in said[0], said
        assert server.q("SELECT wanted FROM offloads WHERE path=?", path, one=True)["wanted"] == 3, "still asked for"
    inbox.mkdir(parents=True)
    (inbox / "e.jpg").write_bytes(b"eeee")
    assert off.take_restores(D, server.q, print) == [path] and not server.q("SELECT 1 FROM offloads WHERE path=?", path)
    (D / path / "e.jpg").unlink()
    print("cut short, asked for again OK")

    # two sendings at once (the night's copy, and the restore every few minutes) take turns, and the server takes nothing
    # meanwhile
    (D / off.WANTED).write_text(path + "\n")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo(f"{path}/f.jpg")
        info.size = 4
        t.addfile(info, io.BytesIO(b"ffff"))
    held = os.open(D / off.INBOX, os.O_RDONLY)
    fcntl.flock(held, fcntl.LOCK_EX)
    p = subprocess.Popen([sys.executable, str(ROOT / "deploy" / "backup-handshake.py"), "restore"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, env={**os.environ, "BOULDERMESH_DATA": str(D)})
    p.stdin.write(buf.getvalue())
    p.stdin.close()
    time.sleep(1)
    assert p.poll() is None and not (inbox / "f.jpg").exists(), "waits for the one before"
    assert off.take_restores(D, server.q, print) == []
    os.close(held)
    assert p.wait(30) == 0 and (inbox / "f.jpg").read_bytes() == b"ffff" and not (D / off.INBOX / off.WRITING).exists()
    shutil.rmtree(inbox)
    print("one at a time OK")

    # a stale WRITING (a handshake that died) is passed over and removed
    stale = time.time() - off.WRITING_STALE - 10
    (D / off.INBOX).mkdir(exist_ok=True)
    (D / off.INBOX / off.WRITING).touch()
    os.utime(D / off.INBOX / off.WRITING, (stale, stale))
    off.take_restores(D, server.q, print)
    assert not (D / off.INBOX / off.WRITING).exists()
    print("stale marker OK")

    # what was left half-named before: mended where the manifest says it's whole, else set aside
    (D / path / "c.jpg.part").write_bytes(b"cccc")
    (D / path / "d.jpg.part").write_bytes(b"dd")
    (D / path / "a.jpg.part").write_bytes(b"aa")
    for f in (D / path).glob("*.part"):
        os.utime(f, (stale, stale))
    (D / off.MANIFEST).write_text(f"began 1\nf\t4\t1700000000.0\t{path}/c.jpg\nf\t9\t1700000000.0\t{path}/d.jpg\nend 2\n")
    got = off.mend_parts(D, print)
    assert (got["mended"], got["dropped"], got["aside"]) == ([f"{path}/c.jpg"], [f"{path}/a.jpg"], [f"{path}/d.jpg"]), got
    assert (D / path / "c.jpg").stat().st_mtime == 1700000000.0 and not list((D / path).glob("*.part"))
    assert (D / "projects/abcdef123456" / off.SET_ASIDE / "photos" / "d.jpg.part").read_bytes() == b"dd", "kept, out of the way"
    assert (D / path / "a.jpg").read_bytes() == b"aaaa", "the whole one kept"
    print("mended OK")

    # what the backup sent that nothing wants any more: removed after a day where the manifest or this server has it
    v = D / off.INBOX / "cache/videos"
    v.mkdir(parents=True)
    for n in ("held.mp4", "here.mp4", "unique.mp4", "new.mp4"):
        (v / n).write_bytes(b"v")
    (D / "cache/videos").mkdir(parents=True)
    (D / "cache/videos/here.mp4").write_bytes(b"v")
    (D / off.MANIFEST).write_text("began 1\nf\t1\t1700000000.0\tcache/videos/held.mp4\nf\t1\t1700000000.0\tcache/videos/new.mp4\nend 2\n")
    assert off.take_restores(D, server.q, print) == [] and len(list(v.iterdir())) == 4, "not before a day"
    off.UNWANTED_AFTER = -1.0
    (v / "new.mp4").unlink()
    assert sorted(off.drop_unwanted(D, D / off.INBOX, print)) == ["cache/videos/held.mp4", "cache/videos/here.mp4"]
    assert [f.name for f in v.iterdir()] == ["unique.mp4"], "one held nowhere else stays"
    print("unwanted OK")
    print("ALL RESTORE RACE TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
