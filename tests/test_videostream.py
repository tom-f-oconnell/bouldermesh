"""Uploaded videos' HLS renditions (backend/videostream.py): the sizes a video gets, made from a short test video,
keyframes in step, timed from 0, and made again once the video changes; and those cropped around a small climber
(backend/videocrop.py): when a video's cropped, the window following them, and made at the crop's sizes."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import videocrop as vc  # noqa: E402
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


def person(t, x, y, tall, who=0):
    """beta's frame of someone `tall` (a share of the frame's height) at (x, y), in a 540x960 frame scaled to 720 high as
    beta's are."""
    pw, ph = 405, 720
    kp = [[(x + dx * tall / 4) * pw, (y + dy * tall / 2) * ph] for dx, dy in
          [(0, -1), (-1, -0.5), (1, -0.5), (-1, 0), (1, 0), (-0.5, 1), (0.5, 1), (0, 0)]]
    return {"t": t, "kp": kp, "sc": [0.9] * len(kp), "who": who}


big = [person(0.25 + i / 2, 0.5, 0.5, 0.6) for i in range(20)]
assert vc.plan(big, 540, 960) is None, "a climber big in the frame: not cropped"
assert vc.plan(big[:4], 540, 960) is None, "too few frames"
# small, climbing from bottom left to top right over 10 s; someone else seen now and then far away isn't followed
small = [person(0.25 + i / 2, 0.3 + 0.02 * i, 0.8 - 0.03 * i, 0.12) for i in range(20)]
stray = [person(3.25 + i / 2, 0.9, 0.95, 0.12, who=1) for i in range(4)]
plan = vc.plan(small + stray, 540, 960)
assert plan and 0.25 <= plan["f"] <= vc.WORTH, plan
for k in plan["keys"]:
    near = min(small, key=lambda f: abs(f["t"] - k[0]))
    cx, cy = near["kp"][7][0] / 405, near["kp"][7][1] / 720
    assert abs(k[1] - cx) < plan["f"] / 2 and abs(k[2] - cy) < plan["f"] / 2, ("the climber in the window", k, cx, cy)
assert plan["keys"][-1][2] < plan["keys"][0][2], "the window rose with them"
assert all(b[1] - a[1] < 0.06 for a, b in zip(plan["keys"], plan["keys"][1:])), "smoothly"
print("plan OK")

out_c = tmp / "stream" / ("clip.mov" + vs.CROP)
assert not vs.ready(src, out_c, plan)
rec = vs.make(src, out_c, log=lambda s: None, nice=False, crop=plan)
assert rec["rungs"] == [[360, 600]] and rec["crop"] == plan, rec
assert vs.ready(src, out_c, plan) and vs.ready(src, out_c) and not vs.ready(src, out_c, {**plan, "f": 0.3}), "made again for another plan"
probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json",
                                   str(out_c / "v0" / "index.m3u8")], capture_output=True, text=True, check=True).stdout)["streams"][0]
assert (probe["width"], probe["height"]) == (360, 640), ("the whole video's shape", probe)
print("cropped OK")
print("ALL VIDEOSTREAM TESTS PASSED")
