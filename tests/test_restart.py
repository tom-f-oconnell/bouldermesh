#!/usr/bin/env python3
"""Restarts as visitors see them: the site can be looked at before the rest of the start is done, changes wait for that,
a failed start ends the process, a stop lets requests being answered finish, and pages from before a deploy still get
their own files. Offline.

    python3 tests/test_restart.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bouldermesh-restart-")
os.environ.pop("EDIT_TOKEN", None)

import server  # noqa: E402


def ask(path: str, data: bytes | None = None, timeout: float = 10):
    """(status, body)."""
    try:
        r = urllib.request.urlopen(urllib.request.Request(BASE + path, data=data), timeout=timeout)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


server.init_db()
with server.db() as con:
    server.links_mod.init(con)
site = server.Site(("127.0.0.1", 0), server.Handler)
BASE = f"http://127.0.0.1:{site.server_address[1]}"
threading.Thread(target=site.serve_forever, daemon=True).start()

# --- while it starts: pages and lists come; changes, and how the jobs stand, wait
server._started.clear()
assert ask("/")[0] == 200 and ask("/api/meshes")[0] == 200
assert json.loads(ask("/api/status")[1])["started"] is False
got: dict[str, tuple] = {}
waits = [threading.Thread(target=lambda p=p, d=d: got.__setitem__(p, ask(p, d))) for p, d in
         (("/api/no-such", b"{}"), ("/api/jobs", None))]
[t.start() for t in waits]
time.sleep(0.5)
assert not got and not server._answering, (got, server._answering)
server._started.set()
[t.join(10) for t in waits]
assert got["/api/jobs"][0] == 200 and got["/api/no-such"][0] == 404, got
server._started.clear()
was, server.START_HOLD = server.START_HOLD, 0.2
code, body = ask("/api/no-such", b"{}")
assert code == 503 and b"still starting" in body, (code, body)
server.START_HOLD = was
server._started.set()

# --- a start that fails ends the process, rather than leaving a site that works on nothing
pid = os.fork()
if pid == 0:
    def fail(_):
        raise RuntimeError("made up")
    sys.stderr = open(os.devnull, "w")
    server._start_work = fail
    server.start_work(site)
    os._exit(0)
assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 1

# --- what reads every mesh comes after the start, and one step that fails leaves the rest
ran: list = []
server._start_work = lambda _: None
server.revive_all = lambda: ran.append(("revive", server._started.is_set())) or 1 / 0
server.carry_sets_existing = lambda: ran.append(("carry", server._started.is_set())) or 0
server.requeue_cut_videos = lambda: ran.append(("cut", server._started.is_set())) or 0
server._started.clear()
server.start_work(site)
assert ran == [("revive", True), ("carry", True), ("cut", True)], ran

# --- a page from before a deploy: its script and styles, which the new page hasn't got
server.page_parts()
old = "app.00000000000000aa.js"
server.keep_assets({old: ("text/javascript; charset=utf-8", b"old", server.gzip.compress(b"old"))})
assert ask(f"/static/{old}") == (200, b"old")
assert ask("/static/app.00000000000000ab.js")[0] == 404
server.keep_assets({f"app.{i:016x}.js": ("", b"", b"") for i in range(1000, 1000 + 2 * server.PAGE_ASSETS_KEPT)})
assert len(list(server.PAGE_ASSETS.iterdir())) == server.PAGE_ASSETS_KEPT

# --- a stop: a request being answered finishes, and new ones are still answered meanwhile
going = threading.Event()


def slow(self):
    if self.path == "/slow":
        going.set()
        time.sleep(1)
    self.send_json({"ok": 1})


server.Handler.do_GET = slow
done: list = []
asker = threading.Thread(target=lambda: done.append(ask("/slow")))
asker.start()
assert going.wait(5)
server._draining = {"now": True}
began = time.monotonic()
stopper = threading.Thread(target=server.stop_when_idle, args=(site,))
stopper.start()
time.sleep(0.2)
assert ask("/quick")[0] == 200
stopper.join(10)
asker.join(10)
assert done and done[0][0] == 200 and 0.5 < time.monotonic() - began < 5, done
assert not server._answering
began = time.monotonic()
server._answering[1] = began
server.finish_requests(0.3)
assert 0.25 < time.monotonic() - began < 2, "one that never ends is waited for only so long"
print("ALL RESTART TESTS PASSED")
sys.stdout.flush()
os._exit(0)
