#!/usr/bin/env python3
"""Whether photos share one camera (lenses.py): one size and lens do, several sizes or lenses don't. Offline.

    python3 tests/test_lenses.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import lenses  # noqa: E402
from PIL import Image  # noqa: E402


def photo(path: pathlib.Path, size, model="iPhone 16", lens="iPhone 16 back camera 6.765mm f/1.78", focal=6.765) -> pathlib.Path:
    exif = Image.Exif()
    if model:
        exif[lenses.MODEL] = model
    sub = exif.get_ifd(lenses.EXIF_IFD)
    if lens:
        sub[lenses.LENS_MODEL] = lens
    if focal:
        sub[lenses.FOCAL_LENGTH] = focal
    Image.new("RGB", size, (90, 90, 90)).save(path, exif=exif)
    return path


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    same = [photo(d / f"a{i}.jpg", (120, 90)) for i in range(3)]
    assert lenses.key(same[0]) == (120, 90, "iPhone 16", "iPhone 16 back camera 6.765mm f/1.78", 6.76), lenses.key(same[0])
    assert lenses.one_camera(same) == (True, "one size and lens")
    turned = photo(d / "b.jpg", (90, 120))      # the same camera held the other way, stored upright: another size
    one, why = lenses.one_camera(same + [turned])
    assert not one and why.startswith("2 sizes"), why
    wide = photo(d / "c.jpg", (120, 90), lens="iPhone 16 back camera 2.22mm f/2.2", focal=2.22)
    one, why = lenses.one_camera(same + [wide])
    assert not one and why.startswith("2 lenses"), why
    frames = [photo(d / f"f{i}.jpg", (64, 36), None, None, None) for i in range(2)]   # a video's frames: nothing said
    assert lenses.one_camera(frames)[0] and not lenses.one_camera(same + frames)[0]
    (d / "bad.jpg").write_bytes(b"not a photo")
    assert lenses.key(d / "bad.jpg") is None and lenses.one_camera(same + [d / "bad.jpg"])[0], "unreadable: not counted"
print("ALL LENSES TESTS PASSED")
