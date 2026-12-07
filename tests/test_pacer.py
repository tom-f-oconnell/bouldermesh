#!/usr/bin/env python3
"""Visitors first (pacer.py): with busy background threads, a request's many short spells of work, each after the
interpreter's lock was let go (as a file sent, or queries), take milliseconds rather than seconds; background work goes
on meanwhile, more slowly, and at full speed once the request is answered or has gone on VISIT_COUNTS seconds; threads
that work for visitors never wait. Offline.

    python3 tests/test_pacer.py
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import pacer  # noqa: E402

if not pacer.ENABLED:
    print("skipping: needs Python 3.12's threading.setprofile_all_threads")
    sys.exit(0)

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])     # the server's 2 cores
stop = False
done = {"bg": 0, "for_visitors": 0}


def step(v: dict) -> int:
    return len(json.dumps(v)) + len(re.sub("1", "2", v["a"]))


def busy(kind: str) -> None:
    """Work as the server's background threads do it: Python calling Python and C, a little at a time."""
    if kind == "for_visitors":
        pacer.for_visitors()
    d = {i: {"a": str(i), "b": [i, i + 1]} for i in range(50)}
    while not stop:
        for v in d.values():
            step(v)
        done[kind] += 1


fd = os.open(os.devnull, os.O_WRONLY)


class Request(threading.Thread):
    """A request's thread, named as socketserver names them: n spells of work, each after a write (which lets the lock go)."""

    def __init__(self, n: int, paced: bool, hold: float = 0.0):
        super().__init__(name="Thread-9 (process_request_thread)", daemon=True)
        self.n, self.paced, self.hold, self.took = n, paced, hold, None

    def run(self):
        if self.paced:
            pacer.visit_begin(self)
        try:
            began = time.monotonic()
            for _ in range(self.n):
                sum(range(300))
                os.write(fd, b"x" * 65536)
            self.took = time.monotonic() - began
            time.sleep(self.hold)
        finally:
            if self.paced:
                pacer.visit_end(self)


def answer(n: int, paced: bool, hold: float = 0.0) -> Request:
    r = Request(n, paced, hold)
    r.start()
    return r


for _ in range(12):
    threading.Thread(target=busy, args=("bg",), daemon=True).start()
threading.Thread(target=busy, args=("for_visitors",), daemon=True).start()
time.sleep(0.3)

# --- a request among busy threads: slow without, quick with
r = answer(60, False)
r.join()
slow = r.took
quick = []
for _ in range(3):
    r = answer(60, True)
    r.join()
    quick.append(r.took)
assert max(quick) < slow / 2, (slow, quick)
assert pacer._calm.is_set() and threading.getprofile() is None, "the hook should be off once no request is answered"
print(f"quick OK: {slow * 1000:.0f} ms without, {max(quick) * 1000:.0f} ms at most with")

# --- while one is answered: background work goes on, more slowly; work for visitors at full speed
def rate(kind: str, seconds: float) -> float:
    had = done[kind]
    time.sleep(seconds)
    return (done[kind] - had) / seconds


free_bg, free_fv = rate("bg", 1.0), rate("for_visitors", 1.0)
r = answer(1, True, hold=1.5)
time.sleep(0.2)
held_bg, held_fv = rate("bg", 1.0), rate("for_visitors", 1.0)
r.join()
assert 0 < held_bg < free_bg / 2, (free_bg, held_bg)
assert held_fv > free_fv / 2, (free_fv, held_fv)     # never held back
assert pacer.STATS["waits"] and pacer.STATS["waited"] > 0, pacer.STATS
print(f"background goes on OK: {free_bg:.0f}/s alone, {held_bg:.0f}/s while a request is answered")

# --- a lock a visitor waits for: its holder isn't held back while it has it (pacer.Lock), as it would be with a plain one
def holder(lock) -> None:
    while not stop and lock is current:
        with lock:      # nearly all its time
            for _ in range(100):
                step({"a": "1", "b": [1]})


def waited_for(lock) -> float:
    """The longest a request waited for lock, of ten times it took it, while busy threads and its holder ran."""
    global current
    current = lock
    th = threading.Thread(target=holder, args=(lock,), daemon=True)
    th.start()
    time.sleep(0.1)
    took = []

    class Taker(Request):
        def run(self):
            pacer.visit_begin(self)
            try:
                for _ in range(10):
                    began = time.monotonic()
                    with lock:
                        took.append(time.monotonic() - began)
                    time.sleep(0.03)
            finally:
                pacer.visit_end(self)
    t = Taker(0, True)
    t.start()
    t.join()
    current = None
    th.join()
    return max(took)


current = None
plain, ours = waited_for(threading.Lock()), waited_for(pacer.Lock())
assert ours < plain / 3, (plain, ours)
assert not pacer._held, pacer._held
print(f"locks OK: waited {plain * 1000:.0f} ms at most for a plain lock's holder, {ours * 1000:.0f} ms for pacer.Lock's")

# --- a request answered for longer than VISIT_COUNTS no longer holds background work back
pacer.VISIT_COUNTS = 0.3
r = answer(1, True, hold=1.6)
time.sleep(0.5)
late_bg = rate("bg", 1.0)
r.join()
assert late_bg > free_bg / 2, (free_bg, late_bg)
print("long requests OK")
stop = True
