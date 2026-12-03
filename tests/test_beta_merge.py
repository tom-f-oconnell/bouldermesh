#!/usr/bin/env python3
"""Videos merged as one in the lists of beta (beta.merge_videos(), split_videos()): which are under which as the
viewer is sent them, a merge taking in one made before, splitting, the changes noted to put back, a card counting
them as one beta, and an account merging only its own uploads (server.own_videos()). In-process, with no jobs run.

    python3 tests/test_beta_merge.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-betamerge-")
os.environ["DATA_DIR"] = tmp

import beta  # noqa: E402
import server  # noqa: E402

server.init_db()
q = server.q
MID = "aaaaaaaaaaaa"
d = server.MESHES / MID
d.mkdir(parents=True)
q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", MID, "Rock", "mesh.glb", "upload", 1.0, write=True)
for pid, user in (("b00000000001", "u1"), ("b00000000002", "u2")):
    q("INSERT INTO projects(id,name,created,kind,user_id) VALUES(?,?,?,?,?)", pid, pid, 1.0, "user", user, write=True)
hs = [{"id": i, "p": [0, i, 0], "role": "hand"} for i in range(3)]
tags = ["11111111", "22222222", "33333333", "44444444", "55555555"]
urls = ["upload:b00000000001/a.mp4", "upload:b00000000001/b.mp4", "upload:b00000000001/c.mp4", "upload:b00000000002/d.mp4", "yt1"]
beta.save(d, {"status": "done", "videos": [{"url": u, "tag": t, "holds": [dict(h) for h in hs]} for t, u in zip(tags, urls)]})


def shown(editor: bool = True) -> dict:
    return {v["tag"]: v for v in beta.apply_edits(beta.load(d), beta.load_edits(d), editor)["videos"]}


# --- merging: the first in the mesh's beta is the one the rest are under, all renamed
beta.edit_video(d, "22222222", {"hold": {"id": 0, "role": "foot"}})
got = beta.merge_videos(d, ["33333333", "22222222"], "  TS ", "Ana")
assert set(got) == {"22222222", "33333333"} and got["22222222"]["merged"] == ["33333333"] and got["33333333"]["into"] == "22222222", got
v = shown()
assert v["22222222"]["merged"] == ["33333333"] and v["33333333"]["into"] == "22222222" and "into" not in v["11111111"], v
assert v["22222222"]["label"] == v["33333333"]["label"] == "TS"
assert v["22222222"]["holds"][0]["role"] == "foot", "its own edits kept"
# one more, with one of those merged: the whole lot comes, under the first
beta.merge_videos(d, ["11111111", "33333333"], "", "Ana")
v = shown()
assert v["11111111"]["merged"] == ["22222222", "33333333"] and v["22222222"]["into"] == v["33333333"]["into"] == "11111111", v
assert v["22222222"]["label"] == "TS" and v["11111111"].get("label") != "TS", "no name: each keeps its own"
try:
    beta.merge_videos(d, ["44444444"])
    raise AssertionError("one video alone")
except ValueError:
    pass
try:
    beta.merge_videos(d, ["44444444", "99999999"])
    raise AssertionError("a video not in the beta")
except ValueError:
    pass
# the one they're under hidden: to a visitor the others show one by one
beta.edit_video(d, "11111111", {"hidden": True})
v = shown(editor=False)
assert "11111111" not in v and "into" not in v["22222222"] and "into" not in v["33333333"], v
beta.edit_video(d, "11111111", {"hidden": False})
print("merging OK")

# --- a card counts videos merged as one beta
assert server.beta_public(MID, beta.load(d), []) == {"holds": 15, "betas": 3}, server.beta_public(MID, beta.load(d), [])
print("card count OK")

# --- split: one by one again, names and hold edits kept
got = beta.split_videos(d, "33333333", "Ana")
assert set(got) == {"11111111", "22222222", "33333333"}, got
v = shown()
assert not any("into" in x or "merged" in x for x in v.values()), v
assert v["22222222"]["label"] == "TS" and v["22222222"]["holds"][0]["role"] == "foot"
assert beta.split_videos(d, "44444444") == {}, "nothing merged with it"
assert "11111111" not in beta.load_edits(d) or not beta.load_edits(d)["11111111"].get("merged")
print("split OK")

# --- undo: the last merge or split taken back, names as before it unless given since, other edits kept
beta.undo_merge(d, "22222222", "Ana")          # the split above
v = shown()
assert v["11111111"]["merged"] == ["22222222", "33333333"] and v["22222222"]["into"] == "11111111", v
beta.undo_merge(d, "11111111", "Ana")          # the second merge: 22/33 merged under 22 again, named TS
v = shown()
assert v["22222222"]["merged"] == ["33333333"] and "into" not in v["11111111"] and "merged" not in v["11111111"], v
assert v["22222222"]["holds"][0]["role"] == "foot", "hold edits kept"
beta.edit_video(d, "33333333", {"name": "Given since"})
beta.undo_merge(d, "22222222", "Ana")          # the first merge: unnamed again, but the name given since kept
v = shown()
assert not any("into" in x or "merged" in x for x in v.values()), v
assert "label" not in v["22222222"] and v["33333333"]["label"] == "Given since", v
assert v["22222222"]["holds"][0]["role"] == "foot"
try:
    beta.undo_merge(d, "22222222")
    raise AssertionError("nothing left to take back")
except ValueError:
    pass
beta.merge_videos(d, ["22222222", "33333333"], "A")
beta.merge_videos(d, ["11111111", "33333333"], "B")
try:
    beta.undo_merge(d, "11111111")         # 11's last is the second merge, but 22/33 took part in it too: fine
    beta.merge_videos(d, ["22222222", "33333333"], "C")
    beta.undo_merge(d, "11111111")         # 11 wasn't in the last: its undo's tags no longer match theirs
    raise AssertionError("merged again since")
except ValueError:
    pass
beta.undo_merge(d, "22222222")
beta.undo_merge(d, "22222222")
assert not any("into" in x or "merged" in x for x in shown().values()), shown()
for i in range(beta.UNDO_MOST + 5):
    beta.merge_videos(d, ["22222222", "33333333"]) if i % 2 == 0 else beta.split_videos(d, "22222222")
depth, e = 0, beta.load_edits(d)["22222222"]
while e.get("undo"):
    depth, e = depth + 1, e["undo"]["was"]
assert depth == beta.UNDO_MOST, depth
for i in range(beta.UNDO_MOST + 5):
    try:
        beta.undo_merge(d, "22222222")
    except ValueError:
        break
for t in tags[:3]:
    beta.edit_video(d, t, {"name": None})
print("undo OK")

# --- noted, and put back one video at a time
ANA = {"id": "a1", "name": "Ana", "role": "editor"}
server.changing_videos(ANA, MID, "videos merged", lambda: beta.merge_videos(d, ["44444444", "55555555"], "GB", "Ana"))
rows = q("SELECT * FROM changes WHERE kind='beta-video' AND what LIKE 'videos merged%' ORDER BY id")
assert {r["target"] for r in rows} == {"44444444", "55555555"}, [dict(r) for r in rows]
for r in rows:
    server.revert_change(r["id"])
assert not beta.load_edits(d).get("44444444") and not beta.load_edits(d).get("55555555"), beta.load_edits(d)
print("changes OK")

# --- an account merges its own uploads alone
U1, U2 = {"id": "u1", "name": "Bo"}, {"id": "u2", "name": "Cy"}
assert server.own_videos(MID, ["11111111", "22222222"], U1)
assert not server.own_videos(MID, ["11111111", "44444444"], U1), "another account's upload"
assert not server.own_videos(MID, ["11111111", "55555555"], U1), "a web video"
assert not server.own_videos(MID, ["11111111"], None)
beta.merge_videos(d, ["11111111", "44444444"], "x")
assert not server.own_videos(MID, ["11111111"], U1), "one merged with it is another's"
assert not server.own_videos(MID, ["44444444"], U2)
print("own videos OK")

# --- carried to another mesh of the same rock
moved = beta.moved_edits(beta.load_edits(d))
assert moved["11111111"]["merged"] == ["44444444"] and moved["44444444"]["into"] == "11111111", moved
print("ALL BETA MERGE TESTS PASSED")
