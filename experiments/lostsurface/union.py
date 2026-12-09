"""A dense cloud with another's points added wherever it has none within r: union.py <base.ply> <base names> <extra.ply>
<extra names> <r> <out.ply>. Names files: the photos in each scene's numbering, a line each; the extra's views are
renumbered to the base's (points seen by a photo the base hasn't are left out)."""
import sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parent))
import mvsply

base, base_names, extra, extra_names, r, out = sys.argv[1:7]
r = float(r)
A = mvsply.read(base)[0]
B, cB, vB = mvsply.read(extra)
na, nb = Path(base_names).read_text().split(), Path(extra_names).read_text().split()
ia = {n: i for i, n in enumerate(na)}
remap = np.array([ia.get(n, -1) for n in nb], np.int64)
d, _ = cKDTree(A.astype(np.float64)).query(B.astype(np.float64), distance_upper_bound=r)
add = np.flatnonzero(~np.isfinite(d))
print(f"base {len(A):,} points, extra {len(B):,}; extra points with no base point within r: {len(add):,} ({len(add) / len(B):.2%})")
data = Path(extra).read_bytes()
end = data.index(b"end_header\n") + 11
body = memoryview(data)[end:]
# offsets of the extra's records
offs = np.empty(len(B) + 1, np.int64)
off = 0
for i in range(len(B)):
    offs[i] = off
    k = body[off + 27]
    off += 29 + 4 * k + 4 * body[off + 28 + 4 * k]
offs[len(B)] = off
chunks, kept = [], 0
for i in add:
    rec = bytearray(body[offs[i]:offs[i + 1]])
    k = rec[27]
    views = np.frombuffer(rec, "<u4", k, 28)
    new = remap[views]
    if (new < 0).any():
        continue
    rec[28:28 + 4 * k] = new.astype("<u4").tobytes()
    chunks.append(bytes(rec))
    kept += 1
src = Path(base).read_bytes()
e2 = src.index(b"end_header\n") + 11
head = src[:e2].decode().replace(f"element vertex {len(A)}", f"element vertex {len(A) + kept}")
with open(out + ".partial", "wb") as f:
    f.write(head.encode())
    f.write(src[e2:])
    f.write(b"".join(chunks))
Path(out + ".partial").replace(out)
print(f"wrote {out}: {len(A) + kept:,} points ({kept:,} added)")
