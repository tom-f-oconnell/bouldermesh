#!/usr/bin/env python3
"""Backups: the server's safe copies of its databases, and deploy/backup.sh copying a server's checkout here (from a
local folder standing in for the server): what it takes and leaves, the databases kept by night, and what a later copy
replaced or deleted kept aside. Offline; needs rsync.

    python3 tests/test_backup.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="bouldermesh-backup-"))
checkout = TMP / "server-checkout"
os.environ["DATA_DIR"] = str(checkout / "data")
sys.path.insert(0, str(ROOT / "backend"))
import server  # noqa: E402

if not shutil.which("rsync"):
    print("rsync not installed: skipping")
    sys.exit(0)
try:
    server.init_db()
    server.q("INSERT INTO projects(id,name,created,kind,status) VALUES('aaaaaaaaaaaa','x',0,'harvest','done')", write=True)
    made = server.snapshot_databases()
    assert {p.name for p in made} >= {"bouldermesh.sqlite.backup", "volunteers.sqlite.backup", "machines.sqlite.backup",
                                      "accounts.sqlite.backup"}, made
    rel = server.DATA / "cache" / "relevance.sqlite"      # the filter's cache too
    rel.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(rel).execute("CREATE TABLE IF NOT EXISTS t(x)").connection.close()
    assert "relevance.sqlite.backup" in {p.name for p in server.snapshot_databases()}
    (server.SNAPSHOTS / "relevance.sqlite.backup").unlink()
    snap = sqlite3.connect(server.SNAPSHOTS / "bouldermesh.sqlite.backup")
    assert snap.execute("SELECT name FROM projects").fetchall() == [("x",)] and oct((server.SNAPSHOTS / "bouldermesh.sqlite.backup").stat().st_mode)[-3:] == "600"
    snap.close()
    before = (server.SNAPSHOTS / "bouldermesh.sqlite.backup").stat().st_mtime_ns
    time.sleep(0.05)
    server.snapshot_databases()
    assert (server.SNAPSHOTS / "bouldermesh.sqlite.backup").stat().st_mtime_ns == before, "unchanged: not copied again"
    server.q("UPDATE projects SET name='y' WHERE id='aaaaaaaaaaaa'", write=True)
    server.snapshot_databases()
    snap = sqlite3.connect(server.SNAPSHOTS / "bouldermesh.sqlite.backup")
    assert snap.execute("SELECT name FROM projects").fetchall() == [("y",)], "changed: copied again"
    snap.close()
    (server.SNAPSHOTS / "relevance.sqlite.backup").unlink()
    print("snapshots OK")

    data = checkout / "data"
    for rel, body in (("meshes/m1/mesh.glb", b"glb"), ("meshes/m2/mesh.glb", b"glb2"), ("projects/aaaaaaaaaaaa/photos/p.jpg", b"jpg"),
                      ("meshes/m1/packed/mesh.full.glb", b"packed"), ("meshes/m1/permitted/packed/mesh.json", b"{}"),
                      ("meshes/m1/smaller/t-2048.jpg", b"jpg"), ("meshes/abcdef012345/texture-before/mesh.glb", b"earlier"),
                      ("projects/aaaaaaaaaaaa/rejected/r.jpg", b"rej"), ("projects/aaaaaaaaaaaa/work/big.bin", b"work"),
                      ("projects/aaaaaaaaaaaa/sources.json", b"{}"), ("cache/videos/vvvvvvvvvvv.mp4", b"video"),
                      ("cache/http/page", b"html"), ("cache/http-kept/ab/photo", b"jpg"), ("cache/models/w.pt", b"weights"), ("uploads/u.part", b"up"),
                      ("cache/terrain/0123456789abcdef.bin", b"heights"), ("cache/terrarium/10/176/398.png", b"png"),
                      ("compute/jobs/j.in.tar", b"tar"), ("compute/bm-beta-abc123/v.mp4", b"staged"), ("compute/server_id", b"0123abcd"), ("bouldermesh.sqlite-wal", b"wal"), ("mesh-views.jsonl", b"{}\n")):
        (data / rel).parent.mkdir(parents=True, exist_ok=True)
        (data / rel).write_bytes(body)
    (checkout / ".env").write_text("EDIT_TOKEN=secret\n")
    (checkout / "debug" / "capture" / "abc").mkdir(parents=True)      # the owner's phone's debug files, beside data/
    (checkout / "debug" / "capture" / "abc" / "trace.jsonl").write_text("{}\n")
    (checkout / "backend").mkdir()
    (checkout / "backend" / "server.py").write_text("code")
    dest = TMP / "backups"
    env = {**os.environ, "BACKUP_DIR": str(dest), "BACKUP_HANDSHAKE_KEY": str(TMP / "no-handshake-key")}   # not this machine's own
    run = lambda: subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(checkout)], env=env, capture_output=True, text=True)  # noqa: E731
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    got = {str(p.relative_to(dest / "current")) for p in (dest / "current").rglob("*") if p.is_file()}
    assert got == {".env", "debug/capture/abc/trace.jsonl", "data/meshes/m1/mesh.glb", "data/meshes/m2/mesh.glb", "data/projects/aaaaaaaaaaaa/photos/p.jpg",
                   "data/meshes/abcdef012345/texture-before/mesh.glb",
                   "data/projects/aaaaaaaaaaaa/rejected/r.jpg", "data/projects/aaaaaaaaaaaa/sources.json", "data/cache/videos/vvvvvvvvvvv.mp4",
                   "data/cache/http/page", "data/cache/http-kept/ab/photo", "data/mesh-views.jsonl", "data/compute/server_id", "data/snapshots/bouldermesh.sqlite.backup", "data/snapshots/volunteers.sqlite.backup",
                   "data/snapshots/machines.sqlite.backup", "data/snapshots/accounts.sqlite.backup"}, sorted(got)
    nights = list((dest / "db").iterdir())
    assert len(nights) == 1 and {p.name for p in nights[0].iterdir()} >= {"bouldermesh.sqlite.backup"}
    assert oct(dest.stat().st_mode)[-3:] == "700" and (dest / "last-ok").exists()

    # the next night: a mesh deleted and a photo replaced on the server; the copy follows, keeping what it had aside
    shutil.rmtree(data / "meshes" / "m2")
    (data / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg").write_bytes(b"jpg, again")
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (dest / "current" / "data" / "meshes" / "m2").exists()
    # what can't easily be had again (a deleted mesh, a replaced photo) is moved into archive/, kept for good; and a photo
    # the filter moved into rejected/, which the copy keeps as that, isn't kept twice
    archived = {str(p.relative_to(dest / "archive")) for p in (dest / "archive").rglob("*") if p.is_file()}
    assert {"data/meshes/m2/mesh.glb", "data/projects/aaaaaaaaaaaa/photos/p.jpg"} <= archived, archived
    assert (dest / "archive" / "data/projects/aaaaaaaaaaaa/photos/p.jpg").read_bytes() == b"jpg"
    (data / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg").write_bytes(b"jpg, a third")
    (data / "projects" / "aaaaaaaaaaaa" / "photos" / "q.jpg").write_bytes(b"q")
    r = run()
    (data / "projects" / "aaaaaaaaaaaa" / "photos" / "q.jpg").rename(data / "projects" / "aaaaaaaaaaaa" / "rejected" / "Off_q.jpg")
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    kept = {p.name: p.read_bytes() for p in (dest / "archive" / "data/projects/aaaaaaaaaaaa/photos").iterdir()}
    assert kept["p.jpg"] == b"jpg" and any(n.startswith("p.jpg.~") and b == b"jpg, again" for n, b in kept.items()), kept
    assert "q.jpg" not in kept, "rejected: kept as that, in current/"
    # set aside again and again the same day (Back up now, or a second copy): each is kept; and a photo whose name only
    # ends as a rejected one's does isn't taken for it
    photo = data / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg"
    (photo.parent / "z.jpg").write_bytes(b"z")
    (photo.parents[1] / "rejected" / "Off_IMG_z.jpg").write_bytes(b"another")
    for text in (b"jpg, a fourth", b"jpg, the fifth"):
        photo.write_bytes(text)
        r = run()
        assert r.returncode == 0, r.stdout + r.stderr
        (photo.parent / "z.jpg").unlink(missing_ok=True)
    kept = {p.name: p.read_bytes() for p in (dest / "archive" / "data/projects/aaaaaaaaaaaa/photos").iterdir()}
    assert {b"jpg", b"jpg, again", b"jpg, a third", b"jpg, a fourth"} == {b for n, b in kept.items() if n.startswith("p.jpg")}, kept
    assert kept.get("z.jpg") == b"z", kept
    print("backup.sh OK")

    # through SSH as the public server takes the backup key: rsync's command forced to rrsync -ro, rooted at the checkout
    if shutil.which("rrsync"):
        fake_ssh = TMP / "fake-ssh"
        fake_ssh.write_text(f"""#!/bin/sh
