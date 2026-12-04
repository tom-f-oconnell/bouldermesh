#!/usr/bin/env python3
"""Ask the server's volunteers for YouTube videos, their details or searches, for an experiment run on this machine.

    python3 deploy/ask.py new "Title" --search "tension board 2 installation" --video D20XS_quEX0 --details Bo8Z5DHvnb0
    python3 deploy/ask.py new "Title" --soon --video D20XS_quEX0     # before harvests' videos, not after: 25 videos at most
    python3 deploy/ask.py new "Title" --full D20XS_quEX0             # at its full size (up to 2160p, 4 GB): 6 an ask at most
    python3 deploy/ask.py new "Title" --full D20XS_quEX0 --window 61-64 --window 1:30-1:35   # only those seconds of it
    python3 deploy/ask.py new "Title" --sizes D20XS_quEX0            # which sizes YouTube has it at: nothing is fetched
    python3 deploy/ask.py status                # every ask, a line each
    python3 deploy/ask.py status <id>           # one ask: each thing it named, and how it stands
    python3 deploy/ask.py get <id> <folder>     # copy what has come: videos, their details, searches' results
    python3 deploy/ask.py close <id>            # done with it: its videos may be moved to the server's backup again

A video is named by its YouTube id or any youtube.com / youtu.be address of it. Nothing is fetched from YouTube here:
the ask is written into the server's debug/asks over SSH (backend/devasks.py), as `bouldermesh` in ~/.ssh/config unless
BM_SERVER says otherwise, and the server asks its volunteers, who bring whole videos (up to 1080p and 500 MB) into its
video cache. `get` copies them from there with rsync, and can be run again as more come. So whoever can sign in to the
server can ask, and there's no token to keep. A volunteer fetches 15 videos an hour at most: ask for what an
experiment needs, not for everything a search found.

A video asked for at its full size is fetched only if it would come bigger than the cache's copy: its sizes are asked
first where no volunteer has said them, and `status` then says "no bigger" of one with nothing more to give. With
--window (seconds, or m:ss), only those windows of each --full video are fetched, as clips (backend/fullclips.py: 120 s
of a video at most, from volunteers' scripts of version 19 with ffmpeg); `get` copies them into <folder>/clips/<id>/.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

ASKS = "bouldermesh/debug/asks"                 # on the server, from its home folder
VIDEOS = "bouldermesh/data/cache/videos"        # its video cache
FULL = "bouldermesh/data/cache/videos-full"     # and the videos asked for at their full size
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
ADDRESS = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,60}")
WAIT_S = 120


def server() -> str:
    return os.environ.get("BM_SERVER", "bouldermesh")


def remote(cmd: str, data: bytes | None = None, wait: float = WAIT_S) -> subprocess.CompletedProcess:
    """Run a shell command on the server, from its home folder."""
    return subprocess.run(["ssh", "-o", "BatchMode=yes", server(), cmd], input=data, capture_output=True, timeout=wait)


def copy(names: list[str], folder: Path, where: str = VIDEOS) -> bool:
    """Copy files of the server's video cache (or of another folder of its, `where`) into a folder, carrying on with
    any half copied before."""
    if not names:
        return True
    progress = ["--info=progress2"] if sys.stdout.isatty() else []      # a line's worth of it only at a terminal
    return subprocess.run(["rsync", "-t", "--partial", *progress, "-e", "ssh -o BatchMode=yes",
                           *[f"{server()}:{where}/{n}" for n in names], f"{folder}/"]).returncode == 0


def video_id(text: str) -> str | None:
    text = text.strip()
    if VIDEO_ID.fullmatch(text):
        return text
    found = ADDRESS.search(text)
    return found[1] if found else None


def new_id(title: str, at: float) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-") or "ask"
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y%m%d-%H%M%S-") + slug


SOON_MOST = 25      # as the server's (devasks.SOON_MOST): an ask of more videos isn't taken ahead of harvests


FULL_MOST = 6       # as the server's (devasks.MOST): videos at their full size in one ask
CLIPS_MOST = 30     # and videos' clips
WINDOWS_MOST = 40   # windows of one video (fullclips.MOST_WINDOWS)


def seconds(text: str) -> float:
    """A time as seconds, or m:ss, or h:mm:ss. Raises ValueError."""
    total = 0.0
    for part in text.strip().split(":"):
        total = total * 60 + float(part)
    if not 0 <= total < 10**6:
        raise ValueError(text)
    return total


def window(text: str) -> list[float]:
    """A window "a-b" (each as seconds() reads it) as [a, b]. Raises ValueError."""
    a, sep, b = text.partition("-")
    try:
        t0, t1 = seconds(a), seconds(b)
    except ValueError:
        t0 = t1 = -1
    if not sep or not 0 <= t0 < t1:
        raise ValueError(f"not a window (a-b, in seconds or m:ss, a before b): {text}")
    return [t0, t1]


def build(title: str, by: str, videos: list[str], details: list[str], searches: list[str], at: float, soon: bool = False,
          full: list[str] | None = None, sizes: list[str] | None = None, windows: list[str] | None = None) -> dict:
    """An ask's record. Raises ValueError for a video that isn't one, an ask for nothing, too many videos to go ahead of
    harvests' (soon), or too many at their full size. With windows ("a-b" each), the full-size videos are asked for
    only in those windows (as clips), each video the same ones."""
    ids = {}
    for name, given in (("videos", videos), ("details", details), ("full", full or []), ("sizes", sizes or [])):
        ids[name] = []
        for v in given:
            vid = video_id(v)
            if not vid:
                raise ValueError(f"not a YouTube video's id or address: {v}")
            ids[name].append(vid)
    words = [re.sub(r"\s+", " ", s).strip() for s in searches]
    if any(not 3 <= len(w) <= 200 for w in words):
        raise ValueError("a search is 3 to 200 characters")
    if not (ids["videos"] or ids["details"] or ids["full"] or ids["sizes"] or words or windows):
        raise ValueError("nothing asked for: name a --video, --full, --details, --sizes or --search")
    spans = [window(w) for w in windows or []]
    if len(spans) > WINDOWS_MOST:
        raise ValueError(f"{WINDOWS_MOST} windows a video at most")
    if spans and not ids["full"]:
        raise ValueError("--window is of the --full videos: name one")
    clips = {vid: spans for vid in dict.fromkeys(ids["full"])} if spans else {}
    if spans:
        if len(clips) > CLIPS_MOST:
            raise ValueError(f"an ask has windows of {CLIPS_MOST} videos at most")
        ids["full"] = []
    if soon and len(set(ids["videos"])) + len(set(ids["full"])) + len(clips) > SOON_MOST:
        raise ValueError(f"an ask goes ahead of harvests' videos with {SOON_MOST} videos at most")
    if len(set(ids["full"])) > FULL_MOST:
        raise ValueError(f"an ask has {FULL_MOST} videos at their full size at most: each is gigabytes of a volunteer's sending")
    return {"title": title, "by": by, "at": at, "videos": list(dict.fromkeys(ids["videos"])), "full": list(dict.fromkeys(ids["full"])),
            **({"clips": clips} if clips else {}),
            "details": list(dict.fromkeys(ids["details"])), "sizes": list(dict.fromkeys(ids["sizes"])),
            "searches": list(dict.fromkeys(words)), "soon": bool(soon)}


def send(rec: dict) -> str:
    """Write an ask on the server: whole under a name the server doesn't read, then renamed. Returns its id."""
    id_ = new_id(rec["title"], rec["at"])
    tmp, dest = f"{ASKS}/new-{id_}", f"{ASKS}/{id_}"
    done = remote(f"mkdir -p {shlex.quote(tmp)} && cat > {shlex.quote(tmp)}/ask.json && mv {shlex.quote(tmp)} {shlex.quote(dest)}",
                  json.dumps(rec).encode())
    if done.returncode:
        raise RuntimeError(f"couldn't write the ask on {server()}: {done.stderr.decode(errors='replace').strip()}")
    return id_


