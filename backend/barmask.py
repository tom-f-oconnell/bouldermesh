"""Mask the bars round a video's picture in its frames for texturing, so that they aren't painted onto a mesh.

A phone's upright video posted at 16:9 often fills the sides with a blurred, enlarged copy of itself (or black), and
a wide one posted upright fills above and below. The camera placed for such a frame is the whole frame's, so
TextureMesh takes the bars for a view of the rock like any other pixels: the blur, being a copy of the rock, lands
where the rock beside the picture is, as a smooth smear (Dec 9: the middle of Spiral Boulder, from 22 frames of one
video, https://boulderme.sh/m/b436d233608d). Like the text and sky masks (textmask.py, skymask.py), only texturing uses
these: the cameras, depth maps and mesh are made as before, so which photos are placed doesn't change.

A bar is the columns (or rows) in from an edge in which almost nothing has an edge to it: in each, the 90th percentile
of the gradient is under LOW, where the picture's are many times that. Both bars must be there, about as wide as each
other: a photo with plain sky at one side isn't taken for one.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
LOW = 10            # a line is bar if 90% of its pixels' gradient (Sobel, of 0-255 grey) is under this: blurred bars
                    # 3-6, the picture 20-190 (Spiral Boulder's frames, Dec 9)
RUN = 0.01          # a bar ends where this share of the frame's lines in a row are all over LOW
LEAST = 0.04        # bars at least this share of the frame across
EVEN = 0.03         # the two bars' widths within this share of the frame of each other
PICTURE = 0.25      # what's between them at least this share of the frame
CONTRAST = 3        # the picture's median line at least this many times LOW
GROW = 0.01         # the bars grown into the picture by this share of the frame: undistortion bends their edges a little
SHARES = "bars.json"    # the share of each photo that is bars, beside the masks' folder
VERSION = 1         # how bars are found, in the texture record of a mesh textured with them masked (pipeline.texture_record())


def _bars(profile) -> tuple[int, int] | None:
    """The widths of the bars at either end of a line profile (each line's 90th percentile of gradient), or None."""
    import numpy as np
    n = len(profile)
    high = profile >= LOW
    k = max(2, int(round(RUN * n)))
    run = np.convolve(high.astype(np.int32), np.ones(k, np.int32), "valid") == k     # run[i]: lines i..i+k-1 all high
    if not run.any():
        return None
    a = int(np.argmax(run))
    b = n - (int(np.nonzero(run)[0][-1]) + k)
    if min(a, b) < LEAST * n or abs(a - b) > EVEN * n or n - a - b < PICTURE * n:
        return None
    if np.median(profile[a:n - b]) < CONTRAST * LOW:
        return None
    return a, b


def bars(gray) -> tuple[int, int, int, int] | None:
    """The bars round a frame's picture (a 2-D 0-255 grey array): (top, bottom, left, right) in pixels, or None."""
    import cv2
    import numpy as np
    g = gray.astype(np.float32)
    m = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    m[0], m[-1], m[:, 0], m[:, -1] = 0, 0, 0, 0     # Sobel at the frame's own edge sees the border it pads with
    left, right = _bars(np.percentile(m, 90, axis=0)) or (0, 0)
    top, bottom = _bars(np.percentile(m[:, left:m.shape[1] - right], 90, axis=1)) or (0, 0)    # boxed in on all four sides
    return (top, bottom, left, right) if left or top else None


def bar_mask(gray):
    """A frame's mask without its bars (bars()): 0 on the bars, grown by GROW, 255 elsewhere; None if it has none."""
    import numpy as np
    found = bars(gray)
    if not found:
        return None
    h, w = gray.shape
    top, bottom, left, right = found
    gh, gw = int(round(GROW * h)), int(round(GROW * w))
    keep = np.zeros((h, w), np.uint8)
    keep[top + gh * bool(top):h - bottom - gh * bool(bottom), left + gw * bool(left):w - right - gw * bool(right)] = 255
    return keep


def add_to_masks(images: Path, name_for: Callable[[Path], str], log: Log) -> dict[str, float]:
    """Mask the bars in every photo in images/: each photo's mask (name_for(photo), beside it; 0 where masked, 255
    elsewhere) gets 0 on its bars, and is written where it had none. The shares go to bars.json beside images/.

    Returns:
        The share of each photo that is bars, by file name, for the photos it could read.
    """
    import cv2
    import numpy as np
    photos = sorted(p for p in images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")
                    and not p.name.endswith(".mask.png"))
    shares = {}
    for p in photos:
        gray = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            continue
        keep = bar_mask(gray)
        if keep is not None:
            f = images / name_for(p)
            old = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE) if f.exists() else None
            if old is None or old.shape != gray.shape:
                old = np.full(gray.shape, 255, np.uint8)
            old[keep == 0] = 0
            cv2.imwrite(str(f), old)
        shares[p.name] = 0.0 if keep is None else round(float((keep == 0).mean()), 4)
    (images.parent / SHARES).write_text(json.dumps(shares))
    log(f"bars: found in {sum(v > 0 for v in shares.values())} of {len(photos)} photos, masked for texturing")
    return shares


def for_texturing(images: Path, mask_args: list[str], log: Log) -> list[str]:
    """Mask the bars in the undistorted photos in images/ (add_to_masks()), after the depth maps were made from them:
    TextureMesh's mask arguments, given if any photo has a mask now. Never fails texturing: if bars can't be looked
    for, the photos are textured from as they were. BAR_MASKS=0 turns it off."""
    if os.environ.get("BAR_MASKS", "1") == "0":
        return mask_args
    try:
        shares = add_to_masks(images, lambda f: f"{f.stem}.mask.png", log)
    except Exception as e:  # noqa: BLE001 - only costs the bar masks
        log(f"bars: not masked ({type(e).__name__}: {e})")
        return mask_args
    return mask_args or (["--ignore-mask-label", "0"] if any(shares.values()) else [])
