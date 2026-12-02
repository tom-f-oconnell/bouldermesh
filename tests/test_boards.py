#!/usr/bin/env python3
"""The board pilot (experiments/boards): a made-up board drawn from a known camera is lined up with its layout, the
camera found again, another board's layout refused, and directions binned. Offline, with no maker's data: the layout
is made up here, in the form of Tension's hold tables.

    python3 tests/test_boards.py
"""
from __future__ import annotations

import json
import math
import pathlib
import sys
import tempfile

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "boards"))
import chains  # noqa: E402
import coverage  # noqa: E402
import fullsize  # noqa: E402
import layout  # noqa: E402
import lineup  # noqa: E402
import photos  # noqa: E402
import video  # noqa: E402

DIRS = layout.DIRS


def table(seed: int) -> list[dict]:
    """A made-up layout as a hold table: every place of the lattice within the biggest board, most of them with a hold,
    half of those wooden, each in the crop its place falls in."""
    rng = np.random.default_rng(seed)
    rows = []
    for a in range(-22, 23):            # twice the column
        for b in range(2, 37):          # twice the row
            if (a + b) % 2 or rng.random() < 0.14:
                continue
            col, row = a / 2, b / 2
            crop = ("12x16 Expansion" if abs(col) > 8 else "12x12 Expansion" if abs(col) > 5.5 and row > 15 else "10x12 Expansion" if abs(col) > 5.5
                    else "12x8 Expansion" if row > 15 else "10x8")
            n = int(rng.integers(1, 40))
            hid = f"{n}{'LR'[int(col > 0)]}" if n < 20 else f"{n}S"
            rows.append({"Hold Identification": hid, "Hold Coordinate Location (Column)": col, "Hold Coordinate Location (Row)": row,
                         "Hold Directionality": DIRS[int(rng.integers(0, 16))], "Crop Size": crop, "Material": "Wood" if rng.random() < 0.5 else "Plastic"})
    return rows


def camera(wide: int, high: int, f: float, at, lean_deg: float):
    """A camera at `at` (board mm) looking at the board's middle, the board leaning over it by lean_deg: K, R, t, and the
    homography from the board's plane to the picture."""
    C = np.array(at, float)
    target = np.array([0.0, 1800.0, 0.0])
    lean = math.radians(lean_deg)
    world_up = np.array([0.0, math.cos(lean), -math.sin(lean)])     # the room's up, in the board's frame
    z = (target - C) / np.linalg.norm(target - C)
    x = np.cross(z, world_up)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.array([x, y, z])
    t = -R @ C
    K = np.array([[f, 0, wide / 2], [0, f, high / 2], [0, 0, 1.0]])
    return K, R, t, K @ np.c_[R[:, 0], R[:, 1], t]


def draw(holds: list[dict], H, wide: int, high: int, seed: int = 0, plywood: bool = False):
    """The board as a picture: a black panel, pale wooden holds, plastic ones barely lighter than the panel with a
    bright light cap each (as the real ones have), on a mid-grey room with noise. With plywood, the panel is bare wood
    instead, nearly the wooden holds' colour."""
    rng = np.random.default_rng(seed)
    im = np.full((high, wide, 3), 110, np.uint8)
    xs, ys = [h["x"] for h in holds], [h["y"] for h in holds]
    panel = lineup.apply(H, [(min(xs) - 250, min(ys) - 200), (max(xs) + 250, min(ys) - 200), (max(xs) + 250, max(ys) + 200), (min(xs) - 250, max(ys) + 200)])
    cv2.fillConvexPoly(im, panel.astype(np.int32), (140, 180, 205) if plywood else (22, 22, 22), cv2.LINE_AA)
    for h in holds:
        c = lineup.apply(H, [(h["x"], h["y"])])[0]
        r = np.linalg.norm(lineup.apply(H, [(h["x"] + 45, h["y"])])[0] - c)
        centre = (int(round(c[0])), int(round(c[1])))
        if h["wood"]:
            cv2.ellipse(im, centre, (max(2, int(r * 1.2)), max(2, int(r * 0.8))), float(h["turn"]), 0, 360, (150, 190, 215), -1, cv2.LINE_AA)
        else:
            cv2.circle(im, centre, max(2, int(r)), (48, 48, 48), -1, cv2.LINE_AA)
            cv2.circle(im, centre, max(1, int(r * 0.15)), (255, 255, 255), -1, cv2.LINE_AA)
    return np.clip(im.astype(np.int16) + rng.integers(-6, 7, im.shape), 0, 255).astype(np.uint8)


