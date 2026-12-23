#!/usr/bin/env python3
"""The kept /api/meshes (server._mesh_list_for()): fresh copies, an older one given while it's made again in the
background, a change waited for only by who made it, rows for links, copies saved for the next start, and the counts
of each. Offline, with the list's making stubbed.

    python3 tests/test_mesh_list.py
"""
from __future__ import annotations

import os
import pathlib
import json
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-meshlist-")

import server  # noqa: E402

made: list[int] = []
mark = ["1"]
release = threading.Event()


def make(slow: bool = False):
    if slow:
        release.wait(10)
    made.append(len(made) + 1)
    return {"n": made[-1]}


def main() -> None:
    server.meshes_mark = lambda: mark[0]
    server.MESH_LIST_TTL = 0.3
    get = lambda slow=False: server._mesh_list_for(None, server.MESH_LIST_TTL, lambda: make(slow))  # noqa: E731

    assert get() == b'{"n": 1}' and get() == b'{"n": 1}', "made once, then kept"
    s = server.mesh_list_stats()
    assert (s["waited"], s["fresh"], s["made"]) == (1, 1, 1), s

    # past its time: the older copy at once, made again in the background, at most one making at a time
    time.sleep(0.35)
    began = time.monotonic()
    assert get(slow=True) == b'{"n": 1}' and get(slow=True) == b'{"n": 1}' and time.monotonic() - began < 0.5
    assert len(server._mesh_lists_making) == 1
    release.set()
    for _ in range(100):
        if not server._mesh_lists_making:
            break
        time.sleep(0.02)
    assert get() == b'{"n": 2}', "the new copy once made"
    s = server.mesh_list_stats()
    assert (s["older"], s["made"]) == (2, 2), s

    # a mesh made: the older copy still, until the new one's made
    mark[0] = "2"
    release.clear()
    assert get(slow=True) == b'{"n": 2}'
    # an editor's change meanwhile: others get the older copy, made again in the background; the editor waits for a
    # making begun since, not the one begun before the change
    server.forget_mesh_list(("editor", "e1"))
    assert get() == b'{"n": 2}', "others aren't kept waiting by another's change"
    mine = server._mesh_list_for(None, server.MESH_LIST_TTL, make, ("editor", "e1"))
    assert mine == b'{"n": 3}', mine
    release.set()
    for _ in range(100):
        if not server._mesh_lists_making:
            break
        time.sleep(0.02)
    assert get() == b'{"n": 3}', "the making begun before the change isn't kept over the one begun since"
    assert server._mesh_lists_kept[None].began >= server._mesh_list_changes[("editor", "e1")]

    # a page that didn't find a mesh it was told of (current): a copy lacking meshes made since is waited past, through
    # the making under way if it began since, or one of its own
    server.MESH_LIST_TTL = 60
    time.sleep(0.2)     # the making begun before the editor's change, no longer listed, ends
    had, n = get(), len(made)
    mark[0] = "3"
    release.clear()
    assert get(slow=True) == had, "others get the older copy"
    release.set()
    got = server._mesh_list_for(None, server.MESH_LIST_TTL, make, None, current=True)
    assert got == json.dumps({"n": n + 1}).encode() and len(made) == n + 1, ("the making under way", got, made)
    mark[0] = "4"
    release.clear()
    assert get(slow=True) == got
    mark[0] = "5"      # changed again since that making began: one of its own
    mine = server._mesh_list_for(None, server.MESH_LIST_TTL, make, None, current=True)
    assert mine == json.dumps({"n": n + 2}).encode(), (mine, made)
    release.set()
    for _ in range(100):
        if not server._mesh_lists_making:
            break
        time.sleep(0.02)
    assert server._mesh_list_for(None, 60, make, None, current=True) == mine, "a current copy at once"

    # rows for links, and a copy saved and read back by the next start
    server.MESH_LIST_SAVE_EVERY = 0
    rows = [{"id": "a1", "climbs": [{"id": "c1"}]}, {"id": "b2", "adds_to": "a1", "boulder_climbs": [{"id": "c2"}]}]
    key = (True, "e1")
    server._mesh_list_for(key, 5, lambda: rows)
    assert server._mesh_list_for(key, 5, lambda: []) == json.dumps(rows).encode(), "the same JSON as made whole"
    assert [json.loads(r)["id"] for r in server.list_rows(key, climbs=["c2"])] == ["b2", "a1"], "with the mesh it adds to"
    assert [json.loads(r)["id"] for r in server.list_rows(key, ["a1"], ["c1"])] == ["a1"]
    assert server.list_rows(key, ["zz"]) == [] and server.list_rows((True, "nobody"), ["a1"]) is None
    # what an account's or editor's copy lacks (one not asked for in days), from visitors' copy, fresher
    import concurrent.futures
    was, file = server._mesh_lists_kept.get(None), server.MESH_LIST_SAVED / "visitors.json"
    was_saved = file.read_bytes()
    server._make_mesh_list(None, lambda: [{"id": "v9", "climbs": [{"id": "c9"}]}], time.time(), concurrent.futures.Future())
    assert [json.loads(r)["id"] for r in server.list_rows(key, ["a1", "v9"])] == ["a1", "v9"], "the rest from visitors'"
    assert [json.loads(r)["id"] for r in server.list_rows(key, climbs=["c9"])] == ["v9"]
    assert [json.loads(r)["id"] for r in server.list_rows((False, "nobody"), ["v9"])] == ["v9"], "none of its own"
    server._mesh_lists_kept[None] = was
    file.write_bytes(was_saved)
    saved = sorted(f.name for f in server.MESH_LIST_SAVED.glob("*.json"))
    assert saved == ["editor-e1.json", "visitors.json"], saved
    server._mesh_lists_kept.clear()
    assert server.load_mesh_lists() == 2
    hold, began = threading.Event(), time.monotonic()
    assert server._mesh_list_for(key, 5, lambda: (hold.wait(10), [])[1]) == json.dumps(rows).encode(), "the saved copy at once"
    assert time.monotonic() - began < 0.5 and key in server._mesh_lists_making, "while it's made again"
    hold.set()

    # the areas' list and the apps': saved for the next start too, given from that at once, and left out of the counts
    counts = server.mesh_list_stats()
    for key, kept_by, making in (("campaigns", server.kept_campaigns, "campaigns_listed"), ("capture", server.kept_capture_meshes, "capture_meshes")):
        one = [{"id": "a1", "name": "Alpha", "climbs": ["Alpha V2"]}]     # climbs as the apps have them: names
        setattr(server, making, lambda: one)
        server._mesh_lists_kept.pop(key, None)
        server.MESH_LIST_SAVED.mkdir(parents=True, exist_ok=True)
        server._mesh_list_saved.pop(key, None)
        assert json.loads(kept_by()) == one, key
        assert (server.MESH_LIST_SAVED / f"{key}.json").is_file(), key
        server._mesh_lists_kept.clear()
        assert server.load_mesh_lists() >= 1 and server._mesh_lists_kept[key].rows is None, key
        hold = threading.Event()
        setattr(server, making, lambda: (hold.wait(10), [])[1])
        assert json.loads(kept_by()) == one, f"{key}: the saved copy at once"
        hold.set()
        for _ in range(100):
            if key not in server._mesh_lists_making:
                break
            time.sleep(0.02)
        assert kept_by() == b"[]", f"{key}: then the new one"
        setattr(server, making, lambda: one)
        server.forget_mesh_list(("account", "u1"))
        assert json.loads(kept_by(("account", "u1"))) == one, f"{key}: who changed something waits for a copy begun since"
    after = server.mesh_list_stats()
    assert all(after[k] == counts[k] for k in ("fresh", "older", "waited")), (counts, after)

    day = server.mesh_list_note()
    assert day and day.startswith("The list of meshes: ") and "waited for it" in day, day
    assert server.mesh_list_note() is None, "the day's counts start again"
    answer_forgets()
    copies_now()
    rows_saved()
    list_reads()
    print("mesh list OK")


