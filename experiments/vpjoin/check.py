"""Similarities compared: each one's tie points' reprojection error in the web photos (the left-out model's own cameras),
and how far it puts the main model's points from where the first one does.   Usage: check.py <placed json with ties> <sim json>..."""
import json, sys
sys.path.insert(0, "/j/t")
from jl import *
rest = Model(work / "rest-unpacked" / "model")
d = json.load(open(work / sys.argv[1]))
m_per = json.load(open(work / "rest-scale.json"))["metres_per_unit"]
main = pycolmap.Reconstruction(str(work / "unpacked" / "model"))
P = np.array([p.xyz for p in main.points3D.values() if p.track.length() >= 4 and p.error < 1.5])
first = None
for f in sys.argv[2:]:
    sim = json.load(open(work / f)); s, R, t = sim["s"], np.array(sim["R"]), np.array(sim["t"])
    Q = (R.T @ (P - t).T).T / s
    first = Q if first is None else first
    out = []
    for n in sorted(d):
        if len(d[n].get("ties", [[]])[0]) < 30:
            continue
        px, X = np.array(d[n]["ties"][0]), np.array(d[n]["ties"][1])
        Rr, tr = pose(rest.by[n]); cam = rest.rec.camera(rest.by[n].camera_id)
        e = np.linalg.norm(cam.img_from_cam((Rr @ ((R.T @ (X - t).T).T / s).T).T + tr) - px, axis=1)
        out.append(f"{n[-16:-4]} {np.median(e):.1f}")
    print(f"{f:28s} scale {s:.4f}; ties off (median px): {'; '.join(out)}; main's points a median {np.median(np.linalg.norm(Q - first, axis=1)) * m_per * 100:.1f} cm from the first's")
