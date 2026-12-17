#!/usr/bin/env python3
"""Volunteers fetching YouTube videos: the broker's queue, limits and rests; the volunteer script against it, with a
stand-in for yt-dlp; the video cache, and a harvest asking volunteers for what YouTube refused; and the whole way
through the server, from the admin page's buttons to a project harvested again. Offline; needs ffmpeg for the videos.

    python3 tests/test_volunteers.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="bouldermesh-volunteers-"))
os.environ["DATA_DIR"] = str(TMP / "data")      # before the climbs package reads it
sys.path.insert(0, str(ROOT / "backend"))
import volunteers  # noqa: E402
from climbs import harvest, youtube  # noqa: E402
from climbs.common import Climb, Media  # noqa: E402

SCRIPT = ROOT / "volunteer" / "bouldermesh_volunteer.py"
SCRIPT_VERSION = int(re.search(r"^VERSION = (\d+)", SCRIPT.read_text(), re.M)[1])
FAKE_YTDLP = '''#!/usr/bin/env python3
import json, os, shutil, sys
args = sys.argv[1:]
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
url = args[-1]
vid = url.rsplit("=", 1)[-1]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(" ".join(args) + "\\n")
if url.startswith("ytsearch"):
    print(json.dumps({"entries": [{"id": "sssssssssss", "title": "Relic V9 Joshua Tree", "duration": 90.0, "channel": "a climber",
                                   "channel_id": "UC" + "b" * 22, "url": "https://www.youtube.com/watch?v=sssssssssss", "extra": "x"}]}))
    sys.exit(0)
if "/channel/" in url:
    print(json.dumps({"channel": "a climber", "description": "I'm 6 ft tall"})); sys.exit(0)
if vid.startswith("refused"):
    sys.stderr.write("ERROR: [youtube] " + vid + ": Sign in to confirm you\\u2019re not a bot. This helps protect our community.\\n"); sys.exit(1)
if vid.startswith("slow"):
    import time; time.sleep(30)
if vid.startswith("private"):
    sys.stderr.write("ERROR: [youtube] " + vid + ": Private video. Sign in if you've been granted access to this video\\n"); sys.exit(1)
if vid.startswith("unavail"):
    sys.stderr.write("ERROR: [youtube] " + vid + ": This video is unavailable\\n"); sys.exit(1)
if vid.startswith("degraded"):
    sys.stderr.write("WARNING: [youtube] " + vid + ": nsig extraction failed: Some formats may be missing\\n"
                     "ERROR: [youtube] " + vid + ": Requested format is not available\\n"); sys.exit(1)
if vid.startswith("forbidden"):
    sys.stderr.write("ERROR: unable to download video data: HTTP Error 403: Forbidden\\n"); sys.exit(1)
if vid.startswith("warned"):
    sys.stderr.write("WARNING: [youtube] " + vid + ": Some web client https formats have been skipped as they are missing a url. "
                     "YouTube is forcing SABR streaming for this client.\\n")
info = {"id": vid, "title": "Relic V9 Joshua Tree", "uploader": "a climber", "duration": 4.0, "description": "I'm 180 cm tall",
        "webpage_url": url, "width": 1920, "height": 1080,
        "formats": [{"url": "https://rr1---sn.googlevideo.com/videoplayback?ip=203.0.113.9"},
                    {"format_id": "137", "vcodec": "avc1.640028", "height": 1080, "width": 1920, "fps": 30, "filesize": 123456, "url": "https://rr1---sn.googlevideo.com/videoplayback?ip=203.0.113.9"},
                    {"format_id": "313", "vcodec": "vp09.00.50.08", "height": 2160, "width": 3840, "fps": 29.97, "filesize_approx": 999999.5},
                    {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2"}, {"format_id": "sb0", "vcodec": "none", "height": 27, "width": 48}]}
if "-J" in args:
    print(json.dumps(info)); sys.exit(0)
out = args[args.index("-o") + 1]
shutil.copy(os.environ["FAKE_VIDEO"], out.replace("%(ext)s", "mp4"))
json.dump(info, open(out.replace("%(ext)s", "info.json"), "w"))
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(url: str, body=None, token: str | None = None, method: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get("Content-Type", "").startswith("application/json") else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def due(home: Path) -> None:
    """A volunteer's next video due now, as if its share of the hour had passed since its last (pacing() checks that
    spacing): so that each run of the script here needn't wait minutes."""
    f = home / "state.json"
    if f.exists():
        f.write_text(json.dumps({**json.loads(f.read_text()), "video_gap": 0}))


def make_video(path: Path, seconds: int = 4) -> Path:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=320x240:rate=10",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