def rows_saved() -> None:
    """The meshes' rows as read from their files, saved with visitors' list and listed from that by the next start
    while their folders are as they were, each read again in the background; not those of other fields, nor of meshes
    gone."""
    import shutil
    mid = "r0w5r0w5r0w5"
    d = server.MESHES / mid
    (d / "sub").mkdir(parents=True)
    r = {"id": mid, "source": "project:x", "filename": "mesh.glb", "adds_to": None, "replaced_by": None, "hidden": None}
    read = []
    real = (server.is_splat_only, server.splat_only_fields, server.refresh_rows)
    server.is_splat_only = lambda source: True      # the shortest way through mesh_files_fields(), each reading counted
    server.splat_only_fields = lambda row: read.append(row["id"]) or row.update(
        {k: None for k in server.MESH_ROW_FIELDS}, v="v1", pack={"full": 5}, view=[1.0, 2.5], uploads=[])
    server.refresh_rows = lambda: None
    try:
        server.mesh_files_fields(dict(r))
        assert read == [mid]
        server.MESH_LIST_SAVE_EVERY = 0
        server._save_mesh_list(None, server._kept_list("m", time.time(), [{"id": mid}]))
        assert server.MESH_ROWS_SAVED.is_file(), "saved with visitors' list"
        server._mesh_rows.clear()
        assert server.load_mesh_rows() == 1
        row = dict(r)
        server.mesh_files_fields(row)
        assert read == [mid] and row["v"] == "v1" and row["view"] == [1.0, 2.5], ("listed as saved, not read", read, row)
        assert mid in server._rows_due, "and read again in the background"
        server._rows_due.clear()
        (d / "sub" / "new.json").write_text("{}")
        os.utime(d / "sub", ns=(1, 1))     # its subfolder changed since: read again
        server._mesh_rows.clear()
        assert server.load_mesh_rows() == 1
        server.mesh_files_fields(dict(r))
        assert read == [mid, mid], read
        saved = json.loads(server.MESH_ROWS_SAVED.read_text())
        server.MESH_ROWS_SAVED.write_text(json.dumps({**saved, "fields": ["texture"]}))
        server._mesh_rows.clear()
        assert server.load_mesh_rows() == 0, "rows of other fields"
        server.MESH_ROWS_SAVED.write_text(json.dumps(saved))
        shutil.rmtree(d)
        assert server.load_mesh_rows() == 0, "a mesh gone"
    finally:
        server.is_splat_only, server.splat_only_fields, server.refresh_rows = real
        server._rows_due.clear()
        server._mesh_rows.clear()


