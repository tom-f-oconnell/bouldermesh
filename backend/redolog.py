"""A record of machine work that had to be done again, or was thrown away, and why: its mesh changed while it ran, its
machine was lost, or a restart dropped it. For the admin page's "Work done again", to see which causes cost the most
machine time and change the pipeline so they happen less (the user, Dec 9, 2026).
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

FILE: Path | None = None    # data/redone.jsonl, set by the server
_lock = threading.Lock()


def note(task: str, label: str, why: str, machine: str | None = None, minutes: float | None = None) -> None:
    """Keep one: a machine's task (pullwork's kind), its label ("texture again: <mesh id>"), why it was done again or
    thrown away, and the machine and minutes it had run there, where known. Never raises."""
    if FILE is None:
        return
    rec = {"at": round(time.time(), 1), "task": task, "label": label, "why": why[:300], "machine": machine,
           "minutes": None if minutes is None else round(minutes, 1)}
    try:
        with _lock, open(FILE, "a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _cause(why: str) -> str:
    """A why with its particulars (machine names, numbers, ids) taken out, to group by."""
    why = re.sub(r"\blost \S+:", "lost a machine:", why)
    why = re.sub(r"\b[0-9a-f]{12}\b", "…", why)
    return re.sub(r"\d+(\.\d+)?", "N", why)


def summary(days: float = 7, recent: int = 30) -> dict:
    """What was done again in the last days: {"days", "by_cause": [{task, cause, n, minutes}] most machine time first,
    "recent": the latest, newest first}."""
    since, rows = time.time() - days * 86400, []
    try:
        with open(FILE) as f:     # type: ignore[arg-type]
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("at", 0) >= since:
                    rows.append(r)
    except (OSError, TypeError):
        pass
    groups: dict[tuple, dict] = {}
    for r in rows:
        g = groups.setdefault((r.get("task"), _cause(r.get("why") or "")), {"task": r.get("task"), "cause": _cause(r.get("why") or ""), "n": 0, "minutes": 0.0})
        g["n"] += 1
        g["minutes"] += r.get("minutes") or 0
    by = sorted(groups.values(), key=lambda g: (-g["minutes"], -g["n"]))
    for g in by:
        g["minutes"] = round(g["minutes"], 1)
    return {"days": days, "by_cause": by, "recent": rows[::-1][:recent]}
