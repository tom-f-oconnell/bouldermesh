"""What this process's memory holds, for the owner: the server (4 GB in all on the public box) sat at 2-3 GB a quarter of an
hour after starting, and anything heavy on top ran it out (Dec 8, 2026).

report() says how much the process takes (resident and swapped), how much of that the C allocator holds free (memory
freed in Python but kept, which malloc_trim() can hand back), Python's objects by type, the biggest numpy arrays and
byte strings, and the module-level names that hold the most (sizes followed through what they refer to). watch() is a
loop for a thread of its own that writes a smaller report, with what each thread is doing, whenever memory jumps or
runs short, so that what ran a server out of memory is written down before it's killed.
"""
from __future__ import annotations

import collections
import ctypes
import gc
import json
import os
import sys
import threading
import time
import types
from pathlib import Path
from typing import Callable

MB = 2**20
JUMP = 300 * MB     # a rise in the process's memory within WATCH_EVERY * 2 that gets written down (watch())
SHORT = 0.12        # of the machine's memory left available, below which watch() writes down what's going on
WATCH_EVERY = 20    # seconds between watch()'s looks
QUIET = 600         # seconds at least between two of watch()'s reports
TRIM_OVER = 256 * MB      # free memory the C allocator keeps, over which watch() hands it back (trim())
ARENAS = 2          # the C allocator's heaps at most (limit_arenas()); glibc's own is 8 a core
CENSUS_ROOM = 1024 * MB   # the machine's memory available below which report() leaves out its census and holders
FOLLOW_MOST = 300_000    # objects followed from one module-level name at most (holders()), so a report takes seconds
GLANCE_MOST = 1000       # and those looked at first, to tell which names are the biggest (_glance())
NOT_HELD = (types.ModuleType, type, types.FunctionType, types.BuiltinFunctionType)     # not followed from a name (holders())


