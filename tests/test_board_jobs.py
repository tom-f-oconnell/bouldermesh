#!/usr/bin/env python3
"""Boards as the site keeps them (backend/boards.py): the boards listed, a Tension Board 2 layout from a hold table, a
job's searches asked once and what they found ranked, and what the server tells a visitor and the owner (/api/boards…).
Offline: the hold tables are made up, and no search or photo is fetched.

    python3 tests/test_board_jobs.py
"""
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
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-boards-"))
os.environ["DATA_DIR"] = str(tmp)
os.environ.update(YOUTUBE_OFFLINE="1", HARVEST_DDG="0")
for name in ("EDIT_TOKEN", "READ_ONLY"):
    os.environ.pop(name, None)

import boards  # noqa: E402

# ---- the boards, and a layout from a table
vs = boards.variants()
assert vs["tb2-mirror-12x12"]["label"] == "Tension Board 2: Mirror, 12 x 12" and vs["tb2-spray-10x8"]["wide_ft"] == 8 and "moonboard-masters-2019" in vs
assert len([v for v in vs if v.startswith("tb2-")]) == 10 and "kilter-homewall-7x10-auxiliary" in vs and "kilter-homewall-8x12-auxiliary" not in vs
assert len(set(vs)) == sum(len(f["variants"]) for f in boards.FAMILIES)
assert boards.shape_of("35R") == ("35", True) and boards.shape_of("kfcl") == ("KFC", False) and boards.shape_of("SHL") == ("SHL", False) and boards.shape_of("FT") == ("FT", False)
ROWS = [{"Hold Identification": "35L", "Hold Coordinate Location (Column)": -1.0, "Hold Coordinate Location (Row)": 2.0, "Hold Directionality": "NE", "Crop Size": "10x8", "Material": "Wood"},
        {"Hold Identification": "35r", "Hold Coordinate Location (Column)": 1.0, "Hold Coordinate Location (Row)": 2.0, "Hold Directionality": "NW", "Crop Size": "10x8", "Material": "Wood"},
        {"Hold Identification": "61S", "Hold Coordinate Location (Column)": 6.5, "Hold Coordinate Location (Row)": 1.5, "Hold Directionality": "S", "Crop Size": "10x12 Expansion", "Material": "Plastic"},
        {"Hold Identification": "FT", "Hold Coordinate Location (Column)": 9.0, "Hold Coordinate Location (Row)": 1.0, "Hold Directionality": "N", "Crop Size": "12x16 Expansion", "Material": "Plastic"}]
page = "<script>\nconst tableData = " + json.dumps(ROWS) + "\nconst columns = [1];</script>"
assert boards.table_rows(page) == ROWS
small, wide = boards.tension_layout(ROWS, "10x8"), boards.tension_layout(ROWS, "12x12")
assert [h["id"] for h in small] == ["35L", "35R"] and [h["id"] for h in wide] == ["61S", "35L", "35R"] and len(boards.tension_layout(ROWS, "12x16")) == 4
assert small[0] == {"id": "35L", "shape": "35", "mirrored": False, "col": -1.0, "row": 2.0, "x": -200.0, "y": 300.0, "turn": 45.0, "wood": True, "crop": "10x8"}
assert small[1]["mirrored"] and small[1]["turn"] == 315.0
lays = boards.tension_layouts({"mirror": ROWS, "spray": ROWS[:1]})
assert set(lays) == {f"tb2-{n}-{s}" for n in ("mirror", "spray") for s in boards.TB2_CROPS} and len(lays["tb2-spray-12x16"]) == 1

# ---- a job: what it searches for, asked once, and what's found ranked
tb2 = boards.family("tb2")
qs = boards.queries(tb2, vs["tb2-mirror-12x12"], "")
assert "tension board 2 installation" in qs and "tension board 2 mirror 12 x 12" in qs and "board lords tension board" in qs and len(qs) <= boards.SEARCHES_MOST
assert boards.queries(None, None, "Decoy Board")[0] == "decoy board installation"
FOUND = [{"id": "a" * 11, "title": "Tension Board 2 Installation: Tips and Tricks", "duration": 723.0, "channel": "Tension Climbing"},
         {"id": "b" * 11, "title": "Crazy TB2 Session!", "duration": 583.0}, {"id": "c" * 11, "title": "Kilter + Urban Plastix!", "duration": 173.0},
         {"id": "d" * 11, "title": "Tension Board 2 #shorts", "duration": 30.0}, {"id": "e" * 11, "title": "Every V13 on the Tension Board 1", "duration": 587.0},
         {"id": "a" * 11, "title": "again", "duration": 1.0}]
ranked = boards.rank(FOUND, tb2, "")
assert [r["id"][0] for r in ranked] == ["a", "b", "d", "c", "e"], [(r["id"][0], r["score"]) for r in ranked]
assert ranked[0]["score"] == 8 and "names the board" in ranked[0]["why"] and "holds close" in ranked[0]["why"] and "another board" in ranked[-1]["why"]

store = boards.Store(tmp / "alone")
for bad in ((None, "", ["youtube"]), ("nope", "x", ["youtube"]), ("tb2", None, []), ("tb2", None, ["instagram"])):
    try:
        store.start(*bad)
    except ValueError:
        continue
    raise AssertionError(bad)
