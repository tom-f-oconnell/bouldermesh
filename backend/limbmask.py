"""Climbers' limbs, feet and hands added to the people masks a mesh is textured with, from where the pose model found
them in its photos (scale.py's poses.json: Halpe26 keypoints, with toes and heels): the people masker (occlusion.py)
stops at the knees or misses a small or backlit climber whole often enough that shoes and hands were painted onto
the rock. On Dec 4, 2026, 16,939 of the 47,414 placed photos with people on the site had a foot or wrist the pose
model was sure of outside their mask (42,700 feet, 7,600 wrists, over 787 meshes).

Only texturing uses these: the masks the photos are placed and meshed with stay the masker's, so no shape changes.

    skeleton(people, size)                 where people's bodies are, as a bool array of the photo's size
    combine(masks, poses, out)             the masks with those taken out (0), for texturing; how many photos changed
    adds(masks, poses, placed)             how many placed photos it would change, for which meshes to texture again
"""
from __future__ import annotations

import json
import os
from pathlib import Path

VERSION = 1             # how limbs are drawn: a mesh's texture record keeps it ("limbs"), and one textured with an older
                        # is textured again where adds() finds photos it would change
FILE = "poses.json"     # beside a mesh (scale.py's)
KP_LEAST = 0.3          # a keypoint the pose model is this sure of, at least
ADD_LEAST = 0.002       # a photo changes when this share of it more is masked, at least (a shoe at the edge of a frame)
# Halpe26: 0 nose, 5/6 shoulders, 7/8 elbows, 9/10 wrists, 11/12 hips, 13/14 knees, 15/16 ankles, 17 head, 18 neck,
# 19 hip, 20/21 big toes, 22/23 small toes, 24/25 heels
BONES = ((5, 7), (7, 9), (6, 8), (8, 10), (11, 13), (13, 15), (12, 14), (14, 16), (5, 6), (11, 12), (5, 11), (6, 12),
         (17, 18), (18, 5), (18, 6),
         (15, 20), (15, 22), (15, 24), (20, 24), (22, 24), (20, 22), (16, 21), (16, 23), (16, 25), (21, 25), (23, 25), (21, 23))
TORSO = (5, 6, 12, 11)
FEET = (20, 21, 22, 23, 24, 25)
LIMB_W = 0.07           # a bone's width, as a share of the person's height (their keypoints' extent)
FOOT_R = 0.06           # a disc about each toe and heel
HAND_R = 0.07           # and about each hand, past the wrist along the forearm by HAND_ON of it
HAND_ON = 0.4
HEAD_R = 0.07


def skeleton(people: list[dict], size: tuple[int, int], out_size: tuple[int, int] | None = None):
    """Where people's bodies are in a photo: bones drawn thick, the torso filled, discs at the feet, hands and head, from
    poses.json's people ({kp: [[x, y]] * 26, sc: [score] * 26}) in a photo of size (width, height). A bool array of
    out_size (a mask's, if it's smaller), True on a body."""
    import cv2
    import numpy as np
    W, H = size
    ow, oh = out_size or size
    sx, sy = ow / W, oh / H
    out = np.zeros((oh, ow), np.uint8)
    for person in people:
        kp = np.asarray(person.get("kp") or [], float)
        sc = np.asarray(person.get("sc") or [], float)
        if kp.shape != (26, 2) or sc.shape != (26,):
            continue
        kp = kp * (sx, sy)
        ok = sc >= KP_LEAST
        if ok.sum() < 3:
            continue
        span = kp[ok].max(axis=0) - kp[ok].min(axis=0)
        tall = float(max(span.max(), 1.0))
        P = lambda i: tuple(int(round(v)) for v in kp[i])  # noqa: E731
        width = max(3, int(round(LIMB_W * tall)))
        if all(ok[i] for i in TORSO):
            cv2.fillPoly(out, [np.int32([kp[i] for i in TORSO])], 1)
        for a, b in BONES:
            if ok[a] and ok[b]:
                cv2.line(out, P(a), P(b), 1, width)
        for i in FEET:
            if ok[i]:
                cv2.circle(out, P(i), max(2, int(round(FOOT_R * tall))), 1, -1)
        for w, e in ((9, 7), (10, 8)):
            if ok[w]:
                c = kp[w] + (HAND_ON * (kp[w] - kp[e]) if ok[e] else 0)
                cv2.line(out, P(w), tuple(int(round(v)) for v in c), 1, width)
                cv2.circle(out, tuple(int(round(v)) for v in c), max(2, int(round(HAND_R * tall))), 1, -1)
        if ok[17]:
            cv2.circle(out, P(17), max(2, int(round(HEAD_R * tall))), 1, -1)
    return out.astype(bool)


def _poses(poses: Path) -> dict:
    try:
        return json.loads(poses.read_text()).get("photos") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def _changes(masks: Path, name: str, entry: dict):
    """The photo's mask with its people's bodies taken out, if that masks ADD_LEAST of it more; else None."""
    import cv2
    import numpy as np
    people, size = entry.get("people"), entry.get("size")
    if not people or not isinstance(size, list) or len(size) != 2:
        return None
    mask = cv2.imread(str(masks / f"{name}.png"), cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return None
    body = skeleton(people, tuple(size), (mask.shape[1], mask.shape[0]))
    more = body & (mask > 127)
    if more.mean() < ADD_LEAST:
        return None
    return np.where(more, 0, mask).astype(np.uint8)


def adds(masks: Path, poses: Path, placed=None) -> int:
    """How many of a mesh's photos (placed: their names, or all poses.json has) combine() would change."""
    import cv2  # noqa: F401 - not available: none can be told
    got = _poses(poses)
    return sum(_changes(masks, n, e) is not None for n, e in got.items() if placed is None or n in placed)


def combine(masks: Path, poses: Path, out: Path) -> int:
    """The people masks (masks/<photo name>.png, 0 on people) with people's bodies (skeleton()) taken out too, as a
    folder like it in out/: the masks it changes written there, the rest linked to. How many it changed."""
    out.mkdir(parents=True, exist_ok=True)
    got, n = _poses(poses), 0
    import cv2
    for f in sorted(masks.glob("*.png")):
        name = f.name[:-4]
        new = _changes(masks, name, got[name]) if name in got else None
        dest = out / f.name
        if new is not None:
            cv2.imwrite(str(dest), new)
            n += 1
        elif not dest.exists():
            try:
                os.symlink(f.resolve(), dest)
            except OSError:
                dest.write_bytes(f.read_bytes())
    for f in masks.iterdir():       # the masker's own record of them (people.json), and anything else beside them
        if f.suffix != ".png" and f.is_file() and not (out / f.name).exists():
            (out / f.name).write_bytes(f.read_bytes())
    return n
