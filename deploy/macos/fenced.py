#!/usr/bin/env python3
"""Run a command under the sandbox profile a Mac's worker runs jobs under (the worker script's fence_profile()), to
check what works inside it:

    python3 deploy/macos/fenced.py --read <folder> ... --write <folder> ... -- <command> ...

Exits as the command does. --print shows the profile instead.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker"))
import bouldermesh_worker  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--read", action="append", default=[], type=Path)
    ap.add_argument("--write", action="append", default=[], type=Path)
    ap.add_argument("--print", action="store_true")
    ap.add_argument("cmd", nargs="*")
    a = ap.parse_args()
    if a.print:
        print(bouldermesh_worker.fence_profile(a.read, a.write))
        return
    if not a.cmd:
        ap.error("a command to run, after --")
    cmd = bouldermesh_worker.fenced(a.cmd, a.read, a.write)
    os.execv(cmd[0], cmd)


if __name__ == "__main__":
    main()
