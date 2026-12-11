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

# ---- photos: an upload's kept from visitors by a signed link or who may see it, and never with where they were taken --------
import io  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
from PIL import Image  # noqa: E402


def raw(path: str, headers: dict = NOBODY, method: str = "GET"):
    try:
        with urllib.request.urlopen(urllib.request.Request(B + path, headers=headers, method=method)) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


exif = Image.Exif()
exif[0x0112] = 6
exif.get_ifd(0x8825).update({1: "N", 2: (34.0, 9.0, 36.0)})
exif.get_ifd(0x8769)[0x9286] = b"ASCII\0\0\0SECRET"
buf = io.BytesIO()
Image.new("RGB", (900, 600), (90, 60, 30)).save(buf, "JPEG", exif=exif.tobytes(), comment=b"SECRET")
FILES = ("inputs.json", "photo_sources.json", "cameras.json", "poses.json", "reconstruction.tar.gz", "features.db.gz", "locate.bin")
for pid, mid in NAMES:
    (server.PROJECTS / pid / "rejected").mkdir()
    for f in ("photos/cap_1.jpg", "rejected/card_cap_2.jpg"):
        (server.PROJECTS / pid / f).write_bytes(buf.getvalue())
    for f in (*FILES, server.meshclean.FACES_FILE):
        (server.MESHES / mid / f).write_bytes(b"{}")
    (server.MESHES / mid / "cameras.json").write_text("[]")
    (server.PROJECTS / pid / "photos" / "notes.txt").write_text("SECRET")
# an upload's photos are its account's and editors' alone, even where its mesh is anyone's (Dec 3, 2026), until shown
PHOTOS = {"nobody": set(), "other": set()}
links = {}
for who, (headers, may) in MAY.items():
    sees = PHOTOS.get(who, may)
    for (pid, mid), name in NAMES.items():
        for path in (f"/photos/{pid}/cap_1.jpg", f"/photos/{pid}/rejected/card_cap_2.jpg"):
            st, h, body = raw(path, headers)
            assert (st == 200) == (name in sees), (who, name, path, st)
            assert b"SECRET" not in body and (st != 200 or not Image.open(io.BytesIO(body)).getexif().get_ifd(0x8825)), (who, name)
            assert st != 200 or "no-store" in h["Cache-Control"], (who, name, h["Cache-Control"])
        st, h, body = raw(f"/photos/{pid}/cap_1.jpg?thumb", headers)
        assert (st == 200) == (name in sees) and b"SECRET" not in body, (who, name, "thumb")
        assert st != 200 or "no-store" in h["Cache-Control"], (who, name, "thumb")
        assert st != 200 or Image.open(io.BytesIO(body)).size == (213, 320), (who, name, "small, and the right way up")
        for f in FILES:
            st, h, _ = raw(f"/meshes/{mid}/{f}", headers)
            assert (st == 200) == (name in may), (who, name, f, st)
            assert st != 200 or ("no-store" in h["Cache-Control"]) == (name not in SHOWN), (who, name, f, h["Cache-Control"])
        assert raw(f"/meshes/{mid}/mesh.glb", headers)[0] == raw(f"/meshes/{mid}/{server.meshclean.FACES_FILE}", headers)[0] == 200, "the mesh itself stays open"
        for what in ("inputs", "sources", "heading", "terrain"):
            assert name in may or raw(f"/api/meshes/{mid}/{what}", headers)[0] == 404, (who, name, what)
        if name in may:
            links[name] = req(f"/api/projects/{pid}", headers)[1]["photo_link"]
            groups = req(f"/api/projects/{pid}/photo-groups", headers)[1]
            assert bool(links[name]) == (name in sees) == bool(groups["photo_link"]) == bool(groups["groups"]), (who, name)
        if name != "courtyard" and name != "sink":
            assert (raw(f"/added/{pid}", headers)[0] == 200) == (name in sees), (who, name, "added")
# shown by its card's button: by its account or an editor, not by anyone else
show = f"/api/projects/{rock[0]}/photos-public"
for uid in (sam, other):
    server.ACCOUNTS.accept(uid, server.accounts_mod.TERMS_VERSION)
assert req(show, OTHER, {"public": True})[0] == 403 and req(show, NOBODY, {"public": True})[0] in (401, 403)
assert req(show, SAM, {"public": "yes"})[0] == 400 and req(f"/api/projects/{rock[0]}", NOBODY)[1]["photos_public"] is False
assert req(show, SAM, {"public": True})[1] == {"photos_public": True}
st, h, _ = raw(f"/photos/{rock[0]}/cap_1.jpg")
assert st == 200 and "no-store" not in h["Cache-Control"] and req(f"/api/projects/{rock[0]}/photo-groups", NOBODY)[1]["groups"]
assert raw(f"/photos/{desk[0]}/cap_1.jpg")[0] == 404, "only the one shown"
assert req(f"/api/projects/{rock[0]}", NOBODY)[1]["photos_public"] is True
assert req(show, EDITOR, {"public": False})[0] == 200 and raw(f"/photos/{rock[0]}/cap_1.jpg")[0] == 404
assert req(show, SAM, {"public": True})[0] == 200
# what an upload added to a climb's photos follows that upload's choice
hv = "00000000ff01"
(server.PROJECTS / hv / "photos").mkdir(parents=True)
(server.PROJECTS / hv / "photos" / "up_1.jpg").write_bytes(buf.getvalue())
(server.PROJECTS / hv / "photos" / "ddg_9.jpg").write_bytes(buf.getvalue())
(server.PROJECTS / hv / "sources.json").write_text(json.dumps({"files": [{"file": "up_1.jpg", "source": "upload", "added_by": of_climb[0]},
                                                                       {"file": "ddg_9.jpg", "source": "ddg", "license": "cc-by"}]}))
