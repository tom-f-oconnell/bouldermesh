"""Step 5: the similarity from the shared cameras' rotations and centres together (mean rotation; then scale and shift
from the centres), with each camera held out: where the others say it is against where its own mosaic match put it.
Writes sim3-final.json and sim3-ho-<stem>.json (the fit without that camera).  Usage: s5.py <placed json>"""
import itertools, json, sys
sys.path.insert(0, "/j/t")
from jl import *

main, rest = Model(work / "unpacked" / "model"), Model(work / "rest-unpacked" / "model")
d = json.load(open(work / sys.argv[1]))
ang = lambda A, B: float(np.degrees(np.arccos(np.clip((np.trace(A.T @ B) - 1) / 2, -1, 1))))
names = sorted(d)
Cr = {n: rest.centre(n) for n in names}; Cm = {n: np.array(d[n]["C"]) for n in names}
Rrel = {n: np.array(d[n]["R"]).T @ pose(rest.by[n])[0] for n in names}
dist = {n: float(np.median(rest._depths(n)[1])) for n in names}

def fit(ns):
    U, _, Vt = np.linalg.svd(sum(Rrel[n] for n in ns))
    R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
    A = np.array([R @ Cr[n] for n in ns]); B = np.array([Cm[n] for n in ns])
    a, b = A - A.mean(0), B - B.mean(0)
    s = float((a * b).sum() / (a * a).sum())
    return s, R, B.mean(0) - s * A.mean(0)

print("rotations (left-out -> main) by each camera, degrees apart:")
for a, b in itertools.combinations(names, 2):
    print(f"  {a[-20:]} ~ {b[-20:]}: {ang(Rrel[a], Rrel[b]):.2f}")
s, R, t = fit(names)
json.dump({"s": s, "R": R.tolist(), "t": t.tolist()}, open(work / "sim3-final.json", "w"))
print(f"all {len(names)}: scale {s:.4f}")
for h in names:
    s2, R2, t2 = fit([n for n in names if n != h])
    e = np.linalg.norm(s2 * R2 @ Cr[h] + t2 - Cm[h]) / (s2 * dist[h]) * 100
    print(f"  without {h[-24:]:26s}: scale {s2:.4f}; puts it {e:5.2f}% of its distance to the rock and {ang(R2, Rrel[h]):.2f} deg from its own placing")
    json.dump({"s": s2, "R": R2.tolist(), "t": t2.tolist()}, open(work / f"sim3-ho-{Path(h).stem}.json", "w"))
