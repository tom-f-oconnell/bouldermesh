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

# a video at its full size: its sizes are asked first, once; it's fetched only if one of them is bigger than the cache's copy
(root / "20261201-160000-full").mkdir()
(root / "20261201-160000-full" / devasks.ASK).write_text(json.dumps({"title": "Full", "at": 3000.0, "full": [V1, V2], "sizes": [V3]}))
del wanted[:]
refuse.clear()
known.clear()
known[("full", V1)], known[("full", V2)] = {"state": "unsized"}, {"state": "unsized"}
look = lambda k, key: known.get((k, key))  # noqa: E731
assert devasks.step(root, want, look, now=3100.0) == 1
assert wanted == [("sizes", V1, "20261201-160000-full"), ("sizes", V2, "20261201-160000-full"), ("sizes", V3, "20261201-160000-full")], wanted
assert [(i["kind"], i["state"]) for i in devasks.status(root, "20261201-160000-full")["items"]] == [("full", "sizing"), ("full", "sizing"), ("sizes", "queued")]
assert devasks.step(root, want, look, now=3200.0) == 0 and len(wanted) == 3, "its sizes are asked for once"
known[("full", V1)] = {"state": "no bigger", "have": 1080, "tallest": 1080, "would": 1080}     # said, and there's nothing more to have
known[("full", V2)] = None                                                                     # said, and one is bigger: nothing is known of the video itself yet
known[("sizes", V3)] = {"state": "here", "sizes": [{"height": 2160, "bytes": 3 * 10**9}], "have": 720}
assert devasks.step(root, want, look, now=3300.0) == 1
assert wanted[3:] == [("full", V2, "20261201-160000-full")], wanted
st = devasks.status(root, "20261201-160000-full")
assert [(i["state"], i.get("asked")) for i in st["items"]] == [("no bigger", False), ("queued", True), ("here", True)], st
assert st["items"][0]["tallest"] == 1080 and st["items"][2]["sizes"][0]["height"] == 2160
assert devasks.held(root, 3300.0) == set(), "a full-size copy isn't the cache's"
(root / "20261201-170000-unsizable").mkdir()
(root / "20261201-170000-unsizable" / devasks.ASK).write_text(json.dumps({"title": "No sizes", "at": 3000.0, "full": [V3]}))
known[("full", V3)] = {"state": "unsized"}
devasks.step(root, want, look, now=3400.0)
known[("full", V3)] = {"state": "unsized", "task": "failed", "error": "Private video"}
devasks.step(root, want, look, now=3500.0)
assert devasks.status(root, "20261201-170000-unsizable")["items"][0]["state"] == "failed" and len(wanted) == 5
for name in ("20261201-160000-full", "20261201-170000-unsizable"):
    (root / name / devasks.CLOSED).write_text("")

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


def local_copy(names, folder, where=ask.VIDEOS):
    for n in names:
        shutil.copy2(home / where / n, folder / n)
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
ask.copy = lambda names, folder, where=ask.VIDEOS: copied.extend(names) or True
ask.get(aid, TMP / "got")
assert copied == [], copied
assert ask.main(["status"]) == 0 and ask.main(["status", aid]) == 0

# ---- a video at its full size: to a script a video like any other with a bigger format and size; kept beside the cache
import volunteers  # noqa: E402

got: list = []
b = volunteers.Broker(TMP / "broker" / "v.sqlite", TMP / "broker" / "files", lambda t, path, info: got.append((t["kind"], path and path.read_bytes(), info["title"])),
                      lambda *a: None, probe=lambda path: 12.0)
vol = b.get(b.add("carol")["id"])
assert b.want("full", V3, "dev", "a1") and b.want("video", V2, "dev", "a1")
views = {}
for _ in range(2):
    t = b.work(vol, "198.51.100.1", kinds=["video", "details", "search"])["task"]
    views[t["video_id"]] = t
    assert t["kind"] == "video", "a script is told it's a video"
    if t["video_id"] == V3:
        assert t["format"] == volunteers.FULL_FORMAT and t["max_filesize"] == "4000m" and "2160" in t["format"]
        assert b.part(vol, t["id"], 0, 6, "webm", b"video!") == 6      # one this size would be refused as a video
        assert b.finish(vol, t["id"], {"status": "ok", "info": {"title": "Full", "duration": 12.0}}) == {"ok": True}
    else:
        assert t["format"] == volunteers.VIDEO_FORMAT and t["max_filesize"] == "500m"
        try:
            b.part(vol, t["id"], 0, volunteers.MAX_VIDEO + 1, "mp4", b"x")
            raise AssertionError("a video over its size")
        except ValueError:
            pass
