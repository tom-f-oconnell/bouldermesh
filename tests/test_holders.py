#!/usr/bin/env python3
"""Copyright holders to ask for permission: who holds each placed photo, the order to ask them in, a channel's grant
counting for its frames and thumbnails, and the admin page's list. Offline.  Run: python3 tests/test_holders.py"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-holders-")
os.environ["YOUTUBE_OFFLINE"] = "1"

import holders  # noqa: E402
import policy  # noqa: E402
import provenance  # noqa: E402

A, B, C = (f"https://www.youtube.com/watch?v={c * 11}" for c in "ABC")
VIDEOS = {A: {"license": "YouTube standard licence", "uploader": "Ann", "channel_id": "UCann", "upload_date": "20240101"},
          B: {"license": "YouTube standard licence", "uploader": "Bo", "channel_id": "UCbo", "upload_date": "20250101"},
          C: {"license": "YouTube standard licence", "uploader": "Cy", "channel_id": "UCcy", "upload_date": "20250101"}}


def frame(url: str, n: int = 0) -> dict:
    return {"file": f"yt_{url[-3:]}_{n:03d}.jpg", "source": "youtube", "url": url, "license": "YouTube standard licence"}


def thumb(vid: str) -> dict:
    return {"file": f"ddg_{vid}.jpg", "source": "ddg", "url": f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg?x=1",
            "page": f"https://www.youtube.com/watch?v={vid}", "license": "unknown (web image; check page)"}


# --- who holds what
assert provenance.thumbnail_video(thumb("C" * 11)) == C
assert provenance.thumbnail_video({"source": "ddg", "url": "https://x/1.jpg", "page": "https://www.youtube.com/shorts/" + "A" * 11}) == A
assert provenance.thumbnail_video({"source": "ddg", "url": "https://x/1.jpg", "page": "https://kaya/x"}) is None
assert holders.holder(thumb("C" * 11), VIDEOS.get)["key"] == "yt:UCcy", "a thumbnail is its video's channel's"
assert holders.holder(frame(A), VIDEOS.get)["link"] == "https://www.youtube.com/channel/UCann"
assert holders.holder({**frame("https://www.youtube.com/watch?v=" + "Z" * 11), "credit": "Zed"}, VIDEOS.get)["key"] == "yt-name:Zed"
assert holders.holder({"source": "ddg", "url": "https://i.redd.it/x.jpg", "page": "https://www.reddit.com/r/x"}, VIDEOS.get)["key"] == "web:reddit.com"
assert holders.holder({"source": "mountainproject"}, VIDEOS.get)["key"] == "mountainproject"

# --- grants: what they cover, and that they count as permitted
ongoing = {"status": "granted: ongoing", "granted": time.time(), "name": "Ann"}
so_far = {"status": "granted: uploads so far", "granted": time.mktime((2024, 6, 1, 12, 0, 0, 0, 0, -1)), "name": "Bo"}
assert holders.grant_covers(ongoing, None) and holders.grant_covers(ongoing, "20991231")
assert holders.grant_covers(so_far, "20240601") and not holders.grant_covers(so_far, "20240602") and not holders.grant_covers(so_far, None)
assert not holders.grant_covers({"status": "declined", "granted": time.time()}, "20000101")
lic = holders.grant_licence(ongoing)
assert lic.startswith("permission from Ann (") and policy.permitted({"source": "youtube", "license": lic})
assert not policy.permitted({"source": "youtube", "license": "YouTube standard licence; permission from nobody"})

# --- the order to ask in
#   m1: Ann alone; m2: Ann and Bo; m3: Bo and Cy (Cy most of it); m4: Cy alone; m5: free (CC); m6: Ann, mostly Mountain Project
records = {"m1": {"photos": [frame(A, 0), frame(A, 1), frame(A, 2)]},
           "m2": {"photos": [frame(A), frame(B)]},
           "m3": {"photos": [frame(B), thumb("C" * 11), frame(C, 1), frame(C, 2)]},
           "m4": {"photos": [frame(C)]},
           "m5": {"photos": [{**frame(A), "license": "Creative Commons Attribution license (reuse allowed)"}]},
           "m6": {"photos": [frame(A), {"source": "mountainproject"}, {"source": "mountainproject"}]}}
r = holders.rank(records, VIDEOS.get, policy.permitted)
assert r["meshes"] == 6 and r["free"] == 1 and r["freed"] == 0, r
by = {h["key"]: h for h in r["holders"]}
assert [h["key"] for h in r["holders"][:2]] == ["yt:UCann", "yt:UCcy"], [(h["key"], h["gain"]) for h in r["holders"]]
assert by["yt:UCann"]["gain"] == 1 and by["yt:UCann"]["alone"] == 1 and by["yt:UCann"]["photos"] == 5 and by["yt:UCann"]["meshes"] == 3
assert by["yt:UCcy"]["photos"] == 4 and by["yt:UCcy"]["videos"] == 1 and by["yt:UCcy"]["majority"] == 2, "its thumbnail counted with its frames"
assert by["yt:UCbo"]["gain"] == 2, "Ann and Cy taken, Bo frees m2 and m3"
assert by["mountainproject"]["majority"] == 1 and by["yt:UCcy"]["mesh_ids"][0] == "m4", "those it supplies most of first"
assert r["holders"][-1]["total"] == 6, "everyone taken, every mesh is free"
# Cy declined: m3 and m4 can't be freed, and Cy comes after everyone who can free something
r = holders.rank(records, VIDEOS.get, policy.permitted, {"yt:UCcy": "declined"})
by = {h["key"]: h for h in r["holders"]}
assert by["yt:UCbo"]["gain"] == 1 and by["yt:UCcy"]["gain"] == 0 and by["yt:UCcy"]["total"] is None, r
assert r["holders"][-1]["key"] == "yt:UCcy", "after everyone who can free something"

# --- a grant, through provenance.load, counts for frames and thumbnails alike
with tempfile.TemporaryDirectory() as td:
    mesh = pathlib.Path(td)
    (mesh / provenance.FILE).write_text(json.dumps({"basis": "placed", "photos": records["m3"]["photos"]}))
    granted = {**VIDEOS[C], "license": holders.grant_licence({**ongoing, "name": "Cy"}), "granted": True}
    rec = provenance.load(mesh, {**VIDEOS, C: granted}.get)
    assert not policy.mesh_permitted(rec), "Bo hasn't granted"
    cy = [p for p in rec["photos"] if p["file"] != frame(B)["file"]]
    assert all(policy.permitted(p) and p.get("granted") for p in cy), cy
    assert cy[0]["video"] == C and cy[0]["credit"] == "Cy", "the thumbnail is credited to its channel"
    rec = provenance.load(mesh, VIDEOS.get)
    assert not any(policy.permitted(p) or p.get("granted") for p in rec["photos"]), "without a grant, as before"
    r = holders.rank({"m3": provenance.load(mesh, {**VIDEOS, C: granted}.get)}, VIDEOS.get, policy.permitted, {"yt:UCcy": "granted: ongoing"})
    assert r["holders"][0]["key"] == "yt:UCbo" and r["holders"][0]["gain"] == 1, "granted photos need nobody more"
print("ALL HOLDERS UNIT TESTS PASSED")

# --- the server: the admin page's list, a grant applied at once and taken back
import server  # noqa: E402

server.init_db()
for url, v in VIDEOS.items():
    server.save_video({"url": url, "title": "t", "description": "", **v})
for mid, rec in records.items():
    d = server.MESHES / mid
    d.mkdir(parents=True)
    (d / provenance.FILE).write_text(json.dumps({"basis": "placed", "photos": rec["photos"]}))
    server.q("INSERT INTO meshes(id, name, filename, source, created) VALUES(?,?,?,?,?)", mid, f"Boulder {mid}", "mesh.glb",
             f"project:p{mid}", time.time(), write=True)
got = server.admin_holders({})
assert [h["name"] for h in got["holders"]] == ["Ann", "Cy", "Bo"], got["holders"]
assert got["free"] == 1 and got["thumbs_unknown"] == 0 and got["others"][0]["photos"] == 2, got
ann = got["holders"][0]
assert ann["examples"][0]["url"].endswith("/m/m1") and "Frames of 1 video of yours went into 3 models" in ann["draft"], ann
try:
    server.admin_holder_set({"key": "mountainproject", "status": "granted: ongoing"})
    raise AssertionError("only YouTube channels")
except ValueError:
    pass
server.admin_holder_set({"key": "yt:UCann", "name": "Ann", "status": "granted: ongoing", "note": "by email"})
assert policy.mesh_permitted(server.mesh_record(server.MESHES / "m1")), "Ann's grant counts at once"
assert policy.permitted(server.video_entry(A)) and not policy.permitted(server.video_entry(B))
got = server.admin_holders({})
assert got["freed"] == 1 and got["holders"][-1]["name"] == "Ann" and got["holders"][-1]["status"] == "granted: ongoing", got
assert got["holders"][-1]["note"] == "by email" and got["holders"][-1]["granted"]
server.admin_holder_set({"key": "yt:UCbo", "name": "Bo", "status": "granted: uploads so far"})
assert policy.mesh_permitted(server.mesh_record(server.MESHES / "m2")), "Bo's video was up before the grant"
server.admin_holder_set({"key": "yt:UCann", "name": "Ann", "status": "declined"})
assert not policy.mesh_permitted(server.mesh_record(server.MESHES / "m1")), "taken back, at once"
# a thumbnail whose video isn't known yet: counted apart, and its details asked of volunteers
d = server.MESHES / "m7"
d.mkdir()
(d / provenance.FILE).write_text(json.dumps({"basis": "placed", "photos": [thumb("D" * 11)]}))
server.q("INSERT INTO meshes(id, name, filename, source, created) VALUES('m7','x','mesh.glb','project:pm7',?)", time.time(), write=True)
assert server.admin_holders({})["thumbs_unknown"] == 1
print("ALL HOLDERS TESTS PASSED")
