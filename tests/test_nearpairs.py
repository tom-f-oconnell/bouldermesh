#!/usr/bin/env python3
"""Which pairs of a phone capture's photos are matched (nearpairs.py): made-up captures, laps of stops round a rock, with
a blink of the tracking and photos it didn't place; and the weakly tied photos found in a made-up database. Offline.

    ./venv/bin/python tests/test_nearpairs.py
"""
from __future__ import annotations

import math
import pathlib
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import nearpairs  # noqa: E402


def look(yaw: float) -> list[float]:
    """The turn (w, x, y, z) of a camera looking along yaw radians from +Z, about +Y (the image's z axis forward)."""
    return [math.cos(yaw / 2), 0.0, math.sin(yaw / 2), 0.0]


def lap(stops: int, each: int, spell: str = "a", r: float = 4.0, t0: float = 0.0) -> dict[str, dict]:
    """A lap of stops round a rock at the origin (0.84 m apart, at 30 of them), each photo fanned across it."""
    out = {}
    for k in range(stops):
        a = 2 * math.pi * k / stops
        p = [r * math.sin(a), 1.5, r * math.cos(a)]
        for j in range(each):
            yaw = a + math.pi + math.radians(12 * (j - each / 2))
            out[f"{spell}_{k:03d}_{j:02d}.jpg"] = {"t": t0 + k * 20 + j, "ar": {"s": spell, "p": p, "q": look(yaw), "track": "normal"}}
    return out


f = nearpairs._forward(look(math.pi / 2))
assert abs(f[0] - 1) < 1e-9 and abs(f[2]) < 1e-9, f     # turned a quarter about up: looks along +X

# too few placed photos: every pair
small = lap(4, 5)
assert nearpairs.choose(sorted(small), small) is None

# a lap of 30 stops of 10 photos: a small share of the pairs, every photo's own stop among them, every stop tied to every other
blobs = lap(30, 10)
names = sorted(blobs)
pairs, how = nearpairs.choose(names, blobs)
assert how["stops"] == 30 and how["spells"] == 1 and how["placed"] == 300, how
assert how["pairs"] < 0.25 * how["of"], how
got = set(pairs)
assert all(a < b for a, b in pairs)
assert ("a_000_00.jpg", "a_000_09.jpg") in got, "a stop's photos are matched with each other"
assert ("a_000_00.jpg", "a_015_00.jpg") in got, "stops across the rock, by their chosen photos"
assert ("a_000_03.jpg", "a_015_07.jpg") not in got, "but not every pair of them"
stop_of = lambda n: n[:5]  # noqa: E731
tied = {(stop_of(a), stop_of(b)) for a, b in pairs}
assert all((f"a_{i:03d}", f"a_{j:03d}") in tied for i in range(30) for j in range(i + 1, 30)), "every stop with every other"

# a blink: the rest of the lap in a spell of its own, its places 47 cm off; and two photos the phone didn't place
later = lap(30, 10, spell="a.2", t0=10000)
later = {n: b for n, b in later.items() if int(n[4:7]) >= 20}
for b in later.values():
    b["ar"]["p"] = [b["ar"]["p"][0] + 0.47, b["ar"]["p"][1], b["ar"]["p"][2]]
early = {n: b for n, b in blobs.items() if int(n[2:5]) < 20}
both = {**early, **later}
lost = {"lost_1.jpg": {"t": 5000, "ar": {"s": "a", "p": [0, 1.5, 4.0], "q": look(math.pi), "track": "limited"}}, "web.jpg": {}}
names = sorted([*both, *lost])
pairs, how = nearpairs.choose(names, {**both, **lost})
assert how["spells"] == 2 and how["unplaced"] == 2 and how["stops"] == 30, how
got = set(pairs)
assert all((min(x, y), max(x, y)) in got for x in lost for y in names if x != y), "those not placed: with every photo"
assert any(a.startswith("a.2") or b.startswith("a.2") for a, b in pairs if (a.startswith("a_") or b.startswith("a_"))), \
    "the two spells are tied together by their stops"
near_across = {(stop_of(a), stop_of(b)) for a, b in pairs if a[:3] == "a.2" or b[:3] == "a.2"}
assert all(any(s[0] == f"a_{i:03d}" or s[1] == f"a_{i:03d}" for s in near_across) for i in range(20))

# again(): a weak photo with every photo not already matched
more = nearpairs.again(["x", "y", "z"], [("x", "y")], ["x"])
assert more == [("x", "z")], more

# weak(): photos with fewer than WEAK_PAIRS pairs of GOOD_INLIERS inliers
with tempfile.TemporaryDirectory() as d:
    db = pathlib.Path(d) / "database.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE images (image_id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("CREATE TABLE two_view_geometries (pair_id INTEGER PRIMARY KEY, rows INTEGER)")
    con.executemany("INSERT INTO images VALUES (?, ?)", [(i, f"p{i}.jpg") for i in range(1, 9)])
    rows = []
    for i in range(1, 8):           # photos 1-7 each well matched with every other of them; 8 with all, but weakly
        for j in range(i + 1, 8):
            rows.append((i * nearpairs.MAXID + j, 200))
        rows.append((i * nearpairs.MAXID + 8, nearpairs.GOOD_INLIERS - 1))
    con.executemany("INSERT INTO two_view_geometries VALUES (?, ?)", rows)
    con.commit(); con.close()
    weakest, n = nearpairs.weak(db)
    assert weakest == ["p8.jpg"] and n == 8, (weakest, n)
print("nearpairs ok")
