#!/usr/bin/env python3
"""The owner's memory report (memreport.py): arrays, strings and bytes counted though the collector doesn't follow
them, the module-level names that hold the most, handing back what the allocator keeps, and the watch's calls on a
jump or the machine running short (once per QUIET). Offline, in a second or two. Needs numpy.

    python3 tests/test_memreport.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import numpy as np  # noqa: E402

import memreport  # noqa: E402

mod = types.ModuleType("held")
mod.cache = {"a": np.zeros((2000, 1000)), "s": "x" * (4 * memreport.MB), "b": [b"y" * (3 * memreport.MB)]}
mod.small = [1, 2, 3]
# a module loaded lazily whose loading fails (the server's dbm.gnu, without _gdbm): not loaded by the report
import importlib.abc  # noqa: E402
import importlib.util  # noqa: E402


class Failing(importlib.abc.Loader):
    def create_module(self, spec):
        return None

    def exec_module(self, module):
        raise ImportError("No module named '_gdbm'")


spec = importlib.util.spec_from_loader("lazy_fails", importlib.util.LazyLoader(Failing()))
lazy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lazy)
sys.modules["lazy_fails"] = lazy
mod.lazy = lazy
assert memreport.modules_under(ROOT / "backend") and lazy not in memreport.modules_under(ROOT / "backend")
rep = memreport.report([mod, lazy])
del sys.modules["lazy_fails"]
c = rep["census"]
assert c["biggest_arrays"][0]["shape"] == [2000, 1000] and c["arrays_mb"] >= 15, c["biggest_arrays"]
assert 16e6 < memreport._nbytes(mod.cache["a"]) < 16.1e6, "its data counted once"
kinds = {b["kind"] for b in c["biggest_strings"]}
assert {"str", "bytes"} <= kinds, c["biggest_strings"]
assert any(t["type"] == "numpy.ndarray" and t["mb"] >= 15 for t in c["by_type"]), c["by_type"]
h = rep["holders"]
assert h[0]["name"] == "held.cache" and h[0]["mb"] >= 22 and not any(r["name"] == "held.small" for r in h), h
assert rep["process"]["rss"] and rep["process"]["threads"] >= 1
if rep["allocator"] is not None:
    assert set(rep["allocator"]) >= {"heaps", "in_use", "free_kept"}
t = memreport.trim()
assert t["before"]["rss"] and t["after"]["rss"]
path = memreport.save(rep, pathlib.Path(tempfile.mkdtemp()))
assert path.name.startswith("memory-") and '"holders"' in path.read_text()
# near running out, the census (a list of every object) is left out, as are holders
real_available = memreport.available
memreport.available = lambda: 300 * memreport.MB
short = memreport.report([mod])
memreport.available = real_available
assert "census" not in short and "holders" not in short and "300 MB" in short["left_out"] and short["process"]["rss"]
if memreport._libc() is not None and hasattr(memreport._libc(), "mallopt"):
    assert memreport.limit_arenas()
print("report OK")

import tracemalloc  # noqa: E402
assert memreport.traced() is None or tracemalloc.is_tracing()
tracemalloc.start(4)
blob = np.ones(5_000_000)
top = memreport.traced(3)
tracemalloc.stop()
assert top and top[0]["mb"] >= 38 and any("test_memreport.py" in w for w in top[0]["where"]), top
del blob
print("traced OK")

# the watch: a jump between looks two apart, then the machine short, each said once per QUIET
held = iter([1000, 1100, 1500, 1500, 1500, 1500])
share = iter([0.5, 0.5, 0.5, 0.05, 0.05, 0.05])
memreport.process = lambda: {"rss": next(held), "swap": 0}
memreport.available_share = lambda: next(share)
kept = iter([10, 10, 900, 10, 10, 10])      # what the allocator keeps free: handed back once it's over TRIM_OVER
memreport.allocator = lambda: {"free_kept": next(kept)}
trimmed = []
memreport.trim = lambda: trimmed.append(1)


class Done(BaseException):
    pass


looks = [0]


def sleep(_):
    looks[0] += 1
    if looks[0] > 6:
        raise Done


memreport.time.sleep = sleep
now = [0.0]
memreport.time.time = lambda: now[0]
said = []


def event(why):
    said.append(why)
    now[0] += 30 if len(said) == 1 else memreport.QUIET   # the next look is soon after the first: kept quiet till QUIET


try:
    memreport.watch(event)
except Done:
    pass
assert len(said) == 1 and "memory up 500 MB" in said[0], said
assert trimmed == [1], trimmed
print("ALL MEMORY REPORT TESTS PASSED")
