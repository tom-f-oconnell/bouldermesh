"""SQLite connections that close as their with block ends, and connections kept for reads.

A connection's own with block only commits or rolls back; the connection, and its open file, last until the garbage
collector frees it. A busy minute of mesh lists, each hundreds of queries, so ran the server out of open files on
Nov 12 (Errno 24). These close then instead.

A new connection reads the database's whole schema at its first query: with the server's (89 tables and indexes, Dec
2026), ~0.5 ms of a small query's ~0.6, and a list of meshes made hundreds of them. So reads (reading()) take a
connection kept from an earlier read, a few kept idle for each database.
"""
from __future__ import annotations

import collections
import contextlib
import re
import sqlite3

READ_SQL = re.compile(r"\s*SELECT\b", re.I)     # a statement that only reads: reading() may run it
IDLE_KEPT = 16      # connections kept idle for each database's reads: more at once are made and closed after
_idle: dict[str, collections.deque] = {}


class Closing(sqlite3.Connection):
    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def connect(path, **kw) -> sqlite3.Connection:
    """sqlite3.connect(), as a connection that closes as its with block ends."""
    return sqlite3.connect(path, factory=Closing, **kw)


@contextlib.contextmanager
def reading(path, row_factory=None, timeout: float = 30):
    """A connection for reads of a database (READ_SQL's only, each read to its end, as fetchall() does): one kept idle
    from an earlier reading, else a new one, kept again after it (up to IDLE_KEPT). Nothing else may be run on it, as
    what it's left with (a PRAGMA, a temporary table, a statement not read to its end, which keeps it reading the
    database as it was) would carry over to whoever has it next. One whose block failed, or that is left in a
    transaction, is closed.

    Args:
        row_factory: what its rows are made as (sqlite3.Row), set each time it's given.
    """
    key = str(path)
    idle = _idle.get(key)
    if idle is None:
        idle = _idle.setdefault(key, collections.deque())
    try:
        con = idle.pop()
    except IndexError:
        con = sqlite3.connect(key, check_same_thread=False, timeout=timeout)
    con.row_factory = row_factory
    try:
        yield con
    except BaseException:
        con.close()
        raise
    if con.in_transaction or len(idle) >= IDLE_KEPT:
        con.close()
    else:
        idle.append(con)


def use_wal(path) -> str | None:
    """Put a database in write-ahead-log mode, which stays set in the file: readers then never block writers, nor writers
    readers. In the rollback journal's mode (SQLite's default) a read held open for minutes, as an analysis script looping
    over a table on Nov 19, 2026, made the server's writes fail with "database is locked", and four meshing jobs with
    them. Returns the mode it's in, or None if it couldn't be changed now (another connection was busy)."""
    try:
        with connect(path, timeout=30) as con:
            return con.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    except sqlite3.OperationalError:
        return None


_kept: dict[str, sqlite3.Connection] = {}


def keep_open(path) -> None:
    """Hold a connection to a database open for good (idle: no transaction, so checkpoints aren't held back). In WAL
    mode the last connection to close checkpoints and deletes the -wal and -shm files, and the next makes them again: with
    a connection per query (connect()), that was each query, and a server's few idle loops so wrote and deleted ~4 MB a
    second (Dec 7, 2026), which stalled its disk's reads for seconds after a start."""
    key = str(path)
    if key not in _kept:
        con = sqlite3.connect(key, check_same_thread=False)
        con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()     # a read: it holds the -wal and -shm only once it's used them
        _kept[key] = con

