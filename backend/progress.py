"""Step-by-step progress of a background job, for the UI's progress bars."""
from __future__ import annotations

import json
import threading
import time
from typing import Callable

from climbs.common import jobctl


class Tracker:
    """Named steps of one job, each with a 0-1 fraction that only ever goes up, and once begun, when it began
    ("started") and once ended, how long it ran ("seconds"), for timings.py. A step that runs again after it ended (the
    photos placed again from the CPU's SIFT) counts the time of each run, not the span from its first start to its
    last end, which held the steps run in between; "runs" then has each run's seconds.

    Args:
        steps: (key, label, weight) per step, in order, or (key, label, weight, True) for one that runs alongside
            the others, on a thread of its own: it neither ends the steps before it nor is ended by those after, but
            by end(). Weights are rough relative durations, used only for the overall percentage.
        save: called with the JSON snapshot when something changes, at most every 0.5 s
            except when a step starts or ends; a change held back by that is saved once the 0.5 s is up (so the last
            of a burst isn't lost, as a texture step's 60% was behind its 30% on Dec 3, 2026, for 40 min).
        where: where steps that start are run, for the UI (at()): "server", "machine" (one that takes work from the
            server), "waiting" (for a machine to take it), "volunteers", or "server+volunteers" (the server, with what
            volunteers fetch for it). None to leave it unsaid.
    """

    def __init__(self, steps: list[tuple], save: Callable[[str], None] | None = None, where: str | None = None):
        self.steps = [{"key": k, "label": l, "weight": w, "frac": 0.0, "detail": "", "state": "pending", "parallel": bool(rest and rest[0])}
                      for k, l, w, *rest in steps]
        self.where = where
        self._save = save
        self._last = 0.0
        self._late: threading.Timer | None = None     # saving what was held back by the 0.5 s
        self._lock = threading.RLock()     # steps alongside others report from their own threads

    def _step(self, key: str) -> dict | None:
        return next((s for s in self.steps if s["key"] == key), None)

    def update(self, key: str, frac: float = 0.0, detail: str | None = None, count: tuple[int, int, str] | None = None,
               upto: float | None = None) -> None:
        """Report progress on a step, which also ends any step before it. Where the steps that
        don't run a tool get stopped: raises Cancelled if the job has been. count: (done, of, what), as "2/17
        climbs", for the UI to show what's done rather than frac, where the detail doesn't say "x of y". upto: the
        fraction its next report will say, where it says nothing in between (a tool's phase that prints nothing till it
        ends), for the page to move its bar towards at its pace meanwhile (stepDone())."""
        jobctl.check()
        with self._lock:
            s = self._step(key)
            if s is None:
                return
            changed = s["state"] != "running"
            now = time.time()
            if changed:
                s.setdefault("started", now)
                s["run_from"] = now
                s["frac_at"] = now
            if changed and "where" not in s and self.where:
                s["where"] = self.where
            for other in [] if s["parallel"] else self.steps:
                if other is s:
                    break
                if other["state"] in ("pending", "running") and not other["parallel"]:
                    self._end(other, "done")
            s["state"] = "running"
            if min(float(frac), 1.0) > s["frac"]:
                s["frac_at"] = now      # when it last moved on: its pace (steptimes.step_left())
            s["frac"] = max(s["frac"], min(float(frac), 1.0))
            if upto is not None and upto > s["frac"]:
                s["upto"] = min(float(upto), 1.0)
            else:
                s.pop("upto", None)
            if detail is not None:
                s["detail"] = detail
            if count is not None:
                s["count"] = list(count)
            self._flush(changed)

    def times(self, key: str, started: float | None, frac_at: float | None, upto: float | None = None) -> None:
        """When a step began and last moved on where it runs (a machine's, "@@times"), for a tracker that began following
        it later: as after a restart here, which took a step up hours in as if it had just begun."""
        with self._lock:
            s = self._step(key)
            if s is None or s["state"] != "running":
                return
            if started and started < s.get("started", started + 1):
                s["started"] = started
            if started and "run_from" in s and not s.get("runs") and started < s["run_from"]:
                s["run_from"] = started
            if frac_at and frac_at > s.get("frac_at", 0):
                s["frac_at"] = frac_at
            if upto and upto > s["frac"]:
                s["upto"] = min(upto, 1.0)
            self._flush(False)

    def end(self, key: str, state: str = "done", detail: str | None = None) -> None:
        """End a step, as one alongside the others is ended when its thread is done."""
        with self._lock:
            s = self._step(key)
            if s is None or s["state"] not in ("pending", "running"):
                return
            if detail is not None:
                s["detail"] = detail
            self._end(s, state)
            self._flush(True)

    def at(self, where: str | None, key: str | None = None) -> None:
        """Say where the work is done (as `where` in Tracker()): of the step with this key, now, or without one, of the
        steps that start from now on, as when meshing goes to a machine (the snapshot's own "where")."""
        with self._lock:
            s = self._step(key) if key is not None else None
            if key is None and self.where != where:
                self.where = where
            elif s is not None and s.get("where") != where:
                s["where"] = where
            else:
                return
            self._flush(True)

    def units(self, key: str, n: int) -> None:
        """Say how much the step with this key has to do, when that isn't its project's photos (a boulder's climbs to
        harvest): kept with its time (steptimes.py), to tell from it how long one like it takes."""
        with self._lock:
            s = self._step(key)
            if s is not None:
                s["units"] = n

    def expect(self, key: str, seconds: float) -> None:
        """Say about how long the step with this key takes, where there are no runs of it yet to tell from
        (steptimes.py): its "typical" in the snapshot until it ends, which the server's own estimate takes the place of
        once it has one (with_typicals())."""
        with self._lock:
            s = self._step(key)
            if s is not None:
                s["typical"] = round(float(seconds), 1)

    def skip(self, key: str, detail: str | None = None) -> None:
        """Say the step with this key won't be run (a fit whose frames stay where the one before had them), and why if
        given: skipped, and left out of the count of steps, unless it's reported on after all."""
        with self._lock:
            s = self._step(key)
            if s is not None and s["state"] == "pending":
                s["state"] = "skipped"
                if detail is not None:
                    s["detail"] = detail
                self._flush(True)

    def callback(self, key: str) -> Callable[..., None]:
        """A progress(frac, detail) function for code that doesn't need to know about steps. Its .at(where) says where
        that step's work is done (at())."""
        def report(frac: float = 0.0, detail: str | None = None) -> None:
            self.update(key, frac, detail)
        report.at = lambda where: self.at(where, key)
        return report

    def finish(self, state: str = "done") -> None:
        """End the job: running steps get `state`; pending ones are done, or skipped if it failed."""
        with self._lock:
            for s in self.steps:
                if s["state"] == "running":
                    self._end(s, state)
                elif s["state"] == "pending":
                    self._end(s, "done" if state == "done" else "skipped")
            self._flush(True)

    def skip_rest(self) -> None:
        """Later steps won't run (e.g. no reconstruction after a poor harvest)."""
        with self._lock:
            for s in self.steps:
                if s["state"] == "running":
                    self._end(s, "done")
                elif s["state"] == "pending":
                    self._end(s, "skipped")
            self._flush(True)

    @staticmethod
    def _end(s: dict, state: str) -> None:
        s["state"] = state
        if state == "done":
            s["frac"] = 1.0
        if "run_from" in s:
            s["ended"] = time.time()
            s.setdefault("runs", []).append(s["ended"] - s.pop("run_from"))

    def snapshot(self) -> dict:
        counted = [s for s in self.steps if s["state"] != "skipped"]
        total = sum(s["weight"] for s in counted) or 1
        return {"overall": round(100 * sum(s["weight"] * s["frac"] for s in counted) / total, 1),
                **({"where": self.where} if self.where else {}),
                "steps": [{**{k: s[k] for k in ("key", "label", "frac", "detail", "state")},
                           **({"parallel": True} if s["parallel"] else {}),
                           **({"where": s["where"]} if s.get("where") else {}),
                           **({"units": s["units"]} if "units" in s else {}),
                           **({"typical": s["typical"]} if "typical" in s and s["state"] in ("pending", "running") else {}),
                           **({"count": s["count"]} if "count" in s else {}),
                           **({"started": round(s["started"], 1)} if "started" in s else {}),
                           **({"run_started": round(s["run_from"], 1)} if s.get("runs") and "run_from" in s else {}),
                           **({"frac_at": round(s["frac_at"], 1)} if s["state"] == "running" and "frac_at" in s else {}),
                           **({"upto": round(s["upto"], 4)} if s["state"] == "running" and "upto" in s else {}),
                           **({"seconds": round(sum(s["runs"]), 1)} if s.get("runs") else {}),
                           **({"runs": [round(r, 1) for r in s["runs"]]} if len(s.get("runs") or []) > 1 else {})}
                          for s in self.steps]}

    def _flush(self, force: bool) -> None:
        if not self._save:
            return
        wait = 0.5 - (time.time() - self._last)
        if force or wait <= 0:
            self._last = time.time()
            self._save(json.dumps(self.snapshot()))
        elif self._late is None:
            self._late = threading.Timer(wait, self._flush_late)
            self._late.daemon = True
            self._late.start()

    def _flush_late(self) -> None:
        with self._lock:
            self._late = None
            self._last = time.time()
            self._save(json.dumps(self.snapshot()))
