"""For each piece of a mesh: how big its triangles are in the photo that sees them largest (median edge, in that photo's
pixels), against the rule's density. Tells sheets of giant triangles (hundreds of px) from real surface seen from afar or
in small photos (a few px, like the main piece's)."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import lost


def piece_px(P, I, cams, n=300, rng=np.random.default_rng(0)):
    f = I[rng.choice(len(I), min(n, len(I)), replace=False)]
    a, b, c = P[f[:, 0]], P[f[:, 1]], P[f[:, 2]]
    centre = (a + b + c) / 3
    edge = (np.linalg.norm(b - a, axis=1) + np.linalg.norm(c - b, axis=1) + np.linalg.norm(a - c, axis=1)) / 3
    best = np.zeros(len(f))
    seen = np.zeros(len(f), int)
    for R, t, fl, cx, cy, w, h in cams:
        p = (R @ centre.T).T + t
        z = p[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            u, v = fl * p[:, 0] / z + cx, fl * p[:, 1] / z + cy
            px = edge * fl / z
        ok = (z > 0) & (u >= 0) & (u < w) & (v >= 0) & (v < h)
        best = np.where(ok, np.maximum(best, px), best)
        seen += ok
    return float(np.median(best)), float(np.median(seen))


if __name__ == "__main__":
    d = Path(sys.argv[1])
    P, I, labels, hidden, rec = lost.load(d)
    cams = []
    for c in json.loads((d / "cameras.json").read_text()):
        L = c["lens"]
        cams.append((lost.rot(c["q"]), np.array(c["t"]), L["params"][0], L["params"][1], L["params"][2], L["width"], L["height"]))
    removed = set(rec.get("removed") or [])
    order = np.argsort(labels, kind="stable")
    bounds = np.searchsorted(labels[order], np.arange(len(rec["pieces"]) + 1))
    rows = []
    for p in rec["pieces"][: int(sys.argv[2]) if len(sys.argv) > 2 else 40]:
        faces = I[order[bounds[p["id"]]:bounds[p["id"] + 1]]]
        if len(faces) < 20:
            continue
        px, seen = piece_px(P, faces, cams)
        rows.append((p["id"], p["faces"], p["area"], p["density"], px, seen, p["id"] in removed))
        print(f"piece {p['id']:4d} faces {p['faces']:9,d} area {p['area']:8.2f} density {p['density']:7.4f}  edge {px:7.1f} px  cameras with it in frame {seen:4.0f}  {'HIDDEN' if p['id'] in removed else 'shown'}")
