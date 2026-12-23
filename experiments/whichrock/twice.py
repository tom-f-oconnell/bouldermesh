"""Rocks that may be filed twice: pairs of rocks whose photos MegaLoc finds alike, their nearest photos matched by SIFT.

    twice.py                    which pairs to compare: twice/todo.pkl
    twice.py <part> <of>        compares its share of them: twice/match-<part>.pkl, {(photo, photo): (inliers, coverage, ...)}
"""
import collections, os, pickle, sys, time
import numpy as np
NEAR, LEAST, PHOTOS = 12, .38, 8      # each rock with its 12 most alike, and any with a pair of photos this alike; 8 pairs of photos each
if len(sys.argv) < 3:
    from rank import R, V, rocks
    v, n = V["MegaLoc"], len(rocks); at = [np.nonzero(R == k)[0] for k in range(n)]
    sim = (v @ v.T).astype(np.float32); best = np.full((n, n), -1.0, np.float32)
    for a in range(n):
        x = sim[at[a]].max(0); np.maximum.at(best[a], R, x); best[a, a] = -1
    cand = {tuple(sorted((a, int(b)))) for a in range(n) for b in np.argsort(-best[a])[:NEAR]} | {(int(a), int(b)) for a, b in zip(*np.nonzero(best >= LEAST)) if a < b}
    todo = {}
    for a, b in sorted(cand):
        x = sim[np.ix_(at[a], at[b])]; c, out = collections.Counter(), []
        for k in np.argsort(-x, axis=None):     # no photo more than twice, so that one odd photo isn't all that's compared
            i, j = int(at[a][k // x.shape[1]]), int(at[b][k % x.shape[1]])
            if c[i] < 2 and c[j] < 2: out.append((float(sim[i, j]), i, j)); c[i] += 1; c[j] += 1
            if len(out) == PHOTOS: break
        todo[a, b] = out
    os.makedirs("twice", exist_ok=True); pickle.dump(todo, open("twice/todo.pkl", "wb"))
    print(len(todo), "pairs of rocks,", sum(map(len, todo.values())), "pairs of photos")
else:
    from gmatch import match_many
    part, of = int(sys.argv[1]), int(sys.argv[2]); jobs = collections.defaultdict(list)
    for ps in pickle.load(open("twice/todo.pkl", "rb")).values():
        for _, i, j in ps: jobs[i].append(j)
    t = time.time(); m = match_many(list(jobs.items())[part::of], batch=16, workers=8)
    pickle.dump(m, open(f"twice/match-{part}.pkl", "wb")); print(len(m), "pairs of photos", round(time.time() - t), "s")
