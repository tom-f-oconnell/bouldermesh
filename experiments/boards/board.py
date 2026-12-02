"""A board put together: its panel, and each of its holds as its shape's relief (relief.py) turned into its place.

    python3 board.py <table.json> <layout name> <shapes.npz> <out folder> [--size 12x12] [--picture <ortho.py's layout>.jpg]

A shape's relief was read from whichever holds of it some video happened to pass, perhaps on another board of the
other layout. Here it goes to every place the layout puts that shape, turned as the table says and flipped for a mirror
image, so a board is whole wherever its shapes are known, whichever of its own holds were seen. The colours are a
picture of the board square on (ortho.py), or, without one, the shapes' own over a plain panel.

Writes <out>/height.npy (mm over the panel, a cell a millimetre, NaN nowhere: the panel is 0), texture.jpg, board.json
(which holds have a relief and which don't), board.glb (the panel and the holds as a surface, in metres, y up the board
and z out of it), front.jpg (lit from one side, with the holds that have no relief ringed) and turn.mp4.
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

import layout as layout_mod
import mvs
import ortho
import relief

GRID_MM = 3             # the surface's vertices are this far apart on a hold
PANEL = (38, 36, 34)    # a painted panel's colour (BGR), where no picture says


def assemble(holds: list[dict], shapes: dict, seen: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, dict, list[dict]]:
    """The board's heights and its picture; lay ({"x0", "y0", "mm"}); and for each hold {"id", "shape", "x", "y",
    "relief": whether its shape has one, "tall_mm"}.

    The picture is `seen` (the board square on, as ortho.py makes it, black where nothing was seen) with each hold
    that has a relief drawn over in its shape's own colours, which lie on its relief as a camera's view from below
    doesn't; they're brought to the light `seen` has the hold in. Without `seen`, a plain panel under the shapes'
    colours."""
    x0, y0, wide, high = ortho.canvas(holds, 1.0)
    lay = {"x0": x0, "y0": y0, "mm": 1.0}
    height, picture, said = np.zeros((high, wide), np.float32), np.full((high, wide, 3), PANEL, np.uint8), []
    if seen is not None:
        seen = cv2.resize(seen, (wide, high), interpolation=cv2.INTER_CUBIC)
        has = cv2.erode((seen.max(2) > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        picture = np.where(has[..., None], seen, picture)
    for hold in holds:
        rec = {"id": hold["id"], "shape": hold["shape"], "x": hold["x"], "y": hold["y"], "wood": hold["wood"], "relief": False, "tall_mm": 0.0}
        said.append(rec)
        if hold["shape"] not in shapes:
            continue
        h, c = shapes[hold["shape"]]
        mine = relief.own(h)
        if mine.sum() < 300:
            continue
        M = relief.to_cells(lay, hold)                      # a cut's pixel to the board's cell
        c0, r0 = int(M[0, 2] + M[0, :2].sum() * relief.SIDE / 2) - 180, int(M[1, 2] + M[1, :2].sum() * relief.SIDE / 2) - 180
        c0, r0 = max(0, min(wide - 360, c0)), max(0, min(high - 360, r0))
        inv = np.linalg.inv(np.vstack([M, [0, 0, 1]]))      # the board's cell to the cut's pixel
        W = (inv @ np.array([[1, 0, c0], [0, 1, r0], [0, 0, 1.0]]))[:2].astype(np.float32)
        flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        soft = cv2.GaussianBlur(mine.astype(np.float32), (0, 0), 2.0)       # down to the panel at its edge, not off a cliff
        part = cv2.warpAffine((np.clip(np.nan_to_num(h, nan=0.0), 0, None) * soft).astype(np.float32), W, (360, 360), flags=flags)
        on = cv2.warpAffine(mine.astype(np.float32), W, (360, 360), flags=flags) > 0.5
        win = (slice(r0, r0 + 360), slice(c0, c0 + 360))
        height[win] = np.where(on, np.maximum(height[win], part), height[win])
        on = on & (part > 2.0)      # its colours where it stands off the panel: round it the panel keeps its own
        if not on.any():
            continue
        if c is not None:
            mine_c = cv2.warpAffine(c, W, (360, 360), flags=flags).astype(np.float32)
            if seen is not None and has[win][on].mean() > 0.8:      # as bright, and of the tint, the board's picture has it
                gain = np.clip(picture[win][on].reshape(-1, 3).mean(0) / np.maximum(mine_c[on].reshape(-1, 3).mean(0), 1.0), 0.4, 4.0)
                mine_c = np.clip(mine_c * gain, 0, 255)
            picture[win] = np.where(on[..., None], mine_c.astype(np.uint8), picture[win])
        rec.update(relief=True, tall_mm=round(float(np.percentile(part[on], 98)), 1))
    return height, picture, lay, said


def view(height: np.ndarray, colour: np.ndarray, yaw: float, pitch: float, scale: float = 0.4) -> np.ndarray:
    """The board as a picture from far off, turned by yaw about its upright and pitch about its level (degrees), lit
    from the upper left: every cell drawn where it falls, the nearest last, and a hold's steep sides, whose cells fall
    far apart in the picture, drawn through from each cell to the next."""
    high, wide = height.shape
    yy, xx = np.mgrid[:high, :wide].astype(np.float32)
    X, Y, Z = xx - wide / 2, high / 2 - yy, height
    a, b = np.radians(yaw), np.radians(pitch)
    Ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    Rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    R = Rx @ Ry
    gy, gx = np.gradient(cv2.GaussianBlur(height, (0, 0), 0.8))
    n = np.dstack([-gx, gy, np.ones_like(gx)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    light = np.array([-0.45, 0.55, 0.7]) / np.linalg.norm([-0.45, 0.55, 0.7])
    lit = np.clip(0.35 + 0.8 * np.clip(n @ light, 0, 1), 0, 1.3)
    shaded = np.clip(colour.astype(np.float32) * lit[..., None], 0, 255)
    ow, oh = int(wide * scale) + 2, int(high * scale) + 2
    pu = (R[0, 0] * X + R[0, 1] * Y + R[0, 2] * Z) * scale + ow / 2
    pv = oh / 2 - (R[1, 0] * X + R[1, 1] * Y + R[1, 2] * Z) * scale
    depth = R[2, 0] * X + R[2, 1] * Y + R[2, 2] * Z
    us, vs, ds, cs = [pu.ravel()], [pv.ravel()], [depth.ravel()], [shaded.reshape(-1, 3)]
    for one, two in (((slice(None), slice(None, -1)), (slice(None), slice(1, None))), ((slice(None, -1), slice(None)), (slice(1, None), slice(None)))):
        gap = np.hypot(pu[two] - pu[one], pv[two] - pv[one])        # how far apart two cells side by side fall
        steps = np.clip(np.ceil(gap), 1, 60).astype(np.int32)
        for k in range(1, int(steps.max())):
            sel = steps > k
            if not sel.any():
                break
            t = (k / steps[sel]).astype(np.float32)
            us.append(pu[one][sel] * (1 - t) + pu[two][sel] * t)
            vs.append(pv[one][sel] * (1 - t) + pv[two][sel] * t)
            ds.append(depth[one][sel] * (1 - t) + depth[two][sel] * t)
            cs.append(shaded[one][sel] * (1 - t[:, None]) + shaded[two][sel] * t[:, None])
    u = np.clip(np.concatenate(us).astype(np.int32), 0, ow - 1)
    v = np.clip(np.concatenate(vs).astype(np.int32), 0, oh - 1)
    order = np.argsort(np.concatenate(ds), kind="stable")
    out = np.full((oh, ow, 3), 255, np.uint8)
    out[v[order], u[order]] = np.concatenate(cs).astype(np.uint8)[order]
    return out


def surface(height: np.ndarray, lay: dict, step: int = GRID_MM) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The board as triangles: one flat panel, and a grid over every hold. Vertices in metres (x to the right, y up the
    board, z out of it, the board's middle bottom at the origin), their places in the picture (u, v from its top left),
    and the triangles."""
    high, wide = height.shape
    h = height[::step, ::step]
    rows, cols = h.shape
    on = cv2.dilate((h > 0.5).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    quad = on[:-1, :-1] | on[1:, :-1] | on[:-1, 1:] | on[1:, 1:]
    used = np.zeros_like(on)
    used[:-1, :-1] |= quad
    used[1:, :-1] |= quad
    used[:-1, 1:] |= quad
    used[1:, 1:] |= quad
    index = np.full(on.shape, -1, np.int64)
    index[used] = np.arange(used.sum()) + 4
    rr, cc = np.nonzero(used)
    x = (lay["x0"] + cc * step * lay["mm"]) / 1000
    y = (lay["y0"] - rr * step * lay["mm"]) / 1000
    z = (h[used] + 0.2) / 1000                  # a hair over the panel, which it would otherwise flicker against
    xs, ys = (lay["x0"] + np.array([0, wide - 1]) * lay["mm"]) / 1000, (lay["y0"] - np.array([0, high - 1]) * lay["mm"]) / 1000
    verts = np.vstack([[[xs[0], ys[0], 0], [xs[1], ys[0], 0], [xs[1], ys[1], 0], [xs[0], ys[1], 0]], np.c_[x, y, z]]).astype(np.float32)
    verts[:, 1] -= ys[1]
    uv = np.vstack([[[0, 0], [1, 0], [1, 1], [0, 1]], np.c_[cc * step / (wide - 1), rr * step / (high - 1)]]).astype(np.float32)
    qr, qc = np.nonzero(quad)
    a, b, c, d = index[qr, qc], index[qr, qc + 1], index[qr + 1, qc + 1], index[qr + 1, qc]
    faces = np.vstack([[[0, 3, 2], [0, 2, 1]], np.c_[a, d, c], np.c_[a, c, b]]).astype(np.uint32)
    return verts, uv, faces


def write_glb(path: Path, verts: np.ndarray, uv: np.ndarray, faces: np.ndarray, picture: Path) -> None:
    """A binary glTF of one textured surface."""
    jpeg = picture.read_bytes()
    parts = [faces.astype("<u4").tobytes(), verts.astype("<f4").tobytes(), uv.astype("<f4").tobytes(), jpeg]
    offsets, blob = [], b""
    for p in parts:
        offsets.append(len(blob))
        blob += p + b"\0" * (-len(p) % 4)
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 1, "TEXCOORD_0": 2}, "indices": 0, "material": 0}]}],
           "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0, "roughnessFactor": 0.9}, "doubleSided": True}],
           "textures": [{"source": 0}], "images": [{"bufferView": 3, "mimeType": "image/jpeg"}],
           "buffers": [{"byteLength": len(blob)}],
           "bufferViews": [{"buffer": 0, "byteOffset": offsets[i], "byteLength": len(parts[i]), **({"target": t} if t else {})}
                           for i, t in enumerate((34963, 34962, 34962, None))],
           "accessors": [{"bufferView": 0, "componentType": 5125, "count": int(faces.size), "type": "SCALAR"},
                         {"bufferView": 1, "componentType": 5126, "count": len(verts), "type": "VEC3", "min": verts.min(0).tolist(), "max": verts.max(0).tolist()},
                         {"bufferView": 2, "componentType": 5126, "count": len(uv), "type": "VEC2"}]}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(blob), 0x004E4942) + blob)


