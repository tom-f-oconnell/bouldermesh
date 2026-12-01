"""Asks: what the owner's own tools want of volunteers, for an experiment run on another machine.

The public server never asks YouTube for a video itself, and a machine YouTube throttles (hal, most of November 2026)
can't either: only volunteers' computers can (volunteers.py). An experiment that needs videos, their details or
searches asks for them here, with deploy/ask.py. That writes an ask into DEBUG/asks over SSH, as deploy/show.py sends
the Dev tab's pictures: whoever can sign in to the server may ask, nothing here listens to the internet, and there is
no token to keep or to leak.

Each ask is a folder, DEBUG/asks/<id>/:

    ask.json     {title, by, at, videos: [YouTube ids], details: [ids], searches: [words]}, written once by ask.py
    status.json  written here, whenever something changes: {id, title, by, at, updated, volunteers (how many are
                 connected), paused (why none is given work, if so), items: [{kind, key, state, ...}]}
    closed       made by `ask.py close`: nothing more is asked or said of it, and its videos are no longer kept from
                 being moved to the backup. An ask closes by itself OPEN_DAYS after it was made.

An item's state is "here" (a video: `file`, its name in the server's video cache, `bytes` and `details`; a search:
`results`; details: `details`), "queued", "fetching", "failed" (with `error`) or "refused" (it failed for good lately:
volunteers.FAILED_DAYS). What volunteers bring goes where it would for a harvest: videos into the video cache,
searches among the saved searches, details into the videos table. ask.py copies videos from the cache over SSH.

The server calls step() every few seconds (server.py's dev_asks_worker()) with what it asks volunteers through and how
it looks things up, so that nothing here knows the broker or the cache.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Callable

ASK, STATUS, CLOSED = "ask.json", "status.json", "closed"
ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,60}")      # as the Dev tab's (devshow.ID): in the order they were made
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
WORDS = re.compile(r"[^\x00-\x1f\x7f]{3,200}")              # as volunteers.WORDS
KINDS = (("videos", "video", VIDEO_ID), ("details", "details", VIDEO_ID), ("searches", "search", WORDS))
MOST = {"video": 60, "details": 300, "search": 80}          # of each kind in one ask: a volunteer fetches 15 videos an hour
OPEN_MOST = 20          # asks looked at, the oldest first: more than this are left until some close
OPEN_DAYS = 14          # an ask closes itself this long after it was made
SETTLED = ("here", "failed", "refused")     # an item in one of these isn't asked for again


def read(root: Path, id_: str) -> dict | None:
    """An ask by its id: {id, title, by, at, items: [(kind, key)]}, each thing once, in the order asked. None if there's
    none, it can't be read, or it asks for nothing that could be fetched."""
    if not ID.fullmatch(id_):
        return None
    try:
        rec = json.loads((root / id_ / ASK).read_text())
        items: list[tuple[str, str]] = []
        for name, kind, ok in KINDS:
            keys = [k for k in dict.fromkeys(str(k).strip() for k in rec.get(name) or []) if ok.fullmatch(k)]
            items += [(kind, k) for k in keys[:MOST[kind]]]
        return {"id": id_, "title": str(rec.get("title") or id_)[:200], "by": str(rec.get("by") or "")[:100],
                "at": float(rec.get("at") or 0), "items": items} if items else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def is_open(root: Path, ask: dict, now: float | None = None) -> bool:
    return not (root / ask["id"] / CLOSED).exists() and (now or time.time()) - ask["at"] < OPEN_DAYS * 86400


def open_asks(root: Path, now: float | None = None) -> list[dict]:
    """The asks still open, oldest first, OPEN_MOST at most. A folder still being sent (new-<id>) isn't one."""
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        ask = read(root, d.name) if d.is_dir() else None
        if ask and is_open(root, ask, now):
            out.append(ask)
    return out[:OPEN_MOST]


def status(root: Path, id_: str) -> dict | None:
    try:
        return json.loads((root / id_ / STATUS).read_text()) if ID.fullmatch(id_) else None
    except (OSError, ValueError):
        return None


def step(root: Path, want: Callable[[str, str, str], bool], look: Callable[[str, str], dict | None],
         about: Callable[[], dict] = dict, now: float | None = None) -> int:
    """Take each open ask a step on: ask volunteers for what it names that isn't here, and write what there is of it.

    Args:
        root: DEBUG/asks.
        want: called with (kind, key, the ask's id) to ask volunteers for it; whether it's coming.
        look: called with (kind, key) for what there is of it: {"state": "here", ...}, or its task's state
            ({"state": "queued" | "fetching" | "failed", "error": ...}), or None if nothing is known of it.
        about: what else a status says: {"volunteers": how many are connected, "paused": why none is given work}.
        now: the time, for tests.

    Returns:
        How many asks' statuses changed.
    """
    now, changed = now or time.time(), 0
    for ask in open_asks(root, now):
        before = status(root, ask["id"]) or {}
        was = {(i.get("kind"), i.get("key")): i for i in before.get("items") or [] if isinstance(i, dict)}
        items = []
        for kind, key in ask["items"]:
            old = was.get((kind, key)) or {}
            found = look(kind, key) or {}
            item = {"kind": kind, "key": key, "asked": bool(old.get("asked"))}
            if found.get("state") == "here":
                item.update(found)
            elif old.get("state") == "refused":
                item.update(state="refused", error=old.get("error"))
            elif not item["asked"]:     # asked once: one that failed since isn't asked for over and over
                coming = want(kind, key, ask["id"])
                item.update(asked=True, state="queued" if coming else "refused",
                            error=None if coming else "failed for good not long ago: not asked for again yet")
            else:
                item.update(state=found.get("state") or "queued", error=found.get("error"))
            items.append({k: v for k, v in item.items() if v is not None})
        rec = {"id": ask["id"], "title": ask["title"], "by": ask["by"], "at": ask["at"], **about(), "items": items}
        if {k: v for k, v in before.items() if k != "updated"} != rec:
            tmp = root / ask["id"] / (STATUS + ".tmp")
            tmp.write_text(json.dumps({**rec, "updated": now}))
            tmp.replace(root / ask["id"] / STATUS)
            changed += 1
    return changed


def held(root: Path, now: float | None = None) -> set[str]:
    """The videos open asks name: kept in the cache, not moved to the backup, until their ask closes."""
    return {key for ask in open_asks(root, now) for kind, key in ask["items"] if kind == "video"}


def listing(root: Path, latest: int = 12, now: float | None = None) -> list[dict]:
    """The asks, newest first, for the admin page: {id, title, by, at, open, counts: {kind: [here, asked for]}}."""
    out = []
    for d in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
        ask = read(root, d.name) if d.is_dir() else None
        if not ask:
            continue
        state = {(i.get("kind"), i.get("key")): i.get("state") for i in (status(root, ask["id"]) or {}).get("items") or []}
        counts: dict[str, list[int]] = {}
        for kind, key in ask["items"]:
            c = counts.setdefault(kind, [0, 0])
            c[0] += state.get((kind, key)) == "here"
            c[1] += 1
        out.append({"id": ask["id"], "title": ask["title"], "by": ask["by"], "at": ask["at"], "open": is_open(root, ask, now),
                    "counts": counts})
        if len(out) >= latest:
            break
    return out
