#!/usr/bin/env python3
"""Put pictures (or clips, or a report) up on the admin page's Dev tab, for the owner to look at: side by side, in rows.

    python3 deploy/show.py "Title" --note "What to look for" --by "who" \\
        --row "From the front" before.png="Before" after.png="After" --row "Zoomed out" b2.png="Before" a2.png="After"
    python3 deploy/show.py "Title" one.png two.png          # one row, with no label
    python3 deploy/show.py "Title" --dry-run one.png        # makes it and says where, without sending it

A file's caption comes after its first "="; its name otherwise. They're sent over SSH to the server's debug/dev
(backend/devshow.py), as `bouldermesh` in ~/.ssh/config unless BM_SERVER says otherwise.

How each send went is kept here, a line each, in ~/.local/state/bouldermesh/show.jsonl (LOG): its size and speed, and how
the SSH connection did meanwhile (`ss`): round trip, window, and the share of its bytes sent again. Loss with a small
window is the network's path; neither, with a slow send, is something else (this machine, the server's disk).
`python3 deploy/show.py --log` prints them.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import devshow  # noqa: E402

MOST_MB = 200
WAIT_S = 600      # how long sending may take
LOG = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "bouldermesh" / "show.jsonl"
SS = "/usr/bin/ss"     # by its path: on hal, `ss` is another program
SLOW_KBS = 200


def parse_ss(text: str) -> dict[str, dict]:
    """`ss -tino`'s connections, by their local and peer addresses: bytes sent and sent again, round trip (ms), window (packets)."""
    out, who = {}, None
    for line in text.splitlines():
        if line and not line[0].isspace():
            cols = line.split()
            who = " ".join(cols[2:4]) if cols[0].isdigit() and len(cols) > 3 else None
        elif who:
            got = {k: float(m[1]) for k, pat in (("sent", r"bytes_sent:(\d+)"), ("again", r"bytes_retrans:(\d+)"), ("rtt", r"(?<!min)rtt:([\d.]+)"),
                                                 ("cwnd", r"cwnd:(\d+)")) if (m := re.search(r"(?:^|\s)" + pat if k == "rtt" else pat, line))}
            if "sent" in got:
                out[who] = {"again": 0.0, **got}
    return out


def connections(server: str) -> dict[str, dict]:
    """The connections to a server's SSH port (parse_ss()); none if they can't be read."""
    try:
        g = subprocess.run(["ssh", "-G", server], capture_output=True, text=True, timeout=5).stdout
        host, port = (re.search(rf"^{k} (\S+)", g, re.M)[1] for k in ("hostname", "port"))
        host = socket.gethostbyname(host)
        return parse_ss(subprocess.run([SS, "-Htino", "state", "established", "dst", f"{host}:{port}"], capture_output=True, text=True, timeout=5).stdout)
    except (OSError, subprocess.SubprocessError, TypeError):
        return {}


def path_of(before: dict, samples: list[dict]) -> dict | None:
    """How the connection that sent the most between before and the last of samples did: {rtt_ms, cwnd (medians), loss_pct (bytes
    sent again), total_kb (of all that used it)}. A shared connection carries others' traffic too. None if there's none."""
    last = samples[-1] if samples else {}
    sent = {k: last[k]["sent"] - before.get(k, {"sent": 0})["sent"] for k in last}
    k = max(sent, key=sent.get, default=None)
    if k is None or sent[k] <= 0:
        return None
    again = last[k]["again"] - before.get(k, {"again": 0})["again"]
    mid = lambda f: sorted(v)[len(v) // 2] if (v := [s[k][f] for s in samples if k in s and f in s[k]]) else None  # noqa: E731
    return {"rtt_ms": mid("rtt"), "cwnd": mid("cwnd"), "loss_pct": round(100 * again / sent[k], 2), "total_kb": round(sent[k] / 1000)}


def send(server: str, cmd: list[str], make: list[str], wait: float = WAIT_S) -> tuple[bool, dict]:
    """Pipe what make prints into cmd, at most wait seconds. Returns whether it went, and how the connection did (path_of())."""
    before, samples = connections(server), []
    src = subprocess.Popen(make, stdout=subprocess.PIPE)
    p = subprocess.Popen(cmd, stdin=src.stdout)
    src.stdout.close()
    began = time.time()
    while p.poll() is None and time.time() - began < wait:
        time.sleep(min(.2 if time.time() - began < 2 else 2, max(.01, wait - (time.time() - began))))
        samples.append(connections(server))
    hung = p.poll() is None
    if hung:        # a shared connection that has died hangs rather than failing
        p.kill()
    ok = p.wait() == 0 and not hung
    src.kill() if not ok else None
    ok = src.wait() == 0 and ok
    secs = time.time() - began
    samples.append(connections(server))
    return ok, {"seconds": round(secs, 1), "hung": hung, "path": path_of(before, [s for s in samples if s])}


def log_line(rec: dict) -> str:
    when, p = datetime.datetime.fromtimestamp(rec["at"]).astimezone(), rec.get("path")
    return (f"{when:%b %d %H:%M %Z}  {rec['kb']} KB in {rec['seconds']} s ({rec['kbs']} KB/s)" + ("" if rec["ok"] else "  FAILED")
            + (f"  round trip {p['rtt_ms']} ms, window {p['cwnd']}, {p['loss_pct']}% sent again, of {p['total_kb']} KB on the connection" if p else "") + f"  {rec['title']}")


def rows_of(files: list[str], rows: list[list[str]]) -> list[tuple[str, list[str]]]:
    """Each row's label and its files as given: those outside any --row first."""
    return ([("", files)] if files else []) + [(r[0], r[1:]) for r in rows]


def faststart(src: Path, dst: Path) -> bool:
    """An MP4 copied with its index moved to the front (ffmpeg, no re-encoding), so that a browser can start playing
    it as it comes rather than once it all has. Whether it was: not for other files, nor without ffmpeg."""
    if src.suffix.lower() not in (".mp4", ".m4v", ".mov") or not shutil.which("ffmpeg"):
        return False
    done = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-map", "0", "-c", "copy", "-movflags", "+faststart",
                           "-f", "mp4", str(dst)], capture_output=True)
    return done.returncode == 0 and dst.is_file() and dst.stat().st_size > 0


