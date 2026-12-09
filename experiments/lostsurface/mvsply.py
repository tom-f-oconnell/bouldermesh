"""OpenMVS's dense cloud (scene_dense.ply): points, and the views each was fused from."""
import numpy as np
from pathlib import Path


def read(path):
    """xyz (n,3), counts (n,), views (CSR: flat view indices, in point order). Cached beside the file."""
    path = Path(path)
    cache = path.with_suffix(".views.npz")
    if cache.exists():
        z = np.load(cache)
        return z["xyz"], z["counts"], z["views"]
    data = path.read_bytes()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    head = data[:end].decode()
    n = int([l for l in head.splitlines() if l.startswith("element vertex")][0].split()[2])
    assert "property list uint8 uint32 view_indices" in head and "property list uint8 float32 view_weights" in head
    buf = np.frombuffer(data, np.uint8, offset=end)
    b = memoryview(data)[end:]
    offs, counts = np.empty(n, np.int64), np.empty(n, np.uint8)
    off = 0
    for i in range(n):
        k = b[off + 27]
        offs[i] = off
        counts[i] = k
        off += 29 + 4 * k + 4 * b[off + 28 + 4 * k]
    xyz = np.empty((n, 3), np.float32)
    for c in range(3):
        idx = offs[:, None] + 4 * c + np.arange(4)
        xyz[:, c] = buf[idx].copy().view("<f4").ravel()
    c64 = counts.astype(np.int64)
    total = int(c64.sum())
    starts = np.repeat(offs + 28, c64) + 4 * (np.arange(total) - np.repeat(np.cumsum(c64) - c64, c64))
    views = buf[starts[:, None] + np.arange(4)].copy().view("<u4").ravel()
    np.savez(cache, xyz=xyz, counts=counts, views=views)
    return xyz, counts, views