assert set(views) == {V2, V3} and got == [("full", b"video!", "Full")], got
assert b.q("SELECT count(*) AS n FROM checks", one=True)["n"] == 0, "no storyboard check of a full-size copy"
old_only = b.get(b.add("dave")["id"])
assert b.want("full", V1, "dev", "a1") and b.work(old_only, "198.51.100.2", kinds=["search"]).get("task") is None, "not to a script that fetches no videos"
try:
    big = b.work(old_only, "198.51.100.2", kinds=["video"])["task"]
    b.part(old_only, big["id"], 0, volunteers.FULL_MAX + 1, "mp4", b"x")
    raise AssertionError("over the full size's own limit")
except ValueError:
    pass

# the sizes YouTube has a video at, as scripts say them from version 18: kept clean, and what would come of them
sizes = [{"height": 1080, "width": 1920, "fps": 30, "bytes": 4 * 10**8, "codec": "avc1"}, {"height": 2160, "width": 3840, "fps": 29.97, "bytes": 2 * 10**9, "codec": "vp09.00.50"},
         {"height": 2160, "bytes": 5 * 10**9, "codec": "av01"}, {"height": "tall"}, "nonsense", {"height": 720, "bytes": None, "url": "https://example.com/leak"}]
clean = volunteers.clean_sizes(sizes)
assert [(f["height"], f["bytes"], f["codec"]) for f in clean] == [(2160, 5 * 10**9, "av01"), (2160, 2 * 10**9, "vp09"), (1080, 4 * 10**8, "avc1"), (720, None, "")], clean
assert all(set(f) == {"height", "width", "fps", "bytes", "codec"} for f in clean) and clean[1]["fps"] == 29 and volunteers.clean_sizes("no") == []
assert volunteers.would_come(clean) == 1080 and volunteers.would_come(clean, full=True) == 2160
assert volunteers.would_come([f for f in clean if f["bytes"] != 2 * 10**9], full=True) == 1080, "a 2160p too big to send isn't what comes"
assert volunteers.would_come([{"height": 4320, "bytes": 10**9}], full=True) is None and volunteers.would_come([{"height": 1080, "bytes": 9 * 10**8}, {"height": 480, "bytes": None}]) == 480
# asked of a script that says them, and only of one: an older script isn't given the task, and one that says none fails it
assert b.sizes(V1) is None and b.want("sizes", V1, "dev", "a2")
assert b.work(old_only, "198.51.100.2", kinds=["details", "search"]).get("task") is None
eve = b.get(b.add("eve")["id"])
t = b.work(eve, "198.51.100.3", kinds=["video", "details", "sizes"])["task"]
assert (t["kind"], t["video_id"]) == ("sizes", V1), t
assert b.finish(eve, t["id"], {"status": "ok", "info": {"title": "One", "duration": 12.0}}) == {"ok": False} and b.sizes(V1) is None
t = b.work(eve, "198.51.100.3", kinds=["video", "details", "sizes"])["task"]
assert b.finish(eve, t["id"], {"status": "ok", "info": {"title": "One", "duration": 12.0}, "sizes": sizes, "came": None}) == {"ok": True}
assert [f["height"] for f in b.sizes(V1)] == [2160, 2160, 1080, 720] and len(got) == 2 and got[-1][0] == "sizes", got
# and said with a video's details too
assert b.want("details", V2, "dev", "a2")
t = b.work(eve, "198.51.100.3", kinds=["video", "details", "sizes"])["task"]
b.finish(eve, t["id"], {"status": "ok", "info": {"title": "Two", "duration": 12.0}, "sizes": [{"height": 480, "bytes": 10**7}], "came": [854, 480]})
assert b.sizes(V2) == [{"height": 480, "width": None, "fps": None, "bytes": 10**7, "codec": ""}] and b.sizes(V3) is None
assert "came" in json.loads(b.q("SELECT info FROM tasks WHERE id=?", t["id"], one=True)["info"])

