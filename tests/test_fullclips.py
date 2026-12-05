#!/usr/bin/env python3
"""Full-size clips (backend/fullclips.py): windows of a video planned, merged and capped; given only to volunteers'
scripts that fetch them; the script against the broker with a stand-in for yt-dlp; delivered clips stored, found and
tidied; a dev ask's --window through the whole server; and the real yt-dlp's --download-sections against a local file
served by Python's http.server (with Range requests, as YouTube's video servers take), fetching a fraction of its
bytes. Offline: nothing is fetched from YouTube. Needs ffmpeg; the last part needs yt-dlp too, and is skipped without.

    python3 tests/test_fullclips.py
"""
from __future__ import annotations

import http.server
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="bouldermesh-fullclips-"))
os.environ["DATA_DIR"] = str(TMP / "data")
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "deploy"))
import ask  # noqa: E402
import devasks  # noqa: E402
import fullclips  # noqa: E402
import volunteers  # noqa: E402

SCRIPT = ROOT / "volunteer" / "bouldermesh_volunteer.py"
SCRIPT_VERSION = int(re.search(r"^VERSION = (\d+)", SCRIPT.read_text(), re.M)[1])
VID = "cccccccccc1"
# yt-dlp's stand-in: each --download-sections "*a-b" cut from FAKE_VIDEO by ffmpeg, named as yt-dlp names them
FAKE_YTDLP = '''#!/usr/bin/env python3
import json, os, subprocess, sys
args = sys.argv[1:]
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
url = args[-1]
info = {"id": url[-11:], "title": "Hands on holds", "uploader": "a climber", "duration": float(os.environ["FAKE_DURATION"]),
        "webpage_url": url, "width": 320, "height": 240,
        "formats": [{"format_id": "313", "vcodec": "vp09", "height": 2160, "width": 3840, "filesize": 4000000000,
                     "url": "https://rr1---sn.googlevideo.com/videoplayback?ip=203.0.113.9"}]}
if "-J" in args:
    print(json.dumps(info)); sys.exit(0)
for i, a in enumerate(args):
    if a == "--download-sections":
        t0, t1 = (float(x) for x in args[i + 1].lstrip("*").split("-"))
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(t0), "-t", str(t1 - t0), "-i", os.environ["FAKE_VIDEO"],
                        "-c", "copy", f"clip.{t0}-{t1}.mp4"], check=True)
json.dump(info, open("video.info.json", "w"))
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_video(path: Path, seconds: int, size: str = "320x240", rate: int = 10, extra=()) -> Path:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size={size}:rate={rate}",
                    "-pix_fmt", "yuv420p", "-g", str(rate), *extra, str(path)], check=True)
    return path


def due(home: Path) -> None:
    f = home / "state.json"
    if f.exists():
        f.write_text(json.dumps({**json.loads(f.read_text()), "video_gap": 0}))


# --- planning windows --------------------------------------------------------------------------------------------
def planning() -> None:
    assert fullclips.merge([[10, 12], [13, 14], [30, 31], ["x", 1], [5, 4], [-1, 2]]) == [(10, 14), (30, 31)], "near ones joined, nonsense dropped"
    assert fullclips.merge([[10, 12], [16, 17]], gap=3) == [(10, 12), (16, 17)]
    assert fullclips.subtract([(0, 10)], [(2, 3), (5, 20)]) == [(0, 2), (3, 5)]
    assert fullclips.plan([[10, 14], [70, 75]], have=[(9, 15)]) == [(70, 75)], "only what isn't here or coming"
    assert fullclips.plan([[10, 14]], have=[(9, 15)]) == [], "all here: nothing asked"
    # capped: 120 s of a video at most, the earliest moments kept, what's here counted in
    got = fullclips.plan([[i * 100, i * 100 + 30] for i in range(6)], duration=3600)
    assert got == [(0, 30), (100, 130), (200, 230), (300, 330)] and fullclips.total(got) == 120, got
    got = fullclips.plan([[i * 100, i * 100 + 30] for i in range(6)], have=[(1000, 1100)], duration=3600)
    assert fullclips.total(got) == 20 and got == [(0, 20)], got
    # covering most of a short video: the span that covers them all (one seek, no gaps), still capped
    got = fullclips.plan([[0, 10], [15, 30], [35, 50]], duration=60)
    assert got == [(0, 50)], got
    got = fullclips.plan([[0, 50], [100, 170], [180, 200]], duration=210)
    assert got == [(0, 120)], got
    assert fullclips.plan([[0, 10], [20, 30]], duration=None) == [(0, 10), (20, 30)], "a length unknown: as they are"
    assert fullclips.num(12.5) == "12.5" and fullclips.num(3.0) == "3" and fullclips.num(1.23456) == "1.235"
    print("planning OK")


# --- the broker: who's given clips, and what comes back ----------------------------------------------------------
def broker() -> None:
    root, got = TMP / "full", []

    def delivered(t, p, info):
        got.append((t, info))
        if t["kind"] == "clips":
            fullclips.store(root, t["video_id"], [(a, b, p / n) for a, b, n in info["clips"]], {"title": info["title"]})
    b = volunteers.Broker(TMP / "b" / "v.sqlite", TMP / "b" / "files", delivered, lambda purpose, ref: None)
    old = b.volunteer(b.add("Old")["token"])
    new = b.volunteer(b.add("New")["token"])
    assert not b.can_clip(), "nobody's script has asked for clips"
    assert not b.want("clips", VID, "body", "m1"), "clips only by want_clips()"
    assert b.want_clips(VID, [[10, 14], [12, 16], [60, 62]], "body", "m1")
    assert b.clip_windows(VID) == [(10, 16), (60, 62)]
    assert b.want_clips(VID, [[100, 101]], "body", "m2") and len(b.q("SELECT id FROM tasks WHERE kind='clips'")) == 1, "added to the queued one"
    assert b.clip_windows(VID) == [(10, 16), (60, 62), (100, 101)]
    assert not b.want_clips("not-an-id", [[1, 2]], "body", "m1") and not b.want_clips(VID, [], "body", "m1")
    # a script before CLIPS_VERSION, though it names clips among its kinds, isn't given them: it'd fetch the whole video
    r = b.work(old, "203.0.113.1", f"script {volunteers.CLIPS_VERSION - 1}, yt-dlp x", kinds=["video", "details", "clips"])
    assert "task" not in r and not b.can_clip(), r
    r = b.work(new, "203.0.113.2", f"script {volunteers.CLIPS_VERSION}, yt-dlp x", kinds=["video", "details"])
    assert "task" not in r and not b.can_clip(), "one without ffmpeg doesn't name clips"
    r = b.work(new, "203.0.113.2", f"script {volunteers.CLIPS_VERSION}, yt-dlp x", kinds=["video", "details", "clips"])
    t = r["task"]
    assert t["kind"] == "clips" and t["windows"] == [[10, 16], [60, 62], [100, 101]] and t["format"] == volunteers.CLIPS_FORMAT, t
    assert "max_filesize" not in t, "the whole video's size doesn't matter"
    assert b.can_clip()
    # counted with videos: at one video an hour, no clips after a video
    third = b.volunteer(b.add("Third", per_hour=1)["token"])
    b.q("INSERT INTO given(volunteer,ip,at,kind) VALUES(?,?,?,'video')", third["id"], "203.0.113.3", time.time())
    assert b.want_clips("fffffffffff", [[1, 2]], "body", "m1")
    r = b.work(third, "203.0.113.3", f"script {volunteers.CLIPS_VERSION}", kinds=["clips"])
    assert "task" not in r and "1 video an hour" in r["why"], r
    # the clips come as one zip, each checked against what was asked
    src = make_video(TMP / "src.mp4", 120)
    clips_dir = TMP / "made"
    clips_dir.mkdir()
    for a, bb in ((10, 16), (60, 62)):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(a), "-t", str(bb - a), "-i", str(src), "-c", "copy",
                        str(clips_dir / f"{a}-{bb}.mp4")], check=True)

    def send(zpath: Path):
        data = zpath.read_bytes()
        assert b.part(new, t["id"], 0, len(data), "zip", data) == len(data)
        return b.finish(new, t["id"], {"status": "ok", "info": {"title": "Hands", "duration": 120.0}, "came": [320, 240]})
    bad = TMP / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.write(clips_dir / "10-16.mp4", "10-16.mp4")
        z.write(clips_dir / "60-62.mp4", "300-302.mp4")
    assert send(bad) == {"ok": False} and not got, "a clip that wasn't asked for"
    row = b.q("SELECT state, error, tries FROM tasks WHERE id=?", t["id"], one=True)
    assert row["state"] == "queued" and "wasn't asked for" in row["error"], row
    assert not list((TMP / "b" / "files").iterdir()), "nothing left of it"
    b.q("UPDATE volunteers SET per_hour=NULL WHERE id=?", new["id"])
    b.q("DELETE FROM given")
    t = b.work(new, "203.0.113.2", f"script {volunteers.CLIPS_VERSION}", kinds=["clips"])["task"]
    with zipfile.ZipFile(TMP / "wrong.zip", "w") as z:
        z.write(src, "10-16.mp4")      # the whole video in a window's name
    assert send(TMP / "wrong.zip") == {"ok": False} and "s long, not 6.0 s" in b.q("SELECT error FROM tasks WHERE id=?", t["id"], one=True)["error"]
    b.q("DELETE FROM given")
    t = b.work(new, "203.0.113.2", f"script {volunteers.CLIPS_VERSION}", kinds=["clips"])["task"]
    good = TMP / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.write(clips_dir / "10-16.mp4", "10-16.mp4")
        z.write(clips_dir / "60-62.mp4", "60-62.mp4")
    assert send(good) == {"ok": True}
    task, info = got[0]
    assert task["kind"] == "clips" and info["clips"] == [[10.0, 16.0, "10-16.mp4"], [60.0, 62.0, "60-62.mp4"]], info
    assert b.clip_windows(VID) == [], "done"
    assert sorted(p.name for p in (root / VID).iterdir()) == ["10-16.mp4", "60-62.mp4", "details.json"]
    assert not list((TMP / "b" / "files").iterdir()), "the unpacked folder went once delivered"
    # what's here: found by time, and counted as used when looked up for use
    found = fullclips.clips(root, VID)
    assert [(a, bb, p.name) for a, bb, p in found] == [(10.0, 16.0, "10-16.mp4"), (60.0, 62.0, "60-62.mp4")]
    assert fullclips.covering(root, VID, 61.0).name == "60-62.mp4" and fullclips.covering(root, VID, 30) is None
    # tidied: unused for CLIP_DAYS, then the folder once none is left; whole full-size videos left alone
    long_ago = time.time() - (fullclips.CLIP_DAYS + 1) * 86400
    for p in (root / VID).iterdir():
        os.utime(p, (long_ago, long_ago))
    (root / "wwwwwwwwwww.mp4").write_bytes(b"x")
    os.utime(root / "wwwwwwwwwww.mp4", (long_ago, long_ago))
    fullclips.covering(root, VID, 11.0)      # used now: kept
    assert fullclips.tidy(root) > 0 and [p.name for _, _, p in fullclips.clips(root, VID)] == ["10-16.mp4"]
    os.utime(root / VID / "10-16.mp4", (long_ago, long_ago))
    fullclips.tidy(root)
    assert not (root / VID).exists() and (root / "wwwwwwwwwww.mp4").exists()
    # kept windows (holds' close-ups): their clips stay however long unused, and the list before any clip has come
    fullclips.keep(root, "kkkkkkkkkkk", [[5, 9]])
    fullclips.keep(root, "kkkkkkkkkkk", [[8, 12], [40, 41]])
    assert fullclips.kept(root, "kkkkkkkkkkk") == [(5.0, 12.0), (40.0, 41.0)]
    fullclips.tidy(root)
    assert fullclips.kept(root, "kkkkkkkkkkk"), "a keep list waits for its clips"
    for name in ("6-10.mp4", "20-22.mp4"):
        (root / "kkkkkkkkkkk" / name).write_bytes(b"x")
        os.utime(root / "kkkkkkkkkkk" / name, (long_ago, long_ago))
    fullclips.tidy(root)
    assert [p.name for _, _, p in fullclips.clips(root, "kkkkkkkkkkk")] == ["6-10.mp4"]
    # clips that failed lately aren't asked for again; a video gone for good isn't either
    b.q("UPDATE tasks SET state='failed', finished=?, error='x' WHERE kind='clips'", time.time())
    assert not b.want_clips(VID, [[1, 2]], "body", "m3")
    b.q("INSERT INTO tasks(id,kind,video_id,state,created,finished,error) VALUES('aaaaaaaaaaaa','video','ddddddddddd','failed',?,?,"
        "'ERROR: Private video')", time.time(), time.time())
    assert not b.want_clips("ddddddddddd", [[1, 2]], "body", "m3") and b.want_clips("eeeeeeeeeee", [[1, 2]], "body", "m3")
    print("broker OK")


# --- the script, against the broker ------------------------------------------------------------------------------
def script() -> None:
    assert SCRIPT_VERSION >= volunteers.CLIPS_VERSION
    video = make_video(TMP / "fake30.mp4", 30)
    fake = TMP / "fake-yt-dlp"
    fake.write_text(FAKE_YTDLP)
    fake.chmod(0o755)
    got = []
    b = volunteers.Broker(TMP / "s" / "v.sqlite", TMP / "s" / "files",
                          lambda t, p, i: got.append((t, sorted(x.name for x in p.iterdir()) if p else None, i)), lambda purpose, ref: None)
    port = free_port()
    httpd = volunteers.serve(b, "127.0.0.1", port, log=lambda line: None)
    token = b.add("tester")["token"]
    env = {**os.environ, "FAKE_VIDEO": str(video), "FAKE_LOG": str(TMP / "fake.log"), "FAKE_DURATION": "30"}

    def volunteer() -> str:
        due(TMP / "home")
        r = subprocess.run([sys.executable, str(SCRIPT), "--server", f"http://127.0.0.1:{port}", "--token", token, "--agree", "--once",
                            "--yt-dlp", str(fake), "--home", str(TMP / "home")], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout
    try:
        out = volunteer()
        assert "nothing to do" in out and b.can_clip(), out
        assert b.want_clips("ccccccccccc", [[2, 4], [5, 6], [20, 23]], "body", "m1")
        out = volunteer()
        assert "fetching 2 clip(s) of 7 s in all, at full size" in out and "sent" in out, out
        args = json.loads((TMP / "fake.log").read_text().splitlines()[-1])
        assert args.count("--download-sections") == 2 and "*2-6" in args and "*20-23" in args, "near windows joined: " + str(args)
        assert "--max-filesize" not in args and args[-1] == "https://www.youtube.com/watch?v=ccccccccccc"
        t, names, info = got[0]
        assert t["kind"] == "clips" and names == ["2-6.mp4", "20-23.mp4"] and info["title"] == "Hands on holds", (names, info)
        assert info["came"] == [320, 240] and "203.0.113.9" not in json.dumps(info)
        state = json.loads((TMP / "home" / "state.json").read_text())
        assert len(state["fetched"]) == 1, "counted as a video"
        assert not (TMP / "home" / "work").exists()
    finally:
        httpd.shutdown()
    print("script OK")


# --- a dev ask's windows ------------------------------------------------------------------------------------------
def dev_ask() -> None:
    rec = ask.build("Hands", "me", [], [], [], 1.0, full=["ccccccccccc"], windows=["61-64", "1:30-1:35.5"])
    assert rec["clips"] == {"ccccccccccc": [[61.0, 64.0], [90.0, 95.5]]} and rec["full"] == [], rec
    for bad in (["3-2"], ["x-4"], ["5"]):
        try:
            ask.build("Hands", "me", [], [], [], 1.0, full=["ccccccccccc"], windows=bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    try:
        ask.build("Hands", "me", [], [], [], 1.0, windows=["1-2"])
        raise AssertionError("a window of no video")
    except ValueError:
        pass
    root = TMP / "asks"
    (root / "20261204-000000-hands").mkdir(parents=True)
    (root / "20261204-000000-hands" / "ask.json").write_text(json.dumps({**rec, "at": time.time()}))
    got = devasks.read(root, "20261204-000000-hands")
    assert got["items"] == [("clips", "ccccccccccc:61-64,90-95.5")], got
    print("dev ask OK")


def through_the_server() -> None:
    """A dev ask of windows, through the server: asked of a volunteer whose script fetches clips, and stored."""
    data = TMP / "server"
    port, admin_port, vport = free_port(), free_port(), free_port()
    env = {**os.environ, "DATA_DIR": str(data), "PORT": str(port), "HOST": "127.0.0.1", "ADMIN_PORT": str(admin_port),
           "VOLUNTEER_PORT": str(vport), "VOLUNTEER_URL": "https://rocks.example", "HTTP_MIN_INTERVAL": "0", "STOP_WAIT_MINUTES": "0.1",
           "DOWNLOAD_AHEAD": "0"}
    for k in ("EDIT_TOKEN", "READ_ONLY", "YOUTUBE_VIA", "DEBUG_DIR"):
        env.pop(k, None)
    proc = subprocess.Popen([sys.executable, str(ROOT / "backend" / "server.py")], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    admin, vbase = f"http://127.0.0.1:{admin_port}", f"http://127.0.0.1:{vport}"

    def call(url, body=None):
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    try:
        for _ in range(200):
            try:
                assert json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1).read())["started"]
                break
            except Exception:
                time.sleep(0.1)
        token = call(admin + "/api/admin/actions/volunteer-add", {"name": "Dana"})["token"]
        renv = {**os.environ, "FAKE_VIDEO": str(TMP / "fake30.mp4"), "FAKE_LOG": str(TMP / "fake3.log"), "FAKE_DURATION": "30"}

        def volunteer() -> str:
            due(TMP / "home3")
            r = subprocess.run([sys.executable, str(SCRIPT), "--server", vbase, "--token", token, "--agree", "--once",
                                "--yt-dlp", str(TMP / "fake-yt-dlp"), "--home", str(TMP / "home3")], env=renv, capture_output=True,
                               text=True, timeout=120)
            assert r.returncode == 0, r.stdout + r.stderr
            return r.stdout
        assert "nothing to do" in volunteer()     # its script says it fetches clips
        asks = data / "debug" / "asks" / "20261204-000000-hands"
        asks.mkdir(parents=True)
        (asks / "ask.json").write_text(json.dumps({**ask.build("Hands", "me", [], [], [], time.time(), full=["ccccccccccc"],
                                                               windows=["3-5", "21-24"])}))
        status = {}
        for _ in range(80):     # the server looks every 20 s
            try:
                status = json.loads((asks / "status.json").read_text())
                if status["items"][0]["state"] != "refused":
                    break
            except (OSError, ValueError, KeyError, IndexError):
                pass
            time.sleep(0.5)
        assert status["items"][0]["state"] == "queued", status
        out = volunteer()
        assert "fetching 2 clip(s)" in out and "sent" in out, out
        d = data / "cache" / "videos-full" / "ccccccccccc"
        assert sorted(p.name for p in d.iterdir()) == ["21-24.mp4", "3-5.mp4", "details.json"], list(d.iterdir())
        assert json.loads((d / "details.json").read_text())["title"] == "Hands on holds"
        for _ in range(80):
            status = json.loads((asks / "status.json").read_text())
            if status["items"][0]["state"] == "here":
                break
            time.sleep(0.5)
        item = status["items"][0]
        assert item["state"] == "here" and [f["file"] for f in item["files"]] == ["3-5.mp4", "21-24.mp4"], item
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
    print("through the server OK")


# --- the real yt-dlp, against a local file -----------------------------------------------------------------------
class RangeHandler(http.server.SimpleHTTPRequestHandler):
    """Python's http.server, with Range requests (as YouTube's video servers take), counting the bytes it sends: in
    answer to them (ranged: what ffmpeg reads, as it would from YouTube), and to plain requests (sniffed: yt-dlp's
    generic extractor looking at what the address is, which YouTube's extractor doesn't do)."""
    ranged = sniffed = requests = 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.translate_path(self.path)
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if not os.path.isfile(path) or not m:
            return super().do_GET()
        size = os.path.getsize(path)
        a = int(m[1]) if m[1] else max(0, size - int(m[2]))
        end = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
        if a >= size:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        self.send_response(206)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {a}-{end}/{size}")
        self.send_header("Content-Length", str(end - a + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(a)
            left = end - a + 1
            try:
                while left > 0:
                    chunk = f.read(min(left, 1 << 16))
                    self.wfile.write(chunk)
                    left -= len(chunk)
                    RangeHandler.ranged += len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
        RangeHandler.requests += 1

    def copyfile(self, src, dst):
        while True:
            chunk = src.read(1 << 16)
            if not chunk:
                return
            try:
                dst.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return
            RangeHandler.sniffed += len(chunk)


def real_ytdlp() -> None:
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        print("yt-dlp not installed: skipping the real --download-sections check")
        return
    spec = importlib.util.spec_from_file_location("bouldermesh_volunteer_clips", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    served = TMP / "served"
    served.mkdir()
    big = served / "test.mp4"     # 1080p at about 6 Mb/s (YouTube's 2160p is 15-25), as YouTube's mp4s: index first
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=duration=120:size=1920x1080:rate=30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "6M", "-g", "60", "-movflags", "+faststart", "-threads", "4",
                    str(big)], check=True)
    whole = big.stat().st_size
    handler = lambda *a, **k: RangeHandler(*a, directory=str(served), **k)  # noqa: E731
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", free_port()), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        for windows in ([(10, 14), (70, 75.5)], [(30, 32)], [(5, 15), (40, 50), (90, 100)]):
            work = TMP / f"work-{len(list(TMP.glob('work-*')))}"
            work.mkdir()
            RangeHandler.ranged = RangeHandler.sniffed = RangeHandler.requests = 0
            args = [ytdlp, *mod.clip_args("bv*/b", mod.clip_windows(windows), shutil.which("ffmpeg")),
                    f"http://127.0.0.1:{httpd.server_address[1]}/test.mp4"]
            r = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=300)
            assert r.returncode == 0, r.stderr[-2000:]
            found = mod.clip_files(work, mod.clip_windows(windows))
            assert len(found) == len(windows) and (work / "video.info.json").exists(), (list(work.iterdir()), r.stderr[-1000:])
            secs = sum(b - a for a, b in windows)
            kept = sum(f.stat().st_size for _, f in found)
            print(f"  {secs:4.1f} s of 120 s in {len(windows)} window(s): ffmpeg fetched {RangeHandler.ranged / 1e6:.1f} MB of "
                  f"{whole / 1e6:.1f} MB ({100 * RangeHandler.ranged / whole:.0f}%) in {RangeHandler.requests} range requests, for "
                  f"{kept / 1e6:.1f} MB of clips; yt-dlp's look at the address {RangeHandler.sniffed / 1e6:.1f} MB")
            assert RangeHandler.ranged < 0.5 * whole, "only a fraction of the file"
            for (a, b), f in found:
                n = volunteers.probe_duration(f)
                assert n is not None and b - a - 1 <= n <= b - a + 3, (a, b, n)
    finally:
        httpd.shutdown()
    print("real yt-dlp OK")


try:
    planning()
    dev_ask()
    if shutil.which("ffmpeg"):
        broker()
        script()
        through_the_server()
        real_ytdlp()
    else:
        print("ffmpeg not installed: skipping the broker, the script and the server")
    print("ALL FULL-SIZE CLIP TESTS PASSED")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
