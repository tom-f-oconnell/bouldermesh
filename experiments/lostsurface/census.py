"""For each (older version -> current mesh) pair: how much of the older one's shown surface the current one lacks.
Aligned by the cameras both placed, then ICP. Tolerance is a share of the older mesh's size (its shown surface's
5-95% extent), as sizes in metres aren't known for all. Writes one JSON line per pair."""
import json, sys, os, traceback
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parent))
import lost

ALL = Path(sys.argv[1])
pairs = json.loads(Path(sys.argv[2]).read_text())
part, parts = int(sys.argv[4]), int(sys.argv[5])
out = open(f"{sys.argv[3]}.{part}", "a")
done = set()
for k in range(parts):
    f = Path(f"{sys.argv[3]}.{k}")
    if f.exists():
        done |= {(r["old"], r["new"]) for r in map(json.loads, f.read_text().splitlines())}
rng = np.random.default_rng(0)
cache = {}


def mesh(mid):
    if mid not in cache:
        if len(cache) > 2:
            cache.clear()
        cache[mid] = lost.load(ALL / mid)
    return cache[mid]


for n, r in enumerate(sorted(pairs, key=lambda r: (r["new"], r["old"]))):
    if n % parts != part or (r["old"], r["new"]) in done:
        continue
    rec = {"old": r["old"], "new": r["new"]}
    try:
        Po, Io, lo, ho, ro = mesh(r["old"])
        Pn, In, ln, hn, rn = mesh(r["new"])
        T, shared, res = lost.align(ALL / r["old"], ALL / r["new"])
        shown = Io[~ho]
        So, _, area_o = lost.sample(Po, shown, 100_000)               # by area
        f = rng.choice(len(shown), 100_000)                            # by face: each face's centre
        Sf = Po[shown[f]].mean(axis=1)
        Sn, _, area_n = lost.sample(Pn, In[~hn], 1_500_000)
        Sh = lost.sample(Pn, In[hn], 300_000)[0] if hn.any() else np.zeros((0, 3))
        s, R, t = T
        X0 = s * (R @ Sf.T).T + t
        size = float(np.linalg.norm(np.percentile(X0, 95, axis=0) - np.percentile(X0, 5, axis=0)))
        tree = cKDTree(Sn)
        T = lost.icp(Sf[:30000], tree, Sn, T, 0.06 * size)
        s, R, t = T
        th = cKDTree(Sh) if len(Sh) else None
        rec.update(shared=int(shared), cam_res=float(np.median(res) / size), faces_old=int(len(shown)), faces_new=int((~hn).sum()),
                   area_ratio=float(area_n / (area_o * s * s)), hidden_new=int(hn.sum()))
        for label, pts in (("face", Sf), ("area", So)):
            X = s * (R @ pts.T).T + t
            d, _ = tree.query(X, distance_upper_bound=0.07 * size)
            for name, tol in (("15", 0.015), ("3", 0.03), ("6", 0.06)):
                gone = ~(d <= tol * size)
                rec[f"gone_{label}_{name}"] = float(gone.mean())
                if th is not None and gone.any() and name == "3":
                    dh, _ = th.query(X[gone], distance_upper_bound=tol * size)
                    rec[f"hidden_{label}_{name}"] = float(np.mean(dh <= tol * size) * gone.mean())
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    out.write(json.dumps(rec) + "\n")
    out.flush()
