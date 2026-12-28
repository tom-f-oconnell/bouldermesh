"""A made-up scouting flight, as the drone app records one (Scouting.kt), for the emulator to make the shape of: the wall
and the way flown are ScoutTest.kt's, a flat wall with a block standing out.

  python3 flyer_scouting.py <folder>
"""
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

W, H, HFOV, OUT, LAG = 1280, 720, 72.0, 1.2, 0.2
STOPS = [(-3, 2), (-3, 6), (0, 6), (0, 2), (3, 2), (3, 6)]


def at(s: float) -> tuple:
    """x east, y south, z up, the turn and the tilt, s seconds in."""
    left = max(0.0, s)
    for (ax, az), (bx, bz) in zip(STOPS, STOPS[1:]):
        n = math.hypot(ax - bx, az - bz)
        if left <= n:
            return ax + (bx - ax) * left / n, 7 + 0.3 * math.sin(s), az + (bz - az) * left / n, 0.05 * math.sin(s / 2), 0.04 * math.sin(s / 3)
        left -= n
    return *(float(STOPS[-1][0]), 7.0, float(STOPS[-1][1])), 0.0, 0.0


def look(u, v, c):
    """The rock's grey at places on it, in metres."""
    out = 0.0
    for k, (size, much) in enumerate(((2, 0.3), (7, 0.35), (19, 0.35))):
        x, y = np.clip(u, -90, 90) * size, np.clip(v, -90, 90) * size
        i, j = np.floor(x).astype(int), np.floor(y).astype(int)
        a, b = x - i, y - j
        g = np.random.default_rng(c + k).random((512, 512))
        out = out + much * ((g[i % 512, j % 512] * (1 - a) + g[(i + 1) % 512, j % 512] * a) * (1 - b) + (g[i % 512, (j + 1) % 512] * (1 - a) + g[(i + 1) % 512, (j + 1) % 512] * a) * b)
    return 40 + 170 * out


def picture(x, y, z, turn, tilt) -> Image.Image:
    f = W / 2 / math.tan(math.radians(HFOV) / 2)
    a, b = np.meshgrid((np.arange(W) - (W - 1) / 2) / f, (np.arange(H) - (H - 1) / 2) / f)
    ct, st, ce, se = math.cos(turn), math.sin(turn), math.cos(tilt), math.sin(tilt)
    dx, dy, dz = ct * a + st * se * b + st * ce, st * a - ct * se * b - ct * ce, -ce * b + se
    best, grey = np.full((H, W), np.inf), np.full((H, W), 200.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        for axis, level, c in ((1, 0.0, 20), (1, OUT, 10), (0, -1.5, 30), (0, 1.5, 30), (2, 2.5, 40), (2, 5.0, 40)):
            t = (level - (x, y, z)[axis]) / (dx, dy, dz)[axis]
            px, py, pz = x + dx * t, y + dy * t, z + dz * t
            on = {0: (py > 0) & (py < OUT) & (pz > 2.5) & (pz < 5), 1: (level == 0) | (np.abs(px) < 1.5) & (pz > 2.5) & (pz < 5), 2: (py > 0) & (py < OUT) & (np.abs(px) < 1.5)}[axis]
            hit = on & (t > 0) & (t < best)
            u, v = ((py, pz), (px, pz), (px, py))[axis]
            best[hit], grey[hit] = t[hit], look(u[hit], v[hit], c)
    return Image.fromarray(np.stack([grey, grey * 0.95, grey * 0.85], -1).clip(0, 255).astype(np.uint8))


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "name").write_text("Made-up wall")
    begun, words = 1_800_000_000_000, []
    for i in range(181):
        a, b, c = at(i / 10 - 0.05), at(i / 10 + 0.05), at(i / 10)
        n = [round(v, 1) for v in ((a[1] - b[1]) * 10, (b[0] - a[0]) * 10, (b[2] - a[2]) * 10, c[2] + 0.2, math.degrees(c[3]) + 2, math.degrees(c[4]))]
        words.append(",".join(map(str, [begun + i * 100, *n, 34 - c[1] / 111_320, -118 + c[0] / 111_320 / math.cos(math.radians(34))])))
    (folder / "telemetry").write_text("\n".join(words) + "\n")
    for i in range(43):
        ms = 400 + i * 400
        picture(*at(ms / 1000 - LAG)).save(folder / f"{begun + ms}.jpg", quality=88)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
