"""Uploaded videos' HLS renditions (backend/videostream.py): the sizes a video gets, made from a short test video,
keyframes in step, timed from 0, and made again once the video changes."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import videostream as vs  # noqa: E402

assert vs.rungs(720, 1280) == [(360, 600), (540, 1200), (720, 2400)], "a phone's upright 720p: none bigger than it"
assert vs.rungs(1920, 1080)[-1] == (1080, 4500) and vs.rungs(320, 240) == [(360, 600)], "the smallest at least"
print("rungs OK")

tmp = Path(tempfile.mkdtemp())
src = tmp / "clip.mov"
subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=540x960:rate=30:duration=5", "-f", "lavfi",
                "-i", "sine=frequency=440:duration=5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)], check=True)
out = tmp / "stream" / "clip.mov"
assert not vs.ready(src, out)
rec = vs.make(src, out, log=lambda s: None, nice=False)
assert rec["rungs"] == [[360, 600], [540, 1200]] and rec["size"] == [540, 960], rec
assert vs.ready(src, out) and not out.with_name("clip.mov.making").exists()
master = (out / "master.m3u8").read_text()
assert master.count("#EXT-X-STREAM-INF") == 2 and "v0/index.m3u8" in master and "RESOLUTION=360x640" in master, master
for k in (0, 1):
    pl = (out / f"v{k}" / "index.m3u8").read_text()
    assert pl.count("#EXTINF:2.0") == 2 and "#EXT-X-MAP" in pl and "#EXT-X-ENDLIST" in pl, pl
probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=start_time,duration", "-of", "json",
                                   str(out / "v0" / "index.m3u8")], capture_output=True, text=True, check=True).stdout)["format"]
assert float(probe["start_time"]) < 0.1 and abs(float(probe["duration"]) - 5) < 0.2, probe
print("made OK")

st = src.stat()
os.utime(src, (st.st_atime, st.st_mtime + 10))
assert not vs.ready(src, out), "the video changed: made again"
print("ALL VIDEOSTREAM TESTS PASSED")
