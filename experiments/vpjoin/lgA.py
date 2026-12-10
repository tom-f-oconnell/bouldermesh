"""The join's mosaic step with a learned matcher: ALIKED keypoints and LightGlue between each web photo and the mosaic
of the main model's close-ups in its view; the photo then placed in the main model as s2.py does. Writes lgA.json."""
import json, sys
sys.path.insert(0, "/j/t")
from jl import *
import cv2, torch
from lightglue import LightGlue, ALIKED
from lightglue.utils import numpy_image_to_torch, rbd

dev = "cuda"
ex = ALIKED(max_num_keypoints=8192, detection_threshold=0.01).eval().to(dev)
lg = LightGlue(features="aliked").eval().to(dev)
rest = Model(work / "rest-unpacked" / "model")
out = {}
for xyzf in sorted((work / "renders").glob("*.xyz.npy")):
    stem = xyzf.name[:-8]; n = stem + ".jpg"
    xyz = np.load(xyzf); exp = json.load(open(work / "renders" / f"{stem}.expected.json"))
    Rv, tv = np.array(exp["Rv"]), np.array(exp["tv"]); Cv = -Rv.T @ tv
    mos = cv2.imread(str(work / "renders" / f"{stem}.render.jpg")); real = cv2.imread(f"/vp/photos/{n}")
    if real is None or real.shape != mos.shape:
        continue
    has = np.isfinite(xyz[..., 0])
    if has.mean() < 0.03:
        continue
    ys, xs = np.nonzero(has)
    x0, x1, y0, y1 = max(0, xs.min() - 8), min(mos.shape[1], xs.max() + 8), max(0, ys.min() - 8), min(mos.shape[0], ys.max() + 8)
    crop = mos[y0:y1, x0:x1]
    up = 1024 / max(crop.shape[:2]) if max(crop.shape[:2]) < 1024 else 1.0        # ALIKED sees the mosaic at 1024 px at least
    cam = rest.rec.camera(rest.by[n].camera_id)
    line = f"{n[-26:]:28s}"
    for tag, pad in (("whole photo", None), ("near where expected", 250)):
        if pad is None:
            rx0, ry0, sub = 0, 0, real
        else:
            rx0, ry0 = max(0, x0 - pad), max(0, y0 - pad)
            sub = real[ry0:min(real.shape[0], y1 + pad), rx0:min(real.shape[1], x1 + pad)]
        rs = up if pad is not None else 1.0                   # the photo's window magnified as the mosaic is
        with torch.no_grad():
            fm = ex.extract(numpy_image_to_torch(cv2.cvtColor(cv2.resize(crop, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB)).to(dev), resize=None)
            fr = ex.extract(numpy_image_to_torch(cv2.cvtColor(cv2.resize(sub, None, fx=rs, fy=rs, interpolation=cv2.INTER_CUBIC) if rs != 1 else sub, cv2.COLOR_BGR2RGB)).to(dev), resize=None)
            # only mosaic keypoints on the mosaic
            km = fm["keypoints"][0].cpu().numpy() / up + [x0, y0]
            ki = np.clip(np.round(km).astype(int), 0, [mos.shape[1] - 1, mos.shape[0] - 1])
            keep = torch.from_numpy(has[ki[:, 1], ki[:, 0]]).to(dev)
            fm = {k: (v[:, keep] if v.ndim >= 2 and v.shape[1] == keep.shape[0] else v) for k, v in fm.items()}
            m = rbd(lg({"image0": fm, "image1": fr}))["matches"].cpu().numpy()
        km = fm["keypoints"][0].cpu().numpy() / up + [x0, y0]
        kr = fr["keypoints"][0].cpu().numpy() / rs + [rx0, ry0]
        ki = np.clip(np.round(km[m[:, 0]]).astype(int), 0, [mos.shape[1] - 1, mos.shape[0] - 1])
        X = xyz[ki[:, 1], ki[:, 0]].astype(float)
        r = place(kr[m[:, 1]], X, cam, 6.0) if len(m) >= 8 else None
        note = f"  {tag}: {len(km)}/{len(kr)} keypoints, {len(m)} matches, {r[2] if r else 0} inliers"
        if r and r[2] >= 12:
            far = np.median(np.linalg.norm(X - Cv, axis=1))
            turn = np.degrees(np.arccos(np.clip((np.trace(r[0].T @ Rv) - 1) / 2, -1, 1)))
            spread = np.linalg.norm(kr[m[:, 1]][r[3]].std(0))
            sane = np.linalg.norm(r[1] - Cv) < 0.25 * far and turn < 20 and spread >= 40
            note += f" ({np.linalg.norm(r[1] - Cv) / far * 100:.0f}% of its distance and {turn:.0f} deg from expected{'' if sane else ': refused'})"
            if sane and r[2] >= 30 and (n not in out or r[2] > out[n]["inliers"]):
                Xr, okr = rest.at(n, kr[m[:, 1]][r[3]], radius=100.0)
                out[n] = {"in": "main", "R": r[0].tolist(), "C": r[1].tolist(), "inliers": r[2], "of": len(m),
                          "pairs": [Xr[okr].tolist(), X[r[3]][okr].tolist()],
                          "ties": [kr[m[:, 1]][r[3]].tolist(), X[r[3]].tolist()]}      # the photo's pixels and main's 3D points
        line += note + ";"
    print(line, flush=True)
json.dump(out, open(work / "lgA.json", "w"))
print("placed in main on 30+ inliers:", len(out))
