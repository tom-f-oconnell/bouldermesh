"""The join refined on the tie points themselves: the similarity (left-out model -> main model) that best puts the main
model's 3D points where the web photos saw them, through those photos' own cameras in the left-out model. Each photo
held out in turn. Writes sim3-ties.json.   Usage: join.py <placed json with ties> <starting similarity json>"""
import json, sys
sys.path.insert(0, "/j/t")
from jl import *
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

rest = Model(work / "rest-unpacked" / "model")
d = json.load(open(work / sys.argv[1])); s0 = json.load(open(work / sys.argv[2]))
names = sorted(n for n in d if len(d[n].get("ties", [[]])[0]) >= 30)
T = {n: (np.array(d[n]["ties"][0]), np.array(d[n]["ties"][1])) for n in names}
R0, t0, sc0 = np.array(s0["R"]), np.array(s0["t"]), s0["s"]

def unpack(p):
    return sc0 * np.exp(p[0]), Rotation.from_rotvec(p[1:4]).as_matrix() @ R0, t0 + p[4:7]

def resid(p, ns):
    s, R, t = unpack(p)
    out = []
    for n in ns:
        px, X = T[n]
        Rr, tr = pose(rest.by[n]); cam = rest.rec.camera(rest.by[n].camera_id)
        Xc = (Rr @ ((R.T @ (X - t).T).T / s).T).T + tr
        out.append((cam.img_from_cam(Xc) - px).ravel())
    return np.concatenate(out)

def fit(ns):
    r = least_squares(resid, np.zeros(7), args=(ns,), loss="soft_l1", f_scale=2.0, x_scale=[0.01, 0.01, 0.01, 0.01, 0.05, 0.05, 0.05])
    return r.x

p = fit(names)
s, R, t = unpack(p)
print(f"{len(names)} photos, {sum(len(T[n][0]) for n in names)} tie points; scale {sc0:.4f} -> {s:.4f}; turned {np.degrees(np.linalg.norm(p[1:4])):.2f} deg, moved {np.linalg.norm(p[4:7]):.3f} units")
for n in names:
    e0 = np.linalg.norm(resid(np.zeros(7), [n]).reshape(-1, 2), axis=1); e = np.linalg.norm(resid(p, [n]).reshape(-1, 2), axis=1)
    print(f"  {n[-24:]:26s} {len(e):4d} ties: off a median {np.median(e0):.1f} px before, {np.median(e):.1f} px after (90th pct {np.percentile(e, 90):.1f})")
json.dump({"s": float(s), "R": R.tolist(), "t": t.tolist(), "photos": names}, open(work / "sim3-ties.json", "w"))
allX = np.vstack([T[n][1] for n in names])
m_per = None
try:
    m_per = json.load(open(work / "rest-scale.json"))["metres_per_unit"]
except Exception:
    pass
print("each photo held out, the others fitted:")
for h in names:
    q = fit([n for n in names if n != h])
    e = np.linalg.norm(resid(q, [h]).reshape(-1, 2), axis=1)
    s2, R2, t2 = unpack(q)
    # how far that fit puts the tie points from where the fit of all puts them, in the left-out model's units
    a = (R.T @ (allX - t).T).T / s; b = (R2.T @ (allX - t2).T).T / s2
    shift = np.median(np.linalg.norm(a - b, axis=1))
    print(f"  without {h[-24:]:26s}: its ties off a median {np.median(e):.1f} px (90th pct {np.percentile(e, 90):.1f}); scale {s2:.4f}; the rock's points shift a median "
          f"{shift:.4f} units" + (f" ({shift * m_per * 100:.1f} cm)" if m_per else ""))