def turn_clip(height: np.ndarray, picture: np.ndarray, path: Path, frames: int = 72) -> None:
    """The board turning from side to side, as a clip."""
    with tempfile.TemporaryDirectory(prefix="board-turn-") as tmp:
        for k in range(frames):
            yaw = 50 * np.sin(2 * np.pi * k / frames)
            im = view(height, picture, yaw, -18, scale=0.3)
            im = im[: im.shape[0] // 2 * 2, : im.shape[1] // 2 * 2]
            cv2.imwrite(f"{tmp}/{k:03d}.png", im)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "24", "-i", f"{tmp}/%03d.png", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
                        str(path)], check=True, timeout=1200)


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and not sys.argv[i - 1].startswith("--")]
    opt = {sys.argv[i][2:]: sys.argv[i + 1] for i, a in enumerate(sys.argv) if a.startswith("--")}
    table, name, out = Path(args[0]), args[1], Path(args[3])
    out.mkdir(parents=True, exist_ok=True)
    holds = layout_mod.load(table, opt.get("size", "12x12"))
    saved = np.load(args[2])
    shapes = {k: (saved[k], saved[k + ".c"]) for k in saved.files if not k.endswith((".c", ".n"))}
    height, picture, lay, said = assemble(holds, shapes, cv2.imread(opt["picture"]) if opt.get("picture") else None)
    np.save(out / "height.npy", height)
    cv2.imwrite(str(out / "texture.jpg"), picture, [cv2.IMWRITE_JPEG_QUALITY, 90])
    have = [h for h in said if h["relief"]]
    (out / "board.json").write_text(json.dumps({"layout": name, "size": opt.get("size", "12x12"), **lay, "holds": len(said), "with_relief": len(have),
                                                 "shapes": len({h["shape"] for h in said}), "shapes_with_relief": len({h["shape"] for h in have}),
                                                 "each": said}, indent=1))
    front = (mvs.lit(height).astype(np.float32) * 0.55 + picture.astype(np.float32) * 0.6).clip(0, 255).astype(np.uint8)
    for h in said:
        if not h["relief"]:
            c, r = int((h["x"] - lay["x0"]) / lay["mm"]), int((lay["y0"] - h["y"]) / lay["mm"])
            cv2.circle(front, (c, r), 55, (200, 90, 200), 3, cv2.LINE_AA)
    cv2.imwrite(str(out / "front.jpg"), cv2.resize(front, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 88])
    verts, uv, faces = surface(height, lay)
    write_glb(out / "board.glb", verts, uv, faces, out / "texture.jpg")
    cv2.imwrite(str(out / "side.jpg"), view(height, picture, 38, -20, scale=0.5), [cv2.IMWRITE_JPEG_QUALITY, 88])
    turn_clip(height, picture, out / "turn.mp4")
    print(f"{name} {opt.get('size', '12x12')}: {len(have)} of {len(said)} holds have a relief ({len({h['shape'] for h in have})} of "
          f"{len({h['shape'] for h in said})} shapes); {len(faces)} triangles")
