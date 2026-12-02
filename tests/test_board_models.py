#!/usr/bin/env python3
"""Board models (experiments/boards: mvs.py, relief.py, board.py, ortho.py): a made-up board with holds of known
heights is laid on its layout from a made-up camera model, its holds cut out and found to agree, and a board put
together from them again. Offline, with no maker's data and without COLMAP or OpenMVS: their output is made up here.

    python3 tests/test_board_models.py
"""
from __future__ import annotations

import json
import pathlib
import struct
import sys
import tempfile

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "boards"))
import board  # noqa: E402
import lineup  # noqa: E402
import mvs  # noqa: E402
import ortho  # noqa: E402
import relief  # noqa: E402

TMP = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-board-models-"))
rng = np.random.default_rng(3)

# ---- a made-up board: holds on a 400 mm grid, three shapes, turned and mirrored
SHAPES = ("7", "8", "9S")


def bump(shape: str, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """A shape's height (mm) at (u, v) mm from its middle in its own frame: none is the same turned or flipped."""
    if shape == "7":        # a wedge, tall on its left and to its top
        inside = (np.abs(u) < 45) & (np.abs(v) < 30)
        return np.where(inside, 12 + 18 * (45 - u) / 90 + 6 * (v + 30) / 60, 0.0)
    if shape == "8":        # a dome off to one side with a low tail
        return np.maximum(np.clip(40 - 0.02 * ((u - 12) ** 2 + (v + 6) ** 2), 0, None), np.where((np.abs(u + 30) < 22) & (np.abs(v - 18) < 10), 9.0, 0.0))
    return np.where((np.abs(u) < 25) & (np.abs(v) < 50), 10 + 0.3 * (v + 50), 0.0)


holds = []
for k, (col, row) in enumerate((c, r) for r in range(1, 8, 2) for c in range(-5, 6, 2)):
    name = SHAPES[k % 3]
    hid = name if name.endswith("S") else name + "LR"[k % 2]
    holds.append({"id": hid, "shape": name, "mirrored": hid.endswith("R"), "col": col, "row": row, "x": col * 200.0, "y": (row - 0.5) * 200.0,
                  "turn": 22.5 * int(rng.integers(0, 16)), "wood": True, "crop": "10x8"})


def board_height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The made-up board's true height at board mm (x, y)."""
    z = np.zeros_like(x, dtype=float)
    for h in holds:
        near = (np.abs(x - h["x"]) < 120) & (np.abs(y - h["y"]) < 120)
        a = np.radians(h["turn"])
        dx, dy = x[near] - h["x"], y[near] - h["y"]
        u, v = np.cos(a) * dx - np.sin(a) * dy, np.sin(a) * dx + np.cos(a) * dy     # turned back
        z[near] = np.maximum(z[near], bump(h["shape"], -u if h["mirrored"] else u, v))
    return z


# ---- points in the board's frame as heights: the panel made flat and zero though the cloud is tilted and lifted
n = 900_000
xy = np.c_[rng.uniform(-1150, 1150, n), rng.uniform(-50, 1450, n)]
true = board_height(xy[:, 0], xy[:, 1])
tilted = true + 0.004 * xy[:, 0] - 0.002 * xy[:, 1] + 7.0 + rng.normal(0, 0.4, n)
colours = np.where(true[:, None] > 1, (200, 170, 120), (40, 40, 40)).astype(np.uint8)       # RGB
got = mvs.heights(np.c_[xy, tilted], colours, holds)
assert abs(got["tilt"][0] - 0.004) < 3e-4 and abs(got["tilt"][1] + 0.002) < 3e-4 and abs(got["tilt"][2] - 7.0) < 0.5 and got["panel_mm"] < 0.6, got["tilt"]
lay = {"x0": got["x0"], "y0": got["y0"], "mm": got["mm"]}
coarse = mvs.heights(np.c_[xy, tilted], colours, holds, 2.0)
assert coarse["mm"] == 2.0 and abs(coarse["height"].shape[0] * 2 - got["height"].shape[0]) <= 1 and abs(coarse["x0"] - got["x0"] - 0.5) < 1e-6
rows, cols = np.nonzero(np.isfinite(got["height"]))
at = board_height(lay["x0"] + cols * 1.0, lay["y0"] - rows * 1.0)
flat_part = at == 0
assert abs(np.median(got["height"][rows, cols][flat_part])) < 0.3 and np.median(np.abs(got["height"][rows, cols] - at)) < 0.5
on_holds = np.median(got["colour"][rows[~flat_part], cols[~flat_part]], axis=0)
assert on_holds[0] < 150 < on_holds[2] and np.median(got["colour"][rows[flat_part], cols[flat_part]]) < 60, "BGR, as cv2 writes; the panel dark"
holed = got["height"].copy()
holed[100:103, 200:203] = np.nan
holed[300, 300] = 400.0
fixed_up = mvs.mended(holed)
assert np.isfinite(fixed_up[100:103, 200:203]).all() and abs(fixed_up[300, 300] - got["height"][300, 300]) < 8, "a gap filled from its edges, a speck taken out"
assert mvs.lit(got["height"]).shape == got["height"].shape + (3,)

# ---- holds cut out in their shapes' own frames: every cut of a shape is that shape, however its hold is turned or flipped
dense = np.full_like(got["height"], np.nan)
rr, cc = np.mgrid[:dense.shape[0], :dense.shape[1]]
dense = board_height(lay["x0"] + cc * 1.0, lay["y0"] - rr * 1.0).astype(np.float32)
jj, ii = np.mgrid[:relief.SIDE, :relief.SIDE]
u, v = ii - relief.SIDE / 2 + 0.5, relief.SIDE / 2 - 0.5 - jj
for h in holds:
    c = relief.cut(dense, None, lay, h)
    assert c is not None
    want = bump(h["shape"], u, v)
    mine = relief.own(c[0])
    assert mine.sum() > 1500 and np.median(np.abs(c[0][mine] - want[mine])) < 0.6, (h["id"], h["turn"], np.median(np.abs(c[0][mine] - want[mine])))
cuts = [relief.cut(dense, None, lay, h)[0] for h in holds if h["shape"] == "7"]
same, other = relief.agree(cuts[0], cuts[1]), relief.agree(cuts[0], relief.cut(dense, None, lay, next(h for h in holds if h["shape"] == "8"))[0])
assert same["r"] > 0.97 and same["mm"] < 1.0 and same["iou"] > 0.9, same
assert other["r"] < 0.8 and other["mm"] > 4 * same["mm"] and other["iou"] < 0.75, other     # another shape, laid on it as well as it can be
moved = np.roll(cuts[1], (4, -6), (0, 1))
assert relief.register(cuts[0], moved) == (6, -4, 0.0) and relief.agree(cuts[0], moved)["r"] > 0.97, relief.register(cuts[0], moved)
askew = relief.turned(cuts[1], 10, 3, 3.0)       # a hold a centimetre off its place and three degrees off its turn
back = relief.register(cuts[0], askew)
assert back[2] == -3.0 and abs(back[0] + 10) <= 2 and abs(back[1] + 3) <= 2 and relief.agree(cuts[0], askew)["r"] > 0.95, back
unseen = dense.copy()
unseen[:, :] = np.nan
assert relief.cut(unseen, None, lay, holds[0]) is None, "a hold nothing saw has no cut"
# a hold's own cells leave its neighbours out
wide_cut = relief.cut(dense, None, lay, holds[0])[0]
far = np.hypot(u, v) > 100
assert not relief.own(wide_cut)[far].any()
# what was seen of each hold, noisy, from two made-up stretches, fused: nearer the truth than either
runs = []
for k in range(2):
    run = TMP / f"run{k}"
    run.mkdir()
    np.save(run / "height.npy", (dense + rng.normal(0, 2.0, dense.shape)).astype(np.float32))
    cv2.imwrite(str(run / "ortho.jpg"), np.dstack([np.clip(dense * 5, 0, 255)] * 3).astype(np.uint8))
    (run / "lay.json").write_text(json.dumps({**lay, "layout": "made-up", "size": "10x8", "video": f"v{k}"}))
    runs.append(run)
found = relief.gather(runs, {("made-up", "12x12"): holds})
assert set(found) == set(SHAPES) and all(len(v) == 16 for v in found.values()), {k: len(v) for k, v in found.items()}
h7, c7, n7 = relief.fuse(found["7"])
want = bump("7", u, v)
assert int(n7.max()) == 16 and np.median(np.abs(h7[want > 0] - want[want > 0])) < 1.2 < np.median(np.abs(found["7"][0]["h"][want > 0] - want[want > 0]))
said = relief.checks(found["7"][:6])
assert len(said["other"]) >= 10 and not said["again"] and np.median([p["r"] for p in said["other"]]) > 0.8
split = relief.halves(found["7"])
assert split["holds"] == [8, 8] and split["r"] > 0.97 and split["mm"] < 1.0, split        # eight holds on each of two made-up boards
assert relief.halves(found["7"][:2]) is None

# ---- a board put together from shapes: every hold back in its place, turned as the table says
shapes = {name: (bump(name, u, v).astype(np.float32), np.dstack([np.clip(bump(name, u, v) * 5, 0, 255)] * 3).astype(np.uint8)) for name in SHAPES[:2]}
height, picture, lay2, each = board.assemble(holds, shapes)
assert height.shape == dense.shape and abs(lay2["x0"] - lay["x0"]) < 1e-6 and abs(lay2["y0"] - lay["y0"]) < 1e-6
known = [h for h in each if h["relief"]]
assert len(known) == sum(h["shape"] in shapes for h in holds) and all(not h["relief"] for h in each if h["shape"] == "9S")
only = np.zeros_like(dense)
for h in holds:
    if h["shape"] in shapes:
        near = (np.abs(lay["x0"] + cc - h["x"]) < 120) & (np.abs(lay["y0"] - rr - h["y"]) < 120)
        only[near] = dense[near]
assert np.mean(np.abs(height - only) > 2.0) < 0.004, np.mean(np.abs(height - only) > 2.0)
assert abs(max(h["tall_mm"] for h in known) - 40) < 3 and picture[int(lay["y0"] - known[0]["y"]), int(known[0]["x"] - lay["x0"])].max() > 60
verts, uv, faces = board.surface(height, lay2)
assert faces.max() < len(verts) == len(uv) and len(faces) > 2000 and abs(verts[:, 2].max() - 0.04) < 0.004 and abs(verts[:, 1].min()) < 1e-6, (faces.max(), len(verts), len(faces), verts[:, 2].max(), verts[:, 1].min())
assert 0 <= uv.min() and uv.max() <= 1.0 + 1e-6
cv2.imwrite(str(TMP / "texture.jpg"), picture)
board.write_glb(TMP / "board.glb", verts, uv, faces, TMP / "texture.jpg")
blob = (TMP / "board.glb").read_bytes()
magic, version, length = struct.unpack("<4sII", blob[:12])
jlen = struct.unpack("<I", blob[12:16])[0]
doc = json.loads(blob[20:20 + jlen])
assert magic == b"glTF" and version == 2 and length == len(blob) and doc["accessors"][0]["count"] == faces.size and doc["accessors"][1]["count"] == len(verts)
seen_from_side = board.view(height, picture, 40, -15, scale=0.25)
assert seen_from_side.ndim == 3 and (seen_from_side != 255).any()

# ---- COLMAP's model laid on the board by the frames' line-ups: scale, turn and place found again
def cam(C, f=1500.0, wide=1920, high=1080):
    """A camera at C (board mm) looking at the board's middle: R, t (board to camera), and the board plane's homography."""
    z = np.array([0.0, 700.0, 0.0]) - C
    z /= np.linalg.norm(z)
    x = np.cross(z, [0.0, -1.0, 0.0])
    x /= np.linalg.norm(x)
    R = np.vstack([x, np.cross(z, x), z])
    t = -R @ C
    K = np.array([[f, 0, wide / 2], [0, f, high / 2], [0, 0, 1.0]])
    return R, t, K, K @ np.c_[R[:, 0], R[:, 1], t]


P = np.c_[rng.uniform(-1000, 1000, 1500), rng.uniform(100, 1300, 1500), np.zeros(1500)]
P[:, 2] = np.where(rng.random(1500) < 0.5, 0.0, rng.uniform(5, 45, 1500))           # half on the panel, half up on holds
s_true, ang = 1 / 437.0, np.radians(31)
Rw = np.array([[np.cos(ang), -np.sin(ang), 0], [np.sin(ang), np.cos(ang), 0], [0, 0, 1.0]]) @ np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0.0]])
tw = np.array([3.0, -2.0, 5.0])
to_model = lambda X: s_true * (Rw @ np.asarray(X, float).T).T + tw  # noqa: E731
images, Hs = {}, {}
for k, C in enumerate(([-700, 300, 2100], [-300, 500, 2000], [100, 200, 2200], [500, 600, 1900], [800, 400, 2100], [0, 1200, 2000])):
    R, t, K, H = cam(np.array(C, float))
    X = (R @ P.T).T + t
    px = (K @ X.T).T
    px = px[:, :2] / px[:, 2:]
    ok = (px[:, 0] > 0) & (px[:, 0] < 1920) & (px[:, 1] > 0) & (px[:, 1] < 1080)
    Rm = R @ Rw.T                                                                    # model to camera
    images[f"{k}.jpg"] = {"R": Rm, "t": s_true * (t - R @ Rw.T @ tw / s_true), "camera": 1, "xy": px[ok] + rng.normal(0, 0.3, (ok.sum(), 2)), "ids": np.nonzero(ok)[0]}
    Hs[f"{k}.jpg"] = H