# an ask for one at its full size: its sizes first, then only the video that has a bigger one
full_ask = ask.send(ask.build("Full", "tests", [], [], [], time.time() + 2, full=[V3, V1], sizes=[V2]))
assert server.dev_asks_step() == 1
kinds = lambda: sorted((w["kind"], w["video_id"]) for w in server.VOLUNTEERS.q(  # noqa: E731
    "SELECT t.kind, t.video_id FROM wants w JOIN tasks t ON t.id=w.task WHERE w.ref=?", full_ask))
assert kinds() == [("sizes", V1), ("sizes", V2), ("sizes", V3)], kinds()
assert [i["state"] for i in ask.fetch(full_ask)[1]["items"]] == ["sizing", "sizing", "queued"]
said = {V3: sizes, V1: [{"height": 1080, "bytes": 3 * 10**8}, {"height": 720, "bytes": 10**8}], V2: [{"height": 1440, "bytes": 10**9}]}
for vid, given in said.items():
    server.VOLUNTEERS.q("UPDATE tasks SET state='done', finished=?, info=? WHERE kind='sizes' AND video_id=?", time.time(),
                        json.dumps({"title": "T", "sizes": volunteers.clean_sizes(given)}), vid)
assert server.dev_asks_step() == 1
assert kinds() == [("full", V3), ("sizes", V1), ("sizes", V2), ("sizes", V3)], kinds()
items = ask.fetch(full_ask)[1]["items"]
assert [i["state"] for i in items] == ["queued", "no bigger", "here"] and items[1]["tallest"] == 1080 and items[1]["have"] == 1080, items
assert items[2]["sizes"][0]["height"] == 1440 and items[2].get("have") is None
assert ask.sizes_line(volunteers.clean_sizes(sizes), 1080) == "2160p 5.00 GB, 1080p 0.40 GB, 720p; the cache's copy is 1080p"
assert "1 with nothing bigger" in ask.summary(*ask.fetch(full_ask)) and "1 of 1 videos' sizes here" in ask.summary(*ask.fetch(full_ask))
part = TMP / "incoming-full.webm"
part.write_bytes(b"much bigger")
server.volunteer_delivered({"kind": "full", "video_id": V3}, part, {**info, "url": f"https://www.youtube.com/watch?v={V3}", "title": "Three, at 2160p"})
assert (home / ask.FULL / f"{V3}.webm").read_bytes() == b"much bigger" and not (home / ask.VIDEOS / f"{V3}.webm").exists(), "beside the cache, not in it"
assert server.dev_asks_step() == 1
item = ask.fetch(full_ask)[1]["items"][0]
assert item["kind"] == "full" and item["state"] == "here" and item["file"] == f"{V3}.webm" and item["details"]["title"] == "Three, at 2160p", item
ask.copy = lambda names, folder, where=ask.VIDEOS: [shutil.copy2(home / where / n, folder / n) for n in names] is not None
assert ask.get(full_ask, TMP / "got-full") == 1 and (TMP / "got-full" / "full" / f"{V3}.webm").read_bytes() == b"much bigger"
assert "1 of 2 videos at full size here (1 with nothing bigger)" in ask.summary(*ask.fetch(full_ask)), ask.summary(*ask.fetch(full_ask))
assert ask.main(["status", full_ask]) == 0 and ask.main(["close", full_ask]) == 0
for bad in (lambda: ask.build("t", "", [], [], [], 1.0, full=[f"{i:011d}" for i in range(7)]), lambda: ask.build("t", "", [], [], [], 1.0, full=["nope"])):
    try:
        bad()
        raise AssertionError("an ask for full-size videos that should be refused")
    except ValueError:
        pass

# an open ask's video isn't moved to the backup, however long it has sat; a closed ask's may be
old = time.time() - (server.CACHE_DAYS + 2) * 86400
os.utime(home / ask.VIDEOS / f"{V1}.mp4", (old, old))
assert f"cache/videos/{V1}.mp4" not in [p for p, _, _ in server.videos_done()]
assert ask.main(["close", aid]) == 0 and ask.fetch(aid)[2] and ask.main(["close", "20200101-000000-none"]) != 0
assert f"cache/videos/{V1}.mp4" in [p for p, _, _ in server.videos_done()]
assert server.dev_asks_step() == 0 and "closed" in ask.summary(*ask.fetch(aid))
print("ok")
