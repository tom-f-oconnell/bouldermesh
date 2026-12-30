#!/usr/bin/env python3
"""Editors' changes to a video's holds (beta.edit_video(), apply_edits()): role, type and place merged into one entry
per hold, drop and keep, reset, bad input refused, a re-found hold still matched, moves carried to another mesh, and
changes kept on holds grouped again.
In-process, with no server or jobs.

    python3 tests/test_beta_hold_edits.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import beta  # noqa: E402

d = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-holdedits-"))
TAG = "11111111"
hs = [{"id": i, "p": [0.0, float(i), 0.0], "role": "hand"} for i in range(4)]
beta.save(d, {"status": "done", "videos": [{"url": "u", "tag": TAG, "holds": [dict(h) for h in hs]}]})


def edit(**hold):
    return beta.edit_video(d, TAG, {"hold": hold}, "Ed")


def held() -> dict:
    return beta.load_edits(d)[TAG]["holds"]


def shown(editor: bool = True) -> list[dict]:
    return beta.apply_edits(beta.load(d), beta.load_edits(d), editor)["videos"][0]["holds"]


# --- role, type and place merge into one entry, keyed by where the hold was found
edit(id=0, role="foot")
edit(id=0, type="crimp")
edit(id=0, to=[0.1, 0.0, 0.2])
assert list(held()) == [beta.hold_id([0.0, 0.0, 0.0])], held()
c = held()[beta.hold_id([0.0, 0.0, 0.0])]
assert (c["role"], c["type"], c["to"], c["p"]) == ("foot", "crimp", [0.1, 0.0, 0.2], [0.0, 0.0, 0.0]), c
h = shown()[0]
assert (h["role"], h["found_role"], h["edited"], h["type"], h["type_edited"]) == ("foot", "hand", True, "crimp", True), h
assert h["p"] == [0.1, 0.0, 0.2] and h["found_p"] == [0.0, 0.0, 0.0] and h["moved"] and "found_type" not in h, h
edit(id=0, type="jug")
assert held()[beta.hold_id([0.0, 0.0, 0.0])]["type"] == "jug" and len(held()) == 1, "a new type in place of the old"
edit(id=0, type=None)
c = held()[beta.hold_id([0.0, 0.0, 0.0])]
assert "type" not in c and c["role"] == "foot" and c["to"], "type cleared, the rest kept"
print("merge OK")

# --- drop and keep: drop wins over all, takes keep away; a role brings a dropped hold back
edit(id=1, keep=True)
edit(id=1, type="sloper")
c = held()[beta.hold_id([0.0, 1.0, 0.0])]
assert c.get("keep") and c["type"] == "sloper", c
edit(id=1, drop=True)
c = held()[beta.hold_id([0.0, 1.0, 0.0])]
assert c.get("drop") and "keep" not in c and c["type"] == "sloper", c
assert shown()[1]["dropped"] and len(shown(False)) == 3, "left out for visitors"
edit(id=1, role="start")
c = held()[beta.hold_id([0.0, 1.0, 0.0])]
assert "drop" not in c and c["role"] == "start" and c["type"] == "sloper", c
assert not shown()[1].get("dropped") and shown()[1]["role"] == "start"
print("drop and keep OK")

# --- reset: as found, the entry gone
edit(id=1, reset=True)
assert beta.hold_id([0.0, 1.0, 0.0]) not in held() and "type" not in shown()[1] and shown()[1]["role"] == "hand"
print("reset OK")

# --- bad input refused, nothing changed
before = beta.load_edits(d)[TAG]["holds"]
for bad in ({"type": "blob"}, {"to": [0, 1]}, {"to": [0, float("nan"), 1]}, {"to": [0, True, 1]}, {"to": "here"},
            {"role": "toe"}, {}):
    try:
        edit(id=2, **bad)
        raise AssertionError(f"accepted {bad}")
    except ValueError:
        pass
assert beta.load_edits(d)[TAG]["holds"] == before
print("bad input OK")

# --- found again a little off, and numbered otherwise: still matched by where it was found, not where it's moved to
beta.save(d, {"status": "done", "videos": [{"url": "u", "tag": TAG, "holds": [
    {"id": 0, "p": [0.0, 3.0, 0.0], "role": "hand"}, {"id": 1, "p": [0.0, 0.0, 0.01], "role": "hand"}]}]})
h = shown()[1]
assert h["role"] == "foot" and h["p"] == [0.1, 0.0, 0.2] and h["found_p"] == [0.0, 0.0, 0.01], h
edit(id=1, type="pinch")
assert len(held()) == 1 and held()[beta.hold_id([0.0, 0.0, 0.01])]["role"] == "foot", held()
print("found again OK")

# --- carried to another mesh: where it's moved to moves too
moved = beta.moved_edits(beta.load_edits(d), lambda p: [x + 10 for x in p], 2.0)
c = next(iter(moved[TAG]["holds"].values()))
assert c["p"] == [10.0, 10.0, 10.01] and c["to"] == [10.1, 10.0, 10.2] and c["type"] == "pinch", c

# --- holds grouped again (regroup()): a change stays with its hold's contacts (keep_edits())


def grouped(*its) -> dict:
    """A video's holds, each (place along x, its contacts: (limb, from, to))."""
    return {"status": "done", "videos": [{"url": "u", "tag": TAG, "holds": [
        {"id": i, "p": [x, 0.0, 0.0], "role": "hand", "contacts": [{"limb": a, "t0": t0, "t1": t1} for a, t0, t1 in on]}
        for i, (x, on) in enumerate(its)]}]}


