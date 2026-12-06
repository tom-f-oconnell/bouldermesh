#!/usr/bin/env python3
"""Profiles and sharing: an account's height, wingspan and icon; finding others by name; sharing everything with some of
them, or one upload with others; and the accounts said to climb in an upload's videos (who they are, how big, and
whether they may see it)."""
from __future__ import annotations

import base64
import io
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
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-sharing-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

from PIL import Image  # noqa: E402

import beta as beta_mod  # noqa: E402
import server  # noqa: E402

server.init_db()
with server._db_lock, server.db() as con:
    server.links_mod.init(con)
server.EDIT_TOKEN = "s3cret"
queued = []
server.queue_scale = lambda mid: queued.append(mid) or True


def account(name: str, role: str = "user") -> tuple[str, dict]:
    got = server.ACCOUNTS.join(server.ACCOUNTS.invite(role)["code"], name)
    server.ACCOUNTS.accept(got["user"]["id"], server.accounts_mod.TERMS_VERSION)
    return got["user"]["id"], {"Authorization": f"Bearer {got['token']}"}


sam, SAM = account("Sam")
rye, RYE = account("Rye")
alex, ALEX = account("Alex Honnold-ish")
_, EDITOR = account("Ed", "editor")
NOBODY: dict = {}

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def req(path: str, headers: dict, body: dict | None = None):
    r = urllib.request.Request(B + path, headers={**headers, **({"Content-Type": "application/json"} if body is not None else {})},
                               data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r) as resp:
            got = resp.read()
            return resp.status, json.loads(got) if "json" in resp.headers["Content-Type"] else got
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


# ---- the page's settings, kept for a sign-in: the newest from any device, a new sign-in's defaults --------------------------
assert req("/api/account/prefs", SAM)[1] == {"prefs": None, "updated": None}
st, got = req("/api/account/prefs", SAM, {"prefs": {"bm_units": "metric", "bm_tips_v1": '{"random":1}', "bm_token": "no", "x": "no",
                                                   "bm_detail": 3}})
assert st == 200 and got["prefs"] == {"bm_units": "metric", "bm_tips_v1": '{"random":1}'}, got
assert req("/api/account/prefs", SAM)[1]["prefs"] == {"bm_units": "metric", "bm_tips_v1": '{"random":1}'}
assert req("/api/account/prefs", RYE)[1]["prefs"] is None, "each its own"
assert req("/api/account/prefs", NOBODY)[0] == 401 and req("/api/account/prefs", NOBODY, {"prefs": {}})[0] == 401
assert req("/api/account/prefs", SAM, {"prefs": "x"})[0] == 400 and req("/api/account/prefs", SAM, {"prefs": {"bm_a": "x" * 1999} | {f"bm_{i}": "y" * 1999 for i in range(9)}})[0] == 400
OWNER_T = {"Authorization": "Bearer s3cret"}
assert req("/api/account/prefs", OWNER_T, {"prefs": {"bm_theme": "dark"}})[0] == 200
assert req("/api/account/prefs", OWNER_T)[1]["prefs"] == {"bm_theme": "dark"} and server.ACCOUNTS.prefs("owner")["prefs"] == {"bm_theme": "dark"}

# ---- a profile: height and wingspan, anyone's to see ---------------------------------------------------------------------
assert req("/api/account/profile", SAM, {"height_cm": 99})[0] == 400 and req("/api/account/profile", SAM, {"wingspan_cm": "x"})[0] == 400
st, got = req("/api/account/profile", SAM, {"height_cm": 172, "wingspan_cm": 178.25})
assert st == 200 and got["user"]["height_cm"] == 172 and got["user"]["wingspan_cm"] == 178.2, got
assert req(f"/api/users/{sam}", NOBODY)[1]["user"] == {"id": sam, "name": "Sam", "height_cm": 172, "wingspan_cm": 178.2, "icon": None}
assert req("/api/users/ffffffffffff", NOBODY)[0] == 404

# ---- found by name: accounts only, two characters at least, those starting with it first -------------------------------
assert req("/api/users?q=sa", NOBODY)[0] == 401
assert req("/api/users?q=s", RYE)[1]["users"] == []
assert [u["name"] for u in req("/api/users?q=al", RYE)[1]["users"]] == ["Alex Honnold-ish"]
assert [u["name"] for u in req("/api/users?q=e", SAM)[1]["users"]] == [], "one character finds no one"
assert {u["name"] for u in req("/api/users?q=ye", SAM)[1]["users"]} == {"Rye"} and req("/api/users?q=sam", SAM)[1]["users"] == [], "not itself"
assert req("/api/users?q=%25", SAM)[1]["users"] == [] and req("/api/users?q=__", SAM)[1]["users"] == [], "no wildcards"

