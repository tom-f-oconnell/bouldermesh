"""Which photos to fetch of each rock: every page photo, web photos the filter kept, a few frames a video. Writes photos.json."""
import collections, json, pickle, random
P = pickle.load(open("manifest.pkl", "rb"))["projects"]
rocks = json.load(open("rockprojects.json"))
random.seed(1)
WEB, PER_VIDEO, FRAMES, PAGE = 14, 3, 14, 30
def spaced(xs, n): return xs if len(xs) <= n else [xs[int((i + .5) * len(xs) / n)] for i in range(n)]
out, size = [], collections.Counter()
for rock, pids in rocks.items():
    got = {}
    for pid in sorted(pids, key=lambda p: P[p]["kind"] != "boulder"):
        p = P[pid]
        info = {}
        for m in p["meshes"].values(): info.update({f["file"]: f for f in m["sources"] if f.get("source")})
        info.update({f["file"]: f for f in p["files"] if f.get("source")})
        placed = {n for m in p["meshes"].values() for n in m["placed"]}
        for n in (p["kept"] or p["have"]):
            pre = n.split("_")[0]
            if pre == "vid" or pre.startswith(("up", "cap")): continue      # people's uploads: not for a test
            if p["have"] and n not in p["have"]: continue
            e = got.setdefault(n, {"rock": rock, "file": n, "pid": pid, "box": not p["have"], "bytes": p["have"].get(n), "src": pre, "placed": False, **{k: info.get(n, {}).get(k) for k in ("page", "credit", "title", "url", "t")}})
            e["placed"] |= n in placed
            if e["box"] and p["have"].get(n): e.update(pid=pid, box=False, bytes=p["have"][n])
    by = collections.defaultdict(list)
    for e in got.values(): by[{"yt": "yt", "ddg": "web", "commons": "web", "google": "web", "flickr": "web", "web": "web"}.get(e["src"], "page")].append(e)
    pick = lambda xs, n: (lambda a, b: (random.sample(a, min(n, len(a))) + random.sample(b, max(0, min(len(b), n - len(a))))))([x for x in xs if x["placed"]], [x for x in xs if not x["placed"]])
    out += [{**e, "group": "page"} for e in pick(by["page"], PAGE)] + [{**e, "group": "web"} for e in pick(by["web"], WEB)]
    vids = collections.defaultdict(list)
    for e in sorted(by["yt"], key=lambda e: e["file"]): vids[e["file"].split("_")[1]].append(e)
    frames = []
    for v in vids.values():
        pl = [e for e in v if e["placed"]]; frames.append(spaced(pl or v, PER_VIDEO))
    take = []
    for r in range(PER_VIDEO):
        for f in frames:
            if r < len(f): take.append(f[r])
    out += [{**e, "group": "yt"} for e in take[:FRAMES]]
c = collections.Counter((e["group"], e["box"]) for e in out)
b = collections.Counter()
for e in out: b[e["group"], e["box"]] += e["bytes"] or 0
print(len(out), c, {k: round(v / 1e9, 2) for k, v in b.items()})
print("credited page", sum(bool(e["credit"]) for e in out if e["group"] == "page"), "titled", sum(bool(e["title"]) for e in out if e["group"] == "page"), "placed page", sum(e["placed"] for e in out if e["group"] == "page"))
json.dump(out, open("photos.json", "w"))
for box in (False, True):
    fs = sorted({f"{e['pid']}/photos/{e['file']}" for e in out if e["box"] == box})
    for i in range(6): open(f"list-{'box' if box else 'vol'}-{i}", "w").write("\n".join(fs[i::6]) + "\n")
    print(box, len(fs))
