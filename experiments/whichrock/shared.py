"""Meshes of different rocks made from the same photos: what share of each one's placed photos is the other's too (twice/shared.json)."""
import collections, json, pickle
P = pickle.load(open("manifest.pkl", "rb"))["projects"]; rp = json.load(open("rockprojects.json")); A = json.load(open("areas.json")); rc = json.load(open("rockclimbs.json"))
D = pickle.load(open("db.pkl", "rb")); c, r = D["climbs"]; C = {x[0]: dict(zip(c, x)) for x in r}; c, r = D["meshes"]; MN = {x[0]: dict(zip(c, x)) for x in r}
M = {}
for rock, pids in rp.items():
    for p in pids:
        for m, v in P[p]["meshes"].items():
            if v["placed"]: M[m] = {"rock": rock, "files": set(v["placed"]), "src": {f["file"]: f for f in v["sources"]}, "climb": P[p]["climb"], "kind": P[p]["kind"]}
where = collections.defaultdict(set)
for m, x in M.items():
    for f in x["files"]: where[f].add(m)
n = collections.Counter((a, b) for s in where.values() for a in s for b in s if a < b and M[a]["rock"] != M[b]["rock"])
page = lambda m: sum(f.split("_")[0] not in ("yt", "vid", "ddg", "commons", "google", "web", "flickr") for f in M[m]["files"]); name = lambda m: f"{MN[m]['name']} [{'/'.join(A.get(M[m]['rock'], [])[-2:])}] {m} {len(M[m]['files'])} placed, {page(m)} page"
big = {p: k for p, k in n.items() if k >= 3 and k / min(len(M[p[0]]["files"]), len(M[p[1]]["files"])) >= .15}
par = {}
def f(x):
    par.setdefault(x, x)
    while par[x] != x: x = par[x]
    return x
for a, b in big: par[f(a)] = f(b)
g = collections.defaultdict(list)
for m in par: g[f(m)].append(m)
print(len(M), "live meshes;", len(n), "pairs of different rocks share a placed photo,", len(big), "share 3 or more and 15%")
out = []
for ms in sorted(g.values(), key=lambda v: -len(v)):
    v = collections.Counter(f for m in ms for f in M[m]["files"]); sh = [f for f, k in v.items() if k > 1]; tags = collections.Counter(f.split("_")[1] if f.startswith("yt_") else "web/page" for f in sh)
    src = {}
    for m in ms:
        for f_ in M[m]["files"]:
            if f_.startswith("yt_"): src.setdefault(f_.split("_")[1], (M[m]["src"].get(f_, {}).get("title"), M[m]["src"].get(f_, {}).get("url")))
    print("\n" + str(len(ms)), "meshes; shared photos", len(sh), {t: k for t, k in tags.most_common(4)})
    for t, _ in tags.most_common(2): print("   video", t, src.get(t))
    for m in sorted(ms, key=lambda m: -len(M[m]["files"])): print("     ", name(m), "| shared with another here", sum(1 for x in M[m]["files"] if v[x] > 1))
    out.append({"meshes": ms, "shared": sh})
json.dump(out, open("twice/shared.json", "w"))