def list_reads() -> None:
    """What the list reads of each mesh's files for each making, kept while they're as they were: its folder's subfolders
    (_mesh_stamp()), a boulder's project's record of its climbs (pooled_record()), a pooled mesh's views and rest
    record (pooled_files())."""
    import shutil
    mid = "l157l157l157"
    d = server.MESHES / mid
    (d / "a").mkdir(parents=True)
    first = server._mesh_stamp(mid)
    assert [x[0] for x in first[1:]] == ["a"], first
    (d / "b").mkdir()       # a subfolder added: the folder's time changes, and it's found
    os.utime(d, ns=(5, 5))
    assert [x[0] for x in server._mesh_stamp(mid)[1:]] == ["a", "b"]
    os.utime(d / "b", ns=(7, 7))    # one's own change
    assert server._mesh_stamp(mid)[-1] == ("b", 7)
    listed = []
    real_scandir = server.os.scandir
    server.os.scandir = lambda path: listed.append(path) or real_scandir(path)
    try:
        server._mesh_stamp(mid)
        assert not listed, "the folder unchanged: its subfolders not looked for again"
    finally:
        server.os.scandir = real_scandir

    pdir = server.PROJECTS / "untr1edprj01"
    pdir.mkdir(parents=True)
    assert server.pooled_record(pdir) is None, "no record of its climbs"
    (pdir / server.CLIMBS_FILE).write_text(json.dumps({"climbs": [{"id": "c1", "projects": ["h1"]}, {"id": "c2", "projects": ["h2"]}],
                                                      "page_problems": 4}))
    (pdir / "sources.json").write_text(json.dumps({"files": [{"file": "1.jpg", "pooled_from": "h1"}]}))
    assert server.pooled_record(pdir) == ({"c1"}, 4)
    reads = []
    real_loads = server.json.loads
    server.json.loads = lambda s, *a, **k: reads.append(1) or real_loads(s, *a, **k)
    try:
        assert server.pooled_record(pdir) == ({"c1"}, 4) and not reads, "kept while they're as they were"
        (pdir / "sources.json").write_text(json.dumps({"files": [{"file": "1.jpg", "pooled_from": "h1", "also_in": ["h2"]}]}))
        assert server.pooled_record(pdir) == ({"c1", "c2"}, 4) and reads, "read again once changed"
    finally:
        server.json.loads = real_loads

    stamp = server._mesh_stamp(mid)
    (d / "views.json").write_text(json.dumps({"climbs": {"c1": {"photos": 3}}}))
    server.save_rest(mid, {"apart": ["c2"]})
    stamp = server._mesh_stamp(mid)
    assert server.pooled_files(mid, stamp, True) == ({"climbs": {"c1": {"photos": 3}}}, {"apart": ["c2"]})
    assert server.pooled_files(mid, stamp, False) == ({"climbs": {"c1": {"photos": 3}}}, None), "a pool's: no rest record"
    (d / "views.json").write_text("{}")     # written in place, with no change to the folder: kept, till MESH_ROW_TTL
    assert server.pooled_files(mid, stamp, False)[0] == {"climbs": {"c1": {"photos": 3}}}
    was = server.MESH_ROW_TTL
    server.MESH_ROW_TTL = 0
    try:
        assert server.pooled_files(mid, stamp, False)[0] == {}, "read again after MESH_ROW_TTL"
    finally:
        server.MESH_ROW_TTL = was
    os.replace(d / "views.json", d / "v.tmp")
    os.replace(d / "v.tmp", d / "views.json")
    os.utime(d, ns=(9, 9))
    stamp2 = server._mesh_stamp(mid)
    assert stamp2 != stamp and server.pooled_files(mid, stamp2, False)[0] == {}
    shutil.rmtree(d)
    assert server._mesh_stamp(mid) == (), "gone"
    shutil.rmtree(pdir)


