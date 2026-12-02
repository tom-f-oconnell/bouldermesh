"""Made-up Tension Board 2 layouts and pictures of them, for the board tests (test_boards.py, test_board_captures.py):
no maker's data, only its form."""
from __future__ import annotations

import math
import pathlib
import sys

import cv2
import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import boardlineup as lineup  # noqa: E402
import boards  # noqa: E402

DIRS = boards.DIRS


def table(seed: int) -> list[dict]:
    """A made-up layout as a hold table: every place of the lattice within the biggest board, most of them with a hold,
    half of those wooden, each in the crop its place falls in."""
    rng = np.random.default_rng(seed)
    rows = []
    for a in range(-22, 23):            # twice the column
        for b in range(2, 37):          # twice the row
            if (a + b) % 2 or rng.random() < 0.14:
                continue
            col, row = a / 2, b / 2
            crop = ("12x16 Expansion" if abs(col) > 8 else "12x12 Expansion" if abs(col) > 5.5 and row > 15 else "10x12 Expansion" if abs(col) > 5.5
                    else "12x8 Expansion" if row > 15 else "10x8")
            n = int(rng.integers(1, 40))
            hid = f"{n}{'LR'[int(col > 0)]}" if n < 20 else f"{n}S"
            rows.append({"Hold Identification": hid, "Hold Coordinate Location (Column)": col, "Hold Coordinate Location (Row)": row,
                         "Hold Directionality": DIRS[int(rng.integers(0, 16))], "Crop Size": crop, "Material": "Wood" if rng.random() < 0.5 else "Plastic"})
    return rows


def camera(wide: int, high: int, f: float, at, lean_deg: float):
    """A camera at `at` (board mm) looking at the board's middle, the board leaning over it by lean_deg: K, R, t, and the
    homography from the board's plane to the picture."""
    C = np.array(at, float)
    target = np.array([0.0, 1800.0, 0.0])
    lean = math.radians(lean_deg)
    world_up = np.array([0.0, math.cos(lean), -math.sin(lean)])     # the room's up, in the board's frame
    z = (target - C) / np.linalg.norm(target - C)
    x = np.cross(z, world_up)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.array([x, y, z])
    t = -R @ C
    K = np.array([[f, 0, wide / 2], [0, f, high / 2], [0, 0, 1.0]])
    return K, R, t, K @ np.c_[R[:, 0], R[:, 1], t]


def draw(holds: list[dict], H, wide: int, high: int, seed: int = 0, plywood: bool = False):
    """The board as a picture: a black panel, pale wooden holds, plastic ones barely lighter than the panel with a
    bright light cap each (as the real ones have), on a mid-grey room with noise. With plywood, the panel is bare wood
    instead, nearly the wooden holds' colour."""
    rng = np.random.default_rng(seed)
    im = np.full((high, wide, 3), 110, np.uint8)
    xs, ys = [h["x"] for h in holds], [h["y"] for h in holds]
    panel = lineup.apply(H, [(min(xs) - 250, min(ys) - 200), (max(xs) + 250, min(ys) - 200), (max(xs) + 250, max(ys) + 200), (min(xs) - 250, max(ys) + 200)])
    cv2.fillConvexPoly(im, panel.astype(np.int32), (140, 180, 205) if plywood else (22, 22, 22), cv2.LINE_AA)
    for h in holds:
        c = lineup.apply(H, [(h["x"], h["y"])])[0]
        r = np.linalg.norm(lineup.apply(H, [(h["x"] + 45, h["y"])])[0] - c)
        centre = (int(round(c[0])), int(round(c[1])))
        if h["wood"]:
            cv2.ellipse(im, centre, (max(2, int(r * 1.2)), max(2, int(r * 0.8))), float(h["turn"]), 0, 360, (150, 190, 215), -1, cv2.LINE_AA)
        else:
            cv2.circle(im, centre, max(2, int(r)), (48, 48, 48), -1, cv2.LINE_AA)
            cv2.circle(im, centre, max(1, int(r * 0.15)), (255, 255, 255), -1, cv2.LINE_AA)
    return np.clip(im.astype(np.int16) + rng.integers(-6, 7, im.shape), 0, 255).astype(np.uint8)

