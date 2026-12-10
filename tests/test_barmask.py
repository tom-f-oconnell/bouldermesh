"""Tests of masking videos' bars for texturing (barmask.py): an upright picture with blurred or black sides, a wide one
boxed above and below, merged into the people masks, and photos with plain sky at a side or out of focus all over left
alone. Offline, a second or two."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))
try:
    import cv2
    import numpy as np
except ImportError:
    print("numpy or OpenCV not installed: skipping")
    sys.exit(0)
import barmask  # noqa: E402

rng = np.random.default_rng(1)
H, W = 540, 960


def rock(h, w):
    """Something with detail all over, as rock is."""
    small = rng.integers(40, 220, (h // 4 + 1, w // 4 + 1), dtype=np.uint8)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)[:h, :w]


def pillarboxed(fill: str):
    """A 9:16 picture in the middle of a 16:9 frame, its sides blurred and enlarged copies of it, or black."""
    pw = H * 9 // 16
    pic = rock(H, pw)
    if fill == "blur":
        frame = cv2.GaussianBlur(cv2.resize(pic, (W, W * 16 // 9))[(W * 16 // 9 - H) // 2:][:H], (0, 0), 25)
    else:
        frame = np.zeros((H, W), np.uint8)
    x = (W - pw) // 2
    frame[:, x:x + pw] = pic
    return frame, x


for fill in ("blur", "black"):
    frame, x = pillarboxed(fill)
    found = barmask.bars(frame)
    assert found and found[:2] == (0, 0) and abs(found[2] - x) <= 3 and abs(found[3] - x) <= 3, (fill, found, x)
    keep = barmask.bar_mask(frame)
    assert (keep[:, :x] == 0).all() and (keep[:, W - x:] == 0).all(), "the bars masked"
    assert (keep[:, x + 15:W - x - 15] == 255).all(), "the picture kept, but for GROW at its edges"

letterbox = np.zeros((H, W), np.uint8)
letterbox[70:H - 70] = rock(H - 140, W)
found = barmask.bars(letterbox)
assert found and abs(found[0] - 70) <= 3 and abs(found[1] - 70) <= 3 and found[2:] == (0, 0), found

sky = rock(H, W)
sky[:, :200] = 200      # sky down one side, from top to bottom
sky[:H // 2, W - 200:] = 210    # and the other's top half only
assert barmask.bars(sky) is None, "plain sky at one side isn't a bar"
both = rock(H, W)
both[:, :150], both[:, W - 300:] = 200, 205
assert barmask.bars(both) is None, "sides of plain sky not as wide as each other"
assert barmask.bars(cv2.GaussianBlur(rock(H, W), (0, 0), 20)) is None, "out of focus all over: no picture"
assert barmask.bars(rock(H, W)) is None

# ---- merged into the people masks; the shares written; BAR_MASKS=0
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td) / "images"
    d.mkdir()
    frame, x = pillarboxed("blur")
    cv2.imwrite(str(d / "a.jpg"), frame)
    cv2.imwrite(str(d / "b.jpg"), rock(H, W))
    people = np.full((H, W), 255, np.uint8)
    people[300:, 400:450] = 0
    cv2.imwrite(str(d / "a.mask.png"), people)
    lines = []
    assert barmask.for_texturing(d, [], lines.append) == ["--ignore-mask-label", "0"]
    a = cv2.imread(str(d / "a.mask.png"), cv2.IMREAD_GRAYSCALE)
    assert (a[:, :x] == 0).all() and (a[300:, 400:450] == 0).all() and (a[:300, 400:450] == 255).all(), "bars added, people kept"
    assert not (d / "b.mask.png").exists(), "no mask written for a photo without bars"
    shares = json.loads((d.parent / barmask.SHARES).read_text())
    assert shares["b.jpg"] == 0 and 0.4 < shares["a.jpg"] < 0.75, shares
    assert lines == ["bars: found in 1 of 2 photos, masked for texturing"], lines
    (d / "a.jpg").unlink()
    assert barmask.for_texturing(d, [], print) == [], "nothing masked: no mask arguments"
    os.environ["BAR_MASKS"] = "0"
    barmask.add_to_masks = lambda *a, **k: (_ for _ in ()).throw(AssertionError("looked for bars with BAR_MASKS=0"))
    assert barmask.for_texturing(d, [], print) == []
print("ok")
