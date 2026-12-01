"""Photos as the site sends them: the same picture, losslessly, without what's stored beside it: where and when it was
taken (EXIF, XMP, IPTC, comments), the phone's readings the apps keep in it, and whatever follows the picture in its file
(a phone's depth or second picture, with metadata of its own). Only which way up it is and its colour profile stay.

The files kept here aren't changed: meshing, areas and captures read what's in them.
"""
from __future__ import annotations

import io
import struct
import zlib


def strip(data: bytes) -> bytes:
    """A photo's file without its metadata.

    Raises:
        ValueError: it isn't a JPEG, PNG or WebP, or couldn't be read: not to be sent as it is.
    """
    try:
        if data[:2] == b"\xff\xd8":
            return _jpeg(data)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return _png(data)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(data)
    except (IndexError, struct.error) as e:
        raise ValueError(f"not read: {e}") from None
    raise ValueError("not a photo of a kind that's sent")


def _orientation(data: bytes) -> int:
    """Which way up a photo says it is (EXIF's 1 to 8; 1 if it doesn't say)."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            way = im.getexif().get(0x0112, 1)
    except Exception:  # noqa: BLE001 - nothing that says
        return 1
    return way if way in range(1, 9) else 1


def _exif(way: int) -> bytes:
    """A TIFF block that says only which way up."""
    return b"MM\x00\x2a\x00\x00\x00\x08" + struct.pack(">HHHIHHI", 1, 0x0112, 3, 1, way, 0, 0)


def _jpeg(d: bytes) -> bytes:
    out, i, way = [b"\xff\xd8"], 2, _orientation(d)
    if way != 1:
        body = b"Exif\x00\x00" + _exif(way)
        out.append(b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body)
    while True:
        if d[i] != 0xFF:
            raise ValueError("not a JPEG's marker")
        while d[i + 1] == 0xFF:     # fill bytes
            i += 1
        kind = d[i + 1]
        if kind == 0xD9:
            return b"".join(out) + b"\xff\xd9"      # what follows the picture isn't it
        n = struct.unpack(">H", d[i + 2:i + 4])[0]
        if n < 2 or i + 2 + n > len(d):
            raise ValueError("a JPEG cut short")
        body = d[i + 4:i + 2 + n]
        keep = (not (0xE0 <= kind <= 0xEF or kind == 0xFE) or (kind == 0xE0 and body[:5] == b"JFIF\x00")
                or (kind == 0xE2 and body[:12] == b"ICC_PROFILE\x00") or (kind == 0xEE and body[:5] == b"Adobe"))
        if keep:        # (a JFIF segment without the small picture it may have)
            out.append(b"\xff\xe0\x00\x10" + body[:12] + b"\x00\x00" if kind == 0xE0 else d[i:i + 2 + n])
        i += 2 + n
        if kind == 0xDA:        # the picture's data, up to a marker that isn't part of it
            j = i
            while True:
                j = d.find(b"\xff", j)
                if j < 0 or j + 1 >= len(d):
                    raise ValueError("a JPEG cut short")
                if d[j + 1] == 0 or 0xD0 <= d[j + 1] <= 0xD7:
                    j += 2
                elif d[j + 1] == 0xFF:
                    j += 1
                else:
                    break
            out.append(d[i:j])
            i = j


def _png(d: bytes) -> bytes:
    out, i, way = [d[:8]], 8, _orientation(d)
    while True:
        n, kind = struct.unpack(">I", d[i:i + 4])[0], d[i + 4:i + 8]
        if i + 12 + n > len(d):
            raise ValueError("a PNG cut short")
        if kind in (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"cICP"):
            out.append(d[i:i + 12 + n])
        if kind == b"IHDR" and way != 1:
            body = b"eXIf" + _exif(way)
            out.append(struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body)))
        i += 12 + n
        if kind == b"IEND":
            return b"".join(out)


def _webp(d: bytes) -> bytes:
    out, i, way = [], 12, _orientation(d)
    end = min(len(d), 8 + struct.unpack("<I", d[4:8])[0])
    extended = False
    while i + 8 <= end:
        kind, n = d[i:i + 4], struct.unpack("<I", d[i + 4:i + 8])[0]
        if i + 8 + n > end:
            raise ValueError("a WebP cut short")
        body = d[i + 8:i + 8 + n]
        if kind == b"VP8X":
            extended = True
            body = bytes([(body[0] & ~0x0C) | (0x08 if way != 1 else 0)]) + body[1:]
        if kind in (b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ANIM", b"ANMF", b"ICCP"):
            out.append(kind + struct.pack("<I", n) + body + b"\x00" * (n % 2))
        i += 8 + n + n % 2
    if not out:
        raise ValueError("a WebP with no picture")
    if way != 1 and extended:
        tiff = _exif(way)
        out.append(b"EXIF" + struct.pack("<I", len(tiff)) + tiff + b"\x00" * (len(tiff) % 2))
    body = b"WEBP" + b"".join(out)
    return b"RIFF" + struct.pack("<I", len(body)) + body
