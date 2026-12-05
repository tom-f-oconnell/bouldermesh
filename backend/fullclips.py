"""Full-size clips: short windows of a YouTube video at its full size (up to 2160p), fetched by volunteers' scripts
(from version 19, kind "clips": volunteers.py), for work that looks closely at a few moments, such as hands on holds.

A whole video at its full size is gigabytes of a volunteer's sending (devasks.py's `full`); a few seconds around each
moment that matters is a small part of that. yt-dlp fetches only those windows (its --download-sections, which reads
only the parts of the file it needs), and the server keeps them beside whole full-size videos:

    <root>/<id>/<t0>-<t1>.<ext>    a clip of the video from t0 to t1 seconds (as asked: the file may start a little
                                   before t0, at the keyframe before it)
    <root>/<id>/details.json       the video's details, once
    <root>/<id>/keep.json          windows whose clips are kept however long they go unused (keep()): holds' close-ups,
                                   for a hold's detail mesh made later

A clip's time (its mtime) is when it came or was last used (clips() with used=True): tidy() deletes those unused for
CLIP_DAYS, unless they overlap a kept window. Nothing here knows the broker or the server: they pass the root (server.py's FULL_VIDEOS) and what they know.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

GAP = 3.0           # windows nearer than this (seconds) are fetched as one: each window costs a seek and a keyframe's lead
CAP = 120.0         # seconds of clips of one video, here or coming, at most
WHOLE_SHARE = 0.6   # windows covering more of a video than this are asked for as the span that covers them all
CLIP_DAYS = 30      # a clip nobody has used for this long is deleted (tidy())
MOST_WINDOWS = 40   # of one ask
NAME = re.compile(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\.([a-z0-9]{2,5})")
DETAILS = "details.json"
KEEP = "keep.json"


def num(t: float) -> str:
    """A time as a clip's name has it: seconds, to the millisecond, without trailing zeros."""
    return f"{float(t):.3f}".rstrip("0").rstrip(".")


def clean(windows) -> list[tuple[float, float]]:
    """Windows as given (lists of [t0, t1] seconds), those that make sense (0 <= t0 < t1), MOST_WINDOWS at most."""
    out = []
    for w in windows or []:
        try:
            t0, t1 = float(w[0]), float(w[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if 0 <= t0 < t1 < 10**6 and t0 == t0 and t1 == t1:
            out.append((round(t0, 3), round(t1, 3)))
    return out[:MOST_WINDOWS]


def merge(windows, gap: float = GAP) -> list[tuple[float, float]]:
    """Windows in time order, those overlapping or nearer than gap joined into one."""
    out: list[list[float]] = []
    for t0, t1 in sorted(clean(windows)):
        if out and t0 <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], t1)
        else:
            out.append([t0, t1])
    return [(a, b) for a, b in out]


def subtract(windows, have) -> list[tuple[float, float]]:
    """What of windows isn't covered by have (both lists of (t0, t1))."""
    left = merge(windows, 0)
    for h0, h1 in merge(have, 0):
        nxt = []
        for t0, t1 in left:
            if h1 <= t0 or h0 >= t1:
                nxt.append((t0, t1))
                continue
            if t0 < h0:
                nxt.append((t0, h0))
            if h1 < t1:
                nxt.append((h1, t1))
        left = nxt
    return [(t0, t1) for t0, t1 in left if t1 - t0 >= 0.05]


def total(windows) -> float:
    return sum(t1 - t0 for t0, t1 in merge(windows, 0))


def plan(windows, have=(), duration: float | None = None, cap: float = CAP, gap: float = GAP) -> list[tuple[float, float]]:
    """What to ask for of a video: the windows not already here or coming (have), joined where near (merge()); where
    they cover more than WHOLE_SHARE of the video, the one span covering them all; and in all, no more than cap seconds
    with what's here or coming, cut at the end (the earliest moments kept)."""
    want = merge(subtract(windows, have), gap)
    if not want:
        return []
    if duration and total(want) > WHOLE_SHARE * duration:
        want = subtract([(want[0][0], min(want[-1][1], duration))], have)
    budget, out = cap - total(have), []
    for t0, t1 in want:
        if budget < 0.5:
            break
        t1 = min(t1, t0 + budget)
        out.append((t0, t1))
        budget -= t1 - t0
    return out


