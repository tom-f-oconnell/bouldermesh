#!/usr/bin/env python3
"""A mesh's climbs' lines as the server keeps and serves them (server.mesh_lines() and around it): which videos are of
which climb, made once asked for and again when its beta or its climbs' videos change, not while beta is being found.
Offline: a wall and tracks built here, no harvests or pose model.

    python3 tests/test_climb_lines.py
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-lines-")
os.environ["DATA_DIR"] = tmp
try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping")
    sys.exit(0)

import server  # noqa: E402
from server import beta_mod, betalines, body_mod  # noqa: E402
import codestamp  # noqa: E402


def wall(d: pathlib.Path) -> None:
    """A flat wall 4 x 4 at z = 0, as a mesh.ply."""
    n = 41
    gx, gy = np.meshgrid(np.linspace(0, 4, n), np.linspace(0, 4, n), indexing="ij")
    idx = np.arange(n * n).reshape(n, n)
    F = np.concatenate([np.stack([idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()], axis=1),
                        np.stack([idx[:-1, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()], axis=1)])
    with open(d / "mesh.ply", "w") as f:
        f.write(f"ply\nformat ascii 1.0\nelement vertex {n * n}\nproperty float x\nproperty float y\nproperty float z\n"
                f"element face {len(F)}\nproperty list uchar int vertex_indices\nend_header\n")
        f.write("\n".join(f"{x:.4f} {y:.4f} 0" for x, y in zip(gx.ravel(), gy.ravel())) + "\n")
        f.write("\n".join(f"3 {a} {b} {c}" for a, b, c in F) + "\n")


def up(x: float) -> list:
    """A centre track straight up the wall at x, in one piece."""
    return [[[0.5 * k, x, 0.5 + 0.1 * k, 0.0] for k in range(31)]]


def video(url: str, x: float, holds=()) -> dict:
    return {"url": url, "tag": url[-2:], "status": "done", "holds": list(holds), "tracks": {}, "centre": up(x), "goes": beta_mod.GOES_VERSION}


def hold(i: int, role: str, p: list, *held) -> dict:
    """A hold as beta.json has it; held: (limb, t0, t1)."""
    return {"id": i, "role": role, "p": p, "contacts": [{"limb": limb, "t0": t0, "t1": t1} for limb, t0, t1 in held]}


def hands(x: float) -> list:
    """The holds of a climber's hands going straight up the wall at x, left and right in turn: lines are laid along
    where hands went (betalines.lines_of_goes()), not where the climber's middle was cast."""
    return [hold(k, "hand", [x + (0.1 if k % 2 else -0.1), 0.7 + 0.3 * k, 0.0], ("rh" if k % 2 else "lh", 1.5 * k, 1.5 * k + 2.5)) for k in range(9)]


