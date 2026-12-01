#!/usr/bin/env python3
"""A made-up gym to try the setter (replica.py) on: holds of known shape (gripshapes.py) as its library, and an upright,
a 30 degree and a 45 degree wall, each 5 m by 4.5 m, side by side. It's of no capture ("demo" in the gyms' index), and
only the site's owner sees it.

    python3 backend/demogym.py <data folder>

Run again, it makes the same gym's library and walls again and keeps its plans.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import gripshapes as gs
import gyms
import gymwall
import holdlib

ID = "de300000"
AT = (-85.0, 0.0)       # a gym is found by where it is: where no capture will be taken
FINE_MM = 4             # the shapes' triangles: longer ones read as a mesher's fill (grip.patch()'s guess)
COUNT = 3               # how many of each hold the gym has
LEANS = (0, 30, 45)
WIDE_M, HIGH_M = 5.0, 4.5


def shapes() -> dict:
    """The holds, by their ids: (V, F) in millimetres."""
    all_of = [gs.ledge(6, 90), gs.ledge(10, 90), gs.ledge(15, 90), gs.ledge(20, 100), gs.ledge(20, 100, 20), gs.ledge(20, 100, -20),
              gs.ledge(30, 110, -30), gs.ledge(30, 100), gs.ledge(45, 120), gs.jug(), gs.pocket(20, 25, 25, body=90),
              gs.pocket(40, 25, 25, body=100), gs.block(40, 120, 40), gs.dome(), gs.dome(60, 30), gs.dome(90, 25), gs.ledge(8, 30), gs.dome(25, 15)]
    return {f"{0xde300001 + i:08x}": s for i, s in enumerate(all_of)}


def heights(V, F):
    """A shape (metres) as a library hold's map: how far it stands out at each cell, and where that's known."""
    import numpy as np
    import grip
    n = 2 * int(np.ceil(np.abs(V[:, :2]).max() / holdlib.CELL)) + 5
    H = np.zeros((n, n))
    P = grip.samples(V * 1000, F, 1.0)[0] / 1000
    ij = np.clip(np.round(P[:, :2] / holdlib.CELL).astype(int) + n // 2, 0, n - 1)
    np.maximum.at(H, (ij[:, 1], ij[:, 0]), P[:, 2])
    return H, np.ones((n, n), bool)


def make(root: Path) -> str:
    """Make the gym under root (<data>/gyms), or its library and walls again. Returns its id."""
    import numpy as np
    import replica
    gdir = gyms.folder(root, ID)
    lib = holdlib.Library(gdir)
    lib.holds = []
    for hid, (V, F) in shapes().items():
        V, F = gs.finer(V, F, FINE_MM)
        V = V / 1000
        e = {"id": hid, "kind": "hold", "count": COUNT, "instances": [], "colours": [{"name": "blue", "lab": [66.0, 0.0, -22.0], "rgb": holdlib.lab_to_hex([66.0, 0.0, -22.0]), "n": 1}]}
        H, M = heights(V, F)
        lib._keep_model(e, H, M, V, F, None, 1.0, {"mesh": None})
        e["r_m"] = max(e["r_m"], 0.02)      # the thinnest edge stands out too little to have a footprint
        lib.holds.append(e)
    lib.save()
    found = []
    for i, lean in enumerate(LEANS):
        R = gs.tilt(lean)
        mask = np.ones((round(HIGH_M / gymwall.CELL), round(WIDE_M / gymwall.CELL)), bool)
        o = np.array([i * (WIDE_M + 0.5), 0.0, 0.0])
        found.append(gymwall.Panel(o, R[:, 2], mask, 0.0, 0.0, WIDE_M * HIGH_M, pid=f"de300{i}", u=R[:, 0], v=R[:, 1]))
    gymwall.save(gdir, {"sections": [{"id": "de3000", "meshes": [], "panels": [p.record() for p in found]}], "updated": time.time()})
    replica.library(gdir)       # what a hand gets from each, measured now rather than by the first plan
    with gyms._lock:
        all_gyms = [g for g in gyms.load(root) if g["id"] != ID]
        all_gyms.append({"id": ID, "name": "Demo gym (made up)", "named": True, "lat": AT[0], "lng": AT[1], "created": time.time(),
                         "captures": [], "demo": True, "seen": "owner"})
        gyms._save(root, all_gyms)
    return ID


if __name__ == "__main__":
    print(make(Path(sys.argv[1]) / "gyms"))
