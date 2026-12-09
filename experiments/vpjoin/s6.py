"""Step 6: the similarity (left-out model -> main model) from 3D point pairs: each matched pixel's point in the main
model (through the mosaic) and in the left-out model (the photo's own depth there). Each photo held out: how far its
pairs are from where the other photos' similarity puts them.  Usage: s6.py <placed json with pairs> <out json>"""
import json, sys
sys.path.insert(0, "/j/t"); sys.path.insert(0, "/app/backend")
from jl import *
import camalign

rest = Model(work / "rest-unpacked" / "model")
d = json.load(open(work / sys.argv[1]))
# metres per unit of the left-out model: its mesh's scale, and the mesh's cameras against the model's
m_per = None
try:
    sc = json.load(open(work / "rest-scale.json")); cams = {c["name"]: c for c in json.load(open(work / "rest-cameras.json"))}
    both = sorted(set(cams) & set(rest.by))
    def centre(c):
        q = c["q"]; w, x, y, z = q
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        return -R.T @ np.array(c["t"])
    A = np.array([rest.centre(n) for n in both]); B = np.array([centre(cams[n]) for n in both])
    ratio = np.linalg.norm(B - B.mean(0), axis=1).sum() / np.linalg.norm(A - A.mean(0), axis=1).sum()     # mesh units per model unit
    m_per = sc["metres_per_unit"] * ratio
    print(f"the left-out mesh's scale: {sc['metres_per_unit']:.3f} m a mesh unit ({sc.get('method')}); so {m_per:.3f} m a model unit; the scene's size about {rest.size * m_per:.1f} m")
except Exception as e:
    print("no scale:", e)
names = sorted(n for n in d if len(d[n].get("pairs", [[]])[0]) >= 15)
P = {n: (np.array(d[n]["pairs"][0]), np.array(d[n]["pairs"][1])) for n in names}

def fit(ns, tol):
    A = np.vstack([P[n][0] for n in ns]); B = np.vstack([P[n][1] for n in ns])
    rng, best = np.random.default_rng(0), None
    for _ in range(2000):
        i = rng.choice(len(A), 4, replace=False)
        s, R, t = camalign.umeyama(A[i], B[i])
        ok = np.linalg.norm((s * (R @ A.T)).T + t - B, axis=1) < tol * s
        if best is None or ok.sum() > best.sum():
            best = ok
    for _ in range(4):
        s, R, t = camalign.umeyama(A[best], B[best])
        best = np.linalg.norm((s * (R @ A.T)).T + t - B, axis=1) < tol * s
    return s, R, t, int(best.sum()), len(A)

tol = 0.01 * rest.size
s, R, t, n_in, n_all = fit(names, tol)
allA = np.vstack([P[n][0] for n in names])
ext = np.linalg.norm(np.percentile(allA, 95, 0) - np.percentile(allA, 5, 0))
cm = (lambda v: f" ({v * m_per * 100:.1f} cm)") if m_per else (lambda v: "")
print(f"{len(names)} photos, {n_all} point pairs spanning {ext / rest.size * 100:.0f}% of the scene{cm(ext)}: {n_in} within 1% of the scene's size of one similarity; scale {s:.4f}")
json.dump({"s": s, "R": R.tolist(), "t": t.tolist(), "photos": names}, open(work / sys.argv[2], "w"))
for h in names:
    s2, R2, t2, a, b = fit([n for n in names if n != h], tol)
    A, B = P[h]
    e = np.linalg.norm((s2 * (R2 @ A.T)).T + t2 - B, axis=1) / s2          # in the left-out model's units
    print(f"  held out {h[-22:]} ({len(A)} pairs): the others put its points a median {np.median(e) / rest.size * 100:.2f}% of the scene's size off{cm(np.median(e))},"
          f" 90th pct {np.percentile(e, 90) / rest.size * 100:.2f}%{cm(np.percentile(e, 90))}; scale {s2:.4f}")
