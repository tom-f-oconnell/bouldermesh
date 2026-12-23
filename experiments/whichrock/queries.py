"""The held-out photos and, for each, which photos may not help it (its own session's). Writes queries.json."""
import collections, json, pickle, random, re
E = json.load(open("index.json"))
D = pickle.load(open("db.pkl", "rb")); cols, rows = D["climbs"]
C = {r[0]: dict(zip(cols, r)) for r in rows}
rc, rp = json.load(open("rockclimbs.json")), json.load(open("rockprojects.json"))
P = pickle.load(open("manifest.pkl", "rb"))["projects"]
def area(rock):
    cs = [C[c] for c in rc[rock] if c in C]
    ps = [json.loads(c["area_path"] or "[]") for c in cs]
    ps = [p for p in ps if p]
    return max(ps, key=len) if ps else []
A = {r: area(r) for r in rp}
def session(e):
    m = re.search(r"/photo/(\d+)", e["page"] or "") or re.search(r"/climb/(\d+)_", e["url"] or "")
    return int(m[1]) if m else None
random.seed(7)
by = collections.defaultdict(list)
for i, e in enumerate(E): e["i"] = i; e["mp"] = session(e) if e["group"] == "page" else None; by[e["rock"]].append(e)
qs = []
for rock, es in by.items():
    page = [e for e in es if e["group"] == "page"]
    random.shuffle(page)
    used = []
    for e in page:
        if len(used) == 2: break
        if any(e["mp"] and u["mp"] and abs(e["mp"] - u["mp"]) < 1500 for u in used): continue
        out = [x["i"] for x in es if x is e or (x["group"] == "page" and e["mp"] and x["mp"] and abs(e["mp"] - x["mp"]) < 1500)]
        if len(es) - len(out) < 3: continue
        used.append(e); qs.append({"i": e["i"], "rock": rock, "kind": "page", "out": out, "placed": e["placed"]})
    vids = collections.defaultdict(list)
    for e in es:
        if e["group"] == "yt": vids[e["file"].split("_")[1]].append(e)
    if len(vids) >= 2:
        v = random.choice(sorted(vids)); e = random.choice(vids[v])
        out = [x["i"] for x in es if x["file"].split("_")[1] == v or (x["group"] == "yt" and e["credit"] and x["credit"] == e["credit"])]
        if len(es) - len(out) >= 3: qs.append({"i": e["i"], "rock": rock, "kind": "frame", "out": out, "placed": e["placed"]})
same = collections.defaultdict(list)
for e in E:
    for k in {e["file"], e["url"] if e["group"] != "yt" else None} - {None}: same[k].append(e["i"])
cross = 0
for q in qs:
    e = E[q["i"]]; t = set(q["out"])
    if q["kind"] == "page":
        twins = {j for k in (e["file"], e["url"]) for j in same.get(k, [])}
        q["twins_elsewhere"] = sorted({E[j]["rock"] for j in twins} - {q["rock"]}); cross += bool(q["twins_elsewhere"]); t |= twins
    q["out"] = sorted(t)
json.dump(qs, open("queries.json", "w")); json.dump(A, open("areas.json", "w")); json.dump([e["mp"] for e in E], open("mp.json", "w"))
print(len(E), "photos of", len(by), "rocks;", collections.Counter((q["kind"], q["placed"]) for q in qs), "rocks with page queries", len({q["rock"] for q in qs if q["kind"] == "page"}), "same photo filed under two rocks", cross)
print("photos a rock (median)", sorted(len(v) for v in by.values())[len(by) // 2], "areas", collections.Counter(tuple(a[:3]) for a in A.values()).most_common(8))
