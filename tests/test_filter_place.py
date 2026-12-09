#!/usr/bin/env python3
"""Where a harvest's filtering runs (server.filter_anywhere()): just after a start, it waits for machines to ask again
before choosing; one with more photos than FILTER_HERE_MOST is offered to machines again rather than filtered on the
server while any is in touch, and one of those that fails on a machine fails. Offline, with machines and filtering stubbed.

    python3 tests/test_filter_place.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="bouldermesh-filterplace-"))

import compute  # noqa: E402
import server  # noqa: E402

where: list[str] = []
remote = {"raise": []}


def filter_remote(paths, rejected, log, **kw):
    if remote["raise"]:
        raise remote["raise"].pop(0)
    where.append("machine")
    return {"kept": [], "rejected": {}}


server.filter_remote = filter_remote
server.filter_here = lambda paths, rejected, log, **kw: (where.append("here"), {"kept": [], "rejected": {}})[1]
server.offloading = lambda: True
server.settings().update({"relevance.machines": True})
seen = {"at": None}
server.MACHINES.connected = lambda: seen["at"] is not None and time.time() >= seen["at"]
server.MACHINES.can = lambda version: server.MACHINES.connected()
slept = []
real_sleep = server.time.sleep
server.time.sleep = lambda s: slept.append(s)
few = [pathlib.Path(f"p{i}.jpg") for i in range(5)]
many = [pathlib.Path(f"p{i}.jpg") for i in range(server.FILTER_HERE_MOST + 1)]

# just started, machines not back yet: it waits for them, then goes to one
server.PROCESS_BEGAN = time.time()
seen["at"] = time.time() + 0.05
server.time.sleep = lambda s: (slept.append(s), real_sleep(0.01))
assert server.filter_anywhere(few, None, print) and where == ["machine"], where
assert slept, "waited for them"
# long after a start with none in touch: here, without waiting
server.PROCESS_BEGAN = time.time() - 3600
seen["at"], slept[:], where[:] = None, [], []
server.filter_anywhere(many, None, print)
assert where == ["here"] and not slept, where
# a big one no machine takes in time, while machines are in touch: offered again, not filtered here
seen["at"] = 0
said = []
remote["raise"] = [compute.ComputeUnavailable("no machine took it within 3 min")]
where[:] = []
server.filter_anywhere(many, None, said.append)
assert where == ["machine"] and any("offered to the machines again" in s for s in said), (where, said)
# counted with its anchors
where[:], said[:] = [], []
remote["raise"] = [compute.ComputeUnavailable("no machine took it within 3 min")]
server.filter_anywhere(few, None, said.append, more_anchors=many)
assert where == ["machine"], where
# a small one: here, as before
where[:] = []
remote["raise"] = [compute.ComputeUnavailable("no machine took it within 3 min")]
server.filter_anywhere(few, None, print)
assert where == ["here"], where
# a big one that fails on a machine: fails, not tried here
where[:] = []
remote["raise"] = [ValueError("boom")]
try:
    server.filter_anywhere(many, None, print)
    raise AssertionError("filtered somewhere")
except RuntimeError as e:
    assert "too many photos to filter on the server" in str(e) and not where, (e, where)
print("ALL FILTER PLACE TESTS PASSED")
