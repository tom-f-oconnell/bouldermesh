"""Holds of a mesh that someone who knows them has described, for the replica setter to match in place of what the mesh
shows of them (replica.climb()'s "given"): a mesh from web photos shows a hold as a bulge, and not what fingers get.

Kept in the mesh's FILE as {"holds": {key: {"p": where the hold is, in the mesh's coordinates, "near": how far from there
a climb's hold counts as it, "given": {"shape", its measures, "turn_deg"}, "by", "at"}}}. A hold is told by where it is
(as beta's edits are), so a description is every set's and video's that uses the hold, and stays when beta is found again.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import beta

FILE = "described.json"
NEAR_M = 0.06               # a climb's hold is a described one within this of it
# each shape's measures (gripshapes.py's arguments): {name: (least, most, usual)}, millimetres and degrees
SHAPES = {
    "ledge": {"depth": (3, 120, 20), "width": (15, 300, 100), "lean_deg": (-60, 45, 0)},
    "jug": {"depth": (20, 120, 45), "width": (40, 300, 120)},
    "pocket": {"width": (12, 150, 40), "height": (12, 100, 25), "depth": (5, 100, 25)},
    "block": {"width": (10, 200, 40), "height": (20, 300, 120), "depth": (10, 150, 40)},
    "dome": {"radius": (40, 400, 120), "height": (5, 150, 50)},
}


def checked(given) -> dict:
    """A description as it's kept: its shape, every one of that shape's measures, and how it's turned.

    Raises:
        ValueError: no such shape, or a measure that isn't a number within its range.
    """
    shape = given.get("shape") if isinstance(given, dict) else None
    if not isinstance(shape, str) or shape not in SHAPES:
        raise ValueError("shape is one of " + ", ".join(SHAPES))
    out = {"shape": shape}
    for name, (least, most, usual) in {**SHAPES[shape], "turn_deg": (-180, 180, 0)}.items():
        x = given.get(name, usual)
        if not isinstance(x, (int, float)) or isinstance(x, bool) or not least <= x <= most:
            raise ValueError(f"{name.removesuffix('_deg')} is a number from {least} to {most}")
        out[name] = round(float(x), 1)
    if shape == "dome" and out["height"] > out["radius"]:
        raise ValueError("a dome's height is at most its radius")
    return out


def load(mesh_dir: Path) -> dict[str, dict]:
    """A mesh's described holds, {key: ...} (see the top)."""
    try:
        got = json.loads((Path(mesh_dir) / FILE).read_text())["holds"]
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def save(mesh_dir: Path, described: dict[str, dict]) -> None:
    tmp = Path(mesh_dir) / (FILE + ".partial")
    tmp.write_text(json.dumps({"holds": described}))
    tmp.replace(Path(mesh_dir) / FILE)


def apply(holds: list[dict], described: dict[str, dict]) -> list[dict]:
    """A climb's holds, each described one with its description ("given")."""
    which = beta.edited_holds(holds, described)
    return [{**h, "given": described[which[str(h["id"])]]["given"]} if str(h.get("id")) in which else h for h in holds]


def put(mesh_dir: Path, holds: list[dict], hid: str, given: dict | None, metres_per_unit: float, by: str | None = None) -> None:
    """Describe one of a climb's holds (None: no longer), in place of any description it had."""
    described = load(mesh_dir)
    hold = next(h for h in holds if str(h.get("id")) == hid)
    described.pop(beta.edited_holds(holds, described).get(hid), None)
    if given is not None:
        described[beta.hold_id(hold["p"])] = {"p": [float(x) for x in hold["p"]], "near": NEAR_M / metres_per_unit, "given": given,
                                              "by": by, "at": time.time()}
    save(mesh_dir, described)


def moved(described: dict[str, dict], move, scale: float) -> dict[str, dict]:
    """Descriptions for another mesh of the same rock, whose coordinates move(p) gives and whose units are scale times as many."""
    out = {}
    for d in described.values():
        p = move(d["p"])
        out[beta.hold_id(p)] = {**d, "p": p, "near": d["near"] * scale}
    return out


def front(holds: list[dict], cams: list[dict], metres_per_unit: float) -> list[list[float]] | None:
    """Where each hold is as seen from where the photos were taken, [[metres to the right, metres up]], to draw them;
    None if that isn't known, as the drawing might be back to front."""
    import numpy as np

    import holdlib
    centres = [c["c"] for c in holdlib.cameras(cams, metres_per_unit)]
    P = np.array([h["p"] for h in holds], float) * metres_per_unit
    if not centres:
        return None
    mid = P.mean(0)
    back = np.median(centres, axis=0) - mid
    back[1] = 0
    if np.linalg.norm(back) < 0.3:
        return None
    back /= np.linalg.norm(back)
    right = np.cross([0.0, 1.0, 0.0], back)
    return [[round(float(d @ right), 3), round(float(d[1]), 3)] for d in P - mid]
