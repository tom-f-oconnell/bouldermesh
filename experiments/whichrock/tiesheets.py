"""Contact sheets of pairs of rocks in twice/whose.json: the two photos that tie each best, with where they match.

python3 tiesheets.py out.jpg [n ...]: the pairs by their numbers there, or without any, those with a photo of each tied to its own rock's page.
"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np
from gmatch import feat
from rank import E
W, H = 380, 270
tag = lambda i: E[i]["file"].split("_")[1] if E[i]["group"] == "yt" else E[i]["file"]       # a video's frames are one source
def best(x): return max(x["ties"], key=lambda t: (not t["same_file"] and tag(t["a"]) != tag(t["b"]), t["in"]))
def side(i, pts, sh):
    im = cv2.imread(f"img/{E[i]['pid']}/photos/{E[i]['file']}"); f = min(W / im.shape[1], H / im.shape[0]); im = cv2.resize(im, None, fx=f, fy=f, interpolation=cv2.INTER_AREA); g = im.shape[1] / sh[1]
    for p in pts: cv2.circle(im, (int(p[0] * g), int(p[1] * g)), 3, (80, 255, 80), -1, cv2.LINE_AA)
    b = np.zeros((H, W, 3), np.uint8); b[:im.shape[0], :im.shape[1]] = im; return b
def tile(x):
    t = best(x); a, b = feat(t["a"]), feat(t["b"]); da, db = a[1].astype(np.float32), b[1].astype(np.float32); bf = cv2.BFMatcher(cv2.NORM_L2)
    g = [m for m, k in bf.knnMatch(da, db, k=2) if m.distance < .8 * k.distance]; back = {m.queryIdx: m.trainIdx for m in bf.match(db, da)}; g = [m for m in g if back.get(m.trainIdx) == m.queryIdx]
    p, q = a[0][[m.queryIdx for m in g]], b[0][[m.trainIdx for m in g]]; _, mask = cv2.findFundamentalMat(p, q, cv2.FM_RANSAC, 1.0, .999, 5000); mask = mask.ravel()[:len(p)] == 1
    bar = np.zeros((38, 2 * W, 3), np.uint8); line = lambda s, y, c: cv2.putText(bar, s.encode("ascii", "replace").decode()[:108], (3, y), 0, .42, c, 1, cv2.LINE_AA)
    line(f"{x['n']}: {x['names'][0]} | {x['names'][1]}", 15, (255, 255, 255)); line(f"{t['in']} inliers, {x['km']} km, {E[t['a']]['group']}-{E[t['b']]['group']}, {x['verdict']}{', same photo' if t['same_file'] else ''}", 32, (255, 220, 160))
    return np.vstack([bar, np.hstack([side(t["a"], p[mask], a[2]), side(t["b"], q[mask], b[2])])])
if __name__ == "__main__":
    cv2.setNumThreads(1); X = json.load(open("twice/whose.json")); ns = list(map(int, sys.argv[2:])) or [x["n"] for x in X if x["verdict"] == "both"]
    with ThreadPoolExecutor(12) as pool: T = list(pool.map(lambda n: tile(X[n]), ns))
    if len(T) % 2: T.append(np.zeros_like(T[0]))
    cv2.imwrite(sys.argv[1], np.vstack([np.hstack(T[k:k + 2]) for k in range(0, len(T), 2)]), [1, 80])