def fetch(id_: str) -> tuple[dict | None, dict | None, bool]:
    """An ask's own record, its status as the server last wrote it, and whether it's closed."""
    d = shlex.quote(f"{ASKS}/{id_}")
    got = remote(f"cat {d}/ask.json; printf '\\036'; cat {d}/status.json 2>/dev/null; printf '\\036'; test -e {d}/closed && echo closed")
    parts = (got.stdout.decode(errors="replace").split("\x1e") + ["", ""])[:3]

    def parsed(text: str) -> dict | None:
        try:
            return json.loads(text) if text.strip() else None
        except ValueError:
            return None
    return parsed(parts[0]), parsed(parts[1]), "closed" in parts[2]


def ids() -> list[str]:
    got = remote(f"ls {shlex.quote(ASKS)} 2>/dev/null")
    return sorted(n for n in got.stdout.decode(errors="replace").split() if ID.fullmatch(n))


def summary(rec: dict | None, status: dict | None, closed: bool) -> str:
    """An ask in a line: how much of what it named is here."""
    if not rec:
        return "can't be read"
    if not status:
        return "not taken up: the server hasn't looked at it (it looks every 20 s, if it runs a version that does)"
    n: dict[str, list[int]] = {}
    for i in status.get("items") or []:
        c = n.setdefault(i["kind"], [0, 0, 0, 0])
        c[0] += i["state"] == "here"
        c[1] += 1
        c[2] += i["state"] in ("failed", "refused")
        c[3] += i["state"] == "no bigger"
    names = {"video": "videos", "search": "searches", "full": "videos at full size", "sizes": "videos' sizes",
             "clips": "videos' full-size clips"}
    parts = [f"{c[0]} of {c[1]} {names.get(kind, kind)} here" + (f" ({c[2]} failed)" if c[2] else "")
             + (f" ({c[3]} with nothing bigger)" if c[3] else "") for kind, c in n.items()]
    who = f"{status.get('volunteers', 0)} volunteer(s) heard from in the last half hour" + (
        f", {status['resting']} of them resting" if status.get("resting") else "")
    return ", ".join(parts) + ("; ahead of harvests' videos" if status.get("soon") else "") + f"; {who}" + (
        f"; none given work: {status['paused']}" if status.get("paused") else "") + ("; closed" if closed else "")


