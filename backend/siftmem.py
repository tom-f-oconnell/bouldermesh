"""The GPU memory COLMAP's GPU SIFT needs for a set of photos, from their sizes alone.

SiftGPU's memory goes with the area of the image it's given (each photo made smaller to max_image_size on its longest
side, then doubled for its first octave). Measured on hal's 3090 (Dec 2026) with Johnny can't lead's iPhone photos:
8,240 MiB at 3,200 px (COLMAP's own default, which own photos are extracted at), 4,834 MiB at 2,400 px (web photos'),
whatever the mix of sizes and lenses. Where it needs more than a GPU has, COLMAP 4.2.1 runs out of memory partway, its
CUDA context breaks, and it leaves the rest of the photos out without failing: disco's GTX 1080, 8,037 MiB free, gave
features of 7 of the 78.
"""
from __future__ import annotations

from pathlib import Path

BASE_MB, MB_A_PIXEL = 455, 7.6e-4     # fitted to the two measurements: MiB = BASE_MB + MB_A_PIXEL * side²
MARGIN_MB = 400                       # room for other photos' shapes (portrait and landscape) and COLMAP's own
OWN_MAX = 3200                        # own photos' max_image_size (COLMAP's default)
WEB_MAX = 2400                        # web photos' (pipeline.py's internet settings)


def longest_side(photos: list[Path], most: int) -> int:
    """The longest side, made at most `most`, of these photos (0 if none can be read)."""
    from PIL import Image
    side = 0
    for f in photos:
        try:
            with Image.open(f) as im:
                side = max(side, min(max(im.size), most))
        except Exception:
            continue
        if side >= most:
            break
    return side


def need_mb(photos: list[Path], internet: bool) -> int:
    """The GPU memory free GPU SIFT needs for these photos, as they're extracted (web or own photos' size); 0 if
    none can be read."""
    side = longest_side(photos, WEB_MAX if internet else OWN_MAX)
    return int(BASE_MB + MB_A_PIXEL * side * side + MARGIN_MB) if side else 0
