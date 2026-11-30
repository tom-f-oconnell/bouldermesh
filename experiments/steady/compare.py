"""What each smeared set of a capture came to, against its own s0: compare.py <root> <capture.json> [photos to draw from]

For every set under <root> that finished: the photos placed and the model's own numbers; how far its surface is from
s0's, in millimetres (each run's cameras are lined up with where the phone's tracking had them, which is in metres, so
runs share a frame and a scale); and how sharp the textured mesh is, drawn from where five of the photos were taken,
by the apps' own measure of a photo (Quality.imageStats' sharp). Writes <root>/compare.json and, for a look, the same
patch of each set's photo and of its mesh drawn from there: <root>/tiles/<photo>-<set>-photo.png and -mesh.png.

Runs in an image of the app (numpy, OpenCV, the backend at /app/backend).
"""
import io
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, "/app/backend")
import bowl  # noqa: E402
import meshclean  # noqa: E402

SETS = ("s0", "s0b", "s2", "s4", "s8", "mix4", "k2", "k4")
CROP = 512          # pixels a side of the patch drawn, at the photo's own size


def sharp(grey) -> float:
    """Quality.imageStats' sharp (app/shared Quality.kt) for a square patch: fine detail against detail at a quarter the size."""
    side = min(grey.shape) // 4 * 4
    c = grey[:side, :side].astype(np.float64)
    fx = np.abs(2 * c[1:-1, 1:-1] - c[1:-1, :-2] - c[1:-1, 2:]).mean()
    fy = np.abs(2 * c[1:-1, 1:-1] - c[:-2, 1:-1] - c[2:, 1:-1]).mean()
    s = c.reshape(side // 4, 4, side // 4, 4).mean(axis=(1, 3))
    cx = np.abs(2 * s[1:-1, 1:-1] - s[1:-1, :-2] - s[1:-1, 2:]).mean()
    cy = np.abs(2 * s[1:-1, 1:-1] - s[:-2, 1:-1] - s[2:, 1:-1]).mean()
    return float(min(fx / max(cx, 1e-6), fy / max(cy, 1e-6)))


def detail(grey) -> float:
    """Quality.imageStats' detail for a patch: how much there is to see in it at a quarter of its size."""
    side = min(grey.shape) // 4 * 4
    s = grey[:side, :side].astype(np.float64).reshape(side // 4, 4, side // 4, 4).mean(axis=(1, 3))
    return float((np.abs(2 * s[1:-1, 1:-1] - s[1:-1, :-2] - s[1:-1, 2:]).mean() + np.abs(2 * s[1:-1, 1:-1] - s[:-2, 1:-1] - s[2:, 1:-1]).mean()) / 2)


def load_mesh(out: Path):
    """Vertices, triangles, each corner's place in its texture, each triangle's texture, and the textures."""
    path = meshclean.mesh_file(out)
    j, bufs = meshclean._read_glb(path)
    images = []
    for im in j.get("images", []):
        if "bufferView" in im:
            v = j["bufferViews"][im["bufferView"]]
            data = bufs[v.get("buffer", 0)][v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]
        else:
            data = (path.parent / im["uri"]).read_bytes()
        images.append(np.asarray(Image.open(io.BytesIO(data)).convert("RGB")))
    Vs, Fs, UVs, Ts, off = [], [], [], [], 0
    for _, _, p in meshclean._primitives(j):
        P = np.asarray(meshclean._accessor(j, bufs, p["attributes"]["POSITION"]), np.float64)
        F = np.asarray(meshclean._accessor(j, bufs, p["indices"])).reshape(-1, 3).astype(np.int64)
        uv = np.asarray(meshclean._accessor(j, bufs, p["attributes"]["TEXCOORD_0"]), np.float64)
        mat = j["materials"][p["material"]]
        tex = j["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
        Vs.append(P); Fs.append(F + off); UVs.append(uv); Ts.append(np.full(len(F), tex)); off += len(P)
    return np.concatenate(Vs), np.concatenate(Fs), np.concatenate(UVs), np.concatenate(Ts), images


def draw(V, F, UV, T, images, cam, box):
    """The textured mesh as the camera sees it, within box (u0, v0, u1, v1) of its photo: nearest surface a pixel, its
    texture read between texels."""
    u0, v0, u1, v1 = box
    R = bowl.rotation(cam["q"])
    pc = V @ R.T + np.asarray(cam["t"])
    u, v, z, can = bowl.pixels(cam["lens"], pc)
    ok = can[F].all(axis=1)
    fu, fv = u[F], v[F]
    ok &= (fu.max(1) >= u0) & (fu.min(1) < u1) & (fv.max(1) >= v0) & (fv.min(1) < v1)
    w, h = u1 - u0, v1 - v0
    depth = np.full((h, w), np.inf); out = np.full((h, w, 3), 128, np.uint8)
    for f in np.nonzero(ok)[0]:
        a, b, c = F[f]
        xs, ys = fu[f] - u0, fv[f] - v0
        x_lo, x_hi = max(0, int(np.floor(xs.min()))), min(w - 1, int(np.ceil(xs.max())))
        y_lo, y_hi = max(0, int(np.floor(ys.min()))), min(h - 1, int(np.ceil(ys.max())))
        if x_lo > x_hi or y_lo > y_hi:
            continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x_lo, x_hi + 1) + 0.5, np.arange(y_lo, y_hi + 1) + 0.5)
        l0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
        l1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        l2 = 1 - l0 - l1
        zz = l0 * z[a] + l1 * z[b] + l2 * z[c]
        sub = depth[y_lo:y_hi + 1, x_lo:x_hi + 1]
        hit = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6) & (zz < sub)
        if not hit.any():
            continue
        img = images[T[f]]
        th, tw = img.shape[:2]
        tu = (l0 * UV[a, 0] + l1 * UV[b, 0] + l2 * UV[c, 0])[hit] * tw - 0.5
        tv = (l0 * UV[a, 1] + l1 * UV[b, 1] + l2 * UV[c, 1])[hit] * th - 0.5
        x0 = np.clip(np.floor(tu).astype(int), 0, tw - 2); y0 = np.clip(np.floor(tv).astype(int), 0, th - 2)
        ax = np.clip(tu - x0, 0, 1)[:, None]; ay = np.clip(tv - y0, 0, 1)[:, None]
        col = (img[y0, x0] * (1 - ax) * (1 - ay) + img[y0, x0 + 1] * ax * (1 - ay)
               + img[y0 + 1, x0] * (1 - ax) * ay + img[y0 + 1, x0 + 1] * ax * ay)
        sub[hit] = zz[hit]
        out[y_lo:y_hi + 1, x_lo:x_hi + 1][hit] = (col + 0.5).astype(np.uint8)
    return out, np.isfinite(depth).mean()


