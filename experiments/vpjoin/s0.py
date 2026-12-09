"""Step 0: with the pipeline's own matches only, which photos of each model can be placed in the other when a 3D point
is taken at every matched pixel (depth from the photo's nearby points), not only at already-triangulated keypoints."""
import json, sqlite3, sys
sys.path.insert(0, "/j/t")
from jl import *

main, rest = Model(work / "unpacked" / "model"), Model(work / "rest-unpacked" / "model")
con = sqlite3.connect(f"file:{work / 'database.db'}?mode=ro", uri=True)
ids = {n: i for i, n in con.execute("SELECT image_id, name FROM images")}
kp = {}
def K(n):
    if n not in kp:
        kp[n] = keypoints(con, ids[n])
    return kp[n]

out = {}
for tag, src, dst in (("main photo in the left-out model", main, rest), ("left-out photo in the main model", rest, main)):
    for a in sorted(src.by):
        if a not in ids:
            continue
        x2, X3 = [], []
        for b in dst.by:
            if b not in ids or b in src.by:
                continue
            m = matches(con, ids, a, b)
            if not len(m):
                continue
            X, ok = dst.at(b, K(b)[m[:, 1]])
            x2 += list(K(a)[m[:, 0]][ok]); X3 += list(X[ok])
        if len(x2) < 12:
            continue
        r = place(x2, X3, src.rec.camera(src.by[a].camera_id))
        own = sum(1 for p in src.by[a].points2D if p.has_point3D())
        print(f"{tag}: {a[-28:]:30s} 2D-3D {len(x2):5d}  inliers {r[2] if r else 0:5d}  its own model's points {own:5d}", flush=True)
        if r and r[2] >= 25:
            out[a] = {"in": "rest" if dst is rest else "main", "R": r[0].tolist(), "C": r[1].tolist(), "inliers": r[2], "of": len(x2)}
json.dump(out, open(work / "s0.json", "w"))
print("placed in the other model on 25+ inliers:", len(out))
