"""Step 2: render-and-match. The main model's close-ups warped into the view of each left-out photo that sees the main
model's rock (per the rough similarity), that mosaic matched with the real photo (SIFT), and the photo placed in the
main model from the matches (3D from the close-up each mosaic pixel came from).
Usage: s2.py <similarity json in /work> <out json> [min share of main's points in view]"""
import json, os, sys
sys.path.insert(0, "/j/t")
from jl import *
import cv2

sim = json.load(open(work / sys.argv[1])); out_name = sys.argv[2]
least = float(sys.argv[3]) if len(sys.argv) > 3 else 0.3
FIRST = float(sys.argv[4]) if len(sys.argv) > 4 else 350
s, R, t = sim["s"], np.array(sim["R"]), np.array(sim["t"])
main, rest = Model(work / "unpacked" / "model"), Model(work / "rest-unpacked" / "model")
pm = np.array([p.xyz for p in main.rec.points3D.values()])[::25]
RED = 4
photos = {}
def photo(n):
    if n not in photos:
        photos[n] = cv2.imread(f"/j/mainphotos/{n}", cv2.IMREAD_REDUCED_COLOR_4)
    return photos[n]
closeups = [n for n in sorted(main.by) if n.startswith("upd")]
sparse = {}
for n in closeups:
    im = main.by[n]
    xy = np.array([p.xy for p in im.points2D if p.has_point3D()])
    X = np.array([main.rec.point3D(p.point3D_id).xyz for p in im.points2D if p.has_point3D()])
    if len(xy) >= 30:
        sparse[n] = (xy, X)
