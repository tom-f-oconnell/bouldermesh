"""relevance.match() for many pairs: its mutual ratio matches found on the GPU, its fundamental matrix by OpenCV on the CPU.

match_many([(query, [others])]) -> {(query, other): (inliers, coverage, similarity inliers, mutual matches)}, by index.json's numbers.
"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
import cv2, numpy as np, torch
cv2.setNumThreads(1)
E = json.load(open("index.json"))
N = {(e["pid"], e["file"]): i for i, e in enumerate(json.load(open("index-sift.json")))}
@lru_cache(12000)
def feat(i):
    e = E[i]; k = N.get((e["pid"], e["file"]))
    try: z = np.load(f"feat/{k}.npz")
    except OSError: return None
    return z["pts"][:2500], z["des"][:2500], tuple(z["shape"])
def geometry(a):
    p1, p2, shape = a
    F, mask = cv2.findFundamentalMat(p1, p2, cv2.FM_RANSAC, 1.0, 0.999, 5000)
    if F is None or F.shape != (3, 3) or mask is None: return 0, 0.0, 0
    mask = mask.ravel() == 1; k = int(mask.sum())
    if k < 8: return 0, 0.0, 0
    cov = float(cv2.contourArea(cv2.convexHull(p1[mask].reshape(-1, 1, 2))) / (shape[0] * shape[1])); s = 0
    if k >= 40:
        M, m = cv2.estimateAffinePartial2D(p1, p2, ransacReprojThreshold=4.0); s = int(m.sum()) if m is not None else 0
    return k, cov, s
@torch.inference_mode()
def match_many(jobs, batch=32, workers=16):
    out, wait = {}, []
    with ThreadPoolExecutor(workers) as pool:
        for q, others in jobs:
            fq = feat(q)
            for j in others: out[q, j] = (0, 0.0, 0, 0)
            others = [j for j in others if feat(j) is not None]
            if fq is None or not others: continue
            dq = torch.from_numpy(fq[1]).cuda().float()
            for at in range(0, len(others), batch):
                part = others[at:at + batch]; n = [len(feat(j)[1]) for j in part]; M = max(n)
                pad = np.zeros((len(part), M, 128), np.float16)
                for r, j in enumerate(part): pad[r, :n[r]] = feat(j)[1]
                sim = torch.from_numpy(pad).cuda().float() @ dq.T                        # part x theirs x mine
                gone = torch.arange(M, device="cuda")[None, :] >= torch.tensor(n, device="cuda")[:, None]
                sim.masked_fill_(gone[:, :, None], -1.0)
                top, ix = sim.topk(2, dim=1)                                            # my two nearest of theirs
                d = (2 - 2 * top).clamp_min(0).sqrt()
                back = sim.argmax(2)                                                      # theirs: nearest of mine
                me = torch.arange(len(dq), device="cuda")[None].expand(len(part), -1)
                good = (d[:, 0] < 0.8 * d[:, 1]) & (back.gather(1, ix[:, 0]) == me)
                good, ix = good.cpu().numpy(), ix[:, 0].cpu().numpy()
                for r, j in enumerate(part):
                    g = np.nonzero(good[r])[0]
                    if len(g) >= 12: wait.append((q, j, len(g), pool.submit(geometry, (fq[0][g], feat(j)[0][ix[r][g]], fq[2]))))
        for q, j, n, f in wait: out[q, j] = (*f.result(), n)
    return out
if __name__ == "__main__":      # against the filter's own match(), and how long that takes on one core
    import time
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from climbs import relevance as R
    cv2.setNumThreads(1)
    rng = np.random.default_rng(0); by = {}
    for i, e in enumerate(E): by.setdefault(e["rock"], []).append(i)
    pairs = []
    for es in list(by.values())[:60]:
        if len(es) > 3: pairs += [(es[0], j) for j in es[1:4]]
    pairs = [(a, b) for a, b in pairs if feat(a) is not None and feat(b) is not None][:120]
    t = time.time(); mine = match_many([(a, [b]) for a, b in pairs]); g = time.time() - t
    t = time.time(); f = lambda i: (feat(i)[0], feat(i)[1].astype(np.float32), feat(i)[2]); ref = [R.match(f(a), f(b)) for a, b in pairs]; c = time.time() - t
    yes = lambda k, v: k >= R.MIN_INLIERS and v >= R.MIN_COVERAGE
    print(len(pairs), "pairs; same verdict", sum(yes(*mine[p][:2]) == yes(*r) for p, r in zip(pairs, ref)), "matches", sum(yes(*r) for r in ref), "same inliers", sum(mine[p][0] == r[0] for p, r in zip(pairs, ref)), f"; OpenCV on one core {1000*c/len(pairs):.0f} ms a pair, this {1000*g/len(pairs):.0f}")
