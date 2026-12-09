"""Surface points seen from one of a mesh's own cameras: grey where kept, red where lost. Used for Dev-tab pictures."""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).parent))
import lost

W = 1100


def cameras(d):
    out = []
    for c in json.loads((Path(d) / "cameras.json").read_text()):
        L = c["lens"]
        out.append((c["name"], lost.rot(c["q"]), np.array(c["t"]), L["params"][0], L["params"][1], L["params"][2], L["width"], L["height"]))
    return out


def project(cam, X):
    _, R, t, f, cx, cy, w, h = cam
    p = (R @ X.T).T + t
    z = p[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        u, v = f * p[:, 0] / z + cx, f * p[:, 1] / z + cy
    return u, v, z, (z > 0) & (u >= 0) & (u < w) & (v >= 0) & (v < h)


def best(cams, X, red, skip=()):
    score = []
    for cam in cams:
        u, v, z, ok = project(cam, X)
        score.append(-1 if cam[0] in skip else (ok & red).sum() * min(1.0, ok.mean() * 4))
    return cams[int(np.argmax(score))]


def draw(cam, X, red, title):
    name, R, t, f, cx, cy, w, h = cam
    u, v, z, ok = project(cam, X)
    s = W / w
    H = int(round(h * s))
    img = np.full((H, W, 3), 255, np.uint8)
    u, v, z, r = (u[ok] * s).astype(int).clip(0, W - 2), (v[ok] * s).astype(int).clip(0, H - 2), z[ok], red[ok]
    order = np.argsort(-z)
    u, v, z, r = u[order], v[order], z[order], r[order]
    shade = (1 - 0.55 * (z - z.min()) / max(np.ptp(z), 1e-9))[:, None]
    col = np.where(r[:, None], np.array([225, 30, 30]) * (0.6 + 0.4 * shade), np.array([185, 185, 185]) * shade).astype(np.uint8)
    for du in (0, 1):
        for dv in (0, 1):
            img[v + dv, u + du] = col
    im = Image.fromarray(img)
    ImageDraw.Draw(im).text((8, 6), title, fill=(0, 0, 0))
    return im


def side_by_side(ims, path):
    H = max(i.height for i in ims)
    out = Image.new("RGB", (sum(i.width for i in ims) + 10 * (len(ims) - 1), H), (255, 255, 255))
    x = 0
    for i in ims:
        out.paste(i, (x, 0))
        x += i.width + 10
    out.save(path)
