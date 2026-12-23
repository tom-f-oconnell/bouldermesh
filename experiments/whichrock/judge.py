"""The pairs of rocks SIFT ties, matched again without captions: twice/found.json, the strongest first, and what ties them."""
import collections, glob, json, math, pickle, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import textmask
from climbs import relevance as F
from gmatch import feat
from rank import A, E, rocks
todo = pickle.load(open("twice/todo.pkl", "rb")); M = {}
for f in glob.glob("twice/match-?.pkl"): M.update(pickle.load(open(f, "rb")))
yes = lambda k, c: k >= F.MIN_INLIERS and c >= F.MIN_COVERAGE
hits = {p: [(s, i, j) for s, i, j in ps if (i, j) in M and yes(*M[i, j][:2])] for p, ps in todo.items()}; hits = {p: h for p, h in hits.items() if h}
need = sorted({x for h in hits.values() for _, i, j in h for x in (i, j)}); path = lambda i: f"img/{E[i]['pid']}/photos/{E[i]['file']}"
print(len(M), "pairs of photos matched;", len(hits), "pairs of rocks tied, by", sum(map(len, hits.values())), "pairs of", len(need), "photos")
textmask._load()
def clean(i):       # its features off any caption, and how much of it is captions
    im = cv2.imread(path(i), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION); p, d, sh = feat(i); h, w = im.shape[:2]
    if (w > h) != (sh[1] > sh[0]): im = cv2.imread(path(i)); h, w = im.shape[:2]
    keep = np.ones(len(p), bool); f = sh[1] / w; bs = textmask.boxes(im)
    for x0, y0, x1, y1 in bs: keep &= ~((p[:, 0] >= x0 * f - 4) & (p[:, 0] <= x1 * f + 4) & (p[:, 1] >= y0 * f - 4) & (p[:, 1] <= y1 * f + 4))
    return (p[keep], d[keep].astype(np.float32), sh), len(bs)
with ThreadPoolExecutor(6) as pool: C = dict(zip(need, pool.map(clean, need)))
def again(x):
    _, i, j = x; a, b = C[i][0], C[j][0]
    return F.match(a, b) if min(len(a[0]), len(b[0])) > 8 else (0, 0.0)
flat = [(p, x) for p, h in hits.items() for x in h]
cv2.setNumThreads(1)
with ThreadPoolExecutor(12) as pool: got = list(pool.map(lambda y: again(y[1]), flat))
D = pickle.load(open("db.pkl", "rb")); cols, rows = D["climbs"]; Cl = {r[0]: dict(zip(cols, r)) for r in rows}; rc = json.load(open("rockclimbs.json")); rp = json.load(open("rockprojects.json"))
P = pickle.load(open("manifest.pkl", "rb"))["projects"]
def place(r):
    q = [(Cl[c]["lat"], Cl[c]["lng"]) for c in rc[r] if c in Cl and Cl[c]["lat"] is not None]
    return tuple(np.median(np.array(q), 0)) if q else None
def km(a, b):
    a, b = place(a), place(b)
    return None if not a or not b else round(math.hypot((a[0] - b[0]) * 111.2, (a[1] - b[1]) * 111.2 * math.cos(math.radians(a[0]))), 2)
found = collections.defaultdict(list); lost = collections.Counter()
for (p, (s, i, j)), (k, c) in zip(flat, got):
    if yes(k, c): found[p].append({"in": int(k), "before": int(M[i, j][0]), "sim": round(s, 3), "a": i, "b": j, "same_file": E[i]["file"] == E[j]["file"] or (M[i, j][2] >= .6 * M[i, j][0] and M[i, j][2] >= 60)})
    else: lost[p] += 1
out = []
for (a, b), h in found.items():
    h.sort(key=lambda x: -x["in"]); own = [x for x in h if not x["same_file"]]
    group = lambda i: "web" if E[i]["group"] == "web" else "page" if E[i]["group"] == "page" else "video"
    ms = lambda r: sorted(((len(v["placed"]), k) for q in rp[r] for k, v in P[q]["meshes"].items()), reverse=True)
    out.append({"rocks": [rocks[a], rocks[b]], "names": ["/".join(A[rocks[x]][-2:]) or "; ".join(sorted({Cl[c]["name"] for c in rc[rocks[x]] if c in Cl}))[:60] for x in (a, b)], "km": km(rocks[a], rocks[b]),
                "climbs": [sorted({Cl[c]["name"] for c in rc[rocks[x]] if c in Cl}) for x in (a, b)], "meshes": [ms(rocks[a]), ms(rocks[b])], "ties": h, "own": len(own), "best": own[0]["in"] if own else 0,
                "kinds": collections.Counter("-".join(sorted((group(x["a"]), group(x["b"])))) for x in own)})
out.sort(key=lambda x: (-min(x["own"], 3), -x["best"])); json.dump(out, open("twice/found.json", "w"), indent=1)
print(len(out), "pairs of rocks still tied without captions;", sum(1 for p in lost if p not in found), "tied only by them;", sum(1 for x in out if not x["own"]), "only by the same photo filed under both")
for n, x in enumerate(out): print(f"{n:3d} ties {x['own']}+{len(x['ties']) - x['own']} same photo, best {x['best']}, {x['km']} km, {dict(x['kinds'])}: {x['names'][0]} | {x['names'][1]}")
