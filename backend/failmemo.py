"""Which meshes a kind of work failed for, as their file was, kept on disk: so it isn't tried again by itself, the same
way, after every restart (Dec 6, 2026: two meshes' textures were packed and failed identically 4-5 times in a day, the
in-memory record of it lost at each restart).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

LASTS = 3 * 86400   # seconds a failure is kept: then tried again by itself once more, in case it was the moment's


class Failed:
    """{mesh id: the stamp of its file when the work failed}, as the dicts it replaces were, kept in a JSON file. A
    failure under another version of the work (version, as given) counts as none: changed code is tried again; one
    older than LASTS too."""

    def __init__(self, path: Path | None, version=None):
        self.path, self.version, self._lock = path, version, threading.Lock()
        self._d: dict[str, dict] = {}
        try:
            got = json.loads(path.read_text()) if path else {}
            self._d = {k: v for k, v in got.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def _save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._d))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _now(self) -> dict:
        cut = time.time() - LASTS
        return {k: v for k, v in self._d.items() if v.get("v") == self.version and v.get("at", 0) > cut}

    def get(self, mid: str, default=None):
        v = self._now().get(mid)
        return v["stamp"] if v else default

    def __setitem__(self, mid: str, stamp) -> None:
        with self._lock:
            self._d[mid] = {"stamp": list(stamp) if isinstance(stamp, tuple) else stamp, "v": self.version, "at": time.time()}
            self._save()

    def pop(self, mid: str, default=None):
        with self._lock:
            v = self._d.pop(mid, None)
            if v is not None:
                self._save()
        return v["stamp"] if v and v.get("v") == self.version and v.get("at", 0) > time.time() - LASTS else default

    def clear(self) -> None:
        with self._lock:
            self._d.clear()
            self._save()

    def __contains__(self, mid: str) -> bool:
        return mid in self._now()

    def __len__(self) -> int:
        return len(self._now())

    def __iter__(self):
        return iter(self._now())
