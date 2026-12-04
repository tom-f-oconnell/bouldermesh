"""Meshing steps' times per machine before and after a moment (a deploy), from a copy of the server's step_runs.

Each step's time is per photo (its units), as the median of the runs on each side, with how many runs and the middle
half's range. Matching's grows with the square of the photos, so it is given per hundred pairs as well.

    python3 compare.py <copy of bouldermesh.sqlite> "2026-12-04 10:00" [--days 14] [--kind boulder]

Copy the database first (no long reads on the live one): on the server,
python3 -c 'import sqlite3; s = sqlite3.connect("data/bouldermesh.sqlite"); d = sqlite3.connect("/tmp/bm.sqlite"); s.backup(d)'
"""
import argparse
import sqlite3
import statistics
from datetime import datetime

STEPS = ["people", "add", "features", "matching", "mapper", "rest", "level", "undistort", "people-undistorted", "import",
         "dense", "mesh", "texture"]


def spread(xs: list[float]) -> str:
    if not xs:
        return "-"
    q = statistics.quantiles(xs, n=4, method="inclusive") if len(xs) > 1 else [xs[0]] * 3
    return f"{q[1]:7.2f} ({q[0]:.2f}-{q[2]:.2f}) n={len(xs)}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("split", help="local time the change went live, e.g. '2026-12-04 10:00'")
    ap.add_argument("--days", type=float, default=14, help="how far back the 'before' side goes")
    ap.add_argument("--kind", help="only runs of this kind (boulder, harvest, user)")
    ap.add_argument("--least", type=int, default=5, help="photos a run needs to count")
    a = ap.parse_args()
    split = datetime.strptime(a.split, "%Y-%m-%d %H:%M").timestamp()
    con = sqlite3.connect(a.db)
    rows = con.execute("SELECT step, machine, kind, units, started, seconds FROM step_runs WHERE started > ? AND units >= ?"
                       + (" AND kind = ?" if a.kind else ""),
                       (split - a.days * 86400, a.least, *([a.kind] if a.kind else []))).fetchall()
    con.close()
    by: dict = {}
    for step, machine, kind, units, started, seconds in rows:
        if step not in STEPS or not seconds:
            continue
        per = seconds / units if step != "matching" else seconds / (units * (units - 1) / 2 / 100)
        by.setdefault((machine, step), ([], []))[started >= split].append(per)
    print(f"seconds a photo (matching: a hundred pairs), median (middle half) n; before: {a.days:g} days to {a.split}")
    for machine in sorted({m for m, _ in by}):
        print(f"\n{machine}")
        for step in STEPS:
            if (machine, step) in by:
                before, after = by[(machine, step)]
                change = f"{statistics.median(after) / statistics.median(before) - 1:+.0%}" if before and after else ""
                print(f"  {step:20} before {spread(before):34} after {spread(after):34} {change}")


if __name__ == "__main__":
    main()