# --- the broker on its own ---------------------------------------------------------------------------------------
def broker_alone() -> None:
    got, ready = [], []
    b = volunteers.Broker(TMP / "b1" / "v.sqlite", TMP / "b1" / "files", lambda t, p, i: got.append((t, p, i)),
                          lambda purpose, ref: ready.append((purpose, ref)), probe=lambda p: 4.0)
    assert not b.any() and not b.want("video", "not-an-id", "harvest", "p1")
    v = b.add("Alice", per_hour=3)
    assert v["token"].startswith("bmv_") and b.any()
    alice = b.volunteer(v["token"])
    assert alice and alice["per_hour"] == 3 and b.volunteer("bmv_wrong") is None
    bob = b.volunteer(b.add("Bob", per_hour=99, per_day=999)["token"])
    assert (bob["per_hour"], bob["per_day"]) == (volunteers.PER_HOUR, volunteers.PER_DAY), "capped"
    carol = b.volunteer(b.add("Carol")["token"])
    assert (carol["per_hour"], carol["per_day"]) == (None, None), "none chosen: the site's, whatever they become"
    # set later, and back to the site's; the list shows what applies, within the site's
    assert b.set_limits(carol["id"], 4, "")["per_hour"] == 4 and b.get(carol["id"])["per_day"] is None
    rules_now = {"per_hour": 9, "per_day": 150}
    b.rules = lambda: rules_now
    c = next(x for x in b.state()["volunteers"] if x["name"] == "Carol")
    assert (c["per_hour"], c["per_day"], c["own_per_hour"], c["own_per_day"]) == (4, 150, 4, None), c
    assert (b.set_limits(carol["id"], None, None)["per_hour"], b.set_limits("nope", 1, 1)) == (None, None)
    c = next(x for x in b.state()["volunteers"] if x["name"] == "Carol")
    assert (c["per_hour"], c["per_day"], c["own_per_hour"]) == (9, 150, None), c
    b.rules = lambda: volunteers.RULES
    # what its script asks for: lower limits its volunteer chose, or an old script's own
    for client, asked, chose, day in (("script 9, yt-dlp 2099.01.01", 100, False, 100), ("script 10, yt-dlp 2099.01.01", 100, True, 100),
                                      ("script 10, yt-dlp 2099.01.01", 200, False, 200), ("script 10, yt-dlp 2099.01.01", 50, True, 50)):
        b.work(b.get(carol["id"]), "198.51.100.7", client, 15, asked, kinds=["video"])
        c = next(x for x in b.state()["volunteers"] if x["name"] == "Carol")
        assert (c["script_per_day"], c["script_chose"], c["per_day"]) == (asked, chose, day), (client, asked, c)
    b.q("DELETE FROM given WHERE ip='198.51.100.7'")

    assert b.work(alice, "198.51.100.1")["why"] == "nothing wanted now"
    old = TMP / "b0" / "v.sqlite"
    old.parent.mkdir()
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE volunteers(id TEXT PRIMARY KEY, name TEXT, token_hash TEXT UNIQUE, created REAL, revoked REAL, "
                "last_seen REAL, last_ip TEXT, client TEXT, per_hour INTEGER, per_day INTEGER, refused_until REAL, "
                "refusal_level INTEGER DEFAULT -1, done INTEGER DEFAULT 0)")
    con.executemany("INSERT INTO volunteers(id, name, per_hour, per_day) VALUES(?,?,?,?)", [("v1", "given", 15, 100), ("v2", "chosen", 5, 60)])
    con.commit()
    con.close()
    b0 = volunteers.Broker(old, TMP / "b0" / "files", lambda *a: None, lambda *a: None)
    assert [(r["per_hour"], r["per_day"]) for r in b0.q("SELECT * FROM volunteers ORDER BY id")] == [(None, None), (5, 60)]
    b0.set_limits("v1", 15, 100)
    b0 = volunteers.Broker(old, TMP / "b0" / "files", lambda *a: None, lambda *a: None)
    assert (b0.get("v1")["per_hour"], b0.get("v1")["per_day"]) == (15, 100), "chosen since: kept"
    for vid, ref in (("aaaaaaaaaaa", "p1"), ("bbbbbbbbbbb", "p1"), ("ccccccccccc", "p2")):
        assert b.want("video", vid, "harvest", ref)
    assert b.want("video", "aaaaaaaaaaa", "beta", "m1"), "a second purpose for the same video"
    assert len(b.q("SELECT * FROM tasks")) == 3

    t = b.work(alice, "198.51.100.1")["task"]
    assert t["video_id"] == "aaaaaaaaaaa" and t["format"] == volunteers.VIDEO_FORMAT
    assert b.work(alice, "198.51.100.1")["task"]["id"] == t["id"], "one at a time: what it has, again"
    try:
        b.part(alice, t["id"], 5, 10, "mp4", b"x")
        raise AssertionError("not where it's got to")
    except volunteers.OffsetError as e:
        assert e.have == 0
    for bad in ((0, 10, "exe", b"x"), (0, 2 * volunteers.MAX_VIDEO, "exe", b"x"), (0, 3, "mp4", b"toolong")):
        try:
            b.part(alice, t["id"], *bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    # one too large to take fails for good, as it's the same from everyone: not given again, nor asked for again
    said: list = []
    big = volunteers.Broker(TMP / "b4" / "v.sqlite", TMP / "b4" / "files", lambda *x: None, lambda purpose, ref: said.append(ref), probe=lambda p: 4.0)
    dave = big.volunteer(big.add("Dave")["token"])
    assert big.want("video", "ddddddddddd", "harvest", "p9")
    large = big.work(dave, "198.51.100.9")["task"]
    try:
        big.part(dave, large["id"], 0, volunteers.MAX_VIDEO + 2**20, "mp4", b"x")
        raise AssertionError("too large")
    except ValueError as e:
        assert "too large" in str(e)
    row = big.q("SELECT * FROM tasks WHERE id=?", large["id"], one=True)
    assert row["state"] == "failed" and "601 MB" in row["error"], row
    assert not big.work(dave, "198.51.100.9").get("task") and not big.want("video", "ddddddddddd", "harvest", "p9")
    assert big.q("SELECT applied FROM wants", one=True)["applied"] == 1 and not said, "what wanted it no longer waits"
    # one that failed as too big before the format took a smaller size that fits is asked for again; one since isn't
    for vid, at in (("ggggggggggg", volunteers.SMALLER_SINCE - 86400), ("hhhhhhhhhhh", volunteers.SMALLER_SINCE + 60)):
        big.q("INSERT INTO tasks(id,kind,video_id,state,created,error,finished) VALUES(?,?,?,'failed',?,?,?)", vid, "video", vid, at,
              "larger than max-filesize", max(at, time.time() - 86400))
    big.q("UPDATE tasks SET finished=? WHERE id='ggggggggggg'", volunteers.SMALLER_SINCE - 86400)
    assert big.want("video", "ggggggggggg", "harvest", "p9") and not big.want("video", "hhhhhhhhhhh", "harvest", "p9")
    assert b.part(alice, t["id"], 0, 10, "mp4", b"01234") == 5 and b.received(alice, t["id"]) == 5
    try:
        b.finish(alice, t["id"], {"status": "ok", "info": {}})
        raise AssertionError("not all of it")
    except ValueError:
        pass
    assert b.part(alice, t["id"], 5, 10, "mp4", b"56789") == 10
    assert b.finish(alice, t["id"], {"status": "ok", "info": {"duration": 4, "title": "x" * 1000, "formats": ["ip=1"]}})["ok"]
    task, path, info = got[0]
    assert task["video_id"] == "aaaaaaaaaaa" and path.name.endswith(".mp4") and set(info) <= set(volunteers.DETAILS) | {"url", "duration", "sizes", "came"}
    assert info["url"] == "https://www.youtube.com/watch?v=aaaaaaaaaaa" and len(info["title"]) == 500
    assert ready == [("beta", "m1")], "p1 still wants bbbbbbbbbbb; m1 wanted only this"
    try:
        b.part(alice, t["id"], 0, 10, "mp4", b"x")
        raise AssertionError("done: not Alice's any more")
    except LookupError:
        pass

    # a refusal: Alice rests an hour, and the video goes back for someone else
    t = b.work(alice, "198.51.100.1")["task"]
    assert b.finish(alice, t["id"], {"status": "refused", "error": "not a bot"})["rest_until"] > time.time() + 3500
    alice = b.volunteer(v["token"])
    assert b.work(alice, "198.51.100.1")["why"].startswith("YouTube refused")
    bob = b.volunteer(b.add("Bob2")["token"])
    t2 = b.work(bob, "198.51.100.2")["task"]
    assert t2["id"] == t["id"], "the refused one, to the next volunteer"
    assert b.finish(bob, t2["id"], {"status": "failed", "error": "Private video", "permanent": True})["ok"]
    assert ready == [("beta", "m1"), ("harvest", "p1")], "p1: one came, one failed for good"
    assert not b.want("video", "bbbbbbbbbbb", "harvest", "p1"), "failed for good: not asked for again"
    t3 = b.work(bob, "198.51.100.2")["task"]
    assert b.finish(bob, t3["id"], {"status": "released"})["ok"] and b.work(bob, "198.51.100.2")["task"]["id"] == t3["id"]
    b.finish(bob, t3["id"], {"status": "failed", "error": "network"})
    assert b.q("SELECT state, tries FROM tasks WHERE id=?", t3["id"], one=True) == {"state": "queued", "tries": 1}, "might pass"

    # limits: Alice's 3 an hour are spent (1 done, 1 refused, plus this); and her address's, for anyone there
    b.q("UPDATE volunteers SET refused_until=NULL")
    alice = b.volunteer(v["token"])
    b.want("video", "ddddddddddd", "harvest", "p3")
    b.want("video", "eeeeeeeeeee", "harvest", "p3")
    assert "task" in b.work(alice, "198.51.100.1")
    b.finish(alice, b.work(alice, "198.51.100.1")["task"]["id"], {"status": "released"})
    w = b.work(alice, "198.51.100.1")
    assert "an hour is the most for you" in w["why"] and 3500 < w["wait"] < 3700, w
    carol = b.volunteer(b.add("Carol2", per_hour=2)["token"])
    assert "your address" in b.work(carol, "198.51.100.1")["why"]
    assert "task" in b.work(carol, "198.51.100.9")
    # searches and channels' pages have their own allowance: Alice, out of videos, still searches
    every = list(volunteers.KEYS)
    w = b.work(alice, "198.51.100.1", kinds=["video", "details"])
    assert "3 videos an hour is the most for you" in w["why"] and w["wait"] > 3500, w
    w = b.work(alice, "198.51.100.1", kinds=every)
    assert "videos an hour" in w["why"] and w["wait"] <= volunteers.IDLE_WAIT, "searches may come meanwhile: asks again soon"
    b.want("search", "Relic V9 Joshua Tree", "harvest", "p3")
    t = b.work(alice, "198.51.100.1", kinds=every)["task"]
    assert t["kind"] == "search" and b.finish(alice, t["id"], {"status": "ok", "results": []})["ok"]
    w = b.work(alice, "198.51.100.1", kinds=every)
    assert "videos an hour" in w["why"] and w["wait"] <= volunteers.IDLE_WAIT, "searches may come meanwhile: asks again soon"
    assert "nothing wanted" in b.work(alice, "198.51.100.1", kinds=["search", "channel"])["why"]
    now = time.time()
    for i in range(volunteers.PAGES_PER_HOUR - 1):
        b.q("INSERT INTO given(volunteer, ip, at, kind) VALUES(?,?,?,?)", alice["id"], "198.51.100.1", now - 600 - i, "channel")
    b.want("search", "Pope's Crack Joshua Tree", "harvest", "p3")
    w = b.work(alice, "198.51.100.1", kinds=every)
    assert f"{volunteers.PAGES_PER_HOUR} searches an hour is the most for you" in w["why"] and 2900 < w["wait"] < 3100, "the sooner of the two"
    assert b.state()["volunteers"][0]["pages_last_hour"] == volunteers.PAGES_PER_HOUR
    b.q("DELETE FROM given WHERE kind IN ('search','channel')")
    b.q("DELETE FROM tasks WHERE kind='search'")

    # work given out that never came back goes to someone else; revoking hands back what it had
    b.q("UPDATE tasks SET touched=?, assigned=? WHERE state='assigned'", time.time() - 7200, time.time() - 7200)
    b.requeue_stale()
    assert not b.q("SELECT 1 FROM tasks WHERE state='assigned'")
    t = b.work(carol, "198.51.100.9")["task"]
    b.revoke(carol["id"])
    assert b.q("SELECT state FROM tasks WHERE id=?", t["id"], one=True)["state"] == "queued"
    st = b.state()
    assert {x["name"]: x["status"] for x in st["volunteers"]}["Carol2"] == "revoked" and st["counts"]["done_video"] == 1, st
    # searches and channels: by their words and id, and only to a script that says it does them
    assert not b.want("search", "x\nrm -rf /", "harvest", "p9") and not b.want("channel", "not-a-channel", "channel", "x")
    b.q("UPDATE tasks SET state='cancelled' WHERE state IN ('queued','assigned')")
    assert b.want("search", "Relic V9 Joshua Tree", "harvest", "p9") and b.pending("harvest", "p9") == 1
    dave = b.volunteer(b.add("Dave")["token"])
    kinds = ["video", "details", "search", "channel"]
    assert b.work(dave, "203.0.113.20")["why"] == "nothing wanted now", "an old script gets no searches"
    t = b.work(dave, "203.0.113.20", kinds=kinds)["task"]
    assert t == {"id": t["id"], "kind": "search", "query": "Relic V9 Joshua Tree", "max_results": volunteers.SEARCH_RESULTS}, t
    b.finish(dave, t["id"], {"status": "ok", "results": [{"id": "rrrrrrrrrrr", "title": "Relic V9", "duration": 60, "url": "https://x.example"},
                                                          {"id": "../../etc"}, "nonsense"]})
    task, path, info = got[-1]
    assert task["kind"] == "search" and path is None and info["query"] == "Relic V9 Joshua Tree", info
    assert info["results"] == [{"id": "rrrrrrrrrrr", "title": "Relic V9", "description": None, "duration": 60, "channel": None,
                                "channel_id": None, "uploader": None}], "only results with a video's id, and no addresses"
    assert ready[-1] == ("harvest", "p9") and b.pending("harvest", "p9") == 0
    cid = "UC" + "a" * 22
    assert b.want("channel", cid, "channel", cid)
    t = b.work(dave, "203.0.113.20", kinds=kinds)["task"]
    assert t == {"id": t["id"], "kind": "channel", "channel_id": cid}, t
    b.finish(dave, t["id"], {"status": "ok", "info": {"name": "A climber", "description": "I'm 180 cm tall", "url": "https://x.example"}})
    assert got[-1][2] == {"channel_id": cid, "url": f"https://www.youtube.com/channel/{cid}", "name": "A climber",
                          "description": "I'm 180 cm tall"}, got[-1]
    b.want("video", "fffffffffff", "harvest", "p10")
    assert b.cancel() >= 1 and not b.q("SELECT 1 FROM tasks WHERE state='queued'")
    # what won't come however often it's asked fails at once, though a script before 7 didn't say so; "try again
    # later" (a refusal, as the script takes it) might pass
    for vid, error, state in (("ggggggggggg", "ERROR: [youtube] ggggggggggg: This video is unavailable", "failed"),
                              ("hhhhhhhhhhh", "ERROR: [youtube] hhhhhhhhhhh: Video unavailable. This content isn't available, "
                                              "try again later.", "queued")):
        b.want("video", vid, "harvest", "p11")
        t = b.work(dave, "203.0.113.20", kinds=kinds)["task"]
        b.finish(dave, t["id"], {"status": "failed", "error": error})
        assert b.q("SELECT state, tries FROM tasks WHERE id=?", t["id"], one=True) == {"state": state, "tries": 1}, vid
    b.cancel()
    # what came when ready() said not now (a harvest still running) is kept, and resettle() gives it again, once nothing
    # more is coming for it
    answers = [False]
    real_ready, b.ready = b.ready, lambda purpose, ref: (ready.append((purpose, ref)), answers.pop(0) if answers else None)[1]
    b.want("search", "Bishop Boulder V0", "harvest", "p12")
    t = b.work(dave, "203.0.113.20", kinds=kinds)["task"]
    b.finish(dave, t["id"], {"status": "ok", "results": []})
    assert ready[-1] == ("harvest", "p12") and not answers
    assert [t["id"] for t in b.untaken_tasks("harvest", ["p12"], 0)] == [t["id"]], "came, not taken: still to wait for"
    b.want("search", "Bishop Boulder V1", "harvest", "p12")
    assert not b.resettle("harvest", "p12"), "something more is coming"
    b.cancel()
    n = len(ready)
    assert b.resettle("harvest", "p12") and ready[n:] == [("harvest", "p12")], ready
    assert not b.resettle("harvest", "p12"), "given once"
    assert not b.untaken_tasks("harvest", ["p12"], 0), "taken once given again"
    b.ready = real_ready
    print("broker OK")


# --- the script against the broker --------------------------------------------------------------------------------
def script_and_broker() -> None:
    video = make_video(TMP / "fake.mp4")
    fake = TMP / "fake-yt-dlp"
    fake.write_text(FAKE_YTDLP)
    fake.chmod(0o755)
    got, ready = [], []
    b = volunteers.Broker(TMP / "b2" / "v.sqlite", TMP / "b2" / "files",
                          lambda t, p, i: got.append((t["video_id"], p.read_bytes() if p else None, i)),
                          lambda purpose, ref: ready.append((purpose, ref)))
    port = free_port()
    httpd = volunteers.serve(b, "127.0.0.1", port, log=lambda line: None)
    base = f"http://127.0.0.1:{port}"
    token = b.add("tester")["token"]
    env = {**os.environ, "FAKE_VIDEO": str(video), "FAKE_LOG": str(TMP / "fake.log")}

    def volunteer(*extra) -> str:
        due(TMP / "home")
        r = subprocess.run([sys.executable, str(SCRIPT), "--server", base, "--token", token, "--agree", "--once",
                            "--yt-dlp", str(fake), "--home", str(TMP / "home"), *extra], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    try:
        st, page = call(base + "/volunteer/")
        assert st == 200 and b"bouldermesh_volunteer.py" in page
        assert b"Help compute meshes" in page and b"/worker/bouldermesh_worker.py" in page, "both ways to help, on one page"
        assert b'data-show="data">Data collection' in page and b"releases/download/android-latest/bouldermesh.apk" in page and b"{android_apk}" not in page \
            and b">Help collect videos<" not in page.split(b"<section")[0]
        # the compute helper: what it does, from HELPER_JOBS, which says each kind of job the worker script takes without a GPU
        worker_cpu = re.search(r'^CPU_TASKS = \(([^)]*)\)', (ROOT / "worker" / "bouldermesh_worker.py").read_text(), re.M)[1]
        assert set(volunteers.HELPER_JOBS) == set(re.findall(r'"(\w+)"', worker_cpu)), "the page says what a CPU-only worker does"
        assert b'(NVIDIA GPU or Apple Silicon Mac)</span>' in page and b'(any computer; CPU only)</span>' in page
        assert volunteers.html.escape("; ".join(volunteers.HELPER_JOBS.values())).encode() in page and b"{helper" not in page
        assert all(f'data-os="{os}"'.encode() in page for os in ("linux", "mac", "windows")), "a tab for each system"
        fetched_by = []
        b.downloaded = fetched_by.append
        req = urllib.request.Request(base + "/volunteer/bouldermesh_volunteer.py", headers={"User-Agent": "curl/8.5.0", "X-Real-IP": "203.0.113.50",
                                                                                          "CF-IPCity": "Pasadena", "CF-IPCountry": "US", "Cookie": "x"})
        with urllib.request.urlopen(req) as r:
            assert r.read() == SCRIPT.read_bytes()
        assert fetched_by == [{"ip": "203.0.113.50", "ua": "curl/8.5.0", "headers": {"cf-ipcity": "Pasadena", "cf-ipcountry": "US"}}], fetched_by
        st, script = call(base + "/volunteer/bouldermesh_volunteer.py")
        assert st == 200 and script == SCRIPT.read_bytes()
        st, page = call(base + "/volunteer/leaderboard")
        assert st == 200 and b'<a class="home" href="/">boulderme.sh</a> leaderboard</h1>' in page and b'href="/volunteer/">Volunteer</a>' in page
        assert b'href="/volunteer/leaderboard"' in call(base + "/volunteer/")[1]
        assert call(base + "/volunteer/api/work", {"version": 1})[0] == 401
        assert call(base + "/volunteer/api/work", {"version": 0}, token)[0] == 426, "too old a script"
        assert call(base + "/api/status")[0] == 404, "only /volunteer/"

        assert "nothing to do" in volunteer()
        b.want("video", "vvvvvvvvvvv", "harvest", "p1")
        b.want("details", "ddddddddddd", "details", "https://youtu.be/ddddddddddd")
        out = volunteer()
        assert "sent" in out, out
        vid, data, info = got[0]
        assert vid == "vvvvvvvvvvv" and data == video.read_bytes() and info["uploader"] == "a climber", info
        assert "formats" not in info and "203.0.113.9" not in json.dumps(info), "nothing of the volunteer's own"
        assert ready == [("harvest", "p1")]
        # with it, the sizes YouTube has the video at (scripts from 18): the pictures' only, with no address of yt-dlp's
        assert b.sizes("vvvvvvvvvvv") == [{"height": 2160, "width": 3840, "fps": 30, "bytes": 999999, "codec": "vp09"},
                                          {"height": 1080, "width": 1920, "fps": 30, "bytes": 123456, "codec": "avc1"}], b.sizes("vvvvvvvvvvv")
        kept = json.loads(b.q("SELECT info FROM tasks WHERE kind='video' AND video_id='vvvvvvvvvvv'", one=True)["info"])
        assert kept["came"] == [1920, 1080] and "203.0.113.9" not in json.dumps(kept) and volunteers.would_come(kept["sizes"], full=True) == 2160
        assert b.sizes("ddddddddddd") is None
        cmd = (TMP / "fake.log").read_text().splitlines()[-1]
        assert "--sleep-requests 0.75" in cmd and volunteers.VIDEO_FORMAT in cmd and cmd.endswith("https://www.youtube.com/watch?v=vvvvvvvvvvv")

        conf = json.loads((TMP / "home" / "config.json").read_text())
        assert conf["token"] == token and oct((TMP / "home" / "config.json").stat().st_mode)[-3:] == "600"
        state = json.loads((TMP / "home" / "state.json").read_text())
        assert 0.9 * 240 <= state["video_gap"] <= 1.25 * 240, "the next video an hour's share after this one, at 15 an hour"
        due(TMP / "home")
        r = subprocess.run([sys.executable, str(SCRIPT), "--once", "--yt-dlp", str(fake), "--home", str(TMP / "home")],
                           env=env, capture_output=True, text=True, timeout=120)    # remembered, and the gap kept
        assert r.returncode == 0 and "sent" in r.stdout and got[1][0] == "ddddddddddd" and got[1][1] is None, r.stdout + r.stderr
        state = json.loads((TMP / "home" / "state.json").read_text())
        gaps = sorted(state["fetched"])
        assert gaps[1] - gaps[0] >= 8 and not state["paged"], "8-15 s between fetches, and details count as videos"
        # a video's sizes: said with its details, and asked for alone of a script that says them
        assert b.sizes("ddddddddddd")[0]["height"] == 2160 and b.want("sizes", "zzzzzzzzzzz", "dev", "ask-1")
        out = volunteer()
        assert "fetching the sizes of https://www.youtube.com/watch?v=zzzzzzzzzzz" in out and b.sizes("zzzzzzzzzzz")[0]["height"] == 2160, out
        assert "--skip-download" in (TMP / "fake.log").read_text().splitlines()[-1] and len(json.loads((TMP / "home" / "state.json").read_text())["fetched"]) == 3

        # a search, and a channel's description: only words and an id from the server, counted apart from videos
        b.want("search", "Relic V9 Joshua Tree", "harvest", "p4")
        out = volunteer()
        assert "sent 1 result(s)" in out, out
        assert (TMP / "fake.log").read_text().splitlines()[-1].endswith("--flat-playlist ytsearch15:Relic V9 Joshua Tree")
        assert got[-1][2]["results"][0]["id"] == "sssssssssss" and "extra" not in got[-1][2]["results"][0] and ready[-1] == ("harvest", "p4")
        b.want("channel", "UC" + "b" * 22, "channel", "UC" + "b" * 22)
        out = volunteer()
        assert "sent" in out and got[-1][2]["description"] == "I'm 6 ft tall", out
        assert (TMP / "fake.log").read_text().splitlines()[-1].endswith("https://www.youtube.com/channel/UC" + "b" * 22)
        state = json.loads((TMP / "home" / "state.json").read_text())
        assert len(state["paged"]) == 2 and len(state["fetched"]) == 3, state
        assert [r["kind"] for r in b.q("SELECT kind FROM given ORDER BY at")][-5:] == ["video", "details", "sizes", "search", "channel"]

        # a trial (version 14): the server's choice of yt-dlp's clients, for videos (not searches), said with each result
        vid_id = b.q("SELECT id FROM volunteers", one=True)["id"]
        volunteers.TRIALS["mweb"] = {"what": "a trial for this test", "player_client": "mweb"}  # none now (Nov 18)
        b.set_trial(vid_id, "mweb")
        b.want("search", "Relic V10 Joshua Tree", "harvest", "p5")
        out = volunteer()
        assert "in the server's mweb trial: player_client mweb" in out, out
        assert "player_client" not in (TMP / "fake.log").read_text().splitlines()[-1], "not for a search"
        b.want("video", "trialvvvvvv", "harvest", "p5")
        out = volunteer()
        assert "sent" in out and "--extractor-args youtube:player_client=mweb" in (TMP / "fake.log").read_text().splitlines()[-1], out
        assert b.q("SELECT trial FROM youtube_log ORDER BY at DESC LIMIT 1", one=True)["trial"] == "mweb"
        assert any(r["trial"] == "mweb" for r in b.youtube_log()["by_version"]) and b.state()["trials"]["mweb"]
        b.set_trial(vid_id, None)
        del volunteers.TRIALS["mweb"]
        assert b.q("SELECT trial FROM volunteers", one=True)["trial"] is None
        try:
            b.set_trial(vid_id, "no-such")
            raise AssertionError("an unknown trial")
        except ValueError:
            pass
        b.q("DELETE FROM tasks WHERE id IN (SELECT task FROM wants WHERE ref='p5')")     # out of the counts below
        state = json.loads((TMP / "home" / "state.json").read_text())
        (TMP / "home" / "state.json").write_text(json.dumps({**state, "fetched": [], "paged": []}))

        b.want("video", "refused0000", "harvest", "p2")
        assert "YouTube refused: resting 1 h" in volunteer()
        assert b.q("SELECT refused_until FROM volunteers", one=True)["refused_until"] > time.time() + 3500
        assert json.loads((TMP / "home" / "state.json").read_text())["rest_until"] > time.time() + 3500, "and it rests itself"

        # stopped partway (a kill, as by pkill): what it had goes back for someone else
        b.q("UPDATE volunteers SET refused_until=NULL")
        b.want("video", "slow0000000", "harvest", "p3")
        proc = subprocess.Popen([sys.executable, str(SCRIPT), "--server", base, "--token", token, "--agree", "--yt-dlp", str(fake),
                                 "--home", str(TMP / "home3")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            if "slow0000000" in (TMP / "fake.log").read_text():     # yt-dlp has started on it
                break
            time.sleep(0.1)
        proc.terminate()
        out = proc.communicate(timeout=30)[0]
        assert "stopped" in out and b.q("SELECT state, volunteer FROM tasks WHERE video_id='slow0000000'", one=True) == \
            {"state": "queued", "volunteer": None}, out
        b.q("DELETE FROM tasks WHERE state='queued'")
        b.q("UPDATE volunteers SET refused_until=NULL")    # the run just stopped may have been refused again first
        state = json.loads((TMP / "home" / "state.json").read_text())   # the refusal above left it resting, here too
        (TMP / "home" / "state.json").write_text(json.dumps({**state, "rest_until": 0, "fetched": []}))
        # how YouTube treats it, as the script says with each result: a warning when it worked, degraded, throttled
        health = lambda: b.q("SELECT health, health_detail, yt_dlp, rest_why FROM volunteers", one=True)  # noqa: E731
        b.want("video", "warnedaaaaa", "harvest", "p4")
        out = volunteer()
        assert "YouTube warning: [youtube] warnedaaaaa: Some web client" in out and "sent" in out, out
        assert health()["health"] == "ok" and health()["health_detail"].startswith("yt-dlp warned:") and health()["yt_dlp"] == "2099.01.01"
        b.want("video", "degradedaaa", "harvest", "p4")
        out = volunteer()
        assert "YouTube degraded: [youtube] degradedaaa: nsig extraction failed" in out, out
        assert health()["health"] == "degraded" and "Some formats may be missing" in health()["health_detail"]
        b.q("DELETE FROM tasks WHERE state='queued'")     # it's asked for again, as it may pass: not here
        b.want("video", "forbiddenaa", "harvest", "p4")
        out = volunteer()
        assert "resting 1 h" in out and health()["health"] == "throttled" and health()["rest_why"] == "throttled", out
        assert "throttling" in call(base + "/volunteer/api/work", {"version": 5}, token)[1]["why"]
        b.q("UPDATE volunteers SET refused_until=NULL")
        # a video YouTube says is unavailable: the script says it won't ever come (with the server's own check off here)
        real_for_good, volunteers.FOR_GOOD = volunteers.FOR_GOOD, re.compile(r"(?!)")
        state = json.loads((TMP / "home" / "state.json").read_text())     # the throttling just above left it resting
        (TMP / "home" / "state.json").write_text(json.dumps({**state, "rest_until": 0, "fetched": []}))
        b.q("DELETE FROM tasks WHERE state='queued'")     # the throttled one, asked for again
        try:
            b.want("video", "unavailable", "harvest", "p4")
            out = volunteer()
            assert "This video is unavailable" in out, out
            assert b.q("SELECT state, tries FROM tasks WHERE video_id='unavailable'", one=True) == {"state": "failed", "tries": 1}
        finally:
            volunteers.FOR_GOOD = real_for_good
        # joining and leaving (presence.py): each run above said goodbye as it stopped, and a wait keeps in touch
        row = b.q("SELECT active_at, bye_at FROM volunteers", one=True)
        assert row["bye_at"] and row["active_at"] - row["bye_at"] < 5, row     # since, only the ask for work just above
        assert call(base + "/volunteer/api/alive", {"version": SCRIPT_VERSION}, token)[0] == 200
        b.q("UPDATE volunteers SET client=?", f"script {SCRIPT_VERSION}, yt-dlp 2099.01.01")
        assert b.q("SELECT active_at FROM volunteers", one=True)["active_at"] > row["bye_at"]
        came = []
        b.came_went = lambda v, state, why: came.append((v["name"], state, why))
        b.q("UPDATE volunteers SET told='gone', told_at=NULL")
        b.presence()
        b.presence()
        assert came == [("tester", "here", "")], came
        b.q("UPDATE volunteers SET active_at=?, bye_at=NULL, told_at=told_at-3600", time.time() - volunteers.GONE_AFTER - 60)
        b.presence()
        assert came[-1][1] == "gone" and came[-1][2].startswith("not heard from since"), came
        b.q("UPDATE volunteers SET client='script 5, yt-dlp 2099.01.01', told='here', told_at=NULL")
        b.presence()
        assert len(came) == 2, "an older script waits through its limits without a word: it's given longer"
        b.want("video", "byebyebyeaa", "harvest", "p4")
        b.work(b.q("SELECT * FROM volunteers", one=True), "127.0.0.1")
        assert call(base + "/volunteer/api/bye", {}, token)[0] == 200
        assert b.q("SELECT state FROM tasks WHERE video_id='byebyebyeaa'", one=True)["state"] == "queued", "what it had goes back"
        b.q("DELETE FROM tasks WHERE state='queued'")
        # what each has fetched, for the leaderboard: counted from the tasks it finished
        other = b.add("other")
        b.q("INSERT INTO tasks(id, kind, video_id, state, volunteer, size, finished) VALUES('aaaaaaaaaaa1','video','zzzzzzzzzzz','done',?,?,?)",
            other["id"], 3 * 2**30, time.time())
        board = b.contributions()
        mine = next(x for x in board if x["name"] == "tester")
        assert mine["videos"] >= 2 and mine["searches"] == 1 and mine["details"] >= 2 and mine["registered"] is False, mine
        assert next(x for x in board if x["name"] == "other")["gb"] == 3.0
        assert call(base + "/volunteer/api/leaderboard")[1]["volunteers"][0]["name"] in ("tester", "other")
        b.q("DELETE FROM tasks WHERE id='aaaaaaaaaaa1'")
        print("script OK")
    finally:
        httpd.shutdown()


# --- the script registering a token of its own, and its approval -----------------------------------------------------
def registering() -> None:
    import registration
    assert registration.clean_name("  Jane   Q\tPublic\n ", "volunteer") == "Jane-Q-Public"
    assert registration.clean_name(" \x07 ", "volunteer") == "volunteer" and len(registration.clean_name("x" * 99, "v")) == 40
    assert registration.unique_name("Jane", ["jane", "Jane-2", "bob"]) == "Jane-3" and registration.unique_name("Al", ["Alan"]) == "Al"

    video = make_video(TMP / "fake-r.mp4")
    fake = TMP / "fake-yt-dlp"
    rules = dict(volunteers.RULES, provisional_work=False, registrations_per_address=3, max_waiting=30)
    news, got = [], []
    b = volunteers.Broker(TMP / "b5" / "v.sqlite", TMP / "b5" / "files", lambda t, p, i: got.append(t["video_id"]), lambda *_: None,
                          rules=lambda: rules, registered=news.append)
    port = free_port()
    httpd = volunteers.serve(b, "127.0.0.1", port, log=lambda line: None)
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "FAKE_VIDEO": str(video), "FAKE_LOG": str(TMP / "fake-r.log")}

    def volunteer(home: str, *extra, ok: bool = True) -> str:
        due(TMP / home)
        r = subprocess.run([sys.executable, str(SCRIPT), "--server", base, "--agree", "--once", "--yt-dlp", str(fake),
                            "--home", str(TMP / home), *extra], env=env, capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL)
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        return r.stdout + r.stderr

    def token(home: str) -> str:
        return json.loads((TMP / home / "config.json").read_text())["token"]

    try:
        out = volunteer("r1", "--name", "  Jane   Q  Public ")
        assert "as 'Jane-Q-Public': waiting for approval" in out and "Until then, it waits" in out, out
        v1 = b.volunteer(token("r1"))
        assert token("r1").startswith("bmv_") and v1["status"] == "provisional" and v1["name"] == "Jane-Q-Public"
        assert [v["id"] for v in news] == [v1["id"]], "the server hears of it, once"
        b.want("video", "vvvvvvvvvvv", "harvest", "p1")
        assert "waiting for approval by whoever runs this site" in volunteer("r1") and not got, "no work until approved"
        assert not b.any(), "no one to ask, while the only volunteer waits and mayn't work"
        assert "'jane-q-public-2'" in volunteer("r2", "--name", "jane q public"), "a name taken: numbered"
        assert "as 'volunteer'" in volunteer("r3"), "no name given, and no one to ask: the default"
        assert "3 a day is the most" in volunteer("r4", ok=False), "a fourth from one address in a day"
        assert not (TMP / "r4" / "config.json").exists() or not json.loads((TMP / "r4" / "config.json").read_text()).get("token")
        st, j = call(base + "/volunteer/api/register", {"version": 2, "name": "someone else"}, token("r1"))
        assert st == 200 and j["name"] == "Jane-Q-Public" and j["status"] == "provisional" and len(news) == 3, "registering again is harmless"
        assert call(base + "/volunteer/api/register", {"version": 2}, "short")[0] == 400
        assert call(base + "/volunteer/api/register", {"version": 0}, "bmv_" + "a" * 40)[0] == 426

        # while waiting, with the admin page's leave: within its own limits
        rules.update(provisional_work=True, provisional_per_hour=1)
        assert b.any()
        assert "sent" in volunteer("r1") and got == ["vvvvvvvvvvv"]
        b.want("video", "wwwwwwwwwww", "harvest", "p1")
        assert "1 video an hour is the most for you until you're approved" in volunteer("r1")
        assert b.approve(v1["id"])["status"] == "approved" and b.get(v1["id"])["approved"]
        b.q("UPDATE volunteers SET refused_until=NULL")
        assert "sent" in volunteer("r1") and got[-1] == "wwwwwwwwwww", "approved: everyone's limits"
        st = {v["name"]: v for v in b.state()["volunteers"]}
        assert not st["Jane-Q-Public"]["provisional"] and st["jane-q-public-2"]["provisional"] and st["volunteer"]["registered"]

        # turned down: the script forgets that token, says so, and registers a new one, as with none
        rules.update(registrations_per_address=100)
        old = token("r2")
        b.revoke(b.volunteer(old)["id"], "denied")
        out = volunteer("r2")
        assert "warning: " in out and "no longer takes this token (this token was turned down by whoever runs this site)" in out, out
        assert "Forgot it, and registering a new one" in out and "as 'jane-q-public-3'" in out and "Traceback" not in out, out
        assert token("r2") != old and b.volunteer(token("r2"))["status"] == "provisional", "the name given before, numbered"
        assert {v["name"]: v["status"] for v in b.state()["volunteers"]}["jane-q-public-2"] == "denied"

        # so many waiting that more must wait; and those never heard from again go
        rules.update(max_waiting=1)
        assert "too many are waiting" in volunteer("r5", ok=False)
        b.q("UPDATE volunteers SET created=?, last_seen=NULL WHERE status='provisional'", time.time() - 15 * 86400)
        assert "as 'someone'" in volunteer("r5", "--name", "someone"), "the old one dropped, making room"
        assert b.volunteer(token("r3")) is None
        rules.update(max_waiting=30)
        old = token("r3")       # one the server no longer knows: forgotten, and another registered
        due(TMP / "r3")
        r = subprocess.run([sys.executable, str(SCRIPT), "--agree", "--once", "--yt-dlp", str(fake), "--home", str(TMP / "r3")],
                           env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert r.returncode == 0 and "no longer takes this token (unknown token" in r.stdout and "Traceback" not in r.stderr, r.stdout + r.stderr
        assert token("r3") != old and b.volunteer(token("r3"))["name"] == "volunteer", "no name given before: none now"
        r = subprocess.run([sys.executable, str(SCRIPT), "--forget-token", "--home", str(TMP / "r3")], env=env, capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
        assert r.returncode == 0 and "forgot the token" in r.stdout and "token" not in json.loads((TMP / "r3" / "config.json").read_text())
        assert "server" in json.loads((TMP / "r3" / "config.json").read_text()), "the rest remembered"
        assert "no token was remembered" in subprocess.run([sys.executable, str(SCRIPT), "--forget-token", "--home", str(TMP / "r3")],
                                                           env=env, capture_output=True, text=True, timeout=60).stdout
        assert "registered with" in volunteer("r3"), "the next run registers a new one"
        out = volunteer("r2", "--register", "--name", "jane again")
        assert "as 'jane-again': waiting for approval" in out and b.volunteer(token("r2"))["status"] == "provisional", out
    finally:
        httpd.shutdown()

    # a video's length, by someone else's search: one sending a video can't vouch for it alone
    b = volunteers.Broker(TMP / "b6" / "v.sqlite", TMP / "b6" / "files", lambda *a: None, lambda *_: None, probe=lambda p: 4.0)
    a, c = (b.volunteer(b.add(n)["token"]) for n in ("a", "c"))
    b.want("search", "Relic V9 Joshua Tree", "harvest", "p")
    t = b.work(a, "10.0.0.1", kinds=["search"])["task"]
    b.finish(a, t["id"], {"status": "ok", "results": [{"id": "xxxxxxxxxxx", "duration": 100}]})
    for who, ok in ((c, False), (a, True)):
        b.want("video", "xxxxxxxxxxx", "harvest", "p")
        t = b.work(b.get(who["id"]), "10.0.0.2")["task"]
        b.part(who, t["id"], 0, 3, "mp4", b"abc")
        r = b.finish(who, t["id"], {"status": "ok", "info": {"duration": 4}})
        assert r["ok"] is ok, (who["name"], r)
        if not ok:
            assert "100 s by another's search" in b.q("SELECT error FROM tasks WHERE id=?", t["id"], one=True)["error"]
    print("registering OK")


# --- the cache, and a harvest asking volunteers -----------------------------------------------------------------------
def cache_and_harvest() -> None:
    video = make_video(TMP / "cached.mp4", 6)
    youtube.cache_put("https://www.youtube.com/watch?v=CCCCCCCCCCC", Path(shutil.copy(video, TMP / "c1.mp4")),
                      {"title": "cached", "license": "CC BY"})
    assert youtube.cached("https://youtu.be/CCCCCCCCCCC") and youtube.cached_details("CCCCCCCCCCC")["license"] == "CC BY"
    assert youtube.cached("https://www.youtube.com/watch?v=NNNNNNNNNNN") is None
    vimeo = Path(shutil.copy(video, TMP / "v1.mp4"))
    assert youtube.cache_put("https://vimeo.com/1234", vimeo) == vimeo and vimeo.exists(), "not YouTube's: left where it is"

    calls, wanted = [], []
    real_call = youtube.call

    def refusing(cmd, **kw):
        calls.append(cmd)
        raise youtube.Refused({"since": 0, "until": time.time() + 60, "level": 0, "error": "not a bot"})
    youtube.call = refusing
    try:
        out = TMP / "project" / "photos"
        out.mkdir(parents=True)
        lines = []
        videos = [Media(url="https://www.youtube.com/watch?v=NNNNNNNNNNN", kind="video", page=None, source="youtube"),
                  Media(url="https://www.youtube.com/watch?v=CCCCCCCCCCC", kind="video", page=None, source="youtube"),
                  Media(url="https://www.youtube.com/watch?v=MMMMMMMMMMM", kind="video", page=None, source="youtube")]
        infos = {}
        frames = harvest.video_frames(videos, out, lines.append, infos=infos, want=wanted.append)
        assert len(calls) <= 1, "after a refusal, YouTube isn't asked again in this harvest"
        assert wanted == ["https://www.youtube.com/watch?v=NNNNNNNNNNN", "https://www.youtube.com/watch?v=MMMMMMMMMMM"], wanted
        assert frames and all(f.name.startswith("yt_") for f in frames), "the cached one's frames"
        assert infos["https://www.youtube.com/watch?v=CCCCCCCCCCC"]["license"] == "CC BY"
        assert youtube.cached("CCCCCCCCCCC"), "kept for beta"
        assert any("asked of volunteers" in line for line in lines), lines
        lines.clear()
        harvest.video_frames(videos[:1], out, lines.append)
        assert any("skipping 1 video" in line for line in lines), lines

        youtube.via = "volunteers"
        youtube.call = real_call
        try:
            youtube.call(["yt-dlp", "x"])
            raise AssertionError("never here")
        except youtube.Refused as e:
            assert "volunteers" in str(e)
        try:
            youtube.call(["true"], video=False, stdout=subprocess.DEVNULL)
            raise AssertionError("nor searches")
        except youtube.Refused as e:
            assert "volunteers" in str(e)
    finally:
        youtube.call, youtube.via = real_call, "volunteers_when_refused"

    big = TMP / "big.bin"
    big.write_bytes(b"\0" * 2**20)
    youtube.CACHE_BYTES = 2**20     # room for the new one only
    youtube.cache_put("OOOOOOOOOOO", Path(shutil.copy(big, TMP / "o.mp4")))
    assert youtube.cached("OOOOOOOOOOO") and not youtube.cached("CCCCCCCCCCC"), "the least recently used goes first"
    # the server's (TRIM off): none dropped, however full; it offloads them to the backup instead
    youtube.TRIM = False
    try:
        youtube.cache_put("PPPPPPPPPPP", Path(shutil.copy(big, TMP / "p.mp4")))
        assert youtube.cached("OOOOOOOOOOO") and youtube.cached("PPPPPPPPPPP"), "both kept"
    finally:
        youtube.TRIM = True

    # a search this server leaves to volunteers: asked of them, and their results used once they've come
    youtube.via = "volunteers"
    try:
        relic = Climb(source="mountainproject", source_id="9", url="https://example.com/relic", name="Relic", kind="boulder", grade="V9",
                      area_path=["California", "Joshua Tree National Park", "Real Hidden Valley"])
        lines, asked, words, state = [], [], [], {}
        assert youtube.search(relic, lines.append, want=lambda w: words.append(w) or True, asked=asked, state=state) == []
        assert state == {"checked": False, "words": youtube.query(relic)}, state
        assert words == asked == [youtube.query(relic)] and "asked volunteers to search" in lines[-1], lines
        assert youtube.search(relic, lines.append) == [] and "skipped" in lines[-1], "without volunteers, none"
        youtube.save_search(youtube.query(relic), [{"id": "sssssssssss", "title": "Relic V9 Joshua Tree", "duration": 90},
                                                   {"id": "ttttttttttt", "title": "Another climb", "duration": 90}], "volunteer")
        found = youtube.search(relic, lines.append, want=lambda w: words.append(w) or True, state=state)
        assert state["checked"], "searched, by a volunteer"
        assert [v.url for v in found] == ["https://www.youtube.com/watch?v=sssssssssss"] and len(words) == 1, (found, words)
        assert "as a volunteer searched 0 h ago" in lines[-2], lines
        assert youtube.cached_search(youtube.query(relic), days=0) is None, "and searched again once it's old"
    finally:
        youtube.via = "volunteers_when_refused"
    print("cache and harvest OK")


# --- through the server ---------------------------------------------------------------------------------------------
def through_the_server() -> None:
    data = TMP / "server"
    port, admin_port, vport = free_port(), free_port(), free_port()
    env = {**os.environ, "DATA_DIR": str(data), "PORT": str(port), "HOST": "127.0.0.1", "ADMIN_PORT": str(admin_port),
           "VOLUNTEER_PORT": str(vport), "VOLUNTEER_URL": "https://rocks.example", "HTTP_MIN_INTERVAL": "0", "STOP_WAIT_MINUTES": "0.1",
           "DOWNLOAD_AHEAD": "0"}
    for k in ("EDIT_TOKEN", "READ_ONLY", "YOUTUBE_VIA"):
        env.pop(k, None)
    proc = subprocess.Popen([sys.executable, str(ROOT / "backend" / "server.py")], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    admin, vbase = f"http://127.0.0.1:{admin_port}", f"http://127.0.0.1:{vport}"
    try:
        for _ in range(100):
            try:
                assert json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1).read())["started"]
                break
            except Exception:
                time.sleep(0.1)
        st = call(admin + "/api/admin/state")[1]
        assert st["volunteers"]["served"] and st["settings"]["youtube.via"] == "volunteers_when_refused" and not st["volunteers"]["volunteers"]
        assert call(vbase + "/volunteer/")[0] == 200

        # a harvest that went without a video, as the database would have it
        con = sqlite3.connect(data / "bouldermesh.sqlite")
        con.execute("INSERT INTO projects(id,name,created,kind,status,harvest) VALUES('abcdef012345','Relic',?, 'harvest','harvested',?)",
                    (time.time(), json.dumps({"images": 3, "videos": [{"url": "https://www.youtube.com/watch?v=vvvvvvvvvvv", "frames": 0},
                                                                    {"url": "https://www.youtube.com/watch?v=wwwwwwwwwww", "frames": 40}]})))
        con.execute("INSERT INTO videos(url) VALUES('https://youtu.be/vvvvvvvvvvv')")
        con.commit()
        con.close()
        (data / "projects" / "abcdef012345" / "photos").mkdir(parents=True)

        r = call(admin + "/api/admin/actions/volunteer-add", {"name": "Dana", "per_hour": 5})[1]
        assert r["command"] == f"python3 bouldermesh_volunteer.py --server https://rocks.example --token {r['token']}", r
        r2 = call(admin + "/api/admin/actions/volunteers-skipped", {})[1]
        assert "1 video(s) and search(es) harvests went without" in r2["result"], r2
        assert "1 video(s)" in call(admin + "/api/admin/actions/volunteers-details", {})[1]["result"]

        fake = TMP / "fake-yt-dlp"
        renv = {**os.environ, "FAKE_VIDEO": str(TMP / "fake.mp4"), "FAKE_LOG": str(TMP / "fake2.log")}
        out = subprocess.run([sys.executable, str(SCRIPT), "--server", vbase, "--token", r["token"], "--agree", "--once",
                              "--yt-dlp", str(fake), "--home", str(TMP / "home2")], env=renv, capture_output=True, text=True, timeout=120)
        assert "sent" in out.stdout, out.stdout + out.stderr
        assert (data / "cache" / "videos" / "vvvvvvvvvvv.mp4").exists(), "in the cache, for the harvest"
        con = sqlite3.connect(data / "bouldermesh.sqlite")
        row = con.execute("SELECT uploader, license, height_cm FROM videos WHERE url='https://youtu.be/vvvvvvvvvvv'").fetchone()
        assert row == ("a climber", "YouTube standard licence (all rights reserved)", 180.0), row
        con.close()
        for _ in range(50):
            log_file = data / "projects" / "abcdef012345" / "job.log"
            if log_file.exists() and "volunteers fetched" in log_file.read_text():
                break
            time.sleep(0.2)
        assert "volunteers fetched" in log_file.read_text(), "harvested again with it"
        st = call(admin + "/api/admin/state")[1]["volunteers"]
        assert st["volunteers"][0]["name"] == "Dana" and st["volunteers"][0]["done"] == 1 and st["counts"]["queued_details"] == 1, st

        # a search a harvest asked for that never came: asked again, done by the script, and kept for the harvest
        con = sqlite3.connect(data / "bouldermesh.sqlite")
        con.execute("INSERT INTO projects(id,name,created,kind,status,harvest) VALUES('bcdef0123456','Relic 2',?, 'harvest','harvested',?)",
                    (time.time(), json.dumps({"images": 3, "videos": [], "asked": {"searches": ["Relic V9 Joshua Tree"], "videos": []}})))
        con.commit()
        con.close()
        (data / "projects" / "bcdef0123456" / "photos").mkdir(parents=True)
        assert "1 video(s) and search(es) harvests went without" in call(admin + "/api/admin/actions/volunteers-skipped", {})[1]["result"]
        due(TMP / "home2")
        out = subprocess.run([sys.executable, str(SCRIPT), "--once", "--yt-dlp", str(fake), "--home", str(TMP / "home2")], env=renv,
                             capture_output=True, text=True, timeout=120)
        assert "sent 1 result(s)" in out.stdout, out.stdout + out.stderr
        assert len(list((data / "cache" / "youtube-searches").glob("*.json"))) == 1
        for _ in range(50):
            log_file = data / "projects" / "bcdef0123456" / "job.log"
            if log_file.exists() and "volunteers fetched" in log_file.read_text():
                break
            time.sleep(0.2)
        assert "volunteers fetched" in log_file.read_text(), "harvested again with what it found"
        call(admin + "/api/admin/actions/volunteer-revoke", {"id": st["volunteers"][0]["id"]})
        assert call(vbase + "/volunteer/api/work", {"version": 1}, r["token"])[0] == 403

        # one registering itself: waiting, approved on the admin page, and the admin page's limits
        out = subprocess.run([sys.executable, str(SCRIPT), "--server", vbase, "--agree", "--once", "--name", "Sam", "--yt-dlp", str(fake),
                              "--home", str(TMP / "home4")], env=renv, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert "as 'Sam'" in out.stdout and "at most 3 an hour and 10 a day" in out.stdout, out.stdout + out.stderr
        st = call(admin + "/api/admin/state")[1]
        sam = next(v for v in st["volunteers"]["volunteers"] if v["name"] == "Sam")
        assert sam["provisional"] and (sam["per_hour"], sam["per_day"]) == (3, 10) and st["notify"]["enabled"] is False, sam
        assert call(admin + "/api/admin/settings", {"volunteers.provisional_per_hour": 99})[0] == 400
        assert call(admin + "/api/admin/settings", {"volunteers.provisional_work": False, "volunteers.per_hour": 7})[0] == 200
        sam = next(v for v in call(admin + "/api/admin/state")[1]["volunteers"]["volunteers"] if v["name"] == "Sam")
        assert sam["status"] == "awaiting approval", sam
        assert "approved Sam" in call(admin + "/api/admin/actions/volunteer-approve", {"id": sam["id"]})[1]["result"]
        sam = next(v for v in call(admin + "/api/admin/state")[1]["volunteers"]["volunteers"] if v["name"] == "Sam")
        assert not sam["provisional"] and sam["per_hour"] == 7 and sam["own_per_hour"] is None, sam
        r4 = call(admin + "/api/admin/actions/volunteer-limits", {"id": sam["id"], "per_hour": 2, "per_day": None})[1]
        assert r4["result"] == "Sam: at most 2 an hour, within the site's", r4
        sam = next(v for v in call(admin + "/api/admin/state")[1]["volunteers"]["volunteers"] if v["name"] == "Sam")
        assert (sam["per_hour"], sam["own_per_hour"], sam["own_per_day"]) == (2, 2, None), sam
        assert call(admin + "/api/admin/actions/volunteer-limits", {"id": sam["id"]})[1]["result"] == "Sam: the site's limits"
        assert call(admin + "/api/admin/actions/volunteer-limits", {"id": "nope"})[0] == 400
        assert call(admin + "/api/admin/actions/volunteer-approve", {"id": sam["id"]})[0] == 200, "again: no harm"
        assert call(admin + "/api/admin/actions/volunteer-approve", {"id": "nope"})[0] == 400
        assert call(admin + "/api/admin/settings", {"notify.server": "http://ntfy.example"})[0] == 400, "https only"
        r3 = call(admin + "/api/admin/actions/notify-topics", {})[1]
        nt = call(admin + "/api/admin/state")[1]
        assert "new topics" in r3["result"] and nt["settings"]["notify.enabled"] and nt["notify"]["subscribe"].startswith("https://ntfy.sh/bm-"), nt["notify"]
        assert call(admin + "/api/admin/settings", {"notify.enabled": False})[0] == 200
        assert call(admin + "/api/admin/settings", {"youtube.via": "nowhere"})[0] == 400
    finally:
        proc.terminate()
        out = proc.communicate(timeout=30)[0]
    assert "volunteers: served on" in out and "Traceback" not in out, out[-3000:]
    print("through the server OK")


def tools_python():
    """Which Python the script's venv for yt-dlp and Deno is made with, with the commands stood in for: this one if it's
    new enough, else a newer one on the PATH, else one uv fetches (installed from PyPI first, if it isn't there)."""
    sys.path.insert(0, str(SCRIPT.parent))
    import bouldermesh_volunteer as bv
    real = (bv.subprocess.run, bv.shutil.which, bv.python_version, bv.sys.executable)
    ran, versions, on_path = [], {}, {}

    def run(cmd, **kw):
        ran.append([str(c) for c in cmd])
        if cmd[1:3] == ["-m", "venv"] or cmd[1] == "venv":     # a venv: its python, of the Python that made it
            made = Path(cmd[-1]) / "bin" / "python"
            made.parent.mkdir(parents=True, exist_ok=True)
            versions[str(made)] = versions.get(str(cmd[0]), (3, 12))
        if "yt-dlp[default]" in cmd:
            (Path(cmd[0]).parent / "yt-dlp").touch()
        return subprocess.CompletedProcess(cmd, 0, "", "")

    bv.subprocess.run, bv.shutil.which = run, lambda name: on_path.get(name)
    bv.python_version = lambda exe: versions.get(str(exe), (0, 0))
    try:
        def tools(home, here, path=None):
            ran.clear()
            versions.clear()
            on_path.clear()
            on_path.update({"ffmpeg": "/usr/bin/ffmpeg", **(path or {})})     # ffmpeg there: imageio-ffmpeg isn't installed
            bv.sys.executable = "/usr/bin/python-here"
            versions["/usr/bin/python-here"] = here
            for name, exe in (path or {}).items():
                versions[exe] = (3, int(name.split(".")[1])) if "python" in name and exe else (0, 0)
            args = type("Args", (), {"home": str(TMP / home), "yt_dlp": None, "server": "https://x.example", "token": "t",
                                     "per_hour": 1, "per_day": 1})()
            v = bv.Volunteer(args)
            v.tools()
            return v, [" ".join(Path(c).name if i == 0 else c for i, c in enumerate(cmd)) for cmd in ran]

        v, cmds = tools("t1", (3, 12))
        assert cmds[0].startswith("python-here -m venv") and len(cmds) == 4, cmds
        assert "--pre" not in cmds[2] and "yt-dlp[default]" in cmds[2] and cmds[3].endswith("deno"), "stable, until the server says"
        ran.clear()
        v.tools()
        assert ran == [], "updated today, by this version: not again"
        v.state["updated_by"] = bv.VERSION - 1    # as when this script has just replaced an older one
        v.tools()
        assert len(ran) == 3 and "yt-dlp[default]" in ran[1] and not any("venv" in c for c in ran), ran
        assert v.state["updated_by"] == bv.VERSION
        ran.clear()
        v.tools()
        assert ran == [], "then daily again"
        # the server says which yt-dlp: nightly (PyPI's pre-releases) at once, and back to stable by reinstalling
        v.state["channel"] = "nightly"
        v.tools()
        assert len(ran) == 3 and "--pre" in ran[1] and "--force-reinstall" not in ran[1] and v.state["installed_channel"] == "nightly", ran
        ran.clear()
        v.tools()
        assert ran == [], "switched today: not again"
        v.state["updated"] = 0
        v.tools()
        assert "--pre" in ran[1], "nightly's daily update stays nightly"
        ran.clear()
        v.state["channel"] = "stable"
        v.tools()
        assert "--pre" not in ran[1] and "--force-reinstall" in ran[1] and v.state["installed_channel"] == "stable", ran
        ran.clear()
        # YouTube degrading it: a newer yt-dlp is looked for UPDATE_SOON after the last look, not a day after (script 20)
        v.react([{"kind": "note", "what": "nsig extraction failed"}])
        assert not v.update_due() and "update_soon" not in v.state, "a warning, though it worked: no sooner"
        v.react([{"kind": "degraded", "what": "nsig extraction failed"}])
        assert v.state["update_soon"] and not v.update_due(), "looked for one just now"
        v.state["updated"] = time.time() - bv.UPDATE_SOON - 1
        assert v.update_due()
        v.tools()
        assert len(ran) == 3 and "yt-dlp[default]" in ran[1] and "update_soon" not in v.state and not v.update_due(), ran
        ran.clear()
        v.state["updated"] = time.time() - bv.UPDATE_SOON - 1
        v.tools()
        assert ran == [] and not v.update_due(), "without that, daily"
        v.state["updated"] = time.time() - bv.UPDATE_EVERY - 1
        assert v.update_due()
        _, cmds = tools("t1b", (3, 12), {"ffmpeg": None})
        assert len(cmds) == 5 and cmds[4].endswith("imageio-ffmpeg"), "ffmpeg for clips (script 19), where the computer has none"
        _, cmds = tools("t2", (3, 8), {"python3.13": "/opt/py/python3.13"})
        assert cmds[0].startswith("python3.13 -m venv"), cmds
        _, cmds = tools("t3", (3, 8))
        assert [c.split()[:5] for c in cmds[:4]] == [["python-here", "-m", "venv", str(TMP / "t3" / "uv")],
                                                     ["python", "-m", "pip", "install", "-q"], ["python", "-m", "pip", "install", "-q"],
                                                     ["uv", "venv", "-q", "--seed", "--python"]], cmds
        assert "uv" in cmds[2] and "3.12" in cmds[3], cmds
        _, cmds = tools("t4", (3, 8), {"uv": "/home/me/.local/bin/uv"})
        assert cmds[0].startswith("uv venv"), "uv there already: not installed again"
        # a venv made before, with a Python too old for today's yt-dlp: made again
        old = TMP / "t5" / "venv" / "bin"
        old.mkdir(parents=True)
        (old / "yt-dlp").touch()
        versions_before = {str(old / "python"): (3, 8)}
        bv.python_version = lambda exe: {**versions, **versions_before}.get(str(exe), (0, 0))
        _, cmds = tools("t5", (3, 8), {"python3.11": "/usr/bin/python3.11"})
        assert cmds[0].startswith("python3.11 -m venv"), cmds
        # PO tokens' plugin and script, as scripts 13 and 14 installed them: removed with the update a newer script makes
        v, _ = tools("t6", (3, 12))
        pot = TMP / "t6" / "pot" / "server"
        pot.mkdir(parents=True)
        (TMP / "t6" / "cache" / bv.POT_PLUGIN).mkdir(parents=True)
        v.state.update(pot="2.0.2", pot_why=None, updated_by=14)
        ran.clear()
        v.tools()
        assert any(c[1:] == ["-m", "pip", "uninstall", "-q", "-y", bv.POT_PLUGIN] for c in ran), ran
        assert not (TMP / "t6" / "pot").exists() and not (TMP / "t6" / "cache" / bv.POT_PLUGIN).exists()
        assert "pot" not in v.state and "pot_why" not in v.state
        ran.clear()
        v.state["updated"] = 0
        v.tools()
        assert not any("uninstall" in c for c in ran), "once"
    finally:
        bv.subprocess.run, bv.shutil.which, bv.python_version, bv.sys.executable = real
    print("tools' Python OK")


def pacing() -> None:
    """The script's own pacing: videos (and videos' details) an hour's share apart, give or take, within 15 an hour and 200
    a day; searches and channels' pages on their own allowance; any request at least the short gap after the last."""
    sys.path.insert(0, str(SCRIPT.parent))
    import bouldermesh_volunteer as bv
    args = type("Args", (), {"home": str(TMP / "pace"), "yt_dlp": None, "server": "https://x.example", "token": "t",
                             "per_hour": 99, "per_day": 999})()
    v = bv.Volunteer(args)
    assert (v.per_hour, v.per_day) == (bv.PER_HOUR, bv.PER_DAY) == (15, 200), "the script's own limits, whatever's asked"
    assert v.ready_in("video")[0] <= 0 and v.ready_in("page")[0] <= 0
    v.fetched_now("video")
    gap, spread = v.state["gap"], v.state["video_gap"]
    assert bv.GAP[0] <= gap <= bv.GAP[1] and 0.9 * 240 <= spread <= 1.25 * 240, (gap, spread)
    wait, why = v.ready_in("video")
    assert spread - 1 < wait <= spread and why is None, "the next video an hour's share later"
    wait, why = v.ready_in("page")
    assert gap - 1 < wait <= gap and why is None, "a search only the short gap later"
    now = time.time()
    v.state.update(fetched=[now - 3500 + i * 60 for i in range(15)], video_gap=0, gap=0)
    wait, why = v.ready_in("video")
    assert why == "15 videos this hour" and 90 < wait <= 100, (wait, why)
    assert v.ready_in("page")[0] <= 0, "searches aren't held by videos' limits"
    v.state.update(fetched=[now - 86000 + i for i in range(200)], paged=[now - 7200 + i for i in range(200)])
    assert v.ready_in("video")[1] == "200 videos today" and v.ready_in("page")[1] == "200 searches today"
    v.state.update(fetched=[], paged=[now - 100 + i for i in range(30)])
    assert v.ready_in("page")[1] == "30 searches this hour" and v.ready_in("video")[0] <= 0
    v.state.update(paged=[], rest_until=now + 600, rest_why="refused")
    assert all(v.ready_in(c)[1] == "resting after YouTube refused" for c in ("video", "page")), "a rest holds both"
    print("pacing OK")


# --- the script updating itself when the server serves a newer one -----------------------------------------------------
NEWER = """#!/usr/bin/env python3
VERSION = 99
import sys, pathlib
pathlib.Path(__file__).with_name("ran.json").write_text(__import__("json").dumps(sys.argv[1:]))
"""


def updating() -> None:
    import registration
    fake = TMP / "fake-yt-dlp-u"
    fake.write_text(FAKE_YTDLP)
    fake.chmod(0o755)
    newer = TMP / "served" / "bouldermesh_volunteer.py"
    newer.parent.mkdir()
    newer.write_text(NEWER)
    served = volunteers.SCRIPT
    volunteers.SCRIPT = newer       # what the server serves: a newer one
    b = volunteers.Broker(TMP / "bu" / "v.sqlite", TMP / "bu" / "files", lambda *a: None, lambda *a: None)
    port = free_port()
    httpd = volunteers.serve(b, "127.0.0.1", port, log=lambda line: None)
    base = f"http://127.0.0.1:{port}"
    token = b.add("tester")["token"]
    env = {**os.environ, "FAKE_LOG": str(TMP / "fake-u.log")}
    here = TMP / "run" / "bouldermesh_volunteer.py"     # a copy, outside a git checkout, as a volunteer has it
    here.parent.mkdir()
    shutil.copy2(SCRIPT, here)

    def run(*extra, timeout=60):
        return subprocess.run([sys.executable, str(here), "--server", base, "--token", token, "--agree", "--yt-dlp", str(fake),
                               "--home", str(TMP / "hu"), *extra], env=env, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)

    try:
        # what the server tells a script asking for work: an update only to one that does them, and not to one as new
        assert registration.served_script(newer) == {"version": 99, "sha256": hashlib.sha256(newer.read_bytes()).hexdigest()}
        assert registration.script_news(newer, {"version": 3, "updates": True}) == {"update": registration.served_script(newer)}
        assert registration.script_news(newer, {"version": 2}) == {"newer": 99}, "one from before updates: told, and given work"
        assert registration.script_news(newer, {"version": 99, "updates": True}) == {}
        assert registration.script_news(TMP / "nonesuch.py", {"version": 1, "updates": True}) == {}
        # told not to, or only once: it says so, and carries on as it is
        for extra in (["--once"], ["--once", "--no-auto-update"]):
            r = run(*extra)
            assert r.returncode == 0 and "the server has a newer version of this script (99)" in r.stdout, r.stdout + r.stderr
            assert here.read_bytes() == SCRIPT.read_bytes()
        # between fetches, it replaces itself with the newer one, checked, and runs it with the same arguments
        r = run("--name", "Sam")
        assert r.returncode == 0, r.stdout + r.stderr
        assert f"updated itself from version {SCRIPT_VERSION} to 99" in r.stdout and here.read_text() == NEWER, r.stdout
        assert json.loads((here.parent / "ran.json").read_text()) == ["--server", base, "--token", token, "--agree", "--yt-dlp",
                                                                      str(fake), "--home", str(TMP / "hu"), "--name", "Sam"], \
            "the same arguments"
        assert (TMP / "hu" / "previous.py").read_bytes() == SCRIPT.read_bytes(), "the one before kept"
        assert oct(here.stat().st_mode & 0o777) == oct(SCRIPT.stat().st_mode & 0o777)
        # one that isn't what the server said: kept as it is, and it carries on, given work again
        shutil.copy2(SCRIPT, here)
        real = registration.served_script
        registration.served_script = lambda path: {**real(path), "sha256": "0" * 64}
        b.want("details", "aaaaaaaaaaa", "harvest", "p1")
        proc = subprocess.Popen([sys.executable, str(here), "--server", base, "--token", token, "--agree", "--yt-dlp", str(fake),
                                 "--home", str(TMP / "hu")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(300):
                if b.q("SELECT 1 FROM tasks WHERE state='done'"):
                    break
                time.sleep(0.1)
            assert b.q("SELECT 1 FROM tasks WHERE state='done'"), "given work after all"
        finally:
            proc.terminate()
            out = proc.communicate(timeout=30)[0]
            registration.served_script = real
        assert "wasn't what the server said it would be: carrying on with this one" in out and here.read_bytes() == SCRIPT.read_bytes(), out
        # in a git checkout, as the repository's own: never replaced, but told
        r = subprocess.run([sys.executable, str(SCRIPT), "--server", base, "--token", token, "--agree", "--once", "--yt-dlp", str(fake),
                            "--home", str(TMP / "hu")], env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        assert "it doesn't update itself (it's in a git checkout" in r.stdout and "newer version of this script (99)" in r.stdout, r.stdout
        assert b.q("SELECT client FROM volunteers", one=True)["client"].endswith("; won't update itself: it's in a git checkout"), \
            "and the server's told why"
        # downloaded into another repository's folder, where git doesn't track it: a volunteer's copy, which updates itself
        other = TMP / "their-repo" / "tools"
        other.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(other.parent)], check=True)
        theirs = other / "bouldermesh_volunteer.py"
        shutil.copy2(SCRIPT, theirs)
        r = subprocess.run([sys.executable, str(theirs), "--server", base, "--token", token, "--agree", "--yt-dlp", str(fake),
                            "--home", str(TMP / "hu")], env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        assert r.returncode == 0 and f"updated itself from version {SCRIPT_VERSION} to 99" in r.stdout and theirs.read_text() == NEWER, \
            r.stdout + r.stderr
        # a script too old to be served at all is told how to update, and does
        shutil.copy2(SCRIPT, here)
        volunteers.CLIENT_VERSION, old_min = 50, volunteers.CLIENT_VERSION
        r = run()
        volunteers.CLIENT_VERSION = old_min
        assert r.returncode == 0 and f"updated itself from version {SCRIPT_VERSION} to 99" in r.stdout and here.read_text() == NEWER, r.stdout + r.stderr
        # the real script, served: the server reads its version, and a copy as version 4 had it (a comment after its
        # number, and the stricter check of the one it downloads) takes it in place, and runs it
        volunteers.SCRIPT = SCRIPT
        assert registration.served_script(SCRIPT) == {"version": SCRIPT_VERSION, "sha256": hashlib.sha256(SCRIPT.read_bytes()).hexdigest()}
        assert re.search(rb"^VERSION = (\d+)$", SCRIPT.read_bytes(), re.M), "alone on its line, as scripts before 8 read it"
        old = re.sub(r"^VERSION = \d+$", "VERSION = 4                 # as 4 had it", SCRIPT.read_text(), count=1, flags=re.M)
        assert old.count('rb"^VERSION = (\\d+)\\b"') == 1
        here.write_text(old.replace('rb"^VERSION = (\\d+)\\b"', 'rb"^VERSION = (\\d+)$"'))
        proc = subprocess.Popen([sys.executable, str(here), "--server", base, "--token", token, "--agree", "--yt-dlp", str(fake),
                                 "--home", str(TMP / "hu4")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(300):
                if here.read_bytes() == SCRIPT.read_bytes():
                    break
                time.sleep(0.1)
        finally:
            proc.terminate()
            out = proc.communicate(timeout=30)[0]
        assert here.read_bytes() == SCRIPT.read_bytes() and f"updated itself from version 4 to {SCRIPT_VERSION}" in out, out
    finally:
        volunteers.SCRIPT = served
        httpd.shutdown()
    print("updating itself OK")


def youtube_health():
    """Volunteers telling the server how YouTube treats them (version 5): the script reading yt-dlp's warnings and its
    download speeds, and the server keeping each volunteer's health, resting those throttled, and telling of trouble."""
    sys.path.insert(0, str(SCRIPT.parent))
    import bouldermesh_volunteer as bv
    err = ("WARNING: [youtube] x: Some web client https formats have been skipped as they are missing a url. YouTube is forcing "
           "SABR streaming for this client.\nWARNING: [youtube] x: nsig extraction failed: Some formats may be missing\n"
           "ERROR: [youtube] x: Requested format is not available\n")
    assert [x["kind"] for x in bv.signs(err, failed=True)] == ["degraded"] * 3
    assert {x["kind"] for x in bv.signs(err, failed=False)} == {"note"}, "warnings, though it worked: only notes"
    assert bv.signs("ERROR: unable to download video data: HTTP Error 403: Forbidden", True)[0]["kind"] == "throttled"
    assert bv.signs("ERROR: [youtube] x: Private video", True) == [] and bv.last_error(err) == "ERROR: [youtube] x: Requested format is not available"
    # a video that needs signing in (as yt-dlp 2026.12.14 says of an age-restricted one): its own trouble, not this
    # computer's, whatever yt-dlp warned of it (nine such were told as YouTube degrading volunteers, Dec 16-17 2026)
    gated = ("WARNING: [youtube] x: One or more player clients are being asked to sign in; some (or all) formats may be missing "
             "without authentication. Use --cookies-from-browser or --cookies for the authentication.\n"
             "ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate for some users. Use "
             "--cookies-from-browser or --cookies for the authentication.\n")
    assert [x["kind"] for x in bv.signs(gated, True)] == ["note"] and bv.FOR_GOOD.search(gated)
    v = bv.Volunteer(type("Args", (), {"home": str(TMP / "health"), "yt_dlp": "x", "server": "https://x.example", "token": "t",
                                       "per_hour": 1, "per_day": 1})())
    assert v.speed(2 * 2**20, 1) == (None, False), "too small to tell"
    assert v.speed(30 * 2**20, 60) == (512, False) and v.speed(30 * 2**20, 300) == (102, False), "under 128, but no usual yet"
    assert v.speed(30 * 2**20, 400) == (77, False), "with no usual yet, 77 isn't throttled..."
    v.state["speeds"] = [512, 102]
    assert v.speed(30 * 2**20, 1200) == (26, True) and v.state["speeds"] == [512, 102], "...but under 64 is"
    v.speed(30 * 2**20, 30)
    assert v.speed(30 * 2**20, 300) == (102, True), "under 128, and under a third of its usual"
    assert v.state["speeds"] == [512, 102, 1024], "a throttled speed isn't its usual"
    v.react([{"kind": "throttled", "what": "HTTP Error 403"}])
    assert v.state["rest_why"] == "throttled" and v.state["rest_until"] - time.time() > 3500

    told, spread = [], []
    b = volunteers.Broker(TMP / "b7" / "v.sqlite", TMP / "b7" / "files", lambda t, p, i: None, lambda purpose, ref: None,
                          probe=lambda p: 4.0, troubled=lambda v, was, now, why: told.append((v["name"], was, now)),
                          widespread=lambda n, of, example: spread.append((n, of)))
    a, c = (b.volunteer(b.add(n)["token"]) for n in ("Ann", "Cat"))

    def report(who, status, *found, **more):
        b.want("details", secrets.token_hex(6)[:11], "details", "x")
        t = b.work(who, more.get("ip", "198.51.100.3"))["task"]
        b.finish(who, t["id"], {"status": status, "info": {"duration": 4.0}, "error": more.get("error"), "permanent": more.get("permanent"),
                                "health": {"signs": [{"kind": k, "what": w} for k, w in found], "kbps": more.get("kbps"), "yt_dlp": "2099.01.01",
                                           "pot": more.get("pot")}})
        return b.get(who["id"])

    a = report(a, "ok", ("note", "YouTube is forcing SABR streaming"), kbps=900)
    assert (a["health"], a["health_detail"], a["kbps"], a["yt_dlp"]) == ("ok", "yt-dlp warned: YouTube is forcing SABR streaming", 900, "2099.01.01")
    assert told == [], "warnings, when it worked, aren't trouble"
    a = report(a, "failed", ("degraded", "nsig extraction failed"))
    a = report(a, "failed", ("degraded", "nsig extraction failed"))
    assert a["health"] == "degraded" and told == [("Ann", "ok", "degraded")], "told once, when it got worse"
    assert spread == [], "one volunteer of two isn't many"
    c = report(c, "failed", ("degraded", "Unable to extract"))
    assert spread == [(2, 2)] and b.trouble() == {"degraded": 2, "of": 2, "example": "Unable to extract"}
    report(c, "failed", ("degraded", "Unable to extract"))
    assert spread == [(2, 2)], "once in its span"
    a = report(a, "ok", ("throttled", "the video came at 40 KB/s"))
    assert a["health"] == "throttled" and a["rest_why"] == "throttled" and a["refused_until"] - time.time() > 3500
    assert told[-1] == ("Ann", "degraded", "throttled") and "throttling" in b.work(a, "198.51.100.3")["why"]
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    a = report(b.get(a["id"]), "refused", error="ERROR: [youtube] x: Sign in to confirm you're not a bot")
    assert a["health"] == "refused" and a["rest_why"] == "refused" and told[-1][2] == "refused"
    # every refusal and throttle is told (the server sums them up once a day), with the line that made it a refusal
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    n = len(told)
    a = report(b.get(a["id"]), "refused", error="WARNING: x\nHTTP Error 429: Too Many Requests\nERROR: unable to download video data: HTTP Error 403: Forbidden")
    assert len(told) == n + 1 and told[-1][1:] == ("refused", "refused"), told
    assert a["health_detail"] == "HTTP Error 429: Too Many Requests", a["health_detail"]
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    a = report(b.get(a["id"]), "ok", ("throttled", "the video came at 40 KB/s"))
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    a = report(b.get(a["id"]), "ok", ("throttled", "the video came at 40 KB/s"))
    assert [t[2] for t in told[n:]] == ["refused", "throttled", "throttled"], told
    assert bv.refusal_report("a\nHTTP Error 429: Too Many Requests\n" + "x" * 400).startswith("HTTP Error 429"), "its line first"
    st = {v["name"]: v for v in b.state()["volunteers"]}
    assert st["Ann"]["health"] == "throttled" and st["Cat"]["health"] == "degraded" and st["Cat"]["yt_dlp"] == "2099.01.01"
    assert b.state()["trouble"] is None, "one degraded of the two heard from: no longer many"
    # every report kept in youtube_log, summed up by yt-dlp version and volunteer, and by day, with the latest troubles
    report(c, "failed", error="ERROR: [youtube] x: Private video")
    log = b.youtube_log()
    ann = next(r for r in log["by_version"] if r["volunteer"] == "Ann")
    assert (ann["yt_dlp"], ann["nightly"], ann["tasks"], ann["ok"], ann["throttled"], ann["refused"], ann["degraded"]) == \
        ("2099.01.01", False, 8, 1, 3, 2, 2), ann
    assert ann["kbps_median"] == 900, ann
    cat = next(r for r in log["by_version"] if r["volunteer"] == "Cat")
    assert (cat["tasks"], cat["degraded"], cat["failed"]) == (3, 2, 1), cat
    assert len(log["by_day"]) == 1 and log["by_day"][0]["tasks"] == 11, log["by_day"]
    assert log["latest"][0]["health"] == "throttled" and log["latest"][0]["volunteer"] == "Ann", log["latest"][0]
    assert any(r["health"] == "refused" and r["detail"] == "HTTP Error 429: Too Many Requests" for r in log["latest"]), log["latest"]
    assert b.q("SELECT detail FROM youtube_log ORDER BY at DESC LIMIT 1", one=True)["detail"] == "ERROR: [youtube] x: Private video"
    b.q("UPDATE youtube_log SET yt_dlp='2026.11.14.232655' WHERE volunteer=?", c["id"])
    assert next(r for r in b.youtube_log()["by_version"] if r["volunteer"] == "Cat")["nightly"], "four parts: a nightly"
    b.q("UPDATE youtube_log SET at=at-? WHERE volunteer=?", (volunteers.LOG_DAYS + 1) * 86400, c["id"])
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    report(b.get(a["id"]), "ok")
    assert not b.q("SELECT 1 FROM youtube_log WHERE volunteer=?", c["id"]), "older than LOG_DAYS: gone"
    assert "youtube" in b.state()
    # whether each used a PO token (script 13): rows of their own by volunteer, used and failed counted, a failure listed
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    report(b.get(a["id"]), "ok", pot="used")
    b.q("UPDATE volunteers SET refused_until=NULL WHERE id=?", a["id"])
    report(b.get(a["id"]), "ok", pot="failed: [pot:bgutil:script-deno] Timeout expired")
    log = b.youtube_log()
    with_pot = next(r for r in log["by_version"] if r["volunteer"] == "Ann" and r["pot"])
    assert (with_pot["tasks"], with_pot["pot_used"], with_pot["pot_failed"]) == (2, 1, 1), with_pot
    assert any(r["volunteer"] == "Ann" and not r["pot"] for r in log["by_version"]), "those before, apart"
    assert log["latest"][0]["pot"].startswith("failed") and log["latest"][0]["health"] == "ok", log["latest"][0]
    # a video that won't come without signing in, from a script before 20 that called its warning degraded: not this
    # volunteer's trouble, and nothing told
    d = b.volunteer(b.add("Dee")["token"])
    n = len(told)
    d = report(d, "ok", ip="198.51.100.4")
    d = report(d, "failed", ("degraded", "One or more player clients are being asked to sign in; some (or all) formats may be "
                             "missing without authentication"), error="...for tips on effectively exporting YouTube cookies",
               permanent=True, ip="198.51.100.4")
    assert d["health"] == "ok" and len(told) == n, (d["health"], told[n:])
    d = report(d, "failed", ("degraded", "nsig extraction failed"), error="ERROR: [youtube] x: Requested format is not available",
               ip="198.51.100.4")
    assert d["health"] == "degraded" and told[n:] == [("Dee", "ok", "degraded")], "a failure that might pass still is"
    # a trial the script can't run (a key or value it doesn't allow): none, and said so
    for bad in ({"name": "x", "player_client": "mweb --exec rm"}, {"name": "x", "format": "b"}, {"name": "x y", "player_client": "mweb"}, "mweb"):
        v.take_trial(bad)
        assert v.trial is None and v.trial_args() == [], bad
    v.take_trial({"name": "both", "player_client": "default,mweb"})
    assert v.trial_args() == ["--extractor-args", "youtube:player_client=default,mweb"] and v.health([])["trial"] == "both"
    print("YouTube's signs, unit OK")


def cookies() -> None:
    """Signing in with an account's cookies (version 12): only after the warning (in --help too) is agreed to, at a terminal
    or with --agree, once for the same cookies; passed to yt-dlp, remembered, told to the server, and forgotten."""
    fake = TMP / "fake-yt-dlp-c"
    fake.write_text(FAKE_YTDLP)
    fake.chmod(0o755)
    log_file = TMP / "fake-c.log"
    b = volunteers.Broker(TMP / "bc" / "v.sqlite", TMP / "bc" / "files", lambda *a: None, lambda *a: None)
    port = free_port()
    httpd = volunteers.serve(b, "127.0.0.1", port, log=lambda line: None)
    base, token, home = f"http://127.0.0.1:{port}", b.add("cookie-tester")["token"], TMP / "home-c"
    jar = TMP / "cookies.txt"
    jar.write_text("# Netscape HTTP Cookie File\n")
    env = {**os.environ, "FAKE_VIDEO": str(TMP / "none.mp4"), "FAKE_LOG": str(log_file)}

    def run(*extra, answer: str | None = None, details: bool = True):
        if details:
            b.want("details", secrets.token_hex(6)[:11], "details", "x")
        due(home)
        log_file.unlink(missing_ok=True)
        return subprocess.run([sys.executable, str(SCRIPT), "--server", base, "--token", token, "--once", "--yt-dlp", str(fake),
                               "--home", str(home), *extra], env=env, capture_output=True, text=True, timeout=120,
                              **({"input": answer} if answer is not None else {"stdin": subprocess.DEVNULL}))

    def ytdlp_args() -> str:
        return log_file.read_text() if log_file.exists() else ""
    try:
        h = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, timeout=60).stdout
        assert "you run the risk of it being banned (temporarily or permanently)" in h and "about 300 videos an hour" in h, h
        assert "--cookies FILE" in h and "--cookies-from-browser" in h and "see the warning about cookies" in h, h
        r = run("--agree")
        assert r.returncode == 0 and "--cookies" not in ytdlp_args(), r.stdout + r.stderr
        # a new setting: the warning, and no start without a yes (here, no one to ask)
        r = run("--cookies", str(jar), details=False)
        assert r.returncode != 0 and "not started" in r.stderr and "can get that account banned" in r.stdout, r.stdout + r.stderr
        assert "cookies" not in json.loads((home / "config.json").read_text()), "nothing remembered"
        # a yes at the terminal: used, and remembered with the agreement
        r = run("--cookies", str(jar), answer="yes\n")
        assert r.returncode == 0 and f"--cookies {jar}" in ytdlp_args(), r.stdout + r.stderr + ytdlp_args()
        assert "Type yes to have yt-dlp sign in" in r.stdout and "you run the risk of it being banned" in r.stdout
        conf = json.loads((home / "config.json").read_text())
        assert conf["cookies"] == str(jar) and conf["cookies_agreed"] == f"--cookies {jar}", conf
        assert "; signed in (cookies)" in b.q("SELECT client FROM volunteers", one=True)["client"], b.q("SELECT client FROM volunteers")
        # the next start: the same cookies, no question, one line saying so
        r = run()
        assert r.returncode == 0 and f"--cookies {jar}" in ytdlp_args() and "Type yes" not in r.stdout, r.stdout + r.stderr
        assert "signing in to YouTube with --cookies" in r.stdout, r.stdout
        # another browser's cookies are another agreement; --agree prints the warning and takes it as agreed
        r = run("--cookies-from-browser", "firefox", details=False)
        assert r.returncode != 0 and "not started" in r.stderr, r.stderr
        r = run("--cookies-from-browser", "firefox", "--agree")
        assert r.returncode == 0 and "--cookies-from-browser firefox" in ytdlp_args() and "--agree: taken as agreed" in r.stdout
        assert subprocess.run([sys.executable, str(SCRIPT), "--server", base, "--cookies", str(jar), "--cookies-from-browser", "x",
                               "--home", str(home)], capture_output=True, text=True, timeout=60).returncode == 2, "not both"
        # forgotten: fetching without signing in again
        r = run("--no-cookies")
        assert r.returncode == 0 and "--cookies" not in ytdlp_args(), ytdlp_args()
        assert not {"cookies", "cookies_from_browser", "cookies_agreed"} & set(json.loads((home / "config.json").read_text()))
        assert "(cookies)" not in b.q("SELECT client FROM volunteers", one=True)["client"]
    finally:
        httpd.shutdown()
    print("cookies OK")


def forgetting_gone() -> None:
    """Revoked and turned-down volunteers that never fetched anything are forgotten, after a day; the rest stay."""
    b = volunteers.Broker(TMP / "bf" / "v.sqlite", TMP / "bf" / "files", lambda *a: None, lambda *a: None)
    old, worked, fresh, active = (b.add(n)["id"] for n in ("old", "worked", "fresh", "active"))
    b.q("UPDATE volunteers SET created=? WHERE id IN (?,?,?)", time.time() - 2 * 86400, old, worked, active)
    b.q("UPDATE volunteers SET done=3 WHERE id=?", worked)
    b.q("INSERT INTO given(volunteer, ip, at) VALUES(?,?,?)", old, "127.0.0.1", time.time() - 2 * 86400)
    for vid in (old, worked, fresh):
        b.revoke(vid)
    assert b.forget_gone() == 1 and b.get(old) is None and not b.q("SELECT * FROM given WHERE volunteer=?", old)
    assert all(b.get(v) for v in (worked, fresh, active)), "it fetched, it's within the day, or it isn't revoked"
    assert b.forget_gone(now=time.time() + 2 * 86400) == 1 and b.get(fresh) is None and b.get(worked), "a day later"
    print("forgetting gone volunteers OK")


def keeping_in_touch() -> None:
    """The script, waiting, tells the server it's still there at least every 10 minutes."""
    import importlib.util
    import types
    spec = importlib.util.spec_from_file_location("bouldermesh_volunteer_nap", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    clock, calls = [1000.0], []
    v = mod.Volunteer.__new__(mod.Volunteer)
    v.server = types.SimpleNamespace(call=lambda path, body, tries=3: calls.append((path, clock[0])))
    mod.time = types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    v.nap(1500)
    assert calls == [("/volunteer/api/alive", 1600), ("/volunteer/api/alive", 2200), ("/volunteer/api/alive", 2500)], calls
    calls.clear()
    v.nap(30)
    assert calls == [], "a short wait ends in an ask for work, which says so"
    print("keeping in touch OK")


def ranked() -> None:
    """Tasks given by what they're for (rank), then searches and videos before details, then oldest first: a regular
    area's harvest before beta, beta before a low-priority area's harvest, whatever order they were asked for in."""
    low = {"p-low"}
    b = volunteers.Broker(TMP / "br" / "v.sqlite", TMP / "br" / "files", lambda *a: None, lambda *a: None,
                          rank=lambda purpose, ref: (2 if ref in low else 0) if purpose == "harvest" else 1)
    for vid, purpose, ref in (("aaaaaaaaaa1", "harvest", "p-low"), ("aaaaaaaaaa2", "beta", "m1"), ("aaaaaaaaaa3", "harvest", "p-low"),
                              ("aaaaaaaaaa4", "harvest", "p-reg"), ("aaaaaaaaaa5", "beta", "m2"), ("aaaaaaaaaa6", "harvest", "p-reg")):
        assert b.want("video", vid, purpose, ref)
        time.sleep(0.01)
    assert b.want("details", "aaaaaaaaaa7", "details", "u1")
    assert b.want("video", "aaaaaaaaaa3", "beta", "m3"), "wanted for beta too: as urgent as beta"
    order = []
    while (t := b.next_task(["video", "details"])):
        order.append(t["video_id"])
        assert "wanted" not in t
        b.q("UPDATE tasks SET state='done' WHERE id=?", t["id"])
    assert order == ["aaaaaaaaaa4", "aaaaaaaaaa6", "aaaaaaaaaa2", "aaaaaaaaaa3", "aaaaaaaaaa5", "aaaaaaaaaa7", "aaaaaaaaaa1"], order
    b.rank = lambda purpose, ref: 1 / 0
    assert b.want("video", "aaaaaaaaaa8", "harvest", "p-reg") and b.next_task(["video"])["video_id"] == "aaaaaaaaaa8", \
        "a rank that fails: oldest first, as before"
    print("ranked OK")


try:
    broker_alone()
    ranked()
    tools_python()
    pacing()
    youtube_health()
    updating()
    forgetting_gone()
    keeping_in_touch()
    cookies()
    if shutil.which("ffmpeg"):
        script_and_broker()
        registering()
        cache_and_harvest()
        through_the_server()
    else:
        print("ffmpeg not installed: skipping the script, the cache and the server")
    print("ALL VOLUNTEER TESTS PASSED")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
