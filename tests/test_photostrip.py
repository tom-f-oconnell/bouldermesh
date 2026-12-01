#!/usr/bin/env python3
"""photostrip.py: photos without their metadata, and the picture the same to the bit."""
import io
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import numpy as np  # noqa: E402
from PIL import Image, PngImagePlugin  # noqa: E402

import photostrip  # noqa: E402

im = Image.fromarray(np.random.default_rng(1).integers(0, 255, (48, 64, 3), np.uint8))


def made(fmt: str, way: int, **kw) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = way
    exif[0x010F] = "SECRETmaker"
    exif.get_ifd(0x8825).update({1: "N", 2: (34.0, 9.0, 36.0), 3: "W", 4: (118.0, 8.0, 7.0)})
    exif.get_ifd(0x8769)[0x9286] = b"ASCII\0\0\0SECRETgps"
    b = io.BytesIO()
    im.save(b, fmt, exif=exif.tobytes(), icc_profile=b"ICCSTAYS" * 20, **kw)
    return b.getvalue()


info = PngImagePlugin.PngInfo()
info.add_text("Where", "SECRETtext")
for fmt, kw in (("JPEG", {"comment": b"SECRETcomment", "quality": 90}), ("JPEG", {"progressive": True, "quality": 90}), ("PNG", {"pnginfo": info}),
                ("WEBP", {"lossless": True, "xmp": b"SECRETxmp"}), ("WEBP", {"quality": 80})):
    for way in (1, 6):
        src = made(fmt, way, **kw)
        got = photostrip.strip(src + (b"\xff\xd8SECRETsecond" if fmt != "WEBP" else b"SECRETafter"))
        assert b"SECRET" in src and b"SECRET" not in got, (fmt, way)
        a, b = Image.open(io.BytesIO(src)), Image.open(io.BytesIO(got))
        assert (np.asarray(a) == np.asarray(b)).all() and b.getexif().get(0x0112, 1) == way and not b.getexif().get_ifd(0x8825), (fmt, way)
        assert b.info.get("icc_profile") == a.info.get("icc_profile") == b"ICCSTAYS" * 20, fmt
        assert photostrip.strip(got) == got
        for cut in (3, 20, len(src) // 2):
            try:
                photostrip.strip(src[:cut])
                raise AssertionError((fmt, cut))
            except ValueError:
                pass
for bad in (b"", b"GIF89a....", b"\xff\xd8", b"\xff\xd8\xff"):
    try:
        photostrip.strip(bad)
        raise AssertionError(bad)
    except ValueError:
        pass
print("ok: photos are sent without their metadata")
