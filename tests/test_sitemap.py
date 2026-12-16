#!/usr/bin/env python3
"""The sitemap robots.txt points search engines to (sitemap(), robots_txt()): the links of climbs and boulders that open
a mesh anyone may see, and none of those whose meshes are hidden, kept back or replaced. Offline.

    python3 tests/test_sitemap.py
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-sitemap-")
os.environ["DATA_DIR"] = tmp
os.environ["SITE_URL"] = "https://boulderme.sh"

import server  # noqa: E402

try:
    server.init_db()
    with server.db() as con:
        server.links_mod.init(con)
    day = time.mktime((2026, 12, 1, 12, 0, 0, 0, 0, -1))
    ROCK = json.dumps(["CA", "Stoney Point", "Rock Boulder"])
    server.q("INSERT INTO boulders(key, name, kind, routes) VALUES(?, 'Rock Boulder', 'boulder', 2)", ROCK, write=True)
    server._kinds_gen += 1
    climbs = {"c1": ("The Crack", ROCK), "c2": ("The Slab", ROCK), "c3": ("Own Mesh", ROCK),
              "c4": ("Hidden One", json.dumps(["CA", "Elsewhere", "Hidden Rock"])),
              "c5": ("Kept Back", json.dumps(["CA", "Elsewhere", "Kept Rock"])),
              "c6": ("No Mesh Yet", json.dumps(["CA", "Elsewhere", "Bare Rock"]))}
    for n, (cid, (name, path)) in enumerate(climbs.items(), 1):
        server.q("INSERT INTO climbs(id,source,source_id,name,grade,area_path,created) VALUES(?,'mountainproject',?,?,'V3',?,?)",
                 cid, str(n), name, path, day + n, write=True)
    meshes = [("m1", ROCK, day, None, None),               # the boulder's: its climbs' pages open it
              ("m0", ROCK, day - 86400, "m1", None),     # an older version of it
              ("m2", None, day + 86400, None, None),      # c3's own, a day later
              ("m3", None, day, None, day),               # c4's, hidden as a failure
              ("m4", None, day, None, None)]              # c5's, kept back
    for mid, boulder, created, replaced, hidden in meshes:
        server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,'m.glb','upload',?)", mid, mid, created, write=True)
        server.q("UPDATE meshes SET boulder=?, replaced_by=?, hidden=? WHERE id=?", boulder, replaced, hidden, mid, write=True)
    for mid, cid in (("m2", "c3"), ("m3", "c4"), ("m4", "c5")):
        server.q("INSERT INTO mesh_links(mesh_id,climb_id,note,created) VALUES(?,?,'',?)", mid, cid, day, write=True)
    server.withheld_meshes = lambda: {"m4": ("someone", "editors", "p1")}

    xml = server.sitemap().decode()
    got = dict(re.findall(r"<url><loc>([^<]+)</loc><lastmod>([^<]+)</lastmod></url>", xml))
    names, boulders = server.link_names()
    want = {f"https://boulderme.sh/c/{names[c]}" for c in ("c1", "c2", "c3")} | {f"https://boulderme.sh/b/{boulders[ROCK]}"}
    assert set(got) == want, (sorted(got), sorted(want))
    assert got[f"https://boulderme.sh/c/{names['c1']}"] == "2026-12-01", got
    assert got[f"https://boulderme.sh/c/{names['c3']}"] == "2026-12-02", "its own mesh, the newest it opens"
    assert got[f"https://boulderme.sh/b/{boulders[ROCK]}"] == "2026-12-02", "its climbs' own meshes are its too"
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">')
    print("sitemap OK")

    assert server.robots_txt() == b"Sitemap: https://boulderme.sh/sitemap.xml\n"
    server.SITE_URL = None
    assert server.sitemap() is None and server.robots_txt() == b"", "no address: nothing to point to"
    print("robots.txt OK")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