def as_shown(editor: bool = True) -> list[tuple]:
    return [(h["p"][0], h["role"], bool(h.get("dropped"))) for h in shown(editor)]


A, B, C, D = ("lh", 0, 4), ("rh", 1, 3), ("lh", 6, 9), ("rh", 20, 24)
wide = grouped((0.0, [A, B, C]), (2.0, [("rh", 5, 6)]), (5.0, [D]))
(d / beta.EDITS_FILE).unlink()
beta.save(d, wide)
for hid, change in ((0, {"role": "foot"}), (0, {"to": [0.1, 0.0, 0.0]}), (2, {"drop": True})):
    beta.edit_video(d, TAG, {"hold": {"id": hid, **change}}, "Ed", 0.15)
before = (d / beta.EDITS_FILE).read_bytes()
beta.save(d, grouped((0.1, [A, B, C]), (2.0, [("rh", 5, 6)]), (5.1, [D])))
assert beta.keep_edits(d, wide) == 0 and (d / beta.EDITS_FILE).read_bytes() == before, "each still reaches its hold: as they were"
# the first hold is now two, both further off than near, one listed after the hold between; the dropped one has moved
beta.save(d, grouped((-0.4, [A, B]), (2.0, [("rh", 5, 6)]), (0.5, [C]), (5.4, [D])))
assert beta.keep_edits(d, wide) == 2 and beta.keep_edits(d, wide) == 0
assert as_shown() == [(0.1, "foot", False), (2.0, "hand", False), (0.5, "foot", False), (5.4, "hand", True)], shown()
assert len(as_shown(False)) == 3 and len(held()) == 3 and all(c["near"] == 0.15 for c in held().values()), held()
assert beta.load_edits(d)[TAG]["by"] == "Ed"
# one whose contacts are in no hold now is kept, on none
once = (d / beta.EDITS_FILE).read_bytes()
beta.save(d, grouped((9.0, [("lf", 0, 4)])))
assert beta.keep_edits(d, wide) == 0 and as_shown() == [(9.0, "hand", False)] and (d / beta.EDITS_FILE).read_bytes() == once
print("grouped again OK")
print("ALL HOLD EDIT TESTS PASSED")