points = {i: to_model(P[i]) for i in range(len(P))}
fit = mvs.board_frame(images, points, Hs)
back = fit["s"] * (fit["R"] @ np.array([points[i] for i in range(len(P))]).T).T + fit["t"]
assert abs(fit["s"] * s_true - 1) < 0.01 and fit["points"] > 300, fit
on_panel = P[:, 2] == 0
assert np.median(np.linalg.norm(back[on_panel, :2] - P[on_panel, :2], axis=1)) < 3.0 and np.median(np.abs(back[:, 2] - P[:, 2])) < 12.0, (
    np.median(np.linalg.norm(back[on_panel, :2] - P[on_panel, :2], axis=1)), np.median(np.abs(back[:, 2] - P[:, 2])))
assert np.corrcoef(back[:, 2], P[:, 2])[0, 1] > 0.98, "heights come out as heights, whatever the plane's offset (heights() takes that off)"
s, R2, t2 = mvs.similarity(P[:, :2], 2.5 * (P[:, :2] @ np.array([[0, -1], [1, 0.0]]).T) + (4, 5))
assert abs(s - 2.5) < 1e-9 and np.allclose(R2, [[0, -1], [1, 0]]) and np.allclose(t2, (4, 5))

# ---- what doesn't move with the camera: a title laid over frames of a scene that slides
scene = (rng.random((400, 900)) * 255).astype(np.uint8)
scene = cv2.GaussianBlur(scene, (0, 0), 3)
files = []
for k in range(12):
    im = cv2.cvtColor(scene[:360, 10 * k:10 * k + 640].copy(), cv2.COLOR_GRAY2BGR)
    cv2.putText(im, "TITLE", (60, 80), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (255, 255, 255), 5)
    files.append(TMP / f"f{k:02d}.jpg")
    cv2.imwrite(str(files[-1]), im)