job = store.start("tb2-mirror-12x12", None, ["youtube", "web", "other"], now=100.0)
assert job["label"] == "Tension Board 2: Mirror, 12 x 12" and job["family"] == "tb2" and job["sources"] == ["youtube", "web"] and job["status"] == "finding"
asked, have = [], {}
step = lambda j, now: store.step(j, have.get, lambda q, jid: asked.append((q, jid)) or True, lambda qs: [{"url": "http://x/1.jpg", "page": "http://x"}],  # noqa: E731
                                 lambda: {"mirror": ROWS, "spray": ROWS}, now=now)
job = step(job, 200.0)
assert job["status"] == "finding" and len(asked) == len(job["queries"]) and "still to come" in job["note"] and store.known("tb2-mirror-12x12") == {"holds": 3, "shapes": 2}
job = step(job, 300.0)
assert len(asked) == len(job["queries"]), "asked once"
for q in job["queries"][:-1]:
    have[q] = FOUND
job = step(job, 400.0)
assert job["status"] == "finding" and "1 of" in job["note"]
job = step(job, 200.0 + 7 * 3600)            # the last search never came: given up after six hours
assert job["status"] == "found" and job["videos"] == 5 and job["likely"] == 2 and job["photos"] == 1 and store.found(job["id"])["videos"][0]["id"] == "a" * 11
typed = store.start(None, "  Decoy   Board ", ["youtube"], now=500.0)
assert typed["label"] == "Decoy Board" and typed["family"] is None and typed["queries"][0] == "decoy board installation"
assert store.change(typed["id"], status="stopped")["status"] == "stopped" and store.step(store.jobs()[1], have.get, lambda q, j: True)["status"] == "stopped"
assert store.remove(typed["id"]) and not store.remove(typed["id"]) and len(store.jobs()) == 1
public = boards.catalog(store)
assert [b["id"] for b in public] == [f["id"] for f in boards.FAMILIES] and "known" not in public[0]["variants"][0] and public[0]["adjustable"] and public[2]["angles"] == [25, 40]
assert boards.catalog(store, private=True)[0]["variants"][0]["known"] == {"holds": 3, "shapes": 2}

# ---- the server: the boards for anyone, their layouts' numbers and the jobs for the owner alone
import server  # noqa: E402

server.init_db()
server.board_tables = lambda: {"mirror": ROWS, "spray": ROWS}
server.board_photos = lambda queries: [{"url": "http://x/1.jpg", "page": "http://x"}]
searches: dict = {}
server.youtube_mod.cached_search = lambda words, days=30: searches.get(words)
httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def call(path: str, method: str = "GET", body: dict | None = None, token: str | None = None):
    req = urllib.request.Request(B + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


server.EDIT_TOKEN = "s3cret"
code, got = call("/api/boards")
assert code == 200 and "jobs" not in got and len(got["boards"]) == len(boards.FAMILIES) and "known" not in got["boards"][0]["variants"][0]
assert call("/api/boards/jobs", "POST", {"board": "tb2", "sources": ["youtube"]})[0] == 401
code, got = call("/api/boards/jobs", "POST", {"board": "tb2", "sources": ["youtube", "web"]}, "s3cret")
assert code == 201 and got["jobs"][0]["label"] == "Tension Board 2" and got["jobs"][0]["status"] == "finding"
assert call("/api/boards/jobs", "POST", {"name": "x", "sources": ["youtube"]}, "s3cret")[0] == 400
jid = got["jobs"][0]["id"]
server.boards_step()
wants = server.VOLUNTEERS.q("SELECT t.kind, t.video_id, w.purpose, w.ref FROM wants w JOIN tasks t ON t.id=w.task WHERE w.purpose='board'")
assert len(wants) == len(server.BOARDS.jobs()[0]["queries"]) and {w["ref"] for w in wants} == {jid} and {w["kind"] for w in wants} == {"search"}
assert server.volunteer_rank("board", jid) == 2
for q in server.BOARDS.jobs()[0]["queries"]:
    searches[q] = {"results": FOUND}
assert server.boards_step() == 1 and server.boards_step() == 0
code, got = call("/api/boards", token="s3cret")
job = got["jobs"][0]
assert job["status"] == "found" and job["videos"] == 5 and job["photos"] == 1 and job["layout"] == {"holds": 3, "shapes": 2} and job["top"][0]["id"] == "a" * 11 and "asked" not in job
assert got["boards"][0]["variants"][0]["known"] == {"holds": 3, "shapes": 2}
assert "known" not in call("/api/boards")[1]["boards"][0]["variants"][0], "a visitor isn't told what's kept of a layout"
assert call(f"/api/boards/jobs/{jid}/stop", "POST")[0] == 401 and call(f"/api/boards/jobs/{jid}", "DELETE")[0] == 401
assert call(f"/api/boards/jobs/{jid}/stop", "POST", token="s3cret")[1]["jobs"][0]["status"] == "stopped"
assert call(f"/api/boards/jobs/{jid}", "DELETE", token="s3cret")[1]["jobs"] == [] and call(f"/api/boards/jobs/{jid}", "DELETE", token="s3cret")[0] == 404
assert (tmp / "boards" / "layouts" / "tb2-mirror-12x12.json").exists(), "the layout stays"
print("ok")
