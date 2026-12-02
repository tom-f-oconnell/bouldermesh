"""A board's layout: where each hold is, which shape it is and how it's turned.

For the Tension Board 2 this comes from Tension's own hold tables (the pages "Hold Details Table - Mirror Layout" and
"- Spray Layout" on tensionclimbing.com, which carry their rows as JSON: one hold a row, with its ID, column, row,
direction on a 16-point compass, the smallest board it's on, and its material). The tables are Tension's: they are
read from a file kept outside this repository, never copied into it.

    python3 layout.py <table.json> [size]       # what a layout holds, in a few lines
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

PITCH_MM = 200.0        # one column or row, as Tension's installation guide drills them (7.875 in)
DIRS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
# which crops of the full table each size has: the base set, then what each bigger board adds
SIZES = {"10x8": ("10x8",), "12x8": ("10x8", "12x8 Expansion"), "10x12": ("10x8", "10x12 Expansion"),
         "12x12": ("10x8", "12x8 Expansion", "10x12 Expansion", "12x12 Expansion"),
         "12x16": ("10x8", "12x8 Expansion", "10x12 Expansion", "12x12 Expansion", "12x16 Expansion")}


def shape_of(hold_id: str) -> tuple[str, bool]:
    """A hold's shape, and whether this one is its mirror image: "35L" and "35R" are one shape ("35"), the R its
    mirror; every other ID is a shape of its own."""
    hid = hold_id.strip().upper()
    if len(hid) > 1 and hid[-1] in "LR" and hid[:-1].isdigit():
        return hid[:-1], hid[-1] == "R"
    for pair in ("KFC", "DW", "CW", "WG"):      # the lettered pairs
        if hid in (pair + "L", pair + "R"):
            return pair, hid[-1] == "R"
    return hid, False


def load(table: Path, size: str = "12x12") -> list[dict]:
    """A layout's holds on a board of one size.

    Returns:
        [{id (Tension's), shape, mirrored, x, y (mm: x from the board's middle, to the right as you face it; y up from
        half a row below the lowest row), col, row (Tension's), turn (degrees clockwise from N as you face the board),
        wood (or plastic), crop}], lowest row first.
    """
    out = []
    for r in json.loads(Path(table).read_text()):
        if r["Crop Size"] not in SIZES[size]:
            continue
        col, row = float(r["Hold Coordinate Location (Column)"]), float(r["Hold Coordinate Location (Row)"])
        shape, mirrored = shape_of(r["Hold Identification"])
        out.append({"id": r["Hold Identification"].strip().upper(), "shape": shape, "mirrored": mirrored, "col": col, "row": row,
                    "x": col * PITCH_MM, "y": (row - 0.5) * PITCH_MM, "turn": DIRS.index(r["Hold Directionality"]) * 22.5,
                    "wood": r["Material"] == "Wood", "crop": r["Crop Size"]})
    return sorted(out, key=lambda h: (h["row"], h["col"]))


def sites(holds: list[dict]) -> dict[tuple[int, int], dict]:
    """The holds by their place on the lattice all of them sit on: (2 * column, 2 * row), whole numbers whose sum is
    even for every hold (the main grid's and the grid half a step off it both ways)."""
    return {(int(round(2 * h["col"])), int(round(2 * h["row"]))): h for h in holds}


if __name__ == "__main__":
    holds = load(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "12x12")
    shapes = {}
    for h in holds:
        shapes.setdefault(h["shape"], []).append(h)
    xs, ys = [h["x"] for h in holds], [h["y"] for h in holds]
    odd = {(a + b) % 2 for a, b in sites(holds)}
    print(f"{len(holds)} holds ({sum(h['wood'] for h in holds)} wood), {len({h['id'] for h in holds})} IDs, {len(shapes)} shapes counting mirror images once")
    print(f"x {min(xs):.0f} to {max(xs):.0f} mm, y {min(ys):.0f} to {max(ys):.0f} mm; lattice parity {odd}")
    n = sorted(len(v) for v in shapes.values())
    turns = sorted(len({(h['turn'], h['mirrored']) for h in v}) for v in shapes.values())
    print(f"holds a shape: {n[0]} to {n[-1]}, median {n[len(n) // 2]}; shapes on the board once: {sum(1 for x in n if x == 1)}")
    print(f"ways a shape is turned (mirror images apart): median {turns[len(turns) // 2]}, one way only: {sum(1 for x in turns if x == 1)}")
    print(f"{math.hypot(max(xs) - min(xs), max(ys) - min(ys)) / 1000:.2f} m corner to corner between the outermost holds")
