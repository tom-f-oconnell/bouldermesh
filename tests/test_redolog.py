"""Tests of the record of machine work done again (redolog.py): kept, grouped by cause, most machine time first; and
pullwork noting a machine's job that ended without its work used.

Run: python3 tests/test_redolog.py
"""
import json
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import redolog  # noqa: E402

d = pathlib.Path(tempfile.mkdtemp())
redolog.FILE = None
redolog.note("texture", "texture again: aaaaaaaaaaaa", "x")     # nowhere to keep it: nothing, no error
redolog.FILE = d / "redone.jsonl"
redolog.note("texture", "texture again: aaaaaaaaaaaa", "its mesh changed meanwhile", "hal-2", 112.3)
redolog.note("texture", "texture again: bbbbbbbbbbbb", "its mesh changed meanwhile", "hal-3", 40)
redolog.note("clean", "stray pieces: aaaaaaaaaaaa", "gone: lost Gerty: not heard from in 15 minutes", "Gerty", 70)
redolog.note("clean", "stray pieces: cccccccccccc", "gone: lost disco: not heard from in 15 minutes", "disco", 5)
with open(redolog.FILE, "a") as f:
    f.write(json.dumps({"at": time.time() - 30 * 86400, "task": "tiles", "label": "tiles: x", "why": "old", "minutes": 999}) + "\n")
    f.write("not json\n")
s = redolog.summary()
assert [(g["task"], g["n"], g["minutes"]) for g in s["by_cause"]] == [("texture", 2, 152.3), ("clean", 2, 75.0)], s["by_cause"]
assert s["by_cause"][1]["cause"] == "gone: lost a machine: not heard from in N minutes", s["by_cause"][1]
assert [r["label"] for r in s["recent"]][0] == "stray pieces: cccccccccccc" and len(s["recent"]) == 4, "newest first, the old one left out"
print("record OK")

# pullwork: a job its machine was on that ended without being done is noted, with the machine's minutes; done ones kept
import pullwork  # noqa: E402

b = pullwork.Board.__new__(pullwork.Board)
b._part_locks, b.ran, b.q, b.log = {}, {}, lambda *a, **k: None, lambda line: None
j = pullwork.Job.__new__(pullwork.Job)
j.id, j.task, j.label, j.machine_name, j.created, j.taken = "j1", "repack", "textures: dddddddddddd", "hal-2", time.time() - 700, time.time() - 600
b._ended(j, "done")
assert b.ran["textures: dddddddddddd"][0] == "hal-2" and 9.9 < b.ran["textures: dddddddddddd"][1] < 10.1
b._ended(j, "failed", "boom")
b._ended(j, "gone", "lost hal-2: not heard from in 15 minutes")
r = json.loads(redolog.FILE.read_text().splitlines()[-1])
assert (r["task"], r["machine"], r["why"]) == ("repack", "hal-2", "gone: lost hal-2: not heard from in 15 minutes") and 9.9 < r["minutes"] < 10.1, r
assert sum("boom" in line for line in redolog.FILE.read_text().splitlines()) == 0, "a failure is its own, not work done again"
print("pullwork's OK")
print("ALL REDO LOG TESTS PASSED")
