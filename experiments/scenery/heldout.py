#!/usr/bin/env python3
"""How well a mesh's scenery draws photos it wasn't made from: its backdrop alone (backend/bowl.py), and a splat fitted
to its placed photos (backend/splat.py) over that backdrop.

Some of the placed photos are held out: every 8th ("every": each has neighbours a frame or two away, the easy case), or
all those in a wedge of the ring the photos were taken from ("wedge": up to half the wedge away from any photo used,
as a view between the photos is). The backdrop and the splat are made from the rest, and each held-out photo is drawn
from its own camera both ways. Scored outside the mesh, people and the photo's edges, after fitting each drawing's
colours to the photo's (a gain and an offset a channel, as the photo's own light isn't the scene's): the mean
difference, 0 to 255. Each photo's score is kept with how far round the rock it was from the nearest photo used.

Needs gsplat and a GPU (the machines' image), and backend/ on the path:

    python3 experiments/scenery/heldout.py <mesh dir> <photos> <masks> <work dir> [--mode wedge] [--wedge 60] [--steps 7000]

With --extra, more frames are used too (dense.py's, from between the placed frames of a shot), where the placed frame
each follows is.

Writes <work dir>/<mode>/heldout.json, and pictures of a few held-out photos beside both drawings.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "backend"), "/app/backend"]
import bowl  # noqa: E402
import splat  # noqa: E402

LINKED = ("mesh.glb", "cleanup.json", "cleanup_faces.bin", "scale.json")


def subset(mesh_dir: Path, to: Path, cams: list[dict]) -> Path:
    """A folder like the mesh's, with only these cameras."""
    to.mkdir(parents=True, exist_ok=True)
    for name in LINKED:
        if (mesh_dir / name).exists() and not (to / name).exists():
            (to / name).symlink_to((mesh_dir / name).resolve())
    (to / "cameras.json").write_text(json.dumps(cams))
    return to


def held_out(cams: list[dict], centre, mode: str, wedge: float) -> tuple[list[dict], list[dict], np.ndarray]:
    """The cameras to make the scenery from, those held out, and each camera's direction from the rock's middle."""
    places = np.array([-bowl.rotation(c["q"]).T @ np.asarray(c["t"], float) for c in cams])
    away = places - np.array([centre[0], np.median(places[:, 1]), centre[1]])
    away /= np.linalg.norm(away, axis=1, keepdims=True)
    if mode == "every":
        out = np.arange(len(cams)) % 8 == 4
    else:       # the wedge with most cameras that has cameras on both sides of it
        az = np.degrees(np.arctan2(away[:, 0], away[:, 2]))
        best, out = -1, None
        for start in np.arange(-180, 180, 5.0):
            inside = ((az - start) % 360) < wedge
            before = (((az - start) % 360) > 360 - wedge).sum()
            after = ((((az - start) % 360) >= wedge) & (((az - start) % 360) < 2 * wedge)).sum()
            if before >= 5 and after >= 5 and inside.sum() > best:
                best, out = int(inside.sum()), inside
        if out is None:
            raise SystemExit("no wedge with photos on both sides of it")
    return [c for c, o in zip(cams, out) if not o], [c for c, o in zip(cams, out) if o], away


def fitted(pred, photo, mask):
    """A drawing with a gain and an offset a channel fitted to the photo over the pixels scored."""
    out = np.empty_like(pred)
    for k in range(3):
        a = np.stack([pred[..., k][mask], np.ones(int(mask.sum()))], axis=1)
        gain, offset = np.linalg.lstsq(a, photo[..., k][mask], rcond=None)[0]
        out[..., k] = np.clip(gain, 0.3, 3.0) * pred[..., k] + offset
    return np.clip(out, 0, 1)


