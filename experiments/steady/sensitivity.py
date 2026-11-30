"""How far the apps' measure of a photo's sharpness (Quality.imageStats' sharp) falls for a known smear: sensitivity.py <photos>...

For up to 12 photos of each folder, smeared as smear.py smears them: sharp as a share of the photo's own, by pixels.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from compare import sharp
from smear import smear

LEVELS = (0.5, 1, 1.5, 2, 3, 4, 6, 8)
for d in sys.argv[1:]:
    files = sorted(Path(d).glob("*.jpg"))
    files = files[::max(1, len(files) // 12)][:12]
    out = {px: [] for px in LEVELS}
    for f in files:
        rgb = np.asarray(Image.open(f).convert("RGB"))
        h, w = rgb.shape[:2]
        mid = rgb[(h - 1024) // 2:(h + 1024) // 2, (w - 1024) // 2:(w + 1024) // 2]
        own = sharp(cv2.cvtColor(mid, cv2.COLOR_RGB2GRAY))
        for px in LEVELS:
            # along the picture's rows or its columns, whichever costs more: the measure takes the worse way
            out[px].append(min(sharp(cv2.cvtColor(smear(mid, px, deg), cv2.COLOR_RGB2GRAY)) for deg in (0, 90)) / own)
    print(f"{Path(d).name}: {Image.open(files[0]).size}, {len(files)} photos")
    print("   " + "  ".join(f"{px} px: {np.median(out[px]):.2f} ({min(out[px]):.2f}-{max(out[px]):.2f})" for px in LEVELS))
