"""Live meshes that seem to show another rock: none of their own climb's page photos placed, their photos matching another rock's page photos.

Each mesh's placed photos are matched against the page photos (and photos in a mesh with them) of the rocks tied to it. twice/wrong.json."""
import collections, json, pickle, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from climbs import relevance as F
from gmatch import match_many, feat
from rank import E
P = pickle.load(open("manifest.pkl", "rb"))["projects"]; rp = json.load(open("rockprojects.json")); X = json.load(open("twice/whose.json")); at = {(e["pid"], e["file"]): i for i, e in enumerate(E)}
page = collections.defaultdict(list)
for i, e in enumerate(E):
    if e["group"] == "page": page[e["rock"]].append(i)
yes = lambda m: m[0] >= F.MIN_INLIERS and m[1] >= F.MIN_COVERAGE
meshes = {m: (r, q, v["placed"]) for r, ps in rp.items() for q in ps for m, v in P[q]["meshes"].items() if v["placed"]}
pf = {r: {E[j]["file"] for j in js} for r, js in page.items()}
sus = collections.defaultdict(set)
for x in X:
    a, b = x["rocks"]; has = lambda z: z[2] or z[0] > 0 or z[1] > 0
    for t in x["ties"]:
        for me, my, other, o_own in ((t["a"], a, b, t["b_own"]), (t["b"], b, a, t["a_own"])):
            for m, (r, q, pl) in meshes.items():
                if r == my and E[me]["file"] in pl and not (set(pl) & pf.get(r, set())) and has(o_own): sus[m].add(other)
jobs, ref, mine = [], {}, {}
for m, others in sus.items():
    r, q, pl = meshes[m]; me = [at[q, f] for f in pl if (q, f) in at]; mine[m] = me
    own = page[r]; good = {}
    for o in others:
        g = list(page[o]); full = [i for mm, (rr, qq, pp) in meshes.items() if rr == o and set(pp) & pf.get(o, set()) for f in pp if (i := at.get((qq, f))) is not None and i not in g]
        random.Random(0).shuffle(full); good[o] = g + full[:40]
    ref[m] = (own, good); jobs += [(i, sorted(set(own) | {j for g in good.values() for j in g})) for i in me]
print(len(sus), "meshes,", sum(len(j) for _, j in jobs), "pairs"); M = match_many(jobs); out = []
for m in sus:
    r, q, pl = meshes[m]; own, good = ref[m]; k = lambda g: sum(any(yes(M[i, j]) for j in g) for i in mine[m])
    out.append({"mesh": m, "rock": r, "placed": len(pl), "seen": len(mine[m]), "own": k(own), "own_pages": len(own), "others": sorted(((k(g), o) for o, g in good.items()), reverse=True)})
json.dump(out, open("twice/wrong.json", "w"), indent=1)
D = pickle.load(open("db.pkl", "rb")); c, r = D["meshes"]; N = {x[0]: dict(zip(c, x)) for x in r}; A = json.load(open("areas.json")); nm = lambda r: "/".join(A[r][-2:])
for x in sorted(out, key=lambda x: -x["others"][0][0] / max(x["seen"], 1)): print(x["mesh"], N[x["mesh"]]["name"], "[" + nm(x["rock"]) + "]", x["placed"], "placed,", x["seen"], "looked at; own", x["own"], "of", x["own_pages"], "pages;", [(k, nm(o)) for k, o in x["others"]])
