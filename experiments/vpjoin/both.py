"""The similarity (left-out model -> main model) from both kinds of evidence at once: the tie points in the web photos
(which pin it along the rock's face, to a few pixels) and the main model's points lying on the left-out side's mesh
(which pins it across the face, to millimetres, but slides along a flat face and in scale). Writes sim3-both.json.
Usage: both.py <placed json with ties> <starting similarity json> [photos to leave out, comma separated]"""
import json, sys
sys.path.insert(0, "/j/t")
from jl import *
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

rest = Model(work / "rest-unpacked" / "model")
d = json.load(open(work / sys.argv[1])); s0 = json.load(open(work / sys.argv[2]))
skip = [x for x in (sys.argv[3].split(",") if len(sys.argv) > 3 else []) if x]
names = sorted(n for n in d if len(d[n].get("ties", [[]])[0]) >= 30 and not any(x in n for x in skip))
T = {n: (np.array(d[n]["ties"][0]), np.array(d[n]["ties"][1])) for n in names}
m_per = json.load(open(work / "rest-scale.json"))["metres_per_unit"]
main = pycolmap.Reconstruction(str(work / "unpacked" / "model"))
P = np.array([p.xyz for p in main.points3D.values() if p.track.length() >= 4 and p.error < 1.5])
P = P[np.random.default_rng(0).permutation(len(P))[:12000]]
with open("/vp/mesh/mesh.ply", "rb") as f:
    n = 0
    while True:
        line = f.readline().decode().strip()
        if line.startswith("element vertex"):
            n = int(line.split()[-1])
        if line == "end_header":
            break
    V = np.frombuffer(f.read(12 * n), np.float32).reshape(n, 3).astype(float)
tree = cKDTree(V)
R0, t0, sc0 = np.array(s0["R"]), np.array(s0["t"]), s0["s"]

def unpack(p):
    return sc0 * np.exp(p[0]), Rotation.from_rotvec(p[1:4]).as_matrix() @ R0, t0 + p[4:7]

def ties(p, ns):
    s, R, t = unpack(p)
    out = []
    for n in ns:
        px, X = T[n]
        Rr, tr = pose(rest.by[n]); cam = rest.rec.camera(rest.by[n].camera_id)
        out.append((cam.img_from_cam((Rr @ ((R.T @ (X - t).T).T / s).T).T + tr) - px).ravel())
    return np.concatenate(out)

def planes(p):
    s, R, t = unpack(p)
    Q = (R.T @ (P - t).T).T / s
    dd, j = tree.query(Q, k=12)
    near = dd[:, 0] < 0.06 / m_per
    nb = V[j[near]]; c = nb.mean(1); U, S, Vt = np.linalg.svd(nb - c[:, None, :], full_matrices=False)
    flat = S[:, 2] / np.maximum(S[:, 1], 1e-12) < 0.3
    return np.flatnonzero(near)[flat], c[flat], Vt[:, 2, :][flat]

def surface(p, idx, c, nrm):
    s, R, t = unpack(p)
    return (((R.T @ (P[idx] - t).T).T / s - c) * nrm).sum(1) * m_per * 100        # cm

def report(p, label):
    idx, c, nrm = planes(p)
    a = np.abs(surface(p, idx, c, nrm))
    e = {n: np.linalg.norm(ties(p, [n]).reshape(-1, 2), axis=1) for n in names}
    s, R, t = unpack(p)
    print(f"{label}: scale {s:.4f}; surface off a median {np.median(a):.2f} cm (90th pct {np.percentile(a, 90):.2f}, {len(idx)} of {len(P)} points near); ties off "
          + "; ".join(f"{n[-16:-4]} {np.median(v):.1f} px" for n, v in e.items()))

def fit(ns, w_surface=1.0, rounds=12):
    p = np.zeros(7)
    for it in range(rounds):
        idx, c, nrm = planes(p)
        k = w_surface * np.sqrt(sum(len(T[n][0]) for n in ns) * 2 / max(len(idx), 1))      # the two kinds weigh alike in all
        def res(q):
            return np.concatenate([ties(q, ns) / 3.0, k * surface(q, idx, c, nrm) / 0.6])
        r = least_squares(res, p, loss="soft_l1", f_scale=2.0, x_scale=[0.01, 0.01, 0.01, 0.01, 0.05, 0.05, 0.05])
        step = np.abs(r.x - p).max(); p = r.x
        if step < 1e-5:
            break
    return p

report(np.zeros(7), "start")
p = fit(names)
report(p, f"both ({len(names)} photos' ties and the surface)")
s, R, t = unpack(p)
json.dump({"s": float(s), "R": R.tolist(), "t": t.tolist(), "photos": names}, open(work / "sim3-both.json", "w"))
Qall = (R.T @ (P - t).T).T / s
print("each photo's ties held out:")
for h in names:
    q = fit([n for n in names if n != h])
    e = np.linalg.norm(ties(q, [h]).reshape(-1, 2), axis=1)
    s2, R2, t2 = unpack(q)
    shift = np.median(np.linalg.norm((R2.T @ (P - t2).T).T / s2 - Qall, axis=1)) * m_per * 100
    print(f"  without {h[-16:-4]}: its ties off a median {np.median(e):.1f} px (90th pct {np.percentile(e, 90):.1f}); scale {s2:.4f}; the rock's points shift a median {shift:.1f} cm")
for w in (0.3, 3.0):
    q = fit(names, w)
    s2, R2, t2 = unpack(q)
    shift = np.median(np.linalg.norm((R2.T @ (P - t2).T).T / s2 - Qall, axis=1)) * m_per * 100
    report(q, f"surface weighed {w}x (the rock's points shift a median {shift:.1f} cm)")