def process() -> dict:
    """This process's memory, in MB: resident, swapped, and its peak resident (VmHWM)."""
    out = {}
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            key, _, rest = line.partition(":")
            if key in ("VmRSS", "VmSwap", "VmHWM", "RssAnon"):
                out[key] = round(int(rest.split()[0]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return {"rss": out.get("VmRSS"), "swap": out.get("VmSwap"), "peak": out.get("VmHWM"), "anon": out.get("RssAnon"),
            "threads": threading.active_count()}


class _Mallinfo2(ctypes.Structure):
    _fields_ = [(n, ctypes.c_size_t) for n in ("arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks", "fsmblks",
                                                "uordblks", "fordblks", "keepcost")]


def _libc():
    try:
        return ctypes.CDLL("libc.so.6")
    except OSError:
        return None


def allocator() -> dict | None:
    """The C allocator's (glibc's mallinfo2), in MB: its heaps' size, what's in use there, what's free there but kept,
    and what's in blocks of their own (big allocations, numpy's arrays among them). None where it can't be asked."""
    libc = _libc()
    if libc is None or not hasattr(libc, "mallinfo2"):
        return None
    libc.mallinfo2.restype = _Mallinfo2
    m = libc.mallinfo2()
    return {"heaps": round(m.arena / MB, 1), "in_use": round(m.uordblks / MB, 1), "free_kept": round(m.fordblks / MB, 1),
            "own_blocks": round(m.hblkhd / MB, 1), "own_blocks_n": m.hblks}


def traced(top: int = 15) -> list[dict] | None:
    """Where what's allocated now was allocated (tracemalloc's, numpy's arrays among it), by traceback, most first:
    [{mb, blocks, where: [file:line, innermost last]}]; None if tracemalloc isn't tracing."""
    import tracemalloc
    if not tracemalloc.is_tracing():
        return None
    stats = tracemalloc.take_snapshot().statistics("traceback")[:top]
    return [{"mb": round(st.size / MB, 1), "blocks": st.count,
             "where": [f"{f.filename.rsplit('/', 2)[-1] if '/backend/' not in f.filename else f.filename.rsplit('/backend/', 1)[-1]}:{f.lineno}"
                       for f in st.traceback]} for st in stats]


def limit_arenas(most: int = ARENAS) -> bool:
    """Have the C allocator make at most this many heaps (glibc's M_ARENA_MAX): with its own limit, 8 a core, each of
    the server's many threads can be given a heap of its own, and what one frees stays kept there for that thread
    alone. On Dec 8, 2026 the server's heaps held 961 MB free of 1388 MB, with 3.7 GB for everything. Takes effect for
    threads that ask for memory from then on."""
    libc = _libc()
    return bool(libc is not None and hasattr(libc, "mallopt") and libc.mallopt(-8, most))


def trim() -> dict:
    """Hand back to the system what the C allocator keeps free (malloc_trim(0)): the process's memory before and after."""
    before = process()
    libc = _libc()
    done = bool(libc.malloc_trim(0)) if libc is not None and hasattr(libc, "malloc_trim") else None
    return {"before": before, "after": process(), "released": done}


def _nbytes(o) -> int:
    """An object's own memory: for a numpy array, its data's too if it owns it (getsizeof() counts that itself)."""
    try:
        return sys.getsizeof(o)
    except Exception:  # noqa: BLE001 - one that won't say
        return 0


def _first_met(refs: list, seen: set[int], alone: int) -> list:
    """Those of what an object refers to (refs) that the collector doesn't follow and that weren't met before. seen notes
    only those that could be met again, as more than this object refers to them (alone: _alone()): most aren't, and
    noting every string took ~70 bytes for each."""
    out = []
    for r in refs:
        if not gc.is_tracked(r):
            if sys.getrefcount(r) > alone:
                if id(r) in seen:
                    continue
                seen.add(id(r))
            out.append(r)
    return out


def _alone() -> int:
    """How many references _first_met() finds to what one object alone refers to, which depends on Python's version."""
    one, n = [object()], 1
    while True:
        seen: set[int] = set()
        _first_met(gc.get_referents(one), seen, n)
        if not seen:
            return n
        n += 1


def census(top: int = 40) -> dict:
    """Python's objects by type: how many and their own bytes (sys.getsizeof; a numpy array's data counted with it),
    most first; the biggest numpy arrays and byte strings; and how many objects in all. Those the collector follows,
    and those it doesn't as they're referred to: strings, bytes, numbers and numpy arrays, and the dicts and tuples of
    nothing but those, which it doesn't follow either (a cache of arrays by name, say), with what's in them."""
    gc.collect()
    objs = gc.get_objects()
    of_type: dict[type, list[int]] = collections.defaultdict(lambda: [0, 0])
    arrays, blobs = [], []
    leaves: set[int] = set()
    alone, n = _alone(), len(objs)

    def count(o) -> None:
        t = type(o)
        size = _nbytes(o)
        rec = of_type[t]
        rec[0] += 1
        rec[1] += size
        if size > MB:
            if t.__name__ == "ndarray":
                arrays.append((size, getattr(o, "shape", None), str(getattr(o, "dtype", ""))))
            elif t in (bytes, bytearray, str):
                blobs.append((size, t.__name__))
    todo = []       # dicts and tuples the collector doesn't follow, to look in
    for o in objs:
        count(o)
        todo.append(o)
        while todo:
            try:
                refs = gc.get_referents(todo.pop())
            except Exception:  # noqa: BLE001 - its own size is counted
                continue
            for r in _first_met(refs, leaves, alone):
                n += 1
                count(r)
                if type(r) in (dict, tuple):
                    todo.append(r)
    del objs, leaves
    by: dict[str, list[int]] = {}
    for t, (count_, size) in of_type.items():
        name = t.__qualname__ if t.__module__ == "builtins" else f"{t.__module__}.{t.__qualname__}"
        had = by.get(name, (0, 0))
        by[name] = [had[0] + count_, had[1] + size]
    rows = sorted(by.items(), key=lambda kv: -kv[1][1])[:top]
    arrays.sort(key=lambda a: -a[0])
    blobs.sort(key=lambda b: -b[0])
    return {"objects": n, "mb": round(sum(v[1] for v in by.values()) / MB, 1),
            "by_type": [{"type": k, "n": v[0], "mb": round(v[1] / MB, 1)} for k, v in rows],
            "arrays_mb": round(sum(a[0] for a in arrays) / MB, 1),
            "biggest_arrays": [{"mb": round(s / MB, 1), "shape": list(sh) if sh else None, "dtype": d} for s, sh, d in arrays[:20]],
            "biggest_strings": [{"mb": round(s / MB, 1), "kind": k} for s, k in blobs[:20]]}


def _glance(root, most: int = GLANCE_MOST) -> int:
    """About how many bytes a name holds, from the first objects reached from it, nearest first."""
    seen, line, total = set(), collections.deque([root]), 0
    while line and len(seen) < most:
        o = line.popleft()
        if id(o) in seen or isinstance(o, NOT_HELD):
            continue
        seen.add(id(o))
        total += _nbytes(o)
        try:
            line.extend(gc.get_referents(o))
        except Exception:  # noqa: BLE001 - counted alone
            pass
    return total


def _deep(root, seen: set[int], budget: int) -> tuple[int, int, bool]:
    """Bytes reachable from root not counted already (seen), following at most budget objects: (bytes, objects,
    whether it stopped short)."""
    total = n = 0
    stack = [root]
    while stack:
        o = stack.pop()
        if id(o) in seen or isinstance(o, NOT_HELD):
            continue
        seen.add(id(o))
        total += _nbytes(o)
        n += 1
        if n >= budget:
            return total, n, True
        try:
            stack.extend(gc.get_referents(o))
        except Exception:  # noqa: BLE001 - an object that won't say: counted alone
            pass
    return total, n, False


def holders(modules: list[types.ModuleType], top: int = 30) -> list[dict]:
    """The module-level names of these modules that hold the most memory, followed through what they refer to (each
    object counted for the first name that reaches it, biggest names first by a quick look: _glance()), most first."""
    roots = []
    for mod in modules:
        try:
            names = list(object.__getattribute__(mod, "__dict__").items())
        except Exception:  # noqa: BLE001 - left out
            continue
        for name, value in names:
            if isinstance(value, (*NOT_HELD, str, int, float, bool)) \
                    or value is None or name.startswith("__"):
                continue
            roots.append((f"{mod.__name__}.{name}", value))
    roots.sort(key=lambda r: -_glance(r[1]))
    seen: set[int] = set()
    out = []
    for name, value in roots:
        size, n, short = _deep(value, seen, FOLLOW_MOST)
        if size > MB:
            out.append({"name": name, "mb": round(size / MB, 1), "objects": n, **({"at_least": True} if short else {})})
    out.sort(key=lambda r: -r["mb"])
    return out[:top]


def modules_under(folder: Path) -> list[types.ModuleType]:
    """The modules loaded from files in folder (or under it). A lazily loaded one (dbm's, the server's: asking its
    __file__ loads it, and _gdbm isn't installed) is told by its own dict, without loading it."""
    out = []
    for m in list(sys.modules.values()):
        try:
            f = object.__getattribute__(m, "__dict__").get("__file__")
        except Exception:  # noqa: BLE001 - not a module as others are
            continue
        if isinstance(f, str) and Path(f).resolve().is_relative_to(folder):
            out.append(m)
    return out


def report(modules: list[types.ModuleType], deep: bool = True) -> dict:
    """The whole report: process, allocator, census and, with deep, holders(). Takes a few seconds on a big process,
    holding the interpreter meanwhile."""
    began = time.time()
    out = {"at": began, "process": process(), "allocator": allocator()}
    room = available()
    if room is not None and room < CENSUS_ROOM:     # its lists of every object could be what runs the machine out
        out["left_out"] = f"census and holders: only {room / MB:.0f} MB of the machine's memory available"
        deep = False
    else:
        out["census"] = census()
    if deep:
        out["holders"] = holders(modules)
    out["seconds"] = round(time.time() - began, 1)
    return out


def save(report_: dict, dest: Path) -> Path:
    """Write a report as JSON in dest (memory-<time>.json); its path."""
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / time.strftime(f"memory-%Y%m%d-%H%M%S-{os.getpid()}.json", time.localtime(report_.get("at") or time.time()))
    path.write_text(json.dumps(report_, indent=1))
    return path


def available() -> int | None:
    """The machine's memory available, in bytes (MemAvailable)."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def available_share() -> float | None:
    """The share of the machine's memory available (MemAvailable of MemTotal)."""
    try:
        info = {k: int(v.split()[0]) for k, _, v in (line.partition(":") for line in Path("/proc/meminfo").read_text().splitlines())
                if k in ("MemAvailable", "MemTotal")}
        return info["MemAvailable"] / info["MemTotal"]
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return None


def watch(on_event: Callable[[str], None], every: float = WATCH_EVERY) -> None:
    """Loop for a thread of its own: when the process's memory rises by JUMP or more between looks two apart, or the
    machine's available memory falls under SHORT, on_event(why) is called (once per QUIET at most), for the caller to
    write down what each thread is doing. The census isn't taken then: a list of every object, near running out, could
    be what does. It also hands back what the C allocator keeps free, when that's over TRIM_OVER."""
    marks: collections.deque = collections.deque(maxlen=3)
    last = None
    while True:
        time.sleep(every)
        try:
            kept = (allocator() or {}).get("free_kept") or 0
            if kept * MB > TRIM_OVER:
                trim()
            p = process()
            held = ((p["rss"] or 0) + (p["swap"] or 0)) * MB
            marks.append(held)
            share = available_share()
            why = None
            if len(marks) >= 2 and held - min(marks) >= JUMP:
                why = f"memory up {(held - min(marks)) / MB:.0f} MB in {every * (len(marks) - 1):.0f} s, to {held / MB:.0f} MB"
            elif share is not None and share < SHORT:
                why = f"the machine's memory nearly out: {share:.0%} available, this process {held / MB:.0f} MB"
            if why and (last is None or time.time() - last >= QUIET):
                last = time.time()
                on_event(why)
        except Exception as e:  # noqa: BLE001 - never let the thread die
            print(f"memory watch: {type(e).__name__}: {e}", flush=True)
