"""How far the server's background work has got, for the admin page's Status tab: one bar for each kind of it.

Two kinds of work are followed:

- A pass, over a list known when it starts (every mesh, say, as a new way of working something out needs): each().

      for m in background.each("Which way meshes face", rows):

- A queue, whose work comes as it's asked for, or thousands at a time when something has to be worked out again:
  queue(), given how to count what's left, and told as each thing ends. Its bar is of a batch: what's ended since it
  was last empty, of that and what's left. Kept in a file, so a restart in the middle carries on the same batch.

      LINES = background.queue("lines", "Climbs' lines", lambda: {"waiting": len(_lines_queued)})
      LINES.ended()

Anything new that works through meshes in the background should use one of these; tests/test_background.py fails for a
thread of server.py's that does neither and isn't listed there with why.
"""
from __future__ import annotations

import collections
import json
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Iterator

IDLE_ENDS = 120         # seconds with nothing left that end a queue's batch: what's asked for next starts another
START_GRACE = 900       # but not this soon after a start, when what was queued may not have been queued again yet
KEEP_ENDED = 24 * 3600  # how long what's finished is listed
SAVE_EVERY = 5          # seconds between saves of the batches, as they go
FRESH = 2               # seconds state() is kept, however many pages ask
PACE_OF = 20            # the latest things ended that the time left is reckoned from
PACE_LEAST = 3          # with fewer, it isn't
PASS_PACE = 60          # seconds of a pass its time left is reckoned from: most of a pass may be skipped in an instant

_lock = threading.RLock()
_passes: "dict[str, Pass]" = {}
_queues: "dict[str, Queue]" = {}
_file: Path | None = None
_saved_at = 0.0
_kept: dict[str, dict] = {}         # the batches as the file had them, for queues made after it was read
_started = time.time()
_state: tuple[float, dict] | None = None


class Pass:
    """One run over a list: how many of it are done, and when."""

    def __init__(self, label: str, of: int, unit: str):
        self.label, self.of, self.unit = label, of, unit
        self.done, self.state, self.began, self.ended = 0, "running", time.time(), None
        self._marks: collections.deque = collections.deque([(self.began, 0)])

    def step(self) -> None:
        self.done += 1
        now = time.time()
        if now - self._marks[-1][0] >= 1:
            self._marks.append((now, self.done))
            while len(self._marks) > 2 and now - self._marks[1][0] > PASS_PACE:
                self._marks.popleft()

    def end(self, state: str) -> None:
        self.state, self.ended = state, time.time()

    def eta(self, now: float) -> float | None:
        t, n = self._marks[0]
        if self.state != "running" or self.done <= n or now - t < 5:
            return None
        return (self.of - self.done) * (now - t) / (self.done - n)

    def row(self, now: float) -> dict:
        return {"key": f"pass:{self.label}", "label": self.label, "unit": self.unit, "status": self.state, "done": self.done, "of": self.of,
                "failed": 0, "frac": self.done / self.of if self.of else 1.0, "now": [], "held": 0, "note": None,
                "began": self.began, "ended": self.ended, "eta": self.eta(now)}


def each(label: str, rows: Iterable, unit: str = "mesh") -> Iterator:
    """The rows, counted as they're worked through. A row counts once the next is asked for; a loop left early (an error,
    a break) is shown as stopped."""
    rows = list(rows)
    p = Pass(label, len(rows), unit)
    with _lock:
        _passes[label] = p
    try:
        for r in rows:
            yield r
            p.step()
        p.end("done")
    finally:
        if p.state == "running":
            p.end("stopped")


