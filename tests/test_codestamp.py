"""codestamp: a step's fingerprint changes with any code it reaches, and with nothing else."""
from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import codestamp  # noqa: E402

real = {s: codestamp.of(s) for s in codestamp.STEPS}
assert all(len(f) == 12 for f in real.values()) and len(set(real.values())) == 4, real
assert "betagoes.given" in codestamp.reached("betalines", "make") and "body.feet" in codestamp.reached("body", "make")
assert "beta.HOLDS_VERSION" in codestamp.reached("beta", "regroup")

A = '''"""A module."""
import b
from b import H as HH
K = 2


def f(x):
    """Docstring."""
    import c
    return b.g(x) + K + HH + c.j()  # a comment


def unrelated():
    return 1
'''
B = '''H = 1
G = 3


def g(x):
    return x * G
'''
C = '''def j():
    return 0
'''


def fp(a=A, b=B, c=C) -> str:
    with tempfile.TemporaryDirectory() as d:
        for name, text in (("a", a), ("b", b), ("c", c)):
            pathlib.Path(d, f"{name}.py").write_text(text)
        codestamp.HERE = pathlib.Path(d)
        codestamp._module.cache_clear()
        codestamp.STEPS["t"] = ("a", "f")
        return "".join(sorted(codestamp.reached("a", "f"))) + "|" + codestamp.of.__wrapped__("t")


base = fp()
assert base.split("|")[0] == "".join(sorted(["a.f", "a.K", "b.g", "b.G", "b.H", "c.j"])), base
same = [A.replace('"""Docstring."""', '"""Said otherwise."""'), A.replace("# a comment", "# another"),
        A.replace("return 1", "return 2"), A.replace("K = 2", "K = 2  # two")]
for a in same:
    assert fp(a) == base, a
assert fp(A.replace("K = 2", "K = 3")) != base
assert fp(b=B.replace("G = 3", "G = 4")) != base, "a constant of another module reached by its function"
assert fp(b=B.replace("H = 1", "H = 5")) != base, "one imported by name"
assert fp(c=C.replace("return 0", "return 9")) != base, "one imported in the function"
assert fp(b=B + "\n\ndef other():\n    return 7\n") == base
codestamp.HERE = pathlib.Path(__file__).resolve().parents[1] / "backend"
codestamp._module.cache_clear()
codestamp.of.cache_clear()
assert codestamp.of("found") == real["found"] and codestamp.current("found", real["found"])
assert not codestamp.current("found", "0123456789ab") and not codestamp.current("found", None)
codestamp.SAME["found"].add("0123456789ab")
assert codestamp.current("found", "0123456789ab"), "declared to make the same"
codestamp.SAME["found"].discard("0123456789ab")
print("ALL CODESTAMP TESTS PASSED")