def clips(root: Path, video_id: str, used: bool = False) -> list[tuple[float, float, Path]]:
    """A video's clips here, (t0, t1, path) in time order; with used, each counted as used now (tidy() keeps it)."""
    d = root / video_id
    out = []
    for f in d.iterdir() if d.is_dir() else []:
        m = NAME.fullmatch(f.name)
        if m and f.is_file():
            out.append((float(m[1]), float(m[2]), f))
            if used:
                try:
                    os.utime(f)
                except OSError:
                    pass
    return sorted(out, key=lambda c: (c[0], c[1]))


def covering(root: Path, video_id: str, t: float, used: bool = True) -> Path | None:
    """The clip that covers time t of a video, or None; with used, it alone counted as used now."""
    found = next((p for t0, t1, p in clips(root, video_id) if t0 <= t <= t1), None)
    if found and used:
        try:
            os.utime(found)
        except OSError:
            pass
    return found


def store(root: Path, video_id: str, got: list[tuple[float, float, Path]], details: dict | None) -> list[Path]:
    """Clips come from a volunteer, moved in as <t0>-<t1>.<ext>, and the video's details written once. Returns where."""
    d = root / video_id
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for t0, t1, f in got:
        dest = d / f"{num(t0)}-{num(t1)}{f.suffix.lower()}"
        for old in d.glob(f"{num(t0)}-{num(t1)}.*"):
            old.unlink(missing_ok=True)
        shutil.move(str(f), dest)
        os.utime(dest)
        out.append(dest)
    if details and not (d / DETAILS).exists():
        tmp = d / (DETAILS + ".tmp")
        tmp.write_text(json.dumps(details))
        tmp.replace(d / DETAILS)
    return out


def kept(root: Path, video_id: str) -> list[tuple[float, float]]:
    """The windows of a video whose clips tidy() leaves however long they go unused (keep())."""
    try:
        return clean(json.loads((root / video_id / KEEP).read_text()))
    except (OSError, ValueError):
        return []


def keep(root: Path, video_id: str, windows) -> None:
    """Keep a video's clips over these windows however long they go unused, with those kept already."""
    d = root / video_id
    d.mkdir(parents=True, exist_ok=True)
    now = merge([*kept(root, video_id), *clean(windows)], 0)
    if now != kept(root, video_id):
        tmp = d / (KEEP + ".tmp")
        tmp.write_text(json.dumps([list(w) for w in now]))
        tmp.replace(d / KEEP)


def tidy(root: Path, days: float = CLIP_DAYS, now: float | None = None) -> int:
    """Delete clips nobody has used for days (by their time: clips()), but those over a kept window (keep()), and a
    video's folder once none is left. Whole full-size videos (<root>/<id>.<ext>) are left alone: they're deleted by
    hand. Returns the bytes freed."""
    cut, freed = (now or time.time()) - days * 86400, 0
    for d in root.iterdir() if root.is_dir() else []:
        if not d.is_dir():
            continue
        hold = kept(root, d.name)
        for t0, t1, f in clips(root, d.name):
            if any(t0 < b and a < t1 for a, b in hold):
                continue
            try:
                st = f.stat()
                if st.st_mtime < cut:
                    f.unlink()
                    freed += st.st_size
            except OSError:
                pass
        if not clips(root, d.name) and not hold:     # kept windows are asked for before their clips come
            for f in d.glob("*"):
                if f.name in (DETAILS, DETAILS + ".tmp"):
                    f.unlink(missing_ok=True)
            try:
                d.rmdir()
            except OSError:
                pass    # something else in it: left as it is
    return freed
