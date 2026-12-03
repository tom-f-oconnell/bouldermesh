#!/usr/bin/env python3
"""A boulder whose climbs' photos weren't enough to mesh together (pool_fell_short()): its climbs with no mesh are meshed
in smaller pools where their photos match, then each left on its own where its own harvest's photos are enough
(split_short_pool()), as an area falls back on after its boulder's and a pool's meshing, and as the admin page's "alone"
tier queues for boulders from before. Offline: no harvests or meshing.

    python3 tests/test_pool_split.py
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
tmp = tempfile.mkdtemp(prefix="bouldermesh-poolsplit-")
os.environ["DATA_DIR"] = tmp

import server  # noqa: E402

try:
    server.init_db()
    now = time.time()
    server.settings().update({"areas.meshes": "boulders"})
    ROCK = json.dumps(["CA", "JT", "Rock Boulder"])
    server.q("INSERT INTO boulders(key, name, kind, routes) VALUES(?, 'Rock Boulder', 'boulder', 4)", ROCK, write=True)
    server._kinds_gen += 1
    server.q("INSERT INTO campaigns(id,name,created,status) VALUES('a','An area',?,'done')", now, write=True)
    verdicts = {"c1": "marginal", "c2": "poor", "c3": "good", "c4": "poor"}
    for n, (cid, verdict) in enumerate(verdicts.items(), 1):
        server.q("INSERT INTO climbs(id,source,source_id,name,area_path) VALUES(?,'mountainproject',?,?,?)", cid, str(n), f"Climb {n}",
                 ROCK, write=True)
        h = f"h{n}"
        (server.PROJECTS / h / "photos").mkdir(parents=True)
        (server.PROJECTS / h / "sources.json").write_text("{}")
        server.q("INSERT INTO projects(id,name,created,status,kind,climb_id,harvest) VALUES(?,?,?,'harvested','harvest',?,?)", h,
                 f"Climb {n} (harvest)", now, cid, json.dumps({"images": 9, "diversity": {"verdict": verdict}}), write=True)
        server.q("INSERT INTO campaign_items(campaign_id,source_id,rank,name,climb_id,project_id,status,boulder) VALUES('a',?,?,?,?,?,"
                 "'harvested',?)", str(n), n, f"Climb {n}", cid, h, ROCK, write=True)
    # its boulder's project: pooled from all four, and not enough viewpoints together
    (server.PROJECTS / "bp").mkdir()
    (server.PROJECTS / "bp" / server.CLIMBS_FILE).write_text(json.dumps({"boulder": ROCK, "created": now, "climbs": [
        {"id": c, "projects": [f"h{n}"]} for n, c in enumerate(verdicts, 1)]}))
    server.q("INSERT INTO projects(id,name,created,status,kind,boulder,harvest) VALUES('bp','Rock Boulder',?,'harvested','boulder',?,?)",
             now, ROCK, json.dumps({"images": 3, "climbs": {"pooled": 4, "of": 4}}), write=True)
    server.link("c1", "c2", 5, "photos")       # c1 and c2 one side of it; c3 and c4 match nothing
    server.link_climbs = lambda ids, log: None     # no photos to compare: the links above stand
    item = lambda sid: server.q("SELECT * FROM campaign_items WHERE source_id=?", sid, one=True)  # noqa: E731

    assert server.pool_fell_short("bp")
    server.q("UPDATE projects SET status='failed' WHERE id='bp'", write=True)
    (server.PROJECTS / "bp" / "job.log").write_text("FAILED: meshing failed: the remote job ended without a mesh\n")
    assert not server.pool_fell_short("bp"), "a machine's failure is retried, not split"
    (server.PROJECTS / "bp" / "job.log").write_text("FAILED: only 2 image(s) could be registered (need >= 6)\n")
    assert server.pool_fell_short("bp"), "too few placed together"
    server.q("UPDATE projects SET status='harvested' WHERE id='bp'", write=True)
    print("fell short OK")

    # ---- the area meshes its boulder, which falls short: the matching pair pooled, c3 alone, c4 (poor) left
    server._boulder_again = lambda cid, row: {"status": row["was"], "note": "its boulder: 3 photos of 4 of its 4 climbs, still not enough"}
    server.set_item("a", "1", status="pending", redo="boulder", was="harvested")
    server.run_redo(server.q("SELECT * FROM campaigns WHERE id='a'", one=True), {"source_id": "1"})
    i1, i2, i3, i4 = (item(s) for s in "1234")
    assert (i1["redo"], i1["status"]) == ("cluster", "pending") and server.pool_members(i1["pool"]) == ["c1", "c2"], dict(i1)
    assert i2["redo"] is None and i2["status"] == "skipped", "pooled with c1, by c1"
    assert (i3["redo"], i3["status"], i3["was"]) == ("alone", "pending", "skipped"), dict(i3)
    assert i4["redo"] is None and i4["status"] == "skipped", "its own photos aren't enough either"
    assert server.campaign_status("a") == "running"
    print("smaller pools, then alone OK")

    # ---- the pool falls short too: each of it on its own where its photos are enough (c1, not c2)
    def fake_boulder(pid, resume=False, fetch=True, keep_better=False, add_to=None, wait=False):
        server.q("UPDATE projects SET status='harvested' WHERE id=?", pid, write=True)
        key = server.q("SELECT boulder FROM projects WHERE id=?", pid, one=True)["boulder"]
        (server.PROJECTS / pid / server.CLIMBS_FILE).write_text(json.dumps({"boulder": key, "created": time.time(), "climbs": [
            {"id": c, "projects": [server.climb_harvests(c)[0]]} for c in server.pool_members(key)]}))
    server.run_boulder = fake_boulder
    server.run_redo(server.q("SELECT * FROM campaigns WHERE id='a'", one=True), {"source_id": "1"})
    i1, i2 = item("1"), item("2")
    assert (i1["redo"], i1["status"]) == ("alone", "pending"), dict(i1)
    assert i2["redo"] is None, "c2's own photos aren't enough"

    # ---- alone: meshed from its own harvest
    def fake_reconstruct(pid, internet=False, tracker=None, resume=False, keep_better=False, add_to=None, from_kept=None):
        mid = "m" + pid
        server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,'mesh.glb',?,?,?)", mid, pid, f"project:{pid}",
                 time.time(), server.MESH_RULES, write=True)
        climb = server.q("SELECT climb_id FROM projects WHERE id=?", pid, one=True)["climb_id"]
        server.link_mesh(mid, climb, "auto-linked from reconstruction project")
        server.q("UPDATE projects SET status='done', mesh_id=? WHERE id=?", mid, pid, write=True)
        return mid
    server.run_reconstruct = fake_reconstruct
    for sid in ("1", "3"):
        server.run_redo(server.q("SELECT * FROM campaigns WHERE id='a'", one=True), {"source_id": sid})
        it = item(sid)
        assert (it["status"], it["mesh_id"], it["redo"]) == ("done", "mh" + sid, None) and it["own_tried"], dict(it)
        assert "on its own" in it["note"]
    assert server.has_own_mesh("c1") and not server.has_own_mesh("c2")
    print("alone meshed OK")

    # ---- run again: nothing new (the pair pooled before; c1 and c3 have meshes; c2 and c4 aren't enough)
    got = server.split_short_pool("a", ROCK, server.pooled_climbs("bp"), lambda s: None)
    assert got == {"pools": 0, "alone": 0}, got
    # c2 harvested again, with enough this time: due on its own once more
    server.q("UPDATE projects SET harvest=? WHERE id='h2'", json.dumps({"images": 20, "diversity": {"verdict": "good"}}), write=True)
    server.set_item("a", "2", own_tried=now - 10)
    got = server.split_short_pool("a", ROCK, server.pooled_climbs("bp"), lambda s: None)
    assert got == {"pools": 0, "alone": 1} and item("2")["redo"] == "alone", got
    server.set_item("a", "2", redo=None, status="skipped", own_tried=time.time() + 60)
    assert server.split_short_pool("a", ROCK, server.pooled_climbs("bp"), lambda s: None)["alone"] == 0, "tried since its harvest"
    # an earlier mesh of the boulder stands: nothing split
    server.q("INSERT INTO meshes(id,name,filename,source,created,rules,boulder) VALUES('mb','Rock','mesh.glb','project:bp',?,?,?)", now,
             server.MESH_RULES, ROCK, write=True)
    server.set_item("a", "2", own_tried=None)
    assert server.split_short_pool("a", ROCK, server.pooled_climbs("bp"), lambda s: None)["alone"] == 0
    server.q("DELETE FROM meshes WHERE id='mb'", write=True)
    print("once each OK")

    # ---- the admin page's tier: boulders from before, queued on one of their climbs; done, not counted again
    server._records_state["state"] = "done"
    t = server.mesh_tiers(fresh=True)
    assert (t["alone"], t["alone_boulders"]) == (1, 1), (t["alone"], t["alone_boulders"])
    got = server.admin_remake_tier({"tier": "alone"})
    carrier = next(i for i in (item(s) for s in "1234") if i["redo"] == "split")
    assert carrier["old_rerun"] == server.REMAKE_RANKS["alone"] and "1 boulder" in got["result"], (dict(carrier), got)
    run = server.alone_progress()
    assert (run["boulders"], run["queued"], run["waiting"]) == (1, 1, 0), run
    server.run_redo(server.q("SELECT * FROM campaigns WHERE id='a'", one=True), {"source_id": carrier["source_id"]})
    i2 = item("2")
    assert (i2["redo"], i2["old_rerun"]) == ("alone", server.REMAKE_RANKS["alone"]), dict(i2)
    run = server.alone_progress()
    assert (run["queued"], run["waiting"], run["alone"]["meshed"]) == (0, 1, 0), run
    assert item(carrier["source_id"])["redo"] in (None, "alone")
    server.set_item("a", "2", redo=None, status="skipped", own_tried=time.time() + 60)
    assert server.mesh_tiers(fresh=True)["alone"] == 0
    assert server.alone_progress()["alone"]["skipped"] == 1 and not server.alone_progress()["waiting"]
    # its mark kept over a restart: not counted again once there's nothing left to try
    # c1 with no mesh again, and no smaller pool tried: c1, c2 and c4 left, to look for smaller pools among
    server.q("DELETE FROM meshes WHERE id='mh1'", write=True)
    server.q("DELETE FROM pools", write=True)
    assert server.mesh_tiers(fresh=True)["alone"] == 0, "split since it was pooled"
    server._split_done.clear()
    assert server.mesh_tiers(fresh=True)["alone"] == 3, server.alone_tier()
    server._split_done.update(server._load_split_done())
    assert server.mesh_tiers(fresh=True)["alone"] == 0, "its mark read back"
    print("the alone tier OK")

    # ---- outside an area: the same, as jobs
    server.q("DELETE FROM campaign_items", write=True)
    server.q("DELETE FROM mesh_links", write=True)
    server.q("DELETE FROM meshes", write=True)
    server.q("UPDATE projects SET status='harvested', mesh_id=NULL WHERE kind='harvest'", write=True)
    server.q("DELETE FROM projects WHERE kind='boulder' AND id!='bp'", write=True)
    server.q("UPDATE projects SET status='harvested' WHERE id='bp'", write=True)
    queued = []
    server.queue_job = lambda job: queued.append(job)
    got = server.split_short_job("bp")
    kinds = sorted((j["type"], j["pid"]) for j in queued)
    pool_pid = next(p for k, p in kinds if k == "boulder")
    assert got == {"pools": 1, "alone": 1} and ("reconstruct", "h3") in kinds, (got, kinds)     # c2 with c1; c4 poor
    assert server.q("SELECT status FROM projects WHERE id=?", pool_pid, one=True)["status"] == "queued"
    print("outside an area OK")
    print("ALL POOL SPLIT TESTS PASSED")
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