def to_metres(cams: list[dict], ar: dict):
    """The similarity taking a run's own frame to the phone's tracking's (metres), from the cameras' places in both:
    (scale, R, T) for x -> scale * R x + T, and how far off the cameras then are (rms, metres)."""
    A = np.array([-bowl.rotation(c["q"]).T @ np.asarray(c["t"]) for c in cams if c["name"] in ar])
    B = np.array([ar[c["name"]] for c in cams if c["name"] in ar])
    ma, mb = A.mean(0), B.mean(0)
    U, S, Vt = np.linalg.svd((B - mb).T @ (A - ma) / len(A))
    D = np.diag([1, 1, np.sign(np.linalg.det(U) * np.linalg.det(Vt))])
    R = U @ D @ Vt
    s = np.trace(np.diag(S) @ D) / ((A - ma) ** 2).sum(1).mean()
    T = mb - s * R @ ma
    return s, R, T, float(np.sqrt((((s * A @ R.T + T) - B) ** 2).sum(1).mean()))


def nearest(from_pts, to_pts):
    """Each point's distance to the nearest of the others."""
    index = cv2.flann_Index(to_pts.astype(np.float32), dict(algorithm=1, trees=4))
    _, d2 = index.knnSearch(from_pts.astype(np.float32), 1, params=dict(checks=64))
    return np.sqrt(d2[:, 0])