fixed = mvs.still(files, wide=640)
assert fixed[40:85, 70:250].mean() > 0.8 and fixed[200:, :].mean() < 0.02, (fixed[40:85, 70:250].mean(), fixed[200:, :].mean())

# ---- where the camera moves past a board: a run of frames of one layout, long enough, the camera travelling
frames = [{"t": 10 + k / 6, "layout": "mirror", "C": [k * 12.0, 400.0, 2000.0]} for k in range(40)]          # 6.5 s, 470 mm
frames += [{"t": 30 + k / 6, "layout": "mirror", "C": [0.0, 400.0, 2000.0]} for k in range(40)]              # as long, on a tripod
frames += [{"t": 50 + k / 6, "layout": "spray", "C": [k * 40.0, 400.0, 2000.0]} for k in range(10)]          # moving, but 1.5 s
found = mvs.stretches(frames)
assert len(found) == 1 and found[0]["layout"] == "mirror" and abs(found[0]["start"] - 9.7) < 1e-6 and 6.5 < found[0]["seconds"] < 7.5 and found[0]["moved_mm"] > 300, found

# ---- a board seen square on: frames laid flat by their line-ups, the median of them, and several videos' together
x0, y0, wide, high = ortho.canvas(holds, 2.0)
truth = np.zeros((high, wide, 3), np.uint8)
for h in holds:
    cv2.circle(truth, (int((h["x"] - x0) / 2), int((y0 - h["y"]) / 2)), 22, (90, 160, 220), -1)
