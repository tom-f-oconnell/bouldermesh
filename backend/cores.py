"""The cores and memory a job may use, and a pool for doing each of many photos at once within them.

Steps that work a photo at a time in Python (finding people, warping masks, sharper undistorted photos, text masks)
spend most of it reading and writing images, which OpenCV and PIL do with the interpreter's lock let go: a few
threads over the photos run them side by side.
"""
from __future__ import annotations

import math
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable, Iterator, TypeVar

T, R = TypeVar("T"), TypeVar("R")
RESERVE_GB = 2.0        # memory left aside for the rest of the job and the machine, as photo_threads() counts it


def cpu_budget() -> int:
    """The cores this process may use: those it may run on, or fewer where a CPU quota (cgroup cpu.max, which Docker's
    --cpus sets; cgroup v1's cfs_quota_us) allows fewer, rounded up."""
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    quota = None
    try:
        q, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        quota = None if q == "max" else int(q) / int(period)
    except (OSError, ValueError):
        try:
            q, period = (int(Path(f"/sys/fs/cgroup/cpu/cpu.cfs_{k}_us").read_text()) for k in ("quota", "period"))
            quota = q / period if q > 0 else None
        except (OSError, ValueError):
            pass
    return max(1, min(n, math.ceil(quota)) if quota else n)


def memory_free_gb() -> float | None:
    """Memory free for this process: MemAvailable, or less where a memory limit (cgroup memory.max) leaves less of it
    unused (its anonymous memory counted, not the page cache, which gives way); None if neither says."""
    free = None
    try:
        with open("/proc/meminfo") as f:
            free = next((int(line.split()[1]) / 2**20 for line in f if line.startswith("MemAvailable:")), None)
    except (OSError, ValueError):
        pass
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if limit != "max":
            stat = dict(line.split() for line in Path("/sys/fs/cgroup/memory.stat").read_text().splitlines() if line.count(" ") == 1)
            left = (int(limit) - int(stat.get("anon", 0))) / 2**30
            free = left if free is None else min(free, left)
    except (OSError, ValueError):
        pass
    return free

def photo_threads(gb_each: float, most: int = 8) -> int:
    """Threads for doing photos side by side: a core each it's given (cpu_budget()), at most `most`, and no more than
    the memory free can take at gb_each a thread."""
    n, free = min(cpu_budget(), most), memory_free_gb()
    return max(1, min(n, int((free - RESERVE_GB) / gb_each))) if free is not None else max(1, n)


def each(fn: Callable[[T], R], items: Iterable[T], threads: int) -> Iterator[R]:
    """fn(item) for each item, in their order, on up to `threads` threads at once, with no more than twice that many
    started ahead of the one being handed back (so that what they hold in memory stays bounded). One thread: in this
    thread, one by one."""
    if threads <= 1:
        yield from map(fn, items)
        return
    with ThreadPoolExecutor(threads) as pool:
        ahead: deque = deque()
        for item in items:
            ahead.append(pool.submit(fn, item))
            if len(ahead) >= 2 * threads:
                yield ahead.popleft().result()
        while ahead:
            yield ahead.popleft().result()
