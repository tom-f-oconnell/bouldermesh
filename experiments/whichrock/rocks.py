"""Which rock each project's photos show, and which photos to fetch. Writes rocks.json."""
import collections, json, pickle, re
d = pickle.load(open("db.pkl", "rb"))
T = {t: [dict(zip(c, r)) for r in rows] for t, (c, rows) in d.items()}
man = pickle.load(open("manifest.pkl", "rb"))
P = man["projects"]
C = {c["id"]: c for c in T["climbs"]}
kind = {b["key"]: b["kind"] for b in T["boulders"]}
par = {}
def find(x):
    par.setdefault(x, x)
    while par[x] != x:
        par[x] = par[par[x]]; x = par[x]
    return x
def union(a, b): par[find(a)] = find(b)
leaf = lambda c: json.dumps(json.loads(c["area_path"] or "[]"))
for c in C.values():            # one Mountain Project boulder is one rock
    if c["source"] == "mountainproject" and kind.get(leaf(c)) == "boulder":
        union(c["id"], "leaf:" + leaf(c))
for l in T["climb_links"]:      # photos of the two matched
    if l["pairs"] and l["pairs"] >= 2: union(l["a"], l["b"])
bysid = {(c["source"], c["source_id"]): c["id"] for c in C.values()}
srcs = collections.Counter(c["source"] for c in C.values())
for r in man["same"]:
    a = next((i for (s, x), i in bysid.items() if x == r[0]), None); b = bysid.get(("mountainproject", r[1]))
    if a and b: union(a, b)
norm = lambda s: re.sub(r"\W+", "", re.sub(r"\(.*?\)|sit|stand|start|direct", "", (s or "").lower()))
named = collections.defaultdict(list)
for c in C.values():
    if len(norm(c["name"])) > 3 and c["lat"] is not None: named[norm(c["name"])].append(c)
near = 0
for cs in named.values():       # the same climb from another site
    for i, a in enumerate(cs):
        for b in cs[i + 1:]:
            if a["source"] != b["source"] and abs(a["lat"] - b["lat"]) < .05 and abs(a["lng"] - b["lng"]) < .05:
                union(a["id"], b["id"]); near += 1
for pid, p in P.items():        # what one mesh placed together is one rock
    if not p["meshes"]: continue
    if p["kind"] == "harvest": union("p:" + pid, p["climb"]); continue
    for m in p["meshes"].values():
        for cid, v in ((m["views"] or {}).get("climbs") or {}).items():
            if v.get("photos"): union("p:" + pid, cid)
rocks = collections.defaultdict(list)
for pid, p in P.items():
    if p["meshes"]: rocks[find("p:" + pid)].append(pid)
print("sources", srcs, "same by name", near, "rocks with a live mesh", len(rocks))
json.dump({k: v for k, v in rocks.items()}, open("rockprojects.json", "w"))
members = collections.defaultdict(list)
for cid in C: members[find(cid)].append(cid)
json.dump({k: members[k] for k in rocks}, open("rockclimbs.json", "w"))
n = collections.Counter()
for k, pids in rocks.items():
    src = collections.defaultdict(set)
    for pid in pids:
        p = P[pid]
        info = {f["file"]: f for f in p["files"]}
        for m in p["meshes"].values(): info.update({f["file"]: f for f in m["sources"] if f.get("source")})
        for name in (p["have"] or p["kept"] or []):
            src[name.split("_")[0]].add(name)
    page = {x for s, v in src.items() if s not in ("yt", "vid", "ddg", "commons", "google", "web", "flickr") for x in v}
    n["page>=2"] += len(page) >= 2; n["page>=1"] += len(page) >= 1; n["page1+other"] += len(page) >= 1 and sum(map(len, src.values())) > len(page)
    n["has any"] += bool(src)
print(n)
pre = collections.Counter(x.split("_")[0] for p in P.values() if p["meshes"] for x in (p["kept"] or p["have"]))
print(pre)
print([len(v) for v in list(members.values()) if len(v) > 15])
