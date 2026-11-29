"""Textures' JPEG copies at the sizes the viewer asks for (server.py serves them; made there, or on a machine)."""
from __future__ import annotations

from pathlib import Path

SHRINK_SIDES = (2048, 4096, 8192)                # sizes a texture can be asked for, as a JPEG: the viewer shows 2048 first


def shrink_texture(path: Path, sides=SHRINK_SIDES) -> tuple[int, dict[int, Path]]:
    """JPEG copies of a texture at most each of sides pixels wide and high, kept in smaller/ beside it, made from one
    reading of it. Where it's no larger than a side, that's a copy at its own size, named for the smallest of SHRINK_SIDES
    it fits (so made once), or for a JPEG the texture itself.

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
        if not todo:
            return size, copies
        rgb = im.convert("RGB")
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
