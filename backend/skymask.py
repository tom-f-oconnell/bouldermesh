"""Mask the sky in photos for texturing, so that a mesh's edges aren't painted with it.

A mesh's outline often stands a little past the rock's, and where a photo sees that rim against the sky, TextureMesh
copies the sky's white or blue onto it (Dec 5: the edges of the OpenMVS develop comparison's boulders). With the sky
masked, those faces are coloured from photos that see them against something else, or left --empty-color if none does.
Like the text masks (textmask.py), only texturing uses them: the depth maps and mesh are made as before.

The sky is SegFormer-b0's (ADE20K's class 2), as skyline.py finds it, on a 512 x 512 grid laid over each photo, grown
by GROW of its width so that the rim's pixels against the sky are left out too.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
GROW = 0.003        # the sky grown by this share of a photo's width (0.01 also took real rims' faces in the test)
SHARES = "sky.json"     # the share of each photo that is sky, beside the masks' folder


def add_to_masks(images: Path, name_for: Callable[[Path], str], log: Log, models: Path | None = None,
                 segmenter=None) -> dict[str, float]:
    """Mask the sky in every photo in images/: each photo's mask (name_for(photo), beside it; 0 where masked, 255
    elsewhere) gets 0 where there's sky, and is written where it had none. The shares go to sky.json beside images/.

    Returns:
        The share of each photo that is sky, by file name, for the photos it could read.
    """
    import cv2
    import numpy as np
    from PIL import Image

    import skyline
    import textmask
    seg = segmenter or skyline.Segmenter(models or textmask.models_dir())
    photos = sorted(p for p in images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")
                    and not p.name.endswith(".mask.png"))
    shares = {}
    for p in photos:
        try:
            im = Image.open(p).convert("RGB")
        except OSError:
            continue
        w, h = im.size
        sky = cv2.resize((seg.labels(im) == skyline.SKY).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
        k = int(round(GROW * w))
        if sky.any() and k > 0:
            sky = cv2.dilate(sky, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
        if sky.any():
            f = images / name_for(p)
            old = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE) if f.exists() else None
            if old is None or old.shape != (h, w):
                old = np.full((h, w), 255, np.uint8)
            old[sky > 0] = 0
            cv2.imwrite(str(f), old)
        shares[p.name] = round(float(sky.mean()), 4)
    (images.parent / SHARES).write_text(json.dumps(shares))
    log(f"sky: found in {sum(v > 0 for v in shares.values())} of {len(photos)} photos, masked for texturing")
    return shares


def for_texturing(images: Path, mask_args: list[str], log: Log) -> list[str]:
    """Mask the sky in the undistorted photos in images/ (add_to_masks()), after the depth maps were made from them:
    TextureMesh's mask arguments, given if any photo has a mask now. Never fails texturing: if the sky can't be looked
    for, the photos are textured from as they were. SKY_MASKS=0 turns it off."""
    if os.environ.get("SKY_MASKS", "1") == "0":
        return mask_args
    try:
        shares = add_to_masks(images, lambda f: f"{f.stem}.mask.png", log)
    except Exception as e:  # noqa: BLE001 - only costs the sky masks
        log(f"sky: not masked ({type(e).__name__}: {e})")
        return mask_args
    return mask_args or (["--ignore-mask-label", "0"] if any(shares.values()) else [])
