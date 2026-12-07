"""Textures' JPEG copies at the sizes the viewer asks for (server.py serves them; made there, or on a machine)."""
from __future__ import annotations

from pathlib import Path

SHRINK_SIDES = (256, 512, 1024, 2048, 4096, 8192)    # sizes a texture can be asked for, as a JPEG: the viewer shows 2048
                                                # first, or textures grouped by place (texrepack.regroup()) at 256 and more as seen


GREY = (128, 128, 128)      # what OpenMVS (and texrepack.py) leave where no face has its texture


def filled(im):
    """A texture with its unused areas given the colours round them: averaged down to fewer and fewer pixels, and taken back
    up where there are none. A simplified face cuts corners off its patch, and showed specks of the grey there. A used pixel of
    exactly that grey (at most 0.002% of them, where measured) becomes its neighbours' colour too."""
    import numpy as np
    from PIL import Image
    a = np.asarray(im)
    unused = (a == np.array(GREY, "u1")).all(-1)
    if not unused.any() or unused.all():
        return im
    x, w = np.where(unused[..., None], 0, a).astype("f4"), (~unused).astype("f4")
    up = []
    while max(w.shape) > 1:
        up.append((x, w))
        pad = ((0, w.shape[0] % 2), (0, w.shape[1] % 2))
        x, w = np.pad(x, (*pad, (0, 0))), np.pad(w, pad)
        x = x[::2, ::2] + x[1::2, ::2] + x[::2, 1::2] + x[1::2, 1::2]
        w = w[::2, ::2] + w[1::2, ::2] + w[::2, 1::2] + w[1::2, 1::2]
        has = w > 0
        x[has] /= w[has][:, None]
        w = has.astype("f4")
    for y, w in reversed(up):
        z = x.repeat(2, 0).repeat(2, 1)[:y.shape[0], :y.shape[1]]
        x = np.where(w[..., None] > 0, y, z)
    return Image.fromarray(np.clip(x, 0, 255).astype("u1"))


def shrink_texture(path: Path, sides=SHRINK_SIDES, fill: bool = True, make: bool = True) -> tuple[int, dict[int, Path]]:
    """JPEG copies of a texture at most each of sides pixels wide and high, kept in smaller/ beside it, made from one
    reading of it. Where it's no larger than a side, that's a copy at its own size, named for the smallest of SHRINK_SIDES
    it fits (so made once), or for a JPEG the texture itself. Without make, where each would be, made or not.

    Returns:
        Its larger side, and the copy for each of sides.
    """
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None    # these are our own files, and the large ones are why we're here

    def name(side: int) -> Path:
        return path.parent / "smaller" / f"{path.stem}-{side}.jpg"
    with Image.open(path) as im:     # only its header, until it's converted
        size = max(im.size)
        fit = next((s for s in SHRINK_SIDES if s >= size), None)
        jpeg = path.suffix.lower() in (".jpg", ".jpeg")
        copies = {s: path if size <= s and jpeg else name(s if size > s or fit is None else fit) for s in sides}
        todo = sorted({c for c in copies.values() if c != path and not c.exists()}, reverse=True)
        if not todo or not make:
            return size, copies
        rgb = im.convert("RGB")
    if fill:
        rgb = filled(rgb)
    todo[0].parent.mkdir(exist_ok=True)
    for out in todo:
        side = int(out.stem.rsplit("-", 1)[1])
        scale = min(1.0, side / size)
        small = rgb if scale == 1 else rgb.resize((max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale))),
                                                  Image.LANCZOS, reducing_gap=3.0)
        partial = out.with_suffix(".partial")
        small.save(partial, "JPEG", quality=90)
        partial.replace(out)
    return size, copies