with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    (td / "a.json").write_text(json.dumps(table(1)))
    (td / "b.json").write_text(json.dumps(table(2)))
    board = layout.load(td / "a.json", "12x12")
    other = layout.load(td / "b.json", "12x12")
    assert all(not (a + b) % 2 for a, b in layout.sites(board)) and len(layout.load(td / "a.json", "10x8")) < len(board) < len(layout.load(td / "a.json", "12x16"))
    assert layout.shape_of("35R") == ("35", True) and layout.shape_of("35l") == ("35", False) and layout.shape_of("61S") == ("61S", False)
    assert layout.shape_of("KFCR") == ("KFC", True) and layout.shape_of("FT") == ("FT", False)
    one = next(h for h in board if h["col"] == 1.0)
    assert one["x"] == 200.0 and one["y"] == (one["row"] - 0.5) * 200.0 and 0 <= one["turn"] < 360

    # square on from below a board leaning over, and well from the side: both lined up, the camera found
    for at, lean, f in (((300.0, 500.0, 5200.0), 40.0, 1250.0), ((-2600.0, 900.0, 4300.0), 25.0, 1400.0)):
        wide, high = 1600, 1200
        K, R, t, H = camera(wide, high, f, at, lean)
        im = draw(board, H, wide, high)
        r = lineup.lineup(im, board)
        assert r["ok"], r.get("why")
        xy = np.array([[h["x"], h["y"]] for h in board], float)
        off = np.linalg.norm(lineup.apply(r["H"], xy) - lineup.apply(H, xy), axis=1)
        wood = sum(h["wood"] for h in board)
        assert np.median(off) < 3 and r["matched"] > 0.9 * wood and r["mm_median"] < 15, (np.median(off), r["matched"], wood, r["mm_median"])
        p = lineup.pose(r["H"], wide, high)
        assert not p["assumed"] and abs(p["f"] - f) < 0.1 * f and np.linalg.norm(np.array(p["C"]) - at) < 0.1 * np.linalg.norm(at), (p["f"], p["C"])
        again = lineup.follow(im, board, r)
        assert again and again["followed"] and again["matched"] >= 0.95 * r["matched"]
        # another board's layout isn't this picture's, and the size is told from which parts are there
        bad = lineup.lineup(im, other)
        assert not bad["ok"], {k: v for k, v in bad.items() if k in ("matched", "wood_in_view", "score", "second")}
        key, got = photos.best_fit(im, {(n, s): layout.load(td / f"{n}.json", s) for n in ("a", "b") for s in photos.SIZES})
        assert key == ("a", "12x12") and got["ok"], key
        small = layout.load(td / "a.json", "10x8")
        key, got = photos.best_fit(draw(small, H, wide, high), {(n, s): layout.load(td / f"{n}.json", s) for n in ("a", "b") for s in photos.SIZES})
        assert key == ("a", "10x8"), key
    # the same board on bare plywood: its wooden holds hardly show, and it's lined up by its plastic ones
    ply = draw(board, H, wide, high, plywood=True)
    assert not lineup.lineup(ply, board)["ok"], "by its wooden holds alone"
    key, got = photos.best_fit(ply, {(n, s): layout.load(td / f"{n}.json", s) for n in ("a", "b") for s in photos.SIZES})
    plastic = sum(not h["wood"] for h in board)
    off = np.linalg.norm(lineup.apply(got["H"], xy) - lineup.apply(H, xy), axis=1)
    assert key == ("a", "12x12") and got["ok"] and got["dark"] and got["matched"] > 0.9 * plastic and np.median(off) < 3, (key, got.get("why"), got.get("matched"), plastic)
    assert lineup.follow(ply, board, got)["dark"]
    # the makers' app's picture of the board, as videos show beside the climbing: it lines up, and is known for flat
    A = np.array([[0.28, 0.0, 800.0], [0.0, -0.28, 1100.0], [0.0, 0.0, 1.0]])
    drawn = lineup.lineup(draw(board, A, wide, high), board)
    assert drawn["ok"] and lineup.flat(drawn["H"]) and lineup.flat(A) and not lineup.flat(H) and not lineup.flat(r["H"])
    assert lineup.pose(drawn["H"], wide, high)["assumed"]
    # a frame followed in from a wider one: close to the board, a dozen holds in view, lined up from nearly where it is
    Kc, Rc, tc, Hc = camera(wide, high, 1300.0, (150.0, 1750.0, 650.0), 0.0)
    near = draw(board, Hc, wide, high)
    off = np.array([[1, 0, 7.0], [0, 1, -5.0], [0, 0, 1.0]]) @ Hc          # carried over a few pixels out
    got = lineup.close(near, board, off)
    seen = [i for i, p in enumerate(lineup.apply(Hc, xy)) if 0 < p[0] < wide and 0 < p[1] < high]
    assert got and 8 <= got["holds_in_view"] <= 40 and got["matched"] >= lineup.CLOSE_LEAST, got and (got["holds_in_view"], got["matched"])
    per_mm = lineup.hold_px(Hc, wide, high) / 100
    out_mm = float(np.median(np.linalg.norm(lineup.apply(got["H"], xy[seen]) - lineup.apply(Hc, xy[seen]), axis=1))) / per_mm
    assert out_mm < 8, f"{out_mm:.1f} mm on the board"      # a handful of spots, each a few mm from its hold's middle
    assert lineup.close(near, board, np.array([[1, 0, 0.9 * lineup.hold_px(Hc, wide, high) * 2], [0, 1, 0], [0, 0, 1.0]]) @ Hc) is None, "a column out"
    assert lineup.close(blank_like := np.full_like(near, 110), board, Hc) is None
    pc = lineup.pose(got["H"], wide, high, f=1300.0)
    assert pc["f"] == 1300.0 and not pc["assumed"] and np.linalg.norm(np.array(pc["C"]) - (150.0, 1750.0, 650.0)) < 80, pc["C"]
    # how the picture moved between two frames of a camera moving in: the holds carried over to within a pixel or two
    _, _, _, Hd = camera(wide, high, 1300.0, (170.0, 1760.0, 615.0), 0.0)
    move = chains.flow(near, draw(board, Hd, wide, high), Hc)
    assert move is not None and np.median(np.linalg.norm(lineup.apply(move @ Hc, xy[seen]) - lineup.apply(Hd, xy[seen]), axis=1)) / per_mm < 6
    assert chains.flow(near, blank_like, Hc) is None
    # a picture of no board
    blank = np.clip(np.random.default_rng(3).normal(120, 30, (900, 1200, 3)), 0, 255).astype(np.uint8)
    assert not lineup.lineup(blank, board)["ok"]

    # directions: square on is bin 0; from the right of a hold facing N is sector 0, from above it 2; a hold turned
    # east sees what was to its right from above; a mirror image, what was to its right from its left
    assert coverage.bin_of(np.array([5.0, 30.0, 30.0, 50.0, 70.0, 85.0]), np.array([0.0, 0.0, 90.0, 180.0, -90.0, 0.0])).tolist() == [0, 1, 3, 13, 23, -1]
    frame = {"H": H.tolist(), "wh": [1600, 1200], "C": [5000.0, 1800.0, 5000.0], "f": 1400.0}
    hold = {"x": 0.0, "y": 1800.0, "turn": 0.0, "mirrored": False}
    seen, bins, mm = coverage.looks(frame, [hold, {**hold, "turn": 90.0}, {**hold, "mirrored": True}])
    assert seen.all() and bins.tolist() == [9, 11, 13] and abs(mm[0] - math.hypot(5000, 5000) / 1400) < 1e-6, (bins, mm)