def build(out: Path, title: str, note: str, by: str, commit: str, rows: list[tuple[str, list[str]]], at: float) -> dict:
    """Copy the files into out, named safely and apart, with the index.

    Raises:
        ValueError: a file isn't there or isn't of a type that's shown, or together they're too big.
    """
    made, total = [], 0
    for k, (label, items) in enumerate(rows, 1):
        got = []
        for n, item in enumerate(items, 1):
            path, _, caption = item.partition("=") if not Path(item).is_file() else (item, "", "")
            src = Path(path)
            if not src.is_file():
                raise ValueError(f"{path}: no such file")
            if src.suffix.lower() not in devshow.KINDS:
                raise ValueError(f"{path}: not a type that's shown ({', '.join(devshow.KINDS)})")
            total += src.stat().st_size
            name = f"{k}-{n}-{re.sub(r'[^A-Za-z0-9_-]+', '-', src.stem)[:60]}{src.suffix.lower()}"
            if not faststart(src, out / name):
                shutil.copyfile(src, out / name)
            got.append({"file": name, "caption": caption or src.name})
        if not got:
            raise ValueError(f"the row {label!r} has no files")
        made.append({"label": label, "items": got})
    if not made:
        raise ValueError("no files to show")
    if total > MOST_MB * 2**20:
        raise ValueError(f"{total / 2**20:.0f} MB is over {MOST_MB} MB: make them smaller")
    rec = {"title": title, "note": note, "by": by, "commit": commit, "at": at, "rows": made}
    (out / devshow.INDEX).write_text(json.dumps(rec))
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("title", nargs="?", default="")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--row", nargs="+", action="append", default=[], metavar=("LABEL", "FILE[=CAPTION]"))
    ap.add_argument("--note", default="", help="what to look for; a paragraph a line")
    ap.add_argument("--by", default="")
    ap.add_argument("--log", action="store_true", help="print how past sends went")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.log:
        for line in LOG.read_text().splitlines()[-30:] if LOG.exists() else []:
            print(log_line(json.loads(line)))
        return 0
    if not a.title:
        ap.error("a title is needed")
    now = datetime.datetime.now(datetime.timezone.utc)
    slug = re.sub(r"[^a-z0-9]+", "-", a.title.lower()).strip("-")[:60].strip("-") or "untitled"
    id_ = f"{now:%Y%m%d-%H%M%S}-{slug}"
    git = subprocess.run(["git", "-C", str(Path(__file__).parent), "log", "-1", "--format=%h"], capture_output=True, text=True)
    work = Path(tempfile.mkdtemp(prefix="bm-show-"))
    out = work / id_
    out.mkdir()
    try:
        build(out, a.title, a.note, a.by, git.stdout.strip(), rows_of(a.files, a.row), now.timestamp())
    except ValueError as e:
        print(f"not shown: {e}", file=sys.stderr)
        return 1
    if a.dry_run:
        print(out)
        return 0
    # into a folder the Dev tab doesn't list (devshow.ID), then renamed, so that it's never listed half sent
    tmp = f"bouldermesh/debug/dev/new-{id_}"
    remote = f"mkdir -p {shlex.quote(tmp)} && tar -x -C {shlex.quote(tmp)} && mv {shlex.quote(tmp)} bouldermesh/debug/dev/{shlex.quote(id_)}"
    server = os.environ.get("BM_SERVER", "bouldermesh")
    ok, how = send(server, ["ssh", "-o", "BatchMode=yes", server, remote],
                   ["tar", "-c", "-C", str(out), "--owner=0", "--group=0", "--mode=u=rw,go=r", *sorted(p.name for p in out.iterdir())])
    kb = round(sum(p.stat().st_size for p in out.iterdir()) / 1000)
    rec = {"at": now.timestamp(), "title": a.title, "ok": ok, "kb": kb, "kbs": round(kb / max(.1, how["seconds"])), **how}
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError as e:
        print(f"(how it went wasn't logged: {e})", file=sys.stderr)
    if not ok:
        print(f"not shown: sending it over SSH {f'took over {WAIT_S} s' if how['hung'] else 'failed'} (it's kept in {out}; {log_line(rec)})", file=sys.stderr)
        return 1
    if rec["kbs"] < SLOW_KBS and how["seconds"] > 5:
        print(f"slow: {log_line(rec)}", file=sys.stderr)
    shutil.rmtree(work)
    print(f"on the admin page's Dev tab: {a.title!r}, at /dev/{id_}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