# ---- an icon: square, small, nothing of the file kept but the picture ----------------------------------------------------
exif = Image.Exif()
exif[0x0112] = 6
exif.get_ifd(0x8825).update({1: "N", 2: (34.0, 9.0, 36.0)})
buf = io.BytesIO()
Image.new("RGB", (600, 300), (200, 30, 30)).save(buf, "JPEG", exif=exif.tobytes())
url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
assert req("/api/account/icon", SAM, {"data": "data:image/png;base64,AAAA"})[0] == 400
assert req("/api/account/icon", SAM, {"data": "http://example.org/x.jpg"})[0] == 400
st, got = req("/api/account/icon", SAM, {"data": url})
assert st == 200 and got["user"]["icon"], got
st, pic = req(f"/api/users/{sam}/icon?v={got['user']['icon']}", NOBODY)
img = Image.open(io.BytesIO(pic))
assert st == 200 and img.size == (256, 256) and not img.getexif().get_ifd(0x8825) and 0x0112 not in img.getexif()
assert req(f"/api/users/{rye}/icon", NOBODY)[0] == 404
assert req("/api/account/icon", SAM, {"data": None})[1]["user"]["icon"] is None and req(f"/api/users/{sam}/icon", NOBODY)[0] == 404
req("/api/account/icon", SAM, {"data": url})

# ---- uploads: one kept from visitors (no area), one anyone's ---------------------------------------------------------------
AT = (34.34, -118.01)


def upload(n: int, uid: str, area=None) -> tuple[str, str]:
    pid, mid = f"{n:012x}", f"{0xa000 + n:012x}"
    for d in ("photos", "clips"):
        (server.PROJECTS / pid / d).mkdir(parents=True)
    (server.PROJECTS / pid / "photos" / "cap_1.jpg").write_bytes(buf.getvalue())
    (server.PROJECTS / pid / "clips" / "go.mp4").write_bytes(b"video")
    server.q("INSERT INTO projects(id,name,created,kind,status,mesh_id,user_id,approved,area) VALUES(?,?,?,?,?,?,?,?,?)", pid, f"upload {n}", n,
             "user", "done", mid, uid, 1, area and json.dumps({"name": area, "auto": True}), write=True)
    (server.MESHES / mid).mkdir(parents=True)
    (server.MESHES / mid / "mesh.glb").write_bytes(b"x")
    (server.MESHES / mid / "cameras.json").write_text("[]")
    (server.MESHES / mid / "photo_sources.json").write_text("{}")
    server.q("INSERT INTO meshes(id,name,filename,source,created,lat,lng) VALUES(?,?,?,?,?,?,?)", mid, f"upload {n}", "mesh.glb", f"project:{pid}", n,
             *AT, write=True)
    return pid, mid


desk, desk2, rock = upload(1, sam), upload(2, sam), upload(3, sam, area="Horse Flats")


def sees(headers: dict) -> set[str]:
    """Which of Sam's uploads someone sees: its mesh in the list, its project, its photos."""
    with server._mesh_list_lock:
        server._mesh_lists_kept.clear()
    ids = {m["id"] for m in req("/api/meshes", headers)[1]}
    out = set()
    for name, (pid, mid) in {"desk": desk, "desk2": desk2}.items():
        a = mid in ids
        b = req(f"/api/projects/{pid}", headers)[0] == 200
        assert a == b, (name, a, b)
        out |= {name} if a else set()
    photo = req(f"/api/projects/{rock[0]}", headers)[1]["photo_link"]
    pic = urllib.request.Request(f"{B}/photos/{rock[0]}/cap_1.jpg" + (f"?{photo}" if photo else ""), headers=headers)
    try:
        urllib.request.urlopen(pic).read()
        out.add("rock photos")
    except urllib.error.HTTPError:
        pass
    return out


ALL = {"desk", "desk2", "rock photos"}
assert sees(SAM) == ALL and sees(EDITOR) == ALL and sees(RYE) == set() and sees(NOBODY) == set()

