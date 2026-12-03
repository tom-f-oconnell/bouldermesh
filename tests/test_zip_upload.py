#!/usr/bin/env python3
"""A .zip uploaded to a project: its photos and videos taken out among the project's, the rest left out, and one too big
or not a zip refused. Offline.

    python3 tests/test_zip_upload.py
"""
from __future__ import annotations

import io
import os
import pathlib
import shutil
import sys
import tempfile
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-zip-"))
os.environ["DATA_DIR"] = str(tmp / "data")

import server  # noqa: E402


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


try:
    photos, videos = tmp / "p" / "photos", tmp / "p" / "videos"
    photos.mkdir(parents=True)
    (photos / "IMG_1.jpg").write_bytes(b"there already")
    data = zipped({"Album/IMG_1.jpg": b"a", "Album/sub/IMG_2.JPEG": b"b", "IMG_3.png": b"c", "clip.MOV": b"v",
                   "__MACOSX/Album/._IMG_1.jpg": b"x", "Album/._IMG_2.JPEG": b"x", "notes.txt": b"t", "IMG_4.HEIC": b"h"})
    saved, vids, left = server.unzip_upload(data, photos, videos, None)
    assert saved == ["IMG_1_2.jpg", "IMG_2.JPEG", "IMG_3.png"] and vids == ["clip.MOV"], (saved, vids)
    assert sorted(left) == ["IMG_4.HEIC", "notes.txt"], left
    assert (photos / "IMG_1.jpg").read_bytes() == b"there already" and (photos / "IMG_1_2.jpg").read_bytes() == b"a"
    assert (videos / "clip.MOV").read_bytes() == b"v"

    # sent in parts: a path, which is gone once it's read, whatever came of it
    part = tmp / "part.zip"
    part.write_bytes(zipped({"IMG_5.jpg": b"5" * 1000}))
    try:
        server.unzip_upload(part, photos, videos, 999)
        raise AssertionError("unpacks to more than the room left")
    except ValueError as e:
        assert "more than" in str(e), e
    assert not part.exists()
    part.write_bytes(b"not a zip")
    try:
        server.unzip_upload(part, photos, videos, None)
        raise AssertionError("not a zip")
    except ValueError as e:
        assert "not a .zip" in str(e), e
    assert not part.exists() and not (photos / "IMG_5.jpg").exists()
    print("ZIP UPLOAD TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
