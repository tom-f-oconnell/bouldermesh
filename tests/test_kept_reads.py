#!/usr/bin/env python3
"""The list of areas made again from what it read before (server.reads_kept(), kept_q()): each kind of write it reads
shows in the next list, however it was written, as a list made from scratch has it; reads made again within one list
give copies of what they gave first; and a list with nothing written since reads next to nothing. Offline.

    python3 tests/test_kept_reads.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-keptreads-")

import server  # noqa: E402

A, B = "a00000000001", "b00000000002"
BX, BY, BZ, BW = (json.dumps(["Park", n]) for n in ("BX", "BY", "BZ", "BW"))
GOOD = json.dumps({"diversity": {"view_graph": {"available": True}, "estimated_registerable": 40, "unique_images": 40}})
read: list[int] = []


def fill() -> None:
    q = server.q
    q("INSERT INTO campaigns(id, name, area_id, ord, created, status, max_meshes) VALUES(?,?,?,?,?,?,?)", A, "Area A", "1", "popularity",
      2.0, "done", 3, write=True)
    q("INSERT INTO campaigns(id, name, area_id, ord, created, status) VALUES(?,?,?,?,?,?)", B, "Area B", "2", "popularity", 1.0, "done",
      write=True)
    for sid, rank, boulder, status, mesh in (("1", 1, BX, "done", "m1"), ("2", 2, BX, "done", "m2"), ("3", 3, BY, "skipped", None),
                                             ("4", 4, BZ, "done", None), ("5", 5, BW, "pending", None), ("6", 6, BW, "pending", None),
                                             ("7", 7, BX, "pending", None)):
        q("INSERT INTO campaign_items(campaign_id, source_id, rank, name, boulder, status, climb_id, project_id, mesh_id, updated) "
          "VALUES(?,?,?,?,?,?,?,?,?,?)", A, sid, rank, f"Climb {sid}", boulder, status, f"c{sid}", f"p{sid}", mesh, float(rank), write=True)
        q("INSERT INTO climbs(id, source, source_id, name, lat, lng, area_path) VALUES(?,?,?,?,?,?,?)", f"c{sid}", "mountainproject", sid,
          f"Climb {sid}", 34.0 + rank / 100, -116.0, boulder, write=True)
        q("INSERT INTO projects(id, name, created, status, kind, climb_id, harvest) VALUES(?,?,?,?,?,?,?)", f"p{sid}", f"Climb {sid}",
          1.0, "harvested" if status == "skipped" else "done", "climb", f"c{sid}", GOOD, write=True)
    q("INSERT INTO campaign_items(campaign_id, source_id, rank, name, boulder, status, updated) VALUES(?,?,?,?,?,?,?)", B, "9", 1,
      "Climb 9", BX, "done", 1.0, write=True)
    q("INSERT INTO meshes(id, name, source, rules) VALUES(?,?,?,?)", "m1", "old one", "project:p1", 0, write=True)
    q("INSERT INTO meshes(id, name, source, rules) VALUES(?,?,?,?)", "m2", "new one", "project:p2", server.MESH_RULES, write=True)
    q("INSERT INTO boulders(key, name, routes) VALUES(?,?,?)", BZ, "BZ", 2, write=True)


def listed() -> dict:
    return {v["id"]: v for v in server.campaigns_listed()}


def check(why: str, write, expect) -> None:
    """A write, then the next list as a list read from scratch has it, and as expected (of area A's view)."""
    write()
    read.clear()
    kept = listed()
    n = sum(read)
    server._kept_reads.clear()
    fresh = listed()
    assert kept == fresh, (why, [(k, kept[A][k], fresh[A][k]) for k in kept[A] if kept[A][k] != fresh[A][k]])
    assert expect(kept[A]), (why, {k: kept[A][k] for k in ("again", "counts", "climbs", "lat")})
    print(f"  {why}: as from scratch ({n} rows read)")


def raw(sql: str, *args) -> None:
    """Written past q(), as another process or a trigger would: only the triggers count it."""
    con = sqlite3.connect(server.DATA / "bouldermesh.sqlite")
    con.execute(sql, args)
    con.commit()
    con.close()


def main() -> None:
    server.init_db()
    fill()
    rows = server._rows

    def counted(sql, args):
        got = rows(sql, args)
        read.append(len(got))
        return got
    server._rows = counted

    first = listed()
    v = first[A]
    assert v["again"]["boulders"] == 2 and v["again"]["old"] == 1 and v["again"]["triable"] == 1, v["again"]
    assert v["climbs"] == 7 and v["meshed"] == 2, (v["climbs"], v["meshed"])
    read.clear()
    assert listed() == first
    again_read = sum(read)
    read.clear()
    server._kept_reads.clear()
    listed()
    print(f"a list with nothing written since read {again_read} rows; from scratch, {sum(read)}")
    assert again_read * 3 < sum(read), (again_read, sum(read))

    print("each kind of write shows in the next list:")
    check("an area's climb, through q()", lambda: server.set_item(A, "5", status="done", mesh_id="m2"),
          lambda v: v["counts"].get("done") == 4 and v["meshed"] == 3 and v["again"]["boulders"] == 3)
    check("an area's climb, past q()", lambda: raw("UPDATE campaign_items SET status='failed' WHERE campaign_id=? AND source_id='6'", A),
          lambda v: v["counts"].get("failed") == 1)
    check("a project of the area's climb leaving 'harvested'", lambda: raw("UPDATE projects SET status='queued' WHERE id='p3'"),
          lambda v: v["again"]["triable"] == 0)
    check("its harvest, back", lambda: raw("UPDATE projects SET status='harvested', harvest=? WHERE id='p3'", GOOD),
          lambda v: v["again"]["triable"] == 1)
    check("its harvest judged poor", lambda: raw("UPDATE projects SET harvest=? WHERE id='p3'", json.dumps({"diversity": {"verdict": "poor"}})),
          lambda v: v["again"]["triable"] == 0)
    # its boulders to mesh, by now: BX (3 listed), BZ (its page lists 2 problems) and BW (2 listed, both been through)
    check("another area's climb on its boulder queued to mesh it", lambda: raw("UPDATE campaign_items SET redo='boulder' WHERE campaign_id=?", B),
          lambda v: v["again"]["boulders"] == 2)
    check("a boulder's problems on its page", lambda: raw("UPDATE boulders SET routes=1 WHERE key=?", BZ),
          lambda v: v["again"]["boulders"] == 1)
    check("that queuing undone", lambda: raw("UPDATE campaign_items SET redo=NULL WHERE campaign_id=?", B),
          lambda v: v["again"]["boulders"] == 2)
    check("a boulder's project made", lambda: raw("INSERT INTO projects(id, name, created, status, kind, boulder) "
                                                  "VALUES('pbx', 'BX (boulder)', 1, 'new', 'boulder', ?)", BX),
          lambda v: v["again"]["boulders"] == 1)
    check("a mesh made under the rules", lambda: raw("UPDATE meshes SET rules=? WHERE id='m1'", server.MESH_RULES),
          lambda v: v["again"]["old"] == 0)
    lat = listed()[A]["lat"]
    check("a climb moved", lambda: raw("UPDATE climbs SET lat=lat+1 WHERE id='c1'"), lambda v: v["lat"] > lat)
    check("a climb taken off the list", lambda: raw("DELETE FROM campaign_items WHERE campaign_id=? AND source_id='7'", A),
          lambda v: v["climbs"] == 6)

    with server.reads_kept():   # within one list: a read made again is the first's, as a copy
        sql = "SELECT status FROM campaign_items WHERE campaign_id=? AND source_id='1'"
        r = server.q(sql, A, one=True)
        r["status"] = "changed by its caller"
        assert server.kept_q(A, sql, A, one=True) == {"status": "done"}
        raw("UPDATE campaign_items SET status='skipped' WHERE campaign_id=? AND source_id='1'", A)
        assert server.q(sql, A, one=True) == {"status": "done"}
        assert server.kept_q(A, sql, A, one=True) == {"status": "done"}     # by the counts as the list began
        server.q("UPDATE campaign_items SET note='x' WHERE campaign_id=? AND source_id='2'", A, write=True)
        assert server.q(sql, A, one=True) == {"status": "skipped"}       # after this thread's own write, read again
        assert server.kept_q(A, sql, A, one=True) == {"status": "skipped"}
    assert server.kept_q(A, sql, A, one=True) == {"status": "skipped"}   # outside a list, q()

    raw("DELETE FROM campaign_items WHERE campaign_id=?", B)
    raw("DELETE FROM campaigns WHERE id=?", B)
    listed()
    assert not [k for k in server._kept_reads if B in k[0] or B in k[2]], "a gone area's reads are let go"
    print("test_kept_reads OK")


if __name__ == "__main__":
    main()