def main() -> None:
    root, record = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
    ar = {s["name"]: s["blob"]["ar"]["p"] for s in record["shots"] if s.get("kept") and s["blob"].get("ar")}
    runs = {}
    for name in SETS:
        d = root / name
        if not (d / "done.json").exists():
            continue
        cams = json.loads((d / "out" / "cameras.json").read_text())
        V, F, UV, T, images = load_mesh(d / "out")
        s, R, Tm, rms = to_metres(cams, ar)
        log = (d / "run.log").read_text(errors="replace")
        off = re.findall(r"its points are ([\d.]+) px off", log)
        pts = re.findall(r"(\d+) placed, (\d+) points", log)
        runs[name] = {"cams": {c["name"]: c for c in cams}, "V": V, "F": F, "UV": UV, "T": T, "images": images,
                      "Vm": s * V @ R.T + Tm, "row": {"set": name, "photos": len(list((d / "photos").glob("*.jpg"))), "placed": len(cams),
                      "points": int(pts[-1][1]) if pts else None, "px_off": float(off[-1]) if off else None, "faces": len(F),
                      "cameras_off_mm": round(rms * 1000, 1), "seconds": json.loads((d / "done.json").read_text())["seconds"]}}
    base = runs["s0"]
    rng = np.random.default_rng(0)
    some = base["Vm"][rng.choice(len(base["Vm"]), min(len(base["Vm"]), 150000), replace=False)]
    for name, r in runs.items():
        if name == "s0":
            continue
        d = nearest(some, r["Vm"]) * 1000          # s0's surface to this set's: what's moved, and what's missing
        back = nearest(r["Vm"][rng.choice(len(r["Vm"]), min(len(r["Vm"]), 150000), replace=False)], base["Vm"]) * 1000
        r["row"].update(mm_median=round(float(np.median(d)), 2), mm_p90=round(float(np.percentile(d, 90)), 2),
                        missing=round(float((d > 10).mean()), 4), extra=round(float((back > 10).mean()), 4))
    # the same patch of five photos (where s0's photo has most to see, and its mesh is drawn all over), and of each
    # set's mesh drawn from where it placed that photo
    names = sys.argv[3:] or [n for n in sorted(base["cams"]) if all(n in r["cams"] for r in runs.values())]
    names = names if sys.argv[3:] else [names[round(i * (len(names) - 1) / 4)] for i in range(5)]
    (root / "tiles").mkdir(exist_ok=True)
    for photo in names:
        grey = cv2.cvtColor(np.asarray(Image.open(root / "s0" / "photos" / photo).convert("RGB")), cv2.COLOR_RGB2GRAY)
        h, w = grey.shape
        boxes = sorted(((detail(grey[y:y + CROP, x:x + CROP]), x, y) for y in range(0, h - CROP + 1, CROP // 2)
                        for x in range(0, w - CROP + 1, CROP // 2)), reverse=True)
        box = None
        for _, x, y in boxes[:6]:
            _, filled = draw(base["V"], base["F"], base["UV"], base["T"], base["images"], base["cams"][photo], (x, y, x + CROP, y + CROP))
            if filled > 0.97:
                box = (x, y, x + CROP, y + CROP)
                break
        if box is None:
            continue
        u0, v0 = box[:2]
        for name, r in runs.items():
            pic = np.asarray(Image.open(root / name / "photos" / photo).convert("RGB"))[v0:v0 + CROP, u0:u0 + CROP]
            drawn, filled = draw(r["V"], r["F"], r["UV"], r["T"], r["images"], r["cams"][photo], box)
            r["row"].setdefault("photo_sharp", []).append(round(sharp(cv2.cvtColor(pic, cv2.COLOR_RGB2GRAY)), 3))
            r["row"].setdefault("mesh_sharp", []).append(round(sharp(cv2.cvtColor(drawn, cv2.COLOR_RGB2GRAY)), 3))
            r["row"].setdefault("drawn", []).append(round(float(filled), 3))
            Image.fromarray(pic).save(root / "tiles" / f"{Path(photo).stem}-{name}-photo.png")
            Image.fromarray(drawn).save(root / "tiles" / f"{Path(photo).stem}-{name}-mesh.png")
    rows = [r["row"] for r in runs.values()]
    (root / "compare.json").write_text(json.dumps(rows, indent=1))
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main()