# where chains start: each lined-up frame beside one that wasn't, each way, as far as the next lined-up one
fr = lambda t, ok: {"t": t, "ok": ok, "H": H.tolist()} if ok else {"t": t, "ok": False}  # noqa: E731
rec = {"seconds": 20.0, "frames": [fr(1.0, False), fr(3.0, True), fr(5.0, True), fr(7.0, False), fr(9.0, False), fr(11.0, True), fr(13.0, False)]}
assert [(f["t"], d, until) for f, d, until in chains.starts(rec)] == [(3.0, -1, 0.0), (5.0, 1, 11.0), (11.0, 1, 20.0), (11.0, -1, 5.0)]
# a sampled frame is from the middle of its stretch, and records made before that was known are put right
assert abs(video.sampled_at(4, 2.0) - (9.0 - 1 / 30)) < 1e-9 and abs(video.sampled_at(0, 1 / 6, 100.0, 1 / 30) - (100.0 + 1 / 12 - 1 / 30)) < 1e-9
video.frame_seconds = lambda v: 1 / 30
old = {"every": 2.0, "frames": [{"t": 0.0}, {"t": 2.0}]}
assert [round(f["t"], 3) for f in video.timed(old, None)["frames"]] == [0.967, 2.967] and video.timed(old, None)["frames"][1]["t"] == 2.967

# how wide a hold's edge is on the board: wider in a blurred picture than a sharp one, and the same at twice the size
sharp = draw(board, H, 1600, 1200)
wood_in = [i for i, h in enumerate(board) if h["wood"] and 200 < lineup.apply(H, [(h["x"], h["y"])])[0][0] < 1400 and 200 < lineup.apply(H, [(h["x"], h["y"])])[0][1] < 1000][:40]
e_sharp = fullsize.edge_mm(sharp, H, board, wood_in)
e_blur = fullsize.edge_mm(cv2.GaussianBlur(sharp, (0, 0), 3.0), H, board, wood_in)
both = sorted(set(e_sharp) & set(e_blur))
assert len(both) >= 10 and np.median([e_blur[i] for i in both]) > 1.5 * np.median([e_sharp[i] for i in both]), (len(both), e_sharp, e_blur)
big = cv2.resize(cv2.GaussianBlur(sharp, (0, 0), 3.0), (3200, 2400), interpolation=cv2.INTER_CUBIC)
e_big = fullsize.edge_mm(big, np.diag([2.0, 2.0, 1.0]) @ H, board, both)
same = sorted(set(e_big) & set(both))
assert len(same) >= 8 and abs(np.median([e_big[i] for i in same]) / np.median([e_blur[i] for i in same]) - 1) < 0.25, "more pixels of the same blur: no narrower"
print("ok")
