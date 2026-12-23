"""What the SIFT check says of the shortlists, and what MegaLoc's own score says without it."""
import collections, json, pickle
import numpy as np
from rank import E, Q, A, rid, rocks, R
short, M = {}, {}
for p in (0, 1, 2):
    a, b, _ = pickle.load(open(f"short-{p}.pkl", "rb")); short.update(a); M.update(b)
same = pickle.load(open("same.pkl", "rb")); q_ = {q["i"]: q for q in Q}; dups = json.load(open("dups.json"))
yes = lambda x: x[0] >= 16 and x[1] >= .05
res, wrongpairs = {}, collections.Counter(); ex = {}
def tell(sel, top, per):
    c = collections.Counter(); anywrong = 0; pairs = []
    for i in sel:
        me = rid[q_[i]["rock"]]; hit = {}
        for r, js in list(short[i].items())[:top]:
            ks = [M[i, j][0] for j, _ in js[:per] if yes(M[i, j])]
            if ks: hit[r] = max(ks)
            pairs.append(len(js[:per]))
        best = max(hit, key=hit.get) if hit else None
        c["right" if best == me else "wrong" if best is not None else "none"] += 1
        anywrong += any(r != me for r in hit)
    return c, anywrong, sum(pairs) / len(sel)
sel = list(short); pl = [i for i in sel if q_[i]["placed"]]
for name, s in (("all page photos", sel), ("placed by the mesh", pl)):
    for top, per in ((10, 1), (10, 3), (50, 1), (50, 3)):
        c, w, n = tell(s, top, per); print(f"{name} ({len(s)}): first {top} rocks x {per}: right {c['right']} ({100*c['right']/len(s):.0f}%) wrong {c['wrong']} none {c['none']}; any wrong rock matched {w}; {n:.0f} pairs a photo")
allown = sum(any(yes(v) for (a, j), v in same.items() if a == i and j not in dups.get(str(i), [])) for i in sel) if len(sel) < 300 else None
own = collections.defaultdict(bool)
for (a, j), v in same.items():
    if j not in dups.get(str(a), []) and yes(v): own[a] = True
print("SIFT ties the photo to any fetched photo of its own rock:", sum(own[i] for i in sel), "of", len(sel), "; placed", sum(own[i] for i in pl), "of", len(pl))
# the wrong ones, by pair of rocks
w = collections.defaultdict(list)
for i in sel:
    me = rid[q_[i]["rock"]]
    for r, js in short[i].items():
        k = max(((M[i, j][0], j) for j, _ in js if yes(M[i, j])), default=None)
        if k and r != me: w[tuple(sorted((me, r)))].append((k[0], i, k[1]))
print(len(w), "pairs of rocks tied by a photo of one matching the other")
json.dump([[rocks[a], rocks[b], sorted(v, reverse=True)] for (a, b), v in sorted(w.items(), key=lambda x: -max(x[1])[0])], open("tied.json", "w"))
for (a, b), v in sorted(w.items(), key=lambda x: -max(x[1])[0]): print("  ", max(v)[0], len(v), "/".join(A[rocks[a]][-2:]) or rocks[a], "|", "/".join(A[rocks[b]][-2:]) or rocks[b])
# MegaLoc's score alone
s1 = np.array([max(js[0][1] for js in short[i].values()) for i in sel]); first = np.array([next(iter(short[i])) == rid[q_[i]["rock"]] for i in sel])
second = np.array([list(short[i].values())[1][0][1] for i in sel])
for t in (.3, .35, .4, .45, .5, .55, .6): k = s1 >= t; print(f"score >= {t}: {k.sum()} photos ({100*k.mean():.0f}%), first rock right {100*first[k].mean():.1f}% ({(k & ~first).sum()} wrong)")
