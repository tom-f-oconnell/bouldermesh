#!/usr/bin/env python3
"""The textures' sizes the list of meshes gives the viewer for its budget of graphics memory (server.texture_sizes()):
square ones as recorded before, and those packed tighter (texrepack.py), which needn't be. Offline.

    python3 tests/test_texture_sizes.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="bouldermesh-texsizes-"))

import server  # noqa: E402

old = {"a.png": {"side": 4096, "bytes": {"2048": 10, "4096": 30, "8192": 30}},
       "b.png": {"side": 2048, "bytes": {"2048": 5, "4096": 5, "8192": 5}}}
sides, pixels = server.texture_sizes(old)
assert sides == {"2048": 15, "4096": 35, "8192": 35}, sides
assert pixels == {"2048": 2 * 2048 ** 2, "4096": 4096 ** 2 + 2048 ** 2, "8192": 4096 ** 2 + 2048 ** 2}, "square, as before"
tight = {"c-tight.png": {"side": 3491, "size": [3491, 2705], "bytes": {"2048": 7, "4096": 20, "8192": 20}}}
_, pixels = server.texture_sizes(tight)
assert pixels["4096"] == pixels["8192"] == 3491 * 2705, "at its own size"
assert pixels["2048"] == 2048 * round(2705 * 2048 / 3491), "shrunk to 2048 across, as shrink_texture() does"
# unused areas (grey) take the colours round them; what's used stays exactly as it was
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
import texcopies  # noqa: E402
a = np.full((37, 64, 3), 128, "u1")
a[5:20, 5:20], a[10:30, 40:60] = (200, 30, 30), (20, 40, 200)
got = np.asarray(texcopies.filled(Image.fromarray(a)))
used = (a != 128).any(-1)
assert (got[used] == a[used]).all() and not (got == 128).all(-1).any() and got[12, 22, 0] > 150 and got[20, 37, 2] > 150, "each its neighbour's"
assert texcopies.filled(Image.fromarray(np.full((4, 4, 3), 128, "u1"))).size == (4, 4)
print("ALL TEXTURE SIZE TESTS PASSED")
