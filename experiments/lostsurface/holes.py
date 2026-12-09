"""Of an old mesh's surface a new mesh has nothing near (farther than `far` m): does the new build's dense cloud have
points there (so meshing dropped it), or not (so densifying never made it)? And which views made the dense points near
the surface that was kept, against how many cameras have the lost surface in frame."""
import sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parent))
import mvsply

z = np.load(sys.argv[1])
X, d, mpu = z["X"].astype(np.float64), z["d"], float(z["mpu"])
far, near = float(sys.argv[3]) / mpu, float(sys.argv[4]) / mpu
gone = ~(d <= far)
P, counts, views = mvsply.read(sys.argv[2])
tree = cKDTree(P.astype(np.float64))
rng = np.random.default_rng(1)
pick = lambda m: X[rng.choice(np.flatnonzero(m), min(int(m.sum()), 30000), replace=False)]
out = {}
for label, m in (("kept", ~gone), ("GONE", gone)):
    Q = pick(m)
    cnt = np.array([len(c) for c in tree.query_ball_point(Q, near)])
    out[label] = (Q, cnt)
    print(f"{label}: {m.mean():.2%} of the old surface; dense points within {float(sys.argv[4]) * 100:.0f} cm of it: none {np.mean(cnt == 0):.1%}, "
          f"1-9 {np.mean((cnt > 0) & (cnt < 10)):.1%}, 10+ {np.mean(cnt >= 10):.1%} (median {np.median(cnt):.0f})")
np.savez_compressed(sys.argv[5], gone=out["GONE"][0], gone_cnt=out["GONE"][1]) if len(sys.argv) > 5 else None