# ssh [options] host command...: the host's forced command, rrsync -ro {checkout}, given the command asked for
while [ "$1" != rsync ]; do shift; done
SSH_ORIGINAL_COMMAND="$*" exec rrsync -ro {checkout}
""")
        fake_ssh.chmod(0o755)
        shutil.rmtree(dest)
        r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), "tom@server.example:"], env={**env, "BACKUP_SSH": str(fake_ssh)},
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        assert (dest / "current" / ".env").exists() and (dest / "current" / "data" / "meshes" / "m1" / "mesh.glb").exists()
        assert not (dest / "current" / "backend").exists() and (dest / "current" / "data" / "cache" / "http-kept" / "ab" / "photo").exists()
        print("through rrsync OK")
    else:
        print("rrsync not installed: skipping the forced command")
    # a source with no data/, as the home folder is when a key without the restriction logs in: a failure, not a backup
    # (as through a connection ssh shared with a deploy, Nov 12, 2026): found before anything here is touched
    (TMP / "home").mkdir()
    before = sorted(p.relative_to(dest) for p in (dest / "current").rglob("*"))
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(TMP / "home")], env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "no data/ at" in r.stderr and "nothing copied" in r.stderr, r.stdout + r.stderr
    assert sorted(p.relative_to(dest) for p in (dest / "current").rglob("*")) == before, "current/ left as it was"
    print("nothing to copy OK")
    # into a Storage Box's mount (BACKUP_MOUNT) that isn't mounted: nothing copied onto the disk under it
    (TMP / "box").mkdir()
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(checkout)],
                       env={**env, "BACKUP_MOUNT": str(TMP / "box"), "BACKUP_DIR": str(TMP / "box" / "backups")}, capture_output=True, text=True)
    assert r.returncode == 1 and "isn't mounted" in r.stderr and not any((TMP / "box").iterdir()), r.stdout + r.stderr
    print("unmounted box OK")

    # offloading's handshake (deploy/backup-handshake.py, here run directly): what the server offloaded is kept here,
    # whatever the server's copy does; a good copy says when it began; and what's wanted back is sent back
    import time
    shake = f"{sys.executable} {ROOT / 'deploy' / 'backup-handshake.py'}"
    henv = {**env, "BACKUP_HANDSHAKE": shake, "BOULDERMESH_DATA": str(data)}
    (data / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg").write_bytes(b"jpg, kept")
    r = run()
    assert r.returncode == 0 and "no handshake key" in r.stdout, r.stdout + r.stderr
    assert not (data / "backed-up").exists(), "no handshake, no word of the copy"
    (data / "offload.list").write_text("projects/aaaaaaaaaaaa/photos\ncache/videos/vvvvvvvvvvv.mp4\n../../etc/passwd\n"
                                       "meshes/abcdef012345/texture-before\n")
    (data / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg").unlink()     # offloaded on the server
    (data / "cache" / "videos" / "vvvvvvvvvvv.mp4").unlink()
    (data / "meshes" / "abcdef012345" / "texture-before" / "mesh.glb").unlink()     # a folder of a mesh's: its files listed
    (data / "meshes" / "m1" / "mesh.glb").unlink()                          # deleted, not offloaded
    (data / "offload-sample.list").write_text("cache/videos/vvvvvvvvvvv.mp4\nprojects/aaaaaaaaaaaa/photos/../../x\n")
    old = dest / "db" / "2026-01-02"     # a night whose changed/ has gone (30 days) before its databases (a year)
    old.mkdir()
    (old / "bouldermesh.sqlite.backup").write_bytes(b"db")
    began = time.time()
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(checkout)], env=henv, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    cur = dest / "current" / "data"
    # and a manifest of what it holds of what was offloaded, with the SHA-1s of the sample asked for
    import hashlib
    import offload
    got = offload.read_manifest((data / "backup-manifest.txt").read_text())
    assert got and set(got["files"]) == {"projects/aaaaaaaaaaaa/photos/p.jpg", "cache/videos/vvvvvvvvvvv.mp4",
                                         "meshes/abcdef012345/texture-before/mesh.glb"}, got
    assert (cur / "meshes" / "abcdef012345" / "texture-before" / "mesh.glb").read_bytes() == b"earlier"
    assert got["files"]["projects/aaaaaaaaaaaa/photos/p.jpg"][0] == len(b"jpg, kept") and began - 2 <= got["began"] <= time.time()
    assert got["sha1"] == {"cache/videos/vvvvvvvvvvv.mp4": hashlib.sha1(b"video").hexdigest()}, got["sha1"]
    assert (cur / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg").read_bytes() == b"jpg, kept" and (cur / "cache" / "videos" / "vvvvvvvvvvv.mp4").exists()
    assert not (cur / "meshes" / "m1" / "mesh.glb").exists(), "what wasn't offloaded follows the server, as before"
    assert began - 2 <= float((data / "backed-up").read_text()) <= time.time(), "when the copy began"
    # and how it went, for the admin page: its size here, and what's kept by night
    import json
    rep = json.loads((data / "backup-report.json").read_text())
    assert rep["status"] == "ok" and rep["why"] == "" and began - 2 <= rep["began"] <= rep["ended"] <= time.time() and rep["bytes"] > 0, rep
    assert rep["kept"] and all(set(k) == {"day", "db", "changed"} for k in rep["kept"]) and rep["received"] >= rep["ended"], rep
    was = next(k for k in rep["kept"] if k["day"] == "2026-01-02")
    assert was["changed"] == 0 and was["db"] > 0, was
    assert rep["disk_free"] > 0 and rep["disk_warn"] == 200 * 2**30 and rep["disk_urgent"] == 50 * 2**30 and isinstance(rep["archive"], int), rep
    # one that fails says why
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(TMP / "home")], env=henv, capture_output=True, text=True)
    assert r.returncode == 1, r.stdout + r.stderr
    rep = json.loads((data / "backup-report.json").read_text())
    assert rep["status"] == "failed" and rep["why"].startswith("no data/ at "), rep
    st = server.backup_state()      # the admin page's: the last good copy, and the latest try, which failed
    assert st["confirmed"] == float((data / "backed-up").read_text()) and st["report"]["status"] == "failed" and st["stale_hours"] == 36, st
    (data / "offload-wanted.list").write_text("projects/aaaaaaaaaaaa/photos\nmeshes/m1/mesh.glb\n")
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), "--restore-only", str(checkout)], env=henv, capture_output=True, text=True)
    assert r.returncode == 0 and "restored 1 file(s)" in r.stdout, r.stdout + r.stderr
    assert (data / "restore-inbox" / "projects" / "aaaaaaaaaaaa" / "photos" / "p.jpg").read_bytes() == b"jpg, kept"
    # videos the server deleted before it kept them all, in archive/: listed for it each run, and sent back from there
    av = dest / "archive" / "data" / "cache" / "videos"
    av.mkdir(parents=True, exist_ok=True)
    (av / "aaaaaaaaaaa.mp4").write_bytes(b"old video")
    (av / "aaaaaaaaaaa.json").write_text("{}")
    (av / "aaaaaaaaaaa.mp4.~2026-11-01~").write_bytes(b"older")
    wanted_was = (data / "offload-wanted.list").read_text()
    (data / "offload-wanted.list").write_text("cache/videos/aaaaaaaaaaa.mp4\ncache/videos/aaaaaaaaaaa.json\n")
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), "--restore-only", str(checkout)], env=henv, capture_output=True, text=True)
    assert r.returncode == 0 and "restored 2 file(s)" in r.stdout, r.stdout + r.stderr
    listed = sorted(line.split("\t")[2] for line in (data / "backup-archived.txt").read_text().splitlines())
    assert listed == ["cache/videos/aaaaaaaaaaa.json", "cache/videos/aaaaaaaaaaa.mp4"], listed
    assert (data / "restore-inbox" / "cache" / "videos" / "aaaaaaaaaaa.mp4").read_bytes() == b"old video"
    (data / "offload-wanted.list").write_text(wanted_was)
    # Back up now: the server asks (admin_backup_now()), the frequent run sees it through the handshake and makes a whole
    # copy at once, whose report answers it; asked again while one runs, the second leaves it to the first
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), "--restore-only", str(checkout)], env=henv, capture_output=True, text=True)
    assert r.returncode == 0 and "backing up now" not in r.stdout, "not asked: only what's wanted back"
    server.DATA, data_was = data, server.DATA
    try:
        assert "asked" in server.admin_backup_now({})["result"] and server.backup_state()["asked"] >= time.time() - 5
    finally:
        server.DATA = data_was
    time.sleep(1.1)     # the copy begins after it was asked, as it would
    r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), "--restore-only", str(checkout)], env=henv, capture_output=True, text=True)
    assert r.returncode == 0 and "backing up now" in r.stdout and "backed up" in r.stdout, r.stdout + r.stderr
    assert not (data / "backup-asked").exists(), "answered by its report"
    assert json.loads((data / "backup-report.json").read_text())["status"] == "ok"
    import fcntl
    with open(dest / ".backup.lock", "w") as lock:     # one running: another whole copy leaves it to that one
        fcntl.flock(lock, fcntl.LOCK_EX)
        r = subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(checkout)], env=henv, capture_output=True, text=True)
    assert r.returncode == 0 and "running already" in r.stdout, r.stdout + r.stderr
    assert json.loads((data / "backup-report.json").read_text())["status"] == "ok", "no failure reported for it"
    hs = lambda *a, stdin=None: subprocess.run([sys.executable, str(ROOT / "deploy" / "backup-handshake.py"), *a],  # noqa: E731
                                               env={**os.environ, "BOULDERMESH_DATA": str(data)}, input=stdin, capture_output=True)
    assert hs("backed-up", "soon").returncode and hs("backed-up", str(int(time.time()) + 3600)).returncode, "nonsense refused"
    assert hs("rm", "-rf", "/").returncode and hs("wanted").stdout.decode().split() == ["projects/aaaaaaaaaaaa/photos"], "only valid paths"
    assert hs("report", stdin=b"[1]").returncode and hs("report", stdin=b'{"status": "fine"}').returncode, "not a report"
    assert hs("report", stdin=b'{"status": "ok", "x": "' + b"y" * 70000 + b'"}').returncode, "too long"
    kept = (data / "backup-manifest.txt").read_bytes()
    for bad in (b"began 1794500000\nf\t1\t2\tprojects/aaaaaaaaaaaa/photos/p.jpg\nend 2\n",      # not whole
                b"began 1794500000\nf\t1\t2\t/etc/passwd\nend 1\n", b"nonsense\n"):
        assert hs("manifest", stdin=bad).returncode, bad
    assert (data / "backup-manifest.txt").read_bytes() == kept, "kept whole or not at all"
    assert hs("sample").stdout.decode().split() == ["cache/videos/vvvvvvvvvvv.mp4"], "only valid files"
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name in ("projects/aaaaaaaaaaaa/photos/q.jpg", "projects/bbbbbbbbbbbb/photos/x.jpg", "projects/aaaaaaaaaaaa/photos/../../../x"):
            info = tarfile.TarInfo(name)
            info.size = 3
            t.addfile(info, io.BytesIO(b"abc"))
    r = hs("restore", stdin=buf.getvalue())
    assert r.returncode == 0 and b"restored 1 file(s)" in r.stdout, r
    assert not (data / "restore-inbox" / "projects" / "bbbbbbbbbbbb").exists() and not (data / "x").exists(), "only what's wanted"
    print("offloading's handshake OK")

    # files that go on the server while they're copied (rsync's exit 24, as a job's staged video did on Nov 13, 2026): the
    # copy goes once more; what's kept and went both times is named in a good night's report; any other error stops it
    real = shutil.which("rsync")
    shim = TMP / "bin"
    shim.mkdir()
    (shim / "rsync").write_text(f"""#!/bin/sh
