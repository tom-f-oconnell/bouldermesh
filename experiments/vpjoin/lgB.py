"""ALIKED + LightGlue against the pipeline's GPU SIFT on ordinary pairs: every pair of the left-out scene's 84 photos.
Counted the same way for both: matches that agree with the model's own cameras (epipolar, 4 px at 2400 px), so no
RANSAC of either's is trusted. By how much closer one photo is to the rock than the other.  Writes lgB.json."""
import itertools, json, sqlite3, sys, time
sys.path.insert(0, "/j/t")
from jl import *
import cv2, torch
from lightglue import LightGlue, ALIKED
from lightglue.utils import numpy_image_to_torch, rbd

SIDE, KPS = int(sys.argv[1]) if len(sys.argv) > 1 else 1600, int(sys.argv[2]) if len(sys.argv) > 2 else 4096
dev = "cuda"
ex = ALIKED(max_num_keypoints=KPS, detection_threshold=0.01).eval().to(dev)
lg = LightGlue(features="aliked").eval().to(dev)
rest = Model(work / "rest-unpacked" / "model")
con = sqlite3.connect(f"file:{work / 'database.db'}?mode=ro", uri=True)
ids = {n: i for i, n in con.execute("SELECT image_id, name FROM images")}
names = sorted(n for n in rest.by if n in ids)
info, feats, t0 = {}, {}, time.time()
for n in names:
    im = rest.by[n]; cam = rest.rec.camera(im.camera_id); R, t = pose(im)
    img = cv2.cvtColor(cv2.imread(f"/vp/photos/{n}"), cv2.COLOR_BGR2RGB)
    with torch.no_grad():
        f = ex.extract(numpy_image_to_torch(img).to(dev), resize=SIDE if max(img.shape[:2]) > SIDE else None)
    kl = f["keypoints"][0].cpu().numpy().astype(float)
    ks = keypoints(con, ids[n])
    norm = lambda k: np.array([cam.cam_from_img(p) for p in k])[:, :2] if len(k) else np.zeros((0, 2))
    info[n] = dict(R=R, t=t, f=cam.params[0] * min(1.0, 2400 / max(cam.width, cam.height)), depth=float(np.median(rest._depths(n)[1])),
                   web=not n.startswith("upd"), nl=norm(kl), ns=norm(ks), n_lg=len(kl), n_sift=len(ks))
    feats[n] = f
t_ext = time.time() - t0

def agree(a, b, xa, xb):
    """How many of the matched points (normalised) agree with the model's two cameras."""
    if not len(xa):
        return 0
    A, B = info[a], info[b]
    R = B["R"] @ A["R"].T; t = B["t"] - R @ A["t"]
    E = np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]]) @ R
    ha, hb = np.column_stack([xa, np.ones(len(xa))]), np.column_stack([xb, np.ones(len(xb))])
    l2, l1 = ha @ E.T, hb @ E
    d = (hb * l2).sum(1) ** 2 / (l2[:, 0] ** 2 + l2[:, 1] ** 2 + l1[:, 0] ** 2 + l1[:, 1] ** 2 + 1e-18)
    return int((d < (4.0 / (0.5 * (A["f"] + B["f"]))) ** 2).sum())

rows, t0 = [], time.time()
for a, b in itertools.combinations(names, 2):
    with torch.no_grad():
        m = rbd(lg({"image0": feats[a], "image1": feats[b]}))["matches"].cpu().numpy()
    ms = matches(con, ids, a, b)
    rows.append(dict(a=a, b=b, gap=max(info[a]["depth"], info[b]["depth"]) / min(info[a]["depth"], info[b]["depth"]),
                     kind="web-web" if info[a]["web"] and info[b]["web"] else "phone-web" if info[a]["web"] or info[b]["web"] else "phone-phone",
                     lg_raw=len(m), lg=agree(a, b, info[a]["nl"][m[:, 0]], info[b]["nl"][m[:, 1]]) if len(m) else 0,
                     sift_raw=len(ms), sift=agree(a, b, info[a]["ns"][ms[:, 0]], info[b]["ns"][ms[:, 1]]) if len(ms) else 0))
t_match = time.time() - t0
json.dump(rows, open(work / f"lgB-{SIDE}-{KPS}.json", "w"))
print(f"ALIKED at {SIDE} px, up to {KPS} keypoints (median {int(np.median([i['n_lg'] for i in info.values()]))}; SIFT's median {int(np.median([i['n_sift'] for i in info.values()]))}):"
      f" extraction {t_ext:.0f} s for {len(names)} photos, LightGlue {t_match:.0f} s for {len(rows)} pairs ({t_match / len(rows) * 1000:.0f} ms a pair)")
def table(sel, label):
    r = [x for x in rows if sel(x)]
    if not r:
        return
    S, L = np.array([x["sift"] for x in r]), np.array([x["lg"] for x in r])
    e = (S >= 15) | (L >= 15)
    print(f"{label:34s} pairs {len(r):5d} | tied (15+ agreeing): SIFT {int((S >= 15).sum()):4d}, LightGlue {int((L >= 15).sum()):4d}, both {int(((S >= 15) & (L >= 15)).sum()):4d},"
          f" only SIFT {int(((S >= 15) & (L < 15)).sum()):3d}, only LightGlue {int(((L >= 15) & (S < 15)).sum()):3d} | median agreeing where either ties: SIFT {int(np.median(S[e])) if e.any() else 0}, LightGlue {int(np.median(L[e])) if e.any() else 0}")
table(lambda x: True, "all pairs")
for lo, hi in ((1, 1.5), (1.5, 3), (3, 6), (6, 12), (12, 1e9)):
    table(lambda x: lo <= x["gap"] < hi, f"one {lo}-{hi if hi < 1e8 else 'up'}x closer")
for k in ("phone-phone", "phone-web", "web-web"):
    table(lambda x: x["kind"] == k, k)