def copies_now() -> None:
    """A link's mesh, its row in a kept copy from before its copies for viewing were made: given with them as they are
    now (with_copies_now()), and its version with them; the rest of the rows as kept."""
    real = (server.q, server.texture_mode, server.pack_info, server.mesh_version, server.tiles_coming)
    server.q = lambda sql, *a, one=False, write=False: {"id": "p1", "source": "project:x", "filename": "mesh.glb"} if one else []
    server.texture_mode = lambda mid, source: "full"
    server.pack_info = lambda r: {"full": 5}
    server.mesh_version = lambda mid, mode, filename: "new"
    server.tiles_coming = lambda mid: False
    try:
        old = [json.dumps({"id": "p1", "filename": "mesh.glb", "pack": None, "v": "old", "tiles_coming": True}).encode(), b'{"id": "q2"}']
        got = server.with_copies_now(old, "p1")
        assert json.loads(got[0]) == {"id": "p1", "filename": "mesh.glb", "pack": {"full": 5}, "v": "new"} and got[1:] == old[1:], got
        packed = [json.dumps({"id": "p1", "filename": "mesh.glb", "pack": {"full": 1}, "v": "a"}).encode()]
        assert server.with_copies_now(packed, "p1") is packed, "a row with its copies is given as kept"
        assert server.with_copies_now(old, "q2") is old, "another mesh's link"
        server.pack_info = lambda r: None
        assert server.with_copies_now(old, "p1") is old, "none made yet: as kept"
        assert server.with_copies_now(None, "p1") is None and server.with_copies_now([], "p1") == []
    finally:
        server.q, server.texture_mode, server.pack_info, server.mesh_version, server.tiles_coming = real


def answer_forgets() -> None:
    """A change's answer is sent only once the lists are forgotten: the page asks for the list as soon as it has the
    answer, and that asking was given the copy from before the change (a mesh hidden as a failure, Dec 2026)."""
    h = server.Handler.__new__(server.Handler)
    h.command, h.path, h.began, h.request_version = "POST", "/api/meshes/abc/hide", 0.0, "HTTP/1.1"
    h.is_editor, h.who = (lambda: True), (lambda: None)
    order = []
    real = server.forget_mesh_list
    server.forget_mesh_list = lambda who=None: order.append(("forget", who))
    try:
        h.log_request = lambda *a: None
        h._headers_buffer = []
        orig = server.BaseHTTPRequestHandler.send_response_only
        server.BaseHTTPRequestHandler.send_response_only = lambda self, *a: order.append(("answer",))
        try:
            h.send_response(200)
            h.command = "GET"
            h.send_response(200)
            h.command, h.path = "POST", "/api/account/prefs"     # an account's page settings: no change to the list
            h.send_response(200)
        finally:
            server.BaseHTTPRequestHandler.send_response_only = orig
    finally:
        server.forget_mesh_list = real
    assert [o[0] for o in order] == ["forget", "answer", "answer", "answer"], order

    # a mesh to be split into tiles: its tiles queued, or its textures being grouped by place first (a big one's alone)
    real_rank = server.repack_rank
    server.repack_rank = lambda mid: {"g": (0, -server.tiles_mod.LEAST), "small": (0, -10), "plain": (1, -10**7)}[mid]
    try:
        server._tiles_busy.add("t"); server._repack_busy.update({"g", "small", "plain"})
        assert [server.tiles_coming(m) for m in ("t", "g", "small", "plain", "none")] == [True, True, False, False, False]
    finally:
        server.repack_rank = real_rank
        server._tiles_busy.discard("t"); server._repack_busy.difference_update({"g", "small", "plain"})


if __name__ == "__main__":
    main()
