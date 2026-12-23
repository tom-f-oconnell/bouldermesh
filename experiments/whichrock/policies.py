"""Policies from the vectors and the SIFT check together, rocks not in the index, and smaller vectors."""
import json, pickle
import numpy as np
from rank import E, Q, R, V, rid, rocks, ranks
short, M = {}, {}
for p in (0, 1, 2):
    a, b, _ = pickle.load(open(f"short-{p}.pkl", "rb")); short.update(a); M.update(b)
P = [q for q in Q if q["kind"] == "page"]; me = {q["i"]: rid[q["rock"]] for q in P}
r, _, _ = ranks(V["MegaLoc"], P); print("MegaLoc right rock in first", {n: f"{100*np.mean(r<=n):.0f}%" for n in (1, 3, 5, 10, 20, 50)}, "n", len(r))
rng = np.random.default_rng(0); rk = np.array([me[q["i"]] for q in P]); u = np.unique(rk)
bs = [np.mean(np.concatenate([(r <= 50)[rk == x] for x in rng.choice(u, len(u))])) for _ in range(500)]; bs10 = [np.mean(np.concatenate([(r <= 10)[rk == x] for x in rng.choice(u, len(u))])) for _ in range(500)]
print("95% intervals, resampling rocks: first 10", np.round(100 * np.percentile(bs10, [2.5, 97.5]), 1), "first 50", np.round(100 * np.percentile(bs, [2.5, 97.5]), 1))
for least in (16, 25, 40):
    n = dict(sift_right=0, sift_wrong=0, none=0, none_top1=0, none_top5=0)
    for i, g in short.items():
        hit = {x: max(M[i, j][0] for j, _ in js if M[i, j][0] >= least and M[i, j][1] >= .05) for x, js in list(g.items())[:10] if any(M[i, j][0] >= least and M[i, j][1] >= .05 for j, _ in js)}
        if hit: n["sift_right" if max(hit, key=hit.get) == me[i] else "sift_wrong"] += 1
        else: n["none"] += 1; n["none_top1"] += list(g)[0] == me[i]; n["none_top5"] += me[i] in list(g)[:5]
    print(f"SIFT at {least} inliers over the first 10 rocks x 3:", n)
v = V["MegaLoc"]; top = []
for q in P:
    s = v @ v[q["i"]]; s[q["out"]] = -9; s[R == me[q["i"]]] = -9; top.append(s.max())
top = np.array(top); print("own rock taken out of the index: share still scoring at least", {t: f"{100*np.mean(top>=t):.0f}%" for t in (.3, .35, .4, .45, .5)})
X = v - v.mean(0); w, U = np.linalg.eigh(X.T @ X)
for d in (256, 512, 1024):
    y = X @ U[:, -d:]; y /= np.linalg.norm(y, axis=1, keepdims=True); r2, _, _ = ranks(y, P)
    print(f"MegaLoc cut to {d} numbers: first 1/10/50: {100*np.mean(r2<=1):.0f}/{100*np.mean(r2<=10):.0f}/{100*np.mean(r2<=50):.0f}%")
