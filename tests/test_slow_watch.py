#!/usr/bin/env python3
"""What a slow request was doing (server.py's slow_watch()): where in the code its thread was, and which other threads
used the CPU meanwhile, kept with it in the slow requests' log. A stand-in request spins in a function of its own beside a
thread burning CPU; no HTTP. Offline.

    python3 tests/test_slow_watch.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-slowwatch-"))
os.environ["DATA_DIR"] = str(tmp / "data")

import server  # noqa: E402

server.init_db()
server.SLOW_WATCH_AFTER = 0.3
threading.Thread(target=server.slow_watch, daemon=True, name="slow-watch").start()
stop = threading.Event()


def burn():
    while not stop.is_set():
        sum(i * i for i in range(10000))


def the_slow_part(until):
    while time.monotonic() < until:
        sum(i for i in range(1000))


threading.Thread(target=burn, daemon=True, name="burner").start()
key = object()
server._answering[id(key)] = time.monotonic()
server._answering_thread[id(key)] = threading.get_ident()
the_slow_part(time.monotonic() + 2.0)
seen = server._slow_seen.pop(id(key))
server._answering.pop(id(key))
server._answering_thread.pop(id(key))
stop.set()
assert seen["looks"] >= 3, seen
top, n = seen["where"].most_common(1)[0]
assert top.startswith("test_slow_watch.") and n / seen["looks"] > .5, seen     # no frame of backend's: the innermost
assert seen["busy"].get("burner", 0) > .2 and seen["busy"].get("this request", 0) > .2, seen["busy"]
print("looked at OK")

server.note_slow_request("GET", "/api/climbs", 2.0, 200, editing=True, seen=seen)
kept = json.loads(server.SLOW_EDITING.read_text().splitlines()[-1])
assert kept["where"][0][0] == top and {"burner", "this request"} <= {k for k, _ in kept["busy"]}, kept
server.note_slow_request("GET", "/api/climbs", 2.0, 200, editing=True)
assert "where" not in json.loads(server.SLOW_EDITING.read_text().splitlines()[-1]), "none looked at: as before"
print("kept with the slow request OK")

time.sleep(0.6)
assert not server._slow_seen, "answered: forgotten"
print("ALL SLOW WATCH TESTS PASSED")