try:
    server.init_db()
    now = time.time()
    for cid, name, grade in (("ca", "Left One", "V3 6A"), ("cb", "Right One", "V5 6C"), ("cc", "No Videos", None), ("cz", "Elsewhere", "V1")):
        server.q("INSERT INTO climbs(id,source,source_id,name,grade,area_path) VALUES(?,?,?,?,?,'[]')", cid, "test", cid, name, grade, write=True)
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES('aa11','A Boulder','mesh.ply','project:p1',?)", now, write=True)
    for cid in ("ca", "cb", "cc"):
        server.q("INSERT INTO mesh_links(mesh_id,climb_id,note,created) VALUES('aa11',?,NULL,?)", cid, now, write=True)
    for cid, url in (("ca", "yt/a1"), ("ca", "yt/a2"), ("cb", "yt/b1"), ("cz", "yt/a1"), ("ca", "yt/not-in-its-beta")):
        server.q("INSERT INTO climb_videos(climb_id,url,found_by,created) VALUES(?,?,'search',?)", cid, url, now, write=True)
    d = server.MESHES / "aa11"
    d.mkdir(parents=True)
    wall(d)

    # ---- no beta: no lines, and nothing asked for
    none = server.mesh_lines("aa11")
    assert (none["lines"], none["climbs"], none["pending"]) == ([], 3, False), none
    assert [(x["climb"], x["name"], x["drawn"]) for x in none["of"]] == [("ca", "Left One", None), ("cc", "No Videos", None), ("cb", "Right One", None)]
    assert not server.make_lines("aa11") and server._lines_wanted.empty()

    # ---- which videos are of which climb: those in its beta, by climb_videos, for the climbs the mesh is of
    # a1's holds: one touched 2.45 from its climb's line (walking in), one 0.95 from it, the rest up it. As found
    # (beta.by_goes()), the touch is its start
    a1 = [hold(0, "start", [3.5, 0.5, 0], ("lh", 0, 1), ("rh", 0, 1)), hold(1, "hand", [1.0, 1.0, 0], ("lh", 3, 5)),
          hold(2, "hand", [1.1, 1.5, 0], ("rh", 4, 6)), hold(3, "hand", [2.0, 1.9, 0], ("lh", 5.5, 7)),
          hold(4, "finish", [1.1, 2.5, 0], ("rh", 6.5, 9)), hold(5, "finish", [0.9, 2.9, 0], ("lh", 7.5, 9)),
          hold(6, "foot", [0.9, 0.6, 0], ("lf", 3, 5.5)), hold(7, "foot", [1.1, 1.4, 0], ("rf", 5, 9)), hold(8, "foot", [1.0, 2.0, 0], ("lf", 7, 9))]
    record = {"status": "done", "videos": [video("yt/a1", 1.0, a1), video("yt/a2", 1.1, hands(1.1)), video("yt/b1", 3.0, hands(3.0)), video("yt/stray", 2.0, hands(2.0))]}
    beta_mod.save(d, record)
    assert server.lines_of("aa11", record) == {"ca": ["yt/a1", "yt/a2"], "cb": ["yt/b1"], "cc": []}
    as_found = server.beta_shown("aa11", beta_mod.load(d))
    assert as_found == record and server._lines_wanted.get_nowait() == "aa11", "no lines yet: its beta as found, and they're asked for"
    server._lines_queued.clear()

    # ---- asked for before they're made: none yet, pending, and queued once however often asked
    first = server.mesh_lines("aa11")
    assert (first["lines"], first["climbs"], first["pending"]) == ([], 3, True), first
    server.mesh_lines("aa11")
    assert server._lines_wanted.qsize() == 1 and server._lines_wanted.get_nowait() == "aa11"
    server._lines_queued.clear()

    # ---- made: each climb's with its name and grade, in its climbs' order; the climb with no videos has none
    old = server.beta_old("aa11", beta_mod.load(d))
    assert old["yt/a1"] == ["found", "lines"], "none found with today's code, and its lines not yet made"
    assert server.make_lines("aa11") and not server.make_lines("aa11"), "made once"
    rec = beta_mod.load(d)
    assert not server.regroup_due("aa11", d, rec), "grouped by this code, at this size: the mesh not read again"
    one = {"url": "yt/zz", "tracks": {"lh": [[[0.0, 0.0, 0.0, 0.0]]]}, "centre": []}
    assert server.regroup_due("aa11", d, {"videos": [one]}), "one never grouped"
    one["grouped"] = server._grouped_now["aa11"][1]
    assert not server.regroup_due("aa11", d, {"videos": [one]}), "grouped by this code, at this size: not read again"
    assert server.beta_old("aa11", beta_mod.load(d))["yt/a1"] == ["found"], "its lines made now"
    fresh = beta_mod.load(d)
    fresh["videos"][0]["code"] = codestamp.of("found")
    assert "yt/a1" not in server.beta_old("aa11", fresh)
    body_mod.write_json(d / body_mod.FILE, {"version": body_mod.VERSION, "goes": {"k1": {"url": "yt/a1", "code": "older"}, "k2": {"url": "yt/a2", "code": codestamp.of("body")}}})
    old = server.beta_old("aa11", fresh)
    assert old["yt/a1"] == ["body"] and old["yt/a2"] == ["found"], old
    (d / body_mod.FILE).unlink()
    got = server.mesh_lines("aa11")
    assert not got["pending"] and got["climbs"] == 3 and server._lines_wanted.empty(), got
    assert [(x["climb"], x["name"], x["grade"], x["videos"], x["agree"]) for x in got["lines"]] == \
        [("ca", "Left One", "V3 6A", 2, 2), ("cb", "Right One", "V5 6C", 1, 1)], got["lines"]
    a, b = got["lines"]
    # along where their hands went (the middle of the two), from the holds they began on to the last they held
    assert all(0.9 < p[0] < 1.25 and abs(p[2]) < 0.01 for p in a["p"]) and all(abs(p[0] - 3) < 0.11 for p in b["p"])
    assert len(a["p"]) == len(a["n"]) and 0 < a["at"] < len(a["p"]) and min(p[1] for p in a["p"]) < 0.9 < 2.9 < max(p[1] for p in a["p"])
    assert min(p[1] for p in b["p"]) < 0.9 and max(p[1] for p in b["p"]) > 3.0, "b1's, carried on to its last hold"

    # ---- its beta as shown, by its go at the climb (betagoes.py): the hold far from its climb's line off, the two it
    # began on its start holds, and its left hand's furthest its finish; its right hand's is too far below where the
    # climb's other video got to (the wall's size is 3.6 and it has no scale, so a reach is 1.08 of its units)
    shown = server.beta_shown("aa11", beta_mod.load(d))["videos"][0]
    seen = {h["id"]: h for h in shown["holds"]}
    assert [i for i, h in seen.items() if h.get("off")] == [0] and seen[0]["role"] == "start"
    assert [(seen[i]["role"], seen[i].get("found_role")) for i in (1, 2, 3, 4, 5)] == \
        [("start", "hand"), ("start", "hand"), ("hand", None), ("hand", "finish"), ("finish", None)], seen
    assert [(g["sent"], g["shown"]) for g in shown["attempts"]] == [(True, True)], "one go, from the climb's start to its finish"
    assert all("off" not in h and "found_role" not in h for h in beta_mod.load(d)["videos"][0]["holds"]), "beta.json itself is as found"
    made = beta_mod.new_set(d, source={"video": "yt/a1"}, found=server.beta_shown("aa11", beta_mod.load(d)))
    assert [(h["p"][0], h["role"]) for h in made["holds"]] == [(1.0, "start"), (1.1, "start"), (2.0, "hand"), (1.1, "hand"), (0.9, "finish"),
                                                               (0.9, "foot"), (1.1, "foot"), (1.0, "foot")], "a copy of a video's holds: those shown"
    assert len(beta_mod.new_set(d, source={"video": "yt/a1"})["holds"]) == 9, "or, not given what's shown, as found"
    # its size found, 2 m a unit: a reach is 0.875 of its units, so the hold 0.95 from the line is off too, once made again
    (d / "scale.json").write_text('{"status": "done", "metres_per_unit": 2.0}')
    stale = server.beta_shown("aa11", beta_mod.load(d))
    assert not any(h.get("off") for h in stale["videos"][0]["holds"]) and server._lines_wanted.get_nowait() == "aa11", "not by lines made for another scale"
    server._lines_queued.clear()
    assert server.mesh_lines("aa11")["pending"] and server._lines_wanted.get_nowait() == "aa11"
    server._lines_queued.clear()
    assert server.make_lines("aa11") and not server.mesh_lines("aa11")["pending"]
    seen = {h["id"]: h for h in server.beta_shown("aa11", beta_mod.load(d))["videos"][0]["holds"]}
    assert [i for i, h in seen.items() if h.get("off")] == [0, 3] and (seen[1]["role"], seen[2]["role"]) == ("start", "start")
    assert next(x for x in server.mesh_lines("aa11")["lines"] if x["climb"] == "ca")["astray"] == round(2 / 18, 3), "of its two videos' 18 holds, a1's two"
    assert server.mesh_lines("aa11")["astray_fails"] == betalines.ASTRAY, "what the viewer colours an editor's lines by"
    kept = betalines.load(d)
    doubted = json.loads(json.dumps(kept)); doubted["lines"]["ca"]["astray"] = betalines.ASTRAY
    (d / betalines.FILE).write_text(json.dumps(doubted))
    assert "ca" in {x["climb"] for x in server.mesh_lines("aa11")["lines"]}, "an editor sees a line in doubt"
    assert "ca" not in {x["climb"] for x in server.mesh_lines("aa11", editor=False)["lines"]}, "a visitor doesn't"
    assert len(server.mesh_lines("aa11", editor=False)["lines"]) == len(kept["lines"]) - 1, "the rest they do"
    (d / betalines.FILE).write_text(json.dumps(kept))
    (d / "scale.json").unlink()
    assert server.make_lines("aa11")

    # ---- beta.json written again with the same tracks (as it is every few seconds while more is found): still theirs
    time.sleep(0.02)
    beta_mod.save(d, {**record, "status": "queued", "waiting": now + 60})
    assert not server.mesh_lines("aa11")["pending"] and not server.make_lines("aa11")

    # ---- a video found to be of another climb: made again, the old ones served meanwhile
    server.q("INSERT INTO climb_videos(climb_id,url,found_by,created) VALUES('cc','yt/stray','search',?)", now, write=True)
    stale = server.mesh_lines("aa11")
    assert stale["pending"] and len(stale["lines"]) == 2 and server._lines_wanted.get_nowait() == "aa11"
    server._lines_queued.clear()
    assert server.make_lines("aa11")
    got = server.mesh_lines("aa11")
    assert [x["climb"] for x in got["lines"]] == ["ca", "cc", "cb"] and not got["pending"], "by name: Left One, No Videos, Right One"

    # ---- while its beta is being found, its tracks are still coming: not made, nor asked for
    time.sleep(0.02)
    beta_mod.save(d, {"status": "running", "videos": record["videos"][:1]})
    assert not server.make_lines("aa11")
    running = server.mesh_lines("aa11")
    assert not running["pending"] and len(running["lines"]) == 3 and server._lines_wanted.empty()

    # ---- a mesh of one climb: every video in its beta is of it, whatever climb_videos has
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES('bb22','One Climb','mesh.ply','project:p2',?)", now, write=True)
    server.q("INSERT INTO mesh_links(mesh_id,climb_id,note,created) VALUES('bb22','cz',NULL,?)", now, write=True)
    d2 = server.MESHES / "bb22"
    d2.mkdir()
    wall(d2)
    beta_mod.save(d2, {"status": "done", "videos": [video("yt/x1", 2.0, hands(2.0)), video("yt/x2", 2.1, hands(2.1))]})
    assert server.lines_of("bb22", beta_mod.load(d2)) == {"cz": ["yt/x1", "yt/x2"]}
    assert server.make_lines("bb22")
    one = server.mesh_lines("bb22")
    assert one["climbs"] == 1 and [(x["climb"], x["agree"]) for x in one["lines"]] == [("cz", 2)], one

    # ---- a line drawn by hand: for a climb with no videos, and in place of a climb's videos' line; it speaks for
    # its climb's videos' holds; taken away, the videos' line is the climb's again
    time.sleep(0.02)
    beta_mod.save(d, record)
    server.make_lines("aa11")
    drawn = server.draw_line("aa11", "cc", [[2.0, 0.5, 0.3], [2.2, 2.0, 0.3], [2.0, 3.5, 0.3]], "Tom")
    assert drawn["pending"] and server._lines_wanted.get_nowait() == "aa11" and next(x for x in drawn["of"] if x["climb"] == "cc")["drawn"][1] == [2.2, 2.0, 0.3]
    server._lines_queued.clear()
    assert server.make_lines("aa11") and not server.make_lines("aa11")
    cc = next(x for x in server.mesh_lines("aa11")["lines"] if x["climb"] == "cc")
    assert cc["drawn"] and (cc["videos"], cc["agree"]) == (0, 0) and len(cc["p"]) > 20 and max(abs(p[2]) for p in cc["p"]) < 0.01, "laid on the wall"
    assert abs(cc["p"][0][1] - 0.5) < 0.05 and abs(cc["p"][-1][1] - 3.5) < 0.05 and max(p[0] for p in cc["p"]) > 2.15, "through its points, start to top"
    before = next(x for x in server.mesh_lines("aa11")["lines"] if x["climb"] == "ca")
    assert "drawn" not in before
    server.draw_line("aa11", "ca", [[1.6, 0.5, 0], [1.6, 3.5, 0]], None)
    server._lines_wanted.get_nowait(); server._lines_queued.clear()
    assert server.make_lines("aa11")
    ca = next(x for x in server.mesh_lines("aa11")["lines"] if x["climb"] == "ca")
    assert ca["drawn"] and all(abs(p[0] - 1.6) < 0.01 for p in ca["p"])
    seen = {h["id"]: h for h in server.beta_shown("aa11", beta_mod.load(d))["videos"][0]["holds"]}
    assert [i for i, h in seen.items() if h.get("off")] == [0], "by the drawn line: the hold 1.9 from it off, that 0.3 from it not"
    server.draw_line("aa11", "ca", None, None)
    server._lines_wanted.get_nowait(); server._lines_queued.clear()
    assert server.make_lines("aa11") and "drawn" not in next(x for x in server.mesh_lines("aa11")["lines"] if x["climb"] == "ca")
    # ---- a line hidden by an editor: not given to visitors, marked for editors, nothing made again, and put back
    beta_before = server.beta_shown("aa11", beta_mod.load(d))
    server.changing_line_hidden({"id": "e1", "name": "Ed", "role": "editor"}, "aa11", "ca", "line hidden", True)
    seen_by = lambda editor: {x["climb"]: x for x in server.mesh_lines("aa11", editor)["lines"]}    # noqa: E731
    assert seen_by(True)["ca"]["hidden"] and "hidden" not in seen_by(True)["cb"]
    assert "ca" not in seen_by(False) and "cb" in seen_by(False)
    assert not server.mesh_lines("aa11")["pending"] and not server.make_lines("aa11"), "nothing to make again"
    assert server.beta_shown("aa11", beta_mod.load(d)) == beta_before, "holds are judged by it still"
    server.hide_line("aa11", "cc", True)
    assert next(x for x in server.mesh_lines("aa11", False)["of"] if x["climb"] == "cc")["drawn"] is None, "nor its drawn points"
    server.hide_line("aa11", "cc", False)
    change = server.q("SELECT * FROM changes WHERE kind='line' ORDER BY id DESC LIMIT 1", one=True)
    server.revert_change(change["id"])
    assert "ca" in seen_by(False) and "hidden" not in seen_by(True)["ca"], "put back"
    try:
        server.hide_line("aa11", "cz", True)
        raise AssertionError("not a climb of this mesh")
    except ValueError:
        pass
    for bad in ([[1, 2, 3]], "x", [[1, 2]], [[1, 2, float("nan")], [1, 2, 3]], [[0, 0, 0]] * 201):
        try:
            server.draw_line("aa11", "ca", bad, None)
            raise AssertionError(f"{str(bad)[:30]} isn't a line")
        except ValueError:
            pass
    try:
        server.draw_line("aa11", "cz", [[1, 1, 0], [1, 2, 0]], None)
        raise AssertionError("not a climb of this mesh")
    except ValueError:
        pass
    # a mesh with no beta at all can have one
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES('cc33','No Beta','mesh.ply','project:p3',?)", now, write=True)
    server.q("INSERT INTO mesh_links(mesh_id,climb_id,note,created) VALUES('cc33','cz',NULL,?)", now, write=True)
    d3 = server.MESHES / "cc33"
    d3.mkdir()
    wall(d3)
    assert not server.make_lines("cc33") and server.mesh_lines("cc33")["lines"] == []
    server.draw_line("cc33", "cz", [[1, 1, 0], [3, 3, 0]], None)
    assert server.make_lines("cc33") and [x["climb"] for x in server.mesh_lines("cc33")["lines"]] == ["cz"] and not server.mesh_lines("cc33")["pending"]

    # ---- videos cut at 150 s are looked at again, once: those in the cache, the others' beta kept as it is
    full = int(beta_mod.LEAST_SECONDS * beta_mod.FPS)
    vids = [{**video("yt/x1", 2.0), "frames": full}, {**video("yt/x2", 2.1), "frames": 120}, {**video("yt/x3", 2.2), "frames": full},
            {**video("yt/x4", 2.3), "frames": full, "left": None}]
    beta_mod.save(d2, {"status": "done", "videos": vids})
    real, server.youtube_mod.cached = server.youtube_mod.cached, lambda u: pathlib.Path("v.mp4") if u != "yt/x3" else None
    try:
        assert server.requeue_cut_videos() == 0, "not in a mesh made under older rules: what replaces it gets its own"
        server.q("UPDATE meshes SET rules=? WHERE id='bb22'", server.MESH_RULES, write=True)
        assert server.requeue_cut_videos() == 1, "x1: cut, and here; x2 was shorter, x3 isn't here, x4 was looked at since"
        rec = beta_mod.load(d2)
        assert rec["status"] == "queued" and rec["resume"] and [v["url"] for v in rec["videos"]] == ["yt/x2", "yt/x3", "yt/x4"], rec
        assert list(json.loads((d2 / server.CUT_FILE).read_text())) == ["yt/x1"], "its beta as it was, kept"
        beta_mod.save(d2, {"status": "done", "videos": vids})       # as a machine on an older image would leave it
        assert server.requeue_cut_videos() == 0, "not again"
        # run after the start, beside the workers: a mesh one has, or whose record changes as it's read, is left as it is
        (d2 / server.CUT_FILE).unlink()
        server._beta_now["bb22"] = {"mid": "bb22", "started": now, "thread": 0}
        assert server.requeue_cut_videos() == 0 and not (d2 / server.CUT_FILE).exists()
        del server._beta_now["bb22"]
        server.youtube_mod.cached = lambda u: (beta_mod.save(d2, {"status": "done", "videos": vids[:1]}), pathlib.Path("v.mp4"))[1]
        assert server.requeue_cut_videos() == 0 and len(beta_mod.load(d2)["videos"]) == 1, "written meanwhile"
        beta_mod.save(d2, {"status": "done", "videos": vids})
    finally:
        server.youtube_mod.cached = real

    # ---- a mesh of no climb (as an upload of one's own): its videos told as one climb with no name, for their
    # holds, but no line or zones kept of it
    server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES('dd44','Own Upload','mesh.ply','project:p4',?)", now, write=True)
    d4 = server.MESHES / "dd44"
    d4.mkdir()
    wall(d4)
    beta_mod.save(d4, {"status": "done", "videos": [video("yt/n1", 2.0, hands(2.0))]})
    assert server.lines_of("dd44", beta_mod.load(d4)) == {betalines.NAMELESS: ["yt/n1"]}
    assert server.make_lines("dd44") and not server.make_lines("dd44")
    nameless = server.mesh_lines("dd44")
    assert (nameless["lines"], nameless["of"], nameless["climbs"], nameless["pending"]) == ([], [], 0, False), nameless
    kept = betalines.load(d4)
    assert "goes" in kept["holds"]["yt/n1"] and not kept["lines"] and not kept["zones"], kept

    # ---- what's kept from a version of the rules since changed is made again
    betalines.VERSION += 1
    assert server.mesh_lines("bb22")["pending"] and server.make_lines("bb22") and not server.mesh_lines("bb22")["pending"]
    assert not server.make_lines("nosuchmesh")

    # ---- at a start, meshes whose lines need nothing aren't read again until what they're made from changes
    looked: list[str] = []
    real_make = server.make_lines
    code = server.lines_code
    server.lines_code = lambda: "code 1"

    def look():
        looked.clear()
        server.lines_existing_meshes()
        return sorted(looked)

    def counting(mid):
        looked.append(mid)
        return real_make(mid)
    server.make_lines = counting
    server.LINES_CHECKED.unlink(missing_ok=True)
    for _ in range(3):      # until there's nothing left to make
        every = look()
    server.LINES_CHECKED.unlink(missing_ok=True)
    every = look()
    assert {"aa11", "bb22", "cc33"} <= set(every), every
    assert look() == [], "nothing changed"
    beta_mod.save(d2, beta_mod.load(d2))
    assert look() == ["bb22"] and look() == [], "its beta was written again"
    server.q("INSERT INTO climb_videos(climb_id,url) VALUES('cz','yt/new')", write=True)
    assert "cc33" in look() and look() == [], "a climb of it has another video"
    server.lines_code = lambda: "code 2"
    assert look() == every and look() == [], "the code changed"
    beta_mod.save(d2, {**beta_mod.load(d2), "status": "running"})
    assert look() == ["bb22"] and look() == ["bb22"], "not while its beta is being found"
    server.make_lines = lambda mid: 1 / 0
    server.lines_existing_meshes()
    server.make_lines = counting
    assert look() == ["bb22"], "nor one that failed"
    server.LINES_CHECKED.write_text("[")
    assert look() == every, "a file that can't be read"
    assert code() == code() and len(code()) == 40
    server.lines_code, server.make_lines = code, real_make
    # lines left unmade for want of memory: asked for again after a wait, and as soon as the mesh's copies are made
    import time as time_
    server.LINES_ROOM_WAITS = (0.2, 30)
    while not server._lines_wanted.empty():
        server._lines_wanted.get_nowait()
    with server._lines_lock:
        server._lines_queued.clear()
    server.lines_room("aa11")
    assert server._lines_wanted.empty(), "nothing waited for room"
    server.lines_no_room("aa11", MemoryError("mesh.glb is too big to read here"), "climbs' lines")
    assert server._lines_no_room == {"aa11": 1} and server._lines_wanted.empty()
    time_.sleep(0.6)
    assert server._lines_wanted.get_nowait() == "aa11", "tried again after the first wait"
    with server._lines_lock:
        server._lines_queued.clear()
    server.lines_no_room("aa11", MemoryError("still"), "climbs' lines")
    assert server._lines_no_room == {"aa11": 2} and server._lines_wanted.empty(), "the second wait is longer"
    server.lines_room("aa11")
    assert server._lines_wanted.get_nowait() == "aa11", "its copies were made: tried at once"
    server._lines_no_room.clear()
    # a hold an editor left out stays so once its mesh's size is found and its contacts are grouped again, as two holds
    # neither within reach of where it was
    d7 = server.MESHES / "gg77"
    d7.mkdir()
    wall(d7)
    touch = lambda x, t0: [[t0 + t / 2, x, 2.0, 0.0] for t in range(4)]     # noqa: E731
    beta_mod.save(d7, {"status": "done", "videos": [{**video("yt/d7", 1.0), "tracks": {"rh": [touch(1.0, 0), touch(1.2, 3)], "lh": [touch(3.0, 6)]}}]})
    radius, beta_mod.HOLD_RADIUS = beta_mod.HOLD_RADIUS, 0.1
    try:
        server.make_lines("gg77")
        assert [round(h["p"][0], 2) for h in beta_mod.load(d7)["videos"][0]["holds"]] == [1.1, 3.0], beta_mod.load(d7)
        beta_mod.edit_video(d7, "d7", {"hold": {"id": 0, "drop": True}}, "Ed", 0.05)
        (d7 / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": 1.0}))
        server.make_lines("gg77")
    finally:
        beta_mod.HOLD_RADIUS = radius
    assert [round(h["p"][0], 2) for h in beta_mod.load(d7)["videos"][0]["holds"]] == [1.0, 1.2, 3.0], beta_mod.load(d7)
    left = beta_mod.apply_edits(beta_mod.load(d7), beta_mod.load_edits(d7))["videos"][0]["holds"]
    assert [round(h["p"][0], 2) for h in left] == [3.0], left
    print("ALL CLIMB LINES TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
