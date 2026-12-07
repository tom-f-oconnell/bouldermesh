#!/usr/bin/env python3
"""Photos an account adds to a climb (the Upload tab, with a climb picked): never meshed by themselves; held until the
owner approves, unless the account's uploads are approved as they come; then linked into the climb's own harvest, with
who they're from, and the climb meshed again. Starts the server on a free port, in demo mode; offline (the climb's
"web photos" come from the server itself, as in test_api.py).

    python3 tests/test_additions.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
import accounts  # noqa: E402
from test_api import synthetic_photo_set  # noqa: E402
from test_public import AUTH, Server, req  # noqa: E402


def soon(check, what: str, timeout: float = 180):
    """What check() returns once it's truthy."""
    end = time.time() + timeout
    while time.time() < end:
        got = check()
        if got:
            return got
        time.sleep(0.5)
    raise AssertionError(f"not in {timeout:g} s: {what}")


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    srv = Server(tmp, EDIT_TOKEN="an-editing-token", READ_ONLY="auto", HTTP_ALLOW_PRIVATE="1", TERRAIN_OFFLINE="1", YOUTUBE_OFFLINE="1",
                 RELEVANCE_SKIP="boulder", HARVEST_DDG="0", CONTRIBUTION_PUMP_SECONDS="1")
    try:
        B, A = srv.url, f"http://127.0.0.1:{srv.admin_port}"
        admin = lambda name, body: req(A, "POST", f"/api/admin/actions/{name}", body)[2]       # noqa: E731
        views, _, _ = synthetic_photo_set()

        def account(name: str, role: str = "user") -> dict:
            made = req(B, "POST", "/api/account/join", {"invite": admin("user-invite", {"role": role})["invite"]["code"], "name": name})[2]
            tok = {"Authorization": f"Bearer {made['token']}"}
            assert req(B, "POST", "/api/account/terms", {"version": accounts.TERMS_VERSION}, tok)[2]["user"]["accepted"]
            return tok

        # a climb with a harvest and a mesh of its own, from photos this server hands out
        cid = req(B, "POST", "/api/climbs/manual", {"name": "Add Here", "grade": "V3"}, AUTH)[2]["id"]
        host = req(B, "POST", "/api/projects", {"name": "photo host"}, AUTH)[2]["id"]
        photos = [("photos", f"h{i}.jpg", v) for i, v in enumerate(views[:8])]
        assert req(B, "POST", f"/api/projects/{host}/photos", headers=AUTH, files=photos)[0] == 200
        con = sqlite3.connect(tmp / "data" / "bouldermesh.sqlite")
        data = json.loads(con.execute("SELECT data FROM climbs WHERE id=?", (cid,)).fetchone()[0])
        data["images"] = [{"url": f"{B}/photos/{host}/{f}", "kind": "image", "page": None, "title": f, "credit": None, "license": "test",
                           "width": None, "height": None, "source": "test"} for _, f, _ in photos]
        con.execute("UPDATE climbs SET data=? WHERE id=?", (json.dumps(data), cid))
        # in an area, and its photos shown (its card's button): its photos are anyone's
        con.execute("UPDATE projects SET area=?, photos_public=1 WHERE id=?", (json.dumps({"name": "Somewhere"}), host))
        con.commit()
        con.close()
        st, _, hv = req(B, "POST", f"/api/climbs/{cid}/harvest", {"sources": ["climb"], "reconstruct": True}, AUTH)
        assert st == 202, hv
        hp = hv["project_id"]
        soon(lambda: req(B, "GET", f"/api/projects/{hp}", headers=AUTH)[2]["status"] in ("done", "failed"), "the climb's own mesh")
        first = [m["id"] for m in req(B, "GET", "/api/meshes", headers=AUTH)[2] if m["source"] == f"project:{hp}"]
        assert len(first) == 1, first
        hdir = tmp / "data" / "projects" / hp
        ups = lambda: sorted(f.name for f in (hdir / "photos").iterdir() if f.name.startswith("up"))     # noqa: E731

        # --- an account's photos for it: held, and nothing done with them, until the owner approves
        ANA = account("Ana")
        st, _, made = req(B, "POST", "/api/projects", {"name": "Ana's side", "climb_id": cid, "into_climb": True}, ANA)
        assert st == 201 and made["into_climb"], made
        pid = made["id"]
        assert req(B, "POST", f"/api/projects/{pid}/reconstruct", headers=ANA)[0] == 409, "nothing to add yet"
        extra = [("photos", f"mine{i}.jpg", v) for i, v in enumerate(views[8:11])]
        assert req(B, "POST", f"/api/projects/{pid}/photos", headers=ANA, files=extra)[0] == 200
        st, _, sent = req(B, "POST", f"/api/projects/{pid}/reconstruct", headers=ANA)
        assert st == 202 and sent["held"] and sent["adding"] and not sent["queued"], sent
        assert req(B, "POST", f"/api/projects/{pid}/reconstruct", headers=ANA)[0] == 409, "sent already"
        mine = lambda tok=ANA: req(B, "GET", "/api/projects?mine=1", headers=tok)[2]       # noqa: E731
        row = mine()
        assert [r["id"] for r in row] == [pid] and row[0]["status"] == "held" and "waiting to be approved" in row[0]["adding"]["state"], row
        assert len(req(B, "GET", "/api/projects", headers=AUTH)[2]) > 1, "the owner's list has everyone's"
        time.sleep(4)       # several turns of the pump, which meshes other held things when idle: not this
        row = mine()[0]
        assert row["status"] == "held" and not row["mesh_id"] and ups() == [], (row, ups())

        # --- approved: its photos join the climb's own, credited, and the climb is meshed again; never a mesh of its own
        assert req(B, "POST", f"/api/submissions/{pid}/approve", {}, AUTH)[0] == 200
        done = soon(lambda: (lambda r: r if r["adding"]["mesh"] else None)(mine()[0]), "the climb meshed again with them")
        assert done["status"] == "added" and not done["mesh_id"] and not done["adding"]["going"], done
        assert done["adding"]["mesh"] not in first and done["adding"]["of"] == 3 and "Add Here's mesh" in done["adding"]["state"], done
        assert ups() == [f"up{pid[:8]}_mine{i}.jpg" for i in range(3)], ups()
        entries = [f for f in json.loads((hdir / "sources.json").read_text())["files"] if f.get("added_by") == pid]
        assert len(entries) == 3 and {(f["source"], f["license"], f["credit"]) for f in entries} == {("upload", accounts.LICENCE, "Ana")}, entries
        new = [m for m in req(B, "GET", "/api/meshes", headers=AUTH)[2] if m["id"] == done["adding"]["mesh"]][0]
        assert new["source"] == f"project:{hp}" and cid in [c["id"] for c in new["climbs"]], new
        assert not [m for m in req(B, "GET", "/api/meshes", headers=AUTH)[2] if m["source"] == f"project:{pid}"], "no mesh of its own"
        log = req(B, "GET", f"/api/projects/{pid}", headers=ANA)[2]["log"]
        assert "added to Add Here's own" in log and "meshed again" in log, log
        print("an account's photos for a climb: held, approved, added, meshed with the climb's OK")

        # --- more photos, sent again: only the new ones join
        assert req(B, "POST", f"/api/projects/{pid}/photos", headers=ANA, files=[("photos", "later.jpg", views[11])])[0] == 200
        st, _, again = req(B, "POST", f"/api/projects/{pid}/reconstruct", headers=ANA)
        assert st == 202 and again["queued"], again      # approved already
        soon(lambda: len(ups()) == 4 and mine()[0]["adding"]["mesh"] not in (None, done["adding"]["mesh"]), "meshed again with the later one")
        print("sent again with more OK")

        # --- sent again with nothing new: the mesh with them all is found again, and the climb isn't meshed again
        latest = mine()[0]["adding"]["mesh"]
        made = lambda: sqlite3.connect(tmp / "data" / "bouldermesh.sqlite").execute(     # noqa: E731
            "SELECT COUNT(*) FROM meshes WHERE source=?", (f"project:{hp}",)).fetchone()[0]
        before = made()
        st, _, again = req(B, "POST", f"/api/projects/{pid}/reconstruct", headers=ANA)
        assert st == 202 and again["queued"], again
        row = soon(lambda: (lambda r: r if r["adding"]["mesh"] else None)(mine()[0]), "the mesh with them all found again", 30)
        assert row["adding"]["mesh"] == latest and row["status"] == "added", row
        time.sleep(3)
        assert made() == before and "meshed again from" not in req(B, "GET", f"/api/projects/{pid}", headers=ANA)[2]["log"].split("no new photos")[1], "not meshed again"
        # as left by a send of nothing new before that was so (the Falcon V5, Dec 5): added after the mesh with them all
        con = sqlite3.connect(tmp / "data" / "bouldermesh.sqlite")
        was = con.execute("SELECT adding FROM projects WHERE id=?", (pid,)).fetchone()[0]
        state = json.loads(was)
        for k in ("done", "mesh", "placed"):
            state.pop(k)
        state.update(merged=time.time(), queued_at=time.time())
        con.execute("UPDATE projects SET adding=? WHERE id=?", (json.dumps(state), pid))
        con.commit()
        con.close()
        assert soon(lambda: mine()[0]["adding"]["mesh"], "the mesh with them all, made before they were last added", 30) == latest
        con = sqlite3.connect(tmp / "data" / "bouldermesh.sqlite")     # as it was, for taking them out below
        con.execute("UPDATE projects SET adding=? WHERE id=?", (was, pid))
        con.commit()
        con.close()
        print("sent again with nothing new OK")

        # --- an account whose uploads are approved as they come: added without the owner
        BO = account("Bo", "uploader")
        bp = req(B, "POST", "/api/projects", {"name": "Bo's", "climb_id": cid, "into_climb": True}, BO)[2]["id"]
        assert req(B, "POST", f"/api/projects/{bp}/photos", headers=BO, files=[("photos", "bo.jpg", views[12])])[0] == 200
        # a frame of a video it uploaded (as frames_from_video() records them): still of that video, when in it, in the climb's
        assert req(B, "POST", f"/api/projects/{bp}/photos", headers=BO, files=[("photos", "vid_ab12cd34_000.jpg", views[13])])[0] == 200
        frame = {"file": "vid_ab12cd34_000.jpg", "source": "upload", "url": f"upload:{bp}/lead.mov", "t": 4.5, "title": "lead.mov"}
        (tmp / "data" / "projects" / bp / "sources.json").write_text(json.dumps({"files": [frame]}))
        st, _, sent = req(B, "POST", f"/api/projects/{bp}/reconstruct", headers=BO)
        assert st == 202 and sent["queued"] and not sent.get("held"), sent
        soon(lambda: mine(BO)[0]["adding"]["mesh"], "an uploader's photos in the climb's mesh, with nobody's approval")
        assert f"up{bp[:8]}_bo.jpg" in ups()
        joined = {f["file"]: f for f in json.loads((hdir / "sources.json").read_text())["files"] if f.get("added_by") == bp}
        assert {k: joined[f"vid_up{bp[:8]}_ab12cd34_000.jpg"].get(k) for k in ("url", "t", "title", "credit")} == {
            "url": frame["url"], "t": 4.5, "title": "lead.mov", "credit": "Bo"}, joined
        assert "url" not in joined[f"up{bp[:8]}_bo.jpg"], "a photo has no video"
        assert [r["id"] for r in mine(BO)] == [bp] and [r["id"] for r in mine()] == [pid], "each account's own"
        print("an uploader's, without approval OK")

        # --- whose the mesh's uploaded photos are: named to editors; to others, anonymous until an account says otherwise
        def ups_by(headers):
            mid = mine(BO)[0]["adding"]["mesh"]
            for m in req(B, "GET", "/api/meshes", headers=headers)[2]:
                for x in (m.get("sources") or {}).get("sources") or [] if m["id"] == mid else []:
                    if x["source"] == "upload":
                        return x.get("by")
            return None

        by = soon(lambda: ups_by(AUTH), "the mesh listed with its uploads", 60)
        assert by and {b["name"] for b in by} <= {"Ana", "Bo"} and all(b.get("anon") for b in by), by
        assert all("uids" not in x for m in req(B, "GET", "/api/meshes", headers=AUTH)[2] for x in (m.get("sources") or {}).get("sources") or [])
        assert [b["name"] for b in ups_by(BO)] == [None], "anonymous, as one, to an account that isn't an editor"
        assert req(B, "POST", "/api/account/settings", {"uploads_anon": False}, BO)[0] == 200
        named = lambda: [b for b in ups_by(BO) or [] if b["name"] == "Bo" and not b.get("anon")]      # noqa: E731
        assert soon(named, "Bo's photos under his name, to others", 60)
        print("uploaders named as each wants OK")

        # --- taken out again, in one go. Bo's, the last in: the mesh before it is current again at once, with nothing made
        current = lambda: [m["id"] for m in req(B, "GET", "/api/meshes?current=1", headers=AUTH)[2] if m["source"] == f"project:{hp}" and not m["replaced_by"]]  # noqa: E731
        with_bo, with_later = mine(BO)[0]["adding"]["mesh"], mine()[0]["adding"]["mesh"]
        assert current() == [with_bo] and mine(BO)[0]["adding"]["in"]
        # beta Bo marks on the version with his photos, kept to himself: on the version before too, once that's current again
        st, _, own = req(B, "POST", f"/api/meshes/{with_bo}/beta/sets", {"name": "Bo's way", "shared": False}, BO)
        assert st in (200, 201), own
        sid = (own.get("set") or own)["id"]
        assert req(B, "PATCH", f"/api/meshes/{with_bo}/beta/sets/{sid}", {"holds": [{"p": [0.1, 0.2, 0.3], "role": "hand"}]}, BO)[0] == 200
        assert req(B, "POST", f"/api/projects/{bp}/take-out", headers=BO)[0] in (401, 403), "the owner's alone"
        # the version before has a set of its own already, so this one is added to its (not just carried, as to a version with none)
        assert req(B, "POST", f"/api/meshes/{with_later}/beta/sets", {"name": "There before"}, AUTH)[0] in (200, 201)
        # (a demo mesh keeps no cameras: the same five given to both versions here, so they line up as they are)
        cams = [{"name": f"h{i}.jpg", "q": [1.0, 0.0, 0.0, 0.0], "t": [float(i), float(i * i % 3), 2.0 + i % 2]} for i in range(5)]
        for mid in (with_bo, with_later):
            (tmp / "data" / "meshes" / mid / "cameras.json").write_text(json.dumps(cams))
        st, _, out = req(B, "POST", f"/api/projects/{bp}/take-out", headers=AUTH)
        assert st == 200 and (out["reverted"], out["remeshing"], out["photos"]) == ([with_later], False, 2) and len(out["beta"]) == 1, out
        has = lambda mid, tok: "Bo's way" in json.dumps(req(B, "GET", f"/api/meshes/{mid}/beta", headers=tok)[2])  # noqa: E731
        assert has(with_bo, BO), "still on the version with them, which whoever added them still opens"
        assert "brought from the version with them: 1 set of beta" in out["beta"][0], out
        assert "There before" in json.dumps(req(B, "GET", f"/api/meshes/{with_later}/beta", headers=ANA)[2]), "what it had stays"
        assert has(with_later, BO) and not has(with_later, ANA) and not has(with_bo, ANA), "his own, kept to himself, on both"
        kept = [x for x in json.loads((tmp / "data" / "meshes" / with_later / "betasets.json").read_text())["sets"] if x["name"] == "Bo's way"][0]
        assert kept["from"] == {"mesh": with_bo, "set": sid} and [round(x, 3) for x in kept["holds"][0]["p"]] == [0.1, 0.2, 0.3], kept
        assert with_bo in [m["id"] for m in req(B, "GET", "/api/meshes", headers=BO)[2]], "listed for them, as an older version"
        assert current() == [with_later] and f"up{bp[:8]}_bo.jpg" not in ups() and len(ups()) == 4, (current(), ups())
        files = [f["file"] for f in json.loads((hdir / "sources.json").read_text())["files"]]
        assert not any(bp[:8] in f for f in files) and sum(pid[:8] in f for f in files) == 4, files
        row = mine(BO)[0]
        assert row["status"] == "new" and "as it was before them" in row["adding"]["state"] and not row["adding"]["in"], row
        assert (row["adding"]["mesh"], row["adding"]["was"]) == (with_later, with_bo), row
        assert req(B, "POST", f"/api/projects/{bp}/take-out", headers=AUTH)[0] == 409, "once"
        # Ana's, which two meshes were made from: no one version to go back to, so the climb is meshed again without them
        st, _, out = req(B, "POST", f"/api/projects/{pid}/take-out", headers=AUTH)
        assert st == 200 and out["reverted"] == [] and out["remeshing"] and out["photos"] == 4, out
        assert ups() == []
        soon(lambda: current() and current()[0] not in (with_bo, with_later, done["adding"]["mesh"], *first), "meshed again without them")
        print("taken out: back to the version before, or meshed again without OK")

        # --- declined: nothing joins
        dp = req(B, "POST", "/api/projects", {"name": "Not these", "climb_id": cid, "into_climb": True}, ANA)[2]["id"]
        assert req(B, "POST", f"/api/projects/{dp}/photos", headers=ANA, files=[("photos", "no.jpg", views[13])])[0] == 200
        assert req(B, "POST", f"/api/projects/{dp}/reconstruct", headers=ANA)[2]["held"]
        assert req(B, "POST", f"/api/submissions/{dp}/decline", {}, AUTH)[0] == 200
        time.sleep(3)
        row = [r for r in mine() if r["id"] == dp][0]
        assert row["adding"]["state"] == "declined" and not any(dp[:8] in n for n in ups()), (row, ups())
        print("declined OK")

        # --- a project with a climb but not for it (as before): meshed by itself when asked
        op = req(B, "POST", "/api/projects", {"name": "By itself", "climb_id": cid}, AUTH)[2]
        assert not op["into_climb"]
        assert "adding" not in [r for r in req(B, "GET", "/api/projects", headers=AUTH)[2] if r["id"] == op["id"]][0]
    finally:
        srv.stop()
print("ALL ADDITIONS TESTS PASSED")
