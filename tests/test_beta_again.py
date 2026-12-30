#!/usr/bin/env python3
"""Looking again at videos whose beta was found as videos were looked at before (server.beta_again_step(),
beta.find()'s again): which are queued and in what order, each keeping the beta it has until what's found now replaces
it, those in the backup asked back only as there's room and waited for, and what can't be had left as it is. The looks
at videos, the cache and the backup are stubs; offline.

    python3 tests/test_beta_again.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-again-"))
os.environ["DATA_DIR"] = str(tmp)

import server  # noqa: E402

beta = server.beta_mod
server.init_db()
(server.DATA / "compute").mkdir(parents=True, exist_ok=True)
(server.PROJECTS / "p" / "photos").mkdir(parents=True)
A, B, C, D, E = (f"https://www.youtube.com/watch?v={x * 11}" for x in "abcde")
here = {A: tmp / "a.mp4"}
(tmp / "a.mp4").write_bytes(b"video")
server.youtube_mod.cached = lambda u: here.get(u)
server.youtube_mod.via = "volunteers"       # as the public server: it fetches no video itself
old = lambda url, n=1: {"url": url, "tag": url[-2:], "status": "done", "holds": [{"id": k, "p": [0, k, 0]} for k in range(n)], "frames": 120}  # noqa: E731
new = lambda url: {**old(url, 3), "who": beta.WHO_VERSION, "seconds": 60.0}  # noqa: E731


def mesh(mid: str, videos: list[dict], created: float, **more) -> pathlib.Path:
    d = server.MESHES / mid
    d.mkdir(parents=True)
    server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mid, mid, "mesh.glb", "project:p", created,
             server.MESH_RULES, write=True)
    beta.save(d, {"status": "done", "videos": videos, "finished": created, **more})
    return d


placed: dict[str, list[str]] = {}
server.beta_mod.videos = lambda mesh_dir: {u: {"tag": u[-2:], "title": None, "uploader": None, "frames": {}} for u in placed[mesh_dir.name]}
# M1: A is here, B is in the backup (offloaded), C was found as videos are looked at now, D is nowhere
M1, M2, M3 = "a" * 12, "b" * 12, "c" * 12
placed.update({M1: [A, B, C, D], M2: [E], M3: [A]})
d1 = mesh(M1, [old(A), old(B, 2), new(C), old(D)], 100.0)
d2 = mesh(M2, [new(E)], 200.0)                  # nothing to look at again
d3 = mesh(M3, [], 300.0)                        # a new mesh, its beta queued in the usual way
server.q("INSERT INTO offloads(path, kind, ref, bytes, marked, done) VALUES(?,?,?,?,?,?)", f"cache/videos/{'b' * 11}.mp4", "videos", "b" * 11, 5000, 1.0, 2.0, write=True)
assert server.again_tier({"url": A, "frames": 299}, {}) == 0 and server.again_tier({"url": A, "frames": 120, "left": None}, {A: {"goes": [{"sent": True}]}}) == 2
assert server.again_tier({"url": A, "frames": 120}, {A: {"goes": []}}) == 0 and server.again_tier({"url": A, "frames": 120}, {A: {"goes": [{"sent": False}]}}) == 1
assert beta.old_look(old(A)) and not beta.old_look(new(C)) and not beta.old_look({**old(A), "again_failed": "x"}) and not beta.old_look({"url": A, "status": "failed: x"})
assert server.video_in_backup(B) == {"path": f"cache/videos/{'b' * 11}.mp4", "bytes": 5000, "archived": False} and server.video_in_backup(D) is None

# ---- what there is to look at again, found once at a start: M1's three old videos; held here meanwhile
assert server.beta_again_step() == {"asked": 0, "queued": 0}, "not before the meshes have been looked over"
assert server.again_scan() == 3 and server._again["todo"] == [M1] and server._again["videos"] == {M1: {"a" * 11, "b" * 11, "d" * 11}}
(server.youtube_mod.VIDEO_CACHE).mkdir(parents=True, exist_ok=True)
(server.youtube_mod.VIDEO_CACHE / f"{'a' * 11}.mp4").write_bytes(b"video")
os.utime(server.youtube_mod.VIDEO_CACHE / f"{'a' * 11}.mp4", (1.0, 1.0))
assert server.videos_done(busy=set(), now=time.time()) == [], "a video to be looked at again isn't offloaded meanwhile, though its beta is found"
state = server.again_state()
assert (state["total"], state["left"], state["meshes"], state["queued"], state["on"]) == (3, 3, 1, 0, True), state

# ---- queued: those here or in the backup; the one that's nowhere keeps its beta, and isn't asked for again. The mesh's
# beta is as it was meanwhile. With no room, nothing is asked back
# the room there is: what the cache's disk has free above its floor and a margin, less what's asked back and to come
free = server.again_room()
server.q("INSERT INTO offloads(path, kind, ref, bytes, marked, done, wanted) VALUES('projects/abcdef/photos','photos','abcdef',700,1.0,2.0,3.0)", write=True)
assert abs(free - server.again_room() - 700) < 50 * 2**20, "what's been asked back and hasn't come is spoken for (the disk's own changes aside)"
server.q("DELETE FROM offloads WHERE path='projects/abcdef/photos'", write=True)
assert server.cache_over() == 0.0, "the videos are on the data's own disk here: OWN_DISK_ROOM is for that"
room = [0.0]
server.again_room = lambda: room[0]
server._beta_wake.event()
assert server.beta_again_step() == {"asked": 0, "queued": 2}
rec = beta.load(d1)
assert rec["status"] == "queued" and rec["again"] == [A, B] and rec["waiting_videos"] == [B] and rec["resume"] and not rec.get("ahead")
assert [(v["url"], len(v["holds"]), v.get("again_failed")) for v in rec["videos"]] == \
    [(A, 1, None), (B, 2, None), (C, 3, None), (D, 1, "its video is neither here nor in the backup")], "all its beta still there"
assert server._again["todo"] == [] and server._again["videos"] == {} and server.again_state()["queued"] == 1
assert not server._beta_found(M1, "a" * 11) and not server._beta_found(M1, "b" * 11) and server._beta_found(M1, "c" * 11), "kept here until looked at"
assert server.beta_again_step() == {"asked": 0, "queued": 0}, "not again within AGAIN_EVERY"
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 0, "queued": 0} and not server.q("SELECT 1 FROM offloads WHERE wanted IS NOT NULL"), "no room: not asked back"
# behind a mesh that has no beta yet, though that was queued later
assert server.queue_beta(M3) and server.beta_queue() == [M3, M1]
beta.save(d3, {"status": "done", "videos": []})

# ---- looked at again, here: A's beta is what's found now; B, not here, is waited for (from the backup, not volunteers)
looked: list[str] = []
fails: set[str] = set()


def analyse(url, *a, **k):
    looked.append(url)
    if url in fails:
        raise RuntimeError("no frames")
    return {"holds": [{"id": k, "p": [1, k, 0]} for k in range(5)], "reference": None, "poses": [], "with_climber": 1, "frames": 1,
            "placed_frames": 1, "who": beta.WHO_VERSION}


asked_volunteers: list[str] = []
server.offloading = lambda: False
server.need_back = lambda *a, **k: None
sizes: list[str] = []
server.queue_scale, server.want_lines = sizes.append, lambda mid: None
(d1 / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": 1.0}))
server.video_wanter = lambda purpose, ref: (lambda url: asked_volunteers.append(url) or True)
beta.Mesh.load, beta._pose_model, beta.analyse_video = (lambda _: None), (lambda _: None), analyse
assert server.beta_ready(M1), "A is here"
server.run_beta(M1)
rec = beta.load(d1)
assert looked == [A] and asked_volunteers == [], "only what's to look at again and here; nothing asked of volunteers"
(d1 / beta.POSES_FILE).write_text("{}")
assert sizes == [], "its size is found already: not found again for its videos being looked at again"
assert rec["status"] == "queued" and rec["again"] == [B] and rec["waiting_videos"] == [B], rec
assert [(v["url"], len(v["holds"]), v.get("who")) for v in rec["videos"]] == [(B, 2, None), (C, 3, beta.WHO_VERSION), (D, 1, None), (A, 5, beta.WHO_VERSION)]
assert not server.beta_ready(M1), "waiting for B, which the backup brings"
left = server._beta_left()
assert left["note"] == "waiting: 1 for the backup to bring back videos to look at again" and left["held"] == 1, "not for volunteers, who aren't asked"
# room now: asked back, once
room[0] = 10000.0
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 1, "queued": 0}
assert [r["path"] for r in server.q("SELECT path FROM offloads WHERE wanted IS NOT NULL")] == [f"cache/videos/{'b' * 11}.mp4"]
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 0, "queued": 0}
# it comes; looking at it fails: the beta it had stays, marked so that it isn't tried again
here[B] = tmp / "a.mp4"
fails.add(B)
assert server.beta_ready(M1)
server.run_beta(M1)
rec = beta.load(d1)
assert looked == [A, B] and rec["status"] == "done" and "again" not in rec, rec
kept = next(v for v in rec["videos"] if v["url"] == B)
assert len(kept["holds"]) == 2 and kept["again_failed"].startswith("failed: RuntimeError") and not beta.old_look(kept)
assert sizes == []
(d1 / "scale.json").unlink()
assert server._beta_found(M1, "b" * 11) and server.again_scan() == 0, "nothing left to look at again"

# ---- asked for by someone (the viewer's Find again): every video of the mesh, however it was looked at, ahead of the
# rest, each keeping what it has meanwhile; the one that failed before is tried again
fails.clear()
here[C] = tmp / "a.mp4"
assert server.queue_again(M1, ahead=True, every=True) == 3
rec = beta.load(d1)
assert rec["again"] == [B, C, A] and rec["ahead"] and rec["waiting_videos"] == [] and not any(v.get("again_failed") for v in rec["videos"] if v["url"] != D)
assert [len(v["holds"]) for v in rec["videos"]] == [2, 3, 1, 5], "as they were"
assert server.queue_beta(M3) and server.beta_queue() == [M1, M3], "ahead of one with no beta yet"
beta.save(d3, {"status": "done", "videos": []})
server.run_beta(M1)
rec = beta.load(d1)
assert rec["status"] == "done" and "again" not in rec and sorted((v["url"], len(v["holds"])) for v in rec["videos"]) == sorted([(A, 5), (B, 5), (C, 5), (D, 1)])
assert sizes == [M1], "one with no size yet has it found after, as ever"
fails.add(B)
del here[C]

# ---- one whose video the backup no longer has by the time it's wanted keeps its beta, and the mesh is done
placed[M2] = [E, B]
beta.save(d2, {"status": "queued", "resume": True, "videos": [new(E), old(B, 4)], "again": [B], "waiting_videos": [B]})
del here[B]
server.q("DELETE FROM offloads", write=True)
server.run_beta(M2)
rec = beta.load(d2)
assert rec["status"] == "done" and "again" not in rec and rec["waiting_videos"] == [], rec
assert [(v["url"], len(v["holds"]), bool(v.get("again_failed"))) for v in rec["videos"]] == [(E, 3, False), (B, 4, True)]

# ---- a look that fails as a whole (a machine's job, say) leaves a mesh only being looked at again done, as it was
beta.save(d2, {"status": "queued", "resume": True, "videos": [new(E), old(A, 4)], "again": [A], "waiting_videos": []})
placed[M2] = [E, A]
server.offloading = lambda: True


def broken(*a, **k):
    raise RuntimeError("the machine's job failed")


server.remote_beta = broken
server.run_beta(M2)
rec = beta.load(d2)
assert rec["status"] == "done" and "again" not in rec and "failed" in rec["note"] and len(rec["videos"][1]["holds"]) == 4, rec
assert server.again_scan() == 1 and server._again["todo"] == [M2], "tried again after the next start"
# a mesh whose videos are all here never waits behind those waiting for theirs from the backup: with as many waiting
# as may (AGAIN_MESHES), one that needs the backup stays to be queued, and the one after it, all here, is queued
M4, M5 = "d" * 12, "e" * 12
placed.update({M4: [B], M5: [A]})
d4, d5 = mesh(M4, [old(B)], 50.0), mesh(M5, [old(A, 2)], 40.0)
server.q("INSERT INTO offloads(path, kind, ref, bytes, marked, done) VALUES(?,?,?,?,?,?)", f"cache/videos/{'b' * 11}.mp4", "videos", "b" * 11, 5000, 1.0, 2.0, write=True)
beta.save(d2, {"status": "done", "videos": [new(E)]})
assert server.again_scan() == 2 and server._again["todo"] == [M4, M5]
most, server.AGAIN_MESHES = server.AGAIN_MESHES, 0
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 0, "queued": 1} and server._again["todo"] == [M4] and beta.load(d5)["again"] == [A]
server.AGAIN_MESHES = most
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 0, "queued": 1} and beta.load(d4)["waiting_videos"] == [B] and server._again["todo"] == []
beta.save(d4, {"status": "done", "videos": [new(B)]}); beta.save(d5, {"status": "done", "videos": [new(A)]})
beta.save(d2, {"status": "done", "videos": [new(E), old(A, 4)]})
assert server.again_scan() == 1 and server._again["todo"] == [M2]
# off: nothing is queued
assert server.settings().get("beta.again") is True, "on unless the admin page says otherwise"
server.settings().update({"beta.again": False})
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 0, "queued": 0} and beta.load(d2)["status"] == "done" and not server.again_state()["on"]
server.settings().update({"beta.again": True})
server._again["at"] = 0.0
assert server.beta_again_step() == {"asked": 0, "queued": 1} and beta.load(d2)["again"] == [A]
# beta.again_behind: videos found before points behind people were left out are marked, and only those it changes
# (their climber's hand met the rock far behind them for a hold's length) are looked at again; off, as they were
beta.save(d2, {"status": "done", "videos": [new(E)]})
behind_ = {"t": 0, "kp": [[0, 0]] * 26, "sc": [0] * 26, "ref": "f.jpg", "H": [1, 0, 0, 0, 1, 0, 0, 0, 1]}
for i, (x, y) in {5: (0, 0), 6: (38, 0), 11: (0, 50), 12: (28, 50), 17: (0, -30), 18: (22, -30)}.items():     # 100 px a metre
    behind_["kp"][i], behind_["sc"][i] = [x, y], 1.0
(d2 / "cameras.json").write_text(json.dumps([{"name": "f.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 0],
                                              "lens": {"model": 0, "width": 1000, "height": 1000, "params": [1000, 500, 500]}}]))
(d2 / beta.POSES_FILE).write_text(json.dumps({E: [{**behind_, "t": 0.5 * k} for k in range(40)]}))
v = {**new(E), "tracks": {"lh": [[[0.5 * k, 0, 0, 10.0 if k < 30 else 30.0] for k in range(40)]]}}
beta.save(d2, {"status": "done", "videos": [v]})
assert server.again_scan() == 0 and "behind" not in beta.load(d2)["videos"][0], "off: as it was"
server.settings().update({"beta.again_behind": True})
server._again["at"] = 0.0
server.beta_again_step()
assert beta.load(d2)["videos"][0]["behind"] == beta.AGAIN and server._again["total"] == 1, "turned on: marked, and to be looked at again"
server.settings().update({"beta.again_behind": False})
# beta.again_old: videos whose beta older code found (codestamp) too, after the rest; off, only those of the old ways
beta.save(d2, {"status": "done", "videos": [{**new(E), "code": "0ld"}]})
assert server.again_scan() == 0, "off: older code's beta stands"
server.settings().update({"beta.again_old": True})
server.again_scan()
assert server._again["videos"].get(M2) == {"e" * 11} and M2 in server._again["todo"], server._again
assert server.queue_again(M2) == 0 and beta.load(d2)["videos"][0]["again_failed"], "its video is neither here nor in the backup"
import codestamp  # noqa: E402
beta.save(d2, {"status": "done", "videos": [{**new(E), "code": codestamp.of("found")}]})
server.again_scan()
assert M2 not in server._again["videos"], "found by this code: nothing to do"
server.settings().update({"beta.again_old": False})
# a mesh queued to look at videos again that no longer want it (their code counts as now's since: codestamp.SAME) is let go
# of at the next start, done as it was, with only those that still want it left; not one put ahead, nor one a worker has
server.settings().update({"beta.again_old": True})
here[E] = tmp / "a.mp4"
M6 = "6" * 12
placed[M6] = [A, E]
d6 = mesh(M6, [old(A), {**new(E), "code": "0ld"}], 50.0)
for d in (d2, d6):
    beta.save(d, {**beta.load(d), "videos": [{**v, "code": "0ld"} if v["url"] == E else v for v in beta.load(d)["videos"]], "finished": 5.0, "note": "as it was"})
server.again_scan()
assert server.queue_again(M2) == 1 and server.queue_again(M6) == 2 and beta.load(d2)["again"] == [E] and beta.load(d6)["again"] == [A, E]
assert beta.load(d2)["status"] == "queued" and server.beta_coming(M2, beta.load(d2))
codestamp.SAME["found"].add("0ld")
server._beta_now[M2] = {"mid": M2}
server._body_again["todo"] = []
server.again_scan()
assert beta.load(d2)["again"] == [E] and server._body_again["todo"] == [], "one a worker has stays as it is"
server._beta_now.clear()
beta.save(d2, {**beta.load(d2), "ahead": True})
server.again_scan()
assert beta.load(d2)["again"] == [E] and beta.load(d2)["status"] == "queued", "one someone asked for, or opened, is looked at all the same"
beta.save(d2, {**beta.load(d2), "ahead": False})
server.again_scan()
rec = beta.load(d2)
assert rec["status"] == "done" and "again" not in rec and rec["finished"] == 5.0 and rec["waiting_videos"] == [] and rec["note"] is None, rec
assert not server.beta_coming(M2, rec) and server._body_again["todo"] is None and M2 not in server._again["videos"], "its bodies wait for nothing"
rec = beta.load(d6)
assert rec["status"] == "queued" and rec["again"] == [A] and "1 video" in rec["note"], "the one found as videos were looked at before is still to look at"
codestamp.SAME["found"].discard("0ld")
server.again_scan()
assert M2 in server._again["todo"] and beta.load(d6)["again"] == [A], "and nothing's put back"
server.q("DELETE FROM meshes WHERE id=?", M6, write=True)
# one whose look was kept is told again from that by make_lines() (beta.judge_again()): not looked at again for older code
kept_look = {**new(E), "code": "0ld", "looked": codestamp.also("looked")}
assert not server.again_wanted(kept_look, True) and server.again_wanted({**kept_look, "looked": "0ld"}, True) and server.again_wanted({**new(E), "code": "0ld"}, True)
assert server.again_wanted({**old(E), "looked": codestamp.also("looked")}, True), "but one found as videos were looked at before is"
beta.save(d2, {"status": "done", "videos": [{**new(E), "code": codestamp.of("found")}]})
here.pop(E)
server.settings().update({"beta.again_old": False})
server.again_scan()
# the admin page's counts: each climb once, by the best of its current meshes; a mesh not looked through yet is to do
rows = [{"source": "project:p", "cameras_kept": True, "sources": {"sources": [{"source": "youtube", "videos": 2}]}, "beta": {"status": st} if st else None,
         "climbs": [{"id": c} for c in cs], **more} for st, cs, more in (
    ("done", ["x"], {}), (None, ["x", "y"], {}), ("queued", ["z"], {}), ("done", ["w"], {"old": True}), ("done", ["w"], {"replaced_by": "m"}),
    (None, ["v"], {"sources": {"sources": []}}), (None, [], {"old_data": 1}))]
server.kept_mesh_list = lambda *a, **k: json.dumps(rows).encode()
server._beta_counts.clear()
assert server.beta_counts() == {"checked": 1, "waiting": 2, "novideo": 1, "nomesh": 0, "todo": 1}, server.beta_counts()
got = server.admin_beta({})
assert got["counts"]["todo"] == 1 and {"runs", "queued", "youtube", "available"} <= set(got), got
print("ALL BETA AGAIN TESTS PASSED")
