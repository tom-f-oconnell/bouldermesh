"""The lowest areas with 10 or more climbs that have photos, where only each climb's 8 nearest are compared, and each climb's
sample of 6 photos as the server takes it (climb_samples()). Writes links/photos.json and the lists to fetch."""
import collections, json, os, pickle, shlex, subprocess
from pathlib import Path
d = pickle.load(open("db.pkl", "rb")); T = {t: [dict(zip(c, x)) for x in r] for t, (c, r) in d.items()}
P = pickle.load(open("manifest.pkl", "rb"))["projects"]; name = {p["id"]: p["name"] or "" for p in T["projects"]}
byc = collections.defaultdict(list)
for k, p in P.items():
    if p["kind"] == "harvest" and (p["have"] or p["kept"]) and not name[k].endswith("pooled)"): byc[p["climb"]].append(k)
leaf = collections.defaultdict(list)
for c in T["climbs"]:
    if byc.get(c["id"]) and c["area_path"]: leaf[json.dumps(json.loads(c["area_path"]))].append(c["id"])
big = {k: v for k, v in leaf.items() if len(v) >= 10}
pids = sorted({h for v in big.values() for c in v for h in byc[c]})
code = "import json,sys\nout={}\nfor p in json.loads(sys.argv[1]):\n  try: out[p]=[f['file'] for f in json.load(open(f'bouldermesh/data/projects/{p}/sources.json')).get('files') or [] if f.get('pooled_from')]\n  except OSError: pass\nprint(json.dumps(out))"
pooled = json.loads(subprocess.run(["ssh", "-o", "BatchMode=yes", "bouldermesh", "python3 -c " + shlex.quote(code) + " " + shlex.quote(json.dumps(pids))], capture_output=True, text=True, check=True).stdout)
UNTRUSTED = ("commons", "flickr", "google", "ddg", "web")
def sample(cid, n=6):
    own = sorted((h, f) for h in byc[cid] for f in (P[h]["have"] or P[h]["kept"]) if f.split("_")[0] not in UNTRUSTED + ("vid",) and not f.startswith(("up", "cap")) and f not in pooled.get(h, []))
    if len(own) <= n: return own
    fr = [x for x in own if x[1].startswith("yt_")]; st = [x for x in own if not x[1].startswith("yt_")][:n]; room = n - len(st)
    return st + [fr[int(i * len(fr) / room)] for i in range(room)]
out = {}
for k, v in big.items():
    s = {c: sample(c) for c in v}; s = {c: x for c, x in s.items() if x}
    if len(s) >= 10: out[k] = s
os.makedirs("links", exist_ok=True)
json.dump([{"pid": h, "file": f, "rock": c, "leaf": k, "group": "yt" if f.startswith("yt_") else "page"} for k, s in out.items() for c, v in s.items() for h, f in v],
          open("links/photos.json", "w"))
kind = {b["key"]: b["kind"] for b in T["boulders"]}
print(len(out), "areas", collections.Counter(kind.get(k) for k in out), sum(map(len, out.values())), "climbs", "pooled photos left out", sum(map(len, pooled.values())))
need = {x for s in out.values() for v in s.values() for x in v}; have = {x for x in need if Path(f"img/{x[0]}/photos/{x[1]}").exists()}
print(len(need), "photos,", len(have), "here; pairs of photos", sum(len(a) * len(b) for s in out.values() for i, a in enumerate(s.values()) for b in list(s.values())[i + 1:]))
for box in (0, 1):
    fs = sorted(f"{h}/photos/{f}" for h, f in need - have if bool(P[h]["have"]) != bool(box))
    print("box" if box else "vol", len(fs))
    for i in range(6): open(f"list-{'box' if box else 'vol'}-{i}", "w").write("".join(x + "\n" for x in fs[i::6]))
