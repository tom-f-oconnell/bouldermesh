#!/usr/bin/env python3
"""Put pictures (or clips, or a report) up on the admin page's Dev tab, for the owner to look at: side by side, in rows.

    python3 deploy/show.py "Title" --note "What to look for" --by "who" \\
        --row "From the front" before.png="Before" after.png="After" --row "Zoomed out" b2.png="Before" a2.png="After"
    python3 deploy/show.py "Title" one.png two.png          # one row, with no label
    python3 deploy/show.py "Title" --dry-run one.png        # makes it and says where, without sending it

A file's caption comes after its first "="; its name otherwise. They're sent over SSH to the server's debug/dev
(backend/devshow.py), as `bouldermesh` in ~/.ssh/config unless BM_SERVER says otherwise.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import devshow  # noqa: E402

MOST_MB = 200
WAIT_S = 600      # how long sending may take


def rows_of(files: list[str], rows: list[list[str]]) -> list[tuple[str, list[str]]]:
    """Each row's label and its files as given: those outside any --row first."""
    return ([("", files)] if files else []) + [(r[0], r[1:]) for r in rows]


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
    ap.add_argument("title")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--row", nargs="+", action="append", default=[], metavar=("LABEL", "FILE[=CAPTION]"))
    ap.add_argument("--note", default="", help="what to look for; a paragraph a line")
    ap.add_argument("--by", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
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
    tar = subprocess.Popen(["tar", "-c", "-C", str(out), "--owner=0", "--group=0", "--mode=u=rw,go=r", *sorted(p.name for p in out.iterdir())],
                           stdout=subprocess.PIPE)
    try:
        sent = subprocess.run(["ssh", "-o", "BatchMode=yes", os.environ.get("BM_SERVER", "bouldermesh"), remote], stdin=tar.stdout,
                              timeout=WAIT_S).returncode == 0
    except subprocess.TimeoutExpired:      # a shared connection that has died hangs rather than failing
        sent = False
    tar.stdout.close()
    if tar.wait() or not sent:
        print(f"not shown: sending it over SSH failed, or took over {WAIT_S} s (it's kept in {out})", file=sys.stderr)
        return 1
    shutil.rmtree(work)
    print(f"on the admin page's Dev tab: {a.title!r}, at /dev/{id_}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