def sizes_line(sizes: list[dict], have: int | None = None) -> str:
    """A video's sizes in a line: the largest of each height, the tallest first, and how tall the cache's copy is."""
    best: dict[int, int | None] = {}
    for f in sizes or []:
        if f.get("height") and (f["height"] not in best or (f.get("bytes") or 0) > (best[f["height"]] or 0)):
            best[f["height"]] = f.get("bytes")
    parts = [f"{h}p" + (f" {b / 1e9:.2f} GB" if b and b >= 1e8 else f" {b / 1e6:.0f} MB" if b else "") for h, b in sorted(best.items(), reverse=True)][:5]
    return ", ".join(parts) + (f"; the cache's copy is {have}p" if have else "")


def show(id_: str, rec: dict | None, status: dict | None, closed: bool) -> None:
    print(f"{id_}: {(rec or {}).get('title', '')}\n  {summary(rec, status, closed)}")
    for i in (status or {}).get("items") or []:
        d = i.get("details") or {}
        extra = (f"{i.get('bytes', 0) / 2**20:.0f} MB, {str(i['height']) + 'p, ' if i.get('height') else ''}{d.get('duration') or '?'} s, {d.get('title') or ''}"
                 if i["kind"] in ("video", "full") and i["state"] == "here"
                 else f"YouTube's tallest is {i.get('tallest')}p, the cache's copy {i.get('have')}p" if i["state"] == "no bigger"
                 else sizes_line(i.get("sizes"), i.get("have")) if i["kind"] == "sizes" and i["state"] == "here"
                 else f"{len(i.get('files') or [])} clip(s), {sum(c.get('bytes') or 0 for c in i.get('files') or []) / 2**20:.0f} MB"
                 if i["kind"] == "clips" and i["state"] == "here"
                 else f"{len(i.get('results') or [])} results" if i["kind"] == "search" and i["state"] == "here"
                 else d.get("title") or "" if i["state"] == "here" else i.get("error") or "")
        print(f"  {i['kind']:8} {i['key'][:60]:60} {i['state']:9} {extra}"[:200])


