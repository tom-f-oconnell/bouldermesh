"""Copies of a capture's photos as a moving phone would have taken them: smear.py <photos> <root> [sets]

Each copy of a photo is smeared along one line (a direction of its own, the same in every set), as a steady drift
while the shutter was open smears it, in linear light. Into <root>/<set>/photos:

  s0, s0b   as they are (twice: two runs of the same photos say how much two meshes differ anyway)
  s2, s4, s8   every photo smeared by 2, 4 and 8 pixels
  mix4      every other photo smeared by 4 pixels
  k2, k4    smeared by 2 and 4 pixels and skewed by three times as much from one side of the picture to the other, the
            same way: a phone's camera reads its picture out a line at a time over some 25 ms, three times as long as
            its shutter is open at 1/120 s, so a phone turning steadily bends the picture as well as smearing it

All are saved the same way (JPEG 93, EXIF kept), so a set differs from s0 only by its smear.
"""
import hashlib
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

SETS = {"s0": 0, "s0b": 0, "s2": 2, "s4": 4, "s8": 8, "mix4": 4, "k2": 2, "k4": 4}
SKEW = 3        # a k set's skew across the picture, in smears: the camera's read-out time over its shutter time


def kernel(px: float, deg: float):
    """A line `px` long at `deg`, as weights: where the middle of a pixel's light lands as the phone drifts."""
    n = 2 * math.ceil(px / 2) + 3
    k = np.zeros((n, n))
    c = n // 2
    for t in np.linspace(-px / 2, px / 2, 400):
        x, y = c + t * math.cos(math.radians(deg)), c + t * math.sin(math.radians(deg))
        x0, y0 = int(math.floor(x)), int(math.floor(y))
        fx, fy = x - x0, y - y0
        k[y0, x0] += (1 - fx) * (1 - fy); k[y0, x0 + 1] += fx * (1 - fy)
        k[y0 + 1, x0] += (1 - fx) * fy; k[y0 + 1, x0 + 1] += fx * fy
    return k / k.sum()


def smear(rgb, px: float, deg: float):
    if px <= 0:
        return rgb
    lin = (rgb.astype(np.float32) / 255) ** 2.2
    out = cv2.filter2D(lin, -1, kernel(px, deg).astype(np.float32), borderType=cv2.BORDER_REFLECT)
    return (np.clip(out, 0, 1) ** (1 / 2.2) * 255 + 0.5).astype(np.uint8)


def skew(rgb, px: float, deg: float):
    """The picture as a sensor read out a line at a time has it while the phone turns steadily: each line shifted
    along `deg` by where it falls in the read-out, `px` in all from the first line to the last. Photos are stored
    upright from a sensor read out on its side, so its lines are the stored picture's columns."""
    h, w = rgb.shape[:2]
    shift = (np.arange(w, dtype=np.float32) / (w - 1) - 0.5) * px
    xs = np.tile(np.arange(w, dtype=np.float32) - shift * math.cos(math.radians(deg)), (h, 1))
    ys = np.arange(h, dtype=np.float32)[:, None] - np.tile(shift * math.sin(math.radians(deg)), (h, 1))
    return cv2.remap(rgb, xs, ys.astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)


if __name__ == "__main__":
    src, root = Path(sys.argv[1]), Path(sys.argv[2])
    files = sorted(p for p in src.iterdir() if p.suffix.lower() in (".jpg", ".jpeg"))
    sets = {k: v for k, v in SETS.items() if k in sys.argv[3:]} if sys.argv[3:] else SETS
    for name, px in sets.items():
        (root / name / "photos").mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(files):
        im = Image.open(f)
        rgb = np.asarray(im.convert("RGB"))
        deg = int(hashlib.sha1(f.name.encode()).hexdigest()[:6], 16) % 180
        for name, px in sets.items():
            here = px if name != "mix4" or i % 2 else 0
            out = smear(rgb, here, deg)
            if name.startswith("k"):
                out = skew(out, SKEW * px, deg)
            Image.fromarray(out).save(root / name / "photos" / f.name, quality=93, **({"exif": im.info["exif"]} if im.info.get("exif") else {}))
    print(f"{len(files)} photos into {', '.join(sets)} under {root}")