# rsync, but the night's main copy (the one with --backup-dir) says a file went, as FAKE_VANISH asks
case "$*" in *--backup-dir*) ;; *) exec {real} "$@" ;; esac
echo x >> {TMP}/copies
case "$FAKE_VANISH" in
    error) echo "rsync error: some files/attrs were not transferred (code 23)" >&2; exit 23 ;;
    partway) {real} "$@"; echo "rsync error: error in rsync protocol data stream (code 12)" >&2; exit 12 ;;
esac
{real} "$@" || exit $?
case "$FAKE_VANISH" in
    once) [ "$(wc -l < {TMP}/copies)" -gt 1 ] && exit 0
          echo 'file has vanished: "{data}/compute/bm-beta-zzz/v.mp4"' >&2; exit 24 ;;
    kept) echo 'file has vanished: "{data}/meshes/m9/mesh.glb"' >&2
          echo 'file has vanished: "{data}/mesh-views.jsonl"' >&2; exit 24 ;;
esac
""")
    (shim / "rsync").chmod(0o755)
    venv = {**henv, "PATH": f"{shim}:{os.environ['PATH']}"}
    night = lambda mode: subprocess.run(["sh", str(ROOT / "deploy" / "backup.sh"), str(checkout)],  # noqa: E731
                                        env={**venv, "FAKE_VANISH": mode}, capture_output=True, text=True)
    copies = lambda: len((TMP / "copies").read_text().split()) if (TMP / "copies").exists() else 0  # noqa: E731
    r = night("once")
    assert r.returncode == 0 and copies() == 2 and "copying again" in r.stderr, r.stdout + r.stderr
    rep = json.loads((data / "backup-report.json").read_text())
    assert rep["status"] == "ok" and rep["why"] == "", "a staged file that went, then nothing: a good night, nothing to say"
    (TMP / "copies").unlink()
    r = night("kept")
    assert r.returncode == 0 and copies() == 2, r.stdout + r.stderr
    rep = json.loads((data / "backup-report.json").read_text())
    assert rep["status"] == "ok" and rep["why"].startswith("1 kept file(s) went") and "data/meshes/m9/mesh.glb" in rep["why"], rep
    assert "mesh-views" not in rep["why"], "only what's kept is named"
    (TMP / "copies").unlink()
    before = (data / "backed-up").read_text()
    r = night("error")
    assert r.returncode == 1 and copies() == 1, r.stdout + r.stderr
    rep = json.loads((data / "backup-report.json").read_text())
    assert rep["status"] == "failed" and "rsync exit 23" in rep["why"] and "(code 23)" in rep["why"], rep
    assert (data / "backed-up").read_text() == before, "a failed night says nothing of a good copy"
    print("files going during the copy OK")

    # a night that stops after it set files aside: the next good one archives them too, and nothing goes by age before that
    photos, videos = data / "projects" / "aaaaaaaaaaaa" / "photos", data / "cache" / "videos"
    kept_photos, kept_videos = dest / "archive" / "data" / photos.relative_to(data), dest / "archive" / "data" / "cache" / "videos"
    (data / "offload.list").unlink()
    photos.mkdir(exist_ok=True)
    (photos / "s.jpg").write_bytes(b"s")
    (videos / "sssssssssss.mp4").write_bytes(b"s video")
    (shim / "python3").write_text(f"""#!/bin/sh