sift = cv2.SIFT_create(nfeatures=20000, contrastThreshold=0.02)
out = {}
ONLY = sys.argv[5].split(',') if len(sys.argv) > 5 else None
for n in sorted(rest.by):
    if ONLY and Path(n).stem not in ONLY:
        continue
    im = rest.by[n]; Rr, tr = pose(im); cam = rest.rec.camera(im.camera_id)
    Rv, tv = Rr @ R.T, s * tr - Rr @ R.T @ t           # the photo's camera in the main frame, as the similarity has it
    f, cx, cy = cam.params[0], cam.params[1], cam.params[2]
    Kv = np.array([[f, 0, cx], [0, f, cy], [0, 0, 1.0]])
    def proj(X):
        Xc = (Rv @ X.T).T + tv
        uv = (Kv @ Xc.T).T
        return uv[:, :2] / uv[:, 2:3], Xc[:, 2]
    uv, z = proj(pm)
    share = float(((z > 0) & (uv[:, 0] >= 0) & (uv[:, 0] < cam.width) & (uv[:, 1] >= 0) & (uv[:, 1] < cam.height)).mean())
    if share < least:
        continue
    W, H = cam.width, cam.height
    canvas = np.zeros((H, W, 3), np.uint8); weight = np.zeros((H, W), np.float32); index = np.full((H, W), -1, np.int32)
    Hs, used = {}, 0
    for ci, c in enumerate(closeups):
        if c not in sparse:
            continue
        xy, X = sparse[c]
        q, zz = proj(X)
        if (zz <= 0).any():
            continue
        if not ((q[:, 0] > -W * .2) & (q[:, 0] < W * 1.2) & (q[:, 1] > -H * .2) & (q[:, 1] < H * 1.2)).mean() > 0.5:
            continue
        # the close-up's rock faces this camera? (seen from within 75 degrees of the close-up's own direction)
        Rc, tc = pose(main.by[c])
        if (Rc.T @ np.array([0, 0, 1.0])) @ (Rv.T @ np.array([0, 0, 1.0])) < np.cos(np.radians(75)):
            continue
        Hm, inl = cv2.findHomography(xy.astype(np.float32), q.astype(np.float32), cv2.RANSAC, 2.0)
        if Hm is None or inl.sum() < 0.5 * len(xy):
            continue
        img = photo(c)
        if img is None:
            continue
        h0, w0 = img.shape[:2]
        scale = np.sqrt(abs(np.linalg.det(Hm[:2, :2] / Hm[2, 2])))      # render px per close-up px
        k = max(1, int(round(0.5 / (scale * RED))))                     # shrink further, to about twice the render's scale
        small = cv2.resize(img, (max(8, w0 // k), max(8, h0 // k)), interpolation=cv2.INTER_AREA) if k > 1 else img
        S = np.diag([w0 * RED / small.shape[1], h0 * RED / small.shape[0], 1.0])        # small px -> close-up px
        A = Hm @ S
        warped = cv2.warpPerspective(small, A, (W, H), flags=cv2.INTER_LINEAR)
        # only where the close-up has points of its own (their hull): beyond them the one-plane warp runs wild
        hull = cv2.convexHull((xy[inl.ravel() > 0] @ np.diag([small.shape[1] / (w0 * RED), small.shape[0] / (h0 * RED)])).astype(np.float32))
        inside = np.zeros(small.shape[:2], np.uint8)
        cv2.fillConvexPoly(inside, hull.astype(np.int32), 255)
        feather = cv2.distanceTransform(inside, cv2.DIST_L2, 3)
        if feather.max() <= 0:
            continue
        wgt = cv2.warpPerspective(feather / feather.max(), A, (W, H), flags=cv2.INTER_LINEAR)
        win = wgt > weight
        canvas[win] = warped[win]; weight[win] = wgt[win]; index[win] = ci
        Hs[ci] = np.linalg.inv(Hm); used += 1
    cover = float((index >= 0).mean())
    cv2.imwrite(str(work / "renders" / f"{Path(n).stem}.render.jpg"), canvas)
    if os.environ.get("DUMP"):          # the mosaic's 3D point at every pixel, for other matchers; no matching here
        xyz = np.full((H, W, 3), np.nan, np.float32)
        for ci in Hs:
            ys, xs = np.nonzero(index == ci)
            if not len(ys):
                continue
            q = (Hs[ci] @ np.column_stack([xs, ys, np.ones(len(xs))]).T).T
            X, ok = main.at(closeups[ci], q[:, :2] / q[:, 2:3])
            xyz[ys[ok], xs[ok]] = X[ok]
        np.save(work / "renders" / f"{Path(n).stem}.xyz.npy", xyz)
        json.dump({"Rv": Rv.tolist(), "tv": tv.tolist()}, open(work / "renders" / f"{Path(n).stem}.expected.json", "w"))
        print(f"{n[-26:]}: mosaic of {used} close-ups, {np.isfinite(xyz[..., 0]).mean() * 100:.1f}% of the frame with a 3D point", flush=True)
        continue
    real = cv2.imread(f"/vp/photos/{n}")
    if real is None or real.shape[1] != W or real.shape[0] != H:
        print(f"{n[-26:]}: photo {None if real is None else real.shape} doesn't match camera {W}x{H}; skipped"); continue
    k1, d1 = sift.detectAndCompute(cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY), (index >= 0).astype(np.uint8) * 255)
    k2, d2 = sift.detectAndCompute(cv2.cvtColor(real, cv2.COLOR_BGR2GRAY), None)
    if d1 is None or d2 is None or len(k1) < 20:
        print(f"{n[-26:]}: {share * 100:.0f}% of main in view, {used} close-ups, mosaic covers {cover * 100:.0f}%: too few features"); continue
    def root(d):
        d = d / np.maximum(d.sum(1, keepdims=True), 1e-9)
        return np.sqrt(d)
    d1, d2 = root(d1), root(d2)
    # every mosaic feature's 3D point in the main model
    p1 = np.array([k.pt for k in k1]); s1 = np.array([k.size for k in k1])
    p2 = np.array([k.pt for k in k2]); s2 = np.array([k.size for k in k2])
    X1 = np.zeros((len(k1), 3)); has = np.zeros(len(k1), bool)
    ci_all = index[np.clip(np.round(p1[:, 1]).astype(int), 0, H - 1), np.clip(np.round(p1[:, 0]).astype(int), 0, W - 1)]
    for ci in np.unique(ci_all[ci_all >= 0]):
        sel = np.nonzero(ci_all == ci)[0]
        q = (Hs[ci] @ np.column_stack([p1[sel], np.ones(len(sel))]).T).T
        X, ok = main.at(closeups[ci], q[:, :2] / q[:, 2:3])
        X1[sel] = X; has[sel] = ok
    tree = cKDTree(p2)
    def guided(pred, radius, ratio):
        """Each mosaic feature's best real feature within radius px of where it's expected, of about its size."""
        got = []
        for i in np.nonzero(has)[0]:
            cand = tree.query_ball_point(pred[i], radius)
            cand = [c for c in cand if 0.5 < s2[c] / s1[i] < 2.0]
            if len(cand) < 2:
                continue
            dist = np.linalg.norm(d2[cand] - d1[i], axis=1)
            o = np.argsort(dist)
            if dist[o[0]] < ratio * dist[o[1]]:
                got.append((i, cand[o[0]], dist[o[0]]))
        one = {}                    # one mosaic feature per real feature: its best (many-to-one let a far-off camera "fit" everything)
        for i, j, dd in got:
            if j not in one or dd < one[j][1]:
                one[j] = (i, dd)
        return [(i, j) for j, (i, dd) in one.items()]
    r, note = None, ""
    Cv = -Rv.T @ tv
    for rnd, (radius, ratio) in enumerate(((FIRST, 0.9), (40, 0.92), (20, 0.92))):
        if rnd == 0:
            pred = p1
        else:
            Xc = (r[0] @ (X1 - r[1]).T).T
            pred = np.full((len(k1), 2), -1e6)
            front = Xc[:, 2] > 1e-9
            pred[front] = cam.img_from_cam(Xc[front])
        got = guided(pred, radius, ratio)
        if len(got) < 8:
            break
        rr = place(p2[[b for a, b in got]], X1[[a for a, b in got]], cam, 6.0 if rnd == 0 else 4.0)
        note += f" round {rnd + 1}: {len(got)} matches, {rr[2] if rr else 0} inliers;"
        if not rr or rr[2] < 12:
            break
        # a sane placing: about where the similarity expects the camera (a quarter of its distance to the rock, 20 degrees),
        # on matches spread over the mosaic
        far = np.median(np.linalg.norm(X1[has] - Cv, axis=1))
        turn = np.degrees(np.arccos(np.clip((np.trace(rr[0].T @ Rv) - 1) / 2, -1, 1)))
        spread = np.linalg.norm(p2[[b for (a, b), m in zip(got, rr[3]) if m]].std(0))
        if np.linalg.norm(rr[1] - Cv) > 0.25 * far or turn > 20 or spread < 40:
            note += f" (refused: {np.linalg.norm(rr[1] - Cv) / far * 100:.0f}% of its distance and {turn:.0f} deg from expected, spread {spread:.0f} px)"
            break
        r = rr; got_kept = got
    print(f"{n[-26:]:28s} {share * 100:3.0f}% of main in view; {used:3d} close-ups, mosaic covers {cover * 100:4.1f}%; features {int(has.sum())}/{len(k2)};{note}", flush=True)
    if r and r[2] >= 30:
        # the matched pixels' 3D points in both models: in main from the mosaic, in the left-out model from this photo's own depth
        gi = [g for g, m in zip(got_kept, r[3]) if m]
        Xr, okr = rest.at(n, p2[[b for a, b in gi]], radius=100.0) if gi else (np.zeros((0, 3)), np.zeros(0, bool))
        Xm = X1[[a for a, b in gi]] if gi else np.zeros((0, 3))
        out[n] = {"in": "main", "R": r[0].tolist(), "C": r[1].tolist(), "inliers": r[2], "of": len(got),
                  "pairs": [Xr[okr].tolist(), Xm[okr].tolist()]}
json.dump(out, open(work / out_name, "w"))
print("placed in main from the mosaic on 30+ inliers:", len(out))
