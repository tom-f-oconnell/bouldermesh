"""holdlib.tidy(): what isn't a hold left out of its model. Run: ./venv/bin/python tests/test_holdtidy.py"""
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import holdlib  # noqa: E402


def grid(x0, y0, n, step, z=0.01, split=False):
    """A square patch of n x n cells from (x0, y0), z out; split: each triangle with its own vertices (as a textured
    mesh's patches have them), so pieces are only told apart by where they meet."""
    V, F = [], []
    for i in range(n):
        for j in range(n):
            a = [(x0 + j * step, y0 + i * step, z), (x0 + (j + 1) * step, y0 + i * step, z),
                 (x0 + (j + 1) * step, y0 + (i + 1) * step, z), (x0 + j * step, y0 + (i + 1) * step, z)]
            for t in ((0, 1, 2), (0, 2, 3)):
                F.append([len(V) + k for k in range(3)])
                V.extend(a[k] for k in t)
    return np.array(V, np.float32), np.array(F, np.int64)


def join(*parts):
    V, F, off = [], [], 0
    for v, f in parts:
        V.append(v), F.append(f + off)
        off += len(v)
    return np.concatenate(V), np.concatenate(F)


hold = grid(-0.03, -0.03, 30, 0.002, split=True)        # 6 cm across, its triangles' corners repeated
assert holdlib.tidy(*hold, top=0.01).all(), "one piece, however its vertices repeat"
near = grid(0.031, -0.01, 8, 0.002)                     # 1 mm off it: touching, as a hold's own lip would be
apart = grid(0.06, 0.0, 8, 0.002)                       # 30 mm off it, as big
speck = grid(0.0, 0.0, 1, 0.002, z=0.02)                # tiny, lying over it
front = grid(0.0, 0.0, 6, 0.002, z=1.0)                 # a metre out in front of it
V, F = join(hold, near, apart, speck, front)
k = holdlib.tidy(V, F, top=0.01)
n0, n1, n2, n3 = (len(x[1]) for x in (hold, near, apart, speck))
assert k[:n0].all() and k[n0:n0 + n1].all(), "the hold and what touches it kept"
assert not k[n0 + n1:].any(), "what's apart, a speck and what floats in front left out"
big = grid(0.07, -0.03, 30, 0.002)                      # as big as the hold, apart: two holds, not a fragment
assert holdlib.tidy(*join(hold, big), top=0.01).all()
print("ok")
