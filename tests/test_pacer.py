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
import statistics
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import pacer  # noqa: E402

if not pacer.ENABLED:
    print("skipping: needs Python 3.12's threading.setprofile_all_threads")
    sys.exit(0)

CORES = os.sched_getaffinity(0)     # all this may run on, before it keeps to two


def core_times() -> dict[int, tuple[int, int]]:
    """Each core's (idle, all) time so far, or {} where that can't be read."""
    try:
        rows = [line.split() for line in open("/proc/stat") if re.match(r"cpu\d", line)]
    except OSError:
        return {}
    return {int(r[0][3:]): (int(r[4]) + int(r[5]), sum(map(int, r[1:9]))) for r in rows}


def idlest(n: int) -> list[int]:
    """The n of CORES that did the least over a quarter of a second: the first two may be busy with other tests."""
    was = core_times()
    time.sleep(0.25)
    now = core_times()
    share = {c: (now[c][0] - was[c][0]) / max(now[c][1] - was[c][1], 1) for c in now if c in was}
    return sorted(CORES, key=lambda c: -share.get(c, 0.0))[:n]


os.sched_setaffinity(0, idlest(2))      # as many as the server has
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


class Request(threading.Thread):
    """A request's thread, named as socketserver names them: n spells of work, each followed by a wait that lets the
    interpreter's lock go, as a read, a write or a query does, for long enough that another thread takes it."""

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
                time.sleep(0.0005)
            self.took = time.monotonic() - began
            time.sleep(self.hold)
        finally:
            if self.paced:
                pacer.visit_end(self)


def measured(what: str, measure, good, tries: int = 5) -> tuple:
    """What measure() gives, once good(*it) says so: measured again, on whichever cores are idlest by then, as other
    programs on the machine can spoil any one measure of time. What's wrong with the pacer is wrong every time."""
    seen = []
    for _ in range(tries):
        seen.append(measure())
        if good(*seen[-1]):
            return seen[-1]
        cores = idlest(2)
        for task in os.listdir("/proc/self/task"):
            try:
                os.sched_setaffinity(int(task), cores)
            except OSError:     # it has ended
                pass
    raise AssertionError(f"{what}: {seen}")


def answer(n: int, paced: bool, hold: float = 0.0) -> Request:
    r = Request(n, paced, hold)
    r.start()
    return r


for _ in range(12):
    threading.Thread(target=busy, args=("bg",), daemon=True).start()
threading.Thread(target=busy, args=("for_visitors",), daemon=True).start()
time.sleep(0.3)

# --- a request among busy threads: slow without, quick with
def answered(paced: bool) -> float:
    """How long a request takes, the median of three: one alone may be lucky, or not."""
    took = []
    for _ in range(3):
        r = answer(20, paced)
        r.join()
        took.append(r.took)
    return statistics.median(took)


slow, quick = measured("a request's time without and with", lambda: (answered(False), answered(True)), lambda slow, quick: quick < slow / 3)
assert pacer._calm.is_set() and threading.getprofile() is None, "the hook should be off once no request is answered"
print(f"quick OK: {slow * 1000:.0f} ms without, {quick * 1000:.0f} ms with")

# --- while one is answered: background work goes on, more slowly; work for visitors at full speed
def rates(seconds: float) -> tuple[float, float]:
    """Rounds a second of the background's work, and of the visitors', over the same while."""
    had = dict(done)
    time.sleep(seconds)
    return (done["bg"] - had["bg"]) / seconds, (done["for_visitors"] - had["for_visitors"]) / seconds


def rates_held() -> tuple[float, float, float, float]:
    free = rates(1.0)
    r = answer(1, True, hold=1.5)
    time.sleep(0.2)
    held = rates(1.0)
    r.join()
    return (*free, *held)


free_bg, _, held_bg, _ = measured(      # the visitors' is never held back
    "rounds a second alone (background, for visitors), and while a request is answered", rates_held,
    lambda free_bg, free_fv, held_bg, held_fv: 0 < held_bg < free_bg / 2 and held_fv > free_fv / 2)
assert pacer.STATS["waits"] and pacer.STATS["waited"] > 0, pacer.STATS
print(f"background goes on OK: {free_bg:.0f}/s alone, {held_bg:.0f}/s while a request is answered")

# --- a lock a visitor waits for: its holder isn't held back while it has it (pacer.Lock), as it would be with a plain one
class Told(threading.Event):
    """The pacer's event, noting which threads are held back: whose waits, not how long, as a busy machine changes that."""

    def __init__(self):
        super().__init__()
        self.waited = []

    def wait(self, timeout=None):
        self.waited.append(threading.get_ident())
        return super().wait(timeout)


def held_back(lock) -> tuple[int, int]:
    """How often a background thread is held back, over two periods of a visit each, with lock and once it's let it go."""
    has, begun, times = threading.Event(), threading.Event(), []

    def work() -> None:
        had, until = pacer._calm.waited.count(threading.get_ident()), time.monotonic() + 2 * pacer.PERIOD
        while time.monotonic() < until:
            step({"a": "1", "b": [1]})
        times.append(pacer._calm.waited.count(threading.get_ident()) - had)

    def holder() -> None:
        with lock:
            has.set()
            begun.wait()
            work()
        work()
    th = threading.Thread(target=holder, daemon=True)
    th.start()
    has.wait()
    pacer.visit_begin(lock)
    begun.set()
    th.join()
    pacer.visit_end(lock)
    return times[0], times[1]


was, pacer._calm = pacer._calm, Told()
pacer._calm.set()
pacer.VISIT_COUNTS = 60.0       # however long the machine takes
plain, ours = held_back(threading.Lock()), held_back(pacer.Lock())
assert plain[0] and plain[1] and not ours[0] and ours[1], (plain, ours)
assert not pacer._held, pacer._held
pacer._calm = was
print(f"locks OK: a plain lock's holder held back {plain[0]} times, pacer.Lock's {ours[0]}, and {ours[1]} once it let go")

# --- a request answered for longer than VISIT_COUNTS no longer holds background work back
pacer.VISIT_COUNTS = 0.3


def rates_late() -> tuple[float, float]:
    free = rates(1.0)[0]
    r = answer(1, True, hold=1.6)
    time.sleep(0.5)
    late = rates(1.0)[0]
    r.join()
    return free, late


measured("background rounds a second alone, and late in a long request", rates_late, lambda free, late: late > free / 2)
print("long requests OK")
stop = True
