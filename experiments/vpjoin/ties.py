"""What ties Vanishing Point's left-out scene's model to the main model: per left-out photo, verified matches to placed
photos and how many of those land on the main model's points; then a similarity fitted to the 3D-3D pairs they give."""
import json, sqlite3, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, "/app/backend")
import camalign, reconstruction
import pycolmap
from scipy.spatial import cKDTree

work = Path("/work")
restu = work / "rest-unpacked"
if not (restu / "model").is_dir():
    reconstruction.unpack(Path("/vp/mesh"), restu)
main = pycolmap.Reconstruction(str(work / "unpacked" / "model"))
rest = pycolmap.Reconstruction(str(restu / "model"))
con = sqlite3.connect(f"file:{work / 'database.db'}?mode=ro", uri=True)
ids = {n: i for i, n in con.execute("SELECT image_id, name FROM images")}
names = {i: n for n, i in ids.items()}
mi = {main.image(i).name: main.image(i) for i in main.reg_image_ids()}
ri = {rest.image(i).name: rest.image(i) for i in rest.reg_image_ids()}
print("main", len(mi), "rest", len(ri), "shared", len(set(mi) & set(ri)))

def kps(i):
    rows, cols, blob = con.execute("SELECT rows, cols, data FROM keypoints WHERE image_id=?", (i,)).fetchone()
    return np.frombuffer(blob, np.float32).reshape(rows, cols)[:, :2]

def pair(a, b):
    return a * 2147483647 + b if a < b else b * 2147483647 + a

A, B, per, src = [], [], {}, []
for ln, limg in ri.items():
    if ln in mi or ln not in ids:
        continue
    lid = ids[ln]
    # the rest model's 3D point at each of this photo's keypoints in the main database (same pixels, within 1.5 px)
    xy = np.array([p.xy for p in limg.points2D]); has = np.array([p.has_point3D() for p in limg.points2D])
    if not has.any():
        continue
    tree = cKDTree(xy[has]); p3 = [p.point3D_id for p in limg.points2D if p.has_point3D()]
    k = kps(lid)
    d, j = tree.query(k)
    lpt = {int(q): p3[int(j[q])] for q in np.nonzero(d < 1.5)[0]}
    tot = on_main = both = 0
    for mn, mimg in mi.items():
        mid = ids.get(mn)
        if mid is None:
            continue
        row = con.execute("SELECT rows, data FROM two_view_geometries WHERE pair_id=?", (pair(lid, mid),)).fetchone()
        if not row or not row[0]:
            continue
        m = np.frombuffer(row[1], np.uint32).reshape(-1, 2)
        if lid > mid:
            m = m[:, ::-1]
        tot += len(m)
        for a, b in m:
            p = mimg.points2D[int(b)]
            if p.has_point3D():
                on_main += 1
                if int(a) in lpt:
                    both += 1
                    A.append(rest.point3D(lpt[int(a)]).xyz); B.append(main.point3D(p.point3D_id).xyz); src.append(ln)
    if tot:
        per[ln] = (tot, on_main, both)
for n, v in sorted(per.items(), key=lambda kv: -kv[1][0])[:40]:
    print(f"{n[-24:]:26s} inlier matches to placed {v[0]:6d}  on main's points {v[1]:5d}  with a point in both {v[2]:5d}")
print("left-out photos tied:", len(per), " on main's points >= 15:", sum(1 for v in per.values() if v[1] >= 15), " 3D-3D pairs:", len(A))
A, B = np.array(A), np.array(B)
if len(A) >= 4:
    # distinct pairs only
    _, u = np.unique(np.round(np.hstack([A, B]), 6), axis=0, return_index=True)
    A, B, src = A[u], B[u], [src[i] for i in u]
    size = np.linalg.norm(np.percentile(np.array([p.xyz for p in main.points3D.values()]), 95, 0) - np.percentile(np.array([p.xyz for p in main.points3D.values()]), 5, 0))
    rng, best = np.random.default_rng(0), None
    for _ in range(5000):
        s = rng.choice(len(A), 4, replace=False)
        try:
            sc, R, t = camalign.umeyama(A[s], B[s])
        except Exception:
            continue
        e = np.linalg.norm((sc * (R @ A.T)).T + t - B, axis=1)
        ok = e < 0.01 * size
        if best is None or ok.sum() > best[0].sum():
            best = (ok, sc, R, t)
    ok = best[0]
    sc, R, t = camalign.umeyama(A[ok], B[ok])
    e = np.linalg.norm((sc * (R @ A.T)).T + t - B, axis=1)
    ok = e < 0.01 * size
    print(f"distinct 3D-3D pairs {len(A)}; within 1% of the main model's size ({size:.2f}) of one similarity: {int(ok.sum())}"
          f" from {len(set(s for s, o in zip(src, ok) if o))} photos; scale {sc:.3f}; median error of those {np.median(e[ok]) / size * 100:.2f}% of size")
    json.dump({"scale": float(sc), "R": R.tolist(), "t": t.tolist(), "inliers": int(ok.sum()), "pairs": len(A)}, open(work / "sim3.json", "w"))