# python3, but backup-archive.py fails for the night FAKE_UNARCHIVED names
case "$*" in *"backup-archive.py $BACKUP_DIR $FAKE_UNARCHIVED") exit 1 ;; esac
exec {sys.executable} "$@"
""")
    (shim / "python3").chmod(0o755)
    # days are told apart by the time zone: two that are always a day apart
    first, second = {"TZ": "AAA24"}, {"TZ": "UTC0"}
    day1, day2 = (subprocess.run(["date", "+%F"], env={**os.environ, **tz}, capture_output=True, text=True).stdout.strip() for tz in (first, second))
    late = lambda tz, mode="", unarchived="none": subprocess.run(  # noqa: E731
        ["sh", str(ROOT / "deploy" / "backup.sh"), str(checkout)], capture_output=True, text=True,
        env={**venv, **tz, "FAKE_VANISH": mode, "FAKE_UNARCHIVED": unarchived})
    owed = lambda: sorted(p.name for p in (dest / "to-archive").iterdir())  # noqa: E731
    r = late(first)
    assert r.returncode == 0 and owed() == [], r.stdout + r.stderr
    (photos / "s.jpg").unlink()
    (videos / "sssssssssss.mp4").unlink()
    r = late(first, "partway")
    aside = dest / "changed" / day1 / "data" / "cache" / "videos" / "sssssssssss.mp4"
    assert r.returncode == 1 and aside.exists() and not (kept_videos / "sssssssssss.mp4").exists() and owed() == [day1], r.stdout + r.stderr
    long_ago = time.time() - 40 * 86400
    os.utime(dest / "changed" / day1, (long_ago, long_ago))
    r = late(second, unarchived=day1)       # its archiving fails: it stays, though older than changed/ is kept
    assert r.returncode == 0 and f"set aside on {day1}" in r.stderr and aside.exists() and owed() == [day1], r.stdout + r.stderr
    r = late(second)
    assert r.returncode == 0 and owed() == [], r.stdout + r.stderr
    assert (kept_videos / "sssssssssss.mp4").read_bytes() == b"s video" and (kept_photos / "s.jpg").read_bytes() == b"s"
    assert not (dest / "changed" / day1).exists(), "archived, so what's left of it goes by age"
    # nights that stopped before to-archive/ was kept: those with no databases, not those already archived
    (dest / "to-archive").rmdir()
    for day, name in (("2026-01-02", "left.jpg"), ("2026-01-03", "stopped.jpg")):
        (dest / "changed" / day / "data" / photos.relative_to(data)).mkdir(parents=True)
        (dest / "changed" / day / "data" / photos.relative_to(data) / name).write_bytes(b"x")
    r = late(second)
    assert r.returncode == 0 and owed() == [], r.stdout + r.stderr
    assert (kept_photos / "stopped.jpg").exists() and not (kept_photos / "left.jpg").exists()
    print("nights that stopped partway OK")
    print("ALL BACKUP TESTS PASSED")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
