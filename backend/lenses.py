"""Whether a set of photos can be given one camera, its lens and focal length found once for all of them.

COLMAP's feature extractor with one camera (--ImageReader.single_camera 1) leaves out every photo of another size than
the first it reads. A phone's own photos come in several: Johnny can't lead (Dec 2026), uploaded from an iPhone's
browser, had 24 MP, 12 MP and cropped photos, and the 35 of 78 that weren't 24 MP were never placed. Photos of one size
can also be from different lenses (an iPhone's 0.5x and 1x both take 12 MP), whose focal lengths differ. So photos
share one camera only where every one has the same size, maker's model, lens and focal length, as far as their files say.
"""
from __future__ import annotations

from pathlib import Path

EXIF_IFD, MODEL, LENS_MODEL, FOCAL_LENGTH = 0x8769, 0x0110, 0xA434, 0x920A


def key(path: Path) -> tuple | None:
    """What a photo's camera is told by: (width, height as stored, model, lens, focal length), the last three None
    where its file doesn't say; None if it can't be read."""
    from PIL import Image
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(EXIF_IFD)
            focal = sub.get(FOCAL_LENGTH)
            return (*im.size, exif.get(MODEL), sub.get(LENS_MODEL), round(float(focal), 2) if focal is not None else None)
    except Exception:
        return None


def one_camera(paths: list[Path]) -> tuple[bool, str]:
    """Whether these photos can share one camera, and why: (True, ...) if they all have the same key()."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        return True, "their sizes can't be read here"
    keys = {key(p) for p in paths}
    keys.discard(None)
    if len(keys) <= 1:
        return True, "one size and lens"
    sizes = {k[:2] for k in keys}
    return False, (f"{len(sizes)} sizes" if len(sizes) > 1 else f"{len(keys)} lenses or focal lengths") + ": a camera each"
