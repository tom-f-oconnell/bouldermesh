"""Visitors first: while the site answers its visitors, the server's own background threads wait their turn.

On the server's 2 cores, the work a start sets going (dozens of threads going over every mesh) left a viewer's tiles
taking 6-7 s each instead of half a second, for half a minute after a deploy (Dec 6, 2026). It's Python's lock on the
interpreter more than the cores: a request lets it go at every read, write and query, and waits each time to have it
back from whichever busy thread took it.

So, while a request from the site is being answered (for at most VISIT_COUNTS seconds of it, so that a big download
doesn't hold everything up), every other thread waits at its next Python call, but for the last BACKGROUND_SHARE of
each PERIOD, all together: work goes on, more slowly, and a lock a visitor waits for is let go soon. Threads that answer
requests (of any of the server's ports, by socketserver's name for them) never wait, nor the main thread (which takes
connections), nor those that say they work for visitors (for_visitors()).

The wait is a profile function (threading.setprofile_all_threads(), Python 3.12+), put on every thread when a visit
begins with none before it, and off when the last ends. A thread that never waits takes it off itself at once, as does
any once the visits have gone on past VISIT_COUNTS. While it's on, background work runs at about half speed in its
turns, as every call goes through it (Python 3.12, Dec 2026).

    pacer.visit_begin(key); ...; pacer.visit_end(key)     # around each request of the site's
    pacer.for_visitors()                                  # in a thread whose work a visitor waits for
"""
from __future__ import annotations

import os
import sys
import threading
import time

PERIOD = 0.25           # seconds: background threads wait for the first part of each, and run in its last
BACKGROUND_SHARE = 0.15
VISIT_COUNTS = 5.0      # seconds of a request that hold background work back
ENABLED = os.environ.get("PACE_BACKGROUND", "1") == "1" and hasattr(threading, "setprofile_all_threads")

_lock = threading.Lock()
_visits: dict[object, float] = {}       # requests being answered, by key: when they began (time.monotonic())
_busy_until = 0.0                       # until when background threads wait (the youngest visit's VISIT_COUNTS)
_calm = threading.Event()               # set when no visit holds background work back
_calm.set()
_kinds: dict[int, tuple[threading.Thread | None, bool]] = {}     # thread ident: (the thread, whether it waits)
_held: dict[int, int] = {}              # thread ident: how many of Lock() it holds
STATS = {"visits": 0, "waits": 0, "waited": 0.0}     # since the start: requests counted, background waits, their seconds


def for_visitors() -> None:
    """Mark the calling thread as one whose work a visitor waits for: it never waits for visitors."""
    threading.current_thread()._bm_for_visitors = True
    _kinds.pop(threading.get_ident(), None)


class Lock:
    """A threading.Lock whose holder doesn't wait for visitors while it holds it, as a visitor may be waiting for it
    (the database's, taken by every query)."""
    __slots__ = ("_lock",)

    def __init__(self):
        self._lock = threading.Lock()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        got = self._lock.acquire(blocking, timeout)
        if got:
            ident = threading.get_ident()
            _held[ident] = _held.get(ident, 0) + 1
        return got

    def release(self) -> None:
        ident = threading.get_ident()
        n = _held.pop(ident, 0) - 1
        if n > 0:
            _held[ident] = n
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()

    def __enter__(self) -> bool:
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()


def _waits(ident: int) -> bool:
    """Whether the thread ident waits for visitors (worked out once for each thread)."""
    th = threading._active.get(ident)     # noqa: SLF001 - threading.current_thread() would make a dummy for foreign threads
    had = _kinds.get(ident)
    if had is not None and had[0] is th:
        return had[1]
    waits = th is not None and th is not threading.main_thread() and not getattr(th, "_bm_for_visitors", False) \
        and not th.name.endswith("(process_request_thread)")
    _kinds[ident] = (th, waits)
    return waits


def _hook(frame, event, arg):
    if event != "call" and event != "c_call":
        return
    now = time.monotonic()
    if now >= _busy_until or not _waits(threading.get_ident()):
        sys.setprofile(None)    # this thread's own: it needn't ask again until a visit puts the hook back
        return
    phase = now % PERIOD
    turn = PERIOD * (1 - BACKGROUND_SHARE)
    if phase < turn and not _held.get(threading.get_ident()):
        _calm.wait(min(turn - phase, _busy_until - now))
        STATS["waits"] += 1
        STATS["waited"] += time.monotonic() - now


def _settle(now: float, began: bool) -> None:
    """Under _lock: _busy_until and _calm from the visits, and the hook on every thread if a visit began with none
    holding work back before it, or off if none's left."""
    global _busy_until
    was = _busy_until > now
    _busy_until = max((t + VISIT_COUNTS for t in _visits.values()), default=0.0)
    if _busy_until > now:
        _calm.clear()
        if began and not was:
            threading.setprofile_all_threads(_hook)
    else:
        _calm.set()
        if not _visits:
            threading.setprofile_all_threads(None)


def visit_begin(key: object) -> None:
    """A request of the site's is being answered (key: anything that names it, till visit_end())."""
    if not ENABLED:
        return
    sys.setprofile(None)    # a request's thread never waits (it may have been given the hook between its requests)
    with _lock:
        now = time.monotonic()
        _visits[key] = now
        STATS["visits"] += 1
        _settle(now, True)


def visit_end(key: object) -> None:
    """The request visit_begin(key) told of is answered."""
    if not ENABLED:
        return
    with _lock:
        if _visits.pop(key, None) is not None:
            _settle(time.monotonic(), False)
