"""The filter's SIFT check on MegaLoc's shortlist of each held-out page photo: its 50 nearest rocks, 3 nearest photos of each."""
import json, pickle, sys, time
import numpy as np
from gmatch import match_many
from rank import E, R, V, rid
part = int(sys.argv[1]); v = V["MegaLoc"]
dups = json.load(open("dups.json"))
Q = [q for q in json.load(open("queries.json")) if q["kind"] == "page"][part::3]
short, jobs = {}, []
for q in Q:
    s = v @ v[q["i"]]; s[q["out"] + dups.get(str(q["i"]), [])] = -9
    order, got = np.argsort(-s), {}
    for j in order:
        if s[j] <= -9: break
        g = got.setdefault(int(R[j]), []) if len(got) < 50 or int(R[j]) in got else None
        if g is not None and len(g) < 3: g.append((int(j), float(s[j])))
        if len(got) == 50 and all(len(x) >= 3 for x in got.values()): break
    short[q["i"]] = got; jobs.append((q["i"], [j for g in got.values() for j, _ in g]))
t = time.time(); m = match_many(jobs, workers=8)
pickle.dump((short, m, rid), open(f"short-{part}.pkl", "wb")); print(len(m), "pairs", round(time.time() - t), "s")
