"""Step 1b: a robust similarity from the shared cameras (mean of the agreeing rotations, then scale and shift from the
centres), and what it says the left-out scene's photos see of the main model: share of its points in view, and how much
smaller a main close-up's patch is in them."""
import itertools, json, sys
sys.path.insert(0, "/j/t")
from jl import *

main, rest = Model(work / "unpacked" / "model"), Model(work / "rest-unpacked" / "model")
cams = {}
for f in sys.argv[1:]:
    for n, c in json.load(open(work / f)).items():
        if True:    # later files override
            cams[n] = c
rows = []
for n, c in sorted(cams.items()):
    own = main if c["in"] == "rest" else rest
    Ro, to = pose(own.by[n]); Co = -Ro.T @ to
    Rx, Cx = np.array(c["R"]), np.array(c["C"])
    (Rm, Cm), (Rr, Cr) = ((Ro, Co), (Rx, Cx)) if c["in"] == "rest" else ((Rx, Cx), (Ro, Co))
    rows.append((n, Rm.T @ Rr, Cr, Cm, c["inliers"]))
ang = lambda A, B: float(np.degrees(np.arccos(np.clip((np.trace(A.T @ B) - 1) / 2, -1, 1))))
M = np.array([[ang(a[1], b[1]) for b in rows] for a in rows])
keep = [i for i in range(len(rows)) if np.median(np.delete(M[i], i)) < 10]
U, _, Vt = np.linalg.svd(sum(rows[i][1] for i in keep))
R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
ratios = [np.linalg.norm(rows[a][3] - rows[b][3]) / np.linalg.norm(rows[a][2] - rows[b][2]) for a, b in itertools.combinations(keep, 2)
          if np.linalg.norm(rows[a][2] - rows[b][2]) > 0.05 * rest.size]
s = float(np.median(ratios))
t = np.median([rows[i][3] - s * R @ rows[i][2] for i in keep], axis=0)
e = [np.linalg.norm(s * R @ r[2] + t - r[3]) / main.size * 100 for r in rows]
print(f"kept {len(keep)} of {len(rows)} cameras; scale {s:.3f} (pairs' ratios 10th-90th pct {np.percentile(ratios, 10):.2f}-{np.percentile(ratios, 90):.2f});"
      f" rotations off {np.round([ang(R, r[1]) for r in rows], 1)} deg; centres off {np.round(e, 1)} % of main's size")
json.dump({"s": s, "R": R.tolist(), "t": t.tolist()}, open(work / "sim3-rough.json", "w"))

pm = np.array([p.xyz for p in main.rec.points3D.values()])
pr = (R.T @ (pm - t).T).T / s           # main's points in the left-out model's frame
print(f"main's points span {main.size:.2f}; the left-out scene {rest.size * s:.2f} in the same units")
# one main close-up's patch: the points it sees
closeups = [n for n in sorted(main.by) if n.startswith("upd")][::20]
for n in sorted(rest.by, key=lambda n: -np.median(rest._depths(n)[1]) if len(rest._depths(n)[1]) else 0)[:14]:
    im = rest.by[n]; Rr, tr = pose(im); cam = rest.rec.camera(im.camera_id)
    Xc = (Rr @ pr.T).T + tr
    front = Xc[:, 2] > 0
    sub = Xc[::40]
    uv = np.full((len(sub), 2), -1.0)
    uv[sub[:, 2] > 0] = cam.img_from_cam(sub[sub[:, 2] > 0])
    inside = (uv[:, 0] >= 0) & (uv[:, 0] < cam.width) & (uv[:, 1] >= 0) & (uv[:, 1] < cam.height) & front[::40]
    gaps = []
    for c in closeups:
        cim = main.by[c]
        X = np.array([main.rec.point3D(p.point3D_id).xyz for p in cim.points2D if p.has_point3D()])
        xy = np.array([p.xy for p in cim.points2D if p.has_point3D()])
        if len(X) < 30:
            continue
        Xr = (Rr @ ((R.T @ (X - t).T).T / s).T).T + tr
        if (Xr[:, 2] <= 0).any():
            continue
        q = cam.img_from_cam(Xr)
        if not ((q[:, 0] >= 0) & (q[:, 0] < cam.width) & (q[:, 1] >= 0) & (q[:, 1] < cam.height)).mean() > 0.5:
            continue
        gaps.append(np.linalg.norm(xy.std(0)) / max(np.linalg.norm(q.std(0)), 1e-9))
    print(f"{n[-26:]:28s} {cam.width}x{cam.height}: {inside.mean() * 100:5.1f}% of main's points in view; "
          f"main close-ups in view {len(gaps):2d} of {len(closeups)}; their patches are {np.median(gaps) if gaps else float('nan'):5.1f}x smaller here")