stack = []
for k, C in enumerate(([-500, 300, 2600], [0, 400, 2500], [500, 500, 2600], [200, 900, 2700])):
    R, t, K, H = cam(np.array(C, float), f=1100.0)
    cellH = H @ np.array([[2.0, 0, x0], [0, -2.0, y0], [0, 0, 1.0]])
    im = cv2.warpPerspective(truth, cellH, (1920, 1080))
    if k == 1:
        cv2.rectangle(im, (800, 300), (1100, 900), (0, 0, 255), -1)        # someone in front of the board, in one frame
    cv2.imwrite(str(TMP / f"o{k}.jpg"), im)
    stack.append({"file": f"o{k}.jpg", "H": H.tolist(), "t": 10.0 * k, "wh": [1920, 1080], "C": list(C), "f": 1100.0, "layout": "made-up", "size": "10x8"})
(TMP / "frames").mkdir()
for k in range(4):
    (TMP / f"o{k}.jpg").rename(TMP / "frames" / f"o{k}.jpg")
flat_one, inside = ortho.flat(cv2.imread(str(TMP / "frames" / "o0.jpg")), stack[0]["H"], x0, y0, wide, high, 2.0)
assert inside.mean() > 0.5 and np.mean(np.abs(flat_one[inside].astype(int) - truth[inside]).max(1) > 60) < 0.03
made = ortho.one(TMP, stack, holds, 2.0)
ok = made["seen"] >= ortho.SEEN_LEAST
assert ok.mean() > 0.5 and np.mean(np.abs(made["picture"][ok].astype(int) - truth[ok]).max(1) > 60) < 0.03, "the one frame's passer-by is gone"
assert 1.5 < np.median(made["mm"][ok]) < 3.5, np.median(made["mm"][ok])
assert [f["file"] for f in ortho.pick(stack + [{**stack[0], "t": 1.0}], lambda fr: holds, 3)].count("o0.jpg") == 1, "none within a few seconds of one taken"
# two videos' pictures as one: the video whose picture is sharpest for what it saw gives all it saw, the other fills the rest
assert made["sharp"] > 3 * ortho.sharpness(cv2.GaussianBlur(made["picture"], (0, 0), 4), ok) > 0
far_one = {"picture": np.full_like(truth, 9), "seen": np.full(ok.shape, 5), "mm": np.where(np.arange(wide)[None, :] < 2 * wide // 3, 0.5, np.inf) * np.ones(ok.shape),
           "sharp": 10 * made["sharp"]}
pic, src, names = ortho.together({"a": made, "b": far_one})
left = np.zeros(ok.shape, bool)
left[:, :2 * wide // 3] = True
assert (src[left] == names.index("b")).all() and (src[~left & ok] == names.index("a")).all() and (pic[left] == 9).all()
print("ok")
