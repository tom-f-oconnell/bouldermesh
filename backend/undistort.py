"""The undistorted photos made again, sharper, for texturing (sharpen()), and where COLMAP's undistorter takes each of
their pixels from (maps()).

COLMAP's image_undistorter makes an undistorted photo by bilinear interpolation: a pixel that falls between the photo's
own is the average of its neighbours, so the finer detail is lost wherever it falls far from one, most at half a pixel.
How far goes with the lens's distortion and the new photo's centre, so the loss comes in bands and rings. TextureMesh
copies photo pixels into the atlas as they are, and the texture has the same loss. Measured on Dec 1 on a capture's
1080 x 1920 photos (mesh 943e99d0d929): on a hold, 0.89 of the photo's finest detail was kept on average, under 0.76
on a tenth of the surface and 0.6 in the bands, one of which was the photos' middle rows (the new photo's centre fell
half a pixel between rows there). Made again through the same mapping with Lanczos resampling, 0.96 to 0.98 is kept,
and the texture had a fifth more fine detail with the same photos chosen for 93% of faces (design.md, "How sharp a
texture is").

Only for texturing, once the depth maps are made: the dense steps work at half size or less, where it makes no
difference, and so a mesh textured again (textureagain.py) is textured as a new one is.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
Progress = Callable[[float, str], None]
RECORD = "sharp.json"   # beside the photos' folder: {"sharp": how many were made again, "of": how many were asked for}
# A photo is only made again where the mapping here is COLMAP's: where its undistorted photo is, on average, within
# this many grey levels of the same made here its way (bilinear). 0.22 to 0.39 on the 141 photos tried (a capture's,
# and a web video's frames, each with a lens of its own: JPEG's rounding); a mapping half a pixel out gave 1.05 to
# 5.3 on the same ones
CLOSE = 1.0
BYTES_A_PIXEL = 20      # a thread's memory, by the undistorted photo's pixels: both photos as read, the maps, the new one
CHECK_SIDE = 400        # the check looks at about this many pixels along the photo's shorter side


def maps(old: dict, new: dict):
    """Where each pixel of an undistorted photo comes from in the photo as taken, as COLMAP's undistorter has it: x and
    y for cv2.remap, of the undistorted photo's size.

    Args:
        old: the photo's lens as placed (orientation.read_cameras()'s "lens").
        new: its lens in the undistorted model, which has no distortion.

    Raises:
        ValueError: for a lens model that isn't known here (splat.intrinsics()), or a new lens that has distortion.
    """
    import cv2
    import numpy as np
    import splat
    K, dist, _ = splat.intrinsics(old, 1.0)
    Kn, flat, _ = splat.intrinsics(new, 1.0)
    if np.any(flat):
        raise ValueError("the undistorted lens still has distortion")
    # COLMAP has a pixel's middle at .5 and OpenCV at 0: both lenses' centres move half a pixel
    K[:2, 2] -= 0.5
    Kn[:2, 2] -= 0.5
    return cv2.initUndistortRectifyMap(K, dist, None, Kn, (new["width"], new["height"]), cv2.CV_32FC1)


def sharpen(photos: Path, cameras: list[dict], undistorted: list[dict], out: Path, log: Log,
            progress: Progress | None = None, only: set[str] | None = None) -> dict:
    """Make the undistorted photos in out/ again from the photos as taken, each through the mapping COLMAP's undistorter
    used but with Lanczos resampling, in place of COLMAP's: the same size, name and lens, so everything made for them
    (the scene, the masks beside them) stays right.

    A photo is left as COLMAP made it where the mapping here can't be shown to be COLMAP's: its own undistorted photo
    isn't what bilinear resampling through it gives (CLOSE), its lens model isn't known, or a file doesn't fit its
    lens. One already made again (a step run twice) is recognised and left. Says what it did in out/../RECORD.

    Args:
        photos: the photos as taken.
        cameras: the model's photos as placed, each with its lens (orientation.read_cameras() of the model).
        undistorted: the same of the undistorted model (dense/sparse).
        out: the undistorted photos' folder (dense/images).
        only: the photos' names to do, or None for all of them.

    Returns:
        {"sharp": how many are sharper now, "of": how many were asked for, "left": {why: how many}}.
    """
    import cv2
    import numpy as np
    import cores
    before = {c["name"]: c.get("lens") for c in cameras}
    todo = [c for c in undistorted if only is None or c["name"] in only]

    def one(c: dict) -> str | None:
        """Make one photo again: None if it is sharper now, else why it was left."""
        name, new, old = c["name"], c.get("lens"), before.get(c["name"])
        # as COLMAP read it: in the stored pixels, not turned by its EXIF Orientation as OpenCV would by default
        src, und = (cv2.imread(str(f), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION) if f.is_file() else None
                    for f in (photos / name, out / name))
        try:
            if src is None or und is None or not new or not old:
                raise ValueError("a photo or its lens is missing")
            if (src.shape[1], src.shape[0]) != (old["width"], old["height"]) or \
                    (und.shape[1], und.shape[0]) != (new["width"], new["height"]):
                raise ValueError("a photo doesn't fit its lens")
            mx, my = maps(old, new)
        except ValueError as e:
            return str(e)
        # the check, on every s-th pixel: what's there now is COLMAP's own (bilinear) or this function's (Lanczos)
        s = max(1, min(und.shape[:2]) // CHECK_SIDE)
        sx, sy = np.ascontiguousarray(mx[::s, ::s]), np.ascontiguousarray(my[::s, ::s])
        there = und[::s, ::s].astype(np.int16)
        off = [float(np.abs(cv2.remap(src, sx, sy, how, borderMode=cv2.BORDER_REPLICATE).astype(np.int16) - there).mean())
               for how in (cv2.INTER_LINEAR, cv2.INTER_LANCZOS4)]
        if min(off) > CLOSE:
            return "COLMAP's undistorted photo isn't the mapping's"
        if off[1] >= off[0]:        # COLMAP's, or as good as: made again
            new_photo = cv2.remap(src, mx, my, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
            f = out.parent / f"sharp-being-written-{name.replace('/', '_')}"
            jpeg = f.suffix.lower() in (".jpg", ".jpeg")
            if not cv2.imwrite(str(f), new_photo, [cv2.IMWRITE_JPEG_QUALITY, 100] if jpeg else []):   # as COLMAP writes its own
                raise OSError(f"{name} couldn't be written")
            os.replace(f, out / name)
        return None

    pixels = max((c["lens"]["width"] * c["lens"]["height"] for c in todo if c.get("lens")), default=0)
    threads = cores.photo_threads(pixels * BYTES_A_PIXEL / 1e9)
    sharp, left = 0, {}
    for i, why in enumerate(cores.each(one, todo, threads)):
        if progress:
            progress(i / max(1, len(todo)), f"{i} of {len(todo)} photos")
        if why is None:
            sharp += 1
        else:
            left[why] = left.get(why, 0) + 1
    got = {"sharp": sharp, "of": len(todo), "left": left}
    (out.parent / RECORD).write_text(json.dumps(got))
    log(f"texture: {sharp} of {len(todo)} undistorted photos made again with sharper resampling" +
        (f"; left as COLMAP made them: {', '.join(f'{n} ({why})' for why, n in left.items())}" if left else ""))
    return got
