"""Uploaded videos as HLS at a few sizes, so a phone on a slow link plays them at once and the player moves between
sizes as the link allows (hls.js, or the browser's own HLS). The original stays as it was, for beta and for whoever
opens it whole.

A phone's video is about 8 Mbit/s (Johnny can't lead's 720p clips, Dec 4, 2026): the viewer loaded six of them at once
ahead, which on a phone's link took minutes before the one played could start.

    make(src, out, log)     the renditions of src in out/ (master.m3u8, v<k>/), made in a folder beside it, then put in place
    ready(src, out)         whether out/ has them, made from src as it is now
    record(out)             what out/'s were made from (and the crop's plan, for those cropped around the climber)

Where the climber's small in the frame, the video's also made cropped around them (videocrop.py), in out/'s sibling
<name>.crop/, at the sizes the crop has.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import videocrop

VERSION = 1             # how they're made: those of an older one are made again
FILE = "stream.json"    # in out/: {v, src: [bytes, mtime], rungs: [[short side, kbit/s]], size, crop?: videocrop.plan()'s, cropped?: its stamp}
CROP = ".crop"          # a cropped one's folder: out/'s name with this after it
# each rung's short side (a phone's upright video is 720 wide) and its video bitrate, kbit/s; none past the source's size
LADDER = ((360, 600), (540, 1200), (720, 2400), (1080, 4500))
AUDIO_K = 96
SEGMENT_S = 2           # a keyframe every this many seconds in every rung, so the player can change size between any two
THREADS = 1             # the server's two cores are the site's too


def probe(src: Path) -> tuple[int, int, bool]:
    """The source's width and height (as shown: rotation applied), and whether it has sound."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:stream_side_data=rotation:stream_tags=rotate",
                          "-of", "json", str(src)], capture_output=True, text=True, timeout=120, check=True).stdout
    streams = json.loads(out).get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v:
        raise ValueError("no video stream")
    w, h = int(v["width"]), int(v["height"])
    rot = (v.get("tags") or {}).get("rotate") or next((d.get("rotation") for d in v.get("side_data_list") or [] if "rotation" in d), 0)
    if abs(int(float(rot or 0))) % 180 == 90:
        w, h = h, w
    return w, h, any(s.get("codec_type") == "audio" for s in streams)


def rungs(w: int, h: int) -> list[tuple[int, int]]:
    """The rungs a w x h video gets: those no bigger than it, and at least the smallest."""
    short = min(w, h)
    got = [r for r in LADDER if r[0] <= short]
    return got or [LADDER[0]]


def _stamp(src: Path) -> list:
    st = src.stat()
    return [st.st_size, int(st.st_mtime)]


def record(out: Path) -> dict | None:
    try:
        return json.loads((out / FILE).read_text())
    except (OSError, ValueError):
        return None


def ready(src: Path, out: Path, crop: dict | None | bool = True) -> bool:
    """Whether out/ has src's renditions, made from it as it is now; crop: the plan they're to be cropped by (None:
    not cropped), or True for either."""
    rec = record(out)
    return bool(rec) and rec.get("v") == VERSION and rec.get("src") == _stamp(src) and (out / "master.m3u8").is_file() \
        and (crop is True or rec.get("cropped") == videocrop.stamp(crop))


def make(src: Path, out: Path, log=print, nice: bool = True, crop: dict | None = None) -> dict:
    """src's renditions (rungs()) as HLS in out/: master.m3u8 naming v0/ (smallest) on up, each 2 s fMP4 segments with
    keyframes at the same times, timed from 0 as the original is (so beta's times hold); cropped by crop
    (videocrop.plan()'s), if given, at the sizes the crop has. Made in out's sibling folder, then put in its place.
    Returns its record."""
    w, h, sound = probe(src)
    cw, ch = videocrop.size(crop, w, h) if crop else (w, h)
    got = rungs(cw, ch)
    tmp = out.with_name(out.name + ".making")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    split = f"[0:v]{videocrop.filter(crop, w, h) + ',' if crop else ''}split={len(got)}" + "".join(f"[s{k}]" for k in range(len(got))) + ";"
    # the short side to the rung's, the long side in proportion (even)
    scales = ";".join(f"[s{k}]scale={'-2:' + str(r) if w > h else str(r) + ':-2'}[o{k}]" for k, (r, _) in enumerate(got))
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-filter_complex", split + scales]
    for k, (r, kb) in enumerate(got):
        cmd += ["-map", f"[o{k}]", f"-c:v:{k}", "libx264", f"-b:v:{k}", f"{kb}k", f"-maxrate:v:{k}", f"{int(kb * 1.3)}k",
                f"-bufsize:v:{k}", f"{kb * 2}k"]
        if sound:
            cmd += ["-map", "0:a:0"]
    cmd += ["-preset", "veryfast", "-profile:v", "main", "-pix_fmt", "yuv420p", "-threads", str(THREADS),
            "-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT_S})", "-sc_threshold", "0"]
    if sound:
        cmd += ["-c:a", "aac", "-b:a", f"{AUDIO_K}k", "-ac", "2"]
    stream_map = " ".join(f"v:{k},a:{k}" if sound else f"v:{k}" for k in range(len(got)))
    cmd += ["-f", "hls", "-hls_time", str(SEGMENT_S), "-hls_playlist_type", "vod", "-hls_segment_type", "fmp4",
            "-hls_flags", "independent_segments", "-master_pl_name", "master.m3u8", "-var_stream_map", stream_map,
            "-hls_segment_filename", str(tmp / "v%v" / "s%04d.m4s"), "-hls_fmp4_init_filename", "init.mp4",
            str(tmp / "v%v" / "index.m3u8")]
    stamp = _stamp(src)
    subprocess.run(cmd, check=True, timeout=6 * 3600, preexec_fn=(lambda: os.nice(19)) if nice else None)
    rec = {"v": VERSION, "src": stamp, "rungs": [list(r) for r in got], "size": [w, h],
           **({"crop": crop, "cropped": videocrop.stamp(crop)} if crop else {})}
    (tmp / FILE).write_text(json.dumps(rec))
    old = out.with_name(out.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if out.exists():
        out.rename(old)
    tmp.rename(out)
    shutil.rmtree(old, ignore_errors=True)
    log(f"stream: {src.name}: {', '.join(f'{r}p' for r, _ in got)} made{f' (cropped to {cw}x{ch})' if crop else ''}")
    return rec


CONTENT_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".m4s": "video/iso.segment", ".mp4": "video/mp4"}
