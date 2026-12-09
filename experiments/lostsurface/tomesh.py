"""How much of an old mesh's surface (lost.py's points, in the new mesh's frame) is farther than `far` m from an OpenMVS
mesh (scene_dense_mesh.ply, before any cleanup), overall and of what the published new mesh lacks."""
import sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parent))
import lost


def read_mesh(path):
    data = Path(path).read_bytes()
    end = data.index(b"end_header\n") + 11
    head = data[:end].decode().splitlines()
    nv = int([l for l in head if l.startswith("element vertex")][0].split()[2])
    nf = int([l for l in head if l.startswith("element face")][0].split()[2])
    vprops = []
    seen = False
    for l in head:
        if l.startswith("element"):
            seen = l.split()[1] == "vertex"
        elif l.startswith("property") and seen:
            vprops.append((l.split()[2], {"float": "<f4", "float32": "<f4", "uchar": "u1", "uint8": "u1", "double": "<f8"}[l.split()[1]]))
    vd = np.dtype(vprops)
    V = np.frombuffer(data, vd, nv, end)
    F = np.frombuffer(data, np.dtype([("n", "u1"), ("i", "<u4", 3)]), nf, end + nv * vd.itemsize)
    assert (F["n"] == 3).all()
    return np.c_[V["x"], V["y"], V["z"]].astype(np.float64), F["i"].astype(np.int64)


if __name__ == "__main__":
    z = np.load(sys.argv[1])
    X, d, mpu = z["X"].astype(np.float64), z["d"], float(z["mpu"])
    far = float(sys.argv[3]) / mpu
    gone = ~(d <= far)
    P, I = read_mesh(sys.argv[2])
    S, _, area = lost.sample(P, I, 4_000_000)
    dd, _ = cKDTree(S).query(X, distance_upper_bound=far * 1.01)
    miss = ~(dd <= far)
    print(f"{sys.argv[2]}: {len(I):,} faces, {area * mpu * mpu:.1f} m2")
    print(f"  old surface with none of this mesh within {float(sys.argv[3]) * 100:.0f} cm: {miss.mean():.2%} (the published new mesh: {gone.mean():.2%})")
    print(f"  of what the published new mesh lacks, this mesh has {np.mean(~miss[gone]):.1%}; of what it has, this mesh lacks {np.mean(miss[~gone]):.2%}")
    if len(sys.argv) > 4:
        np.save(sys.argv[4], dd.astype(np.float32))