server.q("INSERT INTO projects(id,name,created,kind,status) VALUES(?,?,?,?,?)", hv, "a climb's", 99, "harvest", "done", write=True)
assert raw(f"/photos/{hv}/up_1.jpg")[0] == 404 and raw(f"/photos/{hv}/ddg_9.jpg")[0] == 200
assert [x["file"] for g in req(f"/api/projects/{hv}/photo-groups", NOBODY)[1]["groups"] for x in g["photos"]] == ["ddg_9.jpg"]
assert req(f"/api/projects/{hv}", NOBODY)[1]["photo_link"] is None
link = req(f"/api/projects/{hv}", EDITOR)[1]["photo_link"]
assert link and raw(f"/photos/{hv}/up_1.jpg?{link}")[0] == 200 and len(req(f"/api/projects/{hv}/photo-groups", EDITOR)[1]["groups"]) == 2
assert req(f"/api/projects/{of_climb[0]}/photos-public", SAM, {"public": True})[0] == 200 and raw(f"/photos/{hv}/up_1.jpg")[0] == 200
assert req(f"/api/projects/{desk[0]}/photos-public", SAM, {"public": True})[0] == 200 and raw(f"/photos/{desk[0]}/cap_1.jpg")[0] == 404, \
    "one kept from visitors whole (no area) keeps its photos back too"
pid = desk[0]
assert raw(f"/photos/{pid}/cap_1.jpg?{links['desk']}")[0] == 200 == raw(f"/photos/{pid}/rejected/card_cap_2.jpg?thumb=1&{links['desk']}")[0]
assert raw(f"/photos/{sink[0]}/cap_1.jpg?{links['desk']}")[0] == 404, "a link is for one upload"
assert raw(f"/photos/{pid}/cap_1.jpg?{server.photo_link(pid, -1)}")[0] == 404 and raw(f"/photos/{pid}/cap_1.jpg?{links['desk'][:-1]}x")[0] == 404
later = re.sub(r"e=\d+", f"e={int(time.time()) + 10**7}", links["desk"])
assert raw(f"/photos/{pid}/cap_1.jpg?{later}")[0] == 404 and raw(f"/photos/{pid}/cap_1.jpg?e=x&s=%C3%A9")[0] == 404
assert raw(f"/meshes/{desk[1]}/cameras.json?{server.photo_link(desk[1])}")[0] == 404, "photos' links open nothing else"
assert raw(f"/photos/{rock[0]}/notes.txt", OWNER)[0] == 404
st, h, body = raw(f"/photos/{rock[0]}/cap_1.jpg", method="HEAD")
assert st == 200 and body == b"" and int(h["Content-Length"]) > 100
(server.PROJECTS / rock[0] / "photos" / "bad.jpg").write_bytes(b"SECRET")
assert raw(f"/photos/{rock[0]}/bad.jpg")[0] == 415, "one that can't be read isn't sent as it is"
assert (server.PROJECTS / rock[0] / "photos" / "cap_1.jpg").read_bytes() == buf.getvalue(), "what's kept isn't changed"
page = raw(f"/added/{pid}?{server.photo_link(pid, 1)}")[2].decode()
srcs = [x.replace("&amp;", "&") for x in re.findall(r'(?:src|href)="(/photos/[^"]+)"', page)]
assert len(srcs) == 2 and all(raw(x)[0] == 200 for x in srcs), srcs
server.SITE_URL = "https://example.org"
got = server.added_links(server.q("SELECT * FROM projects WHERE id=?", pid, one=True))
assert all(raw(x.removeprefix("https://example.org"))[0] == 200 for x in got.values()) and "thumb=1&e=" in got["attach"], got
key = (tmp / "photo-links.key")
assert key.stat().st_mode & 0o777 == 0o600
server._photo_key.clear()       # as a restart
assert raw(f"/photos/{pid}/cap_1.jpg?{links['desk']}")[0] == 200
# what isn't free to copy: a small copy only, with ?thumb as with ?thumb=1
(server.PROJECTS / rock[0] / "photos" / "ddg_1.jpg").write_bytes(buf.getvalue())
server.settings().update({"site.sources": "link", "site.small_thumbs": True})
assert raw(f"/photos/{rock[0]}/ddg_1.jpg")[0] == 403
assert max(Image.open(io.BytesIO(raw(f"/photos/{rock[0]}/ddg_1.jpg?thumb")[2])).size) == server.SMALL_PX
st, h, body = raw(f"/photos/{rock[0]}/ddg_1.jpg", OWNER)     # the owner sees it whole, to judge the filter by
assert st == 200 and body and h["Cache-Control"] == "private, no-store", (st, h["Cache-Control"])
assert max(Image.open(io.BytesIO(raw(f"/photos/{rock[0]}/ddg_1.jpg?thumb", OWNER)[2])).size) > server.SMALL_PX
assert req(f"/api/projects/{rock[0]}", OWNER)[1]["access"]["ddg_1.jpg"]["show"] == "show"
assert req(f"/api/projects/{rock[0]}", EDITOR)[1]["access"]["ddg_1.jpg"]["show"] == "link"
assert {x["file"]: x["show"] for g in req(f"/api/projects/{rock[0]}/photo-groups", OWNER)[1]["groups"] for x in g["photos"]}["ddg_1.jpg"] == "show"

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