# ---- sharing everything: whom with, and stopping -----------------------------------------------------------------------
assert req("/api/account/shares", SAM, {"user": rye, "share": "yes"})[0] == 400
assert req("/api/account/shares", SAM, {"user": "ffffffffffff", "share": True})[0] == 400
assert req("/api/account/shares", SAM, {"user": sam, "share": True})[0] == 400
st, got = req("/api/account/shares", SAM, {"user": rye, "share": True})
assert st == 200 and [u["name"] for u in got["shares"]] == ["Rye"] and got["shared_with_me"] == []
assert [u["name"] for u in req("/api/account/sharing", RYE)[1]["shared_with_me"]] == ["Sam"]
assert sees(RYE) == ALL and sees(ALEX) == set(), "shared with Rye alone"
assert req(f"/api/projects/{desk[0]}", SAM)[1]["shares"] == [rye] and "shares" not in req(f"/api/projects/{desk[0]}", RYE)[1], \
    "the page asks no one it already shows the upload to"
with server._mesh_list_lock:
    server._mesh_lists_kept.clear()
tagged = {m["id"]: m for m in req("/api/meshes", RYE)[1]}
assert tagged[desk[1]].get("shared_by") == "Sam" and "shared_by" not in tagged[rock[1]]
assert req(f"/api/projects/{desk[0]}/photos-public", RYE, {"public": True})[0] == 403, "seeing isn't changing"
assert req(f"/api/projects/{desk[0]}/grants", RYE, {"user": alex, "grant": True})[0] == 403
req("/api/account/shares", SAM, {"user": rye, "share": False})
assert sees(RYE) == set(), "stopped"

# ---- one upload shown: its account (or an editor) says to whom ---------------------------------------------------------
assert req(f"/api/projects/{desk[0]}/grants", SAM, {"user": sam, "grant": True})[0] == 400
st, got = req(f"/api/projects/{desk[0]}/grants", SAM, {"user": alex, "grant": True})
assert st == 200 and [u["name"] for u in got["grants"]] == ["Alex Honnold-ish"]
assert sees(ALEX) == {"desk"}, "that one alone"
assert [s["project"] for s in req("/api/account/sharing", ALEX)[1]["shown"]] == [desk[0]]
assert [u["id"] for u in req(f"/api/projects/{desk[0]}", SAM)[1]["grants"]] == [alex] and "grants" not in req(f"/api/projects/{desk[0]}", ALEX)[1]
assert req(f"/api/projects/{desk[0]}/grants", EDITOR, {"user": alex, "grant": False})[0] == 200 and sees(ALEX) == set()


def shows(headers: dict) -> dict:
    """Of the meshes someone sees, the accounts' uploads each has anything of (a mesh card's people button: an editor's
    changes all their Shown to, an account's its own of them, as the page knows from its list of them)."""
    with server._mesh_list_lock:
        server._mesh_lists_kept.clear()
    return {m["id"]: m["uploads"] for m in req("/api/meshes", headers)[1] if m.get("uploads")}


req(f"/api/projects/{desk[0]}/grants", SAM, {"user": alex, "grant": True})
assert shows(EDITOR) == {desk[1]: [desk[0]], desk2[1]: [desk2[0]], rock[1]: [rock[0]]}
assert shows(ALEX) == {desk[1]: [desk[0]], rock[1]: [rock[0]]}, "those it sees"
req(f"/api/projects/{desk[0]}/grants", SAM, {"user": alex, "grant": False})
# a web-made climb's mesh with an upload's photos and another's beta videos added: both, and none of the web's
assert server.mesh_uploads([{"source": "upload", "added_by": "p1"}, {"source": "upload", "pooled_from": "p2"}, {"source": "web"}],
                           {"videos": [{"url": "upload:p3/IMG_1.mov"}, {"url": "upload:p3/IMG_2.mov"}, {"url": "https://youtu.be/x"}]},
                           "project:harvest1") == ["p1", "p2", "p3"]
assert server.mesh_uploads([{"source": "upload"}], None, "project:own") == ["own"]
assert req(f"/api/projects/{desk[0]}", EDITOR)[1]["account"]["id"] == sam and "account" not in req(f"/api/projects/{desk[0]}", ALEX)[1]

