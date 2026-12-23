"""Of each pair of rocks SIFT ties: is each tying photo tied to its own rock's climb-page photos too, or only to the other rock's?

A photo counts as tied to a rock's page photos if it matches one, or a mesh of that rock placed it with page photos. twice/whose.json."""
import collections, json, pickle, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from climbs import relevance as F
from gmatch import match_many
from rank import E, G
P = pickle.load(open("manifest.pkl", "rb"))["projects"]; rp = json.load(open("rockprojects.json")); X = json.load(open("twice/found.json"))
page = collections.defaultdict(list)
for i, e in enumerate(E):
    if e["group"] == "page": page[e["rock"]].append(i)
yes = lambda m: m[0] >= F.MIN_INLIERS and m[1] >= F.MIN_COVERAGE
want = collections.defaultdict(set)
for x in X:
    for t in x["ties"]:
        for i in (t["a"], t["b"]):
            for r in x["rocks"]: want[i].update(j for j in page[r] if j != i)
M = match_many([(i, sorted(v)) for i, v in want.items() if v]); print(sum(map(len, want.values())), "pairs of photos matched")
def meshed(i, r):       # page photos of rock r in a mesh of r's that placed this photo
    pf = {E[j]["file"] for j in page[r]}
    return max((len(pf & set(v["placed"])) for q in rp[r] for v in P[q]["meshes"].values() if E[i]["file"] in v["placed"]), default=0)
def tied(i, r): return sum(1 for j in page[r] if j != i and yes(M.get((i, j), (0, 0)))), meshed(i, r) if E[i]["rock"] == r else 0, E[i]["group"] == "page" and E[i]["rock"] == r
out = []
for n, x in enumerate(X):
    a, b = x["rocks"]; ts = []
    for t in x["ties"]: ts.append({**t, "a_own": tied(t["a"], a), "a_other": tied(t["a"], b), "b_own": tied(t["b"], b), "b_other": tied(t["b"], a)})
    has = lambda z: z[2] or z[0] > 0 or z[1] > 0
    both = [t for t in ts if has(t["a_own"]) and has(t["b_own"])]; onlya = [t for t in ts if has(t["a_own"]) and not has(t["b_own"])]; onlyb = [t for t in ts if not has(t["a_own"]) and has(t["b_own"])]
    out.append({**x, "n": n, "ties": ts, "pages": [len(page[a]), len(page[b])], "both": len(both), "only": [len(onlya), len(onlyb)], "verdict": "both" if both else "a's" if onlya and not onlyb else "b's" if onlyb and not onlya else "each way" if onlya else "neither"})
json.dump(out, open("twice/whose.json", "w"), indent=1); print(collections.Counter(x["verdict"] for x in out))
for x in out:
    if x["km"] is None or x["km"] < 30: print(f"{x['n']:3d} {x['verdict']:8s} both {x['both']} only {x['only']} of {len(x['ties'])} pages {x['pages']} best {x['best']} {x['km']} km {x['names'][0]} | {x['names'][1]}")