def get(id_: str, folder: Path) -> int:
    """Copy what has come of an ask into a folder: videos/<file>, videos/<id>.json (a video's details), full/ the same
    for videos at their full size, and status.json with everything else (searches' results, details). How many of
    its videos aren't here yet."""
    rec, status, _ = fetch(id_)
    if not status:
        print(summary(rec, status, False))
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "status.json").write_text(json.dumps(status, indent=1))
    missing = 0
    for kind, sub, where in (("video", "videos", VIDEOS), ("full", "full", FULL)):
        videos = [i for i in status["items"] if i["kind"] == kind]
        if not videos:
            continue
        (folder / sub).mkdir(exist_ok=True)
        here = [i for i in videos if i["state"] == "here" and re.fullmatch(r"[A-Za-z0-9_-]{11}\.[a-z0-9]{2,5}", i.get("file") or "")]
        for i in here:
            (folder / sub / f"{i['key']}.json").write_text(json.dumps(i.get("details") or {}, indent=1))
        todo = [i["file"] for i in here if not (folder / sub / i["file"]).exists()
                or (folder / sub / i["file"]).stat().st_size != i.get("bytes")]
        if not copy(todo, folder / sub, where):
            print("some videos couldn't be copied: run it again to carry on", file=sys.stderr)
            return 1
        print(f"{len(here)} of {len(videos)} videos in {folder / sub} ({len(todo)} copied now)")
        missing += len(videos) - len(here)
    for i in [i for i in status["items"] if i["kind"] == "clips"]:
        vid = i["key"].split(":")[0]
        if i["state"] != "here" or not VIDEO_ID.fullmatch(vid):
            missing += 1
            continue
        names = [c["file"] for c in i.get("files") or [] if re.fullmatch(r"[0-9.]+-[0-9.]+\.[a-z0-9]{2,5}", c.get("file") or "")]
        (folder / "clips" / vid).mkdir(parents=True, exist_ok=True)
        todo = [n for n in names if not (folder / "clips" / vid / n).exists()]
        if not copy(todo, folder / "clips" / vid, f"{FULL}/{vid}"):
            print("some clips couldn't be copied: run it again to carry on", file=sys.stderr)
            return 1
        print(f"{len(names)} clip(s) of {vid} in {folder / 'clips' / vid} ({len(todo)} copied now)")
    print(summary(rec, status, False))
    return missing


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new")
    new.add_argument("title")
    new.add_argument("--video", action="append", default=[], nargs="+")
    new.add_argument("--full", action="append", default=[], nargs="+", help="videos at their full size: up to 2160p and 4 GB each")
    new.add_argument("--window", action="append", default=[], help="only this window (a-b, in seconds or m:ss) of the --full "
                     "videos, as clips: repeat for more")
    new.add_argument("--details", action="append", default=[], nargs="+")
    new.add_argument("--sizes", action="append", default=[], nargs="+", help="which sizes YouTube has these videos at: nothing is fetched")
    new.add_argument("--search", action="append", default=[], nargs="+")
    new.add_argument("--by", default=os.environ.get("BM_BY", ""))
    new.add_argument("--soon", action="store_true", help="before harvests' videos, not after")
    new.add_argument("--dry-run", action="store_true")
    st = sub.add_parser("status")
    st.add_argument("id", nargs="?")
    g = sub.add_parser("get")
    g.add_argument("id")
    g.add_argument("folder", type=Path)
    c = sub.add_parser("close")
    c.add_argument("id")
    args = ap.parse_args(argv)
    if args.cmd == "new":
        flat = lambda groups: [x for g in groups for x in g]  # noqa: E731
        try:
            rec = build(args.title, args.by, flat(args.video), flat(args.details), flat(args.search), time.time(), args.soon, flat(args.full),
                        flat(args.sizes), args.window)
        except ValueError as e:
            ap.error(str(e))
        if args.dry_run:
            print(json.dumps(rec, indent=1))
            return 0
        print(send(rec))
        return 0
    if getattr(args, "id", None) and not ID.fullmatch(args.id):
        ap.error(f"not an ask's id: {args.id}")
    if args.cmd == "status":
        for id_ in [args.id] if args.id else ids():
            rec, status, closed = fetch(id_)
            if args.id:
                show(id_, rec, status, closed)
            else:
                print(f"{id_}: {(rec or {}).get('title', '')}: {summary(rec, status, closed)}")
        return 0
    if args.cmd == "get":
        return 1 if get(args.id, args.folder) else 0
    done = remote(f"test -d {shlex.quote(f'{ASKS}/{args.id}')} && touch {shlex.quote(f'{ASKS}/{args.id}/closed')}")
    print("closed" if not done.returncode else f"no such ask on {server()}")
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
