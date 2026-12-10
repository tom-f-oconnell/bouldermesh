#!/usr/bin/env python3
"""Uploads and app captures with the meshes areas make: an area's climb whose own mesh is an upload's or capture's is
harvested and its photos added to that mesh (run_feed()), not meshed alone; a boulder's mesh pools its climbs' uploads'
and captures' own photos with their harvests, neither filtered nor taking those they took from elsewhere; and both are
found as new photos when more come (mesh_tiers()'s new_data), the boulder's pooled again. Offline: the harvest and
reconstruction are stubbed, as in test_old_rerun.py.

    python3 tests/test_contributions.py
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
tmp = tempfile.mkdtemp(prefix="bouldermesh-contrib-")
os.environ["DATA_DIR"] = tmp

import pipeline  # noqa: E402
import server  # noqa: E402
from climbs import harvest as real_harvest  # noqa: E402
from climbs.common import Climb, Media  # noqa: E402

HEAD = 'Route,Location,URL,"Avg Stars","Your Stars","Route Type",Rating,Pitches,Length,"Area Latitude","Area Longitude"\n'


def row(rid: int, name: str, boulder: str) -> str:
    return (f'{name},"{boulder} > Sector > * JT Bouldering > Joshua Tree National Park > California",'
            f'https://www.mountainproject.com/route/{rid}/{name.lower()},3.0,-1,Boulder,V{rid},,,34.0,-116.0\n')


built: list[dict] = []      # each reconstruction: {project, photos, add_to}


def fake_fetch(url, include_children=False):
    rid = url.split("/")[-2]
    item = server.q("SELECT data FROM campaign_items WHERE source_id=? LIMIT 1", rid, one=True)
    data = json.loads(item["data"]) if item else {}
    return [Climb(source="mountainproject", source_id=rid, url=url, name=url.split("/")[-1].capitalize(), kind="boulder", lat=34.0,
                  lng=-116.0, area_path=data.get("area_path") or [], boulder_name=data.get("boulder_name"),
                  images=[Media(url=f"http://x/{i}.jpg", kind="image") for i in range(3)])]


def fake_harvest(c, project_dir, log, sources, relevance_filter=True, tracker=None, pool_from=None, anchors_from=None, want=None,
                 want_search=None, add=False, refresh=False, rejudge=False, contributed=None):
    photos = project_dir / "photos"
    photos.mkdir(parents=True, exist_ok=True)
    manifest = []
    if pool_from:
        manifest += real_harvest.pool(project_dir, pool_from, log)
    else:
        (photos / f"mp_{c.name}.jpg").write_bytes(b"jpg")
        manifest.append({"file": f"mp_{c.name}.jpg"})
    if contributed:
        manifest += real_harvest.contribute(project_dir, contributed, log)
    (project_dir / "sources.json").write_text(json.dumps({"files": manifest}))
    return {"images": len(list(photos.iterdir())), "diversity": {"verdict": "good"}, "video_frames": 0, "queries": []}


def fake_reconstruct(images, work, out_dir, log, use_gpu=False, internet=False, tracker=None, add_to=None, **kw):
    built.append({"project": pathlib.Path(images).parent.name, "photos": sorted(p.name for p in pathlib.Path(images).iterdir()),
                  "add_to": add_to})
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "mesh.ply").write_text("ply")
    return out_dir / "mesh.ply", False


def fake_place(mid, pid, log):
    climbs = json.loads((server.PROJECTS / pid / server.CLIMBS_FILE).read_text())["climbs"]
    (server.MESHES / mid / "views.json").write_text(json.dumps({"climbs": {c["id"]: {"photos": 1, "of": 1} for c in climbs}}))


server.climbs_mod.fetch_climb_url = fake_fetch
server.harvest_mod.harvest = fake_harvest
pipeline.reconstruct = fake_reconstruct
server.pipeline.steps = lambda: []
server.place_climbs = fake_place
server.CAMPAIGN_MIN_FREE = 0
server.init_db()
server.settings().update({"areas.meshes": "climbs"})


def run_all(limit: int = 30) -> None:
    for _ in range(limit):
        if not server.next_campaign_step():
            return


def run_jobs() -> list[str]:
    """Every queued job, in turn: their types."""
    done = []
    while True:
        job = server.take_job(True) or server.take_job(False)
        if not job:
            return done
        server.run_job(job)
        done.append(job["type"])


def items(camp_id: str) -> dict[str, dict]:
    return {i["name"]: i for i in server.q("SELECT * FROM campaign_items WHERE campaign_id=?", camp_id)}


def upload(name: str, climb_id: str | None, photos: list[str], capture: bool = False, mesh: bool = True) -> tuple[str, str | None]:
    """An upload (or a capture) of a climb, with its mesh linked to it: (project, mesh)."""
    pid, mid = server.new_id(), server.new_id() if mesh else None
    (server.PROJECTS / pid / "photos").mkdir(parents=True)
    for n in photos:
        (server.PROJECTS / pid / "photos" / n).write_bytes(f"own {pid} {n}".encode())
    if capture:
        (server.PROJECTS / pid / server.CAPTURE_FILE).write_text("{}")
    server.q("INSERT INTO projects(id,name,created,kind,climb_id,status,mesh_id) VALUES(?,?,?,?,?,?,?)", pid, name, time.time(), "user",
             climb_id, "done" if mesh else "new", mid, write=True)
    if mesh:
        server.q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mid, name, "mesh.ply", f"project:{pid}",
                 time.time(), server.MESH_RULES, write=True)
        (server.MESHES / mid).mkdir(parents=True)
        (server.MESHES / mid / "mesh.ply").write_text("ply")
        server.meshinputs.save(server.MESHES / mid, server.inputs_record(pid))
        if climb_id:
            server.link_mesh(mid, climb_id, "linked by hand")
    return pid, mid


try:
    # --- names: a second upload's photo of a name an earlier one took is pooled under its project's ----------------
    got = server.contributions_named({"aaaaaaaaaa": ["IMG_1.jpg", "IMG_2.jpg"], "bbbbbbbbbb": ["IMG_1.jpg"]})
    assert got == {"aaaaaaaaaa": [("IMG_1.jpg", "IMG_1.jpg"), ("IMG_2.jpg", "IMG_2.jpg")], "bbbbbbbbbb": [("IMG_1.jpg", "ubbbbbbbb_IMG_1.jpg")]}, got
    print("names OK")

    # --- a climb whose mesh is a capture's: harvested, its photos added to the capture's mesh, not meshed alone -------
    c = server.create_campaign("", "popularity", HEAD + row(1, "Crack", "Crack Boulder"))
    climb_id = server.upsert_climb(fake_fetch("https://www.mountainproject.com/route/1/crack")[0])
    cap, cap0 = upload("The Crack (capture)", climb_id, ["cap_x_001.jpg", "cap_x_002.jpg"], capture=True)
    assert server.contribution_mesh(climb_id) == (cap0, cap)
    run_all()
    it = items(c["id"])["Crack"]
    assert (it["status"], it["mesh_id"], it["note"]) == ("done", cap0, server.CONTRIB_NOTE), it
    assert not [b for b in built if b["project"] != cap], ("not meshed on its own", built)
    harvest = server.climb_harvests(climb_id)
    assert len(harvest) == 1 and server.unfed(cap) == 1
    assert run_jobs() == ["feed"]
    assert built[-1]["project"] == cap and built[-1]["photos"] == ["cap_x_001.jpg", "cap_x_002.jpg", "mp_Crack.jpg"], built
    cap1 = server.q("SELECT mesh_id FROM projects WHERE id=?", cap, one=True)["mesh_id"]
    assert cap1 != cap0 and server.q("SELECT replaced_by FROM meshes WHERE id=?", cap0, one=True)["replaced_by"] == cap1
    assert server.q("SELECT 1 FROM mesh_links WHERE mesh_id=? AND climb_id=?", cap1, climb_id, one=True), "its links carried over"
    fed = json.loads((server.PROJECTS / cap / server.FED_FILE).read_text())
    assert (fed["photos"], fed["pending"]) == (["mp_Crack.jpg"], False), fed
    assert server.own_contributed(cap) == ["cap_x_001.jpg", "cap_x_002.jpg"]
    assert server.unfed(cap) == 0 and not server._new_photos(server.meshinputs.load(server.MESHES / cap1), time.time())
    # harvested already, the next area to reach it adds nothing new: no mesh made again
    c2 = server.create_campaign("", "popularity", HEAD + row(1, "Crack", "Crack Boulder"))
    n = len(built)
    run_all()
    assert items(c2["id"])["Crack"]["mesh_id"] == cap1 and run_jobs() == ["feed"] and len(built) == n, built[n:]
    assert server.q("SELECT status FROM projects WHERE id=?", cap, one=True)["status"] == "done"
    # a new photo in its harvest: new data for its mesh, queued to be added
    (server.PROJECTS / harvest[0] / "photos" / "yt_v1_0001.jpg").write_bytes(b"frame")
    assert server._new_photos(server.meshinputs.load(server.MESHES / cap1), time.time()) == 1
    assert server.queue_remakes([cap1], "new_data")["queued"] == 1 and run_jobs() == ["feed"]
    assert "yt_v1_0001.jpg" in built[-1]["photos"] and server.unfed(cap) == 0
    # carrying on after a restart: only the photos added before, so that the machine's job kept over it is taken up
    # again; one that came since waits for the next remake (not resumed, it's added)
    fed_file = server.PROJECTS / cap / server.FED_FILE
    fed_file.write_text(json.dumps({**json.loads(fed_file.read_text()), "pending": True}))
    (server.PROJECTS / harvest[0] / "photos" / "yt_v2_0001.jpg").write_bytes(b"frame")
    server.run_feed(cap, resume=True)
    assert "yt_v2_0001.jpg" not in built[-1]["photos"] and "yt_v1_0001.jpg" in built[-1]["photos"] and server.unfed(cap) == 1, built[-1]
    server.run_feed(cap)
    assert "yt_v2_0001.jpg" in built[-1]["photos"] and server.unfed(cap) == 0
    print("a capture's mesh takes its climb's harvest OK")

    # --- a withheld upload (awaiting approval) is no contribution: the climb is meshed as before ----------------------
    c3 = server.create_campaign("", "popularity", HEAD + row(2, "Arete", "Arete Boulder"))
    arete = server.upsert_climb(fake_fetch("https://www.mountainproject.com/route/2/arete")[0])
    up, _ = upload("Arete photos", arete, ["IMG_9.jpg"])
    server.q("UPDATE projects SET user_id='someone', approved=0 WHERE id=?", up, write=True)
    assert server.contribution_mesh(arete) is None and server.contribution_projects(arete) == []
    run_all()
    it = items(c3["id"])["Arete"]
    assert it["status"] == "done" and it["note"] == "already had a mesh", it
    print("withheld uploads left out OK")

    # --- a boulder's mesh pools its climbs' uploads' and captures' own photos, not what they took from elsewhere ----
    server.settings().update({"areas.meshes": "boulders"})
    c4 = server.create_campaign("", "popularity", HEAD + row(3, "Left", "Twin Rock") + row(4, "Right", "Twin Rock"))
    left = server.upsert_climb(fake_fetch("https://www.mountainproject.com/route/3/left")[0])
    right = server.upsert_climb(fake_fetch("https://www.mountainproject.com/route/4/right")[0])
    dump, _ = upload("Right, a phone's photos", right, ["IMG_1.jpg", "vid_a_0001.jpg"], mesh=False)
    other, _ = upload("Left, another's photos", left, ["IMG_1.jpg"], mesh=False)
    (server.PROJECTS / other / server.CAPTURE_FILE).write_text(json.dumps({"v": 11, "licence": "CC BY 4.0", "credit": "Someone",
                                                                         "shots": [{"name": "IMG_1.jpg"}]}))
    (server.PROJECTS / other / server.FED_FILE).write_text(json.dumps({"photos": ["mp_x.jpg"]}))
    (server.PROJECTS / other / "photos" / "mp_x.jpg").write_bytes(b"fed")
    leaf = server.q("SELECT boulder FROM campaign_items WHERE campaign_id=? LIMIT 1", c4["id"], one=True)["boulder"]
    server.q("INSERT OR REPLACE INTO boulders(key, name, kind, why, checked) VALUES(?,?,?,?,?)", leaf, "Twin Rock", "boulder", "test",
             time.time(), write=True)
    run_all()
    bp = server.q("SELECT * FROM projects WHERE kind='boulder'", one=True)
    assert bp and bp["status"] == "done", bp
    pooled = sorted(p.name for p in (server.PROJECTS / bp["id"] / "photos").iterdir())
    assert {"IMG_1.jpg", "vid_a_0001.jpg", f"u{dump[:8]}_IMG_1.jpg"} <= set(pooled) or \
        {"IMG_1.jpg", "vid_a_0001.jpg", f"u{other[:8]}_IMG_1.jpg"} <= set(pooled), pooled
    assert "mp_x.jpg" not in pooled, "what an upload took from a harvest isn't its own"
    rec = json.loads((server.PROJECTS / bp["id"] / server.CLIMBS_FILE).read_text())
    by = {r["id"]: r for r in rec["climbs"]}
    assert by[right]["contributed"] == [dump] and by[left]["contributed"] == [other], by
    assert "vid_a_0001.jpg" in by[right]["own"], "its uploads' photos place it"
    files = {f["file"]: f for f in json.loads((server.PROJECTS / bp["id"] / "sources.json").read_text())["files"]}
    theirs = next(f for f in files.values() if f.get("pooled_from") == other)
    assert (theirs["license"], theirs["credit"], theirs["contributed"]) == ("CC BY 4.0", "Someone", True), theirs
    assert server.provenance.describe("IMG_1.jpg", {"IMG_1.jpg": files["IMG_1.jpg"]})["source"] == "upload", "credited as an upload"
    assert server.pooled_same(bp, leaf), "the same photos: not pooled again"
    mesh_rec = server.meshinputs.load(server.MESHES / bp["mesh_id"])
    assert server._new_photos(mesh_rec, time.time()) == 0
    # one more photo uploaded: new data, and pooled again
    (server.PROJECTS / dump / "photos" / "IMG_2.jpg").write_bytes(b"more")
    assert server._new_photos(mesh_rec, time.time()) == 1 and not server.pooled_same(bp, leaf)
    print("uploads and captures pooled OK")

    # a capture adding to a capture's mesh, named "... (capture) (capture)" by apps before 2026-12-07: once, as it starts
    server.q("INSERT INTO projects(id,name,created,status) VALUES(?,?,?,?)", "dbl", "TB1 (capture) (capture)", 1.0, "done", write=True)
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", "dblm", "TB1 (capture) (capture) (capture)",
             "mesh.ply", "project:dbl", 1.0, write=True)
    server.init_db()
    assert server.q("SELECT name FROM projects WHERE id='dbl'", one=True)["name"] == "TB1 (capture)"
    assert server.q("SELECT name FROM meshes WHERE id='dblm'", one=True)["name"] == "TB1 (capture)"
    assert server.one_capture_suffix("A (capture)") == "A (capture)" and server.one_capture_suffix("A") == "A"
    print("doubled capture suffixes OK")
    print("ALL CONTRIBUTION TESTS PASSED")
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
