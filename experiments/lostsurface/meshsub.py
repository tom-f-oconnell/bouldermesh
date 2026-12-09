"""How much of mesh 1's surface has none of mesh 2 near it (both OpenMVS PLYs in one frame)."""
import sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parent))
import lost, tomesh
mpu = float(sys.argv[3])
tols = [float(x) for x in sys.argv[4:]]
P1, I1 = tomesh.read_mesh(sys.argv[1])
P2, I2 = tomesh.read_mesh(sys.argv[2])
S1, f1, a1 = lost.sample(P1, I1, 400_000)
S2, _, a2 = lost.sample(P2, I2, 5_000_000)
d, _ = cKDTree(S2).query(S1, distance_upper_bound=max(tols) / mpu * 1.01)
print(f"{sys.argv[1]} ({len(I1):,} faces, {a1 * mpu * mpu:.1f} m2) in {sys.argv[2]} ({len(I2):,} faces, {a2 * mpu * mpu:.1f} m2):")
print("   share of the first's surface with none of the second within " + ", ".join(f"{t * 100:.0f} cm: {np.mean(~(d <= t / mpu)):.2%}" for t in tols))
# and counted by faces rather than area (giant triangles count little)
fc = P1[I1[np.random.default_rng(0).choice(len(I1), 400_000)]].mean(axis=1)
d2, _ = cKDTree(S2).query(fc, distance_upper_bound=max(tols) / mpu * 1.01)
print("   by faces: " + ", ".join(f"{t * 100:.0f} cm: {np.mean(~(d2 <= t / mpu)):.2%}" for t in tols))
