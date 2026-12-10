#!/usr/bin/env python3
"""Send a mesh made outside the queue (an experiment's, on this machine) to the server, to be taken in as a project's mesh.

    python3 deploy/intake.py send <project id> <mesh folder> "Title" --note "how it was made" --by "who"
    python3 deploy/intake.py send <project id> <mesh folder> "Title" --dry-run     # checks the folder, sends nothing
    python3 deploy/intake.py status             # every intake, a line each
    python3 deploy/intake.py status <id>        # one, in full

The mesh folder is one as the pipeline leaves it (pipeline.reconstruct()'s out_dir): mesh.glb with its textures, and
what was kept of its placing. It must hold mesh.glb and reconstruction.tar.gz (its model, which says where its photos'
cameras are); cameras.json and models.json are made from the model on the server where they aren't there. Every photo it
places must be among the project's.

It's copied over SSH into the server's debug/intake (backend/devintake.py), as `bouldermesh` in ~/.ssh/config unless
BM_SERVER says otherwise: files first, its record last, so that the server only looks once it's whole. The server then
checks it, queues it, and takes it in as it would a mesh it made: judged against the project's mesh before (which it
replaces, or becomes an older version of), cleaned, packed, sized and its beta found. `status` says how that went. So
whoever can sign in to the server can send one, and there's no token to keep. Sending again after a cut connection
carries on with what's there, under the same id (--id).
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

INTAKE = "bouldermesh/debug/intake"         # on the server, from its home folder
ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,60}")
PROJECT = re.compile(r"[0-9a-f]{12}")
NEEDED = ("mesh.glb", "reconstruction.tar.gz")
WAIT_S = 120


def server() -> str:
    return os.environ.get("BM_SERVER", "bouldermesh")


def remote(cmd: str, data: bytes | None = None, wait: float = WAIT_S) -> subprocess.CompletedProcess:
    """Run a shell command on the server, from its home folder."""
    return subprocess.run(["ssh", "-o", "BatchMode=yes", server(), cmd], input=data, capture_output=True, timeout=wait)


def new_id(title: str, at: float) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-") or "intake"
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y%m%d-%H%M%S-") + slug


def problem(folder: Path) -> str | None:
    """Why a folder can't be sent as a mesh, or None."""
    if not folder.is_dir():
        return f"{folder} isn't a folder"
    odd = sorted(p.name for p in folder.iterdir() if not p.is_file() or p.is_symlink())
    if odd:
        return f"it holds what isn't a plain file ({', '.join(odd[:3])}): a mesh's folder is flat"
    lacking = [n for n in NEEDED if not (folder / n).is_file()]
    if lacking:
        return f"it has no {' or '.join(lacking)}"
    return None


def send(pid: str, folder: Path, rec: dict, id_: str) -> None:
    """Copy the folder to the server as the intake's mesh/, then write its record."""
    dest = f"{INTAKE}/{id_}"
    made = remote(f"mkdir -p {shlex.quote(dest)}/mesh && test ! -e {shlex.quote(dest)}/intake.json")
    if made.returncode:
        raise RuntimeError(f"couldn't start intake {id_} on {server()} (or it's there already, whole): {made.stderr.decode(errors='replace').strip()}")
    progress = ["--info=progress2"] if sys.stdout.isatty() else []
    done = subprocess.run(["rsync", "-t", "--partial", "--dirs", *progress, "-e", "ssh -o BatchMode=yes", f"{folder}/",
                           f"{server()}:{dest}/mesh/"])
    if done.returncode:
        raise RuntimeError(f"copying stopped (rsync {done.returncode}): run it again with --id {id_} to carry on")
    wrote = remote(f"cat > {shlex.quote(dest)}/intake.json.partial && mv {shlex.quote(dest)}/intake.json.partial {shlex.quote(dest)}/intake.json",
                   json.dumps(rec).encode())
    if wrote.returncode:
        raise RuntimeError(f"couldn't write its record on {server()}: {wrote.stderr.decode(errors='replace').strip()}")


def fetch(id_: str | None = None) -> list[dict]:
    """Intakes on the server with their status, newest first (one, if named)."""
    which = shlex.quote(id_) if id_ else "*"
    got = remote(f"cd {INTAKE} 2>/dev/null && for d in {which}; do test -f $d/intake.json && "
                 "(echo \"@@ $d\"; cat $d/intake.json; echo; echo '@@status'; cat $d/status.json 2>/dev/null; echo); done")
    out = []
    for block in got.stdout.decode(errors="replace").split("@@ ")[1:]:
        name, _, rest = block.partition("\n")
        rec, _, st = rest.partition("@@status")
        try:
            out.append({"id": name.strip(), **json.loads(rec), "status": json.loads(st) if st.strip() else None})
        except ValueError:
            continue
    return sorted(out, key=lambda x: x["id"], reverse=True)


def line(x: dict) -> str:
    st = x.get("status") or {}
    state = st.get("state") or "not looked at yet"
    more = (f": mesh {st['mesh']}" if st.get("mesh") else "") + (f" ({st['error']})" if st.get("error") else "")
    return f"{x['id']}  project {x.get('project')}  {state}{more}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send")
    s.add_argument("project")
    s.add_argument("folder", type=Path)
    s.add_argument("title")
    s.add_argument("--note", default="")
    s.add_argument("--by", default=os.environ.get("USER", ""))
    s.add_argument("--id", default=None, help="carry on sending an intake cut short")
    s.add_argument("--dry-run", action="store_true")
    st = sub.add_parser("status")
    st.add_argument("id", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        if a.id and not ID.fullmatch(a.id):
            print(f"{a.id} isn't an intake's id", file=sys.stderr)
            return 2
        got = fetch(a.id)
        if not got:
            print("no such intake" if a.id else "no intakes")
            return 1 if a.id else 0
        for x in got:
            print(json.dumps(x, indent=1) if a.id else line(x))
        return 0
    if not PROJECT.fullmatch(a.project):
        print(f"{a.project} isn't a project's id (12 hex digits)", file=sys.stderr)
        return 2
    why = problem(a.folder)
    if why:
        print(f"not sent: {why}", file=sys.stderr)
        return 2
    at = time.time()
    id_ = a.id or new_id(a.title, at)
    if not ID.fullmatch(id_):
        print(f"{id_} isn't an intake's id", file=sys.stderr)
        return 2
    files = sorted(p for p in a.folder.iterdir())
    size = sum(p.stat().st_size for p in files)
    print(f"{len(files)} files, {size / 1e9:.2f} GB, for project {a.project} as intake {id_}")
    if a.dry_run:
        print("dry run: nothing sent")
        return 0
    try:
        send(a.project, a.folder, {"title": a.title, "by": a.by, "at": at, "project": a.project, "note": a.note}, id_)
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        print(f"not sent: {e}", file=sys.stderr)
        return 1
    print(f"sent: the server looks within half a minute. python3 deploy/intake.py status {id_}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