def main() -> None:
    import torch
    from gsplat import rasterization
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mesh_dir", type=Path)
    ap.add_argument("photos", type=Path)
    ap.add_argument("masks", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--mode", choices=("every", "wedge"), default="wedge")
    ap.add_argument("--wedge", type=float, default=60.0)
    ap.add_argument("--steps", type=int, default=7000)
    ap.add_argument("--side", type=int, default=480, help="the longer side of what's scored, in pixels")
    ap.add_argument("--extra", type=Path, help="more cameras to make the scenery from (dense.py's cameras.json): each is used "
                                               "if the placed photo it's \"near\" is, and its photo and mask are with the others")
    a = ap.parse_args()
    work = a.work / a.mode
    cams = sorted((c for c in json.loads((a.mesh_dir / "cameras.json").read_text()) if c.get("lens") and (a.photos / c["name"]).is_file()),
                  key=lambda c: c["name"])
    V = bowl.mesh_points(a.mesh_dir)
    places = np.array([-bowl.rotation(c["q"]).T @ np.asarray(c["t"], float) for c in cams])
    centre = bowl.shape(V, places)["centre"]
    used, held, away = held_out(cams, centre, a.mode, a.wedge)
    by_name = {c["name"]: d for c, d in zip(cams, away)}
    if a.extra:
        names = {c["name"] for c in used}
        more = [c for c in json.loads(a.extra.read_text()) if c["near"] in names and (a.photos / c["name"]).is_file()]
        middle = np.array([centre[0], np.median(places[:, 1]), centre[1]])
        for c in more:
            d = -bowl.rotation(c["q"]).T @ np.asarray(c["t"], float) - middle
            by_name[c["name"]] = d / np.linalg.norm(d)
        print(f"and {len(more)} more frames from between the photos used", flush=True)
        used = used + more
    print(f"{len(cams)} placed photos: {len(used)} used, {len(held)} held out ({a.mode})", flush=True)
    train = subset(a.mesh_dir, work / "train", used)
    try:
        rec = bowl.make(train, a.photos, a.masks, work, log=print)
    except bowl.Unusable as e:
        raise SystemExit(f"no backdrop: {e}")
    pano = cv2.imread(str(work / bowl.FILE))[..., ::-1].astype(np.float32) / 255
    if not (work / splat.FILE).exists():
        splat.fit(train, a.photos, a.masks if a.masks.is_dir() else None, print, a.steps, out=work / splat.FILE)
    rows = np.frombuffer((work / splat.FILE).read_bytes(), dtype=[("pos", "<f4", 3), ("scale", "<f4", 3), ("rgba", "u1", 4), ("rot", "u1", 4)])
    dev = "cuda"
    means, scales = torch.tensor(rows["pos"].copy(), device=dev), torch.tensor(rows["scale"].copy(), device=dev)
    rgba = torch.tensor(rows["rgba"].copy(), device=dev).float() / 255
    quats = torch.nn.functional.normalize((torch.tensor(rows["rot"].copy(), device=dev).float() - 128) / 128, dim=1)
    eye = np.asarray(rec["eye"], float)
    out, shown = [], 0
    for v in splat.views(subset(a.mesh_dir, work / "held", held), a.photos, a.masks if a.masks.is_dir() else None, a.side):
        h, w = v["image"].shape[:2]
        K, vm = np.asarray(v["K"], float), np.asarray(v["viewmat"], float)
        R, t = vm[:3, :3], vm[:3, 3]
        o = -R.T @ t
        ys, xs = np.mgrid[0:h, 0:w]
        rays = np.stack([(xs + 0.5 - K[0, 2]) / K[0, 0], (ys + 0.5 - K[1, 2]) / K[1, 1], np.ones((h, w))], axis=-1) @ R
        rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
        X, _ = bowl.bowl_points(o, rays, rec)
        d = X - eye
        d /= np.linalg.norm(d, axis=-1, keepdims=True)
        px = ((np.arctan2(d[..., 0], d[..., 2]) + np.pi) / (2 * np.pi) * pano.shape[1] - 0.5).astype(np.float32)
        py = ((np.pi / 2 - np.arcsin(np.clip(d[..., 1], -1, 1))) / np.pi * pano.shape[0] - 0.5).astype(np.float32)
        back = cv2.remap(pano, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        with torch.no_grad():
            col, alpha, _ = rasterization(means, quats, scales, rgba[:, 3], rgba[:, :3], torch.tensor(vm, device=dev, dtype=torch.float32)[None],
                                          torch.tensor(K, device=dev, dtype=torch.float32)[None], w, h)
        col, alpha = col[0].cpu().numpy(), alpha[0].cpu().numpy()
        both = col + back * (1 - alpha)
        # the mesh as this photo saw it: not scored, nor a margin round it, the photo's edges, or people
        pc = V @ R.T + t
        ok = pc[:, 2] > 0
        u, vv = K[0, 0] * pc[ok, 0] / pc[ok, 2] + K[0, 2], K[1, 1] * pc[ok, 1] / pc[ok, 2] + K[1, 2]
        inside = (u >= 0) & (u < w) & (vv >= 0) & (vv < h)
        rock = np.zeros((h, w), np.uint8)
        rock[vv[inside].astype(int), u[inside].astype(int)] = 1
        rock = cv2.dilate(cv2.morphologyEx(rock, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)), np.ones((7, 7), np.uint8)).astype(bool)
        mask = v["valid"] & ~rock
        mask[:int(0.06 * h)] = mask[int(0.92 * h):] = False
        mask[:, :int(0.05 * w)] = mask[:, int(0.95 * w):] = False
        if mask.sum() < 0.03 * h * w:
            continue
        photo = v["image"]
        fb, fs = fitted(back, photo, mask), fitted(both, photo, mask)
        row = {"name": v["name"], "scored": round(float(mask.mean()), 3),
               "from_used_deg": round(float(np.degrees(np.arccos(np.clip(max(by_name[v["name"]] @ by_name[c["name"]] for c in used), -1, 1)))), 1),
               "bowl": round(float(np.abs(fb - photo)[mask].mean() * 255), 2), "splat": round(float(np.abs(fs - photo)[mask].mean() * 255), 2),
               "covered": round(float(alpha[mask].mean()), 3)}
        out.append(row)
        if shown < 6 and len(out) % max(1, len(held) // 6) == 0:
            dim = lambda im: np.where(mask[..., None], im, im * 0.35)  # noqa: E731
            cv2.imwrite(str(work / f"held-{shown}.jpg"), (np.hstack([dim(photo), dim(fb), dim(fs)])[..., ::-1] * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 85])
            shown += 1
    if not out:
        raise SystemExit("no held-out photo shows enough round the rock to score")
    b, s = np.array([r["bowl"] for r in out]), np.array([r["splat"] for r in out])
    summary = {"mode": a.mode, "photos": len(cams), "used": len(used), "held_out": len(held), "scored": len(out),
               "bowl": round(float(np.median(b)), 2), "splat": round(float(np.median(s)), 2), "splat_better": round(float((s < b).mean()), 3),
               "from_used_deg": round(float(np.median([r["from_used_deg"] for r in out])), 1), "blobs": int(len(rows))}
    (work / "heldout.json").write_text(json.dumps({"summary": summary, "photos": out}, indent=1))
    print("@@" + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
