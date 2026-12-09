"""Tests of failures kept on disk (failmemo.py): over a restart, for the work's version, for LASTS.

Run: python3 tests/test_failmemo.py
"""
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import failmemo  # noqa: E402

p = pathlib.Path(tempfile.mkdtemp()) / "failed.json"
f = failmemo.Failed(p, 2)
f["aaaaaaaaaaaa"] = [10, 20]
g = failmemo.Failed(p, 2)       # after a restart
assert g.get("aaaaaaaaaaaa") == [10, 20] and "aaaaaaaaaaaa" in g and len(g) == 1 and list(g) == ["aaaaaaaaaaaa"]
assert failmemo.Failed(p, 3).get("aaaaaaaaaaaa") is None, "changed code: tried again"
was, failmemo.LASTS = failmemo.LASTS, 0
assert g.get("aaaaaaaaaaaa") is None and "aaaaaaaaaaaa" not in g, "long ago: tried again"
failmemo.LASTS = was
assert g.pop("aaaaaaaaaaaa") == [10, 20] and failmemo.Failed(p, 2).get("aaaaaaaaaaaa") is None
g["b"] = [1, 2]
g.clear()
assert len(failmemo.Failed(p, 2)) == 0
assert failmemo.Failed(None, 1).get("x") is None, "nowhere to keep it"
print("ALL FAILMEMO TESTS PASSED")
