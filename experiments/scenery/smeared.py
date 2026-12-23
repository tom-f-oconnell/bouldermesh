#!/usr/bin/env python3
"""How much less a smeared frame should count in a splat's fit (backend/splat.py's BLUR), on a real walk.

A capture's walk whose frames are all sharp, fitted by itself as a Splat only capture is, with some of its frames
smeared as turning the phone would have, by 10 to 45 px of the picture as stored: "mixed", at random among sharp ones;
"runs", RUN in a row, as over a pan, so that what they show no sharp frame near by does. Every EVERY-th frame is held
back sharp and scored (PSNR, each lined up first, as the fit's own score is; SSIM; and how much of the picture's fine
detail the drawing has), those among a run apart from the rest.

    python3 experiments/scenery/smeared.py <project dir: capture.json, capture-points.bin, scenery/> <out dir> [--steps 7000] [--seeds 2]

Needs a GPU, and gsplat (the bouldermesh:gpu image). Writes <out dir>/smeared.json as it goes.
"""
import argparse
import functools
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import splat  # noqa: E402

EVERY, RUN, SHARE = 6, 6, 0.4
HOWS = {        # splat.BLUR's settings each is fitted with
    "as sharp": {"least": 1.0},
    "less": {"least": 0.1},
    "left out": {"drop_px": 8.0},
    "coarse": {"least": 1.0, "coarse": True},
    "coarse, less": {"least": 0.1, "coarse": True},
}


def looked(into: dict):
    """score_held()'s look_at, noting each drawing's SSIM and how much of the picture's fine detail (its brightness's
    steps from pixel to pixel) it has, outside the masks, into `into`."""
    import torch
    import torch.nn.functional as F
    weights = torch.tensor([0.299, 0.587, 0.114])

    def look_at(name, drawn, picture, m):
        a, b = ((x @ weights.to(x.device))[None, None] for x in (drawn, picture))
        g = torch.exp(-(torch.arange(11, device=a.device) - 5.0) ** 2 / (2 * 1.5 ** 2))
        g = (g / g.sum())[None, None, None]
        mean = lambda x: F.conv2d(F.conv2d(x, g, padding=(0, 5)), g.transpose(2, 3), padding=(5, 0))  # noqa: E731
        ma, mb = mean(a), mean(b)
        va, vb, ab = mean(a * a) - ma ** 2, mean(b * b) - mb ** 2, mean(a * b) - ma * mb
        ssim = ((2 * ma * mb + 1e-4) * (2 * ab + 9e-4)) / ((ma ** 2 + mb ** 2 + 1e-4) * (va + vb + 9e-4))
        ok = m[..., 0].float()
        steps = lambda x: float(((x[0, 0, 1:, 1:] - x[0, 0, 1:, :-1]).abs() + (x[0, 0, 1:, 1:] - x[0, 0, :-1, 1:]).abs())[ok[1:, 1:] > 0].mean())  # noqa: E731
        into[name] = (float((ssim[0, 0] * ok).sum() / (ok.sum() + 1)), steps(a) / max(steps(b), 1e-6))
    return look_at


def smear(img: np.ndarray, px: float, deg: float) -> np.ndarray:
    """img (bytes) smeared along a line px long, at deg to across."""
    n = int(math.ceil(px)) | 1
    k = np.zeros((n, n), np.float32)
    c, s = math.cos(math.radians(deg)) * px / 2, math.sin(math.radians(deg)) * px / 2
    cv2.line(k, (round(n / 2 - c), round(n / 2 - s)), (round(n / 2 + c), round(n / 2 + s)), 1.0, 1, cv2.LINE_AA)
    return cv2.filter2D(img, -1, k / k.sum(), borderType=cv2.BORDER_REPLICATE)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("project", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--steps", type=int, default=7000)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--scenes", nargs="*", default=["runs", "mixed"])
    ap.add_argument("--only", nargs="*", help="only these of its settings")
    a = ap.parse_args()
    import torch
    a.out.mkdir(parents=True, exist_ok=True)
    task = splat.splat_only_task(a.project)
    data = splat.task_views(a.project, task)
    centres = np.array([-v["viewmat"][:3, :3].T @ v["viewmat"][:3, 3] for v in data])
    points, centre, radius = splat.starting_points(a.out, [{"q": [1, 0, 0, 0], "t": list(-c)} for c in centres])
    if task["points"]:
        tracked = np.asarray(task["points"], float)
        points = np.concatenate([points, tracked[np.random.default_rng(1).permutation(len(tracked))[:40_000]]])
    walk = [i for i, v in enumerate(data) if v["kind"] == "walk"]
    held = walk[EVERY // 2::EVERY]
    rest = [i for i in walk if i not in held]
    splat.HOLD_EVERY = 1        # of the walk's frames not "by hand": only those held here
    for i in rest:
        data[i]["hand"] = True
    print(f"{len(data)} views, {len(walk)} of the walk, {len(held)} held back; radius {radius:.2f}", flush=True)
    done, scored = [], splat.score_held

    def fitted(name: str, which: list, inside: list, how: dict, seed: int, scene: str) -> None:
        t0 = time.time()
        torch.manual_seed(seed)
        more: dict = {}
        splat.score_held = functools.partial(scored, look_at=looked(more))
        rec = splat.fit_views(which, centres, points, centre, radius, None, lambda s: None, a.steps, a.out / "fit" / splat.FILE, None, how)
        each = rec["quality"]["each"]
        among = [each[data[i]["name"]] for i in inside]
        others = [each[data[i]["name"]] for i in held if i not in inside]
        row = {"scene": scene, "how": name, "seed": seed, "psnr": round(float(np.mean(list(each.values()))), 2), "in_runs": round(float(np.mean(among)), 2) if among else None,
               "ssim": round(float(np.mean([x[0] for x in more.values()])), 4), "detail": round(float(np.mean([x[1] for x in more.values()])), 3),
               "ssim_in_runs": round(float(np.mean([more[data[i]["name"]][0] for i in inside])), 4) if inside else None,
               "elsewhere": round(float(np.mean(others)), 2) if others else None, "splats": rec["splats"], "seconds": round(time.time() - t0)}
        done.append(row)
        print(json.dumps(row), flush=True)
        (a.out / "smeared.json").write_text(json.dumps(done, indent=1))

    (a.out / "fit").mkdir(exist_ok=True)
    for seed in range(a.seeds):
        rng = np.random.default_rng(seed)
        starts = list(range(int(rng.integers(RUN)), len(rest) - RUN, round(RUN / SHARE)))
        runs = [i for s in starts for i in rest[s:s + RUN]]
        spans = [(rest[s], rest[s + RUN - 1]) for s in starts]
        among = [i for i in held if any(lo < i < hi for lo, hi in spans)]
        scenes = {"runs": (runs, among), "mixed": (sorted(rng.choice(rest, len(runs), replace=False).tolist()), [])}
        fitted("all sharp", data, among, {}, seed, "sharp")
        for scene, (which, inside) in ((k, x) for k, x in scenes.items() if k in a.scenes):
            views = list(data)
            for i in which:
                px = float(rng.uniform(10, 45))
                views[i] = {**data[i], "blur_px": px, "image": smear(data[i]["image"], px * data[i]["scale"], float(rng.normal(0, 20)))}
            for name, how in HOWS.items():
                if not a.only or name in a.only:
                    fitted(name, views, inside, how, seed, scene)


if __name__ == "__main__":
    main()
