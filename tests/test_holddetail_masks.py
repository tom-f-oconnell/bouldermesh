#!/usr/bin/env python3
"""The detail pass's masks (holddetail.masks()): the people masker's, with each hand close up left out too. Offline:
the people masker and hand model are stand-ins."""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import cv2
    import numpy as np
except ImportError:
    print("cv2/numpy not installed: skipping")
    sys.exit(0)
import beta  # noqa: E402
import holddetail  # noqa: E402
import occlusion  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    for n in ("a.jpg", "b.jpg"):
        cv2.imwrite(str(d / n), np.full((100, 200, 3), 128, np.uint8))

    def people(images, out, name_for, log, progress=None, gpu=True):
        for f in images.glob("*.jpg"):
            m = np.full((100, 200), 255, np.uint8)
            if f.name == "b.jpg":
                m[:, :20] = 0       # a person at the edge of b
            cv2.imwrite(str(out / name_for(f)), m)
        return {}
    occlusion.write_masks = people
    beta._hand_model = lambda log: "model"
    beta.close_hands = lambda model, im: [{"hull": [[100, 40], [140, 40], [140, 80], [100, 80]], "tips": [],
                                                 "box": [100, 10, 140, 80]}]
    got = holddetail.masks(d, ["a.jpg", "b.jpg"], print)
    a = cv2.imread(str(d / "a.mask.png"), cv2.IMREAD_GRAYSCALE)
    b = cv2.imread(str(d / "b.mask.png"), cv2.IMREAD_GRAYSCALE)
    assert a[60, 120] == 0 and a[60, 10] == 255 and a[60, 190] == 255, "the hand left out, grown, and nothing else"
    assert a[60, 95] == 0, "grown past the keypoints' hull"
    assert a[15, 120] == 0, "the detector's box: fingers curled past the keypoints"
    assert b[60, 10] == 0 and b[60, 120] == 0, "the person and the hand both"
    assert 0 < got["a.jpg"] < got["b.jpg"] < 0.5, got
print("ALL DETAIL MASK TESTS PASSED")
