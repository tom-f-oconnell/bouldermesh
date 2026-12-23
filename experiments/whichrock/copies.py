"""Each held-out photo against every other photo of its rock: near-copies (dups.json), and which SIFT ties to it at all."""
import collections, json, pickle, time
import numpy as np
from gmatch import E, match_many
Q = json.load(open("queries.json")); by = collections.defaultdict(list)
for i, e in enumerate(E): by[e["rock"]].append(i)
t = time.time()
got = match_many([(q["i"], [j for j in by[q["rock"]] if j not in set(q["out"])]) for q in Q])
print(len(got), "pairs", round(time.time() - t), "s")
pickle.dump(got, open("same.pkl", "wb"))
E2 = {}
for (q, j), (k, cov, s, n) in got.items():
    if s >= 60 and s >= 0.6 * k and n and s >= 0.5 * n: E2.setdefault(q, []).append((j, k, s, n))
json.dump({q: [x[0] for x in v] for q, v in E2.items()}, open("dups.json", "w"))
print("held-out photos with near-copies", len(E2), "copies", sum(map(len, E2.values())), collections.Counter(E[x[0]]["group"] for v in E2.values() for x in v))