# ---- who climbs in a video: its name on the beta, their size for the mesh's, and whether they may see it -----------------
clips = f"/api/projects/{desk[0]}/clips"
assert req(clips, SAM, {"name": "go.mp4", "climber": "ffffffffffff"})[0] == 400
assert req(clips, SAM, {"name": "nope.mp4", "climber": rye})[0] == 404
assert req(clips, RYE, {"name": "go.mp4", "climber": rye})[0] == 403
server.ACCOUNTS.change(rye, {"height_cm": 165, "wingspan_cm": 170})
st, got = req(clips, SAM, {"name": "go.mp4", "climber": rye, "view": False})
assert st == 200 and got["clips"][0]["climber"]["name"] == "Rye" and got["grants"] == [] and queued == [desk[1]], (got, queued)
assert sees(RYE) == set(), "said to climb in it, not let see it"
st, got = req(clips, SAM, {"name": "go.mp4", "climber": rye, "view": True})
assert [u["id"] for u in got["grants"]] == [rye] and sees(RYE) == {"desk"} and queued == [desk[1]], "the same climber: not sized again"
assert req(f"/api/projects/{desk[0]}", RYE)[1]["clips"][0]["climber"]["height_cm"] == 165
upurl = server.youtube_mod.upload_url(desk[0], "go.mp4")
(server.MESHES / desk[1] / "provenance.json").write_text("{}")
server.mesh_record = lambda d: {"photos": [{"source": "upload", "url": upurl}]}
assert server.mesh_videos(desk[1])[upurl] == {"url": upurl, "height_cm": 165, "wingspan_cm": 170, "ape_index_cm": None}
assert server.scale_mod.stature(server.mesh_videos(desk[1])[upurl])[:2] == (165, 170)


def video(me):
    found = {"videos": [{"url": upurl, "tag": "t1", "uploader": None, "name": "go.mp4"}]}
    return (server.uploaded_beta(found, desk[1], me, False)["videos"] or [None])[0]


v = video(None)
assert v["climber"] == v["name"] == "Rye" and v["climber_profile"]["height_cm"] == 165 and v["play"] is None, v
assert video(server.ACCOUNTS.get(rye))["play"], "shown it: plays it"
server.ACCOUNTS.change(sam, {"beta_vis": "private"})
assert video(None) is None and video(server.ACCOUNTS.get(alex)) is None and video(server.ACCOUNTS.get(rye))["play"], "its beta: those it's shown to"
server.ACCOUNTS.change(sam, {"beta_vis": "named"})
server.ACCOUNTS.change(rye, {"beta_vis": "anon"})
assert video(None)["climber"] == "anonymous" and video(None)["climber_profile"] is None and video(server.ACCOUNTS.get(rye))["climber"] == "Rye"
server.ACCOUNTS.change(rye, {"beta_vis": "named"})
# a changed height sizes the meshes it climbs in again
assert req("/api/account/profile", RYE, {"height_cm": 165})[0] == 200 and queued == [desk[1]], "unchanged: not again"
assert req("/api/account/profile", RYE, {"height_cm": 167})[0] == 200 and queued == [desk[1]] * 2
# the climber takes their name off it
assert [t["project"] for t in req("/api/account/sharing", RYE)[1]["tagged"]] == [desk[0]]
assert req("/api/account/untag", ALEX, {"project": desk[0], "name": "go.mp4"})[0] == 404
st, got = req("/api/account/untag", RYE, {"project": desk[0], "name": "go.mp4"})
assert st == 200 and got["tagged"] == [] and req(f"/api/projects/{desk[0]}", SAM)[1]["clips"][0]["climber"] is None and len(queued) == 3

# ---- beta set to show to its owner alone: also to those it shares everything with ---------------------------------------
sets = [{"id": "s1", "name": "mine", "owner": sam, "shared": False, "holds": [], "created": 1},
        {"id": "s2", "name": "all", "owner": rye, "shared": True, "holds": [], "created": 2}]
beta_mod.save_sets(server.MESHES / rock[1], sets)


def set_ids(headers):
    return [x["id"] for x in req(f"/api/meshes/{rock[1]}/beta", headers)[1]["sets"]]


assert set_ids(SAM) == ["s1", "s2"] and set_ids(RYE) == ["s2"] and set_ids(NOBODY) == ["s2"]
req(f"/api/projects/{rock[0]}/grants", SAM, {"user": rye, "grant": True})
assert set_ids(RYE) == ["s2"], "showing one upload isn't sharing its beta"
req("/api/account/shares", SAM, {"user": rye, "share": True})
assert set_ids(RYE) == ["s1", "s2"] and set_ids(ALEX) == ["s2"]

# ---- gone: an account deleted, an upload deleted ----------------------------------------------------------------------------
server.ACCOUNTS.forget_project(rock[0])
assert server.ACCOUNTS.grants_of(rock[0]) == []
server.ACCOUNTS.delete(rye)
assert server.ACCOUNTS.shares_of(sam) == [] and server.ACCOUNTS.sees(rye) == (frozenset(), frozenset())
httpd.shutdown()
print("ok: profiles, sharing, and climbers of uploaded videos")
