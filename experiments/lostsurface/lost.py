"""Which of an older mesh's shown surface a newer mesh lacks: aligned by the cameras both placed, then by ICP."""
import json, sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import meshclean

rng = np.random.default_rng(0)


def load(d: Path):
    j, bufs = meshclean._read_glb(d / "mesh.glb", check=False)
    P, I, _ = meshclean._geometry(j, bufs)
    rec = json.loads((d / "cleanup.json").read_text())
    labels = meshclean._read_labels(d, rec)
    hidden = np.isin(labels, np.array(rec.get("removed") or [], dtype=labels.dtype))
    return P.astype(np.float64), I, labels, hidden, rec


def sample(P, I, n):
    a, b, c = P[I[:, 0]], P[I[:, 1]], P[I[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    if not len(I) or area.sum() <= 0:
        return np.zeros((0, 3)), np.zeros(0, int), 0.0
    f = rng.choice(len(I), n, p=area / area.sum())
    u, v = rng.random(n), rng.random(n)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    return a[f] + u[:, None] * (b[f] - a[f]) + v[:, None] * (c[f] - a[f]), f, float(area.sum())


def rot(q):
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def cams(d):
    out = {}
    for c in json.loads((d / "cameras.json").read_text()):
        R = rot(c["q"])
        out[c["name"]] = (R, -R.T @ np.array(c["t"]))
    return out


def umeyama(A, B):
    """s, R, t with B ~ s R A + t."""
    ma, mb = A.mean(0), B.mean(0)
    X, Y = A - ma, B - mb
    U, S, Vt = np.linalg.svd(Y.T @ X / len(A))
    D = np.diag([1, 1, np.sign(np.linalg.det(U) * np.linalg.det(Vt))])
    R = U @ D @ Vt
    s = np.trace(np.diag(S) @ D) / (X ** 2).sum() * len(A)
    return s, R, mb - s * R @ ma


def align(old, new):
    a, b = cams(old), cams(new)
    shared = sorted(set(a) & set(b))
    Ca, Cb = np.array([a[n][1] for n in shared]), np.array([b[n][1] for n in shared])
    if len(shared) >= 4:
        s, R, t = umeyama(Ca, Cb)
    else:       # few: rotation from the cameras' own, scale from their spacing
        M = sum(b[n][0].T @ a[n][0] for n in shared)
        U, _, Vt = np.linalg.svd(M)
        R = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
        s = np.linalg.norm(Cb[0] - Cb[1]) / np.linalg.norm(Ca[0] - Ca[1])
        t = Cb.mean(0) - s * R @ Ca.mean(0)
    res = np.linalg.norm((s * (R @ Ca.T).T + t) - Cb, axis=1)
    return (s, R, t), len(shared), res


def icp(src, tree, dst, T, tol, rounds=30):
    s, R, t = T
    for _ in range(rounds):
        X = s * (R @ src.T).T + t
        d, i = tree.query(X, distance_upper_bound=tol)
        ok = np.isfinite(d)
        if ok.sum() < 100:
            break
        ok &= d <= np.quantile(d[ok], 0.8)
        s2, R2, t2 = umeyama(X[ok], dst[i[ok]])
        s, R, t = s2 * s, R2 @ R, s2 * R2 @ t + t2
    return s, R, t


def main(old, new, metres_per_unit_new, tol_m, out=None, do_icp=True):
    old, new = Path(old), Path(new)
    Po, Io, lo, ho, ro = load(old)
    Pn, In, ln, hn, rn = load(new)
    T, n_shared, res = align(old, new)
    tol = tol_m / metres_per_unit_new       # in the new mesh's units
    So, fo, area_o = sample(Po, Io[~ho], 300_000)
    Sn, _, area_n = sample(Pn, In[~hn], 4_000_000)
    Sh, fh, area_h = sample(Pn, In[hn], 1_000_000) if hn.any() else (np.zeros((0, 3)), None, 0.0)
    tree = cKDTree(Sn)
    print(f"{old.name} -> {new.name}: {n_shared} shared cameras, residual median {np.median(res) * metres_per_unit_new:.3f} m "
          f"max {res.max() * metres_per_unit_new:.3f} m; scale old->new {T[0]:.4f}")
    if do_icp:
        sub = So[rng.choice(len(So), 40_000, replace=False)]
        T = icp(sub, tree, Sn, T, 4 * tol)
    s, R, t = T
    X = s * (R @ So.T).T + t
    d, _ = tree.query(X, distance_upper_bound=20 * tol)
    print('  share of old surface farther than k x tol from new shown:', {k: round(float((d > k * tol).mean()), 4) for k in (0.5, 1, 2, 4, 8, 16)})
    present = d <= tol
    dh = np.full(len(X), np.inf)
    if len(Sh):
        dh, ih = cKDTree(Sh).query(X, distance_upper_bound=tol)
    hid = ~present & (dh <= tol)
    absent = ~present & ~hid
    area_o_m2 = area_o * (s * metres_per_unit_new) ** 2
    print(f"  old shown surface {area_o_m2:.1f} m2 ({len(Io) - ho.sum():,} faces); new shown {area_n * metres_per_unit_new ** 2:.1f} m2 "
          f"({len(In) - hn.sum():,} faces), new hidden {area_h * metres_per_unit_new ** 2:.1f} m2 ({hn.sum():,} faces in {len(rn.get('removed') or [])} pieces)")
    print(f"  within {tol_m * 100:.0f} cm of the new shown surface: {present.mean():.1%}; median distance of those {np.median(d[present]) * metres_per_unit_new * 100:.1f} cm")
    print(f"  LOST {1 - present.mean():.1%} = {(~present).mean() * area_o_m2:.2f} m2: in the new mesh but hidden by cleanup {hid.mean():.1%} "
          f"({hid.mean() * area_o_m2:.2f} m2), not in the new mesh at all {absent.mean():.1%} ({absent.mean() * area_o_m2:.2f} m2)")
    if hid.any():       # which hidden pieces
        lab = ln[hn][fh[ih[hid]]]
        ids, counts = np.unique(lab, return_counts=True)
        top = sorted(zip(counts, ids), reverse=True)[:8]
        by = {p["id"]: p for p in rn["pieces"]}
        print("  hidden pieces covering it:", [(int(i), f"{c / len(X) * area_o_m2:.2f} m2", by[int(i)]["faces"], by[int(i)]["density"]) for c, i in top])
    if out:
        np.savez_compressed(out, X=X.astype(np.float32), d=d.astype(np.float32), T_s=s, T_R=R, T_t=t, present=present, hid=hid, absent=absent, mpu=metres_per_unit_new,
                            new=Sn[rng.choice(len(Sn), 300_000, replace=False)].astype(np.float32),
                            newh=Sh[rng.choice(len(Sh), min(len(Sh), 100_000), replace=False)].astype(np.float32) if len(Sh) else np.zeros((0, 3), np.float32))
    return present.mean()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), sys.argv[5] if len(sys.argv) > 5 else None)
