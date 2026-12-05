#!/usr/bin/env python3
"""Masking the sky in photos for texturing (skymask.py), with a stand-in for the segmenter: sky added to the people
masks, grown by GROW of the width, a photo without sky left as it was, and TextureMesh told to use the masks."""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import skyline  # noqa: E402
import skymask  # noqa: E402


class Seg:
    """The top quarter of a photo is sky, if its top-left pixel is blue."""
    def labels(self, im):
        lab = np.zeros((512, 512), np.uint8)
        if np.asarray(im)[0, 0, 2] > 128:
            lab[:128] = skyline.SKY
        return lab


with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td) / "images"
    d.mkdir()
    blue, grey = np.zeros((400, 1000, 3), np.uint8), np.full((400, 1000, 3), 90, np.uint8)
    blue[:] = (255, 0, 0)       # BGR
    cv2.imwrite(str(d / "a.jpg"), blue)
    cv2.imwrite(str(d / "b.jpg"), grey)
    people = np.full((400, 1000), 255, np.uint8)
    people[300:, :50] = 0
    cv2.imwrite(str(d / "a.mask.png"), people)
    lines = []
    shares = skymask.add_to_masks(d, lambda f: f"{f.stem}.mask.png", lines.append, segmenter=Seg())
    a = cv2.imread(str(d / "a.mask.png"), cv2.IMREAD_GRAYSCALE)
    k = round(skymask.GROW * 1000)
    assert (a[:100 + k - 1] == 0).all() and (a[300:, :50] == 0).all(), "sky, grown, added to the people kept"
    assert (a[100 + k + 1:300] == 255).all(), "nothing else masked"
    assert not (d / "b.mask.png").exists(), "no sky: no mask written"
    assert shares["b.jpg"] == 0 and 0.25 < shares["a.jpg"] < 0.27, shares
    assert json.loads((d.parent / skymask.SHARES).read_text()) == shares
    assert "found in 1 of 2 photos" in lines[-1], lines
    real = skymask.add_to_masks
    skymask.add_to_masks = lambda *a, **k: {"a.jpg": 0.2}
    assert skymask.for_texturing(d, [], print) == ["--ignore-mask-label", "0"]
    skymask.add_to_masks = lambda *a, **k: {"a.jpg": 0.0}
    assert skymask.for_texturing(d, [], print) == []
    skymask.add_to_masks = lambda *a, **k: 1 / 0
    assert skymask.for_texturing(d, ["x"], print) == ["x"], "never fails texturing"
    skymask.add_to_masks = real
print("ALL SKY MASK TESTS PASSED")
