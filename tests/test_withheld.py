#!/usr/bin/env python3
"""What's kept from the site's visitors: uploads in no climbing area (editors'), what's taken at a gym its owner keeps to
themselves (the owner's alone), and a made-up gym (demogym.py), in each list and page that would give them away."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-withheld-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import demogym  # noqa: E402
import gyms  # noqa: E402
import server  # noqa: E402

server.init_db()
with server._db_lock, server.db() as con:
    server.links_mod.init(con)
server.EDIT_TOKEN = "s3cret"
HOME, GYM, ROCK = (34.16, -118.13), (34.20, -118.13), (34.34, -118.01)


def account(name: str, role: str) -> tuple[str, dict]:
    got = server.ACCOUNTS.join(server.ACCOUNTS.invite(role)["code"], name)
    return got["user"]["id"], {"Authorization": f"Bearer {got['token']}"}


sam, SAM = account("Sam", "user")
other, OTHER = account("Other", "user")
_, EDITOR = account("Ed", "editor")
OWNER = {"Authorization": "Bearer s3cret"}
NOBODY: dict = {}


def upload(n: int, at, uid=sam, approved=1, area=None, climb=None, old=False) -> tuple[str, str]:
    pid, mid = f"{n:012x}", f"{0xa000 + n:012x}"
    (server.PROJECTS / pid / "photos").mkdir(parents=True)
    (server.PROJECTS / pid / server.CAPTURE_FILE).write_text(json.dumps({"shots": [], "place": {"lat": at[0], "lng": at[1]}}))
    server.q("INSERT INTO projects(id,name,created,kind,status,mesh_id,user_id,approved,area,climb_id) VALUES(?,?,?,?,?,?,?,?,?,?)", pid, f"upload {n}", n,
             "user", "done", mid, uid, approved, area and json.dumps({"name": area, "auto": True}), climb, write=True)
    for m in [mid] + ([f"{0xb000 + n:012x}"] if old else []):
        (server.MESHES / m).mkdir(parents=True)
        (server.MESHES / m / "mesh.glb").write_bytes(b"x")
        (server.MESHES / m / "cameras.json").write_text("[]")
        server.q("INSERT INTO meshes(id,name,filename,source,created,lat,lng,replaced_by) VALUES(?,?,?,?,?,?,?,?)", m, f"upload {n}", "mesh.glb", f"project:{pid}", n,
                 *at, None if m == mid else mid, write=True)
    return pid, mid


courtyard = upload(1, HOME, uid=None)           # not a gym's, but taken where the owner's wall is
sink = upload(2, HOME, uid=None, old=True)
atgym = upload(3, GYM)
desk = upload(4, (34.5, -117.0))
rock = upload(5, ROCK, area="Horse Flats")
unapproved = upload(6, ROCK, approved=0, area="Horse Flats")
of_climb = upload(7, ROCK, climb="c1")
adds = upload(8, ROCK)                          # to a mesh that's in an area, and to one that isn't
adds_desk = upload(9, ROCK)
server.q("UPDATE meshes SET adds_to=? WHERE id=?", rock[1], adds[1], write=True)
server.q("UPDATE meshes SET adds_to=? WHERE id=?", desk[1], adds_desk[1], write=True)
home = gyms.assign(server.GYMS, sink[0], *HOME)
wall = gyms.assign(server.GYMS, atgym[0], *GYM)
demo = demogym.make(server.GYMS)
old_sink = f"{0xb002:012x}"
NAMES = {courtyard: "courtyard", sink: "sink", atgym: "atgym", desk: "desk", rock: "rock", unapproved: "unapproved", of_climb: "of_climb", adds: "adds", adds_desk: "adds_desk"}

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def req(path: str, headers: dict, body: dict | None = None):
    r = urllib.request.Request(B + path, headers={**headers, **({"Content-Type": "application/json"} if body is not None else {})},
                               data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r) as resp:
            got = resp.read()
            return resp.status, json.loads(got) if "json" in resp.headers["Content-Type"] else got.decode()
    except urllib.error.HTTPError as e:
        return e.code, None


SHOWN = {"rock", "of_climb", "adds"}
MAY = {"nobody": (NOBODY, SHOWN), "other": (OTHER, SHOWN), "sam": (SAM, SHOWN | {"atgym", "desk", "unapproved", "adds_desk"}),
       "editor": (EDITOR, set(NAMES.values()) - {"courtyard", "sink"}), "owner": (OWNER, set(NAMES.values()))}


def check() -> None:
    """Each list and page gives each who asks what they may see, and no more."""
    for who, (headers, may) in MAY.items():
        with server._mesh_list_lock:
            server._mesh_lists_kept.clear()
        ids = {m["id"] for m in req("/api/meshes", headers)[1]}
        got = {NAMES[k] for k in NAMES if k[1] in ids}
        assert got == may, (who, "meshes", got ^ may)
        assert (old_sink in ids) == ("sink" in may), (who, "an older version")
        ids = {m["id"] for m in req("/api/capture/meshes", headers)[1]}
        assert {NAMES[k] for k in NAMES if k[1] in ids} == may, (who, "the apps' list")
        ids = {p["id"] for p in req("/api/projects", headers)[1]}
        assert {NAMES[k] for k in NAMES if k[0] in ids} == may, (who, "projects", {NAMES[k] for k in NAMES if k[0] in ids} ^ may)
        fresh = req("/api/capture/fresh?ids=" + ",".join(k[1] for k in NAMES), headers)[1]
        ids = {m["id"] for m in req("/api/climbs?meshes=1&limit=100&offset=0", headers)[1]}
        for k, name in NAMES.items():
            assert (req(f"/api/projects/{k[0]}", headers)[0] == 200) == (name in may), (who, name, "project")
            assert (req(f"/api/projects/{k[0]}/harvest", headers)[0] == 200) == (name in may), (who, name, "harvest")
            assert (fresh[k[1]].get("gone") is None) == (name in may), (who, name, "fresh")
            assert name in may or k[1] not in ids, (who, name, "climbs")
            assert name in may or req(f"/api/meshes/{k[1]}/nearby", headers)[0] == 404, (who, name, "nearby")
        near = {m["id"] for m in req(f"/api/meshes/{rock[1]}/nearby?radius=50", headers)[1]["meshes"]}
        assert {NAMES[k] for k in NAMES if k[1] in near} == (may & {"unapproved", "of_climb", "adds", "adds_desk"}), (who, "near the rock")
        page = req(f"/m/{desk[1]}", headers)[1]
        assert "upload 4" not in page and "upload 5" in req(f"/m/{rock[1]}", headers)[1], "a page's head is anyone's"
        geo = {f["properties"]["id"] for f in req("/api/geojson", headers)[1]["features"]}
        assert {NAMES[k] for k in NAMES if k[1] in geo} == may, (who, "the map")
        # gyms
        sees = {g["id"] for g in req("/api/gyms", headers)[1]["gyms"]}
        want = {"atgym": wall["id"], "sink": home["id"]}
        want = {g for n, g in want.items() if n in may} | ({demo} if who == "owner" else set())
        assert sees == want, (who, "gyms", sees ^ want)
        for g in (wall["id"], home["id"], demo):
            for path in ("", "/library", "/replicas"):
                assert (req(f"/api/gyms/{g}{path}", headers)[0] == 200) == (g in want), (who, g, path)
        if headers:
            g = req(f"/api/gyms/near?lat={HOME[0]}&lng={HOME[1]}", headers)[1]["gym"]
            assert bool(g) == (home["id"] in want), (who, "near home")


assert gyms.set_seen(server.GYMS, home["id"], "owner") and gyms.set_seen(server.GYMS, home["id"], "x") is None
check()

# the owner says who sees a gym: not an editor, nor for one kept from them anything else
seen = f"/api/gyms/{wall['id']}/seen"
assert req(seen, EDITOR, {"seen": "all"})[0] == 403 and req(seen, OTHER, {"seen": "all"})[0] == 401 and req(seen, OWNER, {"seen": "x"})[0] == 400
for path, body in (("", {"name": "Mine"}), ("/again", {}), ("/move", {"project": sink[0], "to": "new"}), ("/replicas", {"mesh": rock[1], "set": "s"})):
    assert req(f"/api/gyms/{home['id']}{path}", EDITOR, body)[0] == 404, path
assert "seen" not in req(f"/api/gyms/{wall['id']}", EDITOR)[1] and req(f"/api/gyms/{wall['id']}", OWNER)[1]["seen"] == "editors"
assert {o["id"] for o in req(f"/api/gyms/{wall['id']}", EDITOR)[1]["others"]} == set() and \
    {o["id"] for o in req(f"/api/gyms/{wall['id']}", OWNER)[1]["others"]} == {home["id"]}
assert req(seen, OWNER, {"seen": "all"})[1] == {"seen": "all"}
for headers, may in MAY.values():
    may.add("atgym")
check()

# the made-up gym: its holds and walls, none of them taken for guesses, and not emptied by looking its captures over again
g = req(f"/api/gyms/{demo}", OWNER)[1]
assert g["demo"] and g["holds"] == 18 == len(g["library"]) and all(h["grip"] for h in g["library"]), g["holds"]
assert [round(p["overhang_deg"]) for p in g["sections"][0]["panels"]] == [0, 30, 45]
assert req(f"/api/gyms/{demo}/again", OWNER, {})[0] == 404
import replica  # noqa: E402
got = replica.gym(server.GYMS, demo, server.MESHES)
assert max(h["guessed"] for h in got["library"]) < 0.05 and {h["count"] for h in got["library"]} == {3}, [(h["id"], h["guessed"]) for h in got["library"]]
assert demogym.make(server.GYMS) == demo and sum(x["id"] == demo for x in gyms.load(server.GYMS)) == 1
httpd.shutdown()
print("ok: kept back uploads, gyms and the demo gym")
