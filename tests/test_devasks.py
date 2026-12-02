#!/usr/bin/env python3
"""Asks of volunteers from the owner's tools (backend/devasks.py, deploy/ask.py): what an ask names is asked for once,
its status says what's here, its videos are kept from the backup while it's open, and the tool writes, reads, copies
and closes asks. Offline: SSH and rsync are stood in for by this machine's own shell and a temporary folder.

    python3 tests/test_devasks.py
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "deploy")]
TMP = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-asks-"))
os.environ["DATA_DIR"], os.environ["DEBUG_DIR"] = str(TMP / "home" / "bouldermesh" / "data"), str(TMP / "home" / "bouldermesh" / "debug")
os.environ.update(YOUTUBE_OFFLINE="1", HARVEST_DDG="0")

import ask  # noqa: E402
import devasks  # noqa: E402

V1, V2, V3 = "aaaaaaaaaa1", "bbbbbbbbbb2", "cccccccccc3"

# ---- the module alone: what's asked, once, and what a status says
root = TMP / "alone"
(root / "20261201-120000-first").mkdir(parents=True)
(root / "20261201-120000-first" / devasks.ASK).write_text(json.dumps(
    {"title": "First", "by": "me", "at": 1000.0, "videos": [V1, V2, V1, "not a video"], "details": [V3], "searches": ["board lords", "x"]}))
(root / "new-20261201-130000-half").mkdir()                                     # still being sent
(root / "20261201-140000-broken").mkdir()
(root / "20261201-140000-broken" / devasks.ASK).write_text("{")
(root / "20261201-150000-empty").mkdir()
(root / "20261201-150000-empty" / devasks.ASK).write_text(json.dumps({"title": "Nothing", "at": 1000.0, "videos": ["nope"]}))
first = devasks.read(root, "20261201-120000-first")
assert first["items"] == [("video", V1), ("video", V2), ("details", V3), ("search", "board lords")], first
assert [a["id"] for a in devasks.open_asks(root, 2000.0)] == ["20261201-120000-first"]
assert devasks.read(root, "../x") is None and devasks.read(root, "20261201-150000-empty") is None

wanted, known = [], {("video", V2): {"state": "here", "file": f"{V2}.mp4", "bytes": 5, "details": {"title": "T"}}}
refuse: set = set()


def want(kind, key, ask_id):
    wanted.append((kind, key, ask_id))
    return (kind, key) not in refuse


refuse.add(("details", V3))
assert devasks.step(root, want, lambda k, key: known.get((k, key)), lambda: {"volunteers": 2, "paused": None}, now=2000.0) == 1
assert wanted == [("video", V1, "20261201-120000-first"), ("details", V3, "20261201-120000-first"), ("search", "board lords", "20261201-120000-first")], wanted
st = devasks.status(root, "20261201-120000-first")
assert [(i["kind"], i["state"]) for i in st["items"]] == [("video", "queued"), ("video", "here"), ("details", "refused"), ("search", "queued")], st
assert st["volunteers"] == 2 and st["items"][1]["file"] == f"{V2}.mp4" and st["updated"] == 2000.0 and "error" in st["items"][2]
# nothing new: nothing asked again, nothing written
assert devasks.step(root, want, lambda k, key: known.get((k, key)), lambda: {"volunteers": 2, "paused": None}, now=2100.0) == 0 and len(wanted) == 3
assert devasks.status(root, "20261201-120000-first")["updated"] == 2000.0
# a video being fetched, then one that failed: said, and not asked for again; a search come
known[("video", V1)] = {"state": "fetching", "error": None}
known[("search", "board lords")] = {"state": "here", "results": [{"id": V1, "title": "Board Lords"}]}
assert devasks.step(root, want, lambda k, key: known.get((k, key)), now=2200.0) == 1
known[("video", V1)] = {"state": "failed", "error": "Private video"}
devasks.step(root, want, lambda k, key: known.get((k, key)), now=2300.0)
st = devasks.status(root, "20261201-120000-first")
assert [(i["state"], i.get("error")) for i in st["items"]][0] == ("failed", "Private video") and st["items"][3]["results"][0]["id"] == V1
assert len(wanted) == 3 and st["items"][2]["state"] == "refused"
assert devasks.held(root, 2300.0) == {V1, V2}
lst = devasks.listing(root, now=2300.0)
assert [(x["id"], x["open"], x["counts"]) for x in lst] == [("20261201-120000-first", True, {"video": [1, 2], "details": [0, 1], "search": [1, 1]})], lst
# closed by hand, or by its age: nothing more asked or held
assert devasks.held(root, 1000.0 + devasks.OPEN_DAYS * 86400 + 1) == set()
(root / "20261201-120000-first" / devasks.CLOSED).write_text("")
assert devasks.held(root, 2400.0) == set() and devasks.step(root, want, lambda k, key: None, now=2400.0) == 0
assert devasks.listing(root, now=2400.0)[0]["open"] is False

# ---- the tool: an ask's record, and its commands against a folder standing in for the server's home
assert ask.video_id("https://www.youtube.com/watch?v=D20XS_quEX0&t=4s") == "D20XS_quEX0" and ask.video_id("https://youtu.be/D20XS_quEX0") == "D20XS_quEX0"
assert ask.video_id("https://www.youtube.com/shorts/D20XS_quEX0") == "D20XS_quEX0" and ask.video_id("D20XS_quEX0x") is None and ask.video_id("vimeo.com/1") is None
rec = ask.build("TB2 pilot: videos!", "me", [V1, f"https://youtu.be/{V1}", V2], [V3], ["  tension   board 2 "], 1764633600.0)
assert rec["videos"] == [V1, V2] and rec["searches"] == ["tension board 2"] and ask.new_id(rec["title"], rec["at"]) == "20251202-000000-tb2-pilot-videos"
for bad in (lambda: ask.build("t", "", ["nope"], [], [], 1.0), lambda: ask.build("t", "", [], [], [], 1.0), lambda: ask.build("t", "", [], [], ["ab"], 1.0)):
    try:
        bad()
    except ValueError:
        continue
    raise AssertionError("an ask that should be refused")

home = TMP / "home"
ask.remote = lambda cmd, data=None, wait=0: subprocess.run(["sh", "-c", cmd], cwd=home, input=data, capture_output=True)


def local_copy(names, folder):
    for n in names:
        shutil.copy2(home / ask.VIDEOS / n, folder / n)
    return True


ask.copy = local_copy
assert ask.main(["new", "Dry", "--video", V1, "--dry-run"]) == 0 and not (home / ask.ASKS).exists()
import server  # noqa: E402  (after the folders' names are set)

server.init_db()
assert server.DEBUG == home / "bouldermesh" / "debug" and server.youtube_mod.VIDEO_CACHE == home / ask.VIDEOS
aid = ask.send(ask.build("Pilot", "tests", [V1, V2], [V3], ["tension board 2 mirror"], time.time()))
assert ask.ids() == [aid] and ask.fetch(aid)[1] is None and "not taken up" in ask.summary(*ask.fetch(aid))
assert ask.get(aid, TMP / "got") == 1

# ---- the server: volunteers asked under the purpose "dev", and what they bring found
assert server.dev_asks_step() == 1 and server.dev_asks_step() == 0
wants = server.VOLUNTEERS.q("SELECT t.kind, t.video_id, w.purpose, w.ref FROM wants w JOIN tasks t ON t.id=w.task ORDER BY t.kind, t.video_id")
assert [(w["kind"], w["video_id"], w["purpose"], w["ref"]) for w in wants] == [
    ("details", V3, "dev", aid), ("search", "tension board 2 mirror", "dev", aid), ("video", V1, "dev", aid), ("video", V2, "dev", aid)], wants
assert server.volunteer_rank("dev", aid) == 2 and server.volunteer_ready("dev", aid) is None
# an ask marked soon goes ahead of harvests' videos; one of too many videos can't be
soon = ask.send(ask.build("Soon", "tests", [V2], [], [], time.time() + 1, soon=True))
server._asks_soon["at"] = 0.0
assert server.volunteer_rank("dev", soon) == -1 and server.volunteer_rank("dev", aid) == 2 and server.volunteer_rank("harvest", "nope") >= 0
assert devasks.listing(server.DEBUG / "asks")[0]["soon"] is True and ask.main(["close", soon]) == 0
server._asks_soon["at"] = 0.0
assert server.volunteer_rank("dev", soon) == 2
try:
    ask.build("t", "", [f"{i:011d}" for i in range(26)], [], [], 1.0, soon=True)
    raise AssertionError("26 videos, soon")
except ValueError:
    pass
(server.DEBUG / "asks" / "20200101-000000-many").mkdir()
(server.DEBUG / "asks" / "20200101-000000-many" / "ask.json").write_text(json.dumps({"title": "Many", "at": time.time(), "soon": True, "videos": [f"{i:011d}" for i in range(26)]}))
assert devasks.read(server.DEBUG / "asks", "20200101-000000-many")["soon"] is False
(server.DEBUG / "asks" / "20200101-000000-many" / "closed").write_text("")
_, st, closed = ask.fetch(aid)
assert not closed and [i["state"] for i in st["items"]] == ["queued"] * 4 and st["volunteers"] == 0 and st["paused"] is None, st

info = {"url": f"https://www.youtube.com/watch?v={V1}", "title": "Board Lords", "duration": 12.0, "description": "d", "uploader": "Tension"}
part = TMP / "incoming.mp4"
part.write_bytes(b"video!")
server.volunteer_delivered({"kind": "video", "video_id": V1}, part, info)
server.volunteer_delivered({"kind": "search"}, None, {"query": "tension board 2 mirror", "results": [{"id": V2, "title": "TB2", "duration": 30}]})
server.volunteer_delivered({"kind": "details", "video_id": V3}, None, {**info, "url": f"https://www.youtube.com/watch?v={V3}", "title": "Three"})
server.VOLUNTEERS.q("UPDATE tasks SET state='failed', error='Private video' WHERE kind='video' AND video_id=?", V2)
assert server.dev_asks_step() == 1
_, st, _ = ask.fetch(aid)
by = {(i["kind"], i["key"]): i for i in st["items"]}
assert by["video", V1]["state"] == "here" and by["video", V1]["file"] == f"{V1}.mp4" and by["video", V1]["bytes"] == 6 and by["video", V1]["details"]["title"] == "Board Lords"
assert by["video", V2] == {"kind": "video", "key": V2, "asked": True, "state": "failed", "error": "Private video"}, by["video", V2]
assert by["details", V3]["details"]["title"] == "Three" and by["search", "tension board 2 mirror"]["results"][0]["id"] == V2
assert "1 of 2 videos here (1 failed)" in ask.summary(*ask.fetch(aid)) and "1 of 1 searches here" in ask.summary(*ask.fetch(aid))
assert next(a for a in server.admin_state()["volunteers"]["asks"] if a["id"] == aid)["counts"] == {"video": [1, 2], "details": [1, 1], "search": [1, 1]}

# the tool copies what's here, once
assert ask.get(aid, TMP / "got") == 1
assert (TMP / "got" / "videos" / f"{V1}.mp4").read_bytes() == b"video!" and json.loads((TMP / "got" / "videos" / f"{V1}.json").read_text())["title"] == "Board Lords"
assert json.loads((TMP / "got" / "status.json").read_text())["id"] == aid
copied = []
ask.copy = lambda names, folder: copied.extend(names) or True
ask.get(aid, TMP / "got")
assert copied == [], copied
assert ask.main(["status"]) == 0 and ask.main(["status", aid]) == 0

# an open ask's video isn't moved to the backup, however long it has sat; a closed ask's may be
old = time.time() - (server.CACHE_DAYS + 2) * 86400
os.utime(home / ask.VIDEOS / f"{V1}.mp4", (old, old))
assert f"cache/videos/{V1}.mp4" not in [p for p, _, _ in server.videos_done()]
assert ask.main(["close", aid]) == 0 and ask.fetch(aid)[2] and ask.main(["close", "20200101-000000-none"]) != 0
assert f"cache/videos/{V1}.mp4" in [p for p, _, _ in server.videos_done()]
assert server.dev_asks_step() == 0 and "closed" in ask.summary(*ask.fetch(aid))
print("ok")
