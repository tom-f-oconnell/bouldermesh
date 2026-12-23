"""Run on the server over ssh, read-only: each harvested project's photos, where they came from, and which its mesh placed."""
import json, os, pickle, sqlite3, sys
D = "bouldermesh/data"
c = sqlite3.connect(f"file:{D}/bouldermesh.sqlite?mode=ro", uri=True, timeout=5)
same = c.execute("select * from same_climbs").fetchall()
projects = c.execute("select id,mesh_id,kind,climb_id,boulder from projects where kind in ('harvest','boulder') and deleted_at is null").fetchall()
live = {m: s for m, s in c.execute("select id,source from meshes where replaced_by is null and hidden is null")}
gone = {p for p, in c.execute("select path from offloads where kind='photos' and done is not null")}
c.close()
of = {}
for m, s in live.items():
    if s and s.startswith("project:"):
        of.setdefault(s[8:], []).append(m)
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None
out = {}
for pid, mesh, kind, climb, boulder in projects:
    d = f"{D}/projects/{pid}"
    try:
        have = {e.name: e.stat().st_size for e in os.scandir(f"{d}/photos") if e.is_file()}
    except OSError:
        have = {}
    s, r = load(f"{d}/sources.json"), load(f"{d}/relevance.json")
    keep = ("file", "url", "page", "credit", "source", "title", "t", "climb", "found_by", "license", "climbs")
    files = [{k: f[k] for k in keep if f.get(k) is not None} for f in (s or {}).get("files") or []]
    meshes = {}
    for m in of.get(pid, []):
        cams, mod = load(f"{D}/meshes/{m}/cameras.json"), load(f"{D}/meshes/{m}/photo_sources.json")
        views = load(f"{D}/meshes/{m}/views.json")
        meshes[m] = {"placed": [x["name"] for x in cams or []], "sources": [{k: f[k] for k in keep if f.get(k) is not None} for f in (mod or {}).get("photos") or []], "views": views}
    out[pid] = {"kind": kind, "climb": climb, "boulder": boulder, "mesh_id": mesh, "have": have, "offloaded": f"projects/{pid}/photos" in gone, "files": files,
                "extra": {k: (s or {}).get(k) for k in ("pooled", "climbs", "photos")}, "kept": (r or {}).get("kept"), "meshes": meshes}
pickle.dump({"same": same, "projects": out}, sys.stdout.buffer)
