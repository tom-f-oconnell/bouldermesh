"""The cores and memory a job may use, and a pool for doing each of many photos at once within them.

Steps that work a photo at a time in Python (finding people, warping masks, sharper undistorted photos, text masks)
spend most of it reading and writing images, which OpenCV and PIL do with the interpreter's lock let go: a few
threads over the photos run them side by side.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable, Iterator, TypeVar

T, R = TypeVar("T"), TypeVar("R")
RESERVE_GB = 2.0        # memory left aside for the rest of the job and the machine, as photo_threads() counts it


def _given(count: Callable[[], int]) -> Callable[[], int]:
    """count()'s cores, or fewer where BOULDERMESH_CPUS says so (rounded up): a worker's --cpus for jobs it runs
    without a container (on a Mac), which no quota holds them to."""
    def limited() -> int:
        n = count()
        try:
            return max(1, min(n, math.ceil(float(os.environ["BOULDERMESH_CPUS"]))))
        except (KeyError, ValueError, OverflowError):
            return n
    limited.__wrapped__, limited.__doc__ = count, count.__doc__
    return limited


@_given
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


def mac_free_gb(vm_stat: str) -> float | None:
    """Memory free on a Mac, from what vm_stat prints: its free pages and those it gives up when asked (inactive,
    speculative, purgeable), as Linux's MemAvailable counts; None if it doesn't say."""
    size = re.search(r"page size of (\d+) bytes", vm_stat)
    pages = {m[1]: int(m[2]) for m in re.finditer(r'^"?Pages ([a-z ]+?)"?:\s+(\d+)\.', vm_stat, re.M)}
    if not size or "free" not in pages:
        return None
    return sum(pages.get(k, 0) for k in ("free", "inactive", "speculative", "purgeable")) * int(size[1]) / 2**30


def memory_free_gb() -> float | None:
    """Memory free for this process: MemAvailable, or less where a memory limit (cgroup memory.max) leaves less of it
    unused (its anonymous memory counted, not the page cache, which gives way); on a Mac, what vm_stat says is free
    (mac_free_gb()); None if nothing says."""
    if sys.platform == "darwin":
        try:
            return mac_free_gb(subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout)
        except (OSError, subprocess.SubprocessError):
            return None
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
