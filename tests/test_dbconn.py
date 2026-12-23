#!/usr/bin/env python3
"""dbconn.reading(): a connection kept for the next read, which sees what's written since; one whose read failed, or
left in a transaction, closed; no more than IDLE_KEPT kept idle. Offline.

    python3 tests/test_dbconn.py
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import dbconn  # noqa: E402


def main() -> None:
    db = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-dbconn-")) / "t.sqlite"
    assert dbconn.use_wal(db) == "wal"
    with dbconn.connect(db) as con:
        con.execute("CREATE TABLE t(x INTEGER)")
        con.execute("INSERT INTO t VALUES(1)")
    with dbconn.reading(db, sqlite3.Row) as con:
        first = con
        assert [dict(r) for r in con.execute("SELECT x FROM t").fetchall()] == [{"x": 1}]
    with dbconn.connect(db) as w:      # written by another connection since: seen by the kept one's next read
        w.execute("INSERT INTO t VALUES(2)")
    with dbconn.reading(db) as con:
        assert con is first, "the same connection, kept"
        assert con.row_factory is None, "its row factory as asked this time"
        assert con.execute("SELECT x FROM t ORDER BY x").fetchall() == [(1,), (2,)]

    try:
        with dbconn.reading(db) as con:
            con.execute("SELECT nothing FROM t").fetchall()
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("no such column")
    assert first not in dbconn._idle[str(db)], "closed after failing"
    try:
        first.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        pass
    else:
        raise AssertionError("it was closed")

    with dbconn.reading(db) as con:
        con.execute("BEGIN")
        left = con
    assert left not in dbconn._idle[str(db)], "left in a transaction: closed"

    held = [dbconn.reading(db) for _ in range(dbconn.IDLE_KEPT + 3)]      # more at once than are kept
    cons = [h.__enter__() for h in held]
    assert len({id(c) for c in cons}) == len(cons)
    for h in held:
        h.__exit__(None, None, None)
    assert len(dbconn._idle[str(db)]) == dbconn.IDLE_KEPT
    print("dbconn OK")


if __name__ == "__main__":
    main()
