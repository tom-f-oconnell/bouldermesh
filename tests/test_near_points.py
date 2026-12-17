#!/usr/bin/env python3
"""Points sitting almost on a camera that sees them dropped from a COLMAP model before OpenMVS densifies it
(pipeline.drop_near_points()): such a point made DensifyPointCloud scale a neighbouring photo up hundreds of times, and
ask OpenCV for tens of gigabytes (4e9af1321725, Dec 3, 2026). And points no photo sees (pipeline.drop_unseen_points()),
at which InterfaceCOLMAP refuses the whole model (4c88ec6f3e00, Dec 14). Offline: a made-up model of three cameras.

    ./venv/bin/python tests/test_near_points.py
"""
from __future__ import annotations

import pathlib
import struct
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import pipeline  # noqa: E402


def write_model(d: pathlib.Path, points: list[tuple[int, tuple, list[int]]]) -> None:
    """Three cameras looking down +z (no rotation), at x = 0, 1, 2; each point (id, xyz, the cameras seeing it) observed
    by each of those once."""
    obs: dict[int, list[int]] = {1: [], 2: [], 3: []}
    with open(d / "points3D.bin", "wb") as f:
        f.write(struct.pack("<Q", len(points)))
        for pid, xyz, views in points:
            track = b""
            for v in views:
                track += struct.pack("<II", v, len(obs[v]))
                obs[v].append(pid)
            f.write(struct.pack("<Q3d3Bd", pid, *xyz, 1, 2, 3, 0.5) + struct.pack("<Q", len(views)) + track)
    with open(d / "images.bin", "wb") as f:
        f.write(struct.pack("<Q", 3))
        for i in (1, 2, 3):
            f.write(struct.pack("<I7dI", i, 1, 0, 0, 0, -(i - 1.0), 0, 0, 1) + f"im{i}.jpg".encode() + b"\0")
            f.write(struct.pack("<Q", len(obs[i])) + b"".join(struct.pack("<ddq", 10.0, 20.0, p) for p in obs[i]))


def read_model(d: pathlib.Path) -> tuple[list[int], dict[str, list[int]]]:
    with open(d / "points3D.bin", "rb") as f:
        ids = []
        for _ in range(struct.unpack("<Q", f.read(8))[0]):
            ids.append(struct.unpack("<Q", f.read(8))[0])
            f.read(35)
            f.read(8 * struct.unpack("<Q", f.read(8))[0])
    refs = {}
    with open(d / "images.bin", "rb") as f:
        for _ in range(struct.unpack("<Q", f.read(8))[0]):
            f.read(64)
            name = bytearray()
            while (c := f.read(1)) != b"\0":
                name += c
            n = struct.unpack("<Q", f.read(8))[0]
            refs[name.decode()] = np.frombuffer(f.read(24 * n), dtype=[("x", "<f8"), ("y", "<f8"), ("p", "<i8")])["p"].tolist()
    return ids, refs


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    good = [(i, (i % 3 * 0.5, 0.1 * i, 5.0 + 0.1 * i), [1, 2, 3]) for i in range(1, 21)]
    # 8e-8 from camera 2 (at x=1), seen by it and camera 1; one behind camera 3 (at x=2); one 0.3 away, kept
    bad = [(21, (1.0, 0.0, 8e-8), [1, 2]), (22, (2.0, 0.0, -1.0), [3, 1]), (23, (1.0, 0.0, 0.3), [2, 3])]
    write_model(d, good + bad)
    said: list[str] = []
    assert pipeline.drop_near_points(d, said.append) == 2, said
    ids, refs = read_model(d)
    assert ids == list(range(1, 21)) + [23], ids
    assert refs["im2.jpg"][-2:] == [-1, 23] and refs["im1.jpg"].count(-1) == 2 and refs["im3.jpg"][-2:] == [-1, 23], refs
    assert "2 of 23 dropped" in said[0], said
    print("points on or behind a camera dropped, their observations unset OK")

    said.clear()
    assert pipeline.drop_near_points(d, said.append) == 0 and not said, "none left: untouched"
    (d / "images.bin").write_bytes(b"\1")
    assert pipeline.drop_near_points(d, said.append) == 0 and "couldn't be read" in said[0], said
    print("nothing to drop, or unreadable: left as it is OK")

    # a point with an empty track: InterfaceCOLMAP stops at it and exits 1 without a word; dropped before it's given
    # the model, which the photos' observations don't name
    write_model(d, good[:5] + [(30, (0.0, 0.0, 5.0), [])] + good[5:8] + [(31, (1.0, 0.0, 5.0), [])])
    said.clear()
    assert pipeline.drop_unseen_points(d, said.append) == 2 and "2 of 10 dropped" in said[0], said
    ids, refs = read_model(d)
    assert ids == list(range(1, 9)) and all(30 not in r and 31 not in r for r in refs.values()), (ids, refs)
    said.clear()
    assert pipeline.drop_unseen_points(d, said.append) == 0 and not said, "none left: untouched"
    (d / "points3D.bin").write_bytes(struct.pack("<Q", 3) + bytes(20))
    assert pipeline.drop_unseen_points(d, said.append) == 0 and "couldn't be read" in said[0], said
    assert (d / "points3D.bin").stat().st_size == 28, "left as it is"
    (d / "points3D.bin").unlink()
    said.clear()
    assert pipeline.drop_unseen_points(d, said.append) == 0 and not said, "tidied to text: nothing to do"
    print("points no photo sees dropped OK")
print("ALL NEAR POINTS TESTS PASSED")
