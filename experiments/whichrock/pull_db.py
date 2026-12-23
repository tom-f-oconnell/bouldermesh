"""Run on the server over ssh, read-only: the tables that say which climbs, boulders and meshes go together."""
import sqlite3, sys, pickle
c = sqlite3.connect("file:bouldermesh/data/bouldermesh.sqlite?mode=ro", uri=True, timeout=5)
want = {"projects": "id,name,created,status,mesh_id,kind,climb_id,boulder,user_id is not null,approved,deleted_at,area,photos_public,by_link,adding",
        "meshes": "id,name,source,created,replaced_by,boulder,rules,hidden,adds_to,preferred,lat,lng",
        "climbs": "id,source,source_id,url,name,kind,grade,lat,lng,boulder_name,area_path",
        "mesh_links": "mesh_id,climb_id,note", "boulders": "*", "climb_links": "*", "pools": "*",
        "offloads": "path,kind,ref,bytes,marked,done,wanted,confirmed,lost"}
out = {}
for t, cols in want.items():
    cur = c.execute(f"select {cols} from {t}")
    out[t] = ([d[0] for d in cur.description], cur.fetchall())
c.close()
pickle.dump(out, sys.stdout.buffer)