class Queue:
    """One kind of work that's queued: its batch, and what's left of it.

    Args:
        left: what's left, as {waiting: how many, running: [{name, frac}], held: how many wait for something else
            (videos, say), and so aren't worked on now, note: why}; all but waiting may be left out.
    """

    def __init__(self, key: str, label: str, left: Callable[[], dict], unit: str):
        self.key, self.label, self._left, self.unit = key, label, left, unit
        self.done = self.failed = 0
        self.began: float | None = None
        self.emptied: float | None = None       # since when there's been nothing left
        self.last: dict | None = None           # the batch before, once ended: {done, failed, began, ended}
        self._ends: collections.deque = collections.deque(maxlen=PACE_OF)
        self.load(_kept.get(key) or {})

    def load(self, kept: dict) -> None:
        self.began, self.emptied, self.last = kept.get("began"), kept.get("emptied"), kept.get("last")
        self.done, self.failed = int(kept.get("done") or 0), int(kept.get("failed") or 0)

    def keep(self) -> dict:
        return {"began": self.began, "emptied": self.emptied, "done": self.done, "failed": self.failed, "last": self.last}

    def left(self) -> dict:
        got = self._left()
        return {"waiting": max(0, int(got.get("waiting") or 0)), "running": list(got.get("running") or []),
                "held": max(0, int(got.get("held") or 0)), "note": got.get("note")}

    def _settle(self, now: float, n: int | None) -> None:
        """With n left (None: not known now), end the batch if it's been empty long enough, or note that it's empty."""
        if self.began and self.emptied and now - self.emptied > IDLE_ENDS and now - _started > START_GRACE:
            self.last = {"done": self.done, "failed": self.failed, "began": self.began, "ended": self.emptied}
            self.began, self.emptied, self.done, self.failed = None, None, 0, 0
            self._ends.clear()
        if n == 0:
            self.emptied = (self.emptied or now) if self.began else None
        elif n:
            self.emptied = None

    def ended(self, ok: bool = True) -> None:
        """One of them ended, done (ok) or failed: called once it no longer counts as left."""
        now = time.time()
        try:
            got = self.left()
            n = got["waiting"] + len(got["running"]) + got["held"]
        except Exception:  # noqa: BLE001 - only when the batch ends isn't known
            n = None
        with _lock:
            self._settle(now, None)
            self.began = self.began or now
            self.done += bool(ok)
            self.failed += not ok
            self._ends.append(now)
            self.emptied = None         # this one has only just ended
            self._settle(now, n)
        _save()

    def eta(self, left: int, now: float) -> float | None:
        if len(self._ends) < PACE_LEAST or not left:
            return None
        each_ = (self._ends[-1] - self._ends[0]) / (len(self._ends) - 1)
        return left * max(each_, (now - self._ends[-1]) / 2)      # and slower, once one takes much longer than they did

    def row(self, now: float) -> dict | None:
        got = self.left()
        running = got["running"]
        n = got["waiting"] + len(running) + got["held"]
        with _lock:
            self._settle(now, n)
            if n and not self.began:
                self.began, self.done, self.failed = now, 0, 0
            if not n and not self.began:
                return None
            ended, of = self.done + self.failed, self.done + self.failed + n
            part = sum(min(1.0, max(0.0, r.get("frac") or 0.0)) for r in running)
            return {"key": self.key, "label": self.label, "unit": self.unit,
                    "status": "running" if running else "waiting" if n else "done", "done": ended, "of": of, "failed": self.failed,
                    "frac": (ended + part) / of if of else 1.0, "now": [r["name"] for r in running if r.get("name")][:4],
                    "held": got["held"], "note": got["note"], "began": self.began, "ended": None if n else self.emptied,
                    "eta": self.eta(got["waiting"] + len(running) - part, now) if running or got["waiting"] else None}


def queue(key: str, label: str, left: Callable[[], dict], unit: str = "mesh") -> Queue:
    """A kind of work that's queued, followed from now on."""
    with _lock:
        _queues[key] = Queue(key, label, left, unit)
        return _queues[key]


def load(path: Path) -> None:
    """Keep the queues' batches in this file, carrying on those it has."""
    global _file, _kept
    try:
        kept = json.loads(path.read_text())
        _kept = kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):
        _kept = {}
    with _lock:
        _file = path
        for key, qu in _queues.items():
            if isinstance(_kept.get(key), dict):
                qu.load(_kept[key])


def _save(force: bool = False) -> None:
    global _saved_at
    with _lock:
        now = time.time()
        if _file is None or (not force and now - _saved_at < SAVE_EVERY):
            return
        _saved_at = now
        text = json.dumps({k: qu.keep() for k, qu in _queues.items() if qu.began or qu.last})
        try:
            tmp = _file.with_name(_file.name + ".partial")
            tmp.write_text(text)
            tmp.replace(_file)
        except OSError:     # a full disk: only how far the batches had got is lost
            pass


def state() -> dict:
    """The work under way or waiting (rows), and what finished lately (finished: [{label, unit, done, failed, state,
    began, ended}], newest first). Counting what's left may look at every mesh, so it's kept FRESH seconds. One that
    can't be counted says so, rather than taking the rest with it."""
    global _state
    with _lock:
        if _state and 0 <= time.time() - _state[0] < FRESH:
            return _state[1]
        queues, passes = list(_queues.values()), list(_passes.values())
    now, rows, finished = time.time(), [], []
    for qu in queues:
        try:
            row = qu.row(now)
        except Exception as e:  # noqa: BLE001
            rows.append({"key": qu.key, "label": qu.label, "unit": qu.unit, "status": "unknown", "done": 0, "of": 0, "failed": 0, "frac": 0.0,
                         "now": [], "held": 0, "note": f"couldn't be counted: {type(e).__name__}: {e}"[:200], "began": None, "ended": None, "eta": None})
            continue
        if row and row["status"] != "done":
            rows.append(row)
        elif row and row["done"]:
            finished.append({k: row[k] for k in ("label", "unit", "done", "failed", "began")} | {"state": "done", "ended": row["ended"] or now})
        elif not row and qu.last and qu.last["done"] + qu.last["failed"]:
            finished.append({"label": qu.label, "unit": qu.unit, "done": qu.last["done"] + qu.last["failed"], "failed": qu.last["failed"],
                             "began": qu.last["began"], "ended": qu.last["ended"], "state": "done"})
    for p in passes:
        row = p.row(now)
        if p.state == "running":
            rows.append(row)
        else:
            finished.append({k: row[k] for k in ("label", "unit", "done", "failed", "began", "ended")} | {"state": p.state, "of": p.of})
    order = {"running": 0, "waiting": 1, "unknown": 2}
    rows.sort(key=lambda r: (order.get(r["status"], 3), r["began"] or now))
    out = {"at": now, "rows": rows, "finished": sorted((f for f in finished if now - f["ended"] < KEEP_ENDED), key=lambda f: -f["ended"])}
    with _lock:
        _state = (now, out)
    _save()
    return out
