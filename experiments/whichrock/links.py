"""Of the links that comparing every pair of an area's climbs finds, how many comparing each climb with its 8 nearest does,
the nearest being by each model's vectors (relevance.nearest())."""
import collections, json, pickle
import numpy as np
E = json.load(open("index.json")); D = pickle.load(open("../db.pkl", "rb")); T = {t: [dict(zip(c, x)) for x in r] for t, (c, r) in D.items()}
C = {c["id"]: c for c in T["climbs"]}; kind = {b["key"]: b["kind"] for b in T["boulders"]}; made = {p["id"]: p["created"] for p in T["projects"]}
V = {}
for m in ("clip", "dino", "mega"):
    v = np.load(f"emb-{m}.npy").astype(np.float32); v = v[:, :768] if m == "dino" else v; V[m] = v / np.linalg.norm(v, axis=1, keepdims=True)
n = collections.Counter(); best = {}
for p in range(3):
    for (a, b), (k, cov, *_ ) in pickle.load(open(f"all-{p}.pkl", "rb")).items():
        if k >= 16 and cov >= .05: x = (E[a]["leaf"], E[a]["rock"], E[b]["rock"]); n[x] += 1; best[x] = max(best.get(x, (0,)), (k, a, b))
by = collections.defaultdict(lambda: collections.defaultdict(list))
for i, e in enumerate(E): by[e["leaf"]][e["rock"]].append(i)
truth = {x for x, k in n.items() if k >= 2}
colmap = {(l["a"], l["b"]) for l in T["climb_links"] if l["how"] == "colmap"}; tried = {(l["a"], l["b"]): l for l in T["climb_links"]}
rng = np.random.default_rng(0)
def near(leaf, m, k=8, how="mean", grow=False):
    s = by[leaf]; ids = sorted(s, key=lambda c: min(made[E[i]["pid"]] for i in s[c]))
    if m == "random": M = rng.random((len(ids), len(ids))); M = M + M.T
    elif how == "mean":
        x = np.array([V[m][s[c]].mean(0) for c in ids]); x /= np.linalg.norm(x, axis=1, keepdims=True); M = x @ x.T
    else: M = np.array([[(V[m][s[a]] @ V[m][s[b]].T).max() for b in ids] for a in ids])
    out = set()
    for i, a in enumerate(ids):
        o = [j for j in (range(i) if grow else range(len(ids))) if j != i]
        for j in sorted(o, key=lambda j: -M[i, j])[:k]: out.add((leaf, *sorted((a, ids[j]))))
    return out
def groups(leaf, links):
    par = {c: c for c in by[leaf]}
    def f(c):
        while par[c] != c: c = par[c]
        return c
    for _, a, b in links: par[f(a)] = f(b)
    return len({f(c) for c in par})
nm = lambda c: C[c]["name"]
if __name__ == "__main__":
    apart = [l for l in by if kind.get(l) != "boulder"]; one = [l for l in by if kind.get(l) == "boulder"]
    for title, ls, grow in (("all areas, all climbs at once", list(by), False), ("areas of several boulders or unknown, climb by climb as they come", apart, True), ("areas that are one boulder, all at once", one, False)):
        tr = {x for x in truth if x[0] in ls}; cm = {(l, *sorted(p)) for l in ls for i, a in enumerate(sorted(by[l])) for b in sorted(by[l])[i + 1:] for p in [(a, b)] if p in colmap}
        tot = sum(len(by[l]) * (len(by[l]) - 1) // 2 for l in ls); g0 = sum(groups(l, [x for x in tr if x[0] == l]) for l in ls)
        print(f"\n{title}: {len(ls)} areas, {sum(len(by[l]) for l in ls)} climbs, {tot} pairs; {len(tr)} links by SIFT ({g0} groups), {len(cm)} by COLMAP")
        for m, how, k in (("clip", "mean", 8), ("dino", "mean", 8), ("mega", "mean", 8), ("mega", "best", 8), ("clip", "best", 8), ("mega", "best", 4), ("random", "", 8)):
            got = set().union(*(near(l, m, k, how, grow) for l in ls)); f = tr & got
            print(f"  {m:6s} {how:4s} {k} nearest: {len(got)} pairs compared; SIFT links {len(f)}/{len(tr)} ({100*len(f)/max(1,len(tr)):.0f}%), missed {len(tr)-len(f)}, groups {sum(groups(l, [x for x in f if x[0] == l]) for l in ls)}; COLMAP links compared {100*len(cm & got)/max(1,len(cm)):.0f}%")
    c = set().union(*(near(l, "clip") for l in by)); g = set().union(*(near(l, "mega") for l in by)); h = set().union(*(near(l, "mega", 8, "best") for l in by))
    print("\nlinks: both", len(truth & c & g), "only MegaLoc", len(truth & g - c), "only CLIP", len(truth & c - g), "neither", len(truth - c - g), "; with MegaLoc by best photo: only CLIP", len(truth & c - h))
    print("already recorded links among SIFT's", sum(1 for x in truth if (tried.get(x[1:]) or {}).get("pairs", 0) and tried[x[1:]]["pairs"] >= 2), "of", len(truth))
    for t, xs in (("only CLIP compares", truth & c - g), ("only MegaLoc compares", truth & g - c)):
        print(t)
        for x in sorted(xs, key=lambda x: -best[x][0])[:25]: print(f"  {n[x]} pairs, best {best[x][0]} inliers: {nm(x[1])} | {nm(x[2])} [{json.loads(x[0])[-1]}] recorded {(tried.get(x[1:]) or {}).get('how')} {(tried.get(x[1:]) or {}).get('pairs')}")
